"""Resolve the companion entities for page-two countdown labels."""

import re

from .const import COUNTDOWN_OUTPUTS

_CENTER_ID = re.compile(r"text\.([a-z0-9_]+)_button_([3-8])_2_label")


def resolve_sorted_targets(registry, data):
    """Return center, top label and front RGB light in physical button order."""
    slots = {}
    panel = None
    for key in COUNTDOWN_OUTPUTS.values():
        entity_id = data.get(key)
        center = registry.async_get(entity_id) if entity_id else None
        if center is None or center.platform != "mqtt" or center.domain != "text":
            return None
        match = _CENTER_ID.fullmatch(center.unique_id)
        if match is None:
            return None
        panel_id, position = match.groups()
        if (panel is not None and panel != panel_id) or position in slots or not center.device_id:
            return None
        panel = panel_id
        base = f"{panel_id}_button_{position}_2"
        top_id = registry.async_get_entity_id("text", "mqtt", f"text.{base}_toplabel")
        led_id = registry.async_get_entity_id("light", "mqtt", f"light.{base}_front")
        top = registry.async_get(top_id) if top_id else None
        led = registry.async_get(led_id) if led_id else None
        if (
            top is None or led is None
            or top.device_id != center.device_id or led.device_id != center.device_id
            or "rgb" not in (led.capabilities or {}).get("supported_color_modes", ())
        ):
            return None
        slots[position] = (entity_id, top_id, led_id)
    return tuple(slots[position] for position in sorted(slots))
