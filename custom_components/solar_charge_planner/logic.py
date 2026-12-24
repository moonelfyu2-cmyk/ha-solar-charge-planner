"""Pure decision logic. No Home Assistant imports, so it can be unit tested."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from itertools import product
from math import floor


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


def grid_power_plan(soc, max_soc, pv_wh, hours_left, cfg) -> int:
    """Charge power for the grid window, so the battery is full today."""
    need = max(0.0, max_soc - soc) / 100 * cfg["capacity_wh"] / cfg["efficiency"]
    gap = max(0.0, need - pv_wh * cfg["forecast_margin"])
    power = gap / max(hours_left, 0.25)
    return int(min(cfg["max_power"], max(cfg["min_power"], round(power))))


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
