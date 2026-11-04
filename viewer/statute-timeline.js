// statute-timeline.js — Universal viewer for LawVM replay-derived transition
// graph exports (SQLite, transition-graph.v1/v2), any jurisdiction.
//
// Loads a per-statute SQLite DB via sql.js (CDN), folds the hash-checked L3
// transitions in the browser to reconstruct the statute at any change-date,
// and self-verifies by recomputing the reproducible tree hash and asserting it
// equals checkpoints.tree_hash — the hash authored by the Python LawVM engine.
//
// What the hash verification proves (and what it does NOT):
//   PROVEN here: the structure rendered in the browser == the structure the
//     engine computed (browser fold tree-hash == engine checkpoint tree-hash).
//   NOT claimed: that the engine matches the official consolidation, nor that
//     either matches enacted law. Those are separate layers, tested engine-side.
//
// Hash-checked fold vs localization (the honest-modesty contract):
//   Transitions are checked at the export's covering-frontier granularity
//   (meta.coverage_granularity — chapter for the bundled 301/2004).
//   Any finer-grained attribution shown here (per-§ / per-momentti version
//   trails, changed-provision highlighting) is DERIVED in the browser by
//   diffing the hash-checked pre/post subtrees, and is labelled as derived.
//
// Universality: all UI strings live in STR[lang]; jurisdiction-specific
// presentation (kind labels, address formatting, op-kind vocabulary,
// preparatory-works link building, citation shape) lives in JURIS profiles.
// The active language/profile is chosen from the DB meta (lang, jurisdiction)
// with manifest-entry fallback. A UK/EE/NZ export needs a profile entry and
// localized strings, no structural changes.

'use strict';

const TRANSITION_GRAPH_SCHEMAS = new Set(['transition-graph.v1', 'transition-graph.v2']);
const FAMILY_GRAPH_SCHEMAS = new Set(['statute-family-graph.v1', 'statute-family-graph.v2']);

function isTransitionGraphSchema(value) {
  return TRANSITION_GRAPH_SCHEMAS.has(String(value || ''));
}

function isFamilyGraphSchema(value) {
  return FAMILY_GRAPH_SCHEMAS.has(String(value || ''));
}

// =====================================================================
// Localization: UI strings per language
// =====================================================================
// STR[lang] and OP_KINDS_BY_LANG[lang] live in statute-timeline.i18n.js, loaded
// as a classic <script> before this one (shared top-level scope). T = STR.fi is
// initialized below once that table is present.

// =====================================================================
// Jurisdiction profiles: presentation of legal structure + provenance links
// =====================================================================
// Source nodes may carry a printed structural number such as `1 luku` or
// `1 §`.  That text is a useful Finnish-source witness, but it must not leak
// into an English/Swedish interface label.  This is presentation-only
// normalization: it never changes an address, node, or replay value.
function structuralNumberForUi(value, fallback) {
  const raw = String(value == null ? '' : value).trim();
  const fallbackText = String(fallback == null ? '' : fallback).trim();
  if (!raw) return fallbackText;
  const stripped = raw
    .replace(/^(?:chapter|section|subsection|paragraph|subparagraph|luku|pykälä|momentti|kohta|alakohta|kapitel|kap\.?|punkten|underpunkten|§)\s*/iu, '')
    .replace(/\s*(?:chapter|section|subsection|paragraph|subparagraph|luku|pykälä|momentti|kohta|alakohta|kapitel|kap\.?|punkten|underpunkten|§|mom\.?)\s*$/iu, '')
    .replace(/[.)]\s*$/u, '')
    .trim();
  return stripped || fallbackText;
}

const JURIS = {
  fi: {
    lang: 'fi',
    // Label for a structural node. `num` is the node's own printed num text
    // (preferred when present — it is source text, not invented), `lbl` the
    // engine label, `ordinal` a positional fallback only.
    kindLabel(kind, num, lbl, ordinal) {
      const value = structuralNumberForUi(num || lbl, ordinal);
      if (uiLang === 'en') {
        if (kind === 'chapter') return value ? `Chapter ${value}` : 'Chapter';
        if (kind === 'section') return value ? `Section ${value}` : 'Section';
        if (kind === 'subsection') return value ? `Subsection ${value}` : 'Subsection';
        if (kind === 'paragraph') return value ? `Paragraph ${value}` : 'Paragraph';
        if (kind === 'subparagraph') return value ? `Subparagraph ${value}` : 'Subparagraph';
      }
      if (uiLang === 'sv') {
        if (kind === 'chapter') return value ? `${value} kap.` : 'kap.';
        if (kind === 'section') return value ? `${value} §` : '§';
        if (kind === 'subsection') return value ? `${value} mom.` : 'mom.';
        if (kind === 'paragraph') return value ? `${value} punkten` : 'punkten';
        if (kind === 'subparagraph') return value ? `${value} underpunkten` : 'underpunkten';
      }
      if (kind === 'chapter') return num || (lbl ? `${lbl} luku` : 'luku');
      if (kind === 'section') return num || (lbl ? `${lbl} §` : '§');
      if (kind === 'subsection') return `${lbl || ordinal} mom.`;
      if (kind === 'paragraph' || kind === 'subparagraph') return num || (lbl ? `${lbl})` : `${ordinal})`);
      return num || lbl || kind;
    },
    // Address segment formatting ("chapter:4/section:54a" pieces). Finnish
    // statutes have official Swedish citation terminology — honor a Swedish
    // UI; § and mom. are shared notation.
    addrSeg(kind, n) {
      const sv = uiLang === 'sv';
      const value = structuralNumberForUi(n, n);
      if (uiLang === 'en') {
        if (kind === 'chapter') return value ? `Chapter ${value}` : 'Chapter';
        if (kind === 'section') return value ? `Section ${value}` : 'Section';
        if (kind === 'subsection') return value ? `Subsection ${value}` : 'Subsection';
        if (kind === 'paragraph') return value ? `Paragraph ${value}` : 'Paragraph';
        if (kind === 'subparagraph') return value ? `Subparagraph ${value}` : 'Subparagraph';
      }
      if (kind === 'chapter') return sv ? `${n} kap.` : `${n} luku`;
      if (kind === 'section') return `${n} §`;
      if (kind === 'subsection') return `${n} mom.`;
      if (kind === 'paragraph') return sv ? `${n} punkten` : `${n} kohta`;
      if (kind === 'subparagraph') return sv ? `${n} underpunkten` : `${n} alakohta`;
      return `${kind} ${n}`;
    },
    opKinds: {
      insert: 'lisätty', replace: 'muutettu', repeal: 'kumottu', delete: 'poistettu',
      move: 'siirretty', substitute: 'korvattu', renumber: 'numeroitu uudelleen',
      expiry: 'määräaikainen voimassaolo päättyi',
    },
    // Preparatory-works reference (HE) → eduskunta valtiopäiväasia page.
    // ref is the human token "HE {n}/{year} vp"; the canonical URL is that token
    // URL-encoded under /asiat-ja-aanestykset/valtiopaivaasiat/ (matches the
    // lawvm CLI OSC 8 link form in tools/hyperlinks.py).
    prepWorksUrl(ref) {
      return 'https://www.eduskunta.fi/asiat-ja-aanestykset/valtiopaivaasiat/' + encodeURIComponent(ref);
    },
    fmtDate(iso) { // 2015-09-01 -> 1.9.2015 for citations; UI stays ISO
      const [y, m, d] = iso.split('-');
      return `${+d}.${+m}.${y}`;
    },
  },
  uk: {
    // UK structural labels often already embed the kind word (e.g. a part node
    // is labelled "Part I", a schedule "SCHEDULE 2"); strip a redundant leading
    // kind word so we render "Part I", not "Part Part I".
    lang: 'en',
    kindLabel(kind, num, lbl, ordinal) {
      if (num) return num;
      const bare = (s, word) => String(s || '').replace(new RegExp('^' + word + '\\s+', 'i'), '');
      if (kind === 'part') { const n = bare(lbl, 'Part'); return n ? `Part ${n}` : 'Part'; }
      if (kind === 'chapter') { const n = bare(lbl, 'Chapter'); return n ? `Chapter ${n}` : 'Chapter'; }
      if (kind === 'schedule') { const n = bare(lbl, 'Schedule'); return n ? `Schedule ${n}` : 'Schedule'; }
      if (kind === 'section') return lbl ? `${lbl}` : 'Section';
      if (kind === 'subsection') return `(${lbl || ordinal})`;
      if (kind === 'paragraph' || kind === 'subparagraph') return `(${lbl || ordinal})`;
      return lbl || kind;
    },
    addrSeg(kind, n) {
      const bare = (s, word) => String(s || '').replace(new RegExp('^' + word + '\\s+', 'i'), '');
      if (kind === 'part') return `Part ${bare(n, 'Part')}`;
      if (kind === 'chapter') return `Chapter ${bare(n, 'Chapter')}`;
      if (kind === 'schedule') return `Schedule ${bare(n, 'Schedule')}`;
      if (kind === 'section') return `s ${n}`;
      if (kind === 'subsection') return `(${n})`;
      if (kind === 'paragraph') return `(${n})`;
      if (kind === 'subparagraph') return `(${n})`;
      return `${kind} ${n}`;
    },
    opKinds: {
      insert: 'inserted', replace: 'substituted', repeal: 'repealed', delete: 'omitted',
      move: 'moved', substitute: 'substituted', renumber: 'renumbered',
      expiry: 'fixed-term validity expired',
    },
    prepWorksUrl(ref) {
      return 'https://bills.parliament.uk/?SearchTerm=' + encodeURIComponent(ref);
    },
    fmtDate(iso) { return iso; },
  },
  generic: {
    lang: 'en',
    kindLabel(kind, num, lbl, ordinal) {
      if (num) return num;
      const cap = kind.charAt(0).toUpperCase() + kind.slice(1);
      return lbl ? `${cap} ${lbl}` : cap;
    },
    addrSeg(kind, n) {
      const cap = kind.charAt(0).toUpperCase() + kind.slice(1);
      return `${cap} ${n}`;
    },
    opKinds: {
      insert: 'inserted', replace: 'amended', repeal: 'repealed', delete: 'deleted',
      move: 'moved', substitute: 'substituted', renumber: 'renumbered',
      expiry: 'fixed-term validity expired',
    },
    prepWorksUrl() { return null; },
    fmtDate(iso) { return iso; },
  },
};

let T = STR.en;          // active UI strings
let J = JURIS.generic;   // active jurisdiction profile
let uiLang = 'en';       // effective UI language (override > statute default)
function normalizeUiLanguage(raw) {
  const normalized = String(raw || '').trim().toLowerCase().split(/[-_]/u)[0];
  return STR[normalized] ? normalized : null;
}

function hashUiLanguageOverride() {
  try {
    return normalizeUiLanguage(new URLSearchParams(location.hash.slice(1)).get('ui_lang'));
  } catch (e) {
    return null;
  }
}

// ``ui_lang`` is deliberately a hash permalink field, separate from the
// source-expression selector: it changes only the WYSIWYG chrome (labels,
// controls, structural vocabulary), never the language of the statute text.
// A hash value wins over the persisted toggle so shared links are reproducible;
// the local preference remains the fallback for ordinary visits.
const uiLangHashOverride = hashUiLanguageOverride();
let uiLangOverride = uiLangHashOverride;
if (!uiLangOverride) {
  try { uiLangOverride = localStorage.getItem('lawvm-viewer-lang') || null; } catch (e) { /* storage unavailable */ }
}

function tr(key, ...args) {
  const v = T[key];
  if (v === undefined) return key;
  return typeof v === 'function' ? v(...args) : v;
}

// Op-kind vocabulary per UI language. The jurisdiction profile's own table is
// authoritative when the UI language matches the jurisdiction's (it carries
// drafting-convention nuance, e.g. UK "substituted/omitted"); otherwise fall
// back to the UI language's generic legal vocabulary.

function opKindLabel(k) {
  if (uiLang === J.lang) return J.opKinds[k] || k;
  const tbl = OP_KINDS_BY_LANG[uiLang] || {};
  return tbl[k] || J.opKinds[k] || k;
}

// =====================================================================
// State
// =====================================================================
let db = null;              // sql.js Database
let blobCache = {};         // content_hash -> parsed IRNode (decoded JSON)
let transitions = [];       // all transitions, sequence-ordered
// Original, unamended replay baseline. This is intentionally separate from the
// displayed date axis: it is a baseline/history witness, not an invented
// pre-commencement in-force date. Older transition DBs may not have the table;
// those retain the legacy empty-seed behavior until re-exported.
let initialLive = new Map();
let initialStateAvailable = false;
let checkpointByDate = {};  // date -> {tree_hash, active_node_count}
let changeDates = [];       // sorted ISO date strings
let sourceById = {};        // source_id -> source_artifacts row
let sourceGaps = [];        // explicit source-expression gaps for selected dates
let sourceGapsByDate = new Map();
let interlinks = [];        // optional precomputed semantic interlink rows
let interlinksByRenderedAddress = new Map();
let interlinkTargetsByKey = new Map();
let surfaceOverlays = [];   // optional precomputed semantic surface-overlay rows
let overlaysByRenderedAddress = new Map();
let overlaysById = new Map();
// Which overlay layers are visible. `reference` (the existing inline-citation
// layer) is on by default; the richer semantic layers are opt-in to avoid
// clutter. Held in-memory for the session (no persistence on purpose).
const OVERLAY_LAYER_KINDS = [
  'reference', 'defined_term', 'term_use', 'temporal',
  'delegation', 'sanction', 'exception_condition', 'actor_modal',
];
let enabledOverlayKinds = new Set(['reference']);
let displayNodeByDateAddress = new Map();
let displayRowsByAddress = new Map();
let evidenceEvents = [];    // optional precomputed LawVM uncertainty rows
let evidenceBySource = new Map();
let evidenceByDate = new Map();
let evidenceWithAddress = [];
let metaInfo = {};          // decoded meta table
// Acquisition provenance for the currently open transition graph. This is a
// projection fact only and never participates in the replay fold.
let dataOriginInfo = { kind: 'manifest' };
let selectedAddress = null; // address with an open inline history panel
// Internal-reference jump trail: return to the provision where the link was clicked.
let internalJumpStack = [];
let _hcSourceAddr = null; // #doc host of the anchor that opened the hovercard
let mode = 'law';    // 'law' | 'amendments' | 'search' | 'compare' | 'expression-compare' | family evidence modes
let selectedSourceId = null;
let currentStatuteId = null;
let suppressHashUpdate = false;
let curDateIdx = -1;
let curLive = new Map();
let curTombstoned = new Map();
let prevLive = new Map();
let changedAddrs = new Set();   // covering-unit addresses changed vs previous date
let focusChangesOnly = false;
let curTreeHash = '';
// Browser-to-engine verification for the active expression state.  This is
// deliberately independent from bilingual pairing and QA status.
let curVerificationStatus = 'pending';
let allFoldsMemo = null;        // date -> {live, tombstoned} for all change dates
let changeIdxCache = null;      // addr -> sorted date indices where its content changed
// Set only when a later change date throws. Not a fold memo: allFolds() stays
// uncached and the next call refolds. Badges keep events from dates that folded.
let laterFoldFailure = null;
let changeIdxPartial = null;
let pendingSearchQuery = null;
// Phrase to highlight in the main document pane when a diachronic-search (or a
// q-bearing permalink) lands on a provision. {addr, phrase}. Reapplied after
// every #doc re-render because CSS-highlight Ranges go stale on rebuild.
// Reset matrix — cleared on: panel close (clearSelection), manual pick of a
// different provision (toggleInlineHistory), statute switch (loadStatute).
// Survives (by design): date scrubs and mode round-trips (reapplied on render).
let searchHighlight = null;
const SEARCH_HL_NAME = 'lawvm-search';
let compareSel = { d1: null, d2: null };
// Optional cross-statute family projection supplied by the manifest. A family
// never participates in folding: every segment keeps its own database,
// checkpoints and legal identity. Only explicitly accepted, witnessed
// successor boundaries become legislative-transition markers.
let statuteFamilies = [];
let currentFamily = null;
// A statute-family-graph.v1/v2 artifact keeps multiple independently
// replay-derived, hash-checked
// transition graphs in one SQLite container.  The active segment is explicit;
// it is never inferred from a date or an amendment relationship.
let activeFamilyGraph = null;
let activeFamilySegmentId = null;
let familyGraphTimelinePoints = [];
let currentArtifactKey = null;
let familyOriginPoint = null;
let activeFamilyPointId = null;
// A legislative transition is a selectable dossier state, not a legal
// version.  The next keyboard/click action explicitly opens the successor's
// independently verified origin.
let selectedFamilyTransitionId = null;
let loadRequestGeneration = 0;
let activeLoadController = null;
// A bilingual comparison is a projection over two independently replay-derived,
// hash-checked
// exports.  Keep the paired sql.js handle and fold caches separate from the
// active legal-state database: no FI/SV text observation can participate in
// the active replay or checkpoint verification.
let expressionCompareState = null;
let expressionCompareController = null;
let expressionCompareGeneration = 0;
const textDecoder = new TextDecoder('utf-8', { fatal: true });

// =====================================================================
// sql.js helpers
// =====================================================================
// One read owner for explicit candidate/active/paired databases. Missing optional
// tables are handled by the caller; a failed SQL read never means empty law.
function qDatabase(rawDb, sql, params, diagnostic) {
  if (!rawDb) throw new Error(`${diagnostic || 'expression_db_read'}:database_not_open`);
  let stmt = null;
  try {
    stmt = rawDb.prepare(sql);
    if (params) stmt.bind(params);
    const rows = [];
    while (stmt.step()) rows.push(stmt.getAsObject());
    return rows;
  } catch (e) {
    throw new Error(`${diagnostic || 'expression_db_read'}:${e.message}`);
  } finally {
    if (stmt) stmt.free();
  }
}

function tableExistsInDatabase(rawDb, name) {
  return qDatabase(
    rawDb,
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
    [name],
    'expression_db_table_probe',
  ).length > 0;
}

function escHtml(s) {
  const d = document.createElement('div');
  d.textContent = s == null ? '' : String(s);
  return d.innerHTML;
}
function escAttr(s) { return escHtml(s).replace(/"/g, '&quot;'); }
function cssEsc(s) { return (window.CSS && CSS.escape) ? CSS.escape(s) : String(s).replace(/["\\]/g, '\\$&'); }

// =====================================================================
// Reference layer: a generic kind-keyed registry for clickable, hoverable
// cross-references (amending acts, dates, and — later — structured inline
// statute citations). Each kind declares:
//   display(payload) -> { text, title, cls }   inner text + a11y title + class
//   nav(payload)                                click action (navigation)
//   hover(payload)   -> HTMLString | Promise<HTMLString> | null   (optional)
// hover MAY be async (return a Promise) for future cross-statute fetches. All
// accessors MUST degrade — never throw on missing data; fall back to plain text.
// Adding a kind is a localized change here; render sites use refLink() and all
// click/hover wiring is delegated, so nothing else needs to change.
const REF_KINDS = {
  // amending act → Amendments mode, that act selected
  source: {
    display(p) {
      const src = sourceById[p.id];
      const text = p.text || (src ? (src.canonical_id || src.title || p.id) : p.id);
      return { text, title: src ? (src.title || src.canonical_id || p.id) : p.id, cls: 'ref-source' };
    },
    nav(p) { goToAmendment(p.id); },
    hover(p) { return sourceHovercardHtml(p.id); },
  },
  // date → law in force on that date (optionally at a provision, carrying a
  // search phrase so the highlight survives the jump)
  date: {
    display(p) { return { text: p.text || p.date, title: p.date, cls: 'ref-date' }; },
    nav(p) { goToAddrAtDate(p.addr || null, p.date, p.phrase || undefined); },
    hover: null,
  },
  // Structured inline statute citation. Rendering + navigation + hover all
  // branch on the resolution STATUS derived from the graph-authoritative
  // interlink row (resolution_status + confidence + presence of an in-act
  // locator / external url / candidate set). The status is the single source
  // of truth for the surface affordance:
  //   resolved      → deep-link to the target provision (in-act or cross-act)
  //   statute_only  → act-level link (no in-act anchor known)
  //   external      → external (EU/treaty) link, opens in a new tab
  //   ambiguous     → non-navigating, hovercard lists the candidate works
  //   open          → tagged, non-clickable span (vague / unparsed locator)
  //   broken        → struck-through, "repealed/renumbered since" affordance
  semantic: {
    display(p) {
      const status = semanticRefStatus(p);
      const text = p.text || p.surface_text || p.target_work_id || p.interlink_id || '';
      const statusLabel = tr('semanticStatus_' + status) || status;
      const title = [statusLabel, p.role, p.target_work_id, p.target_locator]
        .filter(Boolean).join(' · ');
      // Internal refs (target = the loaded act) are live in-page anchors: tag
      // them so they style as a deeplink, not a precomputed-preview span. Only
      // the navigating statuses (resolved / statute_only) get the live class.
      // When the target is a ghost tombstone at the selected date, add an
      // inactive affordance (wavy underline) distinct from resolution_status
      // broken (which names a stale cross-act locator).
      let internalCls = '';
      let titleExtra = '';
      let suffix = '';
      if ((status === 'resolved' || status === 'statute_only') && semanticIsInternalRef(p)) {
        internalCls = ' ref-sem-internal';
        const tgt = internalRefTargetState(p);
        if (tgt.state === 'inactive') {
          internalCls += tgt.reason === 'expiry'
            ? ' ref-sem-internal-inactive ref-sem-internal-expired'
            : ' ref-sem-internal-inactive ref-sem-internal-repealed';
          titleExtra = tr(tgt.reason === 'expiry' ? 'interlinkInternalExpired' : 'interlinkInternalRepealed');
          suffix = internalRefStateSuffix(tgt);
        } else if (tgt.state === 'absent') {
          internalCls += ' ref-sem-internal-inactive ref-sem-internal-absent';
          titleExtra = tr('interlinkInternalNotPresent');
          suffix = internalRefStateSuffix(tgt);
        }
      }
      const fullTitle = titleExtra ? `${title} · ${titleExtra}` : title;
      return { text, title: fullTitle, cls: 'ref-semantic ref-sem-' + status + internalCls, suffix };
    },
    // nav is keyed by status: navigating statuses get an action, the rest
    // fall through to a no-op (refLink still renders them as inert anchors,
    // styled by their status class; the click handler ignores a missing nav).
    nav(p, clickEl) {
      const status = semanticRefStatus(p);
      if (status === 'resolved' || status === 'statute_only') {
        semanticNavToTarget(p, status, clickEl ? captureJumpSource(clickEl) : null);
      } else if (status === 'external') {
        const url = (p.target_url || '').trim();
        if (url) window.open(url, '_blank', 'noopener,noreferrer');
      }
      // ambiguous / open / broken → non-navigating by design.
    },
    hover(p) { return semanticInterlinkHovercardHtml(p); },
  },
  // Rich semantic surface overlay (defined terms, term uses, temporal markers,
  // delegation/sanction/exception/actor-modal frames). Display class + hover
  // card branch on the overlay KIND (carried on the payload). All copy is
  // surface-fact framing — never a legal conclusion. Term-use overlays may
  // navigate back to their defining term (via links_json); the rest are
  // hoverable-but-inert tagged spans.
  overlay: {
    display(p) {
      const def = OVERLAY_KINDS[p.kind] || OVERLAY_KINDS._default;
      const text = p.text || p.label || '';
      const title = [tr('overlayLayer_' + p.kind) || p.kind, p.label].filter(Boolean).join(' · ');
      return { text, title, cls: 'ref-overlay ov-' + (p.kind || 'unknown') + (def.statusCls ? def.statusCls(p) : '') };
    },
    nav(p) {
      const def = OVERLAY_KINDS[p.kind];
      if (def && typeof def.nav === 'function') def.nav(p);
    },
    hover(p) { return overlayHovercardHtml(p); },
  },
};

// Per-kind overlay descriptors. Each MAY declare statusCls(payload) → extra
// class suffix (for resolution-styled layers) and nav(payload) → click action.
// Everything degrades: a missing/unknown kind falls back to a tagged span.
const OVERLAY_KINDS = {
  _default: {},
  reference: {},
  defined_term: {},
  term_use: {
    statusCls(p) { const s = String(p.overlay_status || '').toLowerCase(); return s ? ' ov-status-' + s : ''; },
    // Navigate back to the defining-term overlay this use points at.
    nav(p) {
      const defLink = overlayLinks(p).find(l => l.rel === 'defines' || l.rel === 'definition' || l.rel === 'defined_by');
      const targetId = defLink && defLink.target_overlay_id;
      const target = targetId && overlaysById.get(targetId);
      if (target) navToOverlay(target);
    },
  },
  temporal: {},
  delegation: {},
  sanction: {},
  exception_condition: {},
  actor_modal: {},
};

// Scroll the document to the rendered span of an overlay row (best effort).
function navToOverlay(row) {
  const addr = String(row.rendered_address || '').trim();
  if (addr) goToAddrAtDate(addr, null);
}

// Classify a semantic interlink row into a display/nav status. Maps the
// graph-authoritative resolution_status (+ locator/url/candidate signals) onto
// the five surface affordances the viewer renders. Pure + total: never throws,
// always returns one of resolved|statute_only|external|ambiguous|open|broken.
function semanticRefStatus(row) {
  if (!row) return 'open';
  const rs = String(row.resolution_status || '').toLowerCase();
  if (rs === 'broken') return 'broken';
  if (rs === 'ambiguous') return 'ambiguous';
  const hasUrl = !!String(row.target_url || '').trim();
  if (rs === 'external_only') return hasUrl ? 'external' : 'open';
  if (rs === 'unresolved') return 'open';
  if (rs === 'resolved') {
    const hasTarget = !!String(row.target_work_id || row.target_local_id || '').trim();
    if (!hasTarget) return hasUrl ? 'external' : 'open';
    const hasLocator = !!String(row.target_locator || '').trim();
    return hasLocator ? 'resolved' : 'statute_only';
  }
  // Anything else (missing / legacy) with a usable url is external; else vague.
  if (hasUrl) return 'external';
  return 'open';
}

// Resolve a semantic interlink to the manifest statute it points at. The
// neutral row carries target_local_id (e.g. "301/2004"), which is the same key
// the manifest uses for Finnish statutes. Returns null if the target act is not
// in the current manifest (then we cannot deep-link in-viewer).
function semanticTargetStatuteId(row) {
  const localId = String((row && row.target_local_id) || '').trim();
  const canonical = canonicalManifestStatuteId(localId);
  if (canonical) return canonical;
  return null;
}

// Navigate to a semantic citation target. resolved → in-act provision anchor;
// statute_only → act top (no anchor). Same-statute jumps reuse goToAddrAtDate;
// cross-statute jumps load the target act (carrying an address permalink when a
// provision anchor is known). Falls back to a hovercard-only no-op + an
// external link when the act is outside the current manifest.
function semanticNavToTarget(row, status, source) {
  const statuteId = semanticTargetStatuteId(row);
  const target = semanticTargetForRow(row);
  // Internal refs navigate IN-PAGE to the target provision in the loaded act —
  // the viewer already has the document, so we resolve the in-act address (incl.
  // a bare `section:N` from the locator) and jump without reloading.
  if (semanticIsInternalRef(row)) {
    const addr = (status === 'resolved') ? semanticInternalAddr(row, target) : null;
    if (addr) {
      if (source) pushInternalJumpBack(source, addr, row.surface_text || '');
      ensureLawView();
      const landed = jumpToAddr(addr, { internal: true });
      selectedAddress = landed ? landed.addr : addr;
      removeInlinePanel();
      if (!suppressHashUpdate) updateHash();
    }
    return;
  }
  const addr = (status === 'resolved') ? semanticTargetAddress(row, target) : null;
  const navigationId = preferredNavigationStatuteId(statuteId);
  if (navigationId && navigationId !== currentStatuteId) {
    setStatutePickerValue(navigationId);
    loadStatute(navigationId, { statute: navigationId, mode: 'law', address: addr || null });
    return;
  }
  if (navigationId === currentStatuteId || (!navigationId && addr)) {
    goToAddrAtDate(addr || null, null);
    return;
  }
  // Target act not in manifest and no in-viewer anchor: offer the external
  // link if the interlink carries one; otherwise the hovercard is the payload.
  const links = semanticTargetLinks(row, target);
  if (links.length && links[0].url) window.open(links[0].url, '_blank', 'noopener,noreferrer');
}

// Best-effort rendered-tree address for a resolved target provision. Prefers an
// explicit rendered_address on the resolved target row (set when the target was
// materialised in the viewer's tree); otherwise null (act-top fallback).
function semanticTargetAddress(row, target) {
  const fromTarget = target && String(target.rendered_address || target.address || '').trim();
  if (fromTarget) return fromTarget;
  const detail = jsonObj(row && row.detail_json);
  const fromDetail = String(detail.target_address || detail.rendered_address || '').trim();
  return fromDetail || null;
}

// ---- internal references: live in-page transclusion (no precomputed preview) ----
// An INTERNAL reference's target IS the loaded act, so its preview should be
// pulled LIVE from the document the viewer already has in the DOM — never from a
// precomputed target_*/preview field (which is wasteful for internal links and
// can go stale). Detection: the target statute equals the loaded act, OR the row
// names no statute but carries an in-act locator/address (a bare "108 §:n …").
function semanticIsInternalRef(row) {
  if (!row) return false;
  const statuteId = semanticTargetStatuteId(row);
  if (statuteId) return statuteId === currentStatuteId;
  // No resolvable target statute: treat as internal only when it carries an
  // in-act anchor and is not flagged as a cross/external citation kind.
  const workId = String(row.target_work_id || '').toLowerCase();
  if (workId) return false;                 // names some other work → not internal
  if (String(row.role || '') === 'internal') return true;
  return !!semanticInternalAddr(row);
}

// Derive the in-act address of an internal target. Prefers an explicit rendered
// address; else builds a coarse `section:N` (or chapter/subsection) address from
// the row's target_locator (e.g. "section:108", "108", "section:108/subsection:1").
function semanticInternalAddr(row, target) {
  const explicit = semanticTargetAddress(row, target || semanticTargetForRow(row));
  if (explicit) return normalizeLocatorAddr(explicit);
  const loc = String((row && row.target_locator) || '').trim();
  if (!loc) return null;
  // Already an address-shaped locator (has a "kind:value" piece) → use as-is.
  if (/[a-z_]+:/i.test(loc)) return normalizeLocatorAddr(loc);
  // Bare numeric/alpha locator → assume a section key.
  const raw = loc.toLowerCase().replace(/[§.\s]/g, '');
  return raw ? `section:${raw}` : null;
}

// Interlink locators use engine ontology kinds; the rendered tree may name the
// same slot differently (Finland: item/kohta → paragraph). Normalize one segment.
function normalizeLocatorSegment(seg) {
  const m = String(seg).match(/^([a-z_]+):(.+)$/i);
  if (!m) return seg;
  const kind = m[1].toLowerCase();
  const val = m[2];
  if (kind === 'item') return `paragraph:${val}`;
  if (kind === 'subpara') return `subparagraph:${val}`;
  return `${kind}:${val}`;
}

function normalizeLocatorAddr(addr) {
  if (!addr) return '';
  return addr.split('/').map(normalizeLocatorSegment).join('/');
}

function locatorAddrVariants(addr) {
  const raw = String(addr || '').trim();
  if (!raw) return [];
  const norm = normalizeLocatorAddr(raw);
  const out = [];
  const seen = new Set();
  for (const c of [raw, norm]) {
    if (c && !seen.has(c)) { seen.add(c); out.push(c); }
  }
  return out;
}

// Suffix → full rendered address index (built once per #doc render).
let renderedAddrBySuffix = null;

function invalidateRenderedAddrIndex() {
  renderedAddrBySuffix = null;
}

function renderedAddrIndex() {
  if (renderedAddrBySuffix) return renderedAddrBySuffix;
  const index = new Map();
  const doc = document.getElementById('doc');
  if (!doc) { renderedAddrBySuffix = index; return index; }
  const seen = new Set();
  for (const el of doc.querySelectorAll('[data-addr]')) {
    const da = el.dataset.addr || '';
    if (!da || seen.has(da)) continue;
    seen.add(da);
    for (const path of locatorAddrVariants(da)) {
      const parts = path.split('/');
      for (let i = 0; i < parts.length; i++) {
        const suffix = parts.slice(i).join('/');
        const prev = index.get(suffix);
        if (!prev || path.length > prev.length) index.set(suffix, path);
      }
    }
  }
  renderedAddrBySuffix = index;
  return index;
}

// Map an interlink/engine address onto the live rendered #doc tree.
function resolveRenderedAddr(addr) {
  if (!addr) return { addr: '', el: null };
  const doc = document.getElementById('doc');
  if (!doc) return { addr: '', el: null };
  const index = renderedAddrIndex();
  for (const cand of locatorAddrVariants(addr)) {
    const full = index.get(cand);
    if (full) {
      const el = doc.querySelector(`[data-addr="${cssEsc(full)}"]`);
      return { addr: full, el: el || null };
    }
  }
  return { addr: '', el: null };
}

function tombstoneReasonFromEl(el) {
  if (!el) return 'repeal';
  const host = el.closest('.tombstone, .ghost-line');
  if (!host) return 'repeal';
  if (host.querySelector('em.expiry, .expiry')) return 'expiry';
  return 'repeal';
}

function matchingLiveAddr(addr) {
  if (!addr) return '';
  let best = '';
  for (const cand of locatorAddrVariants(addr)) {
    if (curLive.has(cand) && cand.length > best.length) best = cand;
    for (const liveAddr of curLive.keys()) {
      if (liveAddr === cand || liveAddr.endsWith('/' + cand)) {
        if (liveAddr.length > best.length) best = liveAddr;
      }
    }
  }
  return best;
}

function matchingTombstoneAddr(addr) {
  if (!addr) return '';
  let best = '';
  for (const cand of locatorAddrVariants(addr)) {
    if (curTombstoned.has(cand) && cand.length > best.length) best = cand;
    for (const taddr of curTombstoned.keys()) {
      if (taddr === cand || taddr.endsWith('/' + cand)) {
        if (taddr.length > best.length) best = taddr;
      }
    }
  }
  return best;
}

function tombstoneFoldInfoForAddr(addr) {
  if (!addr) return null;
  const direct = matchingTombstoneAddr(addr);
  return direct ? curTombstoned.get(direct) : null;
}

function isLiveAtDate(addr) {
  return !!matchingLiveAddr(addr);
}

// Whether a provision (or an ancestor) was removed by the scrubbed date.
function wasRemovedAtDate(addr) {
  if (!addr) return false;
  if (tombstoneFoldInfoForAddr(addr) || absentUnitAtDate(addr)) return true;
  const segs = addr.split('/');
  for (let i = segs.length - 1; i >= 1; i--) {
    const anc = segs.slice(0, i).join('/');
    if (tombstoneFoldInfoForAddr(anc) || absentUnitAtDate(anc)) return true;
  }
  return false;
}

function removalReasonAtDate(addr) {
  const tomb = tombstoneFoldInfoForAddr(addr);
  if (tomb) return tomb.reason || 'repeal';
  if (absentUnitAtDate(addr)) return removalReason(addr, curDateIdx);
  const segs = addr.split('/');
  for (let i = segs.length - 1; i >= 1; i--) {
    const anc = segs.slice(0, i).join('/');
    const ancTomb = tombstoneFoldInfoForAddr(anc);
    if (ancTomb) return ancTomb.reason || 'repeal';
    if (absentUnitAtDate(anc)) return removalReason(anc, curDateIdx);
  }
  return 'repeal';
}

// Whether an internal ref's in-act target is live, tombstoned, or absent at the
// scrubbed date. Fold matching is authoritative (refs are rendered while #doc HTML
// is still being assembled, so DOM queries during that pass are stale). DOM is a
// fallback for harnesses / post-render refresh. absent = locator cannot be mapped
// at all; inactive = mapped/evidenced but not live (repealed / expired).
function internalRefTargetState(row, target) {
  const addr = semanticInternalAddr(row, target || semanticTargetForRow(row));
  if (!addr) return { state: 'unresolved' };
  const liveAddr = matchingLiveAddr(addr);
  const tombAddr = matchingTombstoneAddr(addr);
  const resolved = resolveRenderedAddr(addr);
  const el = resolved.el;
  const domTomb = el && el.closest('.tombstone, .ghost-line');
  const foldLoaded = curLive.size > 0 || curTombstoned.size > 0;

  if (liveAddr) {
    return { state: 'active', addr: liveAddr, el };
  }

  const tomb = tombstoneFoldInfoForAddr(addr);
  if (tomb || domTomb || tombAddr || wasRemovedAtDate(addr)) {
    const reason = tomb ? (tomb.reason || 'repeal')
      : domTomb ? tombstoneReasonFromEl(el) : removalReasonAtDate(addr);
    return {
      state: 'inactive',
      addr: tombAddr || resolved.addr || addr,
      reason,
      el,
      tomb,
    };
  }

  if (el && !domTomb) {
    return { state: 'active', addr: resolved.addr || addr, el };
  }

  if (foldLoaded) {
    return { state: 'absent', addr };
  }

  if (domTomb) {
    return { state: 'inactive', addr: resolved.addr || addr, reason: tombstoneReasonFromEl(el), el };
  }
  if (el) return { state: 'active', addr: resolved.addr || addr, el };
  return { state: 'absent', addr };
}

function internalRefStateSuffix(tgt) {
  if (!tgt || tgt.state === 'active' || tgt.state === 'unresolved') return '';
  if (tgt.state === 'inactive') {
    return tgt.reason === 'expiry' ? tr('expiredTombstone') : tr('tombstone');
  }
  if (tgt.state === 'absent') return tr('interlinkInternalAbsentBadge');
  return '';
}

function scrollTargetForAddr(addr, resolved) {
  const r = resolved || resolveRenderedAddr(addr);
  const targetAddr = r.addr || addr;
  if (!targetAddr) return null;
  const row = document.querySelector(`#doc .node-row[data-addr="${cssEsc(targetAddr)}"]`);
  if (row) return row;
  const pblock = document.querySelector(`#doc .pblock[data-addr="${cssEsc(targetAddr)}"]`);
  if (pblock) return pblock;
  const node = document.querySelector(`#doc .node[data-addr="${cssEsc(targetAddr)}"]`);
  if (node) return node.querySelector(':scope > .node-row') || node;
  return r.el;
}

function ensureLawView() {
  if (mode !== 'law') setMode('law');
}

// Locate the provision element for an in-act address in the live #doc tree.
function findLiveProvisionEl(addr) {
  return resolveRenderedAddr(addr).el;
}

// Pull a short opening snippet of a provision's text straight from the rendered
// DOM. Skips structural chrome (labels, history/evidence buttons, child nodes,
// any open inline-history panel) so the snippet is the provision's own prose.
function liveTransclusionSnippet(addr, maxLen) {
  const el = findLiveProvisionEl(addr);
  if (!el) return null;
  // Prefer the leaf paragraph text body; fall back to the node body, and at
  // worst the element itself. We then strip non-prose descendants.
  const host = el.querySelector(':scope .pblock-body')
    || el.querySelector(':scope > .node-body')
    || el;
  const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT, {
    acceptNode(n) {
      if (!n.nodeValue || !n.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
      for (let p = n.parentElement; p && p !== host.parentElement; p = p.parentElement) {
        if (!p.classList) continue;
        if (p.classList.contains('inline-history') || p.classList.contains('pblock-children')
          || p.classList.contains('node-children') || p.classList.contains('hist-btn')
          || p.classList.contains('pblock-num')
          || p.classList.contains('node-toggle')) return NodeFilter.FILTER_REJECT;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  let text = '';
  const cap = maxLen || 220;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    text += n.nodeValue;
    if (text.length > cap + 40) break;
  }
  text = text.replace(/\s+/g, ' ').trim();
  if (!text) return null;
  return text.length > cap ? text.slice(0, cap).replace(/\s+\S*$/, '') + '…' : text;
}

// Emit a reference as an <a>. The payload rides in a data-* attr (JSON) so the
// DELEGATED click/hover handlers rehydrate it without per-element closures (the
// viewer rebuilds #doc/#view constantly). title= is the no-JS/no-card fallback.
function refLink(kind, payload, displayText) {
  const def = REF_KINDS[kind];
  if (!def) return escHtml(displayText != null ? displayText : (payload && (payload.id || payload.date)) || '');
  let info = null;
  try { info = def.display(payload); } catch (e) { /* degrade */ }
  const text = displayText != null ? displayText : (info ? info.text : '');
  const title = info && info.title ? info.title : '';
  const cls = info && info.cls ? info.cls : '';
  const suffix = info && info.suffix ? String(info.suffix) : '';
  const hoverable = typeof def.hover === 'function' ? ' data-ref-hover="1"' : '';
  const suffixHtml = suffix
    ? ` <span class="ref-internal-state">${escHtml(suffix)}</span>` : '';
  return `<a href="#" class="ref-link ${cls}" data-ref-kind="${escAttr(kind)}"`
    + ` data-ref-payload="${escAttr(JSON.stringify(payload))}"${hoverable}`
    + (title ? ` title="${escAttr(title)}"` : '') + `>${escHtml(text)}${suffixHtml}</a>`;
}

// Ref links are emitted while #doc innerHTML is still being built, so the first
// display() pass can mis-classify targets. Reconcile classes/suffixes once the
// live tree and fold indexes are both available.
function refreshInternalRefLinkAffordances(root) {
  const host = root || document.getElementById('doc');
  if (!host) return;
  const def = REF_KINDS.semantic;
  if (!def || typeof def.display !== 'function') return;
  for (const a of host.querySelectorAll('a.ref-link[data-ref-kind="semantic"]')) {
    const p = refPayloadFrom(a);
    if (!p || !semanticIsInternalRef(p)) continue;
    let info = null;
    try { info = def.display(p); } catch (e) { continue; }
    if (!info) continue;
    a.className = `ref-link ${info.cls || ''}`.replace(/\s+/g, ' ').trim();
    if (info.title) a.title = info.title;
    const surface = String(p.text || p.surface_text || '').trim();
    const suffix = info.suffix ? String(info.suffix) : '';
    while (a.firstChild) a.removeChild(a.firstChild);
    if (surface) a.appendChild(document.createTextNode(surface));
    if (suffix) {
      if (surface) a.appendChild(document.createTextNode(' '));
      const sp = document.createElement('span');
      sp.className = 'ref-internal-state';
      sp.textContent = suffix;
      a.appendChild(sp);
    }
  }
}

function refPayloadFrom(el) {
  try { return JSON.parse(el.getAttribute('data-ref-payload')); } catch (e) { return null; }
}

// Click delegation (installed once). Works for any present or future ref kind.
document.addEventListener('click', (e) => {
  const jump = e.target.closest('a.hc-internal-jump');
  if (jump) {
    e.preventDefault();
    e.stopPropagation();
    hideHovercard();
    const addr = jump.dataset.internalAddr;
    if (addr) {
      const source = _hcSourceAddr ? { fromAddr: _hcSourceAddr, fromScrollY: window.scrollY } : null;
      if (source) pushInternalJumpBack(source, addr, (jump.textContent || '').trim());
      ensureLawView();
      const landed = jumpToAddr(addr, { internal: true });
      selectedAddress = landed ? landed.addr : addr;
      removeInlinePanel();
      if (!suppressHashUpdate) updateHash();
    }
    return;
  }
  const a = e.target.closest('a.ref-link');
  if (!a) return;
  e.preventDefault();
  e.stopPropagation();           // don't also toggle a row / select an amend item
  const def = REF_KINDS[a.dataset.refKind];
  if (!def || !def.nav) return;
  const p = refPayloadFrom(a);
  if (p) { try { def.nav(p, a); } catch (err) { console.warn('ref nav failed', err); } }
});

// ---- hovercard: a single shared popover, reused for every hover ----
let _hcEl = null, _hcShowTimer = null, _hcHideTimer = null, _hcToken = 0;
const _hasHover = !!(window.matchMedia && window.matchMedia('(hover: hover)').matches);

function hovercardEl() {
  if (_hcEl) return _hcEl;
  _hcEl = document.createElement('div');
  _hcEl.className = 'ref-hovercard';
  _hcEl.setAttribute('role', 'tooltip');
  _hcEl.hidden = true;
  _hcEl.addEventListener('mouseenter', () => clearTimeout(_hcHideTimer));
  _hcEl.addEventListener('mouseleave', hideHovercard);
  document.body.appendChild(_hcEl);
  return _hcEl;
}

function positionHovercard(anchor) {
  const el = hovercardEl();
  const r = anchor.getBoundingClientRect();
  el.hidden = false; // measure with content present
  const cw = el.offsetWidth, ch = el.offsetHeight;
  let left = Math.max(window.scrollX + 8,
    Math.min(r.left + window.scrollX, window.scrollX + document.documentElement.clientWidth - cw - 8));
  let top = r.top + window.scrollY - ch - 8;
  if (r.top - ch - 8 < 0) top = r.bottom + window.scrollY + 8; // flip below if clipped
  el.style.left = left + 'px';
  el.style.top = top + 'px';
}

async function showHovercardFor(anchor) {
  const def = REF_KINDS[anchor.dataset.refKind];
  if (!def || typeof def.hover !== 'function') return;
  const host = anchor.closest('#doc [data-addr]');
  _hcSourceAddr = host ? host.dataset.addr : null;
  const p = refPayloadFrom(anchor);
  if (!p) return;
  const token = ++_hcToken; // guards async + re-render races: last hover wins
  let html = null;
  try { html = await def.hover(p); } catch (e) { html = null; }
  if (token !== _hcToken || !html || !anchor.isConnected) return;
  const el = hovercardEl();
  el.innerHTML = html;
  positionHovercard(anchor);
}

function scheduleShow(anchor) {
  clearTimeout(_hcHideTimer); clearTimeout(_hcShowTimer);
  _hcShowTimer = setTimeout(() => showHovercardFor(anchor), 220);
}
function hideHovercard() {
  clearTimeout(_hcShowTimer);
  _hcHideTimer = setTimeout(() => { _hcToken++; if (_hcEl) _hcEl.hidden = true; }, 120);
}

if (_hasHover) {
  document.addEventListener('mouseover', (e) => {
    const a = e.target.closest('a.ref-link[data-ref-hover]');
    if (a) scheduleShow(a);
  });
  document.addEventListener('mouseout', (e) => {
    const a = e.target.closest('a.ref-link[data-ref-hover]');
    if (a && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest('.ref-hovercard'))) hideHovercard();
  });
}
// Keyboard accessibility (always on — focus is real on touch+keyboard too).
document.addEventListener('focusin', (e) => {
  const a = e.target.closest('a.ref-link[data-ref-hover]');
  if (a) showHovercardFor(a);
});
document.addEventListener('focusout', (e) => {
  if (e.target.closest('a.ref-link[data-ref-hover]')) hideHovercard();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && _hcEl && !_hcEl.hidden) { _hcToken++; _hcEl.hidden = true; }
  if (timelineArrowShortcutAllowed(e)) {
    const delta = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0;
    if (delta) {
      if (activeFamilyGraph) {
        const points = selectableFamilyGraphPoints();
        if (!points.length) return;
        const transitionTarget = selectedFamilyTransitionId
          ? familyTransitionArrowTarget(delta)
          : null;
        const currentIndex = points.findIndex(p => p.point_id === activeFamilyPointId);
        const current = currentIndex < 0 ? (delta > 0 ? -1 : points.length) : currentIndex;
        const next = transitionTarget ? points.indexOf(transitionTarget)
          : Math.max(0, Math.min(points.length - 1, current + delta));
        if (transitionTarget || next !== currentIndex) {
          e.preventDefault();
          const nextPoint = transitionTarget || points[next];
          activateFamilyGraphPoint(
            nextPoint,
            selectedFamilyTransitionId
              ? { skipTransition: true } : undefined,
          );
        }
      } else {
        const nextIdx = Math.max(0, Math.min(changeDates.length - 1, curDateIdx + delta));
        if (nextIdx !== curDateIdx) {
          e.preventDefault();
          selectDate(nextIdx);
        }
      }
    }
  }
});
window.addEventListener('scroll', () => { if (_hcEl && !_hcEl.hidden) hideHovercard(); }, true);

function timelineArrowShortcutAllowed(e) {
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false;
  if (!['law', 'expression-compare', 'transition'].includes(mode)) return false;
  if (activeFamilyGraph ? !familyGraphTimelinePoints.length : !changeDates.length) return false;
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return false;
  const target = e.target;
  if (!target || !target.closest) return true;
  // The dossier is itself a keyboard navigation stop.  Keep arrows active
  // even when focus is on its action/mode button; text-entry controls retain
  // their native cursor movement.
  if (mode === 'transition' && !target.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""]')) {
    return true;
  }
  // Axis ticks and legislative-transition markers are real keyboard controls. Keep
  // arrow navigation active while one of them has focus; ordinary buttons
  // retain their native behaviour.
  if (target.closest('.timeaxis')) return true;
  return !target.closest(
    'input, textarea, select, button, a, summary, [contenteditable="true"], [contenteditable=""]'
  );
}

// Sync hovercard content for an amending act. Returns null (→ no card) if the
// source is unknown, so the link still navigates but nothing pops.
function sourceHovercardHtml(id) {
  const src = sourceById[id];
  if (!src) return null;
  const am = amendmentList().find(a => a.source_id === id);
  const effDates = [...new Set(transitions.filter(t => t.source_id === id).map(t => t.effective_date))].sort();
  const sourceRef = transitionSourceRef(transitions.find(t => t.source_id === id && transitionSourceRef(t)));
  let h = `<div class="hc-title">${escHtml(src.title || src.canonical_id || id)}</div><dl class="hc-meta">`;
  if (src.canonical_id) h += `<div><dt>${escHtml(tr('amendingAct'))}</dt><dd>${escHtml(src.canonical_id)}</dd></div>`;
  if (src.date) h += `<div><dt>${escHtml(tr('givenDate'))}</dt><dd>${escHtml(src.date)}</dd></div>`;
  if (effDates.length) h += `<div><dt>${escHtml(tr('effectiveLbl'))}</dt><dd>${escHtml(effDates.join(', '))}</dd></div>`;
  if (am) h += `<div><dt>${escHtml(tr('amendWhat'))}</dt><dd>${escHtml(tr('targetings', am.opCount))}</dd></div>`;
  if (sourceRef) h += `<div><dt>${escHtml(tr('prepWorks'))}</dt><dd>${prepWorksHtml(sourceRef)}</dd></div>`;
  return h + `</dl>`;
}

function transitionSourceRef(t) {
  return t ? (t.source_ref || t.he_ref || '') : '';
}

function indexInterlinks() {
  interlinksByRenderedAddress = new Map();
  for (const row of interlinks) {
    if (!row.rendered_address) continue;
    let rows = interlinksByRenderedAddress.get(row.rendered_address);
    if (!rows) { rows = []; interlinksByRenderedAddress.set(row.rendered_address, rows); }
    rows.push(row);
  }
}

function indexInterlinkTargets(rows) {
  interlinkTargetsByKey = new Map();
  for (const row of rows || []) {
    if (row.target_key) interlinkTargetsByKey.set(row.target_key, row);
  }
}

// =====================================================================
// Surface overlays: rich semantic layers (defined terms, term uses, temporal
// markers, frame badges). Each row carries the SAME rendered_* span columns as
// interlinks; we place markers identically. Code defensively — tolerate
// missing/extra columns; never throw.
// =====================================================================
function indexSurfaceOverlays() {
  overlaysByRenderedAddress = new Map();
  overlaysById = new Map();
  for (const row of surfaceOverlays) {
    if (row && row.overlay_id != null) overlaysById.set(String(row.overlay_id), row);
    const addr = row && String(row.rendered_address || '').trim();
    if (!addr) continue;
    let rows = overlaysByRenderedAddress.get(addr);
    if (!rows) { rows = []; overlaysByRenderedAddress.set(addr, rows); }
    rows.push(row);
  }
}

// End column for a span row: tolerate either an explicit end (rendered_char_end)
// or a length (rendered_char_len / rendered_length). Mirrors what interlink
// rows carry while degrading gracefully on the alternate shape.
function spanEnd(row, start) {
  const explicit = Number(row.rendered_char_end);
  if (Number.isInteger(explicit)) return explicit;
  const len = Number(row.rendered_char_len != null ? row.rendered_char_len : row.rendered_length);
  if (Number.isInteger(len) && Number.isInteger(start)) return start + len;
  return NaN;
}

function overlayActiveAt(row, date) {
  if (date && row.rendered_effective_date && row.rendered_effective_date !== date) return false;
  if (date && row.valid_at_start && row.valid_at_start > date) return false;
  if (date && row.valid_at_end && row.valid_at_end < date) return false;
  return true;
}

// Overlays of a given segment that are (a) of an ENABLED kind, (b) active on
// the selected date, (c) place onto a valid char range within the text.
function renderedOverlaysForSegment(addr, segmentIndex, text) {
  const rows = overlaysByRenderedAddress.get(addr) || [];
  return rows
    .filter(row => enabledOverlayKinds.has(String(row.kind || '')))
    .filter(row => Number(row.rendered_segment_index) === segmentIndex
      && overlayActiveAt(row, changeDates[curDateIdx]))
    .map(row => {
      const start = Number(row.rendered_char_start);
      return { row, start, end: spanEnd(row, start) };
    })
    .filter(item => Number.isInteger(item.start) && Number.isInteger(item.end)
      && item.start >= 0 && item.end > item.start && item.end <= text.length)
    .sort((a, b) => a.start - b.start || a.end - b.end);
}

function overlayLinks(row) {
  return jsonArray(row && row.links_json).filter(l => l && typeof l === 'object');
}

function overlayPayload(row) {
  return jsonObj(row && row.payload_json);
}

// Human label for a payload key; falls back to the raw key (snake → spaced).
function overlayFieldLabel(key) {
  return tr('overlayField_' + key) || String(key).replace(/_/g, ' ');
}

// Resolve a link target (overlay or node) to a short display string.
function overlayLinkLabel(link) {
  if (link.target_overlay_id != null) {
    const t = overlaysById.get(String(link.target_overlay_id));
    if (t) return t.label || t.overlay_id;
    return String(link.target_overlay_id);
  }
  if (link.target_node_id != null) return String(link.target_node_id);
  return '';
}

// Surface-fact hovercard for an overlay row: kind heading + the typed payload
// facts + any co-located links. Never states a legal conclusion.
function overlayHovercardHtml(row) {
  if (!row) return null;
  const kind = String(row.kind || '');
  const payload = overlayPayload(row);
  const links = overlayLinks(row);
  const title = row.label || tr('overlayLayer_' + kind) || kind;
  let h = `<div class="hc-title">${escHtml(title)}</div>`;
  h += `<div class="hc-status-row">`
    + `<span class="hc-status hc-overlay-${escAttr(kind)}">${escHtml(tr('overlayLayer_' + kind) || kind)}</span>`;
  if (kind === 'term_use' && row.overlay_status) {
    h += `<span class="hc-citekind">${escHtml(row.overlay_status)}</span>`;
  }
  h += `</div>`;
  // defined_term: surface usage count when the lane supplied it.
  if (kind === 'defined_term' && payload.use_count != null) {
    h += `<div class="hc-overlay-note">${escHtml(tr('overlayUsedNTimes', Number(payload.use_count)))}</div>`;
  }
  // The typed payload facts (surface description only).
  const keys = Object.keys(payload).filter(k => payload[k] != null && payload[k] !== '' && typeof payload[k] !== 'object');
  if (keys.length) {
    h += `<dl class="hc-meta">`;
    for (const k of keys) {
      h += `<div><dt>${escHtml(overlayFieldLabel(k))}</dt><dd>${escHtml(String(payload[k]))}</dd></div>`;
    }
    h += `</dl>`;
  }
  // Co-located links (e.g. a sanction frame's references; a term use's
  // definition). Listed as surface relations, not navigations of legal weight.
  if (links.length) {
    h += `<div class="hc-overlay-links"><div class="hc-overlay-links-lbl">${escHtml(tr('overlayLinks'))}</div><ul>`;
    for (const link of links) {
      const label = overlayLinkLabel(link);
      const rel = link.rel ? `${escHtml(link.rel)}: ` : '';
      h += `<li>${rel}${escHtml(label)}</li>`;
    }
    h += `</ul></div>`;
  }
  return h;
}

function jsonObj(value) {
  if (!value) return {};
  if (typeof value === 'object') return value;
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch (e) {
    return {};
  }
}

function jsonArray(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value;
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [];
  } catch (e) {
    return [];
  }
}

function semanticTargetForRow(row) {
  const detail = jsonObj(row && row.detail_json);
  return detail.target_key ? interlinkTargetsByKey.get(detail.target_key) : null;
}

function semanticTargetHierarchy(target) {
  const hierarchy = jsonArray(target && target.hierarchy_json);
  return Array.isArray(hierarchy) ? hierarchy : [];
}

function semanticTargetLinks(row, target) {
  const detail = jsonObj(row && row.detail_json);
  const links = [
    ...jsonArray(target && target.target_links_json),
    ...jsonArray(detail.links),
  ];
  const seen = new Set();
  const out = [];
  for (const link of links) {
    if (!link || !link.url || seen.has(link.url)) continue;
    seen.add(link.url);
    out.push({
      rel: link.rel || '',
      label: link.label || link.title || link.rel || tr('interlinkOpenTarget'),
      url: link.url,
    });
  }
  const fallbackUrl = (target && target.target_url) || row.target_url || '';
  if (fallbackUrl && !seen.has(fallbackUrl)) {
    out.unshift({ rel: 'target', label: tr('interlinkOpenTarget'), url: fallbackUrl });
  }
  return out;
}

// Surface kind (xml_ref / prose_ref / metadata_ref …) → a coarse citation
// class for the hovercard: cross-statute / internal / EU / treaty. Internal vs
// cross is decided by whether the target act equals the source act.
function semanticCiteKindLabel(row) {
  const workId = String((row && row.target_work_id) || '').toLowerCase();
  if (workId.startsWith('eu:') || workId.startsWith('eu/')) return tr('citeKindEU');
  if (/treaty|sops|sopimussarja/.test(workId)) return tr('citeKindTreaty');
  if (semanticIsInternalRef(row)) return tr('citeKindInternal');
  return tr('citeKindCross');
}

// Candidate target works for an AMBIGUOUS interlink (pipe-joined in the row).
function semanticCandidateWorks(row) {
  const raw = String((row && row.candidate_work_ids) || '').trim();
  if (!raw) return [];
  return raw.split('|').map(s => s.trim()).filter(Boolean);
}

// Read the resolution_set carried in detail_json (Sol §C). Returns
// {kind, construction, completeness, members:[{target_locator,target_work_id,
// member_status,...}]} or null when the row carries no set (legacy single-target
// row). These are the RESOLVED members of a range/coordination — NOT the one-of-K
// ambiguity candidate_set (read separately by semanticCandidateSet).
function semanticResolutionSet(row) {
  const detail = jsonObj(row && row.detail_json);
  const raw = detail.resolution_set_json;
  if (!raw) return null;
  let parsed;
  try { parsed = typeof raw === 'object' ? raw : JSON.parse(raw); }
  catch (e) { return null; }
  if (!parsed || !Array.isArray(parsed.members)) return null;
  return parsed;
}

// Read the SEPARATE one-of-K ambiguity candidate_set carried in detail_json
// (Sol §C). Returns {members:[{disambiguates,candidate_work_ids,status}]} or null.
// Distinct from the resolution_set: exactly one candidate is meant, unknown which.
function semanticCandidateSet(row) {
  const detail = jsonObj(row && row.detail_json);
  const raw = detail.candidate_set_json;
  if (!raw) return null;
  let parsed;
  try { parsed = typeof raw === 'object' ? raw : JSON.parse(raw); }
  catch (e) { return null; }
  if (!parsed || !Array.isArray(parsed.members)) return null;
  return parsed;
}

// In-act address for a resolution-set member that targets the loaded act, else
// null. Reuses the same locator→address normalization as single-target refs.
function memberInternalAddr(member) {
  const workId = String(member.target_work_id || '');
  const localId = workId.split(':').pop();
  const targetId = canonicalManifestStatuteId(workId) || canonicalManifestStatuteId(localId);
  const isThisAct = (!workId && member.target_locator)
    || (targetId && targetId === currentStatuteId);
  if (!isThisAct) return null;
  const loc = String(member.target_locator || '').trim();
  if (!loc) return null;
  if (/[a-z_]+:/i.test(loc)) return normalizeLocatorAddr(loc);
  const raw = loc.toLowerCase().replace(/[§.\s]/g, '');
  return raw ? `section:${raw}` : null;
}

// Transclusion list for a set-valued reference: one entry per RESOLVED member
// (Sol §C). Each entry shows the member locator + (when known) its per-member
// status at the selected date; same-act members are live jumps. Singletons render
// nothing (the rest of the card already describes the one target). Never paints a
// fake target. The members are the resolved denotation of a range/coordination —
// completeness is not proved, so the header is neutral about totality.
function semanticResolutionSetHtml(row) {
  const rs = semanticResolutionSet(row);
  if (!rs) return '';
  const members = rs.members || [];
  if (rs.kind === 'singleton' || members.length <= 1) return '';
  let h = `<div class="hc-resolution-set hc-resolution-${escAttr(rs.kind || 'set')}"`
    + (rs.construction ? ` data-construction="${escAttr(rs.construction)}"` : '') + `>`;
  h += `<div class="hc-resolution-lbl">${escHtml(tr('semanticResolutionSet') || 'Viittaa säännöksiin')}</div>`;
  h += `<ul class="hc-resolution-members">`;
  for (const member of members) {
    const label = String(member.target_locator || member.target_work_id || '').trim()
      || tr('semanticResolutionMemberUnknown') || '?';
    const addr = memberInternalAddr(member);
    const memberStatus = String(member.member_status || '').trim();
    const statusChip = memberStatus
      ? ` <span class="hc-resolution-member-status">${escHtml(memberStatus)}</span>` : '';
    if (addr) {
      h += `<li><a href="#" class="hc-resolution-member hc-internal-jump" `
        + `data-internal-addr="${escAttr(addr)}">${escHtml(label)}</a>${statusChip}</li>`;
    } else {
      h += `<li><span class="hc-resolution-member">${escHtml(label)}</span>${statusChip}</li>`;
    }
  }
  h += `</ul></div>`;
  return h;
}

// A merged reference expression may carry a SEPARATE one-of-K ambiguity
// candidate_set (Sol §C) — kept distinct from the resolution_set. Renders the
// candidate alternatives under their own header so the viewer never presents an
// unresolved candidate as a resolved member.
function semanticCandidateSetHtml(row) {
  const cs = semanticCandidateSet(row);
  if (!cs) return '';
  const members = cs.members || [];
  if (!members.length) return '';
  let h = `<div class="hc-candidates hc-candidate-set">`;
  h += `<div class="hc-candidates-lbl">${escHtml(tr('semanticCandidates') || 'Ehdokkaat')}</div><ul>`;
  for (const member of members) {
    const cands = Array.isArray(member.candidate_work_ids) ? member.candidate_work_ids : [];
    for (const c of cands) h += `<li>${escHtml(String(c))}</li>`;
  }
  h += `</ul></div>`;
  return h;
}

function semanticInterlinkHovercardHtml(row) {
  if (!row) return null;
  const status = semanticRefStatus(row);
  const target = semanticTargetForRow(row);
  const targetDetail = jsonObj(target && target.detail_json);
  const links = semanticTargetLinks(row, target);
  const isInternal = semanticIsInternalRef(row);
  const title = (target && target.title) || row.target_work_id || row.surface_text || row.interlink_id || '';
  let h = `<div class="hc-title">${escHtml(title)}</div>`;
  // Status badge + citation-kind chip headline the card so the affordance the
  // user just hovered is named explicitly.
  h += `<div class="hc-status-row">`
    + `<span class="hc-status hc-status-${status}">${escHtml(tr('semanticStatus_' + status) || status)}</span>`
    + `<span class="hc-citekind">${escHtml(semanticCiteKindLabel(row))}</span>`
    + `</div>`;
  // RESOLUTION SET (Sol §C): a set-valued reference — a range
  // ("69 d–69 g §:ssä") or a coordination ("28 tai 69 c §:ssä") — is ONE anchor
  // whose denotation is several RESOLVED members (not one-of-K candidates).
  // List every member with per-member status; same-act members get a live jump.
  h += semanticResolutionSetHtml(row);
  // SEPARATE candidate_set: a one-of-K ambiguity carried on the merged
  // expression, shown distinctly from the resolution_set.
  h += semanticCandidateSetHtml(row);
  // AMBIGUOUS single row: list the candidate works the resolver could not
  // disambiguate (the per-row candidate_work_ids column path, unchanged).
  if (status === 'ambiguous') {
    const cands = semanticCandidateWorks(row);
    if (cands.length) {
      h += `<div class="hc-candidates"><div class="hc-candidates-lbl">${escHtml(tr('semanticCandidates'))}</div><ul>`;
      for (const c of cands) h += `<li>${escHtml(c)}</li>`;
      h += `</ul></div>`;
    }
  }
  // BROKEN: name the affordance — the target was repealed/renumbered since.
  if (status === 'broken') {
    h += `<div class="hc-broken-note">${escHtml(tr('semanticBrokenNote'))}</div>`;
  }
  const hierarchy = semanticTargetHierarchy(target);
  if (hierarchy.length) {
    h += `<div class="hc-path">${hierarchy.map(part => {
      const label = [part.label, part.title].filter(Boolean).join(' ');
      return escHtml(label || part.kind || '');
    }).filter(Boolean).join(' › ')}</div>`;
  } else if (target && target.locator_label) {
    h += `<div class="hc-path">${escHtml(target.locator_label)}</div>`;
  }
  // Internal references transclude LIVE from the loaded act (the viewer already
  // has the whole document), never from a precomputed preview field. External /
  // cross-statute links keep their precomputed preview (their target isn't loaded).
  if (isInternal) {
    const addr = semanticInternalAddr(row, target);
    const tgt = internalRefTargetState(row, target);
    if (tgt.state === 'active') {
      const snippet = liveTransclusionSnippet(addr);
      h += `<div class="hc-internal-source">${escHtml(tr('interlinkInternalLive'))}</div>`;
      if (snippet) {
        h += `<a href="#" class="hc-preview hc-preview-live hc-internal-jump" data-internal-addr="${escAttr(addr)}">${escHtml(snippet)}</a>`;
      } else {
        h += `<div class="hc-internal-absent">${escHtml(tr('interlinkInternalNotPresent'))}</div>`;
      }
    } else if (tgt.state === 'inactive') {
      const noteKey = tgt.reason === 'expiry' ? 'interlinkInternalExpired' : 'interlinkInternalRepealed';
      h += `<div class="hc-internal-inactive">${escHtml(tr(noteKey))}</div>`;
      const jumpLabel = tr('interlinkInternalInactiveJump', prettyAddr(tgt.addr));
      h += `<a href="#" class="hc-preview hc-preview-tombstone hc-internal-jump" data-internal-addr="${escAttr(addr)}">${escHtml(jumpLabel)}</a>`;
    } else {
      // Target not in the rendered tree at all on this date — never a fabricated preview.
      h += `<div class="hc-internal-absent">${escHtml(tr('interlinkInternalNotPresent'))}</div>`;
    }
  } else if (target && target.preview_text) {
    h += `<div class="hc-preview">${escHtml(target.preview_text)}</div>`;
  }
  if (links.length) {
    h += `<div class="hc-actions">`;
    for (const link of links) {
      h += `<a href="${escAttr(link.url)}" target="_blank" rel="noopener noreferrer">${escHtml(link.label)}</a>`;
    }
    h += `</div>`;
  }
  h += `<dl class="hc-meta">`;
  if (row.surface_text) h += `<div><dt>${escHtml(tr('interlinkSurface'))}</dt><dd>${escHtml(row.surface_text)}</dd></div>`;
  if (row.role) h += `<div><dt>${escHtml(tr('interlinkRole'))}</dt><dd>${escHtml(row.role)}</dd></div>`;
  if (row.target_work_id) h += `<div><dt>${escHtml(tr('interlinkTarget'))}</dt><dd>${escHtml(row.target_work_id)}</dd></div>`;
  if (row.target_locator) h += `<div><dt>${escHtml(tr('interlinkLocator'))}</dt><dd>${escHtml(row.target_locator)}</dd></div>`;
  // Precomputed-preview metadata is meaningless for internal refs (their text is
  // pulled live), so suppress it for them; keep it for cross/external targets.
  if (!isInternal && target && target.preview_status) h += `<div><dt>${escHtml(tr('interlinkPreviewStatus'))}</dt><dd>${escHtml(target.preview_status)}</dd></div>`;
  if (!isInternal && targetDetail.preview_date_consolidated) {
    h += `<div><dt>${escHtml(tr('interlinkPreviewDate'))}</dt><dd>${escHtml(targetDetail.preview_date_consolidated)}</dd></div>`;
  }
  if (!isInternal && targetDetail.preview_version_tag) {
    h += `<div><dt>${escHtml(tr('interlinkPreviewVersion'))}</dt><dd>${escHtml(targetDetail.preview_version_tag)}</dd></div>`;
  }
  if (row.resolution_status) h += `<div><dt>${escHtml(tr('interlinkStatus'))}</dt><dd>${escHtml(row.resolution_status)}</dd></div>`;
  if (row.confidence) h += `<div><dt>${escHtml(tr('interlinkConfidence'))}</dt><dd>${escHtml(row.confidence)}</dd></div>`;
  if (row.resolver_id) h += `<div><dt>${escHtml(tr('interlinkResolver'))}</dt><dd>${escHtml(row.resolver_id)}</dd></div>`;
  return h + `</dl>`;
}

function interlinkActiveAt(row, date) {
  if (date && row.rendered_effective_date && row.rendered_effective_date !== date) return false;
  if (date && row.valid_at_start && row.valid_at_start > date) return false;
  if (date && row.valid_at_end && row.valid_at_end < date) return false;
  return true;
}

// Placement-v0 surface normalization (mirror of the Python placer): NBSP→space,
// whitespace runs→single space, the dash class→'-'. Used to validate a placed
// span against the live rendered text without rejecting normalized placements
// (e.g. an NBSP source surface painted over a plain-space rendered image).
function normalizePlacementSurface(s) {
  return String(s == null ? '' : s)
    .replace(/[ \s]+/g, ' ')
    .replace(/[-‐‑‒–—―−]/g, '-');
}

// One written reference occurrence → one painted anchor. v0 carries the grouping
// id + resolution_set inside detail_json; older rows without it degrade to a
// per-row anchor (occurrence id falls back to interlink_id).
function interlinkOccurrenceId(row) {
  const detail = jsonObj(row && row.detail_json);
  return detail.surface_occurrence_id || (row && row.interlink_id) || '';
}

function renderedInterlinksForSegment(addr, segmentIndex, text) {
  const rows = interlinksByRenderedAddress.get(addr) || [];
  const placed = rows
    .filter(row => Number(row.rendered_segment_index) === segmentIndex && interlinkActiveAt(row, changeDates[curDateIdx]))
    .map(row => ({ row, start: Number(row.rendered_char_start), end: Number(row.rendered_char_end) }))
    .filter(item => Number.isInteger(item.start) && Number.isInteger(item.end)
      && item.start >= 0 && item.end > item.start && item.end <= text.length)
    // Validate the placed span against the rendered text up to normalization, so
    // normalized placements (NBSP/whitespace/dash differences) are not rejected
    // while a stale span over unrelated text still is.
    .filter(item => !item.row.surface_text
      || normalizePlacementSurface(text.slice(item.start, item.end))
         === normalizePlacementSurface(item.row.surface_text))
    .sort((a, b) => a.start - b.start || a.end - b.end);
  // One anchor per source occurrence: the placer already emits one row per
  // (occurrence, date), but guard against duplicates from legacy/per-target rows.
  const seen = new Set();
  const out = [];
  for (const item of placed) {
    const occ = interlinkOccurrenceId(item.row);
    const key = occ + '@' + item.start + ':' + item.end;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

function renderTextWithInterlinks(addr, segmentIndex, text) {
  // The existing inline-citation layer renders only when its toggle (the
  // `reference` overlay kind) is on (default). Overlay layers render per the
  // enabled-kinds set. Both are placed by the SAME rendered-span machinery,
  // then merged into one left-to-right, non-overlapping marker stream.
  const refsOn = enabledOverlayKinds.has('reference');
  const interlinkSpans = refsOn
    ? renderedInterlinksForSegment(addr, segmentIndex, text).map(s => ({ ...s, _layer: 'semantic' }))
    : [];
  const overlaySpans = renderedOverlaysForSegment(addr, segmentIndex, text)
    // The `reference` overlay kind is the same conceptual layer as interlinks;
    // when interlinks already render it, don't double-mark.
    .filter(s => !(refsOn && String(s.row.kind || '') === 'reference'))
    .map(s => ({ ...s, _layer: 'overlay' }));
  const spans = [...interlinkSpans, ...overlaySpans]
    .sort((a, b) => a.start - b.start || a.end - b.end);
  if (!spans.length) return escHtml(text);
  let html = '', pos = 0;
  for (const span of spans) {
    if (span.start < pos) continue;   // skip overlaps; first (leftmost) wins
    html += escHtml(text.slice(pos, span.start));
    const surface = text.slice(span.start, span.end);
    if (span._layer === 'semantic') {
      html += refLink('semantic', { ...span.row, text: surface }, surface);
    } else {
      html += refLink('overlay', { ...span.row, text: surface }, surface);
    }
    pos = span.end;
  }
  html += escHtml(text.slice(pos));
  return html;
}

function pushMapList(map, key, row) {
  if (!key) return;
  let rows = map.get(key);
  if (!rows) { rows = []; map.set(key, rows); }
  rows.push(row);
}

function evidenceSeverityRank(row) {
  const s = (row && row.severity) || '';
  if (s === 'error' || s === 'critical') return 3;
  if (s === 'warning' || s === 'warn') return 2;
  return 1;
}

function evidenceSeverityClass(row) {
  const rank = evidenceSeverityRank(row);
  return rank >= 3 ? 'error' : rank === 2 ? 'warn' : 'info';
}

function findingCatalogEntry(kind) {
  const catalog = window.LAWVM_FINDING_CATALOG;
  const findings = catalog && catalog.findings;
  if (!findings || !kind) return null;
  const entry = findings[kind];
  return entry && typeof entry === 'object' ? entry : null;
}

function evidenceDetailFields(row) {
  const raw = jsonObj(row && row.detail_json);
  const nested = (raw.detail && typeof raw.detail === 'object' && !Array.isArray(raw.detail))
    ? raw.detail
    : {};
  const pick = (...values) => {
    for (const value of values) {
      if (typeof value === 'string' && value.trim()) return value.trim();
    }
    return '';
  };
  return {
    reason: pick(nested.reason, raw.reason),
    reason_code: pick(nested.reason_code, raw.reason_code),
    witness_rule_id: pick(nested.witness_rule_id, raw.witness_rule_id),
  };
}

function evidenceRegistryDescription(row) {
  const entry = findingCatalogEntry(row && row.kind);
  return entry && entry.description ? String(entry.description).trim() : '';
}

function indexEvidenceEvents() {
  evidenceBySource = new Map();
  evidenceByDate = new Map();
  evidenceWithAddress = [];
  for (const row of evidenceEvents) {
    pushMapList(evidenceBySource, row.source_id || '', row);
    pushMapList(evidenceByDate, row.effective_date || '', row);
    if (row.target_address) evidenceWithAddress.push(row);
  }
}

function addressesRelated(a, b) {
  if (!a || !b) return false;
  return a === b || a.startsWith(b + '/') || b.startsWith(a + '/');
}

function sortEvidenceRows(rows) {
  return rows.sort((a, b) =>
    evidenceSeverityRank(b) - evidenceSeverityRank(a)
    || String(a.event_id || '').localeCompare(String(b.event_id || '')));
}

function dedupeEvidenceRows(rows) {
  const out = [];
  const seen = new Set();
  for (const row of rows) {
    const key = row.event_id || `${row.surface}|${row.kind}|${row.source_id}|${row.target_address}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(row);
  }
  return sortEvidenceRows(out);
}

function evidenceRelatedToAddress(addr) {
  if (!addr || !evidenceWithAddress.length) return [];
  return dedupeEvidenceRows(evidenceWithAddress.filter(row => addressesRelated(addr, row.target_address)));
}

function evidenceForSource(sourceId) {
  return dedupeEvidenceRows([...(evidenceBySource.get(sourceId || '') || [])]);
}

function evidenceForChange(addr, date, sourceId) {
  const rows = [];
  for (const row of evidenceRelatedToAddress(addr)) {
    if (row.effective_date && date && row.effective_date !== date) continue;
    if (row.source_id && sourceId && row.source_id !== sourceId) continue;
    rows.push(row);
  }
  return dedupeEvidenceRows(rows);
}

function evidenceLabel(row) {
  const kind = String((row && row.kind) || '').trim();
  // Kind-level gloss: registry description only. detail.message is ignored —
  // it is usually a paraphrase of the same kind fact. Non-registry surfaces
  // (pathology / failed_op titles) keep their export title.
  const registry = evidenceRegistryDescription(row);
  if (registry) return registry;
  const title = String((row && row.title) || '').trim();
  if (title && title !== kind) return title;
  return title || kind || (row && row.surface) || (row && row.event_id) || tr('evidence');
}

function evidenceMetaHtml(row) {
  const fields = evidenceDetailFields(row);
  const bits = [];
  if (row.surface) bits.push(escHtml(row.surface));
  if (row.role) bits.push(escHtml(row.role));
  if (row.phase) bits.push(escHtml(row.phase));
  if (row.source_id) bits.push(refLink('source', { id: row.source_id }, row.source_id));
  if (row.effective_date) bits.push(refLink('date', { date: row.effective_date, addr: row.target_address || undefined }, row.effective_date));
  if (row.target_address) bits.push(escHtml(prettyAddr(row.target_address)));
  const ruleId = fields.witness_rule_id || row.rule_id || '';
  if (ruleId && ruleId !== row.kind) bits.push(escHtml(ruleId));
  return bits.join(' · ');
}

function evidenceBodyHtml(row) {
  // Occurrence-specific structured fields only — never a second English essay.
  const fields = evidenceDetailFields(row);
  const label = evidenceLabel(row);
  const kind = String((row && row.kind) || '').trim();
  const parts = [];
  if (fields.reason_code) {
    parts.push(
      `<div class="evidence-reason"><span class="evidence-explain-lbl">${escHtml(tr('evidenceReason'))}</span>`
      + ` <code>${escHtml(fields.reason_code)}</code></div>`
    );
  } else if (fields.reason && fields.reason !== label && fields.reason !== kind) {
    parts.push(
      `<div class="evidence-reason"><span class="evidence-explain-lbl">${escHtml(tr('evidenceReason'))}</span>`
      + ` ${escHtml(fields.reason)}</div>`
    );
  }
  return parts.join('');
}

function evidenceListHtml(rows, title, opts) {
  const items = dedupeEvidenceRows(rows || []);
  if (!items.length) return '';
  const open = !opts || opts.open !== false;
  const extraClass = opts && opts.className ? ` ${escAttr(opts.className)}` : '';
  let html = `<details class="evidence-list${extraClass}"${open ? ' open' : ''}><summary>${escHtml(title || tr('evidenceListTitle', items.length))}</summary>`;
  for (const row of items) {
    const cls = evidenceSeverityClass(row);
    const kind = String(row.kind || row.surface || '').trim();
    const label = evidenceLabel(row);
    html += `<div class="evidence-item ev-${cls}">`
      + `<div class="evidence-item-head">`
      + (kind ? `<span class="evidence-kind">${escHtml(kind)}</span>` : '')
      + (label && label !== kind
        ? `<span class="evidence-title">${escHtml(label)}</span>`
        : '')
      + `</div>`;
    const body = evidenceBodyHtml(row);
    if (body) html += body;
    const meta = evidenceMetaHtml(row);
    if (meta) html += `<div class="evidence-meta">${meta}</div>`;
    html += `</div>`;
  }
  html += `</details>`;
  return html;
}

function indexDisplayNodes(rows) {
  displayNodeByDateAddress = new Map();
  displayRowsByAddress = new Map();
  for (const row of rows || []) {
    if (!row.date || !row.address) continue;
    displayNodeByDateAddress.set(`${row.date}\n${row.address}`, row);
    const byDate = displayRowsByAddress.get(row.address) || [];
    byDate.push(row);
    displayRowsByAddress.set(row.address, byDate);
  }
  for (const byDate of displayRowsByAddress.values()) {
    byDate.sort((a, b) => String(a.date).localeCompare(String(b.date)));
  }
}

function displayNodeFor(addr, date) {
  if (!addr || !date) return null;
  const exact = displayNodeByDateAddress.get(`${date}\n${addr}`);
  if (exact) return exact;
  // A shared bilingual work clock can expose a date for which this language
  // has no hash-checked checkpoint/display projection (for example SV
  // 2026-06-26 in Ulkomaalaislaki). Keep structural headings readable by using
  // the latest *earlier* display metadata only; the source-gap badge still
  // makes clear that this is not a hash-checked state for the selected date.
  const byDate = displayRowsByAddress.get(addr) || [];
  for (let i = byDate.length - 1; i >= 0; i -= 1) {
    if (String(byDate[i].date) <= String(date)) return byDate[i];
  }
  return null;
}

function selectedDisplayDate() {
  if (activeFamilyGraph && familyOriginPoint) {
    return familyOriginPoint.date || familyOriginPoint.local_checkpoint_date || '';
  }
  return changeDates[curDateIdx] || '';
}

function displayLabelHeading(addr, node) {
  if (node) return { label: kindLabel(node, 0), heading: nodeHeading(node) };
  const [k, n] = addr.split('/').pop().split(':');
  const display = displayNodeFor(addr, selectedDisplayDate());
  if (!display) return { label: J.addrSeg(k, n), heading: '' };
  return {
    label: J.kindLabel(display.kind || k, display.num || '', display.label || n, parseInt(n || '0', 10) || 0),
    heading: display.heading || '',
  };
}

// Navigate to an amending act in the Amendments view.
function goToAmendment(sourceId) {
  if (!sourceId) return;
  selectedSourceId = sourceId;
  setMode('amendments');
  const workLoad = captureWorkLoad();
  setTimeout(() => {
    if (!workLoadStillCurrent(workLoad) || mode !== 'amendments' || selectedSourceId !== sourceId) return;
    const li = document.querySelector(`.amend-item[data-src="${cssEsc(sourceId)}"]`);
    if (li) {
      li.scrollIntoView({ block: 'nearest' });
      li.classList.add('flash');
      setTimeout(() => li.classList.remove('flash'), 1200);
    }
  }, 30);
}

// ---- content blob decoding (BLOB → Uint8Array → JSON) ----
// Required content is independently bound to the existing Core structural hash.
// This frozen recipe intentionally ignores attrs; it proves structural content,
// not the semantics of auxiliary attributes or the correctness of legislation.
function decodedStructuralHash(node, admitField = () => {}) {
  const chunks = [];
  const encoder = new TextEncoder();
  function text(value) {
    if (!value.isWellFormed()) throw new Error('content_blob_invalid_unicode');
    admitField(value);
    chunks.push(encoder.encode(value));
  }
  function visit(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)
        || typeof value.kind !== 'string' || !value.kind
        || (value.label != null && typeof value.label !== 'string')
        || (value.text != null && typeof value.text !== 'string')
        || (value.children !== undefined && !Array.isArray(value.children))
        || (value.attrs !== undefined && (!value.attrs || typeof value.attrs !== 'object' || Array.isArray(value.attrs)))
        || ['schema', 'producer', 'version', 'payload', 'status'].some(key => key in value)) {
      throw new Error('content_blob_invalid_ir_shape');
    }
    text(value.kind); chunks.push(new Uint8Array([0]));
    text(value.label || ''); chunks.push(new Uint8Array([0]));
    text(value.text || ''); chunks.push(new Uint8Array([1]));
    for (const child of value.children || []) visit(child);
    chunks.push(new Uint8Array([2]));
  }
  visit(node);
  const bytes = new Uint8Array(chunks.reduce((size, chunk) => size + chunk.length, 0));
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  return sha256ArrayBufferFallback(bytes);
}

function freezeDecodedValue(value) {
  if (value && typeof value === 'object') {
    for (const child of Object.values(value)) freezeDecodedValue(child);
    Object.freeze(value);
  }
  return value;
}

function showRequiredContentError(error, label = tr('verifyFail')) {
  // Retire the failed session, so another UI mode/language cannot resurrect its
  // previous successful document or badge under the failed selection.
  invalidatePendingSelections();
  closeExpressionCompare();
  const failedDb = db;
  clearLoadedStatute();
  if (failedDb) failedDb.close();
  curVerificationStatus = 'fail';
  const message = `<p class="error-box">${escHtml(error.message)}</p>`;
  const slot = document.getElementById('verify-slot');
  if (slot) slot.innerHTML = `<span class="verify-badge verify-fail">${escHtml(label)}</span>`;
  const view = document.getElementById('view');
  if (view) view.innerHTML = message;
  document.getElementById('app').innerHTML = message;
}

// V0 is frozen and remains a generic codec. The viewer admits only the
// delimiter-free field domain in which that framing distinguishes structure.
// Reject unsupported source bytes; never strip, escape, or rehash them differently.
function requireUnambiguousStructuralField(value) {
  if (value.includes('\u0000') || value.includes('\u0001') || value.includes('\u0002')) {
    throw new Error('content_blob_v0_delimiter_domain_unsupported');
  }
}

const STRUCTURAL_HASH_HEX = /^[0-9a-f]{64}$/;
function requireContentHash(value, context) {
  if (typeof value !== 'string' || !STRUCTURAL_HASH_HEX.test(value)) {
    throw new Error(`content_hash_invalid:${context}`);
  }
}

function requireContentAddress(value, context) {
  if (typeof value !== 'string' || !value
      || value.includes('\u0000') || value.includes('\u0001') || value.includes('\u0002')) {
    throw new Error(`content_address_invalid:${context}`);
  }
}

function requiredBlob(rawDb, family, segment, cache, contentHash) {
  requireContentHash(contentHash, 'required_blob');
  const key = family ? `${segment}\u0000${contentHash}` : contentHash;
  if (Object.prototype.hasOwnProperty.call(cache, key)) return cache[key];
  const rows = family
    ? qDatabase(rawDb, 'SELECT content_json FROM segment_content_blobs WHERE segment_id=? AND content_hash=?',
      [segment, contentHash], 'content_blob_read')
    : qDatabase(rawDb, 'SELECT content_json FROM content_blobs WHERE content_hash=?',
      [contentHash], 'content_blob_read');
  if (!rows.length || rows[0].content_json == null) throw new Error(`content_blob_missing:${contentHash}`);
  if (rows.length !== 1) throw new Error(`content_blob_ambiguous:${contentHash}`);
  let text = rows[0].content_json;
  if (text instanceof Uint8Array) {
    try { text = textDecoder.decode(text); } catch (error) {
      throw new Error(`content_blob_invalid_utf8:${contentHash}:${error.message}`);
    }
  }
  if (typeof text !== 'string') throw new Error(`content_blob_invalid_encoding:${contentHash}`);
  let node;
  try { node = JSON.parse(text); } catch (error) {
    throw new Error(`content_blob_invalid_json:${contentHash}:${error.message}`);
  }
  if (decodedStructuralHash(node, requireUnambiguousStructuralField) !== contentHash) throw new Error(`content_blob_hash_mismatch:${contentHash}`);
  cache[key] = freezeDecodedValue(node);
  return cache[key];
}

function getBlobForSegment(contentHash, segmentId) {
  try {
    return requiredBlob(db, !!activeFamilyGraph, segmentId || activeFamilySegmentId, blobCache, contentHash);
  } catch (error) {
    showRequiredContentError(error);
    throw error;
  }
}

function getBlob(contentHash) {
  return getBlobForSegment(contentHash, activeFamilySegmentId);
}

// =====================================================================
// Hash-checked replay fold + verification
// =====================================================================
// NOTE on expires_date: the engine encodes temporal reversion as EXPLICIT
// engine-authored transitions, not as expires_date rows. A silent expires_date
// delete here would render WRONG LAW, so we FAIL LOUDLY if one is encountered.
function foldAt(date, rows = transitions) {
  // transition-graph.v1/v2 transitions are checked against an empty seed: the
  // first checkpoint's covering units are established by their set_subtree
  // rows. ``initialLive`` is a separate baseline/history lane and must not be
  // mixed into this hash-checked fold (doing so would make legacy pre_hash rows
  // fail verification).
  const live = new Map();
  const tombstoned = new Map();
  const failures = [];
  for (const t of rows) {
    if (t.effective_date > date) break;
    if (t.expires_date && t.expires_date !== '') {
      throw new Error(
        `expires_date unsupported in viewer fold — refusing to render possibly-wrong law `
        + `(transition ${t.transition_id}, address ${t.target_address}, expires ${t.expires_date}). `
        + `Reversion must be encoded as explicit transitions.`);
    }
    requireContentAddress(t.target_address, 'transition_target');
    if (t.pre_hash !== '') requireContentHash(t.pre_hash, 'transition_pre_hash');
    const cur = live.get(t.target_address) || '';
    if (cur !== t.pre_hash) {
      failures.push({ kind: 'pre_hash_mismatch', address: t.target_address, expected: t.pre_hash, actual: cur });
    }
    // An empty post_hash is a repeal only for an explicit removal. set_subtree
    // with a missing hash is invalid (trace §6.2 requires post_hash ≠ "") and
    // must stop the fold. It must not be painted as a repeal tombstone.
    if (t.action === 'delete_subtree' || t.action === 'tombstone') {
      live.delete(t.target_address);
      tombstoned.set(t.target_address, {
        date: t.effective_date,
        source_id: t.source_id,
        source_ref: transitionSourceRef(t),
        reason: removalReasonForTransition(t),
      });
    } else if (t.post_hash == null || t.post_hash === '') {
      throw new Error(
        `empty post_hash on ${t.action || 'unknown'} — refusing to render a missing hash as a repeal `
        + `(transition ${t.transition_id || 'unknown'}, address ${t.target_address}).`);
    } else {
      requireContentHash(t.post_hash, 'transition_post_hash');
      live.set(t.target_address, t.post_hash);
      tombstoned.delete(t.target_address);
    }
  }
  return { live, tombstoned, failures };
}

function allFolds() {
  if (allFoldsMemo) return allFoldsMemo;
  // Assign only after every change date folds. A throw (empty post_hash on a
  // later non-removal) must not publish a partial map: the next call refolds,
  // and a missing date must not be read as an unchanged statute.
  const built = {};
  for (const d of changeDates) built[d] = foldAt(d);
  allFoldsMemo = built;
  return allFoldsMemo;
}

// Reproducible tree hash over the covering set — same recipe as the engine.
async function reproducibleTreeHash(live) {
  const entries = [...live.entries()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const chunks = [];
  const enc = new TextEncoder();
  for (const [addr, sub] of entries) {
    chunks.push(enc.encode(addr), new Uint8Array([0x00]), enc.encode(sub), new Uint8Array([0x01]));
  }
  let total = 0; for (const c of chunks) total += c.length;
  const buf = new Uint8Array(total);
  let off = 0; for (const c of chunks) { buf.set(c, off); off += c.length; }
  return sha256ArrayBuffer(buf);
}

// =====================================================================
// Statute selection / loading
// =====================================================================
const statuteSel = document.getElementById('statute-select');
const statuteSearch = document.getElementById('statute-search');
const statutePicker = document.getElementById('statute-picker');
const statutePickerToggle = document.getElementById('statute-picker-toggle');
const statutePickerList = document.getElementById('statute-picker-listbox');
const statutePickerStatus = document.getElementById('statute-picker-status');
const PICKER_RESULT_LIMIT = 80;
let pickerQuery = '';
let pickerMatches = [];
let pickerActiveIndex = -1;
let pickerOpen = false;
let pickerDisplayValue = '';
let selectedPickerId = '';
let manifestPickerIndex = [];
let manifestPickerVisible = [];
let manifest = [];
let manifestIdIndex = new Map();
// Source-expression alternatives are a projection over independently
// exported artifacts.  They never merge replay state: a switch resolves to
// another manifest entry and loads/hydrates that entry normally.
let expressionGroups = new Map();

applyLocale('en', 'generic'); // boot locale before DB/manifest jurisdiction metadata loads

// The statute list defaults to statute-timeline-manifest.json; a different
// manifest (e.g. a UK sample set) can be selected with ?manifest=<file.json>.
// Only a bare same-directory .json filename is accepted (no path traversal).
const MANIFEST_URL = (() => {
  try {
    const q = new URLSearchParams(location.search).get('manifest');
    if (q && /^[A-Za-z0-9._-]+\.json$/.test(q)) return q;
  } catch (e) { /* ignore malformed query */ }
  return 'statute-timeline-manifest.json';
})();

function normalizeApiBase(raw) {
  const url = new URL(String(raw || ''), location.href);
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error(tr('apiUrlInvalid'));
  }
  url.search = '';
  url.hash = '';
  url.pathname = url.pathname.replace(/\/+$/, '');
  return url.href.replace(/\/$/, '');
}

function apiEndpoint(apiBase, path) {
  return new URL(String(path || '').replace(/^\/+/, ''), `${apiBase}/`).href;
}

async function fetchJsonChecked(url, headers, options) {
  const response = await fetch(url, {
    cache: 'no-store',
    ...(options || {}),
    headers: headers || {},
  });
  if (!response.ok) throw new Error(`HTTP ${response.status} (${url})`);
  return { response, body: await response.json() };
}

function apiReleaseDevelopment(release) {
  return Boolean(release && release.immutable === false);
}

function apiArtifactEntry(artifact, apiBase, releaseId, defaults, release) {
  const isTransition = artifact && artifact.kind === 'transition_graph'
    && isTransitionGraphSchema(artifact.schema);
  const isFamily = artifact && artifact.kind === 'statute_family_graph'
    && isFamilyGraphSchema(artifact.schema);
  if ((!isTransition && !isFamily)
      || typeof artifact.work_id !== 'string'
      || typeof artifact.download_path !== 'string') return null;
  const expectedHash = String(artifact.sha256 || '').toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(expectedHash)) return null;
  const size = Number(artifact.size_bytes);
  const language = typeof artifact.language === 'string' && artifact.language.trim()
    ? artifact.language.trim().toLowerCase()
    : (defaults && defaults.lang) || 'fi';
  const jurisdiction = typeof artifact.jurisdiction === 'string' && artifact.jurisdiction.trim()
    ? artifact.jurisdiction.trim().toLowerCase()
    : (defaults && defaults.jurisdiction) || 'fi';
  const entry = {
    statute_id: artifact.work_id,
    title: artifact.title || artifact.work_id,
    db: new URL(artifact.download_path, `${apiBase}/`).href,
    change_count: null,
    lang: language,
    jurisdiction,
    expression_group: typeof artifact.expression_group === 'string'
      ? artifact.expression_group : `${jurisdiction}:work:${artifact.work_id}`,
    api_base: apiBase,
    api_release_id: releaseId || null,
    // ReleaseIdentity.immutable === false is the existing dev identity.
    // Any other release is a pin: a digest mismatch must not install.
    api_release_development: apiReleaseDevelopment(release),
    export_id: artifact.export_id || null,
    artifact_sha256: expectedHash,
    artifact_size_bytes: Number.isFinite(size) && size >= 0 ? size : null,
    availability: 'available',
  };
  if (isFamily) {
    entry.schema = artifact.schema;
    entry.family_db = entry.db;
    entry.family_artifact_key = artifact.work_id;
    entry.family_api_export = true;
  }
  return entry;
}

function apiUnavailableCatalogEntry(raw, context) {
  const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const workId = typeof source.work_id === 'string' ? source.work_id.trim() : '';
  const exportId = typeof source.export_id === 'string' ? source.export_id.trim() : '';
  const defaults = context.defaults || {};
  const language = typeof source.language === 'string' && source.language.trim()
    ? source.language.trim().toLowerCase()
    : (defaults.lang || 'fi');
  const jurisdiction = typeof source.jurisdiction === 'string' && source.jurisdiction.trim()
    ? source.jurisdiction.trim().toLowerCase()
    : (defaults.jurisdiction || 'fi');
  const detail = typeof source.detail === 'string' && source.detail.trim()
    ? source.detail.trim()
    : (typeof source.rule_id === 'string' && source.rule_id.trim()
      ? source.rule_id.trim()
      : context.reason);
  const statuteId = context.claimId(workId || exportId || context.fallbackId);
  return {
    statute_id: statuteId,
    title: typeof source.title === 'string' && source.title.trim()
      ? source.title.trim()
      : statuteId,
    availability: 'unavailable',
    unavailable_reason: detail,
    catalog_row: context.bucket,
    db: null,
    change_count: null,
    lang: language,
    jurisdiction,
    expression_group: `${jurisdiction}:work:${workId || statuteId}`,
    api_base: context.apiBase,
    api_release_id: context.releaseId || null,
    api_release_development: context.development === true,
    export_id: exportId || null,
    artifact_sha256: null,
    artifact_size_bytes: null,
    picker_visible: true,
  };
}

async function manifestFromApi(rawApiBase, defaults) {
  const apiBase = normalizeApiBase(rawApiBase);
  const { response, body } = await fetchJsonChecked(apiEndpoint(apiBase, '/v1/exports'));
  if (!body || body.schema !== 'lawvm.exports.v1' || !body.data
      || !Array.isArray(body.data.artifacts)) {
    throw new Error(tr('apiCatalogInvalid'));
  }
  if (body.data.residuals != null && !Array.isArray(body.data.residuals)) {
    throw new Error(tr('apiCatalogInvalid'));
  }
  const release = body.release || null;
  const releaseId = (release && release.release_id)
    || response.headers.get('X-LawVM-Release-Id') || null;
  const development = apiReleaseDevelopment(release);
  const presentation = defaults || {};
  const seenIds = new Set();
  const claimId = preferred => {
    let id = String(preferred || '').trim() || 'unavailable';
    if (!seenIds.has(id)) {
      seenIds.add(id);
      return id;
    }
    let n = 2;
    while (seenIds.has(`${id}#${n}`)) n += 1;
    const unique = `${id}#${n}`;
    seenIds.add(unique);
    return unique;
  };
  const staged = [];
  body.data.artifacts.forEach((artifact, index) => {
    const entry = apiArtifactEntry(artifact, apiBase, releaseId, presentation, release);
    if (entry) staged.push({ available: true, entry });
    else staged.push({
      available: false, raw: artifact, index, bucket: 'artifact', reason: 'invalid_descriptor',
    });
  });
  const residuals = Array.isArray(body.data.residuals) ? body.data.residuals : [];
  residuals.forEach((residual, index) => {
    staged.push({
      available: false, raw: residual, index, bucket: 'residual', reason: 'catalog_residual',
    });
  });
  // Reserve readable work ids first. An earlier unreadable row must not take
  // the selector of a descriptor that can actually be opened.
  for (const item of staged) {
    if (!item.available) continue;
    item.entry.statute_id = claimId(item.entry.statute_id);
  }
  const entries = [];
  for (const item of staged) {
    if (item.available) {
      entries.push(item.entry);
      continue;
    }
    entries.push(apiUnavailableCatalogEntry(item.raw, {
      apiBase,
      releaseId,
      defaults: presentation,
      development,
      bucket: item.bucket,
      reason: item.reason,
      fallbackId: `unavailable:${item.bucket}:${item.index}`,
      claimId,
    }));
  }
  if (!entries.length) throw new Error(tr('apiCatalogEmpty'));
  // Only a readable family descriptor needs regime segment ids. An
  // unavailable catalog row stays in the population and is not fetched.
  const familyEntries = entries.filter(entry =>
    entry.availability !== 'unavailable' && isFamilyGraphSchema(entry.schema));
  if (familyEntries.length) {
    // The export catalog intentionally stays compact.  Fetch the typed regime
    // summaries once to obtain the physical segment IDs needed to validate a
    // family DB before opening it; no work identity is inferred from a title.
    const regimeResponse = await fetchJsonChecked(apiEndpoint(apiBase, '/v1/regimes'));
    const regimeBody = regimeResponse.body;
    if (!regimeBody || regimeBody.schema !== 'lawvm.regimes.v1'
        || !regimeBody.data || !Array.isArray(regimeBody.data.regimes)) {
      throw new Error(tr('apiCatalogInvalid'));
    }
    const byExport = new Map(
      regimeBody.data.regimes.map(item => [String(item.export_id || ''), item]),
    );
    for (const entry of familyEntries) {
      const summary = byExport.get(String(entry.export_id || ''));
      if (!summary || !Array.isArray(summary.works) || !summary.works.length) {
        throw new Error(`api_family_summary_missing:${entry.export_id || entry.statute_id}`);
      }
      entry.title = summary.title || entry.title;
      entry.family_artifact_key = summary.regime_id || entry.family_artifact_key;
      entry.segments = summary.works.map(work => ({
        segment_id: String(work.segment_id || `segment:${work.work_id}`),
        work_id: String(work.work_id || ''),
        title: String(work.title || ''),
        aliases: [],
      }));
      entry.default_segment_id = entry.segments[0].segment_id;
    }
  }
  return entries;
}

async function resolveManifestApiEntry(entry) {
  if (!entry.api_url || !entry.export_id) return entry;
  const apiBase = normalizeApiBase(entry.api_url);
  const descriptorUrl = apiEndpoint(
    apiBase, `/v1/exports/${encodeURIComponent(entry.export_id)}`
  );
  const { response, body } = await fetchJsonChecked(descriptorUrl);
  if (!body || body.schema !== 'lawvm.export.v1' || !body.data) {
    throw new Error(tr('apiCatalogInvalid'));
  }
  const release = body.release || null;
  const releaseId = (release && release.release_id)
    || response.headers.get('X-LawVM-Release-Id') || null;
  const resolved = apiArtifactEntry(body.data, apiBase, releaseId, entry, release);
  if (!resolved) throw new Error(tr('apiCatalogInvalid'));
  // Presentation overrides are allowed; artifact identity and bytes remain
  // owned by the API descriptor.
  return {
    ...resolved,
    title: entry.title || resolved.title,
    lang: entry.lang || resolved.lang,
    jurisdiction: entry.jurisdiction || resolved.jurisdiction,
    aliases: entry.aliases,
  };
}

async function loadViewerManifest() {
  let apiQuery = null;
  try { apiQuery = new URLSearchParams(location.search).get('api'); }
  catch (e) { /* malformed query falls through to the static manifest */ }
  if (apiQuery) {
    return { statutes: await manifestFromApi(apiQuery, {}), families: [] };
  }

  // Manifest bytes are regenerated alongside the SQLite artifacts.  Do not
  // let a browser cache retain an old SHA/size descriptor after regeneration;
  // the loader must either verify the current bytes or fail loudly.
  const { body } = await fetchJsonChecked(MANIFEST_URL, undefined, { cache: 'no-store' });
  if (body && !Array.isArray(body) && body.api_url && !body.statutes) {
    return {
      statutes: await manifestFromApi(body.api_url, body),
      families: await resolveFamilyDescriptors(
        Array.isArray(body.families) ? body.families : []
      ),
    };
  }
  const parsed = normalizeManifestPayload(body);
  parsed.statutes = await Promise.all(parsed.statutes.map(resolveManifestApiEntry));
  parsed.families = await resolveFamilyDescriptors(parsed.families);
  return parsed;
}

loadViewerManifest().then(parsed => {
  const normalized = normalizeManifestEntries(parsed.statutes);
  manifest = normalized.entries;
  manifestIdIndex = normalized.idIndex;
  expressionGroups = buildExpressionGroups(manifest);
  rebuildManifestPickerIndex();
  statuteFamilies = parsed.families;
  // Default the UI language to the manifest's own language (first entry's lang)
  // so each sample boots in its own language — FI manifest → fi, UK manifest →
  // en — before/while the first statute's DB loads. A manual toggle still wins
  // (uiLangOverride), and a manifest with no lang falls back to the en default.
  const def = (manifest && manifest.find(entry => entry.picker_visible !== false)) || {};
  const initial = parseHash();
  if (initial && initial.uiLang) uiLangOverride = initial.uiLang;
  applyLocale(def.lang || 'en', def.jurisdiction || 'generic');
  rebuildStatuteOptions();
  updateSourceExpressionToggle();
  const initialEntry = initial ? manifestEntryForId(initial.statute) : null;
  const wanted = initialEntry ? initialEntry.statute_id
    : (def.statute_id || null);
  if (wanted) {
    setStatutePickerValue(wanted);
    loadStatute(wanted, initial ? { ...initial, statute: wanted } : null);
  }
}).catch(e => {
  document.getElementById('app').innerHTML = `<p class="error-box">${escHtml(tr('manifestFail'))}: ${escHtml(e.message)}</p>`;
});

function pickerEntryLabel(entry) {
  if (!entry) return '';
  const count = Number.isInteger(entry.change_count)
    ? ` (${tr('changeDays', entry.change_count)})` : '';
  const display = pickerExpressionEntry(entry);
  const unavailable = entry.availability === 'unavailable' ? ' [unavailable]' : '';
  return `${entry.statute_id} — ${expressionDisplayTitle(display, entry.title)}${count}${unavailable}`;
}

function pickerEntryId(entry) {
  return String(entry && (entry.statute_id || entry.work_id) || '').trim();
}

function pickerSearchText(entry) {
  const values = [
    entry && entry.statute_id,
    entry && entry.work_id,
    entry && entry.title,
    entry && entry.short_title,
    entry && entry.short_name,
    entry && entry.shortName,
    entry && entry.lang,
    entry && entry.jurisdiction,
    entry && entry.aliases,
    ...expressionDisplaySearchValues(entry),
  ];
  const group = sourceExpressionGroup(entry) ? expressionGroups.get(sourceExpressionGroup(entry)) : null;
  if (group) {
    for (const alternative of group.values()) {
      values.push(
        alternative && alternative.statute_id,
        alternative && alternative.work_id,
        alternative && alternative.title,
        alternative && alternative.short_title,
        alternative && alternative.short_name,
        alternative && alternative.shortName,
        alternative && alternative.aliases,
      );
    }
  }
  return values.flat(Infinity).filter(value => value != null && String(value).trim())
    .map(value => String(value).toLocaleLowerCase()).join(' ');
}

function rebuildManifestPickerIndex() {
  manifestPickerVisible = manifest.filter(entry => entry.picker_visible !== false);
  manifestPickerIndex = manifestPickerVisible
    .map(entry => ({ entry, searchText: pickerSearchText(entry) }));
}

function currentPickerEntry() {
  return manifestEntryForId(selectedPickerId)
    || manifestEntryForId(statuteSel && statuteSel.value);
}

function setPickerDisplay(entry) {
  const id = pickerEntryId(entry);
  selectedPickerId = id;
  pickerDisplayValue = entry ? pickerEntryLabel(entry) : '';
  if (statuteSearch) {
    statuteSearch.value = pickerDisplayValue;
    if (id) statuteSearch.dataset.statuteId = id;
    else delete statuteSearch.dataset.statuteId;
  }
}

function ensureCompatOption(entry) {
  if (!statuteSel || !entry) return;
  const id = pickerEntryId(entry);
  let option = [...statuteSel.options].find(candidate => candidate.value === id);
  if (!option) {
    option = document.createElement('option');
    option.value = id;
    option.textContent = pickerEntryLabel(entry);
    statuteSel.appendChild(option);
  }
  statuteSel.value = id;
}

function setStatutePickerValue(value) {
  const requested = String(value || '').trim();
  const entry = manifestEntryForId(requested)
    || manifestEntryForId(pickerStatuteId(requested));
  if (entry) {
    ensureCompatOption(entry);
    setPickerDisplay(entry);
  } else {
    selectedPickerId = requested;
    pickerDisplayValue = '';
    if (statuteSearch) {
      statuteSearch.value = '';
      delete statuteSearch.dataset.statuteId;
    }
    if (statuteSel) statuteSel.value = requested;
  }
  pickerQuery = '';
  pickerActiveIndex = -1;
}

function setPickerExpanded(expanded, { restore = false } = {}) {
  pickerOpen = Boolean(expanded);
  if (statutePicker) statutePicker.classList.toggle('open', pickerOpen);
  if (restore && !pickerOpen) setPickerDisplay(currentPickerEntry());
  if (statutePickerList) statutePickerList.hidden = !pickerOpen;
  if (statuteSearch) statuteSearch.setAttribute('aria-expanded', String(pickerOpen));
  if (statutePickerToggle) statutePickerToggle.setAttribute('aria-expanded', String(pickerOpen));
  if (!pickerOpen) {
    pickerActiveIndex = -1;
    if (statuteSearch) statuteSearch.removeAttribute('aria-activedescendant');
  }
}

function setPickerActiveIndex(index) {
  if (!pickerMatches.length) {
    pickerActiveIndex = -1;
    if (statuteSearch) statuteSearch.removeAttribute('aria-activedescendant');
    return;
  }
  if (index < 0) {
    pickerActiveIndex = -1;
    if (statuteSearch) statuteSearch.removeAttribute('aria-activedescendant');
    if (statutePickerList) {
      statutePickerList.querySelectorAll('[role="option"]').forEach(option => {
        option.classList.remove('active');
      });
    }
    return;
  }
  pickerActiveIndex = Math.max(0, Math.min(index, pickerMatches.length - 1));
  const options = statutePickerList
    ? [...statutePickerList.querySelectorAll('[role="option"]')]
    : [];
  options.forEach((option, optionIndex) => {
    const active = optionIndex === pickerActiveIndex;
    option.classList.toggle('active', active);
    if (active) option.scrollIntoView({ block: 'nearest' });
  });
  if (statuteSearch && options[pickerActiveIndex]) {
    statuteSearch.setAttribute('aria-activedescendant', options[pickerActiveIndex].id);
  }
}

function renderPickerResults(allMatches) {
  pickerMatches = allMatches.slice(0, PICKER_RESULT_LIMIT);
  if (!statutePickerList) return;
  statutePickerList.replaceChildren();
  if (!pickerMatches.length) {
    const empty = document.createElement('div');
    empty.className = 'statute-picker-empty';
    empty.textContent = tr('statuteSearchNoResults');
    statutePickerList.appendChild(empty);
  } else {
    pickerMatches.forEach((entry, index) => {
      const option = document.createElement('button');
      option.type = 'button';
      option.className = entry.availability === 'unavailable'
        ? 'statute-picker-option unavailable'
        : 'statute-picker-option';
      option.id = `statute-picker-option-${index}`;
      option.setAttribute('role', 'option');
      option.dataset.statuteId = pickerEntryId(entry);
      option.setAttribute(
        'aria-selected', String(pickerEntryId(entry) === selectedPickerId),
      );
      option.textContent = pickerEntryLabel(entry);
      option.addEventListener('mousedown', event => event.preventDefault());
      option.addEventListener('click', () => selectPickerEntry(entry));
      statutePickerList.appendChild(option);
    });
  }
  const selectedIndex = pickerMatches.findIndex(
    entry => pickerEntryId(entry) === selectedPickerId,
  );
  setPickerActiveIndex(selectedIndex >= 0 ? selectedIndex : -1);
}

function selectPickerEntry(entry) {
  if (!entry) return;
  const targetId = preferredNavigationStatuteId(pickerEntryId(entry)) || pickerEntryId(entry);
  setStatutePickerValue(targetId);
  setPickerExpanded(false);
  loadStatute(targetId);
}

function rebuildStatuteOptions(query) {
  const rawQuery = query === undefined ? pickerQuery : String(query || '');
  pickerQuery = rawQuery;
  const matches = filteredManifestEntries(rawQuery);
  renderPickerResults(matches);
  const current = currentPickerEntry();
  const currentId = pickerEntryId(current) || selectedPickerId;
  // Keep the native select as a bounded compatibility surface.  A 300k-row
  // hidden select would recreate the scalability problem this combobox fixes.
  if (statuteSel) {
    const compatLimit = manifestPickerIndex.length <= PICKER_RESULT_LIMIT * 2
      ? matches.length : PICKER_RESULT_LIMIT;
    const compatEntries = matches.slice(0, compatLimit);
    if (current && !compatEntries.some(entry => pickerEntryId(entry) === currentId)) {
      compatEntries.unshift(current);
    }
    statuteSel.replaceChildren();
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = tr('chooseStatute');
    statuteSel.appendChild(placeholder);
    compatEntries.forEach(entry => {
      const option = document.createElement('option');
      option.value = pickerEntryId(entry);
      option.textContent = pickerEntryLabel(entry);
      statuteSel.appendChild(option);
    });
    statuteSel.value = currentId || '';
  }
  const shown = Math.min(matches.length, PICKER_RESULT_LIMIT);
  if (statutePickerStatus) {
    statutePickerStatus.textContent = matches.length
      ? tr('statutePickerResults', shown, matches.length)
      : tr('statuteSearchNoResults');
  }
  if (!pickerOpen && !rawQuery && current) setPickerDisplay(current);
}

function openStatutePicker() {
  if (statuteSearch && statuteSearch.value === pickerDisplayValue) statuteSearch.select();
  const query = statuteSearch && statuteSearch.value === pickerDisplayValue
    ? '' : (statuteSearch ? statuteSearch.value : '');
  setPickerExpanded(true);
  rebuildStatuteOptions(query);
  if (statuteSearch) statuteSearch.focus();
}

function restoreStatutePickerDisplay() {
  setPickerExpanded(false, { restore: true });
  pickerQuery = '';
  rebuildStatuteOptions();
}

if (statuteSel) {
  statuteSel.addEventListener('change', () => {
    const entry = manifestEntryForId(statuteSel.value);
    if (entry) selectPickerEntry(entry);
  });
}
if (statutePickerToggle) statutePickerToggle.addEventListener('click', () => {
  if (pickerOpen) restoreStatutePickerDisplay();
  else openStatutePicker();
});
if (statuteSearch) {
  statuteSearch.addEventListener('focus', () => openStatutePicker());
  statuteSearch.addEventListener('input', () => {
    const query = statuteSearch.value === pickerDisplayValue ? '' : statuteSearch.value;
    if (statuteSearch.value !== pickerDisplayValue) pickerDisplayValue = '';
    setPickerExpanded(true);
    rebuildStatuteOptions(query);
  });
  statuteSearch.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      restoreStatutePickerDisplay();
      return;
    }
    if (event.key === 'Tab') {
      setPickerExpanded(false);
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!pickerOpen) openStatutePicker();
      const delta = event.key === 'ArrowDown' ? 1 : -1;
      const start = pickerActiveIndex < 0
        ? (delta > 0 ? -1 : pickerMatches.length) : pickerActiveIndex;
      setPickerActiveIndex(start + delta);
      return;
    }
    if (event.key !== 'Enter') return;
    const exact = manifestEntryForId(statuteSearch.value.trim());
    const entry = exact || pickerMatches[pickerActiveIndex]
      || (pickerMatches.length === 1 ? pickerMatches[0] : null);
    if (!entry) return;
    event.preventDefault();
    selectPickerEntry(entry);
  });
}
document.addEventListener('pointerdown', event => {
  if (pickerOpen && statutePicker && !statutePicker.contains(event.target)) {
    restoreStatutePickerDisplay();
  }
});
document.querySelectorAll('#lang-toggle button').forEach(b => {
  b.addEventListener('click', () => setUiLang(b.dataset.lang));
});

function sourceExpressionGroup(entry) {
  if (!entry || typeof entry !== 'object') return '';
  const explicit = String(entry.expression_group || '').trim();
  if (explicit) return explicit;
  const workId = String(entry.work_id || entry.statute_id || '').trim();
  if (!workId) return '';
  return workId.replace(/~[A-Za-z0-9_-]+$/, '');
}

function buildExpressionGroups(entries) {
  const groups = new Map();
  for (const entry of entries || []) {
    const groupId = sourceExpressionGroup(entry);
    const lang = String(entry.lang || '').trim().toLowerCase();
    if (!groupId || !lang) continue;
    if (!groups.has(groupId)) groups.set(groupId, new Map());
    const group = groups.get(groupId);
    const previous = group.get(lang);
    if (previous && previous.statute_id !== entry.statute_id) {
      throw manifestDiagnostic('manifest_expression_language_conflict', groupId, lang);
    }
    group.set(lang, entry);
  }
  return groups;
}

function pairedExpressionEntry(entry) {
  const groupId = sourceExpressionGroup(entry);
  const group = groupId ? expressionGroups.get(groupId) : null;
  if (!group || group.size < 2) return null;
  const currentLang = String(entry && entry.lang || '').trim().toLowerCase();
  const alternatives = [...group.values()].filter(candidate =>
    candidate.statute_id !== (entry && entry.statute_id)
    && String(candidate.lang || '').trim().toLowerCase() !== currentLang
  );
  if (!alternatives.length) return null;
  // FI/SV is the primary bilingual pair.  For a generic corpus with more
  // languages, choose the stable lexical first alternative rather than
  // silently treating every language as a legal equivalent.
  const preferred = alternatives.find(candidate =>
    ['fi', 'sv'].includes(String(candidate.lang || '').toLowerCase())
  );
  return preferred || alternatives.sort((a, b) =>
    String(a.lang || '').localeCompare(String(b.lang || ''))
  )[0];
}

function expressionLanguageLabel(lang) {
  const labels = { fi: 'FI', sv: 'SV', en: 'EN' };
  return labels[String(lang || '').toLowerCase()] || String(lang || '').toUpperCase();
}

// Picker rows are canonical work identities, but their presentation should
// follow the source expression currently open in the reader.  Finlex's
// ``docTitle`` is the authoritative title currently exported into the
// manifest.  A few other corpus exporters already use ``short_title`` or
// ``short_name``; accept those optional fields without making them required
// or manufacturing a localized name when the source did not provide one.
function pickerExpressionEntry(entry) {
  if (!entry) return entry;
  const current = manifestEntryForId(currentStatuteId);
  const language = String(current && current.lang || '').trim().toLowerCase();
  if (!language) return entry;
  const groupId = sourceExpressionGroup(entry);
  const group = groupId ? expressionGroups.get(groupId) : null;
  return (group && group.get(language)) || entry;
}

function expressionDisplayTitle(entry, fallback = '') {
  if (!entry || typeof entry !== 'object') return String(fallback || '');
  const title = String(entry.title || '').trim();
  const shortName = String(
    entry.short_title || entry.short_name || entry.shortName || ''
  ).trim();
  if (title && shortName && title.toLocaleLowerCase() !== shortName.toLocaleLowerCase()) {
    return `${title} (${shortName})`;
  }
  return title || shortName || String(fallback || '').trim();
}

function expressionDisplaySearchValues(entry) {
  const display = pickerExpressionEntry(entry);
  return [
    display && display.title,
    display && display.short_title,
    display && display.short_name,
    display && display.shortName,
    display && display.aliases,
  ];
}

function updateSourceExpressionToggle() {
  const control = document.getElementById('expression-control');
  const host = document.getElementById('expression-toggle');
  const label = document.getElementById('expression-label');
  if (!control || !host) return;
  if (label) label.textContent = tr('expressionLabel');
  const entry = manifestEntryForId(currentStatuteId);
  const groupId = sourceExpressionGroup(entry);
  const group = groupId ? expressionGroups.get(groupId) : null;
  const alternatives = group ? [...group.values()].sort((a, b) =>
    String(a.lang).localeCompare(String(b.lang))) : [];
  if (alternatives.length < 2) {
    control.hidden = true;
    host.replaceChildren();
    return;
  }
  control.hidden = false;
  host.replaceChildren(...alternatives.map(alternative => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.lang = String(alternative.lang);
    button.textContent = expressionLanguageLabel(alternative.lang);
    button.title = `${alternative.title || alternative.work_id || alternative.statute_id}`;
    button.classList.toggle('active', alternative.statute_id === currentStatuteId);
    button.addEventListener('click', () => switchSourceExpression(button.dataset.lang));
    return button;
  }));
}

function expressionCompareButtonHtml() {
  const target = pairedExpressionEntry(manifestEntryForId(currentStatuteId));
  if (!target) return '';
  return `<button class="mode-btn expression-mode-btn" data-mode="expression-compare"`
    + ` title="${escAttr(tr('expressionCompareButtonTip'))}">`
    + `${escHtml(tr('modeExpressionCompare'))}</button>`;
}

function switchSourceExpression(language) {
  const current = manifestEntryForId(currentStatuteId);
  const groupId = sourceExpressionGroup(current);
  const group = groupId ? expressionGroups.get(groupId) : null;
  const target = group && group.get(String(language || '').trim().toLowerCase());
  if (!target || target.statute_id === currentStatuteId) return;
  // For ordinary transition graphs, keep the selected local date when the
  // target expression has that date; the comparison view labels any
  // artifact-coordinate fallback explicitly. Family graph point IDs can vary
  // between language artifacts, so a family switch starts at that segment's
  // normal default point instead of pretending point identity is shared.
  let permalink = null;
  if (!target.family_artifact_key && changeDates[curDateIdx]) {
    permalink = {
      statute: target.statute_id,
      mode: mode === 'expression-compare' ? 'expression-compare' : 'law',
      date: changeDates[curDateIdx],
      address: null,
      query: null,
      src: null,
      hashPrefix: null,
      d1: null,
      d2: null,
    };
  }
  loadStatute(target.statute_id, permalink);
}

function applyLocale(statuteLang, juris) {
  const lang = normalizeUiLanguage(uiLangOverride)
    || normalizeUiLanguage(statuteLang)
    || 'en';
  uiLang = lang;
  T = STR[uiLang];
  J = JURIS[juris] || JURIS.generic;
  document.documentElement.lang = uiLang;
  document.title = tr('documentTitle');
  const desc = document.querySelector('meta[name="description"]');
  if (desc) desc.setAttribute('content', tr('metaDescription'));
  const appTitle = document.getElementById('app-title');
  if (appTitle) appTitle.textContent = tr('appTitle');
  const tg = document.getElementById('tagline');
  if (tg) tg.textContent = tr('tagline');
  const ft = document.getElementById('footer-text');
  if (ft) ft.textContent = tr('footer');
  const sl = document.getElementById('statute-label');
  if (sl) sl.textContent = tr('statuteLabel');
  if (statuteSearch) statuteSearch.placeholder = tr('statuteSearchPlaceholder');
  if (statutePickerToggle) statutePickerToggle.setAttribute('aria-label', tr('statutePickerToggle'));
  const ll = document.getElementById('lang-label');
  if (ll) ll.textContent = tr('langLabel');
  const el = document.getElementById('expression-label');
  if (el) el.textContent = tr('expressionLabel');
  document.querySelectorAll('#lang-toggle button').forEach(b => {
    b.classList.toggle('active', b.dataset.lang === uiLang);
  });
  updateSourceExpressionToggle();
}

// UI language toggle: override persists across sessions and re-renders the
// whole app in place (statute data is untouched — source text stays in its
// source language).
function setUiLang(lang) {
  const normalized = normalizeUiLanguage(lang);
  if (!normalized) return;
  const changed = normalized !== uiLang;
  uiLangOverride = normalized;
  try { localStorage.setItem('lawvm-viewer-lang', normalized); } catch (e) { /* ignore */ }
  if (changed) {
    applyLocale(metaInfo.lang || 'en', metaInfo.jurisdiction || 'generic');
    rebuildStatuteOptions();
    rerenderAll();
  }
  // Even clicking the already-active language pins it into the hash, making
  // the UI choice survive copied links instead of silently falling back to a
  // manifest/statute default on the next visit.
  updateHash();
}

function pickerVersionCount(entry) {
  const rawCount = entry && entry.change_count;
  if (rawCount == null || rawCount === '') return -1;
  const count = Number(rawCount);
  return Number.isInteger(count) && count >= 0 ? count : -1;
}

function comparePickerEntries(left, right) {
  const versionDelta = pickerVersionCount(right) - pickerVersionCount(left);
  if (versionDelta) return versionDelta;
  const leftId = pickerEntryId(left).toLocaleLowerCase();
  const rightId = pickerEntryId(right).toLocaleLowerCase();
  if (leftId < rightId) return -1;
  if (leftId > rightId) return 1;
  const leftTitle = String(left && left.title || '').toLocaleLowerCase();
  const rightTitle = String(right && right.title || '').toLocaleLowerCase();
  if (leftTitle < rightTitle) return -1;
  if (leftTitle > rightTitle) return 1;
  return 0;
}

function filteredManifestEntries(query) {
  const needle = String(query || '').trim().toLocaleLowerCase();
  const indexed = manifestPickerIndex.length
    ? manifestPickerIndex
    : manifestPickerVisible.length
      ? manifestPickerVisible.map(entry => ({ entry, searchText: pickerSearchText(entry) }))
      : manifest.filter(entry => entry.picker_visible !== false)
      .map(entry => ({ entry, searchText: pickerSearchText(entry) }));
  if (!needle) return manifestPickerVisible.length
    ? manifestPickerVisible : indexed.map(row => row.entry);
  return indexed
    .filter(row => row.searchText.includes(needle))
    .sort((left, right) => comparePickerEntries(left.entry, right.entry))
    .map(row => row.entry);
}

// Manifest v1 is the historical top-level statute array. The optional family
// form is {statutes: [...], families: [...]}; accepting both keeps existing
// static deployments byte-for-byte compatible.
function normalizeManifestPayload(raw) {
  if (Array.isArray(raw)) return { statutes: raw, families: [] };
  if (!raw || !Array.isArray(raw.statutes)) {
    throw new Error('manifest_shape_invalid: expected an array or {statutes, families}');
  }
  // Family entries may be inline statute-family.v1 objects or paths to such
  // sidecars. Resolution is asynchronous and happens after this shape check.
  const families = Array.isArray(raw.families) ? raw.families : [];
  return { statutes: raw.statutes, families };
}

function manifestDiagnostic(code, ...parts) {
  return new Error([code, ...parts.map(p => String(p))].join(':'));
}

function normalizedAliases(raw, owner) {
  if (raw == null) return [];
  if (!Array.isArray(raw)) throw manifestDiagnostic('manifest_aliases_invalid', owner, 'expected_array');
  const aliases = [];
  const seen = new Set();
  for (const value of raw) {
    if (typeof value !== 'string' || !value.trim()) {
      throw manifestDiagnostic('manifest_alias_invalid', owner, 'expected_nonempty_string');
    }
    const alias = value.trim();
    if (!seen.has(alias)) { seen.add(alias); aliases.push(alias); }
  }
  return aliases;
}

// A manifest may keep one canonical selector row and nest its language
// artifacts under `expressions`.  The nested rows are still full artifact
// descriptors (and therefore remain addressable for source-expression
// switching), but they are not duplicate entries in the statute picker.
function normalizedExpressionRows(raw, owner) {
  if (raw == null) return [];
  if (!Array.isArray(raw)) {
    throw manifestDiagnostic('manifest_expressions_invalid', owner, 'expected_array');
  }
  return raw.map((item, index) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      throw manifestDiagnostic('manifest_expression_invalid', owner, index);
    }
    const lang = String(item.lang || '').trim().toLowerCase();
    if (!lang) throw manifestDiagnostic('manifest_expression_language_missing', owner, index);
    return { ...item, lang };
  });
}

function expressionAliases(row, workId, language) {
  const explicit = normalizedAliases(row.aliases, row.statute_id || workId);
  // A family segment's aliases are often unqualified reciprocal IDs
  // (``1991/592``).  Reusing those on a nested language expression collides
  // with the canonical FI segment in the global manifest index.  Preserve
  // only aliases that carry this expression's language and synthesize the
  // stable qualified forms otherwise.
  const suffixes = [`@${language}`, `:${language}`];
  const qualified = explicit.filter(alias => suffixes.some(suffix => alias.endsWith(suffix)));
  if (qualified.length) return qualified;
  return [`${workId}@${language}`, `${workId}:${language}`];
}

function standaloneExpressionEntry(parent, row, { pickerId, groupId }) {
  const workId = String(row.work_id || parent.work_id || '').trim();
  if (!workId) throw manifestDiagnostic('manifest_expression_work_id_missing', pickerId);
  const language = String(row.lang || '').trim().toLowerCase();
  const statuteId = String(row.statute_id || `${workId}~${language}`).trim();
  if (!statuteId) throw manifestDiagnostic('manifest_expression_statute_id_missing', pickerId);
  if (isFamilyGraphSchema(row.schema)) {
    throw manifestDiagnostic('manifest_expression_family_nesting_invalid', pickerId, statuteId);
  }
  const child = {
    ...row,
    statute_id: statuteId,
    work_id: workId,
    expression_group: String(row.expression_group || groupId || '').trim(),
    title: String(row.title || parent.title || workId),
    jurisdiction: String(row.jurisdiction || parent.jurisdiction || 'generic'),
    lang: language,
    aliases: expressionAliases(row, workId, language),
    picker_visible: false,
    picker_id: pickerId,
  };
  if (!child.db && !child.api_url) {
    throw manifestDiagnostic('manifest_expression_artifact_missing', pickerId, statuteId);
  }
  return child;
}

// Normalize manifest identities before any navigation.  Family artifacts are
// projected as one virtual selector entry per explicitly declared segment;
// they share an artifact key and family_db, but retain distinct work IDs.
function normalizeManifestEntries(rawEntries) {
  const entries = [];
  for (const raw of rawEntries || []) {
    if (!raw || typeof raw !== 'object') throw manifestDiagnostic('manifest_entry_invalid');
    const entryId = String(raw.statute_id || '').trim();
    if (!entryId) throw manifestDiagnostic('manifest_statute_id_missing');
    if (!isFamilyGraphSchema(raw.schema)) {
      const parent = {
        ...raw,
        statute_id: entryId,
        aliases: normalizedAliases(raw.aliases, entryId),
        picker_visible: raw.picker_visible !== false,
        picker_id: entryId,
      };
      entries.push(parent);
      for (const expression of normalizedExpressionRows(raw.expressions, entryId)) {
        entries.push(standaloneExpressionEntry(
          parent,
          expression,
          { pickerId: entryId, groupId: sourceExpressionGroup(parent) },
        ));
      }
      continue;
    }
    const familyDb = String(raw.family_db || '').trim();
    if (!familyDb) throw manifestDiagnostic('family_graph_manifest_db_missing', entryId);
    if (!Array.isArray(raw.segments) || !raw.segments.length) {
      throw manifestDiagnostic('family_graph_manifest_segments_missing', entryId);
    }
    const normalizedSegments = raw.segments.map((item, ordinal) => {
      const segment = typeof item === 'string' ? { work_id: item } : item;
      const segmentId = String(segment && segment.segment_id || '').trim();
      const workId = String(segment && (segment.work_id || segment.statute_id) || '').trim();
      if (!segmentId || !workId) {
        throw manifestDiagnostic('family_graph_manifest_segment_invalid', entryId, ordinal);
      }
      return {
        segment_id: segmentId,
        work_id: workId,
        title: String(segment.title || ''),
        aliases: normalizedAliases(segment.aliases, workId),
        change_count: Number.isInteger(segment.change_count) ? segment.change_count : null,
        expressions: normalizedExpressionRows(segment.expressions, workId),
      };
    });
    const defaultId = String(raw.default_segment_id || '').trim();
    const selectorSuffix = String(raw.segment_selector_suffix || '').trim();
    let aliasOwner = normalizedSegments.find(s => s.work_id === entryId) || null;
    if (!aliasOwner && defaultId) aliasOwner = normalizedSegments.find(s => s.segment_id === defaultId) || null;
    const entryAliases = normalizedAliases(raw.aliases, entryId);
    if (entryAliases.length && !aliasOwner) {
      throw manifestDiagnostic('family_graph_manifest_alias_owner_missing', entryId);
    }
    const aliasesBySegment = new Map(normalizedSegments.map(segment => [segment.segment_id, []]));
    const segmentByAlias = new Map();
    for (const segment of normalizedSegments) {
      for (const alias of [segment.work_id, ...segment.aliases]) {
        const previous = segmentByAlias.get(alias);
        if (previous && previous.segment_id !== segment.segment_id) {
          throw manifestDiagnostic('family_graph_manifest_segment_alias_conflict', alias);
        }
        segmentByAlias.set(alias, segment);
      }
    }
    for (const alias of entryAliases) {
      const owner = segmentByAlias.get(alias) || aliasOwner;
      if (owner) aliasesBySegment.get(owner.segment_id).push(alias);
    }
    for (const segment of normalizedSegments) {
      const selectorId = `${segment.work_id}${selectorSuffix}`;
      const languageAliases = selectorSuffix
        ? [`${segment.work_id}@${String(raw.lang || '').trim()}`, `${segment.work_id}:${String(raw.lang || '').trim()}`]
        : [];
      const parent = {
        ...raw,
        statute_id: selectorId,
        work_id: segment.work_id,
        title: segment.title || raw.title || segment.work_id,
        db: familyDb,
        family_db: familyDb,
        aliases: [
          ...segment.aliases,
          ...languageAliases,
          ...(segment === aliasOwner && entryId !== segment.work_id ? [entryId] : []),
          ...(aliasesBySegment.get(segment.segment_id) || []),
        ],
        change_count: segment.change_count == null ? raw.change_count : segment.change_count,
        family_artifact_key: entryId,
        family_segment_id: segment.segment_id,
        family_manifest_segments: normalizedSegments,
        picker_visible: raw.picker_visible !== false,
        picker_id: selectorId,
        // Family and standalone artifacts use the same work-scoped group, so
        // a family segment can switch to a separately exported expression
        // even when that expression cannot safely be joined into one family
        // container (for example, a pre-commencement Swedish checkpoint).
        expression_group: `${String(raw.jurisdiction || 'generic')}:work:${segment.work_id}`,
      };
      entries.push(parent);
      for (const expression of segment.expressions) {
        if (isFamilyGraphSchema(expression.schema)) {
          const childSegments = Array.isArray(expression.segments) ? expression.segments : [];
          const childSegment = childSegments.find(item =>
            String(item && (item.work_id || item.statute_id) || '').trim() === segment.work_id
          );
          if (!childSegment) {
            throw manifestDiagnostic(
              'family_graph_manifest_expression_segment_missing',
              entryId, segment.work_id, expression.lang,
            );
          }
          // ``statute_id`` is the virtual per-segment selector (for example
          // ``859/2018~sv``); the SQLite container's identity is carried by
          // the explicit family_artifact_key and must match meta.family_id.
          const childFamilyId = String(
            expression.family_artifact_key || expression.statute_id || ''
          ).trim();
          const childSuffix = String(expression.segment_selector_suffix || '').trim();
          const childSelectorId = String(
            childSegment.statute_id || `${segment.work_id}${childSuffix}`
          ).trim();
          const childEntry = {
            ...expression,
            statute_id: childSelectorId,
            work_id: segment.work_id,
            title: String(childSegment.title || expression.title || segment.work_id),
            db: String(expression.family_db || expression.db || '').trim(),
            family_db: String(expression.family_db || expression.db || '').trim(),
            family_artifact_key: childFamilyId,
            family_segment_id: String(childSegment.segment_id || '').trim(),
            family_manifest_segments: childSegments,
            aliases: expressionAliases(childSegment, segment.work_id, expression.lang),
            expression_group: sourceExpressionGroup(parent),
            picker_visible: false,
            picker_id: selectorId,
          };
          if (!childEntry.db) {
            throw manifestDiagnostic(
              'family_graph_manifest_expression_artifact_missing',
              entryId, segment.work_id, expression.lang,
            );
          }
          entries.push(childEntry);
          continue;
        }
        entries.push(standaloneExpressionEntry(
          parent,
          expression,
          { pickerId: selectorId, groupId: sourceExpressionGroup(parent) },
        ));
      }
    }
  }

  // Register canonicals first so alias-vs-canonical conflicts are independent
  // of manifest order.  No "last one wins" identity behavior is permitted.
  const idIndex = new Map();
  for (const entry of entries) {
    if (idIndex.has(entry.statute_id)) {
      throw manifestDiagnostic('manifest_statute_id_conflict', entry.statute_id);
    }
    idIndex.set(entry.statute_id, entry);
  }
  for (const entry of entries) {
    for (const alias of entry.aliases || []) {
      const owner = idIndex.get(alias);
      if (owner && owner.statute_id !== entry.statute_id) {
        throw manifestDiagnostic('manifest_alias_conflict', alias, owner.statute_id, entry.statute_id);
      }
      idIndex.set(alias, entry);
    }
  }
  return { entries, idIndex };
}

function manifestEntryForId(statuteId) {
  return manifestIdIndex.get(String(statuteId || '').trim()) || null;
}

function canonicalManifestStatuteId(statuteId) {
  const entry = manifestEntryForId(statuteId);
  return entry ? entry.statute_id : null;
}

function pickerStatuteId(statuteIdOrEntry) {
  const entry = typeof statuteIdOrEntry === 'string'
    ? manifestEntryForId(statuteIdOrEntry)
    : statuteIdOrEntry;
  return entry && entry.picker_id ? entry.picker_id : (entry && entry.statute_id) || '';
}

function explicitExpressionIdentifier(value) {
  return /(?:~|@|:)[A-Za-z]{2,}(?:-[A-Za-z0-9]+)?$/u.test(String(value || '').trim());
}

// Navigation targets are normally canonical work IDs (the picker and family
// graph use the default FI row as their stable identity). Preserve an explicit
// language-qualified target, but otherwise follow the expression language the
// reader is currently using when that sibling exists.
function preferredNavigationStatuteId(statuteId) {
  const raw = String(statuteId || '').trim();
  const requested = manifestEntryForId(raw);
  if (!requested) return raw;
  if (explicitExpressionIdentifier(raw)) return requested.statute_id;
  const current = manifestEntryForId(currentStatuteId);
  const language = String(current && current.lang || '').trim().toLowerCase();
  if (!language) return requested.statute_id;
  const groupId = sourceExpressionGroup(requested);
  const group = groupId ? expressionGroups.get(groupId) : null;
  const preferred = group && group.get(language);
  return preferred ? preferred.statute_id : requested.statute_id;
}

async function resolveFamilyDescriptors(entries) {
  const base = new URL(MANIFEST_URL, location.href);
  return Promise.all(entries.map(async entry => {
    if (typeof entry !== 'string') return normalizeFamilyDescriptor(entry);
    const url = new URL(entry, base);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') {
      throw new Error(`family_artifact_url_invalid:${entry}`);
    }
    const { body } = await fetchJsonChecked(url.href, undefined, { cache: 'no-store' });
    return normalizeFamilyDescriptor(body);
  }));
}

function normalizeFamilyDescriptor(raw) {
  const diagnostics = [];
  const isExport = raw && raw.schema === 'statute-family.v1';
  if (raw && raw.schema && !isExport) diagnostics.push(`family_schema_unsupported:${raw.schema}`);
  const familyId = String(raw && raw.family_id || '').trim();
  if (!familyId) diagnostics.push('family_id_missing');
  const seenSegments = new Set();
  const segments = [];
  for (const item of (raw && Array.isArray(raw.segments) ? raw.segments : [])) {
    const statuteId = String(item && (item.statute_id || item.work_id) || '').trim();
    if (!statuteId) { diagnostics.push('family_segment_statute_id_missing'); continue; }
    if (seenSegments.has(statuteId)) {
      diagnostics.push(`family_segment_duplicate:${statuteId}`);
      continue;
    }
    seenSegments.add(statuteId);
    segments.push({
      statute_id: statuteId,
      title: String(item.title || ''),
      effective_from: String(item.effective_from || ''),
      change_dates: Array.isArray(item.change_dates)
        ? item.change_dates.map(String).filter(d => Number.isFinite(Date.parse(d))) : [],
    });
  }
  const comparisons = new Map();
  for (const item of (raw && Array.isArray(raw.comparisons) ? raw.comparisons : [])) {
    const predecessorId = String(item && (item.predecessor_id || item.predecessor_work_id) || '').trim();
    const successorId = String(item && (item.successor_id || item.successor_work_id) || '').trim();
    if (predecessorId && successorId) comparisons.set(`${predecessorId}\u0000${successorId}`, item);
  }
  const boundaries = [];
  for (const item of (raw && Array.isArray(raw.boundaries) ? raw.boundaries : [])) {
    const predecessorId = String(item && (item.predecessor_id || item.predecessor_work_id) || '').trim();
    const successorId = String(item && (item.successor_id || item.successor_work_id) || '').trim();
    const comparison = item && item.comparison && typeof item.comparison === 'object'
      ? item.comparison
      : comparisons.get(`${predecessorId}\u0000${successorId}`) || null;
    const declaredAccepted = item && item.relation_status === 'accepted';
    const exportedAccepted = isExport && item && item.major_version === true
      && item.relation === 'successor_of';
    const boundary = {
      predecessor_id: predecessorId,
      successor_id: successorId,
      effective_from: String(item && item.effective_from || '').trim(),
      relation_status: declaredAccepted || exportedAccepted
        ? 'accepted' : String(item && item.relation_status || 'candidate').trim(),
      rule_id: String(item && item.rule_id || '').trim(),
      witness_id: String(item && item.witness_id || '').trim(),
      witness_text: String(item && item.witness_text || '').trim(),
      effects: Array.isArray(item && item.effects) ? item.effects.map(String) : [],
      effect_evidence: Array.isArray(item && item.effect_evidence)
        ? item.effect_evidence : [],
      ends_predecessor_work: Array.isArray(item && item.effects)
        && item.effects.some(effect => String(effect) === 'work_repeal'),
      comparison: comparison && Array.isArray(comparison.matches)
        ? {
          rows: comparison.matches,
          correspondence: Array.isArray(comparison.correspondence_candidates)
            ? comparison.correspondence_candidates : [],
        }
        : comparison,
      diagnostics: [],
    };
    if (!seenSegments.has(boundary.predecessor_id)) boundary.diagnostics.push('predecessor_not_in_segments');
    if (!seenSegments.has(boundary.successor_id)) boundary.diagnostics.push('successor_not_in_segments');
    if (!boundary.effective_from) boundary.diagnostics.push('boundary_effective_from_missing');
    if (boundary.relation_status === 'accepted'
        && (!boundary.rule_id || !boundary.witness_id || !boundary.witness_text)) {
      // Preserve the claim, but do not let an unwitnessed row draw a legal
      // continuity marker. This is a presentation residual, not a fallback.
      boundary.diagnostics.push('accepted_boundary_witness_incomplete');
      boundary.relation_status = 'invalid';
    }
    boundaries.push(boundary);
  }
  return {
    family_id: familyId,
    title: String(raw && raw.title || familyId),
    segments,
    boundaries,
    diagnostics,
  };
}

function familyForStatute(statuteId) {
  const canonical = canonicalManifestStatuteId(statuteId) || statuteId;
  return statuteFamilies.find(f => f.segments.some(s =>
    (canonicalManifestStatuteId(s.statute_id) || s.statute_id) === canonical)) || null;
}

function parseFamilyJson(raw, diagnostic, fallback) {
  if (raw == null || raw === '') return fallback;
  try { return JSON.parse(String(raw)); }
  catch (e) { throw manifestDiagnostic(diagnostic, e.message); }
}

// Keep boundary-effect parsing in one small, explicitly scoped helper.  This
// is deliberately separate from the boundary row mapper: older generated
// family databases did not have effects_json, and a missing/invalid value is
// a presentation diagnostic rather than an unbound variable at render time.
function familyBoundaryEffects(row, diagnostics) {
  const parsed = parseFamilyJson(
    row && row.effects_json,
    'family_graph_boundary_effects_invalid',
    [],
  );
  if (!Array.isArray(parsed) || parsed.some(effect => typeof effect !== 'string')) {
    diagnostics.push('effects_invalid');
    return [];
  }
  return parsed.slice();
}

function loadFamilyGraphDescriptor(entry, rawDb = db) {
  const tableExists = name => tableExistsInDatabase(rawDb, name);
  const qStrict = (sql, params, diagnostic) => qDatabase(rawDb, sql, params, diagnostic);
  const required = [
    'meta', 'family_segments', 'family_boundaries', 'family_timeline_points',
    'family_matches', 'segment_content_blobs', 'segment_meta', 'segment_transitions',
    'segment_initial_state', 'segment_checkpoints', 'segment_source_artifacts',
    'segment_display_nodes', 'segment_evidence_events',
  ];
  for (const table of required) {
    if (!tableExists(table)) throw manifestDiagnostic('family_graph_table_missing', table);
  }
  const schemaRow = qStrict("SELECT value FROM meta WHERE key='schema'", [], 'family_graph_meta_read')[0];
  const dbSchema = schemaRow ? parseFamilyJson(schemaRow.value, 'family_graph_schema_invalid', schemaRow.value) : null;
  if (!isFamilyGraphSchema(dbSchema)) {
    throw manifestDiagnostic('family_graph_schema_mismatch', dbSchema || 'missing');
  }
  if (dbSchema === 'statute-family-graph.v2') {
    for (const table of [
      'segment_derivation_edges',
      'segment_derivation_assessments',
      'segment_derivation_residuals',
    ]) {
      if (!tableExists(table)) throw manifestDiagnostic('family_graph_table_missing', table);
    }
  }
  const familyIdRow = qStrict("SELECT value FROM meta WHERE key='family_id'", [], 'family_graph_meta_read')[0];
  const dbFamilyId = familyIdRow
    ? parseFamilyJson(familyIdRow.value, 'family_graph_family_id_invalid', familyIdRow.value)
    : null;
  const declaredFamilyId = String(entry.family_artifact_key || entry.statute_id || '').trim();
  if (typeof dbFamilyId !== 'string' || !dbFamilyId.trim()) {
    throw manifestDiagnostic('family_graph_family_id_missing');
  }
  if (declaredFamilyId && dbFamilyId !== declaredFamilyId) {
    throw manifestDiagnostic('family_graph_family_id_mismatch', declaredFamilyId, dbFamilyId);
  }

  const segmentRows = qStrict(
    'SELECT * FROM family_segments ORDER BY ordinal, segment_id', [], 'family_graph_segments_read'
  );
  if (!segmentRows.length) throw manifestDiagnostic('family_graph_segments_empty');
  const bySegmentId = new Map();
  const byWorkId = new Map();
  for (const row of segmentRows) {
    const segmentId = String(row.segment_id || '').trim();
    const workId = String(row.work_id || '').trim();
    if (!segmentId || !workId) throw manifestDiagnostic('family_graph_segment_identity_missing');
    if (bySegmentId.has(segmentId)) throw manifestDiagnostic('family_graph_segment_id_conflict', segmentId);
    if (byWorkId.has(workId)) throw manifestDiagnostic('family_graph_work_id_conflict', workId);
    const segment = {
      segment_id: segmentId,
      work_id: workId,
      statute_id: workId,
      title: String(row.title || ''),
      effective_from: String(row.effective_from || ''),
      effective_to: String(row.effective_to || ''),
      baseline_tree_hash: String(row.baseline_tree_hash || ''),
      baseline_count: row.baseline_count == null ? NaN : Number(row.baseline_count),
      change_dates: parseFamilyJson(row.change_dates, 'family_graph_change_dates_invalid', []),
    };
    if (!Array.isArray(segment.change_dates)) {
      throw manifestDiagnostic('family_graph_change_dates_invalid', segmentId, 'expected_array');
    }
    bySegmentId.set(segmentId, segment);
    byWorkId.set(workId, segment);
  }

  for (const declared of entry.family_manifest_segments || []) {
    const stored = bySegmentId.get(declared.segment_id);
    if (!stored || stored.statute_id !== declared.work_id) {
      throw manifestDiagnostic(
        'family_graph_manifest_db_segment_mismatch', declared.segment_id, declared.work_id
      );
    }
  }
  const declaredSegments = entry.family_manifest_segments || [];
  const declaredIds = new Set(declaredSegments.map(item => String(item.segment_id || '')));
  const storedIds = new Set(bySegmentId.keys());
  const missingDeclared = [...declaredIds].filter(id => !storedIds.has(id));
  const extraStored = [...storedIds].filter(id => !declaredIds.has(id));
  if (missingDeclared.length || extraStored.length
      || declaredSegments.length !== bySegmentId.size) {
    throw manifestDiagnostic(
      'family_graph_manifest_db_segment_set_mismatch',
      `missing=${missingDeclared.join(',') || '—'} extra=${extraStored.join(',') || '—'}`
    );
  }

  // A non-default expression gets a language-qualified selector so FI and SV
  // family artifacts can coexist in one manifest.  The raw work_id remains
  // the family graph's identity and is never rewritten in SQLite.
  const selectorSuffix = String(entry.segment_selector_suffix || '').trim();
  if (selectorSuffix) {
    for (const segment of bySegmentId.values()) {
      segment.statute_id = `${segment.work_id}${selectorSuffix}`;
    }
  }

  const diagnostics = [];
  // Findings are part of the projection's total accounting.  They do not
  // authorize replay, but dropping them here would make a collision or
  // unresolved boundary look like a clean artifact to the viewer.
  if (tableExists('family_findings')) {
    for (const row of qStrict(
      'SELECT finding_id, kind, severity, rule_id FROM family_findings ORDER BY finding_id',
      [], 'family_graph_findings_read'
    )) {
      const findingId = String(row.finding_id || '').trim();
      const kind = String(row.kind || '').trim();
      const severity = String(row.severity || '').trim();
      const ruleId = String(row.rule_id || '').trim();
      if (!findingId || !kind || !severity || !ruleId) {
        throw manifestDiagnostic('family_graph_finding_invalid', findingId || 'missing');
      }
      diagnostics.push(`${kind} [${severity}] (${ruleId})`);
    }
  }
  const boundaryRows = qStrict(
    'SELECT * FROM family_boundaries ORDER BY effective_from, boundary_id',
    [], 'family_graph_boundaries_read'
  );
  const effectEvidenceByBoundary = new Map();
  if (tableExists('family_boundary_effects')) {
    for (const row of qStrict(
      'SELECT * FROM family_boundary_effects ORDER BY boundary_id, effect_ordinal',
      [], 'family_graph_boundary_effects_read'
    )) {
      const boundaryId = String(row.boundary_id || '');
      const effect = String(row.effect || '');
      const evidence = {
        effect,
        witness_id: String(row.witness_id || ''),
        witness_text: String(row.witness_text || ''),
        rule_id: String(row.rule_id || ''),
        source_locator: String(row.source_locator || ''),
        scope: String(row.scope || ''),
        effective_until: row.effective_until == null ? null : String(row.effective_until),
      };
      if (!effect || !evidence.witness_id || !evidence.witness_text || !evidence.rule_id) {
        throw manifestDiagnostic('family_graph_boundary_effects_invalid', boundaryId);
      }
      if (!effectEvidenceByBoundary.has(boundaryId)) effectEvidenceByBoundary.set(boundaryId, []);
      effectEvidenceByBoundary.get(boundaryId).push(evidence);
    }
  }
  const matchesByBoundary = new Map();
  for (const row of qStrict(
    'SELECT * FROM family_matches ORDER BY boundary_id, row_ordinal',
    [], 'family_graph_matches_read'
  )) {
    const boundaryId = String(row.boundary_id || '');
    const match = {
      predecessor_address: row.predecessor_address || null,
      successor_address: row.successor_address || null,
      status: String(row.status || 'candidate'),
      raw_status: String(row.raw_status || ''),
      rule_id: String(row.rule_id || ''),
      evidence: parseFamilyJson(row.evidence_json, 'family_graph_match_evidence_invalid', null),
      candidate_addresses: parseFamilyJson(row.candidates_json, 'family_graph_match_candidates_invalid', []),
      predecessor_text: row.predecessor_text == null ? null : String(row.predecessor_text),
      successor_text: row.successor_text == null ? null : String(row.successor_text),
    };
    if (!Array.isArray(match.candidate_addresses)) {
      throw manifestDiagnostic('family_graph_match_candidates_invalid', boundaryId, row.row_ordinal);
    }
    if (!matchesByBoundary.has(boundaryId)) matchesByBoundary.set(boundaryId, []);
    matchesByBoundary.get(boundaryId).push(match);
  }
  const correspondenceByBoundary = new Map();
  if (tableExists('family_correspondence_candidates')) {
    for (const row of qStrict(
      'SELECT * FROM family_correspondence_candidates ORDER BY boundary_id, row_ordinal',
      [], 'family_graph_correspondence_read'
    )) {
      const boundaryId = String(row.boundary_id || '');
      const evidence = parseFamilyJson(
        row.evidence_json, 'family_graph_correspondence_evidence_invalid', {}
      );
      if (!evidence || typeof evidence !== 'object' || Array.isArray(evidence)) {
        throw manifestDiagnostic('family_graph_correspondence_evidence_invalid', boundaryId);
      }
      const candidate = {
        predecessor_address: String(row.predecessor_address || ''),
        successor_address: String(row.successor_address || ''),
        rank: Number(row.rank) || 0,
        score: Number(row.score) || 0,
        text_similarity: Number(row.text_similarity) || 0,
        token_overlap: Number(row.token_overlap) || 0,
        rule_id: String(row.rule_id || ''),
        evidence,
        predecessor_text: row.predecessor_text == null ? '' : String(row.predecessor_text),
        successor_text: row.successor_text == null ? '' : String(row.successor_text),
      };
      if (!candidate.predecessor_address || !candidate.successor_address
          || candidate.rank < 1 || candidate.score < 0 || candidate.score > 1) {
        throw manifestDiagnostic('family_graph_correspondence_row_invalid', boundaryId);
      }
      if (!correspondenceByBoundary.has(boundaryId)) correspondenceByBoundary.set(boundaryId, []);
      correspondenceByBoundary.get(boundaryId).push(candidate);
    }
  }
  const boundaries = boundaryRows.map(row => {
    const predecessor = bySegmentId.get(String(row.predecessor_segment_id || ''));
    const successor = bySegmentId.get(String(row.successor_segment_id || ''));
    const boundaryDiagnostics = [];
    if (!predecessor) boundaryDiagnostics.push('predecessor_segment_missing');
    if (!successor) boundaryDiagnostics.push('successor_segment_missing');
    let relationStatus = String(row.relation_status || 'candidate');
    if (relationStatus === 'accepted'
        && (!row.witness_id || !row.witness_text || !row.rule_id)) {
      relationStatus = 'invalid';
      boundaryDiagnostics.push('accepted_boundary_witness_incomplete');
    }
    const safeEffects = familyBoundaryEffects(row, boundaryDiagnostics);
    const effectEvidence = effectEvidenceByBoundary.get(String(row.boundary_id || '')) || [];
    return {
      boundary_id: String(row.boundary_id || ''),
      predecessor_id: predecessor ? predecessor.statute_id : String(row.predecessor_segment_id || ''),
      successor_id: successor ? successor.statute_id : String(row.successor_segment_id || ''),
      effective_from: String(row.effective_from || ''),
      relation_status: relationStatus,
      witness_id: String(row.witness_id || ''),
      witness_text: String(row.witness_text || ''),
      rule_id: String(row.rule_id || ''),
      effects: safeEffects,
      effect_evidence: effectEvidence,
      ends_predecessor_work: safeEffects.some(effect => effect === 'work_repeal'),
      comparison: {
        rows: matchesByBoundary.get(String(row.boundary_id || '')) || [],
        correspondence: correspondenceByBoundary.get(String(row.boundary_id || '')) || [],
      },
      diagnostics: boundaryDiagnostics,
    };
  });

  const volumeBySegmentDate = new Map();
  for (const row of qStrict(
    'SELECT segment_id, effective_date, COUNT(*) AS transition_count, '
      + 'COUNT(DISTINCT target_address) AS affected_units '
      + 'FROM segment_transitions GROUP BY segment_id, effective_date',
    [], 'family_graph_transition_volume_read'
  )) {
    volumeBySegmentDate.set(
      `${String(row.segment_id || '')}\u0000${String(row.effective_date || '')}`,
      {
        transitions: Number(row.transition_count) || 0,
        units: Number(row.affected_units) || 0,
      },
    );
  }
  const timelinePoints = qStrict(
    'SELECT * FROM family_timeline_points ORDER BY axis_ordinal, point_id',
    [], 'family_graph_timeline_read'
  ).map(row => {
    const segment = bySegmentId.get(String(row.segment_id || ''));
    if (!segment) throw manifestDiagnostic('family_graph_point_segment_missing', row.point_id);
    const localDate = row.local_checkpoint_date == null
      ? null : String(row.local_checkpoint_date);
    const volume = localDate
      ? volumeBySegmentDate.get(`${segment.segment_id}\u0000${localDate}`)
      : null;
    return {
      point_id: String(row.point_id || ''),
      axis_ordinal: Number(row.axis_ordinal),
      date: String(row.axis_date || ''),
      statute_id: segment.statute_id,
      segment_id: segment.segment_id,
      kind: String(row.point_kind || 'checkpoint'),
      local_checkpoint_date: localDate,
      verification_kind: String(row.verification_kind || ''),
      tree_hash: String(row.tree_hash || ''),
      active_node_count: row.active_node_count == null ? NaN : Number(row.active_node_count),
      boundary_id: row.boundary_id == null ? null : String(row.boundary_id),
      volume: volume || { transitions: 0, units: 0 },
    };
  });
  return {
    family_id: String(entry.family_artifact_key || entry.statute_id),
    title: String(entry.family_title || entry.title || ''),
    segments: segmentRows.map(row => bySegmentId.get(String(row.segment_id))),
    boundaries,
    diagnostics,
    bySegmentId,
    byWorkId,
    timelinePoints,
  };
}

function localTodayIso() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function defaultChangeDateIndex() {
  if (!changeDates.length) return -1;
  const today = localTodayIso();
  for (let i = changeDates.length - 1; i >= 0; i--) {
    if (changeDates[i] <= today) return i;
  }
  return 0;
}

async function rerenderAll() {
  if (!db || !changeDates.length) return;
  const m = mode;
  const workLoad = captureWorkLoad();
  suppressHashUpdate = true;
  try {
    renderShell();
    setMode(m, /*skipRender*/ true);
    if (m === 'law') await selectDate(curDateIdx >= 0 ? curDateIdx : defaultChangeDateIndex());
    else if (m === 'amendments') renderAmendments();
    else if (m === 'search') renderSearch();
    else if (m === 'compare') renderCompare();
    else if (m === 'expression-compare') renderExpressionCompare();
    else if (m === 'transition') renderFamilyTransitionMode();
    else renderFamilyCorrespondenceMode();
  } finally {
    suppressHashUpdate = false;
    if (workLoadStillCurrent(workLoad)) updateHash();
  }
}

function loadProgressHtml(label, percent, detail, indeterminate) {
  const pct = Math.max(0, Math.min(100, Math.round(percent || 0)));
  const barClass = indeterminate ? 'load-bar indeterminate' : 'load-bar';
  const barStyle = indeterminate ? '' : ` style="width: ${pct}%"`;
  return `<div class="load-panel" role="status" aria-live="polite">`
    + `<div class="load-title" id="load-title">${escHtml(label)}</div>`
    + `<div class="load-track" aria-hidden="true"><div id="load-bar" class="${barClass}"${barStyle}></div></div>`
    + `<div class="load-meta" id="load-meta">${escHtml(detail || '')}</div>`
    + `</div>`;
}

function setLoadProgress(percent, label, detail, indeterminate) {
  const title = document.getElementById('load-title');
  const bar = document.getElementById('load-bar');
  const meta = document.getElementById('load-meta');
  if (title) title.textContent = label;
  if (bar) {
    bar.classList.toggle('indeterminate', Boolean(indeterminate));
    if (indeterminate) bar.style.removeProperty('width');
    else bar.style.width = `${Math.max(0, Math.min(100, Math.round(percent || 0)))}%`;
  }
  if (meta) meta.textContent = detail || '';
}

function formatLoadBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${n} B`;
}

async function fetchArrayBufferWithProgress(url, onProgress, options) {
  const opts = options || {};
  const resp = await fetch(url, {
    cache: 'no-store',
    headers: opts.headers || {},
    signal: opts.signal,
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status} (${url})`);
  const total = Number(resp.headers.get('content-length')) || Number(opts.expectedSize) || 0;
  if (!resp.body || typeof resp.body.getReader !== 'function') {
    const buf = await resp.arrayBuffer();
    onProgress(buf.byteLength, total || buf.byteLength);
    return buf;
  }

  const reader = resp.body.getReader();
  const chunks = [];
  let loaded = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    loaded += value.byteLength;
    onProgress(loaded, total);
  }

  const bytes = new Uint8Array(loaded);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes.buffer;
}

// Web Crypto is only exposed in a secure context.  The viewer is also
// deliberately usable from a plain HTTP LAN address, so digest verification
// must not disappear merely because ``crypto.subtle`` is unavailable there.
// Keep a small, deterministic SHA-256 implementation as the explicit
// fallback; both paths return the same lowercase hexadecimal digest.
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5,
  0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
  0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
  0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
  0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5,
  0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function sha256RotateRight(value, bits) {
  return ((value >>> bits) | (value << (32 - bits))) >>> 0;
}

function sha256ArrayBufferFallback(buffer) {
  const input = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const paddedLength = Math.ceil((input.byteLength + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLength);
  padded.set(input);
  padded[input.byteLength] = 0x80;
  const bitLength = input.byteLength * 8;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000));
  view.setUint32(paddedLength - 4, bitLength >>> 0);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;
  const words = new Uint32Array(64);

  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) words[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i += 1) {
      const w15 = words[i - 15];
      const s0 = sha256RotateRight(w15, 7) ^ sha256RotateRight(w15, 18) ^ (w15 >>> 3);
      const w2 = words[i - 2];
      const s1 = sha256RotateRight(w2, 17) ^ sha256RotateRight(w2, 19) ^ (w2 >>> 10);
      words[i] = (words[i - 16] + s0 + words[i - 7] + s1) >>> 0;
    }

    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;
    for (let i = 0; i < 64; i += 1) {
      const s1 = sha256RotateRight(e, 6) ^ sha256RotateRight(e, 11) ^ sha256RotateRight(e, 25);
      const choose = (e & f) ^ (~e & g);
      const temp1 = (h + s1 + choose + SHA256_K[i] + words[i]) >>> 0;
      const s0 = sha256RotateRight(a, 2) ^ sha256RotateRight(a, 13) ^ sha256RotateRight(a, 22);
      const majority = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (s0 + majority) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map(word => word.toString(16).padStart(8, '0'))
    .join('');
}

async function sha256ArrayBuffer(buffer, options) {
  const forceFallback = Boolean(options && options.forceFallback);
  const subtle = !forceFallback && typeof globalThis !== 'undefined'
    && globalThis.crypto && globalThis.crypto.subtle
    && typeof globalThis.crypto.subtle.digest === 'function'
    ? globalThis.crypto.subtle : null;
  if (subtle) {
    const digest = await subtle.digest('SHA-256', buffer);
    return [...new Uint8Array(digest)]
      .map(b => b.toString(16).padStart(2, '0'))
      .join('');
  }
  return sha256ArrayBufferFallback(buffer);
}

// A pinned digest is the advertised artifact. Mismatched bytes are not that
// artifact. The only existing development identity is a release that declares
// itself non-immutable; that open must not keep the advertised release or hash.
async function pinnedArtifactVerdict(buffer, entry) {
  const expected = typeof entry.artifact_sha256 === 'string' ? entry.artifact_sha256 : '';
  if (!expected) return { digest: null, unverified: false };
  const actual = await sha256ArrayBuffer(buffer);
  if (actual === expected) return { digest: actual, unverified: false };
  if (entry && entry.api_release_development === true) {
    console.warn(tr('dbHashMismatch', expected.slice(0, 12), actual.slice(0, 12)));
    return { digest: actual, unverified: true };
  }
  throw new Error(tr('dbHashMismatch', expected.slice(0, 12), actual.slice(0, 12)));
}

function originForOpenedArtifact(entry, verdict) {
  if (!entry || !entry.api_base) {
    return { kind: 'manifest', manifestUrl: MANIFEST_URL };
  }
  if (verdict && verdict.unverified) {
    return {
      kind: 'api-unverified',
      apiBase: entry.api_base,
      releaseId: null,
      exportId: null,
      artifactSha256: verdict.digest,
      unverified: true,
    };
  }
  return {
    kind: 'api',
    apiBase: entry.api_base,
    releaseId: entry.api_release_id || null,
    exportId: entry.export_id || null,
    artifactSha256: (verdict && verdict.digest) || entry.artifact_sha256 || null,
  };
}

function expressionMetaValue(rows, key) {
  const row = rows.find(item => String(item.key || '') === key);
  if (!row || row.value == null) return null;
  try { return JSON.parse(row.value); } catch (e) { return row.value; }
}

function initialLiveFromRows(rows) {
  const initialLiveMap = new Map();
  for (const row of rows) {
    requireContentAddress(row.address, 'initial_state');
    requireContentHash(row.content_hash, 'initial_state');
    if (initialLiveMap.has(row.address)) throw new Error(`initial_state_address_duplicate:${row.address}`);
    initialLiveMap.set(row.address, row.content_hash);
  }
  return initialLiveMap;
}

function readExpressionDataset(rawDb, entry, primary = false) {
  const family = entry && isFamilyGraphSchema(entry.schema);
  const required = family
    ? ['meta', 'segment_meta', 'segment_transitions', 'segment_initial_state',
      'segment_checkpoints', 'segment_content_blobs']
    : ['meta', 'transitions', 'checkpoints', 'content_blobs'];
  for (const table of required) {
    if (!tableExistsInDatabase(rawDb, table)) {
      throw manifestDiagnostic('expression_compare_table_missing', table);
    }
  }
  const rootMetaRows = qDatabase(rawDb, 'SELECT key, value FROM meta', [], 'expression_compare_meta_read');
  const rootSchema = expressionMetaValue(rootMetaRows, 'schema_version')
    || expressionMetaValue(rootMetaRows, 'schema');
  if (family) {
    if (!isFamilyGraphSchema(rootSchema)) {
      throw manifestDiagnostic('expression_compare_family_schema_mismatch', rootSchema || 'missing');
    }
  } else if (!isTransitionGraphSchema(rootSchema)) {
    throw manifestDiagnostic('expression_compare_schema_mismatch', rootSchema || 'missing');
  }

  let metaRows = rootMetaRows;
  let where = [];
  if (family) {
    const segmentId = String(entry.family_segment_id || '').trim();
    if (!segmentId) throw manifestDiagnostic('expression_compare_family_segment_missing');
    metaRows = qDatabase(
      rawDb,
      'SELECT key, value FROM segment_meta WHERE segment_id=?',
      [segmentId],
      'expression_compare_segment_meta_read',
    );
    if (!metaRows.length) throw manifestDiagnostic('expression_compare_family_segment_unknown', segmentId);
    const segmentSchema = expressionMetaValue(metaRows, 'schema_version')
      || expressionMetaValue(metaRows, 'schema');
    if (!isTransitionGraphSchema(segmentSchema)) {
      throw manifestDiagnostic('expression_compare_segment_schema_mismatch', segmentId, segmentSchema || 'missing');
    }
    where = [segmentId];
  }
  const prefix = family ? 'segment_' : '';
  const scoped = family ? ' WHERE segment_id=?' : '';
  const transitionSql = family
    ? `SELECT * FROM ${prefix}transitions${scoped} ORDER BY sequence ASC`
    : 'SELECT * FROM transitions ORDER BY sequence ASC';
  const initialSql = family
    ? `SELECT * FROM ${prefix}initial_state${scoped} ORDER BY document_order, address`
    : 'SELECT * FROM initial_state ORDER BY document_order, address';
  const checkpointSql = family
    ? `SELECT * FROM ${prefix}checkpoints${scoped} ORDER BY date`
    : 'SELECT * FROM checkpoints ORDER BY date';
  const transitionsRows = qDatabase(rawDb, transitionSql, where, 'expression_compare_transitions_read');
  const initialRows = (!family && !tableExistsInDatabase(rawDb, 'initial_state'))
    ? []
    : qDatabase(rawDb, initialSql, where, 'expression_compare_initial_read');
  const checkpointRows = qDatabase(rawDb, checkpointSql, where, 'expression_compare_checkpoints_read');
  const initialLiveMap = initialLiveFromRows(initialRows);
  const checkpoints = {};
  for (const row of checkpointRows) {
    if (row.date) checkpoints[String(row.date)] = row;
  }
  const datesValue = expressionMetaValue(metaRows, 'change_dates');
  const dates = primary && datesValue != null ? datesValue : Array.isArray(datesValue)
    ? datesValue.map(String).filter(date => /^\d{4}-\d{2}-\d{2}$/.test(date)).sort()
    : Object.keys(checkpoints).sort();
  if (!Array.isArray(dates)) throw manifestDiagnostic('segment_change_dates_invalid', entry.statute_id);
  if (!dates.length) throw manifestDiagnostic('expression_compare_dates_missing', entry.statute_id);
  const title = expressionMetaValue(metaRows, 'title') || entry.title || entry.statute_id;
  const lang = expressionMetaValue(metaRows, 'lang') || entry.lang || 'en';
  const jurisdiction = expressionMetaValue(metaRows, 'jurisdiction') || entry.jurisdiction || 'generic';
  let parallelFindings = [];
  const parallelTableExists = !primary && tableExistsInDatabase(rawDb, 'parallel_findings');
  const parallelTableColumns = parallelTableExists
    ? qDatabase(rawDb, 'PRAGMA table_info(parallel_findings)', [], 'expression_compare_parallel_findings_schema')
      .map(row => String(row.name || ''))
    : [];
  const parallelFindingsAvailable = parallelTableExists
    && (!family || parallelTableColumns.includes('segment_id'));
  if (parallelFindingsAvailable) {
    const findingSql = family
      ? 'SELECT * FROM parallel_findings WHERE segment_id=? ORDER BY finding_id'
      : 'SELECT * FROM parallel_findings ORDER BY finding_id';
    parallelFindings = qDatabase(
      rawDb,
      findingSql,
      family ? [where[0]] : [],
      'expression_compare_parallel_findings_read',
    );
  }
  // The same explicit database/segment reader supplies primary hydration.
  // Presentation tables remain optional; an existing table's failed read is
  // distinct from its supported absence.
  const presentation = {};
  if (primary) {
    const optionalRows = (name, order) => {
      const table = prefix + name;
      return tableExistsInDatabase(rawDb, table)
        ? qDatabase(rawDb, `SELECT * FROM ${table}${scoped}${order ? ` ORDER BY ${order}` : ''}`,
          where, `session_${name}_read`) : [];
    };
    presentation.sources = optionalRows('source_artifacts');
    presentation.display = optionalRows('display_nodes', 'date, address');
    presentation.interlinks = tableExistsInDatabase(rawDb, prefix + 'interlinks')
      ? optionalRows('interlinks', 'interlink_id') : optionalRows('lawvm_interlinks', 'interlink_id');
    presentation.targets = optionalRows('lawvm_interlink_targets', 'target_key');
    presentation.overlays = optionalRows('lawvm_surface_overlays', 'overlay_id');
    presentation.evidence = optionalRows('evidence_events', 'event_id');
  }
  return {
    db: rawDb,
    metaRows,
    presentation,
    initialStateAvailable: family || tableExistsInDatabase(rawDb, 'initial_state'),
    entry,
    family,
    segmentId: family ? where[0] : null,
    title: String(title),
    lang: String(lang),
    jurisdiction: String(jurisdiction),
    transitions: transitionsRows,
    initialLive: initialLiveMap,
    checkpoints,
    changeDates: dates,
    parallelFindings,
    parallelFindingsAvailable,
    blobCache: Object.create(null),
  };
}

function expressionBlob(state, contentHash) {
  try {
    return requiredBlob(state.db, state.family, state.segmentId, state.blobCache, contentHash);
  } catch (error) {
    if (expressionCompareState && expressionCompareState.data === state) showRequiredContentError(error);
    throw error;
  }
}

function foldExpressionAt(state, date) {
  const live = new Map();
  const failures = [];
  for (const transition of state.transitions) {
    if (String(transition.effective_date || '') > date) break;
    if (transition.expires_date && transition.expires_date !== '') {
      throw manifestDiagnostic(
        'expression_compare_expires_date_unsupported', transition.transition_id || 'unknown'
      );
    }
    requireContentAddress(transition.target_address, 'transition_target');
    if (transition.pre_hash !== '') requireContentHash(transition.pre_hash, 'transition_pre_hash');
    const address = transition.target_address;
    const current = live.get(address) || '';
    if (current !== transition.pre_hash) {
      failures.push({
        kind: 'pre_hash_mismatch', address,
        expected: transition.pre_hash, actual: current,
      });
    }
    if (transition.action === 'delete_subtree' || transition.action === 'tombstone') {
      live.delete(address);
    } else if (transition.post_hash == null || transition.post_hash === '') {
      throw new Error(
        `empty post_hash on ${transition.action || 'unknown'} — refusing to render a missing hash as a repeal `
        + `(transition ${transition.transition_id || 'unknown'}, address ${address}).`);
    } else {
      requireContentHash(transition.post_hash, 'transition_post_hash');
      live.set(address, transition.post_hash);
    }
  }
  return { live, failures };
}

function expressionNodeOwnText(node) {
  if (!node) return '';
  const parts = [];
  if (node.text && String(node.text).trim()) parts.push(String(node.text).trim());
  for (const child of node.children || []) {
    if (child.kind === 'num' || child.kind === 'heading') continue;
    // A structural child with its own label is a separate row. One with no
    // label has no address, so its wording stays on this row.
    if (ADDR_SEG[child.kind] && addrComponent(child)) continue;
    const text = nodeToText(child);
    if (text) parts.push(text);
  }
  return parts.join(' ').replace(/\s+/g, ' ').trim();
}

function collectExpressionRows(state, live, date, blobGetter) {
  const rows = new Map();
  const visit = (address, node) => {
    if (!node) return;
    const ownText = expressionNodeOwnText(node);
    const heading = nodeHeading(node);
    if (ownText || heading || ROW_KINDS.has(node.kind)) {
      rows.set(address, {
        address,
        kind: String(node.kind || ''),
        label: kindLabel(node, 0),
        heading,
        text: ownText,
      });
    }
    for (const child of structChildren(node, address)) {
      if (child.childAddr) visit(child.childAddr, child.child);
    }
  };
  for (const [address, contentHash] of [...live.entries()].sort((a, b) => addrCompare(a[0], b[0]))) {
    visit(address, blobGetter(contentHash, date));
  }
  // Very coarse or empty exports may not expose addressable descendants.  A
  // root text row is still a useful synchronized anchor in that case.
  if (!rows.size) {
    for (const [address, contentHash] of live.entries()) {
      const node = blobGetter(contentHash, date);
      if (node) rows.set(address, {
        address, kind: String(node.kind || ''), label: kindLabel(node, 0),
        heading: nodeHeading(node), text: nodeToText(node),
      });
    }
  }
  return rows;
}

/**
 * Pair the two authentic expressions on the work-level legal clock.
 *
 * v1 deliberately assumes that one Act/work ID has one commencement/effective
 * date sequence for every language expression.  Publication and acquisition
 * dates are not pairing inputs and never become UI dates.  A right-hand
 * checkpoint that is absent from an older/stale export is still folded at the
 * selected work date; its own checkpoint badge remains unavailable rather than
 * inventing a nearest-prior legal state.
 */
function expressionPairingForDate(mainDate, mainDates, pairDates) {
  const right = [...new Set((pairDates || []).map(String).filter(Boolean))].sort();
  const wanted = String(mainDate || '');
  if (!wanted) return {
    status: 'unresolved', displayDate: null, mainDate: String(mainDate || ''),
  };
  if (right.includes(wanted)) return {
    status: 'exact_date', displayDate: wanted, mainDate: wanted, hasCheckpoint: true,
  };
  return {
    status: 'work_clock_assumed', displayDate: wanted, mainDate: wanted,
    hasCheckpoint: false,
  };
}

function isCurrentLoadRequest(generation) {
  return generation == null || generation === loadRequestGeneration;
}

function closeExpressionCompare() {
  if (expressionCompareController) expressionCompareController.abort();
  expressionCompareController = null;
  if (expressionCompareState && expressionCompareState.ownsDb && expressionCompareState.db) {
    expressionCompareState.db.close();
  }
  expressionCompareState = null;
  expressionCompareGeneration += 1;
}

function expressionContextMatches(state, entry) {
  if (!state || !entry || entry.availability === 'unavailable') return false;
  const family = isFamilyGraphSchema(entry.schema);
  return state.resourceKey === resourceDescriptor(entry)
    && state.data.entry.statute_id === entry.statute_id
    && state.data.entry.schema === entry.schema
    && state.data.family === family
    && state.data.segmentId === (family ? entry.family_segment_id : null);
}

async function ensureExpressionCompare(entry) {
  entry = captureManifestEntry(entry);
  if (!entry || entry.availability === 'unavailable') {
    closeExpressionCompare();
    throw new Error(entry ? entry.unavailable_reason || 'unavailable' : 'expression_compare_pair_missing');
  }
  const key = resourceDescriptor(entry);
  if (expressionContextMatches(expressionCompareState, entry)) return expressionCompareState;
  closeExpressionCompare();
  const generation = expressionCompareGeneration;
  const controller = new AbortController();
  expressionCompareController = controller;
  let candidateDb = null;
  try {
    const SQL = await initSqlJs({ locateFile: f =>
      `https://cdnjs.cloudflare.com/ajax/libs/sql.js/1.13.0/${f}` });
    if (generation !== expressionCompareGeneration) return null;
    const headers = {};
    if (entry.api_release_id) headers['X-LawVM-Release-Id'] = entry.api_release_id;
    const buffer = await fetchArrayBufferWithProgress(entry.db, () => {},
      { headers, expectedSize: entry.artifact_size_bytes, signal: controller.signal });
    if (generation !== expressionCompareGeneration) return null;
    const verdict = await pinnedArtifactVerdict(buffer, entry);
    if (generation !== expressionCompareGeneration) return null;
    candidateDb = new SQL.Database(new Uint8Array(buffer));
    const data = readExpressionDataset(candidateDb, entry);
    expressionCompareState = {
      entry, resourceKey: key, db: candidateDb, data, ownsDb: true,
      artifactDigest: verdict.digest,
      artifactUnverified: verdict.unverified,
      pairVerification: 'pending', pairingStatus: 'pending', pairing: null,
      structuralIssuesOnly: false, structuralIssueIndex: 0, currentPairFindings: [],
    };
    candidateDb = null;
    return expressionCompareState;
  } finally {
    if (candidateDb) candidateDb.close();
    if (expressionCompareController === controller) expressionCompareController = null;
  }
}

function expressionMainDate() {
  if (activeFamilyGraph && familyOriginPoint) {
    return familyOriginPoint.local_checkpoint_date || familyOriginPoint.date || '';
  }
  return changeDates[curDateIdx] || '';
}

// Clear one active session as a unit. A pending load owns any detached handle;
// there is no retained old-data rollback snapshot or partial active candidate.
function clearLoadedStatute() {
  db = null; currentStatuteId = null; currentArtifactKey = null;
  activeFamilyGraph = null; activeFamilySegmentId = null; currentFamily = null;
  familyGraphTimelinePoints = []; activeFamilyPointId = null;
  familyOriginPoint = null; selectedFamilyTransitionId = null;
  transitions = []; initialLive = new Map(); initialStateAvailable = false;
  checkpointByDate = {}; changeDates = []; sourceById = {}; sourceGaps = [];
  sourceGapsByDate = new Map(); metaInfo = {}; dataOriginInfo = { kind: 'manifest' };
  curDateIdx = -1; curLive = new Map(); prevLive = new Map(); curTombstoned = new Map();
  changedAddrs = new Set(); curTreeHash = ''; curVerificationStatus = 'pending';
  blobCache = Object.create(null); selectedAddress = null; selectedSourceId = null;
  clearInternalJumpStack();
  allFoldsMemo = null; changeIdxCache = null; changeIdxPartial = null;
  laterFoldFailure = null; blobTextByHash = {};
  prevMapCache.clear();
  ghostsByParent = null; ghostsDateIdx = -1;
  entirelyAbsentCache = null; entirelyAbsentDateIdx = -1;
  interlinks = []; interlinksByRenderedAddress = new Map(); interlinkTargetsByKey = new Map();
  surfaceOverlays = []; overlaysByRenderedAddress = new Map(); overlaysById = new Map();
  displayNodeByDateAddress = new Map(); displayRowsByAddress = new Map();
  evidenceEvents = []; evidenceBySource = new Map(); evidenceByDate = new Map(); evidenceWithAddress = [];
  compareSel = { d1: null, d2: null }; searchHighlight = null;
  if (window.CSS && CSS.highlights) CSS.highlights.delete(SEARCH_HL_NAME);
  setStatutePickerValue('');
  updateSourceExpressionToggle();
  renderedAddrBySuffix = null;
  const doc = document.getElementById('doc');
  if (doc) doc.innerHTML = '';
  const slot = document.getElementById('verify-slot');
  if (slot) slot.innerHTML = '';
}

// Normalized manifest values are JSON inputs. Capture once at acquisition,
// before any await; retain that same immutable input in the dataset/receipt.
function captureManifestEntry(entry) {
  return entry ? freezeDecodedValue(structuredClone(entry)) : null;
}

function resourceDescriptor(entry) {
  return JSON.stringify([entry.db, entry.artifact_sha256 || null,
    entry.api_release_id || null, entry.artifact_size_bytes == null ? null : entry.artifact_size_bytes,
    entry.api_release_development === true, entry.api_base || null, entry.export_id || null]);
}

function dateIndexForDataset(data, requestedDate) {
  const exact = requestedDate ? data.changeDates.indexOf(requestedDate) : -1;
  if (exact >= 0) return exact;
  const today = localTodayIso();
  for (let i = data.changeDates.length - 1; i >= 0; i--) if (data.changeDates[i] <= today) return i;
  return 0;
}

// One frame owner serves candidate loading and ordinary date selection. The
// supplied context is local to the exact database/segment, never active globals.
async function prepareDateFrame(data, idx, originPoint = null) {
  const date = data.changeDates[idx];
  const folded = originPoint
    ? { live: new Map(data.initialLive), tombstoned: new Map(), failures: [] }
    : foldAt(date, data.transitions);
  const previous = originPoint ? new Map() : idx > 0
    ? foldAt(data.changeDates[idx - 1], data.transitions).live
    : data.initialStateAvailable ? new Map(data.initialLive) : new Map();
  // Both current and previous content are required by changes/history rendering.
  for (const map of [folded.live, previous]) {
    for (const hash of map.values()) requiredBlob(data.db, data.family, data.segmentId, data.blobCache, hash);
  }
  const hash = await reproducibleTreeHash(folded.live);
  return { ...folded, previous, hash };
}

function activeDataset() {
  return { db, family: !!activeFamilyGraph, segmentId: activeFamilySegmentId,
    transitions, initialLive, initialStateAvailable, changeDates, blobCache };
}

function publishLoadedStatute(data, graph, origin, artifactKey) {
  db = data.db; blobCache = data.blobCache;
  currentStatuteId = data.entry.statute_id; currentArtifactKey = artifactKey;
  activeFamilyGraph = graph; activeFamilySegmentId = data.segmentId;
  currentFamily = graph || familyForStatute(currentStatuteId);
  familyGraphTimelinePoints = graph ? graph.timelinePoints : [];
  dataOriginInfo = origin;
  transitions = data.transitions; initialLive = data.initialLive;
  initialStateAvailable = data.initialStateAvailable;
  checkpointByDate = data.checkpoints; changeDates = data.changeDates;
  for (const row of data.presentation.sources) sourceById[row.source_id] = row;
  const gaps = expressionMetaValue(data.metaRows, 'source_gaps');
  sourceGaps = Array.isArray(gaps) ? gaps.filter(row => row && typeof row === 'object') : [];
  for (const gap of sourceGaps) {
    const date = String(gap.effective_date || '').trim();
    if (!date) continue;
    const rows = sourceGapsByDate.get(date) || []; rows.push(gap); sourceGapsByDate.set(date, rows);
  }
  indexDisplayNodes(data.presentation.display);
  interlinks = data.presentation.interlinks; indexInterlinks();
  indexInterlinkTargets(data.presentation.targets);
  surfaceOverlays = data.presentation.overlays; indexSurfaceOverlays();
  evidenceEvents = data.presentation.evidence; indexEvidenceEvents();
  metaInfo = { title: data.entry.title || data.title, lang: data.lang, jurisdiction: data.jurisdiction,
    coverageGranularity: expressionMetaValue(data.metaRows, 'coverage_granularity')
      || expressionMetaValue(data.metaRows, 'granularity') || 'chapter' };
  setStatutePickerValue(currentStatuteId);
  applyLocale(metaInfo.lang, metaInfo.jurisdiction);
  updateSourceExpressionToggle(); rebuildStatuteOptions();
}

async function loadStatute(statuteId, permalink) {
  const generation = ++loadRequestGeneration;
  invalidatePendingSelections();
  if (activeLoadController) activeLoadController.abort();
  closeExpressionCompare();
  const requestedStatuteId = String(statuteId || '').trim();
  let entry = captureManifestEntry(manifestEntryForId(requestedStatuteId));
  const requestedPermalink = permalink ? freezeDecodedValue(structuredClone(permalink)) : null;
  const descriptor = entry ? resourceDescriptor(entry) : null;
  // The family-root convenience may select a different logical segment after
  // reading the graph. Capture its already-normalized choices now as well;
  // later selection must not look back into a mutated catalog.
  const familySelections = entry && requestedStatuteId === entry.family_artifact_key
    ? new Map(manifest.filter(candidate => candidate.family_artifact_key === entry.family_artifact_key
      && candidate.schema === entry.schema).map(candidate => {
      const captured = candidate.statute_id === entry.statute_id ? entry : captureManifestEntry(candidate);
      return [captured.statute_id, captured];
    })) : null;
  // Detach the reusable resource before clearing its old session. The pending
  // attempt is its sole owner until successful synchronous publication.
  let candidateDb = entry && isFamilyGraphSchema(entry.schema) && activeFamilyGraph
    && currentArtifactKey === descriptor ? db : null;
  const previousDb = db;
  const previousOrigin = dataOriginInfo;
  clearLoadedStatute();
  if (previousDb && previousDb !== candidateDb) previousDb.close();
  const controller = new AbortController();
  activeLoadController = controller; // before the first await, including SQL initialization
  const app = document.getElementById('app');
  app.innerHTML = loadProgressHtml(tr('loadingStatute'), 2, '', true);
  const current = () => isCurrentLoadRequest(generation) && !controller.signal.aborted;
  try {
    if (!entry) throw new Error(tr('notInManifest'));
    if (entry.availability === 'unavailable') throw manifestDiagnostic('artifact_unavailable', entry.unavailable_reason || 'unavailable');
    let origin = previousOrigin;
    if (!candidateDb) {
      setLoadProgress(8, tr('loadingSql'), '', true);
      const SQL = await initSqlJs({ locateFile: f => `https://cdnjs.cloudflare.com/ajax/libs/sql.js/1.13.0/${f}` });
      if (!current()) return;
      setLoadProgress(18, tr('loadingDb'), entry.db, true);
      const headers = {};
      if (entry.api_release_id) headers['X-LawVM-Release-Id'] = entry.api_release_id;
      const buf = await fetchArrayBufferWithProgress(entry.db, (loaded, total) => {
        if (current()) setLoadProgress(total ? 18 + loaded / total * 58 : 18,
          tr('loadingDb'), total ? `${formatLoadBytes(loaded)} / ${formatLoadBytes(total)}` : formatLoadBytes(loaded), !total);
      }, { headers, expectedSize: entry.artifact_size_bytes, signal: controller.signal });
      if (!current()) return;
      const verdict = await pinnedArtifactVerdict(buf, entry);
      if (!current()) return;
      origin = originForOpenedArtifact(entry, verdict);
      candidateDb = new SQL.Database(new Uint8Array(buf));
    }
    const graph = isFamilyGraphSchema(entry.schema) ? loadFamilyGraphDescriptor(entry, candidateDb) : null;
    let selectedPermalink = requestedPermalink;
    if (graph) {
      const segment = graph.bySegmentId.get(entry.family_segment_id);
      if (!segment || segment.statute_id !== entry.statute_id) {
        throw manifestDiagnostic('family_graph_segment_activation_invalid', entry.family_segment_id, entry.statute_id);
      }
      if (!requestedPermalink && requestedStatuteId === entry.family_artifact_key) {
        const points = graph.timelinePoints.filter(point => !['major', 'boundary'].includes(point.kind));
        const desired = [...points].reverse().find(point => !point.date || point.date <= localTodayIso()) || points[0];
        if (desired) {
          const target = familySelections.get(desired.statute_id);
          if (!target) throw manifestDiagnostic('family_graph_point_manifest_segment_missing', desired.point_id);
          if (target.availability === 'unavailable'
              || resourceDescriptor(target) !== descriptor || target.schema !== entry.schema
              || target.family_artifact_key !== entry.family_artifact_key
              || target.family_segment_id !== desired.segment_id
              || target.statute_id !== desired.statute_id) {
            throw manifestDiagnostic('family_graph_point_resource_mismatch', desired.point_id);
          }
          entry = target;
          selectedPermalink = { statute: entry.statute_id, mode: 'law', familyPoint: desired.point_id,
            date: desired.local_checkpoint_date || null };
        }
      }
    }
    setLoadProgress(88, tr('indexingDb'), '', false);
    const data = readExpressionDataset(candidateDb, entry, true);
    const pl = selectedPermalink && canonicalManifestStatuteId(selectedPermalink.statute) === entry.statute_id
      ? { ...selectedPermalink, statute: entry.statute_id } : null;
    const point = pl && pl.familyPoint && graph
      ? graph.timelinePoints.find(row => row.point_id === pl.familyPoint && row.segment_id === data.segmentId) : null;
    if (pl && pl.familyPoint && !point) throw manifestDiagnostic('family_graph_permalink_point_invalid', pl.familyPoint);
    const originPoint = point && ['origin', 'initial_state'].includes(point.kind) ? point : null;
    const idx = dateIndexForDataset(data, pl && (pl.date || (point && point.local_checkpoint_date)));
    const frame = await prepareDateFrame(data, idx, originPoint);
    if (!current()) return;
    publishLoadedStatute(data, graph, origin, descriptor);
    candidateDb = null; // resource custody transferred to this published generation
    renderShell();
    if (originPoint) {
      await selectFamilyOrigin(originPoint, { loadGeneration: generation, frame });
    } else {
      await selectDate(idx, { loadGeneration: generation, frame, skipRender: !!pl });
    }
    if (!current()) return;
    if (pl) await applyPermalink(pl, generation, frame);
  } catch (error) {
    if (!current()) return;
    const failedDb = db;
    clearLoadedStatute();
    if (failedDb) failedDb.close();
    curVerificationStatus = 'fail';
    app.innerHTML = `<p class="error-box">${escHtml(tr('loadFail'))}: ${escHtml(error.message)}</p>`;
    console.error(error);
  } finally {
    if (candidateDb) candidateDb.close();
    if (isCurrentLoadRequest(generation)) activeLoadController = null;
  }
}

// =====================================================================
// Shell: sticky topbar (modes + § jump + verify) + time-axis scrubber
// =====================================================================
function renderShell() {
  const app = document.getElementById('app');
  const dateOptions = activeFamilyGraph
    ? selectableFamilyGraphPoints().map(p => `<option value="${escAttr(p.point_id)}">`
      + `${escHtml(`${familyPointLabel(p)} · ${p.statute_id}`)}</option>`).join('')
    : changeDates.map((d, i) => `<option value="${i}">${escHtml(d)}</option>`).join('');
  app.innerHTML = `
    <div class="topbar" id="topbar">
      <div class="topbar-row">
        <div class="mode-bar">
          <button class="mode-btn" data-mode="law">${escHtml(tr('modeLaw'))}</button>
          <button class="mode-btn" data-mode="amendments">${escHtml(tr('modeAmendments'))}</button>
          <button class="mode-btn" data-mode="search">${escHtml(tr('modeSearch'))}</button>
          <button class="mode-btn" data-mode="compare">${escHtml(tr('modeCompare'))}</button>
          ${expressionCompareButtonHtml()}
          ${familyModeButtonsHtml()}
        </div>
        <input type="search" id="sec-jump" class="sec-jump" placeholder="${escAttr(tr('secJumpPlaceholder'))}" autocomplete="off" title="${escAttr(tr('secJumpPlaceholder'))}">
        ${dataOriginHtml()}
        <div id="verify-slot"><span class="verify-badge verify-pending">${escHtml(tr('verifyPending'))}</span></div>
      </div>
      ${familyRailHtml()}
      <div class="scrubber" id="scrubber">
        <div class="scrubber-row">
          <div class="law"><span class="date" id="sel-date">—</span>
            <span class="validity" id="validity"></span></div>
          <div class="date-nav">
            <button id="prev-date">${escHtml(tr('prevDate'))}</button>
            <button id="next-date">${escHtml(tr('nextDate'))}</button>
            <select id="date-jump">${dateOptions}</select>
          </div>
          <span class="date-meta" id="date-meta"></span>
          <button id="focus-changes-toggle" class="focus-toggle" type="button" aria-pressed="${focusChangesOnly ? 'true' : 'false'}">${escHtml(tr('focusChanged'))}</button>
        </div>
        <div class="timeaxis" id="timeaxis" title=""
          style="position:relative;height:2.35rem;min-height:2.35rem;overflow:hidden;contain:layout;isolation:isolate">${timeAxisInnerHtml()}</div>
      </div>
      ${overlayLayerBarHtml()}
    </div>
    <p class="mode-hint" id="mode-hint"></p>
    <div class="internal-backbar" id="internal-backbar" hidden>
      <button type="button" class="internal-back-btn" id="internal-back-btn">
        <span class="internal-back-arrow" aria-hidden="true">←</span>
        <span id="internal-back-lbl"></span>
      </button>
      <span class="internal-back-meta" id="internal-back-meta"></span>
      <button type="button" class="internal-back-dismiss" id="internal-back-dismiss" title="${escAttr(tr('internalBackDismiss'))}">×</button>
    </div>
    <div class="view" id="view"></div>`;

  for (const b of app.querySelectorAll('.mode-btn')) {
    b.addEventListener('click', () => setMode(b.dataset.mode));
  }
  const stepDate = delta => {
    if (!activeFamilyGraph) {
      selectDate(Math.max(0, Math.min(changeDates.length - 1, curDateIdx + delta)));
      return;
    }
    const points = selectableFamilyGraphPoints();
    if (!points.length) return;
    const transitionTarget = selectedFamilyTransitionId
      ? familyTransitionArrowTarget(delta)
      : null;
    const currentIndex = points.findIndex(p => p.point_id === activeFamilyPointId);
    const current = currentIndex < 0 ? (delta > 0 ? -1 : points.length) : currentIndex;
    const nextPoint = transitionTarget
      || points[Math.max(0, Math.min(points.length - 1, current + delta))];
    activateFamilyGraphPoint(nextPoint,
      selectedFamilyTransitionId
        ? { skipTransition: true } : undefined);
  };
  document.getElementById('prev-date').addEventListener('click', () => stepDate(-1));
  document.getElementById('next-date').addEventListener('click', () => stepDate(1));
  document.getElementById('date-jump').addEventListener('change', (e) => {
    if (!activeFamilyGraph) { selectDate(parseInt(e.target.value, 10)); return; }
    const point = selectableFamilyGraphPoints().find(p => p.point_id === e.target.value);
    // The explicit point selector is already a state choice; transition-band
    // clicks are the affordance that opens the dossier first.
    activateFamilyGraphPoint(point, { skipTransition: true });
  });
  document.getElementById('focus-changes-toggle').addEventListener('click', toggleFocusChangesOnly);
  wireOverlayLayerBar();
  wireFamilyRail();
  wireTimeAxis();
  wireSecJump();
  wireInternalBackBar();

  setMode('law', /*skipRender*/ true);
}

function dataOriginHtml() {
  if (dataOriginInfo.kind === 'api-unverified') {
    const hash = String(dataOriginInfo.artifactSha256 || '');
    const tip = hash ? `SHA-256 ${hash}` : '';
    const label = hash ? hash.slice(0, 12) : 'unverified';
    return `<span class="data-origin data-origin-api data-origin-unverified" title="${escAttr(tip)}">`
      + `${escHtml(label)}</span>`;
  }
  if (dataOriginInfo.kind !== 'api') return '';
  const release = dataOriginInfo.releaseId || tr('apiReleaseUnknown');
  const hash = dataOriginInfo.artifactSha256 || '';
  const tip = tr('apiArtifactTip', release, dataOriginInfo.exportId || '—', hash || '—');
  return `<span class="data-origin data-origin-api" title="${escAttr(tip)}">`
    + `${escHtml(tr('apiArtifact', release))}</span>`;
}

function acceptedFamilyBoundaries(family) {
  return family ? family.boundaries.filter(b => b.relation_status === 'accepted') : [];
}

function familyModeButtonsHtml() {
  if (!currentFamily) return '';
  const boundaries = acceptedFamilyBoundaries(currentFamily);
  if (!boundaries.length) return '';
  // Cross-work correspondence candidates are an internal evidence projection,
  // not a user-facing reading mode.  Keep the witnessed transition dossier as
  // the only family-specific action in the shell.
  return `<button class="mode-btn family-mode-btn" data-mode="transition">${escHtml(tr('modeTransition'))}</button>`;
}

function familyRailHtml() {
  // A family graph already has one chronological scrubber.  A second row of
  // segment buttons duplicated that axis and made the transition look like a
  // separate timeline, so graph families deliberately render no rail here.
  if (activeFamilyGraph) return '';
  if (!currentFamily || currentFamily.segments.length < 2) return '';
  const accepted = acceptedFamilyBoundaries(currentFamily);
  let html = `<div class="family-rail" id="family-rail">`
    + `<span class="family-rail-label">${escHtml(tr('familyMajorVersions'))}</span>`
    + `<div class="family-segments" role="list">`;
  currentFamily.segments.forEach((segment, i) => {
    const segmentId = canonicalManifestStatuteId(segment.statute_id) || segment.statute_id;
    const current = segmentId === currentStatuteId;
    const incoming = accepted.find(b =>
      (canonicalManifestStatuteId(b.successor_id) || b.successor_id) === segmentId);
    if (i > 0) {
      const acceptedMarker = Boolean(incoming);
      const markerTitle = acceptedMarker
        ? tr('familyMajorBoundaryTip', incoming.effective_from, incoming.witness_id)
        : tr('familyRelationshipUnproven');
      html += `<span class="family-boundary${acceptedMarker ? ' accepted' : ' unproven'}"`
        + ` title="${escAttr(markerTitle)}" aria-label="${escAttr(markerTitle)}">`
        + `${acceptedMarker ? '◆' : '◇'}</span>`;
    }
    const entry = manifestEntryForId(segment.statute_id);
    const title = segment.title || (entry && entry.title) || segment.statute_id;
    html += `<button type="button" class="family-segment${current ? ' current' : ''}"`
      + ` data-family-statute="${escAttr(segment.statute_id)}" role="listitem"`
      + ` aria-current="${current ? 'true' : 'false'}"`
      + `${entry ? '' : ' disabled'}`
      + ` title="${escAttr(title)}">`
      + `<span>${escHtml(segment.statute_id)}</span>`
      + `${segment.effective_from ? `<small>${escHtml(segment.effective_from)}</small>` : ''}`
      + `</button>`;
  });
  html += `</div></div>`;
  if (currentFamily.diagnostics.length) {
    html += `<div class="family-residual">${escHtml(tr('familyDescriptorResidual'))}: `
      + `${escHtml(currentFamily.diagnostics.join(', '))}</div>`;
  }
  return html;
}

function selectableFamilyGraphPoints() {
  return activeFamilyGraph
    ? familyGraphTimelinePoints.filter(p => !['major', 'boundary'].includes(p.kind))
    : [];
}

function familyTransitionArrowTarget(delta) {
  if (!activeFamilyGraph || !selectedFamilyTransitionId) return null;
  const all = familyGraphTimelinePoints.slice().sort((a, b) => a.axis_ordinal - b.axis_ordinal);
  const boundaryPoint = all.find(point => point.boundary_id === selectedFamilyTransitionId);
  if (!boundaryPoint) return null;
  const points = selectableFamilyGraphPoints();
  if (delta > 0) {
    // Right from a dossier opens the successor's boundary/origin point.  The
    // caller supplies skipTransition so this is a real state, not another
    // visit to the dossier.
    return points.find(point => point.point_id === boundaryPoint.point_id)
      || points.find(point => point.axis_ordinal > boundaryPoint.axis_ordinal)
      || null;
  }
  // Left returns to the last selectable predecessor state.  Never choose a
  // same-boundary successor checkpoint: the dossier is the seam between acts.
  return points.filter(point => point.axis_ordinal < boundaryPoint.axis_ordinal).pop() || null;
}

// An undated baseline is a real, selectable state but it is not safe to
// invent an enactment date for it. Give it an explicit relative label using
// the first hash-checked dated checkpoint in the same segment.
function familyPointLabel(point) {
  if (!point) return tr('originalAct');
  const date = point.date || point.local_checkpoint_date;
  if (date) return date;
  if (!activeFamilyGraph || !point.segment_id) return tr('originalAct');
  const firstDated = familyGraphTimelinePoints
    .filter(candidate => candidate.segment_id === point.segment_id
      && (candidate.date || candidate.local_checkpoint_date))
    .sort((a, b) => a.axis_ordinal - b.axis_ordinal)[0];
  const firstDate = firstDated && (firstDated.date || firstDated.local_checkpoint_date);
  return firstDate
    ? `${tr('originalAct')} · ${tr('familyOriginBefore', firstDate)}`
    : tr('originalAct');
}

function familyPointAxisPercentages(points) {
  const ordered = points.slice().sort((a, b) => a.axis_ordinal - b.axis_ordinal);
  const valid = ordered.map(point => Date.parse(point.date)).filter(Number.isFinite);
  if (!valid.length) {
    return new Map(ordered.map((point, idx) => [
      point.point_id, 4 + (idx / Math.max(1, ordered.length - 1)) * 92,
    ]));
  }
  const t0 = Math.min(...valid), t1 = Math.max(...valid);
  const span = t1 > t0 ? t1 - t0 : 0;
  const left = 4, right = 96;
  const byStamp = new Map();
  const undated = [];
  for (const point of ordered) {
    const stamp = Date.parse(point.date);
    if (Number.isFinite(stamp)) {
      const key = String(stamp);
      if (!byStamp.has(key)) byStamp.set(key, []);
      byStamp.get(key).push(point);
    } else {
      undated.push(point);
    }
  }
  const result = new Map();
  for (const [key, group] of byStamp) {
    const stamp = Number(key);
    const base = span ? left + ((stamp - t0) / span) * (right - left) : 50;
    // Same-day origin/checkpoint states are distinct only when their hash-checked
    // hashes differ. Keep their explicit axis order visible without allowing a
    // dense cluster to cover the labels or cursor.
    const spread = group.length > 1 ? Math.min(1.8, 8 / Math.max(1, group.length - 1)) : 0;
    group.forEach((point, idx) => {
      const offset = spread * (idx - (group.length - 1) / 2);
      result.set(point.point_id, Math.max(0, Math.min(100, base + offset)));
    });
  }
  // An undated first origin is a real semantic point, but it has no source
  // calendar coordinate. Reserve a small left gutter rather than stacking it
  // on the earliest dated checkpoint at 0%.
  undated.forEach((point, idx) => {
    const offset = undated.length > 1 ? (idx / (undated.length - 1)) * 1.5 : 0;
    result.set(point.point_id, 1 + offset);
  });
  return result;
}

function familyTransitionDossierHtml(boundary) {
  const effects = Array.isArray(boundary.effects) ? boundary.effects : [];
  const evidence = Array.isArray(boundary.effect_evidence) ? boundary.effect_evidence : [];
  const rows = boundary.comparison && Array.isArray(boundary.comparison.rows)
    ? boundary.comparison.rows : [];
  const count = status => rows.filter(row => familyComparisonStatus(row, boundary) === status).length;
  const account = ['mapped_equal', 'mapped_equal_text', 'mapped_different', 'same_content',
    'same_text', 'same_address_different', 'candidate', 'ambiguous',
    'unmapped_predecessor', 'unmapped_successor']
    .map(status => [status, count(status)]).filter(item => item[1]);
  let html = `<section class="family-transition-dossier" aria-labelledby="family-transition-title">`
    + `<header><span class="family-transition-kicker">${escHtml(tr('familyTransitionKicker'))}</span>`
    + `<h2 id="family-transition-title">${escHtml(tr('familyTransitionTitle', boundary.effective_from))}</h2>`
    + `<p>${escHtml(boundary.predecessor_id)} <b aria-hidden="true">→</b> ${escHtml(boundary.successor_id)}</p></header>`
    + `<p class="family-transition-note">${escHtml(tr('familyTransitionNote'))}</p>`;
  if (boundary.witness_text) {
    html += `<div class="family-transition-witness"><strong>${escHtml(tr('familyWitness'))}</strong>`
      + `<p>${escHtml(boundary.witness_text)}</p>`
      + `<small>${escHtml(boundary.rule_id || '')} · ${escHtml(boundary.witness_id || '')}</small></div>`;
  }
  if (effects.length) {
    html += `<section class="family-transition-effects"><h3>${escHtml(tr('familyBoundaryEffects'))}</h3><ul>`
      + effects.map(effect => `<li>${escHtml(tr('familyEffect_' + effect) || effect)}`
        + `</li>`).join('') + `</ul>`;
    if (evidence.length) {
      html += `<details><summary>${escHtml(tr('familyTransitionEvidence', evidence.length))}</summary><ul>`
        + evidence.map(item => `<li><strong>${escHtml(item.effect || '')}</strong> · `
          + `${escHtml(item.witness_id || '')} · ${escHtml(item.scope || '')}</li>`).join('')
        + `</ul></details>`;
    }
    html += `</section>`;
  }
  if (account.length) {
    html += `<section class="family-transition-account"><h3>${escHtml(tr('familyBoundarySummary'))}</h3>`
      + `<div class="family-comparison-summary">`
      + account.map(([status, amount]) => `<span><b>${amount}</b> ${escHtml(familyRowLabel(status))}</span>`).join('')
      + `</div></section>`;
  }
  html += `<button type="button" class="family-transition-open" id="family-transition-open">`
    + `${escHtml(tr('familyOpenSuccessor'))}</button></section>`;
  return html;
}

function showFamilyTransition(boundaryId, point) {
  if (!activeFamilyGraph || !currentFamily || !boundaryId) return;
  const boundary = currentFamily.boundaries.find(item => item.boundary_id === boundaryId);
  if (!boundary) throw manifestDiagnostic('family_graph_transition_missing', boundaryId);
  selectedFamilyTransitionId = boundaryId;
  familyOriginPoint = null;
  if (point && point.boundary_id === boundaryId) {
    activeFamilyPointId = point.point_id;
    const selDateEl = document.getElementById('sel-date');
    if (selDateEl) selDateEl.textContent = familyPointLabel(point);
    const validity = document.getElementById('validity');
    if (validity) validity.textContent = tr('familyTransitionSelected');
    const meta = document.getElementById('date-meta');
    if (meta) meta.textContent = `${boundary.predecessor_id} → ${boundary.successor_id}`;
  }
  setMode('transition');
}

function familyBoundaryForMode() {
  if (!currentFamily) return null;
  if (selectedFamilyTransitionId) {
    const selected = currentFamily.boundaries.find(
      boundary => boundary.boundary_id === selectedFamilyTransitionId
    );
    if (selected) return selected;
  }
  const originBoundary = selectedFamilyBoundary();
  if (originBoundary) return originBoundary;
  return acceptedFamilyBoundaries(currentFamily).find(boundary => {
    const predecessor = canonicalManifestStatuteId(boundary.predecessor_id) || boundary.predecessor_id;
    const successor = canonicalManifestStatuteId(boundary.successor_id) || boundary.successor_id;
    return predecessor === currentStatuteId || successor === currentStatuteId;
  }) || null;
}

function renderFamilyTransitionMode() {
  const boundary = familyBoundaryForMode();
  const view = document.getElementById('view');
  if (!view) return;
  if (!boundary) {
    view.innerHTML = `<p class="muted-empty">${escHtml(tr('familyRelationshipUnproven'))}</p>`;
    return;
  }
  selectedFamilyTransitionId = boundary.boundary_id;
  view.innerHTML = familyTransitionDossierHtml(boundary);
  const open = document.getElementById('family-transition-open');
  if (open) open.addEventListener('click', async () => {
    const point = activeFamilyGraph
      ? familyGraphTimelinePoints.find(candidate => candidate.boundary_id === boundary.boundary_id)
      : null;
    if (point) {
      await activateFamilyGraphPoint(point, { skipTransition: true });
      return;
    }
    const successor = canonicalManifestStatuteId(boundary.successor_id) || boundary.successor_id;
    const targetId = preferredNavigationStatuteId(successor);
    if (manifestEntryForId(targetId)) await loadStatute(targetId);
  });
  updateAxisCursor();
}

function renderFamilyCorrespondenceMode() {
  const view = document.getElementById('view');
  if (!view) return;
  view.innerHTML = `<div class="family-mode-wrap panel">${familyBoundaryComparisonsHtml()}</div>`;
  wireFamilyComparisonLinks(view);
}

async function activateFamilyGraphPoint(point, options) {
  if (!activeFamilyGraph || !point) return;
  const pointStatuteId = canonicalManifestStatuteId(point.statute_id) || point.statute_id;
  const targetId = preferredNavigationStatuteId(pointStatuteId);
  if (point.boundary_id && !(options && options.skipTransition)) {
    showFamilyTransition(point.boundary_id, point);
    return;
  }
  // A dossier is a navigation stop, not a second legal-state mode.  When the
  // user opens either side with arrows, the normal law controls and renderer
  // must come back before hydration (especially when the segment is already
  // open in the shared family database).
  if (mode === 'transition' && options && options.skipTransition) setMode('law', true);
  selectedFamilyTransitionId = null;
  const permalink = {
    statute: targetId, mode: mode === 'expression-compare' ? 'expression-compare' : 'law', familyPoint: point.point_id,
    date: point.local_checkpoint_date || null, address: null, query: null,
    src: null, hashPrefix: null, d1: null, d2: null,
  };
  if (targetId !== currentStatuteId) {
    setStatutePickerValue(targetId);
    await loadStatute(targetId, permalink);
    return;
  }
  if (['origin', 'initial_state'].includes(point.kind)) {
    await selectFamilyOrigin(point);
    return;
  }
  const idx = changeDates.indexOf(point.local_checkpoint_date || point.date);
  if (idx < 0) throw manifestDiagnostic('family_graph_point_checkpoint_missing', point.point_id);
  await selectDate(idx);
}

function wireFamilyRail() {
  const rail = document.getElementById('family-rail');
  if (!rail) return;
  for (const btn of rail.querySelectorAll('[data-family-statute]')) {
    btn.addEventListener('click', async () => {
      const statuteId = btn.dataset.familyStatute;
      if (!statuteId) return;
      const canonicalId = canonicalManifestStatuteId(statuteId) || statuteId;
      const targetId = preferredNavigationStatuteId(canonicalId);
      if (targetId !== currentStatuteId) {
        setStatutePickerValue(targetId);
        await loadStatute(targetId);
      }
      const pointId = btn.dataset.familyPoint;
      const point = pointId && activeFamilyGraph
        ? familyGraphTimelinePoints.find(p => p.point_id === pointId) : null;
      if (point) {
        // A lane label is an explicit state choice.  A transition-band point
        // is not: it must stop on the witnessed dossier before the successor
        // origin can be opened, just like the main time axis and arrow keys.
        const explicitState = btn.classList.contains('family-graph-segment');
        const alreadySelectedTransition = point.boundary_id
          && point.boundary_id === selectedFamilyTransitionId;
        await activateFamilyGraphPoint(point, (explicitState || alreadySelectedTransition)
          ? { skipTransition: true } : undefined);
        return;
      }
      const date = btn.dataset.familyDate;
      const idx = date ? changeDates.indexOf(date) : -1;
      if (idx >= 0) await selectDate(idx);
    });
  }
}

// ---- overlay layer toggle bar (pills) ----
// Which layers are offered: `reference` always (the existing inline-citation
// layer), plus any richer kind that actually has rows in the loaded data.
function availableOverlayKinds() {
  const present = new Set(surfaceOverlays.map(r => String(r.kind || '')));
  return OVERLAY_LAYER_KINDS.filter(k => k === 'reference' || present.has(k));
}

function overlayLayerBarHtml() {
  const kinds = availableOverlayKinds();
  // Nothing beyond the always-present reference layer? Still show it so the
  // affordance is discoverable, but skip the bar entirely if there are no
  // interlinks AND no overlays at all (keeps clean corpora uncluttered).
  if (!interlinks.length && !surfaceOverlays.length) return '';
  let html = `<div class="overlay-bar" id="overlay-bar" role="group" aria-label="${escAttr(tr('overlayLayers'))}">`;
  html += `<span class="overlay-bar-lbl">${escHtml(tr('overlayLayers'))}</span>`;
  for (const k of kinds) {
    const on = enabledOverlayKinds.has(k);
    html += `<button type="button" class="overlay-pill ov-pill-${escAttr(k)}${on ? ' active' : ''}"`
      + ` data-overlay-kind="${escAttr(k)}" aria-pressed="${on ? 'true' : 'false'}"`
      + ` title="${escAttr(tr('overlayLayerTip_' + k) || tr('overlayLayer_' + k) || k)}">`
      + `${escHtml(tr('overlayLayer_' + k) || k)}</button>`;
  }
  html += `</div>`;
  return html;
}

function wireOverlayLayerBar() {
  const bar = document.getElementById('overlay-bar');
  if (!bar) return;
  for (const btn of bar.querySelectorAll('.overlay-pill')) {
    btn.addEventListener('click', () => toggleOverlayKind(btn.dataset.overlayKind));
  }
}

function toggleOverlayKind(kind) {
  if (!kind) return;
  if (enabledOverlayKinds.has(kind)) enabledOverlayKinds.delete(kind);
  else enabledOverlayKinds.add(kind);
  const btn = document.querySelector(`.overlay-pill[data-overlay-kind="${cssEsc(kind)}"]`);
  if (btn) {
    const on = enabledOverlayKinds.has(kind);
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  // Overlays render inside the law-view document text; re-render it.
  if (mode === 'law') renderLaw({ preserveScroll: true });
}

// ---- real time axis: ticks at change dates, proportional positions ----
function axisRange() {
  const t0 = Date.parse(changeDates[0]);
  const t1 = Date.parse(changeDates[changeDates.length - 1]);
  return { t0, t1: t1 > t0 ? t1 : t0 + 1 };
}

function transitionVolumeByDate() {
  const result = new Map();
  const textLength = node => {
    if (!node) return 0;
    let total = String(node.text || '').length;
    for (const child of (node.children || [])) total += textLength(child);
    return total;
  };
  for (const transition of transitions) {
    const date = String(transition.effective_date || '');
    if (!date) continue;
    let row = result.get(date);
    if (!row) {
      row = { transitions: 0, addresses: new Set() };
      result.set(date, row);
    }
    row.transitions += 1;
    if (transition.target_address) row.addresses.add(String(transition.target_address));
    const before = transition.pre_hash ? textLength(getBlob(transition.pre_hash)) : 0;
    const after = transition.post_hash ? textLength(getBlob(transition.post_hash)) : 0;
    row.chars = (row.chars || 0) + Math.abs(after - before);
  }
  return result;
}

function volumeGeometry(volume, maximum) {
  const count = Number(volume && (volume.units || volume.transitions)) || 0;
  // Amendment counts are heavy-tailed: a linear scale makes one large date
  // swallow the axis and a square-root scale still crowds the labels.  A
  // bounded log scale keeps bursts legible without letting ticks overrun the
  // surrounding scrubber controls.
  const ratio = maximum > 0
    ? Math.min(1, Math.log1p(count) / Math.log1p(maximum)) : 0;
  // The scrubber is deliberately a fixed 2.35rem high.  Use pixel geometry,
  // not percentage heights: percentage sizing of native button controls can
  // resolve against the sticky topbar in some browsers and makes one tick
  // cover the cursor/labels.  Bars rise from one shared baseline and remain
  // inside the reserved 5–30px band.
  const baseline = 30;
  const height = 4 + Math.round(18 * ratio);
  return { height, top: baseline - height };
}

function timeAxisInnerHtml() {
  if (activeFamilyGraph) {
    const points = familyGraphTimelinePoints.slice().sort((a, b) => a.axis_ordinal - b.axis_ordinal);
    if (!points.length) return '';
    const positions = familyPointAxisPercentages(points);
    const frac = point => positions.get(point.point_id) || 0;
    let html = `<div class="ta-line" style="position:absolute;left:0;right:0;top:50%;height:2px"></div>`;
    const volumes = points.map(point => Number(point.volume && (point.volume.units || point.volume.transitions)) || 0);
    const maximum = Math.max(0, ...volumes);
    for (const point of points) {
      const isMajor = Boolean(point.boundary_id) || ['major', 'boundary'].includes(point.kind);
      const geometry = volumeGeometry(point.volume, maximum);
      const dateLabel = familyPointLabel(point);
      const volumeTip = point.volume && point.volume.transitions
        ? ` — ${tr('changeVolumeTip', dateLabel, point.volume.transitions, point.volume.units, point.volume.chars)}`
        : '';
      if (isMajor) {
        const boundary = currentFamily.boundaries.find(b => b.boundary_id === point.boundary_id);
        const tip = boundary
          ? tr('familyMajorBoundaryTip', point.date, boundary.witness_id)
          : tr('familyMajorVersion');
        html += `<button type="button" class="ta-major family-graph-boundary" data-family-point="${escAttr(point.point_id)}"`
          + ` style="position:absolute;left:${frac(point)}%" title="${escAttr(tip)}"`
          + ` aria-label="${escAttr(tip)}">`
          + `<i aria-hidden="true">◆</i><span>${escHtml(tr('familyMajorVersion'))}</span></button>`;
      } else {
        html += `<button type="button" class="ta-tick family-graph-tick"`
          + ` data-family-point="${escAttr(point.point_id)}" data-volume="${escAttr(String(point.volume && point.volume.transitions || 0))}"`
          + ` style="position:absolute;left:${frac(point)}%;top:${geometry.top}px;height:${geometry.height}px"`
          + ` title="${escAttr(`${point.statute_id} — ${dateLabel}${volumeTip}`)}"`
          + ` aria-label="${escAttr(`${point.statute_id} — ${dateLabel}${volumeTip}`)}"></button>`;
      }
    }
    html += `<div class="ta-cursor" id="ta-cursor" style="position:absolute;left:0%"></div>`;
    return html;
  }
  if (!changeDates.length) return '';
  const { t0, t1 } = axisRange();
  const frac = (d) => ((Date.parse(d) - t0) / (t1 - t0)) * 100;
  const volumeByDate = transitionVolumeByDate();
  const maximumVolume = Math.max(
    0,
    ...changeDates.map(date => Number(volumeByDate.get(date)?.transitions || 0)),
  );
  let html = '<div class="ta-line" style="position:absolute;left:0;right:0;top:50%;height:2px"></div>';
  // year gridlines/labels every ~5 years
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(t1).getUTCFullYear();
  const span = Math.max(1, y1 - y0);
  const step = span > 30 ? 10 : span > 12 ? 5 : span > 5 ? 2 : 1;
  for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) {
    const f = ((Date.UTC(y, 0, 1) - t0) / (t1 - t0)) * 100;
    if (f < 0 || f > 100) continue;
    html += `<div class="ta-year" style="left:${f}%"><span>${y}</span></div>`;
  }
  for (let i = 0; i < changeDates.length; i++) {
    const date = changeDates[i];
    const volume = volumeByDate.get(date);
    const geometry = volumeGeometry(volume, maximumVolume);
    const transitionsOnDate = Number(volume?.transitions || 0);
    const unitsOnDate = volume ? volume.addresses.size : 0;
    const title = tr('changeVolumeTip', date, transitionsOnDate, unitsOnDate, volume?.chars || 0);
    html += `<div class="ta-tick" data-idx="${i}" data-volume="${transitionsOnDate}"`
      + ` style="position:absolute;left:${frac(date)}%;top:${geometry.top}px;height:${geometry.height}px" title="${escAttr(title)}"`
      + ` aria-label="${escAttr(title)}"></div>`;
  }
  // A legislative transition is distinct from an amendment tick. It is drawn only
  // when an explicit, witnessed successor edge says this statute begins a new
  // segment; candidate/ambiguous relationships stay in the comparison panel.
  for (const boundary of acceptedFamilyBoundaries(currentFamily)) {
    if ((canonicalManifestStatuteId(boundary.successor_id) || boundary.successor_id) !== currentStatuteId) continue;
    const ts = Date.parse(boundary.effective_from);
    if (!Number.isFinite(ts)) continue;
    // The successor baseline often predates its first amendment checkpoint.
    // Pin that incoming transition to the local axis edge; the full family
    // axis above retains its actual temporal position.
    const left = Math.max(0, Math.min(100, ((ts - t0) / (t1 - t0)) * 100));
    const tip = tr('familyMajorBoundaryTip', boundary.effective_from, boundary.witness_id);
    html += `<div class="ta-major" style="left:${left}%" title="${escAttr(tip)}">`
      + `<span>${escHtml(tr('familyMajorVersion'))}</span></div>`;
  }
  html += `<div class="ta-cursor" id="ta-cursor" style="position:absolute;left:0%"></div>`;
  return html;
}

function updateAxisCursor() {
  const cur = document.getElementById('ta-cursor');
  if (!cur) return;
  if (activeFamilyGraph) {
    const points = familyGraphTimelinePoints.slice().sort((a, b) => a.axis_ordinal - b.axis_ordinal);
    const positions = familyPointAxisPercentages(points);
    const point = selectedFamilyTransitionId
      ? points.find(candidate => candidate.boundary_id === selectedFamilyTransitionId)
      : points.find(candidate => candidate.point_id === activeFamilyPointId);
    cur.classList.toggle('at-family-boundary', Boolean(point && point.boundary_id));
    if (point && positions.has(point.point_id)) cur.style.left = `${positions.get(point.point_id)}%`;
    return;
  }
  cur.classList.remove('at-family-boundary');
  if (curDateIdx < 0) return;
  const { t0, t1 } = axisRange();
  cur.style.left = `${((Date.parse(changeDates[curDateIdx]) - t0) / (t1 - t0)) * 100}%`;
}

function wireTimeAxis() {
  const axis = document.getElementById('timeaxis');
  if (!axis) return;
  if (activeFamilyGraph) {
    axis.addEventListener('click', e => {
      const tick = e.target.closest('[data-family-point]');
      if (tick) {
        const point = familyGraphTimelinePoints.find(p => p.point_id === tick.dataset.familyPoint);
        activateFamilyGraphPoint(point, point && point.boundary_id === selectedFamilyTransitionId
          ? { skipTransition: true } : undefined);
        return;
      }
      const r = axis.getBoundingClientRect();
      const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
      const points = selectableFamilyGraphPoints();
      if (!points.length) return;
      const all = familyGraphTimelinePoints.slice().sort((a, b) => a.axis_ordinal - b.axis_ordinal);
      const positions = familyPointAxisPercentages(all);
      points.sort((a, b) => Math.abs((positions.get(a.point_id) || 0) / 100 - f)
        - Math.abs((positions.get(b.point_id) || 0) / 100 - f));
      activateFamilyGraphPoint(points[0]);
    });
    return;
  }
  let seekPending = false;
  const seek = (e) => {
    const r = axis.getBoundingClientRect();
    const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    const { t0, t1 } = axisRange();
    const target = t0 + f * (t1 - t0);
    let best = 0, bestD = Infinity;
    for (let i = 0; i < changeDates.length; i++) {
      const d = Math.abs(Date.parse(changeDates[i]) - target);
      if (d < bestD) { bestD = d; best = i; }
    }
    if (best !== curDateIdx && !seekPending) {
      seekPending = true;
      selectDate(best).finally(() => { seekPending = false; });
    }
  };
  axis.addEventListener('pointerdown', (e) => {
    axis.setPointerCapture(e.pointerId);
    seek(e);
    const move = (ev) => seek(ev);
    const up = () => {
      axis.removeEventListener('pointermove', move);
      axis.removeEventListener('pointerup', up);
      axis.removeEventListener('pointercancel', up);
    };
    axis.addEventListener('pointermove', move);
    axis.addEventListener('pointerup', up);
    axis.addEventListener('pointercancel', up);
  });
}

// ---- § quick jump (topbar) ----
function wireSecJump() {
  const inp = document.getElementById('sec-jump');
  if (!inp) return;
  inp.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    const raw = inp.value.trim().toLowerCase().replace(/[§.\s]/g, '');
    if (!raw) return;
    if (mode !== 'law') setMode('law');
    const el = document.querySelector(`#doc .node[data-addr$="section:${cssEsc(raw)}"]`)
      || document.querySelector(`#doc [data-addr$="section:${cssEsc(raw)}"]`);
    if (el) { jumpToAddr(el.dataset.addr); inp.select(); return; }
    // Not in force on the selected date (e.g. repealed, or not yet enacted).
    // The history knows it — time-travel to the last date it existed.
    const suffix = `section:${raw}`;
    const known = [...changeIndex().keys()].find(a => a.endsWith(suffix) || a.includes(suffix + '/'));
    if (known) {
      const target = known.slice(0, known.indexOf(suffix) + suffix.length);
      const folds = allFolds();
      for (let i = changeDates.length - 1; i >= 0; i--) {
        if (nodeAtAddress(folds[changeDates[i]].live, target)) {
          const selected = selectDate(i);
          const attempt = currentSelectionAttempt();
          selected.then(() => scheduleSelectionContinuation(attempt, () => {
            if (mode === 'law') jumpToAddr(target);
          }, 60));
          inp.select();
          return;
        }
      }
    }
    inp.classList.add('nf');
    setTimeout(() => inp.classList.remove('nf'), 700);
  });
}

function setMode(m, skipRender) {
  // Keep old correspondence permalinks loadable, but retire the candidate
  // browser from the public UI. Candidate rows remain evidence data for
  // future tooling; the viewer exposes only the witnessed transition dossier.
  if (m === 'correspondence') m = 'transition';
  const familyModes = ['transition'];
  if (familyModes.includes(m) && !currentFamily) m = 'law';
  if (m === 'expression-compare' && !pairedExpressionEntry(manifestEntryForId(currentStatuteId))) m = 'law';
  if (mode === 'expression-compare' && m !== 'expression-compare') closeExpressionCompare();
  mode = m;
  for (const b of document.querySelectorAll('.mode-btn')) {
    b.classList.toggle('active', b.dataset.mode === m);
  }
  const scrubber = document.getElementById('scrubber');
  const hint = document.getElementById('mode-hint');
  scrubber.style.display = (m === 'law' || m === 'expression-compare' || m === 'transition') ? '' : 'none';
  const hints = {
    law: 'hintLaw', amendments: 'hintAmendments', search: 'hintSearch', compare: 'hintCompare',
    'expression-compare': 'hintExpressionCompare',
    transition: 'hintTransition',
  };
  if (hint) hint.textContent = tr(hints[m] || 'hintLaw');
  if (!skipRender) {
    if (m === 'law') renderLaw();
    else if (m === 'amendments') renderAmendments();
    else if (m === 'search') renderSearch();
    else if (m === 'compare') renderCompare();
    else if (m === 'expression-compare') renderExpressionCompare();
    else if (m === 'transition') renderFamilyTransitionMode();
    else renderFamilyCorrespondenceMode();
  }
  updateInternalBackBar();
  if (!suppressHashUpdate) updateHash();
}

// =====================================================================
// Date selection (Oikeustila)
// =====================================================================
function validityInterval(idx) {
  const start = changeDates[idx];
  const next = changeDates[idx + 1];
  if (activeFamilyGraph) {
    const point = familyGraphTimelinePoints.find(p =>
      p.segment_id === activeFamilySegmentId
      && p.local_checkpoint_date === start
      && p.point_id === activeFamilyPointId
    ) || familyGraphTimelinePoints.find(p =>
      p.segment_id === activeFamilySegmentId
      && p.local_checkpoint_date === start
    );
    if (point) return familyPointValidityInterval(point);
  }
  return { start, end: next ? previousIsoDate(next) : null };
}

function familyPointValidityInterval(point) {
  if (!activeFamilyGraph || !point || !point.date) return { start: null, end: null };
  const sameDayNext = familyGraphTimelinePoints
    .filter(candidate => candidate.segment_id === point.segment_id
      && candidate.axis_ordinal > point.axis_ordinal
      && candidate.date === point.date)
    .sort((a, b) => a.axis_ordinal - b.axis_ordinal)[0] || null;
  if (sameDayNext && ['origin', 'initial_state'].includes(point.kind)) {
    // Origin and a distinct commencement-day checkpoint are ordered in the
    // axis, but the source gives no intra-day interval. Do not let the origin
    // claim governance through the next calendar date.
    return { start: point.date, end: point.date };
  }
  const laterLocal = familyGraphTimelinePoints
    .filter(candidate => candidate.segment_id === point.segment_id
      && candidate.date && candidate.axis_ordinal > point.axis_ordinal
      && candidate.date > point.date)
    .sort((a, b) => a.axis_ordinal - b.axis_ordinal)[0] || null;
  const closingBoundary = (activeFamilyGraph.boundaries || [])
    .filter(boundary => boundary.predecessor_id === point.statute_id
      && boundary.ends_predecessor_work
      && boundary.effective_from > point.date)
    .sort((a, b) => a.effective_from.localeCompare(b.effective_from))[0] || null;
  const exclusiveEnd = [laterLocal && laterLocal.date, closingBoundary && closingBoundary.effective_from]
    .filter(Boolean).sort()[0] || null;
  // ``exclusiveEnd`` is the next state/boundary.  The user-facing interval is
  // calendar-inclusive, so a predecessor ending on a successor's
  // commencement date is shown through the preceding day.
  return { start: point.date, end: exclusiveEnd ? previousIsoDate(exclusiveEnd) : null };
}

const CHECKPOINT_GAP_DIAGNOSTIC = 'viewer.expression_work_clock_checkpoint_gap.v1';

// Date and family-origin selections share one epoch inside a load. A work
// load retires that epoch at start. Completion rechecks the work id and load
// generation captured with the epoch: callers often omit loadGeneration, and
// a missing generation is not proof that this load is still current.
let selectionEpoch = 0;

function invalidatePendingSelections() {
  selectionEpoch += 1;
}

function captureWorkLoad() {
  return {
    statuteId: currentStatuteId,
    loadGeneration: loadRequestGeneration,
  };
}

function workLoadStillCurrent(captured) {
  return !!captured
    && captured.statuteId === currentStatuteId
    && captured.loadGeneration === loadRequestGeneration;
}

function currentSelectionAttempt() {
  return { epoch: selectionEpoch, ...captureWorkLoad() };
}

function captureSelectionAttempt() {
  selectionEpoch += 1;
  return currentSelectionAttempt();
}

function scheduleSelectionContinuation(attempt, callback, delay) {
  setTimeout(() => {
    if (selectionAttemptStillCurrent(attempt)) callback();
  }, delay);
}

function selectionAttemptStillCurrent(attempt) {
  return !!attempt
    && attempt.epoch === selectionEpoch
    && workLoadStillCurrent(attempt);
}

function sourceGapDetails(rows, date) {
  const items = Array.isArray(rows) ? rows : [];
  const checkpointGap = items.some(row => String(row.code || '').trim() === CHECKPOINT_GAP_DIAGNOSTIC);
  const detail = checkpointGap
    ? tr('sourceGapCheckpointTip', date)
    : tr('sourceGapTip');
  const sourceIds = [...new Set(items
    .map(row => String(row.source_id || '').trim())
    .filter(Boolean))];
  const diagnostics = [...new Set(items
    .map(row => String(row.code || '').trim())
    .filter(Boolean))];
  return [
    detail,
    sourceIds.length ? tr('sourceGapSources', sourceIds.join(', ')) : '',
    diagnostics.length ? tr('sourceGapDiagnostic', diagnostics.join(', ')) : '',
  ].filter(Boolean).join(' ');
}

function previousIsoDate(value) {
  const parsed = new Date(`${String(value)}T00:00:00Z`);
  if (!Number.isFinite(parsed.getTime())) return value;
  parsed.setUTCDate(parsed.getUTCDate() - 1);
  return parsed.toISOString().slice(0, 10);
}

async function selectDate(idx, opts) {
  if (opts && !isCurrentLoadRequest(opts.loadGeneration)) return;
  const selectionAttempt = captureSelectionAttempt();
  clearInternalJumpStack();
  familyOriginPoint = null;
  selectedFamilyTransitionId = null;
  curDateIdx = idx;
  const date = changeDates[idx];
  if (activeFamilyGraph) {
    const point = familyGraphTimelinePoints.find(p =>
      p.segment_id === activeFamilySegmentId
      && p.local_checkpoint_date === date
      && !['major', 'boundary'].includes(p.kind));
    activeFamilyPointId = point ? point.point_id : null;
  } else {
    activeFamilyPointId = null;
  }
  const selDateEl = document.getElementById('sel-date');
  if (selDateEl) selDateEl.textContent = date;
  const jump = document.getElementById('date-jump');
  if (jump) jump.value = activeFamilyGraph ? (activeFamilyPointId || '') : idx;
  updateAxisCursor();

  const vi = validityInterval(idx);
  const vEl = document.getElementById('validity');
  if (vEl) vEl.textContent = `${tr('inForce')} ${vi.start}–${vi.end || '—'}`;

  curVerificationStatus = 'pending';
  const pendingSlot = document.getElementById('verify-slot');
  if (pendingSlot) pendingSlot.innerHTML = `<span class="verify-badge verify-pending">${escHtml(tr('verifyPending'))}</span>`;
  const pendingView = document.getElementById('view');
  if (pendingView) pendingView.innerHTML = '';
  let frame;
  try {
    frame = opts && opts.frame ? opts.frame : await prepareDateFrame(activeDataset(), idx);
  } catch (error) {
    if (selectionAttemptStillCurrent(selectionAttempt)) showRequiredContentError(error, tr('foldFail'));
    return;
  }
  if (!selectionAttemptStillCurrent(selectionAttempt)) return;
  const { live, tombstoned, failures } = frame;
  curLive = live;
  curTombstoned = tombstoned;
  prevLive = frame.previous;
  changedAddrs = new Set();
  for (const [addr, h] of live) {
    if (prevLive.get(addr) !== h) changedAddrs.add(addr);
  }
  for (const addr of prevLive.keys()) {
    if (!live.has(addr)) changedAddrs.add(addr);
  }

  const cp = checkpointByDate[date];
  const sourceGapRows = sourceGapsByDate.get(date) || [];
  const got = frame.hash;
  if (!selectionAttemptStillCurrent(selectionAttempt)) return;
  curTreeHash = got;
  const slot = document.getElementById('verify-slot');
  const expected = cp ? cp.tree_hash : null;
  curVerificationStatus = sourceGapRows.length
    ? 'unavailable'
    : expected && got === expected && failures.length === 0 ? 'ok' : 'fail';
  if (slot) {
    if (sourceGapRows.length) {
      const detail = sourceGapDetails(sourceGapRows, date);
      slot.innerHTML = `<span class="verify-badge verify-unavailable" title="${escAttr(detail)}" aria-label="${escAttr(detail)}">`
        + `${escHtml(tr('sourceGap'))}</span>`;
    } else if (expected && got === expected && failures.length === 0) {
      slot.innerHTML = verifyBadgeHtml(got);
    } else {
      const reason = failures.length ? tr('verifyFailPre', failures.length) : tr('verifyFailHash');
      slot.innerHTML = `<span class="verify-badge verify-fail" title="${escAttr(reason)}">${escHtml(tr('verifyFail'))} — ${escHtml(reason)}</span>`
        + `<span class="verify-hash">${escHtml(got.slice(0, 12))}… vs ${escHtml((expected || '—').slice(0, 12))}…</span>`;
      console.warn('VERIFY FAIL', date, { got, expected, failures });
    }
  }

  const meta = document.getElementById('date-meta');
  const changedCount = changedAddrs.size;
  if (meta) {
    const firstDateIsOnlyBaseline = idx === 0 && (!initialStateAvailable || changedCount === 0);
    const changeText = sourceGapRows.length
      ? tr('sourceGapDate', sourceGapRows.length)
      : firstDateIsOnlyBaseline
      ? tr('originalAct')
      : changedCount > 0
        ? tr('changedToday', changedCount)
        : tr('checkpointNoVisibleChanges');
    meta.textContent = `${tr('topUnits', live.size)} · `
      + changeText
      + ` · ${tr('changeDayOf', idx + 1, changeDates.length)}`;
  }
  updateFocusChangesToggle();

  if (!(opts && opts.skipRender)) {
    if (mode === 'law') renderLaw({ preserveScroll: true });
    else if (mode === 'expression-compare') renderExpressionCompare();
  }
  if (!suppressHashUpdate) updateHash();
}

async function selectFamilyOrigin(point, opts) {
  if (opts && !isCurrentLoadRequest(opts.loadGeneration)) return;
  const selectionAttempt = captureSelectionAttempt();
  if (!activeFamilyGraph || !point || !['origin', 'initial_state'].includes(point.kind)) {
    throw manifestDiagnostic('family_graph_origin_point_invalid');
  }
  if (point.segment_id !== activeFamilySegmentId) {
    throw manifestDiagnostic('family_graph_origin_segment_mismatch', point.segment_id, activeFamilySegmentId);
  }
  if (!initialStateAvailable) throw manifestDiagnostic('family_graph_origin_state_missing', point.point_id);
  let frame;
  try {
    frame = opts && opts.frame ? opts.frame : await prepareDateFrame(activeDataset(), -1, point);
  } catch (error) {
    if (selectionAttemptStillCurrent(selectionAttempt)) showRequiredContentError(error);
    return;
  }
  if (!selectionAttemptStillCurrent(selectionAttempt)) return;
  clearInternalJumpStack();
  selectedFamilyTransitionId = null;
  familyOriginPoint = point;
  activeFamilyPointId = point.point_id;
  curDateIdx = -1;
  curLive = frame.live;
  curTombstoned = frame.tombstoned;
  prevLive = frame.previous;
  changedAddrs = new Set(curLive.keys());
  const got = frame.hash;
  if (!selectionAttemptStillCurrent(selectionAttempt)) return;
  curTreeHash = got;
  const expected = point.tree_hash || '';
  const countMatches = !Number.isFinite(point.active_node_count)
    || point.active_node_count === curLive.size;
  const slot = document.getElementById('verify-slot');
  curVerificationStatus = expected && got === expected && countMatches ? 'ok' : 'fail';
  if (slot) {
    if (expected && got === expected && countMatches) {
      slot.innerHTML = `<span class="verification-success">`
        + `<span class="verify-badge verify-ok" title="${escAttr(tr('familyOriginVerifyTip'))}">`
        + `${escHtml(tr('familyOriginVerifyOk'))}</span>`
        + `<span class="verify-hash">tree ${escHtml(got.slice(0, 12))}…</span></span>`;
    } else {
      const reason = !countMatches ? tr('familyOriginCountMismatch') : tr('verifyFailHash');
      slot.innerHTML = `<span class="verify-badge verify-fail">${escHtml(tr('verifyFail'))} — ${escHtml(reason)}</span>`;
    }
  }
  const label = familyPointLabel(point);
  const selDateEl = document.getElementById('sel-date');
  if (selDateEl) selDateEl.textContent = label;
  const jump = document.getElementById('date-jump');
  if (jump) jump.value = point.point_id;
  updateAxisCursor();
  const validity = document.getElementById('validity');
  const interval = familyPointValidityInterval(point);
  // An undated first baseline has no defensible enactment date.  Reuse the
  // compact point label (which names the first hash-checked checkpoint) instead
  // of presenting a long pseudo-validity interval or inventing a start date.
  if (validity) validity.textContent = interval.start
    ? `${tr('inForce')} ${interval.start}–${interval.end || '—'}`
    : familyPointLabel(point);
  const meta = document.getElementById('date-meta');
  if (meta) meta.textContent = `${tr('topUnits', curLive.size)} · ${tr('familyOriginAllAdded', changedAddrs.size)}`;
  updateFocusChangesToggle();
  if (mode === 'law') renderLaw({ preserveScroll: true });
  else if (mode === 'expression-compare') renderExpressionCompare();
  if (!suppressHashUpdate) updateHash();
}

function verifyBadgeHtml(treeHash) {
  const tip = tr('verifyTip');
  return `<span class="verification-success">`
    + `<span class="verify-badge verify-ok" title="${escAttr(tip)}">${escHtml(tr('verifyOk'))}</span>`
    + `<span class="verify-info" tabindex="0" role="button" aria-label="${escAttr(tr('verifyInfoAria'))}" title="${escAttr(tip)}">ⓘ</span>`
    + `<span class="verify-hash">tree ${escHtml(treeHash.slice(0, 12))}…</span></span>`;
}

// =====================================================================
// Node helpers (granularity-agnostic; addresses from labels, never position)
// =====================================================================
const ADDR_SEG = {
  part: 'part', chapter: 'chapter', section: 'section', subsection: 'subsection',
  paragraph: 'paragraph', subparagraph: 'subparagraph',
};
// Kinds rendered as collapsible outline rows (everything deeper is prose).
const ROW_KINDS = new Set(['part', 'chapter', 'section']);

function childByKind(node, kind) {
  return (node.children || []).find(c => c.kind === kind) || null;
}
function nodeNum(node) {
  const n = childByKind(node, 'num');
  return n && n.text ? n.text.trim() : '';
}
function nodeHeading(node) {
  const h = childByKind(node, 'heading');
  return h && h.text ? h.text.trim() : '';
}

// REAL address component for a structural node: derive from the node's own
// label/num. Never mint section:N (or any other kind:N) from sibling position.
// An empty label and num is not an address.
function addrComponent(node) {
  const lbl = node.label != null ? String(node.label).trim() : '';
  const num = nodeNum(node);
  const raw = lbl || num;
  if (!raw) return null;
  // Export labels are normally canonical, but a source-shaped marker such
  // as ``7kap`` can survive in a coarse/fallback blob.  Address identity is
  // still label-derived; this only removes printed structural vocabulary at
  // the presentation seam and never changes the engine's address/state.
  const cleaned = structuralNumberForUi(raw, '').replace(/\s+/g, '');
  return cleaned || null;
}

function kindLabel(node, ordinal) {
  return J.kindLabel(node.kind, nodeNum(node), (node.label || '').toString().trim(), ordinal);
}

function structChildren(node, addr) {
  const out = [];
  const counts = {};
  for (const c of (node.children || [])) {
    const seg = ADDR_SEG[c.kind];
    if (!seg) continue;
    counts[c.kind] = (counts[c.kind] || 0) + 1;
    const comp = addrComponent(c);
    // No parent address and no label: do not publish a root-level section:N.
    const childAddr = addr && comp ? `${addr}/${seg}:${comp}` : null;
    out.push({ child: c, ordinal: counts[c.kind], childAddr });
  }
  return out;
}

function inlineContent(node) {
  const out = [];
  for (const c of (node.children || [])) {
    if (ADDR_SEG[c.kind]) continue;
    if (c.kind === 'num' || c.kind === 'heading') continue;
    const txt = (c.text || '').trim();
    if (txt) out.push({ kind: c.kind, text: txt });
  }
  if (node.text && node.text.trim()) out.unshift({ kind: node.kind, text: node.text.trim() });
  return out;
}

function subtreeFingerprint(node) {
  if (!node) return '';
  const parts = [];
  (function walk(n) {
    parts.push(n.kind || '', '|', (n.label || ''), '|', (n.text || '').trim(), '\n');
    for (const c of (n.children || [])) walk(c);
  })(node);
  return parts.join('');
}

function nodeToText(node) {
  if (!node) return '';
  const parts = [];
  (function walk(n) {
    const num = (n.kind === 'num' && n.text) ? n.text.trim() : '';
    if (num) parts.push(num);
    if (n.text && n.text.trim() && n.kind !== 'num') parts.push(n.text.trim());
    for (const c of (n.children || [])) walk(c);
  })(node);
  return parts.join(' ').replace(/\s+/g, ' ').trim();
}

function prettyAddr(addr) {
  if (!addr) return '';
  return addr.split('/').map(seg => {
    const [k, n] = seg.split(':');
    return J.addrSeg(k, n);
  }).join(' › ');
}

function addrCompare(a, b) {
  const sa = a.split('/'), sb = b.split('/');
  for (let i = 0; i < Math.max(sa.length, sb.length); i++) {
    const ca = (sa[i] || '').split(':')[1] || '';
    const cb = (sb[i] || '').split(':')[1] || '';
    const na = parseInt(ca, 10), nb = parseInt(cb, 10);
    if (na !== nb) return (isNaN(na) ? 0 : na) - (isNaN(nb) ? 0 : nb);
    if (ca !== cb) return ca < cb ? -1 : 1;
  }
  return 0;
}

// Resolve the node at `addr` from a covering set, in either direction:
//  * a covering key equals addr → that blob;
//  * a covering key is an ANCESTOR of addr (coarse coverage) → walk down
//    inside the blob via label-derived child addresses;
//  * covering keys are DESCENDANTS of addr (fine coverage) → synthesize
//    the missing address-tree ancestors under the prefix, in address order.
function syntheticNodeForAddress(addr, date, segmentId) {
  const [kind, label = ''] = (addr.split('/').pop() || '').split(':');
  const display = displayNodeFor(addr, date);
  const node = {
    kind: display && display.kind ? display.kind : kind,
    label: display && display.label ? display.label : label,
    children: [],
  };
  if (display && display.num) node.children.push({ kind: 'num', text: display.num });
  if (display && display.heading) node.children.push({ kind: 'heading', text: display.heading });
  return node;
}

function nodeAtAddress(live, addr, date, segmentId) {
  if (live.has(addr)) return getBlobForSegment(live.get(addr), segmentId);
  const segs = addr.split('/');
  for (let i = segs.length - 1; i >= 1; i--) {
    const anc = segs.slice(0, i).join('/');
    if (!live.has(anc)) continue;
    let node = getBlobForSegment(live.get(anc), segmentId);
    for (let j = i; j < segs.length && node; j++) {
      const base = segs.slice(0, j).join('/');
      const want = segs.slice(0, j + 1).join('/');
      const hit = structChildren(node, base).find(k => k.childAddr === want);
      node = hit ? hit.child : null;
    }
    if (node) return node;
  }
  const subKeys = [...live.keys()].filter(k => k.startsWith(addr + '/')).sort(addrCompare);
  if (subKeys.length) {
    const root = syntheticNodeForAddress(addr, date, segmentId);
    const syntheticByAddr = new Map([[addr, root]]);
    for (const key of subKeys) {
      const parts = key.split('/');
      let parent = root;
      for (let i = segs.length; i < parts.length; i++) {
        const childAddr = parts.slice(0, i + 1).join('/');
        const isLeaf = i === parts.length - 1;
        let child = isLeaf
          ? getBlobForSegment(live.get(key), segmentId)
          : syntheticByAddr.get(childAddr);
        if (!child) {
          child = syntheticNodeForAddress(childAddr, date, segmentId);
          syntheticByAddr.set(childAddr, child);
        }
        if (!parent.children.includes(child)) parent.children.push(child);
        parent = child;
      }
    }
    return root;
  }
  return null;
}

// =====================================================================
// Oikeustila: reading document + TOC + inline history
// =====================================================================
function selectedFamilyBoundary() {
  if (!currentFamily || !familyOriginPoint || !familyOriginPoint.boundary_id) return null;
  return currentFamily.boundaries.find(
    boundary => boundary.boundary_id === familyOriginPoint.boundary_id
  ) || null;
}

function familyBoundaryEffectsHtml(boundary) {
  const effects = boundary && Array.isArray(boundary.effects) ? boundary.effects : [];
  const evidence = boundary && Array.isArray(boundary.effect_evidence)
    ? boundary.effect_evidence : [];
  if (!effects.length && !(boundary && boundary.ends_predecessor_work)) return '';
  const labels = effects.map(effect => {
    const key = `familyEffect_${String(effect).trim()}`;
    return tr(key) || String(effect);
  });
  if (boundary.ends_predecessor_work && !effects.includes('work_repeal')) {
    labels.unshift(tr('familyEffect_work_repeal'));
  }
  return `<div class="family-boundary-effects">`
    + `<span class="family-boundary-effects-label">${escHtml(tr('familyBoundaryEffects'))}</span>`
    + `<ul>${labels.map(label => `<li>${escHtml(label)}</li>`).join('')}</ul>`
    + (evidence.length
      ? `<div class="family-boundary-effect-evidence">${evidence.map(item =>
        `<details><summary>${escHtml(tr(`familyEffect_${String(item.effect || '')}`) || String(item.effect || ''))}`
        + `${item.scope ? ` · ${escHtml(String(item.scope))}` : ''}</summary>`
        + `<p>${escHtml(String(item.witness_text || ''))}</p>`
        + `<small>${escHtml(String(item.witness_id || ''))}`
        + `${item.source_locator ? ` · ${escHtml(String(item.source_locator))}` : ''}`
        + `${item.effective_until ? ` · ${escHtml(String(item.effective_until))}` : ''}`
        + `</small></details>`
      ).join('')}</div>` : '')
    + `</div>`;
}

function familyHandoverHtml() {
  const boundary = selectedFamilyBoundary();
  if (!boundary) return '';
  const rows = boundary.comparison && Array.isArray(boundary.comparison.rows)
    ? boundary.comparison.rows : [];
  return `<aside class="family-handover" aria-label="${escAttr(tr('familyHandoverTitle'))}">`
    + `<div><strong>${escHtml(tr('familyHandoverTitle'))}</strong>`
    + `<span>${escHtml(boundary.predecessor_id)} <b aria-hidden="true">⇢</b> ${escHtml(boundary.successor_id)}</span></div>`
    + `<p>${escHtml(tr('familyHandoverNote'))}</p>`
    + familyBoundaryEffectsHtml(boundary)
    + familyComparisonSummaryHtml(rows, boundary)
    + `<button type="button" id="family-handover-transition">${escHtml(tr('familyInspectBoundary'))}</button>`
    + `</aside>`;
}

function renderLaw(opts) {
  const view = document.getElementById('view');
  if (!view) return;
  const anchor = (opts && opts.preserveScroll) ? captureScrollAnchor() : null;
  view.innerHTML = `${familyHandoverHtml()}
    <div class="layout2">
      <aside class="col-toc panel" id="toc-panel">
        <h2 class="panel-title">${escHtml(tr('toc'))}</h2>
        <input type="search" id="toc-filter" class="toc-filter" placeholder="${escAttr(tr('tocFilter'))}" autocomplete="off">
        <nav class="toc" id="toc"></nav>
      </aside>
      <section class="col-main panel">
        <div class="panel-head">
          <h2 class="doc-title">${escHtml(metaInfo.title)}</h2>
          <div class="tree-tools">
            <button id="expand-all">${escHtml(tr('expandAll'))}</button>
            <button id="collapse-all">${escHtml(tr('collapseAll'))}</button>
            <button id="focus-changes-context" title="${escAttr(tr('focusChangedContextTip'))}">${escHtml(tr('focusChangedContext'))}</button>
          </div>
        </div>
        <div class="tree-legend">
          <span class="legend-item"><span class="leg-changed">▍</span><span>${escHtml(tr('legendChanged'))}</span></span>
          <span class="legend-item"><span class="leg-tomb">${escHtml(tr('tombstone'))}</span><span>${escHtml(tr('legendTomb'))}</span></span>
        </div>
        <div class="doc" id="doc"></div>
      </section>
    </div>`;
  document.getElementById('expand-all').addEventListener('click', () => setAllCollapsed(false));
  document.getElementById('collapse-all').addEventListener('click', () => setAllCollapsed(true));
  document.getElementById('focus-changes-context').addEventListener('click', focusChangedContext);
  const handoverTransition = document.getElementById('family-handover-transition');
  if (handoverTransition) handoverTransition.addEventListener('click', () => setMode('transition'));
  const tf = document.getElementById('toc-filter');
  tf.addEventListener('input', () => filterToc(tf.value));
  tf.addEventListener('keydown', (e) => { if (e.key === 'Enter') jumpFirstTocMatch(); });
  renderDoc();
  buildToc();
  setupScrollSpy();
  if (selectedAddress) openInlineHistory(selectedAddress, /*scroll*/ false);
  reapplySearchHighlight();
  if (anchor) restoreScrollAnchor(anchor);
}

function expressionSideDiffHtml(text) {
  const own = String(text || '');
  if (!own) return `<span class="expression-empty-text">${escHtml(tr('expressionCompareNoText'))}</span>`;
  // Keep both language panes as readable, neutral source expressions.  A
  // word-level diff would imply a legal correspondence that this projection
  // does not establish, and is especially noisy when the languages differ
  // throughout the provision.
  return escHtml(own);
}

function expressionStructuralAccount(leftRows, rightRows, allAddresses) {
  const exactAddresses = [];
  const leftOnlyAddresses = [];
  const rightOnlyAddresses = [];
  for (const address of allAddresses) {
    const left = leftRows.has(address);
    const right = rightRows.has(address);
    if (left && right) exactAddresses.push(address);
    else if (left) leftOnlyAddresses.push(address);
    else if (right) rightOnlyAddresses.push(address);
  }
  return {
    exactAddresses,
    leftOnlyAddresses,
    rightOnlyAddresses,
    issueAddresses: [...leftOnlyAddresses, ...rightOnlyAddresses].sort(addrCompare),
  };
}

function expressionRowRelation(leftRow, rightRow, leftLang, rightLang) {
  if (leftRow && rightRow) return 'exact_address';
  if (leftRow) return `one_sided_${String(leftLang || 'left').toLowerCase().split('-')[0]}`;
  if (rightRow) return `one_sided_${String(rightLang || 'right').toLowerCase().split('-')[0]}`;
  return 'not_comparable';
}

function expressionRelationHtml(relation, leftLabel, rightLabel) {
  if (relation === 'exact_address') {
    return `<span class="expression-relation expression-relation-exact" title="${escAttr(tr('expressionRelationExactTip'))}">`
      + `<b aria-hidden="true">=</b><span>${escHtml(tr('expressionRelationExact'))}</span></span>`;
  }
  const language = relation.endsWith('_' + String(metaInfo.lang || '').toLowerCase().split('-')[0])
    ? leftLabel : rightLabel;
  return `<span class="expression-relation expression-relation-one-sided" title="${escAttr(tr('expressionRelationOneSidedTip', language))}">`
    + `<b aria-hidden="true">!</b><span>${escHtml(tr('expressionRelationOneSided', language))}</span></span>`;
}

function expressionCellHtml(row, address, side) {
  const label = row && row.label ? row.label : prettyAddr(address);
  const heading = row && row.heading ? row.heading : '';
  return `<section class="expression-cell expression-cell-${side}" role="cell" data-expression-side="${side}">`
    + `<header class="expression-item-head"><code>${escHtml(prettyAddr(address))}</code>`
    + `${label && label !== prettyAddr(address) ? `<span>${escHtml(label)}</span>` : ''}`
    + `${heading ? `<strong>${escHtml(heading)}</strong>` : ''}</header>`
    + `<div class="expression-item-text">${row
      ? expressionSideDiffHtml(row.text)
      : `<span class="expression-absent">${escHtml(tr('expressionCompareNoSameAddress'))}</span>`}</div>`
    + `</section>`;
}

function expressionPairRowsHtml(state, addresses, leftLabel, rightLabel) {
  const findingsByAddress = new Map();
  for (const finding of state.currentPairFindings || state.parallelFindings || []) {
    const address = String(
      finding.address || finding.left_address || finding.right_address || ''
    ).trim();
    if (!address) continue;
    const bucket = findingsByAddress.get(address) || [];
    bucket.push(finding);
    findingsByAddress.set(address, bucket);
  }
  return addresses.map(address => {
    const leftRow = state.leftRows.get(address) || null;
    const rightRow = state.rightRows.get(address) || null;
    const relation = expressionRowRelation(leftRow, rightRow, metaInfo.lang, state.data.lang);
    const issue = relation !== 'exact_address';
    const findings = findingsByAddress.get(address) || [];
    const warning = findings.length
      ? `<span class="expression-invariant-warning" title="${escAttr(tr('expressionInvariantWarningTip'))}">⚠ ${escHtml(tr('expressionInvariantWarning', findings.length))}</span>`
      : '';
    return `<article class="expression-pair-row expression-relation-${escAttr(relation)}${issue ? ' expression-structural-issue' : ''}"`
      + ` data-sync-key="${escAttr(address)}" data-correspondence-status="${escAttr(relation)}"`
      + ` role="row" tabindex="${issue ? '0' : '-1'}">`
      + expressionCellHtml(leftRow, address, 'left')
      + `<div class="expression-relation-gutter" role="cell">${expressionRelationHtml(relation, leftLabel, rightLabel)}${warning}</div>`
      + expressionCellHtml(rightRow, address, 'right')
      + `</article>`;
  }).join('');
}

function expressionVerificationHtml(status, languageLabel) {
  if (status === 'ok') {
    return `<span class="expression-state-verify expression-state-verify-ok">✓ ${escHtml(tr('expressionStateVerified', languageLabel))}</span>`;
  }
  if (status === 'fail') {
    return `<span class="expression-state-verify expression-state-verify-fail">✗ ${escHtml(tr('expressionStateVerifyFailed', languageLabel))}</span>`;
  }
  if (status === 'unavailable') {
    return '<span class="expression-state-verify expression-state-verify-unavailable">—</span>';
  }
  return `<span class="expression-state-verify expression-state-verify-pending">${escHtml(tr('expressionStateVerifying', languageLabel))}</span>`;
}

function expressionStatusAxesHtml(state, account, leftLabel, rightLabel, mainDate, pairDate) {
  const pairingState = state.pairing || { status: 'work_clock_assumed', displayDate: pairDate };
  let pairing;
  if (pairingState.status === 'exact_date') {
    pairing = tr('expressionPairingExactDate', pairDate);
  } else if (pairingState.status === 'work_clock_assumed') {
    pairing = tr('expressionPairingWorkClock');
  } else {
    pairing = tr('expressionPairingUnresolved');
  }
  const structural = tr(
    'expressionStructuralAccount',
    account.exactAddresses.length,
    account.leftOnlyAddresses.length,
    account.rightOnlyAddresses.length,
  );
  const findings = state.currentPairFindings || [];
  const qaEligible = pairingState.status === 'exact_date' || pairingState.status === 'accepted_event';
  const qaText = !qaEligible
    ? tr('expressionQaNotComputed')
    : findings.length
      ? tr('expressionQaWarnings', findings.length)
      : state.parallelFindingsAvailable
        ? tr('expressionQaNoWarnings')
        : tr('expressionQaNotComputed');
  const pairingClass = qaEligible
    ? 'expression-status-axis-pairing-exact'
    : pairingState.status === 'work_clock_assumed'
      ? 'expression-status-axis-pairing-assumed'
      : 'expression-status-axis-pairing-unresolved';
  const pairDateLabel = pairDate || tr('expressionPairingDateUnavailable');
  return `<div class="expression-status-grid" aria-label="${escAttr(tr('expressionStatusAxes'))}">`
    + `<section class="expression-status-axis" data-expression-axis="left-state"><span>${escHtml(tr('expressionStateAxis', leftLabel))}</span>`
    + `<div class="expression-axis-value">${expressionVerificationHtml(curVerificationStatus, leftLabel)}</div><small>${escHtml(mainDate || tr('expressionCompareUndated'))}</small></section>`
    + `<section class="expression-status-axis" data-expression-axis="right-state"><span>${escHtml(tr('expressionStateAxis', rightLabel))}</span>`
    + `<div class="expression-axis-value">${expressionVerificationHtml(state.pairVerification || 'pending', rightLabel)}</div><small>${escHtml(pairDateLabel)}</small></section>`
    + `<section class="expression-status-axis ${pairingClass}" data-expression-axis="pairing"><span>${escHtml(tr('expressionPairingAxis'))}</span>`
    + `<div class="expression-axis-value">${escHtml(pairing)}</div><small>${escHtml(structural)}</small></section>`
    + `<section class="expression-status-axis expression-status-axis-qualified" data-expression-axis="qa"><span>${escHtml(tr('expressionQaAxis'))}</span>`
    + `<div class="expression-axis-value">${escHtml(qaText)}</div>`
    + `<small>${escHtml(tr('expressionQaUnchecked', account.exactAddresses.length))}</small></section>`
    + `</div>`;
}

function expressionStructuralSummaryHtml(state, account, leftLabel, rightLabel) {
  const totalIssues = account.issueAddresses.length;
  const index = totalIssues ? Math.max(0, Math.min(state.structuralIssueIndex || 0, totalIssues - 1)) : 0;
  state.structuralIssueIndex = index;
  return `<div class="expression-structural-summary">`
    + `<div><strong>${escHtml(tr('expressionStructuralSummary'))}</strong>`
    + `<span>= ${escHtml(tr('expressionStructuralExactCount', account.exactAddresses.length))}</span>`
    + `<span>${escHtml(tr('expressionStructuralOnlyCount', leftLabel, account.leftOnlyAddresses.length))}</span>`
    + `<span>${escHtml(tr('expressionStructuralOnlyCount', rightLabel, account.rightOnlyAddresses.length))}</span></div>`
    + `<div class="expression-issue-controls">`
    + `<button type="button" id="expression-prev-issue" ${totalIssues ? '' : 'disabled'}>${escHtml(tr('expressionPreviousIssue'))}</button>`
    + `<span aria-live="polite">${escHtml(totalIssues ? tr('expressionIssueOf', index + 1, totalIssues) : tr('expressionNoStructuralIssues'))}</span>`
    + `<button type="button" id="expression-next-issue" ${totalIssues ? '' : 'disabled'}>${escHtml(tr('expressionNextIssue'))}</button>`
    + `<label><input type="checkbox" id="expression-issues-only" ${state.structuralIssuesOnly ? 'checked' : ''}> ${escHtml(tr('expressionIssuesOnly'))}</label>`
    + `</div></div>`;
}

function renderExpressionCompareContent(state) {
  const view = document.getElementById('view');
  if (!view || mode !== 'expression-compare' || expressionCompareState !== state) return;
  const target = pairedExpressionEntry(manifestEntryForId(currentStatuteId));
  if (!expressionContextMatches(state, target)) { renderExpressionCompare(); return; }
  const mainDate = expressionMainDate();
  const pairing = expressionPairingForDate(mainDate, changeDates, state.data.changeDates);
  const pairDate = pairing.displayDate;
  if (!pairDate) {
    view.innerHTML = `<p class="error-box">${escHtml(tr('expressionCompareNoDates'))}</p>`;
    return;
  }
  const pairFold = state.foldCache && state.foldCache.get(pairDate);
  let fold;
  try {
    fold = pairFold || foldExpressionAt(state.data, pairDate);
  } catch (e) {
    view.innerHTML = `<p class="error-box">${escHtml(e.message)}</p>`;
    return;
  }
  if (!state.foldCache) state.foldCache = new Map();
  state.foldCache.set(pairDate, fold);
  while (state.foldCache.size > 3) state.foldCache.delete(state.foldCache.keys().next().value);
  // Blob JSON is needed only while this comparison is being rendered.  Do
  // not retain every language-version tree a user visits during a long date
  // scrub; the SQLite file remains the bounded source of truth.
  state.data.blobCache = Object.create(null);
  const leftRows = collectExpressionRows(
    null, curLive, mainDate,
    hash => getBlobForSegment(hash, activeFamilySegmentId),
  );
  const rightRows = collectExpressionRows(
    state.data, fold.live, pairDate,
    hash => expressionBlob(state.data, hash),
  );
  state.leftRows = leftRows;
  state.rightRows = rightRows;
  if (state.pairDate !== pairDate || state.pairingStatus !== pairing.status) {
    state.pairVerification = 'pending';
  }
  state.pairDate = pairDate;
  state.pairing = pairing;
  state.pairingStatus = pairing.status;
  state.pairFold = fold;
  state.currentPairFindings = pairing.hasCheckpoint
    ? (state.parallelFindings || []).filter(finding => {
      return !finding.date || String(finding.date) === String(pairDate);
    })
    : [];
  const allAddresses = [...new Set([...leftRows.keys(), ...rightRows.keys()])].sort(addrCompare);
  const account = expressionStructuralAccount(leftRows, rightRows, allAddresses);
  state.structuralAccount = account;
  const leftLabel = expressionLanguageLabel(metaInfo.lang);
  const rightLabel = expressionLanguageLabel(state.data.lang);
  const mainDateLabel = mainDate || tr('expressionCompareUndated');
  const statusNote = state.data.entry.statute_id === currentStatuteId
    ? tr('expressionCompareSameArtifact') : tr('expressionCompareObservation');
  const pairDateLabel = pairDate || tr('expressionPairingDateUnavailable');
  const addresses = state.structuralIssuesOnly ? account.issueAddresses : allAddresses;
  view.innerHTML = `<section class="expression-compare-wrap panel">`
    + `<header class="expression-compare-head"><div><h2>${escHtml(tr('expressionCompareTitle'))}</h2>`
    + `<p>${escHtml(statusNote)}</p></div></header>`
    + expressionStatusAxesHtml(state, account, leftLabel, rightLabel, mainDate, pairDate)
    + `<p class="expression-compare-note">${escHtml(tr('expressionCompareNote'))}</p>`
    + expressionStructuralSummaryHtml(state, account, leftLabel, rightLabel)
    + `<div class="expression-compare-table" role="table" aria-label="${escAttr(tr('expressionCompareTitle'))}">`
    + `<div class="expression-columns-head" role="row">`
    + `<div role="columnheader">${escHtml(leftLabel)}<small>${escHtml(mainDateLabel)}</small></div>`
    + `<div aria-hidden="true"></div>`
    + `<div role="columnheader">${escHtml(rightLabel)}<small>${escHtml(pairDateLabel)}</small></div>`
    + `</div>`
    + `<div class="expression-pair-rows">${expressionPairRowsHtml(state, addresses, leftLabel, rightLabel)}</div>`
    + `</div>`
    + `<p class="expression-compare-footnote">${escHtml(tr('expressionCompareSync'))}</p>`
    + `</section>`;
  wireExpressionCompareTable(view, state);
  const pairHash = reproducibleTreeHash(fold.live).then(got => {
    if (expressionCompareState !== state || mode !== 'expression-compare' || state.pairDate !== pairDate
        || !expressionContextMatches(state, pairedExpressionEntry(manifestEntryForId(currentStatuteId)))) return;
    const expected = state.data.checkpoints[pairDate] && state.data.checkpoints[pairDate].tree_hash;
    state.pairVerification = !expected
      ? 'unavailable'
      : got === expected && fold.failures.length === 0 ? 'ok' : 'fail';
    const axis = view.querySelector('[data-expression-axis="right-state"] .expression-axis-value');
    if (axis) axis.innerHTML = expressionVerificationHtml(state.pairVerification, rightLabel);
  });
  state.pairHashPromise = pairHash;
}

function renderExpressionCompare() {
  const view = document.getElementById('view');
  if (!view) return;
  const current = manifestEntryForId(currentStatuteId);
  const target = pairedExpressionEntry(current);
  if (!target) {
    view.innerHTML = `<p class="muted-empty">${escHtml(tr('expressionCompareNoPair'))}</p>`;
    return;
  }
  if (expressionContextMatches(expressionCompareState, target)) {
    renderExpressionCompareContent(expressionCompareState);
    return;
  }
  view.innerHTML = loadProgressHtml(tr('expressionCompareLoading'), 35, target.db, true);
  const workLoad = captureWorkLoad();
  const pending = ensureExpressionCompare(target);
  // ensureExpressionCompare establishes its generation synchronously before
  // awaiting initialization. Work identity alone cannot bind mode re-entry.
  const pairGeneration = expressionCompareGeneration;
  const pairAttemptCurrent = () => workLoadStillCurrent(workLoad) && mode === 'expression-compare'
    && pairGeneration === expressionCompareGeneration;
  pending.then(state => {
    if (!state || !pairAttemptCurrent() || expressionCompareState !== state) return;
    renderExpressionCompareContent(state);
  }).catch(error => {
    if (!pairAttemptCurrent() || (error && error.name === 'AbortError')) return;
    view.innerHTML = `<p class="error-box">${escHtml(tr('expressionCompareLoadFail'))}: ${escHtml(error.message)}</p>`;
    console.error(error);
  });
}

// The default bilingual reader uses one scroll surface.  CSS grid gives each
// pair row the height of its taller expression cell, so vertical alignment
// survives reflow, zoom, font loading, and one-sided units without pixel
// padding or scroll-event feedback loops.
function wireExpressionCompareTable(root, state) {
  const table = root.querySelector('.expression-compare-table');
  if (!table) return;
  const rows = () => [...table.querySelectorAll('.expression-pair-row')];
  const rowFor = address => rows().find(row => row.dataset.syncKey === address) || null;
  const focusIssue = index => {
    const addresses = state.structuralAccount ? state.structuralAccount.issueAddresses : [];
    if (!addresses.length) return;
    state.structuralIssueIndex = (index + addresses.length) % addresses.length;
    const row = rowFor(addresses[state.structuralIssueIndex]);
    if (!row) {
      renderExpressionCompareContent(state);
      return;
    }
    row.focus({ preventScroll: true });
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
  };
  const prev = root.querySelector('#expression-prev-issue');
  const next = root.querySelector('#expression-next-issue');
  if (prev) prev.addEventListener('click', () => focusIssue((state.structuralIssueIndex || 0) - 1));
  if (next) next.addEventListener('click', () => focusIssue((state.structuralIssueIndex || -1) + 1));
  const filter = root.querySelector('#expression-issues-only');
  if (filter) {
    filter.addEventListener('change', () => {
      state.structuralIssuesOnly = filter.checked;
      renderExpressionCompareContent(state);
      focusIssue(state.structuralIssueIndex || 0);
    });
  }
  for (const row of rows()) {
    row.addEventListener('click', () => {
      row.focus({ preventScroll: true });
      row.classList.add('expression-row-selected');
      window.setTimeout(() => row.classList.remove('expression-row-selected'), 900);
    });
    row.addEventListener('focusin', () => row.classList.add('expression-row-focused'));
    row.addEventListener('focusout', () => row.classList.remove('expression-row-focused'));
    row.addEventListener('mouseenter', () => row.classList.add('expression-row-hover'));
    row.addEventListener('mouseleave', () => row.classList.remove('expression-row-hover'));
  }
}

// Virtual render tree: covering units inserted at their address paths; missing
// ancestors become scaffold entries (rendered from the address alone). With a
// chapter-grained export the roots ARE full chapter blobs; with finer exports
// the scaffold rows keep the document structure navigable.
function buildRenderTree(live, tombstoned) {
  const root = new Map(); // seg -> {addr, hash|null, tomb|null, children:Map}
  const insert = (addr, hash, tomb) => {
    const segs = addr.split('/');
    let map = root, path = '';
    for (let i = 0; i < segs.length; i++) {
      path = path ? `${path}/${segs[i]}` : segs[i];
      let e = map.get(segs[i]);
      if (!e) { e = { addr: path, hash: null, tomb: null, children: new Map() }; map.set(segs[i], e); }
      if (i === segs.length - 1) { if (hash) e.hash = hash; if (tomb) e.tomb = tomb; }
      map = e.children;
    }
  };
  for (const [addr, hash] of live) insert(addr, hash, null);
  for (const [addr, info] of tombstoned) { if (!live.has(addr)) insert(addr, null, info); }
  return root;
}

function sortedEntries(map) {
  return [...map.values()].sort((a, b) => addrCompare(a.addr, b.addr));
}

function renderDoc() {
  const docEl = document.getElementById('doc');
  if (!docEl) return;
  const tree = buildRenderTree(curLive, curTombstoned);
  const focusAddrs = focusChangesOnly ? addressesChangedAtSelectedDate() : null;
  // Local fragment join. Not a measured speedup and not a timeline-model change.
  const parts = [];
  for (const entry of sortedEntries(tree)) parts.push(renderTreeEntry(entry, 0, focusAddrs));
  const html = parts.join('');
  const body = html || `<p class="muted-empty">${escHtml(focusChangesOnly ? tr('noChangedProvisions') : tr('noProvisions'))}</p>`;
  const foldNote = laterFoldFailure
    ? `<p class="error-box">${escHtml(laterFoldFailure.message)}</p>`
    : '';
  docEl.innerHTML = foldNote + body;
  invalidateRenderedAddrIndex();
  wireDoc(docEl);
  refreshInternalRefLinkAffordances(docEl);
}

function renderTreeEntry(entry, depth, focusAddrs) {
  if (focusAddrs && !addressVisibleInFocus(entry.addr, focusAddrs)) return '';
  if (entry.tomb && !entry.hash) return tombstoneHtml(entry.addr, entry.tomb);
  if (entry.hash) {
    const node = getBlob(entry.hash);
    if (!node) return '';
    const prevMap = prevNodeMap(entry.addr);
    return renderNode(node, entry.addr, depth, prevMap, focusAddrs);
  }
  // Scaffold ancestor (no blob at this address — finer-grained export).
  const [k, n] = entry.addr.split('/').pop().split(':');
  const display = displayNodeFor(entry.addr, selectedDisplayDate());
  const displayKind = display && display.kind ? display.kind : k;
  const label = display
    ? J.kindLabel(displayKind, display.num || '', display.label || n, parseInt(n || '0', 10) || 0)
    : J.addrSeg(k, n);
  const heading = display && display.heading ? display.heading : '';
  const changeKind = changeKindAtSelectedDate(entry.addr);
  const changed = !!changeKind || [...entry.children.values()].some(c => changedAddrs.has(c.addr));
  const collapsed = isNodeCollapsed(entry.addr);
  const derivedTomb = derivedScaffoldTombstoneInfo(entry);
  const disposition = derivedTomb ? tombstoneDisposition(entry.addr, derivedTomb) : null;
  let html = `<div class="node scaffold kind-${escAttr(displayKind)}${derivedTomb ? ' tombstone derived-tombstone' : ''}${changed ? ' changed' : ''}${changeKind ? ` change-${escAttr(changeKind)}` : ''}${disposition ? disposition.activeClass : ''}${collapsed ? ' collapsed' : ''}" data-depth="${depth}" data-addr="${escAttr(entry.addr)}">`;
  html += rowHtml(entry.addr, label, heading, changed, true, collapsed, changeKind, derivedTomb);
  html += `<div class="node-body"${collapsed ? ' hidden="until-found"' : ''}>`;
  for (const child of sortedEntries(entry.children)) html += renderTreeEntry(child, depth + 1, focusAddrs);
  html += `</div></div>`;
  return html;
}

function derivedScaffoldTombstoneInfo(entry) {
  if (!entry || entry.hash || entry.tomb || !ROW_KINDS.has(addrKind(entry.addr))) return null;
  const tombs = [];
  let hasLive = false;
  const visit = (e) => {
    if (e.hash) { hasLive = true; return; }
    if (e.tomb) tombs.push(e.tomb);
    for (const child of e.children.values()) visit(child);
  };
  visit(entry);
  if (hasLive || !tombs.length) return null;
  const dates = [...new Set(tombs.map(t => t.date).filter(Boolean))].sort();
  const sources = [...new Set(tombs.map(t => t.source_id).filter(Boolean))];
  const reasons = [...new Set(tombs.map(t => t.reason || 'repeal'))];
  return {
    date: dates[dates.length - 1] || '',
    source_id: sources.length === 1 ? sources[0] : '',
    reason: reasons.length === 1 ? reasons[0] : 'repeal',
  };
}

function tombstoneInfoForTreeEntry(entry) {
  if (!entry) return null;
  if (entry.tomb && !entry.hash) return entry.tomb;
  return derivedScaffoldTombstoneInfo(entry);
}

// Per-root map of address -> node at the PREVIOUS change date (change marking).
const prevMapCache = new Map();
function prevNodeMap(rootAddr) {
  if (prevMapCache.has(rootAddr) && prevMapCache.get(rootAddr).dateIdx === curDateIdx) {
    return prevMapCache.get(rootAddr).map;
  }
  const map = new Map();
  const node = prevLive.has(rootAddr) ? getBlob(prevLive.get(rootAddr)) : null;
  if (node) {
    (function index(n, a) {
      map.set(a, n);
      for (const { child, childAddr } of structChildren(n, a)) {
        if (childAddr) index(child, childAddr);
      }
    })(node, rootAddr);
  }
  prevMapCache.set(rootAddr, { dateIdx: curDateIdx, map });
  return map;
}

function rowHtml(addr, label, heading, changed, collapsible, collapsed, changeKind, derivedTomb) {
  const kind = (addr.split('/').pop() || '').split(':')[0];
  const derivedDisposition = derivedTomb ? tombstoneDisposition(addr, derivedTomb) : null;
  const src = derivedTomb && derivedTomb.source_id ? sourceById[derivedTomb.source_id] : null;
  const srcLabel = src ? (src.canonical_id || src.title || derivedTomb.source_id) : (derivedTomb ? derivedTomb.source_id : '');
  let html = `<div class="node-row${collapsible ? ' clk' : ''} spyable" data-addr="${escAttr(addr)}">`;
  html += `<span class="node-toggle${collapsible ? '' : ' leaf'}">${collapsible ? (collapsed ? '▸' : '▾') : ''}</span>`;
  html += `<span class="node-label">${escHtml(label)}</span>`;
  if (heading) html += `<span class="node-heading">${escHtml(heading)}</span>`;
  if (derivedDisposition) {
    html += `<span class="tomb-label derived-tomb-label"><em class="${escAttr(derivedDisposition.reason)}">${escHtml(derivedDisposition.label)}</em></span>`;
    if (derivedTomb.date) {
      html += `<span class="tomb-meta">${refLink('date', { date: derivedTomb.date, addr })}`
        + (derivedTomb.source_id ? ' · ' + refLink('source', { id: derivedTomb.source_id }, srcLabel) : '')
        + `</span>`;
    }
  }
  if (changed) {
    const tagKind = changeKind || 'changed';
    html += `<span class="changed-tag changed-tag-${escAttr(tagKind)}">${escHtml(changeKindLabel(tagKind))}</span>`;
  }
  // Lifecycle badge cascades to every outline level (part/chapter/section):
  // an ancestor's strip aggregates all change activity beneath it.
  if (ROW_KINDS.has(kind)) html += changeBadgeHtml(addr);
  html += historyBtnHtml(addr);
  html += `</div>`;
  return html;
}

// History affordance. With showCount (prose blocks, ghosts): a block that has
// EVER changed gets a persistently visible "⌚ N" chip — the interesting ones
// announce themselves; an unchanged block keeps the quiet hover-only button
// whose tooltip says it has been unchanged since the original act.
function historyBtnHtml(addr, showCount) {
  if (showCount) {
    const events = changeIndex().get(addr) || [];
    // With an explicit original seed, an idx-0 event is a real amendment at
    // the first displayed date. Without it, idx 0 is only legacy baseline
    // presence and must stay out of the change count.
    const n = events.filter(e => initialStateAvailable || e.idx > 0).length;
    if (n > 0) {
      return `<button class="hist-btn has-hist" data-addr="${escAttr(addr)}" title="${escAttr(tr('historyBtnTipN', n))}">⌚ ${n}</button>`;
    }
    return `<button class="hist-btn" data-addr="${escAttr(addr)}" title="${escAttr(tr('historyBtnTipNone'))}">⌚ ${escHtml(tr('historyBtn'))}</button>`;
  }
  return `<button class="hist-btn" data-addr="${escAttr(addr)}" title="${escAttr(tr('historyBtnTip'))}">⌚ ${escHtml(tr('historyBtn'))}</button>`;
}

function renderNode(node, addr, depth, prevMap, focusAddrs) {
  if (addr && focusAddrs && !addressVisibleInFocus(addr, focusAddrs)) return '';
  const kind = node.kind;
  const heading = nodeHeading(node);
  const children = structChildren(node, addr);
  const inline = inlineContent(node);

  const prevNode = addr ? prevMap.get(addr) : null;
  let changed = Boolean(familyOriginPoint);
  if (!addr) {
    changed = false;
  } else if (curDateIdx > 0 || (curDateIdx === 0 && initialStateAvailable)) {
    changed = !prevNode ? true : subtreeFingerprint(node) !== subtreeFingerprint(prevNode);
  }

  const ordinal = addr
    ? parseInt((addr.split('/').pop() || '').split(':')[1] || '0', 10)
    : '';
  const label = kindLabel(node, ordinal);

  if (ROW_KINDS.has(kind)) {
    // Outline row: chapter/section — collapsible, default expanded (reading
    // mode); collapse state is remembered across date scrubs and re-renders.
    const collapsed = isNodeCollapsed(addr);
    const changeKind = changeKindAtSelectedDate(addr);
    if (changeKind) changed = true;
    // Local fragment join. Not a measured speedup and not a timeline-model change.
    return [
      `<div class="node kind-${kind}${changed ? ' changed' : ''}${changeKind ? ` change-${escAttr(changeKind)}` : ''}${collapsed ? ' collapsed' : ''}" data-depth="${depth}" data-addr="${escAttr(addr)}">`,
      rowHtml(addr, label, heading, changed, true, collapsed, changeKind),
      `<div class="node-body"${collapsed ? ' hidden="until-found"' : ''}>`,
      orderedBodyHtml(addr, node, depth, prevMap, focusAddrs),
      `</div></div>`,
    ].join('');
  }

  // Prose block: subsection (momentti) / paragraph (kohta) / subparagraph —
  // rendered as readable statute text, addressable + history-hoverable. Class
  // mirrors the outline-node `kind-${kind}` pattern (jurisdiction-neutral).
  const changeKind = changeKindAtSelectedDate(addr);
  if (changeKind) changed = true;
  // Local fragment join. Not a measured speedup and not a timeline-model change.
  const parts = [
    `<div class="pblock kind-${kind}${changed ? ' changed' : ''}${changeKind ? ` change-${escAttr(changeKind)}` : ''}" data-addr="${escAttr(addr)}">`,
    // Block-level inner wrapper caps the reading measure; the label and text
    // flow inline within it (an inline-block text body would wrap to its own
    // line whenever the measure doesn't fit beside the label).
    `<div class="pblock-inner">`,
    `<span class="pblock-num" title="${escAttr(prettyAddr(addr))}">${escHtml(label)}</span>`,
    `<span class="pblock-body">`,
  ];
  for (let i = 0; i < inline.length; i++) {
    const seg = inline[i];
    parts.push(`<span class="pblock-text">${renderTextWithInterlinks(addr, i, seg.text)} </span>`);
  }
  parts.push(`</span></div>`);
  parts.push(historyBtnHtml(addr, /*showCount*/ true));
  const kidsHtml = childrenWithGhostsHtml(addr, children, depth, prevMap, focusAddrs);
  if (kidsHtml) parts.push(`<div class="pblock-children">${kidsHtml}</div>`);
  parts.push(`</div>`);
  return parts.join('');
}

// Children in document order with derived ghost tombstones interleaved at
// their original positions (repealed/expired units never silently vanish).
// Address sort runs only when every structural child has a label-derived
// address. A missing label is not section:N, so those siblings stay in
// source order and ghosts are appended rather than sorted among them.
function childrenWithGhostsHtml(addr, children, depth, prevMap, focusAddrs) {
  const ghosts = (ghostMap().get(addr) || [])
    .filter(g => !focusAddrs || focusAddrs.has(g.addr));
  const visible = children.filter(c => {
    if (!focusAddrs) return true;
    if (!c.childAddr) return true;
    return addressVisibleInFocus(c.childAddr, focusAddrs);
  });
  if (visible.some(c => !c.childAddr)) {
    const parts = [];
    for (const c of visible) {
      parts.push(renderNode(c.child, c.childAddr, depth + 1, prevMap, focusAddrs));
    }
    for (const g of ghosts) parts.push(ghostHtml(g));
    return parts.join('');
  }
  const items = [
    ...visible.map(c => ({ sort: c.childAddr, render: () => renderNode(c.child, c.childAddr, depth + 1, prevMap, focusAddrs) })),
    ...ghosts.map(g => ({ sort: g.addr, render: () => ghostHtml(g) })),
  ].sort((a, b) => addrCompare(a.sort, b.sort));
  return items.map(it => it.render()).join('');
}

// Body of an outline node in TRUE DOCUMENT ORDER: inline text (väliotsikko
// crossheadings, intro/wrapup prose) interleaved with structural children as
// they appear in the source — never "all headings first, then all sections".
// Ghost tombstones slot in by address order within the structural sequence.
function orderedBodyHtml(addr, node, depth, prevMap, focusAddrs) {
  const items = [];
  if (node.text && node.text.trim()) items.push({ type: 'text', kind: node.kind, text: node.text.trim() });
  for (const c of (node.children || [])) {
    const seg = ADDR_SEG[c.kind];
    if (seg) {
      const comp = addrComponent(c);
      const childAddr = addr && comp ? `${addr}/${seg}:${comp}` : null;
      items.push({ type: 'child', child: c, childAddr });
    } else if (c.kind === 'num' || c.kind === 'heading') {
      continue; // rendered in the row label
    } else if ((c.text || '').trim()) {
      items.push({ type: 'text', kind: c.kind, text: c.text.trim() });
    }
  }
  const ghosts = [...(ghostMap().get(addr) || [])]
    .filter(g => !focusAddrs || focusAddrs.has(g.addr))
    .sort((a, b) => addrCompare(a.addr, b.addr));
  let gi = 0;
  const parts = [];
  let textSegmentIndex = 0;
  const flushGhostsBefore = (childAddr) => {
    if (!childAddr) return;
    while (gi < ghosts.length && addrCompare(ghosts[gi].addr, childAddr) < 0) {
      parts.push(ghostHtml(ghosts[gi++]));
    }
  };
  for (const it of items) {
    if (it.type === 'text') {
      if (focusAddrs && !focusAddrs.has(addr)) continue;
      const cls = it.kind === 'crossHeading' ? 'crossheading'
        : it.kind === 'intro' ? 'intro'
        : it.kind === 'wrapUp' ? 'wrapup' : 'content';
      parts.push(`<p class="prov-text ${cls}">${renderTextWithInterlinks(addr, textSegmentIndex++, it.text)}</p>`);
    } else {
      if (it.childAddr && focusAddrs && !addressVisibleInFocus(it.childAddr, focusAddrs)) continue;
      flushGhostsBefore(it.childAddr);
      parts.push(renderNode(it.child, it.childAddr, depth + 1, prevMap, focusAddrs));
    }
  }
  while (gi < ghosts.length) parts.push(ghostHtml(ghosts[gi++]));
  return parts.join('');
}

function tombstoneHtml(addr, info) {
  const [kind] = (addr.split('/').pop() || '').split(':');
  if (!ROW_KINDS.has(kind)) return proseTombstoneHtml(addr, info);

  const src = info && info.source_id ? sourceById[info.source_id] : null;
  const srcLabel = src ? (src.canonical_id || src.title || info.source_id) : (info ? info.source_id : '');
  const label = localAddressLabel(addr, info);
  const disposition = tombstoneDisposition(addr, info);
  return `<div class="node tombstone${disposition.activeClass}" data-addr="${escAttr(addr)}">`
    + `<div class="node-row spyable" data-addr="${escAttr(addr)}">`
    + `<span class="node-toggle leaf"></span>`
    + `<span class="tomb-label" title="${escAttr(prettyAddr(addr))}">${escHtml(label)} <em class="${escAttr(disposition.reason)}">${escHtml(disposition.label)}</em></span>`
    + (info && info.date ? `<span class="tomb-meta">${refLink('date', { date: info.date, addr })}`
        + (info.source_id ? ' · ' + refLink('source', { id: info.source_id }, srcLabel) : '') + `</span>` : '')
    + historyBtnHtml(addr)
    + `</div></div>`;
}

function proseTombstoneHtml(addr, info, opts) {
  const src = info && info.source_id ? sourceById[info.source_id] : null;
  const srcLabel = src ? (src.canonical_id || src.title || info.source_id) : (info ? info.source_id : '');
  const label = localAddressLabel(addr, info);
  const meta = info && info.date
    ? refLink('date', { date: info.date, addr })
      + (info.source_id ? ' · ' + refLink('source', { id: info.source_id }, srcLabel) : '')
    : '';
  const extraClass = opts && opts.extraClass ? ` ${opts.extraClass}` : '';
  const disposition = tombstoneDisposition(addr, info);
  return `<div class="pblock tombstone${disposition.activeClass}${extraClass} kind-${escAttr(addrKind(addr))}" data-addr="${escAttr(addr)}">`
    + `<div class="pblock-inner">`
    + `<span class="pblock-num" title="${escAttr(prettyAddr(addr))}">${escHtml(label)}</span>`
    + `<span class="pblock-body tomb-label"><em class="${escAttr(disposition.reason)}">${escHtml(disposition.label)}</em>`
    + (meta ? `<span class="tomb-meta">${meta}</span>` : '')
    + (opts && opts.changeBadge ? changeBadgeHtml(addr) : '')
    + `</span>`
    + `</div>`
    + historyBtnHtml(addr, /*showCount*/ false)
    + `</div>`;
}

function addrKind(addr) {
  if (!addr) return '';
  return (addr.split('/').pop() || '').split(':')[0] || '';
}

function localAddressLabel(addr, tombInfo) {
  const tail = addr.split('/').pop() || '';
  const [kind, label] = tail.split(':');
  const removedIdx = tombInfo && tombInfo.date ? changeDates.indexOf(tombInfo.date) : -1;
  const prevDate = removedIdx > 0 ? changeDates[removedIdx - 1] : null;
  const wasNode = prevDate ? nodeAtAddress(allFolds()[prevDate].live, addr) : null;
  if (wasNode) return kindLabel(wasNode, parseInt(label || '0', 10) || 0);
  return J.addrSeg(kind, label || '');
}

function wireDoc(docEl) {
  // Row click anywhere toggles collapse (the outline gesture). History is the
  // explicit ⌚ button — reading/selection gestures stay free for text.
  docEl.querySelectorAll('.node-row.clk').forEach(r => {
    r.addEventListener('click', (e) => {
      if (e.target.closest('.hist-btn') || e.target.closest('.chg-badge') || e.target.closest('a.ref-link')) return;
      toggleCollapse(r.closest('.node'));
    });
  });
  docEl.querySelectorAll('.hist-btn, .chg-badge').forEach(b => {
    b.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleInlineHistory(b.dataset.addr);
    });
  });
}

// Collapse state survives re-renders (date scrubs, language switches).
// Entirely repealed/expired outline subtrees default collapsed; explicit
// expand/collapse overrides are remembered per address.
const collapsedAddrs = new Set();
const expandedAddrs = new Set();

let entirelyAbsentCache = null;
let entirelyAbsentDateIdx = -1;

function absentUnitAtDate(addr) {
  if (curLive.has(addr)) return false;
  if (!changeDates.length || curDateIdx < 0) return false;
  const events = changeIndex().get(addr) || [];
  let last = null;
  for (const e of events) {
    if (e.idx <= curDateIdx) last = e;
    else break;
  }
  return !!(last && last.kind === 'removed');
}

function liveNodeInlineText(node) {
  return inlineContent(node).map(s => s.text).join('').trim();
}

function rowChildrenEntirelyAbsent(addr, node) {
  const children = structChildren(node, addr);
  const ghosts = ghostMap().get(addr) || [];
  if (!children.length && !ghosts.length) return null;
  for (const c of children) {
    if (!unitEntirelyAbsent(c.childAddr, c.child)) return false;
  }
  for (const g of ghosts) {
    if (!unitEntirelyAbsent(g.addr, null)) return false;
  }
  return true;
}

function unitEntirelyAbsent(addr, node) {
  if (node && ROW_KINDS.has(node.kind)) {
    if (liveNodeInlineText(node)) return false;
    const kids = rowChildrenEntirelyAbsent(addr, node);
    if (kids === null) return false;
    return kids;
  }
  if (node) {
    if (liveNodeInlineText(node)) return false;
    const children = structChildren(node, addr);
    const ghosts = ghostMap().get(addr) || [];
    if (!children.length && !ghosts.length) return false;
    return children.every(c => unitEntirelyAbsent(c.childAddr, c.child))
      && ghosts.every(g => unitEntirelyAbsent(g.addr, null));
  }
  return absentUnitAtDate(addr);
}

function entrySubtreeEntirelyAbsent(entry) {
  if (entry.tomb && !entry.hash) return true;
  if (entry.hash) {
    const node = getBlob(entry.hash);
    return node ? unitEntirelyAbsent(entry.addr, node) : false;
  }
  const children = [...entry.children.values()];
  if (!children.length) return false;
  return children.every(c => {
    if (c.tomb && !c.hash) return true;
    if (c.hash) {
      const n = getBlob(c.hash);
      return n ? unitEntirelyAbsent(c.addr, n) : false;
    }
    return entrySubtreeEntirelyAbsent(c);
  });
}

function collapsibleEntirelyAbsent(addr, entry, node) {
  if (!ROW_KINDS.has(addrKind(addr))) return false;
  if (node) return unitEntirelyAbsent(addr, node);
  if (entry) {
    if (!entry.children.size && !entry.hash) return false;
    if (entry.hash) {
      const n = getBlob(entry.hash);
      return n ? unitEntirelyAbsent(addr, n) : false;
    }
    return entrySubtreeEntirelyAbsent(entry);
  }
  return false;
}

function entirelyAbsentAddrs() {
  if (entirelyAbsentCache && entirelyAbsentDateIdx === curDateIdx) return entirelyAbsentCache;
  const absent = new Set();
  const tree = buildRenderTree(curLive, curTombstoned);

  const visitNode = (node, addr) => {
    if (collapsibleEntirelyAbsent(addr, null, node)) absent.add(addr);
    for (const { child, childAddr } of structChildren(node, addr)) visitNode(child, childAddr);
  };

  const visitEntry = (entry) => {
    if (!entry.hash && entry.children.size) {
      if (collapsibleEntirelyAbsent(entry.addr, entry, null)) absent.add(entry.addr);
    }
    for (const child of entry.children.values()) visitEntry(child);
    if (entry.hash) {
      const node = getBlob(entry.hash);
      if (node) visitNode(node, entry.addr);
    }
  };

  for (const entry of tree.values()) visitEntry(entry);
  entirelyAbsentCache = absent;
  entirelyAbsentDateIdx = curDateIdx;
  return absent;
}

function isNodeCollapsed(addr) {
  if (expandedAddrs.has(addr)) return false;
  if (collapsedAddrs.has(addr)) return true;
  return entirelyAbsentAddrs().has(addr);
}

function applyCollapseDom(nodeEl, collapsing) {
  nodeEl.classList.toggle('collapsed', collapsing);
  const tog = nodeEl.querySelector(':scope > .node-row > .node-toggle');
  if (tog && !tog.classList.contains('leaf')) tog.textContent = collapsing ? '▸' : '▾';
  const body = nodeEl.querySelector(':scope > .node-body');
  if (body) {
    // hidden="until-found" keeps Ctrl-F able to reveal matches inside.
    if (collapsing) body.setAttribute('hidden', 'until-found');
    else body.removeAttribute('hidden');
  }
}

function toggleCollapse(nodeEl, force) {
  if (!nodeEl) return;
  const collapsing = force !== undefined ? force : !nodeEl.classList.contains('collapsed');
  applyCollapseDom(nodeEl, collapsing);
  const addr = nodeEl.dataset.addr;
  if (!addr) return;
  if (collapsing) {
    collapsedAddrs.add(addr);
    expandedAddrs.delete(addr);
  } else {
    collapsedAddrs.delete(addr);
    if (entirelyAbsentAddrs().has(addr)) expandedAddrs.add(addr);
  }
}

function setAllCollapsed(collapsed) {
  document.querySelectorAll('#doc .node').forEach(n => {
    if (!n.querySelector(':scope > .node-body')) return;
    const addr = n.dataset.addr || '';
    if (collapsed) {
      toggleCollapse(n, true);
      return;
    }
    if (entirelyAbsentAddrs().has(addr)) {
      expandedAddrs.delete(addr);
      collapsedAddrs.delete(addr);
      applyCollapseDom(n, true);
      return;
    }
    toggleCollapse(n, false);
  });
}

function addressesChangedAtSelectedDate() {
  if (familyOriginPoint) return new Set(changedAddrs);
  if (curDateIdx < 0 || (curDateIdx === 0 && !initialStateAvailable)) return new Set();
  const changed = new Set();
  for (const [addr, events] of changeIndex()) {
    if (events.some(e => e.idx === curDateIdx)) changed.add(addr);
  }
  return changed;
}

function addressVisibleInFocus(addr, focusAddrs) {
  if (!focusAddrs) return true;
  if (focusAddrs.has(addr)) return true;
  for (const changed of focusAddrs) {
    if (changed.startsWith(addr + '/')) return true;
  }
  return false;
}

function changeKindAtSelectedDate(addr) {
  if (familyOriginPoint) return 'added';
  if (curDateIdx < 0 || (curDateIdx === 0 && !initialStateAvailable)) return '';
  const events = changeIndex().get(addr) || [];
  const today = events.filter(e => e.idx === curDateIdx);
  if (today.some(e => e.kind === 'removed')) {
    return removalReason(addr, curDateIdx) === 'expiry' ? 'expired' : 'removed';
  }
  if (today.some(e => e.kind === 'added')) return 'added';
  if (today.some(e => e.kind === 'changed')) return 'changed';
  return '';
}

function changeKindLabel(kind) {
  if (kind === 'added') return tr('insertedTag');
  if (kind === 'expired') return tr('expiredTag');
  if (kind === 'removed') return tr('removedTag');
  return tr('changedTag');
}

function toggleFocusChangesOnly() {
  focusChangesOnly = !focusChangesOnly;
  updateFocusChangesToggle();
  if (mode === 'law') renderLaw({ preserveScroll: true });
}

function updateFocusChangesToggle() {
  const btn = document.getElementById('focus-changes-toggle');
  if (!btn) return;
  btn.classList.toggle('active', focusChangesOnly);
  btn.setAttribute('aria-pressed', focusChangesOnly ? 'true' : 'false');
  btn.title = changedAddrs.size
    ? (focusChangesOnly ? tr('focusChangedActiveTip') : tr('focusChangedTip'))
    : tr('focusChangedNoneTip');
}

function focusChangedContext() {
  if (focusChangesOnly) {
    focusChangesOnly = false;
    updateFocusChangesToggle();
    renderLaw({ preserveScroll: true });
  }
  const changed = addressesChangedAtSelectedDate();
  const absent = entirelyAbsentAddrs();
  document.querySelectorAll('#doc .node').forEach(n => {
    if (!n.querySelector(':scope > .node-body')) return;
    const addr = n.dataset.addr || '';
    if (!addressVisibleInFocus(addr, changed)) {
      toggleCollapse(n, true);
      return;
    }
    if (absent.has(addr)) {
      expandedAddrs.delete(addr);
      collapsedAddrs.delete(addr);
      applyCollapseDom(n, true);
      return;
    }
    toggleCollapse(n, false);
  });
}

// Find-in-page reveal of hidden="until-found" content: expand ancestors.
document.addEventListener('beforematch', (e) => {
  let el = e.target;
  while (el && el !== document.body) {
    if (el.classList && el.classList.contains('node') && el.classList.contains('collapsed')) {
      toggleCollapse(el, false);
    }
    if (el.hasAttribute && el.hasAttribute('hidden')) el.removeAttribute('hidden');
    el = el.parentElement;
  }
});

// =====================================================================
// TOC + scroll-spy (left minimap follows main-pane scroll)
// =====================================================================
function buildToc() {
  const tocEl = document.getElementById('toc');
  if (!tocEl) return;
  const tree = buildRenderTree(curLive, curTombstoned);
  const focusAddrs = focusChangesOnly ? addressesChangedAtSelectedDate() : null;
  let html = '<ul class="toc-list">';
  for (const entry of sortedEntries(tree)) {
    if (focusAddrs && !addressVisibleInFocus(entry.addr, focusAddrs)) continue;
    const node = entry.hash ? getBlob(entry.hash) : null;
    const chapterDisplay = displayLabelHeading(entry.addr, node);
    const chLabel = chapterDisplay.label;
    const chHeading = chapterDisplay.heading;
    const chChanged = changedAddrs.has(entry.addr);
    const chTomb = tombstoneInfoForTreeEntry(entry);
    const chDisposition = chTomb ? tombstoneDisposition(entry.addr, chTomb) : null;
    html += `<li class="toc-chapter">`
      + `<a href="#" class="toc-link toc-ch${chChanged ? ' ch-changed' : ''}${chDisposition ? ` toc-tombstone toc-${escAttr(chDisposition.reason)}` : ''}" data-addr="${escAttr(entry.addr)}">`
      + `<span class="toc-num">${escHtml(chLabel)}</span> <span class="toc-h">${escHtml(chHeading)}</span>`
      + tocDispositionHtml(entry.addr, chTomb)
      + `</a>`;
    const childEntries = new Map([...entry.children.values()].map(childEntry => [childEntry.addr, childEntry]));
    const secs = node
      ? structChildren(node, entry.addr)
          .filter(s => s.child.kind === 'section' && s.childAddr)
          .filter(s => !focusAddrs || addressVisibleInFocus(s.childAddr, focusAddrs))
          .map(s => ({ ...s, entry: childEntries.get(s.childAddr) || null }))
      : sortedEntries(entry.children).map(c => ({ child: null, childAddr: c.addr }))
          .filter(c => c.childAddr.includes('section:'))
          .filter(c => !focusAddrs || addressVisibleInFocus(c.childAddr, focusAddrs))
          .map(c => ({ ...c, entry: childEntries.get(c.childAddr) || null }));
    if (secs.length) {
      html += '<ul class="toc-sections">';
      for (const { child, childAddr, entry: childEntry } of secs) {
        // A leaf section (no addressable children) is itself a covering unit, so
        // it carries a content blob but no display_nodes scaffold row. Use that
        // blob for its label+heading; otherwise (a section that only scaffolds
        // deeper covering units) fall back to the display_nodes row.
        const secNode = child || (childEntry && childEntry.hash ? getBlob(childEntry.hash) : null);
        const sectionDisplay = displayLabelHeading(childAddr, secNode);
        const sLabel = sectionDisplay.label;
        const sHeading = sectionDisplay.heading;
        const sTomb = tombstoneInfoForTreeEntry(childEntry);
        const sDisposition = sTomb ? tombstoneDisposition(childAddr, sTomb) : null;
        html += `<li><a href="#" class="toc-link toc-sec${sDisposition ? ` toc-tombstone toc-${escAttr(sDisposition.reason)}` : ''}" data-addr="${escAttr(childAddr)}" `
          + `data-search="${escAttr((sLabel + ' ' + sHeading).toLowerCase())}">`
          + `<span class="toc-num">${escHtml(sLabel)}</span> <span class="toc-h">${escHtml(sHeading)}</span>`
          + tocDispositionHtml(childAddr, sTomb)
          + `</a></li>`;
      }
      html += '</ul>';
    }
    html += '</li>';
  }
  html += '</ul>';
  tocEl.innerHTML = html;
  tocEl.querySelectorAll('.toc-link').forEach(a => {
    a.addEventListener('click', (e) => { e.preventDefault(); jumpToAddr(a.dataset.addr); });
  });
  const panel = document.getElementById('toc-panel');
  if (panel && !panel.dataset.hoverWired) {
    panel.dataset.hoverWired = '1';
    panel.addEventListener('mouseenter', () => { spy.hover = true; });
    panel.addEventListener('mouseleave', () => { spy.hover = false; });
  }
}

function tocDispositionHtml(addr, info) {
  if (!info) return '';
  const disposition = tombstoneDisposition(addr, info);
  return ` <span class="toc-status toc-status-${escAttr(disposition.reason)}">${escHtml(disposition.label)}</span>`;
}

const spy = { observer: null, visible: new Set(), current: null, hover: false, suppressUntil: 0 };

function setupScrollSpy() {
  if (spy.observer) spy.observer.disconnect();
  spy.visible = new Set();
  spy.current = null;
  spy.observer = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) spy.visible.add(e.target);
      else spy.visible.delete(e.target);
    }
    updateSpyCurrent();
  }, { rootMargin: '-120px 0px -55% 0px', threshold: 0 });
  document.querySelectorAll('#doc .node-row.spyable').forEach(r => spy.observer.observe(r));
}

function updateSpyCurrent() {
  let best = null, bestTop = Infinity;
  for (const el of spy.visible) {
    const t = el.getBoundingClientRect().top;
    if (t < bestTop) { bestTop = t; best = el; }
  }
  if (!best) {
    // No row inside the observer band — the reader is inside a long section
    // (rows are sparser than the band) or at initial load. The current unit
    // is the LAST row above the reading line.
    let lastAbove = null;
    for (const r of document.querySelectorAll('#doc .node-row.spyable')) {
      if (r.getBoundingClientRect().top < 140) lastAbove = r;
      else { if (!lastAbove) lastAbove = r; break; } // before the first row: take it
    }
    best = lastAbove;
  }
  if (!best) return;
  const addr = best.dataset.addr;
  if (addr === spy.current) return;
  spy.current = addr;
  document.querySelectorAll('#toc .toc-link.current').forEach(x => x.classList.remove('current'));
  let link = document.querySelector(`#toc .toc-link[data-addr="${cssEsc(addr)}"]`);
  if (!link) { // deeper than TOC granularity → mark nearest TOC ancestor
    const segs = addr.split('/');
    for (let i = segs.length - 1; i >= 1 && !link; i--) {
      link = document.querySelector(`#toc .toc-link[data-addr="${cssEsc(segs.slice(0, i).join('/'))}"]`);
    }
  }
  if (link) {
    link.classList.add('current');
    if (!spy.hover && Date.now() > spy.suppressUntil) {
      link.scrollIntoView({ block: 'nearest' });
    }
  }
}

// Pixel-stable scroll anchoring across re-renders (date scrubs): anchor on the
// topmost visible addressed element and restore its exact viewport offset, so
// the text the reader is looking at does not move even when content above it
// is added or removed.
function captureScrollAnchor() {
  const doc = document.getElementById('doc');
  if (!doc) return null;
  const r = doc.getBoundingClientRect();
  const topbar = document.getElementById('topbar');
  const y = Math.max((topbar ? topbar.getBoundingClientRect().bottom : 0) + 10, r.top + 1);
  if (y > r.bottom) return null; // document entirely above the fold line
  const x = r.left + Math.min(r.width / 2, 320);
  let el = document.elementFromPoint(x, y);
  el = el && el.closest ? el.closest('#doc [data-addr]') : null;
  if (!el) return null;
  return { addr: el.dataset.addr, top: el.getBoundingClientRect().top };
}

function restoreScrollAnchor(anchor) {
  if (!anchor) return;
  let el = document.querySelector(`#doc [data-addr="${cssEsc(anchor.addr)}"]`);
  if (!el) { // the anchored unit no longer exists at this date — nearest ancestor
    const segs = anchor.addr.split('/');
    for (let i = segs.length - 1; i >= 1 && !el; i--) {
      el = document.querySelector(`#doc [data-addr="${cssEsc(segs.slice(0, i).join('/'))}"]`);
    }
  }
  if (!el) return;
  const delta = el.getBoundingClientRect().top - anchor.top;
  if (delta) window.scrollBy(0, delta);
  spy.suppressUntil = Date.now() + 600;
}

// Extra breathing room below the sticky topbar when jumping to a provision.
const JUMP_SCROLL_OFFSET_PX = 100;
let jumpHighlightTimer = null;

function captureJumpSource(clickEl) {
  const host = clickEl && clickEl.closest('#doc [data-addr]');
  if (!host || !host.dataset.addr) return null;
  return { fromAddr: host.dataset.addr, fromScrollY: window.scrollY };
}

function pushInternalJumpBack(source, toAddr, surfaceText) {
  if (!source || !source.fromAddr || !toAddr) return;
  const resolvedTo = resolveRenderedAddr(toAddr);
  const to = resolvedTo.addr || toAddr;
  if (source.fromAddr === to) return;
  const top = internalJumpStack[internalJumpStack.length - 1];
  if (top && top.fromAddr === source.fromAddr && top.toAddr === to) return;
  internalJumpStack.push({
    fromAddr: source.fromAddr,
    fromScrollY: source.fromScrollY,
    surfaceText: String(surfaceText || '').trim(),
    toAddr: to,
  });
  if (internalJumpStack.length > 12) internalJumpStack.shift();
  updateInternalBackBar();
}

function clearInternalJumpStack() {
  internalJumpStack = [];
  updateInternalBackBar();
}

function updateInternalBackBar() {
  const bar = document.getElementById('internal-backbar');
  if (!bar) return;
  const frame = internalJumpStack[internalJumpStack.length - 1];
  const show = !!(frame && mode === 'law');
  bar.hidden = !show;
  if (!show) return;
  const lbl = document.getElementById('internal-back-lbl');
  const meta = document.getElementById('internal-back-meta');
  const btn = document.getElementById('internal-back-btn');
  const backTxt = tr('internalBackTo', prettyAddr(frame.fromAddr));
  if (lbl) lbl.textContent = backTxt;
  if (btn) btn.title = backTxt;
  if (meta) {
    const via = frame.surfaceText;
    meta.textContent = via
      ? tr('internalBackVia', via.length > 72 ? via.slice(0, 69) + '…' : via)
      : tr('internalBackAt', prettyAddr(frame.toAddr));
  }
}

function wireInternalBackBar() {
  const btn = document.getElementById('internal-back-btn');
  const dismiss = document.getElementById('internal-back-dismiss');
  if (btn) btn.addEventListener('click', followInternalJumpBack);
  if (dismiss) dismiss.addEventListener('click', clearInternalJumpStack);
}

function followInternalJumpBack() {
  const frame = internalJumpStack.pop();
  updateInternalBackBar();
  if (!frame) return;
  ensureLawView();
  selectedAddress = frame.fromAddr;
  removeInlinePanel();
  spy.suppressUntil = Date.now() + 1500;
  if (typeof frame.fromScrollY === 'number') {
    window.scrollTo({ top: Math.max(0, frame.fromScrollY), behavior: 'auto' });
  } else {
    jumpToAddr(frame.fromAddr, { internal: true });
  }
  const resolved = resolveRenderedAddr(frame.fromAddr);
  highlightJumpTargets(resolved.addr || frame.fromAddr, resolved);
  if (!suppressHashUpdate) updateHash();
}

function clearJumpHighlight() {
  if (jumpHighlightTimer) { clearTimeout(jumpHighlightTimer); jumpHighlightTimer = null; }
  document.querySelectorAll('#doc .jump-highlight').forEach(el => el.classList.remove('jump-highlight'));
}

function highlightJumpTargets(targetAddr, resolved) {
  clearJumpHighlight();
  if (!targetAddr) return;
  const nodes = document.querySelectorAll(
    `#doc .pblock[data-addr="${cssEsc(targetAddr)}"], #doc .node[data-addr="${cssEsc(targetAddr)}"]`,
  );
  if (nodes.length) {
    for (const el of nodes) el.classList.add('jump-highlight');
  } else if (resolved && resolved.el) {
    const host = resolved.el.closest('.pblock[data-addr], .node[data-addr]') || resolved.el;
    host.classList.add('jump-highlight');
  }
  jumpHighlightTimer = setTimeout(clearJumpHighlight, 2600);
}

function scrollToJumpTarget(el, opts) {
  if (!el) return;
  const topbar = document.getElementById('topbar');
  const topbarBottom = topbar ? topbar.getBoundingClientRect().bottom : 0;
  const offset = topbarBottom + JUMP_SCROLL_OFFSET_PX;
  const rect = el.getBoundingClientRect();
  const targetY = window.scrollY + rect.top - offset;
  const instant = !!(opts && opts.instant);
  const dist = Math.abs(rect.top - offset);
  const behavior = instant ? 'auto' : (dist > 2500 ? 'auto' : 'smooth');
  window.scrollTo({ top: Math.max(0, targetY), behavior });
}

function jumpToAddr(addr, opts) {
  const internal = !!(opts && opts.internal);
  const resolved = resolveRenderedAddr(addr);
  const targetAddr = resolved.addr || addr;
  if (!targetAddr) return null;
  const segs = targetAddr.split('/');
  for (let i = 1; i <= segs.length; i++) {
    const a = segs.slice(0, i).join('/');
    const n = document.querySelector(`#doc .node[data-addr="${cssEsc(a)}"]`);
    if (n && n.classList.contains('collapsed')) toggleCollapse(n, false);
  }
  const scrollEl = scrollTargetForAddr(targetAddr, resolved);
  if (scrollEl) {
    spy.suppressUntil = Date.now() + 1500;
    scrollToJumpTarget(scrollEl, { instant: internal });
    if (internal) highlightJumpTargets(targetAddr, resolved);
    else {
      scrollEl.classList.add('flash');
      setTimeout(() => scrollEl.classList.remove('flash'), 1200);
    }
  }
  return { addr: targetAddr, el: scrollEl };
}

function filterToc(qstr) {
  const norm = qstr.trim().toLowerCase();
  document.querySelectorAll('#toc .toc-sections li').forEach(li => {
    const a = li.querySelector('.toc-sec');
    const hay = a ? (a.dataset.search || '') : '';
    li.style.display = (!norm || hay.includes(norm)) ? '' : 'none';
  });
  document.querySelectorAll('#toc .toc-chapter').forEach(ch => {
    const chLink = ch.querySelector('.toc-ch');
    const chTxt = chLink ? chLink.textContent.toLowerCase() : '';
    const anySec = [...ch.querySelectorAll('.toc-sections li')].some(li => li.style.display !== 'none');
    ch.style.display = (!norm || chTxt.includes(norm) || anySec) ? '' : 'none';
  });
}
function jumpFirstTocMatch() {
  const first = [...document.querySelectorAll('#toc .toc-sec, #toc .toc-ch')]
    .find(a => a.offsetParent !== null);
  if (first) jumpToAddr(first.dataset.addr);
}

// =====================================================================
// Derived per-provision version trail (the localization layer)
// =====================================================================
// For ANY addressable node — independent of the coverage granularity —
// walk all change dates, extract the node from the hash-checked fold, and group
// consecutive dates with identical subtree fingerprints into versions. This is
// DERIVED localization over hash-checked states (labelled as such in the UI when
// the coverage granularity is coarser than the requested address).
function versionTrail(addr) {
  const folds = allFolds();
  const versions = [];
  // The original body is a replay baseline, not a dated checkpoint. Keep it as
  // an explicit history entry even when it is byte-identical to the first
  // displayed fold: the history view is also the place where a reader can see
  // the original act as a complete "everything added" version. This is a
  // presentation-only origin entry; it never becomes an in-force date and is
  // deliberately excluded from amendment counts/lifecycle ticks below.
  if (initialStateAvailable && changeDates.length) {
    // Use the first date's exported scaffold metadata when the baseline is
    // subsection-granular and this history address is an ancestor. The date is
    // presentation metadata only; the baseline content still comes solely
    // from ``initial_state`` blobs.
    const baseNode = nodeAtAddress(initialLive, addr, changeDates[0]);
    const baseFp = baseNode ? subtreeFingerprint(baseNode) : '';
    if (baseNode) {
      versions.push({
        baseline: true,
        startIdx: -1,
        endIdx: -1,
        node: baseNode,
        fp: baseFp,
        present: true,
      });
    }
  }
  let prevFp = null;
  for (let i = 0; i < changeDates.length; i++) {
    const d = changeDates[i];
    const node = nodeAtAddress(folds[d].live, addr, d);
    const fp = node ? subtreeFingerprint(node) : '';
    if (i === 0 || fp !== prevFp) {
      versions.push({ baseline: false, startIdx: i, endIdx: i, node, fp, present: !!node });
    } else {
      versions[versions.length - 1].endIdx = i;
    }
    prevFp = fp;
  }
  // Drop a leading "absent" pseudo-version (provision not yet enacted).
  while (versions.length && !versions[0].present && versions.length > 1) versions.shift();
  return versions;
}

// ---- per-provision change index (derived, computed once per statute) ----
// addr -> ordered events [{idx, kind}] (kind: added | changed | removed) over
// the change dates. Computed by walking consecutive hash-checked folds and
// recursively comparing the addressable nodes of each changed covering unit
// (and, for new exports, the explicit original replay baseline). Powers the change badges,
// the per-provision lifecycle strips, and the derived ghost tombstones.
function changeIndex() {
  if (changeIdxCache) return changeIdxCache;
  if (changeIdxPartial) return changeIdxPartial;
  const built = new Map();
  if (!changeDates.length || !changeDates[0]) {
    changeIdxCache = built;
    return changeIdxCache;
  }
  let folds;
  let foldedCount = changeDates.length;
  try {
    folds = allFolds();
    laterFoldFailure = null;
  } catch (err) {
    // The all-dates memo was not published. Keep badge events for dates that
    // fold, and remember the later failure so the law pane does not omit them
    // with no trace. Do not cache this index as a complete timeline.
    laterFoldFailure = err;
    folds = {};
    foldedCount = 0;
    for (const d of changeDates) {
      try {
        folds[d] = foldAt(d);
        foldedCount += 1;
      } catch (e) {
        laterFoldFailure = e;
        break;
      }
    }
    if (!foldedCount) throw laterFoldFailure;
  }
  const liveAt = (i) => {
    const fold = folds[changeDates[i]];
    if (!fold || !fold.live) {
      throw new Error(
        `incomplete fold memo at ${changeDates[i]} — refusing to drop change badges`);
    }
    return fold.live;
  };
  const push = (addr, idx, kind) => {
    let l = built.get(addr);
    if (!l) { l = []; built.set(addr, l); }
    const last = l[l.length - 1];
    if (last && last.idx === idx) {
      if (kind !== 'changed') last.kind = kind; // added/removed dominate
      return;
    }
    l.push({ idx, kind });
  };
  const pushWithAncestors = (addr, idx, kind) => {
    const parts = String(addr || '').split('/').filter(Boolean);
    let path = '';
    for (let i = 0; i < parts.length; i++) {
      path = path ? `${path}/${parts[i]}` : parts[i];
      push(path, idx, i === parts.length - 1 ? kind : 'changed');
    }
  };
  const markAllAddressable = (node, addr, idx, kind) => {
    pushWithAncestors(addr, idx, kind);
    for (const { child, childAddr } of structChildren(node, addr)) {
      if (childAddr) markAllAddressable(child, childAddr, idx, kind);
    }
  };
  const compare = (addr, nA, nB, idx) => {
    if (!nA && !nB) return;
    if (!nA) { markAllAddressable(nB, addr, idx, 'added'); return; }
    if (!nB) { markAllAddressable(nA, addr, idx, 'removed'); return; }
    if (subtreeFingerprint(nA) === subtreeFingerprint(nB)) return;
    pushWithAncestors(addr, idx, 'changed');
    const kidsA = new Map();
    const kidsB = new Map();
    for (const row of structChildren(nA, addr)) {
      if (row.childAddr) kidsA.set(row.childAddr, row.child);
    }
    for (const row of structChildren(nB, addr)) {
      if (row.childAddr) kidsB.set(row.childAddr, row.child);
    }
    for (const ca of new Set([...kidsA.keys(), ...kidsB.keys()])) {
      compare(ca, kidsA.get(ca) || null, kidsB.get(ca) || null, idx);
    }
  };
  // Compare the first dated fold with the explicit original replay baseline when
  // one is available. Only the changed subtrees receive idx-0 events; unchanged
  // original provisions remain genuinely baseline. Legacy DBs without the
  // baseline retain their old "first checkpoint is baseline" interpretation.
  const live0 = liveAt(0);
  if (initialStateAvailable) {
    const base = initialLive;
    for (const key of new Set([...base.keys(), ...live0.keys()])) {
      if (base.get(key) === live0.get(key)) continue;
      compare(
        key,
        base.has(key) ? getBlob(base.get(key)) : null,
        live0.has(key) ? getBlob(live0.get(key)) : null,
        0,
      );
    }
  } else {
    for (const [key, h] of live0) {
      const n = getBlob(h);
      if (n) markAllAddressable(n, key, 0, 'added');
    }
  }
  for (let i = 1; i < foldedCount; i++) {
    const a = liveAt(i - 1);
    const b = liveAt(i);
    for (const key of new Set([...a.keys(), ...b.keys()])) {
      if (a.get(key) === b.get(key)) continue;
      compare(key,
        a.has(key) ? getBlob(a.get(key)) : null,
        b.has(key) ? getBlob(b.get(key)) : null, i);
    }
  }
  if (laterFoldFailure) {
    changeIdxPartial = built;
    return changeIdxPartial;
  }
  changeIdxCache = built;
  return changeIdxCache;
}

function removalReasonForTransition(t) {
  return String((t && t.legal_op_kind) || '').split(',').includes('expiry')
    ? 'expiry' : 'repeal';
}

// Was a removal at changeDates[idx] a scheduled fixed-term expiry or a repeal?
function removalReason(addr, idx) {
  const ts = transitionsFor(addr, changeDates[idx]);
  return ts.some(t => removalReasonForTransition(t) === 'expiry') ? 'expiry' : 'repeal';
}

function tombstoneDisposition(addr, info) {
  const removedIdx = info && info.date ? changeDates.indexOf(info.date) : -1;
  const reason = info && info.reason ? info.reason : (removedIdx >= 0 ? removalReason(addr, removedIdx) : 'repeal');
  const active = removedIdx === curDateIdx;
  const activeClass = active ? (reason === 'expiry' ? ' change-expired' : ' change-removed') : '';
  return {
    reason,
    activeClass,
    label: reason === 'expiry' ? tr('expiredTombstone') : tr('tombstone'),
  };
}

// Badge "3/12" (changes up to the scrubbed date / total over the timeline)
// plus a lifecycle strip on the real time axis: half-height duration bars
// (in force / repealed gap / expired gap) + full-height event ticks (insert /
// amend / repeal / expiry), future events dimmed, current date as a cursor.
// Clicking opens the version history.
function changeBadgeHtml(addr) {
  const events = changeIndex().get(addr) || [];
  // An idx-0 event is a real first-date amendment when the export carries an
  // explicit original baseline. Without that table idx 0 is only legacy
  // first-checkpoint presence and stays out of the lifecycle count.
  const countable = events.filter(e => initialStateAvailable || e.idx > 0);
  if (!countable.length) return '';
  const total = countable.length;
  const upto = countable.filter(e => e.idx <= curDateIdx).length;
  const countTxt = upto === total ? `${total}` : `${upto}/${total}`;
  const { t0, t1 } = axisRange();
  const fx = (i) => ((Date.parse(changeDates[i]) - t0) / (t1 - t0)) * 100;
  const lastIdx = changeDates.length - 1;

  // Presence segments (duration bars).
  let segHtml = '';
  let present = false, segFrom = 0, absentCls = '';
  const emitSeg = (from, to, cls) => {
    const l = fx(from), w = Math.max(fx(to) - l, 0.5);
    segHtml += `<b class="${cls}" style="left:${l.toFixed(2)}%;width:${w.toFixed(2)}%"></b>`;
  };
  for (const e of events) {
    if (e.kind === 'removed') {
      if (present) emitSeg(segFrom, e.idx, 'seg-on');
      present = false; segFrom = e.idx;
      absentCls = removalReason(addr, e.idx) === 'expiry' ? 'seg-exp' : 'seg-rep';
    } else if (!present) {
      if (absentCls) emitSeg(segFrom, e.idx, absentCls);
      present = true; segFrom = e.idx;
    }
  }
  if (present) emitSeg(segFrom, lastIdx, 'seg-on');
  else if (absentCls) emitSeg(segFrom, lastIdx, absentCls);

  // Event ticks.
  let tickHtml = '';
  for (const e of countable) {
    let cls = e.kind === 'added' ? 'tk-add' : 'tk-chg';
    if (e.kind === 'removed') cls = removalReason(addr, e.idx) === 'expiry' ? 'tk-exp' : 'tk-rem';
    if (e.idx > curDateIdx) cls += ' fut';
    const kindTxt = e.kind === 'removed'
      ? opKindLabel(removalReason(addr, e.idx) === 'expiry' ? 'expiry' : 'repeal')
      : opKindLabel(e.kind === 'added' ? 'insert' : 'replace');
    tickHtml += `<i class="${cls}" style="left:${fx(e.idx).toFixed(2)}%" title="${escAttr(`${changeDates[e.idx]} — ${kindTxt}`)}"></i>`;
  }
  const cursor = `<u class="strip-cursor" style="left:${fx(curDateIdx).toFixed(2)}%"></u>`;
  return `<button class="chg-badge" data-addr="${escAttr(addr)}" title="${escAttr(tr('stripTip'))}">`
    + `<span class="chg-count">${escHtml(countTxt)}</span>`
    + `<span class="chg-strip">${segHtml}${tickHtml}${cursor}</span></button>`;
}

// ---- derived ghost tombstones (repealed/expired units shown in place) ----
// parent addr -> [{addr, removedIdx}] for units absent at the selected date
// whose history shows they existed earlier (Finlex renders these as
// "54 a § on kumottu L:lla …" lines; silent disappearance hides law).
let ghostsByParent = null;
let ghostsDateIdx = -1;
function ghostMap() {
  if (ghostsByParent && ghostsDateIdx === curDateIdx) return ghostsByParent;
  const built = new Map();
  for (const [addr, events] of changeIndex()) {
    let last = null;
    for (const e of events) { if (e.idx <= curDateIdx) last = e; else break; }
    if (!last || last.kind !== 'removed') continue;
    const cut = addr.lastIndexOf('/');
    if (cut < 0) continue; // top-level covering tombstones are tracked by the fold
    const parent = addr.slice(0, cut);
    let l = built.get(parent);
    if (!l) { l = []; built.set(parent, l); }
    l.push({ addr, removedIdx: last.idx });
  }
  ghostsByParent = built;
  ghostsDateIdx = curDateIdx;
  return ghostsByParent;
}

function ghostHtml(g) {
  const date = changeDates[g.removedIdx];
  const ts = transitionsFor(g.addr, date);
  const t = ts.length ? ts[ts.length - 1] : null;
  return proseTombstoneHtml(
    g.addr,
    {
      date,
      source_id: t && t.source_id ? t.source_id : '',
      reason: removalReason(g.addr, g.removedIdx),
    },
    { extraClass: 'ghost-line', changeBadge: true },
  );
}

// Transitions on `date` whose target is related to `addr` (equal, ancestor or
// descendant) — the hash-checked provenance for a derived version boundary.
function transitionsFor(addr, date) {
  return transitions.filter(t => {
    if (t.effective_date !== date) return false;
    const ta = t.target_address;
    return ta === addr || addr.startsWith(ta + '/') || ta.startsWith(addr + '/');
  }).sort((a, b) => a.sequence - b.sequence);
}

function certCoarserThan(addr) {
  const recorded = new Set(transitions.map(t => t.target_address));
  if (recorded.has(addr)) return false;
  return addr.split('/').length > 1;
}

// ---- diff payload registry (lazy <details> rendering) ----
let diffSeq = 0;
const diffPayloads = new Map(); // id -> {preTxt, postTxt} | {structured, addr, preNode, postNode}
function registerDiff(payload) {
  const id = `dp${++diffSeq}`;
  diffPayloads.set(id, payload);
  return id;
}
function diffDetailsTag(id, open) {
  return `<details class="diff" data-diff-id="${id}"${open ? ' open' : ''}>`
    + `<summary>${escHtml(tr('showDiff'))}</summary>`
    + `<div class="diff-body"></div></details>`;
}
function diffDetailsHtml(preTxt, postTxt, open) {
  return diffDetailsTag(registerDiff({ preTxt, postTxt }), open);
}
// Structured (hierarchically localized) node diff: decomposed into the changed
// addressable sub-provisions on render, never one flat wall of text.
function diffNodeDetailsHtml(addr, preNode, postNode, open) {
  return diffDetailsTag(registerDiff({ structured: true, addr, preNode, postNode }), open);
}
function wireDiffDetails(root) {
  root.querySelectorAll('details.diff').forEach(d => {
    const render = () => {
      if (d.dataset.rendered) return;
      const p = diffPayloads.get(d.dataset.diffId);
      if (!p) return;
      d.querySelector('.diff-body').innerHTML = p.structured
        ? structuredDiffHtml(p.addr, p.preNode, p.postNode)
        : diffBlockHtml(p.preTxt, p.postTxt);
      d.dataset.rendered = '1';
    };
    if (d.open) render();
    d.addEventListener('toggle', () => { if (d.open) render(); });
  });
}

function structuredDiffHtml(addr, preNode, postNode) {
  const changes = [];
  descendCompare(addr, preNode, postNode, changes);
  if (!changes.length) return diffBlockHtml(nodeToText(preNode), nodeToText(postNode));
  changes.sort((a, b) => addrCompare(a.addr, b.addr));
  if (changes.length === 1 && changes[0].addr === addr) {
    return changeEntryDiffHtml(changes[0]);
  }
  let html = '<div class="sdiff">';
  for (const c of changes) {
    html += `<div class="sdiff-item">`
      + `<div class="sdiff-head"><span class="op-kind vk-${c.kind}">${escHtml(changeKindLabel(c.kind))}</span> `
      + `<span class="sdiff-addr">${escHtml(prettyAddr(c.addr))}</span></div>`
      + changeEntryDiffHtml(c)
      + `</div>`;
  }
  html += '</div>';
  return html;
}

// Diff body for one localized change entry. Wholly inserted/removed units
// render as STRUCTURED prose (per-momentti/kohta blocks with labels), never
// one flat slab of section text; in-place changes get the word diff.
function changeEntryDiffHtml(c) {
  if (c.kind === 'added' || c.kind === 'removed') {
    const node = c.kind === 'added' ? c.nodeB : c.nodeA;
    const lbl = c.kind === 'added' ? tr('newContent') : tr('removedContent');
    const cls = c.kind === 'added' ? 'post' : 'pre';
    return `<div class="diff-stack"><div class="diff-side"><div class="diff-lbl">${escHtml(lbl)}</div>`
      + `<div class="diff-box ${cls}">${nodeProseHtml(node, c.addr)}</div></div></div>`;
  }
  return diffBlockHtml(nodeToText(c.nodeA), nodeToText(c.nodeB));
}

// Structured prose for a whole unit: own text, then each addressable child
// as a labelled block, recursively.
function nodeProseHtml(node, addr) {
  if (!node) return '';
  const kids = structChildren(node, addr);
  const own = inlineContent(node).map(s => escHtml(s.text)).join(' ');
  const isRow = ROW_KINDS.has(node.kind);
  if (!kids.length && !isRow) return own || escHtml(nodeToText(node));
  const heading = nodeHeading(node);
  let html = '';
  if (isRow) {
    const label = kindLabel(node, 0);
    html += `<div class="dp-node kind-${escAttr(node.kind)}" data-addr="${escAttr(addr)}">`
      + `<div class="dp-row"><span class="dp-node-label">${escHtml(label)}</span>`;
    if (heading) html += `<span class="dp-node-heading">${escHtml(heading)}</span>`;
    html += `</div>`;
    if (own) html += `<p class="dp-text">${own}</p>`;
  } else {
    if (heading) html += `<div class="dp-head">${escHtml(kindLabel(node, 0))} ${escHtml(heading)}</div>`;
    if (own) html += `<p class="dp-text">${own}</p>`;
  }
  for (const { child, ordinal, childAddr } of kids) {
    const labelOrdinal = childAddr ? ordinal : '';
    if (ROW_KINDS.has(child.kind)) {
      html += nodeProseHtml(child, childAddr);
    } else {
      html += `<div class="dp-block"><span class="dp-lbl">${escHtml(kindLabel(child, labelOrdinal))}</span> ${nodeProseHtml(child, childAddr)}</div>`;
    }
  }
  if (isRow) html += `</div>`;
  return html;
}

// ---- history panel rendering (inline under the clicked provision) ----
function historyHtml(addr) {
  const trail = versionTrail(addr);
  const presentVersions = trail.filter(v => v.present);
  let html = `<div class="hist-head">`
    + `<span class="hist-addr">${escHtml(prettyAddr(addr))}</span>`
    + `<span class="hist-addr-raw">${escHtml(addr)}</span>`
    + `<button class="cite-btn copy-text" type="button">${escHtml(tr('copyText'))}</button>`
    + `<button class="cite-btn copy-cite" type="button">${escHtml(tr('copyCite'))}</button>`
    + `<button class="cite-btn copy-link" type="button">${escHtml(tr('copyLink'))}</button>`
    + `<span class="cite-status"></span>`
    + `<button class="cite-btn hist-close" type="button">${escHtml(tr('historyClose'))}</button>`
    + `</div>`;

  if (certCoarserThan(addr)) {
    const g = tr({ chapter: 'granChapter', section: 'granSection', subsection: 'granSubsection' }[metaInfo.coverageGranularity] || 'granChapter');
    html += `<p class="hist-derived-note">${escHtml(tr('derivedNote', g))}</p>`;
  }

  html += evidenceListHtml(evidenceRelatedToAddress(addr), tr('evidenceForProvision'));

  if (!trail.some(v => v.present)) {
    html += `<p class="muted-empty">${escHtml(tr('historyEmpty'))}</p>`;
    return html;
  }

  // With an explicit baseline, an address that is absent from that baseline
  // was inserted by the first dated amendment; it must not inherit the
  // "original act" label merely because its first visible version is at idx 0.
  // Legacy exports have no baseline witness, so retain their historical label.
  const baselineNode = initialStateAvailable && changeDates.length
    ? nodeAtAddress(initialLive, addr, changeDates[0]) : null;
  const firstVersionCanBeOriginal = !initialStateAvailable || Boolean(baselineNode);
  let prevPresentNode = null;
  let verIdx = 0;
  const nPresent = presentVersions.length;
  for (const v of trail) {
    const isBaseline = Boolean(v.baseline);
    const startDate = isBaseline ? null : changeDates[v.startIdx];
    const endIdx = v.endIdx;
    const endDate = isBaseline
      ? (changeDates[0] || null)
      : (endIdx + 1 < changeDates.length ? changeDates[endIdx + 1] : null);
    const isCurrent = !isBaseline && curDateIdx >= v.startIdx && curDateIdx <= v.endIdx;
    const isFuture = !isBaseline && v.startIdx > curDateIdx;

    if (isBaseline) {
      verIdx += 1;
      html += `<div class="change baseline">`
        + `<div class="change-date"><span class="baseline-label">${escHtml(tr('baselineVersion'))}</span>`
        + ` <span class="ver-tag">${escHtml(tr('versionN', verIdx, nPresent))}</span>`
        + ` <span class="ver-tag">${escHtml(tr('originalAct'))}</span>`
        + ` <span class="validity-inline">${escHtml(tr('baselineOnly'))}</span>`
        + `</div>`;
      // The origin is rendered as a complete insertion for this history
      // projection. It is not an amendment operation and carries no dated
      // replay authority; the explicit origin class keeps that distinction
      // visible while making the reader's requested "everything added"
      // interpretation unambiguous.
      html += `<div class="change-op origin-op"><span class="op-kind op-origin">${escHtml(tr('originAdded'))}</span></div>`;
      html += diffNodeDetailsHtml(addr, null, v.node, /*open*/ false);
      prevPresentNode = v.node;
      html += `</div>`;
      continue;
    }

    if (!v.present) {
      html += `<div class="change tomb-window${isCurrent ? ' applies' : ''}">`
        + `<div class="change-date">${escHtml(startDate)}–${escHtml(endDate || '—')} <em>${escHtml(tr('repealedWindow'))}</em></div>`;
      // The removal must never be unexplained: show what caused it — a repeal,
      // or a temporary act's scheduled expiry — with the act's provenance.
      const reason = removalReason(addr, v.startIdx);
      html += `<div class="change-op"><span class="op-kind${reason === 'expiry' ? ' op-exp' : ''}">${escHtml(opKindLabel(reason === 'expiry' ? 'expiry' : 'repeal'))}</span></div>`;
      const ts = transitionsFor(addr, startDate);
      const tSrc = ts.find(t => t.source_id) || ts[ts.length - 1];
      if (tSrc) html += provenanceHtml(tSrc);
      html += evidenceListHtml(evidenceForChange(addr, startDate, tSrc ? tSrc.source_id : ''), tr('evidenceForChange'));
      html += `</div>`;
      prevPresentNode = null; // diff after a repeal window compares to nothing
      continue;
    }

    verIdx += 1;
    const changeAtDate = (changeIndex().get(addr) || [])
      .some(e => e.idx === v.startIdx);
    const ts = (changeAtDate || v.startIdx > 0) ? transitionsFor(addr, startDate) : [];
    const cls = isCurrent ? 'applies' : (isFuture ? 'future' : '');
    html += `<div class="change ${cls}">`;
    html += `<div class="change-date">${escHtml(tr('effectiveOn'))} ${escHtml(startDate)}`
      + ` <span class="validity-inline">${escHtml(tr('inForce'))} ${escHtml(startDate)}–${escHtml(endDate || '—')}</span>`
      + ` <span class="ver-tag">${escHtml(tr('versionN', verIdx, nPresent))}</span>`
      + (v.startIdx === 0 && firstVersionCanBeOriginal && !trail.some(x => x.baseline)
        ? ` <span class="ver-tag">${escHtml(tr('originalAct'))}</span>` : '')
      + (isCurrent ? ` <span class="cur-tag">${escHtml(tr('currentVersion'))}</span>` : '')
      + (isFuture ? ` <span class="future-tag">${escHtml(tr('futureTag'))}</span>` : '')
      + `</div>`;
    // The op kind shown is THIS node's own change (derived from the trail),
    // not the aggregated kinds of the whole hash-checked transition — opening a
    // single momentti must not announce its chapter's unrelated ops. The raw
    // machine summary (addresses, brackets) is deliberately not rendered; the
    // localized diff below shows what actually changed.
    if (v.startIdx > 0 || changeAtDate) {
      const kind = prevPresentNode ? 'replace' : 'insert';
      html += `<div class="change-op"><span class="op-kind">${escHtml(opKindLabel(kind))}</span></div>`;
    }
    const tSrc = ts.find(t => t.source_id) || ts[ts.length - 1];
    if (tSrc) html += provenanceHtml(tSrc);
    html += evidenceListHtml(evidenceForChange(addr, startDate, tSrc ? tSrc.source_id : ''), tr('evidenceForChange'));
    html += diffNodeDetailsHtml(addr, prevPresentNode, v.node, /*open*/ isCurrent);
    prevPresentNode = v.node;
    html += `</div>`;
  }
  return html;
}

function wireHistory(container, addr) {
  wireDiffDetails(container);
  const cs = container.querySelector('.cite-status');
  const cb = container.querySelector('.copy-cite');
  const cl = container.querySelector('.copy-link');
  const ct = container.querySelector('.copy-text');
  if (ct) ct.addEventListener('click', () => copyToClip(provisionCopyText(addr), cs, tr('textCopied')));
  if (cb) cb.addEventListener('click', () => copyToClip(citationText(addr), cs, tr('citeCopied')));
  if (cl) cl.addEventListener('click', () => copyToClip(permalinkUrl(addr), cs, tr('linkCopied')));
  const hc = container.querySelector('.hist-close');
  if (hc) hc.addEventListener('click', () => clearSelection());
}

// ---- inline panel under the clicked element ----
function toggleInlineHistory(addr) {
  if (selectedAddress === addr) { clearSelection(); return; }
  selectedAddress = addr;
  // Manual provision pick: the search term no longer applies to this node.
  if (searchHighlight && searchHighlight.addr !== addr) clearSearchHighlight();
  openInlineHistory(addr, /*scroll*/ false);
  if (!suppressHashUpdate) updateHash();
}

function removeInlinePanel() {
  document.querySelectorAll('.inline-history').forEach(p => p.remove());
  document.querySelectorAll('.hist-btn.active').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.hist-anchor').forEach(b => b.classList.remove('hist-anchor'));
}

function openInlineHistory(addr, scroll) {
  removeInlinePanel();
  const resolved = resolveRenderedAddr(addr);
  const targetAddr = resolved.addr || addr;
  const anchor = document.querySelector(`#doc .node[data-addr="${cssEsc(targetAddr)}"]`)
    || document.querySelector(`#doc .pblock[data-addr="${cssEsc(targetAddr)}"]`)
    || resolved.el;
  if (!anchor) return;
  // Make sure the anchor is visible (expand collapsed ancestors).
  let el = anchor.parentElement;
  while (el && el.id !== 'doc') {
    if (el.classList.contains('node') && el.classList.contains('collapsed')) toggleCollapse(el, false);
    el = el.parentElement;
  }
  const panel = document.createElement('div');
  panel.className = 'inline-history';
  panel.innerHTML = `<div class="ih-title">${escHtml(tr('historyTitle'))}</div>` + historyHtml(targetAddr);
  // For outline nodes insert right under the heading row; for prose blocks
  // insert after the block itself.
  const row = anchor.querySelector(':scope > .node-row');
  if (row) row.insertAdjacentElement('afterend', panel);
  else anchor.insertAdjacentElement('afterend', panel);
  wireHistory(panel, targetAddr);
  anchor.classList.add('hist-anchor');
  const btn = document.querySelector(`.hist-btn[data-addr="${cssEsc(targetAddr)}"]`);
  if (btn) btn.classList.add('active');
  if (scroll) {
    spy.suppressUntil = Date.now() + 1500;
    scrollToJumpTarget(scrollTargetForAddr(targetAddr) || row || anchor);
  }
}

function clearSelection() {
  selectedAddress = null;
  if (searchHighlight) clearSearchHighlight();
  removeInlinePanel();
  if (!suppressHashUpdate) updateHash();
}

// =====================================================================
// Provenance + citation helpers
// =====================================================================
function opKindBadges(ts) {
  const kinds = new Set();
  let anyKind = false;
  for (const t of ts) {
    if (t.legal_op_kind) {
      anyKind = true;
      for (const k of String(t.legal_op_kind).split(',')) { const kk = k.trim(); if (kk) kinds.add(kk); }
    }
  }
  if (!anyKind) {
    return `<span class="op-kind op-unknown" title="${escAttr(tr('opUnknownTip'))}">${escHtml(tr('opUnknown'))}</span>`;
  }
  return [...kinds].map(k => `<span class="op-kind">${escHtml(opKindLabel(k))}</span>`).join(' ');
}

function prepWorksHtml(ref) {
  if (!ref) return '';
  const url = J.prepWorksUrl(ref);
  if (!url) return escHtml(ref);
  return `<a href="${escAttr(url)}" target="_blank" rel="noopener">${escHtml(ref)} ↗</a>`;
}

function provenanceHtml(t) {
  const src = sourceById[t.source_id];
  const sourceRef = transitionSourceRef(t);
  if (!src && !sourceRef && !t.source_id) return '';
  let html = `<div class="provenance">`;
  if (src) {
    html += `<div><span class="lbl">${escHtml(tr('amendingAct'))}:</span> `;
    if (src.url) html += `<a href="${escAttr(src.url)}" target="_blank" rel="noopener">${escHtml(src.title || src.canonical_id || t.source_id)}</a>`;
    else html += escHtml(src.title || src.canonical_id || t.source_id);
    if (src.canonical_id) html += ` (${refLink('source', { id: t.source_id }, src.canonical_id)})`;
    if (src.date) html += ` <span class="ann-date">${escHtml(tr('givenDate'))} ${escHtml(src.date)}</span>`;
    html += `</div>`;
  } else if (t.source_id) {
    html += `<div><span class="lbl">${escHtml(tr('amendingAct'))}:</span> ${escHtml(t.source_id)}</div>`;
  }
  if (sourceRef) html += `<div><span class="lbl">${escHtml(tr('prepWorks'))}:</span> ${prepWorksHtml(sourceRef)}</div>`;
  html += `</div>`;
  return html;
}

function copyToClip(text, statusEl, okMsg) {
  const done = () => { if (statusEl) { statusEl.textContent = okMsg; setTimeout(() => statusEl.textContent = '', 2500); } };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => { fallbackCopy(text); done(); });
  } else { fallbackCopy(text); done(); }
}
function fallbackCopy(text) {
  const ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); } catch (e) { /* ignore */ }
  document.body.removeChild(ta);
}

function citationText(address) {
  const vi = validityInterval(curDateIdx);
  const acts = [...new Set(transitionsForAllDates(address).map(t => {
    const s = sourceById[t.source_id];
    return s ? (s.canonical_id || s.source_id) : t.source_id;
  }).filter(Boolean))];
  let out = tr('citation', metaInfo.title, currentStatuteId, prettyAddr(address),
    J.fmtDate(vi.start), vi.end ? J.fmtDate(vi.end) : null, `${curTreeHash.slice(0, 16)}…`);
  if (acts.length) out += `\n${tr('citationActs', acts.join(', '))}`;
  out += `\n${permalinkUrl(address)}`;
  return out;
}
function transitionsForAllDates(addr) {
  return transitions.filter(t => {
    const ta = t.target_address;
    return ta === addr || addr.startsWith(ta + '/') || ta.startsWith(addr + '/');
  });
}

// Plain-text rendering of a provision subtree with momentti/kohta labels, for
// the clipboard "copy text" affordance. Mirrors the on-screen structure (label
// + text per addressable unit), without chips/badges. Depth 0 = the clicked
// node itself; its label is omitted because the copy header carries the address.
function labelledNodeText(node, addr, depth) {
  depth = depth || 0;
  const lines = [];
  const inline = inlineContent(node).map(s => s.text).join(' ').replace(/\s+/g, ' ').trim();
  const ordinal = addr
    ? parseInt((addr.split('/').pop() || '').split(':')[1] || '0', 10)
    : '';
  const lbl = depth === 0 || !addr ? '' : kindLabel(node, ordinal);
  if (inline) lines.push((lbl ? lbl + ' ' : '') + inline);
  else if (lbl) lines.push(lbl);
  for (const { child, childAddr } of structChildren(node, addr)) {
    const sub = labelledNodeText(child, childAddr, depth + 1);
    if (sub) lines.push(sub);
  }
  return lines.join('\n');
}

// "Copy text" payload: the provision as it reads on the selected date, plus a
// provenance footer (same citation + permalink as Copy citation). The opt-in
// counterpart to a raw drag-selection — every copy is self-citing.
function provisionCopyText(address) {
  const node = nodeAtAddress(curLive, address);
  const vi = validityInterval(curDateIdx);
  const body = node ? labelledNodeText(node, address, 0) : '';
  let out = `${prettyAddr(address)}\n${body}`.trim();
  out += `\n\n${tr('citation', metaInfo.title, currentStatuteId, prettyAddr(address),
    J.fmtDate(vi.start), vi.end ? J.fmtDate(vi.end) : null, `${curTreeHash.slice(0, 16)}…`)}`;
  out += `\n${permalinkUrl(address)}`;
  return out;
}

// =====================================================================
// Muutokset (amendment-as-ops) view
// =====================================================================
function amendmentList() {
  const byId = new Map();
  for (const t of transitions) {
    if (!t.source_id) continue;
    const e = byId.get(t.source_id) || { firstDate: t.effective_date, opCount: 0, src: sourceById[t.source_id] || null };
    if (t.effective_date < e.firstDate) e.firstDate = t.effective_date;
    e.opCount += 1;
    byId.set(t.source_id, e);
  }
  return [...byId.entries()]
    .map(([id, v]) => ({ source_id: id, ...v }))
    .sort((a, b) => (a.firstDate < b.firstDate ? -1 : a.firstDate > b.firstDate ? 1 : (a.source_id < b.source_id ? -1 : 1)));
}

function renderAmendments() {
  const view = document.getElementById('view');
  const amendments = amendmentList();
  if (!selectedSourceId && amendments.length) selectedSourceId = amendments[amendments.length - 1].source_id;

  let listHtml = '<ul class="amend-list">';
  for (const a of amendments) {
    const src = a.src;
    const title = src ? (src.title || src.canonical_id || a.source_id) : a.source_id;
    const active = a.source_id === selectedSourceId ? ' active' : '';
    listHtml += `<li class="amend-item${active}" data-src="${escAttr(a.source_id)}">`
      + `<div class="amend-date">${escHtml(a.firstDate)}</div>`
      + `<div class="amend-title">${escHtml(title)}</div>`
      + `<div class="amend-meta">${escHtml(a.source_id)} · ${escHtml(tr('targetings', a.opCount))}</div>`
      + `</li>`;
  }
  listHtml += '</ul>';

  view.innerHTML = `
    <div class="layout layout-amend">
      <div class="panel">
        <h2 class="panel-title">${escHtml(tr('amendList', amendments.length))}</h2>
        ${listHtml}
      </div>
      <div class="panel">
        <h2 class="panel-title">${escHtml(tr('amendWhat'))}</h2>
        <div id="amend-detail"></div>
      </div>
    </div>`;

  for (const li of view.querySelectorAll('.amend-item')) {
    li.addEventListener('click', (e) => {
      if (e.target.closest('a.ref-link')) return;
      selectedSourceId = li.dataset.src;
      for (const x of view.querySelectorAll('.amend-item')) x.classList.toggle('active', x.dataset.src === selectedSourceId);
      renderAmendDetail(selectedSourceId);
    });
  }
  if (selectedSourceId) renderAmendDetail(selectedSourceId);
}

function renderAmendDetail(sourceId) {
  const el = document.getElementById('amend-detail');
  if (!el) return;
  const src = sourceById[sourceId];
  const ops = transitions.filter(t => t.source_id === sourceId).sort((a, b) => a.sequence - b.sequence);
  const effectiveDates = [...new Set(ops.map(o => o.effective_date))].sort();

  let html = `<div class="amend-detail-head">`;
  html += `<div class="amend-detail-title">${escHtml(src ? (src.title || sourceId) : sourceId)}</div>`;
  html += `<div class="amend-detail-meta">`;
  html += `<span><span class="lbl">${escHtml(tr('amendingAct'))}:</span> ${escHtml(sourceId)}</span>`;
  if (src && src.date) html += `<span><span class="lbl">${escHtml(tr('givenDate'))}:</span> ${escHtml(src.date)}</span>`;
  if (effectiveDates.length) {
    html += `<span><span class="lbl">${escHtml(tr('effectiveLbl'))}:</span> `
      + effectiveDates.map(d => changeDates.indexOf(d) >= 0 ? refLink('date', { date: d }) : escHtml(d)).join(', ')
      + `</span>`;
  }
  const sourceRef = transitionSourceRef(ops.find(o => transitionSourceRef(o)));
  if (sourceRef) html += `<span><span class="lbl">${escHtml(tr('prepWorks'))}:</span> ${prepWorksHtml(sourceRef)}</span>`;
  if (src && src.url) html += `<span><span class="lbl">${escHtml(tr('sourceLink'))}:</span> <a href="${escAttr(src.url)}" target="_blank" rel="noopener">↗</a></span>`;
  html += `</div></div>`;
  html += evidenceListHtml(
    evidenceForSource(sourceId),
    tr('evidenceForAmendment'),
    { open: false, className: 'amend-evidence' },
  );

  html += `<div class="op-list">`;
  for (const t of ops) {
    html += `<div class="op-row">`;
    html += `<div class="op-row-head">`;
    html += `${opKindBadges([t])}`;
    html += `<span class="op-addr">${escHtml(prettyAddr(t.target_address))}</span>`;
    html += `<span class="op-eff">${escHtml(t.effective_date)}</span>`;
    html += `</div>`;
    html += evidenceListHtml(evidenceForChange(t.target_address, t.effective_date, sourceId), tr('evidenceForChange'));
    html += localizedOpChangesHtml(t);
    html += `</div>`;
  }
  html += `</div>`;
  el.innerHTML = html;

  el.querySelectorAll('.goto-addr').forEach(a => {
    a.addEventListener('click', (e) => { e.preventDefault(); goToAddrAtDate(a.dataset.addr, a.dataset.date || ''); });
  });
  wireDiffDetails(el);
}

// Hierarchically localized rendering of one hash-checked transition: decompose
// the hash-checked pre/post subtrees into the changed addressable nodes (derived
// localization) and diff each separately — never one flat wall of text.
function localizedOpChangesHtml(t) {
  // v1 hash-checked rows at the first displayed date are empty-seeded. For the
  // human amendment projection, substitute the explicit original baseline
  // only for that before-side diff; the hash-checked fold itself still checks the
  // row's literal empty pre_hash.
  let preNode = t.pre_hash ? getBlob(t.pre_hash) : null;
  if (!t.pre_hash && initialStateAvailable && changeDates[0] === t.effective_date) {
    // A fine-grained baseline may not have an exact blob for a coarser
    // transition target. Reconstruct that target from the baseline covering
    // units (using first-date display metadata only for synthetic ancestors),
    // rather than silently falling back to an all-inserted diff.
    const baselineHash = initialLive.get(t.target_address);
    preNode = baselineHash
      ? getBlob(baselineHash)
      : nodeAtAddress(initialLive, t.target_address, t.effective_date);
  }
  const postNode = (t.post_hash || t.payload_hash) ? getBlob(t.post_hash || t.payload_hash) : null;
  const changes = [];
  descendCompare(t.target_address, preNode, postNode, changes);
  if (!changes.length) {
    return diffDetailsHtml(nodeToText(preNode), nodeToText(postNode), false);
  }
  changes.sort((a, b) => addrCompare(a.addr, b.addr));
  const openAll = changes.length <= 4;
  let html = `<div class="op-changes" title="${escAttr(tr('derivedNote', metaInfo.coverageGranularity))}">`;
  for (const c of changes) {
    html += `<div class="op-change">`
      + `<span class="op-kind vk-${c.kind}">${escHtml(changeKindLabel(c.kind))}</span> `
      + `<a href="#" class="op-change-addr goto-addr" data-addr="${escAttr(c.addr)}" data-date="${escAttr(t.effective_date)}">${escHtml(prettyAddr(c.addr))}</a>`
      + diffNodeDetailsHtml(c.addr, c.nodeA, c.nodeB, openAll)
      + `</div>`;
  }
  html += `</div>`;
  return html;
}

function changeKindLabel(kind) {
  return kind === 'added' ? tr('compareAdded')
    : kind === 'removed' ? tr('compareRemovedKind')
    : tr('compareChangedKind');
}

// =====================================================================
// Diachronic phrase search
// =====================================================================
let blobTextByHash = {};

// Deepest addressable nodes whose text contains the phrase. A phrase spanning
// sibling boundaries falls back to their parent (the deepest node that fully
// contains it).
function deepMatchAddrs(node, addr, phraseLc, out) {
  const kids = structChildren(node, addr);
  let foundDeeper = false;
  for (const { child, childAddr } of kids) {
    if (!nodeToText(child).toLowerCase().includes(phraseLc)) continue;
    foundDeeper = true;
    if (childAddr) deepMatchAddrs(child, childAddr, phraseLc, out);
    else out.add(addr);
  }
  if (!foundDeeper && nodeToText(node).toLowerCase().includes(phraseLc)) out.add(addr);
}

function renderSearch() {
  const view = document.getElementById('view');
  view.innerHTML = `
    <div class="search-wrap panel">
      <h2 class="panel-title">${escHtml(tr('searchTitle'))}</h2>
      <form id="search-form" class="search-form">
        <input type="search" id="search-input" placeholder="${escAttr(tr('searchPlaceholder'))}" autocomplete="off">
        <button type="submit">${escHtml(tr('searchBtn'))}</button>
      </form>
      <p class="search-note">${tr('searchNote')}</p>
      <div id="search-results"></div>
    </div>`;
  const form = document.getElementById('search-form');
  const input = document.getElementById('search-input');
  form.addEventListener('submit', (e) => { e.preventDefault(); runDiachronicSearch(input.value); });
  if (pendingSearchQuery) { input.value = pendingSearchQuery; runDiachronicSearch(pendingSearchQuery); pendingSearchQuery = null; }
}

function blobText(hash) {
  if (!hash) return '';
  if (hash in blobTextByHash) return blobTextByHash[hash];
  const node = getBlob(hash);
  const txt = node ? nodeToText(node).toLowerCase() : '';
  blobTextByHash[hash] = txt;
  return txt;
}

function runDiachronicSearch(rawQuery) {
  const out = document.getElementById('search-results');
  const phrase = (rawQuery || '').trim();
  if (!phrase) { out.innerHTML = `<p class="muted-empty">${escHtml(tr('searchGiveQuery'))}</p>`; return; }
  const phraseLc = phrase.toLowerCase().replace(/\s+/g, ' ');
  const folds = allFolds();

  // 1) Scan all historical blobs once; localize each match to the DEEPEST
  //    addressable node containing the phrase — a chapter-level hit address
  //    is useless to a researcher.
  const matchAddrs = new Set();
  for (const t of transitions) {
    const h = t.post_hash;
    if (h && blobText(h).includes(phraseLc)) {
      const node = getBlob(h);
      if (node) deepMatchAddrs(node, t.target_address, phraseLc, matchAddrs);
    }
  }
  if (!matchAddrs.size) {
    out.innerHTML = `<p class="muted-empty">${tr('searchNone', escHtml(phrase))}</p>`;
    return;
  }

  let html = `<p class="search-count">${tr('searchCount', matchAddrs.size, escHtml(phrase))}</p>`;
  const sorted = [...matchAddrs].sort(addrCompare);
  for (const addr of sorted) {
    // 2) Per deep address: walk every change date, extract the node from the
    //    hash-checked fold, and track when the phrase entered / left it.
    const intervals = [];
    const introduced = [];
    const removed = [];
    let prevHas = false;
    let open = null;
    let lastHasNode = null;
    for (let i = 0; i < changeDates.length; i++) {
      const d = changeDates[i];
      const node = nodeAtAddress(folds[d].live, addr);
      const has = node ? nodeToText(node).toLowerCase().includes(phraseLc) : false;
      if (has) lastHasNode = node;
      if (has && !prevHas) { introduced.push(i); open = d; }
      if (!has && prevHas) { removed.push(i); intervals.push({ start: open, end: d }); open = null; }
      prevHas = has;
    }
    if (open) intervals.push({ start: open, end: null });
    if (!introduced.length) continue; // defensive: blob matched but no fold did

    html += `<div class="search-hit">`;
    html += `<div class="search-hit-head"><a href="#" class="search-goto" data-addr="${escAttr(addr)}" data-date="${escAttr(intervals.length ? (intervals[intervals.length - 1].start || '') : '')}">`
      + `${escHtml(prettyAddr(addr))}</a></div>`;
    if (intervals.length) {
      html += `<div class="search-intervals"><span class="lbl">${escHtml(tr('searchInForceWith'))}:</span> `
        + intervals.map(iv => `${escHtml(iv.start)}–${escHtml(iv.end || '—')}`).join(', ') + `</div>`;
    }
    for (const i of introduced) html += attributionRow(tr('searchIntroduced'), i, addr, phrase);
    for (const i of removed) html += attributionRow(tr('searchRemoved'), i, addr, phrase);
    if (lastHasNode) {
      const snip = snippetAround(nodeToText(lastHasNode), phraseLc);
      if (snip) html += `<div class="search-snippet">…${highlightPhrase(snip, phrase)}…</div>`;
    }
    html += `</div>`;
  }
  out.innerHTML = html;
  out.querySelectorAll('.search-goto').forEach(a => {
    a.addEventListener('click', (e) => {
      e.preventDefault();
      goToAddrAtDate(a.dataset.addr, a.dataset.date, phrase);
    });
  });
}

// Attribution for a phrase entering/leaving at changeDates[idx]: the amending
// act(s) effective that day whose hash-checked transition covers this address.
function attributionRow(label, idx, addr, phrase) {
  const date = changeDates[idx];
  const ts = transitionsFor(addr, date);
  const tSrc = ts.find(t => t.source_id) || null;
  const src = tSrc ? sourceById[tSrc.source_id] : null;
  const srcLabel = src ? (src.title || src.canonical_id || tSrc.source_id)
    : (tSrc ? tSrc.source_id : tr('originalAct'));
  const sourceRef = transitionSourceRef(ts.find(t => transitionSourceRef(t)));
  // Date jumps to the law in force then (carrying the search phrase so the
  // main-pane highlight repaints); the act opens in the Amendments view.
  const dateLink = refLink('date', { date, addr, phrase });
  const actLink = tSrc ? refLink('source', { id: tSrc.source_id }, srcLabel) : escHtml(srcLabel);
  let html = `<div class="search-attr"><span class="attr-label">${escHtml(label)}:</span> ${dateLink} — ${actLink}`;
  if (src && src.canonical_id) html += ` (${escHtml(src.canonical_id)})`;
  if (sourceRef) html += ` · ${prepWorksHtml(sourceRef)}`;
  html += `</div>`;
  return html;
}

function snippetAround(text, phraseLc) {
  const lc = text.toLowerCase();
  const i = lc.indexOf(phraseLc);
  if (i < 0) return '';
  const start = Math.max(0, i - 60), end = Math.min(text.length, i + phraseLc.length + 60);
  return text.slice(start, end).replace(/\s+/g, ' ').trim();
}

// HTML-escape the snippet while wrapping case-insensitive phrase matches in
// <mark> for visual pinpointing.
function highlightPhrase(snippet, phrase) {
  const re = new RegExp(phrase.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+'), 'gi');
  let outHtml = '';
  let last = 0;
  for (const m of snippet.matchAll(re)) {
    outHtml += escHtml(snippet.slice(last, m.index)) + `<mark>${escHtml(m[0])}</mark>`;
    last = m.index + m[0].length;
  }
  outHtml += escHtml(snippet.slice(last));
  return outHtml;
}

function goToAddrAtDate(addr, date, phrase) {
  setMode('law', /*skipRender*/ true);
  const idx = date ? changeDates.indexOf(date) : -1;
  const targetIdx = idx >= 0 ? idx : curDateIdx >= 0 ? curDateIdx : defaultChangeDateIndex();
  const resolved = addr ? resolveRenderedAddr(addr) : { addr: '' };
  selectedAddress = resolved.addr || addr;
  // A bare nav (amendments/compare link, no phrase) drops any prior search mark.
  searchHighlight = phrase ? { addr, phrase } : null;
  const selected = selectDate(targetIdx, { skipRender: true });
  const attempt = currentSelectionAttempt();
  selected.then(() => {
    if (!selectionAttemptStillCurrent(attempt) || mode !== 'law') return;
    setMode('law');
    scheduleSelectionContinuation(attempt, () => {
      if (mode !== 'law') return;
      openInlineHistory(resolved.addr || addr, true);
      reapplySearchHighlight();
    }, 50);
  });
}

// ---- main-pane phrase highlighting (CSS Custom Highlight API) ----
// The Google "jump to highlight" analogue: locate the phrase inside the
// rendered provision and paint it via ::highlight(). No DOM mutation, so it
// neither disturbs diff/derivation logic nor survives a re-render — hence
// reapplySearchHighlight() runs after each renderDoc.
function clearSearchHighlight() {
  searchHighlight = null;
  if (window.CSS && CSS.highlights) CSS.highlights.delete(SEARCH_HL_NAME);
  if (!suppressHashUpdate) updateHash();
}

function reapplySearchHighlight() {
  if (window.CSS && CSS.highlights) CSS.highlights.delete(SEARCH_HL_NAME);
  if (!searchHighlight || mode !== 'law') return;
  applySearchHighlight(searchHighlight.addr, searchHighlight.phrase);
}

function applySearchHighlight(addr, phrase) {
  if (!window.CSS || !CSS.highlights || typeof Highlight === 'undefined' || !phrase) return;
  const resolved = resolveRenderedAddr(addr);
  const targetAddr = resolved.addr || addr;
  const anchor = document.querySelector(`#doc .node[data-addr="${cssEsc(targetAddr)}"]`)
    || document.querySelector(`#doc .pblock[data-addr="${cssEsc(targetAddr)}"]`)
    || resolved.el;
  if (!anchor) return;

  // Concatenate the anchor's text nodes (skipping any open inline-history
  // panel, whose text is a repeat) and keep an offset→node map so a match can
  // span element/text-node boundaries.
  const walker = document.createTreeWalker(anchor, NodeFilter.SHOW_TEXT, {
    acceptNode(n) {
      if (!n.nodeValue) return NodeFilter.FILTER_REJECT;
      for (let p = n.parentElement; p && p !== anchor; p = p.parentElement) {
        if (p.classList && p.classList.contains('inline-history')) return NodeFilter.FILTER_REJECT;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const spans = []; // {node, start, len} — start is offset into `combined`
  let combined = '';
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    spans.push({ node: n, start: combined.length, len: n.nodeValue.length });
    combined += n.nodeValue;
  }
  if (!spans.length) return;

  const locate = (off) => {
    for (const s of spans) if (off >= s.start && off <= s.start + s.len) return { node: s.node, offset: off - s.start };
    const last = spans[spans.length - 1];
    return { node: last.node, offset: last.len };
  };
  // Whitespace-tolerant, case-insensitive — mirrors the snippet highlighter.
  const re = new RegExp(phrase.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+'), 'gi');
  const ranges = [];
  for (let m = re.exec(combined); m; m = re.exec(combined)) {
    if (m.index === re.lastIndex) { re.lastIndex++; continue; }
    const a = locate(m.index), b = locate(m.index + m[0].length);
    try {
      const r = document.createRange();
      r.setStart(a.node, a.offset);
      r.setEnd(b.node, b.offset);
      ranges.push(r);
    } catch (_) { /* skip unrepresentable range */ }
  }
  if (!ranges.length) return;
  CSS.highlights.set(SEARCH_HL_NAME, new Highlight(...ranges));
}

// =====================================================================
// Vertaa (two-date compare)
// =====================================================================
function renderCompare() {
  const view = document.getElementById('view');
  if (compareSel.d1 == null) compareSel.d1 = 0;
  if (compareSel.d2 == null) compareSel.d2 = changeDates.length - 1;
  const optHtml = (sel) => changeDates.map((d, i) =>
    `<option value="${i}"${i === sel ? ' selected' : ''}>${escHtml(d)}</option>`).join('');
  view.innerHTML = `
    <div class="compare-wrap panel">
      <h2 class="panel-title">${escHtml(tr('compareTitle'))}</h2>
      <form id="compare-form" class="compare-form">
        <label>${escHtml(tr('compareFrom'))} <select id="compare-d1">${optHtml(compareSel.d1)}</select></label>
        <label>${escHtml(tr('compareTo'))} <select id="compare-d2">${optHtml(compareSel.d2)}</select></label>
        <button type="submit">${escHtml(tr('compareRun'))}</button>
      </form>
      <div id="compare-results"></div>
    </div>`;
  document.getElementById('compare-form').addEventListener('submit', (e) => {
    e.preventDefault();
    compareSel.d1 = parseInt(document.getElementById('compare-d1').value, 10);
    compareSel.d2 = parseInt(document.getElementById('compare-d2').value, 10);
    runCompare();
    if (!suppressHashUpdate) updateHash();
  });
  runCompare();
}

function familyEqualObservationEvidence(row) {
  const evidence = row && row.evidence && typeof row.evidence === 'object' ? row.evidence : {};
  if (!evidence.rule_id || !row.predecessor_address || !row.successor_address) return false;
  if (evidence.basis === 'canonical_content_hash_equal') {
    return Boolean(evidence.predecessor_hash)
      && evidence.predecessor_hash === evidence.successor_hash;
  }
  if (evidence.basis === 'exact_text_hash_equal') {
    return Boolean(evidence.predecessor_text_hash)
      && evidence.predecessor_text_hash === evidence.successor_text_hash;
  }
  return false;
}

function familyAcceptedCorrespondenceEvidence(row, boundary) {
  const evidence = row && row.evidence && typeof row.evidence === 'object' ? row.evidence : {};
  if (!row || !row.predecessor_address || !row.successor_address) return false;
  // A tracked cross-work diff is reserved for a reviewed boundary and an
  // explicit, witnessed correspondence rule. Equal coordinates and textual
  // similarity remain observations and never reach this rendering lane.
  if (!boundary || boundary.relation_status !== 'accepted') return false;
  return Boolean(evidence.mapping_rule_id && evidence.witness_id);
}

function familyComparisonStatus(row, boundary) {
  const claimed = String(row && row.status || 'candidate');
  const raw = String(row && row.raw_status || claimed);
  const sameAddress = Boolean(row && row.predecessor_address && row.successor_address
    && row.predecessor_address === row.successor_address);
  if (claimed === 'same_coordinate_equal_content' || claimed === 'unchanged') {
    if (!familyEqualObservationEvidence(row)) return 'candidate';
    if (familyAcceptedCorrespondenceEvidence(row, boundary)) return 'mapped_equal';
    if (!sameAddress) return 'candidate';
    return 'same_content';
  }
  if (claimed === 'same_coordinate_equal_text' || claimed === 'unchanged_text') {
    if (!familyEqualObservationEvidence(row)) return 'candidate';
    if (familyAcceptedCorrespondenceEvidence(row, boundary)) return 'mapped_equal_text';
    if (!sameAddress) return 'candidate';
    return 'same_text';
  }
  if (claimed === 'same_coordinate_different_content' || claimed === 'changed') {
    if (familyAcceptedCorrespondenceEvidence(row, boundary)) return 'mapped_different';
    return sameAddress ? 'same_address_different' : 'candidate';
  }
  if (claimed === 'unique_equal_content_cross_coordinate_candidate'
      || claimed === 'unique_equal_text_cross_coordinate_candidate') {
    return 'candidate';
  }
  if (claimed === 'equal_content_candidate_ambiguous'
      || claimed === 'equal_text_candidate_ambiguous') {
    return 'ambiguous';
  }
  if (claimed === 'conflicting_hash_observation') {
    return sameAddress ? 'same_address_different' : 'ambiguous';
  }
  if (claimed === 'no_successor_correspondence_established') {
    return 'unmapped_predecessor';
  }
  if (claimed === 'no_predecessor_correspondence_established') {
    return 'unmapped_successor';
  }
  if (claimed === 'candidate' && (raw === 'same_address_candidate'
      || raw === 'same_coordinate_different_content' || (raw === 'changed' && sameAddress))) {
    return 'same_address_different';
  }
  if (['ambiguous_content', 'ambiguous_text', 'conflicting_evidence'].includes(claimed)
      || ['ambiguous_content', 'ambiguous_text', 'conflicting_evidence'].includes(raw)) {
    return 'ambiguous';
  }
  if (['same_content_candidate', 'same_text_candidate'].includes(claimed)
      || ['same_content_candidate', 'same_text_candidate'].includes(raw)) {
    return 'candidate';
  }
  if (claimed === 'removed' || claimed === 'unmapped_predecessor') return 'unmapped_predecessor';
  if (claimed === 'inserted' || claimed === 'unmapped_successor') return 'unmapped_successor';
  return ['candidate', 'ambiguous'].includes(claimed) ? claimed : 'candidate';
}

function familyRowLabel(status) {
  return tr({
    same_content: 'familySameContent', same_text: 'familySameText',
    same_address_different: 'familySameAddressDifferent',
    mapped_equal: 'familyMappedEqual', mapped_equal_text: 'familyMappedEqualText',
    mapped_different: 'familyMappedDifferent',
    unmapped_predecessor: 'familyUnmappedPredecessor',
    unmapped_successor: 'familyUnmappedSuccessor',
    candidate: 'familyCandidate', ambiguous: 'familyAmbiguous',
  }[status] || 'familyCandidate');
}

function familyComparisonSummaryHtml(rows, boundary) {
  if (!rows.length) return '';
  const counts = new Map();
  for (const row of rows) {
    const status = familyComparisonStatus(row, boundary);
    counts.set(status, (counts.get(status) || 0) + 1);
  }
  const order = [
    'mapped_equal', 'mapped_equal_text', 'mapped_different',
    'same_content', 'same_text', 'same_address_different',
    'candidate', 'ambiguous', 'unmapped_predecessor', 'unmapped_successor',
  ];
  return `<div class="family-comparison-summary" aria-label="${escAttr(tr('familyBoundarySummary'))}">`
    + order.filter(status => counts.has(status)).map(status =>
      `<span class="family-summary-${escAttr(status)}"><b>${counts.get(status)}</b> ${escHtml(familyRowLabel(status))}</span>`
    ).join('')
    + `</div>`;
}

function familyTextPairHtml(row) {
  if (row.predecessor_text == null && row.successor_text == null) return '';
  const side = (label, text) => `<div><strong>${escHtml(label)}</strong>`
    + (text == null ? `<p class="muted-empty">—</p>` : `<pre>${escHtml(text)}</pre>`)
    + `</div>`;
  return `<div class="family-row-texts">`
    + side(tr('familyPredecessorText'), row.predecessor_text)
    + side(tr('familySuccessorText'), row.successor_text)
    + `</div>`;
}

function familyCorrespondenceHtml(candidates, predecessorId, successorId) {
  if (!Array.isArray(candidates) || !candidates.length) return '';
  let html = `<section class="family-correspondence"><h4>${escHtml(tr('familyBestCorrespondence'))}</h4>`
    + `<p class="family-correspondence-note">${escHtml(tr('familyBestCorrespondenceNote'))}</p>`;
  for (const candidate of candidates) {
    const score = Number(candidate.score);
    const scoreLabel = Number.isFinite(score) ? `${Math.round(score * 100)}%` : '—';
    html += `<article class="family-correspondence-row">`
      + `<header><span class="family-correspondence-rank">#${escHtml(String(candidate.rank || '—'))}</span>`
      + `<strong>${familyAddressHtml(predecessorId, candidate.predecessor_address)}</strong>`
      + `<span aria-hidden="true">↔</span><strong>${familyAddressHtml(successorId, candidate.successor_address)}</strong>`
      + `<span class="family-correspondence-score">${escHtml(scoreLabel)}</span></header>`
      + familyTextPairHtml(candidate)
      + `<details class="family-correspondence-diff"><summary>${escHtml(tr('familyBestCorrespondenceDiff'))}</summary>`
      + `${familyNeutralDiffHtml(candidate.predecessor_text || '', candidate.successor_text || '')}</details>`
      + `<p class="family-row-evidence">${escHtml(candidate.evidence?.summary || tr('familyBestCorrespondenceCandidate'))}`
      + ` · ${escHtml(candidate.rule_id || '')}</p></article>`;
  }
  return html + `</section>`;
}

// A cross-work candidate is an observation, not an amendment operation.  It
// may still be useful to inspect the textual overlap, but ordinary <ins>/<del>
// markup would visually assert legal insertion/removal.  Keep this renderer
// deliberately neutral and separate from the same-work tracked diff.
function familyNeutralDiffHtml(preTxt, postTxt) {
  if (!preTxt && !postTxt) return `<p class="diff-empty">${escHtml(tr('nothingToDiff'))}</p>`;
  if (!preTxt || !postTxt) return familyTextPairHtml({
    predecessor_text: preTxt || null, successor_text: postTxt || null,
  });
  const ops = computeWordOps(preTxt, postTxt);
  if (!ops) return familyTextPairHtml({ predecessor_text: preTxt, successor_text: postTxt });
  const render = op => {
    const text = escHtml(op[1]);
    if (op[0] === -1) return `<span class="family-diff-neutral family-diff-before">${text}</span>`;
    if (op[0] === 1) return `<span class="family-diff-neutral family-diff-after">${text}</span>`;
    return text;
  };
  return `<div class="family-neutral-diff" role="img" aria-label="${escAttr(tr('familyNeutralDiffAria'))}">`
    + ops.map(render).join('') + `</div>`;
}

function familyAddressHtml(statuteId, addr) {
  if (!addr) return '—';
  const available = Boolean(manifestEntryForId(statuteId));
  if (!available) return escHtml(prettyAddr(addr));
  return `<button type="button" class="family-address-link"`
    + ` data-family-statute="${escAttr(statuteId)}" data-family-address="${escAttr(addr)}">`
    + `${escHtml(prettyAddr(addr))}</button>`;
}

function familyBoundaryComparisonsHtml() {
  if (!currentFamily) return '';
  const relevant = currentFamily.boundaries.filter(b =>
    (canonicalManifestStatuteId(b.predecessor_id) || b.predecessor_id) === currentStatuteId
    || (canonicalManifestStatuteId(b.successor_id) || b.successor_id) === currentStatuteId);
  if (!relevant.length) return '';
  let html = `<section class="family-comparisons"><h3>${escHtml(tr('familyComparisons'))}</h3>`
    + `<p class="family-comparison-note">${escHtml(tr('familyComparisonNote'))}</p>`;
  for (const boundary of relevant) {
    const relationLabel = tr('familyRelation_' + boundary.relation_status) || boundary.relation_status;
    html += `<article class="family-comparison family-relation-${escAttr(boundary.relation_status)}">`
      + `<header><span class="family-relation-status">${escHtml(relationLabel)}</span>`
      + `<strong>${escHtml(boundary.predecessor_id)} → ${escHtml(boundary.successor_id)}</strong>`
      + `${boundary.effective_from ? `<time>${escHtml(boundary.effective_from)}</time>` : ''}</header>`;
    if (boundary.witness_text) {
      html += `<p class="family-witness"><span>${escHtml(tr('familyWitness'))}:</span> `
        + `${escHtml(boundary.witness_text)}</p>`;
    }
    html += familyBoundaryEffectsHtml(boundary);
    const rows = boundary.comparison && Array.isArray(boundary.comparison.rows)
      ? boundary.comparison.rows : [];
    const correspondence = boundary.comparison && Array.isArray(boundary.comparison.correspondence)
      ? boundary.comparison.correspondence : [];
    if (!rows.length && !correspondence.length) {
      html += `<p class="muted-empty">${escHtml(tr('familyNoComparison'))}</p>`;
    } else {
      html += familyComparisonSummaryHtml(rows, boundary);
      html += `<div class="family-comparison-rows">`;
      for (const row of rows) {
        const status = familyComparisonStatus(row, boundary);
        const claimed = String(row.status || 'candidate');
        const downgraded = status === 'candidate'
          && (claimed === 'unchanged' || claimed === 'unchanged_text'
            || claimed === 'same_coordinate_equal_content'
            || claimed === 'same_coordinate_equal_text'
            || claimed === 'changed');
        html += `<div class="family-comparison-row family-status-${escAttr(status)}">`
          + `<div class="family-comparison-head"><span class="family-row-status">${escHtml(familyRowLabel(status))}</span>`
          + `<span class="family-address-pair">`
          + familyAddressHtml(boundary.predecessor_id, row.predecessor_address)
          + ` <span class="family-address-divider" aria-hidden="true">/</span> `
          + familyAddressHtml(boundary.successor_id, row.successor_address)
          + `</span></div>`;
        if (downgraded) {
          html += `<p class="family-row-residual">${escHtml(tr('familyEvidenceIncomplete', claimed))}</p>`;
        }
        if (status === 'mapped_different'
            && (typeof row.predecessor_text === 'string' || row.predecessor_text == null)
            && (typeof row.successor_text === 'string' || row.successor_text == null)
            && (row.predecessor_text != null || row.successor_text != null)) {
          html += `<div class="family-row-diff">${diffBlockHtml(row.predecessor_text || '', row.successor_text || '')}</div>`;
        } else if (['same_address_different', 'candidate', 'ambiguous',
          'unmapped_predecessor', 'unmapped_successor'].includes(status)) {
          html += familyTextPairHtml(row);
        }
        const evidence = row.evidence && typeof row.evidence === 'object' ? row.evidence : null;
        if (evidence) {
          const bits = [evidence.basis, evidence.rule_id, evidence.mapping_rule_id, evidence.witness_id]
            .filter(Boolean).map(escHtml);
          if (bits.length) html += `<p class="family-row-evidence">${escHtml(tr('familyEvidence'))}: ${bits.join(' · ')}</p>`;
        }
        if (row.evidence_summary) {
          html += `<p class="family-row-evidence">${escHtml(row.evidence_summary)}</p>`;
        }
        if (Array.isArray(row.candidate_addresses) && row.candidate_addresses.length) {
          html += `<p class="family-row-candidates">${escHtml(tr('familyCandidates'))}: `
            + `${row.candidate_addresses.map(escHtml).join(', ')}</p>`;
        }
        html += `</div>`;
      }
      html += `</div>`;
      html += familyCorrespondenceHtml(correspondence, boundary.predecessor_id, boundary.successor_id);
    }
    if (boundary.diagnostics.length) {
      html += `<p class="family-row-residual">${escHtml(tr('familyDescriptorResidual'))}: `
        + `${escHtml(boundary.diagnostics.join(', '))}</p>`;
    }
    html += `</article>`;
  }
  return html + `</section>`;
}

function wireFamilyComparisonLinks(root) {
  if (!root) return;
  for (const btn of root.querySelectorAll('.family-address-link')) {
    btn.addEventListener('click', async () => {
      const statuteId = btn.dataset.familyStatute;
      const addr = btn.dataset.familyAddress;
      if (!statuteId || !addr) return;
      const canonicalId = canonicalManifestStatuteId(statuteId) || statuteId;
      const targetId = preferredNavigationStatuteId(canonicalId);
      if (targetId !== currentStatuteId) {
        setStatutePickerValue(targetId);
        await loadStatute(targetId);
      }
      setMode('law');
      goToAddrAtDate(addr, changeDates[curDateIdx]);
    });
  }
}

// Deepest changed addressable nodes between two folds: recursive fingerprint
// compare from the covering roots downward. DERIVED localization (labelled).
function changedNodesBetween(liveA, liveB) {
  const results = []; // {addr, kind: 'added'|'removed'|'changed', nodeA, nodeB}
  const roots = new Set([...liveA.keys(), ...liveB.keys()].map(a => a.split('/')[0]));
  // Compare per covering key first (covers fine-grained exports), then descend.
  const keys = new Set([...liveA.keys(), ...liveB.keys()]);
  for (const key of keys) {
    const hA = liveA.get(key), hB = liveB.get(key);
    if (hA === hB) continue;
    const nA = hA ? getBlob(hA) : null;
    const nB = hB ? getBlob(hB) : null;
    descendCompare(key, nA, nB, results);
  }
  results.sort((a, b) => addrCompare(a.addr, b.addr));
  return results;
}

function descendCompare(addr, nA, nB, results) {
  if (!nA && !nB) return;
  if (!nA) { results.push({ addr, kind: 'added', nodeA: null, nodeB: nB }); return; }
  if (!nB) { results.push({ addr, kind: 'removed', nodeA: nA, nodeB: null }); return; }
  if (subtreeFingerprint(nA) === subtreeFingerprint(nB)) return;
  const kidsA = new Map();
  const kidsB = new Map();
  const unaddressedA = [];
  const unaddressedB = [];
  for (const row of structChildren(nA, addr)) {
    if (row.childAddr) kidsA.set(row.childAddr, row.child);
    else unaddressedA.push(row.child);
  }
  for (const row of structChildren(nB, addr)) {
    if (row.childAddr) kidsB.set(row.childAddr, row.child);
    else unaddressedB.push(row.child);
  }
  const childAddrs = new Set([...kidsA.keys(), ...kidsB.keys()]);
  const unaddressedChanged = unaddressedA.length !== unaddressedB.length
    || unaddressedA.some((child, i) => subtreeFingerprint(child) !== subtreeFingerprint(unaddressedB[i]));
  // A node's OWN content = its text + non-addressable children (num, heading,
  // intro, …). When only that changed, diff just it — never the whole subtree
  // (the subtree's addressable children get their own localized entries).
  const ownOnly = (n) => ({ ...n, children: (n.children || []).filter(c => !ADDR_SEG[c.kind]) });
  if (childAddrs.size === 0 && !unaddressedA.length && !unaddressedB.length) {
    results.push({ addr, kind: 'changed', nodeA: nA, nodeB: nB });
    return;
  }
  if (subtreeFingerprint(ownOnly(nA)) !== subtreeFingerprint(ownOnly(nB)) || unaddressedChanged) {
    const nodeForDiff = (n, unaddressed) => unaddressedChanged
      ? { ...n, children: [...(n.children || []).filter(c => !ADDR_SEG[c.kind]), ...unaddressed] }
      : ownOnly(n);
    results.push({
      addr,
      kind: 'changed',
      nodeA: nodeForDiff(nA, unaddressedA),
      nodeB: nodeForDiff(nB, unaddressedB),
    });
  }
  for (const ca of childAddrs) {
    descendCompare(ca, kidsA.get(ca) || null, kidsB.get(ca) || null, results);
  }
}

function runCompare() {
  const out = document.getElementById('compare-results');
  if (!out) return;
  let { d1, d2 } = compareSel;
  if (d1 === d2) { out.innerHTML = `<p class="muted-empty">${escHtml(tr('compareSame'))}</p>`; return; }
  if (d1 > d2) { [d1, d2] = [d2, d1]; }
  const dateA = changeDates[d1], dateB = changeDates[d2];
  const folds = allFolds();
  const liveA = folds[dateA].live, liveB = folds[dateB].live;
  const changes = changedNodesBetween(liveA, liveB);
  if (!changes.length) { out.innerHTML = `<p class="muted-empty">${escHtml(tr('compareNoDiff'))}</p>`; return; }

  // Amending acts effective in (dateA, dateB]
  const actsBetween = new Map();
  for (const t of transitions) {
    if (t.effective_date > dateA && t.effective_date <= dateB && t.source_id) {
      actsBetween.set(t.source_id, t);
    }
  }

  let html = `<p class="search-count">${tr('compareCount', changes.length, escHtml(dateA), escHtml(dateB))}</p>`;
  if (actsBetween.size) {
    const links = [...actsBetween.keys()].map(id => {
      const s = sourceById[id];
      return refLink('source', { id }, s ? (s.canonical_id || id) : id);
    }).join(', ');
    html += `<p class="compare-acts"><span class="lbl">${escHtml(tr('compareActs'))}:</span> ${links}</p>`;
  }
  // Expose every change directly (diff visible, no toggle); collapse behind
  // <details> only for very large compares where open-all would be slow.
  const openAll = changes.length <= 120;
  const chgIdx = changeIndex();
  for (const c of changes) {
    // Compact when/what metadata: the change dates in (D1, D2] that touched
    // this provision, each with the amending act(s) effective that day.
    const touchIdxs = (chgIdx.get(c.addr) || []).filter(i => i > d1 && i <= d2);
    const metaBits = touchIdxs.map(i => {
      const date = changeDates[i];
      const acts = [...new Set(transitionsFor(c.addr, date).map(t => t.source_id).filter(Boolean))]
        .map(id => { const s = sourceById[id]; return s ? (s.canonical_id || id) : id; });
      return `${escHtml(date)}${acts.length ? ' (' + escHtml(acts.join(', ')) + ')' : ''}`;
    });
    html += `<div class="op-row compare-row">`;
    html += `<div class="op-row-head">`;
    html += `<span class="op-kind vk-${c.kind}">${escHtml(changeKindLabel(c.kind))}</span>`;
    html += `<span class="op-addr"><a href="#" class="compare-goto" data-addr="${escAttr(c.addr)}">${escHtml(prettyAddr(c.addr))}</a></span>`;
    if (metaBits.length) html += `<span class="compare-touches">${metaBits.join(' · ')}</span>`;
    html += `</div>`;
    html += diffNodeDetailsHtml(c.addr, c.nodeA, c.nodeB, openAll);
    html += `</div>`;
  }
  out.innerHTML = html;
  wireDiffDetails(out);
  out.querySelectorAll('.compare-goto').forEach(a => {
    a.addEventListener('click', (e) => { e.preventDefault(); goToAddrAtDate(a.dataset.addr, changeDates[compareSel.d2]); });
  });
}

// =====================================================================
// Word-level diff: diff_match_patch token-encoded (preferred, same engine as
// other LawVM viewers) with an LCS fallback if the CDN is unavailable.
// Rendering: UNIFIED tracked-changes style by default; below a similarity
// threshold the change is presented as a wholesale replacement (stacked
// before/after blocks) because word-level highlighting is noise there.
// =====================================================================
let dmpInstance = null;
function getDmp() {
  if (dmpInstance) return dmpInstance;
  if (typeof diff_match_patch !== 'undefined') dmpInstance = new diff_match_patch();
  return dmpInstance;
}

function tokenizeKeepWs(s) {
  return String(s || '').match(/\S+|\s+/g) || [];
}

// → [[op, text]] with op in {-1, 0, 1}; whitespace preserved inside chunks.
function computeWordOps(aTxt, bTxt) {
  const aTokens = tokenizeKeepWs(aTxt);
  const bTokens = tokenizeKeepWs(bTxt);
  const d = getDmp();
  if (d) {
    // Encode each distinct token as one char (skip the surrogate range), run
    // the char diff, decode back. Word-mode diff_match_patch, like the sibling
    // viewers, but kept dependency-light.
    const seen = Object.create(null);
    let next = 1;
    const codeFor = (tok) => {
      let c = seen[tok];
      if (c === undefined) {
        if (next === 0xD800) next = 0xE000;
        c = next++;
        if (next > 0xFFFF) return undefined; // vocab overflow → fallback
        seen[tok] = c;
      }
      return c;
    };
    let overflow = false;
    const enc = (toks) => toks.map(t => {
      const c = codeFor(t);
      if (c === undefined) { overflow = true; return ''; }
      return String.fromCharCode(c);
    }).join('');
    const ea = enc(aTokens), eb = enc(bTokens);
    if (!overflow) {
      const vocab = [];
      for (const tok in seen) vocab[seen[tok]] = tok;
      const raw = d.diff_main(ea, eb, false);
      return raw.map(([op, s]) => {
        let text = '';
        for (let i = 0; i < s.length; i++) text += vocab[s.charCodeAt(i)];
        return [op, text];
      });
    }
  }
  // LCS fallback (word-level, whitespace collapsed) with an explicit cap.
  const aw = String(aTxt || '').split(/\s+/).filter(Boolean);
  const bw = String(bTxt || '').split(/\s+/).filter(Boolean);
  if (aw.length + bw.length > 4000) return null; // caller renders too-big notice
  return lcsWordOps(aw, bw).map(([op, words]) => [op, words.join(' ') + ' ']);
}

function lcsWordOps(a, b) {
  const m = a.length, n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
  for (let i = 1; i <= m; i++)
    for (let j = 1; j <= n; j++)
      dp[i][j] = a[i - 1] === b[j - 1] ? dp[i - 1][j - 1] + 1 : Math.max(dp[i - 1][j], dp[i][j - 1]);
  const ops = [];
  let i = m, j = n;
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && a[i - 1] === b[j - 1]) { ops.push([0, [a[i - 1]]]); i--; j--; }
    else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) { ops.push([1, [b[j - 1]]]); j--; }
    else { ops.push([-1, [a[i - 1]]]); i--; }
  }
  ops.reverse();
  const merged = [];
  for (const [type, words] of ops) {
    if (merged.length && merged[merged.length - 1][0] === type) merged[merged.length - 1][1].push(...words);
    else merged.push([type, [...words]]);
  }
  return merged;
}

// Similarity of the two texts measured FROM the computed diff: the share of
// unchanged non-whitespace material relative to the larger side.
function diffSimilarity(ops, aTxt, bTxt) {
  const nws = (s) => String(s || '').replace(/\s+/g, '').length;
  let eq = 0;
  for (const [op, text] of ops) if (op === 0) eq += nws(text);
  const total = Math.max(nws(aTxt), nws(bTxt), 1);
  return eq / total;
}

const WHOLESALE_SIMILARITY = 0.35;
const WHOLESALE_MIN_TOKENS = 8;

function diffSideHtml(label, cls, inner) {
  return `<div class="diff-side"><div class="diff-lbl">${escHtml(label)}</div>`
    + `<div class="diff-box ${cls}">${inner}</div></div>`;
}

function diffBlockHtml(preTxt, postTxt) {
  if (!preTxt && !postTxt) return `<p class="diff-empty">${escHtml(tr('nothingToDiff'))}</p>`;
  if (!preTxt) {
    return `<div class="diff-stack">`
      + diffSideHtml(tr('newContent'), 'post', `<ins class="diff-ins">${escHtml(postTxt)}</ins>`)
      + `</div>`;
  }
  if (!postTxt) {
    return `<div class="diff-stack">`
      + diffSideHtml(tr('removedContent'), 'pre', `<del class="diff-del">${escHtml(preTxt)}</del>`)
      + `</div>`;
  }
  const ops = computeWordOps(preTxt, postTxt);
  if (ops === null) {
    return `<div class="diff-toobig">${escHtml(tr('diffTooBig'))}</div>`
      + `<div class="diff-stack">`
      + diffSideHtml(tr('before'), 'pre', escHtml(preTxt))
      + diffSideHtml(tr('after'), 'post', escHtml(postTxt))
      + `</div>`;
  }
  const aTokenCount = preTxt.split(/\s+/).filter(Boolean).length;
  const bTokenCount = postTxt.split(/\s+/).filter(Boolean).length;
  const similarity = diffSimilarity(ops, preTxt, postTxt);
  if (Math.max(aTokenCount, bTokenCount) >= WHOLESALE_MIN_TOKENS && similarity < WHOLESALE_SIMILARITY) {
    // Wholesale replacement: word-level confetti would mislead — show clean
    // before/after blocks instead (side-by-side when there is room).
    return `<div class="diff-wholesale-note">${escHtml(tr('wholesale'))}</div>`
      + `<div class="diff-stack">`
      + diffSideHtml(tr('before'), 'pre', escHtml(preTxt))
      + diffSideHtml(tr('after'), 'post', escHtml(postTxt))
      + `</div>`;
  }
  // Unified tracked-changes rendering with STREAK COALESCING: alternating
  // del/ins word runs bridged only by whitespace merge into one deletion
  // streak followed by one insertion streak — word-by-word red/green
  // alternation is unreadable (same grouping as other LawVM viewers).
  const isWs = (s) => !String(s).replace(/\s+/g, '');
  let html = '<div class="diff-unified">';
  let i = 0;
  while (i < ops.length) {
    if (ops[i][0] === 0) { html += escHtml(ops[i][1]); i++; continue; }
    let del = '', ins = '';
    while (i < ops.length) {
      const [o, t] = ops[i];
      if (o === -1) { del += t; i++; }
      else if (o === 1) { ins += t; i++; }
      else if (isWs(t) && i + 1 < ops.length && ops[i + 1][0] !== 0) { del += t; ins += t; i++; }
      else break;
    }
    const hasDel = del && !isWs(del), hasIns = ins && !isWs(ins);
    if (hasDel) html += `<del class="diff-del">${escHtml(del.trim())}</del>`;
    if (hasDel && hasIns) html += ' ';
    if (hasIns) html += `<ins class="diff-ins">${escHtml(ins.trim())}</ins>`;
  }
  html += '</div>';
  return html;
}

// =====================================================================
// Hash-anchored permalinks
// =====================================================================
function updateHash() {
  if (!currentStatuteId || (curDateIdx < 0 && !activeFamilyPointId)) return;
  const params = new URLSearchParams();
  params.set('s', currentStatuteId);
  params.set('m', mode);
  if (uiLang) params.set('ui_lang', uiLang);
  if (mode === 'law') {
    if (activeFamilyGraph && activeFamilyPointId) params.set('fp', activeFamilyPointId);
    else params.set('d', changeDates[curDateIdx] || '');
    if (selectedAddress) params.set('a', selectedAddress);
    if (searchHighlight && searchHighlight.phrase) params.set('q', searchHighlight.phrase);
    if (curTreeHash) params.set('h', curTreeHash.slice(0, 16));
  } else if (mode === 'amendments') {
    if (selectedSourceId) params.set('src', selectedSourceId);
  } else if (mode === 'compare') {
    if (compareSel.d1 != null) params.set('d1', changeDates[compareSel.d1] || '');
    if (compareSel.d2 != null) params.set('d2', changeDates[compareSel.d2] || '');
  } else if (mode === 'expression-compare') {
    if (activeFamilyGraph && activeFamilyPointId) params.set('fp', activeFamilyPointId);
    else params.set('d', changeDates[curDateIdx] || '');
  } else if (mode === 'transition' && selectedFamilyTransitionId) {
    params.set('b', selectedFamilyTransitionId);
  }
  const next = '#' + params.toString();
  if (location.hash !== next) {
    suppressHashUpdate = true;
    history.replaceState(null, '', next);
    suppressHashUpdate = false;
  }
}

function permalinkUrl(address) {
  const params = new URLSearchParams();
  params.set('s', currentStatuteId);
  params.set('m', 'law');
  if (uiLang) params.set('ui_lang', uiLang);
  if (activeFamilyGraph && activeFamilyPointId) params.set('fp', activeFamilyPointId);
  else params.set('d', changeDates[curDateIdx] || '');
  if (address) params.set('a', address);
  if (curTreeHash) params.set('h', curTreeHash.slice(0, 16));
  return location.origin + location.pathname + '#' + params.toString();
}

function decodeHashStatuteId(raw) {
  let value = String(raw || '');
  // URLSearchParams decodes one layer. A copied permalink can carry a second
  // layer (``301%252F2004``), so remove only that remaining URI-escape layer
  // instead of allowing an encoded statute ID to miss the manifest index.
  if (/%[0-9A-F]{2}/iu.test(value)) {
    try { value = decodeURIComponent(value); } catch (e) { /* keep raw value */ }
  }
  return value;
}

function parseHash() {
  if (!location.hash || location.hash.length < 2) return null;
  const params = new URLSearchParams(location.hash.slice(1));
  const statute = decodeHashStatuteId(params.get('s'));
  if (!statute) return null;
  return {
    statute,
    mode: params.get('m') || 'law',
    date: params.get('d') || null,
    address: params.get('a') || null,
    query: params.get('q') || null,
    src: params.get('src') || null,
    hashPrefix: params.get('h') || null,
    d1: params.get('d1') || null,
    d2: params.get('d2') || null,
    familyPoint: params.get('fp') || null,
    boundary: params.get('b') || null,
    uiLang: normalizeUiLanguage(params.get('ui_lang')),
  };
}

async function applyPermalink(pl, generation, initialFrame) {
  if (!isCurrentLoadRequest(generation)) return;
  const workLoad = captureWorkLoad();
  let attempt = currentSelectionAttempt();
  suppressHashUpdate = true;
  try {
    const permalinkUiLang = normalizeUiLanguage(pl && pl.uiLang);
    if (permalinkUiLang && permalinkUiLang !== uiLangOverride) {
      uiLangOverride = permalinkUiLang;
      applyLocale(metaInfo.lang || 'en', metaInfo.jurisdiction || 'generic');
      rebuildStatuteOptions();
    }
    if (pl.mode === 'amendments') {
      if (pl.src) selectedSourceId = pl.src;   // else renderAmendments picks default
      setMode('amendments');
      if (pl.src) setTimeout(() => {
        if (!workLoadStillCurrent(workLoad) || mode !== 'amendments' || selectedSourceId !== pl.src) return;
        const li = document.querySelector(`.amend-item[data-src="${cssEsc(pl.src)}"]`);
        if (li) li.scrollIntoView({ block: 'nearest' });
      }, 40);
      return;
    }
    if (pl.mode === 'search') { setMode('search'); return; }
    if (pl.mode === 'compare') {
      const i1 = pl.d1 ? changeDates.indexOf(pl.d1) : -1;
      const i2 = pl.d2 ? changeDates.indexOf(pl.d2) : -1;
      compareSel.d1 = i1 >= 0 ? i1 : 0;
      compareSel.d2 = i2 >= 0 ? i2 : changeDates.length - 1;
      setMode('compare');
      return;
    }
    if (pl.mode === 'transition') {
      selectedFamilyTransitionId = pl.boundary || null;
      setMode('transition');
      return;
    }
    if (pl.mode === 'correspondence') { setMode('correspondence'); return; }
    const requestedMode = pl.mode === 'expression-compare' ? 'expression-compare' : 'law';
    setMode(requestedMode, /*skipRender*/ true);
    let familyPermalinkPoint = null;
    if (pl.familyPoint && activeFamilyGraph) {
      const point = familyGraphTimelinePoints.find(p => p.point_id === pl.familyPoint);
      if (!point || point.segment_id !== activeFamilySegmentId) {
        throw manifestDiagnostic('family_graph_permalink_point_invalid', pl.familyPoint);
      }
      if (['origin', 'initial_state'].includes(point.kind)) {
        selectedAddress = pl.address || null;
        if (!initialFrame) {
          const selected = selectFamilyOrigin(point, { loadGeneration: generation });
          attempt = currentSelectionAttempt();
          await selected;
        }
        if (!selectionAttemptStillCurrent(attempt) || mode !== requestedMode) return;
        if (pl.hashPrefix) showPermalinkProof(pl.hashPrefix);
        if (pl.address) scheduleSelectionContinuation(attempt, () => {
          if (mode === requestedMode) openInlineHistory(pl.address, true);
        }, 60);
        return;
      }
      familyPermalinkPoint = point;
    }
    const requestedDate = pl.date
      || (familyPermalinkPoint && familyPermalinkPoint.local_checkpoint_date) || null;
    let idx = requestedDate ? changeDates.indexOf(requestedDate) : -1;
    if (idx < 0) idx = defaultChangeDateIndex();
    selectedAddress = pl.address || null;
    searchHighlight = (pl.query && pl.address) ? { addr: pl.address, phrase: pl.query } : null;
    if (!initialFrame) {
      const selected = selectDate(idx, { skipRender: true, loadGeneration: generation });
      attempt = currentSelectionAttempt();
      await selected;
    }
    if (!selectionAttemptStillCurrent(attempt) || mode !== requestedMode) return;
    if (requestedMode === 'expression-compare') renderExpressionCompare();
    else renderLaw();
    if (pl.hashPrefix) showPermalinkProof(pl.hashPrefix);
    if (pl.address) scheduleSelectionContinuation(attempt, () => {
      if (mode !== requestedMode) return;
      openInlineHistory(pl.address, true); reapplySearchHighlight();
    }, 60);
  } finally {
    suppressHashUpdate = false;
    if (workLoadStillCurrent(workLoad)) updateHash();
  }
}

function showPermalinkProof(embeddedPrefix) {
  const matches = curTreeHash.startsWith(embeddedPrefix);
  const slot = document.getElementById('verify-slot');
  if (!slot) return;
  const badge = matches
    ? `<span class="perma-proof ok verification-success" title="${escAttr(tr('citeProofOkTip'))}">${escHtml(tr('citeProofOk'))}</span>`
    : `<span class="perma-proof fail" title="${escAttr(embeddedPrefix)} ≠ ${escAttr(curTreeHash.slice(0, 16))}">${escHtml(tr('citeProofFail'))}</span>`;
  slot.insertAdjacentHTML('beforeend', ' ' + badge);
}

window.addEventListener('hashchange', () => {
  if (suppressHashUpdate) return;
  const pl = parseHash();
  if (!pl) return;
  const targetId = preferredNavigationStatuteId(pl.statute);
  const canonicalId = canonicalManifestStatuteId(targetId);
  if (!canonicalId) { loadStatute(pl.statute, pl); return; }
  const canonicalPermalink = { ...pl, statute: canonicalId };
  if (canonicalId !== currentStatuteId) {
    setStatutePickerValue(canonicalId);
    loadStatute(canonicalId, canonicalPermalink);
    return;
  }
  applyPermalink(canonicalPermalink);
});
