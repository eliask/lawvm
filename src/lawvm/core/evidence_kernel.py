"""EvidenceKernel — trusted evaluator for declarative evidence policies.

Piece 3 of Step 2 (UNIFIED_PROVENANCE_GRAPH_DESIGN_v3.md §5 + §13).

``authorize()`` is the single trusted entry point.  It is a pure function:
  same (subject, profile, policy, graph, assertion_index, attestation_index, at)
  → identical AuthorizationResult, bit-for-bit.

The graph is the evidence population.  Supplied indexes are that snapshot's
assertion and attestation nodes, content-addressed by each node payload hash.
A different index is rejected.  Policy satisfaction is not a mutation permit.

Design constraints (§12 anti-patterns)
---------------------------------------
  - NO mutation of graph nodes or edges.
  - NO arbitrary Python predicates — evaluator interprets declarative DSL only.
  - Unknown ``PolicyExpr.op`` raises ValueError immediately (§12.3).
  - ``evidence_bundle_hash`` commits ``graph.snapshot_hash`` and the consulted
    subgraph of that same snapshot, not a side population.
  - ``graph.snapshot_hash`` must be the hash of that graph. A root copied
    from another graph is rejected before any bundle is authorized.
  - An attestation satisfies the queried subject only when the artifact
    reference it committed equals that subject. An edge does not replace it.
  - NO producer-kind precedence rules (§12.4).

AGENTS.md §1.10: no broad try/except.
"""
import hashlib
from lawvm.substrate.canonical_json import JsonValue
import json
from dataclasses import dataclass
from datetime import datetime
from collections.abc import Mapping

from lawvm.core.compile_result import StrictProfile
from lawvm.core.evidence_policy import (
    KNOWN_OPS,
    EvidenceGraphPredicate,
    IndependenceDimension,
    PolicyExpr,
    check_independence,
)
from lawvm.core.provenance_graph import (
    ArtifactRef,
    Producer,
    ProvenanceAssertion,
    ProvenanceAttestation,
    ProvenanceGraph,
    SourceRef,
    _graph_snapshot_canonical,
    _sha256,
    assertion_canonical_payload,
    attestation_canonical_payload,
)

# Recursive structural JSON type for proof-verdict inputs. Constraining this
# (instead of the old ``Json = object`` escape hatch) keeps ``ty`` checking the
# shapes that flow through the trusted evaluator.
def _producer_field_value(producer: Producer, field_name: str) -> JsonValue | None:
    match field_name:
        case "producer_id":
            return producer.producer_id
        case "producer_kind":
            return producer.producer_kind
        case "public_key":
            return producer.public_key
        case "metadata":
            return producer.metadata
        case _:
            return None


def _material_identity(material: ArtifactRef | SourceRef) -> str:
    if type(material) is ArtifactRef:
        return material.artifact_id
    if type(material) is SourceRef:
        return material.artifact_digest
    raise TypeError(
        f"attestation material must be ArtifactRef or SourceRef, got {type(material).__name__!r}"
    )

# Stable owner for malformed declarative arguments.  The evaluator is an
# authority boundary: coercing an arbitrary JSON value (for example ``"false"``
# or ``"2"``) into an operator argument can change whether a policy authorizes
# a claim.  Keep those failures distinguishable from an unsatisfied, but well
# formed, policy clause.
EVIDENCE_KERNEL_OPERATOR_ARGUMENTS_RULE_ID = "evidence_kernel.operator_arguments"
EVIDENCE_KERNEL_EDGE_PAYLOAD_RULE_ID = (
    "evidence_kernel.consumed_by_build_edge_payload"
)
EVIDENCE_KERNEL_SNAPSHOT_RULE_ID = "evidence_kernel.evidence_snapshot"


# ---------------------------------------------------------------------------
# AuthorizationResult
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorizationResult:
    """Outcome of one authorization call.

    ``authorized`` is True iff all required clauses are satisfied and no
    forbidden clauses are present.  The hashes allow downstream consumers to
    verify that this result was produced from the expected graph state.
    """

    subject: ArtifactRef
    policy_id: str
    profile_name: str
    authorized: bool
    satisfied_clauses: tuple[str, ...]
    unsatisfied_clauses: tuple[str, ...]
    forbidden_present: tuple[str, ...]
    evidence_bundle_hash: str


