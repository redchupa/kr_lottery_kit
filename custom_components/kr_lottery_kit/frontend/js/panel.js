if (!customElements.get('kr-lottery-kit-panel')) {
  customElements.define('kr-lottery-kit-panel', class extends HTMLElement {
    connectedCallback() {
      if (this._initialized) return;
      this._initialized = true;
      // Size from the viewport, like HA's own iframe panels do. Newer HA
      // frontends no longer give the custom panel host a definite height, so a
      // percentage height collapsed the iframe to its 150px default.
      const vh = (unit) => 'calc(100' + unit
        + ' - var(--safe-area-inset-top, 0px) - var(--safe-area-inset-bottom, 0px))';
      this.style.cssText = 'display:flex;flex-direction:column;width:100%;'
        + 'height:' + vh('vh') + ';overflow:hidden;'
        + 'background:var(--primary-background-color,#fff);';
      this.style.setProperty('height', vh('dvh'));
      // In narrow (mobile) layouts HA hides the sidebar and expects the panel
      // to offer a menu button; without it there is no way back out.
      this._bar = document.createElement('div');
      this._bar.style.cssText = 'display:none;align-items:center;gap:4px;flex:none;'
        + 'height:48px;padding:0 4px;background:var(--app-header-background-color,var(--primary-color));'
        + 'color:var(--app-header-text-color,#fff);font:500 18px/1 var(--ha-font-family-body,Roboto,sans-serif);';
      const menu = document.createElement('button');
      menu.type = 'button';
      menu.setAttribute('aria-label', 'Menu');
      menu.style.cssText = 'width:44px;height:44px;border:0;border-radius:50%;background:transparent;'
        + 'color:inherit;cursor:pointer;display:grid;place-items:center;padding:0;';
      menu.innerHTML = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">'
        + '<path fill="currentColor" d="M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z"/></svg>';
      menu.addEventListener('click', () => {
        this.dispatchEvent(new Event('hass-toggle-menu', { bubbles: true, composed: true }));
      });
      const title = document.createElement('span');
      title.textContent = 'LotTo';
      this._bar.append(menu, title);
      this.appendChild(this._bar);
      this._applyNarrow();
      this._iframe = document.createElement('iframe');
      this._iframe.src = '/api/kr_lottery_kit_panel/loader.html?v=' + Date.now();
      this._iframe.style.cssText = 'flex:1 1 auto;min-height:0;width:100%;border:0;display:block;';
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
    set narrow(narrow) {
      this._narrow = !!narrow;
      this._applyNarrow();
    }
    _applyNarrow() {
      if (this._bar) this._bar.style.display = this._narrow ? 'flex' : 'none';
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
