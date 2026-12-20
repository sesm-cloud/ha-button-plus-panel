from types import SimpleNamespace
import unittest

from custom_components.button_plus_panel.const import COUNTDOWN_OUTPUTS
from custom_components.button_plus_panel.countdown_targets import resolve_sorted_targets


class Registry:
    def __init__(self):
        self.entities = {}

    def add(self, domain, name, device, *, rgb=False):
        uid = f"{domain}.{name}"
        entity_id = uid + "_renamed"
        self.entities[entity_id] = SimpleNamespace(
            domain=domain, platform="mqtt", unique_id=uid, device_id=device,
            capabilities={"supported_color_modes": ["rgb"]} if rgb else None,
        )
        return entity_id

    def async_get(self, entity_id):
        return self.entities.get(entity_id)

    def async_get_entity_id(self, domain, platform, unique_id):
        return next((
            entity_id for entity_id, record in self.entities.items()
            if (record.domain, record.platform, record.unique_id) == (domain, platform, unique_id)
        ), None)


class CountdownTargetsTests(unittest.TestCase):
    def setUp(self):
        self.registry = Registry()
        self.targets = {}
        self.data = {}
        for key, position in zip(COUNTDOWN_OUTPUTS.values(), (7, 3, 5, 6, 4), strict=True):
            base = f"panel_button_{position}_2"
            center = self.registry.add("text", f"{base}_label", base)
            top = self.registry.add("text", f"{base}_toplabel", base)
            led = self.registry.add("light", f"{base}_front", base, rgb=True)
            self.targets[position] = (center, top, led)
            self.data[key] = center

    def test_sorts_physical_slots_and_resolves_renamed_entities(self):
        self.assertEqual(
            resolve_sorted_targets(self.registry, self.data),
            tuple(self.targets[n] for n in range(3, 8)),
        )

    def test_rejects_missing_or_foreign_companions(self):
        _, top, led = self.targets[3]
        self.registry.entities[top].device_id = "unrelated"
        self.assertIsNone(resolve_sorted_targets(self.registry, self.data))
        self.registry.entities[top].device_id = "panel_button_3_2"
        del self.registry.entities[led]
        self.assertIsNone(resolve_sorted_targets(self.registry, self.data))

    def test_rejects_page_one_and_duplicate_slots(self):
        key, other = list(COUNTDOWN_OUTPUTS.values())[:2]
        page_one = self.registry.add("text", "panel_button_8_1_label", "first")
        self.assertIsNone(resolve_sorted_targets(self.registry, {**self.data, key: page_one}))
        self.assertIsNone(
            resolve_sorted_targets(self.registry, {**self.data, key: self.data[other]})
        )