# ---------------------------------------------------------------------------
# One evidence snapshot
# ---------------------------------------------------------------------------


def _snapshot_error(reason: str, *, type_error: bool = False) -> ValueError | TypeError:
    message = (
        "EvidenceKernel: evidence index is not the graph population; "
        f"{reason}; rule_id={EVIDENCE_KERNEL_SNAPSHOT_RULE_ID}"
    )
    if type_error:
        return TypeError(message)
    return ValueError(message)


def _content_digest(canonical_payload: str) -> str:
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


def _require_graph_root(graph: ProvenanceGraph) -> None:
    """Reject a snapshot root that is not the hash of this graph."""

    recomputed = _sha256(_graph_snapshot_canonical(graph.nodes, graph.edges))
    if recomputed != graph.snapshot_hash:
        raise ValueError(
            "EvidenceKernel: graph snapshot_hash is not the hash of this graph; "
            f"recomputed {recomputed!r}, graph carries {graph.snapshot_hash!r}; "
            f"rule_id={EVIDENCE_KERNEL_SNAPSHOT_RULE_ID}"
        )


def _require_unique_node_ids(graph: ProvenanceGraph) -> None:
    seen: set[str] = set()
    for node in graph.nodes:
        if node.node_id in seen:
            raise _snapshot_error(
                f"graph has duplicate node_id {node.node_id!r}"
            )
        seen.add(node.node_id)


def _reject_non_mapping_index(
    index: Mapping[str, ProvenanceAssertion] | Mapping[str, ProvenanceAttestation],
    name: str,
) -> None:
    if not isinstance(index, Mapping) or isinstance(index, (str, bytes)):
        raise _snapshot_error(
            f"{name} must be a mapping",
            type_error=True,
        )


