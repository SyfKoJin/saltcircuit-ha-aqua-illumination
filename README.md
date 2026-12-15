# SaltCircuit – Aqua Illumination (inoffiziell)

Home-Assistant-Integration für AquaIllumination-Pumpen (getestet: Orbit 4) über das lokale Mobius-Bluetooth-Protokoll, ohne Cloud.
Nicht verbunden mit oder unterstützt von AquaIllumination.

**Status 0.2.0 (Entwurf):** nur Lesen. Sensoren, kein Schreiben ans Gerät.

## Entitäten (Orbit 4)
Pumpenleistung (%), Durchfluss (l/h), Leistungsaufnahme (W, standardmäßig aus – bei der Orbit 4 unzuverlässig), Fehlerstatus, Override-Modus, Firmware, Signalstärke und der Schalter **Verbindung halten**.

## Installation (Marketplace/HACS)
1. Repo als benutzerdefiniertes Repository (Typ Integration) hinzufügen und herunterladen.
2. Home Assistant neu starten. Die Pumpe wird per Bluetooth erkannt (sonst: Integration hinzufügen und auswählen).

## Wichtig
- Mobius erlaubt pro Gerät nur **eine** Bluetooth-Verbindung. Solange „Verbindung halten“ an ist, erreicht die Mobius-App die Pumpe nicht. Zum Nutzen der App den Schalter ausschalten.
- Das Signal muss für eine stabile Verbindung reichen (Adapter oder ESPHome-Proxy mit aktiven Verbindungen in der Nähe).

## Dump-Dienst (Diagnose, nur lesen)
`aqua_illumination.dump` liest alle unterstützten Attribute und speichert sie als `/config/aqua_illumination_dump_<ADRESSE>.json`. Zugangsdaten werden geschwärzt. Die Datei trotzdem nicht öffentlich teilen.

## Ohne Home Assistant
`python3 tools/probe.py scan` und `python3 tools/probe.py dump <ADRESSE>` (benötigt `bleak`, gibt Zugangsdaten **ungeschwärzt** aus).

## Ordner
- `custom_components/aqua_illumination/` Integration (`protocol.py`, `decode.py` ohne HA-Abhängigkeit)
- `tests/` Tests (`python3 -m pytest tests`)
- `tools/probe.py` Probe ohne HA

## Steuerung (ab 0.3.0, Vorabversion)

- `aqua_illumination.start_feed_mode` startet die Szene „Feed Mode“ (Dauer 10–3600 s, Standard 600 s). Die Pumpe läuft mit der in der Szene hinterlegten Leistung und kehrt danach selbst zum Zeitplan zurück.
- `aqua_illumination.resume_schedule` beendet eine laufende Szene sofort.
