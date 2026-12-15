#!/usr/bin/env python3
"""Read-only Probe fuer Mobius-Geraete (Orbit 4 etc.). Schreibt NICHTS ans Geraet.

Nutzung:  pip install bleak
          python3 tools/probe.py scan            # Geraete suchen
          python3 tools/probe.py dump <ADRESSE>  # alle unterstuetzten Attribute lesen -> JSON
Wichtig: Mobius-App auf dem Handy vorher schliessen (nur eine BLE-Verbindung pro Geraet).
"""
import asyncio, importlib.util, json, pathlib, sys, time

from bleak import BleakClient, BleakScanner

_spec = importlib.util.spec_from_file_location(
    "protocol", pathlib.Path(__file__).resolve().parents[1] / "custom_components/aqua_illumination/protocol.py")
p = importlib.util.module_from_spec(_spec); sys.modules["protocol"] = p; _spec.loader.exec_module(p)


async def scan():
    found = await BleakScanner.discover(timeout=12, return_adv=True)
    for dev, adv in found.values():
        if (adv.local_name or "").upper() == "MOBIUS" or p.SERVICE_UUID in [u.lower() for u in adv.service_uuids]:
            print(dev.address, adv.rssi, {k: v.hex() for k, v in adv.manufacturer_data.items()})


class Session:
    def __init__(self, client):
        self.c, self.r, self.q, self.mid = client, p.Reassembler(), asyncio.Queue(), 0

    def _on(self, final):
        def cb(_, data):
            try:
                f = self.r.feed(bytes(data), final)
            except p.ProtocolError as e:
                print("Frame verworfen:", e); self.r = p.Reassembler(); return
            if f: self.q.put_nowait(f)
        return cb

    async def start(self):
        await self.c.start_notify(p.RX_DATA, self._on(False))
        await self.c.start_notify(p.RX_FINAL, self._on(True))

    async def request(self, build):
        self.mid = self.mid % 19999 + 1
        parts = p.fragment(build(self.mid), 20)
        for chunk in parts[:-1]:
            await self.c.write_gatt_char(p.TX_DATA, chunk, response=False)
        await self.c.write_gatt_char(p.TX_FINAL, parts[-1], response=False)
        return await asyncio.wait_for(self.q.get(), 10)


async def dump(address):
    async with BleakClient(address, timeout=30) as client:
        s = Session(client); await s.start()
        listing = None
        for wide in (True, False):
            f = await s.request(lambda m, w=wide: p.list_request(m, w))
            if p.status_of(f) == 0:
                listing = p.parse_list_confirm(f.data, wide); break
            print("Liste mit wide =", wide, "->", p.STATUS_NAMES.get(p.status_of(f)))
        if listing is None:
            sys.exit("Attributliste nicht lesbar")
        result, attrs = {}, sorted(listing)
        for i in range(0, len(attrs), 20):
            batch = attrs[i:i + 20]
            f = await s.request(lambda m, b=batch: p.get_request(m, [(a, 0, 0xFF) for a in b]))
            if p.status_of(f) != 0:  # Batch scheitert -> einzeln
                for a in batch:
                    g = await s.request(lambda m, a=a: p.get_request(m, [(a, 0, 0xFF)]))
                    if p.status_of(g) == 0:
                        result.update(p.parse_get_confirm(g.data))
                    else:
                        result[a] = {"status": p.STATUS_NAMES.get(p.status_of(g))}
            else:
                result.update(p.parse_get_confirm(f.data))
        out = {"address": address, "time": int(time.time()),
               "supported": {str(a): idx for a, idx in listing.items()},
               "values": {str(a): ({str(i): v.hex() for i, v in e.items()} if isinstance(next(iter(e.values()), b""), bytes) else e)
                          for a, e in result.items()}}
        name = f"dump_{address.replace(':', '')}.json"
        pathlib.Path(name).write_text(json.dumps(out, indent=1))
        print(f"{len(listing)} Attribute unterstuetzt, Dump in {name}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "scan":
        asyncio.run(scan())
    elif len(sys.argv) == 3 and sys.argv[1] == "dump":
        asyncio.run(dump(sys.argv[2]))
    else:
        print(__doc__)
