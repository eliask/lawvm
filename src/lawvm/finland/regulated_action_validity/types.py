"""Carriers for the regulated-action validity condition.

Semantic value, provenance, and check result are distinct types. None of
these carriers is an ``AtomDispositionKind``, a profile id, or a relation id.
``calendar_bounds`` uses the typed value ``absent`` and is not an empty
string a later stage may fill from a year label.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import final


GRAMMAR_ID = "fi.regulated_action_validity_condition.v1"

NATIVE_SOURCE_SHA256 = (
    "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
)
NATIVE_REVISION_ID = "rev:farchive:2023/127:7e63b4f72a67c558"
NATIVE_UNIT_ID = "u://0/3/0/0/2/0/0/0"
NATIVE_ATOM_ID = (
    f"{NATIVE_REVISION_ID}|{NATIVE_UNIT_ID}|element_tail"
)
NATIVE_CHANNEL = "element_tail"
NATIVE_ELEMENT_TEXT = "luonnonhaittakorvaus"

RETAINED_REGULATED_ACTION_CONDITION = "retained_regulated_action_condition"

TEMPORAL_APPLICABILITY_POPULATION = "temporal_applicability_population"
GENESIS_GROUPING_DEPENDENCY_POPULATION = (
    "genesis_grouping_dependency_population"
)


class FamilyLabel(StrEnum):
    REGULATED_ACTION_VALIDITY_CONDITION = "RegulatedActionValidityCondition"


class Polarity(StrEnum):
    AFFIRMATIVE = "affirmative"
    NEGATIVE = "negative"


class ModalityKind(StrEnum):
    PERMISSION = "permission"
    OBLIGATION = "obligation"
    OTHER = "other"


class Voice(StrEnum):
    PASSIVE = "passive"
    ACTIVE = "active"
    UNSPECIFIED = "unspecified"


class Absence(StrEnum):
    ABSENT = "absent"


class QualifierClass(StrEnum):
    BUDGET_LIMIT = "budget_limit"
    OTHER = "other"


class ReferentStatus(StrEnum):
    SOURCE_DESCRIBED = "source_described"
    UNRESOLVED = "unresolved"
    INSTRUMENT_RESOLVED = "instrument_resolved"


class TemporalRelationKind(StrEnum):
    DURING_EXTERNAL_VALIDITY = "during_external_validity"
    FIXED_DATE = "fixed_date"
    STATUTE_EXPIRY = "statute_expiry"
    COMMENCEMENT = "commencement"


class CalendarBounds(StrEnum):
    ABSENT = "absent"


class AffectedScope(StrEnum):
    REGULATED_ACTIONS_IN_CLAUSE = "regulated_actions_in_clause"
    WHOLE_ACT_LIFECYCLE = "whole_act_lifecycle"
    FRAGMENT_MEMBER_TUPLE = "fragment_member_tuple"
    NO_FRAGMENT_EFFECT = "no_fragment_effect"


class LifecycleClass(StrEnum):
    REGULATED_ACTION_CONDITION = "regulated_action_condition"
    PROVISION_EXPIRY = "provision_expiry"
    ENACTMENT_EXPIRY = "enactment_expiry"


class CoordinationKind(StrEnum):
    JA = "ja"
    TAI = "tai"
    NONE = "none"


class CheckStatus(StrEnum):
    CHECK_OK = "check_ok"
    CHECK_RESIDUAL = "check_residual"
    CHECK_REJECT = "check_reject"
    NOT_CANDIDATE = "not_candidate"


class TerminalId(StrEnum):
    T_RAV_CHECKED = "T-RAV-CHECKED"
    T_RAV_RESIDUAL = "T-RAV-RESIDUAL"
    T_RAV_NOT_FAMILY = "T-RAV-NOT-FAMILY"
    T_RAV_REFUSE = "T-RAV-REFUSE"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TextSpan:
    """A half-open span into one tail-channel string."""

    start: int
    end: int
    text: str
    role: str
    reason: str

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError("text span bounds are not ordered")
        if len(self.text) != self.end - self.start:
            raise ValueError("text span length does not match its bounds")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegulatedSubject:
    text: str
    span: TextSpan


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActionSpan:
    lemma: str
    span: TextSpan
    adjunct_attached: bool


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegulatedActions:
    actions: tuple[ActionSpan, ...]
    coordination: CoordinationKind
    coordination_span: TextSpan | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Modality:
    kind: ModalityKind
    polarity: Polarity
    voice: Voice
    cue: str
    cue_span: TextSpan


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Qualifier:
    text: str
    span: TextSpan
    qualifier_class: QualifierClass


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExternalCondition:
    predicate_cue: str
    cue_span: TextSpan
    adjunct_span: TextSpan


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Referent:
    source_phrase: str
    span: TextSpan
    antecedent_span: TextSpan | None
    referent_status: ReferentStatus
    instrument_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalRelation:
    kind: TemporalRelationKind
    calendar_bounds: CalendarBounds


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticValue:
    """What the clause says. Not a check and not a provenance account."""

    family: FamilyLabel
    regulated_subject: RegulatedSubject
    regulated_actions: RegulatedActions
    modality: Modality
    negation: Polarity
    exception: Absence | TextSpan
    qualifiers: tuple[Qualifier, ...]
    external_condition: ExternalCondition
    referent: Referent
    temporal_relation: TemporalRelation
    affected_scope: AffectedScope
    lifecycle_class: LifecycleClass


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InlineMap:
    """Element text and the tail are adjacent atoms. They are not concatenated."""

    tail_atom_id: str
    element_text_atom_id: str | None
    element_text: str | None
    element_text_consumed: bool
    atom_c_consumed: bool


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProvenanceAccount:
    source_revision_id: str
    source_sha256: str
    atom_id: str
    channel: str
    inline_map: InlineMap
    consumed_spans: tuple[TextSpan, ...]
    unconsumed_spans: tuple[TextSpan, ...]
    antecedent_span: TextSpan | None
    grammar_id: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PresentedAttack:
    """Hostile inputs. Presence is a premise the checker refuses.

    An empty attack is not supplied. Production calls leave this unset.
    """

    forbidden_premises: tuple[str, ...] = ()
    asserted_calendar_bounds: str | None = None
    asserted_referent_status: str | None = None
    asserted_instrument_id: str | None = None
    asserted_members: tuple[str, ...] = ()
    asserted_affected_scope: str | None = None
    asserted_nonmember_discharge: bool = False
    consume_whole_atom: bool = False
    empty_coverage: bool = False
    proved_irrelevant: bool = False
    grouping_write: bool = False
    helper_return: bool | None = None
    delete_residual: bool = False
    discard_sentence_3: bool = False
    supplied_value: SemanticValue | None = None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CheckResult:
    """Checker output. Distinct from the semantic value and the provenance."""

    check_status: CheckStatus
    terminal_id: TerminalId | None
    value: SemanticValue | None
    provenance: ProvenanceAccount | None
    violations: tuple[str, ...]
    grammar_id: str
    lifecycle_owner_rule_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiveDecision:
    """What the FPCP consumer may keep. Retention does not consume the atom."""

    retained_classification: str | None
    grouping_write: bool
    consumes_atom: bool
    emits_expiry_instant: bool
    emits_commencement_instant: bool
    selects_members: tuple[str, ...]
    refused: bool
    violations: tuple[str, ...]
