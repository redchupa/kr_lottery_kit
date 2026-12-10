"""Coordinator for KR Lottery Kit preserving all 8 purchase and anti-abuse guardrails."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import secrets
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    APP_VERSION,
    CONF_ACCOUNTS,
    CONF_ADMIN_ONLY,
    CONF_ENABLE_LOTTO_PURCHASE,
    CONF_ENABLE_PENSION_PURCHASE,
    CONF_PENSION_WORKER_TOKEN,
    CONF_PENSION_WORKER_URL,
    CONF_SCAN_INTERVAL,
    DATA_SUBDIR,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ISSUE_AUTH_LOCKED,
    MANUAL_REFRESH_COOLDOWN_SECONDS,
    MIN_SCAN_INTERVAL,
    RELOGIN_COOLDOWN_SECONDS,
)
from .dashboard_api import (
    AliasLogFilter,
    DashboardInputError,
    account_aliases,
    configured_usernames,
    normalize_lotto_manual,
    normalize_pension_manual,
    normalize_prefs,
    resolve_alias,
)
from .dh_http import LoginGuard, credential_fingerprint, ssl_context as dh_ssl_context
from .dh_lottery_client import DhLotteryClient, DhLotteryError, DhLotteryLoginError
from .dh_lotto_645 import DhLotto645, DhLotto645SelMode, uncertain_order_message
from .dh_mobile_api import DhMobileApiClient
from .dashboard_sensors import build_account_sensors, build_public_sensors
from .features import (
    DEFAULT_SETTINGS,
    LEDGER_FILE,
    SETTINGS_FILE,
    Ledger,
    RingLogHandler,
    normalize_settings,
    now_kst,
    validate_ledger_entries,
)
from .pension_worker import PensionWorkerError, call_pension_worker_purchase
from .purchase_guard import (
    DAILY_PENSION_LIMIT,
    INTER_ACCOUNT_COOLDOWN_SECONDS,
    MAX_ACCOUNTS,
    WEEKLY_LOTTO_LIMIT,
    DailyPensionPurchaseTracker,
    InterAccountPurchaseGuard,
    PurchaseCooldownError,
    PurchaseGuardError,
    calculate_weekly_bought_count,
    clamp_update_interval,
    compute_poll_delay,
    enforce_account_limit,
    mask_username,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
PREFS_FILE = "prefs.json"
LOGIN_GUARD_FILE = "login_guard.json"
CALENDAR_TOKEN_FILE = "calendar_token.json"
# Double-purchase locks and today's pension counts, keyed by account alias
# (never by username) so they survive restarts and reloads.
PURCHASE_SAFETY_FILE = "purchase_safety.json"
UNLOCK_HINT = " 구매내역을 확인한 뒤 대시보드에서 재로그인하면 잠금이 풀립니다."


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return default


class KrLotteryCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates DH Lottery public results, account balances/history, ledger, and safe purchases."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        merged = {**entry.data, **entry.options}
        base_interval = clamp_update_interval(
            int(merged.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
            min_interval=MIN_SCAN_INTERVAL,
        )
        initial_delay = compute_poll_delay(base_interval)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=initial_delay),
        )
        self.entry = entry
        self.base_interval = base_interval
        self.data_dir = Path(hass.config.path(DATA_SUBDIR)).resolve()
        self.enable_lotto_purchase = bool(merged.get(CONF_ENABLE_LOTTO_PURCHASE, False))
        self.admin_only = bool(merged.get(CONF_ADMIN_ONLY, False))
        self.enable_pension_purchase = bool(merged.get(CONF_ENABLE_PENSION_PURCHASE, False))
        self.pension_worker_url = str(merged.get(CONF_PENSION_WORKER_URL, "") or "").strip()
        self.pension_worker_token = str(merged.get(CONF_PENSION_WORKER_TOKEN, "") or "").strip()

        raw_accounts = merged.get(CONF_ACCOUNTS) or []
        limited, _dropped = enforce_account_limit(raw_accounts, MAX_ACCOUNTS)
        self.usernames = configured_usernames(limited, MAX_ACCOUNTS)
        self.aliases = account_aliases(self.usernames)

        self.csrf_token = secrets.token_urlsafe(32)
        self.inter_account_guard = InterAccountPurchaseGuard(INTER_ACCOUNT_COOLDOWN_SECONDS)
        self.pension_tracker = DailyPensionPurchaseTracker(DAILY_PENSION_LIMIT)
        self.uncertain_lock: dict[str, str] = {}
        self._last_relogin: dict[str, float] = {}
        self._last_manual_refresh: float = 0.0
        self._store_lock = asyncio.Lock()

        # Clients initialized asynchronously in async_init_runtime (after warming SSL context off-loop)
        self.accounts: dict[str, dict[str, Any]] = {}
        self._public_client: DhLotteryClient | None = None
        self._public_lotto: DhLotto645 | None = None
        self._mobile_api = DhMobileApiClient()

        self._alias_filter = AliasLogFilter(self.aliases)
        self._ring_handler = RingLogHandler(capacity=200)
        self._ring_handler.addFilter(self._alias_filter)
        _LOGGER.addFilter(self._alias_filter)
        _LOGGER.addHandler(self._ring_handler)

        self._raw_accounts_map = {
            a["username"]: a["password"]
            for a in limited
            if isinstance(a, dict) and a.get("username") and a.get("password")
        }

        self.prefs: dict[str, Any] = normalize_prefs({})
        self.settings: dict[str, Any] = normalize_settings({})
        self.ledger: list[dict[str, Any]] = []
        self.calendar_token: str = ""

    async def async_init_runtime(self) -> None:
        """Warm SSL context and load persisted state files off-loop, then build clients."""
        await self.hass.async_add_executor_job(dh_ssl_context)
        self._public_client = DhLotteryClient("", "")
        self._public_lotto = DhLotto645(self._public_client)
        await self.hass.async_add_executor_job(self._load_state_sync)
        saved_guards = await self.hass.async_add_executor_job(
            _read_json, self.data_dir / LOGIN_GUARD_FILE, {}
        )
        safety = await self.hass.async_add_executor_job(
            _read_json, self.data_dir / PURCHASE_SAFETY_FILE, {}
        )
        self._restore_purchase_safety(safety if isinstance(safety, dict) else {})
        for u in self.usernames:
            pw = self._raw_accounts_map.get(u, "")
            aid, label = self.aliases[u]
            client = DhLotteryClient(u, pw)
            fp = credential_fingerprint(u, pw)

            def _make_saver(alias_id: str):
                def _save(state_dict: dict[str, Any]) -> None:
                    self.hass.async_create_task(self._save_guard_state(alias_id, state_dict))
                return _save

            client.login_guard = LoginGuard(
                fp,
                state=saved_guards.get(aid) if isinstance(saved_guards, dict) else None,
                on_change=_make_saver(aid),
            )
            self.accounts[u] = {
                "alias_id": aid,
                "label": label,
                "client": client,
                "lotto": DhLotto645(client),
                "deposit": 0,
                "purchase_available": 0,
                "weekly_bought": 0,
                "last_result": "대기 중",
                "last_error": "없음",
                "history": [],
                "pension_history": [],
                "logged_in": False,
                "sensors": {},
            }

    def _load_state_sync(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.prefs = normalize_prefs(_read_json(self.data_dir / PREFS_FILE, {}))
        self.settings = normalize_settings(_read_json(self.data_dir / SETTINGS_FILE, DEFAULT_SETTINGS))
        raw_ledger = _read_json(self.data_dir / LEDGER_FILE, [])
        self.ledger = raw_ledger if isinstance(raw_ledger, list) else []
        cal = _read_json(self.data_dir / CALENDAR_TOKEN_FILE, {})
        tok = cal.get("token") if isinstance(cal, dict) else ""
        if not tok:
            tok = secrets.token_urlsafe(24)
            _atomic_write_json(self.data_dir / CALENDAR_TOKEN_FILE, {"token": tok})
        self.calendar_token = tok

    def _restore_purchase_safety(self, safety: dict[str, Any]) -> None:
        by_alias = {aid: u for u, (aid, _label) in self.aliases.items()}
        locks = safety.get("uncertain")
        if isinstance(locks, dict):
            for aid, msg in locks.items():
                username = by_alias.get(aid)
                if username and isinstance(msg, str) and msg:
                    self.uncertain_lock[username] = msg
        pension = safety.get("pension")
        if isinstance(pension, dict):
            day = str(pension.get("date") or "")
            counts = pension.get("counts")
            if day == self.pension_tracker.today().isoformat() and isinstance(counts, dict):
                for aid, count in counts.items():
                    username = by_alias.get(aid)
                    if username:
                        self.pension_tracker.restore(
                            username, self.pension_tracker.today(), count
                        )

    async def _save_purchase_safety(self) -> None:
        payload = {
            "uncertain": {
                self.aliases[u][0]: msg
                for u, msg in self.uncertain_lock.items()
                if u in self.aliases
            },
            "pension": {
                "date": self.pension_tracker.today().isoformat(),
                "counts": {
                    self.aliases[u][0]: n
                    for u, n in self.pension_tracker.today_counts().items()
                    if u in self.aliases
                },
            },
        }
        async with self._store_lock:
            try:
                await self.hass.async_add_executor_job(
                    _atomic_write_json, self.data_dir / PURCHASE_SAFETY_FILE, payload
                )
            except OSError as exc:
                # Keep the in-memory lock; never turn a finished purchase into an error.
                _LOGGER.error("Could not save purchase safety state: %s", type(exc).__name__)

    async def _save_guard_state(self, alias_id: str, state: dict[str, Any]) -> None:
        async with self._store_lock:
            def _write() -> None:
                cur = _read_json(self.data_dir / LOGIN_GUARD_FILE, {})
                if not isinstance(cur, dict):
                    cur = {}
                cur[alias_id] = state
                _atomic_write_json(self.data_dir / LOGIN_GUARD_FILE, cur)

            await self.hass.async_add_executor_job(_write)

    async def async_save_prefs(self, raw: dict[str, Any]) -> dict[str, Any]:
        async with self._store_lock:
            self.prefs = normalize_prefs({**self.prefs, **(raw or {})})
            await self.hass.async_add_executor_job(
                _atomic_write_json, self.data_dir / PREFS_FILE, self.prefs
            )
            return self.prefs

    async def async_save_settings(self, raw: dict[str, Any]) -> dict[str, Any]:
        async with self._store_lock:
            self.settings = normalize_settings(raw)
            await self.hass.async_add_executor_job(
                _atomic_write_json, self.data_dir / SETTINGS_FILE, self.settings
            )
            return self.settings

    async def async_rotate_calendar_token(self) -> str:
        async with self._store_lock:
            self.calendar_token = secrets.token_urlsafe(24)
            await self.hass.async_add_executor_job(
                _atomic_write_json,
                self.data_dir / CALENDAR_TOKEN_FILE,
                {"token": self.calendar_token},
            )
            return self.calendar_token

    async def async_import_ledger(self, incoming: list[dict[str, Any]]) -> int:
        async with self._store_lock:
            valid = validate_ledger_entries(incoming)
            led = Ledger(self.ledger)
            added = led.merge(valid, now_kst())
            self.ledger = led.entries
            await self.hass.async_add_executor_job(
                _atomic_write_json, self.data_dir / LEDGER_FILE, self.ledger
            )
            return int(added)

    async def async_close(self) -> None:
        _LOGGER.removeFilter(self._alias_filter)
        _LOGGER.removeHandler(self._ring_handler)
        if self._public_client is not None:
            await self._public_client.close()
        await self._mobile_api.close()
        for acc in self.accounts.values():
            await acc["client"].close()

    async def _fetch_public_winning(self) -> tuple[dict[str, Any], dict[str, Any]]:
        lotto_win: dict[str, Any] = {}
        pension_win: dict[str, Any] = {}
        try:
            w = await self._public_lotto.async_get_round_info()
            lotto_win = {
                "round_no": w.round_no,
                "numbers": list(w.numbers),
                "bonus_num": w.bonus_num,
                "draw_date": w.draw_date,
            }
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Could not fetch latest Lotto 6/45 winning numbers: %s", type(exc).__name__)

        try:
            pw = await self._mobile_api.async_get_pension_latest_draw()
            if isinstance(pw, dict):
                pension_win = pw
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Could not fetch latest Pension 720+ winning numbers: %s", type(exc).__name__)

        return lotto_win, pension_win

    async def _collect_dashboard_sensors(
        self, acc: dict[str, Any], bal: Any, latest_round: int, pension_round: int
    ) -> dict[str, Any]:
        """Fetch purchase details the dashboard shows; each part fails on its own."""
        client: DhLotteryClient = acc["client"]
        lotto: DhLotto645 = acc["lotto"]
        kwargs: dict[str, Any] = {
            "balance": bal,
            "weekly_bought": acc["weekly_bought"],
            "weekly_limit": WEEKLY_LOTTO_LIMIT,
        }
        try:
            if not latest_round:
                latest_round = await lotto.async_get_latest_round_no()
            kwargs["latest_round"] = latest_round
            kwargs["history"] = await lotto.async_get_buy_history_this_week()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Account %s lotto history error: %s", acc["label"], type(exc).__name__)
        try:
            prev_round, prev_hist = await lotto.async_get_prev_drawn_round_and_history()
            kwargs["prev_round"] = prev_round
            kwargs["prev_history"] = prev_hist
            if prev_round:
                kwargs["prev_winning"] = await lotto.async_get_round_info(prev_round)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Account %s previous round error: %s", acc["label"], type(exc).__name__)
        try:
            kwargs["pension_items"] = await client.async_get_buy_list("LP72", days=14)
            kwargs["pension_latest_round"] = pension_round
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Account %s pension history error: %s", acc["label"], type(exc).__name__)
        return build_account_sensors(**kwargs)

    async def _refresh_account(
        self, username: str, latest_round: int = 0, pension_round: int = 0
    ) -> None:
        acc = self.accounts[username]
        client: DhLotteryClient = acc["client"]
        try:
            if not client.logged_in:
                await client.async_login()
            acc["logged_in"] = client.logged_in
            ir.async_delete_issue(self.hass, DOMAIN, f"{ISSUE_AUTH_LOCKED}_{acc['alias_id']}")

            bal = await client.async_get_balance()
            acc["deposit"] = int(bal.deposit)
            acc["purchase_available"] = int(bal.purchase_available)

            raw_hist = await client.async_get_buy_list("LO40", days=7)
            acc["weekly_bought"] = calculate_weekly_bought_count(raw_hist)
            acc["history"] = raw_hist[:20] if isinstance(raw_hist, list) else []
            acc["last_error"] = "없음"
            acc["last_result"] = f"예치금 {acc['deposit']:,}원"
            acc["sensors"] = await self._collect_dashboard_sensors(
                acc, bal, latest_round, pension_round
            )
        except DhLotteryLoginError as exc:
            acc["logged_in"] = False
            acc["last_error"] = str(exc)
            acc["sensors"] = {
                **acc.get("sensors", {}),
                **build_account_sensors(
                    weekly_bought=acc["weekly_bought"],
                    sync_status="동기화 실패 (로그인 오류)",
                    login_error=str(exc)[:180],
                ),
            }
            if client.login_guard.locked:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    f"{ISSUE_AUTH_LOCKED}_{acc['alias_id']}",
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="auth_locked",
                    translation_placeholders={"account": acc["label"]},
                )
                self.entry.async_start_reauth(self.hass)
        except Exception as exc:  # noqa: BLE001
            acc["last_error"] = str(exc)[:180]
            _LOGGER.warning("Account %s refresh error: %s", acc["label"], type(exc).__name__)
            acc["sensors"] = {
                **acc.get("sensors", {}),
                **build_account_sensors(
                    weekly_bought=acc["weekly_bought"],
                    sync_status="동기화 실패 (API 오류)",
                ),
            }

    async def _async_update_data(self) -> dict[str, Any]:
        # Re-randomize next poll jitter (base_interval + 0..120s)
        self.update_interval = timedelta(seconds=compute_poll_delay(self.base_interval))

        lotto_win, pension_win = await self._fetch_public_winning()
        for idx, username in enumerate(self.usernames):
            if idx > 0:
                await asyncio.sleep(2.0)
            await self._refresh_account(
                username,
                int(lotto_win.get("round_no") or 0),
                int(pension_win.get("round_no") or 0),
            )

        public_sensors = build_public_sensors(lotto_win, pension_win)
        accounts_view: dict[str, dict[str, Any]] = {}
        for u, acc in self.accounts.items():
            aid = acc["alias_id"]
            accounts_view[aid] = {
                "id": aid,
                "label": self.settings.get("account_names", {}).get(aid) or acc["label"],
                "default_label": acc["label"],
                "logged_in": acc["logged_in"],
                "deposit": acc["deposit"],
                "purchase_available": acc["purchase_available"],
                "weekly_lotto_bought": acc["weekly_bought"],
                "weekly_lotto_remaining": max(0, WEEKLY_LOTTO_LIMIT - acc["weekly_bought"]),
                "daily_pension_bought": self.pension_tracker.get_today_count(u),
                "daily_pension_remaining": max(
                    0, DAILY_PENSION_LIMIT - self.pension_tracker.get_today_count(u)
                ),
                "uncertain_locked": bool(self.uncertain_lock.get(u)),
                "last_result": acc["last_result"],
                "last_error": acc["last_error"],
                "history": acc["history"],
                "sensors": {**public_sensors, **acc.get("sensors", {})},
            }

        return {
            "version": APP_VERSION,
            "updated_at": datetime.now(KST).isoformat(timespec="seconds"),
            "lotto_winning": lotto_win,
            "pension_winning": pension_win,
            "accounts": accounts_view,
            "capabilities": {
                "lotto_purchase": self.enable_lotto_purchase,
                "pension_purchase": self.enable_pension_purchase and bool(self.pension_worker_url),
                "pension_worker_configured": bool(self.pension_worker_url),
                "public_mode": len(self.usernames) == 0,
            },
        }

    async def async_safe_manual_refresh(self) -> bool:
        now = time.monotonic()
        if now - self._last_manual_refresh < MANUAL_REFRESH_COOLDOWN_SECONDS:
            return False
        self._last_manual_refresh = now
        await self.async_request_refresh()
        return True

    async def async_relogin_account(self, alias_id: str) -> tuple[bool, str]:
        username = resolve_alias(self.usernames, alias_id)
        if not username or username not in self.accounts:
            return False, "존재하지 않는 계정입니다."
        now = time.monotonic()
        last = self._last_relogin.get(username, 0.0)
        if now - last < RELOGIN_COOLDOWN_SECONDS:
            rem = int(RELOGIN_COOLDOWN_SECONDS - (now - last)) + 1
            return False, f"재로그인 쿨다운 중입니다. {rem}초 후 다시 시도하세요."
        self._last_relogin[username] = now
        acc = self.accounts[username]
        # Re-login is the documented "I checked the purchase history" action,
        # so it is the only way to clear a double-purchase lock.
        if self.uncertain_lock.pop(username, None) is not None:
            await self._save_purchase_safety()
        try:
            await acc["client"].async_login(manual=True)
            await self._refresh_account(username)
            await self.async_request_refresh()
            return True, f"{acc['label']} 재로그인 완료"
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:200]

    async def async_purchase(
        self,
        alias_id: str,
        action: str,
        *,
        numbers: str | None = None,
        group: Any = None,
        digits: Any = None,
    ) -> tuple[str, str]:
        """Execute a guarded purchase (Lotto 6/45 native, Pension 720+ via optional worker)."""
        username = resolve_alias(self.usernames, alias_id)
        if not username or username not in self.accounts:
            raise DashboardInputError("존재하지 않는 계정입니다.")

        if self.uncertain_lock.get(username):
            return "error", self.uncertain_lock[username]

        is_lotto = action.startswith("lotto_")
        is_pension = action.startswith("pension_")
        if not (is_lotto or is_pension):
            raise DashboardInputError(f"지원하지 않는 작업입니다: {action}")

        if is_lotto and not self.enable_lotto_purchase:
            return "error", "로또 구매 기능이 통합 설정에서 비활성화되어 있습니다."
        if is_pension and not (self.enable_pension_purchase and self.pension_worker_url):
            return (
                "error",
                "연금복권720+ 구매는 이 통합에서 지원하지 않습니다(구매 사이트가 실제 브라우저를 요구). "
                "LotTo 애드온이나 동행복권 앱·사이트에서 구매해 주세요.",
            )

        acc = self.accounts[username]
        try:
            self.inter_account_guard.acquire(username)
        except PurchaseCooldownError as exc:
            return "error", str(exc)

        record_cd = False
        try:
            if is_lotto:
                lotto: DhLotto645 = acc["lotto"]
                if action == "lotto_auto_1":
                    slots = [DhLotto645.Slot(mode=DhLotto645SelMode.AUTO)]
                elif action == "lotto_auto_5":
                    slots = [DhLotto645.Slot(mode=DhLotto645SelMode.AUTO) for _ in range(5)]
                elif action == "lotto_manual":
                    norm = normalize_lotto_manual(numbers)
                    parts = norm.split(",")
                    manual_nums = [int(p) for p in parts if p != "auto"]
                    mode = (
                        DhLotto645SelMode.AUTO
                        if not manual_nums
                        else DhLotto645SelMode.MANUAL
                        if len(manual_nums) == 6
                        else DhLotto645SelMode.SEMI_AUTO
                    )
                    slots = [DhLotto645.Slot(mode=mode, numbers=manual_nums)]
                else:
                    raise DashboardInputError("알 수 없는 로또 작업입니다.")

                record_cd = True
                try:
                    buy_data = await lotto.async_buy(slots)
                    acc["last_result"] = f"로또 {buy_data.round_no}회 {len(buy_data.games)}게임 구매 완료"
                    acc["last_error"] = "없음"
                    await self._refresh_account(username)
                    await self.async_request_refresh()
                    return "success", acc["last_result"]
                except PurchaseGuardError as exc:
                    return "error", str(exc)
                except DhLotteryError as exc:
                    msg = str(exc)
                    if getattr(exc, "uncertain", False) or "결과를 확인하지 못했습니다" in msg:
                        lock_msg = uncertain_order_message(exc) + UNLOCK_HINT
                        self.uncertain_lock[username] = lock_msg
                        await self._save_purchase_safety()
                        acc["last_error"] = lock_msg
                        return "error", lock_msg
                    acc["last_error"] = msg[:200]
                    return "error", msg[:200]

            # Pension 720+ via optional Companion Worker
            count = 1 if action in ("pension_auto_1", "pension_manual") else 5
            self.pension_tracker.check_allowed(username, count)
            g_val, d_val = None, None
            if action == "pension_manual":
                gd = normalize_pension_manual(group, digits)
                g_str, d_val = gd.split(",")
                g_val = int(g_str)

            record_cd = True
            res = await call_pension_worker_purchase(
                self.pension_worker_url,
                self.pension_worker_token,
                account_alias=alias_id,
                action=action,
                group=g_val,
                digits=d_val,
            )
            self.pension_tracker.record_purchase(username, count)
            await self._save_purchase_safety()
            msg = str(res.get("message") or f"연금복권 {count}매 구매 요청 완료")
            acc["last_result"] = msg
            acc["last_error"] = "없음"
            await self.async_request_refresh()
            return "success", msg
        except PensionWorkerError as exc:
            if not exc.uncertain:
                return "error", str(exc)
            # The worker may have bought the tickets: count them toward today's
            # limit and lock the account until the user checks the history.
            self.pension_tracker.record_purchase(username, count)
            lock_msg = (
                "⚠️ 연금복권 구매 요청은 보냈지만 결과를 확인하지 못했습니다. "
                f"구매가 됐을 수 있습니다. ({str(exc)[:120]})" + UNLOCK_HINT
            )
            self.uncertain_lock[username] = lock_msg
            acc["last_error"] = lock_msg
            await self._save_purchase_safety()
            return "error", lock_msg
        except (PurchaseGuardError, DashboardInputError) as exc:
            return "error", str(exc)
        finally:
            self.inter_account_guard.release(username, record_cooldown=record_cd)
