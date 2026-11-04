// Full production viewer entry points against SQLite, with a layout-free DOM.
// Run with actual case collection: node --test --test-isolation=none viewer/test/*node.test.js
'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');
const { loadTimelineViewer, settleInitialManifestLoad } = require('./viewer_node_harness.cjs');
const fixtures = require('./structural_hash_fixtures.json').cases;
const ROOT = path.resolve(__dirname, '../..');
const digest = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; };
const response = bytes => ({ ok: true, headers: { get() { return null; } },
  arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) });

async function setup(t) {
  const sandbox = loadTimelineViewer();
  await settleInitialManifestLoad();
  sandbox.console = { error() {}, warn() {}, log() {} };
  fs.mkdirSync(path.join(ROOT, '.tmp'), { recursive: true });
  const dir = fs.mkdtempSync(path.join(ROOT, '.tmp/viewer-node-'));
  const handles = [];
  const reads = [];
  let frees = 0;
  const SQL = { Database: function(bytes) {
    const filename = path.join(dir, `${handles.length}.db`);
    fs.writeFileSync(filename, bytes);
    const raw = new DatabaseSync(filename, { readOnly: true });
    const handle = { closes: 0 };
    handles.push(handle);
    this.close = () => { handle.closes++; assert.equal(handle.closes, 1); raw.close(); };
    this.prepare = sql => {
      reads.push(sql);
      const statement = raw.prepare(sql);
      let params = [], rows = null, index = -1;
      return { bind(values) { params = values; }, step() {
        if (rows === null) rows = statement.all(...params);
        return ++index < rows.length;
      }, getAsObject() { return rows[index]; }, free() { frees++; } };
    };
  } };
  sandbox.initSqlJs = async () => SQL;
  vm.runInContext(`globalThis.sessionTest = {
    loadStatute, rerenderAll, selectDate, selectFamilyOrigin, renderDoc, getBlob,
    expressionBlob, readExpressionDataset, renderExpressionCompareContent, qDatabase,
    decodedStructuralHash, resourceDescriptor,
    state() { return { id: currentStatuteId, open: !!db, dates: changeDates.slice(),
      date: changeDates[curDateIdx], status: curVerificationStatus, hash: curTreeHash,
      title: metaInfo.title, live: curLive.size, artifact: currentArtifactKey,
      doc: document.getElementById('doc').innerHTML,
      app: document.getElementById('app').innerHTML }; },
    async dispose() { if (db) db.close(); clearLoadedStatute(); closeExpressionCompare(); },
    reader() { return { db, family: !!activeFamilyGraph, segmentId: activeFamilySegmentId, blobCache }; },
    installHash(fn) { sha256ArrayBuffer = fn; },
    disableContentHashGuard() { decodedStructuralHash = () => '${fixtures[0].hash}'; },
    failRequiredReads() { db.prepare = () => { throw new Error('injected SQL failure'); }; },
    family() { return activeFamilyGraph; },
    db() { return db; },
  };`, sandbox);
  t.after(async () => { await sandbox.sessionTest.dispose(); fs.rmSync(dir, { recursive: true, force: true }); });
  function fixture(change) {
    const filename = path.join(dir, 'fixture.db');
    fs.rmSync(filename, { force: true });
    const raw = new DatabaseSync(filename);
    raw.exec(`CREATE TABLE meta(key TEXT, value TEXT);
      CREATE TABLE transitions(sequence INTEGER, transition_id TEXT, effective_date TEXT,
        action TEXT, target_address TEXT, pre_hash TEXT, post_hash TEXT, source_id TEXT);
      CREATE TABLE checkpoints(date TEXT, tree_hash TEXT, active_node_count INTEGER);
      CREATE TABLE content_blobs(content_hash TEXT, content_json BLOB);`);
    const hash = fixtures[0].hash;
    const treeHash = digest(Buffer.from(`section:1\0${hash}\x01`));
    raw.prepare('INSERT INTO meta VALUES (?,?)').run('schema', '"transition-graph.v1"');
    raw.prepare('INSERT INTO meta VALUES (?,?)').run('change_dates', '["2000-01-01"]');
    raw.prepare('INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?)').run(1, 't1', '2000-01-01', 'set_subtree', 'section:1', '', hash, 'source');
    raw.prepare('INSERT INTO checkpoints VALUES (?,?,?)').run('2000-01-01', treeHash, 1);
    raw.prepare('INSERT INTO content_blobs VALUES (?,?)').run(hash, JSON.stringify(fixtures[0].node));
    if (change) change(raw);
    raw.close();
    return fs.readFileSync(filename);
  }
  const entry = extra => ({ statute_id: '2000/1', title: 'Native title', db: 'fixture.db',
    schema: 'transition-graph.v1', lang: 'en', jurisdiction: 'generic', ...extra });
  function install(entries, bytes) {
    sandbox.__viewer.installManifest(entries);
    sandbox.fetch = async () => response(bytes);
  }
  return { sandbox, api: sandbox.sessionTest, SQL, handles, reads, fixture, entry, install, frees: () => frees };
}

test('Core-produced Unicode/order/None/attrs fixtures match the frozen browser recipe', async t => {
  const { api } = await setup(t);
  for (const item of fixtures) assert.equal(api.decodedStructuralHash(item.node), item.hash);
  assert.equal(fixtures[0].hash, fixtures[4].hash);
  assert.equal(fixtures[2].hash, fixtures[3].hash);
  assert.notEqual(fixtures[1].hash, fixtures[5].hash);
});

