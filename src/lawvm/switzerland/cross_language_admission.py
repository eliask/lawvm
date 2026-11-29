"""Cross-expression admission for the Swiss three-language vertical slice."""

from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import ClassVar

from lawvm.core.expression_account import (
    CanonicalEffectOccurrenceCore,
    EffectDerivationBasis,
    ExpressionEffectRealization,
    LegalExpressionRef,
    LegalWorkRef,
    ResolvedEffectTime,
    TemporalDerivation,
)
from lawvm.core.expression_policy import ExpressionRequirementResult, RequirementStatus
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.alignment import CHAlignmentRelation, CHExpressionAlignment
from lawvm.switzerland.amendment_surface import (
    CHCandidateDisposition,
    CHLanguageOperationCandidate,
    CHLanguageSurfaceAccount,
    CHTargetCandidate,
)
from lawvm.switzerland.identity import adapt_work_ref
from lawvm.switzerland.parsers import REPEAL_GRAMMARS
from lawvm.switzerland.parsers._common import modification_clause, read_repeal_frame
from lawvm.switzerland.payload_surface import payload_from_modification, payload_from_partial_article_repeal
from lawvm.switzerland.required_expression_profile import CHExpressionRole, CHSourceCellStatus
from lawvm.switzerland.source_dossier import CHSourceDossier
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnit, CHSourceUnitKind
from lawvm.switzerland.source_units import CHSourceUnitIndex
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHImpactWitness,
    CHLanguage,
    CH_SUPPORTED_LANGUAGES,
    FEDLEX_BASE_URI,
    FEDLEX_LEGICONSO_INFORMATION_SOURCE,
)

class CHAdmissionDisposition(StrEnum):
    ADMITTED = "admitted"
    BLOCKED_SOURCE_INCOMPLETE = "blocked_source_incomplete"
    BLOCKED_REQUIRED_EXPRESSION = "blocked_required_expression"
    BLOCKED_OCCURRENCE_ASSOCIATION = "blocked_occurrence_association"
    BLOCKED_ACTION_DIVERGENCE = "blocked_action_divergence"
    BLOCKED_TARGET_DIVERGENCE = "blocked_target_divergence"
    BLOCKED_TIME_DIVERGENCE = "blocked_time_divergence"
    BLOCKED_PAYLOAD_SHAPE_DIVERGENCE = "blocked_payload_shape_divergence"
    BLOCKED_ALIGNMENT_AMBIGUOUS = "blocked_alignment_ambiguous"
    BLOCKED_PARSER_RESIDUAL = "blocked_parser_residual"
    MANUAL_FRONTIER = "manual_frontier"
    UNSUPPORTED_FAMILY = "unsupported_family"


