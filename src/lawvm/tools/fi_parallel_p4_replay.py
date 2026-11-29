"""``fi-parallel-p4-replay`` — QA3 Tranche 6: the P4 single-REPLACE vertical.

The P4-0 vertical: one target, one exact whole-section replacement, one exact
Swedish payload, one isolated state transition, one typed comparison result
(QA3 §10 Tranche 6).

It replays the SILVER fixture selected in Tranche 5:
    pre-state   original SV source of ``2012/688`` (enacted text)
    operation   the 2013/1179 amendment's Swedish payload REPLACE of §38
    post-state  observed SV PIT ``20191485`` §38

The replacement is applied through the CORE tree-op seam
(``lawvm.core.tree_ops.replace_at_required``) over a neutral IR parse of the
Swedish source — a real structural mutation owned by core, NOT a hidden
bilingual replay kernel (§2.3). The result is compared against the observed
post-state with the QA3 §9 A3 ``P4_SINGLE_REPLACE_V0`` vector:

    target_address_relation / occupancy_relation / target_subtree_structure /
    target_subtree_text / target_child_order / applicability_relation /
    actual_changed_paths / canonical_normative_form / whole_work_relation

Closed relations follow A3 (semantic: exact/divergent/blocked/uncheckable;
cnf: exact/divergent/not_computed/blocked). A typed comparison result is the
only output — the vertical never mutates legal state and claims no public
replay authority.
"""
import argparse
import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_address_align import _normalize_label

SCHEMA = "fi_parallel_p4_replay.v0"
KIND = "lawvm.fi.parallel_p4_replay.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_p4_replay_v0.jsonl"
FIXTURE_MANIFEST = resolve_data_path("fi", "fixtures", "fi_sv_p4_0_v0.json")

class SemanticRelation(StrEnum):
    """A3 ``semantic_relation`` closed values."""

    EXACT = "exact"
    DIVERGENT = "divergent"
    BLOCKED = "blocked"
    UNCHECKABLE = "uncheckable"


class CnfRelation(StrEnum):
    """A3 ``cnf_relation`` closed values."""

    EXACT = "exact"
    DIVERGENT = "divergent"
    NOT_COMPUTED = "not_computed"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class P4ComparisonVector:
    schema: str
    fixture_id: str
    target_address: str
    target_address_relation: str  # exact | unresolved
    occupancy_relation: str  # exact | divergent
    target_subtree_structure: str  # exact | divergent
    target_subtree_text: str  # exact | divergent
    target_child_order: str  # exact | divergent
    applicability_relation: str  # exact (no scope in v0)
    actual_changed_paths: tuple[str, ...]  # addressed paths mutated by the replay
    canonical_normative_form: str  # exact | not_computed
    whole_work_relation: str  # informational
    semantic_relation: str  # SemanticRelation value
    cnf_relation: str  # CnfRelation value
    evidence_refs: tuple[str, ...]
    note: str


@dataclass
class P4ReplayAccount:
    rows: list[P4ComparisonVector] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _to_ir(payload: bytes) -> Any:
    """Parse a consolidated/source payload to a neutral IR root."""
    import lxml.etree as etree

    from lawvm.xml_ingest import xml_to_ir_node
    from lawvm.finland.ingest_continuation_veto import fi_numbered_item_continuation_veto

    tree = etree.fromstring(payload)
    body = tree.find(".//{*}body")
    if body is None:
        body = tree
    return xml_to_ir_node(body, label_postprocessor=None, continuation_veto=fi_numbered_item_continuation_veto)


def _resolve_normalized_path(ir_root: Any, target_address: str) -> tuple[tuple[str, str], ...]:
    """Resolve a normalized target address (``chapter:5/section:38``) to its PHYSICAL IR path.

    The returned path includes label-less wrapper nodes (``hcontainer``/
    ``container``) so it is directly consumable by the core tree-op resolver
    (which walks physical child structure). Addressed nodes are matched by KIND
    and by ``_normalize_label`` (the same normalizer as the address aligner), so
    the raw ``5kap.`` chapter label matches the normalized ``5``. Returns ``()``
    when the target does not resolve — the caller reports an unresolved relation,
    it never broadens the search.
    """
    parts = [
        (kind, label)
        for step in target_address.split("/")
        for kind, label in [step.partition(":")[::2]]
        if step
    ]
    target = [(k, _normalize_label(l)) for k, l in parts]

    def _walk(node: Any, depth: int, path: list[tuple[str, str]]) -> list[tuple[str, str]] | None:
        if depth >= len(target):
            return list(path)
        want_kind, want_label = target[depth]
        for child in node.children:
            child_kind = str(child.kind)
            child_label = child.label or ""
            if child_kind == want_kind and _normalize_label(child_label) == want_label:
                result = _walk(child, depth + 1, path + [(child_kind, child_label)])
                if result is not None:
                    return result
            elif not child_label:
                # Descend through label-less wrapper nodes (hcontainer/container)
                # without consuming a target level.
                result = _walk(child, depth, path + [(child_kind, "")])
                if result is not None:
                    return result
        return None

    found = _walk(ir_root, 0, [])
    return tuple(found) if found else ()


