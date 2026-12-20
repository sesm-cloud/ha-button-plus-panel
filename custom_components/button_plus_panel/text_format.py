"""Format the three display values."""

import math


def clock_line(now, temperature, unit, *, show_temperature):
    """Render the local time and optional rounded temperature."""
    clock = now.strftime("%H:%M")
    if not show_temperature:
        return clock
    return f"{clock} · {temperature_line(temperature, unit, missing='–')}"


def temperature_line(temperature, unit, *, missing="-"):
    """Render a rounded temperature without a clock or separator."""
    try:
        value = float(temperature)
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value) or unit not in ("°C", "°F", "K"):
        return missing
    return f"{round(value)} {unit}"


def display_lines(page, has_safety, has_waste):
    """Return house, safety and information lines in display order."""
    contacts = page["contacts"]
    if contacts["all_closed"]:
        house = "Alle zu"
    else:
        parts = []
        if contacts["open"]:
            parts.append(f"{contacts['open']} offen")
        if contacts["unknown"]:
            parts.append(f"{contacts['unknown']} ohne Status")
        house = " · ".join(parts) or "Status unbekannt"

    panel = page["alarm_panel"]
    panel_label = panel["label"] if panel else ""
    notices = page["notices"]
    active = next((notice for notice in notices if notice["kind"] == "alarm"), None)
    if panel_label == "Alarm ausgelöst":
        safety = panel_label
    elif active:
        safety = active["label"]
    elif notices:
        safety = "Melder nicht erreichbar"
    else:
        safety = panel_label
    if panel_label and panel_label != safety:
        safety += f" · {panel_label}"
    safety = safety or ("Keine Alarmmeldung" if has_safety else "Nicht eingerichtet")

    info = []
    if waste := page["waste"]:
        info.append(f"{waste['label']}: {', '.join(waste['names'])}")
    elif has_waste:
        info.append("Mülltermin unbekannt")
    if page["delivery"]:
        info.append("Lieferung erwartet")
    if page["presence_simulation"]:
        info.append("Simulation aktiv")
    return house, safety, " · ".join(info) or "–"
