"""Einträge (Einstellungen, Räume, Gruppen) und das Auslesen fremder Entitäten."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_ENTRY_TYPE,
    CONF_MEMBERS,
    DEFAULT_ROOM,
    DEFAULT_SETTINGS,
    DOMAIN,
    ENTRY_TYPE_GROUP,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_SETTINGS,
    GROUP_KEYS,
)

# Thermostat ohne hvac_action: diese Betriebsarten gelten als „heizt“
HEATING_HVAC_MODES = ("heat", "heat_cool", "auto")

# Schalter „Überwachung“ je Gruppe (Eintrags-ID). Liegt hier statt in der Gruppe, damit er
# auch gilt, während die Gruppe neu lädt. Ohne Eintrag: an.
DATA_GROUP_ENABLED: HassKey[dict[str, bool]] = HassKey(f"{DOMAIN}_group_enabled")


def is_settings(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_SETTINGS


def is_group(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GROUP


def room_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM
    ]


def group_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return [e for e in hass.config_entries.async_entries(DOMAIN) if is_group(e)]


def group_members(entry: ConfigEntry) -> list[str]:
    return list(entry.options.get(CONF_MEMBERS) or [])


def find_group(hass: HomeAssistant, room_entry_id: str) -> ConfigEntry | None:
    """Gruppe, zu der ein Raum gehört (höchstens eine)."""
    for group in group_entries(hass):
        if room_entry_id in group_members(group):
            return group
    return None


def group_options(group: ConfigEntry | None) -> dict[str, Any]:
    """Timer und Bedingungen, die eine Gruppe ihren Räumen vorgibt.

    Fehlt ein Wert (Gruppe aus einer älteren Version), gilt die Voreinstellung, nicht der
    Wert des Raums: Eine Gruppe gibt immer alles vor.
    """
    if group is None:
        return {}
    return {key: group.options.get(key, DEFAULT_ROOM[key]) for key in GROUP_KEYS}


def group_enabled(hass: HomeAssistant, group_entry_id: str | None) -> bool:
    """Überwachung der Gruppe an (ohne Gruppe: an)."""
    if group_entry_id is None:
        return True
    return hass.data.get(DATA_GROUP_ENABLED, {}).get(group_entry_id, True)


def settings_entry(hass: HomeAssistant) -> ConfigEntry | None:
    """Der Eintrag „Einstellungen“ (höchstens einer)."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if is_settings(entry):
            return entry
    return None


def settings_options(hass: HomeAssistant) -> dict[str, Any]:
    """Einstellungen mit Voreinstellungen; ohne Eintrag nur die Voreinstellungen."""
    entry = settings_entry(hass)
    return {**DEFAULT_SETTINGS, **(entry.options if entry else {})}


def read_temperature(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Temperatur eines Sensors, Wetters oder Thermostats; None ohne Wert."""
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return None
    if state.domain == "weather":
        value: Any = state.attributes.get("temperature")
    elif state.domain == "climate":
        value = state.attributes.get("current_temperature")
    else:
        value = state.state
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def heating_active(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    """Heizt gerade? None ohne Wert.

    Thermostat: hvac_action „heating“; meldet es keine hvac_action, zählt die
    Betriebsart (heat, heat_cool, auto). Alles andere (Binärsensor, Schalter,
    input_boolean): „on“.
    """
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return None
    if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if state.domain == "climate":
        action = state.attributes.get("hvac_action")
        if action is not None:
            return action == "heating"
        return state.state in HEATING_HVAC_MODES
    return state.state == STATE_ON


def is_raining(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Regensensor meldet Regen („on“)."""
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return False
    return state.state == STATE_ON
