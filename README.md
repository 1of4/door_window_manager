# DoorWindowManager

Custom Integration für Home Assistant: erinnert an offene und gekippte Fenster und Türen. Jeder
Raum wird als eigener Eintrag eingerichtet. Ist ein Fenster länger offen oder gekippt als
erlaubt, kommt eine Erinnerung, auf Wunsch nur unter Bedingungen (z. B. draußen kälter als
drinnen). Bei Regen erinnert die Integration sofort, mit Raumtemperatur auch, sobald der Raum
spürbar abgekühlt ist, mit CO₂-Sensor, sobald die Luft wieder frisch ist, und sie schlägt Lüften
vor, wenn die Luft bei geschlossenen Fenstern schlecht wird.
In einer Ruhezeit (z. B. nachts) schweigt sie.

## Funktionen

- **Timer pro Fenster:** startet, sobald ein Fenster offen oder gekippt ist. Eigene Dauer für
  „offen“ und „gekippt“. Wechselt das Fenster die Stellung, zählt die Dauer der neuen Stellung
  ab dem Öffnen (erst 5 min gekippt, dann ganz offen bei 10 min für „offen“: Erinnerung nach
  insgesamt 10 min).
- **Wiederholung:** Ist das Fenster nach der Erinnerung noch offen, wird alle X min erneut
  erinnert (0 = nur einmal).
- **Bedingungen** (pro Raum einzeln einschaltbar, es müssen alle erfüllt sein):
  - Außen kälter als innen (um mindestens X °C),
  - Außen unter einem Grenzwert,
  - Heizung läuft.

  Sind sie bei Ablauf des Timers nicht erfüllt, kommt die Erinnerung, sobald sie es sind und
  das Fenster noch offen ist. Hat ein Sensor keinen Wert, gilt seine Bedingung als erfüllt:
  lieber einmal zu oft erinnern.
- **Regen:** Beginnt es zu regnen, während ein Fenster offen oder gekippt ist, kommt sofort eine
  Erinnerung, unabhängig von Timer und Bedingungen. Jeder neue Regen erinnert wieder. Wer bei
  Regen öffnet, weiß es: Frühestens nach der Wartezeit „Regen: frühestens nach“ (Voreinstellung
  5 min ab dem Öffnen) kommt die Erinnerung; ist das Fenster dann schon zu, gar keine. Ist das Fenster nur gekippt und steht sein Rollladen höchstens auf
  der Lüftungsposition, kommt stattdessen nur ein Hinweis (siehe *Regenschutz durch den
  Rollladen*).
- **Temperatur beim Öffnen:** Hat der Raum eine Raumtemperatur, merkt sich die Integration ihren
  Wert beim Öffnen (fehlt er, den ersten danach; er übersteht Neuladen und Neustart). Jede
  Nachricht zu einem Fenster nennt den Unterschied seitdem, auch die Durchsagen.
  - *Raum abgekühlt:* Ist der Raum seit dem Öffnen um den eingestellten Wert kälter
    (Voreinstellung 2,0 °C), kommt sofort eine Erinnerung, ohne auf den Timer zu warten, wenn die
    übrigen Bedingungen erfüllt sind (sonst, sobald sie es sind). Einmal je Öffnen. Ohne
    Raumtemperatur lässt sich das nicht einschalten.
- **CO₂** (Raum mit CO₂-Sensor, beides einzeln einschaltbar):
  - *CO₂ gesunken:* Fällt CO₂ bei offenem Fenster unter den unteren Wert (Voreinstellung
    600 ppm), kommt sofort eine Erinnerung, ohne auf den Timer zu warten, wenn die übrigen
    Bedingungen erfüllt sind (sonst, sobald sie es sind). Einmal je Öffnen. War CO₂ beim Öffnen
    schon darunter, erst nachdem er wieder gestiegen und erneut gefallen ist. Der Timer läuft
    unabhängig davon weiter.
  - *CO₂ hoch:* Steigt CO₂ über den oberen Wert (Voreinstellung 1200 ppm), während alle Fenster
    des Raums zu sind, kommt einmal ein Vorschlag zum Lüften. Erneut erst, wenn CO₂ wieder
    100 ppm unter dem oberen Wert lag (das passiert beim Lüften); ein kurz geöffnetes Fenster,
    nach dem CO₂ hoch bleibt, löst keinen zweiten Vorschlag aus. Die Benachrichtigung in Home
    Assistant verschwindet, sobald CO₂ so weit gesunken ist.
- **Ruhezeit** (pro Raum, z. B. 22:00–06:00, auch über Mitternacht): In ihr kommt keine
  Erinnerung. Was in ihr fällig wird, kommt an ihrem Ende, wenn das Fenster dann noch offen ist
  und die Bedingungen erfüllt sind; regnet es dann noch, auch die Regen-Erinnerung. Timer und
  Wiederholungen laufen in der Ruhezeit weiter. Mit **„Regen auch in der Ruhezeit“** kommt die
  Regen-Erinnerung trotzdem sofort; alle anderen warten weiter bis zum Ende der Ruhezeit. Das gilt
  auch für CO₂: Was in der Ruhezeit eintritt, kommt an ihrem Ende, wenn der Wert dann noch passt.
