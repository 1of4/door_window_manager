"""Sensor „Nächste Erinnerung“ pro Raum."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DoorWindowManagerConfigEntry
from .entity import RoomEntity
from .room import RoomManager

# Werte kommen vom Manager, nichts wird abgefragt.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DoorWindowManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    assert manager is not None  # Plattformen gibt es nur für Räume
    async_add_entities([NextReminderSensor(manager)])


class NextReminderSensor(RoomEntity, SensorEntity):
    """Zeitpunkt der nächsten geplanten Erinnerung (leer, wenn keine geplant ist)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "next_reminder")

    @property
    def native_value(self) -> datetime | None:
        return self._manager.next_reminder

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"open_windows": self._manager.open_windows}
