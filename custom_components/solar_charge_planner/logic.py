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


def signed_grid(readings, pv_total, charge_w, expected_load) -> float:
    """Guess the direction of unsigned meter readings (positive = import).

    Tries every sign combination and keeps the one whose implied house load is
    closest to the expected load. This is an ESTIMATE: it can be wrong when the
    load jumps by a large amount.
    """
    per_leg_pv = pv_total / max(1, len(readings))
    best = None
    for signs in product((1, -1), repeat=len(readings)):
        # A leg cannot export more than it generates (50 W sensor tolerance).
        if any(s < 0 and r > per_leg_pv + 50 for s, r in zip(signs, readings)):
            continue
        net = sum(s * r for s, r in zip(signs, readings))
        load = pv_total + net - charge_w
        if load < 0:
            continue
        score = abs(load - expected_load)
        if best is None or score < best[0]:
            best = (score, net)
    return best[1] if best else sum(readings)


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


class DirectionDetector:
    """Direction of ONE unsigned meter leg, from how it follows generation.

    x = PV of this leg - battery charging on this leg.
    Exporting: meter = x - load, so meter moves WITH x.
    Importing: meter = load - x, so meter moves AGAINST x.
    sign is +1 (import), -1 (export) or None (unknown).
    """

    MEDIAN = 5            # samples (100 s at 20 s), removes short load pulses
    MIN_DX = 40           # W of change needed before a comparison means anything
    LOAD_STEP = 120       # W jump not explained by x: the load changed
    NEAR_ZERO = 40        # W: direction can flip here
    MAX_AGE = timedelta(minutes=15)

    def __init__(self) -> None:
        self.sign: int | None = None
        self._raw: list = []
        self._votes: list = []
        self._anchor = None  # (time, x, meter)
        self._last = None    # (x, meter)
        self._saved = None   # (sign, meter) from before a load step

    def update(self, now: datetime, meter: float, pv: float, charge: float = 0.0) -> int | None:
        self._raw = (self._raw + [(pv - charge, meter)])[-self.MEDIAN:]
        x, m = (sorted(v)[len(self._raw) // 2] for v in zip(*self._raw))
        last, self._last = self._last, (x, m)

        if m > pv + 50:  # cannot export more than the leg generates
            self.sign, self._anchor = 1, (now, x, m)
            return self.sign
        if m < self.NEAR_ZERO:
            self.sign, self._votes, self._anchor = None, [], None
            return None
        if last and abs((m - last[1])) - abs(x - last[0]) > self.LOAD_STEP:
            if self._saved and abs(m - self._saved[1]) < max(60, 0.15 * m):
                self.sign, self._saved = self._saved[0], None  # pulse ended
            else:
                if self.sign is not None:
                    self._saved = (self.sign, last[1])
                self.sign = None
            self._votes, self._anchor = [], (now, x, m)
            return self.sign
        if self._anchor is None or now - self._anchor[0] > self.MAX_AGE:
            self._anchor = (now, x, m)
            return self.sign
        dx, dm = x - self._anchor[1], m - self._anchor[2]
        if abs(dx) >= self.MIN_DX:
            ratio = dm / dx
            if 0.6 <= abs(ratio) <= 1.4:
                self._votes = (self._votes + [-1 if ratio > 0 else 1])[-5:]
                total = sum(self._votes)
                if len(self._votes) >= 3 and abs(total) >= 0.6 * len(self._votes):
                    self.sign, self._saved = (1 if total > 0 else -1), None
            self._anchor = (now, x, m)
        return self.sign
