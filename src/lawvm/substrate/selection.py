"""``StateSelectionIndex`` v0 — the sparse selection-index objects + multi-root.

Spec:  (object schemas §3, profiles
§4, status/block algebra §5, universe §6, root construction §7) with shared
conventions (canonical-JSON
§1, root functions §2, the additive ``selection_index_root`` split §2.4) and the
six frozen decisions of ``DISTRIBUTABLE_LAW_SUBSTRATE_DESIGN.md §21``.

This module is the load-bearing replacement for dense ``active_at``: an
engine-authored, certificate-rooted, **sparse** map from a declared selection
query — ``(effect_date, account_version, branch, scope, query_profile)`` — to a
selected ``node_version`` *or* a typed non-selection reason. The browser does
**interval lookup only** (§8) and never performs temporal legal reasoning; the
hard temporal semantics live in the :class:`ApplicabilityFact` objects the
engine produces.

Every object is a frozen ``@dataclass(frozen=True, slots=True)`` carrying a
``to_canonical_dict()`` (the ``lawvm.canonical_json.v1`` body, NFC-normalized at
construction, **without** its own id) and a computed ``@property <name>_id``
derived as ``leaf_hash(domain, body_without_id)`` — mirroring
:class:`lawvm.substrate.manifest.PackManifest`. The id is never a member of the
body it hashes (§1.3).

The module is jurisdiction-NEUTRAL. ``corpus_version`` / account tokens are
plain strings of the form ``"<j>:corpus:<date>"`` (e.g. ``"fi:corpus:2026-06-21"``)
or the bare ``"corpus:<date>"`` form used in the spec examples — never an
imported P1 ``SourceBundleVersion`` object.
"""

from dataclasses import dataclass, field, replace
from enum import Enum, StrEnum
from itertools import combinations, product
from typing import TYPE_CHECKING, ClassVar
from collections.abc import Iterable, Mapping, Sequence

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, map_root, set_root

if TYPE_CHECKING:
    from lawvm.core.ir import ProvisionTimeline, ProvisionVersion
    from lawvm.core.timeline_selection import VersionSelectionResult
    from lawvm.substrate.source import SourceBundleVersion

# --------------------------------------------------------------------------- #
# Schemas + domains                                                           #
# --------------------------------------------------------------------------- #

_SCHEMA_APPLICABILITY_FACT = "lawvm.applicability_fact.v1"
_SCHEMA_SELECTION_ROW = "lawvm.selection_row.v1"
_SCHEMA_CANDIDATE_SET = "lawvm.selection_candidate_set.v1"
_SCHEMA_SCOPE_PREDICATE = "lawvm.scope_predicate.v1"
SCHEMA_SELECTION_PROFILE = "lawvm.selection_profile.v1"
_SCHEMA_SELECTION_UNIVERSE = "lawvm.selection_universe.v1"

# Leaf-hash domains (one per object kind; never reused across kinds).
_DOMAIN_APPLICABILITY_FACT = "applicability_fact"
_DOMAIN_SELECTION_ROW = "selection_row"
_DOMAIN_CANDIDATE_SET = "selection_candidate_set"
_DOMAIN_SCOPE_PREDICATE = "scope_predicate"
_DOMAIN_SELECTION_PROFILE = "selection_profile"
_DOMAIN_SELECTION_UNIVERSE = "selection_universe"

class SelectionError(ValueError):
    """A StateSelectionIndex object violates a v0 schema invariant."""


# --------------------------------------------------------------------------- #
# Closed enums (frozen vocabularies)                                          #
# --------------------------------------------------------------------------- #

# §3.4 / design §21 #5 — ScopePredicate is CLOSED at the substrate boundary.
# A browser must never silently evaluate an unsupported dimension; the richer
# frontend form projects to closed-or-`unsupported`.
SCOPE_DIMENSIONS: tuple[str, ...] = (
    "territory",
    "extent",
    "sector",
    "person_class",
    "contingency",
)
SCOPE_PREDICATE_STATUSES: frozenset[str] = frozenset(
    {"total", "ambiguous", "unsupported"}
)

# §5 — top-level selection statuses (kept small; block_reason carries detail).
SELECTION_STATUSES: frozenset[str] = frozenset(
    {
        "selected",
        "absent",
        "ambiguous_missing_scope",
        "blocked",
        "out_of_scope",
        "unsupported_profile",
    }
)

# §5 — block_reason algebra (only meaningful when status == "blocked").
BLOCK_REASONS: frozenset[str] = frozenset(
    {
        "timeline_unverified",
        "expiry_unverified",
        "contingent_commencement_unresolved",
        "event_bound_unresolved",
        "source_policy_unclassified",
        "same_day_precedence_unresolved",
        "scope_predicate_unsupported",
        "source_artifacts_missing",
        "temporal_doctrine_unmodeled",
    }
)

# §3.1 — applicability-fact rails (the richer substrate field over variant_kind).
RAILS: frozenset[str] = frozenset(
    {"permanent", "temporary", "proposal", "tombstone", "expired"}
)

# §3.1 — temporal-basis kinds (why one date is insufficient).
TEMPORAL_BASIS_KINDS: frozenset[str] = frozenset(
    {
        "fixed_date",
        "relative_duration",
        "event_bound",
        "contingent",
        "retroactive",
        "source_checkpoint",
    }
)

# §3.1 — precedence classes.
PRECEDENCE_CLASSES: frozenset[str] = frozenset(
    {
        "temporary_over_permanent",
        "same_rail_latest",
        "source_order",
        "explicit_priority",
    }
)

# §4 — the three v0 profiles (clients may not invent profiles).
PROFILE_GOVERNING_TEXT = "lawvm.selection.governing_text.v1"
PROFILE_IN_FORCE_TEXT = "lawvm.selection.in_force_text.v1"
PROFILE_VIEWER_DEFAULT = "lawvm.selection.viewer_default.v1"
V0_PROFILE_IDS: tuple[str, ...] = (
    PROFILE_GOVERNING_TEXT,
    PROFILE_IN_FORCE_TEXT,
    PROFILE_VIEWER_DEFAULT,
)

# Private observation-only migration rule.  A marked candidate set uses an
# outcome-neutral cell coordinate; it does not claim a complete global cell
# universe or authorize certification.
SELECTION_CELL_EXACT_FACT_RC0_RULE_ID = (
    "lawvm.selection_cell.exact_fact_projection.rc0"
)

# This adapter is deliberately an internal foundation.  It does not replace
# the v0 row/candidate schemas or introduce a new persisted root.  The cell is
# the existing RC0 query coordinate; the result below is a separate, typed
# observation that can be derived from the core timeline selector.
SELECTION_RESULT_ADAPTER_RULE_ID = "lawvm.selection_result_adapter.internal.v1"


class SelectionAdapterOutcome(StrEnum):
    """Typed outcome values for the neutral adapter result.

    ``NOT_COMPUTED`` is intentionally separate from ``absent``: an absent
    result is a typed answer from the current timeline selector, whereas
    ``NOT_COMPUTED`` means the adapter was not allowed to treat a producer
    projection as an independently derived answer.
    """

    SELECTED = "selected"
    ABSENT = "absent"
    AMBIGUOUS_MISSING_SCOPE = "ambiguous_missing_scope"
    AMBIGUOUS_EQUAL_RANK = "ambiguous_equal_rank"
    NOT_COMPUTED = "not_computed"


class SelectionAdapterResidualCode(StrEnum):
    """Closed residual vocabulary owned by the neutral selection adapter."""

    PRODUCER_OUTCOME_NOT_AUTHORITY = "selection_producer_outcome_not_authority"
    UNSUPPORTED_SCOPE_DIMENSION = "selection_unsupported_scope_dimension"


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionAdapterResidual:
    """One typed limitation retained by the neutral selection adapter.

    This carrier is evidence/accounting only.  In particular, a residual never
    grants replay or certificate authority; ``blocking`` says only that a
    downstream exact/clean claim must not treat this adapter result as complete.
    """

    code: SelectionAdapterResidualCode
    subject: str
    detail: str
    dimension: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        if type(self.code) is not SelectionAdapterResidualCode:
            raise TypeError(
                "SelectionAdapterResidual.code must be SelectionAdapterResidualCode"
            )
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise SelectionError("SelectionAdapterResidual.subject must be non-empty")
        if not isinstance(self.detail, str) or not self.detail.strip():
            raise SelectionError("SelectionAdapterResidual.detail must be non-empty")
        if not isinstance(self.dimension, str):
            raise TypeError("SelectionAdapterResidual.dimension must be a string")
        if type(self.blocking) is not bool:
            raise TypeError("SelectionAdapterResidual.blocking must be a bool")
        if (
            self.code is SelectionAdapterResidualCode.UNSUPPORTED_SCOPE_DIMENSION
            and not self.dimension
        ):
            raise SelectionError(
                "unsupported scope-dimension residuals must name the dimension"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": SELECTION_RESULT_ADAPTER_RULE_ID,
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "dimension": self.dimension,
            "blocking": self.blocking,
        }


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #

Interval = tuple[str, str | None]
"""Half-open ``[start, end_or_null]`` — end exclusive (OBJECT_MODEL §4)."""


