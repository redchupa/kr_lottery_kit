"""Buttons report failures to the UI; setup cleans up after a failed refresh."""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
CC = ROOT / "custom_components" / "kr_lottery_kit"


def _load_pkg_module(mod_name: str):
    pkg = "kr_lottery_kit_btnpkg"
    if pkg not in sys.modules:
        stub = types.ModuleType(pkg)
        stub.__path__ = [str(CC)]
        sys.modules[pkg] = stub
    full = f"{pkg}.{mod_name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, CC / f"{mod_name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


def test_cleanup_registered_before_first_refresh() -> None:
    tree = ast.parse((CC / "__init__.py").read_text(encoding="utf-8"))
    setup = next(
        n for n in tree.body
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "async_setup_entry"
    )
    src = ast.unparse(setup)
    assert src.index("entry.async_on_unload(coordinator.async_close)") < src.index(
        "async_config_entry_first_refresh"
    )
    unload = next(
        n for n in tree.body
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "async_unload_entry"
    )
    assert "async_close" not in ast.unparse(unload)  # not closed twice


@pytest.mark.asyncio
async def test_purchase_button_raises_on_error() -> None:
    pytest.importorskip("homeassistant")
    from homeassistant.exceptions import HomeAssistantError

    button = _load_pkg_module("button")
    coord = MagicMock()
    coord.async_purchase = AsyncMock(return_value=("error", "잠금 상태입니다"))
    entry = MagicMock()
    entry.entry_id = "e1"
    btn = button.AccountBuyLottoAuto1Button(coord, entry, "acc1", "계정1")
    with pytest.raises(HomeAssistantError) as err:
        await btn.async_press()
    assert err.value.translation_key == "purchase_error"
    assert err.value.translation_placeholders["message"] == "잠금 상태입니다"

    coord.async_purchase = AsyncMock(return_value=("success", "ok"))
    await btn.async_press()  # no error on success


@pytest.mark.asyncio
async def test_refresh_button_raises_during_cooldown() -> None:
    pytest.importorskip("homeassistant")
    from homeassistant.exceptions import HomeAssistantError

    button = _load_pkg_module("button")
    coord = MagicMock()
    coord.async_safe_manual_refresh = AsyncMock(return_value=False)
    entry = MagicMock()
    entry.entry_id = "e1"
    btn = button.KrLotteryRefreshButton(coord, entry)
    with pytest.raises(HomeAssistantError) as err:
        await btn.async_press()
    assert err.value.translation_key == "refresh_cooldown"


def test_panel_assets_are_static_files() -> None:
    for rel in ("js/panel.js", "loader.html", "ha-bridge.js"):
        assert (CC / "frontend" / rel).is_file(), rel
    src = (CC / "panel.py").read_text(encoding="utf-8")
    assert "open(" not in src and "_REGISTERED_HASS_IDS" not in src


def test_admin_only_hides_read_views_from_non_admins() -> None:
    pytest.importorskip("homeassistant")
    views = _load_pkg_module("views")
    coord = MagicMock()
    admin = {"hass_user": MagicMock(is_admin=True)}
    member = {"hass_user": MagicMock(is_admin=False)}
    coord.admin_only = False
    assert views._can_view(member, coord)
    coord.admin_only = True
    assert not views._can_view(member, coord)
    assert views._can_view(admin, coord)


@pytest.mark.asyncio
async def test_diagnostics_returns_scrubbed_copy_text() -> None:
    pytest.importorskip("homeassistant")
    import json as _json

    views = _load_pkg_module("views")
    coord = MagicMock()
    coord.usernames = ["u1"]
    coord.enable_lotto_purchase = False
    coord.pension_worker_url = ""
    coord.admin_only = False
    coord._ring_handler.tail.return_value = ["Account_1 login from 203.0.113.45 ok"]
    hass = MagicMock()
    hass.data = {}
    views._get_coord = lambda _hass: coord
    request = MagicMock(**{"get.side_effect": lambda k, d=None: {"hass_user": MagicMock(is_admin=True)}.get(k, d)})
    request.app = {"hass": hass}
    resp = await views.LotteryDiagnosticsView().get(request)
    body = _json.loads(resp.text)
    assert "203.0.113.45" not in body["text"]
    assert "Account_1" in body["text"]
    assert body["text"].startswith("KR Lottery Kit ")
