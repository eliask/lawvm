"""Typed ownership of the Finland source expression language."""

from dataclasses import dataclass
from enum import Enum
from typing import TypedDict, cast

from lxml import etree

from lawvm.core.ir import LegalAddress
from lawvm.core.phase_result import (
    Finding,
    phase_detail_address_path,
    phase_detail_mapping_or_none,
    phase_detail_string_or_none,
)
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.language import finlex_language_to_tag

FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID = (
    "fi.source_expression_language.direct_act_frbr_expression.v1"
)
FI_SOURCE_EXPRESSION_LANGUAGE_PATH = (
    "act/meta/identification/FRBRExpression/FRBRlanguage"
)
FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID = (
    "fi.target_version_selector.language_exact_whole_section.v1"
)
FI_TARGET_VERSION_BINDING_RULE_ID = "fi.target_version_binding"
FI_TARGET_VERSION_CHAIN_LATEST_RULE_ID = (
    "fi.target_version_binding.source_ordered_latest.v1"
)
FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID = (
    "fi.target_version_dependency.item_scoped.v1"
)


class TargetVersionLanguage(Enum):
    """Canonical LawVM language identity used by source/cited expressions.

    Finlex's ``fin``/``swe`` values are source-locator spellings only.  They
    are converted at this ingest boundary and remain available in the witness
    ``attribute_value`` when the exact source attribute must be shown.
    """

    FINNISH = "fi"
    SWEDISH = "sv"
    UNSPECIFIED = "unspecified"


def _canonical_target_language(value: object) -> TargetVersionLanguage | None:
    """Convert a canonical or Finlex source language value to one enum value."""

    if not isinstance(value, str):
        return None
    if value in {
        TargetVersionLanguage.FINNISH.value,
        TargetVersionLanguage.SWEDISH.value,
    }:
        return TargetVersionLanguage(value)
    try:
        mapped = finlex_language_to_tag(value).value
    except ValueError:
        # This is the source/evidence admission boundary: unknown language
        # metadata remains unresolved rather than being guessed.
        return None
    return TargetVersionLanguage(mapped)


class TargetVersionConstruction(Enum):
    """Parser-owned construction family for one cited-version binding."""

    GENERIC = "generic"
    ITEM_SCOPED = "item_scoped"


class TargetVersionLanguageCandidateRecord(TypedDict):
    """Projection of one typed cited-version candidate into finding detail."""

    cited_statute_id: str
    language: str
    rule_id: str
    source_span: tuple[int, int]


class TargetVersionLanguageAdmissionDetail(TypedDict):
    """Closed finding-detail projection of a language-admission proof."""

    rule_id: str
    source_language_witness: dict[str, str]
    candidate_bindings: tuple[TargetVersionLanguageCandidateRecord, ...]
    selected_statute_id: str
    subject_path: tuple[tuple[str, str], ...]
    subject_special: None
    subject_ordinals: tuple[tuple[int, int], ...]
    subject_root: None


@dataclass(frozen=True, slots=True)
class SourceExpressionLanguageWitness:
    """Exact source-metadata witness for an expression language."""

    language: TargetVersionLanguage
    rule_id: str
    source_path: str
    attribute_name: str
    attribute_value: str

    def __post_init__(self) -> None:
        if self.language is TargetVersionLanguage.UNSPECIFIED:
            raise ValueError("source expression language witness must be resolved")
        if self.attribute_name != "language":
            raise ValueError("source expression language attribute must be 'language'")
        source_language = _canonical_target_language(self.attribute_value)
        if source_language is not self.language:
            raise ValueError(
                "source expression language witness value must map to language"
            )
        if self.rule_id != FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID:
            raise ValueError("source expression language witness rule is invalid")
        if self.source_path != FI_SOURCE_EXPRESSION_LANGUAGE_PATH:
            raise ValueError(
                "source expression language witness path is invalid"
            )

    def to_dict(self) -> dict[str, str]:
        return {
            "language": self.language.value,
            "rule_id": self.rule_id,
            "source_path": self.source_path,
            "attribute_name": self.attribute_name,
            "attribute_value": self.attribute_value,
        }


