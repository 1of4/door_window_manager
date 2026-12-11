"""Konstanten für DoorWindowManager."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any, Final

DOMAIN: Final = "door_window_manager"

LOGGER = logging.getLogger(__package__)

# Eintragsarten: ein Eintrag „Einstellungen“ (höchstens einer), beliebig viele Räume und Gruppen
CONF_ENTRY_TYPE: Final = "entry_type"
ENTRY_TYPE_ROOM: Final = "room"
ENTRY_TYPE_GROUP: Final = "group"
ENTRY_TYPE_SETTINGS: Final = "settings"
SETTINGS_UNIQUE_ID: Final = "settings"
# Mit Zahnrad: Das Frontend sortiert die Einträge nach Titel, Symbole vor Ziffern und Buchstaben;
# so stehen die Einstellungen oben. Bis 0.15.0 hieß der Eintrag „Einstellungen“ (Migration 1.2).
SETTINGS_TITLE: Final = "⚙️ Einstellungen"
SETTINGS_TITLE_OLD: Final = "Einstellungen"
# Steht vor dem Titel jeder Gruppe, damit die Gruppen gleich nach den Einstellungen stehen
# (⚙️ vor 🏢, Symbole vor Ziffern und Buchstaben). Gerät und Entitäten heißen ohne
# (siehe device_name); bestehende Gruppen bekommen es mit Migration 1.3.
GROUP_TITLE_PREFIX: Final = "🏢 "

# Einstellungen (gelten für alle Räume)
CONF_OUTDOOR_TEMPERATURE: Final = "outdoor_temperature"
CONF_RAIN_SENSOR: Final = "rain_sensor"
CONF_NOTIFY_ENTITIES: Final = "notify_entities"
# Durchsagen (z. B. Alexa): bekommen keine Hinweise, nur Warnungen und Kritisches
CONF_ANNOUNCE_ENTITIES: Final = "announce_entities"
CONF_PERSISTENT: Final = "persistent_notification"
# Wichtigkeit je Art der Erinnerung (Abschnitt „Wichtigkeit“, seit 0.14.0): Art → Wichtigkeit.
# Fehlt eine Art, gilt die Voreinstellung REASON_LEVELS.
CONF_LEVELS: Final = "levels"

DEFAULT_SETTINGS: Final[dict[str, Any]] = {
    CONF_NOTIFY_ENTITIES: [],
    CONF_ANNOUNCE_ENTITIES: [],
    CONF_PERSISTENT: True,
}

# Raum: Entitäten
CONF_WINDOWS: Final = "windows"
CONF_ROOM_TEMPERATURE: Final = "room_temperature"
CONF_HEATING: Final = "heating"
CONF_CO2: Final = "co2_sensor"
# Besitzer (Personen, Liste; bis 0.10.0 eine als Text): Nachrichten aufs Handy gehen nur an
# ihre Geräte
CONF_OWNER: Final = "owner"
# Eigene Namen der Fenster in den Nachrichten (Entitäts-ID → Name, seit 0.14.0). Nur die, die
# vom Anzeigenamen der Entität abweichen; alle anderen folgen ihm.
CONF_WINDOW_NAMES: Final = "window_names"
# Raum: Timer (Minuten)
CONF_OPEN_MINUTES: Final = "open_minutes"
CONF_TILTED_MINUTES: Final = "tilted_minutes"
CONF_REPEAT_MINUTES: Final = "repeat_minutes"
# Raum: Bedingungen
CONF_COND_COLDER: Final = "cond_colder"
CONF_COLDER_MARGIN: Final = "colder_margin"
CONF_COND_BELOW: Final = "cond_below"
CONF_OUTDOOR_THRESHOLD: Final = "outdoor_threshold"
CONF_COND_HEATING: Final = "cond_heating"
# Raum seit dem Öffnen um so viel °C abgekühlt: sofort erinnern (wenn die übrigen Bedingungen
# erfüllt sind), einmal je Öffnen. Nur mit Raumtemperatur.
CONF_COND_COOLED: Final = "cond_cooled"
CONF_COOLED_BY: Final = "cooled_by"
CONF_COND_RAIN: Final = "cond_rain"
# Regen: frühestens so viele Minuten nach dem Öffnen erinnern; wer bei Regen öffnet, weiß es
CONF_RAIN_DELAY: Final = "rain_delay"
# CO₂ in ppm: fällt er bei offenem Fenster unter den unteren Wert, sofort erinnern (wenn die
# übrigen Bedingungen erfüllt sind); steigt er bei geschlossenen Fenstern über den oberen,
# Lüften vorschlagen
CONF_COND_CO2_LOW: Final = "cond_co2_low"
CONF_CO2_LOW: Final = "co2_low"
CONF_COND_CO2_HIGH: Final = "cond_co2_high"
CONF_CO2_HIGH: Final = "co2_high"
# Ruhezeit: keine Erinnerungen (auch nicht bei Regen), Fälliges kommt an ihrem Ende
CONF_COND_QUIET: Final = "cond_quiet"
CONF_QUIET_START: Final = "quiet_start"  # Uhrzeit „HH:MM:SS“
CONF_QUIET_END: Final = "quiet_end"
# Regen-Erinnerung auch in der Ruhezeit (Timer-Erinnerungen bleiben zurückgehalten)
CONF_QUIET_RAIN: Final = "quiet_rain"

ROOM_ENTITY_KEYS: Final = (CONF_ROOM_TEMPERATURE, CONF_HEATING, CONF_CO2, CONF_OWNER)
TIMER_KEYS: Final = (CONF_OPEN_MINUTES, CONF_TILTED_MINUTES, CONF_REPEAT_MINUTES)
CONDITION_KEYS: Final = (
    CONF_COND_COLDER,
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_OUTDOOR_THRESHOLD,
    CONF_COND_HEATING,
    CONF_COND_COOLED,
    CONF_COOLED_BY,
    CONF_COND_RAIN,
    CONF_RAIN_DELAY,
    CONF_COND_CO2_LOW,
    CONF_CO2_LOW,
    CONF_COND_CO2_HIGH,
    CONF_CO2_HIGH,
    CONF_COND_QUIET,
    CONF_QUIET_START,
    CONF_QUIET_END,
    CONF_QUIET_RAIN,
)

# Gruppe: Räume (Eintrags-IDs); gibt ihnen Timer und Bedingungen vor
CONF_MEMBERS: Final = "members"
GROUP_KEYS: Final = (*TIMER_KEYS, *CONDITION_KEYS)

DEFAULT_ROOM: Final[dict[str, Any]] = {
    CONF_WINDOWS: [],
    CONF_OPEN_MINUTES: 10,
    CONF_TILTED_MINUTES: 30,
    CONF_REPEAT_MINUTES: 15,
    CONF_COND_COLDER: False,
    CONF_COLDER_MARGIN: 1.0,
    CONF_COND_BELOW: False,
    CONF_OUTDOOR_THRESHOLD: 12.0,
    CONF_COND_HEATING: False,
    CONF_COND_COOLED: False,
    CONF_COOLED_BY: 2.0,
    CONF_COND_RAIN: False,
    CONF_RAIN_DELAY: 5,
    CONF_COND_CO2_LOW: False,
    CONF_CO2_LOW: 600,
    CONF_COND_CO2_HIGH: False,
    CONF_CO2_HIGH: 1200,
    CONF_COND_QUIET: False,
    CONF_QUIET_START: "22:00:00",
    CONF_QUIET_END: "06:00:00",
    CONF_QUIET_RAIN: False,
}

# Zustände eines Fenstersensors mit drei Zuständen (z. B. Template-Sensor)
WINDOW_OPEN: Final = "open"
WINDOW_TILTED: Final = "tilted"

# Ereignis bei jeder Erinnerung (für eigene Automationen)
EVENT_REMINDER: Final = f"{DOMAIN}_reminder"
REASON_TIMER: Final = "timer"
REASON_COOLED: Final = "cooled"  # Raum seit dem Öffnen um cooled_by abgekühlt
REASON_RAIN: Final = "rain"
# Regen, aber das Fenster ist nur gekippt und sein Rollladen (laut CoverManager) höchstens auf
# der Lüftungsposition: nur ein Hinweis
REASON_RAIN_COVERED: Final = "rain_covered"
REASON_CO2_LOW: Final = "co2_low"  # Fenster offen, CO₂ unter den unteren Wert gefallen
REASON_CO2_HIGH: Final = "co2_high"  # Fenster zu, CO₂ über dem oberen Wert: lüften

# Wichtigkeit einer Erinnerung, je Art in den Einstellungen wählbar (CONF_LEVELS). Sie bestimmt
# die Empfänger (kritisch: auch in Räumen mit Besitzer an alle; Hinweise nicht an die
# Durchsagen) und die Dringlichkeit in der Handy-App.
LEVEL_HINT: Final = "hint"
LEVEL_WARNING: Final = "warning"
LEVEL_CRITICAL: Final = "critical"
LEVELS: Final = (LEVEL_HINT, LEVEL_WARNING, LEVEL_CRITICAL)
# Voreinstellung je Art; zugleich die Reihenfolge im Formular
REASON_LEVELS: Final = {
    REASON_TIMER: LEVEL_WARNING,
    REASON_COOLED: LEVEL_WARNING,
    REASON_RAIN: LEVEL_CRITICAL,
    REASON_RAIN_COVERED: LEVEL_HINT,
    REASON_CO2_LOW: LEVEL_HINT,
    REASON_CO2_HIGH: LEVEL_HINT,
}
# Zusatzdaten der Handy-App je Wichtigkeit (geht nur über notify.mobile_app_<Gerät>, nicht über
# notify.send_message). iOS: Hinweis leise, kritisch durchbricht Stumm und Fokus (braucht die
# Erlaubnis für kritische Mitteilungen); Android: kritisch sofort zustellen.
PUSH_DATA: Final[dict[str, dict[str, Any]]] = {
    LEVEL_HINT: {"push": {"interruption-level": "passive"}},
    LEVEL_WARNING: {"push": {"interruption-level": "active"}},
    LEVEL_CRITICAL: {
        "push": {
            "interruption-level": "critical",
            "sound": {"name": "default", "critical": 1, "volume": 1.0},
        },
        "ttl": 0,
        "priority": "high",
    },
}
# Lüften wird erst wieder vorgeschlagen, wenn CO₂ so weit (ppm) unter den oberen Wert gefallen ist
CO2_HYSTERESIS: Final = 100
# Benachrichtigung in HA zum Lüften: f"{DOMAIN}_{Eintrags-ID}_{CO2_NOTIFICATION}"
CO2_NOTIFICATION: Final = "co2"

# Regenschutz durch Rollläden von CoverManager: Rollladen und Lüftungsposition je Fenster aus
# dessen Einträgen. Abweichung, bis zu der der Rollladen noch als „auf Lüftungsposition“ gilt
# (wie in CoverManager).
COVER_MANAGER: Final = "cover_manager"
COVER_TOLERANCE: Final = 2  # Prozentpunkte

# Ein Raum hat sich geändert (Argument: Eintrags-ID); seine Gruppe aktualisiert ihre Entitäten
SIGNAL_ROOM_UPDATED: Final = f"{DOMAIN}_room_updated"

# Stand der offenen Fenster je Raum in .storage/door_window_manager.<Eintrags-ID>
STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 10  # Sekunden
# Solange ein Fenster offen ist, wird der Stand so oft neu gespeichert. Nach einem Absturz (kein
# Speichern beim Herunterfahren) zeigt die Uhrzeit des Stands so, wann HA zuletzt lief.
STORAGE_HEARTBEAT: Final = timedelta(minutes=5)
# Nach einem Neustart wird der gespeicherte Stand nur übernommen, wenn er höchstens so alt ist
RESTART_MAX_DOWNTIME: Final = timedelta(minutes=15)
