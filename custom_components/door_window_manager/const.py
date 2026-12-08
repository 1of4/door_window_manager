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
SETTINGS_TITLE: Final = "Einstellungen"

# Einstellungen (gelten für alle Räume)
CONF_OUTDOOR_TEMPERATURE: Final = "outdoor_temperature"
CONF_RAIN_SENSOR: Final = "rain_sensor"
CONF_NOTIFY_ENTITIES: Final = "notify_entities"
CONF_PERSISTENT: Final = "persistent_notification"

DEFAULT_SETTINGS: Final[dict[str, Any]] = {
    CONF_NOTIFY_ENTITIES: [],
    CONF_PERSISTENT: True,
}

# Raum: Entitäten
CONF_WINDOWS: Final = "windows"
CONF_ROOM_TEMPERATURE: Final = "room_temperature"
CONF_HEATING: Final = "heating"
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
CONF_COND_RAIN: Final = "cond_rain"
# Ruhezeit: keine Erinnerungen (auch nicht bei Regen), Fälliges kommt an ihrem Ende
CONF_COND_QUIET: Final = "cond_quiet"
CONF_QUIET_START: Final = "quiet_start"  # Uhrzeit „HH:MM:SS“
CONF_QUIET_END: Final = "quiet_end"
# Regen-Erinnerung auch in der Ruhezeit (Timer-Erinnerungen bleiben zurückgehalten)
CONF_QUIET_RAIN: Final = "quiet_rain"

ROOM_ENTITY_KEYS: Final = (CONF_ROOM_TEMPERATURE, CONF_HEATING)
TIMER_KEYS: Final = (CONF_OPEN_MINUTES, CONF_TILTED_MINUTES, CONF_REPEAT_MINUTES)
CONDITION_KEYS: Final = (
    CONF_COND_COLDER,
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_OUTDOOR_THRESHOLD,
    CONF_COND_HEATING,
    CONF_COND_RAIN,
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
    CONF_COND_RAIN: False,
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
REASON_RAIN: Final = "rain"

# Ein Raum hat sich geändert (Argument: Eintrags-ID); seine Gruppe aktualisiert ihre Entitäten
SIGNAL_ROOM_UPDATED: Final = f"{DOMAIN}_room_updated"

# Stand der offenen Fenster je Raum in .storage/door_window_manager.<Eintrags-ID>
STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 10  # Sekunden
# Nach einem Neustart wird der gespeicherte Stand nur so lange übernommen
RESTART_MAX_DOWNTIME: Final = timedelta(minutes=15)
