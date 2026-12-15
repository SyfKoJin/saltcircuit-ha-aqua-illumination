"""Koordinator: haelt die BLE-Verbindung zum Geraet und liest alle POLL_SECONDS den Status."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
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
from . import schedule as sch
from .client import Session, dump_attributes, read_attributes, read_schedule, write_attribute, write_schedule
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
        self.schedule: list[dict[str, Any]] | None = None
        self.feed_duration: int = decode.FEED_DEFAULT_SECONDS  # Wert der Zahl-Entitaet 'Futtermodus-Dauer'
        self._schedule_checksum: int | None = None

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
                info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
                scanners = self._scanner_rssi()
                return {"paused": True, "schedule": self.schedule,
                        "rssi": info.rssi if info else None, "scanners": scanners,
                        "best_scanner": next(iter(scanners), None),
                        **{k: None for k in ("motor_speed", "power", "flow", "error", "override")}}
            try:
                session = await self._ensure_connected()
                values = await read_attributes(session, decode.STATUS_REQUEST)
                checksum = decode.parse_status(values, False)["schedule_checksum"]
                if self.schedule is None or checksum != self._schedule_checksum:  # Zeitplan nur bei Aenderung neu lesen
                    elements, checksum = await read_schedule(session)
                    self.schedule, self._schedule_checksum = sch.decode_schedule(elements), checksum
            except UpdateFailed:
                raise
            except (BleakError, TimeoutError, OSError, ConnectionError, p.ProtocolError) as err:
                await self._disconnect()
                raise UpdateFailed(f"{type(err).__name__}: {err}") from err
        data = decode.parse_status(values, bool(self.identity and self.identity["flow_trusted"]))
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        data["rssi"] = info.rssi if info else None
        data["scanners"] = self._scanner_rssi()
        data["best_scanner"] = next(iter(data["scanners"]), None)
        data["paused"] = False
        data["schedule"] = self.schedule
        return data

    def _scanner_rssi(self) -> dict[str, int]:
        """Alle Adapter/Proxys, die das Geraet gerade sehen, mit Signal (staerkster zuerst)."""
        try:
            found = bluetooth.async_scanner_devices_by_address(self.hass, self.address, connectable=True)
        except Exception:  # aeltere HA-Version o. ae.: Diagnose darf nie das Polling stoeren
            return {}
        result = {(d.scanner.name or d.scanner.source): d.advertisement.rssi for d in found}
        return dict(sorted(result.items(), key=lambda kv: kv[1], reverse=True))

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

    async def async_clear_override(self) -> None:
        """Override-Modus (705) auf 'None' setzen. 'AllOff' und 'Manual' werden bewusst nicht angeboten."""
        try:
            async with self._lock:
                session = await self._ensure_connected()
                try:
                    await write_attribute(session, decode.ATTR_OVERRIDE, bytes([0]))
                finally:
                    if not self.keep_connected:
                        await self._disconnect()
        finally:
            await self.async_request_refresh()

    async def async_set_time(self) -> dict[str, Any]:
        """Uhr der Pumpe auf die aktuelle Zeit stellen (Epoch 201, Gruppe 1). Die Zeitzone bleibt unveraendert."""
        try:
            async with self._lock:
                session = await self._ensure_connected()
                try:
                    before = (await read_attributes(session, [(201, 0, 1)])).get(201, {}).get(0)
                    await write_attribute(session, 201, int(time.time()).to_bytes(4, "little"), group=1)
                    await asyncio.sleep(1)
                    after = await read_attributes(session, [(201, 0, 1), (207, 0, 1)])
                    now = int(time.time())
                    ep = int.from_bytes(after[201][0], "little")
                    loc = int.from_bytes(after.get(207, {}).get(0, b"\0"), "little")
                    return {"offset_before_s": (int.from_bytes(before, "little") - now) if before else None,
                            "offset_after_s": ep - now, "pump_local_time": time.strftime("%H:%M:%S", time.gmtime(loc))}
                finally:
                    if not self.keep_connected:
                        await self._disconnect()
        finally:
            await self.async_request_refresh()  # ausserhalb der Sperre, sonst Selbstblockade

    # --- Zeitplan lesen / schreiben / wiederherstellen -----------------------------------
    def _backup_path(self) -> Path:
        return Path(self.hass.config.path(f"aqua_illumination_schedule_backup_{self.serial}_{int(time.time())}.json"))

    def _latest_backup(self) -> Path:
        files = sorted(Path(self.hass.config.path()).glob(f"aqua_illumination_schedule_backup_{self.serial}_*.json"))
        if not files:
            raise ConnectionError("Keine Sicherung gefunden")
        return files[-1]

    @staticmethod
    def _summary(elements: dict[int, bytes], checksum: int | None) -> dict[str, Any]:
        points = sch.decode_schedule(elements)
        computed = sch.checksum(sch.active_raw(elements))
        return {"blocks": [sch.describe(pt) for pt in points], "points": points,
                "checksum": checksum, "checksum_ok": checksum == computed}

    async def async_read_schedule(self) -> dict[str, Any]:
        async with self._lock:
            session = await self._ensure_connected()
            try:
                elements, checksum = await read_schedule(session)
            finally:
                if not self.keep_connected:
                    await self._disconnect()
        return self._summary(elements, checksum)

    async def _write_verified(self, session: Session, encoded: list[bytes]) -> dict[str, Any]:
        """Schreiben, zurueckLesen, Pruefsumme vergleichen. Wirft ConnectionError, wenn die Pumpe etwas anderes meldet."""
        await write_schedule(session, encoded)
        await asyncio.sleep(1)
        elements, checksum = await read_schedule(session)
        summary = self._summary(elements, checksum)
        if sch.active_raw(elements) != sch.active_raw(dict(enumerate(encoded))) or not summary["checksum_ok"]:
            raise ConnectionError("Pumpe meldet nach dem Schreiben einen anderen Zeitplan als gesendet")
        self.schedule, self._schedule_checksum = summary["points"], checksum
        return summary

    async def async_set_schedule(self, specs: list[dict[str, Any]]) -> dict[str, Any]:
        """Neuen Zeitplan schreiben. Ablauf: pruefen, Sicherung, schreiben, zurueckLesen; bei Abweichung Sicherung zurueckspielen."""
        encoded = sch.encode_schedule(specs)  # wirft ScheduleError vor jedem Schreiben
        async with self._lock:
            session = await self._ensure_connected()
            try:
                old, old_checksum = await read_schedule(session)
                backup = self._backup_path()
                await self.hass.async_add_executor_job(
                    backup.write_text, json.dumps({"serial": self.serial, "time": int(time.time()), "checksum": old_checksum,
                                                   "elements": [old.get(i, bytes(sch.POINT_SIZE)).hex() for i in range(sch.DEFAULT_CAPACITY)]}, indent=1))
                try:
                    summary = await self._write_verified(session, encoded)
                except (ConnectionError, TimeoutError, OSError) as err:
                    restored = [old.get(i, bytes(sch.POINT_SIZE)) for i in range(sch.DEFAULT_CAPACITY)]
                    await self._write_verified(session, restored)
                    raise ConnectionError(f"{err}. Alter Zeitplan wurde wiederhergestellt (Sicherung {backup.name})") from err
            finally:
                if not self.keep_connected:
                    await self._disconnect()
        await self.async_request_refresh()
        return {"backup": backup.name, **summary}

    async def async_restore_schedule(self, name: str | None = None) -> dict[str, Any]:
        """Zeitplan aus einer Sicherungsdatei (Standard: die neueste) zurueckschreiben."""
        if name and (Path(name).name != name or not name.startswith(f"aqua_illumination_schedule_backup_{self.serial}_")):
            raise ConnectionError("Ungueltiger Sicherungsname")
        path = Path(self.hass.config.path(name)) if name else self._latest_backup()
        data = json.loads(await self.hass.async_add_executor_job(path.read_text))
        if data.get("serial") != self.serial:
            raise ConnectionError("Sicherung gehoert zu einem anderen Geraet")
        elements = [bytes.fromhex(h) for h in data["elements"]]
        async with self._lock:
            session = await self._ensure_connected()
            try:
                summary = await self._write_verified(session, elements)
            finally:
                if not self.keep_connected:
                    await self._disconnect()
        await self.async_request_refresh()
        return {"restored_from": path.name, **summary}

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        async with self._lock:
            await self._disconnect()
