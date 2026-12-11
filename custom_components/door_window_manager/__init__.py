"""DoorWindowManager – erinnert an offene und gekippte Fenster."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers.start import async_at_started

from .const import (
    CO2_NOTIFICATION,
    CONF_WINDOWS,
    DOMAIN,
    GROUP_TITLE_PREFIX,
    SETTINGS_TITLE,
    SETTINGS_TITLE_OLD,
)
from .room import DATA_SNAPSHOTS, RoomManager, room_store
from .room_group import GroupManager, async_link_room_device
from .settings import (
    DATA_GROUP_ENABLED,
    SETTINGS_ISSUE,
    async_check_settings_entities,
    async_update_missing_issue,
    group_title,
    is_group,
    is_settings,
)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]

# Räume: RoomManager, Gruppen: GroupManager. Der Eintrag „Einstellungen“ hat keine
# Laufzeitdaten; Räume lesen ihn und ihre Gruppe beim Laden und laden selbst neu, wenn
# sich etwas davon ändert.
type DoorWindowManagerConfigEntry = ConfigEntry[RoomManager | GroupManager | None]


async def async_migrate_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> bool:
    """Einträge älterer Versionen übernehmen.

    1.2: Der Eintrag „Einstellungen“ heißt „⚙️ Einstellungen“ und steht so oben in der Liste;
    einen selbst vergebenen Titel behält er. Einmalig: Wer ihn danach zurück umbenennt, bleibt dabei.

    1.3: Gruppen bekommen „🏢“ vor den Titel und stehen so gleich nach den Einstellungen; Gerät
    und Entitäten heißen ohne. Ebenfalls einmalig.
    """
    if entry.version > 1:
        return False  # von einer neueren Version angelegt
    if entry.minor_version < 2:
        title = entry.title
        if is_settings(entry) and title == SETTINGS_TITLE_OLD:
            title = SETTINGS_TITLE
        hass.config_entries.async_update_entry(entry, title=title, minor_version=2)
    if entry.minor_version < 3:
        title = entry.title
        if is_group(entry) and not title.startswith(GROUP_TITLE_PREFIX):
            title = group_title(title)
        hass.config_entries.async_update_entry(entry, title=title, minor_version=3)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> bool:
    """Einstellungen, einen Raum oder eine Gruppe einrichten."""
    if is_settings(entry):
        entry.runtime_data = None

        @callback
        def _async_started(_: HomeAssistant) -> None:
            async_check_settings_entities(hass, entry)

        # Erst prüfen, wenn HA läuft (vorher fehlen noch Zustände), danach bei jeder Änderung
        entry.async_on_unload(async_at_started(hass, _async_started))
        entry.async_on_unload(entry.add_update_listener(_async_settings_updated))
        return True

    if is_group(entry):
        group = GroupManager(hass, entry)
        entry.runtime_data = group
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        group.async_start()
        entry.async_on_unload(group.async_stop)
        entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
        return True

    manager = RoomManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_link_room_device(hass, entry.entry_id, manager.group_entry_id)
    await manager.async_start()
    entry.async_on_unload(manager.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> bool:
    """Einstellungen, einen Raum oder eine Gruppe entladen."""
    if is_settings(entry):
        async_update_missing_issue(hass, SETTINGS_ISSUE, SETTINGS_ISSUE, [])
        return True
    if isinstance(entry.runtime_data, RoomManager):
        # Sofort schreiben: danach steht kein verzögertes Speichern mehr aus
        await entry.runtime_data.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> None:
    """Gelöschter Raum: gemerkten Stand, Datei und Benachrichtigungen in HA entfernen.

    Gelöschte Gruppe: Stand ihres Schalters vergessen.
    """
    if is_settings(entry):
        return
    if is_group(entry):
        hass.data.get(DATA_GROUP_ENABLED, {}).pop(entry.entry_id, None)
        return
    hass.data.get(DATA_SNAPSHOTS, {}).pop(entry.entry_id, None)
    await room_store(hass, entry.entry_id).async_remove()
    for key in (*entry.options.get(CONF_WINDOWS, []), CO2_NOTIFICATION):
        persistent_notification.async_dismiss(hass, f"{DOMAIN}_{entry.entry_id}_{key}")


async def _async_settings_updated(
    hass: HomeAssistant, entry: DoorWindowManagerConfigEntry
) -> None:
    """Einstellungen geändert: fehlende Entitäten neu prüfen (die Räume laden selbst neu)."""
    if hass.state is CoreState.running:
        async_check_settings_entities(hass, entry)


async def _async_entry_updated(hass: HomeAssistant, entry: DoorWindowManagerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
