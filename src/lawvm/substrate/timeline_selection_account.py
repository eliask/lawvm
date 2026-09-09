"""Population-relative, observation-only timeline selection account.

This module is the small R4 evidence seam.  It consumes a complete typed
population of :class:`ProvisionTimeline` objects and independently computes a
declared finite query surface.  It deliberately does not call the core
selector, inspect a producer result, infer source completeness, or authorize
replay.  The account can therefore qualify a result *relative to its committed
population* while retaining honest currentness and portable-identity
nonclaims.
"""

from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import ClassVar

from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import irnode_content_hash, structural_subtree_hash
from lawvm.core.provenance import OperationSource
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

TIMELINE_SELECTION_ACCOUNT_RULE_ID = "lawvm.timeline_selection.account.r4.v1"
TIMELINE_SELECTION_CANDIDATE_RULE_ID = "lawvm.timeline_selection.candidate.r4.v1"
TIMELINE_SELECTION_CELL_RULE_ID = "lawvm.timeline_selection.cell.r4.v1"
TIMELINE_SELECTION_ACCOUNT_SCHEMA = "lawvm.timeline_selection.account.r4.v1"
_SUPPORTED_SCOPE_DIMENSIONS = frozenset(
    {"territory", "extent", "sector", "person_class", "contingency"}
)

class TimelineSelectionQualificationError(ValueError):
    """Malformed typed input at the population-relative selection waist."""


class TimelineSelectionAccountStatus(StrEnum):
    QUALIFIED = "qualified"
    BLOCKED = "blocked"
    NOT_COMPUTED = "not_computed"


class TimelineSelectionCellStatus(StrEnum):
    SELECTED = "selected"
    ABSENT = "absent"
    AMBIGUOUS_SCOPE = "ambiguous_scope"
    AMBIGUOUS_PRECEDENCE = "ambiguous_precedence"
    BLOCKED = "blocked"


class TimelineSelectionCandidateDisposition(StrEnum):
    ELIGIBLE = "eligible"
    EFFECTIVE_AFTER_QUERY = "effective_after_query"
    EXPIRED_AT_QUERY = "expired_at_query"
    ENACTED_AFTER_QUERY = "enacted_after_query"
    BRANCH_MISMATCH = "branch_mismatch"
    LANGUAGE_MISMATCH = "language_mismatch"
    SCOPE_MISSING = "scope_missing"
    SCOPE_MISMATCH = "scope_mismatch"
    SCOPE_UNSUPPORTED = "scope_unsupported"
    CONTENT_HASH_MISMATCH = "content_hash_mismatch"
    LOWER_PRECEDENCE = "lower_precedence"
    PRECEDENCE_CONFLICT = "precedence_conflict"


