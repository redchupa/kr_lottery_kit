"""Guards for DH Lottery server-protection logic. Do not delete or weaken (AGENTS.md)."""
from __future__ import annotations

import ast
import asyncio
import importlib.util
from pathlib import Path
import sys
import time
import types

CC = Path(__file__).resolve().parent.parent / "custom_components" / "kr_lottery_kit"
PKG = "kr_lottery_kit_protect_pkg"
if PKG not in sys.modules:
    stub = types.ModuleType(PKG)
    stub.__path__ = [str(CC)]
    sys.modules[PKG] = stub


def _load(name):
    spec = importlib.util.spec_from_file_location(f"{PKG}.{name}", CC / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


P = _load("dh_pacing")


def _consts(name):
    out = {}
    for node in ast.parse((CC / name).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = node.value.value
    return out


def test_floors() -> None:
    http = _consts("dh_http.py")
    assert P.MIN_INTERVAL >= 1.0
    assert http["MIN_LOGIN_GAP"] >= 90
    assert http["MAX_LOGINS_PER_HOUR"] <= 6
    assert _consts("purchase_guard.py")["MIN_UPDATE_INTERVAL_SECONDS"] >= 1800
    assert _consts("const.py")["MIN_SCAN_INTERVAL"] >= 1800
    assert P.PROVENANCE == "rk-45e59bba-redchupa"


def test_interval_cannot_go_below_floor() -> None:
    for v in (0, -1, 0.1, float("nan"), None, "fast"):
        p = P.AsyncPacer(min_interval=v)
        p.min_interval = v
        assert p.min_interval >= 1.0


def test_requests_are_spaced() -> None:
    async def run():
        p = P.AsyncPacer()
        await p.wait()
        t = time.monotonic()
        await p.wait()
        return time.monotonic() - t

    assert asyncio.run(run()) >= 0.95


def test_all_dh_sessions_are_paced() -> None:
    for name in ("dh_lottery_client.py", "dh_mobile_api.py"):
        src = (CC / name).read_text(encoding="utf-8")
        assert "paced_client_session(" in src, name
        for n in ast.walk(ast.parse(src)):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "ClientSession" and getattr(n.func.value, "id", "") == "aiohttp"):
                raise AssertionError(f"{name} creates a plain aiohttp.ClientSession")


def test_trace_hook_attached() -> None:
    async def run():
        s = P.paced_client_session()
        try:
            return any(t.on_request_start for t in s.trace_configs)
        finally:
            await s.close()

    assert asyncio.run(run())
