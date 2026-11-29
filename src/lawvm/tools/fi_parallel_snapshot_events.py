"""``fi-parallel-snapshot-events`` — QA3 Tranche 4: snapshot-to-event resolver.

Builds the differential resolver QA3 §10 Tranche 4 prescribes BEFORE P4-0
selection. For each consecutive Swedish PIT snapshot pair of a work it computes
the canonical semantic-state delta and binds it to known legislative-event
candidates:

    consecutive snapshot delta
    × FI compiled event candidates        (amendment-parents index / compiled replay)
    × affected-address sets
    × Swedish payload hashes              (deep-dive mode)
    × effect dates                        (deep-dive mode)
    → exact event binding or typed ambiguity

Honesty contract (QA3 §9 A1): the keeper version tag is treated as an OPAQUE
:term:`KeeperTemporalVersionId`. A tag that happens to equal a known amendment id
is a candidate-pairing signal, never proof of event binding. Every row therefore
carries a ``binding_basis``:

    delta_only            — classification from the observed snapshot delta only
    candidate_pairing     — + amendment-parents index / tag coincidence (signal,
                            not proof)
    compiled_event_proof  — + a compiled FI replay of the work establishing
                            affected-address sets, effect dates and SV payload
                            hashes (deep-dive, per-work, off the production
                            ``call_replay_xml`` seam)

Statuses are the QA3 §9 A1 closed enum:

    exact_single_event / no_semantic_change_republication / multi_event_snapshot
    / same_state_as_previous / unresolved / contradicted

Offline, read-only, deterministic; emits typed verdicts only — no replay
authority, no legal-state change, no schema freeze.
"""
import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_observed_pits import _pit_locator
from lawvm.tools.fi_parallel_address_align import _normalize_path

SCHEMA = "fi_parallel_snapshot_events.v0"
KIND = "lawvm.fi.parallel_snapshot_events.v0"
LANGUAGES: tuple[str, ...] = ("fin", "swe")
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_snapshot_events_v0.jsonl"
SUMMARY_NAME = "fi_parallel_snapshot_events_summary_v0.json"

#: Amendment-parents index (source lane for event candidates).
AMENDMENT_PARENTS_CSV = resolve_data_path("finland", "amendment_parents.csv")

class SnapshotEventBindingStatus(StrEnum):
    """Closed binding statuses (QA3 §9 A1 ``SnapshotLegalEventBinding.status``)."""

    EXACT_SINGLE_EVENT = "exact_single_event"
    NO_SEMANTIC_CHANGE_REPUBLICATION = "no_semantic_change_republication"
    MULTI_EVENT_SNAPSHOT = "multi_event_snapshot"
    SAME_STATE_AS_PREVIOUS = "same_state_as_previous"
    UNRESOLVED = "unresolved"
    CONTRADICTED = "contradicted"


class BindingBasis(StrEnum):
    """Evidence tier backing a binding classification (never assumed)."""

    DELTA_ONLY = "delta_only"
    CANDIDATE_PAIRING = "candidate_pairing"
    COMPILED_EVENT_PROOF = "compiled_event_proof"


@dataclass(frozen=True, slots=True)
class SnapshotEventBindingRow:
    """One typed binding classification for one consecutive snapshot pair."""

    schema: str
    work_id: str
    language: str
    pre_version: str
    post_version: str
    pre_content_root: str  # canonical domain-separated semantic state root
    post_content_root: str
    changed_addresses: tuple[str, ...]  # addresses whose per-address root changed
    status: str  # SnapshotEventBindingStatus value
    basis: str  # BindingBasis value
    candidate_event_ids: tuple[str, ...]  # amendment ids in the tag interval
    paired_event_id: str  # candidate whose id equals the post tag (signal only)
    effect_date: str  # "" unless compiled_event_proof
    sv_payload_hash: str  # "" unless compiled_event_proof
    evidence_refs: tuple[str, ...]  # locators / sources backing the row
    note: str