def _node_at(ir_root: Any, path: tuple[tuple[str, str], ...]) -> Any | None:
    node: Any = ir_root
    for kind, label in path:
        match: Any | None = None
        for child in node.children:
            if str(child.kind) == kind and (child.label or "") == label:
                match = child
                break
        if match is None:
            return None
        node = match
    return node


def _resolve_payload_node(ir_root: Any, kind: str, normalized_label: str) -> Any | None:
    """Find the payload node for the target's final part anywhere in the tree.

    The amender's payload section lives in the amendment act's OWN drafting
    structure (a bare section under a wrapper, without the target statute's
    chapter nesting), so the payload is resolved by kind + normalized label at
    any depth — never by assuming the target's chapter context.
    """

    def _find(node: Any) -> Any | None:
        for child in node.children:
            if str(child.kind) == kind and _normalize_label(child.label or "") == normalized_label:
                return child
            result = _find(child)
            if result is not None:
                return result
        return None

    return _find(ir_root)


def _addressed_subtree_hashes(
    ir_root: Any,
) -> dict[str, str]:
    """Return normalized addressed path -> structural subtree hash for the tree."""
    from lawvm.core.ir_helpers import structural_subtree_hash

    result: dict[str, str] = {}

    def _walk(node: Any, prefix: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if label:
                norm = _normalize_label(label)
                path = prefix + ((kind, norm),)
                result["/".join(f"{k}:{l}" for k, l in path)] = structural_subtree_hash(child)
                _walk(child, path)
            else:
                _walk(child, prefix)

    _walk(ir_root, ())
    return result


def _target_label(target_address: str) -> str:
    return target_address.rsplit(":", 1)[-1]


def replay_vertical(
    archive: Any,
    *,
    affected_work: str,
    affecting_work: str,
    target_address: str,
    post_version: str,
) -> P4ComparisonVector:
    """Replay the single-REPLACE vertical and emit the A3 comparison vector."""
    from lawvm.core.ir_helpers import irnode_content_hash, structural_subtree_hash
    from lawvm.core.tree_ops import replace_at_required

    pre_payload = archive.get(f"finlex://sd/{affected_work}/swe/main.xml")
    amender_payload = archive.get(f"finlex://sd/{affecting_work}/swe/main.xml")
    post_locator = f"finlex://sd-cons/{affected_work}/swe@{post_version}/main.xml"
    post_payload = archive.get(post_locator)

    evidence_refs = (
        f"finlex://sd/{affected_work}/swe/main.xml",
        f"finlex://sd/{affecting_work}/swe/main.xml",
        post_locator,
    )
    if pre_payload is None or amender_payload is None or post_payload is None:
        return P4ComparisonVector(
            schema=SCHEMA,
            fixture_id="fi_sv_p4_0_v0",
            target_address=target_address,
            target_address_relation="unresolved",
            occupancy_relation="uncheckable",
            target_subtree_structure="uncheckable",
            target_subtree_text="uncheckable",
            target_child_order="uncheckable",
            applicability_relation="uncheckable",
            actual_changed_paths=(),
            canonical_normative_form=CnfRelation.NOT_COMPUTED.value,
            whole_work_relation="informational",
            semantic_relation=SemanticRelation.BLOCKED.value,
            cnf_relation=CnfRelation.NOT_COMPUTED.value,
            evidence_refs=evidence_refs,
            note="a required SV artifact is absent; the vertical is blocked",
        )

    pre_ir = _to_ir(pre_payload)
    amender_ir = _to_ir(amender_payload)
    post_ir = _to_ir(post_payload)

    target_path = _resolve_normalized_path(pre_ir, target_address)
    post_target_path = _resolve_normalized_path(post_ir, target_address)
    target_kind = target_address.rsplit(":", 1)[0].rsplit("/", 1)[-1]
    payload_node = _resolve_payload_node(amender_ir, target_kind, _normalize_label(_target_label(target_address)))

    if not target_path or not post_target_path or payload_node is None:
        return P4ComparisonVector(
            schema=SCHEMA,
            fixture_id="fi_sv_p4_0_v0",
            target_address=target_address,
            target_address_relation="unresolved",
            occupancy_relation="uncheckable",
            target_subtree_structure="uncheckable",
            target_subtree_text="uncheckable",
            target_child_order="uncheckable",
            applicability_relation="uncheckable",
            actual_changed_paths=(),
            canonical_normative_form=CnfRelation.NOT_COMPUTED.value,
            whole_work_relation="informational",
            semantic_relation=SemanticRelation.BLOCKED.value,
            cnf_relation=CnfRelation.NOT_COMPUTED.value,
            evidence_refs=evidence_refs,
            note=(
                "the target address does not resolve in pre-state, post-state or "
                "the amender payload; the vertical cannot bind"
            ),
        )

    replayed_ir = replace_at_required(pre_ir, target_path, payload_node)

    replayed_node = _node_at(replayed_ir, target_path)
    post_node = _node_at(post_ir, post_target_path)
    assert replayed_node is not None and post_node is not None  # resolved above

    structure_exact = structural_subtree_hash(replayed_node) == structural_subtree_hash(post_node)
    text_exact = irnode_content_hash(replayed_node) == irnode_content_hash(post_node)
    child_order_exact = tuple(
        (str(c.kind), c.label or "") for c in replayed_node.children
    ) == tuple((str(c.kind), c.label or "") for c in post_node.children)

    pre_hashes = _addressed_subtree_hashes(pre_ir)
    replayed_hashes = _addressed_subtree_hashes(replayed_ir)
    changed_paths = tuple(
        sorted(
            p
            for p in set(pre_hashes) | set(replayed_hashes)
            if pre_hashes.get(p) != replayed_hashes.get(p)
        )
    )

    target_path_normalized = "/".join(
        f"{k}:{_normalize_label(l)}"
        for k, l in target_path
        if l
    )
    target_changed_exact = all(
        p == target_path_normalized
        or p.startswith(target_path_normalized + "/")
        or target_path_normalized.startswith(p + "/")
        for p in changed_paths
    ) and bool(changed_paths)

    if structure_exact and text_exact and child_order_exact:
        semantic = SemanticRelation.EXACT
    elif not (structure_exact and child_order_exact):
        semantic = SemanticRelation.DIVERGENT
    else:
        semantic = SemanticRelation.DIVERGENT

    note = (
        "replayed SV target subtree == observed SV PIT target subtree "
        f"(structural={structure_exact}, text={text_exact}, child_order={child_order_exact}); "
        f"changed_paths are the declared target subtree ({target_changed_exact})"
    )

    return P4ComparisonVector(
        schema=SCHEMA,
        fixture_id="fi_sv_p4_0_v0",
        target_address=target_address,
        target_address_relation="exact",
        occupancy_relation="exact",
        target_subtree_structure="exact" if structure_exact else "divergent",
        target_subtree_text="exact" if text_exact else "divergent",
        target_child_order="exact" if child_order_exact else "divergent",
        applicability_relation="exact",
        actual_changed_paths=changed_paths,
        canonical_normative_form=CnfRelation.NOT_COMPUTED.value,
        whole_work_relation="informational",
        semantic_relation=semantic.value,
        cnf_relation=CnfRelation.NOT_COMPUTED.value,
        evidence_refs=evidence_refs,
        note=note,
    )


def _row_to_dict(row: P4ComparisonVector) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "fixture_id": row.fixture_id,
        "target_address": row.target_address,
        "target_address_relation": row.target_address_relation,
        "occupancy_relation": row.occupancy_relation,
        "target_subtree_structure": row.target_subtree_structure,
        "target_subtree_text": row.target_subtree_text,
        "target_child_order": row.target_child_order,
        "applicability_relation": row.applicability_relation,
        "actual_changed_paths": list(row.actual_changed_paths),
        "canonical_normative_form": row.canonical_normative_form,
        "whole_work_relation": row.whole_work_relation,
        "semantic_relation": row.semantic_relation,
        "cnf_relation": row.cnf_relation,
        "evidence_refs": list(row.evidence_refs),
        "note": row.note,
    }


