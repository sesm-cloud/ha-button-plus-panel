"""Button+ Panel integration."""


async def async_setup_entry(hass, entry):
    """Start syncing the configured display fields."""
    from .countdown_runtime import async_setup_countdowns
    from .display import DisplaySync
    from .waste_runtime import async_setup_waste_led

    await async_setup_waste_led(hass, entry)
    await async_setup_countdowns(hass, entry)
    DisplaySync(hass, entry).async_start()
    return True


async def async_unload_entry(hass, entry):
    """Let Home Assistant release the registered listeners."""
    return True
