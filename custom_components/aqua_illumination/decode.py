"""Reine Dekodierfunktionen (ohne HA/bleak): Advertisement, Identitaet, Status."""
from __future__ import annotations

from dataclasses import dataclass

GPH_TO_LPH = 3.785411784

# Nur Pumpen (Orbit/Nero/Axis). Lichter haben andere Werte und kommen spaeter.
PUMP_MODELS = {
    256: "Nero 5", 257: "Nero 3", 258: "Nero 7", 259: "Orbit 2", 260: "Orbit 4",
    261: "Axis 20", 262: "Axis 40", 263: "Axis 90", 264: "Axis 200",
}

ERROR_NAMES = {
    0: "NoError", 1: "Disconnect", 2: "Temperature", 3: "Stall", 4: "Thermistor", 5: "UnderVoltage",
    6: "PowerSupply", 7: "SchedulePlayback", 8: "OverVoltage", 9: "OverCurrent",
    10: "LockDetectionCurrentLimit", 11: "AbnormalSpeed", 12: "AbnormalKt", 13: "StuckInOpenLoop",
    14: "StuckInClosedLoop", 15: "FanFault", 16: "DriverTemp", 22: "DeviceBricked", 23: "RTC",
    64: "MotorPowerDip", 65: "MotorShort", 67: "Wireless", 68: "AppUpgrade", 69: "ClogError",
    79: "DryRun", 128: "PTCTrip",
}
OVERRIDE_NAMES = {0: "None", 1: "AllOff", 2: "Manual"}

# Attribute-IDs
ATTR_FIRMWARE, ATTR_HARDWARE, ATTR_SERIAL, ATTR_MODEL = 1, 2, 3, 4
ATTR_PHYSICAL, ATTR_ERROR = 101, 107
ATTR_MOTOR_SPEED, ATTR_OVERRIDE, ATTR_FLOW_MIN, ATTR_FLOW_MAX = 700, 705, 707, 708
PV_MOTOR_POWER, PV_GPH = 4, 11

# Eine Abfrage pro Poll (u8-Felder): (attrId, index, count)
STATUS_REQUEST = [
    (ATTR_MOTOR_SPEED, 0, 1), (ATTR_PHYSICAL, PV_MOTOR_POWER, 1), (ATTR_PHYSICAL, PV_GPH, 1),
    (ATTR_ERROR, 0, 1), (ATTR_OVERRIDE, 0, 1), (501, 0, 1), (201, 0, 1),
    (401, 0, 1), (402, 0, 1), (403, 0, 1),
]
IDENTITY_REQUEST = [
    (ATTR_FIRMWARE, 0, 0xFF), (ATTR_SERIAL, 0, 1), (ATTR_MODEL, 0, 1),
    (ATTR_FLOW_MIN, 0, 1), (ATTR_FLOW_MAX, 0, 1),
]


def _int(data: bytes | None, signed: bool = False) -> int | None:
    return int.from_bytes(data, "little", signed=signed) if data else None


@dataclass
class Advertisement:
    model: int
    serial: str


def parse_advertisement(payload: bytes) -> Advertisement | None:
    """23-Byte-Herstellerdaten (ohne Company-ID): Modell u16, ..., Seriennummer ab Offset 9."""
    if len(payload) != 23:
        return None
    try:
        serial = payload[9:23].decode("ascii")
    except UnicodeDecodeError:
        return None
    return Advertisement(int.from_bytes(payload[0:2], "little"), serial)


def parse_identity(values: dict[int, dict[int, bytes]]) -> dict:
    """Identitaet aus IDENTITY_REQUEST-Antwort."""
    fw = values.get(ATTR_FIRMWARE, {})
    version = lambda b: ".".join(str(x) for x in b) if b else None  # noqa: E731
    low, high = _int(values.get(ATTR_FLOW_MIN, {}).get(0), True), _int(values.get(ATTR_FLOW_MAX, {}).get(0), True)
    model = _int(values.get(ATTR_MODEL, {}).get(0))
    serial = values.get(ATTR_SERIAL, {}).get(0)
    return {
        "model": model,
        "model_name": PUMP_MODELS.get(model, f"Modell {model}"),
        "serial": serial.rstrip(b"\x00").decode("ascii", "replace") if serial else None,
        "firmware": version(fw.get(1)),
        "bootloader": version(fw.get(2)),
        # Doku: Durchfluss nur vertrauenswuerdig, wenn die Pumpe einen Flussbereich meldet
        "flow_trusted": bool(low and high and high > low),
        "flow_range_gph": (low, high),
    }