class TimelineSelectionResidualCode(StrEnum):
    POPULATION_ROOT_MISMATCH = "timeline_selection_population_root_mismatch"
    MISSING_TIMELINE = "timeline_selection_missing_timeline"
    SURPLUS_TIMELINE = "timeline_selection_surplus_timeline"
    TIMELINE_CONTEXT_MISMATCH = "timeline_selection_context_mismatch"
    BOUNDARY_NOT_QUALIFIED = "temporal_boundary_not_qualified"
    CONTENT_HASH_MISMATCH = "timeline_selection_content_hash_mismatch"
    UNSUPPORTED_SCOPE = "timeline_selection_unsupported_scope"
    PRECEDENCE_AMBIGUOUS = "timeline_selection_precedence_ambiguous"


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionFinding:
    code: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not str or not self.code.strip():
            raise TimelineSelectionQualificationError("finding code must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise TimelineSelectionQualificationError("finding detail must be non-empty text")

    @property
    def finding_id(self) -> str:
        return leaf_hash("timeline_selection_finding", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"code": self.code, "detail": self.detail}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionResidual:
    code: TimelineSelectionResidualCode
    subject: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineSelectionResidualCode:
            raise TypeError("residual code must use TimelineSelectionResidualCode")
        for name in ("subject", "detail"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TimelineSelectionQualificationError(f"residual {name} must be non-empty text")

    @property
    def residual_id(self) -> str:
        return leaf_hash("timeline_selection_residual", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"code": self.code.value, "subject": self.subject, "detail": self.detail}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionScopeDimension:
    dimension: str
    values: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.dimension not in _SUPPORTED_SCOPE_DIMENSIONS:
            raise TimelineSelectionQualificationError(
                f"unsupported scope dimension {self.dimension!r}"
            )
        if type(self.values) is not tuple or not self.values:
            raise TimelineSelectionQualificationError("scope dimension needs typed values")
        if any(type(value) is not str or not value.strip() for value in self.values):
            raise TimelineSelectionQualificationError("scope values must be non-empty text")
        object.__setattr__(self, "values", tuple(sorted(set(self.values))))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"dimension": self.dimension, "values": list(self.values)}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionProfile:
    profile_id: str
    work_id: str
    query_type: str
    branch_id: str
    language_id: str
    addresses: tuple[LegalAddress, ...]
    as_of_dates: tuple[str, ...]
    scope_dimensions: tuple[TimelineSelectionScopeDimension, ...] = ()
    source_policy_id: str = ""
    population_scope: str = "exact"

    def __post_init__(self) -> None:
        for name in ("profile_id", "work_id", "branch_id", "language_id", "source_policy_id"):
            value = getattr(self, name)
            if type(value) is not str or (name != "source_policy_id" and not value.strip()):
                raise TimelineSelectionQualificationError(f"profile {name} is malformed")
        if self.query_type not in {"governing", "in_force"}:
            raise TimelineSelectionQualificationError("profile query_type is not registered")
        if self.population_scope not in {"exact", "complete"}:
            raise TimelineSelectionQualificationError(
                "profile population_scope must be exact or complete"
            )
        if type(self.addresses) is not tuple or not self.addresses:
            raise TimelineSelectionQualificationError("profile must declare addresses")
        if any(type(address) is not LegalAddress for address in self.addresses):
            raise TypeError("profile addresses must be LegalAddress")
        if len(set(self.addresses)) != len(self.addresses):
            raise TimelineSelectionQualificationError("profile addresses must be unique")
        object.__setattr__(self, "addresses", tuple(sorted(self.addresses, key=_address_key)))
        if type(self.as_of_dates) is not tuple or not self.as_of_dates:
            raise TimelineSelectionQualificationError("profile must declare dates")
        for as_of in self.as_of_dates:
            try:
                date.fromisoformat(as_of)
            except (TypeError, ValueError) as exc:
                raise TimelineSelectionQualificationError(f"invalid profile date {as_of!r}") from exc
        if len(set(self.as_of_dates)) != len(self.as_of_dates):
            raise TimelineSelectionQualificationError("profile dates must be unique")
        object.__setattr__(self, "as_of_dates", tuple(sorted(self.as_of_dates)))
        if any(type(item) is not TimelineSelectionScopeDimension for item in self.scope_dimensions):
            raise TypeError("profile scope_dimensions must be typed")
        if len({item.dimension for item in self.scope_dimensions}) != len(self.scope_dimensions):
            raise TimelineSelectionQualificationError("profile scope dimensions must be unique")

    @property
    def scope_by_dimension(self) -> dict[str, tuple[str, ...]]:
        return {item.dimension: item.values for item in self.scope_dimensions}

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": TIMELINE_SELECTION_ACCOUNT_RULE_ID,
            "profile_id": self.profile_id,
            "work_id": self.work_id,
            "query_type": self.query_type,
            "branch_id": self.branch_id,
            "language_id": self.language_id,
            "addresses": [_address_projection(address) for address in self.addresses],
            "as_of_dates": list(sorted(self.as_of_dates)),
            "scope_dimensions": [
                item.to_canonical_dict()
                for item in sorted(self.scope_dimensions, key=lambda item: item.dimension)
            ],
            "source_policy_id": self.source_policy_id,
            "population_scope": self.population_scope,
        }

    @property
    def profile_root(self) -> str:
        return leaf_hash("timeline_selection_profile", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionTimelineInput:
    address: LegalAddress
    timeline: ProvisionTimeline
    branch_id: str
    language_id: str
    timeline_context_root: str

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress or type(self.timeline) is not ProvisionTimeline:
            raise TypeError("timeline input requires exact LegalAddress and ProvisionTimeline")
        if self.timeline.address != self.address:
            raise TimelineSelectionQualificationError("timeline input address differs from owner")
        for name in ("branch_id", "language_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TimelineSelectionQualificationError(f"timeline input {name} is malformed")
        if type(self.timeline_context_root) is not str or not self.timeline_context_root.strip():
            raise TimelineSelectionQualificationError("timeline input context root is malformed")

    @property
    def timeline_root(self) -> str:
        return leaf_hash(
            "timeline_selection_timeline",
            {
                "address": _address_projection(self.address),
                "branch_id": self.branch_id,
                "language_id": self.language_id,
                "timeline_context_root": self.timeline_context_root,
                "versions": [_version_identity(version) for version in self.timeline.versions],
            },
        )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionPopulation:
    work_id: str
    timelines: tuple[TimelineSelectionTimelineInput, ...]
    population_root: str
    timeline_context_root: str
    migration_context_root: str
    source_policy_id: str

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id.strip():
            raise TimelineSelectionQualificationError("population work_id is required")
        if type(self.timelines) is not tuple or any(
            type(item) is not TimelineSelectionTimelineInput for item in self.timelines
        ):
            raise TypeError("population timelines need exact carriers")
        ordered = tuple(sorted(self.timelines, key=lambda item: _address_key(item.address)))
        if len({item.address for item in ordered}) != len(ordered):
            raise TimelineSelectionQualificationError("population has duplicate addresses")
        object.__setattr__(self, "timelines", ordered)
        for name in (
            "population_root",
            "timeline_context_root",
            "migration_context_root",
            "source_policy_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TimelineSelectionQualificationError(f"population {name} is malformed")

    @property
    def recomputed_population_root(self) -> str:
        return leaf_hash(
            "timeline_selection_population",
            {
                "work_id": self.work_id,
                "timelines": [item.timeline_root for item in self.timelines],
                "timeline_context_root": self.timeline_context_root,
                "migration_context_root": self.migration_context_root,
                "source_policy_id": self.source_policy_id,
            },
        )

    @property
    def by_address(self) -> dict[LegalAddress, TimelineSelectionTimelineInput]:
        return {item.address: item for item in self.timelines}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionBoundaryOwner:
    owner_ref: str
    target_address: LegalAddress
    effective_date: str

    def __post_init__(self) -> None:
        if type(self.owner_ref) is not str or not self.owner_ref.strip():
            raise TimelineSelectionQualificationError("boundary owner_ref is required")
        if type(self.target_address) is not LegalAddress:
            raise TypeError("boundary target_address must be LegalAddress")
        try:
            date.fromisoformat(self.effective_date)
        except (TypeError, ValueError) as exc:
            raise TimelineSelectionQualificationError("boundary effective_date is invalid") from exc

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "owner_ref": self.owner_ref,
            "target_address": _address_projection(self.target_address),
            "effective_date": self.effective_date,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionBoundaryWitness:
    as_of: str
    owners: tuple[TimelineSelectionBoundaryOwner, ...]
    timeline_context_root: str
    rule_id: str
    typed_fixed_date: bool = True

    def __post_init__(self) -> None:
        try:
            date.fromisoformat(self.as_of)
        except (TypeError, ValueError) as exc:
            raise TimelineSelectionQualificationError("boundary witness as_of is invalid") from exc
        if type(self.owners) is not tuple or not self.owners or any(
            type(item) is not TimelineSelectionBoundaryOwner for item in self.owners
        ):
            raise TypeError("boundary witness owners need exact carriers")
        if len({item.owner_ref for item in self.owners}) != len(self.owners):
            raise TimelineSelectionQualificationError("boundary owner refs must be unique")
        object.__setattr__(self, "owners", tuple(sorted(self.owners, key=lambda item: item.owner_ref)))
        for name in ("timeline_context_root", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TimelineSelectionQualificationError(f"boundary witness {name} is malformed")
        if type(self.typed_fixed_date) is not bool:
            raise TypeError("typed_fixed_date must be bool")

    @property
    def witness_id(self) -> str:
        return leaf_hash("timeline_selection_boundary", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "as_of": self.as_of,
            "owners": [item.to_canonical_dict() for item in self.owners],
            "timeline_context_root": self.timeline_context_root,
            "rule_id": self.rule_id,
            "typed_fixed_date": self.typed_fixed_date,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionCandidate:
    address: LegalAddress
    branch_id: str
    language_id: str
    effective: str
    enacted: str
    expires: str
    variant_kind: str
    operation_sequence: int
    source_id: str
    content_root: str
    declared_content_hash: str
    structure_root: str
    source_projection_root: str
    timeline_context_root: str
    applicability: tuple[ScopePredicate, ...]
    candidate_id: str

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("candidate address must be LegalAddress")
        for name in (
            "branch_id",
            "language_id",
            "effective",
            "enacted",
            "expires",
            "variant_kind",
            "source_id",
            "content_root",
            "declared_content_hash",
            "structure_root",
            "source_projection_root",
            "timeline_context_root",
            "candidate_id",
        ):
            if type(getattr(self, name)) is not str:
                raise TypeError(f"candidate {name} must be a string")
        if self.variant_kind not in {"permanent", "temporary"}:
            raise TimelineSelectionQualificationError("candidate rail is unsupported")
        if type(self.operation_sequence) is not int or self.operation_sequence < 0:
            raise TimelineSelectionQualificationError("candidate operation_sequence is malformed")
        if type(self.applicability) is not tuple or any(
            type(item) is not ScopePredicate for item in self.applicability
        ):
            raise TypeError("candidate applicability must be typed")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": TIMELINE_SELECTION_CANDIDATE_RULE_ID,
            "candidate_id": self.candidate_id,
            **self.to_identity_dict(),
        }

    def to_identity_dict(self) -> dict[str, JsonValue]:
        """Return the candidate fields committed by ``candidate_id``.

        The canonical record also carries the rule and the derived ID.  Those
        framing fields are deliberately excluded from the identity body so a
        verifier can rederive the ID from the record without circularity.
        """

        return _candidate_identity_projection(
            address=self.address,
            branch_id=self.branch_id,
            language_id=self.language_id,
            effective=self.effective,
            enacted=self.enacted,
            expires=self.expires,
            variant_kind=self.variant_kind,
            operation_sequence=self.operation_sequence,
            source_id=self.source_id,
            content_root=self.content_root,
            declared_content_hash=self.declared_content_hash,
            structure_root=self.structure_root,
            source_projection_root=self.source_projection_root,
            timeline_context_root=self.timeline_context_root,
            applicability=self.applicability,
        )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionCandidateRow:
    candidate: TimelineSelectionCandidate
    disposition: TimelineSelectionCandidateDisposition
    eligible: bool
    reason: str
    missing_scope_dimensions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.candidate) is not TimelineSelectionCandidate:
            raise TypeError("candidate row requires exact candidate")
        if type(self.disposition) is not TimelineSelectionCandidateDisposition:
            raise TypeError("candidate row disposition is not closed")
        if type(self.eligible) is not bool or self.eligible != (
            self.disposition is TimelineSelectionCandidateDisposition.ELIGIBLE
        ):
            raise TimelineSelectionQualificationError("candidate row eligibility mismatch")
        if type(self.reason) is not str or not self.reason.strip():
            raise TimelineSelectionQualificationError("candidate row reason is required")
        object.__setattr__(self, "missing_scope_dimensions", tuple(sorted(set(self.missing_scope_dimensions))))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "candidate": self.candidate.to_canonical_dict(),
            "disposition": self.disposition.value,
            "eligible": self.eligible,
            "reason": self.reason,
            "missing_scope_dimensions": list(self.missing_scope_dimensions),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionCellAccount:
    address: LegalAddress
    as_of: str
    profile_id: str
    population_root: str
    candidates: tuple[TimelineSelectionCandidateRow, ...]
    cell_status: TimelineSelectionCellStatus
    selected_candidate_id: str | None = None
    selected_state_root: str | None = None
    required_scope_dimensions: tuple[str, ...] = ()
    residuals: tuple[TimelineSelectionResidual, ...] = ()

    @property
    def status(self) -> TimelineSelectionCellStatus:
        """Compatibility view; the serialized field is cell-scoped."""
        return self.cell_status

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress or type(self.cell_status) is not TimelineSelectionCellStatus:
            raise TypeError("cell address/status carriers are malformed")
        if type(self.candidates) is not tuple or any(
            type(item) is not TimelineSelectionCandidateRow for item in self.candidates
        ):
            raise TypeError("cell candidates need exact rows")
        if self.cell_status is TimelineSelectionCellStatus.SELECTED:
            if not self.selected_candidate_id or not self.selected_state_root:
                raise TimelineSelectionQualificationError("selected cell needs selected state")
        elif self.selected_candidate_id is not None or self.selected_state_root is not None:
            raise TimelineSelectionQualificationError("non-selected cell cannot carry selected state")
        if any(type(item) is not TimelineSelectionResidual for item in self.residuals):
            raise TypeError("cell residuals need exact carriers")
        object.__setattr__(self, "candidates", tuple(sorted(self.candidates, key=lambda item: item.candidate.candidate_id)))
        object.__setattr__(self, "required_scope_dimensions", tuple(sorted(set(self.required_scope_dimensions))))
        object.__setattr__(self, "residuals", tuple(sorted(self.residuals, key=lambda item: item.residual_id)))

    @property
    def cell_id(self) -> str:
        return leaf_hash(
            TIMELINE_SELECTION_CELL_RULE_ID,
            {"profile_id": self.profile_id, "address": _address_projection(self.address), "as_of": self.as_of},
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": TIMELINE_SELECTION_CELL_RULE_ID,
            "cell_id": self.cell_id,
            "profile_id": self.profile_id,
            "address": _address_projection(self.address),
            "as_of": self.as_of,
            "population_root": self.population_root,
            "candidates": [item.to_canonical_dict() for item in self.candidates],
            "cell_status": self.cell_status.value,
            "selected_candidate_id": self.selected_candidate_id,
            "selected_state_root": self.selected_state_root,
            "required_scope_dimensions": list(self.required_scope_dimensions),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }

    @property
    def cell_root(self) -> str:
        return leaf_hash("timeline_selection_cell_account", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineSelectionAccount:
    profile: TimelineSelectionProfile
    population: TimelineSelectionPopulation
    boundary_witnesses: tuple[TimelineSelectionBoundaryWitness, ...]
    cells: tuple[TimelineSelectionCellAccount, ...]
    account_status: TimelineSelectionAccountStatus
    residuals: tuple[TimelineSelectionResidual, ...] = ()
    findings: tuple[TimelineSelectionFinding, ...] = ()

    @property
    def status(self) -> TimelineSelectionAccountStatus:
        """Compatibility view; the serialized field is account-scoped."""
        return self.account_status

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    source_currentness_not_computed: ClassVar[bool] = True
    portable_version_identity_not_computed: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if type(self.profile) is not TimelineSelectionProfile or type(self.population) is not TimelineSelectionPopulation:
            raise TypeError("account profile/population carriers are malformed")
        if type(self.boundary_witnesses) is not tuple or any(
            type(item) is not TimelineSelectionBoundaryWitness for item in self.boundary_witnesses
        ):
            raise TypeError("account boundaries need exact carriers")
        if type(self.cells) is not tuple or any(type(item) is not TimelineSelectionCellAccount for item in self.cells):
            raise TypeError("account cells need exact carriers")
        if type(self.account_status) is not TimelineSelectionAccountStatus:
            raise TypeError("account status is not closed")
        if any(type(item) is not TimelineSelectionResidual for item in self.residuals):
            raise TypeError("account residuals need exact carriers")
        if any(type(item) is not TimelineSelectionFinding for item in self.findings):
            raise TypeError("account findings need exact carriers")
        object.__setattr__(self, "boundary_witnesses", tuple(sorted(self.boundary_witnesses, key=lambda item: item.witness_id)))
        object.__setattr__(self, "cells", tuple(sorted(self.cells, key=lambda item: item.cell_id)))
        object.__setattr__(self, "residuals", tuple(sorted(self.residuals, key=lambda item: item.residual_id)))
        object.__setattr__(self, "findings", tuple(sorted(self.findings, key=lambda item: item.finding_id)))

    @property
    def qualified(self) -> bool:
        return self.account_status is TimelineSelectionAccountStatus.QUALIFIED and not self.residuals and self.valid

    @property
    def valid(self) -> bool:
        """Recheck the account's typed graph after construction.

        The builder is not the only way an immutable dossier can be assembled:
        codecs, tests, and review tooling may use ``dataclasses.replace``.  A
        qualified claim therefore needs a local re-derivation guard for roots,
        candidate IDs, cell coverage, and selected-state commitments.  This
        guard never recomputes legal meaning from source text; it only checks
        the already-owned typed projections.
        """

        try:
            expected_population_residuals = _population_residuals(
                self.population,
                self.profile,
                self.boundary_witnesses,
            )
            if self.residuals != expected_population_residuals:
                return False
            required_finding_codes = tuple(
                sorted(item.code for item in self.findings)
            )
            expected_base_findings = _base_selection_findings()
            for expected_finding in expected_base_findings:
                if required_finding_codes.count(expected_finding.code) != 1:
                    return False
                if expected_finding not in self.findings:
                    return False
            if self.population.work_id != self.profile.work_id:
                return False
            if self.population.source_policy_id != self.profile.source_policy_id:
                return False
            if self.population.population_root != self.population.recomputed_population_root:
                return False
            expected_addresses = set(self.profile.addresses)
            if {item.as_of for item in self.boundary_witnesses} != set(self.profile.as_of_dates):
                return False
            for witness in self.boundary_witnesses:
                if (
                    not witness.typed_fixed_date
                    or witness.timeline_context_root != self.population.timeline_context_root
                    or {item.target_address for item in witness.owners} != expected_addresses
                    or any(item.effective_date != witness.as_of for item in witness.owners)
                ):
                    return False
            expected_cells = {
                leaf_hash(
                    TIMELINE_SELECTION_CELL_RULE_ID,
                    {
                        "profile_id": self.profile.profile_id,
                        "address": _address_projection(address),
                        "as_of": as_of,
                    },
                )
                for address in self.profile.addresses
                for as_of in self.profile.as_of_dates
            }
            if {cell.cell_id for cell in self.cells} != expected_cells:
                return False
            if len(self.cells) != len(expected_cells):
                return False
            population_by_address = self.population.by_address
            expected_statuses: list[TimelineSelectionCellStatus] = []
            for cell in self.cells:
                entry = population_by_address.get(cell.address)
                expected_cell = _cell(
                    entry,
                    cell.address,
                    self.profile,
                    cell.as_of,
                    self.population,
                    expected_population_residuals,
                )
                if expected_cell != cell:
                    return False
                expected_statuses.append(expected_cell.cell_status)
            expected_status = (
                TimelineSelectionAccountStatus.BLOCKED
                if expected_population_residuals
                or any(
                    status
                    in {
                        TimelineSelectionCellStatus.BLOCKED,
                        TimelineSelectionCellStatus.AMBIGUOUS_SCOPE,
                        TimelineSelectionCellStatus.AMBIGUOUS_PRECEDENCE,
                    }
                    for status in expected_statuses
                )
                else TimelineSelectionAccountStatus.QUALIFIED
            )
            if self.account_status is not expected_status:
                return False
            return True
        except (StopIteration, TypeError, ValueError):
            return False

    @property
    def account_root(self) -> str:
        return leaf_hash("timeline_selection_account", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": TIMELINE_SELECTION_ACCOUNT_SCHEMA,
            "profile": self.profile.to_canonical_dict(),
            "population_root": self.population.population_root,
            "recomputed_population_root": self.population.recomputed_population_root,
            "timeline_context_root": self.population.timeline_context_root,
            "migration_context_root": self.population.migration_context_root,
            "boundary_witnesses": [item.to_canonical_dict() for item in self.boundary_witnesses],
            "cells": [item.to_canonical_dict() for item in self.cells],
            "account_status": self.account_status.value,
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "findings": [item.to_canonical_dict() for item in self.findings],
            "source_currentness_not_computed": True,
            "portable_version_identity_not_computed": True,
            "replay_authorized": False,
        }


def _address_key(address: LegalAddress) -> tuple[object, ...]:
    return (address.root or "", address.path, address.special.value if address.special else "", address.ordinals)


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    return {
        "root": address.root,
        "special": address.special.value if address.special else None,
        "path": [[kind, label] for kind, label in address.path],
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
    }


def _scope_projection(predicate: ScopePredicate) -> dict[str, JsonValue]:
    return {"dimension": predicate.dimension, "includes": sorted(predicate.includes)}


def _replay_origin_projection(
    origin: ProvisionWriteOrigin | None,
) -> dict[str, JsonValue] | None:
    if origin is None:
        return None
    return {
        "op_id": origin.op_id,
        "action": origin.action.value,
        "original_target": _address_projection(origin.original_target),
        "landed_target": _address_projection(origin.landed_target),
        "declared_destination": (
            None
            if origin.declared_destination is None
            else _address_projection(origin.declared_destination)
        ),
        "resolved_effective": origin.resolved_effective,
    }


def _replay_origin_root(
    origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None,
) -> str:
    if origin is None:
        return ""
    if type(origin) is ProvisionWriteOrigin:
        return leaf_hash(
            "timeline_selection_replay_origin",
            _replay_origin_projection(origin),
        )
    if type(origin) is CommittedContributionWriteOrigin:
        # The contribution's own origin_root already commits every semantic
        # field; reuse it so provenance changes remain visible to the account.
        return origin.origin_root
    raise TypeError(
        "replay origin must be exactly ProvisionWriteOrigin, "
        "CommittedContributionWriteOrigin, or None"
    )


def _candidate_identity_projection(
    *,
    address: LegalAddress,
    branch_id: str,
    language_id: str,
    effective: str,
    enacted: str,
    expires: str,
    variant_kind: str,
    operation_sequence: int,
    source_id: str,
    content_root: str,
    declared_content_hash: str,
    structure_root: str,
    source_projection_root: str,
    timeline_context_root: str,
    applicability: tuple[ScopePredicate, ...],
) -> dict[str, JsonValue]:
    return {
        "address": _address_projection(address),
        "branch_id": branch_id,
        "language_id": language_id,
        "effective": effective,
        "enacted": enacted,
        "expires": expires,
        "variant_kind": variant_kind,
        "operation_sequence": operation_sequence,
        "source_id": source_id,
        "content_root": content_root,
        "declared_content_hash": declared_content_hash,
        "structure_root": structure_root,
        "source_projection_root": source_projection_root,
        "timeline_context_root": timeline_context_root,
        "applicability": [_scope_projection(item) for item in applicability],
    }


def _population_residuals(
    population: TimelineSelectionPopulation,
    profile: TimelineSelectionProfile,
    boundary_witnesses: tuple[TimelineSelectionBoundaryWitness, ...],
) -> tuple[TimelineSelectionResidual, ...]:
    """Recompute the population/boundary residual ledger for account validation."""

    residuals: list[TimelineSelectionResidual] = []
    if population.work_id != profile.work_id or population.source_policy_id != profile.source_policy_id:
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.POPULATION_ROOT_MISMATCH,
                profile.profile_id,
                "population/profile binding differs",
            )
        )
    if population.population_root != population.recomputed_population_root:
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.POPULATION_ROOT_MISMATCH,
                population.work_id,
                "declared population root does not match all pre-selection timelines",
            )
        )
    actual = set(item.address for item in population.timelines)
    expected = set(profile.addresses)
    for address in sorted(expected - actual, key=_address_key):
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.MISSING_TIMELINE,
                str(address),
                "profile address absent from population",
            )
        )
    if profile.population_scope == "exact":
        for address in sorted(actual - expected, key=_address_key):
            residuals.append(
                TimelineSelectionResidual(
                    TimelineSelectionResidualCode.SURPLUS_TIMELINE,
                    str(address),
                    "population address outside profile",
                )
            )
    if any(item.timeline_context_root != population.timeline_context_root for item in population.timelines):
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.TIMELINE_CONTEXT_MISMATCH,
                population.work_id,
                "timeline context differs from population context",
            )
        )
    if any(
        item.branch_id != profile.branch_id or item.language_id != profile.language_id
        for item in population.timelines
    ):
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.TIMELINE_CONTEXT_MISMATCH,
                population.work_id,
                "timeline branch/language differs from the registered selection profile",
            )
        )
    if {item.as_of for item in boundary_witnesses} != set(profile.as_of_dates):
        residuals.append(
            TimelineSelectionResidual(
                TimelineSelectionResidualCode.BOUNDARY_NOT_QUALIFIED,
                profile.profile_id,
                "boundary witnesses do not cover exactly the profile dates",
            )
        )
    for witness in boundary_witnesses:
        if (
            not witness.typed_fixed_date
            or witness.timeline_context_root != population.timeline_context_root
            or {item.target_address for item in witness.owners} != expected
            or any(item.effective_date != witness.as_of for item in witness.owners)
        ):
            residuals.append(
                TimelineSelectionResidual(
                    TimelineSelectionResidualCode.BOUNDARY_NOT_QUALIFIED,
                    witness.witness_id,
                    "boundary owner/date/context proof is incomplete",
                )
            )
    return tuple(sorted(residuals, key=lambda item: item.residual_id))


