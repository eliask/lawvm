"""Check one address-closed legal-state profile.

The profile binds a work, its expression, declared compartments, a finite
locus population, parent and legal sibling order, admitted content, and
occurrence references. Identity is the nominal ``IdentityOutsideProfile``
variant and is not a component of the profile. This module does not interpret
source, assign an effective date, materialize a statute, or serve a result.

A misplaced child fails the check. It is not reparented, reordered, dropped,
or copied into a produced state.

``close_address_closed_legal_state`` closes one complete positive forest
(title, body and operative attachments, or a declared body fragment) into
``AddressClosedLegalStateValue``. The value keeps the immutable ``IRNode``
roots it was closed from, so successors share unchanged subtrees. Its root
commits every locus, the legal order, node kind, label, text and each attr the
V1 attr profile admits. Documentary compartments and presentational attrs the
profile classifies are retained on the closure outcome as evidence outside the
root (owner ruling of 2026-11-06,
). A raw
``class`` string is not that evidence: the profile withholds it.
``structural_subtree_hash`` (the attrs-blind V0 trace hash) is not this root
and is not reinterpreted.
"""

import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Protocol, TypeIs, assert_never, final

from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind

ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1 = "address-closed-legal-state-profile-v1"
_ROOT_DOMAIN = "address-closed-legal-state-root-v1"
_IDENTITY_OUTSIDE_PROFILE = "identity-outside-profile"


@final
class AdmittedContentKind(Enum):
    """Closed kinds of content already admitted by an upstream owner.

    The commitment is the admitted component. This profile does not parse
    source text into a cell.
    """

    TEXT = "text"
    TABLE = "table"
    LIST = "list"
    INLINE = "inline"


@final
class AddressClosedRefusalReason(Enum):
    """Diagnostic reason projected from a refusal facet. It is not stored."""

    WORK = "work"
    EXPRESSION = "expression"
    COMPARTMENT = "compartment"
    MISSING_CONTENT = "missing_content"
    SURPLUS_CONTENT = "surplus_content"
    DUPLICATE_CONTENT = "duplicate_content"
    MISPLACED_CONTENT = "misplaced_content"