def parse_status(values: dict[int, dict[int, bytes]], flow_trusted: bool) -> dict:
    """Live-Werte aus STATUS_REQUEST-Antwort."""
    speed = _int(values.get(ATTR_MOTOR_SPEED, {}).get(0), True)          # Promille, negativ = rueckwaerts
    phys = values.get(ATTR_PHYSICAL, {})
    gph = _int(phys.get(PV_GPH), True)
    err = _int(values.get(ATTR_ERROR, {}).get(0), True)
    ovr = _int(values.get(ATTR_OVERRIDE, {}).get(0))
    return {
        "motor_speed": None if speed is None else abs(speed) / 10,
        "reverse": None if speed is None else speed < 0,
        "power": _int(phys.get(PV_MOTOR_POWER), True),
        "flow": round(gph * GPH_TO_LPH) if (flow_trusted and gph is not None) else None,
        "error_code": err,
        "error": None if err is None else ERROR_NAMES.get(err, f"Code {err}"),
        "override": None if ovr is None else OVERRIDE_NAMES.get(ovr, f"Code {ovr}"),
        "schedule_checksum": _int(values.get(501, {}).get(0)),
        "clock_epoch": _int(values.get(201, {}).get(0)),
        **{f"scene_{k}": v for k, v in parse_scene(values).items()},
    }


# --- Szenen (Futtermodus) ------------------------------------------------------
ATTR_OPERATION_STATE, ATTR_CURRENT_SCENE, ATTR_SCENE_TIMEOUT, ATTR_SCENE_TIMER = 104, 401, 402, 403
SCENE_FEED_MODE = 1
OPERATION_SCHEDULE = 3
FEED_MIN_SECONDS, FEED_MAX_SECONDS, FEED_DEFAULT_SECONDS = 10, 3600, 600
SCENE_REQUEST = [(ATTR_CURRENT_SCENE, 0, 1), (ATTR_SCENE_TIMEOUT, 0, 1), (ATTR_SCENE_TIMER, 0, 1)]


def feed_mode_payload(seconds: int) -> bytes:
    """CurrentScene-Wert: Szenen-ID (u16) + Dauer in Sekunden (u16)."""
    if not FEED_MIN_SECONDS <= seconds <= FEED_MAX_SECONDS:
        raise ValueError(f"Dauer {seconds}s ausserhalb {FEED_MIN_SECONDS}-{FEED_MAX_SECONDS}s")
    return SCENE_FEED_MODE.to_bytes(2, "little") + seconds.to_bytes(2, "little")


def parse_scene(values: dict[int, dict[int, bytes]]) -> dict[str, int | bool | None]:
    """Laufende Szene: id, Gesamtdauer, Restzeit. Laeuft nur, wenn id != 0 und Restzeit <= Gesamtdauer und > 0."""
    cur = values.get(ATTR_CURRENT_SCENE, {}).get(0)
    scene_id = _int(cur[0:2]) if cur else None
    timeout = _int(values.get(ATTR_SCENE_TIMEOUT, {}).get(0))
    timer = _int(values.get(ATTR_SCENE_TIMER, {}).get(0))
    running = bool(scene_id and timer and timeout is not None and 0 < timer <= timeout)
    return {"scene_id": scene_id, "timeout": timeout, "remaining": timer if running else 0, "running": running}


SCENE_NAMES = {0: "Keine", 1: "Futtermodus"}


def scene_label(scene_id: int | None, running: bool) -> str | None:
    """Anzeigetext der Szene: 'Keine', wenn keine laeuft."""
    if scene_id is None:
        return None
    return SCENE_NAMES.get(scene_id, f"Szene {scene_id}") if running and scene_id else SCENE_NAMES[0]
