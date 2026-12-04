import datetime
import time
import json
import logging

import aiohttp

from . import dh_http as H
from dataclasses import dataclass, field
from enum import StrEnum
from typing import List, Dict, Optional


from .dh_lottery_client import DhLotteryClient, DhLotteryError
from .purchase_guard import (
    WEEKLY_LOTTO_LIMIT,
    PurchaseGuardError,
    calculate_weekly_bought_count,
    validate_weekly_lotto_purchase,
)

_LOGGER = logging.getLogger(__name__)


def _rank_drawed_to_result(rank: int, drawed: bool) -> str:
    """lotto645TicketDetail game_dtl[].rank + drawed → 결과 텍스트."""
    if not drawed:
        return "미추첨"
    if rank == 1:
        return "1등 당첨"
    if rank == 2:
        return "2등 당첨"
    if rank == 3:
        return "3등 당첨"
    if rank == 4:
        return "4등 당첨"
    if rank == 5:
        return "5등 당첨"
    return "낙첨"


class DhLotto645Error(DhLotteryError):
    """DH Lotto 645 exception class."""


def uncertain_order_message(ex) -> str:
    """주문을 보낸 뒤 결과를 확인하지 못했을 때의 안내(같은 주문을 다시 보내지 않는다)."""
    return (
        "⚠️ 로또 구매 요청은 보냈지만 결과를 확인하지 못했습니다(응답 지연·형식 오류). 구매가 됐을 수 있으니 "
        f"동행복권 구매내역을 먼저 확인한 뒤 다시 시도하세요. (원인: {str(ex)[:120]})"
    )


class DhLotto645SelMode(StrEnum):
    """Lottery purchase mode enumeration."""

    AUTO = "auto"
    MANUAL = "manual"
    SEMI_AUTO = "semi_auto"

    @staticmethod
    def value_of(value: str) -> "DhLotto645SelMode":
        """Convert value to lottery purchase mode."""
        if value == "1":
            return DhLotto645SelMode.MANUAL
        if value == "2":
            return DhLotto645SelMode.SEMI_AUTO
        if value == "3":
            return DhLotto645SelMode.AUTO
        raise ValueError(f"Invalid value: {value}")

    def to_value(self) -> str:
        """Convert lottery purchase mode to value."""
        if self == DhLotto645SelMode.AUTO:
            return "0"
        if self == DhLotto645SelMode.MANUAL:
            return "1"
        if self == DhLotto645SelMode.SEMI_AUTO:
            return "2"
        raise ValueError(f"Invalid value: {self}")

    @staticmethod
    def value_of_text(text: str) -> "DhLotto645SelMode":
        """Convert text to lottery purchase mode."""
        # Korean text mappings
        if "반자동" in text or "semi" in text.lower():
            return DhLotto645SelMode.SEMI_AUTO
        if "자동" in text or "auto" in text.lower():
            return DhLotto645SelMode.AUTO
        if "수동" in text or "manual" in text.lower():
            return DhLotto645SelMode.MANUAL
        raise ValueError(f"Invalid text: {text}")

    def __str__(self):
        """Convert lottery purchase mode to Korean string."""
        if self == DhLotto645SelMode.AUTO:
            return "자동"
        if self == DhLotto645SelMode.MANUAL:
            return "수동"
        if self == DhLotto645SelMode.SEMI_AUTO:
            return "반자동"
        raise ValueError(f"Invalid value: {self}")