@final
class AddressClosedRefusalFacet(Enum):
    """The profile facet that failed. Its diagnostic reason is a projection."""

    WORK = "work"
    EXPRESSION = "expression"
    COMPARTMENT_POPULATION = "compartment_population"
    PARENT = "parent"
    SIBLING_ORDER = "sibling_order"
    COMPARTMENT = "compartment"
    OCCURRENCE = "occurrence"
    CONTENT_ORDER = "content_order"
    ABSENT_LOCUS = "absent_locus"
    COMPONENT_ABSENT = "component_absent"
    OUTSIDE_LOCUS = "outside_locus"
    COMPONENT_OUTSIDE = "component_outside"
    REPEATED_LOCUS = "repeated_locus"
    REPEATED_OCCURRENCE = "repeated_occurrence"
    REPEATED_COMPONENT = "repeated_component"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdentityOutsideProfile:
    """Nominal identity variant. This profile stores no identity facts."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AdmittedContentComponent:
    """One admitted content component at a locus."""

    kind: AdmittedContentKind
    commitment: str

    def __post_init__(self) -> None:
        if type(self.kind) is not AdmittedContentKind:
            raise TypeError("content kind must be an AdmittedContentKind")
        object.__setattr__(self, "commitment", _token(self.commitment, label="content commitment"))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompartmentParent:
    """The locus is a direct child of a declared compartment."""

    compartment_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "compartment_id", _token(self.compartment_id, label="compartment_id"))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LocusParent:
    """The locus is a child of another locus in the same profile."""

    locus_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "locus_id", _token(self.locus_id, label="parent locus_id"))


AddressClosedParent = CompartmentParent | LocusParent


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedLocus:
    """One locus in a candidate or in the declared finite population."""

    locus_id: str
    compartment_id: str
    parent: AddressClosedParent
    sibling_order: int
    occurrence_reference: str
    content: tuple[AdmittedContentComponent, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "locus_id", _token(self.locus_id, label="locus_id"))
        object.__setattr__(
            self, "compartment_id", _token(self.compartment_id, label="compartment_id")
        )
        if type(self.parent) is not CompartmentParent and type(self.parent) is not LocusParent:
            raise TypeError("parent must be a compartment or locus parent")
        object.__setattr__(self, "sibling_order", _sibling_order(self.sibling_order))
        object.__setattr__(
            self,
            "occurrence_reference",
            _token(self.occurrence_reference, label="occurrence_reference"),
        )
        object.__setattr__(self, "content", _require_content(self.content))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WorkRefusalSubject:
    work_reference: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionRefusalSubject:
    expression_reference: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompartmentPopulationRefusalSubject:
    expected: tuple[str, ...]
    actual: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LocusRefusalSubject:
    locus_id: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ContentComponentRefusalSubject:
    locus_id: str
    kind: AdmittedContentKind
    commitment: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OccurrenceRefusalSubject:
    occurrence_reference: str


AddressClosedRefusalSubject = (
    WorkRefusalSubject
    | ExpressionRefusalSubject
    | CompartmentPopulationRefusalSubject
    | LocusRefusalSubject
    | ContentComponentRefusalSubject
    | OccurrenceRefusalSubject
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedRefusal:
    """One failure of a candidate against the declared profile.

    The facet is the stored fact. ``project_address_closed_refusal_reason``
    derives the diagnostic reason and does not accept a second one.
    """

    facet: AddressClosedRefusalFacet
    subject: AddressClosedRefusalSubject

    def __post_init__(self) -> None:
        if type(self.facet) is not AddressClosedRefusalFacet:
            raise TypeError("refusal facet must be an AddressClosedRefusalFacet")
        _require_subject(self.facet, self.subject)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedProfile:
    """The one declared address-closed population this checker closes."""

    work_reference: str
    expression_reference: str
    compartments: tuple[str, ...]
    loci: tuple[AddressClosedLocus, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "work_reference", _token(self.work_reference, label="work_reference")
        )
        object.__setattr__(
            self,
            "expression_reference",
            _token(self.expression_reference, label="expression_reference"),
        )
        compartments = _require_compartments(self.compartments)
        loci = _require_loci(self.loci)
        object.__setattr__(self, "compartments", compartments)
        _require_closed_profile(compartments, loci)
        object.__setattr__(self, "loci", _ordered_loci(compartments, loci))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedCandidate:
    """A candidate forest. Closure defects stay representable until the check."""

    work_reference: str
    expression_reference: str
    compartments: tuple[str, ...]
    loci: tuple[AddressClosedLocus, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "work_reference", _token(self.work_reference, label="work_reference")
        )
        object.__setattr__(
            self,
            "expression_reference",
            _token(self.expression_reference, label="expression_reference"),
        )
        object.__setattr__(self, "compartments", _require_compartments(self.compartments))
        object.__setattr__(self, "loci", _require_loci(self.loci))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedLegalState:
    """A candidate that matched the declared profile.

    ``identity`` is ``IdentityOutsideProfile``. The value root is not an
    effective date and does not carry identity facts.
    """

    profile_id: str
    work_reference: str
    expression_reference: str
    compartments: tuple[str, ...]
    loci: tuple[AddressClosedLocus, ...]
    identity: IdentityOutsideProfile
    value_root: str

    def __post_init__(self) -> None:
        if self.profile_id != ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1:
            raise ValueError("profile_id is not the address-closed profile")
        if type(self.identity) is not IdentityOutsideProfile:
            raise TypeError("identity must be IdentityOutsideProfile")
        # Stored fields must already be the profile's normalized fields.
        # A hand-built value cannot keep a population the profile rewrote.
        profile = AddressClosedProfile(
            work_reference=self.work_reference,
            expression_reference=self.expression_reference,
            compartments=self.compartments,
            loci=self.loci,
        )
        if self.work_reference != profile.work_reference:
            raise ValueError("work_reference is not the normalized address-closed field")
        if self.expression_reference != profile.expression_reference:
            raise ValueError("expression_reference is not the normalized address-closed field")
        if self.compartments != profile.compartments:
            raise ValueError("compartments is not the normalized address-closed field")
        if self.loci != profile.loci:
            raise ValueError("loci is not the normalized address-closed field")
        expected = _value_root(
            self.work_reference,
            self.expression_reference,
            self.compartments,
            self.loci,
        )
        if self.value_root != expected:
            raise ValueError("value root does not match the address-closed body")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedProfileCheckProduced:
    """The candidate is the declared profile. This is the only produced carrier."""

    state: AddressClosedLegalState

    def __post_init__(self) -> None:
        if type(self.state) is not AddressClosedLegalState:
            raise TypeError("produced check requires an AddressClosedLegalState")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedProfileCheckRefused:
    """The candidate is not the declared profile. No state is produced."""

    refusals: tuple[AddressClosedRefusal, ...]

    def __post_init__(self) -> None:
        if type(self.refusals) is not tuple or not self.refusals:
            raise ValueError("a refusal outcome names at least one refusal")
        for refusal in self.refusals:
            if type(refusal) is not AddressClosedRefusal:
                raise TypeError("refusal must be an AddressClosedRefusal")


AddressClosedProfileCheck = AddressClosedProfileCheckProduced | AddressClosedProfileCheckRefused


def address_closed_profile_refusals(
    profile: AddressClosedProfile,
    candidate: AddressClosedCandidate,
) -> tuple[AddressClosedRefusal, ...]:
    """Validate admitted contributions without constructing a legal state.

    Missing, surplus, duplicate, and misplaced content refuse the candidate.
    A misplaced child is named and left where the candidate put it: the check
    does not reparent, reorder, drop, or produce a corrected value. Enactment
    construction may consume this relation before the planner closes actual
    initial states. Empty refusals establish only the declared profile match.
    """

    if type(profile) is not AddressClosedProfile or type(candidate) is not AddressClosedCandidate:
        raise TypeError("address-closed check requires the declared profile and the candidate")
    refusals: list[AddressClosedRefusal] = []
    if candidate.work_reference != profile.work_reference:
        refusals.append(
            _refusal(
                AddressClosedRefusalFacet.WORK,
                WorkRefusalSubject(work_reference=candidate.work_reference),
            )
        )
    if candidate.expression_reference != profile.expression_reference:
        refusals.append(
            _refusal(
                AddressClosedRefusalFacet.EXPRESSION,
                ExpressionRefusalSubject(expression_reference=candidate.expression_reference),
            )
        )
    if candidate.compartments != profile.compartments:
        refusals.append(
            _refusal(
                AddressClosedRefusalFacet.COMPARTMENT_POPULATION,
                CompartmentPopulationRefusalSubject(expected=profile.compartments, actual=candidate.compartments),
            )
        )
    declared = {locus.locus_id: locus for locus in profile.loci}
    grouped: dict[str, list[AddressClosedLocus]] = {}
    for locus in candidate.loci:
        grouped.setdefault(locus.locus_id, []).append(locus)
    for locus_id, nodes in grouped.items():
        expected = declared.get(locus_id)
        if expected is None:
            refusals.append(
                _refusal(
                    AddressClosedRefusalFacet.OUTSIDE_LOCUS,
                    LocusRefusalSubject(locus_id=locus_id),
                )
            )
            continue
        if len(nodes) != 1:
            refusals.append(
                _refusal(
                    AddressClosedRefusalFacet.REPEATED_LOCUS,
                    LocusRefusalSubject(locus_id=locus_id),
                )
            )
        if any(_same_locus(expected, node) for node in nodes):
            continue
        for node in nodes:
            refusals.extend(_locus_defects(expected, node))
    for locus in profile.loci:
        if locus.locus_id not in grouped:
            refusals.append(
                _refusal(
                    AddressClosedRefusalFacet.ABSENT_LOCUS,
                    LocusRefusalSubject(locus_id=locus.locus_id),
                )
            )
    occurrences: dict[str, set[str]] = {}
    occurrence_counts: Counter[str] = Counter()
    for locus in candidate.loci:
        occurrence_counts[locus.occurrence_reference] += 1
        occurrences.setdefault(locus.occurrence_reference, set()).add(locus.locus_id)
    for occurrence, locus_ids in occurrences.items():
        if occurrence_counts[occurrence] > 1 and len(locus_ids) > 1:
            refusals.append(
                _refusal(
                    AddressClosedRefusalFacet.REPEATED_OCCURRENCE,
                    OccurrenceRefusalSubject(occurrence_reference=occurrence),
                )
            )
    return tuple(sorted(set(refusals), key=_refusal_sort_key))


def check_address_closed_profile(
    profile: AddressClosedProfile,
    candidate: AddressClosedCandidate,
) -> AddressClosedProfileCheck:
    """Check the declared profile, then construct its address-closed state."""
    unique = address_closed_profile_refusals(profile, candidate)
    if unique:
        return AddressClosedProfileCheckRefused(refusals=unique)
    return AddressClosedProfileCheckProduced(state=_owned_state(profile))


def same_address_closed_state(
    left: AddressClosedLegalState,
    right: AddressClosedLegalState,
) -> bool:
    """Named address-closed equality. Dataclass equality is not this relation."""

    if type(left) is not AddressClosedLegalState or type(right) is not AddressClosedLegalState:
        raise TypeError("address-closed equality requires produced states")
    if (
        left.profile_id != right.profile_id
        or left.work_reference != right.work_reference
        or left.expression_reference != right.expression_reference
    ):
        return False
    return left.value_root == right.value_root


def project_address_closed_refusal_reason(
    facet: AddressClosedRefusalFacet,
) -> AddressClosedRefusalReason:
    """Project the diagnostic reason of one refusal facet.

    The projection is not stored on the refusal and is not a second fact a
    caller can set.
    """

    if type(facet) is not AddressClosedRefusalFacet:
        raise TypeError("refusal facet must be an AddressClosedRefusalFacet")
    match facet:
        case AddressClosedRefusalFacet.WORK:
            return AddressClosedRefusalReason.WORK
        case AddressClosedRefusalFacet.EXPRESSION:
            return AddressClosedRefusalReason.EXPRESSION
        case AddressClosedRefusalFacet.COMPARTMENT_POPULATION:
            return AddressClosedRefusalReason.COMPARTMENT
        case (
            AddressClosedRefusalFacet.PARENT
            | AddressClosedRefusalFacet.SIBLING_ORDER
            | AddressClosedRefusalFacet.COMPARTMENT
            | AddressClosedRefusalFacet.OCCURRENCE
            | AddressClosedRefusalFacet.CONTENT_ORDER
        ):
            return AddressClosedRefusalReason.MISPLACED_CONTENT
        case AddressClosedRefusalFacet.ABSENT_LOCUS | AddressClosedRefusalFacet.COMPONENT_ABSENT:
            return AddressClosedRefusalReason.MISSING_CONTENT
        case AddressClosedRefusalFacet.OUTSIDE_LOCUS | AddressClosedRefusalFacet.COMPONENT_OUTSIDE:
            return AddressClosedRefusalReason.SURPLUS_CONTENT
        case (
            AddressClosedRefusalFacet.REPEATED_LOCUS
            | AddressClosedRefusalFacet.REPEATED_OCCURRENCE
            | AddressClosedRefusalFacet.REPEATED_COMPONENT
        ):
            return AddressClosedRefusalReason.DUPLICATE_CONTENT
        case _:
            assert_never(facet)


def _owned_state(profile: AddressClosedProfile) -> AddressClosedLegalState:
    """Copy the checked population into the produced value."""

    loci = tuple(
        AddressClosedLocus(
            locus_id=locus.locus_id,
            compartment_id=locus.compartment_id,
            parent=locus.parent,
            sibling_order=locus.sibling_order,
            occurrence_reference=locus.occurrence_reference,
            content=tuple(locus.content),
        )
        for locus in profile.loci
    )
    return AddressClosedLegalState(
        profile_id=ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1,
        work_reference=profile.work_reference,
        expression_reference=profile.expression_reference,
        compartments=profile.compartments,
        loci=loci,
        identity=IdentityOutsideProfile(),
        value_root=_value_root(
            profile.work_reference,
            profile.expression_reference,
            profile.compartments,
            loci,
        ),
    )


def _locus_defects(
    expected: AddressClosedLocus,
    actual: AddressClosedLocus,
) -> tuple[AddressClosedRefusal, ...]:
    refusals: list[AddressClosedRefusal] = []
    subject = LocusRefusalSubject(locus_id=expected.locus_id)
    if actual.parent != expected.parent:
        refusals.append(_refusal(AddressClosedRefusalFacet.PARENT, subject))
    if actual.sibling_order != expected.sibling_order:
        refusals.append(_refusal(AddressClosedRefusalFacet.SIBLING_ORDER, subject))
    if actual.compartment_id != expected.compartment_id:
        refusals.append(_refusal(AddressClosedRefusalFacet.COMPARTMENT, subject))
    if actual.occurrence_reference != expected.occurrence_reference:
        refusals.append(_refusal(AddressClosedRefusalFacet.OCCURRENCE, subject))
    refusals.extend(_content_defects(expected, actual))
    return tuple(refusals)


def _content_defects(
    expected: AddressClosedLocus,
    actual: AddressClosedLocus,
) -> tuple[AddressClosedRefusal, ...]:
    expected_counts = Counter(
        (component.kind, component.commitment) for component in expected.content
    )
    actual_counts = Counter((component.kind, component.commitment) for component in actual.content)
    refusals: list[AddressClosedRefusal] = []
    for key, actual_count in actual_counts.items():
        expected_count = expected_counts[key]
        if actual_count <= expected_count:
            continue
        kind, commitment = key
        facet = (
            AddressClosedRefusalFacet.REPEATED_COMPONENT
            if expected_count > 0
            else AddressClosedRefusalFacet.COMPONENT_OUTSIDE
        )
        refusals.append(
            _refusal(
                facet,
                ContentComponentRefusalSubject(locus_id=expected.locus_id, kind=kind, commitment=commitment),
            )
        )
    for key, expected_count in expected_counts.items():
        if actual_counts[key] < expected_count:
            kind, commitment = key
            refusals.append(
                _refusal(
                    AddressClosedRefusalFacet.COMPONENT_ABSENT,
                    ContentComponentRefusalSubject(locus_id=expected.locus_id, kind=kind, commitment=commitment),
                )
            )
    if expected_counts == actual_counts and actual.content != expected.content:
        refusals.append(
            _refusal(
                AddressClosedRefusalFacet.CONTENT_ORDER,
                LocusRefusalSubject(locus_id=expected.locus_id),
            )
        )
    return tuple(refusals)


def _same_locus(expected: AddressClosedLocus, actual: AddressClosedLocus) -> bool:
    return (
        actual.compartment_id == expected.compartment_id
        and actual.parent == expected.parent
        and actual.sibling_order == expected.sibling_order
        and actual.occurrence_reference == expected.occurrence_reference
        and actual.content == expected.content
    )


def _require_subject(facet: AddressClosedRefusalFacet, subject: AddressClosedRefusalSubject) -> None:
    match facet:
        case AddressClosedRefusalFacet.WORK:
            expected_type: type[AddressClosedRefusalSubject] = WorkRefusalSubject
        case AddressClosedRefusalFacet.EXPRESSION:
            expected_type = ExpressionRefusalSubject
        case AddressClosedRefusalFacet.COMPARTMENT_POPULATION:
            expected_type = CompartmentPopulationRefusalSubject
        case (
            AddressClosedRefusalFacet.PARENT
            | AddressClosedRefusalFacet.SIBLING_ORDER
            | AddressClosedRefusalFacet.COMPARTMENT
            | AddressClosedRefusalFacet.OCCURRENCE
            | AddressClosedRefusalFacet.CONTENT_ORDER
            | AddressClosedRefusalFacet.ABSENT_LOCUS
            | AddressClosedRefusalFacet.OUTSIDE_LOCUS
            | AddressClosedRefusalFacet.REPEATED_LOCUS
        ):
            expected_type = LocusRefusalSubject
        case (
            AddressClosedRefusalFacet.COMPONENT_ABSENT
            | AddressClosedRefusalFacet.COMPONENT_OUTSIDE
            | AddressClosedRefusalFacet.REPEATED_COMPONENT
        ):
            expected_type = ContentComponentRefusalSubject
        case AddressClosedRefusalFacet.REPEATED_OCCURRENCE:
            expected_type = OccurrenceRefusalSubject
        case _:
            assert_never(facet)
    if type(subject) is not expected_type:
        raise TypeError("refusal subject does not match its facet")


def _refusal(
    facet: AddressClosedRefusalFacet,
    subject: AddressClosedRefusalSubject,
) -> AddressClosedRefusal:
    return AddressClosedRefusal(facet=facet, subject=subject)


def _refusal_sort_key(refusal: AddressClosedRefusal) -> tuple[str, ...]:
    # The diagnostic projection keeps the previous refusal order. It is not stored.
    reason = project_address_closed_refusal_reason(refusal.facet)
    return (reason.value, refusal.facet.value, *_subject_key(refusal.subject))


def _subject_key(subject: AddressClosedRefusalSubject) -> tuple[str, ...]:
    match subject:
        case WorkRefusalSubject() as work:
            return ("work", work.work_reference)
        case ExpressionRefusalSubject() as expression:
            return ("expression", expression.expression_reference)
        case CompartmentPopulationRefusalSubject() as population:
            return (
                "compartments",
                "\0".join(population.expected),
                "\0".join(population.actual),
            )
        case LocusRefusalSubject() as locus:
            return ("locus", locus.locus_id)
        case ContentComponentRefusalSubject() as component:
            return ("content", component.locus_id, component.kind.value, component.commitment)
        case OccurrenceRefusalSubject() as occurrence:
            return ("occurrence", occurrence.occurrence_reference)
        case _:
            assert_never(subject)


def _require_closed_profile(
    compartments: tuple[str, ...],
    loci: tuple[AddressClosedLocus, ...],
) -> None:
    if not compartments:
        raise ValueError("compartment population is empty")
    if len(set(compartments)) != len(compartments):
        raise ValueError("duplicate compartment")
    if not loci:
        raise ValueError("locus population is empty")
    if len({locus.locus_id for locus in loci}) != len(loci):
        raise ValueError("duplicate locus")
    if len({locus.occurrence_reference for locus in loci}) != len(loci):
        raise ValueError("duplicate occurrence reference")
    compartment_ids = set(compartments)
    by_id = {locus.locus_id: locus for locus in loci}
    for locus in loci:
        if locus.compartment_id not in compartment_ids:
            raise ValueError("locus compartment is outside the declared population")
        if not locus.content:
            raise ValueError("admitted content is empty")
        if len({(item.kind, item.commitment) for item in locus.content}) != len(locus.content):
            raise ValueError("duplicate admitted content")
        parent = locus.parent
        if type(parent) is CompartmentParent:
            if parent.compartment_id != locus.compartment_id:
                raise ValueError("compartment root does not match the locus compartment")
            if parent.compartment_id not in compartment_ids:
                raise ValueError("compartment root is outside the declared population")
            continue
        if type(parent) is LocusParent:
            host = by_id.get(parent.locus_id)
            if host is None:
                raise ValueError("parent locus is outside the declared population")
            if host.compartment_id != locus.compartment_id:
                raise ValueError("parent is in a different compartment")
            continue
        assert_never(parent)
    _require_acyclic(loci)
    _require_dense_orders(loci)


def _require_acyclic(loci: tuple[AddressClosedLocus, ...]) -> None:
    by_id = {locus.locus_id: locus for locus in loci}
    for start in loci:
        seen: set[str] = set()
        current = start
        while True:
            if current.locus_id in seen:
                raise ValueError("locus parent relation is cyclic")
            seen.add(current.locus_id)
            parent = current.parent
            if type(parent) is CompartmentParent:
                break
            if type(parent) is LocusParent:
                host = by_id.get(parent.locus_id)
                if host is None:
                    raise ValueError("parent locus is outside the declared population")
                current = host
                continue
            assert_never(parent)


def _require_dense_orders(loci: tuple[AddressClosedLocus, ...]) -> None:
    grouped: dict[AddressClosedParent, list[int]] = {}
    for locus in loci:
        grouped.setdefault(locus.parent, []).append(locus.sibling_order)
    for orders in grouped.values():
        if sorted(orders) != list(range(len(orders))):
            raise ValueError("sibling order is not the complete legal order")


def _ordered_loci(
    compartments: tuple[str, ...],
    loci: tuple[AddressClosedLocus, ...],
) -> tuple[AddressClosedLocus, ...]:
    grouped: dict[AddressClosedParent, list[AddressClosedLocus]] = {}
    for locus in loci:
        grouped.setdefault(locus.parent, []).append(locus)
    for children in grouped.values():
        children.sort(key=lambda child: child.sibling_order)
    ordered: list[AddressClosedLocus] = []

    def walk(parent: AddressClosedParent) -> None:
        # The index holds only parents that have children; a leaf is absent.
        if parent not in grouped:
            return
        for child in grouped[parent]:
            ordered.append(child)
            walk(LocusParent(locus_id=child.locus_id))

    for compartment_id in compartments:
        walk(CompartmentParent(compartment_id=compartment_id))
    if len(ordered) != len(loci):
        raise ValueError("locus population is not a forest under the declared compartments")
    return tuple(ordered)


def _value_root(
    work_reference: str,
    expression_reference: str,
    compartments: tuple[str, ...],
    loci: tuple[AddressClosedLocus, ...],
) -> str:
    body = {
        "compartments": list(compartments),
        "expression_reference": expression_reference,
        "identity": _IDENTITY_OUTSIDE_PROFILE,
        "loci": [_encode_locus(locus) for locus in _ordered_loci(compartments, loci)],
        "profile_id": ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1,
        "work_reference": work_reference,
    }
    return leaf_hash(_ROOT_DOMAIN, body)


def _encode_locus(
    locus: AddressClosedLocus,
) -> dict[str, str | int | list[dict[str, str]] | dict[str, str]]:
    return {
        "compartment_id": locus.compartment_id,
        "content": [
            {"commitment": component.commitment, "kind": component.kind.value}
            for component in locus.content
        ],
        "locus_id": locus.locus_id,
        "occurrence_reference": locus.occurrence_reference,
        "parent": _encode_parent(locus.parent),
        "sibling_order": locus.sibling_order,
    }


def _encode_parent(parent: AddressClosedParent) -> dict[str, str]:
    if type(parent) is CompartmentParent:
        return {"id": parent.compartment_id, "kind": "compartment"}
    if type(parent) is LocusParent:
        return {"id": parent.locus_id, "kind": "locus"}
    assert_never(parent)


def _require_compartments(value: tuple[str, ...]) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError("compartments must be a tuple")
    return tuple(_token(item, label="compartment_id") for item in value)


def _require_loci(value: tuple[AddressClosedLocus, ...]) -> tuple[AddressClosedLocus, ...]:
    if type(value) is not tuple:
        raise TypeError("loci must be a tuple")
    loci: list[AddressClosedLocus] = []
    for locus in value:
        if type(locus) is not AddressClosedLocus:
            raise TypeError("locus must be an AddressClosedLocus")
        loci.append(locus)
    return tuple(loci)


def _require_content(value: tuple[AdmittedContentComponent, ...]) -> tuple[AdmittedContentComponent, ...]:
    if type(value) is not tuple:
        raise TypeError("content must be a tuple")
    content: list[AdmittedContentComponent] = []
    for component in value:
        if type(component) is not AdmittedContentComponent:
            raise TypeError("content component must be an AdmittedContentComponent")
        content.append(component)
    return tuple(content)


def _token(value: str, *, label: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{label} must be a str")
    normalized = unicodedata.normalize("NFC", value)
    if normalized.strip() == "":
        raise ValueError(f"{label} is empty")
    return normalized


def _require_token(value: str, *, label: str) -> None:
    """Validate without rewriting: a carrier refuses a non-NFC or empty token."""
    if _token(value, label=label) != value:
        raise ValueError(f"{label} must be NFC-normalized")


def _sibling_order(value: int) -> int:
    if type(value) is not int:
        raise TypeError("sibling_order must be an int")
    if value < 0:
        raise ValueError("sibling_order is negative")
    return value


# ---------------------------------------------------------------------------
# Address-closed legal-state value V1: closure of one complete positive forest
# ---------------------------------------------------------------------------

ADDRESS_CLOSED_LEGAL_STATE_VALUE_V1 = "address-closed-legal-state-value-v1"
ADDRESS_CLOSED_ATTR_PROFILE_V1 = "address-closed-attr-profile-v1"
# Acceptance revision of the V1 attr profile. The profile id is committed in
# every V1 root and is unchanged; the revision names which forests the profile
# accepts. r1 refused every ``lawvm_source_inline_tags`` record; r2 admits one
# whose every tag is presentational, as projection evidence outside the root.
# r3 no longer admits ``class``. A class string is unclassified whatever its
# value, so the admitted projection set is narrower. Admitted legal attrs are
# unchanged, and the profile id committed in the value root stays. A persisted
# refusal binds the revision that refused it.
ADDRESS_CLOSED_ATTR_ACCEPTANCE_V1 = "address-closed-attr-profile-v1.acceptance-r3"
# Compartment profile ratified by the owner on 2026-11-06
#: title, body
# and operative attachments are legal compartments; preface, preamble and
# conclusions are documentary source evidence outside the value, retained and
# accounted, never dropped.
ADDRESS_CLOSED_COMPARTMENT_PROFILE_V1 = "address-closed-compartment-profile-v1"
TITLE_COMPARTMENT = "title"
BODY_COMPARTMENT = "body"
ATTACHMENTS_COMPARTMENT = "attachments"
_NODE_COMMITMENT_DOMAIN_V1 = "address-closed-legal-node-commitment-v1"
_TITLE_COMMITMENT_DOMAIN_V1 = "address-closed-legal-title-commitment-v1"
_VALUE_ROOT_DOMAIN_V1 = "address-closed-legal-state-value-root-v1"
_NEGATIVE_OCCUPANCY_OUTSIDE_PROFILE_V1 = "negative-occupancy-outside-profile-v1"
_DOCUMENTARY_NODE_KINDS = frozenset({IRNodeKind.PREAMBLE})


@final
class LegalStateScope(Enum):
    """The exact value domain. A body fragment is not a complete statute."""

    FULL_WORK = "full_work"
    BODY_FRAGMENT = "body_fragment"


@final
class AddressClosedAttrDisposition(Enum):
    """Closed V1 classification of one ``IRNode.attrs`` key."""

    ADMITTED_LEGAL = "admitted_legal"
    PROJECTION_EVIDENCE = "projection_evidence"


# Attr profile under the owner ruling of 2026-11-06
#.
# Meaning-bearing attrs stay in the value: the restriction dates (read by
# ``materialize_irnode_as_of``) and the element identifier. ``class`` is not
# projection evidence because the key is ``class``. Any class string is
# unclassified and withholds the value. This profile does not know which
# tokens a frontend admits, and it takes no allowlist. ``lawvm_source_inline_tags``,
# the FI parse's record of the inline markup whose text the node's own text
# already carries, is projection evidence only when every recorded tag is
# presentational (``_PRESENTATIONAL_INLINE_TAGS_V1``): ``sub``, ``sup`` or any
# other tag can carry meaning the flattened text loses, so such a record is
# unclassified. ``span`` is not presentational: the record keeps only tag
# names, and a source span can carry a meaningful class (``corrigendum``), so
# a recorded span withholds the value. That inline-tag key was unclassified
# and withheld every forest carrying it; V1 admits it as projection evidence.
# Root semantics are unchanged: no V1 root committed it, and it stays outside
# the root. Every other key is unclassified and withholds the value; a new
# admitted key needs a new profile.
ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1: Mapping[str, AddressClosedAttrDisposition] = MappingProxyType(
    {
        "RestrictStartDate": AddressClosedAttrDisposition.ADMITTED_LEGAL,
        "RestrictEndDate": AddressClosedAttrDisposition.ADMITTED_LEGAL,
        "eId": AddressClosedAttrDisposition.ADMITTED_LEGAL,
        "lawvm_source_inline_tags": AddressClosedAttrDisposition.PROJECTION_EVIDENCE,
    }
)
# The one tuple-shaped key: a non-empty tuple of non-empty markup names. Every
# other classified key carries an exact str.
_TUPLE_VALUED_ATTRS_V1 = frozenset({"lawvm_source_inline_tags"})
_PRESENTATIONAL_INLINE_TAGS_V1 = frozenset({"b", "em", "i", "strong", "u"})


class _AttrShapeInput(Protocol):
    """Any value inspected by the V1 attribute-shape predicate.

    The predicate exists to reject a wrong runtime shape before admission, so
    its input cannot be narrowed to the admitted union in advance. An empty
    protocol names "arbitrary value" without a bare ``object`` annotation.
    """


def _attr_value_holds(
    value: _AttrShapeInput, key: str
) -> TypeIs[str | tuple[str, ...]]:
    if key in _TUPLE_VALUED_ATTRS_V1:
        return (type(value) is tuple and bool(value)
                and all(type(item) is str and item != "" for item in value))
    return type(value) is str


def _attr_value_classified(key: str, value: str | tuple[str, ...]) -> bool:
    """A well-shaped value the profile classifies; an inline-markup record only
    when every recorded tag is presentational."""
    if key == "lawvm_source_inline_tags":
        return all(tag in _PRESENTATIONAL_INLINE_TAGS_V1 for tag in value)
    return True


@final
class DocumentaryCompartmentKind(Enum):
    PREFACE = "preface"
    PREAMBLE = "preamble"
    CONCLUSIONS = "conclusions"


@final
class AttachmentCompleteness(Enum):
    """Upstream claim about the operative attachment population."""

    COMPLETE = "complete"
    UNRESOLVED = "unresolved"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalTitleText:
    """A title an upstream owner established as legal content."""

    text: str

    def __post_init__(self) -> None:
        _require_token(self.text, label="title text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TitleNotEstablished:
    """No upstream owner established the title. Not an empty title."""

    reason: str

    def __post_init__(self) -> None:
        _require_token(self.reason, label="title reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DocumentaryCompartmentEvidence:
    """A documentary compartment kept as source evidence, outside the value."""

    kind: DocumentaryCompartmentKind
    source_root: str

    def __post_init__(self) -> None:
        if type(self.kind) is not DocumentaryCompartmentKind:
            raise TypeError("documentary kind must be a DocumentaryCompartmentKind")
        _require_token(self.source_root, label="source_root")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedForestInput:
    """One complete positive forest offered for closure.

    A full work needs an established title and a complete attachment
    population. A body fragment carries neither and closes only the body.
    """

    work_reference: str
    expression_reference: str
    scope: LegalStateScope
    title: LegalTitleText | TitleNotEstablished
    body: IRNode
    attachments: tuple[IRNode, ...]
    attachment_completeness: AttachmentCompleteness
    documentary: tuple[DocumentaryCompartmentEvidence, ...]

    def __post_init__(self) -> None:
        _require_token(self.work_reference, label="work_reference")
        _require_token(self.expression_reference, label="expression_reference")
        if type(self.scope) is not LegalStateScope:
            raise TypeError("scope must be a LegalStateScope")
        if type(self.title) is not LegalTitleText and type(self.title) is not TitleNotEstablished:
            raise TypeError("title must be LegalTitleText or TitleNotEstablished")
        if type(self.body) is not IRNode:
            raise TypeError("body must be an exact IRNode")
        if type(self.attachments) is not tuple or any(type(node) is not IRNode for node in self.attachments):
            raise TypeError("attachments must be a tuple of exact IRNode roots")
        if type(self.attachment_completeness) is not AttachmentCompleteness:
            raise TypeError("attachment_completeness must be an AttachmentCompleteness")
        if type(self.documentary) is not tuple or any(
            type(item) is not DocumentaryCompartmentEvidence for item in self.documentary
        ):
            raise TypeError("documentary must be a tuple of DocumentaryCompartmentEvidence")


@final
class AddressClosedClosureRefusalCode(Enum):
    BODY_ROOT_KIND = "body_root_kind"
    TITLE_NOT_ESTABLISHED = "title_not_established"
    ATTACHMENTS_UNRESOLVED = "attachments_unresolved"
    FRAGMENT_CARRIES_FULL_WORK_COMPARTMENT = "fragment_carries_full_work_compartment"
    DOCUMENTARY_NODE_IN_LEGAL_COMPARTMENT = "documentary_node_in_legal_compartment"
    UNCLASSIFIED_ATTRIBUTE = "unclassified_attribute"
    ATTRIBUTE_SHAPE = "attribute_shape"
    NODE_TEXT_SHAPE = "node_text_shape"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedClosureRefusal:
    code: AddressClosedClosureRefusalCode
    locus_id: str
    detail: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class NegativeOccupancyOutsideProfile:
    """Nominal negative side of the V1 occupancy partition.

    V1 represents no explicitly negative locus. A locus outside the positive
    population is therefore neither present nor proved absent; it is not an
    empty negative set.
    """


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedLegalStateValue:
    """One complete immutable V1 legal value.

    ``body`` and ``attachments`` are the positive forest; ``state`` is its
    closed locus population and ``value_root`` commits the domain and that
    population. Construction recomputes both from the forest, so a value
    cannot carry loci its forest does not have. Identity is outside the
    profile.

    Occupancy is explicit: the declared loci are the positive population
    (``state.loci``) and the negative side is ``negative_occupancy``. The root
    commits both, so a later profile with explicit negatives has another root.
    """

    scope: LegalStateScope
    title: LegalTitleText | None
    body: IRNode
    attachments: tuple[IRNode, ...]
    state: AddressClosedLegalState
    negative_occupancy: NegativeOccupancyOutsideProfile
    value_root: str

    def __post_init__(self) -> None:
        if type(self.scope) is not LegalStateScope:
            raise TypeError("scope must be a LegalStateScope")
        if self.scope is LegalStateScope.FULL_WORK:
            if type(self.title) is not LegalTitleText:
                raise ValueError("a full-work value has an established title")
        elif self.title is not None or self.attachments:
            raise ValueError("a body fragment carries no title or attachment compartment")
        if type(self.state) is not AddressClosedLegalState:
            raise TypeError("state must be an AddressClosedLegalState")
        if type(self.negative_occupancy) is not NegativeOccupancyOutsideProfile:
            raise TypeError("V1 negative occupancy is NegativeOccupancyOutsideProfile")
        forest_loci = _forest_loci(self.scope, self.title, self.body, self.attachments)
        loci = forest_loci.loci
        if forest_loci.refusals:
            raise ValueError("forest is not closed under the V1 profile")
        if self.state.compartments != _scope_compartments(self.scope) or self.state.loci != loci:
            raise ValueError("state is not the locus population of the forest")
        if self.value_root != _legal_value_root(self.scope, self.state):
            raise ValueError("value root does not commit this domain and state")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProjectionAttributeEvidence:
    """One presentational attr kept as projection evidence, outside the root."""

    locus_id: str
    key: str
    value: str | tuple[str, ...]

    def __post_init__(self) -> None:
        _require_token(self.locus_id, label="locus_id")
        if ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1.get(self.key) is not AddressClosedAttrDisposition.PROJECTION_EVIDENCE:
            raise ValueError("projection evidence names a projection-evidence attr")
        if not _attr_value_holds(self.value, self.key):
            raise TypeError("projection evidence value does not have its attr's shape")
        if not _attr_value_classified(self.key, self.value):
            raise ValueError("projection evidence value is not classified by the attr profile")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedClosureProduced:
    """The only positive closure outcome.

    Documentary compartments and presentational attrs are account only: they
    are retained here and are outside ``value``.
    """

    value: AddressClosedLegalStateValue
    documentary: tuple[DocumentaryCompartmentEvidence, ...]
    projection: tuple[ProjectionAttributeEvidence, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedClosureUnavailable:
    """No value. Every refusal names its locus."""

    refusals: tuple[AddressClosedClosureRefusal, ...]

    def __post_init__(self) -> None:
        if type(self.refusals) is not tuple or not self.refusals:
            raise ValueError("an unavailable closure names at least one refusal")


AddressClosedClosureOutcome = AddressClosedClosureProduced | AddressClosedClosureUnavailable


def close_address_closed_legal_state(forest: AddressClosedForestInput) -> AddressClosedClosureOutcome:
    """Close one forest into a V1 value, or name every reason it cannot be.

    The closure does not clean, reorder, drop or reclassify a node. A
    documentary node inside the legal forest, an unclassified attr, an
    unestablished title or an unresolved attachment population withholds the
    value.
    """

    if type(forest) is not AddressClosedForestInput:
        raise TypeError("closure requires an AddressClosedForestInput")
    refusals: list[AddressClosedClosureRefusal] = []
    title: LegalTitleText | None = None
    if forest.scope is LegalStateScope.FULL_WORK:
        if type(forest.title) is TitleNotEstablished:
            refusals.append(
                _closure_refusal(
                    AddressClosedClosureRefusalCode.TITLE_NOT_ESTABLISHED, _TITLE_LOCUS, forest.title.reason
                )
            )
        elif type(forest.title) is LegalTitleText:
            title = forest.title
        if forest.attachment_completeness is not AttachmentCompleteness.COMPLETE:
            refusals.append(
                _closure_refusal(
                    AddressClosedClosureRefusalCode.ATTACHMENTS_UNRESOLVED,
                    ATTACHMENTS_COMPARTMENT + ":",
                    "the operative attachment population is not complete",
                )
            )
    elif forest.attachments or type(forest.title) is LegalTitleText:
        refusals.append(
            _closure_refusal(
                AddressClosedClosureRefusalCode.FRAGMENT_CARRIES_FULL_WORK_COMPARTMENT,
                BODY_COMPARTMENT + ":",
                "a body fragment declares a title or attachments",
            )
        )
    forest_loci = _forest_loci(forest.scope, title, forest.body, forest.attachments)
    loci, projection = forest_loci.loci, forest_loci.projection
    refusals.extend(forest_loci.refusals)
    if refusals:
        return AddressClosedClosureUnavailable(refusals=tuple(refusals))
    state = _owned_state(
        AddressClosedProfile(
            work_reference=forest.work_reference,
            expression_reference=forest.expression_reference,
            compartments=_scope_compartments(forest.scope),
            loci=loci,
        )
    )
    return AddressClosedClosureProduced(
        value=AddressClosedLegalStateValue(
            scope=forest.scope,
            title=title,
            body=forest.body,
            attachments=forest.attachments,
            state=state,
            negative_occupancy=NegativeOccupancyOutsideProfile(),
            value_root=_legal_value_root(forest.scope, state),
        ),
        documentary=forest.documentary,
        projection=projection,
    )


def _closure_refusal(
    code: AddressClosedClosureRefusalCode,
    locus_id: str,
    detail: str,
) -> AddressClosedClosureRefusal:
    return AddressClosedClosureRefusal(code=code, locus_id=locus_id, detail=detail)


def address_closed_legal_node_commitment(node: IRNode) -> str:
    """V1 node-local commitment: kind, label, text and admitted attrs.

    Children are committed by the locus topology, not here. Raises when the
    node is outside the V1 attr profile; closure reports that as a refusal.
    """

    node_commitment = _node_commitment(node, locus_id="node")
    if node_commitment.commitment is None:
        raise ValueError(
            "node is outside the V1 attr profile: " + ", ".join(r.detail for r in node_commitment.refusals)
        )
    return node_commitment.commitment


def address_closed_title_commitment(title: LegalTitleText) -> str:
    """V1 commitment of the title compartment's one locus."""

    if type(title) is not LegalTitleText:
        raise TypeError("title commitment requires LegalTitleText")
    return leaf_hash(_TITLE_COMMITMENT_DOMAIN_V1, {"title": title.text})


