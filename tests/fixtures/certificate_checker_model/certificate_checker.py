"""Test-only model of an independent structural checker for a bundle.

This fixture preserves a bundle *checker* as independent test evidence, not a
compiler, replay engine, or writer self-check. It reads the committed envelope
and artifacts, verifies their roots and cross-links, and delegates only the
certified tree-transition fold to :mod:`.trace_checker`. It never parses legal
prose and never emits a mutation permit or an authority-bearing result. No
maintained production envelope or L3 admission consumer exists.

The first implementation closes the deterministic envelope boundary for the
current v0.4.1 fixture family: source bytes, base tree, trace/materialization,
declared coverage, projections, residue/findings, bundle-pinned policy
dispositions, policy-manifest roots, stage accounts, and certificate identity.
Semantic source-instruction to legal-operation entailment remains outside this
checker by design.
"""

import datetime
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.substrate.roots import RootError, leaf_hash, set_root
from .trace_checker import (
    TRACE_SCHEMA_V1,
    TRACE_SOURCE_ANCHOR_RESIDUAL_CODE,
    TraceCheckInput,
    TraceCheckResult,
    TraceCheckStatus,
    check_certified_trace,
)

CERTIFICATE_SCHEMA = "lawvm.certificate.v0"
CERTIFICATE_ROOT_DOMAIN = "lawvm.certificate.v0.root"
SOURCE_BUNDLE_DOMAIN = "lawvm.source_bundle.v0"
SOURCE_ARTIFACT_DOMAIN = "lawvm.source_artifact.v0"
BASE_TREE_DOMAIN = "lawvm.base_tree.v0"
TRACE_ROOT_FILE_DOMAIN = "lawvm.certified_tree_transition_trace.v0"
MATERIALIZATION_DOMAIN = "lawvm.materialization_index.v0"
PROJECTION_PAYLOAD_DOMAIN = "lawvm.projection_payload.v0"
PROJECTION_SEAM_DOMAIN = "lawvm.projection.seam.v0"
PROJECTION_ROOT_DOMAIN = "lawvm.projection_root.v0"
RESIDUAL_DOMAIN = "lawvm.residual_ledger.v0"
FINDING_DOMAIN = "lawvm.finding_ledger.v0"
SOURCE_UNIT_COVERAGE_DOMAIN = "lawvm.source_unit_coverage.v0"
POTENTIAL_OPERATION_COVERAGE_DOMAIN = "lawvm.potential_operation_coverage.v0"
COVERAGE_DOMAIN = "lawvm.coverage.v0"
STAGE_RESIDUAL_DOMAIN = "lawvm.stage_residual_ledger.v0"
STAGE_FINDING_DOMAIN = "lawvm.stage_finding_ledger.v0"
STAGE_COVERAGE_DOMAIN = "lawvm.stage_coverage.v0"
STAGE_ACCOUNT_DOMAIN = "lawvm.stage_account.v0"
STAGE_ACCOUNTS_DOMAIN = "lawvm.stage_accounts.v0"
APPLY_OUTCOME_DOMAIN = "lawvm.apply_outcome_consistency.v0"
CHANGE_DATES_DOMAIN = "lawvm.change_dates.v0"

_SOURCE_ANCHOR_KINDS = frozenset(("source_anchor_unavailable",))


class CertificateEnvelopeCheckStatus(StrEnum):
    """Outcome of the independent envelope checker."""

    VALID = "VALID"
    INVALID = "INVALID"
    UNCHECKABLE_MISSING_ARTIFACTS = "UNCHECKABLE_MISSING_ARTIFACTS"


class CertificateEnvelopeViolationCode(StrEnum):
    """Typed failures owned by this checker."""

    MISSING_ARTIFACT = "CERTIFICATE.MISSING_ARTIFACT"
    MALFORMED_ARTIFACT = "CERTIFICATE.MALFORMED_ARTIFACT"
    UNKNOWN_SCHEMA = "CERTIFICATE.UNKNOWN_SCHEMA"
    ROOT_MISMATCH = "CERTIFICATE.ROOT_MISMATCH"
    CERTIFICATE_ID_MISMATCH = "CERTIFICATE.CERTIFICATE_ID_MISMATCH"
    SOURCE_HASH_MISMATCH = "CERTIFICATE.SOURCE_HASH_MISMATCH"
    SOURCE_LINK_MISMATCH = "CERTIFICATE.SOURCE_LINK_MISMATCH"
    PROJECTION_MISMATCH = "CERTIFICATE.PROJECTION_MISMATCH"
    RESIDUE_MISMATCH = "CERTIFICATE.RESIDUE_MISMATCH"
    AUTHORITY_QUARANTINE = "CERTIFICATE.AUTHORITY_QUARANTINE"
    COVERAGE_MISMATCH = "CERTIFICATE.COVERAGE_MISMATCH"
    STAGE_ACCOUNT_MISMATCH = "CERTIFICATE.STAGE_ACCOUNT_MISMATCH"
    STATUS_MISMATCH = "CERTIFICATE.STATUS_MISMATCH"
    POLICY_MANIFEST_MISMATCH = "CERTIFICATE.POLICY_MANIFEST_MISMATCH"
    UNREGISTERED_DIAGNOSTIC = "CERTIFICATE.UNREGISTERED_DIAGNOSTIC"
    RESIDUAL_KIND_MISMATCH = "CERTIFICATE.RESIDUAL_KIND_MISMATCH"
    PROFILE_DISPOSITION_MISMATCH = "CERTIFICATE.PROFILE_DISPOSITION_MISMATCH"


@dataclass(frozen=True, slots=True, match_args=False)
class CertificateEnvelopeViolation:
    """One typed envelope failure."""

    code: CertificateEnvelopeViolationCode
    subject: str
    detail: str
    expected: str | None = None
    actual: str | None = None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        result: dict[str, JsonValue] = {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
        }
        if self.expected is not None:
            result["expected"] = self.expected
        if self.actual is not None:
            result["actual"] = self.actual
        return result


@dataclass(frozen=True, slots=True, match_args=False)
class CertificateEnvelopeCheckResult:
    """Independent structural result; never a mutation authorization."""

    status: CertificateEnvelopeCheckStatus
    violations: tuple[CertificateEnvelopeViolation, ...]
    trace_result: TraceCheckResult | None = None
    recomputed_roots: Mapping[str, str] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return self.status is CertificateEnvelopeCheckStatus.VALID

    def has_code(self, code: CertificateEnvelopeViolationCode) -> bool:
        return any(item.code is code for item in self.violations)


@dataclass(frozen=True, slots=True, match_args=False)
class _PinnedDiagnosticEntry:
    """The disposition facts a bundle-local registry pins for one code."""

    code: str
    allowed_residual_kinds: tuple[str, ...]
    profile_disposition: str