@dataclass(frozen=True, slots=True)
class TargetVersionLanguageCandidate:
    """One fully accounted language-qualified cited-version candidate."""

    cited_statute_id: str
    language: TargetVersionLanguage
    rule_id: str
    source_span: tuple[int, int]

    def __post_init__(self) -> None:
        if not self.cited_statute_id:
            raise ValueError("target-version candidate requires identity and rule")
        if self.rule_id != FI_TARGET_VERSION_BINDING_RULE_ID:
            raise ValueError("target-version candidate binding rule is invalid")
        if self.language is TargetVersionLanguage.UNSPECIFIED:
            raise ValueError("language-admission candidate must be language-qualified")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("target-version candidate source span is invalid")

    def to_dict(self) -> TargetVersionLanguageCandidateRecord:
        return TargetVersionLanguageCandidateRecord(
            cited_statute_id=self.cited_statute_id,
            language=self.language.value,
            rule_id=self.rule_id,
            source_span=self.source_span,
        )


@dataclass(frozen=True, slots=True)
class TargetVersionLanguageAdmissionProof:
    """Proof that source language selects one exact whole-section candidate."""

    source_language_witness: SourceExpressionLanguageWitness
    candidates: tuple[TargetVersionLanguageCandidate, ...]
    selected_statute_id: str
    subject: LegalAddress
    rule_id: str = FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID

    def __post_init__(self) -> None:
        candidates = tuple(self.candidates)
        object.__setattr__(self, "candidates", candidates)
        if len(candidates) < 2:
            raise ValueError("language admission requires competing candidates")
        if (
            not self.subject.path
            or self.subject.path[-1][0] != "section"
            or any(not label for _kind, label in self.subject.path)
            or tuple(
                kind for kind, _label in self.subject.path[:-1]
            )
            not in (
                (),
                ("part",),
                ("chapter",),
                ("part", "chapter"),
            )
            or self.subject.special is not None
            or self.subject.ordinals
            or self.subject.root is not None
        ):
            raise ValueError(
                "language admission subject must be an exact body section"
            )
        matches = tuple(
            candidate
            for candidate in candidates
            if candidate.language is self.source_language_witness.language
        )
        if len(matches) != 1:
            raise ValueError(
                "source language must select exactly one target-version candidate"
            )
        if matches[0].cited_statute_id != self.selected_statute_id:
            raise ValueError(
                "selected target version must be the unique language match"
            )
        if self.rule_id != FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID:
            raise ValueError("target-version language admission rule is invalid")

    def to_detail(self) -> TargetVersionLanguageAdmissionDetail:
        return TargetVersionLanguageAdmissionDetail(
            rule_id=self.rule_id,
            source_language_witness=self.source_language_witness.to_dict(),
            candidate_bindings=tuple(
                candidate.to_dict() for candidate in self.candidates
            ),
            selected_statute_id=self.selected_statute_id,
            subject_path=self.subject.path,
            subject_special=None,
            subject_ordinals=self.subject.ordinals,
            subject_root=None,
        )


def source_expression_language_witness(
    root: etree._Element,
) -> SourceExpressionLanguageWitness | None:
    """Read the unique direct act expression language, or stay unresolved."""

    if type(root.tag) is not str:
        return None
    if etree.QName(root).localname == "act":
        acts = (root,)
    else:
        acts = tuple(
            child
            for child in root
            if type(child.tag) is str
            and etree.QName(child).localname == "act"
        )
    if len(acts) != 1:
        return None
    language_elements = tuple(
        acts[0].findall(
            "./{*}meta/{*}identification/"
            "{*}FRBRExpression/{*}FRBRlanguage"
        )
    )
    if len(language_elements) != 1:
        return None
    language = language_elements[0].get("language")
    if not isinstance(language, str):
        return None
    resolved = _canonical_target_language(language)
    if resolved is None:
        return None
    return SourceExpressionLanguageWitness(
        language=resolved,
        rule_id=FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID,
        source_path=FI_SOURCE_EXPRESSION_LANGUAGE_PATH,
        attribute_name="language",
        attribute_value=language,
    )