class DhLotto645:
    """DH Lottery Lotto 6/45 purchase class."""

    @dataclass
    class WinningData:
        """Lottery winning information data class."""

        round_no: int
        numbers: List[int]
        bonus_num: int
        draw_date: str

    @dataclass
    class Slot:
        """Lottery slot information data class."""

        mode: DhLotto645SelMode = DhLotto645SelMode.AUTO
        numbers: List[int] = field(default_factory=lambda: [])

    @dataclass(order=True)
    class Game:
        """Lottery game information data class."""

        slot: str
        mode: DhLotto645SelMode = DhLotto645SelMode.AUTO
        numbers: List[int] = field(default_factory=lambda: [])

    @dataclass
    class BuyData:
        """Lottery purchase result data class."""

        round_no: int
        barcode: str
        issue_dt: str
        games: List["DhLotto645.Game"] = field(default_factory=lambda: [])

        def to_dict(self) -> Dict:
            """Convert data to dictionary format."""
            return {
                "round_no": self.round_no,
                "barcode": self.barcode,
                "issue_dt": self.issue_dt,
                "games": [game.__dict__ for game in self.games],
            }

    @dataclass
    class BuyHistoryData:
        """Lottery purchase history data class."""

        round_no: int
        barcode: str
        result: str
        game_details: List[dict] = field(default_factory=lambda: [])  # [{"game": Game, "rank": int, "drawed": bool}]

        @property
        def games(self) -> List["DhLotto645.Game"]:
            return [gd["game"] for gd in self.game_details]

    LATEST_TTL = 600.0
    _latest_shared = None   # (시각, WinningData) — 최신 회차, 모든 계정 공용

    def __init__(self, client: DhLotteryClient):
        """Initialize DhLotto645 class."""
        self.client = client
        self._round_cache: dict = {}
        self._receipt_cache: dict = {}   # (주문번호, 바코드) → 추첨 끝난 영수증

    async def async_get_round_info(self, round_no: Optional[int] = None) -> WinningData:
        """Get specific round lottery information. 추첨이 끝난 회차는 바뀌지 않으므로 기억해 두고 다시 묻지 않는다.
        최신 회차(round_no 없음)는 모든 계정이 같으므로 10분 동안 함께 쓴다."""
        if round_no and round_no in self._round_cache:
            return self._round_cache[round_no]
        if not round_no:
            hit = DhLotto645._latest_shared
            if hit and time.monotonic() - hit[0] < DhLotto645.LATEST_TTL:
                return hit[1]
        params = {
            "_": int(datetime.datetime.now().timestamp() * 1000),
        }
        if round_no:
            params["srchLtEpsd"] = round_no
        data = await self.client.async_get('lt645/selectPstLt645Info.do', params)
        items = data.get('list', [])

        if not items or len(items) == 0:
            raise DhLotto645Error(f"회차 정보를 가져오지 못했습니다(회차: {round_no or '최신'}). 잠시 후 자동으로 다시 시도합니다.")
        item = items[0]

        data = DhLotto645.WinningData(
            round_no=item.get('ltEpsd'),
            numbers=[
                item.get("tm1WnNo"),
                item.get("tm2WnNo"),
                item.get("tm3WnNo"),
                item.get("tm4WnNo"),
                item.get("tm5WnNo"),
                item.get("tm6WnNo"),
            ],
            bonus_num=item.get("bnsWnNo"),
            draw_date=item.get("ltRflYmd"),
        )
        if round_no and data.round_no == round_no and all(data.numbers):
            if len(self._round_cache) > 60:
                self._round_cache.pop(min(self._round_cache))
            self._round_cache[round_no] = data
        if not round_no and all(data.numbers):
            DhLotto645._latest_shared = (time.monotonic(), data)
        return data

    async def async_get_weekly_purchase_count(self) -> int:
        """이번 주 미추첨 구매 수량 반환 (주간 한도 확인용)."""
        _items = await self.client.async_get_buy_list('LO40')
        return calculate_weekly_bought_count(_items)

    async def async_get_latest_round_no(self) -> int:
        """Get latest lottery round number."""
        latest_round = await self.async_get_round_info()
        return latest_round.round_no

    async def async_buy(self, items: List[Slot], max_games: Optional[int] = None) -> BuyData:
        """
        Purchase lottery tickets.
        example: {"loginYn":"Y","result":{"oltInetUserId":"006094875","issueTime":"17:55:27","issueDay":"2024/05/28",
        "resultCode":"100","barCode4":"63917","barCode5":"56431","barCode6":"42167","barCode1":"59865","barCode2":"36399",
        "resultMsg":"SUCCESS","barCode3":"04155","buyRound":"1122","arrGameChoiceNum":["A|09|12|30|33|35|433"],
        "weekDay":"","payLimitDate":null,"drawDate":null,"nBuyAmount":1000}}
        """

        _LOGGER.debug(f"Buy Lotto, items: {items}")

        def deduplicate_numbers(_items: List["DhLotto645.Slot"]) -> None:
            """Remove duplicates from purchase numbers."""
            for _item in _items:
                _item.numbers = list(set(_item.numbers))

        async def _verify_and_get_buy_count(_items: List["DhLotto645.Slot"]) -> int:
            """Verify if purchase is possible and return purchasable count."""

            def _check_buy_time() -> None:
                """Check if purchase time is valid."""
                # 컨테이너 시간대와 상관없이 한국 시간으로 판단(토요일은 20:00 부터 판매 마감)
                _now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
                if _now.hour < 6:
                    raise DhLotto645Error(
                        "지금은 로또 구매 불가 시간입니다(매일 00:00~06:00). 06:00 이후에 다시 시도하세요."
                    )
                if _now.weekday() == 5 and _now.hour >= 20:
                    raise DhLotto645Error(
                        "토요일 로또 판매는 20:00에 마감됐습니다. 일요일 06:00부터 다음 회차를 살 수 있습니다."
                    )

            def _check_item_count() -> None:
                """Check purchase information item count."""
                if len(_items) == 0:
                    raise DhLotto645Error("구매할 번호가 없습니다. 번호를 입력하거나 자동 구매를 고르세요.")
                if len(_items) > WEEKLY_LOTTO_LIMIT:
                    raise DhLotto645Error(f"한 번에 최대 {WEEKLY_LOTTO_LIMIT}게임까지 살 수 있습니다.")
                for _idx, _item in enumerate(_items):
                    if (
                        _item.mode == DhLotto645SelMode.MANUAL
                        and len(_item.numbers) > 6
                    ):
                        raise DhLotto645Error(
                            f"{_idx + 1}번째 게임: 번호는 6개까지만 고를 수 있습니다."
                        )

            async def _async_check_weekly_limit() -> int:
                """Check weekly purchase limit (1계정당 주간 최대 5게임)."""
                _history_items = await self.client.async_get_buy_list('LO40')
                return calculate_weekly_bought_count(_history_items)

            async def _async_check_balance() -> None:
                """Check if balance is sufficient."""
                if _buy_count * 1000 > _balance.purchase_available:
                    raise DhLotto645Error(
                        f"예치금이 부족합니다(구매 가능 {int(_balance.purchase_available):,}원, 필요 {_buy_count * 1000:,}원). "
                        "동행복권 사이트에서 예치금을 충전한 뒤 다시 시도하세요."
                    )
                _LOGGER.debug(
                    f"Buy count: {_buy_count}, deposit: {_buy_count * 1000}/{_balance.purchase_available}"
                )

            _check_buy_time()
            _check_item_count()
            _this_week_buy_count = await _async_check_weekly_limit()
            try:
                _buy_count = validate_weekly_lotto_purchase(
                    already_bought=_this_week_buy_count,
                    requested_games=len(items),
                    max_weekly=WEEKLY_LOTTO_LIMIT,
                )
            except PurchaseGuardError as guard_err:
                raise DhLotto645Error(str(guard_err)) from guard_err
            _LOGGER.debug(f"Allowed buy count: {_buy_count} (weekly bought: {_this_week_buy_count}/{WEEKLY_LOTTO_LIMIT})")

            _balance = await self.client.async_get_balance()
            if max_games is not None:
                _buy_count = min(_buy_count, max_games)  # 수동 1게임 등 최대 장수 제한
            await _async_check_balance()
            return _buy_count

        async def get_user_ready_socket() -> str:
            """Get user ready socket."""
            _resp = await self.client.session.post(
                url="https://ol.dhlottery.co.kr/olotto/game/egovUserReadySocket.json",
                headers=H.PURCHASE_HEADERS,
            )
            return json.loads(await _resp.text())["ready_ip"]

        def make_param(tickets: List["DhLotto645.Slot"]) -> str:
            """Create lottery purchase information."""
            return json.dumps(
                [
                    {
                        "genType": t.mode.to_value(),
                        "arrGameChoiceNum": (
                            None
                            if t.mode == DhLotto645SelMode.AUTO
                            else ",".join(map(str, sorted(t.numbers)))
                        ),
                        "alpabet": "ABCDE"[i],
                    }
                    for i, t in enumerate(tickets)
                ]
            )

        def parse_result(result: Dict) -> DhLotto645.BuyData:
            """Parse purchase result.
            example: ["A|01|02|04|27|39|443", "B|11|23|25|27|28|452"]
            """
            return DhLotto645.BuyData(
                round_no=int(result["buyRound"]),
                issue_dt=f'{result["issueDay"]} {result["weekDay"]} {result["issueTime"]}',
                barcode=f'{result["barCode1"]} {result["barCode2"]} {result["barCode3"]} '
                f'{result["barCode4"]} {result["barCode5"]} {result["barCode6"]}',
                games=[
                    DhLotto645.Game(
                        slot=_item[0],
                        mode=DhLotto645SelMode.value_of(_item[-1]),
                        numbers=[int(x) for x in _item[2:-1].split("|")],
                    )
                    for _item in result["arrGameChoiceNum"]
                ],
            )

        try:
            _LOGGER.info(f"[PURCHASE] Before deduplicate - items: {[(item.mode, item.numbers) for item in items]}")
            deduplicate_numbers(items)
            _LOGGER.info(f"[PURCHASE] After deduplicate - items: {[(item.mode, item.numbers) for item in items]}")
            # 간소화 페이지(mainMode=Y) 대비: 구매 전 정상 페이지 세션 확보
            await self.client._async_ensure_main_mode_normal()
            buy_count = await _verify_and_get_buy_count(items)
            buy_items = items[:buy_count]
            live_round = str(await self.async_get_latest_round_no() + 1)

            # 이중 결제 방지: 주문(execBuy.do)이 서버에 닿았을 수 있는 실패(응답 지연·응답 해석 실패)는
            # 절대 다시 보내지 않는다. 다시 시도하는 건 '주문을 보내기 전' 단계와 '연결 자체가 안 된' 경우뿐.
            for attempt in range(2):
                try:
                    direct = (await get_user_ready_socket())
                    param = make_param(buy_items)
                except Exception as ex:  # 주문 전 준비 단계 → 재시도 안전
                    if attempt == 0:
                        _LOGGER.warning(f"[PURCHASE] 주문 준비 실패: {ex}. mainMode=N 확인 후 한 번 더 시도")
                        await self.client._async_ensure_main_mode_normal()
                        continue
                    raise DhLotto645Error(f"구매 준비 중 동행복권 연결이 원활하지 않아 주문을 보내지 않았습니다(결제 없음). 잠시 후 다시 시도하세요. (원인: {str(ex)[:120]})") from ex
                _LOGGER.info(f"[PURCHASE] Sending to server - param: {param}")
                _LOGGER.info(f"[PURCHASE] buy_items before param: {[(item.mode, item.numbers) for item in buy_items]}")
                try:
                    resp = await self.client.session.post(
                        url="https://ol.dhlottery.co.kr/olotto/game/execBuy.do",
                        headers=H.PURCHASE_HEADERS,
                        data={
                            "round": live_round,
                            "direct": direct,
                            "nBuyAmount": str(1000 * len(buy_items)),
                            "param": param,
                            "gameCnt": len(buy_items),
                            "saleMdaDcd": "10",
                        },
                        timeout=10,
                    )
                except aiohttp.ClientConnectorError as ex:  # 서버에 연결조차 못 함 → 주문 안 감, 재시도 안전
                    if attempt == 0:
                        _LOGGER.warning(f"[PURCHASE] 주문 서버 연결 실패: {ex}. 한 번 더 시도")
                        await self.client._async_ensure_main_mode_normal()
                        continue
                    raise DhLotto645Error(f"동행복권 구매 서버에 연결하지 못해 주문을 보내지 않았습니다(결제 없음). 잠시 후 다시 시도하세요. (원인: {str(ex)[:120]})") from ex
                except Exception as ex:  # 보냈는데 응답을 못 받음 → 구매됐을 수 있음, 재시도 금지
                    raise DhLotto645Error(uncertain_order_message(ex)) from ex
                try:
                    response = await resp.json(content_type=None)
                except Exception as ex:  # 응답을 못 읽음 → 구매됐을 수 있음, 재시도 금지
                    raise DhLotto645Error(uncertain_order_message(ex)) from ex
                if not isinstance(response, dict):
                    raise DhLotto645Error(uncertain_order_message("unexpected response"))
                if response.get("result", {}).get("resultCode") != "100":
                    raise DhLotto645Error(
                        f"동행복권이 구매를 거절했습니다(결제 없음): {response.get('result', {}).get('resultMsg') or '사유 미상'}"
                    )
                return parse_result(response["result"])
            raise DhLotto645Error("구매를 마치지 못했습니다(결제 없음). 잠시 후 다시 시도하세요.")
        except DhLotteryError:
            raise
        except Exception as ex:
            raise DhLotto645Error(
                f"로또 구매 중 오류가 났습니다. 동행복권 구매내역을 확인한 뒤 다시 시도하세요. (원인: {str(ex)[:120]})"
            ) from ex

    async def _async_get_receipt(self, order_no: str, barcode: str) -> List[dict]:
        """구매 1건의 게임별 번호·등수(lotto645TicketDetail). 추첨이 끝난 영수증은 바뀌지 않으므로 기억해 두고
        다시 묻지 않는다(매시간 지난 회차 영수증을 다시 가져오지 않게)."""
        key = (str(order_no), str(barcode))
        if key in self._receipt_cache:
            return [dict(d) for d in self._receipt_cache[key]]
        end_date = datetime.datetime.now()
        start_date = end_date - datetime.timedelta(days=7)
        _resp = await self.client.async_get_with_login('mypage/lotto645TicketDetail.do',
            params={
                "ntslOrdrNo": order_no, "barcd": barcode,
                "srchStrDt": start_date.strftime("%Y%m%d"), "srchEndDt": end_date.strftime("%Y%m%d"),
                "_": int(datetime.datetime.now().timestamp() * 1000),
            },
        )
        ticket = _resp.get("ticket")
        game_dtl = ticket.get("game_dtl") if ticket else []
        drawed = ticket.get("drawed", False) if ticket else False
        details = [
            {"game": DhLotto645.Game(
                slot=g.get("idx"),
                mode=DhLotto645SelMode.value_of(str(g.get("type", 3))),
                numbers=g.get("num", []),
            ), "rank": g.get("rank", 0), "drawed": drawed}
            for g in game_dtl or []
        ]
        if drawed and details:
            if len(self._receipt_cache) >= 60:
                self._receipt_cache.pop(next(iter(self._receipt_cache)))
            self._receipt_cache[key] = [dict(d) for d in details]
        return details

    async def async_get_buy_history_this_week(self) -> list[BuyHistoryData]:
        """Query purchase history for the last week. game_dtl[].rank 사용."""

        try:
            results = await self.client.async_get_buy_list("LO40")
            items: List[DhLotto645.BuyHistoryData] = []
            for result in results:
                order_no = result.get("ntslOrdrNo")
                barcode = result.get("gmInfo")
                game_details = await self._async_get_receipt(order_no, barcode)
                items.append(
                    DhLotto645.BuyHistoryData(
                        round_no=result.get("ltEpsd"),
                        barcode=barcode,
                        result=result.get("ltWnResult"),
                        game_details=game_details,
                    )
                )
                if sum(len(item.game_details) for item in items) >= 5:
                    break
            return items
        except Exception as ex:
            raise DhLotteryError(
                "[ERROR] Failed to query recent purchase history."
            ) from ex

    async def async_get_buy_history_for_round(self, round_no: int) -> list[BuyHistoryData]:
        """특정 회차 구매 내역 조회. game_dtl[].rank 사용."""

        try:
            results = await self.client.async_get_buy_list("LO40")
            items: List[DhLotto645.BuyHistoryData] = []
            for result in results:
                if result.get("ltEpsd") != round_no:
                    continue
                order_no = result.get("ntslOrdrNo")
                barcode = result.get("gmInfo")
                game_details = await self._async_get_receipt(order_no, barcode)
                items.append(
                    DhLotto645.BuyHistoryData(
                        round_no=result.get("ltEpsd"),
                        barcode=barcode,
                        result=result.get("ltWnResult"),
                        game_details=game_details,
                    )
                )
                if sum(len(item.game_details) for item in items) >= 5:
                    break
            return items
        except Exception as ex:
            raise DhLotteryError(
                f"[ERROR] Failed to query purchase history for round {round_no}: {ex}"
            ) from ex

    async def async_get_prev_drawn_round_and_history(self) -> tuple[int, list[BuyHistoryData]]:
        """
        이전 회차 = 추첨 완료된(ltWnResult != '미추첨') 건 중 가장 최근 회차.
        결과는 lotto645TicketDetail game_dtl[].rank 사용.
        """
        results = await self.client.async_get_buy_list("LO40")
        drawn_items = [r for r in results if r.get("ltWnResult") and r.get("ltWnResult") != "미추첨"]
        if not drawn_items:
            return 0, []
        prev_round_no = max(r.get("ltEpsd", 0) for r in drawn_items)
        items: List[DhLotto645.BuyHistoryData] = []
        for result in results:
            if result.get("ltEpsd") != prev_round_no:
                continue
            order_no = result.get("ntslOrdrNo")
            barcode = result.get("gmInfo")
            game_details = await self._async_get_receipt(order_no, barcode)
            items.append(
                DhLotto645.BuyHistoryData(
                    round_no=result.get("ltEpsd"),
                    barcode=barcode,
                    result=result.get("ltWnResult"),
                    game_details=game_details,
                )
            )
            if sum(len(item.game_details) for item in items) >= 5:
                break
        return prev_round_no, items
