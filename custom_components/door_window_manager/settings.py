"""Einträge (Einstellungen, Räume, Gruppen) und das Auslesen fremder Entitäten."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_CLOSED,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import slugify
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_ANNOUNCE_ENTITIES,
    CONF_ENTRY_TYPE,
    CONF_LEVELS,
    CONF_MEMBERS,
    CONF_NOTIFY_ENTITIES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_RAIN_SENSOR,
    COVER_MANAGER,
    DEFAULT_ROOM,
    DEFAULT_SETTINGS,
    DOMAIN,
    ENTRY_TYPE_GROUP,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_SETTINGS,
    GROUP_KEYS,
    GROUP_TITLE_PREFIX,
    LEVELS,
    REASON_LEVELS,
)

# Reparaturhinweise „Entitäten fehlen“: einer für die Einstellungen, je Raum einer
SETTINGS_ISSUE = "settings_entities_missing"
ROOM_ISSUE = "room_entities_missing"

# Thermostat ohne hvac_action: diese Betriebsarten gelten als „heizt“
HEATING_HVAC_MODES = ("heat", "heat_cool", "auto")

# Schalter „Überwachung“ je Gruppe (Eintrags-ID). Liegt hier statt in der Gruppe, damit er
# auch gilt, während die Gruppe neu lädt. Ohne Eintrag: an.
DATA_GROUP_ENABLED: HassKey[dict[str, bool]] = HassKey(f"{DOMAIN}_group_enabled")


def is_settings(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_SETTINGS


def is_group(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GROUP


def group_title(name: str) -> str:
    """Titel des Eintrags einer Gruppe zu ihrem Namen."""
    return f"{GROUP_TITLE_PREFIX}{name}"


def device_name(entry: ConfigEntry) -> str:
    """Name von Gerät und Entitäten: der Titel, bei Gruppen ohne das Symbol davor."""
    if is_group(entry):
        return entry.title.removeprefix(GROUP_TITLE_PREFIX)
    return entry.title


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


def reason_levels(settings: Mapping[str, Any]) -> dict[str, str]:
    """Wichtigkeit je Art laut Einstellungen; fehlt eine oder ist sie unbekannt, die Voreinstellung."""
    stored = settings.get(CONF_LEVELS)
    if not isinstance(stored, Mapping):
        stored = {}
    return {
        reason: stored[reason] if stored.get(reason) in LEVELS else default
        for reason, default in REASON_LEVELS.items()
    }


def read_temperature(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Temperatur eines Sensors, Wetters oder Thermostats in °C; None ohne Wert.

    Umgerechnet aus der Einheit der Entität: Sensor unit_of_measurement, Wetter
    temperature_unit; Thermostate melden in der Einheit von HA. Ist die Einheit keine
    Temperatureinheit oder fehlt sie, gilt die von HA.
    """
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return None
    system_unit = hass.config.units.temperature_unit
    if state.domain == "weather":
        value: Any = state.attributes.get("temperature")
        unit: Any = state.attributes.get("temperature_unit")
    elif state.domain == "climate":
        value = state.attributes.get("current_temperature")
        unit = system_unit
    else:
        value = state.state
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if (number := _number(value)) is None:
        return None
    if unit not in TemperatureConverter.VALID_UNITS:
        unit = system_unit
    return TemperatureConverter.convert(number, unit, UnitOfTemperature.CELSIUS)


def entity_name(hass: HomeAssistant, entity_id: str) -> str:
    """Anzeigename einer Entität; ohne Zustand ihre ID."""
    state = hass.states.get(entity_id)
    return state.name if state is not None else entity_id


