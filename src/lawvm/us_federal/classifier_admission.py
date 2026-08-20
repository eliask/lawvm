"""Admission and source-manifestation adjudication for U.S. projections.

The U.S. dry-run has a deliberately useful set of comparison-only classifiers:
some describe an OLRC projection, some describe a source-footing problem, and
some keep an ambiguous annual-edition surface visible.  Those classifiers are
not legal-state operations.  This module makes their promotion contract
explicit so adding a new ``oracle_suspect`` branch cannot be justified by a
single matching string or by a good aggregate score.

There are two related but separate ledgers here:

* :class:`USClassifierRule` is the admission matrix.  It records the proposition,
  exact bounded transformation, witnesses, canaries, held-out result, maximum
  claim, and forbidden uses for every currently-known oracle/codification
  projection rule.
* :class:`USSourceTruncationEvidence` compares two explicitly related official
  source manifestations.  It distinguishes source-manifestation truncation,
  extractor truncation, selector mistakes, compound omission, and content from
  another event.  Missing relationships remain unresolved; text similarity is
  never used to infer equivalence.

The outputs are evidence-plane carriers.  Even an ``ADMITTED`` comparison
classifier has ``replay_authorized=False`` and ``execution_authorized=False``.
An admitted projection may explain a complete comparison residual; it may not
rewrite the materialized text or mint a legal operation.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING
from collections.abc import Iterable, Mapping, Sequence

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.us_federal.source_account import (
    USSourceManifestation,
    USSourceStatus,
)

if TYPE_CHECKING:
    from lawvm.us_federal.measurement import USMeasurementAccount


# ---------------------------------------------------------------------------
# Stable rule vocabulary
# ---------------------------------------------------------------------------

US_CLASSIFIER_MATRIX_RULE_ID = "us_classifier_admission_matrix"
US_CLASSIFIER_RULE_UNINVENTORIED_RULE_ID = "us_classifier_rule_uninventoried"
US_CLASSIFIER_CANARY_MISSING_RULE_ID = "us_classifier_canary_missing"
US_CLASSIFIER_CANARY_EXPECTATION_RULE_ID = "us_classifier_canary_expectation_failed"
US_CLASSIFIER_NEAREST_REPLAY_BUG_RULE_ID = (
    "us_classifier_nearest_replay_bug_canary_not_rejected"
)
US_CLASSIFIER_FALSIFIER_RULE_ID = "us_classifier_falsifier_canary_not_rejected"
US_CLASSIFIER_PROJECTION_NOT_CLOSED_RULE_ID = (
    "us_classifier_projection_complete_residual_not_closed"
)
US_CLASSIFIER_COMPACT_PARITY_RULE_ID = "us_classifier_compact_full_parity_unproved"
US_CLASSIFIER_REPLAY_AUTHORITY_BLOCKED_RULE_ID = (
    "us_classifier_replay_authority_blocked"
)

US_SOURCE_TRUNCATED_MANIFESTATION_RULE_ID = (
    "us_source_truncated_payload_source_manifestation"
)
US_SOURCE_TRUNCATED_EXTRACTOR_RULE_ID = "us_source_truncated_payload_extractor"
US_SOURCE_TRUNCATED_SELECTOR_RULE_ID = "us_source_truncated_payload_selector"
US_SOURCE_TRUNCATED_COMPOUND_RULE_ID = "us_source_truncated_payload_compound"
US_SOURCE_TRUNCATED_OTHER_EVENT_RULE_ID = (
    "us_source_truncated_payload_other_event_oracle_content"
)
US_SOURCE_TRUNCATED_UNRESOLVED_RULE_ID = "us_source_truncated_payload_unresolved"
US_SOURCE_TRUNCATED_RELATIONSHIP_RULE_ID = (
    "us_source_truncated_payload_manifestation_relationship_unproved"
)


class ClassifierRuleKind(StrEnum):
    """The comparison family owned by a classifier claim."""

    ORACLE_PROJECTION = "oracle_projection"
    SOURCE_MANIFESTATION = "source_manifestation"


class ClassifierCanaryKind(StrEnum):
    """Required canary classes in an admission matrix row."""

    POSITIVE = "positive"
    NEAREST_REPLAY_BUG = "nearest_replay_bug"
    FALSIFIER = "falsifier"


class CanaryDisposition(StrEnum):
    """Observation from running one canary through the comparison classifier."""

    PASS = "pass"
    REJECT = "reject"
    UNRESOLVED = "unresolved"


class HeldOutResult(StrEnum):
    """Whether an independent held-out check closed the proposed claim."""

    CLOSED = "closed"
    UNASSESSED = "unassessed"
    RESIDUAL = "residual"


class ClassifierAdmissionStatus(StrEnum):
    """Admission result; none of these statuses grant replay authority."""

    ADMITTED = "admitted"
    HELD_OUT = "held_out"
    RESIDUAL = "residual"


class SourceTruncationKind(StrEnum):
    """Typed owner for a source-truncation comparison residual."""

    SOURCE_MANIFESTATION_TRUNCATION = "source_manifestation_truncation"
    EXTRACTOR_TRUNCATION = "extractor_truncation"
    SELECTOR_ERROR = "selector_error"
    COMPOUND_OMISSION = "compound_omission"
    OTHER_EVENT_ORACLE_CONTENT = "other_event_oracle_content"
    UNRESOLVED = "unresolved"


def _require_text(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _require_digest(name: str, value: str) -> str:
    value = _require_text(name, value)
    if not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{name} must be an exact sha256 digest")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError(f"{name} must contain hexadecimal sha256 bytes") from exc
    return value


def digest_text(text: str) -> str:
    """Return a content digest for a comparison witness, never an authority token."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class USClassifierCanary:
    """One positive, replay-bug, or falsifier canary observation."""

    canary_id: str
    rule_id: str
    kind: ClassifierCanaryKind
    expected: CanaryDisposition
    observed: CanaryDisposition
    source_witness: str
    residual_closed: bool = True
    synthetic: bool = True

    def __post_init__(self) -> None:
        _require_text("canary_id", self.canary_id)
        _require_text("rule_id", self.rule_id)
        _require_text("source_witness", self.source_witness)
        if not isinstance(self.kind, ClassifierCanaryKind):
            raise TypeError("kind must be ClassifierCanaryKind")
        if not isinstance(self.expected, CanaryDisposition):
            raise TypeError("expected must be CanaryDisposition")
        if not isinstance(self.observed, CanaryDisposition):
            raise TypeError("observed must be CanaryDisposition")
        if self.kind is ClassifierCanaryKind.POSITIVE:
            if self.expected is not CanaryDisposition.PASS:
                raise ValueError("positive canaries must expect PASS")
        elif self.expected is not CanaryDisposition.REJECT:
            raise ValueError("negative canaries must expect REJECT")

    @property
    def accepted(self) -> bool:
        return self.observed is self.expected and self.residual_closed

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "canary_id": self.canary_id,
            "rule_id": self.rule_id,
            "kind": self.kind.value,
            "expected": self.expected.value,
            "observed": self.observed.value,
            "source_witness": self.source_witness,
            "residual_closed": self.residual_closed,
            "synthetic": self.synthetic,
        }


