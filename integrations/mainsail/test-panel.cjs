// Offline behavioral smoke test; no npm packages, browser or server needed.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const links = require('./navi.json');
const script = fs.readFileSync(__dirname + '/panel.js', 'utf8');
const handlers = {};
let panel, buttons, dark = true;
const main = {
  isConnected: true, inert: false,
  closest: () => ({ matches: () => dark }),
  getBoundingClientRect: () => ({ top: -400, left: 0, right: 1024 }),
  after: host => { panel = host; },
};
const shell = {
  URL, innerWidth: 1024, location: new URL('https://printer.test/dashboard'),
  addEventListener(name, fn) { handlers[name] = fn; },
  getComputedStyle: () => ({ position: 'fixed', paddingTop: '48px',
    paddingLeft: '200px', paddingBottom: '0px', paddingRight: '0px' }),
  ResizeObserver: class { observe() {} disconnect() {} },
  document: {
    addEventListener(name, fn) { handlers[name] = fn; },
    querySelector: () => main,
    documentElement: { style: { getPropertyPriority() {}, setProperty() {} } },
    createElement: () => ({
      style: {}, setAttribute() {}, classList: { toggle() {} },
      clientWidth: 824, clientHeight: 600,
      attachShadow() {
        buttons = { button: { focus() {} }, a: {}, iframe: {} };
        return { querySelector: tag => buttons[tag] };
      },
      remove: () => { panel = null; },
    }),
  },
};
shell.window = shell.top = shell;
vm.runInNewContext(script, shell);
function click(href, flags = {}) {
  let prevented = false;
  const link = { href, hasAttribute: () => false };
  handlers.click({ target: { closest: () => link }, button: 0, ...flags,
    preventDefault: () => { prevented = true; } });
  return prevented;
}
assert.deepEqual(links.map(link => link.href), ['/strandwatch/', '/strandwatch/#settings']);
for (const flags of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true },
    { button: 1 }, { defaultPrevented: true }]) {
  assert.equal(click(links[0].href, flags), false);
}
for (const href of ['https://other.test/strandwatch/', '/strandwatch/#other',
    '/strandwatch/?foo', '/strandwatch/api/status', '/dashboard']) {
  assert.equal(click(href), false);
}
assert.equal(click(links[1].href), true);
assert.equal(panel.style.inset, '48px 0px 0px 200px');
assert.equal(main.inert, true);
assert.equal(buttons.iframe.src, 'https://printer.test/strandwatch/?theme=dark&embedded=1#settings');
assert.equal(buttons.a.href, 'https://printer.test/strandwatch/?theme=dark#settings');
buttons.button.onclick();
assert.equal(panel, null);
assert.equal(main.inert, false);
dark = false;
assert.equal(click(links[0].href), true);
assert.equal(buttons.iframe.src, 'https://printer.test/strandwatch/?theme=light&embedded=1');
handlers.popstate();
assert.equal(panel, null);
shell.document.querySelector = () => null;
assert.equal(click(links[0].href), false);
console.log('StrandWatch panel smoke test passed');
