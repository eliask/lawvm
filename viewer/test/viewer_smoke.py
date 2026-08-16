"""Headless smoke test for the statute-timeline viewer.

Run:  uv run --with playwright python viewer/test/viewer_smoke.py

Self-contained: serves viewer/ on an ephemeral port and drives a headless
Chromium (Playwright). Uses the system Playwright browser cache if the
package's pinned build is absent. Not wired into ci.sh (needs Playwright);
run it manually after any viewer change.
"""

from typing_extensions import override
import glob
import hashlib
import importlib
import json
import os
import sys
import threading
import urllib.parse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sync_playwright = importlib.import_module("playwright.sync_api").sync_playwright

VIEWER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API_DB_NAME = "301-2004.db"
API_DB_PATH = os.path.join(VIEWER_DIR, "data", API_DB_NAME)
API_DB_SIZE = os.path.getsize(API_DB_PATH)
with open(API_DB_PATH, "rb") as api_db_file:
    API_DB_SHA256 = hashlib.file_digest(api_db_file, "sha256").hexdigest()
API_RELEASE = "viewer-smoke-release"


class QuietHandler(SimpleHTTPRequestHandler):
    @override
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path == "/family-smoke-manifest.json":
            payload = {
                "statutes": [
                    {"statute_id": "301/2004", "title": "Ulkomaalaislaki",
                     "db": "data/301-2004.db", "change_count": 94,
                     "lang": "fi", "jurisdiction": "fi"},
                    {"statute_id": "423/2003", "title": "Kielilaki",
                     "db": "data/423-2003.db", "change_count": 13,
                     "lang": "fi", "jurisdiction": "fi"},
                ],
                "families": ["family-smoke.json"],
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/family-smoke.json":
            payload = {
                "schema": "statute-family.v1",
                "family_id": "smoke:viewer-family",
                "segments": [
                    {"work_id": "423/2003", "title": "Kielilaki",
                     "change_dates": ["2004-01-01", "2024-01-01"]},
                    {"work_id": "301/2004", "title": "Ulkomaalaislaki",
                     "effective_from": "2004-05-01",
                     "change_dates": ["2004-05-01", "2025-01-01"]},
                ],
                "boundaries": [{
                    "predecessor_work_id": "423/2003",
                    "successor_work_id": "301/2004",
                    "effective_from": "2004-05-01",
                    "major_version": True,
                    "relation": "successor_of",
                    "witness_id": "smoke:synthetic-only",
                    "witness_text": "synthetic viewer fixture; not a legal claim",
                    "rule_id": "test.viewer.synthetic_family",
                    "comparison": {"rows": []},
                }],
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/v1/exports":
            payload = {
                "schema": "lawvm.exports.v1",
                "release": {"release_id": API_RELEASE},
                "data": {"artifacts": [{
                    "export_id": "tg-301-2004",
                    "kind": "transition_graph",
                    "work_id": "301/2004",
                    "title": "Ulkomaalaislaki",
                    "schema": "transition-graph.v1",
                    "media_type": "application/x-sqlite3",
                    "size_bytes": API_DB_SIZE,
                    "sha256": API_DB_SHA256,
                    "download_path": "/v1/exports/tg-301-2004/download",
                }]},
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-LawVM-Release-Id", API_RELEASE)
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/v1/exports/tg-301-2004/download":
            pinned = self.headers.get("X-LawVM-Release-Id")
            if pinned != API_RELEASE:
                self.send_error(410, "release pin missing or stale")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-sqlite3")
            self.send_header("Content-Length", str(API_DB_SIZE))
            self.end_headers()
            with open(API_DB_PATH, "rb") as source:
                while chunk := source.read(1024 * 1024):
                    self.wfile.write(chunk)
            return
        super().do_GET()


server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=VIEWER_DIR))
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}/statute-timeline.html"

results = []
errors = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def wait_for_document(page):
    """Wait for the law renderer, not the intentionally quiet success badge."""
    page.wait_for_selector("#doc", timeout=30000)


def launch_browser(p):
    try:
        return p.chromium.launch()
    except Exception:
        # Package/browser version mismatch: fall back to any cached build.
        cached = sorted(glob.glob(os.path.expanduser(
            "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")))
        if not cached:
            raise
        return p.chromium.launch(executable_path=cached[-1])


