"""lawvm dump — inspect pipeline state at a named stage.

Named stages (MIGRATION_SPEC.md appendix):
  parse      Base statute XML → structured tree view
  extract    Johtolause → raw PEG ops (pre-repair)
  normalize  Raw ops → repaired ops (post-repair functions)
  apply      Final replayed state (full pipeline)

Usage:
    lawvm dump <statute_id>                              # FI final replayed body text; UK source parse
    lawvm dump <statute_id> --after parse                # base statute structure
    lawvm dump <statute_id> --after extract --source <amendment_id>
    lawvm dump <statute_id> --after normalize --source <amendment_id>
    lawvm dump <statute_id> --after apply                # same as default
    lawvm dump <statute_id> --address "section:12"       # filter to one provision
    lawvm dump <statute_id> --after extract --source 2017/794 --address "section:9a"
"""
import re
import sys
from typing import TYPE_CHECKING, Any, TypedDict, cast

from lxml import etree

from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import canonical_structural_label
from lawvm.finland.metadata import _normalize_johtolause_verbs, get_johtolause
from lawvm.finland.normalize import parse_ops_fallback_heuristic
from lawvm.finland.ops import AmendmentOp
from lawvm.finland.scope import assign_chapter_scope_from_johtolause as _assign_chapter_scope_from_johtolause
from lawvm.finland.xml_statute import XMLStatute
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest, call_replay_xml
from lawvm.finland.citation_routing import OP_KEYWORDS
from lawvm.finland.fallback_op_ids import stamp_fallback_op_ids
from lawvm.finland.johtolause import extract_legal_ops as extract_johtolause_legal_ops
from lawvm.finland.johtolause.diagnostics import extract_ops_diagnostic
from lawvm.finland.ops import classify_legal_operation_conversion_skip
from lawvm.tools.pit_projection import comparison_ir_for_pit
from lawvm.finland.statute import ReplayState
from lawvm.core.clause_ast import (
    ClauseAST, VerbGroup, ScopedBlock, RefAmend, TextAmend, LabelAmend, MetaClause,
)

if TYPE_CHECKING:
    from lawvm.core.ir import IRStatute
    from lawvm.core.timeline_results import (
        TimelineAbsenceAdmissionContext,
        TimelineRequiredEffectInfluenceAccount,
    )

# ---------------------------------------------------------------------------
# ClauseAST formatter
# ---------------------------------------------------------------------------

def _format_clause_ast(ast: ClauseAST) -> str:
    """Return a readable indented-tree string for a ClauseAST."""
    lines = []

    def _addr(addr) -> str:
        return str(addr) if addr is not None else "?"

    def _node(n, indent: str) -> None:
        if isinstance(n, VerbGroup):
            lines.append(f"{indent}VerbGroup({n.verb}):")
            for child in n.nodes:
                _node(child, indent + "  ")
        elif isinstance(n, ScopedBlock):
            lines.append(f"{indent}ScopedBlock({_addr(n.scope)}):")
            for child in n.children:
                _node(child, indent + "  ")
        elif isinstance(n, RefAmend):
            anchor_part = f", anchor={_addr(n.anchor)}" if n.anchor else ""
            lines.append(f"{indent}RefAmend({n.action}, {_addr(n.target)}{anchor_part})")
        elif isinstance(n, LabelAmend):
            label_part = f", new_label={n.new_label}" if n.new_label else ""
            lines.append(f"{indent}LabelAmend({n.action.value}, {_addr(n.target)}{label_part})")
        elif isinstance(n, TextAmend):
            lines.append(f"{indent}TextAmend({n.action}, {_addr(n.target)})")
        elif isinstance(n, MetaClause):
            raw_trunc = n.raw_text[:60].replace("\n", " ")
            lines.append(f"{indent}MetaClause({n.kind.value}: {raw_trunc!r})")
        else:
            lines.append(f"{indent}{n!r}")

    for vg in ast.verb_groups:
        _node(vg, "  ")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Stage: PARSE — base statute tree structure
# ---------------------------------------------------------------------------

