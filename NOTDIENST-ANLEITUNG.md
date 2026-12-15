# Exklusive Notdienst-Schaltung mit einer CFD-HTTP-Anfrage (v1.7)

## 1. Im BLF-Portal einrichten

1. Kunden öffnen und alle sieben Statusanzeigen wie bisher anlegen.
2. Jede Statusanzeige einer physischen BLF-Taste zuweisen (z. B. Tasten 1–7).
3. Unter **Exklusive Statusgruppen** eine Gruppe mit Kennung `notdienst` anlegen.
4. Die sieben Statusanzeigen auswählen und **Gruppe speichern**.
   Es darf höchstens einer der sieben Statuswerte zum Zeitpunkt der Einrichtung
   auf EIN stehen; andernfalls die weiteren Anzeigen zuvor auf AUS setzen.

Die sieben Statusanzeigen behalten ihre internen BLF-Nummern, Tastenlabels und
Tastenpositionen. Die Gruppe verändert die XML/Telefonprovisionierung nicht.

## 2. Den CFD vereinfachen

Nach dem erfolgreichen Ändern der 3CX-Notdienst-Einstellung wird **nur noch**
die neu aktive Person gemeldet. Die bisherigen sechs AUS-Abfragen entfallen.

Beispiel für neue aktive Person `anp`:

| CFD HTTP Request-Feld | Wert |
| --- | --- |
| URI | `"https://blf.DEINE-DOMAIN.com/v1/status/anp"` |
| Request Type | `POST` |
| Content Type | `application/json` |
| Content (3CX-String-Ausdruck) | `"{\"value\":1}"` |
| Header Name | `X-API-Key` |
| Header Value (3CX-String-Ausdruck) | `"blf_DEIN_ECHTER_KUNDENSCHLUESSEL"` |
| Timeout | 10 Sekunden empfohlen (sieben interne Asterisk-Statusmeldungen) |

Die äußeren Anführungszeichen in der CFD-Konfiguration sind nur
String-Ausdruck-Syntax. Sie werden nicht als Teil des HTTP-Headers gesendet.
Das Passwort bitte nie in öffentliches GitHub oder die Freigabe-XML kopieren.

Der BLF-Server setzt `anp` auf EIN/BUSY und die sechs anderen Mitglieder
auf AUS/NOT_INUSE. Bei der Auswahl einer anderen Person wird stattdessen
**deren bisherige** `/v1/status/<slug>`-URL mit `{"value":1}` verwendet.

## 3. Bestehende CFD-Aufrufe bleiben erhalten

* `/v1/status/<slug>` mit `{"value":1}`: Wenn Teil einer Gruppe, alle
  anderen Mitglieder automatisch ausschalten.
* `/v1/status/<slug>` mit `{"value":0}`: Nur diesen Status ausschalten.
* Nicht gruppierte Statusanzeigen funktionieren unverändert.
* Die API-Antwort ist bei Erfolg weiterhin HTTP 200; bei Asterisk-Fehlern
  wird HTTP 503 zurückgegeben. Auf Fehler reagieren und den gewünschten
  EIN-Aufruf später erneut senden, sofern 3CX die Änderung übernommen hat.

## 4. Rollout

1. Volume `asterisk-state` sichern.
2. GitHub-Projekt aktualisieren, in Dockhand **Docker-Image rebuild** und deployen.
3. Bestehendes Volume beibehalten, keine neue Umgebungsvariable nötig.
4. Zunächst einen Kunden mit sieben Statusanzeigen konfigurieren und testen.
5. Erst nach erfolgreichem Test die sechs alten AUS-HTTP-Requests im CFD
   entfernen bzw. die geänderte CFD-Version produktiv deployen.

Die Gruppenlogik ist serverseitig. **Kein erneuter 3CX-XML-Export oder
Yealink-Neuprovisionierung notwendig**, solange du nur Gruppenmitgliedschaften
änderst.
