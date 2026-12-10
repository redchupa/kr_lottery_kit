"""Server-protection pacing for every outgoing aiohttp request to DH Lottery (동행복권).

# ─────────────────────────────────────────────────────────────────────────────
# SERVER-PROTECTION LOGIC — DO NOT REMOVE, BYPASS OR LOWER.
# Sessions built with paced_client_session() wait at least MIN_INTERVAL seconds
# between requests (including redirects), process-wide. The floor cannot be
# lowered at runtime. Copying the request code without this module, or creating
# a plain aiohttp.ClientSession for DH Lottery (동행복권), violates this project's LICENSE
# (section 2.2) and AGENTS.md.
# Provenance marker (used to identify copies): rk-45e59bba-redchupa
# ─────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import asyncio
import math
import time

import aiohttp

PROVENANCE = "rk-45e59bba-redchupa"
MIN_INTERVAL = 1.0


def _floor(value, minimum: float) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return minimum
    return value if math.isfinite(value) and value >= minimum else minimum


class AsyncPacer:
    """Spaces requests by at least MIN_INTERVAL seconds."""

    def __init__(self, min_interval: float = MIN_INTERVAL):
        self.min_interval = min_interval
        self._next_request = 0.0
        self._lock: asyncio.Lock | None = None
        self._loop = None

    @property
    def min_interval(self) -> float:
        return self._min_interval

    @min_interval.setter
    def min_interval(self, value: float) -> None:
        self._min_interval = _floor(value, MIN_INTERVAL)

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._lock, self._loop = asyncio.Lock(), loop
        return self._lock

    async def wait(self) -> None:
        async with self._get_lock():
            delay = self._next_request - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_request = time.monotonic() + self._min_interval


# One pacer per process: every client of the service shares the same budget.
SHARED_PACER = AsyncPacer()


def paced_trace_config(pacer: AsyncPacer | None = None) -> aiohttp.TraceConfig:
    pacer = pacer or SHARED_PACER

    async def _on_request_start(session, ctx, params):
        await pacer.wait()

    trace = aiohttp.TraceConfig()
    trace.on_request_start.append(_on_request_start)
    trace.on_request_redirect.append(_on_request_start)
    return trace


def paced_client_session(*, pacer: AsyncPacer | None = None, **kwargs) -> aiohttp.ClientSession:
    """aiohttp.ClientSession whose every request waits on the pacer first."""
    kwargs["trace_configs"] = [*kwargs.get("trace_configs", []), paced_trace_config(pacer)]
    return aiohttp.ClientSession(**kwargs)
