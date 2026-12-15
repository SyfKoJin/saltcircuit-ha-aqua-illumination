# Changelog

## 0.7.0
- Neu: Rückwärtslauf im Zeitplan (`speed` negativ, nur -10 bis -30 %; Random nicht über Null hinweg). Binärsensor "Rückwärts", Zeitplan-Sensor markiert "(rückwärts)".
- Neu: Update-Entität "Firmware" meldet nur, wenn die Mobius-Cloud eine neuere Pumpen-Firmware kennt (Prüfung alle 12 h, kein Installieren).

## 0.6.3
- Neu: Diagnose-Sensor "Modell" (z. B. Orbit 4) mit Attributen Modell-ID, Seriennummer und Bootloader.

## 0.6.2
- Fix: Signal- und Adapter-Sensor bleiben auch bei ausgeschaltetem "Verbindung halten" verfügbar und zeigen dann, welche Adapter/Proxys die Pumpe sehen.

## 0.6.1
- Neu: Diagnose-Sensor "Bluetooth-Adapter (stärkster)" mit Attribut `adapter_signal` (alle Adapter/Proxys, die das Gerät sehen, mit RSSI).
- Salt-Circuit-Icon für die Integration (ab Home Assistant 2026.3 sichtbar).
- Automatische GitHub-Releases (`v<Version>`) bei jedem Push auf `main`, damit HA Versionsnummern statt Commit-Hashes zeigt.

## 0.6.0
- Neu: Taste "Override aufheben" (Override-Modus 705 = None). AllOff/Manual werden bewusst nicht angeboten.

## 0.5.2
- Fix: `set_time` blockierte sich selbst (Neuladen innerhalb der Sperre).

## 0.5.1
- Neu: Dienst `aqua_illumination.set_time` stellt die Pumpenuhr auf die HA-Zeit (Epoch, Gruppe 1; Zeitzone bleibt). Rueckgabe: Abweichung vorher/nachher.

## 0.5.0
- Neu: Tasten "Futtermodus starten" und "Zeitplan fortsetzen", Zahl "Futtermodus-Dauer" (10-3600 s, wird gemerkt).
- Neu: Sensoren "Szene" und "Szene Restzeit"; Diagnose "Uhr der Pumpe (Abweichung)" in Sekunden (Pumpenzeit minus HA-Zeit). Zeitplaene richten sich nach der Pumpenuhr.

## 0.4.0 – 2026-12-15
- Zeitplan (Schedule1, Attribut 500): neuer Sensor „Zeitplan (aktueller Block)“ (Diagnose; Attribut `bloecke` listet alle Blöcke); wird nur neu gelesen, wenn sich die Prüfsumme (501) ändert
- Dienste `aqua_illumination.read_schedule`, `set_schedule` und `restore_schedule`
- `set_schedule` prüft zuerst (Zeiten aufsteigend, Leistung 0–100 %, Pulse 2–30 s in 0,25-s-Schritten), sichert den alten Zeitplan als Datei `aqua_illumination_schedule_backup_<Seriennummer>_<Zeit>.json` im HA-Konfigurationsordner, schreibt, liest zurück und vergleicht Inhalt und Prüfsumme; bei Abweichung wird der alte Zeitplan automatisch zurückgeschrieben
- Schreibbare Modi: ConstantSpeed, Random, Pulse (Sync braucht einen Master und folgt später)
- Die Prüfsumme der Doku (CRC16 über die aktiven Punkte) stimmt mit dem Wert der Orbit 4 überein

## 0.3.0 – 2026-12-15
- Erste Schreibbefehle: Dienste `aqua_illumination.start_feed_mode` (Dauer 10–3600 s, Standard 600 s) und `aqua_illumination.resume_schedule`
- Beide geben die laufende Szene (ID, Gesamtdauer, Restzeit) als Antwort zurück; Schreiben nur an das einzelne Gerät, nie an die Gruppe
- Geplant: Zeitplan lesen/schreiben (mit Sicherung und Rücklesen), Override, Entitäten für Futtermodus

## 0.2.1 – 2026-12-15
- Leistungsaufnahme (W) ist standardmäßig deaktiviert: Die Orbit 4 meldet dort konstant 1 W (auch bei 30 % und 51 % Pumpenleistung), der Wert ist nur bei Vectra/NYOS belegt

## 0.2.0 – 2026-12-15
- Sensoren für AquaIllumination-Pumpen (getestet am Orbit 4): Pumpenleistung (%), Durchfluss (l/h, nur wenn die Pumpe einen Flussbereich meldet), Leistungsaufnahme (W), Fehlerstatus, Override-Modus, Firmware, Signalstärke
- Dauerhafte Bluetooth-Verbindung (Abfrage alle 15 s) mit automatischem Wiederverbinden
- Schalter „Verbindung halten“ (aus = Verbindung frei für die Mobius-App)
- Einrichtung per Bluetooth-Erkennung oder Auswahlliste, Identität über die Seriennummer
- Dump-Dienst schwärzt Zugangsdaten (Thread-Schlüssel, PIN, EUI) und nutzt bei eingerichteten Geräten deren Verbindung
- Der alte 0.1.0-Eintrag ohne Gerät bleibt harmlos und kann gelöscht werden

## 0.1.0 – 2026-12-15
- Protokollschicht (Frames, CRC16, Get/Attribut-Liste), Tests gegen Beispiel-Frames der Protokollbeschreibung
- Schreibgeschützter Dienst `aqua_illumination.dump` über HA-Bluetooth (Proxys/Adapter)
- Probe ohne HA (`tools/probe.py`)