def _source_projection(source: OperationSource | None) -> dict[str, JsonValue] | None:
    if source is None:
        return None
    anchor = source.source_anchor
    return {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": [
            {
                "source_statute_id": item.source_statute_id,
                "source_title": item.source_title,
                "enacted": item.enacted,
                "effective": item.effective,
                "new_expires": item.new_expires,
                "section_labels": sorted(item.section_labels),
            }
            for item in source.expiry_chain
        ],
        "raw_text": source.raw_text,
        "source_anchor": (
            None
            if anchor is None
            else {
                "source_artifact_id": anchor.source_artifact_id,
                "byte_offset": anchor.byte_offset,
                "byte_len": anchor.byte_len,
                "quote_hash": anchor.quote_hash,
            }
        ),
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }


def _version_identity(version: ProvisionVersion) -> str:
    return leaf_hash(
        "timeline_selection_version",
        {
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "variant_kind": version.variant_kind,
            "operation_sequence": version.operation_sequence,
            "content_root": irnode_content_hash(version.content),
            "structure_root": structural_subtree_hash(version.content),
            "declared_content_hash": version.content_hash,
            "source": _source_projection(version.source),
            "applicability": [_scope_projection(item) for item in version.applicability],
            "replay_origin_root": _replay_origin_root(version.replay_origin),
        },
    )