def _bind_evidence_snapshot(
    graph: ProvenanceGraph,
    assertion_index: Mapping[str, ProvenanceAssertion],
    attestation_index: Mapping[str, ProvenanceAttestation],
) -> tuple[
    dict[str, ProvenanceAssertion],
    dict[str, ProvenanceAttestation],
]:
    """Own the graph's assertion and attestation population.

    Indexes are a lookup of that population, not a second evidence source.
    A missing, foreign, or differently committed entry is rejected.
    """

    _require_unique_node_ids(graph)
    _reject_non_mapping_index(assertion_index, "assertion_index")
    _reject_non_mapping_index(attestation_index, "attestation_index")
    assertion_nodes = {
        node.node_id: node
        for node in graph.nodes
        if node.node_type == "assertion"
    }
    attestation_nodes = {
        node.node_id: node
        for node in graph.nodes
        if node.node_type == "attestation"
    }
    if set(assertion_index) != set(assertion_nodes):
        raise _snapshot_error(
            "assertion_index keys "
            f"{sorted(str(key) for key in assertion_index)!r} are not the graph "
            f"assertion nodes {sorted(assertion_nodes)!r}"
        )
    if set(attestation_index) != set(attestation_nodes):
        raise _snapshot_error(
            "attestation_index keys "
            f"{sorted(str(key) for key in attestation_index)!r} are not the graph "
            f"attestation nodes {sorted(attestation_nodes)!r}"
        )
    owned_assertions: dict[str, ProvenanceAssertion] = {}
    for node_id, node in assertion_nodes.items():
        assertion = assertion_index[node_id]
        if type(assertion) is not ProvenanceAssertion:
            raise _snapshot_error(
                f"assertion_index[{node_id!r}] must be a ProvenanceAssertion",
                type_error=True,
            )
        if assertion.assertion_id != node.node_id:
            raise _snapshot_error(
                f"assertion {assertion.assertion_id!r} does not match "
                f"graph node {node.node_id!r}"
            )
        digest = _content_digest(assertion_canonical_payload(assertion))
        if node.payload_hash != digest:
            raise _snapshot_error(
                f"assertion node {node.node_id!r} payload_hash does not commit "
                "the indexed assertion"
            )
        owned_assertions[node_id] = assertion
    owned_attestations: dict[str, ProvenanceAttestation] = {}
    for node_id, node in attestation_nodes.items():
        attestation = attestation_index[node_id]
        if type(attestation) is not ProvenanceAttestation:
            raise _snapshot_error(
                f"attestation_index[{node_id!r}] must be a ProvenanceAttestation",
                type_error=True,
            )
        if attestation.attestation_id != node.node_id:
            raise _snapshot_error(
                f"attestation {attestation.attestation_id!r} does not match "
                f"graph node {node.node_id!r}"
            )
        digest = _content_digest(attestation_canonical_payload(attestation))
        if node.payload_hash != digest:
            raise _snapshot_error(
                f"attestation node {node.node_id!r} payload_hash does not commit "
                "the indexed attestation"
            )
        owned_attestations[node_id] = attestation
    return owned_assertions, owned_attestations


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def authorize(
    subject: ArtifactRef,
    profile: StrictProfile,
    policy: EvidenceGraphPredicate,
    graph: ProvenanceGraph,
    *,
    assertion_index: Mapping[str, ProvenanceAssertion],
    attestation_index: Mapping[str, ProvenanceAttestation],
    at: datetime,
) -> AuthorizationResult:
    """Evaluate evidence policy for ``subject`` under ``profile``.

    Parameters
    ----------
    subject:
        The assertion (or other artifact) being authorized.
    profile:
        StrictProfile that governs which channels are admitted.
    policy:
        EvidenceGraphPredicate describing required + forbidden clauses.
    graph:
        Full provenance graph.
    assertion_index:
        assertion_id → ProvenanceAssertion mapping for O(1) lookup.
    attestation_index:
        attestation_id → ProvenanceAttestation mapping for O(1) lookup.
    at:
        Evaluation timestamp (for within_time checks).

    Returns
    -------
    AuthorizationResult — pure, deterministic, no side effects.

    ``authorized`` reports policy satisfaction only.  It does not permit
    mutation.  ``graph.snapshot_hash`` must be the hash of ``graph`` itself.
    ``assertion_index`` and ``attestation_index`` must be the graph's own
    assertion and attestation nodes; any other population is rejected
    before evaluation.
    """
    _require_graph_root(graph)
    owned_assertions, owned_attestations = _bind_evidence_snapshot(
        graph,
        assertion_index,
        attestation_index,
    )
    ctx = _EvalContext(
        subject=subject,
        graph=graph,
        assertion_index=owned_assertions,
        attestation_index=owned_attestations,
        at=at,
        consulted_node_ids=set(),
        consulted_edge_ids=set(),
    )

    satisfied: list[str] = []
    unsatisfied: list[str] = []
    forbidden_present: list[str] = []

    for expr in policy.required:
        label = _expr_label(expr)
        if _eval_expr(expr, ctx):
            satisfied.append(label)
        else:
            unsatisfied.append(label)

    for expr in policy.forbidden:
        label = _expr_label(expr)
        if _eval_expr(expr, ctx):
            forbidden_present.append(label)

    authorized = not unsatisfied and not forbidden_present

    bundle_hash = _compute_bundle_hash(
        graph, ctx.consulted_node_ids, ctx.consulted_edge_ids
    )

    return AuthorizationResult(
        subject=subject,
        policy_id=policy.predicate_id,
        profile_name=profile.name,
        authorized=authorized,
        satisfied_clauses=tuple(satisfied),
        unsatisfied_clauses=tuple(unsatisfied),
        forbidden_present=tuple(forbidden_present),
        evidence_bundle_hash=bundle_hash,
    )


# ---------------------------------------------------------------------------
# Internal evaluation context
# ---------------------------------------------------------------------------


@dataclass(match_args=False)
class _EvalContext:
    subject: ArtifactRef
    graph: ProvenanceGraph
    assertion_index: Mapping[str, ProvenanceAssertion]
    attestation_index: Mapping[str, ProvenanceAttestation]
    at: datetime
    consulted_node_ids: set[str]
    consulted_edge_ids: set[str]


# ---------------------------------------------------------------------------
# DSL evaluator
# ---------------------------------------------------------------------------


