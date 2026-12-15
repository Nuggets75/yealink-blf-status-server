# BLF Control Center v1.7.3 – T7-Anruf über 3CX-Profil 1 (Pilot)

**Neu:** Das T73W kann weiterhin je Taste den Status über Asterisk/Account 2
überwachen. Beim Tastendruck ruft es zunächst die zugehörige, mandantenlokale
Asterisk-Callflow-Aliasnummer an (Taste 6: `956` überwacht intern `9006`).
Asterisk beendet diesen Anruf und sendet nach einer kurzen Verzögerung eine
**SIP-NOTIFY-Nachricht `Event: ACTION-URI` an dasselbe registrierte Telefon**.
Darin stehen `key=number=956&outgoing_uri=...` und die **explizite SIP-Identität
von 3CX-Account 1**. Damit wird der anschließende Anruf *vom Telefon selbst*
über 3CX aufgebaut; Asterisk hat weiterhin keine Verbindung zur 3CX.
Der bisherige globale `newcall`-Versuch ist für die T7-Tasten deaktiviert.

## Einrichtung für das T73W

1. Das Docker-Volume `asterisk-state` inklusive `.api-key-fernet.key` sichern.
2. GitHub-Dateien aktualisieren, in Dockhand **Image neu bauen** und Stack
   redeployen; das vorhandene Volume weiterverwenden.
3. Im Portal **Kunde → Telefon → 3CX-Profil 1 für T7-Tastendruck** öffnen.
   Die SIP-Identität des **ersten Telefonkontos** eingeben, etwa
   `123@pbx.kunde.de`. Sie muss **genau dem im T73W unter Account 1
   verwendeten Benutzer/Registrar** entsprechen. **Nicht** die Callflownummer
   `956` eintragen, und **kein** Passwort. Die SIP-Identität ist auf dem
   Telefon oder in der 3CX-Provisionierung ersichtlich.
4. **3CX-Profil 1 speichern**. Der Server erzeugt automatisch die getrennten
   NOTIFY-Abschnitte für alle angelegten Callflow-Tasten dieses Telefons.
5. Den **einzigen** Button **„T7 XML herunterladen“** verwenden,
   in 3CX hinterlegen und zunächst **ein Test-T73W** neu provisionieren.
6. Taste 6 drücken. Kontrollieren, ob `956` jetzt tatsächlich als **neues
   INVITE über Account 1 zur 3CX** geht und die LED weiterhin Status `9006`
   zeigt. Für sieben Tasten müssen alle sieben Zielnummern einzeln stimmen.

**Wichtig:** Ohne gespeicherte 3CX-Profil-1-SIP-Identität wird der T7-XML-Export
für belegte Callflow-Tasten ausdrücklich abgelehnt. Die bisherigen Account-2-
Verbindungsversuche dürfen nicht als erfolgreiche 3CX-Wahl behandelt werden.
Eine vorhandene `callflow`-Nummer muss **rein numerisch**, innerhalb des Kunden
eindeutig und verschieden von internen BLF-Nummern sein.

**Technik:** Generiert werden `pjsip_notify.conf`, ein Asterisk-Dialplanzweig
pro Callback und ein asynchroner Worker `app/notify_dial.py`. Der ursprüngliche
Account-2-Anruf wird mit Normal Clearing beendet; der Worker sendet die
NOTIFY-Nachricht zeitversetzt (derzeit 1,2 s) über den registrierten
Asterisk-PJSIP-Endpunkt. Nur dieser authentifizierte SIP-Endpunkt darf den
jeweiligen Callback auslösen. HTTP Action URI bleibt gesperrt: das T7-Template
setzt `features.action_uri_limit_ip` leer. Die SIP-NOTIFY-Funktion wird
aktiviert; `features.show_action_uri_option = 0` deaktiviert die Rückfrage.

**Grenze des Teststands:** 44 automatisierte Tests einschließlich API,
Mandantentrennung, T7-XML, SIP-NOTIFY-Konfigurationsgenerierung und Callback-
Validierung sind erfolgreich. Es gibt hier **keinen echten Asterisk-/T73W-/3CX-
End-to-End-Test**. Das Verhalten bei einem gerade beendeten Gespräch über
Account 2, die Reaktion der T73W-Firmware und die Zustellung der NOTIFY an
ein bestimmtes Telefon müssen live geprüft werden. Keine Produktivfreigabe
ohne diesen Nachweis. Die T4/T5-XML wird durch diesen Mechanismus nicht
verändert. Die bestehende CFD-API/Notdienstgruppenfunktion ist unverändert.

---

## Neu in v1.7: Exklusive Statusgruppen – sieben Notdienste mit einem CFD-Aufruf

**Problem:** Bei einer Notdienstschaltung ist immer nur genau einer von sieben
Statuswerten aktiv. Bisher musste der 3CX Call Flow Designer den bisherigen
Notdienst ausschalten und danach alle anderen Statuswerte einzeln setzen.

**Lösung:** Unter **Kunde → Exklusive Statusgruppen** eine Gruppe, etwa
`notdienst`, anlegen. Die sieben bestehenden Statusanzeigen als Mitglieder
anhaken und **Gruppe speichern**. Mindestens zwei Mitglieder sind erforderlich.
Falls aktuell mehrere Mitgliedsstatus auf EIN stehen, diese zunächst bis auf
höchstens einen auf AUS stellen. Ein Status darf nur in einer Gruppe stehen.