@dataclass
class SnapshotEventAccount:
    rows: list[SnapshotEventBindingRow] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _semantic_state_root(payload: bytes) -> tuple[str, dict[str, str]] | None:
    """Return ``(content_root, per_address_root)`` for a consolidated payload.

    The content root is a domain-separated canonical semantic state root:
    sha256 over the sorted ``(normalized_address, structural_subtree_hash)``
    pairs. Structural hashes are label+structure+text sensitive, so renumbers,
    insertions, deletions, reorderings and text edits are all visible; the
    address keys keep the root address-space partitioned (QA3 §7 "use full
    domain-separated roots for the state account"). ``None`` on an unreadable
    tree (becomes a typed unreadable classification, never a crash).
    """
    import lxml.etree as etree

    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.xml_ingest import xml_to_ir_node
    from lawvm.finland.ingest_continuation_veto import fi_numbered_item_continuation_veto
    from lawvm.substrate.transition_graph_replay import _unique_child_label

    try:
        tree = etree.fromstring(payload)
    except etree.XMLSyntaxError:
        return None
    body_el = tree.find(".//{*}body")
    if body_el is None:
        body_el = tree
    ir = xml_to_ir_node(body_el, label_postprocessor=None, continuation_veto=fi_numbered_item_continuation_veto)

    per_address: dict[str, str] = {}
    used: dict[tuple[str, str], int] = {}

    def _walk(node: Any, prefix: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if label:
                display = _unique_child_label(child, kind, label, used)
                path = prefix + ((kind, display),)
                key = _normalize_path(path)
                per_address[key] = structural_subtree_hash(child)
                _walk(child, path)
            else:
                _walk(child, prefix)

    _walk(ir, ())
    if not per_address:
        return None
    canonical = "\n".join(
        f"{addr}\x1f{per_address[addr]}" for addr in sorted(per_address)
    )
    return _sha256_hex(canonical.encode("utf-8")), per_address


def _load_amendment_parents() -> dict[str, tuple[str, ...]]:
    """Load amendment → parent mapping; parent → sorted amendment ids index.

    Missing index degrades to an empty map (every event-bound classification
    then reports basis delta_only). Amendment ids are year/num shapes; order is
    by (year, num) which is a conservative temporal proxy — never assumed to be
    the keeper's event ordering.
    """
    index: dict[str, list[str]] = {}
    if not AMENDMENT_PARENTS_CSV.exists():
        return {sid: () for sid in ()}  # empty index
    for line in AMENDMENT_PARENTS_CSV.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("amendment_id"):
            continue
        amendment_id, _, parent_id = line.partition(",")
        amendment_id = amendment_id.strip()
        parent_id = parent_id.strip()
        if not (amendment_id and parent_id):
            continue
        index.setdefault(parent_id, []).append(amendment_id)
    return {sid: tuple(sorted(ids)) for sid, ids in index.items()}


def _amendment_sort_key(amendment_id: str) -> tuple[int, int]:
    year, _, num = amendment_id.partition("/")
    try:
        return (int(year), int(num))
    except ValueError:
        return (10**9, 10**9)


def _amendment_id_to_tag(amendment_id: str) -> str:
    """Render a year/num amendment id in keeper-tag shape (YYYYNNNN, num 4-digit).

    ``2023/671`` → ``20230671``. Returns ``""`` when the id is not numeric.
    """
    year, _, num = amendment_id.partition("/")
    if not (year.isdigit() and num.isdigit()):
        return ""
    return f"{year}{int(num):04d}"


def _events_in_tag_window(
    amendment_ids: tuple[str, ...],
    pre_tag: str,
    post_tag: str,
) -> tuple[str, ...]:
    """Amendment events plausibly incorporated between two keeper tags.

    Tag semantics are OPAQUE (QA3 A1), so this is a candidate-pairing window, not
    an event-proof. Empirically the tags are amendment-id-shaped and the pre tag
    numerically equals its own amendment id, so the window is
    ``pre_tag < id <= post_tag`` (pre-exclusive, post-inclusive): the amendment
    whose id equals the pre tag is already reflected in the pre snapshot, and the
    candidate event for a transition is the one under whose edition the post
    snapshot was published. Non-numeric tags never match and the window is empty.
    """
    if not (pre_tag.isdigit() and post_tag.isdigit()):
        return ()
    lo, hi = int(pre_tag), int(post_tag)
    matched: list[str] = []
    for amendment_id in amendment_ids:
        year, _, num = amendment_id.partition("/")
        if not (year.isdigit() and num.isdigit()):
            continue
        if lo < int(year) * 10000 + int(num) <= hi:
            matched.append(amendment_id)
    return tuple(matched)


def _pair_classification(
    pre_root: str,
    post_root: str,
    changed: tuple[str, ...],
    interval_events: tuple[str, ...],
    post_tag: str,
) -> tuple[str, str, str, str]:
    """Classify one consecutive snapshot pair.

    Returns ``(status, basis, paired_event_id, note)``. The classification is
    derived, never guessed:

      * identical content roots across different tags → republication. This is
        decided by the observed delta alone (basis delta_only).
      * changed addresses with NO candidate event → unresolved (delta_only).
      * changed with exactly one candidate event whose id equals the post tag →
        exact_single_event on CANDIDATE_PAIRING basis (a pairing signal, NOT
        compiled-event proof — the note says so).
      * changed with ≥2 candidate events → multi_event_snapshot.
      * changed with one event but the post tag does not pair to it → contradicted
        (the interval nominally contains an event yet the snapshot was published
        under a different tag).
    """
    if pre_root == post_root:
        return (
            SnapshotEventBindingStatus.NO_SEMANTIC_CHANGE_REPUBLICATION.value,
            BindingBasis.DELTA_ONLY.value,
            "",
            "content root identical across tags: republication or no semantic change",
        )
    if not interval_events:
        return (
            SnapshotEventBindingStatus.UNRESOLVED.value,
            BindingBasis.DELTA_ONLY.value,
            "",
            f"{len(changed)} changed address(es); no amendment event in the tag interval",
        )
    if len(interval_events) == 1:
        only_event = interval_events[0]
        paired = _amendment_id_to_tag(only_event)
        if paired and paired == post_tag:
            return (
                SnapshotEventBindingStatus.EXACT_SINGLE_EVENT.value,
                BindingBasis.CANDIDATE_PAIRING.value,
                only_event,
                "one amendment event in the tag interval and its id pairs the post "
                "tag; candidate-pairing signal — compiled-event proof required",
            )
        return (
            SnapshotEventBindingStatus.CONTRADICTED.value,
            BindingBasis.CANDIDATE_PAIRING.value,
            only_event,
            f"one event {only_event} in the tag interval but the post tag {post_tag!r} "
            "does not pair to it",
        )
    return (
        SnapshotEventBindingStatus.MULTI_EVENT_SNAPSHOT.value,
        BindingBasis.CANDIDATE_PAIRING.value,
        "",
        f"{len(interval_events)} amendment events in the tag interval; "
        "snapshot consolidates more than one event",
    )


def _compute_sv_payload_hash(sid: str, event_id: str, archive: Any) -> str:
    """Return the Swedish amender payload's source sha256, or '' when absent."""
    year, _, num = event_id.partition("/")
    if not (year.isdigit() and num.isdigit()):
        return ""
    payload = archive.get(f"finlex://sd/{year}/{num}/swe/main.xml")
    return _sha256_hex(payload) if payload is not None else ""


def _affected_set_matches_delta(
    ev_affected: tuple[str, ...],
    changed: tuple[str, ...],
) -> bool:
    """True when a compiled event's affected-address set explains the observed delta.

    The observed delta includes ancestor paths whose subtree hash changed when a
    descendant changed (e.g. §41.2's change also marks §41 and chapter 6), while
    the compiled event lists the leaf operations. So the check is ancestor-aware:
    every observed changed address must be an ancestor-or-self of some affected
    address, and every affected address must have changed (itself or via an
    ancestor in the delta). Empty sets never match.
    """
    if not ev_affected or not changed:
        return False

    def _covered_by(addr: str, roots: tuple[str, ...]) -> bool:
        return any(addr == root or root.startswith(addr + "/") for root in roots)

    if not all(_covered_by(c, ev_affected) for c in changed):
        return False
    return all(_covered_by(e, changed) for e in ev_affected)


def _compile_event_proof(
    archive: Any,
    sid: str,
    parent_index: dict[str, tuple[str, ...]],
) -> dict[str, dict[str, Any]]:
    """Compile FI events for one work via the production replay seam.

    Runs ``call_replay_xml`` (the same seam ``replay_all`` uses) for the work and
    groups the resulting ``LegalOperation`` s by their source amendment id,
    yielding per-event affected-address sets. Returns ``{amendment_id: {..}}``.
    This is the only tier that upgrades a binding to ``compiled_event_proof``.
    """
    from typing import Literal, cast

    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import (
        ReplayXmlRequest,
        ReplayXmlSinks,
        call_replay_xml,
    )

    lo_ops: list[Any] = []
    try:
        call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=sid,
                mode=cast(Literal["official_consolidation", "legal_pit"], "legal_pit"),
                quiet=True,
                build_full_products=False,
            ),
            sinks=ReplayXmlSinks(lo_ops_out=lo_ops),
        )
    # lawvm-failloud: per-work replay fault is retained in the typed _replay_error event bucket.
    except Exception as exc:  # noqa: BLE001 — per-work data fault; typed below
        return {"_replay_error": {"error": f"{type(exc).__name__}: {exc}"}}

    per_event: dict[str, dict[str, Any]] = {}
    for op in lo_ops:
        source = getattr(op, "source", None)
        statute_id = getattr(source, "statute_id", "") if source is not None else ""
        if not statute_id:
            continue
        target = getattr(op, "target", None)
        if target is None:
            continue
        address = "/".join(f"{k}:{l}" for k, l in target.path)
        bucket = per_event.setdefault(statute_id, {"affected_addresses": set(), "effective": ""})
        bucket["affected_addresses"].add(address)
        effective = getattr(source, "effective", "")
        if effective:
            bucket["effective"] = effective
    for event_id in parent_index.get(sid, ()):
        if event_id not in per_event:
            per_event.setdefault(event_id, {"affected_addresses": set(), "effective": ""})
    return {
        event_id: {
            "affected_addresses": sorted(v["affected_addresses"]),
            "effective": v["effective"],
        }
        for event_id, v in per_event.items()
        if not event_id.startswith("_")
    }


