"""The dashboard page reads account.sensors[...] (add-on schema); make sure we fill it."""
import importlib.util
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "kr_lottery_kit"


def _load(name):
    pkg = "custom_components.kr_lottery_kit"
    for p in ("custom_components", pkg):
        if p not in sys.modules:
            m = types.ModuleType(p)
            m.__path__ = [str(ROOT if p == pkg else ROOT.parent)]
            sys.modules[p] = m
    full = f"{pkg}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass
class Game:
    slot: str
    mode: str
    numbers: list


@dataclass
class Purchase:
    round_no: int
    game_details: list = field(default_factory=list)


@dataclass
class Balance:
    deposit: int = 12000
    purchase_available: int = 11000


@dataclass
class Win:
    round_no: int
    numbers: list
    bonus_num: int


def test_account_sensors_cover_dashboard_ids() -> None:
    ds = _load("dashboard_sensors")
    cur = Purchase(1201, [{"game": Game("A", "자동", [1, 2, 3, 4, 5, 6]), "rank": 0, "drawed": False}])
    prev = Purchase(1200, [{"game": Game("A", "수동", [7, 8, 9, 10, 11, 12]), "rank": 5, "drawed": True}])
    s = ds.build_account_sensors(
        balance=Balance(), weekly_bought=1, latest_round=1200, history=[cur, prev],
        prev_round=1200, prev_history=[prev], prev_winning=Win(1200, [7, 8, 9, 20, 21, 22], 30),
        pension_items=[],
    )
    assert s["lotto45_balance"]["state"] == 12000
    assert s["lotto45_balance"]["attributes"]["purchase_available"] == 11000
    assert s["lotto45_game_1"]["attributes"]["numbers"] == [1, 2, 3, 4, 5, 6]
    assert s["lotto45_game_1_result"]["state"] == "미추첨"
    assert s["lotto45_game_2"]["state"] == "구매 내역 없음"
    assert s["lotto45_prev_round"]["state"] == 1200
    assert s["lotto45_prev_game_1_result"]["state"] == "5등 당첨"
    assert s["lotto45_prev_game_1_result"]["attributes"]["winning_numbers"] == [7, 8, 9, 20, 21, 22]
    assert s["lotto45_weekly_purchase_count"]["state"] == 1
    assert "pension720_this_round" in s and "pension720_last_round" in s
    assert s["lotto45_last_update"]["ts"] > 0


def test_public_sensors() -> None:
    ds = _load("dashboard_sensors")
    s = ds.build_public_sensors(
        {"round_no": 1200, "numbers": [1, 2, 3, 4, 5, 6], "bonus_num": 7},
        {"round_no": 290, "group": 3, "number": "123456", "bonus": "654321", "winning_number_display": "3조 123456"},
    )
    assert s["lotto645_winning_numbers"]["attributes"]["round"] == 1200
    assert s["pension720_winning_number"]["attributes"]["number"] == "123456"
