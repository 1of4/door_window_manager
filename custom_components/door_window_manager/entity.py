"""Gemeinsame Basisklasse der Entitäten von Räumen und Gruppen."""

from __future__ import annotations

from homeassistant.core import Context, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .room import RoomManager
from .room_group import GroupManager
from .settings import device_name

type Manager = RoomManager | GroupManager


class RoomEntity(Entity):
    """Basis: ein Gerät pro Raum bzw. Gruppe."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: Manager, key: str) -> None:
        self._manager = manager
        entry = manager.entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name(entry),
            manufacturer="DoorWindowManager",
            model=manager.DEVICE_MODEL,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._manager.async_add_listener(self._async_manager_updated))

    @callback
    def _async_manager_updated(self, context: Context | None) -> None:
        """Neuen Stand schreiben, mit dem Anlass der Änderung.

        Anlass: die Erinnerung oder die Zustandsänderung, die die Prüfung ausgelöst hat. Das
        Logbuch zeigt ihn unter „Was ist passiert?“. Ohne Anlass bleibt der bisherige Context.
        """
        if context is not None:
            self.async_set_context(context)
        self.async_write_ha_state()
