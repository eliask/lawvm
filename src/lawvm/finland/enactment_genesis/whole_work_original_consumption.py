"""Whole-work programme receiver for one checked original.

The receiver reads the genesis computation the programme already holds.
It returns that original's legal content and structural placement, or
withholds the original. It does not change ``OBSERVATION_ONLY``. Only the
full-scope receiver sets ``full_work_checked_origin`` and mints
``CheckedFinlandBaseOrigin``, for a declared and exactly qualified product
whose checked source scope has no blocker.

Owned bytes are not original-enactment source selection. The join leaves
the base-source-set horizon unresolved unless
``select_original_enactment_sources`` produces one revision for this work
and that revision's digest equals the payload digest. A bare digest does
not name the horizon. Process does not supply a universe.

On the admitted exact-source family, rich inline, list and table sections
retain one checked source construction application. Legal IR, reading text
and frame views derive from that immutable application; caller IR is not
stored or cached. The actual derived mapping is independently checked.
Plain sections share the typed section value their existing owner built.
The body-section population comes from original topology before content
family filtering. The qualified default programme now consumes all nine
BODY contributions under its construction profile. The explicit historical
plain-five programme remains separate. Neither scoped product establishes a
full-work legal state, complete non-BODY population or checked origin.

The explicit source-projection-v3 route retains its earlier rich source-only
rows and roots. Other sources keep that unqualified source-reading route.
A source that lacks one content family is not incomplete for that reason
alone. A scoped section that cannot contribute is withheld, not dropped.

Legal parent and order come from the interpretation support edge. The
edge's carrier is a transparent wrapper, so the legal parent is that
carrier's source parent, and the order is the edge ordinal. The receipt
is not sorted by eId. Several roles on one revision are one read: the
section population is the revision's occurrences, not one copy per role.

Original sections are admitted only from a revision whose elaborated
source occurrence is already legal content for that role, compartment,
and occurrence. An evidence-only revision stays on the ledger. Its
section text is not original content. A legal attachment or another
body role on its own revision still is.

When the readiness citation is cited and its checker accepts it against
the citation subject already derived for this request, the receipt keeps
that programme. A self-consistent reference hash is not that acceptance.
The citation does not mint a checked origin and does not make the
original effective on its retained date.
"""


import contextvars
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeComputation,
        OriginalSourceScopeRequest,
        QualifiedFinnishOriginalRegime,
        SourceRegimeProductKind,
    )
    from lawvm.core.address_closed_legal_state import (
        AddressClosedClosureProduced,
        AddressClosedClosureUnavailable,
        DocumentaryCompartmentEvidence,
    )
    from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
    from lawvm.core.ir import IRStatute
    from lawvm.core.selected_legal_state_cut import BaseOriginUnavailable, CheckedBaseLegalState
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FinlandBaseBodyFragmentComputation,
        SourceOwnedProgrammeClosure,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCheckedReference,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimComputation,
        SpanSupersessionRecord,
    )
    from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest

from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedClosureUnavailable,
    DocumentaryCompartmentEvidence,
)
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text, structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverse,
)
from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FinlandEnactmentGenesisComputation,
    InterpretationObservationFacet,
    PlainSectionContentDispositionKind,
    PlainSectionContentContribution,
    SourceOccurrenceTerminal,
    plain_section_ir_value_root,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    POSITIVE_ELEMENT_NAMESPACES,
    PROVISIONS_WRAPPER_NAME_ATTR,
    SECTION_LOCAL_NAME,
    index_syntax_units,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ExclusionListContribution,
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
)
from lawvm.finland.enactment_genesis.original_section_construction import (
    FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1,
    FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3,
    ConstructedOriginalSection,
    RichSectionSource,
    _receive_constructed_original_value,
    check_constructed_original_section,
    construct_original_section,
    read_rich_section_source,
)
from lawvm.finland.exact_source_topology.population import (
    AKN_NS,
    FinlandSourceStructuralOccurrence,
    SourcePopulationChannel,
    SourceRegionKind,
)
from lawvm.substrate.roots import leaf_hash

OriginalSectionContribution = (
    InlinePreservedParagraphContribution
    | ExclusionListContribution
    | OperativeTableContribution
)

# Legal-content roles only. Evidence-only stays a supplement occurrence.
_ORIGINAL_CONTENT_ROLE_COMPARTMENT = {
    BaseSourceRole.METADATA_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_TEXT_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.ATTACHMENT_SOURCE: BaseCompartmentKind.ATTACHMENT,
}


class WholeWorkOriginalConsumptionStatus(StrEnum):
    CONSUMED = "consumed"
    WITHHELD = "withheld"


class WholeWorkOriginalWithholdReason(StrEnum):
    OUTCOME_NOT_PRODUCED = "outcome_not_produced"
    CHECK_REFUSED = "check_refused"
    MISSING_REQUIRED_CONTRIBUTION = "missing_required_contribution"
    EMPTY_CONTENT = "empty_content"
    DUPLICATE_SECTION = "duplicate_section"
    NO_ORIGINAL_SECTIONS = "no_original_sections"
    SOURCE_PLACEMENT_UNRESOLVED = "source_placement_unresolved"
    CONTRIBUTION_PROFILE_UNAVAILABLE = "contribution_profile_unavailable"
    FULL_SOURCE_SCOPE_UNQUALIFIED = "full_source_scope_unqualified"
    CHECKED_ORIGIN_UNQUALIFIED = "checked_origin_unqualified"


@dataclass(frozen=True, slots=True)
class ConsumedOriginalSection:
    """One original section the programme received.

    ``contribution`` is the checked inline, list, or table. A plain section
    has none of those; its meaning is ``section_value``. ``number_text`` and
    ``heading_text`` are the qualified frame leaves. ``content_text`` is the
    reading projection of ``section_value`` or of the rich contribution, not
    a second structure. ``placement_parent_occurrence_id`` is the legal
    parent from the source relation, and ``source_order`` is that relation's
    ordinal. A table witness follows the prose siblings' content-child
    order around the cells.
    """

    revision_id: str
    section_eid: str
    section_occurrence_id: str
    placement_parent_occurrence_id: str | None
    family_id: str
    content_text: str
    contribution: OriginalSectionContribution | None
    content_root: str
    section_value: IRNode | None = None
    number_text: str | None = None
    heading_text: str | None = None
    source_order: int | None = None

    def __post_init__(self) -> None:
        witness = _reading_witness(self.contribution)
        if self.contribution is not None and self.section_value is not None:
            raise ValueError("a plain section is not also an inline, list, or table")
        if self.contribution is not None and self.family_id != self.contribution.family_id:
            raise ValueError("original section family does not join its contribution")
        if witness is not None and witness != self.content_text:
            raise ValueError("original section text does not join its contribution")
        if self.section_value is not None:
            plain_witness = _plain_reading_witness(self.section_value)
            if plain_witness != self.content_text:
                raise ValueError("original section text does not join its plain value")
            number_text, heading_text = _frame_texts(self.section_value)
            if self.number_text != number_text or self.heading_text != heading_text:
                raise ValueError("original section frame does not join its plain value")
        if self.section_value is not None or self.contribution is not None:
            if type(self.number_text) is not str or not self.number_text:
                raise ValueError("original section frame has no number")
            if type(self.heading_text) is not str or not self.heading_text:
                raise ValueError("original section frame has no heading")
            if type(self.source_order) is not int or self.source_order < 0:
                raise ValueError("original section has no source order")


FI_CHECKED_BASE_ORIGIN_FINNISH_EXPRESSION_V1 = "fi.checked_base_origin.finnish_expression_as_published.v1"


@dataclass(frozen=True, slots=True)
class SourceElementIdentifier:
    """One body element identifier of the checked source and the parse kind of its node."""

    kind: IRNodeKind
    eid: str


_CHECKED_BASE_ORIGIN_DOMAIN = "lawvm.fi.checked_base_origin.v1"


