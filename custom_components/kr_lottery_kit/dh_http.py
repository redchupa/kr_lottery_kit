"""
dh_http.py (v2.14.0)
동행복권 서버와 '평범한 웹 브라우저 사용자'처럼 통신하기 위한 규칙. 순수 로직이라 단위 테스트가 쉽다.

- 브라우저 헤더: 페이지 이동(navigate)과 화면 안 데이터 요청(XHR)을 실제 크롬처럼 구분한다.
  크롬 버전은 날짜에 맞춰 올라간다(1년 전 버전에 고정된 브라우저는 자동화 도구처럼 보인다).
- TLS 인증서 검증: 항상 켠다(가짜 서버에 아이디·비밀번호를 보내지 않도록).
- 로그인 보호(LoginGuard): 로그인 시도 간격·시간당 횟수 제한, 비밀번호 오류가 이어지면 점점 길게 쉬고
  3번 연속이면 자동 로그인을 멈춘다(동행복권 계정 잠김 방지). 재시작해도 유지되고, 비밀번호를 바꾸면 풀린다.
- 오류 재시도 간격: 실패가 이어질수록 길게(1분 → 2분 → … 최대 1시간).
"""

from __future__ import annotations

import hashlib
import ssl
import time
from datetime import date

DH_URL = "https://www.dhlottery.co.kr"
OL_URL = "https://ol.dhlottery.co.kr"

# 크롬 143 정식판 출시일. 크롬은 4주마다 새 버전이 나온다.
_CHROME_BASE = (143, date(2025, 12, 2))
_CHROME_CADENCE_DAYS = 28
_CHROME_MAX_AHEAD = 30


