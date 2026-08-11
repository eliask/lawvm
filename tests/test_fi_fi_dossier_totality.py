from __future__ import annotations

from dataclasses import replace

from lawvm.finland.fi_fi_attribution import (
    FiFiCause,
    FiFiCorpusLedger,
    FiFiStateCoordinate,
    attribute_fi_fi_comparisons,
)
from lawvm.finland.fi_fi_closure import evaluate_fi_fi_closure
from lawvm.finland.fi_fi_dossiers import (
    FiFiDossierBlockerCode,
    FiFiDossierGateStatus,
    build_first_divergence_dossiers,
    qualify_fi_fi_dossiers,
)
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import SemanticStructureNode
from lawvm.tools.structural_review import StructuralSectionComparison


def _ledger(
    section_keys: tuple[str, ...] = ("1", "2"),
    *,
    classify_representation: bool = True,
) -> FiFiCorpusLedger:
    comparisons: dict[str, StructuralSectionComparison] = {}
    for key in section_keys:
        left = SemanticStructureNode(kind="section", label=key, text=f"old {key}")
        right = SemanticStructureNode(kind="section", label=key, text=f"new {key}")
        diff = semantic_diff(left, right)
        comparisons[key] = StructuralSectionComparison(
            key=key,
            replay=left,
            oracle=right,
            events=semantic_diff_events(left, right),
            diff_kind=diff.kind,
            diff_summary=diff.summary,
            support={},
        )
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/dossier-totality",
        comparisons,
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    if classify_representation:
        # This fixture exercises the totality gate after the typed comparison
        # owner has already classified the event as a representation-only case.
        # The default attribution of a raw text change is intentionally a
        # source footing gap and is covered by the blocked-receipt test below.
        events = tuple(
            replace(
                event,
                cause=FiFiCause.REPRESENTATION_ONLY,
                agreement_family="topology_granularity_mismatch",
                missing_proofs=(),
            )
            for event in events
        )
    return FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=events,
        expected_statute_ids=("synthetic/dossier-totality",),
    )


def test_dossier_gate_qualifies_permuted_complete_typed_projection() -> None:
    ledger = _ledger()
    dossiers = build_first_divergence_dossiers(ledger)

    report = qualify_fi_fi_dossiers(ledger, reversed(dossiers))

    assert report.status is FiFiDossierGateStatus.QUALIFIED
    assert report.passed
    assert report.coverage.is_total
    assert report.expected_dossier_count == report.observed_dossier_count == 2
    assert report.expected_dossier_root == report.observed_dossier_root
    assert report.to_dict()["replay_authorized"] is False


def test_dossier_gate_blocks_top_n_shortfall_and_closure_wires_guard() -> None:
    ledger = _ledger()
    partial = build_first_divergence_dossiers(ledger, top_n=1)

    report = qualify_fi_fi_dossiers(ledger, partial)

    assert report.status is FiFiDossierGateStatus.BLOCKED
    blocker = next(
        blocker
        for blocker in report.blockers
        if blocker.code is FiFiDossierBlockerCode.DOSSIER_MISSING
    )
    assert len(blocker.subject_ids) == 1
    assert report.coverage.missing_dossier_ids == blocker.subject_ids
    assert report.blockers
    assert report.blockers[0].to_dict()["replay_authorized"] is False

    # Guard-liveness: drive the partial production worklist through the closure
    # seam, rather than only unit-testing the qualification helper.
    closure = evaluate_fi_fi_closure(ledger, dossiers=partial)
    assert not closure.passed
    assert any(
        blocker.code == "DOSSIER_TOTALITY_BLOCKED" for blocker in closure.blockers
    )


def test_dossier_gate_blocks_duplicate_and_stale_rows() -> None:
    ledger = _ledger()
    dossiers = build_first_divergence_dossiers(ledger)
    stale = replace(dossiers[0], raw_edit_mass=dossiers[0].raw_edit_mass + 1)

    duplicate_report = qualify_fi_fi_dossiers(ledger, (*dossiers, dossiers[0]))
    stale_report = qualify_fi_fi_dossiers(ledger, (stale, dossiers[1]))

    assert any(
        blocker.code is FiFiDossierBlockerCode.DOSSIER_DUPLICATE
        for blocker in duplicate_report.blockers
    )
    assert any(
        blocker.code is FiFiDossierBlockerCode.DOSSIER_REDERIVATION_MISMATCH
        for blocker in stale_report.blockers
    )
    assert stale_report.expected_dossier_root != stale_report.observed_dossier_root


def test_dossier_gate_keeps_source_footing_gap_as_blocked_receipt() -> None:
    ledger = _ledger(("1",), classify_representation=False)
    dossiers = build_first_divergence_dossiers(ledger)

    report = qualify_fi_fi_dossiers(ledger, dossiers)

    assert report.status is FiFiDossierGateStatus.BLOCKED
    assert not report.source_footing_complete
    source_blocker = next(
        blocker
        for blocker in report.blockers
        if blocker.code is FiFiDossierBlockerCode.SOURCE_FOOTING_BLOCKED
    )
    assert ledger.event_rows[0].event_id in source_blocker.subject_ids
