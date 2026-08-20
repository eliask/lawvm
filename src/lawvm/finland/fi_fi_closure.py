"""Durable closure checks for the FI--FI attribution ledger.

The gate checks accounting and promotion status, not raw Finlex byte equality.
It is deliberately independent of replay: a source/oracle/manual-frontier row
can be closed as a residual while an unsupported or unclassified row remains a
blocking diagnostic.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections import Counter
import json
from pathlib import Path
from collections.abc import Iterable

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.finland.fi_fi_attribution import FiFiCause, FiFiCorpusLedger
from lawvm.finland.fi_fi_dossiers import FiFiDossier, qualify_fi_fi_dossiers


FI_FI_CLOSURE_RULE_ID = "fi.fi.closure_gate.v1"


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


@dataclass(frozen=True, slots=True)
class FiFiClosureBlocker:
    code: str
    detail: str
    count: int
    event_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.code or not self.detail:
            raise ValueError("closure blocker code/detail are required")
        if self.count < 0:
            raise ValueError("closure blocker count must be non-negative")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "code": self.code,
                "detail": self.detail,
                "count": self.count,
                "event_ids": list(self.event_ids),
            },
            path="FiFiClosureBlocker",
        )


@dataclass(frozen=True, slots=True)
class FiFiClosureReport:
    rule_id: str
    passed: bool
    statute_count: int
    event_count: int
    summary: dict[str, WireValue]
    blockers: tuple[FiFiClosureBlocker, ...]
    excluded_event_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "record_type": "fi_fi_closure_report",
                "rule_id": self.rule_id,
                "passed": self.passed,
                "statute_count": self.statute_count,
                "event_count": self.event_count,
                "summary": self.summary,
                "blockers": [blocker.to_dict() for blocker in self.blockers],
                "excluded_event_ids": list(self.excluded_event_ids),
                "replay_authorized": False,
            },
            path="FiFiClosureReport",
        )


def evaluate_fi_fi_closure(
    ledger: FiFiCorpusLedger,
    *,
    supported_event_ids: Iterable[str] | None = None,
    allow_errors: bool = False,
    dossiers: Iterable[FiFiDossier] | None = None,
) -> FiFiClosureReport:
    """Evaluate the full ledger and return typed blockers instead of dropping rows.

    ``supported_event_ids`` is an explicit, committed profile boundary.  It is
    not a convenience filter: event IDs outside it are reported as excluded so
    a caller cannot hide a residual by omitting it.  When ``dossiers`` is
    supplied, the FI-FI dossier totality/re-derivation qualification is also
    required; omission of that optional argument leaves the historical event
    closure semantics unchanged.
    """
    ledger.validate()
    dossier_qualification = None
    if dossiers is not None:
        # Keep the dossier gate opt-in so existing event closure remains a
        # comparison-only check, while callers that emit worklists can require
        # an explicit typed population/re-derivation receipt.
        dossier_qualification = qualify_fi_fi_dossiers(ledger, dossiers)
    supported = set(supported_event_ids) if supported_event_ids is not None else None
    all_ids = {event.event_id for event in ledger.event_rows}
    unknown_supported = sorted((supported or set()) - all_ids)
    blockers: list[FiFiClosureBlocker] = []
    if unknown_supported:
        blockers.append(
            FiFiClosureBlocker(
                code="SUPPORTED_EVENT_UNKNOWN",
                detail="closure profile names event ids absent from the ledger",
                count=len(unknown_supported),
                event_ids=tuple(unknown_supported[:20]),
            )
        )

    selected = (
        tuple(event for event in ledger.event_rows if event.event_id in supported)
        if supported is not None
        else ledger.event_rows
    )
    excluded = tuple(
        event.event_id
        for event in ledger.event_rows
        if supported is not None and event.event_id not in supported
    )
    excluded_set = set(excluded)
    if excluded:
        blockers.append(
            FiFiClosureBlocker(
                code="EVENT_PROFILE_EXCLUSION_RECEIPT",
                detail="events outside the supported profile remain explicit exclusions",
                count=sum(
                    event.occurrence_count
                    for event in ledger.event_rows
                    if event.event_id in excluded_set
                ),
                event_ids=excluded[:20],
            )
        )

    unclassified = tuple(event for event in selected if event.cause is FiFiCause.UNCLASSIFIED)
    if unclassified:
        blockers.append(
            FiFiClosureBlocker(
                code="UNCLASSIFIED_EVENT",
                detail="supported FI-FI event lacks a typed cause",
                count=sum(event.occurrence_count for event in unclassified),
                event_ids=tuple(event.event_id for event in unclassified[:20]),
            )
        )
    replay_bugs = tuple(event for event in selected if event.cause is FiFiCause.REPLAY_BUG)
    if replay_bugs:
        blockers.append(
            FiFiClosureBlocker(
                code="REPLAY_BUG_REMAINS",
                detail="confirmed replay defects remain in the selected profile",
                count=sum(event.occurrence_count for event in replay_bugs),
                event_ids=tuple(event.event_id for event in replay_bugs[:20]),
            )
        )
    temporal_without_checkpoint = tuple(
        event
        for event in selected
        if event.cause is FiFiCause.TEMPORAL_MISMATCH
        and event.commensurability_status
        not in {
            "SV_ORACLE_OLDER",
            "SV_ORACLE_NEWER",
            "KEEPER_VERSION_SKEW",
            "NO_COMMENSURATE_ORACLE",
        }
    )
    if temporal_without_checkpoint:
        blockers.append(
            FiFiClosureBlocker(
                code="TEMPORAL_CAUSE_WITHOUT_CHECKPOINT",
                detail=(
                    "temporal FI-FI cause lacks a typed non-commensurate "
                    "checkpoint status"
                ),
                count=sum(event.occurrence_count for event in temporal_without_checkpoint),
                event_ids=tuple(
                    event.event_id for event in temporal_without_checkpoint[:20]
                ),
            )
        )
    d5_missing_owner = tuple(
        event
        for event in selected
        if event.event_kind == "editorial_repeal_notice"
        and event.repeal_witness is None
    )
    if d5_missing_owner:
        blockers.append(
            FiFiClosureBlocker(
                code="D5_REPEAL_OWNER_MISSING",
                detail="editorial repeal event lacks a typed repeal/tombstone owner",
                count=sum(event.occurrence_count for event in d5_missing_owner),
                event_ids=tuple(event.event_id for event in d5_missing_owner[:20]),
            )
        )
    d7_missing_owner = tuple(
        event
        for event in selected
        if event.legal_salience_flags
        and event.event_kind
        in {"wording_text_changed", "heading_text_changed", "intro_text_changed", "wrapup_text_changed"}
        and event.parameter_witness is None
    )
    if d7_missing_owner:
        blockers.append(
            FiFiClosureBlocker(
                code="D7_PARAMETER_OWNER_MISSING",
                detail="quantity/date/modality candidate lacks a typed parameter owner",
                count=sum(event.occurrence_count for event in d7_missing_owner),
                event_ids=tuple(event.event_id for event in d7_missing_owner[:20]),
            )
        )
    d9_missing_owner = tuple(
        event
        for event in selected
        if event.commensurability_status
        not in {"", "EXACT_COMMENSURATE"}
        and event.checkpoint_witness is None
    )
    if d9_missing_owner:
        blockers.append(
            FiFiClosureBlocker(
                code="D9_CHECKPOINT_OWNER_MISSING",
                detail="non-commensurate event lacks a typed checkpoint owner",
                count=sum(event.occurrence_count for event in d9_missing_owner),
                event_ids=tuple(event.event_id for event in d9_missing_owner[:20]),
            )
        )
    table_witnesses = tuple(
        witness
        for row in ledger.statute_rows
        for witness in row.table_projection_witnesses
        if not witness.exact
    )
    errors = tuple(row for row in ledger.statute_rows if row.error_code)
    if errors and not allow_errors:
        blockers.append(
            FiFiClosureBlocker(
                code="STATUTE_ERROR_RECEIPT",
                detail="one or more statute comparisons failed",
                count=len(errors),
                event_ids=tuple(row.statute_id for row in errors[:20]),
            )
        )
    blocking_statute_residuals = tuple(
        (row, residual)
        for row in ledger.statute_rows
        for residual in row.residuals
        if residual.blocking
    )
    if blocking_statute_residuals:
        blockers.append(
            FiFiClosureBlocker(
                code="STATUTE_RESIDUAL_BLOCKER",
                detail=(
                    "one or more statutes retain a typed blocking source or "
                    "selection residual"
                ),
                count=len(blocking_statute_residuals),
                event_ids=tuple(
                    row.statute_id for row, _residual in blocking_statute_residuals[:20]
                ),
            )
        )
    if dossier_qualification is not None and not dossier_qualification.passed:
        blocker_codes = ", ".join(
            blocker.code.value for blocker in dossier_qualification.blockers
        )
        subjects = tuple(
            sorted(
                {
                    subject_id
                    for blocker in dossier_qualification.blockers
                    for subject_id in blocker.subject_ids
                }
            )
        )
        blockers.append(
            FiFiClosureBlocker(
                code="DOSSIER_TOTALITY_BLOCKED",
                detail=(
                    "typed FI-FI dossier population/re-derivation gate is blocked: "
                    f"{blocker_codes}"
                ),
                count=max(1, len(dossier_qualification.blockers)),
                event_ids=subjects[:20],
            )
        )
    summary = ledger.summary()
    operation_joined = tuple(
        event for event in selected if event.operation_occurrence_id
    )
    source_manifestation_joined = tuple(
        event for event in selected if event.replay_manifestation_id
    )
    operation_ambiguous = tuple(
        event
        for event in selected
        if "operation_occurrence_ambiguity" in event.missing_proofs
    )
    missing_proof_counts = Counter(
        proof
        for event in selected
        for proof in event.missing_proofs
        for _ in range(event.occurrence_count)
    )
    summary = {
        **summary,
        "selected_event_count": sum(event.occurrence_count for event in selected),
        "excluded_event_count": sum(
            event.occurrence_count
            for event in ledger.event_rows
            if supported is not None and event.event_id not in supported
        ),
        "supported_profile_supplied": supported is not None,
        "operation_joined_event_count": sum(
            event.occurrence_count for event in operation_joined
        ),
        "operation_applied_event_count": sum(
            event.occurrence_count
            for event in operation_joined
            if event.operation_terminal_status == "applied"
        ),
        "operation_compiled_unlanded_event_count": sum(
            event.occurrence_count
            for event in operation_joined
            if event.operation_terminal_status == "compiled_unlanded"
        ),
        "operation_ambiguity_event_count": sum(
            event.occurrence_count for event in operation_ambiguous
        ),
        "source_manifestation_joined_event_count": sum(
            event.occurrence_count for event in source_manifestation_joined
        ),
        "first_transition_pending_event_count": sum(
            event.occurrence_count
            for event in selected
            if "first_divergent_transition" in event.missing_proofs
        ),
        "first_transition_proved_event_count": sum(
            event.occurrence_count
            for event in selected
            if event.first_transition_witness is not None
        ),
        "temporal_terminal_event_count": sum(
            event.occurrence_count
            for event in selected
            if event.cause is FiFiCause.TEMPORAL_MISMATCH
        ),
        "temporal_terminal_status_counts": dict(
            sorted(
                Counter(
                    event.commensurability_status
                    for event in selected
                    if event.cause is FiFiCause.TEMPORAL_MISMATCH
                ).items()
            )
        ),
        "missing_proof_counts": dict(sorted(missing_proof_counts.items())),
        "d5_repeal_owner_event_count": sum(
            event.occurrence_count for event in selected if event.repeal_witness is not None
        ),
        "d5_repeal_missing_proof_count": sum(
            len(event.repeal_witness.missing_proofs) * event.occurrence_count
            for event in selected
            if event.repeal_witness is not None
        ),
        "d5_idempotent_repeat_proved_event_count": sum(
            event.occurrence_count
            for event in selected
            if event.idempotent_repeat_proof is not None
        ),
        "d6_text_patch_owner_event_count": sum(
            event.occurrence_count for event in selected if event.text_patch_witness is not None
        ),
        "d6_text_patch_missing_proof_count": sum(
            len(event.text_patch_witness.missing_proofs) * event.occurrence_count
            for event in selected
            if event.text_patch_witness is not None
        ),
        "d6_exact_match_proved_event_count": sum(
            event.occurrence_count
            for event in selected
            if event.text_patch_match_proof is not None
        ),
        "d6_exact_match_footprint_entry_count": sum(
            len(
                event.text_patch_match_proof.preimage_hashes
                if event.text_patch_match_proof is not None
                else ()
            )
            for event in selected
        ),
        "d7_parameter_owner_event_count": sum(
            event.occurrence_count for event in selected if event.parameter_witness is not None
        ),
        "d7_parameter_missing_proof_count": sum(
            len(event.parameter_witness.missing_proofs) * event.occurrence_count
            for event in selected
            if event.parameter_witness is not None
        ),
        "d8_table_residual_witness_count": len(table_witnesses),
        "d8_table_residual_missing_proof_count": sum(
            len(witness.missing_proofs) for witness in table_witnesses
        ),
        "d8_table_selector_proved_count": sum(
            len(witness.selector_proof_ids)
            for witness in table_witnesses
        ),
        "d9_checkpoint_owner_event_count": sum(
            event.occurrence_count for event in selected if event.checkpoint_witness is not None
        ),
        "d9_checkpoint_missing_proof_count": sum(
            len(event.checkpoint_witness.missing_proofs) * event.occurrence_count
            for event in selected
            if event.checkpoint_witness is not None
        ),
        "dossier_gate_supplied": dossier_qualification is not None,
        "dossier_gate_passed": (
            dossier_qualification.passed if dossier_qualification is not None else None
        ),
        "dossier_gate_expected_count": (
            dossier_qualification.expected_dossier_count
            if dossier_qualification is not None
            else 0
        ),
        "dossier_gate_observed_count": (
            dossier_qualification.observed_dossier_count
            if dossier_qualification is not None
            else 0
        ),
    }
    return FiFiClosureReport(
        rule_id=FI_FI_CLOSURE_RULE_ID,
        passed=not blockers,
        statute_count=len(ledger.statute_rows),
        event_count=sum(event.occurrence_count for event in ledger.event_rows),
        summary=_wire_mapping(summary, path="FiFiClosureReport.summary"),
        blockers=tuple(blockers),
        excluded_event_ids=excluded,
    )


def assert_fi_fi_closure(
    ledger: FiFiCorpusLedger,
    *,
    supported_event_ids: Iterable[str] | None = None,
    allow_errors: bool = False,
    dossiers: Iterable[FiFiDossier] | None = None,
) -> FiFiClosureReport:
    report = evaluate_fi_fi_closure(
        ledger,
        supported_event_ids=supported_event_ids,
        allow_errors=allow_errors,
        dossiers=dossiers,
    )
    if not report.passed:
        codes = ", ".join(blocker.code for blocker in report.blockers)
        raise ValueError(f"FI-FI closure gate blocked: {codes}")
    return report


def write_fi_fi_closure_report(report: FiFiClosureReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


__all__ = [
    "FI_FI_CLOSURE_RULE_ID",
    "FiFiClosureBlocker",
    "FiFiClosureReport",
    "assert_fi_fi_closure",
    "evaluate_fi_fi_closure",
    "write_fi_fi_closure_report",
]
