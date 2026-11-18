"""Ordinary-entrypoint qualification for authorized Finland checked-history cutover.

Owns bounded regressions that drive archived witnesses through ordinary
``replay_xml`` / genuine selector / acquisition / checked history / freeze
verifier / PIT owners. Ordinary entrypoint uses actual defaults (no private
account kwargs). Repeated ordinary requests check stability of statute
observables, not independent before/after legal correctness or request neutrality.

Nonclaims: no corpus-wide coverage; no release/public-seam claim; no
permission-from-evidence.
"""
from tests.pinned_manifestation_archive import PinnedManifestationArchive
from tests.test_parent_process_terminal_edits import (
    replace_parent_process_terminal,
)


import dataclasses
import datetime as dt
import hashlib
import inspect
import sqlite3
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from farchive import Farchive

import lawvm.core.timeline as timeline_module
import lawvm.finland.replay_entrypoint as replay_entrypoint_module
from lawvm.finland import structural_replace_transition
from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import CommittedContributionWriteOrigin, IRStatute, ProvisionWriteOrigin
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.timeline import materialize_compiled_pit_ex
from lawvm.core.timeline_occurrence import TimelineFrozenOutputProduct
from lawvm.core.timeline_output_verification import (
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineOutputVerificationAgreement,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    MaterializationResult,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionAgreement,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCommittedVersionInput,
    TimelineCompleteHistoryInputAccount,
    TimelineCompleteHistoryInputAgreement,
    TimelineCompilationResult,
    TimelineParentCheckedCompositionRelation,
    TimelineParentCheckedOutputComposition,
    TimelineParentCheckedProcessTerminal,
    TimelineParentCompositionOutputBindingAgreement,
    TimelineParentUnresolvedProcessTerminal,
    check_timeline_complete_history_input_account,
    check_timeline_checked_history_composition,
)
from lawvm.finland import amendment_index
from lawvm.finland.consolidated_store import ConsolidatedArtifactSelector
from lawvm.finland.corpus import get_consolidated_oracle_context
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.process_call import ResolvedProcessAmendmentCall
from lawvm.finland.amendment_member_effect import FinlandMemberEffectCompileInputs
from lawvm.finland.process_result_builder import (
    FinlandCompositionProcessEvidence,
    FinlandProcessPhaseResult,
)
from lawvm.finland.replay_pipeline import ReplayPlan
from lawvm.finland.replay_product_assembly import ReplayProductAssemblyRequest
from lawvm.finland.replay_products import _InstalledCheckedReplaceDisagreement
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.selected_legal_state_projection import selected_legal_state_projection
from lawvm.finland.statute import FiReplayRunAccount, ReplayResult, ReplayState
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.parser_operation_partition_check import (
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionAgreement,
    ParserOperationPartitionDisagreement,
    ParserOperationPartitionResult,
)

def _predecessor_partition_row(row: object) -> ParserOperationPartitionResult:
    """These tests exercise the predecessor partition rows; a selected-unit row here is a test-premise failure."""
    assert isinstance(
        row,
        (ParserOperationPartitionAgreement, ParserOperationOutsideFamilyAgreement, ParserOperationPartitionDisagreement),
    ), type(row)
    return row


_FINLEX_ARCHIVE_PATH = resolve_farchive_path("finlex.farchive")[0]
_AMENDMENT_INDEX_CSV = amendment_index._default_cache_csv()
_AMENDMENT_INDEX_META = _AMENDMENT_INDEX_CSV.with_suffix(".meta.json")
_INDEX_MUTATION_OWNERS = (
    "_amendment_index_cache_lock",
    "build_amendment_index",
    "_write_amendment_index_cache",
    "_write_cache_meta_atomic",
)


@dataclasses.dataclass(frozen=True, slots=True)
class _OrdinaryWitnessCase:
    parent_id: str
    oracle_version_tag: str
    source_work_id: str
    expected_section_labels: tuple[str, ...]
    expected_oracle_cutoff: str
    expected_effective_date: str
    expected_oracle_digest: str


_ORDINARY_WITNESS_CASES = (
    _OrdinaryWitnessCase(
        parent_id="2023/127",
        oracle_version_tag="20260087",
        source_work_id="2026/87",
        expected_section_labels=("3", "4"),
        expected_oracle_cutoff="2026-01-22",
        expected_effective_date="2026-01-26",
        expected_oracle_digest=(
            "268edbf09e4588742d76ce742f164cf8ff92b5a36e34e2a218083268b639ad10"
        ),
    ),
    _OrdinaryWitnessCase(
        parent_id="2024/716",
        oracle_version_tag="20260100",
        source_work_id="2026/100",
        expected_section_labels=("1",),
        expected_oracle_cutoff="2026-01-29",
        expected_effective_date="2026-02-01",
        expected_oracle_digest=(
            "cbadaa49625462664d348e9e49df3fabedee2a95b9386dfe2ef00030dc9b9cb2"
        ),
    ),
)


@dataclasses.dataclass(frozen=True, slots=True)
class _OrdinaryReplayCapture:
    result: ReplayResult
    plan: ReplayPlan
    compiled: TimelineCompilationResult
    compile_base: IRStatute


def _farchive_available() -> bool:
    candidate = _FINLEX_ARCHIVE_PATH
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _refuse_amendment_index_mutation(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError(
        "refusing amendment-index rebuild/write during ordinary cutover qualification"
    )


def _instants_from_qualified_effective(effective_date: str) -> tuple[str, str, str]:
    day = dt.date.fromisoformat(effective_date)
    return (
        (day + dt.timedelta(days=-1)).isoformat(),
        day.isoformat(),
        (day + dt.timedelta(days=1)).isoformat(),
    )


@contextmanager
def _cache_only_corpus(
    monkeypatch: pytest.MonkeyPatch,
    *,
    pinned_case: "_OrdinaryWitnessCase | None" = None,
) -> Generator[TransparentCorpusStore]:
    if not _farchive_available():
        pytest.skip(
            "data/finlex.farchive not present; skipping ordinary cutover qualification"
        )
    archive_path = _FINLEX_ARCHIVE_PATH.resolve(strict=True)
    index_csv = _AMENDMENT_INDEX_CSV.resolve()
    index_meta = _AMENDMENT_INDEX_META.resolve()
    if not index_csv.is_file() or not index_meta.is_file():
        raise AssertionError(
            "maintained amendment index CSV/meta required for ordinary qualification"
        )
    binding = (
        _resolve_pinned_oracle_binding(pinned_case)
        if pinned_case is not None
        else None
    )
    archive: Farchive | None = None
    corpus: TransparentCorpusStore | None = None
    try:
        with monkeypatch.context() as scoped:
            for owner_name in _INDEX_MUTATION_OWNERS:
                scoped.setattr(amendment_index, owner_name, _refuse_amendment_index_mutation)
            archive = Farchive(str(archive_path), readonly=True)
            # When the authored witness predates an upstream consolidated
            # republication, reads of the pinned locator resolve the retained
            # manifestation — the bytes the checked attempt consumes are the
            # witnessed bytes, not the republished head. Every other locator
            # and archive surface stays live.
            bound_archive: object = (
                PinnedManifestationArchive(
                    archive,
                    pinned_locator=binding.locator,
                    pinned_at=binding.pinned_at,
                )
                if binding is not None and binding.pinned_at is not None
                else archive
            )
            corpus = TransparentCorpusStore(bound_archive, cache_only=True)
            if corpus._cache_only is not True:
                raise AssertionError("corpus store is not cache-only")
            if amendment_index._default_cache_csv().resolve() != index_csv:
                raise AssertionError("unexpected amendment index path")
            fingerprint = amendment_index._corpus_source_fingerprint(corpus)
            if fingerprint is None:
                raise AssertionError("cannot fingerprint the maintained source archive")
            if Path(str(fingerprint["path"])).resolve() != archive_path:
                raise AssertionError("amendment index fingerprint names a different archive")
            if not amendment_index._amendment_index_cache_is_current(index_csv, fingerprint):
                raise AssertionError("amendment index is stale; refusing rebuild or selection")
            yield corpus
    finally:
        if corpus is not None:
            corpus.close()
        elif archive is not None:
            archive.close()


@dataclasses.dataclass(frozen=True, slots=True)
class _PinnedOracleBinding:
    """Independently pinned facts about the witnessed manifestation.

    ``pinned_at`` is the ``observed_from`` instant of the retained span the
    current head displaced — the moment the witnessed manifestation became
    live — or ``None`` when the pin still IS the live head (no republication
    drift yet). ``live_head_digest`` records the current head the archive
    serves today: live drift evidence, never the witness subject.

    Scope: the binding covers the ``fin@`` consolidated oracle locator only.
    The sibling ``swe@20260087`` locator has a single Nov-3 span — no
    pre-republication baseline exists for it — so swe-language reads stay
    live-current and unwitnessed by this carrier.
    """

    locator: str
    pinned_at: dt.datetime | None
    expected_digest: str
    live_head_digest: str


def _resolve_pinned_oracle_binding(
    case: _OrdinaryWitnessCase,
) -> _PinnedOracleBinding:
    selector = ConsolidatedArtifactSelector.exact_embedded_version(case.oracle_version_tag)
    archive = Farchive(str(_FINLEX_ARCHIVE_PATH.resolve(strict=True)), readonly=True)
    try:
        corpus = TransparentCorpusStore(archive, cache_only=True)
        try:
            ctx = get_consolidated_oracle_context(case.parent_id, corpus, selector)
            if not ctx.locator:
                raise AssertionError(
                    f"archived oracle locator empty for {case.parent_id}"
                )
            if ctx.version_tag != case.oracle_version_tag:
                raise AssertionError("archived oracle version_tag drift")
            if ctx.oracle_version_amendment_id != case.source_work_id:
                raise AssertionError("archived oracle amendment identity drift")
            if ctx.cutoff_date is None or ctx.cutoff_date.isoformat() != (
                case.expected_oracle_cutoff
            ):
                raise AssertionError("archived oracle cutoff drift from retained witness")
            oracle_bytes = corpus.read_locator(ctx.locator)
            if type(oracle_bytes) is not bytes:
                raise AssertionError("archived oracle bytes unavailable")
            digest = hashlib.sha256(oracle_bytes).hexdigest()
            if digest != ctx.manifestation_digest:
                raise AssertionError("oracle manifestation digest disagree")
            # The witness pin binds the manifestation OBSERVED for this locator
            # — a closed span in the archive's own locator_span lineage — never
            # "whatever bytes are current". An upstream consolidated
            # republication legitimately advances the current manifestation;
            # the retained observation must stay byte-exact and bound to this
            # locator (evidence, not authority over current bytes).
            spans = archive.history(ctx.locator)
            pin_span = next(
                (
                    span
                    for span in spans
                    if span.digest == case.expected_oracle_digest
                ),
                None,
            )
            if pin_span is None:
                raise AssertionError(
                    "retained oracle witness manifestation absent from archive "
                    "locator lineage"
                )
            retained_bytes = archive.read(case.expected_oracle_digest)
            if type(retained_bytes) is not bytes:
                raise AssertionError("retained oracle witness bytes unavailable")
            if hashlib.sha256(retained_bytes).hexdigest() != case.expected_oracle_digest:
                raise AssertionError("retained oracle witness bytes corrupted")
            open_heads = [span for span in spans if span.observed_until is None]
            if len(open_heads) != 1:
                raise AssertionError(
                    "archive locator lineage lacks a unique open head span"
                )
            head = open_heads[0]
            if head.digest != case.expected_oracle_digest:
                # The pin must be the retained span the current head DISPLACED
                # — the manifestation current when this witness was authored.
                # Any earlier closed span is a different generation; accepting
                # it would let a stale or wrong pin silently pass (ORL-SUBJECT).
                if pin_span.observed_until != head.observed_from:
                    raise AssertionError(
                        "pinned oracle span is not the retained manifestation "
                        "the current head displaced"
                    )
                pinned_at = pin_span.observed_from
                # The temporal read at the pinned instant must return the same
                # byte-exact manifestation as the digest read — the
                # substitution the checked attempt consumes.
                temporal_bytes = archive.get(ctx.locator, at=pinned_at)
                if type(temporal_bytes) is not bytes or (
                    hashlib.sha256(temporal_bytes).hexdigest()
                    != case.expected_oracle_digest
                ):
                    raise AssertionError(
                        "temporal read of pinned oracle span disagrees with "
                        "retained witness bytes"
                    )
            else:
                pinned_at = None
        finally:
            corpus.close()
    finally:
        archive.close()
    return _PinnedOracleBinding(
        locator=ctx.locator,
        pinned_at=pinned_at,
        expected_digest=case.expected_oracle_digest,
        live_head_digest=head.digest,
    )


def _require_archived_oracle_selector(case: _OrdinaryWitnessCase) -> ConsolidatedArtifactSelector:
    _resolve_pinned_oracle_binding(case)
    return ConsolidatedArtifactSelector.exact_embedded_version(case.oracle_version_tag)


def _section_replace_labels(ops: list[ResolvedOp]) -> tuple[str, ...]:
    labels: list[str] = []
    for op in ops:
        if type(op) is not ResolvedOp:
            raise AssertionError("source compilation stage carried a non-ResolvedOp")
        intent = op.intent
        if intent is None or type(intent).__name__ != "Replace":
            continue
        if op.target_unit_kind != "section":
            continue
        labels.append(str(op.target_norm))
    return tuple(labels)


def _run_ordinary_replay(
    *,
    monkeypatch: pytest.MonkeyPatch,
    corpus: TransparentCorpusStore,
    case: _OrdinaryWitnessCase,
    oracle_selector: ConsolidatedArtifactSelector,
) -> _OrdinaryReplayCapture:
    """Ordinary entrypoint only: no private routes or checked-account injection."""

    plans: list[ReplayPlan] = []
    compile_rows: list[tuple[IRStatute, TimelineCompilationResult]] = []
    real_execute = replay_entrypoint_module.execute_replay_plan
    real_compile = timeline_module.compile_timelines_ex
    execute_fn = cast(Callable[..., object], real_execute)
    compile_fn = cast(Callable[..., object], real_compile)

    def observed_execute(plan: ReplayPlan, **kwargs: Any) -> ReplayState:
        routes = kwargs.get("_parent_source_formula_routes", ())
        if routes:
            raise AssertionError(
                "ordinary qualification must not receive private source-formula routes"
            )
        if kwargs.get("checked_transition_history_input") is not None:
            raise AssertionError(
                "ordinary qualification must not inject checked_transition_history_input"
            )
        plans.append(plan)
        return cast(ReplayState, execute_fn(plan, **kwargs))

    def observed_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        compiled = cast(TimelineCompilationResult, compile_fn(*args, **kwargs))
        bound = inspect.signature(compile_fn).bind(*args, **kwargs)
        bound.apply_defaults()
        base = bound.arguments["base"]
        if type(base) is not IRStatute:
            raise AssertionError("ordinary compile base is not IRStatute")
        compile_rows.append((base, compiled))
        return compiled

    with monkeypatch.context() as scoped:
        scoped.setattr(replay_entrypoint_module, "execute_replay_plan", observed_execute)
        scoped.setattr(timeline_module, "compile_timelines_ex", observed_compile)
        result = replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id=case.parent_id,
                mode="official_consolidation",
                corpus=corpus,
                quiet=True,
                oracle_selector=oracle_selector,
            )
        )
    if type(result) is not ReplayResult:
        raise AssertionError("ordinary replay_xml did not return ReplayResult")
    if len(plans) != 1:
        raise AssertionError("ordinary replay did not execute exactly one plan")
    matching = tuple(
        (base, compiled)
        for base, compiled in compile_rows
        if compiled.absence_admission_context is result.products.absence_admission_context
    )
    if len(matching) != 1:
        raise AssertionError(
            "ordinary replay did not join exactly one compile by absence context"
        )
    base, compiled = matching[0]
    return _OrdinaryReplayCapture(
        result=result,
        plan=plans[0],
        compiled=compiled,
        compile_base=base,
    )


