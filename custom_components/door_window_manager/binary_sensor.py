"""Binärsensor „Erinnerung“ pro Raum und Gruppe."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DoorWindowManagerConfigEntry
from .entity import Manager, RoomEntity

# Werte kommen vom Manager, nichts wird abgefragt.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DoorWindowManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    assert manager is not None  # Plattformen gibt es nur für Räume und Gruppen
    async_add_entities([ReminderSensor(manager)])


class ReminderSensor(RoomEntity, BinarySensorEntity):
    """An, solange an ein offenes Fenster des Raums (der Gruppe) erinnert wurde."""

    def __init__(self, manager: Manager) -> None:
        super().__init__(manager, "reminder")

    @property
    def is_on(self) -> bool:
        return bool(self._manager.reminder_windows)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "windows": self._manager.reminder_windows,
            "reasons": self._manager.reminder_reasons,
            "monitoring": self._manager.active,
            "ventilate": self._manager.ventilate_rooms,
        }
