"""Button entities for KR Lottery Kit (guarded refresh and opt-in Lotto purchase)."""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, INTEGRATION_NAME
from .coordinator import KrLotteryCoordinator
from .dashboard_api import DashboardInputError

_LOGGER = logging.getLogger(__name__)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=INTEGRATION_NAME,
        manufacturer="redchupa",
        model="KR Lottery Kit",
        entry_type=DeviceEntryType.SERVICE,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coord: KrLotteryCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[ButtonEntity] = [KrLotteryRefreshButton(coord, entry)]
    for u in coord.usernames:
        alias_id, label = coord.aliases[u]
        entities.append(AccountBuyLottoAuto1Button(coord, entry, alias_id, label))
    async_add_entities(entities)


class KrLotteryRefreshButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "refresh_now"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: KrLotteryCoordinator, entry: ConfigEntry) -> None:
        self._coord = coordinator
        self._attr_unique_id = f"{entry.entry_id}_refresh_now"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        ok = await self._coord.async_safe_manual_refresh()
        if not ok:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refresh_cooldown",
            )


class AccountBuyLottoAuto1Button(ButtonEntity):
    """Guarded 1-game auto Lotto 6/45 purchase button (requires opt-in enable_lotto_purchase)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:cart-outline"

    def __init__(
        self, coordinator: KrLotteryCoordinator, entry: ConfigEntry, alias_id: str, label: str
    ) -> None:
        self._coord = coordinator
        self._alias_id = alias_id
        self._attr_unique_id = f"{entry.entry_id}_{alias_id}_buy_lotto_auto_1"
        self._attr_name = f"{label} 로또 1매 자동 구매"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        try:
            status, msg = await self._coord.async_purchase(self._alias_id, "lotto_auto_1")
        except DashboardInputError as exc:
            status, msg = "error", str(exc)
        _LOGGER.info("KR Lottery Kit button purchase (%s): %s", self._alias_id, status)
        if status != "success":
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="purchase_error",
                translation_placeholders={"message": str(msg)[:200]},
            )