def _assert_selector_and_source_conservation(
    *,
    case: _OrdinaryWitnessCase,
    capture: _OrdinaryReplayCapture,
) -> tuple[str, ...]:
    plan = capture.plan
    if plan.cutoff_date is None or plan.cutoff_date.isoformat() != (
        case.expected_oracle_cutoff
    ):
        raise AssertionError("ordinary selector cutoff drifted from retained witness")
    if plan.oracle_version_amendment_id != case.source_work_id:
        raise AssertionError("ordinary selector oracle amendment identity drifted")
    selected = tuple(str(item) for item in plan.amendment_ids)
    if case.source_work_id not in selected:
        raise AssertionError(
            "ordinary selector omitted the retained witness source; "
            f"selected={selected!r}"
        )
    # Conserve the actual selected population; do not truncate to the witness alone.
    if selected != tuple(str(record["statute_id"]) for record in plan.amendment_records):
        raise AssertionError("plan amendment_ids disagree with amendment_records")
    stage_ids = tuple(
        stage.amendment_id for stage in capture.result.source_compilation.stages
    )
    ordered_stage_source_ids = tuple(
        amendment_id for index, amendment_id in enumerate(stage_ids)
        if index == 0 or stage_ids[index - 1] != amendment_id
    )
    if ordered_stage_source_ids != selected:
        raise AssertionError(
            "source-compilation stage source order differs from selected population: "
            f"selected={selected!r} stages={stage_ids!r}"
        )
    record = next(
        record
        for record in plan.amendment_records
        if record["statute_id"] == case.source_work_id
    )
    qualification = record.get("effective_date_qualification")
    if type(qualification) is not dict or qualification.get("qualification_status") != (
        "qualified"
    ):
        raise AssertionError("witness source lacks typed qualified effective authority")
    authority = qualification.get("authority")
    if type(authority) is not dict:
        raise AssertionError("witness qualification omitted authority")
    selected_effective = authority.get("effective_date")
    if (
        type(selected_effective) is not str
        or selected_effective != case.expected_effective_date
        or record.get("effective_date") != selected_effective
    ):
        raise AssertionError("witness qualified effective date drifted")
    if plan.cutoff_date.isoformat() == selected_effective:
        raise AssertionError("oracle cutoff must stay distinct from qualified effective date")
    run_account = capture.result.run_account
    if type(run_account) is not FiReplayRunAccount:
        raise AssertionError("ordinary replay omitted FiReplayRunAccount")
    if run_account.subject.parent_id != case.parent_id:
        raise AssertionError("run account parent subject drift")
    if run_account.source_read_results is not capture.result.source_read_results:
        raise AssertionError("run account lost exact source_read_results custody")
    if run_account.source_compilation is not capture.result.source_compilation:
        raise AssertionError("run account lost exact source_compilation custody")
    source_read_ids = tuple(
        source_read.claim.request_id for source_read in capture.result.source_read_results
    )
    if source_read_ids != selected:
        raise AssertionError("source-read population differs from selected-source order")
    for component in run_account.component_accounts:
        if not component.coverage.is_partition():
            raise AssertionError(f"run component {component.component.value} coverage does not partition")
    for source_read in capture.result.source_read_results:
        if not source_read.account.coverage.is_partition():
            raise AssertionError(f"source read {source_read.claim.request_id} coverage does not partition")
    for stage in capture.result.source_compilation.stages:
        if not stage.stage.coverage.is_partition():
            raise AssertionError(f"source compilation {stage.amendment_id} coverage does not partition")
    canonical = run_account.to_canonical_dict()
    if canonical["account_root"] != run_account.recompute_account_root():
        raise AssertionError("run account canonical projection root does not recompute")
    if len(canonical["source_read_results"]) != len(capture.result.source_read_results):
        raise AssertionError("run account canonical projection omitted source-read rows")
    if len(canonical["source_compilation"]) != len(capture.result.source_compilation.stages):
        raise AssertionError("run account canonical projection omitted source-compilation rows")
    return selected


def _assert_ordinary_checked_activation(
    *,
    case: _OrdinaryWitnessCase,
    capture: _OrdinaryReplayCapture,
) -> TimelineCheckedHistoryComposition:
    from lawvm.core.timeline_occurrence import (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA,
    )

    compiled = capture.compiled
    composition = compiled.checked_history_composition
    if type(composition) is not TimelineCheckedHistoryComposition:
        raise AssertionError(
            "ordinary replay_xml lacked TimelineCheckedHistoryComposition for "
            f"{case.source_work_id}->{case.parent_id}; checked dispatch is "
            "not live on the ordinary entrypoint"
        )
    complete = compiled.complete_history_input_account
    if type(complete) is not TimelineCompleteHistoryInputAccount:
        raise AssertionError("ordinary activation omitted complete history input account")
    composition_check = check_timeline_checked_history_composition(
        composition, expected_population=composition.expected_population,
    )
    if type(composition_check) is not TimelineCheckedHistoryCompositionAgreement:
        raise AssertionError("independent checked-history composition check disagreed")
    if composition_check.composition_root != composition.composition_root:
        raise AssertionError("composition agreement is bound to a different root")

    retained = composition.retained_unresolved_influence_account
    if retained is not None:
        # Ordinary source-negative / pre-occurrence refusal: zero-wave influence.
        if composition.waves or composition.expected_population.waves:
            raise AssertionError(
                "zero-wave retained influence composition retained nonempty waves"
            )
        if retained.influence_count < 1:
            raise AssertionError("zero-wave retained influence lost unresolved influence")
        if retained.affected_work_id != case.parent_id:
            raise AssertionError("retained influence affected work drift")
        if retained.affecting_work_id != case.source_work_id:
            raise AssertionError("retained influence affecting work drift")
        product = compiled.frozen_output_product
        if type(product) is not TimelineFrozenOutputProduct:
            raise AssertionError("zero-wave ordinary activation omitted frozen product")
        if product.root_inventory.output_account.schema != (
            TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
        ) or product.root_inventory.output_account.profile != (
            TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
        ):
            raise AssertionError("zero-wave ordinary activation lost v11 output profile")
        parent_input = composition.parent_receiving_input
        if parent_input is None:
            raise AssertionError("zero-wave ordinary activation detached parent custody")
        influence_terminals = tuple(
            terminal
            for terminal in parent_input.source_terminals
            if terminal.source_work_id == case.source_work_id
        )
        if len(influence_terminals) != 1:
            raise AssertionError("ordinary source-negative lost its sole witness terminal")
        witness_terminal = influence_terminals[0]
        if type(witness_terminal) is not TimelineParentUnresolvedProcessTerminal:
            raise AssertionError(
                "ordinary source-negative terminal kind drift: "
                f"{type(witness_terminal).__name__}"
            )
        if witness_terminal.execution_evidence is not None:
            raise AssertionError(
                "ordinary source-negative invented member-emission execution evidence"
            )
        if witness_terminal.source_compilation_history_account is not retained:
            raise AssertionError(
                "ordinary source-negative lost exact retained history-account custody"
            )
        return composition

    if complete.contribution_count != len(case.expected_section_labels):
        raise AssertionError(
            "ordinary activation contribution_count drifted from expected labels: "
            f"{complete.contribution_count} != {len(case.expected_section_labels)}"
        )
    contribution_roots: list[str] = []
    committed_paths: list[tuple[tuple[str, str], ...]] = []
    for wave in composition.waves:
        account = wave.account
        if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise AssertionError("composition wave account species drift")
        check = check_timeline_complete_history_input_account(account)
        if type(check) is not TimelineCompleteHistoryInputAgreement:
            raise AssertionError("checked wave failed complete-history agreement")
        contribution_roots.extend(account.contribution_occurrence_roots)
        for terminal in (
            *account.member_terminals,
            *account.account_residual_terminals,
        ):
            if type(terminal) is TimelineCommittedVersionInput:
                committed_paths.append(terminal.resolved_target_path)
                if terminal.affecting_work_id != case.source_work_id:
                    raise AssertionError("committed terminal affecting_work_id drift")
                if terminal.affected_work_id != case.parent_id:
                    raise AssertionError("committed terminal affected_work_id drift")
    if Counter(complete.contribution_occurrence_roots) != Counter(contribution_roots):
        raise AssertionError(
            "complete contribution population Counter disagrees with wave aggregate"
        )
    # resolved_target_path is an exact path of (kind, label) steps.
    expected_paths = tuple((("section", label),) for label in case.expected_section_labels)
    if tuple(committed_paths) != expected_paths:
        raise AssertionError(
            "committed terminal path population drifted from expected labels: "
            f"{committed_paths!r} != {expected_paths!r}"
        )
    return composition


