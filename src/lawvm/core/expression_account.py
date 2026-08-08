"""``core.expression_account`` — QA2 expression/effect/state-claim constitution.

The small, additive core module that ``pro_on_fin_swe_dual_support_2026-08-07_qa2.md``
requires to precede the first P4 vertical. It carries the identity and claim types
for the bilingual (FI↔SV) program as **frozen, slots dataclasses** — nothing here
mutates or reinterprets existing core; it is the type layer new production paths
(P4, observed/replayed rails, the collision classifier) consume.

Three ideas are load-bearing and must stay distinct (QA2 §1 / §19):

* **Expression identity excludes build provenance.** ``LegalExpressionRef`` is
  ``(work_id, language)`` only. Parser version, grammar profile, source bundle,
  normalization profile and certificate status belong in ``ExpressionBuildContext``
  — the Swedish expression is the same legal expression when LawVM improves its
  parser or Finlex republishes XML.
* **Address equality is proved, not constructed.** ``LegalAddress`` stays
  unchanged and language-neutral; cross-expression correspondence is asserted
  through ``ParallelAddressBinding``, never assumed by shared node identity.
* **Observed and replayed states are separate immutable claims over possibly
  shared state values.** ``ObservedStateClaim`` (``versioned_observed``) and
  ``ReplayedStateClaim`` never collapse into one row whose status flips; the
  bridge is ``ExpressionStateAgreement``.

Status: **experimental/RC** (QA2 §4) — a canonical deterministic representation is
landed, but the right to replace it after independent Swedish parsing, multi-member
groups, move/renumber, temporary rails and scope effects is reserved. Fields whose
QA2 type does not yet exist in the codebase (``source_span``, ``source_anchor``,
``lineage_effect``) are carried as opaque ``str`` tokens and MUST be treated as
experimental.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Optional

from lawvm.core.canonical_intent import CoverageMode
from lawvm.core.ir import LegalAddress, ScopePredicate
from lawvm.core.semantic_types import FacetKind, StructuralAction


# ---------------------------------------------------------------------------
# Expression identity (QA2 §2 / D1)
# ---------------------------------------------------------------------------


class LanguageTag(StrEnum):
    """Internal language tag. External Finlex codes are adapter values, not core identity."""

    FI = "fi"
    SV = "sv"


def finlex_language_to_tag(code: str) -> LanguageTag:
    """Map the Finlex archive code (``fin``/``swe``) to the core language tag.

    Raises ``ValueError`` on an unmapped code — a core language is never guessed.
    """
    mapped = {"fin": LanguageTag.FI, "swe": LanguageTag.SV}.get(code)
    if mapped is None:
        raise ValueError(f"unmapped Finlex language code {code!r}")
    return mapped


def language_tag_to_finlex(tag: LanguageTag) -> str:
    return {"fi": "fin", "sv": "swe"}[tag.value]


@dataclass(frozen=True, slots=True)
class LegalExpressionRef:
    """Expression identity = work + language. Nothing else.

    ``work_id`` is the jurisdiction-prefixed work (``fi:act:301/2004``) shared by
    both expressions; there is NO ``sv:act:`` work. Parser/profile/bundle/cert
    provenance lives in ``ExpressionBuildContext``, never here.
    """

    work_id: str
    language: LanguageTag

    def derived_id(self) -> str:
        """Canonical derived expression identifier (projection, not identity)."""
        return f"{self.work_id}@{self.language.value}"


@dataclass(frozen=True, slots=True)
class ExpressionBuildContext:
    """Build provenance for one expression — NOT part of expression identity."""

    expression: LegalExpressionRef
    language_profile_id: str
    source_bundle_version_id: str
    normalization_profile_id: str
    build_profile_id: str


@dataclass(frozen=True, slots=True)
class ExpressionAddressRef:
    """One observed source fact: an address within one expression.

    ``LegalAddress`` itself stays language-neutral and unchanged; the same path
    may occur in both expressions, but their correspondence is asserted through
    a ``ParallelAddressBinding``, never a shared constructor invariant.
    """

    expression: LegalExpressionRef
    address: LegalAddress


class ExpressionFallbackPolicy(StrEnum):
    """Named policy for cross-expression source fallback (QA2 §2).

    ``FORBID`` is the strict build/check/replay default: a missing Swedish
    expression is a typed missing result, never Finnish bytes. ``PERMISSIVE_INSPECTION``
    allows a visually-labelled substitution in interactive inspection only.
    """

    FORBID = "forbid"
    PERMISSIVE_INSPECTION = "permissive_inspection"


# ---------------------------------------------------------------------------
# Source-occurrence identity (QA2 §5 / D4)
# ---------------------------------------------------------------------------

#: The version-stacked collision phenomenon needs three distinct identities:
#: a source-node occurrence (one concrete node in one manifestation), a legal
#: address (one structural slot in a materialized state), and the realization
#: that relates them. ``LegalAddress`` is NOT given a version suffix.


class RepresentationRole(StrEnum):
    """What one source occurrence represents inside its manifestation (QA2 §5)."""

    OPERATIVE = "operative"
    HISTORICAL_RETAINED = "historical_retained"
    QUOTED = "quoted"
    EDITORIAL = "editorial"
    SUPERSEDED = "superseded"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class SourceNodeOccurrenceRef:
    """One concrete node in one source manifestation.

    ``raw_eid`` is the source ``eId`` verbatim (e.g. ``...para_2v20100758``);
    ``source_span``/``source_anchor`` are opaque experimental tokens until the
    QA2 span/anchor types are landed in core.
    """

    expression: LegalExpressionRef
    source_manifestation_id: str
    raw_eid: str
    source_path: str
    source_span: str
    representation_role: RepresentationRole


class AddressSelectionStatus(StrEnum):
    """Selection status of an ``AddressRealization`` (QA2 §5)."""

    OPERATIVE_SELECTED = "operative_selected"
    AMBIGUOUS = "ambiguous"
    HISTORICAL_ONLY = "historical_only"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class AddressRealization:
    """Candidate mapping from a source occurrence to a legal address slot."""

    source_occurrence_id: str
    legal_address: LegalAddress
    selection_status: AddressSelectionStatus


# ---------------------------------------------------------------------------
# Effect-occurrence core (QA2 §4 / D3)
# ---------------------------------------------------------------------------


class EffectDerivationBasis(StrEnum):
    """How an effect realization was derived (orthogonal strength facts, not a ladder)."""

    INDEPENDENT_LANGUAGE_PARSE = "independent_language_parse"
    FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING = "fi_projected_effect_plus_sv_payload_binding"


class TemporalDerivation(StrEnum):
    """How the effect/state time was derived (QA2 §4 — do not bury in a confidence label)."""

    INDEPENDENTLY_PARSED_SV = "independently_parsed_sv"
    SHARED_INSTRUMENT_METADATA = "shared_instrument_metadata"
    FI_SOURCE_DERIVED = "fi_source_derived"
    UNRESOLVED = "unresolved"


class AtomicityKind(StrEnum):
    """Experimental atomicity vocabulary for an effect occurrence (QA2 §4)."""

    SINGLETON = "singleton"
    GROUP_MEMBER = "group_member"


@dataclass(frozen=True, slots=True)
class ResolvedEffectTime:
    """Resolved effect time with an explicit derivation basis (experimental)."""

    effect_date: Optional[_dt.date] = None
    basis: TemporalDerivation = TemporalDerivation.UNRESOLVED


@dataclass(frozen=True, slots=True)
class CanonicalEffectCore:
    """What state transformation is specified — the language-neutral shape.

    ``applicability`` reuses core ``ScopePredicate``; ``lineage_effect`` is an
    opaque tuple of lineage/migration-event IDs (experimental — QA2's
    ``LineageEffect`` type is not yet landed).
    """

    action: StructuralAction
    affected_work_id: str
    target_addresses: tuple[LegalAddress, ...] = ()
    target_facet: Optional[FacetKind] = None
    coverage_mode: CoverageMode = CoverageMode.EXACT
    applicability: tuple[ScopePredicate, ...] = ()
    lineage_effect: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CanonicalEffectOccurrenceCore:
    """That effect in one legislative event, at one time and order (the FI↔SV unit)."""

    effect_core_id: str
    affecting_work_id: str
    effect_time: ResolvedEffectTime = field(default_factory=ResolvedEffectTime)
    atomicity: AtomicityKind = AtomicityKind.SINGLETON
    group_ordinal: Optional[int] = None
    predecessor_occurrence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExpressionEffectRealization:
    """One language's realization of an effect occurrence (payload + provenance).

    The FI realization carries ``derivation_basis = INDEPENDENT_LANGUAGE_PARSE``;
    the SV realization carries ``FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING``
    until the independent ``sv-FI`` compiler exists. Payload text/hash stays here —
    it never enters ``CanonicalEffectCore``.
    """

    expression: LegalExpressionRef
    effect_occurrence_core_id: str
    source_manifestation_id: str
    source_unit_id: str
    source_span: str
    payload_source_address: Optional[LegalAddress] = None
    payload_hash: Optional[str] = None
    payload_structure_root: Optional[str] = None
    derivation_basis: EffectDerivationBasis = EffectDerivationBasis.INDEPENDENT_LANGUAGE_PARSE
    parser_witness_ids: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# State claims: observed vs replayed (QA2 §6 / D5) + minimal bitemporal (D8)
# ---------------------------------------------------------------------------


class StateDerivationType(StrEnum):
    """Derivation type of a state claim — separate assurance propositions, not a ladder."""

    OBSERVED_CHECKPOINT = "observed_checkpoint"
    REPLAYED_DERIVATION = "replayed_derivation"
    COUNTERFACTUAL_DERIVATION = "counterfactual_derivation"
    MANUAL_RECONSTRUCTION = "manual_reconstruction"


@dataclass(frozen=True, slots=True)
class StateCoordinate:
    """Minimal bitemporal coordinate (QA2 §12 / D8).

    ``legal_as_of`` is the claimed legal-state date; ``keeper_version_tag`` and
    ``keeper_date_consolidated`` are the source-side facts; ``source_account_head``
    names the immutable source account. ``dateConsolidated`` is NOT automatically
    an amendment's effect date.
    """

    legal_as_of: Optional[_dt.date] = None
    keeper_version_tag: Optional[str] = None
    keeper_date_consolidated: Optional[_dt.date] = None
    source_account_head: str = ""


@dataclass(frozen=True, slots=True)
class ExpressionStateValue:
    """A materialized expression state; roots may deduplicate across derivations."""

    expression: LegalExpressionRef
    state_coordinate: StateCoordinate
    state_root: str
    address_universe_root: str


@dataclass(frozen=True, slots=True)
class ObservedStateClaim:
    """versioned_observed provenance — 'the Swedish expression published in the
    selected Finlex consolidated manifestation'. NOT a replay proof."""

    state_value_id: str
    source_manifestation_id: str
    source_bundle_version_id: str
    source_account_head: str
    keeper_version_tag: str
    keeper_date_consolidated: Optional[_dt.date] = None


