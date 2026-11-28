"""Typed per-unit disposition rows for a Finland benchmark run."""

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
import json
from pathlib import Path
from typing import cast

from lawvm.core.bench_contract import BenchStatus
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_bytes
from lawvm.core.semantic_stream_store import (
    SemanticStreamAppendRequest,
    SemanticStreamCommitReceipt,
    SemanticStreamHead,
    SemanticStreamStore,
)
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.substrate.source import SourceBundleVersion
from lawvm.substrate.verification_identity import (
    CapabilityProfileIdentity,
    CorpusSnapshotIdentity,
    ExecutionEnvironmentIdentity,
    VerificationIdentityError,
    VerificationRunIdentity,
)
from lawvm.substrate.roots import leaf_hash

FINLAND_BENCH_RUN_MANIFEST_SCHEMA = "lawvm.finland_bench_manifest.v3"
FINLAND_BENCH_RUN_MANIFEST_RULE_ID = "fi.bench.run_manifest.v3"
FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA = (
    "lawvm.finland_bench_verification_identity.v1"
)
FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID = "fi.bench.verification_identity.v1"
FINLAND_BENCH_VERIFICATION_STREAM_SCHEMA = (
    "lawvm.fi.bench_verification_observation.v1"
)


class FinlandBenchVerificationIdentityStatus(StrEnum):
    """Evidence status for the passive verification context account."""

    COMPLETE = "complete"
    MISSING = "missing"
    MISMATCH = "mismatch"


class FinlandBenchVerificationIdentityCode(StrEnum):
    """Stable, non-authorizing GB5 identity diagnostics."""

    CONTEXT_NOT_SUPPLIED = "GB5.IDENTITY_CONTEXT_NOT_SUPPLIED"
    CORPUS_SNAPSHOT_MISSING = "GB5.CORPUS_SNAPSHOT_MISSING"
    SOURCE_BUNDLE_MISSING = "GB5.SOURCE_BUNDLE_MISSING"
    EXECUTION_ENVIRONMENT_MISSING = "GB5.EXECUTION_ENVIRONMENT_MISSING"
    CAPABILITY_PROFILE_MISSING = "GB5.CAPABILITY_PROFILE_MISSING"
    CHECKER_PROFILE_MISSING = "GB5.CHECKER_PROFILE_MISSING"
    SELECTION_POLICY_MISSING = "GB5.SELECTION_POLICY_MISSING"
    VERIFICATION_SCOPE_MISSING = "GB5.VERIFICATION_SCOPE_MISSING"
    SELECTION_POLICY_MISMATCH = "GB5.SELECTION_POLICY_MISMATCH"
    CAPABILITY_JURISDICTION_MISMATCH = "GB5.CAPABILITY_JURISDICTION_MISMATCH"
    CHECKER_PROFILE_ROOT_INVALID = "GB5.CHECKER_PROFILE_ROOT_INVALID"


class FinlandBenchVerificationBindingStatus(StrEnum):
    """Passive comparability status for two benchmark verification runs."""

    MATCH = "match"
    MISMATCH = "mismatch"
    MISSING = "missing"


class FinlandBenchVerificationBindingCode(StrEnum):
    """Stable diagnostics for the benchmark comparability consumer."""

    LEFT_MANIFEST_MISSING = "GB5.LEFT_MANIFEST_MISSING"
    RIGHT_MANIFEST_MISSING = "GB5.RIGHT_MANIFEST_MISSING"
    LEFT_IDENTITY_MISSING = "GB5.LEFT_IDENTITY_MISSING"
    RIGHT_IDENTITY_MISSING = "GB5.RIGHT_IDENTITY_MISSING"
    CORPUS_SNAPSHOT_MISMATCH = "GB5.CORPUS_SNAPSHOT_MISMATCH"
    SOURCE_BUNDLE_MISMATCH = "GB5.SOURCE_BUNDLE_MISMATCH"
    EXECUTION_ENVIRONMENT_MISMATCH = "GB5.EXECUTION_ENVIRONMENT_MISMATCH"
    CAPABILITY_PROFILE_MISMATCH = "GB5.CAPABILITY_PROFILE_MISMATCH"
    CHECKER_PROFILE_MISMATCH = "GB5.CHECKER_PROFILE_MISMATCH"
    CHECKER_PROFILE_ROOT_MISMATCH = "GB5.CHECKER_PROFILE_ROOT_MISMATCH"
    SELECTION_POLICY_MISMATCH = "GB5.SELECTION_POLICY_MISMATCH"
    VERIFICATION_SCOPE_MISMATCH = "GB5.VERIFICATION_SCOPE_MISMATCH"


class FinlandBenchVerificationBindingError(ValueError):
    """Malformed persisted benchmark identity at the JSON boundary."""


class FinlandBenchVerificationIdentityError(ValueError):
    """Malformed typed input at the passive benchmark identity waist."""


def _identity_text(value: object, field_name: str) -> str:
    if type(value) is not str or not value.strip():
        raise FinlandBenchVerificationIdentityError(
            f"{field_name} must be an exact non-empty string"
        )
    return value.strip()


