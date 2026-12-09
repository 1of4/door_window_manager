"""Diagnose-Download: Eintrag, Einstellungen und Laufzeitstand.

Enthält nur Entitäts-IDs, Zustände und Zeiten, keine Zugangsdaten; nichts zu schwärzen.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import DoorWindowManagerConfigEntry
from .const import (
    CONF_ANNOUNCE_ENTITIES,
    CONF_NOTIFY_ENTITIES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_RAIN_SENSOR,
)
from .room import RoomManager
from .room_group import GroupManager
from .settings import is_settings, missing_entities


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DoorWindowManagerConfigEntry
) -> dict[str, Any]:
    """Diagnose eines Eintrags (Einstellungen, Raum oder Gruppe)."""
    result: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "state": entry.state.value,
            "data": dict(entry.data),
            "options": dict(entry.options),
        }
    }
    if is_settings(entry):
        entities = [
            entry.options.get(CONF_OUTDOOR_TEMPERATURE),
            entry.options.get(CONF_RAIN_SENSOR),
            *entry.options.get(CONF_NOTIFY_ENTITIES, []),
            *entry.options.get(CONF_ANNOUNCE_ENTITIES, []),
        ]
        result["entity_states"] = {
            entity_id: state.state if (state := hass.states.get(entity_id)) else None
            for entity_id in entities
            if entity_id
        }
        result["missing_entities"] = missing_entities(hass, entities)
    manager = getattr(entry, "runtime_data", None)
    if isinstance(manager, (RoomManager, GroupManager)):
        result["runtime"] = manager.diagnostics()
    return result