def same_address_closed_legal_value(
    left: AddressClosedLegalStateValue,
    right: AddressClosedLegalStateValue,
) -> bool:
    """Named V1 value equality. Dataclass equality is not this relation."""

    if type(left) is not AddressClosedLegalStateValue or type(right) is not AddressClosedLegalStateValue:
        raise TypeError("V1 value equality requires two AddressClosedLegalStateValue")
    return left.value_root == right.value_root


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressClosedLegalValueIndex:
    """Derived index over one value. Rebuilding it changes nothing it answers."""

    value_root: str
    node_by_locus: Mapping[str, IRNode]
    children_by_locus: Mapping[str, tuple[str, ...]]


def index_address_closed_legal_value(value: AddressClosedLegalStateValue) -> AddressClosedLegalValueIndex:
    """Recompute the locus-to-node and child indexes from the value alone."""

    if type(value) is not AddressClosedLegalStateValue:
        raise TypeError("index requires an AddressClosedLegalStateValue")
    nodes: dict[str, IRNode] = {}
    children: dict[str, tuple[str, ...]] = {}
    for compartment, roots in _scope_roots(value.scope, value.body, value.attachments):
        for index, root in enumerate(roots):
            stack: list[tuple[str, IRNode]] = [(address_closed_root_locus(compartment, index), root)]
            while stack:
                locus_id, node = stack.pop()
                nodes[locus_id] = node
                kids = tuple(address_closed_child_locus(locus_id, position) for position in range(len(node.children)))
                children[locus_id] = kids
                stack.extend(zip(reversed(kids), reversed(node.children), strict=True))
    return AddressClosedLegalValueIndex(
        value_root=value.value_root,
        node_by_locus=MappingProxyType(nodes),
        children_by_locus=MappingProxyType(children),
    )


