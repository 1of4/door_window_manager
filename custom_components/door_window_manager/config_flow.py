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
    CONF_COND_COOLED,
    CONF_COND_HEATING,
    CONF_COND_QUIET,
    CONF_COND_RAIN,
    CONF_COOLED_BY,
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
    CONF_RAIN_DELAY,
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
    device_name,
    entity_name,
    find_group,
    group_entries,
    group_members,
    group_options,
    group_title,
    is_group,
    is_settings,
    reason_levels,
    room_entries,
    room_owners,
    settings_entry,
    settings_options,
)

# Abschnitte der Seiten „Raum“ und „Gruppe“. Die Optionen bleiben flach (ohne Abschnitte).
SECTION_NAMES = "names"
SECTION_TIMER = "timer"
SECTION_CONDITIONS = "conditions"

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


def _entity_fields(values: Mapping[str, Any], *, with_name: bool) -> dict[Any, Any]:
    """Name (nur beim Anlegen), Fenster, Raumtemperatur, Heizung, CO₂-Sensor, Besitzer."""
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
    return fields


def _rule_sections(values: Mapping[str, Any]) -> dict[Any, Any]:
    """Abschnitte „Timer“ und „Bedingungen“ (Raum und Gruppe), aufgeklappt."""
    return {
        vol.Required(SECTION_TIMER): section(timer_schema(values), {"collapsed": False}),
        vol.Required(SECTION_CONDITIONS): section(
            conditions_schema(values), {"collapsed": False}
        ),
    }


def room_schema(
    hass: HomeAssistant,
    values: Mapping[str, Any],
    *,
    with_name: bool = False,
    names: bool = False,
    rules: bool = False,
) -> vol.Schema:
    """Seite „Raum“: Name (nur beim Anlegen) und Entitäten. Darunter die Abschnitte „Namen“
    (names, beim Ändern), „Timer“ und „Bedingungen“ (rules; nicht für einen Raum in einer
    Gruppe, dort gibt sie die Gruppe vor)."""
    fields = _entity_fields(values, with_name=with_name)
    if names:
        fields[vol.Required(SECTION_NAMES)] = section(
            names_schema(hass, values), {"collapsed": True}
        )
    if rules:
        fields.update(_rule_sections(values))
    return vol.Schema(fields)


def names_schema(hass: HomeAssistant, values: Mapping[str, Any]) -> vol.Schema:
    """Abschnitt „Namen“: je Fenster sein Name in den Nachrichten (Feld = Entitäts-ID).

    Vorgeschlagen ist der eigene Name, sonst der Anzeigename der Entität. Felder gibt es für die
    Fenster in values; ein neu ausgewähltes Fenster bekommt seines beim nächsten Öffnen.
    """
    own = values.get(CONF_WINDOW_NAMES) or {}
    return vol.Schema(
        {
            vol.Optional(
                window,
                description={"suggested_value": own.get(window) or entity_name(hass, window)},
            ): selector.TextSelector()
            for window in values.get(CONF_WINDOWS) or []
        }
    )


def apply_window_names(
    hass: HomeAssistant, values: Mapping[str, Any], names: Mapping[str, Any]
) -> dict[str, Any]:
    """Eigene Namen übernehmen: nur die, die vom Anzeigenamen der Entität abweichen.

    Ein leeres oder unverändertes Feld folgt dem Anzeigenamen, auch wenn er sich später ändert;
    Namen entfernter Fenster fallen weg.
    """
    new = {k: v for k, v in values.items() if k != CONF_WINDOW_NAMES}
    own = {}
    for window in values[CONF_WINDOWS]:
        name = str(names.get(window) or "").strip()
        if name and name != entity_name(hass, window):
            own[window] = name
    if own:
        new[CONF_WINDOW_NAMES] = own
    return new


