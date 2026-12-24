from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.components.sensor import SensorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([StatusSensor(entry)])


class StatusSensor(SensorEntity):
    """Current state, with every intermediate value as attributes."""

    _attr_has_entity_name = True
    _attr_translation_key = "status"
    _attr_should_poll = False

    def __init__(self, entry):
        self._planner = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Solar Charge Planner")

    async def async_added_to_hass(self):
        self._planner.add_listener(self.async_write_ha_state)

    @property
    def native_value(self):
        return self._planner.data["status"]

    @property
    def extra_state_attributes(self):
        return {k: v for k, v in self._planner.data.items() if k != "status"}