test('actual exported SQLite loads and a failed switch cannot relabel or resurrect it', async t => {
  const { api, sandbox, install, entry, handles } = await setup(t);
  const bytes = fs.readFileSync(path.join(ROOT, 'viewer/data/423-2003.db'));
  install([entry({ statute_id: '423/2003', title: 'Kielilaki' }), entry({ statute_id: '301/2004' })], bytes);
  await api.loadStatute('423/2003');
  assert.equal(api.state().status, 'ok');
  assert.equal(api.state().hash, '373fe99d9d63de285d984afcc0043e25ac55a8df25ba9ecf82595e97b4572653');
  assert.match(api.state().doc, /Kansalliskielet/);
  sandbox.fetch = async () => { throw new Error('next-work failure'); };
  await api.loadStatute('301/2004');
  await api.rerenderAll();
  assert.equal(api.state().id, null);
  assert.equal(api.state().open, false);
  assert.equal(api.state().dates.length, 0);
  assert.equal(api.state().status, 'fail');
  assert.equal(api.state().doc, '');
  assert.match(api.state().app, /next-work failure/);
  assert.equal(handles[0].closes, 1);
});

for (const [name, mutate, diagnostic] of [
  ['missing row', raw => raw.exec('DELETE FROM content_blobs'), 'content_blob_missing'],
  ['malformed JSON', raw => raw.prepare('UPDATE content_blobs SET content_json=?').run('{'), 'content_blob_invalid_json'],
  ['invalid UTF8', raw => raw.prepare('UPDATE content_blobs SET content_json=?').run(Buffer.from([0xff])), 'content_blob_invalid_utf8'],
  ['invalid shape', raw => raw.prepare('UPDATE content_blobs SET content_json=?').run('{"kind":3}'), 'content_blob_invalid_ir_shape'],
  ['wrong structural value', raw => raw.prepare('UPDATE content_blobs SET content_json=?').run(JSON.stringify({ ...fixtures[0].node, text: 'Forged output' })), 'content_blob_hash_mismatch'],
]) test(`required ${name} fails actual pinned load rather than publishing false emptiness`, async t => {
  const { api, install, entry, fixture, handles } = await setup(t);
  const bytes = fixture(mutate);
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.equal(api.state().id, null);
  assert.equal(api.state().status, 'fail');
  assert.equal(api.state().open, false);
  assert.match(api.state().app, new RegExp(diagnostic));
  assert.doesNotMatch(api.state().app, /No provisions in force|verify-ok/);
  assert.equal(handles[0].closes, 1);
});

test('guard liveness: removing structural binding exposes substituted text at real consumer', async t => {
  const { api, install, entry, fixture } = await setup(t);
  const bytes = fixture(raw => raw.prepare('UPDATE content_blobs SET content_json=?')
    .run(JSON.stringify({ ...fixtures[0].node, text: 'Forged output' })));
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  api.disableContentHashGuard();
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
  assert.match(api.state().doc, /Forged output/);
});

test('SQL initialization supersession cannot acquire stale work or steal cancellation owner', async t => {
  const { api, sandbox, SQL, entry, install, fixture } = await setup(t);
  install([entry(), entry({ statute_id: '2000/2' })], fixture());
  const first = deferred();
  let calls = 0;
  sandbox.initSqlJs = () => ++calls === 1 ? first.promise : Promise.resolve(SQL);
  const requests = [];
  sandbox.fetch = (url, options) => { requests.push(options.signal); return new Promise(() => {}); };
  const a = api.loadStatute('2000/1');
  void api.loadStatute('2000/2');
  await Promise.resolve();
  first.resolve(SQL);
  await a;
  assert.equal(requests.length, 1);
  assert.equal(requests[0].aborted, false);
  await api.loadStatute('missing');
  assert.equal(requests[0].aborted, true);
});

test('opened stale candidate closes once and cannot roll back newer successful session', async t => {
  const { api, sandbox, entry, install, fixture, handles } = await setup(t);
  const bytes = fixture();
  install([entry(), entry({ statute_id: '2000/2', title: 'Second' })], bytes);
  const firstHash = deferred(); let count = 0;
  api.installHash(bytes => ++count === 1 ? firstHash.promise : Promise.resolve(digest(bytes)));
  const a = api.loadStatute('2000/1');
  while (handles.length < 1) await new Promise(resolve => setImmediate(resolve));
  await api.loadStatute('2000/2');
  firstHash.resolve('stale hash');
  await a;
  assert.equal(api.state().id, '2000/2');
  assert.equal(api.state().status, 'ok');
  assert.equal(handles[0].closes, 1);
  assert.equal(handles[1].closes, 0);
});

test('failed descriptor/metadata admission closes its candidate; retry succeeds', async t => {
  const { api, install, entry, fixture, handles } = await setup(t);
  install([entry()], fixture(raw => raw.exec('DROP TABLE checkpoints')));
  await api.loadStatute('2000/1');
  assert.match(api.state().app, /table_missing/);
  assert.equal(handles[0].closes, 1);
  install([entry()], fixture());
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
});

test('cached checked blobs are immutable and one SQL/decode serves repeat reads', async t => {
  const { api, install, entry, fixture, reads } = await setup(t);
  install([entry()], fixture()); await api.loadStatute('2000/1');
  const before = reads.filter(sql => sql.includes('content_json')).length;
  const first = api.getBlob(fixtures[0].hash);
  assert.throws(() => { first.text = 'changed'; }, TypeError);
  assert.equal(Object.isFrozen(first.attrs), true);
  assert.equal(Object.isFrozen(first.children), true);
  assert.equal(api.getBlob(fixtures[0].hash), first);
  assert.equal(reads.filter(sql => sql.includes('content_json')).length, before);
});

