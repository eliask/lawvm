"""Checked inline ownership for source-scope atoms.

Two disjoint owners contribute here:

* ``plain_contribution`` — the existing ``PlainSectionContentAccount`` owns the
  section and has already built its typed subsection value.
* ``rich_section`` — ``read_rich_section_source`` owns a section the plain bank
  does not emit.

A binding is admitted only when the atom text equals the complete checked span
or heading. The binding stores contribution-relative source offsets separately
from whole-atom offsets. No partial span is consumed. A surface condition
does not establish temporal or genesis-grouping irrelevance.
"""

from dataclasses import dataclass, replace

from lawvm.finland.enactment_genesis.account import PlainSectionContentAccount
from lawvm.finland.enactment_genesis.account import PlainSectionContentContribution
from lawvm.finland.enactment_genesis.account import FinlandEnactmentGenesisComputation
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    AtomDispositionRow,
    CoverageAtom,
)
from lawvm.finland.enactment_genesis.original_section_construction import (
    read_rich_section_source,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    POSITIVE_ELEMENT_NAMESPACES,
    SECTION_LOCAL_NAME,
    index_syntax_units,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandSourceTopologyAttempt,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
)
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.original_enactment_source_completeness.content_families import (
    InlinePreservedParagraphContribution,
    SourceSpanRole,
    SourceTextSpan,
    inline_from_subsection,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest


_BINDING_DOMAIN = "fi.fpcp.inline_source_binding.v1"
_EVIDENCE_DOMAIN = "fi.fpcp.inline_source_scope.v1"
_RICH_OWNER_DOMAIN = "fi.fpcp.rich_inline_source_owner.v1"
_HEADING_OWNER = "section_heading"
_PLAIN_OWNER = "plain_contribution"
_RICH_OWNER = "rich_section"


@dataclass(frozen=True, slots=True)
class _SourceScopeOwner:
    revision_id: str
    section_eid: str
    section_occurrence_id: str
    family_id: str
    spans: tuple[SourceTextSpan, ...]
    owner_kind: str
    owner_root: str
    heading_unit_id: str | None


@dataclass(frozen=True, slots=True)
class _AttemptIndex:
    attempt: FinlandSourceTopologyAttempt
    by_id: dict[str, FinlandSourceStructuralOccurrence]
    units: dict[str, FinlandFrozenSyntaxUnit]


@dataclass(frozen=True, slots=True)
class InlineSourceBinding:
    """One complete atom bound to one checked inline owner."""

    revision_id: str
    section_eid: str
    section_occurrence_id: str
    family_id: str
    owner_kind: str
    owner_root: str
    owner_role: str
    atom_id: str
    unit_id: str
    channel: str
    source_span_start: int
    source_span_end: int
    atom_span_start: int
    atom_span_end: int
    text: str
    binding_root: str


@dataclass(frozen=True, slots=True)
class InlineSourceEvidence:
    """The complete binding population for one FPCP account."""

    bindings: tuple[InlineSourceBinding, ...]
    evidence_root: str


def _binding_root(
    *,
    revision_id: str,
    section_eid: str,
    section_occurrence_id: str,
    family_id: str,
    owner_kind: str,
    owner_root: str,
    owner_role: str,
    atom_id: str,
    unit_id: str,
    channel: str,
    source_span_start: int,
    source_span_end: int,
    atom_span_start: int,
    atom_span_end: int,
    text: str,
) -> str:
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "revision_id": revision_id,
            "section_eid": section_eid,
            "section_occurrence_id": section_occurrence_id,
            "family_id": family_id,
            "owner_kind": owner_kind,
            "owner_root": owner_root,
            "owner_role": owner_role,
            "atom_id": atom_id,
            "unit_id": unit_id,
            "channel": channel,
            "source_span_start": source_span_start,
            "source_span_end": source_span_end,
            "atom_span_start": atom_span_start,
            "atom_span_end": atom_span_end,
            "text": text,
        },
    )


def _evidence_root(bindings: tuple[InlineSourceBinding, ...]) -> str:
    return leaf_hash(
        _EVIDENCE_DOMAIN,
        {"binding_roots": tuple(binding.binding_root for binding in bindings)},
    )


def _mapped_plain_occurrences(
    plain: PlainSectionContentAccount,
) -> dict[str, frozenset[str]]:
    mapped: dict[str, set[str]] = {}
    for row in plain.mappings:
        if row.contribution_key is None:
            continue
        mapped.setdefault(row.contribution_key, set()).add(row.source_occurrence_id)
    return {key: frozenset(values) for key, values in mapped.items()}


def _plain_contributions_by_slot(
    plain: PlainSectionContentAccount,
) -> dict[tuple[str, str], PlainSectionContentContribution]:
    """Index plain ownership by the exact revision and section occurrence."""
    by_slot: dict[tuple[str, str], PlainSectionContentContribution] = {}
    for row in plain.contributions:
        slot = (row.revision_id, row.source_section_occurrence_id)
        previous = by_slot.get(slot)
        if previous is not None and previous != row:
            raise ValueError("plain section contributions have conflicting source slots")
        by_slot[slot] = row
    return by_slot


