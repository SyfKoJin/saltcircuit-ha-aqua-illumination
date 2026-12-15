"""Pumpen-Zeitplan (Schedule1, Attribut 500): dekodieren, kodieren, pruefen. Reines Python ohne HA/bleak.

Punktformat (16 Byte): Zeit u16 (Minuten ab Mitternacht) + Flags u8 (1 = aktiv) + Modus u8 + Parameter, mit Nullen aufgefuellt.
Ein Block gilt von seiner Zeit bis zum naechsten Punkt, der letzte laeuft ueber Mitternacht bis zum ersten.
"""
from __future__ import annotations

from typing import Any

from . import protocol as p

ATTR_SCHEDULE, ATTR_SCHEDULE_CHECKSUM = 500, 501
POINT_SIZE = 16
DEFAULT_CAPACITY = 30  # Orbit 4: Indexe 0-29

# Wire-Reihenfolge der Parameter je Modus: (Name, Typ). h=i16, i=i32, h250/i250 = Millisekunden minus 250,
# s = Geschwindigkeit (i16 Promille, gezeigt in %), B=u8, q=8 Byte (Hex)
MODE_SPECS: dict[int, tuple[str, list[tuple[str, str]]]] = {
    1: ("ConstantSpeed", [("speed", "s")]),
    2: ("Lagoon", [("speed", "s")]),
    3: ("ReefCrest", [("speed", "s")]),
    4: ("NutrientTransport", [("speed", "s")]),
    5: ("TidalSwell", [("speed", "s")]),
    6: ("ShortPulse", [("speed", "s"), ("time", "i250")]),
    7: ("Gyre", [("speed", "s"), ("big_time", "i")]),
    8: ("Transition", [("ramp", "B")]),
    9: ("ExpandingPulse", [("speed", "s"), ("start_time", "h250"), ("end_time", "h250")]),
    10: ("Sync", [("speed", "s"), ("phase_shift", "h"), ("master", "q")]),
    12: ("EcoSmartBack", [("speed", "s"), ("phase_shift", "h"), ("master", "q")]),
    13: ("Feed", [("speed", "s")]),
    14: ("BatteryBackup", [("speed", "s")]),
    15: ("Random", [("min_speed", "s"), ("max_speed", "s"), ("variance", "h")]),
    16: ("Pulse", [("speed", "s"), ("on_time", "i"), ("off_time", "i")]),
}
MODE_IDS = {name: mid for mid, (name, _) in MODE_SPECS.items()}
# Modi, die set_schedule schreiben darf (Orbit/AlpacaV1 bietet ConstantSpeed, Random, Pulse, Sync, Feed; Sync braucht einen Master)
WRITABLE_MODES = ("ConstantSpeed", "Random", "Pulse")
PULSE_MIN_MS, PULSE_MAX_MS, PULSE_STEP_MS = 2000, 30000, 250  # Orbit 4: mind. 2 s


def _read(kind: str, raw: bytes) -> tuple[Any, int]:
    if kind in ("h", "h250", "s"):
        value = int.from_bytes(raw[:2], "little", signed=True)
        return (value / 10 if kind == "s" else value + 250 if kind == "h250" else value), 2
    if kind in ("i", "i250"):
        value = int.from_bytes(raw[:4], "little", signed=True)
        return (value + 250 if kind == "i250" else value), 4
    if kind == "B":
        return raw[0], 1
    return raw[:8].hex(), 8  # q


def decode_point(raw: bytes) -> dict[str, Any] | None:
    """Ein Element von Attribut 500 -> Punkt; None fuer unbelegte Slots (Flag-Bit 0 nicht gesetzt)."""
    if len(raw) < 4 or not raw[2] & 1:
        return None
    minute = int.from_bytes(raw[0:2], "little")
    mode_id = raw[3]
    name, spec = MODE_SPECS.get(mode_id, (f"Modus{mode_id}", []))
    params: dict[str, Any] = {}
    pos = 4
    try:
        for key, kind in spec:
            params[key], size = _read(kind, raw[pos:])
            pos += size
    except (IndexError, ValueError):
        return None
    return {"minute": minute, "mode": name, "params": params, "raw": raw.hex()}


