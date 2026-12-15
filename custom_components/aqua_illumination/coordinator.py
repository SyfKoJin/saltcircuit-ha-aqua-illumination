"""Koordinator: haelt die BLE-Verbindung zum Geraet und liest alle POLL_SECONDS den Status."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import decode
from . import protocol as p
from .client import Session, dump_attributes, read_attributes, write_attribute
from .const import CONF_ADDRESS, CONF_KEEP_CONNECTED, CONF_SERIAL, DOMAIN, POLL_SECONDS

_LOGGER = logging.getLogger(__name__)


class MobiusCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.data[CONF_SERIAL]}",
                         update_interval=timedelta(seconds=POLL_SECONDS))
        self.address: str = entry.data[CONF_ADDRESS]
        self.serial: str = entry.data[CONF_SERIAL]
        self.identity: dict[str, Any] | None = None
        self._client: BleakClientWithServiceCache | None = None
        self._session: Session | None = None
        self._lock = asyncio.Lock()

    # --- Schalter "Verbindung halten" ---------------------------------------
    @property
    def keep_connected(self) -> bool:
        return self.config_entry.options.get(CONF_KEEP_CONNECTED, True)

    async def async_set_keep_connected(self, value: bool) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry, options={**self.config_entry.options, CONF_KEEP_CONNECTED: value})
        if not value:
            async with self._lock:
                await self._disconnect()
        await self.async_request_refresh()

    # --- Verbindung -----------------------------------------------------------
    def _on_disconnect(self, _client: Any) -> None:
        _LOGGER.debug("%s: Verbindung getrennt", self.serial)
        self._client = self._session = None

    async def _disconnect(self) -> None:
        client, self._client, self._session = self._client, None, None
        if client is not None:
            try:
                await client.disconnect()
            except (BleakError, TimeoutError, OSError):
                pass

    async def _ensure_connected(self) -> Session:
        if self._client is not None and self._client.is_connected and self._session is not None:
            return self._session
        await self._disconnect()
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if device is None:
            raise UpdateFailed("Geraet in keinem Adapter/Proxy in Reichweite (Mobius-App geschlossen?)")
        client = await establish_connection(
            BleakClientWithServiceCache, device, self.name, disconnected_callback=self._on_disconnect,
            max_attempts=3,
            ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True) or device)
        session = Session(client)
        try:
            await session.start()
            if self.identity is None:
                self.identity = decode.parse_identity(await read_attributes(session, decode.IDENTITY_REQUEST))
        except BaseException:
            await client.disconnect()
            raise
        self._client, self._session = client, session
        return session

    # --- Poll -------------------------------------------------------------------
    async def _async_update_data(self) -> dict[str, Any]:
        async with self._lock:
            if not self.keep_connected:
                if self.identity is None:  # einmalig verbinden, damit Identitaet (Firmware, Flussbereich) bekannt ist
                    try:
                        await self._ensure_connected()
                    except (BleakError, TimeoutError, OSError, ConnectionError, p.ProtocolError) as err:
                        raise UpdateFailed(f"{type(err).__name__}: {err}") from err
                await self._disconnect()
                return {"paused": True, **{k: None for k in ("motor_speed", "power", "flow", "error", "override")}}
            try:
                session = await self._ensure_connected()
                values = await read_attributes(session, decode.STATUS_REQUEST)
            except UpdateFailed:
                raise
            except (BleakError, TimeoutError, OSError, ConnectionError, p.ProtocolError) as err:
                await self._disconnect()
                raise UpdateFailed(f"{type(err).__name__}: {err}") from err
        data = decode.parse_status(values, bool(self.identity and self.identity["flow_trusted"]))
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        data["rssi"] = info.rssi if info else None
        data["paused"] = False
        return data

    # --- Dump (nur lesen) ---------------------------------------------------------
    async def async_dump(self) -> dict[str, Any]:
        async with self._lock:
            session = await self._ensure_connected()
            try:
                return await dump_attributes(session)
            finally:
                if not self.keep_connected:
                    await self._disconnect()

    # --- Steuerung: Futtermodus (Szene 1) -------------------------------------------
    async def _write_and_read_scene(self, attr: int, value: bytes) -> dict[str, Any]:
        async with self._lock:
            session = await self._ensure_connected()
            try:
                await write_attribute(session, attr, value)
                await asyncio.sleep(1)
                return decode.parse_scene(await read_attributes(session, decode.SCENE_REQUEST))
            finally:
                if not self.keep_connected:
                    await self._disconnect()

    async def async_start_feed_mode(self, seconds: int) -> dict[str, Any]:
        """Futtermodus fuer `seconds` starten (die Pumpe kehrt danach selbst zum Zeitplan zurueck)."""
        payload = decode.feed_mode_payload(seconds)
        try:
            return await self._write_and_read_scene(decode.ATTR_CURRENT_SCENE, payload)
        finally:
            await self.async_request_refresh()

    async def async_resume_schedule(self) -> dict[str, Any]:
        """Laufende Szene beenden: OperationState = Schedule."""
        try:
            return await self._write_and_read_scene(decode.ATTR_OPERATION_STATE, bytes([decode.OPERATION_SCHEDULE]))
        finally:
            await self.async_request_refresh()

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        async with self._lock:
            await self._disconnect()
