import asyncio, importlib, pathlib, sys, types

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "aqua_illumination"
pkg = types.ModuleType("aqua_illumination"); pkg.__path__ = [str(ROOT)]; sys.modules["aqua_illumination"] = pkg
p = importlib.import_module("aqua_illumination.protocol")
decode = importlib.import_module("aqua_illumination.decode")
client = importlib.import_module("aqua_illumination.client")

# Echte Werte aus dem Orbit-4-Dump vom 2026-12-15 (ohne Zugangsdaten)
REAL = {
    1: {1: bytes.fromhex("02030f"), 2: bytes.fromhex("010500")},
    3: {0: b"A2780018AARBC1"},
    4: {0: bytes.fromhex("0401")},
    101: {4: bytes.fromhex("01000000"), 11: bytes.fromhex("bf0a0000")},
    107: {0: bytes.fromhex("0000")},
    501: {0: bytes.fromhex("9be2")},
    201: {0: bytes.fromhex("7a5f216b")},
    401: {0: bytes(4)},
    402: {0: bytes.fromhex("100e")},
    403: {0: bytes(2)},
    700: {0: bytes.fromhex("2c01")},
    705: {0: b"\x00"},
    707: {0: bytes.fromhex("0605")},
    708: {0: bytes.fromhex("7a0f")},
}


class Device:
    def __init__(self): self.cbs, self.buf, self.ops = {}, bytearray(), []
    async def start_notify(self, uuid, cb): self.cbs[uuid] = cb
    async def write_gatt_char(self, uuid, data, response=False):
        self.buf += data
        if uuid == p.TX_FINAL:
            req, self.buf = p.parse_frame(bytes(self.buf)), bytearray()
            self.ops.append(req.op_code)
            out = b"\x00"
            for k in range(len(req.data) // 4):
                a = int.from_bytes(req.data[4 * k:4 * k + 2], "little"); i, c = req.data[4 * k + 2], req.data[4 * k + 3]
                for idx, val in sorted(REAL[a].items()):
                    if idx >= i and idx < i + c:
                        out += a.to_bytes(2, "little") + bytes([idx, 1, len(val)]) + val
            parts = p.fragment(p.build_frame(p.GROUP_CONFIRM, req.op_code, req.message_id, out), 20)
            for part in parts[:-1]: self.cbs[p.RX_DATA](None, bytearray(part))
            self.cbs[p.RX_FINAL](None, bytearray(parts[-1]))


def test_advertisement_real_sample():
    adv = decode.parse_advertisement(b"\x04\x01\x01\x01\x00\x00\x00.$A2780018AARBC1")
    assert adv.model == 260 and adv.serial == "A2780018AARBC1"
    assert decode.PUMP_MODELS[adv.model] == "Orbit 4"
    assert decode.parse_advertisement(b"short") is None


def test_identity_and_status_with_fake_orbit():
    async def go():
        s = client.Session(Device()); await s.start()
        ident = decode.parse_identity(await client.read_attributes(s, decode.IDENTITY_REQUEST))
        status = decode.parse_status(await client.read_attributes(s, decode.STATUS_REQUEST), ident["flow_trusted"])
        return ident, status
    ident, st = asyncio.run(go())
    assert ident["model_name"] == "Orbit 4" and ident["serial"] == "A2780018AARBC1"
    assert ident["firmware"] == "2.3.15" and ident["bootloader"] == "1.5.0"
    assert ident["flow_trusted"] and ident["flow_range_gph"] == (1286, 3962)
    assert st["motor_speed"] == 30.0 and st["reverse"] is False
    assert st["power"] == 1 and st["flow"] == round(2751 * 3.785411784) == 10414
    assert st["error"] == "NoError" and st["override"] == "None"
    assert st["schedule_checksum"] == 0xE29B
    assert st["clock_epoch"] == 1797349242 and st["scene_running"] is False and st["scene_remaining"] == 0


def test_flow_hidden_without_flow_range():
    assert decode.parse_status(REAL, flow_trusted=False)["flow"] is None
    ident = decode.parse_identity({k: v for k, v in REAL.items() if k not in (707, 708)})
    assert ident["flow_trusted"] is False


def test_reverse_and_unknown_error():
    st = decode.parse_status({700: {0: (-500).to_bytes(2, "little", signed=True)}, 107: {0: (77).to_bytes(2, "little")}}, True)
    assert st["motor_speed"] == 50.0 and st["reverse"] is True and st["error"] == "Code 77"


def test_dump_redacts_credentials():
    class D(Device):
        pass
    import json
    SECRET = {119: {0: b"\x11" * 16}, 5: {0: b"\x00" * 4}}
    class Fake(Device):
        async def write_gatt_char(self, uuid, data, response=False):
            self.buf += data
            if uuid == p.TX_FINAL:
                req, self.buf = p.parse_frame(bytes(self.buf)), bytearray()
                if req.op_code == p.OP_LIST_WIDE: out = b"\xff"
                elif req.op_code == p.OP_LIST_NARROW:
                    out = b"\x00" + b"".join(a.to_bytes(2, "little") + b"\x01\x00" for a in SECRET)
                else:
                    out = b"\x00" + b"".join(a.to_bytes(2, "little") + bytes([0, 1, len(v[0])]) + v[0] for a, v in SECRET.items())
                parts = p.fragment(p.build_frame(p.GROUP_CONFIRM, req.op_code, req.message_id, out), 20)
                for part in parts[:-1]: self.cbs[p.RX_DATA](None, bytearray(part))
                self.cbs[p.RX_FINAL](None, bytearray(parts[-1]))
    async def go():
        s = client.Session(Fake()); await s.start(); return await client.dump_attributes(s)
    out = asyncio.run(go())
    assert out["values"]["119"] == {"0": "<geschwaerzt>"} and "11" * 16 not in json.dumps(out)


def test_feed_mode_payload_and_scene():
    import pytest
    d = decode
    assert d.feed_mode_payload(600) == bytes.fromhex("01005802")
    for bad in (0, 9, 3601):
        with pytest.raises(ValueError):
            d.feed_mode_payload(bad)
    idle = {401: {0: bytes(4)}, 402: {0: bytes.fromhex("100e")}, 403: {0: bytes(2)}}
    assert d.parse_scene(idle) == {"scene_id": 0, "timeout": 3600, "remaining": 0, "running": False}
    running = {401: {0: bytes.fromhex("01001e00")}, 402: {0: bytes.fromhex("1e00")}, 403: {0: bytes.fromhex("1c00")}}
    assert d.parse_scene(running) == {"scene_id": 1, "timeout": 30, "remaining": 28, "running": True}
    ended = {401: {0: bytes.fromhex("01001e00")}, 402: {0: bytes.fromhex("1e00")}, 403: {0: bytes.fromhex("f0ff")}}
    assert d.parse_scene(ended)["running"] is False


def test_scene_label():
    assert decode.scene_label(0, False) == "Keine" and decode.scene_label(1, False) == "Keine"
    assert decode.scene_label(1, True) == "Futtermodus" and decode.scene_label(7, True) == "Szene 7"
    assert decode.scene_label(None, False) is None
