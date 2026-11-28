"""Applicable-amendment selection for Finnish replay.

This module owns the replay-plan question "which amendment acts are in scope,
and in what order?"  It keeps oracle-version filtering, legal-PIT ordering, and
oracle-reflected source overrides out of the grafter orchestration layer.
"""

import datetime as dt
import hashlib
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple, TypedDict

import lxml.etree as etree

from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.stage_result import PartitionResult
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.corpus_store import CorpusStore
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.corrigendum import (
    AmendmentSourceCorrectionEvidence,
    AmendmentSourceCorrectionEvidenceProjection,
    apply_amendment_source_corrections,
)
from lawvm.finland.corpus import (
    _get_corpus_store,
    _oracle_mode_sort_key,
    get_consolidated_meta,
    get_consolidated_oracle_reflected_source_vts_children,
)
from lawvm.finland.metadata import (
    SeparateCommencementLawWitness,
    _amendment_effective_date_with_step,
    _separate_commencement_target_statute_id,
    _statute_id_sort_key,
    _statute_issue_date,
    separate_commencement_law_witnesses_for_targets,
)
from lawvm.finland.effective_date_authority import (
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    admit_cross_source_commencement_trigger,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    FixedEntryIntoForceQualificationProjection,
    qualify_fixed_entry_into_force_authority,
    project_fixed_entry_into_force_qualification,
    validate_legacy_compatibility_temporal_result,
)

ReplaySelectionMode = Literal["official_consolidation", "legal_pit"]


class AmendmentSelectionRecord(TypedDict):
    """Named replay-plan projection for one selected amendment.

    This is a compatibility/read-model carrier, not a second replay kernel.
    The selection phase owns the fields and their source-qualified temporal
    projections; replay consumers may inspect the mapping shape without
    widening the phase boundary back to ``dict[str, object]``.
    """

    sequence: int
    source_parent_id: str
    statute_id: str
    title: str
    effective_date: str
    effective_date_step: str
    effective_date_qualification: FixedEntryIntoForceQualificationProjection | None
    source_correction_evidence: AmendmentSourceCorrectionEvidenceProjection | None
    rejected_source_correction_evidence: AmendmentSourceCorrectionEvidenceProjection | None
    issue_date: str
    sort_mode: ReplaySelectionMode
    included: bool
    selection_basis: str
    edge_kind: str
    # Conserved receipt: every raw (amendment,parent,kind) edge row the index
    # attested for this record's pair, in index order, multiplicity kept.
    evidence_edge_kinds: list[str]


class AmendmentSelectionResolution(NamedTuple):
    """Named compatibility result for the selection-to-replay handoff.

    The historical adapter returned ``(records, cutoff_date, oracle_version)``.
    NamedTuple's generated compatibility iterator preserves precise legacy
    unpacking for existing tools and injected tests, while the producer and
    typed replay seam use named fields so semantic meaning is not carried by
    an untyped tuple.  The selection result remains typed before this explicit
    legacy list projection.
    """

    records: list[dict[str, Any]]
    cutoff_date: dt.date | None
    oracle_version_amendment_id: str | None


AmendmentSelectionResolutionLike = (
    AmendmentSelectionResolution
    | tuple[list[dict[str, Any]], dt.date | None, str | None]
)

# Conservation (Filter conservation audit): a candidate the cutoff/oracle-version filter excludes
# from the replay plan is rejected with this reason rather than silently dropped.
AMENDMENT_OUT_OF_SCOPE_REASON = (
    "amendment candidate is later than the selected cutoff / oracle version "
    "boundary, so it is out of scope for this replay plan"
)
AMENDMENT_OUT_OF_SCOPE_REASON_CODE = "fi_amendment_selection_out_of_scope"


