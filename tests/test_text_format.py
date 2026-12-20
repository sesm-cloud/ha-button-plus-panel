from datetime import date, datetime
import unittest

from custom_components.button_plus_panel.presentation import SafetySource, build_page
from custom_components.button_plus_panel.text_format import clock_line, display_lines, temperature_line


class TestDisplayLines(unittest.TestCase):
    def test_temperature_line_has_no_clock_or_separator(self):
        self.assertEqual(temperature_line("9.33", "°C"), "9 °C")
        self.assertEqual(temperature_line("-3.7", "°C"), "-4 °C")
        self.assertEqual(temperature_line("unavailable", "°C"), "-")

    def test_clock_rounds_temperature_without_treating_missing_as_zero(self):
        now = datetime(2026, 12, 20, 7, 5)
        self.assertEqual(clock_line(now, "9.33", "°C", show_temperature=True), "07:05 · 9 °C")
        for value in (None, "unavailable", "nan", "inf"):
            self.assertEqual(clock_line(now, value, "°C", show_temperature=True), "07:05 · –")
        self.assertEqual(clock_line(now, None, None, show_temperature=False), "07:05")

    def test_partial_status_and_alarm_have_priority(self):
        page = build_page(
            today=date(2026, 12, 19),
            contact_states=["on", "unavailable"],
            safety_sources=[
                SafetySource("Wasser", "unavailable"),
                SafetySource("Rauch", "on", 3),
            ],
            alarm_panel_state="disarmed",
            waste_dates=[(date(2026, 12, 20), "Bio")],
            delivery=True,
            presence_simulation=True,
        )
        self.assertEqual(
            display_lines(page, True, True),
            (
                "1 offen · 1 ohne Status",
                "Alarm: Rauch · Unscharf",
                "Morgen: Bio · Lieferung erwartet · Simulation aktiv",
            ),
        )

    def test_no_false_all_clear(self):
        page = build_page(
            today=date(2026, 12, 19),
            safety_sources=[SafetySource("Rauch", None)],
            alarm_panel_state="unavailable",
        )
        self.assertEqual(
            display_lines(page, True, True),
            (
                "Status unbekannt",
                "Melder nicht erreichbar · Nicht verfügbar",
                "Mülltermin unbekannt",
            ),
        )