def _tag(el: etree._Element) -> str:
    return el.tag.split("}")[-1] if "}" in el.tag else el.tag


def _num_text(el: etree._Element) -> str:
    num = el.find("{*}num")
    if num is None:
        num = el.find("num")
    if num is not None and num.text:
        return num.text.strip()
    return ""


def _heading_text(el: etree._Element) -> str:
    h = el.find("{*}heading")
    if h is None:
        h = el.find("heading")
    if h is not None:
        return "".join(str(_t) for _t in h.itertext()).strip()[:60]
    return ""


def dump_parse(
    sid: str,
    address: str | None = None,
    *,
    db_path: str | None = None,
) -> None:
    """Show base statute structure (after XML parse, before any amendments)."""
    from lawvm.tools.source_dump import build_uk_source_dump, is_uk_statute_id, _format_text

    if is_uk_statute_id(sid):
        bundle = build_uk_source_dump(sid, address, db_path=db_path)
        print(_format_text(bundle))
        return

    cs = get_corpus()
    xml_bytes = cs.read_source(sid)
    if xml_bytes is None:
        print(f"ERROR: {sid} not in zip", file=sys.stderr)
        sys.exit(1)

    master = XMLStatute(xml_bytes)
    tree = master.tree
    print(f"Statute: {sid}")
    print(f"Title  : {master.title}")
    print("Stage  : PARSE (base statute, no amendments)")
    print()

    body = tree.find(".//{*}body")
    if body is None:
        print("(no body element found)")
        return

    addr_parts = _parse_address(address) if address else []

    def _walk(node, indent="", ancestors=()):
        tag = _tag(node)
        if tag in ("chapter", "part"):
            num = _num_text(node)
            if addr_parts and not _container_can_hold(addr_parts, ancestors, tag, num):
                return
            heading = _heading_text(node)
            # num already contains "1 luku" / "2 osa" in Finnish AKN
            label = num if num else _kind_label(tag)
            print(f"{indent}[{label}] {heading}")
            next_ancestors = ancestors + ((tag, num),)
            for child in node:
                _walk(child, indent + "  ", next_ancestors)
        elif tag == "section":
            _print_section(node, indent=indent, addr_parts=addr_parts, ancestors=ancestors)
        elif tag == "hcontainer":
            # wrapper — recurse without extra indent
            for child in node:
                _walk(child, indent, ancestors)
        # ignore other elements (num, heading already consumed by parent)

    for child in body:
        _walk(child)

    print()
    # Summary
    sections = cast(list[etree._Element], body.xpath(".//*[local-name()='section']"))
    chapters = cast(list[etree._Element], body.xpath(".//*[local-name()='chapter']"))
    print(f"Summary: {len(chapters)} chapters, {len(sections)} sections")


def _kind_label(tag: str) -> str:
    return {"chapter": "luku", "part": "osa", "hcontainer": "hcontainer"}.get(tag, tag)


def _print_section(
    sec: etree._Element,
    indent: str = "",
    addr_parts: list[tuple[str, str]] | None = None,
    ancestors: tuple[tuple[str, str], ...] = (),
) -> None:
    num = _num_text(sec)
    heading = _heading_text(sec)
    # Match both "12" and "12 §". "120" and "12a" stay different labels.
    num_norm = num.replace("§", "").strip()
    parts = addr_parts or []
    if parts and not _section_matches_address(num_norm, parts, ancestors):
        return
    subsecs = sec.findall("{*}subsection")
    if not subsecs:
        subsecs = sec.findall("subsection")
    paras = sec.findall("{*}paragraph")
    if not paras:
        paras = sec.findall("paragraph")
    label = num if num.endswith("§") else f"{num} §"
    detail = ""
    if subsecs:
        detail = f"  [{len(subsecs)} mom]"
        para_counts = [len(s.findall("{*}paragraph") or s.findall("paragraph")) for s in subsecs]
        if any(p > 0 for p in para_counts):
            detail += f" kohdat: {para_counts}"
    elif paras:
        detail = f"  [{len(paras)} kohta]"
    print(f"{indent}{label}  {heading}{detail}")
    if parts:
        content = "".join(str(_t) for _t in sec.itertext()).strip()
        print(f"{indent}  CONTENT: {content[:500]}...")


