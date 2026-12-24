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
    assert logic.grid_power_plan(20, 100, 0, 2, CFG) == 404
    assert logic.grid_power_plan(30, 100, 300, 2, CFG) == 233
    assert logic.grid_power_plan(100, 100, 0, 2, CFG) == 80
    assert logic.grid_power_plan(0, 100, 0, 0.5, CFG) == 650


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