def decode_schedule(elements: dict[int, bytes]) -> list[dict[str, Any]]:
    """Alle aktiven Punkte in Indexreihenfolge."""
    return [pt for _, raw in sorted(elements.items()) if (pt := decode_point(raw)) is not None]


def active_raw(elements: dict[int, bytes]) -> list[bytes]:
    """Rohbytes der aktiven Punkte (Flag-Bit 0), in Indexreihenfolge: Grundlage der Pruefsumme."""
    return [raw for _, raw in sorted(elements.items()) if len(raw) >= 3 and raw[2] & 1]


def checksum(active_points: list[bytes]) -> int:
    """Schedule1Checksum (501): CRC16 (Seed 0xFFFF) ueber die aktiven Punkte, wie gelesen."""
    return p.crc16(b"".join(active_points))


def hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _pct(value: float) -> str:
    return f"{value:g}"


def _dir(*values: float) -> str:
    return " (rückwärts)" if any(v < 0 for v in values) else ""


def describe(point: dict[str, Any]) -> str:
    """Lesbare Kurzform, z. B. '00:00 Random 30-70 % (Varianz 500)'."""
    mode, prm = point["mode"], point["params"]
    if mode == "Random":
        detail = (f"Random {_pct(prm['min_speed'])}-{_pct(prm['max_speed'])} % (Varianz {prm['variance']})"
                  f"{_dir(prm['min_speed'], prm['max_speed'])}")
    elif mode == "Pulse":
        detail = f"Pulse {_pct(prm['speed'])} % ({prm['on_time'] / 1000:g} s an, {prm['off_time'] / 1000:g} s aus){_dir(prm['speed'])}"
    elif "speed" in prm:
        detail = f"{mode} {_pct(prm['speed'])} %{_dir(prm['speed'])}"
    else:
        detail = mode
    return f"{hhmm(point['minute'])} {detail}"


def active_block(points: list[dict[str, Any]], minute_of_day: int) -> dict[str, Any] | None:
    """Der gerade laufende Block: letzter Punkt mit Zeit <= jetzt; davor der letzte (Mitternachts-Umlauf)."""
    if not points:
        return None
    ordered = sorted(points, key=lambda pt: pt["minute"])
    current = [pt for pt in ordered if pt["minute"] <= minute_of_day]
    return current[-1] if current else ordered[-1]


# --- Schreiben ------------------------------------------------------------------

class ScheduleError(ValueError):
    """Eingabe fuer den Zeitplan ungueltig (nichts wird geschrieben)."""


def _parse_time(value: Any) -> int:
    try:
        hh, mm = str(value).split(":")[:2]
        minute = int(hh) * 60 + int(mm)
    except (ValueError, TypeError) as err:
        raise ScheduleError(f"Zeit '{value}' nicht lesbar (Format HH:MM)") from err
    if not 0 <= minute <= 1439:
        raise ScheduleError(f"Zeit '{value}' ausserhalb 00:00-23:59")
    return minute


# Rueckwaertslauf (negative Leistung, nur AlpacaV1 = Orbit): bewusst begrenzt
REVERSE_MIN_PCT = 10   # Betrag, wie in der App (10-100 %)
REVERSE_MAX_PCT = 30   # Sicherheitsgrenze dieser Integration