def _parse_address(address: str) -> list[tuple[str, str]]:
    """Parse ``section:12`` or ``chapter:3/section:12`` into ``(kind, label)`` pairs.

    Every segment is kept. ``chapter:2/section:12`` is not the same request
    as the first section 12.
    """
    parts: list[tuple[str, str]] = []
    for seg in address.split("/"):
        if ":" not in seg:
            continue
        kind, num = seg.split(":", 1)
        kind = kind.strip()
        num = num.strip()
        if kind and num:
            parts.append((kind, num))
    return parts


def _compact_num(raw: str) -> str:
    return re.sub(r"\s+", "", raw or "").lower()


def _container_label_matches(kind: str, raw_num: str, wanted: str) -> bool:
    """Match a chapter or part ``<num>`` to an address label.

    ``3 luku`` and ``3`` are the same chapter. ``30`` and ``3a`` are not.
    """
    return canonical_structural_label(kind, _compact_num(raw_num)) == canonical_structural_label(
        kind, _compact_num(wanted)
    )


def _prefix_len(parts: list[tuple[str, str]], ancestors: tuple[tuple[str, str], ...]) -> int:
    cursor = 0
    count = 0
    for kind, label in parts:
        found_at: int | None = None
        scan = cursor
        while scan < len(ancestors):
            ancestor_kind, ancestor_num = ancestors[scan]
            scan += 1
            if ancestor_kind == kind and _container_label_matches(kind, ancestor_num, label):
                found_at = scan
                break
        if found_at is None:
            break
        cursor = found_at
        count += 1
    return count


def _container_can_hold(
    parts: list[tuple[str, str]],
    ancestors: tuple[tuple[str, str], ...],
    tag: str,
    num: str,
) -> bool:
    containers = [(kind, label) for kind, label in parts if kind in {"chapter", "part"}]
    remaining = containers[_prefix_len(containers, ancestors) :]
    if not remaining:
        return True
    kind, label = remaining[0]
    if kind == tag:
        return _container_label_matches(tag, num, label)
    # An unnamed part can hold the chapter the address still names.
    # A chapter does not hold a part the address has not reached.
    return tag == "part" and kind == "chapter"


def _section_matches_address(
    num_norm: str,
    parts: list[tuple[str, str]],
    ancestors: tuple[tuple[str, str], ...],
) -> bool:
    section_labels = [label for kind, label in parts if kind == "section"]
    if section_labels and section_labels[-1] != num_norm:
        return False
    containers = [(kind, label) for kind, label in parts if kind in {"chapter", "part"}]
    return _prefix_len(containers, ancestors) == len(containers)


def _ir_path_covers(path: tuple[tuple[str, str], ...], parts: list[tuple[str, str]]) -> bool:
    from lawvm.core.tree_ops import normalized_label_key

    cursor = 0
    for kind, label in parts:
        wanted = normalized_label_key(label)
        found = False
        while cursor < len(path):
            step_kind, step_label = path[cursor]
            cursor += 1
            if step_kind == kind and normalized_label_key(step_label) == wanted:
                found = True
                break
        if not found:
            return False
    return True


def _find_dump_ir(tree, parts: list[tuple[str, str]]):
    """Return the first IR path whose steps cover the address.

    ``section:12`` stays the first section 12. ``chapter:2/section:12`` keeps
    that chapter's section 12. Section 120 is a different label.
    """
    from lawvm.core import tree_ops as _tops

    leaf_kind, leaf_label = parts[-1]
    for path in _tops.find_all(tree, leaf_kind, leaf_label):
        if _ir_path_covers(path, parts):
            return path
    return None


def _nearest_xml_kind(node: etree._Element, kind: str) -> etree._Element | None:
    current = node.getparent()
    while current is not None:
        if _tag(current) == kind:
            return current
        current = current.getparent()
    return None


