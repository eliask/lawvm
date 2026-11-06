#!/usr/bin/env python3
"""Actual Chromium/SQL.js session and required-content regression.

Run: uv run --no-project --with playwright python viewer/test/session_content_smoke.py
Uses checked-in exports and a private, self-consistently pinned altered fixture;
that alteration tests per-blob binding, not a bypass of the artifact pin.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import glob
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading

from playwright.sync_api import sync_playwright  # ty: ignore[unresolved-import]

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"


class Handler(SimpleHTTPRequestHandler):
    altered = b""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self):
        if self.path == "/altered.db":
            self.send_response(200)
            self.send_header("Content-Type", "application/x-sqlite3")
            self.send_header("Content-Length", str(len(self.altered)))
            self.end_headers()
            self.wfile.write(self.altered)
            return
        super().do_GET()


def launch_browser(playwright):
    expected = Path(playwright.chromium.executable_path)
    if expected.exists():
        return playwright.chromium.launch()
    cached = sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome")))
    if not cached:
        raise RuntimeError("Chromium unavailable; browser qualification incomplete")
    return playwright.chromium.launch(executable_path=cached[-1])


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="viewer-browser-", dir=ROOT / ".tmp") as temporary:
        altered = Path(temporary) / "altered.db"
        shutil.copyfile(VIEWER / "data/423-2003.db", altered)
        with sqlite3.connect(altered) as connection:
            def change(node):
                if node.get("text"):
                    node["text"] = "SYNTHETIC_SUBSTITUTED_BROWSER_VALUE"
                    return True
                return any(change(child) for child in node.get("children", []))
            for content_hash, content_json in connection.execute("SELECT content_hash,content_json FROM content_blobs").fetchall():
                node = json.loads(content_json)
                if change(node):
                    connection.execute("UPDATE content_blobs SET content_json=? WHERE content_hash=?", (json.dumps(node), content_hash))
        Handler.altered = altered.read_bytes()
        pin = hashlib.sha256(Handler.altered).hexdigest()
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(VIEWER)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with sync_playwright() as playwright:
                browser = launch_browser(playwright)
                page = browser.new_page()
                page.goto(base + "/statute-timeline.html")
                page.wait_for_selector("#doc", timeout=60000)
                page.evaluate("loadStatute('423/2003')")
                page.wait_for_function("currentStatuteId === '423/2003' && curVerificationStatus === 'ok'")
                assert "Kansalliskielet" in page.inner_text("#doc")
                print("PASS actual exported work renders with verified structural content", flush=True)
                await_url = page.evaluate("manifestEntryForId('301/2004').db")
                page.route("**/" + await_url, lambda route: route.abort())
                page.evaluate("loadStatute('301/2004')")
                page.evaluate("setUiLang('sv')")
                assert page.evaluate("currentStatuteId === null && db === null && changeDates.length === 0")
                assert page.locator("#doc").count() == 0
                assert page.locator(".error-box").count() == 1
                print("PASS failed switch + actual language rerender has no stale law/identity/badge", flush=True)
                page.unroute("**/" + await_url)
                page.evaluate("loadStatute('1991/592')")
                page.wait_for_function("currentStatuteId === '592/1991' && curVerificationStatus === 'ok'")
                page.evaluate("window.__resource = db")
                page.evaluate("loadStatute('859/2018')")
                assert page.evaluate("db === window.__resource && curVerificationStatus === 'ok'")
                page.evaluate("""async () => {
                  const point = familyGraphTimelinePoints.find(p => p.statute_id === '859/2018' && p.kind === 'origin');
                  await activateFamilyGraphPoint(point, {skipTransition: true});
                }""")
                assert page.evaluate("familyOriginPoint !== null && prevLive.size === 0 && changedAddrs.size === curLive.size && curVerificationStatus === 'ok'")
                assert page.locator("#doc .node-label, #doc .pblock-num").count() > 0
                print("PASS actual shared family handle, explicit successor origin and all-added frame", flush=True)
                # Deliver real queued history requests after the owning work retires.
                page.evaluate("""() => {
                  window.__heldHistory = []; window.__realTimeout = setTimeout;
                  window.setTimeout = (fn, delay, ...args) => delay === 60
                    ? (__heldHistory.push(() => fn(...args)), __heldHistory.length)
                    : __realTimeout(fn, delay, ...args);
                }""")
                history_request = "loadStatute('423/2003',{statute:'423/2003',mode:'law',date:'2025-01-01',address:'chapter:1'})"
                page.evaluate(history_request)
                page.evaluate("__heldHistory.at(-1)()")
                assert page.locator(".inline-history").count() == 1
                assert "Kielilaki" in page.evaluate("citationText('chapter:1')")
                print("PASS current queued permalink history remains supported", flush=True)
                page.evaluate(history_request)
                page.evaluate("loadStatute('1086/2003~sv')")
                page.evaluate("__heldHistory.at(-1)()")
                assert page.locator(".inline-history").count() == 0
                assert page.evaluate("currentStatuteId === '1086/2003~sv' && curVerificationStatus === 'ok'")
                print("PASS retired permalink callback cannot open another work's history", flush=True)
                page.evaluate(history_request)
                page.evaluate("loadStatute('1086/2003~sv')")
                page.evaluate("""() => {
                  const receive = selectionAttemptStillCurrent;
                  selectionAttemptStillCurrent = () => true;
                  __heldHistory.at(-1)();
                  selectionAttemptStillCurrent = receive;
                }""")
                assert page.locator(".inline-history").count() == 1
                assert "Samisk" in page.evaluate("citationText('chapter:1')")
                print("PASS disabling delivery custody exposes the retired history request", flush=True)
                page.evaluate("window.setTimeout = __realTimeout")

                # Same-work mode re-entry creates another paired attempt.
                page.evaluate("""() => {
                  window.__realInit = initSqlJs; let count = 0;
                  const old = new Promise((_resolve, reject) => { window.__rejectOldPair = reject; });
                  initSqlJs = (...args) => ++count === 1 ? old : __realInit(...args);
                  setMode('expression-compare'); setMode('law'); setMode('expression-compare');
                }""")
                page.wait_for_function("expressionCompareState && expressionCompareState.pairVerification === 'ok'", timeout=60000)
                page.evaluate("""async () => {
                  window.__newPair = expressionCompareState;
                  __rejectOldPair(new Error('obsolete pair initialization failure'));
                  await new Promise(resolve => setTimeout(resolve, 40));
                }""")
                assert page.locator(".expression-compare-wrap").count() == 1
                assert page.evaluate("expressionCompareState === __newPair")
                assert "obsolete pair initialization failure" not in page.inner_text("#view")
                print("PASS obsolete paired init failure cannot overwrite a new verified comparison", flush=True)
                page.evaluate("""() => {
                  setMode('law'); window.__realClose = closeExpressionCompare;
                  closeExpressionCompare = () => { const generation = expressionCompareGeneration;
                    __realClose(); expressionCompareGeneration = generation; };
                  let count = 0;
                  const old = new Promise((_resolve, reject) => { window.__rejectOldPair = reject; });
                  initSqlJs = (...args) => ++count === 1 ? old : __realInit(...args);
                  setMode('expression-compare'); setMode('law'); setMode('expression-compare');
                }""")
                page.wait_for_function("expressionCompareState && expressionCompareState.pairVerification === 'ok'", timeout=60000)
                page.evaluate("__rejectOldPair(new Error('exposed obsolete paired failure'))")
                page.wait_for_function("document.getElementById('view').textContent.includes('exposed obsolete paired failure')")
                assert page.locator(".expression-compare-wrap").count() == 0
                print("PASS disabling paired attempt custody exposes obsolete error delivery", flush=True)
                page.evaluate("""() => {
                  closeExpressionCompare = __realClose; setMode('law');
                  initSqlJs = async () => { throw new Error('current paired failure'); };
                  setMode('expression-compare');
                }""")
                page.wait_for_function("document.getElementById('view').textContent.includes('current paired failure')")
                assert page.evaluate("curVerificationStatus === 'ok'")
                print("PASS current paired acquisition failures remain visible", flush=True)
                page.evaluate("initSqlJs = __realInit; setMode('law')")
                page.evaluate("""({pin}) => {
                  const original = manifestEntryForId('423/2003');
                  const replacement = {...original, db: 'altered.db', artifact_sha256: pin};
                  manifestIdIndex.set('423/2003', replacement);
                }""", {"pin": pin})
                page.evaluate("loadStatute('423/2003')")
                assert page.evaluate("db === null && currentStatuteId === null && curVerificationStatus === 'fail'")
                assert "content_blob_hash_mismatch" in page.inner_text(".error-box")
                assert page.locator("#doc, .verify-ok").count() == 0
                print("PASS correctly file-pinned substituted content rejected by actual load/render", flush=True)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
