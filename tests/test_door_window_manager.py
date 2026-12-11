"""Tests für DoorWindowManager: Config-Flow, Timer, Bedingungen und Erinnerungen."""

from copy import deepcopy
from datetime import datetime, time, timedelta
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_NAME,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STARTED,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import Context, CoreState, HomeAssistant, ServiceCall, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
    mock_restore_cache,
)

from custom_components.door_window_manager import config_flow, diagnostics, logbook
from custom_components.door_window_manager.const import (
    CONF_ANNOUNCE_ENTITIES,
    CONF_CO2,
    CONF_CO2_HIGH,
    CONF_CO2_LOW,
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_COND_CO2_HIGH,
    CONF_COND_CO2_LOW,
    CONF_COND_COOLED,
    CONF_COOLED_BY,
    CONF_COND_COLDER,
    CONF_COND_HEATING,
    CONF_COND_QUIET,
    CONF_COND_RAIN,
    CONF_ENTRY_TYPE,
    CONF_HEATING,
    CONF_LEVELS,
    CONF_MEMBERS,
    CONF_NOTIFY_ENTITIES,
    CONF_OPEN_MINUTES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_OUTDOOR_THRESHOLD,
    CONF_OWNER,
    CONF_PERSISTENT,
    CONF_QUIET_END,
    CONF_QUIET_RAIN,
    CONF_RAIN_DELAY,
    CONF_QUIET_START,
    CONF_RAIN_SENSOR,
    CONF_REPEAT_MINUTES,
    CONF_ROOM_TEMPERATURE,
    CONF_TILTED_MINUTES,
    CONF_WINDOW_NAMES,
    CONF_WINDOWS,
    DEFAULT_ROOM,
    DEFAULT_SETTINGS,
    DOMAIN,
    ENTRY_TYPE_GROUP,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_SETTINGS,
    EVENT_REMINDER,
    GROUP_KEYS,
    LEVEL_CRITICAL,
    LEVEL_HINT,
    LEVEL_WARNING,
    LEVELS,
    REASON_CO2_HIGH,
    REASON_COOLED,
    REASON_CO2_LOW,
    REASON_LEVELS,
    REASON_RAIN,
    REASON_RAIN_COVERED,
    REASON_TIMER,
    SETTINGS_TITLE,
    SETTINGS_TITLE_OLD,
    SETTINGS_UNIQUE_ID,
)
from custom_components.door_window_manager.room import (
    DATA_SNAPSHOTS,
    WindowLevel,
    window_level,
)
from custom_components.door_window_manager.settings import (
    DATA_GROUP_ENABLED,
    cover_manager_shields,
    cover_position,
    heating_active,
    mobile_app_service,
    is_raining,
    read_number,
    read_temperature,
    reason_levels,
    room_owners,
)

WINDOW = "sensor.fenster_bad"  # closed / tilted / open
DOOR = "binary_sensor.balkontuer"  # on = offen
OUTDOOR = "sensor.aussen"
INDOOR = "sensor.bad_temperatur"
RAIN = "binary_sensor.regen"
HEATING = "climate.bad"
PHONE = "notify.handy"
CO2 = "sensor.bad_co2"

REMINDER = "binary_sensor.bad_reminder"
NEXT = "sensor.bad_next_reminder"
MONITORING = "switch.bad_monitoring"

GROUP_REMINDER = "binary_sensor.obergeschoss_reminder"
GROUP_NEXT = "sensor.obergeschoss_next_reminder"
GROUP_MONITORING = "switch.obergeschoss_monitoring"

START = datetime(2026, 12, 8, 8, 0, tzinfo=dt_util.UTC)

# Satz am Ende des Grunds: Raumtemperatur wie beim Öffnen (21 °C)
SAME = ". Inside as warm as when opened (21.0 °C)"


@pytest.fixture(autouse=True)
def _start_time(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(START)


@pytest.fixture
def notify_calls(hass: HomeAssistant):
    """Aufrufe von notify.send_message aufzeichnen."""
    return async_mock_service(hass, "notify", "send_message")


def _states(hass: HomeAssistant, window: str = "closed", outdoor: str = "5", indoor: str = "21") -> None:
    hass.states.async_set(WINDOW, window, {"friendly_name": "Fenster Bad"})
    hass.states.async_set(DOOR, "off", {"friendly_name": "Balkontür"})
    hass.states.async_set(OUTDOOR, outdoor)
    hass.states.async_set(INDOOR, indoor)
    hass.states.async_set(RAIN, "off")


def _settings(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=SETTINGS_TITLE,
        unique_id=SETTINGS_UNIQUE_ID,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_SETTINGS},
        options={
            CONF_OUTDOOR_TEMPERATURE: OUTDOOR,
            CONF_RAIN_SENSOR: RAIN,
            CONF_NOTIFY_ENTITIES: [PHONE],
            CONF_PERSISTENT: False,
            **options,
        },
    )
    entry.add_to_hass(hass)
    return entry


def _room(hass: HomeAssistant, name: str = "Bad", **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_NAME: name},
        options={**DEFAULT_ROOM, CONF_WINDOWS: [WINDOW], CONF_ROOM_TEMPERATURE: INDOOR, **options},
    )
    entry.add_to_hass(hass)
    return entry


def _group(
    hass: HomeAssistant, members: list, name: str = "Obergeschoss", **options
) -> MockConfigEntry:
    """Gruppe; members: Einträge oder Eintrags-IDs."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP, CONF_NAME: name},
        options={
            CONF_MEMBERS: [m if isinstance(m, str) else m.entry_id for m in members],
            **{key: DEFAULT_ROOM[key] for key in GROUP_KEYS},
            **options,
        },
    )
    entry.add_to_hass(hass)
    return entry


def _linked_group(hass: HomeAssistant, entry: MockConfigEntry) -> str | None:
    """Eintrags-ID des Geräts, über das das Gerät des Eintrags verbunden ist."""
    registry = dr.async_get(hass)
    (device,) = dr.async_entries_for_config_entry(registry, entry.entry_id)
    if device.via_device_id is None:
        return None
    (identifier,) = registry.async_get(device.via_device_id).identifiers
    return identifier[1]


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Integration mit allen eingetragenen Einträgen laden."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _set(hass: HomeAssistant, entity_id: str, state: str, **attributes) -> None:
    old = hass.states.get(entity_id)
    attrs = {**(old.attributes if old else {}), **attributes}
    hass.states.async_set(entity_id, state, attrs)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


# ----------------------------------------------------------------------
# Timer und Erinnerungen
# ----------------------------------------------------------------------


async def test_reminder_tilted_with_repeat(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Gekippt: Erinnerung nach 30 min, dann alle 15 min, bis das Fenster zu ist."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass))
    events = async_capture_events(hass, EVENT_REMINDER)
    assert hass.states.get(REMINDER).state == "off"
    assert hass.states.get(NEXT).state == "unknown"
    assert hass.states.get(MONITORING).state == "on"

    assert hass.states.get(NEXT).attributes["open_windows"] == {}
    await _set(hass, WINDOW, "tilted")
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=30)
    info = hass.states.get(NEXT).attributes["open_windows"][WINDOW]
    assert info["state"] == "tilted"
    assert dt_util.parse_datetime(info["since"]) == START
    assert dt_util.parse_datetime(info["due"]) == START + timedelta(minutes=30)
    assert info["reminders"] == 0

    await _advance(hass, freezer, 29)
    assert not notify_calls

    await _advance(hass, freezer, 1)
    assert len(notify_calls) == 1
    assert notify_calls[0].data == {
        "entity_id": [PHONE],
        "title": "Bad",
        "message": (
            "Fenster Bad has been tilted for 30 min. Outside 5.0 °C, inside 21.0 °C, "
            "as warm as when opened."
        ),
    }
    assert hass.states.get(REMINDER).state == "on"
    assert hass.states.get(REMINDER).attributes["windows"] == [WINDOW]
    assert events[0].data == {
        "entry_id": events[0].data["entry_id"],
        "room": "Bad",
        "window": WINDOW,
        "window_name": "Fenster Bad",
        "state": "tilted",
        "minutes": 30,
        "reason": REASON_TIMER,
        "level": LEVEL_WARNING,
        "reason_text": "tilted for more than 30 min; no conditions" + SAME,
        "count": 1,
        "temperature_start": 21.0,
        "temperature_change": 0.0,
    }
    assert hass.states.get(REMINDER).attributes["reasons"] == {
        WINDOW: "tilted for more than 30 min; no conditions" + SAME
    }
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=45)
    info = hass.states.get(NEXT).attributes["open_windows"][WINDOW]
    assert (dt_util.parse_datetime(info["due"]), info["reminders"]) == (
        START + timedelta(minutes=45),
        1,
    )

    # Ganz öffnen nach der ersten Erinnerung: die Wiederholung bleibt bei 45 min
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 15)
    assert len(notify_calls) == 2
    assert events[1].data["count"] == 2
    assert events[1].data["state"] == "open"
    assert events[1].data["reason_text"] == (
        "reminder 2, repeated every 15 min; no conditions" + SAME
    )

    await _set(hass, WINDOW, "closed")
    assert hass.states.get(REMINDER).state == "off"
    assert hass.states.get(REMINDER).attributes["reasons"] == {}
    assert hass.states.get(NEXT).state == "unknown"
    assert hass.states.get(NEXT).attributes["open_windows"] == {}
    await _advance(hass, freezer, 60)
    assert len(notify_calls) == 2


async def test_tilted_then_open_uses_open_limit(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Erst gekippt, dann offen: die Frist für „offen“ zählt ab dem Öffnen."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass))

    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 5)
    await _set(hass, WINDOW, "open")
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=10)

    await _advance(hass, freezer, 4)
    assert not notify_calls
    await _advance(hass, freezer, 1)
    assert len(notify_calls) == 1
    assert "has been open for 10 min" in notify_calls[0].data["message"]


async def test_door_binary_sensor_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Binärsensor „on“ = offen; ohne Wiederholung genau eine Erinnerung."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_WINDOWS: [WINDOW, DOOR], CONF_REPEAT_MINUTES: 0}))

    await _set(hass, DOOR, "on")
    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"].startswith("Balkontür has been open for 10 min.")
    assert hass.states.get(NEXT).state == "unknown"

    await _advance(hass, freezer, 120)
    assert len(notify_calls) == 1


async def test_window_open_at_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Beim Laden schon offen: Frist ab der letzten Änderung des Sensors."""
    _states(hass, window="open")
    _settings(hass)
    await _advance(hass, freezer, 3)
    await _start(hass, _room(hass))
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=10)

    await _advance(hass, freezer, 7)
    assert len(notify_calls) == 1


async def test_window_without_value_keeps_timer(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Sensor ohne Wert: letzte Stellung bleibt, Ausfall und Rückkehr je einmal im Log."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass))
    caplog.set_level(logging.INFO)

    await _set(hass, WINDOW, "open")
    await _set(hass, WINDOW, "unavailable")
    await _set(hass, WINDOW, "unknown")
    assert caplog.text.count("ohne Wert") == 1

    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 1

    await _set(hass, WINDOW, "open")
    assert caplog.text.count("meldet wieder") == 1


# ----------------------------------------------------------------------
# Bedingungen
# ----------------------------------------------------------------------


async def test_colder_waits_until_met(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Außen nicht kälter: Erinnerung erst, wenn es draußen kälter wird; Grund mit Werten."""
    caplog.set_level(logging.INFO)
    _states(hass, outdoor="22", indoor="21")
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_COND_COLDER: True, CONF_COLDER_MARGIN: 1.0}))

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert not notify_calls
    assert hass.states.get(NEXT).state == "unknown"  # überfällig, wartet auf Bedingung

    await _set(hass, OUTDOOR, "20.5")  # nur 0,5 °C kälter
    assert not notify_calls

    await _advance(hass, freezer, 5)
    await _set(hass, OUTDOOR, "20")
    assert len(notify_calls) == 1
    assert "has been open for 15 min" in notify_calls[0].data["message"]
    due = dt_util.as_local(START + timedelta(minutes=10)).strftime("%H:%M")
    reason = (
        f"open for more than 10 min; due since {due}, conditions met only now; "
        "colder outside than inside (outside 20.0 °C, inside 21.0 °C, at least 1.0 °C apart)" + SAME
    )
    assert hass.states.get(REMINDER).attributes["reasons"] == {WINDOW: reason}
    assert f"Grund: {reason}" in caplog.text


async def test_condition_without_value_counts_as_met(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    _states(hass, outdoor="unavailable")
    _settings(hass)
    await _start(
        hass,
        _room(
            hass,
            **{
                CONF_COND_COLDER: True,
                CONF_COND_BELOW: True,
                CONF_HEATING: HEATING,  # ohne Zustand
                CONF_COND_HEATING: True,
            },
        ),
    )

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert notify_calls[0].data["message"] == (
        "Fenster Bad has been open for 10 min. Inside 21.0 °C, as warm as when opened."
    )
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "open for more than 10 min; colder outside than inside: no value, counts as met, "
        "outside below 12.0 °C: no value, counts as met, heating: no value, counts as met"
        + SAME
    )


async def test_below_threshold(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    _states(hass, outdoor="14")
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_COND_BELOW: True, CONF_OUTDOOR_THRESHOLD: 12.0}))

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert not notify_calls

    await _set(hass, OUTDOOR, "11.5")
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "open for more than 10 min; outside below 12.0 °C (11.5 °C)" + SAME
    )


async def test_heating(hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls) -> None:
    _states(hass)
    hass.states.async_set(HEATING, "heat", {"hvac_action": "idle", "current_temperature": 21})
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_HEATING: HEATING, CONF_COND_HEATING: True}))

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert not notify_calls

    await _set(hass, HEATING, "heat", hvac_action="heating")
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "open for more than 10 min; heating is on" + SAME
    )


async def test_rain_reminds_immediately(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Regen erinnert sofort, unabhängig von Timer und Bedingungen; jeder neue Regen wieder."""
    _states(hass, outdoor="25")
    _settings(hass)
    room = _room(hass, **{CONF_COND_RAIN: True, CONF_COND_BELOW: True, CONF_RAIN_DELAY: 0})
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, WINDOW, "tilted")
    await _set(hass, RAIN, "on")
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"] == (
        "It is raining and Fenster Bad is tilted. Outside 25.0 °C, inside 21.0 °C, "
        "as warm as when opened."
    )
    assert events[0].data["reason"] == REASON_RAIN
    assert events[0].data["reason_text"] == (
        "it is raining, regardless of timer and conditions" + SAME
    )
    assert hass.states.get(REMINDER).state == "on"

    await _advance(hass, freezer, 1)
    assert len(notify_calls) == 1  # gleicher Regen: keine weitere

    await _set(hass, RAIN, "off")
    await _set(hass, RAIN, "on")
    assert len(notify_calls) == 2

    # Öffnen bei Regen erinnert ebenfalls sofort
    await _set(hass, WINDOW, "closed")
    await _set(hass, WINDOW, "open")
    assert len(notify_calls) == 3


def _quiet(start: str, end: str) -> dict:
    return {CONF_COND_QUIET: True, CONF_QUIET_START: start, CONF_QUIET_END: end}


