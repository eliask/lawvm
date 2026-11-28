"""``core.expression_account`` — QA3-amended RC0 expression/effect/state-claim constitution.

The small, additive core module the bilingual (FI↔SV) program consumes. RC0 status
is retained (QA2 §4 / QA3): a canonical deterministic representation is landed, with
the right to replace it after independent Swedish parsing, multi-member groups,
move/renumber, temporary rails and scope effects reserved.

QA3 amendments (pro_on_fin_swe_dual_support_2026-08-07_qa3.md Tranche 0) applied:

* **Language is an open value, not a closed enum.** ``LanguageTag`` carries any
  BCP-47/ISO-shaped value; the Finland ``fi|sv`` vocabulary and Finlex adapters live
  in the frontend concept ``fi.frontend.language_adapter`` (jurisdiction-specific
  vocabularies do not belong in core).
* **Work identity is unified.** ``LegalWorkRef`` separates jurisdiction / work kind /
  local ID / canonical ID; expressions bind to a work ref, never to a bare SID
  string. ``fi.frontend.work_identity_adapter`` is the archive-SID adapter.
* **``ParallelEffectProjectionRC0`` is a comparison projection, not an operation.**
  It derives from an existing typed canonical intent; its supported universe is
  REPLACEs of exactly one whole node with EXACT coverage — anything else raises
  ``unsupported_parallel_effect_profile``. It is never executable.
* **Temporal derivation lives on the realization, not the shared occurrence.** The
  occurrence carries only the resolved ``effect_date``; the language/evidence basis
  (``temporal_derivation``) is a per-expression fact.
* **Coordinates are split.** ``LegalStateCoordinate`` (legal effect time / branch /
  profile) is separate from ``KeeperSnapshotCoordinate`` (keeper tag / date) and
  ``SourceObservationCoordinate`` (manifestation / account head / observed-at),
  bridged by ``SnapshotLegalTimeBinding`` — a snapshot may have a known keeper tag
  and an unresolved legal-as-of binding.
* **Agreements carry closed, checker-derived result types.** No free ``raw_relation``
  strings: ``StateComparisonRelation`` / ``CnfRelation`` plus the state roots and a
  difference root.
* **``ParallelAddressBinding`` enforces cardinality/work/language invariants and
  carries a temporal ``binding_scope``.**
* **No strong defaults on load-bearing fields.** Policy rules and evaluated results
  are separate types living in the Finland policy registry
  (``fi.frontend.expected_expression_registry``), not in core.

Three load-bearing distinctions remain (QA2 §1): expression identity excludes build
provenance; address equality is proved (``ParallelAddressBinding``), never a
constructor invariant; observed and replayed state claims are separate immutable
claims over possibly shared state values.
"""
import datetime as _dt
from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.canonical_intent import CoverageMode
from lawvm.core.ir import LegalAddress, ScopePredicate
from lawvm.core.semantic_types import FacetKind, StructuralAction

class _UnsupportedParallelEffectProfile(ValueError):
    """Raised when a ``ParallelEffectProjectionRC0`` falls outside its supported universe."""


