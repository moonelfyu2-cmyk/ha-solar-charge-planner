from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([StatusSensor(entry), ValueSensor(entry, "mode"), ValueSensor(entry, "target_soc", "%")] +
                       [ValueSensor(entry, k, "W") for k in ("target_w", "surplus_w", "grid_w")])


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


class ValueSensor(StatusSensor):
    """One value of the planner as its own entity, so it gets history."""

    def __init__(self, entry, key, unit=None):
        super().__init__(entry)
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        if unit:
            self._attr_native_unit_of_measurement = unit
            self._attr_state_class = SensorStateClass.MEASUREMENT
        if unit == "W":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return self._planner.data.get(self._key)

    @property
    def extra_state_attributes(self):
        return None