@dataclass(frozen=True, slots=True)
class AmendmentSelectionCandidate:
    """One amendment act with the source facts needed for replay ordering."""

    amendment_id: str
    effective_date: dt.date | None
    effective_date_step: str
    issue_date: dt.date | None
    title: str
    edge_kind: str = "oracle_amendedBy"
    # Conserved receipt (AGENTS.md §1.8): every raw (amendment_id, edge_kind)
    # row the index lists for this pair, in index order, multiplicity kept.
    # Bound: the act-level index is lossy — it cannot establish occurrence
    # completeness, so this receipt attests the recorded edge population for
    # the pair without proving these are the only occurrences. The receipt is
    # retained through SourceAdjudication.lineage but is not bound by the
    # six-field checkpoint digest. ``edge_kind`` itself remains index-order
    # last-wins (pre-existing); this tuple names every attesting edge so no
    # input row is dropped.
    evidence_edge_kinds: tuple[str, ...] = ()
    effective_date_qualification: FixedEntryIntoForceQualification | None = None
    source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None
    rejected_source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None

    def __post_init__(self) -> None:
        qualification = self.effective_date_qualification
        if (
            self.source_correction_evidence is not None
            and type(self.source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError(
                "selection source-correction evidence must be the exact carrier"
            )
        if (
            self.rejected_source_correction_evidence is not None
            and type(self.rejected_source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError(
                "selection rejected correction evidence must be the exact carrier"
            )
        if (
            self.source_correction_evidence is not None
            and self.rejected_source_correction_evidence is not None
        ):
            raise ValueError("a source correction cannot be both applied and rejected")
        if qualification is None:
            if self.effective_date_step in {
                FI_TYPED_ENTRY_INTO_FORCE_STEP,
                FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
                FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
            }:
                raise ValueError("typed selection step requires qualification carrier")
            return
        if type(qualification) is not FixedEntryIntoForceQualification:
            raise TypeError("selection qualification must be exact carrier type")
        if qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED:
            authority = qualification.authority
            trigger = qualification.cross_source_commencement_trigger
            if authority is not None:
                if authority.source_ref != self.amendment_id:
                    raise ValueError(
                        "selection authority source disagrees with amendment id"
                    )
                expected_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
                authority_date = authority.effective_date
            elif trigger is not None:
                if trigger.target_statute_id != self.amendment_id:
                    raise ValueError(
                        "selection trigger target disagrees with amendment id"
                    )
                expected_step = FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
                authority_date = trigger.effective_date
            else:
                raise ValueError("qualified selection lost date authority")
            if self.effective_date_step != expected_step:
                raise ValueError("qualified selection requires its typed date step")
            if authority_date != self.effective_date:
                raise ValueError("selection authority date disagrees with ordering date")
        elif qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
            if (
                self.effective_date is not None
                or self.effective_date_step != FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP
            ):
                raise ValueError("unresolved selection cannot carry ordering authority")
        elif qualification.qualification_status is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA:
            if self.effective_date is None or self.effective_date_step != "metadata":
                raise ValueError("metadata-deferred selection requires metadata date")
        elif (
            qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
        ):
            validate_legacy_compatibility_temporal_result(
                qualification,
                effective_date=self.effective_date,
                effective_step=self.effective_date_step,
            )

    @property
    def ordering_date(self) -> dt.date:
        qualification = self.effective_date_qualification
        if (
            qualification is not None
            and qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
        ):
            raise ValueError(
                "unresolved entry-into-force qualification has no ordering authority"
            )
        return amendment_ordering_date(self.effective_date, self.issue_date)


@dataclass(frozen=True, slots=True)
class _PendingSeparateCommencementCandidate:
    """One candidate awaiting a batched later-instrument witness lookup."""

    amendment_id: str
    amendment_tree: etree._Element
    title: str
    issue_date: dt.date | None
    qualification: FixedEntryIntoForceQualification
    source_correction_evidence: AmendmentSourceCorrectionEvidence | None
    rejected_source_correction_evidence: AmendmentSourceCorrectionEvidence | None
    edge_kind: str
    evidence_edge_kinds: tuple[str, ...]
    separate_target_statute_id: str | None


@dataclass(frozen=True, slots=True)
class AmendmentSourcePathology:
    """A candidate amendment dropped from the replay plan for a source reason.

    Conservation record (AGENTS.md §1.8): the candidate-reading loop must not
    silently shorten the replay plan. When ``corpus.read_source`` returns no
    bytes for a child amendment the candidate cannot be ordered into the plan,
    but the drop is recorded here rather than via a bare ``continue`` — mirroring
    ``amendment_index``'s ``fi_amendment_index_source_vts_artifact_missing`` for
    the identical condition.
    """

    rule_id: str
    family: str
    phase: str
    reason: str
    amendment_id: str
    blocking: bool = False
    strict_disposition: str = "record"
    source_snippet: str = ""
    source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None
    rejected_source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None

    def __post_init__(self) -> None:
        if type(self.source_snippet) is not str:
            raise TypeError("amendment source pathology snippet must be exactly str")
        if len(self.source_snippet) > 400:
            raise ValueError("amendment source pathology snippet must be bounded")
        if (
            self.source_correction_evidence is not None
            and type(self.source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError(
                "source pathology correction evidence must be the exact carrier"
            )
        if (
            self.rejected_source_correction_evidence is not None
            and type(self.rejected_source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError(
                "source pathology rejected correction evidence must be exact"
            )
        if (
            self.source_correction_evidence is not None
            and self.rejected_source_correction_evidence is not None
        ):
            raise ValueError("a source correction cannot be both applied and rejected")


@dataclass(frozen=True, slots=True)
class ApplicableAmendmentSelection:
    """Resolved amendment set plus the oracle/cutoff witness used to select it.

    Conservation (Filter conservation audit): ``out_of_scope`` carries the candidates the cutoff /
    oracle-version filter excluded from the replay plan. They are no longer
    silently dropped inside ``_filter_candidates`` — the selection result is the
    production consumer that reads the filter partition's ``rejected`` lane and
    surfaces every excluded candidate here for inspection. ``residuals`` keeps the
    source-pathology drops (missing source bytes) as before.
    """

    records: tuple[AmendmentSelectionRecord, ...]
    cutoff_date: dt.date | None
    oracle_version_amendment_id: str | None
    residuals: tuple[AmendmentSourcePathology, ...] = ()
    out_of_scope: tuple[RejectedItem[AmendmentSelectionCandidate], ...] = ()


def amendment_children_by_parent() -> dict[str, list[str]]:
    """Return amendment children for the current farchive fingerprint.

    ``get_amendment_children`` is already keyed by that fingerprint. A
    zero-argument memo here kept the first map after the archive changed.
    """

    from lawvm.finland.amendment_index import get_amendment_children

    return get_amendment_children()


def amendment_child_edges_by_parent() -> dict[str, list[tuple[str, str]]]:
    """Return amendment-child edges for the current farchive fingerprint.

    ``get_amendment_child_edges`` is already keyed by that fingerprint. A
    zero-argument memo here kept the first map after the archive changed.
    """

    from lawvm.finland.amendment_index import get_amendment_child_edges

    return get_amendment_child_edges()


def amendment_ordering_date(
    effective_date: dt.date | None,
    issue_date: dt.date | None,
) -> dt.date:
    return effective_date or issue_date or dt.date.min


def select_applicable_amendments(
    parent_id: str,
    mode: ReplaySelectionMode,
    *,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    apply_source_corrections: bool = True,
) -> ApplicableAmendmentSelection:
    """Select amendment acts applicable to one replay mode.

    ``official_consolidation`` follows the selected consolidated artifact's
    version convention. ``legal_pit`` uses the same artifact version as its
    source boundary, but orders by legal effectivity for replay.
    """

    corpus = corpus or _get_corpus_store()
    cutoff_date, oracle_version_amendment_id = get_consolidated_meta(
        parent_id,
        selector=selector or ConsolidatedArtifactSelector.latest_cached_editorial(),
    )
    candidates, residuals = _read_amendment_candidates(
        parent_id,
        corpus,
        apply_source_corrections=apply_source_corrections,
    )
    partition, cutoff_date, selection_basis_by_amendment = _filter_candidates(
        parent_id=parent_id,
        mode=mode,
        candidates=candidates,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
        corpus=corpus,
        selector=selector,
    )
    # Production consumer of the filter partition: the accepted lane drives the
    # replay plan; the rejected (out-of-scope) lane is surfaced on the result so
    # the exclusion is inspectable rather than silent.
    applicable = partition.accepted()
    ordered = sorted(
        applicable,
        key=lambda candidate: (
            candidate.ordering_date,
            candidate.issue_date or dt.date.min,
            _statute_id_sort_key(candidate.amendment_id),
        ),
    )
    return ApplicableAmendmentSelection(
        records=tuple(
            _record_for_candidate(
                sequence=idx,
                candidate=candidate,
                mode=mode,
                parent_id=parent_id,
                selection_basis=selection_basis_by_amendment.get(candidate.amendment_id, ""),
            )
            for idx, candidate in enumerate(ordered, start=1)
        ),
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
        residuals=residuals,
        out_of_scope=partition.rejected(),
    )


@dataclass(frozen=True, slots=True)
class ApplicableAmendmentSelectionCheckAgreement:
    """Independent re-derivation agrees with the produced selection."""

    parent_id: str
    mode: ReplaySelectionMode
    accepted_count: int
    rejected_count: int
    residual_count: int
    check_root: str


@dataclass(frozen=True, slots=True)
class ApplicableAmendmentSelectionCheckDisagreement:
    """Re-derivation disagrees; each code names one broken relation."""

    parent_id: str
    mode: ReplaySelectionMode
    codes: tuple[str, ...]
    detail: str


ApplicableAmendmentSelectionCheckOutcome = (
    ApplicableAmendmentSelectionCheckAgreement
    | ApplicableAmendmentSelectionCheckDisagreement
)


class ApplicableAmendmentSelectionCheckRefusal(ValueError):
    """Live consumer refusal when the checked selection disagrees."""


def _expected_acceptance(
    *,
    parent_id: str,
    mode: ReplaySelectionMode,
    candidates: tuple[AmendmentSelectionCandidate, ...],
    cutoff_date: dt.date | None,
    oracle_version_amendment_id: str | None,
    corpus: CorpusStore,
    selector: ConsolidatedArtifactSelector | None,
) -> tuple[frozenset[str], dt.date | None, dict[str, str]]:
    """Independently re-derive the accepted id set for the declared rule.

    The acceptance predicate is re-implemented here, not delegated to
    ``_filter_candidates``: the produced partition must not be trusted.
    This rule is deliberately paired with ``_filter_candidates`` /
    ``_readmit_oracle_reflected_candidates`` — a rule change must land in
    both or every live selection refuses.
    """
    if mode not in ("legal_pit", "official_consolidation"):
        raise ValueError(f"Unknown mode: {mode}")
    by_id = {candidate.amendment_id: candidate for candidate in candidates}
    if oracle_version_amendment_id is not None:
        version_key = _oracle_mode_sort_key(oracle_version_amendment_id)
        accepted = {
            candidate.amendment_id
            for candidate in candidates
            if _oracle_mode_sort_key(candidate.amendment_id) <= version_key
        }
        if mode == "legal_pit":
            version_candidate = by_id.get(oracle_version_amendment_id)
            if version_candidate is not None:
                cutoff_date = version_candidate.ordering_date
    elif cutoff_date is not None:
        accepted = {
            candidate.amendment_id
            for candidate in candidates
            if candidate.ordering_date <= cutoff_date
        }
    else:
        accepted = set(by_id)
    oracle_reflected = set(
        get_consolidated_oracle_reflected_source_vts_children(
            parent_id,
            corpus=corpus,
            selector=selector,
        )
    )
    selection_basis: dict[str, str] = {}
    for amendment_id, candidate in by_id.items():
        if amendment_id in oracle_reflected and amendment_id not in accepted:
            accepted.add(amendment_id)
            selection_basis[amendment_id] = (
                "oracle_editorial_repeal_stub_override"
            )
            if cutoff_date is None or candidate.ordering_date > cutoff_date:
                cutoff_date = candidate.ordering_date
    return frozenset(accepted), cutoff_date, selection_basis


def check_finland_applicable_amendment_selection(
    selection: ApplicableAmendmentSelection,
    *,
    parent_id: str,
    mode: ReplaySelectionMode,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    apply_source_corrections: bool = True,
) -> ApplicableAmendmentSelectionCheckOutcome:
    """Re-derive the expected selection from re-enumerated candidates.

    Acquisition (candidate enumeration, consolidated meta, oracle-reflected
    children) is shared evidence input; the acceptance partition, ordering,
    record fields, and residual conservation are re-derived here — the
    produced selection is not trusted.
    """
    if type(selection) is not ApplicableAmendmentSelection:
        raise TypeError(
            "checked selection must be exactly ApplicableAmendmentSelection"
        )
    corpus = corpus or _get_corpus_store()
    cutoff_date, oracle_version_amendment_id = get_consolidated_meta(
        parent_id,
        selector=selector or ConsolidatedArtifactSelector.latest_cached_editorial(),
    )
    candidates, expected_residuals = _read_amendment_candidates(
        parent_id,
        corpus,
        apply_source_corrections=apply_source_corrections,
    )
    accepted_ids, expected_cutoff, expected_basis = _expected_acceptance(
        parent_id=parent_id,
        mode=mode,
        candidates=candidates,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
        corpus=corpus,
        selector=selector,
    )
    by_id = {candidate.amendment_id: candidate for candidate in candidates}
    codes: list[str] = []

    def _flag(code: str) -> None:
        if code not in codes:
            codes.append(code)

    if selection.cutoff_date != expected_cutoff:
        _flag("cutoff_mismatch")
    if selection.oracle_version_amendment_id != oracle_version_amendment_id:
        _flag("oracle_mismatch")
    if tuple(selection.residuals) != tuple(expected_residuals):
        _flag("residual_mismatch")

    record_ids = [record["statute_id"] for record in selection.records]
    if len(record_ids) != len(set(record_ids)):
        _flag("duplicate_record")
    if set(record_ids) != set(accepted_ids):
        _flag("accepted_set_mismatch")
    out_ids = [rejected.item.amendment_id for rejected in selection.out_of_scope]
    expected_rejected_order = [
        candidate.amendment_id
        for candidate in candidates
        if candidate.amendment_id not in accepted_ids
    ]
    expected_rejected = set(expected_rejected_order)
    if len(out_ids) != len(set(out_ids)):
        _flag("duplicate_out_of_scope")
    if set(out_ids) != expected_rejected:
        _flag("rejected_set_mismatch")
    if out_ids != expected_rejected_order:
        _flag("rejected_ordering_mismatch")
    if set(record_ids) & set(out_ids):
        _flag("partition_overlap")
    if set(record_ids) | set(out_ids) != set(by_id):
        _flag("population_gap")

    expected_order = [
        candidate.amendment_id
        for candidate in sorted(
            (c for c in candidates if c.amendment_id in accepted_ids),
            key=lambda c: (
                c.ordering_date,
                c.issue_date or dt.date.min,
                _statute_id_sort_key(c.amendment_id),
            ),
        )
    ]
    if record_ids != expected_order:
        _flag("ordering_mismatch")

    for idx, record in enumerate(selection.records, start=1):
        candidate = by_id.get(record["statute_id"])
        if candidate is None:
            _flag("invented_record")
            continue
        expected_evidence = (
            candidate.source_correction_evidence.as_jsonable()
            if candidate.source_correction_evidence is not None
            else None
        )
        expected_rejected_evidence = (
            candidate.rejected_source_correction_evidence.as_jsonable()
            if candidate.rejected_source_correction_evidence is not None
            else None
        )
        if (
            record["sequence"] != idx
            or record["source_parent_id"] != parent_id
            or record["title"] != candidate.title
            or record["effective_date"]
            != (
                candidate.effective_date.isoformat()
                if candidate.effective_date
                else ""
            )
            or record["issue_date"]
            != (
                candidate.issue_date.isoformat()
                if candidate.issue_date
                else ""
            )
            or record["effective_date_step"] != candidate.effective_date_step
            or record["edge_kind"] != candidate.edge_kind
            or record.get("evidence_edge_kinds")
            != list(candidate.evidence_edge_kinds)
            or record["sort_mode"] != mode
            or record["included"] is not True
            or record["effective_date_qualification"]
            != project_fixed_entry_into_force_qualification(
                candidate.effective_date_qualification
            )
            or record["source_correction_evidence"] != expected_evidence
            or record["rejected_source_correction_evidence"]
            != expected_rejected_evidence
            or record["selection_basis"]
            != expected_basis.get(candidate.amendment_id, "")
        ):
            _flag("record_field_mismatch")
    # The rejected lane feeds the live residuals_out ledger: every projected
    # field — the full candidate, reason, reason_code, blocking — is
    # re-derived against the independently enumerated population.
    for rejected in selection.out_of_scope:
        candidate = by_id.get(rejected.item.amendment_id)
        if candidate is None:
            _flag("invented_out_of_scope")
        elif rejected.item != candidate:
            _flag("rejected_item_mismatch")
        if rejected.reason != AMENDMENT_OUT_OF_SCOPE_REASON:
            _flag("rejected_reason_mismatch")
        if rejected.reason_code != AMENDMENT_OUT_OF_SCOPE_REASON_CODE:
            _flag("rejected_reason_code_mismatch")
        if rejected.blocking is not False:
            _flag("rejected_blocking_mismatch")

    check_root = hashlib.sha256(
        "|".join(
            (
                parent_id,
                mode,
                "" if expected_cutoff is None else expected_cutoff.isoformat(),
                "" if oracle_version_amendment_id is None
                else oracle_version_amendment_id,
                str(apply_source_corrections),
                *record_ids,
                *out_ids,
                *(
                    f"{residual.rule_id}:{residual.amendment_id}"
                    for residual in expected_residuals
                ),
            )
        ).encode("utf-8")
    ).hexdigest()
    if codes:
        return ApplicableAmendmentSelectionCheckDisagreement(
            parent_id=parent_id,
            mode=mode,
            codes=tuple(codes),
            detail=f"re-derived selection disagrees: {','.join(codes)}",
        )
    return ApplicableAmendmentSelectionCheckAgreement(
        parent_id=parent_id,
        mode=mode,
        accepted_count=len(accepted_ids),
        rejected_count=len(expected_rejected),
        residual_count=len(expected_residuals),
        check_root=check_root,
    )


def resolve_applicable_amendment_records(
    parent_id: str,
    mode: ReplaySelectionMode,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    *,
    residuals_out: list[AmendmentSourcePathology] | None = None,
    apply_source_corrections: bool = True,
) -> AmendmentSelectionResolution:
    """Backward-shaped tuple adapter for replay-plan callers.

    Conservation (AGENTS.md §1.8): the tuple shape is preserved for the many
    inspection/debug callers, but the source-pathology residuals computed by
    ``select_applicable_amendments`` would otherwise be discarded here — turning
    a missing amendment source into a silently shorter replay plan on the live
    path. When ``residuals_out`` is supplied the residuals are threaded onto it
    so the replay pipeline can surface them on the production residual ledger.
    """

    selection = select_applicable_amendments(
        parent_id,
        mode,
        corpus=corpus,
        selector=selector,
        apply_source_corrections=apply_source_corrections,
    )
    check = check_finland_applicable_amendment_selection(
        selection,
        parent_id=parent_id,
        mode=mode,
        corpus=corpus,
        selector=selector,
        apply_source_corrections=apply_source_corrections,
    )
    if type(check) is ApplicableAmendmentSelectionCheckDisagreement:
        raise ApplicableAmendmentSelectionCheckRefusal(
            "FI_AMENDMENT_SELECTION_CHECK_REFUSED: "
            f"{parent_id}:{mode}:{','.join(check.codes)}"
        )
    if residuals_out is not None:
        residuals_out.extend(selection.residuals)
        residuals_out.extend(
            AmendmentSourcePathology(
                rule_id=rejected.reason_code,
                family="temporal_selection",
                phase="selection",
                reason=rejected.reason,
                amendment_id=rejected.item.amendment_id,
                blocking=rejected.blocking,
                strict_disposition="record",
                source_correction_evidence=(
                    rejected.item.source_correction_evidence
                ),
                rejected_source_correction_evidence=(
                    rejected.item.rejected_source_correction_evidence
                ),
            )
            for rejected in selection.out_of_scope
        )
    return AmendmentSelectionResolution(
        records=[dict(record) for record in selection.records],
        cutoff_date=selection.cutoff_date,
        oracle_version_amendment_id=selection.oracle_version_amendment_id,
    )


def _read_amendment_candidates(
    parent_id: str,
    corpus: CorpusStore,
    *,
    apply_source_corrections: bool = True,
) -> tuple[tuple[AmendmentSelectionCandidate, ...], tuple[AmendmentSourcePathology, ...]]:
    from lawvm.finland.frontend_compile import _tree_title

    candidates: list[AmendmentSelectionCandidate | _PendingSeparateCommencementCandidate] = []
    residuals: list[AmendmentSourcePathology] = []
    list_witness_target_statute_ids: set[str] = set()
    broad_witness_target_statute_ids: set[str] = set()
    child_edges = amendment_child_edges_by_parent()
    edge_kind_by_amendment = {
        amendment_id: edge_kind
        for amendment_id, edge_kind in (
            child_edges[parent_id] if parent_id in child_edges else ()
        )
    }
    # Conserve every raw evidence edge row per amendment (multiplicity kept,
    # no dedup, one linear pass preserving index order): the index may attest
    # one (amendment,parent) relation through several channels, e.g.
    # oracle_amendedBy + source_vts_explicit.
    evidence_kinds_by_amendment: dict[str, list[str]] = {}
    for _aid, _edge_kind in (
        child_edges[parent_id] if parent_id in child_edges else ()
    ):
        evidence_kinds_by_amendment.setdefault(_aid, []).append(_edge_kind)

    def _candidate_from_qualification(
        row: _PendingSeparateCommencementCandidate,
        *,
        separate_witness: SeparateCommencementLawWitness | None = None,
    ) -> AmendmentSelectionCandidate | None:
        effective_date_qualification = row.qualification
        if (
            effective_date_qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.UNRESOLVED
        ):
            residuals.append(
                AmendmentSourcePathology(
                    rule_id=effective_date_qualification.reason_code,
                    family="temporal_recovery",
                    phase="acquisition",
                    reason=(
                        "Typed entry-into-force qualification rejected the amendment "
                        "before replay ordering."
                    ),
                    amendment_id=row.amendment_id,
                    blocking=True,
                    strict_disposition="block",
                    source_snippet=effective_date_qualification.clause_snippet,
                    source_correction_evidence=row.source_correction_evidence,
                    rejected_source_correction_evidence=(
                        row.rejected_source_correction_evidence
                    ),
                )
            )
            return None
        if (
            effective_date_qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
        ):
            residuals.append(
                AmendmentSourcePathology(
                    rule_id=effective_date_qualification.reason_code,
                    family="temporal_recovery",
                    phase="acquisition",
                    reason=(
                        "Entry-into-force source is outside the qualified fixed-date "
                        "family and remains on the declared legacy compatibility owner."
                    ),
                    amendment_id=row.amendment_id,
                    blocking=False,
                    strict_disposition="block",
                    source_snippet=effective_date_qualification.clause_snippet,
                    source_correction_evidence=row.source_correction_evidence,
                    rejected_source_correction_evidence=(
                        row.rejected_source_correction_evidence
                    ),
                )
            )
        if (
            effective_date_qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.QUALIFIED
        ):
            effective_date_authority = effective_date_qualification.authority
            cross_source_trigger = (
                effective_date_qualification.cross_source_commencement_trigger
            )
            if effective_date_authority is not None:
                effective_date = effective_date_authority.effective_date
                effective_date_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
            elif cross_source_trigger is not None:
                effective_date = cross_source_trigger.effective_date
                effective_date_step = FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
            else:
                raise ValueError("qualified selection lost effective-date authority")
        else:
            if separate_witness is not None:
                effective_date = separate_witness.effective_date
                effective_date_step = "separate_commencement_law"
            else:
                effective_date, effective_date_step = _amendment_effective_date_with_step(
                    row.amendment_tree,
                    precomputed_issue_date=row.issue_date,
                    # A separate-commencement target has already been covered
                    # by the batch scan.  An absent/ambiguous witness remains
                    # contingent; it must not reopen the per-target scan.
                    resolve_separate_commencement=(
                        row.separate_target_statute_id is None
                    ),
                )
        return AmendmentSelectionCandidate(
            amendment_id=row.amendment_id,
            effective_date=effective_date,
            effective_date_step=effective_date_step,
            issue_date=row.issue_date,
            title=row.title,
            edge_kind=row.edge_kind,
            evidence_edge_kinds=row.evidence_edge_kinds,
            effective_date_qualification=effective_date_qualification,
            source_correction_evidence=row.source_correction_evidence,
            rejected_source_correction_evidence=(
                row.rejected_source_correction_evidence
            ),
        )

    amendment_children = amendment_children_by_parent()
    # The index may list one (amendment,parent) relation once per evidence
    # channel; repeated iteration emits byte-identical candidate rows, so the
    # enumeration dedups by amendment_id (first occurrence) while every raw
    # edge row is conserved on the candidate's evidence_edge_kinds receipt.
    for amendment_id in dict.fromkeys(
        amendment_children[parent_id] if parent_id in amendment_children else ()
    ):
        xml_bytes = corpus.read_source(amendment_id)
        if xml_bytes is None:
            # Conservation (AGENTS.md §1.8): a missing source artifact would
            # otherwise silently shorten the replay plan. Record the drop the
            # same way amendment_index does for the identical condition.
            residuals.append(
                AmendmentSourcePathology(
                    rule_id="fi_amendment_selection_source_artifact_missing",
                    family="source_pathology",
                    phase="acquisition",
                    reason=(
                        "Finland amendment selection skipped a candidate "
                        "amendment because its source XML bytes were missing."
                    ),
                    amendment_id=amendment_id,
                )
            )
            continue
        correction = apply_amendment_source_corrections(
            xml_bytes,
            amendment_id,
        )
        source_correction_evidence = None
        rejected_source_correction_evidence = None
        if apply_source_corrections:
            xml_bytes = correction.source_bytes
            source_correction_evidence = correction.evidence
        else:
            rejected_source_correction_evidence = correction.evidence
        amendment_tree = parse_corpus_xml(xml_bytes)
        title = _tree_title(amendment_tree)
        issue_date = _statute_issue_date(amendment_tree)
        effective_date_qualification = (
            qualify_fixed_entry_into_force_authority(
                amendment_tree,
                source_ref=amendment_id,
                source_bytes=xml_bytes,
            )
        )
        separate_target_statute_id = _separate_commencement_target_statute_id(
            amendment_tree
        )
        if separate_target_statute_id is not None:
            if (
                effective_date_qualification.qualification_status
                is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
            ):
                # This target came from the already-owned separate-law legacy
                # construction.  Its current typed witness owners extract only
                # parenthesized list citations; the set affects source routing,
                # never witness or replay authority.
                list_witness_target_statute_ids.add(separate_target_statute_id)
            else:
                # Unknown, qualified, and unresolved families retain the broad
                # locator.  Only the exact deferred legacy family is narrowed.
                broad_witness_target_statute_ids.add(separate_target_statute_id)
        if (
            separate_target_statute_id is None
            and effective_date_qualification.reason_code
            == "fi_cross_act_commencement_pending_decree_unresolved"
        ):
            # The qualified pending-decree carrier already owns the exact
            # amendment identity; preserve its historical cross-source lookup
            # without widening legacy/deferred clauses into a new witness lane.
            separate_target_statute_id = amendment_id
        if (
            separate_target_statute_id is not None
            and effective_date_qualification.reason_code
            == "fi_cross_act_commencement_pending_decree_unresolved"
        ):
            # Target-instrument witnesses may carry the exact version outside
            # parentheses.  Broad routing wins if a target appears in both
            # families in one batch.
            broad_witness_target_statute_ids.add(separate_target_statute_id)
        row = _PendingSeparateCommencementCandidate(
            amendment_id=amendment_id,
            amendment_tree=amendment_tree,
            title=title,
            issue_date=issue_date,
            qualification=effective_date_qualification,
            source_correction_evidence=source_correction_evidence,
            rejected_source_correction_evidence=(
                rejected_source_correction_evidence
            ),
            edge_kind=edge_kind_by_amendment.get(amendment_id, "oracle_amendedBy"),
            # The edge index conserves every observed edge row; an amendment
            # with no observed child edge carries no evidence edge kind.
            evidence_edge_kinds=(
                tuple(evidence_kinds_by_amendment[amendment_id])
                if amendment_id in evidence_kinds_by_amendment
                else ()
            ),
            separate_target_statute_id=separate_target_statute_id,
        )
        candidates.append(row)

    pending_rows = tuple(
        row
        for row in candidates
        if isinstance(row, _PendingSeparateCommencementCandidate)
    )
    if pending_rows:
        list_only_target_statute_ids = tuple(
            dict.fromkeys(
                row.separate_target_statute_id
                for row in pending_rows
                if (
                    row.separate_target_statute_id is not None
                    and row.separate_target_statute_id
                    in list_witness_target_statute_ids
                    and row.separate_target_statute_id
                    not in broad_witness_target_statute_ids
                )
            )
        )
        witnesses_by_target = separate_commencement_law_witnesses_for_targets(
            (
                row.separate_target_statute_id
                for row in pending_rows
                if row.separate_target_statute_id is not None
            ),
            list_only_target_statute_ids=list_only_target_statute_ids,
        )
        resolved_candidates: list[
            AmendmentSelectionCandidate | _PendingSeparateCommencementCandidate
        ] = []
        for pending in pending_rows:
            rows = (
                (witnesses_by_target[pending.separate_target_statute_id] if pending.separate_target_statute_id in witnesses_by_target else ())
                if pending.separate_target_statute_id is not None
                else ()
            )
            witness = rows[0] if len(rows) == 1 else None
            admitted = pending.qualification
            if (
                pending.qualification.reason_code
                == "fi_cross_act_commencement_pending_decree_unresolved"
                and witness is not None
                and witness.target_statute_id == pending.amendment_id
            ):
                admitted = admit_cross_source_commencement_trigger(
                    pending.qualification,
                    target_statute_id=pending.amendment_id,
                    witness=witness,
                )
            candidate = _candidate_from_qualification(
                _PendingSeparateCommencementCandidate(
                    amendment_id=pending.amendment_id,
                    amendment_tree=pending.amendment_tree,
                    title=pending.title,
                    issue_date=pending.issue_date,
                    qualification=admitted,
                    source_correction_evidence=pending.source_correction_evidence,
                    rejected_source_correction_evidence=(
                        pending.rejected_source_correction_evidence
                    ),
                    edge_kind=pending.edge_kind,
                    evidence_edge_kinds=pending.evidence_edge_kinds,
                    separate_target_statute_id=pending.separate_target_statute_id,
                ),
                separate_witness=witness,
            )
            if candidate is not None:
                resolved_candidates.append(candidate)
        candidates = resolved_candidates

    return tuple(
        candidate
        for candidate in candidates
        if isinstance(candidate, AmendmentSelectionCandidate)
    ), tuple(residuals)


def _filter_candidates(
    *,
    parent_id: str,
    mode: ReplaySelectionMode,
    candidates: tuple[AmendmentSelectionCandidate, ...],
    cutoff_date: dt.date | None,
    oracle_version_amendment_id: str | None,
    corpus: CorpusStore,
    selector: ConsolidatedArtifactSelector | None,
) -> tuple[
    PartitionResult[AmendmentSelectionCandidate],
    dt.date | None,
    dict[str, str],
]:
    """Partition the candidate set into accepted (in-scope) vs rejected.

    Conservation (Filter conservation audit): the cutoff / oracle-version filter previously dropped
    out-of-scope candidates silently. It now returns a ``PartitionResult`` whose
    ``accepted`` lane is byte-identical to the old applicable set and whose
    ``rejected`` lane carries every excluded candidate with an ``out_of_scope``
    reason. The acceptance decision is unchanged — only the discarded material is
    now typed and inspectable.
    """
    if mode == "legal_pit":
        applicable, cutoff_date = _filter_legal_pit_candidates(
            candidates,
            cutoff_date=cutoff_date,
            oracle_version_amendment_id=oracle_version_amendment_id,
        )
    elif mode == "official_consolidation":
        applicable = _filter_official_consolidation_candidates(
            candidates,
            cutoff_date=cutoff_date,
            oracle_version_amendment_id=oracle_version_amendment_id,
        )
    else:
        raise ValueError(f"Unknown mode: {mode}")

    applicable, cutoff_date, selection_basis_by_amendment = (
        _readmit_oracle_reflected_candidates(
            parent_id=parent_id,
            applicable=applicable,
            candidates=candidates,
            cutoff_date=cutoff_date,
            corpus=corpus,
            selector=selector,
        )
    )

    accepted_ids = {candidate.amendment_id for candidate in applicable}
    rejected = tuple(
        RejectedItem(
            item=candidate,
            reason=AMENDMENT_OUT_OF_SCOPE_REASON,
            reason_code=AMENDMENT_OUT_OF_SCOPE_REASON_CODE,
            blocking=False,
        )
        for candidate in candidates
        if candidate.amendment_id not in accepted_ids
    )
    partition: PartitionResult[AmendmentSelectionCandidate] = PartitionResult(
        filter_result=FilterResult(accepted_items=tuple(applicable), rejected_items=rejected),
    )
    return partition, cutoff_date, selection_basis_by_amendment


def _filter_legal_pit_candidates(
    candidates: tuple[AmendmentSelectionCandidate, ...],
    *,
    cutoff_date: dt.date | None,
    oracle_version_amendment_id: str | None,
) -> tuple[tuple[AmendmentSelectionCandidate, ...], dt.date | None]:
    if oracle_version_amendment_id is not None:
        version_key = _oracle_mode_sort_key(oracle_version_amendment_id)
        applicable = tuple(
            candidate
            for candidate in candidates
            if _oracle_mode_sort_key(candidate.amendment_id) <= version_key
        )
        version_candidate = _candidate_by_id(candidates, oracle_version_amendment_id)
        if version_candidate is not None:
            cutoff_date = version_candidate.ordering_date
        return applicable, cutoff_date

    if cutoff_date is not None:
        return tuple(candidate for candidate in candidates if candidate.ordering_date <= cutoff_date), cutoff_date
    return candidates, cutoff_date


def _filter_official_consolidation_candidates(
    candidates: tuple[AmendmentSelectionCandidate, ...],
    *,
    cutoff_date: dt.date | None,
    oracle_version_amendment_id: str | None,
) -> tuple[AmendmentSelectionCandidate, ...]:
    if oracle_version_amendment_id is not None:
        version_key = _oracle_mode_sort_key(oracle_version_amendment_id)
        return tuple(
            candidate
            for candidate in candidates
            if _oracle_mode_sort_key(candidate.amendment_id) <= version_key
        )

    if cutoff_date is not None:
        return tuple(candidate for candidate in candidates if candidate.ordering_date <= cutoff_date)
    return candidates


def _readmit_oracle_reflected_candidates(
    *,
    parent_id: str,
    applicable: tuple[AmendmentSelectionCandidate, ...],
    candidates: tuple[AmendmentSelectionCandidate, ...],
    cutoff_date: dt.date | None,
    corpus: CorpusStore,
    selector: ConsolidatedArtifactSelector | None,
) -> tuple[tuple[AmendmentSelectionCandidate, ...], dt.date | None, dict[str, str]]:
    selection_basis_by_amendment: dict[str, str] = {}
    oracle_reflected = get_consolidated_oracle_reflected_source_vts_children(
        parent_id,
        corpus=corpus,
        selector=selector,
    )
    if not oracle_reflected:
        return applicable, cutoff_date, selection_basis_by_amendment

    applicable_ids = {candidate.amendment_id for candidate in applicable}
    override_items = tuple(
        candidate
        for candidate in candidates
        if candidate.amendment_id in oracle_reflected and candidate.amendment_id not in applicable_ids
    )
    for candidate in override_items:
        selection_basis_by_amendment[candidate.amendment_id] = "oracle_editorial_repeal_stub_override"
        if cutoff_date is None or candidate.ordering_date > cutoff_date:
            cutoff_date = candidate.ordering_date
    return applicable + override_items, cutoff_date, selection_basis_by_amendment


def _candidate_by_id(
    candidates: tuple[AmendmentSelectionCandidate, ...],
    amendment_id: str,
) -> AmendmentSelectionCandidate | None:
    for candidate in candidates:
        if candidate.amendment_id == amendment_id:
            return candidate
    return None


def _record_for_candidate(
    *,
    sequence: int,
    candidate: AmendmentSelectionCandidate,
    mode: ReplaySelectionMode,
    parent_id: str,
    selection_basis: str,
) -> AmendmentSelectionRecord:
    return {
        "sequence": sequence,
        # The selected amendment id is not, by itself, a source-account
        # identity: the same act can be an edge under different affected
        # works.  Carry the owning base explicitly so checkpoint proof can
        # reject a nominal lineage copied from another work.
        "source_parent_id": parent_id,
        "statute_id": candidate.amendment_id,
        "title": candidate.title,
        "effective_date": candidate.effective_date.isoformat() if candidate.effective_date else "",
        "effective_date_step": candidate.effective_date_step,
        "effective_date_qualification": project_fixed_entry_into_force_qualification(
            candidate.effective_date_qualification
        ),
        "source_correction_evidence": (
            candidate.source_correction_evidence.as_jsonable()
            if candidate.source_correction_evidence is not None
            else None
        ),
        "rejected_source_correction_evidence": (
            candidate.rejected_source_correction_evidence.as_jsonable()
            if candidate.rejected_source_correction_evidence is not None
            else None
        ),
        "issue_date": candidate.issue_date.isoformat() if candidate.issue_date else "",
        "sort_mode": mode,
        "included": True,
        "selection_basis": selection_basis,
        "edge_kind": candidate.edge_kind,
        "evidence_edge_kinds": list(candidate.evidence_edge_kinds),
    }