test('required SQL failure retires active document and strict SQL always frees', async t => {
  const { api, sandbox, install, entry, fixture, handles } = await setup(t);
  install([entry()], fixture()); await api.loadStatute('2000/1');
  vm.runInContext(`blobCache = {}; let freed = 0;
    const savedPrepare = db.prepare;
    db.prepare = () => ({ bind() {}, step() { throw new Error('step failed'); }, free() { freed++; } });
    try { qDatabase(db, 'read', [], 'test_read'); } catch (error) { globalThis.sqlError = error.message; }
    globalThis.optionalFreed = freed; db.prepare = savedPrepare;`, sandbox);
  assert.equal(sandbox.optionalFreed, 1);
  assert.match(sandbox.sqlError, /step failed/);
  api.failRequiredReads();
  await api.selectDate(0);
  await api.rerenderAll();
  assert.equal(api.state().open, false);
  assert.equal(api.state().doc, '');
  assert.match(api.state().app, /injected SQL failure/);
  assert.equal(handles[0].closes, 1);
});

async function installFamily(context) {
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, 'viewer/statute-timeline-manifest.json')));
  const normalized = context.sandbox.__viewer.normalizeManifestEntries(manifest.statutes);
  const entries = Array.from(normalized.entries);
  context.sandbox.__viewer.installManifest(entries);
  context.sandbox.fetch = async url => response(fs.readFileSync(path.join(ROOT, 'viewer', String(url).split('?')[0])));
  return entries;
}

test('actual family alias/segment handoff preserves one handle; resource descriptor changes reopen', async t => {
  const context = await setup(t);
  const { api, handles } = context;
  const entries = await installFamily(context);
  await api.loadStatute('1991/592');
  assert.equal(api.state().id, '592/1991');
  assert.equal(api.state().status, 'ok');
  const original = api.db();
  await api.loadStatute('859/2018');
  assert.equal(api.db(), original);
  assert.equal(handles.length, 1);
  const entry = entries.find(row => row.statute_id === '592/1991');
  for (const variation of [
    { db: entry.db + '?different-resource' },
    { artifact_sha256: '0'.repeat(64), api_release_development: true },
    { api_release_id: 'different-release' },
    { artifact_size_bytes: fs.statSync(path.join(ROOT, 'viewer', entry.db)).size + 1 },
  ]) {
    const modified = { ...entry, ...variation };
    context.sandbox.__viewer.installManifest(entries.map(row => row.statute_id === entry.statute_id ? modified : row));
    const before = handles.length;
    await api.loadStatute(entry.statute_id);
    assert.equal(handles.length, before + 1);
    assert.equal(handles[before - 1].closes, 1);
    assert.equal(api.state().status, 'ok');
    // Restore a different selected descriptor before the next variation.
    context.sandbox.__viewer.installManifest(entries);
    await api.loadStatute('859/2018');
  }
});

test('initial origin uses checked initial content and keeps explicit all-added semantics', async t => {
  const context = await setup(t);
  await installFamily(context);
  await context.api.loadStatute('859/2018');
  const point = context.api.family().timelinePoints.find(row => row.statute_id === '859/2018' && row.kind === 'origin');
  await context.api.selectFamilyOrigin(point);
  assert.equal(context.api.state().status, 'ok');
  assert.ok(context.api.state().live > 0);
  assert.match(context.api.state().doc, /node-label|pblock-num/);
});

test('one frame computation and one hash per unique required content; no failed read cached', async t => {
  const { api, sandbox, entry, install, fixture, reads } = await setup(t);
  vm.runInContext(`globalThis.counts = { blobs: 0, frames: 0, fields: 0 };
    const contentHashOwner = decodedStructuralHash;
    decodedStructuralHash = (...args) => { counts.blobs++; return contentHashOwner(...args); };
    const fieldAdmissionOwner = requireUnambiguousStructuralField;
    requireUnambiguousStructuralField = value => { counts.fields++; return fieldAdmissionOwner(value); };
    const frameHashOwner = reproducibleTreeHash;
    reproducibleTreeHash = live => { counts.frames++; return frameHashOwner(live); };`, sandbox);
  install([entry()], fixture());
  await api.loadStatute('2000/1', { statute: '2000/1', date: '2000-01-01', mode: 'law' });
  assert.equal(sandbox.counts.blobs, 1);
  assert.equal(sandbox.counts.frames, 1);
  assert.equal(sandbox.counts.fields, 3);
  assert.equal(reads.filter(sql => sql.includes('content_json')).length, 1);
  let attempts = 0;
  const state = { db: { prepare() { return {
    bind() {}, step() { attempts++; throw new Error('transient read'); }, free() {},
  }; } }, family: false, blobCache: {} };
  for (let i = 0; i < 2; i++) assert.throws(() => api.expressionBlob(state, fixtures[0].hash), /transient read/);
  assert.equal(attempts, 2);
  assert.equal(Object.keys(state.blobCache).length, 0);
});

for (const consumer of ['history', 'search', 'compare', 'paired expression']) {
  test(`required failure reaches actual ${consumer} consumer and cannot resurrect a green document`, async t => {
    const { api, sandbox, entry, fixture, install } = await setup(t);
    const bytes = fixture();
    const main = entry({lang: 'fi'}), pair = entry({statute_id: '2000/1~sv', lang: 'sv'});
    install([main, pair], bytes); await api.loadStatute('2000/1');
    if (consumer === 'paired expression') {
      vm.runInContext('expressionGroups = buildExpressionGroups(manifest);', sandbox);
      await sandbox.__viewer.ensureExpressionCompare(pair);
    }
    // Corrupt a required historical lookup after the valid initial frame. These
    // production projections must use the same owner as the primary document.
    vm.runInContext(`blobCache = {}; blobTextByHash = {}; prevMapCache.clear();
      const badDb = '${consumer}' === 'paired expression' ? expressionCompareState.db : db;
      const prepare = badDb.prepare;
      badDb.prepare = sql => sql.includes('content_json') ? {
        bind() {}, step() { if (this.done) return false; this.done = true; return true; },
        getAsObject() { return {content_json: '{'}; }, free() {},
      } : prepare(sql);
      globalThis.project = () => {
        if ('${consumer}' === 'history') return historyHtml('section:1');
        if ('${consumer}' === 'search') return runDiachronicSearch('Native');
        if ('${consumer}' === 'compare') {
          changeDates = ['1999-01-01', '2000-01-01']; compareSel = {d1:0,d2:1}; allFoldsMemo = null;
          return runCompare();
        }
        mode = 'expression-compare';
        return renderExpressionCompareContent(expressionCompareState);
      };`, sandbox);
    assert.throws(() => sandbox.project(), /content_blob_invalid_json/);
    assert.equal(api.state().open, false);
    assert.equal(api.state().status, 'fail');
    await api.rerenderAll();
    assert.equal(api.state().doc, '');
    assert.match(api.state().app, /content_blob_invalid_json/);
  });
}

