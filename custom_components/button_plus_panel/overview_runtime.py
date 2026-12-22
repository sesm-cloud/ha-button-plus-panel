"""Update the panel overview and its independent status indicator."""

import asyncio
from datetime import timedelta
import logging

from homeassistant.const import ATTR_ENTITY_ID, ATTR_RESTORED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    OVERVIEW_BACK_BUTTON,
    OVERVIEW_BUTTON,
    OVERVIEW_PAGE,
    OVERVIEW_ROW_OUTPUTS,
    OVERVIEW_STATUS_ICON,
    OVERVIEW_STATUS_LED,
    OVERVIEW_STATUS_VALUE,
    PAGE_CONTROL,
)
from .overview_model import overview_snapshot
from .waste_runtime import _event_timestamp

_LOGGER = logging.getLogger(__name__)
_FRESHNESS = timedelta(seconds=5)


async def async_setup_overview(hass, entry):
    """Attach the configured overview to the entry lifetime."""
    runtime = _OverviewRuntime(hass, entry)
    if not (runtime.targets or runtime.buttons):
        return None
    runtime.async_start()
    return runtime


def _available(state):
    return state is not None and state.state != STATE_UNAVAILABLE and not state.attributes.get(ATTR_RESTORED)


class _OverviewRuntime:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.registry = er.async_get(hass)
        data = entry.data
        self.status = data.get(OVERVIEW_STATUS_VALUE)
        self.status_icon = data.get(OVERVIEW_STATUS_ICON, False)
        self.led = data.get(OVERVIEW_STATUS_LED)
        self.rows = tuple(tuple(data.get(key) for key in pair) for pair in OVERVIEW_ROW_OUTPUTS)
        self.targets = set(filter(None, (self.status, self.led, *(target for pair in self.rows for target in pair))))
        self.page = data.get(PAGE_CONTROL)
        self.button = data.get(OVERVIEW_BUTTON)
        self.buttons = set(filter(None, (self.button, data.get(OVERVIEW_BACK_BUTTON)))) if self.page else set()
        self.started = dt_util.utcnow()
        self.last_event = {}
        self.active = True
        self.sources = set()
        self.unsubscribe_sources = None
        self.sent = {}
        self.invalid = set()
        self.dirty = False
        self.force = False
        self.refresh_task = None
        self.page_lock = asyncio.Lock()

    @callback
    def async_start(self):
        unload = self.entry.async_on_unload
        unload(self._stop)
        if self.buttons:
            unload(async_track_state_change_event(self.hass, self.buttons, self._button_changed))
        if self.targets:
            unload(async_track_state_change_event(self.hass, self.targets, self._output_changed))
            unload(async_track_time_change(self.hass, self._minute, second=0))
            for event_type in (er.EVENT_ENTITY_REGISTRY_UPDATED, dr.EVENT_DEVICE_REGISTRY_UPDATED, ar.EVENT_AREA_REGISTRY_UPDATED):
                unload(self.hass.bus.async_listen(event_type, self._registry_changed))
            self._schedule()

    @callback
    def _stop(self):
        self.active = False
        if self.unsubscribe_sources:
            self.unsubscribe_sources()
            self.unsubscribe_sources = None

    @callback
    def _registry_changed(self, event):
        for key in ("entity_id", "old_entity_id"):
            if (target := event.data.get(key)) in self.targets:
                self.invalid.add(target)
        self._schedule()

    @callback
    def _output_changed(self, event):
        if _available(event.data["old_state"]) != _available(event.data["new_state"]):
            self.invalid.add(event.data["entity_id"])
            self._schedule()

    @callback
    def _minute(self, _now):
        self.force = True
        self._schedule()

    @callback
    def _schedule(self, _event=None):
        if not self.active or not self.targets:
            return
        self.dirty = True
        if self.refresh_task is None:
            self.refresh_task = self.entry.async_create_background_task(
                self.hass, self._refresh(), "button_plus_panel_overview_refresh", eager_start=False
            )

    async def async_repaint(self):
        """Recompute and replay all configured overview outputs."""
        self._minute(None)
        if self.refresh_task is not None:
            await asyncio.shield(self.refresh_task)

    async def _refresh(self):
        try:
            while self.active and self.dirty:
                self.dirty = False
                if self.force:
                    self.sent.clear()
                    self.force = False
                for target in self.invalid:
                    self.sent.pop(target, None)
                self.invalid.clear()
                snapshot = overview_snapshot(self.hass, self.entry.data)
                if snapshot.sources != self.sources:
                    if self.unsubscribe_sources:
                        self.unsubscribe_sources()
                    self.sources = set(snapshot.sources)
                    self.unsubscribe_sources = (
                        async_track_state_change_event(self.hass, self.sources, self._schedule)
                        if self.sources else None
                    )
                status_value = snapshot.icon if self.status_icon else snapshot.total
                await self._write(self.status, "text", "set_value", value=status_value)
                color = snapshot.color
                if color is None:
                    await self._write(self.led, "light", "turn_off")
                else:
                    await self._write(self.led, "light", "turn_on", rgb_color=color)
                for (left, right), (contact, light) in zip(self.rows, snapshot.rows, strict=True):
                    await self._write(left, "text", "set_value", value=contact)
                    await self._write(right, "text", "set_value", value=light)
        finally:
            self.refresh_task = None

    def _mqtt_record(self, entity_id, domain):
        record = self.registry.async_get(entity_id) if entity_id else None
        return record if record is not None and record.domain == domain and record.platform == "mqtt" else None

    def _is_mqtt(self, entity_id, domain):
        return self._mqtt_record(entity_id, domain) is not None

    async def _call(self, target, domain, service, **settings):
        try:
            await self.hass.services.async_call(
                domain, service, {ATTR_ENTITY_ID: target, **settings}, blocking=True
            )
        except (HomeAssistantError, OSError) as err:
            _LOGGER.debug("Could not update overview target %s: %s", target, err)
            return False
        return True

    async def _write(self, target, domain, service, **settings):
        record = self._mqtt_record(target, domain) if self.active else None
        if record is None or not _available(self.hass.states.get(target)):
            self.sent.pop(target, None)
            return
        if domain == "light":
            button = self._mqtt_record(self.button, "event")
            if target != self.led or not record.device_id or button is None or button.device_id != record.device_id:
                self.sent.pop(target, None)
                return
        value = (service, settings)
        if self.sent.get(target) == value:
            return
        if await self._call(target, domain, service, **settings):
            self.sent[target] = value
        else:
            self.sent.pop(target, None)

    @callback
    def _button_changed(self, event):
        button = event.data["entity_id"]
        if not self.active or not self._is_mqtt(button, "event"):
            return
        old, new = event.data["old_state"], event.data["new_state"]
        stamp = _event_timestamp(new)
        if (
            stamp is None
            or new is not self.hass.states.get(button)
            or not _available(old)
            or stamp <= self.last_event.get(button, self.started)
            or (old_stamp := _event_timestamp(old)) is not None and stamp <= old_stamp
            or not timedelta(0) <= dt_util.utcnow() - stamp <= _FRESHNESS
        ):
            return
        self.last_event[button] = stamp
        if new.attributes.get("event_type") == "shortpress":
            self.entry.async_create_background_task(
                self.hass, self._toggle(button, stamp), "button_plus_panel_overview_page"
            )

    async def _toggle(self, button, stamp):
        async with self.page_lock:
            if (
                not self.active
                or not self._is_mqtt(button, "event")
                or _event_timestamp(self.hass.states.get(button)) != stamp
                or not timedelta(0) <= dt_util.utcnow() - stamp <= _FRESHNESS
                or not self._is_mqtt(self.page, "number")
            ):
                return
            state = self.hass.states.get(self.page)
            if not _available(state) or state.state == STATE_UNKNOWN:
                return
            try:
                current = float(state.state)
            except ValueError:
                return
            if current == OVERVIEW_PAGE:
                await self._call(self.page, "number", "set_value", value=1)
            elif current == 1 and button == self.button:
                await self._call(self.page, "number", "set_value", value=OVERVIEW_PAGE)
