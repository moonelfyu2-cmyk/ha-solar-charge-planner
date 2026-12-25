import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "logic", Path(__file__).parents[1] / "custom_components/solar_charge_planner/logic.py")
logic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(logic)

CFG = dict(capacity_wh=858, efficiency=0.85, forecast_margin=0.8,
           min_power=80, max_power=650, start_surplus=150)
T = datetime(2026, 12, 25, 9, 0)


def test_grid_plan():
    assert logic.grid_plan(20, 100, 0, 2, CFG) == (404, 100)
    power, target = logic.grid_plan(30, 100, 300, 2, CFG)
    assert power == 233 and 76 <= target <= 77
    assert logic.grid_plan(60.5, 100, 900, 2, CFG) == (0, 60)
    assert logic.grid_plan(0, 100, 0, 0.5, CFG) == (650, 100)


def test_forecast_integral():
    points = [(T + timedelta(minutes=15 * i), 1000) for i in range(8)]
    assert logic.forecast_wh(points, T, T + timedelta(hours=1)) == 1000


def test_signed_grid():
    assert logic.signed_grid([150, 150], 0, 0, 300) == 300      # night: import
    assert logic.signed_grid([500, 500], 1300, 0, 300) == -1000  # export
    assert logic.signed_grid([800, 800], 200, 0, 1900) == 1600   # import


def test_hysteresis():
    c = logic.SurplusController()
    assert c.update(T, 400, CFG) is None
    assert c.update(T + timedelta(minutes=3), 405, CFG) == 400
    assert c.update(T + timedelta(minutes=4), 0, CFG) == 80
    assert c.update(T + timedelta(minutes=9), 0, CFG) is None


def run_detector(meter_of_pv, spikes=()):
    import random
    random.seed(1)
    d = logic.DirectionDetector()
    seen = []
    for i in range(180):  # one hour at 20 s, PV per leg rising 200 -> 740 W
        pv = 200 + 3 * i
        m = meter_of_pv(pv) + random.uniform(-10, 10) + (900 if i in spikes else 0)
        seen.append(d.update(T + timedelta(seconds=20 * i), abs(m), pv))
    return seen


def test_detects_export_and_import():
    assert run_detector(lambda pv: pv - 60)[-1] == -1
    assert run_detector(lambda pv: 900 - pv)[-1] == 1


def test_short_load_pulses_are_filtered():
    seen = run_detector(lambda pv: pv - 60, spikes={60, 61, 100, 140})
    assert set(seen[60:]) == {-1}


def test_long_load_step_is_not_trusted():
    seen = run_detector(lambda pv: pv - 60, spikes=set(range(90, 120)))
    assert seen[89] == -1 and seen[100] != -1 and seen[-1] == -1
