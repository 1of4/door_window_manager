"""Schalter „Überwachung“ pro Raum und Gruppe."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import DoorWindowManagerConfigEntry
from .entity import Manager, RoomEntity

# Schaltet nur einen Wert im Manager, nichts wird abgefragt.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DoorWindowManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    assert manager is not None  # Plattformen gibt es nur für Räume und Gruppen
    async_add_entities([MonitoringSwitch(manager)])


class MonitoringSwitch(RoomEntity, SwitchEntity, RestoreEntity):
    """Erinnerungen für diesen Raum (alle Räume der Gruppe) ein/aus; bleibt über Neustarts erhalten."""

    def __init__(self, manager: Manager) -> None:
        super().__init__(manager, "monitoring")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self._manager.async_set_enabled(last.state != STATE_OFF)

    @property
    def is_on(self) -> bool:
        return self._manager.enabled

    @callback
    def _async_manager_updated(self, context: Context | None) -> None:
        """Den Anlass des Managers nicht übernehmen: Der Schalter ändert sich nur, wenn er
        aufgerufen wird, und behält dafür den Context des Aufrufs (z. B. eines Benutzers)."""
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        # Context des Aufrufs als Anlass weitergeben: Erinnerungen, die dadurch fällig werden,
        # und die übrigen Entitäten zeigen ihn im Logbuch
        self._manager.async_set_enabled(True, self._context)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._manager.async_set_enabled(False, self._context)
