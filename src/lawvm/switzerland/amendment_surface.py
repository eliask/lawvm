"""Language-neutral Swiss amendment surface and candidate carriers."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import ClassVar

from lawvm.core.expression_account import LegalExpressionRef, LegalWorkRef
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.payload_surface import CHPayloadSurface


class CHCandidateDisposition(StrEnum):
    READY = "ready"
    LANGUAGE_LOCAL = "language_local"
    BLOCKED = "blocked"
    MANUAL_FRONTIER = "manual_frontier"
    UNSUPPORTED_FAMILY = "unsupported_family"
    PATHOLOGY = "pathology"


@dataclass(frozen=True, slots=True)
class CHClauseUnit:
    unit_id: str
    text: str
    source_span: str
    payload_unit_id: str | None = None
    explicit_target_label: str | None = None
    source_event_id: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("unit_id", "text", "source_span"):
            if not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} must be non-empty")
        if self.payload_unit_id is not None and not self.payload_unit_id.strip():
            raise ValueError("payload_unit_id is either None or non-empty")


@dataclass(frozen=True, slots=True)
class CHModificationClause:
    """One AKN ``mod`` clause and its owned quoted-structure witness."""

    clause: CHClauseUnit
    modification_unit_id: str
    quoted_structure_unit_id: str | None

    def __post_init__(self) -> None:
        if not isinstance(self.clause, CHClauseUnit):
            raise TypeError("modification clause must carry a CHClauseUnit")
        if not self.modification_unit_id.strip():
            raise ValueError("modification unit identity is required")
        if self.quoted_structure_unit_id is not None and not self.quoted_structure_unit_id.strip():
            raise ValueError("quoted structure identity is either None or non-empty")


@dataclass(frozen=True, slots=True)
class CHClauseTerminalRow:
    clause_id: str
    candidate_ids: tuple[str, ...]
    disposition: CHCandidateDisposition
    residual_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.clause_id.strip() or not isinstance(self.disposition, CHCandidateDisposition):
            raise ValueError("clause terminal row identity/disposition is required")
        if len(set(self.candidate_ids)) != len(self.candidate_ids):
            raise ValueError("clause terminal candidate IDs must be unique")


@dataclass(frozen=True, slots=True)
class CHTargetCandidate:
    target_work: LegalWorkRef
    address: LegalAddress
    level: str
    source_basis: str
    subject_key: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.target_work, LegalWorkRef):
            raise TypeError("target_work must be LegalWorkRef")
        if not isinstance(self.address, LegalAddress):
            raise TypeError("target address must be LegalAddress")
        if not self.level.strip() or not self.source_basis.strip():
            raise ValueError("target level and basis are required")
        if not self.address.path:
            raise ValueError("target address must identify a structural node")
        subject_key = self.subject_key.strip()
        if not subject_key:
            kind, label = self.address.path[-1]
            subject_key = f"{self.target_work.canonical_id}|{kind}|{label}"
        object.__setattr__(self, "subject_key", subject_key)


@dataclass(frozen=True, slots=True)
class CHTemporalSurface:
    effective_date: date | None
    derivation: str
    source_text: str

    def __post_init__(self) -> None:
        if not self.derivation.strip() or not self.source_text.strip():
            raise ValueError("temporal surface requires derivation and source text")


@dataclass(frozen=True, slots=True)
class CHLanguageOperationCandidate:
    expression: LegalExpressionRef
    clause: CHClauseUnit
    parser_rule_id: str
    action: StructuralAction | None
    target_candidates: tuple[CHTargetCandidate, ...]
    temporal: CHTemporalSurface
    payload: CHPayloadSurface | None
    disposition: CHCandidateDisposition
    residual_ids: tuple[str, ...] = ()
    construction_family: str = ""
    source_manifestation_id: str = ""
    candidate_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            not self.parser_rule_id.strip()
            or not self.construction_family.strip()
            or not self.source_manifestation_id.strip()
            or any(
            type(residual_id) is not str or not residual_id.strip() for residual_id in self.residual_ids
            )
        ):
            raise ValueError("candidate parser rule/residuals are malformed")
        if not self.target_candidates and self.disposition is CHCandidateDisposition.READY:
            raise ValueError("ready candidate requires an explicit target candidate")
        if self.action is not None and not isinstance(self.action, StructuralAction):
            raise TypeError("action must be StructuralAction or None")
        object.__setattr__(
            self,
            "candidate_id",
            leaf_hash(
                "ch_language_operation_candidate",
                {
                    "expression": self.expression.derived_id(),
                    "clause": self.clause.unit_id,
                    "parser_rule_id": self.parser_rule_id,
                    "construction_family": self.construction_family,
                    "source_manifestation_id": self.source_manifestation_id,
                    "action": self.action.value if self.action else None,
                    "targets": [
                        {
                            "work": target.target_work.canonical_id,
                            "address": list(target.address.path),
                            "level": target.level,
                            "subject_key": target.subject_key,
                        }
                        for target in self.target_candidates
                    ],
                    "temporal": self.temporal.effective_date.isoformat() if self.temporal.effective_date else None,
                    "payload": self.payload.payload_id if self.payload else None,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class CHLanguageSurfaceAccount:
    expression: LegalExpressionRef
    clauses: tuple[CHClauseUnit, ...]
    candidates: tuple[CHLanguageOperationCandidate, ...]
    residual_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if any(candidate.expression != self.expression for candidate in self.candidates):
            raise ValueError("surface candidates must belong to the account expression")
        clause_ids = {clause.unit_id for clause in self.clauses}
        if any(candidate.clause.unit_id not in clause_ids for candidate in self.candidates):
            raise ValueError("candidate clause is absent from the account")
        candidate_ids = tuple(candidate.candidate_id for candidate in self.candidates)
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("surface candidate IDs must be unique")

    @property
    def terminal_account(self) -> tuple[CHClauseTerminalRow, ...]:
        """Close every clause to exactly one typed disposition row."""

        rows: list[CHClauseTerminalRow] = []
        for clause in self.clauses:
            matches = tuple(candidate for candidate in self.candidates if candidate.clause.unit_id == clause.unit_id)
            if len(matches) == 1:
                candidate = matches[0]
                rows.append(
                    CHClauseTerminalRow(
                        clause_id=clause.unit_id,
                        candidate_ids=(candidate.candidate_id,),
                        disposition=candidate.disposition,
                        residual_ids=candidate.residual_ids,
                    )
                )
            elif not matches:
                rows.append(
                    CHClauseTerminalRow(
                        clause_id=clause.unit_id,
                        candidate_ids=(),
                        disposition=CHCandidateDisposition.BLOCKED,
                        residual_ids=("ch.surface.candidate_missing",),
                    )
                )
            else:
                rows.append(
                    CHClauseTerminalRow(
                        clause_id=clause.unit_id,
                        candidate_ids=tuple(candidate.candidate_id for candidate in matches),
                        disposition=CHCandidateDisposition.PATHOLOGY,
                        residual_ids=("ch.surface.candidate_ambiguous",),
                    )
                )
        return tuple(rows)

    @property
    def conservation_residual_ids(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                set(self.residual_ids)
                | {residual for row in self.terminal_account for residual in row.residual_ids}
            )
        )

    @property
    def ready_candidates(self) -> tuple[CHLanguageOperationCandidate, ...]:
        return tuple(candidate for candidate in self.candidates if candidate.disposition is CHCandidateDisposition.READY)

    def select_target_label(
        self,
        label: str,
        *,
        address: LegalAddress | None = None,
    ) -> "CHLanguageSurfaceSelection":
        """Create a typed target-scoped view while retaining rejected clauses.

        The parser initially carries the article label as a deliberately local
        ``section:<label>`` candidate.  A source-tree index may later provide
        the exact nested address (chapter/section/etc.).  Supplying that
        address rebinds the candidate at this phase boundary; replay never
        broadens a section-only address on its own.
        """

        if not label.strip():
            raise ValueError("ch.surface.target_selection_label_missing")
        selected_path = address.path if address is not None else (("section", label),)
        if not selected_path or selected_path[-1] != ("section", label):
            raise ValueError("ch.surface.target_selection_address_mismatch")
        selected_clauses: list[CHClauseUnit] = []
        selected_candidates: list[CHLanguageOperationCandidate] = []
        rejected_rows: list[CHClauseTerminalRow] = []
        for clause in self.clauses:
            candidates = tuple(candidate for candidate in self.candidates if candidate.clause.unit_id == clause.unit_id)
            matches = tuple(
                candidate
                for candidate in candidates
                if any(
                    target.address.path == selected_path
                    or (
                        address is not None
                        and target.address.path == (("section", label),)
                    )
                    for target in candidate.target_candidates
                )
            )
            if len(matches) == 1:
                selected_clauses.append(clause)
                candidate = matches[0]
                if address is not None:
                    rebound_targets = tuple(
                        replace(target, address=address)
                        if target.address.path == (("section", label),)
                        else target
                        for target in candidate.target_candidates
                    )
                    candidate = replace(candidate, target_candidates=rebound_targets)
                selected_candidates.append(candidate)
                continue
            terminal = self.terminal_account
            row = next(item for item in terminal if item.clause_id == clause.unit_id)
            rejected_rows.append(
                CHClauseTerminalRow(
                    clause_id=row.clause_id,
                    candidate_ids=row.candidate_ids,
                    disposition=row.disposition,
                    residual_ids=tuple(sorted(set(row.residual_ids) | {"ch.surface.target_scope_rejected"})),
                )
            )
        selected = CHLanguageSurfaceAccount(
            expression=self.expression,
            clauses=tuple(selected_clauses),
            candidates=tuple(selected_candidates),
            residual_ids=tuple(
                sorted(
                    residual
                    for candidate in selected_candidates
                    for residual in candidate.residual_ids
                )
            ),
        )
        return CHLanguageSurfaceSelection(selected, tuple(rejected_rows), len(self.clauses))


@dataclass(frozen=True, slots=True)
class CHLanguageSurfaceSelection:
    """Accepted target-scoped clauses plus every rejected terminal row."""

    selected: CHLanguageSurfaceAccount
    rejected: tuple[CHClauseTerminalRow, ...]
    source_clause_count: int

    @property
    def complete(self) -> bool:
        return len(self.selected.clauses) + len(self.rejected) == self.source_clause_count


__all__ = [
    "CHCandidateDisposition",
    "CHClauseTerminalRow",
    "CHClauseUnit",
    "CHModificationClause",
    "CHLanguageOperationCandidate",
    "CHLanguageSurfaceAccount",
    "CHLanguageSurfaceSelection",
    "CHTargetCandidate",
    "CHTemporalSurface",
]
