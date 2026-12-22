from types import SimpleNamespace
import unittest
from unittest.mock import patch

from custom_components.button_plus_panel.const import (
    CONTACT_LABELS,
    CONTACTS,
    OVERVIEW_FLOORS,
    OVERVIEW_FRONT_DOOR,
    OVERVIEW_LIGHT_LABELS,
    OVERVIEW_STATUS_LED,
)
from custom_components.button_plus_panel.overview_model import overview_snapshot


class OverviewModelTests(unittest.TestCase):
    def setUp(self):
        self.entities = {}
        self.devices = {}
        self.states = {}
        self.areas = {
            name: SimpleNamespace(floor_id=floor)
            for name, floor in (("landing", "og"), ("hall", "eg"), ("storage", "kg"))
        }
        self.data = dict(zip(OVERVIEW_FLOORS, ("og", "eg", "kg"), strict=True))
        self.hass = SimpleNamespace(states=self.states)
        module = "custom_components.button_plus_panel.overview_model"
        for helper, registry in (
            ("er", SimpleNamespace(entities=self.entities, async_get=self.entities.get)),
            ("ar", SimpleNamespace(async_get_area=self.areas.get)),
            ("dr", SimpleNamespace(async_get=self.devices.get)),
        ):
            self.enterContext(patch(f"{module}.{helper}.async_get", return_value=registry))

    def add(self, entity_id, state, *, attributes=None, **options):
        defaults = dict(
            domain=entity_id.split(".")[0], platform="test", unique_id=entity_id,
            device_id=None, area_id=None, disabled=False, device_class=None,
            original_device_class=None, labels=set(),
        )
        self.entities[entity_id] = SimpleNamespace(entity_id=entity_id, **(defaults | options))
        if state is not None:
            self.states[entity_id] = SimpleNamespace(state=state, attributes=attributes or {})
        return entity_id

    def snapshot(self):
        return overview_snapshot(self.hass, self.data)

    def test_direct_or_labels_and_floor_resolution(self):
        self.devices["window"] = SimpleNamespace(area_id="landing", labels={"doors"})
        first = self.add(
            "binary_sensor.window", "on", device_id="window", labels={"windows"},
            original_device_class="window",
        )
        second = self.add(
            "binary_sensor.door", "off", device_id="window", area_id="storage",
            labels={"doors"}, attributes={"device_class": "door"},
        )
        self.add(
            "binary_sensor.unlabeled", "on", device_id="window", device_class="door",
        )
        self.add(
            "binary_sensor.disabled", "on", area_id="hall", disabled=True,
            device_class="window", labels={"windows"},
        )
        self.data[CONTACT_LABELS] = ["windows", "doors"]
        result = self.snapshot()
        self.assertEqual(result.total, "1")
        self.assertEqual(result.icon, "mdi:window-open-variant")
        self.assertEqual(result.rows, (("1", "0"), ("0", "0"), ("0", "0")))
        self.assertEqual(result.sources, {first, second})

    def test_manual_contact_icons_follow_type_not_count(self):
        door = self.add(
            "binary_sensor.door", "off", device_class="door",
            original_device_class="window", attributes={"device_class": "window"},
        )
        window = self.add(
            "binary_sensor.window", "off", attributes={"device_class": "window"},
        )
        second_window = self.add("binary_sensor.second_window", "off", original_device_class="window")
        self.data[CONTACTS] = [door, window, second_window]
        for states, total, icon in (
            (("off", "off", "off"), "0", "mdi:door"),
            (("off", "on", "off"), "1", "mdi:window-open-variant"),
            (("on", "off", "off"), "1", "mdi:door-open"),
            (("off", "on", "on"), "2", "mdi:window-open-variant"),
            (("on", "on", "on"), "3", "mdi:door-open"),
            (("unknown", "on", "off"), "1?", "mdi:window-open-variant"),
        ):
            with self.subTest(states=states):
                for entity_id, state in zip(self.data[CONTACTS], states, strict=True):
                    self.states[entity_id].state = state
                result = self.snapshot()
                self.assertEqual(result.total, total)
                self.assertEqual(result.icon, icon)

    def test_open_manual_contact_without_class_has_neutral_icon(self):
        contact = self.add("binary_sensor.unclassified", "on")
        self.data[CONTACTS] = [contact]
        result = self.snapshot()
        self.assertEqual(result.total, "1")
        self.assertEqual(result.icon, "?")

    def test_front_door_and_ground_contact_are_required_for_red_without_latch(self):
        front = self.add("binary_sensor.front", "on", area_id="hall")
        ground = self.add("binary_sensor.ground", "off", area_id="hall")
        upstairs = self.add("binary_sensor.upstairs", "on", area_id="landing")
        self.data.update({CONTACTS: [front, ground, upstairs, front], OVERVIEW_FRONT_DOOR: front})
        self.assertEqual(self.snapshot().total, "2")
        self.assertEqual(self.snapshot().color, (255, 165, 0))
        self.states[ground].state = "on"
        self.assertEqual(self.snapshot().color, (255, 0, 0))
        self.states[front].state = "off"
        self.assertEqual(self.snapshot().color, (255, 165, 0))
        self.states[ground].state = self.states[upstairs].state = "off"
        self.assertIsNone(self.snapshot().color)

    def test_unknown_counts_include_missing_states(self):
        missing = self.add("binary_sensor.missing", None, area_id="hall", labels={"contact"})
        self.add(
            "binary_sensor.closed", "off", area_id="hall", labels={"contact"},
            device_class="window",
        )
        self.add("light.unavailable", "unavailable", area_id="storage")
        self.data[CONTACT_LABELS] = ["contact"]
        result = self.snapshot()
        self.assertEqual(result.total, "0?")
        self.assertEqual(result.icon, "?")
        self.assertEqual(result.rows, (("0", "0"), ("0?", "0"), ("0", "?")))
        self.assertIn(missing, result.sources)
        self.assertIsNone(result.color)

    def test_separately_configured_front_door_gates_red_but_is_not_counted(self):
        front = self.add("binary_sensor.front", "on", area_id="hall", device_class="door")
        window = self.add(
            "binary_sensor.window", "on", area_id="hall",
            device_class="window", labels={"contacts"},
        )
        self.data.update({CONTACT_LABELS: ["contacts"], OVERVIEW_FRONT_DOOR: front})
        result = self.snapshot()
        self.assertEqual(result.total, "1")
        self.assertEqual(result.rows[1], ("1", "0"))
        self.assertEqual(result.color, (255, 0, 0))
        self.assertEqual(result.sources, {front, window})
        del self.states[front]
        self.assertEqual(self.snapshot().color, (255, 165, 0))
        self.assertIn(front, self.snapshot().sources)

    def test_total_is_unknown_when_no_contacts_match(self):
        contact = self.add(
            "binary_sensor.last", "off", area_id="hall",
            device_class="door", labels={"contacts"},
        )
        self.data[CONTACT_LABELS] = ["contacts"]
        self.assertEqual(self.snapshot().total, "0")
        self.entities[contact].labels.clear()
        result = self.snapshot()
        self.assertEqual(result.total, "?")
        self.assertEqual(result.icon, "?")
        self.assertEqual(result.rows[1], ("0", "0"))
        self.assertIsNone(result.color)

    def test_lights_filters_exclude_groups_panel_leds_and_disabled(self):
        valid = self.add("light.valid", "on", area_id="hall", labels={"allowed"})
        self.add("light.unlabeled", "on", area_id="hall")
        self.add("light.disabled", "on", area_id="hall", disabled=True, labels={"allowed"})
        self.add("light.helper", None, area_id="hall", platform="group", labels={"allowed"})
        self.add(
            "light.group", "on", area_id="hall", labels={"allowed"},
            attributes={"entity_id": [valid]},
        )
        self.add(
            "light.renamed_panel", "on", area_id="hall", labels={"allowed"},
            platform="mqtt", unique_id="light.arbitrary_id_button_3_2_wall",
            device_id="panel",
        )
        self.add(
            "light.sibling", "on", area_id="hall", labels={"allowed"},
            platform="mqtt", device_id="panel",
        )
        mapped = self.add("light.mapped", "on", area_id="hall", labels={"allowed"})
        self.data.update({OVERVIEW_LIGHT_LABELS: ["allowed", "other"], OVERVIEW_STATUS_LED: mapped})
        result = self.snapshot()
        self.assertEqual(result.rows[1], ("0", "1"))
        self.assertEqual(result.sources, {valid})