- **Benachrichtigung:** an ausgewählte Notify-Entitäten (z. B. Handy-App, Alexa) und auf Wunsch
  zusätzlich unter Benachrichtigungen in Home Assistant. Diese verschwindet, sobald das Fenster
  zu ist. Hat ein Raum **Besitzer** (Personen in Home Assistant), gehen seine Nachrichten nur an
  deren Geräte (siehe *Besitzer*). Jede Erinnerung hat eine **Wichtigkeit** (Hinweis, Warnung,
  Kritisch), je Art einstellbar, die Empfänger und Dringlichkeit in der Handy-App bestimmt (siehe *Wichtigkeit*). Die Texte sind übersetzt (Deutsch, Englisch) und nennen
  Fenster (Name je Fenster einstellbar, siehe *Einrichtung*), Dauer und Temperaturen, mit
  Raumtemperatur auch den Unterschied seit dem Öffnen:

  > **Bad**
  > Fenster Bad ist seit 30 min gekippt. Draußen 4,5 °C, drinnen 19,5 °C, 1,5 °C kälter als beim Öffnen.

  > **Küche**
  > Fenster Küche ist seit 12 min offen, der Raum kühlt aus. Draußen 4,5 °C, drinnen 19,0 °C, 2,0 °C kälter als beim Öffnen.

  > **Büro**
  > CO₂ bei 1250 ppm, alle Fenster zu: Bitte lüften. Draußen 4,5 °C, drinnen 21,0 °C.

- **Ereignis** `door_window_manager_reminder` bei jeder Erinnerung, für eigene Automationen.
- **Aktivität (Logbuch):** Unter *Was ist passiert?* steht bei einer Erinnerung ihr Grund, bei
  anderen Änderungen das Fenster oder der Sensor, der sie ausgelöst hat (siehe *Aktivität*).
- **Überwachung pro Raum** ein- und ausschaltbar. Wieder eingeschaltet, kommen überfällige
  Erinnerungen sofort.
- **Gruppen:** mehrere Räume mit gemeinsamen Timern und Bedingungen (z. B. ein Stockwerk), mit
  eigenem Schalter „Überwachung“ und zusammengefassten Entitäten.
- **Reparaturhinweis**, wenn eine eingetragene Entität (Fenster, Raumtemperatur, Heizung,
  CO₂-Sensor, Besitzer, Außentemperatur, Regensensor, Benachrichtigungsziel) nicht mehr existiert, und
  **Diagnose-Download** für die Fehlersuche (siehe *Fehlersuche*).

## Unterstützte Sensoren

| Zweck | Entitäten |
|---|---|
| Fenster und Türen | Binärsensoren (`on` = offen) oder Sensoren mit drei Zuständen `closed`, `tilted` (gekippt), `open`, z. B. ein Template-Sensor aus Kontakt und Neigungswinkel. Andere Werte gelten als zu. |
| Raumtemperatur | Temperatursensor oder Thermostat (`current_temperature`) |
| Außentemperatur | Temperatursensor oder Wetter-Entität (`temperature`) |
| Heizung | Thermostat: `hvac_action` = `heating`; meldet es keine `hvac_action`, zählt die Betriebsart `heat`, `heat_cool` oder `auto`. Binärsensor, Schalter oder `input_boolean`: `on` = heizt. |
| Regen | Binärsensor, `on` = Regen |
| CO₂ | Sensor mit Geräteklasse `carbon_dioxide` (ppm) |
| Benachrichtigung | Notify-Entitäten (`notify.*`) über `notify.send_message` |
| Besitzer | Person (`person.*`); ihre Geräte sind die ihrer Tracker |

Temperaturen in °C, °F oder K werden umgerechnet. Die Einheit kommt aus `unit_of_measurement`, bei
einer Wetter-Entität aus `temperature_unit`; Thermostate und Sensoren ohne Einheit gelten in der
Einheit von Home Assistant.

## Installation

1. Ordner `custom_components/door_window_manager` nach
   `<HA-config>/custom_components/door_window_manager` kopieren (alternativ dieses Repo in HACS
   als benutzerdefiniertes Repository hinzufügen).
2. Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → DoorWindowManager*.

Voraussetzung: Home Assistant 2025.1 oder neuer.

## Einrichtung

*Integration hinzufügen → DoorWindowManager* fragt, ob ein **Raum**, eine **Gruppe** oder die
**Einstellungen** eingerichtet werden. Am besten zuerst die Einstellungen anlegen: Bedingungen, die Außentemperatur
oder Regen brauchen, lassen sich sonst nicht einschalten. Alles außer dem Namen lässt sich später
über *Konfigurieren* ändern. Umbenennen geht über *⋮ → Neu konfigurieren* am Raum bzw. an der
Gruppe: Eintrags-ID, Gerät und Entitäts-IDs bleiben, Gerät, Entitäten und Benachrichtigungen
tragen danach den neuen Namen.

Ein Raum und eine Gruppe stehen je auf einer Seite: oben Name und Entitäten, darunter die
Abschnitte *Timer* und *Bedingungen* (aufgeklappt) und beim Ändern eines Raums *Namen*
(eingeklappt). Fehlt für eine eingeschaltete Bedingung eine Entität, steht der Fehler am Feld
der Entität (bei einer Gruppe an den Räumen); fehlt etwas aus den Einstellungen oder passen die
Werte nicht zusammen, steht er über dem Abschnitt *Bedingungen*.

**Einstellungen** (gelten für alle Räume, nur ein Eintrag; ändern sie sich, laden die Räume neu)

Der Eintrag heißt „⚙️ Einstellungen“: Home Assistant sortiert die Einträge nach Titel, so steht er
oben. Ein Eintrag „Einstellungen“ aus Version 0.15.0 oder älter wird beim Update einmal
umbenannt; einen selbst vergebenen Titel (*⋮ → Umbenennen*) behält er.

