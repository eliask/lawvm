"""Total FI→SV effect-terminal accounting for the expression lane.

The bilingual lane must never make a missing apply audit look like a successful
Swedish realization.  This module is deliberately a read-only projection over
the existing ``LegalOperation`` and ``APPLY.RESOLVED_OP_AUDIT`` seams.  It does
not select targets or authorize replay; it records what the apply boundary
proved (or failed to prove) for every source-backed operation.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
import hashlib
from typing import cast

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.effect_lifecycle import EffectRef
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.phase_result import (
    Finding,
    phase_detail_nested_mapping,
)
from lawvm.core.semantic_types import FacetKind
from lawvm.core.stage_result import Residual
from lawvm.finland.ops import ResolvedOp, ScopeResolutionSource
from lawvm.finland.helpers import (
    canonical_structural_address,
)
from lawvm.finland.target_selector_codec import facet_for_legacy_target_special
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.uncovered_recovery_state import (
    FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
)
from lawvm.finland.effect_lifecycle_projection import TEMPORAL_EFFECT_RULE_ID

FI_SV_EFFECT_TERMINAL_KIND = "APPLY.SV_EFFECT_TERMINAL"
FI_SV_EFFECT_TERMINAL_RULE_ID = "fi.sv.effect_terminal_account.v1"
FI_SV_EFFECT_TERMINAL_COVERAGE_KIND = "APPLY.SV_EFFECT_TERMINAL_COVERAGE"
FI_SV_EFFECT_TERMINAL_COVERAGE_RULE_ID = "fi.sv.effect_terminal_account.coverage.v1"
# Evidence-only partition of the terminal occurrence account.  This is a
# reporting rule, not a target/action resolver: it groups already-typed
# terminal rows without re-reading source prose or changing replay authority.
FI_SV_EFFECT_TERMINAL_STRATUM_RULE_ID = "fi.sv.effect_terminal_account.stratum.v1"
# This is an evidence-plane crosswalk only.  The FI scope resolver has already
# selected the live target; this rule permits the terminal account to join the
# source-model payload witness when that typed target moved chapters while
# retaining the same section/container leaf.
FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID = (
    "fi.sv.payload_binding.source_live_scope_crosswalk.v1"
)
# Evidence-plane precedence for a proved scoped source container versus a
# separate non-proving bare-leaf observation.  This never resolves a legal
# target or suppresses the bare-leaf residual.
FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID = (
    "fi.sv.payload_binding.scoped_proof_precedence.v1"
)
# A recovered uncovered-body operation has a second, coverage-owned payload
# witness at the same structural address as the ordinary source-model binding.
# This rule makes that typed recovery provenance the join discriminator; it is
# evidence-plane precedence only and never authorizes the recovered write.
FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID = (
    "fi.payload_binding.recovery_proof_precedence.v1"
)
# ``resolved_operations`` is normally the canonical source-backed occurrence
# stream, but a few FI lowering paths append typed legal operations after that
# stream has been materialised.  The current admitted family is the typed
# ``pure_kumotaan`` recovery seam; other late legal projections need their own
# source-backed witness before they may enter this account.  This rule names
# the conservative evidence-only crosswalk: an admitted legal operation is
# added only when its complete intrinsic ``(source, op_id, target)`` key is
# absent from the resolved stream.  It does not promote the operation to
# replay authority or infer a target.
FI_SV_TERMINAL_LEGAL_OPERATION_RECONCILIATION_RULE_ID = (
    "fi.sv.effect_terminal_account.legal_operation_reconciliation.v1"
)
# Evidence-only crosswalk for source effects that have no corresponding
# operation terminal.  The row is deliberately a contradiction/unresolved
# receipt; it never promotes an EffectRef into replay authority.
FI_SV_TERMINAL_SOURCE_EFFECT_RECONCILIATION_RULE_ID = (
    "fi.sv.effect_terminal_account.source_effect_reconciliation.v1"
)


def _wire_mapping(values: Mapping[str, object], *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(values, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


class FiSvEffectTerminalStatus(StrEnum):
    """Closed terminal statuses for one FI operation on the SV rail."""

    APPLIED_WITH_EXACT_SV_PAYLOAD = "APPLIED_WITH_EXACT_SV_PAYLOAD"
    APPLIED_PAYLOAD_FREE = "APPLIED_PAYLOAD_FREE"
    DECLARED_NOOP = "DECLARED_NOOP"
    BLOCKED_SV_SOURCE_MISSING = "BLOCKED_SV_SOURCE_MISSING"
    BLOCKED_TARGET_BINDING_MISSING = "BLOCKED_TARGET_BINDING_MISSING"
    BLOCKED_TARGET_BINDING_AMBIGUOUS = "BLOCKED_TARGET_BINDING_AMBIGUOUS"
    BLOCKED_PAYLOAD_MISSING = "BLOCKED_PAYLOAD_MISSING"
    BLOCKED_PAYLOAD_AMBIGUOUS = "BLOCKED_PAYLOAD_AMBIGUOUS"
    UNSUPPORTED_OPERATION_FAMILY = "UNSUPPORTED_OPERATION_FAMILY"
    TEMPORAL_BINDING_UNRESOLVED = "TEMPORAL_BINDING_UNRESOLVED"
    SOURCE_EXPRESSION_CONTRADICTION = "SOURCE_EXPRESSION_CONTRADICTION"


@dataclass(frozen=True, slots=True, order=True)
class _FiSvEffectTerminalStratumSortKey:
    """Typed ordering key for deterministic evidence-stratum projection."""

    action_family: str
    target_granularity: str
    source_decade: str
    payload_mode: str
    status: str


@dataclass(frozen=True, slots=True)
class FiSvEffectTerminalStratum:
    """One typed partition cell for the terminal occurrence account.

    ``payload_mode`` is intentionally the mode emitted by the terminal
    account (``exact_sv_payload``, ``payload_free``, ``missing`` or
    ``ambiguous``), not an inferred subtree-size claim.  A future source
    payload owner may add a true cardinality carrier without changing this
    conservative partition.
    """

    action_family: str
    target_granularity: str
    source_decade: str
    payload_mode: str
    status: FiSvEffectTerminalStatus
    count: int
    rule_id: str = FI_SV_EFFECT_TERMINAL_STRATUM_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "action_family",
            "target_granularity",
            "source_decade",
            "payload_mode",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.status) is not FiSvEffectTerminalStatus:
            raise TypeError("status must be FiSvEffectTerminalStatus")
        if type(self.count) is not int or self.count <= 0:
            raise ValueError("count must be a positive integer")

    def sort_key(self) -> _FiSvEffectTerminalStratumSortKey:
        return _FiSvEffectTerminalStratumSortKey(
            action_family=self.action_family,
            target_granularity=self.target_granularity,
            source_decade=self.source_decade,
            payload_mode=self.payload_mode,
            status=self.status.value,
        )

    def to_observation(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "action_family": self.action_family,
                "target_granularity": self.target_granularity,
                "source_decade": self.source_decade,
                "payload_mode": self.payload_mode,
                "status": self.status.value,
                "count": self.count,
            },
            path="FiSvEffectTerminalStratum.to_observation",
        )


def _source_decade(source_statute: str) -> str:
    """Return a display-only decade from a typed ``YYYY/n`` source id."""

    year, separator, _number = source_statute.partition("/")
    if separator and len(year) == 4 and year.isdecimal():
        return f"{year[:3]}0s"
    return "UNKNOWN"


def _terminal_target_granularity(row: "FiSvEffectTerminal") -> str:
    """Use only the typed target address for granularity; never parse labels."""

    if row.target_address is None or not row.target_address.path:
        return "UNRESOLVED"
    return row.target_address.leaf_kind() or "UNRESOLVED"


def summarize_fi_sv_effect_terminal_strata(
    terminals: Sequence["FiSvEffectTerminal"],
) -> tuple[FiSvEffectTerminalStratum, ...]:
    """Partition terminal rows by action, target, decade, payload mode, status."""

    counts: Counter[tuple[str, str, str, str, FiSvEffectTerminalStatus]] = Counter()
    for row in terminals:
        if type(row) is not FiSvEffectTerminal:
            raise TypeError("terminal strata require FiSvEffectTerminal rows")
        counts[
            (
                row.action_type,
                _terminal_target_granularity(row),
                _source_decade(row.source_statute),
                row.payload_mode,
                row.status,
            )
        ] += 1
    strata = tuple(
        FiSvEffectTerminalStratum(
            action_family=action_family,
            target_granularity=target_granularity,
            source_decade=source_decade,
            payload_mode=payload_mode,
            status=status,
            count=count,
        )
        for (
            action_family,
            target_granularity,
            source_decade,
            payload_mode,
            status,
        ), count in counts.items()
    )
    return tuple(sorted(strata, key=FiSvEffectTerminalStratum.sort_key))


@dataclass(frozen=True, slots=True)
class FiSvEffectTerminalCoverage:
    """Proof that the FI→SV effect occurrence inventory was closed exactly once.

    The counts are deliberately split by producer partition.  A bare
    ``len(rows)`` can look complete while a rejected canonical operation or an
    orphan apply audit has disappeared; the partition counts and intrinsic
    source/target keys make those accounting failures visible.
    """

    expected_occurrence_count: int
    terminal_row_count: int
    source_occurrence_count: int
    rejected_occurrence_count: int
    orphan_audit_count: int
    rejected_terminal_count: int
    orphan_terminal_count: int
    closed_status_count: int
    duplicate_source_keys: tuple[str, ...]
    duplicate_terminal_keys: tuple[str, ...]
    missing_source_keys: tuple[str, ...]
    complete: bool
    rule_id: str = FI_SV_EFFECT_TERMINAL_COVERAGE_RULE_ID
    # A closed partition of the terminal rows.  Keeping this alongside the
    # aggregate count prevents a run from looking complete while one status
    # family was accidentally omitted from the persisted evidence.
    status_counts: tuple[tuple[FiSvEffectTerminalStatus, int], ...] = ()
    # A multidimensional partition for root-cause triage.  The
    # ``status_counts`` partition remains the conservation proof; these cells
    # explain which action/target/source/payload strata make it up.
    stratum_counts: tuple[FiSvEffectTerminalStratum, ...] = ()
    # Source-effect inventory is a separate producer partition from canonical
    # operation occurrences.  An EffectRef may be operation-backed (and hence
    # share an operation terminal) or may be temporal/composed/unresolved; the
    # latter must have an explicit source-effect terminal row.
    source_effect_count: int = 0
    unaccounted_source_effect_count: int = 0
    duplicate_source_effect_ids: tuple[str, ...] = ()
    missing_source_effect_ids: tuple[str, ...] = ()
    # Extra apply-audit observations that match an expected occurrence.  The
    # terminal row is deliberately one-per-occurrence; repeated matching
    # audits therefore need their own conservation count rather than being
    # mistaken for a closed account.
    duplicate_audit_count: int = 0

    def __post_init__(self) -> None:
        for name in (
            "expected_occurrence_count",
            "terminal_row_count",
            "source_occurrence_count",
            "rejected_occurrence_count",
            "orphan_audit_count",
            "rejected_terminal_count",
            "orphan_terminal_count",
            "closed_status_count",
            "source_effect_count",
            "unaccounted_source_effect_count",
            "duplicate_audit_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if type(self.complete) is not bool:
            raise TypeError("complete must be bool")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("rule_id must be non-empty text")
        if self.unaccounted_source_effect_count > self.source_effect_count:
            raise ValueError(
                "unaccounted_source_effect_count cannot exceed source_effect_count"
            )
        previous_status = ""
        for status, count in self.status_counts:
            if type(status) is not FiSvEffectTerminalStatus:
                raise TypeError(
                    "status_counts keys must be FiSvEffectTerminalStatus values"
                )
            if type(count) is not int or count <= 0:
                raise ValueError("status_counts values must be positive integers")
            if status.value <= previous_status:
                raise ValueError("status_counts must be sorted and unique")
            previous_status = status.value
        if self.complete and sum(count for _, count in self.status_counts) != (
            self.terminal_row_count
        ):
            raise ValueError(
                "complete coverage requires status_counts to partition terminal rows"
            )
        previous_key: _FiSvEffectTerminalStratumSortKey | None = None
        for stratum in self.stratum_counts:
            if type(stratum) is not FiSvEffectTerminalStratum:
                raise TypeError("stratum_counts must contain typed stratum rows")
            key = stratum.sort_key()
            if previous_key is not None and key <= previous_key:
                raise ValueError("stratum_counts must be sorted and unique")
            previous_key = key
        if self.complete and self.stratum_counts and sum(
            stratum.count for stratum in self.stratum_counts
        ) != self.terminal_row_count:
            raise ValueError(
                "complete coverage requires stratum_counts to partition terminal rows"
            )

    def to_observation(self, *, source_statute: str) -> dict[str, WireValue]:
        """Project the proof into the evidence observation plane."""

        return _wire_mapping(
            {
                "kind": FI_SV_EFFECT_TERMINAL_COVERAGE_KIND,
                "source_statute": source_statute,
                "detail": {
                    "rule_id": self.rule_id,
                    "expected_occurrence_count": self.expected_occurrence_count,
                    "terminal_row_count": self.terminal_row_count,
                    "source_occurrence_count": self.source_occurrence_count,
                    "rejected_occurrence_count": self.rejected_occurrence_count,
                    "orphan_audit_count": self.orphan_audit_count,
                    "rejected_terminal_count": self.rejected_terminal_count,
                    "orphan_terminal_count": self.orphan_terminal_count,
                    "closed_status_count": self.closed_status_count,
                    "duplicate_source_keys": self.duplicate_source_keys,
                    "duplicate_terminal_keys": self.duplicate_terminal_keys,
                    "missing_source_keys": self.missing_source_keys,
                    "source_effect_count": self.source_effect_count,
                    "unaccounted_source_effect_count": self.unaccounted_source_effect_count,
                    "duplicate_source_effect_ids": self.duplicate_source_effect_ids,
                    "missing_source_effect_ids": self.missing_source_effect_ids,
                    "duplicate_audit_count": self.duplicate_audit_count,
                    "complete": self.complete,
                    "status_counts": {
                        status.value: count for status, count in self.status_counts
                    },
                    "stratum_counts": [
                        stratum.to_observation() for stratum in self.stratum_counts
                    ],
                },
            },
            path="FiSvEffectTerminalCoverage.to_observation",
        )


def aggregate_fi_sv_effect_terminal_strata(
    coverages: Sequence[FiSvEffectTerminalCoverage],
) -> tuple[FiSvEffectTerminalStratum, ...]:
    """Merge per-unit terminal strata for a passive bench evidence report."""

    counts: Counter[tuple[str, str, str, str, FiSvEffectTerminalStatus]] = Counter()
    for coverage in coverages:
        if type(coverage) is not FiSvEffectTerminalCoverage:
            raise TypeError("terminal stratum aggregation requires typed coverage rows")
        for stratum in coverage.stratum_counts:
            counts[
                (
                    stratum.action_family,
                    stratum.target_granularity,
                    stratum.source_decade,
                    stratum.payload_mode,
                    stratum.status,
                )
            ] += stratum.count
    return tuple(
        sorted(
            (
                FiSvEffectTerminalStratum(
                    action_family=action_family,
                    target_granularity=target_granularity,
                    source_decade=source_decade,
                    payload_mode=payload_mode,
                    status=status,
                    count=count,
                )
                for (
                    action_family,
                    target_granularity,
                    source_decade,
                    payload_mode,
                    status,
                ), count in counts.items()
            ),
            key=FiSvEffectTerminalStratum.sort_key,
        )
    )


class PayloadBindingJoinMode(StrEnum):
    """How the typed payload witness was joined to the FI target occurrence."""

    EXACT_TARGET = "EXACT_TARGET"
    SCOPED_SOURCE_CONTAINER = "SCOPED_SOURCE_CONTAINER"
    UNSCOPED_SOURCE_CONTAINER = "UNSCOPED_SOURCE_CONTAINER"
    SOURCE_SCOPE_RECONCILED = "SOURCE_SCOPE_RECONCILED"
    AMBIGUOUS = "AMBIGUOUS"


_PAYLOAD_ACTIONS = frozenset({"insert", "replace"})
_PAYLOAD_FREE_ACTIONS = frozenset({"repeal", "renumber", "move", "meta", "text_patch"})
_KNOWN_ACTIONS = _PAYLOAD_ACTIONS | _PAYLOAD_FREE_ACTIONS | frozenset({"heading_replace"})


@dataclass(frozen=True, slots=True)
class FiSvEffectTerminal:
    """One source-backed FI operation's terminal evidence row."""

    source_statute: str
    op_id: str
    action_type: str
    target_norm: str
    disposition: str
    status: FiSvEffectTerminalStatus
    payload_mode: str
    reason: str
    witness_rule_id: str = FI_SV_EFFECT_TERMINAL_RULE_ID
    # The bare ``target_norm`` is retained for compatibility with the apply
    # audit, but it is not a legal address.  Resolved occurrences carry their
    # typed full path here so comparison tooling never has to guess a chapter
    # or section from a bare label.
    target_address: LegalAddress | None = None
    payload_binding_status: PayloadRealizationBindingStatus | None = None
    payload_binding_relation: PayloadRealizationRelation | None = None
    payload_source_address: LegalAddress | None = None
    payload_binding_ref: str = ""
    payload_binding_join_mode: PayloadBindingJoinMode | None = None
    payload_binding_join_rule_id: str = ""
    # Non-empty only for a source-effect reconciliation row.  Operation rows
    # keep the historical intrinsic (source, op, target) identity; effect rows
    # use the typed EffectRef id so temporal/composed effects are not forced
    # through an invented operation id.
    effect_id: str = ""

    def __post_init__(self) -> None:
        for field_name in (
            "source_statute",
            "op_id",
            "action_type",
            "target_norm",
            "disposition",
            "payload_mode",
            "reason",
            "witness_rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.status) is not FiSvEffectTerminalStatus:
            raise TypeError("status must be FiSvEffectTerminalStatus")
        if self.target_address is not None and type(self.target_address) is not LegalAddress:
            raise TypeError("target_address must be LegalAddress or None")
        if self.payload_binding_status is not None and type(
            self.payload_binding_status
        ) is not PayloadRealizationBindingStatus:
            raise TypeError(
                "payload_binding_status must be PayloadRealizationBindingStatus or None"
            )
        if self.payload_binding_relation is not None and type(
            self.payload_binding_relation
        ) is not PayloadRealizationRelation:
            raise TypeError(
                "payload_binding_relation must be PayloadRealizationRelation or None"
            )
        if self.payload_source_address is not None and type(
            self.payload_source_address
        ) is not LegalAddress:
            raise TypeError(
                "payload_source_address must be LegalAddress or None"
            )
        if type(self.payload_binding_ref) is not str:
            raise TypeError("payload_binding_ref must be str")
        if type(self.payload_binding_join_rule_id) is not str:
            raise TypeError("payload_binding_join_rule_id must be str")
        if type(self.effect_id) is not str:
            raise TypeError("effect_id must be str")
        if self.payload_binding_join_mode is not None and type(
            self.payload_binding_join_mode
        ) is not PayloadBindingJoinMode:
            raise TypeError(
                "payload_binding_join_mode must be PayloadBindingJoinMode or None"
            )
        if len(self.reason) > 400:
            raise ValueError("reason must be at most 400 characters")

    def to_observation(self) -> dict[str, WireValue]:
        """Project the typed row into the replay evidence observation plane."""

        return _wire_mapping(
            {
                "kind": FI_SV_EFFECT_TERMINAL_KIND,
                "source_statute": self.source_statute,
                "detail": {
                    "rule_id": self.witness_rule_id,
                    "op_id": self.op_id,
                    "action_type": self.action_type,
                    "target_norm": self.target_norm,
                    "disposition": self.disposition,
                    "status": self.status.value,
                    "payload_mode": self.payload_mode,
                    "reason": self.reason,
                    "target_address": (
                        str(self.target_address) if self.target_address is not None else ""
                    ),
                    "payload_binding_status": (
                        self.payload_binding_status.value
                        if self.payload_binding_status is not None
                        else ""
                    ),
                    "payload_binding_relation": (
                        self.payload_binding_relation.value
                        if self.payload_binding_relation is not None
                        else ""
                    ),
                    "payload_source_address": (
                        str(self.payload_source_address)
                        if self.payload_source_address is not None
                        else ""
                    ),
                    "payload_binding_ref": self.payload_binding_ref,
                    "payload_binding_join_mode": (
                        self.payload_binding_join_mode.value
                        if self.payload_binding_join_mode is not None
                        else ""
                    ),
                    "payload_binding_join_rule_id": self.payload_binding_join_rule_id,
                    "effect_id": self.effect_id,
                },
            },
            path="FiSvEffectTerminal.to_observation",
        )


@dataclass(frozen=True, slots=True)
class _TerminalOccurrenceKey:
    """Typed intrinsic identity for one source-backed terminal occurrence."""

    source_statute: str
    op_id: str
    target_norm: str

    def as_string(self) -> str:
        return "\x1f".join((self.source_statute, self.op_id, self.target_norm))


@dataclass(frozen=True, slots=True)
class _TerminalOccurrence:
    """One typed source occurrence entering the terminal-account projection."""

    source_statute: str
    op_id: str
    action_type: str
    payload_present: bool
    target_norm: str
    target_address: LegalAddress | None
    reconciliation_rule_id: str = ""

    @property
    def key(self) -> _TerminalOccurrenceKey:
        return _TerminalOccurrenceKey(
            source_statute=self.source_statute,
            op_id=self.op_id,
            target_norm=self.target_norm,
        )


def _action_name(operation: LegalOperation) -> str:
    return str(operation.action.value).strip().lower()


def _resolved_action_name(operation: ResolvedOp) -> str:
    return str(operation.resolved_action_type.value).strip().lower()


_TEMPORAL_EFFECT_RULE = TEMPORAL_EFFECT_RULE_ID


def _effect_target_matches_operation(
    effect: EffectRef,
    occurrence: "_TerminalOccurrence",
) -> bool:
    """Join an EffectRef to an already-typed operation occurrence.

    The source provision span is the producer-owned operation discriminator;
    the target comparison is structural and permits only the late target facet
    enrichment used by ``ResolvedOp``.  No rendered label or live-tree search
    participates in this evidence crosswalk.
    """

    source_provision = effect.source_provision
    if source_provision is None or not source_provision.span_id:
        return False
    if effect.source_instrument.instrument_id != occurrence.source_statute:
        return False
    if source_provision.span_id != occurrence.op_id:
        return False
    effect_target = _canonical_target_address(effect.target_address)
    occurrence_target = occurrence.target_address
    if effect_target is None or occurrence_target is None:
        return effect_target is None and occurrence_target is None
    if effect_target.path != occurrence_target.path:
        return False
    # The resolved operation may carry a typed heading/intro facet that is not
    # repeated in the source-effect target.  The structural path remains the
    # exact subject; a conflicting explicit facet is not a match.
    return effect_target.special in {None, occurrence_target.special}


def _effect_matches_legal_operation(
    effect: EffectRef,
    operation: LegalOperation,
) -> bool:
    """Join a source effect to the producer's canonical LegalOperation.

    The canonical operation is the authoritative source-span crosswalk when a
    later resolved-op projection deliberately normalizes its operation id.
    This is still an evidence join: it does not select a target or mutate the
    operation stream.
    """

    source_provision = effect.source_provision
    source = operation.source
    if source_provision is None or not source_provision.span_id or source is None:
        return False
    if effect.source_instrument.instrument_id != source.statute_id:
        return False
    if source_provision.span_id != operation.op_id:
        return False
    effect_target = _canonical_target_address(effect.target_address)
    operation_target = _canonical_target_address(operation.target)
    if effect_target is None or operation_target is None:
        return effect_target is None and operation_target is None
    if effect_target.path != operation_target.path:
        return False
    return effect_target.special in {None, operation_target.special}


def _source_effect_terminal_status(effect: EffectRef) -> tuple[
    FiSvEffectTerminalStatus, str
]:
    """Choose a conservative status for an unjoined typed source effect."""

    source_provision = effect.source_provision
    rule_id = source_provision.rule_id if source_provision is not None else ""
    if rule_id == _TEMPORAL_EFFECT_RULE:
        return (
            FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED,
            "typed temporal source effect has no matching operation or lifecycle terminal",
        )
    return (
        FiSvEffectTerminalStatus.UNSUPPORTED_OPERATION_FAMILY,
        "typed source effect has no matching operation terminal or supported lifecycle family",
    )


def _canonical_target_address(address: LegalAddress | None) -> LegalAddress | None:
    """Accept only an already-canonical FI live-tree address.

    Structural spelling repair belongs to the owning source parser.  A terminal
    account is downstream of that typed waist, so accepting ``chapter:7kap``
    here and normalizing it would hide a representation regression.  Keep the
    target unresolved instead; the source-shaped value remains available only
    in the upstream finding/source witness.
    """

    if address is None:
        return None
    canonical = canonical_structural_address(address)
    return address if canonical == address else None


def _resolved_operation_target_address(
    operation: ResolvedOp,
) -> LegalAddress | None:
    """Return the resolved target with its typed late-waist facet attached.

    Some FI apply paths retain the structural host in
    ``resolved_target_address`` while carrying ``otsikko``/``johd`` in the
    late-waist ``effective_target_special`` field.  The two fields are one
    typed target identity, not competing targets.  Enrich the already
    resolved host here so evidence joins use the same ``LegalAddress`` shape
    as apply audits; never infer a facet from prose or a rendered path.
    """

    address = _canonical_target_address(operation.resolved_target_address)
    if address is None or address.special is not None:
        return address
    token = str(operation.effective_target_special or "").strip()
    if not token:
        return address
    facet = facet_for_legacy_target_special(token)
    if facet is None:
        return None
    return LegalAddress(
        path=address.path,
        special=facet,
        ordinals=address.ordinals,
        root=address.root,
    )


@dataclass(frozen=True, slots=True)
class _PayloadBindingEvidence:
    """Typed projection of one acquisition binding finding."""

    status: PayloadRealizationBindingStatus
    relation: PayloadRealizationRelation
    source_address: LegalAddress | None
    binding_ref: str
    join_mode: PayloadBindingJoinMode
    join_rule_id: str = ""


@dataclass(frozen=True, slots=True)
class _PayloadBindingCandidateRecord:
    """Pre-decoded source binding finding for terminal-account joins."""

    legal_target: LegalAddress
    status: PayloadRealizationBindingStatus
    relation: PayloadRealizationRelation
    source_address: LegalAddress | None
    binding_ref: str
    recovery_rule_id: str


def _payload_binding_candidate_record(
    finding: Finding,
) -> _PayloadBindingCandidateRecord | None:
    """Decode one payload finding once before per-operation joins."""

    detail = finding.detail
    if not isinstance(detail, Mapping):
        return None
    detail = phase_detail_nested_mapping(detail, "detail")
    legal_target = _detail_address(detail.get("legal_target_path"))
    if legal_target is None:
        return None
    source_address = _detail_address(detail.get("payload_source_address_path"))
    try:
        status = next(
            item
            for item in PayloadRealizationBindingStatus
            if item.value == detail.get("binding_status")
        )
        relation = next(
            item
            for item in PayloadRealizationRelation
            if item.value == detail.get("relation")
        )
    except StopIteration:
        return None
    return _PayloadBindingCandidateRecord(
        legal_target=legal_target,
        status=status,
        relation=relation,
        source_address=source_address,
        binding_ref=str(detail.get("binding_ref") or "").strip(),
        recovery_rule_id=str(detail.get("recovery_rule_id") or "").strip(),
    )


_UNIQUE_SECTION_SCOPE_REWRITE_TAG = "chapter_scope_stripped_unique_section"
_BASE_IDENTITY_SCOPE_TAGS = frozenset(
    {
        "chapter_scope_from_base_unique_section",
        "chapter_scope_from_base_unique_descendant",
    }
)


def _scope_reconciled_source_alias(
    *,
    source_address: LegalAddress | None,
    target_address: LegalAddress,
    resolved_operation: ResolvedOp | None,
) -> bool:
    """Prove one source-surface scope alias from the typed FI lowering witness.

    FI's ClauseAST can own a source-body section under one chapter while the
    live target resolver places the same unique section under another chapter.
    The payload binding remains source-shaped; this helper only joins that
    evidence to the already-resolved operation.  It accepts the named unique
    rewrite and immutable-base scope witnesses, including descendant targets;
    it never relabels a target or searches rendered text.
    """

    if source_address is None or resolved_operation is None:
        return False
    scope = resolved_operation.resolved_scope_confidence
    if scope is None:
        return False
    if scope.tag == _UNIQUE_SECTION_SCOPE_REWRITE_TAG:
        if scope.source is not ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE:
            return False
    elif scope.tag in _BASE_IDENTITY_SCOPE_TAGS:
        if scope.source is not ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY:
            return False
    else:
        return False
    resolved_target = _canonical_target_address(
        resolved_operation.resolved_target_address
    )
    if resolved_target != target_address:
        return False

    # Compare body identity separately from enclosing scope.  A source-model
    # binding owns a container (normally ``section:N``), while a descendant
    # operation may target ``section:N/subsection:M``.  The source body must be
    # an exact prefix of the target body; extra target descendants are already
    # owned by the FI operation and do not authorize any sibling.
    source_body = tuple(
        pair for pair in source_address.path if pair[0] not in {"part", "chapter"}
    )
    target_body = tuple(
        pair for pair in target_address.path if pair[0] not in {"part", "chapter"}
    )
    if not source_body or target_body[: len(source_body)] != source_body:
        return False

    source_scope = tuple(
        pair for pair in source_address.path if pair[0] in {"part", "chapter"}
    )
    target_scope = tuple(
        pair for pair in target_address.path if pair[0] in {"part", "chapter"}
    )
    if len(source_scope) != len(target_scope) or not source_scope:
        return False
    differing_scope_kinds: list[str] = []
    for source_step, target_step in zip(
        source_scope, target_scope, strict=True
    ):
        source_kind, source_label = source_step
        target_kind, target_label = target_step
        if source_kind != target_kind:
            return False
        if source_label == target_label:
            continue
        if source_kind not in {"part", "chapter"}:
            return False
        differing_scope_kinds.append(source_kind)
    # The current FI scope crosswalk is specifically a unique chapter-section
    # relation.  Keep part identity intact; a future broader crosswalk must
    # earn its own typed witness and rule.
    return differing_scope_kinds == ["chapter"]


def _detail_address(value: object) -> LegalAddress | None:
    """Read a typed path witness without parsing a rendered address string."""

    if not isinstance(value, tuple):
        return None
    path: list[tuple[str, str]] = []
    for step in value:
        if not isinstance(step, tuple) or len(step) != 2:
            return None
        kind, label = step
        if type(kind) is not str or type(label) is not str:
            return None
        if not kind.strip() or not label.strip():
            return None
        path.append((kind, label))
    if not path:
        return None
    address = LegalAddress(path=tuple(path))
    canonical = canonical_structural_address(address)
    return address if canonical == address else None


def _binding_subject_is_exact(
    binding_address: LegalAddress,
    target_address: LegalAddress,
) -> bool:
    """Treat a heading facet as the same typed container subject.

    Binding findings carry the structural container path and deliberately do
    not repeat its facet. A heading operation therefore has the same subject
    path as the proved payload binding; descendants must not compete with that
    exact container witness.
    """

    if binding_address == target_address:
        return True
    return (
        target_address.special is FacetKind.HEADING
        and target_address.root is None
        and not target_address.ordinals
        and binding_address.root == target_address.root
        and not binding_address.ordinals
        and binding_address.path == target_address.path
    )


def _payload_binding_evidence(
    findings: Sequence[Finding],
    *,
    source_statute: str,
    target_address: LegalAddress | None,
    resolved_operation: ResolvedOp | None = None,
    indexed_candidates: Sequence[_PayloadBindingCandidateRecord] | None = None,
) -> _PayloadBindingEvidence | None:
    """Join one binding observation to one typed operation target.

    The join is exact-subject only: a missing target or multiple candidates is
    unresolved, never selected by list order or a rendered-label suffix.
    """

    if target_address is None:
        return None
    candidates: list[tuple[LegalAddress, _PayloadBindingEvidence, str]] = []
    if indexed_candidates is None:
        decoded_candidates = tuple(
            candidate
            for finding in findings
            if finding.kind == "SOURCE.EXPRESSION_PAYLOAD_BINDING"
            and (not finding.source_statute or finding.source_statute == source_statute)
            for candidate in (_payload_binding_candidate_record(finding),)
            if candidate is not None
        )
    else:
        decoded_candidates = indexed_candidates
    for candidate in decoded_candidates:
        legal_target = candidate.legal_target
        source_address = candidate.source_address
        subject_exact = _binding_subject_is_exact(legal_target, target_address)
        exact_or_prefix = (
            subject_exact
            or legal_target.has_path_prefix(target_address)
            or target_address.has_path_prefix(legal_target)
        )
        # The FI ClauseAST intentionally keeps a bare section leaf when the
        # enclosing chapter is supplied by the parsed source-body wrapper or
        # by the live target resolver.  A unique, already-typed binding for
        # that unscoped source container may therefore witness a scoped replay
        # occurrence, but only as a suffix match.  Do not broaden a scoped
        # source binding or search rendered labels: duplicate unscoped
        # containers remain ambiguous below.
        unscoped_container = (
            not any(kind in {"part", "chapter"} for kind, _label in legal_target.path)
            and any(kind in {"part", "chapter"} for kind, _label in target_address.path)
            and any(
                target_address.path[index : index + len(legal_target.path)]
                == legal_target.path
                for index in range(
                    len(target_address.path) - len(legal_target.path) + 1
                )
            )
        )
        source_scope_reconciled = _scope_reconciled_source_alias(
            source_address=legal_target,
            target_address=target_address,
            resolved_operation=resolved_operation,
        )
        if not exact_or_prefix and not unscoped_container and not source_scope_reconciled:
            continue
        candidates.append(
            (
                legal_target,
                _PayloadBindingEvidence(
                    status=candidate.status,
                    relation=candidate.relation,
                    source_address=source_address,
                    binding_ref=candidate.binding_ref,
                    join_mode=(
                        PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
                        if source_scope_reconciled
                        else (
                            PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
                            if unscoped_container and not exact_or_prefix
                            else (
                                PayloadBindingJoinMode.SCOPED_SOURCE_CONTAINER
                                if exact_or_prefix and not subject_exact
                                else PayloadBindingJoinMode.EXACT_TARGET
                            )
                        )
                    ),
                    join_rule_id=(
                        FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID
                        if source_scope_reconciled
                        else ""
                    ),
                ),
                candidate.recovery_rule_id,
            )
        )

    # Uncovered-body recovery emits a second, coverage-owned binding for the
    # same FI section that the ordinary source-model inventory also exposes.
    # The recovery recognizer is already a typed carrier on the resolved op,
    # and the binding finding carries the same named recovery rule.  Restrict
    # this evidence join to that exact recovery subject; if its witness is
    # absent or duplicated, preserve the ambiguity instead of falling back to
    # the ordinary binding or list order.
    if resolved_operation is not None and resolved_operation.uses_uncovered_body_recovery:
        recovery_candidates = [
            evidence
            for _address, evidence, recovery_rule_id in candidates
            if recovery_rule_id == FI_RECOVERY_UNCOVERED_BODY_RULE_ID
        ]
        if len(recovery_candidates) == 1:
            selected = recovery_candidates[0]
            return _PayloadBindingEvidence(
                status=selected.status,
                relation=selected.relation,
                source_address=selected.source_address,
                binding_ref=selected.binding_ref,
                join_mode=selected.join_mode,
                join_rule_id=FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID,
            )
        if len(recovery_candidates) > 1:
            return _PayloadBindingEvidence(
                status=PayloadRealizationBindingStatus.AMBIGUOUS,
                relation=PayloadRealizationRelation.AMBIGUOUS,
                source_address=None,
                binding_ref="",
                join_mode=PayloadBindingJoinMode.AMBIGUOUS,
                join_rule_id=FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID,
            )
        return None

    # A container binding is valid evidence for a container-only projection
    # (notably a heading operation), but it must not shadow a more specific
    # binding owned by the exact operation target.  The previous prefix-only
    # join made a child operation ambiguous whenever its source model also
    # emitted both the containing chapter and section bindings.  This is an
    # evidence-plane join, not a target resolver: exact subject wins, then the
    # nearest typed ancestor/descendant subject wins; ties remain ambiguous.
    exact = [
        evidence
        for address, evidence, _recovery_rule_id in candidates
        if _binding_subject_is_exact(address, target_address)
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return _PayloadBindingEvidence(
            status=PayloadRealizationBindingStatus.AMBIGUOUS,
            relation=PayloadRealizationRelation.AMBIGUOUS,
            source_address=None,
            binding_ref="",
            join_mode=PayloadBindingJoinMode.AMBIGUOUS,
        )
    reconciled = [
        evidence
        for _address, evidence, _recovery_rule_id in candidates
        if evidence.join_mode is PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
    ]
    if len(reconciled) == 1:
        return reconciled[0]
    if len(reconciled) > 1:
        return _PayloadBindingEvidence(
            status=PayloadRealizationBindingStatus.AMBIGUOUS,
            relation=PayloadRealizationRelation.AMBIGUOUS,
            source_address=None,
            binding_ref="",
            join_mode=PayloadBindingJoinMode.AMBIGUOUS,
        )
    unscoped = [
        evidence
        for _address, evidence, _recovery_rule_id in candidates
        if evidence.join_mode is PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
    ]
    # A unique proved bare leaf remains the most specific source subject, as
    # before.  A bare leaf that is itself ambiguous or contradictory must not
    # shadow a proved scoped container for the same target occurrence: the
    # bare observation belongs to a different, unscoped FI effect target and
    # its residual remains visible in the findings ledger.
    if len(unscoped) == 1 and unscoped[0].status is PayloadRealizationBindingStatus.PROVED:
        return unscoped[0]
    if len(unscoped) > 1:
        return _PayloadBindingEvidence(
            status=PayloadRealizationBindingStatus.AMBIGUOUS,
            relation=PayloadRealizationRelation.AMBIGUOUS,
            source_address=None,
            binding_ref="",
            join_mode=PayloadBindingJoinMode.AMBIGUOUS,
        )
    scoped_proved = [
        (address, evidence)
        for address, evidence, _recovery_rule_id in candidates
        if evidence.join_mode is PayloadBindingJoinMode.SCOPED_SOURCE_CONTAINER
        and evidence.status is PayloadRealizationBindingStatus.PROVED
    ]
    if scoped_proved:
        # Prefer the nearest proved scoped source container over one
        # non-proving bare-leaf candidate.  Multiple equally-near scoped
        # proofs remain ambiguous; Python/list order is never a precedence
        # rule for legal evidence.
        deepest = max(len(address.path) for address, _evidence in scoped_proved)
        nearest = [
            evidence
            for address, evidence in scoped_proved
            if len(address.path) == deepest
        ]
        if len(nearest) == 1:
            selected = nearest[0]
            return _PayloadBindingEvidence(
                status=selected.status,
                relation=selected.relation,
                source_address=selected.source_address,
                binding_ref=selected.binding_ref,
                join_mode=selected.join_mode,
                join_rule_id=FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID,
            )
        return _PayloadBindingEvidence(
            status=PayloadRealizationBindingStatus.AMBIGUOUS,
            relation=PayloadRealizationRelation.AMBIGUOUS,
            source_address=None,
            binding_ref="",
            join_mode=PayloadBindingJoinMode.AMBIGUOUS,
        )
    if len(unscoped) == 1:
        return unscoped[0]
    prefix = [
        (address, evidence)
        for address, evidence, _recovery_rule_id in candidates
        if address != target_address
    ]
    if prefix:
        # A source model commonly emits one binding per body container.  A
        # subsection operation therefore has both a chapter and section
        # ancestor candidate.  The longest typed subject is the closest
        # source witness; selecting it is deterministic and does not broaden
        # the legal target.  Multiple candidates at that same specificity are
        # still an ambiguity and must remain blocking.
        deepest = max(len(address.path) for address, _evidence in prefix)
        nearest = [
            evidence
            for address, evidence in prefix
            if len(address.path) == deepest
        ]
        if len(nearest) == 1:
            return nearest[0]
        return _PayloadBindingEvidence(
            status=PayloadRealizationBindingStatus.AMBIGUOUS,
            relation=PayloadRealizationRelation.AMBIGUOUS,
            source_address=None,
            binding_ref="",
            join_mode=PayloadBindingJoinMode.AMBIGUOUS,
        )
    return None


def _binding_terminal_status(
    evidence: _PayloadBindingEvidence,
) -> tuple[FiSvEffectTerminalStatus, str, str]:
    """Map a non-proved binding to a closed terminal disposition."""

    if evidence.status is PayloadRealizationBindingStatus.MISSING:
        return (
            FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
            "typed payload binding is missing",
            "missing",
        )
    if evidence.status is PayloadRealizationBindingStatus.AMBIGUOUS:
        return (
            FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
            "typed payload binding is ambiguous",
            "ambiguous",
        )
    if evidence.status is PayloadRealizationBindingStatus.CONTRADICTION:
        return (
            FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
            "typed payload binding contradicts the FI effect target",
            "contradictory",
        )
    return (
        FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
        "typed payload binding remains unresolved",
        "unknown",
    )


def _resolved_payload_present(operation: ResolvedOp) -> bool:
    """Return whether the canonical resolved op owns a source payload subtree."""

    return (
        operation.muutos_ir is not None
        or operation.cross_ir is not None
        or operation.amend_sub_ir is not None
        # Recovery lowering keeps the same typed payload on the neutral
        # LegalOperation carried by the compatibility shell.  A few recovery
        # families intentionally leave the late-waist IR slots empty while the
        # ``lo.payload`` carrier is still the source-owned subtree consumed by
        # replay.  Do not mistake that representation split for a missing
        # payload (or re-scan source text to recover one).
        or (operation.op.lo is not None and operation.op.lo.payload is not None)
    )


def _observation_detail(observation: Mapping[str, object]) -> Mapping[str, object]:
    nested = observation.get("detail")
    if isinstance(nested, Mapping):
        return cast(Mapping[str, object], nested)
    return observation


@dataclass(frozen=True, slots=True)
class _TerminalFindingIndex:
    """Immutable lookup view over the evidence ledger.

    The terminal account consumes findings as evidence only.  Its predicates
    used to rescan the complete ledger for every operation, which made the
    projection quadratic on amendment-heavy statutes.  This index preserves
    the existing wildcard-source semantics while making each operation lookup
    proportional to the findings that actually mention that operation.
    """

    by_operation: Mapping[tuple[str, str], tuple[Finding, ...]]
    by_source: Mapping[str, tuple[Finding, ...]]
    payload_bindings_by_source: Mapping[str, tuple[Finding, ...]]
    payload_candidates_by_source: Mapping[
        str, tuple["_PayloadBindingCandidateRecord", ...]
    ]

    @classmethod
    def build(cls, findings: Sequence[Finding]) -> "_TerminalFindingIndex":
        by_operation: dict[tuple[str, str], list[Finding]] = {}
        by_source: dict[str, list[Finding]] = {}
        payload_bindings_by_source: dict[str, list[Finding]] = {}
        payload_candidates_by_source: dict[
            str, list[_PayloadBindingCandidateRecord]
        ] = {}
        for finding in findings:
            source = finding.source_statute or ""
            by_source.setdefault(source, []).append(finding)
            if finding.kind == "SOURCE.EXPRESSION_PAYLOAD_BINDING":
                payload_bindings_by_source.setdefault(source, []).append(finding)
                candidate = _payload_binding_candidate_record(finding)
                if candidate is not None:
                    payload_candidates_by_source.setdefault(source, []).append(candidate)
            detail = finding.detail
            if not isinstance(detail, Mapping):
                continue
            detail = phase_detail_nested_mapping(detail, "detail")
            op_id = str(detail.get("op_id") or detail.get("unit_id") or "")
            if op_id:
                by_operation.setdefault((source, op_id), []).append(finding)
        return cls(
            by_operation={key: tuple(value) for key, value in by_operation.items()},
            by_source={key: tuple(value) for key, value in by_source.items()},
            payload_bindings_by_source={
                key: tuple(value) for key, value in payload_bindings_by_source.items()
            },
            payload_candidates_by_source={
                key: tuple(value) for key, value in payload_candidates_by_source.items()
            },
        )

    def for_operation(self, *, source_statute: str, op_id: str) -> tuple[Finding, ...]:
        exact = (self.by_operation[(source_statute, op_id)] if (source_statute, op_id) in self.by_operation else ())
        wildcard = (self.by_operation[("", op_id)] if ("", op_id) in self.by_operation else ())
        return exact + wildcard

    def for_source(self, source_statute: str) -> tuple[Finding, ...]:
        return (self.by_source[source_statute] if source_statute in self.by_source else ()) + (self.by_source[""] if "" in self.by_source else ())

    def payload_bindings_for_source(self, source_statute: str) -> tuple[Finding, ...]:
        return (self.payload_bindings_by_source[source_statute] if source_statute in self.payload_bindings_by_source else ()) + (self.payload_bindings_by_source[""] if "" in self.payload_bindings_by_source else ())

    def payload_candidates_for_source(
        self, source_statute: str
    ) -> tuple["_PayloadBindingCandidateRecord", ...]:
        return (self.payload_candidates_by_source[source_statute] if source_statute in self.payload_candidates_by_source else ()) + (self.payload_candidates_by_source[""] if "" in self.payload_candidates_by_source else ())


def _finding_mentions_op(finding: Finding, *, source_statute: str, op_id: str) -> bool:
    if finding.source_statute and finding.source_statute != source_statute:
        return False
    detail = finding.detail
    if not isinstance(detail, Mapping):
        return False
    detail = phase_detail_nested_mapping(detail, "detail")
    return str(detail.get("op_id") or detail.get("unit_id") or "") == op_id


def _binding_ambiguous(findings: Sequence[Finding], *, source_statute: str, op_id: str) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and (
            "AMBIGUOUS" in finding.kind.upper()
            or "AMBIGUOUS" in _finding_signal_text(finding)
        )
        for finding in findings
    )


def _payload_ambiguous(findings: Sequence[Finding], *, source_statute: str, op_id: str) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and "PAYLOAD" in _finding_signal_text(finding)
        and "AMBIGU" in _finding_signal_text(finding)
        for finding in findings
    )


