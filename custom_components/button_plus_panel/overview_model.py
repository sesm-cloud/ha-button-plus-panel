"""Read the panel overview from Home Assistant states and registries."""

import re
from typing import NamedTuple

from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONTACT_LABELS,
    CONTACTS,
    OVERVIEW_FLOORS,
    OVERVIEW_FRONT_DOOR,
    OVERVIEW_LIGHT_LABELS,
    OVERVIEW_STATUS_LED,
    WASTE_LED,
    WASTE_WALL_LED,
)

_CONTACT_CLASSES = {"door", "window"}
_MQTT_PANEL_LED = re.compile(
    r"(?:light\.)?[a-z0-9_]+_button_\d+_\d+_(?:front|wall)", re.IGNORECASE
)
_MQTT_PANEL_ENTITY = re.compile(
    r"(?:\w+\.)?[a-z0-9_]+_(?:displayitem_\d+_value|button_\d+_\d+_(?:front|wall))",
    re.IGNORECASE,
)


class OverviewSnapshot(NamedTuple):
    """Current contact status and three pairs of floor counts."""

    total: str
    color: tuple[int, int, int] | None
    rows: tuple[tuple[str, str], ...]
    sources: frozenset[str]
    icon: str = "?"


def _value(state):
    return state.state if state is not None else None


def _device_class(entry, state):
    device_class = (entry.device_class or entry.original_device_class) if entry else None
    return device_class or (state.attributes.get("device_class") if state is not None else None)


def _count(values):
    active = values.count("on")
    known = active + values.count("off")
    if known < len(values):
        return f"{active}?" if known else "?"
    return str(active)


def overview_snapshot(hass, data):
    """Return a read-only snapshot and the entity IDs that can change it."""
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    areas = ar.async_get(hass)
    entries = registry.entities.values()
    floors = tuple(data.get(key) for key in OVERVIEW_FLOORS)
    front_door = data.get(OVERVIEW_FRONT_DOOR)
    contact_labels = set(data.get(CONTACT_LABELS, ()))
    light_labels = set(data.get(OVERVIEW_LIGHT_LABELS, ()))
    mapped_leds = {data.get(key) for key in (OVERVIEW_STATUS_LED, WASTE_LED, WASTE_WALL_LED)}
    panel_devices = {
        entry.device_id
        for entry in entries
        if entry.device_id
        and entry.platform == "mqtt"
        and (
            entry.entity_id == data.get(OVERVIEW_STATUS_LED)
            or _MQTT_PANEL_ENTITY.fullmatch(entry.unique_id)
        )
    }

    def floor_of(entry):
        if entry is None:
            return None
        area_id = entry.area_id
        if not area_id and entry.device_id and (device := devices.async_get(entry.device_id)):
            area_id = device.area_id
        area = areas.async_get_area(area_id) if area_id else None
        return area.floor_id if area else None

    def is_panel_led(entry):
        return entry.platform == "mqtt" and (
            entry.device_id in panel_devices
            or _MQTT_PANEL_LED.fullmatch(entry.unique_id)
        )

    sources = {front_door} if front_door else set()
    contacts = {}
    if contact_labels:
        for entry in entries:
            if (
                entry.domain != "binary_sensor"
                or entry.disabled
                or entry.entity_id in mapped_leds
                or contact_labels.isdisjoint(entry.labels)
            ):
                continue
            state = hass.states.get(entry.entity_id)
            device_class = _device_class(entry, state)
            sources.add(entry.entity_id)
            if device_class in _CONTACT_CLASSES:
                contacts[entry.entity_id] = (_value(state), floor_of(entry), device_class)
            elif not device_class and _value(state) in (None, "unknown", "unavailable"):
                contacts[entry.entity_id] = (None, floor_of(entry), None)
    else:
        for entity_id in set(data.get(CONTACTS, ())) - mapped_leds:
            entry = registry.async_get(entity_id)
            if entry is not None and entry.domain != "binary_sensor":
                continue
            sources.add(entity_id)
            state = hass.states.get(entity_id)
            contacts[entity_id] = (_value(state), floor_of(entry), _device_class(entry, state))

    lights = {floor: [] for floor in floors if floor}
    for entry in entries:
        if (
            entry.domain != "light"
            or entry.disabled
            or entry.entity_id in mapped_leds
            or entry.platform == "group"
            or is_panel_led(entry)
            or (light_labels and light_labels.isdisjoint(entry.labels))
            or (floor := floor_of(entry)) not in lights
        ):
            continue
        state = hass.states.get(entry.entity_id)
        if state is not None and isinstance(state.attributes.get("entity_id"), (list, tuple)):
            continue
        sources.add(entry.entity_id)
        lights[floor].append(_value(state))

    total = [state for state, _, _ in contacts.values()]
    open_classes = {device_class for state, _, device_class in contacts.values() if state == "on"}
    if "door" in open_classes:
        icon = "mdi:door-open"
    elif "window" in open_classes:
        icon = "mdi:window-open-variant"
    elif total and all(state == "off" for state in total):
        icon = "mdi:door"
    else:
        icon = "?"
    color = (255, 165, 0) if "on" in total else None
    ground = floors[1]
    if ground and front_door and _value(hass.states.get(front_door)) == "on" and any(
        entity_id != front_door and state == "on" and floor == ground
        for entity_id, (state, floor, _) in contacts.items()
    ):
        color = (255, 0, 0)
    rows = tuple(
        (
            _count([state for state, assigned, _ in contacts.values() if assigned == floor]),
            _count(lights[floor]),
        )
        if floor else ("?", "?")
        for floor in floors
    )
    return OverviewSnapshot(_count(total) if total else "?", color, rows, frozenset(sources), icon)