def _identity_hash(value: object, field_name: str) -> str:
    text = _identity_text(value, field_name)
    if not is_sha256_identifier(text):
        raise FinlandBenchVerificationIdentityError(
            f"{field_name} must be a SHA-256 identity"
        )
    return text if text.startswith("sha256:") else f"sha256:{text}"


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentityResidual:
    """One retained identity/input discrepancy; never a score or verdict."""

    code: FinlandBenchVerificationIdentityCode
    detail: str
    expected: str | None = None
    actual: str | None = None
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, FinlandBenchVerificationIdentityCode):
            raise FinlandBenchVerificationIdentityError(
                "identity residual code must be FinlandBenchVerificationIdentityCode"
            )
        object.__setattr__(self, "detail", _identity_text(self.detail, "detail"))
        for field_name in ("expected", "actual"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _identity_text(value, field_name))
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "fi_bench_verification_identity_residual",
                self.to_canonical_dict(include_id=False),
            ),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, WireValue]:
        value: dict[str, WireValue] = {
            "schema": FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA,
            "rule_id": FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID,
            "code": self.code.value,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
        }
        if include_id:
            value["residual_id"] = self.residual_id
        return value


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentityInputs:
    """Recomputed identity components supplied by their owning producers.

    This carrier contains source/environment/profile objects, not a caller-
    asserted verification-run ID.  The run ID is constructed below from the
    exact component identities and is never accepted as proof.
    """

    corpus_snapshot: CorpusSnapshotIdentity | None
    source_bundle_version: SourceBundleVersion | None
    execution_environment: ExecutionEnvironmentIdentity | None
    capability_profile: CapabilityProfileIdentity | None
    checker_profile_id: str | None
    checker_profile_root: str | None
    selection_policy_id: str | None
    verification_scope: str | None

    def __post_init__(self) -> None:
        typed = (
            ("corpus_snapshot", self.corpus_snapshot, CorpusSnapshotIdentity),
            ("source_bundle_version", self.source_bundle_version, SourceBundleVersion),
            (
                "execution_environment",
                self.execution_environment,
                ExecutionEnvironmentIdentity,
            ),
            ("capability_profile", self.capability_profile, CapabilityProfileIdentity),
        )
        for field_name, value, expected_type in typed:
            if value is not None and type(value) is not expected_type:
                raise FinlandBenchVerificationIdentityError(
                    f"{field_name} must be exactly {expected_type.__name__} or None"
                )
        for field_name, value in (
            ("checker_profile_id", self.checker_profile_id),
            ("checker_profile_root", self.checker_profile_root),
            ("selection_policy_id", self.selection_policy_id),
            ("verification_scope", self.verification_scope),
        ):
            if value is not None and type(value) is not str:
                raise FinlandBenchVerificationIdentityError(
                    f"{field_name} must be an exact string or None"
                )


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentity:
    """Complete/missing/mismatched passive identity account for one run."""

    run_label: str
    status: FinlandBenchVerificationIdentityStatus
    run_identity: VerificationRunIdentity | None
    residuals: tuple[FinlandBenchVerificationIdentityResidual, ...] = ()
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_label", _identity_text(self.run_label, "run_label"))
        if not isinstance(self.status, FinlandBenchVerificationIdentityStatus):
            raise FinlandBenchVerificationIdentityError(
                "identity status must be FinlandBenchVerificationIdentityStatus"
            )
        if self.run_identity is not None and type(self.run_identity) is not VerificationRunIdentity:
            raise FinlandBenchVerificationIdentityError(
                "run_identity must be exactly VerificationRunIdentity or None"
            )
        if type(self.residuals) is not tuple or any(
            type(item) is not FinlandBenchVerificationIdentityResidual
            for item in self.residuals
        ):
            raise FinlandBenchVerificationIdentityError(
                "residuals must be a tuple of exact identity residuals"
            )
        ordered = tuple(sorted(self.residuals, key=lambda item: item.residual_id))
        object.__setattr__(self, "residuals", ordered)
        if self.status is FinlandBenchVerificationIdentityStatus.COMPLETE:
            if self.run_identity is None or ordered:
                raise FinlandBenchVerificationIdentityError(
                    "complete identity must have a run identity and no residuals"
                )
            if self.run_identity.run_label != self.run_label:
                raise FinlandBenchVerificationIdentityError(
                    "run identity label differs from account label"
                )
        elif not ordered:
            raise FinlandBenchVerificationIdentityError(
                "missing or mismatched identity must retain a diagnostic"
            )
        object.__setattr__(self, "account_root", leaf_hash(
            "fi_bench_verification_identity",
            self.to_canonical_dict(include_root=False),
        ))

    @property
    def verification_run_id(self) -> str | None:
        return None if self.run_identity is None else self.run_identity.verification_run_id()

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, WireValue]:
        value = _wire_mapping(
            {
                "schema": FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA,
                "rule_id": FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID,
                "run_label": self.run_label,
                "status": self.status.value,
                "run_identity": (
                    None
                    if self.run_identity is None
                    else self.run_identity.to_canonical_dict()
                ),
                "verification_run_id": self.verification_run_id,
                "residuals": [item.to_canonical_dict() for item in self.residuals],
            },
            path="FinlandBenchVerificationIdentity",
        )
        if include_root:
            value["account_root"] = self.account_root
        return value

    def to_dict(self) -> dict[str, WireValue]:
        return self.to_canonical_dict()


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationBindingResidual:
    """One retained difference in the passive benchmark comparison key."""

    code: FinlandBenchVerificationBindingCode
    field_name: str
    detail: str
    left: str | None = None
    right: str | None = None
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, FinlandBenchVerificationBindingCode):
            raise FinlandBenchVerificationBindingError(
                "binding residual code must be FinlandBenchVerificationBindingCode"
            )
        object.__setattr__(self, "field_name", _identity_text(self.field_name, "field_name"))
        object.__setattr__(self, "detail", _identity_text(self.detail, "detail"))
        for field_name in ("left", "right"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _identity_text(value, field_name))
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "fi_bench_verification_binding_residual",
                self.to_canonical_dict(include_id=False),
            ),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, WireValue]:
        value: dict[str, WireValue] = {
            "schema": "lawvm.finland_bench_verification_binding.v1",
            "rule_id": "fi.bench.verification_binding.v1",
            "code": self.code.value,
            "field_name": self.field_name,
            "detail": self.detail,
            "left": self.left,
            "right": self.right,
        }
        if include_id:
            value["residual_id"] = self.residual_id
        return value


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationBinding:
    """Passive comparison account for two saved benchmark identities.

    The comparison key is made only from source, environment, capability,
    checker, policy, and scope identities.  Numerical benchmark results,
    display labels, timestamps, and run-result roots never decide this status.
    """

    left_label: str
    right_label: str
    status: FinlandBenchVerificationBindingStatus
    left_verification_run_id: str | None
    right_verification_run_id: str | None
    residuals: tuple[FinlandBenchVerificationBindingResidual, ...] = ()
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "left_label", _identity_text(self.left_label, "left_label"))
        object.__setattr__(self, "right_label", _identity_text(self.right_label, "right_label"))
        if not isinstance(self.status, FinlandBenchVerificationBindingStatus):
            raise FinlandBenchVerificationBindingError(
                "binding status must be FinlandBenchVerificationBindingStatus"
            )
        for field_name in ("left_verification_run_id", "right_verification_run_id"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _identity_hash(value, field_name))
        if type(self.residuals) is not tuple or any(
            type(item) is not FinlandBenchVerificationBindingResidual
            for item in self.residuals
        ):
            raise FinlandBenchVerificationBindingError(
                "residuals must be a tuple of exact binding residuals"
            )
        ordered = tuple(sorted(self.residuals, key=lambda item: item.residual_id))
        object.__setattr__(self, "residuals", ordered)
        if self.status is FinlandBenchVerificationBindingStatus.MATCH and ordered:
            raise FinlandBenchVerificationBindingError(
                "matching binding cannot retain residuals"
            )
        if self.status is not FinlandBenchVerificationBindingStatus.MATCH and not ordered:
            raise FinlandBenchVerificationBindingError(
                "non-matching binding must retain a diagnostic"
            )
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                "fi_bench_verification_binding",
                self.to_canonical_dict(include_root=False),
            ),
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, WireValue]:
        value: dict[str, WireValue] = {
            "schema": "lawvm.finland_bench_verification_binding.v1",
            "rule_id": "fi.bench.verification_binding.v1",
            "left_label": self.left_label,
            "right_label": self.right_label,
            "status": self.status.value,
            "left_verification_run_id": self.left_verification_run_id,
            "right_verification_run_id": self.right_verification_run_id,
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }
        if include_root:
            value["account_root"] = self.account_root
        return value

    def to_dict(self) -> dict[str, WireValue]:
        return self.to_canonical_dict()