_FINDING_SIGNAL_FIELDS = (
    "code",
    "reason_code",
    "reason",
    "message",
    "diagnostic_id",
)


def _finding_signal_text(finding: Finding) -> str:
    """Return the typed diagnostic signals used by terminal classification.

    ``Finding.detail`` is frozen at the phase boundary.  Its representation is
    intentionally opaque, so stringifying the mapping loses every signal and
    leaves a payload-bearing failed operation looking ambiguous by accident.
    Read only the named diagnostic fields; this is an evidence projection and
    never a parser for rendered detail or source prose.
    """

    detail = finding.detail
    if not isinstance(detail, Mapping):
        return finding.kind.upper()
    nested = phase_detail_nested_mapping(detail, "detail")
    signals: list[str] = [finding.kind]
    for mapping in (detail, nested):
        for field_name in _FINDING_SIGNAL_FIELDS:
            value = mapping.get(field_name)
            if isinstance(value, str):
                signals.append(value)
    return " ".join(signals).upper()


def _canonical_target_address_from_detail(
    detail: Mapping[str, object],
) -> LegalAddress | None:
    """Build the rejected candidate's address from typed scope fields.

    Rejected operations have no ``ResolvedOp`` (and therefore no late-waist
    address), but their constraint finding carries the explicit target scope.
    This is a projection of those fields, not a parse of the human description.
    A missing section/part/chapter is deliberately left unresolved.
    """

    raw_special = str(detail.get("target_special") or "").strip()
    special = _audit_target_facet(detail)
    # A non-empty legacy facet is load-bearing identity.  Do not silently
    # project an unknown token as an ordinary structural target; that would
    # make a facet audit join a host operation and hide a source/schema drift.
    if raw_special and special is None:
        return None

    # An occupied-slot finding can carry the exact live path selected by the
    # apply executor.  Prefer that typed witness over source scope columns:
    # the latter intentionally omit a chapter for an unscoped FI reference,
    # while the apply lookup has already proved which occurrence was touched.
    occupied_path = _detail_address(detail.get("occupied_target_address_path"))
    if occupied_path is not None and all(
        kind in {"chapter", "section", "subsection", "item", "subitem"}
        for kind, _label in occupied_path.path
    ):
        if special is None:
            return occupied_path
        return LegalAddress(
            path=occupied_path.path,
            special=special,
            ordinals=occupied_path.ordinals,
            root=occupied_path.root,
        )

    unit_kind = str(detail.get("target_unit_kind") or "section").strip().lower()
    if unit_kind not in {"section", "chapter", "part"}:
        return None
    path: list[tuple[str, str]] = []

    def append(kind: str, key: str) -> None:
        raw = str(detail.get(key) or "").strip()
        if not raw:
            return
        # Do not normalize source-shaped labels at this late projection seam.
        # ``target_chapter=7kap`` is an upstream surface witness, not a valid
        # terminal address.  The owning FI parser must have emitted ``7``.
        path.append((kind, raw))

    append("part", "target_part")
    append("chapter", "target_chapter")
    if unit_kind == "part":
        if not any(kind == "part" for kind, _ in path):
            raw_part = str(
                detail.get("target_section") or detail.get("target_norm") or ""
            ).strip()
            if raw_part:
                path.append(("part", raw_part))
    elif unit_kind == "chapter":
        if not any(kind == "chapter" for kind, _ in path):
            raw_chapter = str(
                detail.get("target_section") or detail.get("target_norm") or ""
            ).strip()
            if raw_chapter:
                path.append(("chapter", raw_chapter))
    else:
        raw_section = str(
            detail.get("target_section") or detail.get("target_norm") or ""
        ).strip()
        if raw_section:
            path.append(("section", raw_section))
        append("subsection", "target_subsection")
        if not any(kind == "subsection" for kind, _ in path):
            append("subsection", "target_paragraph")
        append("item", "target_item")
    address = LegalAddress(path=tuple(path), special=special) if path else None
    canonical = canonical_structural_address(address)
    return address if canonical == address else None


