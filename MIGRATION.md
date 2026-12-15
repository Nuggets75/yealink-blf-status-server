# Kurz-Anleitung: bestehender Dockhand-Stack → Multi-Tenant

1. Backup des bestehenden `asterisk-state`-Volumes. Stack nicht verdoppeln.
2. ZIP nach GitHub (Root des bestehenden Repositories) hochladen.
3. In Dockhand den Inhalt von `docker-compose.remote.yml` verwenden (mit deinem GitHub-Benutzernamen), neue Variablen `ADMIN_PASSWORD`, `SIP_HOST`, `API_BIND_IP` ergänzen. Bisherige `SIP_PASSWORD`, `API_TOKEN` **nicht entfernen**, wenn `status01` übernommen werden soll.
4. Docker Image **rebuild**, Container deployen.
5. Nginx Proxy Manager wie bisher für `https://blf-api.<deine-domain>` → `http://<docker-host-privat>:8787` konfigurieren. Kein direktes öffentliches 8787.
6. `https://blf-api.<deine-domain>/admin` öffnen und anmelden.
7. Kunden anlegen → API-Key einmalig kopieren → Telefon anlegen → individuelle 3CX-XML-Vorlage herunterladen. XML niemals öffentlich committen.
8. Status mit Curl schalten und danach mit einem CFD `HTTP Request` bei der Änderung des globalen 3CX-Parameters senden.

WICHTIG: Status-BLFs können ab v1.5 pro Status eine eigene physische Taste erhalten. Weitere, nicht reservierte Tasten bleiben reguläre 3CX-Tasten. Der Asterisk-Server kontaktiert 3CX niemals direkt.

## Update auf Version 1.3

- GitHub-Projektdateien aktualisieren und in Dockhand **Image neu bauen** und deployen.
- Bestehendes Volume `asterisk-state` **nicht löschen**. Bestehende Kunden bleiben erhalten.
- Kunden lassen sich unter Administration nach Kennungs- und Passwortbestätigung
  dauerhaft mit allen zugehörigen Daten löschen.
- Vor Löschungen Backup anlegen; Löschung entfernt keine Vorlagen auf fremden 3CX-Servern.

## Update v1.4: frei waehlbares Status-BLF-Label

- GitHub-Dateien ersetzen, Image in Dockhand **neu bauen** und Container redeployen.
- Das Volume `asterisk-state` behalten (vorher sichern). Die Datenbank erhaelt
  automatisch die neue Spalte `phones.blf_label`, initial `Status`.
- Kunden, Telefone, SIP-Passwoerter, API-Schluessel und CFD-Aufrufe bleiben unveraendert.
- In `/admin` beim Kunden ein Telefon waehlen, auf **BLF-Label / XML herunterladen**
  klicken, Label nach Wunsch bearbeiten und **Label speichern und 3CX-XML herunterladen**
  waehlen. Neue und alte Telefone haben anfangs `Status` als Label.
- Die neue XML muss in 3CX als aktualisierte kundenspezifische Vorlage
  hinterlegt und das Telefon neu provisioniert werden, damit der Text sichtbar wird.
- Das BLF-Label darf 1-40 druckbare Zeichen enthalten, keine Zeilenumbrueche.
- Fuer diese reine Label-Aenderung muessen in Dockhand keine Variablen angepasst werden.

## Upgrade v1.4 -> v1.5: mehrere Statusanzeigen und frei wählbare Tasten

- **Datenbank-Migration automatisch**: `status_items` erhält die Spalten `display_label`, `blf_key`, `callflow` und `callflow_key`. Es werden keine SIP-Zugangsdaten, API-Keys oder Statuswerte neu erzeugt oder gelöscht.
- Die vorhandene erste BLF mit der internen Nebenstelle `9001` bleibt nach dem Update auf **Taste 1**. Andere bestehende Statusanzeigen erhalten zunächst **keine zugeordnete Taste**, um bestehende 3CX-Tasten nicht ungefragt zu überschreiben.
- Im Kundenportal **Statusanzeigen und Tastenplan** je Status konfigurieren: Label, BLF-Tastennummer, 3CX-Callflownummer (ohne zweite physische Anruftaste).
- Neu angelegte Statusanzeigen erhalten automatisch die kleinste freie interne BLF-Nummer ab `9001` **innerhalb dieses Kunden**. Derselbe Wert ist bei anderen Kunden zulässig, weil jeder Kunde einen eigenen Asterisk-SUBSCRIBE-Kontext hat. Bei Bestandskunden bleiben alle bisherigen Nummern unverändert.
- Das Programm verhindert, dass eine physische Taste gleichzeitig einer BLF und einer 3CX-Kurzwahl zugewiesen wird, oder doppelt für andere Statusanzeigen vergeben wird. 1–27 ist der Konfigurationsbereich, die tatsächlich verfügbaren Tasten unterscheiden sich je Yealink-Modell. Andere Tasten bleiben von 3CX verwaltet.
- Nach Änderung des Tastenplans **die individuelle Telefon-XML erneut herunterladen**, in 3CX ersetzen und das Telefon neu provisionieren. Änderungen an Tasten erfordern **keinen Asterisk-Reload**, die API-Statusmeldungen funktionieren unverändert.
- **Technische Einschränkung:** Eine einzelne Standard-BLF-Taste mit `linekey.N.line=2` kann auf den bisher getesteten Yealink-Telefonen den 3CX-Callflow nicht zuverlässig über Account 1 anrufen. Deshalb erzeugt v1.5 optional eine **getrennte** Kurzwahltaste (`type=13`, `line=1`), die den pro Status hinterlegten Callflow über 3CX wählt. Das Feld `callflow` allein steuert keine Aktion auf der BLF-Taste. Keine Serververbindung zur 3CX wird eingerichtet.
- Für die weiteren physischen DSS-Tasten gilt der alte Testablauf: Erst **ein Testtelefon** aktualisieren, 3CX-`View Configuration` prüfen und erst danach ausrollen.

