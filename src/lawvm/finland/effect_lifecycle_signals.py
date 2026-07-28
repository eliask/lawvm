"""Typed Finland effect-lifecycle signals crossing process/replay phases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.ir import LegalAddress
from lawvm.core.promotion_chain_carriers.hashing import JsonValue
from lawvm.finland.effective_date_authority import (
    FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID,
    CrossActCommencementChange,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.helpers import _norm_num_token

EffectLifecycleOverrideScopeKind = Literal["instrument", "section", "address", "mixed"]
EffectRelationSignalKind = Literal["pending_amendment", "meta_repeal"]
EffectRelationSignalRelationKind = Literal["modifies_effect", "repeals_effect"]
EffectRelationSignalTargetResolution = Literal[
    "target_instrument_resolved",
    "target_instrument_unresolved",
]
CrossActCommencementDispositionReason = Literal[
    "accepted",
    "target_stage_absent",
    "target_stage_ambiguous",
    "target_stage_account_incomplete",
    "target_stage_blocking_finding",
    "target_stage_candidate_unmatched",
    "target_mutation_account_incomplete",
    "target_generated_effect_unmatched",
    "target_effect_stream_unexplained",
    "promotion_proofs_unproved",
    "target_act_effects_absent",
    "target_act_default_date_deviation",
    "target_effect_absent",
    "target_effect_ambiguous",
]


def _normalized_signal_string(subject: str, value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{subject} must be a string")
    return value.strip()


def _normalized_section_labels(labels: Iterable[object]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for label in labels:
        if not isinstance(label, str):
            raise TypeError("lifecycle override scope section labels must be strings")
        if not label.strip():
            continue
        cleaned.append(_norm_num_token(label))
    return tuple(cleaned)


@dataclass(frozen=True, slots=True)
class EffectLifecycleOverrideScope:
    """Typed target scope for source-backed lifecycle overrides.

    A bare legal label is not enough to identify its legal-address level. Section
    labels, exact addresses, and whole-instrument scope stay separate here so
    the effect graph never decodes a plain string by contextual guesswork.
    """

    kind: EffectLifecycleOverrideScopeKind
    labels: tuple[str, ...] = ()
    addresses: tuple[LegalAddress, ...] = ()

    def __post_init__(self) -> None:
        labels = _normalized_section_labels(self.labels)
        addresses = tuple(self.addresses)
        if not all(isinstance(address, LegalAddress) for address in addresses):
            raise TypeError("lifecycle override scope addresses must contain LegalAddress rows")
        if self.kind == "instrument":
            labels = ()
            addresses = ()
        elif self.kind == "section":
            if not labels:
                raise ValueError("section lifecycle override scope requires labels")
            addresses = ()
        elif self.kind == "address":
            if not addresses:
                raise ValueError("address lifecycle override scope requires addresses")
            labels = ()
        elif self.kind == "mixed":
            if not labels or not addresses:
                raise ValueError("mixed lifecycle override scope requires labels and addresses")
        else:
            raise ValueError(f"unknown lifecycle override scope kind: {self.kind!r}")
        object.__setattr__(self, "labels", labels)
        object.__setattr__(self, "addresses", addresses)

    @classmethod
    def instrument(cls) -> "EffectLifecycleOverrideScope":
        return cls(kind="instrument")

    @classmethod
    def sections(cls, labels: Iterable[str]) -> "EffectLifecycleOverrideScope":
        cleaned = _normalized_section_labels(labels)
        if not cleaned or cleaned == ("*",):
            return cls.instrument()
        return cls(kind="section", labels=tuple(sorted(cleaned)))

    @classmethod
    def exact_addresses(
        cls, addresses: Iterable[LegalAddress]
    ) -> "EffectLifecycleOverrideScope":
        cleaned = tuple(sorted(tuple(addresses), key=str))
        if not cleaned:
            return cls.instrument()
        return cls(kind="address", addresses=cleaned)

    @classmethod
    def mixed(
        cls,
        *,
        labels: Iterable[str],
        addresses: Iterable[LegalAddress],
    ) -> "EffectLifecycleOverrideScope":
        cleaned_labels = _normalized_section_labels(labels)
        cleaned_addresses = tuple(sorted(tuple(addresses), key=str))
        if cleaned_labels and cleaned_addresses:
            return cls(kind="mixed", labels=tuple(sorted(cleaned_labels)), addresses=cleaned_addresses)
        if cleaned_addresses:
            return cls.exact_addresses(cleaned_addresses)
        return cls.sections(cleaned_labels)

    @property
    def key(self) -> str:
        if self.kind == "instrument":
            return "instrument:*"
        if self.kind == "section":
            return ",".join(f"section:{label}" for label in self.labels)
        if self.kind == "address":
            return ",".join(f"address:{address}" for address in self.addresses)
        section_part = ",".join(f"section:{label}" for label in self.labels)
        address_part = ",".join(f"address:{address}" for address in self.addresses)
        return f"mixed:{section_part}|{address_part}"

    @property
    def exact_target_address(self) -> LegalAddress | None:
        if self.kind == "address" and len(self.addresses) == 1:
            return self.addresses[0]
        return None

    def to_meta(self) -> dict[str, JsonValue]:
        row: dict[str, JsonValue] = {
            "scope_kind": self.kind,
            "scope_key": self.key,
        }
        if self.labels:
            row["scope_labels"] = list(self.labels)
        if self.addresses:
            row["scope_addresses"] = [str(address) for address in self.addresses]
        return row


@dataclass(frozen=True, slots=True)
class CrossActCommencementCandidate:
    """A source-qualified claim awaiting the final canonical-op proof."""

    qualification: FixedEntryIntoForceQualification

    def __post_init__(self) -> None:
        if (
            type(self.qualification)
            is not FixedEntryIntoForceQualification
        ):
            raise TypeError(
                "cross-act commencement candidate requires exact qualification"
            )
        qualification = self.qualification
        if (
            qualification.qualification_status
            is not FixedEntryIntoForceQualificationStatus.QUALIFIED
            or qualification.reason_code
            != FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID
            or qualification.authority is None
            or qualification.cross_act_commencement_change is None
        ):
            raise ValueError(
                "cross-act commencement candidate requires source-qualified "
                "operative and own-date authority"
            )

    @property
    def change(self) -> CrossActCommencementChange:
        change = self.qualification.cross_act_commencement_change
        if change is None:
            raise ValueError(
                "qualified cross-act candidate lost its source claim"
            )
        return change

    @property
    def rule_id(self) -> str:
        return self.change.rule_id

    def to_meta_row(self) -> dict[str, JsonValue]:
        change = self.change
        anchor = change.source_anchor
        operative_anchor = change.operative_source_anchor
        affected_document_anchor = (
            change.affected_document_source_anchor
        )
        own_authority = self.qualification.authority
        if own_authority is None:
            raise ValueError(
                "qualified cross-act candidate lost own-date authority"
            )
        return {
            "candidate_rule_id": change.rule_id,
            "source_statute": change.source_ref,
            "target_statute": change.target_statute,
            "expected_default_effective": (
                change.default_effective_date.isoformat()
            ),
            "replacement_effective": (
                change.exception_effective_date.isoformat()
            ),
            "exception_temporal_qualifier": (
                change.exception_temporal_qualifier.value
            ),
            "target_address": str(change.target_address),
            "source_locator": change.source_locator,
            "clause_text": change.schedule_clause_text,
            "source_anchor": {
                "source_artifact_id": anchor.source_artifact_id,
                "byte_offset": anchor.byte_offset,
                "byte_len": anchor.byte_len,
                "quote_hash": anchor.quote_hash,
            },
            "operative_proof": {
                "clause_text": change.operative_clause_text,
                "operative_verb": change.operative_verb.value,
                "operative_verb_text": change.operative_verb_text,
                "source_locator": change.operative_source_locator,
                "source_anchor": {
                    "source_artifact_id": (
                        operative_anchor.source_artifact_id
                    ),
                    "byte_offset": operative_anchor.byte_offset,
                    "byte_len": operative_anchor.byte_len,
                    "quote_hash": operative_anchor.quote_hash,
                },
                "affected_document_href": (
                    change.affected_document_href
                ),
                "affected_document_source_locator": (
                    change.affected_document_source_locator
                ),
                "affected_document_source_anchor": {
                    "source_artifact_id": (
                        affected_document_anchor.source_artifact_id
                    ),
                    "byte_offset": affected_document_anchor.byte_offset,
                    "byte_len": affected_document_anchor.byte_len,
                    "quote_hash": affected_document_anchor.quote_hash,
                },
            },
            "source_qualification": {
                "qualification_status": (
                    self.qualification.qualification_status.value
                ),
                "reason_code": self.qualification.reason_code,
                "own_authority_rule_id": own_authority.rule_id,
                "own_authority_source_locator": (
                    own_authority.source_locator
                ),
                "own_authority_source_anchor": (
                    own_authority.source_anchor.as_jsonable()
                ),
            },
        }


@dataclass(frozen=True, slots=True)
class CrossActCommencementProofFacts:
    """Closed final-op facts used by the cross-act authority validator."""

    canonical_operation_count: int
    canonical_stage_count: int
    target_stage_count: int
    target_stage_source_statutes: tuple[str, ...]
    target_stage_coverage_total: int
    target_stage_coverage_owned: int
    target_stage_coverage_violation: int
    target_stage_coverage_partition: bool
    target_stage_residual_count: int
    target_stage_blocking_finding_count: int
    target_stage_blocking_finding_keys: tuple[str, ...]
    target_stage_emitted_count: int
    target_stage_candidate_count: int
    target_stage_candidate_ids: tuple[str, ...]
    matched_stage_candidate_ids: tuple[str, ...]
    target_candidate_population_proved: bool
    target_candidate_set_conflict_account_proved: bool
    target_scope_confidence_proved: bool
    untrusted_scope_operation_keys: tuple[str, ...]
    target_lifecycle_stream_proved: bool
    target_temporal_event_count: int
    target_temporal_event_ids: tuple[str, ...]
    target_temporal_event_kinds: tuple[str, ...]
    target_mutation_event_count: int
    target_mutation_event_ids: tuple[str, ...]
    failed_mutation_event_ids: tuple[str, ...]
    unmatched_mutation_event_ids: tuple[str, ...]
    missing_mutation_candidate_ids: tuple[str, ...]
    required_renumber_effect_count: int
    required_renumber_effect_keys: tuple[str, ...]
    matched_renumber_effect_count: int
    matched_renumber_effect_keys: tuple[str, ...]
    unexplained_target_operation_keys: tuple[str, ...]
    target_effect_ids: tuple[str, ...]
    default_date_effect_ids: tuple[str, ...]
    deviating_effect_ids: tuple[str, ...]
    exact_target_effect_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        integer_fields = (
            ("canonical_operation_count", self.canonical_operation_count),
            ("canonical_stage_count", self.canonical_stage_count),
            ("target_stage_count", self.target_stage_count),
            (
                "target_stage_coverage_total",
                self.target_stage_coverage_total,
            ),
            (
                "target_stage_coverage_owned",
                self.target_stage_coverage_owned,
            ),
            (
                "target_stage_coverage_violation",
                self.target_stage_coverage_violation,
            ),
            (
                "target_stage_residual_count",
                self.target_stage_residual_count,
            ),
            (
                "target_stage_blocking_finding_count",
                self.target_stage_blocking_finding_count,
            ),
            (
                "target_stage_emitted_count",
                self.target_stage_emitted_count,
            ),
            (
                "target_stage_candidate_count",
                self.target_stage_candidate_count,
            ),
            (
                "target_temporal_event_count",
                self.target_temporal_event_count,
            ),
            (
                "target_mutation_event_count",
                self.target_mutation_event_count,
            ),
            (
                "required_renumber_effect_count",
                self.required_renumber_effect_count,
            ),
            (
                "matched_renumber_effect_count",
                self.matched_renumber_effect_count,
            ),
        )
        for field_name, value in integer_fields:
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"cross-act proof {field_name} must be non-negative"
                )
        if type(self.target_stage_coverage_partition) is not bool:
            raise TypeError(
                "cross-act stage coverage partition fact must be bool"
            )
        if type(self.target_candidate_population_proved) is not bool:
            raise TypeError(
                "cross-act candidate-population proof fact must be bool"
            )
        if (
            type(self.target_candidate_set_conflict_account_proved)
            is not bool
        ):
            raise TypeError(
                "cross-act candidate-set conflict proof fact must be bool"
            )
        if type(self.target_scope_confidence_proved) is not bool:
            raise TypeError(
                "cross-act scope-confidence proof fact must be bool"
            )
        if type(self.target_lifecycle_stream_proved) is not bool:
            raise TypeError(
                "cross-act lifecycle-stream proof fact must be bool"
            )
        string_tuple_fields = (
            (
                "target_stage_source_statutes",
                self.target_stage_source_statutes,
            ),
            (
                "target_stage_candidate_ids",
                self.target_stage_candidate_ids,
            ),
            (
                "target_stage_blocking_finding_keys",
                self.target_stage_blocking_finding_keys,
            ),
            (
                "matched_stage_candidate_ids",
                self.matched_stage_candidate_ids,
            ),
            (
                "untrusted_scope_operation_keys",
                self.untrusted_scope_operation_keys,
            ),
            (
                "target_temporal_event_ids",
                self.target_temporal_event_ids,
            ),
            (
                "target_temporal_event_kinds",
                self.target_temporal_event_kinds,
            ),
            (
                "target_mutation_event_ids",
                self.target_mutation_event_ids,
            ),
            (
                "failed_mutation_event_ids",
                self.failed_mutation_event_ids,
            ),
            (
                "unmatched_mutation_event_ids",
                self.unmatched_mutation_event_ids,
            ),
            (
                "missing_mutation_candidate_ids",
                self.missing_mutation_candidate_ids,
            ),
            (
                "required_renumber_effect_keys",
                self.required_renumber_effect_keys,
            ),
            (
                "matched_renumber_effect_keys",
                self.matched_renumber_effect_keys,
            ),
            (
                "unexplained_target_operation_keys",
                self.unexplained_target_operation_keys,
            ),
            ("target_effect_ids", self.target_effect_ids),
            ("default_date_effect_ids", self.default_date_effect_ids),
            ("deviating_effect_ids", self.deviating_effect_ids),
            ("exact_target_effect_ids", self.exact_target_effect_ids),
        )
        for field_name, values in string_tuple_fields:
            if (
                any(type(value) is not str or not value for value in values)
                or values != tuple(sorted(set(values)))
            ):
                raise ValueError(
                    f"cross-act proof {field_name} must be sorted unique strings"
                )
        candidate_ids = frozenset(self.target_stage_candidate_ids)
        matched_candidate_ids = frozenset(
            self.matched_stage_candidate_ids
        )
        if not matched_candidate_ids <= candidate_ids:
            raise ValueError(
                "cross-act matched stage candidates must belong to stage"
            )
        if not frozenset(self.failed_mutation_event_ids) <= frozenset(
            self.target_mutation_event_ids
        ):
            raise ValueError(
                "cross-act failed mutation events must belong to target events"
            )
        if not frozenset(self.unmatched_mutation_event_ids) <= frozenset(
            self.target_mutation_event_ids
        ):
            raise ValueError(
                "cross-act unmatched mutation events must belong to target events"
            )
        if not frozenset(self.missing_mutation_candidate_ids) <= candidate_ids:
            raise ValueError(
                "cross-act missing mutation candidates must belong to stage"
            )
        if not frozenset(self.matched_renumber_effect_keys) <= frozenset(
            self.required_renumber_effect_keys
        ):
            raise ValueError(
                "cross-act matched renumbers must belong to required renumbers"
            )
        target_ids = frozenset(self.target_effect_ids)
        default_ids = frozenset(self.default_date_effect_ids)
        deviating_ids = frozenset(self.deviating_effect_ids)
        exact_ids = frozenset(self.exact_target_effect_ids)
        if default_ids & deviating_ids or default_ids | deviating_ids != target_ids:
            raise ValueError(
                "cross-act proof default/deviation rows must partition target effects"
            )
        if not exact_ids <= target_ids:
            raise ValueError(
                "cross-act proof exact-target rows must belong to target effects"
            )

    def to_meta_row(self) -> dict[str, JsonValue]:
        return {
            "canonical_operation_count": self.canonical_operation_count,
            "canonical_stage_count": self.canonical_stage_count,
            "target_stage_count": self.target_stage_count,
            "target_stage_source_statutes": list(
                self.target_stage_source_statutes
            ),
            "target_stage_coverage_total": (
                self.target_stage_coverage_total
            ),
            "target_stage_coverage_owned": (
                self.target_stage_coverage_owned
            ),
            "target_stage_coverage_violation": (
                self.target_stage_coverage_violation
            ),
            "target_stage_coverage_partition": (
                self.target_stage_coverage_partition
            ),
            "target_stage_residual_count": (
                self.target_stage_residual_count
            ),
            "target_stage_blocking_finding_count": (
                self.target_stage_blocking_finding_count
            ),
            "target_stage_blocking_finding_keys": list(
                self.target_stage_blocking_finding_keys
            ),
            "target_stage_emitted_count": (
                self.target_stage_emitted_count
            ),
            "target_stage_candidate_count": (
                self.target_stage_candidate_count
            ),
            "target_stage_candidate_ids": list(
                self.target_stage_candidate_ids
            ),
            "matched_stage_candidate_ids": list(
                self.matched_stage_candidate_ids
            ),
            "target_candidate_population_proved": (
                self.target_candidate_population_proved
            ),
            "target_candidate_set_conflict_account_proved": (
                self.target_candidate_set_conflict_account_proved
            ),
            "target_scope_confidence_proved": (
                self.target_scope_confidence_proved
            ),
            "untrusted_scope_operation_keys": list(
                self.untrusted_scope_operation_keys
            ),
            "target_lifecycle_stream_proved": (
                self.target_lifecycle_stream_proved
            ),
            "target_temporal_event_count": (
                self.target_temporal_event_count
            ),
            "target_temporal_event_ids": list(
                self.target_temporal_event_ids
            ),
            "target_temporal_event_kinds": list(
                self.target_temporal_event_kinds
            ),
            "target_mutation_event_count": (
                self.target_mutation_event_count
            ),
            "target_mutation_event_ids": list(
                self.target_mutation_event_ids
            ),
            "failed_mutation_event_ids": list(
                self.failed_mutation_event_ids
            ),
            "unmatched_mutation_event_ids": list(
                self.unmatched_mutation_event_ids
            ),
            "missing_mutation_candidate_ids": list(
                self.missing_mutation_candidate_ids
            ),
            "required_renumber_effect_count": (
                self.required_renumber_effect_count
            ),
            "required_renumber_effect_keys": list(
                self.required_renumber_effect_keys
            ),
            "matched_renumber_effect_count": (
                self.matched_renumber_effect_count
            ),
            "matched_renumber_effect_keys": list(
                self.matched_renumber_effect_keys
            ),
            "unexplained_target_operation_keys": list(
                self.unexplained_target_operation_keys
            ),
            "target_effect_ids": list(self.target_effect_ids),
            "default_date_effect_ids": list(self.default_date_effect_ids),
            "deviating_effect_ids": list(self.deviating_effect_ids),
            "exact_target_effect_ids": list(self.exact_target_effect_ids),
            "target_effect_count": len(self.target_effect_ids),
            "exact_target_effect_count": len(
                self.exact_target_effect_ids
            ),
        }


@dataclass(frozen=True, slots=True)
class CrossActCommencementDisposition:
    """Final acceptance/rejection receipt for one banked candidate."""

    candidate: CrossActCommencementCandidate
    reason_code: CrossActCommencementDispositionReason
    proof_facts: CrossActCommencementProofFacts
    authorization: ExecutionAuthorization

    def __post_init__(self) -> None:
        if type(self.candidate) is not CrossActCommencementCandidate:
            raise TypeError(
                "cross-act commencement disposition requires exact candidate"
            )
        if self.reason_code not in {
            "accepted",
            "target_stage_absent",
            "target_stage_ambiguous",
            "target_stage_account_incomplete",
            "target_stage_blocking_finding",
            "target_stage_candidate_unmatched",
            "target_mutation_account_incomplete",
            "target_generated_effect_unmatched",
            "target_effect_stream_unexplained",
            "promotion_proofs_unproved",
            "target_act_effects_absent",
            "target_act_default_date_deviation",
            "target_effect_absent",
            "target_effect_ambiguous",
        }:
            raise ValueError(
                "cross-act commencement disposition has unknown reason code"
            )
        if type(self.proof_facts) is not CrossActCommencementProofFacts:
            raise TypeError(
                "cross-act commencement disposition requires exact proof facts"
            )
        if type(self.authorization) is not ExecutionAuthorization:
            raise TypeError(
                "cross-act commencement disposition requires ExecutionAuthorization"
            )
        if (
            self.authorization.authorization_rule_id
            != FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID
        ):
            raise ValueError(
                "cross-act commencement disposition authorization rule disagrees"
            )
        accepted = self.reason_code == "accepted"
        expected_authorization_status = (
            "authorized" if accepted else "rejected"
        )
        expected_strict_disposition = "record" if accepted else "block"
        expected_quirks_disposition = "apply" if accepted else "block"
        if (
            self.authorization.executable is not accepted
            or self.authorization.effect_execution_authorization
            is not accepted
            or self.authorization.authorization_status
            != expected_authorization_status
            or self.authorization.owner_phase
            != "finland.replay_product_assembly.cross_act_commencement"
            or self.authorization.strict_disposition
            != expected_strict_disposition
            or self.authorization.quirks_disposition
            != expected_quirks_disposition
            or self.authorization.validator_status != self.reason_code
            or self.authorization.safe_default
            != "preserve_original_effect_commencement"
        ):
            raise ValueError(
                "cross-act disposition status disagrees with execution authorization"
            )
        facts = self.proof_facts
        if accepted and (
            facts.target_stage_count != 1
            or facts.target_stage_source_statutes
            != (self.candidate.change.target_statute,)
            or not facts.target_stage_coverage_partition
            or facts.target_stage_coverage_total
            != facts.target_stage_emitted_count
            or facts.target_stage_coverage_owned
            != facts.target_stage_emitted_count
            or facts.target_stage_coverage_violation
            or facts.target_stage_residual_count
            or facts.target_stage_blocking_finding_count
            or facts.target_stage_blocking_finding_keys
            or facts.target_stage_candidate_count
            != facts.target_stage_emitted_count
            or facts.target_stage_candidate_count
            != len(facts.target_stage_candidate_ids)
            or facts.matched_stage_candidate_ids
            != facts.target_stage_candidate_ids
            or not facts.target_candidate_population_proved
            or not facts.target_candidate_set_conflict_account_proved
            or not facts.target_scope_confidence_proved
            or facts.untrusted_scope_operation_keys
            or not facts.target_lifecycle_stream_proved
            or facts.target_temporal_event_count
            != len(facts.target_temporal_event_ids)
            or facts.failed_mutation_event_ids
            or facts.unmatched_mutation_event_ids
            or facts.missing_mutation_candidate_ids
            or facts.target_mutation_event_count
            != len(facts.target_mutation_event_ids)
            or facts.required_renumber_effect_count
            != len(facts.required_renumber_effect_keys)
            or facts.matched_renumber_effect_count
            != facts.required_renumber_effect_count
            or facts.matched_renumber_effect_keys
            != facts.required_renumber_effect_keys
            or facts.unexplained_target_operation_keys
            or not facts.target_effect_ids
            or facts.deviating_effect_ids
            or facts.default_date_effect_ids
            != facts.target_effect_ids
            or len(facts.exact_target_effect_ids) != 1
        ):
            raise ValueError(
                "accepted cross-act disposition lacks complete exact/default proof"
            )

    @property
    def accepted(self) -> bool:
        return self.reason_code == "accepted"

    def to_meta_row(self) -> dict[str, JsonValue]:
        return {
            "disposition_reason": self.reason_code,
            "candidate": self.candidate.to_meta_row(),
            "proof_facts": self.proof_facts.to_meta_row(),
            "execution_authorization": self.authorization.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class EffectLifecycleOverride:
    """Source instruction that changes another amendment effect's lifecycle."""

    source_statute: str
    target_statute: str
    scope: EffectLifecycleOverrideScope
    context: str
    effective: str = ""
    expiry: str = ""
    expected_effective: str = ""
    cross_act_candidate: CrossActCommencementCandidate | None = None
    cross_act_disposition: CrossActCommencementDisposition | None = None

    def __post_init__(self) -> None:
        source_statute = _normalized_signal_string(
            "EffectLifecycleOverride.source_statute",
            self.source_statute,
        )
        target_statute = _normalized_signal_string(
            "EffectLifecycleOverride.target_statute",
            self.target_statute,
        )
        context = _normalized_signal_string("EffectLifecycleOverride.context", self.context)
        effective = _normalized_signal_string(
            "EffectLifecycleOverride.effective",
            self.effective,
        )
        expiry = _normalized_signal_string("EffectLifecycleOverride.expiry", self.expiry)
        expected_effective = _normalized_signal_string(
            "EffectLifecycleOverride.expected_effective",
            self.expected_effective,
        )
        if not source_statute:
            raise ValueError("lifecycle override source_statute must be non-empty")
        if not target_statute:
            raise ValueError("lifecycle override target_statute must be non-empty")
        if not context:
            raise ValueError("lifecycle override context must be non-empty")
        if not effective and not expiry:
            raise ValueError("lifecycle override requires effective or expiry")
        if context in {
            "accepted_cross_act_commencement_change",
            "candidate_cross_act_commencement_change",
            "rejected_cross_act_commencement_change",
        } and (
            not effective
            or expiry
            or self.scope.exact_target_address is None
        ):
            raise ValueError(
                "cross-act commencement override requires one exact effective-only target"
            )
        if (
            self.cross_act_candidate is not None
            and type(self.cross_act_candidate)
            is not CrossActCommencementCandidate
        ):
            raise TypeError(
                "lifecycle override cross-act candidate must use exact carrier"
            )
        if (
            self.cross_act_disposition is not None
            and type(self.cross_act_disposition)
            is not CrossActCommencementDisposition
        ):
            raise TypeError(
                "lifecycle override cross-act disposition must use exact carrier"
            )
        typed_cross_act = (
            self.cross_act_disposition.candidate
            if self.cross_act_disposition is not None
            else self.cross_act_candidate
        )
        if (
            self.cross_act_candidate is not None
            and self.cross_act_disposition is not None
        ):
            raise ValueError(
                "lifecycle override cannot carry candidate and disposition together"
            )
        if context.startswith(("accepted_cross_act_", "candidate_cross_act_", "rejected_cross_act_")) and (
            typed_cross_act is None
        ):
            raise ValueError(
                "cross-act lifecycle context cannot stand in for a typed carrier"
            )
        if typed_cross_act is not None and not expected_effective:
            raise ValueError(
                "cross-act commencement carrier requires its expected default date"
            )
        if typed_cross_act is not None:
            change = typed_cross_act.change
            expected_context = (
                "candidate_cross_act_commencement_change"
                if self.cross_act_disposition is None
                else (
                    "accepted_cross_act_commencement_change"
                    if self.cross_act_disposition.accepted
                    else "rejected_cross_act_commencement_change"
                )
            )
            if (
                context != expected_context
                or source_statute != change.source_ref
                or target_statute != change.target_statute
                or self.scope.exact_target_address
                != change.target_address
                or effective
                != change.exception_effective_date.isoformat()
                or expected_effective
                != change.default_effective_date.isoformat()
            ):
                raise ValueError(
                    "cross-act lifecycle projection disagrees with typed carrier"
                )
        object.__setattr__(self, "source_statute", source_statute)
        object.__setattr__(self, "target_statute", target_statute)
        object.__setattr__(self, "context", context)
        object.__setattr__(self, "effective", effective)
        object.__setattr__(self, "expiry", expiry)
        object.__setattr__(self, "expected_effective", expected_effective)

    @classmethod
    def from_cross_act_candidate(
        cls,
        candidate: CrossActCommencementCandidate,
    ) -> "EffectLifecycleOverride":
        change = candidate.change
        return cls(
            source_statute=change.source_ref,
            target_statute=change.target_statute,
            scope=EffectLifecycleOverrideScope.exact_addresses(
                (change.target_address,)
            ),
            context="candidate_cross_act_commencement_change",
            effective=change.exception_effective_date.isoformat(),
            expected_effective=change.default_effective_date.isoformat(),
            cross_act_candidate=candidate,
        )

    @classmethod
    def from_cross_act_disposition(
        cls,
        disposition: CrossActCommencementDisposition,
    ) -> "EffectLifecycleOverride":
        candidate = disposition.candidate
        change = candidate.change
        return cls(
            source_statute=change.source_ref,
            target_statute=change.target_statute,
            scope=EffectLifecycleOverrideScope.exact_addresses(
                (change.target_address,)
            ),
            context=(
                "accepted_cross_act_commencement_change"
                if disposition.accepted
                else "rejected_cross_act_commencement_change"
            ),
            effective=change.exception_effective_date.isoformat(),
            expected_effective=change.default_effective_date.isoformat(),
            cross_act_disposition=disposition,
        )

    def to_meta_row(self) -> dict[str, JsonValue]:
        row = {
            "source_statute": self.source_statute,
            "target_statute": self.target_statute,
            "context": self.context,
            **self.scope.to_meta(),
        }
        if self.effective:
            row["effective"] = self.effective
        if self.expiry:
            row["expiry"] = self.expiry
        if self.expected_effective:
            row["expected_effective"] = self.expected_effective
        if self.cross_act_candidate is not None:
            row["cross_act_candidate"] = (
                self.cross_act_candidate.to_meta_row()
            )
        if self.cross_act_disposition is not None:
            row["cross_act_disposition"] = (
                self.cross_act_disposition.to_meta_row()
            )
        return row