Danach reicht genau **ein unveränderter API-Aufruf** je Schaltvorgang:

```http
POST /v1/status/anp
X-API-Key: <API-Schlüssel dieses Kunden>
Content-Type: application/json

{"value":1}
```

Wenn `anp` einer exklusiven Gruppe zugeordnet ist, wird `anp` auf **BUSY/Rot**
gesetzt und **jedes andere Gruppenmitglied** auf **NOT_INUSE/Grün**. Die
Statusdaten aller Mitglieder werden in einer gemeinsamen SQLite-Transaktion
aktualisiert. Über SIP/Asterisk werden die Anzeigen technisch nacheinander
synchronisiert (zunächst AUS, zuletzt der neue EIN-Wert). Diese Nachrichten
sind nicht gleichzeitig; bei einer CLI-Störung wird eine Wiederherstellung der
alten Asterisk-Zustände versucht und die API meldet **503**. CFD sollte
Fehler prüfen und den gewünschten Aktivierungs-POST wiederholen können.

Der gewohnte `POST /v1/status/NAME` mit `{ "value": 0 }` schaltet weiterhin
nur **diesen** Status aus. Alle Statuswerte **ohne exklusive Gruppe** bleiben
vollständig unabhängig; die URLs und pro-Kunde-API-Schlüssel bleiben gleich.

**CFD-Umbau:** Von den bisher sieben HTTP Request/WebInteraction-Komponenten
pro Schaltvorgang nur die Anfrage **`{ "value": 1 }` für den neu aktiven
Notdienst** behalten. Sechs Aus-Schalt-Requests entfernen. Der 3CX-Callflow
muss den neuen Notdienst zuerst in der 3CX-Konfiguration festlegen und danach
**genau einmal** die passende API informieren. Der Statusserver fragt die
3CX weiterhin niemals selbst ab. Bei anderen 3CX-Änderungswegen muss die
Statusmeldung ebenfalls ausgelöst werden.

**Kein neues Yealink-Template erforderlich:** Die Gruppenlogik betrifft nur
die serverseitigen Statusänderungen, nicht die SIP-Zugangsdaten oder die
BLF-Tastenpositionen. Die in v1.6 ergänzte separate T7X-Vorlage bleibt
enthalten. Bestehende Kunden, Statuswerte und API-Keys bleiben erhalten.

**Update:** `asterisk-state` sichern, GitHub-Dateien aktualisieren, in
Dockhand das **Docker-Image neu bauen und redeployen**; persistentes Volume
beibehalten. Die Datenbank erhält automatisch die Tabelle `status_groups` und
die nullable Spalte `status_items.group_id`. Bisherige Statuswerte sind
zunächst keiner Gruppe zugeordnet; Gruppen werden bewusst nicht automatisch
aus Namen geraten. Es sind **keine neuen Dockhand-Variablen** erforderlich.

---

## Neu in v1.6: Yealink T7-Serie / T73W

Die bisherige T4-/T5-Vorlage bleibt unverändert verfügbar. Zusätzlich enthält das
Projekt die vom Benutzer bereitgestellte **3CX-T7X-Originalvorlage** als
`templates/source-yealinkT7X.ph.xml`. Die Weboberfläche bietet am jeweiligen
Telefon jetzt **zwei getrennte XML-Downloads**:

- **T4/T5 XML herunterladen** (`/admin/phones/<ID>/template?family=t4x`)
- **T7 XML herunterladen** (`/admin/phones/<ID>/template?family=t7x`)

Die T7-XML unterstützt die in der bereitgestellten 3CX-Vorlage enthaltenen Modelle
**T73U, T73W, T74U, T74W, T77U, T85W und T87W**. Insbesondere T73W hat die
User-Agent-Kennung `SIP-T73W` und die benutzerdefinierte gemeinsame Konfiguration
`y200000000183.cfg` (Original: `y000000000183.cfg`). Die Modellnamen im XML-Header
und im y-Dateiabschnitt stimmen überein. Das separate Präfix `y200...` vermeidet
Kollisionen mit den T4-/T5-Dateien `y100...` innerhalb derselben 3CX. Bei schon
bestehenden anderen eigenen Vorlagen muss auch dieses Präfix auf Eindeutigkeit
geprüft werden.

Die generierte T7-Vorlage erhält den **unveränderten 3CX-Account 1** und den
individuellen **Asterisk-SIP-Account 2** für das jeweilige Telefon. Die im
Kundenportal ausgewählten Statusanzeigen werden in **allen vier T7-
Modellgruppen** exakt in den betreffenden nativen 3CX-Tastenblöcken ersetzt;
unbelegte Tasten, Tasten für Erweiterungsmodule und die ursprünglichen
3CX-Verzweigungen bleiben unverändert. Die interne BLF-Nummer ist weiterhin
kundenspezifisch (z. B. 9001).

**Installation:** GitHub-Dateien vollständig ersetzen, in Dockhand **Docker-Image
neu bauen und redeployen**, bestehendes Volume `asterisk-state` beibehalten.
Eine Migration oder Änderung der API-Schlüssel/SIP-Zugangsdaten ist nicht nötig.
Anschließend Telefon im Portal aufrufen, T7-XML herunterladen, in 3CX als
Custom Template für das T73W-Modell hinterlegen und zunächst ein einzelnes
T73W reprovisionieren. In der 3CX-Ansicht der erzeugten MAC-Config prüfen:
`account.2.enable = 1`, `linekey.N.type = 16`, `linekey.N.line = 2`,
`linekey.N.value = <Callflow-Alias>` (falls eine eindeutige numerische
Callflownummer konfiguriert wurde) und korrekte Modell-y-Datei.