def assess(
    archive: Any,
    *,
    limit: int | None = None,
    works: list[str] | None = None,
    compile_events: bool = False,
) -> SnapshotEventAccount:
    """Run the snapshot-to-event resolver over a read-only archive.

    ``compile_events`` upgrades the event dimension to the compiled replay tier
    for every classified work (slow, per-work); it is intended for a focused
    ``--works``/``--limit`` selection, not the full corpus.
    """
    from lawvm.tools.fi_parallel_source_census import _bucket_sources

    buckets = _bucket_sources(archive)
    if works is None:
        works = sorted(buckets.work_universe())
    if limit is not None:
        works = list(works)[:limit]

    parent_index = _load_amendment_parents()
    rows: list[SnapshotEventBindingRow] = []
    status_counts: Counter = Counter()
    basis_counts: Counter = Counter()
    works_classified = 0
    pairs_classified = 0
    republications = 0
    deep_dive_errors: list[str] = []

    for sid in works:
        swe_versions = sorted(buckets.pits["swe"].get(sid, set()))
        if len(swe_versions) < 2:
            continue
        amendment_ids = parent_index.get(sid, ())

        compiled: dict[str, dict[str, Any]] = {}
        if compile_events:
            compiled = _compile_event_proof(archive, sid, parent_index)
            if "_replay_error" in compiled:
                deep_dive_errors.append(sid)

        roots: dict[str, tuple[str, dict[str, str]] | None] = {}
        for version in swe_versions:
            payload = archive.get(_pit_locator(sid, "swe", version))
            if payload is None:
                roots[version] = None
                continue
            roots[version] = _semantic_state_root(payload)

        works_classified += 1
        for pre, post in zip(swe_versions, swe_versions[1:], strict=False):
            pre_root = roots.get(pre)
            post_root = roots.get(post)
            if pre_root is None or post_root is None:
                status = SnapshotEventBindingStatus.UNRESOLVED.value
                basis = BindingBasis.DELTA_ONLY.value
                changed: tuple[str, ...] = ()
                interval_events: tuple[str, ...] = ()
                paired_event_id = ""
                note = "snapshot payload unreadable"
                effect_date = ""
                sv_payload_hash = ""
                evidence_refs = (
                    _pit_locator(sid, "swe", pre),
                    _pit_locator(sid, "swe", post),
                )
            else:
                pre_content, pre_per = pre_root
                post_content, post_per = post_root
                changed = tuple(
                    sorted(
                        addr
                        for addr in set(pre_per) | set(post_per)
                        if pre_per.get(addr) != post_per.get(addr)
                    )
                )
                interval_events = _events_in_tag_window(amendment_ids, pre, post)

                status, basis, paired_event_id, note = _pair_classification(
                    pre_content,
                    post_content,
                    changed,
                    interval_events,
                    post,
                )

                effect_date = ""
                sv_payload_hash = ""
                evidence_refs = (
                    _pit_locator(sid, "swe", pre),
                    _pit_locator(sid, "swe", post),
                )
                if compile_events:
                    candidate = paired_event_id or (
                        interval_events[0] if len(interval_events) == 1 else ""
                    )
                    event_proof = compiled.get(candidate) if candidate else None
                    if event_proof is not None:
                        ev_affected = tuple(sorted(event_proof["affected_addresses"]))
                        if _affected_set_matches_delta(ev_affected, changed):
                            status = SnapshotEventBindingStatus.EXACT_SINGLE_EVENT.value
                            basis = BindingBasis.COMPILED_EVENT_PROOF.value
                            effect_date = event_proof["effective"]
                            sv_payload_hash = _compute_sv_payload_hash(sid, candidate, archive)
                            note = (
                                "compiled replay: single event affected-address set "
                                "exactly matches the observed snapshot delta"
                            )
                            evidence_refs = (
                                *evidence_refs,
                                f"replay:{sid}",
                                f"amender:{candidate}",
                            )
                        elif ev_affected:
                            basis = BindingBasis.COMPILED_EVENT_PROOF.value
                            status = SnapshotEventBindingStatus.CONTRADICTED.value
                            note = (
                                f"compiled replay for {candidate} affects "
                                f"{sorted(ev_affected)} but the observed delta changed "
                                f"{list(changed)}"
                            )

            pre_root_entry = roots.get(pre)
            post_root_entry = roots.get(post)
            pre_root_str = pre_root_entry[0] if pre_root_entry is not None else ""
            post_root_str = post_root_entry[0] if post_root_entry is not None else ""
            rows.append(
                SnapshotEventBindingRow(
                    schema=SCHEMA,
                    work_id=sid,
                    language="swe",
                    pre_version=pre,
                    post_version=post,
                    pre_content_root=pre_root_str,
                    post_content_root=post_root_str,
                    changed_addresses=changed,
                    status=status,
                    basis=basis,
                    candidate_event_ids=interval_events,
                    paired_event_id=paired_event_id,
                    effect_date=effect_date,
                    sv_payload_hash=sv_payload_hash,
                    evidence_refs=evidence_refs,
                    note=note,
                )
            )
            pairs_classified += 1
            status_counts[status] += 1
            basis_counts[basis] += 1
            if status == SnapshotEventBindingStatus.NO_SEMANTIC_CHANGE_REPUBLICATION.value:
                republications += 1

    summary = _build_summary(
        works=works,
        status_counts=status_counts,
        basis_counts=basis_counts,
        works_classified=works_classified,
        pairs_classified=pairs_classified,
        republications=republications,
        deep_dive_errors=deep_dive_errors,
        compile_events=compile_events,
    )
    return SnapshotEventAccount(rows=rows, summary=summary)


