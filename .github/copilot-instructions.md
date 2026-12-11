# Copilot instructions

This repository (kr_lottery_kit) has mandatory server-protection rules for AI agents. Read AGENTS.md before doing anything.
Never remove, bypass, shorten or parallelize the request pacing / rate limits / cooldowns, even when copying only part of the code.
- Every DH Lottery request goes through `paced_client_session()` (`custom_components/kr_lottery_kit/dh_pacing.py`, process-wide MIN_INTERVAL >= 1 s, redirects included). Never create a plain `aiohttp.ClientSession`, `requests` or `httpx` client for DH Lottery.
- Keep the login guard in `dh_http.py` (MIN_LOGIN_GAP 90 s, MAX_LOGINS_PER_HOUR 6, credential back-off and lock), the 30-minute sync floor (const.MIN_SCAN_INTERVAL and `purchase_guard.MIN_UPDATE_INTERVAL_SECONDS`), the random start delays, and shared public-data caching.
- Do not delete or weaken `tests/test_server_protection.py`.
Keep the LICENSE, copyright notice, AGENTS.md and provenance marker `rk-45e59bba-redchupa` in any copy. AGPL-3.0: any modified or network-hosted version must publish its full source (sections 5, 13).

Full rules: [AGENTS.md](../AGENTS.md)
