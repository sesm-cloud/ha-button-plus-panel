"""Refresh the configured MQTT waste countdown outputs."""

import asyncio
from datetime import datetime, time, timedelta
import logging

from homeassistant.const import ATTR_ENTITY_ID, ATTR_RESTORED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    COUNTDOWN_OUTPUTS,
    COUNTDOWN_SORT,
    WASTE_CALENDAR,
    WASTE_PREVIEW_TITLE,
    WASTE_PREVIEW_VALUE,
)
from .countdown_targets import resolve_sorted_targets
from .waste_countdown import countdown_labels, sorted_countdown_rows
from .waste_runtime import _pickup_events

_LOGGER = logging.getLogger(__name__)
_HORIZON = timedelta(days=120)
_CALENDAR_TIMEOUT = 10
_BRIGHTNESS_NEAR = 64
_BRIGHTNESS_DIM = _BRIGHTNESS_NEAR // 2


def _countdown_brightness(days):
    return _BRIGHTNESS_NEAR if days.isdecimal() and int(days) <= 3 else _BRIGHTNESS_DIM


async def async_setup_countdowns(hass, entry):
    """Attach countdown updates and return the runtime when configured."""
    outputs = {}
    slots = ()
    title = entry.data.get(WASTE_PREVIEW_TITLE)
    value = entry.data.get(WASTE_PREVIEW_VALUE)
    preview = (title, value) if title and value else ()
    if entry.data.get(COUNTDOWN_SORT):
        slots = resolve_sorted_targets(er.async_get(hass), entry.data) or ()
    else:
        outputs = {
            category: target
            for category, key in COUNTDOWN_OUTPUTS.items()
            if (target := entry.data.get(key))
        }
    if not (outputs or slots or preview):
        return None
    runtime = _CountdownRuntime(hass, entry, outputs, slots, preview)
    runtime.async_start()
    return runtime


