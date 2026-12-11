"""Constants for KR Lottery Kit."""
from __future__ import annotations

DOMAIN = "kr_lottery_kit"
INTEGRATION_NAME = "KR Lottery Kit"
APP_VERSION = "1.0.13"

CONF_ACCOUNTS = "accounts"
CONF_ENABLE_LOTTO_PURCHASE = "enable_lotto_purchase"
CONF_ADMIN_ONLY = "admin_only"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 3600
MIN_SCAN_INTERVAL = 1800
MAX_SCAN_INTERVAL = 86400

RELOGIN_COOLDOWN_SECONDS = 60.0
MANUAL_REFRESH_COOLDOWN_SECONDS = 60.0

PANEL_URL = "kr-lottery-kit"
PANEL_TITLE = "LotTo"
PANEL_ICON = "mdi:ticket-confirmation-outline"
API_PREFIX = "/api/kr_lottery_kit"
STATIC_PANEL_URL = "/api/kr_lottery_kit_panel"
# The panel module is imported by the HA frontend, not navigated to, so it
# keeps the plain static path; only pages inside the iframe need /api.
STATIC_MODULE_URL = "/kr_lottery_kit_panel"
DATA_SUBDIR = ".storage/kr_lottery_kit"
ISSUE_AUTH_LOCKED = "auth_locked"

# Options removed in 1.0.11 (Pension 720+ purchase); dropped by async_migrate_entry.
REMOVED_OPTION_KEYS = ("enable_pension_purchase", "pension_worker_url", "pension_worker_token")