def _audit_target_facet(detail: Mapping[str, object]) -> FacetKind | None:
    """Project the FI apply audit's legacy facet token into core identity.

    ``ResolvedOp.resolved_target_address`` already carries ``FacetKind``.  The
    apply audit predates that typed address and stores the FI lowering token;
    this is the one evidence-plane adapter between the two representations.
    Unknown non-empty tokens deliberately return ``None`` so the caller can
    keep the audit unresolved rather than joining it to the host address.
    """

    token = str(detail.get("target_special") or "").strip()
    if not token:
        return None
    return facet_for_legacy_target_special(token)


def _audit_target_identity(detail: Mapping[str, object]) -> str:
    """Return the canonical target identity carried by an apply audit.

    One source operation may intentionally lower to several target occurrences
    (for example a single Finnish named-row clause replacing four table rows).
    ``op_id`` is the operation identity, not the occurrence identity.  Audits
    therefore join on the typed target path as well; treating repeated
    ``(source_statute, op_id)`` as a duplicate would turn valid multi-target
    effects into Swedish target-binding failures.
    """
    raw_special = str(detail.get("target_special") or "").strip()
    if raw_special and _audit_target_facet(detail) is None:
        return "<unbound-target>"
    address = _canonical_target_address_from_detail(detail)
    if address is not None:
        return str(address)
    target_norm = str(detail.get("target_norm") or "").strip()
    if target_norm:
        unit_kind = str(detail.get("target_unit_kind") or "section").strip().lower()
        if unit_kind in {"section", "chapter", "part"}:
            # A legacy audit without a typed path may still be joined only
            # when its scalar target is already at the canonical waist.  Do
            # not normalize ``chapter:7kap`` here: this helper is downstream
            # of FI target ownership, and a source-shaped scalar must remain
            # an unmatched/contradictory audit witness.
            candidate = LegalAddress(path=((unit_kind, target_norm),))
            if canonical_structural_address(candidate) != candidate:
                return "<unbound-target>"
            return str(candidate)
    return "<unbound-target>"


