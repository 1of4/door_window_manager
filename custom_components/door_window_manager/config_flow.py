"""Config- und Options-Flow für DoorWindowManager: Einstellungen, Räume und Gruppen."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .compat import vol
from .const import (
    CONF_ANNOUNCE_ENTITIES,
    CONF_CO2,
    CONF_CO2_HIGH,
    CONF_CO2_LOW,
    CONF_COLDER_MARGIN,
    CONF_COND_BELOW,
    CONF_COND_CO2_HIGH,
    CONF_COND_CO2_LOW,
    CONF_COND_COLDER,
    CONF_COND_HEATING,
    CONF_COND_QUIET,
    CONF_COND_RAIN,
    CONF_ENTRY_TYPE,
    CONF_HEATING,
    CONF_LEVELS,
    CONF_MEMBERS,
    CONF_NOTIFY_ENTITIES,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_OUTDOOR_THRESHOLD,
    CONF_OWNER,
    CONF_PERSISTENT,
    CONF_QUIET_END,
    CONF_QUIET_RAIN,
    CONF_QUIET_START,
    CONF_RAIN_SENSOR,
    CONF_REPEAT_MINUTES,
    CONF_ROOM_TEMPERATURE,
    CONF_WINDOW_NAMES,
    CONF_WINDOWS,
    DEFAULT_ROOM,
    DEFAULT_SETTINGS,
    DOMAIN,
    ENTRY_TYPE_GROUP,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_SETTINGS,
    GROUP_KEYS,
    LEVELS,
    REASON_LEVELS,
    ROOM_ENTITY_KEYS,
    SETTINGS_TITLE,
    SETTINGS_UNIQUE_ID,
    TIMER_KEYS,
)
from .settings import (
    entity_name,
    find_group,
    group_entries,
    group_members,
    group_options,
    is_group,
    is_settings,
    reason_levels,
    room_entries,
    room_owners,
    settings_entry,
    settings_options,
)

# Voreinstellungen einer neuen Gruppe: Timer und Bedingungen wie bei einem neuen Raum
DEFAULT_GROUP: dict[str, Any] = {CONF_MEMBERS: [], **{key: DEFAULT_ROOM[key] for key in GROUP_KEYS}}

WINDOWS_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": ["binary_sensor", "sensor"]}], "multiple": True}
)
ROOM_TEMPERATURE_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "sensor", "device_class": "temperature"}, {"domain": "climate"}]}
)
HEATING_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": ["climate", "binary_sensor", "switch", "input_boolean"]}]}
)
CO2_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "sensor", "device_class": "carbon_dioxide"}]}
)
# Nur Personen von HA selbst, nicht z. B. die einer anderen Instanz über remote_homeassistant
OWNER_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "person", "integration": "person"}], "multiple": True}
)
OUTDOOR_SELECTOR = selector.EntitySelector(
    {"filter": [{"domain": "sensor", "device_class": "temperature"}, {"domain": "weather"}]}
)
RAIN_SELECTOR = selector.EntitySelector({"filter": [{"domain": "binary_sensor"}]})
NOTIFY_SELECTOR = selector.EntitySelector({"filter": [{"domain": "notify"}], "multiple": True})
LEVEL_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=list(LEVELS),
        translation_key="level",
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
)
SWITCH_SELECTOR = selector.BooleanSelector()
TIME_SELECTOR = selector.TimeSelector()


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


def _ppm() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=300,
            max=5000,
            step=10,
            unit_of_measurement="ppm",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _suggested(values: Mapping[str, Any], key: str) -> dict[str, Any]:
    return {"suggested_value": values.get(key)}


def settings_schema(values: Mapping[str, Any]) -> vol.Schema:
    """Seite „Einstellungen“: gilt für alle Räume. Abschnitt „Wichtigkeit“: je Art eine Auswahl."""
    levels = reason_levels(values)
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
            vol.Optional(
                CONF_ANNOUNCE_ENTITIES, description=_suggested(values, CONF_ANNOUNCE_ENTITIES)
            ): NOTIFY_SELECTOR,
            vol.Required(
                CONF_PERSISTENT, default=values.get(CONF_PERSISTENT, DEFAULT_SETTINGS[CONF_PERSISTENT])
            ): SWITCH_SELECTOR,
            vol.Required(CONF_LEVELS): section(
                vol.Schema(
                    {
                        vol.Required(reason, default=levels[reason]): LEVEL_SELECTOR
                        for reason in REASON_LEVELS
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


def room_schema(values: Mapping[str, Any], with_name: bool) -> vol.Schema:
    """Seite „Raum“: Name (nur beim Anlegen), Fenster, Raumtemperatur, Heizung, CO₂, Besitzer."""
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
    fields[vol.Optional(CONF_CO2, description=_suggested(values, CONF_CO2))] = CO2_SELECTOR
    owners = room_owners(values.get(CONF_OWNER)) or None
    fields[vol.Optional(CONF_OWNER, description={"suggested_value": owners})] = OWNER_SELECTOR
    return vol.Schema(fields)


def names_schema(hass: HomeAssistant, values: Mapping[str, Any]) -> vol.Schema:
    """Seite „Namen“: je Fenster sein Name in den Nachrichten (Feld = Entitäts-ID).

    Vorgeschlagen ist der eigene Name, sonst der Anzeigename der Entität.
    """
    names = values.get(CONF_WINDOW_NAMES) or {}
    return vol.Schema(
        {
            vol.Optional(
                window,
                description={"suggested_value": names.get(window) or entity_name(hass, window)},
            ): selector.TextSelector()
            for window in values[CONF_WINDOWS]
        }
    )


def apply_window_names(
    hass: HomeAssistant, values: Mapping[str, Any], user_input: Mapping[str, Any]
) -> dict[str, Any]:
    """Eigene Namen übernehmen: nur die, die vom Anzeigenamen der Entität abweichen.

    Ein leeres oder unverändertes Feld folgt dem Anzeigenamen, auch wenn er sich später ändert.
    """
    new = {k: v for k, v in values.items() if k != CONF_WINDOW_NAMES}
    names = {}
    for window in values[CONF_WINDOWS]:
        name = str(user_input.get(window) or "").strip()
        if name and name != entity_name(hass, window):
            names[window] = name
    if names:
        new[CONF_WINDOW_NAMES] = names
    return new


def group_schema(hass: HomeAssistant, *, with_name: bool) -> vol.Schema:
    """Seite „Gruppe“: Name (nur beim Anlegen) und Räume."""
    members = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=e.entry_id, label=e.title)
                for e in sorted(room_entries(hass), key=lambda e: e.title)
            ],
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
        )
    )
    fields: dict[Any, Any] = {}
    if with_name:
        fields[vol.Required(CONF_NAME)] = selector.TextSelector()
    fields[vol.Optional(CONF_MEMBERS, default=list)] = members
    return vol.Schema(fields)


def members_errors(
    hass: HomeAssistant, members: list[str], own_group_id: str | None = None
) -> dict[str, str]:
    """Ein Raum darf nur in einer Gruppe sein."""
    for group in group_entries(hass):
        if group.entry_id != own_group_id and set(members) & set(group_members(group)):
            return {CONF_MEMBERS: "member_in_other_group"}
    return {}


def member_errors(shared: Mapping[str, Any], values: Mapping[str, Any]) -> dict[str, str]:
    """Raum in einer Gruppe: die Bedingungen der Gruppe brauchen seine Entitäten."""
    errors: dict[str, str] = {}
    if shared.get(CONF_COND_COLDER) and not values.get(CONF_ROOM_TEMPERATURE):
        errors[CONF_ROOM_TEMPERATURE] = "group_needs_room_temperature"
    if shared.get(CONF_COND_HEATING) and not values.get(CONF_HEATING):
        errors[CONF_HEATING] = "group_needs_heating"
    return errors


def reconfigure_schema() -> vol.Schema:
    """Seite „Neu konfigurieren“: neuer Name eines Raums oder einer Gruppe."""
    return vol.Schema({vol.Required(CONF_NAME): selector.TextSelector()})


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
            vol.Required(CONF_COND_CO2_LOW, default=values[CONF_COND_CO2_LOW]): SWITCH_SELECTOR,
            vol.Required(CONF_CO2_LOW, default=values[CONF_CO2_LOW]): _ppm(),
            vol.Required(CONF_COND_CO2_HIGH, default=values[CONF_COND_CO2_HIGH]): SWITCH_SELECTOR,
            vol.Required(CONF_CO2_HIGH, default=values[CONF_CO2_HIGH]): _ppm(),
            vol.Required(CONF_COND_QUIET, default=values[CONF_COND_QUIET]): SWITCH_SELECTOR,
            vol.Required(CONF_QUIET_START, default=values[CONF_QUIET_START]): TIME_SELECTOR,
            vol.Required(CONF_QUIET_END, default=values[CONF_QUIET_END]): TIME_SELECTOR,
            vol.Required(CONF_QUIET_RAIN, default=values[CONF_QUIET_RAIN]): SWITCH_SELECTOR,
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


def conditions_errors(
    hass: HomeAssistant,
    values: Mapping[str, Any],
    members: list[Mapping[str, Any]] | None = None,
) -> dict[str, str]:
    """Eingeschaltete Bedingungen brauchen ihre Entitäten.

    Raum: in seinen Werten. Gruppe (members = Optionen ihrer Räume): in jedem Raum, nur den
    CO₂-Sensor in mindestens einem (Räume ohne bekommen keine CO₂-Nachrichten).
    """
    rooms = [values] if members is None else members
    prefix = "" if members is None else "member_"
    settings = settings_options(hass)
    outdoor = settings.get(CONF_OUTDOOR_TEMPERATURE)
    errors: dict[str, str] = {}
    if values[CONF_COND_COLDER]:
        if not all(room.get(CONF_ROOM_TEMPERATURE) for room in rooms):
            errors[CONF_COND_COLDER] = f"{prefix}room_temperature_missing"
        elif not outdoor:
            errors[CONF_COND_COLDER] = "outdoor_missing"
    if values[CONF_COND_BELOW] and not outdoor:
        errors[CONF_COND_BELOW] = "outdoor_missing"
    if values[CONF_COND_HEATING] and not all(room.get(CONF_HEATING) for room in rooms):
        errors[CONF_COND_HEATING] = f"{prefix}heating_missing"
    if values[CONF_COND_RAIN] and not settings.get(CONF_RAIN_SENSOR):
        errors[CONF_COND_RAIN] = "rain_missing"
    has_co2 = any(room.get(CONF_CO2) for room in rooms)
    for key in (CONF_COND_CO2_LOW, CONF_COND_CO2_HIGH):
        if values[key] and not has_co2:
            errors[key] = f"{prefix}co2_missing"
    if (
        values[CONF_COND_CO2_LOW]
        and values[CONF_COND_CO2_HIGH]
        and values[CONF_CO2_LOW] >= values[CONF_CO2_HIGH]
    ):
        errors[CONF_CO2_HIGH] = "co2_order"
    if values[CONF_COND_QUIET] and values[CONF_QUIET_START] == values[CONF_QUIET_END]:
        errors[CONF_QUIET_END] = "quiet_empty"
    return errors


def _member_options(hass: HomeAssistant, members: list[str]) -> list[Mapping[str, Any]]:
    """Optionen der (noch vorhandenen) Räume einer Gruppe."""
    return [
        entry.options
        for entry_id in members
        if (entry := hass.config_entries.async_get_entry(entry_id)) is not None
    ]


class _RoomSteps:
    """Seiten „Namen“ (nur Räume), „Timer“ und „Bedingungen“, gemeinsam für Räume und Gruppen.

    _members ist None für einen Raum, für eine Gruppe die Liste ihrer Räume.
    """

    hass: HomeAssistant
    _values: dict[str, Any]
    _members: list[str] | None = None

    async def async_step_names(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name jedes Fensters in den Nachrichten (nur Räume)."""
        if user_input is not None:
            self._values = apply_window_names(self.hass, self._values, user_input)
            return await self._async_step_after_names()
        return self.async_show_form(  # type: ignore[attr-defined,no-any-return]
            step_id="names", data_schema=names_schema(self.hass, self._values)
        )

    async def _async_step_after_names(self) -> ConfigFlowResult:
        return await self.async_step_timer()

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
            members = None if self._members is None else _member_options(self.hass, self._members)
            errors = conditions_errors(self.hass, values, members)
            if not errors:
                values[CONF_COLDER_MARGIN] = float(values[CONF_COLDER_MARGIN])
                values[CONF_OUTDOOR_THRESHOLD] = float(values[CONF_OUTDOOR_THRESHOLD])
                values[CONF_CO2_LOW] = int(values[CONF_CO2_LOW])
                values[CONF_CO2_HIGH] = int(values[CONF_CO2_HIGH])
                self._values = values
                return self._async_finish()
        return self.async_show_form(  # type: ignore[attr-defined,no-any-return]
            step_id="conditions", data_schema=conditions_schema(values), errors=errors
        )

    def _async_finish(self) -> ConfigFlowResult:  # pragma: no cover - überschrieben
        raise NotImplementedError