def chrome_major(today: date | None = None) -> int:
    """오늘 기준으로 널리 쓰이는 크롬 메이저 버전(최신보다 살짝 낮게: 사람들은 업데이트가 조금 늦다)."""
    today = today or date.today()
    base_ver, base_day = _CHROME_BASE
    ahead = max(0, (today - base_day).days // _CHROME_CADENCE_DAYS - 1)
    return base_ver + min(ahead, _CHROME_MAX_AHEAD)


def browser_identity(today: date | None = None) -> dict:
    """모든 요청에 공통으로 붙는 브라우저 정보(User-Agent·Client Hints·언어)."""
    v = chrome_major(today)
    return {
        "User-Agent": (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                       f"Chrome/{v}.0.0.0 Safari/537.36"),
        "sec-ch-ua": f'"Google Chrome";v="{v}", "Chromium";v="{v}", "Not A(Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    }


def nav_headers(referer: str | None = None, user_click: bool = True) -> dict:
    """주소창 입력·링크 클릭으로 페이지를 여는 요청."""
    h = {
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,"
                   "*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin" if referer else "none",
    }
    if user_click:
        h["Sec-Fetch-User"] = "?1"
    if referer:
        h["Referer"] = referer
    return h


def form_post_headers(origin: str, referer: str) -> dict:
    """로그인처럼 화면의 폼을 제출하는 요청."""
    h = nav_headers(referer)
    h["Origin"] = origin
    h["Content-Type"] = "application/x-www-form-urlencoded"
    h["Cache-Control"] = "max-age=0"
    return h


def xhr_headers(referer: str, origin: str | None = None, form: bool = False) -> dict:
    """열려 있는 화면이 자바스크립트로 데이터를 가져오는 요청(조회 API)."""
    h = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "Referer": referer,
    }
    if origin:
        h["Origin"] = origin
    if form:
        h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    return h


# 구매 요청(execBuy 등)은 실제 결제가 걸려 있어 시험할 수 없으므로, 그동안 검증된 헤더를 그대로 고정한다.
PURCHASE_HEADERS = {
    "Connection": "keep-alive",
    "Cache-Control": "max-age=0",
    "Upgrade-Insecure-Requests": "1",
    "Origin": DH_URL,
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,"
               "*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "Referer": f"{DH_URL}/login",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-User": "?1",
    "Sec-Fetch-Dest": "document",
    "DNT": "1",
}


def unheadless_user_agent(ua: str) -> str:
    """헤드리스 크롬의 User-Agent 에서 'Headless' 표시만 지운다(버전·운영체제는 실제 값 그대로)."""
    return str(ua or "").replace("HeadlessChrome/", "Chrome/").replace("Headless", "")


def referer_for(path: str) -> str:
    """조회 API 가 실제로 불리는 화면 주소(마이페이지 API 는 마이페이지에서, 나머지는 해당 메뉴에서)."""
    p = path.lstrip("/")
    if p.startswith("mypage/"):
        return f"{DH_URL}/mypage/home"
    if p.startswith("lt645/"):
        return f"{DH_URL}/lt645/result"
    return f"{DH_URL}/"


_CACHED_SSL_CTX: ssl.SSLContext | None = None


def ssl_context() -> ssl.SSLContext:
    """인증서를 검증하는 TLS 설정(certifi 묶음이 있으면 사용, 최초 1회 캐시)."""
    global _CACHED_SSL_CTX
    if _CACHED_SSL_CTX is not None:
        return _CACHED_SSL_CTX
    try:
        from homeassistant.util.ssl import get_default_context

        _CACHED_SSL_CTX = get_default_context()
        return _CACHED_SSL_CTX
    except Exception:  # noqa: BLE001
        pass
    try:
        import certifi
        _CACHED_SSL_CTX = ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        _CACHED_SSL_CTX = ssl.create_default_context()
    return _CACHED_SSL_CTX


# ---------------------------------------------------------------- login guard
MIN_LOGIN_GAP = 90                  # 로그인 시도 사이 최소 간격(초)
MAX_LOGINS_PER_HOUR = 6
CRED_BACKOFF = (1800, 7200, 21600)  # 비밀번호 오류 1·2번째 뒤 쉬는 시간(30분·2시간), 3번째부터 멈춤
CRED_LOCK_AFTER = 3


def credential_fingerprint(username: str, password: str) -> str:
    """비밀번호가 바뀌었는지 알기 위한 지문(복원 불가, 앞 16자만)."""
    return hashlib.sha256(f"dhl45:{username}:{password}".encode("utf-8")).hexdigest()[:16]


class LoginGuard:
    """계정 하나의 로그인 시도를 제한한다. 시간 함수와 저장 콜백을 주입할 수 있다."""

    def __init__(self, fingerprint: str = "", state: dict | None = None, clock=time.time, on_change=None):
        self.clock = clock
        self.on_change = on_change
        st = state if isinstance(state, dict) else {}
        same = st.get("fp") == fingerprint and fingerprint
        self.fp = fingerprint
        self.attempts = [float(x) for x in st.get("attempts", [])] if same else []
        self.cred_failures = int(st.get("cred_failures", 0)) if same else 0
        self.blocked_until = float(st.get("blocked_until", 0)) if same else 0.0
        self.locked = bool(st.get("locked")) if same else False

    def to_dict(self) -> dict:
        return {"fp": self.fp, "attempts": self.attempts[-MAX_LOGINS_PER_HOUR:], "cred_failures": self.cred_failures,
                "blocked_until": self.blocked_until, "locked": self.locked}

    def _changed(self) -> None:
        if self.on_change:
            try:
                self.on_change(self.to_dict())
            except Exception:  # noqa: BLE001
                pass

    def block_reason(self, manual: bool = False) -> str:
        """지금 로그인하면 안 되는 이유(괜찮으면 빈 문자열). manual=True 는 사용자가 직접 누른 재로그인."""
        now = self.clock()
        self.attempts = [t for t in self.attempts if now - t < 3600]
        if self.attempts and now - self.attempts[-1] < MIN_LOGIN_GAP:
            wait = int(MIN_LOGIN_GAP - (now - self.attempts[-1])) + 1
            return f"로그인을 너무 자주 시도하지 않도록 {wait}초 뒤에 다시 시도합니다."
        if len(self.attempts) >= MAX_LOGINS_PER_HOUR:
            return "한 시간 로그인 시도 횟수에 도달했습니다. 동행복권 서버 보호를 위해 잠시 쉰 뒤 다시 시도합니다."
        if manual:
            return ""
        if self.locked:
            return ("아이디·비밀번호 오류가 3번 이어져 자동 로그인을 멈췄습니다(동행복권 계정 잠김 방지). "
                    "애드온 구성에서 비밀번호를 확인·수정하거나, 대시보드의 '다시 로그인'을 눌러 주세요.")
        if now < self.blocked_until:
            mins = int((self.blocked_until - now) // 60) + 1
            return f"아이디·비밀번호 오류로 자동 로그인을 {mins}분 쉬는 중입니다(계정 잠김 방지)."
        return ""

    def record_attempt(self) -> None:
        self.attempts.append(self.clock())
        self.attempts = self.attempts[-MAX_LOGINS_PER_HOUR * 2:]
        self._changed()

    def record_success(self) -> None:
        self.cred_failures = 0
        self.blocked_until = 0.0
        self.locked = False
        self._changed()

    def record_credential_failure(self) -> None:
        """사이트가 로그인을 거절함(아이디·비밀번호 오류 가능성)."""
        self.cred_failures += 1
        if self.cred_failures >= CRED_LOCK_AFTER:
            self.locked = True
        else:
            self.blocked_until = self.clock() + CRED_BACKOFF[min(self.cred_failures, len(CRED_BACKOFF)) - 1]
        self._changed()


_HANGUL = range(0xAC00, 0xD7A4)


def friendly_error(text) -> str:
    """기술적인 오류 문구를 사용자가 이해하고 행동할 수 있는 한국어로 바꾼다(이미 한국어면 그대로)."""
    raw = " ".join(str(text or "").replace("[ERROR]", "").split())
    low = raw.lower()
    if "certificate" in low or "ssl" in low:
        return ("동행복권 보안 연결(인증서)을 확인하지 못해 접속하지 않았습니다. HA 기기의 날짜·시간이 맞는지 확인하세요. "
                "(가짜 사이트에 아이디·비밀번호를 보내지 않기 위한 보호입니다)")
    if "timeout" in low or "timed out" in low:
        return "동행복권 사이트 응답이 늦어 이번 조회를 건너뛰었습니다. 다음 주기에 자동으로 다시 시도합니다."
    if any(k in low for k in ("cannot connect", "connection", "name or service", "network", "dns", "resolve")):
        return "동행복권 사이트에 연결하지 못했습니다(인터넷 연결 또는 사이트 점검). 다음 주기에 자동으로 다시 시도합니다."
    if any(ord(ch) in _HANGUL for ch in raw):
        return raw[:255]
    if "parse" in low or "json" in low or "data' field" in low:
        return "동행복권 사이트가 점검 중이거나 응답 형식이 달라 이번 조회를 건너뛰었습니다. 다음 주기에 자동으로 다시 시도합니다."
    return f"동행복권 조회 중 오류가 났습니다. 다음 주기에 자동으로 다시 시도합니다. ({raw[:100]})"


def error_backoff(consecutive_errors: int, base: float = 60.0, cap: float = 3600.0) -> float:
    """연속 오류 횟수에 따른 다음 시도까지의 대기(초): 1분, 2분, 4분 … 최대 1시간."""
    n = min(32, max(1, int(consecutive_errors)))   # 아주 오래 실패해도(수천 번) 계산이 넘치지 않게
    return min(cap, base * (2 ** (n - 1)))
