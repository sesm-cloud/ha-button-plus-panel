"""Pure waste pickup countdown model."""

from collections.abc import Iterable
from datetime import date

from .waste_reminder import _CATEGORIES, _POSTPONED_SUFFIX

_REMINDER_KEYS = ("yellow", "residual", "paper", "organic")
_KEYS = (*_REMINDER_KEYS, "bulky")
_KEY_BY_TITLE = {
    alias: key
    for key, (aliases, _) in zip(_REMINDER_KEYS, _CATEGORIES, strict=True)
    for alias in aliases
}
_KEY_BY_TITLE["sperrmüll"] = "bulky"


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
    return {key: str(next_days[key]) if key in next_days else "–" for key in _KEYS}