def _expr_label(expr: PolicyExpr) -> str:
    """Human-readable label for a PolicyExpr, used in satisfied/unsatisfied clause lists."""
    kind = expr.args.get("attestation_kind") or ""
    if kind:
        return f"{expr.op}:{kind}"
    return expr.op


def _eval_expr(expr: PolicyExpr, ctx: _EvalContext) -> bool:
    op = expr.op
    if op not in KNOWN_OPS:
        raise ValueError(
            f"EvidenceKernel: unknown PolicyExpr op {op!r}. "
            f"Known ops: {sorted(KNOWN_OPS)}"
        )
    if any(not isinstance(key, str) for key in expr.args):
        raise TypeError(
            "EvidenceKernel: PolicyExpr args must have string keys; "
            f"rule_id={EVIDENCE_KERNEL_OPERATOR_ARGUMENTS_RULE_ID}"
        )
    if op == "exists":
        return _eval_exists(expr.args, ctx)
    if op == "none":
        return _eval_none(expr.args, ctx)
    if op == "count_distinct_at_least":
        return _eval_count_distinct_at_least(expr.args, ctx)
    if op == "all":
        return _eval_all(expr.args, ctx)
    if op == "within_time":
        return _eval_within_time(expr.args, ctx)
    if op == "signed_by":
        return _eval_signed_by(expr.args, ctx)
    if op == "not_retracted":
        return _eval_not_retracted(expr.args, ctx)
    if op == "reachable":
        return _eval_reachable(expr.args, ctx)
    if op == "independent":
        return _eval_independent(expr.args, ctx)
    if op == "materials_match_dependencies":
        return _eval_materials_match_dependencies(expr.args, ctx)
    raise ValueError(f"EvidenceKernel: unhandled op {op!r}")


# ---------------------------------------------------------------------------
# Per-op implementations
# ---------------------------------------------------------------------------


_SUBJECT_SELECTING_EDGE_TYPES = frozenset({
    "validates",
    "reviews",
    "refutes",
    "retracts",
    "supersedes",
    "disputes",
})


def _committed_subject_matches(committed: ArtifactRef, queried: ArtifactRef) -> bool:
    """True when both references are the same artifact type, id, and content hash.

    A shared artifact id is not the subject. Content hash and artifact type
    are part of the reference the attestation committed.
    """

    return (
        committed.artifact_type == queried.artifact_type
        and committed.artifact_id == queried.artifact_id
        and committed.content_hash == queried.content_hash
    )


def _attestations_for_subject(ctx: _EvalContext) -> list[ProvenanceAttestation]:
    """Return attestations committed to the queried artifact reference.

    An edge can point at an attestation, but it does not supply the subject.
    The attestation counts only when its committed reference matches.
    """
    queried = ctx.subject
    subject_id = queried.artifact_id
    result: list[ProvenanceAttestation] = []
    for edge in ctx.graph.edges:
        if edge.edge_type not in _SUBJECT_SELECTING_EDGE_TYPES:
            continue
        edge_names_id = (
            edge.src_node_id == subject_id
            or edge.payload.get("subject_id") == subject_id
        )
        if not edge_names_id:
            continue
        attest = ctx.attestation_index.get(edge.dst_node_id)
        if attest is None or not _committed_subject_matches(attest.subject, queried):
            continue
        ctx.consulted_edge_ids.add(edge.edge_id)
        ctx.consulted_node_ids.add(edge.dst_node_id)
        result.append(attest)
    for attest in ctx.attestation_index.values():
        if _committed_subject_matches(attest.subject, queried):
            ctx.consulted_node_ids.add(attest.attestation_id)
            result.append(attest)
    # Deduplicate (subject scan may overlap edge scan)
    seen: set[str] = set()
    deduped = []
    for a in result:
        if a.attestation_id not in seen:
            seen.add(a.attestation_id)
            deduped.append(a)
    return deduped