@dataclass(frozen=True, slots=True)
class CheckedFinlandBaseOrigin:
    """Checked full-work base origin of one declared Finnish-expression product.

    Minted only by ``consume_full_scope_whole_work_original`` after the
    source-scope checker recomputed the scope from the original operands,
    every scope blocker cleared, and this receiver's own population checks
    passed. The legal-state value is ``title`` + ``sections`` (the body) +
    ``operative_attachments``, proved absent over the selected expression.
    Documentary compartments and presentational attributes stay on the
    source account as evidence. ``programme`` is the cited genesis programme
    and ``source_owned_closure`` its source-owned temporal claims; neither is
    a planned genesis wave or an effective legal state. The product is the
    Finnish expression as published, never multilingual or rectified.
    A consumer receives an origin only through ``check_finland_base_origin``,
    and the cut owner's base slot only through ``checked_base_legal_state``.
    """

    profile_id: str
    work_id: str
    product: "SourceRegimeProductKind"
    source_regime: "QualifiedFinnishOriginalRegime"
    legal_state_profile_premise: str
    title: str
    sections: tuple["ConsumedOriginalSection | ConstructedOriginalSection", ...]
    # Per section, every source element identifier the scope disposed as legal
    # contribution, in document order, with the parse kind that carries it.
    section_identifiers: tuple[tuple["SourceElementIdentifier", ...], ...]
    operative_attachments: tuple[()]
    programme: "FragmentProgrammeCheckedReference"
    source_owned_closure: "SourceOwnedProgrammeClosure"
    # Each present preface/preamble/conclusions compartment, bound to the
    # frozen syntax: evidence outside the value.
    documentary_compartments: tuple["DocumentaryCompartmentEvidence", ...]
    origin_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.profile_id != FI_CHECKED_BASE_ORIGIN_FINNISH_EXPRESSION_V1:
            raise ValueError("checked base origin profile")
        if self.operative_attachments != ():
            raise ValueError("checked base origin carries no unconstructed attachment")
        if type(self.title) is not str or not self.title or not self.sections:
            raise ValueError("checked base origin requires its title and body")
        if len(self.section_identifiers) != len(self.sections):
            raise ValueError("checked base origin carries one identifier sequence per section")
        object.__setattr__(self, "origin_root", leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "profile_id": self.profile_id,
            "work_id": self.work_id,
            "product": self.product.value,
            "revision_id": self.source_regime.revision_id,
            "fin_main_xml_digest": self.source_regime.fin_main_xml_digest,
            "correction_collection_digest": self.source_regime.correction_collection_digest,
            "legal_state_profile_premise": self.legal_state_profile_premise,
            "title": self.title,
            "sections": [
                [section.section_eid, section.section_occurrence_id, section.source_order, section.content_root]
                for section in self.sections
            ],
            "section_identifiers": [
                [[item.kind.value, item.eid] for item in identifiers] for identifiers in self.section_identifiers
            ],
            "operative_attachments": [],
            "programme_reference_root": self.programme.reference_root,
            "source_owned_closure_root": self.source_owned_closure.owner_account_root,
            "documentary_compartments": [
                [item.kind.value, item.source_root] for item in self.documentary_compartments
            ],
        }))


@dataclass(frozen=True, slots=True)
class WholeWorkOriginalConsumption:
    """Programme receipt of one original.

    ``source_owned_closure`` is present only when the one composition already
    admitted a fixed date. That date is not an effective state. The
    sentence-3 supersession observation is the record already on that
    composition. It is not a date, commencement, or effective state. None
    is a missing observation, not a proved vacancy.
    """

    consumption_status: WholeWorkOriginalConsumptionStatus
    work_id: str
    full_work_claim: EnactmentGenesisFullWorkClaim
    sections: tuple[ConsumedOriginalSection | ConstructedOriginalSection, ...]
    withhold_reason: WholeWorkOriginalWithholdReason | None
    checked_programme: FragmentProgrammeCheckedReference | None = None
    # Admitted source-owned dates from the one composition. Not an effective
    # state. Absent when that closure has no admitted date.
    source_owned_closure: "SourceOwnedProgrammeClosure | None" = None
    # Composition observation. Not hashed and not removal of a residual.
    sentence3_supersession_observation: "SpanSupersessionRecord | None" = None
    # Exact-source component admission echoed from the checked scope result.
    # Present only when the scope computation admitted it and this receiver
    # freshly agreed; it never promotes a narrow component into the
    # full-work claim, which still withholds on its own blockers.
    qualified_source_regime: "QualifiedFinnishOriginalRegime | None" = None
    # Set only by the full-scope receiver for a declared, qualified product.
    full_work_checked_origin: CheckedFinlandBaseOrigin | None = None

    def __post_init__(self) -> None:
        origin = self.full_work_checked_origin
        if origin is not None and (
            type(origin) is not CheckedFinlandBaseOrigin
            or self.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
            or origin.work_id != self.work_id
            or origin.sections != self.sections
            or origin.programme != self.checked_programme
            or origin.source_regime != self.qualified_source_regime
        ):
            raise ValueError("full_work_checked_origin does not join this receipt")
        if self.source_owned_closure is not None:
            from lawvm.finland.enactment_genesis.body_fragment_composition import (
                SourceOwnedProgrammeClosure,
            )

            closure = self.source_owned_closure
            if type(closure) is not SourceOwnedProgrammeClosure or not closure.fixed_dates:
                raise ValueError("owned original carries no admitted source-owned date")
        if self.sentence3_supersession_observation is not None:
            from lawvm.finland.enactment_genesis.fragment_programme_claims import (
                SpanSupersessionRecord,
            )

            if type(self.sentence3_supersession_observation) is not SpanSupersessionRecord:
                raise TypeError("sentence-3 supersession observation has the wrong species")
        if self.qualified_source_regime is not None:
            from lawvm.finland.enactment_genesis.original_source_scope import (
                QualifiedFinnishOriginalRegime,
            )

            if type(self.qualified_source_regime) is not QualifiedFinnishOriginalRegime:
                raise TypeError("qualified source regime has the wrong species")
        if self.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED:
            if self.withhold_reason is not None or not self.sections:
                raise ValueError("a consumed original has sections and no withhold reason")
        elif self.sections or self.withhold_reason is None:
            raise ValueError("a withheld original has a reason and no sections")
        if self.checked_programme is None:
            return
        from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
            FragmentProgrammeCheckedReference,
            FragmentProgrammeCitationOutcome,
        )

        programme = self.checked_programme
        if (
            type(programme) is not FragmentProgrammeCheckedReference
            or self.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
            or programme.outcome is not FragmentProgrammeCitationOutcome.CITED
            or programme.full_work_checked_origin is not None
            or programme.authorizes_mutation
            or programme.work_id != self.work_id
        ):
            raise ValueError("checked programme is not an independently cited receipt")


# An attach in progress does not attach again. Completeness re-enters composition.
# Depth is per context so one request does not suppress another.
_checked_programme_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "fi_checked_programme_depth",
    default=0,
)


def _checked_programme_can_attach(
    received: WholeWorkOriginalConsumption,
    fpcp: FragmentProgrammeClaimComputation | None,
) -> bool:
    """True when this receipt would keep an already-built citation.

    The same guards as the receipt. A miss does not build another composition.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    )

    if fpcp is None or fpcp.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST:
        return False
    # Source-construction re-enters composition. That nested receipt does not cite.
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _source_owned_close_depth,
    )

    if _source_owned_close_depth.get():
        return False
    if (
        _checked_programme_depth.get()
        or received.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
    ):
        return False
    return True


def attach_independently_checked_programme(
    request: FinlandEnactmentGenesisRequest,
    received: WholeWorkOriginalConsumption,
    reference: FragmentProgrammeCheckedReference,
    genesis: FinlandEnactmentGenesisComputation,
    composition: FinlandBaseBodyFragmentComputation,
    *,
    checked_account_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Keep a cited programme only when the checker derives a join.

    The checker reads ``composition``. A matching hash, or a subject built
    beside that composition, is not acceptance. A withheld citation, a
    minted origin, or a re-entered call leaves the receipt without a
    programme. This does not set an effective date and does not compute
    another composition.
    """
    if (
        _checked_programme_depth.get()
        or received.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
    ):
        return received
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCitationOutcome,
        check_fragment_programme_checked_reference,
    )

    token = _checked_programme_depth.set(_checked_programme_depth.get() + 1)
    try:
        if (
            reference.outcome is not FragmentProgrammeCitationOutcome.CITED
            or reference.full_work_checked_origin is not None
            or reference.authorizes_mutation
            or reference.work_id != received.work_id
            or check_fragment_programme_checked_reference(
                request, reference, genesis, composition,
                checked_account_profile_id=checked_account_profile_id,
            )
        ):
            return received
        return replace(received, checked_programme=reference)
    finally:
        _checked_programme_depth.reset(token)


def whole_work_receipt_for_composition(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    fpcp: FragmentProgrammeClaimComputation | None,
    reference: FragmentProgrammeCheckedReference | None = None,
    readiness_composition: FinlandBaseBodyFragmentComputation | None = None,
    *,
    checked_account_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Receipt for this composition. The readiness profile does not cite itself.

    A reference without the readiness composition is not attached. The
    checker derives the subject from that composition. The hash on the
    reference is not that subject.
    """
    received = consume_whole_work_original(
        genesis,
        content_profile_id=None if checked_account_profile_id is None else FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3,
    )
    if (
        reference is None
        or readiness_composition is None
        or not _checked_programme_can_attach(received, fpcp)
    ):
        return received
    return attach_independently_checked_programme(
        request, received, reference, genesis, readiness_composition,
        checked_account_profile_id=checked_account_profile_id,
    )


def _revisions_admitted_for_original_content(
    computation: FinlandEnactmentGenesisComputation,
) -> frozenset[str]:
    """Revisions elaboration already emitted as original legal content.

    The role, compartment, terminal, and occurrence id are the row genesis
    stored. This does not reclassify a source role.
    """

    admitted: set[str] = set()
    for row in computation.elaboration.account.source_occurrence_rows:
        compartment = _ORIGINAL_CONTENT_ROLE_COMPARTMENT.get(row.role)
        if (
            compartment is None
            or row.compartment is not compartment
            or row.terminal is not SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
            or row.revision_id is None
            or not row.occurrence_id
        ):
            continue
        admitted.add(row.revision_id)
    return frozenset(admitted)


def consume_whole_work_original(
    computation: FinlandEnactmentGenesisComputation,
    *,
    content_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Receive the original the genesis programme names.

    The observation claim is copied and left unchanged. A produced
    observation with a missing section contribution is withheld here.
    Evidence-only revisions remain accounted and are not admitted.
    """

    from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
    request = computation.request
    claim = computation.account.full_work_claim
    if computation.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED)
    if check_finland_enactment_genesis(request, computation):
        return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.CHECK_REFUSED)
    return _consume_original_from_qualified_genesis(computation, content_profile_id=content_profile_id)