class DoorWindowManagerConfigFlow(_RoomSteps, ConfigFlow, domain=DOMAIN):
    """Einstellungen, einen Raum oder eine Gruppe anlegen."""

    VERSION = 1

    def __init__(self) -> None:
        self._name = ""
        self._values: dict[str, Any] = dict(DEFAULT_ROOM)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DoorWindowManagerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["room", "group", "settings"])

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name und Räume der Gruppe; jeder Name nur einmal, jeder Raum in höchstens einer Gruppe."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            self._async_abort_entries_match({CONF_NAME: name})
            members = list(user_input.get(CONF_MEMBERS) or [])
            errors = members_errors(self.hass, members)
            if not name:
                errors[CONF_NAME] = "name_empty"
            if not errors:
                self._name = name
                self._members = members
                self._values = {**DEFAULT_GROUP, CONF_MEMBERS: members}
                return await self.async_step_timer()
        return self.async_show_form(
            step_id="group",
            data_schema=self.add_suggested_values_to_schema(
                group_schema(self.hass, with_name=True), user_input or {}
            ),
            errors=errors,
        )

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
                return await self.async_step_names()
        return self.async_show_form(
            step_id="room", data_schema=room_schema(user_input or {}, with_name=True), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Raum oder Gruppe umbenennen (alles andere über *Konfigurieren*).

        Eintrags-ID, Gerät und Entitäts-IDs bleiben, Geräte- und Entitätsnamen folgen dem Namen.
        """
        entry = self._get_reconfigure_entry()
        if is_settings(entry):
            return self.async_abort(reason="reconfigure_settings")
        errors: dict[str, str] = {}
        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            elif any(
                other.data.get(CONF_NAME) == name
                for other in self._async_current_entries(include_ignore=False)
                if other.entry_id != entry.entry_id
            ):
                errors[CONF_NAME] = "name_exists"
            else:
                return self.async_update_reload_and_abort(
                    entry, title=name, data_updates={CONF_NAME: name}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                reconfigure_schema(), user_input or {CONF_NAME: entry.title}
            ),
            errors=errors,
            description_placeholders={"name": entry.title},
        )

    def _async_finish(self) -> ConfigFlowResult:
        entry_type = ENTRY_TYPE_ROOM if self._members is None else ENTRY_TYPE_GROUP
        return self.async_create_entry(
            title=self._name,
            data={CONF_ENTRY_TYPE: entry_type, CONF_NAME: self._name},
            options=self._values,
        )


class DoorWindowManagerOptionsFlow(_RoomSteps, OptionsFlow):
    """Einstellungen, einen Raum oder eine Gruppe ändern."""

    _group: ConfigEntry  # Gruppe eines Raums (nur Seite „member“)
    _member = False  # Raum in einer Gruppe: nach den Namen fertig

    def __init__(self) -> None:
        self._values: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if is_settings(self.config_entry):
            return await self.async_step_settings()
        if is_group(self.config_entry):
            self._values = {**DEFAULT_GROUP, **self.config_entry.options}
            return await self.async_step_group()
        self._values = {**DEFAULT_ROOM, **self.config_entry.options}
        if (group := find_group(self.hass, self.config_entry.entry_id)) is not None:
            self._group = group
            self._member = True
            return await self.async_step_member()
        return await self.async_step_room()

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            members = list(user_input.get(CONF_MEMBERS) or [])
            errors = members_errors(self.hass, members, self.config_entry.entry_id)
            if not errors:
                self._members = members
                self._values[CONF_MEMBERS] = members
                return await self.async_step_timer()
        # Gelöschte Räume nicht vorschlagen (sonst lehnt die Auswahl sie ab)
        known = {e.entry_id for e in room_entries(self.hass)}
        current = [m for m in group_members(self.config_entry) if m in known]
        return self.async_show_form(
            step_id="group",
            data_schema=self.add_suggested_values_to_schema(
                group_schema(self.hass, with_name=False), user_input or {CONF_MEMBERS: current}
            ),
            errors=errors,
        )

    async def async_step_member(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Raum in einer Gruppe: nur Fenster, Entitäten und Namen, Timer und Bedingungen gibt
        sie vor.

        Die eigenen Timer und Bedingungen bleiben erhalten und gelten wieder, wenn der Raum
        die Gruppe verlässt.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_WINDOWS):
                errors[CONF_WINDOWS] = "windows_missing"
            else:
                values = apply_room_entities(self._values, user_input)
                errors = member_errors(group_options(self._group), values)
                if not errors:
                    self._values = values
                    return await self.async_step_names()
        return self.async_show_form(
            step_id="member",
            data_schema=room_schema(user_input or self._values, with_name=False),
            errors=errors,
            description_placeholders={"group": self._group.title},
        )

    async def _async_step_after_names(self) -> ConfigFlowResult:
        if self._member:  # Timer und Bedingungen gibt die Gruppe vor
            return self._async_finish()
        return await self.async_step_timer()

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
                return await self.async_step_names()
        return self.async_show_form(
            step_id="room",
            data_schema=room_schema(user_input or self._values, with_name=False),
            errors=errors,
        )

    def _async_finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._values)
