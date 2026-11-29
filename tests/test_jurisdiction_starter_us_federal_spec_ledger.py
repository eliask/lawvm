"""U.S. federal spec-discovery ledger adapter + catalog coverage.

Three layers, mirroring the US bench/dry-run test discipline (no network anywhere):

1. **Catalog coverage / anti-drift** (offline, AST): every ``us_…`` witness rule_id
   literal under ``src/lawvm/us_federal/`` has a non-empty believed_spec entry, no
   catalog key is dead, and the documented non-rule literals never sneak in as rules.

2. **Adapter logic over a synthetic report** (offline): a hand-built
   :class:`USDryRunReport` is mapped through ``us_ledger_inputs_from_reports`` to assert
   the firing / corroboration / contradiction arithmetic (agree corroborates, residual
   contradicts with the kernel's disposition, refusals fire without diverging, the
   north-star missing_source/sunset synthetics fire + diverge), plus the loud
   uncataloged-blind-spot sentinel.

3. **Real corpus over the canonical archive** (archive-gated, skipped otherwise): the
   whole adapter runs against the committed bench corpus and the canonical farchive,
   pinning the ledger shape (rules ranked, every fired rule cataloged) without brittle
   exact numbers.
"""

import ast
import dataclasses
import os
import sys
from pathlib import Path
from weakref import ReferenceType, ref

import pytest

from lawvm.tools.spec_ledger import (
    DivergenceRow,
    SpecLedger,
    StatuteLedgerInput,
    build_ledger,
    get_ledger_adapter,
    register_ledger_adapter,
    run_ledger,
)
from lawvm.tools.spec_ledger_discovery import format_uncataloged, locate_rule_ids
from lawvm.us_federal.spec_ledger_catalog import (
    _US_RULE_SPECS,
    US_NON_RULE_LITERALS,
)
from lawvm.us_federal.bench import BenchWindow, WindowResult, WindowStatus
from lawvm.us_federal.sources import UsArchiveReader
from dataclasses import replace

from lawvm.us_federal.dry_run import (
    DISPOSITION_LAWVM_WRONG,
    DISPOSITION_ORACLE_SUSPECT,
    US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID,
    US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
    US_DRY_RUN_SECTION_AGREES_RULE_ID,
    USDryRunRefusal,
    USDryRunReport,
    USDryRunRowStatus,
    USDryRunSectionRow,
    build_us_dry_run,
)
from lawvm.us_federal.spec_ledger_adapter import (
    US_LEGACY_UNKNOWN,
    _amendatory_report_witness_firings,
    build_us_spec_ledger,
    build_us_spec_ledger_parallel,
    ledger_to_dict,
    render_text,
    us_ledger_inputs_from_reports,
)

US_DIR = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "us_federal"
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = REPO_ROOT / "jurisdictions" / "us" / "bench" / "us_bench_corpus.csv"
FIXTURES = Path(__file__).parent / "fixtures" / "us_federal"

# ---------------------------------------------------------------------------
# 1. Catalog coverage / anti-drift (offline, AST)
# ---------------------------------------------------------------------------


# The ledger adapter CONSUMES rule ids (imports / __all__ / disposition keys); it does
# not EMIT new ones, so it is excluded from the rule-emitting-frontend discovery.
_DISCOVERY_SKIP_FILES = {"spec_ledger_adapter.py"}


def _is_rule_literal(value: str) -> bool:
    if not value.startswith("us_"):
        return False
    if value in US_NON_RULE_LITERALS:
        return False
    if "." in value:  # filenames / locator templates are never rule ids
        return False
    if ":" in value:  # f-string fragments (e.g. "us_dry_run:title") are never rule ids
        return False
    if "(" in value or ")" in value:  # error-message fragments, not rule ids
        return False
    return True


def _discover_us_rule_ids() -> set[str]:
    """Every static ``us_*`` rule-id literal across the us_federal frontend, via AST."""
    found: set[str] = set()
    for path in sorted(US_DIR.glob("*.py")):
        if path.name in _DISCOVERY_SKIP_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _is_rule_literal(node.value)
            ):
                found.add(node.value)
    return found


