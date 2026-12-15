import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "aqua_illumination"))
import protocol as p
import pytest


def test_crc_check_value():
    assert p.crc16(b"123456789") == 0x29B1


def test_doc_example_get_model():
    # Beispiel aus der Protokollbeschreibung: Get Attribut 4, Index 0, Count 1, MsgID 2
    expected = bytes.fromhex("02DE170200000004000400000" "1A5AA")
    assert p.get_request(2, [(4, 0, 1)]) == expected


def test_doc_example_set_frame_crc():
    # Set-Beispiel (nur zur CRC-/Layout-Pruefung, wir senden kein Set)
    frame = p.build_frame(0xDE, 0x18, 1, bytes.fromhex("910100010401000000"))
    assert frame == bytes.fromhex("02DE180100000009009101000104010000" "00A7A8")


def test_roundtrip_and_errors():
    raw = p.build_frame(p.GROUP_CONFIRM, p.OP_GET, 7, b"\x00abc")
    f = p.parse_frame(raw)
    assert (f.op_code, f.message_id, f.data) == (p.OP_GET, 7, b"\x00abc")
    with pytest.raises(p.ProtocolError):
        p.parse_frame(raw[:-1] + b"\x00")
    with pytest.raises(p.ProtocolError):
        p.parse_frame(b"\x03" + raw[1:])


def test_fragment_reassemble():
    raw = p.get_request(1, [(a, 0, 1) for a in range(1, 12)])
    chunks = p.fragment(raw, 20)
    r = p.Reassembler()
    out = None
    for i, c in enumerate(chunks):
        out = r.feed(c, i == len(chunks) - 1)
    assert out is not None and out.op_code == p.OP_GET


def test_parse_get_confirm_merges_blocks():
    blk = lambda a, i, vals: a.to_bytes(2, "little") + bytes([i, len(vals), 1]) + bytes(vals)
    data = b"\x00" + blk(1, 3, [4, 0]) + blk(1, 5, [9]) + blk(4, 0, [7])
    out = p.parse_get_confirm(data)
    assert out[1] == {3: b"\x04", 4: b"\x00", 5: b"\x09"} and out[4] == {0: b"\x07"}


def test_parse_list_confirm():
    narrow = b"\x00" + (4).to_bytes(2, "little") + b"\x01\x00" + (101).to_bytes(2, "little") + b"\x02\x04\x0b"
    assert p.parse_list_confirm(narrow, wide=False) == {4: [0], 101: [4, 11]}
    wide = b"\x00" + (4).to_bytes(2, "little") + (1).to_bytes(2, "little") + (0).to_bytes(2, "little")
    assert p.parse_list_confirm(wide, wide=True) == {4: [0]}


def test_set_request_matches_doc_example():
    # Beispiel der Protokollbeschreibung: CurrentScene (401) = Szene 1 (Feed Mode), Dauer 0, MsgID 1
    assert p.set_request(1, 401, bytes.fromhex("01000000")) == bytes.fromhex("02DE180100000009009101000104010000" "00A7A8")


def test_set_request_group():
    f0 = p.set_request(1, 201, b"\x01\x02\x03\x04")
    f1 = p.set_request(1, 201, b"\x01\x02\x03\x04", group=1)
    assert f0[5:7] == b"\x00\x00" and f1[5:7] == b"\x04\x00"