def project_address_closed_value_to_ir_statute(value: AddressClosedLegalStateValue) -> IRStatute:
    """One-way compatibility projection for the incumbent ``IRStatute`` reader.

    Only a full-work value projects. A body fragment cannot fill a
    full-statute slot; the projection never invents a title or attachments.
    """

    if type(value) is not AddressClosedLegalStateValue:
        raise TypeError("projection requires an AddressClosedLegalStateValue")
    if value.scope is not LegalStateScope.FULL_WORK or value.title is None:
        raise ValueError("a body-fragment value cannot fill a full-statute slot")
    return IRStatute(
        statute_id=value.state.work_reference,
        title=value.title.text,
        body=value.body,
        supplements=value.attachments,
    )


def address_closed_root_locus(compartment: str, index: int) -> str:
    """State-local locus of one compartment root (the body has one root)."""

    return f"{compartment}:" if compartment == BODY_COMPARTMENT else f"{compartment}:{index}"


def address_closed_child_locus(parent_locus: str, position: int) -> str:
    """State-local locus of the child at ``position`` under ``parent_locus``."""

    separator = "" if parent_locus.endswith(":") else "/"
    return f"{parent_locus}{separator}{position}"


_TITLE_LOCUS = TITLE_COMPARTMENT + ":"


def _scope_compartments(scope: LegalStateScope) -> tuple[str, ...]:
    if scope is LegalStateScope.FULL_WORK:
        return (TITLE_COMPARTMENT, BODY_COMPARTMENT, ATTACHMENTS_COMPARTMENT)
    if scope is LegalStateScope.BODY_FRAGMENT:
        return (BODY_COMPARTMENT,)
    assert_never(scope)