def test_us_federal_dir_present() -> None:
    # Guard against the discovery silently finding nothing (wrong path / empty glob).
    assert US_DIR.is_dir(), US_DIR
    assert list(US_DIR.glob("*.py")), "no us_federal modules discovered"


def test_every_discovered_rule_id_is_cataloged() -> None:
    """Coverage / anti-drift: no US rule id may lack a believed_spec hypothesis."""
    discovered = _discover_us_rule_ids()
    assert discovered, "AST discovery found no US rule-id literals"
    uncataloged = sorted(discovered - set(_US_RULE_SPECS))
    locations = locate_rule_ids(US_DIR, uncataloged, repo_root=REPO_ROOT / "src")
    assert not uncataloged, (
        f"{len(uncataloged)} US witness rule id(s) have no believed_spec entry in "
        "_US_RULE_SPECS (cataloged fraction < 100%) (id <- emit site):\n"
        f"{format_uncataloged(uncataloged, locations)}"
    )


def test_no_dead_catalog_entries() -> None:
    """Every catalog key must map to a real rule-id literal in src/lawvm/us_federal/."""
    discovered = _discover_us_rule_ids()
    dead = sorted(set(_US_RULE_SPECS) - discovered)
    assert not dead, (
        f"{len(dead)} _US_RULE_SPECS key(s) do not correspond to any US rule-id literal "
        f"(stale/dead entries): {dead}"
    )


def test_all_hypotheses_non_empty() -> None:
    empty = sorted(k for k, v in _US_RULE_SPECS.items() if not v or not v.strip())
    assert not empty, f"empty believed_spec hypotheses: {empty}"


def test_excluded_non_rule_literals_are_not_cataloged() -> None:
    leaked = sorted(US_NON_RULE_LITERALS & set(_US_RULE_SPECS))
    assert not leaked, f"non-rule literals cataloged as rules: {leaked}"


# ---------------------------------------------------------------------------
# 2. Adapter logic over a synthetic report (offline)
# ---------------------------------------------------------------------------


def _window(title: int = 11, before: int = 2018, after: int = 2020) -> BenchWindow:
    return BenchWindow(
        title=title,
        before_year=before,
        after_year=after,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="synthetic",
    )


def _result(
    report: USDryRunReport | None, *, status: WindowStatus = WindowStatus.EVALUATED
) -> WindowResult:
    return WindowResult(
        window=_window(report.title if report else 99),
        window_status=status,
        report=report,
    )


def _base_fixture_report() -> USDryRunReport:
    """A real report from the committed Title 99 fixture window (valid boundary proof)."""
    before = (FIXTURES / "usc-dryrun-before.htm").read_bytes()
    after = (FIXTURES / "usc-dryrun-after.htm").read_bytes()
    plaw = (FIXTURES / "plaw-dryrun-strike-insert.xml").read_bytes()
    return build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-2": plaw},
        title=99,
        before_year="2023",
        after_year="2024",
    )


