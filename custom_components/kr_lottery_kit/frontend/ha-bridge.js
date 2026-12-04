(function () {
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
