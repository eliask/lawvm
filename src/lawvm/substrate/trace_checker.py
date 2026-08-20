"""Independent checker for the certified tree-transition trace.

This module owns the *L3* side of the certificate boundary described by
``notes/CERTIFIED_TREE_TRANSITION_TRACE_V0.md``.  It folds declared tree
patches over an explicitly supplied covering state and checks the resulting
state roots and checkpoints.  It never parses legal prose, lowers operations,
or calls the replay engine; source-to-operation meaning therefore remains a
separate (and deliberately open) assurance axis.

The input is already decoded JSON objects.  A bundle reader is responsible for
checking the transport ``{object_hash, object}`` wrapper and for supplying the
committed roots.  Keeping that boundary explicit prevents this checker from
silently becoming a second pack loader or replay kernel.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.substrate.roots import RootError, leaf_hash, seq_root, set_root

TRACE_SCHEMA_V0 = "lawvm.certified_tree_transition.v0"
TRACE_SCHEMA_V1 = "lawvm.certified_tree_transition.v1"
TRACE_TRACE_ROOT_DOMAIN = "lawvm.certified_tree_transition_trace.v0"
TRACE_TRANSITION_DOMAIN = "lawvm.certified_tree_transition.v0"
TRACE_CONTENT_ROOT_DOMAIN = "lawvm.content_blobs.v0"
TRACE_CONTENT_DOMAIN = "lawvm.content_blob.v0"
TRACE_SOURCE_UNIT_COVERAGE_DOMAIN = "lawvm.source_unit_coverage.v0"
TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN = (
    "lawvm.potential_operation_coverage.v0"
)
TRACE_COVERAGE_DOMAIN = "lawvm.coverage.v0"
TRACE_STATE_ROOT_DOMAIN = "lawvm.state_root.v0"
TRACE_MATERIALIZATION_DOMAIN = "lawvm.materialization_index.v0"
TRACE_SOURCE_ANCHOR_RESIDUAL_KIND = "source_anchor_unavailable"
TRACE_SOURCE_ANCHOR_RESIDUAL_CODE = "CERT.SOURCE_ANCHOR_UNAVAILABLE"

_ACTIONS = frozenset(("set_subtree", "delete_subtree"))
_TRACE_SCHEMAS = frozenset((TRACE_SCHEMA_V0, TRACE_SCHEMA_V1))


class TraceCheckStatus(StrEnum):
    """Outcome of the independent trace fold."""

    VALID = "VALID"
    INVALID = "INVALID"
    UNCHECKABLE_MISSING_ARTIFACTS = "UNCHECKABLE_MISSING_ARTIFACTS"


class TraceViolationCode(StrEnum):
    """Closed, self-evidencing failure vocabulary for this checker."""

    MALFORMED_ROW = "TRACE.MALFORMED_ROW"
    UNKNOWN_SCHEMA = "TRACE.UNKNOWN_SCHEMA"
    SEQUENCE_ORDER_VIOLATION = "TRACE.SEQUENCE_ORDER_VIOLATION"
    TRANSITION_ID_MISMATCH = "TRACE.TRANSITION_ID_MISMATCH"
    CHANGE_DATE_UNDECLARED = "TRACE.CHANGE_DATE_UNDECLARED"
    DUPLICATE_LEAF = "TRACE.DUPLICATE_LEAF"
    DUPLICATE_TARGET_IN_BATCH = "TRACE.DUPLICATE_TARGET_IN_BATCH"
    UNKNOWN_ACTION = "TRACE.UNKNOWN_ACTION"
    PRECONDITION_VIOLATION = "TRACE.PRECONDITION_VIOLATION"
    PRE_HASH_MISMATCH = "TRACE.PRE_HASH_MISMATCH"
    POST_HASH_MISMATCH = "TRACE.POST_HASH_MISMATCH"
    PAYLOAD_HASH_MISMATCH = "TRACE.PAYLOAD_HASH_MISMATCH"
    PAYLOAD_BLOB_MISSING = "TRACE.PAYLOAD_BLOB_MISSING"
    BLOB_HASH_MISMATCH = "TRACE.BLOB_HASH_MISMATCH"
    BLOB_DECODE_FAILURE = "TRACE.BLOB_DECODE_FAILURE"
    SOURCE_ANCHOR_MISSING = "TRACE.SOURCE_ANCHOR_MISSING"
    SOURCE_ANCHOR_INVALID = "TRACE.SOURCE_ANCHOR_INVALID"
    CHECKPOINT_MISMATCH = "TRACE.CHECKPOINT_MISMATCH"
    CHECKPOINT_DATE_MISMATCH = "TRACE.CHECKPOINT_DATE_MISMATCH"
    ROOT_MISMATCH = "TRACE.ROOT_MISMATCH"
    MISSING_ARTIFACT = "TRACE.MISSING_ARTIFACT"
    COVERAGE_MALFORMED_ROW = "TRACE.COVERAGE_MALFORMED_ROW"
    COVERAGE_DUPLICATE_UNIT = "TRACE.COVERAGE_DUPLICATE_UNIT"
    COVERAGE_LINK_MISMATCH = "TRACE.COVERAGE_LINK_MISMATCH"
    COVERAGE_COMPILED_WITHOUT_TRANSITION = (
        "TRACE.COVERAGE_COMPILED_WITHOUT_TRANSITION"
    )


@dataclass(frozen=True, slots=True, match_args=False)
class TraceViolation:
    """One typed, self-evidencing trace failure."""

    code: TraceViolationCode
    subject: str
    detail: str
    transition_id: str = ""
    expected: str | None = None
    actual: str | None = None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
        }
        if self.transition_id:
            body["transition_id"] = self.transition_id
        if self.expected is not None:
            body["expected"] = self.expected
        if self.actual is not None:
            body["actual"] = self.actual
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class TraceCheckInput:
    """Decoded trace artifacts and their optional committed expectations.

    ``initial_state`` maps addresses to bare or ``sha256:`` subtree hashes.  A
    missing mapping is intentionally equivalent to an empty covering state,
    matching the v0 Finland exporter family.  ``source_bytes`` and
    ``source_anchor_residuals`` are explicit because source anchoring is an
    independent availability/evidence axis, not a hidden loader dependency.
    """

    transition_rows: tuple[Mapping[str, JsonValue], ...]
    checkpoint_rows: tuple[Mapping[str, JsonValue], ...]
    content_blob_rows: tuple[Mapping[str, JsonValue], ...] = ()
    source_unit_coverage_rows: tuple[Mapping[str, JsonValue], ...] = ()
    potential_operation_coverage_rows: tuple[Mapping[str, JsonValue], ...] = ()
    residual_rows: tuple[Mapping[str, JsonValue], ...] = ()
    # The current JSONL trace stores the row schema in the artifact manifest,
    # not redundantly on every row.  A present row-level schema is still
    # checked against this context value.
    transition_schema: str = TRACE_SCHEMA_V1
    initial_state: Mapping[str, str] = field(default_factory=dict)
    declared_change_dates: tuple[str, ...] | None = None
    source_bytes: Mapping[str, bytes] = field(default_factory=dict)
    source_anchor_residuals: frozenset[tuple[str, str]] = frozenset()
    require_source_anchors: bool = True
    expected_transition_root: str | None = None
    expected_content_blobs_root: str | None = None
    expected_materialization_root: str | None = None
    expected_source_unit_coverage_root: str | None = None
    expected_potential_operation_coverage_root: str | None = None
    expected_coverage_root: str | None = None


@dataclass(frozen=True, slots=True, match_args=False)
class TraceCheckResult:
    """Independent L3 result; no field in this carrier grants replay authority."""

    status: TraceCheckStatus
    violations: tuple[TraceViolation, ...]
    transition_root: str | None = None
    content_blobs_root: str | None = None
    materialization_root: str | None = None
    source_unit_coverage_root: str | None = None
    potential_operation_coverage_root: str | None = None
    coverage_root: str | None = None
    final_state_root: str | None = None
    source_anchor_check_performed: bool = False

    @property
    def valid(self) -> bool:
        return self.status is TraceCheckStatus.VALID

    def has_code(self, code: TraceViolationCode) -> bool:
        return any(item.code is code for item in self.violations)


@dataclass(frozen=True, slots=True, match_args=False)
class _Transition:
    schema: str
    transition_id: str
    sequence: int
    effective_date: str
    action: str
    target_address: str
    pre_hash: str
    post_hash: str
    payload_hash: str
    source_refs: tuple[str, ...]
    source_anchors: tuple[Mapping[str, JsonValue], ...]
    certified_core: Mapping[str, JsonValue]
    leaf_hash: str


@dataclass(frozen=True, slots=True, match_args=False)
class _Checkpoint:
    date: str
    tree_hash: str
    active_unit_count: int
    row: Mapping[str, JsonValue]


def check_certified_trace(trace: TraceCheckInput) -> TraceCheckResult:
    """Run the independent L3 trace fold.

    Invalid rows are retained in the violation list.  Once a transition's
    precondition or payload check fails, the state fold stops at that row so
    later checkpoints cannot accidentally be presented as proven.  Structural
    roots are still recomputed from the declared artifacts, making tampering
    and omission visible even on an invalid trace.
    """

    violations: list[TraceViolation] = []
    transitions = _parse_transitions(
        trace.transition_rows, trace.transition_schema, violations
    )
    checkpoints = _parse_checkpoints(trace.checkpoint_rows, violations)
    content_by_hash, content_root = _check_content_blobs(
        trace.content_blob_rows, violations
    )
    (
        source_unit_coverage_root,
        potential_operation_coverage_root,
        coverage_root,
    ) = _check_coverage(
        source_unit_rows=trace.source_unit_coverage_rows,
        potential_operation_rows=trace.potential_operation_coverage_rows,
        residual_rows=trace.residual_rows,
        transitions=transitions,
        source_bytes=trace.source_bytes,
        require_source_anchors=trace.require_source_anchors,
        violations=violations,
    )
    transition_root = _compute_transition_root(transitions, violations)
    materialization_root = _compute_materialization_root(checkpoints, violations)

    _check_expected_root(
        "transition_root",
        transition_root,
        trace.expected_transition_root,
        violations,
    )
    _check_expected_root(
        "content_blobs_root",
        content_root,
        trace.expected_content_blobs_root,
        violations,
    )
    _check_expected_root(
        "materialization_root",
        materialization_root,
        trace.expected_materialization_root,
        violations,
    )
    _check_expected_root(
        "source_unit_coverage_root",
        source_unit_coverage_root,
        trace.expected_source_unit_coverage_root,
        violations,
    )
    _check_expected_root(
        "potential_operation_coverage_root",
        potential_operation_coverage_root,
        trace.expected_potential_operation_coverage_root,
        violations,
    )
    _check_expected_root(
        "coverage_root",
        coverage_root,
        trace.expected_coverage_root,
        violations,
    )

    declared_dates = _declared_dates(trace, transitions, checkpoints, violations)
    state = _initial_state(trace.initial_state, content_by_hash, violations)
    final_state: dict[str, str] = dict(state)
    source_anchor_checked = bool(trace.source_bytes) or bool(
        trace.source_anchor_residuals
    )
    fold_ok = _fold_transitions(
        transitions,
        declared_dates,
        content_by_hash,
        trace,
        final_state,
        violations,
    )
    _check_checkpoints(checkpoints, transitions, state, fold_ok, violations)

    missing_artifacts = any(
        item.code is TraceViolationCode.MISSING_ARTIFACT for item in violations
    )
    if missing_artifacts:
        status = TraceCheckStatus.UNCHECKABLE_MISSING_ARTIFACTS
    elif violations:
        status = TraceCheckStatus.INVALID
    else:
        status = TraceCheckStatus.VALID
    return TraceCheckResult(
        status=status,
        violations=tuple(violations),
        transition_root=transition_root,
        content_blobs_root=content_root,
        materialization_root=materialization_root,
        source_unit_coverage_root=source_unit_coverage_root,
        potential_operation_coverage_root=potential_operation_coverage_root,
        coverage_root=coverage_root,
        final_state_root=f"sha256:{_covering_state_hash(final_state)}",
        source_anchor_check_performed=source_anchor_checked,
    )


def _parse_transitions(
    rows: Sequence[Mapping[str, JsonValue]],
    transition_schema: str,
    violations: list[TraceViolation],
) -> tuple[_Transition, ...]:
    parsed: list[_Transition] = []
    seen_leaves: set[str] = set()
    previous_sequence = 0
    previous_date = ""
    for ordinal, row in enumerate(rows):
        row_schema = row.get("schema")
        schema = row_schema if isinstance(row_schema, str) else transition_schema
        if (
            schema not in _TRACE_SCHEMAS
            or transition_schema not in _TRACE_SCHEMAS
            or (row_schema is not None and row_schema != transition_schema)
        ):
            violations.append(
                TraceViolation(
                    TraceViolationCode.UNKNOWN_SCHEMA,
                    f"transition[{ordinal}].schema",
                    f"transition row schema {schema!r} does not match context "
                    f"{transition_schema!r}",
                )
            )
            continue
        transition_id = _string(row, "transition_id")
        sequence = _int(row, "sequence")
        effective_date = _string(row, "effective_date")
        action = _string(row, "action")
        target = _string(row, "target_address")
        subject = transition_id or f"transition[{ordinal}]"
        if not transition_id or sequence < 0 or not effective_date or not target:
            violations.append(
                TraceViolation(
                    TraceViolationCode.MALFORMED_ROW,
                    subject,
                    "transition_id, sequence, effective_date, and target_address are required",
                    transition_id=transition_id,
                )
            )
        pre_hash = _hash_field(
            row,
            "pre_hash",
            allow_empty=True,
            subject=subject,
            violations=violations,
            transition_id=transition_id,
        )
        post_hash = _hash_field(
            row,
            "post_hash",
            allow_empty=True,
            subject=subject,
            violations=violations,
            transition_id=transition_id,
        )
        payload_hash = _hash_field(
            row,
            "payload_hash",
            allow_empty=True,
            subject=subject,
            violations=violations,
            transition_id=transition_id,
        )
        source_refs = _string_tuple(row.get("source_refs"), "source_refs", violations)
        source_anchors = _mapping_tuple(
            row.get("source_anchors"), "source_anchors", violations
        )
        if sequence <= 0 or sequence <= previous_sequence or (
            previous_date and effective_date < previous_date
        ):
            violations.append(
                TraceViolation(
                    TraceViolationCode.SEQUENCE_ORDER_VIOLATION,
                    transition_id or f"transition[{ordinal}]",
                    "sequence must be positive/strictly increasing and dates non-decreasing",
                    transition_id=transition_id,
                )
            )
        if not _valid_iso_date(effective_date):
            violations.append(
                TraceViolation(
                    TraceViolationCode.MALFORMED_ROW,
                    transition_id or f"transition[{ordinal}]",
                    "effective_date must be an ISO date and cannot be 0000-00-00",
                    transition_id=transition_id,
                )
            )
        expected_id = f"t{sequence:06d}:{effective_date}:{target}"
        if transition_id != expected_id:
            violations.append(
                TraceViolation(
                    TraceViolationCode.TRANSITION_ID_MISMATCH,
                    transition_id or f"transition[{ordinal}]",
                    "transition_id does not match the frozen readable convention",
                    transition_id=transition_id,
                    expected=expected_id,
                    actual=transition_id,
                )
            )
        if action not in _ACTIONS:
            violations.append(
                TraceViolation(
                    TraceViolationCode.UNKNOWN_ACTION,
                    transition_id or f"transition[{ordinal}]",
                    f"action {action!r} is outside the v0 vocabulary",
                    transition_id=transition_id,
                )
            )
        if action == "set_subtree":
            if not post_hash or payload_hash != post_hash:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.PAYLOAD_HASH_MISMATCH,
                        transition_id or f"transition[{ordinal}]",
                        "set_subtree requires non-empty payload_hash == post_hash",
                        transition_id=transition_id,
                        expected=post_hash,
                        actual=payload_hash,
                    )
                )
        elif action == "delete_subtree" and (not pre_hash or post_hash or payload_hash):
            violations.append(
                TraceViolation(
                    TraceViolationCode.PRECONDITION_VIOLATION,
                    transition_id or f"transition[{ordinal}]",
                    "delete_subtree requires pre_hash and empty post_hash/payload_hash",
                    transition_id=transition_id,
                )
            )
        core = _certified_core(row)
        leaf = leaf_hash(TRACE_TRANSITION_DOMAIN, core)
        if leaf in seen_leaves:
            violations.append(
                TraceViolation(
                    TraceViolationCode.DUPLICATE_LEAF,
                    transition_id or f"transition[{ordinal}]",
                    "duplicate certified transition leaf",
                    transition_id=transition_id,
                    actual=leaf,
                )
            )
        seen_leaves.add(leaf)
        parsed.append(
            _Transition(
                schema=schema,
                transition_id=transition_id,
                sequence=sequence,
                effective_date=effective_date,
                action=action,
                target_address=target,
                pre_hash=pre_hash,
                post_hash=post_hash,
                payload_hash=payload_hash,
                source_refs=source_refs,
                source_anchors=source_anchors,
                certified_core=core,
                leaf_hash=leaf,
            )
        )
        previous_sequence = sequence
        previous_date = effective_date
    return tuple(parsed)


def _parse_checkpoints(
    rows: Sequence[Mapping[str, JsonValue]],
    violations: list[TraceViolation],
) -> tuple[_Checkpoint, ...]:
    parsed: list[_Checkpoint] = []
    previous_date = ""
    for ordinal, row in enumerate(rows):
        checkpoint_date = _string(row, "date")
        tree_hash = _hash_field(
            row,
            "tree_hash",
            allow_empty=False,
            subject=checkpoint_date or f"checkpoint[{ordinal}]",
            violations=violations,
        )
        active_value = row.get("active_unit_count", row.get("active_node_count"))
        active_count = active_value if type(active_value) is int else -1
        if not _valid_iso_date(checkpoint_date) or (
            previous_date and checkpoint_date <= previous_date
        ):
            violations.append(
                TraceViolation(
                    TraceViolationCode.CHECKPOINT_DATE_MISMATCH,
                    checkpoint_date or f"checkpoint[{ordinal}]",
                    "checkpoint dates must be valid and strictly increasing",
                )
            )
        if active_count < 0:
            violations.append(
                TraceViolation(
                    TraceViolationCode.MALFORMED_ROW,
                    checkpoint_date or f"checkpoint[{ordinal}]",
                    "checkpoint active_unit_count must be a non-negative integer",
                )
            )
        parsed.append(
            _Checkpoint(
                date=checkpoint_date,
                tree_hash=tree_hash,
                active_unit_count=active_count,
                row=row,
            )
        )
        previous_date = checkpoint_date
    return tuple(parsed)


def _check_content_blobs(
    rows: Sequence[Mapping[str, JsonValue]],
    violations: list[TraceViolation],
) -> tuple[dict[str, Mapping[str, JsonValue]], str | None]:
    by_hash: dict[str, Mapping[str, JsonValue]] = {}
    leaves: list[str] = []
    for ordinal, row in enumerate(rows):
        content_hash = _hash_field(
            row,
            "content_hash",
            allow_empty=False,
            subject=f"content_blob[{ordinal}]",
            violations=violations,
        )
        content_json = row.get("content_json")
        if not isinstance(content_json, Mapping):
            violations.append(
                TraceViolation(
                    TraceViolationCode.BLOB_DECODE_FAILURE,
                    content_hash or f"content_blob[{ordinal}]",
                    "content_json must be a JSON object",
                )
            )
            continue
        try:
            structural = _structural_hash(cast(Mapping[str, JsonValue], content_json))
        except ValueError as exc:
            violations.append(
                TraceViolation(
                    TraceViolationCode.BLOB_DECODE_FAILURE,
                    content_hash or f"content_blob[{ordinal}]",
                    str(exc),
                )
            )
            continue
        if _bare_hash(content_hash) != structural:
            violations.append(
                TraceViolation(
                    TraceViolationCode.BLOB_HASH_MISMATCH,
                    content_hash or f"content_blob[{ordinal}]",
                    "content_hash does not recompute from content_json",
                    expected=f"sha256:{structural}",
                    actual=content_hash,
                )
            )
        if content_hash in by_hash:
            violations.append(
                TraceViolation(
                    TraceViolationCode.DUPLICATE_LEAF,
                    content_hash,
                    "duplicate content blob hash",
                )
            )
        by_hash[content_hash] = cast(Mapping[str, JsonValue], row)
        leaves.append(leaf_hash(TRACE_CONTENT_DOMAIN, cast(Mapping[str, JsonValue], row)))
    if not rows:
        return by_hash, None
    try:
        return by_hash, set_root(TRACE_CONTENT_ROOT_DOMAIN, leaves)
    except RootError as exc:
        violations.append(
            TraceViolation(
                TraceViolationCode.DUPLICATE_LEAF,
                "content_blobs_root",
                str(exc),
            )
        )
        return by_hash, None


def _check_coverage(
    *,
    source_unit_rows: Sequence[Mapping[str, JsonValue]],
    potential_operation_rows: Sequence[Mapping[str, JsonValue]],
    residual_rows: Sequence[Mapping[str, JsonValue]],
    transitions: Sequence[_Transition],
    source_bytes: Mapping[str, bytes],
    require_source_anchors: bool,
    violations: list[TraceViolation],
) -> tuple[str | None, str | None, str | None]:
    """Check the declared source/operation attribution without parsing prose.

    This is deliberately a coverage-accounting seam, not an L2 semantic parser:
    the committed rows say which source artifact and transition ids they claim,
    and this check only proves those links are closed and rooted.  It catches a
    compiled source unit or potential operation whose declared transition set
    is absent, unknown, or driven by another source artifact.
    """

    if not source_unit_rows and not potential_operation_rows:
        return None, None, None

    transition_by_id = {item.transition_id: item for item in transitions}
    residual_ids: set[str] = set()
    for ordinal, row in enumerate(residual_rows):
        residual_id = row.get("residual_id")
        if not isinstance(residual_id, str) or not residual_id:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_MALFORMED_ROW,
                    f"residual[{ordinal}]",
                    "residual_id must be a non-empty string when coverage links are checked",
                )
            )
            continue
        residual_ids.add(residual_id)

    source_artifact_ids: set[str] = set()
    source_unit_ids: set[str] = set()
    source_leaves: list[str] = []
    for ordinal, row in enumerate(source_unit_rows):
        subject = f"source_unit[{ordinal}]"
        unit_id = row.get("source_unit_id")
        status = row.get("source_unit_status")
        anchor = row.get("source_anchor")
        refs = _coverage_refs(row.get("refs"), subject, violations)
        if not isinstance(unit_id, str) or not unit_id:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_MALFORMED_ROW,
                    subject,
                    "source_unit_id must be a non-empty string",
                )
            )
        elif unit_id in source_unit_ids:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_DUPLICATE_UNIT,
                    unit_id,
                    "source_unit_id is repeated in source-unit coverage",
                )
            )
        else:
            source_unit_ids.add(unit_id)
        source_id = _coverage_anchor_source_id(anchor, subject, violations)
        if source_id:
            source_artifact_ids.add(source_id)
        if status not in {"compiled", "skipped_declared", "residual", "unclassified"}:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_MALFORMED_ROW,
                    subject,
                    "source_unit_status must be compiled, skipped_declared, residual, or unclassified",
                )
            )
        if status == "compiled" and source_id and not any(
            source_id in transition.source_refs for transition in transitions
        ):
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_COMPILED_WITHOUT_TRANSITION,
                    source_id,
                    "compiled source unit has no certified transition source_ref",
                )
            )
        _check_coverage_refs(
            refs,
            source_id,
            transition_by_id,
            residual_ids,
            subject,
            violations,
            allow_residual_links=status != "compiled",
        )
        _check_coverage_anchor(
            anchor,
            source_id,
            source_bytes,
            require_source_anchors,
            subject,
            violations,
        )
        source_leaves.append(leaf_hash(TRACE_SOURCE_UNIT_COVERAGE_DOMAIN, row))

    potential_leaves: list[str] = []
    for ordinal, row in enumerate(potential_operation_rows):
        subject = f"potential_operation[{ordinal}]"
        operation_id = row.get("potential_operation_id")
        classification = row.get("classification")
        anchor = row.get("source_anchor")
        refs = _coverage_refs(row.get("refs"), subject, violations)
        if not isinstance(operation_id, str) or not operation_id:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_MALFORMED_ROW,
                    subject,
                    "potential_operation_id must be a non-empty string",
                )
            )
        if classification not in {"compiled", "suppressed", "frontier", "residual"}:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_MALFORMED_ROW,
                    subject,
                    "classification must be compiled, suppressed, frontier, or residual",
                )
            )
        source_id = _coverage_anchor_source_id(anchor, subject, violations)
        if source_id and source_id not in source_artifact_ids:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_LINK_MISMATCH,
                    source_id,
                    "potential operation source anchor has no source-unit coverage row",
                )
            )
        if classification == "compiled" and not refs:
            violations.append(
                TraceViolation(
                    TraceViolationCode.COVERAGE_COMPILED_WITHOUT_TRANSITION,
                    str(operation_id or subject),
                    "compiled potential operation must name at least one transition",
                )
            )
        _check_coverage_refs(
            refs,
            source_id,
            transition_by_id,
            residual_ids,
            subject,
            violations,
            allow_residual_links=classification != "compiled",
        )
        _check_coverage_anchor(
            anchor,
            source_id,
            source_bytes,
            require_source_anchors,
            subject,
            violations,
        )
        potential_leaves.append(
            leaf_hash(TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN, row)
        )

    for transition in transitions:
        for source_id in transition.source_refs:
            if source_id not in source_artifact_ids:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.COVERAGE_LINK_MISMATCH,
                        source_id,
                        "transition source_ref has no declared source-unit coverage row",
                        transition_id=transition.transition_id,
                    )
                )
    try:
        source_root = set_root(TRACE_SOURCE_UNIT_COVERAGE_DOMAIN, source_leaves)
        potential_root = set_root(
            TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN,
            potential_leaves,
        )
        coverage_root = leaf_hash(
            TRACE_COVERAGE_DOMAIN,
            {
                "source_unit_coverage": source_root,
                "potential_operation_coverage": potential_root,
            },
        )
    except RootError as exc:
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_DUPLICATE_UNIT,
                "coverage_root",
                str(exc),
            )
        )
        return None, None, None
    return source_root, potential_root, coverage_root


def _coverage_refs(
    value: JsonValue | None,
    subject: str,
    violations: list[TraceViolation],
) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(item, str) and item for item in value
    ):
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_MALFORMED_ROW,
                subject,
                "refs must be an array of non-empty strings",
            )
        )
        return ()
    refs = tuple(cast(Sequence[str], value))
    if len(set(refs)) != len(refs):
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_LINK_MISMATCH,
                subject,
                "coverage refs must not repeat a transition or residual id",
            )
        )
    return refs


def _coverage_anchor_source_id(
    anchor: JsonValue | None,
    subject: str,
    violations: list[TraceViolation],
) -> str:
    if not isinstance(anchor, Mapping):
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_MALFORMED_ROW,
                subject,
                "source_anchor must be an object",
            )
        )
        return ""
    anchor_mapping = cast(Mapping[str, JsonValue], anchor)
    source_id = anchor_mapping.get("source_artifact_id")
    if not isinstance(source_id, str) or not source_id:
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_MALFORMED_ROW,
                subject,
                "source_anchor.source_artifact_id must be a non-empty string",
            )
        )
        return ""
    return source_id


def _check_coverage_refs(
    refs: tuple[str, ...],
    source_id: str,
    transition_by_id: Mapping[str, _Transition],
    residual_ids: set[str],
    subject: str,
    violations: list[TraceViolation],
    *,
    allow_residual_links: bool = False,
) -> None:
    for ref in refs:
        transition = transition_by_id.get(ref)
        if transition is not None:
            if source_id and source_id not in transition.source_refs:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.COVERAGE_LINK_MISMATCH,
                        ref,
                        "coverage transition ref is driven by another source artifact",
                        transition_id=ref,
                        expected=source_id,
                        actual=repr(transition.source_refs),
                    )
                )
            continue
        if allow_residual_links and ref in residual_ids:
            continue
        violations.append(
            TraceViolation(
                TraceViolationCode.COVERAGE_LINK_MISMATCH,
                f"{subject}:{ref}",
                "coverage ref names neither a certified transition nor a declared residual",
            )
        )


def _check_coverage_anchor(
    anchor: JsonValue | None,
    source_id: str,
    source_bytes: Mapping[str, bytes],
    require_source_anchors: bool,
    subject: str,
    violations: list[TraceViolation],
) -> None:
    if not require_source_anchors or not source_id or not source_bytes:
        return
    source = source_bytes.get(source_id)
    if source is None:
        violations.append(
            TraceViolation(
                TraceViolationCode.MISSING_ARTIFACT,
                source_id,
                "coverage source anchor cannot be checked because source bytes are unavailable",
            )
        )
        return
    if not isinstance(anchor, Mapping):
        return
    if not _validate_anchor(
        cast(Mapping[str, JsonValue], anchor), source, subject, violations
    ):
        return


def _compute_transition_root(
    transitions: Sequence[_Transition], violations: list[TraceViolation]
) -> str | None:
    if not transitions:
        return None
    try:
        return seq_root(TRACE_TRACE_ROOT_DOMAIN, [item.leaf_hash for item in transitions])
    except RootError as exc:
        violations.append(
            TraceViolation(TraceViolationCode.DUPLICATE_LEAF, "transition_root", str(exc))
        )
        return None


def _compute_materialization_root(
    checkpoints: Sequence[_Checkpoint], violations: list[TraceViolation]
) -> str | None:
    if not checkpoints:
        return None
    try:
        return seq_root(
            TRACE_MATERIALIZATION_DOMAIN,
            [leaf_hash(TRACE_STATE_ROOT_DOMAIN, item.row) for item in checkpoints],
        )
    except RootError as exc:
        violations.append(
            TraceViolation(
                TraceViolationCode.DUPLICATE_LEAF,
                "materialization_root",
                str(exc),
            )
        )
        return None


def _declared_dates(
    trace: TraceCheckInput,
    transitions: Sequence[_Transition],
    checkpoints: Sequence[_Checkpoint],
    violations: list[TraceViolation],
) -> frozenset[str]:
    if trace.declared_change_dates is not None:
        dates = tuple(trace.declared_change_dates)
        if len(set(dates)) != len(dates) or any(not _valid_iso_date(item) for item in dates):
            violations.append(
                TraceViolation(
                    TraceViolationCode.CHECKPOINT_DATE_MISMATCH,
                    "declared_change_dates",
                    "declared change dates must be unique ISO dates",
                )
            )
        declared = frozenset(dates)
    else:
        declared = frozenset(item.date for item in checkpoints)
    transition_dates = {item.effective_date for item in transitions}
    if not transition_dates.issubset(declared):
        missing = sorted(transition_dates - declared)
        violations.append(
            TraceViolation(
                TraceViolationCode.CHANGE_DATE_UNDECLARED,
                "change_dates",
                f"transition dates are absent from the declared checkpoint/date set: {missing}",
            )
        )
    checkpoint_dates = {item.date for item in checkpoints}
    if declared != checkpoint_dates:
        violations.append(
            TraceViolation(
                TraceViolationCode.CHECKPOINT_DATE_MISMATCH,
                "change_dates",
                "checkpoint dates do not equal the declared change-date set",
                expected=repr(sorted(declared)),
                actual=repr(sorted(checkpoint_dates)),
            )
        )
    return declared


def _initial_state(
    initial_state: Mapping[str, str],
    content_by_hash: Mapping[str, Mapping[str, JsonValue]],
    violations: list[TraceViolation],
) -> dict[str, str]:
    state: dict[str, str] = {}
    for address, value in initial_state.items():
        if not isinstance(address, str) or not address:
            violations.append(
                TraceViolation(
                    TraceViolationCode.MALFORMED_ROW,
                    "initial_state",
                    "initial state addresses must be non-empty strings",
                )
            )
            continue
        normalized = _normalize_hash(value)
        if not normalized:
            violations.append(
                TraceViolation(
                    TraceViolationCode.MALFORMED_ROW,
                    address,
                    "initial state values must be sha256 hashes",
                )
            )
            continue
        if content_by_hash and normalized not in content_by_hash:
            violations.append(
                TraceViolation(
                    TraceViolationCode.PAYLOAD_BLOB_MISSING,
                    address,
                    "initial state hash has no content blob",
                    actual=normalized,
                )
            )
        state[address] = normalized
    return state


def _fold_transitions(
    transitions: Sequence[_Transition],
    declared_dates: frozenset[str],
    content_by_hash: Mapping[str, Mapping[str, JsonValue]],
    trace: TraceCheckInput,
    state: dict[str, str],
    violations: list[TraceViolation],
) -> bool:
    targets_by_date: dict[str, set[str]] = {}
    for item in transitions:
        targets = targets_by_date.setdefault(item.effective_date, set())
        if item.target_address in targets:
            violations.append(
                TraceViolation(
                    TraceViolationCode.DUPLICATE_TARGET_IN_BATCH,
                    item.target_address,
                    "one address is changed more than once in a date batch",
                    transition_id=item.transition_id,
                )
            )
        targets.add(item.target_address)
    for item in transitions:
        if item.effective_date not in declared_dates:
            continue
        if item.action not in _ACTIONS:
            return False
        current = state.get(item.target_address, "")
        if current != item.pre_hash:
            violations.append(
                TraceViolation(
                    TraceViolationCode.PRE_HASH_MISMATCH,
                    item.target_address,
                    "state hash at target differs from pre_hash",
                    transition_id=item.transition_id,
                    expected=current,
                    actual=item.pre_hash,
                )
            )
            return False
        if item.action == "set_subtree":
            if not content_by_hash:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.MISSING_ARTIFACT,
                        item.payload_hash,
                        "set_subtree cannot be checked without the content-blob artifact",
                        transition_id=item.transition_id,
                    )
                )
                return False
            if item.payload_hash not in content_by_hash:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.PAYLOAD_BLOB_MISSING,
                        item.payload_hash,
                        "set_subtree payload has no content blob",
                        transition_id=item.transition_id,
                    )
                )
                return False
            state[item.target_address] = item.post_hash
            if state[item.target_address] != item.post_hash:
                violations.append(
                    TraceViolation(
                        TraceViolationCode.POST_HASH_MISMATCH,
                        item.target_address,
                        "state hash after set_subtree differs from post_hash",
                        transition_id=item.transition_id,
                    )
                )
                return False
        else:
            state.pop(item.target_address, None)
        if not _check_source_anchors(item, trace, violations):
            return False
    return True


def _check_checkpoints(
    checkpoints: Sequence[_Checkpoint],
    transitions: Sequence[_Transition],
    initial_state: Mapping[str, str],
    fold_ok: bool,
    violations: list[TraceViolation],
) -> None:
    for checkpoint in checkpoints:
        state = dict(initial_state)
        if fold_ok:
            for item in transitions:
                if item.effective_date <= checkpoint.date:
                    if item.action == "set_subtree":
                        state[item.target_address] = item.post_hash
                    elif item.action == "delete_subtree":
                        state.pop(item.target_address, None)
        actual_tree = _covering_state_hash(state)
        expected_tree = checkpoint.tree_hash
        if _normalize_hash(expected_tree) != f"sha256:{actual_tree}":
            violations.append(
                TraceViolation(
                    TraceViolationCode.CHECKPOINT_MISMATCH,
                    checkpoint.date,
                    "checkpoint tree_hash does not equal the folded covering state",
                    expected=f"sha256:{actual_tree}",
                    actual=expected_tree,
                )
            )
        if checkpoint.active_unit_count != len(state):
            violations.append(
                TraceViolation(
                    TraceViolationCode.CHECKPOINT_MISMATCH,
                    checkpoint.date,
                    "checkpoint active unit count does not equal the folded state",
                    expected=str(len(state)),
                    actual=str(checkpoint.active_unit_count),
                )
            )


def _check_source_anchors(
    item: _Transition,
    trace: TraceCheckInput,
    violations: list[TraceViolation],
) -> bool:
    if not trace.require_source_anchors or not item.source_refs:
        return True
    anchors_by_ref: dict[str, Mapping[str, JsonValue]] = {}
    for anchor in item.source_anchors:
        source_id = anchor.get("source_artifact_id")
        if isinstance(source_id, str):
            anchors_by_ref[source_id] = anchor
    for source_ref in item.source_refs:
        anchor = anchors_by_ref.get(source_ref)
        if anchor is None:
            if (item.transition_id, source_ref) in trace.source_anchor_residuals:
                continue
            violations.append(
                TraceViolation(
                    TraceViolationCode.SOURCE_ANCHOR_MISSING,
                    source_ref,
                    "source_ref has neither a certified byte anchor nor an anchor residual",
                    transition_id=item.transition_id,
                )
            )
            return False
        source = trace.source_bytes.get(source_ref)
        if source is None:
            violations.append(
                TraceViolation(
                    TraceViolationCode.MISSING_ARTIFACT,
                    source_ref,
                    "source anchor cannot be checked because source bytes are unavailable",
                    transition_id=item.transition_id,
                )
            )
            return False
        if not _validate_anchor(anchor, source, item.transition_id, violations):
            return False
    return True


def _validate_anchor(
    anchor: Mapping[str, JsonValue],
    source: bytes,
    transition_id: str,
    violations: list[TraceViolation],
) -> bool:
    span_unit = anchor.get("span_unit")
    span = anchor.get("span")
    quote_hash = anchor.get("quote_hash")
    if span_unit != "byte" or not isinstance(span, (list, tuple)) or len(span) != 2:
        violations.append(
            TraceViolation(
                TraceViolationCode.SOURCE_ANCHOR_INVALID,
                transition_id,
                "source anchor must carry span_unit=byte and a two-element span",
                transition_id=transition_id,
            )
        )
        return False
    start, end = span
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(source):
        violations.append(
            TraceViolation(
                TraceViolationCode.SOURCE_ANCHOR_INVALID,
                transition_id,
                "source anchor byte span is outside the source bytes",
                transition_id=transition_id,
            )
        )
        return False
    expected = "sha256:" + hashlib.sha256(source[start:end]).hexdigest()
    if quote_hash != expected:
        violations.append(
            TraceViolation(
                TraceViolationCode.SOURCE_ANCHOR_INVALID,
                transition_id,
                "source anchor quote_hash does not match the byte span",
                transition_id=transition_id,
                expected=expected,
                actual=str(quote_hash),
            )
        )
        return False
    return True


def _check_expected_root(
    subject: str,
    actual: str | None,
    expected: str | None,
    violations: list[TraceViolation],
) -> None:
    if expected is None or actual is None:
        return
    if _normalize_hash(expected) != _normalize_hash(actual):
        violations.append(
            TraceViolation(
                TraceViolationCode.ROOT_MISMATCH,
                subject,
                f"committed {subject} differs from recomputed artifact root",
                expected=actual,
                actual=expected,
            )
        )


def _certified_core(row: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    keys = (
        "transition_id",
        "sequence",
        "effective_date",
        "action",
        "target_address",
        "pre_hash",
        "post_hash",
        "payload_hash",
        "source_refs",
        "source_anchors",
    )
    return {key: row.get(key) for key in keys}


def _structural_hash(node: Mapping[str, JsonValue]) -> str:
    hasher = hashlib.sha256()

    def visit(current: Mapping[str, JsonValue], path: str) -> None:
        kind = current.get("kind", "")
        label = current.get("label", "")
        text = current.get("text", "")
        values: list[str] = []
        for field_name, value in (("kind", kind), ("label", label), ("text", text)):
            # The frozen producer recipe uses ``str(value or "")``; null
            # labels are therefore an intentional empty label, not malformed
            # content.  Other non-text values remain a typed decode failure.
            if value is None:
                values.append("")
            elif isinstance(value, str):
                values.append(value)
            else:
                raise ValueError(
                    f"content node at {path} has non-string {field_name}"
                )
        hasher.update(values[0].encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(values[1].encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(values[2].encode("utf-8"))
        hasher.update(b"\x01")
        children = current.get("children", [])
        if not isinstance(children, (list, tuple)):
            raise ValueError(f"content node at {path} has non-array children")
        for index, child in enumerate(children):
            if not isinstance(child, Mapping):
                raise ValueError(f"content node at {path}.children[{index}] is not an object")
            visit(cast(Mapping[str, JsonValue], child), f"{path}.children[{index}]")
        hasher.update(b"\x02")

    visit(node, "<root>")
    return hasher.hexdigest()


def _covering_state_hash(state: Mapping[str, str]) -> str:
    hasher = hashlib.sha256()
    for address in sorted(state):
        hasher.update(address.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(_bare_hash(state[address]).encode("utf-8"))
        hasher.update(b"\x01")
    return hasher.hexdigest()


def _string(row: Mapping[str, JsonValue], key: str) -> str:
    value = row.get(key)
    return value if isinstance(value, str) else ""


def _int(row: Mapping[str, JsonValue], key: str) -> int:
    value = row.get(key)
    return value if type(value) is int else -1


def _hash_field(
    row: Mapping[str, JsonValue],
    key: str,
    *,
    allow_empty: bool,
    subject: str,
    violations: list[TraceViolation],
    transition_id: str = "",
) -> str:
    value = row.get(key)
    if value == "" and allow_empty:
        return ""
    if isinstance(value, str) and _normalize_hash(value):
        return _normalize_hash(value)
    violations.append(
        TraceViolation(
            TraceViolationCode.MALFORMED_ROW,
            f"{subject}.{key}",
            f"{key} must be a sha256 hash"
            + (" or an empty string" if allow_empty else ""),
            transition_id=transition_id,
            actual=repr(value),
        )
    )
    return ""


def _normalize_hash(value: str) -> str:
    if not is_sha256_identifier(value):
        return ""
    return value if value.startswith("sha256:") else f"sha256:{value}"


def _bare_hash(value: str) -> str:
    return value.removeprefix("sha256:")


def _valid_iso_date(value: str) -> bool:
    if not value or value == "0000-00-00":
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _string_tuple(
    value: JsonValue | None,
    field_name: str,
    violations: list[TraceViolation],
) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        violations.append(
            TraceViolation(
                TraceViolationCode.MALFORMED_ROW,
                field_name,
                f"{field_name} must be an array of strings",
            )
        )
        return ()
    return tuple(cast(Sequence[str], value))


def _mapping_tuple(
    value: JsonValue | None,
    field_name: str,
    violations: list[TraceViolation],
) -> tuple[Mapping[str, JsonValue], ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, Mapping) for item in value):
        violations.append(
            TraceViolation(
                TraceViolationCode.MALFORMED_ROW,
                field_name,
                f"{field_name} must be an array of objects",
            )
        )
        return ()
    return tuple(cast(Mapping[str, JsonValue], item) for item in value)


__all__ = [
    "TRACE_SCHEMA_V0",
    "TRACE_SCHEMA_V1",
    "TraceCheckInput",
    "TraceCheckResult",
    "TraceCheckStatus",
    "TraceViolation",
    "TraceViolationCode",
    "check_certified_trace",
]