def _original_content_profile(
    request: FinlandEnactmentGenesisRequest,
    content_profile_id: str | None,
) -> str:
    from lawvm.finland.enactment_genesis.body_fragment_composition import _source4_family_requested

    if content_profile_id not in (
        None, FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3, FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1
    ):
        raise ValueError("unsupported original-section content profile")
    if content_profile_id is not None:
        return content_profile_id
    return (
        FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1 if _source4_family_requested(request)
        else FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3
    )


@dataclass(frozen=True, slots=True)
class _OriginalSectionInput:
    """Source-owned population member, local to one immutable evaluation."""

    revision_id: str
    occurrence: FinlandSourceStructuralOccurrence
    placement_parent_occurrence_id: str | None
    source_order: int
    plain: PlainSectionContentContribution | None
    rich: RichSectionSource | None


@dataclass(frozen=True, slots=True)
class _OriginalBodyInputs:
    """Local source/value custody for one immutable construction boundary.

    This scratch is never carried on a receipt or accepted by a public
    receiver. It preserves the actual locally checked IR for construction
    profile and commitment use, rather than deriving it again after its
    mapping check. Its structural commitments are derived with those exact
    values, not independently supplied or rehashed by each subsequent cut.
    The original receipt remains the sole retained value.
    """

    original: WholeWorkOriginalConsumption
    sources: tuple[_OriginalSectionInput, ...]
    values: tuple[IRNode, ...]
    structural_roots: tuple[str, ...] = ()