test('genuine empty/tombstoned state and optional presentation absence stay positive', async t => {
  const { api, install, entry, fixture } = await setup(t);
  const bytes = fixture(raw => {
    raw.prepare('UPDATE meta SET value=? WHERE key=?').run('["2000-01-01","2001-01-01"]', 'change_dates');
    raw.prepare('INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?)').run(2, 'remove', '2001-01-01', 'delete_subtree', 'section:1', fixtures[0].hash, '', 'source');
    raw.prepare('INSERT INTO checkpoints VALUES (?,?,?)').run('2001-01-01', digest(Buffer.from('')), 0);
  });
  install([entry()], bytes); await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
  assert.equal(api.state().live, 0);
  assert.equal(api.state().open, true);
});

test('source-gap checkpoint stays explicitly unavailable while valid source content renders', async t => {
  const { api, entry, install, fixture } = await setup(t);
  install([entry()], fixture(raw => raw.prepare('INSERT INTO meta VALUES (?,?)')
    .run('source_gaps', '[{"effective_date":"2000-01-01","source_id":"missing-source","code":"test_gap"}]')));
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'unavailable');
  assert.match(api.state().doc, /Native fixture text/);
});

test('paired resource reuse binds descriptor and closes failed acquisition cleanly', async t => {
  const { sandbox, entry, fixture, install, handles } = await setup(t);
  install([entry()], fixture());
  const pair = entry({ statute_id: '2000/1~sv' });
  const first = await sandbox.__viewer.ensureExpressionCompare(pair);
  assert.equal(await sandbox.__viewer.ensureExpressionCompare(pair), first);
  await sandbox.__viewer.ensureExpressionCompare({ ...pair, db: 'other.db' });
  assert.equal(handles.length, 2);
  assert.equal(handles[0].closes, 1);
  sandbox.fetch = async () => { throw new Error('pair fetch failed'); };
  await assert.rejects(() => sandbox.__viewer.ensureExpressionCompare({ ...pair, db: 'failed.db' }), /pair fetch failed/);
  assert.equal(handles[1].closes, 1);
});

test('initial render failure closes the transferred handle and clears all session fields', async t => {
  const { api, sandbox, install, entry, fixture, handles } = await setup(t);
  install([entry()], fixture());
  vm.runInContext("renderLaw = () => { throw new Error('injected initial render failure'); };", sandbox);
  await api.loadStatute('2000/1');
  assert.equal(api.state().id, null);
  assert.equal(api.state().open, false);
  assert.match(api.state().app, /initial render failure/);
  assert.equal(handles[0].closes, 1);
});

test('older fetch rejection/finally cannot clear a newer complete session', async t => {
  const { api, sandbox, SQL, entry, fixture, handles } = await setup(t);
  sandbox.__viewer.installManifest([entry(), entry({ statute_id: '2000/2' })]);
  const bytes = fixture();
  let rejectOld;
  sandbox.fetch = url => url === 'old.db' ? new Promise((_, reject) => { rejectOld = reject; }) : Promise.resolve(response(bytes));
  sandbox.__viewer.installManifest([entry({ db: 'old.db' }), entry({ statute_id: '2000/2' })]);
  const old = api.loadStatute('2000/1');
  while (!rejectOld) await new Promise(resolve => setImmediate(resolve));
  await api.loadStatute('2000/2');
  rejectOld(new Error('late failure'));
  await old;
  assert.equal(api.state().id, '2000/2');
  assert.equal(api.state().status, 'ok');
  assert.equal(handles[0].closes, 0);
});

// Review regression witnesses: each uses the actual source reader/render route.
async function preparePair(context) {
  const { sandbox, api, entry, fixture, install } = context;
  const bytes = fixture();
  const main = entry({ lang: 'fi' });
  const pair = entry({ statute_id: '2000/1~sv', lang: 'sv' });
  install([main, pair], bytes);
  vm.runInContext(`expressionGroups = buildExpressionGroups(manifest);
    globalThis.pairTest = {
      render: renderExpressionCompare,
      content: renderExpressionCompareContent,
      mode: setMode,
      state() { return expressionCompareState; },
      html() { return document.getElementById('view').innerHTML; },
      groups() { expressionGroups = buildExpressionGroups(manifest); },
    };`, sandbox);
  await api.loadStatute(main.statute_id);
  await sandbox.__viewer.ensureExpressionCompare(pair);
  sandbox.pairTest.mode('expression-compare');
  await sandbox.pairTest.state().pairHashPromise;
  return { main, pair, bytes };
}

