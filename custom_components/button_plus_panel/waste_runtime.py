"""Use the configured MQTT front LED and event entity for pickup reminders."""

import asyncio
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
import logging

from homeassistant.const import ATTR_ENTITY_ID, ATTR_RESTORED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, PAGE_CONTROL, WASTE_BUTTON, WASTE_CALENDAR, WASTE_LED, WASTE_WALL_LED
from .waste_reminder import WasteReminder, build_waste_reminder

_LOGGER = logging.getLogger(__name__)
_MISSING = {STATE_UNKNOWN, STATE_UNAVAILABLE}
_FRESHNESS = timedelta(seconds=5)
_CALENDAR_TIMEOUT = 10


async def async_setup_waste_led(hass, entry):
    """Attach the reminder to the lifetime of a configured entry."""
    data = entry.data
    if not (data.get(WASTE_LED) and data.get(WASTE_BUTTON)):
        return
    runtime = _WasteRuntime(hass, entry)
    stored = await runtime.store.async_load()
    if isinstance(stored, Mapping) and isinstance(value := stored.get("date"), str):
        try:
            runtime.acknowledged = date.fromisoformat(value)
        except ValueError:
            _LOGGER.warning("Invalid waste acknowledgment date for %s", entry.entry_id)
    runtime.async_start()


def _event_timestamp(state):
    if state is None or state.state in _MISSING or state.attributes.get(ATTR_RESTORED):
        return None
    try:
        stamp = dt_util.parse_datetime(state.state)
    except ValueError:
        return None
    return stamp if stamp is not None and stamp.utcoffset() == timedelta(0) else None


def _pickup_events(response, entity_id, zone):
    """Decode calendar.get_events, retaining dates of event starts only."""
    if not isinstance(response, Mapping) or not isinstance(item := response.get(entity_id), Mapping):
        raise ValueError("Missing calendar response")
    if not isinstance(events := item.get("events"), list):
        raise ValueError("Missing event list")
    pickups = []
    for event in events:
        if not isinstance(event, Mapping):
            raise ValueError("Invalid calendar event")
        start, summary = event.get("start"), event.get("summary")
        if not isinstance(start, str) or not isinstance(summary, str):
            raise ValueError("Invalid calendar event start or summary")
        if len(start) == 10:
            pickup = date.fromisoformat(start)
        else:
            stamp = datetime.fromisoformat(start)
            if stamp.utcoffset() is None:
                raise ValueError("Calendar event start has no time zone")
            pickup = stamp.astimezone(zone).date()
        pickups.append((pickup, summary))
    return pickups