@dataclass(frozen=True, slots=True)
class USClassifierRule:
    """One complete proposition row in the classifier admission matrix."""

    rule_id: str
    family: str
    kind: ClassifierRuleKind
    proposition: str
    primary_witness: str
    exact_transformation: str
    preconditions: tuple[str, ...]
    positive_canary_id: str
    nearest_negative_canary_id: str
    falsifier_canary_id: str
    held_out_result: HeldOutResult
    maximum_claim: str
    forbidden_uses: tuple[str, ...]

    def __post_init__(self) -> None:
        for name, value in (
            ("rule_id", self.rule_id),
            ("family", self.family),
            ("proposition", self.proposition),
            ("primary_witness", self.primary_witness),
            ("exact_transformation", self.exact_transformation),
            ("maximum_claim", self.maximum_claim),
        ):
            _require_text(name, value)
        if not isinstance(self.kind, ClassifierRuleKind):
            raise TypeError("kind must be ClassifierRuleKind")
        if not isinstance(self.held_out_result, HeldOutResult):
            raise TypeError("held_out_result must be HeldOutResult")
        if not self.preconditions or any(not item.strip() for item in self.preconditions):
            raise ValueError("classifier rule needs non-empty preconditions")
        if not self.forbidden_uses or any(not item.strip() for item in self.forbidden_uses):
            raise ValueError("classifier rule needs explicit forbidden uses")
        for name, value in (
            ("positive_canary_id", self.positive_canary_id),
            ("nearest_negative_canary_id", self.nearest_negative_canary_id),
            ("falsifier_canary_id", self.falsifier_canary_id),
        ):
            _require_text(name, value)
        if len(
            {
                self.positive_canary_id,
                self.nearest_negative_canary_id,
                self.falsifier_canary_id,
            }
        ) != 3:
            raise ValueError("classifier canary references must be distinct")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "family": self.family,
            "kind": self.kind.value,
            "proposition": self.proposition,
            "primary_witness": self.primary_witness,
            "exact_transformation": self.exact_transformation,
            "preconditions": list(self.preconditions),
            "positive_canary_id": self.positive_canary_id,
            "nearest_negative_canary_id": self.nearest_negative_canary_id,
            "falsifier_canary_id": self.falsifier_canary_id,
            "held_out_result": self.held_out_result.value,
            "maximum_claim": self.maximum_claim,
            "forbidden_uses": list(self.forbidden_uses),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USClassifierProjectionProof:
    """Exact comparison proof for one bounded classifier transformation."""

    rule_id: str
    materialized_digest: str
    projected_digest: str
    oracle_digest: str
    transformation_witness: str
    closes_complete_residual: bool

    def __post_init__(self) -> None:
        _require_text("rule_id", self.rule_id)
        for name, value in (
            ("materialized_digest", self.materialized_digest),
            ("projected_digest", self.projected_digest),
            ("oracle_digest", self.oracle_digest),
        ):
            _require_digest(name, value)
        _require_text("transformation_witness", self.transformation_witness)

    @property
    def exact(self) -> bool:
        return self.closes_complete_residual and self.projected_digest == self.oracle_digest

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "materialized_digest": self.materialized_digest,
            "projected_digest": self.projected_digest,
            "oracle_digest": self.oracle_digest,
            "transformation_witness": self.transformation_witness,
            "closes_complete_residual": self.closes_complete_residual,
            "exact": self.exact,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USClassifierAdmission:
    """Result of validating one classifier claim against its proof and canaries."""

    rule_id: str
    status: ClassifierAdmissionStatus
    failure_rule_ids: tuple[str, ...] = ()
    false_accept_count: int = 0
    canary_count: int = 0
    proof_exact: bool = False
    compact_full_parity_proven: bool = False
    replay_authorized: bool = False
    execution_authorized: bool = False

    def __post_init__(self) -> None:
        _require_text("rule_id", self.rule_id)
        if not isinstance(self.status, ClassifierAdmissionStatus):
            raise TypeError("status must be ClassifierAdmissionStatus")
        if self.false_accept_count < 0 or self.canary_count < 0:
            raise ValueError("canary counts cannot be negative")
        if self.replay_authorized or self.execution_authorized:
            raise ValueError("classifier admission cannot authorize replay or execution")

    @property
    def admitted(self) -> bool:
        return self.status is ClassifierAdmissionStatus.ADMITTED

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "status": self.status.value,
            "failure_rule_ids": list(self.failure_rule_ids),
            "false_accept_count": self.false_accept_count,
            "canary_count": self.canary_count,
            "proof_exact": self.proof_exact,
            "compact_full_parity_proven": self.compact_full_parity_proven,
            "replay_authorized": False,
            "execution_authorized": False,
        }


