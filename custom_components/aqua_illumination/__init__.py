"""SaltCircuit – Aqua Illumination (inoffiziell). Stufe 0.1: schreibgeschuetzter Dump-Dienst."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import voluptuous as vol
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from . import protocol as p
from .client import Session, dump_attributes
from .const import DOMAIN, SERVICE_DUMP

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema({vol.Optional("address"): str})


def _is_mobius(info: bluetooth.BluetoothServiceInfoBleak) -> bool:
    uuids = [u.lower() for u in info.service_uuids]
    return (info.name or "").upper() == "MOBIUS" or p.SERVICE_UUID in uuids


def _write(path: str, data: dict) -> None:
    Path(path).write_text(json.dumps(data, indent=1))


async def _dump_one(hass: HomeAssistant, info: bluetooth.BluetoothServiceInfoBleak) -> dict:
    address = info.address
    _LOGGER.info("Dump von %s (via %s, RSSI %s)", address, info.source, info.rssi)
    client = await establish_connection(
        BleakClientWithServiceCache, info.device, info.name or address, max_attempts=4,
        ble_device_callback=lambda: bluetooth.async_ble_device_from_address(hass, address, True) or info.device,
    )
    try:
        session = Session(client)
        await session.start()
        result = await dump_attributes(session)
    finally:
        await client.disconnect()
    result.update({
        "address": address, "source": info.source, "rssi": info.rssi,
        "manufacturer_data": {str(k): v.hex() for k, v in info.manufacturer_data.items()},
    })
    await hass.async_add_executor_job(
        _write, hass.config.path(f"aqua_illumination_dump_{address.replace(':', '')}.json"), result)
    return result


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    async def _handle_dump(call: ServiceCall) -> dict:
        wanted = call.data.get("address", "").upper()
        infos = [i for i in bluetooth.async_discovered_service_info(hass, connectable=True)
                 if _is_mobius(i) and (not wanted or i.address.upper() == wanted)]
        if not infos:
            raise HomeAssistantError("Kein Mobius-Geraet in Reichweite eines verbindbaren Adapters/Proxys gefunden "
                                     "(Mobius-App auf dem Handy schliessen!)")
        out: dict[str, dict] = {}
        for info in infos:
            try:
                out[info.address] = await _dump_one(hass, info)
            except Exception as err:  # noqa: BLE001 - Diagnose-Dienst, Fehler im Ergebnis zeigen
                _LOGGER.exception("Dump von %s fehlgeschlagen", info.address)
                out[info.address] = {"error": f"{type(err).__name__}: {err}"}
        return out

    hass.services.async_register(DOMAIN, SERVICE_DUMP, _handle_dump, schema=SCHEMA,
                                 supports_response=SupportsResponse.ONLY)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.services.async_remove(DOMAIN, SERVICE_DUMP)
    return True