async function settlePair(context, expectedUrl) {
  for (let attempt = 0; attempt < 30; attempt++) {
    const state = context.sandbox.pairTest.state();
    if (state && state.data.entry.db === expectedUrl) {
      await state.pairHashPromise;
      return state;
    }
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.fail('actual pair renderer did not publish expected resource');
}

test('VW-PAIR: actual renderer receives changed same-ID descriptor and rejects unavailable/stale callbacks', async t => {
  const context = await setup(t);
  const { api, sandbox, install, fixture, handles } = context;
  const { main, pair } = await preparePair(context);
  const old = sandbox.pairTest.state();
  const oldBytes = context.fixture();
  const node = { ...fixtures[0].node, text: 'Replacement paired value' };
  const hash = api.decodedStructuralHash(node);
  const replacementBytes = fixture(raw => {
    raw.prepare('UPDATE content_blobs SET content_hash=?,content_json=?').run(hash, JSON.stringify(node));
    raw.prepare('UPDATE transitions SET post_hash=?').run(hash);
    raw.prepare('UPDATE checkpoints SET tree_hash=?').run(digest(Buffer.from(`section:1\0${hash}\x01`)));
  });
  const replacement = { ...pair, db: 'replacement.db', artifact_sha256: digest(replacementBytes) };
  install([main, replacement], replacementBytes);
  sandbox.pairTest.groups();
  let fetches = 0;
  sandbox.fetch = async () => { fetches++; return response(replacementBytes); };
  sandbox.pairTest.render();
  const current = await settlePair(context, replacement.db);
  assert.equal(fetches, 1);
  assert.equal(current.pairVerification, 'ok');
  assert.match(sandbox.pairTest.html(), /Replacement paired value/);
  assert.equal(handles[1].closes, 1);
  const html = sandbox.pairTest.html();
  sandbox.pairTest.content(old); // A retained obsolete table callback is inert.
  assert.equal(sandbox.pairTest.html(), html);
  assert.equal(api.state().open, true);
  // Mutating an original manifest object cannot mutate the captured context.
  replacement.family_segment_id = 'foreign';
  replacement.schema = 'statute-family-graph.v1';
  sandbox.pairTest.render();
  for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve));
  assert.match(sandbox.pairTest.html(), /table_missing/);
  assert.equal(handles[2].closes, 1);
  install([main, { ...pair, availability: 'unavailable', unavailable_reason: 'pair explicitly unavailable' }], oldBytes);
  sandbox.pairTest.groups(); sandbox.pairTest.render();
  for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve));
  assert.match(sandbox.pairTest.html(), /pair explicitly unavailable/);
  assert.equal(sandbox.pairTest.state(), null);
});

test('VW-PAIR guard liveness: disabling context receiving lets stale resource reach actual renderer', async t => {
  const context = await setup(t);
  const { sandbox, install } = context;
  const { main, pair, bytes } = await preparePair(context);
  const old = sandbox.pairTest.state();
  install([main, { ...pair, db: 'different-pair.db' }], bytes);
  sandbox.pairTest.groups();
  vm.runInContext('expressionContextMatches = state => !!state;', sandbox);
  let fetches = 0;
  sandbox.fetch = async () => { fetches++; return response(bytes); };
  sandbox.pairTest.render();
  await old.pairHashPromise;
  assert.equal(fetches, 0);
  assert.equal(sandbox.pairTest.state(), old);
  assert.equal(old.pairVerification, 'ok');
  assert.equal(old.data.entry.db, pair.db);
});

for (const value of [0, false, null, '', '0', 'F'.repeat(64)]) {
  test(`VW-POPULATION: live hash ${JSON.stringify(value)} cannot become successful absence`, async t => {
    const { api, fixture, install, entry } = await setup(t);
    const bytes = fixture(raw => {
      raw.exec(`ALTER TABLE transitions RENAME TO original_transitions;
        CREATE TABLE transitions(sequence,transition_id,effective_date,action,target_address,pre_hash,post_hash,source_id);
        INSERT INTO transitions SELECT * FROM original_transitions; DELETE FROM content_blobs;`);
      // SQLite has no separate boolean scalar; false is transported as integer0.
      raw.prepare('UPDATE transitions SET post_hash=?').run(value === false ? 0 : value);
      raw.prepare('UPDATE checkpoints SET tree_hash=?').run(digest(Buffer.from(`section:1\0${String(value)}\x01`)));
    });
    install([entry({ artifact_sha256: digest(bytes) })], bytes);
    await api.loadStatute('2000/1');
    assert.equal(api.state().open, false);
    assert.equal(api.state().status, 'fail');
    assert.match(api.state().app, /content_hash_invalid|empty post_hash/);
  });
}

for (const [field, value] of [['content_hash', ''], ['content_hash', null], ['content_hash', 0], ['address', ''], ['address', null], ['address', 0]]) {
  test(`VW-POPULATION: every initial row receives ${field}=${JSON.stringify(value)} before reduction`, async t => {
    const { api, fixture, install, entry } = await setup(t);
    const bytes = fixture(raw => {
      raw.exec('CREATE TABLE initial_state(address,content_hash,document_order)');
      raw.prepare('INSERT INTO initial_state VALUES (?,?,?)').run(field === 'address' ? value : 'section:1', field === 'content_hash' ? value : fixtures[0].hash, 1);
    });
    install([entry({ artifact_sha256: digest(bytes) })], bytes);
    await api.loadStatute('2000/1');
    assert.equal(api.state().status, 'fail');
    assert.match(api.state().app, /content_hash_invalid:initial_state|content_address_invalid:initial_state/);
  });
}