| Feld | Bedeutung | Voreinstellung |
|---|---|---|
| Außentemperatur | Sensor oder Wetter-Entität | – |
| Regensensor | Binärsensor | – |
| Benachrichtigen | Notify-Entitäten, z. B. Handy-App; bekommen jede Erinnerung (in einem Raum mit Besitzer nur kritische, siehe *Wichtigkeit*) | – |
| Durchsagen | Notify-Entitäten für Durchsagen, z. B. Alexa; bekommen Warnungen und Kritisches, keine Hinweise (in einem Raum mit Besitzer nur Kritisches) | – |
| Benachrichtigung in Home Assistant | Zusätzlich unter Benachrichtigungen anzeigen | an |
| Wichtigkeit (Abschnitt, eingeklappt) | Je Art der Erinnerung Hinweis, Warnung oder Kritisch (siehe *Wichtigkeit*) | siehe *Wichtigkeit* |

**Raum**

| Feld | Bedeutung |
|---|---|
| Name | Steht im Titel jeder Erinnerung. Jeder Name nur einmal. |
| Fenster und Türen | Ein oder mehrere; jedes hat seinen eigenen Timer. Die Nachricht nennt den Anzeigenamen der Entität. |
| Raumtemperatur | Optional, nötig für „Außen kälter als innen“ |
| Heizung | Optional, nötig für „Heizung läuft“ |
| CO₂-Sensor | Optional, nötig für die CO₂-Bedingungen |
| Besitzer | Optional, eine oder mehrere Personen: Die Nachrichten des Raums gehen nur an ihre Geräte (siehe *Besitzer*) |

**Namen** (Abschnitt, eingeklappt; nur beim Ändern über *Konfigurieren*)

Je Fenster ein Feld (beschriftet mit der Entitäts-ID): So heißt das Fenster in Nachricht, Ereignis
und Aktivität. Vorgeschlagen ist der Anzeigename der Entität. Bleibt er stehen oder ist das Feld
leer, folgt die Nachricht ihm, auch wenn er sich später ändert. Beispiel: Heißt die Entität
„Fenster Bad gekippt“, lautet die Nachricht sonst „Fenster Bad gekippt ist seit 30 min gekippt“;
mit dem Namen „Fenster Bad“ heißt sie „Fenster Bad ist seit 30 min gekippt“. Ein neu
ausgewähltes Fenster bekommt sein Feld beim nächsten Öffnen.

**Timer** (Abschnitt)

| Feld | Bedeutung | Voreinstellung |
|---|---|---|
| Erinnern nach (offen) | Minuten | 10 |
| Erinnern nach (gekippt) | Minuten | 30 |
| Wiederholen alle | Minuten, 0 = nur einmal | 15 |

**Bedingungen** (Abschnitt)

| Feld | Bedeutung | Voreinstellung |
|---|---|---|
| Außen kälter als innen | Außentemperatur ≤ Raumtemperatur − Abstand | aus |
| Mindestens kälter um | Abstand in °C | 1,0 |
| Außen unter Grenzwert | Außentemperatur < Grenzwert | aus |
| Grenzwert außen | °C | 12,0 |
| Heizung läuft | Heizung des Raums heizt gerade | aus |
| Raum abgekühlt: sofort erinnern | siehe *Funktionen*; braucht eine Raumtemperatur (Gruppe: in mindestens einem Raum) | aus |
| Abgekühlt um | Temperaturabfall seit dem Öffnen in °C | 2,0 |
| Bei Regen sofort erinnern | siehe *Funktionen* | aus |
| Regen: frühestens nach | Minuten ab dem Öffnen, vor denen nicht wegen Regen erinnert wird; 0 = sofort | 5 |
| CO₂ gesunken: sofort erinnern | siehe *Funktionen*; braucht einen CO₂-Sensor | aus |
| CO₂ unter | unterer Wert in ppm | 600 |
| CO₂ hoch: Lüften vorschlagen | siehe *Funktionen*; braucht einen CO₂-Sensor | aus |
| CO₂ über | oberer Wert in ppm, muss über dem unteren liegen | 1200 |
| Ruhezeit | keine Erinnerungen in der folgenden Zeit, siehe *Funktionen* | aus |
| Ruhezeit von | Uhrzeit | 22:00 |
| Ruhezeit bis | Uhrzeit; vor dem Beginn = über Mitternacht | 06:00 |
| Regen auch in der Ruhezeit | Regen-Erinnerung auch in der Ruhezeit (braucht „Bei Regen sofort erinnern“) | aus |

## Besitzer

Ein Raum kann einen oder mehrere Besitzer haben, Personen aus *Einstellungen → Personen*. Dann
bekommen nur sie die Nachrichten dieses Raums aufs Handy. Die Geräte werden je Person bestimmt,
die Nachricht geht an die Geräte aller Besitzer:

1. Geräte der Person sind die Geräte ihrer Tracker (*Geräte verfolgen* an der Person). Die
   Handy-App legt Tracker und Notify-Entität am selben Gerät an, das passt also von selbst.
2. Stehen Geräte der Person in den Einstellungen unter *Benachrichtigen*, gehen die Nachrichten
   nur an diese (z. B. nur das Handy, nicht das Tablet).
3. Steht keins dort, gehen sie an alle Notify-Entitäten ihrer Geräte. So bekommt jemand die
   Nachrichten seines Raums, ohne dass er in den Einstellungen stehen und damit auch alle anderen
   Räume bekommen muss.
4. Findet sich für eine Person kein Gerät (Person gelöscht, kein Tracker mit Notify-Entität),
   bekommt sie nichts, im Log steht einmal eine Warnung; eine gelöschte Person meldet außerdem ein
   Reparaturhinweis. Findet sich bei keinem Besitzer ein Gerät, gehen die Nachrichten wie ohne
   Besitzer an alle aus den Einstellungen, damit keine Erinnerung verloren geht.