class FinlandBenchVerificationObservationCodec:
    """Strict storage framing for one passive GB5 verification observation."""

    schema_id = FINLAND_BENCH_VERIFICATION_STREAM_SCHEMA
    _KEYS = frozenset({"schema", "rule_id", "identity"})

    @classmethod
    def encode(cls, identity: FinlandBenchVerificationIdentity) -> bytes:
        if type(identity) is not FinlandBenchVerificationIdentity:
            raise FinlandBenchVerificationIdentityError(
                "verification observation codec requires exact identity carrier"
            )
        return canonical_json_bytes(
            {
                "schema": cls.schema_id,
                "rule_id": "fi.bench.verification_observation.v1",
                "identity": identity.to_canonical_dict(),
            }
        )

    @classmethod
    def decode(cls, payload: bytes) -> dict[str, WireValue]:
        if type(payload) is not bytes:
            raise FinlandBenchVerificationIdentityError(
                "verification observation codec input must be bytes"
            )
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise FinlandBenchVerificationIdentityError(
                "verification observation codec payload is not UTF-8 JSON"
            ) from error
        if type(decoded) is not dict or set(decoded) != cls._KEYS:
            raise FinlandBenchVerificationIdentityError(
                "verification observation codec envelope fields are not exact"
            )
        if decoded["schema"] != cls.schema_id or decoded["rule_id"] != (
            "fi.bench.verification_observation.v1"
        ):
            raise FinlandBenchVerificationIdentityError(
                "verification observation codec schema is unsupported"
            )
        if type(decoded["identity"]) is not dict:
            raise FinlandBenchVerificationIdentityError(
                "verification observation identity projection is not a mapping"
            )
        return cast(dict[str, WireValue], decoded)