def source_expression_language(
    root: etree._Element,
) -> TargetVersionLanguage:
    """Project the typed source-language witness to its language enum."""

    witness = source_expression_language_witness(root)
    if witness is None:
        return TargetVersionLanguage.UNSPECIFIED
    return witness.language


def language_admission_source_witness(
    finding: Finding,
) -> SourceWitness | None:
    """Project a typed language-admission finding to stage evidence."""

    if finding.kind != "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED":
        return None
    language_row = phase_detail_mapping_or_none(
        finding.detail.get("source_language_witness"),
        field_name="source_language_witness",
    )
    candidate_rows = finding.detail.get("candidate_bindings")
    subject_path_row = phase_detail_address_path(
        finding.detail.get("subject_path"),
        field_name="subject_path",
    )
    selected_statute_id = phase_detail_string_or_none(
        finding.detail,
        "selected_statute_id",
    )
    admission_rule_id = phase_detail_string_or_none(finding.detail, "rule_id")
    if language_row is None:
        raise TypeError(
            "language-admission finding must carry its source language witness"
        )
    language_value = language_row.get("language")
    resolved_language = _canonical_target_language(language_value)
    if resolved_language is None:
        raise TypeError(
            "language-admission finding carries an invalid source language"
        )
    language_witness = SourceExpressionLanguageWitness(
        language=resolved_language,
        rule_id=str(language_row.get("rule_id") or ""),
        source_path=str(language_row.get("source_path") or ""),
        attribute_name=str(language_row.get("attribute_name") or ""),
        attribute_value=str(language_row.get("attribute_value") or ""),
    )
    if not isinstance(candidate_rows, tuple) or len(candidate_rows) < 2:
        raise TypeError(
            "language-admission finding must carry its complete candidate set"
        )
    candidates: list[TargetVersionLanguageCandidate] = []
    for candidate_value in candidate_rows:
        candidate_row = phase_detail_mapping_or_none(
            candidate_value,
            field_name="candidate_bindings",
        )
        if candidate_row is None:
            raise TypeError(
                "language-admission candidate row must be a mapping"
            )
        candidate_language = candidate_row.get("language")
        candidate_span = candidate_row.get("source_span")
        resolved_candidate_language = _canonical_target_language(candidate_language)
        if resolved_candidate_language is None or (
            not isinstance(candidate_span, tuple)
            or len(candidate_span) != 2
            or any(type(index) is not int for index in candidate_span)
        ):
            raise TypeError(
                "language-admission candidate row is malformed"
            )
        candidates.append(
            TargetVersionLanguageCandidate(
                cited_statute_id=str(
                    candidate_row.get("cited_statute_id") or ""
                ),
                language=resolved_candidate_language,
                rule_id=str(candidate_row.get("rule_id") or ""),
                source_span=(cast(int, candidate_span[0]), cast(int, candidate_span[1])),
            )
        )
    if (
        finding.detail.get("subject_special") is not None
        or finding.detail.get("subject_ordinals") != ()
        or finding.detail.get("subject_root") is not None
    ):
        raise TypeError(
            "language-admission finding carries a malformed exact subject"
        )
    proof = TargetVersionLanguageAdmissionProof(
        source_language_witness=language_witness,
        candidates=tuple(candidates),
        selected_statute_id=selected_statute_id or "",
        subject=LegalAddress(path=subject_path_row),
        rule_id=admission_rule_id or "",
    )
    return SourceWitness(
        source_role="fi_source_expression_language",
        artifact_id=finding.source_statute,
        source_unit_id="FRBRExpression/FRBRlanguage",
        source_path=proof.source_language_witness.source_path,
        bounded_preview=(
            f'language="{proof.source_language_witness.attribute_value}"'
        ),
        metadata={
            **proof.source_language_witness.to_dict(),
            "admission_rule_id": proof.rule_id,
            "selected_statute_id": proof.selected_statute_id,
        },
    )