def _project_candidate(
    entry: TimelineSelectionTimelineInput,
    version: ProvisionVersion,
    *,
    timeline_context_root: str,
) -> TimelineSelectionCandidate:
    source_id = version_source_grouping_key(version)
    source_root = leaf_hash("timeline_selection_source_projection", _source_projection(version.source))
    body = _candidate_identity_projection(
        address=entry.address,
        branch_id=entry.branch_id,
        language_id=entry.language_id,
        effective=version.effective,
        enacted=version.enacted,
        expires=version.expires,
        variant_kind=version.variant_kind,
        operation_sequence=version.operation_sequence,
        source_id=source_id,
        content_root=irnode_content_hash(version.content),
        declared_content_hash=version.content_hash,
        structure_root=structural_subtree_hash(version.content),
        source_projection_root=source_root,
        timeline_context_root=timeline_context_root,
        applicability=tuple(version.applicability),
    )
    return TimelineSelectionCandidate(
        address=entry.address,
        branch_id=entry.branch_id,
        language_id=entry.language_id,
        effective=version.effective,
        enacted=version.enacted,
        expires=version.expires,
        variant_kind=version.variant_kind,
        operation_sequence=version.operation_sequence,
        source_id=source_id,
        content_root=irnode_content_hash(version.content),
        declared_content_hash=version.content_hash,
        structure_root=structural_subtree_hash(version.content),
        source_projection_root=source_root,
        timeline_context_root=timeline_context_root,
        applicability=tuple(version.applicability),
        candidate_id=leaf_hash(TIMELINE_SELECTION_CANDIDATE_RULE_ID, body),
    )


