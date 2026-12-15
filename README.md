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

### Zeitplan (ab 0.4.0, Vorabversion)

- `aqua_illumination.read_schedule` gibt die Blöcke lesbar zurück, z. B. `00:00 Random 30-70 % (Varianz 500)`.
- `aqua_illumination.set_schedule` ersetzt den ganzen Zeitplan. Beispiel:

```yaml
action: aqua_illumination.set_schedule
data:
  points:
    - {time: "00:00", mode: Random, min_speed: 30, max_speed: 70, variance: 500}
    - {time: "22:00", mode: ConstantSpeed, speed: 40}
    - {time: "23:00", mode: Pulse, speed: 60, on_time: 5, off_time: 2.5}
```

  Modi: `ConstantSpeed` (`speed`), `Random` (`min_speed`, `max_speed`, `variance` 0–1000), `Pulse` (`speed`, `on_time`, `off_time` in Sekunden). Leistung 0–100 %. Vor dem Schreiben wird der alte Zeitplan als Datei gesichert.
- `aqua_illumination.restore_schedule` schreibt die neueste (oder die mit `file` benannte) Sicherung zurück.
