"""Opt-in carriage for exact whole-section REPLACE source-formula occurrence.

The request is family-generic over exact whole-section ``MUUTTAA`` labels:
affecting/affected work ids and expected labels are producer-owned request
fields, not frozen statute/section dispatch keys.  Primary-witness factory
helpers remain regression coordinates only.  The result carries the existing
source-formula account without adding a second source/effect owner, a member
relation, or replay authority.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol
from lawvm.core.provenance import SourceAnchor
from lawvm.finland.johtolause.api import (
    ClauseParseResult,
    ClauseParserEvidenceTape,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionUnit,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionNumber,
    SourceExpressionPopulation,
    SourceExpressionPopulationRequest,
    validate_source_expression_population,
)
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.metadata import (
    FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    FinlandOperativeClauseSelection,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
    FinlandExactWholeSectionReplaceEligibilityAccount,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityResult,
    check_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorReceivingRelation,
    FinlandParserDenominatorEmittedAccountCheck,
    FinlandParserDenominatorObservedAccountCheckReturn,
    FinlandParserDenominatorReceived,
    FinlandParserDenominatorSelectionFact,
    FinlandParserDenominatorSelectionDisposition,
    build_finland_parser_denominator_receiving_relation,
    retain_finland_parser_denominator_emitted_account_check,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingResult,
    check_finland_parser_denominator_receiving,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateCoverage,
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceCrosswalkObservation,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceFormulaOccurrenceProfile,
    FinlandSourceRevisionPhysicalOccurrence,
    FinlandSourceStructuralAnchor,
    build_finland_source_formula_occurrence,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.substrate.source import LogicalKind, SourceRole

if TYPE_CHECKING:
    from lawvm.finland.process_acquisition import ProcessAcquisitionResult

FINLAND_SOURCE_FORMULA_AFFECTING_WORK_ID = "2026/87"
FINLAND_SOURCE_FORMULA_AFFECTED_WORK_ID = "2023/127"
FINLAND_SOURCE_FORMULA_LABELS = ("3", "4")
FI_SOURCE_FORMULA_SINK_ALIAS = "FI_SOURCE_FORMULA_SINK_ALIAS"
_SHA256_PREFIX = "sha256:"
_SHA256_HEX_LEN = 64


class FinlandSourceFormulaAccountError(ValueError):
    """Named failure while validating a carried source-formula account."""


class FinlandSourceFormulaAccountStaleRoot(FinlandSourceFormulaAccountError):
    """The account evidence root does not match its detached evidence."""


class FinlandSourceFormulaOccurrenceIdMismatch(FinlandSourceFormulaAccountError):
    """The physical occurrence identity is not reproducible from its fields."""


class FinlandSourceFormulaProfileMismatch(FinlandSourceFormulaAccountError):
    """The occurrence profile does not match the fixed request."""


class FinlandSourceFormulaSourceArtifactMismatch(FinlandSourceFormulaAccountError):
    """The occurrence source artifact does not match the fixed request."""


class FinlandSourceFormulaInvalidAnchor(FinlandSourceFormulaAccountError):
    """A retained source or structural anchor failed inside-out revalidation."""


class FinlandSourceFormulaAccountInvalid(FinlandSourceFormulaAccountError):
    """A carried account failed a coverage, disposition, detail, or hash invariant."""


@dataclass(frozen=True, slots=True)
class FinlandSourceFormulaObserverFailure:
    """One failure at the optional source-formula observation boundary."""

    boundary: Literal["selector", "builder", "cleanup"]
    exception_type: str
    exception_message: str

    def __post_init__(self) -> None:
        if self.boundary not in ("selector", "builder", "cleanup"):
            raise ValueError("source-formula observer failure boundary is invalid")
        if type(self.exception_type) is not str or not self.exception_type:
            raise ValueError("source-formula observer failure type is invalid")
        if type(self.exception_message) is not str:
            raise TypeError("source-formula observer failure message is invalid")
        object.__setattr__(
            self,
            "exception_message",
            self.exception_message[:400],
        )

    @classmethod
    def from_exception(
        cls,
        *,
        boundary: Literal["selector", "builder", "cleanup"],
        error: BaseException,
    ) -> "FinlandSourceFormulaObserverFailure":
        exception_type, exception_message = bounded_exception_type_and_message(error)
        return cls(
            boundary=boundary,
            exception_type=exception_type,
            exception_message=exception_message,
        )

    @property
    def detail(self) -> str:
        message = self.exception_message or "<no exception message>"
        return _bounded_detail(
            f"FI_SOURCE_FORMULA_{self.boundary.upper()}_FAILURE: "
            f"{self.exception_type}: {message}",
            fallback=(
                "source formula observation failed at its optional "
                f"{self.boundary} boundary"
            ),
        )


def _bounded_detail(detail: str, *, fallback: str) -> str:
    if type(detail) is not str:
        return fallback
    cleaned = detail.strip()
    return cleaned[:400] if cleaned else fallback


def bounded_exception_type_and_message(error: BaseException) -> tuple[str, str]:
    """Return a type-only fallback when exception formatting itself fails."""

    try:
        exception_type = type(error).__name__
        if type(exception_type) is not str or not exception_type.strip():
            exception_type = BaseException.__name__
    # Typed observer failure keeps the exception type when introspection fails.
    # lawvm-failloud: hostile exception introspection is intentionally contained.
    except BaseException:
        exception_type = BaseException.__name__
    try:
        message = error.__str__()
    # Hostile formatting becomes an empty message; the typed observer failure
    # still keeps its exception type.
    # lawvm-failloud: hostile exception formatting is intentionally contained.
    except BaseException:
        message = ""
    if type(message) is not str:
        message = ""
    return exception_type, message[:400]


def attach_source_formula_cleanup_note(
    upstream_error: BaseException,
    cleanup_error: BaseException,
) -> None:
    """Attach a cleanup note without replacing the original exception."""

    try:
        exception_type, message = bounded_exception_type_and_message(cleanup_error)
        note = _bounded_detail(
            f"FI_SOURCE_FORMULA_CLEANUP_FAILURE: {exception_type}: {message}",
            fallback="FI_SOURCE_FORMULA_CLEANUP_FAILURE: observer cleanup failed",
        )
        add_note = getattr(upstream_error, "add_note", None)
        if callable(add_note):
            add_note(note)
    # Note attachment must never replace the upstream exception being raised.
    # lawvm-failloud: note-attachment failure is intentionally contained.
    except BaseException:
        return


def _require_account_hash(value: str, field_name: str) -> str:
    if type(value) is not str:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: "
            f"{field_name} must be a sha256 digest"
        )
    digest = value[len(_SHA256_PREFIX) :]
    if (
        not value.startswith(_SHA256_PREFIX)
        or len(digest) != _SHA256_HEX_LEN
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: "
            f"{field_name} must be a sha256 digest"
        )
    return value


def _revalidate_source_anchor(anchor: SourceAnchor) -> None:
    if type(anchor) is not SourceAnchor:
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: source anchor type"
        )
    try:
        rebuilt = SourceAnchor(
            source_artifact_id=anchor.source_artifact_id,
            byte_offset=anchor.byte_offset,
            byte_len=anchor.byte_len,
            quote_hash=anchor.quote_hash,
        )
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: source anchor invariants failed"
        ) from error
    if (
        rebuilt.source_artifact_id != anchor.source_artifact_id
        or rebuilt.byte_offset != anchor.byte_offset
        or rebuilt.byte_len != anchor.byte_len
        or rebuilt.quote_hash != anchor.quote_hash
    ):
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: source anchor fields are unstable"
        )


def _revalidate_structural_anchor(anchor: FinlandSourceStructuralAnchor) -> None:
    if type(anchor) is not FinlandSourceStructuralAnchor:
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: structural anchor type"
        )
    try:
        rebuilt = FinlandSourceStructuralAnchor(
            node_kind=anchor.node_kind,
            node_label=anchor.node_label,
            structural_hash=anchor.structural_hash,
            address_path=anchor.address_path,
        )
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: structural anchor invariants failed"
        ) from error
    if rebuilt != anchor:
        raise FinlandSourceFormulaInvalidAnchor(
            "FI_SOURCE_FORMULA_INVALID_ANCHOR: structural anchor fields are unstable"
        )


def _revalidate_crosswalk_observation(
    observation: FinlandSourceCrosswalkObservation,
) -> None:
    if type(observation) is not FinlandSourceCrosswalkObservation:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: crosswalk observation type"
        )
    try:
        rebuilt = FinlandSourceCrosswalkObservation(
            source_revision_id=observation.source_revision_id,
            source_xml_path=observation.source_xml_path,
            semantic_ir_path=observation.semantic_ir_path,
            semantic_ir_hash=observation.semantic_ir_hash,
            scope_rule_id=observation.scope_rule_id,
            observation_root=observation.observation_root,
        )
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: crosswalk observation invariants failed"
        ) from error
    if rebuilt.observation_root != observation.observation_root:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: crosswalk observation root is stale"
        )


def _revalidate_physical_occurrence(
    occurrence: FinlandSourceRevisionPhysicalOccurrence,
) -> None:
    if type(occurrence) is not FinlandSourceRevisionPhysicalOccurrence:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: occurrence type"
        )
    if occurrence.source_anchor is not None:
        _revalidate_source_anchor(occurrence.source_anchor)
    if occurrence.structural_anchor is not None:
        _revalidate_structural_anchor(occurrence.structural_anchor)
    if occurrence.crosswalk_observation is not None:
        _revalidate_crosswalk_observation(occurrence.crosswalk_observation)
    try:
        expected_id = occurrence.recompute_physical_occurrence_id()
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: physical occurrence identity "
            "could not be recomputed"
        ) from error
    if occurrence.physical_occurrence_id != expected_id:
        raise FinlandSourceFormulaOccurrenceIdMismatch(
            "FI_SOURCE_FORMULA_OCCURRENCE_ID_MISMATCH: occurrence identity "
            "is not reproducible from its fields"
        )
    try:
        rebuilt = FinlandSourceRevisionPhysicalOccurrence(
            source_coordinate_id=occurrence.source_coordinate_id,
            source_revision_id=occurrence.source_revision_id,
            manifestation_id=occurrence.manifestation_id,
            source_anchor=occurrence.source_anchor,
            structural_anchor=occurrence.structural_anchor,
            extraction_profile_id=occurrence.extraction_profile_id,
            construction_family=occurrence.construction_family,
            occurrence_discriminator=occurrence.occurrence_discriminator,
            disposition=occurrence.disposition,
            source_evidence_refs=occurrence.source_evidence_refs,
            physical_occurrence_id=occurrence.physical_occurrence_id,
            detail=occurrence.detail,
            source_xml_path=occurrence.source_xml_path,
            crosswalk_observation=occurrence.crosswalk_observation,
        )
    except FinlandSourceFormulaAccountError:
        raise
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: physical occurrence invariants "
            f"failed: {error}"
        ) from error
    if rebuilt.physical_occurrence_id != occurrence.physical_occurrence_id:
        raise FinlandSourceFormulaOccurrenceIdMismatch(
            "FI_SOURCE_FORMULA_OCCURRENCE_ID_MISMATCH: occurrence identity "
            "is not reproducible from its fields"
        )


def validate_finland_source_formula_occurrence_account(
    account: FinlandSourceFormulaOccurrenceAccount,
    *,
    request: "FinlandSourceFormulaOccurrenceRequest",
) -> None:
    """Revalidate a carried account inside-out before any positive terminal."""

    if type(account) is not FinlandSourceFormulaOccurrenceAccount:
        raise TypeError(
            "account must be exactly FinlandSourceFormulaOccurrenceAccount"
        )
    if account.authorizes_mutation is not False:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: account cannot authorize mutation"
        )
    if type(account.detail) is not str or not account.detail.strip() or len(account.detail) > 400:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: detail must be non-empty text "
            "of at most 400 characters"
        )
    if type(account.coverage) is not FinlandSourceCoordinateCoverage:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: coverage type"
        )
    try:
        rebuilt_coverage = FinlandSourceCoordinateCoverage(
            total=account.coverage.total,
            owned=account.coverage.owned,
            residual=account.coverage.residual,
            benign=account.coverage.benign,
            violation=account.coverage.violation,
        )
    except (TypeError, ValueError) as error:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: coverage invariants failed"
        ) from error
    if rebuilt_coverage != account.coverage:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: coverage fields are unstable"
        )
    if account.source_witness_record_leaf_hash is not None:
        _require_account_hash(
            account.source_witness_record_leaf_hash,
            "source_witness_record_leaf_hash",
        )
    if account.coordinate_observation_root is not None:
        _require_account_hash(
            account.coordinate_observation_root,
            "coordinate_observation_root",
        )
    _require_account_hash(account.evidence_root, "evidence_root")

    occurrence = account.occurrence
    if occurrence is not None:
        _revalidate_physical_occurrence(occurrence)
        refs = occurrence.source_evidence_refs
        if type(refs) is not tuple or any(type(ref) is not str for ref in refs):
            raise FinlandSourceFormulaAccountInvalid(
                "FI_SOURCE_FORMULA_ACCOUNT_INVALID: source evidence refs type"
            )
        for ref in refs:
            _require_account_hash(ref, "source_evidence_refs")
        if account.source_witness_record_leaf_hash is not None:
            if not refs or refs[0] != account.source_witness_record_leaf_hash:
                raise FinlandSourceFormulaAccountInvalid(
                    "FI_SOURCE_FORMULA_ACCOUNT_INVALID: witness leaf is not "
                    "the first occurrence evidence ref"
                )
        if account.coordinate_observation_root is not None:
            if len(refs) < 2 or refs[1] != account.coordinate_observation_root:
                raise FinlandSourceFormulaAccountInvalid(
                    "FI_SOURCE_FORMULA_ACCOUNT_INVALID: coordinate root is not "
                    "the second occurrence evidence ref"
                )

    if not isinstance(account.disposition, FinlandPhysicalOccurrenceDisposition):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: disposition type"
        )
    if occurrence is not None and occurrence.disposition is not account.disposition:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: account disposition must match "
            "its retained occurrence"
        )
    if account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
        if (
            occurrence is None
            or not occurrence.is_verified
            or occurrence.source_anchor is None
            or account.source_witness_record_leaf_hash is None
            or account.coordinate_observation_root is None
            or account.coverage != FinlandSourceCoordinateCoverage(1, 1, 0)
        ):
            raise FinlandSourceFormulaAccountInvalid(
                "FI_SOURCE_FORMULA_ACCOUNT_INVALID: verified formula account "
                "must own its physical occurrence"
            )
    elif account.coverage != FinlandSourceCoordinateCoverage(1, 0, 1):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: formula terminal account must "
            "retain one residual unit"
        )

    try:
        recomputed_root = account.recompute_evidence_root()
    except (AttributeError, TypeError, ValueError) as error:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: detached account could not "
            "be validated"
        ) from error
    if account.evidence_root != recomputed_root:
        raise FinlandSourceFormulaAccountStaleRoot(
            "FI_SOURCE_FORMULA_ACCOUNT_STALE_ROOT: account evidence root "
            "does not match its detached evidence"
        )

    if occurrence is None:
        return

    profile = request.profile
    if occurrence.extraction_profile_id != profile.extraction_profile_id:
        raise FinlandSourceFormulaProfileMismatch(
            "FI_SOURCE_FORMULA_PROFILE_MISMATCH: occurrence extraction "
            "profile differs from the fixed request"
        )
    if occurrence.construction_family != profile.construction_family:
        raise FinlandSourceFormulaProfileMismatch(
            "FI_SOURCE_FORMULA_PROFILE_MISMATCH: occurrence construction "
            "family differs from the fixed request"
        )
    if occurrence.occurrence_discriminator != profile.occurrence_discriminator:
        raise FinlandSourceFormulaProfileMismatch(
            "FI_SOURCE_FORMULA_PROFILE_MISMATCH: occurrence discriminator "
            "differs from the fixed request"
        )
    if (
        occurrence.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
        and occurrence.source_anchor is None
    ):
        raise FinlandSourceFormulaSourceArtifactMismatch(
            "FI_SOURCE_FORMULA_SOURCE_ARTIFACT_MISMATCH: verified occurrence "
            "does not retain its source-artifact commitment"
        )
    if occurrence.source_anchor is not None:
        if occurrence.source_anchor.source_artifact_id != profile.source_artifact_id:
            raise FinlandSourceFormulaSourceArtifactMismatch(
                "FI_SOURCE_FORMULA_SOURCE_ARTIFACT_MISMATCH: occurrence "
                "source artifact differs from the fixed request"
            )


def _require_nonblank_work_id(value: object, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"FI_SOURCE_FORMULA_REQUEST_INVALID: {field_name} type")
    if not value or not value.strip() or len(value) > 80:
        raise ValueError(f"FI_SOURCE_FORMULA_REQUEST_INVALID: {field_name}")
    return value


def validate_finland_source_formula_occurrence_request(
    request: "FinlandSourceFormulaOccurrenceRequest",
) -> None:
    """Validate the family-generic exact whole-section REPLACE request shape."""

    if type(request) is not FinlandSourceFormulaOccurrenceRequest:
        raise TypeError(
            "source formula occurrence request must be exactly "
            "FinlandSourceFormulaOccurrenceRequest"
        )
    affecting_work_id = _require_nonblank_work_id(
        request.affecting_work_id, "affecting work id"
    )
    affected_work_id = _require_nonblank_work_id(
        request.affected_work_id, "affected work id"
    )
    if affecting_work_id == affected_work_id:
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: affecting and affected work ids "
            "must remain distinct"
        )

    source_request = request.source_expression_request
    if type(source_request) is not SourceExpressionPopulationRequest:
        raise TypeError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request type"
        )
    if type(source_request.statute_id) is not str:
        raise TypeError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source request statute id type"
        )
    if source_request.statute_id != affecting_work_id:
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source request statute id"
        )
    if type(source_request.expected_action) is not SourceVerb:
        raise TypeError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request action type"
        )
    if source_request.expected_action is not SourceVerb.MUUTTAA:
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request action"
        )
    if type(source_request.expected_labels) is not tuple or any(
        type(label) is not str for label in source_request.expected_labels
    ):
        raise TypeError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request labels type"
        )
    if not source_request.expected_labels:
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request labels"
        )
    if len(set(source_request.expected_labels)) != len(source_request.expected_labels):
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request labels "
            "must be identity-distinct"
        )
    for index, label in enumerate(source_request.expected_labels):
        if not label or not label.strip() or len(label) > 80:
            raise ValueError(
                "FI_SOURCE_FORMULA_REQUEST_INVALID: source expression request "
                f"labels[{index}]"
            )

    profile = request.profile
    if type(profile) is not FinlandSourceFormulaOccurrenceProfile:
        raise TypeError("FI_SOURCE_FORMULA_REQUEST_INVALID: profile type")
    if type(profile.source_artifact_id) is not str:
        raise TypeError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source artifact id type"
        )
    if profile.source_artifact_id != affecting_work_id:
        raise ValueError(
            "FI_SOURCE_FORMULA_REQUEST_INVALID: source artifact id"
        )
    fixed_profile_values = (
        (
            "extraction_profile_id",
            profile.extraction_profile_id,
            FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
        ),
        (
            "construction_family",
            profile.construction_family,
            FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
        ),
        (
            "occurrence_discriminator",
            profile.occurrence_discriminator,
            FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
        ),
        ("expected_logical_kind", profile.expected_logical_kind, LogicalKind.ACT_XML.value),
        ("expected_source_role", profile.expected_source_role, SourceRole.AMENDMENT.value),
        ("expected_artifact_kind", profile.expected_artifact_kind, "amendment_xml"),
        ("expected_media_type", profile.expected_media_type, "application/xml"),
        (
            "expected_selection_rule_id",
            profile.expected_selection_rule_id,
            FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        ),
    )
    for field_name, actual, expected in fixed_profile_values:
        if type(actual) is not str or actual != expected:
            raise ValueError(
                "FI_SOURCE_FORMULA_REQUEST_INVALID: fixed profile field "
                f"{field_name.replace('_', ' ')}"
            )


@dataclass(frozen=True, slots=True)
class FinlandSourceFormulaOccurrenceRequest:
    """Family-generic opt-in request for exact whole-section REPLACE."""

    affecting_work_id: str
    affected_work_id: str
    source_expression_request: SourceExpressionPopulationRequest
    profile: FinlandSourceFormulaOccurrenceProfile

    def __post_init__(self) -> None:
        validate_finland_source_formula_occurrence_request(self)

    @classmethod
    def exact_whole_section_replace(
        cls,
        *,
        affecting_work_id: str,
        affected_work_id: str,
        labels: tuple[str, ...],
    ) -> "FinlandSourceFormulaOccurrenceRequest":
        """Return one exact whole-section REPLACE carriage request."""

        return cls(
            affecting_work_id=affecting_work_id,
            affected_work_id=affected_work_id,
            source_expression_request=SourceExpressionPopulationRequest.exact_whole_section_replace(
                statute_id=affecting_work_id,
                labels=labels,
            ),
            profile=FinlandSourceFormulaOccurrenceProfile(affecting_work_id),
        )

    @classmethod
    def exact_2026_87_to_2023_127(cls) -> "FinlandSourceFormulaOccurrenceRequest":
        """Return the primary two-member sequential witness request."""

        return cls.exact_whole_section_replace(
            affecting_work_id=FINLAND_SOURCE_FORMULA_AFFECTING_WORK_ID,
            affected_work_id=FINLAND_SOURCE_FORMULA_AFFECTED_WORK_ID,
            labels=FINLAND_SOURCE_FORMULA_LABELS,
        )

    def matches_route(self, *, amendment_id: str, parent_id: str) -> bool:
        """Return whether a process call has this request's exact route."""

        validate_finland_source_formula_occurrence_request(self)
        return (
            type(amendment_id) is str
            and type(parent_id) is str
            and amendment_id == self.affecting_work_id
            and parent_id == self.affected_work_id
        )


