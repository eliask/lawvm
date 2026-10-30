"""Sibling membership for plain sections the leaf-paragraph bank does not emit.

Built only by ``project_unsupported_section`` over plain ``unsupported_shape``
section occurrences. Admitted only when the checked inline, multi-paragraph,
and operative-table contributions together account for every such section.
Operative-table cells stay on ``fi.original_grant_parameter_grid.v1``; this
membership records the section, not a second cell population. A later-amendment
digest is not read as original content. A missing family withholds the join.
"""

from dataclasses import dataclass

from lawvm.finland.enactment_genesis.account import (
    PlainSectionContentAccount,
    PlainSectionContentDispositionKind,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    POSITIVE_ELEMENT_NAMESPACES,
    SECTION_LOCAL_NAME,
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.substrate.roots import leaf_hash, seq_root

_GRANT_GRID_GRAMMAR_ID = "fi.original_grant_parameter_grid.v1"
_INLINE_FAMILY_ID = "fi_content_inline_preserved_paragraph_v0"
_EXCLUSION_FAMILY_ID = "fi_content_multi_paragraph_subsection_v0"
_TABLE_FAMILY_ID = "fi_content_operative_table_v0"
_REQUIRED_FAMILIES = frozenset(
    {
        _INLINE_FAMILY_ID,
        _EXCLUSION_FAMILY_ID,
        _TABLE_FAMILY_ID,
    }
)


@dataclass(frozen=True, slots=True)
class OriginalContentSectionMember:
    """One unsupported plain section accounted by an existing content family.

    ``cell_population`` is always absent. Table cells are not copied here.
    """

    revision_id: str
    section_eid: str
    section_occurrence_id: str
    family_id: str
    anchor_occurrence_id: str
    cell_binding_grammar: str | None

    def __post_init__(self) -> None:
        if hasattr(self, "cells"):
            raise ValueError("original content membership carries no cell population")


@dataclass(frozen=True, slots=True)
class OriginalContentMembership:
    """Admitted full-original section membership. Not a plain-bank row."""

    members: tuple[OriginalContentSectionMember, ...]
    population_root: str


def _syntax_covers_section(occurrence, by_id, units) -> bool:
    """False when the frozen syntax does not contain this section subtree."""
    if occurrence.syntax_unit_id not in units:
        return False
    for child_id in occurrence.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None or not _syntax_covers_section(child, by_id, units):
            return False
    return True


def _grant_grid_section_eids() -> frozenset[str]:
    """Section ids the existing grant-grid grammar already binds. Not cells."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        _GRANT_GRID_GRAMMAR,
        _GRID_MANIFESTS,
    )

    if _GRANT_GRID_GRAMMAR != _GRANT_GRID_GRAMMAR_ID:
        return frozenset()
    return frozenset(row.section_eid for row in _GRID_MANIFESTS)


def _member_leaf(row: OriginalContentSectionMember) -> str:
    return leaf_hash(
        "fi.enactment_genesis.original_content_section_member.v1",
        {
            "revision_id": row.revision_id,
            "section_eid": row.section_eid,
            "section_occurrence_id": row.section_occurrence_id,
            "family_id": row.family_id,
            "anchor_occurrence_id": row.anchor_occurrence_id,
            "cell_binding_grammar": row.cell_binding_grammar,
            "cell_population": None,
        },
    )


def population_root_for(
    members: tuple[OriginalContentSectionMember, ...],
) -> str:
    ordered = tuple(
        sorted(
            members,
            key=lambda row: (
                row.revision_id,
                row.section_eid,
                row.section_occurrence_id,
            ),
        )
    )
    return seq_root(
        "fi.enactment_genesis.full_original_content_population.v1",
        tuple(_member_leaf(row) for row in ordered),
    )


def _member_from_projection(
    *,
    revision_id: str,
    section_eid: str,
    projection,
    grid_eids: frozenset[str],
) -> OriginalContentSectionMember | None:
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
        return OriginalContentSectionMember(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=inline.section_occurrence_id,
            family_id=_INLINE_FAMILY_ID,
            anchor_occurrence_id=inline.paragraph_occurrence_id,
            cell_binding_grammar=None,
        )
    exclusion = projection.exclusion
    if (
        projection.terminal is ProjectedSectionTerminal.EXCLUSION
        and exclusion is not None
        and exclusion_contribution_is_checked(exclusion)
    ):
        return OriginalContentSectionMember(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=exclusion.section_occurrence_id,
            family_id=_EXCLUSION_FAMILY_ID,
            anchor_occurrence_id=exclusion.subsection_occurrence_id,
            cell_binding_grammar=None,
        )
    table = projection.table
    if (
        projection.terminal is ProjectedSectionTerminal.TABLE
        and table is not None
        and table_contribution_is_checked(table)
        and section_eid in grid_eids
    ):
        # Section membership only. The grant grid already binds the cells.
        return OriginalContentSectionMember(
            revision_id=revision_id,
            section_eid=section_eid,
            section_occurrence_id=table.section_occurrence_id,
            family_id=_TABLE_FAMILY_ID,
            anchor_occurrence_id=table.table_occurrence_id,
            cell_binding_grammar=_GRANT_GRID_GRAMMAR_ID,
        )
    return None


def admit_original_content_membership(
    request: FinlandEnactmentGenesisRequest,
    plain_section_content: PlainSectionContentAccount,
) -> OriginalContentMembership | None:
    """Admit the join, or withhold it when any required family is missing.

    Later-amendment revisions are skipped, so amendment bytes do not replace
    original section membership. The join is not a partial family set.
    """
    later_digests = set(request.base_source_set.request.later_amendment_digests)
    unsupported = {
        (row.revision_id, row.occurrence_id)
        for row in plain_section_content.dispositions
        if row.disposition_kind is PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
    }
    bindings = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }
    plain_eids = {
        row.source_section_eid for row in plain_section_content.contributions
    }
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        project_unsupported_section,
    )

    grid_eids = _grant_grid_section_eids()
    members: list[OriginalContentSectionMember] = []
    required_keys: list[tuple[str, str]] = []

    def _unsupported_sections(attempt) -> tuple:
        found = []
        for occurrence in attempt.occurrences:
            if occurrence.local_name != SECTION_LOCAL_NAME:
                continue
            if occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES:
                continue
            key = (attempt.revision_id, occurrence.occurrence_id)
            if key in unsupported:
                found.append(occurrence)
        return tuple(found)

    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        sections = _unsupported_sections(attempt)
        if not sections:
            continue
        binding = bindings.get(attempt.revision_id)
        if (
            binding is None
            or binding.syntax is None
            or binding.owned_bytes_digest in later_digests
        ):
            if binding is not None and binding.owned_bytes_digest in later_digests:
                continue
            required_keys.extend(
                (attempt.revision_id, occurrence.occurrence_id) for occurrence in sections
            )
            continue
        units = index_syntax_units(binding.syntax)
        by_id = {row.occurrence_id: row for row in attempt.occurrences}
        for occurrence in sections:
            key = (attempt.revision_id, occurrence.occurrence_id)
            required_keys.append(key)
            if occurrence.source_eid is None or occurrence.source_eid in plain_eids:
                continue
            if not _syntax_covers_section(occurrence, by_id, units):
                continue
            projection = project_unsupported_section(
                section_eid=occurrence.source_eid,
                section=occurrence,
                by_id=by_id,
                units=units,
                blocked=False,
            )
            member = _member_from_projection(
                revision_id=attempt.revision_id,
                section_eid=occurrence.source_eid,
                projection=projection,
                grid_eids=grid_eids,
            )
            if member is not None:
                members.append(member)
    if len(members) != len(required_keys):
        return None
    if {(row.revision_id, row.section_occurrence_id) for row in members} != set(
        required_keys
    ):
        return None
    if {row.family_id for row in members} != _REQUIRED_FAMILIES:
        return None
    if any(row.section_eid in plain_eids for row in members):
        return None
    ordered = tuple(
        sorted(
            members,
            key=lambda row: (
                row.revision_id,
                row.section_eid,
                row.section_occurrence_id,
            ),
        )
    )
    return OriginalContentMembership(
        members=ordered,
        population_root=population_root_for(ordered),
    )


def full_original_content_population_root(
    request: FinlandEnactmentGenesisRequest,
    plain_section_content: PlainSectionContentAccount,
) -> str | None:
    membership = admit_original_content_membership(request, plain_section_content)
    if membership is None:
        return None
    return membership.population_root


def membership_structure_holds(
    request: FinlandEnactmentGenesisRequest,
    plain_section_content: PlainSectionContentAccount,
    membership: OriginalContentMembership | None,
) -> bool:
    """Structural gate. Does not admit a partial family set or copy cells."""
    if membership is None:
        return True
    if membership.population_root != population_root_for(membership.members):
        return False
    if {row.family_id for row in membership.members} != _REQUIRED_FAMILIES:
        return False
    plain_eids = {
        row.source_section_eid for row in plain_section_content.contributions
    }
    if any(row.section_eid in plain_eids for row in membership.members):
        return False
    later_digests = set(request.base_source_set.request.later_amendment_digests)
    bindings = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }
    unsupported = {
        (row.revision_id, row.occurrence_id)
        for row in plain_section_content.dispositions
        if row.disposition_kind is PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
    }
    for row in membership.members:
        if hasattr(row, "cells"):
            return False
        binding = bindings.get(row.revision_id)
        if binding is None or binding.owned_bytes_digest in later_digests:
            return False
        if (row.revision_id, row.section_occurrence_id) not in unsupported:
            return False
        if row.family_id == _TABLE_FAMILY_ID:
            if row.cell_binding_grammar != _GRANT_GRID_GRAMMAR_ID:
                return False
            if row.section_eid not in _grant_grid_section_eids():
                return False
        elif row.cell_binding_grammar is not None:
            return False
        if row.family_id not in _REQUIRED_FAMILIES:
            return False
    return True