# ---------------------------------------------------------------------------
# Identity: open language + unified work ref + expression ref (QA3 §2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LanguageTag:
    """An open, validated language value (BCP-47/ISO-shaped).

    Core is deliberately NOT restricted to Finnish/Swedish — it must be able to
    represent English, Welsh, Estonian, Norwegian, Sámi, EU co-authentic
    languages, etc. The Finland ``fi|sv`` convenience enum and Finlex adapter live
    in the frontend concept ``fi.frontend.language_adapter``.
    """

    value: str

    def __post_init__(self) -> None:
        if not self.value:
            raise ValueError("LanguageTag.value must be non-empty")
        primary, _, _rest = self.value.partition("-")
        if not (2 <= len(primary) <= 3 and primary.isalpha()):
            raise ValueError(
                f"LanguageTag {self.value!r} must start with a 2-3 letter ISO-639 code"
            )
        for part in self.value.split("-")[1:]:
            if not part or not all(ch.isalnum() for ch in part):
                raise ValueError(f"LanguageTag {self.value!r} has an invalid subtag")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalWorkRef:
    """Unified work identity — jurisdiction, kind, local ID and canonical ID.

    The canonical ID is the jurisdiction-prefixed work (``fi:act:301/2004``); the
    local ID is the jurisdiction-local form (``301/2004``). Archive SIDs
    (``2004/301``) are LOCATOR/STORAGE keys and must be adapted via the frontend
    (``fi.frontend.work_identity_adapter``), never stored as identity.
    """

    jurisdiction: str
    work_kind: str
    local_id: str
    canonical_id: str

    def __post_init__(self) -> None:
        if not self.jurisdiction:
            raise ValueError("LegalWorkRef.jurisdiction must be non-empty")
        if not self.work_kind:
            raise ValueError("LegalWorkRef.work_kind must be non-empty")
        if not self.local_id:
            raise ValueError("LegalWorkRef.local_id must be non-empty")
        if not self.canonical_id:
            raise ValueError("LegalWorkRef.canonical_id must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalExpressionRef:
    """Expression identity = work + language. Nothing else.

    Parser/profile/bundle/cert provenance lives in ``ExpressionBuildContext``, never
    here — the Swedish expression is the same legal expression when LawVM improves
    its parser or Finlex republishes XML.
    """

    work: LegalWorkRef
    language: LanguageTag

    def derived_id(self) -> str:
        """Canonical derived expression identifier (projection, not identity)."""
        return f"{self.work.canonical_id}@{self.language.value}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionBuildContext:
    """Build provenance for one expression — NOT part of expression identity."""

    expression: LegalExpressionRef
    language_profile_id: str
    source_bundle_version_id: str
    normalization_profile_id: str
    build_profile_id: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionAddressRef:
    """One observed source fact: an address within one expression.

    ``LegalAddress`` itself stays language-neutral and unchanged; the same path may
    occur in both expressions, but their correspondence is asserted through a
    ``ParallelAddressBinding``, never a shared constructor invariant.
    """

    expression: LegalExpressionRef
    address: LegalAddress


class ExpressionFallbackPolicy(StrEnum):
    """Named policy for cross-expression source fallback (QA2 §2).

    ``FORBID`` is the strict build/check/replay default. ``PERMISSIVE_INSPECTION``
    allows a visually-labelled substitution in interactive inspection only.
    """

    FORBID = "forbid"
    PERMISSIVE_INSPECTION = "permissive_inspection"


# ---------------------------------------------------------------------------
# Source-occurrence identity (QA2 §5 / D4) — collision is between occurrences,
# not legal addresses; ``LegalAddress`` is NOT given a version suffix.
# ---------------------------------------------------------------------------


class RepresentationRole(StrEnum):
    OPERATIVE = "operative"
    HISTORICAL_RETAINED = "historical_retained"
    QUOTED = "quoted"
    EDITORIAL = "editorial"
    SUPERSEDED = "superseded"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceNodeOccurrenceRef:
    expression: LegalExpressionRef
    source_manifestation_id: str
    raw_eid: str
    source_path: str
    source_span: str
    representation_role: RepresentationRole


class AddressSelectionStatus(StrEnum):
    OPERATIVE_SELECTED = "operative_selected"
    AMBIGUOUS = "ambiguous"
    HISTORICAL_ONLY = "historical_only"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressRealization:
    source_occurrence_id: str
    legal_address: LegalAddress
    selection_status: AddressSelectionStatus


# ---------------------------------------------------------------------------
# Effect-occurrence projection (QA3 §2.3–§2.5): a comparison projection, RC0.
# ---------------------------------------------------------------------------


class EffectDerivationBasis(StrEnum):
    """How an effect realization was derived (orthogonal strength facts, not a ladder)."""

    INDEPENDENT_LANGUAGE_PARSE = "independent_language_parse"
    FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING = "fi_projected_effect_plus_sv_payload_binding"


class TemporalDerivation(StrEnum):
    """How one expression's effect/state time was derived — a per-expression fact.

    The shared occurrence core carries only the resolved date; the derivation basis
    is evidence on the realization (QA3 §2.4).
    """

    INDEPENDENT_LANGUAGE_PARSE = "independent_language_parse"
    SHARED_INSTRUMENT_METADATA = "shared_instrument_metadata"
    PROJECTED_FROM_OTHER_EXPRESSION = "projected_from_other_expression"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResolvedEffectTime:
    """Resolved effect time — the RESULT only. No language/evidence basis here."""

    effect_date: _dt.date | None = None


class AtomicityKind(StrEnum):
    """P4-0 is explicitly singleton; atomic-group support is deferred (QA3 §2.5)."""

    SINGLETON = "singleton"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParallelEffectProjectionRC0:
    """A COMPARISON projection derived from an existing typed canonical intent.

    NEVER an executable operation and NEVER the semantic source of truth. Supported
    universe (QA3 §2.3): ``REPLACE`` of exactly ONE whole-node target with
    ``EXACT`` coverage, no facet, empty applicability, empty lineage, singleton
    atomicity. Anything else raises ``_UnsupportedParallelEffectProfile`` — the
    general carrier is not widened until a second operation family demands it.
    """

    action: StructuralAction
    affected_work: LegalWorkRef
    target_addresses: tuple[LegalAddress, ...] = ()
    target_facet: FacetKind | None = None
    coverage_mode: CoverageMode = CoverageMode.EXACT
    applicability: tuple[ScopePredicate, ...] = ()
    lineage_effect: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.action is not StructuralAction.REPLACE:
            raise _UnsupportedParallelEffectProfile(
                f"unsupported_parallel_effect_profile: action {self.action}"
            )
        if len(self.target_addresses) != 1:
            raise _UnsupportedParallelEffectProfile(
                f"unsupported_parallel_effect_profile: expected exactly one target, "
                f"got {len(self.target_addresses)}"
            )
        if self.coverage_mode is not CoverageMode.EXACT:
            raise _UnsupportedParallelEffectProfile(
                f"unsupported_parallel_effect_profile: coverage {self.coverage_mode}"
            )
        if self.target_facet is not None:
            raise _UnsupportedParallelEffectProfile("unsupported_parallel_effect_profile: facet present")
        if self.applicability:
            raise _UnsupportedParallelEffectProfile(
                "unsupported_parallel_effect_profile: applicability non-empty"
            )
        if self.lineage_effect:
            raise _UnsupportedParallelEffectProfile(
                "unsupported_parallel_effect_profile: lineage effect non-empty"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CanonicalEffectOccurrenceCore:
    """That effect in one legislative event, at one time and order (the FI↔SV unit)."""

    effect_core_id: str
    affecting_work: LegalWorkRef
    effect_time: ResolvedEffectTime = field(default_factory=ResolvedEffectTime)
    atomicity: AtomicityKind = AtomicityKind.SINGLETON
    predecessor_occurrence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionEffectRealization:
    """One language's realization of an effect occurrence (payload + provenance).

    ``derivation_basis`` and ``temporal_derivation`` are per-expression evidence
    facts; the shared occurrence core carries only the neutral projection. Payload
    text/hash stays here — it never enters the projection.
    """

    expression: LegalExpressionRef
    effect_occurrence_core_id: str
    source_manifestation_id: str
    source_unit_id: str
    source_span: str
    payload_source_address: LegalAddress | None = None
    payload_hash: str | None = None
    payload_structure_root: str | None = None
    derivation_basis: EffectDerivationBasis = EffectDerivationBasis.INDEPENDENT_LANGUAGE_PARSE
    temporal_derivation: TemporalDerivation = TemporalDerivation.UNRESOLVED
    parser_witness_ids: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# State claims (QA2 §6 / QA3 §3): split coordinates, closed agreement results.
# ---------------------------------------------------------------------------


class StateDerivationType(StrEnum):
    OBSERVED_CHECKPOINT = "observed_checkpoint"
    REPLAYED_DERIVATION = "replayed_derivation"
    COUNTERFACTUAL_DERIVATION = "counterfactual_derivation"
    MANUAL_RECONSTRUCTION = "manual_reconstruction"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateCoordinate:
    """Legal effect time + selection context — NOT keeper/source metadata (QA3 §3.2)."""

    legal_as_of: _dt.date
    branch_id: str
    selection_profile_id: str
    scope_query_id: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class KeeperSnapshotCoordinate:
    """Keeper temporal-version identity (opaque tag + republish date)."""

    expression: LegalExpressionRef
    keeper_version_tag: str
    keeper_date_consolidated: _dt.date | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceObservationCoordinate:
    """Source-account observation facts for one manifestation."""

    source_manifestation_id: str
    source_account_head: str
    observed_at: _dt.datetime


class SnapshotLegalTimeStatus(StrEnum):
    """How a snapshot binds to legal time (QA3 A1)."""

    EXACT_SINGLE_EVENT = "exact_single_event"
    NO_SEMANTIC_CHANGE_REPUBLICATION = "no_semantic_change_republication"
    MULTI_EVENT_SNAPSHOT = "multi_event_snapshot"
    SAME_STATE_AS_PREVIOUS = "same_state_as_previous"
    UNRESOLVED = "unresolved"
    CONTRADICTED = "contradicted"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotLegalTimeBinding:
    """Explicit (and possibly unresolved) binding of a snapshot to legal time."""

    snapshot_claim_id: str
    legal_state_coordinate: LegalStateCoordinate
    status: SnapshotLegalTimeStatus
    basis: TemporalDerivation
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionStateValue:
    """A materialized expression state; roots may deduplicate across derivations."""

    expression: LegalExpressionRef
    legal_state_coordinate: LegalStateCoordinate
    state_root: str
    address_universe_root: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservedStateClaim:
    """versioned_observed provenance — the keeper-published checkpoint, NOT replay proof."""

    state_value_id: str
    keeper_snapshot_coordinate: KeeperSnapshotCoordinate
    source_observation_coordinate: SourceObservationCoordinate


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayedStateClaim:
    """Replay-derived provenance over the same state value (never overwrites observed)."""

    state_value_id: str
    transition_account_root: str
    base_state_claim_id: str
    effect_occurrence_ids: tuple[str, ...] = ()
    replay_profile_id: str = ""


class StateComparisonRelation(StrEnum):
    """Closed semantic relation of a state comparison — CHECKER-DERIVED, never authored."""

    EXACT = "exact"
    CNF_EQUIVALENT = "cnf_equivalent"
    DIVERGENT = "divergent"
    BLOCKED = "blocked"
    UNCHECKABLE = "uncheckable"
    NOT_COMPUTED = "not_computed"


class CnfRelation(StrEnum):
    """Closed canonical-normative-form relation (secondary diagnostic, QA3 A3)."""

    EXACT = "exact"
    DIVERGENT = "divergent"
    NOT_COMPUTED = "not_computed"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionStateAgreement:
    """The bridge between an observed and a replayed claim.

    The relation fields are closed result types produced by a comparison checker
    over the two state roots — a caller may not author them by hand.
    """

    observed_claim_id: str
    replayed_claim_id: str
    comparison_profile_id: str
    semantic_relation: StateComparisonRelation
    cnf_relation: CnfRelation
    address_universe_relation: StateComparisonRelation
    occupancy_relation: StateComparisonRelation
    structure_relation: StateComparisonRelation
    text_relation: StateComparisonRelation
    observed_state_root: str
    replayed_state_root: str
    difference_root: str
    residual_ids: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Parallel address alignment (QA2 §3.5 / QA3 §4): proved, scoped, invariant-carrying.
# ---------------------------------------------------------------------------


class ParallelAddressBindingRelation(StrEnum):
    EXACT = "exact"
    LABEL_ALIAS = "label_alias"
    SPLIT = "split"
    MERGE = "merge"
    MISSING_IN_FI = "missing_in_fi"
    MISSING_IN_SV = "missing_in_sv"
    COMPARTMENT_MISMATCH = "compartment_mismatch"
    KIND_MISMATCH = "kind_mismatch"
    SOURCE_VERSION_SKEW = "source_version_skew"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressBindingScope:
    """Temporal scope of a binding: an exact pair of snapshot claims OR a legal interval."""

    kind: str  # "snapshot_pair | legal_time_interval"
    snapshot_claim_ids: tuple[str, ...] = ()
    legal_interval: tuple[_dt.date, _dt.date | None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParallelAddressBinding:
    """One or more FI addresses ↔ one or more SV addresses, with a proved relation.

    Invariants (QA3 §4, enforced in ``__post_init__``): all addresses refer to the
    same work; every FI-side ref is FI and every SV-side ref is SV; and the relation
    obeys its cardinality contract. Per-expression node identity stays separate —
    this is a relation/coordination object, never a replacement for expression-local
    nodes.
    """

    fi_addresses: tuple[ExpressionAddressRef, ...]
    sv_addresses: tuple[ExpressionAddressRef, ...]
    relation: ParallelAddressBindingRelation
    binding_scope: AddressBindingScope
    proof_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.fi_addresses and not self.sv_addresses:
            raise ValueError("ParallelAddressBinding must not be empty on both sides")
        fi_langs = {ref.expression.language.value for ref in self.fi_addresses}
        sv_langs = {ref.expression.language.value for ref in self.sv_addresses}
        if fi_langs - {"fi"}:
            raise ValueError(f"ParallelAddressBinding FI side has non-fi expressions: {fi_langs}")
        if sv_langs - {"sv"}:
            raise ValueError(f"ParallelAddressBinding SV side has non-sv expressions: {sv_langs}")
        works = {ref.expression.work.canonical_id for ref in (*self.fi_addresses, *self.sv_addresses)}
        if len(works) != 1:
            raise ValueError(f"ParallelAddressBinding spans different works: {works}")
        n_fi, n_sv = len(self.fi_addresses), len(self.sv_addresses)
        if self.relation is ParallelAddressBindingRelation.EXACT and (n_fi != 1 or n_sv != 1):
            raise ValueError(f"EXACT binding requires 1 FI + 1 SV, got {n_fi}+{n_sv}")
        if self.relation is ParallelAddressBindingRelation.SPLIT and not (n_fi == 1 and n_sv > 1):
            raise ValueError(f"SPLIT requires 1 FI -> N>1 SV, got {n_fi}+{n_sv}")
        if self.relation is ParallelAddressBindingRelation.MERGE and not (n_fi > 1 and n_sv == 1):
            raise ValueError(f"MERGE requires N>1 FI -> 1 SV, got {n_fi}+{n_sv}")
        if self.relation is ParallelAddressBindingRelation.MISSING_IN_FI and not (n_fi == 0 and n_sv >= 1):
            raise ValueError(f"MISSING_IN_FI requires 0 FI + >=1 SV, got {n_fi}+{n_sv}")
        if self.relation is ParallelAddressBindingRelation.MISSING_IN_SV and not (n_fi >= 1 and n_sv == 0):
            raise ValueError(f"MISSING_IN_SV requires >=1 FI + 0 SV, got {n_fi}+{n_sv}")