async def test_quiet_time_overnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Ruhezeit über Mitternacht: keine Erinnerung, auch nicht bei Regen; ihr Ende holt es nach.

    Die Tests laufen in US/Pacific: START ist dort 00:00.
    """
    _states(hass)
    _settings(hass)
    room = _room(
        hass, **{CONF_COND_RAIN: True, CONF_COND_COLDER: True}, **_quiet("22:00:00", "06:00:00")
    )
    await _start(hass, room)
    end = START + timedelta(hours=6)  # 06:00 Ortszeit
    assert room.runtime_data.quiet_until(START - timedelta(hours=1)) == end  # 23:00 am Vortag
    assert room.runtime_data.quiet_until(START - timedelta(hours=3)) is None  # 21:00

    await _set(hass, WINDOW, "tilted")  # fällig 00:30, in der Ruhezeit
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == end
    window = hass.states.get(NEXT).attributes["open_windows"][WINDOW]
    assert dt_util.parse_datetime(window["due"]) == end
    assert window["quiet"] is True

    await _advance(hass, freezer, 31)
    await _set(hass, RAIN, "on")
    assert notify_calls == []
    assert hass.states.get(REMINDER).state == "off"
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == end

    # 06:00: Regen und Timer, der Grund nennt die Ruhezeit
    await _advance(hass, freezer, 329)
    assert len(notify_calls) == 2
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "tilted for more than 30 min; due since 00:30, quiet time 22:00–06:00; "
        "colder outside than inside (outside 5.0 °C, inside 21.0 °C, at least 1.0 °C apart)" + SAME
    )
    window = hass.states.get(NEXT).attributes["open_windows"][WINDOW]
    assert window["quiet"] is False
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == end + timedelta(minutes=15)

    # Außerhalb der Ruhezeit wie gewohnt
    await _advance(hass, freezer, 15)
    assert len(notify_calls) == 3
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW].startswith(
        "reminder 2, repeated every 15 min; colder"
    )


async def test_quiet_time_rain_override(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """„Regen auch in der Ruhezeit“: Regen erinnert sofort, der Timer wartet weiter."""
    _states(hass)
    _settings(hass)
    room = _room(
        hass,
        **{CONF_COND_RAIN: True, CONF_QUIET_RAIN: True, CONF_RAIN_DELAY: 0},
        **_quiet("22:00:00", "06:00:00"),
    )
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, WINDOW, "tilted")
    await _set(hass, RAIN, "on")  # 00:00, in der Ruhezeit
    assert len(notify_calls) == 1
    assert events[0].data["reason"] == REASON_RAIN
    assert events[0].data["reason_text"] == (
        "it is raining, regardless of timer, conditions and quiet time" + SAME
    )

    await _advance(hass, freezer, 31)  # Timer 00:30 fällt in die Ruhezeit
    assert len(notify_calls) == 1
    await _advance(hass, freezer, 329)  # 06:00: Timer kommt, Regen nicht noch einmal
    assert len(notify_calls) == 2
    assert events[1].data["reason"] == REASON_TIMER


async def test_quiet_time_daytime(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Ruhezeit am Tag (Beginn vor Ende); davor und danach wird normal erinnert."""
    _states(hass)
    _settings(hass)
    room = _room(hass, **_quiet("00:10:00", "00:20:00"))
    await _start(hass, room)
    assert room.runtime_data.quiet == (time(0, 10), time(0, 20))

    await _set(hass, WINDOW, "open")  # fällig 00:10 = Beginn der Ruhezeit
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=20)
    await _advance(hass, freezer, 10)
    assert notify_calls == []
    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "open for more than 10 min; due since 00:10, quiet time 00:10–00:20; no conditions"
        + SAME
    )


async def test_quiet_time_invalid(hass: HomeAssistant) -> None:
    """Beginn = Ende oder unlesbare Zeit (nur von Hand möglich): keine Ruhezeit."""
    _states(hass)
    _settings(hass)
    same = _room(hass, **_quiet("22:00:00", "22:00:00"))
    broken = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]}, **_quiet("spät", "06:00:00"))
    await _start(hass, same)
    assert same.runtime_data.quiet is None
    assert broken.runtime_data.quiet is None
    assert same.runtime_data.quiet_until(dt_util.now()) is None


# ----------------------------------------------------------------------
# CO₂
# ----------------------------------------------------------------------


async def test_rain_waits_after_opening(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Regnet es schon beim Öffnen, erst nach der Wartezeit erinnern (wer bei Regen öffnet,
    weiß es); geht das Fenster vorher zu, gar nicht. Später beginnender Regen erinnert sofort."""
    _states(hass)
    hass.states.async_set(RAIN, "on")
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_COND_RAIN: True}))  # Voreinstellung 5 min
    events = async_capture_events(hass, EVENT_REMINDER)

    # Kurz gelüftet: keine Nachricht
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 4)
    await _set(hass, WINDOW, "closed")
    await _advance(hass, freezer, 10)
    assert not notify_calls

    # Länger offen: nach 5 min
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 4)
    assert not notify_calls
    await _advance(hass, freezer, 1)
    assert [(e.data["reason"], e.data["minutes"]) for e in events] == [(REASON_RAIN, 5)]

    # Neuer Regen, lange nach dem Öffnen: sofort
    await _set(hass, RAIN, "off")
    await _advance(hass, freezer, 1)
    await _set(hass, RAIN, "on")
    assert [(e.data["reason"], e.data["minutes"]) for e in events] == [
        (REASON_RAIN, 5),
        (REASON_RAIN, 6),
    ]


async def test_temperature_change_in_messages(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Die Raumtemperatur beim Öffnen wird gemerkt (ohne Wert: der erste danach); jede Nachricht
    nennt den Unterschied seitdem, auch ohne Außentemperatur. Der Grund nennt ihn als eigenen
    Satz am Ende."""
    hass.config.language = "de"
    _states(hass, indoor="unavailable")
    _settings(hass)
    await _start(hass, _room(hass))
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, WINDOW, "open")
    await _set(hass, INDOOR, "21.5")
    await _set(hass, INDOOR, "20")
    await _advance(hass, freezer, 10)
    assert notify_calls[0].data["message"] == (
        "Fenster Bad ist seit 10 min offen. Draußen 5,0 °C, drinnen 20,0 °C, 1,5 °C kälter als "
        "beim Öffnen."
    )
    assert (events[0].data["temperature_start"], events[0].data["temperature_change"]) == (
        21.5,
        -1.5,
    )
    assert events[0].data["reason_text"] == (
        "länger als 10 min offen; keine Bedingungen. Drinnen 1,5 °C kälter als beim Öffnen "
        "(21,5 °C → 20,0 °C)"
    )

    await _set(hass, OUTDOOR, "unavailable")
    await _set(hass, INDOOR, "22")
    await _advance(hass, freezer, 15)
    assert notify_calls[1].data["message"] == (
        "Fenster Bad ist seit 25 min offen. Drinnen 22,0 °C, 0,5 °C wärmer als beim Öffnen."
    )
    assert events[1].data["temperature_change"] == 0.5
    assert events[1].data["reason_text"] == (
        "2. Erinnerung, Wiederholung alle 15 min; keine Bedingungen. Drinnen 0,5 °C wärmer als "
        "beim Öffnen (21,5 °C → 22,0 °C)"
    )


async def test_cooled_reminds_once_per_opening(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Raum seit dem Öffnen um 2 °C abgekühlt: sofort erinnern, wenn die übrigen Bedingungen
    erfüllt sind; einmal je Öffnen. Die Temperatur beim Öffnen übersteht ein Neuladen."""
    _states(hass)
    hass.states.async_set(HEATING, "heat", {"hvac_action": "idle"})
    _settings(hass)
    room = _room(
        hass,
        **{
            CONF_COND_COOLED: True,
            CONF_HEATING: HEATING,
            CONF_COND_HEATING: True,
            CONF_OPEN_MINUTES: 60,
        },
    )
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, WINDOW, "open")
    await _set(hass, INDOOR, "19.5")
    await _advance(hass, freezer, 3)
    assert not notify_calls  # erst 1,5 °C
    await _set(hass, INDOOR, "19")
    assert not notify_calls  # die Heizung heizt nicht

    assert await hass.config_entries.async_reload(room.entry_id)
    await hass.async_block_till_done()
    assert room.runtime_data.windows[WINDOW].temperature == 21.0
    await _set(hass, HEATING, "heat", hvac_action="heating")
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"] == (
        "Fenster Bad has been open for 3 min, the room is cooling down. Outside 5.0 °C, "
        "inside 19.0 °C, 2.0 °C colder than when opened."
    )
    assert events[-1].data["reason"] == REASON_COOLED
    assert events[-1].data["level"] == LEVEL_WARNING
    assert events[-1].data["reason_text"] == (
        "cooled down by 2.0 °C since opening (21.0 °C → 19.0 °C, from 2.0 °C); heating is on"
    )
    assert hass.states.get(REMINDER).state == "on"

    # Nur einmal je Öffnen; neu geöffnet wieder
    await _set(hass, INDOOR, "18")
    assert len(notify_calls) == 1
    await _set(hass, WINDOW, "closed")
    await _set(hass, INDOOR, "21")
    await _set(hass, WINDOW, "open")
    await _set(hass, INDOOR, "19")
    assert len(notify_calls) == 2


async def test_cooled_in_group(hass: HomeAssistant) -> None:
    """Gruppe mit „Raum abgekühlt“: Räume ohne Raumtemperatur bekommen diese Nachricht nicht."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR], CONF_ROOM_TEMPERATURE: None})
    _group(hass, [bad, kueche], **{CONF_COND_COOLED: True, CONF_COOLED_BY: 1.5})
    await _start(hass, bad)
    assert (bad.runtime_data.cooled_by, kueche.runtime_data.cooled_by) == (1.5, None)


async def test_co2_low_reminds_once_per_opening(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """CO₂ fällt bei offenem Fenster unter den unteren Wert: sofort erinnern, einmal je Öffnen.

    War er beim Öffnen schon darunter, erst nach einem erneuten Anstieg. Der Timer läuft weiter.
    """
    _states(hass)
    hass.states.async_set(CO2, "800")
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_CO2: CO2, CONF_COND_CO2_LOW: True}))
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 3)
    await _set(hass, CO2, "unavailable")
    await _set(hass, CO2, "590")
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"] == (
        "Fenster Bad is open and CO₂ is down to 590 ppm: the air is fresh, the window can be "
        "closed. Outside 5.0 °C, inside 21.0 °C, as warm as when opened."
    )
    reason = "CO₂ below 600 ppm (590 ppm); no conditions" + SAME
    assert events[0].data == {
        "entry_id": events[0].data["entry_id"],
        "room": "Bad",
        "window": WINDOW,
        "window_name": "Fenster Bad",
        "state": "open",
        "minutes": 3,
        "reason": REASON_CO2_LOW,
        "level": LEVEL_HINT,
        "reason_text": reason,
        "count": 0,
        "temperature_start": 21.0,
        "temperature_change": 0.0,
        "co2": 590,
    }
    assert hass.states.get(REMINDER).state == "on"
    assert hass.states.get(REMINDER).attributes["reasons"] == {WINDOW: reason}

    # Nur einmal je Öffnen; der Timer erinnert unabhängig davon
    await _set(hass, CO2, "650")
    await _set(hass, CO2, "580")
    assert len(notify_calls) == 1
    await _advance(hass, freezer, 7)
    assert len(notify_calls) == 2
    assert events[1].data["reason"] == REASON_TIMER

    # Beim Öffnen schon darunter: erst nach einem erneuten Anstieg
    await _set(hass, WINDOW, "closed")
    assert hass.states.get(REMINDER).state == "off"
    await _set(hass, WINDOW, "tilted")
    await _set(hass, CO2, "570")
    assert len(notify_calls) == 2
    await _set(hass, CO2, "600")
    await _set(hass, CO2, "599")
    assert len(notify_calls) == 3
    assert (events[2].data["reason"], events[2].data["state"]) == (REASON_CO2_LOW, "tilted")