def _filter_attestations(
    attestations: list[ProvenanceAttestation],
    kind: str | None,
    filters: Mapping[str, JsonValue],
) -> list[ProvenanceAttestation]:
    """Filter attestations by kind and payload filter matches."""
    out = []
    for a in attestations:
        if kind is not None and a.attestation_kind != kind:
            continue
        match = True
        for k, v in filters.items():
            if k == "attestation_kind":
                continue
            # Check producer fields
            if k.startswith("producer."):
                field = k[len("producer."):]
                actual = _producer_field_value(a.producer, field)
                if actual != v:
                    match = False
                    break
            elif _payload_path_value(a.payload, k) != v:
                match = False
                break
        if match:
            out.append(a)
    return out


def _argument_error(
    op: str,
    name: str,
    reason: str,
    *,
    type_error: bool = False,
) -> ValueError | TypeError:
    message = (
        f"EvidenceKernel: invalid {op!r} argument {name!r}: {reason}; "
        f"rule_id={EVIDENCE_KERNEL_OPERATOR_ARGUMENTS_RULE_ID}"
    )
    if type_error:
        return TypeError(message)
    return ValueError(message)


def _required_argument(args: Mapping[str, JsonValue], op: str, name: str) -> JsonValue:
    if name not in args:
        raise _argument_error(op, name, "argument is required")
    return args[name]


def _string_argument(
    args: Mapping[str, JsonValue], op: str, name: str, *, allow_empty: bool = False
) -> str:
    raw = _required_argument(args, op, name)
    if type(raw) is not str:
        raise _argument_error(op, name, "must be a string", type_error=True)
    if not allow_empty and not raw:
        raise _argument_error(op, name, "must be non-empty")
    return raw


def _optional_string_argument(
    args: Mapping[str, JsonValue], op: str, name: str
) -> str | None:
    if name not in args or args[name] is None:
        return None
    raw = args[name]
    if type(raw) is not str:
        raise _argument_error(op, name, "must be a string or null", type_error=True)
    if not raw:
        raise _argument_error(op, name, "must be non-empty when provided")
    return raw


def _string_sequence_argument(
    args: Mapping[str, JsonValue], op: str, name: str, *, allow_empty: bool = False
) -> tuple[str, ...]:
    raw = _required_argument(args, op, name)
    if not isinstance(raw, (list, tuple)):
        raise _argument_error(op, name, "must be an array of strings", type_error=True)
    values: list[str] = []
    for index, item in enumerate(raw):
        if type(item) is not str:
            raise _argument_error(
                op,
                name,
                f"item {index} must be a string",
                type_error=True,
            )
        if not item:
            raise _argument_error(op, name, f"item {index} must be non-empty")
        values.append(item)
    if not allow_empty and not values:
        raise _argument_error(op, name, "must contain at least one item")
    return tuple(values)