Kritische Erinnerungen (in der Voreinstellung Regen) gehen zusätzlich an alle aus den
Einstellungen (siehe *Wichtigkeit*). Die Benachrichtigung in Home Assistant und das Ereignis bleiben, wie sie sind. Die
Geräte werden bei jeder Nachricht neu bestimmt; ändern sich die Personen, muss der Raum nicht neu
laden. Welche Geräte gerade gelten, zeigt die Diagnose (`runtime.notify_targets`, je
Wichtigkeit); das INFO-Log nennt sie bei jeder Erinnerung.

## Regenschutz durch den Rollladen

Ist ein Fenster nur **gekippt** und steht sein Rollladen höchstens auf der Lüftungsposition, regnet
es kaum hinein. Statt der kritischen Regen-Erinnerung kommt dann ein leiser **Hinweis**:
„Es regnet, Fenster Büro ist gekippt. Der Rollladen steht auf 30 %, es sollte nicht hineinregnen.“

- Rollladen und Lüftungsposition kommen aus der Integration **CoverManager**: Jeder
  CoverManager-Eintrag, der das Fenster unter seinen Kontakten hat, zählt (Rollladen aus dem
  Eintrag, Lüftungsposition aus seinen Optionen, Voreinstellung 30 %). Im DoorWindowManager ist
  nichts einzutragen. Ohne CoverManager-Eintrag für das Fenster bleibt alles wie bisher.
- Gehört das Fenster zu mehreren Rollläden, müssen alle unten genug stehen. Erlaubt sind 2 %
  über der Lüftungsposition (die Rollläden melden ihre Position nicht immer genau).
- Ein Rollladen ohne Wert (`unavailable`, `unknown`) schützt nicht. Ohne Positionsangabe zählt
  nur `closed`.
- Ein **offenes** Fenster ist nie geschützt, auch nicht bei geschlossenem Rollladen.
- Fährt der Rollladen hoch oder wird das Fenster ganz geöffnet, solange es regnet, kommt die
  kritische Erinnerung. Der Hinweis kommt einmal je Regen.
- Der Hinweis wartet nicht auf Timer und Bedingungen, aber er kommt nicht in der Ruhezeit (auch
  nicht mit „Regen auch in der Ruhezeit“) und wird danach nicht nachgeholt.
- Braucht „Bei Regen sofort erinnern“ (siehe *Funktionen*). Ändert sich ein CoverManager-Eintrag
  (Rollladen, Kontakte, Lüftungsposition), lädt der Raum neu.

## Wichtigkeit

Jede Art von Erinnerung hat eine Wichtigkeit. Sie lässt sich in den Einstellungen im Abschnitt
**Wichtigkeit** je Art wählen (gilt für alle Räume; die Räume laden danach neu):

| Art | Voreinstellung |
|---|---|
| Fenster zu lange offen oder gekippt, auch Wiederholungen | Warnung |
| Raum abgekühlt | Warnung |
| Regen (ohne Schutz durch den Rollladen) | Kritisch |
| Regen, Rollladen schützt (gekipptes Fenster, Rollladen auf Lüftungsposition) | Hinweis |
| CO₂ gesunken | Hinweis |
| CO₂ hoch (Lüften) | Hinweis |

Die Wichtigkeit bestimmt Empfänger und Dringlichkeit:

| Wichtigkeit | Raum ohne Besitzer | Raum mit Besitzer | Handy-App |
|---|---|---|---|
| Hinweis (`hint`) | Benachrichtigen | nur Besitzer | leise (iOS `passive`) |
| Warnung (`warning`) | Benachrichtigen + Durchsagen | nur Besitzer | normal (iOS `active`) |
| Kritisch (`critical`) | Benachrichtigen + Durchsagen | Besitzer + Benachrichtigen + Durchsagen | kritische Mitteilung |

- Handy-App: An Notify-Entitäten der Home-Assistant-App geht die Nachricht über deren Dienst
  `notify.mobile_app_<Gerät>` mit `data.push.interruption-level`; nur so kommt die Dringlichkeit
  mit (`notify.send_message` kennt keine Zusatzdaten). Kritisch ist zusätzlich ein kritischer Ton
  (`push.sound.critical: 1`) und für Android `ttl: 0`, `priority: high`. Kritische Mitteilungen
  durchbrechen auf dem iPhone Stumm und Fokus, wenn sie in der App erlaubt sind (*Einstellungen →
  Mitteilungen → Home Assistant → Kritische Hinweise*).
- Alle anderen Notify-Entitäten (z. B. Alexa) bekommen die Nachricht wie bisher über
  `notify.send_message`, ohne Dringlichkeit.
- Die Benachrichtigung in Home Assistant gibt es bei jeder Wichtigkeit. Das Ereignis nennt sie im
  Feld `level`, das INFO-Log bei jeder Erinnerung. Die Diagnose eines Raums zeigt die Wichtigkeit
  je Art (`runtime.levels`) und die Empfänger je Wichtigkeit (`runtime.notify_targets`).

## Gruppen

Eine Gruppe ist ein eigener Eintrag (*Integration hinzufügen → DoorWindowManager → Gruppe*):
Name und Räume, darunter die Abschnitte Timer und Bedingungen wie bei einem Raum, alles auf
einer Seite.

- Die Gruppe gibt ihren Räumen **Timer und Bedingungen** vor. Fenster, Raumtemperatur, Heizung,
  CO₂-Sensor und Besitzer bleiben beim Raum. Jeder Raum kann nur in einer Gruppe sein.
- *Konfigurieren* an einem Raum in einer Gruppe zeigt nur Fenster, Entitäten und *Namen*. Seine eigenen
  Timer und Bedingungen bleiben gespeichert und gelten wieder, wenn er die Gruppe verlässt.
