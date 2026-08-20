"""Private RC0 residual-certification verifier.

This module deliberately authorizes only one monotone conclusion:
an exact, policy-anchored residual universe with at least one independently
derived blocker is ``VERIFIED_BLOCKED``.  A universe with no blocker is not a
clean certificate; candidate/selection completeness is a separate, unfinished
proof obligation.

RC0 is intentionally private and replaceable.  It consumes canonical proof
rows and committed manifest roots, never the live engine registry, raw finding
text, or producer-carried ``blocking``/``profile_effect`` fields. The
checker-local trust anchor fixes both the policy bindings and residual-fact
population, so a coherently rerooted pack cannot delete a blocker.

Bank trigger: the real pack loader/checker seam derives a blocker unchanged
under hostile legacy-field rewrites and rejects every incomplete universe.
Stop trigger: any clean/qualified result, public schema, live-policy lookup,
raw-text inference, or further scaffold needed chiefly to validate RC0.
Deletion trigger: ratified heterogeneous residual/disposition carriers replace
these private rows; only independent regression fixtures remain.
"""

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import RootError, leaf_hash, map_root, set_root

SCHEMA_RESIDUAL_FACT_RC0 = "lawvm.residual_fact.rc0"
SCHEMA_RESIDUAL_DISPOSITION_RC0 = "lawvm.residual_disposition.rc0"
SCHEMA_RESIDUAL_HEAD_MAP_RC0 = "lawvm.residual_head_map.rc0"
SCHEMA_RESIDUAL_UNIVERSE_RC0 = "lawvm.residual_universe.rc0"
SCHEMA_DIAGNOSTIC_REGISTRY_RC0 = "lawvm.diagnostic_registry.rc0"
SCHEMA_DISPOSITION_MATRIX_RC0 = "lawvm.disposition_matrix.rc0"
SCHEMA_POLICY_BINDINGS_RC0 = "lawvm.policy_bindings.rc0"

RC0_SCHEMAS = frozenset(
    {
        SCHEMA_RESIDUAL_FACT_RC0,
        SCHEMA_RESIDUAL_DISPOSITION_RC0,
        SCHEMA_RESIDUAL_HEAD_MAP_RC0,
        SCHEMA_RESIDUAL_UNIVERSE_RC0,
        SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
        SCHEMA_DISPOSITION_MATRIX_RC0,
        SCHEMA_POLICY_BINDINGS_RC0,
    }
)

_FACT_DOMAIN = "residual_fact_rc0"
_DISPOSITION_DOMAIN = "residual_disposition_rc0"
_REGISTRY_DOMAIN = "diagnostic_registry_rc0"
_MATRIX_DOMAIN = "disposition_matrix_rc0"
_BINDINGS_DOMAIN = "policy_bindings_rc0"
_EVALUATION_HEAD_DOMAIN = "residual_evaluation_head_rc0"

_ROOT_FACT = "residual_fact_root_rc0"
_ROOT_DISPOSITION = "residual_disposition_root_rc0"
_ROOT_HEAD_MAP = "residual_current_head_map_root_rc0"
_ROOT_EVALUATION_HEAD = "residual_evaluation_head_root_rc0"
_ROOT_REGISTRY = "diagnostic_registry_root_rc0"
_ROOT_MATRIX = "disposition_matrix_root_rc0"
_ROOT_BINDINGS = "policy_bindings_root_rc0"
class ResidualEffectRC0(enum.Enum):
    PERMITS = "permits"
    QUALIFIES = "qualifies"
    BLOCKS = "blocks"

class ResidualVerificationStatusRC0(enum.Enum):
    VERIFIED_BLOCKED = "VERIFIED_BLOCKED"
    VERIFIED_NO_BLOCKER = "VERIFIED_NO_BLOCKER"
    NOT_COMPUTED = "NOT_COMPUTED"