def _synthetic_report() -> USDryRunReport:
    """A small report exercising every adapter mapping branch.

    Built by overriding a real fixture report's section/refusal/changed-set fields (so
    the frozen boundary proof stays valid). Sections: §10 agrees; §20 a lawvm_wrong
    residual; §40 an uncataloged-rule residual (sentinel); §30 oracle-changed but never
    claimed (north-star missing_source synthetic); plus one off-title refusal.
    """
    rows = (
        USDryRunSectionRow(
            op_id="op-a",
            action="TEXT_REPLACE",
            target_address="11:10",
            section_key="11:10",
            row_status=USDryRunRowStatus.AGREE,
            rule_id=US_DRY_RUN_SECTION_AGREES_RULE_ID,
            oracle_changed=True,
        ),
        USDryRunSectionRow(
            op_id="op-b",
            action="TEXT_REPLACE",
            target_address="11:20",
            section_key="11:20",
            row_status=USDryRunRowStatus.RESIDUAL,
            rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
            disposition=DISPOSITION_LAWVM_WRONG,
            oracle_changed=True,
        ),
        # An UNCATALOGED rule id must surface as a loud legacy_unknown blind spot.
        USDryRunSectionRow(
            op_id="op-c",
            action="TEXT_REPLACE",
            target_address="11:40",
            section_key="11:40",
            row_status=USDryRunRowStatus.RESIDUAL,
            rule_id="us_dry_run_residual_not_a_real_cataloged_rule",
            disposition=DISPOSITION_ORACLE_SUSPECT,
            oracle_changed=True,
        ),
    )
    refusals = (
        USDryRunRefusal(
            op_id="op-x",
            rule_id=US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID,
            message="off-title",
        ),
    )
    return replace(
        _base_fixture_report(),
        title=11,
        before_year="2018",
        after_year="2020",
        rows=rows,
        refusals=refusals,
        # §30 is oracle-changed but never claimed -> a north-star missing_source synthetic.
        oracle_changed_sections=("11:10", "11:20", "11:30", "11:40"),
        claimed_sections=("11:10", "11:20", "11:40"),
        sunset_reversions=(),
    )


def test_amendatory_ledger_firings_count_every_compound_operation() -> None:
    """The spec-ledger witness stream preserves range members, not just the primary."""
    from lawvm.us_federal.amendatory import lower_plaw_amendatory

    uslm = (
        b'<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm">'
        b"<meta><congress>116</congress><docNumber>900</docNumber>"
        b"<approvedDate>2020-01-01</approvedDate></meta><main>"
        b'<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        b'<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        b' by <amendingAction type="redesignate">redesignating</amendingAction> '
        b'subsections (i) through (k) as subsections (j) through (l), respectively.'
        b'</content></section>'
        b"</main></lawDoc>"
    )
    report = lower_plaw_amendatory(uslm)

    firings = _amendatory_report_witness_firings(report)
    assert firings["us_amend_redesignate_range"] == 3


def test_agree_corroborates_residual_contradicts_refusal_only_fires() -> None:
    report = _synthetic_report()
    inputs = us_ledger_inputs_from_reports([_result(report)])
    assert len(inputs) == 1
    inp = inputs[0]
    f = inp.rule_firings

    # The agree row fires the AGREES witness once, corroborated (no divergence on it).
    assert f[US_DRY_RUN_SECTION_AGREES_RULE_ID] == 1
    # The lawvm_wrong residual fires + diverges.
    assert f[US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID] == 1
    # The off-title refusal fires but is never a divergence (coverage frontier).
    assert f[US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID] == 1
    refusal_divergences = [
        d for d in inp.divergences if d.rule_id == US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID
    ]
    assert refusal_divergences == []

    # The §30 missing_source synthetic fires + diverges as missing_source.
    ms = [d for d in inp.divergences if d.disposition == "missing_source"]
    assert [d.section_key for d in ms] == ["11:30"]

    # The agree row never produces a divergence.
    agree_divs = [
        d for d in inp.divergences if d.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    ]
    assert agree_divs == []


def test_ordinary_lowering_findings_fire_without_double_counting_external_witnesses() -> None:
    """A report-only projection preserves residual findings exactly once."""
    from lawvm.us_federal.amendatory import USAmendatoryFinding

    finding = USAmendatoryFinding(
        rule_id="us_amendatory_unlowered",
        message="synthetic unsupported source form",
        statute_id="PL 99-905",
        instruction_id="i1",
        raw_text="Section 10 is amended by an unsupported source form.",
    )
    report = replace(
        _base_fixture_report(),
        rows=(),
        refusals=(),
        oracle_changed_sections=(),
        claimed_sections=(),
        sunset_reversions=(),
        sunset_findings=(),
        lowering_findings=(finding,),
    )
    result = _result(report)

    direct = us_ledger_inputs_from_reports([result])
    assert direct[0].rule_firings["us_amendatory_unlowered"] == 1

    # The normal bench path supplies the re-derived amendatory witness map, which
    # already includes report findings.  The projection must not add a second copy.
    with_external = us_ledger_inputs_from_reports(
        [result],
        amendatory_firings={result.window.key: {"us_amendatory_unlowered": 1}},
    )
    assert with_external[0].rule_firings["us_amendatory_unlowered"] == 1