@dataclass(frozen=True, slots=True)
class FinlandSourceFormulaOccurrenceResult:
    """One returned source-formula observation and its existing account."""

    request: FinlandSourceFormulaOccurrenceRequest
    account: FinlandSourceFormulaOccurrenceAccount

    def __post_init__(self) -> None:
        validate_finland_source_formula_occurrence_request(self.request)
        validate_finland_source_formula_occurrence_account(
            self.account,
            request=self.request,
        )


@dataclass(slots=True)
class _FinlandSourceFormulaOccurrenceSink:
    """Private append-once slot for one explicit process request."""

    output: list[FinlandSourceFormulaOccurrenceResult]
    _index: int | None = field(default=None, init=False)
    _completed: bool = field(default=False, init=False)

    def seed(self, request: FinlandSourceFormulaOccurrenceRequest) -> None:
        validate_finland_source_formula_occurrence_request(request)
        if self._bind_existing(request):
            return
        self._index = len(self.output)
        self.output.append(
            FinlandSourceFormulaOccurrenceResult(
                request=request,
                account=build_finland_source_formula_occurrence_terminal_account(
                    disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_NOT_COMPUTED,
                    detail="source formula occurrence computation has not completed",
                ),
            )
        )

    def _bind_existing(self, request: FinlandSourceFormulaOccurrenceRequest) -> bool:
        if self._index is not None:
            if self.output[self._index].request != request:
                raise ValueError("FI_SOURCE_FORMULA_SINK_REQUEST_MISMATCH")
            return True
        for index, row in enumerate(self.output):
            if (
                type(row) is FinlandSourceFormulaOccurrenceResult
                and row.request == request
            ):
                self._index = index
                if (
                    row.account.disposition
                    is not FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_NOT_COMPUTED
                ):
                    self._completed = True
                return True
        return False

    def complete_if_seeded(
        self,
        request: FinlandSourceFormulaOccurrenceRequest,
        *,
        detail: str,
    ) -> None:
        """Close an already-seeded slot without creating a new one."""

        validate_finland_source_formula_occurrence_request(request)
        if not self._bind_existing(request):
            return
        self.ensure_terminal(request, detail=detail)

    def replace(
        self,
        request: FinlandSourceFormulaOccurrenceRequest,
        account: FinlandSourceFormulaOccurrenceAccount,
    ) -> None:
        validate_finland_source_formula_occurrence_request(request)
        if type(account) is not FinlandSourceFormulaOccurrenceAccount:
            raise TypeError("source formula sink requires a source occurrence account")
        self.seed(request)
        index = self._index
        if index is None:
            raise AssertionError("source formula sink failed to seed its slot")
        if self.output[index].request != request:
            raise ValueError("FI_SOURCE_FORMULA_SINK_REQUEST_MISMATCH")
        if self._completed:
            raise ValueError("FI_SOURCE_FORMULA_SINK_ALREADY_COMPLETED")
        self.output[index] = FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=account,
        )
        self._completed = True

    def ensure_terminal(
        self,
        request: FinlandSourceFormulaOccurrenceRequest,
        *,
        detail: str,
    ) -> None:
        validate_finland_source_formula_occurrence_request(request)
        self.seed(request)
        if self._completed:
            return
        self.replace(
            request,
            build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
                detail=_bounded_detail(
                    detail,
                    fallback="source formula occurrence was withheld at process boundary",
                ),
            ),
        )


