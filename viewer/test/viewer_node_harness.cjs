'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const REPO = path.resolve(__dirname, '..', '..');

function element(tag) {
  const node = {
    tagName: String(tag || '').toUpperCase(),
    children: [],
    options: [],
    dataset: {},
    style: { removeProperty() {} },
    className: '',
    hidden: false,
    value: '',
    placeholder: '',
    title: '',
    textContent: '',
    classList: {
      toggle() {},
      add() {},
      remove() {},
      contains() { return false; },
    },
    addEventListener() {},
    removeEventListener() {},
    setAttribute(name, value) { this[name] = value; },
    getAttribute(name) { return this[name] == null ? null : String(this[name]); },
    removeAttribute() {},
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren() { this.children = []; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    contains() { return false; },
    focus() {},
    select() {},
    scrollIntoView() {},
    getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; },
  };
  Object.defineProperty(node, 'innerHTML', {
    get() { return node._html; },
    set(value) { node._html = String(value); },
  });
  Object.defineProperty(node, 'textContent', {
    get() { return node._text || ''; },
    set(value) {
      node._text = value == null ? '' : String(value);
      node._html = node._text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    },
  });
  return node;
}

function documentStub() {
  const nodes = new Map();
  const doc = {
    documentElement: element('html'),
    body: element('body'),
    title: '',
    addEventListener() {},
    removeEventListener() {},
    createElement: (tag) => element(tag),
    createTextNode: (text) => ({ textContent: String(text) }),
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, element('div'));
      return nodes.get(id);
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  doc.documentElement.lang = 'en';
  return doc;
}

function loadTimelineViewer() {
  const document = documentStub();
  let databases = 0;
  const sandbox = {
    document,
    console,
    location: {
      hash: '',
      search: '',
      href: 'http://127.0.0.1:8000/statute-timeline.html',
      origin: 'http://127.0.0.1:8000',
      pathname: '/statute-timeline.html',
    },
    history: { replaceState() {} },
    localStorage: { getItem() { return null; }, setItem() {} },
    navigator: { language: 'en' },
    fetch() { return Promise.reject(new Error('manifest fetch disabled in node harness')); },
    URL,
    URLSearchParams,
    TextDecoder,
    TextEncoder,
    Map,
    Set,
    Uint8Array,
    Uint32Array,
    DataView,
    ArrayBuffer,
    AbortController,
    crypto: { subtle: null },
    setTimeout,
    clearTimeout,
    queueMicrotask,
    structuredClone,
    IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    requestAnimationFrame: callback => setTimeout(callback, 0),
    cancelAnimationFrame: clearTimeout,
  };
  sandbox.initSqlJs = async () => ({
    Database: function Database() {
      databases += 1;
      this.close = () => {};
      this.prepare = sql => {
        let params = [], rows = [], index = -1;
        return {
          bind(values) { params = values; },
          step() {
            if (index === -1) {
              if (sql.includes('sqlite_master')) rows = ['meta', 'transitions', 'checkpoints', 'content_blobs']
                .includes(params[0]) ? [{ 1: 1 }] : [];
              else if (sql === 'SELECT key, value FROM meta') rows = [
                { key: 'schema', value: '"transition-graph.v1"' },
                { key: 'change_dates', value: '["2000-01-01"]' },
              ];
              else if (sql.includes('FROM checkpoints')) rows = [{ date: '2000-01-01',
                tree_hash: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', active_node_count: 0 }];
            }
            index += 1; return index < rows.length;
          },
          getAsObject() { return rows[index]; },
          free() {},
        };
      };
    },
  });
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  sandbox.window.matchMedia = () => ({ matches: false, addEventListener() {} });
  sandbox.window.addEventListener = () => {};
  sandbox.window.removeEventListener = () => {};
  sandbox.window.scrollTo = () => {};
  sandbox.window.CSS = undefined;
  vm.createContext(sandbox);
  const i18n = fs.readFileSync(path.join(REPO, 'viewer/statute-timeline.i18n.js'), 'utf8');
  const main = fs.readFileSync(path.join(REPO, 'viewer/statute-timeline.js'), 'utf8');
  const bridge = `
    globalThis.__viewer = {
      manifestFromApi,
      normalizeManifestEntries,
      pickerEntryLabel,
      loadStatute,
      ensureExpressionCompare,
      sha256ArrayBuffer,
      originHtml() { return dataOriginHtml(); },
      dataOrigin() { return dataOriginInfo; },
      installManifest(entries) {
        manifest = entries.slice();
        manifestIdIndex = new Map();
        for (const entry of manifest) {
          manifestIdIndex.set(entry.statute_id, entry);
          for (const alias of entry.aliases || []) manifestIdIndex.set(alias, entry);
        }
        manifestPickerVisible = manifest.filter(entry => entry.picker_visible !== false);
        manifestPickerIndex = [];
        expressionGroups = new Map();
        statuteFamilies = [];
      },
      appHtml() { return document.getElementById('app').innerHTML; },
    };
  `;
  vm.runInContext(`${i18n}\n${main}\n${bridge}`, sandbox, { filename: 'statute-timeline.js' });
  sandbox.__viewer.databases = () => databases;
  return sandbox;
}

async function settleInitialManifestLoad() {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
}


module.exports = { loadTimelineViewer, settleInitialManifestLoad };
