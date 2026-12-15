"""Firmware-Update-Anzeige: meldet nur, ob die Mobius-Cloud eine neuere Firmware kennt (kein Installieren)."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.components.update import UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity

_LOGGER = logging.getLogger(__name__)

# Nach der Mobius-Doku: Orbit/Nero/Axis = Image 4 (AiPumpKw41); Antwort enthaelt version/url nur bei neuerer Firmware
CHECK_URL = "https://cloud.mobius.app/firmware/mobius/check"
IMAGE_AI_PUMP = 4
CHECK_EVERY = timedelta(hours=12)
SCAN_INTERVAL = CHECK_EVERY


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([FirmwareUpdate(entry.runtime_data, hass)], update_before_add=True)


class FirmwareUpdate(AquaIlluminationEntity, UpdateEntity):
    """Nur Anzeige: keine Install-Funktion (Firmware-Update ueber die Mobius-App)."""

    _attr_translation_key = "firmware_update"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True

    def __init__(self, coordinator: MobiusCoordinator, hass: HomeAssistant) -> None:
        super().__init__(coordinator, "firmware_update")
        self._hass = hass
        self._latest: str | None = None
        self._release_url: str | None = None

    @property
    def available(self) -> bool:  # Firmware ist nach dem ersten Kontakt bekannt, auch bei pausierter Verbindung
        return self.coordinator.identity is not None

    @property
    def installed_version(self) -> str | None:
        return (self.coordinator.identity or {}).get("firmware")

    @property
    def latest_version(self) -> str | None:
        return self._latest or self.installed_version  # unbekannt/neueste = installierte Version -> kein Update

    @property
    def release_url(self) -> str | None:
        return self._release_url

    async def async_update(self) -> None:
        version = self.installed_version
        if not version:
            return
        try:
            session = async_get_clientsession(self._hass)
            async with session.get(CHECK_URL, params={"version": version, "image": IMAGE_AI_PUMP, "format": "json"},
                                   timeout=15) as resp:
                resp.raise_for_status()
                data: dict[str, Any] = await resp.json(content_type=None)
        except Exception as err:  # Cloud nicht erreichbar: Anzeige bleibt wie sie war
            _LOGGER.debug("Firmware-Pruefung fehlgeschlagen: %s", err)
            return
        if isinstance(data, dict) and data.get("version") and data.get("url"):
            self._latest = str(data["version"])
            self._release_url = data.get("changelog") or None
        else:
            self._latest, self._release_url = None, None
