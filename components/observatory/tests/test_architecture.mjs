// DOM and async-behavior checks; browser geometry and native fullscreen need visual QA.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const script = fs.readFileSync(new URL('../web/app.js', import.meta.url), 'utf8');
const html = fs.readFileSync(new URL('../web/index.html', import.meta.url), 'utf8');
const fixture = JSON.parse(fs.readFileSync(new URL('./fixtures/snapshot.json', import.meta.url), 'utf8'));
const diagrams = [['architecture', 'system-map.svg'], ['system', 'system-workspace.svg'], ['pathway', 'pathway-workspace.svg'], ['coding', 'coding-workspace.svg'], ['research', 'research-workspace.svg']];
const settle = () => new Promise(resolve => setImmediate(resolve));

function tagAttributes(tag, id) {
  const match = [...html.matchAll(new RegExp(`<${tag}\\b[^>]*>`, 'g'))]
    .find(item => new RegExp(`\\bid=["']${id}["']`).test(item[0]));
  assert.ok(match, `${tag}#${id} must exist in the delivered HTML`);
  return Object.fromEntries([...match[0].matchAll(/([\w-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g)]
    .slice(1).map(([, name, quoted, singleQuoted]) => [name, quoted ?? singleQuoted ?? '']));
}

function createHarness(hash = '#architecture', fullscreenEnabled = true) {
  const elements = new Map();
  const timers = new Map();
  const requests = [];
  const windowHandlers = new Map();
  const documentHandlers = new Map();
  const errors = [];
  let nextTimer = 1;
  let fullscreenFailure = null;
  let fullscreenRequests = 0;
  let fullscreenExits = 0;

  class Element {
    constructor() {
      Object.assign(this, {
        innerHTML: '', textContent: '', hidden: false, checked: false, disabled: false,
        clientWidth: 1000, offsetWidth: 190, style: {}, dataset: {}, attrs: {}, handlers: new Map(),
        classList: { toggle() {} },
      });
    }
    addEventListener(name, callback) {
      if (!this.handlers.has(name)) this.handlers.set(name, []);
      this.handlers.get(name).push(callback);
    }
    async emit(name, event = {}) {
      for (const callback of this.handlers.get(name) ?? []) await callback(event);
    }
    setAttribute(name, value) { this.attrs[name] = String(value); }
    removeAttribute(name) { delete this.attrs[name]; }
    getContext() { return new Proxy({}, { get: () => () => {}, set: () => true }); }
    getBoundingClientRect() { return { left: 0, top: 0, width: this.clientWidth }; }
    async requestFullscreen() {
      fullscreenRequests += 1;
      if (fullscreenFailure) throw fullscreenFailure;
      document.fullscreenElement = this;
      await emit(documentHandlers, 'fullscreenchange');
    }
  }
  function element(selector) {
    if (!elements.has(selector)) elements.set(selector, new Element());
    return elements.get(selector);
  }
  function on(handlers, name, callback) {
    if (!handlers.has(name)) handlers.set(name, []);
    handlers.get(name).push(callback);
  }
  async function emit(handlers, name) {
    for (const callback of handlers.get(name) ?? []) await callback();
  }
  const nav = ['overview', 'activity', ...diagrams.map(([id]) => id)].map(page => {
    const link = new Element();
    link.dataset.page = page;
    return link;
  });
  const document = {
    fullscreenEnabled,
    fullscreenElement: null,
    querySelector: element,
    querySelectorAll: selector => selector === '[data-page]' ? nav : [],
    getElementById: id => elements.get('#' + id),
    addEventListener: (name, callback) => on(documentHandlers, name, callback),
    async exitFullscreen() {
      fullscreenExits += 1;
      document.fullscreenElement = null;
      await emit(documentHandlers, 'fullscreenchange');
    },
  };
  for (const [id] of diagrams) {
    element(`#${id}-fullscreen`).attrs = tagAttributes('button', `${id}-fullscreen`);
  }
  const location = { hash };
  const context = vm.createContext({
    document, location, console: { ...console, error: (...args) => errors.push(args) }, Intl, Date, Map, Set, Math, Number, Array, String, JSON, AbortSignal,
    window: { devicePixelRatio: 1, addEventListener: (name, callback) => on(windowHandlers, name, callback) },
    ResizeObserver: class { observe() {} },
    setInterval(callback, delay) {
      const id = nextTimer++;
      timers.set(id, { callback, delay });
      return id;
    },
    clearInterval(id) { timers.delete(id); },
    fetch(url) {
      return new Promise((resolve, reject) => requests.push({ url, resolve, reject }));
    },
  });
  vm.runInContext(script, context);
  return {
    element, document, nav, requests, timers, errors,
    evaluate: code => vm.runInContext(code, context),
    async navigate(nextHash) {
      location.hash = nextHash;
      await emit(windowHandlers, 'hashchange');
      await settle();
    },
    summaryTimers: () => [...timers.values()].filter(timer => timer.delay === 15000),
    async resolveRequest(index, data = fixture) {
      requests[index].resolve({ ok: true, json: async () => structuredClone(data) });
      await settle();
    },
    async rejectRequest(index) {
      requests[index].reject(new Error('summary unavailable'));
      await settle();
    },
    failFullscreen(error) { fullscreenFailure = error; },
    fullscreenCounts: () => ({ requests: fullscreenRequests, exits: fullscreenExits }),
    async escapeFullscreen() {
      document.fullscreenElement = null;
      await emit(documentHandlers, 'fullscreenchange');
    },
  };
}

for (const [id, filename] of diagrams) {
  const hash = `#${id}`;
  const section = `#${id}-page`;
  const button = `#${id}-fullscreen`;
  const status = `#${id}-status`;
  const other = id === 'architecture' ? 'system' : 'architecture';
  const image = tagAttributes('img', `${id}-map`);
  const download = tagAttributes('a', `${id}-download`);
  tagAttributes('section', `${id}-page`);
  const prefix = 'data:image/svg+xml;base64,';
  assert.ok(image.src.startsWith(prefix), `${id}: SVG must be embedded`);
  assert.equal(download.href, image.src, `${id}: export must use the displayed SVG`);
  assert.ok(Object.hasOwn(download, 'download'));
  assert.deepEqual(Buffer.from(image.src.slice(prefix.length), 'base64'),
    fs.readFileSync(new URL(`../web/${filename}`, import.meta.url)), `${id}: source bytes must be preserved`);

  if (['pathway', 'coding', 'research'].includes(id)) {
    const standalone = fs.readFileSync(new URL(`../web/${filename.replace('.svg', '.html')}`, import.meta.url), 'utf8');
    const drawing = standalone.slice(standalone.indexOf('<svg'), standalone.lastIndexOf('</svg>') + 6);
    assert.equal(drawing.trimEnd(), fs.readFileSync(new URL(`../web/${filename}`, import.meta.url), 'utf8').trimEnd(), `${id}: standalone HTML must preserve the complete SVG, including nested viewports`);
  }

  const direct = createHarness(hash);
  await settle();
  assert.equal(direct.evaluate('page'), id);
  assert.equal(direct.element(section).hidden, false);
  for (const hidden of ['overview', 'activity', ...diagrams.filter(([otherId]) => otherId !== id).map(([otherId]) => otherId)]) assert.equal(direct.element(`#${hidden}-page`).hidden, true);
  for (const hidden of ['#source-banner', '.page-heading', '.page-footer']) assert.equal(direct.element(hidden).hidden, true);
  assert.equal(direct.element('#mode-pill').textContent, '静态图示');
  assert.equal(direct.requests.length, 0, `${id}: direct hash must not request a summary`);
  assert.equal(direct.summaryTimers().length, 0);
  direct.evaluate('refresh()');
  await settle();
  assert.equal(direct.requests.length, 0);
  assert.equal(direct.nav.find(link => link.dataset.page === id).attrs['aria-current'], 'page');

  await direct.navigate('#overview');
  assert.equal(direct.requests.length, 1, `${id}: returning to data must refresh immediately`);
  assert.equal(direct.summaryTimers().length, 1);
  for (const shown of ['#source-banner', '.page-heading', '.page-footer']) assert.equal(direct.element(shown).hidden, false);
  await direct.resolveRequest(0);
  assert.match(direct.element('#fleet').innerHTML, /系统员/);
  assert.notEqual(direct.element('#mode-pill').textContent, '静态图示');
  direct.summaryTimers()[0].callback();
  assert.equal(direct.requests.length, 2);
  await direct.resolveRequest(1);
  await direct.navigate(hash);
  assert.equal(direct.summaryTimers().length, 0);
  await direct.navigate('#activity');
  assert.equal(direct.requests.length, 3);
  assert.equal(direct.summaryTimers().length, 1, 'repeated visits must not duplicate the poll');
  await direct.resolveRequest(2);

  for (const outcome of ['success', 'failure']) {
    const pending = createHarness('#overview');
    await pending.navigate(hash);
    assert.equal(pending.summaryTimers().length, 0);
    if (outcome === 'success') await pending.resolveRequest(0);
    else await pending.rejectRequest(0);
    assert.equal(pending.element('#mode-pill').textContent, '静态图示');
    assert.equal(pending.element('#source-banner').hidden, true);
    assert.equal(pending.element(section).hidden, false);
  }

  const full = createHarness(hash);
  assert.equal(full.element(button).hidden, false);
  await full.element(button).emit('click');
  assert.equal(full.document.fullscreenElement, full.element(section));
  assert.equal(full.element(button).attrs['aria-pressed'], 'true');
  await full.element(button).emit('click');
  assert.equal(full.document.fullscreenElement, null);
  assert.equal(full.fullscreenCounts().exits, 1);
  await full.element(button).emit('click');
  await full.escapeFullscreen();
  assert.equal(full.element(button).attrs['aria-pressed'], 'false');
  await full.element(button).emit('click');
  await full.navigate(`#${other}`);
  assert.equal(full.document.fullscreenElement, null, 'switching diagrams must exit the old fullscreen section');
  assert.equal(full.element(section).hidden, true);
  assert.equal(full.element(`#${other}-page`).hidden, false);
  assert.equal(full.element(button).attrs['aria-pressed'], 'false');
  assert.equal(full.requests.length, 0, 'switching diagrams must not read a summary');
  assert.equal(full.summaryTimers().length, 0);
  await full.navigate('#overview');
  assert.equal(full.requests.length, 1);
  assert.equal(full.summaryTimers().length, 1);
  await full.resolveRequest(0);

  const denied = createHarness(hash);
  denied.failFullscreen(new Error('fullscreen denied'));
  await denied.element(button).emit('click');
  assert.equal(denied.document.fullscreenElement, null);
  assert.equal(denied.element(button).attrs['aria-pressed'], 'false');
  assert.match(denied.element(status).textContent, /全屏|fullscreen|拒绝|失败/i);
  assert.equal(denied.errors.length, 1);
  denied.failFullscreen(null);
  await denied.element(button).emit('click');
  assert.equal(denied.document.fullscreenElement, denied.element(section));
  assert.equal(denied.element(status).textContent, '');
  const unsupported = createHarness(hash, false);
  assert.equal(unsupported.element(button).hidden, true);
  assert.equal(unsupported.element(section).hidden, false);
}

console.log('All static diagrams passed: direct hashes, summary polling and in-flight isolation, canonical SVG exports, fullscreen enter/exit/Escape/refusal, and switching diagrams. Browser layout and native fullscreen still need visual QA.');

