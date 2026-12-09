"""Logbuch: Erinnerungen mit ihrem Grund.

Jede Erinnerung feuert door_window_manager_reminder mit einem eigenen Context. Mit ihm schreiben
auch die Entitäten des Raums (und seiner Gruppe) ihren neuen Stand und geht die Nachricht an
die Handys. Das Logbuch nimmt für diese Einträge die Beschreibung des Ereignisses als Anlass:
Die Aktivität zeigt unter „Was ist passiert?“ deren Namen, also Fenster und Grund. Das Ereignis
selbst steht als eigener Eintrag in der Aktivität.

Diese Plattform lädt das Logbuch selbst, sobald es läuft (wie automation/logbook.py).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook.const import LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.components.logbook.models import LazyEventPartialState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.translation import async_get_cached_translations

from .const import DOMAIN, EVENT_REMINDER, REASON_CO2_HIGH


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[
        [str, str, Callable[[LazyEventPartialState], dict[str, Any]]], None
    ],
) -> None:
    """Ereignis door_window_manager_reminder beschreiben."""

    @callback
    def async_describe_reminder(event: LazyEventPartialState) -> dict[str, Any]:
        """Name: „Fenster: Grund“ (Lüften: „Raum: Grund“); Nachricht: Art der Erinnerung.

        Der Name ist das, was die Aktivität als Anlass zeigt; die Nachricht bleibt kurz, weil
        die Aktivität sie neben dem Namen in eine Zeile setzt. Läuft auch im Thread des
        Recorders: liest nur das Ereignis und die Texte, die die Räume beim Start geladen haben.
        """
        data = event.data
        subject = data.get("window_name") or data.get("room") or DOMAIN
        reason = data.get("reason_text")
        described: dict[str, Any] = {
            LOGBOOK_ENTRY_NAME: f"{subject}: {reason}" if reason else subject
        }
        kind = "logbook_ventilate" if data.get("reason") == REASON_CO2_HIGH else "logbook_reminder"
        texts = async_get_cached_translations(hass, hass.config.language, "notification", DOMAIN)
        if message := texts.get(f"component.{DOMAIN}.notification.{kind}"):
            described[LOGBOOK_ENTRY_MESSAGE] = message
        return described

    async_describe_event(DOMAIN, EVENT_REMINDER, async_describe_reminder)
