"""Pure waste pickup LED reminder model."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

RGB = tuple[int, int, int]
_CATEGORIES: tuple[tuple[tuple[str, ...], RGB], ...] = (
    (("gelber sack", "gelbe tonne"), (255, 255, 0)),
    (("restmüll", "restabfall"), (255, 255, 255)),
    (("papier", "altpapier"), (0, 0, 255)),
    (("bioabfall", "biomüll"), (255, 128, 0)),
)
_POSTPONED_SUFFIX = re.compile(r"(?:\s+|\s*[-–—]\s*)(?:verlegt|\(verlegt\))$")


@dataclass(frozen=True)
class WasteReminder:
    """Empty colors mean no LED reminder, not that no pickup is scheduled."""

    colors: tuple[RGB, ...] = ()
    acknowledge_date: date | None = None


def build_waste_reminder(
    now: datetime,
    events: Iterable[tuple[date, str]],
    acknowledged_date: date | None = None,
) -> WasteReminder:
    """Use local wall time and pickup dates; the caller handles persistence.

    Pass an aware datetime in the panel's local timezone and pickup dates
    in that same timezone. Store the returned acknowledge_date (if present)
    as a date, or serialize with isoformat() and restore with fromisoformat().
    Colors are ordered yellow, white, blue, then warm orange.
    """
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if now.time() < time(18):
        return WasteReminder()

    tomorrow = now.date() + timedelta(days=1)
    if acknowledged_date == tomorrow:
        return WasteReminder()

    titles = {
        _POSTPONED_SUFFIX.sub("", " ".join(title.casefold().split()))
        for pickup_date, title in events
        if pickup_date == tomorrow
    }
    colors = tuple(
        color for aliases, color in _CATEGORIES if titles.intersection(aliases)
    )
    return WasteReminder(colors, tomorrow) if colors else WasteReminder()
