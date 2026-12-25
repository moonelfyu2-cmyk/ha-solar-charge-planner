"""Reads entities every 20 seconds and writes charge power / backup reserve."""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, time, timedelta
from math import floor

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import *  # noqa: F403
from .logic import (DirectionDetector, SurplusController, correction_factor, forecast_wh, grid_power_plan,
                    in_window, signed_grid)

_LOGGER = logging.getLogger(__name__)


class Planner:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf = {**entry.data, **entry.options}
        self.cfg = {key: self.conf.get(key, value) for key, value in DEFAULTS.items()}
        self.enabled = False
        self.override = "auto"
        self.mode: str | None = None
        self.data: dict = {"status": "disabled"}
        self.listeners: list = []
        self._day = None
        self._plan_key = None
        self._plan_power = None
        self._hold = None
        self._surplus = SurplusController()
        self._pv_history: deque = deque(maxlen=360)
        self._surplus_history: deque = deque(maxlen=9)  # 3 minutes
        self._base_load = self.cfg["base_load"]
        self._detectors = [DirectionDetector() for _ in self.conf[CONF_GRID]]
        self._written: dict = {}
        self._net = None
        self._charge_now = 0.0
        self._reserve_sent = False  # backup reserve command sent for this charge
        self._off_sent = None  # when "backup reserve off" was last sent in this grid window

    def start(self) -> None:
        self.entry.async_on_unload(
            async_track_time_interval(self.hass, self.tick, timedelta(seconds=SAMPLE_SECONDS)))

    # ---- reading -------------------------------------------------------
    def _num(self, entity_id) -> float | None:
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = state.attributes.get("unit_of_measurement")
        return value * 1000 if unit == "kW" else value

    def _sum(self, ids) -> list[float] | None:
        values = [self._num(i) for i in ids]
        return None if any(v is None for v in values) else values

    def _forecast(self) -> list:
        state = self.hass.states.get(self.conf[CONF_FORECAST])
        watts = state.attributes.get("watts") if state else None
        points = []
        for key, value in (watts or {}).items():
            at = key if isinstance(key, datetime) else dt_util.parse_datetime(str(key))
            if at:
                points.append((dt_util.as_local(at), float(value)))
        return points

    # ---- decisions -----------------------------------------------------
    async def _decide_mode(self, now: datetime) -> None:
        points = self._forecast()
        if not points and now.time() < time(7, 15):
            return  # forecast may still be loading
        start, end = (now.replace(hour=t.hour, minute=t.minute, second=0) for t in SUN_WINDOW)
        energy = forecast_wh(points, start, end)
        self.mode = "sunny" if energy >= self.cfg["sunny_wh"] else "cloudy"
        self.data["forecast_window_kwh"] = round(energy / 1000, 1)
        service = self.conf.get(CONF_NOTIFY)
        if service and self.override == "auto":
            ev = "8:30-13:30" if self.mode == "sunny" else "11:00-13:00"
            text = f"今天按{'晴天' if self.mode == 'sunny' else '阴天'}运行，电动车请设 {ev}。"
            text += f"预测 {energy / 1000:.1f} kWh。" if points else "没有取到预报。"
            domain, name = service.split(".", 1)
            await self._call(domain, name, {"title": "充电计划", "message": text})

    def _measure(self, now, mode, soc, max_soc, pv, grid) -> None:
        """Update charge power and signed grid power on every sample."""
        charge = 0.0
        app_charging = (in_window(now.time(), GRID_WINDOW) and soc is not None
                        and max_soc is not None and soc < max_soc)
        if self._surplus.charging or app_charging:
            charge = self._num(self.conf[CONF_POWER]) or 0.0
        ac_in = self._num(self.conf.get(CONF_AC_IN))
        ac_out = self._num(self.conf.get(CONF_AC_OUT))
        if ac_in is not None and ac_out is not None:
            charge = max(0.0, ac_in - ac_out)
        self._charge_now = charge
        self._net = None
        if pv is None or grid is None:
            return
        if self.conf.get(CONF_SIGNED):
            self._net = sum(grid)
            return

        meters = [abs(g) for g in grid]
        legs = pv if len(pv) == len(meters) else [sum(pv) / len(meters)] * len(meters)
        signs = []
        for i, detector in enumerate(self._detectors):
            own = charge if self.cfg["battery_leg"] == i + 1 else 0.0
            signs.append(detector.update(now, meters[i], legs[i], own))
        ev = 0
        if mode and in_window(now.time(), EV_WINDOWS[mode]):
            ev = self.cfg["ev_power"]
        if None not in signs:
            self._net = sum(s * m for s, m in zip(signs, meters))
            self.data["direction_source"] = "correlation"
        else:  # fall back to the house-load guess
            self._net = signed_grid(meters, sum(pv), charge, self._base_load + ev)
            self.data["direction_source"] = "load_guess"
        self.data["leg_signs"] = signs
        load = sum(pv) + self._net - charge - ev
        if None not in signs and 0 <= load <= 1500:  # learn only from measured directions
            self._base_load = 0.99 * self._base_load + 0.01 * load

    def _plan_grid(self, now, mode, soc, max_soc) -> int:
        points = self._forecast()
        past = now - timedelta(hours=2)
        actual = sum(w for at, w in self._pv_history if at >= past) * SAMPLE_SECONDS / 3600
        samples = [at for at, _ in self._pv_history if at >= past]
        k = 1.0
        if len(samples) >= 180:
            k = correction_factor(actual, forecast_wh(points, samples[0], now))

        def usable(_at, watts):
            value = min(self.cfg["max_power"], watts * k - self._base_load)
            return value if value >= self.cfg["min_power"] else 0

        pv_wh = 0.0
        for window in SURPLUS_WINDOWS[mode]:
            if window[0] >= GRID_WINDOW[1]:
                start, end = (now.replace(hour=t.hour, minute=t.minute, second=0) for t in window)
                pv_wh += forecast_wh(points, start, end, usable)
        end = now.replace(hour=GRID_WINDOW[1].hour, minute=GRID_WINDOW[1].minute, second=0)
        hours = (end - now).total_seconds() / 3600
        self.data.update(correction=round(k, 2), afternoon_surplus_wh=round(pv_wh))
        return grid_power_plan(soc, max_soc, pv_wh, hours, self.cfg)

    # ---- writing -------------------------------------------------------
    async def _call(self, domain, service, data) -> bool:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
            return True
        except Exception as err:  # keep the loop alive, retry next minute
            _LOGGER.warning("%s.%s failed: %s", domain, service, err)
            return False

    async def _reserve_off(self) -> None:
        """The app's scheduled charge only runs with backup reserve switched off."""
        entity_id = self.conf.get(CONF_RESERVE_SWITCH)
        if not entity_id:
            self.data["warning"] = "no backup reserve switch configured: scheduled charge may not start"
            return
        now = dt_util.utcnow()
        state = self.hass.states.get(entity_id)
        # Always send once per window; repeat each minute while it still reads "on".
        if self._off_sent and (now - self._off_sent < timedelta(seconds=60)
                               or state is None or state.state != "on"):
            return
        if await self._call("switch", "turn_off", {"entity_id": entity_id}):
            self._off_sent = now

    async def _set(self, entity_id, value, tolerance=0, force=False) -> bool:
        state = self.hass.states.get(entity_id)
        current = self._num(entity_id)
        if state is None or current is None:
            return False
        value = max(state.attributes.get("min", value), min(state.attributes.get("max", value), value))
        now = dt_util.utcnow()
        last = self._written.get(entity_id)
        # At most one command per minute, unless the value we want has changed a lot.
        if not force and last and now - last[0] < timedelta(seconds=60) and abs(last[1] - value) <= tolerance:
            return False
        if force or abs(current - value) > tolerance:
            self._written[entity_id] = (now, value)
            return await self._call("number", "set_value", {"entity_id": entity_id, "value": value})
        return False

    # ---- main loop -----------------------------------------------------
    async def tick(self, now: datetime | None = None) -> None:
        now = dt_util.as_local(now) if now else dt_util.now()
        if self._day != now.date():
            self._day, self.mode, self._plan_key = now.date(), None, None
            self._hold = None
            self._surplus.reset()
        pv = self._sum(self.conf[CONF_PV])
        if pv is not None:
            self._pv_history.append((now, sum(pv)))
        if self.mode is None and now.time() >= DECIDE_AT:
            await self._decide_mode(now)
        # Never show values left over from an earlier sample.
        for key in ("surplus_w", "grid_w", "target_w", "direction_source", "leg_signs"):
            self.data[key] = None
        mode = self.override if self.override != "auto" else self.mode
        self._measure(now, mode, self._num(self.conf[CONF_SOC]),
                      self._num(self.conf[CONF_MAX_SOC]), pv, self._sum(self.conf[CONF_GRID]))
        if self._net is not None:
            self.data["grid_w"] = round(self._net)
        await self._control(now, pv)
        for listener in self.listeners:
            listener()

    async def _control(self, now, pv) -> None:
        mode = self.override if self.override != "auto" else self.mode
        soc = self._num(self.conf[CONF_SOC])
        max_soc = self._num(self.conf[CONF_MAX_SOC])
        self.data["mode"] = mode
        self.data.pop("warning", None)
        if not in_window(now.time(), GRID_WINDOW):
            self._off_sent = None
        if not self.enabled or mode is None or soc is None or max_soc is None:
            self.data["status"] = "disabled" if not self.enabled else "waiting"
            self._surplus.reset()
            self._hold = None
            self._reserve_sent = False
            return

        if in_window(now.time(), GRID_WINDOW):
            # The EcoFlow app schedule does the charging; only set the power.
            self._reserve_sent = False
            self._surplus.reset()
            self._hold = None
            if self._plan_key != (now.hour, mode):
                self._plan_key = (now.hour, mode)
                self._plan_power = self._plan_grid(now, mode, soc, max_soc)
            self.data.update(status="grid", target_w=self._plan_power)
            await self._reserve_off()
            await self._set(self.conf[CONF_POWER], self._plan_power)
            return

        power = None
        active = any(in_window(now.time(), w) for w in SURPLUS_WINDOWS[mode])
        if active and self._net is not None and soc < max_soc:
            self._surplus_history.append(self._charge_now - self._net)
            surplus = sorted(self._surplus_history)[len(self._surplus_history) // 2]  # median
            self.data["surplus_w"] = round(surplus)
            power = self._surplus.update(now, surplus, self.cfg)
        else:
            self._surplus.reset()
            self._surplus_history.clear()

        if power is not None:
            self._hold = None
            self.data.update(status="surplus", target_w=power)
            await self._set(self.conf[CONF_POWER], power, tolerance=30)
            if not self._reserve_sent:
                self._reserve_sent = await self._set(self.conf[CONF_RESERVE], max_soc, force=True)
            else:
                await self._set(self.conf[CONF_RESERVE], max_soc)
        else:
            self._reserve_sent = False
            if self._hold is None:
                self._hold = floor(soc)
            self.data["status"] = "stopped"
            await self._set(self.conf[CONF_RESERVE], self._hold)

    @callback
    def add_listener(self, listener) -> None:
        self.listeners.append(listener)
