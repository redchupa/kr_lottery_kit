"""Unit, guardrail, security, Hassfest, and dashboard tests for KR Lottery Kit."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import py_compile
import sys
import types

from PIL import Image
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


def test_manifest_hassfest_order_and_zero_extra_reqs() -> None:
    manifest = json.loads((CC / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[0] == "domain"
    assert keys[1] == "name"
    assert keys[2:] == sorted(keys[2:])
    assert manifest["domain"] == "kr_lottery_kit"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []


def test_translations_10_languages_parity_and_no_html_tags() -> None:
    def flat_items(obj, prefix=""):
        out = {}
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                out.update(flat_items(v, p))
            else:
                out[p] = v
        return out

    strings = json.loads((CC / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((CC / "translations" / "en.json").read_text(encoding="utf-8"))
    assert strings == en
    expected = {"de", "en", "es", "fr", "it", "ja", "ko", "nl", "pt", "zh-Hans"}
    actual = {p.stem for p in (CC / "translations").glob("*.json")}
    assert actual == expected
    base = flat_items(strings)
    for lang in expected:
        data = json.loads((CC / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
        flat = flat_items(data)
        assert set(flat.keys()) == set(base.keys())
        for val in flat.values():
            assert "<" not in str(val) and ">" not in str(val)


def test_security_no_pii_and_no_sensitive_artifacts() -> None:
    for py in CC.glob("*.py"):
        py_compile.compile(str(py), doraise=True)

    cf = (CC / "config_flow.py").read_text(encoding="utf-8")
    assert "TextSelectorType.PASSWORD" in cf
    assert "async_step_reauth" in cf
    assert "async_step_reauth_confirm" in cf

    diag = (CC / "diagnostics.py").read_text(encoding="utf-8")
    assert "async_redact_data" in diag
    assert "CONF_ACCOUNTS" in diag

    # Ensure no .apk, .har, reverse-engineering docs, or private IPs were copied
    forbidden_ext = {".apk", ".har"}
    forbidden_str = ("192" + ".168.1.129", "192" + ".168.1.118", "ha.red" + "chupa.com")
    for p in ROOT.rglob("*"):
        if p.resolve() == Path(__file__).resolve() or ".git" in p.parts:
            continue
        if p.is_file():
            assert p.suffix.lower() not in forbidden_ext
            if p.suffix in {".py", ".json", ".md", ".js", ".html", ".yml"}:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for bad in forbidden_str:
                    assert bad not in txt, f"Forbidden token {bad!r} in {p}"


def test_brand_assets_rgba() -> None:
    icon = Image.open(CC / "brand" / "icon.png")
    icon2x = Image.open(CC / "brand" / "icon@2x.png")
    logo = Image.open(CC / "brand" / "logo.png")
    assert icon.mode == "RGBA" and icon.size == (256, 256)
    assert icon2x.mode == "RGBA" and icon2x.size == (512, 512)
    assert logo.mode == "RGBA" and logo.size[1] == 256


def test_all_purchase_guardrails() -> None:
    pg = _load_mod("purchase_guard")

    # 1. Account cap
    limited, dropped = pg.enforce_account_limit([{"u": i} for i in range(6)])
    assert len(limited) == 4 and dropped == 2

    # 2. Polling floor & jitter
    assert pg.clamp_update_interval(60) == 1800
    assert pg.compute_poll_delay(60, rand_fn=lambda a, b: 45.0) == 1845.0

    # 3. Weekly Lotto 5-game limit
    assert pg.validate_weekly_lotto_purchase(3, 5) == 2
    with pytest.raises(pg.PurchaseGuardError):
        pg.validate_weekly_lotto_purchase(5, 1)

    # 4. Daily Pension 5-ticket limit
    tracker = pg.DailyPensionPurchaseTracker(daily_limit=5)
    tracker.check_allowed("user1", 3)
    tracker.record_purchase("user1", 3)
    with pytest.raises(pg.PurchaseGuardError):
        tracker.check_allowed("user1", 3)

    # 5. Inter-account 20s cooldown & concurrency guard
    now = [100.0]
    guard = pg.InterAccountPurchaseGuard(cooldown_seconds=20.0, clock=lambda: now[0])
    guard.acquire("accA")
    with pytest.raises(pg.PurchaseCooldownError):
        guard.acquire("accB")
    guard.release("accA", record_cooldown=True)
    with pytest.raises(pg.PurchaseCooldownError):
        guard.acquire("accB")
    now[0] += 21.0
    guard.acquire("accB")
    guard.release("accB")


def test_dashboard_api_security_and_alias_scrubbing() -> None:
    da = _load_mod("dashboard_api")

    aliases = da.account_aliases(["mysecretuser1", "seconduser22"])
    assert aliases["mysecretuser1"] == ("account_1", "Account_1")
    flt = da.AliasLogFilter(aliases)
    assert "mysecretuser1" not in flt.scrub("Login failed for mysecretuser1")
    assert "Account_1" in flt.scrub("Login failed for mysecretuser1")

    assert da.csrf_ok("secret-tok", "secret-tok") is True
    assert da.csrf_ok("secret-tok", "wrong") is False
    assert da.csrf_ok("", "") is False

    assert da.normalize_lotto_manual("1, 7, 12, auto, auto, auto") == "1,7,12,auto,auto,auto"
    with pytest.raises(da.DashboardInputError):
        da.normalize_lotto_manual("1,1,2,3,4,5")

    assert da.normalize_pension_manual(3, "123456") == "3,123456"
    with pytest.raises(da.DashboardInputError):
        da.normalize_pension_manual(9, "123456")


def test_login_guard_and_pension_worker_url_validation() -> None:
    dh_http = _load_mod("dh_http")
    pw = _load_mod("pension_worker")

    t = [1000.0]
    lg = dh_http.LoginGuard("fp1234", clock=lambda: t[0])
    assert not lg.block_reason()
    lg.record_attempt()
    # Immediate second attempt blocked by 90s gap
    assert bool(lg.block_reason())

    assert pw.normalize_worker_url("https://worker.example.com/") == "https://worker.example.com"
    assert pw.normalize_worker_url("") == ""
    with pytest.raises(ValueError):
        pw.normalize_worker_url("ftp://bad.example.com")
    with pytest.raises(ValueError):
        pw.normalize_worker_url("https://user:pass@worker.example.com")


def test_ledger_and_insights_helpers() -> None:
    from datetime import datetime, timezone

    ins = _load_mod("insights")
    _load_mod("dashboard_api")
    feat = _load_mod("features")

    now = feat.now_kst()
    today = now.date()
    led = feat.Ledger([])
    st = led.stats(now, acct="")
    assert isinstance(st, dict)
    assert isinstance(ins.luck_index([], today), dict)
    assert isinstance(ins.claims([], today), list)
    assert isinstance(ins.budget_status([], [], "", now, 0), dict)
    ics = ins.build_ics(today, datetime.now(timezone.utc))
    assert "BEGIN:VCALENDAR" in ics