@dataclass(frozen=True, slots=True)
class CHOccurrenceSourceBinding:
    """Exact source-occurrence evidence attached to one admitted occurrence.

    This is a phase-local association record, not a replay permit.  The rows
    retain the OC manifestation and modification-unit witnesses that prove the
    three surface candidates came from one affecting work/impact.
    """

    transition_id: str
    impact_id: str
    impact_uri: str
    affecting_work_uri: str
    target_work_uri: str
    applicability_date: date
    manifestation_refs: tuple[tuple[str, str], ...]
    artifact_refs: tuple[tuple[str, str], ...]
    source_event_refs: tuple[tuple[str, str], ...]
    policy_refs: tuple[tuple[str, str], ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "transition_id",
            "impact_id",
            "impact_uri",
            "affecting_work_uri",
            "target_work_uri",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"source binding {name} is required")
        if type(self.applicability_date) is not date:
            raise TypeError("source binding applicability_date must be date")
        subject_sets: list[set[str]] = []
        for name, rows in (
            ("manifestation_refs", self.manifestation_refs),
            ("artifact_refs", self.artifact_refs),
            ("source_event_refs", self.source_event_refs),
            ("policy_refs", self.policy_refs),
        ):
            if not rows or any(
                type(subject) is not str
                or not subject.strip()
                or type(witness) is not str
                or not witness.strip()
                for subject, witness in rows
            ):
                raise ValueError(f"source binding {name} must contain non-empty pairs")
            subjects = tuple(subject for subject, _witness in rows)
            if len(subjects) != len(set(subjects)):
                raise ValueError(f"source binding {name} subjects must be unique")
            subject_sets.append(set(subjects))
        if subject_sets and any(subjects != subject_sets[0] for subjects in subject_sets[1:]):
            raise ValueError("source binding witness rows must cover one expression subject set")

    def to_jsonable(self) -> dict[str, object]:
        """Project source evidence without turning it into replay authority."""

        return {
            "schema": "lawvm.ch.occurrence_source_binding.v1",
            "transition_id": self.transition_id,
            "impact_id": self.impact_id,
            "impact_uri": self.impact_uri,
            "affecting_work_uri": self.affecting_work_uri,
            "target_work_uri": self.target_work_uri,
            "applicability_date": self.applicability_date.isoformat(),
            "manifestation_refs": [list(row) for row in self.manifestation_refs],
            "artifact_refs": [list(row) for row in self.artifact_refs],
            "source_event_refs": [list(row) for row in self.source_event_refs],
            "policy_refs": [list(row) for row in self.policy_refs],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHSourceBoundAdmissionRequest:
    """Inputs for the exact dossier-to-admission phase boundary."""

    dossier: CHSourceDossier
    accounts: tuple[CHLanguageSurfaceAccount, ...]
    alignment: CHExpressionAlignment
    impact_id: str
    policy_results: tuple[ExpressionRequirementResult, ...]
    required_languages: tuple[CHLanguage, ...] = CH_SUPPORTED_LANGUAGES

    def __post_init__(self) -> None:
        if not isinstance(self.dossier, CHSourceDossier):
            raise TypeError("source-bound admission requires CHSourceDossier")
        if type(self.accounts) is not tuple or not self.accounts:
            raise ValueError("source-bound admission requires expression accounts")
        if not all(isinstance(account, CHLanguageSurfaceAccount) for account in self.accounts):
            raise TypeError("source-bound admission accounts must be typed")
        if not isinstance(self.alignment, CHExpressionAlignment):
            raise TypeError("source-bound admission requires CHExpressionAlignment")
        if type(self.impact_id) is not str or not self.impact_id.strip():
            raise ValueError("source-bound admission impact identity is required")
        if type(self.policy_results) is not tuple or not all(
            isinstance(result, ExpressionRequirementResult) for result in self.policy_results
        ):
            raise TypeError("source-bound admission policy results must be typed")
        if (
            not self.required_languages
            or len(set(self.required_languages)) != len(self.required_languages)
            or any(language not in CH_SUPPORTED_LANGUAGES for language in self.required_languages)
        ):
            raise ValueError("source-bound admission required language set is malformed")


@dataclass(frozen=True, slots=True)
class CHAdmittedEffectOccurrence:
    """Phase-local result, rebound at apply; not a serialized permit."""

    occurrence_id: str
    core: CanonicalEffectOccurrenceCore
    action: StructuralAction
    target_work: LegalWorkRef
    target_address: LegalAddress
    effect_date: date
    required_expressions: tuple[LegalExpressionRef, ...]
    alignment_id: str
    realizations: tuple[ExpressionEffectRealization, ...]
    target_addresses: tuple[tuple[str, LegalAddress], ...] = ()
    source_binding: CHOccurrenceSourceBinding | None = None

    def __post_init__(self) -> None:
        if not self.occurrence_id.strip() or not isinstance(self.core, CanonicalEffectOccurrenceCore):
            raise ValueError("admitted occurrence identity/core is required")
        if self.action not in {
            StructuralAction.REPLACE,
            StructuralAction.REPEAL,
            StructuralAction.INSERT,
        }:
            raise ValueError(
                "the Swiss whole-node profile admits only insertion, replacement, or repeal"
            )
        if not isinstance(self.target_work, LegalWorkRef) or not isinstance(self.target_address, LegalAddress):
            raise TypeError("admitted target must be typed")
        if not self.alignment_id.strip() or not self.required_expressions:
            raise ValueError("admitted occurrence requires expression/alignment subjects")
        if len(self.realizations) != len(self.required_expressions):
            raise ValueError("one realization is required per admitted expression")
        expression_ids = {expression.derived_id() for expression in self.required_expressions}
        realization_ids = {realization.expression.derived_id() for realization in self.realizations}
        if expression_ids != realization_ids:
            raise ValueError("realizations do not cover required expressions exactly")
        if self.target_addresses:
            target_expression_ids = tuple(expression_id for expression_id, _address in self.target_addresses)
            if len(set(target_expression_ids)) != len(target_expression_ids):
                raise ValueError("target addresses must have one row per expression")
            if set(target_expression_ids) != expression_ids:
                raise ValueError("target addresses must cover required expressions exactly")
            if any(not isinstance(address, LegalAddress) for _expression_id, address in self.target_addresses):
                raise TypeError("target address rows must carry LegalAddress values")
        if self.core.effect_core_id != self.occurrence_id:
            raise ValueError("core and admitted occurrence IDs must agree")
        if self.source_binding is not None and not isinstance(self.source_binding, CHOccurrenceSourceBinding):
            raise TypeError("source_binding must be CHOccurrenceSourceBinding")

    def target_address_for(self, expression_id: str) -> LegalAddress:
        """Return the language-local address proven at admission time."""

        if self.target_addresses:
            matches = tuple(
                address
                for candidate_expression_id, address in self.target_addresses
                if candidate_expression_id == expression_id
            )
            if len(matches) != 1:
                raise ValueError(f"ch.admission.target_address_missing:{expression_id}")
            return matches[0]
        return self.target_address

    @property
    def replay_authorized(self) -> bool:
        # The value is intentionally non-portable: callers must still perform
        # exact-state admission at the apply seam for each expression.
        return False


@dataclass(frozen=True, slots=True)
class CHCrossLanguageOperationAdmission:
    accounts: tuple[CHLanguageSurfaceAccount, ...]
    alignment: CHExpressionAlignment
    disposition: CHAdmissionDisposition
    blocking_reasons: tuple[str, ...]
    occurrence: CHAdmittedEffectOccurrence | None = None
    admission_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, CHAdmissionDisposition):
            raise TypeError("disposition must be CHAdmissionDisposition")
        if self.disposition is CHAdmissionDisposition.ADMITTED and self.occurrence is None:
            raise ValueError("admitted result requires an occurrence")
        if self.disposition is not CHAdmissionDisposition.ADMITTED and self.occurrence is not None:
            raise ValueError("blocked result cannot carry an admitted occurrence")
        if any(type(reason) is not str or not reason.strip() for reason in self.blocking_reasons):
            raise ValueError("admission blocking reasons must be non-empty strings")
        if self.disposition is CHAdmissionDisposition.ADMITTED and self.blocking_reasons:
            raise ValueError("admitted result cannot carry blocking reasons")
        if self.disposition is not CHAdmissionDisposition.ADMITTED and not self.blocking_reasons:
            raise ValueError("blocked result must retain at least one blocking reason")
        object.__setattr__(
            self,
            "admission_id",
            leaf_hash(
                "ch_cross_language_admission",
                {
                    "alignment_id": self.alignment.alignment_id,
                    "disposition": self.disposition.value,
                    "blocking_reasons": list(self.blocking_reasons),
                    "occurrence_id": self.occurrence.occurrence_id if self.occurrence else None,
                },
            ),
        )