def _candidate_identity_matches_version(
    candidate: TimelineSelectionCandidate,
    version: ProvisionVersion,
    entry: TimelineSelectionTimelineInput,
) -> bool:
    return candidate == _project_candidate(
        entry,
        version,
        timeline_context_root=candidate.timeline_context_root,
    )


def _selected_state_root(
    profile: TimelineSelectionProfile,
    address: LegalAddress,
    as_of: str,
    candidate: TimelineSelectionCandidate,
    population_root: str,
    timeline_context_root: str,
) -> str:
    return leaf_hash(
        "timeline_selection_selected_state",
        {
            "profile_id": profile.profile_id,
            "address": _address_projection(address),
            "as_of": as_of,
            "candidate_id": candidate.candidate_id,
            "content_root": candidate.content_root,
            "structure_root": candidate.structure_root,
            "population_root": population_root,
            "timeline_context_root": timeline_context_root,
        },
    )


def _scope_evaluation(candidate: TimelineSelectionCandidate, profile: TimelineSelectionProfile) -> tuple[TimelineSelectionCandidateDisposition, str, tuple[str, ...]]:
    query = profile.scope_by_dimension
    missing: set[str] = set()
    for predicate in candidate.applicability:
        if predicate.dimension not in _SUPPORTED_SCOPE_DIMENSIONS:
            return TimelineSelectionCandidateDisposition.SCOPE_UNSUPPORTED, "candidate scope dimension is unsupported", ()
        admitted = set(predicate.includes)
        supplied = query.get(predicate.dimension)
        if not admitted:
            continue
        if supplied is None:
            missing.add(predicate.dimension)
        elif not set(supplied).issubset(admitted):
            return TimelineSelectionCandidateDisposition.SCOPE_MISMATCH, "typed scope query does not satisfy candidate", ()
    if missing:
        return TimelineSelectionCandidateDisposition.SCOPE_MISSING, "typed scope query omitted a constrained dimension", tuple(sorted(missing))
    return TimelineSelectionCandidateDisposition.ELIGIBLE, "candidate is eligible", ()


