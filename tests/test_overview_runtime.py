import asyncio
from datetime import timedelta
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace
import unittest
from unittest.mock import patch

try:
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.const import ATTR_RESTORED
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
    from homeassistant.util import dt as dt_util
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel import overview_runtime
from custom_components.button_plus_panel.const import (
    DOMAIN,
    OVERVIEW_BACK_BUTTON,
    OVERVIEW_BUTTON,
    OVERVIEW_ROW_OUTPUTS,
    OVERVIEW_STATUS_ICON,
    OVERVIEW_STATUS_LED,
    OVERVIEW_STATUS_VALUE,
    PAGE_CONTROL,
)


class OverviewRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.assertTrue(await bootstrap.async_load_base_functionality(self.hass))

        self.calls = []
        for domain, action in (
            ("text", "set_value"), ("light", "turn_on"), ("light", "turn_off"), ("number", "set_value")
        ):
            self.hass.services.async_register(domain, action, self._record)
        mqtt_entry = config_entries.ConfigEntry(
            data={}, discovery_keys=MappingProxyType({}), domain="mqtt", minor_version=1,
            options={}, source=config_entries.SOURCE_IGNORE, subentries_data=None,
            title="Test MQTT", unique_id=None, version=1,
        )
        await self.hass.config_entries.async_add(mqtt_entry)
        devices = dr.async_get(self.hass)
        panel = devices.async_get_or_create(config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "panel")})
        self.other_device = devices.async_get_or_create(
            config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "other")}
        )
        self.status = self._entity("text", "status")
        self.led = self._entity("light", "status_led", "off", device_id=panel.id)
        self.other_led = self._entity("light", "unrelated", "on")
        self.page = self._entity("number", "page", "1")
        self.button = self._entity("event", "overview", device_id=panel.id)
        self.back = self._entity("event", "overview_back")
        self.rows = tuple(tuple(self._entity("text", key) for key in pair) for pair in OVERVIEW_ROW_OUTPUTS)
        self.source = "binary_sensor.front_door"
        self.snapshot = SimpleNamespace(
            total="2 offen",
            icon="mdi:window-open-variant",
            color=(10, 20, 30),
            rows=(("Fenster", "Bad"), ("Tür", "Küche"), ("–", "–")),
            sources={self.source},
        )
        self.compute = self.enterContext(patch.object(overview_runtime, "overview_snapshot", return_value=self.snapshot))
        await self._setup_runtime()

    async def _setup_runtime(self, **overrides):
        self.entry = config_entries.ConfigEntry(
            data={
                OVERVIEW_STATUS_VALUE: self.status,
                OVERVIEW_STATUS_LED: self.led,
                PAGE_CONTROL: self.page,
                OVERVIEW_BUTTON: self.button,
                OVERVIEW_BACK_BUTTON: self.back,
                **{key: eid for keys, ids in zip(OVERVIEW_ROW_OUTPUTS, self.rows) for key, eid in zip(keys, ids)},
                **overrides,
            },
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={},
            source=config_entries.SOURCE_USER,
            state=config_entries.ConfigEntryState.LOADED,
            subentries_data=None,
            title="Test overview",
            unique_id=None,
            version=1,
        )
        self.addAsyncCleanup(self.entry._async_process_on_unload, self.hass)
        self.runtime = await overview_runtime.async_setup_overview(self.hass, self.entry)
        await self._settle()

    def _entity(self, domain, name, state="unknown", **registry_options):
        entity_id = er.async_get(self.hass).async_get_or_create(domain, "mqtt", name, **registry_options).entity_id
        self.hass.states.async_set(entity_id, state)
        return entity_id

    async def _record(self, call):
        self.calls.append((call.domain, call.service, dict(call.data)))
        if call.domain == "number":
            self.hass.states.async_set(call.data["entity_id"], str(call.data["value"]))

    async def _settle(self):
        await asyncio.wait_for(self.hass.async_block_till_done(wait_background_tasks=True), 3)

    async def _press(self, button, event_type="shortpress", stamp=None, **attributes):
        stamp = stamp or dt_util.utcnow()
        self.hass.states.async_set(button, stamp.isoformat(), {"event_type": event_type, **attributes})
        await self._settle()
        return stamp

    async def test_writes_only_status_and_ordered_overview_rows(self):
        expected = [("text", "set_value", {"entity_id": self.status, "value": "2 offen"})]
        expected.append(("light", "turn_on", {"entity_id": self.led, "rgb_color": (10, 20, 30)}))
        expected.extend(
            ("text", "set_value", {"entity_id": target, "value": value})
            for targets, values in zip(self.rows, self.snapshot.rows)
            for target, value in zip(targets, values)
        )
        self.assertEqual(self.calls, expected)

        self.calls.clear()
        self.hass.states.async_set(self.other_led, "off")
        await self._settle()
        self.assertEqual(self.calls, [])
        self.snapshot.color = None
        self.snapshot.icon = "mdi:door"
        self.hass.states.async_set(self.source, "off")
        await self._settle()
        self.assertEqual(self.calls, [("light", "turn_off", {"entity_id": self.led})])

    async def test_icon_status_updates_when_source_changes_without_changing_count(self):
        await self.entry._async_process_on_unload(self.hass)
        self.calls.clear()
        await self._setup_runtime(**{OVERVIEW_STATUS_ICON: True})
        self.assertEqual(
            self.calls[0],
            ("text", "set_value", {"entity_id": self.status, "value": "mdi:window-open-variant"}),
        )
        self.calls.clear()

        self.snapshot.icon = "mdi:door-open"
        self.hass.states.async_set(self.source, "on")
        await self._settle()

        self.assertEqual(self.calls, [
            ("text", "set_value", {"entity_id": self.status, "value": "mdi:door-open"}),
        ])

    async def test_source_reresolution_and_repaint_skip_non_mqtt_output(self):
        self.calls.clear()
        self.snapshot.sources = {"light.kitchen"}
        self.hass.bus.async_fire(ar.EVENT_AREA_REGISTRY_UPDATED, {"action": "update", "area_id": "eg"})
        await self._settle()
        self.compute.reset_mock()
        self.hass.states.async_set(self.source, "on")
        await self._settle()
        self.compute.assert_not_called()
        self.hass.states.async_set("light.kitchen", "on")
        await self._settle()
        self.compute.assert_called_once()
        self.assertEqual(self.calls, [])

        registry = er.async_get(self.hass)
        original_lookup = registry.async_get
        non_mqtt = SimpleNamespace(domain="text", platform="template")
        with patch.object(registry, "async_get", side_effect=lambda eid: non_mqtt if eid == self.status else original_lookup(eid)):
            await self.runtime.async_repaint()
        self.assertEqual(len(self.calls), 7)
        self.assertNotIn(self.status, [data["entity_id"] for _, _, data in self.calls])

    async def test_only_fresh_shortpress_can_toggle_between_overview_and_home(self):
        self.calls.clear()
        await self._press(self.back)
        await self._press(self.button, "longpress")
        await self._press(self.button, stamp=dt_util.utcnow() - timedelta(seconds=10))
        await self._press(self.button, **{ATTR_RESTORED: True})
        await self._press(self.button)
        self.assertEqual(self.calls, [])

        stamp = await self._press(self.button)
        await self._press(self.button, stamp=stamp)
        await self._press(self.back)
        self.hass.states.async_set(self.page, "2")
        await self._press(self.button)
        self.hass.states.async_set(self.page, "3")
        await self._press(self.button)
        self.assertEqual(self.calls, [
            ("number", "set_value", {"entity_id": self.page, "value": value}) for value in (3, 1, 1)
        ])

    async def test_repaint_coalesces_and_unload_stops_updates(self):
        self.calls.clear()
        await asyncio.gather(self.runtime.async_repaint(), self.runtime.async_repaint())
        self.assertEqual(len(self.calls), 8)

        self.calls.clear()
        await self.entry._async_process_on_unload(self.hass)
        self.hass.states.async_set(self.source, "on")
        await self._press(self.button)
        await self.runtime.async_repaint()
        self.assertEqual(self.calls, [])

    async def test_repaint_never_writes_led_rediscovered_on_another_device(self):
        registry = er.async_get(self.hass)
        registry.async_update_entity(self.led, device_id=self.other_device.id)
        await self._settle()
        self.calls.clear()
        await self.runtime.async_repaint()
        self.snapshot.color = None
        self.hass.states.async_set(self.source, "off")
        await self._settle()
        self.assertEqual(len(self.calls), 7)
        self.assertTrue(all(domain == "text" for domain, _, _ in self.calls))
