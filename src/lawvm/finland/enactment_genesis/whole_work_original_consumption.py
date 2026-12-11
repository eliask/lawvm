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
from datetime import date
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.check import EnactmentGenesisCheckResult
    from lawvm.core.timeline_plan import (
        GenesisMemberDateBinding,
        PlannedGenesisOrigin,
    )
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
    from lawvm.core.timeline_results import (
        GenesisInitialHistory,
        TimelineBaseSeedAccount,
    )
    from lawvm.core.selected_legal_state_cut import BaseOriginUnavailable, CheckedBaseLegalState
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FinlandBaseBodyFragmentComputation,
        SourceOwnedProgrammeClosure,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCheckedReference,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
        SpanSupersessionRecord,
    )
    from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest

from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedClosureUnavailable,
    DocumentaryCompartmentEvidence,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_content_hash, irnode_to_text, structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.helpers import fi_label_norm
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
            if type(self.heading_text) is not str:
                raise ValueError("original section frame heading must be text")
            if not self.heading_text:
                from lawvm.finland.enactment_genesis.request import (
                    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
                )

                if (
                    self.family_id
                    != FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
                ):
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


class _UnvalidatedBaseOriginReceipt(Protocol):
    """A supplied value at the checked base-origin receiving boundary."""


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
    sections: tuple[ConsumedOriginalSection | ConstructedOriginalSection, ...]
    # Per section, every source element identifier the scope disposed as legal
    # contribution, in document order, with the parse kind that carries it.
    section_identifiers: tuple[tuple[SourceElementIdentifier, ...], ...]
    operative_attachments: tuple[()]
    programme: "FragmentProgrammeCheckedReference"
    source_owned_closure: "SourceOwnedProgrammeClosure"
    # Each present preface/preamble/conclusions compartment, bound to the
    # frozen syntax: evidence outside the value.
    documentary_compartments: tuple[DocumentaryCompartmentEvidence, ...]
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


def _consume_whole_work_original_given_genesis_check(
    computation: FinlandEnactmentGenesisComputation,
    genesis_check: "EnactmentGenesisCheckResult",
    *,
    content_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """``consume_whole_work_original`` consuming this computation's genesis check.

    ``genesis_check`` must have checked exactly ``computation`` against its own
    request; any other result raises.
    """

    from lawvm.finland.enactment_genesis.check import enactment_genesis_check_violations_for
    request = computation.request
    claim = computation.account.full_work_claim
    violations = enactment_genesis_check_violations_for(genesis_check, request, computation)
    if computation.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED)
    if violations:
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
    if len(numbers) != 1 or len(headings) > 1:
        raise ValueError("plain section value has no single number and heading")
    if not numbers[0].text:
        raise ValueError("plain section value has an empty number")
    heading_text = "" if not headings else headings[0].text
    if headings and not heading_text:
        raise ValueError("plain section value has an empty heading")
    return numbers[0].text, heading_text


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
    origin: _UnvalidatedBaseOriginReceipt,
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
    if syntax is None:
        raise AssertionError("invariant violated: syntax is not None")
    titles = tuple(
        row.construction_ref for row in source_scope.source_dispositions
        if row.revision_id == regime.revision_id and row.channel == "element_text"
        and row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
        and type(row.construction_ref) is WorkTitleEvidence
    )
    if len(titles) != 1:
        return None
    title = titles[0]
    if type(title) is not WorkTitleEvidence:
        raise AssertionError("invariant violated: type(title) is WorkTitleEvidence")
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
        row.unit_id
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
FI_CHECKED_BASE_REPLAY_BASE_TITLE_CLAIM_RULE_ID = "fi.checked_base_origin.replay_base_title_claim.v1"
FI_CHECKED_BASE_REPLAY_BASE_SUPPLEMENTS_CLAIM_RULE_ID = (
    "fi.checked_base_origin.replay_base_supplements_claim.v1"
)
FI_CHECKED_BASE_REPLAY_BASE_METADATA_CLAIM_RULE_ID = (
    "fi.checked_base_origin.replay_base_metadata_claim.v1"
)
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


def _checked_base_value(
    received: WholeWorkOriginalConsumption,
    *,
    request: OriginalSourceScopeRequest,
    replay_base: "IRStatute | None" = None,
) -> "CheckedBaseLegalState | BaseOriginUnavailable":
    """The cut owner's base slot from one already-received original.

    The base is derived from the bytes the received origin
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
    value root and projection evidence. The history operand itself is the
    body; an empty ``title``/``supplements`` is an explicit body-only
    nonclaim. A non-empty title is a claim that must agree with the checked
    origin; a non-empty supplement or metadata claim is unsupported by the V1
    origin, which carries no operative attachment and no metadata
    (``FI_CHECKED_BASE_REPLAY_BASE_TITLE_CLAIM_RULE_ID`` /
    ``FI_CHECKED_BASE_REPLAY_BASE_SUPPLEMENTS_CLAIM_RULE_ID`` /
    ``FI_CHECKED_BASE_REPLAY_BASE_METADATA_CLAIM_RULE_ID``). Each refusal is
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

    origin = received.full_work_checked_origin
    if origin is None:
        return BaseOriginUnavailable(evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, {
            "work_id": received.work_id,
            "withhold_reason": None if received.withhold_reason is None else received.withhold_reason.value,
        }))

    def refused(
        rule_id: str,
        *,
        claimed_root: str | None = None,
    ) -> BaseOriginUnavailable:
        payload: dict[str, object] = {
            "origin_root": origin.origin_root,
            "refused_by": rule_id,
        }
        if claimed_root is not None:
            payload["claimed_root"] = claimed_root
        return BaseOriginUnavailable(
            evidence_root=leaf_hash(_CHECKED_BASE_ORIGIN_DOMAIN, payload)
        )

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
    if replay_base is not None:
        if (
            replay_base.statute_id != origin.work_id
            or replay_base.body != derived.body
        ):
            return refused(FI_CHECKED_BASE_REPLAY_BASE_EQUALITY_RULE_ID)
        # The history operand is the body.  A non-empty title or supplement
        # list is an explicit claim by the replay base and must agree with the
        # checked origin; an empty value is the declared body-only nonclaim.
        if replay_base.title and replay_base.title != origin.title:
            return refused(
                FI_CHECKED_BASE_REPLAY_BASE_TITLE_CLAIM_RULE_ID,
                claimed_root=leaf_hash(
                    FI_CHECKED_BASE_REPLAY_BASE_TITLE_CLAIM_RULE_ID,
                    {"title": replay_base.title},
                ),
            )
        if replay_base.supplements:
            return refused(
                FI_CHECKED_BASE_REPLAY_BASE_SUPPLEMENTS_CLAIM_RULE_ID,
                claimed_root=leaf_hash(
                    FI_CHECKED_BASE_REPLAY_BASE_SUPPLEMENTS_CLAIM_RULE_ID,
                    [node.to_jsonable_dict() for node in replay_base.supplements],
                ),
            )
        if replay_base.metadata:
            return refused(
                FI_CHECKED_BASE_REPLAY_BASE_METADATA_CLAIM_RULE_ID,
                claimed_root=leaf_hash(
                    FI_CHECKED_BASE_REPLAY_BASE_METADATA_CLAIM_RULE_ID,
                    dict(replay_base.metadata),
                ),
            )
    return CheckedBaseLegalState(
        value=closed.value, origin_mode=BaseOriginMode.ENACTMENT_GENESIS, origin_root=origin.origin_root,
    )


def checked_base_legal_state(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    *,
    replay_base: "IRStatute | None" = None,
) -> "CheckedBaseLegalState | BaseOriginUnavailable":
    """The cut owner's base slot, derived from the checked origin's bytes."""
    received = consume_full_scope_whole_work_original(request, composition, source_scope)
    return _checked_base_value(received, request=request, replay_base=replay_base)


def checked_base_legal_state_and_origin(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    *,
    replay_base: "IRStatute | None" = None,
) -> tuple["CheckedBaseLegalState | BaseOriginUnavailable", CheckedFinlandBaseOrigin | None]:
    """The base slot and the checked origin from one full-scope receipt."""
    from lawvm.core.selected_legal_state_cut import CheckedBaseLegalState

    received = consume_full_scope_whole_work_original(request, composition, source_scope)
    held = _checked_base_value(received, request=request, replay_base=replay_base)
    return (
        held,
        received.full_work_checked_origin
        if type(held) is CheckedBaseLegalState
        else None,
    )


def checked_commencement(origin: CheckedFinlandBaseOrigin) -> str | None:
    """The one source-owned commencement of a checked original, or None.

    The plan profile seeds the whole checked base at one instant.  A closure
    that is not closed, a differentiated date, a programme date that differs,
    or a member that does not claim the date has no single seed.
    """
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentTemporalClaimKind,
    )

    if type(origin) is not CheckedFinlandBaseOrigin:
        raise TypeError("commencement requires the checked original origin")
    closure = origin.source_owned_closure
    if closure.closed is not True:
        return None
    dates = {
        fact.calendar_date
        for fact in closure.fixed_dates
        if fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        if fact.calendar_date is not None
    }
    if len(dates) != 1:
        return None
    instant = next(iter(dates))
    if origin.programme.calendar_dates != (instant,):
        return None
    members = tuple(
        row
        for row in origin.programme.temporal_projections
        if row.claim_kind
        == FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED.value
    )
    if not members or len(members) != len(origin.programme.temporal_projections):
        return None
    return instant


FI_PLANNED_GENESIS_POLICY_ID = "fi.planned_genesis.source_owned_single_wave.v1"
FI_PLANNED_GENESIS_POLICY_IDS = frozenset({FI_PLANNED_GENESIS_POLICY_ID})
_FI_PLANNED_GENESIS_APPLICABILITY_DOMAIN = (
    "lawvm.fi.planned_genesis.applicability.v1"
)
_FI_PLANNED_GENESIS_POLICY_DOMAIN = "lawvm.fi.planned_genesis.policy.v1"
_FI_PLANNED_GENESIS_WITHHELD_DOMAIN = "lawvm.fi.planned_genesis.withheld_reason.v1"


def finland_genesis_applicability_root(
    closure: "SourceOwnedProgrammeClosure",
) -> str:
    """Project the closure's applicability facts into one named evidence root."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        SourceOwnedProgrammeClosure,
    )

    if type(closure) is not SourceOwnedProgrammeClosure:
        raise TypeError("applicability root requires the source-owned closure")
    if not closure.closed or closure.owner_account_root is None:
        raise ValueError("applicability root requires a closed source-owned closure")
    return leaf_hash(
        _FI_PLANNED_GENESIS_APPLICABILITY_DOMAIN,
        {
            "applicability_relation_id": closure.applicability_relation_id,
            "grouping_disposition": closure.grouping_disposition,
            "grouping_evidence_root": closure.grouping_evidence_root,
            "owner_account_root": closure.owner_account_root,
        },
    )


