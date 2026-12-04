"""Sensor entities for KR Lottery Kit (public winning results + aliased per-account status)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, INTEGRATION_NAME
from .coordinator import KrLotteryCoordinator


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
    entities: list[SensorEntity] = [
        LottoLatestWinningSensor(coord, entry),
        PensionLatestWinningSensor(coord, entry),
    ]
    for u in coord.usernames:
        alias_id, label = coord.aliases[u]
        entities.append(AccountDepositSensor(coord, entry, alias_id, label))
        entities.append(AccountStatusSensor(coord, entry, alias_id, label))
    async_add_entities(entities)


class LottoLatestWinningSensor(CoordinatorEntity[KrLotteryCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "lotto_latest_winning"
    _attr_icon = "mdi:numeric-6-circle-outline"

    def __init__(self, coordinator: KrLotteryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_lotto_latest_winning"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> str | None:
        w = (self.coordinator.data or {}).get("lotto_winning") or {}
        nums = w.get("numbers")
        if not nums:
            return None
        bonus = w.get("bonus_num")
        return f"{', '.join(str(n) for n in nums)} + {bonus}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict((self.coordinator.data or {}).get("lotto_winning") or {})


class PensionLatestWinningSensor(CoordinatorEntity[KrLotteryCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "pension_latest_winning"
    _attr_icon = "mdi:ticket-percent-outline"

    def __init__(self, coordinator: KrLotteryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_pension_latest_winning"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> str | None:
        w = (self.coordinator.data or {}).get("pension_winning") or {}
        if not w:
            return None
        grp = w.get("group") or w.get("wnBndNo") or ""
        num = w.get("number") or w.get("wnRnkVl") or ""
        if grp and num:
            return f"{grp}조 {num}"
        return str(num) if num else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict((self.coordinator.data or {}).get("pension_winning") or {})


class AccountDepositSensor(CoordinatorEntity[KrLotteryCoordinator], SensorEntity):
    """Exposes account deposit using alias Account_N (never raw username)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:wallet-outline"
    _attr_native_unit_of_measurement = "KRW"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: KrLotteryCoordinator, entry: ConfigEntry, alias_id: str, label: str
    ) -> None:
        super().__init__(coordinator)
        self._alias_id = alias_id
        self._attr_unique_id = f"{entry.entry_id}_{alias_id}_deposit"
        self._attr_name = f"{label} 예치금"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        acc = ((self.coordinator.data or {}).get("accounts") or {}).get(self._alias_id) or {}
        return int(acc.get("deposit", 0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        acc = ((self.coordinator.data or {}).get("accounts") or {}).get(self._alias_id) or {}
        return {
            "alias": self._alias_id,
            "logged_in": acc.get("logged_in", False),
            "purchase_available": acc.get("purchase_available", 0),
            "weekly_lotto_bought": acc.get("weekly_lotto_bought", 0),
            "weekly_lotto_remaining": acc.get("weekly_lotto_remaining", 5),
            "daily_pension_bought": acc.get("daily_pension_bought", 0),
            "daily_pension_remaining": acc.get("daily_pension_remaining", 5),
        }


class AccountStatusSensor(CoordinatorEntity[KrLotteryCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:clipboard-check-outline"

    def __init__(
        self, coordinator: KrLotteryCoordinator, entry: ConfigEntry, alias_id: str, label: str
    ) -> None:
        super().__init__(coordinator)
        self._alias_id = alias_id
        self._attr_unique_id = f"{entry.entry_id}_{alias_id}_status"
        self._attr_name = f"{label} 상태"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> str:
        acc = ((self.coordinator.data or {}).get("accounts") or {}).get(self._alias_id) or {}
        return str(acc.get("last_result") or "대기 중")[:250]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        acc = ((self.coordinator.data or {}).get("accounts") or {}).get(self._alias_id) or {}
        return {
            "alias": self._alias_id,
            "last_error": acc.get("last_error", "없음"),
            "uncertain_locked": acc.get("uncertain_locked", False),
        }
