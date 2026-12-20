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
from custom_components.button_plus_panel.const import (
    COUNTDOWN_OUTPUTS,
    COUNTDOWN_SORT,
    DOMAIN,
    WASTE_CALENDAR,
    WASTE_PREVIEW_TITLE,
    WASTE_PREVIEW_VALUE,
)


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
        self.light_writes = []
        self.hass.services.async_register(
            "calendar", "get_events", self._get_events, supports_response=SupportsResponse.ONLY
        )
        self.hass.services.async_register("text", "set_value", self._set_text)
        self.hass.services.async_register("light", "turn_on", self._turn_on)
        self.targets = {
            category: self._entity(category, platform="template" if category == "organic" else "mqtt")
            for category in COUNTDOWN_OUTPUTS
        }
        self.unload_pending = True
        self._create_entry()
        self.addAsyncCleanup(self._unload)

    def _create_entry(self, **data):
        self.entry = config_entries.ConfigEntry(
            data={
                WASTE_CALENDAR: self.calendar,
                **{key: self.targets[category] for category, key in COUNTDOWN_OUTPUTS.items()},
                **data,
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

    def _entity(self, name, platform, domain="text"):
        entity_id = er.async_get(self.hass).async_get_or_create(domain, platform, name).entity_id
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

    async def _turn_on(self, call):
        data = call.data
        self.light_writes.append((data["entity_id"], data["rgb_color"], data["brightness"]))
        self.hass.states.async_set(data["entity_id"], "on")

    def _enable_sort(self, slots, **data):
        self._create_entry(**{COUNTDOWN_SORT: True, **data})
        self.enterContext(patch.object(countdown_runtime, "resolve_sorted_targets", return_value=slots))

    async def _settle(self):
        await asyncio.wait_for(self.hass.async_block_till_done(wait_background_tasks=True), 3)

    async def _setup(self):
        runtime = await countdown_runtime.async_setup_countdowns(self.hass, self.entry)
        await self._settle()
        return runtime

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
        self.assertEqual(self.tick.call_args.kwargs, {"second": 0})

    async def test_midnight_and_hourly_refresh_repaint_current_labels(self):
        await self._setup()
        self.writes.clear()
        tick = self.tick.call_args.args[1]
        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        tick(self.now)
        await self._settle()
        self.assertEqual(dict(self.writes), {
            self.targets["yellow"]: "–",
            self.targets["paper"]: "0",
            self.targets["residual"]: "–",
            self.targets["bulky"]: "119",
        })
        expected = self.writes.copy()
        self.writes.clear()
        self.now = self.now.replace(hour=1)
        tick(self.now)
        await self._settle()
        self.assertEqual(len(self.windows), 3)
        self.assertEqual(self.writes, expected)

    async def test_forced_and_minute_repaint_reuse_labels_but_not_after_midnight(self):
        runtime = await self._setup()
        expected = self.writes.copy()
        self.writes.clear()
        await runtime.async_repaint()
        self.assertEqual(self.writes, expected)
        self.writes.clear()
        tick = self.tick.call_args.args[1]
        self.now = self.now.replace(minute=1)
        tick(self.now)
        await self._settle()
        self.assertEqual(self.writes, expected)
        self.writes.clear()
        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        await runtime.async_repaint()
        self.assertEqual(self.writes, [])
        self.assertEqual(len(self.windows), 1)

    async def test_force_during_write_replays_after_inflight_cache_update(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def set_text(call):
            if not started.is_set():
                started.set()
                await release.wait()
            await self._set_text(call)

        self.hass.services.async_register("text", "set_value", set_text)
        runtime = await countdown_runtime.async_setup_countdowns(self.hass, self.entry)
        await asyncio.wait_for(started.wait(), 3)
        repaint = asyncio.create_task(runtime.async_repaint())
        await asyncio.sleep(0)
        self.assertFalse(repaint.done())
        release.set()
        await asyncio.wait_for(repaint, 3)
        self.assertEqual(self.writes, self.writes[:4] * 2)
        self.assertEqual(len(self.writes), 8)
        self.assertEqual(len(self.windows), 1)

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

    def _preview_options(self):
        return {
            WASTE_PREVIEW_TITLE: self._entity("preview_title", "mqtt"),
            WASTE_PREVIEW_VALUE: self._entity("preview_value", "mqtt"),
        }

    async def test_preview_without_fixed_outputs_updates_countdown_and_repaints(self):
        preview = self._preview_options()
        title, value = preview.values()
        self._create_entry(**{key: None for key in COUNTDOWN_OUTPUTS.values()}, **preview)
        self.events = [
            {"start": "2026-03-28", "summary": "Sperrmüll"},
            {"start": "2026-04-04", "summary": "Papier"},
            {"start": "2026-03-30", "summary": "Bioabfall"},
        ]
        runtime = await self._setup()
        self.assertEqual(self.writes, [(title, "Biomüll"), (value, "2 Tage")])

        self.writes.clear()
        self.hass.states.async_set(self.calendar, "on")
        await self._settle()
        self.assertEqual(self.writes, [])

        tick = self.tick.call_args.args[1]
        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        tick(self.now)
        await self._settle()
        expected = [(title, "Biomüll"), (value, "1 Tag")]
        self.assertEqual(self.writes, expected)

        self.writes.clear()
        self.now = self.now.replace(minute=1)
        tick(self.now)
        await self._settle()
        self.assertEqual(self.writes, expected)
        self.writes.clear()
        await runtime.async_repaint()
        self.assertEqual(self.writes, expected)

        self.writes.clear()
        for state in ("unavailable", "unknown"):
            self.hass.states.async_set(value, state)
            await self._settle()
        self.assertEqual(self.writes, [(value, "1 Tag")])
        self.assertEqual(len(self.windows), 3)
        self.assertEqual(self.light_writes, [])

    async def test_preview_with_sorted_mode_but_no_slots_falls_back_without_regular_pickup(self):
        preview = self._preview_options()
        title, value = preview.values()
        self._enable_sort(None, **preview)
        self.events = [{"start": "2026-03-28", "summary": "Sperrmüll"}]
        await self._setup()
        self.assertEqual(self.writes, [(title, "Info / Müll"), (value, "–")])

        self.writes.clear()
        self.events = []
        self.hass.states.async_set(self.calendar, "on")
        await self._settle()
        self.assertEqual(self.writes, [])

        self.events = [{"start": "2026-03-28", "summary": "Bioabfall"}]
        self.hass.states.async_set(self.calendar, "off")
        await self._settle()
        self.assertEqual(self.writes, [(title, "Biomüll"), (value, "0 Tage")])
        self.assertEqual(self.light_writes, [])

    def test_countdown_brightness_changes_at_three_days(self):
        for days, expected in (("0", 64), ("3", 64), ("4", 32), ("100", 32), ("–", 32)):
            with self.subTest(days=days):
                self.assertEqual(countdown_runtime._countdown_brightness(days), expected)

    async def test_sorted_slots_reorder_cache_and_repaint_after_reconnect(self):
        slots = tuple(
            (self._entity(f"center_{i}", "mqtt"), self._entity(f"top_{i}", "mqtt"),
             self._entity(f"front_{i}", "mqtt", "light"))
            for i in range(5)
        )
        self._enable_sort(slots)
        runtime = await self._setup()

        self.assertEqual(self.writes, [
            item
            for (center, top, _), (days, title) in zip(
                slots, [("0", "Gelber Sack"), ("1", "Papiermüll"), ("–", "Restmüll"),
                        ("–", "Biomüll"), ("–", "Sperrmüll")], strict=True
            )
            for item in ((center, days), (top, title))
        ])
        self.assertEqual(self.light_writes, [
            (front, color, brightness)
            for (_, _, front), color, brightness in zip(
                slots, [(255, 255, 0), (0, 0, 255), (255, 255, 255), (0, 255, 0), (255, 0, 0)],
                [64, 64, 32, 32, 32], strict=True
            )
        ])
        expected = (self.writes.copy(), self.light_writes.copy())
        self.writes.clear()
        self.light_writes.clear()
        await runtime.async_repaint()
        self.assertEqual((self.writes, self.light_writes), expected)
        self.assertEqual(len(self.windows), 1)
        self.writes.clear()
        self.light_writes.clear()

        tick = self.tick.call_args.args[1]
        self.now = datetime(2026, 3, 29, tzinfo=self.zone)
        tick(self.now)
        await self._settle()
        self.assertEqual(self.hass.states.get(slots[0][1]).state, "Papiermüll")
        self.assertEqual(self.hass.states.get(slots[1][0]).state, "119")
        self.assertEqual(self.hass.states.get(slots[1][1]).state, "Sperrmüll")
        self.writes.clear()
        self.light_writes.clear()
        self.now = self.now.replace(minute=1)
        tick(self.now)
        await self._settle()
        self.assertEqual((len(self.writes), len(self.light_writes)), (10, 5))
        self.assertEqual(len(self.windows), 2)
        self.writes.clear()
        self.light_writes.clear()

        for state in ("unavailable", "unknown"):
            for target in slots[0]:
                self.hass.states.async_set(target, state)
            await self._settle()
        center, top, front = slots[0]
        self.assertEqual(self.writes, [(center, "0"), (top, "Papiermüll")])
        self.assertEqual(self.light_writes, [(front, (0, 0, 255), 64)])
        self.assertEqual(len(self.windows), 2)

        await self._unload()
        self.writes.clear()
        self.light_writes.clear()
        for target in slots[0]:
            self.hass.states.async_set(target, "unavailable")
            self.hass.states.async_set(target, "unknown")
        tick(self.now)
        await runtime.async_repaint()
        await self._settle()
        self.assertEqual((self.writes, self.light_writes), ([], []))
        self.assertEqual(len(self.windows), 2)

    async def test_sorted_without_safe_slots_does_not_fall_back_to_fixed_outputs(self):
        self._enable_sort(None)
        self.assertIsNone(await self._setup())
        self.assertEqual((self.windows, self.writes, self.light_writes), ([], [], []))
        self.tick.assert_not_called()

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
