"""Typed, non-authorizing parsing of Japanese supplementary provisions.

Supplementary text has two independent meanings in the Japan frontend: the
legal effect asserted by the enacted source and the way e-Gov projects that
text into a consolidated XML checkpoint. This module only creates source
claims and residuals. It deliberately never lowers a supplementary sentence
to a replay operation or treats the keeper projection as legal authority.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import ClassVar, Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.house_text import JPHouseManifestation, JPHouseSourceUnit
from lawvm.japan.law_xml import JPLawDocument


_SUPPLEMENTARY_SENTENCE_BOUNDARY_RULE_ID = (
    "japan.supplementary.sentence_boundary.nested_punctuation.v1"
)
_SUPPLEMENTARY_COMMENCEMENT_EXCEPTION_RULE_ID = (
    "japan.supplementary.classification.commencement_exception.v1"
)
_SUPPLEMENTARY_CLASSIFICATION_RULE_ID = (
    "japan.supplementary.classification.marker_family.v1"
)
_SUPPLEMENTARY_CROSS_WORK_HEADING_RULE_ID = (
    "japan.supplementary.classification.cross_work_heading.v1"
)
_SUPPLEMENTARY_TRANSITION_RULE_ID = (
    "japan.supplementary.classification.transition_deeming.v1"
)
_SUPPLEMENTARY_REVIEW_RULE_ID = (
    "japan.supplementary.classification.review_obligation.v1"
)
_SUPPLEMENTARY_CROSS_WORK_TITLE_RULE_ID = (
    "japan.supplementary.classification.cross_work_title.v1"
)
_SUPPLEMENTARY_PAYLOAD_CONTINUATION_RULE_ID = (
    "japan.supplementary.classification.numbered_payload_continuation.v1"
)


@dataclass(frozen=True, slots=True)
class JPSavingsRule:
    """A source-backed savings/continued-effect candidate, not an admission."""

    rule_id: str
    source_span: JPSourceSpan
    source_text: str
    applicability: str
    target_law_number: str = ""
    admitted_for_replay: bool = False

    def __post_init__(self) -> None:
        if self.admitted_for_replay:
            raise ValueError("savings parsing cannot authorize replay")

    def as_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "source_unit_id": self.source_span.unit_id,
            "char_start": self.source_span.char_start,
            "char_end": self.source_span.char_end,
            "source_text": self.source_text,
            "applicability": self.applicability,
            "target_law_number": self.target_law_number,
            "admitted_for_replay": self.admitted_for_replay,
        }


@dataclass(frozen=True, slots=True)
class JPSupplementaryClassification:
    """Source-only classification result for one supplementary sentence."""

    kind: str
    applicability: str
    rule_id: str

    def __post_init__(self) -> None:
        for name in ("kind", "applicability", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"supplementary classification {name} is required")


@dataclass(frozen=True, slots=True)
class JPSupplementaryEffect:
    """One supplementary sentence with legal and projection axes separated."""

    effect_id: str
    kind: str
    source_span: JPSourceSpan
    source_text: str
    projection_role: str = "egov_supplementary_projection"
    target_law_number: str = ""
    savings_rule: JPSavingsRule | None = None
    normalization_rule_id: str = _SUPPLEMENTARY_SENTENCE_BOUNDARY_RULE_ID
    classification_rule_id: str = _SUPPLEMENTARY_CLASSIFICATION_RULE_ID
    continuation_of_effect_id: str = ""
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.kind not in {
            "commencement",
            "savings",
            "transitional_effect",
            "autonomous_rule",
            "cross_work_amendment",
            "structural_continuation",
            "review_obligation",
            "repeal_or_expiry",
            "unresolved",
        }:
            raise ValueError(f"unsupported supplementary effect kind: {self.kind}")
        if not self.effect_id or not self.source_text.strip():
            raise ValueError("supplementary effects require an id and source text")
        if type(self.normalization_rule_id) is not str or not self.normalization_rule_id.strip():
            raise ValueError("supplementary effect normalization rule is required")
        if type(self.classification_rule_id) is not str or not self.classification_rule_id.strip():
            raise ValueError("supplementary effect classification rule is required")
        if type(self.continuation_of_effect_id) is not str:
            raise TypeError("supplementary continuation relation must be text")
        if self.kind == "structural_continuation" and not self.continuation_of_effect_id.strip():
            raise ValueError("structural continuations require a parent effect")
        if self.replay_authorized:
            raise ValueError("supplementary parsing cannot authorize replay")

    def as_dict(self) -> dict[str, object]:
        return {
            "effect_id": self.effect_id,
            "kind": self.kind,
            "source_unit_id": self.source_span.unit_id,
            "char_start": self.source_span.char_start,
            "char_end": self.source_span.char_end,
            "source_text": self.source_text,
            "projection_role": self.projection_role,
            "target_law_number": self.target_law_number,
            "savings_rule": (
                self.savings_rule.as_dict() if self.savings_rule is not None else None
            ),
            "normalization_rule_id": self.normalization_rule_id,
            "classification_rule_id": self.classification_rule_id,
            "continuation_of_effect_id": self.continuation_of_effect_id,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPSupplementaryParse:
    manifestation_id: str
    effects: tuple[JPSupplementaryEffect, ...]
    sentence_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "manifestation_id": self.manifestation_id,
            "sentence_count": self.sentence_count,
            "effects": [effect.as_dict() for effect in self.effects],
        }


@dataclass(frozen=True, slots=True)
class JPSupplementaryProjectionBinding:
    """One exact source-to-checkpoint supplementary text correspondence.

    This carrier explains how a keeper checkpoint projects an enacted source
    sentence.  It does not assert that the checkpoint projection is the legal
    effect and cannot authorize replay.
    """

    effect_id: str
    source_unit_id: str
    source_char_start: int
    source_char_end: int
    checkpoint_source_path: tuple[int, ...]
    source_text_digest: str
    checkpoint_text_digest: str
    rule_id: str = "japan.supplementary_projection.exact_text.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("effect_id", "source_unit_id", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPSupplementaryProjectionBinding.{name} must be non-empty text"
                )
        if self.source_char_start < 0 or self.source_char_end <= self.source_char_start:
            raise ValueError("supplementary projection source span is invalid")
        if not all(type(item) is int and item >= 0 for item in self.checkpoint_source_path):
            raise ValueError("checkpoint source path must contain non-negative integers")
        for name in ("source_text_digest", "checkpoint_text_digest"):
            value = getattr(self, name)
            if type(value) is not str or len(value) != 64 or any(
                character not in "0123456789abcdef" for character in value
            ):
                raise ValueError(
                    f"JPSupplementaryProjectionBinding.{name} must be SHA-256 hex"
                )
        object.__setattr__(
            self, "checkpoint_source_path", tuple(self.checkpoint_source_path)
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "effect_id": self.effect_id,
            "source_unit_id": self.source_unit_id,
            "source_char_start": self.source_char_start,
            "source_char_end": self.source_char_end,
            "checkpoint_source_path": list(self.checkpoint_source_path),
            "source_text_digest": self.source_text_digest,
            "checkpoint_text_digest": self.checkpoint_text_digest,
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPSupplementaryProjectionAccount:
    """Conserved source/checkpoint projection account."""

    source_manifestation_id: str
    checkpoint_locator: str
    effect_count: int
    bindings: tuple[JPSupplementaryProjectionBinding, ...]
    unmatched_effect_ids: tuple[str, ...] = ()
    ambiguous_effect_ids: tuple[str, ...] = ()
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("source_manifestation_id", "checkpoint_locator"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPSupplementaryProjectionAccount.{name} is required"
                )
        if type(self.effect_count) is not int or self.effect_count < 0:
            raise ValueError("supplementary projection effect_count must be non-negative")
        bindings = tuple(self.bindings)
        if not all(isinstance(item, JPSupplementaryProjectionBinding) for item in bindings):
            raise TypeError("supplementary projection bindings must be typed")
        unmatched = tuple(self.unmatched_effect_ids)
        ambiguous = tuple(self.ambiguous_effect_ids)
        if any(type(item) is not str or not item.strip() for item in (*unmatched, *ambiguous)):
            raise TypeError("supplementary projection residual IDs must contain text")
        if set(unmatched) & set(ambiguous):
            raise ValueError("an effect cannot be both unmatched and ambiguous")
        binding_ids = tuple(item.effect_id for item in bindings)
        if len(set(binding_ids)) != len(binding_ids):
            raise ValueError("supplementary projection effect IDs must be unique")
        all_ids = binding_ids + unmatched + ambiguous
        if len(set(all_ids)) != len(all_ids):
            raise ValueError("supplementary projection residual IDs must be unique")
        if len(bindings) + len(unmatched) + len(ambiguous) != self.effect_count:
            raise ValueError("supplementary projection account is not conserved")
        object.__setattr__(self, "bindings", bindings)
        object.__setattr__(self, "unmatched_effect_ids", unmatched)
        object.__setattr__(self, "ambiguous_effect_ids", ambiguous)

    @property
    def matched_count(self) -> int:
        return len(self.bindings)

    @property
    def complete(self) -> bool:
        return (
            self.matched_count == self.effect_count
            and not self.unmatched_effect_ids
            and not self.ambiguous_effect_ids
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "source_manifestation_id": self.source_manifestation_id,
            "checkpoint_locator": self.checkpoint_locator,
            "effect_count": self.effect_count,
            "matched_count": self.matched_count,
            "bindings": [binding.as_dict() for binding in self.bindings],
            "unmatched_effect_ids": list(self.unmatched_effect_ids),
            "ambiguous_effect_ids": list(self.ambiguous_effect_ids),
            "complete": self.complete,
            "replay_authorized": self.replay_authorized,
        }


JPSupplementaryProjectionAdmissionStatus = Literal["admitted", "blocked"]

_SUPPLEMENTARY_PUNCTUATION_PAIRS = {
    "（": "）",
    "「": "」",
    "『": "』",
    "【": "】",
    "［": "］",
    "〔": "〕",
    "〈": "〉",
    "《": "》",
}
_SUPPLEMENTARY_PUNCTUATION_CLOSERS = frozenset(
    _SUPPLEMENTARY_PUNCTUATION_PAIRS.values()
)


@dataclass(frozen=True, slots=True)
class JPSupplementaryProjectionAdmission:
    """Source/profile admission for an exact supplementary projection.

    This is a projection certificate, not a legal-state permit.  Admission
    requires the source parse and exact checkpoint binding to be complete and
    the checkpoint law identity to match the caller's declared subject.
    """

    source_manifestation_id: str
    checkpoint_law_id: str
    checkpoint_revision_id: str
    effect_ids: tuple[str, ...]
    binding_effect_ids: tuple[str, ...]
    status: JPSupplementaryProjectionAdmissionStatus
    reason_code: str = ""
    rule_id: str = "japan.supplementary_projection.admission.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "source_manifestation_id",
            "checkpoint_law_id",
            "checkpoint_revision_id",
            "reason_code",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or (name != "reason_code" and not value.strip()):
                raise ValueError(f"{name} must be non-empty text")
        if self.status not in {"admitted", "blocked"}:
            raise ValueError("status must be admitted or blocked")
        for name in ("effect_ids", "binding_effect_ids"):
            values = tuple(getattr(self, name))
            object.__setattr__(self, name, values)
            if any(type(item) is not str or not item.strip() for item in values):
                raise TypeError(f"{name} must contain non-empty text")
            if len(set(values)) != len(values):
                raise ValueError(f"{name} must contain unique IDs")
        if self.status == "admitted" and self.effect_ids != self.binding_effect_ids:
            raise ValueError("admitted projection must bind every source effect exactly")

    def as_dict(self) -> dict[str, object]:
        return {
            "source_manifestation_id": self.source_manifestation_id,
            "checkpoint_law_id": self.checkpoint_law_id,
            "checkpoint_revision_id": self.checkpoint_revision_id,
            "effect_ids": list(self.effect_ids),
            "binding_effect_ids": list(self.binding_effect_ids),
            "status": self.status,
            "reason_code": self.reason_code,
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


def admit_house_supplementary_projection(
    source_result: StageResult[JPSupplementaryParse],
    projection_result: StageResult[JPSupplementaryProjectionAccount],
    checkpoint: JPLawDocument,
    *,
    expected_law_id: str,
) -> StageResult[JPSupplementaryProjectionAdmission]:
    """Admit one complete source→checkpoint projection profile.

    The source and projection ``StageResult`` residuals are carried forward;
    this function cannot turn a clean-looking account into legal authority.
    """

    if not isinstance(source_result, StageResult):
        raise TypeError("source_result must be a StageResult")
    if not isinstance(projection_result, StageResult):
        raise TypeError("projection_result must be a StageResult")
    if not isinstance(checkpoint, JPLawDocument):
        raise TypeError("checkpoint must be a JPLawDocument")
    if type(expected_law_id) is not str or not expected_law_id.strip():
        raise ValueError("expected_law_id must be non-empty text")
    source = source_result.value
    account = projection_result.value
    if not isinstance(source, JPSupplementaryParse):
        return _projection_admission_blocked(
            source_manifestation_id="unresolved",
            checkpoint=checkpoint,
            reason_code="japan_supplementary_projection_source_missing",
            reason="source stage did not produce JPSupplementaryParse",
            residuals=source_result.residuals,
        )
    if not isinstance(account, JPSupplementaryProjectionAccount):
        return _projection_admission_blocked(
            source_manifestation_id=source.manifestation_id,
            checkpoint=checkpoint,
            reason_code="japan_supplementary_projection_account_missing",
            reason="projection stage did not produce an exact account",
            residuals=(*source_result.residuals, *projection_result.residuals),
        )
    residuals = [*source_result.residuals, *projection_result.residuals]
    effect_ids = tuple(effect.effect_id for effect in source.effects)
    binding_ids = tuple(binding.effect_id for binding in account.bindings)
    if checkpoint.law_id != expected_law_id:
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_checkpoint_identity_mismatch",
                reason="checkpoint law identity does not match the declared subject",
                scope=source.manifestation_id,
                source_unit_id=checkpoint.source_locator,
                text=f"{checkpoint.law_id} != {expected_law_id}",
                blocking=True,
            )
        )
    if account.source_manifestation_id != source.manifestation_id:
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_source_identity_mismatch",
                reason="projection account names a different source manifestation",
                scope=source.manifestation_id,
                source_unit_id=account.checkpoint_locator,
                text=(
                    f"{account.source_manifestation_id} != "
                    f"{source.manifestation_id}"
                ),
                blocking=True,
            )
        )
    if account.checkpoint_locator != checkpoint.source_locator:
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_checkpoint_locator_mismatch",
                reason="projection account names a different checkpoint artifact",
                scope=source.manifestation_id,
                source_unit_id=checkpoint.source_locator,
                text=(
                    f"{account.checkpoint_locator} != {checkpoint.source_locator}"
                ),
                blocking=True,
            )
        )
    if effect_ids != binding_ids:
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_effect_identity_mismatch",
                reason="checkpoint bindings do not conserve the source effect IDs",
                scope=source.manifestation_id,
                source_unit_id=checkpoint.source_locator,
                text=(f"source={effect_ids}; bindings={binding_ids}")[:400],
                blocking=True,
            )
        )
    if not account.complete:
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_incomplete",
                reason="exact supplementary projection account retains unmatched effects",
                scope=source.manifestation_id,
                source_unit_id=checkpoint.source_locator,
                text=(
                    f"unmatched={account.unmatched_effect_ids}; "
                    f"ambiguous={account.ambiguous_effect_ids}"
                )[:400],
                blocking=True,
            )
        )
    if residuals:
        return _projection_admission_blocked(
            source_manifestation_id=source.manifestation_id,
            checkpoint=checkpoint,
            reason_code="japan_supplementary_projection_not_admitted",
            reason="source or checkpoint projection proof is incomplete",
            residuals=tuple(residuals),
            effect_ids=effect_ids,
            binding_ids=binding_ids,
        )
    admission = JPSupplementaryProjectionAdmission(
        source_manifestation_id=source.manifestation_id,
        checkpoint_law_id=checkpoint.law_id,
        checkpoint_revision_id=checkpoint.revision_id.raw,
        effect_ids=effect_ids,
        binding_effect_ids=binding_ids,
        status="admitted",
        reason_code="japan_supplementary_projection_subject_and_text_proven",
    )
    return StageResult(
        value=admission,
        coverage=CoverageCertificate(
            unit="japan_supplementary_projection_admission",
            total=2,
            owned=2,
            totality_claimed=True,
        ),
    )


def _projection_admission_blocked(
    *,
    source_manifestation_id: str,
    checkpoint: JPLawDocument,
    reason_code: str,
    reason: str,
    residuals: tuple[Residual, ...],
    effect_ids: tuple[str, ...] = (),
    binding_ids: tuple[str, ...] = (),
) -> StageResult[JPSupplementaryProjectionAdmission]:
    typed_residuals = list(residuals)
    typed_residuals.append(
        Residual(
            kind=reason_code,
            reason=reason,
            scope=source_manifestation_id,
            source_unit_id=checkpoint.source_locator,
            text=checkpoint.law_id,
            blocking=True,
        )
    )
    return StageResult(
        value=JPSupplementaryProjectionAdmission(
            source_manifestation_id=source_manifestation_id,
            checkpoint_law_id=checkpoint.law_id,
            checkpoint_revision_id=checkpoint.revision_id.raw,
            effect_ids=effect_ids,
            binding_effect_ids=binding_ids,
            status="blocked",
            reason_code=reason_code,
        ),
        residuals=tuple(typed_residuals),
        coverage=CoverageCertificate(
            unit="japan_supplementary_projection_admission",
            total=2,
            residual=2,
            totality_claimed=True,
        ),
    )


def project_house_supplementary_to_checkpoint(
    source: JPSupplementaryParse,
    checkpoint: JPLawDocument,
) -> StageResult[JPSupplementaryProjectionAccount]:
    """Bind source supplementary sentences to exact checkpoint text.

    The comparison is deliberately observation-only.  A sentence is accepted
    only when it occurs in exactly one checkpoint ``SupplProvision`` node;
    missing or repeated text remains a typed residual instead of becoming a
    guessed projection or legal operation.
    """

    if not isinstance(source, JPSupplementaryParse):
        raise TypeError("source must be JPSupplementaryParse")
    if not isinstance(checkpoint, JPLawDocument):
        raise TypeError("checkpoint must be JPLawDocument")
    bindings: list[JPSupplementaryProjectionBinding] = []
    unmatched: list[str] = []
    ambiguous: list[str] = []
    residuals: list[Residual] = []
    for effect in source.effects:
        candidates = tuple(
            node
            for node in checkpoint.supplements
            if effect.source_text in node.surface_text
        )
        if len(candidates) == 1 and candidates[0].surface_text.count(effect.source_text) == 1:
            node = candidates[0]
            bindings.append(
                JPSupplementaryProjectionBinding(
                    effect_id=effect.effect_id,
                    source_unit_id=effect.source_span.unit_id,
                    source_char_start=effect.source_span.char_start,
                    source_char_end=effect.source_span.char_end,
                    checkpoint_source_path=node.source_path,
                    source_text_digest=hashlib.sha256(
                        effect.source_text.encode("utf-8")
                    ).hexdigest(),
                    checkpoint_text_digest=hashlib.sha256(
                        node.surface_text.encode("utf-8")
                    ).hexdigest(),
                )
            )
            continue
        if not candidates:
            unmatched.append(effect.effect_id)
            residuals.append(
                Residual(
                    kind="japan_supplementary_projection_missing",
                    reason=(
                        "source supplementary sentence has no exact checkpoint "
                        "SupplProvision text correspondence"
                    ),
                    scope=source.manifestation_id,
                    source_unit_id=checkpoint.source_locator,
                    char_start=effect.source_span.char_start,
                    char_end=effect.source_span.char_end,
                    text=effect.source_text[:400],
                    blocking=True,
                )
            )
            continue
        ambiguous.append(effect.effect_id)
        residuals.append(
            Residual(
                kind="japan_supplementary_projection_ambiguous",
                reason=(
                    "source supplementary sentence occurs in multiple checkpoint "
                    "nodes or more than once in one node"
                ),
                scope=source.manifestation_id,
                source_unit_id=checkpoint.source_locator,
                char_start=effect.source_span.char_start,
                char_end=effect.source_span.char_end,
                text=effect.source_text[:400],
                blocking=True,
            )
        )
    account = JPSupplementaryProjectionAccount(
        source_manifestation_id=source.manifestation_id,
        checkpoint_locator=checkpoint.source_locator,
        effect_count=len(source.effects),
        bindings=tuple(bindings),
        unmatched_effect_ids=tuple(unmatched),
        ambiguous_effect_ids=tuple(ambiguous),
    )
    return StageResult(
        value=account,
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_supplementary_projection_effects",
            total=account.effect_count,
            owned=account.matched_count,
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


def parse_house_supplementary_effects(
    manifestation: JPHouseManifestation,
) -> StageResult[JPSupplementaryParse]:
    """Classify supplementary source sentences without selecting legal effect.

    The recognizer is intentionally conservative. A sentence that does not
    match a named construction family remains a blocking typed residual with
    its source span, rather than being silently treated as nonoperative.
    """

    text = manifestation.decoded_text
    heading = _find_supplementary_heading(manifestation)
    if heading is None:
        residual = Residual(
            kind="japan_supplementary_source_missing",
            reason="House manifestation has no supplementary-provision heading",
            scope=manifestation.artifact_id,
            source_unit_id=manifestation.locator,
            blocking=False,
        )
        return StageResult(
            value=JPSupplementaryParse(
                manifestation_id=manifestation.artifact_id,
                effects=(),
                sentence_count=0,
            ),
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_supplementary_sentences",
                total=0,
                owned=0,
                residual=0,
                totality_claimed=True,
            ),
        )

    start = heading.char_start
    end = _find_supplementary_end(manifestation, start)
    effects: list[JPSupplementaryEffect] = []
    residuals: list[Residual] = []
    previous_effect: JPSupplementaryEffect | None = None
    sentence_spans = _sentence_spans(text, start, end, manifestation)
    for char_start, char_end in sentence_spans:
        source_text = text[char_start:char_end]
        if _is_heading(source_text):
            continue
        unit = manifestation.unit_for_span(char_start, char_end)
        if unit is None:
            residuals.append(
                Residual(
                    kind="japan_supplementary_source_unit_unresolved",
                    reason="supplementary sentence crosses source-unit boundaries",
                    scope=manifestation.artifact_id,
                    source_unit_id=manifestation.locator,
                    char_start=char_start,
                    char_end=char_end,
                    text=source_text[:400],
                    blocking=True,
                )
            )
            continue
        span = JPSourceSpan(unit.unit_id, char_start, char_end)
        classification = _classify_sentence(
            source_text,
            previous_source_text=(
                previous_effect.source_text if previous_effect is not None else ""
            ),
        )
        kind = classification.kind
        applicability = classification.applicability
        effect_id = "jp-supplementary:" + hashlib.sha256(
            f"{manifestation.digest}:{char_start}:{char_end}:{kind}".encode()
        ).hexdigest()[:24]
        savings_rule = (
            JPSavingsRule(
                rule_id=f"{effect_id}:savings",
                source_span=span,
                source_text=source_text,
                applicability=applicability,
            )
            if kind == "savings"
            else None
        )
        effect = JPSupplementaryEffect(
            effect_id=effect_id,
            kind=kind,
            source_span=span,
            source_text=source_text,
            savings_rule=savings_rule,
            normalization_rule_id=_SUPPLEMENTARY_SENTENCE_BOUNDARY_RULE_ID,
            classification_rule_id=classification.rule_id,
            continuation_of_effect_id=(
                previous_effect.effect_id
                if kind == "structural_continuation" and previous_effect is not None
                else ""
            ),
        )
        effects.append(effect)
        previous_effect = effect
        if kind == "unresolved":
            residuals.append(
                Residual(
                    kind="japan_supplementary_effect_unresolved",
                    reason=(
                        "supplementary sentence is source-owned but does not "
                        "match a promoted effect family"
                    ),
                    scope=manifestation.artifact_id,
                    source_unit_id=unit.unit_id,
                    char_start=char_start,
                    char_end=char_end,
                    text=source_text[:400],
                    blocking=True,
                )
            )

    sentence_count = len(sentence_spans) - sum(
        1
        for char_start, char_end in sentence_spans
        if _is_heading(text[char_start:char_end])
    )
    return StageResult(
        value=JPSupplementaryParse(
            manifestation_id=manifestation.artifact_id,
            effects=tuple(effects),
            sentence_count=sentence_count,
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_supplementary_sentences",
            total=sentence_count,
            owned=max(0, sentence_count - len(residuals)),
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


def _sentence_spans(
    text: str,
    start: int,
    limit: int,
    manifestation: JPHouseManifestation,
) -> tuple[tuple[int, int], ...]:
    """Split source units at sentence boundaries owned by the source grammar.

    Japanese supplementary prose routinely contains full stops inside
    parenthetical definitions and quoted statutory text.  Splitting at every
    ``。`` (the former rule) manufactured fragments such as ``）の改正規定``
    and turned otherwise source-owned sentences into residuals.  Track the
    publisher's paired punctuation while scanning each source unit; only a
    terminal ``。``/newline at depth zero is a sentence boundary.  The rule is
    deliberately surface-only and never grants replay authority.
    """
    spans: list[tuple[int, int]] = []
    for unit in manifestation.source_units:
        if unit.char_end <= start:
            continue
        if unit.char_start >= limit:
            break
        cursor = max(start, unit.char_start)
        unit_end = min(unit.char_end, limit)
        depth = 0
        for index, char in enumerate(text[cursor:unit_end], start=cursor):
            if char in _SUPPLEMENTARY_PUNCTUATION_PAIRS:
                depth += 1
                continue
            if char in _SUPPLEMENTARY_PUNCTUATION_CLOSERS:
                depth = max(0, depth - 1)
                continue
            if char not in "。\n" or depth != 0:
                continue
            sentence_end = index + 1
            if text[cursor:sentence_end].strip():
                spans.append((cursor, sentence_end))
            cursor = sentence_end
        if text[cursor:unit_end].strip():
            spans.append((cursor, unit_end))
    return tuple(spans)


def _find_supplementary_heading(
    manifestation: JPHouseManifestation,
) -> JPHouseSourceUnit | None:
    """Find a source-unit heading, never an ``附則`` citation in an amendment.

    House amendment instructions routinely contain phrases such as
    ``附則に次の一項を加える`` before the actual supplementary section.  A
    raw substring search therefore starts the parser in the middle of the
    operative amendment stream.  Heading ownership is available from the
    source partition, so only a compact standalone heading (or a parenthesised
    heading title) is admitted here.
    """

    for unit in manifestation.source_units:
        compact = _compact_heading(unit.text)
        if compact == "附則" or _is_parenthesised_supplementary_heading(compact):
            return unit
    return None


def _find_supplementary_end(
    manifestation: JPHouseManifestation,
    start: int,
) -> int:
    """Bound parsing before the House page's navigation/footer projection."""

    for unit in manifestation.source_units:
        if unit.char_start <= start:
            continue
        compact = _compact_heading(unit.text)
        if compact in {
            "ホームページについて",
            "Webアクセシビリティ",
            "リンク・著作権等について",
            "お問い合わせ",
            "Copyright©ShugiinAllRightsReserved.",
        }:
            return unit.char_start
    return len(manifestation.decoded_text)