def build_finland_source_formula_occurrence_result(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    amendment_id: str,
    parent_id: str,
    raw_bytes: bytes | None,
    source_witness: SourceWitnessRecord | None,
    selection: FinlandOperativeClauseSelection | None,
    parser_evidence: ClauseParserEvidenceTape | None,
    source_expression_population: SourceExpressionPopulation | None,
) -> FinlandSourceFormulaOccurrenceResult:
    """Build a result from the exact acquisition/parser producer products."""

    validate_finland_source_formula_occurrence_request(request)
    if not request.matches_route(amendment_id=amendment_id, parent_id=parent_id):
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID,
                detail="source formula request route does not match this amendment call",
            ),
        )
    if type(raw_bytes) is not bytes or type(source_witness) is not SourceWitnessRecord:
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE,
                detail="exact acquired source bytes and witness are unavailable",
            ),
        )
    if type(selection) is not FinlandOperativeClauseSelection:
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_WITHHELD,
                detail="acquisition did not provide its operative clause selection",
            ),
        )
    if type(parser_evidence) is not ClauseParserEvidenceTape:
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_WITHHELD,
                detail="parser did not provide its canonical evidence tape",
            ),
        )
    if type(source_expression_population) is not SourceExpressionPopulation:
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH,
                detail="parser expression population does not match the fixed request",
            ),
        )
    try:
        validate_source_expression_population(source_expression_population)
    except (TypeError, ValueError):
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH,
                detail="parser expression population failed detached validation",
            ),
        )
    if source_expression_population.request != request.source_expression_request:
        return FinlandSourceFormulaOccurrenceResult(
            request=request,
            account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH,
                detail="parser expression population does not match the fixed request",
            ),
        )
    coordinate_observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw_bytes,
        statute_id=request.profile.source_artifact_id,
        source_witness=source_witness,
        selection=selection,
        parser_evidence=parser_evidence,
        source_expression_population=source_expression_population,
    )
    account = build_finland_source_formula_occurrence(
        profile=request.profile,
        source_witness=source_witness,
        coordinate_observation=coordinate_observation,
        raw_bytes=raw_bytes,
        selection=selection,
        parser_evidence=parser_evidence,
        source_expression_population=source_expression_population,
    )
    return FinlandSourceFormulaOccurrenceResult(request=request, account=account)