def group_schema(
    hass: HomeAssistant, values: Mapping[str, Any], *, with_name: bool = False
) -> vol.Schema:
    """Seite „Gruppe“: Name (nur beim Anlegen) und Räume, darunter „Timer“ und „Bedingungen“."""
    rooms = sorted(room_entries(hass), key=lambda e: e.title)
    members = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=e.entry_id, label=e.title) for e in rooms],
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
        )
    )
    # Gelöschte Räume nicht vorschlagen (sonst lehnt die Auswahl sie ab)
    known = {e.entry_id for e in rooms}
    current = [m for m in values.get(CONF_MEMBERS) or [] if m in known]
    fields: dict[Any, Any] = {}
    if with_name:
        fields[vol.Required(CONF_NAME, description=_suggested(values, CONF_NAME))] = (
            selector.TextSelector()
        )
    fields[vol.Optional(CONF_MEMBERS, default=list, description={"suggested_value": current})] = (
        members
    )
    fields.update(_rule_sections(values))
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
    """Abschnitt „Timer“: Minuten bis zur Erinnerung und bis zur Wiederholung."""
    return vol.Schema(
        {
            vol.Required(key, default=values[key]): _minutes(0 if key == CONF_REPEAT_MINUTES else 1)
            for key in TIMER_KEYS
        }
    )