@dataclass(frozen=True, slots=True, match_args=False)
class _PinnedDiagnosticPolicy:
    """Manifest-derived policy facts; never sourced from live engine code."""

    profile_id: str
    entries: Mapping[str, _PinnedDiagnosticEntry]


def check_certificate_bundle(bundle_dir: str | Path) -> CertificateEnvelopeCheckResult:
    """Check one committed certificate bundle without importing the writer.

    Missing/unreadable artifacts are *uncheckable*, not contradicted.  A loaded
    artifact whose committed root or cross-link does not recompute is INVALID.
    """

    root = Path(bundle_dir)
    violations: list[CertificateEnvelopeViolation] = []
    envelope_value = _read_json_value(root / "certificate.json", "certificate", violations)
    if not isinstance(envelope_value, Mapping):
        return _finish(violations, None, {})
    envelope = cast(Mapping[str, JsonValue], envelope_value)
    if envelope.get("schema") != CERTIFICATE_SCHEMA:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.UNKNOWN_SCHEMA,
            "certificate.schema",
            f"expected {CERTIFICATE_SCHEMA!r}",
            actual=repr(envelope.get("schema")),
        )

    artifacts_value = envelope.get("artifacts")
    roots_value = envelope.get("roots")
    if not isinstance(artifacts_value, Mapping) or not isinstance(roots_value, Mapping):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
            "certificate",
            "envelope must contain object-valued artifacts and roots",
        )
        return _finish(violations, None, {})
    artifacts = cast(Mapping[str, JsonValue], artifacts_value)
    declared_roots = cast(Mapping[str, JsonValue], roots_value)
    root_members = envelope.get("root_members")
    if not isinstance(root_members, (list, tuple)) or not all(
        isinstance(item, str) for item in root_members
    ):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
            "certificate.root_members",
            "root_members must be an array of strings",
        )
    elif sorted(cast(Sequence[str], root_members)) != sorted(declared_roots):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.ROOT_MISMATCH,
            "certificate.root_members",
            "root_members must equal the roots object keys",
            expected=repr(sorted(declared_roots)),
            actual=repr(sorted(cast(Sequence[str], root_members))),
        )

    source_identities = _read_source_identities(root, artifacts, violations)
    source_bytes = _load_source_bytes(root, source_identities, violations)
    base_tree = _load_artifact_json(
        root, artifacts, "base_tree", violations, required=True
    )
    blob_rows = _load_artifact_jsonl(
        root, artifacts, "content_blobs", violations, required=True
    )
    transition_rows = _load_artifact_jsonl(
        root, artifacts, "certified_tree_transition_trace", violations, required=True
    )
    checkpoint_rows = _load_artifact_jsonl(
        root, artifacts, "materialization_index", violations, required=True
    )
    residual_rows = _load_artifact_jsonl(
        root, artifacts, "residual_ledger", violations, required=True
    )
    finding_rows = _load_artifact_jsonl(
        root, artifacts, "finding_ledger", violations, required=True
    )
    source_unit_rows = _load_artifact_jsonl(
        root, artifacts, "source_unit_coverage", violations, required=True
    )
    potential_operation_rows = _load_artifact_jsonl(
        root, artifacts, "potential_operation_coverage", violations, required=True
    )
    if any(value is None for value in (base_tree, blob_rows, transition_rows, checkpoint_rows,
                                       residual_rows, finding_rows, source_unit_rows,
                                       potential_operation_rows)):
        return _finish(violations, None, {})
    assert base_tree is not None
    assert blob_rows is not None
    assert transition_rows is not None
    assert checkpoint_rows is not None
    assert residual_rows is not None
    assert finding_rows is not None
    assert source_unit_rows is not None
    assert potential_operation_rows is not None

    initial_state = _base_state(base_tree, violations)
    declared_dates = tuple(
        value
        for row in checkpoint_rows
        if isinstance((value := row.get("date")), str)
    )
    source_anchor_residuals = _source_anchor_residuals(residual_rows)
    expected = _artifact_roots(artifacts, violations)
    trace_result = check_certified_trace(
        TraceCheckInput(
            transition_rows=tuple(transition_rows),
            checkpoint_rows=tuple(checkpoint_rows),
            content_blob_rows=tuple(blob_rows),
            source_unit_coverage_rows=tuple(source_unit_rows),
            potential_operation_coverage_rows=tuple(potential_operation_rows),
            residual_rows=tuple(residual_rows),
            transition_schema=TRACE_SCHEMA_V1,
            initial_state=initial_state,
            declared_change_dates=declared_dates,
            source_bytes=source_bytes,
            source_anchor_residuals=source_anchor_residuals,
            expected_transition_root=expected.get("certified_tree_transition_trace"),
            expected_content_blobs_root=expected.get("content_blobs"),
            expected_materialization_root=expected.get("materialization_index"),
            expected_source_unit_coverage_root=expected.get("source_unit_coverage"),
            expected_potential_operation_coverage_root=expected.get(
                "potential_operation_coverage"
            ),
            expected_coverage_root=_string_root(declared_roots.get("coverage_root")),
        )
    )
    _check_trace_root_file(root, artifacts, trace_result.transition_root, violations)
    if trace_result.status is TraceCheckStatus.UNCHECKABLE_MISSING_ARTIFACTS:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MISSING_ARTIFACT,
            "trace_checker",
            "independent trace fold requires an unavailable artifact",
        )
    elif trace_result.status is TraceCheckStatus.INVALID:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.ROOT_MISMATCH,
            "trace_checker",
            "independent certified-transition fold rejected the trace",
        )

    recomputed: dict[str, str] = {}
    for root_name, root_value in (
        ("certified_tree_transition_root", trace_result.transition_root),
        ("content_blobs_root", trace_result.content_blobs_root),
        ("materialization_root", trace_result.materialization_root),
    ):
        if root_value is not None:
            recomputed[root_name] = root_value
    _check_source_roots(source_identities, artifacts, recomputed, violations)
    _check_base_root(base_tree, artifacts, recomputed, violations)
    _check_ledger_roots(residual_rows, finding_rows, artifacts, recomputed, violations)
    pinned_policy = _check_policy_artifacts(root, artifacts, envelope, violations)
    _check_apply_outcome(root, artifacts, recomputed, violations)
    _check_stage_accounts(root, artifacts, recomputed, violations)
    _check_projection(root, artifacts, envelope, checkpoint_rows, initial_state, transition_rows,
                      recomputed, violations)
    _check_time_axis(envelope, checkpoint_rows, violations)
    _check_coverage_artifact_roots(artifacts, trace_result, recomputed, violations)
    _check_artifact_root_bindings(artifacts, recomputed, violations)
    _check_top_roots(declared_roots, recomputed, violations)
    _check_certificate_id(envelope, violations)
    _check_residual_summary(
        envelope, residual_rows, finding_rows, pinned_policy, violations
    )
    _check_authority_quarantine(root, artifacts, violations)
    return _finish(violations, trace_result, recomputed)


