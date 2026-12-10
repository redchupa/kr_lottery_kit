"""Build the per-account ``sensors`` map the LotTo dashboard page reads.

The sidebar page is shared with the LotTo add-on, which reads every value from
``account.sensors[<id>] = {"state", "attributes", "ts"}``. The integration keeps
its data in plain fields, so without this map the page showed no deposit,
purchases or winning numbers even when the account was logged in.
"""
from __future__ import annotations

import time
from typing import Any

from .dh_lotto_645 import _rank_drawed_to_result
from .dh_pension_history import build_round, group_rounds, select_rounds, summarize

SLOTS = 5
NO_HISTORY = "구매 내역 없음"


def _put(sensors: dict[str, Any], key: str, state: Any, attrs: dict[str, Any] | None = None) -> None:
    sensors[key] = {"state": state, "attributes": attrs or {}, "ts": time.time()}


def _collect_games(history: list[Any], round_no: int | None) -> list[dict[str, Any]]:
    """Flatten up to five games, optionally only those of one round."""
    games: list[dict[str, Any]] = []
    for purchase in history or []:
        if round_no is not None and purchase.round_no != round_no:
            continue
        for gd in purchase.game_details:
            games.append(
                {
                    "game": gd["game"],
                    "round_no": purchase.round_no,
                    "result": _rank_drawed_to_result(gd.get("rank", 0), gd.get("drawed", False)),
                }
            )
            if len(games) >= SLOTS:
                return games
    return games


def _game_sensors(
    sensors: dict[str, Any],
    prefix: str,
    games: list[dict[str, Any]],
    winning: Any = None,
    default_result: str = "미추첨",
) -> None:
    win_numbers = list(getattr(winning, "numbers", []) or [])
    win_bonus = int(getattr(winning, "bonus_num", 0) or 0)
    for i in range(1, SLOTS + 1):
        if i <= len(games):
            info = games[i - 1]
            game = info["game"]
            result = info["result"] or default_result
            numbers = list(game.numbers)
            _put(sensors, f"{prefix}{i}", ", ".join(map(str, numbers)), {
                "slot": game.slot,
                "mode": str(game.mode),
                "numbers": numbers,
                "round_no": info["round_no"],
                "result": result,
            })
            _put(sensors, f"{prefix}{i}_result", result, {
                "round_no": info["round_no"],
                "my_numbers": numbers,
                "winning_numbers": win_numbers if winning and winning.round_no == info["round_no"] else [],
                "bonus_number": win_bonus if winning and winning.round_no == info["round_no"] else 0,
                "result": result,
            })
        else:
            _put(sensors, f"{prefix}{i}", NO_HISTORY, {
                "slot": "-", "mode": "-", "numbers": [], "round_no": 0, "result": "-",
            })
            _put(sensors, f"{prefix}{i}_result", NO_HISTORY, {
                "round_no": 0, "my_numbers": [], "winning_numbers": [], "bonus_number": 0,
                "result": NO_HISTORY,
            })


def build_public_sensors(lotto_win: dict[str, Any], pension_win: dict[str, Any]) -> dict[str, Any]:
    """Winning-number sensors shared by every account tab."""
    sensors: dict[str, Any] = {}
    if lotto_win.get("numbers"):
        numbers = list(lotto_win["numbers"])
        bonus = lotto_win.get("bonus_num")
        round_no = lotto_win.get("round_no")
        _put(sensors, "lotto645_winning_numbers", f"Round {round_no}: {', '.join(map(str, numbers))} + {bonus}", {
            "numbers": numbers, "bonus": bonus, "round": round_no,
        })
    if pension_win.get("number"):
        _put(sensors, "pension720_winning_number", pension_win.get("winning_number_display"), {
            "group": pension_win.get("group"),
            "number": pension_win.get("number"),
            "bonus": pension_win.get("bonus"),
            "rank_winners": {str(k): v for k, v in (pension_win.get("rank_winners") or {}).items()},
            "bonus_winners": pension_win.get("bonus_winners"),
            "round": pension_win.get("round_no"),
        })
    return sensors


def build_account_sensors(
    *,
    balance: Any = None,
    weekly_bought: int = 0,
    weekly_limit: int = 5,
    latest_round: int = 0,
    history: list[Any] | None = None,
    prev_round: int = 0,
    prev_history: list[Any] | None = None,
    prev_winning: Any = None,
    pension_items: list[dict[str, Any]] | None = None,
    pension_latest_round: int = 0,
    sync_status: str = "정상 동기화 완료",
    login_error: str = "없음",
) -> dict[str, Any]:
    """Account sensors in the add-on's shape (only the ids the page reads)."""
    sensors: dict[str, Any] = {}
    if balance is not None:
        _put(sensors, "lotto45_balance", int(balance.deposit), {
            "purchase_available": int(balance.purchase_available),
            "reservation_purchase": int(getattr(balance, "reservation_purchase", 0) or 0),
            "withdrawal_request": int(getattr(balance, "withdrawal_request", 0) or 0),
            "this_month_accumulated": int(getattr(balance, "this_month_accumulated_purchase", 0) or 0),
            "unit_of_measurement": "KRW",
        })

    if history is not None:
        current_round = latest_round + 1 if latest_round else None
        _game_sensors(sensors, "lotto45_game_", _collect_games(history, current_round))

    if prev_history is not None:
        _put(sensors, "lotto45_prev_round", prev_round, {})
        _game_sensors(
            sensors, "lotto45_prev_game_", _collect_games(prev_history, prev_round or None),
            winning=prev_winning, default_result="낙첨",
        )

    _put(sensors, "lotto45_weekly_purchase_count", weekly_bought, {
        "weekly_limit": weekly_limit,
        "remaining": max(0, weekly_limit - weekly_bought),
    })

    if pension_items is not None:
        rounds = group_rounds(pension_items)
        this_round, last_round = select_rounds(rounds, pension_latest_round)
        g_this, _, _ = build_round(rounds.get(this_round, []))
        _put(sensors, "pension720_this_round", len(g_this), {"round_no": this_round, "games": g_this})
        g_last, wc_last, tw_last = build_round(rounds.get(last_round, []))
        _put(sensors, "pension720_last_round", len(g_last), {
            "round_no": last_round,
            "games": g_last,
            "win_count": wc_last,
            "total_win_amount": tw_last,
            "result_summary": summarize(last_round, g_last, wc_last, tw_last),
        })

    _put(sensors, "lotto45_last_update", time.strftime("%Y-%m-%dT%H:%M:%S"), {})
    _put(sensors, "lotto45_sync_status", sync_status, {})
    _put(sensors, "lotto45_login_error", login_error, {})
    return sensors