## v1.5.1 – Eine Taste pro Status

- Das Feld "Separate 3CX-Anruftaste" wurde entfernt; bisher gespeicherte zweite Tastenpositionen werden bei Programmstart auf NULL gesetzt.
- Jeder Status reserviert nur seine BLF-Taste; nicht belegte Positionen bleiben durch 3CX provisionierbar.
- Ein individueller Callflow pro Status wird weiterhin gespeichert, aber eine per-Taste-Wahlaktion wird vom Generator noch nicht ausgegeben. Die erfolgreich erprobte Konfiguration des Benutzers ist dafuer zuerst zu uebernehmen.
- Keine Aenderungen an SIP-Konten, API-Keys, Kunden und Statuswerten. Volume beibehalten.

## Update v1.5.1 -> v1.6: Yealink T73W und weitere T7-Modelle

1. Das persistente Volume `asterisk-state` sichern, **nicht** löschen.
2. GitHub-Repository mit allen Dateien aus v1.6 ersetzen. Neu ist
   `templates/source-yealinkT7X.ph.xml`; der `Dockerfile` kopiert sie ins Image.
3. Dockhand: **Image neu bauen** und bestehende Stack-Konfiguration deployen;
   reiner Container-Neustart reicht nicht. Keine neuen Umgebungsvariablen.
4. Beim Telefon im Portal nun zwischen **T4/T5 XML** und **T7 XML** wählen.
5. T7 XML in 3CX installieren. T73W heißt im Modellblock
   `Yealink T73W [BLF <kunden-slug>]` und verwendet die eindeutige eigene
   `y200000000183.cfg` (im von 3CX erzeugten Inhalt prüfen).
6. Am **einen** Testgerät `View Configuration`, 3CX-Account 1, BLF-Account 2,
   Status-LED und alle nicht belegten Tasten verifizieren. Erst dann ausrollen.

Abgedeckt sind T73U/T73W/T74U/T74W/T77U/T85W/T87W. Bereits angelegte
Kunden, Statusanzeigen, API-Schlüssel, SIP-Passwörter und Geräte bleiben erhalten.
Der T7-XML-Export ist neu; für andere Modelle wird weiterhin der T4/T5-Export
verwendet. Der Callflow ist im Portal hinterlegt, wird aber noch nicht als
individuelle Wahlaktion je BLF-Taste ausgegeben. Kein Live-T73W-Test erfolgt.

## Upgrade v1.6 -> v1.7: Exklusive Notdienstgruppen

1. Das Docker-Volume `asterisk-state` sichern und erhalten.
2. GitHub-Dateien aus v1.7 vollständig übernehmen; Dockhand-Image **neu bauen**
   und vorhandenen Container neu deployen. Keine neue Compose-/Env-Variable.
3. Unter Kunde → Exklusive Statusgruppen die Gruppenkennung `notdienst` anlegen
   und alle sieben bisherigen Statusanzeigen auswählen. Vor der Gruppierung
   darf höchstens einer dieser Statuswerte auf EIN stehen.
4. In jedem betreffenden CFD-Schaltzweig nur den HTTP-POST mit `{"value":1}`
   für den **neuen** aktiven Status behalten; die sechs POSTs mit `{"value":0}`
   entfernen. Der Server übernimmt das gegenseitige Ausschalten automatisch.
5. Den gewünschten Notdienst mit einem Testanruf wechseln, die sieben LEDs
   kontrollieren und den HTTP-Status 200 prüfen. Bei 503 den gewünschten
   Status erneut senden, sofern 3CX den neuen Zustand bereits gespeichert hat.

**Kompatibilität:** Alle bestehenden Endpunkte, API-Schlüssel, SIP-Konten,
T4-/T5- und T7-XML-Downloads bleiben erhalten. Nur Statusanzeigen, die du
explizit zu einer Gruppe zusammenfügst, erhalten die Exklusivfunktion.
Einzelne `{"value":0}`-Aufrufe verhalten sich weiterhin wie bisher.