def _source_occurrence_keys(
    *,
    legal_operations: Sequence[LegalOperation],
    resolved_operations: Sequence[ResolvedOp],
) -> tuple[str, ...]:
    """Return intrinsic keys for the producer-owned source occurrence stream."""

    return tuple(
        occurrence.key.as_string()
        for occurrence in _terminal_occurrences(
            legal_operations=legal_operations,
            resolved_operations=resolved_operations,
        )
    )


def _terminal_occurrences(
    *,
    legal_operations: Sequence[LegalOperation],
    resolved_operations: Sequence[ResolvedOp],
) -> tuple[_TerminalOccurrence, ...]:
    """Build the closed, typed source occurrence inventory for terminal rows.

    Resolved operations remain the primary owner.  When a later FI lowering
    seam appends a legal operation that has no matching resolved occurrence,
    retain that operation as a blocking terminal row instead of silently
    dropping it.  The exact intrinsic key is the only admission test; no
    operation id, ordinal, or rendered text is used as a fallback identity.
    """

    occurrences: list[_TerminalOccurrence] = []
    resolved_keys: set[_TerminalOccurrenceKey] = set()
    for operation in resolved_operations:
        source_ref = operation.resolved_op_source
        source_statute = (
            operation.resolved_source_statute
            or (source_ref.statute_id if source_ref is not None else "")
            or "<unbound-source>"
        )
        op_id = str(operation.op_id or "").strip() or "<unbound-op>"
        target = _resolved_operation_target_address(operation)
        target_norm = (
            str(target) if target is not None else operation.target_norm or "<unbound-target>"
        )
        occurrence = _TerminalOccurrence(
            source_statute=source_statute,
            op_id=op_id,
            action_type=_resolved_action_name(operation),
            payload_present=_resolved_payload_present(operation),
            target_norm=target_norm,
            target_address=target,
        )
        occurrences.append(occurrence)
        resolved_keys.add(occurrence.key)

    if not resolved_operations:
        for operation in legal_operations:
            if operation.op_id.startswith("snapshot_"):
                continue
            source = operation.source
            source_statute = (
                source.statute_id
                if source is not None and source.statute_id
                else "<unbound-source>"
            )
            op_id = str(operation.op_id or "").strip() or "<unbound-op>"
            target = _canonical_target_address(operation.target)
            occurrences.append(
                _TerminalOccurrence(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=_action_name(operation),
                    payload_present=operation.payload is not None,
                    target_norm=str(target) if target is not None else "<unbound-target>",
                    target_address=target,
                )
            )
        return tuple(occurrences)

    for operation in legal_operations:
        if operation.op_id.startswith("snapshot_") or _is_timeline_projection_operation(
            operation
        ) or not _is_admitted_recovery_operation(operation):
            continue
        source = operation.source
        source_statute = (
            source.statute_id
            if source is not None and source.statute_id
            else "<unbound-source>"
        )
        op_id = str(operation.op_id or "").strip() or "<unbound-op>"
        target = _canonical_target_address(operation.target)
        occurrence = _TerminalOccurrence(
            source_statute=source_statute,
            op_id=op_id,
            action_type=_action_name(operation),
            payload_present=operation.payload is not None,
            target_norm=str(target) if target is not None else "<unbound-target>",
            target_address=target,
            reconciliation_rule_id=(
                FI_SV_TERMINAL_LEGAL_OPERATION_RECONCILIATION_RULE_ID
            ),
        )
        if occurrence.key not in resolved_keys:
            occurrences.append(occurrence)
    return tuple(occurrences)