def _ready(accounts: tuple[CHLanguageSurfaceAccount, ...]) -> tuple[CHLanguageOperationCandidate, ...]:
    candidates: list[CHLanguageOperationCandidate] = []
    for account in accounts:
        if account.conservation_residual_ids or len(account.ready_candidates) != 1:
            return ()
        candidates.append(account.ready_candidates[0])
    return tuple(candidates)


def _single_target(candidate: CHLanguageOperationCandidate) -> CHTargetCandidate | None:
    """Return a target only when the parser proved a singleton target set."""

    if len(candidate.target_candidates) != 1:
        return None
    return candidate.target_candidates[0]


def _required_target(candidate: CHLanguageOperationCandidate) -> CHTargetCandidate:
    target = _single_target(candidate)
    if target is None:
        raise AssertionError("admitted candidate must carry exactly one target")
    return target


def _target_identity(candidate: CHLanguageOperationCandidate) -> tuple[str, str, str, str] | None:
    target = _single_target(candidate)
    if target is None:
        return None
    return (
        target.target_work.canonical_id,
        target.level,
        target.address.leaf_kind(),
        target.address.leaf_label(),
    )


def _policy_cell_ref(result: ExpressionRequirementResult) -> str:
    return leaf_hash(
        "ch_expression_policy_cell",
        {
            "work_id": result.work_id,
            "expression_role": result.expression_role,
            "language": result.language.value,
            "requirement_status": result.requirement_status,
            "matched_rule_ids": sorted(result.matched_rule_ids),
            "source_presence_status": result.source_presence_status,
            "evidence_refs": sorted(result.evidence_refs),
        },
    )