def _canary_index(canaries: Iterable[USClassifierCanary]) -> dict[str, USClassifierCanary]:
    result: dict[str, USClassifierCanary] = {}
    for canary in canaries:
        if canary.canary_id in result:
            raise ValueError(f"duplicate classifier canary id: {canary.canary_id}")
        result[canary.canary_id] = canary
    return result


def evaluate_classifier_admission(
    rule: USClassifierRule,
    canaries: Iterable[USClassifierCanary],
    proof: USClassifierProjectionProof | None,
    *,
    compact_full_parity_proven: bool,
) -> USClassifierAdmission:
    """Validate one matrix row without granting any execution authority.

    The nearest replay-bug canary is checked before a positive canary.  A false
    accept therefore remains a held-out result even when the broad projection
    happens to close a positive example.  A missing proof or incomplete
    transformation is a residual, not an oracle-suspect promotion.
    """

    indexed = _canary_index(canaries)
    failures: list[str] = []
    selected: list[USClassifierCanary] = []
    for canary_id, kind in (
        (rule.positive_canary_id, ClassifierCanaryKind.POSITIVE),
        (rule.nearest_negative_canary_id, ClassifierCanaryKind.NEAREST_REPLAY_BUG),
        (rule.falsifier_canary_id, ClassifierCanaryKind.FALSIFIER),
    ):
        canary = indexed.get(canary_id)
        if canary is None:
            failures.append(US_CLASSIFIER_CANARY_MISSING_RULE_ID)
            continue
        selected.append(canary)
        if canary.rule_id != rule.rule_id or canary.kind is not kind:
            failures.append(US_CLASSIFIER_CANARY_EXPECTATION_RULE_ID)
        if not canary.accepted:
            if kind is ClassifierCanaryKind.NEAREST_REPLAY_BUG:
                failures.append(US_CLASSIFIER_NEAREST_REPLAY_BUG_RULE_ID)
            elif kind is ClassifierCanaryKind.FALSIFIER:
                failures.append(US_CLASSIFIER_FALSIFIER_RULE_ID)
            else:
                failures.append(US_CLASSIFIER_CANARY_EXPECTATION_RULE_ID)
        if kind is not ClassifierCanaryKind.POSITIVE and canary.observed is CanaryDisposition.PASS:
            failures.append(US_CLASSIFIER_NEAREST_REPLAY_BUG_RULE_ID if kind is ClassifierCanaryKind.NEAREST_REPLAY_BUG else US_CLASSIFIER_FALSIFIER_RULE_ID)

    proof_exact = proof is not None and proof.rule_id == rule.rule_id and proof.exact
    if proof is None or proof.rule_id != rule.rule_id or not proof.exact:
        failures.append(US_CLASSIFIER_PROJECTION_NOT_CLOSED_RULE_ID)
    if not compact_full_parity_proven:
        failures.append(US_CLASSIFIER_COMPACT_PARITY_RULE_ID)
    if rule.held_out_result is not HeldOutResult.CLOSED:
        failures.append(US_CLASSIFIER_PROJECTION_NOT_CLOSED_RULE_ID)

    # Preserve first occurrence order while keeping the receipt deterministic.
    failure_tuple = tuple(dict.fromkeys(failures))
    false_accept_count = sum(
        canary.observed is CanaryDisposition.PASS
        for canary in selected
        if canary.kind is not ClassifierCanaryKind.POSITIVE
    )
    if false_accept_count:
        status = ClassifierAdmissionStatus.HELD_OUT
    elif proof is None or not proof_exact:
        status = ClassifierAdmissionStatus.RESIDUAL
    elif failure_tuple:
        status = ClassifierAdmissionStatus.HELD_OUT
    else:
        status = ClassifierAdmissionStatus.ADMITTED
    return USClassifierAdmission(
        rule_id=rule.rule_id,
        status=status,
        failure_rule_ids=failure_tuple,
        false_accept_count=false_accept_count,
        canary_count=len(selected),
        proof_exact=proof_exact,
        compact_full_parity_proven=compact_full_parity_proven,
    )