**Stand der Verifikation:** XML-Struktur, vollständige Modellnamen, vier
Tastenblöcke, SIP-Account 2, mehrere Statusanzeigen, nicht zugeordnete 3CX-
Tasten und Web-Downloads sind automatisiert geprüft. Eine echte 3CX-
Provisionierung und der Callflow-Tastendruck am T73W wurden **nicht** getestet.
**Historischer Hinweis (v1.6):** Zu dieser Zeit gab es noch keine serverseitige
Wählbehandlung. In v1.7.3 wird sie für T7 über den BLF-Alias und SIP NOTIFY
realisiert; T4/T5 behalten ihre bisherige XML-Logik.

---

## Update v1.5.1 (Ein-Tasten-Belegung)

Die optionale zweite 3CX-Anruftaste wurde entfernt. Status, BLF-Taste und
Callflownummer liegen in derselben Portal-Zuordnung. Dieser Abschnitt beschreibt
v1.5.1; der T7-Callback in v1.7.3 ist oben dokumentiert.

# Yealink BLF Control Center – zentraler Multi-Tenant-Statusserver

Version: **1.7.4 Test-/Pilotversion** · ein Asterisk mit PJSIP, Python-API und browserbasierter Kundenverwaltung · keine Verbindung *vom Server zur 3CX*.

## Funktionsprinzip

```text
3CX CFD (Kunde A)  --HTTPS POST mit Kunden-API-Schlüssel-->  Nginx Proxy Manager:443
                                                             |
                                                             v
                                               BLF Control Center:8787/TCP
                                                 SQLite + Asterisk CLI
                                                             |
                                                             v
Yealink Telefon (Kunde A): SIP REGISTER/SUBSCRIBE -> Asterisk:5062/UDP -> SIP NOTIFY -> LED
```

- Ein zentraler Container für viele Kunden/Anlagen; keine 3CX-Trunks, keine Polling-Verbindung des Statusservers zu Kunden-PBXen.
- Getrennte SIP-Accounts pro **Telefon**, eigene Asterisk-Kontexte und Statuswerte pro **Kunde**. BLF-Nebenstelle `9001` darf bei jedem Kunden dieselbe Nummer sein.
- Eigener API-Schlüssel pro Kunde, der **den Kunden bestimmt**; ein Client kann nicht durch Manipulation von Kunden-IDs andere Anlagen steuern.
- Admin-Weboberfläche unter `/admin` mit Login, Kunden, Telefonen, Statuswerten, API-Key-Rotation und manueller Statusprüfung.
- Sichere, kundenspezifische 3CX-Custom-Template-Downloads (enthalten SIP-Passwörter). **Statusanzeigen können auf frei wählbare physische Tasten** 1–27 verteilt werden, soweit das jeweilige Yealink-Modell diese unterstützt. Standardmäßig liegt der erste Status weiterhin auf Taste 1; **alle anderen, nicht zugewiesenen Tasten bleiben bei 3CX**.
- Die Callflow-Nummern (etwa 951) bleiben ausschließlich auf der 3CX-Seite. Der Statusserver ruft **keine** 3CX an.

### Hinweis zur Tastenkonfiguration

Der BLF-Status wird über SIP-**Account 2** vom Asterisk-Server abonniert. Jede Statusanzeige erhält eine einzige physische Taste; es gibt keine optionale zweite 3CX-Wahltaste mehr. Der Benutzer hat die kombinierte Status-/Callflow-Funktion auf seinem Telefon als funktionierend bestätigt. **Die automatische Erzeugung verschiedener Callflow-Wahlaktionen je BLF-Taste ist im aktuellen XML-Generator noch nicht implementiert:** Die Callflownummer wird gespeichert, die BLF-Status-Taste provisioniert. Dafür muss die konkret funktionierende Yealink-Vorlage eingebunden werden. Unbelegte Tasten bleiben von 3CX verwaltet.

## Upgrade vom bisherigen `blf-asterisk`-Testcontainer

**Vorher: Backup des bestehenden Docker-Volumes `asterisk-state` erstellen.** Die neue Version verwendet **dasselbe** Volume und denselben Container-Namen. Bitte **keine zweite Instanz** parallel auf Port 5062 starten.

1. Die vollständigen Dateien dieses ZIP ins Root-Verzeichnis des bisherigen GitHub-Repositories `yealink-blf-status-server` hochladen. Keine `.env`-Datei mit Geheimnissen committen.
2. Dockhand: Bei einem **manuell angelegten Stack mit GitHub-Remote-Build** den Inhalt von `docker-compose.remote.yml` übernehmen und `DEIN-USERNAME` in der GitHub-URL ersetzen. Ein *privates* GitHub-Repository braucht Git-Authentifizierung bzw. einen Dockhand Git-Stack mit `docker-compose.yml` (`build.context: .`).
3. Die **bestehenden Variablen** `SIP_PASSWORD` und `API_TOKEN` für die einmalige Übernahme des bisherigen `status01`-Testkontos **beibehalten**. Ergänzen:

   ```env
   ADMIN_PASSWORD=<starkes-einmaliges-Passwort-mindestens-20-Zeichen>
   SIP_HOST=blf.deine-domain.de
   API_BIND_IP=192.168.178.100
   API_PORT=8787
   SIP_PORT=5062
   ```

   `API_BIND_IP` ist die **private Docker-Host-IP**, auf der Nginx Proxy Manager zugreifen kann. Sitzt Nginx auf demselben Host *außerhalb* von Docker, kann `127.0.0.1` verwendet werden. `0.0.0.0` ist aus Sicherheitsgründen absichtlich nicht erlaubt.