def _bound_repeal_source_matches(
    candidate: CHLanguageOperationCandidate,
    dossier: CHSourceDossier,
    document: CHSourceDocument,
    event: CHSourceUnit,
    impact: CHImpactWitness,
) -> bool:
    """Recheck an asserted repeal or a physical repeal marker against its original."""
    claims_repeal = candidate.action is StructuralAction.REPEAL or candidate.parser_rule_id.endswith(
        ".partial_article_repeal.v1"
    )
    grammar = REPEAL_GRAMMARS.get(document.language)
    if grammar is None or event.local_name != "mod":
        return not claims_repeal
    row = modification_clause(document, event)
    if row.quoted_structure_unit_id is None:
        return not claims_repeal
    before_artifacts = tuple(
        artifact for group in dossier.transition.before_expressions for artifact in group.artifacts
        if group.language is document.language and artifact.language is document.language
        and artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML
    )
    before_documents = (
        dossier.documents_for_artifact(before_artifacts[0]) if len(before_artifacts) == 1 else ()
    )
    before = before_documents[0] if len(before_documents) == 1 else None
    work = adapt_work_ref(impact.target_work_uri)
    frame = read_repeal_frame(document, row, target_work=work, before=before, grammar=grammar)
    if frame is None:
        return not claims_repeal
    label = impact.target_subdivision_label
    target = _single_target(candidate)
    level = frame.governing_level
    if (
        before is None or label is None or label not in frame.articles
        or impact.target_subdivision_type != f"{FEDLEX_BASE_URI}vocabulary/subdivision-type/art"
        or level is None or not level.raw_eid
        or impact.source_node_uri != f"{impact.source_work_uri}/{level.raw_eid}"
        or sum(unit.raw_eid == level.raw_eid for unit in document.units) != 1
        or target is None or target.target_work != work
        or candidate.clause != row.clause or candidate.temporal.effective_date != impact.impact_date
        or candidate.payload is None
    ):
        return False
    address = CHSourceUnitIndex.build(before).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION, label=label,
    ).address
    action = StructuralAction.REPLACE if frame.paragraphs else StructuralAction.REPEAL
    if address is None or target.address != address or candidate.action is not action:
        return False
    try:
        payload = (
            payload_from_partial_article_repeal(document, before, frame)
            if frame.paragraphs else payload_from_modification(document, event.unit_id, label=label)
        )
        return candidate.payload == payload and candidate.payload.ir_node() == payload.ir_node()
    except (KeyError, ValueError):
        return False