@dataclass(frozen=True, slots=True)
class USClassifierAdmissionMatrix:
    """Complete matrix result with false-accept accounting."""

    rules: tuple[USClassifierRule, ...]
    admissions: tuple[USClassifierAdmission, ...]
    compact_full_parity_proven: bool
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        rule_ids = tuple(rule.rule_id for rule in self.rules)
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("classifier matrix contains duplicate rule ids")
        if {admission.rule_id for admission in self.admissions} != set(rule_ids):
            raise ValueError("classifier matrix admissions do not cover every rule")
        if self.replay_authorized:
            raise ValueError("classifier matrix cannot authorize replay")

    @property
    def false_accept_count(self) -> int:
        return sum(admission.false_accept_count for admission in self.admissions)

    @property
    def admitted_rule_ids(self) -> tuple[str, ...]:
        return tuple(
            admission.rule_id
            for admission in self.admissions
            if admission.status is ClassifierAdmissionStatus.ADMITTED
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule": US_CLASSIFIER_MATRIX_RULE_ID,
            "rules": [rule.to_jsonable() for rule in self.rules],
            "admissions": [admission.to_jsonable() for admission in self.admissions],
            "compact_full_parity_proven": self.compact_full_parity_proven,
            "false_accept_count": self.false_accept_count,
            "admitted_rule_ids": list(self.admitted_rule_ids),
            "replay_authorized": False,
        }


def evaluate_classifier_matrix(
    rules: Sequence[USClassifierRule],
    canaries: Iterable[USClassifierCanary],
    proofs: Mapping[str, USClassifierProjectionProof],
    *,
    compact_full_parity_proven: bool,
) -> USClassifierAdmissionMatrix:
    """Evaluate every inventoried rule and preserve every residual."""

    rules_tuple = tuple(rules)
    index = _canary_index(canaries)
    admissions = tuple(
        evaluate_classifier_admission(
            rule,
            index.values(),
            proofs.get(rule.rule_id),
            compact_full_parity_proven=compact_full_parity_proven,
        )
        for rule in rules_tuple
    )
    return USClassifierAdmissionMatrix(
        rules=rules_tuple,
        admissions=admissions,
        compact_full_parity_proven=compact_full_parity_proven,
    )


