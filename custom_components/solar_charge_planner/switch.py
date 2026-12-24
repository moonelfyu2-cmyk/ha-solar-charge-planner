from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EnableSwitch(entry)])


class EnableSwitch(SwitchEntity, RestoreEntity):
    """Master switch. Off by default: nothing is written while it is off."""

    _attr_has_entity_name = True
    _attr_translation_key = "enabled"

    def __init__(self, entry):
        self._planner = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_enabled"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Solar Charge Planner")

    async def async_added_to_hass(self):
        last = await self.async_get_last_state()
        self._planner.enabled = bool(last and last.state == "on")

    @property
    def is_on(self):
        return self._planner.enabled

    async def async_turn_on(self, **kwargs):
        self._planner.enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._planner.enabled = False
        self.async_write_ha_state()