def _scope_roots(
    scope: LegalStateScope,
    body: IRNode,
    attachments: tuple[IRNode, ...],
) -> tuple[tuple[str, tuple[IRNode, ...]], ...]:
    if scope is LegalStateScope.FULL_WORK:
        return ((BODY_COMPARTMENT, (body,)), (ATTACHMENTS_COMPARTMENT, attachments))
    return ((BODY_COMPARTMENT, (body,)),)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ForestLoci:
    """Every locus in legal pre-order, every closure refusal, and the projection evidence."""

    loci: tuple[AddressClosedLocus, ...]
    refusals: tuple[AddressClosedClosureRefusal, ...]
    projection: tuple[ProjectionAttributeEvidence, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _NodeCommitment:
    """One node's V1 commitment, or ``None`` with the refusals that withheld it."""

    commitment: str | None
    refusals: tuple[AddressClosedClosureRefusal, ...]
    projection: tuple[ProjectionAttributeEvidence, ...]


def _forest_loci(
    scope: LegalStateScope,
    title: LegalTitleText | None,
    body: IRNode,
    attachments: tuple[IRNode, ...],
) -> _ForestLoci:
    """Return every locus in legal pre-order, every refusal, and the projection evidence."""

    loci: list[AddressClosedLocus] = []
    refusals: list[AddressClosedClosureRefusal] = []
    projection: list[ProjectionAttributeEvidence] = []
    if title is not None:
        loci.append(
            AddressClosedLocus(
                locus_id=_TITLE_LOCUS,
                compartment_id=TITLE_COMPARTMENT,
                parent=CompartmentParent(compartment_id=TITLE_COMPARTMENT),
                sibling_order=0,
                occurrence_reference="occurrence:" + _TITLE_LOCUS,
                content=(AdmittedContentComponent(kind=AdmittedContentKind.TEXT, commitment=address_closed_title_commitment(title)),),
            )
        )
    if body.kind is not IRNodeKind.BODY:
        refusals.append(
            _closure_refusal(
                AddressClosedClosureRefusalCode.BODY_ROOT_KIND,
                BODY_COMPARTMENT + ":",
                f"body root kind is {body.kind.value}",
            )
        )
    for compartment, roots in _scope_roots(scope, body, attachments):
        for index, root in enumerate(roots):
            stack: list[tuple[str, AddressClosedParent, int, IRNode]] = [
                (address_closed_root_locus(compartment, index), CompartmentParent(compartment_id=compartment), index, root)
            ]
            while stack:
                locus_id, parent, order, node = stack.pop()
                node_commitment = _node_commitment(node, locus_id=locus_id)
                commitment = node_commitment.commitment
                refusals.extend(node_commitment.refusals)
                projection.extend(node_commitment.projection)
                if commitment is not None:
                    loci.append(
                        AddressClosedLocus(
                            locus_id=locus_id,
                            compartment_id=compartment,
                            parent=parent,
                            sibling_order=order,
                            occurrence_reference="occurrence:" + locus_id,
                            content=(AdmittedContentComponent(kind=AdmittedContentKind.TEXT, commitment=commitment),),
                        )
                    )
                host = LocusParent(locus_id=locus_id)
                stack.extend(
                    (address_closed_child_locus(locus_id, position), host, position, child)
                    for position, child in reversed(tuple(enumerate(node.children)))
                )
    return _ForestLoci(loci=tuple(loci), refusals=tuple(refusals), projection=tuple(projection))


def _node_commitment(
    node: IRNode,
    *,
    locus_id: str,
) -> _NodeCommitment:
    if type(node) is not IRNode or type(node.kind) is not IRNodeKind:
        raise TypeError("legal forest requires exact IRNode values")
    refusals: list[AddressClosedClosureRefusal] = []
    if node.kind in _DOCUMENTARY_NODE_KINDS:
        refusals.append(
            _closure_refusal(
                AddressClosedClosureRefusalCode.DOCUMENTARY_NODE_IN_LEGAL_COMPARTMENT,
                locus_id,
                f"{node.kind.value} is documentary under the compartment profile",
            )
        )
    if (node.label is not None and type(node.label) is not str) or type(node.text) is not str:
        refusals.append(
            _closure_refusal(
                AddressClosedClosureRefusalCode.NODE_TEXT_SHAPE, locus_id, "label or text is not exact text"
            )
        )
    admitted: dict[str, str] = {}
    projection: list[ProjectionAttributeEvidence] = []
    for key in sorted(node.attrs):
        disposition = ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1.get(key)
        if disposition is None:
            refusals.append(
                _closure_refusal(
                    AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE, locus_id, f"attr {key!r}"
                )
            )
            continue
        value = node.attrs[key]
        if not _attr_value_holds(value, key):
            refusals.append(
                _closure_refusal(
                    AddressClosedClosureRefusalCode.ATTRIBUTE_SHAPE, locus_id, f"attr {key!r}"
                )
            )
            continue
        if not _attr_value_classified(key, value):
            refusals.append(
                _closure_refusal(
                    AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE, locus_id, f"attr {key!r} value {value!r}"
                )
            )
            continue
        if disposition is AddressClosedAttrDisposition.PROJECTION_EVIDENCE:
            projection.append(ProjectionAttributeEvidence(locus_id=locus_id, key=key, value=value))
            continue
        admitted[key] = value
    if refusals:
        return _NodeCommitment(commitment=None, refusals=tuple(refusals), projection=())
    body = {
        "attr_profile": ADDRESS_CLOSED_ATTR_PROFILE_V1,
        "attrs": admitted,
        "kind": node.kind.value,
        "label": node.label,
        "text": node.text,
    }
    return _NodeCommitment(
        commitment=leaf_hash(_NODE_COMMITMENT_DOMAIN_V1, body), refusals=(), projection=tuple(projection)
    )


def address_closed_legal_value_root(
    *,
    scope: LegalStateScope,
    work_reference: str,
    expression_reference: str,
    loci: tuple[AddressClosedLocus, ...],
) -> str:
    """Canonical V1 value root of one declared locus population.

    The population is normalized and closed exactly as a produced value's
    state is, so an independent checker can compute the root it expects
    without building a tree.
    """

    profile = AddressClosedProfile(
        work_reference=work_reference,
        expression_reference=expression_reference,
        compartments=_scope_compartments(scope),
        loci=loci,
    )
    return _legal_value_root(scope, _owned_state(profile))


def _legal_value_root(scope: LegalStateScope, state: AddressClosedLegalState) -> str:
    return leaf_hash(
        _VALUE_ROOT_DOMAIN_V1,
        {
            "attr_profile": ADDRESS_CLOSED_ATTR_PROFILE_V1,
            "compartment_profile": ADDRESS_CLOSED_COMPARTMENT_PROFILE_V1,
            "negative_occupancy": _NEGATIVE_OCCUPANCY_OUTSIDE_PROFILE_V1,
            "profile": ADDRESS_CLOSED_LEGAL_STATE_VALUE_V1,
            "scope": scope.value,
            "state_root": state.value_root,
        },
    )