def _check_trace_root_file(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    expected: str | None,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    descriptor = _descriptor(
        artifacts, "certified_tree_transition_trace", violations, required=True
    )
    if descriptor is None or expected is None:
        return
    path = _artifact_path(
        root, descriptor, "artifacts.certified_tree_transition_trace", violations
    )
    if path is None:
        return
    root_file = path.parent / "certified_tree_transitions.root"
    try:
        declared = root_file.read_text(encoding="utf-8").strip()
    except (FileNotFoundError, IsADirectoryError, OSError, UnicodeError) as exc:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MISSING_ARTIFACT,
            "trace.certified_tree_transitions.root",
            str(exc),
        )
        return
    if _string_root(declared) != expected:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.ROOT_MISMATCH,
            "trace.certified_tree_transitions.root",
            "trace root sidecar does not match the independently folded root",
            expected=expected,
            actual=declared,
        )


def _check_time_axis(
    envelope: Mapping[str, JsonValue],
    checkpoint_rows: Sequence[Mapping[str, JsonValue]],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    dates = tuple(
        value
        for row in checkpoint_rows
        if isinstance((value := row.get("date")), str)
    )
    if not dates:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.STATUS_MISMATCH,
            "time_axis",
            "at least one checkpoint date is required",
        )
        return
    time_axis = envelope.get("time_axis")
    if not isinstance(time_axis, Mapping):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
            "time_axis",
            "time_axis must be an object",
        )
        return
    time_axis_mapping = cast(Mapping[str, JsonValue], time_axis)
    expected_dates_root = set_root(CHANGE_DATES_DOMAIN, dates)
    if time_axis_mapping.get("change_dates_root") != expected_dates_root:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.ROOT_MISMATCH,
            "time_axis.change_dates_root",
            "change-date root does not recompute from materialization checkpoints",
            expected=expected_dates_root,
            actual=repr(time_axis_mapping.get("change_dates_root")),
        )
    if (
        time_axis_mapping.get("min_date") != dates[0]
        or time_axis_mapping.get("max_date") != dates[-1]
    ):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.STATUS_MISMATCH,
            "time_axis",
            "time-axis min/max do not match checkpoint boundaries",
        )
    scope = envelope.get("time_scope")
    if not isinstance(scope, Mapping):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
            "time_scope",
            "time_scope must be an object",
        )
        return
    scope_mapping = cast(Mapping[str, JsonValue], scope)
    from_date = scope_mapping.get("from")
    to_date = scope_mapping.get("to")
    if (
        scope_mapping.get("kind") != "closed_interval"
        or not isinstance(from_date, str)
        or not isinstance(to_date, str)
        or from_date > dates[0]
        or dates[-1] > to_date
    ):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.STATUS_MISMATCH,
            "time_scope",
            "time scope does not contain the committed checkpoint interval",
        )


def _finish(
    violations: Sequence[CertificateEnvelopeViolation],
    trace_result: TraceCheckResult | None,
    recomputed: Mapping[str, str],
) -> CertificateEnvelopeCheckResult:
    missing = any(item.code is CertificateEnvelopeViolationCode.MISSING_ARTIFACT for item in violations)
    status = (
        CertificateEnvelopeCheckStatus.UNCHECKABLE_MISSING_ARTIFACTS
        if missing
        else CertificateEnvelopeCheckStatus.INVALID
        if violations
        else CertificateEnvelopeCheckStatus.VALID
    )
    return CertificateEnvelopeCheckResult(status, tuple(violations), trace_result, dict(recomputed))


def _violate(
    violations: list[CertificateEnvelopeViolation],
    code: CertificateEnvelopeViolationCode,
    subject: str,
    detail: str,
    *,
    expected: str | None = None,
    actual: str | None = None,
) -> None:
    violations.append(CertificateEnvelopeViolation(code, subject, detail, expected, actual))


def _read_json_value(
    path: Path,
    subject: str,
    violations: list[CertificateEnvelopeViolation],
) -> JsonValue | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, OSError, UnicodeError) as exc:
        _violate(violations, CertificateEnvelopeViolationCode.MISSING_ARTIFACT, subject, str(exc))
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MISSING_ARTIFACT,
            subject,
            f"JSON is undecodable: {exc.msg}",
        )
        return None


def _read_jsonl_file(
    path: Path,
    subject: str,
    violations: list[CertificateEnvelopeViolation],
) -> tuple[dict[str, JsonValue], ...] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, IsADirectoryError, OSError, UnicodeError) as exc:
        _violate(violations, CertificateEnvelopeViolationCode.MISSING_ARTIFACT, subject, str(exc))
        return None
    rows: list[dict[str, JsonValue]] = []
    for ordinal, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            _violate(
                violations,
                CertificateEnvelopeViolationCode.MISSING_ARTIFACT,
                f"{subject}[{ordinal}]",
                f"JSON is undecodable: {exc.msg}",
            )
            continue
        if not isinstance(value, Mapping):
            _violate(
                violations,
                CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
                f"{subject}[{ordinal}]",
                "JSONL row must be an object",
            )
            continue
        rows.append(cast(dict[str, JsonValue], dict(value)))
    return tuple(rows)


def _descriptor(
    artifacts: Mapping[str, JsonValue],
    key: str,
    violations: list[CertificateEnvelopeViolation],
    *,
    required: bool,
) -> Mapping[str, JsonValue] | None:
    value = artifacts.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, Mapping):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.MISSING_ARTIFACT if required else CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT,
            f"artifacts.{key}",
            "artifact descriptor must be an object" if value is not None else "required artifact descriptor is missing",
        )
        return None
    return cast(Mapping[str, JsonValue], value)


def _artifact_path(
    root: Path,
    descriptor: Mapping[str, JsonValue],
    subject: str,
    violations: list[CertificateEnvelopeViolation],
) -> Path | None:
    locator = descriptor.get("locator")
    if not isinstance(locator, str) or not locator:
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, subject, "locator must be a non-empty string")
        return None
    root_resolved = root.resolve()
    candidate = (root / locator).resolve()
    if not candidate.is_relative_to(root_resolved):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, subject, "locator escapes bundle root")
        return None
    return candidate


def _load_artifact_json(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    key: str,
    violations: list[CertificateEnvelopeViolation],
    *,
    required: bool,
) -> dict[str, JsonValue] | None:
    descriptor = _descriptor(artifacts, key, violations, required=required)
    if descriptor is None:
        return None
    path = _artifact_path(root, descriptor, f"artifacts.{key}", violations)
    if path is None:
        return None
    value = _read_json_value(path, f"artifacts.{key}", violations)
    if not isinstance(value, Mapping):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, key, "artifact JSON must be an object")
        return None
    return cast(dict[str, JsonValue], dict(value))