- Schaltet die Gruppe „Außen kälter als innen“ oder „Heizung läuft“ ein, braucht jeder ihrer
  Räume eine Raumtemperatur bzw. Heizung. Für die CO₂-Bedingungen genügt ein Raum mit
  CO₂-Sensor; Räume ohne bekommen keine CO₂-Nachrichten.
- Erinnert wird nur, wenn die Überwachung des Raums **und** die der Gruppe an sind. Wieder
  eingeschaltet, kommen überfällige Erinnerungen sofort.
- Wird eine Gruppe angelegt, geändert oder gelöscht, laden die betroffenen Räume neu. Ihr Stand
  bleibt erhalten: Eine schon verschickte Erinnerung kommt nicht noch einmal, neue Zeiten gelten
  ab dem Öffnen bzw. ab der letzten Erinnerung.
- Die Erinnerungen selbst verschickt weiter jeder Raum (Titel = Name des Raums).
- Auf der Geräteseite eines Raums steht „Verbunden über *Gruppe*“, die Geräteseite der Gruppe
  listet ihre Räume. So sieht man direkt, welche Räume ihre Einstellungen von einer Gruppe haben.
- In der Liste der Einträge stehen Gruppen mit 🏢 vor dem Namen oben, gleich nach den
  Einstellungen (HA sortiert nur nach dem Titel). Gerät und Entitäten heißen ohne das Symbol.
  Gruppen aus älteren Versionen bekommen es beim ersten Start von 0.15.2 einmalig; wer es über
  *⋮ → Umbenennen* entfernt, behält den Titel ohne.

## Entitäten pro Raum

| Entität | Beschreibung |
|---|---|
| `binary_sensor.<raum>_erinnerung` | An, solange an ein offenes Fenster des Raums erinnert wurde. Attribut `windows`: diese Fenster. Attribut `reasons`: je Fenster der Grund der letzten Erinnerung (siehe *Grund einer Erinnerung*). Attribut `monitoring`: ob der Raum gerade erinnert (eigene Überwachung und die seiner Gruppe an). Attribut `ventilate`: `[<Raum>]`, solange der Vorschlag zum Lüften gilt (CO₂ noch nicht wieder gesunken), sonst `[]`. |
| `sensor.<raum>_nachste_erinnerung` | Zeitpunkt der nächsten geplanten Erinnerung. Leer, wenn nichts geplant ist oder eine fällige Erinnerung auf ihre Bedingungen wartet. Attribut `open_windows`: je offenem Fenster `state` (`open`/`tilted`), `since` (offen seit), `due` (nächste Erinnerung; in der Vergangenheit = wartet auf die Bedingungen, leer = keine Wiederholung; fällt sie in die Ruhezeit, deren Ende), `quiet` (`true`, wenn `due` wegen der Ruhezeit verschoben ist) und `reminders` (Zahl der Erinnerungen per Timer). |
| `switch.<raum>_uberwachung` | Erinnerungen für den Raum ein/aus (bleibt nach einem Neustart erhalten) |

## Entitäten pro Gruppe

| Entität | Beschreibung |
|---|---|
| `binary_sensor.<gruppe>_erinnerung` | An, sobald einer ihrer Räume erinnert hat. Attribute `windows`, `reasons` und `ventilate` aller Räume, `monitoring` = Überwachung der Gruppe. |
| `sensor.<gruppe>_nachste_erinnerung` | Früheste nächste Erinnerung ihrer Räume; Attribut `open_windows` aller Räume |
| `switch.<gruppe>_uberwachung` | Erinnerungen für alle Räume der Gruppe ein/aus, zusätzlich zu den Schaltern der Räume (bleibt nach einem Neustart erhalten) |

## Ereignis

Bei jeder Erinnerung und jedem Vorschlag zum Lüften feuert `door_window_manager_reminder` mit:

| Feld | Inhalt |
|---|---|
| `entry_id`, `room` | Eintrag und Name des Raums |
| `window`, `window_name` | Entität und Name des Fensters (eigener Name, sonst Anzeigename der Entität) |
| `state` | `open` oder `tilted` |
| `minutes` | Minuten seit dem Öffnen |
| `reason` | `timer`, `cooled` (Raum abgekühlt), `rain`, `rain_covered` (Regen, Rollladen schützt), `co2_low` (CO₂ gesunken) oder `co2_high` (Lüften) |
| `level` | Wichtigkeit: `hint`, `warning` oder `critical` (siehe *Wichtigkeit*) |
| `reason_text` | Grund als Text in der Sprache von Home Assistant (siehe *Grund einer Erinnerung*) |
| `count` | Erinnerungen per Timer seit dem Öffnen |
| `temperature_start` | Raumtemperatur beim Öffnen in der Einheit von Home Assistant (ohne Raumtemperatur leer) |
| `temperature_change` | Änderung seitdem, negativ = kälter (ohne Wert leer) |
| `co2` | Nur bei `co2_low` und `co2_high`: CO₂ in ppm |
| `cover_position` | Nur bei `rain_covered`: Position des Rollladens in % |

Beim Vorschlag zum Lüften (`co2_high`) betrifft die Nachricht kein einzelnes Fenster:
`window`, `window_name`, `state`, `minutes`, `count`, `temperature_start` und
`temperature_change` sind dann leer (`null`).

Beispiel: Bei Regen zusätzlich eine Durchsage machen.

```yaml
automation:
  - alias: Regen und Fenster offen
    triggers:
      - trigger: event
        event_type: door_window_manager_reminder
        event_data:
          reason: rain
    actions:
      - action: notify.send_message
        target:
          entity_id: notify.uberall_durchsagen
        data:
          message: "Es regnet, {{ trigger.event.data.window_name }} ist offen."
```

## Grund einer Erinnerung