def _interval(value: Interval, *, field_name: str) -> list[JsonValue]:
    """Validate + render a half-open interval to a JSON ``[start, end|null]``."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise SelectionError(
            f"{field_name} must be a 2-element [start, end_or_null] interval, "
            f"got {value!r}"
        )
    start, end = value
    if not isinstance(start, str) or not start:
        raise SelectionError(
            f"{field_name} start must be a non-empty token/date string, got {start!r}"
        )
    if end is not None and (not isinstance(end, str) or not end):
        raise SelectionError(
            f"{field_name} end must be null (open) or a non-empty token/date, got {end!r}"
        )
    if end is not None and end <= start:
        raise SelectionError(
            f"{field_name} is empty or inverted: end ({end!r}) must be > start ({start!r}) "
            f"(half-open, end exclusive)"
        )
    return [start, end]


def _str_list(values: Sequence[str], *, field_name: str) -> list[str]:
    out: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise SelectionError(f"{field_name}[{index}] must be a string, got {value!r}")
        out.append(value)
    return out


# --------------------------------------------------------------------------- #
# §3.4 — ScopePredicate (closed, explicit, finite)                            #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class ScopePredicate:
    """``lawvm.scope_predicate.v1`` — CLOSED at five dimensions (§3.4; design §21 #5).

    ``dimensions`` maps each of :data:`SCOPE_DIMENSIONS` to a sorted, deduped
    list of admitted values; an absent/empty dimension is the wildcard "any".
    ``scope_status`` is one of :data:`SCOPE_PREDICATE_STATUSES`. A browser must
    never silently evaluate an ``unsupported`` predicate — that surfaces as
    ambiguity or a ``scope_predicate_unsupported`` block at selection time, never
    a guess.
    """

    dimensions: Mapping[str, Sequence[str]]
    scope_status: str = "total"

    def __post_init__(self) -> None:
        if self.scope_status not in SCOPE_PREDICATE_STATUSES:
            raise SelectionError(
                f"ScopePredicate.scope_status must be one of "
                f"{sorted(SCOPE_PREDICATE_STATUSES)!r}, got {self.scope_status!r}"
            )
        normalized: dict[str, tuple[str, ...]] = {}
        for key, raw in self.dimensions.items():
            if key not in SCOPE_DIMENSIONS:
                raise SelectionError(
                    f"ScopePredicate dimension {key!r} is not closed-set "
                    f"{SCOPE_DIMENSIONS!r}; an open/unsupported dimension must be "
                    f"declared via scope_status='unsupported', never smuggled as a "
                    f"key (design §21 #5)"
                )
            if isinstance(raw, str):
                raise SelectionError(
                    f"ScopePredicate dimension {key!r} must be a list of values, not a bare string"
                )
            values = sorted({nfc(str(v)) for v in raw if str(v)})
            normalized[key] = tuple(values)
        object.__setattr__(self, "dimensions", normalized)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        """Body sans id. Every closed dimension is present (empty = wildcard)."""
        return {
            "schema": _SCHEMA_SCOPE_PREDICATE,
            "dimensions": {dim: list(self.dimensions.get(dim, ())) for dim in SCOPE_DIMENSIONS},
            "scope_status": self.scope_status,
        }

    @property
    def scope_predicate_id(self) -> str:
        return leaf_hash(_DOMAIN_SCOPE_PREDICATE, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# §3.1 — ApplicabilityFact (engine-produced, the audited basis)              #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalBasis:
    """``temporal_basis`` block of an applicability fact (§3.1)."""

    kind: str
    event_refs: tuple[str, ...] = ()
    finding_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in TEMPORAL_BASIS_KINDS:
            raise SelectionError(
                f"TemporalBasis.kind must be one of {sorted(TEMPORAL_BASIS_KINDS)!r}, "
                f"got {self.kind!r}"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "event_refs": _str_list(self.event_refs, field_name="event_refs"),
            "finding_refs": _str_list(self.finding_refs, field_name="finding_refs"),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ApplicabilityFact:
    """``lawvm.applicability_fact.v1`` — engine-produced audited basis (§3.1).

    Facts alone are **not** enough for the browser to select — they are the
    basis the L1 checker verifies selection rows against.
    """

    work_id: str
    address_id: str
    node_version_id: str
    content_leaf_hash: str
    branch_id: str
    effect_interval: Interval
    enactment_interval: Interval
    account_interval: Interval
    rail: str
    scope_predicate_id: str
    precedence_class: str
    temporal_basis: TemporalBasis
    produced_by_transition_id: str
    residual_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.rail not in RAILS:
            raise SelectionError(
                f"ApplicabilityFact.rail must be one of {sorted(RAILS)!r}, got {self.rail!r}"
            )
        if self.precedence_class not in PRECEDENCE_CLASSES:
            raise SelectionError(
                f"ApplicabilityFact.precedence_class must be one of "
                f"{sorted(PRECEDENCE_CLASSES)!r}, got {self.precedence_class!r}"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_APPLICABILITY_FACT,
            "work_id": self.work_id,
            "address_id": self.address_id,
            "node_version_id": self.node_version_id,
            "content_leaf_hash": self.content_leaf_hash,
            "branch_id": self.branch_id,
            "effect_interval": _interval(self.effect_interval, field_name="effect_interval"),
            "enactment_interval": _interval(
                self.enactment_interval, field_name="enactment_interval"
            ),
            "account_interval": _interval(self.account_interval, field_name="account_interval"),
            "rail": self.rail,
            "scope_predicate_id": self.scope_predicate_id,
            "precedence_class": self.precedence_class,
            "temporal_basis": self.temporal_basis.to_canonical_dict(),
            "produced_by_transition_id": self.produced_by_transition_id,
            "residual_refs": _str_list(self.residual_refs, field_name="residual_refs"),
        }

    @property
    def fact_id(self) -> str:
        return applicability_fact_id_from_canonical_dict(self.to_canonical_dict())


def applicability_fact_id_from_canonical_dict(
    body: Mapping[str, JsonValue],
) -> str:
    """Recompute the exact canonical fact identity from its committed body."""

    return leaf_hash(_DOMAIN_APPLICABILITY_FACT, dict(body))


# --------------------------------------------------------------------------- #
# §3.3 — SelectionCandidateSet (MANDATORY for every nontrivial row)          #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidate:
    """One alternative considered for a selection cell (§3.3 ``candidates[]``)."""

    node_version_id: str
    rail: str
    effect_interval: Interval
    scope_predicate_id: str
    eligible: bool
    rejected_reason: str | None = None

    def __post_init__(self) -> None:
        if self.rail not in RAILS:
            raise SelectionError(
                f"SelectionCandidate.rail must be one of {sorted(RAILS)!r}, got {self.rail!r}"
            )
        if self.eligible and self.rejected_reason is not None:
            raise SelectionError(
                "SelectionCandidate cannot be eligible=True with a rejected_reason "
                "(an eligible candidate was not rejected)"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "node_version_id": self.node_version_id,
            "rail": self.rail,
            "effect_interval": _interval(self.effect_interval, field_name="effect_interval"),
            "scope_predicate_id": self.scope_predicate_id,
            "eligible": self.eligible,
            "rejected_reason": self.rejected_reason,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCellCoordinateRC0:
    """Outcome-neutral query coordinate for RC0 candidate-parity checking.

    ``cell_id`` deliberately excludes the candidate set, selected result,
    status, and decision basis.  The existing ``SelectionRow.selection_key``
    remains the outcome-derived legacy row identity.
    """

    work_id: str
    query_profile_id: str
    profile_content_id: str
    branch_id: str
    address_id: str
    scope_query_id: str
    effect_interval: Interval
    account_interval: Interval
    source_policy_id: str

    def to_identity_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": SELECTION_CELL_EXACT_FACT_RC0_RULE_ID,
            "work_id": self.work_id,
            "query_profile_id": self.query_profile_id,
            "profile_content_id": self.profile_content_id,
            "branch_id": self.branch_id,
            "address_id": self.address_id,
            "scope_query_id": self.scope_query_id,
            "effect_interval": _interval(
                self.effect_interval, field_name="effect_interval"
            ),
            "account_interval": _interval(
                self.account_interval, field_name="account_interval"
            ),
            "source_policy_id": self.source_policy_id,
        }

    @property
    def cell_id(self) -> str:
        return leaf_hash("selection_cell_rc0", self.to_identity_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class OutcomeNeutralSelectionResult:
    """A result carried separately from an outcome-neutral RC0 cell.

    The existing :class:`SelectionRow` remains the persisted/public v0 answer
    and keeps its outcome-derived ``selection_key``.  This internal carrier is
    intentionally not a replacement row: it binds a typed outcome to the
    existing query coordinate and can therefore show that changing an outcome
    does not change the cell identity.

    ``selected_version`` is the typed core timeline object when the current
    core selector produced ``selected``.  It is not converted into a guessed
    node-version id here; identity crosswalk work belongs to the future
    heterogeneous selection owner.  ``replay_authorized`` is always false.
    """

    cell: SelectionCellCoordinateRC0
    outcome: SelectionAdapterOutcome
    selected_version: "ProvisionVersion | None" = None
    required_scope_dimensions: tuple[str, ...] = ()
    precedence_conflict_count: int = 0
    residuals: tuple[SelectionAdapterResidual, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.cell, SelectionCellCoordinateRC0):
            raise TypeError(
                "OutcomeNeutralSelectionResult.cell must be "
                "SelectionCellCoordinateRC0"
            )
        if type(self.outcome) is not SelectionAdapterOutcome:
            raise TypeError(
                "OutcomeNeutralSelectionResult.outcome must be "
                "SelectionAdapterOutcome"
            )
        if self.selected_version is not None:
            # Lazy import avoids making substrate selection import core at module
            # import time (the core promotion carriers already depend on this
            # module).
            from lawvm.core.ir import ProvisionVersion

            if not isinstance(self.selected_version, ProvisionVersion):
                raise TypeError(
                    "OutcomeNeutralSelectionResult.selected_version must be "
                    "ProvisionVersion or None"
                )
        if self.outcome is SelectionAdapterOutcome.SELECTED:
            if self.selected_version is None:
                raise SelectionError("selected adapter result requires selected_version")
        elif self.selected_version is not None:
            raise SelectionError(
                "non-selected adapter result cannot carry selected_version"
            )

        dimensions = tuple(self.required_scope_dimensions)
        if isinstance(self.required_scope_dimensions, str):
            raise TypeError(
                "OutcomeNeutralSelectionResult.required_scope_dimensions must be "
                "an iterable of strings, not a string"
            )
        if any(
            not isinstance(dimension, str) or dimension not in SCOPE_DIMENSIONS
            for dimension in dimensions
        ):
            raise SelectionError(
                "required scope dimensions must use the closed substrate vocabulary"
            )
        if dimensions != tuple(sorted(set(dimensions))):
            raise SelectionError(
                "required scope dimensions must be sorted and duplicate-free"
            )
        if self.outcome is SelectionAdapterOutcome.AMBIGUOUS_MISSING_SCOPE:
            if not dimensions:
                raise SelectionError(
                    "ambiguous_missing_scope adapter result requires dimensions"
                )
        elif dimensions:
            raise SelectionError(
                "required scope dimensions are valid only for missing-scope outcomes"
            )

        if (
            not isinstance(self.precedence_conflict_count, int)
            or isinstance(self.precedence_conflict_count, bool)
            or self.precedence_conflict_count < 0
        ):
            raise TypeError(
                "OutcomeNeutralSelectionResult.precedence_conflict_count must be "
                "a non-negative integer"
            )
        if self.outcome is SelectionAdapterOutcome.AMBIGUOUS_EQUAL_RANK:
            if self.precedence_conflict_count < 1:
                raise SelectionError(
                    "ambiguous_equal_rank adapter result requires a conflict witness"
                )
        elif self.precedence_conflict_count:
            raise SelectionError(
                "precedence conflicts are valid only for equal-rank ambiguity"
            )

        residuals = tuple(self.residuals)
        if any(not isinstance(item, SelectionAdapterResidual) for item in residuals):
            raise TypeError(
                "OutcomeNeutralSelectionResult.residuals must contain "
                "SelectionAdapterResidual"
            )
        object.__setattr__(self, "required_scope_dimensions", dimensions)
        object.__setattr__(
            self,
            "residuals",
            tuple(
                sorted(
                    residuals,
                    key=lambda item: (
                        item.code.value,
                        item.subject,
                        item.dimension,
                        item.detail,
                    ),
                )
            ),
        )

    @property
    def replay_authorized(self) -> bool:
        """The adapter's explicit authority firewall (always false)."""

        return False

    @property
    def has_blocking_residuals(self) -> bool:
        return any(residual.blocking for residual in self.residuals)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        """Render an internal observation body; no v0 public schema is changed."""

        return {
            "rule_id": SELECTION_RESULT_ADAPTER_RULE_ID,
            "cell_id": self.cell.cell_id,
            "outcome": self.outcome.value,
            # Core ``ProvisionVersion`` has no portable node-version id.  The
            # selected object remains typed on the carrier and is deliberately
            # not projected into a guessed identity field.
            "has_selected_version": self.selected_version is not None,
            "required_scope_dimensions": list(self.required_scope_dimensions),
            "precedence_conflict_count": self.precedence_conflict_count,
            "residuals": [residual.to_canonical_dict() for residual in self.residuals],
            "replay_authorized": self.replay_authorized,
        }


class SelectionResultAdapter:
    """Bridge typed core selection to a neutral, non-authorizing result.

    The adapter has two intentionally separate ingress lanes:

    * :meth:`from_timeline` invokes the existing core selector and adapts its
      typed ``VersionSelectionResult``;
    * :meth:`from_public_row` refuses to derive an outcome from a producer row.

    A persisted row's ``selection_status`` and a candidate's ``eligible`` /
    ``rejected_reason`` are transport evidence, not independent selection
    authority.  The latter lane therefore returns ``NOT_COMPUTED`` with a
    blocking residual instead of replaying the producer's answer.
    """

    @staticmethod
    def from_timeline(
        cell: SelectionCellCoordinateRC0,
        timeline: "ProvisionTimeline",
        *,
        as_of: str,
        query_type: str = "governing",
        territory: str | None = None,
        expires_as_of: str = "",
    ) -> OutcomeNeutralSelectionResult:
        from lawvm.core.ir import ProvisionTimeline
        from lawvm.core.timeline_selection import select_active_version_ex

        if not isinstance(cell, SelectionCellCoordinateRC0):
            raise TypeError("SelectionResultAdapter.from_timeline.cell must be RC0 cell")
        if not isinstance(timeline, ProvisionTimeline):
            raise TypeError(
                "SelectionResultAdapter.from_timeline.timeline must be "
                "ProvisionTimeline"
            )
        result = select_active_version_ex(
            timeline,
            as_of,
            query_type=query_type,
            territory=territory,
            expires_as_of=expires_as_of,
        )
        return SelectionResultAdapter.from_typed_timeline_result(
            cell,
            timeline,
            result,
        )

    @staticmethod
    def from_typed_timeline_result(
        cell: SelectionCellCoordinateRC0,
        timeline: "ProvisionTimeline",
        result: "VersionSelectionResult",
    ) -> OutcomeNeutralSelectionResult:
        from lawvm.core.ir import ProvisionTimeline
        from lawvm.core.timeline_selection import VersionSelectionResult

        if not isinstance(cell, SelectionCellCoordinateRC0):
            raise TypeError(
                "SelectionResultAdapter.from_typed_timeline_result.cell must be RC0 cell"
            )
        if not isinstance(timeline, ProvisionTimeline):
            raise TypeError(
                "SelectionResultAdapter.from_typed_timeline_result.timeline must be "
                "ProvisionTimeline"
            )
        if not isinstance(result, VersionSelectionResult):
            raise TypeError(
                "SelectionResultAdapter.from_typed_timeline_result.result must be "
                "VersionSelectionResult"
            )

        unsupported_dimensions = tuple(
            sorted(
                {
                    predicate.dimension
                    for version in timeline.versions
                    for predicate in version.applicability
                    if predicate.dimension not in SCOPE_DIMENSIONS
                }
            )
        )
        residuals = tuple(
            SelectionAdapterResidual(
                code=SelectionAdapterResidualCode.UNSUPPORTED_SCOPE_DIMENSION,
                subject=cell.cell_id,
                dimension=dimension,
                detail=(
                    "core timeline carries typed applicability dimension "
                    f"{dimension!r}, but the substrate adapter's closed scope "
                    "vocabulary does not model it; selection remains an "
                    "observation with a blocking residual"
                ),
            )
            for dimension in unsupported_dimensions
        )

        if result.selection_status == "selected":
            outcome = SelectionAdapterOutcome.SELECTED
        elif result.selection_status == "absent":
            outcome = SelectionAdapterOutcome.ABSENT
        elif result.selection_status == "ambiguous_missing_scope":
            outcome = SelectionAdapterOutcome.AMBIGUOUS_MISSING_SCOPE
        elif result.selection_status == "ambiguous_equal_rank":
            outcome = SelectionAdapterOutcome.AMBIGUOUS_EQUAL_RANK
        else:
            raise SelectionError(
                "core timeline returned an unmapped selection status "
                f"{result.selection_status!r}; add an explicit adapter mapping"
            )
        required_dimensions = tuple(sorted(set(result.required_dimensions)))
        unsupported_required = tuple(
            dimension
            for dimension in required_dimensions
            if dimension not in SCOPE_DIMENSIONS
        )
        if unsupported_required:
            # Do not manufacture an invalid ambiguous result whose required
            # dimension cannot be represented by the closed substrate carrier.
            residuals += tuple(
                SelectionAdapterResidual(
                    code=SelectionAdapterResidualCode.UNSUPPORTED_SCOPE_DIMENSION,
                    subject=cell.cell_id,
                    dimension=dimension,
                    detail=(
                        "core selector required an unsupported scope dimension; "
                        "the neutral adapter cannot promote it to a closed query"
                    ),
                )
                for dimension in unsupported_required
                if dimension not in unsupported_dimensions
            )
            outcome = SelectionAdapterOutcome.NOT_COMPUTED
            required_dimensions = ()

        if outcome is SelectionAdapterOutcome.SELECTED:
            return OutcomeNeutralSelectionResult(
                cell=cell,
                outcome=outcome,
                selected_version=result.version,
                residuals=residuals,
            )
        if outcome is SelectionAdapterOutcome.AMBIGUOUS_MISSING_SCOPE:
            return OutcomeNeutralSelectionResult(
                cell=cell,
                outcome=outcome,
                required_scope_dimensions=required_dimensions,
                residuals=residuals,
            )
        if outcome is SelectionAdapterOutcome.AMBIGUOUS_EQUAL_RANK:
            return OutcomeNeutralSelectionResult(
                cell=cell,
                outcome=outcome,
                precedence_conflict_count=len(result.precedence_conflicts),
                residuals=residuals,
            )
        return OutcomeNeutralSelectionResult(
            cell=cell,
            outcome=outcome,
            residuals=residuals,
        )

    @staticmethod
    def from_public_row(
        cell: SelectionCellCoordinateRC0,
        row: "SelectionRow",
        candidate_set: "SelectionCandidateSet | None" = None,
    ) -> OutcomeNeutralSelectionResult:
        """Refuse producer-authored row status as selection authority."""

        if not isinstance(cell, SelectionCellCoordinateRC0):
            raise TypeError("SelectionResultAdapter.from_public_row.cell must be RC0 cell")
        if not isinstance(row, SelectionRow):
            raise TypeError("SelectionResultAdapter.from_public_row.row must be SelectionRow")
        if candidate_set is not None and not isinstance(candidate_set, SelectionCandidateSet):
            raise TypeError(
                "SelectionResultAdapter.from_public_row.candidate_set must be "
                "SelectionCandidateSet or None"
            )
        return OutcomeNeutralSelectionResult(
            cell=cell,
            outcome=SelectionAdapterOutcome.NOT_COMPUTED,
            residuals=(
                SelectionAdapterResidual(
                    code=SelectionAdapterResidualCode.PRODUCER_OUTCOME_NOT_AUTHORITY,
                    subject=cell.cell_id,
                    detail=(
                        "SelectionRow.selection_status and candidate eligibility/"
                        "rejection fields are producer-authored transport evidence; "
                        "an independently typed selector/checker must derive the "
                        "outcome before any exact or replay claim"
                    ),
                ),
            ),
        )


def adapt_timeline_selection(
    cell: SelectionCellCoordinateRC0,
    timeline: "ProvisionTimeline",
    *,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> OutcomeNeutralSelectionResult:
    """Production-path convenience wrapper for :class:`SelectionResultAdapter`."""

    return SelectionResultAdapter.from_timeline(
        cell,
        timeline,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidateSet:
    """``lawvm.selection_candidate_set.v1`` — the auditable alternatives (§3.3).

    ``selection_key`` is a legacy opaque label unless ``completion_basis`` is
    :data:`SELECTION_CELL_EXACT_FACT_RC0_RULE_ID`; marked new rows carry the
    outcome-neutral RC0 cell id. ``complete`` remains a producer assertion.
    """

    selection_key: str
    candidates: tuple[SelectionCandidate, ...]
    complete: bool = True
    completion_basis: str = "derived_from_applicability_fact_root"

    def __post_init__(self) -> None:
        node_version_ids = [c.node_version_id for c in self.candidates]
        if len(set(node_version_ids)) != len(node_version_ids):
            raise SelectionError(
                "SelectionCandidateSet has duplicate node_version_id candidates; "
                "each alternative must appear once"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_CANDIDATE_SET,
            "selection_key": self.selection_key,
            "candidates": [c.to_canonical_dict() for c in self.candidates],
            "complete": self.complete,
            "completion_basis": self.completion_basis,
        }

    @property
    def candidate_set_id(self) -> str:
        return leaf_hash(_DOMAIN_CANDIDATE_SET, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# §3.2 — SelectionRow (the sparse public answer; replaces dense active_at)    #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class DecisionBasis:
    """``decision_basis`` block of a selection row (§3.2)."""

    selection_rule_id: str
    applicability_fact_refs: tuple[str, ...] = ()
    transition_refs: tuple[str, ...] = ()
    finding_refs: tuple[str, ...] = ()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "selection_rule_id": self.selection_rule_id,
            "applicability_fact_refs": _str_list(
                self.applicability_fact_refs, field_name="applicability_fact_refs"
            ),
            "transition_refs": _str_list(self.transition_refs, field_name="transition_refs"),
            "finding_refs": _str_list(self.finding_refs, field_name="finding_refs"),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionRow:
    """``lawvm.selection_row.v1`` — the sparse public answer (§3.2).

    Rows store **maximal intervals/cells where the selected result is constant**
    — never one row per date (§11 step 7). ``account_interval`` /
    ``source_policy_id`` scope the row to a ``corpus_version`` STRING token so a
    metadata-only republish bumps proof/source roots without invalidating
    legal-state selection (§10.7).

    Status discipline (§5): ``absent`` = no node version exists at this
    address/date/profile; ``out_of_scope`` = versions exist but none match the
    scope query (these are DISTINCT — keep both). ``block_reason`` is set iff
    ``selection_status == "blocked"``. ``selected_node_version_id`` is set iff
    ``selection_status == "selected"``.
    """

    work_id: str
    query_profile_id: str
    branch_id: str
    address_id: str
    scope_query_id: str
    effect_interval: Interval
    account_interval: Interval
    source_policy_id: str
    selection_status: str
    candidate_set_hash: str | None = None
    selected_node_version_id: str | None = None
    required_scope_dimensions: tuple[str, ...] = ()
    block_reason: str | None = None
    decision_basis: DecisionBasis | None = None

    def __post_init__(self) -> None:
        if self.selection_status not in SELECTION_STATUSES:
            raise SelectionError(
                f"SelectionRow.selection_status must be one of "
                f"{sorted(SELECTION_STATUSES)!r}, got {self.selection_status!r}"
            )
        if self.selection_status == "selected" and not self.selected_node_version_id:
            raise SelectionError(
                "a 'selected' row must carry selected_node_version_id (§3.2)"
            )
        if self.selection_status != "selected" and self.selected_node_version_id:
            raise SelectionError(
                f"a non-selected ({self.selection_status!r}) row must not carry "
                f"selected_node_version_id (§5)"
            )
        if self.selection_status == "blocked" and self.block_reason is None:
            raise SelectionError("a 'blocked' row must carry a block_reason (§5)")
        if self.selection_status != "blocked" and self.block_reason is not None:
            raise SelectionError(
                f"block_reason is only valid when selection_status=='blocked', "
                f"got selection_status={self.selection_status!r} (§5)"
            )
        if self.block_reason is not None and self.block_reason not in BLOCK_REASONS:
            raise SelectionError(
                f"block_reason must be one of {sorted(BLOCK_REASONS)!r}, got {self.block_reason!r}"
            )
        if self.selection_status == "ambiguous_missing_scope" and not self.required_scope_dimensions:
            raise SelectionError(
                "an 'ambiguous_missing_scope' row must name the required_scope_dimensions "
                "that disambiguate it (§3.4) — never 'prefer broader/latest'"
            )
        for dim in self.required_scope_dimensions:
            if dim not in SCOPE_DIMENSIONS:
                raise SelectionError(
                    f"required_scope_dimensions entry {dim!r} is not a closed scope dimension "
                    f"{SCOPE_DIMENSIONS!r}"
                )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_SELECTION_ROW,
            "work_id": self.work_id,
            "query_profile_id": self.query_profile_id,
            "branch_id": self.branch_id,
            "address_id": self.address_id,
            "scope_query_id": self.scope_query_id,
            "effect_interval": _interval(self.effect_interval, field_name="effect_interval"),
            "account_interval": _interval(self.account_interval, field_name="account_interval"),
            "source_policy_id": self.source_policy_id,
            "selection_status": self.selection_status,
            "selected_node_version_id": self.selected_node_version_id,
            "candidate_set_hash": self.candidate_set_hash,
            "required_scope_dimensions": list(self.required_scope_dimensions),
            "block_reason": self.block_reason,
            "decision_basis": (
                self.decision_basis.to_canonical_dict() if self.decision_basis is not None else None
            ),
        }

    @property
    def selection_key(self) -> str:
        """Content-addressed legacy row id (wire name ``selection_key``).

        Keyed by the full query coordinate + the selected/blocked outcome, so a
        checker can detect a missing or surplus row against the universe (§6).
        This is not the outcome-neutral RC0 cell id and remains byte-compatible.
        """
        return leaf_hash(_DOMAIN_SELECTION_ROW, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# §4 — SelectionProfile (hashed contract; clients may not invent semantics)   #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionProfile:
    """``lawvm.selection_profile.v1`` — a hashed selection contract (§4).

    A profile fixes ``effect_date_axis``, ``account_axis``, ``branch_axis``,
    ``scope_policy``, ``contingency_policy``, ``retroactivity_policy``,
    ``ultra_activity_policy``. The v0 family mirrors the existing seam's
    ``governing`` vs ``in_force`` semantics lifted into named profiles (§4) —
    not ad-hoc viewer logic. Use :func:`v0_profiles` for the pinned three.
    """

    profile_id: str
    effect_date_axis: str
    account_axis: str
    branch_axis: str
    scope_policy: str
    contingency_policy: str
    retroactivity_policy: str
    ultra_activity_policy: str
    description: str = ""

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_SELECTION_PROFILE,
            "profile_id": self.profile_id,
            "effect_date_axis": self.effect_date_axis,
            "account_axis": self.account_axis,
            "branch_axis": self.branch_axis,
            "scope_policy": self.scope_policy,
            "contingency_policy": self.contingency_policy,
            "retroactivity_policy": self.retroactivity_policy,
            "ultra_activity_policy": self.ultra_activity_policy,
            "description": nfc(self.description),
        }

    @property
    def profile_content_id(self) -> str:
        """Content hash of the profile contract (distinct from the stable ``profile_id``).

        ``profile_id`` is the stable named handle (``lawvm.selection.*.v1``) that
        rows reference; this content id pins the *meaning* so a silently-changed
        contract is detectable under ``selection_profile_root``.
        """
        return leaf_hash(_DOMAIN_SELECTION_PROFILE, self.to_canonical_dict())


def v0_profiles() -> tuple[SelectionProfile, ...]:
    """The three pinned v0 profiles (§4). Reserve-only profiles are excluded.

    * ``governing_text`` — text effective at effect_date (``effective <= as_of``);
    * ``in_force_text`` — additionally gates on enactment/commencement
      (``enacted <= as_of``) and expiry (``expires > as_of``, exclusive);
    * ``viewer_default`` — governing_text on the actual branch under the latest
      account.
    """
    return (
        SelectionProfile(
            profile_id=PROFILE_GOVERNING_TEXT,
            effect_date_axis="effective_le_as_of",
            account_axis="explicit_account_version",
            branch_axis="explicit_branch",
            scope_policy="block_if_unresolved",
            contingency_policy="block_if_unresolved",
            retroactivity_policy="honor_relates_back_if_certified",
            ultra_activity_policy="not_modeled",
            description="text effective at effect_date (governing semantics)",
        ),
        SelectionProfile(
            profile_id=PROFILE_IN_FORCE_TEXT,
            effect_date_axis="effective_le_as_of",
            account_axis="explicit_account_version",
            branch_axis="explicit_branch",
            scope_policy="block_if_unresolved",
            contingency_policy="block_if_unresolved",
            retroactivity_policy="honor_relates_back_if_certified",
            ultra_activity_policy="not_modeled",
            description="additionally gates enacted<=as_of and expires>as_of (exclusive)",
        ),
        SelectionProfile(
            profile_id=PROFILE_VIEWER_DEFAULT,
            effect_date_axis="effective_le_as_of",
            account_axis="latest_account_version",
            branch_axis="actual",
            scope_policy="block_if_unresolved",
            contingency_policy="block_if_unresolved",
            retroactivity_policy="honor_relates_back_if_certified",
            ultra_activity_policy="not_modeled",
            description="public viewer default := governing_text on actual branch, latest account",
        ),
    )


# --------------------------------------------------------------------------- #
# §6 — SelectionUniverse (the keystone; makes omission detectable)            #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionUniverse:
    """``lawvm.selection_universe.v1`` — which questions are covered (§6).

    The highest-risk hash mistake is committing to the rows that *exist* without
    committing to the rows that *should* exist. ``selection_universe_root`` is a
    :func:`lawvm.substrate.roots.map_root` over the expected selection keys
    (``{selection_key: row_object_hash}``), so a checker enforces
    ``domain(rows) == domain(universe)`` — **both shortfall and surplus are
    invalid** (§6).
    """

    work_id: str
    query_profile_ids: tuple[str, ...]
    branch_ids: tuple[str, ...]
    expected_selection_keys: Mapping[str, str]
    address_root: str
    effect_boundary_root: str
    account_boundary_root: str
    scope_query_root: str

    def __post_init__(self) -> None:
        keys = list(self.expected_selection_keys)
        if len(set(keys)) != len(keys):
            raise SelectionError("SelectionUniverse has duplicate expected selection keys")

    @property
    def selection_key_root(self) -> str:
        """``MapRoot`` over ``{selection_key: row_object_hash}`` (the keystone, §6).

        Empty universe is a valid deterministic root (a stub/unprocessed work):
        ``map_root`` over ``{}`` is well-defined. Adding, dropping, or renaming a
        key changes the root — that is what makes omission detectable.
        """
        return map_root("selection_universe", dict(self.expected_selection_keys))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_SELECTION_UNIVERSE,
            "work_id": self.work_id,
            "query_profile_ids": list(self.query_profile_ids),
            "branch_ids": list(self.branch_ids),
            "address_root": self.address_root,
            "effect_boundary_root": self.effect_boundary_root,
            "account_boundary_root": self.account_boundary_root,
            "scope_query_root": self.scope_query_root,
            "selection_key_root": self.selection_key_root,
        }

    @property
    def universe_id(self) -> str:
        return leaf_hash(_DOMAIN_SELECTION_UNIVERSE, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# §7 — The StateSelectionIndex multi-root                                     #
# --------------------------------------------------------------------------- #

# The eight selection sub-roots (§7) over which ``state_selection_root`` is a
# SetRoot. The empty-tail sub-roots (events/residuals/registry) are carried so
# omission of a whole sub-layer is detectable; an empty layer is a valid
# SetRoot over zero leaves.
STATE_SELECTION_SUBROOT_NAMES: tuple[str, ...] = (
    "selection_profile_root",
    "selection_universe_root",
    "scope_predicate_root",
    "applicability_fact_root",
    "candidate_set_root",
    "selection_row_root",
    "temporal_event_root",
    "temporal_residual_root",
)


def _object_root(domain: str, object_hashes: Sequence[str]) -> str:
    """SetRoot over a collection of object hashes (empty = valid empty SetRoot)."""
    return set_root(domain, object_hashes)


@dataclass(frozen=True, slots=True, match_args=False)
class StateSelectionRoots:
    """The eight ``state_selection_root`` children + the combined multi-root (§7).

    ``state_selection_root = set_root(...)`` over the eight named sub-roots.
    This is **one of the four children** of ``selection_index_root`` (the others
    being ``content_leaf_root``, ``node_version_root``, ``projection_root`` —
    OBJECT_MODEL §2.4); it is NOT ``selection_index_root`` itself. The two are
    never conflated (spec §7 "frozen — two distinct roots").
    """

    selection_profile_root: str
    selection_universe_root: str
    scope_predicate_root: str
    applicability_fact_root: str
    candidate_set_root: str
    selection_row_root: str
    temporal_event_root: str
    temporal_residual_root: str

    def subroots(self) -> dict[str, str]:
        return {name: getattr(self, name) for name in STATE_SELECTION_SUBROOT_NAMES}

    @property
    def state_selection_root(self) -> str:
        """``SetRoot`` over the eight sub-roots (§7). Duplicate sub-root → RootError.

        A SetRoot over the sub-root *values* (not a MapRoot over names): the
        eight names are a fixed structural schema, so the set of their hash
        values is the commitment. Sorting + dedup is handled by ``set_root``.
        """
        return set_root("state_selection", self.subroots().values())


def build_state_selection_roots(
    *,
    selection_profile_object_hashes: Sequence[str],
    selection_universe_object_hashes: Sequence[str],
    scope_predicate_object_hashes: Sequence[str],
    applicability_fact_object_hashes: Sequence[str],
    candidate_set_object_hashes: Sequence[str],
    selection_row_object_hashes: Sequence[str],
    temporal_event_object_hashes: Sequence[str] = (),
    temporal_residual_object_hashes: Sequence[str] = (),
) -> StateSelectionRoots:
    """Build the eight sub-roots (each a ``SetRoot`` over its object hashes, §7).

    Empty layers (e.g. ``temporal_event_object_hashes`` in v0) yield a valid
    empty ``SetRoot`` — omission of the whole layer is still committed to.
    """
    return StateSelectionRoots(
        selection_profile_root=_object_root("selection_profile", selection_profile_object_hashes),
        selection_universe_root=_object_root(
            "selection_universe", selection_universe_object_hashes
        ),
        scope_predicate_root=_object_root("scope_predicate", scope_predicate_object_hashes),
        applicability_fact_root=_object_root(
            "applicability_fact", applicability_fact_object_hashes
        ),
        candidate_set_root=_object_root("candidate_set", candidate_set_object_hashes),
        selection_row_root=_object_root("selection_row", selection_row_object_hashes),
        temporal_event_root=_object_root("temporal_event", temporal_event_object_hashes),
        temporal_residual_root=_object_root(
            "temporal_residual", temporal_residual_object_hashes
        ),
    )


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionIndexRoots:
    """The MANIFEST-level ``selection_index_root`` + its four children (§7; OBJECT_MODEL §2.4).

    ``selection_index_root = set_root(...)`` over exactly four children:
    ``{content_leaf_root, node_version_root, state_selection_root,
    projection_root}``. ``content_leaf_root`` / ``node_version_root`` /
    ``projection_root`` are SetRoots owned by the broader object model (passed
    in here); ``state_selection_root`` is the multi-root this module owns.
    """

    content_leaf_root: str
    node_version_root: str
    state_selection_root: str
    projection_root: str

    def children(self) -> dict[str, str]:
        return {
            "content_leaf_root": self.content_leaf_root,
            "node_version_root": self.node_version_root,
            "state_selection_root": self.state_selection_root,
            "projection_root": self.projection_root,
        }

    @property
    def selection_index_root(self) -> str:
        """``SetRoot`` over the four children (§2.4). Duplicate child → RootError."""
        return set_root("selection_index", self.children().values())


def build_selection_index_roots(
    *,
    content_leaf_root: str,
    node_version_root: str,
    state_selection_root: str,
    projection_root: str,
) -> SelectionIndexRoots:
    """Assemble the manifest-level ``selection_index_root`` children (§2.4)."""
    return SelectionIndexRoots(
        content_leaf_root=content_leaf_root,
        node_version_root=node_version_root,
        state_selection_root=state_selection_root,
        projection_root=projection_root,
    )


# --------------------------------------------------------------------------- #
# Finite selection lane (FS3--FS6; internal, observation-only)                #
# --------------------------------------------------------------------------- #

# The v0 objects above are deliberately kept byte-compatible.  The finite lane
# below is a separate typed waist: it can derive a bounded question surface and
# its answer without changing the v0/public row or root contracts.  In
# particular, a finite result is evidence and never a replay permit.
FINITE_SELECTION_RULE_ID = "lawvm.selection.finite.v1"
FINITE_CELL_RULE_ID = "lawvm.selection_cell.finite.v1"
FINITE_CANDIDATE_COMPLETION_RULE_ID = "lawvm.selection_candidate_universe.finite.v1"
FINITE_BLOCKER_DISPLAY_RULE_ID = "lawvm.selection_blocker_display.finite.v1"


class FiniteSelectionError(SelectionError):
    """A finite-selection dossier is malformed or not closed enough to derive."""


class FiniteSelectionStatus(StrEnum):
    SELECTED = "selected"
    ABSENT = "absent"
    AMBIGUOUS_MISSING_SCOPE = "ambiguous_missing_scope"
    BLOCKED = "blocked"
    OUT_OF_SCOPE = "out_of_scope"
    UNSUPPORTED_PROFILE = "unsupported_profile"


class FiniteCandidateDisposition(StrEnum):
    ELIGIBLE = "eligible"
    BRANCH_MISMATCH = "branch_mismatch"
    EFFECT_INTERVAL_MISS = "effect_interval_miss"
    ACCOUNT_INTERVAL_MISS = "account_interval_miss"
    ENACTMENT_INTERVAL_MISS = "enactment_interval_miss"
    RAIL_EXCLUDED = "rail_excluded"
    SCOPE_MISSING = "scope_missing"
    SCOPE_MISMATCH = "scope_mismatch"
    SCOPE_UNSUPPORTED = "scope_unsupported"
    TEMPORAL_UNRESOLVED = "temporal_unresolved"
    RESIDUAL_BLOCKED = "residual_blocked"
    LOWER_PRECEDENCE = "lower_precedence"
    PRECEDENCE_CONFLICT = "precedence_conflict"


class FiniteResidualEffect(StrEnum):
    BLOCKS = "blocks"
    QUALIFIES = "qualifies"
    PERMITS = "permits"


class FiniteContentState(StrEnum):
    SUBSTANTIVE = "substantive"
    TOMBSTONE = "tombstone"


def _finite_token(value: str, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be an exact string")
    normalized = nfc(value)
    if normalized != normalized.strip() or "\x00" in normalized:
        raise FiniteSelectionError(f"{field_name} must not have boundary whitespace or NUL")
    if not allow_empty and not normalized:
        raise FiniteSelectionError(f"{field_name} must be non-empty")
    return normalized


def _finite_tokens(values: Iterable[str], field_name: str) -> tuple[str, ...]:
    if isinstance(values, str):
        raise TypeError(f"{field_name} must be an iterable of strings, not a string")
    return tuple(sorted({_finite_token(value, field_name) for value in values}))


@dataclass(frozen=True, slots=True, order=True, match_args=False)
class FiniteSelectionInterval:
    """A finite-algebra half-open interval ``[start, end)``.

    The interval axis is deliberately token-based.  A frontend must supply an
    order-preserving canonical date/account vocabulary before this waist; the
    selection layer never reparses source text to invent an ordering.
    ``end=None`` is legal for facts but not for a finite horizon.
    """

    start: str
    end: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", _finite_token(self.start, "interval.start"))
        if self.end is not None:
            object.__setattr__(self, "end", _finite_token(self.end, "interval.end"))
            if self.end <= self.start:
                raise FiniteSelectionError(
                    f"interval.end {self.end!r} must be after interval.start {self.start!r}"
                )

    def overlaps(self, other: "FiniteSelectionInterval") -> bool:
        if not isinstance(other, FiniteSelectionInterval):
            raise TypeError("interval overlap requires FiniteSelectionInterval")
        return (self.end is None or other.start < self.end) and (
            other.end is None or self.start < other.end
        )

    def covers(self, other: "FiniteSelectionInterval") -> bool:
        if not isinstance(other, FiniteSelectionInterval):
            raise TypeError("interval coverage requires FiniteSelectionInterval")
        return self.start <= other.start and (
            self.end is None
            or (other.end is not None and other.end <= self.end)
        )

    def clip(self, horizon: "FiniteSelectionInterval") -> "FiniteSelectionInterval | None":
        if not self.overlaps(horizon):
            return None
        start = max(self.start, horizon.start)
        if self.end is None:
            end = horizon.end
        elif horizon.end is None:
            end = self.end
        else:
            end = min(self.end, horizon.end)
        if end is not None and end <= start:
            return None
        return FiniteSelectionInterval(start, end)

    def to_canonical(self) -> list[JsonValue]:
        return [self.start, self.end]


def finite_atomic_intervals(
    horizon: FiniteSelectionInterval,
    intervals: Iterable[FiniteSelectionInterval],
    *,
    extra_boundaries: Iterable[str] = (),
) -> tuple[FiniteSelectionInterval, ...]:
    """Derive a total, non-overlapping partition of a closed horizon.

    Boundaries are taken only from typed intervals and explicit typed boundary
    carriers.  A horizon with ``end=None`` is rejected because no finite exact
    universe can account for its terminal cell.
    """

    if not isinstance(horizon, FiniteSelectionInterval):
        raise TypeError("horizon must be FiniteSelectionInterval")
    if horizon.end is None:
        raise FiniteSelectionError("finite selection requires a closed horizon")
    boundaries: set[str] = {horizon.start, horizon.end}
    for interval in intervals:
        if not isinstance(interval, FiniteSelectionInterval):
            raise TypeError("partition intervals must be FiniteSelectionInterval")
        clipped = interval.clip(horizon)
        if clipped is not None:
            boundaries.add(clipped.start)
            if clipped.end is not None:
                boundaries.add(clipped.end)
    for boundary in extra_boundaries:
        token = _finite_token(boundary, "typed boundary")
        if horizon.start < token < horizon.end:
            boundaries.add(token)
    ordered = sorted(boundaries)
    cells = tuple(
        FiniteSelectionInterval(left, right)
        for left, right in zip(ordered, ordered[1:], strict=False)
    )
    if not cells or cells[0].start != horizon.start or cells[-1].end != horizon.end:
        raise FiniteSelectionError("typed boundaries failed to cover the declared horizon")
    return cells


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionBoundary:
    """A named temporal/account boundary supplied by an owning typed waist."""

    token: str
    owner_ref: str
    axis: str = "effect"

    def __post_init__(self) -> None:
        object.__setattr__(self, "token", _finite_token(self.token, "boundary.token"))
        object.__setattr__(self, "owner_ref", _finite_token(self.owner_ref, "boundary.owner_ref"))
        if self.axis not in {"effect", "account"}:
            raise FiniteSelectionError("boundary.axis must be 'effect' or 'account'")

    def to_canonical(self) -> dict[str, JsonValue]:
        """Return the complete owner-boundary witness.

        The owner reference is load-bearing evidence: two typed owners may
        supply the same boundary token while representing different temporal
        or account facts.  Keeping it in the canonical row prevents the
        derived cell intervals from becoming a lossy substitute for the
        boundary owner.
        """

        return {
            "token": self.token,
            "owner_ref": self.owner_ref,
            "axis": self.axis,
        }

    @property
    def boundary_id(self) -> str:
        return leaf_hash("selection_boundary_finite", self.to_canonical())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "token": self.token,
            "owner_ref": self.owner_ref,
            "axis": self.axis,
        }


class SelectionPartitionResidualCode(StrEnum):
    """Typed failures retained by the finite partition adapter."""

    UNRESOLVED_BOUNDARY = "selection_partition_unresolved_boundary"
    BOUNDARY_AXIS_MISMATCH = "selection_partition_boundary_axis_mismatch"
    BOUNDARY_OUTSIDE_HORIZON = "selection_partition_boundary_outside_horizon"
    DUPLICATE_BOUNDARY = "selection_partition_duplicate_boundary"


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionPartitionResidual:
    """One unresolved or malformed boundary witness.

    A residual belongs to the partition seam, not to a candidate result.  It
    is therefore carried before cell enumeration and can block derivation
    without being converted into a guessed interval or a selector status.
    """

    code: SelectionPartitionResidualCode
    subject: str
    detail: str
    axis: str
    blocking: bool = True

    def __post_init__(self) -> None:
        if type(self.code) is not SelectionPartitionResidualCode:
            raise TypeError("partition residual code must be SelectionPartitionResidualCode")
        object.__setattr__(self, "subject", _finite_token(self.subject, "partition residual.subject"))
        object.__setattr__(self, "detail", _finite_token(self.detail, "partition residual.detail"))
        object.__setattr__(self, "axis", _finite_token(self.axis, "partition residual.axis"))
        if self.axis not in {"effect", "account"}:
            raise FiniteSelectionError("partition residual axis must be 'effect' or 'account'")
        if type(self.blocking) is not bool:
            raise TypeError("partition residual blocking must be bool")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_partition_residual.internal.v1",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "axis": self.axis,
            "blocking": self.blocking,
        }

    @property
    def residual_id(self) -> str:
        return leaf_hash("selection_partition_residual", self.to_canonical_dict())


class SelectionPartitionError(FiniteSelectionError):
    """A partition cannot be derived while blocking residuals remain."""

    def __init__(self, residuals: tuple[SelectionPartitionResidual, ...]) -> None:
        if not residuals or any(type(item) is not SelectionPartitionResidual for item in residuals):
            raise TypeError("partition error requires typed residuals")
        self.residuals = tuple(sorted(residuals, key=lambda item: item.residual_id))
        residual_ids = ", ".join(item.residual_id for item in self.residuals)
        super().__init__(f"finite selection partition is unresolved: {residual_ids}")


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionPartitionInput:
    """Typed owner input for one finite effect or account partition.

    The old selector accepted boundary tokens directly.  This adapter keeps
    every boundary attached to its typed owner and retains unresolved boundary
    residuals before any intervals are enumerated.  It is an evidence seam:
    it neither interprets source text nor grants selection/replay authority.
    """

    axis: str
    horizon: FiniteSelectionInterval
    intervals: tuple[FiniteSelectionInterval, ...] = ()
    boundaries: tuple[FiniteSelectionBoundary, ...] = ()
    residuals: tuple[SelectionPartitionResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "axis", _finite_token(self.axis, "partition.axis"))
        if self.axis not in {"effect", "account"}:
            raise FiniteSelectionError("partition axis must be 'effect' or 'account'")
        if type(self.horizon) is not FiniteSelectionInterval:
            raise TypeError("partition horizon must be exactly FiniteSelectionInterval")
        if self.horizon.end is None:
            raise FiniteSelectionError("partition horizon must be closed")
        if type(self.intervals) is not tuple:
            raise TypeError("partition intervals must be tuple[FiniteSelectionInterval, ...]")
        if any(type(item) is not FiniteSelectionInterval for item in self.intervals):
            raise TypeError("partition intervals must contain FiniteSelectionInterval values")
        if type(self.boundaries) is not tuple:
            raise TypeError("partition boundaries must be tuple[FiniteSelectionBoundary, ...]")
        if any(type(item) is not FiniteSelectionBoundary for item in self.boundaries):
            raise TypeError("partition boundaries must contain FiniteSelectionBoundary values")
        if type(self.residuals) is not tuple:
            raise TypeError("partition residuals must be tuple[SelectionPartitionResidual, ...]")
        if any(type(item) is not SelectionPartitionResidual for item in self.residuals):
            raise TypeError("partition residuals must contain SelectionPartitionResidual values")
        if any(item.axis != self.axis for item in self.residuals):
            raise FiniteSelectionError("partition residual axis differs from partition axis")
        object.__setattr__(
            self,
            "intervals",
            tuple(
                sorted(
                    self.intervals,
                    key=lambda item: (
                        item.start,
                        item.end is None,
                        item.end or "",
                    ),
                )
            ),
        )
        object.__setattr__(
            self,
            "boundaries",
            tuple(sorted(self.boundaries, key=lambda item: (item.axis, item.token, item.owner_ref))),
        )
        object.__setattr__(
            self,
            "residuals",
            tuple(sorted(self.residuals, key=lambda item: item.residual_id)),
        )

    @property
    def boundary_residuals(self) -> tuple[SelectionPartitionResidual, ...]:
        """Derive only deterministic boundary-accounting residuals."""

        derived: list[SelectionPartitionResidual] = []
        seen_ids: set[str] = set()
        horizon_end = self.horizon.end
        if horizon_end is None:
            raise FiniteSelectionError("partition horizon must be closed")
        for boundary in self.boundaries:
            if boundary.axis != self.axis:
                derived.append(
                    SelectionPartitionResidual(
                        code=SelectionPartitionResidualCode.BOUNDARY_AXIS_MISMATCH,
                        subject=boundary.boundary_id,
                        detail=(
                            f"boundary axis {boundary.axis!r} cannot populate "
                            f"{self.axis!r} partition"
                        ),
                        axis=self.axis,
                    )
                )
                continue
            if boundary.boundary_id in seen_ids:
                derived.append(
                    SelectionPartitionResidual(
                        code=SelectionPartitionResidualCode.DUPLICATE_BOUNDARY,
                        subject=boundary.boundary_id,
                        detail="the same typed boundary owner was supplied more than once",
                        axis=self.axis,
                    )
                )
                continue
            seen_ids.add(boundary.boundary_id)
            if boundary.token < self.horizon.start or boundary.token > horizon_end:
                derived.append(
                    SelectionPartitionResidual(
                        code=SelectionPartitionResidualCode.BOUNDARY_OUTSIDE_HORIZON,
                        subject=boundary.boundary_id,
                        detail=(
                            f"boundary token {boundary.token!r} lies outside the "
                            f"closed horizon {self.horizon.to_canonical()!r}"
                        ),
                        axis=self.axis,
                    )
                )
        return tuple(sorted(derived, key=lambda item: item.residual_id))

    @property
    def all_residuals(self) -> tuple[SelectionPartitionResidual, ...]:
        """Complete deterministic residual population for this input."""

        return tuple(
            sorted(
                (*self.residuals, *self.boundary_residuals),
                key=lambda item: item.residual_id,
            )
        )

    @property
    def blocking_residuals(self) -> tuple[SelectionPartitionResidual, ...]:
        return tuple(item for item in self.all_residuals if item.blocking)

    @property
    def resolved(self) -> bool:
        return not self.blocking_residuals

    def derive_cells(self) -> tuple[FiniteSelectionInterval, ...]:
        """Enumerate cells only after typed boundary validation succeeds."""

        blocking = self.blocking_residuals
        if blocking:
            raise SelectionPartitionError(blocking)
        return finite_atomic_intervals(
            self.horizon,
            self.intervals,
            extra_boundaries=(
                boundary.token
                for boundary in self.boundaries
                if boundary.axis == self.axis
            ),
        )

    @property
    def partition_root(self) -> str:
        cells: tuple[FiniteSelectionInterval, ...] | None
        if self.resolved:
            cells = self.derive_cells()
        else:
            cells = None
        return leaf_hash(
            "selection_partition_input",
            {
                **self.to_canonical_dict(include_root=False),
                "cells": [cell.to_canonical() for cell in cells] if cells is not None else None,
            },
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.selection_partition_input.internal.v1",
            "axis": self.axis,
            "horizon": self.horizon.to_canonical(),
            "intervals": [item.to_canonical() for item in self.intervals],
            "boundaries": [item.to_canonical() for item in self.boundaries],
            "residuals": [item.to_canonical_dict() for item in self.all_residuals],
            "replay_authorized": False,
        }
        if include_root:
            body["partition_root"] = self.partition_root
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionBinding:
    """Explicit work/source/time/account binding for one finite dossier.

    ``source_bundle_root`` and ``source_policy_id`` are evidence bindings, not
    source-selection authority.  The finite lane only proves that all cells
    were derived under this exact binding.
    """

    work_id: str
    source_bundle_root: str
    source_policy_id: str
    effect_horizon: FiniteSelectionInterval
    account_horizon: FiniteSelectionInterval

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_id", _finite_token(self.work_id, "binding.work_id"))
        object.__setattr__(
            self,
            "source_bundle_root",
            _finite_token(self.source_bundle_root, "binding.source_bundle_root"),
        )
        object.__setattr__(
            self,
            "source_policy_id",
            _finite_token(self.source_policy_id, "binding.source_policy_id"),
        )
        if not isinstance(self.effect_horizon, FiniteSelectionInterval):
            raise TypeError("binding.effect_horizon must be FiniteSelectionInterval")
        if not isinstance(self.account_horizon, FiniteSelectionInterval):
            raise TypeError("binding.account_horizon must be FiniteSelectionInterval")
        if self.effect_horizon.end is None or self.account_horizon.end is None:
            raise FiniteSelectionError("binding horizons must be closed")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": FINITE_SELECTION_RULE_ID,
            "work_id": self.work_id,
            "source_bundle_root": self.source_bundle_root,
            "source_policy_id": self.source_policy_id,
            "effect_horizon": self.effect_horizon.to_canonical(),
            "account_horizon": self.account_horizon.to_canonical(),
        }

    @property
    def binding_id(self) -> str:
        return leaf_hash("selection_binding_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSourceBundleBinding:
    """Manifest-bound source evidence for a finite selection dossier.

    This adapter is deliberately read-only.  It does not select a source or
    reinterpret unit text; it proves that the finite dataset's committed
    ``source_bundle_root`` names one exact substrate ``SourceBundleVersion``
    and carries the bundle's policy/set-root witnesses alongside the existing
    finite binding.  A mismatched or untyped bundle is a hard residual at the
    adapter boundary rather than an inferred replacement root.
    """

    source_bundle_root: str
    corpus_version: str
    built_under_source_policy: str
    checkable_under_source_policy: str
    manifestation_set_root: str
    source_unit_set_root: str
    correction_event_root: str

    replay_authorized: ClassVar[bool] = False

    @classmethod
    def from_bundle(cls, bundle: "SourceBundleVersion") -> "FiniteSourceBundleBinding":
        from lawvm.substrate.source import SourceBundleVersion as _SourceBundleVersion

        if type(bundle) is not _SourceBundleVersion:
            raise TypeError("bundle must be exactly SourceBundleVersion")
        return cls(
            source_bundle_root=bundle.source_bundle_version_id,
            corpus_version=bundle.corpus_version,
            built_under_source_policy=(
                bundle.built_under_source_policy.value
                if isinstance(bundle.built_under_source_policy, Enum)
                else bundle.built_under_source_policy
            ),
            checkable_under_source_policy=(
                bundle.checkable_under_source_policy.value
                if isinstance(bundle.checkable_under_source_policy, Enum)
                else bundle.checkable_under_source_policy
            ),
            manifestation_set_root=bundle.manifestation_set_root,
            source_unit_set_root=bundle.source_unit_set_root,
            correction_event_root=bundle.correction_event_root,
        )

    def __post_init__(self) -> None:
        for field_name in (
            "source_bundle_root",
            "corpus_version",
            "built_under_source_policy",
            "checkable_under_source_policy",
            "manifestation_set_root",
            "source_unit_set_root",
            "correction_event_root",
        ):
            object.__setattr__(
                self,
                field_name,
                _finite_token(getattr(self, field_name), f"source_binding.{field_name}"),
            )

    def bind_dataset(self, dataset: "FiniteSelectionDataset") -> "FiniteSelectionBinding":
        if type(dataset) is not FiniteSelectionDataset:
            raise TypeError("dataset must be exactly FiniteSelectionDataset")
        if dataset.source_bundle_root != self.source_bundle_root:
            raise FiniteSelectionError(
                "finite dataset source_bundle_root does not match the exact substrate bundle"
            )
        return dataset.binding

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": "lawvm.selection_source_bundle_binding.internal.v1",
            "source_bundle_root": self.source_bundle_root,
            "corpus_version": self.corpus_version,
            "built_under_source_policy": self.built_under_source_policy,
            "checkable_under_source_policy": self.checkable_under_source_policy,
            "manifestation_set_root": self.manifestation_set_root,
            "source_unit_set_root": self.source_unit_set_root,
            "correction_event_root": self.correction_event_root,
            "replay_authorized": False,
        }

    @property
    def binding_id(self) -> str:
        return leaf_hash("selection_source_bundle_binding", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteScopeQuery:
    """A closed, explicitly supplied subset of scope dimensions."""

    dimensions: Mapping[str, Sequence[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        normalized: dict[str, tuple[str, ...]] = {}
        for dimension, values in self.dimensions.items():
            if dimension not in SCOPE_DIMENSIONS:
                raise FiniteSelectionError(
                    f"scope query dimension {dimension!r} is outside the closed vocabulary"
                )
            if isinstance(values, str):
                raise TypeError("scope query values must be an iterable, not a string")
            normalized[dimension] = _finite_tokens(values, f"scope query {dimension}")
            if not normalized[dimension]:
                raise FiniteSelectionError(
                    f"scope query dimension {dimension!r} must have a non-empty value set"
                )
        object.__setattr__(self, "dimensions", normalized)

    def supplied(self, dimension: str) -> bool:
        return dimension in self.dimensions

    def values(self, dimension: str) -> tuple[str, ...]:
        return tuple(self.dimensions.get(dimension, ()))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.scope_query.finite.v1",
            "dimensions": {
                dimension: list(self.values(dimension))
                for dimension in SCOPE_DIMENSIONS
                if self.supplied(dimension)
            },
        }

    @property
    def scope_query_id(self) -> str:
        return leaf_hash("scope_query_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteScopeEvaluation:
    matched: bool
    missing_dimensions: tuple[str, ...] = ()
    unsupported: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "missing_dimensions",
            _finite_tokens(self.missing_dimensions, "scope missing dimension"),
        )
        if any(dimension not in SCOPE_DIMENSIONS for dimension in self.missing_dimensions):
            raise FiniteSelectionError("scope evaluation named an unsupported dimension")
        if self.matched and (self.missing_dimensions or self.unsupported):
            raise FiniteSelectionError("a matched scope cannot be missing or unsupported")


def evaluate_finite_scope(
    predicate: ScopePredicate,
    query: FiniteScopeQuery,
) -> FiniteScopeEvaluation:
    """Evaluate scope using typed closed-dimension subset semantics."""

    if not isinstance(predicate, ScopePredicate):
        raise TypeError("finite scope evaluation requires ScopePredicate")
    if not isinstance(query, FiniteScopeQuery):
        raise TypeError("finite scope evaluation requires FiniteScopeQuery")
    if predicate.scope_status == "unsupported":
        return FiniteScopeEvaluation(matched=False, unsupported=True)

    missing: set[str] = set()
    for dimension in SCOPE_DIMENSIONS:
        admitted = set(predicate.dimensions.get(dimension, ()))
        if not admitted:
            continue
        if not query.supplied(dimension):
            missing.add(dimension)
            continue
        if not set(query.values(dimension)).issubset(admitted):
            return FiniteScopeEvaluation(matched=False)
    if predicate.scope_status == "ambiguous":
        missing.update(
            dimension
            for dimension in SCOPE_DIMENSIONS
            if predicate.dimensions.get(dimension, ())
        )
        if not missing:
            missing.update(SCOPE_DIMENSIONS)
    if missing:
        return FiniteScopeEvaluation(matched=False, missing_dimensions=tuple(sorted(missing)))
    return FiniteScopeEvaluation(matched=True)


@dataclass(frozen=True, slots=True, match_args=False)
class FinitePrecedenceEvidence:
    """Explicit comparison material; IDs and iteration order are never ties."""

    explicit_priority: int = 0
    source_id: str = ""
    source_order: int | None = None
    operation_sequence: int | None = None
    content_state: FiniteContentState = FiniteContentState.SUBSTANTIVE
    proof_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.explicit_priority) is not int or isinstance(self.explicit_priority, bool):
            raise TypeError("precedence.explicit_priority must be an integer")
        object.__setattr__(self, "source_id", _finite_token(self.source_id, "precedence.source_id", allow_empty=True))
        for field_name in ("source_order", "operation_sequence"):
            value = getattr(self, field_name)
            if value is not None and (
                type(value) is not int or isinstance(value, bool) or value < 0
            ):
                raise FiniteSelectionError(
                    f"precedence.{field_name} must be None or a non-negative integer"
                )
        if type(self.content_state) is not FiniteContentState:
            raise TypeError("precedence.content_state must be FiniteContentState")
        object.__setattr__(self, "proof_refs", _finite_tokens(self.proof_refs, "precedence.proof_ref"))
        if self.explicit_priority != 0 and not self.proof_refs:
            raise FiniteSelectionError(
                "non-zero explicit precedence requires a proof reference"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "explicit_priority": self.explicit_priority,
            "source_id": self.source_id,
            "source_order": self.source_order,
            "operation_sequence": self.operation_sequence,
            "content_state": self.content_state.value,
            "proof_refs": list(self.proof_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteApplicabilityFact:
    """Heterogeneous, checker-reconstructible finite selection fact."""

    work_id: str
    address_id: str
    node_version_id: str
    content_leaf_hash: str
    branch_id: str
    effect_interval: FiniteSelectionInterval
    enactment_interval: FiniteSelectionInterval
    account_interval: FiniteSelectionInterval
    rail: str
    scope_predicate: ScopePredicate
    precedence_class: str
    precedence: FinitePrecedenceEvidence
    temporal_basis: TemporalBasis
    produced_by_transition_id: str
    residual_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "address_id",
            "node_version_id",
            "content_leaf_hash",
            "branch_id",
            "produced_by_transition_id",
        ):
            object.__setattr__(self, field_name, _finite_token(getattr(self, field_name), f"fact.{field_name}"))
        for field_name in ("effect_interval", "enactment_interval", "account_interval"):
            if not isinstance(getattr(self, field_name), FiniteSelectionInterval):
                raise TypeError(f"fact.{field_name} must be FiniteSelectionInterval")
        if self.rail not in RAILS:
            raise FiniteSelectionError(f"fact.rail {self.rail!r} is not a closed rail")
        if not isinstance(self.scope_predicate, ScopePredicate):
            raise TypeError("fact.scope_predicate must be ScopePredicate")
        if self.precedence_class not in PRECEDENCE_CLASSES:
            raise FiniteSelectionError(
                f"fact.precedence_class {self.precedence_class!r} is not registered"
            )
        if not isinstance(self.precedence, FinitePrecedenceEvidence):
            raise TypeError("fact.precedence must be FinitePrecedenceEvidence")
        if not isinstance(self.temporal_basis, TemporalBasis):
            raise TypeError("fact.temporal_basis must be TemporalBasis")
        object.__setattr__(self, "residual_refs", _finite_tokens(self.residual_refs, "fact.residual_ref"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.applicability_fact.finite.v1",
            "work_id": self.work_id,
            "address_id": self.address_id,
            "node_version_id": self.node_version_id,
            "content_leaf_hash": self.content_leaf_hash,
            "branch_id": self.branch_id,
            "effect_interval": self.effect_interval.to_canonical(),
            "enactment_interval": self.enactment_interval.to_canonical(),
            "account_interval": self.account_interval.to_canonical(),
            "rail": self.rail,
            "scope_predicate_id": self.scope_predicate.scope_predicate_id,
            "precedence_class": self.precedence_class,
            "precedence": self.precedence.to_canonical_dict(),
            "temporal_basis": self.temporal_basis.to_canonical_dict(),
            "produced_by_transition_id": self.produced_by_transition_id,
            "residual_refs": list(self.residual_refs),
        }

    @property
    def fact_id(self) -> str:
        return leaf_hash("applicability_fact_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteResidualDisposition:
    residual_id: str
    profile_id: str
    effect: FiniteResidualEffect
    block_reason: str | None = None
    policy_root: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "residual_id", _finite_token(self.residual_id, "residual.residual_id"))
        object.__setattr__(self, "profile_id", _finite_token(self.profile_id, "residual.profile_id"))
        if type(self.effect) is not FiniteResidualEffect:
            raise TypeError("residual.effect must be FiniteResidualEffect")
        if self.block_reason is not None:
            object.__setattr__(self, "block_reason", _finite_token(self.block_reason, "residual.block_reason"))
            if self.block_reason not in BLOCK_REASONS:
                raise FiniteSelectionError(f"unknown residual block reason {self.block_reason!r}")
        if self.effect is FiniteResidualEffect.BLOCKS and self.block_reason is None:
            raise FiniteSelectionError("blocking residual disposition requires block_reason")
        if self.effect is not FiniteResidualEffect.BLOCKS and self.block_reason is not None:
            raise FiniteSelectionError("non-blocking residual disposition cannot carry block_reason")
        object.__setattr__(self, "policy_root", _finite_token(self.policy_root, "residual.policy_root", allow_empty=True))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_residual_disposition.finite.v1",
            "residual_id": self.residual_id,
            "profile_id": self.profile_id,
            "effect": self.effect.value,
            "block_reason": self.block_reason,
            "policy_root": self.policy_root,
        }

    @property
    def disposition_id(self) -> str:
        return leaf_hash("selection_residual_disposition_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteBlockerRecord:
    """One exact witness for a finite-selection blocker.

    A blocker is attached to the fact that made a cell non-selectable and,
    when the reason came from residual policy, to the exact residuals that
    caused it.  The record is semantic evidence; ``block_reason`` remains a
    compatibility/display projection selected by ``FINITE_BLOCKER_DISPLAY_RULE_ID``.
    """

    fact_id: str
    reason: str
    residual_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "fact_id", _finite_token(self.fact_id, "blocker.fact_id"))
        object.__setattr__(self, "reason", _finite_token(self.reason, "blocker.reason"))
        if self.reason not in BLOCK_REASONS:
            raise FiniteSelectionError(f"unknown blocker reason {self.reason!r}")
        object.__setattr__(self, "residual_refs", _finite_tokens(self.residual_refs, "blocker.residual_ref"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_blocker_record.finite.v1",
            "fact_id": self.fact_id,
            "reason": self.reason,
            "residual_refs": list(self.residual_refs),
        }

    @property
    def blocker_id(self) -> str:
        return leaf_hash("selection_blocker_record_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteBlockerSet:
    """Canonical set of incomparable blockers for one fact or selection cell."""

    records: tuple[FiniteBlockerRecord, ...] = ()

    def __post_init__(self) -> None:
        if type(self.records) is not tuple:
            raise TypeError("blocker_set.records must be a tuple")
        if any(type(record) is not FiniteBlockerRecord for record in self.records):
            raise TypeError("blocker_set.records must contain FiniteBlockerRecord")
        ordered = tuple(
            sorted(
                self.records,
                key=lambda record: (record.reason, record.fact_id, record.residual_refs),
            )
        )
        if len(set(ordered)) != len(ordered):
            raise FiniteSelectionError("blocker set contains duplicate records")
        object.__setattr__(self, "records", ordered)

    @property
    def display_reason(self) -> str | None:
        """Legacy ``block_reason`` projection; never the semantic blocker set."""

        return self.records[0].reason if self.records else None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_blocker_set.finite.v1",
            "records": [record.to_canonical_dict() for record in self.records],
        }

    @property
    def blocker_set_id(self) -> str:
        return leaf_hash("selection_blocker_set_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FinitePrecedenceOverride:
    winner_fact_id: str
    loser_fact_id: str
    rule_id: str
    proof_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        for field_name in ("winner_fact_id", "loser_fact_id", "rule_id"):
            object.__setattr__(self, field_name, _finite_token(getattr(self, field_name), f"override.{field_name}"))
        object.__setattr__(self, "proof_refs", _finite_tokens(self.proof_refs, "override.proof_ref"))
        if self.winner_fact_id == self.loser_fact_id:
            raise FiniteSelectionError("precedence override cannot be self-referential")
        if not self.proof_refs:
            raise FiniteSelectionError("precedence override requires proof references")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_precedence_override.finite.v1",
            "winner_fact_id": self.winner_fact_id,
            "loser_fact_id": self.loser_fact_id,
            "rule_id": self.rule_id,
            "proof_refs": list(self.proof_refs),
        }

    @property
    def override_id(self) -> str:
        return leaf_hash("selection_precedence_override_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionProfile:
    profile_id: str
    require_enactment: bool = False
    allowed_rails: tuple[str, ...] = ("temporary", "permanent", "tombstone")
    rail_priority: Mapping[str, int] = field(
        default_factory=lambda: {"temporary": 30, "permanent": 20, "tombstone": 20}
    )
    account_axis: str = "explicit_account_version"
    branch_axis: str = "explicit_branch"
    scope_policy: str = "block_if_unresolved"
    contingency_policy: str = "block_if_unresolved"
    retroactivity_policy: str = "honor_relates_back_if_certified"
    ultra_activity_policy: str = "not_modeled"
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _finite_token(self.profile_id, "profile.profile_id"))
        if type(self.require_enactment) is not bool:
            raise TypeError("profile.require_enactment must be bool")
        rails = _finite_tokens(self.allowed_rails, "profile.allowed_rail")
        if any(rail not in RAILS for rail in rails):
            raise FiniteSelectionError("profile.allowed_rails contains an unknown rail")
        if not rails:
            raise FiniteSelectionError("profile must admit at least one rail")
        priorities: dict[str, int] = {}
        for rail, priority in self.rail_priority.items():
            if rail not in RAILS or type(priority) is not int or isinstance(priority, bool):
                raise FiniteSelectionError("profile rail priorities must use closed rails and ints")
            priorities[rail] = priority
        if set(priorities) != set(rails):
            raise FiniteSelectionError("profile rail priority domain must equal allowed rails")
        object.__setattr__(self, "allowed_rails", rails)
        object.__setattr__(self, "rail_priority", priorities)
        for field_name in (
            "account_axis",
            "branch_axis",
            "scope_policy",
            "contingency_policy",
            "retroactivity_policy",
            "ultra_activity_policy",
        ):
            object.__setattr__(self, field_name, _finite_token(getattr(self, field_name), f"profile.{field_name}"))
        object.__setattr__(self, "description", nfc(self.description))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_profile.finite.v1",
            "profile_id": self.profile_id,
            "require_enactment": self.require_enactment,
            "allowed_rails": list(self.allowed_rails),
            "rail_priority": {
                rail: self.rail_priority[rail]
                for rail in sorted(self.rail_priority)
            },
            "account_axis": self.account_axis,
            "branch_axis": self.branch_axis,
            "scope_policy": self.scope_policy,
            "contingency_policy": self.contingency_policy,
            "retroactivity_policy": self.retroactivity_policy,
            "ultra_activity_policy": self.ultra_activity_policy,
            "description": self.description,
        }

    @property
    def profile_content_id(self) -> str:
        return leaf_hash("selection_profile_finite", self.to_canonical_dict())

    def priority(self, rail: str) -> int | None:
        return self.rail_priority.get(rail)


def finite_v1_profiles() -> tuple[FiniteSelectionProfile, ...]:
    """Registered finite profiles, with v0 names but a private finite contract."""

    return (
        FiniteSelectionProfile(
            profile_id=PROFILE_GOVERNING_TEXT,
            require_enactment=False,
            description="finite governing text on the effect axis",
        ),
        FiniteSelectionProfile(
            profile_id=PROFILE_IN_FORCE_TEXT,
            require_enactment=True,
            description="finite in-force text additionally gated by enactment",
        ),
        FiniteSelectionProfile(
            profile_id=PROFILE_VIEWER_DEFAULT,
            account_axis="latest_account_version",
            branch_axis="actual",
            description="finite viewer default under an explicit latest account binding",
        ),
    )


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionCell:
    work_id: str
    profile_id: str
    profile_content_id: str
    branch_id: str
    address_id: str
    scope_query_id: str
    effect_interval: FiniteSelectionInterval
    account_interval: FiniteSelectionInterval
    source_policy_id: str

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "profile_id",
            "profile_content_id",
            "branch_id",
            "address_id",
            "scope_query_id",
            "source_policy_id",
        ):
            object.__setattr__(self, field_name, _finite_token(getattr(self, field_name), f"cell.{field_name}"))
        if not isinstance(self.effect_interval, FiniteSelectionInterval):
            raise TypeError("cell.effect_interval must be FiniteSelectionInterval")
        if not isinstance(self.account_interval, FiniteSelectionInterval):
            raise TypeError("cell.account_interval must be FiniteSelectionInterval")

    def to_identity_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": FINITE_CELL_RULE_ID,
            "work_id": self.work_id,
            "query_profile_id": self.profile_id,
            "profile_content_id": self.profile_content_id,
            "branch_id": self.branch_id,
            "address_id": self.address_id,
            "scope_query_id": self.scope_query_id,
            "effect_interval": self.effect_interval.to_canonical(),
            "account_interval": self.account_interval.to_canonical(),
            "source_policy_id": self.source_policy_id,
        }

    @property
    def cell_id(self) -> str:
        return leaf_hash("selection_cell_finite", self.to_identity_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteCandidateRecord:
    fact_id: str
    node_version_id: str
    rail: str
    disposition: FiniteCandidateDisposition
    eligible: bool
    rejected_reason: str | None = None
    missing_scope_dimensions: tuple[str, ...] = ()
    blocking_residual_refs: tuple[str, ...] = ()
    qualifying_residual_refs: tuple[str, ...] = ()
    blocker_set: FiniteBlockerSet = field(default_factory=FiniteBlockerSet)

    def __post_init__(self) -> None:
        object.__setattr__(self, "fact_id", _finite_token(self.fact_id, "candidate.fact_id"))
        object.__setattr__(self, "node_version_id", _finite_token(self.node_version_id, "candidate.node_version_id"))
        if self.rail not in RAILS:
            raise FiniteSelectionError("candidate.rail is outside the closed rails")
        if type(self.disposition) is not FiniteCandidateDisposition:
            raise TypeError("candidate.disposition must be FiniteCandidateDisposition")
        if type(self.eligible) is not bool:
            raise TypeError("candidate.eligible must be bool")
        if self.eligible != (self.disposition is FiniteCandidateDisposition.ELIGIBLE):
            raise FiniteSelectionError("candidate.eligible must agree with disposition")
        if self.eligible and self.rejected_reason is not None:
            raise FiniteSelectionError("eligible candidate cannot have rejected_reason")
        if not self.eligible and not self.rejected_reason:
            raise FiniteSelectionError("rejected candidate requires rejected_reason")
        object.__setattr__(self, "missing_scope_dimensions", _finite_tokens(self.missing_scope_dimensions, "candidate.missing_scope_dimension"))
        if any(dimension not in SCOPE_DIMENSIONS for dimension in self.missing_scope_dimensions):
            raise FiniteSelectionError("candidate named an unsupported scope dimension")
        object.__setattr__(self, "blocking_residual_refs", _finite_tokens(self.blocking_residual_refs, "candidate.blocking_residual_ref"))
        object.__setattr__(self, "qualifying_residual_refs", _finite_tokens(self.qualifying_residual_refs, "candidate.qualifying_residual_ref"))
        if not isinstance(self.blocker_set, FiniteBlockerSet):
            raise TypeError("candidate.blocker_set must be FiniteBlockerSet")
        if any(
            record.fact_id != self.fact_id
            for record in self.blocker_set.records
        ):
            raise FiniteSelectionError(
                "candidate blocker records must bind the candidate fact_id"
            )
        blocker_residual_refs = tuple(
            sorted(
                {
                    residual_ref
                    for record in self.blocker_set.records
                    for residual_ref in record.residual_refs
                }
            )
        )
        if blocker_residual_refs != self.blocking_residual_refs:
            raise FiniteSelectionError(
                "candidate blocker residual refs must equal its blocker-set refs"
            )
        if self.eligible and self.blocker_set.records:
            raise FiniteSelectionError("eligible candidate cannot carry blocker records")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "fact_id": self.fact_id,
            "node_version_id": self.node_version_id,
            "rail": self.rail,
            "disposition": self.disposition.value,
            "eligible": self.eligible,
            "rejected_reason": self.rejected_reason,
            "missing_scope_dimensions": list(self.missing_scope_dimensions),
            "blocking_residual_refs": list(self.blocking_residual_refs),
            "qualifying_residual_refs": list(self.qualifying_residual_refs),
            "blocker_set": self.blocker_set.to_canonical_dict(),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteCandidateSet:
    cell_id: str
    candidates: tuple[FiniteCandidateRecord, ...]
    completion_basis: str = FINITE_CANDIDATE_COMPLETION_RULE_ID

    def __post_init__(self) -> None:
        object.__setattr__(self, "cell_id", _finite_token(self.cell_id, "candidate_set.cell_id"))
        if any(type(candidate) is not FiniteCandidateRecord for candidate in self.candidates):
            raise TypeError("candidate_set.candidates must contain FiniteCandidateRecord")
        ordered = tuple(sorted(self.candidates, key=lambda candidate: candidate.fact_id))
        if len({candidate.fact_id for candidate in ordered}) != len(ordered):
            raise FiniteSelectionError("candidate set contains duplicate fact IDs")
        if len({candidate.node_version_id for candidate in ordered}) != len(ordered):
            raise FiniteSelectionError("candidate set contains duplicate node-version IDs")
        object.__setattr__(self, "candidates", ordered)
        object.__setattr__(self, "completion_basis", _finite_token(self.completion_basis, "candidate_set.completion_basis"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_candidate_set.finite.v1",
            "cell_id": self.cell_id,
            "candidates": [candidate.to_canonical_dict() for candidate in self.candidates],
            "complete": True,
            "completion_basis": self.completion_basis,
        }

    @property
    def candidate_set_id(self) -> str:
        return leaf_hash("selection_candidate_set_finite", self.to_canonical_dict())

    @property
    def blocker_set(self) -> FiniteBlockerSet:
        """All candidate blockers, canonically sorted for the cell."""

        return FiniteBlockerSet(
            tuple(
                record
                for candidate in self.candidates
                for record in candidate.blocker_set.records
            )
        )

    @property
    def fact_population_root(self) -> str:
        return set_root(
            "selection_cell_fact_population_finite",
            [candidate.fact_id for candidate in self.candidates],
        )


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteDecisionBasis:
    rule_id: str
    applicability_fact_refs: tuple[str, ...] = ()
    precedence_override_refs: tuple[str, ...] = ()
    residual_disposition_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _finite_token(self.rule_id, "decision.rule_id"))
        for field_name in (
            "applicability_fact_refs",
            "precedence_override_refs",
            "residual_disposition_refs",
        ):
            object.__setattr__(self, field_name, _finite_tokens(getattr(self, field_name), f"decision.{field_name}"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "selection_rule_id": self.rule_id,
            "applicability_fact_refs": list(self.applicability_fact_refs),
            "precedence_override_refs": list(self.precedence_override_refs),
            "residual_disposition_refs": list(self.residual_disposition_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionRow:
    cell: FiniteSelectionCell
    status: FiniteSelectionStatus
    candidate_set_id: str
    selected_node_version_id: str | None = None
    required_scope_dimensions: tuple[str, ...] = ()
    block_reason: str | None = None
    qualifying_residual_refs: tuple[str, ...] = ()
    decision_basis: FiniteDecisionBasis | None = None
    blocker_set: FiniteBlockerSet = field(default_factory=FiniteBlockerSet)

    def __post_init__(self) -> None:
        if not isinstance(self.cell, FiniteSelectionCell):
            raise TypeError("row.cell must be FiniteSelectionCell")
        if type(self.status) is not FiniteSelectionStatus:
            raise TypeError("row.status must be FiniteSelectionStatus")
        object.__setattr__(self, "candidate_set_id", _finite_token(self.candidate_set_id, "row.candidate_set_id"))
        if self.selected_node_version_id is not None:
            object.__setattr__(self, "selected_node_version_id", _finite_token(self.selected_node_version_id, "row.selected_node_version_id"))
        object.__setattr__(self, "required_scope_dimensions", _finite_tokens(self.required_scope_dimensions, "row.required_scope_dimension"))
        if any(dimension not in SCOPE_DIMENSIONS for dimension in self.required_scope_dimensions):
            raise FiniteSelectionError("row named an unsupported required scope dimension")
        if self.block_reason is not None:
            object.__setattr__(self, "block_reason", _finite_token(self.block_reason, "row.block_reason"))
            if self.block_reason not in BLOCK_REASONS:
                raise FiniteSelectionError("row block reason is outside the closed vocabulary")
        object.__setattr__(self, "qualifying_residual_refs", _finite_tokens(self.qualifying_residual_refs, "row.qualifying_residual_ref"))
        if not isinstance(self.blocker_set, FiniteBlockerSet):
            raise TypeError("row.blocker_set must be FiniteBlockerSet")
        if self.status is FiniteSelectionStatus.SELECTED and self.selected_node_version_id is None:
            raise FiniteSelectionError("selected row requires selected_node_version_id")
        if self.status is not FiniteSelectionStatus.SELECTED and self.selected_node_version_id is not None:
            raise FiniteSelectionError("non-selected row cannot carry selected_node_version_id")
        if self.status is FiniteSelectionStatus.BLOCKED:
            if not self.blocker_set.records:
                raise FiniteSelectionError("blocked row requires blocker records")
            display_reason = self.blocker_set.display_reason
            if self.block_reason is None:
                object.__setattr__(self, "block_reason", display_reason)
            elif self.block_reason != display_reason:
                raise FiniteSelectionError(
                    "row block_reason must equal the blocker-set display projection"
                )
        elif self.blocker_set.records:
            raise FiniteSelectionError("blocker records are valid only for blocked rows")
        elif self.block_reason is not None:
            raise FiniteSelectionError("block_reason is valid only for blocked rows")
        if self.status is FiniteSelectionStatus.AMBIGUOUS_MISSING_SCOPE and not self.required_scope_dimensions:
            raise FiniteSelectionError("ambiguous_missing_scope row requires dimensions")
        if self.status is not FiniteSelectionStatus.AMBIGUOUS_MISSING_SCOPE and self.required_scope_dimensions:
            raise FiniteSelectionError("required scope dimensions are valid only for ambiguity")
        if self.decision_basis is not None and not isinstance(self.decision_basis, FiniteDecisionBasis):
            raise TypeError("row.decision_basis must be FiniteDecisionBasis or None")

    def with_fields(self, **changes: object) -> "FiniteSelectionRow":
        """Named successor: patch init fields; clears invented block_reason."""
        allowed = {
            "cell",
            "status",
            "candidate_set_id",
            "selected_node_version_id",
            "required_scope_dimensions",
            "block_reason",
            "qualifying_residual_refs",
            "decision_basis",
            "blocker_set",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "FiniteSelectionRow.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        inventing_keys = {"status", "blocker_set"}
        if inventing_keys & set(changes) and "block_reason" not in changes:
            changes = {**changes, "block_reason": None}
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_row.finite.v1",
            "cell_id": self.cell.cell_id,
            "work_id": self.cell.work_id,
            "query_profile_id": self.cell.profile_id,
            "profile_content_id": self.cell.profile_content_id,
            "branch_id": self.cell.branch_id,
            "address_id": self.cell.address_id,
            "scope_query_id": self.cell.scope_query_id,
            "effect_interval": self.cell.effect_interval.to_canonical(),
            "account_interval": self.cell.account_interval.to_canonical(),
            "source_policy_id": self.cell.source_policy_id,
            "selection_status": self.status.value,
            "selected_node_version_id": self.selected_node_version_id,
            "candidate_set_hash": self.candidate_set_id,
            "required_scope_dimensions": list(self.required_scope_dimensions),
            "block_reason": self.block_reason,
            "blocker_set": self.blocker_set.to_canonical_dict(),
            "block_reason_projection_rule": FINITE_BLOCKER_DISPLAY_RULE_ID,
            "qualifying_residual_refs": list(self.qualifying_residual_refs),
            "decision_basis": self.decision_basis.to_canonical_dict() if self.decision_basis else None,
        }

    @property
    def row_id(self) -> str:
        return leaf_hash("selection_row_finite", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionDataset:
    """One bounded source/account dossier and its finite question surface."""

    work_id: str
    source_bundle_root: str
    source_policy_id: str
    effect_horizon: FiniteSelectionInterval
    account_horizon: FiniteSelectionInterval
    addresses: tuple[str, ...]
    branches: tuple[str, ...]
    profiles: tuple[FiniteSelectionProfile, ...]
    scope_queries: tuple[FiniteScopeQuery, ...]
    facts: tuple[FiniteApplicabilityFact, ...]
    effect_boundaries: tuple[FiniteSelectionBoundary, ...] = ()
    account_boundaries: tuple[FiniteSelectionBoundary, ...] = ()
    residual_dispositions: tuple[FiniteResidualDisposition, ...] = ()
    precedence_overrides: tuple[FinitePrecedenceOverride, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_id", _finite_token(self.work_id, "dataset.work_id"))
        object.__setattr__(self, "source_bundle_root", _finite_token(self.source_bundle_root, "dataset.source_bundle_root"))
        object.__setattr__(self, "source_policy_id", _finite_token(self.source_policy_id, "dataset.source_policy_id"))
        if not isinstance(self.effect_horizon, FiniteSelectionInterval) or self.effect_horizon.end is None:
            raise FiniteSelectionError("dataset.effect_horizon must be a closed FiniteSelectionInterval")
        if not isinstance(self.account_horizon, FiniteSelectionInterval) or self.account_horizon.end is None:
            raise FiniteSelectionError("dataset.account_horizon must be a closed FiniteSelectionInterval")
        object.__setattr__(self, "addresses", _finite_tokens(self.addresses, "dataset.address"))
        object.__setattr__(self, "branches", _finite_tokens(self.branches, "dataset.branch"))
        if not self.addresses or not self.branches:
            raise FiniteSelectionError("dataset must declare an address and branch")
        profiles = tuple(sorted(self.profiles, key=lambda profile: profile.profile_id))
        if any(type(profile) is not FiniteSelectionProfile for profile in profiles):
            raise TypeError("dataset.profiles must contain FiniteSelectionProfile")
        if len({profile.profile_id for profile in profiles}) != len(profiles) or not profiles:
            raise FiniteSelectionError("dataset profiles must be non-empty and unique")
        object.__setattr__(self, "profiles", profiles)
        queries = tuple(sorted(self.scope_queries, key=lambda query: query.scope_query_id))
        if any(type(query) is not FiniteScopeQuery for query in queries):
            raise TypeError("dataset.scope_queries must contain FiniteScopeQuery")
        if len({query.scope_query_id for query in queries}) != len(queries) or not queries:
            raise FiniteSelectionError("dataset scope queries must be non-empty and unique")
        object.__setattr__(self, "scope_queries", queries)
        facts = tuple(sorted(self.facts, key=lambda fact: fact.fact_id))
        if any(type(fact) is not FiniteApplicabilityFact for fact in facts):
            raise TypeError("dataset.facts must contain FiniteApplicabilityFact")
        if len({fact.fact_id for fact in facts}) != len(facts):
            raise FiniteSelectionError("dataset facts must have unique fact IDs")
        if len({(fact.branch_id, fact.address_id, fact.node_version_id) for fact in facts}) != len(facts):
            raise FiniteSelectionError("duplicate node version in one address/branch requires an explicit crosswalk")
        for fact in facts:
            if fact.work_id != self.work_id:
                raise FiniteSelectionError("fact work_id differs from dataset binding")
            if fact.address_id not in self.addresses or fact.branch_id not in self.branches:
                raise FiniteSelectionError("fact lies outside the declared address/branch universe")
        object.__setattr__(self, "facts", facts)
        effect_boundaries = tuple(self.effect_boundaries)
        account_boundaries = tuple(self.account_boundaries)
        if any(type(boundary) is not FiniteSelectionBoundary for boundary in effect_boundaries + account_boundaries):
            raise TypeError("dataset boundaries must contain FiniteSelectionBoundary")
        if any(boundary.axis != "effect" for boundary in effect_boundaries):
            raise FiniteSelectionError("effect_boundaries must be typed with axis='effect'")
        if any(boundary.axis != "account" for boundary in account_boundaries):
            raise FiniteSelectionError("account_boundaries must be typed with axis='account'")
        object.__setattr__(self, "effect_boundaries", tuple(sorted(effect_boundaries, key=lambda item: (item.token, item.owner_ref))))
        object.__setattr__(self, "account_boundaries", tuple(sorted(account_boundaries, key=lambda item: (item.token, item.owner_ref))))
        dispositions = tuple(sorted(self.residual_dispositions, key=lambda item: (item.profile_id, item.residual_id)))
        if any(type(item) is not FiniteResidualDisposition for item in dispositions):
            raise TypeError("dataset.residual_dispositions must contain FiniteResidualDisposition")
        if len({(item.profile_id, item.residual_id) for item in dispositions}) != len(dispositions):
            raise FiniteSelectionError("duplicate residual disposition for profile/residual")
        object.__setattr__(self, "residual_dispositions", dispositions)
        overrides = tuple(sorted(self.precedence_overrides, key=lambda item: item.override_id))
        if any(type(item) is not FinitePrecedenceOverride for item in overrides):
            raise TypeError("dataset.precedence_overrides must contain FinitePrecedenceOverride")
        if len({(item.winner_fact_id, item.loser_fact_id) for item in overrides}) != len(overrides):
            raise FiniteSelectionError("duplicate precedence override edge")
        fact_ids = {fact.fact_id for fact in facts}
        if any(item.winner_fact_id not in fact_ids or item.loser_fact_id not in fact_ids for item in overrides):
            raise FiniteSelectionError("precedence override refers to an absent fact")
        object.__setattr__(self, "precedence_overrides", overrides)

    @property
    def binding(self) -> FiniteSelectionBinding:
        return FiniteSelectionBinding(
            work_id=self.work_id,
            source_bundle_root=self.source_bundle_root,
            source_policy_id=self.source_policy_id,
            effect_horizon=self.effect_horizon,
            account_horizon=self.account_horizon,
        )

    @property
    def profile_by_id(self) -> dict[str, FiniteSelectionProfile]:
        return {profile.profile_id: profile for profile in self.profiles}

    @property
    def scope_query_by_id(self) -> dict[str, FiniteScopeQuery]:
        return {query.scope_query_id: query for query in self.scope_queries}

    @property
    def disposition_by_key(self) -> dict[tuple[str, str], FiniteResidualDisposition]:
        return {(item.profile_id, item.residual_id): item for item in self.residual_dispositions}

    @property
    def override_by_pair(self) -> dict[tuple[str, str], FinitePrecedenceOverride]:
        return {(item.winner_fact_id, item.loser_fact_id): item for item in self.precedence_overrides}

    @property
    def effect_partition_input(self) -> SelectionPartitionInput:
        """Typed owner input for the effect-axis partition."""

        return SelectionPartitionInput(
            axis="effect",
            horizon=self.effect_horizon,
            intervals=tuple(
                interval
                for fact in self.facts
                for interval in (fact.effect_interval, fact.enactment_interval)
            ),
            boundaries=self.effect_boundaries,
        )

    @property
    def account_partition_input(self) -> SelectionPartitionInput:
        """Typed owner input for the account-axis partition."""

        return SelectionPartitionInput(
            axis="account",
            horizon=self.account_horizon,
            intervals=tuple(fact.account_interval for fact in self.facts),
            boundaries=self.account_boundaries,
        )

    @property
    def effect_cells(self) -> tuple[FiniteSelectionInterval, ...]:
        return self.effect_partition_input.derive_cells()

    @property
    def account_cells(self) -> tuple[FiniteSelectionInterval, ...]:
        return self.account_partition_input.derive_cells()

    @property
    def profile_root(self) -> str:
        return set_root("selection_profile_finite", [profile.profile_content_id for profile in self.profiles])

    @property
    def fact_root(self) -> str:
        return set_root("applicability_fact_finite", [fact.fact_id for fact in self.facts])

    @property
    def scope_predicate_root(self) -> str:
        return set_root("scope_predicate_finite", {fact.scope_predicate.scope_predicate_id for fact in self.facts})

    @property
    def scope_query_root(self) -> str:
        return set_root("scope_query_finite", [query.scope_query_id for query in self.scope_queries])

    @property
    def residual_policy_root(self) -> str:
        return set_root("selection_residual_disposition_finite", [item.disposition_id for item in self.residual_dispositions])

    @property
    def precedence_override_root(self) -> str:
        return set_root("selection_precedence_override_finite", [item.override_id for item in self.precedence_overrides])

    @property
    def effect_boundary_root(self) -> str:
        return set_root(
            "selection_effect_boundary_finite",
            [
                *(
                    leaf_hash("selection_effect_cell_finite", interval.to_canonical())
                    for interval in self.effect_cells
                ),
                *(boundary.boundary_id for boundary in self.effect_boundaries),
            ],
        )

    @property
    def account_boundary_root(self) -> str:
        return set_root(
            "selection_account_boundary_finite",
            [
                *(
                    leaf_hash("selection_account_cell_finite", interval.to_canonical())
                    for interval in self.account_cells
                ),
                *(boundary.boundary_id for boundary in self.account_boundaries),
            ],
        )

    def cells(self) -> tuple[FiniteSelectionCell, ...]:
        cells = (
            FiniteSelectionCell(
                work_id=self.work_id,
                profile_id=profile.profile_id,
                profile_content_id=profile.profile_content_id,
                branch_id=branch,
                address_id=address,
                scope_query_id=query.scope_query_id,
                effect_interval=effect,
                account_interval=account,
                source_policy_id=self.source_policy_id,
            )
            for address, branch, profile, query, effect, account in product(
                self.addresses,
                self.branches,
                self.profiles,
                self.scope_queries,
                self.effect_cells,
                self.account_cells,
            )
        )
        return tuple(sorted(cells, key=lambda cell: cell.cell_id))


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionIndex:
    rows: Mapping[str, FiniteSelectionRow]
    candidate_sets: Mapping[str, FiniteCandidateSet]
    cell_fact_population_roots: Mapping[str, str]
    binding: FiniteSelectionBinding
    profile_root: str
    fact_root: str
    scope_predicate_root: str
    scope_query_root: str
    residual_policy_root: str
    precedence_override_root: str
    effect_boundary_root: str
    account_boundary_root: str

    def __post_init__(self) -> None:
        rows = dict(self.rows)
        candidate_sets = dict(self.candidate_sets)
        populations = dict(self.cell_fact_population_roots)
        if set(rows) != set(candidate_sets) or set(rows) != set(populations):
            raise FiniteSelectionError("finite index row/candidate/population domains must match")
        if any(type(row) is not FiniteSelectionRow for row in rows.values()):
            raise TypeError("finite index rows must contain FiniteSelectionRow")
        if any(type(candidate_set) is not FiniteCandidateSet for candidate_set in candidate_sets.values()):
            raise TypeError("finite index candidate_sets must contain FiniteCandidateSet")
        if not isinstance(self.binding, FiniteSelectionBinding):
            raise TypeError("finite index binding must be FiniteSelectionBinding")
        for cell_id, row in rows.items():
            if row.cell.cell_id != cell_id or candidate_sets[cell_id].cell_id != cell_id:
                raise FiniteSelectionError("finite index map key differs from cell identity")
            if row.candidate_set_id != candidate_sets[cell_id].candidate_set_id:
                raise FiniteSelectionError("finite row does not bind its candidate set")
            if row.blocker_set != candidate_sets[cell_id].blocker_set:
                raise FiniteSelectionError(
                    "finite row blocker set differs from its candidate blocker set"
                )
            if populations[cell_id] != candidate_sets[cell_id].fact_population_root:
                raise FiniteSelectionError("finite population root differs from candidate set")
        for field_name in (
            "profile_root",
            "fact_root",
            "scope_predicate_root",
            "scope_query_root",
            "residual_policy_root",
            "precedence_override_root",
            "effect_boundary_root",
            "account_boundary_root",
        ):
            object.__setattr__(self, field_name, _finite_token(getattr(self, field_name), f"index.{field_name}"))
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "candidate_sets", candidate_sets)
        object.__setattr__(self, "cell_fact_population_roots", populations)

    @property
    def candidate_set_root(self) -> str:
        return set_root("selection_candidate_set_finite", [candidate_set.candidate_set_id for candidate_set in self.candidate_sets.values()])

    @property
    def selection_row_root(self) -> str:
        return set_root("selection_row_finite", [row.row_id for row in self.rows.values()])

    @property
    def candidate_universe_root(self) -> str:
        return map_root("selection_candidate_universe_finite", self.cell_fact_population_roots)

    @property
    def selection_universe_root(self) -> str:
        return map_root("selection_universe_finite", {cell_id: row.row_id for cell_id, row in self.rows.items()})

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_index.finite.v1",
            "binding": self.binding.to_canonical_dict(),
            "roots": {
                "profile_root": self.profile_root,
                "fact_root": self.fact_root,
                "scope_predicate_root": self.scope_predicate_root,
                "scope_query_root": self.scope_query_root,
                "residual_policy_root": self.residual_policy_root,
                "precedence_override_root": self.precedence_override_root,
                "effect_boundary_root": self.effect_boundary_root,
                "account_boundary_root": self.account_boundary_root,
                "candidate_set_root": self.candidate_set_root,
                "selection_row_root": self.selection_row_root,
                "candidate_universe_root": self.candidate_universe_root,
                "selection_universe_root": self.selection_universe_root,
            },
            "rows": {cell_id: row.to_canonical_dict() for cell_id, row in sorted(self.rows.items())},
            "candidate_sets": {
                cell_id: candidate_set.to_canonical_dict()
                for cell_id, candidate_set in sorted(self.candidate_sets.items())
            },
            "replay_authorized": self.replay_authorized,
        }

    @property
    def finite_index_root(self) -> str:
        return map_root(
            "selection_index_finite",
            {
                "binding_root": self.binding.binding_id,
                "profile_root": self.profile_root,
                "fact_root": self.fact_root,
                "scope_predicate_root": self.scope_predicate_root,
                "scope_query_root": self.scope_query_root,
                "residual_policy_root": self.residual_policy_root,
                "precedence_override_root": self.precedence_override_root,
                "effect_boundary_root": self.effect_boundary_root,
                "account_boundary_root": self.account_boundary_root,
                "candidate_set_root": self.candidate_set_root,
                "selection_row_root": self.selection_row_root,
                "candidate_universe_root": self.candidate_universe_root,
                "selection_universe_root": self.selection_universe_root,
            },
        )


def _finite_temporal_block_reason(
    dataset: FiniteSelectionDataset,
    basis: TemporalBasis,
) -> str | None:
    """Return the typed blocker for an unresolved temporal basis, if any."""

    if basis.kind in {"fixed_date", "retroactive", "source_checkpoint"}:
        return None
    bound_event_refs = {boundary.owner_ref for boundary in dataset.effect_boundaries}
    if basis.event_refs and set(basis.event_refs).issubset(bound_event_refs):
        return None
    if basis.kind == "contingent":
        return "contingent_commencement_unresolved"
    if basis.kind == "event_bound":
        return "event_bound_unresolved"
    if basis.kind == "relative_duration":
        return "temporal_doctrine_unmodeled"
    return "timeline_unverified"


def _finite_candidate_base(
    dataset: FiniteSelectionDataset,
    cell: FiniteSelectionCell,
    profile: FiniteSelectionProfile,
    query: FiniteScopeQuery,
    fact: FiniteApplicabilityFact,
) -> tuple[FiniteCandidateRecord, FiniteBlockerSet, tuple[str, ...]]:
    """Derive one candidate record and any load-bearing blocker witnesses."""

    if not fact.effect_interval.covers(cell.effect_interval):
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.EFFECT_INTERVAL_MISS,
                eligible=False,
                rejected_reason="typed fact effect interval does not cover the atomic effect cell",
            ),
            FiniteBlockerSet(),
            (),
        )
    if not fact.account_interval.covers(cell.account_interval):
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.ACCOUNT_INTERVAL_MISS,
                eligible=False,
                rejected_reason="typed fact account interval does not cover the atomic account cell",
            ),
            FiniteBlockerSet(),
            (),
        )
    if profile.require_enactment and not fact.enactment_interval.covers(cell.effect_interval):
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.ENACTMENT_INTERVAL_MISS,
                eligible=False,
                rejected_reason="registered profile requires enactment interval coverage",
            ),
            FiniteBlockerSet(),
            (),
        )
    if fact.rail not in profile.allowed_rails:
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.RAIL_EXCLUDED,
                eligible=False,
                rejected_reason="registered profile excludes the fact rail",
            ),
            FiniteBlockerSet(),
            (),
        )

    temporal_reason = _finite_temporal_block_reason(dataset, fact.temporal_basis)
    if temporal_reason is not None:
        blocker_set = FiniteBlockerSet(
            (FiniteBlockerRecord(fact_id=fact.fact_id, reason=temporal_reason),)
        )
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.TEMPORAL_UNRESOLVED,
                eligible=False,
                rejected_reason=f"typed temporal basis unresolved: {blocker_set.display_reason}",
                blocker_set=blocker_set,
            ),
            blocker_set,
            (),
        )

    scope = evaluate_finite_scope(fact.scope_predicate, query)
    if scope.unsupported:
        blocker_set = FiniteBlockerSet(
            (
                FiniteBlockerRecord(
                    fact_id=fact.fact_id,
                    reason="scope_predicate_unsupported",
                ),
            )
        )
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.SCOPE_UNSUPPORTED,
                eligible=False,
                rejected_reason="typed scope predicate is unsupported",
                blocker_set=blocker_set,
            ),
            blocker_set,
            (),
        )
    if scope.missing_dimensions:
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.SCOPE_MISSING,
                eligible=False,
                rejected_reason="query omits a constrained scope dimension",
                missing_scope_dimensions=scope.missing_dimensions,
            ),
            FiniteBlockerSet(),
            (),
        )
    if not scope.matched:
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.SCOPE_MISMATCH,
                eligible=False,
                rejected_reason="supplied scope does not satisfy typed predicate",
            ),
            FiniteBlockerSet(),
            (),
        )

    blocking: list[str] = []
    qualifying: list[str] = []
    disposition_ids: list[str] = []
    blocking_by_reason: dict[str, list[str]] = {}
    dispositions = dataset.disposition_by_key
    for residual_id in fact.residual_refs:
        disposition = dispositions.get((profile.profile_id, residual_id))
        if disposition is None:
            blocking.append(residual_id)
            blocking_by_reason.setdefault("source_policy_unclassified", []).append(residual_id)
            continue
        disposition_ids.append(disposition.disposition_id)
        if disposition.effect is FiniteResidualEffect.BLOCKS:
            blocking.append(residual_id)
            if disposition.block_reason is None:
                raise FiniteSelectionError(
                    "blocking residual disposition unexpectedly lacks block_reason"
                )
            blocking_by_reason.setdefault(disposition.block_reason, []).append(residual_id)
        elif disposition.effect is FiniteResidualEffect.QUALIFIES:
            qualifying.append(residual_id)
    if blocking:
        blocker_set = FiniteBlockerSet(
            tuple(
                FiniteBlockerRecord(
                    fact_id=fact.fact_id,
                    reason=reason,
                    residual_refs=tuple(residual_refs),
                )
                for reason, residual_refs in blocking_by_reason.items()
            )
        )
        return (
            FiniteCandidateRecord(
                fact_id=fact.fact_id,
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.RESIDUAL_BLOCKED,
                eligible=False,
                rejected_reason=(
                    "typed residual policy blocks candidate: "
                    f"{blocker_set.display_reason}"
                ),
                blocking_residual_refs=tuple(sorted(blocking)),
                qualifying_residual_refs=tuple(sorted(qualifying)),
                blocker_set=blocker_set,
            ),
            blocker_set,
            tuple(sorted(disposition_ids)),
        )
    return (
        FiniteCandidateRecord(
            fact_id=fact.fact_id,
            node_version_id=fact.node_version_id,
            rail=fact.rail,
            disposition=FiniteCandidateDisposition.ELIGIBLE,
            eligible=True,
            qualifying_residual_refs=tuple(sorted(qualifying)),
        ),
        FiniteBlockerSet(),
        tuple(sorted(disposition_ids)),
    )