def _load_artifact_jsonl(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    key: str,
    violations: list[CertificateEnvelopeViolation],
    *,
    required: bool,
) -> tuple[dict[str, JsonValue], ...] | None:
    descriptor = _descriptor(artifacts, key, violations, required=required)
    if descriptor is None:
        return None
    path = _artifact_path(root, descriptor, f"artifacts.{key}", violations)
    if path is None:
        return None
    return _read_jsonl_file(path, f"artifacts.{key}", violations)


def _read_source_identities(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> tuple[Mapping[str, JsonValue], ...]:
    descriptor = _descriptor(artifacts, "source_artifact_index", violations, required=True)
    if descriptor is None:
        return ()
    path = _artifact_path(root, descriptor, "artifacts.source_artifact_index", violations)
    if path is None:
        return ()
    value = _read_json_value(path, "source_artifact_index", violations)
    if not isinstance(value, (list, tuple)):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "source_artifact_index", "source artifact index must be an array")
        return ()
    identities: list[Mapping[str, JsonValue]] = []
    seen: set[str] = set()
    for ordinal, item in enumerate(value):
        if not isinstance(item, Mapping):
            _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, f"source_artifact_index[{ordinal}]", "identity must be an object")
            continue
        identity = cast(Mapping[str, JsonValue], item)
        source_id = identity.get("source_artifact_id")
        if not isinstance(source_id, str) or not source_id:
            _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, f"source_artifact_index[{ordinal}]", "source_artifact_id must be non-empty")
            continue
        if source_id in seen:
            _violate(violations, CertificateEnvelopeViolationCode.SOURCE_LINK_MISMATCH, source_id, "source_artifact_id is duplicated")
        seen.add(source_id)
        identities.append(identity)
    return tuple(identities)


def _load_source_bytes(
    root: Path,
    identities: Sequence[Mapping[str, JsonValue]],
    violations: list[CertificateEnvelopeViolation],
) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for identity in identities:
        source_id = identity.get("source_artifact_id")
        locator = identity.get("locator")
        if not isinstance(source_id, str) or not isinstance(locator, str):
            continue
        path = _artifact_path(root, {"locator": locator}, f"source.{source_id}", violations)
        if path is None:
            continue
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, OSError) as exc:
            _violate(violations, CertificateEnvelopeViolationCode.MISSING_ARTIFACT, source_id, str(exc))
            continue
        raw_hash = _string_root(identity.get("raw_source_hash"))
        if raw_hash is None or f"sha256:{hashlib.sha256(data).hexdigest()}" != raw_hash:
            _violate(
                violations,
                CertificateEnvelopeViolationCode.SOURCE_HASH_MISMATCH,
                source_id,
                "raw source bytes do not match raw_source_hash",
                expected=raw_hash,
                actual=f"sha256:{hashlib.sha256(data).hexdigest()}",
            )
        result[source_id] = data
    return result


def _base_state(
    base_tree: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> dict[str, str]:
    units = base_tree.get("units")
    if not isinstance(units, (list, tuple)):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "base_tree.units", "units must be an array")
        return {}
    state: dict[str, str] = {}
    for ordinal, item in enumerate(units):
        if not isinstance(item, Mapping):
            _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, f"base_tree.units[{ordinal}]", "unit must be an object")
            continue
        unit = cast(Mapping[str, JsonValue], item)
        address = unit.get("address")
        content_hash = _string_root(unit.get("content_hash"))
        if not isinstance(address, str) or not address or content_hash is None:
            _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, f"base_tree.units[{ordinal}]", "address and content_hash are required")
            continue
        if address in state:
            _violate(violations, CertificateEnvelopeViolationCode.ROOT_MISMATCH, address, "base tree contains duplicate address")
        state[address] = content_hash
    return state


def _source_anchor_residuals(
    rows: Sequence[Mapping[str, JsonValue]],
) -> frozenset[tuple[str, str]]:
    result: set[tuple[str, str]] = set()
    for row in rows:
        if row.get("kind") not in _SOURCE_ANCHOR_KINDS and row.get("diagnostic_code") != TRACE_SOURCE_ANCHOR_RESIDUAL_CODE:
            continue
        transition_id = row.get("transition_id")
        refs = row.get("source_refs")
        if isinstance(transition_id, str) and isinstance(refs, (list, tuple)):
            result.update(
                (transition_id, ref)
                for ref in refs
                if isinstance(ref, str) and ref
            )
    return frozenset(result)