def _xml_parents_match(node: etree._Element, parents: list[tuple[str, str]]) -> bool:
    for kind, label in parents:
        if kind not in {"chapter", "part"}:
            ancestor = _nearest_xml_kind(node, kind)
            if ancestor is None:
                return False
            ancestor_num = _compact_num(_num_text(ancestor)).replace("§", "")
            if ancestor_num != _compact_num(label).replace("§", ""):
                return False
            continue
        ancestor = _nearest_xml_kind(node, kind)
        if ancestor is None or not _container_label_matches(kind, _num_text(ancestor), label):
            return False
    return True


def _matches_container(addr_filter, tag: str, num: str) -> bool:
    kind, val = addr_filter
    return tag.startswith(kind) or kind in tag


# ---------------------------------------------------------------------------
# Stage: EXTRACT / NORMALIZE — ops from one amendment
# ---------------------------------------------------------------------------

def dump_extract(sid: str, source_mid: str, after_normalize: bool = False,
                 address: str | None = None) -> None:
    """Show ops extracted from one amendment (EXTRACT stage, optionally NORMALIZE)."""
    cs = get_corpus()
    xml_bytes = cs.read_source(source_mid)
    if xml_bytes is None:
        print(f"ERROR: amendment {source_mid} not in zip", file=sys.stderr)
        sys.exit(1)

    stage = "NORMALIZE" if after_normalize else "EXTRACT"
    print(f"Statute  : {sid}")
    print(f"Amendment: {source_mid}")
    print(f"Stage    : {stage}")
    print()

    johto = get_johtolause(xml_bytes)
    if not johto or len(johto) < 50:
        tree = etree.fromstring(xml_bytes)
        sec1 = tree.find(".//{*}section[@eId='sec_1']")
        if sec1 is not None:
            johto = etree.tostring(sec1, method="text", encoding="unicode").strip()
            johto = re.sub(r'^\d+\s*[a-zäöå]?\s*§\s*', '', johto).strip()

    johto = _normalize_johtolause_verbs(johto)

    print("Johtolause:")
    for line in johto.splitlines():
        print(f"  {line}")
    print()

    if not any(kw in johto.lower() for kw in OP_KEYWORDS):
        print("(no op keywords found — amendment may be a voimaantuloasetus or similar)")
        return

    # EXTRACT: Phase 2 PEG output via LegalOperation boundary
    legal_ops = extract_johtolause_legal_ops(johto)
    print(f"PEG legal_ops ({len(legal_ops)}):")
    for lo in legal_ops:
        print(f"  [{lo.action}] {lo.target}")
    print()

    # ClauseAST: structured AST from PEG ParsedOp level
    diag = extract_ops_diagnostic(johto)
    ast = diag.clause_ast
    if ast and ast.verb_groups:
        print("ClauseAST:")
        print(_format_clause_ast(ast))
        print()
    else:
        print("ClauseAST: (empty)")
        print()

    base_xml = cs.read_source(sid)
    if base_xml is not None:
        master = XMLStatute(base_xml)
        master_state = ReplayState(ir=master.ir)
    else:
        print(f"WARNING: base statute {sid} not in zip — skipping context-aware repairs",
              file=sys.stderr)
        master_state = None

    if legal_ops:
        if master_state:
            legal_ops = _assign_chapter_scope_from_johtolause(legal_ops, johto, master_state)
        skipped_los = []
        ops = []
        for i, lo in enumerate(legal_ops):
            converted_ops = AmendmentOp.from_lo(lo, i)
            if not converted_ops:
                skip = classify_legal_operation_conversion_skip(lo)
                if skip is not None:
                    skipped_los.append(skip)
            ops.extend(converted_ops)
    else:
        ops = []
        skipped_los = []

    if not ops:
        fallback = parse_ops_fallback_heuristic(johto)
        if fallback:
            ops = stamp_fallback_op_ids(fallback, sid)
            print("(PEG returned empty — fallback heuristic used)")
            print()

    print(f"Compiled AmendmentOps ({len(ops)}):")
    for op in ops:
        print(f"  {op.description()}")
    for skip in skipped_los:
        print(f"  (skipped LO {skip.op_id}: {skip.reason_code})")
    print()

    if not after_normalize:
        return

    # Repairs are now integrated into the LO compile step above.
    # "Compiled AmendmentOps" already reflects all LO repair passes.
    print("(Repairs integrated into LO compile step — see 'Compiled AmendmentOps' above.)")
    print()


