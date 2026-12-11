"""Gruppen: mehrere Räume mit gemeinsamen Timern und Bedingungen.

Eine Gruppe ist ein eigener Eintrag. Sie gibt ihren Räumen Timer und Bedingungen vor;
Fenster, Raumtemperatur und Heizung bleiben beim Raum. Jeder Raum überwacht und erinnert
weiter selbst, die Gruppe fasst nur zusammen und hat einen eigenen Schalter „Überwachung“,
der zusätzlich zu den Schaltern der Räume gilt.

Nicht in group.py umbenennen: HA sucht in jeder Integration Module mit den Namen seiner
Integrationsplattformen (group, diagnostics, …) und hielte group.py für die Plattform der
HA-Gruppen.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, Context, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import SIGNAL_ROOM_UPDATED
from .room import RoomManager
from .settings import DATA_GROUP_ENABLED, device_name, group_enabled, group_members

# Räume in diesen Zuständen zählen mit (beim Laden schon, beim Entladen nicht mehr)
_COUNTED_STATES = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)


def _entry_device(hass: HomeAssistant, entry_id: str) -> dr.DeviceEntry | None:
    """Gerät eines Raums oder einer Gruppe (jeder Eintrag hat genau eins)."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
    return devices[0] if devices else None


@callback
def async_link_room_device(
    hass: HomeAssistant, room_entry_id: str, group_entry_id: str | None
) -> None:
    """Gerät des Raums „verbunden über“ das Gerät seiner Gruppe, ohne Gruppe über keins.

    Direkt im Geräteregister statt per via_device in DeviceInfo: Fehlt via_device dort, lässt
    HA eine alte Verbindung stehen (Raum hat die Gruppe verlassen), und beim Laden des Raums
    gibt es das Gerät einer neuen Gruppe noch nicht. Deshalb verbindet auch die Gruppe ihre
    Räume, sobald ihr Gerät da ist.
    """
    if (device := _entry_device(hass, room_entry_id)) is None:
        return
    via = _entry_device(hass, group_entry_id) if group_entry_id else None
    via_device_id = via.id if via else None
    if device.via_device_id != via_device_id:
        dr.async_get(hass).async_update_device(device.id, via_device_id=via_device_id)


class GroupManager:
    """Laufzeit einer Gruppe: fasst ihre Räume zusammen."""

    DEVICE_MODEL = "Gruppe"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.name = device_name(entry)
        self.members = group_members(entry)
        self._listeners: list[Callable[[Context | None], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []

    # ------------------------------------------------------------------
    # Lebenszyklus
    # ------------------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Nach dem Anlegen der Entitäten (dann gibt es das Gerät der Gruppe)."""
        for entry_id in self.members:
            async_link_room_device(self.hass, entry_id, self.entry.entry_id)
        self._unsubs.append(
            async_dispatcher_connect(self.hass, SIGNAL_ROOM_UPDATED, self._async_room_updated)
        )
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._async_entry_changed
            )
        )
        self._notify()

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _async_room_updated(self, entry_id: str, context: Context | None) -> None:
        """Fenster eines Raums geändert; context: Anlass (z. B. die Erinnerung des Raums)."""
        if entry_id in self.members:
            self._notify(context)

    @callback
    def _async_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Raum geladen, entladen oder gelöscht."""
        if entry.entry_id in self.members:
            self._notify()

    # ------------------------------------------------------------------
    # Schnittstelle für Entitäten (wie beim Raum)
    # ------------------------------------------------------------------

    @callback
    def async_add_listener(
        self, update_callback: Callable[[Context | None], None]
    ) -> Callable[[], None]:
        self._listeners.append(update_callback)

        @callback
        def remove() -> None:
            self._listeners.remove(update_callback)

        return remove

    @property
    def enabled(self) -> bool:
        return group_enabled(self.hass, self.entry.entry_id)

    @property
    def active(self) -> bool:
        return self.enabled

    @callback
    def async_set_enabled(self, enabled: bool, context: Context | None = None) -> None:
        """Überwachung der Gruppe ein/aus. Wieder an: Überfälliges der Räume wird gemeldet.

        context: Anlass, z. B. der Aufruf des Schalters durch einen Benutzer.
        """
        self.hass.data.setdefault(DATA_GROUP_ENABLED, {})[self.entry.entry_id] = enabled
        for manager in self.member_managers():
            manager.async_refresh(context)
        self._notify(context)

    def member_managers(self) -> list[RoomManager]:
        """Geladene Räume der Gruppe."""
        managers = []
        for entry_id in self.members:
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.state not in _COUNTED_STATES:
                continue
            if isinstance(manager := getattr(entry, "runtime_data", None), RoomManager):
                managers.append(manager)
        return managers

    @property
    def reminder_windows(self) -> list[str]:
        return [w for m in self.member_managers() for w in m.reminder_windows]

    @property
    def reminder_reasons(self) -> dict[str, str]:
        return {w: r for m in self.member_managers() for w, r in m.reminder_reasons.items()}

    @property
    def ventilate_rooms(self) -> list[str]:
        return [r for m in self.member_managers() for r in m.ventilate_rooms]

    @property
    def open_windows(self) -> dict[str, dict[str, Any]]:
        return {w: i for m in self.member_managers() for w, i in m.open_windows.items()}

    @property
    def next_reminder(self) -> datetime | None:
        return min(
            (t for m in self.member_managers() if (t := m.next_reminder) is not None),
            default=None,
        )

    def diagnostics(self) -> dict[str, Any]:
        """Laufzeitstand für den Diagnose-Download."""
        members = {}
        for entry_id in self.members:
            entry = self.hass.config_entries.async_get_entry(entry_id)
            members[entry_id] = (
                {"title": entry.title, "state": entry.state.value} if entry else None
            )
        return {
            "enabled": self.enabled,
            "members": members,
            "reminder_windows": self.reminder_windows,
            "next_reminder": self.next_reminder.isoformat() if self.next_reminder else None,
        }

    @callback
    def _notify(self, context: Context | None = None) -> None:
        for update_callback in list(self._listeners):
            update_callback(context)
