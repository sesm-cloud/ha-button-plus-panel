import json
import unittest
from datetime import date, timedelta

from custom_components.button_plus_panel.presentation import SafetySource, build_page


TODAY = date(2026, 12, 31)


class PresentationTests(unittest.TestCase):
    def test_counts_only_off_as_closed(self):
        page = build_page(
            today=TODAY,
            contact_states=["off", "on", "off", "unknown", "unavailable", None],
        )
        self.assertEqual(
            page["contacts"], {"closed": 2, "open": 1, "unknown": 3, "all_closed": False}
        )

    def test_all_closed_requires_nonempty_known_closed_contacts(self):
        for states, expected in [((), False), (("off", None), False), (("off",), True)]:
            with self.subTest(states=states):
                page = build_page(today=TODAY, contact_states=states)
                self.assertIs(page["contacts"]["all_closed"], expected)

    def test_active_alarms_precede_unavailable_even_at_lower_priority(self):
        page = build_page(
            today=TODAY,
            safety_sources=[
                SafetySource("Wasser", "on", 1),
                SafetySource("Rauch", "unavailable", 20),
                SafetySource("Brand", "on", 10),
                SafetySource("Gas", "off", 30),
                SafetySource("Technik", "unknown", 10),
            ],
            alarm_panel_state="armed_away",
        )
        self.assertEqual(
            [(notice["kind"], notice["name"]) for notice in page["notices"]],
            [("alarm", "Brand"), ("alarm", "Wasser"), ("unavailable", "Rauch"),
             ("unavailable", "Technik")],
        )
        self.assertEqual(page["notices"][0]["label"], "Alarm: Brand")
        self.assertEqual(page["alarm_panel"], {"armed": True, "label": "Abwesend scharf"})

    def test_alarm_panel_does_not_create_a_safety_notice(self):
        for state, armed, label in [
            ("disarmed", False, "Unscharf"),
            ("triggered", None, "Alarm ausgelöst"),
            ("unavailable", None, "Nicht verfügbar"),
        ]:
            with self.subTest(state=state):
                page = build_page(today=TODAY, alarm_panel_state=state)
                self.assertEqual(page["notices"], [])
                self.assertEqual(page["alarm_panel"], {"armed": armed, "label": label})

    def test_next_waste_date_skips_past_and_groups_names(self):
        for days, label in [(0, "Heute"), (1, "Morgen"), (2, "Samstag")]:
            with self.subTest(days=days):
                target = TODAY + timedelta(days=days)
                events = [
                    (TODAY + timedelta(days=3), "Restmüll"),
                    (target, "Papier"),
                    (TODAY - timedelta(days=1), "Glas"),
                    (target, "Bio"),
                ]
                page = build_page(today=TODAY, waste_dates=events)
                expected = {"date": target.isoformat(), "label": label, "names": ["Bio", "Papier"]}
                self.assertEqual(page["waste"], expected)
                self.assertEqual(page, build_page(today=TODAY, waste_dates=reversed(events)))

    def test_optional_sections_and_json_transport(self):
        default = build_page(today=TODAY)
        for key in ("alarm_panel", "waste", "delivery", "presence_simulation"):
            self.assertIsNone(default[key])
        page = build_page(today=TODAY, delivery=False, presence_simulation=True)
        self.assertIs(page["delivery"], False)
        self.assertIs(page["presence_simulation"], True)
        self.assertEqual(json.loads(json.dumps(page)), page)