def test_same_moment_findings_fire_without_inventing_oracle_divergence() -> None:
    """Blocking precedence ambiguity is conserved as a firing-only ledger lane."""
    from lawvm.replay_adjudication import CompileAdjudication
    from lawvm.us_federal.us_ordering import US_SAME_MOMENT_CONFLICT_KIND

    finding = CompileAdjudication(
        kind=US_SAME_MOMENT_CONFLICT_KIND,
        message="same-moment payload conflict",
        source_statute="PL 99-100",
        blocking=True,
        phase="apply",
        detail={
            "rule_id": US_SAME_MOMENT_CONFLICT_KIND,
            "detail": {
                "effective_date": "2024-01-01",
                "affected_target": "title:11/section:40",
                "conflicting_affecting_acts": ("PL 99-100", "PL 99-101"),
            },
        },
    )
    report = replace(
        _base_fixture_report(),
        rows=(),
        refusals=(),
        oracle_changed_sections=(),
        claimed_sections=(),
        sunset_reversions=(),
        sunset_findings=(),
        same_moment_findings=(finding,),
    )

    inputs = us_ledger_inputs_from_reports([_result(report)])
    assert len(inputs) == 1
    assert inputs[0].rule_firings[US_SAME_MOMENT_CONFLICT_KIND] == 1
    assert inputs[0].divergences == []


def test_uncataloged_rule_is_a_loud_legacy_unknown_blind_spot() -> None:
    report = _synthetic_report()
    inputs = us_ledger_inputs_from_reports([_result(report)])
    from lawvm.tools.spec_ledger import build_ledger

    ledger = build_ledger(
        inputs,
        jurisdiction="us",
        mode="test",
        catalog=_US_RULE_SPECS,
    )
    art = ledger_to_dict(ledger)
    assert "us_dry_run_residual_not_a_real_cataloged_rule" in art["legacy_unknown_rules"]
    # Its confidence tier is the loud sentinel, not a fake "certain".
    by_id = {r["rule_id"]: r for r in art["rules"]}
    assert by_id["us_dry_run_residual_not_a_real_cataloged_rule"]["confidence"] == (
        US_LEGACY_UNKNOWN
    )
    # And the cataloged rules are flagged cataloged.
    assert by_id[US_DRY_RUN_SECTION_AGREES_RULE_ID]["cataloged"] is True


def test_skipped_result_contributes_nothing() -> None:
    skipped = _result(None, status=WindowStatus.SKIPPED)
    assert us_ledger_inputs_from_reports([skipped]) == []


