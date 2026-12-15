"""SaltCircuit – Aqua Illumination (inoffiziell): Sensoren fuer AquaIllumination-Pumpen (Orbit/Nero/Axis)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import voluptuous as vol
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.typing import ConfigType

from . import protocol as p
from .client import Session, dump_attributes
from . import decode
from .const import CONF_ADDRESS, DOMAIN, SERVICE_DUMP, SERVICE_FEED_START, SERVICE_RESUME
from .coordinator import MobiusCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
SCHEMA = vol.Schema({vol.Optional("address"): str})
FEED_SCHEMA = vol.Schema({
    vol.Optional("address"): str,
    vol.Optional("duration", default=decode.FEED_DEFAULT_SECONDS):
        vol.All(vol.Coerce(int), vol.Range(min=decode.FEED_MIN_SECONDS, max=decode.FEED_MAX_SECONDS)),
})

type AquaIlluminationConfigEntry = ConfigEntry[MobiusCoordinator]


def _is_mobius(info: bluetooth.BluetoothServiceInfoBleak) -> bool:
    return (info.name or "").upper() == "MOBIUS" or p.SERVICE_UUID in [u.lower() for u in info.service_uuids]


def _write(path: str, data: dict) -> None:
    Path(path).write_text(json.dumps(data, indent=1))


async def _dump_adhoc(hass: HomeAssistant, info: bluetooth.BluetoothServiceInfoBleak) -> dict:
    """Dump eines Geraets ohne eingerichteten Eintrag (kurze Verbindung)."""
    client = await establish_connection(
        BleakClientWithServiceCache, info.device, info.name or info.address, max_attempts=4,
        ble_device_callback=lambda: bluetooth.async_ble_device_from_address(hass, info.address, True) or info.device)
    try:
        session = Session(client)
        await session.start()
        return await dump_attributes(session)
    finally:
        await client.disconnect()


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def _handle_dump(call: ServiceCall) -> dict:
        wanted = call.data.get("address", "").upper()
        coordinators = {e.runtime_data.address.upper(): e.runtime_data
                        for e in hass.config_entries.async_loaded_entries(DOMAIN) if CONF_ADDRESS in e.data}
        todo: dict[str, object] = {a: c for a, c in coordinators.items() if not wanted or a == wanted}
        for info in bluetooth.async_discovered_service_info(hass, connectable=True):
            a = info.address.upper()
            if _is_mobius(info) and a not in coordinators and (not wanted or a == wanted):
                todo[a] = info
        if not todo:
            raise HomeAssistantError("Kein Mobius-Geraet gefunden (Mobius-App auf dem Handy schliessen!)")
        out: dict[str, dict] = {}
        for address, target in todo.items():
            try:
                result = (await target.async_dump() if isinstance(target, MobiusCoordinator)
                          else await _dump_adhoc(hass, target))
                await hass.async_add_executor_job(
                    _write, hass.config.path(f"aqua_illumination_dump_{address.replace(':', '')}.json"), result)
                out[address] = result
            except Exception as err:  # noqa: BLE001 - Diagnose-Dienst: Fehler im Ergebnis zeigen
                _LOGGER.exception("Dump von %s fehlgeschlagen", address)
                out[address] = {"error": f"{type(err).__name__}: {err}"}
        return out

    hass.services.async_register(DOMAIN, SERVICE_DUMP, _handle_dump, schema=SCHEMA,
                                 supports_response=SupportsResponse.ONLY)

    def _target(call: ServiceCall) -> MobiusCoordinator:
        wanted = call.data.get("address", "").upper()
        found = [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)
                 if CONF_ADDRESS in e.data and (not wanted or e.runtime_data.address.upper() == wanted)]
        if len(found) != 1:
            raise HomeAssistantError("Genau ein Geraet noetig: 'address' angeben" if found else "Kein eingerichtetes Geraet")
        return found[0]

    async def _handle_feed(call: ServiceCall) -> dict:
        try:
            return await _target(call).async_start_feed_mode(call.data["duration"])
        except (ConnectionError, TimeoutError, OSError, p.ProtocolError) as err:
            raise HomeAssistantError(f"Futtermodus nicht gestartet: {err}") from err

    async def _handle_resume(call: ServiceCall) -> dict:
        try:
            return await _target(call).async_resume_schedule()
        except (ConnectionError, TimeoutError, OSError, p.ProtocolError) as err:
            raise HomeAssistantError(f"Zeitplan nicht fortgesetzt: {err}") from err

    hass.services.async_register(DOMAIN, SERVICE_FEED_START, _handle_feed, schema=FEED_SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_RESUME, _handle_resume, schema=SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AquaIlluminationConfigEntry) -> bool:
    if CONF_ADDRESS not in entry.data:  # alter 0.1.0-Eintrag ohne Geraet: nichts zu tun, kann geloescht werden
        return True
    coordinator = MobiusCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()  # nicht erreichbar -> ConfigEntryNotReady, HA versucht es erneut
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AquaIlluminationConfigEntry) -> bool:
    if CONF_ADDRESS not in entry.data:
        return True
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