async def test_co2_low_waits_for_conditions(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Unter dem unteren Wert, aber Bedingungen nicht erfüllt: Erinnerung, sobald sie es sind."""
    _states(hass, outdoor="22", indoor="21")
    hass.states.async_set(CO2, "800")
    _settings(hass)
    await _start(
        hass, _room(hass, **{CONF_CO2: CO2, CONF_COND_CO2_LOW: True, CONF_COND_COLDER: True})
    )

    await _set(hass, WINDOW, "open")
    await _set(hass, CO2, "590")
    assert not notify_calls
    await _set(hass, OUTDOOR, "19")
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["reasons"][WINDOW] == (
        "CO₂ below 600 ppm (590 ppm); colder outside than inside "
        "(outside 19.0 °C, inside 21.0 °C, at least 1.0 °C apart)" + SAME
    )


async def test_co2_high_suggests_airing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """CO₂ über dem oberen Wert und alle Fenster zu: einmal Lüften vorschlagen.

    Erneut erst, wenn CO₂ 100 ppm unter den oberen Wert gefallen ist. Die Gruppe gibt die
    Bedingung vor; ein Raum ohne CO₂-Sensor bleibt außen vor.
    """
    _states(hass)
    hass.states.async_set(CO2, "1100")
    hass.states.async_set("binary_sensor.kueche", "off")
    _settings(hass, **{CONF_PERSISTENT: True})
    bad = _room(hass, **{CONF_CO2: CO2, CONF_WINDOWS: [WINDOW, DOOR]})
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: ["binary_sensor.kueche"]})
    _group(hass, [bad, kueche], **{CONF_COND_CO2_HIGH: True})
    events = async_capture_events(hass, EVENT_REMINDER)
    notification_id = f"{DOMAIN}_{bad.entry_id}_co2"

    with patch("custom_components.door_window_manager.room.persistent_notification") as pn:
        await _start(hass, bad)
        assert (bad.runtime_data.co2_high, kueche.runtime_data.co2_high) == (1200, None)
        assert bad.runtime_data.co2_low is None

        await _set(hass, CO2, "1250")
        assert notify_calls[0].data == {
            "entity_id": [PHONE],
            "title": "Bad",
            "message": (
                "CO₂ is at 1250 ppm with all windows closed: time to air the room. "
                "Outside 5.0 °C, inside 21.0 °C."
            ),
        }
        assert events[0].data == {
            "entry_id": bad.entry_id,
            "room": "Bad",
            "window": None,
            "window_name": None,
            "state": None,
            "minutes": None,
            "reason": REASON_CO2_HIGH,
            "level": LEVEL_HINT,
            "reason_text": "CO₂ above 1200 ppm (1250 ppm), all windows closed",
            "count": None,
            "temperature_start": None,
            "temperature_change": None,
            "co2": 1250,
        }
        assert pn.async_create.call_args.args[2:] == ("Bad", notification_id)
        assert hass.states.get(REMINDER).state == "off"
        assert hass.states.get(REMINDER).attributes["ventilate"] == ["Bad"]
        assert hass.states.get(GROUP_REMINDER).attributes["ventilate"] == ["Bad"]
        # Logbuch: Anlass ist der neue CO₂-Wert
        context = events[0].context
        assert context.parent_id == hass.states.get(CO2).context.id
        assert notify_calls[0].context.id == context.id
        assert hass.states.get(REMINDER).context.id == context.id
        assert hass.states.get(GROUP_REMINDER).context.id == context.id

        # Weiter hoch, kurz gelüftet, Sensor ohne Wert: kein zweiter Vorschlag
        await _set(hass, CO2, "1400")
        await _set(hass, DOOR, "on")
        await _set(hass, CO2, "1150")
        await _set(hass, DOOR, "off")
        await _set(hass, CO2, "unavailable")
        await _set(hass, CO2, "1300")
        assert len(notify_calls) == 1
        assert call(hass, notification_id) not in pn.async_dismiss.call_args_list
        runtime = (await diagnostics.async_get_config_entry_diagnostics(hass, bad))["runtime"]
        assert (runtime["co2"], runtime["co2_suggested"]) == (1300.0, True)
        assert runtime["effective_settings"]["co2_high"] == 1200
        assert runtime["effective_settings"]["co2_low"] is None
        assert runtime["windows"][DOOR]["co2_armed"] is False

        # Gesunken: Hinweis weg; beim nächsten Anstieg erst, wenn alle Fenster zu sind
        await _set(hass, CO2, "1099")
        pn.async_dismiss.assert_called_with(hass, notification_id)
        assert hass.states.get(REMINDER).attributes["ventilate"] == []
        assert hass.states.get(GROUP_REMINDER).attributes["ventilate"] == []
        await _set(hass, WINDOW, "tilted")
        await _set(hass, CO2, "1250")
        assert len(notify_calls) == 1
        await _set(hass, WINDOW, "closed")
        assert len(notify_calls) == 2
        assert events[1].data["reason"] == REASON_CO2_HIGH


async def test_co2_quiet_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """In der Ruhezeit keine CO₂-Nachricht; an ihrem Ende, wenn der Wert noch passt."""
    _states(hass)
    hass.states.async_set(CO2, "1300")
    _settings(hass)
    options = {CONF_CO2: CO2, CONF_COND_CO2_LOW: True, CONF_COND_CO2_HIGH: True}
    await _start(hass, _room(hass, **options, **_quiet("22:00:00", "06:00:00")))
    events = async_capture_events(hass, EVENT_REMINDER)
    assert notify_calls == []  # 00:00 Ortszeit, alle Fenster zu, CO₂ hoch

    await _advance(hass, freezer, 360)  # 06:00
    assert [e.data["reason"] for e in events] == [REASON_CO2_HIGH]

    await _advance(hass, freezer, 960)  # 22:00
    await _set(hass, WINDOW, "open")
    await _set(hass, CO2, "590")
    assert len(events) == 1
    await _advance(hass, freezer, 480)  # 06:00: CO₂ und Timer
    assert [e.data["reason"] for e in events] == [REASON_CO2_HIGH, REASON_CO2_LOW, REASON_TIMER]


async def test_co2_state_survives_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls, hass_storage: dict
) -> None:
    """Neustart: Vorschlag zum Lüften und CO₂-Stand der Fenster bleiben.

    Wird „Lüften vorschlagen“ ausgeschaltet, verschwindet sein Hinweis in HA.
    """
    _states(hass)
    hass.states.async_set(CO2, "1300")
    _settings(hass)
    room = _room(
        hass,
        **{
            CONF_CO2: CO2,
            CONF_COND_CO2_LOW: True,
            CONF_COND_CO2_HIGH: True,
            CONF_WINDOWS: [WINDOW, DOOR],
        },
    )
    await _start(hass, room)
    assert len(notify_calls) == 1  # Lüften

    await _restart(hass, freezer, room, 2)
    assert _stored(hass_storage, room)["co2_suggested"] is True
    await _start(hass, room)
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["ventilate"] == ["Bad"]

    with patch("custom_components.door_window_manager.room.persistent_notification") as pn:
        hass.config_entries.async_update_entry(
            room, options={**room.options, CONF_COND_CO2_HIGH: False}
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        pn.async_dismiss.assert_called_once_with(hass, f"{DOMAIN}_{room.entry_id}_co2")
    assert hass.states.get(REMINDER).attributes["ventilate"] == []

    # Offen bei hohem CO₂, während HA aus ist gesunken: die Erinnerung kommt nach dem Start
    await _set(hass, DOOR, "on")
    await _restart(hass, freezer, room, 2)
    assert _stored(hass_storage, room)["windows"][DOOR]["co2_armed"] is True
    hass.states.async_set(CO2, "590")
    await _start(hass, room)
    assert len(notify_calls) == 2
    assert "CO₂ is down to 590 ppm" in notify_calls[1].data["message"]


# ----------------------------------------------------------------------
# Schalter, Benachrichtigungen, Texte
# ----------------------------------------------------------------------


async def test_monitoring_switch(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Überwachung aus: keine Erinnerung; wieder an: Überfälliges sofort."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass))

    await hass.services.async_call("switch", "turn_off", {"entity_id": MONITORING}, blocking=True)
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 20)
    assert not notify_calls
    assert hass.states.get(MONITORING).state == "off"

    user = Context()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": MONITORING}, blocking=True, context=user
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    # Logbuch: Der Schalter behält den Aufruf, die Erinnerung hat ihn als Elternteil
    assert hass.states.get(MONITORING).context.id == user.id
    assert notify_calls[0].context.parent_id == user.id
    assert hass.states.get(REMINDER).context.id == notify_calls[0].context.id


async def test_monitoring_restored(hass: HomeAssistant) -> None:
    mock_restore_cache(hass, [State(MONITORING, "off")])
    _states(hass)
    room = _room(hass)
    await _start(hass, room)
    assert hass.states.get(MONITORING).state == "off"
    assert room.runtime_data.enabled is False


async def test_persistent_notification(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Benachrichtigung in HA bei der Erinnerung, weg beim Schließen und beim Löschen."""
    _states(hass)
    _settings(hass, **{CONF_PERSISTENT: True, CONF_NOTIFY_ENTITIES: []})
    room = _room(hass)
    await _start(hass, room)
    notification_id = f"{DOMAIN}_{room.entry_id}_{WINDOW}"

    with patch("custom_components.door_window_manager.room.persistent_notification") as pn:
        await _set(hass, WINDOW, "open")
        await _advance(hass, freezer, 10)
        pn.async_create.assert_called_once()
        assert pn.async_create.call_args.args[1:] == (
            "Fenster Bad has been open for 10 min. Outside 5.0 °C, inside 21.0 °C, as warm as when "
            "opened.",
            "Bad",
            notification_id,
        )
        await _set(hass, WINDOW, "closed")
        pn.async_dismiss.assert_called_with(hass, notification_id)

    with patch("custom_components.door_window_manager.persistent_notification") as pn:
        assert await hass.config_entries.async_remove(room.entry_id)
        assert pn.async_dismiss.call_args_list == [
            call(hass, notification_id),
            call(hass, f"{DOMAIN}_{room.entry_id}_co2"),
        ]


async def test_german_texts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    hass.config.language = "de"
    _states(hass, outdoor="4.25")
    _settings(hass)
    await _start(hass, _room(hass))

    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 30)
    assert notify_calls[0].data["message"] == (
        "Fenster Bad ist seit 30 min gekippt. Draußen 4,2 °C, drinnen 21,0 °C, so warm wie beim "
        "Öffnen."
    )
    assert hass.states.get("binary_sensor.bad_erinnerung").state == "on"
    assert hass.states.get("binary_sensor.bad_erinnerung").attributes["reasons"] == {
        WINDOW: "länger als 30 min gekippt; keine Bedingungen. Drinnen so warm wie beim Öffnen "
        "(21,0 °C)"
    }


async def test_only_outdoor_temperature_known(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_ROOM_TEMPERATURE: None}))
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert notify_calls[0].data["message"] == "Fenster Bad has been open for 10 min. Outside 5.0 °C."
    # Ohne Raumtemperatur kein Satz zur Änderung im Grund
    assert hass.states.get(REMINDER).attributes["reasons"] == {
        WINDOW: "open for more than 10 min; no conditions"
    }
    # Ohne Temperaturen: nur der Text
    await _set(hass, OUTDOOR, "unavailable")
    await _advance(hass, freezer, 15)
    assert notify_calls[1].data["message"] == "Fenster Bad has been open for 25 min."


async def test_temperature_units(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Temperaturen in anderen Einheiten werden umgerechnet, Texte stehen in der Einheit von HA.

    Grenzwert und Abstand sind in °C eingetragen.
    """
    _states(hass)
    hass.states.async_set(OUTDOOR, "41", {"unit_of_measurement": "°F"})  # 5 °C
    hass.states.async_set(INDOOR, "21", {"unit_of_measurement": "°C"})
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_COND_COLDER: True, CONF_COND_BELOW: True}))
    events = async_capture_events(hass, EVENT_REMINDER)
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert notify_calls[0].data["message"] == (
        "Fenster Bad has been open for 10 min. Outside 5.0 °C, inside 21.0 °C, as warm as when "
        "opened."
    )
    assert events[0].data["reason_text"] == (
        "open for more than 10 min; colder outside than inside "
        "(outside 5.0 °C, inside 21.0 °C, at least 1.0 °C apart), outside below 12.0 °C (5.0 °C)"
        + SAME
    )

    hass.config.units = US_CUSTOMARY_SYSTEM
    await _set(hass, WINDOW, "closed")
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert notify_calls[1].data["message"] == (
        "Fenster Bad has been open for 10 min. Outside 41.0 °F, inside 69.8 °F, as warm as when "
        "opened."
    )
    assert (events[1].data["temperature_start"], events[1].data["temperature_change"]) == (
        69.8,
        0.0,
    )
    assert events[1].data["reason_text"] == (
        "open for more than 10 min; colder outside than inside "
        "(outside 41.0 °F, inside 69.8 °F, at least 1.8 °F apart), outside below 53.6 °F (41.0 °F). "
        "Inside as warm as when opened (69.8 °F)"
    )


async def test_notify_failure_is_logged(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Fehlt der Dienst, wird gewarnt; die Überwachung läuft weiter."""
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass))
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert "nicht gesendet" in caplog.text
    assert hass.states.get(REMINDER).state == "on"


async def test_without_settings(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Ohne Einstellungen: nur die Benachrichtigung in HA."""
    _states(hass)
    room = _room(hass)
    with patch("custom_components.door_window_manager.room.persistent_notification") as pn:
        await _start(hass, room)
        await _set(hass, WINDOW, "open")
        await _advance(hass, freezer, 10)
        pn.async_create.assert_called_once()
    assert room.runtime_data.outdoor_temperature is None


# ----------------------------------------------------------------------
# Laden, Entladen, Einstellungen ändern
# ----------------------------------------------------------------------


async def test_setup_and_unload(hass: HomeAssistant) -> None:
    _states(hass)
    settings = _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    assert room.state is ConfigEntryState.LOADED
    assert settings.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(room.entry_id)
    assert await hass.config_entries.async_unload(settings.entry_id)
    await hass.async_block_till_done()
    assert room.state is ConfigEntryState.NOT_LOADED
    assert settings.state is ConfigEntryState.NOT_LOADED


async def test_settings_changes_reload_rooms(hass: HomeAssistant) -> None:
    """Räume laden neu, wenn sich die Einstellungen ändern, angelegt oder gelöscht werden."""
    _states(hass)
    room = _room(hass)
    await _start(hass, room)
    first = room.runtime_data
    assert first.outdoor_temperature is None

    # Einstellungen anlegen
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_OUTDOOR_TEMPERATURE: OUTDOOR, CONF_LEVELS: {}}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    settings = result["result"]
    await hass.async_block_till_done()
    second = room.runtime_data
    assert second is not first
    assert second.outdoor_temperature == OUTDOOR

    # Einstellungen ändern
    hass.config_entries.async_update_entry(settings, options={CONF_RAIN_SENSOR: RAIN})
    await hass.async_block_till_done()
    third = room.runtime_data
    assert third is not second
    assert (third.outdoor_temperature, third.rain_sensor) == (None, RAIN)

    # Einstellungen löschen
    assert await hass.config_entries.async_remove(settings.entry_id)
    await hass.async_block_till_done()
    assert room.runtime_data is not third
    assert room.runtime_data.rain_sensor is None


async def test_room_options_reload(hass: HomeAssistant) -> None:
    _states(hass)
    room = _room(hass)
    await _start(hass, room)
    first = room.runtime_data
    hass.config_entries.async_update_entry(room, options={**room.options, CONF_OPEN_MINUTES: 5})
    await hass.async_block_till_done()
    assert room.runtime_data is not first
    assert room.runtime_data.durations[WindowLevel.OPEN] == timedelta(minutes=5)


async def test_reload_keeps_reminder_state(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Einstellungen speichern lädt den Raum neu: keine zusätzliche Erinnerung, Takt bleibt."""
    _states(hass)
    settings = _settings(hass)
    await _start(hass, _room(hass))
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 30)
    assert len(notify_calls) == 1

    await _advance(hass, freezer, 5)
    hass.config_entries.async_update_entry(
        settings, options={**settings.options, CONF_NOTIFY_ENTITIES: [PHONE, "notify.zweites"]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).state == "on"
    assert hass.states.get(REMINDER).attributes["reasons"] == {
        WINDOW: "tilted for more than 30 min; no conditions" + SAME
    }
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=45)

    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 2
    assert notify_calls[1].data["entity_id"] == [PHONE, "notify.zweites"]
    assert "has been tilted for 45 min" in notify_calls[1].data["message"]


async def test_reload_applies_new_times(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Neue Zeiten gelten ab dem Öffnen bzw. ab der letzten Erinnerung."""
    _states(hass)
    _settings(hass)
    room = _room(hass, **{CONF_WINDOWS: [WINDOW, DOOR]})
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)
    await _set(hass, DOOR, "on")
    await _advance(hass, freezer, 10)  # Tür: erinnert bei 10 min
    assert len(notify_calls) == 1
    await _set(hass, WINDOW, "tilted")  # Fenster: gekippt seit 10 min
    await _advance(hass, freezer, 5)

    hass.config_entries.async_update_entry(
        room, options={**room.options, CONF_TILTED_MINUTES: 20, CONF_REPEAT_MINUTES: 30}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    # Fenster: 10 + 20 = 30 min; Tür: letzte Erinnerung 10 + 30 = 40 min
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=30)

    await _advance(hass, freezer, 15)
    assert len(notify_calls) == 2
    assert (events[-1].data["window"], events[-1].data["minutes"]) == (WINDOW, 20)
    assert events[-1].data["count"] == 1

    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 3
    assert (events[-1].data["window"], events[-1].data["count"]) == (DOOR, 2)


async def test_reload_window_changed_meanwhile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Geändert, während der Raum entladen war: neuer Timer ab der Änderung."""
    _states(hass)
    _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 1

    assert await hass.config_entries.async_unload(room.entry_id)
    await _advance(hass, freezer, 1)
    await _set(hass, WINDOW, "closed")
    await _set(hass, WINDOW, "open")  # dieselbe Stellung, aber neu geöffnet
    await _start(hass, room)
    assert hass.states.get(REMINDER).state == "off"
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=21)
    assert len(notify_calls) == 1


async def test_reload_window_without_value(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Sensor beim Neuladen ohne Wert: alter Stand bleibt; ohne Wiederholung nichts mehr."""
    caplog.set_level(logging.INFO)
    _states(hass)
    _settings(hass)
    room = _room(hass, **{CONF_REPEAT_MINUTES: 0})
    await _start(hass, room)
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    await _set(hass, WINDOW, "unavailable")
    assert len(notify_calls) == 1

    assert await hass.config_entries.async_reload(room.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(REMINDER).state == "on"
    assert hass.states.get(NEXT).state == "unknown"
    await _advance(hass, freezer, 60)
    assert len(notify_calls) == 1

    await _set(hass, WINDOW, "open")
    assert caplog.text.count("meldet wieder") == 1
    assert len(notify_calls) == 1


async def test_remove_room_drops_snapshot(hass: HomeAssistant, hass_storage: dict) -> None:
    _states(hass, window="open")
    room = _room(hass)
    await _start(hass, room)
    assert await hass.config_entries.async_unload(room.entry_id)
    assert room.entry_id in hass.data[DATA_SNAPSHOTS]
    assert f"{DOMAIN}.{room.entry_id}" in hass_storage

    assert await hass.config_entries.async_remove(room.entry_id)
    await hass.async_block_till_done()
    assert room.entry_id not in hass.data[DATA_SNAPSHOTS]
    assert f"{DOMAIN}.{room.entry_id}" not in hass_storage


# ----------------------------------------------------------------------
# Neustart
# ----------------------------------------------------------------------


def _stored(hass_storage: dict, room: MockConfigEntry) -> dict:
    return hass_storage[f"{DOMAIN}.{room.entry_id}"]["data"]


def _put_stored(hass_storage: dict, room: MockConfigEntry, data: dict) -> None:
    key = f"{DOMAIN}.{room.entry_id}"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}


async def _restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, room: MockConfigEntry, minutes: float
) -> None:
    """Neustart nachstellen: Raum entladen, Stand im Speicher weg, nur die Datei bleibt."""
    assert await hass.config_entries.async_unload(room.entry_id)
    hass.data[DATA_SNAPSHOTS].clear()
    await _advance(hass, freezer, minutes)


async def test_restart_keeps_reminder_state(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neustart: keine neue erste Erinnerung, die Wiederholung läuft weiter."""
    caplog.set_level(logging.INFO)
    _states(hass)
    _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 30)
    assert len(notify_calls) == 1
    await _advance(hass, freezer, 5)

    await _restart(hass, freezer, room, 3)
    stored = _stored(hass_storage, room)
    assert dt_util.parse_datetime(stored["saved_at"]) == START + timedelta(minutes=35)
    assert stored["windows"][WINDOW]["reminders"] == 1
    # Nach dem Start meldet der Sensor dieselbe Stellung neu
    hass.states.async_set(WINDOW, "tilted", {"friendly_name": "Fenster Bad"}, force_update=True)
    await _start(hass, room)
    assert "nach Neustart übernommen" in caplog.text
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["reasons"] == {
        WINDOW: "tilted for more than 30 min; no conditions" + SAME
    }
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=45)

    await _advance(hass, freezer, 7)
    assert len(notify_calls) == 2
    assert "has been tilted for 45 min" in notify_calls[1].data["message"]