def _artifact_roots(
    artifacts: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in artifacts.items():
        if not isinstance(value, Mapping):
            continue
        root = _string_root(cast(Mapping[str, JsonValue], value).get("root"))
        if root is not None:
            result[key] = root
    return result


def _check_source_roots(
    identities: Sequence[Mapping[str, JsonValue]],
    artifacts: Mapping[str, JsonValue],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    try:
        root = set_root(SOURCE_BUNDLE_DOMAIN, [leaf_hash(SOURCE_ARTIFACT_DOMAIN, dict(identity)) for identity in identities])
    except RootError as exc:
        _violate(violations, CertificateEnvelopeViolationCode.ROOT_MISMATCH, "source_bundle_root", str(exc))
        return
    recomputed["source_bundle_root"] = root
    _check_descriptor_root(artifacts, "source_artifact_index", root, violations)
    _check_descriptor_root(artifacts, "source_bundle", root, violations)


def _check_base_root(
    base_tree: Mapping[str, JsonValue],
    artifacts: Mapping[str, JsonValue],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    root = leaf_hash(BASE_TREE_DOMAIN, dict(base_tree))
    recomputed["base_tree_root"] = root
    _check_descriptor_root(artifacts, "base_tree", root, violations)


def _check_ledger_roots(
    residual_rows: Sequence[Mapping[str, JsonValue]],
    finding_rows: Sequence[Mapping[str, JsonValue]],
    artifacts: Mapping[str, JsonValue],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    for key, domain, rows, root_name in (
        ("residual_ledger", RESIDUAL_DOMAIN, residual_rows, "residual_root"),
        ("finding_ledger", FINDING_DOMAIN, finding_rows, "finding_root"),
    ):
        try:
            root = set_root(domain, [leaf_hash(domain, dict(row)) for row in rows])
        except RootError as exc:
            _violate(violations, CertificateEnvelopeViolationCode.RESIDUE_MISMATCH, key, str(exc))
            continue
        recomputed[root_name] = root
        _check_descriptor_root(artifacts, key, root, violations)


def _check_policy_artifacts(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    envelope: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> _PinnedDiagnosticPolicy | None:
    profile_manifest: dict[str, JsonValue] | None = None
    diagnostic_registry_manifest: dict[str, JsonValue] | None = None
    for key in (
        "profile_manifest",
        "interpretation_policy_manifest",
        "projection_spec_manifest",
        "diagnostic_registry_manifest",
        "disposition_matrix_manifest",
        "policy_bindings_manifest",
        "checker_contract_manifest",
    ):
        value = _load_artifact_json(root, artifacts, key, violations, required=True)
        descriptor = _descriptor(artifacts, key, violations, required=True)
        if value is None or descriptor is None:
            continue
        schema = descriptor.get("schema")
        if not isinstance(schema, str):
            _violate(violations, CertificateEnvelopeViolationCode.UNKNOWN_SCHEMA, key, "artifact schema is missing")
            continue
        root_value = leaf_hash(schema, value)
        _check_descriptor_root(artifacts, key, root_value, violations)
        if key == "profile_manifest":
            _check_envelope_hash(envelope, "profile", "profile_hash", root_value, violations)
            profile_manifest = value
        if key == "interpretation_policy_manifest":
            _check_envelope_hash(envelope, "interpretation_policy", "policy_hash", root_value, violations)
        if key == "diagnostic_registry_manifest":
            diagnostic_registry_manifest = value

    return _pin_diagnostic_policy(
        profile_manifest,
        diagnostic_registry_manifest,
        envelope,
        violations,
    )


def _pin_diagnostic_policy(
    profile_manifest: Mapping[str, JsonValue] | None,
    diagnostic_registry_manifest: Mapping[str, JsonValue] | None,
    envelope: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> _PinnedDiagnosticPolicy | None:
    """Decode the bundle's policy facts for residue-honesty checks.

    This is intentionally manifest-driven.  The independent checker may use
    the policy committed *inside this bundle*, but it must not import the live
    engine registry or re-derive an old bundle's disposition from current code.
    A malformed policy is a policy contradiction, not a reason to guess a
    profile or treat an unknown diagnostic as permitted.
    """

    profile_value = envelope.get("profile")
    if not isinstance(profile_value, Mapping):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
            "certificate.profile",
            "profile must be an object so the selected profile can be pinned",
        )
        return None
    profile_mapping = cast(Mapping[str, JsonValue], profile_value)
    profile_id = profile_mapping.get("profile_id")
    if not isinstance(profile_id, str) or not profile_id:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
            "certificate.profile.profile_id",
            "profile_id must be a non-empty string",
        )
        return None
    if profile_manifest is None or diagnostic_registry_manifest is None:
        return None

    manifest_profile_id = profile_manifest.get("profile_id")
    if manifest_profile_id != profile_id:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
            "profile_manifest.profile_id",
            "profile manifest does not describe the envelope's selected profile",
            expected=profile_id,
            actual=repr(manifest_profile_id),
        )
        return None

    rows_value = diagnostic_registry_manifest.get("rows")
    if not isinstance(rows_value, (list, tuple)):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
            "diagnostic_registry_manifest.rows",
            "diagnostic registry rows must be an array",
        )
        return None

    entries: dict[str, _PinnedDiagnosticEntry] = {}
    aliases: dict[str, str] = {}
    malformed = False
    for ordinal, item in enumerate(rows_value):
        subject = f"diagnostic_registry.rows[{ordinal}]"
        if not isinstance(item, Mapping):
            _violate(
                violations,
                CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                subject,
                "diagnostic registry row must be an object",
            )
            malformed = True
            continue
        row = cast(Mapping[str, JsonValue], item)
        code = row.get("code")
        allowed = row.get("allowed_residual_kinds")
        dispositions = row.get("profile_disposition")
        disposition_mapping = (
            cast(Mapping[str, JsonValue], dispositions)
            if isinstance(dispositions, Mapping)
            else None
        )
        if (
            not isinstance(code, str)
            or not code
            or not isinstance(allowed, (list, tuple))
            or not all(isinstance(kind, str) and kind for kind in allowed)
            or disposition_mapping is None
            or not isinstance(disposition_mapping.get(profile_id), str)
            or disposition_mapping.get(profile_id)
            not in {"blocks", "qualifies", "permits"}
        ):
            _violate(
                violations,
                CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                subject,
                "row must contain code, string allowed_residual_kinds, and a "
                "blocks/qualifies/permits disposition for the selected profile",
            )
            malformed = True
            continue
        assert isinstance(code, str)
        assert isinstance(allowed, (list, tuple))
        assert disposition_mapping is not None
        disposition = disposition_mapping.get(profile_id)
        assert isinstance(disposition, str)
        if code in entries:
            _violate(
                violations,
                CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                subject,
                "diagnostic code is duplicated in the pinned registry",
                actual=code,
            )
            malformed = True
            continue
        entry = _PinnedDiagnosticEntry(
            code=code,
            allowed_residual_kinds=tuple(cast(Sequence[str], allowed)),
            profile_disposition=disposition,
        )
        entries[code] = entry

        deprecated_aliases = row.get("deprecated_aliases", ())
        if not isinstance(deprecated_aliases, (list, tuple)) or not all(
            isinstance(alias, str) and alias for alias in deprecated_aliases
        ):
            _violate(
                violations,
                CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                subject,
                "deprecated_aliases must be an array of non-empty strings",
            )
            malformed = True
            continue
        for alias in cast(Sequence[str], deprecated_aliases):
            previous = aliases.get(alias)
            if previous is not None and previous != code:
                _violate(
                    violations,
                    CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                    subject,
                    "deprecated alias maps to more than one canonical code",
                    actual=alias,
                )
                malformed = True
            else:
                aliases[alias] = code

    if malformed:
        return None
    for alias, code in aliases.items():
        if alias in entries and alias != code:
            _violate(
                violations,
                CertificateEnvelopeViolationCode.POLICY_MANIFEST_MISMATCH,
                "diagnostic_registry.deprecated_aliases",
                "deprecated alias collides with another canonical diagnostic code",
                actual=alias,
            )
            malformed = True
    if malformed:
        return None
    entries_with_aliases = dict(entries)
    for alias, code in aliases.items():
        entries_with_aliases[alias] = entries[code]
    return _PinnedDiagnosticPolicy(profile_id, entries_with_aliases)


def _check_envelope_hash(
    envelope: Mapping[str, JsonValue],
    member: str,
    field: str,
    expected: str,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    value = envelope.get(member)
    value_mapping = (
        cast(Mapping[str, JsonValue], value) if isinstance(value, Mapping) else None
    )
    if value_mapping is None or value_mapping.get(field) != expected:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.ROOT_MISMATCH,
            f"certificate.{member}.{field}",
            "envelope hash does not match manifest root",
            expected=expected,
            actual=repr(
                value_mapping.get(field) if value_mapping is not None else None
            ),
        )


def _check_apply_outcome(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    rows = _load_artifact_jsonl(root, artifacts, "apply_outcome_consistency", violations, required=True)
    if rows is None or len(rows) != 1:
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "apply_outcome_consistency", "exactly one row is required")
        return
    row = rows[0]
    recomputed["apply_outcome_consistency_root"] = leaf_hash(APPLY_OUTCOME_DOMAIN, row)
    _check_descriptor_root(artifacts, "apply_outcome_consistency", recomputed["apply_outcome_consistency_root"], violations)
    if row.get("authorizes_mutation") is not False:
        _violate(violations, CertificateEnvelopeViolationCode.AUTHORITY_QUARANTINE, "apply_outcome_consistency.authorizes_mutation", "certificate evidence must not authorize mutation", expected="false", actual=repr(row.get("authorizes_mutation")))


def _check_stage_accounts(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    rows = _load_artifact_jsonl(root, artifacts, "stage_accounts", violations, required=True)
    if rows is None:
        return
    account_leaves: list[str] = []
    for ordinal, row in enumerate(rows):
        subject = f"stage_accounts[{ordinal}]"
        residual_rows = _mapping_rows(row.get("residual_rows"))
        finding_rows = _mapping_rows(row.get("finding_rows"))
        coverage = row.get("coverage_row")
        if residual_rows is None or finding_rows is None or not isinstance(coverage, Mapping):
            _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "stage account row has malformed nested rows")
            continue
        try:
            residual_root = set_root(STAGE_RESIDUAL_DOMAIN, [leaf_hash(STAGE_RESIDUAL_DOMAIN, dict(item)) for item in residual_rows])
            finding_root = set_root(STAGE_FINDING_DOMAIN, [leaf_hash(STAGE_FINDING_DOMAIN, dict(item)) for item in finding_rows])
        except RootError as exc:
            _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, str(exc))
            continue
        coverage_mapping = cast(Mapping[str, JsonValue], coverage)
        coverage_root = leaf_hash(STAGE_COVERAGE_DOMAIN, dict(coverage_mapping))
        if row.get("residual_subroot") != residual_root or row.get("finding_subroot") != finding_root or row.get("coverage_subroot") != coverage_root:
            _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "stage subroots do not recompute")
        _check_coverage_arithmetic(coverage_mapping, subject, violations)
        stage = row.get("stage")
        if not isinstance(stage, str):
            _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "stage must be a string")
            continue
        account_root = leaf_hash(STAGE_ACCOUNT_DOMAIN, {"stage": stage, "residual_subroot": residual_root, "finding_subroot": finding_root, "coverage_subroot": coverage_root})
        if row.get("stage_account_root") != account_root:
            _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "stage_account_root does not recompute")
        account_leaves.append(account_root)
    try:
        root_value = set_root(STAGE_ACCOUNTS_DOMAIN, account_leaves)
    except RootError as exc:
        _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, "stage_accounts_root", str(exc))
        return
    recomputed["stage_accounts_root"] = root_value
    _check_descriptor_root(artifacts, "stage_accounts", root_value, violations)