def _assert_committed_origins_and_no_selected_family_resolved_ops(
    *,
    case: _OrdinaryWitnessCase,
    capture: _OrdinaryReplayCapture,
) -> None:
    compiled = capture.compiled
    composition = compiled.checked_history_composition
    zero_wave_influence = (
        type(composition) is TimelineCheckedHistoryComposition
        and composition.retained_unresolved_influence_account is not None
    )
    committed: list[CommittedContributionWriteOrigin] = []
    for timeline in compiled.timelines.values():
        for version in timeline.versions:
            origin = version.replay_origin
            if type(origin) is CommittedContributionWriteOrigin:
                committed.append(origin)
            elif type(origin) is ProvisionWriteOrigin:
                # Outside/ordinary ops may still use ProvisionWriteOrigin.
                continue
    witness_committed = tuple(
        origin
        for origin in committed
        if origin.affecting_work_id == case.source_work_id
        and origin.affected_work_id == case.parent_id
    )
    if zero_wave_influence:
        if witness_committed:
            raise AssertionError(
                "zero-wave ordinary source-negative invented "
                f"CommittedContributionWriteOrigin rows for {case.source_work_id}"
            )
    else:
        if len(witness_committed) != len(case.expected_section_labels):
            raise AssertionError(
                "expected CommittedContributionWriteOrigin "
                f"population for {case.source_work_id}; "
                f"found={len(witness_committed)} expected={len(case.expected_section_labels)}"
            )
        origin_paths = tuple(origin.resolved_target_path for origin in witness_committed)
        expected_paths = tuple(
            (("section", label),) for label in case.expected_section_labels
        )
        if Counter(origin_paths) != Counter(expected_paths):
            raise AssertionError(
                "CommittedContributionWriteOrigin path population drifted: "
                f"{origin_paths!r} != {expected_paths!r}"
            )
        for origin in witness_committed:
            if origin.authorizes_mutation or origin.replay_authorized:
                raise AssertionError(
                    "CommittedContributionWriteOrigin must not authorize"
                )
            if origin.grants_execution_permit or origin.executes_operations:
                raise AssertionError(
                    "CommittedContributionWriteOrigin must not execute"
                )

    witness_stages = tuple(
        stage
        for stage in capture.result.source_compilation.stages
        if stage.amendment_id == case.source_work_id
    )
    if not witness_stages:
        raise AssertionError("witness source compilation stage absent")
    selected_family_labels: list[str] = []
    for stage in witness_stages:
        selected_family_labels.extend(_section_replace_labels(list(stage.stage.value)))
    leaked = tuple(
        label
        for label in selected_family_labels
        if label in case.expected_section_labels
    )
    if leaked:
        raise AssertionError(
            "selected-family section Replace "
            f"ResolvedOps still present downstream for labels {leaked!r}; "
            "typed exclusion/omit is not live on ordinary entrypoint"
        )


def _assert_freeze_and_pit(
    *,
    case: _OrdinaryWitnessCase,
    capture: _OrdinaryReplayCapture,
) -> tuple[MaterializationResult, MaterializationResult, MaterializationResult]:
    compiled = capture.compiled
    product = compiled.frozen_output_product
    if type(product) is not TimelineFrozenOutputProduct:
        raise AssertionError("ordinary activation omitted frozen_output_product")
    binding = compiled.checked_history_output_binding_agreement
    if type(binding) is not TimelineCheckedHistoryOutputBindingAgreement:
        raise AssertionError("ordinary activation omitted checked-history output binding")
    composition = compiled.checked_history_composition
    if type(composition) is not TimelineCheckedHistoryComposition:
        raise AssertionError("frozen output lost its checked-history composition")
    verification = verify_timeline_frozen_output(product)
    if type(verification) is not TimelineOutputVerificationAgreement:
        raise AssertionError("independent freeze verifier disagreed")
    if not (
        binding.output_account_root
        == verification.output_account_root
        == product.root_inventory.output_account.baseline_root
    ):
        raise AssertionError("verifier/binding/frozen roots disagree")
    if (
        binding.expected_history_input_account_root is not None
        or binding.expected_history_composition_root != composition.composition_root
    ):
        raise AssertionError("frozen binding does not join the actual composition root")
    parent_binding = compiled.parent_composition_output_binding_agreement
    if type(parent_binding) is not TimelineParentCompositionOutputBindingAgreement:
        raise AssertionError("frozen output lost its parent composition binding")
    parent_agreement = parent_binding.parent_agreement
    output_composition = parent_binding.output_composition
    if (
        type(output_composition) is not TimelineParentCheckedOutputComposition
        or output_composition.output_binding is not binding
        or output_composition.relation is not parent_agreement.history
        or type(parent_agreement.history) is not TimelineParentCheckedCompositionRelation
        or parent_agreement.history.composition is not composition
        or parent_agreement.history.expected_population is not composition.expected_population
    ):
        raise AssertionError("parent output binding changed the exact composition subject")
    if (
        parent_binding.finished_product is not product
        or parent_binding.bound_product is not product
        or parent_binding.output_verification is not compiled.output_verification_agreement
        or parent_binding.finish_bundle is not compiled.finish_bundle
    ):
        raise AssertionError("parent output binding lost the exact frozen result")
    if parent_binding.output_verification != verification:
        raise AssertionError("retained parent verification differs from independent frozen verification")
    if compiled.finish_bundle is None or compiled.finish_bundle.frozen_product is not product:
        raise AssertionError("finish_bundle does not bind frozen product")
    compiled.finish_bundle.require_frozen_consistency()

    pit_base = capture.compile_base
    if (
        pit_base.statute_id != case.parent_id
        or pit_base.title != capture.plan.ctx.title
        or pit_base.body is not capture.plan.ctx.base_ir
    ):
        raise AssertionError("PIT base differs from ordinary compile/plan base")
    instants = _instants_from_qualified_effective(case.expected_effective_date)
    pits = tuple(
        materialize_compiled_pit_ex(
            compiled,
            instant,
            base=pit_base,
            query_type="governing",
            label_norm=fi_label_norm,
        )
        for instant in instants
    )
    for instant, pit in zip(instants, pits, strict=True):
        if pit.materialization_status != "materialized":
            raise AssertionError(f"PIT failed to materialize at {instant}")
        if pit.account.as_of != instant or pit.account.query_type != "governing":
            raise AssertionError("PIT query context drift")
    return cast(
        tuple[MaterializationResult, MaterializationResult, MaterializationResult],
        pits,
    )


def _assert_pit_observable_parity(
    left: MaterializationResult,
    right: MaterializationResult,
) -> None:
    if ImmutableIRStateSnapshot(exclusively_owned_root=left.statute.body) != (
        ImmutableIRStateSnapshot(exclusively_owned_root=right.statute.body)
    ):
        raise AssertionError("ordinary vs legacy/private PIT body snapshot drifted")
    if (
        left.statute.statute_id,
        left.statute.title,
        dict(left.statute.metadata),
    ) != (
        right.statute.statute_id,
        right.statute.title,
        dict(right.statute.metadata),
    ):
        raise AssertionError("ordinary vs legacy/private PIT identity/metadata drifted")


def test_oracle_witness_pin_resolves_retained_manifestation_via_lineage() -> None:
    """Positive: the pin resolves to a byte-exact retained span in the
    locator's own lineage after upstream consolidated republication."""
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    assert type(selector) is ConsolidatedArtifactSelector


def test_oracle_witness_pin_refuses_wrong_retained_span_generation() -> None:
    """Adverse: a digest that IS a retained span — but an earlier generation
    than the one the current head displaced — must be refused. The witness
    binds the manifestation current at authoring, not any retained span.
    ``7648cd38…`` is the 2026-04→2026-06 generation of this locator."""
    forged = dataclasses.replace(
        _ORDINARY_WITNESS_CASES[0],
        expected_oracle_digest=(
            "7648cd38e706046db36f670c15d557dce67fbe0c18838ad507608a628672e9bb"
        ),
    )
    with pytest.raises(
        AssertionError, match="not the retained manifestation"
    ):
        _resolve_pinned_oracle_binding(forged)


@pytest.mark.parametrize(
    "case",
    _ORDINARY_WITNESS_CASES,
    ids=lambda case: f"{case.source_work_id.replace('/', '_')}_to_{case.parent_id.replace('/', '_')}",
)
def test_oracle_witness_binds_consumed_manifestation_and_records_drift(
    case: _OrdinaryWitnessCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pinned corpus consumes the retained (witnessed) manifestation —
    not the republished head — while the live head stays visible evidence."""
    binding = _resolve_pinned_oracle_binding(case)
    if binding.pinned_at is None:
        pytest.skip("no republication drift recorded in this capture")
    assert binding.live_head_digest != binding.expected_digest
    selector = ConsolidatedArtifactSelector.exact_embedded_version(
        case.oracle_version_tag
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        ctx = get_consolidated_oracle_context(case.parent_id, corpus, selector)
        # The per-corpus ctx cache means replay resolves this identical object:
        # consumed manifestation == witnessed manifestation.
        assert ctx.manifestation_digest == case.expected_oracle_digest
        assert ctx.locator == binding.locator
        assert ctx.version_tag == case.oracle_version_tag
        assert ctx.oracle_version_amendment_id == case.source_work_id
        assert ctx.cutoff_date is not None and ctx.cutoff_date.isoformat() == (
            case.expected_oracle_cutoff
        )
        consumed_bytes = corpus.read_locator(ctx.locator)
        assert type(consumed_bytes) is bytes
        assert hashlib.sha256(consumed_bytes).hexdigest() == (
            case.expected_oracle_digest
        )
        # The underlying archive still serves the republished head live —
        # drift is recorded evidence, not silently reconciled. ``resolve`` is
        # undelegated (live head); an explicit ``at=now`` read bypasses the pin.
        live = corpus._archive.resolve(binding.locator)
        assert live is not None and live.digest == binding.live_head_digest
        live_bytes = corpus._archive.get(
            binding.locator, at=dt.datetime.now(dt.timezone.utc)
        )
        assert type(live_bytes) is bytes
        assert hashlib.sha256(live_bytes).hexdigest() == binding.live_head_digest


def test_oracle_witness_pin_refuses_manifestation_absent_from_lineage() -> None:
    """Adverse: a digest with no locator lineage refuses; no other bytes can
    satisfy the retained-witness relation."""
    forged = dataclasses.replace(
        _ORDINARY_WITNESS_CASES[0],
        expected_oracle_digest="0" * 64,
    )
    with pytest.raises(
        AssertionError, match="absent from archive locator lineage"
    ):
        _require_archived_oracle_selector(forged)


@pytest.mark.parametrize(
    "case",
    _ORDINARY_WITNESS_CASES,
    ids=lambda case: f"{case.source_work_id.replace('/', '_')}_to_{case.parent_id.replace('/', '_')}",
)
def test_ordinary_entrypoint_checked_history_activation_witness(
    case: _OrdinaryWitnessCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ordinary replay_xml activates checked history for one archived witness."""

    oracle_selector = _require_archived_oracle_selector(case)
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        ordinary = _run_ordinary_replay(
            monkeypatch=monkeypatch,
            corpus=corpus,
            case=case,
            oracle_selector=oracle_selector,
        )
        selected = _assert_selector_and_source_conservation(case=case, capture=ordinary)
        # Pin the conserved selected population into the assertion surface.
        assert case.source_work_id in selected

        _assert_ordinary_checked_activation(case=case, capture=ordinary)
        _assert_committed_origins_and_no_selected_family_resolved_ops(
            case=case,
            capture=ordinary,
        )
        ordinary_pits = _assert_freeze_and_pit(case=case, capture=ordinary)

        # Repeat-run stability: repeating the same ordinary replay must conserve
        # PIT observables. Do not compare against the private route as a
        # second independent checked path after automatic activation.
        ordinary_again = _run_ordinary_replay(
            monkeypatch=monkeypatch,
            corpus=corpus,
            case=case,
            oracle_selector=oracle_selector,
        )
        again_pits = _assert_freeze_and_pit(case=case, capture=ordinary_again)
        for first_pit, second_pit in zip(ordinary_pits, again_pits, strict=True):
            _assert_pit_observable_parity(first_pit, second_pit)


_PRE_REPLACE_ROOT = "sha256:3a2025f04704b884f76c8007ed4a4780705b5b117aa431f351ee0534313a43e1"
_POST_REPLACE_ROOT = "sha256:5ef0075a0d940111db501da0e6fc508bb917cc3d1587b1eb1bb9a7c768e1718c"
_SOURCE_2026_87_DIGEST = "5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae"
_SECTION_3_MEMBER = "sha256:1c00dd9870efd311982732ea546eeb5dc1e799d447289cf6d98d73c7fbc0ac5a"
_SECTION_4_MEMBER = "sha256:fd4f0ed6bb114f893656d0b7fb83305abb8503a892eca38005cc7c2946559fe1"


def _strict_replay_2023_127(
    monkeypatch: pytest.MonkeyPatch, *, cut: str, stop_before: str = "",
) -> ReplayResult:
    with _cache_only_corpus(monkeypatch) as corpus:
        return replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127",
                mode="legal_pit",
                as_of=cut,
                stop_before=stop_before,
                strict_profile=default_finland_strict_profile(),
                quiet=True,
                corpus=corpus,
                build_full_products=not stop_before,
            ),
            sinks=ReplayXmlSinks(),
        )