def evaluate_classifier_matrix_from_measurement(
    rules: Sequence[USClassifierRule],
    canaries: Iterable[USClassifierCanary],
    proofs: Mapping[str, USClassifierProjectionProof],
    measurement: "USMeasurementAccount",
) -> USClassifierAdmissionMatrix:
    """Admit projections only against the current typed measurement artifact.

    The compact/full parity bit is read from the measurement's own
    :class:`MeasurementParity`; callers cannot supply a detached boolean from a
    different run.  A blocked parity proof remains a matrix residual and never
    becomes replay authority.
    """

    from lawvm.us_federal.measurement import USMeasurementAccount

    if not isinstance(measurement, USMeasurementAccount):
        raise TypeError("evaluate_classifier_matrix_from_measurement requires a USMeasurementAccount")
    parity = measurement.compact_full_parity
    return evaluate_classifier_matrix(
        rules,
        canaries,
        proofs,
        compact_full_parity_proven=parity.ok,
    )


# ---------------------------------------------------------------------------
# Current projection inventory and canary seed
# ---------------------------------------------------------------------------


_FORBIDDEN_PROJECTION_USES = (
    "rewrite materialized legal text",
    "mint or widen a LegalOperation",
    "select a target by raw-text similarity",
    "replace a missing official manifestation",
)


def _inventory_rule(
    rule_id: str,
    family: str,
    proposition: str,
    witness: str,
    transformation: str,
    maximum_claim: str,
) -> USClassifierRule:
    prefix = rule_id
    return USClassifierRule(
        rule_id=rule_id,
        family=family,
        kind=ClassifierRuleKind.ORACLE_PROJECTION,
        proposition=proposition,
        primary_witness=witness,
        exact_transformation=transformation,
        preconditions=(
            "typed source operation or source finding is present",
            "named target and source manifestation are complete",
            "the bounded transformation closes the complete residual",
        ),
        positive_canary_id=f"{prefix}:positive",
        nearest_negative_canary_id=f"{prefix}:nearest-replay-bug",
        falsifier_canary_id=f"{prefix}:falsifier",
        held_out_result=HeldOutResult.UNASSESSED,
        maximum_claim=maximum_claim,
        forbidden_uses=_FORBIDDEN_PROJECTION_USES,
    )