def finland_genesis_policy_root(
    closure: "SourceOwnedProgrammeClosure",
    *,
    applicability_root: str,
    policy_id: str,
) -> str:
    """Derive the named construction-policy root from the closure context."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        SourceOwnedProgrammeClosure,
    )

    if type(closure) is not SourceOwnedProgrammeClosure:
        raise TypeError("policy root requires the source-owned closure")
    if not closure.closed or closure.owner_account_root is None:
        raise ValueError("policy root requires a closed source-owned closure")
    if policy_id not in FI_PLANNED_GENESIS_POLICY_IDS:
        raise ValueError("planned genesis policy id is not in the closed family")
    return leaf_hash(
        _FI_PLANNED_GENESIS_POLICY_DOMAIN,
        {
            "policy_id": policy_id,
            "applicability_root": applicability_root,
            "owner_account_root": closure.owner_account_root,
        },
    )


def plan_finland_genesis_origin(
    origin: CheckedFinlandBaseOrigin,
    *,
    fpcp_account: "FragmentProgrammeClaimAccount",
    branch_id: str,
    policy_id: str = FI_PLANNED_GENESIS_POLICY_ID,
) -> "PlannedGenesisOrigin":
    """Build the planner-owned genesis origin from one checked original.

    The programme reference, closure and member-to-date binding all come from
    the checked original and its FCPS account. A caller cannot substitute a
    closure, binding date, applicability root or withheld set; a missing
    premise, an extra member, a date outside the closure, or a non-closed/
    non-cited premise refuses.
    """
    from lawvm.core.timeline_plan import (
        GenesisMemberDateBinding,
        GenesisWave,
        PlannedGenesisOrigin,
        WithheldGenesisMember,
        WithheldGenesisTerminal,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentTemporalClaimKind,
        SourceOwnedProgrammeClosure,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCitationOutcome,
    )

    if type(origin) is not CheckedFinlandBaseOrigin:
        raise TypeError("planned genesis origin requires the checked original origin")
    if type(fpcp_account) is not FragmentProgrammeClaimAccount:
        raise TypeError("planned genesis origin requires the exact FCPS account")
    closure = origin.source_owned_closure
    if type(closure) is not SourceOwnedProgrammeClosure:
        raise TypeError("planned genesis origin requires the source-owned closure")
    if not closure.closed or closure.owner_account_root is None:
        raise ValueError("planned genesis origin requires a closed source-owned closure")
    programme = origin.programme
    if programme.outcome is not FragmentProgrammeCitationOutcome.CITED:
        raise ValueError("planned genesis origin requires a cited programme")
    if programme.fpcp_account_root is None:
        raise ValueError("programme has no FCPS account root")
    if (
        programme.fpcp_account_root != closure.owner_account_root
        or programme.fpcp_account_root != fpcp_account.account_root
    ):
        raise ValueError("programme account root differs from the source-owned closure")
    if type(branch_id) is not str or not branch_id.strip():
        raise ValueError("planned genesis origin requires a non-blank branch id")
    if policy_id not in FI_PLANNED_GENESIS_POLICY_IDS:
        raise ValueError("planned genesis policy id is not in the closed family")

    member_refs_list: list[str] = []
    for row in programme.temporal_projections:
        if (
            row.claim_kind
            != FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED.value
        ):
            raise ValueError(
                "a genesis member is not a source-fixed-date claim"
            )
        root = row.evidence_root
        if type(root) is not str or not root.startswith("sha256:"):
            raise ValueError("programme members lack exact evidence roots")
        member_refs_list.append(root)
    member_refs = tuple(member_refs_list)
    if not member_refs:
        raise ValueError("programme members lack exact evidence roots")
    if len(set(member_refs)) != len(member_refs):
        raise ValueError("programme member population contains a duplicate")

    closure_dates = {
        fact.calendar_date
        for fact in closure.fixed_dates
        if fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        if fact.calendar_date is not None
    }
    if not closure_dates:
        raise ValueError("source-owned closure carries no admitted date")

    bindings, withheld_refs = genesis_member_temporal_population_from_fpcp(
        fpcp_account
    )
    if type(bindings) is not tuple or any(
        type(binding) is not GenesisMemberDateBinding
        for binding in bindings
    ):
        raise TypeError("member date bindings must be exact typed carriers")
    binding_by_member: dict[str, str] = {}
    for binding in bindings:
        if binding.member_ref in binding_by_member:
            raise ValueError("a programme member has more than one date binding")
        if binding.member_ref not in member_refs:
            raise ValueError("a date binding names a non-programme member")
        if binding.calendar_date not in closure_dates:
            raise ValueError("a member date is outside the source-owned closure")
        binding_by_member[binding.member_ref] = binding.calendar_date

    if len(set(withheld_refs)) != len(withheld_refs):
        raise ValueError("a programme member is withheld more than once")
    if not set(withheld_refs).issubset(member_refs):
        raise ValueError("a withheld member is not in the programme population")
    withheld_members = tuple(
        WithheldGenesisMember(
            member_ref=member_ref,
            terminal=WithheldGenesisTerminal.UNRESOLVED,
            reason_root=leaf_hash(
                _FI_PLANNED_GENESIS_WITHHELD_DOMAIN,
                {
                    "owner_account_root": fpcp_account.account_root,
                    "member_ref": member_ref,
                    "composition_result": "withheld_unresolved_composition",
                },
            ),
        )
        for member_ref in withheld_refs
    )
    withheld_set = set(withheld_refs)
    bound_refs = tuple(ref for ref in member_refs if ref not in withheld_set)
    missing_bindings = [
        ref for ref in bound_refs if ref not in binding_by_member
    ]
    if missing_bindings:
        raise ValueError(
            "every non-withheld programme member requires a date binding"
        )

    waves_by_date: dict[str, list[str]] = {}
    for ref in bound_refs:
        waves_by_date.setdefault(binding_by_member[ref], []).append(ref)
    waves = tuple(
        GenesisWave(instant=instant, member_refs=tuple(refs))
        for instant, refs in sorted(waves_by_date.items())
    )
    applicability_root = finland_genesis_applicability_root(closure)
    policy_root = finland_genesis_policy_root(
        closure,
        applicability_root=applicability_root,
        policy_id=policy_id,
    )
    return PlannedGenesisOrigin(
        programme_reference_root=programme.reference_root,
        member_refs=member_refs,
        waves=waves,
        withheld_members=withheld_members,
        branch_id=branch_id,
        applicability_root=applicability_root,
        policy_id=policy_id,
        policy_root=policy_root,
    )


def _exact_genesis_root(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == len("sha256:") + 64
        and value.startswith("sha256:")
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _exact_hex_digest(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _node_source_identifiers(node: IRNode) -> tuple[SourceElementIdentifier, ...]:
    identifiers: list[SourceElementIdentifier] = []

    def _walk(current: IRNode) -> None:
        eid = current.attrs.get("eId")
        if type(eid) is str:
            identifiers.append(SourceElementIdentifier(current.kind, eid))
        for child in current.children:
            _walk(child)

    _walk(node)
    return tuple(identifiers)


def _checked_section_matches_base_node(
    section: ConsumedOriginalSection | ConstructedOriginalSection,
    identifiers: tuple[SourceElementIdentifier, ...],
    node: IRNode,
) -> bool:
    if section.section_value is None:
        return False
    return (
        _node_source_identifiers(node) == identifiers
        and _non_whitespace_reading(node)
        == _non_whitespace_reading(section.section_value)
    )


def genesis_member_temporal_population_from_fpcp(
    account: "FragmentProgrammeClaimAccount",
) -> tuple[tuple["GenesisMemberDateBinding", ...], tuple[str, ...]]:
    """Join FCPS bundles to admitted dates and withheld member evidence roots.

    The checked programme reference retains the member evidence root but not
    the occurrence date. This helper is the explicit bridge: every member must
    be a single admitted applicable composition or a withheld unresolved
    composition. Admitted members bind at least one admitted occurrence and
    one calendar date. Differentiated dates refuse rather than silently
    picking one.
    """
    from lawvm.core.timeline_plan import GenesisMemberDateBinding
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimOutcome,
        MemberCompositionResult,
        OccurrenceDisposition,
        _recomputed_account_root,
    )

    if type(account) is not FragmentProgrammeClaimAccount:
        raise TypeError("member date bindings require the exact FCPS account")
    if account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED:
        raise ValueError("member date bindings require a produced FCPS account")
    if _recomputed_account_root(account) != account.account_root:
        raise ValueError("FCPS account root does not commit its fields")
    occurrences = {
        occurrence.occurrence_id: occurrence
        for occurrence in account.temporal_occurrences
    }
    if len(occurrences) != len(account.temporal_occurrences):
        raise ValueError("FCPS account contains duplicate occurrence ids")
    bindings: list[GenesisMemberDateBinding] = []
    withheld: list[str] = []
    seen_members: set[str] = set()
    for bundle in account.member_bundles:
        if (
            bundle.composition_result
            is MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION
        ):
            raise ValueError(
                "withheld FCPS member lacks a stable member evidence root; "
                "a named withheld identity owner is required"
            )
        member_ref = bundle.summary_evidence_root
        if type(member_ref) is not str or not _exact_genesis_root(member_ref):
            raise ValueError("a genesis member lacks its evidence root")
        if member_ref in seen_members:
            raise ValueError("two FCPS bundles share one member evidence root")
        seen_members.add(member_ref)
        if (
            bundle.composition_result
            is not MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
        ):
            raise ValueError(
                "a genesis member has an unrecognized composition result"
            )
        if not bundle.bound_occurrence_ids:
            raise ValueError("a genesis member binds no temporal occurrence")
        used_occurrences = []
        for occurrence_id in bundle.bound_occurrence_ids:
            occurrence = occurrences.get(occurrence_id)
            if occurrence is None:
                raise ValueError(
                    "a genesis member binds an unknown temporal occurrence"
                )
            if occurrence.disposition is not OccurrenceDisposition.ADMITTED_FIXED_DATE:
                raise ValueError(
                    "a genesis member binds a non-admitted temporal occurrence"
                )
            used_occurrences.append(occurrence)
        dates = {
            occurrence.payload.calendar_date
            for occurrence in used_occurrences
        }
        if len(dates) != 1:
            raise ValueError(
                "a genesis member binds differentiated calendar dates"
            )
        bindings.append(
            GenesisMemberDateBinding(
                member_ref=member_ref,
                calendar_date=next(iter(dates)),
            )
        )
    return tuple(bindings), tuple(withheld)


def genesis_member_date_bindings_from_fpcp(
    account: "FragmentProgrammeClaimAccount",
) -> tuple["GenesisMemberDateBinding", ...]:
    """Return admitted member dates; refuse an account with withheld members."""
    bindings, withheld = genesis_member_temporal_population_from_fpcp(account)
    if withheld:
        raise ValueError(
            "FCPS account contains withheld genesis members; use the full "
            "temporal population"
        )
    return bindings


FI_GENESIS_BASE_SEED_CROSSWALK_PROFILE_ID = (
    "fi.genesis_base_seed_locus_crosswalk.v1"
)
_FI_GENESIS_BASE_SEED_CROSSWALK_DOMAIN = (
    "lawvm.fi.genesis_base_seed_locus_crosswalk.v1"
)
_FI_GENESIS_BASE_SEED_ADDRESS_ROOT_DOMAIN = (
    "lawvm.timeline_base_seed.addresses.v1"
)
_FI_GENESIS_BASE_SEED_ROW_DOMAIN = "lawvm.fi.genesis_base_seed_row.v1"


def _legal_address_projection(address: LegalAddress) -> dict[str, object]:
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special,
        "ordinals": [[depth, ordinal] for depth, ordinal in address.ordinals],
        "root": address.root,
    }


def _genesis_base_seed_row_root(
    address: LegalAddress,
    *,
    content_root: str,
) -> str:
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        _timeline_base_seed_identity_projection,
    )

    return timeline_identity_hash(
        _timeline_base_seed_identity_projection(
            address,
            content_root=content_root,
        )
    )


def _expected_base_seed_statute_roots(
    base: "IRStatute",
) -> tuple[str, str, str]:
    """Recompute the statute-derived roots the incumbent base seed must carry."""
    from lawvm.core.timeline import _timeline_input_base_projection
    from lawvm.core.timeline_identity import timeline_identity_hash

    projection = _timeline_input_base_projection(base)
    return (
        timeline_identity_hash(projection),
        timeline_identity_hash({"title": base.title}),
        timeline_identity_hash(
            {
                "supplements": (
                    projection["supplements"]
                    if isinstance(projection, dict)
                    else []
                )
            }
        ),
    )


def _genesis_base_seed_crosswalk_root(
    *,
    origin_root: str,
    checked_origin_root: str,
    fpcp_account_root: str,
    member_population_root: str,
    base_statute_id: str,
    base_seed_address_root: str,
    bindings: tuple[GenesisBaseSeedLocusBinding, ...],
) -> str:
    return leaf_hash(
        _FI_GENESIS_BASE_SEED_CROSSWALK_DOMAIN,
        {
            "profile_id": FI_GENESIS_BASE_SEED_CROSSWALK_PROFILE_ID,
            "origin_root": origin_root,
            "checked_origin_root": checked_origin_root,
            "fpcp_account_root": fpcp_account_root,
            "member_population_root": member_population_root,
            "base_statute_id": base_statute_id,
            "base_seed_address_root": base_seed_address_root,
            "bindings": [
                {
                    "member_ref": binding.member_ref,
                    "wave_instant": binding.wave_instant,
                    "source_section_occurrence_id": (
                        binding.source_section_occurrence_id
                    ),
                    "section_eid": binding.section_eid,
                    "base_seed_address": _legal_address_projection(
                        binding.base_seed_address
                    ),
                    "base_seed_content_root": binding.base_seed_content_root,
                    "base_seed_row_root": binding.base_seed_row_root,
                }
                for binding in bindings
            ],
        },
    )


def _address_is_prefix(prefix: LegalAddress, address: LegalAddress) -> bool:
    if prefix.root != address.root:
        return False
    if prefix.special is not None and prefix.special != address.special:
        return False
    if len(prefix.ordinals) > len(address.ordinals):
        return False
    if address.ordinals[: len(prefix.ordinals)] != prefix.ordinals:
        return False
    return (
        len(prefix.path) <= len(address.path)
        and address.path[: len(prefix.path)] == prefix.path
    )


def _normalize_seed_address(
    address: LegalAddress,
    label_norm: Callable[[str], str] | None,
) -> LegalAddress:
    if label_norm is None:
        return address
    return LegalAddress(
        path=tuple((kind, label_norm(label)) for kind, label in address.path),
        special=address.special,
        ordinals=address.ordinals,
        root=address.root,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GenesisBaseSeedLocusBinding:
    """One genesis member joined to one incumbent timeline base-seed locus."""

    member_ref: str
    wave_instant: str
    source_section_occurrence_id: str
    section_eid: str
    base_seed_address: LegalAddress
    base_seed_content_root: str
    base_seed_row_root: str

    def __post_init__(self) -> None:
        if not _exact_genesis_root(self.member_ref):
            raise ValueError("locus binding member ref must be a sha256 root")
        if type(self.wave_instant) is not str:
            raise TypeError("locus binding wave instant must be text")
        date.fromisoformat(self.wave_instant)
        for name, value in (
            ("source_section_occurrence_id", self.source_section_occurrence_id),
            ("section_eid", self.section_eid),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"locus binding {name} must be non-empty text")
        if type(self.base_seed_address) is not LegalAddress:
            raise TypeError("locus binding requires an exact base-seed address")
        if not _exact_hex_digest(self.base_seed_content_root):
            raise ValueError("locus binding content root must be a hex digest")
        if not _exact_genesis_root(self.base_seed_row_root):
            raise ValueError("locus binding row root must be a sha256 root")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GenesisBaseSeedLocusCrosswalk:
    """Nonauthorizing total crosswalk from genesis members to base-seed loci."""

    profile_id: str
    origin_root: str
    checked_origin_root: str
    fpcp_account_root: str
    member_population_root: str
    base_statute_id: str
    base_seed_address_root: str
    bindings: tuple[GenesisBaseSeedLocusBinding, ...]
    # In-process operands for the conditioned wording receiver; not root fields.
    _condition_origin: CheckedFinlandBaseOrigin | None = field(default=None, repr=False, compare=False)
    _condition_account: "FragmentProgrammeClaimAccount | None" = field(default=None, repr=False, compare=False)
    crosswalk_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.profile_id != FI_GENESIS_BASE_SEED_CROSSWALK_PROFILE_ID:
            raise ValueError("genesis base-seed crosswalk profile")
        for name, value in (
            ("origin_root", self.origin_root),
            ("checked_origin_root", self.checked_origin_root),
            ("fpcp_account_root", self.fpcp_account_root),
            ("member_population_root", self.member_population_root),
            ("base_seed_address_root", self.base_seed_address_root),
        ):
            if not _exact_genesis_root(value):
                raise ValueError(f"crosswalk {name} must be a sha256 root")
        if type(self.base_statute_id) is not str or not self.base_statute_id.strip():
            raise ValueError("crosswalk base statute id must be non-empty text")
        if type(self.bindings) is not tuple or any(
            type(binding) is not GenesisBaseSeedLocusBinding
            for binding in self.bindings
        ):
            raise TypeError("crosswalk bindings must be exact typed carriers")
        object.__setattr__(
            self,
            "crosswalk_root",
            _genesis_base_seed_crosswalk_root(
                origin_root=self.origin_root,
                checked_origin_root=self.checked_origin_root,
                fpcp_account_root=self.fpcp_account_root,
                member_population_root=self.member_population_root,
                base_statute_id=self.base_statute_id,
                base_seed_address_root=self.base_seed_address_root,
                bindings=self.bindings,
            ),
        )


def build_finland_genesis_base_seed_crosswalk(
    origin: "PlannedGenesisOrigin",
    checked_origin: CheckedFinlandBaseOrigin,
    fpcp_account: "FragmentProgrammeClaimAccount",
    *,
    base: "IRStatute",
    source_scope_request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    label_norm: Callable[[str], str] | None = fi_label_norm,
) -> GenesisBaseSeedLocusCrosswalk:
    """Join every admitted genesis member to its incumbent base-seed locus."""
    from lawvm.core.timeline_plan import PlannedGenesisOrigin
    from lawvm.core.timeline_occurrence import (
        _iter_timeline_base_seed_nodes,
        _timeline_base_seed_rows,
        _timeline_input_rows_root,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        MemberCompositionResult,
    )

    if type(origin) is not PlannedGenesisOrigin:
        raise TypeError("crosswalk requires the exact planned genesis origin")
    if type(checked_origin) is not CheckedFinlandBaseOrigin:
        raise TypeError("crosswalk requires the checked original origin")
    if type(fpcp_account) is not FragmentProgrammeClaimAccount:
        raise TypeError("crosswalk requires the exact FCPS account")
    conditioned = bool(checked_origin.source_owned_closure.represented_conditions)
    if conditioned and (composition.fpcp is None or composition.fpcp.account is not fpcp_account):
        raise ValueError("conditioned crosswalk requires this source composition's FCPS account")
    if not check_finland_base_origin(
        source_scope_request,
        composition,
        source_scope,
        checked_origin,
    ):
        raise ValueError(
            "crosswalk checked origin is not the origin derived from the source operands"
        )
    if base.statute_id != checked_origin.work_id:
        raise ValueError("crosswalk base statute differs from the checked origin")
    if origin.programme_reference_root != checked_origin.programme.reference_root:
        raise ValueError("crosswalk origin does not cite the checked programme")
    if checked_origin.programme.fpcp_account_root != fpcp_account.account_root:
        raise ValueError("crosswalk FCPS account differs from the checked programme")
    rederived = plan_finland_genesis_origin(
        checked_origin,
        fpcp_account=fpcp_account,
        branch_id=origin.branch_id,
        policy_id=origin.policy_id,
    )
    if rederived != origin:
        raise ValueError(
            "planned genesis origin is not the origin derived from the checked programme"
        )

    admitted, withheld_refs = genesis_member_temporal_population_from_fpcp(
        fpcp_account
    )
    admitted_member_refs = {binding.member_ref for binding in admitted}
    origin_member_refs = set(origin.member_refs)
    origin_withheld_refs = {
        member.member_ref for member in origin.withheld_members
    }
    if origin_withheld_refs != set(withheld_refs):
        raise ValueError(
            "planned genesis origin withheld population differs from the FCPS account"
        )
    if origin_member_refs != admitted_member_refs | set(withheld_refs):
        raise ValueError(
            "planned genesis origin member population differs from the FCPS account"
        )
    admitted_by_member = {binding.member_ref: binding for binding in admitted}
    withheld_set = set(withheld_refs)
    bundle_by_member = {
        bundle.summary_evidence_root: bundle
        for bundle in fpcp_account.member_bundles
        if bundle.summary_evidence_root is not None
        and bundle.composition_result
        is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
    }
    section_by_occurrence = {
        section.section_occurrence_id: section
        for section in checked_origin.sections
    }
    identifiers_by_occurrence = {
        section.section_occurrence_id: identifiers
        for section, identifiers in zip(
            checked_origin.sections,
            checked_origin.section_identifiers,
            strict=True,
        )
    }
    if len(section_by_occurrence) != len(checked_origin.sections):
        raise ValueError("checked origin section occurrences are not unique")
    wave_by_member = {
        member_ref: wave.instant
        for wave in origin.waves
        for member_ref in wave.member_refs
    }
    eid_entries: dict[str, list[tuple[LegalAddress, IRNode]]] = {}
    for address, node in _iter_timeline_base_seed_nodes(base):
        eid = node.attrs.get("eId")
        if type(eid) is str:
            eid_entries.setdefault(eid, []).append(
                (_normalize_seed_address(address, label_norm), node)
            )

    bindings: list[GenesisBaseSeedLocusBinding] = []
    for member_ref in origin.member_refs:
        if member_ref in withheld_set:
            continue
        wave_instant = wave_by_member.get(member_ref)
        if wave_instant is None:
            raise ValueError("admitted member is not placed in a genesis wave")
        if member_ref not in admitted_by_member:
            raise ValueError("admitted member lacks an FCPS date binding")
        if wave_instant != admitted_by_member[member_ref].calendar_date:
            raise ValueError(
                "genesis wave instant differs from the member's source-owned date"
            )
        bundle = bundle_by_member.get(member_ref)
        if bundle is None:
            raise ValueError("admitted member lacks its FCPS bundle")
        section = section_by_occurrence.get(bundle.source_section_occurrence_id)
        if section is None:
            raise ValueError("FCPS bundle does not name a checked section occurrence")
        entries = eid_entries.get(section.section_eid)
        if entries is None or len(entries) != 1:
            raise ValueError("checked section eId is not unique in the base seed")
        address, node = entries[0]
        if not _checked_section_matches_base_node(
            section,
            identifiers_by_occurrence[bundle.source_section_occurrence_id],
            node,
        ):
            raise ValueError(
                "base-seed section node does not match the checked section"
            )
        content_root = irnode_content_hash(node)
        bindings.append(
            GenesisBaseSeedLocusBinding(
                member_ref=member_ref,
                wave_instant=wave_instant,
                source_section_occurrence_id=bundle.source_section_occurrence_id,
                section_eid=section.section_eid,
                base_seed_address=address,
                base_seed_content_root=content_root,
                base_seed_row_root=_genesis_base_seed_row_root(
                    address,
                    content_root=content_root,
                ),
            )
        )

    if len({binding.section_eid for binding in bindings}) != len(bindings):
        raise ValueError("crosswalk binds one checked section more than once")
    if {binding.section_eid for binding in bindings} != {
        section.section_eid for section in checked_origin.sections
    }:
        raise ValueError("crosswalk does not cover the checked section population")

    rows = _timeline_base_seed_rows(base, label_norm=label_norm)
    return GenesisBaseSeedLocusCrosswalk(
        profile_id=FI_GENESIS_BASE_SEED_CROSSWALK_PROFILE_ID,
        origin_root=origin.origin_root,
        checked_origin_root=checked_origin.origin_root,
        fpcp_account_root=fpcp_account.account_root,
        member_population_root=origin.member_population_root,
        base_statute_id=base.statute_id,
        base_seed_address_root=_timeline_input_rows_root(
            _FI_GENESIS_BASE_SEED_ADDRESS_ROOT_DOMAIN,
            rows,
        ),
        bindings=tuple(bindings),
        _condition_origin=checked_origin if conditioned else None,
        _condition_account=fpcp_account if conditioned else None,
    )


def make_finland_genesis_initial_history(
    origin: "PlannedGenesisOrigin",
    checked_origin: CheckedFinlandBaseOrigin,
    fpcp_account: "FragmentProgrammeClaimAccount",
    crosswalk: GenesisBaseSeedLocusCrosswalk,
    *,
    base: "IRStatute",
    source_scope_request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    label_norm: Callable[[str], str] | None = fi_label_norm,
) -> "GenesisInitialHistory":
    """Build the core genesis initial-history input from checked FI operands."""

    from lawvm.core.timeline_results import (
        GENESIS_INITIAL_HISTORY_PROFILE_ID,
        GenesisInitialHistory,
    )
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        _timeline_base_seed_rows,
        _timeline_input_rows_root,
    )

    if type(crosswalk) is not GenesisBaseSeedLocusCrosswalk:
        raise TypeError("genesis initial history requires the exact crosswalk")
    wave_instant = origin.single_wave_instant()
    if wave_instant is None:
        raise ValueError(
            "genesis initial history requires one wave and no withheld members"
        )
    violations = check_finland_genesis_base_seed_crosswalk(
        crosswalk,
        origin,
        checked_origin,
        fpcp_account,
        base=base,
        source_scope_request=source_scope_request,
        composition=composition,
        source_scope=source_scope,
        label_norm=label_norm,
    )
    if violations:
        raise ValueError(
            "genesis initial history crosswalk failed: " + ",".join(violations)
        )
    rows = _timeline_base_seed_rows(base, label_norm=label_norm)
    address_root = _timeline_input_rows_root(
        _FI_GENESIS_BASE_SEED_ADDRESS_ROOT_DOMAIN,
        rows,
    )
    if crosswalk.base_seed_address_root != address_root:
        raise ValueError(
            "genesis initial history crosswalk does not cover the base seed"
        )
    return GenesisInitialHistory(
        profile_id=GENESIS_INITIAL_HISTORY_PROFILE_ID,
        origin_root=origin.origin_root,
        programme_reference_root=origin.programme_reference_root,
        member_population_root=origin.member_population_root,
        member_refs=origin.member_refs,
        wave_instant=wave_instant,
        branch_id=origin.branch_id,
        applicability_root=origin.applicability_root,
        policy_id=origin.policy_id,
        policy_root=origin.policy_root,
        checked_origin_root=checked_origin.origin_root,
        fpcp_account_root=fpcp_account.account_root,
        crosswalk_root=crosswalk.crosswalk_root,
        base_statute_id=base.statute_id,
        base_seed_address_root=address_root,
        base_seed_address_count=len(rows),
        base_seed_occurrence_roots=tuple(
            timeline_identity_hash(row) for row in rows
        ),
    )


def check_finland_genesis_base_seed_crosswalk(
    crosswalk: GenesisBaseSeedLocusCrosswalk,
    origin: "PlannedGenesisOrigin",
    checked_origin: CheckedFinlandBaseOrigin,
    fpcp_account: "FragmentProgrammeClaimAccount",
    *,
    base: "IRStatute",
    source_scope_request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    source_scope: OriginalSourceScopeComputation,
    label_norm: Callable[[str], str] | None = fi_label_norm,
) -> tuple[str, ...]:
    """Independently recompute the crosswalk's join, coverage and root."""
    from lawvm.core.timeline_plan import PlannedGenesisOrigin
    from lawvm.core.timeline_occurrence import (
        _iter_timeline_base_seed_nodes,
        _timeline_base_seed_rows,
        _timeline_input_rows_root,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
    )

    if type(crosswalk) is not GenesisBaseSeedLocusCrosswalk:
        raise TypeError("crosswalk check requires its exact carrier")
    if type(origin) is not PlannedGenesisOrigin:
        raise TypeError("crosswalk check requires the planned genesis origin")
    if type(checked_origin) is not CheckedFinlandBaseOrigin:
        raise TypeError("crosswalk check requires the checked original origin")
    if type(fpcp_account) is not FragmentProgrammeClaimAccount:
        raise TypeError("crosswalk check requires the exact FCPS account")
    if not check_finland_base_origin(
        source_scope_request,
        composition,
        source_scope,
        checked_origin,
    ):
        return ("checked_origin_not_source_derived",)
    if base.statute_id != checked_origin.work_id:
        raise ValueError("crosswalk base statute differs from the checked origin")

    violations: list[str] = []
    if checked_origin.source_owned_closure.represented_conditions and (
        composition.fpcp is None or composition.fpcp.account is not fpcp_account
        or crosswalk._condition_account is not fpcp_account
        or crosswalk._condition_origin is not checked_origin
    ):
        violations.append("condition_account_custody_mismatch")
    if origin.programme_reference_root != checked_origin.programme.reference_root:
        violations.append("programme_reference_mismatch")
    if checked_origin.programme.fpcp_account_root != fpcp_account.account_root:
        violations.append("fpcp_account_root_mismatch")
    if crosswalk.origin_root != origin.origin_root:
        violations.append("origin_root_mismatch")
    if crosswalk.checked_origin_root != checked_origin.origin_root:
        violations.append("checked_origin_root_mismatch")
    if crosswalk.fpcp_account_root != fpcp_account.account_root:
        violations.append("fpcp_account_root_mismatch")
    if crosswalk.member_population_root != origin.member_population_root:
        violations.append("member_population_root_mismatch")
    if crosswalk.base_statute_id != base.statute_id:
        violations.append("base_statute_id_mismatch")

    admitted, withheld_refs = genesis_member_temporal_population_from_fpcp(
        fpcp_account
    )
    admitted_by_member = {binding.member_ref: binding for binding in admitted}
    withheld_set = set(withheld_refs)
    if withheld_set != {member.member_ref for member in origin.withheld_members}:
        violations.append("withheld_population_mismatch")
    bundle_by_member = {
        bundle.summary_evidence_root: bundle
        for bundle in fpcp_account.member_bundles
        if bundle.summary_evidence_root is not None
    }
    section_by_occurrence = {
        section.section_occurrence_id: section
        for section in checked_origin.sections
    }
    identifiers_by_occurrence = {
        section.section_occurrence_id: identifiers
        for section, identifiers in zip(
            checked_origin.sections,
            checked_origin.section_identifiers,
            strict=True,
        )
    }
    wave_by_member = {
        member_ref: wave.instant
        for wave in origin.waves
        for member_ref in wave.member_refs
    }
    seed_nodes = _iter_timeline_base_seed_nodes(base)
    eid_entries: dict[str, list[tuple[LegalAddress, IRNode]]] = {}
    for address, node in seed_nodes:
        eid = node.attrs.get("eId")
        if type(eid) is str:
            eid_entries.setdefault(eid, []).append(
                (_normalize_seed_address(address, label_norm), node)
            )

    binding_by_member: dict[str, GenesisBaseSeedLocusBinding] = {}
    binding_addresses: list[LegalAddress] = []
    for binding in crosswalk.bindings:
        if binding.member_ref in binding_by_member:
            violations.append(
                f"duplicate_member_binding:{binding.member_ref}"
            )
            continue
        binding_by_member[binding.member_ref] = binding
        binding_addresses.append(binding.base_seed_address)
        if binding.member_ref not in origin.member_refs:
            violations.append(
                f"binding_unknown_member:{binding.member_ref}"
            )
        if wave_by_member.get(binding.member_ref) != binding.wave_instant:
            violations.append(
                f"binding_wave_instant_mismatch:{binding.member_ref}"
            )
        if binding.member_ref in withheld_set:
            violations.append(
                f"withheld_member_has_locus:{binding.member_ref}"
            )
        admitted_binding = admitted_by_member.get(binding.member_ref)
        if admitted_binding is None:
            violations.append(
                f"binding_missing_fpcp_date:{binding.member_ref}"
            )
        elif admitted_binding.calendar_date != binding.wave_instant:
            violations.append(
                f"binding_fpcp_date_disagrees:{binding.member_ref}"
            )
        bundle = bundle_by_member.get(binding.member_ref)
        if bundle is None:
            violations.append(
                f"binding_missing_fpcp_bundle:{binding.member_ref}"
            )
            continue
        section = section_by_occurrence.get(bundle.source_section_occurrence_id)
        if section is None:
            violations.append(
                f"binding_unknown_section_occurrence:{binding.member_ref}"
            )
            continue
        if (
            binding.source_section_occurrence_id
            != bundle.source_section_occurrence_id
            or binding.section_eid != section.section_eid
        ):
            violations.append(
                f"binding_section_identity_mismatch:{binding.member_ref}"
            )
        entries = eid_entries.get(binding.section_eid)
        if entries is None or len(entries) != 1:
            violations.append(
                f"binding_section_eid_not_unique:{binding.section_eid}"
            )
            continue
        address, node = entries[0]
        if not _checked_section_matches_base_node(
            section,
            identifiers_by_occurrence[bundle.source_section_occurrence_id],
            node,
        ):
            violations.append(
                f"binding_section_content_mismatch:{binding.member_ref}"
            )
        if address != binding.base_seed_address:
            violations.append(
                f"binding_address_mismatch:{binding.member_ref}"
            )
        content_root = irnode_content_hash(node)
        if content_root != binding.base_seed_content_root:
            violations.append(
                f"binding_content_root_mismatch:{binding.member_ref}"
            )
        if (
            _genesis_base_seed_row_root(
                address,
                content_root=content_root,
            )
            != binding.base_seed_row_root
        ):
            violations.append(
                f"binding_row_root_mismatch:{binding.member_ref}"
            )

    expected_bound = set(origin.member_refs) - withheld_set
    if set(binding_by_member) != expected_bound:
        violations.append("binding_member_population_not_total")
    if set(admitted_by_member) != expected_bound:
        violations.append("fcps_admitted_member_population_mismatch")
    checked_eids = [section.section_eid for section in checked_origin.sections]
    base_section_eids = {
        eid
        for _address, node in seed_nodes
        if node.kind is IRNodeKind.SECTION
        for eid in (node.attrs.get("eId"),)
        if type(eid) is str
    }
    if (
        len({binding.section_eid for binding in crosswalk.bindings})
        != len(crosswalk.bindings)
        or {binding.section_eid for binding in crosswalk.bindings}
        != set(checked_eids)
        or base_section_eids != set(checked_eids)
    ):
        violations.append("checked_section_coverage_mismatch")

    for index in range(len(binding_addresses)):
        for other_index in range(index + 1, len(binding_addresses)):
            left = binding_addresses[index]
            right = binding_addresses[other_index]
            if left == right:
                violations.append(
                    "binding_address_duplicate:"
                    f"{crosswalk.bindings[index].member_ref}:"
                    f"{crosswalk.bindings[other_index].member_ref}"
                )
            elif _address_is_prefix(left, right) or _address_is_prefix(right, left):
                violations.append(
                    "binding_address_overlap:"
                    f"{crosswalk.bindings[index].member_ref}:"
                    f"{crosswalk.bindings[other_index].member_ref}"
                )

    covered_loci = 0
    for address, node in seed_nodes:
        descendants = tuple(
            bound
            for bound in binding_addresses
            if _address_is_prefix(bound, address)
        )
        ancestors = tuple(
            bound
            for bound in binding_addresses
            if _address_is_prefix(address, bound)
        )
        if len(descendants) > 1:
            violations.append(
                "base_seed_locus_overlap:"
                + "/".join(f"{kind}:{label}" for kind, label in address.path)
            )
            continue
        if node.kind is IRNodeKind.SECTION:
            if address in binding_addresses or len(descendants) == 1:
                covered_loci += 1
                continue
            if ancestors:
                violations.append(
                    "nested_section_unbound:"
                    + "/".join(f"{kind}:{label}" for kind, label in address.path)
                )
                continue
            violations.append(
                "section_locus_uncovered:"
                + "/".join(f"{kind}:{label}" for kind, label in address.path)
            )
            continue
        if descendants or ancestors:
            covered_loci += 1
            continue
        violations.append(
            "base_seed_locus_unclassified:"
            + "/".join(f"{kind}:{label}" for kind, label in address.path)
        )
    if covered_loci == 0:
        violations.append("base_seed_locus_population_empty")

    rows = _timeline_base_seed_rows(base, label_norm=label_norm)
    if crosswalk.base_seed_address_root != _timeline_input_rows_root(
        _FI_GENESIS_BASE_SEED_ADDRESS_ROOT_DOMAIN,
        rows,
    ):
        violations.append("base_seed_address_root_mismatch")
    if crosswalk.crosswalk_root != _genesis_base_seed_crosswalk_root(
        origin_root=crosswalk.origin_root,
        checked_origin_root=crosswalk.checked_origin_root,
        fpcp_account_root=crosswalk.fpcp_account_root,
        member_population_root=crosswalk.member_population_root,
        base_statute_id=crosswalk.base_statute_id,
        base_seed_address_root=crosswalk.base_seed_address_root,
        bindings=crosswalk.bindings,
    ):
        violations.append("crosswalk_root_mismatch")
    return tuple(violations)