@pytest.mark.parametrize("entry", ["serial", "shared"])
def test_us_ledger_releases_dry_run_before_evaluating_next_window(
    entry: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.us_federal.spec_ledger_adapter as adapter

    class Archive:
        def get(self, locator: str) -> bytes | None:
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            return []

        def close(self) -> None:
            pass

    first = _window(title=11)
    excluded = replace(_window(title=12), include=False)
    skipped = _window(title=13)
    last = _window(title=18)
    windows = [first, excluded, skipped, last]
    evaluated: list[BenchWindow] = []
    reports: list[ReferenceType[USDryRunReport]] = []

    def evaluate(archive: UsArchiveReader, window: BenchWindow) -> WindowResult:
        assert all(report() is None for report in reports), "an earlier dry run is still retained"
        evaluated.append(window)
        if window == skipped:
            return WindowResult(window=window, window_status=WindowStatus.SKIPPED)
        report = _base_fixture_report()
        reports.append(ref(report))
        return WindowResult(window=window, window_status=WindowStatus.EVALUATED, report=report)

    archive = Archive()
    monkeypatch.setattr(adapter, "evaluate_window", evaluate)
    monkeypatch.setattr(adapter, "_amendatory_witness_firings", lambda *_: {"us_amend_strike_insert": 1})
    if entry == "serial":
        ledger = build_us_spec_ledger(archive, windows)
    else:
        monkeypatch.setattr(adapter, "load_corpus", lambda _: windows)
        monkeypatch.setattr("lawvm.us_federal.sources.open_us_federal_farchive", lambda **_: archive)
        ledger = run_ledger("us", [window.key for window in windows if window.include], "official_consolidation")

    assert evaluated == [first, skipped, last]
    assert all(report() is None for report in reports)
    assert ledger.statutes == 2
    assert ledger.statute_errors == 1
    assert ledger.rules["us_amend_strike_insert"].firings == 2


def test_us_spec_ledger_cli_persists_shared_diffable_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.tools import cli

    ledger = build_ledger(
        [
            StatuteLedgerInput(
                sid="us:test-window",
                rule_firings={US_DRY_RUN_SECTION_AGREES_RULE_ID: 1},
                divergences=[],
            )
        ],
        jurisdiction="us",
        mode="dry_run_section_text_vs_usc_after_edition",
        catalog=_US_RULE_SPECS,
    )

    class _Archive:
        def close(self) -> None:
            pass

    corpus = tmp_path / "corpus.csv"
    corpus.write_text("title,before_year,after_year,include\n", encoding="utf-8")
    out_dir = tmp_path / "ledger-out"

    monkeypatch.setattr(
        "lawvm.us_federal.bench.load_corpus",
        lambda path: [_window()],
    )
    monkeypatch.setattr(
        "lawvm.us_federal.sources.open_us_federal_farchive",
        lambda readonly=True: _Archive(),
    )
    monkeypatch.setattr(
        "lawvm.us_federal.spec_ledger_adapter.build_us_spec_ledger",
        lambda archive, windows: ledger,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "lawvm",
            "us-spec-ledger",
            "--corpus",
            str(corpus),
            "--out-dir",
            str(out_dir),
        ],
    )

    cli._main_impl()

    assert (out_dir / "spec_ledger.json").exists()
    assert (out_dir / "spec_ledger.md").exists()
    assert "wrote" in capsys.readouterr().err


def test_shared_run_ledger_dispatches_us_without_archive() -> None:
    """The top-level spec-ledger registry reaches US; this test stays synthetic."""
    original = get_ledger_adapter("us")

    def fake_inputs(sids, mode):
        assert sids == ["title11:2023->2024"]
        assert mode == "official_consolidation"
        return [
            StatuteLedgerInput(
                sid="title11:2023->2024",
                rule_firings={US_DRY_RUN_SECTION_AGREES_RULE_ID: 3},
                divergences=[
                    DivergenceRow(
                        "title11:2023->2024",
                        "11:20",
                        DISPOSITION_LAWVM_WRONG,
                        "lawvm_wrong",
                        US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    )
                ],
            )
        ]

    register_ledger_adapter(dataclasses.replace(original, ledger_inputs=fake_inputs))
    try:
        ledger = run_ledger("us", ["title11:2023->2024"], "official_consolidation")
    finally:
        register_ledger_adapter(original)

    assert ledger.jurisdiction == "us"
    assert ledger.statutes == 1
    assert ledger.rules[US_DRY_RUN_SECTION_AGREES_RULE_ID].firings == 3
    assert ledger.rules[US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID].contradicted == 1


def test_us_shared_bench_loader_returns_window_keys_without_archive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.us_federal.spec_ledger_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "load_corpus",
        lambda path: [
            _window(title=11, before=2023, after=2024),
            dataclasses.replace(_window(title=42, before=2020, after=2021), include=False),
        ],
    )

    registered = get_ledger_adapter("us")
    assert registered.corpus_loaders["bench"]() == ["title11:2023->2024"]


# ---------------------------------------------------------------------------
# filter-conservation audit: us_confidence is fail-loud on an uncataloged rule id (no optimistic
# default-to-certain on a missing key).
# ---------------------------------------------------------------------------


