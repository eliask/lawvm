"""Finland history/PIT no-reexecution (E2) for exact whole-section REPLACE.

Private shadow capture at the sealed write boundary, field-preserving
projection, independent checker, and typed disposition vs serving B.
Observation ≠ authority; B remains serving; no portable permit.
"""

import ast
import copy
import os
import sqlite3
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from lawvm.core.ir import IRStatute
from lawvm.core.timeline import compile_timelines_ex
from lawvm.finland.corpus import get_corpus
from lawvm.finland.e2_index_checker import check_finland_e2_index_projection
from lawvm.finland.e2_index_projector import (
    content_resolver_from_shadow,
    project_e2_index,
    project_e2_pit_selection,
)
from lawvm.finland.e2_parity_disposition import (
    FinlandE2DispositionKind,
    diagnose_e2_projection_gaps,
    evaluate_e2_serving_timeline_parity,
)
from lawvm.finland.e2_shadow_history import (
    FinlandE2CommittedTemporalCoordinate,
    enrich_finland_e2_shadow_temporal,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    TransitionApplied,
    TransitionBenignNoWrite,
)


_PRIMARY_AFFECTING = "2026/87"
_PRIMARY_AFFECTED = "2023/127"
_PRIMARY_LABELS = ("3", "4")
_SECOND_AFFECTING = "2026/100"
_SECOND_AFFECTED = "2024/716"
_SECOND_LABELS = ("1",)

_PROJECTOR_PATH = Path("src/lawvm/finland/e2_index_projector.py")
_CHECKER_PATH = Path("src/lawvm/finland/e2_index_checker.py")

_FORBIDDEN_IMPORT_NEEDLES = (
    "lawvm.core.timeline",
    "compile_timelines",
    "materialize_pit",
    "lawvm.core.tree_ops",
    "replace_at",
    "lawvm.finland.process_pipeline",
    "lawvm.finland.frontend_compile",
    "lawvm.finland.ops",
    "lawvm.finland.corpus",
)


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    candidate = (
        Path(configured)
        if configured
        else Path(os.environ.get("LAWVM_CANONICAL_DATA_ROOT", ""), "data/finlex.farchive")
        if os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
        else Path("data/finlex.farchive")
    )
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _run_slice(
    *,
    affecting: str,
    affected: str,
    labels: tuple[str, ...],
):
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(affected)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
    sealed = []
    consumers = []
    members = []
    shadows = []
    lo_ops = []
    findings_holder = []
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=affecting,
        affected_work_id=affected,
        labels=labels,
    )
    phase = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=affecting,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=affected,
            corpus=corpus,
            source_formula_occurrence_request=request,
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            member_effect_populations_out=members,
            structural_replace_transition_populations_out=sealed,
            structural_replace_consumer_accounts_out=consumers,
            e2_shadow_histories_out=shadows,
            lo_ops_out=lo_ops,
        ),
    )
    findings_holder.extend(list(phase.finding_ledger))
    assert len(shadows) == 1
    assert len(sealed) == 1
    return {
        "context": context,
        "shadow": shadows[0],
        "sealed": sealed[0],
        "consumer": consumers[0],
        "lo_ops": lo_ops,
        "findings": list(phase.finding_ledger),
        "base_ir": context.base_ir,
        "affected": affected,
        "affecting": affecting,
        "labels": labels,
    }


def _temporal_from_findings(findings, affecting: str) -> FinlandE2CommittedTemporalCoordinate:
    for finding in findings:
        if getattr(finding, "kind", None) != "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY":
            continue
        detail = finding.detail if isinstance(finding.detail, Mapping) else {}
        effective = detail.get("effective_date")
        rule_id = detail.get("rule_id") or "fi_entry_into_force_fixed_date_v1"
        if type(effective) is str and len(effective) == 10:
            return FinlandE2CommittedTemporalCoordinate(
                effective=effective,
                enacted=effective,
                source_statute_id=affecting,
                authority_rule_id=str(rule_id),
            )
    raise AssertionError("typed effective-date authority finding missing for enrichment")


def _serving_version_counts(context: StatuteContext, lo_ops, labels: tuple[str, ...]) -> dict[str, int]:
    base = IRStatute(statute_id=context.id, title=context.title, body=context.base_ir)
    compiled = compile_timelines_ex(base, list(lo_ops), temporal_events=())
    timelines = compiled.timelines if hasattr(compiled, "timelines") else compiled
    counts = {label: 0 for label in labels}
    items = timelines.items() if hasattr(timelines, "items") else []
    for address, timeline in items:
        text = str(address)
        for label in labels:
            if text.endswith(f"section:{label}") or f"/section:{label}" in text:
                counts[label] = len(getattr(timeline, "versions", ()) or ())
    # Base provisions always exist in compile_timelines even with empty ops.
    if all(count == 0 for count in counts.values()):
        for label in labels:
            counts[label] = 1
    return counts