# ---------------------------------------------------------------------------
# Stage: APPLY — final replayed text (or a single provision)
# ---------------------------------------------------------------------------

def _comparison_ir(master, as_of: str = ""):
    return comparison_ir_for_pit(master, as_of=as_of, query_type="in_force")


class _DumpMaterializationInputs(TypedDict):
    """Static row for `_dump_materialization_inputs` (annotation only).

    Keys mirror the keyword parameters of `build_statute_dump_response` that
    this helper supplies via `**` unpack. Fully-quoted field annotations keep
    the row lazy under PEP 649 (bare annotations would evaluate at class
    creation); all three names resolve for checkers via the `TYPE_CHECKING`
    imports above. The function body and every runtime value are unchanged.
    """

    base: "IRStatute | None"
    admission_context: "TimelineAbsenceAdmissionContext | None"
    required_effect_influence_account: "TimelineRequiredEffectInfluenceAccount | None"


def _dump_materialization_inputs(master, statute_id: str) -> _DumpMaterializationInputs:
    """Base and compile-produced influence carried by a replay master.

    ``base`` matches the provision-state construction when the replay context
    still has the original body. An explicit ``IRStatute`` on ``master.base``
    is used when the caller already built one.
    """

    from lawvm.core.ir import IRNode, IRStatute

    products = getattr(master, "products", None)
    account = None
    admission = None
    if products is not None:
        account = getattr(products, "required_effect_influence_account", None)
        admission = getattr(products, "absence_admission_context", None)
    base = getattr(master, "base", None)
    if type(base) is not IRStatute:
        ctx = getattr(master, "ctx", None)
        body = getattr(ctx, "base_ir", None) if ctx is not None else None
        if type(body) is IRNode:
            base = IRStatute(
                statute_id=statute_id,
                title=str(getattr(master, "title", "") or ""),
                body=body,
            )
        else:
            base = None
    return {
        "base": base,
        "admission_context": admission,
        "required_effect_influence_account": account,
    }


def _print_dump_influence_disposition(disposition: dict[str, Any]) -> None:
    text = disposition["text"]
    rendered = ""
    available = False
    if isinstance(text, dict):
        rendered = str(text.get("rendered") or "")
        available = bool(text.get("available"))
    print(f"provision_status: {disposition['provision_status']}")
    print(f"rule_id: {disposition['rule_id']}")
    print(f"version: {disposition['version']}")
    print(f"text.available: {available}")
    print(f"text.rendered: {rendered}")


def _labeled_dump_path(path: tuple[tuple[str, str], ...] | list[tuple[str, str]] | None):
    """Keep labeled steps. Blank IR carriers are not influence subjects."""

    if not path:
        return ()
    return tuple((kind, label) for kind, label in path if kind and label)


def _influence_disposition_for_paths(
    master,
    statute_id: str,
    paths: tuple[tuple[tuple[str, str], ...], ...],
    as_of: str,
    *,
    enforce: bool,
):
    """Classify each subject with the provision dump disposition.

    The first active subject wins. This is not a second influence predicate.
    """

    from collections.abc import Mapping

    from lawvm.core.ir import IRStatute, LegalAddress
    from lawvm.core.timeline_results import (
        TimelineAbsenceAdmissionContext,
        TimelineRequiredEffectInfluenceAccount,
    )
    from lawvm.provision_state_response import dump_subject_influence_disposition

    inputs = _dump_materialization_inputs(master, statute_id)
    account = inputs["required_effect_influence_account"]
    if type(account) is not TimelineRequiredEffectInfluenceAccount or not enforce:
        return None
    admission = inputs["admission_context"]
    if admission is not None and type(admission) is not TimelineAbsenceAdmissionContext:
        raise TypeError(
            "dump admission_context must be an exact TimelineAbsenceAdmissionContext"
        )
    timelines = getattr(master, "timelines", None)
    if not isinstance(timelines, Mapping):
        timelines = {}
    base = inputs["base"]
    base_statute = base if type(base) is IRStatute else None
    seen: set[tuple[tuple[str, str], ...]] = set()
    for path in paths:
        labeled = _labeled_dump_path(path)
        if not labeled or labeled in seen:
            continue
        seen.add(labeled)
        disposition = dump_subject_influence_disposition(
            timelines=timelines,
            address=LegalAddress(path=labeled),
            as_of=as_of or _DUMP_DEFAULT_AS_OF,
            query_type="governing",
            territory=None,
            base=base_statute,
            statute_id=statute_id,
            admission_context=admission,
            required_effect_influence_account=account,
            enforce=enforce,
        )
        if disposition is not None:
            return disposition
    return None