@dataclass(frozen=True, slots=True)
class EffectRelationSignal:
    """Typed source instruction relating one amendment instrument/effect to another."""

    signal_kind: EffectRelationSignalKind
    relation_kind: EffectRelationSignalRelationKind
    source_statute: str
    target_statute: str = ""
    target_title: str = ""
    base_parent_id: str = ""
    route_reason: str = ""
    message: str = ""
    source_finding: str = ""
    target_resolution: EffectRelationSignalTargetResolution = "target_instrument_unresolved"

    def __post_init__(self) -> None:
        signal_kind = _normalized_signal_string(
            "EffectRelationSignal.signal_kind",
            self.signal_kind,
        )
        relation_kind = _normalized_signal_string(
            "EffectRelationSignal.relation_kind",
            self.relation_kind,
        )
        source_statute = _normalized_signal_string(
            "EffectRelationSignal.source_statute",
            self.source_statute,
        )
        target_statute = _normalized_signal_string(
            "EffectRelationSignal.target_statute",
            self.target_statute,
        )
        target_title = _normalized_signal_string(
            "EffectRelationSignal.target_title",
            self.target_title,
        )
        base_parent_id = _normalized_signal_string(
            "EffectRelationSignal.base_parent_id",
            self.base_parent_id,
        )
        route_reason = _normalized_signal_string(
            "EffectRelationSignal.route_reason",
            self.route_reason,
        )
        message = _normalized_signal_string("EffectRelationSignal.message", self.message)
        source_finding = _normalized_signal_string(
            "EffectRelationSignal.source_finding",
            self.source_finding,
        )
        if signal_kind not in {"pending_amendment", "meta_repeal"}:
            raise ValueError(f"unknown effect relation signal kind: {self.signal_kind!r}")
        if relation_kind not in {"modifies_effect", "repeals_effect"}:
            raise ValueError(f"unknown effect relation signal relation kind: {self.relation_kind!r}")
        if not source_statute:
            raise ValueError("effect relation signal source_statute must be non-empty")
        if signal_kind == "pending_amendment" and relation_kind != "modifies_effect":
            raise ValueError("pending amendment relation signal must modify an effect")
        if signal_kind == "meta_repeal" and relation_kind != "repeals_effect":
            raise ValueError("meta-repeal relation signal must repeal an effect")
        target_resolution = _normalized_signal_string(
            "EffectRelationSignal.target_resolution",
            self.target_resolution,
        )
        if target_resolution not in {
            "target_instrument_resolved",
            "target_instrument_unresolved",
        }:
            raise ValueError(
                f"unknown effect relation signal target resolution: {self.target_resolution!r}"
            )
        if target_resolution == "target_instrument_resolved" and not target_statute:
            raise ValueError("resolved target-instrument relation signal requires target_statute")
        object.__setattr__(self, "signal_kind", signal_kind)
        object.__setattr__(self, "relation_kind", relation_kind)
        object.__setattr__(self, "source_statute", source_statute)
        object.__setattr__(self, "target_statute", target_statute)
        object.__setattr__(self, "target_title", target_title)
        object.__setattr__(self, "base_parent_id", base_parent_id)
        object.__setattr__(self, "route_reason", route_reason)
        object.__setattr__(self, "message", message)
        object.__setattr__(self, "source_finding", source_finding)
        object.__setattr__(self, "target_resolution", target_resolution)

    @classmethod
    def pending_amendment(
        cls,
        *,
        source_statute: str,
        target_statute: str,
        target_title: str = "",
        base_parent_id: str = "",
        message: str = "",
        source_finding: str = "",
        target_resolution: EffectRelationSignalTargetResolution,
    ) -> "EffectRelationSignal":
        return cls(
            signal_kind="pending_amendment",
            relation_kind="modifies_effect",
            source_statute=source_statute,
            target_statute=target_statute,
            target_title=target_title,
            base_parent_id=base_parent_id,
            message=message,
            source_finding=source_finding,
            target_resolution=target_resolution,
        )

    @classmethod
    def meta_repeal(
        cls,
        *,
        source_statute: str,
        target_statute: str,
        route_reason: str = "",
        message: str = "",
        source_finding: str = "",
        target_resolution: EffectRelationSignalTargetResolution,
    ) -> "EffectRelationSignal":
        return cls(
            signal_kind="meta_repeal",
            relation_kind="repeals_effect",
            source_statute=source_statute,
            target_statute=target_statute,
            route_reason=route_reason,
            message=message,
            source_finding=source_finding,
            target_resolution=target_resolution,
        )

    def to_meta_row(self) -> dict[str, JsonValue]:
        row: dict[str, JsonValue] = {
            "signal_kind": self.signal_kind,
            "relation_kind": self.relation_kind,
            "source_statute": self.source_statute,
            "target_resolution": self.target_resolution,
        }
        if self.target_statute:
            row["target_amendment_id"] = self.target_statute
        if self.target_title:
            row["target_amendment_title"] = self.target_title
        if self.base_parent_id:
            row["base_parent_id"] = self.base_parent_id
        if self.route_reason:
            row["route_reason"] = self.route_reason
        if self.message:
            row["message"] = self.message
        if self.source_finding:
            row["source_finding"] = self.source_finding
        return row
