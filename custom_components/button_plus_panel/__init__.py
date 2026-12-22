"""Button+ Panel integration."""


async def async_setup_entry(hass, entry):
    """Start syncing the configured display fields."""
    from .countdown_runtime import async_setup_countdowns
    from .display import DisplaySync
    from .overview_runtime import async_setup_overview
    from .reconnect import async_setup_reconnect
    from .waste_runtime import async_setup_waste_led

    await async_setup_waste_led(hass, entry)
    countdowns = await async_setup_countdowns(hass, entry)
    overview = await async_setup_overview(hass, entry)
    display = DisplaySync(hass, entry)
    display.async_start()
    repaint = [display.async_repaint]
    if countdowns is not None:
        repaint.append(countdowns.async_repaint)
    if overview is not None:
        repaint.append(overview.async_repaint)
    await async_setup_reconnect(hass, entry, *repaint)
    return True


async def async_unload_entry(hass, entry):
    """Let Home Assistant release the registered listeners."""
    return True