def build_finland_source_formula_occurrence_withheld_result(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    failure: FinlandSourceFormulaObserverFailure,
) -> FinlandSourceFormulaOccurrenceResult:
    """Close an optional observer failure without changing incumbent state."""

    validate_finland_source_formula_occurrence_request(request)
    if type(failure) is not FinlandSourceFormulaObserverFailure:
        raise TypeError(
            "source formula observer failure must be exactly "
            "FinlandSourceFormulaObserverFailure"
        )
    return FinlandSourceFormulaOccurrenceResult(
        request=request,
        account=build_finland_source_formula_occurrence_terminal_account(
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail=failure.detail,
        ),
    )


def complete_finland_source_formula_occurrence_slot(
    request: FinlandSourceFormulaOccurrenceRequest | None,
    output: list[FinlandSourceFormulaOccurrenceResult] | None,
    *,
    detail: str,
) -> None:
    """Close a previously seeded slot without seeding a new one."""

    if request is None or type(output) is not list:
        return
    _FinlandSourceFormulaOccurrenceSink(output).complete_if_seeded(
        request,
        detail=detail,
    )


def observe_finland_source_formula_occurrence_into_sink(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    amendment_id: str,
    parent_id: str,
    raw_bytes: bytes | None,
    source_witness: SourceWitnessRecord | None,
    selection: FinlandOperativeClauseSelection | None,
    parser_evidence: ClauseParserEvidenceTape | None,
    source_expression_population: SourceExpressionPopulation | None,
    sink: "_FinlandSourceFormulaOccurrenceSink",
) -> None:
    """Build, revalidate, and project one observation inside its named boundary."""

    validate_finland_source_formula_occurrence_request(request)
    if type(sink) is not _FinlandSourceFormulaOccurrenceSink:
        raise TypeError(
            "source formula sink must be exactly _FinlandSourceFormulaOccurrenceSink"
        )
    try:
        result = build_finland_source_formula_occurrence_result(
            request=request,
            amendment_id=amendment_id,
            parent_id=parent_id,
            raw_bytes=raw_bytes,
            source_witness=source_witness,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=source_expression_population,
        )
        if type(result) is not FinlandSourceFormulaOccurrenceResult:
            raise TypeError(
                "source formula builder must return "
                "FinlandSourceFormulaOccurrenceResult"
            )
        validate_finland_source_formula_occurrence_account(
            result.account,
            request=request,
        )
        sink.replace(request, result.account)
    except Exception as error:
        failure = FinlandSourceFormulaObserverFailure.from_exception(
            boundary="builder",
            error=error,
        )
        withheld = build_finland_source_formula_occurrence_withheld_result(
            request=request,
            failure=failure,
        )
        sink.replace(request, withheld.account)


