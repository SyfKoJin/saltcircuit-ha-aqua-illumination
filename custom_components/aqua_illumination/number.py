"""Zahl 'Futtermodus-Dauer' (Sekunden): wird beim Druck auf 'Futtermodus starten' verwendet."""
from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import decode
from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([FeedDurationNumber(entry.runtime_data)])


class FeedDurationNumber(AquaIlluminationEntity, RestoreNumber):
    _attr_translation_key = "feed_duration"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = decode.FEED_MIN_SECONDS
    _attr_native_max_value = decode.FEED_MAX_SECONDS
    _attr_native_step = 10
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "feed_duration")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self.coordinator.feed_duration = int(last.native_value)

    @property
    def available(self) -> bool:  # reine Einstellung, auch ohne Verbindung bedienbar
        return True

    @property
    def native_value(self) -> float:
        return self.coordinator.feed_duration

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.feed_duration = int(value)
        self.async_write_ha_state()
