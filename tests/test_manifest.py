import json
import pathlib

MANIFEST = pathlib.Path(__file__).parent.parent / "custom_components" / "aqua_illumination" / "manifest.json"


def test_manifest_valid():
    m = json.loads(MANIFEST.read_text())
    assert m["domain"] == "aqua_illumination"
    parts = m["version"].split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)