class ResidualVerificationCodeRC0(enum.Enum):
    INPUT_MISSING = "INPUT_MISSING"
    MALFORMED_ROW = "MALFORMED_ROW"
    DUPLICATE_ID = "DUPLICATE_ID"
    ROOT_MISMATCH = "ROOT_MISMATCH"
    TRUST_ANCHOR_MISMATCH = "TRUST_ANCHOR_MISMATCH"
    FACT_DISPOSITION_MISMATCH = "FACT_DISPOSITION_MISMATCH"
    SUPERSESSION_INVALID = "SUPERSESSION_INVALID"
    CURRENT_HEAD_INVALID = "CURRENT_HEAD_INVALID"
    STALE_EVALUATION_HEAD = "STALE_EVALUATION_HEAD"
    CACHED_EFFECT_MISMATCH = "CACHED_EFFECT_MISMATCH"
    POLICY_INCOMPLETE = "POLICY_INCOMPLETE"
    FACT_ORIGIN_UNRESOLVED = "FACT_ORIGIN_UNRESOLVED"
    RESOLUTION_PROOF_UNVERIFIED = "RESOLUTION_PROOF_UNVERIFIED"


@dataclass(frozen=True, slots=True, match_args=False)
class ResidualVerificationIssueRC0:
    code: ResidualVerificationCodeRC0
    subject: str
    detail: str


@dataclass(frozen=True, slots=True, match_args=False)
class CertificationTrustAnchorRC0:
    """Checker-local policy and fact-universe choice; never pack-authored."""

    expected_policy_bindings_root: str
    expected_residual_fact_root: str


@dataclass(frozen=True, slots=True, match_args=False)
class ResidualFactRC0:
    code: str
    subject_id: str
    detail_hash: str
    origin_ref: str
    residual_id: str

    def identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_RESIDUAL_FACT_RC0,
            "code": self.code,
            "subject_id": self.subject_id,
            "detail_hash": self.detail_hash,
            "origin_ref": self.origin_ref,
        }

    @property
    def computed_residual_id(self) -> str:
        return leaf_hash(_FACT_DOMAIN, self.identity_body())


@dataclass(frozen=True, slots=True, match_args=False)
class ResidualDispositionRC0:
    residual_id: str
    policy_bindings_root: str
    evaluation_head: str
    cached_effect: ResidualEffectRC0
    state: str
    resolving_proof_ids: tuple[str, ...]
    supersedes_id: str | None
    disposition_id: str

    def identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_RESIDUAL_DISPOSITION_RC0,
            "residual_id": self.residual_id,
            "policy_bindings_root": self.policy_bindings_root,
            "evaluation_head": self.evaluation_head,
            "cached_effect": self.cached_effect.value,
            "state": self.state,
            "resolving_proof_ids": list(self.resolving_proof_ids),
            "supersedes_id": self.supersedes_id,
        }

    @property
    def computed_disposition_id(self) -> str:
        return leaf_hash(_DISPOSITION_DOMAIN, self.identity_body())


@dataclass(frozen=True, slots=True, match_args=False)
class ResidualDispositionUniverseRC0:
    fact_root: str
    disposition_root: str
    current_head_map_root: str
    evaluation_head_root: str


