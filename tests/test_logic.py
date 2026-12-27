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


def test_hysteresis():
    c = logic.SurplusController()
    assert c.update(T, 400, CFG) is None
    assert c.update(T + timedelta(minutes=3), 405, CFG) == 400
    assert c.update(T + timedelta(minutes=4), 0, CFG) == 80
    assert c.update(T + timedelta(minutes=9), 0, CFG) is None




def feed(samples):
    e = logic.GridEstimator()
    return [e.update((abs(a), abs(b)), (pv, pv)) for a, b, pv in samples]


def test_night_is_import():
    out = feed([(60, 50, 0)] * 30)
    assert out[-1][0] == 110 and not out[-1][1]


def test_export_then_ev_start_and_stop():
    # load 100 W per leg, PV 1000 W per leg; EV adds 800 W per leg
    samples = [(100, 100, 0)] * 10 + [(100 - 10 * i, 100 - 10 * i, 20 * i) for i in range(50)]
    samples += [(-900, -900, 1000)] * 20 + [(-100, -100, 1000)] * 30 + [(-900, -900, 1000)] * 30
    out = feed(samples)
    assert out[75][0] == -1800 and not out[75][1]
    assert out[105][0] == -200 and out[105][1]
    assert out[-1][0] == -1800 and not out[-1][1]


def test_short_pulse_on_one_leg_is_ignored():
    e = logic.GridEstimator(pulse_leg=1)
    out = [e.update((60 + (1000 if 20 <= i < 23 else 0), 50), (0, 0)) for i in range(45)]
    assert all(x[0] == 110 for x in out if x)
