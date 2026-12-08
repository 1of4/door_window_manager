"""Config- und Options-Flow für DoorWindowManager: Einstellungen und Räume."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_COND_COLDER,
    CONF_COND_HEATING,
    CONF_COND_RAIN,
    CONF_ENTRY_TYPE,
    CONF_HEATING,
    CONF_NOTIFY_ENTITIES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_OUTDOOR_THRESHOLD,
    CONF_PERSISTENT,
    CONF_RAIN_SENSOR,
    CONF_REPEAT_MINUTES,
    CONF_ROOM_TEMPERATURE,
    CONF_WINDOWS,
    DEFAULT_ROOM,
    DEFAULT_SETTINGS,
    DOMAIN,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_SETTINGS,
    ROOM_ENTITY_KEYS,
    SETTINGS_TITLE,
    SETTINGS_UNIQUE_ID,
    TIMER_KEYS,
)
from .settings import is_settings, settings_entry, settings_options

WINDOWS_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": ["binary_sensor", "sensor"]}], "multiple": True}
)
ROOM_TEMPERATURE_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "sensor", "device_class": "temperature"}, {"domain": "climate"}]}
)
HEATING_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": ["climate", "binary_sensor", "switch", "input_boolean"]}]}
)
OUTDOOR_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "sensor", "device_class": "temperature"}, {"domain": "weather"}]}
)
RAIN_SELECTOR = selector.EntitySelector({"filter": [{"domain": "binary_sensor"}]})
NOTIFY_SELECTOR = selector.EntitySelector({"filter": [{"domain": "notify"}], "multiple": True})
SWITCH_SELECTOR = selector.BooleanSelector()


def _minutes(minimum: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=1440,
            step=1,
            unit_of_measurement="min",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _degrees(minimum: float, maximum: float) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=0.5,
            unit_of_measurement="°C",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _suggested(values: Mapping[str, Any], key: str) -> dict[str, Any]:
    return {"suggested_value": values.get(key)}


def settings_schema(values: Mapping[str, Any]) -> vol.Schema:
    """Seite „Einstellungen“: gilt für alle Räume."""
    return vol.Schema(
        {
            vol.Optional(
                CONF_OUTDOOR_TEMPERATURE, description=_suggested(values, CONF_OUTDOOR_TEMPERATURE)
            ): OUTDOOR_SELECTOR,
            vol.Optional(
                CONF_RAIN_SENSOR, description=_suggested(values, CONF_RAIN_SENSOR)
            ): RAIN_SELECTOR,
            vol.Optional(
                CONF_NOTIFY_ENTITIES, description=_suggested(values, CONF_NOTIFY_ENTITIES)
            ): NOTIFY_SELECTOR,
            vol.Required(
                CONF_PERSISTENT, default=values.get(CONF_PERSISTENT, DEFAULT_SETTINGS[CONF_PERSISTENT])
            ): SWITCH_SELECTOR,
        }
    )


def room_schema(values: Mapping[str, Any], with_name: bool) -> vol.Schema:
    """Seite „Raum“: Name (nur beim Anlegen), Fenster, Raumtemperatur, Heizung."""
    fields: dict[Any, Any] = {}
    if with_name:
        fields[vol.Required(CONF_NAME, description=_suggested(values, CONF_NAME))] = (
            selector.TextSelector()
        )
    fields[vol.Required(CONF_WINDOWS, default=list(values.get(CONF_WINDOWS) or []))] = (
        WINDOWS_SELECTOR
    )
    fields[
        vol.Optional(CONF_ROOM_TEMPERATURE, description=_suggested(values, CONF_ROOM_TEMPERATURE))
    ] = ROOM_TEMPERATURE_SELECTOR
    fields[vol.Optional(CONF_HEATING, description=_suggested(values, CONF_HEATING))] = (
        HEATING_SELECTOR
    )
    return vol.Schema(fields)


def timer_schema(values: Mapping[str, Any]) -> vol.Schema:
    """Seite „Timer“: Minuten bis zur Erinnerung und bis zur Wiederholung."""
    return vol.Schema(
        {
            vol.Required(key, default=values[key]): _minutes(0 if key == CONF_REPEAT_MINUTES else 1)
            for key in TIMER_KEYS
        }
    )


def conditions_schema(values: Mapping[str, Any]) -> vol.Schema:
    """Seite „Bedingungen“."""
    return vol.Schema(
        {
            vol.Required(CONF_COND_COLDER, default=values[CONF_COND_COLDER]): SWITCH_SELECTOR,
            vol.Required(CONF_COLDER_MARGIN, default=values[CONF_COLDER_MARGIN]): _degrees(0, 10),
            vol.Required(CONF_COND_BELOW, default=values[CONF_COND_BELOW]): SWITCH_SELECTOR,
            vol.Required(
                CONF_OUTDOOR_THRESHOLD, default=values[CONF_OUTDOOR_THRESHOLD]
            ): _degrees(-20, 30),
            vol.Required(CONF_COND_HEATING, default=values[CONF_COND_HEATING]): SWITCH_SELECTOR,
            vol.Required(CONF_COND_RAIN, default=values[CONF_COND_RAIN]): SWITCH_SELECTOR,
        }
    )


def apply_room_entities(values: Mapping[str, Any], user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Fenster und optionale Entitäten übernehmen; geleerte Felder entfernen."""
    new = {k: v for k, v in values.items() if k not in ROOM_ENTITY_KEYS}
    new[CONF_WINDOWS] = list(user_input.get(CONF_WINDOWS) or [])
    for key in ROOM_ENTITY_KEYS:
        if user_input.get(key):
            new[key] = user_input[key]
    return new


