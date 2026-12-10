"""Config flow, reauth flow, and options flow for KR Lottery Kit."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ACCOUNTS,
    CONF_ADMIN_ONLY,
    CONF_ENABLE_LOTTO_PURCHASE,
    CONF_ENABLE_PENSION_PURCHASE,
    CONF_PENSION_WORKER_TOKEN,
    CONF_PENSION_WORKER_URL,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    INTEGRATION_NAME,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .pension_worker import normalize_worker_url
from .purchase_guard import MAX_ACCOUNTS, clamp_update_interval

# Collapsed "advanced" section holding the optional Pension 720+ Companion Worker
# settings. Most users never need it, so it stays folded away and blank.
SECTION_PENSION_WORKER = "pension_worker"
_SECTION_KEYS = (CONF_PENSION_WORKER_URL, CONF_PENSION_WORKER_TOKEN)


def _flatten(user_input: dict[str, Any] | None) -> dict[str, Any]:
    """Lift the collapsed section's fields to the top level."""
    flat = dict(user_input or {})
    nested = flat.pop(SECTION_PENSION_WORKER, None)
    if isinstance(nested, dict):
        for key in _SECTION_KEYS:
            if key in nested:
                flat[key] = nested[key]
    return flat


def _extract_accounts(
    user_input: dict[str, Any],
    existing: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Build up to MAX_ACCOUNTS account pairs; preserves existing password if blank on options edit."""
    prev_by_user = {
        str(a.get("username", "")): str(a.get("password", ""))
        for a in (existing or [])
        if isinstance(a, dict) and a.get("username")
    }
    accounts: list[dict[str, str]] = []
    seen: set[str] = set()
    for idx in range(1, MAX_ACCOUNTS + 1):
        u = str(user_input.get(f"account_{idx}_username", "") or "").strip()
        p = str(user_input.get(f"account_{idx}_password", "") or "")
        if not u:
            continue
        if not p and u in prev_by_user:
            p = prev_by_user[u]
        if u and p and u not in seen:
            seen.add(u)
            accounts.append({"username": u, "password": p})
    return accounts[:MAX_ACCOUNTS]


def _schema(defaults: dict[str, Any], include_accounts: bool = True) -> vol.Schema:
    fields: dict[Any, Any] = {}
    existing_accounts = defaults.get(CONF_ACCOUNTS) or []
    if include_accounts:
        for idx in range(1, MAX_ACCOUNTS + 1):
            cur_u = (
                existing_accounts[idx - 1].get("username", "")
                if len(existing_accounts) >= idx and isinstance(existing_accounts[idx - 1], dict)
                else ""
            )
            fields[vol.Optional(f"account_{idx}_username", default=cur_u)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.TEXT)
            )
            # NEVER prefill stored passwords
            fields[vol.Optional(f"account_{idx}_password", default="")] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
    fields[
        vol.Optional(
            CONF_SCAN_INTERVAL,
            default=clamp_update_interval(
                int(defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                min_interval=MIN_SCAN_INTERVAL,
            ),
        )
    ] = NumberSelector(
        NumberSelectorConfig(
            min=MIN_SCAN_INTERVAL,
            max=MAX_SCAN_INTERVAL,
            step=300,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )
    fields[
        vol.Optional(
            CONF_ENABLE_LOTTO_PURCHASE,
            default=bool(defaults.get(CONF_ENABLE_LOTTO_PURCHASE, True)),
        )
    ] = BooleanSelector()
    fields[
        vol.Optional(
            CONF_ENABLE_PENSION_PURCHASE,
            default=bool(defaults.get(CONF_ENABLE_PENSION_PURCHASE, True)),
        )
    ] = BooleanSelector()
    fields[
        vol.Optional(
            CONF_ADMIN_ONLY,
            default=bool(defaults.get(CONF_ADMIN_ONLY, False)),
        )
    ] = BooleanSelector()
    worker_url = str(defaults.get(CONF_PENSION_WORKER_URL, "") or "")
    worker_fields: dict[Any, Any] = {
        vol.Optional(CONF_PENSION_WORKER_URL, default=worker_url): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
        # NEVER prefill stored worker token
        vol.Optional(CONF_PENSION_WORKER_TOKEN, default=""): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
    fields[vol.Required(SECTION_PENSION_WORKER)] = section(
        vol.Schema(worker_fields),
        # Unfold only when a worker is already configured.
        {"collapsed": not worker_url},
    )
    return vol.Schema(fields)


class KrLotteryKitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config flow for KR Lottery Kit (public mode or up to 4 accounts)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _flatten(user_input)
            worker_url_raw = str(user_input.get(CONF_PENSION_WORKER_URL, "") or "").strip()
            try:
                worker_url = normalize_worker_url(worker_url_raw)
            except ValueError:
                errors[SECTION_PENSION_WORKER] = "invalid_worker_url"
                worker_url = ""

            if not errors:
                accounts = _extract_accounts(user_input)
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                data = {
                    CONF_ACCOUNTS: accounts,
                    CONF_SCAN_INTERVAL: clamp_update_interval(
                        int(user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                        min_interval=MIN_SCAN_INTERVAL,
                    ),
                    CONF_ENABLE_LOTTO_PURCHASE: bool(
                        user_input.get(CONF_ENABLE_LOTTO_PURCHASE, True)
                    ),
                    CONF_ENABLE_PENSION_PURCHASE: bool(
                        user_input.get(CONF_ENABLE_PENSION_PURCHASE, True)
                    ),
                    CONF_ADMIN_ONLY: bool(user_input.get(CONF_ADMIN_ONLY, False)),
                    CONF_PENSION_WORKER_URL: worker_url,
                    CONF_PENSION_WORKER_TOKEN: str(
                        user_input.get(CONF_PENSION_WORKER_TOKEN, "") or ""
                    ).strip(),
                }
                return self.async_create_entry(title=INTEGRATION_NAME, data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when account passwords change or lock."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        reauth_entry = self._get_reauth_entry()
        current = {**reauth_entry.data, **reauth_entry.options}
        existing_accounts = current.get(CONF_ACCOUNTS) or []

        if user_input is not None:
            accounts = _extract_accounts(user_input, existing=existing_accounts)
            updated = {**reauth_entry.data, CONF_ACCOUNTS: accounts}
            # The options flow also stores CONF_ACCOUNTS, and options override data
            # when the coordinator merges them. Drop the stale copy so the new
            # credentials actually take effect.
            options = {
                k: v for k, v in reauth_entry.options.items() if k != CONF_ACCOUNTS
            }
            if options != dict(reauth_entry.options):
                self.hass.config_entries.async_update_entry(
                    reauth_entry, options=options
                )
            return self.async_update_reload_and_abort(reauth_entry, data=updated)

        fields: dict[Any, Any] = {}
        for idx in range(1, MAX_ACCOUNTS + 1):
            cur_u = (
                existing_accounts[idx - 1].get("username", "")
                if len(existing_accounts) >= idx and isinstance(existing_accounts[idx - 1], dict)
                else ""
            )
            fields[vol.Optional(f"account_{idx}_username", default=cur_u)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.TEXT)
            )
            fields[vol.Optional(f"account_{idx}_password", default="")] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(fields),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KrLotteryKitOptionsFlow()


class KrLotteryKitOptionsFlow(OptionsFlow):
    """Options flow for KR Lottery Kit (never prefills stored secrets)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}
        existing_accounts = current.get(CONF_ACCOUNTS) or []

        if user_input is not None:
            user_input = _flatten(user_input)
            worker_url_raw = str(user_input.get(CONF_PENSION_WORKER_URL, "") or "").strip()
            try:
                worker_url = normalize_worker_url(worker_url_raw)
            except ValueError:
                errors[SECTION_PENSION_WORKER] = "invalid_worker_url"
                worker_url = ""

            if not errors:
                new_token = str(user_input.get(CONF_PENSION_WORKER_TOKEN, "") or "").strip()
                accounts = _extract_accounts(user_input, existing=existing_accounts)
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_ACCOUNTS: accounts,
                        CONF_SCAN_INTERVAL: clamp_update_interval(
                            int(user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                            min_interval=MIN_SCAN_INTERVAL,
                        ),
                        CONF_ENABLE_LOTTO_PURCHASE: bool(
                            user_input.get(CONF_ENABLE_LOTTO_PURCHASE, True)
                        ),
                        CONF_ENABLE_PENSION_PURCHASE: bool(
                            user_input.get(CONF_ENABLE_PENSION_PURCHASE, True)
                        ),
                        CONF_ADMIN_ONLY: bool(user_input.get(CONF_ADMIN_ONLY, False)),
                        CONF_PENSION_WORKER_URL: worker_url,
                        CONF_PENSION_WORKER_TOKEN: new_token
                        if new_token
                        else str(current.get(CONF_PENSION_WORKER_TOKEN, "") or ""),
                    },
                )

        return self.async_show_form(
            step_id="init",
            data_schema=_schema(current),
            errors=errors,
        )