def _check_coverage_arithmetic(
    coverage: Mapping[str, JsonValue],
    subject: str,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    values = [coverage.get(key) for key in ("owned", "benign", "residual", "violation", "total")]
    if not all(type(value) is int for value in values):
        _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "coverage counts must be integers")
        return
    owned, benign, residual, violation, total = cast(tuple[int, int, int, int, int], tuple(values))
    claimed = coverage.get("totality_claimed") is True
    partition = owned + benign + residual + violation
    if claimed and partition != total:
        _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "totality partition does not sum to total")
    if coverage.get("is_partition") is not (claimed and partition == total):
        _violate(violations, CertificateEnvelopeViolationCode.STAGE_ACCOUNT_MISMATCH, subject, "is_partition does not derive from coverage counts")


def _check_projection(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    envelope: Mapping[str, JsonValue],
    checkpoint_rows: Sequence[Mapping[str, JsonValue]],
    initial_state: Mapping[str, str],
    transition_rows: Sequence[Mapping[str, JsonValue]],
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    specs = _load_artifact_json(root, artifacts, "projection_spec_manifest", violations, required=True)
    if specs is None:
        return
    projections = specs.get("projections")
    projections_mapping = (
        cast(Mapping[str, JsonValue], projections)
        if isinstance(projections, Mapping)
        else None
    )
    seam_spec = (
        projections_mapping.get("seam") if projections_mapping is not None else None
    )
    if not isinstance(seam_spec, Mapping):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "projection_specs.seam", "seam projection specification is missing")
        return
    seam_spec_mapping = cast(Mapping[str, JsonValue], seam_spec)
    excluded = seam_spec_mapping.get("hash_excluded_members")
    if not isinstance(excluded, (list, tuple)) or not all(isinstance(item, str) for item in excluded):
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "projection_specs.seam.hash_excluded_members", "must be an array of strings")
        return
    wrappers = _load_artifact_jsonl(root, artifacts, "seam_projection_rows", violations, required=True)
    if wrappers is None:
        return
    projection_hashes: list[str] = []
    emitted_universe: set[tuple[str, tuple[str, str | None]]] = set()
    statuses: list[str] = []
    for ordinal, wrapper in enumerate(wrappers):
        subject = f"seam_projection[{ordinal}]"
        payload = wrapper.get("projection_payload")
        cert = wrapper.get("certificate")
        universe = wrapper.get("universe")
        status = wrapper.get("certification_status")
        if not isinstance(payload, Mapping) or not isinstance(cert, Mapping) or not isinstance(universe, Mapping) or not isinstance(status, str):
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "projection wrapper is malformed")
            continue
        payload_mapping = cast(Mapping[str, JsonValue], payload)
        hash_view = {key: value for key, value in payload_mapping.items() if key not in cast(Sequence[str], excluded)}
        projection_hash = leaf_hash(PROJECTION_PAYLOAD_DOMAIN, hash_view)
        cert_mapping = cast(Mapping[str, JsonValue], cert)
        if cert_mapping.get("projection_hash") != projection_hash:
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "projection hash does not recompute")
        if cert_mapping.get("certificate_id") != envelope.get("certificate_id") or cert_mapping.get("certificate_root") != envelope.get("certificate_id"):
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "projection parentage does not reference this certificate")
        if cert_mapping.get("projection_spec_hash") != seam_spec_mapping.get("spec_hash") or cert_mapping.get("projection_spec_version") != seam_spec_mapping.get("spec_version"):
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "projection spec parentage does not match manifest")
        projection_hashes.append(projection_hash)
        universe_mapping = cast(Mapping[str, JsonValue], universe)
        address = universe_mapping.get("address")
        interval = _interval(universe_mapping.get("interval"))
        if not isinstance(address, str) or interval is None:
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "universe address/interval is malformed")
        elif (address, interval) in emitted_universe:
            # One row per complete universe identity: a duplicate would
            # vanish in the set while a compensating omission count balances
            # the coverage arithmetic.
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, subject, "duplicate seam row for one universe identity")
        else:
            emitted_universe.add((address, interval))
        statuses.append(status)
    try:
        seam_root = set_root(PROJECTION_SEAM_DOMAIN, projection_hashes)
    except RootError as exc:
        _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, "seam_projection_root", str(exc))
        return
    recomputed["seam_projection_root"] = seam_root
    _check_descriptor_root(artifacts, "seam_projection_rows", seam_root, violations)
    dump_present = artifacts.get("dump_projection_rows") is not None
    graph_present = artifacts.get("transition_graph_projection_rows") is not None
    if dump_present or graph_present:
        _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, "projection_families", "the current independent seam supports only the emitted seam family")
    projection_root = leaf_hash(PROJECTION_ROOT_DOMAIN, {"seam": seam_root, "dump": None, "transition_graph": None})
    recomputed["projection_root"] = projection_root
    coverage = envelope.get("projection_coverage")
    coverage_mapping = (
        cast(Mapping[str, JsonValue], coverage)
        if isinstance(coverage, Mapping)
        else None
    )
    seam_coverage = (
        coverage_mapping.get("seam") if coverage_mapping is not None else None
    )
    scope_value = envelope.get("time_scope")
    terminal_bound = (
        cast(Mapping[str, JsonValue], scope_value).get("to")
        if isinstance(scope_value, Mapping)
        else None
    )
    if not isinstance(terminal_bound, str) or not _is_real_iso_date(terminal_bound):
        _violate(
            violations,
            CertificateEnvelopeViolationCode.PROJECTION_MISMATCH,
            "projection_coverage.seam",
            "time_scope.to is not a real date; the terminal interval end "
            "cannot be independently derived",
        )
        return
    expected_universe = _projection_universe(
        checkpoint_rows, initial_state, transition_rows, terminal_bound
    )
    if expected_universe is None:
        _violate(
            violations,
            CertificateEnvelopeViolationCode.PROJECTION_MISMATCH,
            "projection_coverage.seam",
            "committed checkpoint boundary dates are not real ordered dates",
        )
        return
    if isinstance(seam_coverage, Mapping):
        seam_coverage_mapping = cast(Mapping[str, JsonValue], seam_coverage)
        row_count = seam_coverage_mapping.get("row_count")
        omitted = seam_coverage_mapping.get("omitted_row_count")
        blocked = seam_coverage_mapping.get("blocked_row_count")
        if type(row_count) is not int or type(omitted) is not int or type(blocked) is not int or row_count < 0 or omitted < 0 or blocked < 0 or row_count != len(wrappers) or len(emitted_universe) != len(wrappers) or row_count + omitted != len(expected_universe) or blocked != sum(status == "blocked" for status in statuses) or emitted_universe != expected_universe:
            _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, "projection_coverage.seam", "projection coverage does not reconcile to the independently folded state universe")
    else:
        _violate(violations, CertificateEnvelopeViolationCode.PROJECTION_MISMATCH, "projection_coverage.seam", "seam projection coverage is missing")


