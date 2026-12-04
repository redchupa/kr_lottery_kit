"""Optional Companion Worker bridge client for Pension 720+ headless browser purchase."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import aiohttp


class PensionWorkerError(RuntimeError):
    """Raised when the optional Pension 720+ Companion Worker is unavailable or returns an error.

    ``uncertain`` is True when the purchase request may already have reached the
    worker (timeout or broken response after sending). The caller must then treat
    the purchase as possibly completed and must not retry automatically.
    """

    def __init__(self, message: str, *, uncertain: bool = False) -> None:
        super().__init__(message)
        self.uncertain = uncertain


def normalize_worker_url(raw: str | None) -> str:
    """Validate and normalize an optional companion worker base URL."""
    val = str(raw or "").strip().rstrip("/")
    if not val:
        return ""
    parsed = urlsplit(val)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Worker URL must start with http:// or https://")
    if parsed.username or parsed.password:
        raise ValueError("Worker URL must not contain embedded credentials")
    return val


async def call_pension_worker_purchase(
    worker_url: str,
    worker_token: str,
    *,
    account_alias: str,
    action: str,
    group: int | None = None,
    digits: str | None = None,
) -> dict[str, Any]:
    """Forward a validated Pension 720+ purchase request to the user's optional companion worker."""
    base = normalize_worker_url(worker_url)
    if not base:
        raise PensionWorkerError(
            "연금복권720+ 구매는 선택형 Companion Worker URL이 설정된 경우에만 지원됩니다."
        )
    headers = {"Content-Type": "application/json"}
    if worker_token:
        headers["Authorization"] = f"Bearer {worker_token}"
    payload: dict[str, Any] = {
        "account": account_alias,
        "action": action,
    }
    if group is not None and digits is not None:
        payload["group"] = group
        payload["digits"] = digits

    timeout = aiohttp.ClientTimeout(total=45, connect=10)
    try:
        # A short-lived session per call on purpose: purchases are rare (a few a
        # day), trust_env=False keeps HA proxy settings from rerouting the
        # Worker token, and nothing is shared with other integrations' cookies.
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
            async with session.post(f"{base}/api/purchase", json=payload, headers=headers) as resp:
                try:
                    data = await resp.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    data = None
                if resp.status >= 400:
                    msg = (
                        (data.get("detail") or data.get("message"))
                        if isinstance(data, dict)
                        else None
                    ) or f"HTTP {resp.status}"
                    raise PensionWorkerError(str(msg))
                if not isinstance(data, dict):
                    # 2xx but unreadable: the worker accepted the request, so the
                    # purchase may have gone through.
                    raise PensionWorkerError(
                        "Companion Worker 응답을 해석하지 못했습니다.", uncertain=True
                    )
                return data
    except PensionWorkerError:
        raise
    except aiohttp.ClientConnectorError as exc:
        # The TCP connection was never established, so nothing was sent.
        raise PensionWorkerError(
            f"Companion Worker 연결 실패: {type(exc).__name__}"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        # Timeout or a dropped connection after the request was sent.
        raise PensionWorkerError(
            f"Companion Worker 응답 확인 실패: {type(exc).__name__}", uncertain=True
        ) from exc