async function emptyOriginFixture(context, eraseRows) {
  const entries = await installFamily(context);
  const entry = entries.find(row => row.statute_id === '859/2018');
  const directory = path.join(ROOT, '.tmp');
  const filename = path.join(directory, `origin-${crypto.randomUUID()}.db`);
  fs.copyFileSync(path.join(ROOT, 'viewer', entry.db), filename);
  const raw = new DatabaseSync(filename);
  if (eraseRows) raw.prepare('DELETE FROM segment_initial_state WHERE segment_id=?').run(entry.family_segment_id);
  else raw.prepare("UPDATE segment_initial_state SET content_hash='' WHERE segment_id=?").run(entry.family_segment_id);
  raw.prepare("UPDATE family_timeline_points SET tree_hash=?,active_node_count=0 WHERE segment_id=? AND point_kind='origin'").run(digest(Buffer.from('')), entry.family_segment_id);
  const point = raw.prepare("SELECT point_id FROM family_timeline_points WHERE segment_id=? AND point_kind='origin'").get(entry.family_segment_id).point_id;
  raw.close();
  const bytes = fs.readFileSync(filename); fs.rmSync(filename);
  context.install(entries.map(row => row.statute_id === entry.statute_id ? { ...entry, artifact_sha256: digest(bytes) } : row), bytes);
  return { entry, point };
}

test('VW-POPULATION real587-row origin refuses empty hashes while genuinely zero-row origin is supported', async t => {
  const context = await setup(t);
  let { entry, point } = await emptyOriginFixture(context, false);
  await context.api.loadStatute(entry.statute_id, { statute: entry.statute_id, familyPoint: point, mode: 'law' });
  assert.equal(context.api.state().open, false);
  assert.match(context.api.state().app, /content_hash_invalid:initial_state/);
  ({ entry, point } = await emptyOriginFixture(context, true));
  await context.api.loadStatute(entry.statute_id, { statute: entry.statute_id, familyPoint: point, mode: 'law' });
  assert.equal(context.api.state().status, 'ok');
  assert.equal(context.api.state().live, 0);
  assert.match(context.api.state().doc, /muted-empty/);
});

test('VW-POPULATION guard liveness: the old filtering projection mints a false empty real origin', async t => {
  const context = await setup(t);
  const { entry, point } = await emptyOriginFixture(context, false);
  vm.runInContext(`initialLiveFromRows = rows => new Map(rows.filter(row => row.address && row.content_hash)
    .map(row => [String(row.address), String(row.content_hash)]));`, context.sandbox);
  await context.api.loadStatute(entry.statute_id, { statute: entry.statute_id, familyPoint: point, mode: 'law' });
  assert.equal(context.api.state().status, 'ok');
  assert.equal(context.api.state().live, 0);
  assert.match(context.api.state().doc, /muted-empty/);
});

const delimiterWitness = require('./structural_hash_fixtures.json').delimiter_framing_witness;
function setFixtureNode(raw, node, hash) {
  raw.prepare('UPDATE content_blobs SET content_hash=?,content_json=?').run(hash, JSON.stringify(node));
  raw.prepare('UPDATE transitions SET post_hash=?').run(hash);
  raw.prepare('UPDATE checkpoints SET tree_hash=?').run(digest(Buffer.from(`section:1\0${hash}\x01`)));
}

test('VW-HASH: frozen generic Core collision remains unchanged; actual viewer refuses ambiguous field domain', async t => {
  const { api, sandbox, fixture, install, entry } = await setup(t);
  assert.equal(api.decodedStructuralHash(delimiterWitness.original), delimiterWitness.hash);
  assert.equal(api.decodedStructuralHash(delimiterWitness.altered), delimiterWitness.hash);
  let bytes = fixture(raw => setFixtureNode(raw, delimiterWitness.original, delimiterWitness.hash));
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
  const original = api.state().doc;
  bytes = fixture(raw => setFixtureNode(raw, delimiterWitness.altered, delimiterWitness.hash));
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.equal(api.state().open, false);
  assert.match(api.state().app, /content_blob_v0_delimiter_domain_unsupported/);
  vm.runInContext('requireUnambiguousStructuralField = () => {};', sandbox);
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
  assert.notEqual(api.state().doc, original);
});

for (const field of ['kind', 'label', 'text']) test(`VW-HASH transfer: reserved control in ${field} has named unsupported refusal`, async t => {
  const { api, entry, install, fixture } = await setup(t);
  const node = { ...fixtures[0].node, [field]: `field\u0002value` };
  const hash = api.decodedStructuralHash(node);
  const bytes = fixture(raw => setFixtureNode(raw, node, hash));
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.match(api.state().app, /content_blob_v0_delimiter_domain_unsupported/);
  assert.equal(api.state().open, false);
});

test('VW-POPULATION transfer: missing initial hash field and duplicate address rows refuse before map reduction', async t => {
  const { api, fixture, install, entry } = await setup(t);
  let bytes = fixture(raw => {
    raw.exec('CREATE TABLE initial_state(address,document_order)');
    raw.prepare('INSERT INTO initial_state VALUES (?,?)').run('section:1', 1);
  });
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.match(api.state().app, /content_hash_invalid:initial_state/);
  bytes = fixture(raw => {
    raw.exec('CREATE TABLE initial_state(address,content_hash,document_order)');
    for (let index = 0; index < 2; index++) raw.prepare('INSERT INTO initial_state VALUES (?,?,?)').run('section:1', fixtures[0].hash, index);
  });
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.match(api.state().app, /initial_state_address_duplicate/);
});

test('VW-HASH supported control: auxiliary attrs retain bytes outside the structural commitment', async t => {
  const { api, fixture, install, entry } = await setup(t);
  const node = { ...fixtures[0].node, attrs: { auxiliary: '\u0000\u0001\u0002' } };
  assert.equal(api.decodedStructuralHash(node), fixtures[0].hash);
  const bytes = fixture(raw => setFixtureNode(raw, node, fixtures[0].hash));
  install([entry({ artifact_sha256: digest(bytes) })], bytes);
  await api.loadStatute('2000/1');
  assert.equal(api.state().status, 'ok');
  assert.equal(api.getBlob(fixtures[0].hash).attrs.auxiliary, '\u0000\u0001\u0002');
});