class FinlandBenchVerificationStreamAdapter:
    """Bind GB5's passive identity codec to one caller-owned stream key."""

    codec_schema = FINLAND_BENCH_VERIFICATION_STREAM_SCHEMA

    @classmethod
    def append_observation(
        cls,
        *,
        store: SemanticStreamStore,
        stream_id: str,
        identity: FinlandBenchVerificationIdentity,
        expected_head: SemanticStreamHead,
        idempotency_key: str,
        actor: str,
    ) -> SemanticStreamCommitReceipt:
        if type(store) is not SemanticStreamStore:
            raise TypeError("store must be exactly SemanticStreamStore")
        stream = _identity_text(stream_id, "stream_id")
        if ":" not in stream:
            raise FinlandBenchVerificationIdentityError(
                "verification stream id must include an explicit namespace"
            )
        if expected_head.stream_id != stream:
            raise FinlandBenchVerificationIdentityError(
                "verification stream head belongs to a different stream"
            )
        payload = FinlandBenchVerificationObservationCodec.encode(identity)
        object_id = "sha256:" + hashlib.sha256(payload).hexdigest()
        reference = store.put_object(
            schema_id=cls.codec_schema,
            object_id=object_id,
            payload=payload,
        )
        return store.append(
            SemanticStreamAppendRequest(
                stream_id=stream,
                expected_head_hash=expected_head.head_hash,
                expected_generation=expected_head.generation,
                record=reference,
                idempotency_key=idempotency_key,
                actor=actor,
            )
        )

    @classmethod
    def read_observations(
        cls,
        *,
        store: SemanticStreamStore,
        stream_id: str,
    ) -> tuple[dict[str, WireValue], ...]:
        if type(store) is not SemanticStreamStore:
            raise TypeError("store must be exactly SemanticStreamStore")
        stream = _identity_text(stream_id, "stream_id")
        events = store.read_stream(stream_id=stream)
        return tuple(
            FinlandBenchVerificationObservationCodec.decode(
                store.read_object(
                    schema_id=event.record.schema_id,
                    object_id=event.record.object_id,
                )
            )
            for event in events
        )


@dataclass(frozen=True, slots=True)
class _VerificationBindingComponent:
    """Named comparison component; field order is never semantic identity."""

    code: FinlandBenchVerificationBindingCode
    field_name: str
    left: str
    right: str