class _FiniteComparison(StrEnum):
    LEFT_WINS = "left_wins"
    RIGHT_WINS = "right_wins"
    EQUIVALENT = "equivalent"
    INCOMPARABLE = "incomparable"


def _finite_compare_facts(
    left: FiniteApplicabilityFact,
    right: FiniteApplicabilityFact,
    profile: FiniteSelectionProfile,
    overrides: Mapping[tuple[str, str], FinitePrecedenceOverride],
) -> tuple[_FiniteComparison, tuple[str, ...]]:
    if left.fact_id == right.fact_id:
        return _FiniteComparison.EQUIVALENT, ()
    left_override = overrides.get((left.fact_id, right.fact_id))
    right_override = overrides.get((right.fact_id, left.fact_id))
    if left_override is not None and right_override is not None:
        return _FiniteComparison.INCOMPARABLE, tuple(
            sorted((left_override.override_id, right_override.override_id))
        )
    if left_override is not None:
        return _FiniteComparison.LEFT_WINS, (left_override.override_id,)
    if right_override is not None:
        return _FiniteComparison.RIGHT_WINS, (right_override.override_id,)

    left_priority = profile.priority(left.rail)
    right_priority = profile.priority(right.rail)
    if left_priority is None or right_priority is None:
        return _FiniteComparison.INCOMPARABLE, ()
    if left_priority != right_priority:
        return (
            _FiniteComparison.LEFT_WINS if left_priority > right_priority else _FiniteComparison.RIGHT_WINS,
            (),
        )
    if left.precedence.explicit_priority != right.precedence.explicit_priority:
        return (
            _FiniteComparison.LEFT_WINS
            if left.precedence.explicit_priority > right.precedence.explicit_priority
            else _FiniteComparison.RIGHT_WINS,
            (),
        )
    if left.effect_interval.start != right.effect_interval.start:
        return (
            _FiniteComparison.LEFT_WINS
            if left.effect_interval.start > right.effect_interval.start
            else _FiniteComparison.RIGHT_WINS,
            (),
        )
    if left.enactment_interval.start != right.enactment_interval.start:
        return (
            _FiniteComparison.LEFT_WINS
            if left.enactment_interval.start > right.enactment_interval.start
            else _FiniteComparison.RIGHT_WINS,
            (),
        )

    left_source = left.precedence.source_id
    right_source = right.precedence.source_id
    if left_source and left_source == right_source:
        left_order = left.precedence.source_order
        right_order = right.precedence.source_order
        if left_order is not None and right_order is not None and left_order != right_order:
            return (
                _FiniteComparison.LEFT_WINS if left_order > right_order else _FiniteComparison.RIGHT_WINS,
                (),
            )
        left_sequence = left.precedence.operation_sequence
        right_sequence = right.precedence.operation_sequence
        if left_sequence is not None and right_sequence is not None and left_sequence != right_sequence:
            return (
                _FiniteComparison.LEFT_WINS
                if left_sequence > right_sequence
                else _FiniteComparison.RIGHT_WINS,
                (),
            )
    if (
        left.node_version_id == right.node_version_id
        and left.content_leaf_hash == right.content_leaf_hash
        and left.precedence.content_state is right.precedence.content_state
    ):
        return _FiniteComparison.EQUIVALENT, ()
    return _FiniteComparison.INCOMPARABLE, ()


