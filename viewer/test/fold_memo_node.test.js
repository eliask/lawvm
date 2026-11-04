// Node harness for the statute-timeline fold memo and the law-pane join.
// No browser and no HTTP server: the viewer scripts run against a document stub.
// Run: node --test viewer/test/fold_memo_node.test.js

'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const REPO = path.resolve(__dirname, '..', '..');

function element(tag) {
  const node = {
    tagName: String(tag || '').toUpperCase(),
    children: [],
    dataset: {},
    style: {},
    className: '',
    options: [],
    hidden: false,
    value: '',
    placeholder: '',
    title: '',
    textContent: '',
    _html: '',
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
    history: {
      replaceState(_state, _title, url) {
        if (typeof url === 'string') sandbox.location.hash = url;
      },
    },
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
    AbortController,
    crypto: { subtle: null },
    setTimeout,
    clearTimeout,
    IntersectionObserver: class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
    queueMicrotask,
    structuredClone,
  };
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
      foldAt,
      allFolds,
      changeIndex,
      addrComponent,
      orderedBodyHtml,
      childrenWithGhostsHtml,
      renderDoc,
      selectDate,
      applyPermalink,
      loadStatute,
      installHash(fn) { reproducibleTreeHash = fn; },
      installManifest(entries) {
        manifest = entries.slice();
        manifestIdIndex = new Map();
        for (const entry of manifest) {
          manifestIdIndex.set(entry.statute_id, entry);
          for (const alias of entry.aliases || []) manifestIdIndex.set(alias, entry);
        }
      },
      setStatute(statuteId) { currentStatuteId = statuteId; },
      setCheckpoint(date, treeHash) {
        checkpointByDate[date] = { tree_hash: treeHash, active_node_count: 0 };
      },
      setSourceGap(date, rows) { sourceGapsByDate.set(date, rows); },
      treeHash() { return curTreeHash; },
      verification() { return curVerificationStatus; },
      state() {
        return {
          allFoldsMemo,
          changeIdxCache,
          changeIdxPartial,
          laterFoldFailure,
          ghostsByParent,
          ghostsDateIdx,
        };
      },
      reset(dates, rows) {
        changeDates = dates.slice();
        transitions = rows.slice();
        allFoldsMemo = null;
        changeIdxCache = null;
        changeIdxPartial = null;
        laterFoldFailure = null;
        ghostsByParent = null;
        ghostsDateIdx = -1;
        blobCache = {};
        initialLive = new Map();
        initialStateAvailable = false;
        curDateIdx = 0;
        curLive = new Map();
        curTombstoned = new Map();
        prevLive = new Map();
        activeFamilyGraph = null;
        familyOriginPoint = null;
        sourceById = {};
      },
      rememberBlob(hash, node) { blobCache[hash] = node; },
      setCurDateIdx(idx) { curDateIdx = idx; },
      setLive(live, tomb) {
        curLive = live;
        curTombstoned = tomb || new Map();
      },
      pokeMemo(memo) { allFoldsMemo = memo; },
    };
  `;
  vm.runInContext(`${i18n}\n${main}\n${bridge}`, sandbox, { filename: 'statute-timeline.js' });
  return sandbox;
}

function sectionNode(label, text) {
  const children = [];
  if (text) children.push({ kind: 'text', text });
  return { kind: 'section', label, children };
}

test('a later empty post_hash does not publish a partial fold memo', async () => {
  const sandbox = loadTimelineViewer();
  await Promise.resolve();
  const api = sandbox.__viewer;
  const early = '2020-01-01';
  const middle = '2020-03-01';
  const later = '2020-06-01';
  api.reset([early, middle, later], [
    {
      effective_date: early,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: '',
      post_hash: 'a'.repeat(64),
      transition_id: 't-early',
      sequence: 1,
    },
    {
      effective_date: middle,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: 'a'.repeat(64),
      post_hash: 'b'.repeat(64),
      transition_id: 't-middle',
      sequence: 2,
    },
    {
      effective_date: later,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: 'b'.repeat(64),
      post_hash: '',
      transition_id: 't-later',
      sequence: 3,
    },
  ]);
  api.rememberBlob('a'.repeat(64), sectionNode('1', 'Alpha'));
  api.rememberBlob('b'.repeat(64), sectionNode('1', 'Beta'));

  const earlyFold = api.foldAt(early);
  assert.equal(earlyFold.live.get('chapter:1'), 'a'.repeat(64));
  assert.equal(earlyFold.tombstoned.has('chapter:1'), false);

  assert.throws(() => api.foldAt(later), /empty post_hash on set_subtree/);
  assert.equal(api.state().allFoldsMemo, null);

  assert.throws(() => api.allFolds(), /empty post_hash on set_subtree/);
  assert.equal(api.state().allFoldsMemo, null, 'throw must not publish a partial memo');
  assert.throws(() => api.allFolds(), /empty post_hash on set_subtree/);
  assert.equal(api.state().allFoldsMemo, null, 'the next allFolds call refolds');

  const indexed = api.changeIndex();
  assert.equal(api.state().allFoldsMemo, null);
  assert.equal(api.state().changeIdxCache, null, 'a failed all-dates fold is not a complete change index');
  assert.ok(indexed.get('chapter:1').some(event => event.idx === 0 && event.kind === 'added'));
  assert.equal(
    indexed.get('chapter:1').some(event => event.idx === 1 && event.kind === 'changed'),
    true,
  );
  assert.equal(
    indexed.get('chapter:1').some(event => event.idx === 2),
    false,
    'the bad later date is not invented as a badge event',
  );
  assert.match(api.state().laterFoldFailure.message, /empty post_hash/);
  assert.equal(api.changeIndex(), indexed, 'later badge reads reuse the prefix without an empty index');
  api.setCurDateIdx(1);
  api.setLive(api.foldAt(middle).live, api.foldAt(middle).tombstoned);
  api.renderDoc();
  const docHtml = sandbox.document.getElementById('doc').innerHTML;
  assert.match(docHtml, /empty post_hash/);
  assert.match(docHtml, /chg-badge/);
  assert.equal(docHtml.includes('tombstone'), false);

  const removed = api.foldAt(early);
  assert.equal(removed.tombstoned.has('chapter:1'), false);

  api.reset([early], [
    {
      effective_date: early,
      action: 'delete_subtree',
      target_address: 'chapter:1',
      pre_hash: '',
      post_hash: '',
      transition_id: 't-del',
      sequence: 1,
    },
  ]);
  const repeal = api.foldAt(early);
  assert.equal(repeal.live.has('chapter:1'), false);
  assert.equal(repeal.tombstoned.has('chapter:1'), true);

  api.reset([early, later], [
    {
      effective_date: early,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: '',
      post_hash: 'a'.repeat(64),
      transition_id: 't-early',
      sequence: 1,
    },
    {
      effective_date: later,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: 'a'.repeat(64),
      post_hash: 'b'.repeat(64),
      transition_id: 't-fixed',
      sequence: 2,
    },
  ]);
  api.rememberBlob('a'.repeat(64), sectionNode('1', 'Alpha'));
  api.rememberBlob('b'.repeat(64), sectionNode('1', 'Beta'));
  const memo = api.allFolds();
  assert.equal(memo[early].live.get('chapter:1'), 'a'.repeat(64));
  assert.equal(memo[later].live.get('chapter:1'), 'b'.repeat(64));
  assert.equal(api.allFolds(), memo, 'a complete memo is reused');
  const events = Array.from(api.changeIndex().get('chapter:1'), event => event.kind);
  assert.deepEqual(events, ['added', 'changed']);
});

test('a hole in the fold map does not become an empty badge cache', () => {
  const sandbox = loadTimelineViewer();
  const api = sandbox.__viewer;
  const early = '2020-01-01';
  const later = '2020-06-01';
  api.reset([early, later], []);
  api.pokeMemo({
    [early]: { live: new Map([['chapter:1', 'a'.repeat(64)]]), tombstoned: new Map(), failures: [] },
  });
  api.rememberBlob('a'.repeat(64), sectionNode('1', 'Alpha'));
  assert.throws(() => api.changeIndex(), /incomplete fold memo at 2020-06-01/);
  assert.equal(api.state().changeIdxCache, null);
  assert.equal(api.state().changeIdxPartial, null);
  assert.throws(() => api.changeIndex(), /incomplete fold memo/);
  assert.equal(api.state().changeIdxCache, null);
});

test('selectDate still shows the fold-fail box for the selected date', async () => {
  const sandbox = loadTimelineViewer();
  await Promise.resolve();
  const api = sandbox.__viewer;
  const date = '2020-01-01';
  api.reset([date], [
    {
      effective_date: date,
      action: 'set_subtree',
      target_address: 'chapter:1',
      pre_hash: '',
      post_hash: null,
      transition_id: 't-null',
      sequence: 1,
    },
  ]);
  await api.selectDate(0);
  const view = sandbox.document.getElementById('view');
  const slot = sandbox.document.getElementById('verify-slot');
  assert.match(view.innerHTML, /error-box/);
  assert.match(view.innerHTML, /empty post_hash/);
  assert.match(slot.innerHTML, /foldFail|Fold failure|Taittovirhe|Vikningsfel/);
  assert.equal(api.state().allFoldsMemo, null);
});

test('an older date selection cannot verify the date now on screen', async () => {
  const sandbox = loadTimelineViewer();
  await Promise.resolve();
  const api = sandbox.__viewer;
  const older = '2024-01-01';
  const newer = '2025-01-01';
  const olderHash = 'a'.repeat(64);
  const newerHash = 'b'.repeat(64);
  api.reset([older, newer], []);
  api.setStatute('2024/1');
  api.setCheckpoint(older, olderHash);
  api.setSourceGap(newer, [{ code: 'viewer.expression_work_clock_checkpoint_gap.v1', source_id: 'gap' }]);
  const pending = [];
  api.installHash(() => new Promise((resolve) => pending.push(resolve)));

  const first = api.selectDate(0);
  const second = api.selectDate(1);
  assert.equal(pending.length, 2);
  pending[1](newerHash);
  await second;
  pending[0](olderHash);
  await first;

  const slot = sandbox.document.getElementById('verify-slot');
  const shownDate = sandbox.document.getElementById('sel-date');
  assert.equal(shownDate.textContent, newer);
  assert.match(slot.innerHTML, /verify-unavailable/);
  assert.doesNotMatch(slot.innerHTML, /verify-ok/);
  assert.equal(api.treeHash(), newerHash);
  assert.equal(api.verification(), 'unavailable');
  const permalink = new URLSearchParams(sandbox.location.hash.slice(1));
  assert.equal(permalink.get('d'), newer);
  assert.equal(permalink.get('h'), newerHash.slice(0, 16));
});

async function settleStartupManifestFailure() {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
}

// selectDate is called with no loadGeneration, matching the scrubber and
// other callers that do not pass the optional guard.
async function staleSelectionAcrossLoad(sandbox, statuteId, entries) {
  const api = sandbox.__viewer;
  const date = '2024-01-01';
  const treeHash = 'c'.repeat(64);
  api.reset([date], []);
  api.setStatute('2024/1');
  api.setCheckpoint(date, treeHash);
  const pending = [];
  api.installHash(() => new Promise((resolve) => pending.push(resolve)));
  api.installManifest(entries);
  sandbox.location.hash = '#s=2024%2F1&m=law';
  const selection = api.selectDate(0);
  const loaded = api.loadStatute(statuteId);
  assert.equal(pending.length, 1);
  pending[0](treeHash);
  await selection;
  await loaded;
  return { api, date, treeHash };
}

test('a date selection cannot publish the previous work onto an unavailable work', async () => {
  const sandbox = loadTimelineViewer();
  await settleStartupManifestFailure();
  const { api, date, treeHash } = await staleSelectionAcrossLoad(sandbox, '1999/3', [{
    statute_id: '1999/3',
    title: 'Missing bytes',
    availability: 'unavailable',
    unavailable_reason: 'could not stat',
    db: null,
    picker_visible: true,
    lang: 'en',
    jurisdiction: 'fi',
  }]);
  const slot = sandbox.document.getElementById('verify-slot');
  const app = sandbox.document.getElementById('app');
  const permalink = new URLSearchParams(sandbox.location.hash.slice(1));
  assert.match(app.innerHTML, /could not stat/);
  assert.equal(slot.innerHTML.includes('verify-ok'), false);
  assert.equal(api.verification(), 'fail');
  assert.equal(api.treeHash(), '');
  assert.equal(sandbox.location.hash, '#s=2024%2F1&m=law');
  assert.notEqual(permalink.get('s'), '1999/3');
  assert.notEqual(permalink.get('d'), date);
  assert.notEqual(permalink.get('h'), treeHash.slice(0, 16));
});

test('a permalink selection without a load generation cannot publish onto an unavailable work', async () => {
  const sandbox = loadTimelineViewer();
  await settleStartupManifestFailure();
  const api = sandbox.__viewer;
  const date = '2024-01-01';
  const treeHash = 'd'.repeat(64);
  api.reset([date], []);
  api.setStatute('2024/1');
  api.setCheckpoint(date, treeHash);
  const pending = [];
  api.installHash(() => new Promise((resolve) => pending.push(resolve)));
  api.installManifest([{
    statute_id: '1999/3',
    title: 'Missing bytes',
    availability: 'unavailable',
    unavailable_reason: 'could not stat',
    db: null,
    picker_visible: true,
    lang: 'en',
    jurisdiction: 'fi',
  }]);
  sandbox.location.hash = '#s=2024%2F1&m=law';
  const selection = api.applyPermalink({ statute: '2024/1', mode: 'law', date });
  const loaded = api.loadStatute('1999/3');
  assert.equal(pending.length, 1);
  pending[0](treeHash);
  await selection;
  await loaded;
  const slot = sandbox.document.getElementById('verify-slot');
  const app = sandbox.document.getElementById('app');
  assert.match(app.innerHTML, /could not stat/);
  assert.equal(slot.innerHTML.includes('verify-ok'), false);
  assert.equal(api.verification(), 'fail');
  assert.equal(api.treeHash(), '');
  assert.equal(sandbox.location.hash, '#s=2024%2F1&m=law');
});

test('a date selection cannot publish after a missing-work load returns', async () => {
  const sandbox = loadTimelineViewer();
  await settleStartupManifestFailure();
  const { api, date, treeHash } = await staleSelectionAcrossLoad(sandbox, '1900/1', []);
  const slot = sandbox.document.getElementById('verify-slot');
  const app = sandbox.document.getElementById('app');
  const permalink = new URLSearchParams(sandbox.location.hash.slice(1));
  assert.match(app.innerHTML, /Statute not found in manifest/);
  assert.equal(slot.innerHTML.includes('verify-ok'), false);
  assert.equal(api.verification(), 'fail');
  assert.equal(api.treeHash(), '');
  assert.equal(sandbox.location.hash, '#s=2024%2F1&m=law');
  assert.notEqual(permalink.get('d'), date);
  assert.notEqual(permalink.get('h'), treeHash.slice(0, 16));
});

test('law-pane body join keeps order and does not mint an address from an empty label', async () => {
  const sandbox = loadTimelineViewer();
  await Promise.resolve();
  const api = sandbox.__viewer;
  api.reset([], []);
  assert.equal(api.addrComponent({ kind: 'section', label: '', children: [] }), null);
  assert.equal(api.addrComponent({ kind: 'section', label: '   ', children: [{ kind: 'num', text: '' }] }), null);

  const unlabeled = { kind: 'paragraph', label: '', children: [{ kind: 'text', text: 'No label' }] };
  const two = sectionNode('2', 'Two');
  const one = sectionNode('1', 'One');
  const chapter = {
    kind: 'chapter',
    label: '1',
    text: 'Cross',
    children: [
      { kind: 'intro', text: 'Lead' },
      unlabeled,
      two,
    ],
  };
  const html = api.orderedBodyHtml('chapter:1', chapter, 0, new Map(), null);
  assert.match(html, /class="prov-text content"/);
  assert.match(html, /class="prov-text intro"/);
  const leadAt = html.indexOf('Lead');
  const unlabeledAt = html.indexOf('No label');
  const twoAt = html.indexOf('Two');
  assert.ok(leadAt >= 0 && unlabeledAt > leadAt && twoAt > unlabeledAt);
  assert.equal(html.includes('section:1'), false);
  assert.equal(html.includes('section:0'), false);
  assert.match(html, /data-addr="chapter:1\/section:2"/);

  const sorted = api.childrenWithGhostsHtml('chapter:1', [
    { child: two, childAddr: 'chapter:1/section:2' },
    { child: one, childAddr: 'chapter:1/section:1' },
  ], 0, new Map(), null);
  assert.ok(sorted.indexOf('chapter:1/section:1') < sorted.indexOf('chapter:1/section:2'));

  const sourceOrder = api.childrenWithGhostsHtml('chapter:1', [
    { child: unlabeled, childAddr: null },
    { child: two, childAddr: 'chapter:1/section:2' },
  ], 0, new Map(), null);
  assert.ok(sourceOrder.indexOf('No label') < sourceOrder.indexOf('Two'));
  assert.equal(sourceOrder.includes('section:1'), false);
});

function renderTreeOracle(node, pack, edgesByAddr, depth, deps) {
  const asOf = deps.STATE.asOf;
  let html = '';
  const kids = Array.from(node.children.values());
  for (const child of kids) {
    const hasKids = child.children.size > 0;
    const kindLabel = deps.KIND_LABEL[child.kind] || child.kind;
    const text = pack.textAt(child.addr, asOf);
    const edges = edgesByAddr.get(child.addr) || [];
    const life = pack.lifecycle(child.addr);
    const isGhost = !text && !hasKids && life.repealedAt
      && deps.lawvmCmpDate(life.repealedAt, deps.effectiveDate()) <= 0
      && pack.versionAt(child.addr, asOf) === null;
    const changeBadge = deps.timeBadge(pack, child.addr, life);
    const histBtn = life.transitions.length
      ? `<button class="hist-btn has-hist" data-addr="${deps.escAttr(child.addr)}" title="Pykälän muutoshistoria">⧖</button>`
      : '';
    if (isGhost) {
      html += `<div class="node kind-${deps.escAttr(child.kind)} tombstone" data-depth="${depth}" data-addr="${deps.escAttr(child.addr)}" data-ghost="1">`;
      html += `<div class="node-row clk spyable" data-addr="${deps.escAttr(child.addr)}">`;
      html += `<span class="node-toggle leaf"></span>`;
      html += `<span class="node-label">${deps.escHtml(kindLabel)} ${deps.escHtml(child.label)}</span>`;
      html += `<span class="changed-tag changed-tag-removed">kumottu ${deps.escHtml(life.repealedAt)}</span>`;
      html += changeBadge + histBtn;
      html += `</div>`;
      html += `<div class="node-body"><div class="pblock ghost-line"><em>Pykälä kumottu/rauennut ${deps.escHtml(life.repealedAt)}.</em></div></div></div>`;
      continue;
    }
    const changedNow = asOf && life.transitions.some((row) => row.effective_date === asOf);
    const cls = 'node kind-' + child.kind + (changedNow ? ' changed' : '');
    html += `<div class="${deps.escAttr(cls)}" data-depth="${depth}" data-addr="${deps.escAttr(child.addr)}">`;
    html += `<div class="node-row clk spyable" data-addr="${deps.escAttr(child.addr)}">`;
    html += `<span class="node-toggle leaf"></span>`;
    html += `<span class="node-label">${deps.escHtml(kindLabel)} ${deps.escHtml(child.label)}</span>`;
    if (changedNow) html += `<span class="changed-tag">muuttunut</span>`;
    html += changeBadge + histBtn;
    html += `</div>`;
    html += `<div class="node-body">`;
    if (text) html += `<div class="prose" data-addr="${deps.escAttr(child.addr)}">${deps.escHtml(text)}</div>`;
    if (edges.length) html += `<div class="anchors">${edges.map(deps.renderEdgeAnchor).join('')}</div>`;
    if (hasKids) html += renderTreeOracle(child, pack, edgesByAddr, depth + 1, deps);
    html += `</div></div>`;
  }
  return html;
}

test('law-graph renderTree join matches the previous concatenation', () => {
  const src = fs.readFileSync(path.join(REPO, 'viewer/law-graph.js'), 'utf8');
  const start = src.indexOf('function renderTree(');
  const end = src.indexOf('// The per-section change badge');
  assert.ok(start > 0 && end > start);
  const deps = {
    STATE: { asOf: '2020-06-01', dates: ['2020-01-01', '2020-06-01'] },
    KIND_LABEL: { chapter: 'luku', section: '§' },
    lawvmCmpDate: (a, b) => String(a).localeCompare(String(b)),
    effectiveDate: () => '2020-06-01',
    escHtml(s) {
      return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    },
    escAttr(s) { return deps.escHtml(s).replace(/"/g, '&quot;'); },
    timeBadge: () => '<span class="chg-badge">1/2</span>',
    renderEdgeAnchor: (edge) => `<a data-edge="${edge.id}"></a>`,
  };
  const sandbox = { ...deps, console };
  vm.createContext(sandbox);
  vm.runInContext(`${src.slice(start, end)}\nglobalThis.__renderTree = renderTree;`, sandbox);

  const child = {
    kind: 'section',
    label: '2',
    addr: 'chapter:1/section:2',
    children: new Map(),
  };
  const ghost = {
    kind: 'section',
    label: '1 <old>',
    addr: 'chapter:1/section:1',
    children: new Map(),
  };
  const root = {
    kind: 'chapter',
    label: '1',
    addr: 'chapter:1',
    children: new Map([
      [ghost.addr, ghost],
      [child.addr, child],
    ]),
  };
  const life = {
    [ghost.addr]: { repealedAt: '2020-01-01', transitions: [{ effective_date: '2020-01-01' }] },
    [child.addr]: { repealedAt: null, transitions: [{ effective_date: '2020-06-01' }] },
    [root.addr]: { repealedAt: null, transitions: [] },
  };
  const pack = {
    textAt(addr) { return addr.endsWith('section:2') ? 'Text & more' : ''; },
    lifecycle(addr) { return life[addr]; },
    versionAt() { return null; },
  };
  const edges = new Map([
    [child.addr, [{ id: 'e1' }]],
  ]);
  const joined = sandbox.__renderTree(root, pack, edges, 0);
  const concatenated = renderTreeOracle(root, pack, edges, 0, deps);
  assert.equal(joined, concatenated);
  assert.match(joined, /data-ghost="1"/);
  assert.match(joined, /Text &amp; more/);
  assert.ok(joined.indexOf('section:1') < joined.indexOf('section:2'));
});