def read_number(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Zahlenwert eines Sensors (z. B. CO₂ in ppm); None ohne Wert."""
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return None
    return _number(state.state)


def _number(value: Any) -> float | None:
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
            return bool(action == "heating")
        return state.state in HEATING_HVAC_MODES
    return state.state == STATE_ON


def room_owners(value: Any) -> list[str]:
    """Besitzer eines Raums als Liste (bis 0.10.0 stand dort eine Person als Text)."""
    if isinstance(value, str):
        return [value] if value else []
    return list(value or [])


def person_notify_entities(hass: HomeAssistant, person_id: str) -> list[str]:
    """Benachrichtigungs-Entitäten auf den Geräten einer Person.

    Geräte der Person sind die ihrer Tracker (Attribut device_trackers), z. B. die Handy-App:
    Sie legt Tracker und Benachrichtigung am selben Gerät an. Leer, wenn die Person fehlt.
    """
    if (state := hass.states.get(person_id)) is None:
        return []
    registry = er.async_get(hass)
    devices = {
        entry.device_id
        for tracker in state.attributes.get("device_trackers") or []
        if (entry := registry.async_get(tracker)) is not None and entry.device_id
    }
    return sorted(
        entry.entity_id
        for device_id in devices
        for entry in er.async_entries_for_device(registry, device_id)
        if entry.domain == "notify"
    )


def mobile_app_service(hass: HomeAssistant, entity_id: str) -> str | None:
    """Dienst der Handy-App (notify.mobile_app_<Gerät>) zu einer ihrer Notify-Entitäten.

    Nur über ihn gehen Zusatzdaten wie die Dringlichkeit mit, notify.send_message kennt keine.
    None für andere Entitäten oder wenn es den Dienst nicht gibt.
    """
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.platform != "mobile_app" or entry.config_entry_id is None:
        return None
    app = hass.config_entries.async_get_entry(entry.config_entry_id)
    if app is None or not (device_name := app.data.get("device_name")):
        return None
    service = f"mobile_app_{slugify(device_name)}"
    return service if hass.services.has_service("notify", service) else None


# CoverManager: Rollladen in den Daten, Kontakte und Lüftungsposition in den Optionen eines
# Rollladen-Eintrags (Gruppen haben keinen Rollladen); Voreinstellung der Lüftungsposition
CM_COVER = "cover"
CM_CONTACTS = "contacts"
CM_VENTILATION_POSITION = "ventilation_position"
CM_DEFAULT_VENTILATION_POSITION = 30


def cover_manager_shields(hass: HomeAssistant, window: str) -> list[tuple[str, int]]:
    """Rollläden, die CoverManager mit diesem Fenster als Kontakt steuert, mit Lüftungsposition.

    Liest nur die Einträge von CoverManager; fehlt die Integration oder passt ein Eintrag nicht
    (andere Version), gibt es für ihn keinen Schutz.
    """
    shields: list[tuple[str, int]] = []
    for entry in hass.config_entries.async_entries(COVER_MANAGER):
        cover = entry.data.get(CM_COVER)
        contacts = entry.options.get(CM_CONTACTS)
        if not isinstance(cover, str) or not isinstance(contacts, list) or window not in contacts:
            continue
        try:
            limit = int(entry.options.get(CM_VENTILATION_POSITION, CM_DEFAULT_VENTILATION_POSITION))
        except (TypeError, ValueError):
            continue
        shields.append((cover, limit))
    return sorted(shields)


def cover_position(hass: HomeAssistant, entity_id: str) -> int | None:
    """Position eines Rollladens in % (0 = zu); None ohne Wert. Ohne Positionsangabe: zu = 0."""
    if (state := hass.states.get(entity_id)) is None:
        return None
    if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    position = state.attributes.get("current_position")
    if position is None:
        return 0 if state.state == STATE_CLOSED else None
    try:
        return int(position)
    except (TypeError, ValueError):
        return None


def is_raining(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Regensensor meldet Regen („on“)."""
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return False
    return state.state == STATE_ON


# ----------------------------------------------------------------------
# Fehlende Entitäten (Reparaturhinweise)
# ----------------------------------------------------------------------


def missing_entities(hass: HomeAssistant, entity_ids: list[str | None]) -> list[str]:
    """Eingetragene Entitäten, die es nicht gibt: kein Zustand und nicht im Entitätsregister.

    Eine Entität ohne Wert (z. B. Integration nicht geladen) fehlt nicht, sie steht im Register.
    Erst prüfen, wenn HA gestartet ist, vorher fehlen noch viele Zustände.
    """
    registry = er.async_get(hass)
    return [
        entity_id
        for entity_id in entity_ids
        if entity_id
        and hass.states.get(entity_id) is None
        and registry.async_get(entity_id) is None
    ]


@callback
def async_update_missing_issue(
    hass: HomeAssistant,
    issue_id: str,
    translation_key: str,
    missing: list[str],
    placeholders: dict[str, str] | None = None,
) -> None:
    """Reparaturhinweis „Entitäten fehlen“ anlegen bzw. aktualisieren, ohne fehlende entfernen."""
    if not missing:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=translation_key,
        translation_placeholders={**(placeholders or {}), "entities": ", ".join(missing)},
    )


@callback
def async_check_settings_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Außentemperatur, Regensensor, Benachrichtigungsziele und Durchsagen prüfen."""
    options = entry.options
    entities = [
        options.get(CONF_OUTDOOR_TEMPERATURE),
        options.get(CONF_RAIN_SENSOR),
        *options.get(CONF_NOTIFY_ENTITIES, []),
        *options.get(CONF_ANNOUNCE_ENTITIES, []),
    ]
    async_update_missing_issue(
        hass, SETTINGS_ISSUE, SETTINGS_ISSUE, missing_entities(hass, entities)
    )
