import datetime
import logging
import asyncio
from dataclasses import dataclass
from typing import Any, Optional

import aiohttp

from . import dh_http as H
from .dh_pacing import paced_client_session  # server protection — do not remove (AGENTS.md)
from .dh_rsa import RSAKey

_LOGGER = logging.getLogger(__name__)

DH_LOTTERY_URL = "https://www.dhlottery.co.kr"
# mainMode=N: 정상 페이지 (API/구매 정상 동작), mainMode=Y: 간소화 페이지 (임시 운영, API 호환성 이슈)
DH_MAIN_PAGE_NORMAL = f"{DH_LOTTERY_URL}/main"
DH_MAIN_PARAMS_NORMAL = {"mainMode": "N"}

@dataclass
class DhLotteryBalanceData:
    deposit: int = 0  # 총 잔액
    purchase_available: int = 0  # 구매 가능 금액
    reservation_purchase: int = 0  # 예약 구매 금액
    withdrawal_request: int = 0  # 출금 신청 중 금액
    purchase_impossible: int = 0  # 구매 불가 금액
    this_month_accumulated_purchase: int = 0  # 이번 달 누적 구매 금액


class DhLotteryError(Exception):
    """DH Lottery 예외 클래스입니다."""

class DhAPIError(DhLotteryError):
    """DH API 예외 클래스입니다."""

class DhLotteryLoginError(DhLotteryError):
    """로그인 실패 시 발생하는 예외입니다."""