def compare_finland_bench_verification_identities(
    *,
    left: FinlandBenchVerificationIdentity | None,
    right: FinlandBenchVerificationIdentity | None,
    left_label: str,
    right_label: str,
    left_manifest_available: bool = True,
    right_manifest_available: bool = True,
) -> FinlandBenchVerificationBinding:
    """Compare two passive identities without filtering benchmark rows."""

    residuals: list[FinlandBenchVerificationBindingResidual] = []
    if not left_manifest_available:
        residuals.append(
            FinlandBenchVerificationBindingResidual(
                code=FinlandBenchVerificationBindingCode.LEFT_MANIFEST_MISSING,
                field_name="manifest",
                detail="left benchmark manifest is absent",
            )
        )
    elif left is None or left.status is not FinlandBenchVerificationIdentityStatus.COMPLETE:
        residuals.append(
            FinlandBenchVerificationBindingResidual(
                code=FinlandBenchVerificationBindingCode.LEFT_IDENTITY_MISSING,
                field_name="verification_identity",
                detail="left benchmark identity is not complete",
                left=(left.status.value if left is not None else None),
            )
        )
    if not right_manifest_available:
        residuals.append(
            FinlandBenchVerificationBindingResidual(
                code=FinlandBenchVerificationBindingCode.RIGHT_MANIFEST_MISSING,
                field_name="manifest",
                detail="right benchmark manifest is absent",
            )
        )
    elif right is None or right.status is not FinlandBenchVerificationIdentityStatus.COMPLETE:
        residuals.append(
            FinlandBenchVerificationBindingResidual(
                code=FinlandBenchVerificationBindingCode.RIGHT_IDENTITY_MISSING,
                field_name="verification_identity",
                detail="right benchmark identity is not complete",
                right=(right.status.value if right is not None else None),
            )
        )
    if residuals:
        return FinlandBenchVerificationBinding(
            left_label=left_label,
            right_label=right_label,
            status=FinlandBenchVerificationBindingStatus.MISSING,
            left_verification_run_id=(
                left.verification_run_id
                if left is not None
                else None
            ),
            right_verification_run_id=(
                right.verification_run_id
                if right is not None
                else None
            ),
            residuals=tuple(residuals),
        )

    if not (left is not None and left.run_identity is not None):
        raise AssertionError("invariant violated: left is not None and left.run_identity is not None")
    if not (right is not None and right.run_identity is not None):
        raise AssertionError("invariant violated: right is not None and right.run_identity is not None")
    components = (
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.CORPUS_SNAPSHOT_MISMATCH,
            field_name="corpus_snapshot_id",
            left=left.run_identity.corpus_snapshot_id,
            right=right.run_identity.corpus_snapshot_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.SOURCE_BUNDLE_MISMATCH,
            field_name="source_bundle_version_id",
            left=left.run_identity.source_bundle_version_id,
            right=right.run_identity.source_bundle_version_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.EXECUTION_ENVIRONMENT_MISMATCH,
            field_name="execution_environment_id",
            left=left.run_identity.execution_environment_id,
            right=right.run_identity.execution_environment_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.CAPABILITY_PROFILE_MISMATCH,
            field_name="capability_profile_identity_id",
            left=left.run_identity.capability_profile_identity_id,
            right=right.run_identity.capability_profile_identity_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.CHECKER_PROFILE_MISMATCH,
            field_name="checker_profile_id",
            left=left.run_identity.checker_profile_id,
            right=right.run_identity.checker_profile_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.CHECKER_PROFILE_ROOT_MISMATCH,
            field_name="checker_profile_root",
            left=left.run_identity.checker_profile_root,
            right=right.run_identity.checker_profile_root,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.SELECTION_POLICY_MISMATCH,
            field_name="selection_policy_id",
            left=left.run_identity.selection_policy_id,
            right=right.run_identity.selection_policy_id,
        ),
        _VerificationBindingComponent(
            code=FinlandBenchVerificationBindingCode.VERIFICATION_SCOPE_MISMATCH,
            field_name="verification_scope",
            left=left.run_identity.verification_scope,
            right=right.run_identity.verification_scope,
        ),
    )
    residuals = [
        FinlandBenchVerificationBindingResidual(
            code=component.code,
            field_name=component.field_name,
            detail=f"benchmark verification component differs: {component.field_name}",
            left=component.left,
            right=component.right,
        )
        for component in components
        if component.left != component.right
    ]
    return FinlandBenchVerificationBinding(
        left_label=left_label,
        right_label=right_label,
        status=(
            FinlandBenchVerificationBindingStatus.MATCH
            if not residuals
            else FinlandBenchVerificationBindingStatus.MISMATCH
        ),
        left_verification_run_id=left.verification_run_id,
        right_verification_run_id=right.verification_run_id,
        residuals=tuple(residuals),
    )


def _parse_verification_run_identity(value: object) -> VerificationRunIdentity:
    if type(value) is not dict:
        raise FinlandBenchVerificationBindingError(
            "verification_identity.run_identity must be a JSON object"
        )
    typed_value = cast(dict[str, object], value)
    try:
        return VerificationRunIdentity(
            run_label=_identity_text(typed_value["run_label"], "run_label"),
            corpus_snapshot_id=_identity_hash(
                typed_value["corpus_snapshot_id"], "corpus_snapshot_id"
            ),
            source_bundle_version_id=_identity_hash(
                typed_value["source_bundle_version_id"], "source_bundle_version_id"
            ),
            execution_environment_id=_identity_hash(
                typed_value["execution_environment_id"], "execution_environment_id"
            ),
            capability_profile_identity_id=_identity_hash(
                typed_value["capability_profile_identity_id"],
                "capability_profile_identity_id",
            ),
            checker_profile_id=_identity_text(
                typed_value["checker_profile_id"], "checker_profile_id"
            ),
            checker_profile_root=_identity_hash(
                typed_value["checker_profile_root"], "checker_profile_root"
            ),
            selection_policy_id=_identity_text(
                typed_value["selection_policy_id"], "selection_policy_id"
            ),
            verification_scope=_identity_text(
                typed_value["verification_scope"], "verification_scope"
            ),
            schema=_identity_text(typed_value["schema"], "schema"),
        )
    except (KeyError, TypeError, VerificationIdentityError) as error:
        raise FinlandBenchVerificationBindingError(
            f"invalid verification run identity: {error}"
        ) from error


