import importlib, pathlib, sys, types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "aqua_illumination"
pkg = types.ModuleType("aqua_illumination"); pkg.__path__ = [str(ROOT)]; sys.modules.setdefault("aqua_illumination", pkg)
p = importlib.import_module("aqua_illumination.protocol")
sch = importlib.import_module("aqua_illumination.schedule")

# Echter Block der Orbit 4 (Dump 2026-12-15): 00:00, aktiv, Random 30-70 %, Varianz 500
REAL = bytes.fromhex("0000010f2c01bc02f401000000000000")
REAL_CHECKSUM = 0xE29B  # Attribut 501 (9be2 little-endian)


def test_decode_real_point():
    pt = sch.decode_point(REAL)
    assert pt["minute"] == 0 and pt["mode"] == "Random"
    assert pt["params"] == {"min_speed": 30.0, "max_speed": 70.0, "variance": 500}
    assert sch.describe(pt) == "00:00 Random 30-70 % (Varianz 500)"


def test_checksum_matches_device():
    assert sch.checksum(sch.active_raw({0: REAL, 1: bytes(16)})) == REAL_CHECKSUM


def test_empty_slots_ignored():
    assert sch.decode_schedule({0: REAL, 1: bytes(16), 2: bytes(16)}) == [sch.decode_point(REAL)]


def test_encode_matches_real_point():
    spec = {"time": "00:00", "mode": "Random", "min_speed": 30, "max_speed": 70, "variance": 500}
    assert sch.encode_point(1, spec) == REAL


def test_encode_schedule_pads_to_capacity():
    out = sch.encode_schedule([{"time": "00:00", "mode": "ConstantSpeed", "speed": 55}])
    assert len(out) == 30 and all(len(e) == 16 for e in out)
    assert out[0] == bytes.fromhex("00000101" "2602" "0000000000000000" "0000")  # 55 % = 550 = 0x0226
    assert out[1] == bytes(16)


def test_constant_speed_bytes():
    assert sch.encode_point(1, {"time": "06:30", "mode": "ConstantSpeed", "speed": 55}) == (
        (390).to_bytes(2, "little") + bytes([1, 1]) + (550).to_bytes(2, "little") + bytes(10))


def test_speed_range_free_0_to_100():
    assert sch.encode_point(1, {"time": "00:00", "mode": "ConstantSpeed", "speed": 0})[4:6] == bytes(2)
    assert sch.encode_point(1, {"time": "00:00", "mode": "ConstantSpeed", "speed": 100})[4:6] == (1000).to_bytes(2, "little")
    for bad in (-1, 100.5, "x", None):
        with pytest.raises(sch.ScheduleError):
            sch.encode_point(1, {"time": "00:00", "mode": "ConstantSpeed", "speed": bad})


def test_pulse_limits():
    ok = sch.encode_point(1, {"time": "00:00", "mode": "Pulse", "speed": 60, "on_time": 5, "off_time": 2.5})
    assert sch.decode_point(ok)["params"] == {"speed": 60.0, "on_time": 5000, "off_time": 2500}
    for on in (1.75, 31, 2.1):
        with pytest.raises(sch.ScheduleError):
            sch.encode_point(1, {"time": "00:00", "mode": "Pulse", "speed": 60, "on_time": on, "off_time": 5})


def test_invalid_inputs_rejected():
    base = {"time": "00:00", "mode": "ConstantSpeed", "speed": 50}
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([])
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([{**base, "mode": "Sync"}])
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([{**base, "time": "24:00"}])
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([{**base, "time": "08:00"}, {**base, "time": "08:00"}])
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([{**base, "time": "08:00"}, {**base, "time": "07:00"}])
    with pytest.raises(sch.ScheduleError):
        sch.encode_point(1, {"time": "00:00", "mode": "Random", "min_speed": 80, "max_speed": 40})
    with pytest.raises(sch.ScheduleError):
        sch.encode_schedule([{**base, "time": f"{i // 60:02d}:{i % 60:02d}"} for i in range(31)])


