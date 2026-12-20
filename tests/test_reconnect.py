from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    from homeassistant.exceptions import HomeAssistantError
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Home Assistant is required for the runtime tests") from err

from custom_components.button_plus_panel.const import HOUSE_OUTPUT
from custom_components.button_plus_panel import reconnect


class ReconnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_live_online_repaints_both_pages(self):
        hass = object()
        entry = SimpleNamespace(
            data={HOUSE_OUTPUT: "text.renamed_house"}, async_on_unload=Mock()
        )
        registry = Mock()
        registry.async_get.return_value = SimpleNamespace(
            platform="mqtt", unique_id="text.btn_abcdef_displayitem_0_value"
        )
        unsubscribe = Mock()
        display, countdowns = AsyncMock(), AsyncMock()
        with (
            patch.object(reconnect.er, "async_get", return_value=registry),
            patch.object(reconnect.mqtt, "async_subscribe", return_value=unsubscribe) as subscribe,
        ):
            await reconnect.async_setup_reconnect(hass, entry, display, countdowns)

        registry.async_get.assert_called_once_with("text.renamed_house")
        connection, topic, receive = subscribe.call_args.args
        self.assertIs(connection, hass)
        self.assertEqual(topic, "buttonplus/btn_abcdef/availability")
        entry.async_on_unload.assert_called_once_with(unsubscribe)
        await receive(SimpleNamespace(retain=True, payload="online"))
        await receive(SimpleNamespace(retain=False, payload="offline"))
        display.assert_not_awaited()
        countdowns.assert_not_awaited()
        await receive(SimpleNamespace(retain=False, payload="online"))
        display.assert_awaited_once()
        countdowns.assert_awaited_once()

    async def test_other_mqtt_naming_uses_periodic_refresh_only(self):
        entry = SimpleNamespace(data={HOUSE_OUTPUT: "text.house"})
        registry = Mock()
        registry.async_get.return_value = SimpleNamespace(platform="mqtt", unique_id="house")
        with (
            patch.object(reconnect.er, "async_get", return_value=registry),
            patch.object(reconnect.mqtt, "async_subscribe") as subscribe,
        ):
            await reconnect.async_setup_reconnect(object(), entry, AsyncMock())
        subscribe.assert_not_awaited()

    async def test_unavailable_mqtt_leaves_periodic_refresh_running(self):
        entry = SimpleNamespace(data={HOUSE_OUTPUT: "text.house"}, async_on_unload=Mock())
        registry = Mock()
        registry.async_get.return_value = SimpleNamespace(
            platform="mqtt", unique_id="btn_abcdef_displayitem_0_value"
        )
        with (
            patch.object(reconnect.er, "async_get", return_value=registry),
            patch.object(reconnect.mqtt, "async_subscribe", side_effect=HomeAssistantError),
        ):
            await reconnect.async_setup_reconnect(object(), entry, AsyncMock())
        entry.async_on_unload.assert_not_called()
