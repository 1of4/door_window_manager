"""Zentrale Einstellungen und das Auslesen fremder Entitäten (Temperatur, Heizung, Regen)."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .const import CONF_ENTRY_TYPE, DEFAULT_SETTINGS, DOMAIN, ENTRY_TYPE_SETTINGS

# Thermostat ohne hvac_action: diese Betriebsarten gelten als „heizt“
HEATING_HVAC_MODES = ("heat", "heat_cool", "auto")


def is_settings(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_SETTINGS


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
