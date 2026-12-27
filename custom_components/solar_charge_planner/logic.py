"""Pure decision logic. No Home Assistant imports, so it can be unit tested."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from itertools import product
from math import ceil, floor


def in_window(now: time, window: tuple[time, time]) -> bool:
    return window[0] <= now < window[1]


def forecast_wh(points, start: datetime, end: datetime, cap=None) -> float:
    """Integrate (datetime, watts) points between start and end.

    Each point holds until the next one (at most 1 h). `cap` maps watts to
    usable watts, for example house load and charger limits.
    """
    points = sorted(points)
    total = 0.0
    for i, (at, watts) in enumerate(points):
        nxt = points[i + 1][0] if i + 1 < len(points) else at + timedelta(minutes=15)
        nxt = min(nxt, at + timedelta(hours=1))
        seconds = (min(nxt, end) - max(at, start)).total_seconds()
        if seconds > 0:
            total += (cap(at, watts) if cap else watts) * seconds / 3600
    return total


def correction_factor(actual_wh: float, predicted_wh: float) -> float:
    """Actual / forecast over the recent past, limited to 0.3..1.2."""
    if predicted_wh < 200:
        return 1.0
    return min(1.2, max(0.3, actual_wh / predicted_wh))


def grid_plan(soc, max_soc, pv_wh, hours_left, cfg) -> tuple[int, int]:
    """Return (charge power W, backup reserve target %) for the grid window.

    The grid only supplies what the afternoon surplus is not expected to cover.
    A power of 0 means no grid charging is needed.
    """
    need = max(0.0, max_soc - soc) / 100 * cfg["capacity_wh"] / cfg["efficiency"]
    gap = need - pv_wh * cfg["forecast_margin"]
    if gap <= 0:
        return 0, floor(soc)
    target = min(int(max_soc), ceil(soc + gap * cfg["efficiency"] / cfg["capacity_wh"] * 100))
    power = gap / max(hours_left, 0.25)
    return int(min(cfg["max_power"], max(cfg["min_power"], round(power)))), target


class SurplusController:
    """Start/stop with hysteresis, so the battery does not flap."""

    START_DELAY = timedelta(minutes=3)
    STOP_DELAY = timedelta(minutes=5)

    def __init__(self) -> None:
        self.charging = False
        self._since: datetime | None = None

    def reset(self) -> None:
        self.charging = False
        self._since = None

    def update(self, now: datetime, surplus: float, cfg) -> int | None:
        """Return the charge power, or None when the battery should not charge."""
        if self.charging:
            wants_change = surplus < cfg["min_power"]
            delay = self.STOP_DELAY
        else:
            wants_change = surplus >= cfg["start_surplus"]
            delay = self.START_DELAY
        if not wants_change:
            self._since = None
        else:
            self._since = self._since or now
            if now - self._since >= delay:
                self.charging = not self.charging
                self._since = None
        if not self.charging:
            return None
        return int(min(cfg["max_power"], max(cfg["min_power"], floor(surplus / 10) * 10)))


class GridEstimator:
    """Direction of two unsigned meter legs, plus detection of a 200 V EV charger.

    Each state is (sign leg 1, sign leg 2, EV on); sign +1 = import. For each
    state the implied house load is  pv/2 + sign*meter - EV - battery charging.
    The right explanation keeps that load small and steady, so the cheapest
    path through the states (Viterbi) is chosen, with a short delay.
    """

    STATES = tuple(product((1, -1), (1, -1), (0, 1)))
    LAG = 9          # samples (3 min at 20 s) before a result is fixed
    MEDIAN = 3       # removes one-sample spikes
    STEP = 80        # W change that may hide a direction flip
    NEAR_ZERO = 120  # W where a direction can flip
    EV_STEP = 200    # an EV start/stop moves BOTH legs at least this much
    JUMP_CAP = 600   # a large appliance switching never costs more than this
    BLOCKED = 600    # penalty for a change the readings do not support
    EV_SWITCH = 150
    LOAD_COST = 0.05
    MIN_MARGIN = 25  # below this the answer is reported as unknown

    PULSE_W = 300       # a short jump this big on the pulse leg only ...
    PULSE_SAMPLES = 6   # ... is ignored for up to this long (2 min at 20 s)

    def __init__(self, pulse_leg: int = 0) -> None:
        self.pulse_leg = pulse_leg  # 1 or 2: leg with a microwave etc.; 0 = none
        self.reset()

    def _skip_pulse(self, meters):
        if self.pulse_leg not in (1, 2):
            return meters
        i = self.pulse_leg - 1
        if (self._held is not None and self._held_for < self.PULSE_SAMPLES
                and abs(meters[i] - self._held[i]) > self.PULSE_W
                and abs(meters[1 - i] - self._held[1 - i]) < 200):
            self._held_for += 1
            out = list(meters)
            out[i] = self._held[i]
            return tuple(out)
        self._held, self._held_for = tuple(meters), 0
        return meters

    def reset(self) -> None:
        self._held = None
        self._held_for = 0
        self._raw: list = []
        self._recent: list = []
        self._cost = None
        self._loads = None
        self._steps: list = []  # (back pointers, filtered meters, pv per leg, charge)

    def update(self, meters, pv_legs, charge=(0.0, 0.0), ev_leg_w=800.0):
        """Feed one sample. Returns (net W, ev_on, signs, house load, charge W) or None.

        All values belong to the sample LAG steps ago, so charge and net match.
        """
        self._raw = (self._raw + [tuple(self._skip_pulse(meters))])[-self.MEDIAN:]
        m = tuple(sorted(v)[len(self._raw) // 2] for v in zip(*self._raw))
        self._recent = (self._recent + [m])[-4:]
        legs = list(zip(*self._recent))
        step = [max(v) - min(v) for v in legs]
        zero = [min(v) < self.NEAR_ZERO for v in legs]

        loads, own = [], []
        for s1, s2, ev in self.STATES:
            pair = [pv_legs[i] + s * m[i] - ev * ev_leg_w - charge[i] for i, s in enumerate((s1, s2))]
            loads.append(pair)
            cost = sum(self.LOAD_COST * max(x, 0) + 5 * max(-x, 0) for x in pair)
            if min(pair) < -80:
                cost += 1e5  # impossible: negative consumption
            own.append(cost)

        if self._cost is None:
            total = [own[j] + self.EV_SWITCH * self.STATES[j][2] for j in range(8)]
            back = list(range(8))
        else:
            total, back = [], []
            for j, new in enumerate(self.STATES):
                options = []
                for i, old in enumerate(self.STATES):
                    cost = self._cost[i] + sum(
                        min(abs(loads[j][k] - self._loads[i][k]), self.JUMP_CAP) for k in (0, 1))
                    for k in (0, 1):
                        if old[k] != new[k] and not (zero[k] or step[k] > self.STEP):
                            cost += self.BLOCKED
                    if old[2] != new[2]:
                        cost += self.EV_SWITCH
                        if not all(step[k] > self.EV_STEP or zero[k] for k in (0, 1)):
                            cost += self.BLOCKED
                    options.append(cost)
                best = min(range(8), key=options.__getitem__)
                back.append(best)
                total.append(options[best] + own[j])
        low = min(total)
        self._cost = [c - low for c in total]
        self._loads = loads
        self._steps = (self._steps + [(back, m, tuple(pv_legs), tuple(charge))])[-(self.LAG + 1):]

        state = min(range(8), key=self._cost.__getitem__)
        margin = min(self._cost[j] for j in range(8) if self.STATES[j][:2] != self.STATES[state][:2])
        for back_pointers, *_ in reversed(self._steps[1:]):
            state = back_pointers[state]
        if margin < self.MIN_MARGIN:
            return None
        _, m, pv_legs, charge = self._steps[0]
        s1, s2, ev = self.STATES[state]
        net = s1 * m[0] + s2 * m[1]
        return net, bool(ev), (s1, s2), sum(pv_legs) + net - ev * 2 * ev_leg_w - sum(charge), sum(charge)
