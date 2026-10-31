"""Whole-work programme receiver for one checked original.

The receiver reads the genesis computation the programme already holds.
It returns that original's legal content and structural placement, or
withholds the original. It does not change ``OBSERVATION_ONLY``, set
``full_work_checked_origin``, or mint ``CheckedFinlandBaseOrigin``.

Owned bytes are not original-enactment source selection. The join leaves
the base-source-set horizon unresolved unless
``select_original_enactment_sources`` produces one revision for this work
and that revision's digest equals the payload digest. A bare digest does
not name the horizon. Process does not supply a universe.

A checked inline, list, or table contribution stays on the section. The
joined string is the reading witness. Completeness is the source's own
plain and unsupported sections. A source that lacks one content family is
not incomplete for that reason alone. A section that the existing
projectors cannot check is a missing contribution.

Original sections are admitted only from a revision whose elaborated
source occurrence is already legal content for that role, compartment,
and occurrence. An evidence-only revision stays on the ledger. Its
section text is not original content. A legal attachment or another
body role on its own revision still is.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.ir_helpers import irnode_to_text
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverse,
)
from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FinlandEnactmentGenesisComputation,
    PlainSectionContentDispositionKind,
    SourceOccurrenceTerminal,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    POSITIVE_ELEMENT_NAMESPACES,
    SECTION_LOCAL_NAME,
    index_syntax_units,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ExclusionListContribution,
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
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


@dataclass(frozen=True, slots=True)
class ConsumedOriginalSection:
    """One original section the programme received.

    ``contribution`` is the checked inline, list, or table. A plain section
    has none. ``content_text`` repeats that contribution as a reading
    witness and is not a second structure. A table witness follows the
    prose siblings' content-child order around the cells.
    """

    revision_id: str
    section_eid: str
    section_occurrence_id: str
    placement_parent_occurrence_id: str | None
    family_id: str
    content_text: str
    contribution: OriginalSectionContribution | None
    content_root: str

    def __post_init__(self) -> None:
        witness = _reading_witness(self.contribution)
        if self.contribution is not None and self.family_id != self.contribution.family_id:
            raise ValueError("original section family does not join its contribution")
        if witness is not None and witness != self.content_text:
            raise ValueError("original section text does not join its contribution")


@dataclass(frozen=True, slots=True)
class WholeWorkOriginalConsumption:
    """Programme receipt of one original. Not a checked-origin mint."""

    status: WholeWorkOriginalConsumptionStatus
    work_id: str
    full_work_claim: EnactmentGenesisFullWorkClaim
    sections: tuple[ConsumedOriginalSection, ...]
    withhold_reason: WholeWorkOriginalWithholdReason | None

    def __post_init__(self) -> None:
        if hasattr(self, "full_work_checked_origin"):
            raise ValueError("full_work_checked_origin is not this receipt")
        if self.status is WholeWorkOriginalConsumptionStatus.CONSUMED:
            if self.withhold_reason is not None or not self.sections:
                raise ValueError("a consumed original has sections and no withhold reason")
        elif self.sections or self.withhold_reason is None:
            raise ValueError("a withheld original has a reason and no sections")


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
) -> WholeWorkOriginalConsumption:
    """Receive the original the genesis programme names.

    The observation claim is copied and left unchanged. A produced
    observation with a missing section contribution is withheld here.
    Evidence-only revisions remain accounted and are not admitted.
    """

    from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        project_unsupported_section,
    )

    request = computation.request
    claim = computation.account.full_work_claim
    if computation.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED)
    if check_finland_enactment_genesis(request, computation):
        return _withheld(request.work_id, claim, WholeWorkOriginalWithholdReason.CHECK_REFUSED)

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
    collected: list[ConsumedOriginalSection] = []
    seen: set[tuple[str, str]] = set()
    admitted_eids: set[str] = set()

    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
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
            plain_row = plain_by_occurrence.get(key)
            if plain_row is not None:
                text = " ".join(irnode_to_text(plain_row.section_value).split())
                section = _section(
                    revision_id=attempt.revision_id,
                    section_eid=plain_row.source_section_eid,
                    section_occurrence_id=occurrence.occurrence_id,
                    parent_occurrence_id=occurrence.parent_occurrence_id,
                    family_id=plain_row.profile_id,
                    content_text=text,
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
                projection = project_unsupported_section(
                    section_eid=occurrence.source_eid,
                    section=occurrence,
                    by_id=by_id,
                    units=units,
                    blocked=False,
                )
                projected = _projected_section(
                    revision_id=attempt.revision_id,
                    section_eid=occurrence.source_eid,
                    section_occurrence_id=occurrence.occurrence_id,
                    parent_occurrence_id=occurrence.parent_occurrence_id,
                    projection=projection,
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
            collected.append(section)

    if not collected:
        return _withheld(
            request.work_id,
            claim,
            WholeWorkOriginalWithholdReason.NO_ORIGINAL_SECTIONS,
        )
    ordered = tuple(
        sorted(
            collected,
            key=lambda row: (row.revision_id, row.section_eid, row.section_occurrence_id),
        )
    )
    return WholeWorkOriginalConsumption(
        status=WholeWorkOriginalConsumptionStatus.CONSUMED,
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
        status=WholeWorkOriginalConsumptionStatus.WITHHELD,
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


def _section(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    family_id: str,
    content_text: str,
    contribution: OriginalSectionContribution | None = None,
) -> ConsumedOriginalSection:
    return ConsumedOriginalSection(
        revision_id=revision_id,
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        placement_parent_occurrence_id=parent_occurrence_id,
        family_id=family_id,
        content_text=content_text,
        contribution=contribution,
        content_root=leaf_hash(
            "fi.whole_work_original.section_content.v2",
            {
                "revision_id": revision_id,
                "section_eid": section_eid,
                "section_occurrence_id": section_occurrence_id,
                "placement_parent_occurrence_id": parent_occurrence_id,
                "family_id": family_id,
                "content_text": content_text,
                "contribution": _contribution_wire(contribution),
            },
        ),
    )


def _projected_section(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    projection,
) -> ConsumedOriginalSection | None:
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ProjectedSectionTerminal,
        exclusion_contribution_is_checked,
        inline_contribution_is_checked,
        table_contribution_is_checked,
    )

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
            family_id=inline.family_id,
            content_text="".join(span.text for span in inline.spans),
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
            family_id=exclusion.family_id,
            content_text="\n".join(parts),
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
            family_id=table.family_id,
            content_text=content_text,
            contribution=table,
        )
    return None


_OWNED_ORIGINAL_TIP_PIN = "fi.whole_work_original.owned_bytes.v1"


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
    return composition.whole_work_original