def _is_timeline_projection_operation(operation: LegalOperation) -> bool:
    """Identify typed timeline-export rows that are not source occurrences.

    ``replay_history_emission`` stamps exact ancestor/descendant rows with a
    ``fi.timeline.exact_*`` witness.  In older export rows that witness was
    not threaded onto the neutral ``LegalOperation`` shell, so the two stable
    generated timeline ids are accepted as a compatibility witness as well.
    These rows are a projection of an already resolved source operation, not
    an additional legal effect; rendered target text is never consulted.
    """

    witness_rule_id = str(operation.witness_rule_id or "").strip()
    if witness_rule_id.startswith("fi.timeline.exact_"):
        return True
    return operation.op_id.startswith(
        (
            "exact_descendant_timeline_",
            "exact_recovery_ancestor_timeline_",
        )
    )


def _is_admitted_recovery_operation(operation: LegalOperation) -> bool:
    """Return whether a late legal row has a typed source-family witness.

    Pure subsection/item ``kumotaan`` rows are minted after the resolved-op
    stream and carry either the recovery witness or one of the stable generated
    operation-id families.  Bare late ``LegalOperation`` rows are deliberately
    not admitted: treating every absent row as source-backed would turn
    timeline/projection artifacts into target-binding blockers and smear them
    across comparison events.
    """

    witness_rule_id = str(operation.witness_rule_id or "").strip()
    if witness_rule_id.startswith("fi.recovery.pure_kumotaan_"):
        return True
    return operation.op_id.startswith(
        ("pure_subsec_repeal_", "pure_item_repeal_")
    )