4. Falls der Docker-Host **direkt** eine öffentliche IPv4 besitzt, `SIP_PUBLIC_IP` und `SIP_LOCAL_NET` leer lassen. Hinter NAT diese Parameter passend konfigurieren (SIP_PUBLIC_IP akzeptiert gegenwärtig nur IPv4). FQDN des Servers ist für Telefone `SIP_HOST`; ein HTTP-Nginx-Proxy kann **kein SIP/UDP** weiterleiten.
5. In Dockhand: **Image neu bauen und Stack neu erstellen/deployen**. Neue Version übernimmt bei **erster Datenbankinitialisierung** `status01`, `SIP_PASSWORD`, `API_TOKEN` als Kunden `testanlage`, BLF-Nummer 9001. Ein erneutes Provisionieren/Registrieren des Testtelefons kann nach dem Upgrade erforderlich sein. Der vorübergehend sichtbare SIP-Status kann sich ändern, da sich der Asterisk-Hint-Kontext geändert hat.
6. Der Initialwert für die übernommene Testanlage ist AUS (`0`); gewünschten Istwert nach dem Update über das Admin-Webinterface oder den bisherigen API-Schlüssel erneut melden. Wenn die neue DB existiert, werden `SIP_PASSWORD`/`API_TOKEN` nicht erneut importiert oder zurückgesetzt.
7. Logs, SIP-Registrierung und Hint prüfen:

   ```bash
   asterisk -rx "pjsip show contacts"
   asterisk -rx "core show hints"
   asterisk -rx "pjsip show subscriptions inbound"
   ```

   Diese Befehle **direkt** in der Dockhand-Shell des Containers eingeben (nicht `docker exec` innerhalb des Containers).

### Persistenz

Datenbank und generierte Asterisk-Konfiguration liegen im persistenten Docker-Volume unter `/var/lib/asterisk/blf`. Keine SIP-/API-Secrets in Docker-Images, GitHub oder Logs ablegen. Der Admin-Login verwendet ein PBKDF2-gehashtes Passwort, API-Schlüssel werden zur API-Authentifizierung als SHA-256-Hash und für die optionale Wiederanzeige zusätzlich verschlüsselt (Fernet) gespeichert. SIP-Passwörter werden zum Generieren der PJSIP-Konfiguration **im geschützten lokalen Datenbank-Volume im Klartext** benötigt; schützt dieses Volume samt Backups entsprechend. Die Admin-Passwort-Umgebungsvariable wird nur bei der **Ersteinrichtung** für die Datenbank verwendet; danach ist ein Passwortwechsel über `/admin/password` möglich.

## Nginx Proxy Manager: HTTPS

Die normale HTTP/HTTPS-Weiterleitung ist **nur für die Verwaltungs-/CFD-API** geeignet, nicht für SIP.

| Option | Einstellung |
|---|---|
| Domain Names | `blf-api.deine-domain.de` |
| Scheme | `http` |
| Forward Hostname/IP | Private Docker-Host-IP aus `API_BIND_IP` |
| Forward Port | `8787` |
| SSL | Öffentlich gültiges Zertifikat, Force SSL einschalten |
| Router | Eingehend HTTPS 443 zu Nginx; **kein** öffentlicher TCP-Port 8787 |
| Firewall | TCP 8787 ausschließlich aus Richtung Nginx erlauben |
| SIP | Weiterhin UDP 5062 direkt an Asterisk-Docker-Host |

Sicherheitsmaßnahmen: Admin-Zugriff auf `/admin` über Nginx nach Möglichkeit zusätzlich auf Verwaltungs-IP/VPN beschränken. Asterisk-SIP nur für benötigte Standorte zulassen, soweit sinnvoll. Bei 100 dynamischen Kunden-IP-Adressen langfristig SIP/TLS, Monitoring und Fail2ban/Firewall-Konzept prüfen. HTTPS-Zertifikat auf Nginx aktualisieren, Proxy und Container patchen. Für Dauerbetrieb die Netzwerkschnittstellen und Administration weiter härten.

## Webinterface: Kunden hinzufügen

1. `https://blf-api.deine-domain.de/admin` öffnen. Beim ersten Start mit `ADMIN_PASSWORD` anmelden.
2. **Neuen Kunden anlegen** (`name`, eindeutige `slug`-Kennung). Standardstatus `spontanschaltung` mit BLF-Nummer `9001` wird automatisch eingerichtet.
3. API-Schlüssel nach der Anlage sicher verwahren. Bei Schlüsseln aus Version 1.2 kann er später nach erneuter Admin-Passwortprüfung unter **API-Schlüssel anzeigen** eingesehen werden. Schlüssel aus der alten Version lassen sich nur anzeigen, wenn der frühere `API_TOKEN` noch bekannt ist; sonst einmalig **API-Schlüssel neu erzeugen** verwenden (alter Schlüssel verliert dann sofort seine Gültigkeit).
4. Ein **Telefon hinzufügen**, Bezeichnung eingeben. Das neue SIP-Konto wird serverseitig erzeugt und Asterisk neu geladen.
5. Beim Kunden unter **Statusanzeigen und Tastenplan** pro Status BLF-Taste, Beschriftung und Callflownummer einstellen. Anschließend beim Telefon **Tastenplan / XML herunterladen** öffnen und die gewünschte Modellfamilie **T4/T5 oder T7** auswählen. Das ältere individuelle Telefonlabel für Taste 1 bleibt vorerst als Kompatibilitätsfeld verfügbar.
6. Kunden bei Bedarf deaktivieren, zusätzliche Statusressourcen (z. B. `notbetrieb`) hinzufügen und aktuelle Zustände im Webinterface überprüfen. Die interne BLF-Nummer wird automatisch vergeben.