def _build_summary(
    *,
    works: list[str],
    status_counts: Counter,
    basis_counts: Counter,
    works_classified: int,
    pairs_classified: int,
    republications: int,
    deep_dive_errors: list[str],
    compile_events: bool,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "works_classified": works_classified,
        "pairs_classified": pairs_classified,
        "statuses": dict(status_counts),
        "binding_basis": dict(basis_counts),
        "republications": republications,
        "compiled_event_proof_enabled": compile_events,
        "deep_dive_replay_errors": deep_dive_errors[:20],
        "known_gaps": [
            "Keeper version tags are OPAQUE values (QA3 A1). Tag/amendment-id pairing is a candidate signal, not event proof.",
            "Amendment events come from data/finland/amendment_parents.csv; a missing/empty index yields delta_only classification.",
            "event ordering assumes amendment-id (year/num) ordering, never the keeper's internal event order.",
            "compiled_event_proof requires the production FI replay seam (per-work, slow); the default census is delta + candidate pairing.",
            "The canonical content root is body-scoped (attachments/supplements excluded, matching the aligner gap).",
        ],
    }


def _row_to_dict(row: SnapshotEventBindingRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "language": row.language,
        "pre_version": row.pre_version,
        "post_version": row.post_version,
        "pre_content_root": row.pre_content_root,
        "post_content_root": row.post_content_root,
        "changed_addresses": list(row.changed_addresses),
        "status": row.status,
        "basis": row.basis,
        "candidate_event_ids": list(row.candidate_event_ids),
        "paired_event_id": row.paired_event_id,
        "effect_date": row.effect_date,
        "sv_payload_hash": row.sv_payload_hash,
        "evidence_refs": list(row.evidence_refs),
        "note": row.note,
    }