def load_finland_bench_verification_identity(
    path: Path,
) -> FinlandBenchVerificationIdentity:
    """Load and recompute one manifest identity at the local JSON boundary."""

    if not isinstance(path, Path):
        raise FinlandBenchVerificationBindingError("manifest path must be a pathlib Path")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise FinlandBenchVerificationBindingError(
            f"benchmark manifest could not be read: {error}"
        ) from error
    if type(payload) is not dict:
        raise FinlandBenchVerificationBindingError("benchmark manifest must be a JSON object")
    value = payload.get("verification_identity")
    if type(value) is not dict:
        raise FinlandBenchVerificationBindingError(
            "benchmark manifest has no typed verification_identity object"
        )
    typed_value = cast(dict[str, object], value)
    try:
        status = FinlandBenchVerificationIdentityStatus(typed_value["status"])
        run_identity_value = typed_value.get("run_identity")
        run_identity = (
            None
            if run_identity_value is None
            else _parse_verification_run_identity(run_identity_value)
        )
        residual_values = typed_value.get("residuals")
        if type(residual_values) is not list:
            raise FinlandBenchVerificationBindingError(
                "verification_identity.residuals must be a JSON list"
            )
        residuals: list[FinlandBenchVerificationIdentityResidual] = []
        for row in residual_values:
            if type(row) is not dict:
                raise FinlandBenchVerificationBindingError(
                    "verification identity residual must be a JSON object"
                )
            typed_row = cast(dict[str, object], row)
            residuals.append(
                FinlandBenchVerificationIdentityResidual(
                    code=FinlandBenchVerificationIdentityCode(typed_row["code"]),
                    detail=_identity_text(typed_row["detail"], "detail"),
                    expected=(
                        None
                        if typed_row.get("expected") is None
                        else _identity_text(typed_row["expected"], "expected")
                    ),
                    actual=(
                        None
                        if typed_row.get("actual") is None
                        else _identity_text(typed_row["actual"], "actual")
                    ),
                )
            )
        identity = FinlandBenchVerificationIdentity(
            run_label=_identity_text(typed_value["run_label"], "run_label"),
            status=status,
            run_identity=run_identity,
            residuals=tuple(residuals),
        )
    except (KeyError, TypeError, ValueError, FinlandBenchVerificationIdentityError) as error:
        raise FinlandBenchVerificationBindingError(
            f"invalid benchmark verification identity: {error}"
        ) from error
    supplied_root = typed_value.get("account_root")
    if supplied_root != identity.account_root:
        raise FinlandBenchVerificationBindingError(
            "benchmark verification identity account_root does not recompute"
        )
    return identity


def _missing_identity_residual(
    code: FinlandBenchVerificationIdentityCode,
    detail: str,
) -> FinlandBenchVerificationIdentityResidual:
    return FinlandBenchVerificationIdentityResidual(code=code, detail=detail)


def build_finland_bench_verification_identity(
    *,
    run_label: str,
    inputs: FinlandBenchVerificationIdentityInputs,
) -> FinlandBenchVerificationIdentity:
    """Recompute a passive verification identity from owning typed objects."""

    if type(inputs) is not FinlandBenchVerificationIdentityInputs:
        raise FinlandBenchVerificationIdentityError(
            "inputs must be exactly FinlandBenchVerificationIdentityInputs"
        )
    residuals: list[FinlandBenchVerificationIdentityResidual] = []
    if all(
        value is None
        for value in (
            inputs.corpus_snapshot,
            inputs.source_bundle_version,
            inputs.execution_environment,
            inputs.capability_profile,
            inputs.checker_profile_id,
            inputs.checker_profile_root,
            inputs.selection_policy_id,
            inputs.verification_scope,
        )
    ):
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CONTEXT_NOT_SUPPLIED,
            "no owning verification-identity context was supplied",
        ))
    if inputs.corpus_snapshot is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CORPUS_SNAPSHOT_MISSING,
            "the owning source-entry/corpus snapshot was not supplied",
        ))
    if inputs.source_bundle_version is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.SOURCE_BUNDLE_MISSING,
            "the owning source-bundle version was not supplied",
        ))
    if inputs.execution_environment is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.EXECUTION_ENVIRONMENT_MISSING,
            "the execution environment identity was not supplied",
        ))
    if inputs.capability_profile is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CAPABILITY_PROFILE_MISSING,
            "the descriptive capability profile identity was not supplied",
        ))
    if inputs.checker_profile_id is None or not inputs.checker_profile_id.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_MISSING,
            "checker_profile_id was not supplied",
        ))
    if inputs.checker_profile_root is None or not inputs.checker_profile_root.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_MISSING,
            "checker_profile_root was not supplied",
        ))
    if inputs.selection_policy_id is None or not inputs.selection_policy_id.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.SELECTION_POLICY_MISSING,
            "selection_policy_id was not supplied",
        ))
    if inputs.verification_scope is None or not inputs.verification_scope.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.VERIFICATION_SCOPE_MISSING,
            "verification_scope was not supplied",
        ))
    if residuals:
        return FinlandBenchVerificationIdentity(
            run_label=run_label,
            status=FinlandBenchVerificationIdentityStatus.MISSING,
            run_identity=None,
            residuals=tuple(residuals),
        )

    if inputs.corpus_snapshot is None:
        raise AssertionError("invariant violated: inputs.corpus_snapshot is not None")
    if inputs.source_bundle_version is None:
        raise AssertionError("invariant violated: inputs.source_bundle_version is not None")
    if inputs.execution_environment is None:
        raise AssertionError("invariant violated: inputs.execution_environment is not None")
    if inputs.capability_profile is None:
        raise AssertionError("invariant violated: inputs.capability_profile is not None")
    if inputs.checker_profile_id is None:
        raise AssertionError("invariant violated: inputs.checker_profile_id is not None")
    if inputs.checker_profile_root is None:
        raise AssertionError("invariant violated: inputs.checker_profile_root is not None")
    if inputs.selection_policy_id is None:
        raise AssertionError("invariant violated: inputs.selection_policy_id is not None")
    if inputs.verification_scope is None:
        raise AssertionError("invariant violated: inputs.verification_scope is not None")
    mismatch_residuals: list[FinlandBenchVerificationIdentityResidual] = []
    if inputs.selection_policy_id != inputs.corpus_snapshot.selection_policy_id:
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.SELECTION_POLICY_MISMATCH,
            detail="run selection policy differs from the corpus snapshot policy",
            expected=inputs.corpus_snapshot.selection_policy_id,
            actual=inputs.selection_policy_id,
        ))
    if inputs.capability_profile.jurisdiction != inputs.corpus_snapshot.jurisdiction:
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.CAPABILITY_JURISDICTION_MISMATCH,
            detail="capability jurisdiction differs from the corpus snapshot",
            expected=inputs.corpus_snapshot.jurisdiction,
            actual=inputs.capability_profile.jurisdiction,
        ))
    if not is_sha256_identifier(inputs.checker_profile_root):
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_ROOT_INVALID,
            detail="checker profile root is not a SHA-256 identity",
            actual=inputs.checker_profile_root,
        ))
    if mismatch_residuals:
        return FinlandBenchVerificationIdentity(
            run_label=run_label,
            status=FinlandBenchVerificationIdentityStatus.MISMATCH,
            run_identity=None,
            residuals=tuple(mismatch_residuals),
        )

    run_identity = VerificationRunIdentity(
        run_label=run_label,
        corpus_snapshot_id=inputs.corpus_snapshot.corpus_snapshot_id(),
        source_bundle_version_id=inputs.source_bundle_version.source_bundle_version_id(),
        execution_environment_id=inputs.execution_environment.execution_environment_id(),
        capability_profile_identity_id=inputs.capability_profile.capability_profile_identity_id(),
        checker_profile_id=_identity_text(inputs.checker_profile_id, "checker_profile_id"),
        checker_profile_root=_identity_hash(inputs.checker_profile_root, "checker_profile_root"),
        selection_policy_id=_identity_text(inputs.selection_policy_id, "selection_policy_id"),
        verification_scope=_identity_text(inputs.verification_scope, "verification_scope"),
    )
    return FinlandBenchVerificationIdentity(
        run_label=run_label,
        status=FinlandBenchVerificationIdentityStatus.COMPLETE,
        run_identity=run_identity,
    )