def conditions_schema(values: Mapping[str, Any]) -> vol.Schema:
    """Abschnitt „Bedingungen“."""
    return vol.Schema(
        {
            vol.Required(CONF_COND_COLDER, default=values[CONF_COND_COLDER]): SWITCH_SELECTOR,
            vol.Required(CONF_COLDER_MARGIN, default=values[CONF_COLDER_MARGIN]): _degrees(0, 10),
            vol.Required(CONF_COND_BELOW, default=values[CONF_COND_BELOW]): SWITCH_SELECTOR,
            vol.Required(
                CONF_OUTDOOR_THRESHOLD, default=values[CONF_OUTDOOR_THRESHOLD]
            ): _degrees(-20, 30),
            vol.Required(CONF_COND_HEATING, default=values[CONF_COND_HEATING]): SWITCH_SELECTOR,
            vol.Required(CONF_COND_COOLED, default=values[CONF_COND_COOLED]): SWITCH_SELECTOR,
            vol.Required(CONF_COOLED_BY, default=values[CONF_COOLED_BY]): _degrees(0.5, 10),
            vol.Required(CONF_COND_RAIN, default=values[CONF_COND_RAIN]): SWITCH_SELECTOR,
            vol.Required(CONF_RAIN_DELAY, default=values[CONF_RAIN_DELAY]): _minutes(0),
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


def apply_rules(values: Mapping[str, Any], user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Abschnitte „Timer“ und „Bedingungen“ in die (flachen) Optionen übernehmen."""
    new = dict(values)
    timer = user_input.get(SECTION_TIMER) or {}
    new.update({key: int(timer[key]) for key in TIMER_KEYS if key in timer})
    new.update(user_input.get(SECTION_CONDITIONS) or {})
    new[CONF_COLDER_MARGIN] = float(new[CONF_COLDER_MARGIN])
    new[CONF_OUTDOOR_THRESHOLD] = float(new[CONF_OUTDOOR_THRESHOLD])
    new[CONF_COOLED_BY] = float(new[CONF_COOLED_BY])
    new[CONF_RAIN_DELAY] = int(new[CONF_RAIN_DELAY])
    new[CONF_CO2_LOW] = int(new[CONF_CO2_LOW])
    new[CONF_CO2_HIGH] = int(new[CONF_CO2_HIGH])
    return new


def conditions_errors(
    hass: HomeAssistant,
    values: Mapping[str, Any],
    members: list[Mapping[str, Any]] | None = None,
) -> dict[str, str]:
    """Eingeschaltete Bedingungen brauchen ihre Entitäten.

    Raum: in seinen Werten; der Fehler steht am Feld der fehlenden Entität. Gruppe (members =
    Optionen ihrer Räume): in jedem Raum, nur den CO₂-Sensor und für „Raum abgekühlt“ die
    Raumtemperatur in mindestens einem (Räume ohne bekommen diese Nachrichten nicht); der
    Fehler steht an den Räumen. Alle übrigen stehen über
    dem Abschnitt „Bedingungen“: Das Frontend zeigt Fehler in einem Abschnitt nicht am Feld.
    Je Feld nur der erste.
    """
    group = members is not None
    rooms = members if members is not None else [values]
    prefix = "member_" if group else ""
    settings = settings_options(hass)
    outdoor = settings.get(CONF_OUTDOOR_TEMPERATURE)
    errors: dict[str, str] = {}

    def add(field: str, error: str) -> None:
        errors.setdefault(CONF_MEMBERS if group and field != SECTION_CONDITIONS else field, error)

    if values[CONF_COND_COLDER]:
        if not all(room.get(CONF_ROOM_TEMPERATURE) for room in rooms):
            add(CONF_ROOM_TEMPERATURE, f"{prefix}room_temperature_missing")
        elif not outdoor:
            add(SECTION_CONDITIONS, "outdoor_missing")
    if values[CONF_COND_BELOW] and not outdoor:
        add(SECTION_CONDITIONS, "outdoor_missing")
    if values[CONF_COND_HEATING] and not all(room.get(CONF_HEATING) for room in rooms):
        add(CONF_HEATING, f"{prefix}heating_missing")
    if values[CONF_COND_COOLED] and not any(room.get(CONF_ROOM_TEMPERATURE) for room in rooms):
        add(CONF_ROOM_TEMPERATURE, f"{prefix}cooled_room_temperature_missing")
    if values[CONF_COND_RAIN] and not settings.get(CONF_RAIN_SENSOR):
        add(SECTION_CONDITIONS, "rain_missing")
    if (values[CONF_COND_CO2_LOW] or values[CONF_COND_CO2_HIGH]) and not any(
        room.get(CONF_CO2) for room in rooms
    ):
        add(CONF_CO2, f"{prefix}co2_missing")
    if (
        values[CONF_COND_CO2_LOW]
        and values[CONF_COND_CO2_HIGH]
        and values[CONF_CO2_LOW] >= values[CONF_CO2_HIGH]
    ):
        add(SECTION_CONDITIONS, "co2_order")
    if values[CONF_COND_QUIET] and values[CONF_QUIET_START] == values[CONF_QUIET_END]:
        add(SECTION_CONDITIONS, "quiet_empty")
    return errors


def _member_options(hass: HomeAssistant, members: list[str]) -> list[Mapping[str, Any]]:
    """Optionen der (noch vorhandenen) Räume einer Gruppe."""
    return [
        entry.options
        for entry_id in members
        if (entry := hass.config_entries.async_get_entry(entry_id)) is not None
    ]


class DoorWindowManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einstellungen, einen Raum oder eine Gruppe anlegen."""

    VERSION = 1
    # 1.2: Titel „⚙️ Einstellungen“, 1.3: „🏢“ vor dem Titel der Gruppen (siehe async_migrate_entry)
    MINOR_VERSION = 3

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DoorWindowManagerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["room", "group", "settings"])

    async def async_step_room(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Raum auf einer Seite: Name, Entitäten, Timer, Bedingungen; jeder Name nur einmal.

        Namen der Fenster gibt es erst beim Ändern (vorher heißen sie wie ihre Entität).
        """
        errors: dict[str, str] = {}
        values: dict[str, Any] = dict(DEFAULT_ROOM)
        name = ""
        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            self._async_abort_entries_match({CONF_NAME: name})
            values = apply_rules(apply_room_entities(values, user_input), user_input)
            errors = conditions_errors(self.hass, values)
            if not name:
                errors[CONF_NAME] = "name_empty"
            if not values[CONF_WINDOWS]:
                errors[CONF_WINDOWS] = "windows_missing"
            if not errors:
                return self.async_create_entry(
                    title=name,
                    data={CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_NAME: name},
                    options=values,
                )
        return self.async_show_form(
            step_id="room",
            data_schema=room_schema(
                self.hass, {**values, CONF_NAME: name or None}, with_name=True, rules=True
            ),
            errors=errors,
        )

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Gruppe auf einer Seite: Name, Räume, Timer, Bedingungen; jeder Name nur einmal, jeder
        Raum in höchstens einer Gruppe."""
        errors: dict[str, str] = {}
        values: dict[str, Any] = dict(DEFAULT_GROUP)
        name = ""
        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            self._async_abort_entries_match({CONF_NAME: name})
            members = list(user_input.get(CONF_MEMBERS) or [])
            values = apply_rules({**values, CONF_MEMBERS: members}, user_input)
            errors = members_errors(self.hass, members)
            for key, error in conditions_errors(
                self.hass, values, _member_options(self.hass, members)
            ).items():
                errors.setdefault(key, error)
            if not name:
                errors[CONF_NAME] = "name_empty"
            if not errors:
                return self.async_create_entry(
                    title=group_title(name),
                    data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP, CONF_NAME: name},
                    options=values,
                )
        return self.async_show_form(
            step_id="group",
            data_schema=group_schema(
                self.hass, {**values, CONF_NAME: name or None}, with_name=True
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
                title = group_title(name) if is_group(entry) else name
                return self.async_update_reload_and_abort(
                    entry, title=title, data_updates={CONF_NAME: name}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                reconfigure_schema(), user_input or {CONF_NAME: device_name(entry)}
            ),
            errors=errors,
            description_placeholders={"name": device_name(entry)},
        )


class DoorWindowManagerOptionsFlow(OptionsFlow):
    """Einstellungen, einen Raum oder eine Gruppe ändern, jeweils auf einer Seite."""

    _group: ConfigEntry  # Gruppe eines Raums (nur Seite „member“)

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
            return await self.async_step_member()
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
        """Raum: Entitäten, Namen, Timer und Bedingungen."""
        errors: dict[str, str] = {}
        values = self._values
        if user_input is not None:
            values = apply_room_entities(values, user_input)
            values = apply_window_names(self.hass, values, user_input.get(SECTION_NAMES) or {})
            values = apply_rules(values, user_input)
            errors = conditions_errors(self.hass, values)
            if not values[CONF_WINDOWS]:
                errors[CONF_WINDOWS] = "windows_missing"
            if not errors:
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="room",
            data_schema=room_schema(self.hass, values, names=True, rules=True),
            errors=errors,
        )

    async def async_step_member(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Raum in einer Gruppe: nur Entitäten und Namen, Timer und Bedingungen gibt sie vor.

        Die eigenen Timer und Bedingungen bleiben erhalten und gelten wieder, wenn der Raum
        die Gruppe verlässt.
        """
        errors: dict[str, str] = {}
        values = self._values
        if user_input is not None:
            values = apply_room_entities(values, user_input)
            values = apply_window_names(self.hass, values, user_input.get(SECTION_NAMES) or {})
            errors = member_errors(group_options(self._group), values)
            if not values[CONF_WINDOWS]:
                errors = {CONF_WINDOWS: "windows_missing"}
            if not errors:
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="member",
            data_schema=room_schema(self.hass, values, names=True),
            errors=errors,
            description_placeholders={"group": device_name(self._group)},
        )

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Gruppe: Räume, Timer und Bedingungen."""
        errors: dict[str, str] = {}
        values = self._values
        if user_input is not None:
            members = list(user_input.get(CONF_MEMBERS) or [])
            values = apply_rules({**values, CONF_MEMBERS: members}, user_input)
            errors = members_errors(self.hass, members, self.config_entry.entry_id)
            for key, error in conditions_errors(
                self.hass, values, _member_options(self.hass, members)
            ).items():
                errors.setdefault(key, error)
            if not errors:
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="group", data_schema=group_schema(self.hass, values), errors=errors
        )