def _candidate_rows(
    entry: TimelineSelectionTimelineInput,
    profile: TimelineSelectionProfile,
    as_of: str,
    *,
    timeline_context_root: str,
) -> tuple[tuple[TimelineSelectionCandidateRow, ...], tuple[TimelineSelectionResidual, ...], str | None]:
    projected = tuple(
        _project_candidate(entry, version, timeline_context_root=timeline_context_root)
        for version in entry.timeline.versions
    )
    rows: list[TimelineSelectionCandidateRow] = []
    residuals: list[TimelineSelectionResidual] = []
    for candidate, version in zip(projected, entry.timeline.versions, strict=True):
        if candidate.branch_id != profile.branch_id:
            disposition, reason = TimelineSelectionCandidateDisposition.BRANCH_MISMATCH, "candidate branch differs from query"
        elif candidate.language_id != profile.language_id:
            disposition, reason = TimelineSelectionCandidateDisposition.LANGUAGE_MISMATCH, "candidate language differs from query"
        elif candidate.effective > as_of:
            disposition, reason = TimelineSelectionCandidateDisposition.EFFECTIVE_AFTER_QUERY, "candidate effective date is after query"
        elif candidate.expires and candidate.expires <= as_of:
            disposition, reason = TimelineSelectionCandidateDisposition.EXPIRED_AT_QUERY, "candidate is outside exclusive expiry"
        elif profile.query_type == "in_force" and candidate.enacted and candidate.enacted > as_of:
            disposition, reason = TimelineSelectionCandidateDisposition.ENACTED_AFTER_QUERY, "candidate was not enacted at query"
        elif version.content_hash and version.content_hash != candidate.content_root:
            disposition, reason = TimelineSelectionCandidateDisposition.CONTENT_HASH_MISMATCH, "declared content hash differs from typed content root"
            residuals.append(TimelineSelectionResidual(TimelineSelectionResidualCode.CONTENT_HASH_MISMATCH, candidate.candidate_id, reason))
        else:
            disposition, reason, missing = _scope_evaluation(candidate, profile)
            rows.append(TimelineSelectionCandidateRow(candidate, disposition, disposition is TimelineSelectionCandidateDisposition.ELIGIBLE, reason, missing))
            if disposition is TimelineSelectionCandidateDisposition.SCOPE_UNSUPPORTED:
                residuals.append(TimelineSelectionResidual(TimelineSelectionResidualCode.UNSUPPORTED_SCOPE, candidate.candidate_id, reason))
            continue
        rows.append(TimelineSelectionCandidateRow(candidate, disposition, False, reason))
    eligible = [row.candidate for row in rows if row.eligible]
    if not eligible:
        return tuple(rows), tuple(residuals), None
    rail = max(1 if item.variant_kind == "temporary" else 0 for item in eligible)
    frontier = [item for item in eligible if (1 if item.variant_kind == "temporary" else 0) == rail]
    latest = max((item.effective, item.enacted) for item in frontier)
    frontier = [item for item in frontier if (item.effective, item.enacted) == latest]
    by_source: dict[str, list[TimelineSelectionCandidate]] = {}
    for item in frontier:
        by_source.setdefault(item.source_id, []).append(item)
    winners: list[TimelineSelectionCandidate] = []
    for same_source in by_source.values():
        sequence = max(item.operation_sequence for item in same_source)
        winners.extend(item for item in same_source if item.operation_sequence == sequence)
    if len(winners) != 1:
        residuals.append(TimelineSelectionResidual(TimelineSelectionResidualCode.PRECEDENCE_AMBIGUOUS, str(entry.address), "same-rank frontier has no unique source-local winner"))
        ids = {item.candidate_id for item in winners}
        updated_conflict: list[TimelineSelectionCandidateRow] = []
        for row in rows:
            typed_row: TimelineSelectionCandidateRow = row
            if typed_row.candidate.candidate_id in ids:
                updated_conflict.append(
                    replace(
                        typed_row,
                        disposition=TimelineSelectionCandidateDisposition.PRECEDENCE_CONFLICT,
                        eligible=False,
                        reason="same-rank candidates remain incomparable",
                    )
                )
            else:
                updated_conflict.append(typed_row)
        rows = updated_conflict
        return tuple(rows), tuple(residuals), None
    winner_id = winners[0].candidate_id
    updated_dom: list[TimelineSelectionCandidateRow] = []
    for row in rows:
        typed_row: TimelineSelectionCandidateRow = row
        if typed_row.eligible and typed_row.candidate.candidate_id != winner_id:
            updated_dom.append(
                replace(
                    typed_row,
                    disposition=TimelineSelectionCandidateDisposition.LOWER_PRECEDENCE,
                    eligible=False,
                    reason=f"dominated by {winner_id}",
                )
            )
        else:
            updated_dom.append(typed_row)
    rows = updated_dom
    return tuple(rows), tuple(residuals), winner_id