def _assert_firewall(module_path: Path) -> None:
    source = module_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                for needle in _FORBIDDEN_IMPORT_NEEDLES:
                    assert needle not in alias.name, (module_path, alias.name)
        if isinstance(node, ast.ImportFrom) and node.module:
            for needle in _FORBIDDEN_IMPORT_NEEDLES:
                assert needle not in node.module, (module_path, node.module)
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            assert name not in {
                "compile_timelines_ex",
                "compile_timelines",
                "materialize_pit_ex",
                "materialize_compiled_pit_ex",
                "materialize_pit",
                "replace_at_witnessed",
                "replace_at",
                "process_muutoslaki",
            }, (module_path, name)


def test_e2_projector_and_checker_firewall_imports() -> None:
    _assert_firewall(_PROJECTOR_PATH)
    _assert_firewall(_CHECKER_PATH)


class _E2ForbiddenOwnerInvoked(AssertionError):
    """Raised when a packet §5.2 forbidden owner is consulted on project/check."""


_FORBIDDEN_OWNER_PATCHES: tuple[tuple[str, str], ...] = (
    ("lawvm.core.timeline", "compile_timelines"),
    ("lawvm.core.timeline", "compile_timelines_ex"),
    ("lawvm.core.timeline", "materialize_pit"),
    ("lawvm.core.timeline", "materialize_pit_ex"),
    ("lawvm.core.timeline", "materialize_compiled_pit_ex"),
    ("lawvm.core.tree_ops", "replace_at"),
    ("lawvm.core.tree_ops", "replace_at_witnessed"),
    ("lawvm.core.tree_ops", "replace_at_required"),
    ("lawvm.core.tree_ops", "replace_at_address_required"),
    ("lawvm.core.tree_ops", "replace_at_staged"),
    ("lawvm.finland.process_pipeline", "process_muutoslaki"),
    ("lawvm.finland.process_pipeline", "process_muutoslaki_resolved"),
    ("lawvm.finland.frontend_compile", "normalize_and_compile_ops"),
    ("lawvm.finland.corpus", "get_corpus"),
)


def _raising_sentinel(owner: str) -> Callable[..., None]:
    def _sentinel(*_args: object, **_kwargs: object) -> None:
        raise _E2ForbiddenOwnerInvoked(
            f"e2_forbidden_owner_invoked:{owner}"
        )

    return _sentinel


def _install_e2_forbidden_owner_sentinels(
    monkeypatch: pytest.MonkeyPatch,
) -> list[Callable[..., None]]:
    """Replace packet-named forbidden owners with raising sentinels.

    Returns the live sentinel callables so liveness can be asserted.
    """

    import importlib

    sentinels: list[Callable[..., None]] = []
    for module_name, attr in _FORBIDDEN_OWNER_PATCHES:
        module = importlib.import_module(module_name)
        assert hasattr(module, attr), (module_name, attr)
        sentinel = _raising_sentinel(f"{module_name}.{attr}")
        monkeypatch.setattr(module, attr, sentinel)
        sentinels.append(sentinel)
    return sentinels


