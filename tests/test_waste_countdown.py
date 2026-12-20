import unittest
from datetime import date, datetime, timedelta, timezone

from custom_components.button_plus_panel.waste_countdown import (
    CountdownRow,
    countdown_labels,
    sorted_countdown_rows,
)
from custom_components.button_plus_panel.waste_reminder import (
    WasteReminder,
    build_waste_reminder,
)

TODAY = date(2026, 12, 31)


class WasteCountdownTests(unittest.TestCase):
    def test_picks_earliest_non_past_dates_including_today(self):
        labels = countdown_labels(
            TODAY,
            iter([
                (TODAY + timedelta(days=10), "Gelber Sack"),
                (TODAY - timedelta(days=1), "Gelbe Tonne, Papier"),
                (TODAY + timedelta(days=2), "Gelbe Tonne"),
                (TODAY, "Papier"),
                (TODAY + timedelta(days=1), "Altpapier"),
            ]),
        )
        self.assertEqual(
            labels,
            {"yellow": "2", "residual": "–", "paper": "0", "organic": "–", "bulky": "–"},
        )
        self.assertEqual(list(labels), ["yellow", "residual", "paper", "organic", "bulky"])

    def test_combined_titles_with_aliases_and_postponement_suffixes(self):
        labels = countdown_labels(
            TODAY,
            [
                (TODAY + timedelta(days=1), " GELBER  Sack verlegt, RESTMÜLL – verlegt "),
                (TODAY + timedelta(days=2), "Bioabfall, Altpapier (VERLEGT)"),
                (TODAY + timedelta(days=3), "Sperrmüll – verlegt, Schadstoffmobil"),
            ],
        )
        self.assertEqual(
            labels,
            {"yellow": "1", "residual": "1", "paper": "2", "organic": "2", "bulky": "3"},
        )

    def test_unrelated_titles_do_not_match_categories(self):
        labels = countdown_labels(
            TODAY,
            [(TODAY, "Sonderabfall, Papier-Sonderaktion, Schadstoffmobil, Elektrogeräte")],
        )
        self.assertEqual(
            labels,
            {"yellow": "–", "residual": "–", "paper": "–", "organic": "–", "bulky": "–"},
        )

    def test_bulky_pickup_does_not_light_reminder(self):
        now = datetime.combine(TODAY, datetime.min.time(), timezone.utc).replace(hour=18)
        pickups = [(TODAY + timedelta(days=1), "Sperrmüll")]
        self.assertEqual(countdown_labels(TODAY, pickups)["bulky"], "1")
        self.assertEqual(build_waste_reminder(now, pickups), WasteReminder())

    def test_sorted_rows_keep_days_title_and_color_with_category(self):
        labels = countdown_labels(
            TODAY,
            [
                (TODAY + timedelta(days=10), "Bioabfall"),
                (TODAY + timedelta(days=2), "Restmüll, Gelber Sack"),
                (TODAY, "Sperrmüll"),
            ],
        )
        self.assertEqual(
            sorted_countdown_rows(labels),
            [
                CountdownRow("bulky", "Sperrmüll", "0", (255, 0, 0)),
                CountdownRow("yellow", "Gelber Sack", "2", (255, 255, 0)),
                CountdownRow("residual", "Restmüll", "2", (255, 255, 255)),
                CountdownRow("organic", "Biomüll", "10", (0, 255, 0)),
                CountdownRow("paper", "Papiermüll", "–", (0, 0, 255)),
            ],
        )

    def test_missing_rows_preserve_original_category_order(self):
        rows = sorted_countdown_rows({"paper": "–", "bulky": "4", "yellow": "–"})
        self.assertEqual(
            [(row.category, row.days) for row in rows],
            [
                ("bulky", "4"),
                ("yellow", "–"),
                ("residual", "–"),
                ("paper", "–"),
                ("organic", "–"),
            ],
        )