def _selected_value_root(result: ReplayResult) -> object:
    selected = result.products.selected_legal_state
    assert selected is not None
    return selected_legal_state_projection(selected.value)["value_root"]


@pytest.mark.parametrize(
    "cut, selected_root",
    (("2026-01-25", _PRE_REPLACE_ROOT), ("9999-12-31", _POST_REPLACE_ROOT)),
    ids=("pre-effective-cut", "full-horizon"),
)
def test_strict_replay_returns_original_checked_writes_for_installed_versions(
    monkeypatch: pytest.MonkeyPatch, cut: str, selected_root: str,
) -> None:
    real_write = structural_replace_transition.replace_at_witnessed
    writes = {}

    def observe_write(*args, **kwargs):
        write = real_write(*args, **kwargs)
        assert write.receipt.op_id not in writes
        writes[write.receipt.op_id] = write
        return write

    monkeypatch.setattr(structural_replace_transition, "replace_at_witnessed", observe_write)
    result = _strict_replay_2023_127(monkeypatch, cut=cut)
    assert _selected_value_root(result) == selected_root
    assert result.write_receipts == ()
    evidence = result.products._installed_checked_replace_writes
    assert isinstance(evidence, tuple) and len(evidence) == len(writes) == 2
    assert result.timelines is not None
    receiving = result.products.verified_parent_receiving_subject
    assert receiving is not None
    finish = receiving.compiled.finish_bundle
    source_read, = result.source_read_results
    assert source_read.claim.locator == "finlex://sd/2026/87/fin/main.xml"
    assert type(source_read.value) is SourceReadProduced
    assert hashlib.sha256(source_read.value.data).hexdigest() == _SOURCE_2026_87_DIGEST

    for row, label, member_ref, section_hash in zip(
        evidence, ("3", "4"), (_SECTION_3_MEMBER, _SECTION_4_MEMBER),
        (
            "b58fd627fdaf7ff3c6ef3613a51f0fcb3b3f9ce4102181f84b54024239bf4c04",
            "8aa7cc24ebc9ce94dccc08eda7283d746fb65028c5ff1c1ad8e66dc65baa1fc9",
        ),
        strict=True,
    ):
        terminal = row.terminal
        original = writes[row.receipt.op_id]
        assert row.receipt is original.receipt and row.audit is original.audit
        assert row.source_read is source_read
        assert row.source_occurrence.source_revision_id == f"sha256:{_SOURCE_2026_87_DIGEST}"
        assert terminal.plan_member_ref == member_ref
        assert terminal.resolved_target_path == (("section", label),)
        assert row.receipt.replaced_paths == (
            (("hcontainer", ""), ("section", label), ("subsection", "1"), ("content", "")),
        )
        assert row.audit.audit_status == "clean"
        assert row.audit.observed_changed_paths == row.receipt.replaced_paths
        assert any(output is row.output for output in finish.produced_version_population.rows)
        reconciliation, = (
            receipt for receipt in finish.join_populations.reconciliation_receipts
            if receipt.map_occurrence.output_key == row.output.output_key
        )
        assert reconciliation.produced_row_root == row.output.row_root
        version = row.output.final_version
        assert version == result.timelines[row.output.address].versions[-1]
        assert version.effective == terminal.transition_instant == "2026-01-26"
        origin = version.replay_origin
        assert type(origin) is CommittedContributionWriteOrigin and origin.plan_member_ref == member_ref
        assert version.content == terminal.landed_section.to_ir_node()
        assert version.content is not None and structural_subtree_hash(version.content) == section_hash


def test_strict_replay_withholds_installed_write_evidence_if_a_member_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assemble = replay_entrypoint_module.assemble_replay_products

    def omit_one_computation(request: ReplayProductAssemblyRequest):
        products = assemble(request)
        assert products.verified_parent_receiving_subject is not None
        wave, = request.signals.checked_transition_history_evidence
        bodies = wave.ingress.transition_bodies
        assert bodies is not None
        population = bodies.checked_population.population
        first, omitted = population.computations
        assert omitted.subject.plan_member.member_ref == _SECTION_4_MEMBER
        # Fault injection after successful Core history, before the replay
        # evidence receiver sees the original Finnish population.
        object.__setattr__(population, "computations", (first,))
        return products

    monkeypatch.setattr(replay_entrypoint_module, "assemble_replay_products", omit_one_computation)
    result = _strict_replay_2023_127(monkeypatch, cut="9999-12-31")
    assert _selected_value_root(result) == _POST_REPLACE_ROOT
    assert result.products._installed_checked_replace_writes == _InstalledCheckedReplaceDisagreement(
        detail="Installed member lacks its checked write computation", member_ref=_SECTION_4_MEMBER,
    )


def test_strict_replay_stopped_before_amendment_has_no_installed_write_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _strict_replay_2023_127(monkeypatch, cut="2026-01-25", stop_before="2026/87")
    assert _selected_value_root(result) == _PRE_REPLACE_ROOT
    assert result.source_read_results == ()
    assert result.write_receipts == ()
    assert result.products._installed_checked_replace_writes is None


def test_ordinary_entrypoint_omits_private_control_kwargs() -> None:
    """Keep private overrides out of the ordinary production-path helper."""

    ordinary_runner = inspect.getsource(_run_ordinary_replay)
    assert "_parent_source_formula_routes=()" not in ordinary_runner
    assert "checked_transition_history_input=None" not in ordinary_runner


def _run_parent_replay_with_optional_observer_routes(
    *,
    monkeypatch: pytest.MonkeyPatch,
    corpus: TransparentCorpusStore,
    case: _OrdinaryWitnessCase,
    oracle_selector: ConsolidatedArtifactSelector,
    routes: tuple[object, ...] = (),
) -> tuple[ReplayResult, TimelineCompilationResult]:
    """Ordinary replay_xml with optional observer source-formula routes.

    Routes are observer accounting only; they must not change parent receiving
    acceptance. Distinct from ``_run_ordinary_replay``, which refuses routes.
    """

    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute

    typed_routes = cast(
        tuple[_ReplayParentSourceFormulaRoute, ...], tuple(routes)
    )
    if any(type(route) is not _ReplayParentSourceFormulaRoute for route in typed_routes):
        raise TypeError("observer routes must be exact _ReplayParentSourceFormulaRoute")
    compile_rows: list[TimelineCompilationResult] = []
    real_compile = timeline_module.compile_timelines_ex
    compile_fn = cast(Callable[..., object], real_compile)

    def observed_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        compiled = cast(TimelineCompilationResult, compile_fn(*args, **kwargs))
        compile_rows.append(compiled)
        return compiled

    with monkeypatch.context() as scoped:
        scoped.setattr(timeline_module, "compile_timelines_ex", observed_compile)
        result = replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id=case.parent_id,
                mode="official_consolidation",
                corpus=corpus,
                quiet=True,
                oracle_selector=oracle_selector,
                _parent_source_formula_routes=typed_routes,
            )
        )
    if type(result) is not ReplayResult:
        raise AssertionError("parent replay_xml did not return ReplayResult")
    matching = tuple(
        compiled
        for compiled in compile_rows
        if compiled.absence_admission_context is result.products.absence_admission_context
    )
    if len(matching) != 1:
        raise AssertionError(
            "parent replay did not join exactly one compile by absence context"
        )
    return result, matching[0]