@dataclass(frozen=True, slots=True, match_args=False)
class PolicyBindingsRC0:
    diagnostic_registry_root: str
    profile_manifest_root: str | None
    disposition_matrix_root: str
    source_policy_root: str | None
    selection_profile_root: str | None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_POLICY_BINDINGS_RC0,
            "diagnostic_registry_root": self.diagnostic_registry_root,
            "profile_manifest_root": self.profile_manifest_root,
            "disposition_matrix_root": self.disposition_matrix_root,
            "source_policy_root": self.source_policy_root,
            "selection_profile_root": self.selection_profile_root,
        }

    @property
    def policy_bindings_root(self) -> str:
        return leaf_hash(_BINDINGS_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class ResidualVerificationResultRC0:
    verification_status: ResidualVerificationStatusRC0
    issues: tuple[ResidualVerificationIssueRC0, ...]
    derived_effects: tuple[tuple[str, ResidualEffectRC0], ...] = ()


@dataclass(frozen=True, slots=True, match_args=False)
class _DecodedInputs:
    facts: tuple[ResidualFactRC0, ...]
    dispositions: tuple[ResidualDispositionRC0, ...]
    current_heads: Mapping[str, str]
    universe: ResidualDispositionUniverseRC0
    registry_codes: frozenset[str]
    matrix: Mapping[str, ResidualEffectRC0]
    bindings: PolicyBindingsRC0
    registry_root: str
    matrix_root: str


class _DecodeFailure(ValueError):
    def __init__(self, subject: str, detail: str):
        super().__init__(detail)
        self.subject = subject
        self.detail = detail


def verify_residual_dispositions(
    *,
    proof_rows: Sequence[Mapping[str, JsonValue]],
    manifest_roots: Mapping[str, str],
    trust_anchor: CertificationTrustAnchorRC0 | None,
    available_origin_refs: frozenset[str],
) -> ResidualVerificationResultRC0:
    """Verify RC0 proof rows; never emits a clean/qualified certification."""

    if trust_anchor is None:
        return _not_computed(
            ResidualVerificationCodeRC0.INPUT_MISSING,
            _ROOT_BINDINGS,
            "checker-local certification trust anchor is absent",
        )
    try:
        decoded = _decode_rows(proof_rows)
    except _DecodeFailure as exc:
        return _not_computed(
            ResidualVerificationCodeRC0.MALFORMED_ROW, exc.subject, exc.detail
        )

    issues: list[ResidualVerificationIssueRC0] = []
    bindings_root = decoded.bindings.policy_bindings_root
    if bindings_root != trust_anchor.expected_policy_bindings_root:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.TRUST_ANCHOR_MISMATCH,
                _ROOT_BINDINGS,
                "pack policy bindings do not match the checker-local trust anchor",
            )
        )

    expected_policy_roots: dict[str, str | None] = {
        _ROOT_REGISTRY: decoded.bindings.diagnostic_registry_root,
        "profile_manifest_root_rc0": decoded.bindings.profile_manifest_root,
        _ROOT_MATRIX: decoded.bindings.disposition_matrix_root,
        "source_policy_root_rc0": decoded.bindings.source_policy_root,
        "selection_profile_root_rc0": decoded.bindings.selection_profile_root,
        _ROOT_BINDINGS: bindings_root,
    }
    for name, expected in expected_policy_roots.items():
        actual = manifest_roots.get(name)
        if expected is None:
            if actual is not None:
                issues.append(
                    _issue(
                        ResidualVerificationCodeRC0.ROOT_MISMATCH,
                        name,
                        "manifest supplies a policy root the trusted bindings mark absent",
                    )
                )
        elif actual is None:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.INPUT_MISSING,
                    name,
                    f"manifest omits required RC0 policy root {name}",
                )
            )
        elif actual != expected:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.ROOT_MISMATCH,
                    name,
                    f"manifest root {actual!r} does not equal bound root {expected!r}",
                )
            )
    if decoded.registry_root != decoded.bindings.diagnostic_registry_root:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.ROOT_MISMATCH,
                _ROOT_REGISTRY,
                "diagnostic registry bytes do not match policy bindings",
            )
        )
    if decoded.matrix_root != decoded.bindings.disposition_matrix_root:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.ROOT_MISMATCH,
                _ROOT_MATRIX,
                "disposition matrix bytes do not match policy bindings",
            )
        )
    fact_ids = [fact.residual_id for fact in decoded.facts]
    disposition_ids = [item.disposition_id for item in decoded.dispositions]
    _duplicate_issues(fact_ids, "residual_id", issues)
    _duplicate_issues(disposition_ids, "disposition_id", issues)
    for fact in decoded.facts:
        if fact.residual_id != fact.computed_residual_id:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.MALFORMED_ROW,
                    fact.residual_id,
                    "residual_id does not match the fact's canonical identity",
                )
            )
        if fact.origin_ref not in available_origin_refs:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.FACT_ORIGIN_UNRESOLVED,
                    fact.origin_ref,
                    "residual fact origin_ref does not resolve to a committed source object",
                )
            )
    for item in decoded.dispositions:
        if item.disposition_id != item.computed_disposition_id:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.MALFORMED_ROW,
                    item.disposition_id,
                    "disposition_id does not match the canonical disposition body",
                )
            )

    try:
        recomputed_roots = {
            _ROOT_FACT: set_root(_ROOT_FACT, sorted(set(fact_ids))),
            _ROOT_DISPOSITION: set_root(
                _ROOT_DISPOSITION, sorted(set(disposition_ids))
            ),
            _ROOT_HEAD_MAP: map_root(_ROOT_HEAD_MAP, decoded.current_heads),
            _ROOT_EVALUATION_HEAD: set_root(
                _EVALUATION_HEAD_DOMAIN,
                sorted({item.evaluation_head for item in decoded.dispositions}),
            ),
        }
    except RootError as exc:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.MALFORMED_ROW,
                "residual_roots",
                f"residual identity population cannot be rooted: {exc}",
            )
        )
        return ResidualVerificationResultRC0(
            verification_status=ResidualVerificationStatusRC0.NOT_COMPUTED,
            issues=tuple(issues),
        )
    if recomputed_roots[_ROOT_FACT] != trust_anchor.expected_residual_fact_root:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.TRUST_ANCHOR_MISMATCH,
                _ROOT_FACT,
                "decoded residual-fact population does not match the "
                "checker-local fact-universe trust anchor",
            )
        )
    universe_roots = {
        _ROOT_FACT: decoded.universe.fact_root,
        _ROOT_DISPOSITION: decoded.universe.disposition_root,
        _ROOT_HEAD_MAP: decoded.universe.current_head_map_root,
        _ROOT_EVALUATION_HEAD: decoded.universe.evaluation_head_root,
    }
    for name, recomputed in recomputed_roots.items():
        declared = universe_roots[name]
        manifest_value = manifest_roots.get(name)
        if declared != recomputed or manifest_value != recomputed:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.ROOT_MISMATCH,
                    name,
                    "decoded population, universe declaration, and manifest root disagree",
                )
            )

    fact_set = set(fact_ids)
    disposition_by_id = {item.disposition_id: item for item in decoded.dispositions}
    by_fact: dict[str, list[ResidualDispositionRC0]] = {}
    for item in decoded.dispositions:
        by_fact.setdefault(item.residual_id, []).append(item)
        if item.residual_id not in fact_set:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.FACT_DISPOSITION_MISMATCH,
                    item.disposition_id,
                    f"disposition cites absent residual {item.residual_id}",
                )
            )
        if item.policy_bindings_root != bindings_root:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.STALE_EVALUATION_HEAD,
                    item.disposition_id,
                    "disposition was evaluated under a different policy binding",
                )
            )
        if item.evaluation_head != bindings_root:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.STALE_EVALUATION_HEAD,
                    item.disposition_id,
                    "evaluation_head is not the trusted policy-bindings root",
                )
            )
        if item.state != "open" or item.resolving_proof_ids:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.RESOLUTION_PROOF_UNVERIFIED,
                    item.disposition_id,
                    "RC0 cannot accept resolved dispositions without an independent proof",
                )
            )
        if item.supersedes_id is not None:
            prior = disposition_by_id.get(item.supersedes_id)
            if prior is None or prior.residual_id != item.residual_id:
                issues.append(
                    _issue(
                        ResidualVerificationCodeRC0.SUPERSESSION_INVALID,
                        item.disposition_id,
                        "supersedes_id is absent or belongs to another residual",
                    )
                )
    for residual_id in fact_set:
        if residual_id not in by_fact:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.FACT_DISPOSITION_MISMATCH,
                    residual_id,
                    "residual fact has no disposition",
                )
            )

    superseded = {
        item.supersedes_id
        for item in decoded.dispositions
        if item.supersedes_id is not None
    }
    derived_heads: dict[str, str] = {}
    for residual_id, items in by_fact.items():
        heads = [item.disposition_id for item in items if item.disposition_id not in superseded]
        if len(heads) != 1:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.CURRENT_HEAD_INVALID,
                    residual_id,
                    f"expected one derived current disposition head, observed {len(heads)}",
                )
            )
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.SUPERSESSION_INVALID,
                    residual_id,
                    "disposition population does not expose one acyclic chain head",
                )
            )
        else:
            head = heads[0]
            local = {item.disposition_id: item for item in items}
            reached: set[str] = set()
            cursor: str | None = head
            while cursor is not None and cursor not in reached:
                reached.add(cursor)
                current = local.get(cursor)
                cursor = current.supersedes_id if current is not None else None
            if cursor is not None or len(reached) != len(items):
                issues.append(
                    _issue(
                        ResidualVerificationCodeRC0.SUPERSESSION_INVALID,
                        residual_id,
                        "dispositions do not form one complete acyclic chain "
                        "reachable from the derived current head",
                    )
                )
            else:
                derived_heads[residual_id] = head
    if dict(decoded.current_heads) != derived_heads:
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.CURRENT_HEAD_INVALID,
                _ROOT_HEAD_MAP,
                "committed current-head map differs from the derived supersession heads",
            )
        )

    derived_effects: list[tuple[str, ResidualEffectRC0]] = []
    fact_by_id = {fact.residual_id: fact for fact in decoded.facts}
    for residual_id, disposition_id in derived_heads.items():
        fact = fact_by_id.get(residual_id)
        disposition = disposition_by_id[disposition_id]
        if fact is None:
            continue
        if fact.code not in decoded.registry_codes:
            effect = ResidualEffectRC0.BLOCKS
        else:
            effect = decoded.matrix.get(fact.code)
            if effect is None:
                issues.append(
                    _issue(
                        ResidualVerificationCodeRC0.POLICY_INCOMPLETE,
                        fact.code,
                        "registered code has no disposition-matrix entry",
                    )
                )
                continue
        if disposition.cached_effect is not effect:
            issues.append(
                _issue(
                    ResidualVerificationCodeRC0.CACHED_EFFECT_MISMATCH,
                    disposition.disposition_id,
                    "cached effect differs from the trusted matrix-derived effect",
                )
            )
        derived_effects.append((residual_id, effect))

    if issues:
        return ResidualVerificationResultRC0(
            verification_status=ResidualVerificationStatusRC0.NOT_COMPUTED,
            issues=tuple(issues),
            derived_effects=tuple(sorted(derived_effects)),
        )
    verification_status = (
        ResidualVerificationStatusRC0.VERIFIED_BLOCKED
        if any(effect is ResidualEffectRC0.BLOCKS for _, effect in derived_effects)
        else ResidualVerificationStatusRC0.VERIFIED_NO_BLOCKER
    )
    return ResidualVerificationResultRC0(
        verification_status=verification_status,
        issues=(),
        derived_effects=tuple(sorted(derived_effects)),
    )


