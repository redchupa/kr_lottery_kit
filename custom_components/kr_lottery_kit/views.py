"""Authenticated Home Assistant HTTP views for KR Lottery Kit dashboard."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import secrets
from typing import Any

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from . import dashboard_page, insights
from .const import API_PREFIX, APP_VERSION, DOMAIN
from .coordinator import KrLotteryCoordinator
from .dashboard_api import (
    CSRF_HEADER,
    LOTTO_ACTIONS,
    PENSION_ACTIONS,
    DashboardInputError,
    csrf_ok,
)
from .features import (
    Ledger,
    ledger_to_csv,
    now_kst,
    number_stats,
    scrub_text,
    simulate_lotto_numbers,
)

# hass.data flag (outside hass.data[DOMAIN], whose keys are entry ids): views
# can only be registered once per Home Assistant run.
_VIEWS_KEY = f"{DOMAIN}_views_registered"
MAX_JSON_BODY = 256 * 1024


def _get_coord(hass: HomeAssistant) -> KrLotteryCoordinator | None:
    for val in hass.data.get(DOMAIN, {}).values():
        if isinstance(val, dict) and "coordinator" in val:
            return val["coordinator"]
    return None


def _can_view(request: web.Request, coord: KrLotteryCoordinator) -> bool:
    """With the admin-only option on, balances and history are hidden from non-admins."""
    return not coord.admin_only or _is_admin(request)


def _is_admin(request: web.Request) -> bool:
    user = request.get("hass_user")
    return bool(user and user.is_admin)


def _json_resp(payload: Any, status: int = 200) -> web.Response:
    # The shared LotTo page shows ``detail`` on errors and falls back to a bare
    # "HTTP 400" otherwise, so mirror ``message`` there.
    if status >= 400 and isinstance(payload, dict) and "detail" not in payload:
        msg = payload.get("message") or payload.get("error")
        if msg:
            payload = {**payload, "detail": str(msg)}
    return web.json_response(
        payload,
        status=status,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


async def _read_json(request: web.Request) -> Any:
    raw = await request.read()
    if len(raw) > MAX_JSON_BODY:
        raise DashboardInputError("요청 크기가 제한을 초과했습니다.")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise DashboardInputError("올바른 JSON 형식이 아닙니다.") from exc


class LotteryPageView(HomeAssistantView):
    """Renders the CSP-nonce protected LotTo dashboard HTML."""

    url = f"{API_PREFIX}/page"
    name = "api:kr_lottery_kit:page"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return web.Response(status=503, text="KR Lottery Kit not loaded")
        if not _can_view(request, coord):
            return web.Response(status=403)
        nonce = secrets.token_urlsafe(16)
        prefs_json = json.dumps(coord.prefs, ensure_ascii=False).replace("<", "\\u003c")
        theme = str(coord.prefs.get("theme") or "system")
        html = (
            dashboard_page.PAGE_TEMPLATE.replace("__NONCE__", nonce)
            .replace("__CSRF__", coord.csrf_token)
            .replace("__VERSION__", APP_VERSION)
            .replace("__THEME__", theme)
            .replace("__PREFS_JSON__", prefs_json)
        )
        # Inject ha-bridge.js before first <script> so api/* calls carry Bearer token
        bridge_tag = f'<script nonce="{nonce}" src="/api/kr_lottery_kit_panel/ha-bridge.js"></script>\n'
        html = html.replace("<title>LotTo</title>", f"<title>LotTo</title>\n{bridge_tag}", 1)
        return web.Response(
            text=html,
            content_type="text/html",
            charset="utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )


def _purchase_time_open() -> bool:
    """DH Lottery sales hours (KST): 06:00-24:00, Saturday until 20:00."""
    now = datetime.now(timezone.utc) + timedelta(hours=9)
    minutes = now.hour * 60 + now.minute
    if minutes < 360:
        return False
    return not (now.weekday() == 5 and minutes >= 1200)


class LotteryDashboardView(HomeAssistantView):
    url = f"{API_PREFIX}/dashboard"
    name = "api:kr_lottery_kit:dashboard"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        data = coord.data or {}
        guard = coord.inter_account_guard
        accounts = []
        for alias_id, acc in (data.get("accounts") or {}).items():
            username = next(
                (u for u, a in coord.accounts.items() if a.get("alias_id") == alias_id), ""
            )
            accounts.append(
                {
                    **acc,
                    # Fields the shared LotTo page expects (add-on schema).
                    "enabled": True,
                    "cooldown_remaining": round(guard.get_remaining_cooldown(username), 1)
                    if username
                    else 0,
                    "manual_numbers": "",
                    "pension_manual": "",
                    "last_action": None,
                    "sensors": acc.get("sensors") or {},
                }
            )
        actions = {
            key: {"label": label, "amount": amount}
            for key, (_, label, amount) in {**LOTTO_ACTIONS, **PENSION_ACTIONS}.items()
        }
        return _json_resp(
            {
                "version": APP_VERSION,
                "starting": coord.data is None,
                "lotto_enabled": True,
                "pension_enabled": True,
                # Pension 720+ needs a browser; only buyable through a configured worker.
                "pension_purchase": bool((data.get("capabilities") or {}).get("pension_purchase")),
                "purchase_available": _purchase_time_open(),
                "cooldown_seconds": int(guard.cooldown_seconds),
                "actions": actions,
                "updated_at": data.get("updated_at", ""),
                "lotto_winning": data.get("lotto_winning", {}),
                "pension_winning": data.get("pension_winning", {}),
                "accounts": accounts,
                "capabilities": data.get("capabilities", {}),
                "prefs": coord.prefs,
                "settings": coord.settings,
                "is_admin": _is_admin(request),
            }
        )


class LotteryPrefsView(HomeAssistantView):
    url = f"{API_PREFIX}/prefs"
    name = "api:kr_lottery_kit:prefs"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        return _json_resp(coord.prefs)

    async def put(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        if not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "invalid_csrf"}, 403)
        try:
            body = await _read_json(request)
            prefs = await coord.async_save_prefs(body if isinstance(body, dict) else {})
            return _json_resp(prefs)
        except DashboardInputError as exc:
            return _json_resp({"error": str(exc)}, 400)


class LotterySettingsView(HomeAssistantView):
    url = f"{API_PREFIX}/settings"
    name = "api:kr_lottery_kit:settings"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        return _json_resp(coord.settings)

    async def put(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        if not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "forbidden"}, 403)
        try:
            body = await _read_json(request)
            saved = await coord.async_save_settings(body if isinstance(body, dict) else {})
            return _json_resp(saved)
        except DashboardInputError as exc:
            return _json_resp({"error": str(exc)}, 400)


class LotteryPurchaseView(HomeAssistantView):
    url = f"{API_PREFIX}/purchase"
    name = "api:kr_lottery_kit:purchase"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        if not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"status": "error", "message": "관리자 인증 또는 CSRF 토큰이 유효하지 않습니다."}, 403)
        try:
            body = await _read_json(request)
            if not isinstance(body, dict):
                raise DashboardInputError("잘못된 요청 형식입니다.")
            status, msg = await coord.async_purchase(
                str(body.get("account") or ""),
                str(body.get("action") or ""),
                numbers=body.get("numbers"),
                group=body.get("group"),
                digits=body.get("digits"),
            )
            return _json_resp({"status": status, "message": msg}, 200 if status == "success" else 400)
        except DashboardInputError as exc:
            return _json_resp({"status": "error", "message": str(exc)}, 400)


class LotteryReloginView(HomeAssistantView):
    url = f"{API_PREFIX}/relogin"
    name = "api:kr_lottery_kit:relogin"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        if not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "forbidden"}, 403)
        try:
            body = await _read_json(request)
            alias = str((body or {}).get("account") or "")
            ok, msg = await coord.async_relogin_account(alias)
            return _json_resp({"ok": ok, "message": msg}, 200 if ok else 400)
        except DashboardInputError as exc:
            return _json_resp({"ok": False, "message": str(exc)}, 400)


class LotteryStatsView(HomeAssistantView):
    url = f"{API_PREFIX}/stats"
    name = "api:kr_lottery_kit:stats"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        acct = request.query.get("account") or ""
        led = Ledger(coord.ledger)
        return _json_resp(led.stats(now_kst(), acct=acct))


class LotteryLedgerExportView(HomeAssistantView):
    url = f"{API_PREFIX}/ledger/export"
    name = "api:kr_lottery_kit:ledger_export"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return web.Response(status=503)
        if not _can_view(request, coord):
            return web.Response(status=403)
        fmt = (request.query.get("format") or "json").lower()
        if fmt == "csv":
            csv_txt = ledger_to_csv(coord.ledger)
            return web.Response(
                text=csv_txt,
                content_type="text/csv",
                charset="utf-8",
                headers={"Content-Disposition": 'attachment; filename="lottery_ledger.csv"'},
            )
        return _json_resp({"entries": coord.ledger})


class LotteryLedgerImportView(HomeAssistantView):
    url = f"{API_PREFIX}/ledger/import"
    name = "api:kr_lottery_kit:ledger_import"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        if not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "forbidden"}, 403)
        try:
            body = await _read_json(request)
            entries = body.get("entries") if isinstance(body, dict) else body
            if not isinstance(entries, list):
                raise DashboardInputError("가져올 원장 항목 목록이 필요합니다.")
            added = await coord.async_import_ledger(entries)
            return _json_resp({"added": added, "total": len(coord.ledger)})
        except DashboardInputError as exc:
            return _json_resp({"error": str(exc)}, 400)


class LotterySimulateView(HomeAssistantView):
    url = f"{API_PREFIX}/simulate"
    name = "api:kr_lottery_kit:simulate"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        raw_nums = request.query.get("numbers", "")
        try:
            nums = [int(x.strip()) for x in raw_nums.split(",") if x.strip()]
            if len(nums) != 6 or any(n < 1 or n > 45 for n in nums) or len(set(nums)) != 6:
                return _json_resp({"error": "1~45 사이의 서로 다른 숫자 6개를 입력하세요."}, 400)
            rounds = await coord._mobile_api.async_get_round_history(count=100)
            return _json_resp(simulate_lotto_numbers(nums, rounds))
        except Exception as exc:  # noqa: BLE001
            return _json_resp({"error": str(exc)[:160]}, 400)


class LotteryNumberStatsView(HomeAssistantView):
    url = f"{API_PREFIX}/number-stats"
    name = "api:kr_lottery_kit:number_stats"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        try:
            rounds = await coord._mobile_api.async_get_round_history(count=100)
            return _json_resp(number_stats(rounds))
        except Exception as exc:  # noqa: BLE001
            return _json_resp({"error": str(exc)[:160]}, 502)


class LotteryInsightsView(HomeAssistantView):
    url = f"{API_PREFIX}/insights"
    name = "api:kr_lottery_kit:insights"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        now = now_kst()
        today = now.date()
        acct = request.query.get("account") or ""
        monthly_budget = int((coord.settings.get("budget") or {}).get("monthly") or 0)
        return _json_resp(
            {
                "luck": insights.luck_index(coord.ledger, today, acct=acct),
                "claims": insights.claims(coord.ledger, today, acct=acct),
                "budget": insights.budget_status(coord.ledger, [], acct, now, monthly_budget),
            }
        )


class LotteryNotifyServicesView(HomeAssistantView):
    url = f"{API_PREFIX}/notify/services"
    name = "api:kr_lottery_kit:notify_services"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        services = hass.services.async_services().get("notify", {})
        names = sorted(f"notify.{s}" for s in services if s.startswith("mobile_app_"))
        return _json_resp({"services": names})


class LotteryNotifyTestView(HomeAssistantView):
    url = f"{API_PREFIX}/notify-test"
    name = "api:kr_lottery_kit:notify_test"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        coord = _get_coord(hass)
        if not coord or not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "forbidden"}, 403)
        svc = (coord.settings.get("notify") or {}).get("service") or ""
        if not svc.startswith("notify."):
            return _json_resp({"error": "알림 서비스가 설정되지 않았습니다."}, 400)
        try:
            await hass.services.async_call(
                "notify",
                svc.split(".", 1)[1],
                {"title": "KR Lottery Kit", "message": "테스트 알림이 정상 도착했습니다."},
                blocking=True,
            )
            return _json_resp({"ok": True})
        except Exception as exc:  # noqa: BLE001
            return _json_resp({"error": str(exc)[:160]}, 502)


class LotteryCalendarFeedView(HomeAssistantView):
    url = f"{API_PREFIX}/calendar/feed"
    name = "api:kr_lottery_kit:calendar_feed"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _can_view(request, coord):
            return _json_resp({"error": "forbidden"}, 403)
        return _json_resp({"url": f"{API_PREFIX}/calendar.ics?token={coord.calendar_token}"})


class LotteryCalendarRotateView(HomeAssistantView):
    url = f"{API_PREFIX}/calendar/feed/rotate"
    name = "api:kr_lottery_kit:calendar_rotate"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord or not _is_admin(request) or not csrf_ok(coord.csrf_token, request.headers.get(CSRF_HEADER)):
            return _json_resp({"error": "forbidden"}, 403)
        tok = await coord.async_rotate_calendar_token()
        return _json_resp({"url": f"{API_PREFIX}/calendar.ics?token={tok}"})


class LotteryCalendarIcsView(HomeAssistantView):
    url = f"{API_PREFIX}/calendar.ics"
    name = "api:kr_lottery_kit:calendar_ics"
    requires_auth = False  # Validated via dedicated rotatable calendar feed token or HA user

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return web.Response(status=503)
        tok = request.query.get("token", "")
        if request.get("hass_user") is None and not csrf_ok(coord.calendar_token, tok):
            return web.Response(status=401)
        if request.get("hass_user") is not None and not _can_view(request, coord):
            return web.Response(status=403)
        now = now_kst()
        today = now.date()
        ics = insights.build_ics(
            today,
            datetime.now(timezone.utc),
            claim_list=insights.claims(coord.ledger, today),
        )
        return web.Response(
            text=ics,
            content_type="text/calendar",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )


class LotteryDiagnosticsView(HomeAssistantView):
    url = f"{API_PREFIX}/diagnostics"
    name = "api:kr_lottery_kit:diagnostics"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        coord = _get_coord(request.app["hass"])
        if not coord:
            return _json_resp({"error": "not_loaded"}, 503)
        if not _is_admin(request):
            return _json_resp({"error": "forbidden"}, 403)
        # Log lines already carry account aliases; scrub_text also hides
        # e-mails, IPs and tokens. The dashboard copies "text" to the clipboard.
        logs = [scrub_text(line) for line in coord._ring_handler.tail(80)]
        header = [
            f"KR Lottery Kit {APP_VERSION}",
            f"accounts: {len(coord.usernames)}",
            f"lotto purchase: {'on' if coord.enable_lotto_purchase else 'off'}",
            f"pension worker: {'set' if coord.pension_worker_url else 'not set'}",
            f"admin only: {'on' if coord.admin_only else 'off'}",
            "",
            "--- recent log ---",
        ]
        return _json_resp(
            {
                "version": APP_VERSION,
                "account_count": len(coord.usernames),
                "logs": logs,
                "text": "\n".join(header + (logs or ["(no log lines yet)"])),
            }
        )


def async_register_views(hass: HomeAssistant) -> None:
    if hass.data.get(_VIEWS_KEY):
        return
    for view_cls in (
        LotteryPageView,
        LotteryDashboardView,
        LotteryPrefsView,
        LotterySettingsView,
        LotteryPurchaseView,
        LotteryReloginView,
        LotteryStatsView,
        LotteryLedgerExportView,
        LotteryLedgerImportView,
        LotterySimulateView,
        LotteryNumberStatsView,
        LotteryInsightsView,
        LotteryNotifyServicesView,
        LotteryNotifyTestView,
        LotteryCalendarFeedView,
        LotteryCalendarRotateView,
        LotteryCalendarIcsView,
        LotteryDiagnosticsView,
    ):
        hass.http.register_view(view_cls())
    hass.data[_VIEWS_KEY] = True