Zu jeder Erinnerung hält die Integration fest, warum sie gerade jetzt kam: welche Frist
abgelaufen ist, ob sie auf die Bedingungen warten musste und welche Bedingungen mit welchen
Werten erfüllt waren. Hat der Raum eine Raumtemperatur, folgt als eigener Satz, wie sie sich
seit dem Öffnen geändert hat (außer bei *Raum abgekühlt*, dort steht es schon im Grund). Der
Grund steht im Attribut `reasons` von `binary_sensor.<raum>_erinnerung`, im Feld `reason_text`
des Ereignisses und im Log. Die Nachricht selbst bleibt kurz.

| Fall | Grund (Beispiel) |
|---|---|
| Erste Erinnerung | länger als 15 min gekippt; außen kälter als innen (außen -1,0 °C, innen 19,7 °C, mindestens 1,0 °C Abstand). Drinnen 1,3 °C kälter als beim Öffnen (21,0 °C → 19,7 °C) |
| Raumtemperatur wie beim Öffnen | …. Drinnen so warm wie beim Öffnen (21,0 °C) |
| Wiederholung | 2. Erinnerung, Wiederholung alle 10 min; außen kälter als innen (…) |
| Auf Bedingungen gewartet | länger als 10 min offen; fällig seit 13:05, Bedingungen erst jetzt erfüllt; … |
| Nach der Ruhezeit | länger als 15 min gekippt; fällig seit 23:10, Ruhezeit 22:00–06:00; … |
| Sensor ohne Wert | …; außen kälter als innen: kein Wert, gilt als erfüllt |
| Keine Bedingungen eingeschaltet | länger als 30 min gekippt; keine Bedingungen |
| Regen | es regnet, unabhängig von Timer und Bedingungen |
| Regen in der Ruhezeit | es regnet, unabhängig von Timer, Bedingungen und Ruhezeit |
| Regen, Rollladen schützt | es regnet, aber nur gekippt und Rollladen auf 30 % (Lüftungsposition 30 %) |
| CO₂ gesunken | CO₂ unter 600 ppm (580 ppm); außen kälter als innen (…) |
| Raum abgekühlt | seit dem Öffnen um 2,0 °C abgekühlt (21,0 °C → 19,0 °C, ab 2,0 °C); keine Bedingungen |
| Lüften | CO₂ über 1200 ppm (1250 ppm), alle Fenster zu |

Im Log steht jede Erinnerung auf INFO mit Nachricht und Grund. Damit sie erscheint:

```yaml
logger:
  logs:
    custom_components.door_window_manager: info
```

## Aktivität

Die Aktivität eines Raums oder einer Gruppe (Geräteseite, Entität) zeigt bei jedem Eintrag
unter *Was ist passiert?*, wodurch er entstanden ist:

| Eintrag | Was ist passiert? |
|---|---|
| *Erinnerung* an, *Nächste Erinnerung* verschoben, weil erinnert wurde | DoorWindowManager mit Fenster und Grund, z. B. „Fenster Bad: länger als 15 min gekippt; außen kälter als innen (…)“, beim Lüften Raum und Grund |
| *Erinnerung* aus, *Nächste Erinnerung* geändert, weil ein Fenster geöffnet oder geschlossen wurde | Zustandsänderung des Fensters |
| Änderung nach einem neuen Wert von Temperatur, Heizung, Regen oder CO₂ | Zustandsänderung dieses Sensors |
| *Überwachung* ein oder aus | wer geschaltet hat (Benutzer, Automation); eine dadurch fällige Erinnerung hat das als Anlass |

Zusätzlich steht jede Erinnerung als eigener Eintrag in der Aktivität der Seitenleiste:
Fenster und Grund, dazu „Erinnerung“ oder „Lüften empfohlen“. Ihr Anlass ist die Änderung, die
sie ausgelöst hat (z. B. der Regen); bei einer Frist gibt es keinen. Auf der Geräteseite des Raums
erscheint dieser Eintrag nicht, dort zeigen ihn die Einträge der Entitäten als Anlass. Lange
Gründe kürzt die Anzeige ab; vollständig stehen sie im Attribut `reasons` und im Feld
`reason_text` des Ereignisses.

Technisch: Jede Erinnerung bekommt einen eigenen Context, sein Elternteil ist der Anlass der
Prüfung. Ihn tragen das Ereignis `door_window_manager_reminder`, der Aufruf von
`notify.send_message` und der neue Stand der Entitäten von Raum und Gruppe; `logbook.py`
beschreibt das Ereignis für das Logbuch. Änderungen ohne Erinnerung schreiben die Entitäten mit
dem Context der auslösenden Zustandsänderung, wie es auch Template- und Gruppen-Entitäten tun.

## So arbeitet die Integration

- Sie fragt nichts ab, sondern reagiert auf Zustandsänderungen der Fenster, Temperaturen,
  Heizung, des Regensensors, des CO₂-Sensors und (bei Regen) der Rollläden aus CoverManager und
  auf ihre eigenen Termine.
- Hat ein Fenstersensor keinen Wert (`unavailable`, `unknown`), bleibt die letzte bekannte
  Stellung samt Timer. Ausfall und Rückkehr stehen je einmal im Log (INFO).
- Wird ein Raum neu geladen (nach *Konfigurieren* oder wenn sich die Einstellungen ändern),
  läuft er weiter wie vorher: offen seit, Zahl der Erinnerungen, nächste Wiederholung. Eine schon
  verschickte Erinnerung kommt nicht noch einmal. Geänderte Zeiten gelten sofort, gerechnet ab
  dem Öffnen bzw. ab der letzten Erinnerung. Hat sich ein Fenster geändert, während der Raum
  nicht geladen war (z. B. deaktiviert), beginnt sein Timer ab dieser Änderung.
