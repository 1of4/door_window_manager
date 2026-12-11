"""Logbuch mit Recorder: Anlass und Grund der Erinnerungen in der Aktivität.

Prüft die Auswertung des Logbuchs selbst, also Context und logbook.py zusammen. Eigene Datei,
weil der Recorder vor hass angelegt werden muss.
"""

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from homeassistant.components.logbook.helpers import async_determine_event_types
from homeassistant.components.logbook.processor import EventProcessor
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.door_window_manager.const import (
    CONF_COND_RAIN,
    CONF_RAIN_DELAY,
    DOMAIN,
    EVENT_REMINDER,
)

from .test_door_window_manager import (
    RAIN,
    REMINDER,
    WINDOW,
    _room,
    _set,
    _settings,
    _start,
    _states,
)


@pytest.fixture(autouse=True)
def mock_recorder_before_hass(async_setup_recorder_instance) -> None:
    """Recorder vor hass anlegen (Voraussetzung für recorder_mock)."""


async def _logbook(
    hass: HomeAssistant, start: datetime, entity_ids: list[str] | None = None
) -> list[dict[str, Any]]:
    """Einträge, wie sie die Aktivität abfragt (logbook/get_events)."""
    processor = EventProcessor(
        hass,
        async_determine_event_types(hass, entity_ids, None),
        entity_ids,
        None,
        None,
        timestamp=True,
        include_entity_name=False,
    )
    end = dt_util.utcnow() + timedelta(seconds=1)
    return await get_instance(hass).async_add_executor_job(processor.get_events, start, end)


async def test_logbook_shows_reason(recorder_mock, hass: HomeAssistant) -> None:
    """Erinnerung: Anlass mit Grund; Schließen: das Fenster; Ereignis als eigener Eintrag."""
    start = dt_util.utcnow()
    # Das Logbuch hängt vom Frontend ab, dessen Paket in den Tests fehlt
    hass.config.components.add("frontend")
    with patch("homeassistant.components.logbook.frontend.async_register_built_in_panel"):
        assert await async_setup_component(hass, "logbook", {})
    async_mock_service(hass, "notify", "send_message")
    _states(hass)
    _settings(hass)
    await _start(hass, _room(hass, **{CONF_COND_RAIN: True, CONF_RAIN_DELAY: 0}))

    await _set(hass, WINDOW, "tilted")
    await _set(hass, RAIN, "on")
    closed = Context()
    hass.states.async_set(WINDOW, "closed", {"friendly_name": "Fenster Bad"}, context=closed)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    reason = (
        "Fenster Bad: it is raining, regardless of timer and conditions. "
        "Inside as warm as when opened (21.0 °C)"
    )

    # Aktivität des Raums (Gerät, Entität): Einträge der Erinnerung mit ihrem Anlass
    rows = await _logbook(hass, start, [REMINDER])
    on = next(row for row in rows if row["state"] == "on")
    assert on["context_event_type"] == EVENT_REMINDER
    assert on["context_domain"] == DOMAIN
    assert on["context_name"] == reason
    assert on["context_message"] == "Reminder"
    off = rows[-1]
    assert (off["state"], off["context_entity_id"], off["context_state"]) == (
        "off",
        WINDOW,
        "closed",
    )

    # Ganze Aktivität: das Ereignis als eigener Eintrag, sein Anlass ist der Regen
    rows = await _logbook(hass, start)
    (reminder,) = [row for row in rows if row.get("domain") == DOMAIN]
    assert (reminder["name"], reminder["message"]) == (reason, "Reminder")
    assert (reminder["context_entity_id"], reminder["context_state"]) == (RAIN, "on")