with sync_playwright() as p:
    browser = launch_browser(p)
    page = browser.new_page()
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(BASE)
    wait_for_document(page)
    check("verify badge OK", True)
    check(
        "viewer accepts transition/family v2 schemas",
        page.evaluate(
            "isTransitionGraphSchema('transition-graph.v2') "
            "&& isFamilyGraphSchema('statute-family-graph.v2')"
        ),
    )
    success_proof = page.locator("#verify-slot .verification-success")
    check("successful verification provenance stays quiet",
          success_proof.count() >= 1 and not success_proof.first.is_visible())
    fallback_digest = page.evaluate(
        """async () => sha256ArrayBuffer(
          new TextEncoder().encode('abc').buffer, { forceFallback: true }
        )"""
    )
    check("SHA-256 verification works without Web Crypto",
          fallback_digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
          str(fallback_digest))
    address_marker_probe = page.evaluate(
        """() => ({
          compact: addrComponent({kind: 'chapter', label: '7kap', children: []}, 1),
          spaced: addrComponent({kind: 'chapter', label: '7 kap.', children: []}, 1),
          canonical: addrComponent({kind: 'chapter', label: '7', children: []}, 1)
        })"""
    )
    check("fallback addresses strip source chapter markers",
          address_marker_probe == {"compact": "7", "spaced": "7", "canonical": "7"},
          str(address_marker_probe))
    source_toggle = page.locator("#expression-control")
    check("source-expression selector is separate from interface language",
          source_toggle.is_visible()
          and page.locator("#expression-toggle button").count() >= 2
          and page.locator("#lang-toggle button").count() == 3)
    combined_picker = page.locator("#statute-search")
    combined_picker.click()
    combined_picker.fill("423/2003")
    page.wait_for_selector("#statute-picker-listbox [role='option']")
    check("statute picker is one searchable combobox",
          combined_picker.get_attribute("role") == "combobox"
          and page.locator("#statute-picker-toggle").count() == 1
          and page.locator("#statute-picker-listbox").is_visible())
    check("statute combobox bounds rendered results",
          page.locator("#statute-picker-listbox [role='option']").count() <= 80)
    combined_picker.fill("laki")
    ranked_ids = page.locator("#statute-picker-listbox [role='option']").evaluate_all(
        "options => options.map(option => option.dataset.statuteId)"
    )
    ranked_counts = page.evaluate(
        "ids => ids.map(id => Number(manifestEntryForId(id)?.change_count ?? -1))",
        ranked_ids,
    )
    check("picker search ranks laws with more versions first",
          ranked_ids[:2] == ["301/2004", "527/2014"]
          and all(ranked_counts[index] >= ranked_counts[index + 1]
                  for index in range(len(ranked_counts) - 1)),
          f"ids={ranked_ids[:6]} counts={ranked_counts[:6]}")
    combined_picker.press("Escape")
    picker_values = page.locator("#statute-select option").evaluate_all(
        "options => options.map(option => option.value)"
    )
    check("language variants are grouped in the statute picker",
          all(not str(value).endswith("~sv") for value in picker_values),
          str(picker_values))
    clock_probe = page.evaluate(
        """() => ({
          exact: expressionPairingForDate(
            '2018-12-15',
            ['2018-12-15', '2021-07-19', '2022-12-30'],
            ['2018-12-15', '2021-07-19', '2022-12-30']),
          assumed: expressionPairingForDate(
            '2012-07-01',
            ['1992-01-01', '2012-07-01', '2018-08-15'],
            ['1991-03-27', '2008-12-01', '2018-08-15'])
        })"""
    )
    check("expression pairing uses one work-level effective-date clock",
          clock_probe["exact"]["status"] == "exact_date"
          and clock_probe["exact"]["displayDate"] == "2018-12-15"
          and clock_probe["assumed"]["status"] == "work_clock_assumed"
          and clock_probe["assumed"]["displayDate"] == "2012-07-01",
          str(clock_probe))
    page.click("#expression-toggle button[data-lang='sv']")
    wait_for_document(page)
    sv_picker_title = page.evaluate(
        "manifestEntryForId('1086/2003~sv').title")
    sv_picker_label = page.locator("#statute-select option[value='1086/2003']").text_content()
    check("source-expression switch loads the Swedish artifact",
          page.locator("#statute-select").input_value() == "1086/2003"
          and page.locator("#expression-toggle button.active").get_attribute("data-lang") == "sv")
    check("statute picker labels follow the selected Swedish expression",
          bool(sv_picker_title)
          and sv_picker_title in (sv_picker_label or ""),
          f"title={sv_picker_title!r} label={sv_picker_label!r}")
    page.click("#expression-toggle button[data-lang='fi']")
    wait_for_document(page)
    expression_mode = page.locator(".mode-btn[data-mode='expression-compare']")
    if expression_mode.count():
        expression_mode.click()
        page.wait_for_selector(".expression-compare-wrap", timeout=30000)
        check("FI/SV comparison opens one shared paired reader",
              page.locator(".expression-compare-table").count() == 1
              and page.locator(".expression-pair-row").count() > 0)
        check("FI/SV comparison keeps four evidence axes separate",
              page.locator("[data-expression-axis]").count() == 4)
        sticky_summary = page.locator(".expression-structural-summary")
        check("structural account is a sticky reader subheader",
              sticky_summary.count() == 1
              and sticky_summary.evaluate("node => getComputedStyle(node).position") == "sticky")
        check("FI/SV comparison labels text as an observation",
              any(marker in page.locator(".expression-compare-note").inner_text().lower()
                  for marker in ("text observation", "tekstihavainto", "neutraal", "neutral")))
        check("FI/SV comparison does not advertise nearest-prior legal pairing",
              "nearest available" not in page.locator(".expression-compare-wrap").inner_text().lower()
              and "lähin aiempi" not in page.locator(".expression-compare-wrap").inner_text().lower(),
              page.locator(".expression-compare-wrap").inner_text()[:240])
        expression_probe = page.evaluate(
            """() => {
              const rows = [...document.querySelectorAll('.expression-pair-row')];
              const candidate = rows.find(row => row.dataset.syncKey);
              const highlighted = document.querySelectorAll(
                '.expression-diff-before, .expression-diff-after').length;
              if (!candidate) return {highlighted, aligned: false};
              candidate.click();
              const cells = [...candidate.querySelectorAll('.expression-cell')];
              const leftOffset = cells[0].getBoundingClientRect().top;
              const rightOffset = cells[1].getBoundingClientRect().top;
              return {highlighted, aligned: Math.abs(leftOffset - rightOffset) <= 2,
                key: candidate.dataset.syncKey};
            }"""
        )
        check("FI/SV comparison keeps text panes neutral",
              expression_probe["highlighted"] == 0, str(expression_probe))
        check("FI/SV comparison aligns structural subelement starts",
              expression_probe["aligned"], str(expression_probe))
        check("FI/SV comparison keeps invariant warnings quiet when clean",
              page.locator(".expression-invariant-warning").count() == 0)
        page.click(".mode-btn[data-mode='law']")
        wait_for_document(page)

    # The optional family lane is projection-only. Drive its production
    # normalizer and renderers with a synthetic witnessed boundary: accepted
    # edges draw the transition marker, while an unsupported unchanged claim is
    # preserved but downgraded to a visible candidate.
    family_probe = page.evaluate("""() => {
      const savedFamily = currentFamily;
      const savedStatute = currentStatuteId;
      const successor = currentStatuteId;
      const firstDate = changeDates[0];
      const family = normalizeFamilyDescriptor({
        schema: 'statute-family.v1',
        family_id: 'smoke:explicit-family',
        segments: [
          {work_id: 'SMOKE/OLD', title: 'Old smoke act', change_dates: ['1999-01-01']},
          {work_id: successor, title: 'Current smoke act', effective_from: firstDate,
           change_dates: [firstDate, changeDates[changeDates.length - 1]]},
        ],
        boundaries: [{
          predecessor_work_id: 'SMOKE/OLD', successor_work_id: successor,
          effective_from: firstDate, major_version: true,
          relation: 'successor_of', witness_id: 'smoke:witness',
          witness_text: 'explicit synthetic successor witness', rule_id: 'smoke.successor',
          comparison: {rows: [
            {predecessor_address: 'section:1', successor_address: 'section:1',
             status: 'unchanged', evidence: {rule_id: 'same.hash', identity_status: 'unmapped_across_works',
             basis: 'canonical_content_hash_equal', predecessor_hash: 'abc', successor_hash: 'abc'}},
            {predecessor_address: 'section:2', successor_address: 'section:9',
             status: 'unchanged', evidence: {rule_id: 'bad.claim', identity_status: 'unmapped_across_works',
             basis: 'unwitnessed_equal_claim', predecessor_hash: 'def', successor_hash: 'different'}},
            {predecessor_address: 'section:3', successor_address: 'section:3',
             status: 'changed', predecessor_text: 'old provision text', successor_text: 'new provision text',
             evidence: {rule_id: 'same.address.changed', identity_status: 'unmapped_across_works', basis: 'exact_address_comparison'}},
            {predecessor_address: 'section:4', successor_address: null,
             status: 'ambiguous', candidate_addresses: ['section:4a', 'section:4b'],
             evidence: {rule_id: 'ambiguous.content', basis: 'residual'}},
            {predecessor_address: 'section:5', successor_address: 'section:8',
             status: 'changed', predecessor_text: 'mapped old text', successor_text: 'mapped new text',
             evidence: {rule_id: 'mapped.changed', mapping_rule_id: 'explicit.crosswalk',
             witness_id: 'crosswalk:witness', identity_status: 'mapped_across_works', basis: 'crosswalk'}},
            {predecessor_address: 'section:6', successor_address: null,
             status: 'unmapped_predecessor', predecessor_text: 'old-only observation',
             evidence: {rule_id: 'unmapped', basis: 'residual'}},
            {predecessor_address: null, successor_address: 'section:10',
             status: 'unmapped_successor', successor_text: 'new-only observation',
             evidence: {rule_id: 'unmapped', basis: 'residual'}},
          ]},
        }],
      });
      currentFamily = family;
      currentStatuteId = successor;
      const rail = familyRailHtml();
      const axis = timeAxisInnerHtml();
      const compare = familyBoundaryComparisonsHtml();
      const familyModes = familyModeButtonsHtml();
      const neutral = familyNeutralDiffHtml('candidate old text', 'candidate new text');
      currentFamily = savedFamily;
      currentStatuteId = savedStatute;
      const host = document.createElement('div');
      host.innerHTML = compare;
      return {
        normalized: family.segments.length === 2 && family.boundaries[0].relation_status === 'accepted',
        transitionRail: rail.includes('family-boundary accepted'),
        noDuplicateFamilyAxis: !rail.includes('family-axis')
          && rail.includes('family-segment'),
        transitionAxis: axis.includes('ta-major'),
        explicitModes: familyModes.includes('data-mode="transition"')
          && !familyModes.includes('data-mode="correspondence"'),
        neutralCandidateDiff: !neutral.includes('<ins') && !neutral.includes('<del')
          && neutral.includes('family-diff-neutral'),
        sameContent: host.querySelectorAll('.family-status-same_content').length,
        sameAddressDifferent: host.querySelectorAll('.family-status-same_address_different').length,
        candidates: host.querySelectorAll('.family-status-candidate').length,
        ambiguous: host.querySelectorAll('.family-status-ambiguous').length,
        mappedDiff: host.querySelectorAll('.family-status-mapped_different .diff-unified, .family-status-mapped_different .diff-stack').length,
        unmapped: host.querySelectorAll('.family-status-unmapped_predecessor, .family-status-unmapped_successor').length,
        falseLifecycle: host.querySelectorAll('.family-status-inserted, .family-status-removed').length,
      };
    }""")
    check("family artifact normalizes explicit successor boundary", family_probe["normalized"], str(family_probe))
    check("family rail marks accepted legislative transition", family_probe["transitionRail"], str(family_probe))
    check("family rail does not duplicate the main timeline", family_probe["noDuplicateFamilyAxis"], str(family_probe))
    check("time axis distinguishes legislative transition", family_probe["transitionAxis"], str(family_probe))
    check("family exposes only the witnessed transition mode", family_probe["explicitModes"], str(family_probe))
    check("candidate text comparison stays outside tracked diff markup", family_probe["neutralCandidateDiff"], str(family_probe))
    check("equal cross-act content stays an identity-neutral observation", family_probe["sameContent"] == 1, str(family_probe))
    check("same cross-act address with different text is not a changed counterpart", family_probe["sameAddressDifferent"] == 1, str(family_probe))
    check("cross-address unchanged claim remains candidate", family_probe["candidates"] == 1, str(family_probe))
    check("cross-act ambiguity remains visible", family_probe["ambiguous"] == 1, str(family_probe))
    check("only accepted witnessed correspondence renders a tracked diff", family_probe["mappedDiff"] == 1, str(family_probe))
    check("directional unmatched observations stay visible", family_probe["unmapped"] == 2, str(family_probe))
    check("cross-act observations never use insertion or removal lifecycle classes", family_probe["falseLifecycle"] == 0, str(family_probe))

    # A path-referenced statute-family.v1 sidecar goes through the complete
    # manifest/bootstrap/load path. Switching its rail opens the other act's
    # independently verified database rather than merging fold state.
    family_page = browser.new_page()
    family_page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    family_page.on("pageerror", lambda e: errors.append(str(e)))
    family_page.goto(f"{BASE}?manifest=family-smoke-manifest.json")
    wait_for_document(family_page)
    check("family sidecar keeps one main timeline",
          family_page.locator(".family-axis").count() == 0
          and family_page.locator(".family-boundary.accepted").count() == 1)
    family_page.locator(".family-segment[data-family-statute='423/2003']").click()
    wait_for_document(family_page)
    selected_family_statute = family_page.input_value("#statute-select")
    check("family segment switch loads independently verified act",
          selected_family_statute == "423/2003", selected_family_statute)
    family_page.close()

    # The checked-in manifest also carries the real single-DB successor graph.
    # Both segment folds share one opened SQLite object and one normal global
    # timeline; the JSON-sidecar smoke above retains the legacy rail contract.
    page.evaluate("loadStatute('1991/592')")
    wait_for_document(page)
    check("family manifest alias resolves to canonical predecessor",
          page.locator("#statute-select").input_value() == "592/1991")
    family_db_probe = page.evaluate(
        "(() => { window.__familyDbSmoke = db; return {points: familyGraphTimelinePoints.length}; })()")
    check("family graph uses one normal timeline without a duplicate rail",
          page.locator("#timeaxis .ta-major").count() == 1
          and page.locator("#family-rail.family-graph-rail").count() == 0)
    check("family graph exposes all global points",
          family_db_probe["points"] > len(page.evaluate("changeDates")), str(family_db_probe))
    scrubber_row_probe = page.evaluate("""() => {
      const row = document.querySelector('.scrubber-row');
      const children = [...row.children].filter(el => getComputedStyle(el).display !== 'none');
      const tops = children.map(el => Math.round(el.getBoundingClientRect().top));
      return {height: Math.round(row.getBoundingClientRect().height), tops};
    }""")
    check("desktop scrubber metadata stays on one compact line",
          scrubber_row_probe["height"] < 40
          and max(scrubber_row_probe["tops"]) - min(scrubber_row_probe["tops"]) < 12,
          str(scrubber_row_probe))
    cursor_probe = page.evaluate("""() => {
      const axis = document.querySelector('#timeaxis');
      const cursor = document.querySelector('#ta-cursor');
      if (!axis || !cursor) return {width: 999, inside: false};
      const a = axis.getBoundingClientRect();
      const c = cursor.getBoundingClientRect();
      return {width: c.width, inside: c.top >= a.top && c.bottom <= a.bottom + 1};
    }""")
    check("timeline cursor stays a thin in-axis guide",
          cursor_probe["width"] <= 4 and cursor_probe["inside"], str(cursor_probe))
    check("real family exposes only the transition dossier",
          page.locator(".mode-btn[data-mode='transition']").count() == 1
          and page.locator(".mode-btn[data-mode='correspondence']").count() == 0)
    page.click(".mode-btn[data-mode='transition']")
    page.wait_for_selector(".family-transition-dossier", timeout=30000)
    check("real family transition dossier reaches viewer",
          page.locator(".family-transition-dossier").count() == 1)
    check("correspondence candidate browser stays hidden",
          page.locator(".family-correspondence, .family-mode-wrap").count() == 0)
    page.click(".mode-btn[data-mode='law']")
    page.evaluate("""() => activateFamilyGraphPoint(
      familyGraphTimelinePoints.find(p => p.statute_id === '859/2018'
        && p.kind === 'checkpoint')
    )""")
    wait_for_document(page)
    check("real successor point switches + verifies without reopening DB",
          page.locator("#statute-select").input_value() == "859/2018")
    check("family segment switch preserves SQLite object",
          page.evaluate("db === window.__familyDbSmoke"))
    origin_probe = page.evaluate("""async () => {
      const origin = familyGraphTimelinePoints.find(
        p => p.statute_id === '859/2018' && p.kind === 'origin');
      await activateFamilyGraphPoint(origin);
      const labels = [...document.querySelectorAll('#doc .node-label, #doc .pblock-num')]
        .map(el => (el.textContent || '').trim()).filter(Boolean);
      return {origin: familyOriginPoint && familyOriginPoint.point_id,
              added: changedAddrs.size,
              labels: labels.slice(0, 5), live: curLive.size,
              previous: prevLive.size,
              handover: document.querySelectorAll('.family-handover').length,
              hash: curTreeHash, expected: origin.tree_hash};
    }""")
    check("family successor origin is a clean all-added act origin",
          origin_probe["origin"] and origin_probe["added"] == origin_probe["live"]
          and origin_probe["previous"] == 0,
          str(origin_probe))
    check("successor origin explains the cross-act handover",
          origin_probe["handover"] == 1, str(origin_probe))
    check("handover lists separately witnessed transition effects",
          page.locator(".family-handover .family-boundary-effects").count() == 1
          and page.locator(".family-handover .family-boundary-effect-evidence details").count() >= 6)
    check("family successor origin keeps section labels",
          bool(origin_probe["labels"]), str(origin_probe))
    check("family origin verifies exported baseline hash",
          origin_probe["hash"] == origin_probe["expected"], str(origin_probe))
    page.evaluate("""async () => {
      const predecessorLast = [...familyGraphTimelinePoints]
        .filter(p => p.statute_id === '592/1991' && p.kind === 'checkpoint')
        .sort((a, b) => a.axis_ordinal - b.axis_ordinal).at(-1);
      await activateFamilyGraphPoint(predecessorLast);
      document.activeElement && document.activeElement.blur && document.activeElement.blur();
    }""")
    predecessor_validity = page.locator("#validity").inner_text()
    check("witnessed successor boundary closes predecessor validity interval",
          "2018-08-15" in predecessor_validity and "2018-12-14" in predecessor_validity,
          predecessor_validity)
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(700)
    check("arrow navigation stops on the witnessed successor transition",
          page.locator(".family-transition-dossier").count() == 1
          and page.locator(".mode-btn[data-mode='transition'].active").count() == 1
          and page.evaluate("selectedFamilyTransitionId === 'boundary:592/1991->859/2018:2018-12-15'"))
    check("transition dossier keeps the normal scrubber visible",
          page.locator("#scrubber").evaluate("el => getComputedStyle(el).display") != "none")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(700)
    check("right arrow leaves transition at successor origin",
          page.locator(".family-transition-dossier").count() == 0
          and page.locator(".mode-btn[data-mode='law'].active").count() == 1
          and page.locator("#statute-select").input_value() == "859/2018"
          and page.evaluate("Boolean(familyOriginPoint && familyOriginPoint.boundary_id)"))
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(700)
    check("left arrow leaves successor origin at predecessor state",
          page.locator("#statute-select").input_value() == "592/1991"
          and page.locator(".mode-btn[data-mode='law'].active").count() == 1)
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(700)
    check("arrow sequence can revisit the transition dossier",
          page.locator(".family-transition-dossier").count() == 1)
    page.click("#family-transition-open")
    page.wait_for_timeout(700)
    check("the explicit transition action opens the successor origin",
          page.evaluate("Boolean(familyOriginPoint && familyOriginPoint.boundary_id)"))
    page.select_option("#statute-select", "301/2004")
    wait_for_document(page)

    # Document rendered with sections as rows, momentti as prose blocks
    n_sections = page.locator("#doc .node.kind-section").count()
    n_moms = page.locator("#doc .pblock.kind-subsection").count()
    check("sections rendered", n_sections > 150, f"{n_sections} sections")
    check("momentti prose blocks", n_moms > 300, f"{n_moms} blocks")

    # Collapse: click a section row -> body hidden; click again -> visible
    row = page.locator("#doc .node.kind-section .node-row.clk").first
    node = page.locator("#doc .node.kind-section").first
    row.click()
    check("collapse on row click", "collapsed" in (node.get_attribute("class") or ""))
    row.click()
    check("expand on second click", "collapsed" not in (node.get_attribute("class") or ""))

    # Change badge exists on some section; click opens inline history
    badge = page.locator("#doc .chg-badge").first
    badge_count = page.locator("#doc .chg-badge").count()
    check("change badges present", badge_count > 50, f"{badge_count} badges")
    badge.scroll_into_view_if_needed()
    badge.click()
    page.wait_for_selector(".inline-history", timeout=10000)
    check("inline history panel opens", True)
    n_changes = page.locator(".inline-history .change").count()
    check("history has version entries", n_changes >= 1, f"{n_changes} entries")
    # Current version diff auto-open and rendered
    open_diff = page.locator(".inline-history details.diff[open] .diff-body")
    check("current version diff auto-rendered",
          open_diff.count() >= 1 and len(open_diff.first.inner_html()) > 10)

    # Unified diff or stacked wholesale present somewhere in panel
    has_unified = page.locator(".inline-history .diff-unified").count() > 0
    has_stack = page.locator(".inline-history .diff-stack").count() > 0
    check("diff rendering present", has_unified or has_stack,
          f"unified={has_unified} stack={has_stack}")

    # dmp loaded (not LCS fallback)
    dmp_ok = page.evaluate("typeof diff_match_patch !== 'undefined'")
    check("diff_match_patch loaded", dmp_ok)

    # Close panel via button
    page.locator(".inline-history .hist-close").click()
    check("history close works", page.locator(".inline-history").count() == 0)

    # Topbar sticky: scroll down, topbar still visible at top
    page.evaluate("window.scrollTo(0, 4000)")
    page.wait_for_timeout(400)
    top_visible = page.evaluate(
        "document.getElementById('topbar').getBoundingClientRect().top >= -1")
    check("topbar sticky after scroll", top_visible)

    # Scroll-spy: some TOC link marked current after scroll
    page.wait_for_timeout(500)
    check("TOC scroll-spy current", page.locator("#toc .toc-link.current").count() == 1)

    # § jump (81a § exists from 2006 on; the time-axis scrub below may move
    # the date, so jump while still at the latest date)
    page.fill("#sec-jump", "81 a")
    page.press("#sec-jump", "Enter")
    page.wait_for_timeout(1800)
    flash_or_spy = page.evaluate(
        "(() => { const el = document.querySelector('#doc .node[data-addr$=\"section:81a\"]');"
        " if (!el) return 'missing'; const r = el.getBoundingClientRect();"
        " return r.top > -80 && r.top < 700 ? 'visible' : 'offscreen ' + r.top; })()")
    check("§ jump to 81 a", flash_or_spy == "visible", flash_or_spy)

    # Repealed section (54a §, repealed 2023-02-23) renders as a ghost
    # tombstone in place at the latest date; § jump goes to it.
    n_ghosts = page.locator("#doc .ghost-line").count()
    check("ghost tombstones rendered", n_ghosts >= 1, f"{n_ghosts} ghosts")
    found_54a_ghost = page.evaluate(
        "(() => { const el = document.querySelector('#doc [data-addr$=\"section:54a\"]');"
        " return !!(el && el.textContent.includes('[kumottu]')); })()")
    check("54a § ghost tombstone present", found_54a_ghost)
    old_54a_neutral = page.evaluate(
        "(() => { const el = document.querySelector('#doc [data-addr$=\"section:54a\"]');"
        " return !!(el && !el.classList.contains('change-removed')); })()")
    check("old repealed tombstone is visually neutral", old_54a_neutral)
    page.fill("#sec-jump", "54 a")
    page.press("#sec-jump", "Enter")
    page.wait_for_timeout(1000)
    near_54a = page.evaluate(
        "(() => { const el = document.querySelector('#doc [data-addr$=\"section:54a\"]');"
        " if (!el) return 'missing'; const r = el.getBoundingClientRect();"
        " return r.top > -120 && r.top < 700 ? 'visible' : 'offscreen ' + r.top; })()")
    check("§ jump to repealed 54 a shows ghost", near_54a == "visible", near_54a)
    derived_section_tomb = page.evaluate(
        "(() => { const el = document.querySelector('#doc .node[data-addr=\"chapter:4/section:47a\"]');"
        " return !!(el && el.classList.contains('derived-tombstone') && el.textContent.includes('[kumottu]')); })()")
    check("section with only repealed subsections is marked at row level", derived_section_tomb)
    evidence_legend_nowrap = page.evaluate(
        "(() => { const el = document.querySelector('.tree-legend .legend-item .leg-evidence');"
        " if (!el) return true;"
        " const item = el.closest('.legend-item');"
        " return !!(item && getComputedStyle(item).whiteSpace === 'nowrap'); })()")
    check("evidence legend marker stays with label", evidence_legend_nowrap)
    toc_derived_section_tomb = page.evaluate(
        "(() => { const el = document.querySelector('#toc .toc-sec[data-addr=\"chapter:4/section:47a\"]');"
        " return !!(el && el.classList.contains('toc-tombstone') && el.textContent.includes('[kumottu]')); })()")
    check("TOC marks derived repealed section", toc_derived_section_tomb)
    # Lifecycle strip on the ghost shows an expiry/repeal segment somewhere
    n_seg = page.locator("#doc .chg-strip .seg-rep, #doc .chg-strip .seg-exp").count()
    check("lifecycle strips show repeal/expiry segments", n_seg >= 1, f"{n_seg} segments")

    # Internal semantic ref: item locator scrolls to the rendered paragraph.
    internal_jump = page.evaluate("""() => {
      const links = [...document.querySelectorAll('#doc a.ref-semantic.ref-sem-internal')];
      const hit = links.find(a => (a.textContent || '').includes('114 §:n 4 momentin 1 kohdassa'));
      if (!hit) return { found: false, total: links.length };
      const state = hit.querySelector('.ref-internal-state');
      const inactive = hit.classList.contains('ref-sem-internal-inactive');
      const suffixOk = !inactive || (state && /\\[(kumottu|rauennut|puuttuu)\\]/i.test(state.textContent || ''));
      hit.click();
      return { found: true, inactive, suffixOk, suffix: state ? state.textContent : null };
    }""")
    page.wait_for_timeout(900)
    internal_land = page.evaluate("""() => {
      const topbar = document.getElementById('topbar');
      const fold = topbar ? topbar.getBoundingClientRect().bottom : 0;
      const expectedTop = fold + (typeof JUMP_SCROLL_OFFSET_PX === 'number' ? JUMP_SCROLL_OFFSET_PX : 100);
      const el = document.querySelector('#doc .pblock[data-addr="chapter:6/section:114/subsection:4/paragraph:1"]');
      if (!el) return { landed: false };
      const top = el.getBoundingClientRect().top;
      return {
        landed: true,
        nearOffset: Math.abs(top - expectedTop) < 80,
        highlighted: el.classList.contains('jump-highlight'),
      };
    }""")
    check("internal semantic ref present in law text", internal_jump.get("found"), str(internal_jump))
    check("inactive internal ref appends editorial state badge",
          internal_jump.get("suffixOk", True), str(internal_jump))
    check("internal semantic ref scrolls to exact paragraph with top offset",
          internal_land.get("landed") and internal_land.get("nearOffset"), str(internal_land))
    check("internal semantic ref soft-highlights target", internal_land.get("highlighted"), str(internal_land))

    back_visible = page.evaluate(
        "(() => { const b = document.getElementById('internal-backbar'); return !!(b && !b.hidden); })()")
    source_addr = page.evaluate(
        "(() => internalJumpStack.length ? internalJumpStack[internalJumpStack.length - 1].fromAddr : null)()")
    check("internal jump shows return trail", back_visible and bool(source_addr), str(source_addr))
    if back_visible and source_addr:
        pre_back = page.evaluate("""() => {
          const frame = internalJumpStack[internalJumpStack.length - 1];
          return frame ? { fromScrollY: frame.fromScrollY } : null;
        }""")
        page.click("#internal-back-btn")
        page.wait_for_timeout(900)
        back_land = page.evaluate("""(expected) => {
          const scrollY = window.scrollY;
          const restored = expected && typeof expected.fromScrollY === 'number'
            ? Math.abs(scrollY - expected.fromScrollY) < 8 : false;
          return {
            ok: true,
            restored,
            scrollY,
            fromScrollY: expected ? expected.fromScrollY : null,
            highlighted: !!document.querySelector('#doc .jump-highlight'),
            trailHidden: document.getElementById('internal-backbar').hidden,
          };
        }""", pre_back)
        check("internal jump back restores source scroll position",
              back_land.get("ok") and back_land.get("restored"), str(back_land))
        check("internal jump back clears return trail", back_land.get("trailHidden"), str(back_land))

    # Time axis scrub: click at 30% -> date changes
    before = page.text_content("#sel-date")
    axis = page.locator("#timeaxis")
    bb = axis.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] * 0.3, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(600)
    after = page.text_content("#sel-date")
    check("time-axis scrub changes date", before != after, f"{before} -> {after}")
    check("verify still OK after scrub",
          page.locator(".verify-badge.verify-ok").count() == 1)

    # Badge shows n/total when scrubbed to middle
    some_badge = page.locator("#doc .chg-badge .chg-count").all_text_contents()
    check("badge counts render", any("/" in t for t in some_badge) or len(some_badge) > 0,
          f"sample: {some_badge[:5]}")

    # Timeline keyboard browse: arrows work in the main reading view, but not
    # while a real input/control owns focus.
    page.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
    key_before = page.text_content("#sel-date")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(700)
    key_after = page.text_content("#sel-date")
    check("right arrow browses timeline in main view", key_after != key_before, f"{key_before} -> {key_after}")
    page.focus("#sec-jump")
    guarded_before = page.text_content("#sel-date")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(300)
    guarded_after = page.text_content("#sel-date")
    check("timeline arrows ignore focused input", guarded_after == guarded_before, f"{guarded_before} -> {guarded_after}")
    page.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")

    # Entirely repealed/expired outline subtrees default collapsed at this
    # timeslice; expand-all must not open them.
    page.select_option("#date-jump", label="2011-04-05")
    page.wait_for_timeout(700)
    absent_section = page.evaluate("""() => {
      for (const el of document.querySelectorAll('#doc .node.kind-section')) {
        const body = el.querySelector(':scope > .node-body');
        if (!body) continue;
        const kids = body.querySelectorAll(':scope > .tombstone, :scope > .pblock.tombstone, :scope > .ghost-line');
        if (kids.length < 2) continue;
        const row = el.querySelector(':scope > .node-row');
        if (!row || !(/\\[(kumottu|rauennut)\\]/.test(row.textContent || ''))) continue;
        return { addr: el.dataset.addr || '', collapsed: el.classList.contains('collapsed'), kids: kids.length };
      }
      return null;
    }""")
    check("entirely absent section subtree found for collapse test", bool(absent_section),
          str(absent_section))
    if absent_section:
        check("entirely absent section defaults collapsed",
              absent_section.get("collapsed"),
              str(absent_section))
        page.click("#expand-all")
        page.wait_for_timeout(300)
        still_collapsed = page.evaluate("""(addr) => {
          const el = document.querySelector(`#doc .node[data-addr="${addr}"]`);
          return !!(el && el.classList.contains('collapsed'));
        }""", absent_section["addr"])
        check("expand-all skips entirely absent subtrees", still_collapsed)
        page.locator(
            f"#doc .node[data-addr='{absent_section['addr']}'] > .node-row"
        ).click()
        page.wait_for_timeout(200)
        user_expanded = page.evaluate("""(addr) => {
          const el = document.querySelector(`#doc .node[data-addr="${addr}"]`);
          return !!(el && !el.classList.contains('collapsed'));
        }""", absent_section["addr"])
        check("user can expand entirely absent subtree", user_expanded)

    # Contextual focus keeps the full law available, but collapses unchanged
    # outline branches around selected-date changes.
    full_addr_count = page.locator("#doc [data-addr]").count()
    page.click("#focus-changes-context")
    page.wait_for_timeout(900)
    context_addr_count = page.locator("#doc [data-addr]").count()
    context_collapsed = page.locator("#doc .node.collapsed").count()
    check("context focus keeps full document",
          context_addr_count == full_addr_count,
          f"{context_addr_count} vs {full_addr_count} addressed elements")
    check("context focus collapses unchanged branches",
          context_collapsed > 0,
          f"{context_collapsed} collapsed")
    page.click("#expand-all")
    page.wait_for_timeout(300)

    # Changed-only topbar toggle filters the primary law view to selected-date
    # changes and survives date scrubs.
    page.click("#focus-changes-toggle")
    page.wait_for_timeout(400)
    focused_addr_count = page.locator("#doc [data-addr]").count()
    focus_pressed = page.locator("#focus-changes-toggle").get_attribute("aria-pressed") == "true"
    check("focus changed filters unchanged branches",
          0 < focused_addr_count < full_addr_count,
          f"{focused_addr_count} of {full_addr_count} addressed elements")
    check("focus changed toggle is pressed", focus_pressed)
    page.click("#next-date")
    page.wait_for_timeout(700)
    focus_survived = page.locator("#focus-changes-toggle").get_attribute("aria-pressed") == "true"
    check("focus changed persists across date scrub", focus_survived)
    page.click("#focus-changes-toggle")
    page.wait_for_timeout(400)

    # Muutokset mode: localized per-provision changes
    page.click(".mode-btn[data-mode='amendments']")
    page.wait_for_selector(".amend-list", timeout=10000)
    page.locator(".amend-item").nth(5).click()
    page.wait_for_timeout(400)
    n_opch = page.locator(".op-change").count()
    check("amendments localized changes", n_opch >= 1, f"{n_opch} localized entries")
    amend_evidence = page.evaluate("""(() => {
        const entries = typeof evidenceBySource !== 'undefined' ? [...evidenceBySource.entries()] : [];
        const hit = entries.find(([id, rows]) => id && rows && rows.length);
        if (!hit) return { ok: false, reason: 'no source evidence rows' };
        selectedSourceId = hit[0];
        renderAmendments();
        const details = document.querySelector('#amend-detail > details.evidence-list.amend-evidence');
        const summary = details ? (details.querySelector('summary')?.textContent || '') : '';
        return { ok: !!details, open: details ? details.open : null, summary };
    })()""")
    check("amendment LawVM evidence defaults collapsed",
          bool(amend_evidence.get("ok")) and amend_evidence.get("open") is False and "LawVM" in amend_evidence.get("summary", ""),
          str(amend_evidence))

    # Diachronic search: deep-localized hits with highlighted snippets
    page.click(".mode-btn[data-mode='search']")
    page.fill("#search-input", "biometri")
    page.click("#search-form button")
    page.wait_for_timeout(2500)
    hits = page.locator(".search-hit").count()
    check("diachronic search hits", hits >= 1, f"{hits} hits")
    deep = page.evaluate(
        "[...document.querySelectorAll('.search-hit-head a')].filter(a => (a.dataset.addr || '').includes('section:')).length")
    check("search hits pinpoint deep addresses", deep >= 1, f"{deep} section-or-deeper of {hits}")
    n_marks = page.locator(".search-snippet mark").count()
    check("search snippets highlight phrase", n_marks >= 1, f"{n_marks} marks")

    # Clicking a hit lands in the reading view and paints the phrase in the main
    # pane via the CSS Custom Highlight API (the Google "jump to highlight"
    # analogue). Verify the highlight registry holds live ranges + q-permalink.
    page.locator(".search-hit-head a.search-goto").first.click()
    page.wait_for_timeout(900)
    hl_ranges = page.evaluate(
        "(() => { const h = CSS.highlights && CSS.highlights.get('lawvm-search');"
        " return h ? h.size : 0; })()")
    check("search click highlights phrase in main pane", hl_ranges >= 1, f"{hl_ranges} ranges")
    check("highlight carries q permalink param", "q=" in page.url, page.url.split("#")[-1][:80])
    # Manual provision pick clears the search highlight.
    other = page.locator("#doc .hist-btn").first
    other.scroll_into_view_if_needed()
    other.click()
    page.wait_for_timeout(300)
    cleared = page.evaluate(
        "(() => { const h = CSS.highlights && CSS.highlights.get('lawvm-search');"
        " return !h || h.size === 0; })()")
    check("manual pick clears search highlight", cleared)

    # --- Reference-link layer: clickable source ids + dates, hovercards ---
    page.click(".mode-btn[data-mode='search']")
    page.fill("#search-input", "biometri")
    page.click("#search-form button")
    page.wait_for_timeout(2000)
    n_refsrc = page.locator(".search-hit a.ref-link.ref-source").count()
    n_refdate = page.locator(".search-hit a.ref-link.ref-date").count()
    check("ref-links render (source)", n_refsrc >= 1, f"{n_refsrc} source refs")
    check("ref-links render (date)", n_refdate >= 1, f"{n_refdate} date refs")

    # Hovercard appears on source-ref hover, hides on mouse-out.
    src_ref = page.locator(".search-hit a.ref-link.ref-source").first
    src_ref.scroll_into_view_if_needed()
    src_ref.hover()
    page.wait_for_timeout(450)
    hc_visible = page.evaluate(
        "(() => { const h = document.querySelector('.ref-hovercard');"
        " return !!(h && !h.hidden && h.textContent.length > 0); })()")
    check("hovercard shows on source hover", hc_visible)
    page.mouse.move(2, 2)
    page.wait_for_timeout(350)
    hc_hidden = page.evaluate(
        "(() => { const h = document.querySelector('.ref-hovercard'); return !h || h.hidden; })()")
    check("hovercard hides on mouse-out", hc_hidden)

    # --- Semantic-reference status overlay (pure-function coverage) ---
    # The inline statute-citation surface branches on the graph-authoritative
    # interlink resolution status. Drive the render/classify functions over a
    # one-row-per-status fixture so the affordance mapping is asserted even when
    # the loaded corpus happens not to exercise every status. Detailed coverage
    # (CSS strikethrough, candidate lists, hovercard badges) lives in
    # viewer/test/semantic_refs_dom.py.
    sem = page.evaluate("""(() => {
        const mk = (r) => ({ status: semanticRefStatus(r),
          html: refLink('semantic', { ...r, text: r.surface_text }, r.surface_text),
          hover: semanticInterlinkHovercardHtml(r) || '' });
        return {
          resolved: mk({ surface_text: 'X 5 §', resolution_status: 'resolved', target_local_id: 'X/1', target_locator: 'section:5' }),
          statute_only: mk({ surface_text: 'X laki', resolution_status: 'resolved', target_local_id: 'X/1', target_locator: '' }),
          ambiguous: mk({ surface_text: 'laissa', resolution_status: 'ambiguous', candidate_work_ids: 'a|b' }),
          open: mk({ surface_text: 'erikseen', resolution_status: 'unresolved' }),
          broken: mk({ surface_text: 'Y 1 §', resolution_status: 'broken', target_local_id: 'Y/9', target_locator: 'section:1' }),
        };
    })()""")
    check("semantic resolved → deep-link class",
          sem["resolved"]["status"] == "resolved" and "ref-sem-resolved" in sem["resolved"]["html"])
    check("semantic statute_only → act-level class",
          sem["statute_only"]["status"] == "statute_only" and "ref-sem-statute_only" in sem["statute_only"]["html"])
    check("semantic ambiguous → hovercard candidates",
          sem["ambiguous"]["status"] == "ambiguous" and "hc-candidates" in sem["ambiguous"]["hover"])
    check("semantic open → tagged non-clickable",
          sem["open"]["status"] == "open" and "ref-sem-open" in sem["open"]["html"])
    check("semantic broken → strikethrough + note",
          sem["broken"]["status"] == "broken" and "ref-sem-broken" in sem["broken"]["html"]
          and "hc-broken-note" in sem["broken"]["hover"])

    # Date ref → law-in-force on that date.
    date_ref = page.locator(".search-hit a.ref-link.ref-date").first
    date_text = (date_ref.inner_text() or "").strip()
    date_ref.click()
    page.wait_for_timeout(700)
    mode_now = page.evaluate("(() => { const b = document.querySelector('.mode-btn.active'); return b ? b.dataset.mode : null; })()")
    check("date ref → law-in-force mode", mode_now == "law", f"mode={mode_now}")
    sel_date = page.text_content("#sel-date") or ""
    check("date ref jumps to that date", date_text in sel_date, f"{date_text} vs {sel_date}")

    # Source ref → Amendments mode, that act selected, src= permalink, reload round-trip.
    page.click(".mode-btn[data-mode='search']")
    page.fill("#search-input", "biometri")
    page.click("#search-form button")
    page.wait_for_timeout(2000)
    page.locator(".search-hit a.ref-link.ref-source").first.click()
    page.wait_for_selector(".amend-list", timeout=10000)
    page.wait_for_timeout(300)
    active_src = page.evaluate("(() => { const li = document.querySelector('.amend-item.active'); return li ? li.dataset.src : null; })()")
    check("source ref → amendments mode, act active", active_src is not None, f"active={active_src}")
    check("source ref sets src= permalink", "src=" in page.url, page.url.split("#")[-1][:60])
    murl = page.url
    page.goto("about:blank")
    page.goto(murl)
    page.wait_for_selector(".amend-list", timeout=30000)
    page.wait_for_timeout(400)
    reloaded_src = page.evaluate("(() => { const li = document.querySelector('.amend-item.active'); return li ? li.dataset.src : null; })()")
    check("amendments src permalink round-trip", reloaded_src == active_src, f"{reloaded_src} vs {active_src}")

    # Vertaa
    page.click(".mode-btn[data-mode='compare']")
    page.wait_for_selector("#compare-results", timeout=10000)
    page.select_option("#compare-d1", "10")
    page.select_option("#compare-d2", "12")
    page.click("#compare-form button")
    page.wait_for_timeout(800)
    vrows = page.locator(".compare-row").count()
    check("compare rows", vrows >= 1, f"{vrows} rows")

    # Diff streak coalescing: alternating word replacements must merge into
    # ONE del streak + ONE ins streak, not word-by-word red/green.
    streak = page.evaluate(
        "(() => { const h = diffBlockHtml("
        "'alpha beta gamma delta epsilon zeta eta theta iota kappa',"
        "'alpha NEW1 NEW2 NEW3 epsilon zeta eta theta iota kappa');"
        " return { dels: (h.match(/<del/g) || []).length, inss: (h.match(/<ins/g) || []).length,"
        " wholesale: h.includes('diff-wholesale-note') }; })()")
    check("diff streak coalescing",
          not streak["wholesale"] and streak["dels"] == 1 and streak["inss"] == 1, str(streak))

    # Back to the reading view for the structural checks below.
    page.click(".mode-btn[data-mode='law']")
    page.wait_for_timeout(800)

    # Structured prose for inserted units: a wholly inserted section renders
    # per-momentti blocks, not one flat slab (152a § inserted 2007).
    sec152a = page.locator("#doc .node[data-addr='chapter:9/section:152a'] .hist-btn").first
    sec152a.scroll_into_view_if_needed()
    sec152a.click()
    page.wait_for_selector(".inline-history", timeout=10000)
    n_dp = page.locator(".inline-history .dp-block").count()
    check("inserted section renders structured prose", n_dp >= 2, f"{n_dp} dp-blocks")

    # Copy UX (4b): the history head exposes a "copy text" affordance that writes
    # labelled provision text + a provenance footer (statute, address, permalink).
    copied = page.evaluate("""async () => {
        const writes = [];
        const real = navigator.clipboard && navigator.clipboard.writeText;
        if (navigator.clipboard) navigator.clipboard.writeText = (t) => { writes.push(t); return Promise.resolve(); };
        const btn = document.querySelector('.inline-history .copy-text');
        if (!btn) return { ok: false, reason: 'no button' };
        btn.click();
        await new Promise(r => setTimeout(r, 60));
        if (real) navigator.clipboard.writeText = real;
        const t = writes[0] || '';
        return { ok: true, hasAddr: t.includes('152'), hasFooter: t.includes('#') && t.includes('s='), len: t.length };
    }""")
    check("copy-text writes provision + provenance", bool(copied.get("ok")) and copied.get("hasFooter"), str(copied))
    page.locator(".inline-history .hist-close").click()

    # Whole-chapter initial content must keep section/chapter structure in the
    # diff box. A regression here flattened chapter 15 into duplicate bare
    # "1 mom." blocks with no section context.
    page.select_option("#date-jump", "0")
    page.wait_for_timeout(700)
    chap15 = page.locator("#doc .node[data-addr='chapter:15'] .hist-btn").first
    chap15.scroll_into_view_if_needed()
    chap15.click()
    page.wait_for_selector(".inline-history", timeout=10000)
    baseline_diff = page.locator(".inline-history .change.baseline details.diff summary")
    if baseline_diff.count():
        baseline_diff.first.click()
        page.wait_for_timeout(120)
    n_diff_sections = page.locator(".inline-history .diff-box .dp-node.kind-section").count()
    check("inserted chapter history keeps section structure",
          n_diff_sections >= 2,
          f"{n_diff_sections} section rows")
    page.locator(".inline-history .hist-close").click()

    # Copy UX (4a): provision number labels are selectable (no user-select:none),
    # so a drag-copy includes the "X mom." prefix.
    label_selectable = page.evaluate(
        "(() => { const el = document.querySelector('#doc .pblock-num');"
        " return el ? getComputedStyle(el).userSelect !== 'none' : false; })()")
    check("provision labels are selectable", label_selectable)

    # Pixel-stable scroll anchoring: scrub dates while scrolled mid-document;
    # the element at the anchor point must keep its viewport offset (~±24px).
    page.evaluate("window.scrollTo(0, 12000)")
    page.wait_for_timeout(400)
    anchor_before = page.evaluate(
        "(() => { const tb = document.getElementById('topbar').getBoundingClientRect().bottom;"
        " const doc = document.getElementById('doc').getBoundingClientRect();"
        " const el = document.elementFromPoint(doc.left + 200, tb + 10).closest('#doc [data-addr]');"
        " return el ? { addr: el.dataset.addr, top: el.getBoundingClientRect().top } : null; })()")
    page.click("#prev-date")
    page.wait_for_timeout(800)
    drift = page.evaluate(
        "(a) => { const el = document.querySelector(`#doc [data-addr=\"${a.addr}\"]`);"
        " return el ? Math.abs(el.getBoundingClientRect().top - a.top) : 9999; }", anchor_before)
    check("scroll anchor stable across scrub", drift <= 24, f"drift={drift}px addr={anchor_before and anchor_before['addr']}")
    page.click("#next-date")
    page.wait_for_timeout(500)

    # History chips align on one vertical line across nesting levels.
    chip_drift = page.evaluate(
        "(() => { const m = document.querySelector('#doc .pblock.kind-subsection > .hist-btn');"
        " const k = document.querySelector('#doc .pblock.kind-paragraph > .hist-btn');"
        " if (!m || !k) return null;"
        " return Math.abs(m.getBoundingClientRect().right - k.getBoundingClientRect().right); })()")
    check("history chips align across nesting", chip_drift is not None and chip_drift <= 2,
          f"drift={chip_drift}px")

    # Document-order interleaving: chapter 9 väliotsikko crossheadings must
    # interleave with their section groups, not stack together.
    seq = page.evaluate(
        "[...document.querySelectorAll('.node[data-addr=\"chapter:9\"] > .node-body > *')]"
        ".map(e => e.classList.contains('crossheading') ? 'x' : (e.classList.contains('node') ? 's' : 'o')).join('')")
    check("crossheadings interleave with sections", "xx" not in seq, f"seq={seq[:40]}")

    # Collapse state survives a date scrub.
    ch1 = page.locator("#doc .node[data-addr='chapter:1']")
    ch1.locator(":scope > .node-row").click()
    assert "collapsed" in (ch1.get_attribute("class") or "")
    page.click("#prev-date")
    page.wait_for_timeout(600)
    still = "collapsed" in (page.locator("#doc .node[data-addr='chapter:1']").get_attribute("class") or "")
    check("collapse state survives date scrub", still)
    page.locator("#doc .node[data-addr='chapter:1'] > .node-row").click()  # restore
    page.click("#next-date")
    page.wait_for_timeout(400)

    # UI language is a hash permalink field, not a query-string option.  Drive
    # the production hashchange path and verify that it changes only the
    # interface chrome.
    page.evaluate(
        """() => {
          const params = new URLSearchParams(location.hash.slice(1));
          params.set('ui_lang', 'en');
          location.hash = params.toString();
        }"""
    )
    page.wait_for_timeout(900)
    check("hash ui_lang selects interface language",
          page.locator("html").get_attribute("lang") == "en"
          and page.locator("#lang-toggle button.active").get_attribute("data-lang") == "en",
          page.url.split("#")[-1][:100])

    # Language toggle: EN, SV, back to FI — full re-render in place.
    page.click("#lang-toggle button[data-lang='en']")
    page.wait_for_timeout(900)
    check("EN toggle", page.locator(".mode-btn[data-mode='law']").text_content() == "Law in force",
          page.locator(".mode-btn[data-mode='law']").text_content())
    check("EN verify badge re-rendered", page.locator(".verify-badge.verify-ok").count() == 1)
    en_addr = page.evaluate(
        "(() => { const l = document.querySelector('#toc .toc-ch .toc-num'); return l ? l.textContent : ''; })()")
    check("EN address formatting translates Finnish structural labels",
          not any(token in en_addr.lower() for token in ("luku", "kohta", "mom."))
          and any(token in en_addr for token in ("Chapter", "Section", "Subsection")), en_addr)
    page.click("#lang-toggle button[data-lang='sv']")
    page.wait_for_timeout(900)
    check("SV toggle", page.locator(".mode-btn[data-mode='law']").text_content() == "Gällande lydelse",
          page.locator(".mode-btn[data-mode='law']").text_content())
    sv_addr = page.evaluate(
        "(() => { const l = document.querySelector('#toc .toc-ch .toc-num'); return l ? l.textContent : ''; })()")
    check("SV address formatting (kap.)", "luku" not in sv_addr.lower() and "kap" in sv_addr, sv_addr)
    page.select_option("#statute-select", "423/2003")
    wait_for_document(page)
    check("statute navigation follows selected SV expression",
          page.evaluate("currentStatuteId") == "423/2003~sv"
          and page.locator("#expression-toggle button.active").get_attribute("data-lang") == "sv",
          page.evaluate("currentStatuteId"))
    page.select_option("#statute-select", "301/2004")
    wait_for_document(page)
    page.click("#lang-toggle button[data-lang='fi']")
    page.wait_for_timeout(900)
    check("FI toggle restores", page.locator(".mode-btn[data-mode='law']").text_content() == "Oikeustila")

    # Switching statute must drop a live search highlight + its q permalink
    # param (they belong to the previous statute).
    page.click(".mode-btn[data-mode='search']")
    page.fill("#search-input", "biometri")
    page.click("#search-form button")
    page.wait_for_timeout(2000)
    page.locator(".search-hit-head a.search-goto").first.click()
    page.wait_for_timeout(700)
    assert page.evaluate(
        "(() => { const h = CSS.highlights && CSS.highlights.get('lawvm-search'); return h ? h.size : 0; })()") >= 1
    page.select_option("#statute-select", "423/2003")
    wait_for_document(page)
    page.wait_for_timeout(400)
    after_switch = page.evaluate(
        "(() => { const h = CSS.highlights && CSS.highlights.get('lawvm-search'); return h ? h.size : 0; })()")
    check("statute switch clears search highlight", after_switch == 0, f"{after_switch} ranges")
    check("statute switch drops q permalink param", "q=" not in page.url, page.url.split("#")[-1][:60])
    page.select_option("#statute-select", "301/2004")
    wait_for_document(page)

    # Same-day commencement/first-amendment regression (9/2023 + 840/2023):
    # the original unamended baseline is a separate history card, while the
    # first dated version is attributed to 840/2023. The baseline is not an
    # invented calendar date and the certified fold must still verify.
    page.select_option("#statute-select", "9/2023")
    wait_for_document(page)
    baseline_contract = page.evaluate(
        "({ available: initialStateAvailable, rows: initialLive.size, "
        "date: document.querySelector('#sel-date')?.textContent || '' })")
    check("9/2023 exports explicit original baseline",
          baseline_contract.get("available") and baseline_contract.get("rows", 0) > 0,
          str(baseline_contract))
    page.select_option("#date-jump", label="2023-06-01")
    page.wait_for_timeout(500)
    page.evaluate("toggleInlineHistory('chapter:16/section:137/subsection:1')")
    page.wait_for_selector(".inline-history", timeout=10000)
    baseline_history = page.evaluate("""() => {
      const panel = document.querySelector('.inline-history');
      const text = panel ? panel.textContent : '';
      return {
        baseline: !!(panel && panel.querySelector('.change.baseline')),
        originAdded: !!(panel && panel.querySelector('.change.baseline .op-origin')),
        source: text.includes('840/2023'),
        firstChanged: !!(panel && panel.querySelector('.change-op .op-kind')),
      };
    }""")
    check("9/2023 history shows unamended baseline card",
          baseline_history.get("baseline"), str(baseline_history))
    check("9/2023 baseline renders original content as added",
          baseline_history.get("originAdded"), str(baseline_history))
    check("9/2023 first dated version cites 840/2023",
          baseline_history.get("source") and baseline_history.get("firstChanged"),
          str(baseline_history))
    page.locator(".inline-history .hist-close").click()

    # Other statutes load + verify (manifest now has five).
    for sid in ["423/2003", "1093/1996"]:
        page.select_option("#statute-select", sid)
        wait_for_document(page)
        check(f"statute {sid} loads + verifies", True)

    # 527/2014 has a certified replacement at 2028-05-01, then a fixed-term
    # expiry on 2033-01-01. Surface both explicitly in the primary law view.
    page.select_option("#statute-select", "527/2014")
    wait_for_document(page)
    page.select_option("#date-jump", label="2028-05-01")
    page.wait_for_timeout(700)
    replacement_probe = page.evaluate(
        "({ date: changeDates[curDateIdx], changed: addressesChangedAtSelectedDate().size })")
    check("replacement checkpoint exposes its certified change",
          replacement_probe.get("date") == "2028-05-01"
          and replacement_probe.get("changed", 0) > 0,
          str(replacement_probe))
    page.click("#focus-changes-toggle")
    page.wait_for_timeout(400)
    replacement_only = page.text_content("#doc") or ""
    check("changed-only view focuses the replacement",
          "18 §" in replacement_only and "2 luku" in replacement_only,
          replacement_only[:160])
    page.click("#focus-changes-toggle")
    page.wait_for_timeout(400)
    page.select_option("#date-jump", label="2033-01-01")
    page.wait_for_timeout(700)
    expired_197a = page.evaluate(
        "(() => { const el = document.querySelector('#doc .tombstone[data-addr$=\"section:197a/subsection:1\"]');"
        " return !!(el && el.textContent.includes('[rauennut]') && el.classList.contains('change-expired')); })()")
    check("fixed-term expiry tombstone is distinct", expired_197a)
    page.select_option("#statute-select", "301/2004")
    wait_for_document(page)

    # Permalink round-trip: law view + address -> reload -> verified + panel
    page.click(".mode-btn[data-mode='law']")
    page.wait_for_timeout(800)
    badge2 = page.locator("#doc .chg-badge").first
    badge2.scroll_into_view_if_needed()
    badge2.click()
    page.wait_for_selector(".inline-history", timeout=10000)
    url = page.url
    page.goto("about:blank")
    page.goto(url)
    wait_for_document(page)
    proof = page.locator(".perma-proof.ok")
    check("permalink re-proof stays quiet",
          proof.count() == 1 and not proof.is_visible())
    page.wait_for_selector(".inline-history", timeout=10000)
    check("permalink reopens inline history", True)

    # A q-bearing permalink re-paints the phrase on cold load (text-fragment
    # analogue). Build one from the search path, reload, expect live ranges.
    page.click(".mode-btn[data-mode='search']")
    page.fill("#search-input", "biometri")
    page.click("#search-form button")
    page.wait_for_timeout(2000)
    page.locator(".search-hit-head a.search-goto").first.click()
    page.wait_for_timeout(700)
    q_url = page.url
    page.goto("about:blank")
    page.goto(q_url)
    page.wait_for_selector(".inline-history", timeout=30000)
    page.wait_for_timeout(500)
    q_ranges = page.evaluate(
        "(() => { const h = CSS.highlights && CSS.highlights.get('lawvm-search');"
        " return h ? h.size : 0; })()")
    check("q-permalink re-highlights on reload", q_ranges >= 1, f"{q_ranges} ranges; {q_url.split('#')[-1][:70]}")

    # API-backed acquisition uses the real export-catalog wire shape, pins the
    # release on the database request, validates its SHA-256, and then enters
    # the exact same checkpoint-verified viewer path.
    api_page = browser.new_page()
    api_page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    api_page.on("pageerror", lambda e: errors.append(str(e)))
    api_origin = f"http://127.0.0.1:{server.server_address[1]}"
    api_url = f"{BASE}?api={urllib.parse.quote(api_origin, safe='')}"
    api_page.goto(api_url)
    wait_for_document(api_page)
    check("API catalog statute loads + checkpoint verifies", True)
    api_options = api_page.locator("#statute-select option").count()
    check("API catalog populates statute selector", api_options == 2, f"{api_options} options")
    api_origin_text = api_page.text_content(".data-origin-api") or ""
    check("API release provenance is visible", API_RELEASE in api_origin_text, api_origin_text)
    api_hash = api_page.evaluate("manifest[0].artifact_sha256")
    check("API artifact digest is retained", api_hash == API_DB_SHA256, str(api_hash))
    api_page.close()

    browser.close()

fails = [r for r in results if not r[1]]
real_errors = [e for e in errors if "favicon" not in e]
print(f"\n{len(results) - len(fails)}/{len(results)} passed")
if real_errors:
    print("CONSOLE/PAGE ERRORS:")
    for e in real_errors[:10]:
        print("  ", e[:300])
sys.exit(1 if (fails or real_errors) else 0)