def _finite_maxima(
    facts: Sequence[FiniteApplicabilityFact],
    profile: FiniteSelectionProfile,
    overrides: Mapping[tuple[str, str], FinitePrecedenceOverride],
) -> tuple[tuple[FiniteApplicabilityFact, ...], tuple[str, ...], bool, tuple[str, ...]]:
    by_id = {fact.fact_id: fact for fact in facts}
    incoming: dict[str, set[str]] = {fact.fact_id: set() for fact in facts}
    outgoing: dict[str, set[str]] = {fact.fact_id: set() for fact in facts}
    used_overrides: set[str] = set()
    for left, right in combinations(facts, 2):
        comparison, override_ids = _finite_compare_facts(left, right, profile, overrides)
        used_overrides.update(override_ids)
        if comparison is _FiniteComparison.LEFT_WINS:
            outgoing[left.fact_id].add(right.fact_id)
            incoming[right.fact_id].add(left.fact_id)
        elif comparison is _FiniteComparison.RIGHT_WINS:
            outgoing[right.fact_id].add(left.fact_id)
            incoming[left.fact_id].add(right.fact_id)

    indegree = {fact_id: len(parents) for fact_id, parents in incoming.items()}
    queue = [fact_id for fact_id, degree in indegree.items() if degree == 0]
    visited = 0
    while queue:
        node = sorted(queue)[0]
        queue.remove(node)
        visited += 1
        for child in sorted(outgoing[node]):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    cycle = visited != len(facts)
    maxima = tuple(
        sorted(
            (by_id[fact_id] for fact_id, parents in incoming.items() if not parents),
            key=lambda fact: fact.fact_id,
        )
    )
    dominated = tuple(sorted(fact_id for fact_id, parents in incoming.items() if parents))
    return maxima, tuple(sorted(used_overrides)), cycle, dominated