def _addressed_influence_disposition(
    master,
    statute_id: str,
    address: str,
    as_of: str,
    *,
    enforce: bool,
    bound_path: tuple[tuple[str, str], ...] | None = None,
):
    """Classify the request and, when the IR finder bound a suffix, that path.

    The bound path is the address whose text would be printed. It is classified
    before that print. ``dump_subject_influence_disposition`` remains the owner.
    """

    parts = _parse_address(address)
    if not parts and not bound_path:
        return None
    subjects: list[tuple[tuple[str, str], ...]] = []
    labeled_bound = _labeled_dump_path(bound_path)
    if labeled_bound:
        subjects.append(labeled_bound)
    if parts:
        subjects.append(tuple(parts))
    return _influence_disposition_for_paths(
        master,
        statute_id,
        tuple(subjects),
        as_of,
        enforce=enforce,
    )


def _redact_influenced_apply_tree(node, master, statute_id: str, as_of: str):
    """Drop text on a node whose own address the dump disposition refuses.

    A refused ancestor stays in the tree so a disjoint descendant can still
    print. Unlabeled carriers inherit the refused address and lose their text.
    """

    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import _kind_str

    def redact(current, path: tuple[tuple[str, str], ...]):
        step = path
        if current.label:
            step = path + ((_kind_str(current.kind), current.label),)
        refused = (
            _influence_disposition_for_paths(
                master,
                statute_id,
                (step,),
                as_of,
                enforce=True,
            )
            is not None
            if step
            else False
        )
        children = tuple(redact(child, step) for child in current.children)
        text = "" if refused else current.text
        if text == current.text and children == current.children:
            return current
        return IRNode(
            kind=current.kind,
            label=current.label,
            text=text,
            attrs=dict(current.attrs),
            children=children,
        )

    return redact(node, ())


def _original_xml_provision_text(master, address: str) -> str | None:
    """Predecessor route: original body XML for one address.

    Production apply does not call this. A missing, repealed, withheld, or
    unavailable PIT node stays nonpositive even when this text exists.
    """

    addr_parts = _parse_address(address)
    if not addr_parts:
        return None
    kind, num = addr_parts[-1]
    parents = addr_parts[:-1]
    tree = getattr(master, "tree", None)
    if tree is None:
        return None
    body = tree.find(".//{*}body")
    search_root = body if body is not None else tree
    found = None
    for sec in search_root.xpath(f".//*[local-name()='{kind}']"):
        num_el = sec.find("{*}num")
        if num_el is None:
            num_el = sec.find("num")
        if num_el is None:
            continue
        sec_num = re.sub(r"\s+", "", (num_el.text or "")).lower()
        target = re.sub(r"\s+", "", num).lower()
        if (sec_num == target or sec_num == target + "§") and _xml_parents_match(sec, parents):
            found = sec
            break
    if found is None:
        return None
    return etree.tostring(found, method="text", encoding="unicode").strip()


