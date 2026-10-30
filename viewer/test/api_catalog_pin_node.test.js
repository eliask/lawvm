// Node harness for API catalog population and pinned-artifact digest checks.
// Run: node --test viewer/test/api_catalog_pin_node.test.js

'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const REPO = path.resolve(__dirname, '..', '..');
const ADVERTISED = 'rel-advertised';
const EXPECTED = 'ab'.repeat(32);
const BYTES = Uint8Array.from([1, 2, 3, 4]);
const ACTUAL = crypto.createHash('sha256').update(BYTES).digest('hex');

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
  };
  sandbox.initSqlJs = async () => ({
    Database: function Database() {
      databases += 1;
      this.close = () => {};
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

function jsonResponse(body, releaseId) {
  return {
    ok: true,
    headers: { get(name) { return name === 'X-LawVM-Release-Id' ? releaseId || null : null; } },
    json: async () => body,
  };
}

function bytesResponse() {
  return {
    ok: true,
    headers: { get() { return null; } },
    arrayBuffer: async () => BYTES.buffer.slice(BYTES.byteOffset, BYTES.byteOffset + BYTES.byteLength),
  };
}

function pinnedEntry(extra) {
  return {
    statute_id: '1999/1',
    title: 'Pinned',
    db: 'http://127.0.0.1:9000/v1/exports/tg-1999-1/download',
    lang: 'en',
    jurisdiction: 'fi',
    api_base: 'http://127.0.0.1:9000',
    api_release_id: ADVERTISED,
    export_id: 'tg-1999-1',
    artifact_sha256: EXPECTED,
    artifact_size_bytes: BYTES.byteLength,
    availability: 'available',
    picker_visible: true,
    ...extra,
  };
}

test('catalog keeps residual and invalid rows, and omits work that was never present', async () => {
  const sandbox = loadTimelineViewer();
  const urls = [];
  sandbox.fetch = async (url) => {
    urls.push(String(url));
    if (String(url).endsWith('/v1/exports')) {
      return jsonResponse({
        schema: 'lawvm.exports.v1',
        release: { release_id: ADVERTISED, immutable: true },
        data: {
          artifacts: [
            {
              export_id: 'tg-1999-1',
              kind: 'transition_graph',
              work_id: '1999/1',
              title: 'Readable',
              schema: 'transition-graph.v1',
              download_path: '/v1/exports/tg-1999-1/download',
              sha256: ACTUAL,
            },
            {
              export_id: 'tg-1999-2',
              kind: 'transition_graph',
              work_id: '1999/2',
              title: 'Broken descriptor',
              schema: 'transition-graph.v1',
              download_path: '/v1/exports/tg-1999-2/download',
              sha256: 'not-a-digest',
            },
            {
              export_id: 'fam-bad',
              kind: 'statute_family_graph',
              work_id: 'family-bad',
              title: 'Unreadable family',
              schema: 'statute-family-graph.v1',
              download_path: '/v1/exports/fam-bad/download',
              sha256: 'also-not-a-digest',
            },
          ],
          residuals: [{
            export_id: 'tg-1999-3',
            work_id: '1999/3',
            rule_id: 'api.export_unreadable',
            detail: 'could not stat',
          }],
        },
      }, ADVERTISED);
    }
    throw new Error(`unexpected ${url}`);
  };
  const entries = await sandbox.__viewer.manifestFromApi('http://127.0.0.1:9000', {});
  const normalized = sandbox.__viewer.normalizeManifestEntries(entries);
  const ids = Array.from(normalized.entries, entry => String(entry.statute_id));
  assert.equal(ids.join('|'), '1999/1|1999/2|family-bad|1999/3');
  assert.equal(normalized.entries[0].availability, 'available');
  assert.equal(normalized.entries[0].api_release_development, false);
  assert.equal(normalized.entries[1].availability, 'unavailable');
  assert.equal(normalized.entries[1].catalog_row, 'artifact');
  assert.equal(normalized.entries[2].availability, 'unavailable');
  assert.equal(normalized.entries[3].availability, 'unavailable');
  assert.equal(normalized.entries[3].catalog_row, 'residual');
  assert.equal(normalized.entries[3].unavailable_reason, 'could not stat');
  assert.equal(normalized.idIndex.get('1900/1'), undefined);
  assert.match(sandbox.__viewer.pickerEntryLabel(normalized.entries[3]), /\[unavailable\]/);
  assert.equal(sandbox.__viewer.pickerEntryLabel(normalized.entries[0]).includes('[unavailable]'), false);
  assert.equal(urls.some(url => url.endsWith('/v1/regimes')), false);
});

test('a residuals-only catalog is not an empty catalog', async () => {
  const sandbox = loadTimelineViewer();
  sandbox.fetch = async () => jsonResponse({
    schema: 'lawvm.exports.v1',
    release: { release_id: 'dev', immutable: false },
    data: {
      artifacts: [],
      residuals: [{ export_id: 'tg-missing', work_id: '1889/1', detail: 'missing bytes' }],
    },
  }, 'dev');
  const entries = await sandbox.__viewer.manifestFromApi('http://127.0.0.1:9000', {});
  assert.equal(entries.length, 1);
  assert.equal(String(entries[0].statute_id), '1889/1');
  assert.equal(entries[0].availability, 'unavailable');
  assert.equal(entries[0].api_release_development, true);
});

test('a stale pinned descriptor is not installed as the advertised release', async () => {
  const sandbox = loadTimelineViewer();
  await settleInitialManifestLoad();
  const api = sandbox.__viewer;
  const entry = pinnedEntry();
  api.installManifest([entry]);
  sandbox.fetch = async () => bytesResponse();
  await api.loadStatute(entry.statute_id);
  assert.equal(api.databases(), 0);
  assert.match(api.appHtml(), /SHA-256 mismatch/);
  assert.notEqual(api.dataOrigin().releaseId, ADVERTISED);
  assert.notEqual(api.dataOrigin().artifactSha256, EXPECTED);
  assert.equal(api.originHtml().includes(ADVERTISED), false);
  assert.equal(api.originHtml().includes(EXPECTED), false);

  sandbox.fetch = async () => bytesResponse();
  await assert.rejects(() => api.ensureExpressionCompare(entry), /SHA-256 mismatch/);
  assert.equal(api.databases(), 0);
  assert.notEqual(api.dataOrigin().releaseId, ADVERTISED);
});

test('a matching pin still opens as the advertised release', async () => {
  const sandbox = loadTimelineViewer();
  await settleInitialManifestLoad();
  const api = sandbox.__viewer;
  const entry = pinnedEntry({ artifact_sha256: ACTUAL });
  api.installManifest([entry]);
  sandbox.fetch = async () => bytesResponse();
  await api.loadStatute(entry.statute_id);
  assert.equal(api.databases(), 1);
  assert.equal(api.dataOrigin().kind, 'api');
  assert.equal(api.dataOrigin().releaseId, ADVERTISED);
  assert.equal(api.dataOrigin().artifactSha256, ACTUAL);
  assert.match(api.originHtml(), new RegExp(ADVERTISED));
});

test('development mode opens mismatched bytes as the actual digest, not the advertised release', async () => {
  const sandbox = loadTimelineViewer();
  await settleInitialManifestLoad();
  const api = sandbox.__viewer;
  const entry = pinnedEntry({ api_release_development: true });
  api.installManifest([entry]);
  sandbox.fetch = async () => bytesResponse();
  await api.loadStatute(entry.statute_id);
  assert.equal(api.databases(), 1);
  const origin = api.dataOrigin();
  assert.equal(origin.kind, 'api-unverified');
  assert.equal(origin.unverified, true);
  assert.equal(origin.releaseId, null);
  assert.equal(origin.artifactSha256, ACTUAL);
  const html = api.originHtml();
  assert.equal(html.includes(ADVERTISED), false);
  assert.equal(html.includes(EXPECTED), false);
  assert.equal(html.includes(ACTUAL.slice(0, 12)), true);
  assert.equal(html.includes(ACTUAL), true);

  const pair = pinnedEntry({
    statute_id: '1999/1~sv',
    api_release_development: true,
    api_release_id: 'pair-advertised',
  });
  api.installManifest([entry, pair]);
  const before = api.dataOrigin();
  sandbox.fetch = async () => bytesResponse();
  await assert.rejects(
    () => api.ensureExpressionCompare(pair),
    (error) => !/SHA-256 mismatch/.test(String(error && error.message)),
  );
  assert.equal(api.databases(), 2);
  assert.equal(api.dataOrigin().releaseId, before.releaseId);
  assert.equal(api.dataOrigin().artifactSha256, ACTUAL);
  assert.equal(api.originHtml().includes('pair-advertised'), false);
});

test('an unavailable catalog row is listed and is not loaded as a missing work', async () => {
  const sandbox = loadTimelineViewer();
  await settleInitialManifestLoad();
  const api = sandbox.__viewer;
  let fetched = 0;
  sandbox.fetch = async () => {
    fetched += 1;
    return bytesResponse();
  };
  const unavailable = {
    statute_id: '1999/3',
    title: 'Missing bytes',
    availability: 'unavailable',
    unavailable_reason: 'could not stat',
    catalog_row: 'residual',
    db: null,
    picker_visible: true,
    lang: 'en',
    jurisdiction: 'fi',
  };
  api.installManifest([unavailable]);
  await api.loadStatute('1900/1');
  assert.match(api.appHtml(), /Statute not found in manifest/);
  await api.loadStatute(unavailable.statute_id);
  assert.match(api.appHtml(), /could not stat/);
  assert.equal(api.appHtml().includes('Statute not found in manifest'), false);
  assert.equal(fetched, 0);
  assert.equal(api.databases(), 0);
  await assert.rejects(() => api.ensureExpressionCompare(unavailable), /could not stat/);
  assert.equal(api.databases(), 0);
});