function replacementFixture(context, text) {
  const node = { ...fixtures[0].node, text };
  const hash = context.api.decodedStructuralHash(node);
  return context.fixture(raw => setFixtureNode(raw, node, hash));
}

for (const surface of ['primary', 'paired']) {
  test(`VW-RESOURCE transfer: ${surface} acquisition owns the original descriptor before paused SQL init`, async t => {
    const context = await setup(t);
    const { api, sandbox, SQL, entry, fixture, install } = context;
    const a = fixture(), b = replacementFixture(context, 'MIDFLIGHT REPLACEMENT');
    const selected = entry({ artifact_sha256: digest(a), artifact_size_bytes: a.length,
      api_base: 'http://original-api', api_release_id: 'release-A', export_id: 'export-A' });
    install([selected], a);
    const original = structuredClone(selected);
    const init = deferred(); sandbox.initSqlJs = () => init.promise;
    const pending = surface === 'primary' ? api.loadStatute(selected.statute_id)
      : sandbox.__viewer.ensureExpressionCompare(selected);
    Object.assign(selected, { db: 'replacement.db', artifact_sha256: digest(b), artifact_size_bytes: b.length + 1,
      api_release_id: 'release-B', export_id: 'export-B', api_base: 'http://replacement-api' });
    const requests = [];
    sandbox.fetch = async (url, options) => {
      requests.push({ url, release: options.headers['X-LawVM-Release-Id'] });
      return response(url === original.db ? a : b);
    };
    init.resolve(SQL);
    const received = await pending;
    assert.deepEqual(requests, [{ url: original.db, release: 'release-A' }]);
    if (surface === 'primary') {
      assert.equal(api.state().status, 'ok');
      assert.equal(api.state().artifact, api.resourceDescriptor(original));
      assert.match(api.state().doc, /Native fixture text/);
      assert.doesNotMatch(api.state().doc, /MIDFLIGHT REPLACEMENT/);
      assert.equal(sandbox.__viewer.dataOrigin().releaseId, 'release-A');
    } else {
      assert.equal(received.resourceKey, api.resourceDescriptor(original));
      assert.equal(received.artifactDigest, digest(a));
      assert.equal(received.data.entry.db, original.db);
      assert.equal(received.data.entry.artifact_size_bytes, a.length);
      assert.equal(api.expressionBlob(received.data, fixtures[0].hash).text, fixtures[0].node.text);
      assert.equal(Object.isFrozen(received.data.entry), true);
    }
  });

  test(`VW-RESOURCE transfer: ${surface} pin and logical input do not change during paused fetch`, async t => {
    const { api, sandbox, SQL, fixture, entry, install } = await setup(t);
    const bytes = fixture();
    const selected = entry({ artifact_sha256: digest(bytes), lang: 'fi' });
    install([selected], bytes);
    const original = structuredClone(selected);
    const fetched = deferred(); let started = false;
    sandbox.fetch = async () => { started = true; return fetched.promise; };
    const pending = surface === 'primary' ? api.loadStatute(original.statute_id)
      : sandbox.__viewer.ensureExpressionCompare(selected);
    while (!started) await new Promise(resolve => setImmediate(resolve));
    Object.assign(selected, { artifact_sha256: '0'.repeat(64), statute_id: 'foreign/subject',
      schema: 'statute-family-graph.v1', family_segment_id: 'foreign-segment' });
    fetched.resolve(response(bytes));
    const received = await pending;
    if (surface === 'primary') {
      assert.equal(api.state().id, original.statute_id);
      assert.equal(api.state().status, 'ok');
      assert.equal(api.state().artifact, api.resourceDescriptor(original));
    } else {
      assert.equal(received.data.entry.statute_id, original.statute_id);
      assert.equal(received.data.entry.schema, original.schema);
      assert.equal(received.data.segmentId, null);
      assert.equal(received.artifactDigest, digest(bytes));
    }
  });
}

test('VW-RESOURCE guard liveness: late mutable input again publishes replacement bytes under original key', async t => {
  const context = await setup(t);
  const { api, sandbox, entry, install, SQL, fixture } = context;
  const a = fixture(), b = replacementFixture(context, 'MIDFLIGHT REPLACEMENT');
  const selected = entry({ artifact_sha256: digest(a) });
  install([selected], a);
  const originalKey = api.resourceDescriptor(selected);
  vm.runInContext('captureManifestEntry = value => value;', sandbox);
  const init = deferred(); sandbox.initSqlJs = () => init.promise;
  const pending = api.loadStatute(selected.statute_id);
  Object.assign(selected, { db: 'replacement.db', artifact_sha256: digest(b) });
  sandbox.fetch = async () => response(b);
  init.resolve(SQL); await pending;
  assert.equal(api.state().status, 'ok');
  assert.equal(api.state().artifact, originalKey);
  assert.notEqual(api.state().artifact, api.resourceDescriptor(selected));
  assert.match(api.state().doc, /MIDFLIGHT REPLACEMENT/);
});

test('VW-RESOURCE family-root selection uses original immutable segment choices and declarations', async t => {
  const context = await setup(t);
  const entries = await installFamily(context);
  const { api, sandbox, SQL } = context;
  const selected = entries.find(row => row.statute_id === '592/1991');
  const originalKey = api.resourceDescriptor(selected);
  const root = selected.family_artifact_key;
  const init = deferred(); sandbox.initSqlJs = () => init.promise;
  const pending = api.loadStatute(root);
  for (const row of entries.filter(row => row.family_artifact_key === root)) {
    row.db = 'replacement-family.db'; row.artifact_sha256 = '0'.repeat(64);
  }
  selected.family_manifest_segments[0].work_id = 'foreign-work';
  init.resolve(SQL); await pending;
  assert.equal(api.state().id, '859/2018');
  assert.equal(api.state().status, 'ok');
  assert.equal(api.state().artifact, originalKey);
});

