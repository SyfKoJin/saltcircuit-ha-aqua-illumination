"""Schalter 'Verbindung halten': aus = Verbindung frei fuer die Mobius-App."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([KeepConnectedSwitch(entry.runtime_data)])


class KeepConnectedSwitch(AquaIlluminationEntity, SwitchEntity):
    _attr_translation_key = "keep_connected"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "keep_connected")

    @property
    def available(self) -> bool:  # bleibt bedienbar, auch wenn die Verbindung pausiert/getrennt ist
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.keep_connected

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_keep_connected(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_keep_connected(False)
