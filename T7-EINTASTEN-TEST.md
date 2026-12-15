# T73W / T7: sieben Status-BLF-Tasten mit verschiedenen Callflow-Zielen

**Version 1.7.1, experimentelle T7-Wahlfunktion – kein abgeschlossener Hardwaretest.**

## Beispiel

| Physische Taste | Status | Interner Statuscode | Eigene Callflownummer |
| --- | --- | --- | --- |
| 1 | Person 1 | 9001 | 951 |
| 2 | Person 2 | 9002 | 952 |
| 3 | Person 3 | 9003 | 953 |
| 4 | Person 4 | 9004 | 954 |
| 5 | Person 5 | 9005 | 955 |
| 6 | Person 6 | 9006 | 956 |
| 7 | Person 7 | 9007 | 957 |

Der BLF-Server stellt sowohl `9006` als auch `956` als SIP-BLF-Hints auf
**denselben** Custom-Status bereit. Der neue T7-Export trägt für Taste 6
`linekey.6.value = 956` bei `linekey.6.line = 2` ein. Die API arbeitet weiter
mit `/v1/status/<slug>`. Das Alias erzeugt keine neue Statusanzeige.

## Vorgehen

1. Docker-Volume `asterisk-state` sichern.
2. GitHub-Quellcode mit v1.7.1 ersetzen. In Dockhand **Docker-Image rebuild**
   und Stack deployen. Bestehende Docker-Umgebungsvariablen und Volume
   unverändert lassen.
3. Pro Status **eine eindeutige rein numerische** 3CX-Callflownummer im
   Portal konfigurieren (z. B. Person 6 = 956). Bei gleichen Callflownummern
   für unterschiedliche Statusanzeigen bricht der Testexport mit Fehler ab.
4. Beim Telefon im Portal auf **T7 Ein-Tasten-Test (Callflownummer je BLF)**
   klicken und die XML für das T73W in 3CX als Custom Template hinterlegen.
5. In 3CX zuerst die erzeugte MAC-Konfiguration kontrollieren:
   `linekey.6.line = 2`, `linekey.6.type = 16`, `linekey.6.value = 956`.
   Die freie Taste 8 muss weiterhin aus der normalen 3CX-BLF-Logik stammen.
6. T73W neu provisionieren und per CFD die Person 6 aktivieren. Die LED
   muss rot werden, die übrigen grünen LEDs bleiben gemäß Gruppenstatus.
7. Taste 6 drücken. **Prüfen, ob ein ausgehendes INVITE bei 3CX (Account 1)
   ankommt.** Kommt es stattdessen bei Asterisk (Account 2) an, wird der
   Callflow über den gewünschten 3CX-Account *nicht* erreicht. Das ist
   weiterhin eine firmwareabhängige Grenze.

### SIP-Wählweg prüfen

Auf dem zentralen BLF-Asterisk die CLI aktivieren:

```bash
asterisk -rvvv
```

In der Asterisk-CLI:

```text
pjsip set logger on
```

Dann Taste 6 drücken. Zeigt die BLF-Asterisk-CLI ein `INVITE sip:956@...`,
ist der **Wählaccount weiterhin 2**, selbst wenn die Zielnummer richtig ist.
`pjsip set logger off` schaltet die Mitschrift wieder aus. Dabei vor dem Teilen
von Logs SIP-Daten/Passwörter schwärzen.

Im Fehlerfall die unveränderte **T7 bisherige 900x-Vorlage (Rückfall)** aus
Portal/Backup einspielen. Sie bietet sichere BLF-Überwachung, aber nicht die
individuelle Callflow-Wahl pro Taste.

**Architekturgrenze:** Der Asterisk-Server führt keine Telefonate zur
3CX-Anlage und kontaktiert sie niemals selbst. SIP-BLF-Aliase ersetzen keine
SIP-Account-Umschaltung. Ohne Nachweis des INVITE auf Account 1 ist dieser
Export kein fertiges produktives Wahlkonzept.