class _WasteRuntime:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.calendar = entry.data.get(WASTE_CALENDAR)
        self.led = entry.data[WASTE_LED]
        self.leds = tuple(dict.fromkeys(filter(None, (self.led, entry.data.get(WASTE_WALL_LED)))))
        self.button = entry.data[WASTE_BUTTON]
        self.page = entry.data.get(PAGE_CONTROL)
        self.registry = er.async_get(hass)
        self.store = Store(hass, 1, f"{DOMAIN}.waste.{entry.entry_id}", atomic_writes=True)
        self.lock = asyncio.Lock()
        self.acknowledged = None
        self.visible = None
        self.sent = {}
        self.active = True
        self.last_event = dt_util.utcnow()

    @callback
    def async_start(self):
        unload = self.entry.async_on_unload
        unload(async_track_time_change(self.hass, self._schedule_refresh, hour=[0, 18], minute=0, second=0))
        unload(async_track_state_change_event(self.hass, self.button, self._button_changed))
        unload(async_track_state_change_event(self.hass, self.leds, self._led_changed))
        if self.calendar:
            unload(async_track_state_change_event(self.hass, self.calendar, self._schedule_refresh))
        unload(self._stop)
        self._schedule_refresh(None)

    @callback
    def _stop(self):
        self.active = False

    @callback
    def _schedule_refresh(self, _event_or_time):
        if self.active:
            self.entry.async_create_background_task(
                self.hass, self._refresh(), "button_plus_panel_waste_refresh"
            )

    @callback
    def _led_changed(self, event):
        old, new = event.data["old_state"], event.data["new_state"]
        if self._available_led(old) != self._available_led(new):
            self.sent.pop(event.data["entity_id"], None)
            self.visible = None
            self._schedule_refresh(event)

    @callback
    def _button_changed(self, event):
        if not self.active or not self._is_mqtt(self.button, "event"):
            return
        old, new = event.data["old_state"], event.data["new_state"]
        stamp = _event_timestamp(new)
        if (
            stamp is None
            or old is None
            or old.state == STATE_UNAVAILABLE
            or old.attributes.get(ATTR_RESTORED)
            or stamp <= self.last_event
            or (old_stamp := _event_timestamp(old)) is not None and stamp <= old_stamp
            or not timedelta(0) <= dt_util.utcnow() - stamp <= _FRESHNESS
        ):
            return
        self.last_event = stamp
        event_type = new.attributes.get("event_type")
        if event_type == "shortpress" and self.page:
            self.entry.async_create_background_task(
                self.hass, self._toggle_page(), "button_plus_panel_waste_page"
            )
        elif event_type == "longpress" and self.visible:
            # Let an immediate acknowledgment write finish during unload.
            pickup = self.visible
            self.entry.async_create_task(
                self.hass, self._acknowledge(pickup), "button_plus_panel_waste_ack"
            )

    def _is_mqtt(self, entity_id, domain):
        record = self.registry.async_get(entity_id)
        return record is not None and record.domain == domain and record.platform == "mqtt"

    @staticmethod
    def _available_led(state):
        return state is not None and state.state != STATE_UNAVAILABLE and not state.attributes.get(ATTR_RESTORED)

    def _calendar_available(self):
        state = self.hass.states.get(self.calendar) if self.calendar else None
        return (
            state is not None
            and state.domain == "calendar"
            and state.state not in _MISSING
            and not state.attributes.get(ATTR_RESTORED)
        )

    async def _reminder(self, now):
        tomorrow = now.date() + timedelta(days=1)
        if now.time() < time(18) or self.acknowledged == tomorrow or not self._calendar_available():
            return WasteReminder()
        start = datetime.combine(tomorrow, time(), now.tzinfo)
        end = datetime.combine(tomorrow + timedelta(days=1), time(), now.tzinfo)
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
        except (HomeAssistantError, OSError, ValueError) as err:
            _LOGGER.debug("Could not read pickup events from %s: %s", self.calendar, err)
            return WasteReminder()
        current = dt_util.now()
        if current.date() != now.date() or not self._calendar_available():
            return WasteReminder()
        return build_waste_reminder(current, events, self.acknowledged)

    async def _refresh(self):
        async with self.lock:
            if not self.active:
                return
            reminder = await self._reminder(dt_util.now())
            await self._write_led(reminder)

    async def _write_led(self, reminder):
        self.visible = None
        color = reminder.colors[0] if reminder.colors else None
        for entity_id in self.leds:
            written = await self._write_target(entity_id, color)
            if entity_id == self.led and written:
                self.visible = reminder.acknowledge_date

    async def _write_target(self, entity_id, color):
        if (
            not self.active
            or not self._is_mqtt(entity_id, "light")
            or not self._available_led(self.hass.states.get(entity_id))
        ):
            self.sent.pop(entity_id, None)
            return False
        if entity_id not in self.sent or self.sent[entity_id] != color:
            data = {ATTR_ENTITY_ID: entity_id}
            if color:
                data["rgb_color"] = color
            try:
                await self.hass.services.async_call(
                    "light", "turn_on" if color else "turn_off", data, blocking=True
                )
            except HomeAssistantError as err:
                self.sent.pop(entity_id, None)
                _LOGGER.debug("Could not update waste LED %s: %s", entity_id, err)
                return False
            self.sent[entity_id] = color
        return True

    async def _acknowledge(self, pickup):
        async with self.lock:
            now = dt_util.now()
            if (
                not self.active
                or self.visible != pickup
                or self.acknowledged == pickup
                or pickup != now.date() + timedelta(days=1)
                or now.time() < time(18)
                or not self._calendar_available()
                or not self._is_mqtt(self.led, "light")
                or not self._available_led(self.hass.states.get(self.led))
            ):
                return
            await self.store.async_save({"date": pickup.isoformat()})
            self.acknowledged = pickup
            if self.active:
                await self._write_led(WasteReminder())

    async def _toggle_page(self):
        async with self.lock:
            if not self.active or not self._is_mqtt(self.page, "number"):
                return
            state = self.hass.states.get(self.page)
            if state is None or state.state in _MISSING or state.attributes.get(ATTR_RESTORED):
                return
            try:
                page = float(state.state)
            except ValueError:
                return
            if page not in (1, 2):
                return
            try:
                await self.hass.services.async_call(
                    "number", "set_value", {ATTR_ENTITY_ID: self.page, "value": 3 - int(page)}, blocking=True
                )
            except HomeAssistantError as err:
                _LOGGER.debug("Could not change panel page %s: %s", self.page, err)
