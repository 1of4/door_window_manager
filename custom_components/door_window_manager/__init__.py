"""DoorWindowManager – erinnert an offene und gekippte Fenster."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import CONF_WINDOWS, DOMAIN
from .room import DATA_SNAPSHOTS, RoomManager, room_store
from .settings import is_settings

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]

# Räume: RoomManager. Der Eintrag „Einstellungen“ hat keine Laufzeitdaten; die Räume
# lesen ihn beim Laden und laden selbst neu, wenn er sich ändert.
type DoorWindowManagerConfigEntry = ConfigEntry[RoomManager | None]


async def async_setup_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> bool:
    """Einstellungen oder einen Raum einrichten."""
    if is_settings(entry):
        entry.runtime_data = None
        return True

    manager = RoomManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await manager.async_start()
    entry.async_on_unload(manager.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_room_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> bool:
    """Einstellungen oder einen Raum entladen."""
    if is_settings(entry):
        return True
    # Sofort schreiben: danach steht kein verzögertes Speichern mehr aus
    await entry.runtime_data.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> None:
    """Gelöschter Raum: gemerkten Stand, Datei und Benachrichtigungen in HA entfernen."""
    if is_settings(entry):
        return
    hass.data.get(DATA_SNAPSHOTS, {}).pop(entry.entry_id, None)
    await room_store(hass, entry.entry_id).async_remove()
    for window in entry.options.get(CONF_WINDOWS, []):
        persistent_notification.async_dismiss(hass, f"{DOMAIN}_{entry.entry_id}_{window}")


async def _async_room_updated(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
