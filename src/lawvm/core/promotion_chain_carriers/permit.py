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
:func:`reject_legacy_execution_permit` is the exact-type/-schema rejection such a
lane would call. There is currently NO production caller (a repository search finds
no call site); it is a fail-closed decode-boundary guard retained for a FUTURE strict
consolidated-law caller, not a helper any live path invokes today. ``effect_execution_authorization``
for a real write is minted only at an explicit permit-acceptance boundary that does not
exist yet; a landed write never mints authority.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
        object.__setattr__(self, 'promotion_dossier_root',
            _require_hash(self.promotion_dossier_root, 'promotion_dossier_root'),
        )
        object.__setattr__(self, 'candidate_claim_id',
            _require_hash(self.candidate_claim_id, 'candidate_claim_id'),
        )
        object.__setattr__(self, 'operation_materiality_commitment',
            _require_hash(self.operation_materiality_commitment, 'operation_materiality_commitment'),
        )
        object.__setattr__(self, 'before_state_root',
            _require_hash(self.before_state_root, 'before_state_root'),
        )
        object.__setattr__(self, 'expected_after_state_root',
            _require_hash(self.expected_after_state_root, 'expected_after_state_root'),
        )
        object.__setattr__(self, 'predicted_receipt_set_root',
            _require_hash(self.predicted_receipt_set_root, 'predicted_receipt_set_root'),
        )
        object.__setattr__(self, 'policy_profile_fingerprint',
            _require_hash(self.policy_profile_fingerprint, 'policy_profile_fingerprint'),
        )
        object.__setattr__(self, 'candidate_id',
            _normalize_required(self.candidate_id, 'candidate_id'),
        )
        object.__setattr__(self, 'branch_id',
            _normalize_required(self.branch_id, 'branch_id'),
        )
        object.__setattr__(self, 'profile_id',
            _normalize_required(self.profile_id, 'profile_id'),
        )
        object.__setattr__(self, 'policy_id',
            _normalize_required(self.policy_id, 'policy_id'),
        )
        object.__setattr__(self, 'checker_id',
            _normalize_required(self.checker_id, 'checker_id'),
        )
        object.__setattr__(self, 'authority_regime',
            _normalize_required(self.authority_regime, 'authority_regime'),
        )
        object.__setattr__(self, 'jurisdiction',
            _normalize_required(self.jurisdiction, 'jurisdiction'),
        )
        object.__setattr__(self, 'issued_at',
            _normalize_required(self.issued_at, 'issued_at'),
        )
        object.__setattr__(self, "expires_at", _normalize_optional(self.expires_at))
        region = _normalize_set(self.mutation_region, "mutation_region")
        if not region:
            raise ValueError("mutation_region must not be empty")
        object.__setattr__(self, "mutation_region", region)
        object.__setattr__(self, 'declared_migration_paths',
            _normalize_set(self.declared_migration_paths, 'declared_migration_paths'),
        )
        object.__setattr__(self, 'declared_recovery_paths',
            _normalize_set(self.declared_recovery_paths, 'declared_recovery_paths'),
        )
        object.__setattr__(self, 'declared_editorial_projection_paths',
            _normalize_set(self.declared_editorial_projection_paths, 'declared_editorial_projection_paths'),
        )
        object.__setattr__(self, "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(self, "permit_id",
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
        object.__setattr__(self, "residual_ids",
            _normalize_hash_set(self.residual_ids, "residual_ids"),
        )
        object.__setattr__(self, "dependency_ids",
            _normalize_set(self.dependency_ids, "dependency_ids"),
        )
        object.__setattr__(self, "rejection_id",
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
        object.__setattr__(self, "permit_mint_result_id",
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


# P5-S0-01 WHITELIST leaf set. A decoded-JSON permit envelope legitimately contains
# EXACTLY these scalar leaf values: ``str`` text, ``int`` / ``float`` numbers,
# ``bool``, and ``None`` (``json.loads`` yields no other scalar). ``bytes`` /
# ``bytearray`` are not JSON-native but the boundary also treats them as opaque scalar
# TEXT (they cannot carry a nested dict/list legacy shape), so they are whitelisted for
# parity with the prior behaviour. Membership is by EXACT type (``type(x) in ...``), so
# a scalar SUBCLASS (e.g. an ``IntEnum`` or a ``str`` subclass) is NOT admitted — decoded
# JSON never produces one, and exact-type keeps the leaf admission fail-closed against a
# multiply-inheriting hybrid (e.g. ``class Evil(int, dict)``).
_WHITELISTED_SCALAR_LEAF_TYPES: frozenset[type] = frozenset(
    {str, bytes, bytearray, int, float, bool, type(None)}
)


def _is_whitelisted_scalar_leaf(value: object) -> bool:
    """True iff ``value`` is an EXACT-typed whitelisted scalar leaf (P5-S0-01).

    A scalar leaf carries no nested decoded-JSON container, so it cannot hide a legacy
    permit shape and passes through untouched. Exact-type membership (not ``isinstance``)
    so no scalar subclass — nor a hybrid that also subclasses a container — is admitted.
    """
    return type(value) in _WHITELISTED_SCALAR_LEAF_TYPES


def reject_legacy_execution_permit(
    candidate: LegacyExecutionPermitV1 | Mapping[str, object] | list[object],
) -> None:
    """Fail-closed rejection helper for the future strict lane (§1.3, S0-04).

    Raises :class:`LegacyExecutionPermitRejected` when ``candidate`` is a
    :class:`LegacyExecutionPermitV1` instance (or subclass), or a decoded mapping
    that carries the frozen legacy permit ``schema`` string OR ANY recognized legacy
    capability field (``permit_status`` / ``authorizes_mutation``). There is currently
    NO production caller — a repository search finds no call site; this is a fail-closed
    decode-boundary guard retained for a FUTURE strict consolidated-law caller, so that
    when such a lane is built it can guarantee it never consumes the legacy permit as
    authority.

    WHITELIST-TOTAL POLICY (P5-S0-01, P6-S0-01). This helper is a WHITELIST, not a
    blacklist. It traverses EXACT ``dict`` and EXACT ``list`` only; on an exact ``dict``
    it additionally requires EVERY KEY to be an EXACT ``str`` (``type(k) is str``) and
    rejects every other key type FAIL-CLOSED before traversing values (P6-S0-01 — decoded
    JSON has only str keys, so a tuple key or a hashable hostile ``Mapping`` key exposing
    the legacy schema is out of contract); it PASSES an EXACT-typed scalar leaf (``str`` /
    ``bytes`` / ``bytearray`` / ``int`` / ``float`` / ``bool`` / ``None`` — the closed
    decoded-JSON leaf set, see ``_WHITELISTED_SCALAR_LEAF_TYPES``); and it REJECTS every
    OTHER object FAIL-CLOSED — at BOTH the top level and every nesting depth. "Every
    other object" is exhaustive: a ``dict_values`` / ``dict_keys`` view, a generator /
    iterator, a generic ``Collection`` / ``Iterable``, a ``tuple`` / ``set`` /
    ``frozenset``, a ``Mapping`` subclass, a ``list`` subclass, a typed
    ``LegacyExecutionPermitV1`` instance, or any unrecognized type. Such an object
    is NOT a trustworthy decoded-JSON snapshot: its overridable iteration/access could
    hide the legacy shape inside an envelope, so it is refused rather than passed. With
    the exact-str KEY gate, the whitelist is genuinely TOTAL over the exact-type domain:
    exact-str keys + exact ``dict`` / ``list`` containers + the closed exact scalar-leaf
    set are the ONLY admitted shapes; every object other than these is rejected at EVERY
    nesting depth.

    Rationale for the exact-``dict``/``list`` traversal restriction: an arbitrary
    ``Mapping`` can expose the legacy schema through ``__getitem__`` / membership while
    OMITTING it from iteration (a ``HiddenLegacy`` mapping where ``dict(candidate) == {}``
    yet ``candidate["schema"]`` is the legacy schema), so ``dict(candidate)`` is NOT a
    trustworthy snapshot of a hostile mapping. On an EXACT ``dict`` the builtin ``.get`` /
    membership cannot be overridden, so exact-key access is sound.

    The recognized-legacy-shape check is itself FAIL-CLOSED: "not the exact legacy
    schema" is NEVER treated as proof of safety — an exact dict carrying a legacy
    capability field (``permit_status`` / ``authorizes_mutation``) is rejected even with
    no/other ``schema``. NESTED ENVELOPES are IN contract and RECURSIVELY handled THROUGH
    EVERY exact-``dict`` / exact-``list`` container: a ``{"payload": {"schema": legacy}}``
    wrapper and a ``{"payload": [{"schema": legacy}]}`` list-envelope wrapper are both
    rejected via the recursion (P2/P3-S0-04). An exact dict/list carrying neither the
    legacy schema nor any legacy capability field at any nesting depth — and an
    exact-typed scalar leaf — passes through untouched. Decode a non-whitelisted envelope
    (a ``dict_values`` view, a generator, a ``tuple`` / ``set`` / list-subclass, or any
    other container) into an exact ``dict`` / ``list`` (or a closed typed carrier) BEFORE
    this check.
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
    # P5-S0-01 WHITELIST TAIL (top level). The exact-``dict`` (Mapping arm) and
    # exact-``list`` arms above are the ONLY trusted top-level decoded-JSON containers;
    # everything reaching here is a non-Mapping, non-exact-``list`` object. PASS only an
    # EXACT-typed scalar leaf (which carries no nested legacy shape); REJECT every OTHER
    # object FAIL-CLOSED — a ``dict_values`` / ``dict_keys`` view, a generator /
    # iterator, a generic ``Collection`` / ``Iterable``, a ``tuple`` / ``set`` /
    # ``frozenset``, a ``list`` SUBCLASS, or any unrecognized type. Such an object's
    # overridable iteration/access may hide the legacy shape inside an envelope, so it is
    # not a trustworthy snapshot. Decode a top-level envelope into an exact
    # ``dict`` / ``list`` first.
    if _is_whitelisted_scalar_leaf(candidate):
        return
    raise LegacyExecutionPermitRejected(
        "a non-whitelisted top-level object "
        f"({type(candidate).__name__}) cannot be trusted at the strict execution-permit "
        "authority boundary: only an exact dict, an exact list, and an exact-typed "
        "scalar leaf (str/bytes/int/float/bool/None) are accepted. Every other object "
        "(a dict_values/dict_keys view, a generator/iterator, a generic Collection, a "
        "tuple/set/frozenset, a list-subclass, or an unrecognized type) is refused "
        "FAIL-CLOSED (its overridable iteration/access may hide the legacy shape inside "
        "an envelope); decode a top-level envelope into an exact dict / list first"
    )


def _reject_legacy_shape_recursively(snapshot: dict[object, object]) -> None:
    """Raise if an EXACT-dict snapshot carries the legacy permit shape (recursively).

    Reads the builtin (non-overridable) ``.get`` / membership of an exact ``dict``.
    Recurses into every nested decoded-JSON container value — exact ``dict`` AND exact
    ``list`` (the nested-envelope attack, including a list envelope); any other nested
    container (a non-exact-``dict`` Mapping, a non-exact-``list`` Sequence, or a set)
    is rejected fail-closed like the top level.

    P6-S0-01 KEY-TYPE GATE. An exact dict's KEYS are objects too: a non-``str`` key (a
    ``tuple`` key, or a hashable hostile ``Mapping`` key that itself exposes the legacy
    schema) is outside the decoded-JSON contract (``json.loads`` yields ONLY ``str``
    keys) and, left unchecked by a values-only traversal, could smuggle the legacy shape
    past this whitelist. So BEFORE reading the schema / capability fields or traversing
    any value, require EVERY key to be an EXACT ``str`` (``type(k) is str``) and REJECT
    every other key type FAIL-CLOSED — at the top level AND every nesting depth (this
    function is the recursion point for every exact-``dict`` container). A ``str``
    SUBCLASS key is likewise refused (exact-type keeps it fail-closed). This makes the
    whitelist genuinely TOTAL over the exact-type domain (exact-str keys + exact
    ``dict`` / ``list`` + closed exact scalar-leaf set).
    """
    for key in snapshot:
        if type(key) is not str:
            raise LegacyExecutionPermitRejected(
                "a non-str dict key "
                f"({type(key).__name__}) cannot be trusted at the strict "
                "execution-permit authority boundary: decoded JSON yields only exact-str "
                "keys, so a tuple key, a hashable hostile Mapping key, or any other "
                "non-str key is out of contract and could hide the legacy shape; every "
                "key must be an EXACT str (a str subclass is refused fail-closed)"
            )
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
    """Recurse into a nested decoded value under the WHITELIST policy (P5-S0-01).

    Exact ``dict`` and exact ``list`` are traversed (a legacy shape hidden under ANY key
    or list index at ANY depth — including THROUGH a list envelope — is rejected). An
    EXACT-typed scalar leaf (``str`` / ``bytes`` / ``bytearray`` / ``int`` / ``float`` /
    ``bool`` / ``None``) carries no nested shape and passes through untouched. Every
    OTHER nested object is rejected FAIL-CLOSED: a ``dict_values`` / ``dict_keys`` view,
    a generator / iterator, a generic ``Collection`` / ``Iterable``, a non-exact
    ``Mapping``, a ``tuple`` / ``set`` / list-subclass ``Sequence``, or any unrecognized
    type — it may hide the legacy shape behind overridable iteration/access and is not a
    trustworthy decoded-JSON snapshot.

    A :class:`LegacyExecutionPermitV1` instance (or subclass) appearing as a nested value
    is rejected FIRST by identity for a precise message (it is also non-whitelisted, so
    the tail would reject it regardless — defense-in-depth). Decoded JSON never yields a
    typed permit instance; this is out-of-decoded-JSON-contract defense-in-depth.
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
    # P5-S0-01 WHITELIST TAIL (nested). Exact dict / exact list are traversed above; a
    # typed permit is rejected by identity above. PASS only an EXACT-typed scalar leaf;
    # REJECT every OTHER nested object FAIL-CLOSED (a dict_values/dict_keys view, a
    # generator/iterator, a generic Collection, a non-exact Mapping, a tuple/set/
    # list-subclass, or any unrecognized type).
    if _is_whitelisted_scalar_leaf(value):
        return
    raise LegacyExecutionPermitRejected(
        "a non-whitelisted nested object "
        f"({type(value).__name__}) cannot be trusted at the strict execution-permit "
        "authority boundary: only an exact dict, an exact list, and an exact-typed "
        "scalar leaf (str/bytes/int/float/bool/None) are accepted. Every other nested "
        "object (a dict_values/dict_keys view, a generator/iterator, a generic "
        "Collection, a non-exact Mapping, a tuple/set/list-subclass, or an unrecognized "
        "type) is refused FAIL-CLOSED (it may hide the legacy shape inside an envelope); "
        "decode nested envelopes into exact dicts/lists first"
    )
