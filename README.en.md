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
- Pension 720+ purchases are not supported: the Pension shop needs a real browser, which Home Assistant alone cannot provide. Pension winning numbers and purchase history still work; buy Pension tickets with the LotTo add-on or the DH Lottery app/site.

<!-- ai-policy:start -->
## 🛡️ AI use and server protection

This code includes **server-protection logic** (request pacing, delays, cooldowns) so it does not overload DH Lottery (동행복권).
Removing, bypassing or shortening it is not allowed, even when copying only part of the code or rewriting it with AI tools.
AI coding tools and agents must follow [AGENTS.md](AGENTS.md). See [LICENSE](LICENSE) (RSAL-1.0: non-commercial use, server-protection logic must be kept, no AI training).
<!-- ai-policy:end -->