def conditions_errors(hass: HomeAssistant, values: Mapping[str, Any]) -> dict[str, str]:
    """Eingeschaltete Bedingungen brauchen ihre Entitäten."""
    settings = settings_options(hass)
    outdoor = settings.get(CONF_OUTDOOR_TEMPERATURE)
    errors: dict[str, str] = {}
    if values[CONF_COND_COLDER]:
        if not values.get(CONF_ROOM_TEMPERATURE):
            errors[CONF_COND_COLDER] = "room_temperature_missing"
        elif not outdoor:
            errors[CONF_COND_COLDER] = "outdoor_missing"
    if values[CONF_COND_BELOW] and not outdoor:
        errors[CONF_COND_BELOW] = "outdoor_missing"
    if values[CONF_COND_HEATING] and not values.get(CONF_HEATING):
        errors[CONF_COND_HEATING] = "heating_missing"
    if values[CONF_COND_RAIN] and not settings.get(CONF_RAIN_SENSOR):
        errors[CONF_COND_RAIN] = "rain_missing"
    return errors


class _RoomSteps:
    """Seiten „Timer“ und „Bedingungen“, gemeinsam für Config- und Options-Flow."""

    hass: HomeAssistant
    _values: dict[str, Any]

    async def async_step_timer(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._values.update({key: int(user_input[key]) for key in TIMER_KEYS})
            return await self.async_step_conditions()
        return self.async_show_form(step_id="timer", data_schema=timer_schema(self._values))  # type: ignore[attr-defined,no-any-return]

    async def async_step_conditions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        values = {**self._values, **(user_input or {})}
        if user_input is not None:
            errors = conditions_errors(self.hass, values)
            if not errors:
                values[CONF_COLDER_MARGIN] = float(values[CONF_COLDER_MARGIN])
                values[CONF_OUTDOOR_THRESHOLD] = float(values[CONF_OUTDOOR_THRESHOLD])
                self._values = values
                return self._async_finish()
        return self.async_show_form(  # type: ignore[attr-defined,no-any-return]
            step_id="conditions", data_schema=conditions_schema(values), errors=errors
        )

    def _async_finish(self) -> ConfigFlowResult:  # pragma: no cover - überschrieben
        raise NotImplementedError


class DoorWindowManagerConfigFlow(_RoomSteps, ConfigFlow, domain=DOMAIN):
    """Einstellungen oder einen Raum anlegen."""

    VERSION = 1

    def __init__(self) -> None:
        self._name = ""
        self._values: dict[str, Any] = dict(DEFAULT_ROOM)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DoorWindowManagerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["room", "settings"])

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Höchstens ein Eintrag „Einstellungen“."""
        if settings_entry(self.hass) is not None:
            return self.async_abort(reason="settings_exists")
        await self.async_set_unique_id(SETTINGS_UNIQUE_ID)
        if user_input is not None:
            return self.async_create_entry(
                title=SETTINGS_TITLE,
                data={CONF_ENTRY_TYPE: ENTRY_TYPE_SETTINGS},
                options=user_input,
            )
        return self.async_show_form(step_id="settings", data_schema=settings_schema(DEFAULT_SETTINGS))

    async def async_step_room(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name, Fenster und Entitäten des Raums; jeder Name nur einmal."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            self._async_abort_entries_match({CONF_NAME: name})
            if not name:
                errors[CONF_NAME] = "name_empty"
            if not user_input.get(CONF_WINDOWS):
                errors[CONF_WINDOWS] = "windows_missing"
            if not errors:
                self._name = name
                self._values = apply_room_entities(self._values, user_input)
                return await self.async_step_timer()
        return self.async_show_form(
            step_id="room", data_schema=room_schema(user_input or {}, with_name=True), errors=errors
        )

    def _async_finish(self) -> ConfigFlowResult:
        return self.async_create_entry(
            title=self._name,
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_NAME: self._name},
            options=self._values,
        )


class DoorWindowManagerOptionsFlow(_RoomSteps, OptionsFlow):
    """Einstellungen oder einen Raum ändern."""

    def __init__(self) -> None:
        self._values: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if is_settings(self.config_entry):
            return await self.async_step_settings()
        self._values = {**DEFAULT_ROOM, **self.config_entry.options}
        return await self.async_step_room()

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="settings",
            data_schema=settings_schema({**DEFAULT_SETTINGS, **self.config_entry.options}),
        )

    async def async_step_room(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_WINDOWS):
                errors[CONF_WINDOWS] = "windows_missing"
            else:
                self._values = apply_room_entities(self._values, user_input)
                return await self.async_step_timer()
        return self.async_show_form(
            step_id="room",
            data_schema=room_schema(user_input or self._values, with_name=False),
            errors=errors,
        )

    def _async_finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._values)