def _modern_original_source_inputs(
    computation: FinlandEnactmentGenesisComputation,
) -> tuple[tuple[_OriginalSectionInput, ...], WholeWorkOriginalWithholdReason | None]:
    """Declare original BODY sections before any contribution-family filter."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import _source4_family_requested

    request = computation.request
    if not _source4_family_requested(request):
        return (), WholeWorkOriginalWithholdReason.CONTRIBUTION_PROFILE_UNAVAILABLE
    plain = computation.elaboration.account.plain_section_content
    plain_by_occurrence = {(row.revision_id, row.source_section_occurrence_id): row for row in plain.contributions}
    blocked = {
        (row.revision_id, row.occurrence_id) for row in plain.dispositions
        if row.disposition_kind is PlainSectionContentDispositionKind.DUPLICATE_IDENTIFIER_BLOCKED
    }
    original_revisions = _revisions_admitted_for_original_content(computation)
    bindings = {binding.revision_id: binding for binding in request.revision_syntax_bindings}
    later_digests = set(request.base_source_set.request.later_amendment_digests)
    ordered: list[tuple[tuple[int, int], _OriginalSectionInput]] = []
    seen: set[tuple[str, str]] = set()
    seen_eids: set[str] = set()
    seen_orders: set[tuple[int, int]] = set()
    for attempt_order, attempt in enumerate(request.exact_source_topology.account.attempts):
        if attempt.revision_id not in original_revisions:
            continue
        binding = bindings.get(attempt.revision_id)
        if binding is not None and binding.owned_bytes_digest in later_digests:
            continue
        by_id = {row.occurrence_id: row for row in attempt.occurrences}
        units = None if binding is None or binding.syntax is None else index_syntax_units(binding.syntax)
        # This population comes from the source, not plain dispositions or
        # the candidate's surviving rows. All scoped sections must contribute.
        for occurrence in attempt.occurrences:
            if occurrence.local_name != SECTION_LOCAL_NAME or occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES:
                continue
            if occurrence.region is not SourceRegionKind.BODY or occurrence.channel is not SourcePopulationChannel.IN_POPULATION:
                continue
            key = (attempt.revision_id, occurrence.occurrence_id)
            if key in seen or key in blocked or occurrence.source_eid in seen_eids:
                return (), WholeWorkOriginalWithholdReason.DUPLICATE_SECTION
            placement = _legal_placement(
                computation.elaboration.account.interpretation_observation,
                revision_id=attempt.revision_id, section_occurrence_id=occurrence.occurrence_id, by_id=by_id,
            )
            if placement is None:
                return (), WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED
            order = (attempt_order, placement[1])
            if order in seen_orders:
                return (), WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED
            plain_row = plain_by_occurrence.get(key)
            rich = None
            if plain_row is None:
                if units is None:
                    return (), WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
                rich = read_rich_section_source(section=occurrence, by_id=by_id, units=units)
                if rich is None:
                    return (), WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
            seen.add(key)
            if occurrence.source_eid is not None:
                seen_eids.add(occurrence.source_eid)
            seen_orders.add(order)
            ordered.append((order, _OriginalSectionInput(
                attempt.revision_id, occurrence, placement[0], placement[1], plain_row, rich
            )))
    if not ordered:
        return (), WholeWorkOriginalWithholdReason.NO_ORIGINAL_SECTIONS
    return tuple(row for _order, row in sorted(ordered, key=lambda item: item[0])), None


def _plain_original_section(source: _OriginalSectionInput) -> ConsumedOriginalSection:
    plain = source.plain
    if plain is None:
        raise ValueError("plain contribution required")
    number_text, heading_text = _frame_texts(plain.section_value)
    return _section(
        revision_id=source.revision_id, section_eid=plain.source_section_eid,
        section_occurrence_id=source.occurrence.occurrence_id,
        parent_occurrence_id=source.placement_parent_occurrence_id, source_order=source.source_order,
        family_id=plain.profile_id, content_text=_plain_reading_witness(plain.section_value),
        number_text=number_text, heading_text=heading_text, section_value=plain.section_value,
        plain_value_root=plain.content_value_root,
    )


def _construct_modern_original(
    computation: FinlandEnactmentGenesisComputation,
) -> WholeWorkOriginalConsumption:
    return _construct_modern_original_inputs(computation).original


def _construct_modern_original_inputs(
    computation: FinlandEnactmentGenesisComputation,
) -> _OriginalBodyInputs:
    sources, reason = _modern_original_source_inputs(computation)
    if reason is not None:
        return _OriginalBodyInputs(
            _withheld(computation.request.work_id, computation.account.full_work_claim, reason), (), (),
        )
    sections: list[ConsumedOriginalSection | ConstructedOriginalSection] = []
    values: list[IRNode] = []
    structural_roots: list[str] = []
    for source in sources:
        if source.plain is not None:
            sections.append(_plain_original_section(source))
            values.append(source.plain.section_value)
            structural_roots.append(structural_subtree_hash(source.plain.section_value))
            continue
        rich = source.rich
        if rich is None:
            raise ValueError("declared section has neither a plain nor rich source")
        proposed = construct_original_section(
            rich, revision_id=source.revision_id,
            parent_occurrence_id=source.placement_parent_occurrence_id, source_order=source.source_order,
            source_subject_root=computation.request.request_root,
        )
        received = _receive_constructed_original_value(
            rich, proposed, revision_id=source.revision_id, section_occurrence_id=source.occurrence.occurrence_id,
            parent_occurrence_id=source.placement_parent_occurrence_id, source_order=source.source_order,
            source_subject_root=computation.request.request_root,
        )
        if received is None:
            return _OriginalBodyInputs(
                _withheld(computation.request.work_id, computation.account.full_work_claim, WholeWorkOriginalWithholdReason.CHECK_REFUSED),
                (), (),
            )
        sections.append(proposed)
        value, core = received
        values.append(value)
        structural_roots.append(core)
    original = WholeWorkOriginalConsumption(
        consumption_status=WholeWorkOriginalConsumptionStatus.CONSUMED,
        work_id=computation.request.work_id, full_work_claim=computation.account.full_work_claim,
        sections=tuple(sections), withhold_reason=None,
    )
    return _OriginalBodyInputs(original, sources, tuple(values), tuple(structural_roots))


def _receive_original_body_inputs(
    computation: FinlandEnactmentGenesisComputation,
    candidate: WholeWorkOriginalConsumption,
) -> _OriginalBodyInputs | None:
    """Receive the actual original and retain its checked local IR once.

    The enclosing public boundary checks genesis; this step independently
    declares all original source inputs and directly receives the supplied
    section applications. Neither a caller's status nor its population
    chooses the denominator. No supplied rich IR graph enters this check.
    A carried citation is deliberately outside this ancestor proposition;
    the composition/citation receiver independently checks it afterwards.
    """
    if not _original_receipt_header_species_holds(candidate):
        return None
    if candidate.work_id != computation.request.work_id or candidate.full_work_claim is not computation.account.full_work_claim:
        return None
    sources, reason = _modern_original_source_inputs(computation)
    if reason is not None:
        if candidate.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD and candidate.withhold_reason is reason and not candidate.sections:
            return _OriginalBodyInputs(candidate, (), ())
        return None
    if candidate.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED or candidate.withhold_reason is not None or len(candidate.sections) != len(sources):
        return None
    values: list[IRNode] = []
    structural_roots: list[str] = []
    for source, section in zip(sources, candidate.sections, strict=True):
        if source.plain is not None:
            if type(section) is not ConsumedOriginalSection or not _plain_received_section_holds(section, source):
                return None
            values.append(source.plain.section_value)
            structural_roots.append(structural_subtree_hash(source.plain.section_value))
            continue
        if type(section) is not ConstructedOriginalSection or source.rich is None:
            return None
        received = _receive_constructed_original_value(
            source.rich, section, revision_id=source.revision_id,
            section_occurrence_id=source.occurrence.occurrence_id,
            parent_occurrence_id=source.placement_parent_occurrence_id,
            source_order=source.source_order, source_subject_root=computation.request.request_root,
        )
        if received is None:
            return None
        value, core = received
        values.append(value)
        structural_roots.append(core)
    return _OriginalBodyInputs(candidate, sources, tuple(values), tuple(structural_roots))


def _plain_received_section_holds(candidate: ConsumedOriginalSection, source: _OriginalSectionInput) -> bool:
    """Consume the exact plain value freshly admitted in this invocation.

    This binds computational custody, not legal provision identity. The
    explicit historical source-v3 route retains semantic equality checking.
    """
    if type(candidate) is not ConsumedOriginalSection:
        return False
    try:
        if candidate.contribution is not None or not all(type(value) is str for value in (
            candidate.revision_id, candidate.section_eid, candidate.section_occurrence_id,
            candidate.family_id, candidate.content_text, candidate.content_root,
            candidate.number_text, candidate.heading_text,
        )) or type(candidate.source_order) is not int:
            return False
        if candidate.placement_parent_occurrence_id is not None and type(candidate.placement_parent_occurrence_id) is not str:
            return False
        value = candidate.section_value
    except AttributeError:
        return False
    if source.plain is None or value is not source.plain.section_value:
        return False
    expected = _plain_original_section(source)
    # Metadata/root must still match. The value reference above is already
    # owned by the fresh ancestor check; do not re-walk a caller IR graph.
    return candidate == expected


def _original_receipt_header_species_holds(candidate: WholeWorkOriginalConsumption) -> bool:
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import FragmentProgrammeCheckedReference

    if type(candidate) is not WholeWorkOriginalConsumption:
        return False
    try:
        return (
            type(candidate.work_id) is str
            and type(candidate.full_work_claim) is EnactmentGenesisFullWorkClaim
            and type(candidate.consumption_status) is WholeWorkOriginalConsumptionStatus
            and type(candidate.sections) is tuple
            and (candidate.withhold_reason is None or type(candidate.withhold_reason) is WholeWorkOriginalWithholdReason)
            and candidate.source_owned_closure is None
            and candidate.sentence3_supersession_observation is None
            and candidate.qualified_source_regime is None
            and (candidate.checked_programme is None or type(candidate.checked_programme) is FragmentProgrammeCheckedReference)
        )
    except AttributeError:
        return False


def _withheld_original_receipt_holds(
    computation: FinlandEnactmentGenesisComputation,
    candidate: WholeWorkOriginalConsumption,
    *,
    reason: WholeWorkOriginalWithholdReason,
) -> bool:
    """Pure original rejection law after an independently observed failure."""
    return (
        _original_receipt_header_species_holds(candidate)
        and candidate.work_id == computation.request.work_id
        and candidate.full_work_claim is computation.account.full_work_claim
        and candidate.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
        and candidate.withhold_reason is reason
        and not candidate.sections
        and candidate.checked_programme is None
    )


def _modern_original_receipt_holds(
    computation: FinlandEnactmentGenesisComputation,
    candidate: WholeWorkOriginalConsumption,
    *,
    expected_programme: FragmentProgrammeCheckedReference | None = None,
) -> bool:
    """Direct receiving relation inside the freshly checked genesis boundary."""
    if not _original_receipt_header_species_holds(candidate):
        return False
    if (
        candidate.work_id != computation.request.work_id
        or candidate.full_work_claim is not computation.account.full_work_claim
    ):
        return False
    if expected_programme is None:
        if candidate.checked_programme is not None:
            return False
    elif type(candidate.checked_programme) is not type(expected_programme) or candidate.checked_programme != expected_programme:
        return False
    sources, reason = _modern_original_source_inputs(computation)
    if reason is not None:
        return candidate.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD and candidate.withhold_reason is reason and not candidate.sections
    if candidate.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED or candidate.withhold_reason is not None or len(candidate.sections) != len(sources):
        return False
    for source, section in zip(sources, candidate.sections, strict=True):
        if source.plain is not None:
            if type(section) is not ConsumedOriginalSection or not _plain_received_section_holds(section, source):
                return False
        elif type(section) is not ConstructedOriginalSection or source.rich is None or not check_constructed_original_section(
            source.rich, section, revision_id=source.revision_id,
            section_occurrence_id=source.occurrence.occurrence_id,
            parent_occurrence_id=source.placement_parent_occurrence_id,
            source_order=source.source_order, source_subject_root=computation.request.request_root,
        ):
            return False
    return True


def _consume_original_from_qualified_genesis(
    computation: FinlandEnactmentGenesisComputation,
    *,
    content_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Construct inside the exact immutable boundary that checked genesis."""
    from lawvm.finland.original_enactment_source_completeness.content_families import project_unsupported_section

    request = computation.request
    claim = computation.account.full_work_claim
    modern = _original_content_profile(request, content_profile_id) == FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1
    if modern:
        return _construct_modern_original(computation)

    plain = computation.elaboration.account.plain_section_content
    unsupported = {
        (row.revision_id, row.occurrence_id)
        for row in plain.dispositions
        if row.disposition_kind is PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
    }
    duplicate_blocked = {
        (row.revision_id, row.occurrence_id)
        for row in plain.dispositions
        if row.disposition_kind
        is PlainSectionContentDispositionKind.DUPLICATE_IDENTIFIER_BLOCKED
    }
    plain_by_occurrence = {
        (row.revision_id, row.source_section_occurrence_id): row
        for row in plain.contributions
    }
    later_digests = set(request.base_source_set.request.later_amendment_digests)
    original_revisions = _revisions_admitted_for_original_content(computation)
    bindings = {binding.revision_id: binding for binding in request.revision_syntax_bindings}
    facet = computation.elaboration.account.interpretation_observation
    collected: list[tuple[tuple[int, int], ConsumedOriginalSection | ConstructedOriginalSection]] = []
    seen: set[tuple[str, str]] = set()
    admitted_eids: set[str] = set()
    used_orders: set[tuple[int, int]] = set()

    # Topology attempt order is selected-revision order. It is not an eId sort.
    for attempt_index, attempt in enumerate(request.exact_source_topology.account.attempts):
        if attempt.revision_id not in original_revisions:
            continue
        binding = bindings.get(attempt.revision_id)
        if binding is not None and binding.owned_bytes_digest in later_digests:
            continue
        by_id = {row.occurrence_id: row for row in attempt.occurrences}
        units = None if binding is None or binding.syntax is None else index_syntax_units(binding.syntax)
        for occurrence in attempt.occurrences:
            if occurrence.local_name != SECTION_LOCAL_NAME:
                continue
            if occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES:
                continue
            key = (attempt.revision_id, occurrence.occurrence_id)
            if key in seen or key in duplicate_blocked:
                return _withheld(
                    request.work_id,
                    claim,
                    WholeWorkOriginalWithholdReason.DUPLICATE_SECTION,
                )
            placement = _legal_placement(
                facet,
                revision_id=attempt.revision_id,
                section_occurrence_id=occurrence.occurrence_id,
                by_id=by_id,
            )
            plain_row = plain_by_occurrence.get(key)
            if plain_row is not None:
                if placement is None:
                    return _withheld(
                        request.work_id,
                        claim,
                        WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED,
                    )
                number_text, heading_text = _frame_texts(plain_row.section_value)
                text = _plain_reading_witness(plain_row.section_value)
                section = _section(
                    revision_id=attempt.revision_id,
                    section_eid=plain_row.source_section_eid,
                    section_occurrence_id=occurrence.occurrence_id,
                    parent_occurrence_id=placement[0],
                    source_order=placement[1],
                    family_id=plain_row.profile_id,
                    content_text=text,
                    number_text=number_text,
                    heading_text=heading_text,
                    section_value=plain_row.section_value,
                )
            elif key in unsupported:
                if (
                    binding is None
                    or binding.syntax is None
                    or units is None
                    or occurrence.source_eid is None
                ):
                    return _withheld(
                        request.work_id,
                        claim,
                        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION,
                    )
                section_unit = units.get(occurrence.syntax_unit_id)
                if placement is None or section_unit is None:
                    return _withheld(
                        request.work_id,
                        claim,
                        WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED,
                    )
                projection = project_unsupported_section(
                    section_eid=occurrence.source_eid, section=occurrence,
                    by_id=by_id, units=units, blocked=False,
                )
                projected = _projected_section(
                    revision_id=attempt.revision_id,
                    section_eid=occurrence.source_eid,
                    section_occurrence_id=occurrence.occurrence_id,
                    parent_occurrence_id=placement[0],
                    source_order=placement[1], projection=projection,
                    section_occ=occurrence, section_unit=section_unit,
                    by_id=by_id, units=units,
                )
                if projected is None:
                    return _withheld(
                        request.work_id,
                        claim,
                        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION,
                    )
                section = projected
            else:
                continue
            if section.source_order is None:
                return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED)
            order_key = (attempt_index, section.source_order)
            if order_key in used_orders:
                return _withheld(
                    request.work_id,
                    claim,
                    WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED,
                )
            if not section.content_text:
                return _withheld(
                    request.work_id,
                    claim,
                    WholeWorkOriginalWithholdReason.EMPTY_CONTENT,
                )
            if section.section_eid in admitted_eids:
                return _withheld(
                    request.work_id,
                    claim,
                    WholeWorkOriginalWithholdReason.DUPLICATE_SECTION,
                )
            seen.add(key)
            admitted_eids.add(section.section_eid)
            used_orders.add(order_key)
            collected.append((order_key, section))

    if not collected:
        return _withheld(
            request.work_id,
            claim,
            WholeWorkOriginalWithholdReason.NO_ORIGINAL_SECTIONS,
        )
    ordered = tuple(section for _order, section in sorted(collected, key=lambda item: item[0]))
    return WholeWorkOriginalConsumption(
        consumption_status=WholeWorkOriginalConsumptionStatus.CONSUMED,
        work_id=request.work_id,
        full_work_claim=claim,
        sections=ordered,
        withhold_reason=None,
    )


