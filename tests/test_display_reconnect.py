import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

try:
    from homeassistant.core import State
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel.const import CONTACTS, HOUSE_OUTPUT, OUTPUTS
from custom_components.button_plus_panel.display import DisplaySync


class DisplayReconnectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.contact = "binary_sensor.test_door"
        self.outputs = {key: f"text.{key}" for key in OUTPUTS}
        self.states = {
            entity_id: State(entity_id, "initial") for entity_id in self.outputs.values()
        }
        self.states[self.contact] = State(self.contact, "off")
        self.write = AsyncMock()
        hass = SimpleNamespace(
            states=self.states, services=SimpleNamespace(async_call=self.write)
        )
        entry = SimpleNamespace(data={CONTACTS: [self.contact], **self.outputs})
        mqtt_text = SimpleNamespace(platform="mqtt", domain="text")
        registry = SimpleNamespace(async_get=dict.fromkeys(self.outputs.values(), mqtt_text).get)
        with patch("custom_components.button_plus_panel.display.er.async_get", return_value=registry):
            self.display = DisplaySync(hass, entry)
        self.addCleanup(self.display._async_stop)

    def written(self):
        return {
            call.args[2]["entity_id"]: call.args[2]["value"]
            for call in self.write.await_args_list
        }

    async def test_minute_tick_resends_unchanged_outputs_without_clock(self):
        await self.display._async_sync()
        initial = self.written()
        self.assertEqual(set(initial), set(self.outputs.values()))
        self.write.reset_mock()
        await self.display._async_sync()
        self.write.assert_not_awaited()

        await self.display._async_tick(None)
        self.assertEqual(self.written(), initial)

    async def test_repaint_waits_for_inflight_sync_and_uses_fresh_states(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def hold_first_write(*args, **kwargs):
            started.set()
            await release.wait()

        self.write.side_effect = hold_first_write
        normal = asyncio.create_task(self.display._async_sync())
        await started.wait()
        self.states[self.contact] = State(self.contact, "on")
        repaint = asyncio.create_task(self.display.async_repaint())
        await asyncio.sleep(0)
        self.assertEqual(self.write.await_count, 1)

        release.set()
        await asyncio.gather(normal, repaint)
        self.assertEqual(self.write.await_count, 2 * len(self.outputs))
        self.assertEqual(self.written()[self.outputs[HOUSE_OUTPUT]], "1 offen")

    async def test_stop_prevents_remaining_and_queued_writes(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def hold_first_write(*args, **kwargs):
            started.set()
            await release.wait()

        self.write.side_effect = hold_first_write
        first = asyncio.create_task(self.display.async_repaint())
        await started.wait()
        queued = asyncio.create_task(self.display.async_repaint())
        await asyncio.sleep(0)
        self.display._async_stop()
        release.set()
        await asyncio.gather(first, queued)
        await self.display._async_tick(None)
        self.assertEqual(self.write.await_count, 1)
