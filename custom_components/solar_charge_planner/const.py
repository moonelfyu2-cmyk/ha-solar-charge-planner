from datetime import time

DOMAIN = "solar_charge_planner"
PLATFORMS = ["select", "switch", "sensor"]

# (start, end) windows. Edit here to change the daily schedule.
DECIDE_AT = time(7, 0)
SUN_WINDOW = (time(8, 30), time(13, 30))  # forecast window used to pick the mode
GRID_WINDOW = (time(11, 0), time(13, 0))  # must match the schedule in the EcoFlow app
SURPLUS_WINDOWS = {
    "sunny": [(time(7, 30), time(8, 30)), (time(13, 30), time(15, 30))],
    "cloudy": [(time(7, 30), time(11, 0)), (time(13, 0), time(15, 30))],
}
EV_WINDOWS = {"sunny": (time(8, 30), time(13, 30)), "cloudy": (time(11, 0), time(13, 0))}

# Required entities (single), power sensors (multiple), optional entities
CONF_SOC = "soc"
CONF_POWER = "charge_power"
CONF_RESERVE = "backup_reserve"
CONF_MAX_SOC = "max_charge"
CONF_RESERVE_SWITCH = "reserve_switch"
CONF_PV = "pv_sensors"
CONF_GRID = "grid_sensors"
CONF_FORECAST = "forecast"
CONF_SIGNED = "grid_signed"
CONF_AC_IN = "ac_in"
CONF_AC_OUT = "ac_out"
CONF_NOTIFY = "notify_service"
CONF_BATTERY_LEG = "battery_leg"

SAMPLE_SECONDS = 20

DEFAULTS = {
    "capacity_wh": 858,
    "efficiency": 0.85,
    "forecast_margin": 0.8,
    "min_power": 80,
    "max_power": 650,
    "start_surplus": 150,
    "base_load": 120,
    "ev_power": 1600,
    "sunny_wh": 6000,
    "battery_leg": 1,  # which grid sensor (1, 2) the battery is on, 0 = unknown
}
