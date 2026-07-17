"""Legacy execution-permit and total permit-mint result carriers.

AUTHORITY CONTAINMENT (S0, Pro 2026-07-17 §1). The v1 execution permit is
**legacy, permanently non-authorizing evidence**. It is retained ONLY so old
content-addressed artifacts stay loadable and addressable; it can never authorize
a mutation. Two invariants enforce that:

  * :attr:`LegacyExecutionPermitV1.authorizes_mutation` is a HARD ``False`` — it
    is NOT derived from a caller-set ``permit_status`` (a caller that constructs a
    ``permit_status=VALID`` legacy permit still gets ``authorizes_mutation=False``).
  * The content-address ``_identity_body`` is preserved BYTE-FOR-BYTE (including
    the historical ``authorizes_mutation`` body field derived from the wire
    ``permit_status``) so a re-loaded old artifact recomputes the SAME
    ``permit_id``. Addressability is a property of the frozen bytes; runtime
    capability is severed at the property boundary.

Future strict consolidated-law code must never accept this schema as authority:
:func:`reject_legacy_execution_permit` is the exact-type/-schema rejection the
strict lane calls. ``replay_authorized`` for a real write is minted only at an
explicit permit-acceptance boundary that does not exist yet; a landed write never
mints authority.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import cast

from .hashing import (
    JsonValue,
    SCHEMA_EXECUTION_PERMIT,
    SCHEMA_PERMIT_MINT_REJECTION,
    SCHEMA_PERMIT_MINT_RESULT,
    _DOMAIN_EXECUTION_PERMIT,
    _DOMAIN_PERMIT_MINT_REJECTION,
    _DOMAIN_PERMIT_MINT_RESULT,
    _normalize_hash_set,
    _normalize_optional,
    _normalize_required,
    _normalize_set,
    _require_enum,
    _require_hash,
    content_address,
)
from .types import (
    DependencyHead,
    EffectiveTimeScope,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    PermitMintStatus,
    PermitStatus,
    _normalize_dependencies,
)

@dataclass(frozen=True, slots=True)
class LegacyExecutionPermitV1:
    """Legacy v1 permit carrier — retained for addressability, NEVER authorizing.

    Historically this was "the sole pre-replay carrier with mutation authority".
    Under authority containment (S0) it is permanently non-authorizing evidence:
    :attr:`authorizes_mutation` is a hard ``False`` regardless of ``permit_status``.
    The identity body is byte-preserved so old ``permit_id`` values still resolve.
    """

    promotion_dossier_root: str
    candidate_claim_id: str
    candidate_id: str
    operation_materiality_commitment: str
    before_state_root: str
    expected_after_state_root: str
    predicted_receipt_set_root: str
    mutation_region: tuple[str, ...]
    branch_id: str
    profile_id: str
    policy_id: str
    policy_profile_fingerprint: str
    checker_id: str
    authority_regime: str
    jurisdiction: str
    effective_time_scope: EffectiveTimeScope
    issued_at: str
    dependency_heads: tuple[DependencyHead, ...]
    declared_migration_paths: tuple[str, ...] = ()
    declared_recovery_paths: tuple[str, ...] = ()
    declared_editorial_projection_paths: tuple[str, ...] = ()
    expires_at: str = ""
    consumption_semantics: PermitConsumptionSemantics = (
        PermitConsumptionSemantics.SINGLE_USE
    )
    permit_status: PermitStatus = PermitStatus.VALID
    permit_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(
            self.consumption_semantics,
            PermitConsumptionSemantics,
            "consumption_semantics",
        )
        _require_enum(self.permit_status, PermitStatus, "permit_status")
        if not isinstance(self.effective_time_scope, EffectiveTimeScope):
            raise TypeError("effective_time_scope must be EffectiveTimeScope")
        for field_name in (
            "promotion_dossier_root",
            "candidate_claim_id",
            "operation_materiality_commitment",
            "before_state_root",
            "expected_after_state_root",
            "predicted_receipt_set_root",
            "policy_profile_fingerprint",
        ):
            object.__setattr__(
                self,
                field_name,
                _require_hash(getattr(self, field_name), field_name),
            )
        for field_name in (
            "candidate_id",
            "branch_id",
            "profile_id",
            "policy_id",
            "checker_id",
            "authority_regime",
            "jurisdiction",
            "issued_at",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_required(getattr(self, field_name), field_name),
            )
        object.__setattr__(self, "expires_at", _normalize_optional(self.expires_at))
        region = _normalize_set(self.mutation_region, "mutation_region")
        if not region:
            raise ValueError("mutation_region must not be empty")
        object.__setattr__(self, "mutation_region", region)
        for field_name in (
            "declared_migration_paths",
            "declared_recovery_paths",
            "declared_editorial_projection_paths",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_set(getattr(self, field_name), field_name),
            )
        object.__setattr__(
            self,
            "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(
            self,
            "permit_id",
            content_address(_DOMAIN_EXECUTION_PERMIT, self._identity_body()),
        )

    @property
    def status(self) -> PermitStatus:
        """Compatibility view; the wire field is permit_status."""

        return self.permit_status

    @property
    def authorizes_mutation(self) -> bool:
        """HARD ``False`` (authority containment S0).

        A legacy permit can never authorize a mutation, even if a caller set
        ``permit_status=VALID``. Runtime capability is severed here; the frozen
        ``_identity_body`` below keeps the historical body field for addressability
        only. NEVER re-derive this from ``permit_status`` — that is the exact
        backwards case Pro §1 orders contained.
        """
        return False

    def _identity_body(self) -> dict[str, JsonValue]:
        # BYTE-PRESERVED for old-artifact addressability (S0): the historical
        # ``authorizes_mutation`` body field stays derived from the wire
        # ``permit_status`` so a re-loaded old permit recomputes the SAME
        # ``permit_id``. This is a frozen historical byte, NOT a runtime
        # capability — the :attr:`authorizes_mutation` property above is hard False.
        return {
            "schema": SCHEMA_EXECUTION_PERMIT,
            "authority_plane": "execution_permit",
            "authorizes_mutation": self.permit_status is PermitStatus.VALID,
            "promotion_dossier_root": self.promotion_dossier_root,
            "candidate_claim_id": self.candidate_claim_id,
            "candidate_id": self.candidate_id,
            "operation_materiality_commitment": (
                self.operation_materiality_commitment
            ),
            "before_state_root": self.before_state_root,
            "expected_after_state_root": self.expected_after_state_root,
            "predicted_receipt_set_root": self.predicted_receipt_set_root,
            "mutation_region": list(self.mutation_region),
            "declared_migration_paths": list(self.declared_migration_paths),
            "declared_recovery_paths": list(self.declared_recovery_paths),
            "declared_editorial_projection_paths": list(
                self.declared_editorial_projection_paths
            ),
            "branch_id": self.branch_id,
            "profile_id": self.profile_id,
            "policy_id": self.policy_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "checker_id": self.checker_id,
            "authority_regime": self.authority_regime,
            "jurisdiction": self.jurisdiction,
            "effective_time_scope": self.effective_time_scope.to_canonical_dict(),
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "dependency_heads": [
                dependency.to_canonical_dict()
                for dependency in self.dependency_heads
            ],
            "consumption_semantics": self.consumption_semantics.value,
            "permit_status": self.permit_status.value,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_EXECUTION_PERMIT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "permit_id": self.permit_id}


@dataclass(frozen=True, slots=True)
class PermitMintRejection:
    """Typed, conserved reason why a dossier could not mint a permit."""

    code: PermitMintRejectionCode
    message: str
    carrier: str = ""
    expected: str = ""
    actual: str = ""
    residual_ids: tuple[str, ...] = ()
    dependency_ids: tuple[str, ...] = ()
    rejection_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(self.code, PermitMintRejectionCode, "code")
        object.__setattr__(self, "message", _normalize_required(self.message, "message"))
        object.__setattr__(self, "carrier", _normalize_optional(self.carrier))
        object.__setattr__(self, "expected", _normalize_optional(self.expected))
        object.__setattr__(self, "actual", _normalize_optional(self.actual))
        object.__setattr__(
            self,
            "residual_ids",
            _normalize_hash_set(self.residual_ids, "residual_ids"),
        )
        object.__setattr__(
            self,
            "dependency_ids",
            _normalize_set(self.dependency_ids, "dependency_ids"),
        )
        object.__setattr__(
            self,
            "rejection_id",
            content_address(_DOMAIN_PERMIT_MINT_REJECTION, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PERMIT_MINT_REJECTION,
            "code": self.code.value,
            "message": self.message,
            "carrier": self.carrier,
            "expected": self.expected,
            "actual": self.actual,
            "residual_ids": list(self.residual_ids),
            "dependency_ids": list(self.dependency_ids),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_PERMIT_MINT_REJECTION, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "rejection_id": self.rejection_id}


@dataclass(frozen=True, slots=True)
class PermitMintResult:
    """Total permit-minter result: exactly one permit or one typed rejection."""

    result_status: PermitMintStatus
    permit: LegacyExecutionPermitV1 | None = None
    rejection: PermitMintRejection | None = None
    permit_mint_result_id: str = field(init=False)

    authorizes_mutation = False

    def __post_init__(self) -> None:
        _require_enum(self.result_status, PermitMintStatus, "result_status")
        if self.result_status is PermitMintStatus.MINTED:
            if not isinstance(self.permit, LegacyExecutionPermitV1) or self.rejection is not None:
                raise ValueError("minted result requires exactly one LegacyExecutionPermitV1")
        elif self.result_status is PermitMintStatus.REJECTED:
            if not isinstance(self.rejection, PermitMintRejection) or self.permit is not None:
                raise ValueError("rejected result requires exactly one PermitMintRejection")
        object.__setattr__(
            self,
            "permit_mint_result_id",
            content_address(_DOMAIN_PERMIT_MINT_RESULT, self._identity_body()),
        )

    @property
    def status(self) -> PermitMintStatus:
        """Compatibility view; the wire field is result_status."""

        return self.result_status

    @classmethod
    def minted(cls, permit: LegacyExecutionPermitV1) -> PermitMintResult:
        return cls(result_status=PermitMintStatus.MINTED, permit=permit)

    @classmethod
    def rejected(cls, rejection: PermitMintRejection) -> PermitMintResult:
        return cls(result_status=PermitMintStatus.REJECTED, rejection=rejection)

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PERMIT_MINT_RESULT,
            "authorizes_mutation": False,
            "result_status": self.result_status.value,
            "permit_id": self.permit.permit_id if self.permit is not None else "",
            "rejection": (
                self.rejection.to_canonical_dict()
                if self.rejection is not None
                else None
            ),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_PERMIT_MINT_RESULT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "permit_mint_result_id": self.permit_mint_result_id,
        }


def _rejected(
    code: PermitMintRejectionCode,
    message: str,
    *,
    carrier: str = "",
    expected: str = "",
    actual: str = "",
    residual_ids: tuple[str, ...] = (),
    dependency_ids: tuple[str, ...] = (),
) -> PermitMintResult:
    return PermitMintResult.rejected(
        PermitMintRejection(
            code=code,
            message=message,
            carrier=carrier,
            expected=expected,
            actual=actual,
            residual_ids=residual_ids,
            dependency_ids=dependency_ids,
        )
    )


def _dependency_dicts(
    dependencies: Sequence[DependencyHead],
) -> tuple[dict[str, JsonValue], ...]:
    return tuple(dependency.to_canonical_dict() for dependency in dependencies)


# ---------------------------------------------------------------------------
# Strict-lane rejection of the legacy permit schema (authority containment §1.3)
# ---------------------------------------------------------------------------

#: The exact wire schema of the legacy, non-authorizing permit. Future strict
#: consolidated-law code rejects this schema by identity (see
#: :func:`reject_legacy_execution_permit`).
LEGACY_EXECUTION_PERMIT_SCHEMA: str = SCHEMA_EXECUTION_PERMIT


class LegacyExecutionPermitRejected(ValueError):
    """A strict path was handed a legacy (non-authorizing) execution permit.

    The legacy v1 permit is retained for addressability only; it can never grant
    authority for a strict consolidated-law artifact. A strict path that observes
    it must reject exactly — never coerce it into authority.
    """


def reject_legacy_execution_permit(
    candidate: LegacyExecutionPermitV1 | Mapping[str, object] | list[object],
) -> None:
    """Fail-closed rejection helper for the future strict lane (§1.3, S0-04).

    Raises :class:`LegacyExecutionPermitRejected` when ``candidate`` is a
    :class:`LegacyExecutionPermitV1` instance (or subclass), or a decoded mapping
    that carries the frozen legacy permit ``schema`` string OR ANY recognized legacy
    capability field (``permit_status`` / ``authorizes_mutation``). A strict
    consolidated-law path calls this to guarantee it never consumes the legacy permit
    as authority.

    AUTHORITY CONTAINMENT (S0-04, P2-S0-04): at this STRICT authority boundary the
    mapping arm accepts ONLY an EXACT primitive ``dict``. An arbitrary ``Mapping``
    implementation can expose the legacy schema through ``__getitem__`` / membership
    while OMITTING it from iteration (a ``HiddenLegacy`` mapping where
    ``dict(candidate) == {}`` yet ``candidate["schema"]`` is the legacy schema), so
    ``dict(candidate)`` is NOT a trustworthy snapshot of a hostile mapping. Any
    non-exact-``dict`` Mapping is therefore rejected FAIL-CLOSED — decode into an
    exact ``dict`` / closed typed carrier before this check. On an exact ``dict`` the
    builtin ``.get`` / membership cannot be overridden, so exact-key access is sound.

    The policy is FAIL-CLOSED on the recognized legacy shape: "not the exact legacy
    schema" is NEVER treated as proof of safety — a dict carrying a legacy capability
    field is rejected even with no/other ``schema``. NESTED ENVELOPES are IN contract
    and RECURSIVELY rejected THROUGH EVERY decoded-JSON container — exact ``dict`` AND
    exact ``list``: a ``{"payload": {"schema": legacy, ...}}`` wrapper and a
    ``{"payload": [{"schema": legacy, ...}]}`` list-envelope wrapper are both rejected
    via the container recursion (P2-S0-04). A nested non-exact-``dict`` Mapping, a
    non-exact-``list`` Sequence (tuple / list subclass), or a set is rejected
    FAIL-CLOSED for the same reason as the top level (its iteration/access may hide the
    legacy shape). An exact dict/list carrying neither the legacy schema nor any legacy
    capability field at any nesting depth (and inputs of an unrelated shape) passes
    through untouched.

    TOP-LEVEL FAIL-CLOSED CONTAINER FALLBACK (P4-S0-02): the top level is held to the
    SAME policy as a nested value. Only an exact ``dict`` (Mapping arm) and an exact
    ``list`` are trusted decoded-JSON containers. ANY OTHER top-level container — a
    ``list`` SUBCLASS, a ``tuple`` / other ``Sequence``, or a ``set`` — is rejected
    FAIL-CLOSED (a ``HostileList(list)([{"schema": legacy}])``, a
    ``({"schema": legacy},)`` tuple envelope, and a ``{...}`` set envelope all reject).
    A top-level scalar leaf (``str`` / ``bytes`` text, or a non-container of an
    unrelated shape) passes through untouched.
    """
    if isinstance(candidate, LegacyExecutionPermitV1):
        raise LegacyExecutionPermitRejected(
            "legacy execution permit "
            f"({LEGACY_EXECUTION_PERMIT_SCHEMA}) is non-authorizing and must not "
            "back a strict consolidated-law artifact"
        )
    if isinstance(candidate, Mapping):
        if type(candidate) is not dict:
            # A non-exact-dict Mapping cannot be trusted at a strict authority
            # boundary: its iteration/access may lie about (or hide) the legacy shape.
            raise LegacyExecutionPermitRejected(
                "a non-exact-dict Mapping cannot be trusted at the strict "
                "execution-permit authority boundary (its iteration/access may hide "
                "the legacy shape); decode into an exact dict / closed typed carrier "
                "before this check"
            )
        _reject_legacy_shape_recursively(cast("dict[object, object]", candidate))
        return
    if type(candidate) is list:
        # A top-level exact-list envelope is IN contract: traverse each element
        # through the same container recursion so a legacy shape hidden in a list
        # (``[{"schema": legacy}]``) cannot slip past (P2-S0-04).
        for element in cast("list[object]", candidate):
            _reject_legacy_in_nested_value(element)
        return
    # P4-S0-02 TOP-LEVEL fail-closed container fallback. The exact-dict and exact-list
    # arms above are the ONLY trusted top-level decoded-JSON containers. Mirror the
    # nested ``_reject_legacy_in_nested_value`` policy here so the top level is NOT
    # weaker than a nested value: a scalar leaf (``str`` / ``bytes`` text, or a
    # non-container of an unrelated shape such as ``int`` / ``None``) carries no nested
    # legacy shape and passes through untouched, but ANY OTHER top-level container — a
    # ``list`` SUBCLASS, a ``tuple`` / other ``Sequence``, or a ``set`` — is NOT a
    # trustworthy snapshot (its overridable iteration/access may hide the legacy shape
    # inside an envelope), so it is rejected FAIL-CLOSED exactly like a nested one.
    # Decode a top-level envelope into an exact ``dict`` / ``list`` first.
    if isinstance(candidate, (str, bytes, bytearray)):
        return
    if isinstance(candidate, (Sequence, Set)):
        raise LegacyExecutionPermitRejected(
            "a non-exact-dict/list top-level container (a list-subclass / tuple / "
            "other Sequence, or a set) cannot be trusted at the strict "
            "execution-permit authority boundary (its overridable iteration/access "
            "may hide the legacy shape inside an envelope); decode a top-level "
            "envelope into an exact dict / list first"
        )


def _reject_legacy_shape_recursively(snapshot: dict[object, object]) -> None:
    """Raise if an EXACT-dict snapshot carries the legacy permit shape (recursively).

    Reads the builtin (non-overridable) ``.get`` / membership of an exact ``dict``.
    Recurses into every nested decoded-JSON container value — exact ``dict`` AND exact
    ``list`` (the nested-envelope attack, including a list envelope); any other nested
    container (a non-exact-``dict`` Mapping, a non-exact-``list`` Sequence, or a set)
    is rejected fail-closed like the top level.
    """
    carries_legacy_schema = snapshot.get("schema") == LEGACY_EXECUTION_PERMIT_SCHEMA
    carries_capability_field = any(
        capability_field in snapshot
        for capability_field in ("permit_status", "authorizes_mutation")
    )
    if carries_legacy_schema or carries_capability_field:
        raise LegacyExecutionPermitRejected(
            "object carries the legacy execution-permit schema "
            f"({LEGACY_EXECUTION_PERMIT_SCHEMA}) or a legacy capability field "
            "(permit_status/authorizes_mutation); it is non-authorizing and "
            "must not back a strict consolidated-law artifact"
        )
    for value in snapshot.values():
        _reject_legacy_in_nested_value(value)


def _reject_legacy_in_nested_value(value: object) -> None:
    """Recurse into a nested decoded-JSON container value; fail-closed on hostile ones.

    Decoded JSON yields exactly exact ``dict`` / exact ``list`` containers plus scalar
    leaves (``str`` / ``int`` / ``float`` / ``bool`` / ``None``). Exact dict and exact
    list are traversed (a legacy shape hidden under ANY key or list index at ANY depth
    — including THROUGH a list envelope — is rejected). ``str`` / ``bytes`` are scalar
    text, not containers. Any OTHER container — a non-exact-``dict`` Mapping, a
    non-exact-``list`` Sequence (tuple / list subclass), or a set — is rejected
    FAIL-CLOSED: it may hide the legacy shape behind overridable iteration/access and
    is not a trustworthy decoded-JSON snapshot. Scalar leaves carry no nested shape and
    pass through untouched.

    P4-S0-02 also rejects a :class:`LegacyExecutionPermitV1` instance (or subclass)
    appearing as a nested value. Decoded JSON never yields a typed permit instance, so
    this is out-of-decoded-JSON-contract defense-in-depth: a typed permit is neither a
    ``dict``/``list`` nor a ``str``/``Mapping``/``Sequence``/``Set``, so without this
    guard it would fall through and PASS. It is the same non-authorizing carrier the
    top level rejects by identity, so it is rejected here too.
    """
    if isinstance(value, LegacyExecutionPermitV1):
        raise LegacyExecutionPermitRejected(
            "a LegacyExecutionPermitV1 instance nested inside a decoded container is "
            f"non-authorizing (schema {LEGACY_EXECUTION_PERMIT_SCHEMA}) and must not "
            "back a strict consolidated-law artifact"
        )
    if type(value) is dict:
        _reject_legacy_shape_recursively(cast("dict[object, object]", value))
        return
    if type(value) is list:
        for element in cast("list[object]", value):
            _reject_legacy_in_nested_value(element)
        return
    if isinstance(value, (str, bytes, bytearray)):
        return
    if isinstance(value, (Mapping, Sequence, Set)):
        raise LegacyExecutionPermitRejected(
            "a nested non-exact-dict/list container (a non-exact Mapping, a tuple / "
            "list-subclass Sequence, or a set) cannot be trusted at the strict "
            "execution-permit authority boundary (it may hide the legacy shape inside "
            "an envelope); decode nested envelopes into exact dicts/lists first"
        )
