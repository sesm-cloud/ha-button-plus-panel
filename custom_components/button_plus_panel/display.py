"""Bridge Home Assistant state to the existing Button+ MQTT text entities."""

import asyncio
import logging

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    ALARM_PANEL,
    ALARM_SENSORS,
    CLOCK_OUTPUT,
    CONTACT_LABELS,
    CONTACTS,
    DELIVERY_MODE,
    DISPLAY_OUTPUTS,
    HOUSE_OUTPUT,
    INFO_OUTPUT,
    PRESENCE_MODE,
    SAFETY_OUTPUT,
    TEMPERATURE_OUTPUT,
    TEMPERATURE_SENSOR,
    WASTE_CALENDAR,
)
from .presentation import SafetySource, build_page
from .text_format import clock_line, display_lines, temperature_line

_LOGGER = logging.getLogger(__name__)
_MISSING = {"unknown", "unavailable"}
_CONTACT_CLASSES = {"door", "window"}
_PRIORITY = {"smoke": 3, "carbon_monoxide": 3, "gas": 3, "moisture": 1}


class DisplaySync:
    """Listen only to configured sources and availability changes."""

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.data = entry.data
        self.registry = er.async_get(hass)
        self._contact_labels = set(self.data.get(CONTACT_LABELS, ()))
        self._contact_candidates = set()
        self._sources = set()
        self._untrack_states = None
        self.outputs = {self.data[key] for key in DISPLAY_OUTPUTS if key in self.data}
        self.sent = {}
        self.active = True
        self._sync_lock = asyncio.Lock()
        self.debouncer = Debouncer(
            hass, _LOGGER, cooldown=0.25, immediate=False, function=self._async_sync
        )

    @callback
    def async_start(self):
        self._sources = self.outputs | set(self.data.get(ALARM_SENSORS, ()))
        for key in (ALARM_PANEL, WASTE_CALENDAR, DELIVERY_MODE, PRESENCE_MODE, TEMPERATURE_SENSOR):
            if entity_id := self.data.get(key):
                self._sources.add(entity_id)
        if self._contact_labels:
            self._contact_candidates = {
                entity.entity_id
                for entity in self.registry.entities.values()
                if self._matches_contact_labels(entity)
            }
            self.entry.async_on_unload(
                self.hass.bus.async_listen(
                    er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_changed
                )
            )
        else:
            self._sources.update(self.data.get(CONTACTS, ()))
        self._async_track_sources()
        self.entry.async_on_unload(
            async_track_time_change(self.hass, self._async_tick, second=0)
        )
        self.entry.async_on_unload(self._async_stop)
        self.entry.async_create_background_task(
            self.hass, self.debouncer.async_call(), "button_plus_panel_initial_sync"
        )

    @callback
    def _async_stop(self):
        self.active = False
        if self._untrack_states is not None:
            self._untrack_states()
            self._untrack_states = None
        self.debouncer.async_shutdown()

    def _matches_contact_labels(self, entity):
        return (
            entity is not None
            and entity.domain == "binary_sensor"
            and not entity.disabled
            and not self._contact_labels.isdisjoint(entity.labels)
        )

    @callback
    def _async_track_sources(self):
        if self._untrack_states is not None:
            self._untrack_states()
        self._untrack_states = async_track_state_change_event(
            self.hass, self._sources | self._contact_candidates, self._async_changed
        )

    async def _async_registry_changed(self, event):
        if not self.active:
            return
        entity_id = event.data["entity_id"]
        old_entity_id = event.data.get("old_entity_id", entity_id)
        matches = self._matches_contact_labels(self.registry.async_get(entity_id))
        if not matches and old_entity_id not in self._contact_candidates:
            return
        if matches != (entity_id in self._contact_candidates) or (
            old_entity_id != entity_id and old_entity_id in self._contact_candidates
        ):
            self._contact_candidates.discard(old_entity_id)
            if matches:
                self._contact_candidates.add(entity_id)
            else:
                self._contact_candidates.discard(entity_id)
            self._async_track_sources()
        await self.debouncer.async_call()

    async def _async_changed(self, event):
        entity_id = event.data["entity_id"]
        if entity_id in self.outputs:
            old = event.data["old_state"]
            new = event.data["new_state"]
            if old and new and old.state not in _MISSING and new.state not in _MISSING:
                return
            self.sent.pop(entity_id, None)
        await self.debouncer.async_call()

    async def _async_tick(self, _now):
        await self.async_repaint()

    async def async_repaint(self):
        """Resend all display lines from current Home Assistant state."""
        await self._async_sync(force=True)

    def _state(self, entity_id):
        return self.hass.states.get(entity_id) if entity_id else None

    def _value(self, entity_id):
        return state.state if (state := self._state(entity_id)) else None

    def _contact_states(self):
        if not self._contact_labels:
            yield from map(self._value, self.data.get(CONTACTS, ()))
            return
        for entity_id in self._contact_candidates:
            entity = self.registry.async_get(entity_id)
            if not self._matches_contact_labels(entity):
                continue
            state = self._state(entity_id)
            device_class = entity.device_class or entity.original_device_class
            if not device_class and state is not None:
                device_class = state.attributes.get("device_class")
            if device_class in _CONTACT_CLASSES:
                yield state.state if state is not None else None
            elif not device_class and (state is None or state.state in _MISSING):
                yield None

    def _mode(self, key):
        return {"on": True, "off": False}.get(self._value(self.data.get(key)))

    def _waste(self):
        calendar = self._state(self.data.get(WASTE_CALENDAR))
        if calendar is None or calendar.state in _MISSING:
            return ()
        attrs = calendar.attributes
        start = attrs.get("start_time")
        name = attrs.get("message")
        if not isinstance(start, str) or not isinstance(name, str) or not name.strip():
            return ()
        try:
            parsed = dt_util.parse_datetime(start)
            if parsed is None:
                pickup_day = dt_util.parse_date(start)
                return ((pickup_day, name),) if pickup_day else ()
            if parsed.tzinfo is not None:
                parsed = dt_util.as_local(parsed)
            return ((parsed.date(), name),)
        except ValueError:
            return ()

    async def _async_sync(self, *, force=False):
        if not self.active:
            return
        async with self._sync_lock:
            if self.active:
                await self._async_render(force=force)

    async def _async_render(self, *, force):
        sensors = []
        for entity_id in self.data.get(ALARM_SENSORS, ()):
            state = self._state(entity_id)
            sensors.append(
                SafetySource(
                    state.name if state else entity_id,
                    state.state if state else None,
                    _PRIORITY.get(state.attributes.get("device_class"), 0) if state else 0,
                )
            )
        panel = self.data.get(ALARM_PANEL)
        now = dt_util.now()
        page = build_page(
            today=now.date(),
            contact_states=self._contact_states(),
            safety_sources=sensors,
            alarm_panel_state=(self._value(panel) or "unknown") if panel else None,
            waste_dates=self._waste(),
            delivery=self._mode(DELIVERY_MODE),
            presence_simulation=self._mode(PRESENCE_MODE),
        )
        lines = display_lines(
            page,
            any(self.data.get(key) for key in (ALARM_PANEL, ALARM_SENSORS)),
            bool(self.data.get(WASTE_CALENDAR)),
        )
        writes = dict(zip((HOUSE_OUTPUT, SAFETY_OUTPUT, INFO_OUTPUT), lines, strict=True))
        sensor = self._state(self.data.get(TEMPERATURE_SENSOR))
        temperature = sensor.state if sensor else None
        unit = sensor.attributes.get("unit_of_measurement") if sensor else None
        if TEMPERATURE_OUTPUT in self.data:
            writes[TEMPERATURE_OUTPUT] = temperature_line(temperature, unit)
        if CLOCK_OUTPUT in self.data:
            writes[CLOCK_OUTPUT] = clock_line(
                now,
                temperature,
                unit,
                show_temperature=TEMPERATURE_SENSOR in self.data and TEMPERATURE_OUTPUT not in self.data,
            )
        for key, line in writes.items():
            if not self.active:
                return
            await self._async_write(self.data[key], line, force=force)

    async def _async_write(self, entity_id, line, *, force):
        state = self._state(entity_id)
        registry_entry = self.registry.async_get(entity_id)
        if (
            state is None
            or state.state == "unavailable"
            or registry_entry is None
            or registry_entry.platform != "mqtt"
            or registry_entry.domain != "text"
        ):
            return
        limit = state.attributes.get("max", 255)
        if isinstance(limit, int) and 0 < limit < len(line):
            line = line[: limit - 1] + "…"
        if not force and self.sent.get(entity_id) == line:
            return
        try:
            await self.hass.services.async_call(
                "text",
                "set_value",
                {"entity_id": entity_id, "value": line},
                blocking=True,
            )
        except HomeAssistantError as err:
            _LOGGER.debug("Could not update display entity %s: %s", entity_id, err)
        else:
            self.sent[entity_id] = line
