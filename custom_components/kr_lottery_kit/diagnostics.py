"""Diagnostics support for KR Lottery Kit with strict credential and PII redaction."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ACCOUNTS,
    CONF_PENSION_WORKER_TOKEN,
    CONF_PENSION_WORKER_URL,
    DOMAIN,
)

TO_REDACT = {
    CONF_ACCOUNTS,
    CONF_PENSION_WORKER_TOKEN,
    CONF_PENSION_WORKER_URL,
    "username",
    "password",
    "token",
    "csrf",
    "session",
    "cookie",
    "account_1_username",
    "account_1_password",
    "account_2_username",
    "account_2_password",
    "account_3_username",
    "account_3_password",
    "account_4_username",
    "account_4_password",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    ed = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coord = ed.get("coordinator")
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "runtime": {
            "configured_account_count": len(coord.accounts) if coord else 0,
            "lotto_purchase_enabled": coord.enable_lotto_purchase if coord else False,
            "pension_worker_configured": bool(coord.pension_worker_url) if coord else False,
            "latest_lotto_round": ((coord.data or {}).get("lotto_winning") or {}).get("round_no")
            if coord
            else None,
            "latest_pension_round": ((coord.data or {}).get("pension_winning") or {}).get("round_no")
            if coord
            else None,
        },
    }