def _emit(account: SnapshotEventAccount, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    write_jsonl(jsonl_path, [_row_to_dict(r) for r in account.rows])
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def snapshot_events_headline(account: SnapshotEventAccount) -> str:
    s = account.summary
    statuses = s["statuses"]
    bases = s["binding_basis"]
    lines = [
        "FI↔SV snapshot-to-event binding resolver (QA3 Tranche 4, offline v0)",
        f"  works classified: {s['works_classified']}   consecutive SV snapshot pairs: {s['pairs_classified']}",
        "  binding statuses:",
        *[f"    {k}: {statuses.get(k, 0)}" for k in (
            "exact_single_event", "no_semantic_change_republication",
            "multi_event_snapshot", "same_state_as_previous",
            "unresolved", "contradicted",
        )],
        f"  binding basis: {dict(bases)}",
        f"  republications (identical content root across tags): {s['republications']}",
        f"  compiled-event proof enabled: {s['compiled_event_proof_enabled']}",
    ]
    return "\n".join(lines)


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    limit = getattr(args, "limit", None)
    works = getattr(args, "works", None)
    compile_events = bool(getattr(args, "compile_events", False))
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        account = assess(archive, limit=limit, works=works, compile_events=compile_events)
    finally:
        archive.close()

    jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        print(json.dumps(account.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(snapshot_events_headline(account))
    print(f"  wrote {len(account.rows)} binding rows → {jsonl_path}")
    print(f"  wrote summary                 → {summary_path}")
    return 0