def _decode_rows(rows: Sequence[Mapping[str, JsonValue]]) -> _DecodedInputs:
    bodies: dict[str, list[Mapping[str, JsonValue]]] = {
        schema: [] for schema in RC0_SCHEMAS
    }
    for row in rows:
        raw_body = row.get("object")
        if not isinstance(raw_body, Mapping):
            continue
        body = cast("Mapping[str, JsonValue]", raw_body)
        schema = body.get("schema")
        if isinstance(schema, str) and schema in bodies:
            bodies[schema].append(body)

    facts = tuple(_decode_fact(body) for body in bodies[SCHEMA_RESIDUAL_FACT_RC0])
    dispositions = tuple(
        _decode_disposition(body)
        for body in bodies[SCHEMA_RESIDUAL_DISPOSITION_RC0]
    )
    head_body = _singleton(bodies, SCHEMA_RESIDUAL_HEAD_MAP_RC0)
    universe_body = _singleton(bodies, SCHEMA_RESIDUAL_UNIVERSE_RC0)
    registry_body = _singleton(bodies, SCHEMA_DIAGNOSTIC_REGISTRY_RC0)
    matrix_body = _singleton(bodies, SCHEMA_DISPOSITION_MATRIX_RC0)
    bindings_body = _singleton(bodies, SCHEMA_POLICY_BINDINGS_RC0)
    _exact_keys(head_body, {"schema", "current_heads"})
    _exact_keys(
        universe_body,
        {
            "schema",
            "fact_root",
            "disposition_root",
            "current_head_map_root",
            "evaluation_head_root",
        },
    )
    _exact_keys(registry_body, {"schema", "codes"})
    _exact_keys(matrix_body, {"schema", "effects"})
    _exact_keys(
        bindings_body,
        {
            "schema",
            "diagnostic_registry_root",
            "profile_manifest_root",
            "disposition_matrix_root",
            "source_policy_root",
            "selection_profile_root",
        },
    )

    current_heads = _string_map(head_body, "current_heads")
    universe = ResidualDispositionUniverseRC0(
        fact_root=_string(universe_body, "fact_root"),
        disposition_root=_string(universe_body, "disposition_root"),
        current_head_map_root=_string(universe_body, "current_head_map_root"),
        evaluation_head_root=_string(universe_body, "evaluation_head_root"),
    )
    codes_value = registry_body.get("codes")
    if (
        not isinstance(codes_value, Sequence)
        or isinstance(codes_value, (str, bytes))
        or not all(isinstance(code, str) for code in codes_value)
    ):
        raise _DecodeFailure(SCHEMA_DIAGNOSTIC_REGISTRY_RC0, "codes must be strings")
    codes = cast("tuple[str, ...]", tuple(codes_value))
    if len(codes) != len(set(codes)):
        raise _DecodeFailure(SCHEMA_DIAGNOSTIC_REGISTRY_RC0, "duplicate registry code")
    matrix_raw = _string_map(matrix_body, "effects")
    try:
        matrix = {code: ResidualEffectRC0(effect) for code, effect in matrix_raw.items()}
    except ValueError as exc:
        raise _DecodeFailure(
            SCHEMA_DISPOSITION_MATRIX_RC0, f"unknown disposition effect: {exc}"
        ) from exc
    bindings = PolicyBindingsRC0(
        diagnostic_registry_root=_string(bindings_body, "diagnostic_registry_root"),
        profile_manifest_root=_string_or_none(bindings_body, "profile_manifest_root"),
        disposition_matrix_root=_string(bindings_body, "disposition_matrix_root"),
        source_policy_root=_string_or_none(bindings_body, "source_policy_root"),
        selection_profile_root=_string_or_none(
            bindings_body, "selection_profile_root"
        ),
    )
    return _DecodedInputs(
        facts=facts,
        dispositions=dispositions,
        current_heads=current_heads,
        universe=universe,
        registry_codes=frozenset(codes),
        matrix=matrix,
        bindings=bindings,
        registry_root=leaf_hash(_REGISTRY_DOMAIN, dict(registry_body)),
        matrix_root=leaf_hash(_MATRIX_DOMAIN, dict(matrix_body)),
    )