def inventory_us_classifier_rules() -> tuple[USClassifierRule, ...]:
    """Return the explicit inventory of current oracle/codification classifiers."""

    return (
        _inventory_rule(
            "us_dry_run_residual_materialized_text_mismatch_with_oracle",
            "oracle_editorial_normalization",
            "The complete bounded editorial comparison projection, if any, explains only the remaining oracle surface delta.",
            "typed operations plus complete before/after section bodies",
            "apply the named comparison normalizer to both rendered strings",
            "classify a complete comparison residual; never claim replay equivalence",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_duplicate_section_label",
            "oracle_duplicate_label",
            "An ambiguous duplicate after-edition label remains an oracle-side residual when the source-faithful text matches one retained candidate.",
            "all retained duplicate candidates and the source-faithful materialization",
            "compare against each explicitly retained candidate without selecting one",
            "preserve ambiguity and do not choose a node by iteration order",
        ),
        _inventory_rule(
            "us_dry_run_residual_source_truncated_payload",
            "source_truncation",
            "A source-owned payload is truncated only when an independently related official manifestation proves the continuation or a typed extractor audit proves loss.",
            "typed payload, source span, and alternate official manifestation",
            "classify the source-footing residual without synthesizing the missing body",
            "attribute the residual to a source lane; do not excuse an ordinary replay defect",
        ),
        _inventory_rule(
            "us_dry_run_residual_olrc_grammar_cleanup",
            "oracle_grammar_cleanup",
            "A bounded OLRC grammar cleanup may explain a retained source-faithful grammatical form.",
            "source-owned deletion plus complete after-edition comparison",
            "compare the exact named grammatical substitution only",
            "explain one witnessed editorial cleanup, not general prose repair",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_retained_title_scope_strike",
            "oracle_retained_scope_strike",
            "An official after-edition may retain text that a source-owned title-wide strike removed.",
            "typed each-place operation and exact changed section",
            "project only the named retained phrase for comparison",
            "never suppress or reverse the source operation",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_cross_reference_rekey",
            "oracle_cross_reference_rekey",
            "A complete source-backed cross-reference rekey may be editorial on the after-edition surface.",
            "typed USC reference operands and complete after text",
            "compare the unique old/new reference pair without rewriting state",
            "one unique citation projection only",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_act_section_reference_rekey",
            "oracle_act_reference_rekey",
            "An Act-relative reference may be rendered as its codified section in the after-edition.",
            "typed Act-relative-to-codified mapping",
            "project the exact mapped reference for comparison",
            "never use a codification mapping as enacted mutation authority",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_act_section_reference_typo",
            "oracle_act_reference_typo",
            "An after-edition Act-reference projection may carry one label character defect against a typed codification mapping.",
            "typed Act-relative-to-codified mapping, complete source citation, and unique after-edition candidate",
            "project the complete source citation to the unique one-character oracle candidate only when the full comparison closes",
            "never use a codification mapping or an oracle typo as enacted mutation authority",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_act_section_insert_catchline_rekey",
            "oracle_insert_catchline_rekey",
            "An inserted catchline and Act-relative citation may be omitted/rekeyed by the after-edition projection.",
            "typed inserted payload and exact after-edition body",
            "remove only the witnessed catchline and rekey the citation in comparison",
            "do not drop source-owned catchline or citation from legal state",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_typed_insert_usc_reference_projection",
            "oracle_typed_insert_usc_reference",
            "A typed inserted paragraph may project a named-Act citation and explicit USC reference to the codified after-edition surface.",
            "typed inserted paragraph, complete source citation, and unique codified after-edition reference",
            "project only the complete source citation to the unique matching section-of-title surface",
            "never use an inserted-reference projection as replay authority or rewrite the enacted citation",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_typed_insert_quote_wrapper_projection",
            "oracle_typed_insert_quote_wrapper",
            "A fresh typed section insert may differ from the annual-edition surface only by USLM wrapper and quote-glyph characters.",
            "one typed section child, an empty before edition, a source quote boundary, and exact quote-deletion closure",
            "delete only the declared editorial quote characters in the comparison projection",
            "never strip quotes from replay text or classify a non-fresh/multi-operation composition",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_typed_subsection_catchline_projection",
            "oracle_typed_subsection_catchline",
            "A compound typed subsection replacement may carry subsection and nested paragraph catchlines that the section-body after-edition omits.",
            "typed subsection replacements, unique paragraph-body anchors, and complete after-edition comparison",
            "remove only the exact typed subsection and nested paragraph catchline spans in the comparison projection",
            "never use an editorial catchline projection to rewrite source-faithful replay text",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_citation_suffix_cleanup",
            "oracle_citation_suffix",
            "The courtesy United States Code suffix may be omitted by the after-edition surface.",
            "unique typed citation in source payload",
            "delete only the exact courtesy suffix in comparison",
            "never normalize arbitrary citation text",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_subsection_heading_projection",
            "oracle_subsection_heading",
            "A subsection catchline may be projected outside the section-body comparison surface.",
            "typed subsection child and paragraph boundary",
            "compare the body after the exact catchline boundary",
            "never invent or remove a heading in legal state",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_redesignated_subsection_catchline_projection",
            "oracle_redesignated_subsection_catchline",
            "An annual-edition surface may copy a phrase from the updated section catchline into a source-renumbered subsection.",
            "typed subsection RENUMBER, unique source catchline, and typed before/after section headings",
            "remove only the bounded copied catchline phrase for comparison",
            "never add an oracle-only catchline expansion to source-faithful replay",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_retained_source_text_patch",
            "oracle_retained_source_patch",
            "A uniquely witnessed source text patch may be absent from the after-edition surface.",
            "typed selector/replacement and complete after text",
            "project the exact retained patch only when unique",
            "do not convert ambiguity into a source patch",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_punctuation_after_source_patch",
            "oracle_punctuation_boundary",
            "One comma at a source replacement boundary may be editorially omitted.",
            "typed replacement boundary and complete after text",
            "remove exactly one witnessed comma in comparison",
            "never run punctuation cleanup globally",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_boundary_space_after_source_patch",
            "oracle_boundary_space",
            "One missing word-boundary space may be restored by the after-edition surface.",
            "typed source patch boundary and complete after text",
            "insert exactly one witnessed space in comparison",
            "never repair arbitrary whitespace in legal state",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_enacted_date_expansion_after_source_patch",
            "oracle_enacted_date",
            "An enacted-date phrase may be rendered as its exact calendar date by the after-edition.",
            "typed enactment date and source patch",
            "project the exact date phrase only",
            "never infer dates from a generic year or surface similarity",
        ),
        _inventory_rule(
            "us_dry_run_residual_oracle_probable_intent_substitution",
            "oracle_probable_intent",
            "An explicit OLRC probable-intent note may explain a complete source substitution projection.",
            "typed note, matched operation ids, and complete after comparison",
            "record the note as comparison evidence without broadening the operation",
            "a note cannot authorize a second target or operation",
        ),
    )


