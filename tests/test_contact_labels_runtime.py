from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

try:
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import area_registry as ar, entity_registry as er, label_registry as lr
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel.const import (
    CONTACT_LABELS,
    CONTACTS,
    HOUSE_OUTPUT,
    OUTPUTS,
)
from custom_components.button_plus_panel.display import DisplaySync


class ContactLabelsRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        Path(config.name, ".storage").mkdir()
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.assertTrue(await bootstrap.async_load_base_functionality(self.hass))
        self.registry = er.async_get(self.hass)
        labels = lr.async_get(self.hass)
        labels.async_create("doors")
        labels.async_create("windows")
        self.outputs = {}
        self.house = None
        for key in OUTPUTS:
            target = self.registry.async_get_or_create("text", "mqtt", key)
            self.outputs[key] = target.entity_id
            self.hass.states.async_set(target.entity_id, "initial")

        async def set_value(call):
            if call.data["entity_id"] == self.outputs[HOUSE_OUTPUT]:
                self.house = call.data["value"]

        self.hass.services.async_register("text", "set_value", set_value)

    def entity(self, name, *, domain="binary_sensor", labels=(), original=None):
        entity = self.registry.async_get_or_create(
            domain, "test", name, suggested_object_id=name, original_device_class=original
        )
        return self.registry.async_update_entity(entity.entity_id, labels=set(labels)).entity_id

    async def start(self, **data):
        unload = []
        entry = SimpleNamespace(
            data={**self.outputs, **data},
            async_on_unload=unload.append,
            async_create_background_task=lambda hass, coro, name: hass.async_create_task(
                coro, name
            ),
        )
        display = DisplaySync(self.hass, entry)
        display.debouncer.immediate = True
        display.debouncer.cooldown = 0
        display._async_changed = AsyncMock(wraps=display._async_changed)
        display.async_start()
        self.addCleanup(lambda: [callback() for callback in reversed(unload)])
        await self.hass.async_block_till_done()
        return display

    async def test_union_is_direct_deduplicated_and_restricted_to_enabled_contacts(self):
        door = self.entity("door", labels={"windows", "doors"}, original="door")
        window = self.entity("window", labels={"windows"}, original="window")
        ignored = self.entity("ignored", labels={"doors"}, original="door")
        self.registry.async_update_entity(ignored, disabled_by=er.RegistryEntryDisabler.USER)
        wrong_domain = self.entity("wrong_domain", domain="sensor", labels={"doors"})
        wrong_class = self.entity("wrong_class", labels={"doors"}, original="door")
        self.registry.async_update_entity(wrong_class, device_class="motion")
        inherited = self.entity("inherited", original="door")
        area = ar.async_get(self.hass).async_create("Hall", labels={"doors"})
        self.registry.async_update_entity(inherited, area_id=area.id)
        for entity_id in (door, window, ignored, wrong_domain, wrong_class, inherited):
            self.hass.states.async_set(entity_id, "on", {"device_class": "door"})

        await self.start(contact_labels=["windows", "doors"])
        self.assertEqual(self.house, "2 offen")

    async def test_registry_and_state_events_refresh_membership_and_subscriptions(self):
        display = await self.start(contact_labels=["doors"])
        self.assertEqual(self.house, "Status unbekannt")

        first = self.entity("first", labels={"doors"})
        second = self.entity("second", labels={"doors"}, original="window")
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "2 ohne Status")

        self.hass.states.async_set(first, "on", {"device_class": "door"})
        self.hass.states.async_set(second, "off")
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 offen")

        self.hass.states.async_set(second, "unavailable")
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 offen · 1 ohne Status")

        renamed = "binary_sensor.renamed"
        self.registry.async_update_entity(first, new_entity_id=renamed)
        await self.hass.async_block_till_done()
        display._async_changed.reset_mock()
        self.hass.states.async_set(first, "off", {"device_class": "door"})
        await self.hass.async_block_till_done()
        display._async_changed.assert_not_awaited()
        self.hass.states.async_set(renamed, "on", {"device_class": "door"})
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 offen · 1 ohne Status")

        self.registry.async_update_entity(renamed, labels=set())
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 ohne Status")
        self.registry.async_update_entity(second, disabled_by=er.RegistryEntryDisabler.USER)
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "Status unbekannt")

        self.registry.async_update_entity(renamed, labels={"doors"})
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 offen")
        self.registry.async_remove(renamed)
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "Status unbekannt")

    async def test_unresolved_class_does_not_count_as_closed(self):
        closed = self.entity("closed", labels={"doors"}, original="door")
        unresolved = self.entity("unresolved", labels={"doors"})
        self.hass.states.async_set(closed, "off")
        await self.start(contact_labels=["doors"])
        self.assertEqual(self.house, "1 ohne Status")

        self.hass.states.async_set(unresolved, "unavailable")
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 ohne Status")

        self.hass.states.async_set(unresolved, "on", {"device_class": "motion"})
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "Alle zu")

    async def test_empty_labels_preserve_legacy_manual_contacts(self):
        manual = "binary_sensor.manual"
        self.hass.states.async_set(manual, "off")
        await self.start(**{CONTACT_LABELS: [], CONTACTS: [manual]})
        self.assertEqual(self.house, "Alle zu")
        self.hass.states.async_set(manual, "unknown")
        await self.hass.async_block_till_done()
        self.assertEqual(self.house, "1 ohne Status")
