"""Typed Japanese commencement facts and metadata assessment."""

from dataclasses import dataclass, replace
from datetime import date
import hashlib
import re
from typing import TYPE_CHECKING

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.models import JPRevisionRecord
from lawvm.japan.amendment_ast import (
    JPSourceSpan,
    JPStructuralReference,
    _parse_japanese_number,
    _parse_structural_references,
)
from lawvm.japan.external_sources import (
    JPArchivedExternalSourcePageSet,
    JPExternalSourceEvidenceRecord,
    JPExternalSourcePageSet,
    JPExternalSourceSpanBinding,
    JPExternalSourceSubjectWitness,
    bind_japan_external_source_layout_lines,
)
from lawvm.japan.house_text import JPHouseManifestation

if TYPE_CHECKING:
    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

JAPAN_HOUSE_COMMENCEMENT_WITNESS_RULE_ID = (
    "japan.commencement.house_span_witness.v1"
)
JAPAN_EXTERNAL_APPOINTED_WITNESS_PROMOTION_RULE_ID = (
    "japan.commencement.external_evidence_promotion.v1"
)
JAPAN_EXTERNAL_APPOINTED_BRANCH_ADMISSION_RULE_ID = (
    "japan.commencement.external_branch_admission.v1"
)
JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID = (
    "japan.commencement.multi_article_scope.v1"
)
JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID = (
    "japan.commencement.article_range.v1"
)


@dataclass(frozen=True, slots=True)
class JPCommencementRule:
    kind: str
    effective_date: date | None
    source_text: str
    appointed_by: str = ""


