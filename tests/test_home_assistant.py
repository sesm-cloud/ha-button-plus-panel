import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest

try:
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowResultType
    from homeassistant.helpers import device_registry as dr, entity_registry as er, floor_registry as fr
    from homeassistant.helpers import label_registry as lr
    from homeassistant.helpers.selector import LabelSelector
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel import async_setup_entry, async_unload_entry
from custom_components.button_plus_panel.config_flow import ButtonPlusPanelConfigFlow
from custom_components.button_plus_panel.const import (
    CLOCK_OUTPUT,
    CONTACTS,
    CONTACT_LABELS,
    COUNTDOWN_OUTPUTS,
    DOMAIN,
    OUTPUTS,
    OVERVIEW_BUTTON,
    OVERVIEW_FLOORS,
    OVERVIEW_FRONT_DOOR,
    OVERVIEW_STATUS_LED,
    OVERVIEW_TEXT_OUTPUTS,
    PAGE_CONTROL,
    TEMPERATURE_SENSOR,
    TEMPERATURE_OUTPUT,
    WASTE_BUTTON,
    WASTE_CALENDAR,
    WASTE_LED,
    WASTE_PREVIEW_TITLE,
    WASTE_PREVIEW_VALUE,
)


class HomeAssistantTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        Path(config.name, ".storage").mkdir()
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.assertTrue(await bootstrap.async_load_base_functionality(self.hass))
        registry = er.async_get(self.hass)
        self.data = {CONTACTS: ["binary_sensor.test_door"]}
        for key in OUTPUTS:
            target = registry.async_get_or_create("text", "mqtt", key, suggested_object_id=key)
            self.data[key] = target.entity_id
            self.hass.states.async_set(target.entity_id, "initial", {"max": 80})

    async def test_config_flow_checks_outputs_and_accepts_mqtt_text(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        form = await flow.async_step_user()
        self.assertEqual(form["type"], FlowResultType.FORM)
        repeated = {**self.data, OUTPUTS[1]: self.data[OUTPUTS[0]]}
        self.assertEqual(
            (await flow.async_step_user(repeated))["errors"]["base"], "duplicate_output"
        )
        result = await flow.async_step_user(self.data)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], self.data)

    async def test_floor_overview_requires_dedicated_mqtt_button_and_distinct_floors(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        registry = er.async_get(self.hass)
        floor_registry = fr.async_get(self.hass)
        mqtt_entry = config_entries.ConfigEntry(
            data={}, discovery_keys=MappingProxyType({}), domain="mqtt", minor_version=1,
            options={}, source=config_entries.SOURCE_IGNORE, subentries_data=None,
            title="Test MQTT", unique_id=None, version=1,
        )
        await self.hass.config_entries.async_add(mqtt_entry)
        devices = dr.async_get(self.hass)
        button = devices.async_get_or_create(
            config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "button")}
        ).id
        other = devices.async_get_or_create(
            config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "other")}
        ).id
        data = {
            **self.data,
            OVERVIEW_FRONT_DOOR: self.data[CONTACTS][0],
            **{key: floor_registry.async_create(key).floor_id for key in OVERVIEW_FLOORS},
            **{
                key: registry.async_get_or_create("text", "mqtt", key, device_id=button).entity_id
                for key in OVERVIEW_TEXT_OUTPUTS
            },
            OVERVIEW_BUTTON: registry.async_get_or_create(
                "event", "mqtt", "overview_press", device_id=button
            ).entity_id,
            PAGE_CONTROL: registry.async_get_or_create("number", "mqtt", "page").entity_id,
        }
        self.assertEqual(
            (await flow.async_step_user(data))["errors"][OVERVIEW_STATUS_LED],
            "overview_required",
        )
        data[OVERVIEW_STATUS_LED] = registry.async_get_or_create(
            "light", "mqtt", "other_led", device_id=other,
            capabilities={"supported_color_modes": ["rgb"]},
        ).entity_id
        self.assertEqual(
            (await flow.async_step_user(data))["errors"][OVERVIEW_STATUS_LED],
            "overview_same_button",
        )
        data[OVERVIEW_STATUS_LED] = registry.async_get_or_create(
            "light", "mqtt", "overview_led", device_id=button,
            capabilities={"supported_color_modes": ["rgb"]},
        ).entity_id
        invalid = {**data, OVERVIEW_FLOORS[1]: data[OVERVIEW_FLOORS[0]]}
        self.assertEqual((await flow.async_step_user(invalid))["errors"][OVERVIEW_FLOORS[1]], "overview_floor")
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)

    async def test_clock_output_can_have_an_outside_temperature_sensor(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        data = {**self.data, TEMPERATURE_SENSOR: "sensor.outside"}
        self.assertEqual(
            (await flow.async_step_user(data))["errors"][TEMPERATURE_SENSOR], "clock_required"
        )
        target = er.async_get(self.hass).async_get_or_create("text", "mqtt", CLOCK_OUTPUT)
        data[CLOCK_OUTPUT] = target.entity_id
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)
        data[TEMPERATURE_OUTPUT] = target.entity_id
        self.assertEqual((await flow.async_step_user(data))["errors"]["base"], "duplicate_output")
        temp = er.async_get(self.hass).async_get_or_create("text", "mqtt", TEMPERATURE_OUTPUT)
        data[TEMPERATURE_OUTPUT] = temp.entity_id
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)

    async def test_config_flow_accepts_multiple_labels_without_contacts(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        form = await flow.async_step_user()
        selector = form["data_schema"].schema[CONTACT_LABELS]
        self.assertIsInstance(selector, LabelSelector)
        self.assertTrue(selector.config["multiple"])
        registry = lr.async_get(self.hass)
        labels = [registry.async_create(name).label_id for name in ("Windows", "Doors")]
        data = {key: value for key, value in self.data.items() if key != CONTACTS}
        data[CONTACT_LABELS] = labels
        result = await flow.async_step_user(data)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], data)

        with_manual = {**data, CONTACTS: self.data[CONTACTS]}
        result = await flow.async_step_user(with_manual)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], with_manual)

    async def test_config_flow_rejects_empty_sources_and_unknown_label(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        data = {**self.data, CONTACTS: [], CONTACT_LABELS: []}
        form = await flow.async_step_user(data)
        self.assertEqual(form["type"], FlowResultType.FORM)
        self.assertEqual(form["errors"], {CONTACTS: "select_contacts"})
        label = lr.async_get(self.hass).async_create("Windows").label_id
        data.update({CONTACTS: self.data[CONTACTS], CONTACT_LABELS: [label, "missing"]})
        form = await flow.async_step_user(data)
        self.assertEqual(form["type"], FlowResultType.FORM)
        self.assertEqual(form["errors"], {CONTACT_LABELS: "invalid_contact_labels"})

    async def test_waste_controls_require_calendar_and_mqtt_entities(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        registry = er.async_get(self.hass)
        button = registry.async_get_or_create("event", "mqtt", WASTE_BUTTON)
        led = registry.async_get_or_create("light", "mqtt", WASTE_LED)
        page = registry.async_get_or_create("number", "mqtt", PAGE_CONTROL)
        data = {**self.data, WASTE_BUTTON: button.entity_id, PAGE_CONTROL: page.entity_id}
        errors = (await flow.async_step_user(data))["errors"]
        self.assertEqual(errors, {
            WASTE_CALENDAR: "waste_fields_required", WASTE_LED: "waste_fields_required"
        })
        data.update({WASTE_CALENDAR: "calendar.waste_test", WASTE_LED: led.entity_id})
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)

    async def test_countdown_outputs_require_calendar_and_distinct_mqtt_text(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        key = COUNTDOWN_OUTPUTS["bulky"]
        data = {**self.data, key: self.data[OUTPUTS[0]]}
        errors = (await flow.async_step_user(data))["errors"]
        self.assertEqual(errors[WASTE_CALENDAR], "countdown_calendar_required")
        self.assertEqual(errors["base"], "duplicate_output")
        target = er.async_get(self.hass).async_get_or_create("text", "mqtt", key)
        data.update({key: target.entity_id, WASTE_CALENDAR: "calendar.waste_test"})
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)

    async def test_waste_preview_requires_two_distinct_mqtt_outputs_and_calendar(self):
        flow = ButtonPlusPanelConfigFlow()
        flow.hass = self.hass
        flow.context = {"source": config_entries.SOURCE_USER}
        registry = er.async_get(self.hass)
        title = registry.async_get_or_create("text", "mqtt", WASTE_PREVIEW_TITLE).entity_id
        data = {**self.data, WASTE_PREVIEW_TITLE: title}
        errors = (await flow.async_step_user(data))["errors"]
        self.assertEqual(errors[WASTE_CALENDAR], "countdown_calendar_required")
        self.assertEqual(errors[WASTE_PREVIEW_VALUE], "waste_preview_pair_required")
        data.update({WASTE_CALENDAR: "calendar.waste_test", WASTE_PREVIEW_VALUE: title})
        self.assertEqual((await flow.async_step_user(data))["errors"]["base"], "duplicate_output")
        value = registry.async_get_or_create("text", "mqtt", WASTE_PREVIEW_VALUE).entity_id
        data[WASTE_PREVIEW_VALUE] = value
        self.assertEqual((await flow.async_step_user(data))["type"], FlowResultType.CREATE_ENTRY)

    async def test_setup_state_change_reconnect_and_unload(self):
        updates = asyncio.Queue()

        async def record(call):
            updates.put_nowait((call.data["entity_id"], call.data["value"]))

        self.hass.services.async_register("text", "set_value", record)
        contact = self.data[CONTACTS][0]
        self.hass.states.async_set(contact, "off")
        registry = er.async_get(self.hass)
        for key in (CLOCK_OUTPUT, TEMPERATURE_OUTPUT):
            output = registry.async_get_or_create("text", "mqtt", key).entity_id
            self.data[key] = output
            self.hass.states.async_set(output, "unknown")
        sensor = self.data[TEMPERATURE_SENSOR] = "sensor.test_outdoor"
        self.hass.states.async_set(sensor, "9.33", {"unit_of_measurement": "°C"})
        entry = config_entries.ConfigEntry(
            data=self.data,
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={},
            source=config_entries.SOURCE_USER,
            state=config_entries.ConfigEntryState.LOADED,
            subentries_data=None,
            title="Test panel",
            unique_id=None,
            version=1,
        )
        house = self.data[OUTPUTS[0]]
        self.assertTrue(await async_setup_entry(self.hass, entry))
        initial = dict([await asyncio.wait_for(updates.get(), 2) for _ in range(len(OUTPUTS) + 2)])
        self.assertEqual(initial[house], "Alle zu")
        self.assertRegex(initial[self.data[CLOCK_OUTPUT]], r"^\d{2}:\d{2}$")
        self.assertEqual(initial[self.data[TEMPERATURE_OUTPUT]], "9 °C")

        self.hass.states.async_set(contact, "on")
        self.assertEqual(await asyncio.wait_for(updates.get(), 2), (house, "1 offen"))
        self.hass.states.async_set(house, "unavailable")
        self.hass.states.async_set(house, "unknown", {"max": 80})
        self.assertEqual(await asyncio.wait_for(updates.get(), 2), (house, "1 offen"))

        self.assertTrue(await async_unload_entry(self.hass, entry))
        await entry._async_process_on_unload(self.hass)
        self.hass.states.async_set(contact, "off")
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(updates.get(), 0.5)