**Wichtig:** Der Template-Download ist personalisiert und enthält das SIP-Passwort für Account 2. **Nicht auf öffentliches GitHub hochladen**, nicht unverschlüsselt versenden.

## 3CX-Vorlage für Steuerungs-Telefone

Die beigefügte Originalvorlage `templates/source-yealinkT4x.ph.xml` stammt aus der bereitgestellten 3CX-Konfiguration. Die Admin-Oberfläche erzeugt daraus eine personalisierte Version mit:

- unverändertem Account 1 (3CX)
- einem für dieses Telefon individuellen Account 2 mit SIP-Domain aus `SIP_HOST` und Port 5062
- pro zugewiesener Statusanzeige einer **BLF** mit `linekey.N.type=16`, `linekey.N.line=2`, automatisch erzeugter `linekey.N.value` (z. B. `9001`) und konfigurierbarem Label
- keine zusätzliche 3CX-Wahltaste; nur eine physische Taste je Statusanzeige
- **allen anderen, nicht zugewiesenen Tasten** gemäß unveränderter 3CX-DSS-Belegung
- eigenem Vorlagennamen und abgewandelten Yealink-y-Dateinamen (`y100...`) gegenüber der Standardvorlage

Unterstützte Zielgruppen der spezifischen Belegung sind die aus v1.4 bekannten T46S/T54W-Modelle sowie T40G, T42G, T46G (Modellname in 3CX: Yealink T46) und T48G. Pro Gerät nur tatsächlich vorhandene Tasten belegen; die höchstmögliche physische Tastennummer ist modellabhängig.

**Einbindung in 3CX:** Nach 3CX-Anleitung ein Custom Phone Template für den jeweiligen Kunden anlegen und das personalisierte XML als Basis verwenden, z. B. unter dem vorgesehenen `CustomTemplates/phones/`-Verzeichnis auf einer selbst verwalteten Installation. Bei einer per 3CX-UI erzeugten Vorlagenkopie beachten, dass Namen, Modelle und y-Dateinamen zueinander passen. Je nach 3CX-Edition/Hosting kann der Zugriff auf die Vorlagen eingeschränkt sein. Das **Ändern eines Custom Templates hebt die normale 3CX-Unterstützung für das Telefon teilweise auf**. Vor Einsatz immer `View Configuration` kontrollieren und eine gezielte Reprovisionierung **nur eines Testtelefons** durchführen. Die `y100...` (T4/T5) bzw. `y200...` (T7) Dateinamen müssen pro PBX eindeutig sein und gegebenenfalls angepasst werden, falls andere Custom Templates sie bereits verwenden.

**3CX-Tests nach Reprovisionierung:** Account 1 weiterhin registriert, Account 2 registriert, nur die im Kundenportal ausgewählten BLF-Status-Tasten werden gesetzt, die übrigen Tasten bleiben bei 3CX. Die zugehörige IP-Phone-Template-Dokumentation ist in der 3CX-Webseite beschrieben: https://www.3cx.com/docs/custom-ip-phone-templates/

Die mitgelieferte Datei `templates/BEISPIEL-KEINE-ECHTEN-ZUGANGSDATEN.xml` ist **nur ein Muster mit Platzhalterwerten**; sie ist nicht direkt für eine Kundenanlage geeignet. Das richtige XML wird über `/admin` nach dem Anlegen des Telefons exportiert.

## 3CX CFD: Status per HTTPS melden

> 3CX → HTTPS ist die **einzige** Schnittstelle zwischen PBX und diesem Statusserver. Vom Statusserver wird **keine Anfrage zur 3CX gesendet**.

### Ziel-Endpunkt

```http
POST https://blf-api.deine-domain.de/v1/status/spontanschaltung
Content-Type: application/json
X-API-Key: blf_<kundenspezifischer-schluessel>

{"value":1}
```

- `value: 1` = **EIN / BUSY / rote BLF**
- `value: 0` = **AUS / NOT_INUSE / grüne BLF**
- **Kunden-ID wird nicht übertragen!** Die API identifiziert den Kunden aus dem API-Schlüssel.
- Für andere Statusnamen z. B. `/v1/status/notbetrieb`; sie müssen vorher im Dashboard angelegt werden.
- Die alte Route `/v1/status` steht als Alias für `spontanschaltung` bereit.

### Konfiguration im Call Flow Designer

3CX CFD-Komponente **HTTP Request** *nachdem* der 3CX-Globale-Parameter erfolgreich geschrieben wurde:

| CFD-Property | Beispiel |
|---|---|
| RequestType | `POST` |
| URI (String-Expression) | `"https://blf-api.deine-domain.de/v1/status/spontanschaltung"` |
| Content-Type | `application/json` |
| Headers: Name | `X-API-Key` (als Header-Name ohne zusätzliche Quotes) |
| Headers: Value (Expression) | `"blf_DEIN_KUNDEN_TOKEN"` |
| Timeout | `5` Sekunden |
| Content (für EIN als String-Expression) | `"{\"value\":1}"` |
| Content (für AUS als String-Expression) | `"{\"value\":0}"` |

HTTP-Request-Komponente und Properties: https://www.3cx.com/docs/manual/cfd-components/

**Keine Toggle-API verwenden.** Der CFD muss den *wirklichen neuen Wert* `0` oder `1` melden, damit wiederholte Meldungen idempotent bleiben. Wenn andere Wege den 3CX-Parameter ändern, müssen diese ebenfalls die API informieren. Andernfalls wird die LED irgendwann veraltet sein. `ResponseStatusCode == 200` im CFD prüfen, Fehler protokollieren und gegebenenfalls Statusmeldung wiederholen.

### Curl-Test

```bash
curl --fail-with-body -X POST 'https://blf-api.deine-domain.de/v1/status/spontanschaltung' \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: blf_KUNDEN_API_TOKEN' \
  --data '{"value":1}'
```

Erfolgsantwort:

```json
{"ok":true,"value":1,"state":"BUSY","status":"spontanschaltung"}
```

Fehler: `401` Schlüssel ungültig, `400` ungültiger JSON-Wert, `404` Status existiert nicht, `429` mehr als 60 Änderungen/Minute/Kunde, `503` Asterisk nicht erreichbar.

**HTTP 200 bedeutet:** Asterisk hat den Änderungsbefehl angenommen, *nicht* dass jeder Yealink die NOTIFY-Nachricht erhalten hat. Für größere Rollouts SIP-Watcher, Registrierung, Monitoring und Konflikte mit 3CX-NAT/STUN beobachten.

## Tests, Wartung, Grenzen

Lokale Logik- und HTTP-Tests ohne Docker/Asterisk:

```bash
python3 -m unittest discover -s tests -v
```

Das Paket hat automatisierte Testfälle für Login, CSRF, Tenant-API-Isolation, Token-Rotation, Migration und XML-Export. **Ein Docker-Build, der echte Asterisk-Prozess sowie eine 3CX-End-to-End-Provisionierung wurden in dieser Umgebung nicht getestet.** Deshalb zuerst in einer Testanlage deployen und überwachen; nicht unmittelbar an 100 Anlagen ausrollen.

Asterisk-Prozesse nutzen auch im Leerlauf CPU für SIP-Registrierungen, Timer und Watcher. 1–2 % können bei der aktuellen Testanlage normal sein; vor Rollout Last mit ca. 100 SIP-Konten messen, auch nach stündlichen Statuswechseln. SQLite und ein einzelner Docker-Host sind für diese Größenordnung plausibel, aber noch nicht lastgetestet oder hochverfügbar. Datenbankvolumen regelmäßig sichern, Wiederherstellung üben. Langfristig empfehlen sich rollenbasierte Admin-Logins, zweite Administratoren/MFA, TLS für SIP, Audit-Anzeige, IP-Rate-Limiting am Proxy und echte HA-Tests.

## Update 1.0.1 – Fix fehlendes Python-Standardmodul `hmac`

Die erste Multi-Tenant-Dockerfile installierte `python3-minimal`. Unter Ubuntu 24.04
fehlen dadurch fuer diese Anwendung erforderliche Standardbibliotheksmodule wie
`hmac`. Die Dockerfile installiert jetzt das vollstaendige Ubuntu-Paket `python3`.
Ein Import-Smoke-Test im Docker-Build prueft die benoetigten Module.

**Vorgehen fuer bestehende Dockhand-Stacks:** Die korrigierte `Dockerfile` nach
GitHub committen (alle anderen Dateien koennen bleiben). In Dockhand einen
**neuen Build des Images** starten und danach den Container neu erstellen.
Ein Container-Neustart ohne neuen Image-Build behebt den Fehler **nicht**.
Die `docker-compose.remote.yml` und alle bestehenden Umgebungsvariablen koennen
unveraendert bleiben. Das persistente `asterisk-state`-Volume nicht loeschen.

## Update: Yealink-T4x-G-Serie (T40G, T42G, T46G, T48G)

Die generierte kundenspezifische Vorlage enthält nun zusätzlich die Modelle:

| Hardware | 3CX-Modellbezeichnung | SIP-User-Agent | Yealink-Common-CFG |
|---|---|---|---|
| T40G | Yealink T40G | SIP-T40G | y100000000076.cfg |
| T42G | Yealink T42 | SIP-T42G | y100000000029.cfg |
| T46G | Yealink T46 | SIP-T46G | y100000000028.cfg |
| T48G | Yealink T48 | SIP-T48G | y100000000035.cfg |

Die `y100...`-Namen sind die für den 3CX-Custom-Template-Export geänderten
`y000...`-Dateinamen, um Kollisionen mit der Originalvorlage zu vermeiden.
Der Generator reserviert für diese Geräte Taste 1 als BLF `9001` über
SIP-Account 2. Die ab Taste 2 von 3CX provisionierten Einstellungen bleiben
modellabhängig erhalten. Es werden keine Callflow-Tasten fest vorbelegt.

