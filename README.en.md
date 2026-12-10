# KR Lottery Kit

[한국어](README.md) | [English](README.en.md)

[![HACS Validate](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hacs.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hacs.yml)
[![Hassfest](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hassfest.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/hassfest.yml)
[![Tests](https://github.com/redchupa/kr_lottery_kit/actions/workflows/test.yml/badge.svg)](https://github.com/redchupa/kr_lottery_kit/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/redchupa/kr_lottery_kit?label=release)](https://github.com/redchupa/kr_lottery_kit/releases)
[![License](https://img.shields.io/github/license/redchupa/kr_lottery_kit)](LICENSE)

A Home Assistant HACS integration for Korean Donghaeng Lottery (Lotto 6/45 and Pension 720+) winning results, deposits, purchase history, ledger analytics, simulator, and guarded Lotto 6/45 purchases.

Runs purely on Home Assistant's built-in Python environment with zero external pip dependencies, carrying over the 12-theme LotTo sidebar dashboard and all 8 purchase and anti-abuse guardrails from `ha-app-dhlottery`.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=redchupa&repository=kr_lottery_kit&category=integration)

## Features

- Supports both non-login public mode (winning numbers, statistics, simulator) and up to 4 accounts.
- Tracks Lotto 6/45 and Pension 720+ latest winning results, deposits, weekly limits, 100-round simulator, claim deadlines, and rotatable ICS calendar feeds.
- Supports opt-in Lotto 6/45 auto, semi-auto, and manual purchases natively in pure async Python (allowed by default on new installs; the weekly 5-game cap and sales-hour limits always apply; can be turned off in options).
- Includes the 12-theme LotTo sidebar dashboard (zero external CDN, CSP-nonce protected, `textContent`-only DOM) with JSON/CSV ledger export and import.
- Optional Pension 720+ Companion Worker (advanced, collapsed section). The Pension 720+ shop needs a real browser, so purchases only work if you run your own worker server that drives one. **If you don't, leave both fields blank.** The LotTo add-on's purchase API is Ingress-only and cannot be used as a worker.
  - Example URL: `http://192.168.0.10:8080` (no `/api/purchase` suffix). Example token: `2f9c1e7a5b8d4c3e` (blank if the worker has no auth).
  - The worker receives `POST {URL}/api/purchase` with `Authorization: Bearer {token}` and JSON like `{"account": "Account_1", "action": "pension_auto_1"}` or `{"account": "Account_1", "action": "pension_manual", "group": 3, "digits": "123456"}`, and returns a JSON object (2xx) or `{"detail": "reason"}` (4xx/5xx).

## Installation

1. Add `https://github.com/redchupa/kr_lottery_kit` (Integration) in HACS and download it.
2. Restart Home Assistant.
3. Go to Settings -> Devices & Services -> Add Integration and search for `KR Lottery Kit`.
4. Leave account fields blank for public mode or configure up to 4 accounts. Purchase features are allowed by default and can be turned off in options. Leave the Companion Worker fields blank unless you run one.

## Security and Guardrails

- All passwords and tokens use masked password selectors, are never prefilled in Options, and are redacted from diagnostics and logs. Raw usernames are replaced with `Account_1..Account_4` aliases across the UI, entities, and logs.
- Enforces max 4 accounts, weekly 5-game Lotto limit, daily 5-ticket Pension cap, 20-second inter-account purchase cooldown, `uncertain` double-spend lock, `LoginGuard` lockout protection, minimum 1800s polling floor (default 3600s) with 0-120s jitter, and admin + CSRF token checks on all mutating endpoints.

## Issues and License

- Bug reports and questions: <https://github.com/redchupa/kr_lottery_kit/issues>
- License: MIT License — [LICENSE](LICENSE)

---

## ☕ Support

If this integration is helpful, consider buying me a coffee ☕
Your support helps keep the project maintained and improved.

<table>
  <tr>
    <td align="center">
      <b>Toss</b><br/>
      <img src="https://raw.githubusercontent.com/redchupa/kr_lottery_kit/main/images/toss-donation.png" alt="Toss Donation QR" width="200"/>
    </td>
    <td align="center">
      <b>PayPal</b><br/>
      <img src="https://raw.githubusercontent.com/redchupa/kr_lottery_kit/main/images/paypal-donation.png" alt="PayPal Donation QR" width="200"/>
    </td>
  </tr>
</table>

<p align="center">
  <a href="https://github.com/sponsors/redchupa"><img src="https://img.shields.io/badge/GitHub_Sponsors-❤️-pink?style=for-the-badge&logo=githubsponsors" alt="GitHub Sponsors"></a>
  <a href="https://www.paypal.com/redchupa"><img src="https://img.shields.io/badge/PayPal-Donate-00457C?style=for-the-badge&logo=paypal&logoColor=white" alt="PayPal"></a>
</p>

If you found this useful, please consider giving the repository a ⭐ Star.
