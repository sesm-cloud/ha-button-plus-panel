"""Build a single panel page from normalized Home Assistant inputs."""

from collections.abc import Iterable
from datetime import date
from typing import NamedTuple


class SafetySource(NamedTuple):
    """A display label and binary state; larger priorities come first."""

    name: str
    state: str | None
    priority: int = 0


_WEEKDAYS = (
    "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"
)
_ARMED_LABELS = {
    "armed_away": "Abwesend scharf",
    "armed_custom_bypass": "Benutzerdefiniert scharf",
    "armed_home": "Zuhause scharf",
    "armed_night": "Nachts scharf",
    "armed_vacation": "Urlaub scharf",
}
_PANEL_LABELS = {
    **_ARMED_LABELS,
    "disarmed": "Unscharf",
    "arming": "Wird scharfgeschaltet",
    "disarming": "Wird unscharfgeschaltet",
    "pending": "Alarmverzögerung",
    "triggered": "Alarm ausgelöst",
}


def build_page(
    *,
    today: date,
    contact_states: Iterable[str | None] = (),
    safety_sources: Iterable[SafetySource] = (),
    alarm_panel_state: str | None = None,
    waste_dates: Iterable[tuple[date, str]] = (),
    delivery: bool | None = None,
    presence_simulation: bool | None = None,
) -> dict[str, object]:
    """Return a JSON-ready page; today and waste dates are local calendar dates.

    Pass one state per selected contact (None if missing). Use generic display
    labels for safety and waste sources, not entity IDs or personal names.
    """
    counts = {"closed": 0, "open": 0, "unknown": 0}
    for state in contact_states:
        key = {"off": "closed", "on": "open"}.get(state, "unknown")
        counts[key] += 1

    sources = sorted(safety_sources, key=lambda source: (-source.priority, source.name))
    notices = [
        {"kind": "alarm", "name": source.name, "label": f"Alarm: {source.name}"}
        for source in sources
        if source.state == "on"
    ]
    notices.extend(
        {
            "kind": "unavailable",
            "name": source.name,
            "label": f"Nicht verfügbar: {source.name}",
        }
        for source in sources
        if source.state not in ("on", "off")
    )

    next_date = None
    names: set[str] = set()
    for pickup_date, name in waste_dates:
        if pickup_date < today:
            continue
        if next_date is None or pickup_date < next_date:
            next_date = pickup_date
            names.clear()
        if pickup_date == next_date:
            names.add(name)

    waste = None
    if next_date is not None:
        days = (next_date - today).days
        label = ("Heute", "Morgen")[days] if days < 2 else _WEEKDAYS[next_date.weekday()]
        waste = {"date": next_date.isoformat(), "label": label, "names": sorted(names)}

    panel = None
    if alarm_panel_state is not None:
        armed = None
        if alarm_panel_state in _ARMED_LABELS:
            armed = True
        elif alarm_panel_state == "disarmed":
            armed = False
        panel = {
            "armed": armed,
            "label": _PANEL_LABELS.get(alarm_panel_state, "Nicht verfügbar"),
        }

    return {
        "contacts": {
            **counts,
            "all_closed": counts["closed"] > 0 and not (counts["open"] or counts["unknown"]),
        },
        "notices": notices,
        "alarm_panel": panel,
        "waste": waste,
        "delivery": delivery,
        "presence_simulation": presence_simulation,
    }