@dataclass(frozen=True, slots=True)
class ReplayedStateClaim:
    """Replay-derived provenance over the same state value (never overwrites observed)."""

    state_value_id: str
    transition_account_root: str
    base_state_claim_id: str
    effect_occurrence_ids: tuple[str, ...] = ()
    replay_profile_id: str = ""


@dataclass(frozen=True, slots=True)
class ExpressionStateAgreement:
    """The bridge between an observed and a replayed claim (QA2 §6)."""

    observed_claim_id: str
    replayed_claim_id: str
    comparison_profile_id: str
    raw_relation: str
    normative_relation: str
    residual_ids: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Parallel address alignment (QA1 §3.5 / QA2 §2)
# ---------------------------------------------------------------------------


class ParallelAddressBindingRelation(StrEnum):
    """Relation of an alignment edge between the two expressions."""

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


@dataclass(frozen=True, slots=True)
class ParallelAddressBinding:
    """One or more FI addresses ↔ one or more SV addresses, with a proved relation.

    Per-expression node identity stays separate; this is a relation/coordination
    object, never a replacement for expression-local nodes (QA2 §13).
    """

    fi_addresses: tuple[ExpressionAddressRef, ...]
    sv_addresses: tuple[ExpressionAddressRef, ...]
    relation: ParallelAddressBindingRelation
    proof_refs: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Expected-expression policy schema (QA1 Q1 / QA2 §8) — the ENGINEERING SCHEMA only.