def _decode_fact(body: Mapping[str, JsonValue]) -> ResidualFactRC0:
    _exact_keys(
        body,
        {
            "schema",
            "code",
            "subject_id",
            "detail_hash",
            "origin_ref",
            "residual_id",
        },
    )
    return ResidualFactRC0(
        code=_string(body, "code"),
        subject_id=_string(body, "subject_id"),
        detail_hash=_string(body, "detail_hash"),
        origin_ref=_string(body, "origin_ref"),
        residual_id=_string(body, "residual_id"),
    )


def _decode_disposition(body: Mapping[str, JsonValue]) -> ResidualDispositionRC0:
    _exact_keys(
        body,
        {
            "schema",
            "residual_id",
            "policy_bindings_root",
            "evaluation_head",
            "cached_effect",
            "state",
            "resolving_proof_ids",
            "supersedes_id",
            "disposition_id",
        },
    )
    effect = _string(body, "cached_effect")
    proofs = body.get("resolving_proof_ids")
    if (
        not isinstance(proofs, Sequence)
        or isinstance(proofs, (str, bytes))
        or not all(isinstance(item, str) for item in proofs)
    ):
        raise _DecodeFailure(
            SCHEMA_RESIDUAL_DISPOSITION_RC0,
            "resolving_proof_ids must be a string array",
        )
    supersedes = body.get("supersedes_id")
    if supersedes is not None and not isinstance(supersedes, str):
        raise _DecodeFailure(
            SCHEMA_RESIDUAL_DISPOSITION_RC0, "supersedes_id must be string or null"
        )
    try:
        cached_effect = ResidualEffectRC0(effect)
    except ValueError as exc:
        raise _DecodeFailure(
            SCHEMA_RESIDUAL_DISPOSITION_RC0,
            f"unknown cached_effect {effect!r}",
        ) from exc
    return ResidualDispositionRC0(
        residual_id=_string(body, "residual_id"),
        policy_bindings_root=_string(body, "policy_bindings_root"),
        evaluation_head=_string(body, "evaluation_head"),
        cached_effect=cached_effect,
        state=_string(body, "state"),
        resolving_proof_ids=cast("tuple[str, ...]", tuple(proofs)),
        supersedes_id=supersedes,
        disposition_id=_string(body, "disposition_id"),
    )