def _projection_universe(
    checkpoint_rows: Sequence[Mapping[str, JsonValue]],
    initial_state: Mapping[str, str],
    transition_rows: Sequence[Mapping[str, JsonValue]],
    terminal_bound: str,
) -> set[tuple[str, tuple[str, str]]] | None:
    dates = [
        value
        for row in checkpoint_rows
        if isinstance((value := row.get("date")), str)
    ]
    if any(not _is_real_iso_date(date) for date in dates):
        return None
    state = dict(initial_state)
    result: set[tuple[str, tuple[str, str]]] = set()
    for index, date in enumerate(dates):
        for row in transition_rows:
            if row.get("effective_date") != date:
                continue
            address = row.get("target_address")
            action = row.get("action")
            if not isinstance(address, str):
                continue
            if action == "set_subtree":
                post_hash = _string_root(row.get("post_hash"))
                if post_hash is not None:
                    state[address] = post_hash
            elif action == "delete_subtree":
                state.pop(address, None)
        # The terminal interval closes at the envelope's declared
        # time_scope.to, mirroring the writer's committed §5.5 derivation —
        # an author-chosen end can no longer stand in for the declared bound.
        end = dates[index + 1] if index + 1 < len(dates) else terminal_bound
        result.update((address, (date, end)) for address in state)
    return result


def _is_real_iso_date(value: str) -> bool:
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