def _attempt_indices(
    request: FinlandEnactmentGenesisRequest,
) -> tuple[_AttemptIndex, ...]:
    bindings = {
        row.revision_id: row for row in request.revision_syntax_bindings
    }
    rows: list[_AttemptIndex] = []
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        binding = bindings.get(attempt.revision_id)
        if binding is None or binding.syntax is None:
            continue
        units = index_syntax_units(binding.syntax)
        by_id = {row.occurrence_id: row for row in attempt.occurrences}
        rows.append(_AttemptIndex(attempt, by_id, units))
    return tuple(rows)


def _plain_inline_owners(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[_SourceScopeOwner, ...]:
    """Only sections the plain bank already owns. Never mixed with rich."""
    plain = genesis.elaboration.account.plain_section_content
    plain_by_slot = _plain_contributions_by_slot(plain)
    mapped = _mapped_plain_occurrences(plain)
    owners: list[_SourceScopeOwner] = []
    for index in _attempt_indices(request):
        for occurrence in index.attempt.occurrences:
            if (
                occurrence.local_name != SECTION_LOCAL_NAME
                or occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
                or occurrence.source_eid is None
            ):
                continue
            plain_row = plain_by_slot.get(
                (index.attempt.revision_id, occurrence.occurrence_id)
            )
            if plain_row is None:
                continue
            allowed = (
                mapped[plain_row.contribution_key]
                if plain_row.contribution_key in mapped
                else frozenset()
            )
            for child_id in occurrence.ordered_child_ids:
                child = index.by_id.get(child_id)
                if child is None or child.local_name != "subsection":
                    continue
                inline = inline_from_subsection(
                    section_eid=occurrence.source_eid,
                    section_occurrence_id=occurrence.occurrence_id,
                    sub_occ=child,
                    by_id=index.by_id,
                    units=index.units,
                )
                if (
                    inline is not None
                    and inline.paragraph_occurrence_id in allowed
                ):
                    owners.append(
                        _SourceScopeOwner(
                            revision_id=index.attempt.revision_id,
                            section_eid=occurrence.source_eid,
                            section_occurrence_id=inline.section_occurrence_id,
                            family_id=inline.family_id,
                            spans=inline.spans,
                            owner_kind=_PLAIN_OWNER,
                            owner_root=plain_row.content_value_root,
                            heading_unit_id=None,
                        )
                    )
    return tuple(owners)


def _rich_inline_owners(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[_SourceScopeOwner, ...]:
    """Only sections the plain bank does not own. Never mixed with plain."""
    plain_by_slot = _plain_contributions_by_slot(
        genesis.elaboration.account.plain_section_content
    )
    owners: list[_SourceScopeOwner] = []
    for index in _attempt_indices(request):
        for occurrence in index.attempt.occurrences:
            if (
                occurrence.local_name != SECTION_LOCAL_NAME
                or occurrence.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
                or occurrence.source_eid is None
                or (
                    index.attempt.revision_id,
                    occurrence.occurrence_id,
                ) in plain_by_slot
            ):
                continue
            source = read_rich_section_source(
                section=occurrence,
                by_id=index.by_id,
                units=index.units,
            )
            if (
                source is None
                or type(source.contribution)
                is not InlinePreservedParagraphContribution
            ):
                continue
            heading = index.by_id.get(source.frame.heading_occurrence_id)
            owner_root = leaf_hash(
                _RICH_OWNER_DOMAIN,
                {
                    "section_eid": occurrence.source_eid,
                    "section_occurrence_id": source.contribution.section_occurrence_id,
                    "family_id": source.contribution.family_id,
                },
            )
            owners.append(
                _SourceScopeOwner(
                    revision_id=index.attempt.revision_id,
                    section_eid=occurrence.source_eid,
                    section_occurrence_id=source.contribution.section_occurrence_id,
                    family_id=source.contribution.family_id,
                    spans=source.contribution.spans,
                    owner_kind=_RICH_OWNER,
                    owner_root=owner_root,
                    heading_unit_id=(
                        None if heading is None else heading.syntax_unit_id
                    ),
                )
            )
    return tuple(owners)




def _build_evidence(
    request: FinlandEnactmentGenesisRequest,
    owners: tuple[_SourceScopeOwner, ...],
) -> tuple[InlineSourceBinding, ...]:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        CoverageChannel,
        _atom_text,
        reconstruct_coverage_atoms,
    )

    atoms = reconstruct_coverage_atoms(request)
    atom_by_slot = {
        (atom.revision_id, atom.unit_id, str(atom.channel)): atom
        for atom in atoms
    }
    bindings: dict[str, InlineSourceBinding] = {}
    for owner in owners:
        for span in owner.spans:
            if span.role is SourceSpanRole.TAIL:
                channel = CoverageChannel.ELEMENT_TAIL
                owner_role = "inline_tail"
            elif span.role in (
                SourceSpanRole.HOST_TEXT,
                SourceSpanRole.INLINE,
            ):
                channel = CoverageChannel.ELEMENT_TEXT
                owner_role = (
                    "inline_term"
                    if span.role is SourceSpanRole.INLINE
                    else "inline_host"
                )
            else:
                continue
            atom = atom_by_slot.get(
                (owner.revision_id, span.syntax_unit_id, str(channel))
            )
            if atom is None:
                continue
            text = _atom_text(request, atom)
            if text != span.text:
                continue
            binding = _make_binding(
                atom=atom,
                owner=owner,
                owner_role=owner_role,
                channel=str(channel),
                source_span_start=span.char_start,
                source_span_end=span.char_end,
                text=text,
            )
            _add_binding(bindings, binding)
        if owner.heading_unit_id is None:
            continue
        heading_atom = atom_by_slot.get(
            (
                owner.revision_id,
                owner.heading_unit_id,
                str(CoverageChannel.ELEMENT_TEXT),
            )
        )
        if heading_atom is None or heading_atom.section_eid != owner.section_eid:
            continue
        text = _atom_text(request, heading_atom)
        if not text:
            continue
        binding = _make_binding(
            atom=heading_atom,
            owner=owner,
            owner_role=_HEADING_OWNER,
            channel=str(CoverageChannel.ELEMENT_TEXT),
            source_span_start=0,
            source_span_end=len(text),
            text=text,
        )
        _add_binding(bindings, binding)
    return tuple(
        sorted(
            bindings.values(),
            key=lambda row: (
                row.revision_id,
                row.section_eid,
                row.atom_id,
            ),
        )
    )


def _make_binding(
    *,
    atom: CoverageAtom,
    owner: _SourceScopeOwner,
    owner_role: str,
    channel: str,
    source_span_start: int,
    source_span_end: int,
    text: str,
) -> InlineSourceBinding:
    return InlineSourceBinding(
        revision_id=atom.revision_id,
        section_eid=owner.section_eid,
        section_occurrence_id=owner.section_occurrence_id,
        family_id=owner.family_id,
        owner_kind=owner.owner_kind,
        owner_root=owner.owner_root,
        owner_role=owner_role,
        atom_id=atom.atom_id,
        unit_id=atom.unit_id,
        channel=channel,
        source_span_start=source_span_start,
        source_span_end=source_span_end,
        atom_span_start=0,
        atom_span_end=len(text),
        text=text,
        binding_root=_binding_root(
            revision_id=atom.revision_id,
            section_eid=owner.section_eid,
            section_occurrence_id=owner.section_occurrence_id,
            family_id=owner.family_id,
            owner_kind=owner.owner_kind,
            owner_root=owner.owner_root,
            owner_role=owner_role,
            atom_id=atom.atom_id,
            unit_id=atom.unit_id,
            channel=channel,
            source_span_start=source_span_start,
            source_span_end=source_span_end,
            atom_span_start=0,
            atom_span_end=len(text),
            text=text,
        ),
    )


def _add_binding(
    bindings: dict[str, InlineSourceBinding],
    binding: InlineSourceBinding,
) -> None:
    previous = bindings.get(binding.atom_id)
    if previous is not None and previous != binding:
        raise ValueError("inline source scope has conflicting atom bindings")
    bindings[binding.atom_id] = binding


def produce_plain_inline_source_scope_evidence(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> InlineSourceEvidence:
    bindings = _build_evidence(
        request, _plain_inline_owners(request, genesis)
    )
    return InlineSourceEvidence(bindings, _evidence_root(bindings))


def produce_rich_inline_source_scope_evidence(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> InlineSourceEvidence:
    bindings = _build_evidence(
        request, _rich_inline_owners(request, genesis)
    )
    return InlineSourceEvidence(bindings, _evidence_root(bindings))


def produce_inline_source_scope_evidence(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> InlineSourceEvidence:
    bindings = _build_evidence(
        request,
        _plain_inline_owners(request, genesis)
        + _rich_inline_owners(request, genesis),
    )
    return InlineSourceEvidence(bindings, _evidence_root(bindings))


def inline_section_owner_roots(
    evidence: InlineSourceEvidence,
) -> dict[tuple[str, str], str]:
    """One owner root per section. Plain and rich sections cannot collide."""
    roots: dict[tuple[str, str], str] = {}
    for binding in evidence.bindings:
        key = (binding.revision_id, binding.section_eid)
        previous = roots.get(key)
        if previous is not None and previous != binding.owner_root:
            raise ValueError("inline source scope has conflicting section owners")
        roots[key] = binding.owner_root
    return roots


def apply_inline_source_scope_overlay(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    evidence: InlineSourceEvidence,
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
            or row.disposition not in (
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
        elif row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION:
            if _first_cue_hit(row.atom_id, text) is None:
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
            )
        )
    return rows