@dataclass(frozen=True, slots=True)
class FinlandBenchRunDisposition:
    """One attempted corpus unit and its non-authoritative bench disposition."""

    unit_id: str
    amendment_count: int
    bench_status: BenchStatus
    raw_status: str
    structural_similarity: float | None
    text_similarity: float | None
    elapsed_seconds: float
    replay_elapsed_seconds: float | None = None
    commensurability_status: str = "UNJOINED"
    commensurability_proof_id: str = ""

    def __post_init__(self) -> None:
        if type(self.unit_id) is not str or not self.unit_id.strip():
            raise ValueError("unit_id must be non-empty text")
        if type(self.amendment_count) is not int or self.amendment_count < 0:
            raise ValueError("amendment_count must be a non-negative integer")
        if type(self.bench_status) is not BenchStatus:
            raise TypeError("bench_status must be BenchStatus")
        if type(self.raw_status) is not str or not self.raw_status.strip():
            raise ValueError("raw_status must be non-empty text")
        for field_name in ("structural_similarity", "text_similarity"):
            value = getattr(self, field_name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValueError(f"{field_name} must be in [0, 1] or None")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")
        if self.replay_elapsed_seconds is not None and self.replay_elapsed_seconds < 0:
            raise ValueError("replay_elapsed_seconds must be non-negative")
        for field_name in ("commensurability_status", "commensurability_proof_id"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.commensurability_status.strip():
            raise ValueError("commensurability_status must be non-empty")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "unit_id": self.unit_id,
                "amendment_count": self.amendment_count,
                "bench_status": self.bench_status.value,
                "raw_status": self.raw_status,
                "structural_similarity": self.structural_similarity,
                "text_similarity": self.text_similarity,
                "elapsed_seconds": self.elapsed_seconds,
                "replay_elapsed_seconds": self.replay_elapsed_seconds,
                "commensurability_status": self.commensurability_status,
                "commensurability_proof_id": self.commensurability_proof_id,
            },
            path="FinlandBenchRunDisposition",
        )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_archive_fingerprint(path: Path) -> str:
    """Return a bounded archive identity without hashing a multi-GB database.

    The Finlex farchive is itself a content-addressed store and can exceed
    several GiB.  A full-byte hash on every benchmark run would turn the
    manifest into a new heavy phase.  The canonical lightweight fingerprint
    is the archive size plus nanosecond mtime, matching the projection
    freshness contract; the algorithm is named in the value so it cannot be
    mistaken for a content digest.
    """

    if not path.exists():
        return ""
    stat = path.stat()
    payload = f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii")
    return "size_mtime_ns:sha256:" + hashlib.sha256(payload).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class FinlandBenchRunManifest:
    """Typed identity and complete disposition account for one saved run."""

    label: str
    timestamp: str
    mode: str
    language: str
    corpus_path: str
    selection_as_of: str
    corpus_sha256: str
    lock_sha256: str
    source_archive_path: str
    source_archive_fingerprint: str
    dispositions: tuple[FinlandBenchRunDisposition, ...]
    verification_identity: FinlandBenchVerificationIdentity

    def __post_init__(self) -> None:
        for field_name in (
            "label",
            "timestamp",
            "mode",
            "language",
            "corpus_path",
            "selection_as_of",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
            if not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} must be non-empty")
        if self.language not in {"fi", "sv"}:
            raise ValueError("language must be fi or sv")
        if type(self.corpus_sha256) is not str or type(self.lock_sha256) is not str:
            raise TypeError("manifest digests must be text")
        for field_name in ("source_archive_path", "source_archive_fingerprint"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.dispositions) is not tuple or any(
            type(row) is not FinlandBenchRunDisposition for row in self.dispositions
        ):
            raise TypeError("dispositions must be a tuple of typed rows")
        if type(self.verification_identity) is not FinlandBenchVerificationIdentity:
            raise TypeError(
                "verification_identity must be exactly "
                "FinlandBenchVerificationIdentity"
            )
        if self.verification_identity.run_label != self.label:
            raise ValueError(
                "verification identity label must equal benchmark manifest label"
            )
        unit_ids = [row.unit_id for row in self.dispositions]
        if len(unit_ids) != len(set(unit_ids)):
            raise ValueError("benchmark manifest contains duplicate unit IDs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "schema": FINLAND_BENCH_RUN_MANIFEST_SCHEMA,
                "rule_id": FINLAND_BENCH_RUN_MANIFEST_RULE_ID,
                "label": self.label,
                "timestamp": self.timestamp,
                "mode": self.mode,
                "language": self.language,
                "corpus_path": self.corpus_path,
                "selection_as_of": self.selection_as_of,
                "corpus_sha256": self.corpus_sha256,
                "lock_sha256": self.lock_sha256,
                "source_archive_path": self.source_archive_path,
                "source_archive_fingerprint": self.source_archive_fingerprint,
                "unit_count": len(self.dispositions),
                "dispositions": [row.to_dict() for row in self.dispositions],
                "verification_identity": self.verification_identity.to_dict(),
            },
            path="FinlandBenchRunManifest",
        )


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