class _CheckedSubjectDenominatorChecker(Protocol):
    def __call__(
        self,
        account: SourceExpressionDenominatorAccount,
        *,
        parser_input_text: str | None = None,
    ) -> (
        SourceExpressionDenominatorAgreement
        | SourceExpressionDenominatorDisagreement
    ): ...


class _CheckedSubjectEmittedAccountRetain(Protocol):
    def __call__(
        self,
        result: FinlandParserDenominatorObservedAccountCheckReturn,
    ) -> FinlandParserDenominatorEmittedAccountCheck: ...


class _CheckedSubjectReceivingRelationBuilder(Protocol):
    def __call__(
        self,
        *,
        raw_source_bytes: bytes,
        acquired_clause_text: str,
        acquisition_raw_clause_text: str,
        acquisition_preamble_text: str,
        acquisition_selected_lane: str,
        selection: FinlandParserDenominatorSelectionFact,
        received_denominator: FinlandParserDenominatorReceived,
        parse_result: ClauseParseResult,
        emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
        affecting_work_id: str,
        affected_work_id: str,
    ) -> FinlandParserDenominatorReceivingRelation: ...


class _CheckedSubjectReceivingChecker(Protocol):
    def __call__(
        self,
        relation: FinlandParserDenominatorReceivingRelation,
        *,
        raw_source_bytes: bytes,
        acquired_clause_text: str,
        acquisition_raw_clause_text: str,
        acquisition_preamble_text: str,
        acquisition_selected_lane: str,
        selection: FinlandParserDenominatorSelectionFact,
        received_denominator: FinlandParserDenominatorReceived,
        parser_input_text: str,
        normalized_parser_text: str | None,
        parser_tokens: list[Token] | None,
        normalization_rule_ids: tuple[str, ...] | None,
        emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
        affecting_work_id: str,
        affected_work_id: str,
    ) -> FinlandParserDenominatorReceivingResult: ...


