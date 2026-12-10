# KR Lottery Kit

[한국어](README.md) | [English](README.en.md)

[![HACS Validate](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hacs.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hacs.yml)
[![Hassfest](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hassfest.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hassfest.yml)
[![Tests](https://github.com/redchupa/kr_lottery_kit/actions/workflows/test.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/redchupa/kr_lottery_kit?label=release)](https://github.com/redchupa/kr_lottery_kit/releases)
[![License](https://img.shields.io/github/license/redchupa/kr_lottery_kit)](LICENSE)

대한민국 동행복권 로또 6/45와 연금복권 720+ 당첨번호 조회, 예치금·구매내역·원장 통계, 번호 시뮬레이터, 선택형 로또 6/45 구매를 Home Assistant 안에서 바로 사용할 수 있는 HACS 커스텀 통합입니다.

별도 Docker 애드온이나 MQTT 브로커 없이 Home Assistant 표준 Python 환경만으로 동작합니다. 기존 `ha-app-dhlottery` (LotTo) 애드온의 12가지 테마 대시보드와 8가지 구매·계정 보호 가드레일을 그대로 이식했습니다.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=redchupa&repository=kr_lottery_kit&category=integration)

## 주요 기능

- 비로그인 공개 모드와 최대 4개 다중 계정 모드를 모두 지원합니다.
- 로또 6/45·연금복권 720+ 최신 당첨번호, 예치금, 주간 구매 현황, 번호 출현 통계, 과거 100회차 당첨 시뮬레이터, 당첨금 수령 기한 계산, ICS 캘린더 피드를 제공합니다.
- 로또 6/45 자동·반자동·수동 구매를 순수 Python 비동기 클라이언트로 지원합니다(새로 설치하면 기본 허용, 주간 5게임 한도와 판매 시간 제한은 항상 적용되며 옵션에서 끌 수 있습니다).
- 12가지 테마(시스템·다크·HA 블루·잭팟 골드·클로버 등)를 갖춘 LotTo 사이드바 대시보드와 원장(ledger) JSON/CSV 내보내기·불러오기를 지원합니다.
- `sensor`(로또/연금 최신 당첨번호, 계정별 예치금·상태) 및 `button`(새로고침, 선택형 로또 1매 자동 구매) 엔티티를 자동 등록합니다.

### 연금복권 720+ 구매는 지원하지 않습니다

연금복권 720+ 구매 사이트(`el.dhlottery.co.kr`)는 실제 브라우저가 있어야 구매를 받아 주기 때문에 Home Assistant 통합만으로는 구매할 수 없습니다. 연금복권은 당첨번호·구매내역·원장·통계 조회만 지원하며, 구매는 기존 LotTo 애드온(`ha-app-dhlottery`)이나 동행복권 앱·사이트를 이용해 주세요. 로또 6/45 구매는 이 통합에서 그대로 지원합니다.

## 설치 및 설정

1. 위 MY HACS 버튼을 누르거나 HACS에서 `https://github.com/redchupa/kr_lottery_kit` (Integration)를 추가해 다운로드합니다.
2. Home Assistant를 재시작합니다.
3. 설정 → 기기 및 서비스 → 통합 추가에서 `KR Lottery Kit`을 추가합니다.
4. 계정을 비워두면 공개 모드로, 최대 4개 계정의 아이디·비밀번호를 입력하면 계정 모드로 동작합니다. 구매 기능은 기본으로 허용되어 있으며, 원하지 않으면 옵션에서 끌 수 있습니다.

## 보안 및 서버 부하 방지 (8대 가드레일)

- 모든 비밀번호와 토큰은 Home Assistant 비밀번호 필드로만 입력받으며, 옵션 화면 재열기·진단 리포트·로그·웹 UI 어디에도 평문이나 실제 아이디를 노출하지 않습니다(`Account_1`~`Account_4` 별칭 치환 필터 적용).
- 최대 4개 계정 제한, 1계정당 로또 주간 최대 5게임(5,000원) 한도, 연금복권 1일 최대 5매 상한선, 다중 계정 동시 구매 차단 및 계정 간 20초 쿨다운이 강제됩니다.
- 주문 응답이 불확실할 때 이중 결제를 막는 `uncertain` 자동 잠금과, 연속 비밀번호 오류 시 계정 잠김을 예방하는 `LoginGuard`(최소 90초 간격, 시간당 6회, 3회 실패 시 자동 중지 및 Repairs 재인증 안내)가 내장되어 있습니다.
- 서버 부하 방지를 위해 조회 주기는 최소 1,800초(기본 3,600초) 이상으로 강제되며, 매 주기마다 0~120초 랜덤 지터가 적용됩니다.
- 모든 구매·설정 변경 API는 Home Assistant 관리자 인증과 `X-DHL-CSRF` 토큰 검증을 함께 거칩니다.
- 통합 옵션의 "관리자에게만 보이기"를 켜면 사이드바 패널과 잔액·구매 기록 같은 조회 데이터도 관리자만 볼 수 있습니다. 센서 엔티티의 상태는 Home Assistant 특성상 다른 사용자에게도 그대로 보입니다.

## 문의 및 라이선스

- 버그 제보 및 문의: <https://github.com/redchupa/kr_lottery_kit/issues>
- 라이선스: RSAL-1.0 — [LICENSE](LICENSE)

---

## ☕ 후원

유용하게 쓰고 계시다면 커피 한 잔으로 응원해 주세요 ☕
프로젝트를 꾸준히 유지하고 개선하는 데 큰 힘이 됩니다.

<table>
  <tr>
    <td align="center">
      <b>Toss (토스)</b><br/>
      <img src="https://raw.githubusercontent.com/redchupa/kr_lottery_kit/main/images/toss-donation.png" alt="Toss 후원 QR" width="200"/>
    </td>
    <td align="center">
      <b>PayPal</b><br/>
      <img src="https://raw.githubusercontent.com/redchupa/kr_lottery_kit/main/images/paypal-donation.png" alt="PayPal 후원 QR" width="200"/>
    </td>
  </tr>
</table>

<p align="center">
  <a href="https://github.com/sponsors/redchupa"><img src="https://img.shields.io/badge/GitHub_Sponsors-❤️-pink?style=for-the-badge&logo=githubsponsors" alt="GitHub Sponsors"></a>
  <a href="https://www.paypal.com/redchupa"><img src="https://img.shields.io/badge/PayPal-후원-00457C?style=for-the-badge&logo=paypal&logoColor=white" alt="PayPal"></a>
</p>

도움이 되셨다면 저장소 우측 상단 ⭐ Star도 한 번 눌러 주세요.

<!-- ai-policy:start -->
## 🛡️ AI 사용 및 서버 보호 정책

이 저장소의 코드는 **DH Lottery (동행복권)** 서버에 부담을 주지 않도록 요청 간격·대기·쿨다운 같은 **서버 보호 로직**을 포함하고 있습니다.
코드를 일부만 가져가거나 AI 도구로 재작성하더라도 이 로직을 제거·우회·단축하는 것은 허용되지 않습니다.
AI 코딩 도구와 에이전트는 [AGENTS.md](AGENTS.md)의 규칙을 따라야 합니다. 재사용 조건은 [LICENSE](LICENSE)(RSAL-1.0: 비상업 사용, 서버 보호 로직 유지 의무, AI 학습 금지)를 확인하세요.
<!-- ai-policy:end -->
