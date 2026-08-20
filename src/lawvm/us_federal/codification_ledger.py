"""Underlying-Act and codification-relation accounting for U.S. law.

The non-positive-title resolver already exposes typed Table III, named-act, and
USLM witnesses.  This module gives those witnesses a durable accounting waist
without making the OLRC/USC projection the reason an underlying Public Law
effect is known.

There are four deliberately separate planes here:

* :class:`USOriginatingWorkId` and :class:`USUnderlyingActCoordinate` identify
  the official source work and the Act section a Public Law addresses.
* :class:`USUnderlyingActReplay` accounts for source effects in those Act
  coordinates.  It is a replay *account*, not a second tree kernel.
* :class:`USCodificationRelation` records the zero/one/many Table III or
  source-projection result, including validity and every branch.
* :class:`USCodificationCheckpoint` compares four projection roles without
  promoting an aid or an USC rendering into enacted-law authority.

Every carrier is evidence-only.  In particular, ``replay_authorized`` is a
constant false report, not a portable capability.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable, Mapping

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.canonical_json import JsonValue, semantic_hash
from lawvm.us_federal.nonpositive import (
    NonPositiveResolveStatus,
    NonPositiveTargetWitness,
)
from lawvm.us_federal.table3 import Table3Resolution, Table3ResolveStatus


# Stable rule vocabulary.  These are cataloged in the U.S. believed-spec ledger.
US_ORIGINATING_WORK_ID_RULE_ID = "us_originating_work_identity"
US_UNDERLYING_ACT_COORDINATE_RULE_ID = "us_underlying_act_coordinate"
US_UNDERLYING_ACT_EFFECT_RULE_ID = "us_underlying_act_effect"
US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID = "us_underlying_act_replay_totality"
US_CODIFICATION_RELATION_RULE_ID = "us_codification_relation"
US_CODIFICATION_RELATION_UNIQUE_RULE_ID = "us_codification_relation_unique"
US_CODIFICATION_RELATION_AMBIGUOUS_RULE_ID = "us_codification_relation_ambiguous"
US_CODIFICATION_RELATION_UNMAPPED_RULE_ID = "us_codification_relation_unmapped"
US_CODIFICATION_RELATION_UNCODIFIED_RULE_ID = "us_codification_relation_uncodified"
US_CODIFICATION_RELATION_NON_CODE_RULE_ID = "us_codification_relation_non_code"
US_CODIFICATION_RELATION_VALIDITY_RULE_ID = "us_codification_relation_validity"
US_CODIFICATION_RELATION_BRANCH_RULE_ID = "us_codification_relation_branch_preserved"
US_CODIFICATION_PROJECTION_NOT_AUTHORITY_RULE_ID = "us_codification_usc_projection_not_authority"
US_CODIFICATION_CHECKPOINT_RULE_ID = "us_codification_checkpoint_role"
US_CODIFICATION_COMPARISON_RULE_ID = "us_codification_projection_comparison"
US_CODIFICATION_COMPARISON_UNRESOLVED_RULE_ID = "us_codification_projection_unresolved"


class CodificationRelationStatus(StrEnum):
    """Closed terminal outcomes for one source-complete Act effect."""

    UNIQUE = "unique"
    AMBIGUOUS = "ambiguous"
    UNMAPPED = "unmapped"
    UNCODIFIED = "uncodified"
    NON_CODE = "non_code"


class USUnderlyingEffectStatus(StrEnum):
    """Whether an underlying-Act effect has complete source coordinates."""

    COMPLETE = "complete"
    UNRESOLVED = "unresolved"


class USCodificationRole(StrEnum):
    """The four distinct source/replay/projection comparison roles."""

    AUTHORITATIVE_SOURCE = "authoritative_source"
    UNDERLYING_ACT_REPLAY = "underlying_act_replay"
    HOUSE_STATUTE_COMPILATION_AID = "house_statute_compilation_aid"
    USC_RELEASE_POINT = "usc_release_point"


class USCodificationComparisonStatus(StrEnum):
    """Closed projection-comparison outcomes."""

    EXACT = "exact"
    UNRESOLVED = "unresolved"
    INCOMMENSURATE = "incommensurate"


def _require_text(value: str, *, field: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{US_CODIFICATION_RELATION_RULE_ID}: {field} must be non-empty text")
    if value != value.strip():
        raise ValueError(f"{US_CODIFICATION_RELATION_RULE_ID}: {field} must be canonical text")
    return value


def _validate_digest(
    value: str,
    *,
    field: str,
    rule_id: str = US_CODIFICATION_CHECKPOINT_RULE_ID,
) -> None:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{rule_id}: {field} must be sha256:<64 hex>")
    if any(ch not in "0123456789abcdef" for ch in value[7:]):
        raise ValueError(f"{rule_id}: {field} must use lowercase hex")


def _validate_optional_date(value: str, *, field: str) -> None:
    if type(value) is not str:
        raise TypeError(f"{US_CODIFICATION_RELATION_VALIDITY_RULE_ID}: {field} must be a string")
    if not value:
        return
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{US_CODIFICATION_RELATION_VALIDITY_RULE_ID}: {field} must be YYYY-MM-DD"
        ) from exc
    if parsed.isoformat() != value:
        raise ValueError(
            f"{US_CODIFICATION_RELATION_VALIDITY_RULE_ID}: {field} must be YYYY-MM-DD"
        )


def _relation_id(
    origin_work_id: str,
    act_key: str,
    act_section: str,
    status: CodificationRelationStatus,
    target_keys: tuple[str, ...],
    valid_from: str,
    valid_until: str,
) -> str:
    payload = "\x00".join(
        (origin_work_id, act_key, act_section, status.value, *target_keys, valid_from, valid_until)
    )
    return "codification:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class USOriginatingWorkId:
    """Stable identity minted from official source evidence, never ordinals."""

    work_ref: str
    source_artifact_id: str
    source_digest: str

    def __post_init__(self) -> None:
        _require_text(self.work_ref, field="USOriginatingWorkId.work_ref")
        _require_text(self.source_artifact_id, field="USOriginatingWorkId.source_artifact_id")
        _require_text(self.source_digest, field="USOriginatingWorkId.source_digest")
        _validate_digest(
            self.source_digest,
            field="USOriginatingWorkId.source_digest",
            rule_id=US_ORIGINATING_WORK_ID_RULE_ID,
        )

    @property
    def stable_id(self) -> str:
        payload = {
            "work_ref": self.work_ref,
            "source_artifact_id": self.source_artifact_id,
            "source_digest": self.source_digest,
        }
        return semantic_hash(payload)

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": US_ORIGINATING_WORK_ID_RULE_ID,
            "work_ref": self.work_ref,
            "source_artifact_id": self.source_artifact_id,
            "source_digest": self.source_digest,
            "stable_id": self.stable_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USUnderlyingActCoordinate:
    """Source-owned coordinate for one section of an originating Act."""

    originating_work: USOriginatingWorkId
    act_key: str
    act_section: str
    source_citation: str

    def __post_init__(self) -> None:
        if not isinstance(self.originating_work, USOriginatingWorkId):
            raise TypeError("USUnderlyingActCoordinate.originating_work must be USOriginatingWorkId")
        _require_text(self.act_key, field="USUnderlyingActCoordinate.act_key")
        _require_text(self.act_section, field="USUnderlyingActCoordinate.act_section")
        _require_text(self.source_citation, field="USUnderlyingActCoordinate.source_citation")

    @property
    def coordinate_id(self) -> str:
        return f"{self.originating_work.stable_id}:{self.act_key}:{self.act_section}"

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": US_UNDERLYING_ACT_COORDINATE_RULE_ID,
            "originating_work": self.originating_work.stable_id,
            "act_key": self.act_key,
            "act_section": self.act_section,
            "source_citation": self.source_citation,
            "coordinate_id": self.coordinate_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USUnderlyingActEffect:
    """One source Public-Law effect accounted in underlying-Act coordinates."""

    effect_id: str
    operation_id: str
    action: StructuralAction
    source_statute_id: str
    coordinate: USUnderlyingActCoordinate | None
    status: USUnderlyingEffectStatus
    source_witness: str
    payload_digest: str = ""
    rule_id: str = US_UNDERLYING_ACT_EFFECT_RULE_ID

    def __post_init__(self) -> None:
        _require_text(self.effect_id, field="USUnderlyingActEffect.effect_id")
        _require_text(self.operation_id, field="USUnderlyingActEffect.operation_id")
        if not isinstance(self.action, StructuralAction):
            raise TypeError("USUnderlyingActEffect.action must be StructuralAction")
        if type(self.source_statute_id) is not str:
            raise TypeError("USUnderlyingActEffect.source_statute_id must be a string")
        if self.coordinate is not None and not isinstance(self.coordinate, USUnderlyingActCoordinate):
            raise TypeError("USUnderlyingActEffect.coordinate must be USUnderlyingActCoordinate or None")
        if not isinstance(self.status, USUnderlyingEffectStatus):
            raise TypeError("USUnderlyingActEffect.status must be USUnderlyingEffectStatus")
        _require_text(self.source_witness, field="USUnderlyingActEffect.source_witness")
        if self.status is USUnderlyingEffectStatus.COMPLETE and self.coordinate is None:
            raise ValueError(
                f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: complete effect lacks coordinate"
            )
        if self.status is USUnderlyingEffectStatus.UNRESOLVED and self.coordinate is not None:
            raise ValueError(
                f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: unresolved effect carries a coordinate"
            )
        if self.payload_digest:
            _validate_digest(
                self.payload_digest,
                field="USUnderlyingActEffect.payload_digest",
                rule_id=US_UNDERLYING_ACT_EFFECT_RULE_ID,
            )

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "effect_id": self.effect_id,
            "operation_id": self.operation_id,
            "action": self.action.value,
            "source_statute_id": self.source_statute_id,
            "coordinate": self.coordinate.to_jsonable() if self.coordinate else None,
            "status": self.status.value,
            "source_witness": self.source_witness,
            "payload_digest": self.payload_digest,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USUnderlyingActReplay:
    """Conserved source-effect account; it never mutates a legal-state tree."""

    effects: tuple[USUnderlyingActEffect, ...]
    input_count: int
    rule_id: str = US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID

    def __post_init__(self) -> None:
        effects = tuple(self.effects)
        if any(not isinstance(effect, USUnderlyingActEffect) for effect in effects):
            raise TypeError("USUnderlyingActReplay.effects must contain USUnderlyingActEffect values")
        if len({effect.effect_id for effect in effects}) != len(effects):
            raise ValueError(f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: duplicate effect id")
        if type(self.input_count) is not int or self.input_count != len(effects):
            raise ValueError(f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: effect account is not total")
        object.__setattr__(self, "effects", effects)

    @property
    def unresolved_count(self) -> int:
        return sum(effect.status is USUnderlyingEffectStatus.UNRESOLVED for effect in self.effects)

    @property
    def blocked(self) -> bool:
        return self.unresolved_count > 0

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "effects": [effect.to_jsonable() for effect in self.effects],
            "input_count": self.input_count,
            "unresolved_count": self.unresolved_count,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USCodificationWitnessClaim:
    """One source-owned Act claim joining replay and codification evidence."""

    operation_id: str
    originating_work: USOriginatingWorkId
    act_key: str
    act_section: str
    source_citation: str
    table3: Table3Resolution | None = None
    nonpositive: NonPositiveTargetWitness | None = None
    valid_from: str = ""
    valid_until: str = ""
    non_code: bool = False

    def __post_init__(self) -> None:
        _require_text(self.operation_id, field="USCodificationWitnessClaim.operation_id")
        if not isinstance(self.originating_work, USOriginatingWorkId):
            raise TypeError(
                "USCodificationWitnessClaim.originating_work must be USOriginatingWorkId"
            )
        _require_text(self.act_key, field="USCodificationWitnessClaim.act_key")
        _require_text(self.act_section, field="USCodificationWitnessClaim.act_section")
        _require_text(self.source_citation, field="USCodificationWitnessClaim.source_citation")
        if self.table3 is not None and not isinstance(self.table3, Table3Resolution):
            raise TypeError("USCodificationWitnessClaim.table3 must be Table3Resolution or None")
        if self.nonpositive is not None and not isinstance(
            self.nonpositive, NonPositiveTargetWitness
        ):
            raise TypeError(
                "USCodificationWitnessClaim.nonpositive must be NonPositiveTargetWitness or None"
            )
        if self.table3 is not None and self.nonpositive is not None:
            raise ValueError(
                f"{US_CODIFICATION_RELATION_RULE_ID}: a claim must carry one mapping witness"
            )
        _validate_optional_date(self.valid_from, field="USCodificationWitnessClaim.valid_from")
        _validate_optional_date(self.valid_until, field="USCodificationWitnessClaim.valid_until")

    def coordinate(self) -> USUnderlyingActCoordinate:
        return USUnderlyingActCoordinate(
            originating_work=self.originating_work,
            act_key=self.act_key,
            act_section=self.act_section,
            source_citation=self.source_citation,
        )

    def relation(self) -> "USCodificationRelation":
        if self.table3 is not None:
            return relation_from_table3_resolution(
                self.originating_work,
                self.table3,
                valid_from=self.valid_from,
                valid_until=self.valid_until,
                source_witness=self.source_citation,
                non_code=self.non_code,
            )
        if self.nonpositive is not None:
            return relation_from_nonpositive_witness(
                self.originating_work,
                self.nonpositive,
                act_key=self.act_key,
                act_section=self.act_section,
                valid_from=self.valid_from,
                valid_until=self.valid_until,
            )
        return _make_relation(
            originating_work=self.originating_work,
            act_key=self.act_key,
            act_section=self.act_section,
            status=(
                CodificationRelationStatus.NON_CODE
                if self.non_code
                else CodificationRelationStatus.UNMAPPED
            ),
            valid_from=self.valid_from,
            valid_until=self.valid_until,
            source_witness=(
                f"{US_CODIFICATION_RELATION_UNMAPPED_RULE_ID}: mapping witness absent; "
                f"source={self.source_citation}"
            ),
        )


@dataclass(frozen=True, slots=True)
class USCodificationSourceJoin:
    """Joined underlying-Act and codification accounts for one op batch."""

    claims: tuple[USCodificationWitnessClaim, ...]
    underlying_replay: USUnderlyingActReplay
    relation_ledger: "USCodificationRelationLedger"
    operation_coordinates: tuple[tuple[str, USUnderlyingActCoordinate], ...]

    @property
    def unresolved_effect_count(self) -> int:
        return self.underlying_replay.unresolved_count

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "claims": [
                {
                    "operation_id": claim.operation_id,
                    "act_key": claim.act_key,
                    "act_section": claim.act_section,
                    "originating_work": claim.originating_work.stable_id,
                }
                for claim in self.claims
            ],
            "underlying_replay": self.underlying_replay.to_jsonable(),
            "relation_ledger": self.relation_ledger.to_jsonable(),
            "operation_coordinates": {
                operation_id: coordinate.coordinate_id
                for operation_id, coordinate in self.operation_coordinates
            },
            "unresolved_effect_count": self.unresolved_effect_count,
            "replay_authorized": False,
        }


def build_us_underlying_act_replay(
    operations: Iterable[LegalOperation],
    coordinates_by_operation: Mapping[str, USUnderlyingActCoordinate],
) -> USUnderlyingActReplay:
    """Account every operation in an underlying-Act coordinate or residual row."""

    operation_tuple = tuple(operations)
    effects: list[USUnderlyingActEffect] = []
    for operation in operation_tuple:
        if not isinstance(operation, LegalOperation):
            raise TypeError("build_us_underlying_act_replay requires LegalOperation values")
        coordinate = coordinates_by_operation.get(operation.op_id)
        source_statute_id = operation.source.statute_id if operation.source else ""
        if coordinate is None:
            effects.append(
                USUnderlyingActEffect(
                    effect_id=f"operation:{operation.op_id}",
                    operation_id=operation.op_id,
                    action=operation.action,
                    source_statute_id=source_statute_id,
                    coordinate=None,
                    status=USUnderlyingEffectStatus.UNRESOLVED,
                    source_witness=(
                        "operation has no source-owned underlying-Act coordinate; "
                        "USC projection cannot supply one"
                    ),
                )
            )
            continue
        effects.append(
            USUnderlyingActEffect(
                effect_id=f"{coordinate.coordinate_id}:{operation.op_id}",
                operation_id=operation.op_id,
                action=operation.action,
                source_statute_id=source_statute_id,
                coordinate=coordinate,
                status=USUnderlyingEffectStatus.COMPLETE,
                source_witness=coordinate.source_citation,
            )
        )
    return USUnderlyingActReplay(effects=tuple(effects), input_count=len(operation_tuple))


@dataclass(frozen=True, slots=True)
class USCodificationRelation:
    """Validity-dated Table III/codification relation with all branches retained."""

    relation_id: str
    originating_work: USOriginatingWorkId
    act_key: str
    act_section: str
    status: CodificationRelationStatus
    targets: tuple[LegalAddress, ...]
    target_keys: tuple[str, ...]
    valid_from: str
    valid_until: str
    source_witness: str
    projection_witness: str = ""
    rule_id: str = US_CODIFICATION_RELATION_RULE_ID

    def __post_init__(self) -> None:
        _require_text(self.relation_id, field="USCodificationRelation.relation_id")
        if not isinstance(self.originating_work, USOriginatingWorkId):
            raise TypeError("USCodificationRelation.originating_work must be USOriginatingWorkId")
        _require_text(self.act_key, field="USCodificationRelation.act_key")
        _require_text(self.act_section, field="USCodificationRelation.act_section")
        if not isinstance(self.status, CodificationRelationStatus):
            raise TypeError("USCodificationRelation.status must be CodificationRelationStatus")
        targets = tuple(self.targets)
        if any(not isinstance(target, LegalAddress) for target in targets):
            raise TypeError("USCodificationRelation.targets must contain LegalAddress values")
        target_keys = tuple(dict.fromkeys(self.target_keys))
        if any(type(key) is not str or not key.strip() for key in target_keys):
            raise ValueError(f"{US_CODIFICATION_RELATION_BRANCH_RULE_ID}: target keys must be non-empty")
        if self.status is CodificationRelationStatus.UNIQUE and (
            len(targets) > 1 or len(target_keys) > 1
        ):
            raise ValueError(f"{US_CODIFICATION_RELATION_BRANCH_RULE_ID}: unique relation has multiple targets")
        if self.status in {
            CodificationRelationStatus.UNMAPPED,
            CodificationRelationStatus.UNCODIFIED,
            CodificationRelationStatus.NON_CODE,
        } and targets:
            raise ValueError(f"{US_CODIFICATION_RELATION_BRANCH_RULE_ID}: terminal non-code relation has targets")
        _validate_optional_date(self.valid_from, field="USCodificationRelation.valid_from")
        _validate_optional_date(self.valid_until, field="USCodificationRelation.valid_until")
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError(f"{US_CODIFICATION_RELATION_VALIDITY_RULE_ID}: valid_from is after valid_until")
        _require_text(self.source_witness, field="USCodificationRelation.source_witness")
        if self.projection_witness:
            _require_text(self.projection_witness, field="USCodificationRelation.projection_witness")
        _require_text(self.rule_id, field="USCodificationRelation.rule_id")
        object.__setattr__(self, "targets", targets)
        object.__setattr__(self, "target_keys", target_keys)

    @property
    def branch_count(self) -> int:
        return max(len(self.targets), len(self.target_keys))

    @property
    def replay_authorized(self) -> bool:
        return False

    @property
    def projection_only(self) -> bool:
        return bool(self.projection_witness)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "relation_id": self.relation_id,
            "originating_work": self.originating_work.stable_id,
            "act_key": self.act_key,
            "act_section": self.act_section,
            "status": self.status.value,
            "targets": [str(target) for target in self.targets],
            "target_keys": list(self.target_keys),
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "source_witness": self.source_witness,
            "projection_witness": self.projection_witness,
            "projection_only": self.projection_only,
            "branch_count": self.branch_count,
            "replay_authorized": False,
        }


def _status_rule(status: CodificationRelationStatus) -> str:
    return {
        CodificationRelationStatus.UNIQUE: US_CODIFICATION_RELATION_UNIQUE_RULE_ID,
        CodificationRelationStatus.AMBIGUOUS: US_CODIFICATION_RELATION_AMBIGUOUS_RULE_ID,
        CodificationRelationStatus.UNMAPPED: US_CODIFICATION_RELATION_UNMAPPED_RULE_ID,
        CodificationRelationStatus.UNCODIFIED: US_CODIFICATION_RELATION_UNCODIFIED_RULE_ID,
        CodificationRelationStatus.NON_CODE: US_CODIFICATION_RELATION_NON_CODE_RULE_ID,
    }[status]


def _make_relation(
    *,
    originating_work: USOriginatingWorkId,
    act_key: str,
    act_section: str,
    status: CodificationRelationStatus,
    targets: tuple[LegalAddress, ...] = (),
    target_keys: tuple[str, ...] = (),
    valid_from: str = "",
    valid_until: str = "",
    source_witness: str,
    projection_witness: str = "",
) -> USCodificationRelation:
    canonical_targets = tuple(str(target) for target in targets)
    # ``target_keys`` are source-owned candidate labels (for example Table III's
    # ``title:section`` strings).  When present they already enumerate the
    # relation branches; do not append a second rendering of the same unique
    # address and accidentally turn one branch into two.
    all_keys = tuple(dict.fromkeys(target_keys or canonical_targets))
    return USCodificationRelation(
        relation_id=_relation_id(
            originating_work.stable_id,
            act_key,
            act_section,
            status,
            all_keys,
            valid_from,
            valid_until,
        ),
        originating_work=originating_work,
        act_key=act_key,
        act_section=act_section,
        status=status,
        targets=targets,
        target_keys=all_keys,
        valid_from=valid_from,
        valid_until=valid_until,
        source_witness=source_witness,
        projection_witness=projection_witness,
        rule_id=_status_rule(status),
    )


def relation_from_table3_resolution(
    originating_work: USOriginatingWorkId,
    resolution: Table3Resolution,
    *,
    valid_from: str = "",
    valid_until: str = "",
    source_witness: str = "Table III classification record",
    non_code: bool = False,
) -> USCodificationRelation:
    """Promote a Table III result while preserving zero/one/many outcomes."""

    if not isinstance(resolution, Table3Resolution):
        raise TypeError("relation_from_table3_resolution requires Table3Resolution")
    if resolution.status is Table3ResolveStatus.CLASSIFIED and resolution.address is not None:
        return _make_relation(
            originating_work=originating_work,
            act_key=resolution.act_key,
            act_section=resolution.act_section,
            status=CodificationRelationStatus.UNIQUE,
            targets=(resolution.address,),
            target_keys=resolution.candidates,
            valid_from=valid_from,
            valid_until=valid_until,
            source_witness=source_witness,
        )
    if non_code:
        status = CodificationRelationStatus.NON_CODE
    elif resolution.status is Table3ResolveStatus.CLASSIFIED:
        # A malformed classified row is a typed unresolved mapping, not a
        # dictionary-order accident or an invented address.
        status = CodificationRelationStatus.UNMAPPED
    else:
        status = {
            Table3ResolveStatus.AMBIGUOUS: CodificationRelationStatus.AMBIGUOUS,
            Table3ResolveStatus.UNCODIFIED: CodificationRelationStatus.UNCODIFIED,
            Table3ResolveStatus.UNMAPPED: CodificationRelationStatus.UNMAPPED,
        }[resolution.status]
    return _make_relation(
        originating_work=originating_work,
        act_key=resolution.act_key,
        act_section=resolution.act_section,
        status=status,
        target_keys=resolution.candidates,
        valid_from=valid_from,
        valid_until=valid_until,
        source_witness=source_witness,
    )


def relation_from_nonpositive_witness(
    originating_work: USOriginatingWorkId,
    witness: NonPositiveTargetWitness,
    *,
    act_key: str,
    act_section: str,
    valid_from: str = "",
    valid_until: str = "",
) -> USCodificationRelation:
    """Record an existing source/USC projection as evidence, never authority."""

    if not isinstance(witness, NonPositiveTargetWitness):
        raise TypeError("relation_from_nonpositive_witness requires NonPositiveTargetWitness")
    if witness.address is not None:
        status = CodificationRelationStatus.UNIQUE
        targets = (witness.address,)
        target_keys: tuple[str, ...] = ()
    elif witness.resolve_status is NonPositiveResolveStatus.NOTE_ONLY:
        status = CodificationRelationStatus.UNCODIFIED
        targets = ()
        target_keys = ()
    else:
        status = CodificationRelationStatus.UNMAPPED
        targets = ()
        target_keys = ()
    return _make_relation(
        originating_work=originating_work,
        act_key=act_key,
        act_section=act_section,
        status=status,
        targets=targets,
        target_keys=target_keys,
        valid_from=valid_from,
        valid_until=valid_until,
        source_witness=witness.rule_id,
        projection_witness=(witness.target_phrase or witness.href or witness.paren_cite or witness.rule_id),
    )


@dataclass(frozen=True, slots=True)
class USCodificationRelationLedger:
    """Ordered relation ledger that never collapses one-to-many branches."""

    relations: tuple[USCodificationRelation, ...]
    input_count: int
    rule_id: str = US_CODIFICATION_RELATION_BRANCH_RULE_ID

    def __post_init__(self) -> None:
        relations = tuple(self.relations)
        if any(not isinstance(relation, USCodificationRelation) for relation in relations):
            raise TypeError("USCodificationRelationLedger.relations must contain relation values")
        if len({relation.relation_id for relation in relations}) != len(relations):
            raise ValueError(f"{US_CODIFICATION_RELATION_BRANCH_RULE_ID}: duplicate relation id")
        if type(self.input_count) is not int or self.input_count != len(relations):
            raise ValueError(f"{US_CODIFICATION_RELATION_BRANCH_RULE_ID}: relation ledger is not total")
        object.__setattr__(self, "relations", relations)

    @property
    def terminal_counts(self) -> dict[str, int]:
        counts = {status.value: 0 for status in CodificationRelationStatus}
        for relation in self.relations:
            counts[relation.status.value] += 1
        return counts

    @property
    def branch_count(self) -> int:
        return sum(relation.branch_count for relation in self.relations)

    @property
    def replay_authorized(self) -> bool:
        return False

    def branches_for(
        self,
        originating_work: USOriginatingWorkId,
        act_key: str,
        act_section: str,
    ) -> tuple[USCodificationRelation, ...]:
        return tuple(
            relation
            for relation in self.relations
            if relation.originating_work == originating_work
            and relation.act_key == act_key
            and relation.act_section == act_section
        )

    def projection_digest(self) -> str:
        body: list[JsonValue] = [relation.to_jsonable() for relation in self.relations]
        return semantic_hash({"relations": body})

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "relations": [relation.to_jsonable() for relation in self.relations],
            "input_count": self.input_count,
            "terminal_counts": self.terminal_counts,
            "branch_count": self.branch_count,
            "projection_digest": self.projection_digest(),
            "replay_authorized": False,
        }


def build_us_codification_relation_ledger(
    relations: Iterable[USCodificationRelation],
) -> USCodificationRelationLedger:
    relation_tuple = tuple(relations)
    return USCodificationRelationLedger(relations=relation_tuple, input_count=len(relation_tuple))


def build_us_codification_source_join(
    operations: Iterable[LegalOperation],
    claims: Iterable[USCodificationWitnessClaim],
) -> USCodificationSourceJoin:
    """Join source-owned Act claims to replay and codification accounts.

    A claim is an evidence-side mapping for one already-typed operation.  It
    never authorizes replay, and an operation without a claim remains a
    conserved unresolved effect in ``underlying_replay``.  Conversely, an
    orphan claim is rejected because it would smuggle a codification row into
    a batch that has no corresponding source operation.
    """

    operation_tuple = tuple(operations)
    if any(not isinstance(operation, LegalOperation) for operation in operation_tuple):
        raise TypeError("build_us_codification_source_join requires LegalOperation values")
    operation_ids = tuple(operation.op_id for operation in operation_tuple)
    if len(set(operation_ids)) != len(operation_ids):
        raise ValueError(
            f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: duplicate operation id in source join"
        )

    claim_tuple = tuple(claims)
    if any(not isinstance(claim, USCodificationWitnessClaim) for claim in claim_tuple):
        raise TypeError(
            "build_us_codification_source_join requires USCodificationWitnessClaim values"
        )
    claim_ids = tuple(claim.operation_id for claim in claim_tuple)
    if len(set(claim_ids)) != len(claim_ids):
        raise ValueError(
            f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: duplicate claim operation id"
        )
    operation_id_set = set(operation_ids)
    orphan_ids = tuple(operation_id for operation_id in claim_ids if operation_id not in operation_id_set)
    if orphan_ids:
        raise ValueError(
            f"{US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID}: source claim has no operation: "
            + ",".join(orphan_ids)
        )

    coordinates_by_operation = {
        claim.operation_id: claim.coordinate() for claim in claim_tuple
    }
    underlying_replay = build_us_underlying_act_replay(operation_tuple, coordinates_by_operation)
    relation_ledger = build_us_codification_relation_ledger(
        claim.relation() for claim in claim_tuple
    )
    return USCodificationSourceJoin(
        claims=claim_tuple,
        underlying_replay=underlying_replay,
        relation_ledger=relation_ledger,
        operation_coordinates=tuple(
            sorted(coordinates_by_operation.items(), key=lambda item: item[0])
        ),
    )


@dataclass(frozen=True, slots=True)
class USCodificationCheckpoint:
    """One role-specific projection checkpoint."""

    role: USCodificationRole
    artifact_id: str
    digest: str
    relation_ids: tuple[str, ...]
    projection_digest: str
    rule_id: str = US_CODIFICATION_CHECKPOINT_RULE_ID

    def __post_init__(self) -> None:
        if not isinstance(self.role, USCodificationRole):
            raise TypeError("USCodificationCheckpoint.role must be USCodificationRole")
        _require_text(self.artifact_id, field="USCodificationCheckpoint.artifact_id")
        for field in ("digest", "projection_digest"):
            _validate_digest(getattr(self, field), field=f"USCodificationCheckpoint.{field}")
        object.__setattr__(self, "relation_ids", tuple(dict.fromkeys(self.relation_ids)))
        if any(type(value) is not str or not value.strip() for value in self.relation_ids):
            raise ValueError(f"{US_CODIFICATION_CHECKPOINT_RULE_ID}: relation ids must be non-empty")

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "role": self.role.value,
            "artifact_id": self.artifact_id,
            "digest": self.digest,
            "relation_ids": list(self.relation_ids),
            "projection_digest": self.projection_digest,
            "replay_authorized": False,
        }


def build_us_codification_checkpoint(
    role: USCodificationRole,
    artifact_id: str,
    data: bytes,
    relation_ledger: USCodificationRelationLedger,
) -> USCodificationCheckpoint:
    """Mint a role checkpoint from bytes and a typed relation ledger.

    The artifact digest identifies the role's source/projection bytes while
    ``projection_digest`` is derived only from the typed relation ledger.  The
    four-role comparison can therefore report exact projection parity without
    treating byte identity, an oracle rendering, or this checkpoint as legal
    authority.
    """

    if not isinstance(role, USCodificationRole):
        raise TypeError("build_us_codification_checkpoint requires USCodificationRole")
    _require_text(artifact_id, field="build_us_codification_checkpoint.artifact_id")
    if type(data) is not bytes:
        raise TypeError("build_us_codification_checkpoint.data must be bytes")
    if not isinstance(relation_ledger, USCodificationRelationLedger):
        raise TypeError(
            "build_us_codification_checkpoint requires USCodificationRelationLedger"
        )
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    return USCodificationCheckpoint(
        role=role,
        artifact_id=artifact_id,
        digest=digest,
        relation_ids=tuple(relation.relation_id for relation in relation_ledger.relations),
        projection_digest=relation_ledger.projection_digest(),
    )


@dataclass(frozen=True, slots=True)
class USCodificationComparison:
    """Four-role projection comparison; never a mutation authorization."""

    checkpoints: tuple[USCodificationCheckpoint, ...]
    status: USCodificationComparisonStatus
    rule_id: str
    reason: str

    @property
    def comparable(self) -> bool:
        return self.status is USCodificationComparisonStatus.EXACT

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "checkpoints": [checkpoint.to_jsonable() for checkpoint in self.checkpoints],
            "status": self.status.value,
            "reason": self.reason,
            "comparable": self.comparable,
            "replay_authorized": False,
        }


_REQUIRED_ROLES = frozenset(USCodificationRole)


def compare_us_codification_checkpoints(
    checkpoints: Iterable[USCodificationCheckpoint],
) -> USCodificationComparison:
    """Compare all four roles by exact projection digest or retain unresolved."""

    checkpoint_tuple = tuple(checkpoints)
    if any(not isinstance(checkpoint, USCodificationCheckpoint) for checkpoint in checkpoint_tuple):
        raise TypeError("compare_us_codification_checkpoints requires checkpoint values")
    roles = [checkpoint.role for checkpoint in checkpoint_tuple]
    if len(set(roles)) != len(roles) or set(roles) != _REQUIRED_ROLES:
        return USCodificationComparison(
            checkpoint_tuple,
            USCodificationComparisonStatus.UNRESOLVED,
            US_CODIFICATION_COMPARISON_UNRESOLVED_RULE_ID,
            "the four distinct codification roles are not all present exactly once",
        )
    digests = {checkpoint.projection_digest for checkpoint in checkpoint_tuple}
    if len(digests) != 1:
        return USCodificationComparison(
            checkpoint_tuple,
            USCodificationComparisonStatus.UNRESOLVED,
            US_CODIFICATION_COMPARISON_UNRESOLVED_RULE_ID,
            "role projections differ; no projection is promoted into underlying-law authority",
        )
    return USCodificationComparison(
        checkpoint_tuple,
        USCodificationComparisonStatus.EXACT,
        US_CODIFICATION_COMPARISON_RULE_ID,
        "all four role projections have the exact same digest",
    )


def compare_us_codification_roles(
    authoritative_source: USCodificationCheckpoint,
    underlying_replay: USCodificationCheckpoint,
    house_compilation_aid: USCodificationCheckpoint,
    usc_release_point: USCodificationCheckpoint,
) -> USCodificationComparison:
    """Named four-argument wrapper that keeps role ordering explicit."""

    return compare_us_codification_checkpoints(
        (authoritative_source, underlying_replay, house_compilation_aid, usc_release_point)
    )


__all__ = [
    "US_ORIGINATING_WORK_ID_RULE_ID",
    "US_UNDERLYING_ACT_COORDINATE_RULE_ID",
    "US_UNDERLYING_ACT_EFFECT_RULE_ID",
    "US_UNDERLYING_ACT_REPLAY_TOTALITY_RULE_ID",
    "US_CODIFICATION_RELATION_RULE_ID",
    "US_CODIFICATION_RELATION_UNIQUE_RULE_ID",
    "US_CODIFICATION_RELATION_AMBIGUOUS_RULE_ID",
    "US_CODIFICATION_RELATION_UNMAPPED_RULE_ID",
    "US_CODIFICATION_RELATION_UNCODIFIED_RULE_ID",
    "US_CODIFICATION_RELATION_NON_CODE_RULE_ID",
    "US_CODIFICATION_RELATION_VALIDITY_RULE_ID",
    "US_CODIFICATION_RELATION_BRANCH_RULE_ID",
    "US_CODIFICATION_PROJECTION_NOT_AUTHORITY_RULE_ID",
    "US_CODIFICATION_CHECKPOINT_RULE_ID",
    "US_CODIFICATION_COMPARISON_RULE_ID",
    "US_CODIFICATION_COMPARISON_UNRESOLVED_RULE_ID",
    "CodificationRelationStatus",
    "USUnderlyingEffectStatus",
    "USCodificationRole",
    "USCodificationComparisonStatus",
    "USOriginatingWorkId",
    "USUnderlyingActCoordinate",
    "USUnderlyingActEffect",
    "USUnderlyingActReplay",
    "build_us_underlying_act_replay",
    "USCodificationWitnessClaim",
    "USCodificationSourceJoin",
    "build_us_codification_source_join",
    "USCodificationRelation",
    "relation_from_table3_resolution",
    "relation_from_nonpositive_witness",
    "USCodificationRelationLedger",
    "build_us_codification_relation_ledger",
    "USCodificationCheckpoint",
    "build_us_codification_checkpoint",
    "USCodificationComparison",
    "compare_us_codification_checkpoints",
    "compare_us_codification_roles",
]
