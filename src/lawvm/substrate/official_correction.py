"""Account-bound official corrigendum assessment.

``OfficialCorrigendumEvent`` owns the correction instrument.  The account
``SourceCorrectionRecord`` and ``SourceUnitDeltaAccount`` own its retained
lineage and exact old/new populations.  This module joins those existing
owners for one proposition-specific assessment; it does not copy the event
into a second mutation rail and it never grants replay authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.substrate.source import OfficialCorrigendumEvent
from lawvm.substrate.source_history import (
    SourceAccount,
    SourceCorrectionRecord,
    SourceHistoryResidual,
    SourceRecomputeClass,
    SourceResidualCode,
    assess_source_correction,
    check_unit_delta_account,
)


_HASH_PREFIX = "sha256:"
_HASH_LENGTH = len(_HASH_PREFIX) + 64


def _hash(value: str, field_name: str) -> None:
    if type(value) is not str or not value.startswith(_HASH_PREFIX) or len(value) != _HASH_LENGTH:
        raise ValueError(f"{field_name} must be a sha256: identifier")
    try:
        int(value[len(_HASH_PREFIX) :], 16)
    except ValueError as exc:
        raise ValueError(f"{field_name} must contain hexadecimal digest text") from exc


def _token(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip() or any(
        char.isspace() for char in value
    ):
        raise ValueError(f"{field_name} must be non-empty token text")


def _text(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty stripped text")


def _enum_value(value: object) -> str:
    return value.value if isinstance(value, Enum) else str(value)


class OfficialCorrigendumBindingVerdict(StrEnum):
    """Closed assessment outcomes for one exact correction proposition."""

    QUALIFIED = "qualified"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class OfficialCorrigendumBinding:
    """A non-authorizing assessment request over one correction event.

    The event, correction record, and delta account remain the semantic
    owners.  Only their stable ids are carried here, alongside the exact
    source-account head and the policy/protocol under which the proposition
    was assessed.
    """

    correction_event_id: str
    delta_account_id: str
    source_account_head: int
    source_account_root: str
    policy_id: str
    protocol_id: str
    proposition: str
    recorded_at: str
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.official_corrigendum_binding.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.correction_event_id, "correction_event_id")
        _hash(self.delta_account_id, "delta_account_id")
        if type(self.source_account_head) is not int or self.source_account_head < 0:
            raise ValueError("source_account_head must be a non-negative integer")
        _hash(self.source_account_root, "source_account_root")
        _token(self.policy_id, "policy_id")
        _token(self.protocol_id, "protocol_id")
        _text(self.proposition, "proposition")
        _text(self.recorded_at, "recorded_at")
        if type(self.source_evidence_refs) is not tuple:
            raise TypeError("source_evidence_refs must be a tuple")
        refs = tuple(sorted(self.source_evidence_refs))
        if any(type(value) is not str or not value.strip() or value != value.strip() for value in refs):
            raise ValueError("source_evidence_refs must contain stripped text")
        if len(refs) != len(set(refs)):
            raise ValueError("source_evidence_refs must not contain duplicates")
        object.__setattr__(self, "source_evidence_refs", refs)

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "correction_event_id": self.correction_event_id,
            "delta_account_id": self.delta_account_id,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "policy_id": self.policy_id,
            "protocol_id": self.protocol_id,
            "proposition": self.proposition,
            "recorded_at": self.recorded_at,
            "source_evidence_refs": list(self.source_evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }
        if include_id:
            body["binding_id"] = self.binding_id
        return body

    @property
    def binding_id(self) -> str:
        return leaf_hash("official_corrigendum_binding", self.to_canonical_dict(include_id=False))


@dataclass(frozen=True, slots=True)
class OfficialCorrigendumAssessment:
    """The complete, evidence-only result of one corrigendum binding check."""

    binding_id: str
    correction_event_id: str
    delta_account_id: str
    verdict: OfficialCorrigendumBindingVerdict
    old_revision_ids: tuple[str, ...]
    new_revision_ids: tuple[str, ...]
    affected_coordinate_ids: tuple[str, ...]
    instrument_ref: str
    correction_kind: str
    legal_effect: str
    effect_from: str
    recompute_class: SourceRecomputeClass
    source_account_head: int
    source_account_root: str
    source_evidence_refs: tuple[str, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.binding_id, "binding_id")
        _hash(self.correction_event_id, "correction_event_id")
        _hash(self.delta_account_id, "delta_account_id")
        for name, values in (
            ("old_revision_ids", self.old_revision_ids),
            ("new_revision_ids", self.new_revision_ids),
            ("affected_coordinate_ids", self.affected_coordinate_ids),
        ):
            if type(values) is not tuple:
                raise TypeError(f"{name} must be a tuple")
            for value in values:
                _hash(value, f"{name} item")
            if tuple(sorted(values)) != values or len(values) != len(set(values)):
                raise ValueError(f"{name} must be sorted and unique")
        for value, name in (
            (self.instrument_ref, "instrument_ref"),
            (self.correction_kind, "correction_kind"),
            (self.legal_effect, "legal_effect"),
            (self.effect_from, "effect_from"),
        ):
            if type(value) is not str or value != value.strip():
                raise ValueError(f"{name} must be stripped text")
        if not isinstance(self.verdict, OfficialCorrigendumBindingVerdict):
            raise TypeError("verdict must be OfficialCorrigendumBindingVerdict")
        if not isinstance(self.recompute_class, SourceRecomputeClass):
            raise TypeError("recompute_class must be SourceRecomputeClass")
        if type(self.source_account_head) is not int or self.source_account_head < 0:
            raise ValueError("source_account_head must be a non-negative integer")
        _hash(self.source_account_root, "source_account_root")
        if type(self.source_evidence_refs) is not tuple:
            raise TypeError("source_evidence_refs must be a tuple")
        refs = tuple(sorted(self.source_evidence_refs))
        if any(type(value) is not str or not value.strip() or value != value.strip() for value in refs):
            raise ValueError("source_evidence_refs must contain stripped text")
        object.__setattr__(self, "source_evidence_refs", refs)
        if type(self.residuals) is not tuple or any(
            type(value) is not SourceHistoryResidual for value in self.residuals
        ):
            raise TypeError("residuals must contain SourceHistoryResidual values")
        object.__setattr__(
            self,
            "residuals",
            tuple(sorted(self.residuals, key=lambda value: value.residual_id)),
        )

    @property
    def assessment_id(self) -> str:
        return leaf_hash(
            "official_corrigendum_assessment",
            self.to_canonical_dict(include_id=False),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.official_corrigendum_assessment.internal.v1",
            "binding_id": self.binding_id,
            "correction_event_id": self.correction_event_id,
            "delta_account_id": self.delta_account_id,
            "verdict": self.verdict.value,
            "old_revision_ids": list(self.old_revision_ids),
            "new_revision_ids": list(self.new_revision_ids),
            "old_revision_root": set_root("source_unit_revision", self.old_revision_ids),
            "new_revision_root": set_root("source_unit_revision", self.new_revision_ids),
            "affected_coordinate_ids": list(self.affected_coordinate_ids),
            "instrument_ref": self.instrument_ref,
            "correction_kind": self.correction_kind,
            "legal_effect": self.legal_effect,
            "effect_from": self.effect_from,
            "recompute_class": self.recompute_class.value,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "source_evidence_refs": list(self.source_evidence_refs),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }
        if include_id:
            body["assessment_id"] = self.assessment_id
        return body

    @property
    def qualified(self) -> bool:
        return self.verdict is OfficialCorrigendumBindingVerdict.QUALIFIED and not self.residuals


def _residual(
    code: SourceResidualCode,
    subject: str,
    detail: str,
    refs: tuple[str, ...] = (),
) -> SourceHistoryResidual:
    return SourceHistoryResidual(
        code=code,
        subject=subject,
        detail=detail,
        source_evidence_refs=tuple(dict.fromkeys(refs)),
    )


def _compare(
    residuals: list[SourceHistoryResidual],
    *,
    expected: str,
    actual: str,
    subject: str,
    detail: str,
    code: SourceResidualCode,
) -> None:
    if expected != actual:
        residuals.append(_residual(code, subject, detail, (expected, actual)))


def check_official_corrigendum_binding(
    account: SourceAccount,
    event: OfficialCorrigendumEvent,
    correction: SourceCorrectionRecord,
    binding: OfficialCorrigendumBinding,
    *,
    expected_policy_id: str | None = None,
    expected_protocol_id: str | None = None,
) -> OfficialCorrigendumAssessment:
    """Check one official event against exact retained source history.

    The checker is intentionally strict about the event's one-to-one endpoint
    fields: an event that claims a broader or different population remains a
    residual until its instrument owner supplies a correspondingly explicit
    event shape.  No positive result is consumed by replay.
    """

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(event) is not OfficialCorrigendumEvent:
        raise TypeError("event must be exactly OfficialCorrigendumEvent")
    if type(correction) is not SourceCorrectionRecord:
        raise TypeError("correction must be exactly SourceCorrectionRecord")
    if type(binding) is not OfficialCorrigendumBinding:
        raise TypeError("binding must be exactly OfficialCorrigendumBinding")
    if expected_policy_id is not None:
        _token(expected_policy_id, "expected_policy_id")
    if expected_protocol_id is not None:
        _token(expected_protocol_id, "expected_protocol_id")

    subject = binding.binding_id
    residuals: list[SourceHistoryResidual] = []
    event_id = event.correction_event_id
    _compare(
        residuals,
        expected=event_id,
        actual=binding.correction_event_id,
        subject=subject,
        detail="corrigendum binding names a different official correction event",
        code=SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
    )
    _compare(
        residuals,
        expected=str(account.account_head.source_ledger_head),
        actual=str(binding.source_account_head),
        subject=subject,
        detail="corrigendum binding was evaluated at a different source-account head",
        code=SourceResidualCode.CORRIGENDUM_BINDING_ACCOUNT_HEAD_MISMATCH,
    )
    _compare(
        residuals,
        expected=account.account_head.source_account_root,
        actual=binding.source_account_root,
        subject=subject,
        detail="corrigendum binding does not close over the supplied source-account root",
        code=SourceResidualCode.CORRIGENDUM_BINDING_ACCOUNT_ROOT_MISMATCH,
    )
    if expected_policy_id is not None and expected_policy_id != binding.policy_id:
        residuals.append(
            _residual(
                SourceResidualCode.CORRIGENDUM_BINDING_POLICY_MISMATCH,
                subject,
                "corrigendum binding policy differs from the expected policy",
                (expected_policy_id, binding.policy_id),
            )
        )
    if expected_protocol_id is not None and expected_protocol_id != binding.protocol_id:
        residuals.append(
            _residual(
                SourceResidualCode.CORRIGENDUM_BINDING_PROTOCOL_MISMATCH,
                subject,
                "corrigendum binding protocol differs from the expected protocol",
                (expected_protocol_id, binding.protocol_id),
            )
        )

    account_record = account.record_map.get(event.source_record_id)
    if account_record is None:
        residuals.append(
            _residual(
                SourceResidualCode.UNKNOWN_EVENT_REFERENCE,
                subject,
                "official corrigendum event names a source record absent from the account",
                (event.source_record_id,),
            )
        )
    retained_correction = account.correction_map.get(event_id)
    if retained_correction is None:
        residuals.append(
            _residual(
                SourceResidualCode.CORRECTION_RECORD_MISSING,
                subject,
                "official corrigendum event is not retained as a source correction record",
                (event_id,),
            )
        )
    elif retained_correction != correction:
        residuals.append(
            _residual(
                SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
                subject,
                "supplied correction record differs from the retained event projection",
                (event_id,),
            )
        )

    event_effect = _enum_value(event.legal_effect)
    event_kind = _enum_value(event.correction_kind)
    _compare(
        residuals,
        expected=event.source_record_id,
        actual=correction.source_record_id,
        subject=subject,
        detail="correction record belongs to a different source record than the official event",
        code=SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
    )
    _compare(
        residuals,
        expected="official_corrigendum",
        actual=correction.correction_kind,
        subject=subject,
        detail="corrigendum binding requires an official correction record",
        code=SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
    )
    _compare(
        residuals,
        expected=event.instrument_ref,
        actual=correction.instrument_ref,
        subject=subject,
        detail="correction record instrument reference differs from the official event",
        code=SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
    )
    _compare(
        residuals,
        expected=event_effect,
        actual=correction.legal_effect,
        subject=subject,
        detail="correction record legal effect differs from the official event",
        code=SourceResidualCode.CORRIGENDUM_BINDING_EVENT_MISMATCH,
    )
    if not set(correction.source_evidence_refs).issubset(binding.source_evidence_refs):
        residuals.append(
            _residual(
                SourceResidualCode.CORRIGENDUM_BINDING_EVIDENCE_MISSING,
                subject,
                "binding evidence does not retain every correction-record witness",
                tuple(sorted(correction.source_evidence_refs)),
            )
        )

    delta = account.delta_map.get(binding.delta_account_id)
    old_revision_ids: tuple[str, ...] = ()
    new_revision_ids: tuple[str, ...] = ()
    affected_coordinate_ids: tuple[str, ...] = ()
    recompute_class = SourceRecomputeClass.BLOCKED
    if delta is None:
        residuals.append(
            _residual(
                SourceResidualCode.UNKNOWN_EVENT_REFERENCE,
                subject,
                "corrigendum binding names a delta account absent from the source account",
                (binding.delta_account_id,),
            )
        )
    else:
        old_revision_ids = delta.old_revision_ids
        new_revision_ids = delta.new_revision_ids
        _compare(
            residuals,
            expected=event.source_record_id,
            actual=delta.source_record_id,
            subject=subject,
            detail="delta account belongs to a different source record than the official event",
            code=SourceResidualCode.CORRIGENDUM_BINDING_DELTA_MISMATCH,
        )
        _compare(
            residuals,
            expected=correction.from_manifestation_id,
            actual=delta.from_manifestation_id,
            subject=subject,
            detail="delta account starts at a different manifestation",
            code=SourceResidualCode.CORRIGENDUM_BINDING_DELTA_MISMATCH,
        )
        _compare(
            residuals,
            expected=correction.to_manifestation_id,
            actual=delta.to_manifestation_id,
            subject=subject,
            detail="delta account ends at a different manifestation",
            code=SourceResidualCode.CORRIGENDUM_BINDING_DELTA_MISMATCH,
        )
        if old_revision_ids != tuple(sorted((event.old_source_unit_id,))) or new_revision_ids != tuple(sorted((event.new_source_unit_id,))):
            residuals.append(
                _residual(
                    SourceResidualCode.CORRIGENDUM_BINDING_POPULATION_MISMATCH,
                    subject,
                    "official corrigendum event endpoints do not cover the exact delta populations",
                    (*old_revision_ids, *new_revision_ids, event.old_source_unit_id, event.new_source_unit_id),
                )
            )
        endpoint_revisions = tuple(
            revision
            for revision_id in (*old_revision_ids, *new_revision_ids)
            if (revision := account.revision_map.get(revision_id)) is not None
        )
        if len(endpoint_revisions) != len(old_revision_ids) + len(new_revision_ids):
            residuals.append(
                _residual(
                    SourceResidualCode.UNKNOWN_EVENT_REFERENCE,
                    subject,
                    "corrigendum delta names a revision absent from the source account",
                    (*old_revision_ids, *new_revision_ids),
                )
            )
        affected_coordinate_ids = tuple(sorted({revision.coordinate_id for revision in endpoint_revisions}))
        residuals.extend(check_unit_delta_account(delta, account.revision_map))

    correction_assessment = assess_source_correction(account, correction)
    residuals.extend(correction_assessment.residuals)
    recompute_class = correction_assessment.recompute_class
    verdict = OfficialCorrigendumBindingVerdict.QUALIFIED if not residuals else OfficialCorrigendumBindingVerdict.BLOCKED
    return OfficialCorrigendumAssessment(
        binding_id=binding.binding_id,
        correction_event_id=event_id,
        delta_account_id=binding.delta_account_id,
        verdict=verdict,
        old_revision_ids=old_revision_ids,
        new_revision_ids=new_revision_ids,
        affected_coordinate_ids=affected_coordinate_ids,
        instrument_ref=event.instrument_ref,
        correction_kind=event_kind,
        legal_effect=event_effect,
        effect_from=correction.effect_from,
        recompute_class=recompute_class,
        source_account_head=account.account_head.source_ledger_head,
        source_account_root=account.account_head.source_account_root,
        source_evidence_refs=binding.source_evidence_refs,
        residuals=tuple(residuals),
    )


__all__ = [
    "OfficialCorrigendumAssessment",
    "OfficialCorrigendumBinding",
    "OfficialCorrigendumBindingVerdict",
    "check_official_corrigendum_binding",
]