def _strict_rejection_partition_counts(
    *,
    canonical_op_residuals: Sequence[Residual],
    findings: Sequence[Finding],
) -> tuple[int, int]:
    """Count residual rows and strict findings the builder must close.

    The match is intentionally the same typed-field join used by the row
    builder.  It does not use finding order as legal precedence; order only
    controls which evidence row is consumed after exact source/section fields
    have identified the candidate.
    """

    strict_findings = [
        finding
        for finding in findings
        if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
    ]
    used: set[int] = set()
    for residual in canonical_op_residuals:
        for index, finding in enumerate(strict_findings):
            if index in used:
                continue
            detail = finding.detail
            source = str(
                detail.get("amendment_id") or finding.source_statute or ""
            ).strip()
            if residual.source_unit_id and source != residual.source_unit_id:
                continue
            if residual.scope and finding.kind != residual.scope:
                continue
            residual_section = str(residual.text or "").strip()
            finding_section = str(detail.get("target_section") or "").strip()
            if residual_section and finding_section and residual_section != finding_section:
                continue
            used.add(index)
            break
    return len(canonical_op_residuals), len(strict_findings) - len(used)


def assess_fi_sv_effect_terminal_coverage(
    *,
    legal_operations: Sequence[LegalOperation],
    resolved_operations: Sequence[ResolvedOp] = (),
    source_effects: Sequence[EffectRef] = (),
    canonical_op_residuals: Sequence[Residual] = (),
    observations: Sequence[Mapping[str, object]],
    findings: Sequence[Finding],
    terminals: Sequence[FiSvEffectTerminal],
) -> FiSvEffectTerminalCoverage:
    """Check that every producer partition has exactly one terminal result.

    This is an evidence-plane check.  It never authorizes an operation and it
    treats duplicate intrinsic source keys as incomplete rather than silently
    selecting an occurrence by ordinal.
    """

    source_keys = _source_occurrence_keys(
        legal_operations=legal_operations,
        resolved_operations=resolved_operations,
    )
    source_occurrences = _terminal_occurrences(
        legal_operations=legal_operations,
        resolved_operations=resolved_operations,
    )
    typed_source_effects = tuple(source_effects)
    if any(type(effect) is not EffectRef for effect in typed_source_effects):
        raise TypeError("source_effects must contain EffectRef records")
    source_effect_id_counts = Counter(effect.effect_id for effect in typed_source_effects)
    duplicate_source_effect_ids = tuple(
        sorted(effect_id for effect_id, count in source_effect_id_counts.items() if count > 1)
    )
    source_key_counts = Counter(source_keys)
    expected_source_keys = set(source_keys)
    audits: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for observation in observations:
        if str(observation.get("kind") or "") != "APPLY.RESOLVED_OP_AUDIT":
            continue
        detail = _observation_detail(observation)
        source = str(observation.get("source_statute") or "").strip()
        op_id = str(detail.get("op_id") or "").strip()
        if source and op_id:
            audits.setdefault((source, op_id), []).append(detail)
    orphan_audit_count = sum(
        1
        for (source, op_id), details in audits.items()
        for detail in details
        if "\x1f".join((source, op_id, _audit_target_identity(detail)))
        not in expected_source_keys
    )
    audit_identity_counts = Counter(
        "\x1f".join((source, op_id, _audit_target_identity(detail)))
        for (source, op_id), details in audits.items()
        for detail in details
    )
    duplicate_audit_count = sum(
        count - 1
        for identity, count in audit_identity_counts.items()
        if identity in expected_source_keys and count > 1
    )
    residual_count, unpartitioned_strict_count = _strict_rejection_partition_counts(
        canonical_op_residuals=canonical_op_residuals,
        findings=findings,
    )
    rejected_occurrence_count = residual_count + unpartitioned_strict_count
    rejected_terminal_count = sum(
        1 for row in terminals if row.disposition == "CANONICAL_OP_REJECTED"
    )
    source_terminal_rows = [
        row for row in terminals if row.disposition != "CANONICAL_OP_REJECTED"
    ]
    source_effect_terminal_rows = [
        row for row in source_terminal_rows if row.effect_id
    ]
    operation_terminal_rows = [
        row for row in source_terminal_rows if not row.effect_id
    ]
    source_terminal_keys = tuple(
        "\x1f".join(
            (
                row.source_statute,
                row.op_id,
                str(row.target_address)
                if row.target_address is not None
                else row.target_norm,
            )
        )
        for row in operation_terminal_rows
    )
    terminal_key_counts = Counter(source_terminal_keys)
    duplicate_source_keys = tuple(
        sorted(key for key, count in source_key_counts.items() if count > 1)
    )
    duplicate_terminal_keys = tuple(
        sorted(key for key, count in terminal_key_counts.items() if count > 1)
    )
    missing_source_keys = tuple(
        sorted(key for key in expected_source_keys if not terminal_key_counts.get(key))
    )
    orphan_terminal_count = sum(
        1 for key in source_terminal_keys if key not in expected_source_keys
    )
    effect_terminal_ids = Counter(row.effect_id for row in source_effect_terminal_rows)
    matched_source_effect_ids = {
        effect.effect_id
        for effect in typed_source_effects
        if any(_effect_target_matches_operation(effect, occurrence) for occurrence in source_occurrences)
        or any(_effect_matches_legal_operation(effect, operation) for operation in legal_operations)
    }
    reconciled_source_effect_ids = matched_source_effect_ids | set(effect_terminal_ids)
    missing_source_effect_ids = tuple(
        sorted(
            effect_id
            for effect_id in source_effect_id_counts
            if effect_id not in reconciled_source_effect_ids
        )
    )
    unaccounted_source_effect_count = len(source_effect_terminal_rows)
    closed_status_count = sum(
        1 for row in terminals if type(row.status) is FiSvEffectTerminalStatus
    )
    status_counts = tuple(
        sorted(
            (
                (status, count)
                for status, count in Counter(
                    row.status for row in terminals
                ).items()
                if type(status) is FiSvEffectTerminalStatus
            ),
            key=lambda pair: pair[0].value,
        )
    )
    expected_occurrence_count = (
        len(source_keys)
        + rejected_occurrence_count
        + orphan_audit_count
        + duplicate_audit_count
        + unaccounted_source_effect_count
    )
    complete = (
        expected_occurrence_count == len(terminals)
        and len(operation_terminal_rows) - orphan_terminal_count == len(source_keys)
        and rejected_terminal_count == rejected_occurrence_count
        and orphan_terminal_count == orphan_audit_count
        and duplicate_audit_count == 0
        and unaccounted_source_effect_count
        == len(
            [
                effect
                for effect in typed_source_effects
                if not any(_effect_target_matches_operation(effect, occurrence) for occurrence in source_occurrences)
                and not any(_effect_matches_legal_operation(effect, operation) for operation in legal_operations)
            ]
        )
        and not duplicate_source_effect_ids
        and not missing_source_effect_ids
        and closed_status_count == len(terminals)
        and sum(count for _, count in status_counts) == len(terminals)
        and not duplicate_source_keys
        and not duplicate_terminal_keys
        and not missing_source_keys
    )
    return FiSvEffectTerminalCoverage(
        expected_occurrence_count=expected_occurrence_count,
        terminal_row_count=len(terminals),
        source_occurrence_count=len(source_keys),
        rejected_occurrence_count=rejected_occurrence_count,
        orphan_audit_count=orphan_audit_count,
        rejected_terminal_count=rejected_terminal_count,
        orphan_terminal_count=orphan_terminal_count,
        closed_status_count=closed_status_count,
        duplicate_source_keys=duplicate_source_keys,
        duplicate_terminal_keys=duplicate_terminal_keys,
        missing_source_keys=missing_source_keys,
        complete=complete,
        status_counts=status_counts,
        stratum_counts=summarize_fi_sv_effect_terminal_strata(terminals),
        source_effect_count=len(typed_source_effects),
        unaccounted_source_effect_count=unaccounted_source_effect_count,
        duplicate_source_effect_ids=duplicate_source_effect_ids,
        missing_source_effect_ids=missing_source_effect_ids,
        duplicate_audit_count=duplicate_audit_count,
    )


def _rejected_occurrence_id(
    *,
    source_statute: str,
    detail: Mapping[str, object],
    residual: Residual,
) -> str:
    """Derive an intrinsic id for a declined candidate without ordinal ids."""

    pieces = (
        source_statute,
        str(detail.get("description") or ""),
        str(detail.get("reason_code") or ""),
        str(detail.get("target_unit_kind") or ""),
        str(detail.get("target_section") or residual.text or ""),
        str(detail.get("target_chapter") or ""),
        str(detail.get("target_part") or ""),
        str(detail.get("target_subsection") or ""),
        str(detail.get("target_item") or ""),
        str(detail.get("source_snippet") or ""),
        residual.scope,
        residual.reason,
    )
    digest = hashlib.sha256("\x1f".join(pieces).encode("utf-8")).hexdigest()[:20]
    return f"rejected:{digest}"


def _rejected_action(detail: Mapping[str, object]) -> str:
    candidates = (
        str(detail.get("description") or "").strip(),
        str(detail.get("action") or "").strip(),
    )
    for candidate in candidates:
        if not candidate:
            continue
        action = candidate.split(maxsplit=1)[0].strip().lower()
        if action in _KNOWN_ACTIONS:
            return action
    return "unknown"