def _compact_heading(value: str) -> str:
    return "".join(character for character in value.strip() if not character.isspace())


def _is_parenthesised_supplementary_heading(value: str) -> bool:
    return value.startswith("附則（") and value.endswith("）") and len(value) <= 64


def _is_heading(source_text: str) -> bool:
    compact = _compact_heading(source_text)
    if compact == "附則" or _is_parenthesised_supplementary_heading(compact):
        return True
    # Section labels such as ``（施行期日）`` and ``（罰則に関する経過措置）``
    # are presentation structure inside the supplementary source.  Keep them
    # out of the effect stream, but only when the whole source unit is a short
    # parenthesised label; a body sentence containing a parenthesised phrase
    # remains source-owned and is not hidden.
    return (
        compact.startswith("（")
        and compact.endswith("）")
        and len(compact) <= 40
        and "。" not in compact
    )


def _classify_sentence(
    source_text: str,
    *,
    previous_source_text: str = "",
) -> JPSupplementaryClassification:
    if "施行" in source_text and (
        "この法律は" in source_text
        or "政令で定める日" in source_text
        or "各号に定める日から施行する" in source_text
    ):
        return JPSupplementaryClassification(
            kind="commencement",
            applicability="commencement",
            rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
        )
    if "政令で定める日" in source_text and "公布の日から起算" in source_text:
        # Numbered commencement exceptions often omit the word 施行 because
        # the preceding lead sentence supplies it.  This is a source-only
        # classification; commencement.py remains the sole temporal owner.
        return JPSupplementaryClassification(
            kind="commencement",
            applicability="commencement",
            rule_id=_SUPPLEMENTARY_COMMENCEMENT_EXCEPTION_RULE_ID,
        )
    if (
        "みなす" in source_text
        and (
            ("旧" in source_text and "新" in source_text)
            or ("改正前" in source_text and "改正後" in source_text)
            or "この法律の施行の際現にされている" in source_text
        )
    ):
        # Transitional provisions commonly map a pending application or a
        # date/fact from the old regime to the amended regime with ``みなす``.
        # This is a source-only family: the target statute, temporal scope,
        # and resulting state still require a dedicated typed transition
        # parser before anything could be lowered to replay.
        return JPSupplementaryClassification(
            kind="transitional_effect",
            applicability="transitional_deeming",
            rule_id=_SUPPLEMENTARY_TRANSITION_RULE_ID,
        )
    if _is_numbered_payload_continuation(source_text) and (
        "次の" in previous_source_text
        and "号を加える" in previous_source_text
    ):
        # An inserted numbered item is a payload continuation of the
        # immediately preceding amendment heading.  Preserve that relation
        # for later structural parsing; this source-only parser must not
        # manufacture an independent operation from the item text.
        return JPSupplementaryClassification(
            kind="structural_continuation",
            applicability="payload_continuation",
            rule_id=_SUPPLEMENTARY_PAYLOAD_CONTINUATION_RULE_ID,
        )
    if (
        "施行後五年" in source_text
        and "検討" in source_text
        and "必要があると認めるとき" in source_text
    ):
        # Review clauses state a future policy duty, not an immediate tree
        # mutation.  Keep them typed for accounting while withholding replay
        # authority.
        return JPSupplementaryClassification(
            kind="review_obligation",
            applicability="post_commencement_review",
            rule_id=_SUPPLEMENTARY_REVIEW_RULE_ID,
        )
    if any(
        marker in source_text
        for marker in ("従前の例", "なおその効力", "引き続き", "適用する", "適用")
    ):
        return JPSupplementaryClassification(
            kind="savings",
            applicability="continued_or_saved_applicability",
            rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
        )
    if "一部を次のように改正する" in source_text:
        return JPSupplementaryClassification(
            kind="cross_work_amendment",
            applicability="cross_work_amendment",
            rule_id=_SUPPLEMENTARY_CROSS_WORK_HEADING_RULE_ID,
        )
    if (
        source_text.strip().startswith("（")
        and source_text.strip().endswith("）")
        and "一部改正" in source_text
    ):
        # Parenthesised titles in the supplementary stream route the reader
        # to another work.  They are presentation/source evidence, not an
        # amendment operation or replay target.
        return JPSupplementaryClassification(
            kind="cross_work_amendment",
            applicability="cross_work_heading",
            rule_id=_SUPPLEMENTARY_CROSS_WORK_TITLE_RULE_ID,
        )
    if any(marker in source_text for marker in ("改める", "削る", "加える")):
        return JPSupplementaryClassification(
            kind="cross_work_amendment",
            applicability="cross_work_amendment",
            rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
        )
    if any(marker in source_text for marker in ("廃止", "失効", "効力を失")):
        return JPSupplementaryClassification(
            kind="repeal_or_expiry",
            applicability="repeal_or_expiry",
            rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
        )
    if any(marker in source_text for marker in ("附則", "経過")):
        return JPSupplementaryClassification(
            kind="autonomous_rule",
            applicability="autonomous_supplementary_rule",
            rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
        )
    return JPSupplementaryClassification(
        kind="unresolved",
        applicability="unresolved",
        rule_id=_SUPPLEMENTARY_CLASSIFICATION_RULE_ID,
    )


def _is_numbered_payload_continuation(source_text: str) -> bool:
    """Recognize a standalone Japanese numbered item label.

    This is a structural prefilter only.  The caller still requires an
    immediately preceding source sentence that explicitly introduces a new
    item, and the result remains non-authorizing.
    """

    # Keep the ideographic separator after the label; ``str.lstrip()`` would
    # remove it together with ordinary whitespace.
    compact = source_text.lstrip(" \t\r\n　")
    label, separator, _payload = compact.partition("　")
    if not separator or not label:
        return False
    return all(character in "一二三四五六七八九十百千万" for character in label)


__all__ = [
    "JPSavingsRule",
    "JPSupplementaryClassification",
    "JPSupplementaryEffect",
    "JPSupplementaryParse",
    "JPSupplementaryProjectionBinding",
    "JPSupplementaryProjectionAccount",
    "JPSupplementaryProjectionAdmission",
    "JPSupplementaryProjectionAdmissionStatus",
    "admit_house_supplementary_projection",
    "parse_house_supplementary_effects",
    "project_house_supplementary_to_checkpoint",
]