class _CheckedSubjectEligibilityChecker(Protocol):
    def __call__(
        self,
        account: FinlandExactWholeSectionReplaceEligibilityAccount,
        *,
        denominator: SourceExpressionDenominatorAccount,
        receiving_relation_root: str,
        selection_disposition: FinlandParserDenominatorSelectionDisposition,
        affecting_work_id: str,
        affected_work_id: str,
    ) -> FinlandParserDenominatorEligibilityResult: ...


def _checked_subject_expression_labels(
    unit: SourceExpressionUnit,
) -> tuple[str, ...] | None:
    numbers = unit.draft.numbers
    if type(numbers) is not tuple:
        return None
    labels: list[str] = []
    for number in numbers:
        if (
            type(number) is not SourceExpressionNumber
            or type(number.number) is not str
            or not number.number
            or type(number.suffix) is not str
        ):
            return None
        labels.append(number.number + number.suffix)
    return tuple(labels)


def _require_checked_subject_work_id(value: str, field_name: str) -> str:
    if type(value) is not str or not value or not value.strip():
        raise FinlandSourceFormulaAccountInvalid(
            f"FI_SOURCE_FORMULA_ACCOUNT_INVALID: {field_name} must be "
            "non-blank text"
        )
    return value


def _checked_subject_has_complete_denominator_footing(
    denominator: SourceExpressionDenominatorAccount,
    expression_unit: SourceExpressionUnit,
) -> bool:
    return (
        denominator.action_count == 1
        and denominator.expression_count == 1
        and denominator.residual_count == 0
        and denominator.unit_count == 1
        and len(denominator.overflows) == 0
        and denominator.actions == (SourceVerb.MUUTTAA,)
        and len(denominator.expressions) == 1
        and denominator.expressions[0] == expression_unit
        and expression_unit.action is SourceVerb.MUUTTAA
    )


def _checked_subject_population_matches_selected_expression(
    population: SourceExpressionPopulation,
    expression_unit: SourceExpressionUnit,
) -> bool:
    if len(population.expressions) != 1:
        return False
    record = population.expressions[0]
    draft = expression_unit.draft
    return (
        record.action is expression_unit.action
        and record.form is draft.form
        and record.span == draft.span
        and record.witness_rule_id == draft.witness_rule_id
        and record.numbers == draft.numbers
        and record.numeric_intervals == draft.numeric_intervals
        and record.chapter_scope == draft.chapter_scope
        and record.part_scope == draft.part_scope
        and record.subreferences == draft.subreferences
        and record.renumber_targets == draft.renumber_targets
        and record.renumber_backref_subreferences
        == draft.renumber_backref_subreferences
        and record.renumber_base_span_end == draft.renumber_base_span_end
        and record.last_separator_is_conjunction
        == draft.last_separator_is_conjunction
    )


def _checked_subject_nonpositive_formula_result(
    *,
    request: "FinlandSourceFormulaOccurrenceRequest",
    detail: str,
) -> "FinlandSourceFormulaOccurrenceResult":
    return FinlandSourceFormulaOccurrenceResult(
        request=request,
        account=build_finland_source_formula_occurrence_terminal_account(
            disposition=(
                FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
            ),
            detail=detail,
        ),
    )


def _source_formula_result_from_checked_subject(
    *,
    amendment_id: str,
    parent_id: str,
    acquisition: "ProcessAcquisitionResult",
    parse_result: ClauseParseResult,
    receiving_agreement: FinlandParserDenominatorReceivingAgreement,
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement,
    selected_terminal: EligibleExactWholeSectionReplace,
) -> FinlandSourceFormulaOccurrenceResult:
    """Private subject-indexed formula result from original checked products.

    The call surface accepts no checker injection. Canonical checker
    dependencies are retained at definition time inside the private
    implementation helper.
    """

    return _source_formula_result_from_checked_subject_impl(
        amendment_id=amendment_id,
        parent_id=parent_id,
        acquisition=acquisition,
        parse_result=parse_result,
        receiving_agreement=receiving_agreement,
        eligibility_agreement=eligibility_agreement,
        selected_terminal=selected_terminal,
    )