- Auch ein Neustart von Home Assistant setzt nichts zurück: Jeder Raum speichert den Stand seiner
  offenen Fenster in `.storage/door_window_manager.<Eintrags-ID>` (bei Änderungen nach 10 s,
  solange ein Fenster offen ist alle 5 min, und beim Herunterfahren). Nach dem Start wird er
  übernommen, wenn das Fenster dieselbe Stellung meldet (oder noch keinen Wert hat) und der Stand
  höchstens 15 min alt ist, Home Assistant also höchstens 15 min aus war. Nach einem Absturz (kein
  Herunterfahren) zählt die Zeit ab dem letzten Speichern, also bis zu 5 min früher. Meldet sich ein
  Sensor erst nach dem Start, wird sein Stand übernommen, sobald er sich meldet. Sonst gilt ein
  offenes Fenster als offen seit dem Start. Der Stand im Log (INFO): „… nach Neustart übernommen“.
  Auch ein schon verschickter Vorschlag zum Lüften wird gespeichert und kommt nach dem Neuladen
  oder Neustart nicht noch einmal.
- Erinnerungen, die während des Starts fällig werden, kommen erst, wenn Home Assistant vollständig
  gestartet ist, damit die Benachrichtigungsziele (z. B. Handys) schon bereitstehen.

## Bekannte Einschränkungen

- War Home Assistant länger als 15 min aus, beginnt der Timer eines offenen Fensters nach dem
  Start von vorn: Das Fenster kann zwischendurch zu gewesen sein. Nach einem Absturz zählt die
  Zeit ab dem letzten Speichern (bis zu 5 min vor dem Absturz).
- Abstand und Grenzwert der Bedingungen werden in °C eingetragen, auch wenn Home Assistant in °F
  rechnet; die Nachrichten nennen sie in der Einheit von Home Assistant.
- Im Abschnitt *Namen* sind die Felder mit der Entitäts-ID beschriftet, nicht mit dem
  Anzeigenamen: Home Assistant kann dort keine Beschriftung je Fenster übersetzen. Ein gerade
  hinzugefügtes Fenster erscheint dort erst beim nächsten Öffnen.
- Fehler zu Feldern im Abschnitt *Bedingungen* (z. B. CO₂-Werte, Ruhezeit) stehen über dem
  Abschnitt, nicht am Feld: Das Frontend von Home Assistant zeigt Fehler in einem Abschnitt nur
  dort an.

## Fehlersuche

| Beobachtung | Ursache / Abhilfe |
|---|---|
| Keine Erinnerung, obwohl die Zeit um ist | Im Tab bzw. Attribut `open_windows` nachsehen: `due` in der Vergangenheit = wartet auf die Bedingungen (welche, steht in der Diagnose unter `conditions`); `quiet: true` = Ruhezeit. Außerdem prüfen, ob die Überwachung des Raums **und** seiner Gruppe an ist (Attribut `monitoring`). |
| Keine Nachricht auf dem Handy, aber `binary_sensor.<raum>_erinnerung` ist an | Benachrichtigungsziele in den Einstellungen prüfen. Schlägt das Senden fehl, steht eine Warnung „Nachricht an … nicht gesendet“ im Log. |
| Nachricht kommt beim falschen Handy an (Raum mit Besitzer) | Diagnose des Raums: `runtime.notify_targets` sind die Empfänger. Fehlt ein Gerät, ist sein Tracker nicht an der Person eingetragen oder es steht ein anderes Gerät der Person unter *Benachrichtigen* (siehe *Besitzer*). |
| Reparaturhinweis „Entitäten … fehlen“ | Eine eingetragene Entität gibt es nicht mehr (umbenannt oder gelöscht). Unter *Konfigurieren* ersetzen oder entfernen; der Hinweis verschwindet dann von selbst. |
| Fenster wird nach einem Neustart wieder als frisch geöffnet behandelt | Home Assistant war länger als 15 min aus, nach einem Absturz gerechnet ab dem letzten Speichern (siehe *Bekannte Einschränkungen*). |
| Keine CO₂-Nachricht | Hat der Raum einen CO₂-Sensor (in einer Gruppe: der Raum selbst)? Diagnose: `effective_settings.co2_low`/`co2_high` leer = aus. „CO₂ gesunken“ kommt nur einmal je Öffnen und nur nach einem Unterschreiten; „Lüften“ nur bei geschlossenen Fenstern und erneut erst, wenn CO₂ wieder 100 ppm unter dem oberen Wert lag (`co2_suggested` in der Diagnose). |
| Keine Nachricht „Raum abgekühlt“ | Diagnose des Raums: `effective_settings.cooled_by` leer = aus (auch in einer Gruppe, wenn der Raum keine Raumtemperatur hat). Am Fenster: `temperature` = Wert beim Öffnen, `cooled_reminded` = schon gesendet (nur einmal je Öffnen). Die übrigen Bedingungen müssen erfüllt sein, in der Ruhezeit kommt sie an deren Ende. |
| Regen: kritische Erinnerung statt Hinweis, obwohl der Rollladen unten ist | Diagnose des Raums: `runtime.covers` = Rollläden je Fenster aus CoverManager (fehlt das Fenster, steht es in keinem CoverManager-Eintrag unter den Kontakten); `rain_shield` am Fenster leer = Rollladen zu hoch, ohne Wert oder Fenster nicht gekippt. |
| Bedingung gilt immer als erfüllt | Der Sensor hat keinen Wert; der Grund der Erinnerung sagt dann „kein Wert, gilt als erfüllt“. |
| Raum stimmt nicht mit der Gruppe überein | Timer und Bedingungen kommen von der Gruppe; die Geräteseite des Raums zeigt „Verbunden über *Gruppe*“. |

