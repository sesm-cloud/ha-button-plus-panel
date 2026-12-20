"""Configure sources and Button+ display outputs."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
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
    }
)
_WASTE_ENTITIES = {
    WASTE_BUTTON: "event",
    WASTE_LED: "light",
    WASTE_WALL_LED: "light",
    PAGE_CONTROL: "number",
}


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
                elif any(configured[key] in {top for _, top, _ in slots} for key in preview):
                    errors["base"] = "duplicate_output"
            for key, entity_id in configured.items():
                target = registry.async_get(entity_id)
                if target is None or target.platform != "mqtt" or target.domain != "text":
                    errors[key] = "mqtt_display_only"
            if any(key in user_input for key in _WASTE_ENTITIES):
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
                        target.entity_id in (other.data.get(field) for field in _WASTE_ENTITIES)
                        for other in self._async_current_entries()
                        if entry is None or other.entry_id != entry.entry_id
                    ):
                        errors[key] = "output_in_use"
                if WASTE_WALL_LED in user_input and user_input.get(WASTE_LED) == user_input[WASTE_WALL_LED]:
                    errors[WASTE_WALL_LED] = "separate_wall_led"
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