def _rejected_target_witness(
    detail: Mapping[str, object],
    *,
    fallback: str = "<unbound-target>",
) -> str:
    """Return a stable non-address target witness for a rejected operation.

    Unsupported top-level targets (for example ``nimike``/``appendix``) do not
    have a ``target_section`` field.  Keep their typed path visible in the
    terminal account instead of collapsing them to the generic unbound marker;
    this is evidence only and never a replay coordinate.
    """
    for key in ("target_section", "target_norm"):
        value = str(detail.get(key) or "").strip()
        if value:
            return value
    raw_path = detail.get("target_path")
    if isinstance(raw_path, (tuple, list)):
        pieces: list[str] = []
        for raw_step in raw_path:
            if not isinstance(raw_step, (tuple, list)) or len(raw_step) != 2:
                continue
            kind = str(raw_step[0]).strip().lower()
            label = str(raw_step[1]).strip()
            if kind:
                pieces.append(f"{kind}:{label}" if label else kind)
        if pieces:
            return "/".join(pieces)
    return fallback


def _rejected_terminal_status(
    *, detail: Mapping[str, object], residual: Residual
) -> tuple[FiSvEffectTerminalStatus, str, str]:
    reason_code = str(detail.get("reason_code") or "").upper()
    reason = str(
        detail.get("reason")
        or detail.get("message")
        or residual.reason
    ).strip()
    if "NO_SOURCE_PAYLOAD" in reason_code or "NO_HEADING_PAYLOAD" in reason_code:
        return (
            FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
            reason or "source payload was absent at canonical-op lowering",
            "missing",
        )
    if "PAYLOAD" in reason_code or "PAYLOAD" in residual.scope.upper():
        return (
            FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
            reason or "canonical-op lowering rejected an unsafe payload shape",
            "ambiguous",
        )
    return (
        FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
        reason or "canonical operation was rejected before apply",
        "unknown",
    )


def _temporal_binding_unresolved(
    findings: Sequence[Finding], *, source_statute: str, op_id: str
) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and (
            "TEMPORAL" in _finding_signal_text(finding)
            or "TIME." in _finding_signal_text(finding)
        )
        and "UNRESOLVED" in _finding_signal_text(finding)
        for finding in findings
    )


def _sv_source_missing(
    findings: Sequence[Finding], *, source_statute: str, op_id: str
) -> bool:
    """Return whether a typed finding explicitly blocks the SV source rail.

    Do not search the rendered finding repr: unrelated diagnostics commonly
    carry ``source_statute`` plus a nested ``*_missing`` reason (for example a
    missing scope witness), which is not a missing Swedish manifestation.
    """

    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and _finding_is_explicit_sv_source_missing(finding)
        for finding in findings
    )


def _finding_is_explicit_sv_source_missing(finding: Finding) -> bool:
    """Recognize only source-owned, Swedish-manifestation missing evidence."""

    detail = finding.detail
    nested = (
        phase_detail_nested_mapping(detail, "detail")
        if isinstance(detail.get("detail"), Mapping)
        else None
    )
    candidates: list[str] = [finding.kind]
    for mapping in (detail, nested):
        if not isinstance(mapping, Mapping):
            continue
        for key in ("code", "reason_code", "reason", "message", "diagnostic_id"):
            value = mapping.get(key)
            if isinstance(value, str):
                candidates.append(value)
    upper = " ".join(candidates).upper()
    return (
        "SV_SOURCE_MISSING" in upper
        or "SV SOURCE MISSING" in upper
        or "SOURCE_MANIFESTATION_MISSING" in upper
        or "EXPRESSION_SOURCE_MISSING" in upper
    )


def _source_expression_contradiction(
    findings: Sequence[Finding], *, source_statute: str
) -> bool:
    """Return whether the paired source seam rejected this amendment's payload."""

    return any(
        finding.kind == "SOURCE.EXPRESSION_PAIR_CONTRADICTION"
        and (not finding.source_statute or finding.source_statute == source_statute)
        for finding in findings
    )


def _explicit_noop_skip(
    findings: Sequence[Finding], *, source_statute: str, op_id: str
) -> bool:
    """Recognize a typed, governed skip as a declared no-write outcome.

    Relabel/renumber operations can legitimately produce no write when the
    destination already exists or the source is already at the requested
    label.  The apply boundary owns that decision and emits a skip finding;
    the terminal account must consume that typed witness rather than turning a
    non-write into an unexplained target-binding failure.
    """

    no_op_reasons = frozenset(
        {
            "destination_exists",
            "destination_already_exists",
            "self_relabel_noop",
            "already_relabelled",
        }
    )
    for finding in findings:
        if not _finding_mentions_op(
            finding, source_statute=source_statute, op_id=op_id
        ):
            continue
        kind = finding.kind.upper()
        if "SKIP" not in kind:
            continue
        detail = finding.detail
        reason_code = str(detail.get("reason_code") or "").strip().lower()
        if reason_code in no_op_reasons:
            return True
    return False


def _status_for_audit(
    *,
    action: str,
    disposition: str,
    payload_present: bool,
    findings: Sequence[Finding],
    source_statute: str,
    op_id: str,
    payload_binding: _PayloadBindingEvidence | None,
    source_findings: Sequence[Finding] | None = None,
) -> tuple[FiSvEffectTerminalStatus, str, str]:
    source_findings = findings if source_findings is None else source_findings
    if action not in _KNOWN_ACTIONS:
        return (
            FiSvEffectTerminalStatus.UNSUPPORTED_OPERATION_FAMILY,
            "not in the FI-SV terminal-account operation vocabulary",
            "not_applicable",
        )
    if _temporal_binding_unresolved(
        findings, source_statute=source_statute, op_id=op_id
    ):
        return (
            FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED,
            "typed findings leave the operation's effective-date binding unresolved",
            "unknown",
        )
    if _sv_source_missing(findings, source_statute=source_statute, op_id=op_id):
        return (
            FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
            "typed findings mark the Swedish source manifestation missing",
            "missing",
        )
    if _source_expression_contradiction(
        source_findings, source_statute=source_statute
    ):
        return (
            FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
            "typed source-pair coverage witness rejects the Swedish payload realization",
            "contradictory",
        )
    if _explicit_noop_skip(findings, source_statute=source_statute, op_id=op_id):
        return (
            FiSvEffectTerminalStatus.DECLARED_NOOP,
            "apply boundary emitted a typed governed skip with no legal-state write",
            "payload_free" if not payload_present else "payload_bound",
        )
    if disposition == "NO_APPLY_PASS":
        return (
            FiSvEffectTerminalStatus.DECLARED_NOOP,
            "apply boundary emitted an explicit no-write terminal",
            "payload_free" if not payload_present else "payload_bound",
        )
    if disposition == "APPLIED":
        if action in _PAYLOAD_ACTIONS and payload_present:
            if payload_binding is None:
                return (
                    FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
                    "apply landed a payload-bearing operation without a typed "
                    "payload-realization binding witness",
                    "ambiguous",
                )
            if payload_binding.status is not PayloadRealizationBindingStatus.PROVED:
                return _binding_terminal_status(payload_binding)
            return (
                FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
                "apply boundary landed the source-owned payload subtree",
                "exact_sv_payload",
            )
        if action in _PAYLOAD_FREE_ACTIONS or action == "heading_replace":
            return (
                FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
                "operation family has no required Swedish replacement subtree",
                "payload_free",
            )
        return (
            FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
            "apply reported APPLIED but the payload-bearing operation has no payload",
            "missing",
        )
    if disposition == "APPLY_FAILED":
        if (
            action in _PAYLOAD_ACTIONS
            and payload_binding is not None
            and payload_binding.status is not PayloadRealizationBindingStatus.PROVED
        ):
            return _binding_terminal_status(payload_binding)
        if _payload_ambiguous(findings, source_statute=source_statute, op_id=op_id):
            return (
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
                "typed findings mark the Swedish payload binding ambiguous",
                "ambiguous",
            )
        if action in _PAYLOAD_ACTIONS and payload_present and payload_binding is None:
            return (
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
                "apply failed for a payload-bearing operation without a typed "
                "payload-realization binding witness",
                "ambiguous",
            )
        if action in _PAYLOAD_ACTIONS and not payload_present:
            return (
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
                "payload-bearing operation reached apply without a payload",
                "missing",
            )
        if _binding_ambiguous(findings, source_statute=source_statute, op_id=op_id):
            return (
                FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS,
                "typed findings mark the target binding ambiguous",
                "unknown",
            )
        return (
            FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING,
            "apply emitted a failure without a proved target binding",
            "unknown",
        )
    return (
        FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
        f"unrecognized apply disposition {disposition!r}",
        "unknown",
    )


