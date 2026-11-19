"""Finland-local exact-prestate binding for closed whole-section Replace members.

Binds one accepted attrs-inclusive ``CanonicalIntent.Replace`` member to the
exact immediate legal state presented for that attempt.  Projection uses Core
``ImmutableIRStateSnapshot`` as the state-commitment owner.  Binding may only
select or reject among a finite plan-equivalent candidate population — it does
not rewrite action, time, dependency, membership, scope identity, or lineage.

Observation / evidence only.  Never authorizes mutation, serving, or a portable
permit.  ``ReplayState`` / cache / session / object identity are operational
route facts only and are never the prestate subject.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, ClassVar

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    _payload_value_root,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanMember,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
)
from lawvm.finland.johtolause.source_expression_population import (
    source_expression_member_root,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.scoped_section_resolver import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS as FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
    is_checked_whole_section_path,
    is_statute_body_section,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
        FinlandCheckedActualEnactedFixedDatePlan,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedCompiledExactSectionReplace,
    )

_BINDING_DOMAIN = "fi.exact_prestate_binding.v4"
_CANDIDATE_DOMAIN = "fi.exact_prestate_plan_equivalent_candidate.v4"
_OCCUPANCY_DOMAIN = "fi.exact_prestate_occupancy_fact.v3"
_ENVELOPE_DOMAIN = "fi.exact_prestate_planning_envelope.v3"
_SUBJECT_DOMAIN = "fi.planned_exact_section_replace_subject.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_EXACT_PRESTATE_PROFILE_ID = (
    "fi.exact_prestate.closed_whole_section_body.v2"
)

# The first qualified Finland profile's planning envelope is the complete
# immediate ``IRNode`` body.  It can therefore enumerate only section
# occupants in-envelope.  Wrong-kind and outside-envelope rows are not
# representable until a typed envelope/profile owner exists; they must not be
# invented from labels or paths here.
FINLAND_EXACT_PRESTATE_CLOSED_PROFILE_NONCLAIMS = (
    "wrong-kind and outside-envelope rows are scoped nonclaims of the "
    "closed whole-section body profile; checked effective-time plan membership "
    "is not computed and this direct source-order envelope is transitional"
)

FINLAND_EXACT_PRESTATE_BINDING_RULE_ID = (
    "fi.exact_prestate_binding.complete_denominator_exact_address.v3"
)

class FinlandExactPrestateBindingTerminal(Enum):
    """Exclusive binding-stage terminal for one Replace attempt.

    The canonical values distinguish no eligible row from a multiplicity
    withholding at the binding boundary.
    """

    BINDING_EXACTLY_ONE = "binding_exactly_one"
    BINDING_NO_ELIGIBLE_CANDIDATE = "binding_no_eligible_candidate"
    BINDING_WITHHELD_AMBIGUOUS = "binding_withheld_ambiguous"
    BINDING_UNAVAILABLE = "binding_unavailable"

class FinlandExactPrestateTargetKindDisposition(Enum):
    """Target-kind fact for one denominator row."""

    SECTION = "section"


class FinlandExactPrestateScopeDisposition(Enum):
    """Planning-envelope fact for one denominator row."""

    IN_ENVELOPE = "in_envelope"


class FinlandExactPrestateTargetPredicateDisposition(Enum):
    """Canonical-address relation for one retained denominator row."""

    EXACT_MATCH = "exact_match"
    REJECTED_LABEL_MISMATCH = "rejected_label_mismatch"
    REJECTED_CANONICAL_SCOPE_MISMATCH = "rejected_canonical_scope_mismatch"
    CANONICAL_ADDRESS_UNAVAILABLE = "canonical_address_unavailable"


class FinlandExactPrestateEligibilityTerminal(Enum):
    """Closed row-level eligibility vocabulary.

    The current body profile emits ``ELIGIBLE`` only when the row's complete
    normalized canonical address equals the declared target.  Same-label rows
    under address-bearing containers remain retained rejected rows.  Binding
    multiplicity is a separate non-positive terminal; it does not rewrite row
    facts as ambiguity.
    """

    ELIGIBLE = "eligible"
    REJECTED_BY_EXACT_PREDICATE = "rejected_by_exact_predicate"
    UNAVAILABLE = "unavailable"


class FinlandExactPrestateEnvelopeUniverse(Enum):
    """Closed first-profile universe for the exact binding envelope."""

    COMPLETE_BODY_SECTION_OCCURRENCES = "complete_body_section_occurrences"


class FinlandExactPrestateTargetKindProfile(Enum):
    """Target-kind profile owned by the closed first envelope."""

    SECTION_ONLY = "section_only"


class FinlandExactPrestateScopeProfile(Enum):
    """Scope profile owned by the closed first envelope."""

    COMPLETE_IMMEDIATE_BODY = "complete_immediate_body"


class FinlandExactPrestateOccupancyProfile(Enum):
    """Occupancy profile for the first whole-section Replace family."""

    SAME_SLOT_SUBSTANTIVE = "same_slot_substantive"


@dataclass(frozen=True, slots=True)
class FinlandExactPrestateSectionLabel:
    """Explicit denominator label, including an unlabeled occurrence."""

    value: str | None

    def __post_init__(self) -> None:
        if self.value is not None and type(self.value) is not str:
            raise TypeError("section label is either None or text")

    @property
    def is_labeled(self) -> bool:
        return self.value is not None

    @property
    def has_legal_target_text(self) -> bool:
        return self.value is not None and bool(self.value.strip())


def _section_label(value: str | None) -> FinlandExactPrestateSectionLabel:
    if value is not None and type(value) is not str:
        raise TypeError("IR section label must be str or None")
    return FinlandExactPrestateSectionLabel(value=value)


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("subject address must be exactly LegalAddress")
    return {
        "root": address.root,
        "path": [list(step) for step in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _subject_plan_member_projection(
    member: FinlandActualEnactedFixedDatePlanMember,
) -> dict[str, JsonValue]:
    return {
        "member_ref": member.member_ref,
        "occurrence_id": member.occurrence_id,
        "replace_action_root": member.replace_action_root,
        "affecting_work_id": member.affecting_work_id,
        "affected_work_id": member.affected_work_id,
        "write_region": {"address": _address_projection(member.write_region.address)},
        "source_member_order": member.source_member_order,
        "effective_date": member.effective_date,
    }


def _subject_occurrence_projection(
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
) -> dict[str, JsonValue]:
    construction = occurrence.construction
    source = occurrence.source
    physical_occurrence = source.formula_account.occurrence
    if physical_occurrence is None:
        raise ValueError("planned occurrence requires its physical source occurrence")
    return {
        "occurrence_id": occurrence.occurrence_id,
        "source_order": source.member.source_order,
        "source_member_root": source_expression_member_root(source.member),
        "coordinate_quote_hash": source.coordinate.quote_hash,
        "formula_physical_occurrence_id": physical_occurrence.physical_occurrence_id,
        "source_witness_record_leaf_hash": source.formula_account.source_witness_record_leaf_hash,
        "affecting_work_id": source.request.affecting_work_id,
        "affected_work_id": construction.affected_work_id,
        "target": _address_projection(construction.target.address),
        "payload_value_root": construction.payload_value_root,
        "replace_action_root": construction.replace_action_root,
    }


@dataclass(frozen=True, slots=True)
class FinlandPlannedExactSectionReplaceSubject:
    """One checked-plan member joined to its exact compiled Replace occurrence.

    The subject is the local ownership boundary for the mutable compiled
    payload.  It stores an immutable attrs-inclusive snapshot and only the
    checked nominal source carriers needed for independent joins; later
    execution must consume the snapshot and checked construction, never a
    caller-owned payload alias.
    """

    plan_member: FinlandActualEnactedFixedDatePlanMember
    compiled_occurrence: FinlandCompiledExactSectionReplaceOccurrence
    closed_input_root: str
    plan_value_root: str
    plan_account_root: str
    transition_instant: str
    payload_snapshot: ImmutableIRStateSnapshot
    subject_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    @classmethod
    def from_checked_inputs(
        cls,
        *,
        checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
        checked_handoff: FinlandCheckedCompiledExactSectionReplace,
        plan_member: FinlandActualEnactedFixedDatePlanMember,
        compiled_occurrence: FinlandCompiledExactSectionReplaceOccurrence,
    ) -> "FinlandPlannedExactSectionReplaceSubject":
        """Build from the exact locally checked plan and W2A handoff bodies."""

        from lawvm.finland.actual_enacted_fixed_date_plan import Produced
        from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
            FinlandCheckedActualEnactedFixedDatePlan,
        )
        from lawvm.finland.process_result_builder import (
            FinlandCheckedCompiledExactSectionReplace,
        )

        if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
            raise TypeError(
                "checked_plan must be exactly FinlandCheckedActualEnactedFixedDatePlan"
            )
        if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
            raise TypeError(
                "checked_handoff must be exactly FinlandCheckedCompiledExactSectionReplace"
            )
        product = checked_plan.product
        if type(product) is not Produced:
            raise ValueError("planned subject requires a Produced checked plan")
        plan = product.plan
        if type(plan) is not FinlandActualEnactedFixedDatePlan:
            raise TypeError("checked plan product must carry the exact plan species")
        matching_members = tuple(
            member
            for member in plan.members
            if member.occurrence_id == plan_member.occurrence_id
            and member.replace_action_root == plan_member.replace_action_root
        )
        if matching_members != (plan_member,):
            raise ValueError(
                "planned subject member is not one exact occurrence/action plan member"
            )
        if len(plan.waves) != 1:
            raise ValueError("planned subject requires the sole checked plan wave")
        wave = plan.waves[0]
        if wave.member_refs != tuple(member.member_ref for member in plan.members):
            raise ValueError("planned subject wave does not cover checked members in order")
        if wave.effective_dates != (plan_member.effective_date,):
            raise ValueError("planned subject instant does not join the sole wave")
        if (
            checked_plan.closed_input.law_wide_effective_date
            != plan_member.effective_date
        ):
            raise ValueError("planned subject instant does not join closed law-wide date")
        matching_terminals = tuple(
            terminal
            for terminal in checked_handoff.account.member_terminals
            if type(terminal) is CompiledExactSectionReplace
            and terminal.occurrence.occurrence_id == plan_member.occurrence_id
            and terminal.occurrence.construction.replace_action_root
            == plan_member.replace_action_root
        )
        if len(matching_terminals) != 1:
            raise ValueError(
                "planned subject requires one exact compiled occurrence/action terminal"
            )
        if matching_terminals[0].occurrence is not compiled_occurrence:
            raise ValueError(
                "planned subject occurrence is not the checked handoff occurrence"
            )
        return cls(
            plan_member=plan_member,
            compiled_occurrence=compiled_occurrence,
            closed_input_root=checked_plan.closed_input.closed_input_root,
            plan_value_root=plan.plan_value_root,
            plan_account_root=product.account.account_root,
            transition_instant=plan_member.effective_date,
            payload_snapshot=ImmutableIRStateSnapshot(
                exclusively_owned_root=compiled_occurrence.construction.payload
            ),
        )

    @property
    def occurrence(self) -> FinlandCompiledExactSectionReplaceOccurrence:
        """Canonical compiled occurrence, exposed under the short boundary name."""

        return self.compiled_occurrence

    @property
    def construction(self) -> FinlandCompiledExactSectionReplaceConstruction:
        """The exact checked construction carried by ``compiled_occurrence``."""

        return self.compiled_occurrence.construction

    @property
    def payload_value_root(self) -> str:
        return self.construction.payload_value_root

    @property
    def target(self) -> NodeTarget:
        return self.construction.target

    def projection(self) -> dict[str, JsonValue]:
        """Detached commitment projection for roots and independent checks."""

        return {
            "subject_root": self.subject_root,
            "closed_input_root": self.closed_input_root,
            "plan_value_root": self.plan_value_root,
            "plan_account_root": self.plan_account_root,
            "transition_instant": self.transition_instant,
            "plan_member": _subject_plan_member_projection(self.plan_member),
            "compiled_occurrence": _subject_occurrence_projection(
                self.compiled_occurrence
            ),
            "payload_snapshot_root": self.payload_snapshot.snapshot_root,
            "payload_value_root": self.payload_value_root,
        }

    def __post_init__(self) -> None:
        if type(self.plan_member) is not FinlandActualEnactedFixedDatePlanMember:
            raise TypeError("subject plan_member must be exactly typed")
        if type(self.compiled_occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
            raise TypeError("subject compiled_occurrence must be exactly typed")
        if type(self.payload_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("subject payload_snapshot must be exactly ImmutableIRStateSnapshot")
        for field_name, value in (
            ("closed_input_root", self.closed_input_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_account_root", self.plan_account_root),
        ):
            _require_hash(value, f"subject {field_name}")
        FinlandActualEnactedFixedDateClosedInput.require_date(self.transition_instant)
        member = self.plan_member
        occurrence = self.compiled_occurrence
        construction = occurrence.construction
        source = occurrence.source
        if member.occurrence_id != occurrence.occurrence_id:
            raise ValueError("subject plan member and compiled occurrence do not join")
        if member.replace_action_root != construction.replace_action_root:
            raise ValueError("subject member and construction action do not join")
        if member.affecting_work_id != source.request.affecting_work_id:
            raise ValueError("subject affecting work does not join compiled occurrence")
        if member.affected_work_id != construction.affected_work_id:
            raise ValueError("subject affected work does not join construction")
        if member.source_member_order != source.member.source_order:
            raise ValueError("subject source order does not join compiled occurrence")
        if member.write_region.address != construction.target.address:
            raise ValueError("subject write region does not join compiled target")
        if member.effective_date != self.transition_instant:
            raise ValueError("subject transition instant does not join plan member")
        if self.payload_snapshot.snapshot_root != self.payload_snapshot.recompute_root():
            raise ValueError("subject payload snapshot root is not reproducible")
        payload = self.payload_snapshot.to_ir_node()
        if payload.to_jsonable_dict() != construction.payload.to_jsonable_dict():
            raise ValueError("subject payload snapshot does not equal compiled payload")
        if _payload_value_root(payload) != construction.payload_value_root:
            raise ValueError("subject payload snapshot does not join compiled payload root")
        object.__setattr__(
            self,
            "subject_root",
            leaf_hash(
                _SUBJECT_DOMAIN,
                {
                    "closed_input_root": self.closed_input_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_account_root": self.plan_account_root,
                    "transition_instant": self.transition_instant,
                    "plan_member": _subject_plan_member_projection(member),
                    "compiled_occurrence": _subject_occurrence_projection(occurrence),
                    "payload_snapshot_root": self.payload_snapshot.snapshot_root,
                    "payload_value_root": construction.payload_value_root,
                    "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandExactPrestatePlanningEnvelope:
    """Typed direct-family closed-body envelope for one prestate attempt.

    The exact checked-plan subject owns the selected action and payload.  The
    envelope contributes only the complete immediate-prestate denominator and
    its occupancy profile; it is never a planless execution input.
    """

    subject: FinlandPlannedExactSectionReplaceSubject
    affected_work_id: str
    member_identity: str
    member_effect_root: str
    operation_identity: str
    declared_target_path: tuple[tuple[str, str], ...]
    prestate_snapshot_root: str
    prestate_node_count: int
    universe: FinlandExactPrestateEnvelopeUniverse
    target_kind_profile: FinlandExactPrestateTargetKindProfile
    scope_profile: FinlandExactPrestateScopeProfile
    occupancy_profile: FinlandExactPrestateOccupancyProfile
    target_label: str
    envelope_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError("envelope subject must be exactly FinlandPlannedExactSectionReplaceSubject")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("envelope affected_work_id must be non-empty text")
        _require_hash(self.member_identity, "envelope member_identity")
        _require_hash(self.member_effect_root, "envelope member_effect_root")
        _require_hash(self.operation_identity, "envelope operation_identity")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("envelope declared target path must be non-empty")
        _require_hash(self.prestate_snapshot_root, "envelope prestate_snapshot_root")
        if type(self.prestate_node_count) is not int or self.prestate_node_count < 1:
            raise ValueError("envelope prestate node count must be positive")
        for name, value, enum_type in (
            ("universe", self.universe, FinlandExactPrestateEnvelopeUniverse),
            (
                "target_kind_profile",
                self.target_kind_profile,
                FinlandExactPrestateTargetKindProfile,
            ),
            ("scope_profile", self.scope_profile, FinlandExactPrestateScopeProfile),
            (
                "occupancy_profile",
                self.occupancy_profile,
                FinlandExactPrestateOccupancyProfile,
            ),
        ):
            if type(value) is not enum_type:
                raise TypeError(f"envelope {name} must be exactly typed")
        if type(self.target_label) is not str or not self.target_label:
            raise ValueError("envelope target label must be non-empty text")
        if self.affected_work_id != self.subject.plan_member.affected_work_id:
            raise ValueError("envelope affected work does not join subject")
        if self.operation_identity != _operation_identity(subject=self.subject):
            raise ValueError("envelope operation does not join subject construction")
        if self.declared_target_path != tuple(self.subject.target.address.path):
            raise ValueError("envelope declared target does not join subject target")
        if self.target_label != self.subject.target.address.path[-1][1]:
            raise ValueError("envelope target label does not join subject target")
        object.__setattr__(
            self,
            "envelope_root",
            leaf_hash(
                _ENVELOPE_DOMAIN,
                {
                    "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
                    "subject_root": self.subject.subject_root,
                    "affected_work_id": self.affected_work_id,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "operation_identity": self.operation_identity,
                    "declared_target_path": _path_json(self.declared_target_path),
                    "prestate_snapshot_root": self.prestate_snapshot_root,
                    "prestate_node_count": self.prestate_node_count,
                    "universe": self.universe.value,
                    "target_kind_profile": self.target_kind_profile.value,
                    "scope_profile": self.scope_profile.value,
                    "occupancy_profile": self.occupancy_profile.value,
                    "target_label": self.target_label,
                    "nonclaims": FINLAND_EXACT_PRESTATE_CLOSED_PROFILE_NONCLAIMS,
                },
            ),
        )


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _optional_hash(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    return _require_hash(value, field_name)


def _path_json(
    path: tuple[tuple[str, str], ...] | None,
) -> list[list[str]] | None:
    if path is None:
        return None
    return [list(step) for step in path]


@dataclass(frozen=True, slots=True)
class FinlandSnapshotLocalCoordinateStep:
    """One snapshot-local structural coordinate step.

    ``sibling_ordinal`` disambiguates equal ``(kind, label)`` siblings only
    inside this immutable snapshot.  It is evidence for this denominator row,
    not a provision identity and never crosses state/history boundaries.
    """

    kind: str
    label: FinlandExactPrestateSectionLabel
    sibling_ordinal: int

    def __post_init__(self) -> None:
        if type(self.kind) is not str or not self.kind:
            raise ValueError("snapshot coordinate kind must be non-empty text")
        if type(self.label) is not FinlandExactPrestateSectionLabel:
            raise TypeError("snapshot coordinate label must be exactly typed")
        if type(self.sibling_ordinal) is not int or self.sibling_ordinal < 1:
            raise ValueError("snapshot coordinate sibling ordinal must be positive")


@dataclass(frozen=True, slots=True)
class FinlandSnapshotLocalPathStep:
    """One typed snapshot path step, retaining an unlabeled ``None``."""

    kind: str
    label: FinlandExactPrestateSectionLabel

    def __post_init__(self) -> None:
        if type(self.kind) is not str or not self.kind.strip():
            raise ValueError("snapshot path kind must be non-empty text")
        if type(self.label) is not FinlandExactPrestateSectionLabel:
            raise TypeError("snapshot path label must be exactly typed")


@dataclass(frozen=True, slots=True)
class FinlandSnapshotNativeMutationPath:
    """Compatibility-tree path joined to its canonical legal projection."""

    native_path: tuple[tuple[str, str], ...]
    legal_path: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        for field_name, path in (
            ("native_path", self.native_path),
            ("legal_path", self.legal_path),
        ):
            if type(path) is not tuple or not path:
                raise ValueError(f"{field_name} must be a non-empty path")
            for index, step in enumerate(path):
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or type(step[1]) is not str
                    or not step[0].strip()
                    or step[0] != step[0].strip()
                    or step[1] != step[1].strip()
                ):
                    raise ValueError(f"{field_name}[{index}] must be kind/label text")


def snapshot_native_mutation_path(
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    *,
    legal_path: tuple[tuple[str, str], ...] | None,
) -> FinlandSnapshotNativeMutationPath:
    """Derive a native storage path only from checked snapshot coordinates."""

    if type(coordinate) is not tuple or not coordinate:
        raise TypeError("snapshot coordinate must be a non-empty typed tuple")
    if any(type(step) is not FinlandSnapshotLocalCoordinateStep for step in coordinate):
        raise TypeError("snapshot coordinate must contain typed coordinate steps")
    if type(legal_path) is not tuple or not legal_path:
        raise ValueError("native path requires a non-empty legal projection")
    native: list[tuple[str, str]] = []
    projected: list[tuple[str, str]] = []
    for step in coordinate:
        if step.kind in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
            native.append((step.kind, "" if step.label.value is None else step.label.value))
            continue
        if not step.label.has_legal_target_text:
            raise ValueError("unlabeled address-bearing snapshot step cannot form a native path")
        label = step.label.value
        if label is None:
            raise ValueError("unlabeled address-bearing snapshot step cannot form a native path")
        address_step = (step.kind, label)
        native.append(address_step)
        projected.append(address_step)
    projected_path = tuple(projected)
    if not projected_path:
        raise ValueError("native coordinate has no legal address-bearing step")
    if projected_path != legal_path:
        raise ValueError("native snapshot coordinate does not project to the exact legal target")
    return FinlandSnapshotNativeMutationPath(
        native_path=tuple(native),
        legal_path=projected_path,
    )


def _legal_path_or_none(
    path: tuple[FinlandSnapshotLocalPathStep, ...],
) -> tuple[tuple[str, str], ...] | None:
    """Project typed snapshot coordinates without inventing unlabeled labels."""

    if type(path) is not tuple or not path:
        raise TypeError("snapshot path must be non-empty")
    if any(type(step) is not FinlandSnapshotLocalPathStep for step in path):
        raise TypeError("snapshot path must contain typed path steps")
    projected: list[tuple[str, str]] = []
    for step in path:
        if step.kind in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
            continue
        if not step.label.has_legal_target_text:
            return None
        label = step.label.value
        if label is None:
            return None
        projected.append((step.kind, label))
    return tuple(projected) if projected else None


def _snapshot_path_is_legal(
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> bool:
    projected = [
        step
        for step in coordinate
        if step.kind not in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS
    ]
    return bool(projected) and all(
        step.label.has_legal_target_text for step in projected
    )


def _coordinate_json(
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> list[dict[str, JsonValue]]:
    return [
        {
            "kind": step.kind,
            "label": step.label.value,
            "sibling_ordinal": step.sibling_ordinal,
        }
        for step in coordinate
    ]


def _iter_section_paths(
    node: IRNode,
) -> list[
    tuple[
        tuple[FinlandSnapshotLocalPathStep, ...],
        IRNode,
        tuple[FinlandSnapshotLocalCoordinateStep, ...],
    ]
]:
    """Enumerate every section in the closed body envelope.

    The returned coordinate is local to this captured snapshot.  It is
    deliberately richer than a label path so duplicate labels and equal
    subtrees remain distinct rows without being treated as cross-state
    identity.  This helper is the producer enumerator; the independent checker
    owns a separate reconstruction.
    """

    if type(node) is not IRNode:
        raise TypeError("section enumeration root must be exactly IRNode")
    found: list[
        tuple[
            tuple[FinlandSnapshotLocalPathStep, ...],
            IRNode,
            tuple[FinlandSnapshotLocalCoordinateStep, ...],
        ]
    ] = []

    def _walk(
        current: IRNode,
        current_path: tuple[FinlandSnapshotLocalPathStep, ...],
        current_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    ) -> None:
        kind_value = (
            current.kind.value
            if type(current.kind) is IRNodeKind
            else str(current.kind)
        )
        if kind_value == "section":
            found.append((current_path, current, current_coordinate))
        sibling_counts: dict[FinlandSnapshotLocalPathStep, int] = {}
        for child in current.children:
            child_kind = (
                child.kind.value if type(child.kind) is IRNodeKind else str(child.kind)
            )
            child_label = _section_label(child.label)
            child_step = FinlandSnapshotLocalPathStep(
                kind=child_kind,
                label=child_label,
            )
            ordinal = sibling_counts.get(child_step, 0) + 1
            sibling_counts[child_step] = ordinal
            child_path = current_path + (child_step,)
            child_coordinate = current_coordinate + (
                FinlandSnapshotLocalCoordinateStep(
                    kind=child_kind,
                    label=child_label,
                    sibling_ordinal=ordinal,
                ),
            )
            _walk(child, child_path, child_coordinate)

    root_kind = node.kind.value if type(node.kind) is IRNodeKind else str(node.kind)
    if root_kind == "body":
        _walk(node, (), ())
    else:
        root_label = _section_label(node.label)
        _walk(
            node,
            (FinlandSnapshotLocalPathStep(kind=root_kind, label=root_label),),
            (
                FinlandSnapshotLocalCoordinateStep(
                    kind=root_kind,
                    label=root_label,
                    sibling_ordinal=1,
                ),
            ),
        )
    return found


def _capture_state_snapshot(
    tree: IRNode,
) -> tuple[ImmutableIRStateSnapshot | None, str]:
    if type(tree) is not IRNode:
        return None, "immediate legal state is not an IRNode"
    try:
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return None, (detail[:200] if detail else "ImmutableIRStateSnapshot capture failed")
    if snapshot.snapshot_root != snapshot.recompute_root():
        return None, "captured prestate snapshot root is not reproducible"
    return snapshot, "exact prestate snapshot captured"


def plan_equivalent_candidate_root(
    *,
    section_label: FinlandExactPrestateSectionLabel,
    declared_target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...] | None,
    target_subtree_root: str,
    prestate_snapshot_root: str = _ZERO_HASH,
    planning_envelope_root: str = _ZERO_HASH,
    snapshot_local_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...] = (),
    target_kind_disposition: FinlandExactPrestateTargetKindDisposition = (
        FinlandExactPrestateTargetKindDisposition.SECTION
    ),
    scope_disposition: FinlandExactPrestateScopeDisposition = (
        FinlandExactPrestateScopeDisposition.IN_ENVELOPE
    ),
    source_target_predicate_disposition: FinlandExactPrestateTargetPredicateDisposition = (
        FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
    ),
    eligibility_terminal: FinlandExactPrestateEligibilityTerminal = (
        FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    ),
    eligibility_reason: str = "eligible",
) -> str:
    """Recompute one plan-equivalent candidate commitment from detached fields."""

    _require_hash(target_subtree_root, "target_subtree_root")
    _require_hash(prestate_snapshot_root, "prestate_snapshot_root")
    _require_hash(planning_envelope_root, "planning_envelope_root")
    if type(section_label) is not FinlandExactPrestateSectionLabel:
        raise TypeError("section_label must be exactly typed")
    if type(snapshot_local_coordinate) is not tuple or any(
        type(step) is not FinlandSnapshotLocalCoordinateStep
        for step in snapshot_local_coordinate
    ):
        raise TypeError("snapshot_local_coordinate must be typed coordinate steps")
    if type(target_kind_disposition) is not FinlandExactPrestateTargetKindDisposition:
        raise TypeError("target_kind_disposition must be exactly typed")
    if type(scope_disposition) is not FinlandExactPrestateScopeDisposition:
        raise TypeError("scope_disposition must be exactly typed")
    if type(source_target_predicate_disposition) is not FinlandExactPrestateTargetPredicateDisposition:
        raise TypeError("source_target_predicate_disposition must be exactly typed")
    if type(eligibility_terminal) is not FinlandExactPrestateEligibilityTerminal:
        raise TypeError("eligibility_terminal must be exactly typed")
    if type(eligibility_reason) is not str or not eligibility_reason.strip():
        raise ValueError("eligibility_reason must be non-empty text")
    return leaf_hash(
        _CANDIDATE_DOMAIN,
        {
            "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
            "label": section_label.value,
            "declared_target_path": _path_json(declared_target_path),
            "resolved_path": _path_json(resolved_path),
            "target_subtree_root": target_subtree_root,
            "prestate_snapshot_root": prestate_snapshot_root,
            "planning_envelope_root": planning_envelope_root,
            "snapshot_local_coordinate": _coordinate_json(snapshot_local_coordinate),
            "target_kind_disposition": target_kind_disposition.value,
            "scope_disposition": scope_disposition.value,
            "source_target_predicate_disposition": source_target_predicate_disposition.value,
            "eligibility_terminal": eligibility_terminal.value,
            "eligibility_reason": eligibility_reason,
            "plan_equivalence": "closed_replace_node_target",
        },
    )


def occupancy_fact_root(
    *,
    label: str,
    affected_work_id: str,
    occupancy_class: OccupancyClass,
    resolved_path: tuple[tuple[str, str], ...],
) -> str:
    """Recompute occupancy facts used for select/reject from detached fields."""

    policy = OccupancyPolicy.same_slot_replace()
    return leaf_hash(
        _OCCUPANCY_DOMAIN,
        {
            "label": label,
            "affected_work_id": affected_work_id,
            "occupancy_class": occupancy_class.value,
            "resolved_path": _path_json(resolved_path),
            "primary_expected_from": sorted(
                item.value for item in policy.primary_expected_from
            ),
            "allowed_from": sorted(item.value for item in policy.allowed_from),
            "result": policy.result.value,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandPlanEquivalentCandidate:
    """One complete denominator row under the closed section profile.

    The historical name is retained because phase-local admission and the
    structural transition already consume this carrier.  Ineligible rows are
    intentionally retained here; ``candidate_population`` is a denominator,
    not a list of rows that the selector happened to like.
    """

    section_label: FinlandExactPrestateSectionLabel
    declared_target_path: tuple[tuple[str, str], ...]
    resolved_path: tuple[tuple[str, str], ...] | None
    target_subtree_root: str
    occupancy_class: OccupancyClass
    prestate_snapshot_root: str = _ZERO_HASH
    planning_envelope_root: str = _ZERO_HASH
    snapshot_local_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...] = ()
    target_kind_disposition: FinlandExactPrestateTargetKindDisposition = (
        FinlandExactPrestateTargetKindDisposition.SECTION
    )
    scope_disposition: FinlandExactPrestateScopeDisposition = (
        FinlandExactPrestateScopeDisposition.IN_ENVELOPE
    )
    source_target_predicate_disposition: FinlandExactPrestateTargetPredicateDisposition = (
        FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
    )
    eligibility_terminal: FinlandExactPrestateEligibilityTerminal = (
        FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    )
    eligibility_reason: str = "eligible"
    candidate_root: str = field(init=False)

    @property
    def label(self) -> str | None:
        """Compatibility projection preserving explicit absence."""

        return self.section_label.value

    def __post_init__(self) -> None:
        if type(self.section_label) is not FinlandExactPrestateSectionLabel:
            raise TypeError("candidate section_label must be exactly typed")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("declared_target_path must be a non-empty path tuple")
        if self.resolved_path is not None and (
            type(self.resolved_path) is not tuple or not self.resolved_path
        ):
            raise ValueError("resolved_path must be a non-empty path when present")
        if not self.section_label.has_legal_target_text:
            if self.resolved_path is not None:
                raise ValueError("unlabeled section rows cannot carry a target path")
        elif self.resolved_path is None:
            if _snapshot_path_is_legal(self.snapshot_local_coordinate):
                raise ValueError("labeled section rows require a legal target path")
        elif self.resolved_path[-1] != ("section", self.section_label.value):
            raise ValueError("resolved path leaf must equal the row section label")
        if not is_checked_whole_section_path(self.declared_target_path):
            raise ValueError("closed whole-section profile requires an ordinary section target")
        if type(self.occupancy_class) is not OccupancyClass:
            raise TypeError("occupancy_class must be exactly OccupancyClass")
        if type(self.snapshot_local_coordinate) is not tuple or not self.snapshot_local_coordinate:
            raise ValueError("snapshot_local_coordinate must be a non-empty tuple")
        if any(
            type(step) is not FinlandSnapshotLocalCoordinateStep
            for step in self.snapshot_local_coordinate
        ):
            raise TypeError("snapshot_local_coordinate must contain typed coordinate steps")
        if self.snapshot_local_coordinate[-1].kind != "section":
            raise ValueError("snapshot_local_coordinate leaf must be a section")
        if self.snapshot_local_coordinate[-1].label != self.section_label:
            raise ValueError("snapshot coordinate leaf must join candidate label")
        if type(self.target_kind_disposition) is not FinlandExactPrestateTargetKindDisposition:
            raise TypeError("target_kind_disposition must be exactly typed")
        if type(self.scope_disposition) is not FinlandExactPrestateScopeDisposition:
            raise TypeError("scope_disposition must be exactly typed")
        if type(self.source_target_predicate_disposition) is not FinlandExactPrestateTargetPredicateDisposition:
            raise TypeError("source_target_predicate_disposition must be exactly typed")
        if type(self.eligibility_terminal) is not FinlandExactPrestateEligibilityTerminal:
            raise TypeError("eligibility_terminal must be exactly typed")
        if type(self.eligibility_reason) is not str or not self.eligibility_reason.strip():
            raise ValueError("eligibility_reason must be non-empty text")
        label_matches = (
            self.section_label.value == self.declared_target_path[-1][1]
        )
        canonical_address_matches = self.resolved_path == self.declared_target_path
        expected_predicate = (
            FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
            if canonical_address_matches
            else FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
            if label_matches and self.resolved_path is None
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_CANONICAL_SCOPE_MISMATCH
            if label_matches
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_LABEL_MISMATCH
        )
        if self.source_target_predicate_disposition is not expected_predicate:
            raise ValueError(
                "candidate target predicate does not join its canonical address"
            )
        if (
            self.eligibility_terminal
            is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
            and not canonical_address_matches
        ):
            raise ValueError(
                "eligible candidate canonical address does not equal declared target"
            )
        _require_hash(self.target_subtree_root, "target_subtree_root")
        _require_hash(self.prestate_snapshot_root, "prestate_snapshot_root")
        _require_hash(self.planning_envelope_root, "planning_envelope_root")
        expected = plan_equivalent_candidate_root(
            section_label=self.section_label,
            declared_target_path=self.declared_target_path,
            resolved_path=self.resolved_path,
            target_subtree_root=self.target_subtree_root,
            prestate_snapshot_root=self.prestate_snapshot_root,
            planning_envelope_root=self.planning_envelope_root,
            snapshot_local_coordinate=self.snapshot_local_coordinate,
            target_kind_disposition=self.target_kind_disposition,
            scope_disposition=self.scope_disposition,
            source_target_predicate_disposition=self.source_target_predicate_disposition,
            eligibility_terminal=self.eligibility_terminal,
            eligibility_reason=self.eligibility_reason,
        )
        object.__setattr__(self, "candidate_root", expected)

@dataclass(frozen=True, slots=True)
class FinlandExactPrestateBinding:
    """Exact-prestate select/reject account for one closed Replace member.

    Retained prestate identity is ``state_revision`` + Core snapshot commitment
    plus a typed planning-envelope root.  The immutable snapshot is ephemeral
    checker input and is never retained in this carrier.
    """

    subject: FinlandPlannedExactSectionReplaceSubject
    label: str
    member_identity: str
    member_effect_root: str
    affected_work_id: str
    attempt_order: int
    state_revision: int
    prestate_snapshot_root: str
    prestate_node_count: int | None
    declared_target_path: tuple[tuple[str, str], ...]
    candidate_population: tuple[FinlandPlanEquivalentCandidate, ...]
    selected_candidate: FinlandPlanEquivalentCandidate | None
    occupancy_root: str
    operation_identity: str
    transaction_identity: str
    branch_provenance: str
    terminal: FinlandExactPrestateBindingTerminal
    detail: str
    planning_envelope: FinlandExactPrestatePlanningEnvelope | None = None
    binding_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError(
                "binding subject must be exactly FinlandPlannedExactSectionReplaceSubject"
            )
        if type(self.label) is not str or not self.label:
            raise ValueError("binding label must be non-empty text")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.member_effect_root, "member_effect_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        if type(self.state_revision) is not int or self.state_revision < 0:
            raise TypeError("state_revision must be a non-negative int")
        _require_hash(self.prestate_snapshot_root, "prestate_snapshot_root")
        if self.prestate_node_count is not None and (
            type(self.prestate_node_count) is not int or self.prestate_node_count < 1
        ):
            raise TypeError("prestate_node_count must be a positive int when present")
        if self.prestate_snapshot_root == _ZERO_HASH:
            if self.planning_envelope is not None or self.prestate_node_count is not None:
                raise ValueError("zero prestate root cannot carry a planning envelope")
        else:
            if self.planning_envelope is None:
                raise ValueError("non-zero prestate root requires a planning envelope")
            if type(self.planning_envelope) is not FinlandExactPrestatePlanningEnvelope:
                raise TypeError(
                    "planning_envelope must be exactly FinlandExactPrestatePlanningEnvelope"
                )
            if self.prestate_node_count != self.planning_envelope.prestate_node_count:
                raise ValueError("prestate node count does not join planning envelope")
            if self.planning_envelope.prestate_snapshot_root != self.prestate_snapshot_root:
                raise ValueError("planning envelope does not join prestate root")
            if self.planning_envelope.affected_work_id != self.affected_work_id:
                raise ValueError("planning envelope does not join affected work")
            if self.planning_envelope.member_identity != self.member_identity:
                raise ValueError("planning envelope does not join member identity")
            if self.planning_envelope.member_effect_root != self.member_effect_root:
                raise ValueError("planning envelope does not join member effect root")
            if self.planning_envelope.operation_identity != self.operation_identity:
                raise ValueError("planning envelope does not join operation identity")
            if self.planning_envelope.declared_target_path != self.declared_target_path:
                raise ValueError("planning envelope does not join declared target")
            if self.planning_envelope.target_label != self.label:
                raise ValueError("planning envelope does not join target label")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("declared_target_path must be a non-empty path tuple")
        if type(self.candidate_population) is not tuple:
            raise TypeError("candidate_population must be exactly tuple")
        if any(
            type(candidate) is not FinlandPlanEquivalentCandidate
            for candidate in self.candidate_population
        ):
            raise TypeError("candidate_population members must be typed candidates")
        if self.prestate_snapshot_root != _ZERO_HASH and any(
            candidate.prestate_snapshot_root != self.prestate_snapshot_root
            for candidate in self.candidate_population
        ):
            raise ValueError("candidate rows must join the exact prestate root")
        if self.planning_envelope is not None and any(
            candidate.planning_envelope_root != self.planning_envelope.envelope_root
            for candidate in self.candidate_population
        ):
            raise ValueError("candidate rows must join the planning envelope root")
        candidate_roots = [candidate.candidate_root for candidate in self.candidate_population]
        if len(set(candidate_roots)) != len(candidate_roots):
            raise ValueError("plan-equivalent candidates must be identity-distinct")
        _require_hash(self.occupancy_root, "occupancy_root")
        _require_hash(self.operation_identity, "operation_identity")
        _require_hash(self.transaction_identity, "transaction_identity")
        if type(self.branch_provenance) is not str or not self.branch_provenance.strip():
            raise ValueError("branch_provenance must be non-empty operational text")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("binding detail must be non-empty text of at most 400 characters")
        if type(self.terminal) is not FinlandExactPrestateBindingTerminal:
            raise TypeError("binding terminal must be exactly typed")
        if self.label != self.subject.target.address.path[-1][1]:
            raise ValueError("binding label does not join the planned subject")
        if self.affected_work_id != self.subject.plan_member.affected_work_id:
            raise ValueError("binding affected work does not join the planned subject")
        if self.declared_target_path != self.subject.target.address.path:
            raise ValueError("binding target does not join the planned subject")
        if self.attempt_order != self.subject.plan_member.source_member_order:
            raise ValueError("binding order does not join the planned subject")
        if self.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE:
            if self.selected_candidate is None:
                raise ValueError("binding_exactly_one requires exactly one selected candidate")
            selected_roots = tuple(
                candidate.candidate_root
                for candidate in self.candidate_population
                if candidate.candidate_root == self.selected_candidate.candidate_root
            )
            if selected_roots != (self.selected_candidate.candidate_root,):
                raise ValueError(
                    "binding_exactly_one requires exactly one selected row in the denominator"
                )
            if (
                self.selected_candidate.eligibility_terminal
                is not FinlandExactPrestateEligibilityTerminal.ELIGIBLE
            ):
                raise ValueError("binding_exactly_one requires an eligible selected row")
            if self.prestate_node_count is None:
                raise ValueError("binding_exactly_one requires prestate node count")
            if self.selected_candidate.resolved_path is None:
                raise ValueError("binding_exactly_one requires a resolved legal path")
            if (
                self.selected_candidate.resolved_path
                != self.declared_target_path
                or self.selected_candidate.declared_target_path
                != self.declared_target_path
                or self.declared_target_path
                != self.subject.target.address.path
            ):
                raise ValueError(
                    "binding_exactly_one selected address does not join declared target"
                )
            if self.occupancy_root == _ZERO_HASH:
                raise ValueError("binding_exactly_one requires bound occupancy facts")
            expected_occupancy = occupancy_fact_root(
                label=self.label,
                affected_work_id=self.affected_work_id,
                occupancy_class=self.selected_candidate.occupancy_class,
                resolved_path=self.selected_candidate.resolved_path,
            )
            if self.occupancy_root != expected_occupancy:
                raise ValueError("occupancy root does not close the selected occupancy facts")
        else:
            if self.selected_candidate is not None:
                raise ValueError("non-selected terminals cannot carry a selected candidate")
            if self.terminal in {
                FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
                FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
            }:
                if self.prestate_snapshot_root == _ZERO_HASH:
                    raise ValueError(
                        "non-positive binding requires a captured prestate commitment"
                    )
            elif self.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE:
                if self.prestate_snapshot_root == _ZERO_HASH and self.candidate_population:
                    raise ValueError("unavailable binding without prestate cannot retain candidates")
            else:
                raise ValueError(f"unhandled binding terminal {self.terminal!r}")
        object.__setattr__(
            self,
            "binding_root",
            leaf_hash(
                _BINDING_DOMAIN,
                {
                    "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.subject.transition_instant,
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "affected_work_id": self.affected_work_id,
                    "attempt_order": self.attempt_order,
                    "state_revision": self.state_revision,
                    "prestate_snapshot_root": self.prestate_snapshot_root,
                    "prestate_node_count": self.prestate_node_count,
                    "planning_envelope_root": (
                        None
                        if self.planning_envelope is None
                        else self.planning_envelope.envelope_root
                    ),
                    "declared_target_path": _path_json(self.declared_target_path),
                    "candidate_roots": [
                        candidate.candidate_root for candidate in self.candidate_population
                    ],
                    "selected_candidate_root": (
                        None
                        if self.selected_candidate is None
                        else self.selected_candidate.candidate_root
                    ),
                    "occupancy_root": self.occupancy_root,
                    "operation_identity": self.operation_identity,
                    "transaction_identity": self.transaction_identity,
                    "branch_provenance": self.branch_provenance,
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                    "rule_id": FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
                },
            ),
        )


def _operation_identity(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
) -> str:
    return leaf_hash(
        "fi.exact_prestate_operation_identity.v2",
        {
            "subject_root": subject.subject_root,
            "plan_member_ref": subject.plan_member.member_ref,
            "occurrence_id": subject.compiled_occurrence.occurrence_id,
            "replace_action_root": subject.construction.replace_action_root,
            "target": _address_projection(subject.target.address),
        },
    )


def _transaction_identity(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    state_revision: int,
    prestate_snapshot_root: str,
    attempt_order: int,
) -> str:
    return leaf_hash(
        "fi.exact_prestate_transaction_identity.v2",
        {
            "subject_root": subject.subject_root,
            "transition_instant": subject.transition_instant,
            "state_revision": state_revision,
            "prestate_snapshot_root": prestate_snapshot_root,
            "attempt_order": attempt_order,
        },
    )


def _residual_binding(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    state_revision: int,
    attempt_order: int,
    declared_target_path: tuple[tuple[str, str], ...],
    prestate_snapshot_root: str,
    prestate_node_count: int | None,
    candidate_population: tuple[FinlandPlanEquivalentCandidate, ...],
    terminal: FinlandExactPrestateBindingTerminal,
    detail: str,
    branch_provenance: str,
    planning_envelope: FinlandExactPrestatePlanningEnvelope | None = None,
) -> FinlandExactPrestateBinding:
    return FinlandExactPrestateBinding(
        subject=subject,
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        affected_work_id=affected_work_id,
        attempt_order=attempt_order,
        state_revision=state_revision,
        prestate_snapshot_root=prestate_snapshot_root,
        prestate_node_count=prestate_node_count,
        declared_target_path=declared_target_path,
        candidate_population=candidate_population,
        selected_candidate=None,
        occupancy_root=_ZERO_HASH,
        operation_identity=_operation_identity(subject=subject),
        transaction_identity=_transaction_identity(
            subject=subject,
            state_revision=state_revision,
            prestate_snapshot_root=prestate_snapshot_root,
            attempt_order=attempt_order,
        ),
        branch_provenance=branch_provenance,
        terminal=terminal,
        detail=detail[:400],
        planning_envelope=planning_envelope,
    )


def bind_finland_exact_prestate(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_order: int,
    branch_provenance: str = "fi.source_order.immediate",
    prestate_snapshot: ImmutableIRStateSnapshot | None = None,
) -> FinlandExactPrestateBinding:
    """Select or reject one plan-equivalent candidate under exact prestate.

    ``immediate_state`` is observed through the maintained source-order attempt
    presentation (typically ``ReplayState.ir``).  The live tree is snapshotted
    immediately and then released; later mutation of the live alias cannot
    alter the retained commitment.
    """

    if type(subject) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError(
            "subject must be exactly FinlandPlannedExactSectionReplaceSubject"
        )
    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("member must be exactly FinlandAmendmentMemberEffect")
    if type(affected_work_id) is not str or not affected_work_id:
        raise ValueError("affected_work_id must be non-empty text")
    if type(state_revision) is not int or state_revision < 0:
        raise TypeError("state_revision must be a non-negative int")
    if type(attempt_order) is not int or attempt_order < 0:
        raise TypeError("attempt_order must be a non-negative int")
    if type(branch_provenance) is not str or not branch_provenance.strip():
        raise ValueError("branch_provenance must be non-empty text")

    declared_target = subject.target.address
    declared_target_path = tuple(declared_target.path)
    if affected_work_id != subject.plan_member.affected_work_id:
        raise ValueError("affected work does not join planned subject")
    if member.label != declared_target.path[-1][1]:
        raise ValueError("member label does not join planned subject target")
    if member.payload_value_root != subject.payload_value_root:
        raise ValueError("member payload does not join planned subject snapshot")
    if member.member_reference != subject.compiled_occurrence.source.member:
        raise ValueError("member source reference does not join planned occurrence")

    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        return _residual_binding(
            subject=subject,
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
            detail="member effect is not an accepted closed Replace",
            branch_provenance=branch_provenance,
        )
    intent = member.replace_intent
    if (
        type(intent) is not Replace
        or intent.kind is not IntentKind.REPLACE
        or type(intent.target) is not NodeTarget
        or intent.target.address != subject.compiled_occurrence.source.payload_binding_observation.operation_address
        or member.payload is None
    ):
        return _residual_binding(
            subject=subject,
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
            detail="accepted member lacks a closed whole-section Replace body",
            branch_provenance=branch_provenance,
        )
    if replace(intent, target=subject.target) != subject.construction.replace_value:
        raise ValueError("planned action changes the checked Replace beyond its proved address")

    if type(immediate_state) is not IRNode and prestate_snapshot is None:
        return _residual_binding(
            subject=subject,
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
            detail="immediate legal state presentation is unavailable",
            branch_provenance=branch_provenance,
        )
    snapshot: ImmutableIRStateSnapshot | None = prestate_snapshot
    if prestate_snapshot is None:
        if type(immediate_state) is not IRNode:
            return _residual_binding(
                subject=subject,
                member=member,
                affected_work_id=affected_work_id,
                state_revision=state_revision,
                attempt_order=attempt_order,
                declared_target_path=declared_target_path,
                prestate_snapshot_root=_ZERO_HASH,
                prestate_node_count=None,
                candidate_population=(),
                terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
                detail="immediate legal state presentation is unavailable",
                branch_provenance=branch_provenance,
            )
        snapshot, capture_detail = _capture_state_snapshot(immediate_state)
        if snapshot is None:
            return _residual_binding(
                subject=subject,
                member=member,
                affected_work_id=affected_work_id,
                state_revision=state_revision,
                attempt_order=attempt_order,
                declared_target_path=declared_target_path,
                prestate_snapshot_root=_ZERO_HASH,
                prestate_node_count=None,
                candidate_population=(),
                terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
                detail=capture_detail,
                branch_provenance=branch_provenance,
            )
    else:
        if type(prestate_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError(
                "prestate_snapshot must be exactly ImmutableIRStateSnapshot"
            )
        if prestate_snapshot.snapshot_root != prestate_snapshot.recompute_root():
            return _residual_binding(
                subject=subject,
                member=member,
                affected_work_id=affected_work_id,
                state_revision=state_revision,
                attempt_order=attempt_order,
                declared_target_path=declared_target_path,
                prestate_snapshot_root=_ZERO_HASH,
                prestate_node_count=None,
                candidate_population=(),
                terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
                detail="provided exact prestate snapshot root is not reproducible",
                branch_provenance=branch_provenance,
            )
        if type(immediate_state) is IRNode:
            live_snapshot, live_detail = _capture_state_snapshot(immediate_state)
            if live_snapshot is None:
                return _residual_binding(
                    subject=subject,
                    member=member,
                    affected_work_id=affected_work_id,
                    state_revision=state_revision,
                    attempt_order=attempt_order,
                    declared_target_path=declared_target_path,
                    prestate_snapshot_root=_ZERO_HASH,
                    prestate_node_count=None,
                    candidate_population=(),
                    terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
                    detail=(
                        "live immediate state could not be joined to provided "
                        f"prestate snapshot: {live_detail}"
                    ),
                    branch_provenance=branch_provenance,
                )
            if live_snapshot.snapshot_root != prestate_snapshot.snapshot_root:
                return _residual_binding(
                    subject=subject,
                    member=member,
                    affected_work_id=affected_work_id,
                    state_revision=state_revision,
                    attempt_order=attempt_order,
                    declared_target_path=declared_target_path,
                    prestate_snapshot_root=_ZERO_HASH,
                    prestate_node_count=None,
                    candidate_population=(),
                    terminal=FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE,
                    detail=(
                        "live immediate state differs from provided exact prestate "
                        "snapshot"
                    ),
                    branch_provenance=branch_provenance,
                )

    if snapshot is None:
        raise RuntimeError("FI_EXACT_PRESTATE_SNAPSHOT_UNINITIALIZED")

    # Release the live alias: all further select/reject uses reconstructed state.
    owned_tree = snapshot.to_ir_node()
    scoped = len(declared_target_path) == 2
    if scoped and owned_tree.kind is not IRNodeKind.BODY:
        raise ValueError("chapter-scoped Replace requires the statute body as prestate root")
    prestate_root = snapshot.snapshot_root
    prestate_node_count = snapshot.node_count
    operation_identity = _operation_identity(subject=subject)
    planning_envelope = FinlandExactPrestatePlanningEnvelope(
        subject=subject,
        affected_work_id=affected_work_id,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        operation_identity=operation_identity,
        declared_target_path=declared_target_path,
        prestate_snapshot_root=prestate_root,
        prestate_node_count=prestate_node_count,
        universe=FinlandExactPrestateEnvelopeUniverse.COMPLETE_BODY_SECTION_OCCURRENCES,
        target_kind_profile=FinlandExactPrestateTargetKindProfile.SECTION_ONLY,
        scope_profile=FinlandExactPrestateScopeProfile.COMPLETE_IMMEDIATE_BODY,
        occupancy_profile=FinlandExactPrestateOccupancyProfile.SAME_SLOT_SUBSTANTIVE,
        target_label=member.label,
    )

    from lawvm.finland.exact_prestate_binding_check import (
        finland_exact_prestate_candidate_matches_declared_target,
    )

    # Complete denominator: every section in the exact closed body envelope
    # becomes one row before the exact source-target predicate is applied.
    # This intentionally retains nonmatching rows and equal-content duplicates.
    enumerated = _iter_section_paths(owned_tree)
    rows: list[FinlandPlanEquivalentCandidate] = []
    for snapshot_path, target_node, coordinate in enumerated:
        row_label = _section_label(target_node.label)
        row_target_path = _legal_path_or_none(snapshot_path)
        label_matches = row_label.value == member.label
        exact_match = finland_exact_prestate_candidate_matches_declared_target(
            canonical_address=row_target_path,
            declared_target_path=declared_target_path,
        )
        target_snapshot, target_detail = _capture_state_snapshot(target_node)
        target_root = (
            _ZERO_HASH if target_snapshot is None else target_snapshot.snapshot_root
        )
        occupancy_class = (
            OccupancyClass.ABSENT
            if target_snapshot is None
            else OccupancyClass.TOMBSTONE
            if scoped and target_node.attrs.get("lawvm_repeal_placeholder") == "1"
            else OccupancyClass.SUBSTANTIVE
        )
        if label_matches and row_target_path is None:
            eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
            reason = (
                "same-label section has no complete normalized canonical address"
            )
        elif not label_matches:
            eligibility = FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
            reason = "section occurrence label differs from the declared target"
        elif not exact_match:
            eligibility = FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
            reason = (
                "same-label section canonical address is outside the declared "
                "target scope"
            )
        elif target_snapshot is None:
            eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
            reason = target_detail or "section subtree snapshot is unavailable"
        elif occupancy_class is OccupancyClass.TOMBSTONE:
            eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
            reason = "exact chapter section is a repeal placeholder"
        else:
            eligibility = FinlandExactPrestateEligibilityTerminal.ELIGIBLE
            reason = "candidate canonical address equals the declared target"
        predicate_disposition = (
            FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
            if exact_match
            else FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
            if label_matches and row_target_path is None
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_CANONICAL_SCOPE_MISMATCH
            if label_matches
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_LABEL_MISMATCH
        )
        rows.append(
            FinlandPlanEquivalentCandidate(
                section_label=row_label,
                declared_target_path=declared_target_path,
                resolved_path=row_target_path,
                target_subtree_root=target_root,
                occupancy_class=occupancy_class,
                prestate_snapshot_root=prestate_root,
                planning_envelope_root=planning_envelope.envelope_root,
                snapshot_local_coordinate=coordinate,
                target_kind_disposition=FinlandExactPrestateTargetKindDisposition.SECTION,
                scope_disposition=FinlandExactPrestateScopeDisposition.IN_ENVELOPE,
                source_target_predicate_disposition=predicate_disposition,
                eligibility_terminal=eligibility,
                eligibility_reason=reason,
            )
        )
    candidate_population = tuple(rows)
    eligible_rows = tuple(
        row
        for row in candidate_population
        if row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    )
    # A relevant unavailable row is a binding terminal, not a row the eligible
    # count may skip.  Select only after that terminal is exactly one.
    blocking_unavailable = any(
        row.source_target_predicate_disposition
        in {
            FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH,
            FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE,
        }
        and row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
        and (
            not scoped
            or is_statute_body_section(step.kind for step in row.snapshot_local_coordinate)
        )
        for row in candidate_population
    )
    competing_scope = scoped and bool(eligible_rows) and sum(
        _norm_num_token(row.section_label.value or "") == _norm_num_token(member.label)
        and is_statute_body_section(step.kind for step in row.snapshot_local_coordinate)
        for row in candidate_population
    ) > 1
    if blocking_unavailable:
        terminal = FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
        detail = "exact target row unavailable; complete section denominator retained"
    elif competing_scope:
        terminal = FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
        detail = "competing body sections for bare selector; complete section denominator retained"
    elif len(eligible_rows) == 1:
        terminal = FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        detail = "exact prestate bound; one eligible row selected from complete denominator"
    elif not eligible_rows:
        terminal = FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
        detail = "no eligible exact target row; complete section denominator retained"
    else:
        terminal = FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
        detail = "ambiguous exact target rows; complete section denominator retained"
    selected = (
        eligible_rows[0]
        if terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        else None
    )
    if selected is None:
        selected_occupancy_root = _ZERO_HASH
    else:
        selected_path = selected.resolved_path
        if selected_path is None:
            raise ValueError("selected exact target cannot be unlabeled")
        selected_occupancy_root = occupancy_fact_root(
            label=member.label,
            affected_work_id=affected_work_id,
            occupancy_class=selected.occupancy_class,
            resolved_path=selected_path,
        )
    result = FinlandExactPrestateBinding(
        subject=subject,
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        affected_work_id=affected_work_id,
        attempt_order=attempt_order,
        state_revision=state_revision,
        prestate_snapshot_root=prestate_root,
        prestate_node_count=prestate_node_count,
        declared_target_path=declared_target_path,
        candidate_population=candidate_population,
        selected_candidate=selected,
        occupancy_root=selected_occupancy_root,
        operation_identity=operation_identity,
        transaction_identity=_transaction_identity(
            subject=subject,
            state_revision=state_revision,
            prestate_snapshot_root=prestate_root,
            attempt_order=attempt_order,
        ),
        branch_provenance=branch_provenance,
        terminal=terminal,
        detail=detail,
        planning_envelope=planning_envelope,
    )
    # The builder owns the ephemeral snapshot only for this call.  The checker
    # independently enumerates it before the function releases that reference;
    # the retained binding carries only the commitment and typed envelope root.
    from lawvm.finland.exact_prestate_binding_check import (
        check_finland_exact_prestate_binding,
    )

    _ = check_finland_exact_prestate_binding(
        result,
        prestate_snapshot=snapshot,
        planning_envelope=planning_envelope,
    )
    return result


def binding_projection(binding: FinlandExactPrestateBinding) -> dict[str, JsonValue]:
    """Detached JSON projection for independent checkers and roots."""

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    return {
        "subject": binding.subject.projection(),
        "label": binding.label,
        "member_identity": binding.member_identity,
        "member_effect_root": binding.member_effect_root,
        "affected_work_id": binding.affected_work_id,
        "attempt_order": binding.attempt_order,
        "state_revision": binding.state_revision,
        "prestate_snapshot_root": binding.prestate_snapshot_root,
        "prestate_node_count": binding.prestate_node_count,
        "declared_target_path": _path_json(binding.declared_target_path),
        "candidate_rows": [
            {
                "label": candidate.label,
                "declared_target_path": _path_json(candidate.declared_target_path),
                "resolved_path": _path_json(candidate.resolved_path),
                "target_subtree_root": candidate.target_subtree_root,
                "prestate_snapshot_root": candidate.prestate_snapshot_root,
                "planning_envelope_root": candidate.planning_envelope_root,
                "occupancy_class": candidate.occupancy_class.value,
                "snapshot_local_coordinate": _coordinate_json(
                    candidate.snapshot_local_coordinate
                ),
                "target_kind_disposition": candidate.target_kind_disposition.value,
                "scope_disposition": candidate.scope_disposition.value,
                "source_target_predicate_disposition": (
                    candidate.source_target_predicate_disposition.value
                ),
                "eligibility_terminal": candidate.eligibility_terminal.value,
                "eligibility_reason": candidate.eligibility_reason,
                "candidate_root": candidate.candidate_root,
            }
            for candidate in binding.candidate_population
        ],
        "candidate_roots": [
            candidate.candidate_root for candidate in binding.candidate_population
        ],
        "selected_candidate_root": (
            None
            if binding.selected_candidate is None
            else binding.selected_candidate.candidate_root
        ),
        "occupancy_root": binding.occupancy_root,
        "planning_envelope": (
            None
            if binding.planning_envelope is None
            else {
                "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
                "affected_work_id": binding.planning_envelope.affected_work_id,
                "member_identity": binding.planning_envelope.member_identity,
                "member_effect_root": binding.planning_envelope.member_effect_root,
                "operation_identity": binding.planning_envelope.operation_identity,
                "declared_target_path": _path_json(
                    binding.planning_envelope.declared_target_path
                ),
                "prestate_snapshot_root": binding.planning_envelope.prestate_snapshot_root,
                "prestate_node_count": binding.planning_envelope.prestate_node_count,
                "universe": binding.planning_envelope.universe.value,
                "target_kind_profile": binding.planning_envelope.target_kind_profile.value,
                "scope_profile": binding.planning_envelope.scope_profile.value,
                "occupancy_profile": binding.planning_envelope.occupancy_profile.value,
                "subject_root": binding.planning_envelope.subject.subject_root,
                "target_label": binding.planning_envelope.target_label,
                "nonclaims": FINLAND_EXACT_PRESTATE_CLOSED_PROFILE_NONCLAIMS,
                "envelope_root": binding.planning_envelope.envelope_root,
            }
        ),
        "planning_envelope_root": (
            None
            if binding.planning_envelope is None
            else binding.planning_envelope.envelope_root
        ),
        "operation_identity": binding.operation_identity,
        "transaction_identity": binding.transaction_identity,
        "branch_provenance": binding.branch_provenance,
        "terminal": binding.terminal.value,
        "detail": binding.detail,
        "rule_id": FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
        "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
        "binding_root": binding.binding_root,
    }