def _source_binding_check(
    request: CHSourceBoundAdmissionRequest,
) -> tuple[CHOccurrenceSourceBinding | None, tuple[str, ...]]:
    """Check exact subject links without selecting a fallback candidate."""

    dossier = request.dossier
    bundle = dossier.transition
    reasons: list[str] = []
    if not dossier.source_complete or not dossier.profile_complete:
        reasons.append("ch.admission.occurrence.source_dossier_incomplete")

    impact_matches = tuple(item for item in bundle.impact_witnesses if item.impact_id == request.impact_id)
    impact = impact_matches[0] if len(impact_matches) == 1 else None
    if not impact_matches:
        reasons.append("ch.admission.occurrence.impact_missing")
    elif len(impact_matches) > 1:
        reasons.append("ch.admission.occurrence.impact_ambiguous")

    if impact is not None:
        affecting_work = adapt_work_ref(impact.source_work_uri)
        target_work = adapt_work_ref(impact.target_work_uri)
        if impact.historical_impact is not False:
            reasons.append("ch.admission.occurrence.historical_flag_unresolved")
        if impact.information_source_uri is None:
            reasons.append("ch.admission.occurrence.information_source_missing")
        elif impact.information_source_uri != FEDLEX_LEGICONSO_INFORMATION_SOURCE:
            reasons.append("ch.admission.occurrence.information_source_not_legiconso")
        if impact.impact_type_uri is None or impact.impact_type_label is None:
            reasons.append("ch.admission.occurrence.impact_type_unresolved")
        if impact.target_subdivision_type is None or impact.target_subdivision_label is None:
            reasons.append("ch.admission.occurrence.target_subdivision_unresolved")
        if impact.impact_date != bundle.key.applicability_date:
            reasons.append("ch.admission.occurrence.impact_date_mismatch")
        if impact.target_work_uri != bundle.key.target_consolidation_abstract_uri:
            reasons.append("ch.admission.occurrence.impact_target_mismatch")
        resolved_consolidation = impact.resolved_consolidation_uri or impact.consolidated_by_uri
        if resolved_consolidation != bundle.key.resulting_consolidation_uri:
            reasons.append("ch.admission.occurrence.impact_result_mismatch")
        if request.alignment.work_id != target_work.canonical_id:
            reasons.append("ch.admission.occurrence.alignment_target_mismatch")
        if request.alignment.legal_time_scope != impact.impact_date.isoformat():
            reasons.append("ch.admission.occurrence.alignment_time_mismatch")
    else:
        affecting_work = None
        target_work = None

    account_by_language: dict[CHLanguage, CHLanguageSurfaceAccount] = {}
    language_by_value = {language.value: language for language in CHLanguage}
    for account in request.accounts:
        language = language_by_value.get(account.expression.language.value)
        if language is None or language in account_by_language:
            reasons.append("ch.admission.occurrence.account_language_ambiguous")
            continue
        account_by_language[language] = account
        if affecting_work is not None and account.expression.work.canonical_id != affecting_work.canonical_id:
            reasons.append(f"ch.admission.occurrence.source_work_mismatch:{language.value}")

    required_languages = request.required_languages
    if set(account_by_language) != set(required_languages):
        reasons.append("ch.admission.occurrence.required_language_set_mismatch")

    # The alignment must be the one built from these exact account roots, not a
    # caller-supplied alignment that happens to have the same target/date.
    expected_members = {
        account.expression.derived_id(): tuple(candidate.candidate_id for candidate in account.candidates)
        for account in request.accounts
    }
    observed_members = {
        member.expression.derived_id(): tuple(member.candidate_ids)
        for member in request.alignment.members
    }
    if observed_members != expected_members:
        reasons.append("ch.admission.occurrence.alignment_account_mismatch")
    expected_universes = {
        account.expression.derived_id(): tuple(clause.unit_id for clause in account.clauses)
        for account in request.accounts
    }
    observed_universes = {
        universe.expression.derived_id(): tuple(universe.source_unit_ids)
        for universe in request.alignment.member_universes
    }
    if observed_universes != expected_universes:
        reasons.append("ch.admission.occurrence.alignment_universe_mismatch")
    if request.alignment.partition and any(
        row.relation is not CHAlignmentRelation.EXACT for row in request.alignment.partition
    ):
        reasons.append("ch.admission.occurrence.alignment_partition_incomplete")

    policy_by_key: dict[tuple[str, str, str], ExpressionRequirementResult] = {}
    expected_policy_keys: set[tuple[str, str, str]] = set()
    for language in required_languages:
        account = account_by_language.get(language)
        if account is None:
            continue
        expected_policy_keys.add(
            (
                account.expression.work.canonical_id,
                CHExpressionRole.AUTHENTIC_ENACTED_TEXT.value,
                language.value,
            )
        )
    for result in request.policy_results:
        key = (result.work_id, result.expression_role, result.language.value)
        if key in policy_by_key:
            reasons.append("ch.admission.occurrence.policy_cell_ambiguous")
        policy_by_key[key] = result
    if set(policy_by_key) != expected_policy_keys:
        reasons.append("ch.admission.occurrence.policy_subject_mismatch")
    for key in expected_policy_keys:
        result = policy_by_key.get(key)
        if result is not None and result.requirement_status != RequirementStatus.REQUIRED.value:
            reasons.append(f"ch.admission.occurrence.policy_not_required:{key[2]}")

    # The source profile is an independent cell account.  Only the three OC
    # authentic XML cells are required for this first source-bound family.
    for language in required_languages:
        cells = tuple(
            cell
            for cell in dossier.cells
            if cell.language is language and cell.role is CHExpressionRole.AUTHENTIC_ENACTED_TEXT
        )
        if len(cells) != 1 or cells[0].status is not CHSourceCellStatus.PRESENT:
            reasons.append(f"ch.admission.occurrence.source_cell_not_present:{language.value}")

    manifestation_refs: list[tuple[str, str]] = []
    artifact_refs: list[tuple[str, str]] = []
    source_event_refs: list[tuple[str, str]] = []
    if impact is not None:
        affecting_xml_by_language = {
            language: tuple(
                artifact
                for artifact in bundle.affecting_publications
                if artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_XML
            )
            for language in required_languages
        }
        for language in required_languages:
            account = account_by_language.get(language)
            if account is None or len(account.ready_candidates) != 1:
                continue
            candidate = account.ready_candidates[0]
            expected_artifacts = affecting_xml_by_language[language]
            if len(expected_artifacts) != 1:
                reasons.append(f"ch.admission.occurrence.manifestation_ambiguous:{language.value}")
                continue
            expected_artifact = expected_artifacts[0]
            if candidate.source_manifestation_id != expected_artifact.manifestation_uri:
                reasons.append(f"ch.admission.occurrence.manifestation_mismatch:{language.value}")
                continue
            documents = dossier.documents_for_artifact(expected_artifact)
            if len(documents) != 1:
                reasons.append(f"ch.admission.occurrence.source_document_ambiguous:{language.value}")
                continue
            document = documents[0]
            event_id = candidate.clause.source_event_id
            if event_id is None:
                reasons.append(f"ch.admission.occurrence.source_event_missing:{language.value}")
                continue
            event_units = tuple(unit for unit in document.units if unit.unit_id == event_id)
            if len(event_units) != 1 or event_units[0].span is None:
                reasons.append(f"ch.admission.occurrence.source_event_unresolved:{language.value}")
                continue
            event = event_units[0]
            event_span = event.span
            if event_span is None:
                raise AssertionError("source event span disappeared after cardinality check")
            expected_span = f"{event_span.start}:{event_span.end}"
            if candidate.clause.source_span != expected_span:
                reasons.append(f"ch.admission.occurrence.source_span_mismatch:{language.value}")
                continue
            if candidate.payload is None or candidate.payload.owner_unit_id not in {
                unit.unit_id for unit in document.units
            }:
                reasons.append(f"ch.admission.occurrence.payload_source_mismatch:{language.value}")
                continue
            if not _bound_repeal_source_matches(candidate, dossier, document, event, impact):
                reasons.append(f"ch.admission.occurrence.repeal_source_unproved:{language.value}")
                continue
            manifestation_refs.append((candidate.expression.derived_id(), candidate.source_manifestation_id))
            artifact_refs.append((candidate.expression.derived_id(), expected_artifact.artifact_id))
            source_event_refs.append((candidate.expression.derived_id(), event_id))

    if len(manifestation_refs) != len(required_languages):
        reasons.append("ch.admission.occurrence.manifestation_coverage_incomplete")
    if len(artifact_refs) != len(required_languages):
        reasons.append("ch.admission.occurrence.artifact_coverage_incomplete")
    if len(source_event_refs) != len(required_languages):
        reasons.append("ch.admission.occurrence.source_event_coverage_incomplete")

    if reasons or impact is None or affecting_work is None or target_work is None:
        return None, tuple(sorted(set(reasons)))
    policy_refs = tuple(
        (
            account_by_language[CHLanguage(key[2])].expression.derived_id(),
            _policy_cell_ref(policy_by_key[key]),
        )
        for key in sorted(expected_policy_keys)
    )
    binding = CHOccurrenceSourceBinding(
        transition_id=bundle.key.transition_id,
        impact_id=impact.impact_id,
        impact_uri=impact.impact_uri,
        affecting_work_uri=impact.source_work_uri,
        target_work_uri=impact.target_work_uri,
        applicability_date=impact.impact_date,
        manifestation_refs=tuple(sorted(manifestation_refs)),
        artifact_refs=tuple(sorted(artifact_refs)),
        source_event_refs=tuple(sorted(source_event_refs)),
        policy_refs=policy_refs,
    )
    return binding, ()