def _finite_row_basis(
    candidate_set: FiniteCandidateSet,
    *,
    override_refs: Iterable[str] = (),
    disposition_refs: Iterable[str] = (),
) -> FiniteDecisionBasis:
    return FiniteDecisionBasis(
        rule_id=FINITE_SELECTION_RULE_ID,
        applicability_fact_refs=tuple(candidate.fact_id for candidate in candidate_set.candidates),
        precedence_override_refs=tuple(override_refs),
        residual_disposition_refs=tuple(disposition_refs),
    )


def derive_finite_selection_cell(
    dataset: FiniteSelectionDataset,
    cell: FiniteSelectionCell,
) -> tuple[FiniteSelectionRow, FiniteCandidateSet]:
    """Derive one complete candidate set and exactly one typed row."""

    if not isinstance(dataset, FiniteSelectionDataset):
        raise TypeError("derive_finite_selection_cell.dataset must be FiniteSelectionDataset")
    if not isinstance(cell, FiniteSelectionCell):
        raise TypeError("derive_finite_selection_cell.cell must be FiniteSelectionCell")
    profile = dataset.profile_by_id.get(cell.profile_id)
    if (
        profile is None
        or profile.profile_content_id != cell.profile_content_id
        or (profile.branch_axis == "actual" and cell.branch_id != "actual")
    ):
        candidate_set = FiniteCandidateSet(cell_id=cell.cell_id, candidates=())
        return (
            FiniteSelectionRow(
                cell=cell,
                status=FiniteSelectionStatus.UNSUPPORTED_PROFILE,
                candidate_set_id=candidate_set.candidate_set_id,
                decision_basis=_finite_row_basis(candidate_set),
            ),
            candidate_set,
        )
    query = dataset.scope_query_by_id.get(cell.scope_query_id)
    if query is None:
        raise FiniteSelectionError("cell refers to an undeclared typed scope query")

    potential = tuple(
        fact
        for fact in dataset.facts
        if (
            fact.work_id == cell.work_id
            and fact.address_id == cell.address_id
            and fact.branch_id == cell.branch_id
            and fact.effect_interval.overlaps(dataset.effect_horizon)
            and fact.account_interval.overlaps(dataset.account_horizon)
        )
    )
    records: dict[str, FiniteCandidateRecord] = {}
    disposition_refs: set[str] = set()
    for fact in potential:
        record, _blocker_set, used_disposition_refs = _finite_candidate_base(
            dataset, cell, profile, query, fact
        )
        records[fact.fact_id] = record
        disposition_refs.update(used_disposition_refs)

    missing_dimensions = tuple(
        sorted(
            {
                dimension
                for record in records.values()
                if record.disposition is FiniteCandidateDisposition.SCOPE_MISSING
                for dimension in record.missing_scope_dimensions
            }
        )
    )
    eligible_facts = [
        fact
        for fact in potential
        if records[fact.fact_id].eligible
    ]
    selected_fact: FiniteApplicabilityFact | None = None
    override_refs: tuple[str, ...] = ()
    dominated_ids: tuple[str, ...] = ()
    precedence_cycle = False
    maxima: tuple[FiniteApplicabilityFact, ...] = ()
    if eligible_facts:
        maxima, override_refs, precedence_cycle, dominated_ids = _finite_maxima(
            eligible_facts, profile, dataset.override_by_pair
        )
        if len(maxima) == 1 and not precedence_cycle:
            selected_fact = maxima[0]

    if selected_fact is not None:
        for fact in eligible_facts:
            if fact.fact_id == selected_fact.fact_id:
                continue
            records[fact.fact_id] = replace(
                records[fact.fact_id],
                disposition=FiniteCandidateDisposition.LOWER_PRECEDENCE,
                eligible=False,
                rejected_reason=f"dominated by selected fact {selected_fact.fact_id}",
            )
    elif eligible_facts and (precedence_cycle or len(maxima) != 1):
        maximal_ids = {fact.fact_id for fact in maxima}
        conflict_ids = {
            fact.fact_id for fact in eligible_facts
        } if precedence_cycle else maximal_ids
        for fact in eligible_facts:
            if fact.fact_id in conflict_ids:
                records[fact.fact_id] = replace(
                    records[fact.fact_id],
                    disposition=FiniteCandidateDisposition.PRECEDENCE_CONFLICT,
                    eligible=False,
                    rejected_reason="no unique proved maximal candidate",
                    blocker_set=FiniteBlockerSet(
                        (
                            FiniteBlockerRecord(
                                fact_id=fact.fact_id,
                                reason="same_day_precedence_unresolved",
                            ),
                        )
                    ),
                )
            elif fact.fact_id in dominated_ids:
                records[fact.fact_id] = replace(
                    records[fact.fact_id],
                    disposition=FiniteCandidateDisposition.LOWER_PRECEDENCE,
                    eligible=False,
                    rejected_reason="dominated by at least one maximal candidate",
                )

    candidate_set = FiniteCandidateSet(cell_id=cell.cell_id, candidates=tuple(records.values()))
    basis = _finite_row_basis(
        candidate_set,
        override_refs=override_refs,
        disposition_refs=disposition_refs,
    )
    blocker_set = candidate_set.blocker_set
    if blocker_set.records:
        return (
            FiniteSelectionRow(
                cell=cell,
                status=FiniteSelectionStatus.BLOCKED,
                candidate_set_id=candidate_set.candidate_set_id,
                decision_basis=basis,
                blocker_set=blocker_set,
            ),
            candidate_set,
        )
    if missing_dimensions:
        return (
            FiniteSelectionRow(
                cell=cell,
                status=FiniteSelectionStatus.AMBIGUOUS_MISSING_SCOPE,
                candidate_set_id=candidate_set.candidate_set_id,
                required_scope_dimensions=missing_dimensions,
                decision_basis=basis,
            ),
            candidate_set,
        )
    if eligible_facts and selected_fact is None:
        return (
            FiniteSelectionRow(
                cell=cell,
                status=FiniteSelectionStatus.BLOCKED,
                candidate_set_id=candidate_set.candidate_set_id,
                decision_basis=basis,
                blocker_set=blocker_set,
            ),
            candidate_set,
        )
    if selected_fact is not None:
        selected_record = records[selected_fact.fact_id]
        return (
            FiniteSelectionRow(
                cell=cell,
                status=FiniteSelectionStatus.SELECTED,
                candidate_set_id=candidate_set.candidate_set_id,
                selected_node_version_id=selected_fact.node_version_id,
                qualifying_residual_refs=selected_record.qualifying_residual_refs,
                decision_basis=basis,
            ),
            candidate_set,
        )

    temporally_active = tuple(
        record
        for record in records.values()
        if record.disposition
        not in {
            FiniteCandidateDisposition.EFFECT_INTERVAL_MISS,
            FiniteCandidateDisposition.ACCOUNT_INTERVAL_MISS,
            FiniteCandidateDisposition.ENACTMENT_INTERVAL_MISS,
            FiniteCandidateDisposition.RAIL_EXCLUDED,
        }
    )
    status = (
        FiniteSelectionStatus.OUT_OF_SCOPE
        if temporally_active
        and all(record.disposition is FiniteCandidateDisposition.SCOPE_MISMATCH for record in temporally_active)
        else FiniteSelectionStatus.ABSENT
    )
    return (
        FiniteSelectionRow(
            cell=cell,
            status=status,
            candidate_set_id=candidate_set.candidate_set_id,
            decision_basis=basis,
        ),
        candidate_set,
    )