def _source_formula_result_from_checked_subject_impl(
    *,
    amendment_id: str,
    parent_id: str,
    acquisition: "ProcessAcquisitionResult",
    parse_result: ClauseParseResult,
    receiving_agreement: FinlandParserDenominatorReceivingAgreement,
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement,
    selected_terminal: EligibleExactWholeSectionReplace,
    _check_denominator: _CheckedSubjectDenominatorChecker = (
        check_source_expression_denominator
    ),
    _retain_emitted_account_check: _CheckedSubjectEmittedAccountRetain = (
        retain_finland_parser_denominator_emitted_account_check
    ),
    _build_receiving_relation: _CheckedSubjectReceivingRelationBuilder = (
        build_finland_parser_denominator_receiving_relation
    ),
    _check_receiving: _CheckedSubjectReceivingChecker = (
        check_finland_parser_denominator_receiving
    ),
    _check_eligibility: _CheckedSubjectEligibilityChecker = (
        check_finland_parser_denominator_eligibility
    ),
) -> FinlandSourceFormulaOccurrenceResult:
    """Private implementation with definition-time retained checker defaults."""

    from lawvm.finland.process_acquisition import ProcessAcquisitionResult

    amendment_id = _require_checked_subject_work_id(
        amendment_id, "amendment_id"
    )
    parent_id = _require_checked_subject_work_id(parent_id, "parent_id")
    if amendment_id == parent_id:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: amendment and parent work ids "
            "must remain distinct"
        )
    if type(acquisition) is not ProcessAcquisitionResult:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: acquisition must be exactly "
            "ProcessAcquisitionResult"
        )
    if type(parse_result) is not ClauseParseResult:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: parse_result must be exactly "
            "ClauseParseResult"
        )
    if type(receiving_agreement) is not FinlandParserDenominatorReceivingAgreement:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: receiving_agreement must be "
            "exactly FinlandParserDenominatorReceivingAgreement"
        )
    if (
        type(eligibility_agreement)
        is not FinlandParserDenominatorEligibilityAgreement
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: eligibility_agreement must be "
            "exactly FinlandParserDenominatorEligibilityAgreement"
        )
    if type(selected_terminal) is not EligibleExactWholeSectionReplace:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: selected_terminal must be "
            "exactly EligibleExactWholeSectionReplace"
        )

    raw_bytes = acquisition.source_model.source_bytes
    if type(raw_bytes) is not bytes:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: original acquisition did not "
            "retain exact source bytes"
        )
    acquisition_lane = acquisition.acquisition
    if (
        type(acquisition.johto) is not str
        or type(acquisition_lane.decision.chosen_operative_text) is not str
        or type(acquisition_lane.preamble_text) is not str
        or type(acquisition_lane.decision.selected_lane) is not str
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: original acquisition lane "
            "facts are unavailable"
        )
    if type(parse_result.parser_input_text) is not str:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: original parser input text is "
            "unavailable"
        )

    received_denominator = parse_result.source_expression_denominator
    if type(received_denominator) is not SourceExpressionDenominatorAccount:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: original parse did not retain "
            "a complete source-expression denominator account"
        )

    denominator_verdict = _check_denominator(
        received_denominator,
        parser_input_text=parse_result.parser_input_text,
    )
    if type(denominator_verdict) is not SourceExpressionDenominatorAgreement:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: complete denominator failed "
            "canonical recheck"
        )
    if (
        denominator_verdict.account_root != received_denominator.account_root
        or denominator_verdict.expression_count
        != received_denominator.expression_count
        or denominator_verdict.residual_count
        != received_denominator.residual_count
        or denominator_verdict.unit_count != received_denominator.unit_count
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: denominator agreement does not "
            "correspond to the submitted account roots and counts"
        )

    emitted_account_check = _retain_emitted_account_check(denominator_verdict)
    rebuilt_relation = _build_receiving_relation(
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=(
            acquisition_lane.decision.chosen_operative_text
        ),
        acquisition_preamble_text=acquisition_lane.preamble_text,
        acquisition_selected_lane=acquisition_lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=received_denominator,
        parse_result=parse_result,
        emitted_account_check=emitted_account_check,
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
    )
    if type(rebuilt_relation) is not FinlandParserDenominatorReceivingRelation:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: receiving relation builder "
            "returned a foreign carrier"
        )

    parser_evidence = parse_result.parser_evidence
    if type(parser_evidence) is ClauseParserEvidenceTape:
        normalized_parser_text: str | None = parser_evidence.parser_text
        parser_tokens = parser_evidence.parser_tokens
        normalization_rule_ids = parser_evidence.normalization_rule_ids
    else:
        normalized_parser_text = None
        parser_tokens = None
        normalization_rule_ids = None

    fresh_receiving = _check_receiving(
        rebuilt_relation,
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=(
            acquisition_lane.decision.chosen_operative_text
        ),
        acquisition_preamble_text=acquisition_lane.preamble_text,
        acquisition_selected_lane=acquisition_lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=received_denominator,
        parser_input_text=parse_result.parser_input_text,
        normalized_parser_text=normalized_parser_text,
        parser_tokens=parser_tokens,
        normalization_rule_ids=normalization_rule_ids,
        emitted_account_check=emitted_account_check,
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
    )
    if type(fresh_receiving) is not FinlandParserDenominatorReceivingAgreement:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: receiving relation failed "
            "fresh canonical recheck"
        )
    if (
        receiving_agreement.relation != rebuilt_relation
        or fresh_receiving.relation != rebuilt_relation
        or receiving_agreement.relation_root != rebuilt_relation.relation_root
        or fresh_receiving.relation_root != rebuilt_relation.relation_root
        or receiving_agreement.relation_root != fresh_receiving.relation_root
        or receiving_agreement.account_root != received_denominator.account_root
        or fresh_receiving.account_root != received_denominator.account_root
        or receiving_agreement.affecting_work_id != amendment_id
        or receiving_agreement.affected_work_id != parent_id
        or fresh_receiving.affecting_work_id != amendment_id
        or fresh_receiving.affected_work_id != parent_id
        or receiving_agreement.selection_disposition
        != fresh_receiving.selection_disposition
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: receiving agreement does not "
            "correspond to the original relation, roots, counts, and work pair"
        )

    fresh_eligibility = _check_eligibility(
        eligibility_agreement.account,
        denominator=received_denominator,
        receiving_relation_root=fresh_receiving.relation_root,
        selection_disposition=fresh_receiving.selection_disposition,
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
    )
    if (
        type(fresh_eligibility)
        is not FinlandParserDenominatorEligibilityAgreement
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: eligibility account failed "
            "fresh canonical recheck"
        )
    submitted_account = eligibility_agreement.account
    if (
        fresh_eligibility.account != submitted_account
        or fresh_eligibility.account_root != eligibility_agreement.account_root
        or fresh_eligibility.account_root != submitted_account.account_root
        or fresh_eligibility.denominator_unit_count
        != eligibility_agreement.denominator_unit_count
        or fresh_eligibility.denominator_unit_count
        != submitted_account.denominator_unit_count
        or fresh_eligibility.subject_count != eligibility_agreement.subject_count
        or fresh_eligibility.subject_count != submitted_account.subject_count
        or submitted_account.denominator_account_root
        != received_denominator.account_root
        or submitted_account.receiving_relation_root
        != fresh_receiving.relation_root
        or submitted_account.affecting_work_id != amendment_id
        or submitted_account.affected_work_id != parent_id
        or submitted_account.denominator_unit_count
        != received_denominator.unit_count
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: eligibility agreement does not "
            "correspond to the submitted account, roots, counts, and work pair"
        )

    eligible_terminals = tuple(
        terminal
        for terminal in submitted_account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    )
    matching_terminals = tuple(
        terminal
        for terminal in eligible_terminals
        if terminal == selected_terminal
    )
    if len(matching_terminals) != 1 or selected_terminal not in submitted_account.terminals:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: selected eligible terminal is "
            "not exact unique membership in the full eligibility account"
        )

    matching_units = tuple(
        unit
        for unit in received_denominator.expressions
        if (
            unit.root == selected_terminal.source_unit_root
            and unit.source_order == selected_terminal.source_order
        )
    )
    if len(matching_units) != 1:
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: selected terminal does not join "
            "exactly one original denominator expression"
        )
    expression_unit = matching_units[0]
    ordered_labels = _checked_subject_expression_labels(expression_unit)
    subject = selected_terminal.subject
    if (
        ordered_labels is None
        or expression_unit.action is not SourceVerb.MUUTTAA
        or type(expression_unit.draft.span) is not tuple
        or ordered_labels != subject.profile.target_labels
        or (
            expression_unit.draft.last_separator_is_conjunction
            != subject.profile.last_separator_is_conjunction
        )
        or subject.expression_unit_root != expression_unit.root
        or subject.affecting_work_id != amendment_id
        or subject.affected_work_id != parent_id
        or subject.parser_input_source_hash != received_denominator.source_hash
        or subject.denominator_account_root != received_denominator.account_root
        or subject.receiving_relation_root != fresh_receiving.relation_root
        or selected_terminal.source_unit_root != expression_unit.root
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: selected subject does not join "
            "the original action, draft, span, labels, conjunction, work pair, "
            "parser hash, and denominator/receiving roots"
        )

    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=ordered_labels,
    )
    if not _checked_subject_has_complete_denominator_footing(
        received_denominator,
        expression_unit,
    ):
        return _checked_subject_nonpositive_formula_result(
            request=request,
            detail=(
                "eligible subject lacks complete sole-MUUTTAA denominator "
                "footing for a positive whole-clause formula account"
            ),
        )
    source_expression_population = parse_result.source_expression_population
    if type(source_expression_population) is SourceExpressionPopulation and (
        not _checked_subject_population_matches_selected_expression(
            source_expression_population,
            expression_unit,
        )
    ):
        return _checked_subject_nonpositive_formula_result(
            request=request,
            detail=(
                "original sole population record does not match the selected "
                "denominator expression action and draft facts"
            ),
        )
    if (
        type(parse_result.parser_lane) is not str
        or parse_result.parser_lane != "grammar_owned"
        or parse_result.parse_error is not None
    ):
        raise FinlandSourceFormulaAccountInvalid(
            "FI_SOURCE_FORMULA_ACCOUNT_INVALID: actual parser frame must be "
            "grammar_owned with no parse error before positive handoff"
        )
    return build_finland_source_formula_occurrence_result(
        request=request,
        amendment_id=amendment_id,
        parent_id=parent_id,
        raw_bytes=raw_bytes,
        source_witness=acquisition.source_witness_projection.record,
        selection=(
            acquisition.operative_clause_selection
            if type(acquisition.operative_clause_selection)
            is FinlandOperativeClauseSelection
            else None
        ),
        parser_evidence=(
            parser_evidence
            if type(parser_evidence) is ClauseParserEvidenceTape
            else None
        ),
        source_expression_population=source_expression_population,
    )


