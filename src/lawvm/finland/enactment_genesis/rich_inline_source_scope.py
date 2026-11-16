"""Checked inline ownership for source-scope atoms outside the plain overlay.

The plain-section source-scope overlay consumes an atom only when the source
scope itself labels it as legal contribution. Inline ``<i>`` content and a
rich section frame are owned by the checked inline contribution instead, so
their text/tail atoms can reach the same no-cue/no-meta lemmas without
pretending the source-scope owner classified them.

This module records only exact span/atom bindings. An atom whose text is not
the complete checked span is not bound and stays residual. The sec_6
``edellyttäen`` condition is deliberately not bound: it is a real condition,
not an inline ownership defect.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from lawvm.finland.enactment_genesis.account import PlainSectionContentAccount
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    POSITIVE_ELEMENT_NAMESPACES,
    SECTION_LOCAL_NAME,
    index_syntax_units,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    InlinePreservedParagraphContribution,
    SourceSpanRole,
    inline_from_subsection,
)
from lawvm.finland.enactment_genesis.original_section_construction import (
    read_rich_section_source,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.account import (
        FinlandEnactmentGenesisComputation,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        AtomDispositionRow,
        CoverageAtom,
    )
    from lawvm.finland.enactment_genesis.request import (
        FinlandEnactmentGenesisRequest,
    )


_BINDING_DOMAIN = "fi.fpcp.rich_inline_source_binding.v1"
_EVIDENCE_DOMAIN = "fi.fpcp.rich_inline_source_scope.v1"
_SECTION_DOMAIN = "fi.fpcp.rich_inline_source_section.v1"
_HEADING_OWNER = "section_heading"


@dataclass(frozen=True, slots=True)
class RichInlineSourceBinding:
    """One checked contribution span bound to one complete coverage atom."""

    revision_id: str
    section_eid: str
    section_occurrence_id: str
    family_id: str
    owner_role: str
    atom_id: str
    unit_id: str
    channel: str
    span_start: int
    span_end: int
    binding_root: str


@dataclass(frozen=True, slots=True)
class RichInlineSourceEvidence:
    """The complete binding population for one FPCP account."""

    bindings: tuple[RichInlineSourceBinding, ...]
    evidence_root: str


def _binding_root(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    family_id: str,
    owner_role: str,
    atom_id: str,
    unit_id: str,
    channel: str,
    span_start: int,
    span_end: int,
) -> str:
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "revision_id": revision_id,
            "section_eid": section_eid,
            "section_occurrence_id": section_occurrence_id,
            "family_id": family_id,
            "owner_role": owner_role,
            "atom_id": atom_id,
            "unit_id": unit_id,
            "channel": channel,
            "span_start": span_start,
            "span_end": span_end,
        },
    )


def _evidence_root(bindings: tuple[RichInlineSourceBinding, ...]) -> str:
    return leaf_hash(
        _EVIDENCE_DOMAIN,
        {"binding_roots": tuple(binding.binding_root for binding in bindings)},
    )


def rich_inline_section_roots(
    evidence: RichInlineSourceEvidence,
) -> dict[tuple[str, str], str]:
    """One section root per rich section, bound only to its checked atoms."""
    by_section: dict[tuple[str, str], list[str]] = {}
    for binding in evidence.bindings:
        by_section.setdefault(
            (binding.revision_id, binding.section_eid), []
        ).append(binding.binding_root)
    return {
        key: leaf_hash(
            _SECTION_DOMAIN,
            {
                "revision_id": key[0],
                "section_eid": key[1],
                "binding_roots": tuple(binding_roots),
            },
        )
        for key, binding_roots in sorted(by_section.items())
    }


def _mapped_plain_occurrences(
    plain: PlainSectionContentAccount,
) -> dict[str, frozenset[str]]:
    mapped: dict[str, set[str]] = {}
    for row in plain.mappings:
        if row.contribution_key is None:
            continue
        mapped.setdefault(row.contribution_key, set()).add(row.source_occurrence_id)
    return {key: frozenset(values) for key, values in mapped.items()}


def _inline_contributions(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[tuple[str, InlinePreservedParagraphContribution, str | None], ...]:
    """Return section eId, checked inline contribution, and rich heading unit."""
    plain = genesis.elaboration.account.plain_section_content
    plain_by_eid = {row.source_section_eid: row for row in plain.contributions}
    mapped = _mapped_plain_occurrences(plain)
    bindings = {
        row.revision_id: row for row in request.revision_syntax_bindings
    }
    found: list[
        tuple[str, InlinePreservedParagraphContribution, str | None]
    ] = []
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        binding = bindings.get(attempt.revision_id)
        if binding is None or binding.syntax is None:
            continue
        units = index_syntax_units(binding.syntax)
        by_id = {row.occurrence_id: row for row in attempt.occurrences}
        for occurrence in attempt.occurrences:
            if (
                occurrence.local_name != SECTION_LOCAL_NAME
                or occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
                or occurrence.source_eid is None
            ):
                continue
            section_eid = occurrence.source_eid
            plain_row = plain_by_eid.get(section_eid)
            if plain_row is not None:
                allowed = mapped.get(plain_row.contribution_key, frozenset())
                for child_id in occurrence.ordered_child_ids:
                    child = by_id.get(child_id)
                    if child is None or child.local_name != "subsection":
                        continue
                    inline = inline_from_subsection(
                        section_eid=section_eid,
                        section_occurrence_id=occurrence.occurrence_id,
                        sub_occ=child,
                        by_id=by_id,
                        units=units,
                    )
                    if (
                        inline is not None
                        and inline.paragraph_occurrence_id in allowed
                    ):
                        found.append((section_eid, inline, None))
                continue
            source = read_rich_section_source(
                section=occurrence,
                by_id=by_id,
                units=units,
            )
            if source is None or type(source.contribution) is not InlinePreservedParagraphContribution:
                continue
            heading = by_id.get(source.frame.heading_occurrence_id)
            found.append(
                (
                    section_eid,
                    source.contribution,
                    None if heading is None else heading.syntax_unit_id,
                )
            )
    return tuple(found)


def produce_rich_inline_source_scope_evidence(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> RichInlineSourceEvidence:
    """Bind only complete checked inline/frame atoms. No partial-span claim."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        CoverageChannel,
        _atom_text,
        reconstruct_coverage_atoms,
    )

    atoms = reconstruct_coverage_atoms(request)
    atom_by_slot = {
        (atom.unit_id, str(atom.channel)): atom for atom in atoms
    }
    bindings: dict[str, RichInlineSourceBinding] = {}
    for section_eid, contribution, heading_unit_id in _inline_contributions(
        request, genesis
    ):
        for span in contribution.spans:
            if span.role is SourceSpanRole.TAIL:
                channel = CoverageChannel.ELEMENT_TAIL
                owner_role = "inline_tail"
            elif span.role in (SourceSpanRole.HOST_TEXT, SourceSpanRole.INLINE):
                channel = CoverageChannel.ELEMENT_TEXT
                owner_role = (
                    "inline_term"
                    if span.role is SourceSpanRole.INLINE
                    else "inline_host"
                )
            else:
                continue
            atom = atom_by_slot.get((span.syntax_unit_id, str(channel)))
            if atom is None or _atom_text(request, atom) != span.text:
                continue
            binding = RichInlineSourceBinding(
                revision_id=atom.revision_id,
                section_eid=section_eid,
                section_occurrence_id=contribution.section_occurrence_id,
                family_id=contribution.family_id,
                owner_role=owner_role,
                atom_id=atom.atom_id,
                unit_id=atom.unit_id,
                channel=str(channel),
                span_start=span.char_start,
                span_end=span.char_end,
                binding_root=_binding_root(
                    revision_id=atom.revision_id,
                    section_eid=section_eid,
                    section_occurrence_id=contribution.section_occurrence_id,
                    family_id=contribution.family_id,
                    owner_role=owner_role,
                    atom_id=atom.atom_id,
                    unit_id=atom.unit_id,
                    channel=str(channel),
                    span_start=span.char_start,
                    span_end=span.char_end,
                ),
            )
            previous = bindings.get(atom.atom_id)
            if previous is not None and previous != binding:
                raise ValueError(
                    "rich inline source scope has conflicting atom bindings"
                )
            bindings[atom.atom_id] = binding
        if heading_unit_id is not None:
            heading_atom = atom_by_slot.get(
                (heading_unit_id, str(CoverageChannel.ELEMENT_TEXT))
            )
            if heading_atom is None or heading_atom.section_eid != section_eid:
                continue
            text = _atom_text(request, heading_atom)
            if not text:
                continue
            binding = RichInlineSourceBinding(
                revision_id=heading_atom.revision_id,
                section_eid=section_eid,
                section_occurrence_id=contribution.section_occurrence_id,
                family_id=contribution.family_id,
                owner_role=_HEADING_OWNER,
                atom_id=heading_atom.atom_id,
                unit_id=heading_atom.unit_id,
                channel=str(CoverageChannel.ELEMENT_TEXT),
                span_start=0,
                span_end=len(text),
                binding_root=_binding_root(
                    revision_id=heading_atom.revision_id,
                    section_eid=section_eid,
                    section_occurrence_id=contribution.section_occurrence_id,
                    family_id=contribution.family_id,
                    owner_role=_HEADING_OWNER,
                    atom_id=heading_atom.atom_id,
                    unit_id=heading_atom.unit_id,
                    channel=str(CoverageChannel.ELEMENT_TEXT),
                    span_start=0,
                    span_end=len(text),
                ),
            )
            previous = bindings.get(heading_atom.atom_id)
            if previous is not None and previous != binding:
                raise ValueError(
                    "rich inline source scope has conflicting heading bindings"
                )
            bindings[heading_atom.atom_id] = binding
    ordered = tuple(
        sorted(
            bindings.values(),
            key=lambda row: (
                row.revision_id,
                row.section_eid,
                row.atom_id,
            ),
        )
    )
    return RichInlineSourceEvidence(
        bindings=ordered,
        evidence_root=_evidence_root(ordered),
    )