def test_us_confidence_certain_is_the_cataloged_non_heuristic_complement() -> None:
    """A cataloged, non-heuristic rule resolves to ``certain`` (behaviour preserved)."""
    from lawvm.us_federal.spec_ledger_catalog import (
        US_CONFIDENCE_CERTAIN,
        US_CONFIDENCE_HEURISTIC,
        us_confidence,
    )

    # An explicitly-heuristic cataloged rule stays heuristic.
    assert us_confidence("us_amend_strike_insert") == US_CONFIDENCE_HEURISTIC
    # A cataloged rule with no heuristic registration is certain by complement.
    assert us_confidence(US_DRY_RUN_SECTION_AGREES_RULE_ID) == US_CONFIDENCE_CERTAIN


def test_us_confidence_fails_loud_on_uncataloged_rule() -> None:
    """An uncataloged rule id must NOT silently default to the most-confident tier.

    The optimistic-default-on-miss trap: previously a rule id absent from the
    confidence map returned ``certain``. Now an id absent from BOTH the heuristic
    map and the believed-spec catalog raises a distinct named error so a typo /
    never-classified rule cannot masquerade as a maximum-confidence fact.
    """
    from lawvm.us_federal.spec_ledger_catalog import (
        USConfidenceClassificationError,
        us_confidence,
    )

    with pytest.raises(USConfidenceClassificationError, match="refusing to default"):
        us_confidence("us_a_brand_new_rule_nobody_classified")


def test_every_cataloged_us_rule_resolves_without_raising() -> None:
    """Self-evidencing completeness: every cataloged rule has a confidence tier.

    This is the dual-registration completeness gate for the US confidence split:
    the heuristic map and the certain-complement together must classify every
    believed-spec rule, with no cataloged rule falling through to the fail-loud
    raise.
    """
    from lawvm.us_federal.spec_ledger_catalog import (
        US_CONFIDENCE_CERTAIN,
        US_CONFIDENCE_HEURISTIC,
        us_confidence,
    )

    for rid in _US_RULE_SPECS:
        tier = us_confidence(rid)
        assert tier in {US_CONFIDENCE_CERTAIN, US_CONFIDENCE_HEURISTIC}, (rid, tier)


def test_no_dead_heuristic_confidence_entries() -> None:
    """Every heuristic-registered rule must be cataloged (no stale confidence keys)."""
    from lawvm.us_federal.spec_ledger_catalog import (
        _US_RULE_CONFIDENCE,
    )

    dead = sorted(set(_US_RULE_CONFIDENCE) - set(_US_RULE_SPECS))
    assert not dead, (
        f"{len(dead)} _US_RULE_CONFIDENCE key(s) are not in _US_RULE_SPECS "
        f"(stale heuristic registrations): {dead}"
    )


# ---------------------------------------------------------------------------
# 3. Real corpus over the canonical archive (archive-gated, no network)
# ---------------------------------------------------------------------------