def admit_cross_language(
    accounts: tuple[CHLanguageSurfaceAccount, ...],
    alignment: CHExpressionAlignment,
) -> CHCrossLanguageOperationAdmission:
    """Admit one exact subject only when all required language lanes agree."""

    reasons: list[str] = []
    candidates = _ready(accounts)
    if alignment.relation is not CHAlignmentRelation.EXACT:
        reasons.append(f"ch.admission.alignment:{alignment.relation.value}")
    if not candidates:
        reasons.append("ch.admission.required_expression_not_ready")
    if any(candidate.disposition is not CHCandidateDisposition.READY for account in accounts for candidate in account.candidates):
        reasons.append("ch.admission.parser_residual")
    if candidates:
        actions = {candidate.action for candidate in candidates}
        target_identities = tuple(_target_identity(candidate) for candidate in candidates)
        if any(identity is None for identity in target_identities):
            reasons.append("ch.admission.target_ambiguous")
        subjects = {identity for identity in target_identities if identity is not None}
        times = {candidate.temporal.effective_date for candidate in candidates}
        shapes = {candidate.payload.shape if candidate.payload else None for candidate in candidates}
        if actions not in (
            {StructuralAction.INSERT},
            {StructuralAction.REPLACE},
            {StructuralAction.REPEAL},
        ):
            reasons.append("ch.admission.action_divergence")
        if len(subjects) != 1 or any(identity is None for identity in target_identities):
            reasons.append("ch.admission.target_divergence")
        if len(times) != 1 or None in times:
            reasons.append("ch.admission.time_divergence")
        if len(shapes) != 1 or None in shapes:
            reasons.append("ch.admission.payload_shape_divergence")
    if reasons:
        if any("alignment" in reason for reason in reasons):
            disposition = CHAdmissionDisposition.BLOCKED_ALIGNMENT_AMBIGUOUS
        elif any("action" in reason for reason in reasons):
            disposition = CHAdmissionDisposition.BLOCKED_ACTION_DIVERGENCE
        elif any("target" in reason for reason in reasons):
            disposition = CHAdmissionDisposition.BLOCKED_TARGET_DIVERGENCE
        elif any("time" in reason for reason in reasons):
            disposition = CHAdmissionDisposition.BLOCKED_TIME_DIVERGENCE
        elif any("payload" in reason for reason in reasons):
            disposition = CHAdmissionDisposition.BLOCKED_PAYLOAD_SHAPE_DIVERGENCE
        else:
            disposition = CHAdmissionDisposition.BLOCKED_REQUIRED_EXPRESSION
        return CHCrossLanguageOperationAdmission(accounts, alignment, disposition, tuple(sorted(set(reasons))))

    first = candidates[0]
    if first.action is None:
        raise AssertionError("ready candidate action invariant was not enforced")
    target = _required_target(first)
    effect_date = first.temporal.effective_date
    if effect_date is None or first.payload is None:
        raise AssertionError("ready candidate invariant was not enforced")
    occurrence_id = leaf_hash(
        "ch_effect_occurrence",
        {
            "affecting_work": first.expression.work.canonical_id,
            "target_work": target.target_work.canonical_id,
            "subject_key": target.subject_key,
            "addresses": [
                {
                    "expression": candidate.expression.derived_id(),
                    "address": list(_required_target(candidate).address.path),
                }
                for candidate in sorted(candidates, key=lambda item: item.expression.derived_id())
            ],
            "effect_date": effect_date.isoformat(),
            "candidate_ids": sorted(candidate.candidate_id for candidate in candidates),
        },
    )
    core = CanonicalEffectOccurrenceCore(
        effect_core_id=occurrence_id,
        affecting_work=first.expression.work,
        effect_time=ResolvedEffectTime(effect_date=effect_date),
    )
    realization_rows: list[ExpressionEffectRealization] = []
    for candidate in sorted(candidates, key=lambda item: item.expression.language.value):
        payload = candidate.payload
        if payload is None:
            raise AssertionError("ready candidate invariant was not enforced")
        realization_rows.append(
            ExpressionEffectRealization(
                expression=candidate.expression,
                effect_occurrence_core_id=occurrence_id,
                source_manifestation_id=candidate.source_manifestation_id,
                source_unit_id=payload.owner_unit_id,
                source_span=payload.source_span,
                payload_source_address=_required_target(candidate).address,
                payload_hash=payload.structure_hash,
                payload_structure_root=payload.structure_hash,
                derivation_basis=EffectDerivationBasis.INDEPENDENT_LANGUAGE_PARSE,
                temporal_derivation=TemporalDerivation.INDEPENDENT_LANGUAGE_PARSE,
                parser_witness_ids=(candidate.candidate_id,),
            )
        )
    realizations = tuple(realization_rows)
    target_addresses = tuple(
        (
            candidate.expression.derived_id(),
            _required_target(candidate).address,
        )
        for candidate in sorted(candidates, key=lambda item: item.expression.derived_id())
    )
    occurrence = CHAdmittedEffectOccurrence(
        occurrence_id=occurrence_id,
        core=core,
        action=first.action,
        target_work=target.target_work,
        target_address=target.address,
        effect_date=effect_date,
        required_expressions=tuple(realization.expression for realization in realizations),
        alignment_id=alignment.alignment_id,
        realizations=realizations,
        target_addresses=target_addresses,
    )
    return CHCrossLanguageOperationAdmission(accounts, alignment, CHAdmissionDisposition.ADMITTED, (), occurrence)