def seed_us_classifier_canaries(
    rules: Sequence[USClassifierRule] | None = None,
) -> tuple[USClassifierCanary, ...]:
    """Seed synthetic positive and nearest-replay-bug canaries for every rule.

    These are a banked test matrix, not a held-out corpus claim.  The inventory
    remains ``UNASSESSED`` until a caller supplies complete held-out results and
    a compact/full parity proof.
    """

    selected_rules = inventory_us_classifier_rules() if rules is None else tuple(rules)
    canaries: list[USClassifierCanary] = []
    for rule in selected_rules:
        canaries.extend(
            (
                USClassifierCanary(
                    canary_id=rule.positive_canary_id,
                    rule_id=rule.rule_id,
                    kind=ClassifierCanaryKind.POSITIVE,
                    expected=CanaryDisposition.PASS,
                    observed=CanaryDisposition.PASS,
                    source_witness=f"synthetic positive witness for {rule.rule_id}",
                ),
                USClassifierCanary(
                    canary_id=rule.nearest_negative_canary_id,
                    rule_id=rule.rule_id,
                    kind=ClassifierCanaryKind.NEAREST_REPLAY_BUG,
                    expected=CanaryDisposition.REJECT,
                    observed=CanaryDisposition.REJECT,
                    source_witness=f"synthetic nearest replay-bug witness for {rule.rule_id}",
                ),
                USClassifierCanary(
                    canary_id=rule.falsifier_canary_id,
                    rule_id=rule.rule_id,
                    kind=ClassifierCanaryKind.FALSIFIER,
                    expected=CanaryDisposition.REJECT,
                    observed=CanaryDisposition.REJECT,
                    source_witness=f"synthetic falsifier witness for {rule.rule_id}",
                ),
            )
        )
    return tuple(canaries)


# ---------------------------------------------------------------------------
# Source-manifestation audit for source_truncated_payload
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class USSourceTruncationEvidence:
    """Typed comparison inputs for a source-truncation adjudication.

    The booleans are conclusions of their owning acquisition/parser/selector
    phases, not raw prose predicates.  The audit only classifies the evidence;
    it never turns a continuation found in an alternate manifestation into a
    replay payload.
    """

    section_key: str
    primary: USSourceManifestation
    alternate: USSourceManifestation | None
    relationship_proved: bool
    primary_manifestation_truncated: bool
    alternate_manifestation_complete: bool
    extractor_truncated: bool
    selector_error: bool
    compound_omission: bool
    other_event_oracle_content: bool
    primary_payload_digest: str
    alternate_payload_digest: str
    witness: str
    rule_id: str = "us_dry_run_residual_source_truncated_payload"

    def __post_init__(self) -> None:
        _require_text("section_key", self.section_key)
        _require_digest("primary_payload_digest", self.primary_payload_digest)
        _require_digest("alternate_payload_digest", self.alternate_payload_digest)
        _require_text("witness", self.witness)
        if self.primary.status is not USSourceStatus.AVAILABLE:
            raise ValueError("primary manifestation must be available for an audit")
        if self.alternate is not None and not isinstance(
            self.alternate, USSourceManifestation
        ):
            raise TypeError("alternate must be USSourceManifestation or None")

    @property
    def alternate_is_related(self) -> bool:
        if self.alternate is None:
            return False
        return self.alternate.request.relation_to == self.primary.request.source_id

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "section_key": self.section_key,
            "primary": self.primary.to_jsonable(),
            "alternate": self.alternate.to_jsonable() if self.alternate is not None else None,
            "relationship_proved": self.relationship_proved,
            "alternate_is_related": self.alternate_is_related,
            "primary_manifestation_truncated": self.primary_manifestation_truncated,
            "alternate_manifestation_complete": self.alternate_manifestation_complete,
            "extractor_truncated": self.extractor_truncated,
            "selector_error": self.selector_error,
            "compound_omission": self.compound_omission,
            "other_event_oracle_content": self.other_event_oracle_content,
            "primary_payload_digest": self.primary_payload_digest,
            "alternate_payload_digest": self.alternate_payload_digest,
            "witness": self.witness,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class USSourceTruncationAudit:
    """Terminal owner for one source-truncation evidence row."""

    section_key: str
    classification: SourceTruncationKind
    rule_id: str
    message: str
    primary_source_id: str
    alternate_source_id: str = ""
    replay_authorized: bool = False
    execution_authorized: bool = False

    def __post_init__(self) -> None:
        _require_text("section_key", self.section_key)
        _require_text("rule_id", self.rule_id)
        _require_text("message", self.message)
        _require_text("primary_source_id", self.primary_source_id)
        if self.execution_authorized or self.replay_authorized:
            raise ValueError("source truncation evidence cannot authorize execution")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "section_key": self.section_key,
            "classification": self.classification.value,
            "rule_id": self.rule_id,
            "message": self.message,
            "primary_source_id": self.primary_source_id,
            "alternate_source_id": self.alternate_source_id,
            "replay_authorized": False,
            "execution_authorized": False,
        }


