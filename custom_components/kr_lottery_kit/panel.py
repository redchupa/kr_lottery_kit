"""Custom sidebar panel registration for KR Lottery Kit (zero external CDN)."""
from __future__ import annotations

import os
import time

from homeassistant.components.frontend import async_remove_panel as frontend_remove_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.core import HomeAssistant

from .const import PANEL_ICON, PANEL_TITLE, PANEL_URL, STATIC_PANEL_URL

_REGISTERED_HASS_IDS: set[int] = set()

_PANEL_JS = r"""
if (!customElements.get('kr-lottery-kit-panel')) {
  customElements.define('kr-lottery-kit-panel', class extends HTMLElement {
    connectedCallback() {
      if (this._initialized) return;
      this._initialized = true;
      this.style.cssText = 'display:block;width:100%;height:100%;overflow:hidden;background:var(--primary-background-color,#fff);';
      this._iframe = document.createElement('iframe');
      this._iframe.src = '/kr_lottery_kit_panel/loader.html?v=' + Date.now();
      this._iframe.style.cssText = 'width:100%;height:100%;border:0;display:block;';
      this._iframe.setAttribute('title', 'KR Lottery Kit');
      this._onMessage = (ev) => {
        if (ev.origin !== window.location.origin) return;
        if (ev.data && ev.data.type === 'kr-lottery-ready') {
          this._pushAuth();
        }
      };
      window.addEventListener('message', this._onMessage);
      this._iframe.addEventListener('load', () => this._pushAuth());
      this.appendChild(this._iframe);
    }
    disconnectedCallback() {
      if (this._onMessage) {
        window.removeEventListener('message', this._onMessage);
      }
    }
    set hass(hass) {
      this._hass = hass;
      this._pushAuth();
    }
    _pushAuth() {
      if (!this._iframe || !this._iframe.contentWindow) return;
      const token = this._hass && this._hass.auth && this._hass.auth.data
        ? this._hass.auth.data.access_token : null;
      if (!token) return;
      this._iframe.contentWindow.postMessage(
        { type: 'kr-lottery-auth', token: token },
        window.location.origin
      );
    }
  });
}
"""

_LOADER_HTML = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LotTo</title>
<style>
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; display: grid; place-items: center; height: 100vh; color: #64748b; background: transparent; }
</style>
</head>
<body>
<div id="status">LotTo 대시보드를 불러오는 중...</div>
<script>
(function () {
  let loaded = false;
  window.addEventListener("message", async function (ev) {
    if (ev.origin !== window.location.origin || loaded) return;
    if (!ev.data || ev.data.type !== "kr-lottery-auth" || !ev.data.token) return;
    loaded = true;
    window.__krLotteryToken = ev.data.token;
    try {
      const resp = await fetch("/api/kr_lottery_kit/page", {
        headers: { Authorization: "Bearer " + ev.data.token },
        cache: "no-store",
      });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const html = await resp.text();
      document.open();
      document.write(html);
      document.close();
    } catch (err) {
      document.getElementById("status").textContent = "대시보드를 불러오지 못했습니다: " + err.message;
    }
  });
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: "kr-lottery-ready" }, window.location.origin);
  }
})();
</script>
</body>
</html>
"""

_BRIDGE_JS = r"""(function () {
  "use strict";
  const API_PREFIX = "/api/kr_lottery_kit/";
  let haToken = window.__krLotteryToken || "";

  window.addEventListener("message", function (ev) {
    if (ev.origin !== window.location.origin) return;
    if (ev.data && ev.data.type === "kr-lottery-auth" && ev.data.token) {
      haToken = ev.data.token;
      window.__krLotteryToken = haToken;
    }
  });

  const nativeFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    let url = typeof input === "string" ? input : (input && input.url ? input.url : "");
    let rewritten = null;
    if (url.startsWith("api/")) {
      rewritten = API_PREFIX + url.slice(4);
    } else if (url.startsWith("./api/")) {
      rewritten = API_PREFIX + url.slice(6);
    }
    if (rewritten) {
      const nextInit = Object.assign({}, init || {});
      const headers = new Headers(nextInit.headers || (input && input.headers) || {});
      if (haToken && !headers.has("Authorization")) {
        headers.set("Authorization", "Bearer " + haToken);
      }
      nextInit.headers = headers;
      return nativeFetch(rewritten, nextInit);
    }
    return nativeFetch(input, init);
  };
})();
"""


def _write_assets_sync(panel_dir: str, js_dir: str) -> None:
    os.makedirs(js_dir, exist_ok=True)
    with open(os.path.join(js_dir, "panel.js"), "w", encoding="utf-8") as fh:
        fh.write(_PANEL_JS)
    with open(os.path.join(panel_dir, "loader.html"), "w", encoding="utf-8") as fh:
        fh.write(_LOADER_HTML)
    with open(os.path.join(panel_dir, "ha-bridge.js"), "w", encoding="utf-8") as fh:
        fh.write(_BRIDGE_JS)


async def async_setup_panel(hass: HomeAssistant) -> None:
    hass_id = id(hass)
    if hass_id in _REGISTERED_HASS_IDS:
        return

    panel_dir = os.path.join(os.path.dirname(__file__), "frontend")
    js_dir = os.path.join(panel_dir, "js")
    await hass.async_add_executor_job(_write_assets_sync, panel_dir, js_dir)

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(STATIC_PANEL_URL, panel_dir, False),
            StaticPathConfig(f"{STATIC_PANEL_URL}/js", js_dir, False),
        ]
    )

    await async_register_panel(
        hass,
        webcomponent_name="kr-lottery-kit-panel",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        frontend_url_path=PANEL_URL,
        js_url=f"{STATIC_PANEL_URL}/js/panel.js?t={int(time.time())}",
        require_admin=False,
    )
    _REGISTERED_HASS_IDS.add(hass_id)


async def async_remove_panel(hass: HomeAssistant) -> None:
    hass_id = id(hass)
    if hass_id not in _REGISTERED_HASS_IDS:
        return
    frontend_remove_panel(hass, PANEL_URL)
    _REGISTERED_HASS_IDS.discard(hass_id)