def _eval_exists(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    kind = _string_argument(args, "exists", "attestation_kind")
    attestations = _attestations_for_subject(ctx)
    filtered = _filter_attestations(attestations, kind, args)
    return len(filtered) > 0


def _eval_none(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    kind = _string_argument(args, "none", "attestation_kind")
    attestations = _attestations_for_subject(ctx)
    filtered = _filter_attestations(attestations, kind, args)
    return len(filtered) == 0


def _eval_count_distinct_at_least(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    kind = _string_argument(args, "count_distinct_at_least", "attestation_kind")
    path = _string_argument(args, "count_distinct_at_least", "path")
    n = _int_arg(args, "count_distinct_at_least", "n")
    attestations = _attestations_for_subject(ctx)
    filtered = _filter_attestations(attestations, kind, {})
    values: set[str] = set()
    for a in filtered:
        val = _extract_path_value(a, path)
        if val is not None:
            values.add(str(val))
    return len(values) >= n


def _int_arg(args: Mapping[str, JsonValue], op: str, name: str) -> int:
    raw = _required_argument(args, op, name)
    if type(raw) is not int:
        raise _argument_error(op, name, "must be an integer", type_error=True)
    if raw < 0:
        raise _argument_error(op, name, "must be non-negative")
    return raw


def _as_json_mapping(value: JsonValue) -> Mapping[str, JsonValue] | None:
    """Return an immutable JSON object, including ``FrozenDict``.

    Policy paths must not require a builtin ``dict``.  ``str`` is not a
    mapping.  Sequences are not descended into as objects.
    """

    if isinstance(value, Mapping):
        return value
    return None


def _payload_path_value(payload: Mapping[str, JsonValue], path: str) -> JsonValue | None:
    current: JsonValue = payload
    for part in path.split("."):
        mapping = _as_json_mapping(current)
        if mapping is None or part not in mapping:
            return None
        current = mapping[part]
    return current


def _extract_path_value(a: ProvenanceAttestation, path: str) -> JsonValue | None:
    if path.startswith("producer."):
        field = path[len("producer."):]
        return _producer_field_value(a.producer, field)
    return _payload_path_value(a.payload, path)


def _eval_all(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    sub_op = _string_argument(args, "all", "sub_op")
    if sub_op == "materials_match_dependencies":
        return _eval_materials_match_dependencies_all(ctx)
    raise _argument_error(
        "all",
        "sub_op",
        "unsupported sub-operation; only 'materials_match_dependencies' is admitted",
    )


def _eval_within_time(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    interval_start_str = _string_argument(args, "within_time", "interval_start")
    interval_end_str = _optional_string_argument(args, "within_time", "interval_end")
    try:
        interval_start = datetime.fromisoformat(interval_start_str)
        interval_end = (
            datetime.fromisoformat(interval_end_str)
            if interval_end_str is not None
            else None
        )
    except ValueError as exc:
        raise ValueError(
            "EvidenceKernel: within_time interval must use ISO-8601 timestamps; "
            f"rule_id={EVIDENCE_KERNEL_OPERATOR_ARGUMENTS_RULE_ID}"
        ) from exc
    if interval_end is not None and interval_end < interval_start:
        raise _argument_error(
            "within_time", "interval_end", "must not precede interval_start"
        )
    attestations = _attestations_for_subject(ctx)
    if not attestations:
        return False
    for a in attestations:
        ts = a.produced_at
        if ts < interval_start:
            return False
        if interval_end is not None and ts > interval_end:
            return False
    return True


def _eval_signed_by(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    """Refuse authorization from signature metadata.

    A public-key string equal to the requested keyring is not a verified
    signature. No signer-verification owner is admitted on this predicate.
    """
    _string_argument(args, "signed_by", "keyring")
    del ctx
    return False


def _eval_not_retracted(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    subject_arg = _string_argument(args, "not_retracted", "subject")
    if subject_arg == "self":
        attestations = _attestations_for_subject(ctx)
    else:
        # Look up by the given subject id
        ref_id = subject_arg
        attestations = [
            a for a in ctx.attestation_index.values()
            if a.subject.artifact_id == ref_id
        ]
    for a in attestations:
        if a.attestation_kind == "retracted":
            return False
    return True


def _eval_reachable(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    target_subject = _string_argument(args, "reachable", "subject")
    edge_types = frozenset(
        _string_sequence_argument(
            args, "reachable", "edge_types", allow_empty=True
        )
    )
    start_id = ctx.subject.artifact_id
    visited: set[str] = set()
    queue = [start_id]
    while queue:
        current = queue.pop()
        if current in visited:
            continue
        visited.add(current)
        ctx.consulted_node_ids.add(current)
        if current == target_subject:
            return True
        for edge in ctx.graph.edges:
            if edge.src_node_id == current and (not edge_types or edge.edge_type in edge_types):
                ctx.consulted_edge_ids.add(edge.edge_id)
                queue.append(edge.dst_node_id)
    return False


def _eval_independent(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    kind = _string_argument(args, "independent", "attestation_kind")
    by_strs = _string_sequence_argument(args, "independent", "by")
    attestations = _attestations_for_subject(ctx)
    filtered = _filter_attestations(attestations, kind, {})
    dims: list[IndependenceDimension] = []
    for s in by_strs:
        try:
            dims.append(IndependenceDimension(s))
        except ValueError as exc:
            raise _argument_error(
                "independent", "by", f"unknown independence dimension {s!r}"
            ) from exc
    return check_independence(tuple(filtered), tuple(dims))


def _eval_materials_match_dependencies(args: Mapping[str, JsonValue], ctx: _EvalContext) -> bool:
    if args:
        raise _argument_error(
            "materials_match_dependencies",
            "args",
            "does not accept operator arguments",
        )
    subject_id = ctx.subject.artifact_id
    assertion = ctx.assertion_index.get(subject_id)
    if assertion is None:
        return True
    dep_ids = frozenset(r.artifact_id for r in assertion.dependency_refs)
    attestations = _attestations_for_subject(ctx)
    for a in attestations:
        material_ids = frozenset(
            _material_identity(m)
            for m in a.materials
        )
        if material_ids and not material_ids.issubset(dep_ids | {subject_id}):
            return False
    return True


def _eval_materials_match_dependencies_all(ctx: _EvalContext) -> bool:
    return _eval_materials_match_dependencies({}, ctx)


# ---------------------------------------------------------------------------
# Evidence bundle hash
# ---------------------------------------------------------------------------


def _compute_bundle_hash(
    graph: ProvenanceGraph,
    consulted_node_ids: set[str],
    consulted_edge_ids: set[str],
) -> str:
    """SHA-256 of the consulted subgraph in canonical order."""
    nodes = sorted(
        (n for n in graph.nodes if n.node_id in consulted_node_ids),
        key=lambda n: n.node_id,
    )
    edges = sorted(
        (e for e in graph.edges if e.edge_id in consulted_edge_ids),
        key=lambda e: e.edge_id,
    )
    payload: dict[str, JsonValue] = {
        "snapshot_hash": graph.snapshot_hash,
        "nodes": [
            {
                "node_id": n.node_id,
                "node_type": n.node_type,
                "payload_hash": n.payload_hash,
            }
            for n in nodes
        ],
        "edges": [
            {
                "edge_id": e.edge_id,
                "edge_type": e.edge_type,
                "src": e.src_node_id,
                "dst": e.dst_node_id,
            }
            for e in edges
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Convenience: query retraction taint across builds (Piece 4 helper)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BuildTaintFinding:
    """One tainted build ID and the retracted assertion that taints it."""

    build_id: str
    retracted_assertion_id: str
    retraction_attestation_id: str


def query_retraction_taint(
    graph: ProvenanceGraph,
    build_ids: tuple[str, ...],
    attestation_index: Mapping[str, ProvenanceAttestation],
) -> tuple[BuildTaintFinding, ...]:
    """Compute retraction taint for the given build IDs at query time.

    No stored taint in graph nodes (§9 of design memo).  Walks the graph to
    find retracted assertions consumed by any of the given builds.
    """
    retracted_ids: set[str] = set()
    for attest in attestation_index.values():
        if attest.attestation_kind == "retracted":
            retracted_ids.add(attest.subject.artifact_id)

    findings: list[BuildTaintFinding] = []
    for edge in graph.edges:
        if edge.edge_type == "consumed_by_build":
            if not isinstance(edge.payload, Mapping):
                raise ValueError(
                    "consumed_by_build edge payload must be a mapping; "
                    f"edge_id={edge.edge_id!r}; "
                    f"rule_id={EVIDENCE_KERNEL_EDGE_PAYLOAD_RULE_ID}"
                )
            raw_build_id = edge.payload.get("build_id")
            if type(raw_build_id) is not str or not raw_build_id:
                raise ValueError(
                    "consumed_by_build edge payload.build_id must be an exact "
                    "non-empty string; "
                    f"edge_id={edge.edge_id!r}; "
                    f"rule_id={EVIDENCE_KERNEL_EDGE_PAYLOAD_RULE_ID}"
                )
            build_id = raw_build_id
            if build_id in build_ids:
                assertion_id = edge.src_node_id
                if assertion_id in retracted_ids:
                    # Find the retraction attestation
                    retraction_id = ""
                    for attest in attestation_index.values():
                        if (
                            attest.attestation_kind == "retracted"
                            and attest.subject.artifact_id == assertion_id
                        ):
                            retraction_id = attest.attestation_id
                            break
                    findings.append(
                        BuildTaintFinding(
                            build_id=build_id,
                            retracted_assertion_id=assertion_id,
                            retraction_attestation_id=retraction_id,
                        )
                    )

    return tuple(sorted(findings, key=lambda f: (f.build_id, f.retracted_assertion_id)))
