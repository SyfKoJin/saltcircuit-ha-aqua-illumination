"""Verbindung und schreibgeschuetzter Attribut-Dump (ohne HA-Importe, mit jedem bleak-Client nutzbar)."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from . import protocol as p

CHUNK = 20          # funktioniert immer; ueber BLE-Proxy sind Schreibvorgaenge Netzwerk-Roundtrips
BATCH = 20          # Attribute pro Get-Anfrage
TIMEOUT = 10        # Sekunden pro Antwort


class Session:
    """Eine Request/Response-Sitzung ueber die vier Mobius-Characteristics."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self._rx = p.Reassembler()
        self._queue: asyncio.Queue[p.Frame] = asyncio.Queue()
        self._mid = 0

    def _handler(self, final: bool):
        def _cb(_sender: Any, data: bytearray) -> None:
            try:
                frame = self._rx.feed(bytes(data), final)
            except p.ProtocolError:
                self._rx = p.Reassembler()
                return
            if frame is not None:
                self._queue.put_nowait(frame)
        return _cb

    async def start(self) -> None:
        await self._client.start_notify(p.RX_DATA, self._handler(False))
        await self._client.start_notify(p.RX_FINAL, self._handler(True))

    async def request(self, build) -> p.Frame:
        """build(message_id) -> Frame-Bytes. Genau eine Anfrage gleichzeitig."""
        self._mid = self._mid % 19999 + 1
        parts = p.fragment(build(self._mid), CHUNK)
        for part in parts[:-1]:
            await self._client.write_gatt_char(p.TX_DATA, part, response=False)
        await self._client.write_gatt_char(p.TX_FINAL, parts[-1], response=False)
        return await asyncio.wait_for(self._queue.get(), TIMEOUT)


# Zugangsdaten laut Protokollbeschreibung (Thread-Schluessel, PIN, EUI): nie im Dump ausgeben
REDACTED_ATTRS = {109, 112, 116, 118, 119, 120, 1005, 2100, 2106, 2122, 2128}


async def read_attributes(session: Session, attrs: list[tuple[int, int, int]]) -> dict[int, dict[int, bytes]]:
    """Get-Anfrage; wirft ConnectionError bei Fehlerstatus."""
    frame = await session.request(lambda m: p.get_request(m, attrs))
    status = p.status_of(frame)
    if status != 0:
        raise ConnectionError(f"Get fehlgeschlagen: {p.STATUS_NAMES.get(status, status)}")
    return p.parse_get_confirm(frame.data)


async def write_attribute(session: Session, attr: int, value: bytes, index: int = 0, group: int = 0) -> None:
    """Set eines Attributs; wirft ConnectionError bei Fehlerstatus. Nur fuer ausdruecklich freigegebene Befehle nutzen."""
    frame = await session.request(lambda m: p.set_request(m, attr, value, index, group))
    status = p.status_of(frame)
    if status != 0:
        raise ConnectionError(f"Set {attr} fehlgeschlagen: {p.STATUS_NAMES.get(status, status)}")


async def read_schedule(session: Session) -> tuple[dict[int, bytes], int | None]:
    """Zeitplan (500) und Pruefsumme (501), je in einer eigenen Anfrage (laut Doku)."""
    elements = (await read_attributes(session, [(500, 0, 0xFF)])).get(500, {})
    raw = (await read_attributes(session, [(501, 0, 1)])).get(501, {}).get(0)
    return elements, int.from_bytes(raw, "little") if raw else None


async def write_schedule(session: Session, elements: list[bytes]) -> None:
    """Zeitplan schreiben (alle Elemente ab Index 0, mit leeren Slots bis zur Kapazitaet). Nur nach Sicherung nutzen."""
    frame = await session.request(lambda m: p.set_multi_request(m, 500, elements))
    status = p.status_of(frame)
    if status != 0:
        raise ConnectionError(f"Zeitplan schreiben fehlgeschlagen: {p.STATUS_NAMES.get(status, status)}")


async def dump_attributes(session: Session) -> dict[str, Any]:
    """Alle unterstuetzten Attribute lesen. Nur Get/List, nie Set."""
    listing: dict[int, list[int]] | None = None
    notes: list[str] = []
    for wide in (True, False):
        frame = await session.request(lambda m, w=wide: p.list_request(m, w))
        status = p.status_of(frame)
        if status == 0:
            listing = p.parse_list_confirm(frame.data, wide)
            break
        notes.append(f"Liste wide={wide}: {p.STATUS_NAMES.get(status, status)}")
    if listing is None:
        return {"error": "Attributliste nicht lesbar", "notes": notes}

    values: dict[int, dict[int, bytes]] = {}
    failed: dict[int, str] = {}
    attrs = sorted(listing)
    for i in range(0, len(attrs), BATCH):
        batch = attrs[i:i + BATCH]
        frame = await session.request(lambda m, b=batch: p.get_request(m, [(a, 0, 0xFF) for a in b]))
        if p.status_of(frame) == 0:
            values.update(p.parse_get_confirm(frame.data))
            continue
        for attr in batch:  # Batch abgelehnt -> einzeln
            single = await session.request(lambda m, a=attr: p.get_request(m, [(a, 0, 0xFF)]))
            status = p.status_of(single)
            if status == 0:
                values.update(p.parse_get_confirm(single.data))
            else:
                failed[attr] = p.STATUS_NAMES.get(status, str(status))

    return {
        "time": int(time.time()),
        "notes": notes,
        "supported": {str(a): idx for a, idx in listing.items()},
        "values": {str(a): ({str(i): "<geschwaerzt>" for i in e} if a in REDACTED_ATTRS
                            else {str(i): v.hex() for i, v in sorted(e.items())})
                   for a, e in sorted(values.items())},
        "failed": {str(a): s for a, s in failed.items()},
    }