def _singleton(
    bodies: Mapping[str, list[Mapping[str, JsonValue]]], schema: str
) -> Mapping[str, JsonValue]:
    found = bodies[schema]
    if len(found) != 1:
        raise _DecodeFailure(schema, f"expected exactly one {schema} row, got {len(found)}")
    return found[0]


def _string(body: Mapping[str, JsonValue], key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value:
        raise _DecodeFailure(str(body.get("schema", "<row>")), f"{key} must be non-empty string")
    return value


def _string_or_none(body: Mapping[str, JsonValue], key: str) -> str | None:
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise _DecodeFailure(
            str(body.get("schema", "<row>")),
            f"{key} must be non-empty string or null",
        )
    return value


def _string_map(body: Mapping[str, JsonValue], key: str) -> dict[str, str]:
    value = body.get(key)
    if not isinstance(value, Mapping):
        raise _DecodeFailure(str(body.get("schema", "<row>")), f"{key} must be an object")
    out: dict[str, str] = {}
    for raw_key, raw_value in value.items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            raise _DecodeFailure(
                str(body.get("schema", "<row>")), f"{key} must map strings to strings"
            )
        out[raw_key] = raw_value
    return out


def _exact_keys(body: Mapping[str, JsonValue], expected: set[str]) -> None:
    actual = set(body)
    if actual != expected:
        raise _DecodeFailure(
            str(body.get("schema", "<row>")),
            f"row keys differ: expected {sorted(expected)!r}, observed {sorted(actual)!r}",
        )


def _duplicate_issues(
    values: Sequence[str],
    subject: str,
    issues: list[ResidualVerificationIssueRC0],
) -> None:
    if len(values) != len(set(values)):
        issues.append(
            _issue(
                ResidualVerificationCodeRC0.DUPLICATE_ID,
                subject,
                f"{subject} population contains duplicate identities",
            )
        )


def _not_computed(
    code: ResidualVerificationCodeRC0, subject: str, detail: str
) -> ResidualVerificationResultRC0:
    return ResidualVerificationResultRC0(
        verification_status=ResidualVerificationStatusRC0.NOT_COMPUTED,
        issues=(_issue(code, subject, detail),),
    )


def _issue(
    code: ResidualVerificationCodeRC0, subject: str, detail: str
) -> ResidualVerificationIssueRC0:
    return ResidualVerificationIssueRC0(code=code, subject=subject, detail=detail)