def admit_source_bound_cross_language(
    request: CHSourceBoundAdmissionRequest,
) -> CHCrossLanguageOperationAdmission:
    """Admit only after the dossier proves the exact OC occurrence links.

    ``admit_cross_language`` remains useful for source-free synthetic surface
    experiments.  Production Swiss acquisition must use this phase-local
    checker; no source-bound result is serialized as a portable capability.
    """

    binding, association_reasons = _source_binding_check(request)
    if association_reasons:
        return CHCrossLanguageOperationAdmission(
            request.accounts,
            request.alignment,
            CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION,
            association_reasons,
        )
    base = admit_cross_language(request.accounts, request.alignment)
    if base.disposition is not CHAdmissionDisposition.ADMITTED or base.occurrence is None:
        return base
    if binding is None:
        raise AssertionError("source-bound admission lost its source binding")
    occurrence = replace(base.occurrence, source_binding=binding)
    return CHCrossLanguageOperationAdmission(
        request.accounts,
        request.alignment,
        CHAdmissionDisposition.ADMITTED,
        (),
        occurrence,
    )


__all__ = [
    "CHAdmittedEffectOccurrence",
    "CHAdmissionDisposition",
    "CHCrossLanguageOperationAdmission",
    "CHOccurrenceSourceBinding",
    "CHSourceBoundAdmissionRequest",
    "admit_cross_language",
    "admit_source_bound_cross_language",
]