def _dump_apply(
    sid: str,
    address: str | None,
    stop_before: str = "",
    as_of: str = "",
    *,
    influence_check: bool = True,
) -> None:
    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(parent_id=sid, stop_before=stop_before, quiet=True, as_of=as_of),
    )

    if not address:
        print(f"Statute: {sid}")
        print("Stage  : APPLY (full replay)")
        print()
        # ``dump`` always shows technical IR labels (KIND/LABEL/text-snippet)
        # — the pretty human-readable projection is ``lawvm show``'s job. The
        # dump CLI is an IR-inspection tool, not a statute reader.
        from lawvm.finland.ir_tree_dump import format_ir_tree
        replay_ir = _comparison_ir(master, as_of) if as_of else master.ir
        att_supps = getattr(getattr(master, "ctx", None), "attachment_supplements", ())
        # Sourced-repeal tombstones: surface each dropped address inline at its
        # label-sorted position so a reviewer can see what was repealed and why
        # (AGENTS.md §0 — over-repeal visibility). Surfacing is additive
        # evidence — the IR tree itself is unchanged.
        products = getattr(master, "products", None)
        tombstones = tuple(getattr(products, "tombstones", ()) or ()) if products is not None else ()
        if influence_check:
            replay_ir = _redact_influenced_apply_tree(replay_ir, master, sid, as_of)
        print(format_ir_tree(replay_ir, tombstones=tombstones))
        for supp in att_supps:
            print(f"\n[Attachment: {supp.pdf_name}]")
            print(format_ir_tree(supp.ir))
        return

    # Filter to address
    addr_parts = _parse_address(address)
    print(f"Statute : {sid}")
    print("Stage   : APPLY (full replay)")
    print(f"Address : {address}")
    print()

    if not addr_parts:
        print("ERROR: could not parse address", file=sys.stderr)
        return

    # Bind the suffix the IR finder would serve, then classify that address
    # before any text print. The request path is classified with it.
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core import tree_ops as _tops
    replay_ir = _comparison_ir(master, as_of) if as_of else master.ir
    found_path = _find_dump_ir(replay_ir, addr_parts)
    disposition = _addressed_influence_disposition(
        master,
        sid,
        address,
        as_of,
        enforce=influence_check,
        bound_path=found_path,
    )
    if disposition is not None:
        _print_dump_influence_disposition(disposition)
        return

    found = _tops.resolve(replay_ir, found_path) if found_path else None

    if found is not None:
        print(irnode_to_text(found))
        return

    print(f"(provision {address} not found in replay output)")


def dump_apply(
    sid: str,
    address: str | None = None,
    stop_before: str = "",
    as_of: str = "",
) -> None:
    _dump_apply(sid, address, stop_before=stop_before, as_of=as_of)


# Open-ended materialization horizon used by replay; selecting the governing
# version at this date reproduces the fully-replayed (latest) text-state.
_DUMP_DEFAULT_AS_OF = "9999-12-31"


def _dump_apply_json(
    sid: str,
    address: str | None,
    *,
    stop_before: str = "",
    as_of: str = "",
) -> None:
    """Emit a machine-readable lawvm.dump.v1 document for the apply read."""
    import json as _json

    from lawvm.tools.provision_state import build_statute_dump_response

    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(parent_id=sid, stop_before=stop_before, quiet=True),
    )
    payload = build_statute_dump_response(
        timelines=master.timelines,
        statute_id=sid,
        jurisdiction="fi",
        as_of=as_of or _DUMP_DEFAULT_AS_OF,
        title=getattr(master, "title", "") or "",
        address_filter=address,
        flags={
            "after": "apply",
            "before": stop_before or None,
            "address": address,
            "as_of_defaulted": not as_of,
        },
        **_dump_materialization_inputs(master, sid),
    )
    print(_json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))