def build_fi_sv_effect_terminal_account(
    *,
    legal_operations: Sequence[LegalOperation],
    resolved_operations: Sequence[ResolvedOp] = (),
    source_effects: Sequence[EffectRef] = (),
    canonical_op_residuals: Sequence[Residual] = (),
    observations: Sequence[Mapping[str, object]],
    findings: Sequence[Finding],
) -> tuple[FiSvEffectTerminal, ...]:
    """Build one terminal row for every source-backed legal operation.

    A missing audit is itself a blocking accounting status.  Orphan audits are
    retained as contradiction rows rather than silently discarded.
    """

    finding_index = _TerminalFindingIndex.build(findings)
    typed_source_effects = tuple(source_effects)
    if any(type(effect) is not EffectRef for effect in typed_source_effects):
        raise TypeError("source_effects must contain EffectRef records")

    audits: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for observation in observations:
        if str(observation.get("kind") or "") != "APPLY.RESOLVED_OP_AUDIT":
            continue
        detail = _observation_detail(observation)
        source = str(observation.get("source_statute") or "").strip()
        op_id = str(detail.get("op_id") or "").strip()
        if source and op_id:
            audits.setdefault((source, op_id), []).append(detail)

    # ``LegalOperation`` is the replay/timeline projection and may contain
    # synthetic landed/snapshot rows whose ids intentionally differ from the
    # source apply audit.  The typed occurrence inventory keeps resolved ops
    # primary while retaining only legal operations whose complete intrinsic
    # key is absent from that stream.
    occurrence_rows = _terminal_occurrences(
        legal_operations=legal_operations,
        resolved_operations=resolved_operations,
    )
    resolved_operation_by_occurrence: dict[_TerminalOccurrenceKey, ResolvedOp] = {}
    for operation in resolved_operations:
        source_ref = operation.resolved_op_source
        source_statute = (
            operation.resolved_source_statute
            or (source_ref.statute_id if source_ref is not None else "")
            or "<unbound-source>"
        )
        op_id = str(operation.op_id or "").strip() or "<unbound-op>"
        target = _resolved_operation_target_address(operation)
        operation_target = (
            str(target) if target is not None else operation.target_norm or "<unbound-target>"
        )
        resolved_operation_by_occurrence[
            _TerminalOccurrenceKey(
                source_statute=source_statute,
                op_id=op_id,
                target_norm=operation_target,
            )
        ] = operation

    # The canonical-op StageResult is the producer-owned inventory for
    # candidates that were rejected before a ResolvedOp could exist.  Keep one
    # terminal row for every such residual; selecting only ``resolved_operations``
    # would silently turn a non-empty violation partition into an apparently
    # complete SV rail.
    strict_findings = [
        finding
        for finding in findings
        if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
    ]
    used_strict_findings: set[int] = set()
    rejected_rows: list[tuple[str, str, str, bool, str, LegalAddress | None, FiSvEffectTerminalStatus, str, str]] = []
    for residual in canonical_op_residuals:
        match_index: int | None = None
        for index, finding in enumerate(strict_findings):
            if index in used_strict_findings:
                continue
            detail = finding.detail
            source = str(detail.get("amendment_id") or finding.source_statute or "").strip()
            if residual.source_unit_id and source != residual.source_unit_id:
                continue
            if residual.scope and finding.kind != residual.scope:
                continue
            residual_section = str(residual.text or "").strip()
            finding_section = str(detail.get("target_section") or "").strip()
            if residual_section and finding_section and residual_section != finding_section:
                continue
            match_index = index
            break
        detail: Mapping[str, object]
        if match_index is None:
            detail = {}
            source_statute = residual.source_unit_id.strip() or "<unbound-source>"
            action = "unknown"
            operation_target = "<unbound-target>"
            target_address = None
            op_id = _rejected_occurrence_id(
                source_statute=source_statute,
                detail=detail,
                residual=residual,
            )
        else:
            used_strict_findings.add(match_index)
            finding = strict_findings[match_index]
            detail = finding.detail
            source_statute = str(
                detail.get("amendment_id") or finding.source_statute or residual.source_unit_id
            ).strip() or "<unbound-source>"
            action = _rejected_action(detail)
            target_address = _canonical_target_address_from_detail(detail)
            operation_target = _rejected_target_witness(
                detail,
                fallback=str(residual.text or "<unbound-target>"),
            )
            op_id = _rejected_occurrence_id(
                source_statute=source_statute,
                detail=detail,
                residual=residual,
            )
        status, reason, payload_mode = _rejected_terminal_status(
            detail=detail,
            residual=residual,
        )
        rejected_rows.append(
            (
                source_statute,
                op_id,
                action,
                False,
                operation_target,
                target_address,
                status,
                reason,
                payload_mode,
            )
        )

    # Some producer paths emit the strict rejection finding before they can
    # construct a canonical-op ``Residual`` (notably unsupported top-level
    # ``nimike``/``appendix`` targets).  Those findings are still source-backed
    # operation candidates and must not disappear merely because their stage
    # partition is empty.  Give every unmatched strict finding its own stable
    # terminal row, while preserving the typed rejection reason and keeping it
    # non-authoritative.
    for index, finding in enumerate(strict_findings):
        if index in used_strict_findings:
            continue
        detail = finding.detail
        source_statute = str(
            detail.get("amendment_id") or finding.source_statute or ""
        ).strip() or "<unbound-source>"
        operation_target = _rejected_target_witness(detail)
        residual = Residual(
            kind="unowned_violation",
            reason="strict operation rejection had no canonical-op residual",
            scope=finding.kind,
            source_unit_id=source_statute,
            text=operation_target,
            blocking=True,
        )
        used_strict_findings.add(index)
        rejected_rows.append(
            (
                source_statute,
                _rejected_occurrence_id(
                    source_statute=source_statute,
                    detail=detail,
                    residual=residual,
                ),
                _rejected_action(detail),
                False,
                operation_target,
                _canonical_target_address_from_detail(detail),
                *_rejected_terminal_status(detail=detail, residual=residual),
            )
        )

    expected = {occurrence.key for occurrence in occurrence_rows}
    expected_strings = {key.as_string() for key in expected}
    occurrence_counts = Counter(occurrence.key for occurrence in occurrence_rows)
    rows: list[FiSvEffectTerminal] = []
    for occurrence in occurrence_rows:
        source_statute = occurrence.source_statute
        op_id = occurrence.op_id
        action = occurrence.action_type
        payload_present = occurrence.payload_present
        operation_target = occurrence.target_norm
        target_address = occurrence.target_address
        witness_rule_id = (
            occurrence.reconciliation_rule_id or FI_SV_EFFECT_TERMINAL_RULE_ID
        )
        occurrence_key = occurrence.key
        audit_key = (source_statute, op_id)
        if source_statute == "<unbound-source>":
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="SOURCE_MISSING",
                    status=FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
                    payload_mode="unknown",
                    reason="source-backed occurrence has no bound source statute",
                    witness_rule_id=witness_rule_id,
                    target_address=target_address,
                )
            )
            continue
        if occurrence_counts[occurrence_key] > 1:
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="DUPLICATE_SOURCE_OCCURRENCE",
                    status=FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS,
                    payload_mode="unknown",
                    reason="more than one source-backed operation occurrence has the same identity",
                    witness_rule_id=witness_rule_id,
                    target_address=target_address,
                )
            )
            continue
        audit_candidates = (audits[audit_key] if audit_key in audits else [])
        matching = [
            detail
            for detail in audit_candidates
            if _audit_target_identity(detail) == operation_target
        ]
        # Older callers may expose an audit without typed target columns.  A
        # single candidate is still a safe exact join; two or more candidates
        # remain ambiguous rather than falling back to list order.
        if (
            not matching
            and len(audit_candidates) == 1
            and _audit_target_identity(audit_candidates[0]) != "<unbound-target>"
        ):
            matching = audit_candidates
        if len(matching) != 1:
            operation_findings = finding_index.for_operation(
                source_statute=source_statute,
                op_id=op_id,
            )
            # An operation withheld at the expression source seam has no
            # apply audit by design.  Its typed source-missing finding is the
            # conservation receipt; do not misclassify that deliberate
            # non-application as an unrelated target-binding absence.
            if _sv_source_missing(
                operation_findings,
                source_statute=source_statute,
                op_id=op_id,
            ):
                rows.append(
                    FiSvEffectTerminal(
                        source_statute=source_statute,
                        op_id=op_id,
                        action_type=action,
                        target_norm=operation_target,
                        disposition="SOURCE_MISSING",
                        status=FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
                        payload_mode="missing",
                        reason=(
                            "typed source-gap finding withheld the operation "
                            "before apply"
                        ),
                        witness_rule_id=witness_rule_id,
                        target_address=target_address,
                    )
                )
                continue
            status = (
                FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
                if not matching
                else FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS
            )
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="MISSING_AUDIT" if not matching else "DUPLICATE_AUDIT",
                    status=status,
                    payload_mode="unknown",
                    reason=(
                        "no APPLY.RESOLVED_OP_AUDIT terminal was emitted"
                        if not matching
                        else "more than one APPLY.RESOLVED_OP_AUDIT matched the operation"
                    ),
                    witness_rule_id=witness_rule_id,
                    target_address=target_address,
                )
            )
            continue
        detail = matching[0]
        disposition = str(detail.get("disposition") or "").strip()
        operation_findings = finding_index.for_operation(
            source_statute=source_statute,
            op_id=op_id,
        )
        payload_binding = _payload_binding_evidence(
            finding_index.payload_bindings_for_source(source_statute),
            source_statute=source_statute,
            target_address=target_address,
            resolved_operation=resolved_operation_by_occurrence.get(occurrence_key),
            indexed_candidates=finding_index.payload_candidates_for_source(
                source_statute
            ),
        )
        status, reason, payload_mode = _status_for_audit(
            action=action,
            disposition=disposition,
            payload_present=payload_present,
            findings=operation_findings,
            source_statute=source_statute,
            op_id=op_id,
            payload_binding=payload_binding,
            source_findings=finding_index.for_source(source_statute),
        )
        rows.append(
            FiSvEffectTerminal(
                source_statute=source_statute,
                op_id=op_id,
                action_type=action,
                target_norm=str(detail.get("target_norm") or operation_target),
                disposition=disposition or "UNKNOWN",
                status=status,
                payload_mode=payload_mode,
                reason=reason,
                witness_rule_id=witness_rule_id,
                target_address=target_address,
                payload_binding_status=(
                    payload_binding.status if payload_binding is not None else None
                ),
                payload_binding_relation=(
                    payload_binding.relation if payload_binding is not None else None
                ),
                payload_source_address=(
                    payload_binding.source_address
                    if payload_binding is not None
                    else None
                ),
                payload_binding_ref=(
                    payload_binding.binding_ref if payload_binding is not None else ""
                ),
                payload_binding_join_mode=(
                    payload_binding.join_mode if payload_binding is not None else None
                ),
                payload_binding_join_rule_id=(
                    payload_binding.join_rule_id if payload_binding is not None else ""
                ),
            )
        )

    # Temporal/composed source effects can be present without a canonical
    # operation occurrence.  Preserve one explicit evidence terminal for every
    # such EffectRef instead of letting the source-effect inventory disappear
    # between lifecycle projection and the SV account.  This branch is
    # deliberately non-authoritative: it never invents an operation, target,
    # payload, or replay mutation.
    for effect in typed_source_effects:
        if any(_effect_target_matches_operation(effect, occurrence) for occurrence in occurrence_rows) or any(
            _effect_matches_legal_operation(effect, operation)
            for operation in legal_operations
        ):
            continue
        status, reason = _source_effect_terminal_status(effect)
        source_provision = effect.source_provision
        rule_id = (
            source_provision.rule_id if source_provision is not None else ""
        )
        target_address = _canonical_target_address(effect.target_address)
        rows.append(
            FiSvEffectTerminal(
                source_statute=effect.source_instrument.instrument_id,
                op_id=f"effect:{effect.effect_id}",
                action_type=("temporal" if rule_id == _TEMPORAL_EFFECT_RULE else "source_effect"),
                target_norm=(
                    str(target_address) if target_address is not None else "<unbound-target>"
                ),
                disposition="SOURCE_EFFECT_UNACCOUNTED",
                status=status,
                payload_mode="unknown",
                reason=reason,
                witness_rule_id=FI_SV_TERMINAL_SOURCE_EFFECT_RECONCILIATION_RULE_ID,
                target_address=target_address,
                effect_id=effect.effect_id,
            )
        )

    for (
        source_statute,
        op_id,
        action,
        _payload_present,
        operation_target,
        target_address,
        status,
        reason,
        payload_mode,
    ) in rejected_rows:
        rows.append(
            FiSvEffectTerminal(
                source_statute=source_statute,
                op_id=op_id,
                action_type=action,
                target_norm=operation_target,
                disposition="CANONICAL_OP_REJECTED",
                status=status,
                payload_mode=payload_mode,
                reason=reason,
                target_address=target_address,
            )
        )

    for key, matching in sorted(audits.items()):
        unmatched = [
            detail
            for detail in matching
            if "\x1f".join((key[0], key[1], _audit_target_identity(detail)))
            not in expected_strings
        ]
        for detail in unmatched:
            rows.append(
                FiSvEffectTerminal(
                    source_statute=key[0],
                    op_id=key[1],
                    action_type=str(detail.get("action_type") or "unknown").strip().lower(),
                    target_norm=str(detail.get("target_norm") or "unknown"),
                    disposition=str(detail.get("disposition") or "UNKNOWN"),
                    status=FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
                    payload_mode="unknown",
                    reason="apply audit has no matching source-backed legal operation",
                    target_address=None,
                )
            )
    return tuple(rows)


__all__ = [
    "FI_SV_EFFECT_TERMINAL_KIND",
    "FI_SV_EFFECT_TERMINAL_RULE_ID",
    "FI_SV_EFFECT_TERMINAL_STRATUM_RULE_ID",
    "FI_SV_TERMINAL_SOURCE_EFFECT_RECONCILIATION_RULE_ID",
    "FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID",
    "FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID",
    "FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID",
    "FiSvEffectTerminal",
    "FiSvEffectTerminalStatus",
    "FiSvEffectTerminalStratum",
    "PayloadBindingJoinMode",
    "aggregate_fi_sv_effect_terminal_strata",
    "build_fi_sv_effect_terminal_account",
    "summarize_fi_sv_effect_terminal_strata",
]