def test_optional_observer_request_is_neutral_for_checked_parent_receiving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hostile observer label must not flip genuine checked parent Agreement.

    Counterexample: 2026/87 → 2023/127 with observer request label ``99``.
    Without request → Agreement; with request must still Agreement while
    retaining the observer occurrence receipt.
    """

    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )

    case = _ORDINARY_WITNESS_CASES[0]
    assert case.source_work_id == "2026/87"
    assert case.parent_id == "2023/127"
    selector = _require_archived_oracle_selector(case)
    hostile_route = _ReplayParentSourceFormulaRoute(
        source_work_id=case.source_work_id,
        request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id=case.source_work_id,
            affected_work_id=case.parent_id,
            labels=("99",),
        ),
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        _without_result, without_compiled = (
            _run_parent_replay_with_optional_observer_routes(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
                routes=(),
            )
        )
        _with_result, with_compiled = _run_parent_replay_with_optional_observer_routes(
            monkeypatch=monkeypatch,
            corpus=corpus,
            case=case,
            oracle_selector=selector,
            routes=(hostile_route,),
        )
    without_composition = without_compiled.checked_history_composition
    with_composition = with_compiled.checked_history_composition
    assert type(without_composition) is TimelineCheckedHistoryComposition
    assert type(with_composition) is TimelineCheckedHistoryComposition
    assert without_composition.retained_unresolved_influence_account is None
    assert with_composition.retained_unresolved_influence_account is None
    assert len(without_composition.waves) >= 1
    assert len(with_composition.waves) == len(without_composition.waves)
    without_check = check_timeline_checked_history_composition(
        without_composition,
        expected_population=without_composition.expected_population,
    )
    with_check = check_timeline_checked_history_composition(
        with_composition,
        expected_population=with_composition.expected_population,
    )
    assert type(without_check) is TimelineCheckedHistoryCompositionAgreement
    assert type(with_check) is TimelineCheckedHistoryCompositionAgreement
    parent_input = with_composition.parent_receiving_input
    assert parent_input is not None
    witness = next(
        terminal
        for terminal in parent_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert witness.source_formula_request_present is True
    assert type(witness) is TimelineParentCheckedProcessTerminal
    assert witness.checked_wave_evidence is not None


def test_optional_observer_request_is_neutral_for_influence_only_parent_receiving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Correct observer request must not flip influence-only parent acceptance.

    Counterexample: controlled SOURCE_ANCHOR_UNAVAILABLE on 2026/87 → 2023/127
    with observer request labels ``3,4``. Without request → ReplayResult with
    unresolved influence; with request must conserve the same outcome and
    retain the observer receipt.
    """

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )

    case = _ORDINARY_WITNESS_CASES[0]
    assert case.source_work_id == "2026/87"
    assert case.parent_id == "2023/127"
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled influence-only observer-neutrality refusal",
            ),
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    observer_route = _ReplayParentSourceFormulaRoute(
        source_work_id=case.source_work_id,
        request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id=case.source_work_id,
            affected_work_id=case.parent_id,
            labels=case.expected_section_labels,
        ),
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        without_result, without_compiled = (
            _run_parent_replay_with_optional_observer_routes(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
                routes=(),
            )
        )
        with_result, with_compiled = _run_parent_replay_with_optional_observer_routes(
            monkeypatch=monkeypatch,
            corpus=corpus,
            case=case,
            oracle_selector=selector,
            routes=(observer_route,),
        )
    assert type(without_result) is ReplayResult
    assert type(with_result) is ReplayResult
    without_composition = without_compiled.checked_history_composition
    with_composition = with_compiled.checked_history_composition
    assert type(without_composition) is TimelineCheckedHistoryComposition
    assert type(with_composition) is TimelineCheckedHistoryComposition
    without_retained = without_composition.retained_unresolved_influence_account
    with_retained = with_composition.retained_unresolved_influence_account
    assert without_retained is not None
    assert with_retained is not None
    assert without_composition.waves == ()
    assert with_composition.waves == ()
    assert without_retained.influence_count >= 1
    assert with_retained.influence_count == without_retained.influence_count
    parent_input = with_composition.parent_receiving_input
    assert parent_input is not None
    witness = next(
        terminal
        for terminal in parent_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert witness.source_formula_request_present is True
    assert type(witness) is TimelineParentUnresolvedProcessTerminal
    assert witness.checked_wave_evidence is None
    assert witness.process_evidence_present is False


@pytest.mark.parametrize("message", (
    "parent checked composition has zero original checked waves",
    "parent checked composition lost an original source relation",
))
def test_parent_composition_fault_never_selects_ordinary_compilation(
    message: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A construction fault on an actual checked source cannot mint ordinary routing."""
    from lawvm.finland import replay_products as product_owner

    error = ValueError(message)
    construction_calls: list[bool] = []
    real_compile = timeline_module.compile_timelines_ex

    def broken_composition(*_args: object, **_kwargs: object) -> object:
        construction_calls.append(True)
        raise error

    def guarded_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        if construction_calls:
            raise AssertionError("composition fault reached ordinary compiler")
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(product_owner, "_build_parent_checked_history_composition", broken_composition)
    monkeypatch.setattr(timeline_module, "compile_timelines_ex", guarded_compile)
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(ValueError) as caught:
            _run_ordinary_replay(monkeypatch=monkeypatch, corpus=corpus, case=case, oracle_selector=selector)
    assert caught.value is error
    assert construction_calls == [True]


@pytest.mark.parametrize("mutation", [
    "none", "foreign_equal_result", "omitted_result", "omitted_binding",
    "foreign_original_terminal", "stale_normalized_operation",
    "omitted_construction", "foreign_equal_construction",
])
def test_ordinary_archived_source_partition_custody_and_refusals(
    mutation: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actual ordinary replay must recheck its retained source result, not a copy."""
    from lawvm.finland import checked_transition_history_ingress_check as checker
    from lawvm.finland import replay_products as product_owner
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.checked_transition_history_ingress import FinlandParentReceivingFinding
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionAgreement

    original_adapter = checker.adapt_finland_parent_receiving_to_core_input
    real_copy = checker.check_finland_parent_neutral_original_copy
    observations: list[tuple[FinlandParentReceivingFinding, ...]] = []
    pending_stale_operation: list[AmendmentOp] = []

    def adapter(
        result: (
            checker.FinlandParentCompositionReceivingAgreement
            | checker.FinlandParentCompositionReceivingDisagreement
        ),
    ) -> checker.FiParentNeutralProjection:
        projection = original_adapter(result)
        rows = projection.source_bindings
        assert len(rows) == len(result.candidate.source_terminals)
        for original, neutral, binding in zip(
            result.candidate.source_terminals,
            projection.receiving_input.source_terminals,
            rows,
            strict=True,
        ):
            assert binding.original_terminal is original
            assert binding.neutral_terminal is neutral
            assert binding.original_parser_operation_partition_results is original.parser_operation_partition_results
            assert binding.original_source_formula_construction_accounts is original.source_formula_construction_accounts
            assert len(original.source_formula_construction_accounts) == 1
        assert rows
        first = rows[0]
        retained = first.original_parser_operation_partition_results
        assert len(retained) == 1 and type(retained[0]) is ParserOperationPartitionAgreement
        changed = first
        if mutation == "omitted_construction":
            changed = dataclasses.replace(first, original_source_formula_construction_accounts=())
        elif mutation == "foreign_equal_construction":
            construction = first.original_source_formula_construction_accounts[0]
            foreign = dataclasses.replace(construction)
            assert foreign == construction and foreign is not construction
            changed = dataclasses.replace(
                first, original_source_formula_construction_accounts=(foreign,),
            )
        elif mutation == "foreign_equal_result":
            foreign = dataclasses.replace(retained[0])
            assert foreign == retained[0] and foreign is not retained[0]
            changed = dataclasses.replace(first, original_parser_operation_partition_results=(foreign,))
        elif mutation == "omitted_result":
            changed = dataclasses.replace(first, original_parser_operation_partition_results=())
        elif mutation == "foreign_original_terminal":
            changed = dataclasses.replace(first, original_terminal=dataclasses.replace(first.original_terminal))
        elif mutation == "stale_normalized_operation":
            assert retained[0].evidence.inputs.normalization.ops
            pending_stale_operation.append(retained[0].evidence.inputs.normalization.ops[0])
        if mutation == "omitted_binding":
            proposed_rows = rows[:-1]
        elif changed is not first:
            proposed_rows = (changed, *rows[1:])
        else:
            proposed_rows = rows
        return dataclasses.replace(projection, source_bindings=proposed_rows)

    def copy_check(**kwargs: Any) -> tuple[FinlandParentReceivingFinding, ...]:
        operation = pending_stale_operation[0] if pending_stale_operation else None
        original_id = operation.op_id if operation is not None else None
        if operation is not None:
            operation.op_id = f"{original_id}:stale-custody"
        try:
            findings = real_copy(**kwargs)
        finally:
            if operation is not None and original_id is not None:
                operation.op_id = original_id
        observations.append(findings)
        return findings

    monkeypatch.setattr(checker, "adapt_finland_parent_receiving_to_core_input", adapter)
    monkeypatch.setattr(checker, "check_finland_parent_neutral_original_copy", copy_check)
    if mutation != "none":
        def forbid_downstream(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("source copy refusal reached parent composition")
        monkeypatch.setattr(product_owner, "_build_parent_checked_history_composition", forbid_downstream)
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        if mutation == "none":
            _run_ordinary_replay(monkeypatch=monkeypatch, corpus=corpus, case=case, oracle_selector=selector)
        else:
            with pytest.raises(replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal):
                _run_ordinary_replay(monkeypatch=monkeypatch, corpus=corpus, case=case, oracle_selector=selector)
    assert len(observations) == 1
    if mutation == "none":
        assert observations[0] == ()
    else:
        assert any(finding.path.startswith("neutral_original_copy.source_bindings") for finding in observations[0])


def test_fi_parent_zero_wave_composition_activates_v11_retained_influence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FI builder activates v11 retained-influence without inventing checked waves."""

    from lawvm.core.timeline_occurrence import (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA,
    )
    from lawvm.core.ir import LegalOperation
    from lawvm.core.timeline_results import (
        TimelineHistoryInputSourceTerminalKind,
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineParentCompositionReceivingInput,
        TimelineParentUnresolvedProcessTerminal,
        timeline_checked_history_composition_output_projection,
    )
    from lawvm.core import timeline_results as timeline_results_module
    from lawvm.core.provenance import MigrationEvent
    from lawvm.core.temporal import TemporalEvent
    from lawvm.finland import replay_products as product_owner
    from tests.test_timeline_history_input_account import (
        _PROFILE,
        _compilation_roots,
        _unresolved,
    )

    if not _farchive_available():
        pytest.skip(
            "data/finlex.farchive not present; skipping ordinary cutover qualification"
        )

    captured: dict[str, object] = {}
    real_builder = product_owner._build_parent_checked_history_composition

    def observing_builder(
        *,
        parent_input: TimelineParentCompositionReceivingInput,
        base: IRStatute,
        operations: tuple[LegalOperation, ...],
        temporal_events: tuple[TemporalEvent, ...],
        migrations: tuple[MigrationEvent, ...],
        base_enacted_date: str,
    ) -> object:
        captured.clear()
        captured.update(
            {
                "parent_input": parent_input,
                "base": base,
                "operations": operations,
                "temporal_events": temporal_events,
                "migrations": migrations,
                "base_enacted_date": base_enacted_date,
            }
        )
        return real_builder(
            parent_input=parent_input,
            base=base,
            operations=operations,
            temporal_events=temporal_events,
            migrations=migrations,
            base_enacted_date=base_enacted_date,
        )

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    monkeypatch.setattr(
        product_owner,
        "_build_parent_checked_history_composition",
        observing_builder,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        _run_ordinary_replay(
            monkeypatch=monkeypatch,
            corpus=corpus,
            case=case,
            oracle_selector=selector,
        )

    assert captured, "ordinary replay did not reach parent checked composition"
    parent_input = cast(
        TimelineParentCompositionReceivingInput,
        captured["parent_input"],
    )
    compile_base = cast(IRStatute, captured["base"])
    compile_base_enacted_date = cast(str, captured["base_enacted_date"])
    terminal = _unresolved(
        TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED,
        tag="fi-zw-activation",
        overrides={
            "profile_id": _PROFILE,
            "affected_work_id": case.parent_id,
            "affecting_work_id": case.source_work_id,
        },
    )
    provenance = _compilation_roots(
        terminal=terminal,
        affecting_work_id=case.source_work_id,
        affected_work_id=case.parent_id,
    )
    retained = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=case.source_work_id,
        affected_work_id=case.parent_id,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            timeline_results_module._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    assert retained.influence_count >= 1

    # Single-source influence-only population: attached Core receiving admits
    # one UNRESOLVED terminal with retained history custody and no execution rails.
    witness_terminals = tuple(
        terminal
        for terminal in parent_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert len(witness_terminals) == 1
    witness_terminal = witness_terminals[0]
    witness_slots = tuple(
        slot
        for slot in parent_input.expected_population.source_slots
        if slot.source_work_id == case.source_work_id
    )
    assert len(witness_slots) == 1
    sole_slot = dataclasses.replace(
        witness_slots[0],
        order_index=0,
        checked_source_formula_requested=False,
    )
    sole_terminal = replace_parent_process_terminal(
        witness_terminal,
        order_index=0,
        terminal_kind=TimelineParentUnresolvedProcessTerminal,
        source_formula_request_present=False,
        expected_source_wave=None,
        checked_wave_evidence=None,
        operations=(),
        write_receipts=(),
        temporal_events=(),
        migration_events=(),
        mutation_events=(),
        write_audits=(),
        attempted_write_receipts=(),
        attempted_temporal_events=(),
        attempted_migration_events=(),
        attempted_mutation_events=(),
        attempted_write_audits=(),
        process_evidence_present=False,
        process_initial_state=None,
        process_before_apply_state=None,
        process_before_apply_revision=None,
        process_attempted_state=None,
        process_attempted_revision=None,
        process_returned_state=None,
        process_returned_revision=None,
        execution_evidence=None,
        returned_state=parent_input.expected_population.initial_state,
        returned_revision=parent_input.expected_population.initial_revision,
        input_state=parent_input.expected_population.initial_state,
        input_revision=parent_input.expected_population.initial_revision,
        unresolved_detail="zero-wave retained influence activation fixture",
        source_compilation_history_account=retained,
    )
    assert sole_terminal.source_compilation_history_account is retained
    # Influence-only zero-wave has no ordinary mutation span: align finalization
    # to the retained initial body and compile without inventing ordinary ops.
    # Clear prepared temporal/migration occurrence rows so the sole interval stays
    # occurrence-empty and matches the empty compiler footing.
    initial_state = parent_input.expected_population.initial_state
    initial_revision = parent_input.expected_population.initial_revision
    relation = parent_input.prepared_input_relation
    assert relation is not None
    zero_wave_relation = dataclasses.replace(
        relation,
        source_operations=(),
        operations_before_preparation=(),
        prepared_operations=(),
        operation_occurrences=(),
        temporal_events_before_preparation=(),
        prepared_temporal_events=(),
        temporal_event_occurrences=(),
        migrations_before_preparation=(),
        prepared_migrations=(),
        migration_occurrences=(),
    )
    zero_wave_population = dataclasses.replace(
        parent_input.expected_population,
        source_slots=(sole_slot,),
    )
    zero_wave_input = dataclasses.replace(
        parent_input,
        expected_population=zero_wave_population,
        source_terminals=(sole_terminal,),
        prepared_input_relation=zero_wave_relation,
        pre_process_state=initial_state,
        pre_process_revision=initial_revision,
        finalization=dataclasses.replace(
            parent_input.finalization,
            before_state=initial_state,
            before_revision=initial_revision,
            returned_state=initial_state,
            returned_revision=initial_revision + 1,
            installed_state=initial_state,
            installed_revision=initial_revision + 1,
            raw_parent_return=initial_state,
            raw_parent_return_revision=initial_revision + 1,
            operations_before=(),
            operations_after=(),
            temporal_events_before=(),
            temporal_events_after=(),
            migration_events_before=(),
            migration_events_after=(),
            write_receipts_before=(),
            write_receipts_after=(),
        ),
    )
    composition, expected = real_builder(
        parent_input=zero_wave_input,
        base=compile_base,
        operations=(),
        temporal_events=(),
        migrations=(),
        base_enacted_date=compile_base_enacted_date,
    )
    assert composition.waves == ()
    assert expected.waves == ()
    assert composition.retained_unresolved_influence_account is retained
    assert expected.retained_unresolved_influence_account is retained
    assert composition.parent_receiving_input is zero_wave_input
    assert len(composition.ordinary_intervals) == 1
    projection = timeline_checked_history_composition_output_projection(
        composition,
        expected_population=expected,
    )
    assert projection["waves"] == []
    assert "retained_unresolved_influence" in projection

    # Attached custody: Core receiving must admit influence-only UNRESOLVED
    # terminals and freeze v11 with the separate exact parent receiving subject.
    compiled = timeline_module.compile_timelines_ex(
        compile_base,
        [],
        temporal_events=(),
        migration_events=(),
        base_enacted_date=compile_base_enacted_date,
        label_norm=fi_label_norm,
        parent_composition_receiving_input=zero_wave_input,
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    product = compiled.frozen_output_product
    assert product is not None
    assert (
        product.root_inventory.output_account.schema
        == TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    )
    assert (
        product.root_inventory.output_account.profile
        == TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement


def test_2021_613_uncovered_section_members_close_through_child_snapshot_expansion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2025/576's 12 members and 4 derivative child snapshots close the parent."""

    from lawvm.core.timeline_results import (
        ExactSectionChildSnapshotCorrespondence,
        ExactSparseTargetCompleteSubsectionCorrespondence,
        ExactSubsectionPayloadCorrespondence,
    )
    from lawvm.finland import checked_transition_history_ingress_check as ingress_check

    if not _farchive_available():
        pytest.skip(
            "data/finlex.farchive not present; skipping ordinary cutover qualification"
        )
    captured: dict[str, Any] = {}
    real_adapt = ingress_check.adapt_finland_parent_receiving_to_core_input

    def capture_fi_disagreement(disagreement: Any) -> Any:
        captured["disagreement"] = disagreement
        neutral = real_adapt(disagreement)
        captured["neutral"] = neutral
        return neutral

    monkeypatch.setattr(
        ingress_check,
        "adapt_finland_parent_receiving_to_core_input",
        capture_fi_disagreement,
    )
    result = replay_entrypoint_module.replay_xml(
        request=ReplayXmlRequest(parent_id="2021/613", quiet=True)
    )
    assert type(result) is ReplayResult
    candidate = captured["disagreement"].candidate
    assert tuple(
        terminal.source_work_id for terminal in candidate.source_terminals
    ) == ("2022/352", "2024/470", "2025/576", "2025/1425")

    subsection_terminal = candidate.source_terminals[0]
    subsection_process = subsection_terminal.process_evidence
    assert subsection_process is not None
    assert len(subsection_process.applied_members) == 2
    assert len(subsection_process.member_emission_captures) == 2
    for capture in subsection_process.member_emission_captures:
        assert any(
            capture.applied_member is member
            for member in subsection_process.applied_members
        )
        correspondence = (
            ingress_check._finland_parent_member_emission_correspondence_from_capture(
                capture
            )
        )
        assert type(correspondence) is ExactSparseTargetCompleteSubsectionCorrespondence

    repeal_terminal = candidate.source_terminals[1]
    repeal_process = repeal_terminal.process_evidence
    assert repeal_process is not None
    assert len(repeal_process.applied_members) == 4
    assert len(repeal_process.member_emission_captures) == 4
    assert all(
        ingress_check._finland_parent_original_member_emission_profile_supported_either(
            member.rop
        )
        for member in repeal_process.applied_members
    )

    snapshot_terminal = candidate.source_terminals[2]
    snapshot_process = snapshot_terminal.process_evidence
    assert snapshot_process is not None
    assert len(snapshot_process.applied_members) == 12
    assert len(snapshot_process.member_emission_captures) == 12
    assert all(
        any(
            capture.applied_member is member
            for capture in snapshot_process.member_emission_captures
        )
        for member in snapshot_process.applied_members
    )
    assert all(
        ingress_check._finland_parent_original_member_emission_profile_supported_either(
            member.rop
        )
        for member in snapshot_process.applied_members
    )
    assert {
        capture.normalized_operation.op_id
        for capture in snapshot_process.member_emission_captures
        if capture.normalized_operation.op_id.startswith("uncovered_replace_")
    } == {"uncovered_replace_14", "uncovered_replace_15"}

    neutral_execution = (
        captured["neutral"].receiving_input.source_terminals[2].execution_evidence
    )
    assert len(neutral_execution.resolved_source_operations) == 12
    assert len(neutral_execution.applied_members) == 12
    assert len(neutral_execution.coalescence_input_operations) == 16
    assert len(neutral_execution.emitted_operations) == 16
    assert len(neutral_execution.member_emission_relations) == 12
    assert neutral_execution.unresolved_member_emission_population is None
    assert all(
        operation is member.source_operation
        for operation, member in zip(
            neutral_execution.resolved_source_operations,
            neutral_execution.applied_members,
            strict=True,
        )
    )
    child_snapshots = {
        relation.emitted_operation.op_id: relation.derivative_child_snapshots
        for relation in neutral_execution.member_emission_relations
        if relation.derivative_child_snapshots
    }
    assert {
        parent: tuple(
            derivative.emitted_operation.op_id for derivative in derivatives
        )
        for parent, derivatives in child_snapshots.items()
    } == {
        "snapshot_section_14": (
            "snapshot_subsection_1_from_section_14",
            "snapshot_subsection_2_from_section_14",
            "snapshot_subsection_3_from_section_14",
        ),
        "snapshot_section_15": ("snapshot_subsection_1_from_section_15",),
    }
    assert all(
        type(derivative.correspondence)
        is ExactSectionChildSnapshotCorrespondence
        and derivative.emitted_operation.scope_confidence is None
        and derivative.emitted_operation.target_version_dependency is None
        for derivatives in child_snapshots.values()
        for derivative in derivatives
    )

    recovery_execution = (
        captured["neutral"].receiving_input.source_terminals[3].execution_evidence
    )
    assert len(recovery_execution.member_emission_relations) == 4
    assert {
        relation.payload_correspondence.emitted_witness_rule_id
        for relation in recovery_execution.member_emission_relations
        if type(relation.payload_correspondence)
        is ExactSubsectionPayloadCorrespondence
        and relation.payload_correspondence.emitted_witness_rule_id is not None
    } == {
        "subsection_replace_omission_merge_fallback",
        "subsection_replace_standalone_tail_append",
    }


def test_ordinary_influence_only_retains_attempted_process_custody_or_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Influence-only clearing must not erase attempted mutation / rollback rails."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.apply_events import ApplyMutationEvent
    from lawvm.finland.apply_loop_state import AmendmentTransactionRollback
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled ordinary source-anchor refusal",
            ),
        )

    def inject_attempted_process(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        if result.composition_process_evidence:
            process_evidence = result.composition_process_evidence[0]
        else:
            process_evidence = _empty_zero_output_process_evidence(
                state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=result.output.ir
                ),
                revision=result.output.revision,
                amendment_id=case.source_work_id,
            )
        event = ApplyMutationEvent(
            op_id="adversarial_attempt",
            source_statute=case.source_work_id,
            action="replace",
            helper="adversarial_original_process_attempt",
            outcome="applied",
            resolved_target_path=(("section", "3"),),
        )
        changed = dataclasses.replace(
            process_evidence,
            attempted_mutation_events=(event,),
            rollback=AmendmentTransactionRollback(
                mutation_events=(event,),
                write_audits=(),
                write_receipts=(),
                migration_events=(),
                temporal_events=(),
            ),
        )
        object.__setattr__(result, "composition_process_evidence", (changed,))
        injected.append(changed)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_attempted_process,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained_attempt = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained_attempt.process_evidence is not None
    assert retained_attempt.process_evidence.rollback is not None
    assert retained_attempt.process_evidence.attempted_mutation_events
    core_attempt = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_attempt.process_evidence_present is True
    assert core_attempt.rollback_present is True
    assert core_attempt.attempted_mutation_events
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_multi_row_process_evidence_cardinality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi-row process evidence must not clear into influence-only absence."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.apply_events import ApplyMutationEvent
    from lawvm.finland.apply_loop_state import AmendmentTransactionRollback
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled multi-row process-evidence cardinality probe",
            ),
        )

    def inject_multi_row_process_evidence(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        event = ApplyMutationEvent(
            op_id="adversarial_multi_row_attempt",
            source_statute=case.source_work_id,
            action="replace",
            helper="adversarial_multi_row_process_attempt",
            outcome="applied",
            resolved_target_path=(("section", "3"),),
        )
        attempted = dataclasses.replace(
            empty,
            attempted_mutation_events=(event,),
            rollback=AmendmentTransactionRollback(
                mutation_events=(event,),
                write_audits=(),
                write_receipts=(),
                migration_events=(),
                temporal_events=(),
            ),
        )
        object.__setattr__(
            result,
            "composition_process_evidence",
            (empty, attempted),
        )
        injected.extend((empty, attempted))
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_multi_row_process_evidence,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 2
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.rollback is not None
    assert retained.process_evidence.attempted_mutation_events
    core_terminal = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_terminal.process_evidence_present is True
    assert core_terminal.rollback_present is True
    assert core_terminal.attempted_mutation_events
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_attempted_revision_without_event_rails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty event rails must not erase attempted revision before influence-only clear."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled attempted-revision-without-rails probe",
            ),
        )

    def inject_attempted_revision(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        state = ImmutableIRStateSnapshot(exclusively_owned_root=result.output.ir)
        empty = _empty_zero_output_process_evidence(
            state=state,
            revision=0,
            amendment_id=case.source_work_id,
        )
        # before=0, attempted=1, returned=0 with empty event / rollback rails.
        changed = dataclasses.replace(
            empty,
            before_apply_revision=0,
            attempted_revision=1,
            returned_revision=0,
        )
        object.__setattr__(result, "composition_process_evidence", (changed,))
        injected.append(changed)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_attempted_revision,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.attempted_revision == 1
    assert retained.process_evidence.before_apply_revision == 0
    assert retained.process_evidence.returned_revision == 0
    assert retained.process_evidence.rollback is None
    assert not retained.process_evidence.attempted_mutation_events
    core_terminal = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_terminal.process_evidence_present is True
    assert core_terminal.process_attempted_revision == 1
    assert core_terminal.process_before_apply_revision == 0
    assert core_terminal.process_returned_revision == 0
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_multi_expected_checked_cardinality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi expected/checked rows must not clear as admissible absence."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_singleton_witness,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    witness = _build_parent_singleton_witness()
    checked_terminal = next(
        terminal
        for terminal in witness.finland_agreement.candidate.source_terminals
        if terminal.expected_source_wave is not None
        and terminal.checked_wave_evidence is not None
    )
    expected_row = checked_terminal.expected_source_wave
    checked_row = checked_terminal.checked_wave_evidence
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled multi expected/checked cardinality probe",
            ),
        )

    def inject_multi_expected_checked(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result,
            "expected_source_waves",
            (expected_row, expected_row),
        )
        object.__setattr__(
            result,
            "checked_transition_history_evidence",
            (checked_row, checked_row),
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.extend((expected_row, checked_row, empty))
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_multi_expected_checked,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 3
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.expected_source_wave is not None
    assert retained.checked_wave_evidence is not None
    assert retained.expected_source_wave is expected_row
    assert retained.checked_wave_evidence is checked_row
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_process_checkpoints_not_joined_to_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Peer-consistent process checkpoints must join actual parent witnesses."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[FinlandCompositionProcessEvidence] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled process-checkpoint parent-join probe",
            ),
        )

    def inject_peer_consistent_wrong_parent_revision(
        call: ResolvedProcessAmendmentCall, **kwargs: Any
    ) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        state = ImmutableIRStateSnapshot(exclusively_owned_root=result.output.ir)
        parent_revision = result.output.revision
        empty = _empty_zero_output_process_evidence(
            state=state,
            revision=parent_revision + 1,
            amendment_id=case.source_work_id,
        )
        # Peer-consistent before/attempted/returned above the actual parent.
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(empty)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_peer_consistent_wrong_parent_revision,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert (
        retained.process_evidence.before_apply_revision
        == retained.process_evidence.attempted_revision
        == retained.process_evidence.returned_revision
    )
    assert retained.process_evidence.before_apply_revision == injected[0].before_apply_revision
    assert retained.input_revision != retained.process_evidence.before_apply_revision
    core_terminal = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_terminal.process_evidence_present is True
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_tampered_process_snapshot_commitment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tampered process snapshot_root must not clear as influence-only."""

    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        IRStateSnapshotError,
        ImmutableIRStateSnapshot as Snapshot,
    )
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []
    tampered_root = "sha256:" + ("ab" * 32)

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled tampered snapshot_root probe",
            ),
        )

    def inject_tampered_initial_snapshot_root(
        call: ResolvedProcessAmendmentCall, **kwargs: Any
    ) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        state = ImmutableIRStateSnapshot(exclusively_owned_root=result.output.ir)
        empty = _empty_zero_output_process_evidence(
            state=state,
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        # Coordinated marker tamper keeps to_ir_node on the fast path while
        # making a fresh reconstruct disagree with the stored commitment.
        object.__setattr__(empty.initial_state, "snapshot_root", tampered_root)
        object.__setattr__(
            empty.initial_state, "_validated_snapshot_root", tampered_root
        )
        rebuilt = Snapshot(exclusively_owned_root=empty.initial_state.to_ir_node())
        assert rebuilt.snapshot_root != empty.initial_state.snapshot_root
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(empty)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_tampered_initial_snapshot_root,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.initial_state.snapshot_root == tampered_root
    with pytest.raises(IRStateSnapshotError):
        # Direct single-field tamper (without marker sync) still raises.
        broken = ImmutableIRStateSnapshot(
            exclusively_owned_root=retained.input_state.to_ir_node()
        )
        object.__setattr__(broken, "snapshot_root", tampered_root)
        broken.to_ir_node()
    core_terminal = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_terminal.process_evidence_present is True
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_nonempty_non_event_process_populations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nonempty emission/member/candidate populations must not clear."""

    from lawvm.core.ir import (
        IRNode,
        IRNodeKind,
        LegalAddress,
        LegalOperation,
        OperationSource,
        StructuralAction,
    )
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.replay_history_emission import FiUnjoinedEmissionPopulationResidual
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    emitted = LegalOperation(
        op_id="adversarial_non_event_emission",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="adversarial"),
        source=OperationSource(statute_id=case.source_work_id),
    )
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled nonempty non-event process population probe",
            ),
        )

    def inject_nonempty_emitted_population(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        # Empty event rails, but a nonempty emitted-operation population.
        changed = dataclasses.replace(
            empty,
            emitted_operations=(emitted,),
            unjoined_emission_population=FiUnjoinedEmissionPopulationResidual(
                applied_members=(),
                emitted_operations=(emitted,),
            ),
        )
        object.__setattr__(result, "composition_process_evidence", (changed,))
        injected.append(changed)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_nonempty_emitted_population,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.emitted_operations == (emitted,)
    assert not retained.process_evidence.attempted_mutation_events
    assert retained.process_evidence.rollback is None
    core_terminal = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert core_terminal.process_evidence_present is True
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_duplicate_parser_partition_cardinality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Duplicate parser-partition rows must not clear as influence-only absence."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled duplicate parser-partition cardinality probe",
            ),
        )

    def inject_duplicate_parser_partition(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        rows = result.parser_operation_partition_results
        assert len(rows) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result,
            "parser_operation_partition_results",
            (rows[0], rows[0]),
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.extend((rows[0], empty))
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_duplicate_parser_partition,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 2
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert len(retained.parser_operation_partition_results) == 2
    assert retained.process_evidence is not None
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_omitted_parent_selection_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Omitted parent selection slot must not clear as influence-only absence."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled omitted parent-selection-slot probe",
            ),
        )

    def inject_omitted_parent_slot(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        assert len(result.parent_source_slots) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(result, "parent_source_slots", ())
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(empty)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_omitted_parent_slot,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.original_process_result is not None
    assert retained.original_process_result.parent_source_slots == ()
    assert retained.process_evidence is not None
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_duplicate_source_construction_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Duplicate source construction accounts must not clear as influence-only."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled duplicate source-construction account probe",
            ),
        )

    def inject_duplicate_construction(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        accounts = result.source_formula_construction_accounts
        if accounts:
            duplicated = (accounts[0], accounts[0])
        else:
            account = build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="adversarial duplicate construction account",
            )
            duplicated = (account, account)
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result,
            "source_formula_construction_accounts",
            duplicated,
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.extend(duplicated)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_duplicate_construction,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 2
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert len(retained.source_formula_construction_accounts) == 2
    assert retained.process_evidence is not None
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_candidate_admission_count_identity_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Candidate admission count/identity drift must not clear as benign empty."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled candidate-admission count/identity probe",
            ),
        )

    def inject_admission_count_identity_drift(
        call: ResolvedProcessAmendmentCall, **kwargs: Any
    ) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        # Empty item arrays with drifted count and identity op_ids — rebuild
        # via admit_final_timeline_candidates(()) disagrees.
        object.__setattr__(empty.candidate_admission, "input_count", 1)
        object.__setattr__(
            empty.candidate_admission.identity_account,
            "op_ids",
            ("adversarial_identity",),
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(empty)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_admission_count_identity_drift,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.candidate_admission.input_count == 1
    assert retained.process_evidence.candidate_admission.identity_account.op_ids == (
        "adversarial_identity",
    )
    assert not retained.process_evidence.candidate_admission.input_items
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_tampered_process_snapshot_node_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Coordinated snapshot node_count tampering must not clear as influence-only."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []
    tampered_count = -1

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled tampered snapshot node_count probe",
            ),
        )

    def inject_tampered_node_count(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        nonlocal tampered_count
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        state = ImmutableIRStateSnapshot(exclusively_owned_root=result.output.ir)
        empty = _empty_zero_output_process_evidence(
            state=state,
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        # Coordinated count/marker tamper keeps to_ir_node on the fast path
        # while disagreeing with a fresh reconstruct's node_count.
        tampered_count = empty.initial_state.node_count + 1
        object.__setattr__(empty.initial_state, "node_count", tampered_count)
        object.__setattr__(
            empty.initial_state, "_validated_node_count", tampered_count
        )
        rebuilt = ImmutableIRStateSnapshot(
            exclusively_owned_root=empty.initial_state.to_ir_node()
        )
        assert rebuilt.snapshot_root == empty.initial_state.snapshot_root
        assert rebuilt.node_count != empty.initial_state.node_count
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(empty)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_tampered_node_count,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.process_evidence.initial_state.node_count == tampered_count
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_absent_evidence_duplicate_parser_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absent process evidence must not make failed partition admission nonblocking."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled absent-evidence duplicate parser-partition probe",
            ),
        )

    def inject_absent_duplicate_parser_partition(
        call: ResolvedProcessAmendmentCall, **kwargs: Any
    ) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        rows = result.parser_operation_partition_results
        assert len(rows) == 1
        object.__setattr__(
            result,
            "parser_operation_partition_results",
            (rows[0], rows[0]),
        )
        object.__setattr__(result, "composition_process_evidence", ())
        injected.extend((rows[0], rows[0]))
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_absent_duplicate_parser_partition,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 2
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is None
    assert len(retained.parser_operation_partition_results) == 2
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_absent_evidence_omitted_selection_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absent process evidence must not admit an omitted parent selection slot."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled absent-evidence omitted selection-slot probe",
            ),
        )

    def inject_absent_omitted_slot(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        assert len(result.parent_source_slots) == 1
        object.__setattr__(result, "parent_source_slots", ())
        object.__setattr__(result, "composition_process_evidence", ())
        injected.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_absent_omitted_slot,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is None
    assert retained.original_process_result is not None
    assert retained.original_process_result.parent_source_slots == ()
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_absent_evidence_duplicate_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absent process evidence must not admit duplicate construction accounts."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: list[object] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled absent-evidence duplicate construction probe",
            ),
        )

    def inject_absent_duplicate_construction(
        call: ResolvedProcessAmendmentCall, **kwargs: Any
    ) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        accounts = result.source_formula_construction_accounts
        if accounts:
            duplicated = (accounts[0], accounts[0])
        else:
            account = build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="adversarial duplicate construction account",
            )
            duplicated = (account, account)
        object.__setattr__(
            result,
            "source_formula_construction_accounts",
            duplicated,
        )
        object.__setattr__(result, "composition_process_evidence", ())
        injected.extend(duplicated)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_absent_duplicate_construction,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert len(injected) == 2
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is None
    assert len(retained.source_formula_construction_accounts) == 2
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_foreign_source_parser_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A genuine foreign-source partition must not clear as this source's absence."""

    from _pytest.monkeypatch import MonkeyPatch

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    foreign_case = _ORDINARY_WITNESS_CASES[1]
    selector = _require_archived_oracle_selector(case)
    foreign_selector = _require_archived_oracle_selector(foreign_case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )

    foreign_partition: list[ParserOperationPartitionResult] = []

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled foreign-source parser-partition probe",
            ),
        )

    def capture_foreign_partition(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) == foreign_case.source_work_id:
            rows = result.parser_operation_partition_results
            assert len(rows) == 1
            foreign_partition.clear()
            foreign_partition.append(_predecessor_partition_row(rows[0]))
        return result

    capture_mp = MonkeyPatch()
    try:
        capture_mp.setattr(
            process_pipeline_module,
            "_route_checked_subject_member_effect_compile_inputs",
            refuse_source_anchor,
        )
        capture_mp.setattr(
            process_pipeline_module,
            "process_muutoslaki_resolved",
            capture_foreign_partition,
        )
        with _cache_only_corpus(capture_mp, pinned_case=foreign_case) as corpus:
            _run_ordinary_replay(
                monkeypatch=capture_mp,
                corpus=corpus,
                case=foreign_case,
                oracle_selector=foreign_selector,
            )
    finally:
        capture_mp.undo()
    assert foreign_partition
    foreign = foreign_partition[0]
    assert type(foreign) is ParserOperationPartitionAgreement
    assert foreign.evidence.inputs.affecting_work_id == foreign_case.source_work_id

    injected: list[object] = []

    def inject_foreign_partition(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        assert len(result.source_compilation_history_accounts) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        # Keep construction cardinality aligned with the foreign selected set so
        # only the source/work join can discriminate the attack.
        selected_n = len(foreign.selected_operations)
        if selected_n:
            accounts = result.source_formula_construction_accounts
            if len(accounts) != 1:
                pad = build_finland_source_formula_occurrence_terminal_account(
                    disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                    detail="cardinality pad for foreign partition attack",
                )
                object.__setattr__(
                    result,
                    "source_formula_construction_accounts",
                    (pad,),
                )
        else:
            object.__setattr__(result, "source_formula_construction_accounts", ())
        object.__setattr__(result, "parser_operation_partition_results", (foreign,))
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected.append(foreign)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_foreign_partition,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert len(retained.parser_operation_partition_results) == 1
    assert (
        _predecessor_partition_row(retained.parser_operation_partition_results[0]).evidence.inputs.affecting_work_id
        == foreign_case.source_work_id
    )
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_construction_provenance_root_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Construction evidence root must join retained history upstream negatives."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled construction provenance-root drift probe",
            ),
        )

    def inject_construction_root_drift(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        amendment_id = getattr(call, "amendment_id", None)
        if amendment_id != case.source_work_id:
            return result
        accounts = result.source_formula_construction_accounts
        hist = result.source_compilation_history_accounts
        assert len(accounts) == 1
        assert len(hist) == 1
        old_root = accounts[0].evidence_root
        provenance = hist[0].source_compilation_provenance
        assert provenance is not None
        upstream_roots = tuple(
            row.disposition.upstream_negative_root
            for row in provenance.unit_rows
            if hasattr(row.disposition, "upstream_negative_root")
        )
        assert old_root in upstream_roots
        replacement = build_finland_source_formula_occurrence_terminal_account(
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
            detail="adversarial construction account with drifted evidence root",
        )
        assert replacement.evidence_root != old_root
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result,
            "source_formula_construction_accounts",
            (replacement,),
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["old_root"] = old_root
        injected["new_root"] = replacement.evidence_root
        injected["upstream_roots"] = upstream_roots
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_construction_root_drift,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert len(retained.source_formula_construction_accounts) == 1
    assert (
        retained.source_formula_construction_accounts[0].evidence_root
        == injected["new_root"]
    )
    history = retained.source_compilation_history_account
    assert history is not None
    assert history.source_compilation_provenance is not None
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_forged_acquired_revision_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provenance acquired-revision root must join retained raw source bytes."""

    from lawvm.core.timeline_results import TimelineSourceCompilationProvenanceRoots
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    forged_root = "sha256:" + ("f" * 64)
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled forged acquired-revision provenance probe",
            ),
        )

    def _rebuild_account_with_forged_acquired(
        account: TimelineCheckedTransitionHistoryInputAccount,
    ) -> TimelineCheckedTransitionHistoryInputAccount:
        provenance = account.source_compilation_provenance
        assert provenance is not None
        forged = TimelineSourceCompilationProvenanceRoots(
            affecting_work_id=provenance.affecting_work_id,
            affected_work_id=provenance.affected_work_id,
            acquired_revision_root=forged_root,
            denominator_account_root=provenance.denominator_account_root,
            receiving_relation_root=provenance.receiving_relation_root,
            eligibility_account_root=provenance.eligibility_account_root,
            unit_rows=provenance.unit_rows,
            expression_overflow=provenance.expression_overflow,
            residual_overflow=provenance.residual_overflow,
            action_overflow=provenance.action_overflow,
        )
        return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id=account.profile_id,
            affecting_work_id=account.affecting_work_id,
            affected_work_id=account.affected_work_id,
            member_terminals=account.member_terminals,
            account_residual_terminals=account.account_residual_terminals,
            source_account_roots=account.source_account_roots,
            source_compilation_provenance=forged,
            schema=account.schema,
        )

    def inject_forged_acquired_revision(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        hist = result.source_compilation_history_accounts
        parts = result.parser_operation_partition_results
        assert len(hist) == 1
        assert len(parts) == 1
        raw_bytes = _predecessor_partition_row(parts[0]).evidence.inputs.raw_source_bytes
        live_hash = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
        old = hist[0].source_compilation_provenance
        assert old is not None
        assert old.acquired_revision_root == live_hash
        forged_account = _rebuild_account_with_forged_acquired(hist[0])
        forged_prov = forged_account.source_compilation_provenance
        assert forged_prov is not None
        assert forged_prov.acquired_revision_root == forged_root
        assert forged_prov.acquired_revision_root != live_hash
        # CompletenessHistory still agrees on the rebuilt forged account.
        assert type(check_timeline_complete_history_input_account(forged_account)) is (
            TimelineCompleteHistoryInputAgreement
        )
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result, "source_compilation_history_accounts", (forged_account,)
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["live_hash"] = live_hash
        injected["forged"] = forged_root
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_forged_acquired_revision,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    history = retained.source_compilation_history_account
    assert history is not None
    provenance = history.source_compilation_provenance
    assert provenance is not None
    assert provenance.acquired_revision_root == forged_root
    assert provenance.acquired_revision_root != injected["live_hash"]
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_retained_selected_ops_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retained selected_operations must match fresh ordered partition outputs."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled retained selected-ops cleared probe",
            ),
        )

    def inject_cleared_selected_operations(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        rows = result.parser_operation_partition_results
        assert len(rows) == 1
        retained = rows[0]
        assert type(retained) is ParserOperationPartitionAgreement
        before = len(retained.selected_operations)
        assert before >= 1
        object.__setattr__(retained, "selected_operations", ())
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["before"] = before
        injected["after"] = len(retained.selected_operations)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_cleared_selected_operations,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected["before"] and injected["after"] == 0
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert len(retained.parser_operation_partition_results) == 1
    cleared = retained.parser_operation_partition_results[0]
    assert type(cleared) is ParserOperationPartitionAgreement
    assert cleared.selected_operations == ()
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_construction_body_root_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stored construction evidence_root must recompute from the live body."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled construction body root-mismatch probe",
            ),
        )

    def inject_tampered_construction_body(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        accounts = result.source_formula_construction_accounts
        assert len(accounts) == 1
        construction = accounts[0]
        stored_root = construction.evidence_root
        object.__setattr__(
            construction,
            "disposition",
            FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED,
        )
        object.__setattr__(construction, "detail", "SOURCE_WITNESS_TAMPERED")
        recomputed = construction.recompute_evidence_root()
        assert construction.evidence_root == stored_root
        assert recomputed != stored_root
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["stored"] = stored_root
        injected["recomputed"] = recomputed
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_tampered_construction_body,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert len(retained.source_formula_construction_accounts) == 1
    construction = retained.source_formula_construction_accounts[0]
    assert construction.evidence_root == injected["stored"]
    assert construction.recompute_evidence_root() == injected["recomputed"]
    assert construction.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED
    )
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_empty_custody_partition_omission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty partition+sink+construction cannot admit influence-only clear."""

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled empty-custody partition omission probe",
            ),
        )

    def inject_empty_custody_omission(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        assert len(result.parser_operation_partition_results) == 1
        assert len(result.source_formula_construction_accounts) == 1
        assert len(result.source_compilation_history_accounts) == 1
        sink = getattr(call, "parser_operation_partition_results_out", None)
        assert type(sink) is list
        assert len(sink) == 1
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(result, "parser_operation_partition_results", ())
        object.__setattr__(result, "source_formula_construction_accounts", ())
        object.__setattr__(result, "composition_process_evidence", (empty,))
        sink.clear()
        injected["partitions"] = 0
        injected["construction"] = 0
        injected["sink"] = len(sink)
        injected["history"] = len(result.source_compilation_history_accounts)
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_empty_custody_omission,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected["partitions"] == 0
    assert injected["construction"] == 0
    assert injected["sink"] == 0
    assert injected["history"] == 1
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.parser_operation_partition_results == ()
    assert retained.source_formula_construction_accounts == ()
    assert retained.source_compilation_history_account is not None
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_empty_custody_omission_plus_reroot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Omitted custody plus forged acquired-revision must still refuse clear."""

    from lawvm.core.timeline_results import TimelineSourceCompilationProvenanceRoots
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    forged_root = "sha256:" + ("f" * 64)
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled empty-custody omission+reroot probe",
            ),
        )

    def inject_omission_plus_reroot(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        hist = result.source_compilation_history_accounts
        parts = result.parser_operation_partition_results
        assert len(hist) == 1
        assert len(parts) == 1
        sink = getattr(call, "parser_operation_partition_results_out", None)
        assert type(sink) is list
        assert len(sink) == 1
        account = hist[0]
        provenance = account.source_compilation_provenance
        assert provenance is not None
        live_hash = (
            "sha256:"
            + hashlib.sha256(_predecessor_partition_row(parts[0]).evidence.inputs.raw_source_bytes).hexdigest()
        )
        assert provenance.acquired_revision_root == live_hash
        forged = TimelineSourceCompilationProvenanceRoots(
            affecting_work_id=provenance.affecting_work_id,
            affected_work_id=provenance.affected_work_id,
            acquired_revision_root=forged_root,
            denominator_account_root=provenance.denominator_account_root,
            receiving_relation_root=provenance.receiving_relation_root,
            eligibility_account_root=provenance.eligibility_account_root,
            unit_rows=provenance.unit_rows,
            expression_overflow=provenance.expression_overflow,
            residual_overflow=provenance.residual_overflow,
            action_overflow=provenance.action_overflow,
        )
        forged_account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id=account.profile_id,
            affecting_work_id=account.affecting_work_id,
            affected_work_id=account.affected_work_id,
            member_terminals=account.member_terminals,
            account_residual_terminals=account.account_residual_terminals,
            source_account_roots=account.source_account_roots,
            source_compilation_provenance=forged,
            schema=account.schema,
        )
        assert type(check_timeline_complete_history_input_account(forged_account)) is (
            TimelineCompleteHistoryInputAgreement
        )
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(result, "parser_operation_partition_results", ())
        object.__setattr__(result, "source_formula_construction_accounts", ())
        object.__setattr__(
            result, "source_compilation_history_accounts", (forged_account,)
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        sink.clear()
        injected["live"] = live_hash
        injected["forged"] = forged_root
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_omission_plus_reroot,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    assert retained.parser_operation_partition_results == ()
    history = retained.source_compilation_history_account
    assert history is not None
    provenance = history.source_compilation_provenance
    assert provenance is not None
    assert provenance.acquired_revision_root == forged_root
    assert provenance.acquired_revision_root != injected["live"]
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_inflated_provenance_unit_weight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provenance represented_unit_count must join retained eligibility units."""

    from lawvm.core.timeline_results import (
        TimelineSourceCompilationProvenanceRoots,
        TimelineSourceCompilationUnitRow,
    )
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled inflated provenance unit-weight probe",
            ),
        )

    def inject_inflated_unit_weight(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        hist = result.source_compilation_history_accounts
        assert len(hist) == 1
        assert len(result.parser_operation_partition_results) == 1
        assert len(result.source_formula_construction_accounts) == 1
        account = hist[0]
        provenance = account.source_compilation_provenance
        assert provenance is not None
        assert len(provenance.unit_rows) >= 1
        first = provenance.unit_rows[0]
        assert first.represented_unit_count == 1
        inflated = TimelineSourceCompilationUnitRow(
            source_unit_root=first.source_unit_root,
            eligibility_terminal_root=first.eligibility_terminal_root,
            represented_unit_count=99,
            disposition=first.disposition,
        )
        forged = TimelineSourceCompilationProvenanceRoots(
            affecting_work_id=provenance.affecting_work_id,
            affected_work_id=provenance.affected_work_id,
            acquired_revision_root=provenance.acquired_revision_root,
            denominator_account_root=provenance.denominator_account_root,
            receiving_relation_root=provenance.receiving_relation_root,
            eligibility_account_root=provenance.eligibility_account_root,
            unit_rows=(inflated, *provenance.unit_rows[1:]),
            expression_overflow=provenance.expression_overflow,
            residual_overflow=provenance.residual_overflow,
            action_overflow=provenance.action_overflow,
        )
        forged_account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id=account.profile_id,
            affecting_work_id=account.affecting_work_id,
            affected_work_id=account.affected_work_id,
            member_terminals=account.member_terminals,
            account_residual_terminals=account.account_residual_terminals,
            source_account_roots=account.source_account_roots,
            source_compilation_provenance=forged,
            schema=account.schema,
        )
        assert type(check_timeline_complete_history_input_account(forged_account)) is (
            TimelineCompleteHistoryInputAgreement
        )
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result, "source_compilation_history_accounts", (forged_account,)
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["old"] = first.represented_unit_count
        injected["new"] = 99
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_inflated_unit_weight,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected["old"] == 1 and injected["new"] == 99
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    history = retained.source_compilation_history_account
    assert history is not None
    provenance = history.source_compilation_provenance
    assert provenance is not None
    assert provenance.unit_rows[0].represented_unit_count == 99
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes


