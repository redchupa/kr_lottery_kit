"""KR Lottery Kit — Korean Lotto 6/45 & Pension 720+ integration for Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, REMOVED_OPTION_KEYS
from .coordinator import KrLotteryCoordinator
from .panel import async_remove_panel, async_setup_panel
from .views import async_register_views

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 -> 1.2: drop the removed Pension 720+ purchase options."""
    if entry.version > 1:
        return False
    if entry.version == 1 and entry.minor_version < 2:
        data = {k: v for k, v in entry.data.items() if k not in REMOVED_OPTION_KEYS}
        options = {k: v for k, v in entry.options.items() if k not in REMOVED_OPTION_KEYS}
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, version=1, minor_version=2
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = KrLotteryCoordinator(hass, entry)
    # The coordinator attaches a log handler and opens HTTP sessions as soon as
    # it is created. Register the cleanup now so a failed first refresh (setup
    # retry) does not leak them; it also runs on a normal unload.
    entry.async_on_unload(coordinator.async_close)
    await coordinator.async_init_runtime()
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "coordinator": coordinator,
    }

    async_register_views(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_setup_panel(hass, require_admin=coordinator.admin_only)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)

    if not hass.data.get(DOMAIN):
        await async_remove_panel(hass)

    return unload_ok