Für mehr Einzelheiten:

- **Diagnose herunterladen** (*Einstellungen → Geräte & Dienste → DoorWindowManager → ⋮ →
  Diagnose herunterladen*): Einstellungen, gültige Werte (auch die von der Gruppe), Zustände der
  beteiligten Entitäten, Bedingungen mit Werten und der Stand jedes Fensters (Name, offen seit, fällig,
  Erinnerungen, Grund). Enthält nur Entitäts-IDs und Zustände, keine Zugangsdaten.
- **Log auf INFO** (siehe *Grund einer Erinnerung*): jede Erinnerung mit Grund, Fenster ohne Wert,
  Übernahme nach Neustart. Mit `debug` zusätzlich jedes Öffnen mit seinem Termin und jedes
  Neuladen wegen geänderter Einstellungen oder Gruppe.

## Entfernen

Einen Raum oder die Einstellungen löschen: *Einstellungen → Geräte & Dienste →
DoorWindowManager*, am Eintrag *⋮ → Löschen*.

- Ein gelöschter Raum nimmt seine Entitäten, seine Benachrichtigungen in Home Assistant und seine
  Datei in `.storage` mit.
- Werden die Einstellungen gelöscht, laufen die Räume ohne Außentemperatur, Regen und
  Benachrichtigungsziele weiter (Bedingungen ohne Wert gelten als erfüllt).

Ganz deinstallieren:

1. Alle Einträge löschen.
2. Den Ordner `custom_components/door_window_manager` löschen (oder in HACS entfernen).
3. Home Assistant neu starten.

## Entwicklung / Tests

Home Assistant läuft nur unter Linux/macOS, unter Windows also in WSL. Getestet wird gegen
zwei Versionen, jede in einem eigenen venv (dieselben wie bei CoverManager):

| venv | Python | Home Assistant | pytest-homeassistant-custom-component |
|---|---|---|---|
| `~/venvs/covermanager` | 3.12 | 2025.1.4 (Mindestversion) | 0.13.205 |
| `~/venvs/covermanager-latest` | 3.14 | 2026.10.4 | 0.13.375 |

Liegt das Projekt in einem synchronisierten Ordner (z. B. OneDrive), vor jedem Lauf frisch in
ein WSL-Verzeichnis kopieren. Sonst landen Caches und `__pycache__` im synchronisierten Ordner.

```bash
SRC=/mnt/c/<pfad>/DoorWindowManager
rm -rf ~/doorwindowmanager-test && mkdir ~/doorwindowmanager-test
cp -r "$SRC/custom_components" "$SRC/tests" "$SRC/pyproject.toml" ~/doorwindowmanager-test/
cd ~/doorwindowmanager-test
~/venvs/covermanager/bin/pytest -q
~/venvs/covermanager-latest/bin/pytest -q
~/venvs/covermanager-latest/bin/mypy
```

Beide Läufe müssen grün sein, mypy ohne Fehler. mypy läuft im Strict-Modus mit HAs Einstellungen
für streng typisierte Integrationen (`[tool.mypy]` in `pyproject.toml`, Quality Scale Platin
*strict-typing*), gegen die neuere Version. Ab HA 2026.x prüft HA Formulare mit probatio statt
voluptuous; `compat.py` importiert probatio, wenn es da ist, sonst voluptuous.

## Auf haos übertragen

Die Integration liegt auf dem HA-Host (`haos`) unter
`/homeassistant/custom_components/door_window_manager`, die Dateien gehören `root`. Übertragen
wird per SSH (SSH-Add-on). Der SSH-Benutzer braucht `sudo` ohne Passwort (z. B. Gruppe `wheel`).
Kopiert wird die Arbeitskopie: vorher den gewünschten Stand auschecken, `git status` sauber.

Alle Schritte in Git Bash, im Projektordner:

```bash
HAOS=alex@haos
DST=/homeassistant/custom_components/door_window_manager
cd custom_components/door_window_manager

# 1. Alle Dateien der Integration kopieren; jede erst als .new, dann umbenannt,
#    damit HA nie eine halbe Datei liest
for f in $(git ls-files .); do
  ssh "$HAOS" "sudo mkdir -p '$DST/$(dirname "$f")' && sudo tee '$DST/$f.new' >/dev/null && sudo mv '$DST/$f.new' '$DST/$f'" < "$f"
done

# 2. Vergleichen: keine Ausgabe von diff = alles gleich
ssh "$HAOS" "cd $DST && md5sum $(git ls-files . | tr '\n' ' ')" | diff - <(md5sum $(git ls-files .) | sed 's/ \*/  /')

# 3. Konfiguration prüfen, dann Home Assistant Core neu starten
#    (ha braucht eine Login-Shell für den Supervisor-Token)
ssh "$HAOS" 'bash -lc "ha core check && ha core restart"'

# 4. Nach dem Start: Meldungen der Integration im Log
ssh "$HAOS" 'bash -lc "ha core logs --lines 500"' | grep door_window_manager
```

Danach unter *Einstellungen → Geräte & Dienste → DoorWindowManager* prüfen, dass alle Einträge
geladen sind. Direkt nach dem Start steht für manche Fenster „… ohne Wert, bleibt closed“ im Log;
die Fenster melden sich meist innerhalb von 1–2 min zurück. Batteriebetriebene Shelly-Kontakte
schlafen und melden sich erst, wenn sich am Fenster etwas tut oder sie turnusmäßig aufwachen; bis
dahin gilt ihre letzte bekannte Stellung. Ein offenes Fenster läuft nach dem Neustart mit seinem
Timer weiter (siehe *So arbeitet die Integration*).