**Vorhandene Kunden/Telefone bleiben erhalten.** Beim Upgrade nur den
GitHub-Code aktualisieren, in Dockhand das Docker-Image **neu bauen** und den
Stack neu erstellen. Das persistente `asterisk-state`-Volume nicht löschen.
Danach im Admin-Webinterface beim vorhandenen Kunden/Telefon die XML-Vorlage
**neu herunterladen** und in der jeweiligen 3CX-Instanz hinterlegen.
Bereits exportierte XML-Dateien aktualisieren sich nicht automatisch.

Ältere G-Geräte sind in aktuellen 3CX-Versionen teils nicht mehr offiziell
unterstützt; nach der Anpassung bitte zuerst an einer Testanlage die
3CX-Modellauswahl sowie das tatsächliche Provisionieren des T46G prüfen.
Ein Custom-Template kann je nach 3CX-Version und Bereitstellungsmodell
zusätzliche Einschränkungen haben. Für manche Modelle kann eine
Neuprovisionierung bzw. ein Werksreset nötig sein.


## Version 1.2 – Telefon löschen, API-Key anzeigen und T4x-G-Serie

- **Telefon löschen:** Unter Kunde → Telefone → **Verwalten / löschen** die
  Details des Telefons öffnen. Den Abschnitt „Telefon dauerhaft löschen“
  ausklappen, zur Bestätigung die SIP-Kennung eintippen und löschen.
  Der SIP-Account wird aus Datenbank und generierter PJSIP-Konfiguration
  entfernt und ein Asterisk-Reload ausgelöst. Exportierte XML-Dateien
  enthalten weiterhin die früheren Zugangsdaten, die nach erfolgreichem
  Reload keine gültige Registrierung mehr ermöglichen sollen.
- **API-Key anzeigen:** Auf der Kundendetailseite „API-Schlüssel anzeigen“
  ausklappen und das Admin-Passwort erneut eingeben. Der Schlüssel wird nur
  auf der explizit angeforderten Antwortseite sichtbar; diese wird mit
  `Cache-Control: no-store` ausgeliefert. Neukunden- und rotierte Schlüssel
  werden verschlüsselt im SQLite-Volume gespeichert (Fernet/AES).
- **Bestehende API-Keys:** Die alte Version hat ausschließlich SHA-256-Hashes
  gespeichert; diese können nicht rückgängig gemacht werden. **Ausnahme:**
  Ist der frühere `API_TOKEN` noch als Dockhand-Variable vorhanden und der
  Hash stimmt überein, übernimmt das System diesen Wert verschlüsselt.
  Anderenfalls für eine erneute Anzeige **einmalig rotieren**. Danach muss
  der neue Schlüssel im betreffenden CFD hinterlegt werden.
- **Verschlüsselungsschlüssel:** Bei erster Initialisierung wird
  `/var/lib/asterisk/blf/.api-key-fernet.key` erstellt (Dateimodus 0600).
  **Diesen Schlüssel zusammen mit dem Datenbank-Volume sichern.** Fehlt
  er später und liegen verschlüsselte API-Schlüssel vor, startet die Anwendung
  aus Sicherheitsgründen nicht mit einem neu erzeugten Schlüssel. Das
  Volume und sein Backup dürfen nicht öffentlich zugänglich sein. Die
  verschlüsselte Speicherung schützt nicht vor einem Angreifer, der
  sowohl Datenbank als auch Schlüsseldatei kontrolliert.
- **Python-Laufzeit:** Das Image enthält jetzt `python3-cryptography` aus
  Ubuntu und testet den Import beim Docker-Build. Image in Dockhand neu
  **bauen** und Stack **neu erstellen**. Die Compose-Datei muss nicht geändert
  werden; das `asterisk-state`-Volume unbedingt beibehalten.
- **Yealink T46G:** In der kundenspezifisch generierten Vorlage als Modell
  **„Yealink T46 [BLF kundenkennung]“** verfügbar. Zusätzlich T42G als
  „Yealink T42“, T48G als „Yealink T48“; T40G war bereits enthalten.
  Bereits gespeicherte Kunden müssen die XML einfach neu herunterladen und
  die aktualisierte Vorlage in der 3CX importieren. Taste 1 ist die
  Status-BLF; übrige Tasten bleiben in 3CX konfigurierbar.

**Sicherheitshinweis:** Der Zugang zum `/admin`-Interface sollte zusätzlich
in Nginx durch VPN oder IP-Allowlist eingeschränkt werden. Die Möglichkeit,
API-Schlüssel wieder anzuzeigen, ist bewusst nur für authentifizierte
Administratoren nach erneuter Passwortprüfung implementiert.


## Version 1.3 – Kunden dauerhaft löschen

Unter **Kunde → Administration → Kunde dauerhaft löschen** kann eine komplette
Kundenanlage gelöscht werden. Die Schaltfläche erfordert die exakte Kundenkennung,
das aktuelle Admin-Passwort sowie den üblichen CSRF-Schutz. Entfernt werden
alle API-Schlüssel, Statuswerte, Telefone/SIP-Konten und kundenbezogenen
Anwendungs-Auditeinträge. Ein minimaler Löschvorgang ohne Kundennamen verbleibt
im Audit-Log. Alte API-Schlüssel sind danach ungültig, SIP-Konten werden aus der
generierten Asterisk-Konfiguration entfernt und Asterisk wird neu geladen.