FI_GENESIS_BASE_SEED_PROJECTION_PROFILE_ID = (
    "fi.genesis_base_seed_projection_receipt.v1"
)
_FI_GENESIS_BASE_SEED_PROJECTION_DOMAIN = (
    "lawvm.fi.genesis_base_seed_projection_receipt.v1"
)
_FI_GENESIS_BASE_SEED_PROJECTION_RESIDUALS_DOMAIN = (
    "lawvm.fi.genesis_base_seed_projection_residuals.v1"
)


def _genesis_base_seed_projection_receipt_root(
    *,
    origin_root: str,
    crosswalk_root: str,
    base_statute_id: str,
    input_account_root: str,
    base_root: str,
    base_seed_account_root: str,
    base_seed_address_root: str,
    base_seed_address_count: int,
    seeded_occurrence_roots: tuple[str, ...],
    seed_status: str,
    residuals_root: str,
) -> str:
    return leaf_hash(
        _FI_GENESIS_BASE_SEED_PROJECTION_DOMAIN,
        {
            "profile_id": FI_GENESIS_BASE_SEED_PROJECTION_PROFILE_ID,
            "origin_root": origin_root,
            "crosswalk_root": crosswalk_root,
            "base_statute_id": base_statute_id,
            "input_account_root": input_account_root,
            "base_root": base_root,
            "base_seed_account_root": base_seed_account_root,
            "base_seed_address_root": base_seed_address_root,
            "base_seed_address_count": base_seed_address_count,
            "seeded_occurrence_roots": list(seeded_occurrence_roots),
            "seed_status": seed_status,
            "residuals_root": residuals_root,
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GenesisBaseSeedProjectionReceipt:
    """Evidence that the genesis crosswalk and incumbent base seed agree."""

    profile_id: str
    origin_root: str
    crosswalk_root: str
    base_statute_id: str
    input_account_root: str
    base_root: str
    base_seed_account_root: str
    base_seed_address_root: str
    base_seed_address_count: int
    seeded_occurrence_roots: tuple[str, ...]
    seed_status: str
    residuals_root: str
    _condition_crosswalk: GenesisBaseSeedLocusCrosswalk | None = field(default=None, repr=False, compare=False)
    receipt_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.profile_id != FI_GENESIS_BASE_SEED_PROJECTION_PROFILE_ID:
            raise ValueError("genesis base-seed projection profile")
        for name, value in (
            ("origin_root", self.origin_root),
            ("crosswalk_root", self.crosswalk_root),
            ("input_account_root", self.input_account_root),
            ("base_root", self.base_root),
            ("base_seed_account_root", self.base_seed_account_root),
            ("base_seed_address_root", self.base_seed_address_root),
            ("residuals_root", self.residuals_root),
        ):
            if not _exact_genesis_root(value):
                raise ValueError(
                    f"genesis base-seed projection {name} must be a sha256 root"
                )
        if type(self.base_statute_id) is not str or not self.base_statute_id.strip():
            raise ValueError(
                "genesis base-seed projection statute id must be non-empty text"
            )
        if (
            type(self.base_seed_address_count) is not int
            or self.base_seed_address_count < 0
        ):
            raise ValueError(
                "genesis base-seed projection count must be non-negative"
            )
        if self.seed_status not in {"complete", "degraded", "unavailable"}:
            raise ValueError("genesis base-seed projection seed status")
        if type(self.seeded_occurrence_roots) is not tuple or any(
            not _exact_genesis_root(root)
            for root in self.seeded_occurrence_roots
        ):
            raise TypeError(
                "genesis base-seed projection occurrence roots must be exact roots"
            )
        object.__setattr__(
            self,
            "receipt_root",
            _genesis_base_seed_projection_receipt_root(
                origin_root=self.origin_root,
                crosswalk_root=self.crosswalk_root,
                base_statute_id=self.base_statute_id,
                input_account_root=self.input_account_root,
                base_root=self.base_root,
                base_seed_account_root=self.base_seed_account_root,
                base_seed_address_root=self.base_seed_address_root,
                base_seed_address_count=self.base_seed_address_count,
                seeded_occurrence_roots=self.seeded_occurrence_roots,
                seed_status=self.seed_status,
                residuals_root=self.residuals_root,
            ),
        )


def build_finland_genesis_base_seed_projection_receipt(
    crosswalk: GenesisBaseSeedLocusCrosswalk,
    *,
    base: "IRStatute",
    base_seed_account: "TimelineBaseSeedAccount",
) -> GenesisBaseSeedProjectionReceipt:
    """Bind the crosswalk to the incumbent timeline base-seed account."""
    from lawvm.core.timeline_results import TimelineBaseSeedAccount

    if type(crosswalk) is not GenesisBaseSeedLocusCrosswalk:
        raise TypeError("projection receipt requires the exact crosswalk")
    if type(base_seed_account) is not TimelineBaseSeedAccount:
        raise TypeError(
            "projection receipt requires the exact base-seed account"
        )
    if crosswalk.base_statute_id != base_seed_account.base_statute_id:
        raise ValueError("crosswalk and base-seed account name different statutes")
    if (
        crosswalk.base_seed_address_root
        != base_seed_account.seeded_address_root
    ):
        raise ValueError("crosswalk address root differs from the base-seed account")
    expected_base_root, expected_title_root, expected_supplements_root = (
        _expected_base_seed_statute_roots(base)
    )
    if base_seed_account.base_root != expected_base_root:
        raise ValueError("base-seed account base root differs from the statute")
    if base_seed_account.title_root != expected_title_root:
        raise ValueError("base-seed account title root differs from the statute")
    if base_seed_account.supplements_root != expected_supplements_root:
        raise ValueError(
            "base-seed account supplements root differs from the statute"
        )
    residuals_root = leaf_hash(
        _FI_GENESIS_BASE_SEED_PROJECTION_RESIDUALS_DOMAIN,
        [residual.to_wire() for residual in base_seed_account.residuals],
    )
    return GenesisBaseSeedProjectionReceipt(
        profile_id=FI_GENESIS_BASE_SEED_PROJECTION_PROFILE_ID,
        origin_root=crosswalk.origin_root,
        crosswalk_root=crosswalk.crosswalk_root,
        base_statute_id=crosswalk.base_statute_id,
        input_account_root=base_seed_account.input_account_root,
        base_root=base_seed_account.base_root,
        base_seed_account_root=base_seed_account.account_root,
        base_seed_address_root=crosswalk.base_seed_address_root,
        base_seed_address_count=base_seed_account.seeded_address_count,
        seeded_occurrence_roots=base_seed_account.seeded_occurrence_roots,
        seed_status=base_seed_account.seed_status,
        residuals_root=residuals_root,
        _condition_crosswalk=crosswalk if crosswalk._condition_account is not None else None,
    )


def check_finland_genesis_base_seed_projection_receipt(
    receipt: GenesisBaseSeedProjectionReceipt,
    crosswalk: GenesisBaseSeedLocusCrosswalk,
    *,
    base: "IRStatute",
    base_seed_account: "TimelineBaseSeedAccount",
    label_norm: Callable[[str], str] | None = fi_label_norm,
) -> tuple[str, ...]:
    """Recompute the projection receipt from the base and incumbent account."""
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        _timeline_base_seed_rows,
        _timeline_input_rows_root,
    )
    from lawvm.core.timeline_results import TimelineBaseSeedAccount

    if type(receipt) is not GenesisBaseSeedProjectionReceipt:
        raise TypeError("projection check requires its exact receipt")
    if type(crosswalk) is not GenesisBaseSeedLocusCrosswalk:
        raise TypeError("projection check requires the exact crosswalk")
    if type(base_seed_account) is not TimelineBaseSeedAccount:
        raise TypeError(
            "projection check requires the exact base-seed account"
        )

    violations: list[str] = []
    if crosswalk._condition_account is not None and receipt._condition_crosswalk is not crosswalk:
        violations.append("condition_crosswalk_custody_mismatch")
    if receipt.origin_root != crosswalk.origin_root:
        violations.append("receipt_origin_root_mismatch")
    if receipt.crosswalk_root != crosswalk.crosswalk_root:
        violations.append("receipt_crosswalk_root_mismatch")
    if receipt.base_statute_id != base.statute_id:
        violations.append("receipt_base_statute_id_mismatch")
    if receipt.base_statute_id != base_seed_account.base_statute_id:
        violations.append("account_base_statute_id_mismatch")
    if receipt.base_seed_account_root != base_seed_account.account_root:
        violations.append("receipt_base_seed_account_root_mismatch")
    if receipt.input_account_root != base_seed_account.input_account_root:
        violations.append("receipt_input_account_root_mismatch")
    if receipt.base_root != base_seed_account.base_root:
        violations.append("receipt_base_root_mismatch")
    residuals_root = leaf_hash(
        _FI_GENESIS_BASE_SEED_PROJECTION_RESIDUALS_DOMAIN,
        [residual.to_wire() for residual in base_seed_account.residuals],
    )
    if receipt.seed_status != base_seed_account.seed_status:
        violations.append("receipt_seed_status_mismatch")
    if receipt.residuals_root != residuals_root:
        violations.append("receipt_residuals_root_mismatch")

    expected_base_root, expected_title_root, expected_supplements_root = (
        _expected_base_seed_statute_roots(base)
    )
    if base_seed_account.base_root != expected_base_root:
        violations.append("account_base_root_mismatch")
    if base_seed_account.title_root != expected_title_root:
        violations.append("account_title_root_mismatch")
    if base_seed_account.supplements_root != expected_supplements_root:
        violations.append("account_supplements_root_mismatch")

    rows = _timeline_base_seed_rows(base, label_norm=label_norm)
    expected_address_root = _timeline_input_rows_root(
        _FI_GENESIS_BASE_SEED_ADDRESS_ROOT_DOMAIN,
        rows,
    )
    expected_occurrence_roots = tuple(
        timeline_identity_hash(row) for row in rows
    )
    if base_seed_account.seeded_address_root != expected_address_root:
        violations.append("account_seeded_address_root_mismatch")
    if base_seed_account.seeded_address_count != len(rows):
        violations.append("account_seeded_address_count_mismatch")
    if base_seed_account.seeded_occurrence_roots != expected_occurrence_roots:
        violations.append("account_seeded_occurrence_roots_mismatch")
    if crosswalk.base_seed_address_root != expected_address_root:
        violations.append("crosswalk_address_root_mismatch")
    if receipt.base_seed_address_root != expected_address_root:
        violations.append("receipt_address_root_mismatch")
    if receipt.base_seed_address_count != len(rows):
        violations.append("receipt_address_count_mismatch")
    if receipt.seeded_occurrence_roots != expected_occurrence_roots:
        violations.append("receipt_occurrence_roots_mismatch")
    if receipt.receipt_root != _genesis_base_seed_projection_receipt_root(
        origin_root=receipt.origin_root,
        crosswalk_root=receipt.crosswalk_root,
        base_statute_id=receipt.base_statute_id,
        input_account_root=receipt.input_account_root,
        base_root=receipt.base_root,
        base_seed_account_root=receipt.base_seed_account_root,
        base_seed_address_root=receipt.base_seed_address_root,
        base_seed_address_count=receipt.base_seed_address_count,
        seeded_occurrence_roots=receipt.seeded_occurrence_roots,
        seed_status=receipt.seed_status,
        residuals_root=receipt.residuals_root,
    ):
        violations.append("receipt_root_mismatch")
    return tuple(violations)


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
    received: _UnvalidatedBaseOriginReceipt,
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


def _owned_whole_work_genesis_request(
    *,
    work_id: str,
    payload: bytes,
    source_universe: OriginalEnactmentUniverse | None,
    plain_direct_section_content_profile_id: str | None,
) -> "FinlandEnactmentGenesisRequest":
    """Build the one genesis request an owned original is received through.

    The work id and bytes are inputs. A universe is a candidate population
    for ``select_original_enactment_sources``. The horizon is original
    enactment only when that selector produces one revision for this work
    and the selected digest equals the payload digest. That is the only
    path that mints selected uses. No universe, a refused selection, or a
    different digest stays unresolved, keeps an owned-byte binding, and
    does not mint ``FinlandSelectedBaseSourceUse``. This does not register
    a statute and does not mint a checked origin. An unresolved horizon
    does not withhold section consumption.

    This builder is shared by the composition that cites the programme and by
    the pre-attempt scope receiver below, so both read one request population.
    """

    from lawvm.finland.base_source_set import (
        BaseSourceHorizon,
        BaseSourceRole,
        FinlandBaseSourceReadBinding,
        compute_finland_base_source_set,
        make_base_source_set_request,
        make_selected_base_source_use,
    )
    from lawvm.finland.enactment_genesis.request import (
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
        make_enactment_genesis_request,
    )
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
    return make_enactment_genesis_request(
        tip_pin=_OWNED_ORIGINAL_TIP_PIN,
        base_source_set=base_source_set,
        exact_source_topology=topology,
        plain_direct_section_content_profile_id=(
            plain_direct_section_content_profile_id
            if plain_direct_section_content_profile_id is not None
            else FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
        ),
    )


def receive_owned_whole_work_original_scope(
    *,
    work_id: str,
    payload: bytes,
    source_universe: OriginalEnactmentUniverse | None = None,
    plain_direct_section_content_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Receive the owned original's section scope without the programme join.

    ``compose_owned_whole_work_original`` runs the same genesis request through
    ``compute_finland_body_fragment_composition``, whose original receiver is
    this same ``consume_whole_work_original`` call. This entry states only what
    that receiver states about the original: whether every original section is
    placed and contributed, or the typed reason it withholds.

    The returned receipt therefore carries no source-owned closure, sentence-3
    observation, programme citation, qualified regime, or checked origin: those
    are composition products. It is a source-scope admission fact, not the
    composition receipt, and it mints no cut and no legal answer.
    """
    from lawvm.finland.enactment_genesis.compute import (
        compute_finland_enactment_genesis,
    )

    request = _owned_whole_work_genesis_request(
        work_id=work_id,
        payload=payload,
        source_universe=source_universe,
        plain_direct_section_content_profile_id=plain_direct_section_content_profile_id,
    )
    return consume_whole_work_original(compute_finland_enactment_genesis(request))


def compose_owned_whole_work_original(
    *,
    work_id: str,
    payload: bytes,
    source_universe: OriginalEnactmentUniverse | None = None,
    plain_direct_section_content_profile_id: str | None = None,
) -> WholeWorkOriginalConsumption:
    """Receive one original from owned bytes through the programme join.

    The section-scope verdict is the one
    ``receive_owned_whole_work_original_scope`` reports; this entry adds the
    programme citation and source-owned closure the composition establishes.
    """
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        compute_finland_body_fragment_composition,
    )

    request = _owned_whole_work_genesis_request(
        work_id=work_id,
        payload=payload,
        source_universe=source_universe,
        plain_direct_section_content_profile_id=plain_direct_section_content_profile_id,
    )
    composition = compute_finland_body_fragment_composition(request)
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