async def test_restart_after_long_downtime(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls, hass_storage: dict
) -> None:
    """HA länger aus: Stand verworfen, das Fenster gilt als offen seit dem Start."""
    _states(hass)
    _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 30)
    assert len(notify_calls) == 1

    await _restart(hass, freezer, room, 20)
    hass.states.async_set(WINDOW, "tilted", {"friendly_name": "Fenster Bad"}, force_update=True)
    await _start(hass, room)
    assert hass.states.get(REMINDER).state == "off"
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=80)


async def test_restart_after_crash(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Absturz (kein Speichern beim Herunterfahren): Solange ein Fenster offen ist, wird der Stand
    alle 5 min gespeichert. Die 15 min zählen so ab dem letzten Speichern, nicht ab dem Öffnen.

    Sind alle Fenster zu, wird nicht neu gespeichert.
    """
    caplog.set_level(logging.INFO)
    _states(hass)
    _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    await _advance(hass, freezer, 10)
    saved_closed = _stored(hass_storage, room)["saved_at"]
    await _advance(hass, freezer, 10)
    assert _stored(hass_storage, room)["saved_at"] == saved_closed

    await _set(hass, WINDOW, "tilted")  # 20 min, Erinnerung bei 50 min
    for _ in range(4):
        await _advance(hass, freezer, 5)
    key = f"{DOMAIN}.{room.entry_id}"
    crashed = deepcopy(hass_storage[key])
    assert dt_util.parse_datetime(crashed["data"]["saved_at"]) == START + timedelta(minutes=40)

    # Absturz bei 40 min: in der Datei bleibt der Stand von 40 min, Neustart bei 45 min
    assert await hass.config_entries.async_unload(room.entry_id)
    hass_storage[key] = crashed
    hass.data[DATA_SNAPSHOTS].clear()
    await _advance(hass, freezer, 5)
    hass.states.async_set(WINDOW, "tilted", {"friendly_name": "Fenster Bad"}, force_update=True)
    await _start(hass, room)
    assert "nach Neustart übernommen" in caplog.text
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=50)

    await _advance(hass, freezer, 5)
    assert len(notify_calls) == 1
    assert "has been tilted for 30 min" in notify_calls[0].data["message"]


async def test_restart_window_reports_later(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls, hass_storage: dict
) -> None:
    """Sensor beim Start noch nicht da: Stand wird übernommen, wenn er sich meldet.

    Meldet er eine andere Stellung, gilt er als neu geöffnet bzw. zu.
    """
    _states(hass)
    _settings(hass)
    room = _room(hass, **{CONF_WINDOWS: [WINDOW, DOOR]})
    await _start(hass, room)
    await _set(hass, WINDOW, "open")
    await _set(hass, DOOR, "on")
    await _advance(hass, freezer, 10)
    assert len(notify_calls) == 2

    await _restart(hass, freezer, room, 2)
    hass.states.async_remove(WINDOW)
    hass.states.async_remove(DOOR)
    await _start(hass, room)
    assert hass.states.get(REMINDER).state == "off"

    await _set(hass, WINDOW, "open")
    await _set(hass, DOOR, "off")
    await _set(hass, DOOR, "on")
    assert hass.states.get(REMINDER).attributes["windows"] == [WINDOW]
    # Fenster: Wiederholung 10 + 15 = 25 min; Tür: neu offen seit 12 min, 12 + 10 = 22 min
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=22)
    assert len(notify_calls) == 2


async def test_state_saved_on_change_and_at_stop(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls, hass_storage: dict
) -> None:
    """Änderungen werden verzögert gespeichert, beim Anhalten mit der Uhrzeit des Anhaltens.

    Während HA anhält, wird nicht mehr erinnert.
    """
    _states(hass)
    _settings(hass)
    room = _room(hass)
    await _start(hass, room)
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 1)
    stored = _stored(hass_storage, room)
    assert dt_util.parse_datetime(stored["saved_at"]) == START + timedelta(minutes=1)
    window = stored["windows"][WINDOW]
    assert dt_util.parse_datetime(window.pop("since")) == START
    assert window == {
        "level": "tilted",
        "reminders": 0,
        "reminded_at": None,
        "rain_reminded": False,
        "rain_hinted": False,
        "reason": None,
        "co2_armed": False,
        "co2_reminded": False,
        "temperature": 21.0,
        "cooled_reminded": False,
    }
    assert stored["co2_suggested"] is False

    await _advance(hass, freezer, 14)
    hass.set_state(CoreState.stopping)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await _set(hass, WINDOW, "open")  # 15 min offen: fällig, aber HA hält an
    hass.set_state(CoreState.final_write)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    hass.set_state(CoreState.running)
    stored = _stored(hass_storage, room)
    assert dt_util.parse_datetime(stored["saved_at"]) == START + timedelta(minutes=15)
    assert stored["windows"][WINDOW]["level"] == "open"
    assert len(notify_calls) == 0


async def test_reminds_only_after_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls, hass_storage: dict
) -> None:
    """Während HA startet, fällig gewordene Erinnerungen kommen, sobald HA läuft."""
    _states(hass, window="open")
    _settings(hass)
    room = _room(hass)
    _put_stored(
        hass_storage,
        room,
        {
            "saved_at": (START - timedelta(minutes=2)).isoformat(),
            "windows": {
                WINDOW: {
                    "level": "open",
                    "since": (START - timedelta(minutes=20)).isoformat(),
                    "reminders": 0,
                    "reminded_at": None,
                    "rain_reminded": False,
                    "reason": None,
                }
            },
        },
    )
    hass.set_state(CoreState.not_running)
    await _start(hass, room)
    assert len(notify_calls) == 0
    assert hass.states.get(REMINDER).state == "off"

    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    assert "has been open for 20 min" in notify_calls[0].data["message"]


@pytest.mark.parametrize(
    "data",
    [
        {"saved_at": "kaputt", "windows": {}},
        {"saved_at": None, "windows": {}},
        {"saved_at": START.isoformat(), "windows": {WINDOW: {"level": "zu"}}},
        {"saved_at": START.isoformat(), "windows": []},
    ],
)
async def test_restart_unreadable_state(
    hass: HomeAssistant, notify_calls, hass_storage: dict, data: dict
) -> None:
    """Datei nicht lesbar: Fenster gilt als offen seit dem Start."""
    _states(hass, window="open")
    room = _room(hass)
    _put_stored(hass_storage, room, data)
    await _start(hass, room)
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=10)


# ----------------------------------------------------------------------
# Gruppen
# ----------------------------------------------------------------------


async def test_group_sets_timers_and_conditions(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Die Gruppe gibt Timer und Bedingungen vor und fasst ihre Räume zusammen."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)  # eigene Werte: gekippt 30 min, keine Bedingungen
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR], CONF_OPEN_MINUTES: 60})
    _group(
        hass,
        [bad, kueche],
        **{
            CONF_OPEN_MINUTES: 8,
            CONF_TILTED_MINUTES: 5,
            CONF_REPEAT_MINUTES: 0,
            CONF_COND_COLDER: True,
        },
    )
    await _start(hass, bad)
    assert bad.runtime_data.durations[WindowLevel.TILTED] == timedelta(minutes=5)
    assert kueche.runtime_data.durations[WindowLevel.OPEN] == timedelta(minutes=8)
    assert bad.runtime_data.cond_colder is True
    assert hass.states.get(GROUP_REMINDER).state == "off"
    assert hass.states.get(GROUP_NEXT).state == "unknown"

    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 2)
    await _set(hass, DOOR, "on")
    # Früheste Erinnerung aller Räume: Fenster um 08:05 (Tür 08:10)
    assert dt_util.parse_datetime(hass.states.get(GROUP_NEXT).state) == START + timedelta(minutes=5)
    assert set(hass.states.get(GROUP_NEXT).attributes["open_windows"]) == {WINDOW, DOOR}

    await _advance(hass, freezer, 3)
    assert len(notify_calls) == 1
    state = hass.states.get(GROUP_REMINDER)
    assert state.state == "on"
    assert state.attributes["windows"] == [WINDOW]
    assert state.attributes["reasons"][WINDOW].startswith(
        "tilted for more than 5 min; colder outside than inside"
    )
    assert state.attributes["monitoring"] is True
    assert dt_util.parse_datetime(hass.states.get(GROUP_NEXT).state) == START + timedelta(minutes=10)


async def test_group_monitoring_switch(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Schalter der Gruppe aus: ihre Räume erinnern nicht; wieder an: Überfälliges sofort."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    group = _group(hass, [bad])
    await _start(hass, bad)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": GROUP_MONITORING}, blocking=True
    )
    assert hass.states.get(REMINDER).attributes["monitoring"] is False
    assert hass.states.get(MONITORING).state == "on"
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 15)
    assert len(notify_calls) == 0

    # Bleibt aus, auch während und nachdem die Gruppe neu lädt
    assert await hass.config_entries.async_reload(group.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(GROUP_MONITORING).state == "off"
    await _advance(hass, freezer, 1)
    assert len(notify_calls) == 0

    user = Context()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": GROUP_MONITORING}, blocking=True, context=user
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    assert hass.states.get(REMINDER).attributes["monitoring"] is True
    assert hass.states.get(GROUP_REMINDER).state == "on"
    assert hass.states.get(GROUP_MONITORING).context.id == user.id
    assert notify_calls[0].context.parent_id == user.id
    assert hass.states.get(GROUP_REMINDER).context.id == notify_calls[0].context.id


async def test_group_changes_reload_rooms(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Gruppe anlegen, ändern, löschen: betroffene Räume laden neu und behalten ihren Stand."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)  # eigene Werte: gekippt 30, Wiederholung 15
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    await _start(hass, bad)
    await _set(hass, WINDOW, "tilted")
    await _advance(hass, freezer, 30)
    assert len(notify_calls) == 1
    first_kueche = kueche.runtime_data

    result = await _menu(hass, "group")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: "Obergeschoss", CONF_MEMBERS: [bad.entry_id]},
            timer={CONF_OPEN_MINUTES: 10, CONF_TILTED_MINUTES: 20, CONF_REPEAT_MINUTES: 5},
        ),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    group = result["result"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(notify_calls) == 1
    assert bad.runtime_data.group_entry_id == group.entry_id
    assert _linked_group(hass, bad) == group.entry_id
    assert _linked_group(hass, kueche) is None
    assert kueche.runtime_data is first_kueche
    assert hass.states.get(GROUP_REMINDER).state == "on"
    # Wiederholung ab der letzten Erinnerung (08:30) im Takt der Gruppe
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=35)

    hass.config_entries.async_update_entry(
        group,
        options={
            **group.options,
            CONF_MEMBERS: [bad.entry_id, kueche.entry_id],
            CONF_REPEAT_MINUTES: 12,
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert kueche.runtime_data is not first_kueche
    assert kueche.runtime_data.durations[WindowLevel.TILTED] == timedelta(minutes=20)
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=42)

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": GROUP_MONITORING}, blocking=True
    )
    assert hass.data[DATA_GROUP_ENABLED][group.entry_id] is False
    assert await hass.config_entries.async_remove(group.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert group.entry_id not in hass.data[DATA_GROUP_ENABLED]
    assert bad.runtime_data.group_entry_id is None
    assert bad.runtime_data.active is True
    assert dt_util.parse_datetime(hass.states.get(NEXT).state) == START + timedelta(minutes=45)
    assert len(notify_calls) == 1


async def test_group_device_links(hass: HomeAssistant) -> None:
    """Das Gerät eines Raums ist über das seiner Gruppe verbunden, solange er dazugehört."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    group = _group(hass, [bad, kueche])  # lädt nach den Räumen und verbindet sie dann
    await _start(hass, bad)
    assert _linked_group(hass, bad) == group.entry_id
    assert _linked_group(hass, kueche) == group.entry_id

    # Lädt der Raum allein neu, verbindet er sich selbst mit dem Gerät der Gruppe
    registry = dr.async_get(hass)
    (device,) = dr.async_entries_for_config_entry(registry, bad.entry_id)
    registry.async_update_device(device.id, via_device_id=None)
    assert await hass.config_entries.async_reload(bad.entry_id)
    await hass.async_block_till_done()
    assert _linked_group(hass, bad) == group.entry_id

    # Raum verlässt die Gruppe
    hass.config_entries.async_update_entry(
        group, options={**group.options, CONF_MEMBERS: [kueche.entry_id]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _linked_group(hass, bad) is None
    assert _linked_group(hass, kueche) == group.entry_id

    assert await hass.config_entries.async_remove(group.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _linked_group(hass, kueche) is None


async def test_group_skips_unknown_members(hass: HomeAssistant) -> None:
    """Gelöschte, entladene und andere Einträge zählen in der Gruppe nicht mit."""
    _states(hass, window="open")
    settings = _settings(hass)
    bad = _room(hass)
    _group(hass, [bad, "geloescht", settings])
    await _start(hass, bad)
    assert set(hass.states.get(GROUP_NEXT).attributes["open_windows"]) == {WINDOW}

    assert await hass.config_entries.async_unload(bad.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(GROUP_NEXT).attributes["open_windows"] == {}


# ----------------------------------------------------------------------
# Hilfsfunktionen
# ----------------------------------------------------------------------


def test_window_level() -> None:
    assert window_level(None) is None
    assert window_level(State(WINDOW, "unavailable")) is None
    assert window_level(State(WINDOW, "open")) is WindowLevel.OPEN
    assert window_level(State(DOOR, "on")) is WindowLevel.OPEN
    assert window_level(State(WINDOW, "tilted")) is WindowLevel.TILTED
    assert window_level(State(WINDOW, "closed")) is WindowLevel.CLOSED
    assert window_level(State(WINDOW, "irgendwas")) is WindowLevel.CLOSED


async def test_read_temperature(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.t", "19.5")
    hass.states.async_set("weather.home", "cloudy", {"temperature": -0.4})
    hass.states.async_set("climate.t", "heat", {"current_temperature": 20.5})
    hass.states.async_set("sensor.kaputt", "unknown")
    assert read_temperature(hass, "sensor.t") == 19.5
    assert read_temperature(hass, "weather.home") == -0.4
    assert read_temperature(hass, "climate.t") == 20.5
    assert read_temperature(hass, "sensor.kaputt") is None
    assert read_temperature(hass, "sensor.fehlt") is None
    assert read_temperature(hass, None) is None
    # Andere Einheiten werden nach °C umgerechnet; ohne Temperatureinheit gilt die von HA
    hass.states.async_set("sensor.f", "68", {"unit_of_measurement": "°F"})
    hass.states.async_set("sensor.k", "293.15", {"unit_of_measurement": "K"})
    hass.states.async_set("sensor.prozent", "19.5", {"unit_of_measurement": "%"})
    hass.states.async_set("weather.us", "sunny", {"temperature": 41, "temperature_unit": "°F"})
    assert read_temperature(hass, "sensor.f") == pytest.approx(20.0)
    assert read_temperature(hass, "sensor.k") == pytest.approx(20.0)
    assert read_temperature(hass, "sensor.prozent") == 19.5
    assert read_temperature(hass, "weather.us") == pytest.approx(5.0)
    # HA in °F: Sensoren ohne Einheit und Thermostate melden in °F
    hass.config.units = US_CUSTOMARY_SYSTEM
    assert read_temperature(hass, "sensor.t") == pytest.approx((19.5 - 32) / 1.8)
    assert read_temperature(hass, "climate.t") == pytest.approx((20.5 - 32) / 1.8)
    assert read_temperature(hass, "sensor.f") == pytest.approx(20.0)
    assert read_number(hass, "sensor.t") == 19.5
    assert read_number(hass, "sensor.kaputt") is None
    assert read_number(hass, "sensor.fehlt") is None
    assert read_number(hass, None) is None


async def test_is_raining(hass: HomeAssistant) -> None:
    hass.states.async_set(RAIN, "on")
    assert is_raining(hass, RAIN) is True
    assert is_raining(hass, "binary_sensor.fehlt") is False
    assert is_raining(hass, None) is False


async def test_broken_text_template(hass: HomeAssistant) -> None:
    """Ein kaputter Platzhalter in einer Übersetzung liefert den Text unverändert."""
    _states(hass)
    room = _room(hass)
    await _start(hass, room)
    manager = room.runtime_data
    # Kopie: das Dict kommt aus dem Übersetzungs-Cache von HA und gälte sonst in späteren Tests
    manager._texts = {
        **manager._texts,
        f"component.{DOMAIN}.notification.title": "Raum {unbekannt}",
    }
    assert manager._text("title", room="Bad") == "Raum {unbekannt}"
    assert manager._text("gibt_es_nicht") == "gibt_es_nicht"


async def test_heating_active(hass: HomeAssistant) -> None:
    hass.states.async_set("climate.a", "heat", {"hvac_action": "heating"})
    hass.states.async_set("climate.b", "heat", {"hvac_action": "idle"})
    hass.states.async_set("climate.c", "auto")  # ohne hvac_action
    hass.states.async_set("climate.d", "off")
    hass.states.async_set("binary_sensor.wp", "on")
    hass.states.async_set("switch.wp", "off")
    hass.states.async_set("climate.e", "unavailable")
    assert heating_active(hass, "climate.a") is True
    assert heating_active(hass, "climate.b") is False
    assert heating_active(hass, "climate.c") is True
    assert heating_active(hass, "climate.d") is False
    assert heating_active(hass, "binary_sensor.wp") is True
    assert heating_active(hass, "switch.wp") is False
    assert heating_active(hass, "climate.e") is None
    assert heating_active(hass, "climate.fehlt") is None
    assert heating_active(hass, None) is None


# ----------------------------------------------------------------------
# Config- und Options-Flow
# ----------------------------------------------------------------------


async def _menu(hass: HomeAssistant, step: str) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["room", "group", "settings"]
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


def _page(
    fields: dict,
    *,
    rules: bool = True,
    timer: dict | None = None,
    conditions: dict | None = None,
    names: dict | None = None,
) -> dict:
    """Eingabe einer Seite „Raum“, „Gruppe“ bzw. „member“: Felder oben, darunter die Abschnitte
    (wie das Frontend sie schickt). rules: mit „Timer“ und „Bedingungen“."""
    page = dict(fields)
    if names is not None:
        page["names"] = names
    if rules:
        page["timer"] = timer or {}
        page["conditions"] = conditions or {}
    return page


def _key(result: dict, name: str):
    (key,) = [k for k in result["data_schema"].schema if str(k) == name]
    return key


def _keys(result: dict) -> list[str]:
    return [str(k) for k in result["data_schema"].schema]


def _suggested(result: dict, part: str | None = None) -> dict:
    """Vorschläge der Felder oben oder eines Abschnitts."""
    schema = result["data_schema"] if part is None else result["data_schema"].schema[_key(result, part)].schema
    return {
        str(k): k.description["suggested_value"]
        for k in schema.schema
        if k.description and "suggested_value" in k.description
    }


def _defaults(result: dict, part: str) -> dict:
    """Voreinstellungen der Felder eines Abschnitts."""
    schema = result["data_schema"].schema[_key(result, part)].schema
    return {str(k): k.default() for k in schema.schema}


async def test_flow_settings(hass: HomeAssistant) -> None:
    result = await _menu(hass, "settings")
    assert result["step_id"] == "settings"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_OUTDOOR_TEMPERATURE: OUTDOOR,
            CONF_NOTIFY_ENTITIES: [PHONE],
            CONF_PERSISTENT: False,
            CONF_LEVELS: {REASON_CO2_HIGH: LEVEL_WARNING},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == SETTINGS_TITLE == "⚙️ Einstellungen"
    assert result["result"].minor_version == 3
    assert result["data"] == {CONF_ENTRY_TYPE: ENTRY_TYPE_SETTINGS}
    assert result["options"] == {
        CONF_OUTDOOR_TEMPERATURE: OUTDOOR,
        CONF_NOTIFY_ENTITIES: [PHONE],
        CONF_PERSISTENT: False,
        CONF_LEVELS: {**REASON_LEVELS, REASON_CO2_HIGH: LEVEL_WARNING},
    }
    await hass.async_block_till_done()

    result = await _menu(hass, "settings")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "settings_exists"


async def test_migrate_settings_title(hass: HomeAssistant) -> None:
    """1.2: „Einstellungen“ heißt „⚙️ Einstellungen“ und steht so oben in der Liste (das Frontend
    sortiert nach Titel). Nur der Eintrag „Einstellungen“, nur einmal, eigene Titel bleiben."""
    _states(hass)
    settings = _settings(hass)
    hass.config_entries.async_update_entry(settings, title=SETTINGS_TITLE_OLD)
    room = _room(hass, SETTINGS_TITLE_OLD)
    future = _room(hass, "Zukunft")
    hass.config_entries.async_update_entry(future, version=2)
    assert settings.minor_version == room.minor_version == 1
    await _start(hass, room)
    assert settings.title == SETTINGS_TITLE
    assert room.title == SETTINGS_TITLE_OLD
    assert settings.minor_version == room.minor_version == 3
    assert room.state is ConfigEntryState.LOADED
    assert future.state is ConfigEntryState.MIGRATION_ERROR

    # Danach zurück umbenannt: bleibt so
    hass.config_entries.async_update_entry(settings, title=SETTINGS_TITLE_OLD)
    assert await hass.config_entries.async_reload(settings.entry_id)
    assert settings.title == SETTINGS_TITLE_OLD

    # Vor dem Update selbst umbenannt: bleibt so
    hass.config_entries.async_update_entry(settings, title="Allgemein", minor_version=1)
    assert await hass.config_entries.async_reload(settings.entry_id)
    assert (settings.title, settings.minor_version) == ("Allgemein", 3)
    assert settings.state is ConfigEntryState.LOADED


async def test_migrate_group_title(hass: HomeAssistant) -> None:
    """1.3: Gruppen bekommen „🏢“ vor den Titel und stehen so gleich nach den Einstellungen.
    Gerät und Entitäten heißen ohne; Räume behalten ihren Titel. Nur einmal."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    group = _group(hass, [bad])
    await _start(hass, bad)
    assert (group.title, group.minor_version) == ("🏢 Obergeschoss", 3)
    assert (bad.title, bad.minor_version) == ("Bad", 3)
    assert group.data[CONF_NAME] == "Obergeschoss"
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), group.entry_id)
    assert device.name == "Obergeschoss"
    assert group.runtime_data.name == "Obergeschoss"

    # Danach ohne Symbol umbenannt (⋮ → Umbenennen): bleibt so
    hass.config_entries.async_update_entry(group, title="Obergeschoss")
    assert await hass.config_entries.async_reload(group.entry_id)
    await hass.async_block_till_done()
    assert group.title == "Obergeschoss"

    # Schon mit Symbol: nicht doppelt
    hass.config_entries.async_update_entry(group, title="🏢 Dach", minor_version=2)
    assert await hass.config_entries.async_reload(group.entry_id)
    await hass.async_block_till_done()
    assert (group.title, group.minor_version) == ("🏢 Dach", 3)


async def test_flow_room(hass: HomeAssistant) -> None:
    """Raum auf einer Seite: Name, Entitäten, Timer, Bedingungen. Fehlt eine Entität für eine
    Bedingung, steht der Fehler an ihrem Feld; das Formular behält die Eingaben."""
    _states(hass)
    _settings(hass)
    result = await _menu(hass, "room")
    assert result["step_id"] == "room"
    assert _keys(result) == [
        CONF_NAME,
        CONF_WINDOWS,
        CONF_ROOM_TEMPERATURE,
        CONF_HEATING,
        CONF_CO2,
        CONF_OWNER,
        "timer",
        "conditions",
    ]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _page({CONF_NAME: "  ", CONF_WINDOWS: []})
    )
    assert result["errors"] == {CONF_NAME: "name_empty", CONF_WINDOWS: "windows_missing"}

    timer = {CONF_OPEN_MINUTES: 5.0, CONF_TILTED_MINUTES: 20.0, CONF_REPEAT_MINUTES: 0.0}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: " Bad ", CONF_WINDOWS: [WINDOW]},
            timer=timer,
            conditions={CONF_COND_COLDER: True, CONF_COND_HEATING: True},
        ),
    )
    assert result["errors"] == {
        CONF_ROOM_TEMPERATURE: "room_temperature_missing",
        CONF_HEATING: "heating_missing",
    }
    assert _suggested(result)[CONF_NAME] == "Bad"
    assert _defaults(result, "timer")[CONF_OPEN_MINUTES] == 5
    assert _defaults(result, "conditions")[CONF_COND_COLDER] is True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: "Bad", CONF_WINDOWS: [WINDOW]},
            conditions={CONF_COND_COLDER: False, CONF_COND_HEATING: False, CONF_COND_COOLED: True},
        ),
    )
    assert result["errors"] == {CONF_ROOM_TEMPERATURE: "cooled_room_temperature_missing"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: "Bad", CONF_WINDOWS: [WINDOW]},
            timer=timer,
            conditions={
                CONF_COND_COLDER: False,
                CONF_COND_HEATING: False,
                CONF_COND_COOLED: False,
                CONF_COOLED_BY: 1.5,
                CONF_COND_RAIN: True,
                CONF_RAIN_DELAY: 3.0,
                CONF_OUTDOOR_THRESHOLD: 10,
            },
        ),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Bad"
    assert result["data"] == {CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_NAME: "Bad"}
    options = result["options"]
    assert options[CONF_WINDOWS] == [WINDOW]
    assert CONF_WINDOW_NAMES not in options
    assert CONF_ROOM_TEMPERATURE not in options
    assert "timer" not in options and "conditions" not in options
    assert (options[CONF_OPEN_MINUTES], options[CONF_TILTED_MINUTES], options[CONF_REPEAT_MINUTES]) == (5, 20, 0)
    assert isinstance(options[CONF_OPEN_MINUTES], int)
    assert options[CONF_COND_RAIN] is True
    assert options[CONF_COND_COLDER] is False
    assert options[CONF_OUTDOOR_THRESHOLD] == 10.0
    assert isinstance(options[CONF_OUTDOOR_THRESHOLD], float)
    assert (options[CONF_COOLED_BY], options[CONF_RAIN_DELAY]) == (1.5, 3)
    assert isinstance(options[CONF_RAIN_DELAY], int)
    await hass.async_block_till_done()

    # Gleicher Name nicht doppelt
    result = await _menu(hass, "room")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _page({CONF_NAME: "Bad", CONF_WINDOWS: [DOOR]})
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_flow_conditions_need_settings(hass: HomeAssistant) -> None:
    """Außentemperatur und Regensensor kommen aus den Einstellungen. Der Fehler steht über dem
    Abschnitt „Bedingungen“, je Abschnitt der erste."""
    _states(hass)
    result = await _menu(hass, "room")
    room = {CONF_NAME: "Bad", CONF_WINDOWS: [WINDOW], CONF_ROOM_TEMPERATURE: INDOOR}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(room, conditions={CONF_COND_COLDER: True, CONF_COND_BELOW: True, CONF_COND_RAIN: True}),
    )
    assert result["errors"] == {"conditions": "outdoor_missing"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(room, conditions={CONF_COND_COLDER: False, CONF_COND_BELOW: False}),
    )
    assert result["errors"] == {"conditions": "rain_missing"}


async def test_options_flow_room(hass: HomeAssistant) -> None:
    """Raum ändern auf einer Seite: Entitäten, Namen, Timer, Bedingungen."""
    _states(hass)
    room = _room(hass, **{CONF_HEATING: HEATING, CONF_COND_HEATING: True})
    await _start(hass, room)

    result = await hass.config_entries.options.async_init(room.entry_id)
    assert result["step_id"] == "room"
    assert _keys(result) == [
        CONF_WINDOWS,
        CONF_ROOM_TEMPERATURE,
        CONF_HEATING,
        CONF_CO2,
        CONF_OWNER,
        "names",
        "timer",
        "conditions",
    ]
    assert result["data_schema"].schema[_key(result, "names")].options == {"collapsed": True}
    assert result["data_schema"].schema[_key(result, "conditions")].options == {"collapsed": False}
    assert _defaults(result, "conditions")[CONF_COND_HEATING] is True

    # Keine Fenster und Heizung geleert: dann muss auch die Bedingung aus
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_WINDOWS: []}, names={})
    )
    assert result["errors"] == {CONF_WINDOWS: "windows_missing", CONF_HEATING: "heating_missing"}
    entities = {CONF_WINDOWS: [WINDOW, DOOR], CONF_ROOM_TEMPERATURE: INDOOR, CONF_OWNER: ["person.alex"]}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _page(entities, names={}, conditions={CONF_COND_HEATING: False, **_quiet("22:00:00", "22:00:00")}),
    )
    assert result["errors"] == {"conditions": "quiet_empty"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _page(entities, names={}, conditions={CONF_COND_HEATING: False, **_quiet("22:30:00", "06:00:00")}),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert room.options[CONF_WINDOWS] == [WINDOW, DOOR]
    assert CONF_HEATING not in room.options
    assert room.options[CONF_OWNER] == ["person.alex"]
    assert room.runtime_data.owners == ["person.alex"]
    assert room.options[CONF_COND_HEATING] is False
    assert room.options[CONF_OPEN_MINUTES] == DEFAULT_ROOM[CONF_OPEN_MINUTES]
    assert list(room.runtime_data.windows) == [WINDOW, DOOR]
    assert room.runtime_data.quiet == (time(22, 30), time(6))


async def test_options_flow_settings(hass: HomeAssistant) -> None:
    _states(hass)
    settings = _settings(hass)
    room = _room(hass)
    await _start(hass, room)

    result = await hass.config_entries.options.async_init(settings.entry_id)
    assert result["step_id"] == "settings"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_RAIN_SENSOR: RAIN, CONF_PERSISTENT: True, CONF_LEVELS: {REASON_TIMER: LEVEL_HINT}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    levels = {**REASON_LEVELS, REASON_TIMER: LEVEL_HINT}
    assert settings.options == {CONF_RAIN_SENSOR: RAIN, CONF_PERSISTENT: True, CONF_LEVELS: levels}
    assert room.runtime_data.outdoor_temperature is None
    assert room.runtime_data.levels == levels

    # Das Formular schlägt die gespeicherte Wichtigkeit vor
    result = await hass.config_entries.options.async_init(settings.entry_id)
    (levels_section,) = [v for v in result["data_schema"].schema.values() if isinstance(v, section)]
    defaults = {str(k): k.default() for k in levels_section.schema.schema}
    assert defaults == levels


async def test_flow_group(hass: HomeAssistant) -> None:
    """Gruppe auf einer Seite; fehlt ihren Räumen eine Entität, steht der Fehler an den Räumen."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    _group(hass, [kueche], name="Erdgeschoss")
    await _start(hass, bad)

    result = await _menu(hass, "group")
    assert result["step_id"] == "group"
    assert _keys(result) == [CONF_NAME, CONF_MEMBERS, "timer", "conditions"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _page({CONF_NAME: " ", CONF_MEMBERS: [bad.entry_id, kueche.entry_id]})
    )
    assert result["errors"] == {CONF_MEMBERS: "member_in_other_group", CONF_NAME: "name_empty"}

    timer = {CONF_OPEN_MINUTES: 5.0, CONF_TILTED_MINUTES: 20.0, CONF_REPEAT_MINUTES: 0.0}
    group = {CONF_NAME: " Obergeschoss ", CONF_MEMBERS: [bad.entry_id]}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(group, timer=timer, conditions={CONF_COND_COLDER: True, CONF_COND_HEATING: True}),
    )
    assert result["errors"] == {CONF_MEMBERS: "member_heating_missing"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(group, timer=timer, conditions={CONF_COND_COLDER: True, CONF_COND_HEATING: False}),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "🏢 Obergeschoss"  # oben in der Liste, nach den Einstellungen
    assert result["data"] == {CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP, CONF_NAME: "Obergeschoss"}
    assert result["options"] == {
        **{key: DEFAULT_ROOM[key] for key in GROUP_KEYS},
        CONF_MEMBERS: [bad.entry_id],
        CONF_OPEN_MINUTES: 5,
        CONF_TILTED_MINUTES: 20,
        CONF_REPEAT_MINUTES: 0,
        CONF_COND_COLDER: True,
    }
    await hass.async_block_till_done()

    # Name eines Raums oder einer Gruppe nicht doppelt
    result = await _menu(hass, "group")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _page({CONF_NAME: "Bad"})
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow_group(hass: HomeAssistant) -> None:
    """Gruppe ändern auf einer Seite: Räume, Timer, Bedingungen."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR], CONF_ROOM_TEMPERATURE: None})
    og = _group(hass, [bad, "geloescht"])
    eg = _group(hass, [kueche], name="Erdgeschoss")
    await _start(hass, bad)

    result = await hass.config_entries.options.async_init(og.entry_id)
    assert result["step_id"] == "group"
    assert _keys(result) == [CONF_MEMBERS, "timer", "conditions"]
    assert _suggested(result)[CONF_MEMBERS] == [bad.entry_id]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_MEMBERS: [bad.entry_id, kueche.entry_id]})
    )
    assert result["errors"] == {CONF_MEMBERS: "member_in_other_group"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_MEMBERS: [bad.entry_id]}, timer={CONF_TILTED_MINUTES: 7})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert og.options[CONF_MEMBERS] == [bad.entry_id]
    assert og.options[CONF_TILTED_MINUTES] == 7
    assert bad.runtime_data.durations[WindowLevel.TILTED] == timedelta(minutes=7)

    # Bedingung „außen kälter“ braucht in jedem Raum eine Raumtemperatur
    result = await hass.config_entries.options.async_init(eg.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_MEMBERS: [kueche.entry_id]}, conditions={CONF_COND_COLDER: True})
    )
    assert result["errors"] == {CONF_MEMBERS: "member_room_temperature_missing"}

    # „Raum abgekühlt“ braucht die Raumtemperatur in mindestens einem Raum
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _page(
            {CONF_MEMBERS: [kueche.entry_id]},
            conditions={CONF_COND_COLDER: False, CONF_COND_COOLED: True},
        ),
    )
    assert result["errors"] == {CONF_MEMBERS: "member_cooled_room_temperature_missing"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _page({CONF_MEMBERS: [kueche.entry_id]}, conditions={CONF_COND_COOLED: False}),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_flow_member(hass: HomeAssistant) -> None:
    """Raum in einer Gruppe: nur Entitäten und Namen auf einer Seite; eigene Timer bleiben
    gespeichert. Ein neues Fenster bekommt sein Namensfeld beim nächsten Öffnen."""
    _states(hass)
    _settings(hass)
    bad = _room(hass, **{CONF_ROOM_TEMPERATURE: None})
    _group(hass, [bad], **{CONF_COND_COLDER: True, CONF_COND_HEATING: True, CONF_TILTED_MINUTES: 5})
    await _start(hass, bad)

    result = await hass.config_entries.options.async_init(bad.entry_id)
    assert result["step_id"] == "member"
    assert result["description_placeholders"] == {"group": "Obergeschoss"}
    assert _keys(result) == [
        CONF_WINDOWS,
        CONF_ROOM_TEMPERATURE,
        CONF_HEATING,
        CONF_CO2,
        CONF_OWNER,
        "names",
    ]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_WINDOWS: []}, rules=False, names={})
    )
    assert result["errors"] == {CONF_WINDOWS: "windows_missing"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_WINDOWS: [WINDOW]}, rules=False, names={})
    )
    assert result["errors"] == {
        CONF_ROOM_TEMPERATURE: "group_needs_room_temperature",
        CONF_HEATING: "group_needs_heating",
    }
    entities = {CONF_WINDOWS: [WINDOW, DOOR], CONF_ROOM_TEMPERATURE: INDOOR, CONF_HEATING: HEATING}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page(entities, rules=False, names={})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert bad.options[CONF_WINDOWS] == [WINDOW, DOOR]
    assert bad.options[CONF_HEATING] == HEATING
    assert bad.options[CONF_TILTED_MINUTES] == DEFAULT_ROOM[CONF_TILTED_MINUTES]
    assert bad.runtime_data.durations[WindowLevel.TILTED] == timedelta(minutes=5)

    result = await hass.config_entries.options.async_init(bad.entry_id)
    assert _suggested(result, "names") == {WINDOW: "Fenster Bad", DOOR: "Balkontür"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page(entities, rules=False, names={DOOR: "Tür zum Balkon"})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert bad.options[CONF_WINDOW_NAMES] == {DOOR: "Tür zum Balkon"}


async def test_window_names(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Eigener Name je Fenster in Nachricht, Ereignis und Diagnose.

    Vorgeschlagen ist der Anzeigename der Entität; unverändert oder leer folgt die Nachricht ihm.
    """
    _states(hass)
    hass.states.async_set(WINDOW, "closed", {"friendly_name": "Fenster Bad gekippt"})
    _settings(hass)
    room = _room(hass, **{CONF_WINDOWS: [WINDOW, DOOR]})
    await _start(hass, room)

    async def names(windows: list[str], names: dict) -> dict:
        """Raum ändern; gibt die Vorschläge im Abschnitt „Namen“ zurück."""
        result = await hass.config_entries.options.async_init(room.entry_id)
        suggested = _suggested(result, "names")
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            _page({CONF_WINDOWS: windows, CONF_ROOM_TEMPERATURE: INDOOR}, names=names),
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        return suggested

    suggested = await names([WINDOW, DOOR], {WINDOW: " Fenster Bad ", DOOR: "Balkontür"})
    assert suggested == {WINDOW: "Fenster Bad gekippt", DOOR: "Balkontür"}
    assert room.options[CONF_WINDOW_NAMES] == {WINDOW: "Fenster Bad"}

    events = async_capture_events(hass, EVENT_REMINDER)
    await _set(hass, WINDOW, "tilted")
    await _set(hass, DOOR, "on")
    await _advance(hass, freezer, 10)
    await _advance(hass, freezer, 20)
    messages = [c.data["message"] for c in notify_calls]
    assert messages[0].startswith("Balkontür has been open for 10 min.")
    assert any(m.startswith("Fenster Bad has been tilted for 30 min.") for m in messages)
    assert {e.data["window_name"] for e in events} == {"Fenster Bad", "Balkontür"}
    windows = room.runtime_data.diagnostics()["windows"]
    assert (windows[WINDOW]["name"], windows[DOOR]["name"]) == ("Fenster Bad", "Balkontür")

    # Tür entfernt, Feld geleert: kein eigener Name mehr
    suggested = await names([WINDOW], {})
    assert suggested == {WINDOW: "Fenster Bad", DOOR: "Balkontür"}
    assert CONF_WINDOW_NAMES not in room.options
    assert room.runtime_data.window_name(WINDOW) == "Fenster Bad gekippt"


async def test_flow_co2(hass: HomeAssistant) -> None:
    """CO₂-Bedingungen brauchen einen CO₂-Sensor (in einer Gruppe: in mindestens einem Raum)."""
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    await _start(hass, bad)

    async def room_page(entities: dict, conditions: dict) -> dict:
        result = await hass.config_entries.options.async_init(bad.entry_id)
        return await hass.config_entries.options.async_configure(
            result["flow_id"], _page(entities, names={}, conditions=conditions)
        )

    co2_on = {CONF_COND_CO2_LOW: True, CONF_COND_CO2_HIGH: True}
    result = await room_page({CONF_WINDOWS: [WINDOW], CONF_ROOM_TEMPERATURE: INDOOR}, co2_on)
    assert result["errors"] == {CONF_CO2: "co2_missing"}

    entities = {CONF_WINDOWS: [WINDOW], CONF_CO2: CO2}
    result = await room_page(entities, {**co2_on, CONF_CO2_LOW: 1200})
    assert result["errors"] == {"conditions": "co2_order"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _page(entities, names={}, conditions={**co2_on, CONF_CO2_LOW: 550.0, CONF_CO2_HIGH: 1300.0}),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert bad.options[CONF_CO2] == CO2
    assert (bad.options[CONF_CO2_LOW], bad.options[CONF_CO2_HIGH]) == (550, 1300)
    assert isinstance(bad.options[CONF_CO2_LOW], int)
    assert (bad.runtime_data.co2_low, bad.runtime_data.co2_high) == (550, 1300)

    # Gruppe: mindestens ein Raum mit CO₂-Sensor
    result = await _menu(hass, "group")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: "Erdgeschoss", CONF_MEMBERS: [kueche.entry_id]},
            conditions={CONF_COND_CO2_HIGH: True},
        ),
    )
    assert result["errors"] == {CONF_MEMBERS: "member_co2_missing"}

    result = await _menu(hass, "group")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _page(
            {CONF_NAME: "Obergeschoss", CONF_MEMBERS: [bad.entry_id, kueche.entry_id]},
            conditions={CONF_COND_CO2_HIGH: True},
        ),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert (bad.runtime_data.co2_low, bad.runtime_data.co2_high) == (None, 1200)
    assert kueche.runtime_data.co2_high is None

    # Raum ohne CO₂-Sensor in dieser Gruppe: kein Fehler, er bekommt nur keine CO₂-Nachrichten
    result = await hass.config_entries.options.async_init(kueche.entry_id)
    assert result["step_id"] == "member"
    assert CONF_CO2 in _keys(result)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _page({CONF_WINDOWS: [DOOR]}, rules=False, names={})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_translations_complete(hass: HomeAssistant) -> None:
    """Jedes Feld hat in jeder Sprache Text und Beschreibung; Menü, Fehler, Abbrüche,
    Entitäten und Nachrichten sind vollständig."""
    steps = {}
    for flow in ("config", "options"):
        steps[(flow, "settings")] = config_flow.settings_schema(DEFAULT_SETTINGS)
        steps[(flow, "group")] = config_flow.group_schema(
            hass, config_flow.DEFAULT_GROUP, with_name=flow == "config"
        )
    room_schema = config_flow.room_schema
    steps[("config", "room")] = room_schema(hass, DEFAULT_ROOM, with_name=True, rules=True)
    steps[("options", "room")] = room_schema(hass, DEFAULT_ROOM, names=True, rules=True)
    steps[("options", "member")] = room_schema(hass, DEFAULT_ROOM, names=True)
    steps[("config", "reconfigure")] = config_flow.reconfigure_schema()
    member_errors = {
        "member_in_other_group",
        "member_room_temperature_missing",
        "member_heating_missing",
        "member_cooled_room_temperature_missing",
        "member_co2_missing",
    }
    errors = {
        "windows_missing",
        "room_temperature_missing",
        "outdoor_missing",
        "heating_missing",
        "cooled_room_temperature_missing",
        "rain_missing",
        "quiet_empty",
        "co2_missing",
        "co2_order",
    }
    files = sorted((Path(config_flow.__file__).parent / "translations").glob("*.json"))
    assert files
    for file in files:
        strings = json.loads(file.read_text(encoding="utf-8"))
        for (flow, step), schema in steps.items():
            texts = strings[flow]["step"][step]
            where = f"{file.name}: {flow}.{step}"
            keys = {str(k) for k, v in schema.schema.items() if not isinstance(v, section)}
            assert keys == set(texts["data"]), f"{where}.data"
            assert keys == set(texts["data_description"]), f"{where}.data_description"
            assert all(texts["data_description"].values()), where
            sections = {str(k): v for k, v in schema.schema.items() if isinstance(v, section)}
            assert set(sections) == set(texts.get("sections", {})), f"{where}.sections"
            for key, part in sections.items():
                part_texts = texts["sections"][key]
                assert part_texts["name"] and part_texts["description"], f"{where}.{key}"
                # Namen: Felder je Fenster (Entitäts-ID), ohne Texte
                inner = {str(k) for k in part.schema.schema}
                assert inner == set(part_texts.get("data", {})), f"{where}.{key}.data"
                assert inner == set(part_texts.get("data_description", {})), f"{where}.{key}"
                assert all(part_texts.get("data_description", {}).values()), f"{where}.{key}"
        assert set(strings["selector"]["level"]["options"]) == set(LEVELS), file.name
        # Raum und Gruppe je eine Seite (keine eigenen Seiten für Namen, Timer, Bedingungen)
        assert set(strings["config"]["step"]) == {
            "user",
            "room",
            "group",
            "settings",
            "reconfigure",
        }, file.name
        assert set(strings["options"]["step"]) == {"room", "member", "group", "settings"}, file.name
        assert set(strings["config"]["step"]["user"]["menu_options"]) == {"room", "group", "settings"}
        assert "{group}" in strings["options"]["step"]["member"]["description"], file.name
        assert set(strings["config"]["error"]) == errors | member_errors | {
            "name_empty",
            "name_exists",
        }, file.name
        assert set(strings["options"]["error"]) == errors | member_errors | {
            "group_needs_room_temperature",
            "group_needs_heating",
        }, file.name
        assert set(strings["config"]["abort"]) == {
            "already_configured",
            "settings_exists",
            "already_in_progress",
            "reconfigure_successful",
            "reconfigure_settings",
        }, file.name
        assert "{name}" in strings["config"]["step"]["reconfigure"]["description"], file.name
        issues = strings["issues"]
        assert set(issues) == {"settings_entities_missing", "room_entities_missing"}, file.name
        for key, texts in issues.items():
            assert texts["title"] and "{entities}" in texts["description"], f"{file.name}: {key}"
        assert "{room}" in issues["room_entities_missing"]["description"], file.name
        entity = strings["entity"]
        assert entity["binary_sensor"]["reminder"]["name"], file.name
        assert entity["binary_sensor"]["reminder"]["state_attributes"]["ventilate"]["name"]
        assert entity["sensor"]["next_reminder"]["name"], file.name
        assert entity["switch"]["monitoring"]["name"], file.name
        assert set(strings["notification"]) == {
            "title",
            "timer",
            "cooled",
            "rain",
            "rain_covered",
            "temperatures",
            "temperature_outdoor",
            "temperature_indoor",
            "indoor_cooler",
            "indoor_warmer",
            "indoor_same",
            "state_open",
            "state_tilted",
            "reason_first",
            "reason_repeat",
            "reason_waited",
            "reason_quiet",
            "reason_rain",
            "reason_rain_quiet",
            "reason_rain_covered",
            "reason_co2_low",
            "reason_co2_high",
            "reason_cooled",
            "reason_cooler",
            "reason_warmer",
            "reason_same",
            "co2_low",
            "co2_high",
            "cond_none",
            "cond_colder",
            "cond_colder_unknown",
            "cond_below",
            "cond_below_unknown",
            "cond_heating",
            "cond_heating_unknown",
            "logbook_reminder",
            "logbook_ventilate",
        }, file.name


# ----------------------------------------------------------------------
# Logbuch: Anlass und Grund
# ----------------------------------------------------------------------


async def test_context_for_logbook(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Entitäten schreiben mit dem Anlass: der Zustandsänderung oder dem Context der Erinnerung.

    Ereignis, Nachricht und Entitäten von Raum und Gruppe teilen sich den Context der
    Erinnerung; sein Elternteil ist der Anlass der Prüfung (hier der Regen).
    """
    _states(hass)
    _settings(hass)
    bad = _room(hass)
    _group(hass, [bad], **{CONF_COND_RAIN: True})
    await _start(hass, bad)
    events = async_capture_events(hass, EVENT_REMINDER)
    entities = (REMINDER, NEXT, GROUP_REMINDER, GROUP_NEXT)

    opened = Context()
    hass.states.async_set(WINDOW, "tilted", {"friendly_name": "Fenster Bad"}, context=opened)
    await hass.async_block_till_done()
    for entity_id in (NEXT, GROUP_NEXT):
        assert hass.states.get(entity_id).context.id == opened.id, entity_id

    # Termin: eigener Context ohne Elternteil. Das Ereignis kommt vor den Zuständen, ist also
    # sein Ursprung: Daran erkennt die Aktivität live den Anlass.
    await _advance(hass, freezer, 30)
    timer = events[0].context
    assert timer.parent_id is None
    assert timer.origin_event is events[0]
    assert notify_calls[0].context.id == timer.id
    for entity_id in entities:
        assert hass.states.get(entity_id).context.id == timer.id, entity_id

    rain = Context()
    hass.states.async_set(RAIN, "on", context=rain)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert events[1].data["reason"] == REASON_RAIN
    assert events[1].context.parent_id == rain.id
    assert notify_calls[1].context.id == events[1].context.id
    assert hass.states.get(REMINDER).context.id == events[1].context.id

    closed = Context()
    hass.states.async_set(WINDOW, "closed", {"friendly_name": "Fenster Bad"}, context=closed)
    await hass.async_block_till_done()
    assert hass.states.get(REMINDER).state == "off"
    for entity_id in entities:
        assert hass.states.get(entity_id).context.id == closed.id, entity_id


async def test_logbook_describe(hass: HomeAssistant) -> None:
    """Logbuch: Name = Fenster (beim Lüften der Raum) und Grund, Nachricht = Art."""
    _states(hass)
    await _start(hass, _room(hass))  # lädt die Texte
    described = {}

    def describe_event(domain: str, event_type: str, describe) -> None:
        described[(domain, event_type)] = describe

    logbook.async_describe_events(hass, describe_event)
    describe = described[(DOMAIN, EVENT_REMINDER)]

    timer = MagicMock(
        data={
            "room": "Bad",
            "window_name": "Fenster Bad",
            "reason": REASON_TIMER,
            "reason_text": "open for more than 10 min; no conditions",
        }
    )
    assert describe(timer) == {
        "name": "Fenster Bad: open for more than 10 min; no conditions",
        "message": "Reminder",
    }
    airing = MagicMock(
        data={
            "room": "Bad",
            "window_name": None,
            "reason": REASON_CO2_HIGH,
            "reason_text": "CO₂ above 1200 ppm (1250 ppm), all windows closed",
        }
    )
    assert describe(airing) == {
        "name": "Bad: CO₂ above 1200 ppm (1250 ppm), all windows closed",
        "message": "Airing suggested",
    }

    # Ohne Grund und ohne geladene Texte (Sprache ohne Übersetzung): nur der Name
    hass.config.language = "fr"
    assert describe(MagicMock(data={"room": "Bad"})) == {"name": "Bad"}


# ----------------------------------------------------------------------
# Umbenennen, Reparaturhinweise, Diagnose
# ----------------------------------------------------------------------


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )


async def test_reconfigure_rename(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Raum und Gruppe umbenennen: Gerät und Nachrichten tragen den neuen Namen, IDs bleiben."""
    _states(hass)
    settings = _settings(hass)
    bad = _room(hass)
    kueche = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    group = _group(hass, [kueche])
    await _start(hass, bad)

    result = await _reconfigure(hass, bad)
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"] == {"name": "Bad"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_NAME: " "})
    assert result["errors"] == {CONF_NAME: "name_empty"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Küche"}
    )
    assert result["errors"] == {CONF_NAME: "name_exists"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: " Gästebad "}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert bad.title == "Gästebad"
    assert bad.data[CONF_NAME] == "Gästebad"
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), bad.entry_id)
    assert device.name == "Gästebad"
    assert hass.states.get(REMINDER) is not None  # Entitäts-ID bleibt

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert notify_calls[-1].data["title"] == "Gästebad"

    result = await _reconfigure(hass, group)
    assert result["description_placeholders"] == {"name": "Obergeschoss"}  # ohne Symbol
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Erdgeschoss"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert group.title == "🏢 Erdgeschoss"
    assert group.data[CONF_NAME] == "Erdgeschoss"
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), group.entry_id)
    assert device.name == "Erdgeschoss"
    assert kueche.runtime_data.group_entry_id == group.entry_id

    result = await _reconfigure(hass, settings)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_settings"


async def test_repair_issues_missing_entities(hass: HomeAssistant) -> None:
    """Fehlende Entitäten: Hinweis je Raum und für die Einstellungen, verschwindet von selbst."""
    _states(hass)
    hass.states.async_set(PHONE, "unknown")
    settings = _settings(hass, **{CONF_NOTIFY_ENTITIES: [PHONE, "notify.weg"]})
    room = _room(
        hass,
        **{CONF_WINDOWS: [WINDOW, "sensor.weg"], CONF_HEATING: "climate.weg", CONF_CO2: "sensor.co2_weg"},
    )
    await _start(hass, room)
    issues = ir.async_get(hass)
    room_issue_id = f"room_entities_missing_{room.entry_id}"

    issue = issues.async_get_issue(DOMAIN, room_issue_id)
    assert issue.translation_key == "room_entities_missing"
    assert issue.translation_placeholders == {
        "room": "Bad",
        "entities": "sensor.weg, climate.weg, sensor.co2_weg",
    }
    issue = issues.async_get_issue(DOMAIN, "settings_entities_missing")
    assert issue.translation_placeholders == {"entities": "notify.weg"}

    # Fenster taucht auf, Heizung steht nur im Register (z. B. Integration nicht geladen)
    await _set(hass, "sensor.weg", "closed")
    issue = issues.async_get_issue(DOMAIN, room_issue_id)
    assert issue.translation_placeholders["entities"] == "climate.weg, sensor.co2_weg"
    er.async_get(hass).async_get_or_create("climate", "test", "weg", suggested_object_id="weg")
    er.async_get(hass).async_get_or_create("sensor", "test", "co2", suggested_object_id="co2_weg")
    await _set(hass, WINDOW, "open")
    assert issues.async_get_issue(DOMAIN, room_issue_id) is None

    hass.config_entries.async_update_entry(
        settings, options={**settings.options, CONF_NOTIFY_ENTITIES: [PHONE]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issues.async_get_issue(DOMAIN, "settings_entities_missing") is None

    hass.config_entries.async_update_entry(
        settings, options={**settings.options, CONF_RAIN_SENSOR: "binary_sensor.weg"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issues.async_get_issue(DOMAIN, "settings_entities_missing") is not None
    assert await hass.config_entries.async_unload(settings.entry_id)
    assert issues.async_get_issue(DOMAIN, "settings_entities_missing") is None


async def test_diagnostics(hass: HomeAssistant) -> None:
    """Diagnose von Einstellungen, Raum und Gruppe; alles als JSON speicherbar."""
    _states(hass)
    settings = _settings(hass)
    bad = _room(hass)
    group = _group(hass, [bad, "geloescht"], **_quiet("22:00:00", "06:00:00"))
    await _start(hass, bad)
    await _set(hass, WINDOW, "tilted")  # START ist 00:00 Ortszeit: in der Ruhezeit

    result = await diagnostics.async_get_config_entry_diagnostics(hass, settings)
    json.dumps(result)
    assert result["entry"]["state"] == "loaded"
    assert result["entity_states"][OUTDOOR] == "5"
    assert result["missing_entities"] == [PHONE]
    assert "runtime" not in result

    result = await diagnostics.async_get_config_entry_diagnostics(hass, bad)
    json.dumps(result)
    runtime = result["runtime"]
    assert runtime["group"] == group.entry_id
    assert runtime["owners"] == []
    assert runtime["levels"] == REASON_LEVELS
    assert runtime["notify_targets"] == {
        LEVEL_HINT: [PHONE],
        LEVEL_WARNING: [PHONE],
        LEVEL_CRITICAL: [PHONE],
    }
    assert runtime["effective_settings"]["quiet"] == ["22:00", "06:00"]
    assert runtime["effective_settings"]["quiet_rain"] is False
    assert runtime["entity_states"][WINDOW] == "tilted"
    assert runtime["missing_entities"] == []
    assert runtime["conditions_met"] is True
    window = runtime["windows"][WINDOW]
    assert window["level"] == "tilted"
    assert dt_util.parse_datetime(window["due"]) == START + timedelta(minutes=30)
    assert dt_util.parse_datetime(runtime["next_reminder"]) == START + timedelta(hours=6)
    assert runtime["quiet_until"] == runtime["next_reminder"]

    result = await diagnostics.async_get_config_entry_diagnostics(hass, group)
    json.dumps(result)
    assert result["entry"]["options"][CONF_MEMBERS] == [bad.entry_id, "geloescht"]
    assert result["runtime"]["members"] == {
        bad.entry_id: {"title": "Bad", "state": "loaded"},
        "geloescht": None,
    }
    assert result["runtime"]["enabled"] is True
    assert dt_util.parse_datetime(result["runtime"]["next_reminder"]) == START + timedelta(hours=6)


# ----------------------------------------------------------------------
# Besitzer
# ----------------------------------------------------------------------

OWNER = "person.alex"


def _device(hass: HomeAssistant, name: str, *, notify: bool = True) -> str:
    """Gerät der Handy-App mit Tracker und (optional) notify.<name>; gibt den Tracker zurück."""
    app = MockConfigEntry(domain="mobile_app", title=name)
    app.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=app.entry_id, identifiers={("mobile_app", name)}
    )
    registry = er.async_get(hass)
    if notify:
        registry.async_get_or_create(
            "notify", "mobile_app", name, device_id=device.id, suggested_object_id=name
        )
    return registry.async_get_or_create(
        "device_tracker", "mobile_app", name, device_id=device.id, suggested_object_id=name
    ).entity_id


def _targets(notify_calls, room: str) -> list[list[str]]:
    """Empfänger der Nachrichten eines Raums (Titel = Raumname), in Reihenfolge."""
    return [call.data["entity_id"] for call in notify_calls if call.data["title"] == room]


def _room_issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"room_entities_missing_{entry.entry_id}")


async def test_owner_gets_messages(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Raum mit Besitzer: nur seine Geräte, bevorzugt die aus den Einstellungen; findet sich
    keins, alle aus den Einstellungen."""
    caplog.set_level(logging.INFO)
    _states(hass)
    phone = _device(hass, "alex_handy")
    tablet = _device(hass, "alex_tablet")
    watch = _device(hass, "alex_uhr", notify=False)
    _device(hass, "isabel_handy")
    trackers = [phone, tablet, watch, "device_tracker.ohne_register"]
    hass.states.async_set(OWNER, "home", {"device_trackers": trackers})
    everyone = [PHONE, "notify.isabel_handy", "notify.alex_handy"]
    settings = _settings(hass, **{CONF_NOTIFY_ENTITIES: everyone})
    room = _room(hass, **{CONF_OWNER: OWNER})
    _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    await _start(hass, room)

    # Gerät des Besitzers aus den Einstellungen: nur dieses (nicht das Tablet);
    # der Raum ohne Besitzer geht weiter an alle
    await _set(hass, WINDOW, "open")
    await _set(hass, DOOR, "on")
    await _advance(hass, freezer, 10)
    assert _targets(notify_calls, "Bad") == [["notify.alex_handy"]]
    assert _targets(notify_calls, "Küche") == [everyone]
    assert "Bad: Erinnerung (timer, warning) an notify.alex_handy – " in caplog.text
    result = await diagnostics.async_get_config_entry_diagnostics(hass, room)
    assert result["runtime"]["owners"] == [OWNER]  # bis 0.10.0 als Text gespeichert
    assert result["runtime"]["notify_targets"][LEVEL_WARNING] == ["notify.alex_handy"]
    assert _room_issue(hass, room) is None

    # Keins seiner Geräte in den Einstellungen: alle seine Geräte
    hass.config_entries.async_update_entry(
        settings, options={**settings.options, CONF_NOTIFY_ENTITIES: [PHONE]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await _advance(hass, freezer, 15)
    assert _targets(notify_calls, "Bad")[-1] == ["notify.alex_handy", "notify.alex_tablet"]
    assert _targets(notify_calls, "Küche")[-1] == [PHONE]

    # Kein Gerät mehr an der Person: alle aus den Einstellungen, einmal gewarnt
    await _set(hass, OWNER, "home", device_trackers=[watch])
    await _advance(hass, freezer, 15)
    await _advance(hass, freezer, 15)
    assert _targets(notify_calls, "Bad")[-2:] == [[PHONE], [PHONE]]
    assert caplog.text.count("kein Gerät mit Benachrichtigung von person.alex") == 1

    # Wieder ein Gerät da
    await _set(hass, OWNER, "home", device_trackers=[tablet])
    await _advance(hass, freezer, 15)
    assert _targets(notify_calls, "Bad")[-1] == ["notify.alex_tablet"]
    assert caplog.text.count("Geräte von person.alex wieder gefunden") == 1
    assert len(_targets(notify_calls, "Bad")) == 5


async def test_owner_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Gelöschte Person: Reparaturhinweis, Nachrichten an alle aus den Einstellungen."""
    _states(hass)
    _settings(hass)
    room = _room(hass, **{CONF_OWNER: "person.weg"})
    await _start(hass, room)
    issue = _room_issue(hass, room)
    assert issue.translation_placeholders == {"room": "Bad", "entities": "person.weg"}

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert _targets(notify_calls, "Bad") == [[PHONE]]

    # Person wieder da, aber ohne Attribut device_trackers (z. B. noch nicht geladen)
    hass.states.async_set("person.weg", "unknown")
    await _set(hass, OUTDOOR, "4")
    assert _room_issue(hass, room) is None
    await _advance(hass, freezer, 15)
    assert _targets(notify_calls, "Bad") == [[PHONE], [PHONE]]


async def test_several_owners(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mehrere Besitzer: Geräte je Person bestimmt, zusammen ohne Doppelte; fehlt eine Person,
    bekommen die übrigen die Nachricht."""
    _states(hass)
    alex = _device(hass, "alex_handy")
    tablet = _device(hass, "alex_tablet")
    nila = _device(hass, "nila_handy")
    hass.states.async_set(OWNER, "home", {"device_trackers": [alex, tablet]})
    hass.states.async_set("person.nila", "home", {"device_trackers": [nila]})
    hass.states.async_set("person.isabel", "home", {"device_trackers": [alex]})  # geteiltes Gerät
    _settings(hass, **{CONF_NOTIFY_ENTITIES: [PHONE, "notify.alex_handy"]})
    owners = [OWNER, "person.nila", "person.isabel", "person.weg"]
    room = _room(hass, **{CONF_OWNER: owners})
    await _start(hass, room)
    assert _room_issue(hass, room).translation_placeholders["entities"] == "person.weg"

    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert _targets(notify_calls, "Bad") == [["notify.alex_handy", "notify.nila_handy"]]
    assert caplog.text.count("kein Gerät mit Benachrichtigung von person.weg") == 1
    result = await diagnostics.async_get_config_entry_diagnostics(hass, room)
    assert result["runtime"]["owners"] == owners
    assert result["runtime"]["entity_states"]["person.nila"] == "home"


async def test_owner_form_and_values(hass: HomeAssistant) -> None:
    """Formular schlägt die Besitzer als Liste vor, auch einen bis 0.10.0 als Text gespeicherten."""
    for stored, expected in (("person.alex", ["person.alex"]), (["person.alex", "person.nila"], None)):
        schema = config_flow.room_schema(hass, {CONF_OWNER: stored})
        (key,) = [key for key in schema.schema if str(key) == CONF_OWNER]
        assert key.description["suggested_value"] == (expected or stored)
    schema = config_flow.room_schema(hass, {})
    (key,) = [key for key in schema.schema if str(key) == CONF_OWNER]
    assert key.description["suggested_value"] is None
    assert room_owners(None) == room_owners("") == room_owners([]) == []
    assert room_owners("person.alex") == ["person.alex"]
    assert room_owners(("person.alex",)) == ["person.alex"]


# ----------------------------------------------------------------------
# Wichtigkeit
# ----------------------------------------------------------------------

ECHO = "notify.echo_durchsagen"


async def test_level_recipients(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Hinweis nicht an die Durchsagen; Kritisch auch im Raum mit Besitzer an alle."""
    _states(hass)
    phone = _device(hass, "alex_handy")
    hass.states.async_set(OWNER, "home", {"device_trackers": [phone]})
    _settings(hass, **{CONF_NOTIFY_ENTITIES: [PHONE], CONF_ANNOUNCE_ENTITIES: [ECHO]})
    owned = _room(hass, **{CONF_OWNER: [OWNER], CONF_COND_RAIN: True, CONF_RAIN_DELAY: 0})
    free = _room(hass, "Küche", **{CONF_WINDOWS: [DOOR]})
    await _start(hass, owned)

    assert {
        level: owned.runtime_data.notify_targets(level) for level in (LEVEL_HINT, LEVEL_WARNING)
    } == {LEVEL_HINT: ["notify.alex_handy"], LEVEL_WARNING: ["notify.alex_handy"]}
    assert owned.runtime_data.notify_targets(LEVEL_CRITICAL) == ["notify.alex_handy", PHONE, ECHO]
    assert free.runtime_data.notify_targets(LEVEL_HINT) == [PHONE]
    assert free.runtime_data.notify_targets(LEVEL_WARNING) == [PHONE, ECHO]
    assert free.runtime_data.notify_targets(LEVEL_CRITICAL) == [PHONE, ECHO]

    # Regen im Raum mit Besitzer: kritisch, an alle
    events = async_capture_events(hass, EVENT_REMINDER)
    await _set(hass, WINDOW, "open")
    await _set(hass, RAIN, "on")
    assert events[-1].data["level"] == LEVEL_CRITICAL
    assert _targets(notify_calls, "Bad") == [["notify.alex_handy", PHONE, ECHO]]


async def test_custom_levels(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Wichtigkeit je Art aus den Einstellungen: bestimmt Empfänger und Ereignis.

    Fehlt eine Art oder ist der Wert unbekannt, gilt die Voreinstellung.
    """
    _states(hass)
    levels = {REASON_TIMER: LEVEL_HINT, REASON_RAIN: LEVEL_WARNING, REASON_CO2_LOW: "laut"}
    _settings(hass, **{CONF_ANNOUNCE_ENTITIES: [ECHO], CONF_LEVELS: levels})
    room = _room(hass, **{CONF_COND_RAIN: True})
    await _start(hass, room)
    assert room.runtime_data.levels == {
        **REASON_LEVELS,
        REASON_TIMER: LEVEL_HINT,
        REASON_RAIN: LEVEL_WARNING,
    }
    events = async_capture_events(hass, EVENT_REMINDER)

    # Timer als Hinweis: nicht an die Durchsagen
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert events[-1].data["level"] == LEVEL_HINT
    assert _targets(notify_calls, "Bad") == [[PHONE]]

    # Regen als Warnung: auch an die Durchsagen
    await _set(hass, RAIN, "on")
    assert (events[-1].data["reason"], events[-1].data["level"]) == (REASON_RAIN, LEVEL_WARNING)
    assert _targets(notify_calls, "Bad")[-1] == [PHONE, ECHO]

    assert reason_levels({}) == REASON_LEVELS
    assert reason_levels({CONF_LEVELS: "kaputt"}) == REASON_LEVELS


async def test_mobile_app_urgency(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    notify_calls,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Handy-App über ihren Dienst mit Dringlichkeit, andere über notify.send_message."""
    _states(hass)
    registry = er.async_get(hass)
    app = MockConfigEntry(domain="mobile_app", data={"device_name": "Alex Handy"})
    app.add_to_hass(hass)
    registry.async_get_or_create(
        "notify", "mobile_app", "a", config_entry=app, suggested_object_id="alex_handy"
    )
    # Ohne Dienst, ohne Gerätename, ohne Eintrag: über notify.send_message
    registry.async_get_or_create(
        "notify", "mobile_app", "b", config_entry=app, suggested_object_id="ohne_dienst"
    )
    unnamed = MockConfigEntry(domain="mobile_app", data={})
    unnamed.add_to_hass(hass)
    registry.async_get_or_create(
        "notify", "mobile_app", "c", config_entry=unnamed, suggested_object_id="ohne_name"
    )
    registry.async_get_or_create("notify", "mobile_app", "d", suggested_object_id="ohne_eintrag")
    app_calls = async_mock_service(hass, "notify", "mobile_app_alex_handy")
    assert mobile_app_service(hass, "notify.alex_handy") == "mobile_app_alex_handy"
    assert mobile_app_service(hass, "notify.ohne_dienst") == "mobile_app_alex_handy"
    assert mobile_app_service(hass, PHONE) is None

    targets = [PHONE, "notify.alex_handy", "notify.ohne_name", "notify.ohne_eintrag"]
    _settings(hass, **{CONF_NOTIFY_ENTITIES: targets})
    room = _room(hass, **{CONF_COND_RAIN: True, CONF_CO2: CO2, CONF_COND_CO2_HIGH: True})
    hass.states.async_set(CO2, "800")
    await _start(hass, room)

    # Hinweis (CO₂ hoch): leise
    await _set(hass, CO2, "1300")
    assert app_calls[-1].data["data"] == {"push": {"interruption-level": "passive"}}
    assert notify_calls[-1].data["entity_id"] == [PHONE, "notify.ohne_name", "notify.ohne_eintrag"]
    # Warnung (Timer): normal
    await _set(hass, WINDOW, "open")
    await _advance(hass, freezer, 10)
    assert app_calls[-1].data == {
        "message": notify_calls[-1].data["message"],
        "title": "Bad",
        "data": {"push": {"interruption-level": "active"}},
    }
    # Kritisch (Regen): kritische Mitteilung
    await _set(hass, RAIN, "on")
    assert app_calls[-1].data["data"] == {
        "push": {
            "interruption-level": "critical",
            "sound": {"name": "default", "critical": 1, "volume": 1.0},
        },
        "ttl": 0,
        "priority": "high",
    }
    assert len(app_calls) == len(notify_calls) == 3
    assert app_calls[-1].context.id == notify_calls[-1].context.id

    # Fehler beim Dienst der Handy-App: protokolliert, die anderen bekommen die Nachricht
    async def _fail(call: ServiceCall) -> None:
        raise HomeAssistantError("nicht erreichbar")

    hass.services.async_register("notify", "mobile_app_alex_handy", _fail)
    await _set(hass, RAIN, "off")
    await _set(hass, RAIN, "on")
    assert "Nachricht an notify.alex_handy nicht gesendet: nicht erreichbar" in caplog.text
    assert len(notify_calls) == 4


# ----------------------------------------------------------------------
# Regenschutz durch Rollläden von CoverManager
# ----------------------------------------------------------------------

COVER = "cover.bad"


def _cover_manager(hass: HomeAssistant, cover: str, contacts, position=30) -> MockConfigEntry:
    """Rollladen-Eintrag von CoverManager (nur was DoorWindowManager liest)."""
    entry = MockConfigEntry(
        domain="cover_manager",
        data={"cover": cover},
        options={"contacts": contacts, "ventilation_position": position, "ventilate": True},
    )
    entry.add_to_hass(hass)
    return entry


async def test_cover_manager_lookup(hass: HomeAssistant) -> None:
    """Rollläden je Fenster aus CoverManager, unpassende Einträge zählen nicht."""
    _cover_manager(hass, "cover.b", [WINDOW, DOOR], 40)
    _cover_manager(hass, "cover.a", [WINDOW])
    MockConfigEntry(domain="cover_manager", data={"entry_type": "group"}, options={}).add_to_hass(hass)
    _cover_manager(hass, "cover.kaputt", "sensor.fenster_bad")  # Kontakte keine Liste
    _cover_manager(hass, "cover.kaputt2", [WINDOW], "dreißig")
    MockConfigEntry(  # ohne Lüftungsposition: Voreinstellung von CoverManager
        domain="cover_manager", data={"cover": "cover.c"}, options={"contacts": [DOOR]}
    ).add_to_hass(hass)
    assert cover_manager_shields(hass, WINDOW) == [("cover.a", 30), ("cover.b", 40)]
    assert cover_manager_shields(hass, DOOR) == [("cover.b", 40), ("cover.c", 30)]
    assert cover_manager_shields(hass, "sensor.anderes") == []

    assert cover_position(hass, "cover.weg") is None
    hass.states.async_set("cover.x", "unavailable")
    assert cover_position(hass, "cover.x") is None
    hass.states.async_set("cover.x", "open", {"current_position": 31})
    assert cover_position(hass, "cover.x") == 31
    hass.states.async_set("cover.x", "open", {"current_position": "kaputt"})
    assert cover_position(hass, "cover.x") is None
    hass.states.async_set("cover.x", "closed")  # ohne Positionsangabe
    assert cover_position(hass, "cover.x") == 0
    hass.states.async_set("cover.x", "open")
    assert cover_position(hass, "cover.x") is None


async def test_rain_covered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Gekippt + Rollladen auf Lüftungsposition: bei Regen nur ein Hinweis; fährt er hoch oder
    wird das Fenster ganz geöffnet, die kritische Erinnerung."""
    _states(hass, window="tilted")
    hass.states.async_set(COVER, "open", {"current_position": 31})  # 30 + Abweichung
    cover_manager = _cover_manager(hass, COVER, [WINDOW])
    _settings(hass, **{CONF_ANNOUNCE_ENTITIES: [ECHO]})
    room = _room(hass, **{CONF_COND_RAIN: True, CONF_RAIN_DELAY: 0})
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)

    await _set(hass, RAIN, "on")
    assert [e.data["reason"] for e in events] == [REASON_RAIN_COVERED]
    assert events[0].data["level"] == LEVEL_HINT
    assert events[0].data["cover_position"] == 31
    assert events[0].data["reason_text"] == (
        "it is raining, but only tilted and the shutter is at 31 % (ventilation position 30 %)"
        + SAME
    )
    assert notify_calls[-1].data["entity_id"] == [PHONE]  # Hinweis: keine Durchsage
    assert notify_calls[-1].data["message"].startswith(
        "It is raining, Fenster Bad is tilted. The shutter is at 31 %, rain should not get in."
    )
    result = await diagnostics.async_get_config_entry_diagnostics(hass, room)
    assert result["runtime"]["covers"] == {WINDOW: [(COVER, 30)]}
    assert result["runtime"]["windows"][WINDOW]["rain_shield"] == (31, 30)
    assert hass.states.get(REMINDER).state == "on"

    # Rollladen bewegt sich, schützt aber weiter: nichts Neues
    await _set(hass, COVER, "open", current_position=10)
    assert len(events) == 1
    # Fährt hoch: kritisch, an alle
    await _set(hass, COVER, "open", current_position=80)
    assert [e.data["reason"] for e in events] == [REASON_RAIN_COVERED, REASON_RAIN]
    assert notify_calls[-1].data["entity_id"] == [PHONE, ECHO]
    await _set(hass, COVER, "closed", current_position=0)
    assert len(events) == 2

    # Neuer Regen bei geschütztem Fenster: wieder nur ein Hinweis
    await _set(hass, RAIN, "off")
    await _set(hass, RAIN, "on")
    assert events[-1].data["reason"] == REASON_RAIN_COVERED
    # Ganz geöffnet: kein Schutz mehr
    await _set(hass, WINDOW, "open")
    assert events[-1].data["reason"] == REASON_RAIN
    assert len(events) == 4

    # Rollladen ohne Wert: kein Schutz
    await _set(hass, WINDOW, "closed")
    await _set(hass, WINDOW, "tilted")
    assert events[-1].data["reason"] == REASON_RAIN_COVERED
    await _set(hass, WINDOW, "closed")
    hass.states.async_set(COVER, "unavailable")
    await _set(hass, WINDOW, "tilted")
    assert events[-1].data["reason"] == REASON_RAIN
    assert len(events) == 6

    # CoverManager geändert: nur eine andere Lüftungsposition lädt den Raum neu
    manager = room.runtime_data
    hass.config_entries.async_update_entry(
        cover_manager, options={**cover_manager.options, "ventilate": False}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert room.runtime_data is manager
    hass.config_entries.async_update_entry(
        cover_manager, options={**cover_manager.options, "ventilation_position": 40}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert room.runtime_data is not manager
    assert room.runtime_data.shields == {WINDOW: [(COVER, 40)]}
    assert room.runtime_data.windows[WINDOW].rain_reminded  # Stand bleibt beim Neuladen


async def test_rain_covered_quiet_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, notify_calls
) -> None:
    """Der Hinweis wartet die Ruhezeit ab, auch mit „Regen auch in der Ruhezeit“."""
    _states(hass, window="tilted")
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    _cover_manager(hass, COVER, [WINDOW])
    _settings(hass)
    room = _room(
        hass,
        **{
            CONF_COND_RAIN: True,
            CONF_QUIET_RAIN: True,
            CONF_TILTED_MINUTES: 120,  # kein Timer dazwischen
            **_quiet("00:00:00", "01:00:00"),
        },
    )
    await _start(hass, room)
    events = async_capture_events(hass, EVENT_REMINDER)
    await _set(hass, RAIN, "on")  # START ist 00:00 Ortszeit
    assert events == []
    await _advance(hass, freezer, 61)
    assert [e.data["reason"] for e in events] == [REASON_RAIN_COVERED]
