"""Refresh both display pages when a Button+ announces it is online."""

import asyncio
import logging
import re

from homeassistant.components import mqtt
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import HOUSE_OUTPUT

_DISPLAY_ID = re.compile(r"(?:text\.)?(btn_[0-9a-f]{6})_displayitem_\d+_value")
_LOGGER = logging.getLogger(__name__)


async def async_setup_reconnect(hass, entry, *repaint):
    """Subscribe for known default-schema devices, independent of entity renames."""
    entity_id = entry.data.get(HOUSE_OUTPUT)
    record = er.async_get(hass).async_get(entity_id) if entity_id else None
    if record is None or record.platform != "mqtt":
        return
    match = _DISPLAY_ID.fullmatch(record.unique_id)
    if match is None:
        return

    async def message_received(message):
        if not message.retain and message.payload.strip().casefold() == "online":
            await asyncio.gather(*(refresh() for refresh in repaint))

    try:
        unsubscribe = await mqtt.async_subscribe(
            hass, f"buttonplus/{match[1]}/availability", message_received, qos=1
        )
    except HomeAssistantError as err:
        _LOGGER.debug("Could not subscribe to panel availability: %s", err)
        return
    entry.async_on_unload(unsubscribe)