def _emit(account: P4ReplayAccount, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    write_jsonl(jsonl_path, [_row_to_dict(r) for r in account.rows])
    return jsonl_path


def _default_post_version(archive: Any, affected_work: str) -> str:
    """Earliest observed SV snapshot for the work (the Silver post-state)."""
    from lawvm.tools.fi_parallel_p4_select import _enumerate_swe_versions

    versions = _enumerate_swe_versions(archive, affected_work)
    return versions[0] if versions else ""


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    affected_work = getattr(args, "work", None) or "2012/688"
    affecting_work = getattr(args, "event", None) or "2013/1179"
    target_address = getattr(args, "target", None) or "chapter:5/section:38"
    post_version = getattr(args, "post_version", "") or ""

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        if not post_version:
            post_version = _default_post_version(archive, affected_work)
        row = replay_vertical(
            archive,
            affected_work=affected_work,
            affecting_work=affecting_work,
            target_address=target_address,
            post_version=post_version,
        )
    finally:
        archive.close()

    jsonl_path = _emit(P4ReplayAccount(rows=[row]), out_dir)
    print(f"  wrote P4 comparison vector → {jsonl_path}")

    if args.json:
        print(json.dumps(_row_to_dict(row), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        lines = [
            "P4-0 single-REPLACE vertical (QA3 Tranche 6):",
            f"  {affecting_work} -> {affected_work} {target_address}  post-state: {post_version}",
            f"  semantic_relation: {row.semantic_relation}   cnf_relation: {row.cnf_relation}",
            f"  target_address / occupancy: {row.target_address_relation} / {row.occupancy_relation}",
            f"  target_subtree structure / text / child_order: "
            f"{row.target_subtree_structure} / {row.target_subtree_text} / {row.target_child_order}",
            f"  actual_changed_paths ({len(row.actual_changed_paths)}): {list(row.actual_changed_paths)[:6]}",
            f"  whole_work_relation: {row.whole_work_relation}",
            f"  note: {row.note}",
        ]
        print("\n".join(lines))
    return 0
