"""diff — canonical SurfaceClause serialization + the parser differential harness.

The forcing function for the rewrite. A new recognizer family is "correct" only
when ``compare_surface_parsers(text, surface_parse, candidate)`` reports no delta
across the characterization golden corpus. This is the gate the old
fallback-and-regex lane never had.

What it normalizes away vs. what it compares:
  * AWAY: Python object identity, the ``SurfaceWitness`` wrapper object, and any
    ledger scratch — none of which is part of the observable contract.
  * COMPARES: the ENTIRE frozen model — verb-group order + verb codes, every node
    field, witness ``rule_id`` + ``source_span``, ``source_text`` and
    ``consumed_count``. We diff the whole model, not a hand-picked subset, so the
    field most likely to silently diverge (``consumed_count`` — see the contract)
    can never slip through an omission.

The canonical form is produced by explicit per-type wire builders (enums rendered
as ``Type.NAME`` and tuples as lists) leaving a JSON-safe value comparable with
``==`` and writable to the golden.

See ``notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md`` for the contract this
harness enforces.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from lawvm.contracts import WireValue
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.johtolause.surface_model import (
    SurfaceBackRef,
    SurfaceClause,
    SurfaceCrossVerbMoveTail,
    SurfaceDescendantCoordination,
    SurfaceHeadingPlacement,
    SurfaceInsertion,
    SurfaceMetaClause,
    SurfaceMoveTail,
    SurfaceNode,
    SurfaceRelabelFromContext,
    SurfaceRenumberTail,
    SurfaceScopeBlock,
    SurfaceSubRef,
    SurfaceTargetRef,
    SurfaceTargetVersionBinding,
    SurfaceTextAmend,
    SurfaceValiotsikkoRef,
    SurfaceVerbGroup,
    SurfaceWitness,
)

# A surface parser conforms to the contract entry point:
#   parse(tokens, jolloin_renumber_pairs=...) -> SurfaceClause
SurfaceParser = Callable[..., SurfaceClause]

# ---------------------------------------------------------------------------
# Explicit wire builders (no dataclasses.asdict / fields probing).
# ---------------------------------------------------------------------------


def _surface_witness_wire(
    witness: SurfaceWitness | None,
    *,
    omit_witness: bool,
) -> dict[str, object] | None:
    if witness is None:
        return None
    payload: dict[str, object] = {
        "rule_id": witness.rule_id,
        "source_span": witness.source_span,
    }
    if omit_witness:
        return None
    return payload


def _dotted_coordinate_wire(
    coordinate: DottedProvisionCoordinate | None,
) -> dict[str, object] | None:
    if coordinate is None:
        return None
    return {"parts": coordinate.parts}


def _surface_sub_ref_wire(
    sub: SurfaceSubRef,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    return {
        "momentti": sub.momentti,
        "item": sub.item,
        "subitem": sub.subitem,
        "facet": sub.facet,
        "special": sub.special,
        "dotted_coordinate": _dotted_coordinate_wire(sub.dotted_coordinate),
        "momentti_suffix": sub.momentti_suffix,
    }


def _surface_target_ref_wire(
    node: SurfaceTargetRef,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "kind": node.kind,
        "label": node.label,
        "chapter": node.chapter,
        "part": node.part,
        "sub_refs": [
            _surface_sub_ref_wire(sub, omit_witness=omit_witness)
            for sub in node.sub_refs
        ],
        "notes": node.notes,
        "move_clause_target_unit_kind": node.move_clause_target_unit_kind,
        "is_exception": node.is_exception,
        "renumber_dest": node.renumber_dest,
        "renumber_dest_chapter": node.renumber_dest_chapter,
        "renumber_dest_part": node.renumber_dest_part,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_scope_block_wire(
    node: SurfaceScopeBlock,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "scope_kind": node.scope_kind,
        "scope_label": node.scope_label,
        "targets": [
            surface_node_wire_dict(child, omit_witness=omit_witness)
            for child in node.targets
        ],
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_insertion_wire(
    node: SurfaceInsertion,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "kind": node.kind,
        "label": node.label,
        "chapter": node.chapter,
        "part": node.part,
        "sub_target": (
            None
            if node.sub_target is None
            else _surface_sub_ref_wire(node.sub_target, omit_witness=omit_witness)
        ),
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_back_ref_wire(
    node: SurfaceBackRef,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "referent_type": node.referent_type,
        "sub_refs": [
            _surface_sub_ref_wire(sub, omit_witness=omit_witness)
            for sub in node.sub_refs
        ],
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_heading_placement_wire(
    node: SurfaceHeadingPlacement,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "target_section": node.target_section,
        "heading_text": node.heading_text,
        "chapter": node.chapter,
        "part": node.part,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_move_tail_wire(
    node: SurfaceMoveTail,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "destination_chapter": node.destination_chapter,
        "destination_part": node.destination_part,
        "move_clause_target_unit_kind": node.move_clause_target_unit_kind,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_renumber_tail_wire(
    node: SurfaceRenumberTail,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {"new_label": node.new_label}
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_meta_clause_wire(
    node: SurfaceMetaClause,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "kind": node.kind,
        "text": node.text,
        "scope": node.scope,
        "temporal_shape": node.temporal_shape,
        "effective_date": node.effective_date,
        "target_instrument_id": node.target_instrument_id,
        "target_instrument_version_ids": node.target_instrument_version_ids,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_text_amend_wire(
    node: SurfaceTextAmend,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "target": (
            None
            if node.target is None
            else _surface_target_ref_wire(node.target, omit_witness=omit_witness)
        ),
        "old_text": node.old_text,
        "new_text": node.new_text,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_target_version_binding_wire(
    node: SurfaceTargetVersionBinding,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "target_labels": node.target_labels,
        "cited_statute_id": node.cited_statute_id,
        "language": node.language,
        "construction": node.construction,
    }
    if node.target_subsection_labels:
        payload["target_subsection_labels"] = node.target_subsection_labels
    if len(node.cited_statute_chain) > 1:
        payload["cited_statute_chain"] = node.cited_statute_chain
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_valiotsikko_ref_wire(
    node: SurfaceValiotsikkoRef,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {}
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_cross_verb_move_tail_wire(
    node: SurfaceCrossVerbMoveTail,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "source_section_label": node.source_section_label,
        "destination_chapter": node.destination_chapter,
        "destination_part": node.destination_part,
        "move_clause_target_unit_kind": node.move_clause_target_unit_kind,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_relabel_from_context_wire(
    node: SurfaceRelabelFromContext,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "destination_label": node.destination_label,
        "destination_chapter": node.destination_chapter,
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def _surface_descendant_coordination_wire(
    node: SurfaceDescendantCoordination,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "base": _surface_target_ref_wire(node.base, omit_witness=omit_witness),
        "arms": [
            _surface_sub_ref_wire(sub, omit_witness=omit_witness) for sub in node.arms
        ],
    }
    if not omit_witness:
        payload["witness"] = _surface_witness_wire(node.witness, omit_witness=False)
    return payload


def surface_node_wire_dict(
    node: SurfaceNode,
    *,
    omit_witness: bool = False,
) -> dict[str, object]:
    """Return an explicit wire dict for one surface node."""

    if isinstance(node, SurfaceTargetRef):
        return _surface_target_ref_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceScopeBlock):
        return _surface_scope_block_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceInsertion):
        return _surface_insertion_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceBackRef):
        return _surface_back_ref_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceHeadingPlacement):
        return _surface_heading_placement_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceMoveTail):
        return _surface_move_tail_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceRenumberTail):
        return _surface_renumber_tail_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceMetaClause):
        return _surface_meta_clause_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceTextAmend):
        return _surface_text_amend_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceValiotsikkoRef):
        return _surface_valiotsikko_ref_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceCrossVerbMoveTail):
        return _surface_cross_verb_move_tail_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceRelabelFromContext):
        return _surface_relabel_from_context_wire(node, omit_witness=omit_witness)
    if isinstance(node, SurfaceDescendantCoordination):
        return _surface_descendant_coordination_wire(node, omit_witness=omit_witness)
    raise TypeError(f"unsupported surface node type: {type(node).__name__}")


def _surface_verb_group_wire(
    group: SurfaceVerbGroup,
    *,
    omit_witness: bool,
) -> dict[str, object]:
    return {
        "verb": group.verb,
        "nodes": [
            surface_node_wire_dict(node, omit_witness=omit_witness)
            for node in group.nodes
        ],
    }


def surface_clause_wire_dict(
    model: SurfaceClause,
    *,
    omit_witness: bool = False,
) -> dict[str, object]:
    """Return an explicit wire dict for a parsed surface clause."""

    return {
        "verb_groups": [
            _surface_verb_group_wire(group, omit_witness=omit_witness)
            for group in model.verb_groups
        ],
        "meta_clauses": [
            _surface_meta_clause_wire(clause, omit_witness=omit_witness)
            for clause in model.meta_clauses
        ],
        "text_amend_clauses": [
            _surface_text_amend_wire(clause, omit_witness=omit_witness)
            for clause in model.text_amend_clauses
        ],
        "target_version_bindings": [
            _surface_target_version_binding_wire(binding, omit_witness=omit_witness)
            for binding in model.target_version_bindings
        ],
        "source_text": model.source_text,
        "consumed_count": model.consumed_count,
    }


# ---------------------------------------------------------------------------
# Canonicalization.
# ---------------------------------------------------------------------------
def _jsonify(obj: Any) -> WireValue:
    if isinstance(obj, Enum):
        return f"{type(obj).__name__}.{obj.name}"
    if isinstance(obj, dict):
        if not all(isinstance(key, str) for key in obj):
            raise TypeError("surface model canonical keys must be strings")
        return {k: _jsonify(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonify(x) for x in obj]
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    raise TypeError(
        "surface model canonical value is not wire-compatible: "
        f"{type(obj).__name__}"
    )


def canonicalize_surface_model(model: SurfaceClause) -> dict[str, WireValue]:
    """A JSON-safe, identity-free canonical form of a parsed clause.

    Captures the entire frozen model so a differential compares the full
    observable contract, not a subset that silently omits the field that
    diverged. Enums become ``Type.NAME`` and tuples become lists, so the result
    is comparable with ``==`` and serializable for the golden.
    """
    canonical = _jsonify(surface_clause_wire_dict(model))
    if not isinstance(canonical, dict):
        raise TypeError("surface model canonical form must be a mapping")
    return canonical


# ---------------------------------------------------------------------------
# Delta report.
# ---------------------------------------------------------------------------
@dataclass
class ParserDeltaReport:
    """The structural difference between two canonical models.

    ``deltas`` is a sorted list of ``path: a != b`` strings (empty == identical).
    """

    deltas: list[str] = field(default_factory=list)

    @property
    def equal(self) -> bool:
        return not self.deltas

    def summary(self, limit: int = 20) -> str:
        if self.equal:
            return "no delta"
        head = self.deltas[:limit]
        body = "\n".join(f"  {d}" for d in head)
        more = len(self.deltas) - len(head)
        if more > 0:
            body += f"\n  … (+{more} more)"
        return f"{len(self.deltas)} delta(s):\n{body}"


def _diff(path: str, a: Any, b: Any, out: list[str]) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}.{k}: <absent> != {b[k]!r}")
            elif k not in b:
                out.append(f"{path}.{k}: {a[k]!r} != <absent>")
            else:
                _diff(f"{path}.{k}", a[k], b[k], out)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} != {len(b)}")
        for i in range(min(len(a), len(b))):
            _diff(f"{path}[{i}]", a[i], b[i], out)
        return
    if a != b:
        out.append(f"{path}: {a!r} != {b!r}")


def compare_canonical(
    a: Mapping[str, WireValue],
    b: Mapping[str, WireValue],
) -> ParserDeltaReport:
    out: list[str] = []
    _diff("model", a, b, out)
    return ParserDeltaReport(deltas=out)


def compare_surface_models(a: SurfaceClause, b: SurfaceClause) -> ParserDeltaReport:
    return compare_canonical(canonicalize_surface_model(a), canonicalize_surface_model(b))


def _is_witness_span_delta(delta: str) -> bool:
    """True iff a delta line is *only* a differing witness ``source_span`` endpoint.

    Shape: ``model.verb_groups[2].nodes[5].witness.source_span[1]: 115 != 109``.
    Such a delta means the two models attribute the same text to nodes with a
    different per-node span boundary — replay-neutral when every other field
    (labels, kinds, sub_targets, rule_ids, verb-group structure, consumed_count,
    source_text) is identical.
    """
    return ".witness.source_span" in delta and " != " in delta


def compare_surface_models_structural(a: SurfaceClause, b: SurfaceClause) -> ParserDeltaReport:
    """Like :func:`compare_surface_models` but tolerant of *purely* witness
    ``source_span`` endpoint differences.

    Returns a report whose ``deltas`` exclude witness-span-only lines; if the two
    models differ ONLY in witness spans, the returned report has ``equal == True``.
    Use this to certify replay-neutral span-attribution differences as owned (see
    the ``witness_span_normalized`` census class). All structural fields must
    still match exactly for the result to be equal.
    """
    full = compare_surface_models(a, b)
    if full.equal:
        return full
    structural = [d for d in full.deltas if not _is_witness_span_delta(d)]
    return ParserDeltaReport(deltas=structural)


# ---------------------------------------------------------------------------
# Running a candidate parser on equal footing with the authority.
# ---------------------------------------------------------------------------
def parse_text_with(text: str, parser: SurfaceParser) -> SurfaceClause:
    """Build the filtered token stream the contract requires, then run ``parser``.

    Mirrors ``api.parse_clause``'s front matter (``tokenize`` ->
    ``apply_annotations_with_jolloin_pairs``) and passes ``jolloin_renumber_pairs``
    exactly as the authoritative path does, so a candidate recognizer is driven
    over real corpus text on identical footing with ``surface_parse.parse``.
    """
    from lawvm.finland.johtolause.lexer import tokenize
    from lawvm.finland.johtolause.scan import apply_annotations_with_jolloin_pairs

    raw = tokenize(text)
    tokens, jolloin = apply_annotations_with_jolloin_pairs(raw)
    return parser(tokens, jolloin_renumber_pairs=jolloin if jolloin else None)


def compare_surface_parsers(
    text: str, parse_a: SurfaceParser, parse_b: SurfaceParser
) -> ParserDeltaReport:
    """Run two parsers over the same filtered tokens; diff their canonical models.

    Both parsers receive the identical token stream, so ``source_text``
    (reconstructed from filtered tokens) matches by construction and any delta is
    a genuine parser disagreement.
    """
    a = parse_text_with(text, parse_a)
    b = parse_text_with(text, parse_b)
    return compare_surface_models(a, b)