def test_ordinary_influence_only_refuses_forged_eligibility_terminal_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provenance eligibility_terminal_root must join retained eligibility terminals."""

    from lawvm.core.timeline_results import (
        TimelineSourceCompilationProvenanceRoots,
        TimelineSourceCompilationUnitRow,
    )
    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )
    from tests.test_fi_parent_outside_dispatch import _empty_zero_output_process_evidence

    forged_root = "sha256:" + ("f" * 64)
    case = _ORDINARY_WITNESS_CASES[0]
    selector = _require_archived_oracle_selector(case)
    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    real_process = process_pipeline_module.process_muutoslaki_resolved
    injected: dict[str, object] = {}

    def refuse_source_anchor(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        compile_inputs = real_helper(**kwargs)
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled forged eligibility-terminal provenance probe",
            ),
        )

    def inject_forged_eligibility_terminal(call: ResolvedProcessAmendmentCall, **kwargs: Any) -> FinlandProcessPhaseResult:
        result = cast(FinlandProcessPhaseResult, real_process(call, **kwargs))
        if getattr(call, "amendment_id", None) != case.source_work_id:
            return result
        hist = result.source_compilation_history_accounts
        assert len(hist) == 1
        assert len(result.parser_operation_partition_results) == 1
        assert len(result.source_formula_construction_accounts) == 1
        account = hist[0]
        provenance = account.source_compilation_provenance
        assert provenance is not None
        first = provenance.unit_rows[0]
        forged_row = TimelineSourceCompilationUnitRow(
            source_unit_root=first.source_unit_root,
            eligibility_terminal_root=forged_root,
            represented_unit_count=first.represented_unit_count,
            disposition=first.disposition,
        )
        forged = TimelineSourceCompilationProvenanceRoots(
            affecting_work_id=provenance.affecting_work_id,
            affected_work_id=provenance.affected_work_id,
            acquired_revision_root=provenance.acquired_revision_root,
            denominator_account_root=provenance.denominator_account_root,
            receiving_relation_root=provenance.receiving_relation_root,
            eligibility_account_root=provenance.eligibility_account_root,
            unit_rows=(forged_row, *provenance.unit_rows[1:]),
            expression_overflow=provenance.expression_overflow,
            residual_overflow=provenance.residual_overflow,
            action_overflow=provenance.action_overflow,
        )
        forged_account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id=account.profile_id,
            affecting_work_id=account.affecting_work_id,
            affected_work_id=account.affected_work_id,
            member_terminals=account.member_terminals,
            account_residual_terminals=account.account_residual_terminals,
            source_account_roots=account.source_account_roots,
            source_compilation_provenance=forged,
            schema=account.schema,
        )
        assert type(check_timeline_complete_history_input_account(forged_account)) is (
            TimelineCompleteHistoryInputAgreement
        )
        empty = _empty_zero_output_process_evidence(
            state=ImmutableIRStateSnapshot(
                exclusively_owned_root=result.output.ir
            ),
            revision=result.output.revision,
            amendment_id=case.source_work_id,
        )
        object.__setattr__(
            result, "source_compilation_history_accounts", (forged_account,)
        )
        object.__setattr__(result, "composition_process_evidence", (empty,))
        injected["old"] = first.eligibility_terminal_root
        injected["forged"] = forged_root
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_source_anchor,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki_resolved",
        inject_forged_eligibility_terminal,
    )
    with _cache_only_corpus(monkeypatch, pinned_case=case) as corpus:
        with pytest.raises(
            replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
        ) as caught:
            _run_ordinary_replay(
                monkeypatch=monkeypatch,
                corpus=corpus,
                case=case,
                oracle_selector=selector,
            )
    assert injected
    refusal = caught.value
    retained = next(
        terminal
        for terminal in refusal.finland_disagreement.candidate.source_terminals
        if terminal.source_work_id == case.source_work_id
    )
    assert retained.process_evidence is not None
    history = retained.source_compilation_history_account
    assert history is not None
    provenance = history.source_compilation_provenance
    assert provenance is not None
    assert provenance.unit_rows[0].eligibility_terminal_root == forged_root
    assert provenance.unit_rows[0].eligibility_terminal_root != injected["old"]
    finding_codes = {finding.code for finding in refusal.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in finding_codes