def _withheld(
    work_id: str,
    claim: EnactmentGenesisFullWorkClaim,
    reason: WholeWorkOriginalWithholdReason,
) -> WholeWorkOriginalConsumption:
    return WholeWorkOriginalConsumption(
        consumption_status=WholeWorkOriginalConsumptionStatus.WITHHELD,
        work_id=work_id,
        full_work_claim=claim,
        sections=(),
        withhold_reason=reason,
    )


def _operative_table_reading_witness(
    table: OperativeTableContribution,
) -> str | None:
    """Join one checked table in content-child order.

    Each prose sibling stores its index among the content children. The
    one omitted index is the table, so cells stay between earlier and
    later prose. Cell text is copied, including an internal nonbreaking
    space. An order that does not place exactly one table is not a witness.
    """

    by_order: dict[int, str] = {}
    for sibling in table.prose_siblings:
        if sibling.order in by_order:
            return None
        by_order[sibling.order] = sibling.raw_text
    slot_count = len(table.prose_siblings) + 1
    if any(order not in range(slot_count) for order in by_order):
        return None
    table_slots = [index for index in range(slot_count) if index not in by_order]
    if len(table_slots) != 1:
        return None
    parts: list[str] = []
    for index in range(slot_count):
        if index == table_slots[0]:
            parts.extend(cell.raw_text for cell in table.cells if cell.raw_text)
        else:
            text = by_order[index]
            if text:
                parts.append(text)
    return "\n".join(parts)


def _reading_witness(
    contribution: OriginalSectionContribution | None,
) -> str | None:
    if contribution is None:
        return None
    if type(contribution) is InlinePreservedParagraphContribution:
        return "".join(span.text for span in contribution.spans)
    if type(contribution) is ExclusionListContribution:
        return "\n".join(
            [contribution.intro_text, *(item.item_text for item in contribution.items)]
        )
    if type(contribution) is OperativeTableContribution:
        witness = _operative_table_reading_witness(contribution)
        if witness is None:
            raise ValueError("operative table prose order does not place one table")
        return witness
    raise TypeError("original section contribution is outside the closed families")


def _contribution_wire(contribution: OriginalSectionContribution | None) -> object:
    if contribution is None:
        return None
    if type(contribution) is InlinePreservedParagraphContribution:
        return {
            "kind": "inline",
            "paragraph_occurrence_id": contribution.paragraph_occurrence_id,
            "spans": [
                [
                    span.role.value,
                    span.order,
                    span.text,
                    span.inline_occurrence_id,
                ]
                for span in contribution.spans
            ],
        }
    if type(contribution) is ExclusionListContribution:
        return {
            "kind": "exclusion",
            "intro_occurrence_id": contribution.intro_occurrence_id,
            "intro_text": contribution.intro_text,
            "items": [
                [item.order, item.paragraph_eid, item.label_text, item.item_text]
                for item in contribution.items
            ],
        }
    if type(contribution) is OperativeTableContribution:
        return {
            "kind": "table",
            "table_occurrence_id": contribution.table_occurrence_id,
            "prose": [
                [sibling.order, sibling.raw_text]
                for sibling in contribution.prose_siblings
            ],
            "cells": [
                [cell.row_index, cell.col_index, cell.local_name, cell.raw_text]
                for cell in contribution.cells
            ],
        }
    raise TypeError("original section contribution is outside the closed families")


_SECTION_CONTENT_DOMAIN = "fi.whole_work_original.section_content.v3"


def _section(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    source_order: int,
    family_id: str,
    content_text: str,
    number_text: str,
    heading_text: str,
    contribution: OriginalSectionContribution | None = None,
    section_value: IRNode | None = None,
    plain_value_root: str | None = None,
) -> ConsumedOriginalSection:
    plain_root = plain_value_root
    if section_value is not None and plain_root is None:
        plain_root = plain_section_ir_value_root(section_value)
    return ConsumedOriginalSection(
        revision_id=revision_id,
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        placement_parent_occurrence_id=parent_occurrence_id,
        family_id=family_id,
        content_text=content_text,
        contribution=contribution,
        content_root=leaf_hash(
            _SECTION_CONTENT_DOMAIN,
            {
                "revision_id": revision_id,
                "section_eid": section_eid,
                "section_occurrence_id": section_occurrence_id,
                "placement_parent_occurrence_id": parent_occurrence_id,
                "source_order": source_order,
                "family_id": family_id,
                "number_text": number_text,
                "heading_text": heading_text,
                "plain_section_root": plain_root,
                "content_text": content_text,
                "contribution": _contribution_wire(contribution),
            },
        ),
        section_value=section_value,
        number_text=number_text,
        heading_text=heading_text,
        source_order=source_order,
    )


def _projected_section(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    source_order: int,
    projection,
    section_occ,
    section_unit,
    by_id,
    units,
) -> ConsumedOriginalSection | None:
    from lawvm.finland.enactment_genesis.interpretation import (
        qualify_direct_section_frame,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ProjectedSectionTerminal,
        exclusion_contribution_is_checked,
        inline_contribution_is_checked,
        table_contribution_is_checked,
    )

    frame = qualify_direct_section_frame(
        section_occ=section_occ,
        section_unit=section_unit,
        by_id=by_id,
        units=units,
    )
    if frame is None or frame.source_eid != section_eid:
        return None
    inline = projection.inline
    if (
        projection.terminal is ProjectedSectionTerminal.INLINE
        and inline is not None
        and inline_contribution_is_checked(inline)
    ):
        return _section(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=section_occurrence_id,
            parent_occurrence_id=parent_occurrence_id,
            source_order=source_order,
            family_id=inline.family_id,
            content_text="".join(span.text for span in inline.spans),
            number_text=frame.number_text,
            heading_text=frame.heading_text,
            contribution=inline,
        )
    exclusion = projection.exclusion
    if (
        projection.terminal is ProjectedSectionTerminal.EXCLUSION
        and exclusion is not None
        and exclusion_contribution_is_checked(exclusion)
    ):
        parts = [exclusion.intro_text]
        parts.extend(item.item_text for item in exclusion.items)
        return _section(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=section_occurrence_id,
            parent_occurrence_id=parent_occurrence_id,
            source_order=source_order,
            family_id=exclusion.family_id,
            content_text="\n".join(parts),
            number_text=frame.number_text,
            heading_text=frame.heading_text,
            contribution=exclusion,
        )
    table = projection.table
    if (
        projection.terminal is ProjectedSectionTerminal.TABLE
        and table is not None
        and table_contribution_is_checked(table)
    ):
        content_text = _operative_table_reading_witness(table)
        if content_text is None:
            return None
        return _section(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=section_occurrence_id,
            parent_occurrence_id=parent_occurrence_id,
            source_order=source_order,
            family_id=table.family_id,
            content_text=content_text,
            number_text=frame.number_text,
            heading_text=frame.heading_text,
            contribution=table,
        )
    return None


def _legal_placement(
    facet: InterpretationObservationFacet,
    *,
    revision_id: str,
    section_occurrence_id: str,
    by_id,
) -> tuple[str, int] | None:
    """Legal parent and ordinal from one support edge.

    The edge parent is the transparent provisions carrier. That carrier is
    not a legal node, so the section's legal parent is the carrier's source
    parent. The ordinal is the edge's source order, not an eId sort.
    """

    edges = tuple(
        edge
        for edge in facet.support_edges
        if edge.revision_id == revision_id
        and edge.child_source_occurrence_id == section_occurrence_id
    )
    if len(edges) != 1:
        return None
    edge = edges[0]
    carriers = tuple(
        row
        for row in facet.transparent_carriers
        if row.candidate_id == edge.parent_candidate_id and row.revision_id == revision_id
    )
    if len(carriers) != 1:
        return None
    wrapper = by_id.get(carriers[0].source_occurrence_id)
    if wrapper is None or wrapper.parent_occurrence_id is None:
        return None
    if type(edge.ordinal) is not int or edge.ordinal < 0:
        return None
    return wrapper.parent_occurrence_id, edge.ordinal


def _frame_texts(section_value: IRNode) -> tuple[str, str]:
    """Number and heading leaves already stored on the plain section value."""

    if section_value.kind is not IRNodeKind.SECTION:
        raise ValueError("plain section value is not a section frame")
    numbers = tuple(child for child in section_value.children if child.kind is IRNodeKind.NUM)
    headings = tuple(
        child for child in section_value.children if child.kind is IRNodeKind.HEADING
    )
    if len(numbers) != 1 or len(headings) != 1:
        raise ValueError("plain section value has no single number and heading")
    if not numbers[0].text or not headings[0].text:
        raise ValueError("plain section value has an empty number or heading")
    return numbers[0].text, headings[0].text


def _plain_reading_witness(section_value: IRNode) -> str:
    """Reading projection of a typed plain section. Not the section meaning."""

    return " ".join(irnode_to_text(section_value).split())


_OWNED_ORIGINAL_TIP_PIN = "fi.whole_work_original.owned_bytes.v1"