**Vor dem Löschen:** Volume-Backup erstellen, CFD-Zugänge entfernen und sicherstellen,
dass der Kunde wirklich gelöscht werden soll. Bestehende 3CX-Custom-Templates
und bereits provisionierte Telefonkonfigurationen werden **nicht** automatisch
auf entfernten 3CX-Anlagen geändert – der BLF-Server verbindet sich nie zu 3CX.
Backups und externe Logs bleiben unabhängig von der Datenbanklöschung erhalten.

Eine zusätzliche Migrationssperre verhindert, dass beim Löschen des letzten
Kunden die frühere Testanlage nach einem Container-Neustart durch noch gesetzte
`SIP_PASSWORD` / `API_TOKEN` Variablen automatisch erneut angelegt wird.

## Version 1.4 - BLF-Tastenlabel anpassen

Beim kundenbezogenen Telefonexport kann das **Label der Status-BLF auf Taste 1**
vor dem Download bearbeitet werden. Voreinstellung fuer neue und bisherige Telefone: `Status`.
Die Schaltlogik, Nebenstelle 9001, Account 2 und alle 3CX-Tasten ab Position 2
werden nicht veraendert.

- Kunde oeffnen, Telefon waehlen und **BLF-Label / XML herunterladen** auswaehlen.
- Unter **Beschriftung der Status-BLF (Taste 1)** einen Text eingeben.
- **Label speichern und 3CX-XML herunterladen** klicken. Das Label wird
  je Telefon dauerhaft gespeichert; es kann bei einem spaeteren Export
  erneut angepasst werden.
- Maximal 40 druckbare Zeichen; Zeilenumbrueche sind unzulaessig.
- Nach dem Import der geaenderten XML-Vorlage in 3CX das Telefon neu
  provisionieren, damit das Label auf dem Yealink sichtbar wird.

Beim Update von v1.3 migriert die Datenbank automatisch. Alle Kunden,
Telefone, API-Schluessel und SIP-Zugangsdaten bleiben erhalten.

## Neu in v1.5: freie Status-/Tastenbelegung je Kunde

Im Kundenportal unter **Statusanzeigen und Tastenplan** lassen sich beliebig viele Statusanzeigen anlegen. Je Status lassen sich einstellen:

| Feld | Funktion |
|---|---|
| Interne Kennung | API-Endpunkt `/v1/status/<slug>`; kann nicht nachträglich geändert werden. |
| Beschriftung | Gewünschter Text auf der Yealink-BLF-Taste. Das von v1.4 bekannte telefonindividuelle Label auf Taste 1 wird weiterhin berücksichtigt. |
| BLF-Taste (1–27) | Position der Status-LED, z. B. 5. Konfiguration: `linekey.5.type = 16`, `linekey.5.line = 2`, `linekey.5.value = 9001`. |
| 3CX-Callflownummer | Zielnummer für die Schaltaktion, z. B. `951`, `952` oder `*42`. Je Status separat gespeichert. |
| Hinweis | T7 (v1.7.3) verwendet die Nummer als BLF-Alias und startet danach einen Account-1-Anruf per SIP NOTIFY. Hardwaretest erforderlich; T4/T5-Vorlage bleibt unverändert. |
| Interne BLF-Nummer | Automatisch erzeugt, nur Anzeige. 9001, 9002 ... jeweils pro Kunde (nicht global). |

**Stand v1.7.3:** T7-Callflows werden serverseitig über SIP NOTIFY
an das Telefon delegiert. Das ersetzt keine echte Messung des an 3CX
abgehenden SIP-INVITE. Für T4/T5 gelten die bisherigen Telefonvorlagen.

Ein beispielhafter Tastenplan:

| Status | Interne BLF-Nummer | Status-BLF | Callflow | 3CX-Schalttaste |
|---|---|---|---|---|
| spontanschaltung | 9001 | 5 | 951 | 8 |
| feiertag | 9002 | 2 | 952 | 4 |

Für beide Statusmeldungen bleibt die API einfach: `POST /v1/status/spontanschaltung` bzw. `/v1/status/feiertag`, `X-API-Key` des Kunden und `{"value": 0}`/`{"value": 1}`. Es gibt pro Kunde einen eigenen Asterisk-Kontext (`blf_t<tenant_id>`); interne BLF-Nebenstellen müssen **nur innerhalb eines Kunden** eindeutig sein. Eine neue BLF-Nebenstelle wird automatisch aus dem nächstfreien Wert ab 9001 vergeben.

**Modelle und physische Tasten:** Die Kundentastenzuordnung betrifft die in der bisherigen v1.4-Exportlogik enthaltenen T4-/T5-Modellgruppen (insbesondere T40G, T42G, T46G, T46S, T48G, T54W). Ein Gerät, das z. B. nur drei Tasten unterstützt, kann keine Belegung auf Taste 26 darstellen. Alle nicht vom BLF Control Center reservierten Tasten bleiben in der normalen 3CX-Konfiguration. Nicht alle im XML genannten Modelle wurden live verifiziert; vor Rollout die von 3CX erzeugte MAC-CFG ansehen.

**Update:** GitHub-Repository-Dateien mit v1.5 ersetzen, in Dockhand **Image neu bauen und deployen**; das persistente Volume `asterisk-state` beibehalten. Bei bestehenden Statusanzeigen die Tasten im Portal einstellen, kundenspezifische XML neu exportieren und Testtelefon reprovisionieren. **Keine** alten Tastenprovisionierungsversuche aus den Zwischenständen Stufe 2/3/4 in der Vorlage übernehmen.