@dataclass(frozen=True, slots=True)
class JPCommencementNestedReference:
    """One provision-level member of a numbered commencement inventory.

    A partial article scope is not replay authority by itself.  This carrier
    keeps the source-language list typed so a later clause can be admitted
    only when its parsed target/action agrees with the exact member.  The
    table of contents is represented as an explicit kind rather than a fake
    numeric address.
    """

    kind: str
    root: str
    path: tuple[JPStructuralReference, ...]
    relation: str
    quantity: int | None
    source_span: JPSourceSpan
    source_text: str
    rule_id: str = "japan.commencement.nested_scope.reference.v1"
    amending_article_label: str = ""

    def __post_init__(self) -> None:
        if self.kind not in {"provision", "table_of_contents"}:
            raise ValueError("JPCommencementNestedReference.kind is invalid")
        if self.root not in {"body", "supplements", "unresolved"}:
            raise ValueError("JPCommencementNestedReference.root is invalid")
        if self.relation not in {"amendment", "insert_after"}:
            raise ValueError("JPCommencementNestedReference.relation is invalid")
        if type(self.quantity) is not int and self.quantity is not None:
            raise TypeError("JPCommencementNestedReference.quantity must be an integer or None")
        if self.quantity is not None and self.quantity <= 0:
            raise ValueError("JPCommencementNestedReference.quantity must be positive")
        if self.kind == "table_of_contents" and self.path:
            raise ValueError("table-of-contents nested references have no numeric path")
        if self.kind == "provision" and not self.path:
            raise ValueError("provision nested references require a structural path")
        for name in ("source_text", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPCommencementNestedReference.{name} must be non-empty text")
        if type(self.amending_article_label) is not str:
            raise TypeError(
                "JPCommencementNestedReference.amending_article_label must be text"
            )
        if type(self.source_span) is not JPSourceSpan:
            raise TypeError("JPCommencementNestedReference.source_span must be JPSourceSpan")
        object.__setattr__(self, "path", tuple(self.path))

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "root": self.root,
            "path": [
                {
                    "level": item.level,
                    "label": item.label,
                    "text": item.text,
                    "root": item.root,
                }
                for item in self.path
            ],
            "relation": self.relation,
            "quantity": self.quantity,
            "source_text": self.source_text,
            "amending_article_label": self.amending_article_label,
            "source_unit_id": self.source_span.unit_id,
            "source_char_start": self.source_span.char_start,
            "source_char_end": self.source_span.char_end,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPCommencementScopeReference:
    """One typed amending-provision reference in a numbered exception."""

    root: str
    article_label: str
    precision: str
    source_span: JPSourceSpan
    source_text: str
    rule_id: str = "japan.commencement.numbered_scope.reference.v1"

    def __post_init__(self) -> None:
        if self.root not in {"body", "supplements", "unresolved"}:
            raise ValueError(
                "JPCommencementScopeReference.root must be body, supplements, or unresolved"
            )
        if self.precision not in {"article", "partial_article", "unresolved"}:
            raise ValueError(
                "JPCommencementScopeReference.precision is invalid"
            )
        for name in ("article_label", "source_text", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPCommencementScopeReference.{name} must be non-empty text"
                )
        if type(self.source_span) is not JPSourceSpan:
            raise TypeError("JPCommencementScopeReference.source_span must be JPSourceSpan")

    def as_dict(self) -> dict[str, object]:
        return {
            "root": self.root,
            "article_label": self.article_label,
            "precision": self.precision,
            "source_text": self.source_text,
            "source_unit_id": self.source_span.unit_id,
            "source_char_start": self.source_span.char_start,
            "source_char_end": self.source_span.char_end,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPCommencementScope:
    """The typed scope inventory attached to one numbered exception."""

    item_label: str
    source_span: JPSourceSpan
    source_text: str
    references: tuple[JPCommencementScopeReference, ...]
    complete: bool
    nested_references: tuple[JPCommencementNestedReference, ...] = ()
    rule_id: str = "japan.commencement.numbered_scope.v1"

    def __post_init__(self) -> None:
        if type(self.item_label) is not str or not self.item_label.strip():
            raise ValueError("JPCommencementScope.item_label must be non-empty text")
        if type(self.source_span) is not JPSourceSpan:
            raise TypeError("JPCommencementScope.source_span must be JPSourceSpan")
        if type(self.source_text) is not str or not self.source_text.strip():
            raise ValueError("JPCommencementScope.source_text must be non-empty text")
        if type(self.complete) is not bool:
            raise TypeError("JPCommencementScope.complete must be boolean")
        references = tuple(self.references)
        if not all(isinstance(item, JPCommencementScopeReference) for item in references):
            raise TypeError("JPCommencementScope.references must contain typed references")
        if not references:
            raise ValueError("JPCommencementScope.references must be non-empty")
        object.__setattr__(self, "references", references)
        nested_references = tuple(self.nested_references)
        if not all(
            isinstance(item, JPCommencementNestedReference)
            for item in nested_references
        ):
            raise TypeError(
                "JPCommencementScope.nested_references must contain typed references"
            )
        object.__setattr__(self, "nested_references", nested_references)

    def as_dict(self) -> dict[str, object]:
        return {
            "item_label": self.item_label,
            "source_text": self.source_text,
            "source_unit_id": self.source_span.unit_id,
            "source_char_start": self.source_span.char_start,
            "source_char_end": self.source_span.char_end,
            "references": [item.as_dict() for item in self.references],
            "nested_references": [item.as_dict() for item in self.nested_references],
            "complete": self.complete,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPCommencementSourceFact:
    kind: str
    effective_date: date | None
    source_span: JPSourceSpan
    source_text: str
    duration_value: int | None = None
    duration_unit: str = ""
    appointed_by: str = ""
    dependency_hint: str = ""
    normalization_rule_id: str = ""
    scope: JPCommencementScope | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "effective_date": (
                self.effective_date.isoformat() if self.effective_date else ""
            ),
            "source_span": {
                "unit_id": self.source_span.unit_id,
                "char_start": self.source_span.char_start,
                "char_end": self.source_span.char_end,
            },
            "source_text": self.source_text,
            "duration_value": self.duration_value,
            "duration_unit": self.duration_unit,
            "appointed_by": self.appointed_by,
            "dependency_hint": self.dependency_hint,
            "normalization_rule_id": self.normalization_rule_id,
            "scope": self.scope.as_dict() if self.scope is not None else None,
        }


@dataclass(frozen=True, slots=True)
class JPCommencementParse:
    manifestation_id: str
    facts: tuple[JPCommencementSourceFact, ...]


@dataclass(frozen=True, slots=True)
class JPAppointingInstrumentWitness:
    """Source-backed witness for a delegated commencement date."""

    instrument_id: str
    source_locator: str
    source_digest: str
    appointed_by: str
    effective_date: date

    def __post_init__(self) -> None:
        for name in ("instrument_id", "source_locator", "source_digest", "appointed_by"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPAppointingInstrumentWitness.{name} must be non-empty")

    def as_dict(self) -> dict[str, object]:
        return {
            "instrument_id": self.instrument_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "appointed_by": self.appointed_by,
            "effective_date": self.effective_date.isoformat(),
        }


def promote_japan_external_source_evidence_to_appointed_witness(
    archived: JPArchivedExternalSourcePageSet,
    record: JPExternalSourceEvidenceRecord,
    *,
    expected_subject_id: str,
    expected_instrument_id: str = "",
) -> StageResult[JPAppointingInstrumentWitness | None]:
    """Promote one readback-verified Gazette record to a typed witness.

    The evidence record is still source-plane data.  This seam is the explicit
    promotion boundary: it rechecks the exact archived page-set commitment,
    subject, page identity, and instrument binding before constructing the
    witness consumed by commencement admission.  It never selects a temporal
    branch or changes an assessment by itself.
    """

    if not isinstance(archived, JPArchivedExternalSourcePageSet):
        raise TypeError("archived must be exactly JPArchivedExternalSourcePageSet")
    if not isinstance(record, JPExternalSourceEvidenceRecord):
        raise TypeError("record must be exactly JPExternalSourceEvidenceRecord")
    for name, value in (
        ("expected_subject_id", expected_subject_id),
        ("expected_instrument_id", expected_instrument_id),
    ):
        if type(value) is not str:
            raise TypeError(f"{name} must be text")
    residuals: list[Residual] = []
    subject_id = archived.page_set.subject_id
    if archived.page_set.disposition != "complete":
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_set_incomplete",
                reason="appointed witness promotion requires a complete archived page set",
                scope=expected_subject_id,
                source_unit_id=archived.receipt_locator,
                text=archived.page_set.detail[:400],
                blocking=True,
            )
        )
    if subject_id != expected_subject_id or record.subject_id != expected_subject_id:
        residuals.append(
            Residual(
                kind="japan_external_temporal_subject_mismatch",
                reason="readback evidence and requested subject do not agree",
                scope=expected_subject_id,
                source_unit_id=archived.receipt_locator,
                text=(
                    f"page_set={subject_id}; record={record.subject_id}; "
                    f"requested={expected_subject_id}"
                )[:400],
                blocking=True,
            )
        )
    if expected_instrument_id and record.instrument_id != expected_instrument_id:
        residuals.append(
            Residual(
                kind="japan_external_temporal_instrument_mismatch",
                reason="readback evidence names a different appointing instrument",
                scope=expected_subject_id,
                source_unit_id=record.instrument_binding.locator,
                text=(
                    f"expected={expected_instrument_id}; actual={record.instrument_id}"
                )[:400],
                blocking=True,
            )
        )
    if record.page_set_digest != archived.page_set.digest:
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_set_digest_mismatch",
                reason="readback evidence is bound to a different page-set commitment",
                scope=expected_subject_id,
                source_unit_id=record.page_set_receipt_locator,
                text=(
                    f"archived={archived.page_set.digest}; "
                    f"record={record.page_set_digest}"
                )[:400],
                blocking=True,
            )
        )
    if record.source_policy_status != archived.source_policy_status:
        residuals.append(
            Residual(
                kind="japan_external_temporal_source_policy_mismatch",
                reason="evidence and archived page-set policy statuses disagree",
                scope=expected_subject_id,
                source_unit_id=record.page_set_receipt_locator,
                text=(
                    f"archived={archived.source_policy_status}; "
                    f"record={record.source_policy_status}"
                )[:400],
                blocking=True,
            )
        )
    binding = record.instrument_binding
    page = archived.page(record.layout_page_number)
    if (
        page is None
        or page.locator != binding.locator
        or page.digest != binding.page_digest
        or binding.page_set_digest != archived.page_set.digest
    ):
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_identity_mismatch",
                reason=(
                    "appointing witness binding does not identify the same archived "
                    "page and page-set commitment"
                ),
                scope=expected_subject_id,
                source_unit_id=binding.locator,
                text=(
                    f"page={page!r}; binding_locator={binding.locator}; "
                    f"binding_digest={binding.page_digest}"
                )[:400],
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_appointed_witness_promotion",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    witness = JPAppointingInstrumentWitness(
        instrument_id=record.instrument_id,
        source_locator=binding.locator,
        source_digest=binding.page_digest,
        appointed_by=record.appointed_by,
        effective_date=record.effective_date,
    )
    return StageResult(
        value=witness,
        coverage=CoverageCertificate(
            unit="japan_external_appointed_witness_promotion",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def admit_external_evidence_appointed_branch(
    assessment: JPTemporalAssessment,
    archived: JPArchivedExternalSourcePageSet,
    record: JPExternalSourceEvidenceRecord,
    *,
    branch_id: str,
    expected_subject_id: str,
    expected_instrument_id: str = "",
) -> StageResult[JPTemporalAssessment]:
    """Compose evidence promotion with one appointed-branch admission.

    This is deliberately branch-local: the returned assessment retains every
    competing source branch and its residual receipt.  The page-set/evidence
    validator runs first; no branch status changes when that proof fails.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    if type(branch_id) is not str or not branch_id.strip():
        raise ValueError("branch_id must be non-empty text")
    promoted = promote_japan_external_source_evidence_to_appointed_witness(
        archived,
        record,
        expected_subject_id=expected_subject_id,
        expected_instrument_id=expected_instrument_id,
    )
    if promoted.value is None:
        return StageResult(
            value=assessment,
            residuals=promoted.residuals,
            coverage=CoverageCertificate(
                unit=JAPAN_EXTERNAL_APPOINTED_BRANCH_ADMISSION_RULE_ID,
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    admitted = admit_appointed_commencement(
        assessment,
        promoted.value,
        branch_id=branch_id,
    )
    admitted_value = replace(
        admitted.value,
        rule=assessment.rule,
        branch_selection=assessment.branch_selection,
    )
    residuals = (*promoted.residuals, *admitted.residuals)
    return StageResult(
        value=admitted_value,
        residuals=residuals,
        coverage=CoverageCertificate(
            unit=JAPAN_EXTERNAL_APPOINTED_BRANCH_ADMISSION_RULE_ID,
            total=1,
            owned=1 if not residuals else 0,
            residual=1 if residuals else 0,
            totality_claimed=True,
        ),
    )


def admit_external_appointing_instrument(
    page_set: JPExternalSourcePageSet,
    binding: JPExternalSourceSpanBinding,
    *,
    subject_witness: JPExternalSourceSubjectWitness | None = None,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
    effective_date: date,
) -> StageResult[JPAppointingInstrumentWitness | None]:
    """Promote an exact external page/span account to a temporal witness.

    The page-set and span carriers are source/evidence objects.  This seam is
    the deliberate promotion boundary to the commencement witness consumed by
    :func:`admit_appointed_commencement`: it requires a complete ordered page
    set, the binding's commitment to that exact set, an exact subject match,
    and page-local locator/digest agreement.  The effective date is supplied
    by a typed source adjudicator; this function never parses legal meaning
    from the extracted text.
    """

    if not isinstance(page_set, JPExternalSourcePageSet):
        raise TypeError("page_set must be JPExternalSourcePageSet")
    if not isinstance(binding, JPExternalSourceSpanBinding):
        raise TypeError("binding must be JPExternalSourceSpanBinding")
    for name, value in (
        ("instrument_id", instrument_id),
        ("subject_id", subject_id),
        ("appointed_by", appointed_by),
    ):
        if type(value) is not str or not value.strip():
            raise ValueError(f"{name} must be non-empty text")
    if type(effective_date) is not date:
        raise TypeError("effective_date must be a datetime.date")

    residuals: list[Residual] = []
    if subject_witness is None:
        residuals.append(
            Residual(
                kind="japan_external_temporal_subject_witness_missing",
                reason=(
                    "a caller-declared page-set subject is not enough for a "
                    "temporal witness; an independent exact subject span is required"
                ),
                scope=subject_id,
                source_unit_id=page_set.artifact_id,
                text=subject_id,
                blocking=True,
            )
        )
    elif subject_witness.subject_id != subject_id:
        residuals.append(
            Residual(
                kind="japan_external_temporal_subject_witness_mismatch",
                reason="independent subject witness does not match requested subject",
                scope=subject_id,
                source_unit_id=subject_witness.binding.locator,
                text=(
                    f"witness={subject_witness.subject_id}; requested={subject_id}"
                )[:400],
                blocking=True,
            )
        )
    else:
        witness_binding = subject_witness.binding
        if witness_binding.page_set_digest != page_set.digest:
            residuals.append(
                Residual(
                    kind="japan_external_temporal_subject_witness_page_set_mismatch",
                    reason=(
                        "independent subject evidence was bound to a different "
                        "ordered page-set commitment"
                    ),
                    scope=subject_id,
                    source_unit_id=witness_binding.locator,
                    text=(
                        f"witness={witness_binding.page_set_digest}; "
                        f"page_set={page_set.digest}"
                    )[:400],
                    blocking=True,
                )
            )
        witness_page = next(
            (
                item
                for item in page_set.pages
                if item.page_number == witness_binding.page_number
            ),
            None,
        )
        if (
            witness_page is None
            or witness_page.locator != witness_binding.locator
            or witness_page.digest != witness_binding.page_digest
        ):
            residuals.append(
                Residual(
                    kind="japan_external_temporal_subject_witness_page_mismatch",
                    reason=(
                        "independent subject evidence does not identify the same "
                        "page locator and digest as the ordered source set"
                    ),
                    scope=subject_id,
                    source_unit_id=witness_binding.locator,
                    text=(
                        f"page={witness_page!r}; locator={witness_binding.locator}; "
                        f"digest={witness_binding.page_digest}"
                    )[:400],
                    blocking=True,
                )
            )
    if page_set.disposition != "complete":
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_set_incomplete",
                reason=(
                    "an appointed commencement witness requires every declared "
                    "publisher page in order"
                ),
                scope=subject_id,
                source_unit_id=page_set.artifact_id,
                text=page_set.detail[:400],
                blocking=True,
            )
        )
    if binding.page_set_digest != page_set.digest:
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_set_digest_mismatch",
                reason=(
                    "the text span was bound to a different ordered page-set "
                    "commitment"
                ),
                scope=subject_id,
                source_unit_id=binding.locator,
                text=(
                    f"binding={binding.page_set_digest}; "
                    f"page_set={page_set.digest}"
                )[:400],
                blocking=True,
            )
        )
    if page_set.subject_id != subject_id or binding.subject_id != subject_id:
        residuals.append(
            Residual(
                kind="japan_external_temporal_subject_mismatch",
                reason=(
                    "the external commencement witness subject does not match "
                    "the requested amending work"
                ),
                scope=subject_id,
                source_unit_id=binding.locator,
                text=(
                    f"page_set={page_set.subject_id}; binding={binding.subject_id}; "
                    f"requested={subject_id}"
                )[:400],
                blocking=True,
            )
        )
    page = next(
        (item for item in page_set.pages if item.page_number == binding.page_number),
        None,
    )
    if page is None or page.locator != binding.locator or page.digest != binding.page_digest:
        residuals.append(
            Residual(
                kind="japan_external_temporal_page_identity_mismatch",
                reason=(
                    "the temporal text span does not identify the same page "
                    "locator and digest carried by the ordered source set"
                ),
                scope=subject_id,
                source_unit_id=binding.locator,
                text=(
                    f"page={page!r}; binding_locator={binding.locator}; "
                    f"binding_digest={binding.page_digest}"
                )[:400],
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_appointing_instrument_witness",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )

    witness = JPAppointingInstrumentWitness(
        instrument_id=instrument_id,
        source_locator=binding.locator,
        source_digest=binding.page_digest,
        appointed_by=appointed_by,
        effective_date=effective_date,
    )
    return StageResult(
        value=witness,
        coverage=CoverageCertificate(
            unit="japan_external_appointing_instrument_witness",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def parse_external_appointing_instrument(
    page_set: JPExternalSourcePageSet,
    binding: JPExternalSourceSpanBinding,
    *,
    subject_witness: JPExternalSourceSubjectWitness | None = None,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
) -> StageResult[JPAppointingInstrumentWitness | None]:
    """Parse one exact date-setting instrument clause before admission.

    This parser owns only the narrow publisher construction
    ``施行期日 ... 令和...年...月...日 ... とする``.  It refuses a span with
    zero or multiple Japanese-era dates and never searches outside the
    already-bound page-local text.  The resulting date is still admitted only
    through :func:`admit_external_appointing_instrument`, which checks the
    page-set/subject proof independently.
    """

    if not isinstance(binding, JPExternalSourceSpanBinding):
        raise TypeError("binding must be JPExternalSourceSpanBinding")
    text = binding.text
    residuals: list[Residual] = []
    if "施行期日" not in text or "とする" not in text:
        residuals.append(
            Residual(
                kind="japan_external_temporal_date_phrase_unresolved",
                reason=(
                    "the page-local witness does not contain the supported "
                    "date-setting instrument construction"
                ),
                scope=subject_id,
                source_unit_id=binding.locator,
                char_start=binding.char_start,
                char_end=binding.char_end,
                text=text[:400],
                blocking=True,
            )
        )
    matches = tuple(_JP_DATE_RE.finditer(text))
    if len(matches) != 1:
        residuals.append(
            Residual(
                kind="japan_external_temporal_date_count_unresolved",
                reason=(
                    "the date-setting page span must contain exactly one "
                    "Japanese-era date"
                ),
                scope=subject_id,
                source_unit_id=binding.locator,
                char_start=binding.char_start,
                char_end=binding.char_end,
                text=text[:400],
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_appointing_instrument_parse",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    parsed_date = _parse_era_date(matches[0])
    if parsed_date is None:
        residual = Residual(
            kind="japan_external_temporal_date_parse_unresolved",
            reason="the Japanese-era date in the page-local instrument span is invalid",
            scope=subject_id,
            source_unit_id=binding.locator,
            char_start=binding.char_start,
            char_end=binding.char_end,
            text=text[:400],
            blocking=True,
        )
        return StageResult(
            value=None,
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_external_appointing_instrument_parse",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    admitted = admit_external_appointing_instrument(
        page_set,
        binding,
        subject_witness=subject_witness,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
        effective_date=parsed_date,
    )
    return StageResult(
        value=admitted.value,
        residuals=admitted.residuals,
        coverage=CoverageCertificate(
            unit="japan_external_appointing_instrument_parse",
            total=1,
            owned=1 if admitted.value is not None else 0,
            residual=0 if admitted.value is not None else 1,
            totality_claimed=True,
        ),
    )


def parse_external_appointing_instrument_from_layout(
    page_set: JPExternalSourcePageSet,
    layout: "JPAttachmentLayoutObservation",
    *,
    line_number: int,
    subject_witness: JPExternalSourceSubjectWitness | None = None,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
    expected_text: str | None = None,
) -> StageResult[JPAppointingInstrumentWitness | None]:
    """Parse and admit one appointing instrument from a geometry-bound line.

    PDF text extraction can interleave columns, especially for vertical
    Gazette pages.  This composition seam requires the caller to provide the
    typed geometry observation and line number first; the layout adapter then
    binds the exact page-local span before the narrow date parser runs.  A
    failed geometry binding remains a blocking residual and never falls back to
    whole-page text search.
    """

    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation
    from lawvm.japan.external_sources import bind_japan_external_source_layout_line

    if not isinstance(layout, JPAttachmentLayoutObservation):
        raise TypeError("layout must be JPAttachmentLayoutObservation")
    binding = bind_japan_external_source_layout_line(
        page_set,
        layout,
        line_number=line_number,
        expected_text=expected_text,
    )
    if binding.value is None:
        return StageResult(
            value=None,
            residuals=binding.residuals,
            coverage=CoverageCertificate(
                unit="japan_external_appointing_instrument_layout_parse",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    parsed = parse_external_appointing_instrument(
        page_set,
        binding.value,
        subject_witness=subject_witness,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
    )
    return StageResult(
        value=parsed.value,
        residuals=parsed.residuals,
        coverage=CoverageCertificate(
            unit="japan_external_appointing_instrument_layout_parse",
            total=1,
            owned=1 if parsed.value is not None else 0,
            residual=0 if parsed.value is not None else 1,
            totality_claimed=True,
        ),
    )


def parse_external_appointing_instrument_from_layout_lines(
    page_set: JPExternalSourcePageSet,
    layout: "JPAttachmentLayoutObservation",
    *,
    line_numbers: tuple[int, ...],
    subject_witness: JPExternalSourceSubjectWitness | None = None,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
    expected_texts: tuple[str, ...] | None = None,
) -> StageResult[JPAppointingInstrumentWitness | None]:
    """Parse one date-setting clause split across ordered geometry lines.

    The geometry binder owns the line selection and exact page identity.  This
    wrapper only passes its joined typed binding to the same narrow parser used
    by the single-line path; it never scans the page or invents line order.
    """

    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

    if not isinstance(layout, JPAttachmentLayoutObservation):
        raise TypeError("layout must be JPAttachmentLayoutObservation")
    binding = bind_japan_external_source_layout_lines(
        page_set,
        layout,
        line_numbers=line_numbers,
        expected_texts=expected_texts,
    )
    if binding.value is None:
        return StageResult(
            value=None,
            residuals=binding.residuals,
            coverage=CoverageCertificate(
                unit="japan_external_appointing_instrument_layout_lines_parse",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    parsed = parse_external_appointing_instrument(
        page_set,
        binding.value,
        subject_witness=subject_witness,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
    )
    return StageResult(
        value=parsed.value,
        residuals=parsed.residuals,
        coverage=CoverageCertificate(
            unit="japan_external_appointing_instrument_layout_lines_parse",
            total=1,
            owned=1 if parsed.value is not None else 0,
            residual=0 if parsed.value is not None else 1,
            totality_claimed=True,
        ),
    )


@dataclass(frozen=True, slots=True)
class JPCommencementBranchWitness:
    """Source-backed witness for one non-delegated commencement branch."""

    witness_id: str
    source_locator: str
    source_digest: str
    effective_date: date

    def __post_init__(self) -> None:
        for name in ("witness_id", "source_locator", "source_digest"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPCommencementBranchWitness.{name} must be non-empty")

    def as_dict(self) -> dict[str, object]:
        return {
            "witness_id": self.witness_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "effective_date": self.effective_date.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class JPDependentCommencementWitness:
    """Source-backed witness for a date dependent on another law."""

    dependency_id: str
    source_locator: str
    source_digest: str
    effective_date: date

    def __post_init__(self) -> None:
        values = (
            ("dependency_id", self.dependency_id),
            ("source_locator", self.source_locator),
            ("source_digest", self.source_digest),
        )
        for name, value in values:
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPDependentCommencementWitness.{name} must be non-empty"
                )

    def as_dict(self) -> dict[str, object]:
        return {
            "dependency_id": self.dependency_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "effective_date": self.effective_date.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class JPTemporalBranch:
    """One candidate temporal branch kept separate from source order."""

    branch_id: str
    kind: str
    effective_date: date | None
    source_fact: JPCommencementSourceFact
    status: str
    dependency: str = ""
    witness_source_locator: str = ""
    witness_source_digest: str = ""

    def __post_init__(self) -> None:
        if not self.branch_id.strip():
            raise ValueError("JPTemporalBranch.branch_id must be non-empty")
        if self.status not in {"admitted", "pending", "unresolved"}:
            raise ValueError("JPTemporalBranch.status is invalid")
        if bool(self.witness_source_locator) != bool(self.witness_source_digest):
            raise ValueError(
                "temporal branch witness locator and digest must be supplied together"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "branch_id": self.branch_id,
            "kind": self.kind,
            "effective_date": (
                self.effective_date.isoformat() if self.effective_date else ""
            ),
            "source_fact_kind": self.source_fact.kind,
            "source_unit_id": self.source_fact.source_span.unit_id,
            "status": self.status,
            "dependency": self.dependency,
            "witness_source_locator": self.witness_source_locator,
            "witness_source_digest": self.witness_source_digest,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPTemporalAssessment:
    revision_id: str
    rule: JPCommencementRule
    admitted_for_replay: bool
    coordinate_only: bool
    source_facts: tuple[JPCommencementSourceFact, ...] = ()
    branches: tuple[JPTemporalBranch, ...] = ()
    branch_selection: str = "single"
    applicable_branch_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        branches = tuple(self.branches)
        source_facts = tuple(self.source_facts)
        applicable = tuple(self.applicable_branch_ids)
        if not all(isinstance(item, JPTemporalBranch) for item in branches):
            raise TypeError("JPTemporalAssessment.branches must contain typed branches")
        if not all(isinstance(item, JPCommencementSourceFact) for item in source_facts):
            raise TypeError("JPTemporalAssessment.source_facts must contain typed facts")
        if any(type(item) is not str or not item.strip() for item in applicable):
            raise ValueError(
                "JPTemporalAssessment.applicable_branch_ids must contain non-empty IDs"
            )
        if len(set(applicable)) != len(applicable):
            raise ValueError(
                "JPTemporalAssessment.applicable_branch_ids must be unique"
            )
        branch_ids = {item.branch_id for item in branches}
        if not set(applicable).issubset(branch_ids):
            raise ValueError(
                "JPTemporalAssessment.applicable_branch_ids must name existing branches"
            )
        object.__setattr__(self, "branches", branches)
        object.__setattr__(self, "source_facts", source_facts)
        object.__setattr__(self, "applicable_branch_ids", applicable)

    def as_dict(self) -> dict[str, object]:
        return {
            "revision_id": self.revision_id,
            "rule_kind": self.rule.kind,
            "effective_date": (
                self.rule.effective_date.isoformat()
                if self.rule.effective_date
                else ""
            ),
            "admitted_for_replay": self.admitted_for_replay,
            "coordinate_only": self.coordinate_only,
            "branch_selection": self.branch_selection,
            "applicable_branch_ids": list(self.applicable_branch_ids),
            "source_facts": [fact.as_dict() for fact in self.source_facts],
            "branches": [branch.as_dict() for branch in self.branches],
        }


def temporal_branch_for_operation(
    assessment: JPTemporalAssessment,
) -> JPTemporalBranch | None:
    """Return the one branch authorized for this operation-local assessment.

    A scoped assessment may retain competing source branches while naming one
    exact branch for a clause.  The unscoped path preserves the historical
    rule: only a globally admitted single branch is eligible.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    if assessment.applicable_branch_ids:
        if len(assessment.applicable_branch_ids) != 1:
            return None
        branch_id = assessment.applicable_branch_ids[0]
        branch = next(
            (item for item in assessment.branches if item.branch_id == branch_id),
            None,
        )
        return branch if branch is not None and branch.status == "admitted" else None
    if not assessment.admitted_for_replay or assessment.coordinate_only:
        return None
    if len(assessment.branches) != 1:
        return None
    branch = assessment.branches[0]
    return branch if branch.status == "admitted" else None


def temporal_admitted_for_operation(assessment: JPTemporalAssessment) -> bool:
    """Whether one exact operation may consume the assessment's date."""

    return temporal_branch_for_operation(assessment) is not None


def temporal_effective_date_for_operation(
    assessment: JPTemporalAssessment,
) -> date | None:
    """Return the date owned by the exact operation-local branch.

    A scoped assessment deliberately retains a global ``multiple_source_facts``
    rule whose effective date is empty.  Lowering must consume the selected
    branch's admitted date instead of reaching back to that aggregate rule.
    When no branch is operation-admitted, a non-empty aggregate rule date is
    retained only as a coordinate for legacy/direct replay diagnostics; the
    lowering temporal residual still blocks the production authorization
    path.  It is never a substitute for branch admission.
    """

    branch = temporal_branch_for_operation(assessment)
    if branch is not None:
        return branch.effective_date or assessment.rule.effective_date
    return assessment.rule.effective_date


def assess_revision_commencement(
    revision: JPRevisionRecord,
    source: JPCommencementParse | None = None,
) -> StageResult[JPTemporalAssessment]:
    """Classify metadata without treating an e-Gov date as legal proof.

    A fixed enforcement date is a useful coordinate for an observed
    checkpoint, but source replay remains blocked until the enactment's
    commencement provision (or an admitted appointing instrument) is sourced.
    """

    if source is not None and source.facts:
        if len(source.facts) > 1:
            # A single enactment may contain a general commencement rule plus
            # staged provisions.  Source order is not legal precedence, so do
            # not silently select the first fact.  Keep every fact attached to
            # the assessment and require a later typed dependency/savings
            # resolution to split the temporal branches.
            rule = JPCommencementRule(
                kind="multiple_source_facts",
                effective_date=None,
                source_text="; ".join(fact.source_text for fact in source.facts)[:400],
            )
            residual = Residual(
                kind="japan_commencement_multiple_facts_unresolved",
                reason=(
                    "more than one source commencement fact was found; "
                    "source order cannot choose a single replay date"
                ),
                scope=revision.revision_id.raw,
                text=rule.source_text,
                blocking=True,
            )
            return _result(
                revision,
                rule,
                False,
                True,
                residual,
                source_facts=source.facts,
                branches=_branches_for_facts(revision, source.facts),
                branch_selection="multiple_unresolved",
            )
        fact = source.facts[0]
        source_effective = fact.effective_date
        if source_effective is None and fact.kind == "promulgation_day":
            source_effective = _parse_date(revision.amendment_promulgate_date)
        if source_effective is None and fact.kind == "elapsed_time":
            source_effective = _elapsed_date(
                _parse_date(revision.amendment_promulgate_date), fact
            )
        if fact.kind in {"promulgation_day", "fixed_date", "elapsed_time"}:
            if source_effective is not None:
                rule = JPCommencementRule(
                    kind=fact.kind,
                    effective_date=source_effective,
                    source_text=fact.source_text,
                    appointed_by=fact.appointed_by,
                )
                # Parsing a commencement clause identifies a candidate date,
                # but the source parser is not itself the exact-subject
                # admission witness.  Keep the branch coordinate-only until
                # a caller supplies a digest/locator witness through
                # ``admit_commencement_branch``.  This prevents a source
                # sentence from silently becoming legal-state authority merely
                # because it was the only fact found in one manifestation.
                residual = Residual(
                    kind="japan_commencement_branch_witness_missing",
                    reason=(
                        "fixed/promulgation/elapsed commencement candidate "
                        "requires an exact source branch witness before replay"
                    ),
                    scope=revision.revision_id.raw,
                    source_unit_id=fact.source_span.unit_id,
                    char_start=fact.source_span.char_start,
                    char_end=fact.source_span.char_end,
                    text=fact.source_text,
                    blocking=True,
                )
                return _result(
                    revision,
                    rule,
                    False,
                    True,
                    residual,
                    source_facts=source.facts,
                )
        rule = JPCommencementRule(
            kind=fact.kind,
            effective_date=source_effective,
            source_text=fact.source_text,
            appointed_by=fact.appointed_by,
        )
        residual = Residual(
            kind="japan_commencement_source_fact_pending",
            reason="source commencement fact is staged or appointed and needs its dependent witness",
            scope=revision.revision_id.raw,
            text=fact.source_text,
            source_unit_id=fact.source_span.unit_id,
            char_start=fact.source_span.char_start,
            char_end=fact.source_span.char_end,
            blocking=True,
        )
        return _result(
            revision, rule, False, True, residual, source_facts=source.facts
        )
    if revision.amendment_enforcement_comment:
        rule = JPCommencementRule(
            kind="comment_or_appointed_unresolved",
            effective_date=_parse_date(revision.amendment_enforcement_date),
            source_text=revision.amendment_enforcement_comment,
            appointed_by="",
        )
        residual = Residual(
            kind="japan_commencement_rule_unresolved",
            reason="e-Gov carries a commencement comment that requires the source instrument",
            scope=revision.revision_id.raw,
            text=revision.amendment_enforcement_comment,
            blocking=True,
        )
        return _result(revision, rule, False, True, residual)
    if revision.amendment_scheduled_enforcement_date:
        rule = JPCommencementRule(
            kind="scheduled_date_pending",
            effective_date=_parse_date(revision.amendment_scheduled_enforcement_date),
            source_text=revision.amendment_scheduled_enforcement_date,
        )
        residual = Residual(
            kind="japan_commencement_appointed_date_pending",
            reason="scheduled commencement requires the appointing source witness",
            scope=revision.revision_id.raw,
            text=revision.amendment_scheduled_enforcement_date,
            blocking=True,
        )
        return _result(revision, rule, False, True, residual)
    if revision.amendment_enforcement_date:
        rule = JPCommencementRule(
            kind="egov_fixed_coordinate",
            effective_date=_parse_date(revision.amendment_enforcement_date),
            source_text=revision.amendment_enforcement_date,
        )
        residual = Residual(
            kind="japan_commencement_source_proof_missing",
            reason=(
                "e-Gov enforcement metadata supplies a checkpoint coordinate, "
                "not an admitted enactment commencement proof"
            ),
            scope=revision.revision_id.raw,
            text=revision.amendment_enforcement_date,
            blocking=True,
        )
        return _result(revision, rule, False, True, residual)
    rule = JPCommencementRule(
        kind="effective_date_unresolved",
        effective_date=revision.revision_id.effective_date,
        source_text=revision.revision_id.raw,
    )
    residual = Residual(
        kind="japan_commencement_date_unresolved",
        reason="revision has no typed enforcement or scheduled commencement date",
        scope=revision.revision_id.raw,
        blocking=True,
    )
    return _result(revision, rule, False, True, residual)


def _result(
    revision: JPRevisionRecord,
    rule: JPCommencementRule,
    admitted: bool,
    coordinate_only: bool,
    residual: Residual | None,
    *,
    source_facts: tuple[JPCommencementSourceFact, ...] = (),
    branches: tuple[JPTemporalBranch, ...] = (),
    branch_selection: str = "single",
) -> StageResult[JPTemporalAssessment]:
    resolved_branches = branches or _branches_for_facts(revision, source_facts, rule=rule, admitted=admitted)
    return StageResult(
        value=JPTemporalAssessment(
            revision_id=revision.revision_id.raw,
            rule=rule,
            admitted_for_replay=admitted,
            coordinate_only=coordinate_only,
            source_facts=source_facts,
            branches=resolved_branches,
            branch_selection=branch_selection,
        ),
        residuals=(residual,) if residual is not None else (),
        coverage=CoverageCertificate(
            unit="japan_commencement_facts",
            total=1,
            owned=1 if residual is None else 0,
            residual=0 if residual is None else 1,
            totality_claimed=True,
        ),
    )


def _branches_for_facts(
    revision: JPRevisionRecord,
    facts: tuple[JPCommencementSourceFact, ...],
    *,
    rule: JPCommencementRule | None = None,
    admitted: bool = False,
) -> tuple[JPTemporalBranch, ...]:
    """Build source-order-independent branch carriers for commencement facts."""
    branches: list[JPTemporalBranch] = []
    promulgation = _parse_date(revision.amendment_promulgate_date)
    for fact in facts:
        effective = fact.effective_date
        if effective is None and fact.kind == "promulgation_day":
            effective = promulgation
        elif effective is None and fact.kind == "elapsed_time":
            effective = _elapsed_date(promulgation, fact)
        branch_admitted = admitted and len(facts) == 1 and effective is not None
        branch_key = "|".join(
            (
                revision.revision_id.raw,
                fact.kind,
                fact.appointed_by,
                fact.dependency_hint,
                fact.source_span.unit_id,
                str(fact.source_span.char_start),
                str(fact.source_span.char_end),
                fact.source_text,
            )
        )
        branch_id = "jp-temporal:" + hashlib.sha256(
            branch_key.encode("utf-8")
        ).hexdigest()[:24]
        branches.append(
            JPTemporalBranch(
                branch_id=branch_id,
                # Branch identity is owned by the source fact, not by the
                # assessment-level ``multiple_source_facts`` summary rule.
                kind=fact.kind,
                effective_date=effective,
                source_fact=fact,
                status="admitted" if branch_admitted else "pending",
                dependency=fact.dependency_hint or fact.appointed_by,
            )
        )
    return tuple(branches)


def admit_appointed_commencement(
    assessment: JPTemporalAssessment,
    witness: JPAppointingInstrumentWitness,
    *,
    branch_id: str,
) -> StageResult[JPTemporalAssessment]:
    """Admit exactly one appointed branch from an independent source witness."""
    branch = next((item for item in assessment.branches if item.branch_id == branch_id), None)
    if branch is None:
        residual = Residual(
            kind="japan_temporal_branch_missing",
            reason="appointing witness names no branch in the temporal assessment",
            scope=assessment.revision_id,
            text=branch_id,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if branch.source_fact.kind != "appointed_date":
        residual = Residual(
            kind="japan_temporal_branch_kind_mismatch",
            reason="appointing instrument can only resolve an appointed-date branch",
            scope=assessment.revision_id,
            text=branch.source_fact.source_text,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if branch.source_fact.appointed_by != witness.appointed_by:
        residual = Residual(
            kind="japan_temporal_appointing_authority_mismatch",
            reason="appointing instrument authority does not match source commencement fact",
            scope=assessment.revision_id,
            text=f"{branch.source_fact.appointed_by} != {witness.appointed_by}",
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    updated_branch = JPTemporalBranch(
        branch_id=branch.branch_id,
        kind="appointed_date",
        effective_date=witness.effective_date,
        source_fact=branch.source_fact,
        status="admitted",
        dependency=witness.instrument_id,
        witness_source_locator=witness.source_locator,
        witness_source_digest=witness.source_digest,
    )
    branches = tuple(
        updated_branch if item.branch_id == branch_id else item
        for item in assessment.branches
    )
    competing = tuple(item for item in branches if item.status != "admitted")
    admitted_for_replay = not competing
    residual = (
        Residual(
            kind="japan_temporal_competing_branches_unresolved",
            reason=(
                "the appointing witness resolved one branch, but other source "
                "commencement branches remain pending"
            ),
            scope=assessment.revision_id,
            text="; ".join(item.branch_id for item in competing),
            blocking=True,
        )
        if competing
        else None
    )
    updated = JPTemporalAssessment(
        revision_id=assessment.revision_id,
        rule=JPCommencementRule(
            kind="appointed_date",
            effective_date=witness.effective_date,
            source_text=branch.source_fact.source_text,
            appointed_by=witness.appointed_by,
        ),
        admitted_for_replay=admitted_for_replay,
        coordinate_only=not admitted_for_replay,
        source_facts=assessment.source_facts,
        branches=branches,
        branch_selection=(
            "admitted_source_witness"
            if admitted_for_replay
            else "admitted_branch_pending_competitors"
        ),
    )
    return StageResult(
        value=updated,
        residuals=(residual,) if residual is not None else (),
        coverage=CoverageCertificate(
            unit="japan_commencement_appointing_witness",
            total=1,
            owned=1 if admitted_for_replay else 0,
            residual=0 if admitted_for_replay else 1,
            totality_claimed=True,
        ),
    )


def admit_external_appointing_branch(
    assessment: JPTemporalAssessment,
    page_set: JPExternalSourcePageSet,
    binding: JPExternalSourceSpanBinding,
    *,
    branch_id: str,
    subject_witness: JPExternalSourceSubjectWitness | None = None,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
    effective_date: date,
) -> StageResult[JPTemporalAssessment]:
    """Compose exact page/span admission with appointed-branch admission.

    The source page set and binding are admitted first.  Only their typed
    witness can then resolve the named temporal branch.  This function never
    extracts a date from page text; ``effective_date`` is an adjudicated,
    typed source fact that must agree with the source-bound witness.  If the
    assessment contains competing branches, the selected branch is retained
    but the competing-branch residual remains blocking.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    external = admit_external_appointing_instrument(
        page_set,
        binding,
        subject_witness=subject_witness,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
        effective_date=effective_date,
    )
    if external.value is None:
        return StageResult(
            value=assessment,
            residuals=external.residuals,
            coverage=CoverageCertificate(
                unit="japan_temporal_external_branch_admission",
                total=2,
                owned=0,
                residual=2,
                totality_claimed=True,
            ),
        )
    branch_result = admit_appointed_commencement(
        assessment,
        external.value,
        branch_id=branch_id,
    )
    residuals = (*external.residuals, *branch_result.residuals)
    return StageResult(
        value=branch_result.value,
        residuals=residuals,
        coverage=CoverageCertificate(
            unit="japan_temporal_external_branch_admission",
            total=2,
            owned=2 if not residuals else 1,
            residual=0 if not residuals else 1,
            totality_claimed=True,
        ),
    )


def admit_commencement_branch(
    assessment: JPTemporalAssessment,
    witness: JPCommencementBranchWitness,
    *,
    branch_id: str,
) -> StageResult[JPTemporalAssessment]:
    """Admit one fixed/elapsed/promulgation branch with an exact witness.

    Multiple source facts are retained as separate branches.  Resolving one
    branch never authorizes replay while another branch is still pending.
    """

    branch = next((item for item in assessment.branches if item.branch_id == branch_id), None)
    if branch is None:
        residual = Residual(
            kind="japan_temporal_branch_missing",
            reason="commencement witness names no branch in the temporal assessment",
            scope=assessment.revision_id,
            text=branch_id,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if branch.source_fact.kind not in {"fixed_date", "promulgation_day", "elapsed_time"}:
        residual = Residual(
            kind="japan_temporal_branch_kind_mismatch",
            reason=(
                "generic commencement witness can only resolve fixed, "
                "promulgation-day or elapsed-time branches"
            ),
            scope=assessment.revision_id,
            text=branch.source_fact.source_text,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if branch.effective_date is not None and branch.effective_date != witness.effective_date:
        residual = Residual(
            kind="japan_temporal_effective_date_mismatch",
            reason="commencement witness date disagrees with the parsed source branch",
            scope=assessment.revision_id,
            text=(
                f"{branch.effective_date.isoformat()} != "
                f"{witness.effective_date.isoformat()}"
            ),
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    updated_branch = JPTemporalBranch(
        branch_id=branch.branch_id,
        kind=branch.kind,
        effective_date=witness.effective_date,
        source_fact=branch.source_fact,
        status="admitted",
        dependency=witness.witness_id,
        witness_source_locator=witness.source_locator,
        witness_source_digest=witness.source_digest,
    )
    branches = tuple(
        updated_branch if item.branch_id == branch_id else item
        for item in assessment.branches
    )
    competing = tuple(item for item in branches if item.status != "admitted")
    admitted_for_replay = not competing
    residual = (
        Residual(
            kind="japan_temporal_competing_branches_unresolved",
            reason=(
                "the commencement witness resolved one branch, but other source "
                "commencement branches remain pending"
            ),
            scope=assessment.revision_id,
            text="; ".join(item.branch_id for item in competing),
            blocking=True,
        )
        if competing
        else None
    )
    updated = JPTemporalAssessment(
        revision_id=assessment.revision_id,
        rule=JPCommencementRule(
            kind=branch.source_fact.kind,
            effective_date=witness.effective_date,
            source_text=branch.source_fact.source_text,
        ),
        admitted_for_replay=admitted_for_replay,
        coordinate_only=not admitted_for_replay,
        source_facts=assessment.source_facts,
        branches=branches,
        branch_selection=(
            "admitted_source_witness"
            if admitted_for_replay
            else "admitted_branch_pending_competitors"
        ),
    )
    return StageResult(
        value=updated,
        residuals=(residual,) if residual is not None else (),
        coverage=CoverageCertificate(
            unit="japan_commencement_branch_witness",
            total=1,
            owned=1 if admitted_for_replay else 0,
            residual=0 if admitted_for_replay else 1,
            totality_claimed=True,
        ),
    )


def admit_house_commencement_branch(
    assessment: JPTemporalAssessment,
    manifestation: JPHouseManifestation,
    *,
    branch_id: str,
) -> StageResult[JPTemporalAssessment]:
    """Promote one exact House commencement span into a branch witness.

    ``parse_house_commencement`` is deliberately only a candidate parser.  This
    seam is the source-proof boundary for the non-delegated forms: it binds the
    parsed branch back to the same immutable House artifact, verifies the
    source-unit and decoded span, and requires complete byte/partition
    accounting plus a digest that recomputes from the held bytes.  Only after
    those checks does it call the ordinary typed branch admission function.

    The helper does not choose among branches.  If the assessment contains
    staged/competing facts, the ordinary admission result retains the
    ``japan_temporal_competing_branches_unresolved`` residual.
    """

    if type(assessment) is not JPTemporalAssessment:
        raise TypeError("assessment must be exactly JPTemporalAssessment")
    if type(manifestation) is not JPHouseManifestation:
        raise TypeError("manifestation must be exactly JPHouseManifestation")

    branch = next(
        (item for item in assessment.branches if item.branch_id == branch_id),
        None,
    )
    if branch is None:
        return StageResult(
            value=assessment,
            residuals=(
                Residual(
                    kind="japan_commencement_house_branch_missing",
                    reason=(
                        "House commencement witness names no branch in the "
                        "temporal assessment"
                    ),
                    scope=assessment.revision_id,
                    text=branch_id,
                    blocking=True,
                ),
            ),
        )

    fact = branch.source_fact
    span = fact.source_span
    source_text = fact.source_text

    def residual(kind: str, reason: str, text: str = source_text) -> StageResult[JPTemporalAssessment]:
        return StageResult(
            value=assessment,
            residuals=(
                Residual(
                    kind=kind,
                    reason=reason,
                    scope=assessment.revision_id,
                    source_unit_id=span.unit_id,
                    char_start=span.char_start,
                    char_end=span.char_end,
                    text=text[:400],
                    blocking=True,
                ),
            ),
        )

    if fact.kind not in {"fixed_date", "promulgation_day", "elapsed_time"}:
        return residual(
            "japan_commencement_house_branch_kind_unresolved",
            (
                "House span admission is limited to fixed, promulgation-day, "
                "and elapsed-time commencement branches"
            ),
        )
    if not manifestation.artifact_id.strip() or not manifestation.locator.strip():
        return residual(
            "japan_commencement_house_artifact_identity_missing",
            "House commencement witness requires a non-empty artifact id and locator",
            manifestation.locator,
        )
    if hashlib.sha256(manifestation.raw_bytes).hexdigest() != manifestation.digest:
        return residual(
            "japan_commencement_house_artifact_digest_mismatch",
            "House manifestation digest does not match the held source bytes",
            manifestation.digest,
        )
    if any(item.blocking for item in manifestation.residuals):
        return residual(
            "japan_commencement_house_source_account_unresolved",
            (
                "House manifestation carries a blocking source-account residual; "
                "an inexact artifact cannot authorize commencement"
            ),
            "; ".join(item.kind for item in manifestation.residuals),
        )
    if (
        not manifestation.partition_account.complete
        or not manifestation.span_ledger.complete
        or not manifestation.byte_char_map.exact
    ):
        return residual(
            "japan_commencement_house_source_account_unresolved",
            (
                "House commencement witness requires complete partition, span-ledger, "
                "and visible-byte accounting"
            ),
        )
    if span.char_start < 0 or span.char_end <= span.char_start:
        return residual(
            "japan_commencement_house_span_unresolved",
            "House commencement source span is not a non-empty half-open span",
        )
    if span.char_end > len(manifestation.decoded_text):
        return residual(
            "japan_commencement_house_span_unresolved",
            "House commencement source span exceeds the decoded manifestation",
        )
    unit = manifestation.unit_for_span(span.char_start, span.char_end)
    if unit is None or unit.unit_id != span.unit_id:
        return residual(
            "japan_commencement_house_span_unresolved",
            (
                "House commencement source span is not owned by the declared "
                "source unit"
            ),
        )
    if manifestation.decoded_text[span.char_start : span.char_end] != source_text:
        return residual(
            "japan_commencement_house_span_text_mismatch",
            (
                "parsed commencement text does not equal the exact decoded "
                "source span"
            ),
            manifestation.decoded_text[span.char_start : span.char_end],
        )
    if manifestation.byte_span(span.char_start, span.char_end) is None:
        return residual(
            "japan_commencement_house_byte_span_unresolved",
            "House commencement source span has no exact visible-byte footing",
        )
    if branch.effective_date is None:
        return residual(
            "japan_commencement_house_effective_date_missing",
            "House commencement branch has no typed effective date",
        )

    witness = JPCommencementBranchWitness(
        witness_id=(
            f"{JAPAN_HOUSE_COMMENCEMENT_WITNESS_RULE_ID}:"
            f"{manifestation.artifact_id}:"
            f"{span.unit_id}:{span.char_start}:{span.char_end}"
        ),
        source_locator=manifestation.locator,
        source_digest=manifestation.digest,
        effective_date=branch.effective_date,
    )
    return admit_commencement_branch(
        assessment,
        witness,
        branch_id=branch_id,
    )


def admit_dependent_commencement(
    assessment: JPTemporalAssessment,
    witness: JPDependentCommencementWitness,
    *,
    branch_id: str,
) -> StageResult[JPTemporalAssessment]:
    """Admit a dependent-date branch only with an exact dependency witness."""
    branch = next((item for item in assessment.branches if item.branch_id == branch_id), None)
    if branch is None:
        residual = Residual(
            kind="japan_temporal_branch_missing",
            reason="dependency witness names no branch in the temporal assessment",
            scope=assessment.revision_id,
            text=branch_id,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if branch.source_fact.kind != "dependent_date":
        residual = Residual(
            kind="japan_temporal_branch_kind_mismatch",
            reason="dependency witness can only resolve a dependent-date branch",
            scope=assessment.revision_id,
            text=branch.source_fact.source_text,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if not branch.source_fact.dependency_hint:
        residual = Residual(
            kind="japan_temporal_dependency_identity_missing",
            reason=(
                "dependent commencement source names no canonical dependency; "
                "a witness cannot be matched safely"
            ),
            scope=assessment.revision_id,
            text=branch.source_fact.source_text,
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    if _normalize_dependency_id(branch.source_fact.dependency_hint) != _normalize_dependency_id(
        witness.dependency_id
    ):
        residual = Residual(
            kind="japan_temporal_dependency_identity_mismatch",
            reason="dependency witness does not match the source dependency reference",
            scope=assessment.revision_id,
            text=(
                f"{branch.source_fact.dependency_hint} != {witness.dependency_id}"
            ),
            blocking=True,
        )
        return StageResult(value=assessment, residuals=(residual,))
    updated_branch = JPTemporalBranch(
        branch_id=branch.branch_id,
        kind="dependent_date",
        effective_date=witness.effective_date,
        source_fact=branch.source_fact,
        status="admitted",
        dependency=witness.dependency_id,
        witness_source_locator=witness.source_locator,
        witness_source_digest=witness.source_digest,
    )
    branches = tuple(
        updated_branch if item.branch_id == branch_id else item
        for item in assessment.branches
    )
    competing = tuple(item for item in branches if item.status != "admitted")
    admitted_for_replay = not competing
    residual = (
        Residual(
            kind="japan_temporal_competing_branches_unresolved",
            reason=(
                "the dependency witness resolved one branch, but other source "
                "commencement branches remain pending"
            ),
            scope=assessment.revision_id,
            text="; ".join(item.branch_id for item in competing),
            blocking=True,
        )
        if competing
        else None
    )
    updated = JPTemporalAssessment(
        revision_id=assessment.revision_id,
        rule=JPCommencementRule(
            kind="dependent_date",
            effective_date=witness.effective_date,
            source_text=branch.source_fact.source_text,
        ),
        admitted_for_replay=admitted_for_replay,
        coordinate_only=not admitted_for_replay,
        source_facts=assessment.source_facts,
        branches=branches,
        branch_selection=(
            "admitted_dependent_witness"
            if admitted_for_replay
            else "admitted_branch_pending_competitors"
        ),
    )
    return StageResult(
        value=updated,
        residuals=(residual,) if residual is not None else (),
        coverage=CoverageCertificate(
            unit="japan_commencement_dependency_witness",
            total=1,
            owned=1 if admitted_for_replay else 0,
            residual=0 if admitted_for_replay else 1,
            totality_claimed=True,
        ),
    )


def _normalize_dependency_id(value: str) -> str:
    return "".join(value.split()).replace("　", "")


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _elapsed_date(
    promulgation: date | None, fact: JPCommencementSourceFact
) -> date | None:
    if promulgation is None or fact.duration_value is None:
        return None
    if fact.duration_unit == "日":
        from datetime import timedelta

        return promulgation + timedelta(days=fact.duration_value)
    if fact.duration_unit in {"年"}:
        try:
            return date(
                promulgation.year + fact.duration_value,
                promulgation.month,
                promulgation.day,
            )
        except ValueError:
            return None
    if fact.duration_unit in {"箇月", "か月", "ヶ月"}:
        month_index = promulgation.year * 12 + promulgation.month - 1 + fact.duration_value
        year, month_zero = divmod(month_index, 12)
        month = month_zero + 1
        try:
            return date(year, month, promulgation.day)
        except ValueError:
            return None
    return None


_JP_DATE_RE = re.compile(
    r"(?P<era>明治|大正|昭和|平成|令和)"
    r"(?P<year>[0-9０-９一二三四五六七八九十百千万億元]+)年"
    r"(?P<month>[0-9０-９一二三四五六七八九十百千万億]+)月"
    r"(?P<day>[0-9０-９一二三四五六七八九十百千万億]+)日"
)
_JP_DURATION_RE = re.compile(
    r"(?P<value>[0-9０-９一二三四五六七八九十百千万億]+)"
    r"(?P<unit>日|箇月|か月|ヶ月|年)"
)
_JP_DEPENDENCY_RE = re.compile(
    r"(?P<law>(?:明治|大正|昭和|平成|令和)\s*"
    r"[0-9０-９一二三四五六七八九十百千万億元]+年法律第"
    r"[0-9０-９一二三四五六七八九十百千万億]+号)"
)
_JP_NUMBERED_ITEM_START_RE = re.compile(
    r"^(?P<label>[一二三四五六七八九十百千万億]+)[ \t\u3000]+"
)
_JP_NUMBERED_ITEM_RE = re.compile(
    r"(?P<label>[一二三四五六七八九十百千万億]+)[ \t\u3000]+"
)
_JP_SCOPE_ARTICLE_RE = re.compile(
    r"第(?P<number>[0-9０-９一二三四五六七八九十百千万億]+)条"
)
# Inclusive amending-article range.  The same ``から…まで`` shape the quote
# target resolver already admits; interior articles are not written out.
_JP_SCOPE_ARTICLE_RANGE_RE = re.compile(
    r"第(?P<start>[0-9０-９一二三四五六七八九十百千万億]+)条"
    r"から"
    r"第(?P<end>[0-9０-９一二三四五六七八九十百千万億]+)条"
    r"まで"
)
_JP_SCOPE_COMPOUND_RANGE_RE = re.compile(
    r"の[0-9０-９一二三四五六七八九十百千万億]+(?:条)?から"
)
_JP_NESTED_SCOPE_INSERT_RE = re.compile(
    r"^(?:次の)?(?P<number>[0-9０-９一二三四五六七八九十百千万億]+)"
    r"(?P<unit>条|項|号)を加える$"
)
_JP_MULTI_ARTICLE_SCOPE_GROUP_RE = re.compile(
    r"第(?P<number>[0-9０-９一二三四五六七八九十百千万億]+)条中"
)
_NUMBERED_ITEM_LEADING_WHITESPACE_RULE_ID = (
    "japan.commencement.numbered_item.leading_whitespace.v1"
)
_NUMBERED_ITEM_BLANK_SEPARATOR_RULE_ID = (
    "japan.commencement.numbered_item.blank_separator.v1"
)
_ERA_BASE = {"明治": 1867, "大正": 1911, "昭和": 1925, "平成": 1988, "令和": 2018}


def parse_house_commencement(
    manifestation: JPHouseManifestation,
) -> StageResult[JPCommencementParse]:
    """Parse fixed, promulgation-day, elapsed, and appointed commencement forms."""
    text = manifestation.decoded_text
    facts: list[JPCommencementSourceFact] = []
    residuals: list[Residual] = []
    cursor = 0
    while True:
        start = text.find("この法律は", cursor)
        if start < 0:
            break
        end = _sentence_end(text, start)
        clause = text[start:end]
        unit = manifestation.unit_for_span(start, end)
        if unit is None:
            residuals.append(
                Residual(
                    kind="japan_commencement_source_unit_unresolved",
                    reason="commencement clause crosses source-unit boundaries",
                    scope=manifestation.artifact_id,
                    source_unit_id=manifestation.source_units[0].unit_id,
                    char_start=start,
                    char_end=end,
                    text=clause[:400],
                    blocking=True,
                )
            )
            cursor = end
            continue
        span = JPSourceSpan(unit.unit_id, start, end)
        date_match = _JP_DATE_RE.search(clause)
        if date_match and "施行" in clause:
            parsed_date = _parse_era_date(date_match)
            if parsed_date is None:
                residuals.append(_commencement_residual(span, clause, "date_unresolved", "Japanese era date is invalid"))
            else:
                facts.append(
                    JPCommencementSourceFact(
                        kind="fixed_date",
                        effective_date=parsed_date,
                        source_span=span,
                        source_text=clause,
                    )
                )
        elif "公布の日" in clause and "施行" in clause and "政令で定める日" not in clause:
            duration = _JP_DURATION_RE.search(clause)
            if duration is None:
                facts.append(
                    JPCommencementSourceFact(
                        kind="promulgation_day",
                        effective_date=None,
                        source_span=span,
                        source_text=clause,
                    )
                )
            else:
                facts.append(
                    JPCommencementSourceFact(
                        kind="elapsed_time",
                        effective_date=None,
                        source_span=span,
                        source_text=clause,
                        duration_value=_parse_japanese_number(duration.group("value")),
                        duration_unit=duration.group("unit"),
                    )
                )
        elif "施行の日" in clause and "施行" in clause:
            dependency_match = _JP_DEPENDENCY_RE.search(clause)
            dependency_hint = (
                _normalize_dependency_id(dependency_match.group("law"))
                if dependency_match is not None
                else ""
            )
            facts.append(
                JPCommencementSourceFact(
                    kind="dependent_date",
                    effective_date=None,
                    source_span=span,
                    source_text=clause,
                    dependency_hint=dependency_hint,
                )
            )
        elif "政令で定める日" in clause or "内閣府令で定める日" in clause:
            appointing = "政令" if "政令で定める日" in clause else "内閣府令"
            facts.append(
                JPCommencementSourceFact(
                    kind="appointed_date",
                    effective_date=None,
                    source_span=span,
                    source_text=clause,
                    appointed_by=appointing,
                )
            )
        else:
            residuals.append(
                _commencement_residual(
                    span,
                    clause,
                    "commencement_clause_unresolved",
                    "commencement sentence contains an unsupported or staged form",
                )
            )
        continuation_hint = "次の各号" in text[end : min(len(text), end + 2_000)]
        if continuation_hint:
            continuation_facts, continuation_residuals, continuation_end = (
                _parse_numbered_commencement_items(manifestation, end)
            )
            facts.extend(continuation_facts)
            residuals.extend(continuation_residuals)
            if continuation_end == end and not continuation_residuals:
                continuation_unit = manifestation.unit_for_span(start, end)
                residuals.append(
                    Residual(
                        kind="japan_commencement_numbered_items_missing",
                        reason=(
                            "a commencement sentence announces numbered "
                            "exceptions but no numbered source unit follows"
                        ),
                        scope=manifestation.artifact_id,
                        source_unit_id=(
                            continuation_unit.unit_id
                            if continuation_unit is not None
                            else manifestation.artifact_id
                        ),
                        char_start=end,
                        char_end=min(len(text), end + 400),
                        text=text[end : min(len(text), end + 400)],
                        blocking=True,
                    )
                )
            if continuation_end > end:
                end = continuation_end
        cursor = end
    if not facts and not residuals:
        residuals.append(
            Residual(
                kind="japan_commencement_source_clause_missing",
                reason="no source commencement clause beginning with この法律は was found",
                scope=manifestation.artifact_id,
                blocking=True,
            )
        )
    total = len(facts) + len(residuals)
    return StageResult(
        value=JPCommencementParse(
            manifestation_id=manifestation.artifact_id,
            facts=tuple(facts),
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_commencement_source_clauses",
            total=total,
            owned=len(facts),
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


def _parse_numbered_commencement_scope(
    item_text: str,
    span: JPSourceSpan,
) -> JPCommencementScope | None:
    """Extract the leading amending-article inventory from one exception.

    The date/dependency tail is excluded before scanning.  Only article
    markers at the numbered-exception level are retained; citations such as
    ``銀行法第五十二条`` and ``同法第四条`` remain witness text rather than
    becoming scope.  A reference marked ``中``/``のうち`` is deliberately
    partial: it proves the article family but not every nested provision.
    ``第N条から第M条まで`` expands to every integer article in the inclusive
    span.  A ``から`` bound that is missing, compound, or not increasing
    stays one unresolved reference instead of the start article alone.
    """

    item_match = _JP_NUMBERED_ITEM_START_RE.match(item_text)
    if item_match is None:
        return None
    body = item_text[item_match.end() :]
    markers = (
        "公布の日",
        "会社法",
        "政令で定める日",
        "内閣府令で定める日",
        "令和",
        "平成",
        "昭和",
        "大正",
        "明治",
    )
    marker_positions = [position for marker in markers if (position := body.find(marker)) >= 0]
    if not marker_positions:
        return None
    scope_end = min(marker_positions)
    scope_text = body[:scope_end].strip()
    if not scope_text:
        return None
    leading_scope_offset = item_match.end() + (len(body) - len(body.lstrip()))
    references: list[JPCommencementScopeReference] = []
    range_unresolved = False
    consumed_until = 0
    for match in _JP_SCOPE_ARTICLE_RE.finditer(scope_text):
        if match.start() < consumed_until:
            continue
        prefix = scope_text[: match.start()].rstrip()
        if prefix and prefix.endswith(("法", "条", "項", "号")):
            continue
        if prefix and not prefix.endswith(("及び", "並びに", "附則", "、", "，")):
            # The first top-level marker may begin immediately; anything else
            # must be joined by the source-language enumeration connectors.
            continue
        root = (
            "supplements"
            if "附則" in prefix[max(0, len(prefix) - 10) :]
            else "body"
        )
        tail = scope_text[match.end() :]
        range_match = _JP_SCOPE_ARTICLE_RANGE_RE.match(scope_text, match.start())
        if range_match is not None:
            expanded = _article_range_references(
                range_match,
                root=root,
                span=span,
                scope_offset=leading_scope_offset,
            )
            if expanded is None:
                range_unresolved = True
            else:
                references.extend(expanded)
            consumed_until = range_match.end()
            continue
        if tail.startswith("から") or _JP_SCOPE_COMPOUND_RANGE_RE.match(tail):
            # ``第X条から`` without a typed end, or a compound bound such as
            # ``第X条の二から``, is not a closed inventory.  Keeping only the
            # start article would let the interior take the general date.
            range_unresolved = True
            continue
        precision = (
            "partial_article"
            if tail.startswith("中") or tail.startswith("のうち")
            else "article"
        )
        reference_start = span.char_start + leading_scope_offset + match.start()
        reference_end = span.char_start + leading_scope_offset + match.end()
        references.append(
            JPCommencementScopeReference(
                root=root,
                article_label=str(_parse_japanese_number(match.group("number"))),
                precision=precision,
                source_span=JPSourceSpan(
                    span.unit_id,
                    reference_start,
                    reference_end,
                ),
                source_text=match.group(0),
            )
        )
    if range_unresolved:
        references = [
            JPCommencementScopeReference(
                root="unresolved",
                article_label="unresolved",
                precision="unresolved",
                source_span=JPSourceSpan(
                    span.unit_id,
                    span.char_start + leading_scope_offset,
                    span.char_start + leading_scope_offset + len(scope_text),
                ),
                source_text=scope_text,
                rule_id=JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID,
            )
        ]
    if not references:
        return None
    if range_unresolved:
        # A broken ``から`` bound is not a closed member list.  Nested
        # recognizers must not promote it to ``complete`` and thereby treat
        # every unnamed article as outside the exception.
        return JPCommencementScope(
            item_label=item_match.group("label"),
            source_span=span,
            source_text=scope_text,
            references=tuple(references),
            complete=False,
        )
    nested_references = _parse_nested_scope_references(
        scope_text,
        span,
        leading_scope_offset,
    )
    if nested_references is None:
        nested_references = _parse_multi_article_scope_references(
            scope_text,
            span,
            leading_scope_offset,
        )
    return JPCommencementScope(
        item_label=item_match.group("label"),
        source_span=span,
        source_text=scope_text,
        references=tuple(references),
        complete=(nested_references is not None),
        nested_references=nested_references or (),
    )


def _article_range_references(
    range_match: re.Match[str],
    *,
    root: str,
    span: JPSourceSpan,
    scope_offset: int,
) -> tuple[JPCommencementScopeReference, ...] | None:
    """Expand one inclusive ``第N条から第M条まで`` inventory.

    Endpoints that are not increasing plain article numbers stay unresolved.
    The caller must not keep the start article alone.
    """

    try:
        start = _parse_japanese_number(range_match.group("start"))
        end = _parse_japanese_number(range_match.group("end"))
    except ValueError:
        return None
    if start < 1 or end < start:
        return None
    source_span = JPSourceSpan(
        span.unit_id,
        span.char_start + scope_offset + range_match.start(),
        span.char_start + scope_offset + range_match.end(),
    )
    source_text = range_match.group(0)
    return tuple(
        JPCommencementScopeReference(
            root=root,
            article_label=str(label),
            precision="article",
            source_span=source_span,
            source_text=source_text,
            rule_id=JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID,
        )
        for label in range(start, end + 1)
    )


def _parse_nested_scope_references(
    scope_text: str,
    span: JPSourceSpan,
    scope_offset: int,
) -> tuple[JPCommencementNestedReference, ...] | None:
    """Parse one explicit ``第X条のうち`` provision inventory.

    This is a single-pass, list-aware recognizer for the construction used by
    House commencement exceptions.  It deliberately accepts only the typed
    connectors and endings below; an unrecognised partial list remains
    incomplete instead of becoming an article-wide admission.
    """

    outer = _JP_SCOPE_ARTICLE_RE.match(scope_text)
    if outer is None:
        return None
    amending_article_label = str(_parse_japanese_number(outer.group("number")))
    outer_tail = scope_text[outer.end() :]
    if not outer_tail.startswith("のうち"):
        return None
    comma = outer_tail.find("、")
    if comma < 0:
        return None
    inventory_start = outer.end() + comma + 1
    inventory = scope_text[inventory_start:].strip()
    if not inventory:
        return None

    parts: list[tuple[str, int]] = []
    cursor = 0
    for connector in re.finditer(r"、|及び|並びに", inventory):
        piece = inventory[cursor : connector.start()].strip()
        if not piece:
            return None
        piece_start = inventory_start + cursor + (
            len(inventory[cursor : connector.start()])
            - len(inventory[cursor : connector.start()].lstrip())
        )
        parts.append((piece, piece_start))
        cursor = connector.end()
    tail = inventory[cursor:].strip()
    if not tail:
        return None
    tail_start = inventory_start + cursor + len(inventory[cursor:]) - len(inventory[cursor:].lstrip())
    parts.append((tail, tail_start))

    parsed: list[JPCommencementNestedReference] = []
    for piece, piece_offset in parts:
        marker = piece.find("目次")
        if marker >= 0:
            prefix = piece[:marker]
            if prefix and not prefix.endswith("の"):
                return None
            suffix = piece[marker + len("目次") :]
            if suffix != "の改正規定":
                return None
            table_span = JPSourceSpan(
                span.unit_id,
                span.char_start + scope_offset + piece_offset + marker,
                span.char_start + scope_offset + piece_offset + marker + len("目次"),
            )
            parsed.append(
                JPCommencementNestedReference(
                    kind="table_of_contents",
                    root="body",
                    path=(),
                    relation="amendment",
                    quantity=None,
                    source_span=JPSourceSpan(
                        span.unit_id,
                        span.char_start + scope_offset + piece_offset,
                        span.char_start + scope_offset + piece_offset + len(piece),
                    ),
                    source_text=piece,
                    amending_article_label=amending_article_label,
                )
            )
            # Keep ``table_span`` constructed above as a source-boundary check:
            # it guarantees the marker is inside the owning commencement unit.
            if table_span.char_end > span.char_end:
                return None
            continue

        marker = piece.find("第")
        if marker < 0:
            return None
        prefix = piece[:marker]
        if prefix and not prefix.endswith("の") and prefix != "同法":
            return None
        core = piece[marker:]
        relation = "amendment"
        quantity: int | None = None
        if "の次に" in core:
            anchor_text, tail_text = core.split("の次に", 1)
            tail_text = tail_text.removesuffix("改正規定")
            insert_match = _JP_NESTED_SCOPE_INSERT_RE.fullmatch(tail_text)
            if insert_match is None:
                return None
            relation = "insert_after"
            quantity = _parse_japanese_number(insert_match.group("number"))
            path_text = anchor_text
        else:
            if not core.endswith("改正規定"):
                return None
            path_text = core[: -len("改正規定")]
        path_start = span.char_start + scope_offset + piece_offset + marker
        path = _parse_structural_references(path_text, span.unit_id, path_start)
        if not path:
            return None
        if relation == "insert_after":
            unit = _JP_NESTED_SCOPE_INSERT_RE.fullmatch(
                core.split("の次に", 1)[1].removesuffix("改正規定")
            )
            if unit is None:
                return None
            expected_level = {"条": "article", "項": "paragraph", "号": "item"}[unit.group("unit")]
            if path[-1].level != expected_level:
                return None
        parsed.append(
            JPCommencementNestedReference(
                kind="provision",
                root="supplements" if "附則" in prefix else "body",
                path=path,
                relation=relation,
                quantity=quantity,
                source_span=JPSourceSpan(
                    span.unit_id,
                    span.char_start + scope_offset + piece_offset,
                    span.char_start + scope_offset + piece_offset + len(piece),
                ),
                source_text=piece,
                amending_article_label=amending_article_label,
            )
        )
    return tuple(parsed)


def _parse_multi_article_scope_references(
    scope_text: str,
    span: JPSourceSpan,
    scope_offset: int,
) -> tuple[JPCommencementNestedReference, ...] | None:
    """Parse a bounded ``第X条中…改正規定`` inventory.

    Some House commencement exceptions enumerate several amendment-article
    groups in one item (``第一条中…、第三条中…並びに…``).  The ordinary
    nested parser intentionally owns the single ``第X条のうち`` grammar; this
    recognizer is a separate, typed family so a partial article scope is only
    completed when every group and every provision ends in the explicit
    ``改正規定`` construction.  Any unsupported connector or payload leaves
    the scope incomplete rather than broadening it to the whole article.
    """

    group_matches = tuple(_JP_MULTI_ARTICLE_SCOPE_GROUP_RE.finditer(scope_text))
    if not group_matches or group_matches[0].start() != 0:
        return None

    # The look-alike article markers inside a target provision are not group
    # headers unless the preceding text ends at a top-level enumeration
    # connector.  This keeps the recognizer source-local and deterministic.
    for index, match in enumerate(group_matches):
        prefix = scope_text[: match.start()]
        if index == 0:
            if prefix:
                return None
        elif not prefix.rstrip().endswith(("、", "，", "及び", "並びに")):
            return None

    parsed: list[JPCommencementNestedReference] = []
    for index, match in enumerate(group_matches):
        group_end = (
            group_matches[index + 1].start()
            if index + 1 < len(group_matches)
            else len(scope_text)
        )
        group_text = scope_text[match.end() : group_end]
        if index + 1 < len(group_matches):
            group_text = group_text.rstrip("、，及び並びに")
        if not group_text.strip():
            return None
        group_start = match.end()
        pieces = tuple(
            piece
            for piece in re.split(r"、|，|及び|並びに", group_text)
            if piece.strip()
        )
        if not pieces:
            return None
        cursor = 0
        for piece in pieces:
            piece_offset = group_text.find(piece, cursor)
            if piece_offset < 0:
                return None
            cursor = piece_offset + len(piece)
            normalized = piece.strip()
            leading = len(piece) - len(piece.lstrip())
            marker = re.search(r"第[0-9０-９一二三四五六七八九十百千万億]+条", normalized)
            if marker is None:
                return None
            suffix = normalized[marker.end() :]
            if not suffix.endswith("の改正規定"):
                return None
            path_text = normalized[marker.start() : -len("の改正規定")]
            if not path_text:
                return None
            path_start = (
                span.char_start
                + scope_offset
                + group_start
                + piece_offset
                + leading
                + marker.start()
            )
            path = _parse_structural_references(
                path_text,
                span.unit_id,
                path_start,
            )
            if not path or path[0].level != "article":
                return None
            if sum(item.level == "article" for item in path) != 1:
                return None
            parsed.append(
                JPCommencementNestedReference(
                    kind="provision",
                    root="supplements" if "附則" in normalized[: marker.start()] else "body",
                    path=path,
                    relation="amendment",
                    quantity=None,
                    source_span=JPSourceSpan(
                        span.unit_id,
                        span.char_start
                        + scope_offset
                        + group_start
                        + piece_offset
                        + leading,
                        span.char_start
                        + scope_offset
                        + group_start
                        + piece_offset
                        + leading
                        + len(normalized),
                    ),
                    source_text=normalized,
                    rule_id=JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID,
                    amending_article_label=str(
                        _parse_japanese_number(match.group("number"))
                    ),
                )
            )
    return tuple(parsed) if parsed else None


def _parse_numbered_commencement_items(
    manifestation: JPHouseManifestation,
    after: int,
) -> tuple[
    tuple[JPCommencementSourceFact, ...],
    tuple[Residual, ...],
    int,
]:
    """Parse the numbered exceptions attached to a commencement sentence.

    House HTML commonly puts ``一``/``二``/``三`` exceptions in separate
    paragraph source units immediately after the general ``この法律は``
    sentence.  They are legal source facts, not prose to discard.  We only
    consume a contiguous run whose units begin with a Japanese numbered-item
    marker; the first non-item stops the run and remains owned by its normal
    parser family.
    """

    facts: list[JPCommencementSourceFact] = []
    residuals: list[Residual] = []
    cursor = after
    started = False
    leading_context = True
    blank_separator_seen = False
    for unit in manifestation.source_units:
        if unit.char_end <= after:
            continue
        raw_fragment_start = max(after, unit.char_start)
        raw_fragment = manifestation.decoded_text[raw_fragment_start : unit.char_end]
        leading_whitespace = len(raw_fragment) - len(raw_fragment.lstrip())
        fragment_start = raw_fragment_start + leading_whitespace
        fragment = raw_fragment[leading_whitespace:]
        start_match = _JP_NUMBERED_ITEM_START_RE.match(fragment)
        if start_match is not None:
            matches = tuple(_JP_NUMBERED_ITEM_RE.finditer(fragment))
        elif not started and leading_context:
            first_match = _JP_NUMBERED_ITEM_RE.search(fragment)
            if first_match is None or "次の各号" not in fragment[: first_match.start()]:
                if fragment.strip():
                    leading_context = False
                    cursor = unit.char_end
                    continue
                cursor = unit.char_end
                continue
            matches = tuple(_JP_NUMBERED_ITEM_RE.finditer(fragment, first_match.start()))
        else:
            matches = ()
        if not matches:
            if started:
                # Publisher HTML commonly places a blank ``<p>``/line-break
                # unit between numbered exceptions.  It is transport
                # whitespace, not the end of the legal item run.  Continue
                # over empty units but stop at the first non-empty unit that
                # is not itself a numbered item; the named rule keeps this
                # normalization auditable without broadening the scope.
                if not fragment.strip():
                    blank_separator_seen = True
                    cursor = unit.char_end
                    continue
                break
            # The introductory ``ただし、次の各号...`` text can share the
            # base paragraph or occupy one paragraph of its own.  It is
            # already covered by the owning commencement sentence; skip it
            # while looking for the contiguous numbered source units.
            if fragment.strip() and leading_context:
                leading_context = False
                cursor = unit.char_end
                continue
            if fragment.strip():
                break
            cursor = unit.char_end
            continue
        started = True
        leading_context = False
        for index, match in enumerate(matches):
            item_start = fragment_start + match.start()
            item_end = (
                fragment_start + matches[index + 1].start()
                if index + 1 < len(matches)
                else unit.char_end
            )
            item_text = manifestation.decoded_text[item_start:item_end].strip()
            if not item_text:
                residuals.append(
                    Residual(
                        kind="japan_commencement_numbered_item_empty",
                        reason="a numbered commencement exception has no source text",
                        scope=manifestation.artifact_id,
                        source_unit_id=unit.unit_id,
                        char_start=item_start,
                        char_end=item_end,
                        blocking=True,
                    )
                )
                continue
            span = JPSourceSpan(unit.unit_id, item_start, item_end)
            numbered_scope = _parse_numbered_commencement_scope(item_text, span)
            normalization_rule_ids = (
                (_NUMBERED_ITEM_LEADING_WHITESPACE_RULE_ID,)
                if leading_whitespace
                else ()
            )
            if blank_separator_seen:
                normalization_rule_ids += (_NUMBERED_ITEM_BLANK_SEPARATOR_RULE_ID,)
            normalization_rule_id = "+".join(normalization_rule_ids)
            dependency_match = _JP_DEPENDENCY_RE.search(item_text)
            dependency_hint = (
                _normalize_dependency_id(dependency_match.group("law"))
                if dependency_match is not None
                else ""
            )
            if "政令で定める日" in item_text or "内閣府令で定める日" in item_text:
                appointing = "政令" if "政令で定める日" in item_text else "内閣府令"
                facts.append(
                    JPCommencementSourceFact(
                        kind="appointed_date",
                        effective_date=None,
                        source_span=span,
                        source_text=item_text,
                        appointed_by=appointing,
                        normalization_rule_id=normalization_rule_id,
                        scope=numbered_scope,
                    )
                )
            elif dependency_match is not None or "施行の日" in item_text:
                facts.append(
                    JPCommencementSourceFact(
                        kind="dependent_date",
                        effective_date=None,
                        source_span=span,
                        source_text=item_text,
                        dependency_hint=dependency_hint,
                        normalization_rule_id=normalization_rule_id,
                        scope=numbered_scope,
                    )
                )
            else:
                residuals.append(
                    Residual(
                        kind="japan_commencement_numbered_item_unresolved",
                        reason=(
                            "numbered commencement exception is not a supported "
                            "appointed or dependent date form"
                        ),
                        scope=manifestation.artifact_id,
                        source_unit_id=unit.unit_id,
                        char_start=item_start,
                        char_end=item_end,
                        text=item_text[:400],
                        blocking=True,
                    )
                )
        cursor = unit.char_end
    return tuple(facts), tuple(residuals), cursor if started else after


def _sentence_end(text: str, start: int) -> int:
    period = text.find("。", start)
    return len(text) if period < 0 else period + 1


def _parse_era_date(match: re.Match[str]) -> date | None:
    try:
        year_text = match.group("year")
        year = 1 if year_text == "元" else _parse_japanese_number(year_text)
        year += _ERA_BASE[match.group("era")]
        month = _parse_japanese_number(match.group("month"))
        day = _parse_japanese_number(match.group("day"))
        return date(year, month, day)
    except (KeyError, ValueError):
        return None


def _commencement_residual(
    span: JPSourceSpan, text: str, suffix: str, reason: str
) -> Residual:
    return Residual(
        kind=f"japan_commencement_{suffix}",
        reason=reason,
        scope=span.unit_id,
        source_unit_id=span.unit_id,
        char_start=span.char_start,
        char_end=span.char_end,
        text=text[:400],
        blocking=True,
    )


__all__ = [
    "JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID",
    "JAPAN_EXTERNAL_APPOINTED_WITNESS_PROMOTION_RULE_ID",
    "JAPAN_HOUSE_COMMENCEMENT_WITNESS_RULE_ID",
    "JPAppointingInstrumentWitness",
    "JPCommencementBranchWitness",
    "JPDependentCommencementWitness",
    "JPCommencementRule",
    "JPCommencementParse",
    "JPCommencementNestedReference",
    "JPCommencementScope",
    "JPCommencementScopeReference",
    "JPCommencementSourceFact",
    "JPTemporalAssessment",
    "JPTemporalBranch",
    "admit_external_appointing_instrument",
    "promote_japan_external_source_evidence_to_appointed_witness",
    "admit_external_appointing_branch",
    "parse_external_appointing_instrument",
    "parse_external_appointing_instrument_from_layout",
    "parse_external_appointing_instrument_from_layout_lines",
    "admit_appointed_commencement",
    "admit_commencement_branch",
    "admit_house_commencement_branch",
    "admit_dependent_commencement",
    "assess_revision_commencement",
    "parse_house_commencement",
    "temporal_admitted_for_operation",
    "temporal_branch_for_operation",
    "temporal_effective_date_for_operation",
]
