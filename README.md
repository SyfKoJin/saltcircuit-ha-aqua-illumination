# SaltCircuit – Aqua Illumination (inoffiziell)

Home-Assistant-Integration für AquaIllumination-Geräte (Start: Orbit 4) über das lokale Mobius-Bluetooth-Protokoll, ohne Cloud.
Nicht verbunden mit oder unterstützt von AquaIllumination.

**Status 0.1.0 (Entwurf):** nur ein schreibgeschützter Dump-Dienst. Er liest alle Attribute der Geräte in Reichweite und speichert sie als JSON. Entitäten und Steuerung folgen nach Auswertung des Dumps.

## Installation (Marketplace/HACS)
1. Repo als benutzerdefiniertes Repository (Typ Integration) hinzufügen und herunterladen.
2. Home Assistant neu starten, dann Einstellungen → Geräte & Dienste → Integration hinzufügen → „SaltCircuit – Aqua Illumination“.

## Probe (nur lesen)
1. Mobius-App auf dem Handy schließen (pro Gerät ist nur eine Bluetooth-Verbindung möglich).
2. Entwicklerwerkzeuge → Aktionen → `aqua_illumination.dump` ausführen (optional mit `address`).
3. Das Ergebnis erscheint als Antwort und liegt zusätzlich als `/config/aqua_illumination_dump_<ADRESSE>.json`.

Ohne Home Assistant: `python3 tools/probe.py scan` und `python3 tools/probe.py dump <ADRESSE>` (benötigt `bleak`).

## Ordner
- `custom_components/aqua_illumination/` Integration (`protocol.py` ohne HA-Abhängigkeit)
- `tests/` Tests (`python3 -m pytest tests`)
- `tools/probe.py` Probe ohne HA