def consume_full_scope_whole_work_original(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
) -> WholeWorkOriginalConsumption:
    """Full-source eligibility, and the checked origin for a declared product.

    Original capture/expected inputs are held separately from the proposed
    scope computation, which the scope checker recomputes. Any refusal or
    remaining scope blocker withholds here; no citation, empty issues or
    retained BODY9 reading can stand in for them. A declared and exactly
    qualified product whose scope has no blocker receives the composition's
    checked programme receipt with ``full_work_checked_origin`` set, but only
    when this receiver's own title, section-population and programme checks
    pass; otherwise it withholds with ``CHECKED_ORIGIN_UNQUALIFIED``. This
    entry changes no planner status and plans no genesis wave.
    """
    from lawvm.finland.enactment_genesis.original_source_scope import (
        check_original_source_scope,
    )

    issues = check_original_source_scope(request, composition, source_scope)
    if issues or source_scope.blockers:
        return _withheld_full_scope(
            request.original.work_id,
            WholeWorkOriginalWithholdReason.CHECK_REFUSED if issues
            else WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED,
            None if issues else source_scope.qualified_regime,
        )
    if request.claimed_product is None:
        return consume_whole_work_original(composition.observation_genesis)
    origin = _checked_finnish_base_origin(request, composition, source_scope)
    if origin is None:
        return _withheld_full_scope(
            request.original.work_id, WholeWorkOriginalWithholdReason.CHECKED_ORIGIN_UNQUALIFIED,
            source_scope.qualified_regime,
        )
    return replace(
        composition.whole_work_original,
        qualified_source_regime=origin.source_regime,
        full_work_checked_origin=origin,
    )


def check_finland_base_origin(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    origin: object,
) -> bool:
    """Receive a checked origin: recompute it from the original operands.

    The supplied value is compared with the origin this receiver derives;
    an equal hash or a self-consistent carrier is not that acceptance.
    """
    if type(origin) is not CheckedFinlandBaseOrigin:
        return False
    received = consume_full_scope_whole_work_original(request, composition, source_scope)
    return received.full_work_checked_origin is not None and received.full_work_checked_origin == origin


def _withheld_full_scope(
    work_id: str,
    reason: WholeWorkOriginalWithholdReason,
    regime: "QualifiedFinnishOriginalRegime | None",
) -> WholeWorkOriginalConsumption:
    return WholeWorkOriginalConsumption(
        consumption_status=WholeWorkOriginalConsumptionStatus.WITHHELD,
        work_id=work_id,
        full_work_claim=EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER,
        sections=(),
        withhold_reason=reason,
        qualified_source_regime=regime,
    )


