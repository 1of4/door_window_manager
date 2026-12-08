"""Überwachung der Fenster eines Raums: Timer, Bedingungen und Erinnerungen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import IntEnum
from typing import Any

import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_COND_COLDER,
    CONF_COND_HEATING,
    CONF_COND_RAIN,
    CONF_HEATING,
    CONF_NOTIFY_ENTITIES,
    CONF_OPEN_MINUTES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_OUTDOOR_THRESHOLD,
    CONF_PERSISTENT,
    CONF_RAIN_SENSOR,
    CONF_REPEAT_MINUTES,
    CONF_ROOM_TEMPERATURE,
    CONF_TILTED_MINUTES,
    CONF_WINDOWS,
    DEFAULT_ROOM,
    DOMAIN,
    EVENT_REMINDER,
    LOGGER,
    REASON_RAIN,
    REASON_TIMER,
    WINDOW_OPEN,
    WINDOW_TILTED,
)
from .settings import (
    heating_active,
    is_raining,
    is_settings,
    read_temperature,
    settings_options,
)


class WindowLevel(IntEnum):
    """Stellung eines Fensters."""

    CLOSED = 0
    TILTED = 1
    OPEN = 2


def _level_key(level: WindowLevel) -> str:
    """Schlüssel für Texte und Ereignis: „open“ oder „tilted“."""
    return WINDOW_OPEN if level is WindowLevel.OPEN else WINDOW_TILTED


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def window_level(state: State | None) -> WindowLevel | None:
    """Stellung laut Sensor; None ohne Wert (unavailable, unknown, Entität fehlt).

    binary_sensor: „on“ = offen. Sensor mit drei Zuständen: „open“ = offen,
    „tilted“ = gekippt. Alles andere gilt als zu.
    """
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if state.state in (STATE_ON, WINDOW_OPEN):
        return WindowLevel.OPEN
    if state.state == WINDOW_TILTED:
        return WindowLevel.TILTED
    return WindowLevel.CLOSED


@dataclass
class WindowWatch:
    """Laufzeitzustand eines Fensters."""

    entity_id: str
    level: WindowLevel = WindowLevel.CLOSED
    since: datetime | None = None  # offen oder gekippt seit
    due: datetime | None = None  # nächste Erinnerung fällig ab
    reminders: int = 0  # Erinnerungen per Timer seit dem Öffnen
    reminded_at: datetime | None = None  # letzte Erinnerung per Timer
    rain_reminded: bool = False  # Regen-Erinnerung für den laufenden Regen gesendet
    reason: str | None = None  # Grund der letzten Erinnerung (Text in der Sprache von HA)
    lost: bool = False  # Sensor ohne Wert (einmal protokolliert)

    @property
    def is_open(self) -> bool:
        return self.level is not WindowLevel.CLOSED

    @property
    def reminded(self) -> bool:
        """Offen und schon erinnert."""
        return self.is_open and (self.reminders > 0 or self.rain_reminded)


@dataclass
class RoomSnapshot:
    """Stand der offenen Fenster eines Raums beim Entladen."""

    saved_at: datetime
    windows: dict[str, WindowWatch]


# Stand beim Entladen je Raum (Eintrags-ID), damit ein Neuladen (z. B. nach *Konfigurieren*)
# keine schon verschickte Erinnerung wiederholt. Nur im Speicher: übersteht keinen Neustart.
# Wird beim nächsten Laden des Raums oder beim Löschen des Eintrags entfernt.
DATA_SNAPSHOTS: HassKey[dict[str, RoomSnapshot]] = HassKey(f"{DOMAIN}_snapshots")


class RoomManager:
    """Überwacht die Fenster eines Raums."""

    DEVICE_MODEL = "Raum"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.name = entry.title

        opts = {**DEFAULT_ROOM, **entry.options}
        self.windows = {entity_id: WindowWatch(entity_id) for entity_id in opts[CONF_WINDOWS]}
        self.room_temperature: str | None = opts.get(CONF_ROOM_TEMPERATURE) or None
        self.heating: str | None = opts.get(CONF_HEATING) or None
        self.durations = {
            WindowLevel.OPEN: timedelta(minutes=int(opts[CONF_OPEN_MINUTES])),
            WindowLevel.TILTED: timedelta(minutes=int(opts[CONF_TILTED_MINUTES])),
        }
        self.repeat = timedelta(minutes=int(opts[CONF_REPEAT_MINUTES]))
        self.cond_colder = bool(opts[CONF_COND_COLDER])
        self.colder_margin = float(opts[CONF_COLDER_MARGIN])
        self.cond_below = bool(opts[CONF_COND_BELOW])
        self.outdoor_threshold = float(opts[CONF_OUTDOOR_THRESHOLD])
        self.cond_heating = bool(opts[CONF_COND_HEATING])
        self.cond_rain = bool(opts[CONF_COND_RAIN])

        # Stand der Einstellungen beim Laden; ändern sie sich, lädt der Raum neu.
        self.settings = settings_options(hass)
        self.outdoor_temperature: str | None = (
            self.settings.get(CONF_OUTDOOR_TEMPERATURE) or None
        )
        self.rain_sensor: str | None = self.settings.get(CONF_RAIN_SENSOR) or None

        self.enabled = True
        self._texts: dict[str, str] = {}
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._unsub_timer: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------------
    # Lebenszyklus
    # ------------------------------------------------------------------

    async def async_start(self) -> None:
        """Texte laden, offene Fenster übernehmen, Listener registrieren."""
        self._texts = await async_get_translations(
            self.hass, self.hass.config.language, "notification", [DOMAIN]
        )
        snapshot = self.hass.data.get(DATA_SNAPSHOTS, {}).pop(self.entry.entry_id, None)
        for watch in self.windows.values():
            state = self.hass.states.get(watch.entity_id)
            level = window_level(state)
            if self._restore(watch, snapshot, state, level):
                continue
            if state is not None and level not in (None, WindowLevel.CLOSED):
                # Offen seit der letzten Änderung (nach einem Neustart: seit dem Start)
                self._opened(watch, level, state.last_changed)
        if self.windows:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, list(self.windows), self._async_window_changed
                )
            )
        watched = [
            entity_id
            for entity_id in (
                self.outdoor_temperature,
                self.room_temperature,
                self.heating,
                self.rain_sensor,
            )
            if entity_id
        ]
        if watched:
            self._unsubs.append(
                async_track_state_change_event(self.hass, watched, self._async_check)
            )
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._async_entry_changed
            )
        )
        self._async_check()

    @callback
    def _async_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Einstellungen angelegt, geändert oder gelöscht: mit neuem Stand neu laden."""
        if entry.domain != DOMAIN or not is_settings(entry):
            return
        if settings_options(self.hass) != self.settings:
            LOGGER.debug("%s: Einstellungen geändert (%s), lade neu", self.name, change)
            self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    @callback
    def async_stop(self) -> None:
        """Timer und Listener entfernen, Stand der offenen Fenster für das Neuladen merken."""
        self._cancel_timer()
        while self._unsubs:
            self._unsubs.pop()()
        self.hass.data.setdefault(DATA_SNAPSHOTS, {})[self.entry.entry_id] = RoomSnapshot(
            dt_util.utcnow(),
            {entity_id: replace(w) for entity_id, w in self.windows.items() if w.is_open},
        )

    def _restore(
        self,
        watch: WindowWatch,
        snapshot: RoomSnapshot | None,
        state: State | None,
        level: WindowLevel | None,
    ) -> bool:
        """Stand von vor dem Neuladen übernehmen, wenn sich der Sensor seitdem nicht geändert hat.

        Die Termine werden mit den aktuellen Zeiten neu berechnet: ab dem Öffnen oder, wenn
        schon erinnert wurde, ab der letzten Erinnerung.
        """
        if snapshot is None or state is None:
            return False
        old = snapshot.windows.get(watch.entity_id)
        if old is None or state.last_changed > snapshot.saved_at or level not in (None, old.level):
            return False
        watch.level = old.level
        watch.since = old.since
        watch.reminders = old.reminders
        watch.reminded_at = old.reminded_at
        watch.rain_reminded = old.rain_reminded
        watch.reason = old.reason
        watch.lost = level is None
        if old.reminded_at is None:
            watch.due = old.since + self.durations[old.level] if old.since else None
        else:
            watch.due = old.reminded_at + self.repeat if self.repeat else None
        LOGGER.debug(
            "%s: %s übernommen (%s Erinnerung(en)), nächste ab %s",
            self.name,
            watch.entity_id,
            watch.reminders,
            watch.due,
        )
        return True

    # ------------------------------------------------------------------
    # Schnittstelle für Entitäten
    # ------------------------------------------------------------------

    @callback
    def async_add_listener(self, update_callback: CALLBACK_TYPE) -> Callable[[], None]:
        """Callback bei Zustandsänderungen registrieren."""
        self._listeners.append(update_callback)

        @callback
        def remove() -> None:
            self._listeners.remove(update_callback)

        return remove

    @callback
    def async_set_enabled(self, enabled: bool) -> None:
        """Überwachung ein-/ausschalten. Wieder an: Überfälliges wird sofort gemeldet."""
        self.enabled = enabled
        self._async_check()

    @property
    def reminder_windows(self) -> list[str]:
        """Offene Fenster, an die schon erinnert wurde."""
        return [w.entity_id for w in self.windows.values() if w.reminded]

    @property
    def reminder_reasons(self) -> dict[str, str]:
        """Grund der letzten Erinnerung je offenem Fenster, an das erinnert wurde."""
        return {w.entity_id: w.reason for w in self.windows.values() if w.reminded and w.reason}

    @property
    def open_windows(self) -> dict[str, dict[str, Any]]:
        """Offene Fenster: Stellung, offen seit, nächste Erinnerung, Zahl der Erinnerungen.

        „due“ in der Vergangenheit: fällig, wartet auf die Bedingungen (oder Überwachung aus).
        Ohne „due“ ist nichts mehr geplant (keine Wiederholung).
        """
        return {
            w.entity_id: {
                "state": _level_key(w.level),
                "since": w.since.isoformat() if w.since else None,
                "due": w.due.isoformat() if w.due else None,
                "reminders": w.reminders,
            }
            for w in self.windows.values()
            if w.is_open
        }

    @property
    def next_reminder(self) -> datetime | None:
        """Nächste geplante Erinnerung (ohne überfällige, die auf Bedingungen warten)."""
        now = dt_util.now()
        return min(
            (w.due for w in self.windows.values() if w.is_open and w.due and w.due > now),
            default=None,
        )

    def check_conditions(self) -> tuple[bool, list[str]]:
        """Eingeschaltete Bedingungen prüfen: alle erfüllt? Dazu je Bedingung ein Text.

        Ohne Wert gilt eine Bedingung als erfüllt: lieber einmal zu oft erinnern.
        """
        met = True
        texts: list[str] = []
        outdoor = read_temperature(self.hass, self.outdoor_temperature)
        if self.cond_colder:
            indoor = read_temperature(self.hass, self.room_temperature)
            if outdoor is None or indoor is None:
                texts.append(self._text("cond_colder_unknown"))
            else:
                met = met and outdoor <= indoor - self.colder_margin
                texts.append(
                    self._text(
                        "cond_colder",
                        outdoor=self._degrees(outdoor),
                        indoor=self._degrees(indoor),
                        margin=self._degrees(self.colder_margin),
                    )
                )
        if self.cond_below:
            threshold = self._degrees(self.outdoor_threshold)
            if outdoor is None:
                texts.append(self._text("cond_below_unknown", threshold=threshold))
            else:
                met = met and outdoor < self.outdoor_threshold
                texts.append(
                    self._text("cond_below", threshold=threshold, outdoor=self._degrees(outdoor))
                )
        if self.cond_heating:
            heating = heating_active(self.hass, self.heating)
            met = met and heating is not False
            texts.append(
                self._text("cond_heating_unknown" if heating is None else "cond_heating")
            )
        return met, texts

    # ------------------------------------------------------------------
    # Fenster
    # ------------------------------------------------------------------

    @callback
    def _async_window_changed(self, event: Event[EventStateChangedData]) -> None:
        watch = self.windows[event.data["entity_id"]]
        level = window_level(event.data["new_state"])
        if level is None:
            # Ohne Wert bleibt die letzte bekannte Stellung (auch ein laufender Timer).
            if not watch.lost:
                watch.lost = True
                LOGGER.info(
                    "%s: %s ohne Wert, bleibt %s",
                    self.name,
                    watch.entity_id,
                    watch.level.name.lower(),
                )
            return
        if watch.lost:
            watch.lost = False
            LOGGER.info("%s: %s meldet wieder", self.name, watch.entity_id)

        if level is WindowLevel.CLOSED:
            if watch.is_open:
                self._closed(watch)
        elif not watch.is_open:
            self._opened(watch, level, dt_util.now())
        elif level is not watch.level:
            watch.level = level
            if watch.reminders == 0 and watch.since is not None:
                # Noch nicht erinnert: Frist der neuen Stellung, gerechnet ab dem Öffnen
                watch.due = watch.since + self.durations[level]
        self._async_check()

    def _opened(self, watch: WindowWatch, level: WindowLevel, since: datetime) -> None:
        watch.level = level
        watch.since = since
        watch.due = since + self.durations[level]
        watch.reminders = 0
        watch.reminded_at = None
        watch.rain_reminded = False
        watch.reason = None
        LOGGER.debug("%s: %s %s, Erinnerung ab %s", self.name, watch.entity_id, level.name, watch.due)

    def _closed(self, watch: WindowWatch) -> None:
        if watch.reminders or watch.rain_reminded:
            LOGGER.info(
                "%s: %s nach %s Erinnerung(en) geschlossen",
                self.name,
                watch.entity_id,
                watch.reminders,
            )
        persistent_notification.async_dismiss(self.hass, self._notification_id(watch.entity_id))
        watch.level = WindowLevel.CLOSED
        watch.since = None
        watch.due = None
        watch.reminders = 0
        watch.reminded_at = None
        watch.rain_reminded = False
        watch.reason = None

    # ------------------------------------------------------------------
    # Prüfen und erinnern
    # ------------------------------------------------------------------

    @callback
    def _async_check(self, *_: Any) -> None:
        """Fällige Erinnerungen senden und den nächsten Termin planen.

        Läuft bei jeder Änderung eines Fensters, einer Temperatur, der Heizung
        oder des Regens und zu jedem Termin.
        """
        self._cancel_timer()
        now = dt_util.now()
        raining = self.cond_rain and is_raining(self.hass, self.rain_sensor)
        checked: tuple[bool, list[str]] | None = None  # erst bei Bedarf auswerten
        for watch in self.windows.values():
            if not watch.is_open:
                continue
            if not raining:
                watch.rain_reminded = False  # nächster Regen erinnert wieder
            elif self.enabled and not watch.rain_reminded:
                watch.rain_reminded = True
                self._remind(watch, REASON_RAIN, now, self._text("reason_rain"))
            if self.enabled and watch.due is not None and watch.due <= now:
                if checked is None:
                    checked = self.check_conditions()
                met, conditions = checked
                if met:
                    due = watch.due
                    watch.reminders += 1
                    watch.reminded_at = now
                    watch.due = now + self.repeat if self.repeat else None
                    self._remind(
                        watch, REASON_TIMER, now, self._timer_reason(watch, due, now, conditions)
                    )
        upcoming = [
            w.due for w in self.windows.values() if w.is_open and w.due and w.due > now
        ]
        if upcoming:
            self._unsub_timer = async_track_point_in_time(
                self.hass, self._async_check, min(upcoming)
            )
        self._notify()

    def _timer_reason(
        self, watch: WindowWatch, due: datetime, now: datetime, conditions: list[str]
    ) -> str:
        """Grund einer Erinnerung per Timer: welche Frist, ggf. gewartet, welche Bedingungen."""
        if watch.reminders == 1:
            parts = [
                self._text(
                    "reason_first",
                    minutes=_minutes(self.durations[watch.level]),
                    state=self._text(f"state_{_level_key(watch.level)}"),
                )
            ]
        else:
            parts = [
                self._text(
                    "reason_repeat", count=watch.reminders, minutes=_minutes(self.repeat)
                )
            ]
        if now - due >= timedelta(minutes=1):
            parts.append(
                self._text("reason_waited", time=dt_util.as_local(due).strftime("%H:%M"))
            )
        parts.append(", ".join(conditions) if conditions else self._text("cond_none"))
        return "; ".join(parts)

    def _remind(self, watch: WindowWatch, reason: str, now: datetime, why: str) -> None:
        """Ereignis auslösen und Nachrichten verschicken; why: Grund als Text."""
        watch.reason = why
        state = self.hass.states.get(watch.entity_id)
        window_name = state.name if state is not None else watch.entity_id
        minutes = _minutes(now - watch.since) if watch.since else 0
        level_key = _level_key(watch.level)
        level_text = self._text(f"state_{level_key}")
        if reason == REASON_RAIN:
            message = self._text("rain", window=window_name, state=level_text)
        else:
            message = self._text(
                "timer", window=window_name, minutes=minutes, state=level_text
            )
        if details := self._temperature_text():
            message = f"{message} {details}"
        title = self._text("title", room=self.name)
        LOGGER.info("%s: Erinnerung (%s) – %s Grund: %s", self.name, reason, message, why)

        self.hass.bus.async_fire(
            EVENT_REMINDER,
            {
                "entry_id": self.entry.entry_id,
                "room": self.name,
                "window": watch.entity_id,
                "window_name": window_name,
                "state": level_key,
                "minutes": minutes,
                "reason": reason,
                "reason_text": why,
                "count": watch.reminders,
            },
        )
        if self.settings[CONF_PERSISTENT]:
            persistent_notification.async_create(
                self.hass, message, title, self._notification_id(watch.entity_id)
            )
        if targets := list(self.settings[CONF_NOTIFY_ENTITIES]):
            self.entry.async_create_background_task(
                self.hass,
                self._async_send(targets, title, message),
                f"{DOMAIN} {self.name} notify",
            )

    async def _async_send(self, targets: list[str], title: str, message: str) -> None:
        try:
            await self.hass.services.async_call(
                "notify",
                "send_message",
                {ATTR_ENTITY_ID: targets, "message": message, "title": title},
                blocking=True,
            )
        except (HomeAssistantError, vol.Invalid) as err:
            LOGGER.warning(
                "%s: Nachricht an %s nicht gesendet: %s", self.name, ", ".join(targets), err
            )

    def _notification_id(self, window: str) -> str:
        return f"{DOMAIN}_{self.entry.entry_id}_{window}"

    def _text(self, key: str, **values: Any) -> str:
        """Übersetzter Text (Sprache von HA, sonst Englisch) mit Platzhaltern."""
        template = self._texts.get(f"component.{DOMAIN}.notification.{key}", key)
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            return template

    def _temperature_text(self) -> str:
        outdoor = read_temperature(self.hass, self.outdoor_temperature)
        if outdoor is None:
            return ""
        indoor = read_temperature(self.hass, self.room_temperature)
        if indoor is None:
            return self._text("temperature_outdoor", outdoor=self._degrees(outdoor))
        return self._text(
            "temperatures", outdoor=self._degrees(outdoor), indoor=self._degrees(indoor)
        )

    def _degrees(self, value: float) -> str:
        text = f"{value:.1f}"
        if self.hass.config.language.startswith("de"):
            text = text.replace(".", ",")
        return f"{text} {self.hass.config.units.temperature_unit}"

    # ------------------------------------------------------------------
    # Hilfsfunktionen
    # ------------------------------------------------------------------

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    @callback
    def _notify(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()