def _dump_apply_hashes(
    sid: str,
    address: str | None,
    *,
    stop_before: str = "",
    as_of: str = "",
) -> None:
    """Print the human apply read with a short per-section content_hash appended."""
    from lawvm.tools.provision_state import build_statute_dump_response

    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(parent_id=sid, stop_before=stop_before, quiet=True),
    )
    payload = build_statute_dump_response(
        timelines=master.timelines,
        statute_id=sid,
        jurisdiction="fi",
        as_of=as_of or _DUMP_DEFAULT_AS_OF,
        title=getattr(master, "title", "") or "",
        address_filter=address,
        **_dump_materialization_inputs(master, sid),
    )
    print(f"Statute: {sid}")
    print("Stage  : APPLY (full replay, per-section content hashes)")
    if address:
        print(f"Address: {address}")
    print()
    for refusal in payload.get("refusals", ()):
        print(
            f"{refusal['provision_status']}  {refusal['rule_id']}  "
            f"{refusal['address']['text']}"
        )
    for section in payload["sections"]:
        addr_text = section["address"]["text"]
        short = section["content_hash"][:12] if section["content_hash"] else "(empty)"
        heading = section.get("heading") or ""
        suffix = f"  {heading}" if heading else ""
        print(f"{short}  {addr_text}{suffix}")
    print()
    print(f"Sections: {payload['section_count']}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _print_unsupported_uk_dump_stage(stage: str) -> None:
    if stage in {"extract", "normalize"}:
        next_step = (
            "use `lawvm uk-effects <statute_id>` to inspect UK effect-feed extraction, "
            "or `lawvm uk-effect <statute_id> <effect-key>` for one effect row."
        )
    elif stage in {"resolve", "apply"}:
        next_step = (
            "use `lawvm uk-replay <statute_id>` for UK replay/materialization output, "
            "or `lawvm dump <statute_id> --after parse --db <farchive>` for source XML."
        )
    else:
        next_step = "use `lawvm dump <statute_id> --after parse --db <farchive>` for source XML."
    print(
        "ERROR: UK `lawvm dump` supports only archive-backed source parse "
        f"(`--after parse`); requested `--after {stage}`. {next_step}",
        file=sys.stderr,
    )


def main(args) -> None:
    after = getattr(args, "after", None)
    source = getattr(args, "source", None)
    address = getattr(args, "address", None)
    sid = args.statute_id
    from lawvm.tools.source_dump import build_uk_source_dump, is_uk_statute_id, _format_text

    jurisdiction = getattr(args, "jurisdiction", "fi")
    is_uk_dump = jurisdiction == "uk" or is_uk_statute_id(sid)
    want_json = bool(getattr(args, "json", False))
    want_hashes = bool(getattr(args, "hashes", False))
    as_of = getattr(args, "as_of", None) or ""

    if (want_json or want_hashes) and (is_uk_dump or after in ("parse", "extract", "normalize")):
        flag = "--json" if want_json else "--hashes"
        print(
            f"ERROR: `lawvm dump {flag}` is supported only for the Finnish apply "
            "(full replay) read; it is not available for UK statutes or for "
            "`--after parse/extract/normalize`.",
            file=sys.stderr,
        )
        sys.exit(2)

    if (want_json or want_hashes) and not (is_uk_dump or after in ("parse", "extract", "normalize")):
        stop_before = getattr(args, "before", "") or ""
        if want_json:
            _dump_apply_json(sid, address, stop_before=stop_before, as_of=as_of)
        else:
            _dump_apply_hashes(sid, address, stop_before=stop_before, as_of=as_of)
        return

    if after == "parse" or (after is None and is_uk_dump):
        if is_uk_dump:
            bundle = build_uk_source_dump(sid, address, db_path=getattr(args, "db", None))
            print(_format_text(bundle))
        else:
            dump_parse(sid, address)
    elif after in ("extract", "normalize"):
        if is_uk_dump:
            _print_unsupported_uk_dump_stage(after)
            sys.exit(2)
        if not source:
            print("ERROR: --after extract/normalize requires --source <amendment_id>",
                  file=sys.stderr)
            sys.exit(1)
        dump_extract(sid, source, after_normalize=(after == "normalize"), address=address)
    else:
        if is_uk_dump:
            _print_unsupported_uk_dump_stage(after or "apply")
            sys.exit(2)
        # Default ("apply" or no --after): full replay
        stop_before = getattr(args, "before", "") or ""
        dump_apply(sid, address, stop_before=stop_before, as_of=as_of)
