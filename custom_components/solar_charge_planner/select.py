from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ModeSelect(entry)])


class ModeSelect(SelectEntity, RestoreEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "mode"
    _attr_options = ["auto", "sunny", "cloudy"]

    def __init__(self, entry):
        self._planner = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_mode"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Solar Charge Planner")

    async def async_added_to_hass(self):
        last = await self.async_get_last_state()
        if last and last.state in self._attr_options:
            self._planner.override = last.state

    @property
    def current_option(self):
        return self._planner.override

    async def async_select_option(self, option):
        self._planner.override = option
        self.async_write_ha_state()
