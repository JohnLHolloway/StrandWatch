// Optional Mainsail shell enhancement. No Vue/router hooks or remote scripts.
(() => {
  'use strict';
  if (window !== window.top || window.strandWatchPanelInstalled) return;
  window.strandWatchPanelInstalled = true;
  const root = '/strandwatch/';
  let active;

  function close(restoreFocus = true) {
    if (!active) return;
    const { host, observer, link, main, inert, restoreScroll } = active;
    active = null;
    observer.disconnect();
    host.remove(); // stop frame polling and release the camera view
    main.inert = inert;
    restoreScroll();
    if (restoreFocus && link.isConnected) link.focus({ preventScroll: true });
  }

  function escape(event) {
    if (event.key === 'Escape' && !event.defaultPrevented &&
        !event.target.ownerDocument?.querySelector('dialog[open]')) close();
  }

  function layout() {
    if (!active) return;
    const { host, main } = active;
    if (!main.isConnected) return close(false);
    // Vuetify reserves toolbar/drawer space with padding on v-main.
    // Clamp against the viewport, not the scrolled dashboard height.
    const rect = main.getBoundingClientRect();
    const css = getComputedStyle(main);
    const top = Math.max(0, rect.top, parseFloat(css.paddingTop));
    const left = Math.max(0, rect.left) + parseFloat(css.paddingLeft);
    const right = Math.max(0, innerWidth - rect.right) + parseFloat(css.paddingRight);
    host.style.inset = top + 'px ' + right + 'px ' + css.paddingBottom + ' ' + left + 'px';
  }

  function open(link, url, main) {
    close(false);
    const app = main.closest('.v-application');
    const dark = app.matches('.theme--dark, .v-theme--dark');
    const settings = url.hash === '#settings';
    url.searchParams.set('theme', dark ? 'dark' : 'light');
    const host = document.createElement('section');
    host.setAttribute('aria-label', 'StrandWatch');
    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `<style>
        :host {position:fixed;z-index:3;display:flex;flex-direction:column;
          background:#f2f5f8;color:#1c2938;font:500 14px system-ui,sans-serif}
        :host(.dark) {background:#12161d;color:#edf2f8;color-scheme:dark}
        nav {display:flex;align-items:center;justify-content:space-between;
          padding:2px 8px;border-bottom:1px solid #80808055}
        button,a {background:none;color:inherit;border:0;cursor:pointer;font:inherit;
          padding:12px 8px;text-decoration:none;text-align:left}
        button:hover,a:hover {text-decoration:underline}
        iframe {flex:1;min-height:0;width:100%;border:0}
      </style>
      <nav><button type="button">← Back to Mainsail</button>
        <a target="_blank" rel="noopener">Open in tab ↗</a></nav>
      <iframe></iframe>`;
    const back = shadow.querySelector('button');
    const direct = shadow.querySelector('a');
    const frame = shadow.querySelector('iframe');
    host.classList.toggle('dark', dark);
    back.onclick = () => close();
    direct.href = url.href;
    frame.title = settings ? 'StrandWatch Settings' : 'StrandWatch';
    frame.onload = () => frame.contentDocument?.addEventListener('keydown', escape);
    url.searchParams.set('embedded', '1');
    frame.src = url.href;
    const observer = new ResizeObserver(layout);
    const style = document.documentElement.style;
    const overflow = style.overflowY;
    const priority = style.getPropertyPriority('overflow-y');
    active = { host, observer, link, main, inert: main.inert,
      restoreScroll: () => style.setProperty('overflow-y', overflow, priority) };
    // Stay in the shell's stacking context, below floating drawers/dialogs.
    main.after(host);
    layout();
    if (getComputedStyle(host).position !== 'fixed' || host.clientWidth < 240 ||
        host.clientHeight < 150) {
      close(false); // incompatible theme, viewport or CSP: use the real link
      return false;
    }
    main.inert = true;
    style.setProperty('overflow-y', 'hidden', 'important');
    observer.observe(main);
    back.focus({ preventScroll: true });
    return true;
  }

  document.addEventListener('click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.shiftKey || event.ctrlKey ||
        event.altKey || event.metaKey) return;
    const link = event.target.closest?.('a[href]');
    if (!link || link.hasAttribute('download')) return;
    let url;
    try { url = new URL(link.href, location.href); } catch { return; }
    if (url.origin !== location.origin || url.pathname !== root || url.search ||
        (url.hash && url.hash !== '#settings')) {
      if (link.target !== '_blank') close(false);
      return;
    }
    const main = document.querySelector('.v-application .v-main');
    if (!main) return;
    try {
      if (open(link, url, main)) event.preventDefault();
    } catch (error) {
      close(false);
      console.warn('StrandWatch: using normal navigation', error);
    }
  }, true);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', layout);
  for (const type of ['popstate', 'hashchange', 'pagehide']) {
    window.addEventListener(type, () => close(false));
  }
})();