def test_active_block_wraps_midnight():
    pts = [sch.decode_point(sch.encode_point(i, s)) for i, s in enumerate((
        {"time": "08:00", "mode": "ConstantSpeed", "speed": 80}, {"time": "22:00", "mode": "ConstantSpeed", "speed": 30}))]
    assert sch.active_block(pts, 9 * 60)["params"]["speed"] == 80
    assert sch.active_block(pts, 23 * 60)["params"]["speed"] == 30
    assert sch.active_block(pts, 3 * 60)["params"]["speed"] == 30  # vor dem ersten Punkt gilt der letzte


def test_set_multi_request_layout():
    frame = p.parse_frame(p.set_multi_request(3, 500, [REAL, bytes(16)]))
    assert frame.op_code == p.OP_SET
    assert frame.data == (500).to_bytes(2, "little") + bytes([0, 2, 16]) + REAL + bytes(16)
    with pytest.raises(ValueError):
        p.set_multi_request(1, 500, [b"ab", b"abc"])


client = importlib.import_module("aqua_illumination.client")


class SetDevice:
    """Fake-Pumpe: nimmt Set an, antwortet mit festem Status, merkt sich die Daten."""

    def __init__(self, status=0):
        self.cbs, self.buf, self.sets, self.status = {}, bytearray(), [], status

    async def start_notify(self, uuid, cb):
        self.cbs[uuid] = cb

    async def write_gatt_char(self, uuid, data, response=False):
        self.buf += data
        if uuid == p.TX_FINAL:
            req, self.buf = p.parse_frame(bytes(self.buf)), bytearray()
            self.sets.append((req.op_code, req.reserved, req.data))
            parts = p.fragment(p.build_frame(p.GROUP_CONFIRM, req.op_code, req.message_id, bytes([self.status])), 20)
            for part in parts[:-1]:
                self.cbs[p.RX_DATA](None, bytearray(part))
            self.cbs[p.RX_FINAL](None, bytearray(parts[-1]))


def test_write_schedule_sends_one_multi_set_to_this_device_only():
    import asyncio
    elements = sch.encode_schedule([{"time": "00:00", "mode": "Random", "min_speed": 30, "max_speed": 70, "variance": 500}])
    dev = SetDevice()

    async def go():
        s = client.Session(dev)
        await s.start()
        await client.write_schedule(s, elements)
    asyncio.run(go())
    (op, reserved, data), = dev.sets
    assert op == p.OP_SET and reserved == b"\x00\x00"  # Gruppe 0: nur diese Pumpe
    assert data[:5] == (500).to_bytes(2, "little") + bytes([0, 30, 16]) and data[5:21] == REAL


def test_write_schedule_error_status_raises():
    import asyncio
    dev = SetDevice(status=4)

    async def go():
        s = client.Session(dev)
        await s.start()
        await client.write_schedule(s, [bytes(16)] * 30)
    with pytest.raises(ConnectionError, match="NotPermitted"):
        asyncio.run(go())


def test_reverse_limits_and_describe():
    raw = sch.encode_point(1, {"time": "00:00", "mode": "ConstantSpeed", "speed": -20})
    assert int.from_bytes(raw[4:6], "little", signed=True) == -200
    pt = sch.decode_point(raw)
    assert "rückwärts" in sch.describe(pt)
    for bad in (-5, -31, -100):
        with pytest.raises(sch.ScheduleError):
            sch.encode_point(1, {"time": "00:00", "mode": "ConstantSpeed", "speed": bad})
    with pytest.raises(sch.ScheduleError):
        sch.encode_point(1, {"time": "00:00", "mode": "Random", "min_speed": -20, "max_speed": 20, "variance": 500})
    sch.encode_point(1, {"time": "00:00", "mode": "Random", "min_speed": -30, "max_speed": -10, "variance": 500})