def build_finland_bench_run_manifest(
    *,
    label: str,
    timestamp: str,
    mode: str,
    language: str,
    corpus_path: str,
    selection_as_of: str,
    source_archive_path: str,
    lock_path: str,
    dispositions: tuple[FinlandBenchRunDisposition, ...],
    verification_identity_inputs: FinlandBenchVerificationIdentityInputs | None = None,
) -> FinlandBenchRunManifest:
    """Build a manifest while preserving explicit missing-file evidence."""

    corpus = Path(corpus_path)
    lock = Path(lock_path)
    archive = Path(source_archive_path)
    identity = build_finland_bench_verification_identity(
        run_label=label,
        inputs=(
            verification_identity_inputs
            if verification_identity_inputs is not None
            else FinlandBenchVerificationIdentityInputs(
                corpus_snapshot=None,
                source_bundle_version=None,
                execution_environment=None,
                capability_profile=None,
                checker_profile_id=None,
                checker_profile_root=None,
                selection_policy_id=None,
                verification_scope=None,
            )
        ),
    )
    return FinlandBenchRunManifest(
        label=label,
        timestamp=timestamp,
        mode=mode,
        language=language,
        corpus_path=corpus_path,
        selection_as_of=selection_as_of,
        corpus_sha256=_sha256_file(corpus) if corpus.is_file() else "",
        lock_sha256=_sha256_file(lock) if lock.is_file() else "",
        source_archive_path=(str(archive.resolve()) if archive.exists() else source_archive_path),
        source_archive_fingerprint=_source_archive_fingerprint(archive),
        dispositions=dispositions,
        verification_identity=identity,
    )


__all__ = (
    "FINLAND_BENCH_RUN_MANIFEST_RULE_ID",
    "FINLAND_BENCH_RUN_MANIFEST_SCHEMA",
    "FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID",
    "FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA",
    "FinlandBenchVerificationIdentity",
    "FinlandBenchVerificationIdentityCode",
    "FinlandBenchVerificationBinding",
    "FinlandBenchVerificationBindingCode",
    "FinlandBenchVerificationBindingError",
    "FinlandBenchVerificationBindingResidual",
    "FinlandBenchVerificationBindingStatus",
    "FinlandBenchVerificationObservationCodec",
    "FinlandBenchVerificationStreamAdapter",
    "FinlandBenchVerificationIdentityError",
    "FinlandBenchVerificationIdentityInputs",
    "FinlandBenchVerificationIdentityResidual",
    "FinlandBenchVerificationIdentityStatus",
    "FinlandBenchRunDisposition",
    "FinlandBenchRunManifest",
    "build_finland_bench_verification_identity",
    "build_finland_bench_run_manifest",
    "compare_finland_bench_verification_identities",
    "load_finland_bench_verification_identity",
)