def _check_coverage_artifact_roots(
    artifacts: Mapping[str, JsonValue],
    trace_result: TraceCheckResult,
    recomputed: dict[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    if trace_result.source_unit_coverage_root is not None:
        recomputed["source_unit_coverage_root"] = trace_result.source_unit_coverage_root
        _check_descriptor_root(artifacts, "source_unit_coverage", trace_result.source_unit_coverage_root, violations)
    if trace_result.potential_operation_coverage_root is not None:
        recomputed["potential_operation_coverage_root"] = trace_result.potential_operation_coverage_root
        _check_descriptor_root(artifacts, "potential_operation_coverage", trace_result.potential_operation_coverage_root, violations)
    if trace_result.coverage_root is not None:
        recomputed["coverage_root"] = trace_result.coverage_root


def _check_artifact_root_bindings(
    artifacts: Mapping[str, JsonValue],
    recomputed: Mapping[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    for key, root in recomputed.items():
        if key in {"seam_projection_root", "source_unit_coverage_root", "potential_operation_coverage_root"}:
            continue
        descriptor_key = {
            "residual_root": "residual_ledger",
            "finding_root": "finding_ledger",
            "base_tree_root": "base_tree",
            "source_bundle_root": "source_bundle",
            "materialization_root": "materialization_index",
            "certified_tree_transition_root": "certified_tree_transition_trace",
            "content_blobs_root": "content_blobs",
            "apply_outcome_consistency_root": "apply_outcome_consistency",
            "stage_accounts_root": "stage_accounts",
        }.get(key)
        if descriptor_key is not None:
            _check_descriptor_root(artifacts, descriptor_key, root, violations)


def _check_top_roots(
    declared: Mapping[str, JsonValue],
    recomputed: Mapping[str, str],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    for key, value in recomputed.items():
        if key not in {"seam_projection_root", "source_unit_coverage_root", "potential_operation_coverage_root"} and declared.get(key) != value:
            _violate(violations, CertificateEnvelopeViolationCode.ROOT_MISMATCH, f"certificate.roots.{key}", "top-level root does not recompute", expected=value, actual=repr(declared.get(key)))
    if "coverage_root" in recomputed and declared.get("coverage_root") != recomputed["coverage_root"]:
        _violate(violations, CertificateEnvelopeViolationCode.COVERAGE_MISMATCH, "certificate.roots.coverage_root", "coverage root does not recompute")


def _check_certificate_id(
    envelope: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    certificate_id = _string_root(envelope.get("certificate_id"))
    if certificate_id is None:
        _violate(violations, CertificateEnvelopeViolationCode.MALFORMED_ARTIFACT, "certificate.certificate_id", "certificate_id must be a sha256 digest")
        return
    without_id = {key: value for key, value in envelope.items() if key != "certificate_id"}
    expected = leaf_hash(CERTIFICATE_ROOT_DOMAIN, without_id)
    if expected != certificate_id:
        _violate(violations, CertificateEnvelopeViolationCode.CERTIFICATE_ID_MISMATCH, "certificate.certificate_id", "certificate id does not recompute from envelope", expected=expected, actual=certificate_id)


def _check_residual_summary(
    envelope: Mapping[str, JsonValue],
    residual_rows: Sequence[Mapping[str, JsonValue]],
    finding_rows: Sequence[Mapping[str, JsonValue]],
    pinned_policy: _PinnedDiagnosticPolicy | None,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    summary = envelope.get("residual_summary")
    if not isinstance(summary, Mapping):
        _violate(violations, CertificateEnvelopeViolationCode.STATUS_MISMATCH, "residual_summary", "residual summary is missing")
        return
    by_kind: dict[str, int] = {}
    blocks = qualifies = permits = frontier = 0
    profile_id = pinned_policy.profile_id if pinned_policy is not None else None
    for ordinal, row in enumerate(residual_rows):
        kind = row.get("kind")
        code = row.get("diagnostic_code")
        effect = row.get("profile_effect")
        if not isinstance(kind, str) or not isinstance(effect, Mapping):
            _violate(violations, CertificateEnvelopeViolationCode.RESIDUE_MISMATCH, "residual", "residual kind/profile_effect is malformed")
            continue
        if pinned_policy is not None:
            subject = f"residual[{ordinal}]"
            entry = (
                pinned_policy.entries.get(code)
                if isinstance(code, str)
                else None
            )
            if entry is None:
                _violate(
                    violations,
                    CertificateEnvelopeViolationCode.UNREGISTERED_DIAGNOSTIC,
                    subject,
                    "residual diagnostic_code is absent from the bundle-pinned registry",
                    actual=repr(code),
                )
            else:
                if kind not in entry.allowed_residual_kinds:
                    _violate(
                        violations,
                        CertificateEnvelopeViolationCode.RESIDUAL_KIND_MISMATCH,
                        subject,
                        "residual kind is not allowed for its pinned diagnostic code",
                        expected=repr(entry.allowed_residual_kinds),
                        actual=kind,
                    )
                effect_mapping = cast(Mapping[str, JsonValue], effect)
                committed_effect = effect_mapping.get(pinned_policy.profile_id)
                if committed_effect != entry.profile_disposition:
                    _violate(
                        violations,
                        CertificateEnvelopeViolationCode.PROFILE_DISPOSITION_MISMATCH,
                        subject,
                        "residual profile_effect disagrees with the bundle-pinned registry disposition",
                        expected=entry.profile_disposition,
                        actual=repr(committed_effect),
                    )
        by_kind[kind] = by_kind.get(kind, 0) + 1
        effect_mapping = cast(Mapping[str, JsonValue], effect)
        disposition = (
            effect_mapping.get(profile_id)
            if profile_id is not None
            else None
        )
        if disposition == "blocks":
            blocks += 1
        elif disposition == "qualifies":
            qualifies += 1
        elif disposition == "permits":
            permits += 1
        else:
            _violate(violations, CertificateEnvelopeViolationCode.STATUS_MISMATCH, kind, "residual profile disposition is outside the closed vocabulary")
        if kind == "manual_frontier":
            frontier += 1
    summary_mapping = cast(Mapping[str, JsonValue], summary)
    expected: dict[str, JsonValue] = {
        "blocking_count": blocks,
        "qualified_count": qualifies,
        "observation_count": permits,
        "frontier_count": frontier,
        "by_kind": dict(sorted(by_kind.items())),
    }
    if any(summary_mapping.get(key) != value for key, value in expected.items()):
        _violate(violations, CertificateEnvelopeViolationCode.STATUS_MISMATCH, "residual_summary", "residual summary does not derive from residual rows")
    residual_ids = {row.get("residual_id") for row in residual_rows if isinstance(row.get("residual_id"), str)}
    finding_refs: set[str] = set()
    for row in residual_rows:
        value = row.get("finding_refs")
        if isinstance(value, (list, tuple)):
            finding_refs.update(ref for ref in value if isinstance(ref, str))
    for row in finding_rows:
        if row.get("blocking") is True and row.get("finding_id") not in finding_refs:
            _violate(violations, CertificateEnvelopeViolationCode.RESIDUE_MISMATCH, str(row.get("finding_id", "finding")), "blocking finding has no residual disposition")
    _ = residual_ids


def _check_authority_quarantine(
    root: Path,
    artifacts: Mapping[str, JsonValue],
    violations: list[CertificateEnvelopeViolation],
) -> None:
    stage_rows = _load_artifact_jsonl(root, artifacts, "stage_accounts", violations, required=True)
    if stage_rows is None:
        return
    for ordinal, row in enumerate(stage_rows):
        for key, value in row.items():
            if key in {"authorizes_mutation", "effect_execution_authorization"} and value is True:
                _violate(violations, CertificateEnvelopeViolationCode.AUTHORITY_QUARANTINE, f"stage_accounts[{ordinal}].{key}", "certificate evidence cannot carry a true mutation authorization")


def _check_descriptor_root(
    artifacts: Mapping[str, JsonValue],
    key: str,
    computed: str,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    descriptor = artifacts.get(key)
    if not isinstance(descriptor, Mapping):
        return
    declared = _string_root(cast(Mapping[str, JsonValue], descriptor).get("root"))
    if declared != computed:
        _violate(violations, CertificateEnvelopeViolationCode.ROOT_MISMATCH, f"artifacts.{key}.root", "artifact root does not recompute", expected=computed, actual=declared)


def _check_top_level_root(
    declared_roots: Mapping[str, JsonValue],
    key: str,
    computed: str,
    violations: list[CertificateEnvelopeViolation],
) -> None:
    if declared_roots.get(key) != computed:
        _violate(violations, CertificateEnvelopeViolationCode.ROOT_MISMATCH, f"certificate.roots.{key}", "root does not recompute", expected=computed, actual=repr(declared_roots.get(key)))


def _mapping_rows(value: JsonValue | None) -> tuple[Mapping[str, JsonValue], ...] | None:
    if not isinstance(value, (list, tuple)):
        return None
    rows: list[Mapping[str, JsonValue]] = []
    for item in value:
        if not isinstance(item, Mapping):
            return None
        rows.append(cast(Mapping[str, JsonValue], item))
    return tuple(rows)


def _interval(value: JsonValue | None) -> tuple[str, str | None] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    start, end = value
    if not isinstance(start, str) or (end is not None and not isinstance(end, str)):
        return None
    return start, cast(str | None, end)


def _string_root(value: JsonValue | None) -> str | None:
    if not is_sha256_identifier(value):
        return None
    return (
        value
        if isinstance(value, str) and value.startswith("sha256:")
        else f"sha256:{value}"
    )
