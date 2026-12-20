"""Pure waste pickup countdown model."""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import NamedTuple

from .waste_reminder import RGB, _CATEGORIES, _POSTPONED_SUFFIX

_REMINDER_KEYS = ("yellow", "residual", "paper", "organic")
_KEYS = (*_REMINDER_KEYS, "bulky")
_TITLES = ("Gelber Sack", "Restmüll", "Papiermüll", "Biomüll", "Sperrmüll")
_COLORS = {
    **dict(zip(_REMINDER_KEYS, (color for _, color in _CATEGORIES), strict=True)),
    "organic": (0, 255, 0),
    "bulky": (255, 0, 0),
}
_MISSING = "–"
_KEY_BY_TITLE = {
    alias: key
    for key, (aliases, _) in zip(_REMINDER_KEYS, _CATEGORIES, strict=True)
    for alias in aliases
}
_KEY_BY_TITLE["sperrmüll"] = "bulky"


class CountdownRow(NamedTuple):
    category: str
    title: str
    days: str
    color: RGB


def countdown_labels(
    today: date, pickups: Iterable[tuple[date, str]]
) -> dict[str, str]:
    """Return days until the next pickup per category, using local dates."""
    next_days: dict[str, int] = {}
    for pickup_date, title in pickups:
        days = (pickup_date - today).days
        if days < 0:
            continue
        for part in title.split(","):
            normalized = _POSTPONED_SUFFIX.sub("", " ".join(part.casefold().split()))
            key = _KEY_BY_TITLE.get(normalized)
            if key is not None:
                next_days[key] = min(days, next_days.get(key, days))
    return {key: str(next_days[key]) if key in next_days else _MISSING for key in _KEYS}


def sorted_countdown_rows(labels: Mapping[str, str]) -> list[CountdownRow]:
    """Sort countdown labels numerically, preserving category order for ties."""
    rows = [
        CountdownRow(key, title, labels.get(key, _MISSING), _COLORS[key])
        for key, title in zip(_KEYS, _TITLES, strict=True)
    ]
    return sorted(
        rows,
        key=lambda row: (True, 0) if row.days == _MISSING else (False, int(row.days)),
    )
