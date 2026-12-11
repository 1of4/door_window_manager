"""Überwachung der Fenster eines Raums: Timer, Bedingungen und Erinnerungen."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from enum import IntEnum
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_HOMEASSISTANT_STOP,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.unit_conversion import TemperatureConverter

from .compat import vol
from .const import (
    CO2_HYSTERESIS,
    CO2_NOTIFICATION,
    CONF_ANNOUNCE_ENTITIES,
    CONF_CO2,
    CONF_CO2_HIGH,
    CONF_CO2_LOW,
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_COND_CO2_HIGH,
    CONF_COND_CO2_LOW,
    CONF_COND_COLDER,
    CONF_COND_COOLED,
    CONF_COND_HEATING,
    CONF_COND_QUIET,
    CONF_COND_RAIN,
    CONF_COOLED_BY,
    CONF_HEATING,
    CONF_NOTIFY_ENTITIES,
    CONF_OPEN_MINUTES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_OUTDOOR_THRESHOLD,
    CONF_OWNER,
    CONF_PERSISTENT,
    CONF_QUIET_END,
    CONF_QUIET_RAIN,
    CONF_QUIET_START,
    CONF_RAIN_DELAY,
    CONF_RAIN_SENSOR,
    CONF_REPEAT_MINUTES,
    CONF_ROOM_TEMPERATURE,
    CONF_TILTED_MINUTES,
    CONF_WINDOW_NAMES,
    CONF_WINDOWS,
    COVER_MANAGER,
    COVER_TOLERANCE,
    DEFAULT_ROOM,
    DOMAIN,
    EVENT_REMINDER,
    LEVEL_CRITICAL,
    LEVEL_HINT,
    LEVELS,
    LOGGER,
    PUSH_DATA,
    REASON_CO2_HIGH,
    REASON_CO2_LOW,
    REASON_COOLED,
    REASON_RAIN,
    REASON_RAIN_COVERED,
    REASON_TIMER,
    RESTART_MAX_DOWNTIME,
    SIGNAL_ROOM_UPDATED,
    STORAGE_HEARTBEAT,
    STORAGE_SAVE_DELAY,
    STORAGE_VERSION,
    WINDOW_OPEN,
    WINDOW_TILTED,
)
from .settings import (
    ROOM_ISSUE,
    async_update_missing_issue,
    cover_manager_shields,
    cover_position,
    entity_name,
    find_group,
    group_enabled,
    group_options,
    heating_active,
    is_group,
    is_raining,
    is_settings,
    missing_entities,
    mobile_app_service,
    person_notify_entities,
    read_number,
    read_temperature,
    reason_levels,
    room_owners,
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


def _change_kind(change: float) -> str:
    """Änderung der Raumtemperatur seit dem Öffnen (auf 0,1 gerundet): same, warmer, cooler."""
    return "same" if change == 0 else "warmer" if change > 0 else "cooler"


_LEVELS = {WINDOW_OPEN: WindowLevel.OPEN, WINDOW_TILTED: WindowLevel.TILTED}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _time(value: str | None) -> datetime | None:
    """Zeit aus der gespeicherten Datei; ValueError, wenn sie sich nicht lesen lässt."""
    if value is None:
        return None
    if (parsed := dt_util.parse_datetime(value)) is None:
        raise ValueError(value)
    return dt_util.as_utc(parsed)


def _float(value: Any) -> float | None:
    """Zahl aus der gespeicherten Datei; ValueError/TypeError, wenn sie sich nicht lesen lässt."""
    return None if value is None else float(value)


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
    rain_hinted: bool = False  # Hinweis „Regen, aber Rollladen schützt“ gesendet
    reason: str | None = None  # Grund der letzten Erinnerung (Text in der Sprache von HA)
    lost: bool = False  # Sensor ohne Wert (einmal protokolliert)
    quiet_held: bool = False  # fällige Erinnerung wegen der Ruhezeit zurückgehalten
    co2_armed: bool = False  # CO₂ war seit dem Öffnen mindestens beim unteren Wert
    co2_reminded: bool = False  # CO₂-Erinnerung seit dem Öffnen gesendet (nur einmal)
    # Raumtemperatur beim Öffnen in °C (ohne Wert beim Öffnen: der erste danach)
    temperature: float | None = None
    cooled_reminded: bool = False  # Erinnerung „abgekühlt“ seit dem Öffnen gesendet (nur einmal)

    @property
    def is_open(self) -> bool:
        return self.level is not WindowLevel.CLOSED

    @property
    def reminded(self) -> bool:
        """Offen und schon erinnert."""
        return self.is_open and (
            self.reminders > 0
            or self.rain_reminded
            or self.rain_hinted
            or self.co2_reminded
            or self.cooled_reminded
        )


@dataclass
class RoomSnapshot:
    """Stand der offenen Fenster eines Raums beim Entladen oder vor einem Neustart."""

    saved_at: datetime
    windows: dict[str, WindowWatch]
    restarted: bool = False  # aus der Datei gelesen (nach einem Neustart)
    co2_suggested: bool = False  # Lüften vorgeschlagen


# Stand beim Entladen je Raum (Eintrags-ID), damit ein Neuladen (z. B. nach *Konfigurieren*)
# keine schon verschickte Erinnerung wiederholt. Wird beim nächsten Laden des Raums oder
# beim Löschen des Eintrags entfernt. Für einen Neustart steht derselbe Stand in der Datei.
DATA_SNAPSHOTS: HassKey[dict[str, RoomSnapshot]] = HassKey(f"{DOMAIN}_snapshots")


def room_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Datei mit dem Stand der offenen Fenster eines Raums."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


def _parse_snapshot(data: dict[str, Any] | None) -> RoomSnapshot | None:
    """Gespeicherten Stand lesen; None ohne Datei oder wenn sie sich nicht lesen lässt."""
    if data is None:
        return None
    try:
        saved_at = _time(data["saved_at"])
        windows = {
            entity_id: WindowWatch(
                entity_id,
                level=_LEVELS[window["level"]],
                since=_time(window["since"]),
                reminders=int(window["reminders"]),
                reminded_at=_time(window["reminded_at"]),
                rain_reminded=bool(window["rain_reminded"]),
                rain_hinted=bool(window.get("rain_hinted", False)),  # erst seit 0.13.0
                reason=window["reason"],
                # Erst seit 0.8.0 gespeichert
                co2_armed=bool(window.get("co2_armed", False)),
                co2_reminded=bool(window.get("co2_reminded", False)),
                # Erst seit 0.16.0 gespeichert
                temperature=_float(window.get("temperature")),
                cooled_reminded=bool(window.get("cooled_reminded", False)),
            )
            for entity_id, window in data["windows"].items()
        }
        co2_suggested = bool(data.get("co2_suggested", False))
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        LOGGER.warning("Gespeicherter Stand nicht lesbar, wird verworfen: %r", err)
        return None
    if saved_at is None:
        return None
    return RoomSnapshot(saved_at, windows, restarted=True, co2_suggested=co2_suggested)


class RoomManager:
    """Überwacht die Fenster eines Raums."""

    DEVICE_MODEL = "Raum"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.name = entry.title

        # Gruppe: gibt Timer und Bedingungen vor; ändert sie sich, lädt der Raum neu.
        self.group_entry_id, self.group_options = self._group_state()
        opts = {**DEFAULT_ROOM, **entry.options, **self.group_options}
        self.windows = {entity_id: WindowWatch(entity_id) for entity_id in opts[CONF_WINDOWS]}
        # Eigene Namen in den Nachrichten; alle anderen Fenster heißen wie ihre Entität
        self.window_names: dict[str, str] = dict(opts.get(CONF_WINDOW_NAMES) or {})
        self.room_temperature: str | None = opts.get(CONF_ROOM_TEMPERATURE) or None
        self.heating: str | None = opts.get(CONF_HEATING) or None
        self.co2_sensor: str | None = opts.get(CONF_CO2) or None
        self.owners = room_owners(opts.get(CONF_OWNER))  # Personen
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
        # Abkühlung seit dem Öffnen in °C, ab der erinnert wird; None = aus. Ein Raum ohne
        # Raumtemperatur (in einer Gruppe möglich) hat keine.
        self.cooled_by: float | None = None
        if opts[CONF_COND_COOLED] and self.room_temperature:
            self.cooled_by = float(opts[CONF_COOLED_BY])
        self.cond_rain = bool(opts[CONF_COND_RAIN])
        self.rain_delay = timedelta(minutes=int(opts[CONF_RAIN_DELAY]))
        # Ruhezeit (Beginn, Ende) in Ortszeit; Ende vor Beginn = über Mitternacht
        self.quiet: tuple[time, time] | None = None
        if opts[CONF_COND_QUIET]:
            start = dt_util.parse_time(str(opts[CONF_QUIET_START]))
            end = dt_util.parse_time(str(opts[CONF_QUIET_END]))
            if start is not None and end is not None and start != end:
                self.quiet = (start, end)
        self.quiet_rain = bool(opts[CONF_QUIET_RAIN])  # Regen erinnert auch in der Ruhezeit
        # CO₂-Grenzen in ppm; None = aus. Ein Raum ohne CO₂-Sensor (in einer Gruppe möglich)
        # hat keine.
        self.co2_low: int | None = None
        self.co2_high: int | None = None
        if self.co2_sensor:
            if opts[CONF_COND_CO2_LOW]:
                self.co2_low = int(opts[CONF_CO2_LOW])
            if opts[CONF_COND_CO2_HIGH]:
                self.co2_high = int(opts[CONF_CO2_HIGH])
        self.co2_suggested = False  # Lüften vorgeschlagen; erneut erst, wenn CO₂ gesunken ist

        # Stand der Einstellungen beim Laden; ändern sie sich, lädt der Raum neu.
        self.settings = settings_options(hass)
        self.outdoor_temperature: str | None = (
            self.settings.get(CONF_OUTDOOR_TEMPERATURE) or None
        )
        self.rain_sensor: str | None = self.settings.get(CONF_RAIN_SENSOR) or None
        self.levels = reason_levels(self.settings)  # Wichtigkeit je Art
        # Regenschutz: Rollläden je Fenster aus CoverManager (mit Lüftungsposition); ändern sich
        # dessen Einträge, lädt der Raum neu.
        self.shields = self._shields()

        self.enabled = True
        # Erst nach async_start prüfen: Vorher stellt schon der Schalter „Überwachung“ seinen
        # Stand wieder her, aber Texte und gemerkter Stand fehlen noch.
        self._started = False
        # Anlass der laufenden Prüfung (Zustandsänderung, Aufruf eines Schalters) und Context
        # der Erinnerungen, die sie auslöst. Mit ihm schreiben die Entitäten ihren neuen Stand;
        # das Logbuch zeigt dort so unter „Was ist passiert?“ den Grund (siehe logbook.py).
        self._cause: Context | None = None
        self._reminder_context: Context | None = None
        self._texts: dict[str, str] = {}
        self._listeners: list[Callable[[Context | None], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._store = room_store(hass, entry.entry_id)
        self._snapshot: RoomSnapshot | None = None  # noch nicht übernommener Stand
        self._saved: dict[str, Any] | None = None  # zuletzt gespeicherte Fenster
        self._missing: list[str] | None = None  # fehlende Entitäten laut Reparaturhinweis
        self._owners_lost: set[str] = set()  # Besitzer ohne Gerät (einmal protokolliert)
        self.issue_id = f"{ROOM_ISSUE}_{entry.entry_id}"

    # ------------------------------------------------------------------
    # Lebenszyklus
    # ------------------------------------------------------------------

    async def async_load(self) -> None:
        """Gemerkten Stand holen: beim Neuladen aus dem Speicher, nach einem Neustart aus der Datei.

        Vor dem Anlegen der Entitäten aufrufen, damit kein Speichern dazwischenkommt.
        """
        self._snapshot = self.hass.data.get(DATA_SNAPSHOTS, {}).pop(self.entry.entry_id, None)
        if self._snapshot is None:
            self._snapshot = _parse_snapshot(await self._store.async_load())

    async def async_start(self) -> None:
        """Texte laden, offene Fenster übernehmen, Listener registrieren."""
        self._texts = await async_get_translations(
            self.hass, self.hass.config.language, "notification", [DOMAIN]
        )
        if self._snapshot is not None and self._snapshot.co2_suggested:
            if self.co2_high is None:  # Lüften nicht mehr eingeschaltet
                persistent_notification.async_dismiss(
                    self.hass, self._notification_id(CO2_NOTIFICATION)
                )
            else:
                self.co2_suggested = True
        for watch in self.windows.values():
            state = self.hass.states.get(watch.entity_id)
            if state is None:
                continue  # Sensor noch nicht da: wird übernommen, sobald er sich meldet
            level = window_level(state)
            if self._restore(watch, state, level):
                continue
            if level not in (None, WindowLevel.CLOSED):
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
                self.co2_sensor if self.co2_low or self.co2_high else None,
            )
            if entity_id
        ]
        if self.cond_rain:
            watched.extend(
                sorted({cover for shields in self.shields.values() for cover, _ in shields})
            )
        if watched:
            self._unsubs.append(
                async_track_state_change_event(self.hass, watched, self._async_sensor_changed)
            )
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._async_entry_changed
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_hass_stop)
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass,
                self._async_heartbeat,
                STORAGE_HEARTBEAT,
                name=f"{DOMAIN} {self.name} heartbeat",
            )
        )
        # Erst erinnern, wenn HA läuft: beim Start fehlen sonst evtl. noch die Handys.
        # Läuft HA schon (Neuladen), sofort.
        self._started = True
        self._unsubs.append(async_at_started(self.hass, self._async_check))
        self._notify()

    def _group_state(self) -> tuple[str | None, dict[str, Any]]:
        """Gruppe des Raums (Eintrags-ID) und was sie vorgibt."""
        group = find_group(self.hass, self.entry.entry_id)
        return (group.entry_id if group else None), group_options(group)

    def _shields(self) -> dict[str, list[tuple[str, int]]]:
        """Rollläden von CoverManager je Fenster (nur Fenster mit Rollladen)."""
        return {
            window: shields
            for window in self.windows
            if (shields := cover_manager_shields(self.hass, window))
        }

    @callback
    def _async_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Einstellungen, eine Gruppe oder ein Eintrag von CoverManager geändert.

        Betrifft es diesen Raum, lädt er mit dem neuen Stand neu.
        """
        if entry.domain == COVER_MANAGER:
            if self._shields() != self.shields:
                LOGGER.debug("%s: CoverManager %s geändert, lade neu", self.name, entry.title)
                self.hass.config_entries.async_schedule_reload(self.entry.entry_id)
            return
        if entry.domain != DOMAIN or not (is_settings(entry) or is_group(entry)):
            return
        if settings_options(self.hass) != self.settings or self._group_state() != (
            self.group_entry_id,
            self.group_options,
        ):
            LOGGER.debug("%s: %s geändert (%s), lade neu", self.name, entry.title, change)
            self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    @callback
    def async_stop(self) -> None:
        """Timer und Listener entfernen, Stand der offenen Fenster für das Neuladen merken."""
        self._cancel_timer()
        while self._unsubs:
            self._unsubs.pop()()
        # Neu geladen wird neu geprüft; gelöscht oder deaktiviert gilt der Hinweis nicht mehr
        async_update_missing_issue(self.hass, self.issue_id, ROOM_ISSUE, [])
        self.hass.data.setdefault(DATA_SNAPSHOTS, {})[self.entry.entry_id] = RoomSnapshot(
            dt_util.utcnow(),
            {entity_id: replace(w) for entity_id, w in self.windows.items() if w.is_open},
            co2_suggested=self.co2_suggested,
        )

    async def async_save(self) -> None:
        """Stand sofort in die Datei schreiben (beim Entladen)."""
        await self._store.async_save(self._store_data())

    @callback
    def _async_hass_stop(self, _: Event) -> None:
        """HA hält an: Stand mit der Uhrzeit des Anhaltens speichern (beim letzten Schreiben)."""
        self._store.async_delay_save(self._store_data)

    @callback
    def _async_heartbeat(self, _: datetime) -> None:
        """Solange ein Fenster offen ist, den Stand mit neuer Uhrzeit speichern.

        Nach einem Absturz fehlt das Speichern beim Herunterfahren. Ohne diesen Takt trüge die
        Datei die Uhrzeit der letzten Änderung, und ein seit längerem offenes Fenster gälte nach
        dem Neustart als frisch geöffnet (RESTART_MAX_DOWNTIME).
        """
        if any(w.is_open for w in self.windows.values()):
            self._store.async_delay_save(self._store_data)

    @callback
    def _async_save_changes(self) -> None:
        """Stand speichern, wenn sich an den offenen Fenstern oder am Lüften etwas geändert hat."""
        state = self._state_data()
        if state != self._saved:
            self._saved = state
            self._store.async_delay_save(self._store_data, STORAGE_SAVE_DELAY)

    def _store_data(self) -> dict[str, Any]:
        return {"saved_at": dt_util.utcnow().isoformat(), **self._state_data()}

    def _state_data(self) -> dict[str, Any]:
        windows = {
            w.entity_id: {
                "level": _level_key(w.level),
                "since": _iso(w.since),
                "reminders": w.reminders,
                "reminded_at": _iso(w.reminded_at),
                "rain_reminded": w.rain_reminded,
                "rain_hinted": w.rain_hinted,
                "reason": w.reason,
                "co2_armed": w.co2_armed,
                "co2_reminded": w.co2_reminded,
                "temperature": w.temperature,
                "cooled_reminded": w.cooled_reminded,
            }
            for w in self.windows.values()
            if w.is_open
        }
        return {"windows": windows, "co2_suggested": self.co2_suggested}

    def _restore(self, watch: WindowWatch, state: State, level: WindowLevel | None) -> bool:
        """Gemerkten Stand eines Fensters übernehmen, wenn er noch stimmt.

        Neuladen: wenn sich der Sensor seitdem nicht geändert hat. Neustart: wenn er
        dieselbe Stellung meldet (oder keinen Wert) und HA nur kurz aus war. Jedes Fenster
        wird nur einmal geprüft. Die Termine werden mit den aktuellen Zeiten neu berechnet:
        ab dem Öffnen oder, wenn schon erinnert wurde, ab der letzten Erinnerung.
        """
        snapshot = self._snapshot
        if snapshot is None or (old := snapshot.windows.pop(watch.entity_id, None)) is None:
            return False
        if level not in (None, old.level):
            return False
        if snapshot.restarted:
            if dt_util.utcnow() - snapshot.saved_at > RESTART_MAX_DOWNTIME:
                return False
        elif state.last_changed > snapshot.saved_at:
            return False
        watch.level = old.level
        watch.since = old.since
        watch.reminders = old.reminders
        watch.reminded_at = old.reminded_at
        watch.rain_reminded = old.rain_reminded
        watch.rain_hinted = old.rain_hinted
        watch.reason = old.reason
        watch.co2_armed = old.co2_armed
        watch.co2_reminded = old.co2_reminded
        watch.temperature = old.temperature
        watch.cooled_reminded = old.cooled_reminded
        watch.lost = level is None
        if old.reminded_at is None:
            watch.due = old.since + self.durations[old.level] if old.since else None
        else:
            watch.due = old.reminded_at + self.repeat if self.repeat else None
        LOGGER.info(
            "%s: %s %s übernommen (%s, %s Erinnerung(en)), nächste ab %s",
            self.name,
            watch.entity_id,
            "nach Neustart" if snapshot.restarted else "beim Neuladen",
            _level_key(watch.level),
            watch.reminders,
            watch.due,
        )
        return True

    # ------------------------------------------------------------------
    # Schnittstelle für Entitäten
    # ------------------------------------------------------------------

    @callback
    def async_add_listener(
        self, update_callback: Callable[[Context | None], None]
    ) -> Callable[[], None]:
        """Callback bei Zustandsänderungen registrieren; er bekommt den Anlass (oder None)."""
        self._listeners.append(update_callback)

        @callback
        def remove() -> None:
            self._listeners.remove(update_callback)

        return remove

    @callback
    def async_set_enabled(self, enabled: bool, context: Context | None = None) -> None:
        """Überwachung ein-/ausschalten. Wieder an: Überfälliges wird sofort gemeldet.

        context: Anlass, z. B. der Aufruf des Schalters durch einen Benutzer.
        """
        self.enabled = enabled
        self._async_check(cause=context)

    @callback
    def async_refresh(self, context: Context | None = None) -> None:
        """Neu prüfen, z. B. nachdem die Gruppe ihre Überwachung umgeschaltet hat."""
        self._async_check(cause=context)

    @property
    def active(self) -> bool:
        """Erinnert der Raum? Eigene Überwachung an und, falls Mitglied, die der Gruppe."""
        return self.enabled and group_enabled(self.hass, self.group_entry_id)

    def window_name(self, entity_id: str) -> str:
        """Name eines Fensters in den Nachrichten: der eigene, sonst der der Entität."""
        return self.window_names.get(entity_id) or entity_name(self.hass, entity_id)

    @property
    def reminder_windows(self) -> list[str]:
        """Offene Fenster, an die schon erinnert wurde."""
        return [w.entity_id for w in self.windows.values() if w.reminded]

    @property
    def reminder_reasons(self) -> dict[str, str]:
        """Grund der letzten Erinnerung je offenem Fenster, an das erinnert wurde."""
        return {w.entity_id: w.reason for w in self.windows.values() if w.reminded and w.reason}

    @property
    def ventilate_rooms(self) -> list[str]:
        """Der Raum, wenn ihm Lüften vorgeschlagen wurde (CO₂ noch nicht wieder gesunken)."""
        return [self.name] if self.co2_suggested else []

    @property
    def open_windows(self) -> dict[str, dict[str, Any]]:
        """Offene Fenster: Stellung, offen seit, nächste Erinnerung, Zahl der Erinnerungen.

        „due“ in der Vergangenheit: fällig, wartet auf die Bedingungen (oder Überwachung aus).
        Ohne „due“ ist nichts mehr geplant (keine Wiederholung). Fällt der Termin in die
        Ruhezeit, steht dort ihr Ende und „quiet“ ist true.
        """
        now = dt_util.now()
        windows = {}
        for w in self.windows.values():
            if not w.is_open:
                continue
            planned = self._planned(w, now)
            windows[w.entity_id] = {
                "state": _level_key(w.level),
                "since": _iso(w.since),
                "due": _iso(planned),
                "reminders": w.reminders,
                "quiet": planned != w.due,
            }
        return windows

    @property
    def next_reminder(self) -> datetime | None:
        """Nächste geplante Erinnerung (ohne überfällige, die auf Bedingungen warten)."""
        now = dt_util.now()
        return min(
            (
                planned
                for w in self.windows.values()
                if w.is_open and (planned := self._planned(w, now)) and planned > now
            ),
            default=None,
        )

    def quiet_until(self, at: datetime) -> datetime | None:
        """Ende der Ruhezeit, in die „at“ fällt; None außerhalb (oder ohne Ruhezeit)."""
        if self.quiet is None:
            return None
        start, end = self.quiet
        local = dt_util.as_local(at)
        clock = local.time()
        if start < end:  # am Tag, z. B. 13:00–15:00
            if not start <= clock < end:
                return None
            day = local.date()
        elif clock >= start:  # über Mitternacht, vor Mitternacht
            day = local.date() + timedelta(days=1)
        elif clock < end:  # über Mitternacht, nach Mitternacht
            day = local.date()
        else:
            return None
        return datetime.combine(day, end, tzinfo=local.tzinfo)

    def _planned(self, watch: WindowWatch, now: datetime) -> datetime | None:
        """Wann die Erinnerung frühestens kommt: ihr Termin, fällt er (oder jetzt) in die
        Ruhezeit, deren Ende. In der Vergangenheit: wartet auf die Bedingungen."""
        if watch.due is None:
            return None
        return self.quiet_until(max(watch.due, now)) or watch.due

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
                        margin=self._degrees(self.colder_margin, difference=True),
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
        new_state = event.data["new_state"]
        level = window_level(new_state)
        if new_state is not None and self._restore(watch, new_state, level):
            # Sensor war beim Start noch nicht da und meldet sich jetzt
            self._async_check(cause=event.context)
            return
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
        self._async_check(cause=event.context)

    @callback
    def _async_sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        """Temperatur, Heizung, Regen oder CO₂ geändert."""
        self._async_check(cause=event.context)

    def _opened(self, watch: WindowWatch, level: WindowLevel, since: datetime) -> None:
        watch.level = level
        watch.since = since
        watch.due = since + self.durations[level]
        watch.reminders = 0
        watch.reminded_at = None
        watch.rain_reminded = False
        watch.rain_hinted = False
        watch.reason = None
        watch.quiet_held = False
        watch.co2_armed = False
        watch.co2_reminded = False
        watch.temperature = read_temperature(self.hass, self.room_temperature)
        watch.cooled_reminded = False
        LOGGER.debug("%s: %s %s, Erinnerung ab %s", self.name, watch.entity_id, level.name, watch.due)

    def _closed(self, watch: WindowWatch) -> None:
        if watch.reminded:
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
        watch.rain_hinted = False
        watch.reason = None
        watch.quiet_held = False
        watch.co2_armed = False
        watch.co2_reminded = False
        watch.temperature = None
        watch.cooled_reminded = False

    # ------------------------------------------------------------------
    # Prüfen und erinnern
    # ------------------------------------------------------------------

    @callback
    def _async_check(self, *_: Any, cause: Context | None = None) -> None:
        """Fällige Erinnerungen senden und den nächsten Termin planen.

        Läuft bei jeder Änderung eines Fensters, einer Temperatur, der Heizung,
        des Regens oder des CO₂ und zu jedem Termin. Solange HA oder der Raum startet oder HA
        anhält, wird nur angezeigt; der Start holt die Prüfung nach.

        cause: Context der Zustandsänderung oder des Aufrufs, der die Prüfung auslöst (Termine
        haben keinen). Die Entitäten schreiben mit ihm, bei einer Erinnerung mit deren Context.
        """
        self._cancel_timer()
        if not self._started or self.hass.state is not CoreState.running:
            self._notify(cause)
            return
        self._cause = cause
        self._reminder_context = None
        self._async_check_entities()
        now = dt_util.now()
        active = self.active
        # Ruhezeit: nichts verschicken (Regen nur mit quiet_rain); ihr Ende holt es nach
        quiet_until = self.quiet_until(now)
        remind = active and quiet_until is None
        remind_rain = remind or (active and self.quiet_rain)
        raining = self.cond_rain and is_raining(self.hass, self.rain_sensor)
        co2 = read_number(self.hass, self.co2_sensor)
        indoor = read_temperature(self.hass, self.room_temperature)
        checked: tuple[bool, list[str]] | None = None  # erst bei Bedarf auswerten
        rain_waits: list[datetime] = []  # Ende der Wartezeit nach dem Öffnen bei Regen
        for watch in self.windows.values():
            if not watch.is_open:
                continue
            if watch.temperature is None:
                watch.temperature = indoor  # beim Öffnen ohne Wert: der erste danach
            if not raining:
                watch.rain_reminded = False  # nächster Regen erinnert wieder
                watch.rain_hinted = False
            elif (
                not watch.rain_reminded
                and watch.since is not None
                and (rain_from := watch.since + self.rain_delay) > now
            ):
                # Gerade erst geöffnet: Wer bei Regen öffnet, weiß es. Erst nach der Wartezeit.
                rain_waits.append(rain_from)
            elif not watch.rain_reminded:
                # Schützt der Rollladen, nur ein Hinweis (nicht in der Ruhezeit); endet der
                # Schutz, solange es regnet, kommt die kritische Erinnerung
                shield = self._rain_shield(watch)
                if shield is None and remind_rain:
                    watch.rain_reminded = True
                    why = self._text("reason_rain" if remind else "reason_rain_quiet")
                    self._remind(watch, REASON_RAIN, now, why)
                elif shield is not None and remind and not watch.rain_hinted:
                    watch.rain_hinted = True
                    position, limit = shield
                    why = self._text("reason_rain_covered", position=position, limit=limit)
                    self._remind(watch, REASON_RAIN_COVERED, now, why, cover=position)
            if self.co2_low is not None and co2 is not None and not watch.co2_reminded:
                # Einmal je Öffnen, wenn CO₂ unter den unteren Wert fällt (war er beim Öffnen
                # schon darunter, erst nach einem erneuten Anstieg)
                if co2 >= self.co2_low:
                    watch.co2_armed = True
                elif watch.co2_armed and remind:
                    if checked is None:
                        checked = self.check_conditions()
                    met, conditions = checked
                    if met:
                        watch.co2_armed = False
                        watch.co2_reminded = True
                        self._remind(
                            watch, REASON_CO2_LOW, now, self._co2_reason(co2, conditions), co2
                        )
            if (
                self.cooled_by is not None
                and indoor is not None
                and watch.temperature is not None
                and not watch.cooled_reminded
                and remind
                and round(watch.temperature - indoor, 2) >= self.cooled_by
            ):
                # Einmal je Öffnen, sobald der Raum um cooled_by kälter ist als beim Öffnen
                if checked is None:
                    checked = self.check_conditions()
                met, conditions = checked
                if met:
                    watch.cooled_reminded = True
                    why = self._cooled_reason(watch.temperature, indoor, conditions)
                    self._remind(watch, REASON_COOLED, now, why)
            if not active or watch.due is None or watch.due > now:
                continue
            if quiet_until is not None:
                watch.quiet_held = True
                continue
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
                watch.quiet_held = False
        open_windows = [w for w in self.windows.values() if w.is_open]
        self._check_co2_high(co2, remind, bool(open_windows))
        upcoming = [
            planned for w in open_windows if (planned := self._planned(w, now)) and planned > now
        ]
        upcoming.extend(rain_waits)
        if quiet_until is not None and (open_windows or self.co2_high is not None):
            # z. B. Regen oder hohes CO₂, das in der Ruhezeit begann
            upcoming.append(quiet_until)
        if upcoming:
            self._unsub_timer = async_track_point_in_time(
                self.hass, self._async_check, min(upcoming)
            )
        self._async_save_changes()
        self._notify(self._reminder_context or cause)

    def _rain_shield(self, watch: WindowWatch) -> tuple[int, int] | None:
        """Schützt der Rollladen das Fenster vor Regen? (Position, Lüftungsposition) oder None.

        Nur bei gekipptem Fenster und wenn alle Rollläden, die CoverManager für es steuert,
        höchstens auf ihrer Lüftungsposition stehen (Abweichung COVER_TOLERANCE). Ohne
        Positionswert kein Schutz. Bei mehreren Rollläden zählt der höchste.
        """
        shields = self.shields.get(watch.entity_id)
        if watch.level is not WindowLevel.TILTED or not shields:
            return None
        highest: tuple[int, int] | None = None
        for cover, limit in shields:
            position = cover_position(self.hass, cover)
            if position is None or position > limit + COVER_TOLERANCE:
                return None
            if highest is None or position > highest[0]:
                highest = (position, limit)
        return highest

    def _check_co2_high(self, co2: float | None, remind: bool, any_open: bool) -> None:
        """Lüften vorschlagen: CO₂ über dem oberen Wert und alle Fenster zu, einmal je Anstieg.

        Erneut erst, wenn CO₂ um CO2_HYSTERESIS unter den oberen Wert gefallen ist; dann
        verschwindet auch die Benachrichtigung in HA.
        """
        if self.co2_high is None or co2 is None:
            return
        if co2 < self.co2_high - CO2_HYSTERESIS:
            if self.co2_suggested:
                self.co2_suggested = False
                persistent_notification.async_dismiss(
                    self.hass, self._notification_id(CO2_NOTIFICATION)
                )
        elif co2 > self.co2_high and remind and not any_open and not self.co2_suggested:
            self.co2_suggested = True
            ppm = self._ppm(co2)
            why = self._text("reason_co2_high", threshold=self.co2_high, co2=ppm)
            self._announce(
                self._notification_id(CO2_NOTIFICATION),
                self._text("co2_high", co2=ppm),
                {
                    "window": None,
                    "window_name": None,
                    "state": None,
                    "minutes": None,
                    "reason": REASON_CO2_HIGH,
                    "reason_text": why,
                    "count": None,
                    "temperature_start": None,
                    "temperature_change": None,
                    "co2": round(co2),
                },
            )

    @callback
    def _async_check_entities(self) -> None:
        """Reparaturhinweis, wenn eine eingetragene Entität des Raums fehlt (auch der Besitzer)."""
        missing = missing_entities(
            self.hass,
            [*self.windows, self.room_temperature, self.heating, self.co2_sensor, *self.owners],
        )
        if missing != self._missing:
            self._missing = missing
            async_update_missing_issue(
                self.hass, self.issue_id, ROOM_ISSUE, missing, {"room": self.name}
            )

    def diagnostics(self) -> dict[str, Any]:
        """Laufzeitstand für den Diagnose-Download."""
        met, conditions = self.check_conditions()
        hass = self.hass
        entities = [
            *self.windows,
            self.room_temperature,
            self.heating,
            self.co2_sensor,
            *self.owners,
            self.outdoor_temperature,
            self.rain_sensor,
        ]
        return {
            "group": self.group_entry_id,
            "owners": self.owners,
            "levels": self.levels,
            "notify_targets": {level: self.notify_targets(level) for level in LEVELS},
            "enabled": self.enabled,
            "active": self.active,
            "effective_settings": {
                "open_minutes": _minutes(self.durations[WindowLevel.OPEN]),
                "tilted_minutes": _minutes(self.durations[WindowLevel.TILTED]),
                "repeat_minutes": _minutes(self.repeat),
                "cond_colder": self.cond_colder,
                "colder_margin": self.colder_margin,
                "cond_below": self.cond_below,
                "outdoor_threshold": self.outdoor_threshold,
                "cond_heating": self.cond_heating,
                "cooled_by": self.cooled_by,
                "cond_rain": self.cond_rain,
                "rain_delay_minutes": _minutes(self.rain_delay),
                "quiet": [t.strftime("%H:%M") for t in self.quiet] if self.quiet else None,
                "quiet_rain": self.quiet_rain,
                "co2_low": self.co2_low,
                "co2_high": self.co2_high,
            },
            "entity_states": {
                entity_id: state.state if (state := hass.states.get(entity_id)) else None
                for entity_id in entities
                if entity_id
            },
            "missing_entities": self._missing,
            "conditions_met": met,
            "conditions": conditions,
            "quiet_until": _iso(self.quiet_until(dt_util.now())),
            "next_reminder": _iso(self.next_reminder),
            "co2": read_number(hass, self.co2_sensor),
            "co2_suggested": self.co2_suggested,
            "covers": self.shields,
            "windows": {
                w.entity_id: {
                    "name": self.window_name(w.entity_id),
                    "level": w.level.name.lower(),
                    "since": _iso(w.since),
                    "due": _iso(w.due),
                    "reminders": w.reminders,
                    "reminded_at": _iso(w.reminded_at),
                    "rain_reminded": w.rain_reminded,
                    "rain_hinted": w.rain_hinted,
                    "rain_shield": self._rain_shield(w),
                    "quiet_held": w.quiet_held,
                    "co2_armed": w.co2_armed,
                    "co2_reminded": w.co2_reminded,
                    "temperature": w.temperature,
                    "cooled_reminded": w.cooled_reminded,
                    "lost": w.lost,
                    "reason": w.reason,
                }
                for w in self.windows.values()
            },
        }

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
        if self.quiet is not None and (watch.quiet_held or self.quiet_until(due)):
            # Fällig in der Ruhezeit oder in ihr wegen der Bedingungen zurückgehalten
            parts.append(
                self._text(
                    "reason_quiet",
                    time=dt_util.as_local(due).strftime("%H:%M"),
                    start=self.quiet[0].strftime("%H:%M"),
                    end=self.quiet[1].strftime("%H:%M"),
                )
            )
        elif now - due >= timedelta(minutes=1):
            parts.append(
                self._text("reason_waited", time=dt_util.as_local(due).strftime("%H:%M"))
            )
        parts.append(", ".join(conditions) if conditions else self._text("cond_none"))
        return "; ".join(parts)

    def _cooled_reason(self, start: float, indoor: float, conditions: list[str]) -> str:
        """Grund einer Erinnerung „abgekühlt“: Abfall, Temperaturen, Grenze, übrige Bedingungen."""
        parts = [
            self._text(
                "reason_cooled",
                difference=self._degrees(start - indoor, difference=True),
                start=self._degrees(start),
                indoor=self._degrees(indoor),
                threshold=self._degrees(self.cooled_by or 0, difference=True),
            )
        ]
        parts.append(", ".join(conditions) if conditions else self._text("cond_none"))
        return "; ".join(parts)

    def _co2_reason(self, co2: float, conditions: list[str]) -> str:
        """Grund einer CO₂-Erinnerung: Grenze, Wert und die übrigen Bedingungen."""
        parts = [self._text("reason_co2_low", threshold=self.co2_low, co2=self._ppm(co2))]
        parts.append(", ".join(conditions) if conditions else self._text("cond_none"))
        return "; ".join(parts)

    def _remind(
        self,
        watch: WindowWatch,
        reason: str,
        now: datetime,
        why: str,
        co2: float | None = None,
        cover: int | None = None,
    ) -> None:
        """Erinnerung an ein offenes Fenster; why: Grund als Text, co2: Wert bei REASON_CO2_LOW,
        cover: Position des Rollladens bei REASON_RAIN_COVERED."""
        window_name = self.window_name(watch.entity_id)
        minutes = _minutes(now - watch.since) if watch.since else 0
        level_key = _level_key(watch.level)
        level_text = self._text(f"state_{level_key}")
        indoor = read_temperature(self.hass, self.room_temperature)
        start = watch.temperature
        if reason != REASON_COOLED and (change := self._change_text(start, indoor)):
            # Eigener Satz am Ende; beim Abkühlen steht die Änderung schon im Grund
            why = f"{why}. {change}"
        watch.reason = why
        event: dict[str, Any] = {
            "window": watch.entity_id,
            "window_name": window_name,
            "state": level_key,
            "minutes": minutes,
            "reason": reason,
            "reason_text": why,
            "count": watch.reminders,
            # In der Einheit von HA; Änderung negativ = kälter als beim Öffnen
            "temperature_start": None if start is None else self._value(start),
            "temperature_change": (
                None
                if start is None or indoor is None
                else self._value(indoor - start, difference=True)
            ),
        }
        if reason == REASON_RAIN:
            message = self._text("rain", window=window_name, state=level_text)
        elif cover is not None:
            message = self._text("rain_covered", window=window_name, position=cover)
            event["cover_position"] = cover
        elif co2 is not None:
            message = self._text(
                "co2_low", window=window_name, state=level_text, co2=self._ppm(co2)
            )
            event["co2"] = round(co2)
        elif reason == REASON_COOLED:
            message = self._text(
                "cooled", window=window_name, minutes=minutes, state=level_text
            )
        else:
            message = self._text(
                "timer", window=window_name, minutes=minutes, state=level_text
            )
        self._announce(self._notification_id(watch.entity_id), message, event, start)

    def _announce(
        self,
        notification_id: str,
        message: str,
        event: dict[str, Any],
        start: float | None = None,
    ) -> None:
        """Ereignis auslösen und Nachrichten verschicken (Temperaturen hängen am Text; start:
        Raumtemperatur beim Öffnen, dann auch der Unterschied seitdem).

        Ereignis, Nachricht an die Handys und der neue Stand der Entitäten tragen denselben
        Context, eigens für die Erinnerungen dieser Prüfung. Sein Elternteil ist der Anlass der
        Prüfung (z. B. der Regen). Das Logbuch beschreibt das Ereignis (logbook.py) und zeigt
        so bei diesen Einträgen den Grund. Die Wichtigkeit folgt aus der Art (self.levels).
        """
        if self._reminder_context is None:
            self._reminder_context = Context(
                parent_id=self._cause.id if self._cause is not None else None
            )
        context = self._reminder_context
        if details := self._temperature_text(start):
            message = f"{message} {details}"
        title = self._text("title", room=self.name)
        level = event["level"] = self.levels[event["reason"]]
        targets = self.notify_targets(level)
        LOGGER.info(
            "%s: Erinnerung (%s, %s) an %s – %s Grund: %s",
            self.name,
            event["reason"],
            level,
            ", ".join(targets) or "-",
            message,
            event["reason_text"],
        )
        self.hass.bus.async_fire(
            EVENT_REMINDER,
            {"entry_id": self.entry.entry_id, "room": self.name, **event},
            context=context,
        )
        if self.settings[CONF_PERSISTENT]:
            persistent_notification.async_create(self.hass, message, title, notification_id)
        if targets:
            self.entry.async_create_background_task(
                self.hass,
                self._async_send(targets, title, message, context, level),
                f"{DOMAIN} {self.name} notify",
            )

    def notify_targets(self, level: str) -> list[str]:
        """Empfänger einer Nachricht der Wichtigkeit level.

        Ohne Besitzer alle aus „Benachrichtigen“ und, außer bei Hinweisen, die Durchsagen. Mit
        Besitzern nur ihre Geräte (_owner_targets), kritische Nachrichten zusätzlich an alle.
        Findet sich bei keinem Besitzer ein Gerät, wie ohne Besitzer, damit die Erinnerung nicht
        verloren geht.
        """
        everyone = list(self.settings[CONF_NOTIFY_ENTITIES])
        if level != LEVEL_HINT:
            everyone += self.settings[CONF_ANNOUNCE_ENTITIES]
        owned = self._owner_targets()
        if owned and level != LEVEL_CRITICAL:
            return owned
        return list(dict.fromkeys([*owned, *everyone]))

    def _owner_targets(self) -> list[str]:
        """Geräte der Besitzer, je Person: die davon, die unter „Benachrichtigen“ stehen, steht
        keins dort, alle ihre. Leer ohne Besitzer oder wenn sich keins findet (Person gelöscht
        oder ohne Gerät mit Benachrichtigung)."""
        targets = list(self.settings[CONF_NOTIFY_ENTITIES])
        found: list[str] = []
        for owner in self.owners:
            own = person_notify_entities(self.hass, owner)
            if own and owner in self._owners_lost:
                self._owners_lost.discard(owner)
                LOGGER.info("%s: Geräte von %s wieder gefunden", self.name, owner)
            elif not own and owner not in self._owners_lost:
                self._owners_lost.add(owner)
                LOGGER.warning(
                    "%s: kein Gerät mit Benachrichtigung von %s gefunden", self.name, owner
                )
            for target in [target for target in targets if target in own] or own:
                if target not in found:
                    found.append(target)
        return found

    async def _async_send(
        self, targets: list[str], title: str, message: str, context: Context, level: str
    ) -> None:
        """Nachricht verschicken: Handy-Apps über ihren Dienst mit der Dringlichkeit der
        Wichtigkeit (PUSH_DATA), alle anderen zusammen über notify.send_message."""
        calls: list[tuple[str, dict[str, Any], str]] = []
        plain: list[str] = []
        for target in targets:
            if service := mobile_app_service(self.hass, target):
                data = {"message": message, "title": title, "data": deepcopy(PUSH_DATA[level])}
                calls.append((service, data, target))
            else:
                plain.append(target)
        if plain:
            data = {ATTR_ENTITY_ID: plain, "message": message, "title": title}
            calls.insert(0, ("send_message", data, ", ".join(plain)))
        for service, data, label in calls:
            try:
                await self.hass.services.async_call(
                    "notify", service, data, blocking=True, context=context
                )
            except (HomeAssistantError, vol.Invalid) as err:
                LOGGER.warning("%s: Nachricht an %s nicht gesendet: %s", self.name, label, err)

    def _notification_id(self, key: str) -> str:
        """Benachrichtigung in HA: je Fenster (Entitäts-ID) und eine zum Lüften."""
        return f"{DOMAIN}_{self.entry.entry_id}_{key}"

    def _text(self, key: str, **values: Any) -> str:
        """Übersetzter Text (Sprache von HA, sonst Englisch) mit Platzhaltern."""
        template = self._texts.get(f"component.{DOMAIN}.notification.{key}", key)
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            return template

    def _temperature_text(self, start: float | None = None) -> str:
        """Temperaturen für das Ende der Nachricht; mit start (Raumtemperatur beim Öffnen) auch
        der Unterschied seitdem, dann auch ohne Außentemperatur."""
        outdoor = read_temperature(self.hass, self.outdoor_temperature)
        indoor = read_temperature(self.hass, self.room_temperature)
        if indoor is not None and start is not None:
            change = round(indoor - start, 1)
            text = self._text(
                f"indoor_{_change_kind(change)}",
                indoor=self._degrees(indoor),
                difference=self._degrees(abs(change), difference=True),
            )
            if outdoor is None:
                return self._text("temperature_indoor", indoor=text)
            return self._text("temperatures", outdoor=self._degrees(outdoor), indoor=text)
        if outdoor is None:
            return ""
        if indoor is None:
            return self._text("temperature_outdoor", outdoor=self._degrees(outdoor))
        return self._text(
            "temperatures", outdoor=self._degrees(outdoor), indoor=self._degrees(indoor)
        )

    def _change_text(self, start: float | None, indoor: float | None) -> str:
        """Satz für den Grund: Raumtemperatur jetzt gegenüber dem Öffnen; leer ohne beide Werte."""
        if start is None or indoor is None:
            return ""
        change = round(indoor - start, 1)
        return self._text(
            f"reason_{_change_kind(change)}",
            difference=self._degrees(abs(change), difference=True),
            start=self._degrees(start),
            indoor=self._degrees(indoor),
        )

    def _ppm(self, value: float) -> str:
        return f"{value:.0f}"

    def _value(self, celsius: float, *, difference: bool = False) -> float:
        """Temperatur in °C (difference: Abstand) in der Einheit von HA, auf 0,1 gerundet."""
        unit = self.hass.config.units.temperature_unit
        value = TemperatureConverter.convert(celsius, UnitOfTemperature.CELSIUS, unit)
        if difference:  # Abstand: ohne Nullpunkt, z. B. 1 °C = 1,8 °F
            value -= TemperatureConverter.convert(0, UnitOfTemperature.CELSIUS, unit)
        return round(value, 1)

    def _degrees(self, celsius: float, *, difference: bool = False) -> str:
        """Temperatur in °C (difference: Abstand) als Text in der Einheit von HA."""
        unit = self.hass.config.units.temperature_unit
        text = f"{self._value(celsius, difference=difference):.1f}"
        if self.hass.config.language.startswith("de"):
            text = text.replace(".", ",")
        return f"{text} {unit}"

    # ------------------------------------------------------------------
    # Hilfsfunktionen
    # ------------------------------------------------------------------

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    @callback
    def _notify(self, context: Context | None = None) -> None:
        """Eigene Entitäten und die der Gruppe aktualisieren; context: Anlass der Änderung."""
        for update_callback in list(self._listeners):
            update_callback(context)
        if self.group_entry_id is not None:
            async_dispatcher_send(self.hass, SIGNAL_ROOM_UPDATED, self.entry.entry_id, context)