class DhLotteryClient:
    """동행복권 클라이언트 클래스입니다."""

    def __init__(self, username: str, password: str):
        """DhLotteryClient 클래스 초기화합니다."""
        self.username = username
        self._password = password
        self.session: Optional[aiohttp.ClientSession] = None
        self._rsa_key = RSAKey()
        self._lock = asyncio.Lock()
        self.logged_in = False
        # 로그인 시도 제한(계정 잠김·공격 오인 방지). main 이 저장된 상태를 넣어 재시작해도 유지한다.
        self.login_guard = H.LoginGuard(H.credential_fingerprint(username, password))
        self._create_session()

    def _create_session(self):
        """세션을 생성합니다."""
        if self.session and not self.session.closed:
            return

        # 인증서 검증을 켠다(가짜 서버에 아이디·비밀번호를 보내지 않도록). 공통 헤더는 브라우저 정보만 두고,
        # 요청 종류(페이지 이동·화면 안 데이터 요청·폼 제출)에 맞는 헤더는 요청마다 붙인다(dh_http).
        # paced_client_session spaces every DH Lottery request by >= 1 s (AGENTS.md).
        self.session = paced_client_session(
            connector=aiohttp.TCPConnector(ssl=H.ssl_context()),
            headers=H.browser_identity(),
            timeout=aiohttp.ClientTimeout(total=15, connect=10),
        )

    async def close(self):
        """세션을 종료합니다."""
        if self.session and not self.session.closed:
            await self.session.close()
            self.session = None
            self.logged_in = False

    @staticmethod
    async def handle_response_json(response: aiohttp.ClientResponse) -> dict[str, Any]:
        """응답을 JSON으로 파싱합니다."""
        try:
            result = await response.json()
        except Exception as ex:
            raise DhAPIError(f'[ERROR] Failed to parse API response: {ex}')

        if response.status != 200 or response.reason != 'OK':
            raise DhAPIError(f'[ERROR] API request failed: {response.status} {response.reason}')

        if 'data' not in result:
            raise DhLotteryError("[ERROR] API response has no 'data' field.")

        # Handle case where data is None
        data = result.get('data')
        return data if data is not None else {}

    async def async_get(self, path: str, params: dict) -> dict:
        """로그인이 필요 없는 페이지를 가져옵니다."""
        if not self.session or self.session.closed:
            self._create_session()

        try:
            async with self.session.get(
                url=f"{DH_LOTTERY_URL}/{path}",
                params=params,
                headers=H.xhr_headers(H.referer_for(path)),
            ) as resp:
                return await self.handle_response_json(resp)
        except DhLotteryError:
            raise
        except Exception as ex:
            raise DhLotteryError(
                f"[ERROR] page fetch failed: {ex}"
            ) from ex

    async def async_get_with_login(
        self,
        path: str,
        params: dict,
        retry: int = 2,
    ) -> dict[str, Any]:
        """Login 필요한 page 져옵니다. retry 시 세션 초기화 + 재로그인.

        주의: asyncio.Lock 은 reentrant 가 아니므로 재귀 호출 시 데드락 발생.
        한 번의 lock 획득 안에서 루프로 재시도한다.
        """
        async with self._lock:
            attempts = retry + 1
            last_err: Optional[DhLotteryError] = None
            for attempt in range(1, attempts + 1):
                try:
                    return await self.async_get(path, params)
                except DhAPIError as e:
                    # JSON 대신 HTML(로그인 화면)이 왔다 = 세션 만료. 이 경우에만 한 번 다시 로그인한다.
                    last_err = e
                    if attempt >= min(attempts, 2):
                        break
                    _LOGGER.info(f"Session looks expired ({e}). Re-login once and retry...")
                    await self.close()
                    self._create_session()
                    try:
                        await self.async_login()
                    except DhLotteryError as login_err:
                        raise DhLotteryLoginError(
                            f"[ERROR] Re-login failed during retry: {login_err}"
                        ) from login_err
                except DhLotteryError:
                    # 시간 초과·네트워크 오류: 로그인을 반복하지 않고 다음 주기에 다시 시도한다.
                    raise
                except Exception as ex:
                    raise DhLotteryError(
                        f"[ERROR] Login page fetch failed: {ex}"
                    ) from ex
            raise DhLotteryLoginError(
                f"[ERROR] Login API failed after retries: {last_err}"
            )

    async def async_login(self, manual: bool = False):
        """로그인을 수행합니다. manual=True 는 사용자가 직접 누른 재로그인(비밀번호 오류 잠금도 한 번 풀어 시도)."""
        reason = self.login_guard.block_reason(manual=manual)
        if reason:
            self.logged_in = False
            raise DhLotteryLoginError(reason)
        self.login_guard.record_attempt()
        _LOGGER.info("Starting login process...")

        if not self.session or self.session.closed:
            self._create_session()

        try:
            # 브라우저와 동일한 로그인 진입: 메인 → 로그인 화면 순서로 페이지를 연다
            # (통합 로그인 세션 확보, el 연금복권 서버 인증에 필요).
            for warm_url, warm_headers in (
                (f"{DH_LOTTERY_URL}/", H.nav_headers(None, user_click=False)),
                (f"{DH_LOTTERY_URL}/user.do?method=login", H.nav_headers(f"{DH_LOTTERY_URL}/")),
            ):
                try:
                    async with self.session.get(warm_url, headers=warm_headers) as _warm:
                        await _warm.read()
                except Exception as _ex:  # noqa: BLE001
                    _LOGGER.debug(f"Login warm-up {warm_url} failed (continuing): {_ex}")

            # RSA 키 획득
            await self._async_set_select_rsa_module()

            # Login POST 요청 (응답 body 를 끝까지 읽어 커넥션 풀에 반환)
            async with self.session.post(
                url=f"{DH_LOTTERY_URL}/login/securityLoginCheck.do",
                headers=H.form_post_headers(DH_LOTTERY_URL, f"{DH_LOTTERY_URL}/login"),
                data={
                    "userId": self._rsa_key.encrypt(self.username),
                    "userPswdEncn": self._rsa_key.encrypt(self._password),
                    "inpUserId": self.username,
                },
                allow_redirects=True,  # 리다이렉트 자동 처리
            ) as resp:
                final_url = str(resp.url)
                status = resp.status
                reason = resp.reason
                history_len = len(resp.history) if resp.history else 0
                response_text = await resp.text()  # body 소비 (커넥션 반환 보장)

            _LOGGER.info(f"Login final URL: {final_url}")
            _LOGGER.info(f"Status: {status} {reason}")
            if history_len:
                _LOGGER.info(f"Redirects: {history_len}")

            # 성공 조건:
            #  - loginSuccess.do 포함 또는 /mypage/ 로 리다이렉트: 정상 로그인
            #  - ExpryPswdNoti(비밀번호 사용기간 만료 안내): 인증은 성공했고 세션도 유효하며,
            #    동행복권이 비밀번호 변경을 "권고"하는 페이지일 뿐이므로 로그인 성공으로 처리한다.
            is_login_success = 'loginSuccess.do' in final_url or '/mypage/' in final_url
            is_password_expiry_notice = 'ExpryPswdNoti' in final_url
            if status == 200 and (is_login_success or is_password_expiry_notice):
                self.logged_in = True
                self.login_guard.record_success()
                if is_password_expiry_notice:
                    _LOGGER.warning(
                        "Logged in, but DH Lottery requests a password change "
                        "(ExpryPswdNoti). The session is still valid; consider changing "
                        "the password on the website to stop this notice."
                    )
                else:
                    _LOGGER.info("Login successful!")
                # 간소화 페이지(mainMode=Y) 대비: 정상 페이지(mainMode=N) 세션 확보
                await self._async_ensure_main_mode_normal()
                return

            # 실패 처리
            _LOGGER.error(f"Login failed - Status: {status}, URL: {final_url}")
            self.logged_in = False
            if response_text:
                _LOGGER.debug(f"Login response body (head): {response_text[:200]}")

            self.login_guard.record_credential_failure()
            raise DhLotteryLoginError(
                "동행복권 로그인에 실패했습니다. 아이디·비밀번호를 확인하세요"
                " (동행복권 사이트에서 직접 로그인되는지도 확인해 보세요)."
            )

        except DhLotteryError:
            raise
        except Exception as ex:
            self.logged_in = False
            _LOGGER.exception("Login exception occurred")
            raise DhLotteryError(f"[ERROR] Login execute failed: {ex}") from ex

    async def _async_ensure_main_mode_normal(self) -> bool:
        """
        정상 페이지(mainMode=N) 세션 확보. 간소화 페이지(mainMode=Y)일 경우 정상 페이지로 전환.
        Returns: True if successful

        주의: aiohttp 응답을 `async with` 로 감싸 body 를 끝까지 읽어 커넥션 풀에
        반환해야 함. 그렇지 않으면 다음 요청이 keep-alive 슬롯을 잡지 못해 30초 timeout 발생.
        """
        if not self.session or self.session.closed:
            self._create_session()
        try:
            async with self.session.get(
                DH_MAIN_PAGE_NORMAL,
                params=DH_MAIN_PARAMS_NORMAL,
                allow_redirects=True,
                headers=H.nav_headers(f"{DH_LOTTERY_URL}/login", user_click=False),
            ) as resp:
                await resp.read()
                final_url = str(resp.url)
                status = resp.status
            # 리다이렉트 후 mainMode=Y로 바뀌었으면 간소화 페이지로 간 것
            if "mainMode=Y" in final_url or "mainmode=y" in final_url.lower():
                _LOGGER.warning("Site redirected to simplified page (mainMode=Y). Retrying with explicit mainMode=N.")
                async with self.session.get(
                    DH_MAIN_PAGE_NORMAL,
                    params=DH_MAIN_PARAMS_NORMAL,
                    allow_redirects=False,
                    headers=H.nav_headers(f"{DH_LOTTERY_URL}/", user_click=False),
                ) as resp2:
                    await resp2.read()
                    status = resp2.status
            _LOGGER.debug(f"Main page mode ensured: {status}")
            return status in (200, 302)
        except Exception as ex:
            _LOGGER.warning(f"Failed to ensure main mode normal: {ex}")
            return False

    def _is_simplified_page_response(self, text: str, url: str = "") -> bool:
        """응답/URL로 간소화 페이지 여부 추정 (임시 운영 페이지 감지)."""
        if not text and not url:
            return False
        url_lower = (url or "").lower()
        # mainMode=Y 리다이렉션 시 간소화 페이지
        if "mainmode=y" in url_lower:
            return True
        if not text:
            return False
        text_lower = text.lower()
        simplified_keywords = ["간소화", "임시", "simplified", "maintenance"]
        return any(kw in text or kw in text_lower for kw in simplified_keywords)

    async def _async_set_select_rsa_module(self) -> None:
        """RSA 모듈을 설정합니다. API를 우선 시도하고, 실패 시 로그인 페이지에서 파싱합니다."""
        try:
            # 먼저 API 엔드포인트 시도
            resp = await self.session.get(
                url=f"{DH_LOTTERY_URL}/login/selectRsaModulus.do",
                headers=H.xhr_headers(f"{DH_LOTTERY_URL}/login"),
            )
            result = await resp.json()
            data = result.get("data")
            if data and data.get("rsaModulus") and data.get("publicExponent"):
                self._rsa_key.set_public(
                    data.get("rsaModulus"), data.get("publicExponent")
                )
                _LOGGER.info("RSA key fetched from API.")
                return
        except Exception as e:
            _LOGGER.warning(f"API RSA key fetch failed: {e}, trying login page")

        # API failed 시 Login page서 RSA 키 파싱
        try:
            import re
            resp = await self.session.get(url=f"{DH_LOTTERY_URL}/login", headers=H.nav_headers(f"{DH_LOTTERY_URL}/"))
            html = await resp.text()

            # HTML에서 rsaModulus와 publicExponent 추출
            modulus_match = re.search(r"var\s+rsaModulus\s*=\s*'([a-fA-F0-9]+)'", html)
            exponent_match = re.search(r"var\s+publicExponent\s*=\s*'([a-fA-F0-9]+)'", html)

            if modulus_match and exponent_match:
                self._rsa_key.set_public(
                    modulus_match.group(1),
                    exponent_match.group(1)
                )
                _LOGGER.info("RSA key parsed from login page.")
                return
            else:
                raise DhLotteryError("RSA key not found in login page.")
        except Exception as ex:
            raise DhLotteryError(f"RSA key fetch failed: {ex}") from ex

    def __del__(self):
        """소멸자"""
        if self.session and not self.session.closed:
            _LOGGER.warning("Session was not properly closed")

    async def async_get_balance(self) -> DhLotteryBalanceData:
        """잔액 상태를 조회합니다."""
        try:
            current_time = int(datetime.datetime.now().timestamp() * 1000)
            user_result = await self.async_get_with_login(
                "mypage/selectUserMndp.do",
                params={"_": current_time}
            )

            user_mndp = user_result.get("userMndp", {})
            pnt_dpst_amt = user_mndp.get("pntDpstAmt", 0)
            pnt_tkmny_amt = user_mndp.get("pntTkmnyAmt", 0)
            ncsbl_dpst_Amt = user_mndp.get("ncsblDpstAmt", 0)
            ncsbl_tkmny_amt = user_mndp.get("ncsblTkmnyAmt", 0)
            csbl_dpst_amt = user_mndp.get("csblDpstAmt", 0)
            csbl_tkmny_amt = user_mndp.get("csblTkmnyAmt", 0)
            total_amt = (pnt_dpst_amt - pnt_tkmny_amt) + (ncsbl_dpst_Amt - ncsbl_tkmny_amt) + (csbl_dpst_amt - csbl_tkmny_amt)

            crnt_entrs_amt = user_mndp.get("crntEntrsAmt", 0)
            rsvt_ordr_amt = user_mndp.get("rsvtOrdrAmt", 0)
            daw_aply_amt = user_mndp.get("dawAplyAmt", 0)
            fee_amt = user_mndp.get("feeAmt", 0)

            purchase_impossible = rsvt_ordr_amt + daw_aply_amt + fee_amt

            home_result = await self.async_get_with_login(
                "mypage/selectMyHomeInfo.do",
                params={"_": current_time},
            )
            prchs_lmt_info = home_result.get("prchsLmtInfo", {})
            wly_prchs_acml_amt = prchs_lmt_info.get("wlyPrchsAcmlAmt", 0)

            return DhLotteryBalanceData(
                deposit=total_amt,
                purchase_available=crnt_entrs_amt,
                reservation_purchase=rsvt_ordr_amt,
                withdrawal_request=daw_aply_amt,
                purchase_impossible=purchase_impossible,
                this_month_accumulated_purchase=wly_prchs_acml_amt,
            )
        except Exception as ex:
            raise DhLotteryError(f"[ERROR] Failed to query balance: {ex}") from ex

    async def async_get_buy_list(self, lotto_id: str, days: int = 7) -> list[dict[str, Any]]:
        """최근 N일간 구매 내역을 조회합니다(기본 7일). 연금복권은 2개 회차를 담으려 14일 사용."""
        end_date = datetime.datetime.now()
        start_date = end_date - datetime.timedelta(days=days)
        try:
            result = await self.async_get_with_login(
                "mypage/selectMyLotteryledger.do",
                params={
                    "srchStrDt": start_date.strftime("%Y%m%d"),
                    "srchEndDt": end_date.strftime("%Y%m%d"),
                    "ltGdsCd": lotto_id,
                    "pageNum": 1,
                    "recordCountPerPage": 1000,
                    "_": int(datetime.datetime.now().timestamp() * 1000)
                },
            )
            return result.get("list", [])
        except Exception as ex:
            raise DhLotteryError(
                f"[ERROR] Failed to query purchase history (last week): {ex}"
            ) from ex

    async def async_get_accumulated_prize(self, lotto_id: str) -> int:
        """지급 기한이 지나지 않은 미수령 당첨금의 누적액을 조회합니다. (기간: 1년)"""
        end_date = datetime.datetime.now()
        start_date = end_date - datetime.timedelta(days=365)
        try:
            result = await self.async_get_with_login(
                "mypage/selectMyLotteryledger.do",
                params={
                    "srchStrDt": start_date.strftime("%Y%m%d"),
                    "srchEndDt": end_date.strftime("%Y%m%d"),
                    "ltGdsCd": lotto_id,
                    "pageNum": 1,
                    "winResult": "T",
                    "recordCountPerPage": 1000,
                    "_": int(datetime.datetime.now().timestamp() * 1000),
                },
            )
            items = result.get("list", [])

            accum_prize: int = 0
            for item in items:
                accum_prize += item.get("ltWnAmt", 0)
            return accum_prize

        except Exception as ex:
            raise DhLotteryError(
                f"[ERROR] Failed to query unclaimed winnings: {ex}"
            ) from ex
