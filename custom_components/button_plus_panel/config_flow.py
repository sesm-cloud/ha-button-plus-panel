"""Configure sources and Button+ display outputs."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    FloorSelector,
    LabelSelector,
    LabelSelectorConfig,
)

from .const import (
    ALL_OUTPUTS,
    ALARM_PANEL,
    ALARM_SENSORS,
    CLOCK_OUTPUT,
    CONTACTS,
    CONTACT_LABELS,
    COUNTDOWN_OUTPUTS,
    COUNTDOWN_SORT,
    DELIVERY_MODE,
    DOMAIN,
    HOUSE_OUTPUT,
    INFO_OUTPUT,
    OVERVIEW_BACK_BUTTON,
    OVERVIEW_BUTTON,
    OVERVIEW_FLOORS,
    OVERVIEW_FRONT_DOOR,
    OVERVIEW_LIGHT_LABELS,
    OVERVIEW_REQUIRED,
    OVERVIEW_STATUS_ICON,
    OVERVIEW_STATUS_LED,
    OVERVIEW_STATUS_VALUE,
    OVERVIEW_TEXT_OUTPUTS,
    PAGE_CONTROL,
    PRESENCE_MODE,
    SAFETY_OUTPUT,
    TEMPERATURE_OUTPUT,
    TEMPERATURE_SENSOR,
    WASTE_BUTTON,
    WASTE_CALENDAR,
    WASTE_LED,
    WASTE_PREVIEW_OUTPUTS,
    WASTE_WALL_LED,
)
from .countdown_targets import resolve_sorted_targets


def _entity(*domains, multiple=False):
    return EntitySelector(EntitySelectorConfig(domain=list(domains), multiple=multiple))


SCHEMA = vol.Schema(
    {
        vol.Optional(CONTACTS): _entity("binary_sensor", multiple=True),
        vol.Optional(CONTACT_LABELS): LabelSelector(LabelSelectorConfig(multiple=True)),
        vol.Optional(ALARM_PANEL): _entity("alarm_control_panel"),
        vol.Optional(ALARM_SENSORS): _entity("binary_sensor", multiple=True),
        vol.Optional(WASTE_CALENDAR): _entity("calendar"),
        vol.Optional(WASTE_BUTTON): _entity("event"),
        vol.Optional(WASTE_LED): _entity("light"),
        vol.Optional(WASTE_WALL_LED): _entity("light"),
        vol.Optional(PAGE_CONTROL): _entity("number"),
        vol.Optional(DELIVERY_MODE): _entity("input_boolean", "switch"),
        vol.Optional(PRESENCE_MODE): _entity("input_boolean", "switch"),
        vol.Optional(TEMPERATURE_SENSOR): EntitySelector(
            EntitySelectorConfig(filter={"domain": "sensor", "device_class": "temperature"})
        ),
        vol.Required(HOUSE_OUTPUT): _entity("text"),
        vol.Required(SAFETY_OUTPUT): _entity("text"),
        vol.Required(INFO_OUTPUT): _entity("text"),
        vol.Optional(CLOCK_OUTPUT): _entity("text"),
        vol.Optional(TEMPERATURE_OUTPUT): _entity("text"),
        **{vol.Optional(key): _entity("text") for key in COUNTDOWN_OUTPUTS.values()},
        vol.Optional(COUNTDOWN_SORT): BooleanSelector(),
        **{vol.Optional(key): _entity("text") for key in WASTE_PREVIEW_OUTPUTS},
        vol.Optional(OVERVIEW_BUTTON): _entity("event"),
        vol.Optional(OVERVIEW_BACK_BUTTON): _entity("event"),
        vol.Optional(OVERVIEW_STATUS_LED): _entity("light"),
        vol.Optional(OVERVIEW_STATUS_ICON): BooleanSelector(),
        vol.Optional(OVERVIEW_FRONT_DOOR): EntitySelector(
            EntitySelectorConfig(filter={"domain": "binary_sensor", "device_class": "door"})
        ),
        vol.Optional(OVERVIEW_LIGHT_LABELS): LabelSelector(LabelSelectorConfig(multiple=True)),
        **{vol.Optional(key): FloorSelector() for key in OVERVIEW_FLOORS},
        **{vol.Optional(key): _entity("text") for key in OVERVIEW_TEXT_OUTPUTS},
    }
)
_WASTE_ENTITIES = {
    WASTE_BUTTON: "event",
    WASTE_LED: "light",
    WASTE_WALL_LED: "light",
    PAGE_CONTROL: "number",
}
_OVERVIEW_MQTT = {
    OVERVIEW_BUTTON: "event",
    OVERVIEW_BACK_BUTTON: "event",
    OVERVIEW_STATUS_LED: "light",
    PAGE_CONTROL: "number",
}
_OVERVIEW_FIELDS = (set(OVERVIEW_REQUIRED) - {PAGE_CONTROL}) | {
    OVERVIEW_BACK_BUTTON, OVERVIEW_LIGHT_LABELS, OVERVIEW_STATUS_ICON,
}
_CONTROL_FIELDS = _WASTE_ENTITIES.keys() | _OVERVIEW_MQTT.keys()


def _validate_overview(hass, registry, data, errors, other_controls):
    if not any(data.get(key) for key in _OVERVIEW_FIELDS):
        return
    for key in OVERVIEW_REQUIRED:
        if not data.get(key):
            errors[key] = "overview_required"
    floor_registry = fr.async_get(hass)
    selected = set()
    for key in OVERVIEW_FLOORS:
        if floor := data.get(key):
            if floor in selected or floor_registry.async_get_floor(floor) is None:
                errors[key] = "overview_floor"
            selected.add(floor)
    if light_labels := data.get(OVERVIEW_LIGHT_LABELS):
        labels = lr.async_get(hass)
        if any(labels.async_get_label(label) is None for label in light_labels):
            errors[OVERVIEW_LIGHT_LABELS] = "invalid_contact_labels"
    for key, domain in _OVERVIEW_MQTT.items():
        if target_id := data.get(key):
            target = registry.async_get(target_id)
            if target is None or target.platform != "mqtt" or target.domain != domain:
                errors[key] = "mqtt_waste_only"
            elif target_id in other_controls:
                errors[key] = "output_in_use"
    button_id = data.get(OVERVIEW_BUTTON)
    back_id = data.get(OVERVIEW_BACK_BUTTON)
    if data.get(WASTE_BUTTON) and data[WASTE_BUTTON] in (button_id, back_id):
        errors[OVERVIEW_BUTTON] = "duplicate_output"
    if back_id and back_id == button_id:
        errors[OVERVIEW_BACK_BUTTON] = "duplicate_output"
    if led_id := data.get(OVERVIEW_STATUS_LED):
        button = registry.async_get(button_id) if button_id else None
        led = registry.async_get(led_id)
        value_id = data.get(OVERVIEW_STATUS_VALUE)
        value = registry.async_get(value_id) if value_id else None
        if (
            not button or not button.device_id or not led or not value
            or led.device_id != button.device_id or value.device_id != button.device_id
            or "rgb" not in (led.capabilities or {}).get("supported_color_modes", ())
            or led_id in (data.get(WASTE_LED), data.get(WASTE_WALL_LED))
        ):
            errors[OVERVIEW_STATUS_LED] = "overview_same_button"


class ButtonPlusPanelConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a display without issuing device commands."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self._async_form("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self._async_form("reconfigure", user_input)

    async def _async_form(self, step, user_input):
        errors = {}
        entry = self._get_reconfigure_entry() if step == "reconfigure" else None
        if user_input is not None:
            configured = {key: user_input[key] for key in ALL_OUTPUTS if key in user_input}
            outputs = set(configured.values())
            registry = er.async_get(self.hass)
            used = {
                other.data.get(key)
                for other in self._async_current_entries()
                if entry is None or other.entry_id != entry.entry_id
                for key in ALL_OUTPUTS
            }
            labels = user_input.get(CONTACT_LABELS, [])
            if not labels and not user_input.get(CONTACTS):
                errors[CONTACTS] = "select_contacts"
            if labels:
                label_registry = lr.async_get(self.hass)
                if any(label_registry.async_get_label(label) is None for label in labels):
                    errors[CONTACT_LABELS] = "invalid_contact_labels"
            if len(outputs) != len(configured):
                errors["base"] = "duplicate_output"
            elif outputs & used:
                errors["base"] = "output_in_use"
            if (
                TEMPERATURE_SENSOR in user_input
                and CLOCK_OUTPUT not in user_input
                and TEMPERATURE_OUTPUT not in user_input
            ):
                errors[TEMPERATURE_SENSOR] = "clock_required"
            if TEMPERATURE_OUTPUT in user_input and TEMPERATURE_SENSOR not in user_input:
                errors[TEMPERATURE_SENSOR] = "temperature_sensor_required"
            if not user_input.get(WASTE_CALENDAR) and any(
                key in configured for key in (*COUNTDOWN_OUTPUTS.values(), *WASTE_PREVIEW_OUTPUTS)
            ):
                errors[WASTE_CALENDAR] = "countdown_calendar_required"
            preview = set(configured) & set(WASTE_PREVIEW_OUTPUTS)
            for key in WASTE_PREVIEW_OUTPUTS:
                if preview and key not in preview:
                    errors[key] = "waste_preview_pair_required"
            if user_input.get(COUNTDOWN_SORT):
                slots = resolve_sorted_targets(registry, user_input)
                if slots is None:
                    errors[COUNTDOWN_SORT] = "countdown_sort_targets"
                elif (
                    outputs & {top for _, top, _ in slots}
                    or user_input.get(OVERVIEW_STATUS_LED) in {led for _, _, led in slots}
                ):
                    errors["base"] = "duplicate_output"
            for key, entity_id in configured.items():
                target = registry.async_get(entity_id)
                if target is None or target.platform != "mqtt" or target.domain != "text":
                    errors[key] = "mqtt_display_only"
            if any(key in user_input for key in _WASTE_ENTITIES if key != PAGE_CONTROL):
                for key in (WASTE_CALENDAR, WASTE_BUTTON, WASTE_LED):
                    if key not in user_input:
                        errors[key] = "waste_fields_required"
                for key, domain in _WASTE_ENTITIES.items():
                    if key not in user_input:
                        continue
                    target = registry.async_get(user_input[key])
                    if target is None or target.platform != "mqtt" or target.domain != domain:
                        errors[key] = "mqtt_waste_only"
                    elif any(
                        target.entity_id in (other.data.get(field) for field in _CONTROL_FIELDS)
                        for other in self._async_current_entries()
                        if entry is None or other.entry_id != entry.entry_id
                    ):
                        errors[key] = "output_in_use"
                if WASTE_WALL_LED in user_input and user_input.get(WASTE_LED) == user_input[WASTE_WALL_LED]:
                    errors[WASTE_WALL_LED] = "separate_wall_led"
            _validate_overview(
                self.hass, registry, user_input, errors,
                {
                    other.data.get(key)
                    for other in self._async_current_entries()
                    if entry is None or other.entry_id != entry.entry_id
                    for key in _CONTROL_FIELDS
                },
            )
            if not errors:
                if entry is not None:
                    return self.async_update_reload_and_abort(
                        entry, title=user_input[HOUSE_OUTPUT], data=user_input
                    )
                return self.async_create_entry(
                    title=user_input[HOUSE_OUTPUT], data=user_input
                )
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA,
                user_input if user_input is not None else (entry.data if entry else {}),
            ),
            errors=errors,
        )