def apply_rich_inline_source_scope_overlay(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    evidence: RichInlineSourceEvidence,
) -> list[AtomDispositionRow]:
    """Dispose only bound atoms under the existing no-cue/no-meta lemmas."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1,
        FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1,
        FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        TEMPORAL_APPLICABILITY_POPULATION,
        AtomDispositionKind,
        _atom_text,
        _first_cue_hit,
        _observe_meta_clauses,
        atom_disposition_witness_root_for,
    )

    binding_by_atom = {row.atom_id: row for row in evidence.bindings}
    atom_by_id = {atom.atom_id: atom for atom in atoms}
    rows: list[AtomDispositionRow] = []
    for row in baseline_rows:
        atom = atom_by_id.get(row.atom_id)
        binding = binding_by_atom.get(row.atom_id)
        if (
            atom is None
            or binding is None
            or row.disposition
            not in (
                AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                AtomDispositionKind.RESIDUAL_UNCONSUMED,
            )
            or row.residual_id is not None
        ):
            rows.append(row)
            continue
        if binding.section_eid != atom.section_eid:
            rows.append(row)
            continue
        text = _atom_text(request, atom)
        rule_id: str | None = None
        if binding.owner_role == _HEADING_OWNER:
            rule_id = FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1
        elif row.relation_id == TEMPORAL_APPLICABILITY_POPULATION:
            if not _observe_meta_clauses(text):
                rule_id = FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1
        elif (
            row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
            and _first_cue_hit(row.atom_id, text) is None
        ):
            rule_id = FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1
        if rule_id is None:
            rows.append(row)
            continue
        witness = atom_disposition_witness_root_for(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            irrelevance_rule_id=rule_id,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
        )
        rows.append(
            replace(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=rule_id,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
                witness_root=witness,
                retained_classification=None,
            )
        )
    return rows