def _canonical_archive_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "us_federal.farchive").exists()


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_corpus_builds_a_ranked_ledger_with_every_fired_rule_cataloged() -> None:
    """Rank every fired rule over all windows in the current pytest worker."""
    from lawvm.us_federal.bench import load_corpus

    windows = load_corpus(DEFAULT_CORPUS)
    ledger = build_us_spec_ledger_parallel(windows, workers=1)

    assert isinstance(ledger, SpecLedger)
    assert ledger.jurisdiction == "us"
    assert ledger.statutes >= 1  # at least one window evaluates
    assert ledger.rules, "the ledger must carry at least one fired rule"

    art = ledger_to_dict(ledger)
    # Every fired rule across the real corpus must be cataloged: no legacy_unknown
    # blind spots (the catalog is the keepable asset; a miss is a loud failure).
    assert art["legacy_unknown_rules"] == [], (
        f"uncataloged fired US rules: {art['legacy_unknown_rules']}"
    )

    # The AGREES witness fires (coverage > 0) and is corroborated, never contradicted.
    by_id = {r["rule_id"]: r for r in art["rules"]}
    agrees = by_id[US_DRY_RUN_SECTION_AGREES_RULE_ID]
    assert agrees["firings"] >= 1
    assert agrees["contradicted"] == 0

    # Rules are ranked by the §8(7) FRONTIER SCORE descending (blast_radius × suspicion
    # × expected_information_gain — see ``SpecLedger.ranked_entries``), NOT by raw
    # contradicted count: a rare rule with wide blast radius or a suspicious agree/disagree
    # history legitimately outranks a frequent high-contradicted one. (An earlier
    # assertion that pinned ``contradicted``-descending was coincidental to a particular
    # corpus snapshot and did not match the code's ranking contract — it went RED whenever
    # the frontier ranking and the contradicted ordering diverged, which is by design.)
    # Pin the actual contract: the ranked list is monotone-non-increasing in the frontier
    # score (the PRIMARY key). The exposed ``frontier_score`` is rounded to 9 places for
    # the artifact, so ties within an equal-rounded-score group are resolved by the
    # UNROUNDED score and the (contradicted, divergences, firings, rule_id) tie-breaks —
    # not reconstructable from the rounded artifact — so we assert only the primary-key
    # monotonicity, which is the non-brittle, corpus-snapshot-independent invariant.
    frontier = [r["frontier_score"] for r in art["rules"]]
    assert frontier == sorted(frontier, reverse=True)

    # The text-mismatch residual is a high-value contradicted lowering hypothesis (a
    # real fix target). Pin it as a non-brittle floor (contradicted at least once).
    assert by_id[US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID]["contradicted"] >= 1

    # The amendatory lowering family is visible (firings from compiled ops), so the
    # rules are not invisible blind spots.
    assert by_id["us_amend_strike_insert"]["firings"] >= 1

    # render_text never crashes and surfaces the headline.
    text = render_text(ledger)
    assert "US discovered-spec ledger" in text


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_parallel_spec_ledger_is_byte_identical_to_serial() -> None:
    """The parallel ledger builder reproduces the serial builder exactly.

    Determinism contract: sharding the windows across worker processes (each with its
    own read-only farchive handle) and reassembling the neutral per-window inputs in
    corpus order, then running the SAME ``build_ledger`` pass on the parent, yields a
    ledger whose ``ledger_to_dict`` JSON view is byte-identical to the serial builder's
    on the same windows — same firings, same dispositions, same ranking, same exemplars.

    A multi-title sub-corpus exercises reassembly across workers and preserves
    the original exemplar order.
    """
    from lawvm.us_federal.bench import load_corpus
    from lawvm.us_federal.sources import open_us_federal_farchive

    all_windows = load_corpus(DEFAULT_CORPUS)
    # A small but multi-title, multi-window sub-corpus: enough to exercise sharding
    # across >1 worker and cross-title reassembly, cheap enough to stay fast.
    title11 = [w for w in all_windows if w.title == 11]
    title10 = [w for w in all_windows if w.title == 10][:2]
    excluded = [w for w in all_windows if not w.include][:1]
    sub_corpus = title11 + title10 + excluded
    assert len([w for w in sub_corpus if w.include]) >= 2, (
        "need >=2 included windows to exercise sharding"
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        serial = build_us_spec_ledger(archive, sub_corpus)
    finally:
        archive.close()

    parallel = build_us_spec_ledger_parallel(sub_corpus, workers=2)

    # Byte-identical JSON projection of the whole ledger (firings, dispositions,
    # ranking, exemplars, legacy_unknown set, statute/error counts).
    import json

    serial_json = json.dumps(ledger_to_dict(serial), sort_keys=True)
    parallel_json = json.dumps(ledger_to_dict(parallel), sort_keys=True)
    assert parallel_json == serial_json

    # And the headline render is identical too (exemplar ordering is corpus-stable).
    assert render_text(parallel) == render_text(serial)
    assert parallel.statutes == serial.statutes
    assert parallel.statute_errors == serial.statute_errors