def derive_finite_selection_index(dataset: FiniteSelectionDataset) -> FiniteSelectionIndex:
    """Enumerate every declared cell and derive one result per cell."""

    if not isinstance(dataset, FiniteSelectionDataset):
        raise TypeError("derive_finite_selection_index.dataset must be FiniteSelectionDataset")
    rows: dict[str, FiniteSelectionRow] = {}
    candidate_sets: dict[str, FiniteCandidateSet] = {}
    population_roots: dict[str, str] = {}
    for cell in dataset.cells():
        row, candidate_set = derive_finite_selection_cell(dataset, cell)
        if cell.cell_id in rows:
            raise FiniteSelectionError("finite cell identity collision")
        rows[cell.cell_id] = row
        candidate_sets[cell.cell_id] = candidate_set
        population_roots[cell.cell_id] = candidate_set.fact_population_root
    return FiniteSelectionIndex(
        rows=rows,
        candidate_sets=candidate_sets,
        cell_fact_population_roots=population_roots,
        binding=dataset.binding,
        profile_root=dataset.profile_root,
        fact_root=dataset.fact_root,
        scope_predicate_root=dataset.scope_predicate_root,
        scope_query_root=dataset.scope_query_root,
        residual_policy_root=dataset.residual_policy_root,
        precedence_override_root=dataset.precedence_override_root,
        effect_boundary_root=dataset.effect_boundary_root,
        account_boundary_root=dataset.account_boundary_root,
    )


# Convenient names for callers that treat this lane as the future successor
# without changing the existing v0 ``SelectionRow``/``SelectionProfile``.
SelectionInterval = FiniteSelectionInterval
SelectionDataset = FiniteSelectionDataset
SelectionCell = FiniteSelectionCell
SelectionCandidateRecord = FiniteCandidateRecord
SelectionCandidateUniverse = FiniteSelectionIndex