def _cell(
    entry: TimelineSelectionTimelineInput | None,
    address: LegalAddress,
    profile: TimelineSelectionProfile,
    as_of: str,
    population: TimelineSelectionPopulation,
    inherited: tuple[TimelineSelectionResidual, ...],
) -> TimelineSelectionCellAccount:
    if entry is None:
        return TimelineSelectionCellAccount(
            address=address,
            as_of=as_of,
            profile_id=profile.profile_id,
            population_root=population.population_root,
            candidates=(),
            cell_status=TimelineSelectionCellStatus.BLOCKED,
            residuals=(
                *inherited,
                TimelineSelectionResidual(
                    TimelineSelectionResidualCode.MISSING_TIMELINE,
                    str(address),
                    "declared cell has no timeline",
                ),
            ),
        )
    rows, residuals, winner_id = _candidate_rows(
        entry,
        profile,
        as_of,
        timeline_context_root=population.timeline_context_root,
    )
    missing = tuple(sorted({dim for row in rows for dim in row.missing_scope_dimensions}))
    if any(item.code is TimelineSelectionResidualCode.PRECEDENCE_AMBIGUOUS for item in residuals):
        status, selected_id, selected_root = TimelineSelectionCellStatus.AMBIGUOUS_PRECEDENCE, None, None
    elif missing:
        status, selected_id, selected_root = TimelineSelectionCellStatus.AMBIGUOUS_SCOPE, None, None
    elif winner_id is None:
        status, selected_id, selected_root = TimelineSelectionCellStatus.ABSENT, None, None
    else:
        selected = next(item.candidate for item in rows if item.candidate.candidate_id == winner_id)
        selected_id = winner_id
        selected_root = _selected_state_root(
            profile,
            entry.address,
            as_of,
            selected,
            population.population_root,
            population.timeline_context_root,
        )
        status = TimelineSelectionCellStatus.SELECTED
    return TimelineSelectionCellAccount(
        address=entry.address,
        as_of=as_of,
        profile_id=profile.profile_id,
        population_root=population.population_root,
        candidates=rows,
        cell_status=status,
        selected_candidate_id=selected_id,
        selected_state_root=selected_root,
        required_scope_dimensions=missing,
        residuals=(*inherited, *residuals),
    )


