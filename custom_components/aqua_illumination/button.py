"""Tasten: Futtermodus starten, Zeitplan fortsetzen (Szene beenden)."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c: MobiusCoordinator = entry.runtime_data
    async_add_entities([FeedModeButton(c), ResumeScheduleButton(c), ClearOverrideButton(c)])


class _Base(AquaIlluminationEntity, ButtonEntity):
    async def _run(self, coro) -> None:
        try:
            await coro
        except (ConnectionError, TimeoutError, OSError) as err:
            raise HomeAssistantError(f"Befehl fehlgeschlagen: {err}") from err


class FeedModeButton(_Base):
    _attr_translation_key = "feed_start"
    _attr_icon = "mdi:fish"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "feed_start")

    async def async_press(self) -> None:
        await self._run(self.coordinator.async_start_feed_mode(self.coordinator.feed_duration))


class ResumeScheduleButton(_Base):
    _attr_translation_key = "resume"
    _attr_icon = "mdi:calendar-refresh"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "resume")

    async def async_press(self) -> None:
        await self._run(self.coordinator.async_resume_schedule())


class ClearOverrideButton(_Base):
    _attr_translation_key = "clear_override"
    _attr_icon = "mdi:hand-back-right-off"

    def __init__(self, coordinator: MobiusCoordinator) -> None:
        super().__init__(coordinator, "clear_override")

    async def async_press(self) -> None:
        await self._run(self.coordinator.async_clear_override())