test('VW-RESOURCE family-root logical choice cannot relabel a different acquired physical artifact', async t => {
  const context = await setup(t);
  const entries = await installFamily(context);
  const selected = entries.find(row => row.statute_id === '592/1991');
  const successor = entries.find(row => row.statute_id === '859/2018');
  successor.db = 'other-family-resource.db';
  await context.api.loadStatute(selected.family_artifact_key);
  assert.equal(context.api.state().open, false);
  assert.match(context.api.state().app, /family_graph_point_resource_mismatch/);
  assert.equal(context.handles[0].closes, 1);
});

for (const disableAttempt of [false, true]) test(`VW-DELIVERY: stale paired init rejection ${disableAttempt ? 'is exposed without attempt custody' : 'cannot overwrite newer comparison'}`, async t => {
  const context = await setup(t);
  const { sandbox, SQL } = context;
  await preparePair(context);
  sandbox.pairTest.mode('law');
  if (disableAttempt) vm.runInContext(`const realClosePair = closeExpressionCompare;
    closeExpressionCompare = () => { const generation = expressionCompareGeneration;
      realClosePair(); expressionCompareGeneration = generation; };`, sandbox);
  let rejectOld;
  const old = new Promise((_, reject) => { rejectOld = reject; });
  let calls = 0;
  sandbox.initSqlJs = () => ++calls === 1 ? old : Promise.resolve(SQL);
  sandbox.pairTest.mode('expression-compare');
  sandbox.pairTest.mode('law');
  sandbox.pairTest.mode('expression-compare');
  const current = await settlePair(context, 'fixture.db');
  assert.equal(current.pairVerification, 'ok');
  rejectOld(new Error('obsolete pair initialization failure'));
  for (let i = 0; i < 12; i++) await new Promise(resolve => setImmediate(resolve));
  assert.equal(sandbox.pairTest.state(), current);
  assert.equal(current.pairVerification, 'ok');
  if (disableAttempt) assert.match(sandbox.pairTest.html(), /obsolete pair initialization failure/);
  else {
    assert.match(sandbox.pairTest.html(), /expression-compare-wrap/);
    assert.doesNotMatch(sandbox.pairTest.html(), /obsolete pair initialization failure/);
  }
});

test('VW-DELIVERY: a current pair initialization failure remains visible', async t => {
  const context = await setup(t);
  await preparePair(context);
  context.sandbox.pairTest.mode('law');
  context.sandbox.initSqlJs = async () => { throw new Error('current pair initialization failure'); };
  context.sandbox.pairTest.mode('expression-compare');
  for (let i = 0; i < 8; i++) await new Promise(resolve => setImmediate(resolve));
  assert.match(context.sandbox.pairTest.html(), /current pair initialization failure/);
});

function holdHistoryTimers(context) {
  const { sandbox } = context;
  const queued = [], panels = [];
  const timer = sandbox.setTimeout;
  sandbox.setTimeout = (callback, delay, ...args) => [50, 60].includes(delay)
    ? (queued.push(() => callback(...args)), queued.length) : timer(callback, delay, ...args);
  const anchor = sandbox.document.createElement('div');
  anchor.insertAdjacentElement = (_position, panel) => panels.push(panel);
  const query = sandbox.document.querySelector.bind(sandbox.document);
  sandbox.document.querySelector = selector => selector.startsWith('#doc ')
    && selector.includes('data-addr="section:1"') && context.api.state().doc.includes('data-addr="section:1"')
    ? anchor : query(selector);
  return { queued, panels };
}

for (const surface of ['permalink', 'date-navigation']) {
  for (const disposition of ['current', 'stale', 'disabled']) test(`VW-DELIVERY: ${surface} timer ${disposition} source custody`, async t => {
    const context = await setup(t);
    const { api, sandbox, entry, install, fixture } = context;
    const a = fixture(), b = replacementFixture(context, 'CURRENT SECOND WORK');
    const first = entry(), second = entry({ statute_id: '2000/2', title: 'SECOND', db: 'second.db' });
    install([first, second], a);
    sandbox.fetch = async url => response(url === 'second.db' ? b : a);
    const { queued, panels } = holdHistoryTimers(context);
    if (surface === 'permalink') await api.loadStatute(first.statute_id,
      { statute: first.statute_id, mode: 'law', date: '2000-01-01', address: 'section:1' });
    else {
      await api.loadStatute(first.statute_id);
      vm.runInContext("goToAddrAtDate('section:1','2000-01-01');", sandbox);
      for (let i = 0; i < 8; i++) await new Promise(resolve => setImmediate(resolve));
    }
    assert.equal(queued.length, 1);
    if (disposition !== 'current') await api.loadStatute(second.statute_id);
    if (disposition === 'disabled') vm.runInContext('selectionAttemptStillCurrent = () => true;', sandbox);
    panels.length = 0; // Count only the queued delivery, not normal renderLaw restoration.
    queued[0]();
    assert.equal(panels.length, disposition === 'stale' ? 0 : 1);
    if (panels.length) {
      const prepared = vm.runInContext('Array.from(diffPayloads.values()).at(-1)', sandbox);
      assert.equal(prepared.postNode.text, disposition === 'current' ? fixtures[0].node.text : 'CURRENT SECOND WORK');
    }
    assert.equal(api.state().status, 'ok');
    assert.equal(api.state().id, disposition === 'current' ? first.statute_id : second.statute_id);
  });
}
