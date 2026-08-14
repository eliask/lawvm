"""N-ary DE/FR/IT structural alignment account.

Alignment is an evidence partition.  It does not compare translated prose and
it does not authorize replay.  A clean group requires exact subject alignment;
blocked members and unaligned source units remain in the account.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import ClassVar

from lawvm.core.expression_account import LegalExpressionRef
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.amendment_surface import (
    CHCandidateDisposition,
    CHLanguageOperationCandidate,
    CHLanguageSurfaceAccount,
)
from lawvm.switzerland.sources import CHLanguage, CH_SUPPORTED_LANGUAGES


class CHAlignmentRelation(StrEnum):
    EXACT = "exact"
    SPLIT = "split"
    MERGE = "merge"
    MISSING = "missing"
    COLLISION = "collision"
    AMBIGUOUS = "ambiguous"
    KIND_MISMATCH = "kind_mismatch"
    BLOCKED = "blocked"
    UNCHECKED = "unchecked"


class CHAlignmentMemberStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class CHAlignmentSubject:
    """Typed structural subject used by the n-ary alignment partition.

    The subject deliberately excludes translated prose, DOM order, and source
    ``eId`` values.  It is only a structural grouping key; it never proves
    semantic equivalence or authorizes replay.
    """

    work_id: str
    level: str
    leaf_kind: str
    leaf_label: str

    def __post_init__(self) -> None:
        if any(type(value) is not str or not value.strip() for value in (
            self.work_id,
            self.level,
            self.leaf_kind,
            self.leaf_label,
        )):
            raise ValueError("alignment subject fields are required")

    def to_jsonable(self) -> dict[str, str]:
        return {
            "work_id": self.work_id,
            "level": self.level,
            "leaf_kind": self.leaf_kind,
            "leaf_label": self.leaf_label,
        }


@dataclass(frozen=True, slots=True)
class _CHAlignmentSemanticKey:
    action: StructuralAction | None
    subject: CHAlignmentSubject
    effective_date: date | None


@dataclass(frozen=True, slots=True)
class CHExpressionAlignmentUniverse:
    expression: LegalExpressionRef
    source_unit_ids: tuple[str, ...]
    addresses: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.expression, LegalExpressionRef):
            raise TypeError("alignment universe expression must be LegalExpressionRef")
        if any(type(unit_id) is not str or not unit_id.strip() for unit_id in self.source_unit_ids):
            raise ValueError("alignment universe source units must be non-empty")
        if len(set(self.source_unit_ids)) != len(self.source_unit_ids):
            raise ValueError("alignment universe source units must be unique")
        if len(set(self.addresses)) != len(self.addresses):
            raise ValueError("alignment universe addresses must be unique")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "expression_id": self.expression.derived_id(),
            "language": self.expression.language.value,
            "source_unit_ids": list(self.source_unit_ids),
            "addresses": [list(address.path) for address in self.addresses],
        }


@dataclass(frozen=True, slots=True)
class CHAlignmentPartitionRow:
    language: CHLanguage
    source_unit_id: str
    relation: CHAlignmentRelation
    counterpart_unit_ids: tuple[str, ...] = ()
    proof_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not isinstance(self.language, CHLanguage)
            or type(self.source_unit_id) is not str
            or not self.source_unit_id.strip()
            or not isinstance(self.relation, CHAlignmentRelation)
        ):
            raise ValueError("alignment partition row identity is required")
        if any(type(unit_id) is not str or not unit_id.strip() for unit_id in self.counterpart_unit_ids):
            raise ValueError("counterpart unit IDs must be non-empty")
        if len(set(self.counterpart_unit_ids)) != len(self.counterpart_unit_ids):
            raise ValueError("counterpart unit IDs must be unique")
        if any(type(proof_ref) is not str or not proof_ref.strip() for proof_ref in self.proof_refs):
            raise ValueError("alignment proof refs must be non-empty")
        if len(set(self.proof_refs)) != len(self.proof_refs):
            raise ValueError("alignment proof refs must be unique")
        if self.relation is not CHAlignmentRelation.UNCHECKED and not self.proof_refs:
            raise ValueError("checked alignment rows require proof refs")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "language": self.language.value,
            "source_unit_id": self.source_unit_id,
            "relation": self.relation.value,
            "counterpart_unit_ids": list(self.counterpart_unit_ids),
            "proof_refs": list(self.proof_refs),
        }


@dataclass(frozen=True, slots=True)
class CHExpressionAlignmentMember:
    expression: LegalExpressionRef
    status: CHAlignmentMemberStatus
    candidate_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.expression, LegalExpressionRef):
            raise TypeError("alignment member expression must be LegalExpressionRef")
        if not isinstance(self.status, CHAlignmentMemberStatus):
            raise TypeError("alignment member status must be CHAlignmentMemberStatus")
        if any(type(candidate_id) is not str or not candidate_id.strip() for candidate_id in self.candidate_ids):
            raise ValueError("alignment member candidate IDs must be non-empty")
        if len(set(self.candidate_ids)) != len(self.candidate_ids):
            raise ValueError("alignment member candidate IDs must be unique")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "expression_id": self.expression.derived_id(),
            "language": self.expression.language.value,
            "status": self.status.value,
            "candidate_ids": list(self.candidate_ids),
        }


@dataclass(frozen=True, slots=True)
class CHExpressionAlignment:
    work_id: str
    legal_time_scope: str
    member_universes: tuple[CHExpressionAlignmentUniverse, ...]
    members: tuple[CHExpressionAlignmentMember, ...]
    relation: CHAlignmentRelation
    partition: tuple[CHAlignmentPartitionRow, ...]
    basis: tuple[str, ...]
    proof_refs: tuple[str, ...] = ()
    residual_ids: tuple[str, ...] = ()
    alignment_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.work_id.strip() or not self.legal_time_scope.strip():
            raise ValueError("alignment subject is required")
        if not self.member_universes or not self.members:
            raise ValueError("alignment requires member universes and members")
        languages = tuple(member.expression.language.value for member in self.members)
        if len(languages) != len(set(languages)):
            raise ValueError("one alignment member per expression language")
        universe_languages = tuple(universe.expression.language.value for universe in self.member_universes)
        if set(universe_languages) != set(languages):
            raise ValueError("alignment members and universes must cover the same languages")
        expected = {
            (CHLanguage(universe.expression.language.value), unit_id)
            for universe in self.member_universes
            for unit_id in universe.source_unit_ids
        }
        observed = {(row.language, row.source_unit_id) for row in self.partition}
        if expected != observed:
            missing = expected - observed
            extra = observed - expected
            def sort_key(item: tuple[CHLanguage, str]) -> tuple[str, str]:
                return (item[0].value, item[1])
            raise ValueError(
                f"ch.alignment.universe_partition:{sorted(missing, key=sort_key)}:{sorted(extra, key=sort_key)}"
            )
        if len(observed) != len(self.partition):
            raise ValueError("alignment partition rows must be unique")
        if any(type(proof_ref) is not str or not proof_ref.strip() for proof_ref in self.proof_refs):
            raise ValueError("alignment proof refs must be non-empty")
        if len(set(self.proof_refs)) != len(self.proof_refs):
            raise ValueError("alignment proof refs must be unique")
        if any(type(residual_id) is not str or not residual_id.strip() for residual_id in self.residual_ids):
            raise ValueError("alignment residual IDs must be non-empty")
        if len(set(self.residual_ids)) != len(self.residual_ids):
            raise ValueError("alignment residual IDs must be unique")
        object.__setattr__(
            self,
            "alignment_id",
            leaf_hash(
                "ch_expression_alignment",
                {
                    "work_id": self.work_id,
                    "legal_time_scope": self.legal_time_scope,
                    "relation": self.relation.value,
                    "members": [
                        {
                            "language": member.expression.language.value,
                            "status": member.status.value,
                            "candidate_ids": sorted(member.candidate_ids),
                        }
                        for member in sorted(self.members, key=lambda item: item.expression.language.value)
                    ],
                    "partition": [
                        {
                            "language": row.language.value,
                            "source_unit_id": row.source_unit_id,
                            "relation": row.relation.value,
                            "counterpart_unit_ids": sorted(row.counterpart_unit_ids),
                        }
                        for row in sorted(self.partition, key=lambda item: (item.language.value, item.source_unit_id))
                    ],
                },
            ),
        )

    def to_jsonable(self) -> dict[str, object]:
        """Project the complete alignment account without replay authority."""

        return {
            "schema": "lawvm.ch.expression_alignment.v2",
            "alignment_id": self.alignment_id,
            "work_id": self.work_id,
            "legal_time_scope": self.legal_time_scope,
            "relation": self.relation.value,
            "member_universes": [
                universe.to_jsonable()
                for universe in sorted(
                    self.member_universes,
                    key=lambda item: item.expression.language.value,
                )
            ],
            "members": [
                member.to_jsonable()
                for member in sorted(
                    self.members,
                    key=lambda item: item.expression.language.value,
                )
            ],
            "partition": [
                row.to_jsonable()
                for row in sorted(
                    self.partition,
                    key=lambda item: (item.language.value, item.source_unit_id),
                )
            ],
            "basis": list(self.basis),
            "proof_refs": list(self.proof_refs),
            "residual_ids": list(self.residual_ids),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _member_status(account: CHLanguageSurfaceAccount | None) -> CHAlignmentMemberStatus:
    if account is None:
        return CHAlignmentMemberStatus.MISSING
    if account.conservation_residual_ids:
        return CHAlignmentMemberStatus.BLOCKED
    if len(account.ready_candidates) == 1:
        if len(account.ready_candidates[0].target_candidates) != 1:
            return CHAlignmentMemberStatus.AMBIGUOUS
        return CHAlignmentMemberStatus.PRESENT
    if len(account.ready_candidates) > 1:
        return CHAlignmentMemberStatus.AMBIGUOUS
    return CHAlignmentMemberStatus.BLOCKED


def _target_identity(candidate: CHLanguageOperationCandidate) -> CHAlignmentSubject | None:
    """Return the typed target subject used by n-ary alignment.

    ``subject_key`` is a parser witness and may be useful for tracing, but it
    is not allowed to hide an unresolved target set.  Alignment therefore
    compares the intrinsic work + level + leaf kind/label and requires one
    target candidate before a member can be exact.
    """

    if len(candidate.target_candidates) != 1:
        return None
    target = candidate.target_candidates[0]
    return CHAlignmentSubject(
        work_id=target.target_work.canonical_id,
        level=target.level,
        leaf_kind=target.address.leaf_kind(),
        leaf_label=target.address.leaf_label(),
    )


def _subject_relation(
    subject: CHAlignmentSubject,
    *,
    subject_units_by_language: dict[CHLanguage, dict[CHAlignmentSubject, tuple[str, ...]]],
    required_languages: tuple[CHLanguage, ...],
) -> CHAlignmentRelation:
    """Classify one typed subject without selecting a reference language."""

    counts = tuple(
        len(subject_units_by_language[language].get(subject, ()))
        for language in required_languages
    )
    if any(count == 0 for count in counts):
        return CHAlignmentRelation.MISSING
    expanded_languages = sum(count > 1 for count in counts)
    if expanded_languages > 1:
        return CHAlignmentRelation.AMBIGUOUS
    if expanded_languages == 1:
        return CHAlignmentRelation.SPLIT
    return CHAlignmentRelation.EXACT


def build_alignment(
    accounts: tuple[CHLanguageSurfaceAccount, ...],
    *,
    work_id: str,
    legal_time_scope: str,
    required_languages: tuple[CHLanguage, ...] = CH_SUPPORTED_LANGUAGES,
) -> CHExpressionAlignment:
    """Build a permutation-invariant total alignment account."""

    if not required_languages or len(set(required_languages)) != len(required_languages):
        raise ValueError("alignment required language set must be non-empty and unique")
    by_language: dict[CHLanguage, CHLanguageSurfaceAccount] = {}
    for account in accounts:
        language_value = account.expression.language.value
        language = {candidate.value: candidate for candidate in CHLanguage}.get(language_value)
        if language is None:
            raise ValueError(f"unsupported alignment language: {language_value}")
        if language in by_language:
            raise ValueError(f"duplicate alignment account: {language.value}")
        by_language[language] = account
    members: list[CHExpressionAlignmentMember] = []
    universes: list[CHExpressionAlignmentUniverse] = []
    for language in required_languages:
        account = by_language.get(language)
        if account is None:
            raise ValueError(f"missing expression account: {language.value}")
        members.append(
            CHExpressionAlignmentMember(
                account.expression,
                _member_status(account),
                tuple(candidate.candidate_id for candidate in account.candidates),
            )
        )
        addresses: list[LegalAddress] = []
        for candidate in account.candidates:
            addresses.extend(target.address for target in candidate.target_candidates)
        universes.append(
            CHExpressionAlignmentUniverse(
                account.expression,
                tuple(clause.unit_id for clause in account.clauses),
                tuple(dict.fromkeys(addresses)),
            )
        )

    # Build a structural subject partition independently for every language.
    # Candidate multiplicity and unresolved target sets stay visible rather
    # than being forced into a pairwise or majority-vote match.
    clause_candidates_by_language: dict[
        CHLanguage,
        dict[str, tuple[CHLanguageOperationCandidate, ...]],
    ] = {}
    subject_units_by_language: dict[
        CHLanguage,
        dict[CHAlignmentSubject, tuple[str, ...]],
    ] = {}
    subject_candidates_by_language: dict[
        CHLanguage,
        dict[CHAlignmentSubject, tuple[str, ...]],
    ] = {}
    unit_subject_by_language: dict[
        CHLanguage,
        dict[str, CHAlignmentSubject | None],
    ] = {}
    for language in required_languages:
        account = by_language[language]
        clause_candidates = {
            clause.unit_id: tuple(
                candidate
                for candidate in account.candidates
                if candidate.clause.unit_id == clause.unit_id
            )
            for clause in account.clauses
        }
        clause_candidates_by_language[language] = clause_candidates
        units_by_subject: dict[CHAlignmentSubject, set[str]] = {}
        candidates_by_subject: dict[CHAlignmentSubject, set[str]] = {}
        unit_subjects: dict[str, CHAlignmentSubject | None] = {}
        for clause in account.clauses:
            candidates = clause_candidates[clause.unit_id]
            if len(candidates) != 1:
                unit_subjects[clause.unit_id] = None
                continue
            subject = _target_identity(candidates[0])
            unit_subjects[clause.unit_id] = subject
            if subject is None:
                continue
            units_by_subject.setdefault(subject, set()).add(clause.unit_id)
            candidates_by_subject.setdefault(subject, set()).add(candidates[0].candidate_id)
        subject_units_by_language[language] = {
            subject: tuple(sorted(unit_ids))
            for subject, unit_ids in units_by_subject.items()
        }
        subject_candidates_by_language[language] = {
            subject: tuple(sorted(candidate_ids))
            for subject, candidate_ids in candidates_by_subject.items()
        }
        unit_subject_by_language[language] = unit_subjects

    all_subjects = {
        subject
        for language in required_languages
        for subject in subject_units_by_language[language]
    }
    subject_relations = {
        subject: _subject_relation(
            subject,
            subject_units_by_language=subject_units_by_language,
            required_languages=required_languages,
        )
        for subject in all_subjects
    }

    ready_by_language: dict[CHLanguage, CHLanguageOperationCandidate | None] = {}
    semantic_keys: set[_CHAlignmentSemanticKey] = set()
    for language in required_languages:
        account = by_language[language]
        ready_candidates = account.ready_candidates
        candidate = ready_candidates[0] if len(ready_candidates) == 1 else None
        ready_by_language[language] = candidate
        if candidate is None:
            continue
        subject = _target_identity(candidate)
        if subject is None:
            continue
        semantic_keys.add(
            _CHAlignmentSemanticKey(
                action=candidate.action,
                subject=subject,
                effective_date=candidate.temporal.effective_date,
            )
        )
    semantic_exact = (
        len(semantic_keys) == 1
        and all(ready_by_language[language] is not None for language in required_languages)
    )

    partition: list[CHAlignmentPartitionRow] = []
    partition_relations: list[CHAlignmentRelation] = []
    for language in required_languages:
        account = by_language[language]
        clause_candidates = clause_candidates_by_language[language]
        unit_subjects = unit_subject_by_language[language]
        for clause in account.clauses:
            matching_candidates = clause_candidates[clause.unit_id]
            if not matching_candidates:
                row = CHAlignmentPartitionRow(
                    language,
                    clause.unit_id,
                    CHAlignmentRelation.UNCHECKED,
                )
                partition.append(row)
                partition_relations.append(row.relation)
                continue
            proof_refs = tuple(sorted(candidate.candidate_id for candidate in matching_candidates))
            if len(matching_candidates) != 1:
                row = CHAlignmentPartitionRow(
                    language,
                    clause.unit_id,
                    CHAlignmentRelation.AMBIGUOUS,
                    proof_refs=proof_refs,
                )
                partition.append(row)
                partition_relations.append(row.relation)
                continue

            candidate = matching_candidates[0]
            subject = unit_subjects[clause.unit_id]
            if subject is None:
                row = CHAlignmentPartitionRow(
                    language,
                    clause.unit_id,
                    CHAlignmentRelation.AMBIGUOUS,
                    proof_refs=proof_refs,
                )
                partition.append(row)
                partition_relations.append(row.relation)
                continue

            counterpart_unit_ids = tuple(
                sorted(
                    unit_id
                    for counterpart_language in required_languages
                    if counterpart_language is not language
                    for unit_id in subject_units_by_language[counterpart_language].get(subject, ())
                )
            )
            counterpart_proof_refs = tuple(
                candidate_id
                for counterpart_language in required_languages
                if counterpart_language is not language
                for candidate_id in subject_candidates_by_language[counterpart_language].get(subject, ())
            )
            proof_refs = tuple(sorted(set(proof_refs) | set(counterpart_proof_refs)))
            structural_relation = subject_relations[subject]
            if candidate.disposition is not CHCandidateDisposition.READY or account.conservation_residual_ids:
                row_relation = CHAlignmentRelation.BLOCKED
            elif structural_relation is CHAlignmentRelation.EXACT:
                row_relation = CHAlignmentRelation.EXACT if semantic_exact else CHAlignmentRelation.BLOCKED
            elif structural_relation is CHAlignmentRelation.SPLIT:
                local_count = len(subject_units_by_language[language].get(subject, ()))
                row_relation = (
                    CHAlignmentRelation.SPLIT
                    if local_count > 1
                    else CHAlignmentRelation.MERGE
                )
            else:
                row_relation = structural_relation
            row = CHAlignmentPartitionRow(
                language,
                clause.unit_id,
                row_relation,
                counterpart_unit_ids=counterpart_unit_ids,
                proof_refs=proof_refs,
            )
            partition.append(row)
            partition_relations.append(row.relation)

    if not all_subjects:
        relation = CHAlignmentRelation.UNCHECKED
    elif CHAlignmentRelation.AMBIGUOUS in partition_relations:
        relation = CHAlignmentRelation.AMBIGUOUS
    elif CHAlignmentRelation.MISSING in subject_relations.values():
        relation = CHAlignmentRelation.MISSING
    elif CHAlignmentRelation.AMBIGUOUS in subject_relations.values():
        relation = CHAlignmentRelation.AMBIGUOUS
    elif CHAlignmentRelation.SPLIT in subject_relations.values():
        relation = CHAlignmentRelation.SPLIT
    elif semantic_exact and all(
        subject_relation is CHAlignmentRelation.EXACT
        for subject_relation in subject_relations.values()
    ) and partition_relations and all(
        partition_relation is CHAlignmentRelation.EXACT
        for partition_relation in partition_relations
    ):
        relation = CHAlignmentRelation.EXACT
    elif CHAlignmentRelation.BLOCKED in partition_relations:
        relation = CHAlignmentRelation.BLOCKED
    elif CHAlignmentRelation.UNCHECKED in partition_relations:
        relation = CHAlignmentRelation.UNCHECKED
    else:
        relation = CHAlignmentRelation.BLOCKED

    return CHExpressionAlignment(
        work_id=work_id,
        legal_time_scope=legal_time_scope,
        member_universes=tuple(universes),
        members=tuple(members),
        relation=relation,
        partition=tuple(partition),
        basis=(
            "graph_expression_identity",
            "typed_target_and_time",
            "language_local_parser",
            "typed_subject_grouping",
            "nary_partition",
        ),
        proof_refs=tuple(sorted({proof_ref for row in partition for proof_ref in row.proof_refs})),
        residual_ids=tuple(
            sorted(
                residual
                for account in by_language.values()
                for residual in account.conservation_residual_ids
            )
        ),
    )


__all__ = [
    "CHAlignmentMemberStatus",
    "CHAlignmentPartitionRow",
    "CHAlignmentRelation",
    "CHAlignmentSubject",
    "CHExpressionAlignment",
    "CHExpressionAlignmentMember",
    "CHExpressionAlignmentUniverse",
    "build_alignment",
]