def audit_source_truncated_payload(
    evidence: USSourceTruncationEvidence,
) -> USSourceTruncationAudit:
    """Classify a source-truncation residual using explicit manifestations.

    Relationship and availability checks are deliberately first.  A tempting
    alternate with no declared relationship cannot exculpate a replay mismatch.
    Selector and compound ownership then outrank source truncation, because a
    wrong target or omitted sibling is a LawVM/source-compilation issue rather
    than an editorial projection.  The returned audit is never replay authority.
    """

    alternate_id = evidence.alternate.request.source_id if evidence.alternate else ""
    if (
        evidence.alternate is None
        or evidence.alternate.status is not USSourceStatus.AVAILABLE
        or not evidence.relationship_proved
        or not evidence.alternate_is_related
    ):
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.UNRESOLVED,
            rule_id=US_SOURCE_TRUNCATED_RELATIONSHIP_RULE_ID,
            message="alternate official manifestation is absent or its relationship is unproved",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    if evidence.selector_error:
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.SELECTOR_ERROR,
            rule_id=US_SOURCE_TRUNCATED_SELECTOR_RULE_ID,
            message="the typed selector does not resolve to the declared source target",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    if evidence.compound_omission:
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.COMPOUND_OMISSION,
            rule_id=US_SOURCE_TRUNCATED_COMPOUND_RULE_ID,
            message="a sibling operation or payload member is missing from the compound account",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    if evidence.other_event_oracle_content:
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.OTHER_EVENT_ORACLE_CONTENT,
            rule_id=US_SOURCE_TRUNCATED_OTHER_EVENT_RULE_ID,
            message="the oracle continuation is owned by another typed event",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    if evidence.primary_manifestation_truncated and evidence.alternate_manifestation_complete:
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.SOURCE_MANIFESTATION_TRUNCATION,
            rule_id=US_SOURCE_TRUNCATED_MANIFESTATION_RULE_ID,
            message="the primary official manifestation is truncated and a related manifestation is complete",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    if evidence.extractor_truncated and evidence.alternate_manifestation_complete:
        return USSourceTruncationAudit(
            section_key=evidence.section_key,
            classification=SourceTruncationKind.EXTRACTOR_TRUNCATION,
            rule_id=US_SOURCE_TRUNCATED_EXTRACTOR_RULE_ID,
            message="the related official manifestation is complete but the typed extractor lost continuation",
            primary_source_id=evidence.primary.request.source_id,
            alternate_source_id=alternate_id,
        )
    return USSourceTruncationAudit(
        section_key=evidence.section_key,
        classification=SourceTruncationKind.UNRESOLVED,
        rule_id=US_SOURCE_TRUNCATED_UNRESOLVED_RULE_ID,
        message="the supplied manifestations do not prove a bounded truncation owner",
        primary_source_id=evidence.primary.request.source_id,
        alternate_source_id=alternate_id,
    )


def source_truncation_evidence_digest(evidence: USSourceTruncationEvidence) -> str:
    """Content-address the audit inputs without making them semantic authority."""

    return "sha256:" + hashlib.sha256(
        canonical_json_bytes(evidence.to_jsonable())
    ).hexdigest()


__all__ = [
    "CanaryDisposition",
    "ClassifierAdmissionStatus",
    "ClassifierCanaryKind",
    "ClassifierRuleKind",
    "HeldOutResult",
    "SourceTruncationKind",
    "USClassifierAdmission",
    "USClassifierAdmissionMatrix",
    "USClassifierCanary",
    "USClassifierProjectionProof",
    "USClassifierRule",
    "USSourceTruncationAudit",
    "USSourceTruncationEvidence",
    "audit_source_truncated_payload",
    "digest_text",
    "evaluate_classifier_admission",
    "evaluate_classifier_matrix",
    "evaluate_classifier_matrix_from_measurement",
    "inventory_us_classifier_rules",
    "seed_us_classifier_canaries",
    "source_truncation_evidence_digest",
]