def _speed(point_no: int, name: str, value: Any) -> int:
    try:
        pct = float(value)
    except (TypeError, ValueError) as err:
        raise ScheduleError(f"Block {point_no}: {name} ist keine Zahl") from err
    if pct < 0:
        if not REVERSE_MIN_PCT <= -pct <= REVERSE_MAX_PCT:
            raise ScheduleError(
                f"Block {point_no}: {name} {pct:g} % rueckwaerts nur von -{REVERSE_MIN_PCT} bis -{REVERSE_MAX_PCT} % erlaubt")
    elif not 0 <= pct <= 100:
        raise ScheduleError(f"Block {point_no}: {name} {pct:g} % ausserhalb 0-100 % (rueckwaerts: negativ)")
    return round(pct * 10)  # Promille, negativ = rueckwaerts


def _seconds_to_ms(point_no: int, name: str, value: Any) -> int:
    try:
        ms = round(float(value) * 1000)
    except (TypeError, ValueError) as err:
        raise ScheduleError(f"Block {point_no}: {name} ist keine Zahl") from err
    if not PULSE_MIN_MS <= ms <= PULSE_MAX_MS or ms % PULSE_STEP_MS:
        raise ScheduleError(
            f"Block {point_no}: {name} {ms / 1000:g} s ungueltig (2-30 s, Schritte von 0,25 s)")
    return ms


def encode_point(point_no: int, spec: dict[str, Any]) -> bytes:
    """Ein Dienst-Block -> 16 Byte. Wirft ScheduleError bei ungueltigen Werten."""
    minute = _parse_time(spec.get("time"))
    mode = spec.get("mode")
    if mode not in WRITABLE_MODES:
        raise ScheduleError(f"Block {point_no}: Modus '{mode}' nicht erlaubt (erlaubt: {', '.join(WRITABLE_MODES)})")
    body = bytes([MODE_IDS[mode]])
    if mode == "ConstantSpeed":
        body += _speed(point_no, "speed", spec.get("speed")).to_bytes(2, "little", signed=True)
    elif mode == "Random":
        low, high = _speed(point_no, "min_speed", spec.get("min_speed")), _speed(point_no, "max_speed", spec.get("max_speed"))
        if low > high:
            raise ScheduleError(f"Block {point_no}: min_speed groesser als max_speed")
        if low < 0 < high or (low < 0 and high == 0) or (high < 0 and low == 0):
            raise ScheduleError(f"Block {point_no}: Random darf nicht zwischen vorwaerts und rueckwaerts wechseln")
        variance = spec.get("variance", 500)
        if not isinstance(variance, int) or not 0 <= variance <= 1000:
            raise ScheduleError(f"Block {point_no}: variance {variance} ausserhalb 0-1000")
        body += b"".join(v.to_bytes(2, "little", signed=True) for v in (low, high, variance))
    else:  # Pulse
        body += (_speed(point_no, "speed", spec.get("speed")).to_bytes(2, "little", signed=True)
                 + _seconds_to_ms(point_no, "on_time", spec.get("on_time")).to_bytes(4, "little", signed=True)
                 + _seconds_to_ms(point_no, "off_time", spec.get("off_time")).to_bytes(4, "little", signed=True))
    raw = minute.to_bytes(2, "little") + bytes([1]) + body
    return raw + bytes(POINT_SIZE - len(raw))


def encode_schedule(specs: list[dict[str, Any]], capacity: int = DEFAULT_CAPACITY) -> list[bytes]:
    """Alle Bloecke -> Elemente fuer Attribut 500, mit leeren Slots bis zur Kapazitaet aufgefuellt."""
    if not specs:
        raise ScheduleError("Mindestens ein Block noetig")
    if len(specs) > capacity:
        raise ScheduleError(f"{len(specs)} Bloecke, die Pumpe fasst {capacity}")
    encoded = [encode_point(i + 1, spec) for i, spec in enumerate(specs)]
    minutes = [int.from_bytes(raw[0:2], "little") for raw in encoded]
    if minutes != sorted(set(minutes)):
        raise ScheduleError("Zeiten muessen aufsteigend und eindeutig sein")
    return encoded + [bytes(POINT_SIZE)] * (capacity - len(encoded))