class _CountdownRuntime:
    def __init__(self, hass, entry, outputs, slots=(), preview=()):
        self.hass = hass
        self.entry = entry
        self.outputs = outputs
        self.slots = slots
        self.preview = preview
        self.calendar = entry.data.get(WASTE_CALENDAR)
        self.registry = er.async_get(hass)
        self.active = True
        self.refresh_task = None
        self.query_pending = False
        self.repaint_pending = False
        self.reconnected = set()
        self.labels = {}
        self.labels_date = None
        self.sent = {}

    @callback
    def async_start(self):
        unload = self.entry.async_on_unload
        unload(async_track_time_change(self.hass, self._clock_changed, second=0))
        if self.calendar:
            unload(async_track_state_change_event(self.hass, self.calendar, self._calendar_changed))
        targets = {target for slot in self.slots for target in slot} if self.slots else set(self.outputs.values())
        targets.update(self.preview)
        unload(async_track_state_change_event(self.hass, targets, self._output_changed))
        unload(self._stop)
        self._calendar_changed(None)

    @callback
    def _stop(self):
        self.active = False

    @callback
    def _calendar_changed(self, _event_or_time):
        self.query_pending = True
        self._schedule()

    @callback
    def _clock_changed(self, now):
        if not self.active:
            return
        if now.minute == 0:
            self.query_pending = True
        self.repaint_pending = True
        self._schedule()

    async def async_repaint(self):
        """Replay the current countdowns without requesting calendar events."""
        if not self.active:
            return
        self.repaint_pending = True
        self._schedule()
        await asyncio.shield(self.refresh_task)

    @staticmethod
    def _available(state):
        return state is not None and state.state != STATE_UNAVAILABLE and not state.attributes.get(ATTR_RESTORED)

    @callback
    def _output_changed(self, event):
        old, new = event.data["old_state"], event.data["new_state"]
        if self._available(old) != self._available(new):
            self.reconnected.add(event.data["entity_id"])
            self._schedule()

    @callback
    def _schedule(self):
        if self.active and self.refresh_task is None:
            self.refresh_task = self.entry.async_create_background_task(
                self.hass, self._refresh(), "button_plus_panel_countdown_refresh", eager_start=False
            )

    def _calendar_available(self):
        state = self.hass.states.get(self.calendar) if self.calendar else None
        return self._available(state) and state.domain == "calendar" and state.state != STATE_UNKNOWN

    async def _read_events(self, now):
        if not self._calendar_available():
            return []
        today = now.date()
        start = datetime.combine(today, time(), now.tzinfo)
        end = datetime.combine(today + _HORIZON, time(), now.tzinfo)
        try:
            async with asyncio.timeout(_CALENDAR_TIMEOUT):
                response = await self.hass.services.async_call(
                    "calendar",
                    "get_events",
                    {
                        ATTR_ENTITY_ID: self.calendar,
                        "start_date_time": start.isoformat(),
                        "end_date_time": end.isoformat(),
                    },
                    blocking=True,
                    return_response=True,
                )
            events = _pickup_events(response, self.calendar, now.tzinfo)
        except (HomeAssistantError, OSError, ValueError, TimeoutError) as err:
            _LOGGER.debug("Could not read countdown events from %s: %s", self.calendar, err)
            return []
        return [(pickup, summary) for pickup, summary in events if today <= pickup < end.date()]

    async def _refresh(self):
        try:
            while self.active and (self.query_pending or self.repaint_pending or self.reconnected):
                if self.query_pending:
                    self.query_pending = False
                    now = dt_util.now()
                    events = await self._read_events(now)
                    if self.query_pending or now.date() != dt_util.now().date():
                        self.query_pending = True
                        continue
                    self.labels = countdown_labels(now.date(), events)
                    self.labels_date = now.date()
                if self.repaint_pending:
                    self.sent.clear()
                    self.repaint_pending = False
                for target in self.reconnected:
                    self.sent.pop(target, None)
                self.reconnected.clear()
                if self.labels_date != dt_util.now().date():
                    continue
                for target, domain, service, settings in self._output_values():
                    if not self.active or self.query_pending or self.labels_date != dt_util.now().date():
                        break
                    await self._write(target, domain, service, settings)
        finally:
            self.refresh_task = None

    def _output_values(self):
        if self.preview:
            row = next(
                (
                    row
                    for row in sorted_countdown_rows(self.labels)
                    if row.category != "bulky" and row.days.isdecimal()
                ),
                None,
            )
            title = row.title if row else "Info / Müll"
            value = ("1 Tag" if row.days == "1" else f"{row.days} Tage") if row else "–"
            yield self.preview[0], "text", "set_value", {"value": title}
            yield self.preview[1], "text", "set_value", {"value": value}
        if not self.slots:
            for category, target in self.outputs.items():
                yield target, "text", "set_value", {"value": self.labels[category]}
            return
        if resolve_sorted_targets(self.registry, self.entry.data) != self.slots:
            for slot in self.slots:
                for target in slot:
                    self.sent.pop(target, None)
            return
        for (center, top, front), row in zip(self.slots, sorted_countdown_rows(self.labels), strict=True):
            yield center, "text", "set_value", {"value": row.days}
            yield top, "text", "set_value", {"value": row.title}
            yield front, "light", "turn_on", {
                "rgb_color": row.color,
                "brightness": _countdown_brightness(row.days),
            }

    async def _write(self, target, domain, service, settings):
        record = self.registry.async_get(target)
        if (
            record is None
            or record.domain != domain
            or record.platform != "mqtt"
            or not self._available(self.hass.states.get(target))
        ):
            self.sent.pop(target, None)
            return
        if self.sent.get(target) == settings:
            return
        try:
            await self.hass.services.async_call(
                domain, service, {ATTR_ENTITY_ID: target, **settings}, blocking=True
            )
        except (HomeAssistantError, OSError) as err:
            self.sent.pop(target, None)
            _LOGGER.debug("Could not update waste countdown %s: %s", target, err)
        else:
            self.sent[target] = settings