def _checked_finnish_base_origin(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
) -> CheckedFinlandBaseOrigin | None:
    """The receiver's own origin checks over an already-checked clean scope.

    The exact-source regime must name the declared product, this work and
    one revision binding with its digest. The title is the one received
    work-title occurrence of that revision. The body is the composition's
    checked programme receipt, whose sections must be exactly the selected
    expression's AKN body sections, once each, in source order, all on that
    revision, with one programme member per section. Operative attachments
    are absent: the scope proved their absence over this expression and every
    attachment occurrence would otherwise have stayed unqualified.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCitationOutcome,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import WorkTitleEvidence
    from lawvm.finland.enactment_genesis.original_source_scope import (
        FI_LEGAL_STATE_PROFILE_PREMISE,
        OriginalSourceDispositionKind,
        documentary_compartment_evidence,
        selected_body_section_eids,
        selected_body_sections,
    )
    from lawvm.finland.original_enactment_source_completeness.package import PackageSyntaxUnitCoordinate

    original = request.original
    regime = source_scope.qualified_regime
    if (
        regime is None
        or regime.product is not request.claimed_product
        or regime.work_id != original.work_id
        or regime.source_horizon is not original.source_horizon
    ):
        return None
    bindings = tuple(
        binding for binding in original.revision_syntax_bindings
        if binding.revision_id == regime.revision_id
        and binding.owned_bytes_digest == regime.fin_main_xml_digest
        and binding.syntax is not None
    )
    if len(bindings) != 1 or len(original.revision_syntax_bindings) != 1:
        return None
    syntax = bindings[0].syntax
    assert syntax is not None
    titles = tuple(
        row.construction_ref for row in source_scope.source_dispositions
        if row.revision_id == regime.revision_id and row.channel == "element_text"
        and row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
        and type(row.construction_ref) is WorkTitleEvidence
    )
    if len(titles) != 1:
        return None
    title = titles[0]
    assert type(title) is WorkTitleEvidence
    received = composition.whole_work_original
    programme = received.checked_programme
    sections = received.sections
    if (
        received.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
        or received.work_id != original.work_id
        or programme is None
        or programme.outcome is not FragmentProgrammeCitationOutcome.CITED
        or programme.blockers
        or programme.work_id != original.work_id
        or len(programme.temporal_projections) != len(sections)
    ):
        return None
    eids = tuple(section.section_eid for section in sections)
    body_sections = selected_body_sections(syntax)
    expected_eids = None if body_sections is None else selected_body_section_eids(syntax)
    if (
        body_sections is None
        or expected_eids is None
        or eids != expected_eids
        or len(set(eids)) != len(eids)
        or len({section.section_occurrence_id for section in sections}) != len(sections)
        or any(section.revision_id != regime.revision_id for section in sections)
        or [section.source_order for section in sections] != list(range(len(sections)))
        or any(section.section_value is None for section in sections)
    ):
        return None
    # Every body identifier the scope disposed as legal contribution is read
    # once from its section, and nothing else is.
    disposed = {
        row.unit_id.unit_id if isinstance(row.unit_id, PackageSyntaxUnitCoordinate) else row.unit_id
        for row in source_scope.source_dispositions
        if row.revision_id == regime.revision_id and row.channel == "attribute:eId"
        and row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
    }
    identifiers: list[tuple[SourceElementIdentifier, ...]] = []
    carried_units: list[str] = []
    for unit in body_sections:
        read = _source_element_identifiers(unit)
        if read is None:
            return None
        identifiers.append(read[0])
        carried_units.extend(read[1])
    if len(set(carried_units)) != len(carried_units) or set(carried_units) != disposed:
        return None
    return CheckedFinlandBaseOrigin(
        profile_id=FI_CHECKED_BASE_ORIGIN_FINNISH_EXPRESSION_V1,
        work_id=original.work_id,
        product=regime.product,
        source_regime=regime,
        legal_state_profile_premise=FI_LEGAL_STATE_PROFILE_PREMISE,
        title=title.title,
        sections=sections,
        section_identifiers=tuple(identifiers),
        operative_attachments=(),
        programme=programme,
        source_owned_closure=composition.source_owned_closure,
        documentary_compartments=documentary_compartment_evidence(syntax),
    )


def _source_element_identifiers(
    section_unit: "FinlandFrozenSyntaxUnit",
) -> tuple[tuple[SourceElementIdentifier, ...], tuple[str, ...]] | None:
    """Every identified element of one AKN body section, in document order.

    Each must be of a carried family, and every carried-family element must be
    identified. Returns the identifiers and their unit ids, else None.
    """
    from lawvm.finland.enactment_genesis.original_source_scope import CARRIED_ELEMENT_ID_KINDS
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxUnitKind

    found: list[tuple[SourceElementIdentifier, str]] = []

    def read(unit: "FinlandFrozenSyntaxUnit") -> bool:
        if unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return True
        eid = dict(unit.attributes).get("eId")
        kind = CARRIED_ELEMENT_ID_KINDS.get(unit.local_name) if unit.namespace_uri == AKN_NS else None
        if (eid is None) is not (kind is None) or eid == "":
            return False
        if kind is not None and eid is not None:
            found.append((SourceElementIdentifier(kind, eid), unit.unit_id))
        return all(read(child) for child in unit.children)

    if not read(section_unit):
        return None
    return tuple(item for item, _unit in found), tuple(unit for _item, unit in found)


FI_CHECKED_BASE_DERIVED_PARSE_RULE_ID = "fi.checked_base_origin.derived_parse.v1"
FI_CHECKED_BASE_VALUE_FRAME_RULE_ID = "fi.checked_base_origin.value_frame_placement.v1"
FI_CHECKED_BASE_REPLAY_BASE_AGREEMENT_RULE_ID = "fi.checked_base_origin.replay_base_agreement.v1"
FI_CHECKED_BASE_REPLAY_BASE_EQUALITY_RULE_ID = "fi.checked_base_origin.replay_base_forest_equality.v1"
FI_CHECKED_BASE_REPLAY_BASE_MISSING_RULE_ID = "fi.checked_base_origin.replay_base_operand_missing.v1"
FI_CHECKED_BASE_SLOT_RECEIPT_RULE_ID = "fi.checked_base_origin.slot_receipt.v1"


def _non_whitespace_reading(node: IRNode) -> str:
    """Every text leaf in document order with all whitespace removed."""
    parts: list[str] = []

    def walk(current: IRNode) -> None:
        parts.append(current.text)
        for child in current.children:
            walk(child)

    walk(node)
    return "".join("".join(parts).split())


_FRAME_ATTRS = frozenset({"name", "outline"})


def _value_sections(body: IRNode) -> tuple[IRNode, ...] | None:
    """The value's sections in source order, iff the parse places them only in the value frame.

    The scope disposes the AKN body and its statute-provisions wrapper as the
    value frame (source representation) and the body's conclusions container
    as documentary. So a section sits directly in the body or directly in a
    provisions wrapper, the frame carries no label, text or other attr, and
    the documentary conclusions follow the last section. Any other placement
    (a chapter, part, loose node, or a section after the conclusions) is not
    this profile's value and gets no sections.
    """

    def frame(node: IRNode, name: str) -> bool:
        return (node.kind is IRNodeKind.HCONTAINER and node.label is None and node.text == ""
                and node.attrs.get("name") == name and set(node.attrs) <= _FRAME_ATTRS)

    if body.kind is not IRNodeKind.BODY or body.label is not None or body.text != "" or body.attrs:
        return None
    sections: list[IRNode] = []
    concluded = False
    for child in body.children:
        if frame(child, "conclusions"):
            concluded = True
        elif concluded:
            return None
        elif child.kind is IRNodeKind.SECTION:
            sections.append(child)
        elif (frame(child, PROVISIONS_WRAPPER_NAME_ATTR) and child.children
                and all(section.kind is IRNodeKind.SECTION for section in child.children)):
            sections.extend(child.children)
        else:
            return None
    return tuple(sections)


def _replay_base_sections(origin: CheckedFinlandBaseOrigin, replay_base: "IRStatute") -> tuple[IRNode, ...] | None:
    """The parse's own section nodes, iff they agree with the checked origin.

    The canonical FI parse that replay seeds history from owns the value's
    representation (labels, numbering, kinds, identifiers); the checked origin
    qualifies it. The base's body sections are exactly the origin's, in order,
    each carrying exactly the source identifiers on nodes of their family's
    parse kind, in document order, with the checked construction's
    non-whitespace reading. Nothing is rebuilt: the nodes are the base's.
    """
    if replay_base.statute_id != origin.work_id:
        return None
    sections = _value_sections(replay_base.body)
    if sections is None:
        return None
    if [node.attrs.get("eId") for node in sections] != [section.section_eid for section in origin.sections]:
        return None

    def identified(node: IRNode, out: list[SourceElementIdentifier]) -> list[SourceElementIdentifier]:
        eid = node.attrs.get("eId")
        if eid is not None:
            if type(eid) is not str:
                return []
            out.append(SourceElementIdentifier(node.kind, eid))
        for child in node.children:
            identified(child, out)
        return out

    for node, section, identifiers in zip(sections, origin.sections, origin.section_identifiers, strict=True):
        if section.section_value is None or tuple(identified(node, [])) != identifiers:
            return None
        if _non_whitespace_reading(node) != _non_whitespace_reading(section.section_value):
            return None
    return sections


def _derived_replay_base(
    request: OriginalSourceScopeRequest, origin: CheckedFinlandBaseOrigin,
) -> "IRStatute | None":
    """The canonical FI base parse of the origin's own bytes.

    The one owned byte row of the request must be the bytes whose digest the
    exact-source regime qualified. They are parsed by
    ``StatuteContext.from_xml`` with ``_fi_label_postprocessor``, the base
    parse ``prepare_replay_plan`` runs for an FI parent. Source corrections
    are not applied: the product is the expression as published, so a replay
    base built over corrected bytes is not this parse and is refused at the
    forest-equality rule.
    """
    from lawvm.core.ir import IRStatute
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.source_model import content_digest_witness
    from lawvm.finland.statute import StatuteContext

    rows = request.original.exact_source_topology.request.owned_byte_rows
    if len(rows) != 1 or rows[0].revision_id != origin.source_regime.revision_id:
        return None
    owned = rows[0].owned_bytes
    if content_digest_witness(owned).digest != origin.source_regime.fin_main_xml_digest:
        return None
    body = StatuteContext.from_xml(owned, _fi_label_postprocessor).base_ir
    return IRStatute(statute_id=origin.work_id, title="", body=body, supplements=())


@dataclass(frozen=True, slots=True)
class CheckedBaseClassProjection:
    """One class value the Finnish classifier already admits, removed before core close.

    Core does not store this. ``ProjectionAttributeEvidence`` only accepts a key
    the core profile still classifies, and ``class`` is not one of those keys.
    """

    locus_id: str
    value: str

    def __post_init__(self) -> None:
        if type(self.locus_id) is not str or self.locus_id == "":
            raise ValueError("class projection locus")
        if type(self.value) is not str or self.value == "":
            raise ValueError("class projection value")


@dataclass(frozen=True, slots=True)
class CheckedBaseClosure:
    """Core closure of one checked base, with class projection core does not store."""

    outcome: AddressClosedClosureProduced | AddressClosedClosureUnavailable
    class_projection: tuple[CheckedBaseClassProjection, ...]

    def __post_init__(self) -> None:
        if (
            type(self.outcome) is not AddressClosedClosureProduced
            and type(self.outcome) is not AddressClosedClosureUnavailable
        ):
            raise TypeError("checked base closure outcome")
        if type(self.class_projection) is not tuple or any(
            type(item) is not CheckedBaseClassProjection for item in self.class_projection
        ):
            raise TypeError("checked base class projection")


def _close_checked_base(
    *,
    work_reference: str,
    expression_reference: str,
    title: str,
    sections: tuple[IRNode, ...],
    attachments: Sequence[IRNode],
    documentary: tuple[DocumentaryCompartmentEvidence, ...],
) -> CheckedBaseClosure:
    from lawvm.core.address_closed_legal_state import (
        ATTACHMENTS_COMPARTMENT,
        BODY_COMPARTMENT,
        AddressClosedForestInput,
        AttachmentCompleteness,
        LegalStateScope,
        LegalTitleText,
        address_closed_child_locus,
        address_closed_root_locus,
        close_address_closed_legal_state,
    )
    from lawvm.finland.enactment_genesis.original_source_scope import presentational_ir_class

    kept: list[CheckedBaseClassProjection] = []

    def without_admitted_class(node: IRNode, locus_id: str) -> IRNode:
        value = node.attrs.get("class")
        attrs = node.attrs
        if type(value) is str and presentational_ir_class(node.kind, value):
            kept.append(CheckedBaseClassProjection(locus_id=locus_id, value=value))
            attrs = {key: item for key, item in node.attrs.items() if key != "class"}
        children = tuple(
            without_admitted_class(child, address_closed_child_locus(locus_id, index))
            for index, child in enumerate(node.children)
        )
        if attrs is node.attrs and children == node.children:
            return node
        return replace(node, attrs=attrs, children=children)

    body = without_admitted_class(
        IRNode(kind=IRNodeKind.BODY, children=sections),
        address_closed_root_locus(BODY_COMPARTMENT, 0),
    )
    attachments_closed = tuple(
        without_admitted_class(node, address_closed_root_locus(ATTACHMENTS_COMPARTMENT, index))
        for index, node in enumerate(attachments)
    )
    outcome = close_address_closed_legal_state(AddressClosedForestInput(
        work_reference=work_reference,
        expression_reference=expression_reference,
        scope=LegalStateScope.FULL_WORK,
        title=LegalTitleText(text=title),
        body=body,
        attachments=attachments_closed,
        attachment_completeness=AttachmentCompleteness.COMPLETE,
        documentary=documentary,
    ))
    return CheckedBaseClosure(outcome=outcome, class_projection=tuple(kept))


def checked_base_legal_state(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    *,
    replay_base: "IRStatute | None" = None,
) -> "CheckedBaseLegalState | BaseOriginUnavailable":
    """The cut owner's base slot, derived here from the checked origin's bytes.

    The origin is recomputed, then the base is derived from the bytes it
    qualified (``FI_CHECKED_BASE_DERIVED_PARSE_RULE_ID``), and that parse's
    section nodes must agree with the origin section by section
    (``FI_CHECKED_BASE_REPLAY_BASE_AGREEMENT_RULE_ID``). They become the
    full-work V1 value body, with the origin's title and proved-absent
    attachments; documentary compartments ride along as evidence outside the
    value. The parse must place its sections only in the value frame
    (``FI_CHECKED_BASE_VALUE_FRAME_RULE_ID``). Before close, a ``class`` value
    ``presentational_ir_class`` already admits is removed from the node, so
    the value root matches that node without the attribute. Core withholds
    every other ``class`` string. The removed value stays on
    ``CheckedBaseClosure.class_projection``, not on the core closure: core
    no longer classifies the key. A caller's ``replay_base`` (the
    base its history was compiled against) is never the value: it is admitted
    only when its complete body forest (frame, placement, order, attrs,
    documentary containers) is exactly the derived parse's
    (``FI_CHECKED_BASE_REPLAY_BASE_EQUALITY_RULE_ID``), which also fixes the
    value root and projection evidence. Each refusal is
    ``BaseOriginUnavailable`` bound to its reason; closure refusals bind the
    attr profile and its acceptance revision.
    """
    from lawvm.core.address_closed_legal_state import (
        ADDRESS_CLOSED_ATTR_ACCEPTANCE_V1,
        ADDRESS_CLOSED_ATTR_PROFILE_V1,
        AddressClosedClosureProduced,
    )
    from lawvm.core.selected_legal_state_cut import (
        BaseOriginMode,
        BaseOriginUnavailable,
        CheckedBaseLegalState,
    )

    received = consume_full_scope_whole_work_original(request, composition, source_scope)
    origin = received.full_work_checked_origin
    if origin is None:
        return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "work_id": received.work_id,
            "withhold_reason": None if received.withhold_reason is None else received.withhold_reason.value,
        }))

    def refused(rule_id: str) -> BaseOriginUnavailable:
        return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "origin_root": origin.origin_root, "refused_by": rule_id,
        }))

    derived = _derived_replay_base(request, origin)
    if derived is None:
        return refused(FI_CHECKED_BASE_DERIVED_PARSE_RULE_ID)
    if _value_sections(derived.body) is None:
        return refused(FI_CHECKED_BASE_VALUE_FRAME_RULE_ID)
    sections = _replay_base_sections(origin, derived)
    if sections is None:
        return refused(FI_CHECKED_BASE_REPLAY_BASE_AGREEMENT_RULE_ID)
    closed = _close_checked_base(
        work_reference=origin.work_id,
        expression_reference=origin.source_regime.revision_id,
        title=origin.title,
        sections=sections,
        attachments=origin.operative_attachments,
        documentary=origin.documentary_compartments,
    ).outcome
    if type(closed) is not AddressClosedClosureProduced:
        return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "origin_root": origin.origin_root,
            "attr_profile": ADDRESS_CLOSED_ATTR_PROFILE_V1,
            "attr_acceptance": ADDRESS_CLOSED_ATTR_ACCEPTANCE_V1,
            "refusals": [[refusal.code.value, refusal.locus_id, refusal.detail] for refusal in closed.refusals],
        }))
    if replay_base is not None and (replay_base.statute_id != origin.work_id or replay_base.body != derived.body):
        return refused(FI_CHECKED_BASE_REPLAY_BASE_EQUALITY_RULE_ID)
    return CheckedBaseLegalState(
        value=closed.value, origin_mode=BaseOriginMode.ENACTMENT_GENESIS, origin_root=origin.origin_root,
    )


def _missing_replay_base_operand(origin_root: object) -> "BaseOriginUnavailable":
    from lawvm.core.selected_legal_state_cut import BaseOriginUnavailable

    if type(origin_root) is str and origin_root:
        return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "origin_root": origin_root, "refused_by": FI_CHECKED_BASE_REPLAY_BASE_MISSING_RULE_ID,
        }))
    return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
        "refused_by": FI_CHECKED_BASE_REPLAY_BASE_MISSING_RULE_ID,
    }))


def receive_checked_base_legal_state(
    request: OriginalSourceScopeRequest | None,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation | None,
    received: object,
    *,
    replay_base: "IRStatute | None" = None,
) -> "CheckedBaseLegalState | BaseOriginUnavailable":
    """The receiver a route handing a Finnish base to the cut owner calls.

    The transparent-family cut premise is that route. ``replay_base`` is the
    history's actual replay base and is an operand: ``None`` does not skip
    the comparison. A missing scope operand refuses under
    ``FI_CHECKED_BASE_REPLAY_BASE_MISSING_RULE_ID`` without deriving a slot.
    A missing replay base refuses under that rule when the derived slot
    would otherwise exist, and otherwise returns that derivation's refusal.
    The slot is recomputed through ``checked_base_legal_state`` with that
    base. A caller-authored ``CheckedBaseLegalState`` passes only when it
    equals the recomputed slot. A checked origin passes only when
    ``check_finland_base_origin`` recomputes it. Anything else is
    ``BaseOriginUnavailable`` under ``FI_CHECKED_BASE_SLOT_RECEIPT_RULE_ID``.
    """
    from lawvm.core.selected_legal_state_cut import BaseOriginUnavailable, CheckedBaseLegalState
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeComputation,
        OriginalSourceScopeRequest,
    )

    if (
        type(request) is not OriginalSourceScopeRequest
        or type(source_scope) is not OriginalSourceScopeComputation
    ):
        if type(received) is CheckedBaseLegalState:
            return _missing_replay_base_operand(received.origin_root)
        if type(received) is CheckedFinlandBaseOrigin:
            return _missing_replay_base_operand(received.origin_root)
        return _missing_replay_base_operand(None)
    if replay_base is None:
        held = checked_base_legal_state(request, composition, source_scope)
        if type(held) is not CheckedBaseLegalState:
            return held
        return _missing_replay_base_operand(held.origin_root)
    recomputed = checked_base_legal_state(request, composition, source_scope, replay_base=replay_base)
    if type(recomputed) is not CheckedBaseLegalState:
        return recomputed
    if type(received) is CheckedBaseLegalState and received == recomputed:
        return recomputed
    if check_finland_base_origin(request, composition, source_scope, received):
        return recomputed
    return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
        "origin_root": recomputed.origin_root, "refused_by": FI_CHECKED_BASE_SLOT_RECEIPT_RULE_ID,
    }))


def owned_original_source_universe(work_id: str) -> OriginalEnactmentUniverse | None:
    """Return the pinned original universe only for the work it enumerates.

    ``fi_original_enactment_source_w3a_primary_v0`` is the 2023/127 candidate
    population. Another parent does not consult it.
    """
    from lawvm.finland.original_enactment_source_completeness import (
        fi_original_enactment_source_w3a_primary_v0,
        original_enactment_universe,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_WORK_ID,
    )

    if work_id != ORIGINAL_ENACTMENT_WORK_ID:
        return None
    return original_enactment_universe(fi_original_enactment_source_w3a_primary_v0())


def compose_owned_whole_work_original(
    *,
    work_id: str,
    payload: bytes,
    source_universe: OriginalEnactmentUniverse | None = None,
) -> WholeWorkOriginalConsumption:
    """Receive one original from owned bytes through the programme join.

    The work id and bytes are inputs. A universe is a candidate population
    for ``select_original_enactment_sources``. The horizon is original
    enactment only when that selector produces one revision for this work
    and the selected digest equals the payload digest. That is the only
    path that mints selected uses. No universe, a refused selection, or a
    different digest stays unresolved, keeps an owned-byte binding, and
    does not mint ``FinlandSelectedBaseSourceUse``. This does not register
    a statute and does not mint a checked origin. An unresolved horizon
    does not withhold section consumption.
    """

    from lawvm.finland.base_source_set import (
        BaseSourceHorizon,
        BaseSourceRole,
        FinlandBaseSourceReadBinding,
        compute_finland_base_source_set,
        make_base_source_set_request,
        make_selected_base_source_use,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        compute_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.request import make_enactment_genesis_request
    from lawvm.finland.exact_source_topology import (
        compute_finland_exact_source_topology,
        make_exact_source_topology_request,
    )
    from lawvm.finland.original_enactment_source_completeness.selection import (
        OriginalEnactmentSelectionOutcome,
        select_original_enactment_sources,
    )
    from lawvm.finland.source_model import content_digest_witness

    if type(work_id) is not str or not work_id:
        raise ValueError("owned original requires a work id")
    if type(payload) is not bytes or not payload:
        raise ValueError("owned original requires source bytes")
    if source_universe is not None and type(source_universe) is not OriginalEnactmentUniverse:
        raise ValueError("owned original universe must be an original-enactment universe")
    digest = content_digest_witness(payload).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    # Source-selection fact, not a property of the admitted body. The
    # selector names the revision. These bytes join it only when the digest
    # matches. Unresolved owned bytes keep a byte key and are not a selected use.
    source_horizon = BaseSourceHorizon.UNRESOLVED
    revision_id = f"rev:owned:{work_id}"
    uses = ()
    unresolved_owned_digest = digest
    unresolved_owned_revision_id = revision_id
    if source_universe is not None:
        selection = select_original_enactment_sources(source_universe)
        drafts = selection.selected
        selected_roles = {BaseSourceRole(draft.base_role) for draft in drafts}
        selected_digests = {draft.content_digest for draft in drafts}
        selected_revisions = {draft.revision_id for draft in drafts}
        selected_works = {draft.work_id for draft in drafts}
        if (
            selection.outcome is OriginalEnactmentSelectionOutcome.PRODUCED
            and len(drafts) == 3
            and selected_roles == set(roles)
            and selected_digests == {digest}
            and len(selected_revisions) == 1
            and selected_works == {work_id}
        ):
            source_horizon = BaseSourceHorizon.ORIGINAL_ENACTMENT
            revision_id = next(iter(selected_revisions))
            uses = tuple(
                make_selected_base_source_use(
                    role=role,
                    work_id=work_id,
                    revision_id=revision_id,
                    content_digest=digest,
                )
                for role in roles
            )
            unresolved_owned_digest = None
            unresolved_owned_revision_id = None
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    base_request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=_OWNED_ORIGINAL_TIP_PIN,
        selected_uses=uses,
        read_bindings=bindings,
        source_horizon=source_horizon,
        unresolved_owned_digest=unresolved_owned_digest,
        unresolved_owned_revision_id=unresolved_owned_revision_id,
    )
    base_source_set = compute_finland_base_source_set(base_request)
    topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_OWNED_ORIGINAL_TIP_PIN,
            bss_computation=base_source_set,
            owned_bytes_by_revision={revision_id: payload},
        )
    )
    genesis_request = make_enactment_genesis_request(
        tip_pin=_OWNED_ORIGINAL_TIP_PIN,
        base_source_set=base_source_set,
        exact_source_topology=topology,
    )
    composition = compute_finland_body_fragment_composition(genesis_request)
    received = composition.whole_work_original
    closure = composition.source_owned_closure
    observation = composition.sentence3_supersession_observation
    if closure.fixed_dates:
        return replace(
            received,
            source_owned_closure=closure,
            sentence3_supersession_observation=observation,
        )
    if observation is not None:
        return replace(received, sentence3_supersession_observation=observation)
    return received