# LawVM does not itself decide which work kinds are legally bilingual.
# ---------------------------------------------------------------------------


class ExpectedExpressionStatus(StrEnum):
    """Terminal status for one (work, source role) × expected-language cell."""

    EXPECTED_AND_PRESENT = "expected_and_present"
    EXPECTED_KEEPER_MISSING = "expected_keeper_missing"
    EXPECTED_ARCHIVE_MISSING = "expected_archive_missing"
    NOT_EXPECTED_UNDER_POLICY = "not_expected_under_policy"
    REQUIREMENT_UNKNOWN = "requirement_unknown"
    UNSUPPORTED_WORK_KIND = "unsupported_work_kind"


@dataclass(frozen=True, slots=True)
class ExpectedExpressionPolicy:
    """A versioned, sourced policy entry: which languages a work kind requires.

    The policy itself is legal research (Constitution §79 + Finlex publication
    practice); core only hosts the carrier. ``expected_languages`` is the governed
    set, ``status`` the terminal cell status.
    """

    jurisdiction: str
    work_kind: str
    issuance_period: Optional[tuple[_dt.date, _dt.date]] = None
    special_legal_regime: Optional[str] = None
    source_role: Optional[str] = None
    expected_languages: frozenset[LanguageTag] = frozenset({LanguageTag.FI})
    status: ExpectedExpressionStatus = ExpectedExpressionStatus.REQUIREMENT_UNKNOWN