def test_e2_forbidden_owner_sentinels_raise_when_invoked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forbidden-owner liveness: installed sentinels fail if consulted."""

    sentinels = _install_e2_forbidden_owner_sentinels(monkeypatch)
    assert len(sentinels) == len(_FORBIDDEN_OWNER_PATCHES)
    for sentinel in sentinels:
        with pytest.raises(_E2ForbiddenOwnerInvoked, match="e2_forbidden_owner_invoked:"):
            sentinel()


def _project_check_and_pit_under_sentinels(
    *,
    bundle: dict,
    affecting: str,
) -> None:
    temporal = _temporal_from_findings(bundle["findings"], affecting)
    enriched = enrich_finland_e2_shadow_temporal(bundle["shadow"], temporal)
    projection = project_e2_index(enriched, content_resolver_from_shadow(enriched))
    assert diagnose_e2_projection_gaps(enriched, projection) is None
    check = check_finland_e2_index_projection(
        shadow_history=enriched,
        projection=projection,
    )
    assert check.accepted is True
    first_delta = next(
        delta
        for delta in enriched.waves[0].index_deltas
        if delta.index_disposition.value == "emit_version"
    )
    pit = project_e2_pit_selection(
        projection,
        address_path=first_delta.address_path,
        as_of=temporal.effective,
    )
    assert pit.selection_status == "selected"
    assert pit.selected_content_ref is not None


def test_e2_project_check_path_survives_raising_forbidden_owner_sentinels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full project/check/PIT path with §5.2 raising sentinels live.

    Capture may still use the real pipeline; once the sealed shadow exists,
    projection + independent check + PIT selection must succeed without
    consulting timeline compilers, PIT materializers, tree mutation, frontend
    apply/compile, or corpus loaders.
    """

    primary = _run_slice(
        affecting=_PRIMARY_AFFECTING,
        affected=_PRIMARY_AFFECTED,
        labels=_PRIMARY_LABELS,
    )
    second = _run_slice(
        affecting=_SECOND_AFFECTING,
        affected=_SECOND_AFFECTED,
        labels=_SECOND_LABELS,
    )

    _install_e2_forbidden_owner_sentinels(monkeypatch)
    _project_check_and_pit_under_sentinels(
        bundle=primary,
        affecting=_PRIMARY_AFFECTING,
    )
    _project_check_and_pit_under_sentinels(
        bundle=second,
        affecting=_SECOND_AFFECTING,
    )


def test_e2_primary_capture_projects_and_disposes_incumbent_loss() -> None:
    bundle = _run_slice(
        affecting=_PRIMARY_AFFECTING,
        affected=_PRIMARY_AFFECTED,
        labels=_PRIMARY_LABELS,
    )
    shadow = bundle["shadow"]
    assert shadow.authorizes_mutation is False
    assert shadow.replay_authorized is False
    assert shadow.grants_execution_permit is False
    assert shadow.subject_labels == _PRIMARY_LABELS
    assert len(shadow.waves) == 1
    assert len(shadow.waves[0].attempt_records) == 2
    assert all(
        type(computation.result)
        in {
            TransitionApplied,
            TransitionBenignNoWrite,
        }
        for computation in bundle["sealed"].computations
    )

    # Without temporal enrichment: typed missing_history_field.
    projection0 = project_e2_index(shadow, content_resolver_from_shadow(shadow))
    gap0 = diagnose_e2_projection_gaps(shadow, projection0)
    assert gap0 is FinlandE2DispositionKind.MISSING_HISTORY_FIELD

    temporal = _temporal_from_findings(bundle["findings"], _PRIMARY_AFFECTING)
    enriched = enrich_finland_e2_shadow_temporal(shadow, temporal)
    projection = project_e2_index(enriched, content_resolver_from_shadow(enriched))
    assert diagnose_e2_projection_gaps(enriched, projection) is None
    assert projection.coverage_emit_version >= 1
    assert projection.authorizes_mutation is False

    check = check_finland_e2_index_projection(
        shadow_history=enriched,
        projection=projection,
    )
    assert check.accepted is True
    assert check.authorizes_mutation is False

    serving_counts = _serving_version_counts(
        bundle["context"], bundle["lo_ops"], _PRIMARY_LABELS
    )
    # Selected-family deletion omits lo_ops for the slice.
    assert bundle["lo_ops"] == []
    disposition = evaluate_e2_serving_timeline_parity(
        projection=projection,
        serving_version_count_by_label=serving_counts,
        enrichment_attempted=True,
        primary_witness=f"{_PRIMARY_AFFECTING}->{_PRIMARY_AFFECTED}",
        second_witness=f"{_SECOND_AFFECTING}->{_SECOND_AFFECTED}",
    )
    assert disposition.kind is FinlandE2DispositionKind.INCUMBENT_INDEX_LOSS
    assert disposition.enrichment_attempted is True
    assert disposition.b_plus_selected is True
    assert disposition.authorizes_mutation is False

    # PIT selection over committed rails (no materialize_pit_ex).
    first_delta = next(
        delta
        for delta in enriched.waves[0].index_deltas
        if delta.index_disposition.value == "emit_version"
    )
    pit = project_e2_pit_selection(
        projection,
        address_path=first_delta.address_path,
        as_of=temporal.effective,
    )
    assert pit.selection_status == "selected"
    assert pit.selected_content_ref is not None


