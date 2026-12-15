"""Binaersensor: Pumpe laeuft rueckwaerts."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ReverseBinarySensor(entry.runtime_data)])


class ReverseBinarySensor(AquaIlluminationEntity, BinarySensorEntity):
    _attr_translation_key = "reverse"
    _attr_icon = "mdi:rotate-left"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "reverse")

    @property
    def is_on(self) -> bool | None:
        return (self.coordinator.data or {}).get("reverse")
