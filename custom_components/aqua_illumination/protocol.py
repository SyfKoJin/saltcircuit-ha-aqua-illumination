"""Mobius BLE protocol (frames, CRC, attribute get/list). Pure Python, no HA/bleak imports.

Eigene Implementierung nach der Protokollbeschreibung (Byte-Layouts, Konstanten).
"""
from __future__ import annotations

from dataclasses import dataclass

SERVICE_UUID = "01ff0100-ba5e-f4ee-5ca1-eb1e5e4b1ce0"
RX_DATA = "01ff0101-ba5e-f4ee-5ca1-eb1e5e4b1ce0"   # notify: Fragment
RX_FINAL = "01ff0102-ba5e-f4ee-5ca1-eb1e5e4b1ce0"  # notify: letztes Fragment
TX_DATA = "01ff0103-ba5e-f4ee-5ca1-eb1e5e4b1ce0"   # write w/o response: Fragment
TX_FINAL = "01ff0104-ba5e-f4ee-5ca1-eb1e5e4b1ce0"  # write w/o response: letztes Fragment

MAGIC = 0x02
GROUP_REQUEST = 0xDE
GROUP_CONFIRM = 0xDF
OP_GET = 0x17            # Get attribute, 1-Byte-Felder
OP_SET = 0x18            # Set attribute, 1-Byte-Felder
OP_LIST_WIDE = 0x20      # Attribut-Liste, u16-Felder
OP_LIST_NARROW = 0x25    # Attribut-Liste, u8-Felder

STATUS_NAMES = {
    0: "Success", 1: "Failed", 2: "InvalidInstance", 3: "InvalidElement",
    4: "NotPermitted", 5: "InvalidMode", 6: "NoMem", 7: "UnsupportedAttribute",
    8: "EmptyEntry", 9: "InvalidValue", 20: "InvalidRange", 21: "InvalidSize",
    255: "EntryNotFound",
}


class ProtocolError(Exception):
    """Frame ungueltig (Magic, Laenge oder CRC)."""


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (Poly 0x1021, Init 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def build_frame(op_group: int, op_code: int, message_id: int, data: bytes = b"",
                reserved: bytes = b"\x00\x00") -> bytes:
    body = (bytes([op_group, op_code]) + message_id.to_bytes(2, "little") + reserved
            + len(data).to_bytes(2, "little") + data)
    return bytes([MAGIC]) + body + crc16(body).to_bytes(2, "little")


@dataclass
class Frame:
    op_group: int
    op_code: int
    message_id: int
    reserved: bytes
    data: bytes


def parse_frame(raw: bytes) -> Frame:
    if len(raw) < 11 or raw[0] != MAGIC:
        raise ProtocolError("Magic/Mindestlaenge")
    length = int.from_bytes(raw[7:9], "little")
    if len(raw) != 9 + length + 2:
        raise ProtocolError("Laenge passt nicht")
    body = raw[1:9 + length]
    if crc16(body) != int.from_bytes(raw[9 + length:], "little"):
        raise ProtocolError("CRC falsch")
    return Frame(raw[1], raw[2], int.from_bytes(raw[3:5], "little"), raw[5:7], raw[9:9 + length])


def fragment(frame: bytes, chunk_size: int = 20) -> list[bytes]:
    """In Chunks teilen; alle ausser dem letzten gehen an TX_DATA, der letzte an TX_FINAL."""
    return [frame[i:i + chunk_size] for i in range(0, len(frame), chunk_size)] or [b""]


class Reassembler:
    """RX_DATA-Fragmente sammeln, RX_FINAL schliesst den Frame ab."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes, final: bool) -> Frame | None:
        self._buf += chunk
        if not final:
            return None
        raw, self._buf = bytes(self._buf), bytearray()
        return parse_frame(raw)


# --- Requests ---------------------------------------------------------------

def get_request(message_id: int, attrs: list[tuple[int, int, int]]) -> bytes:
    """Get (0x17) fuer eine oder mehrere (attrId, index, count)-Tripel."""
    data = b"".join(a.to_bytes(2, "little") + bytes([i, c]) for a, i, c in attrs)
    return build_frame(GROUP_REQUEST, OP_GET, message_id, data)


def set_request(message_id: int, attr: int, value: bytes, index: int = 0, group: int = 0) -> bytes:
    """Set (0x18) fuer ein Element: attrId + index + count(1) + length + Wert.
    Standard Gruppe 0 = nur dieses Geraet; die Uhr (Epoch) verlangt laut Doku Gruppe 1."""
    data = attr.to_bytes(2, "little") + bytes([index, 1, len(value)]) + value
    return build_frame(GROUP_REQUEST, OP_SET, message_id, data, reserved=bytes([(group & 0x3F) << 2, 0]))


def set_multi_request(message_id: int, attr: int, values: list[bytes], index: int = 0) -> bytes:
    """Set (0x18) fuer mehrere aufeinanderfolgende Elemente (z. B. ein ganzer Zeitplan). Alle gleich lang."""
    if not values or len({len(v) for v in values}) != 1 or len(values) > 255:
        raise ValueError("Elemente muessen gleich lang sein (1-255 Stueck)")
    data = attr.to_bytes(2, "little") + bytes([index, len(values), len(values[0])]) + b"".join(values)
    return build_frame(GROUP_REQUEST, OP_SET, message_id, data)


def list_request(message_id: int, wide: bool) -> bytes:
    """Unterstuetzte Attribute auflisten (leere Daten = alle)."""
    return build_frame(GROUP_REQUEST, OP_LIST_WIDE if wide else OP_LIST_NARROW, message_id)


# --- Confirms ---------------------------------------------------------------

def status_of(frame: Frame) -> int:
    return frame.data[0] if frame.data else 255


def parse_get_confirm(data: bytes) -> dict[int, dict[int, bytes]]:
    """Antwort auf Get (u8-Felder) -> {attrId: {index: bytes}}. Mehrere Bloecke werden gemergt."""
    out: dict[int, dict[int, bytes]] = {}
    pos = 1  # Byte 0 = Status (vorher pruefen)
    while pos + 5 <= len(data):
        attr = int.from_bytes(data[pos:pos + 2], "little")
        index, count, length = data[pos + 2], data[pos + 3], data[pos + 4]
        pos += 5
        for i in range(count):
            out.setdefault(attr, {})[index + i] = data[pos:pos + length]
            pos += length
    return out


def parse_list_confirm(data: bytes, wide: bool) -> dict[int, list[int]]:
    """Antwort auf Attribut-Liste -> {attrId: [indexe]}."""
    w = 2 if wide else 1
    out: dict[int, list[int]] = {}
    pos = 1
    while pos + 2 + w <= len(data):
        attr = int.from_bytes(data[pos:pos + 2], "little")
        count = int.from_bytes(data[pos + 2:pos + 2 + w], "little")
        pos += 2 + w
        out[attr] = [int.from_bytes(data[pos + k * w:pos + (k + 1) * w], "little") for k in range(count)]
        pos += count * w
    return out
