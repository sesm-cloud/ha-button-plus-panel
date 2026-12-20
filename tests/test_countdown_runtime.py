import asyncio
from datetime import datetime
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

try:
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.core import HomeAssistant, SupportsResponse
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel import countdown_runtime
from custom_components.button_plus_panel.const import COUNTDOWN_OUTPUTS, DOMAIN, WASTE_CALENDAR


class CountdownRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.assertTrue(await bootstrap.async_load_base_functionality(self.hass))

        self.zone = ZoneInfo("Europe/Berlin")
        self.now = datetime(2026, 3, 28, 18, tzinfo=self.zone)
        self.enterContext(patch.object(countdown_runtime, "dt_util")).now.side_effect = lambda: self.now
        self.tick = self.enterContext(
            patch.object(countdown_runtime, "async_track_time_change", return_value=Mock(return_value=None))
        )
        self.calendar = "calendar.waste"
        self.hass.states.async_set(self.calendar, "off")
        self.events = [
            {"start": "2026-03-28", "summary": "Gelber Sack"},
            {"start": "2026-03-28T23:15:00+00:00", "summary": "Papier"},
            {"start": "2026-07-26", "summary": "Sperrmüll"},
        ]
        self.failed = False
        self.windows = []
        self.writes = []
        self.hass.services.async_register(
            "calendar", "get_events", self._get_events, supports_response=SupportsResponse.ONLY
        )
        self.hass.services.async_register("text", "set_value", self._set_text)
        self.targets = {
            category: self._entity(category, platform="template" if category == "organic" else "mqtt")
            for category in COUNTDOWN_OUTPUTS
        }
        self.unload_pending = True
        self.entry = config_entries.ConfigEntry(
            data={
                WASTE_CALENDAR: self.calendar,
                **{key: self.targets[category] for category, key in COUNTDOWN_OUTPUTS.items()},
            },
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={},
            source=config_entries.SOURCE_USER,
            state=config_entries.ConfigEntryState.LOADED,
            subentries_data=None,
            title="Test countdowns",
            unique_id=None,
            version=1,
        )
        self.addAsyncCleanup(self._unload)

    def _entity(self, name, platform):
        entity_id = er.async_get(self.hass).async_get_or_create("text", platform, name).entity_id
        self.hass.states.async_set(entity_id, "unknown")
        return entity_id

    async def _get_events(self, call):
        self.windows.append(dict(call.data))
        if self.failed:
            raise HomeAssistantError("Calendar offline")
        return {self.calendar: {"events": self.events}}

    async def _set_text(self, call):
        data = call.data
        self.writes.append((data["entity_id"], data["value"]))
        self.hass.states.async_set(data["entity_id"], data["value"])

    async def _settle(self):
        await asyncio.wait_for(self.hass.async_block_till_done(wait_background_tasks=True), 3)

    async def _setup(self):
        await countdown_runtime.async_setup_countdowns(self.hass, self.entry)
        await self._settle()

    async def _unload(self):
        if self.unload_pending:
            self.unload_pending = False
            await self.entry._async_process_on_unload(self.hass)

    async def test_initial_window_includes_today_and_uses_local_dates(self):
        await self._setup()

        self.assertEqual(self.windows, [{
            "entity_id": self.calendar,
            "start_date_time": "2026-03-28T00:00:00+01:00",
            "end_date_time": "2026-07-26T00:00:00+02:00",
        }])
        self.assertEqual(dict(self.writes), {
            self.targets["yellow"]: "0",
            self.targets["paper"]: "1",
            self.targets["residual"]: "–",
            self.targets["bulky"]: "–",
        })
        self.assertEqual(self.tick.call_args.kwargs, {"minute": 0, "second": 0})

    async def test_midnight_and_hourly_refresh_only_write_changes(self):
        await self._setup()
        self.writes.clear()
        tick = self.tick.call_args.args[1]
        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        tick(self.now)
        await self._settle()
        self.assertEqual(dict(self.writes), {
            self.targets["yellow"]: "–",
            self.targets["paper"]: "0",
            self.targets["bulky"]: "119",
        })
        self.writes.clear()
        self.now = self.now.replace(hour=1)
        tick(self.now)
        await self._settle()
        self.assertEqual(len(self.windows), 3)
        self.assertEqual(self.writes, [])

    async def test_text_reconnect_resends_only_affected_output_without_query(self):
        await self._setup()
        self.writes.clear()
        paper = self.targets["paper"]
        self.hass.states.async_set(paper, "unavailable")
        await self._settle()
        self.assertEqual(self.writes, [])
        self.hass.states.async_set(paper, "unknown")
        await self._settle()
        self.assertEqual(self.writes, [(paper, "1")])
        self.assertEqual(len(self.windows), 1)

    async def test_calendar_changes_failure_recovery_and_unload(self):
        await self._setup()
        self.writes.clear()
        paper = self.targets["paper"]
        self.failed = True
        self.hass.states.async_set(self.calendar, "on")
        await self._settle()
        self.assertEqual(dict(self.writes), {self.targets["yellow"]: "–", paper: "–"})
        self.failed = False
        self.hass.states.async_set(self.calendar, "off")
        await self._settle()
        self.assertEqual(dict(self.writes)[paper], "1")
        self.assertEqual(len(self.windows), 3)
        await self._unload()
        self.hass.states.async_set(self.calendar, "on")
        self.tick.call_args.args[1](self.now)
        await self._settle()
        self.assertEqual(len(self.windows), 3)
        self.tick.return_value.assert_called_once_with()
