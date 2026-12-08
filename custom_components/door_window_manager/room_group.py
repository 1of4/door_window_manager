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
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import SIGNAL_ROOM_UPDATED
from .room import RoomManager
from .settings import DATA_GROUP_ENABLED, group_enabled, group_members

# Räume in diesen Zuständen zählen mit (beim Laden schon, beim Entladen nicht mehr)
_COUNTED_STATES = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)


class GroupManager:
    """Laufzeit einer Gruppe: fasst ihre Räume zusammen."""

    DEVICE_MODEL = "Gruppe"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.name = entry.title
        self.members = group_members(entry)
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubs: list[CALLBACK_TYPE] = []

    # ------------------------------------------------------------------
    # Lebenszyklus
    # ------------------------------------------------------------------

    @callback
    def async_start(self) -> None:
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
    def _async_room_updated(self, entry_id: str) -> None:
        """Fenster eines Raums geändert."""
        if entry_id in self.members:
            self._notify()

    @callback
    def _async_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Raum geladen, entladen oder gelöscht."""
        if entry.entry_id in self.members:
            self._notify()

    # ------------------------------------------------------------------
    # Schnittstelle für Entitäten (wie beim Raum)
    # ------------------------------------------------------------------

    @callback
    def async_add_listener(self, update_callback: CALLBACK_TYPE) -> Callable[[], None]:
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
    def async_set_enabled(self, enabled: bool) -> None:
        """Überwachung der Gruppe ein/aus. Wieder an: Überfälliges der Räume wird gemeldet."""
        self.hass.data.setdefault(DATA_GROUP_ENABLED, {})[self.entry.entry_id] = enabled
        for manager in self.member_managers():
            manager.async_refresh()
        self._notify()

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
    def open_windows(self) -> dict[str, dict[str, Any]]:
        return {w: i for m in self.member_managers() for w, i in m.open_windows.items()}

    @property
    def next_reminder(self) -> datetime | None:
        return min(
            (t for m in self.member_managers() if (t := m.next_reminder) is not None),
            default=None,
        )

    @callback
    def _notify(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()