__all__ = [
    "FINLAND_SOURCE_FORMULA_AFFECTED_WORK_ID",
    "FINLAND_SOURCE_FORMULA_AFFECTING_WORK_ID",
    "FINLAND_SOURCE_FORMULA_LABELS",
    "FI_SOURCE_FORMULA_SINK_ALIAS",
    "FinlandSourceFormulaAccountError",
    "FinlandSourceFormulaAccountInvalid",
    "FinlandSourceFormulaAccountStaleRoot",
    "FinlandSourceFormulaInvalidAnchor",
    "FinlandSourceFormulaObserverFailure",
    "FinlandSourceFormulaOccurrenceIdMismatch",
    "FinlandSourceFormulaOccurrenceRequest",
    "FinlandSourceFormulaOccurrenceResult",
    "FinlandSourceFormulaProfileMismatch",
    "FinlandSourceFormulaSourceArtifactMismatch",
    "attach_source_formula_cleanup_note",
    "bounded_exception_type_and_message",
    "build_finland_source_formula_occurrence_result",
    "build_finland_source_formula_occurrence_withheld_result",
    "complete_finland_source_formula_occurrence_slot",
    "observe_finland_source_formula_occurrence_into_sink",
    "validate_finland_source_formula_occurrence_account",
    "validate_finland_source_formula_occurrence_request",
]
