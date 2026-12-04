"""Double-purchase safety: worker uncertainty, persisted locks, reauth precedence."""
from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

ROOT = Path(__file__).resolve().parent.parent
CC = ROOT / "custom_components" / "kr_lottery_kit"


def _load_mod(name: str):
    pkg = "kr_lottery_kit_testpkg"
    if pkg not in sys.modules:
        stub = types.ModuleType(pkg)
        stub.__path__ = [str(CC)]
        sys.modules[pkg] = stub
    full = f"{pkg}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, CC / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeResp:
    def __init__(self, status: int, body):
        self.status = status
        self._body = body

    async def json(self, content_type=None):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeSession:
    def __init__(self, outcome):
        self._outcome = outcome

    def post(self, *args, **kwargs):
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


async def _call(monkeypatch, outcome):
    pw = _load_mod("pension_worker")
    monkeypatch.setattr(pw.aiohttp, "ClientSession", lambda **kw: _FakeSession(outcome))
    return await pw.call_pension_worker_purchase(
        "https://worker.example.com", "", account_alias="Account_1", action="pension_auto_1"
    ), pw


@pytest.mark.asyncio
async def test_pension_worker_marks_post_send_failures_uncertain(monkeypatch) -> None:
    pw = _load_mod("pension_worker")

    res, _ = await _call(monkeypatch, _FakeResp(200, {"message": "ok"}))
    assert res == {"message": "ok"}

    # Worker answered with an error: nothing was bought, safe to retry.
    with pytest.raises(pw.PensionWorkerError) as err:
        await _call(monkeypatch, _FakeResp(500, {"detail": "sold out"}))
    assert not err.value.uncertain

    # Never connected: nothing was sent.
    conn_err = aiohttp.ClientConnectorError(MagicMock(), OSError("refused"))
    with pytest.raises(pw.PensionWorkerError) as err:
        await _call(monkeypatch, conn_err)
    assert not err.value.uncertain

    # Timed out after sending: the purchase may have gone through.
    with pytest.raises(pw.PensionWorkerError) as err:
        await _call(monkeypatch, TimeoutError())
    assert err.value.uncertain

    # 2xx but unreadable body: accepted, outcome unknown.
    with pytest.raises(pw.PensionWorkerError) as err:
        await _call(monkeypatch, _FakeResp(200, ValueError("bad json")))
    assert err.value.uncertain


def test_daily_pension_tracker_restore_only_today() -> None:
    pg = _load_mod("purchase_guard")
    today = date(2026, 12, 5)
    tracker = pg.DailyPensionPurchaseTracker(5, date_fn=lambda: today)
    tracker.restore("u1", today, 3)
    tracker.restore("u2", date(2026, 12, 4), 5)  # yesterday: ignored
    tracker.restore("u3", today, "junk")  # invalid: ignored
    assert tracker.today_counts() == {"u1": 3}
    with pytest.raises(pg.PurchaseGuardError):
        tracker.check_allowed("u1", 3)
    tracker.check_allowed("u1", 2)


def _bare_coordinator(tmp_path: Path):
    pytest.importorskip("homeassistant")
    coord_mod = _load_mod("coordinator")
    pg = _load_mod("purchase_guard")
    coord = coord_mod.KrLotteryCoordinator.__new__(coord_mod.KrLotteryCoordinator)
    coord.aliases = {"alice": ("Account_1", "계정 1"), "bob": ("Account_2", "계정 2")}
    coord.uncertain_lock = {}
    coord.pension_tracker = pg.DailyPensionPurchaseTracker(5)
    coord.data_dir = tmp_path
    coord._store_lock = __import__("asyncio").Lock()
    hass = MagicMock()

    async def _run(func, *args):
        return func(*args)

    hass.async_add_executor_job = _run
    coord.hass = hass
    return coord_mod, coord


@pytest.mark.asyncio
async def test_purchase_safety_survives_restart_and_stores_no_usernames(tmp_path: Path) -> None:
    coord_mod, coord = _bare_coordinator(tmp_path)
    coord.uncertain_lock["alice"] = "locked"
    coord.pension_tracker.record_purchase("bob", 2)
    await coord._save_purchase_safety()

    raw = (tmp_path / coord_mod.PURCHASE_SAFETY_FILE).read_text(encoding="utf-8")
    assert "alice" not in raw and "bob" not in raw

    # Simulate a restart: fresh coordinator state, restored from disk.
    _, fresh = _bare_coordinator(tmp_path)
    fresh._restore_purchase_safety(
        coord_mod._read_json(tmp_path / coord_mod.PURCHASE_SAFETY_FILE, {})
    )
    assert fresh.uncertain_lock == {"alice": "locked"}
    assert fresh.pension_tracker.get_today_count("bob") == 2


@pytest.mark.asyncio
async def test_reauth_drops_stale_accounts_from_options() -> None:
    pytest.importorskip("homeassistant")
    cf = _load_mod("config_flow")
    const = _load_mod("const")
    entry = MagicMock()
    entry.data = {const.CONF_ACCOUNTS: [{"username": "alice", "password": "old"}]}
    entry.options = {
        const.CONF_ACCOUNTS: [{"username": "alice", "password": "old"}],
        "scan_interval": 3600,
    }
    flow = cf.KrLotteryConfigFlow() if hasattr(cf, "KrLotteryConfigFlow") else next(
        v for v in vars(cf).values()
        if isinstance(v, type) and v.__name__.endswith("ConfigFlow") and v.__module__ == cf.__name__
    )()
    flow.hass = MagicMock()
    flow._get_reauth_entry = lambda: entry
    flow.async_update_reload_and_abort = MagicMock(return_value={"type": "abort"})

    await flow.async_step_reauth_confirm(
        {"account_1_username": "alice", "account_1_password": "new"}
    )

    flow.hass.config_entries.async_update_entry.assert_called_once()
    new_options = flow.hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert const.CONF_ACCOUNTS not in new_options
    assert new_options["scan_interval"] == 3600
    data = flow.async_update_reload_and_abort.call_args.kwargs["data"]
    assert data[const.CONF_ACCOUNTS][0]["password"] == "new"
