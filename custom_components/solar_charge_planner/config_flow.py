from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import *  # noqa: F403


def _entity(domain, multiple=False):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain, multiple=multiple))


def _schema(cur: dict) -> vol.Schema:
    def key(cls, name, default=None):
        value = cur.get(name, default)
        return cls(name) if value is None else cls(name, description={"suggested_value": value})

    fields = {
        key(vol.Required, CONF_SOC): _entity("sensor"),
        key(vol.Required, CONF_POWER): _entity("number"),
        key(vol.Required, CONF_RESERVE): _entity("number"),
        key(vol.Required, CONF_MAX_SOC): _entity("number"),
        key(vol.Optional, CONF_RESERVE_SWITCH): _entity("switch"),
        key(vol.Required, CONF_PV): _entity("sensor", True),
        key(vol.Required, CONF_GRID): _entity("sensor", True),
        vol.Required(CONF_SIGNED, default=cur.get(CONF_SIGNED, False)): selector.BooleanSelector(),
        key(vol.Required, CONF_FORECAST): _entity("sensor"),
        key(vol.Optional, CONF_AC_IN): _entity("sensor"),
        key(vol.Optional, CONF_AC_OUT): _entity("sensor"),
        key(vol.Optional, CONF_NOTIFY): selector.TextSelector(),
    }
    for name, default in DEFAULTS.items():
        fields[vol.Required(name, default=cur.get(name, default))] = vol.Coerce(type(default))
    return vol.Schema(fields)


class PlannerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="Solar Charge Planner", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return PlannerOptionsFlow()


class PlannerOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            # Optional fields cleared by the user must not fall back to old data.
            for name in (CONF_AC_IN, CONF_AC_OUT, CONF_NOTIFY, CONF_RESERVE_SWITCH):
                user_input.setdefault(name, None)
            return self.async_create_entry(data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current))
