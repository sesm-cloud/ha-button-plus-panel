import asyncio
from datetime import date, datetime, timedelta, timezone
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

try:
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.components.calendar import DATA_COMPONENT, CalendarEntity, CalendarEvent
    from homeassistant.components.calendar.services import async_setup_services
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.entity_component import EntityComponent
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel import waste_runtime
from custom_components.button_plus_panel.const import (
    DOMAIN, PAGE_CONTROL, WASTE_BUTTON, WASTE_CALENDAR, WASTE_LED, WASTE_WALL_LED,
)


class PickupCalendar(CalendarEntity):
    _attr_name = "Pickups"
    _attr_should_poll = False
    event = None

    def __init__(self):
        self.windows = []
        self.events = []
        self.failed = False
        self.blocker = None

    async def async_get_events(self, hass, start_date, end_date):
        self.windows.append((start_date, end_date))
        if self.blocker:
            await self.blocker.wait()
        if self.failed:
            raise HomeAssistantError("Calendar offline")
        return self.events


class WasteRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.storage = Path(config.name, ".storage")
        self.storage.mkdir()
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.assertTrue(await bootstrap.async_load_base_functionality(self.hass))

        component = EntityComponent(logging.getLogger(__name__), "calendar", self.hass)
        self.hass.data[DATA_COMPONENT] = component
        async_setup_services(self.hass)
        self.calendar = PickupCalendar()
        await component.async_add_entities([self.calendar])
        self.zone = ZoneInfo("Europe/Berlin")
        self.now = datetime(2026, 3, 28, 18, tzinfo=self.zone)
        self.clock = Mock(wraps=waste_runtime.dt_util)
        self.clock.now.side_effect = lambda: self.now
        self.clock.utcnow.side_effect = lambda: self.now.astimezone(timezone.utc)
        self.enterContext(patch.object(waste_runtime, "dt_util", self.clock))
        self.tick = self.enterContext(
            patch.object(waste_runtime, "async_track_time_change", return_value=Mock(return_value=None))
        )

        self.led = self._entity("light", "front", "off")
        self.page = self._entity("number", "page", "1.0")
        self.button = self._entity("event", "info", "unknown")
        self.data = {
            WASTE_CALENDAR: self.calendar.entity_id,
            WASTE_LED: self.led,
            WASTE_BUTTON: self.button,
            PAGE_CONTROL: self.page,
        }
        self.entry = self._entry(self.data)
        self.calls = []
        for domain, service in (("light", "turn_on"), ("light", "turn_off"), ("number", "set_value")):
            self.hass.services.async_register(domain, service, self._record)
        self.addAsyncCleanup(self.entry._async_process_on_unload, self.hass)

    def _entry(self, data):
        return config_entries.ConfigEntry(
            data=data,
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={},
            source=config_entries.SOURCE_USER,
            state=config_entries.ConfigEntryState.LOADED,
            subentries_data=None,
            title="Test waste reminder",
            unique_id=None,
            version=1,
        )

    def _entity(self, domain, name, state, platform="mqtt"):
        entity_id = er.async_get(self.hass).async_get_or_create(domain, platform, name).entity_id
        self.hass.states.async_set(entity_id, state)
        return entity_id

    async def _record(self, call):
        self.calls.append((call.service, dict(call.data)))
        if call.service == "set_value":
            self.hass.states.async_set(self.page, str(call.data["value"]))

    async def _settle(self):
        await asyncio.wait_for(self.hass.async_block_till_done(wait_background_tasks=True), 3)

    async def _setup(self, entry=None):
        await waste_runtime.async_setup_waste_led(self.hass, entry or self.entry)
        await self._settle()

    def _press(self, event_type, *, at=None, **attributes):
        self.now += timedelta(milliseconds=10)
        timestamp = (at or self.now).astimezone(timezone.utc).isoformat(timespec="milliseconds")
        self.hass.states.async_set(self.button, timestamp, {"event_type": event_type, **attributes})
        return self.now

    def _pickup_day(self):
        return self.now.date() + timedelta(days=1)

    def _all_day(self, title):
        return CalendarEvent(self._pickup_day(), self._pickup_day() + timedelta(days=1), title)

    async def test_native_calendar_simultaneous_pickups_and_local_dst_bounds(self):
        # 23:15 UTC is already the next day in Berlin.
        timed = datetime(2026, 3, 28, 23, 15, tzinfo=timezone.utc)
        self.calendar.events = [
            self._all_day("Papier"),
            CalendarEvent(timed, timed + timedelta(hours=1), "Gelber Sack"),
            CalendarEvent(date(2026, 3, 28), date(2026, 3, 30), "Restmüll"),
        ]
        await self._setup()
        self.assertEqual(self.calls, [("turn_on", {"entity_id": self.led, "rgb_color": (255, 255, 0)})])
        start, end = self.calendar.windows[0]
        self.assertEqual(start.astimezone(self.zone).isoformat(), "2026-03-29T00:00:00+01:00")
        self.assertEqual(end.astimezone(self.zone).isoformat(), "2026-03-30T00:00:00+02:00")
        self.assertEqual(self.tick.call_args.kwargs, {"hour": [0, 18], "minute": 0, "second": 0})

        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        self.tick.call_args.args[1](self.now)
        await self._settle()
        self.assertEqual(self.calls[-1], ("turn_off", {"entity_id": self.led}))
        self.assertEqual(len(self.calendar.windows), 1)

    async def test_wall_led_mirrors_color_and_turns_off_on_acknowledgement(self):
        wall = self._entity("light", "wall", "off")
        entry = self._entry({**self.data, WASTE_WALL_LED: wall})
        self.addAsyncCleanup(entry._async_process_on_unload, self.hass)
        self.calendar.events = [self._all_day("Bioabfall")]
        await self._setup(entry)
        self.assertEqual(self.calls, [
            ("turn_on", {"entity_id": self.led, "rgb_color": (255, 128, 0)}),
            ("turn_on", {"entity_id": wall, "rgb_color": (255, 128, 0)}),
        ])
        self._press("longpress")
        await self._settle()
        self.assertEqual(self.calls[-2:], [
            ("turn_off", {"entity_id": self.led}),
            ("turn_off", {"entity_id": wall}),
        ])

    async def test_gestures_persist_only_long_press_and_survive_reload(self):
        self.calendar.events = [self._all_day("Papier"), self._all_day("Gelber Sack")]
        await self._setup()
        self._press("shortpress")
        await self._settle()
        self._press("shortpress")
        await self._settle()
        self.assertEqual(
            [call for call in self.calls if call[0] == "set_value"],
            [("set_value", {"entity_id": self.page, "value": 2}),
             ("set_value", {"entity_id": self.page, "value": 1})],
        )
        path = self.storage / f"{DOMAIN}.waste.{self.entry.entry_id}"
        self.assertFalse(path.exists())
        with patch.object(waste_runtime.Store, "async_save", autospec=True, side_effect=waste_runtime.Store.async_save) as save:
            self._press("longpress")
            self._press("longpress")
            await self._settle()
            self.assertEqual(save.await_count, 1)
        self.assertEqual(json.loads(path.read_text())["data"], {"date": "2026-03-29"})
        self.assertEqual(self.calls[-1], ("turn_off", {"entity_id": self.led}))
        self.assertEqual(sum(call[0] == "set_value" for call in self.calls), 2)

        await self.entry._async_process_on_unload(self.hass)
        self.calls.clear()
        self._press("shortpress")
        await self._settle()
        self.assertEqual(self.calls, [])
        self.assertTrue(self.tick.return_value.called)
        await self._setup()
        self.assertEqual(self.calls, [("turn_off", {"entity_id": self.led})])
        self.now = self.now.replace(day=29)
        self.calendar.events = [self._all_day("Restmüll")]
        self.tick.call_args.args[1](self.now)
        await self._settle()
        self.assertEqual(self.calls[-1], ("turn_on", {"entity_id": self.led, "rgb_color": (255, 255, 255)}))

    async def test_rejects_restore_stale_duplicate_click_and_unsafe_number(self):
        self.calendar.events = [self._all_day("Papier")]
        await self._setup()
        self.calls.clear()
        self.hass.states.async_remove(self.button)
        self._press("shortpress")
        self._press("longpress", restored=True)
        self.hass.states.async_set(self.button, "unavailable")
        self._press("shortpress")
        self._press("longpress", at=self.now - timedelta(seconds=10))
        original = self._press("click")
        self._press("longpress", at=original)
        self._press("shortpress", at=original - timedelta(milliseconds=5))
        await self._settle()
        self.assertEqual(self.calls, [])
        wrong = self._entity("number", "not_mqtt", "1", platform="demo")
        await self.entry._async_process_on_unload(self.hass)
        entry = self._entry({**self.data, PAGE_CONTROL: wrong})
        self.addAsyncCleanup(entry._async_process_on_unload, self.hass)
        await self._setup(entry)
        self.calls.clear()
        self._press("shortpress")
        await self._settle()
        self.assertEqual(self.calls, [])

    async def test_source_failure_turns_off_without_touching_saved_date(self):
        path = self.storage / f"{DOMAIN}.waste.{self.entry.entry_id}"
        data = {"version": 1, "key": path.name, "data": {"date": "2026-03-28"}}
        path.write_text(json.dumps(data))
        self.calendar.events = [self._all_day("Papier")]
        await self._setup()
        self.calendar.failed = True
        self.hass.states.async_set(self.calendar.entity_id, "on")
        await self._settle()
        self.assertEqual(self.calls[-1], ("turn_off", {"entity_id": self.led}))
        self._press("longpress")
        await self._settle()
        self.assertEqual(json.loads(path.read_text()), data)

    async def test_no_pair_no_work_and_non_mqtt_led_never_driven(self):
        await self._setup(self._entry({WASTE_CALENDAR: self.calendar.entity_id, WASTE_LED: self.led}))
        self.tick.assert_not_called()
        self.assertEqual(self.calendar.windows, [])
        wrong = self._entity("light", "not_mqtt", "off", platform="demo")
        entry = self._entry({**self.data, WASTE_LED: wrong})
        self.addAsyncCleanup(entry._async_process_on_unload, self.hass)
        self.calendar.events = [self._all_day("Papier")]
        await self._setup(entry)
        self.assertEqual(self.calls, [])

    async def test_unload_cancels_pending_refresh(self):
        started = asyncio.Event()
        self.calendar.blocker = asyncio.Event()
        get_events = self.calendar.async_get_events

        async def blocked(*args):
            started.set()
            return await get_events(*args)

        self.calendar.async_get_events = blocked
        self.calendar.events = [self._all_day("Papier")]
        try:
            await waste_runtime.async_setup_waste_led(self.hass, self.entry)
            await asyncio.wait_for(started.wait(), 2)
            await asyncio.wait_for(self.entry._async_process_on_unload(self.hass), 2)
        finally:
            self.calendar.blocker.set()
        await self._settle()
        self.assertEqual(self.calls, [])