def test_e2_second_shape_capture_and_disposition() -> None:
    bundle = _run_slice(
        affecting=_SECOND_AFFECTING,
        affected=_SECOND_AFFECTED,
        labels=_SECOND_LABELS,
    )
    shadow = bundle["shadow"]
    assert shadow.subject_labels == _SECOND_LABELS
    assert len(shadow.waves[0].attempt_records) == 1
    temporal = _temporal_from_findings(bundle["findings"], _SECOND_AFFECTING)
    enriched = enrich_finland_e2_shadow_temporal(shadow, temporal)
    projection = project_e2_index(enriched, content_resolver_from_shadow(enriched))
    check = check_finland_e2_index_projection(
        shadow_history=enriched,
        projection=projection,
    )
    assert check.accepted is True
    disposition = evaluate_e2_serving_timeline_parity(
        projection=projection,
        serving_version_count_by_label=_serving_version_counts(
            bundle["context"], bundle["lo_ops"], _SECOND_LABELS
        ),
        enrichment_attempted=True,
        primary_witness=f"{_PRIMARY_AFFECTING}->{_PRIMARY_AFFECTED}",
        second_witness=f"{_SECOND_AFFECTING}->{_SECOND_AFFECTED}",
    )
    assert disposition.kind is FinlandE2DispositionKind.INCUMBENT_INDEX_LOSS
    assert disposition.b_plus_selected is True


def test_e2_observer_off_noninterference() -> None:
    """Observer off ≡ same sealed population roots as observer on."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(_PRIMARY_AFFECTED)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()

    def _seal_only(*, with_shadow: bool):
        formula = []
        sealed = []
        members = []
        consumers = []
        shadows = [] if with_shadow else None
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=_PRIMARY_AFFECTING,
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id=_PRIMARY_AFFECTED,
                corpus=corpus,
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=formula,
                member_effect_populations_out=members,
                structural_replace_transition_populations_out=sealed,
                structural_replace_consumer_accounts_out=consumers,
                e2_shadow_histories_out=shadows,
            ),
        )
        return sealed[0].population_root, consumers[0].account_root

    off_pop, off_cons = _seal_only(with_shadow=False)
    on_pop, on_cons = _seal_only(with_shadow=True)
    assert off_pop == on_pop
    assert off_cons == on_cons


def test_e2_checker_rejects_corrupted_projection() -> None:
    bundle = _run_slice(
        affecting=_PRIMARY_AFFECTING,
        affected=_PRIMARY_AFFECTED,
        labels=_PRIMARY_LABELS,
    )
    temporal = _temporal_from_findings(bundle["findings"], _PRIMARY_AFFECTING)
    enriched = enrich_finland_e2_shadow_temporal(bundle["shadow"], temporal)
    projection = project_e2_index(enriched, content_resolver_from_shadow(enriched))
    # Drop a projected version to break reverse-version conservation.
    corrupted = type(projection)(
        versions=projection.versions[1:],
        residuals=projection.residuals,
        findings=projection.findings,
        coverage_emit_version=projection.coverage_emit_version,
        coverage_non_indexed=projection.coverage_non_indexed,
        coverage_missing_content=projection.coverage_missing_content,
    )
    check = check_finland_e2_index_projection(
        shadow_history=enriched,
        projection=corrupted,
    )
    assert check.accepted is False
    assert any("reverse_version_missing" in item for item in check.blocking_residuals)


def test_e2_content_resolver_fails_closed_outside_domain() -> None:
    bundle = _run_slice(
        affecting=_SECOND_AFFECTING,
        affected=_SECOND_AFFECTED,
        labels=_SECOND_LABELS,
    )
    resolver = content_resolver_from_shadow(bundle["shadow"])
    with pytest.raises(ValueError, match="e2_content_reference_unavailable"):
        resolver.resolve("sha256:" + ("ab" * 32))


def test_e2_deleted_labs_remain_absent() -> None:
    forbidden = (
        "src/lawvm/finland/amendment_member_prestate.py",
        "src/lawvm/finland/amendment_member_admission.py",
        "src/lawvm/finland/amendment_member_apply.py",
        "src/lawvm/finland/amendment_member_serving.py",
        "src/lawvm/finland/exact_section_replace.py",
    )
    for path in forbidden:
        assert not Path(path).exists(), path


def test_e2_no_circular_provision_timeline_shadow_source() -> None:
    """Shadow modules must not import ProvisionTimeline as capture input."""

    for path in (
        Path("src/lawvm/finland/e2_shadow_history.py"),
        _PROJECTOR_PATH,
        _CHECKER_PATH,
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert "timeline" not in node.module
                names = {alias.name for alias in node.names}
                assert "ProvisionTimeline" not in names
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "timeline" not in alias.name
                    assert "ProvisionTimeline" not in alias.name