def build_timeline_selection_account(population: TimelineSelectionPopulation, profile: TimelineSelectionProfile, boundary_witnesses: tuple[TimelineSelectionBoundaryWitness, ...]) -> TimelineSelectionAccount:
    """Build a total, independent selection account relative to ``population``."""
    if type(population) is not TimelineSelectionPopulation or type(profile) is not TimelineSelectionProfile:
        raise TypeError("selection account requires exact population and profile carriers")
    if type(boundary_witnesses) is not tuple or any(type(item) is not TimelineSelectionBoundaryWitness for item in boundary_witnesses):
        raise TypeError("boundary_witnesses must contain exact carriers")
    residuals = list(
        _population_residuals(population, profile, boundary_witnesses)
    )
    by_address = population.by_address
    cells = tuple(
        _cell(
            by_address.get(address),
            address,
            profile,
            as_of,
            population,
            tuple(residuals),
        )
        for as_of in sorted(profile.as_of_dates)
        for address in sorted(profile.addresses, key=_address_key)
    )
    findings = _base_selection_findings()
    account_status = TimelineSelectionAccountStatus.BLOCKED if residuals or any(cell.cell_status in {TimelineSelectionCellStatus.BLOCKED, TimelineSelectionCellStatus.AMBIGUOUS_SCOPE, TimelineSelectionCellStatus.AMBIGUOUS_PRECEDENCE} for cell in cells) else TimelineSelectionAccountStatus.QUALIFIED
    return TimelineSelectionAccount(
        profile=profile,
        population=population,
        boundary_witnesses=boundary_witnesses,
        cells=cells,
        account_status=account_status,
        residuals=tuple(residuals),
        findings=findings,
    )


def _base_selection_findings() -> tuple[TimelineSelectionFinding, ...]:
    """Return the mandatory nonclaim findings for every selection account.

    These are part of the account's typed evidence contract, not decorative
    labels. Keeping one canonical projection lets ``valid`` reject a
    coherently rebuilt account whose nonclaim text was altered or removed.
    Profile-specific findings may still be appended by an owning frontend.
    """

    return (
        TimelineSelectionFinding(
            "source_currentness_not_computed",
            "selection is relative to the supplied population; keeper currentness is outside this waist",
        ),
        TimelineSelectionFinding(
            "portable_version_identity_not_computed",
            "candidate IDs are account-local projections, not durable provision entity IDs",
        ),
    )


__all__ = [
    "TIMELINE_SELECTION_ACCOUNT_RULE_ID",
    "TIMELINE_SELECTION_CANDIDATE_RULE_ID",
    "TIMELINE_SELECTION_CELL_RULE_ID",
    "TimelineSelectionAccount",
    "TimelineSelectionAccountStatus",
    "TimelineSelectionBoundaryOwner",
    "TimelineSelectionBoundaryWitness",
    "TimelineSelectionCandidate",
    "TimelineSelectionCandidateDisposition",
    "TimelineSelectionCandidateRow",
    "TimelineSelectionCellAccount",
    "TimelineSelectionCellStatus",
    "TimelineSelectionFinding",
    "TimelineSelectionPopulation",
    "TimelineSelectionProfile",
    "TimelineSelectionQualificationError",
    "TimelineSelectionResidual",
    "TimelineSelectionResidualCode",
    "TimelineSelectionScopeDimension",
    "TimelineSelectionTimelineInput",
    "build_timeline_selection_account",
]
