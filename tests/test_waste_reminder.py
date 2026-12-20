import unittest
from datetime import datetime, timedelta, timezone

from custom_components.button_plus_panel.waste_reminder import (
    WasteReminder,
    build_waste_reminder,
)


EVENING = datetime(2026, 12, 31, 18, tzinfo=timezone(timedelta(hours=1)))
TOMORROW = EVENING.date() + timedelta(days=1)
YELLOW = (255, 255, 0)
WHITE = (255, 255, 255)
BLUE = (0, 0, 255)
ORANGE = (255, 128, 0)


class WasteReminderTests(unittest.TestCase):
    def test_local_window_includes_18_but_excludes_midnight(self):
        midnight = EVENING + timedelta(hours=6)
        events = [(TOMORROW, "Papier"), (TOMORROW + timedelta(days=1), "Biomüll")]
        for now, expected in [
            (EVENING - timedelta(microseconds=1), WasteReminder()),
            (EVENING, WasteReminder((BLUE,), TOMORROW)),
            (midnight - timedelta(microseconds=1), WasteReminder((BLUE,), TOMORROW)),
            (midnight, WasteReminder()),
        ]:
            with self.subTest(now=now):
                self.assertEqual(build_waste_reminder(now, events), expected)

    def test_aliases_suffixes_and_duplicates_have_fixed_color_order(self):
        titles = [
            " BiomÜll (VERLEGT) ", "Bioabfall", "Altpapier", "Papier",
            "Restabfall", "RESTMÜLL – verlegt", "Gelbe Tonne", "Gelber  Sack verlegt",
        ]
        for title, color in zip(titles, (ORANGE, ORANGE, BLUE, BLUE, WHITE, WHITE, YELLOW, YELLOW)):
            with self.subTest(title=title):
                self.assertEqual(
                    build_waste_reminder(EVENING, [(TOMORROW, title)]),
                    WasteReminder((color,), TOMORROW),
                )
        for ordering in (titles, reversed(titles)):
            self.assertEqual(
                build_waste_reminder(EVENING, ((TOMORROW, title) for title in ordering)),
                WasteReminder((YELLOW, WHITE, BLUE, ORANGE), TOMORROW),
            )

    def test_only_recognized_pickups_for_tomorrow_produce_a_reminder(self):
        events = [
            (EVENING.date(), "Papier"),
            (TOMORROW + timedelta(days=1), "Papier"),
            (TOMORROW, "Schadstoffmobil"),
            (TOMORROW, "Sonderabfall: Papier"),
            (TOMORROW, "Keine Abfuhr"),
        ]
        for source in (events, []):
            with self.subTest(source=source):
                self.assertEqual(build_waste_reminder(EVENING, source), WasteReminder())

    def test_acknowledgement_suppresses_all_colors_only_for_that_pickup_date(self):
        later = TOMORROW + timedelta(days=1)
        events = [(TOMORROW, "Papier"), (TOMORROW, "Gelber Sack"), (later, "Biomüll")]
        acknowledged_date = build_waste_reminder(EVENING, events).acknowledge_date
        self.assertEqual(acknowledged_date, TOMORROW)
        self.assertEqual(build_waste_reminder(EVENING, events, acknowledged_date), WasteReminder())
        self.assertEqual(
            build_waste_reminder(EVENING + timedelta(days=1), events, acknowledged_date),
            WasteReminder((ORANGE,), later),
        )

    def test_requires_an_aware_datetime(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            build_waste_reminder(EVENING.replace(tzinfo=None), ())
