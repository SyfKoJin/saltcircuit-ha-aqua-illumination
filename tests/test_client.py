import asyncio, importlib, pathlib, sys, types

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "aqua_illumination"
pkg = types.ModuleType("aqua_illumination"); pkg.__path__ = [str(ROOT)]; sys.modules["aqua_illumination"] = pkg
p = importlib.import_module("aqua_illumination.protocol")
client = importlib.import_module("aqua_illumination.client")

DATA = {4: {0: b"\x04\x01"}, 5: {0: b"Orbit"}, 101: {4: b"\x07\x00\x00\x00", 11: b"\x2a\x00\x00\x00"}}


class FakeDevice:
    """Simuliert ein Geraet: 0x20 nicht unterstuetzt, 0x25 Liste, 0x17 Get. Zaehlt Set-Opcodes."""

    def __init__(self, reject_batch=False):
        self.cbs, self.buf, self.ops, self.reject_batch = {}, bytearray(), [], reject_batch

    async def start_notify(self, uuid, cb): self.cbs[uuid] = cb

    async def write_gatt_char(self, uuid, data, response=False):
        assert response is False and len(data) <= 20
        self.buf += data
        if uuid == p.TX_FINAL:
            req, self.buf = p.parse_frame(bytes(self.buf)), bytearray()
            self.ops.append(req.op_code)
            resp = p.build_frame(p.GROUP_CONFIRM, req.op_code, req.message_id, self._answer(req))
            parts = p.fragment(resp, 20)
            for part in parts[:-1]: self.cbs[p.RX_DATA](None, bytearray(part))
            self.cbs[p.RX_FINAL](None, bytearray(parts[-1]))

    def _answer(self, req):
        if req.op_code == p.OP_LIST_WIDE: return b"\xff"
        if req.op_code == p.OP_LIST_NARROW:
            return b"\x00" + b"".join(a.to_bytes(2, "little") + bytes([len(i)]) + bytes(i) for a, i in
                                      [(4, [0]), (5, [0]), (101, [4, 11])])
        assert req.op_code == p.OP_GET
        n = (len(req.data)) // 4
        if self.reject_batch and n > 1: return b"\x07"
        out = b"\x00"
        for k in range(n):
            attr = int.from_bytes(req.data[4 * k:4 * k + 2], "little")
            for idx, val in sorted(DATA[attr].items()):
                out += attr.to_bytes(2, "little") + bytes([idx, 1, len(val)]) + val
        return out


def run(dev):
    s = client.Session(dev)
    async def go():
        await s.start()
        return await client.dump_attributes(s)
    return asyncio.run(go())


def test_dump_read_only_and_fallback():
    dev = FakeDevice()
    out = run(dev)
    assert out["values"]["5"]["0"] == b"Orbit".hex()
    assert out["values"]["101"] == {"4": "07000000", "11": "2a000000"}
    assert out["notes"] == ["Liste wide=True: EntryNotFound"]
    assert set(dev.ops) <= {p.OP_LIST_WIDE, p.OP_LIST_NARROW, p.OP_GET}   # nie Set (0x18/0x1D)


def test_dump_batch_rejected_falls_back_to_single():
    out = run(FakeDevice(reject_batch=True))
    assert out["failed"] == {} and "101" in out["values"] and "4" in out["values"]
