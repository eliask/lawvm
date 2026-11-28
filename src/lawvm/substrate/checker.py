"""The offline pack integrity/selection checker + certification boundary.

This is the whole point of the distribution layer (design §0 "attest", §12;
``CHECKER_CONTRACT_V0.md``): a small, **offline, deterministic**, read-only
verifier that takes an in-memory pack (wrapped JSONL rows + a
:class:`~lawvm.substrate.manifest.PackManifest`) and emits ONE verdict from a
closed enum plus a list of typed violations — recomputing **L0** (inclusion /
integrity) and **L1** (finite-interval selection algebra) WITHOUT ever running
the source-language replay kernel (that is L2, explicitly out of v0).

It is part of the product: a party who does not trust the host (or LawVM, or
Python) re-derives every committed hash from the bytes alone and gets the same
answer. Certification is computed only when the pack carries the separately
committed registry, policy, fact, disposition, and universe proofs required to
derive it. Legacy packs that carry only author assertions remain integrity- and
selection-checked but return ``CERTIFICATION_NOT_COMPUTED``.
The checker therefore:

* **reuses the P0 verification kernel verbatim** — ``semantic_hash`` /
  ``canonical_json_bytes`` (``substrate.canonical_json``), ``set_root`` /
  ``seq_root`` / ``map_root`` / ``leaf_hash`` (``substrate.roots``),
  ``PackManifest`` (``substrate.manifest``) — and never re-implements hashing;
* is **jurisdiction-neutral** — it reads ``schema`` / ``root_fn`` from the
  self-describing manifest and never branches on ``fi:`` / ``uk:``;
* is **fail-loud + typed** — every non-``VALID`` verdict carries the offending
  object hash / root name / selection_key in a self-evidencing
  :class:`TypedViolation` (memory ``feedback_diagnostics_self_evidencing``);
* is **omission-honest** — the load-bearing L0 check is not "are the present
  rows right" but "are any rows that SHOULD exist missing" (``MapRoot`` keys);
* is **availability-honest** — missing / digest-only source bytes yield
  ``UNCHECKABLE_MISSING_SOURCE``, **never** ``INVALID`` (design §3.4, §12).

Three orthogonal axes remain distinct (contract §1): integrity (did the
bytes/roots/structure verify) × certification (is the legal assertion clean /
qualified / blocked) × totality (is the declared work universe fully
accounted). A pack can be byte-perfect and certification-clean while totality
is incomplete. The wire format carries all three axes; ``top_line_verdict`` is
derived by the strict precedence in §1.1.
"""

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    semantic_hash,
)
from lawvm.substrate.certification_rc import (
    SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
    SCHEMA_DISPOSITION_MATRIX_RC0,
    SCHEMA_POLICY_BINDINGS_RC0,
    SCHEMA_RESIDUAL_DISPOSITION_RC0,
    SCHEMA_RESIDUAL_FACT_RC0,
    SCHEMA_RESIDUAL_HEAD_MAP_RC0,
    CertificationTrustAnchorRC0,
    PolicyBindingsRC0,
    ResidualVerificationCodeRC0,
    ResidualVerificationStatusRC0,
    verify_residual_dispositions,
)
from lawvm.substrate.manifest import PackManifest
from lawvm.substrate.relation_edge import (
    SCHEMA_RELATION_EDGE,
    edge_authority_violation,
    recompute_edge_id,
)
from lawvm.substrate.roots import (
    RootError,
    leaf_hash,
    map_root,
    seq_root,
    set_root,
)
from lawvm.substrate.selection import (
    PROFILE_GOVERNING_TEXT,
    SELECTION_CELL_EXACT_FACT_RC0_RULE_ID,
    ScopePredicate,
    SelectionCellCoordinateRC0,
    applicability_fact_id_from_canonical_dict,
    build_selection_index_roots,
    build_state_selection_roots,
    v0_profiles,
)
from lawvm.substrate.selection_certification_rc import (
    SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
    SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
    SelectionCandidateUniverseMemberRC0,
    SelectionCompletenessTrustAnchorRC0,
    SelectionUniverseVerificationCodeRC0,
    SelectionUniverseVerificationIssueRC0,
    SelectionUniverseVerificationResultRC0,
    SelectionUniverseVerificationStatusRC0,
    build_selection_candidate_universe_root_rc0,
)
from lawvm.substrate.signature_attestation import (
    SCHEMA_SIGNATURE_ATTESTATION,
    SignatureAttestationError,
    signature_attestation_from_canonical_dict,
    signature_attestation_root,
)
from lawvm.substrate.totality import (
    TotalityResult,
    TotalityVerdict,
    _compute_totality_observation,
)

# --------------------------------------------------------------------------- #
# Verdict enums (contract §1) — three orthogonal axes + a derived top line.
# --------------------------------------------------------------------------- #

class IntegrityVerdict(enum.Enum):
    """Integrity axis (``PROTOTYPE_PLAN_V0.md §4``): did the bytes verify.

    ``VALID`` / ``VALID_WITH_UNSUPPORTED_LAYERS`` are the two clean states; the
    ``INVALID_*`` family means the pack's own bytes are inconsistent;
    ``UNSUPPORTED_SCHEMA`` means a required object declared a schema the checker
    lacks; ``UNCHECKABLE_MISSING_SOURCE`` means an *audit* was requested but the
    source manifestation bytes are digest-only / lost (never ``INVALID``).
    """

    VALID = "INTEGRITY_VALID"
    VALID_WITH_UNSUPPORTED_LAYERS = "INTEGRITY_VALID_WITH_UNSUPPORTED_LAYERS"
    INVALID_HASH = "INVALID_HASH"
    INVALID_ROOT = "INVALID_ROOT"
    INVALID_MISSING_OBJECT = "INVALID_MISSING_OBJECT"
    INVALID_SELECTION_UNIVERSE = "INVALID_SELECTION_UNIVERSE"
    INVALID_SELECTION_OVERLAP = "INVALID_SELECTION_OVERLAP"
    INVALID_EDGE_AUTHORITY = "INVALID_EDGE_AUTHORITY"
    INVALID_ATTESTATION_WIRE = "INVALID_ATTESTATION_WIRE"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    UNCHECKABLE_MISSING_SOURCE = "UNCHECKABLE_MISSING_SOURCE"


class CertificationVerdict(enum.Enum):
    """Certification axis (design §12): the legal quality of a clean pass.

    ``NOT_COMPUTED`` is emitted when integrity already failed hard (the cert
    status would be meaningless over inconsistent bytes), or when the pack
    lacks the committed proof inputs needed to derive certification.
    """

    VALID_CLEAN = "VALID_CLEAN"
    VALID_QUALIFIED = "VALID_QUALIFIED"
    VALID_BLOCKED = "VALID_BLOCKED"
    UNCHECKABLE_MISSING_ARTIFACTS = "UNCHECKABLE_MISSING_ARTIFACTS"
    UNCHECKABLE_DIGEST_ONLY = "UNCHECKABLE_DIGEST_ONLY"
    NOT_COMPUTED = "NOT_COMPUTED"


class TopLineVerdict(enum.Enum):
    """The single dominant verdict a one-cell UI shows (contract §1.1).

    Derived from the (integrity, certification, totality) triple by strict precedence.
    ``CERTIFICATION_NOT_COMPUTED`` is a first-class honest result, never an
    alias for clean.  The totality-specific states likewise prevent a clean
    public claim without rewriting either independent axis.
    """

    INVALID_HASH = "INVALID_HASH"
    INVALID_ROOT = "INVALID_ROOT"
    INVALID_MISSING_OBJECT = "INVALID_MISSING_OBJECT"
    INVALID_SELECTION_UNIVERSE = "INVALID_SELECTION_UNIVERSE"
    INVALID_SELECTION_OVERLAP = "INVALID_SELECTION_OVERLAP"
    INVALID_EDGE_AUTHORITY = "INVALID_EDGE_AUTHORITY"
    INVALID_ATTESTATION_WIRE = "INVALID_ATTESTATION_WIRE"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    UNCHECKABLE_MISSING_SOURCE = "UNCHECKABLE_MISSING_SOURCE"
    VALID_BLOCKED = "VALID_BLOCKED"
    VALID_QUALIFIED = "VALID_QUALIFIED"
    VALID_WITH_UNSUPPORTED_LAYERS = "VALID_WITH_UNSUPPORTED_LAYERS"
    CERTIFICATION_NOT_COMPUTED = "CERTIFICATION_NOT_COMPUTED"
    TOTALITY_INCOMPLETE = "TOTALITY_INCOMPLETE"
    TOTALITY_NOT_COMPUTED = "TOTALITY_NOT_COMPUTED"
    VALID_CLEAN = "VALID_CLEAN"


class CheckMode(enum.Enum):
    """``--mode browse | audit`` (contract §6.1).

    ``BROWSE`` never requires source-manifestation bytes and therefore makes no
    source-availability claim. An explicit checker-local certification trust
    anchor may still opt into proof evaluation. ``AUDIT`` additionally requires
    declared source bytes (else ``UNCHECKABLE_MISSING_SOURCE``).
    """

    BROWSE = "browse"
    AUDIT = "audit"


class CheckLevel(enum.Enum):
    """``--level L0 | L0+L1`` (contract §6.1)."""

    L0 = "L0"
    L0_L1 = "L0+L1"


# --------------------------------------------------------------------------- #
# Typed violation + result (contract §1.2, §1).
# --------------------------------------------------------------------------- #


class ViolationCode(enum.Enum):
    """The closed ``TypedViolation.code`` set (contract §1.2)."""

    INVALID_HASH = "INVALID_HASH"
    INVALID_ROOT = "INVALID_ROOT"
    # The named-root family — a ``manifest.roots`` entry (materialization_root,
    # selection_index_root, certificate_root, source_bundle_root, …) recomputed
    # from the committed layer rows / cert body / source refs disagrees with the
    # value the manifest claims. Distinct from ``INVALID_ROOT`` (per-LAYER root)
    # so a forged roots-of-roots map is self-evidencing.
    INVALID_MANIFEST_ROOT = "INVALID_MANIFEST_ROOT"
    INVALID_MISSING_OBJECT = "INVALID_MISSING_OBJECT"
    INVALID_SELECTION_UNIVERSE = "INVALID_SELECTION_UNIVERSE"
    INVALID_SELECTION_OVERLAP = "INVALID_SELECTION_OVERLAP"
    INVALID_EDGE_AUTHORITY = "INVALID_EDGE_AUTHORITY"
    INVALID_ATTESTATION_WIRE = "INVALID_ATTESTATION_WIRE"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    UNCHECKABLE_MISSING_SOURCE = "UNCHECKABLE_MISSING_SOURCE"
    RESIDUAL_BLOCKS = "RESIDUAL_BLOCKS"
    RESIDUAL_QUALIFIES = "RESIDUAL_QUALIFIES"
    # L1 structural codes (finite-interval algebra; contract §3).
    INVALID_INTERVAL = "INVALID_INTERVAL"
    SINGLE_RAIL_OVERLAP = "SINGLE_RAIL_OVERLAP"
    CANDIDATE_INCOMPLETE = "CANDIDATE_INCOMPLETE"
    # Observation-only RC0 fact→candidate parity. These codes do not alter the
    # integrity or certification axes; in particular VERIFIED is not a
    # completeness or replay-authority claim.
    CANDIDATE_PARITY_VERIFIED = "CANDIDATE_PARITY_VERIFIED"
    CANDIDATE_PARITY_MISMATCH = "CANDIDATE_PARITY_MISMATCH"
    CANDIDATE_PARITY_NOT_COMPUTED = "CANDIDATE_PARITY_NOT_COMPUTED"
    CANDIDATE_UNIVERSE_VERIFIED = "CANDIDATE_UNIVERSE_VERIFIED"
    CANDIDATE_UNIVERSE_MISMATCH = "CANDIDATE_UNIVERSE_MISMATCH"
    CANDIDATE_UNIVERSE_NOT_COMPUTED = "CANDIDATE_UNIVERSE_NOT_COMPUTED"
    PROFILE_MISMATCH = "PROFILE_MISMATCH"
    SCOPE_AMBIGUITY_UNMARKED = "SCOPE_AMBIGUITY_UNMARKED"
    SCOPE_AMBIGUITY_UNWITNESSED = "SCOPE_AMBIGUITY_UNWITNESSED"
    BLOCKED_ROW_UNCITED = "BLOCKED_ROW_UNCITED"
    CERTIFICATION_INPUTS_MISSING = "CERTIFICATION_INPUTS_MISSING"
    CERTIFICATION_PROOF_INPUTS_MISSING = "CERTIFICATION_PROOF_INPUTS_MISSING"
    CERTIFICATION_PROOF_INVALID = "CERTIFICATION_PROOF_INVALID"
    CERTIFICATION_POLICY_UNTRUSTED = "CERTIFICATION_POLICY_UNTRUSTED"
    CERTIFICATION_ACTIVATION_DEFERRED = "CERTIFICATION_ACTIVATION_DEFERRED"


@dataclass(frozen=True, slots=True, match_args=False)
class TypedViolation:
    """One self-evidencing violation (contract §1.2).

    The self-evidencing rule (memory ``feedback_diagnostics_self_evidencing``):
    a violation about a wrong root MUST carry both ``expected`` (recomputed) and
    ``actual`` (emitted), and the ``subject`` (root name / hash / selection_key)
    — never an opaque "root mismatch". ``detail`` embeds the offending value.
    """

    code: ViolationCode
    level: str
    layer: str
    subject: str
    detail: str
    expected: str | None = None
    actual: str | None = None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "code": self.code.value,
            "level": self.level,
            "layer": self.layer,
            "subject": self.subject,
            "detail": self.detail,
        }
        if self.expected is not None:
            body["expected"] = self.expected
        if self.actual is not None:
            body["actual"] = self.actual
        return body


@dataclass(frozen=True, slots=True, order=True, match_args=False)
class _CandidateProjectionRC0:
    """Checker-owned projection of one fact/candidate in the bounded RC0 lane."""

    node_version_id: str
    rail: str
    effect_interval: tuple[str, str | None]
    scope_predicate_id: str


class _CandidateParityStatusRC0(enum.Enum):
    VERIFIED = "VERIFIED"
    MISMATCH = "MISMATCH"
    NOT_COMPUTED = "NOT_COMPUTED"


@dataclass(frozen=True, slots=True, match_args=False)
class _CandidateParityBatchRC0:
    members: tuple[SelectionCandidateUniverseMemberRC0, ...]
    consumed_fact_ids: tuple[str, ...]
    referenced_candidate_set_hashes: tuple[str, ...]
    selected_address_ids: tuple[str, ...]
    parity_status: _CandidateParityStatusRC0


@dataclass(frozen=True, slots=True, match_args=False)
class _L1CheckResultRC0:
    integrity_override: IntegrityVerdict | None
    selection_universe: SelectionUniverseVerificationResultRC0


@dataclass(frozen=True, slots=True, match_args=False)
class CheckerVerdict:
    """The unified three-axis verdict (contract §1) — the wire format.

    ``{integrity, certification, totality, violations[], top_line_verdict}`` per the
    RESOLVED cross-check: ``top_line_verdict`` is *derived* by the precedence
    fold, not an independent input.
    """

    integrity: IntegrityVerdict
    certification: CertificationVerdict
    totality: TotalityResult
    violations: tuple[TypedViolation, ...] = ()
    checked_levels: tuple[str, ...] = ()
    unsupported_layers: tuple[str, ...] = ()

    def top_line_verdict(self) -> TopLineVerdict:
        """Derive the top line; callers cannot supply or cache this control value."""

        return fold_top_line(self.integrity, self.certification, self.totality)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "integrity": self.integrity.value,
            "certification": self.certification.value,
            "totality": self.totality.to_canonical_dict(),
            "top_line_verdict": self.top_line_verdict().value,
            "violations": [v.to_canonical_dict() for v in self.violations],
            "checked_levels": list(self.checked_levels),
            "unsupported_layers": list(self.unsupported_layers),
        }

    def has_code(self, code: ViolationCode) -> bool:
        """Whether ``code`` appears in ``violations[]`` (fire-drill assertion)."""
        return any(v.code is code for v in self.violations)


# Strict precedence — first match wins (contract §1.1 / §8). An entry maps a
# (predicate over the verdict triple) → the dominant top line.
_INTEGRITY_TO_TOP: dict[IntegrityVerdict, TopLineVerdict] = {
    IntegrityVerdict.INVALID_HASH: TopLineVerdict.INVALID_HASH,
    IntegrityVerdict.INVALID_ROOT: TopLineVerdict.INVALID_ROOT,
    IntegrityVerdict.INVALID_MISSING_OBJECT: TopLineVerdict.INVALID_MISSING_OBJECT,
    IntegrityVerdict.INVALID_SELECTION_UNIVERSE: TopLineVerdict.INVALID_SELECTION_UNIVERSE,
    IntegrityVerdict.INVALID_SELECTION_OVERLAP: TopLineVerdict.INVALID_SELECTION_OVERLAP,
    IntegrityVerdict.INVALID_EDGE_AUTHORITY: TopLineVerdict.INVALID_EDGE_AUTHORITY,
    IntegrityVerdict.INVALID_ATTESTATION_WIRE: (
        TopLineVerdict.INVALID_ATTESTATION_WIRE
    ),
    IntegrityVerdict.UNSUPPORTED_SCHEMA: TopLineVerdict.UNSUPPORTED_SCHEMA,
    IntegrityVerdict.UNCHECKABLE_MISSING_SOURCE: TopLineVerdict.UNCHECKABLE_MISSING_SOURCE,
}
def fold_top_line(
    integrity: IntegrityVerdict,
    certification: CertificationVerdict,
    totality: TotalityResult,
) -> TopLineVerdict:
    """Derive the dominant top line from integrity × certification × totality.

    Strict precedence (contract §1.1): every hard-integrity failure dominates
    any certification state (the bytes lie ⇒ the cert is meaningless); above the
    integrity line, ``UNCHECKABLE_MISSING_SOURCE`` dominates; then blocked
    certification, incomplete/uncomputed totality, and qualified states.
    Neither independent axis is rewritten to obtain the public result.
    """
    if integrity in _INTEGRITY_TO_TOP:
        return _INTEGRITY_TO_TOP[integrity]
    # integrity is clean (VALID or VALID_WITH_UNSUPPORTED_LAYERS).
    if certification in (
        CertificationVerdict.UNCHECKABLE_MISSING_ARTIFACTS,
        CertificationVerdict.UNCHECKABLE_DIGEST_ONLY,
    ):
        return TopLineVerdict.UNCHECKABLE_MISSING_SOURCE
    if certification is CertificationVerdict.VALID_BLOCKED:
        return TopLineVerdict.VALID_BLOCKED
    if certification is CertificationVerdict.NOT_COMPUTED:
        return TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    if totality.verdict is TotalityVerdict.INCOMPLETE:
        return TopLineVerdict.TOTALITY_INCOMPLETE
    if totality.verdict is TotalityVerdict.NOT_COMPUTED:
        return TopLineVerdict.TOTALITY_NOT_COMPUTED
    if (
        certification is CertificationVerdict.VALID_QUALIFIED
        or totality.verdict is TotalityVerdict.TOTAL_WITH_RESIDUALS
    ):
        return TopLineVerdict.VALID_QUALIFIED
    if certification is CertificationVerdict.VALID_CLEAN:
        if integrity is IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS:
            return TopLineVerdict.VALID_WITH_UNSUPPORTED_LAYERS
        return TopLineVerdict.VALID_CLEAN
    # Defensive exhaustiveness: an unknown future certification state must
    # never be upgraded to clean merely because integrity passed.
    return TopLineVerdict.CERTIFICATION_NOT_COMPUTED


# --------------------------------------------------------------------------- #
# Pack input model — a tiny in-memory conforming pack (contract "build fixtures").
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class PackLayerData:
    """The decoded rows of one layer + its declared root_fn / root.

    Rows are ``{"object_hash": …, "object": {…}}`` wrappers (the canonical
    transport, OBJECT_MODEL §1.3). ``root`` and ``root_fn`` mirror the manifest
    layer descriptor; ``domain`` is the root-membership domain tag for this
    layer (contract §2 L0.3: ``root_fn(domain, [object_hash …])``).
    """

    kind: str
    domain: str
    root_fn: str
    root: str
    rows: tuple[Mapping[str, JsonValue], ...]


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAvailability:
    """The availability classification of source manifestation bytes.

    ``SOURCE_LINEAGE_V0.md §2``: only bytes actually bundled / pinned
    (``available_in_bundle`` / ``_lawvm_cas`` / ``_external_archive``) are
    trustworthy for an offline archival verdict. ``available_from_keeper_at_locator``
    is treated as ``digest_only`` offline (RESOLVED 2026-06-22) — "the keeper
    serves it now" is ephemeral and would make the verdict depend on
    connectivity. ``digest_only`` / ``unknown`` / ``lost`` → uncheckable.
    """

    available_in_bundle = "available_in_bundle"
    available_in_lawvm_cas = "available_in_lawvm_cas"
    available_in_external_archive = "available_in_external_archive"
    available_from_keeper_at_locator = "available_from_keeper_at_locator"
    digest_only = "digest_only"
    unknown = "unknown"
    lost = "lost"


# Availability values that, OFFLINE, can serve real source bytes for an audit.
_AVAILABLE_OFFLINE: frozenset[str] = frozenset(
    {
        SourceAvailability.available_in_bundle,
        SourceAvailability.available_in_lawvm_cas,
        SourceAvailability.available_in_external_archive,
    }
)
# Values that downgrade to digest-only offline (uncheckable, NEVER invalid).
_DIGEST_ONLY_OFFLINE: frozenset[str] = frozenset(
    {
        SourceAvailability.available_from_keeper_at_locator,
        SourceAvailability.digest_only,
        SourceAvailability.unknown,
        SourceAvailability.lost,
    }
)
_RESIDUAL_ORIGIN_SCHEMAS = frozenset(
    {
        "lawvm.source_artifact.v1",
        "lawvm.source_record.v1",
        "lawvm.source_manifestation.v1",
        "lawvm.source_unit.v1",
    }
)


@dataclass(frozen=True, slots=True, match_args=False)
class Pack:
    """A minimal in-memory conforming pack the checker verifies (contract §0).

    Hand-construct one from wrapped rows + a :class:`PackManifest` for fixtures /
    fire drills; a real exporter produces the same shape from layer files.

    * ``layers`` keys are layer kinds (``base`` / ``state`` / ``trace`` / …).
    * ``selection_universe`` is the ``{selection_key → expected-row-hash}`` map
      the universe root commits to (contract §2 L0.6, the omission-honesty
      keystone); ``None`` means no state layer / no universe.
    * ``referenced_hashes`` are the hashes a required-layer object points at
      (content_leaf_hash, candidate_set_hash, …) for the L0.5 closure check.
    * ``source_availability`` maps a source-ref hash → its availability enum
      (contract §2 L0.1 / §6.1 audit-mode source requirement).
    * ``known_schemas`` is the closed set of schemas this checker understands;
      a required object with a schema outside it → ``UNSUPPORTED_SCHEMA``.
    """

    manifest: PackManifest
    layers: Mapping[str, PackLayerData]
    selection_universe: Mapping[str, str] | None = None
    selection_universe_root: str | None = None
    referenced_hashes: Mapping[str, str] = field(default_factory=dict)
    source_availability: Mapping[str, str] = field(default_factory=dict)
    audited_source_refs: tuple[str, ...] = ()
    known_schemas: frozenset[str] = frozenset()
    # The source-bundle refs the manifest's ``source_bundle_root`` commits to
    # (``leaf_hash("source_bundle", {"source_refs": [...]})``). Carried so the
    # checker can RE-DERIVE that root rather than trust the manifest's claim.
    # Empty does not skip the root: the checker reads genesis ``source_refs``
    # from the committed rows, and a missing input is a violation.
    source_refs: tuple[str, ...] = ()
    # When True (a real loaded pack), the checker recomputes the entire
    # ``manifest.roots`` roots-of-roots map from the committed rows and rejects a
    # mismatch (FIX-1). When False (a hand-built fixture whose ``roots`` are
    # placeholders not derived from real legal-state layers), the recompute is
    # skipped. ``load_pack_for_check`` always sets it True.
    recompute_manifest_roots: bool = False
    # The ``cert/certificate.json`` singleton body (FIX-3, partial). When present,
    # the checker re-roots the cert layer: it recomputes
    # ``set_root("certificate", [materialization_root, selection_index_root])``
    # from the cert body's own committed legal-state roots and rejects a cert file
    # whose internal ``certificate_root`` is inconsistent OR disagrees with the
    # recomputed manifest roots. NOTE — this verifies cert-layer INTEGRITY; the
    # certification axis remains ``NOT_COMPUTED`` until independently checkable
    # registry, policy, disposition, and universe inputs are committed; see the
    # honest gap note on :meth:`_check_certificate_layer`.
    certificate_body: Mapping[str, JsonValue] | None = None


# --------------------------------------------------------------------------- #
# Small helpers.
# --------------------------------------------------------------------------- #

_PREFIX = "sha256:"


def _strip(h: str) -> str:
    """Strip the uniform ``sha256:`` prefix before comparison (contract §2 L0.2)."""
    return h[len(_PREFIX) :] if h.startswith(_PREFIX) else h


def _root_fn_for(name: str):
    """Resolve a declared ``root_fn`` string to its P0 constructor (neutral)."""
    table = {"SetRoot": set_root, "SeqRoot": seq_root}
    fn = table.get(name)
    if fn is None:
        raise _UnknownRootFn(name)
    return fn


class _UnknownRootFn(ValueError):
    """A layer declared a ``root_fn`` the checker has no constructor for."""


def _row_object(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue] | None:
    body = row.get("object")
    if isinstance(body, Mapping):
        return cast(Mapping[str, JsonValue], body)
    return None


def _as_interval(value: JsonValue) -> tuple[str, str | None] | None:
    """Parse a half-open ``[start, end-or-null]`` interval (contract §3 L1.1)."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    start, end = value[0], value[1]
    if not isinstance(start, str):
        return None
    if end is not None and not isinstance(end, str):
        return None
    return (start, end)


def _intervals_overlap(
    a: tuple[str, str | None], b: tuple[str, str | None]
) -> bool:
    """Half-open ISO-string interval overlap; ``None`` end = open (+∞).

    Dates are ISO-8601 strings (§1.4), so lexical comparison is chronological.
    """
    a_start, a_end = a
    b_start, b_end = b
    # a starts before b ends, AND b starts before a ends.
    a_before_b_end = b_end is None or a_start < b_end
    b_before_a_end = a_end is None or b_start < a_end
    return a_before_b_end and b_before_a_end


# --------------------------------------------------------------------------- #
# The roots-of-roots assembly — the ONE algorithm the exporter emits and the
# checker recomputes (so a forged ``manifest.roots`` map cannot pass).
# --------------------------------------------------------------------------- #

# Roots the checker requires on ``manifest.roots`` even when this pass did
# not recompute that key.  ``source_bundle_root`` is checked separately because
# its inputs can be absent. Together with ``source_bundle_root`` these are the
# assembled roots ``assemble_manifest_roots`` returns.
_REQUIRED_MANIFEST_ROOTS: tuple[str, ...] = (
    "materialization_root",
    "selection_index_root",
    "certificate_root",
)
_ASSEMBLED_MANIFEST_ROOTS: frozenset[str] = frozenset(
    (*_REQUIRED_MANIFEST_ROOTS, "source_bundle_root")
)

# Versioned optional roots this checker already consumes. They are not required.
# A declared one is recomputed from the same profile the exporter and the RC0
# verifiers use. Agreement is integrity only — it does not certify.
_RC0_FACT_ROOT = "residual_fact_root_rc0"
_RC0_DISPOSITION_ROOT = "residual_disposition_root_rc0"
_RC0_HEAD_MAP_ROOT = "residual_current_head_map_root_rc0"
_RC0_EVALUATION_HEAD_ROOT = "residual_evaluation_head_root_rc0"
_RC0_EVALUATION_HEAD_DOMAIN = "residual_evaluation_head_rc0"
_RC0_REGISTRY_ROOT = "diagnostic_registry_root_rc0"
_RC0_REGISTRY_DOMAIN = "diagnostic_registry_rc0"
_RC0_MATRIX_ROOT = "disposition_matrix_root_rc0"
_RC0_MATRIX_DOMAIN = "disposition_matrix_rc0"
_RC0_BINDINGS_ROOT = "policy_bindings_root_rc0"
_RC0_PROFILE_MANIFEST_ROOT = "profile_manifest_root_rc0"
_RC0_SOURCE_POLICY_ROOT = "source_policy_root_rc0"
_RC0_SELECTION_PROFILE_ROOT = "selection_profile_root_rc0"
_RC0_BINDING_FIELD_ROOTS: dict[str, str] = {
    _RC0_PROFILE_MANIFEST_ROOT: "profile_manifest_root",
    _RC0_SOURCE_POLICY_ROOT: "source_policy_root",
    _RC0_SELECTION_PROFILE_ROOT: "selection_profile_root",
}
_KNOWN_EXTENSION_MANIFEST_ROOTS: frozenset[str] = frozenset(
    {
        SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
        _RC0_FACT_ROOT,
        _RC0_DISPOSITION_ROOT,
        _RC0_HEAD_MAP_ROOT,
        _RC0_EVALUATION_HEAD_ROOT,
        _RC0_REGISTRY_ROOT,
        _RC0_MATRIX_ROOT,
        _RC0_BINDINGS_ROOT,
        *_RC0_BINDING_FIELD_ROOTS,
    }
)

_GENESIS_SCHEMA = "lawvm.initial_state_event.v1"


def _committed_source_bundle_refs(pack: Pack) -> tuple[str, ...] | None:
    """The source refs ``source_bundle_root`` was hashed from.

    ``pack.source_refs`` wins when the caller supplied any.  An empty tuple is
    the loader's content-leaf harvest, which is not that population: the
    exporter hashes the genesis event's ``source_refs``.  ``None`` means those
    inputs are absent or ambiguous, so the root must not verify.
    """

    if pack.source_refs:
        return tuple(pack.source_refs)
    found: tuple[str, ...] | None = None
    for layer in pack.layers.values():
        for row in layer.rows:
            body = _row_object(row)
            if body is None or body.get("schema") != _GENESIS_SCHEMA:
                continue
            raw = body.get("source_refs")
            if (
                not isinstance(raw, list)
                or not raw
                or any(not isinstance(item, str) or not item for item in raw)
            ):
                return None
            refs = tuple(raw)
            if found is not None:
                return None
            found = refs
    return found


def _bodies_with_schema(pack: Pack, schema: str) -> list[Mapping[str, JsonValue]]:
    found: list[Mapping[str, JsonValue]] = []
    for layer in pack.layers.values():
        for row in layer.rows:
            body = _row_object(row)
            if body is not None and body.get("schema") == schema:
                found.append(body)
    return found


def _same_selection_cell(
    fact: Mapping[str, JsonValue], row: Mapping[str, JsonValue]
) -> bool:
    effect = _as_interval(fact.get("effect_interval"))
    account = _as_interval(fact.get("account_interval"))
    return (
        effect is not None
        and account is not None
        and effect == _as_interval(row.get("effect_interval"))
        and account == _as_interval(row.get("account_interval"))
        and fact.get("work_id") == row.get("work_id")
        and fact.get("branch_id") == row.get("branch_id")
        and fact.get("address_id") == row.get("address_id")
        and fact.get("scope_predicate_id") == row.get("scope_query_id")
    )


def _recompute_candidate_universe_root(pack: Pack) -> str | None:
    """The exporter's RC0 candidate-universe root, or None if rows do not determine it.

    An empty selection-row population is the empty map root, not an omission.
    A row that cannot be paired with exactly one fact is uncheckable: hashing
    the pairs that happen to parse would verify a smaller universe than declared.
    """

    facts = _bodies_with_schema(pack, "lawvm.applicability_fact.v1")
    candidate_sets: dict[str, Mapping[str, JsonValue]] = {}
    selection_rows: list[Mapping[str, JsonValue]] = []
    for layer in pack.layers.values():
        for row in layer.rows:
            body = _row_object(row)
            object_hash = row.get("object_hash")
            if body is None:
                continue
            schema = body.get("schema")
            if schema == "lawvm.selection_candidate_set.v1" and isinstance(object_hash, str):
                candidate_sets[object_hash] = body
            elif schema == "lawvm.selection_row.v1":
                selection_rows.append(body)
    members: list[SelectionCandidateUniverseMemberRC0] = []
    for row in selection_rows:
        candidate_hash = row.get("candidate_set_hash")
        if not isinstance(candidate_hash, str):
            return None
        candidate_set = candidate_sets.get(candidate_hash)
        if candidate_set is None:
            return None
        matches = [fact for fact in facts if _same_selection_cell(fact, row)]
        if len(matches) != 1:
            return None
        fact = matches[0]
        effect = _as_interval(fact.get("effect_interval"))
        cell_id = candidate_set.get("selection_key")
        node_version_id = fact.get("node_version_id")
        rail = fact.get("rail")
        scope_predicate_id = fact.get("scope_predicate_id")
        if (
            effect is None
            or not isinstance(cell_id, str)
            or not cell_id
            or not isinstance(node_version_id, str)
            or not node_version_id
            or not isinstance(rail, str)
            or not rail
            or not isinstance(scope_predicate_id, str)
            or not scope_predicate_id
        ):
            return None
        try:
            fact_id = applicability_fact_id_from_canonical_dict(fact)
        except (CanonicalJsonError, RootError, TypeError, ValueError):
            return None
        members.append(
            SelectionCandidateUniverseMemberRC0(
                cell_id=cell_id,
                fact_id=fact_id,
                node_version_id=node_version_id,
                rail=rail,
                effect_interval=effect,
                scope_predicate_id=scope_predicate_id,
            )
        )
    try:
        return build_selection_candidate_universe_root_rc0(tuple(members))
    except (CanonicalJsonError, RootError, TypeError, ValueError):
        return None


def _string_population(pack: Pack, schema: str, field_name: str) -> list[str] | None:
    values: list[str] = []
    for body in _bodies_with_schema(pack, schema):
        value = body.get(field_name)
        if not isinstance(value, str) or not value:
            return None
        values.append(value)
    return values


def _set_population_root(
    pack: Pack, schema: str, field_name: str, domain: str
) -> str | None:
    values = _string_population(pack, schema, field_name)
    if values is None:
        return None
    try:
        # Same dedupe as the RC0 verifier: the root is over the set of ids.
        return set_root(domain, sorted(set(values)))
    except (CanonicalJsonError, RootError, TypeError, ValueError):
        return None


def _singleton_schema_body(pack: Pack, schema: str) -> Mapping[str, JsonValue] | None:
    bodies = _bodies_with_schema(pack, schema)
    if len(bodies) != 1:
        return None
    return bodies[0]


def _read_policy_bindings(pack: Pack) -> PolicyBindingsRC0 | None:
    found_body = _singleton_schema_body(pack, SCHEMA_POLICY_BINDINGS_RC0)
    if found_body is None:
        return None
    body = found_body

    def _optional(key: str) -> str | None:
        value = body.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(key)
        return value

    registry = body.get("diagnostic_registry_root")
    matrix = body.get("disposition_matrix_root")
    if not isinstance(registry, str) or not isinstance(matrix, str):
        return None
    try:
        return PolicyBindingsRC0(
            diagnostic_registry_root=registry,
            profile_manifest_root=_optional("profile_manifest_root"),
            disposition_matrix_root=matrix,
            source_policy_root=_optional("source_policy_root"),
            selection_profile_root=_optional("selection_profile_root"),
        )
    except (CanonicalJsonError, RootError, TypeError, ValueError):
        return None


def _leaf_over_body(domain: str, body: Mapping[str, JsonValue]) -> str | None:
    try:
        return leaf_hash(domain, dict(body))
    except (CanonicalJsonError, RootError, TypeError, ValueError):
        return None


# Schemas grouped to recompute the legal-state roots-of-roots. Kept in sync with
# the exporter's accumulator families (it imports this map so there is no drift).
ROOT_GROUP_SCHEMAS: dict[str, str] = {
    "content_leaf": "lawvm.content_leaf.v1",
    "node_version": "lawvm.node_version.v1",
    "selection_profile": "lawvm.selection_profile.v1",
    "selection_universe": "lawvm.selection_universe.v1",
    "scope_predicate": "lawvm.scope_predicate.v1",
    "applicability_fact": "lawvm.applicability_fact.v1",
    "candidate_set": "lawvm.selection_candidate_set.v1",
    "selection_row": "lawvm.selection_row.v1",
}


def assemble_manifest_roots(
    *,
    content_leaf_hashes: Sequence[str],
    node_version_hashes: Sequence[str],
    selection_profile_hashes: Sequence[str],
    selection_universe_hashes: Sequence[str],
    scope_predicate_hashes: Sequence[str],
    applicability_fact_hashes: Sequence[str],
    candidate_set_hashes: Sequence[str],
    selection_row_hashes: Sequence[str],
    trace_hashes: Sequence[str],
    source_refs: Sequence[str],
    temporal_event_hashes: Sequence[str] = (),
    temporal_residual_hashes: Sequence[str] = (),
    projection_hashes: Sequence[str] = (),
) -> dict[str, str]:
    """Re-derive the four ``manifest.roots`` entries from grouped object hashes.

    This is the single authoritative algorithm (CHECKER_CONTRACT_V0.md §0 trust
    thesis: "re-derive every committed hash from the bytes alone"). The exporter
    imports and calls it to BUILD the roots map; the checker calls it over rows it
    reads to RECOMPUTE and compare — guaranteeing the two agree by construction
    rather than by parallel-maintained copies.

    SetRoot families are deduped here (the on-disk SetRoot layers already collapse
    structurally-identical objects, OBJECT_MODEL §2.1; the exporter's streaming
    accumulators may carry a repeat the writer dropped), so both producers feed
    ``set_root`` the same deduped collection. The trace family is a ``SeqRoot``
    (order + uniqueness significant) and is NOT deduped.
    """

    def _dedup(seq: Sequence[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for h in seq:
            if h not in seen:
                seen.add(h)
                out.append(h)
        return out

    state_roots = build_state_selection_roots(
        selection_profile_object_hashes=_dedup(selection_profile_hashes),
        selection_universe_object_hashes=_dedup(selection_universe_hashes),
        scope_predicate_object_hashes=_dedup(scope_predicate_hashes),
        applicability_fact_object_hashes=_dedup(applicability_fact_hashes),
        candidate_set_object_hashes=_dedup(candidate_set_hashes),
        selection_row_object_hashes=_dedup(selection_row_hashes),
        temporal_event_object_hashes=_dedup(temporal_event_hashes),
        temporal_residual_object_hashes=_dedup(temporal_residual_hashes),
    )
    index_roots = build_selection_index_roots(
        content_leaf_root=set_root("content_leaf", _dedup(content_leaf_hashes)),
        node_version_root=set_root("node_version", _dedup(node_version_hashes)),
        state_selection_root=state_roots.state_selection_root(),
        projection_root=set_root("projection", _dedup(projection_hashes)),
    )
    materialization_root = seq_root("materialization", list(trace_hashes))
    certificate_root = set_root(
        "certificate", [materialization_root, index_roots.selection_index_root()]
    )
    source_bundle_root = leaf_hash(
        "source_bundle", {"source_refs": list(source_refs)}
    )
    return {
        "materialization_root": materialization_root,
        "selection_index_root": index_roots.selection_index_root(),
        "certificate_root": certificate_root,
        "source_bundle_root": source_bundle_root,
    }


# --------------------------------------------------------------------------- #
# The checker.
# --------------------------------------------------------------------------- #


class Checker:
    """Offline, deterministic pack checker (contract §2 L0 + §3 L1).

    No network in the verdict path; no engine; reuses the P0 kernel for every
    hash / root recompute. Construct once, call :meth:`check`.
    """

    def __init__(
        self,
        mode: CheckMode = CheckMode.BROWSE,
        level: CheckLevel = CheckLevel.L0_L1,
        *,
        certification_trust_anchor: CertificationTrustAnchorRC0 | None = None,
        selection_completeness_trust_anchor: (
            SelectionCompletenessTrustAnchorRC0 | None
        ) = None,
    ):
        self.mode = mode
        self.level = level
        self.certification_trust_anchor = certification_trust_anchor
        self.selection_completeness_trust_anchor = (
            selection_completeness_trust_anchor
        )

    # -- public entrypoint -------------------------------------------------- #

    def check(self, pack: Pack) -> CheckerVerdict:
        """Run L0 (+ L1 unless level==L0), fold to the three-axis verdict."""
        violations: list[TypedViolation] = []
        unsupported_layers: list[str] = []
        checked_levels: list[str] = ["L0"]

        integrity = self._run_l0(pack, violations, unsupported_layers)

        certification = CertificationVerdict.NOT_COMPUTED
        selection_universe_result = self._selection_universe_result(
            SelectionUniverseVerificationStatusRC0.NOT_COMPUTED,
            SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
            "state selection was not checked at L1",
        )
        if self._integrity_is_clean(integrity):
            if self.level is CheckLevel.L0_L1:
                checked_levels.append("L1")
                l1_result = self._run_l1(pack, violations)
                selection_universe_result = l1_result.selection_universe
                if l1_result.integrity_override is not None:
                    integrity = l1_result.integrity_override
            # Source availability (audit mode) + certification fold only when
            # integrity stayed clean through L1.
            if self._integrity_is_clean(integrity):
                src = self._check_source_availability(pack, violations)
                checked_levels.append("CERT")
                certification = self._fold_certification(
                    pack,
                    violations,
                    src,
                    selection_universe_result,
                )
            else:
                certification = CertificationVerdict.NOT_COMPUTED

        # Totality — the THIRD lens (design §23), orthogonal to integrity ×
        # certification. Computed from the pack's own rows (base address tree,
        # state selection rows, proof residuals/coverage); it answers "is this a
        # complete account of the work's OWN declared universe", never "all law".
        totality = self._compute_totality(
            pack,
            selection_universe_result,
        )

        return CheckerVerdict(
            integrity=integrity,
            certification=certification,
            totality=totality,
            violations=tuple(violations),
            checked_levels=tuple(checked_levels),
            unsupported_layers=tuple(unsupported_layers),
        )

    @staticmethod
    def _compute_totality(
        pack: Pack,
        selection_universe_result: SelectionUniverseVerificationResultRC0,
    ) -> TotalityResult:
        """Run the within-work totality lens over the pack's base/state/proof rows."""
        base = pack.layers.get("base")
        proof = pack.layers.get("proof")
        return _compute_totality_observation(
            base_rows=base.rows if base is not None else (),
            proof_rows=proof.rows if proof is not None else (),
            selection_universe_verification=selection_universe_result,
        )

    @staticmethod
    def _integrity_is_clean(integrity: IntegrityVerdict) -> bool:
        return integrity in (
            IntegrityVerdict.VALID,
            IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS,
        )

    # -- L0: inclusion / integrity (contract §2) ---------------------------- #

    def _run_l0(
        self,
        pack: Pack,
        violations: list[TypedViolation],
        unsupported_layers: list[str],
    ) -> IntegrityVerdict:
        """L0.2 row hashes · L0.3 layer roots · L0.4 manifest roots-of-roots ·
        L0.5 referential closure · L0.6 universe-domain equality · L0.7
        content-leaf text-only identity · schema gate.

        Returns the first failing ``INVALID_*`` per §1.1 precedence, else
        ``VALID`` (or ``VALID_WITH_UNSUPPORTED_LAYERS``). Violations accumulate
        even after the first failure so ``violations[]`` is informative.
        """
        worst: IntegrityVerdict | None = None

        def record(v: IntegrityVerdict) -> None:
            nonlocal worst
            if worst is None or _INTEGRITY_RANK[v] < _INTEGRITY_RANK[worst]:
                worst = v

        # L0.2 — per-row object hash (every layer).
        for kind, layer in pack.layers.items():
            for row in layer.rows:
                self._check_row_hash(kind, row, violations, record)

        # Schema gate — a REQUIRED-layer object declaring an unknown schema.
        if pack.known_schemas:
            self._check_schemas(pack, violations, record, unsupported_layers)

        # L0.3 — per-layer root recompute (Set/Seq) vs the manifest claim.
        descriptor_roots = {layer.kind: layer.root for layer in pack.manifest.layers}
        for kind, layer in pack.layers.items():
            claimed = descriptor_roots.get(kind, layer.root)
            self._check_layer_root(kind, layer, claimed, violations, record)

        # L0.4 — manifest roots-of-roots (pack_id, selection_index_root).
        self._check_manifest_roots(pack, violations, record)

        # L0.5 — referential closure (no dangling matter).
        self._check_referential_closure(pack, violations, record, unsupported_layers)

        # L0.6 — universe-domain equality (omission honesty, the keystone).
        self._check_universe_domain(pack, violations, record)

        # L0.7 — content-leaf text-only identity (design §22.1 anchor ladder).
        self._check_content_leaf_identity(pack, violations, record)

        # L0.8 — relation-edge identity + authority×evidence legality (§25.3).
        self._check_relation_edge_authority(pack, violations, record)

        # L0.9 — detached signature schema/root integrity (never crypto validity).
        self._check_signature_attestations(pack, violations, record)

        if worst is not None:
            return worst
        if unsupported_layers:
            return IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS
        return IntegrityVerdict.VALID

    def _check_row_hash(
        self,
        kind: str,
        row: Mapping[str, JsonValue],
        violations: list[TypedViolation],
        record,
    ) -> None:
        declared = row.get("object_hash")
        body = _row_object(row)
        if not isinstance(declared, str) or body is None:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_HASH,
                    level="L0",
                    layer=kind,
                    subject=str(declared),
                    detail="row is not a {object_hash, object} wrapper (§1.3)",
                )
            )
            record(IntegrityVerdict.INVALID_HASH)
            return
        try:
            recomputed = semantic_hash(body)
        except CanonicalJsonError as exc:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_HASH,
                    level="L0",
                    layer=kind,
                    subject=declared,
                    detail=f"object body is not canonical-JSON: {exc}",
                )
            )
            record(IntegrityVerdict.INVALID_HASH)
            return
        if _strip(recomputed) != _strip(declared):
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_HASH,
                    level="L0",
                    layer=kind,
                    subject=declared,
                    expected=recomputed,
                    actual=declared,
                    detail=(
                        f"row object_hash mismatch in layer {kind!r}: "
                        f"declared {declared}, recomputed {recomputed}"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_HASH)

    def _check_schemas(
        self,
        pack: Pack,
        violations: list[TypedViolation],
        record,
        unsupported_layers: list[str],
    ) -> None:
        required = set(pack.manifest.required_layers_for_browse) | set(
            pack.manifest.required_layers_for_audit
        )
        optional = set(pack.manifest.optional_layers)
        for kind, layer in pack.layers.items():
            for row in layer.rows:
                body = _row_object(row)
                if body is None:
                    continue
                schema = body.get("schema")
                if not isinstance(schema, str):
                    # Missing, null, or non-string schema is malformed on every
                    # layer, including an optional one. An unknown *string*
                    # schema on an optional layer stays the unsupported-layer
                    # outcome below; it is not this violation.
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.UNSUPPORTED_SCHEMA,
                            level="L0",
                            layer=kind,
                            subject="<non-string-schema>",
                            detail=(
                                f"object in layer {kind!r} has non-string schema "
                                f"{schema!r} ({type(schema).__name__}); the schema "
                                "gate does not skip a missing or non-string schema"
                            ),
                        )
                    )
                    record(IntegrityVerdict.UNSUPPORTED_SCHEMA)
                    continue
                if schema in pack.known_schemas:
                    continue
                if kind in optional and kind not in required:
                    if kind not in unsupported_layers:
                        unsupported_layers.append(kind)
                    continue
                violations.append(
                    TypedViolation(
                        code=ViolationCode.UNSUPPORTED_SCHEMA,
                        level="L0",
                        layer=kind,
                        subject=schema,
                        detail=(
                            f"required-layer object declares unknown schema {schema!r} "
                            f"in layer {kind!r} (checker lacks this schema/profile)"
                        ),
                    )
                )
                record(IntegrityVerdict.UNSUPPORTED_SCHEMA)

    def _check_layer_root(
        self,
        kind: str,
        layer: PackLayerData,
        claimed_root: str,
        violations: list[TypedViolation],
        record,
    ) -> None:
        """Recompute the layer root from its rows and compare to the manifest claim.

        ``claimed_root`` is the manifest layer descriptor's ``root`` — the single
        authoritative claim. ``PackLayerData.root`` is a transport echo; the
        manifest descriptor is what a forged-root attack (drill #8) tampers, so
        the recompute-vs-manifest comparison is the load-bearing one.
        """
        hashes = [
            str(row["object_hash"])
            for row in layer.rows
            if isinstance(row.get("object_hash"), str)
        ]
        try:
            fn = _root_fn_for(layer.root_fn)
        except _UnknownRootFn:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ROOT,
                    level="L0",
                    layer=kind,
                    subject=layer.root_fn,
                    detail=f"layer {kind!r} declares unknown root_fn {layer.root_fn!r}",
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
            return
        try:
            recomputed = fn(layer.domain, hashes)
        except RootError as exc:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ROOT,
                    level="L0",
                    layer=kind,
                    subject=layer.domain,
                    detail=f"layer {kind!r} root construction failed: {exc}",
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
            return
        if recomputed != claimed_root:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ROOT,
                    level="L0",
                    layer=kind,
                    subject=f"layer:{kind}",
                    expected=recomputed,
                    actual=claimed_root,
                    detail=(
                        f"layer {kind!r} root mismatch ({layer.root_fn} over "
                        f"{len(hashes)} rows): claimed {claimed_root}, recomputed {recomputed}"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)

    def _check_manifest_roots(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        # pack_id == LeafHash("pack_manifest", manifest_without_{provenance,pack_id}).
        # The dataclass recomputes pack_id deterministically; this asserts the
        # constructor invariant (the roots-of-roots spine). Layer-root claims are
        # verified in L0.3 against the manifest descriptor (the authoritative
        # claim), so there is no separate descriptor-vs-data cross-check here.
        recomputed_pack_id = leaf_hash("pack_manifest", pack.manifest._hashed_dict())
        # selection_index_root consistency: if the manifest declares it AND the
        # pack supplies a state-selection universe root, the universe root must
        # be the one the universe map recomputes to (L0.4 / L0.6 bridge).
        if (
            pack.selection_universe is not None
            and pack.selection_universe_root is not None
        ):
            recomputed_universe = map_root("selection_universe", dict(pack.selection_universe))
            if recomputed_universe != pack.selection_universe_root:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_ROOT,
                        level="L0",
                        layer="state",
                        subject="selection_universe_root",
                        expected=recomputed_universe,
                        actual=pack.selection_universe_root,
                        detail=(
                            "selection_universe MapRoot mismatch: declared "
                            f"{pack.selection_universe_root}, recomputed {recomputed_universe}"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
        # Self-consistency of pack_id (a corrupted hashed member would surface
        # here as a recompute differing from a separately-cached value; the
        # frozen dataclass recomputes deterministically, so this asserts the
        # constructor invariant rather than catching tamper — tamper is caught
        # at the layer-root and row-hash level).
        _ = recomputed_pack_id

        # FIX-1 — recompute the full roots-of-roots map (materialization_root,
        # selection_index_root, certificate_root, source_bundle_root) from the
        # committed rows and reject any manifest claim that disagrees. Without
        # this a forged ``manifest.roots`` (bogus materialization/certificate
        # root) passed VALID_CLEAN — the checker trusted the map it was supposed
        # to verify.
        if pack.recompute_manifest_roots:
            self._check_roots_of_roots(pack, violations, record)
        if pack.certificate_body is not None:
            self._check_certificate_layer(pack, violations, record)

    def _check_certificate_layer(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        """FIX-3 (partial, honest) — re-root the ``cert/`` layer for INTEGRITY.

        Recompute ``certificate_root = SetRoot("certificate",
        [materialization_root, selection_index_root])`` from the cert body's OWN
        committed legal-state roots and reject (a) an internally-inconsistent cert
        file (its stated ``certificate_root`` ≠ the recompute) and (b) a cert body
        whose roots disagree with the manifest's roots-of-roots. Previously the
        ``cert/certificate.json`` file was never read by the checker at all, so a
        tampered certificate root was silent.

        HONEST GAP: this verifies cert-layer structural integrity only. The
        certificate body and legacy selection-row status have no certification
        authority. ``_fold_certification`` returns ``NOT_COMPUTED`` until the
        pack commits the typed registry, policy, disposition, and universe
        inputs from which the checker can independently derive that axis.
        """
        body = pack.certificate_body
        if body is None:
            raise AssertionError("invariant violated: body is not None")
        mat = body.get("materialization_root")
        sel = body.get("selection_index_root")
        claimed_cert_root = body.get("certificate_root")
        cert_strings: dict[str, str] = {}
        for name, value in (
            ("materialization_root", mat),
            ("selection_index_root", sel),
            ("certificate_root", claimed_cert_root),
        ):
            if isinstance(value, str):
                cert_strings[name] = value
                continue
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_MANIFEST_ROOT,
                    level="L0",
                    layer="cert",
                    subject=f"certificate.{name}",
                    detail=(
                        f"cert/certificate.json {name} is missing or not a string "
                        f"({type(value).__name__})"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
        if len(cert_strings) != 3:
            return
        mat = cert_strings["materialization_root"]
        sel = cert_strings["selection_index_root"]
        claimed_cert_root = cert_strings["certificate_root"]
        recomputed_cert_root = set_root("certificate", [mat, sel])
        # (a) internal consistency of the cert file itself.
        if claimed_cert_root != recomputed_cert_root:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_MANIFEST_ROOT,
                    level="L0",
                    layer="cert",
                    subject="certificate.certificate_root",
                    expected=recomputed_cert_root,
                    actual=claimed_cert_root,
                    detail=(
                        "cert/certificate.json certificate_root is internally "
                        f"inconsistent: states {claimed_cert_root}, recomputed "
                        f"{recomputed_cert_root} from its own committed roots"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
        # (b) the cert body's roots must agree with the manifest roots-of-roots.
        for name, cert_value in (
            ("materialization_root", mat),
            ("selection_index_root", sel),
        ):
            manifest_value = pack.manifest.roots.get(name)
            if isinstance(manifest_value, str) and manifest_value != cert_value:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="cert",
                        subject=f"certificate.{name}",
                        expected=manifest_value,
                        actual=cert_value,
                        detail=(
                            f"cert/certificate.json {name} {cert_value} disagrees with "
                            f"manifest.roots[{name!r}] {manifest_value}"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)

    def _check_roots_of_roots(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        """Re-derive each ``manifest.roots`` entry from the committed rows.

        Groups the legal-state rows by ``schema`` (the same families the exporter
        accumulates), recomputes the four roots-of-roots via the shared
        :func:`assemble_manifest_roots`, and compares to the manifest's claimed
        value. ``source_bundle_root`` is recomputed from ``pack.source_refs`` or,
        when that tuple is empty, from the genesis event's committed
        ``source_refs``. Content-leaf locators are not that population. A missing
        input, a substituted root, or a missing required manifest root is a
        violation — absence is not "not claimed, therefore fine."

        Every other declared key is a known optional extension this checker
        already recomputes, or an unknown commitment. An unknown key is rejected.
        Matching an extension root does not certify the pack.
        """
        grouped: dict[str, list[str]] = {tag: [] for tag in ROOT_GROUP_SCHEMAS}
        schema_to_tag = {schema: tag for tag, schema in ROOT_GROUP_SCHEMAS.items()}
        for layer in pack.layers.values():
            for row in layer.rows:
                body = _row_object(row)
                oh = row.get("object_hash")
                if body is None or not isinstance(oh, str):
                    continue
                schema = body.get("schema")
                if isinstance(schema, str) and schema in schema_to_tag:
                    grouped[schema_to_tag[schema]].append(oh)
        trace = pack.layers.get("trace")
        trace_hashes = (
            [str(r["object_hash"]) for r in trace.rows if isinstance(r.get("object_hash"), str)]
            if trace is not None
            else []
        )
        source_refs = _committed_source_bundle_refs(pack)
        try:
            recomputed = assemble_manifest_roots(
                content_leaf_hashes=grouped["content_leaf"],
                node_version_hashes=grouped["node_version"],
                selection_profile_hashes=grouped["selection_profile"],
                selection_universe_hashes=grouped["selection_universe"],
                scope_predicate_hashes=grouped["scope_predicate"],
                applicability_fact_hashes=grouped["applicability_fact"],
                candidate_set_hashes=grouped["candidate_set"],
                selection_row_hashes=grouped["selection_row"],
                trace_hashes=trace_hashes,
                source_refs=() if source_refs is None else source_refs,
            )
        except RootError as exc:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_MANIFEST_ROOT,
                    level="L0",
                    layer="manifest",
                    subject="roots",
                    detail=f"roots-of-roots recompute failed: {exc}",
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
            return
        claimed = pack.manifest.roots
        # These three are required even when this pass did not recompute the key.
        # Deleting the key must not leave integrity VALID.
        for name in _REQUIRED_MANIFEST_ROOTS:
            claimed_value = claimed.get(name)
            recomputed_value = recomputed.get(name)
            if not isinstance(claimed_value, str):
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        expected=recomputed_value if isinstance(recomputed_value, str) else None,
                        actual=claimed_value if isinstance(claimed_value, str) else None,
                        detail=(
                            f"manifest.roots[{name!r}] is missing or not a string; "
                            "a required root is not optional"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
                continue
            if isinstance(recomputed_value, str) and claimed_value != recomputed_value:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        expected=recomputed_value,
                        actual=claimed_value,
                        detail=(
                            f"manifest.roots[{name!r}] mismatch: claimed {claimed_value}, "
                            f"recomputed {recomputed_value} from the committed rows"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
        if source_refs is None:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_MANIFEST_ROOT,
                    level="L0",
                    layer="manifest",
                    subject="source_bundle_root",
                    actual=claimed.get("source_bundle_root")
                    if isinstance(claimed.get("source_bundle_root"), str)
                    else None,
                    detail=(
                        "source_bundle_root cannot be recomputed: no committed "
                        "source_refs. Content-leaf source_locators are not a "
                        "source bundle, and an unverifiable root is not VALID"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ROOT)
        else:
            name = "source_bundle_root"
            recomputed_value = recomputed[name]
            claimed_value = claimed.get(name)
            if not isinstance(claimed_value, str) or claimed_value != recomputed_value:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        expected=recomputed_value,
                        actual=claimed_value if isinstance(claimed_value, str) else None,
                        detail=(
                            f"manifest.roots[{name!r}] mismatch: claimed {claimed_value}, "
                            f"recomputed {recomputed_value} from the committed source_refs"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
        self._check_declared_extension_roots(pack, claimed, violations, record)

    def _check_declared_extension_roots(
        self,
        pack: Pack,
        claimed: Mapping[str, str],
        violations: list[TypedViolation],
        record,
    ) -> None:
        """Account for every ``manifest.roots`` key outside the assembled four.

        Known extension roots are recomputed. A value that cannot be recomputed
        is an integrity failure, not a silent pass. Any other key is an unknown
        mandatory commitment and is rejected.
        """

        for name in claimed:
            if name in _ASSEMBLED_MANIFEST_ROOTS:
                continue
            claimed_value = claimed.get(name)
            actual = claimed_value if isinstance(claimed_value, str) else None
            if name not in _KNOWN_EXTENSION_MANIFEST_ROOTS:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        actual=actual,
                        detail=(
                            f"manifest.roots[{name!r}] is not a required root or a "
                            "known optional extension; an unknown commitment is not "
                            "treated as verified"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
                continue
            if actual is None:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        detail=(
                            f"manifest.roots[{name!r}] is missing or not a string; "
                            "a declared extension root is not unchecked"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
                continue
            recomputed = self._recompute_extension_root(pack, name)
            if recomputed is None:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        actual=actual,
                        detail=(
                            f"manifest.roots[{name!r}] is declared but cannot be "
                            "recomputed from the committed rows; an unchecked root "
                            "is not integrity-valid"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)
                continue
            if actual != recomputed:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MANIFEST_ROOT,
                        level="L0",
                        layer="manifest",
                        subject=name,
                        expected=recomputed,
                        actual=actual,
                        detail=(
                            f"manifest.roots[{name!r}] mismatch: claimed {actual}, "
                            f"recomputed {recomputed} from the committed rows"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_ROOT)

    def _recompute_extension_root(self, pack: Pack, name: str) -> str | None:
        if name == SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0:
            return _recompute_candidate_universe_root(pack)
        if name == _RC0_FACT_ROOT:
            return _set_population_root(pack, SCHEMA_RESIDUAL_FACT_RC0, "residual_id", name)
        if name == _RC0_DISPOSITION_ROOT:
            return _set_population_root(
                pack, SCHEMA_RESIDUAL_DISPOSITION_RC0, "disposition_id", name
            )
        if name == _RC0_EVALUATION_HEAD_ROOT:
            return _set_population_root(
                pack,
                SCHEMA_RESIDUAL_DISPOSITION_RC0,
                "evaluation_head",
                _RC0_EVALUATION_HEAD_DOMAIN,
            )
        if name == _RC0_HEAD_MAP_ROOT:
            body = _singleton_schema_body(pack, SCHEMA_RESIDUAL_HEAD_MAP_RC0)
            if body is None:
                return None
            heads = body.get("current_heads")
            if not isinstance(heads, Mapping):
                return None
            decoded: dict[str, str] = {}
            for key, value in heads.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    return None
                decoded[key] = value
            try:
                return map_root(name, decoded)
            except (CanonicalJsonError, RootError, TypeError, ValueError):
                return None
        if name == _RC0_REGISTRY_ROOT:
            body = _singleton_schema_body(pack, SCHEMA_DIAGNOSTIC_REGISTRY_RC0)
            if body is None:
                return None
            return _leaf_over_body(_RC0_REGISTRY_DOMAIN, body)
        if name == _RC0_MATRIX_ROOT:
            body = _singleton_schema_body(pack, SCHEMA_DISPOSITION_MATRIX_RC0)
            if body is None:
                return None
            return _leaf_over_body(_RC0_MATRIX_DOMAIN, body)
        if name == _RC0_BINDINGS_ROOT:
            bindings = _read_policy_bindings(pack)
            if bindings is None:
                return None
            try:
                return bindings.policy_bindings_root()
            except (CanonicalJsonError, RootError, TypeError, ValueError):
                return None
        field_name = _RC0_BINDING_FIELD_ROOTS.get(name)
        if field_name is None:
            return None
        bindings = _read_policy_bindings(pack)
        if bindings is None:
            return None
        value = getattr(bindings, field_name)
        return value if isinstance(value, str) else None

    def _check_referential_closure(
        self,
        pack: Pack,
        violations: list[TypedViolation],
        record,
        unsupported_layers: list[str],
    ) -> None:
        present: set[str] = set()
        for layer in pack.layers.values():
            for row in layer.rows:
                h = row.get("object_hash")
                if isinstance(h, str):
                    present.add(_strip(h))
                body = _row_object(row)
                if body is None:
                    continue
                # Also resolve references that point at an object's INTRINSIC
                # identity field (the v0 leaf-hash id space) rather than its
                # transport ``object_hash`` — content leaves, node versions and
                # candidate sets are referenced by their content/identity hash, so
                # closure must resolve against those too (else a legit pack would
                # false-positive on every node_version→content_leaf ref).
                for id_field in (
                    "content_leaf_hash",
                    "node_version_id",
                    "candidate_set_id",
                    "struct_node_id",
                    "work_object_id",
                ):
                    val = body.get(id_field)
                    if isinstance(val, str):
                        present.add(_strip(val))
        for ref_name, ref_hash in pack.referenced_hashes.items():
            if _strip(ref_hash) not in present:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_MISSING_OBJECT,
                        level="L0",
                        layer="base",
                        subject=ref_hash,
                        detail=(
                            f"referenced object {ref_name!r} → {ref_hash} "
                            f"is not present as any row's object_hash"
                        ),
                    )
                )
                record(IntegrityVerdict.INVALID_MISSING_OBJECT)

    def _check_universe_domain(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        if pack.selection_universe is None:
            return
        universe_keys = set(pack.selection_universe.keys())
        present_keys: set[str] = set()
        state = pack.layers.get("state")
        if state is not None:
            for row in state.rows:
                body = _row_object(row)
                if body is None:
                    continue
                if body.get("schema") != "lawvm.selection_row.v1":
                    continue
                key = body.get("selection_key")
                if isinstance(key, str):
                    present_keys.add(key)
        shortfall = universe_keys - present_keys
        surplus = present_keys - universe_keys
        for key in sorted(shortfall):
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_SELECTION_UNIVERSE,
                    level="L0",
                    layer="state",
                    subject=key,
                    detail=(
                        f"selection_universe declares key {key!r} but no selection_row "
                        f"is present (SHORTFALL — an omitted row)"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_SELECTION_UNIVERSE)
        for key in sorted(surplus):
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_SELECTION_UNIVERSE,
                    level="L0",
                    layer="state",
                    subject=key,
                    detail=(
                        f"selection_row key {key!r} is present but undeclared in "
                        f"selection_universe (SURPLUS — an unaccounted row)"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_SELECTION_UNIVERSE)

    def _check_content_leaf_identity(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        """L0.7 — every content leaf's ``content_leaf_hash`` is the TEXT-ONLY id.

        The shared content leaf is the highest dedup anchor (design §22.1): its
        identity is ``LeafHash("content_leaf", {schema, text})`` and NOTHING
        per-work. A leaf carrying ``source_locators`` / ``work_id`` (the old bug)
        or a ``content_leaf_hash`` recomputed over anything but ``{schema, text}``
        would defeat cross-work dedup, so it is a hard ``INVALID_HASH`` here.
        Jurisdiction-neutral — it fires only for the ``lawvm.content_leaf.v1``
        schema, present in any pack family that emits leaves (FI replay, LOCUS
        snapshot, corpus store).
        """
        for kind, layer in pack.layers.items():
            for row in layer.rows:
                body = _row_object(row)
                if body is None or body.get("schema") != "lawvm.content_leaf.v1":
                    continue
                declared = body.get("content_leaf_hash")
                text = body.get("text")
                if not isinstance(declared, str) or not isinstance(text, str):
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_HASH,
                            level="L0",
                            layer=kind,
                            subject=str(declared),
                            detail=(
                                "content_leaf is missing a string content_leaf_hash/text "
                                "(text-only identity, §22.1)"
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_HASH)
                    continue
                # A leaf must carry text-only members; any per-work member (the
                # source_locators bug) defeats cross-work dedup.
                extra = set(body.keys()) - {"schema", "text", "content_leaf_hash"}
                recomputed = leaf_hash(
                    "content_leaf", {"schema": body.get("schema"), "text": text}
                )
                if _strip(recomputed) != _strip(declared) or extra:
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_HASH,
                            level="L0",
                            layer=kind,
                            subject=declared,
                            expected=recomputed,
                            actual=declared,
                            detail=(
                                "content_leaf_hash is not the text-only identity "
                                f"LeafHash('content_leaf', {{schema, text}}); "
                                f"recomputed {recomputed}"
                                + (
                                    f"; leaf carries non-text members {sorted(extra)} "
                                    "(per-work provenance belongs on the node_version, §22.1)"
                                    if extra
                                    else ""
                                )
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_HASH)

    def _check_relation_edge_authority(
        self, pack: Pack, violations: list[TypedViolation], record
    ) -> None:
        """L0.8 — every ``lawvm.legal_relation_edge.v0`` row's ``edge_id`` is the
        content-addressed identity AND its (authority_plane, verification_level)
        pair is a LEGAL combination (design §25.3 — the firewall's teeth).

        The substrate is a typed relation graph; the hard invariant is **no
        relation edge may be stronger than its evidence class**. An edge whose
        declared ``edge_id`` does not recompute is a hard ``INVALID_EDGE_AUTHORITY``
        (text/identity tamper), and an illegal plane×level combination — a
        ``legal_state`` edge carrying ``induced_similarity``, or a
        ``source_asserted`` edge claiming the ``legal_state`` plane — is the
        edge-level analog of "silent divergence = type error". Jurisdiction- and
        layer-neutral: fires only on the relation-edge schema, in any layer.
        """
        for kind, layer in pack.layers.items():
            for row in layer.rows:
                body = _row_object(row)
                if body is None or body.get("schema") != SCHEMA_RELATION_EDGE:
                    continue
                typed_body = dict(body)
                declared = typed_body.get("edge_id")
                # Identity integrity — the edge_id must be the content hash of
                # the body without its own id (§1.3 preimage convention).
                if not isinstance(declared, str):
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_EDGE_AUTHORITY,
                            level="L0",
                            layer=kind,
                            subject=str(declared),
                            detail=(
                                "relation edge is missing a string edge_id "
                                "(content-addressed identity, §25.1/§1.3)"
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_EDGE_AUTHORITY)
                    continue
                recomputed = recompute_edge_id(typed_body)
                if _strip(recomputed) != _strip(declared):
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_EDGE_AUTHORITY,
                            level="L0",
                            layer=kind,
                            subject=declared,
                            expected=recomputed,
                            actual=declared,
                            detail=(
                                f"relation edge_id mismatch in layer {kind!r}: declared "
                                f"{declared}, recomputed {recomputed} (tamper/corruption, §25.1)"
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_EDGE_AUTHORITY)
                    continue
                # Authority×evidence legality — the firewall (§25.3).
                reason = edge_authority_violation(typed_body)
                if reason is not None:
                    plane = typed_body.get("authority_plane")
                    level = typed_body.get("verification_level")
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_EDGE_AUTHORITY,
                            level="L0",
                            layer=kind,
                            subject=f"({plane}, {level})",
                            detail=(
                                f"relation edge {declared} has an illegal "
                                f"authority_plane×verification_level combination "
                                f"({plane!r}, {level!r}): {reason} — no relation edge "
                                f"may be stronger than its evidence class (§25.3)"
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_EDGE_AUTHORITY)

    def _check_signature_attestations(
        self,
        pack: Pack,
        violations: list[TypedViolation],
        record,
    ) -> None:
        """L0.9 — enforce v1 wire shape and detached manifest membership."""

        attestations = []
        saw_attestation_schema = False
        for kind, layer in pack.layers.items():
            for row in layer.rows:
                body = _row_object(row)
                if (
                    body is None
                    or body.get("schema") != SCHEMA_SIGNATURE_ATTESTATION
                ):
                    continue
                saw_attestation_schema = True
                if kind != "signatures":
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_ATTESTATION_WIRE,
                            level="L0",
                            layer=kind,
                            subject=SCHEMA_SIGNATURE_ATTESTATION,
                            detail=(
                                "signature attestation must live in the detached "
                                "signatures layer"
                            ),
                        )
                    )
                    record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)
                    continue
                try:
                    attestations.append(
                        signature_attestation_from_canonical_dict(body)
                    )
                except SignatureAttestationError as exc:
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.INVALID_ATTESTATION_WIRE,
                            level="L0",
                            layer=kind,
                            subject=str(row.get("object_hash", "")),
                            detail=str(exc),
                        )
                    )
                    record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)

        if (
            not saw_attestation_schema
            and not pack.manifest.signatures
            and pack.manifest.signature_attestation_root is None
        ):
            return
        ids = tuple(item.attestation_id() for item in attestations)
        unique_ids = frozenset(ids)
        duplicate_decoded_ids = len(ids) != len(unique_ids)
        if duplicate_decoded_ids:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ATTESTATION_WIRE,
                    level="L0",
                    layer="signatures",
                    subject="manifest.signatures",
                    detail="signature layer contains duplicate attestation identities",
                )
            )
            record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)
        declared_ids = tuple(pack.manifest.signatures)
        duplicate_declared_ids = len(declared_ids) != len(set(declared_ids))
        if duplicate_declared_ids:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ATTESTATION_WIRE,
                    level="L0",
                    layer="signatures",
                    subject="manifest.signatures",
                    detail="manifest signatures contains duplicate identities",
                )
            )
            record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)
        if frozenset(declared_ids) != unique_ids:
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ATTESTATION_WIRE,
                    level="L0",
                    layer="signatures",
                    subject="manifest.signatures",
                    expected=",".join(sorted(unique_ids)),
                    actual=",".join(declared_ids),
                    detail=(
                        "manifest signature membership differs from the "
                        "decoded detached attestation population"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)
        expected_root = (
            signature_attestation_root(attestations)
            if not duplicate_decoded_ids
            else None
        )
        if (
            expected_root is not None
            and pack.manifest.signature_attestation_root != expected_root
        ):
            violations.append(
                TypedViolation(
                    code=ViolationCode.INVALID_ATTESTATION_WIRE,
                    level="L0",
                    layer="signatures",
                    subject="manifest.signature_attestation_root",
                    expected=expected_root,
                    actual=pack.manifest.signature_attestation_root,
                    detail=(
                        "manifest signature-attestation root differs from the "
                        "decoded detached attestation population"
                    ),
                )
            )
            record(IntegrityVerdict.INVALID_ATTESTATION_WIRE)

    # -- L1: finite-interval selection algebra (contract §3) ---------------- #

    def _run_l1(
        self, pack: Pack, violations: list[TypedViolation]
    ) -> _L1CheckResultRC0:
        """L1.1 intervals · L1.2 candidate completeness · L1.3 profile pick ·
        L1.4 ambiguous_missing_scope · L1.5 blocked-row citation · L1.6 no
        selected-row overlap. Returns a private typed result carrying both the
        optional ``INVALID_SELECTION_OVERLAP`` integrity override and the
        independently derived RC0 selection-universe verification state.
        Other L1 findings do not flip the integrity axis but remain conserved
        in ``violations[]``.
        """
        state = pack.layers.get("state")
        if state is None:
            return _L1CheckResultRC0(
                integrity_override=None,
                selection_universe=self._selection_universe_result(
                    SelectionUniverseVerificationStatusRC0.NOT_COMPUTED,
                    SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
                    "state layer is absent",
                ),
            )
        rows = [
            body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.selection_row.v1"
        ]
        facts = [
            body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.applicability_fact.v1"
        ]
        candidate_sets = {
            cs_hash: body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.selection_candidate_set.v1"
            and isinstance((cs_hash := row.get("object_hash")), str)
        }
        profiles = [
            body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.selection_profile.v1"
        ]
        profile_object_hashes = [
            object_hash
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.selection_profile.v1"
            and isinstance((object_hash := row.get("object_hash")), str)
        ]
        scope_predicates = [
            body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.scope_predicate.v1"
        ]
        residuals = [
            body
            for row in state.rows
            if (body := _row_object(row)) is not None
            and body.get("schema") == "lawvm.residual.v1"
        ]

        self._l1_facts_well_formed(facts, violations)
        self._l1_candidate_completeness(rows, candidate_sets, violations)
        parity_batch = self._l1_candidate_fact_parity_rc0(
            rows,
            facts,
            candidate_sets,
            profiles,
            scope_predicates,
            violations,
        )
        selection_universe = self._l1_candidate_universe_rc0(
            parity_batch=parity_batch,
            facts=facts,
            candidate_sets=candidate_sets,
            profile_object_hashes=profile_object_hashes,
            manifest_roots=pack.manifest.roots,
            violations=violations,
        )
        self._l1_scope_marking(rows, candidate_sets, violations)
        self._l1_blocked_cite(rows, residuals, violations)
        overlap = self._l1_no_selected_overlap(rows, violations)
        return _L1CheckResultRC0(
            integrity_override=(
                IntegrityVerdict.INVALID_SELECTION_OVERLAP if overlap else None
            ),
            selection_universe=selection_universe,
        )

    def _l1_facts_well_formed(
        self, facts: Sequence[Mapping[str, JsonValue]], violations: list[TypedViolation]
    ) -> None:
        """L1.1 — intervals half-open + per-rail single-version non-overlap."""
        by_rail: dict[tuple[str, str, str, str], list[tuple[str, str | None]]] = {}
        for fact in facts:
            fid = str(fact.get("fact_id", "<unknown>"))
            interval = _as_interval(fact.get("effect_interval", None))
            if interval is None:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_INTERVAL,
                        level="L1",
                        layer="state",
                        subject=fid,
                        detail=f"applicability_fact {fid} effect_interval is not a half-open [s,e)",
                    )
                )
                continue
            start, end = interval
            if end is not None and not start < end:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.INVALID_INTERVAL,
                        level="L1",
                        layer="state",
                        subject=fid,
                        detail=(
                            f"applicability_fact {fid} effect_interval [{start},{end}) "
                            f"is empty/inverted (start must be < end)"
                        ),
                    )
                )
                continue
            rail_key = (
                str(fact.get("work_id", "")),
                str(fact.get("address_id", "")),
                str(fact.get("branch_id", "")),
                str(fact.get("rail", "")),
            )
            by_rail.setdefault(rail_key, []).append(interval)
        for rail_key, intervals in by_rail.items():
            for i, a in enumerate(intervals):
                for b in intervals[i + 1 :]:
                    if _intervals_overlap(a, b):
                        violations.append(
                            TypedViolation(
                                code=ViolationCode.SINGLE_RAIL_OVERLAP,
                                level="L1",
                                layer="state",
                                subject=":".join(rail_key),
                                detail=(
                                    f"two simultaneous live versions on one rail {rail_key}: "
                                    f"{a} overlaps {b}"
                                ),
                            )
                        )

    def _l1_candidate_completeness(
        self,
        rows: Sequence[Mapping[str, JsonValue]],
        candidate_sets: Mapping[str, Mapping[str, JsonValue]],
        violations: list[TypedViolation],
    ) -> None:
        """L1.2 — structural candidate-set checks only.

        ``complete`` and ``completion_basis`` are producer assertions. A false
        assertion remains a structural inconsistency, but ``complete=True``
        does not prove population completeness without a committed candidate
        universe. The certification boundary remains NOT_COMPUTED until that
        universe is present and checked.
        """
        for row in rows:
            status = row.get("selection_status")
            if status in ("absent", "out_of_scope", "unsupported_profile"):
                continue
            cs_hash = row.get("candidate_set_hash")
            key = str(row.get("selection_key", "<unknown>"))
            if not isinstance(cs_hash, str):
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_INCOMPLETE,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=f"selection_row {key} (status={status}) carries no candidate_set_hash",
                    )
                )
                continue
            cs = candidate_sets.get(cs_hash)
            if cs is None:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_INCOMPLETE,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=(
                            f"selection_row {key} cites candidate_set_hash {cs_hash} "
                            f"which is not present in the state layer"
                        ),
                    )
                )
                continue
            if cs.get("complete") is not True:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_INCOMPLETE,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=(
                            f"candidate set for {key} carries complete!=true; "
                            "this is an assertion-consistency failure, while "
                            "complete=true would still require a committed "
                            "candidate universe to certify"
                        ),
                    )
                )
                continue
            # A SELECTED row must have its selected node_version among candidates.
            if status == "selected":
                selected = row.get("selected_node_version_id")
                candidates = cs.get("candidates")
                ids = self._candidate_ids(candidates)
                if isinstance(selected, str) and selected not in ids:
                    violations.append(
                        TypedViolation(
                            code=ViolationCode.CANDIDATE_INCOMPLETE,
                            level="L1",
                            layer="state",
                            subject=key,
                            detail=(
                                f"row {key} selected node_version {selected!r} is absent from "
                                f"its complete candidate set (phantom selection)"
                            ),
                        )
                    )

    @staticmethod
    def _candidate_ids(candidates: JsonValue) -> set[str]:
        ids: set[str] = set()
        if isinstance(candidates, (list, tuple)):
            for cand in candidates:
                if isinstance(cand, Mapping):
                    nv = cast(Mapping[str, JsonValue], cand).get("node_version_id")
                    if isinstance(nv, str):
                        ids.add(nv)
        return ids

    def _l1_candidate_fact_parity_rc0(
        self,
        rows: Sequence[Mapping[str, JsonValue]],
        facts: Sequence[Mapping[str, JsonValue]],
        candidate_sets: Mapping[str, Mapping[str, JsonValue]],
        profiles: Sequence[Mapping[str, JsonValue]],
        scope_predicates: Sequence[Mapping[str, JsonValue]],
        violations: list[TypedViolation],
    ) -> _CandidateParityBatchRC0:
        """Derive parity for one deliberately narrow selection lane.

        This does not prove a global fact/cell universe: deleting both a fact
        and its candidate and then re-rooting remains outside this local step.
        Its typed result can contribute to certification only after the
        separately reconstructed full population matches an out-of-pack trust
        anchor. It never changes integrity and never reads producer
        ``complete`` or candidate ``eligible``/``rejected_reason`` as
        authority; cached row outcome/evidence fields are checked only against
        the independently derived singleton fact.
        """
        governing_profile = next(
            profile
            for profile in v0_profiles()
            if profile.profile_id == PROFILE_GOVERNING_TEXT
        )
        expected_profile_body = governing_profile.to_canonical_dict()
        governing_profiles = [
            profile
            for profile in profiles
            if profile.get("profile_id") == PROFILE_GOVERNING_TEXT
        ]
        profile_is_pinned = (
            len(governing_profiles) == 1
            and dict(governing_profiles[0]) == expected_profile_body
        )

        total_scope = ScopePredicate(dimensions={})
        expected_scope_body = total_scope.to_canonical_dict()
        total_scope_is_pinned = (
            len(scope_predicates) == 1
            and dict(scope_predicates[0]) == expected_scope_body
        )
        members: list[SelectionCandidateUniverseMemberRC0] = []
        consumed_fact_ids: list[str] = []
        referenced_candidate_set_hashes: list[str] = []
        selected_address_ids: list[str] = []
        parity_status = _CandidateParityStatusRC0.VERIFIED

        for row in rows:
            row_subject = str(row.get("selection_key", "<unknown-row>"))
            cs_hash = row.get("candidate_set_hash")
            if not isinstance(cs_hash, str):
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    row_subject,
                    "selection row carries no candidate-set link",
                )
                continue
            candidate_set = candidate_sets.get(cs_hash)
            if candidate_set is None:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    row_subject,
                    "selection row cites a candidate set absent from the state layer",
                )
                continue
            if (
                candidate_set.get("completion_basis")
                != SELECTION_CELL_EXACT_FACT_RC0_RULE_ID
            ):
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                # Legacy keys are opaque and unverifiable, not failures, but
                # conservation requires an explicit disposition.
                self._candidate_parity_not_computed(
                    violations,
                    row_subject,
                    "candidate set has no RC0 cell/fact-parity marker",
                )
                continue
            subject = str(candidate_set.get("selection_key", cs_hash))
            referenced_candidate_set_hashes.append(cs_hash)

            if not profile_is_pinned:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "the exact pinned governing selection-profile body is not present once",
                )
                continue
            if not total_scope_is_pinned:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "the exact total-wildcard scope-predicate body is not present once",
                )
                continue
            if row.get("query_profile_id") != PROFILE_GOVERNING_TEXT:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "RC0 supports only the pinned governing-text query profile",
                )
                continue

            effect_interval = _as_interval(row.get("effect_interval"))
            account_interval = _as_interval(row.get("account_interval"))
            coordinate_fields = (
                row.get("work_id"),
                row.get("branch_id"),
                row.get("address_id"),
                row.get("scope_query_id"),
                row.get("source_policy_id"),
            )
            if (
                effect_interval is None
                or account_interval is None
                or not all(isinstance(value, str) for value in coordinate_fields)
            ):
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "selection-row coordinates are malformed",
                )
                continue
            work_id, branch_id, address_id, scope_query_id, source_policy_id = cast(
                tuple[str, str, str, str, str], coordinate_fields
            )
            if scope_query_id != total_scope.scope_predicate_id():
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "RC0 supports only the exact total-wildcard scope query",
                )
                continue

            cell_id = SelectionCellCoordinateRC0(
                work_id=work_id,
                query_profile_id=PROFILE_GOVERNING_TEXT,
                profile_content_id=governing_profile.profile_content_id(),
                branch_id=branch_id,
                address_id=address_id,
                scope_query_id=scope_query_id,
                effect_interval=effect_interval,
                account_interval=account_interval,
                source_policy_id=source_policy_id,
            ).cell_id()
            if candidate_set.get("selection_key") != cell_id:
                parity_status = _CandidateParityStatusRC0.MISMATCH
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_PARITY_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "marked candidate set carries a selection-cell id "
                            "different from the checker-recomputed query coordinate"
                        ),
                        expected=cell_id,
                        actual=str(candidate_set.get("selection_key")),
                    )
                )
                continue

            matching_facts = [
                fact
                for fact in facts
                if fact.get("work_id") == work_id
                and fact.get("branch_id") == branch_id
                and fact.get("address_id") == address_id
                and fact.get("scope_predicate_id") == scope_query_id
                and _as_interval(fact.get("effect_interval")) == effect_interval
                and _as_interval(fact.get("account_interval")) == account_interval
            ]
            if len(matching_facts) != 1:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "RC0 requires exactly one retained applicability fact at the exact cell",
                )
                continue
            fact = matching_facts[0]
            expected = self._candidate_projection_from_fact_rc0(fact)
            if expected is None:
                parity_status = self._candidate_parity_not_computed_status(
                    parity_status
                )
                self._candidate_parity_not_computed(
                    violations,
                    subject,
                    "fact is outside the permanent/fixed-date/no-residual RC0 lane",
                )
                continue

            actual_raw = candidate_set.get("candidates")
            actual = (
                [
                    projection
                    for item in actual_raw
                    if (
                        projection := self._candidate_projection_from_candidate_rc0(
                            item
                        )
                    )
                    is not None
                ]
                if isinstance(actual_raw, (list, tuple))
                else []
            )
            if not isinstance(actual_raw, (list, tuple)) or len(actual) != len(
                actual_raw
            ):
                actual = []
            if actual != [expected]:
                parity_status = _CandidateParityStatusRC0.MISMATCH
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_PARITY_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "candidate projection differs from the independently "
                            "retained exact-cell applicability fact (missing, surplus, "
                            "transplanted, or malformed candidate)"
                        ),
                    )
                )
                continue
            if (
                row.get("selection_status") != "selected"
                or row.get("selected_node_version_id") != expected.node_version_id
            ):
                parity_status = _CandidateParityStatusRC0.MISMATCH
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_PARITY_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "cached selection-row outcome differs from the "
                            "checker-derived singleton fact outcome; row status and "
                            "selected id were compared only after derivation"
                        ),
                    )
                )
                continue
            fact_id = applicability_fact_id_from_canonical_dict(fact)
            expected_decision_basis: dict[str, JsonValue] = {
                "selection_rule_id": PROFILE_GOVERNING_TEXT,
                "applicability_fact_refs": [fact_id],
                "transition_refs": [],
                "finding_refs": [],
            }
            decision_basis = row.get("decision_basis")
            if (
                not isinstance(decision_basis, Mapping)
                or dict(decision_basis) != expected_decision_basis
                or row.get("required_scope_dimensions") != []
                or row.get("block_reason") is not None
            ):
                parity_status = _CandidateParityStatusRC0.MISMATCH
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_PARITY_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "cached selection-row evidence/compatibility fields "
                            "differ from the checker-derived singleton fact: RC0 "
                            "requires the exact governing rule, sole fact ref, no "
                            "transition/finding refs, no missing-scope dimensions, "
                            "and no block reason"
                        ),
                    )
                )
                continue
            members.append(
                SelectionCandidateUniverseMemberRC0(
                    cell_id=cell_id,
                    fact_id=fact_id,
                    node_version_id=expected.node_version_id,
                    rail=expected.rail,
                    effect_interval=expected.effect_interval,
                    scope_predicate_id=expected.scope_predicate_id,
                )
            )
            consumed_fact_ids.append(fact_id)
            selected_address_ids.append(address_id)
            violations.append(
                TypedViolation(
                    code=ViolationCode.CANDIDATE_PARITY_VERIFIED,
                    level="L1-RC0",
                    layer="state",
                    subject=subject,
                    detail=(
                        "observation only: exact candidate projection matches one "
                        "retained applicability fact; this does not prove a global "
                        "cell/fact universe, certification, or replay authority"
                    ),
                )
            )
        return _CandidateParityBatchRC0(
            members=tuple(members),
            consumed_fact_ids=tuple(consumed_fact_ids),
            referenced_candidate_set_hashes=tuple(
                referenced_candidate_set_hashes
            ),
            selected_address_ids=tuple(sorted(set(selected_address_ids))),
            parity_status=parity_status,
        )

    @staticmethod
    def _candidate_parity_not_computed(
        violations: list[TypedViolation], subject: str, reason: str
    ) -> None:
        violations.append(
            TypedViolation(
                code=ViolationCode.CANDIDATE_PARITY_NOT_COMPUTED,
                level="L1-RC0",
                layer="state",
                subject=subject,
                detail=f"candidate/fact parity not computed: {reason}",
            )
        )

    @staticmethod
    def _candidate_parity_not_computed_status(
        current: _CandidateParityStatusRC0,
    ) -> _CandidateParityStatusRC0:
        return (
            current
            if current is _CandidateParityStatusRC0.MISMATCH
            else _CandidateParityStatusRC0.NOT_COMPUTED
        )

    def _l1_candidate_universe_rc0(
        self,
        *,
        parity_batch: _CandidateParityBatchRC0,
        facts: Sequence[Mapping[str, JsonValue]],
        candidate_sets: Mapping[str, Mapping[str, JsonValue]],
        profile_object_hashes: Sequence[str],
        manifest_roots: Mapping[str, str],
        violations: list[TypedViolation],
    ) -> SelectionUniverseVerificationResultRC0:
        """Verify a pinned exact-cell population without activating certification."""

        subject = SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0
        all_fact_ids = tuple(
            applicability_fact_id_from_canonical_dict(fact) for fact in facts
        )
        exact_population_owned = (
            bool(parity_batch.members)
            and parity_batch.parity_status is _CandidateParityStatusRC0.VERIFIED
            and sorted(parity_batch.consumed_fact_ids) == sorted(all_fact_ids)
            and len(set(parity_batch.consumed_fact_ids))
            == len(parity_batch.consumed_fact_ids)
            and set(parity_batch.referenced_candidate_set_hashes)
            == set(candidate_sets)
            and len(parity_batch.referenced_candidate_set_hashes)
            == len(candidate_sets)
        )
        if not exact_population_owned:
            if (
                parity_batch.parity_status
                is _CandidateParityStatusRC0.MISMATCH
            ):
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_UNIVERSE_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "selection candidate universe contains a "
                            "checker-derived fact/candidate/row contradiction"
                        ),
                    )
                )
                return self._selection_universe_result(
                    SelectionUniverseVerificationStatusRC0.MISMATCH,
                    SelectionUniverseVerificationCodeRC0.POPULATION_MISMATCH,
                    "fact/candidate/row parity contradiction prevents exact "
                    "population ownership",
                )
            if (
                parity_batch.members
                and parity_batch.parity_status
                is _CandidateParityStatusRC0.VERIFIED
            ):
                violations.append(
                    TypedViolation(
                        code=ViolationCode.CANDIDATE_UNIVERSE_MISMATCH,
                        level="L1-RC0",
                        layer="state",
                        subject=subject,
                        detail=(
                            "verified cells do not exactly own the full fact and "
                            "candidate-set domains"
                        ),
                    )
                )
                return self._selection_universe_result(
                    SelectionUniverseVerificationStatusRC0.MISMATCH,
                    SelectionUniverseVerificationCodeRC0.POPULATION_MISMATCH,
                    "verified cell domains differ from retained fact/set domains",
                )
            return self._candidate_universe_not_computed(
                violations,
                "RC0 does not own a non-empty exact one-row/one-set/one-fact "
                "population with equal domains",
                SelectionUniverseVerificationCodeRC0.UNSUPPORTED_LANE,
            )

        try:
            recomputed = build_selection_candidate_universe_root_rc0(
                parity_batch.members
            )
        except ValueError as exc:
            violations.append(
                TypedViolation(
                    code=ViolationCode.CANDIDATE_UNIVERSE_MISMATCH,
                    level="L1-RC0",
                    layer="state",
                    subject=subject,
                    detail=(
                        "candidate-universe population cannot form a unique cell "
                        f"map: {exc}"
                    ),
                )
            )
            return self._selection_universe_result(
                SelectionUniverseVerificationStatusRC0.MISMATCH,
                SelectionUniverseVerificationCodeRC0.POPULATION_MISMATCH,
                f"candidate universe cannot form a unique cell map: {exc}",
            )

        declared = manifest_roots.get(subject)
        if declared is None:
            return self._candidate_universe_not_computed(
                violations,
                "manifest omits the private RC0 candidate-universe declaration",
                SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
                derived_root=recomputed,
            )
        if declared != recomputed:
            violations.append(
                TypedViolation(
                    code=ViolationCode.CANDIDATE_UNIVERSE_MISMATCH,
                    level="L1-RC0",
                    layer="manifest",
                    subject=subject,
                    detail=(
                        "manifest candidate-universe declaration differs from the "
                        "checker-recomputed exact fact population"
                    ),
                    expected=recomputed,
                    actual=declared,
                )
            )
            return self._selection_universe_result(
                SelectionUniverseVerificationStatusRC0.MISMATCH,
                SelectionUniverseVerificationCodeRC0.DECLARATION_MISMATCH,
                "manifest candidate-universe root differs from recomputation",
                derived_root=recomputed,
            )

        anchor = self.selection_completeness_trust_anchor
        if anchor is None:
            return self._candidate_universe_not_computed(
                violations,
                "checker-local selection-completeness trust anchor is absent; "
                "the matching pack root remains an author declaration",
                SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
                derived_root=recomputed,
            )
        if (
            anchor.derivation_rule_id
            != SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0
        ):
            return self._candidate_universe_anchor_mismatch(
                violations,
                "checker-local anchor names a different derivation rule",
                recomputed,
            )

        selection_profile_root = set_root(
            "selection_profile", profile_object_hashes
        )
        if anchor.expected_selection_profile_root != selection_profile_root:
            return self._candidate_universe_anchor_mismatch(
                violations,
                "checker-local anchor selection-profile root differs from the "
                "committed profile population",
                recomputed,
            )
        source_bundle_root = manifest_roots.get("source_bundle_root")
        if (
            source_bundle_root is None
            or anchor.expected_source_bundle_root != source_bundle_root
        ):
            return self._candidate_universe_anchor_mismatch(
                violations,
                "checker-local anchor source-bundle root differs from the "
                "committed source scope",
                recomputed,
            )
        if anchor.expected_universe_root != recomputed:
            return self._candidate_universe_anchor_mismatch(
                violations,
                "checker-local expected universe root differs from the "
                "checker-recomputed population",
                recomputed,
            )

        violations.append(
            TypedViolation(
                code=ViolationCode.CANDIDATE_UNIVERSE_VERIFIED,
                level="L1-RC0",
                layer="state",
                subject=subject,
                detail=(
                    "observation only: the exact fact-bearing candidate-cell "
                    "population matches the manifest declaration and an out-of-pack "
                    "checker anchor; clean/qualified certification remains disabled"
                ),
                expected=anchor.expected_universe_root,
                actual=recomputed,
            )
        )
        return SelectionUniverseVerificationResultRC0(
            selection_universe_status=(
                SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
            ),
            derived_universe_root=recomputed,
            derivation_rule_id=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            issues=(),
            checker_derived_selected_address_ids=(
                parity_batch.selected_address_ids
            ),
        )

    @classmethod
    def _candidate_universe_not_computed(
        cls,
        violations: list[TypedViolation],
        reason: str,
        code: SelectionUniverseVerificationCodeRC0,
        *,
        derived_root: str | None = None,
    ) -> SelectionUniverseVerificationResultRC0:
        violations.append(
            TypedViolation(
                code=ViolationCode.CANDIDATE_UNIVERSE_NOT_COMPUTED,
                level="L1-RC0",
                layer="state",
                subject=SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
                detail=f"selection candidate universe not computed: {reason}",
            )
        )
        return cls._selection_universe_result(
            SelectionUniverseVerificationStatusRC0.NOT_COMPUTED,
            code,
            reason,
            derived_root=derived_root,
        )

    @classmethod
    def _candidate_universe_anchor_mismatch(
        cls,
        violations: list[TypedViolation],
        reason: str,
        derived_root: str,
    ) -> SelectionUniverseVerificationResultRC0:
        violations.append(
            TypedViolation(
                code=ViolationCode.CANDIDATE_UNIVERSE_MISMATCH,
                level="L1-RC0",
                layer="state",
                subject=SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
                detail=f"selection candidate universe anchor mismatch: {reason}",
            )
        )
        return cls._selection_universe_result(
            SelectionUniverseVerificationStatusRC0.MISMATCH,
            SelectionUniverseVerificationCodeRC0.TRUST_ANCHOR_MISMATCH,
            reason,
            derived_root=derived_root,
        )

    @staticmethod
    def _selection_universe_result(
        selection_universe_status: SelectionUniverseVerificationStatusRC0,
        code: SelectionUniverseVerificationCodeRC0,
        detail: str,
        *,
        derived_root: str | None = None,
    ) -> SelectionUniverseVerificationResultRC0:
        return SelectionUniverseVerificationResultRC0(
            selection_universe_status=selection_universe_status,
            derived_universe_root=derived_root,
            derivation_rule_id=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            issues=(
                SelectionUniverseVerificationIssueRC0(
                    code=code,
                    subject=SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
                    detail=detail,
                ),
            ),
        )

    @staticmethod
    def _candidate_projection_from_fact_rc0(
        fact: Mapping[str, JsonValue],
    ) -> _CandidateProjectionRC0 | None:
        node_version_id = fact.get("node_version_id")
        rail = fact.get("rail")
        effect_interval = _as_interval(fact.get("effect_interval"))
        temporal_basis = fact.get("temporal_basis")
        scope_predicate_id = fact.get("scope_predicate_id")
        residual_refs = fact.get("residual_refs")
        typed_temporal_basis = (
            cast(Mapping[str, JsonValue], temporal_basis)
            if isinstance(temporal_basis, Mapping)
            else None
        )
        if (
            not isinstance(node_version_id, str)
            or rail != "permanent"
            or effect_interval is None
            or not isinstance(scope_predicate_id, str)
            or fact.get("precedence_class") != "same_rail_latest"
            or typed_temporal_basis is None
            or typed_temporal_basis.get("kind") != "fixed_date"
            or typed_temporal_basis.get("event_refs") != []
            or typed_temporal_basis.get("finding_refs") != []
            or residual_refs != []
        ):
            return None
        return _CandidateProjectionRC0(
            node_version_id=node_version_id,
            rail=cast(str, rail),
            effect_interval=effect_interval,
            scope_predicate_id=scope_predicate_id,
        )

    @staticmethod
    def _candidate_projection_from_candidate_rc0(
        candidate: JsonValue,
    ) -> _CandidateProjectionRC0 | None:
        if not isinstance(candidate, Mapping):
            return None
        typed = cast(Mapping[str, JsonValue], candidate)
        node_version_id = typed.get("node_version_id")
        rail = typed.get("rail")
        effect_interval = _as_interval(typed.get("effect_interval"))
        scope_predicate_id = typed.get("scope_predicate_id")
        if (
            not isinstance(node_version_id, str)
            or not isinstance(rail, str)
            or effect_interval is None
            or not isinstance(scope_predicate_id, str)
        ):
            return None
        return _CandidateProjectionRC0(
            node_version_id=node_version_id,
            rail=rail,
            effect_interval=effect_interval,
            scope_predicate_id=scope_predicate_id,
        )

    def _l1_scope_marking(
        self,
        rows: Sequence[Mapping[str, JsonValue]],
        candidate_sets: Mapping[str, Mapping[str, JsonValue]],
        violations: list[TypedViolation],
    ) -> None:
        """L1.4 — ambiguous_missing_scope correctly marked (both directions).

        A row marked ``ambiguous_missing_scope`` MUST have a witnessing
        scope-divergent eligible candidate pair (N-dimensional intersection,
        contract §3 L1.4 / RESOLVED cross-check): conflict requires ALL
        dimensions to overlap; an ``unsupported`` scope dim short-circuits to
        ``ambiguous_missing_scope`` (never ``blocked``).
        """
        for row in rows:
            if row.get("selection_status") != "ambiguous_missing_scope":
                continue
            key = str(row.get("selection_key", "<unknown>"))
            cs_hash = row.get("candidate_set_hash")
            cs = candidate_sets.get(cs_hash) if isinstance(cs_hash, str) else None
            if cs is None or not self._has_scope_divergent_pair(cs):
                violations.append(
                    TypedViolation(
                        code=ViolationCode.SCOPE_AMBIGUITY_UNWITNESSED,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=(
                            f"row {key} is ambiguous_missing_scope but has no witnessing "
                            f"scope-divergent eligible candidate pair"
                        ),
                    )
                )

    @staticmethod
    def _has_scope_divergent_pair(cs: Mapping[str, JsonValue]) -> bool:
        """Two eligible candidates with DIFFERENT scope_predicate_id (witness)."""
        seen: set[str] = set()
        candidates = cs.get("candidates")
        if not isinstance(candidates, (list, tuple)):
            return False
        for cand in candidates:
            if not isinstance(cand, Mapping):
                continue
            typed = cast(Mapping[str, JsonValue], cand)
            if typed.get("eligible") is not True:
                continue
            spid = typed.get("scope_predicate_id")
            if isinstance(spid, str):
                seen.add(spid)
        return len(seen) >= 2

    def _l1_blocked_cite(
        self,
        rows: Sequence[Mapping[str, JsonValue]],
        residuals: Sequence[Mapping[str, JsonValue]],
        violations: list[TypedViolation],
    ) -> None:
        """L1.5 — a blocked assertion cites a residual fact of the same kind.

        This is referential consistency only. A carried ``blocking=True`` is
        required to make the row's own assertion internally coherent, but it
        cannot control certification; that requires an independently
        recomputed disposition under pinned policy.
        """
        blocking_kinds = {
            str(r.get("kind"))
            for r in residuals
            if r.get("blocking") is True and isinstance(r.get("kind"), str)
        }
        for row in rows:
            if row.get("selection_status") != "blocked":
                continue
            key = str(row.get("selection_key", "<unknown>"))
            reason = row.get("block_reason")
            if not isinstance(reason, str) or not reason:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.BLOCKED_ROW_UNCITED,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=f"row {key} status=blocked but carries no block_reason",
                    )
                )
                continue
            if reason not in blocking_kinds:
                violations.append(
                    TypedViolation(
                        code=ViolationCode.BLOCKED_ROW_UNCITED,
                        level="L1",
                        layer="state",
                        subject=key,
                        detail=(
                            f"row {key} status=blocked with block_reason {reason!r} but no "
                            f"carried blocking residual assertion of that kind is present"
                        ),
                    )
                )

    def _l1_no_selected_overlap(
        self, rows: Sequence[Mapping[str, JsonValue]], violations: list[TypedViolation]
    ) -> bool:
        """L1.6 — no two SELECTED rows overlap for one selection key.

        Group by ``(work_id, address_id, branch_id, query_profile_id,
        scope_query_id)``; within a group the effect_intervals of ``selected``
        rows must be pairwise disjoint. Returns True if any overlap fired.
        """
        groups: dict[
            tuple[str, str, str, str, str], list[tuple[str, tuple[str, str | None]]]
        ] = {}
        for row in rows:
            if row.get("selection_status") != "selected":
                continue
            interval = _as_interval(row.get("effect_interval", None))
            if interval is None:
                continue
            group_key = (
                str(row.get("work_id", "")),
                str(row.get("address_id", "")),
                str(row.get("branch_id", "")),
                str(row.get("query_profile_id", "")),
                str(row.get("scope_query_id", "")),
            )
            key = str(row.get("selection_key", "<unknown>"))
            groups.setdefault(group_key, []).append((key, interval))
        fired = False
        for group_key, members in groups.items():
            for i, (key_a, a) in enumerate(members):
                for key_b, b in members[i + 1 :]:
                    if _intervals_overlap(a, b):
                        fired = True
                        violations.append(
                            TypedViolation(
                                code=ViolationCode.INVALID_SELECTION_OVERLAP,
                                level="L1",
                                layer="state",
                                subject=":".join(group_key),
                                detail=(
                                    f"two SELECTED rows overlap on one selection key "
                                    f"{group_key}: {key_a} {a} ∩ {key_b} {b}"
                                ),
                            )
                        )
        return fired

    # -- source availability + certification fold (contract §2 L0.1 / §3 L1.7) #

    def _check_source_availability(
        self, pack: Pack, violations: list[TypedViolation]
    ) -> CertificationVerdict | None:
        """Audit mode: every audited source ref must be offline-available.

        Returns ``UNCHECKABLE_DIGEST_ONLY`` / ``UNCHECKABLE_MISSING_ARTIFACTS``
        when a required source is digest-only / lost (NEVER ``INVALID``); ``None``
        when all good (or browse mode, which never requires source bytes).
        """
        if self.mode is not CheckMode.AUDIT:
            return None
        worst: CertificationVerdict | None = None
        for ref in pack.audited_source_refs:
            avail = pack.source_availability.get(ref, SourceAvailability.unknown)
            if avail in _AVAILABLE_OFFLINE:
                continue
            if avail == SourceAvailability.lost:
                cert = CertificationVerdict.UNCHECKABLE_MISSING_ARTIFACTS
            elif avail in _DIGEST_ONLY_OFFLINE:
                cert = CertificationVerdict.UNCHECKABLE_DIGEST_ONLY
            else:
                cert = CertificationVerdict.UNCHECKABLE_DIGEST_ONLY
            violations.append(
                TypedViolation(
                    code=ViolationCode.UNCHECKABLE_MISSING_SOURCE,
                    level="L0",
                    layer="base",
                    subject=ref,
                    detail=(
                        f"audited source ref {ref} is {avail!r} offline "
                        f"(uncheckable, never invalid — design §3.4/§12)"
                    ),
                )
            )
            if worst is None or _CERT_RANK[cert] < _CERT_RANK[worst]:
                worst = cert
        return worst

    def _fold_certification(
        self,
        pack: Pack,
        violations: list[TypedViolation],
        source_verdict: CertificationVerdict | None,
        selection_universe_result: SelectionUniverseVerificationResultRC0,
    ) -> CertificationVerdict:
        """L1.7 — refuse certification without independently checkable inputs.

        Legacy selection rows, candidate sets, and residuals carry producer
        assertions (``selection_status``, ``complete``, ``blocking``). Hash integrity
        proves only that those assertions were transported unchanged. Until a
        committed registry/policy/fact/disposition/universe proof is available
        and its fact population matches the checker-local trust anchor, none
        may control the certification axis.
        """
        if self.certification_trust_anchor is None:
            violations.append(
                TypedViolation(
                    code=ViolationCode.CERTIFICATION_INPUTS_MISSING,
                    level="CERT",
                    layer="cert",
                    subject=pack.manifest.pack_id(),
                    detail=(
                        "certification not computed: no checker-local policy trust "
                        "anchor or independently checkable residual/candidate proof "
                        "inputs; author-carried status fields were ignored"
                    ),
                )
            )
            return source_verdict or CertificationVerdict.NOT_COMPUTED

        proof = pack.layers.get("proof")
        residual_result = verify_residual_dispositions(
            proof_rows=proof.rows if proof is not None else (),
            manifest_roots=pack.manifest.roots,
            trust_anchor=self.certification_trust_anchor,
            available_origin_refs=self._committed_residual_origin_refs(pack),
        )
        for issue in residual_result.issues:
            if issue.code is ResidualVerificationCodeRC0.INPUT_MISSING:
                code = ViolationCode.CERTIFICATION_PROOF_INPUTS_MISSING
            elif issue.code is ResidualVerificationCodeRC0.TRUST_ANCHOR_MISMATCH:
                code = ViolationCode.CERTIFICATION_POLICY_UNTRUSTED
            else:
                code = ViolationCode.CERTIFICATION_PROOF_INVALID
            violations.append(
                TypedViolation(
                    code=code,
                    level="CERT",
                    layer="proof",
                    subject=issue.subject,
                    detail=f"{issue.code.value}: {issue.detail}",
                )
            )
        if source_verdict is not None:
            return source_verdict
        if (
            residual_result.verification_status
            is ResidualVerificationStatusRC0.VERIFIED_BLOCKED
        ):
            return CertificationVerdict.VALID_BLOCKED

        # Independently verified residual and selection populations are
        # necessary inputs, but their composition deliberately stops at an
        # activation-deferred receipt rather than clean/qualified authority.
        if (
            residual_result.verification_status
            is ResidualVerificationStatusRC0.VERIFIED_NO_BLOCKER
        ):
            if (
                selection_universe_result.selection_universe_status
                is not SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
            ):
                selection_issue = (
                    selection_universe_result.issues[0]
                    if selection_universe_result.issues
                    else None
                )
                violations.append(
                    TypedViolation(
                        code=(
                            ViolationCode.CERTIFICATION_PROOF_INVALID
                            if (
                                selection_universe_result.selection_universe_status
                                is SelectionUniverseVerificationStatusRC0.MISMATCH
                            )
                            else ViolationCode.CERTIFICATION_INPUTS_MISSING
                        ),
                        level="CERT",
                        layer="state",
                        subject=SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
                        detail=(
                            "residual universe verified without a blocker, but "
                            "selection-candidate completeness is not independently "
                            "verified"
                            + (
                                f": {selection_issue.code.value}: "
                                f"{selection_issue.detail}"
                                if selection_issue is not None
                                else ""
                            )
                        ),
                    )
                )
                return CertificationVerdict.NOT_COMPUTED
            violations.append(
                TypedViolation(
                    code=ViolationCode.CERTIFICATION_ACTIVATION_DEFERRED,
                    level="CERT",
                    layer="cert",
                    subject=pack.manifest.pack_id(),
                    detail=(
                        "residual disposition and exact selection-candidate "
                        "universe components both verified, but positive "
                        "clean/qualified certification remains deliberately "
                        "deferred pending owner-ratified activation semantics"
                    ),
                )
            )
        return CertificationVerdict.NOT_COMPUTED

    @staticmethod
    def _committed_residual_origin_refs(pack: Pack) -> frozenset[str]:
        """Object hashes of typed source-plane rows already sealed by L0."""

        refs: set[str] = set()
        for layer in pack.layers.values():
            for row in layer.rows:
                body = _row_object(row)
                if (
                    body is None
                    or body.get("schema") not in _RESIDUAL_ORIGIN_SCHEMAS
                ):
                    continue
                object_hash = row.get("object_hash")
                if isinstance(object_hash, str):
                    refs.add(object_hash)
        return frozenset(refs)


# Integrity precedence rank (lower = dominant, contract §1.1). Clean states get
# the highest numbers so any INVALID_* dominates them.
_INTEGRITY_RANK: dict[IntegrityVerdict, int] = {
    IntegrityVerdict.INVALID_HASH: 1,
    IntegrityVerdict.INVALID_ROOT: 2,
    IntegrityVerdict.INVALID_MISSING_OBJECT: 3,
    IntegrityVerdict.INVALID_SELECTION_UNIVERSE: 4,
    IntegrityVerdict.INVALID_SELECTION_OVERLAP: 5,
    IntegrityVerdict.INVALID_EDGE_AUTHORITY: 6,
    IntegrityVerdict.INVALID_ATTESTATION_WIRE: 6,
    IntegrityVerdict.UNSUPPORTED_SCHEMA: 7,
    IntegrityVerdict.UNCHECKABLE_MISSING_SOURCE: 8,
    IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS: 10,
    IntegrityVerdict.VALID: 11,
}

# Certification precedence rank (lower = more dominant / more specific).
_CERT_RANK: dict[CertificationVerdict, int] = {
    CertificationVerdict.VALID_BLOCKED: 1,
    CertificationVerdict.UNCHECKABLE_MISSING_ARTIFACTS: 2,
    CertificationVerdict.UNCHECKABLE_DIGEST_ONLY: 3,
    CertificationVerdict.VALID_QUALIFIED: 4,
    CertificationVerdict.VALID_CLEAN: 5,
    CertificationVerdict.NOT_COMPUTED: 6,
}


def check_pack(
    pack: Pack,
    mode: CheckMode = CheckMode.BROWSE,
    level: CheckLevel = CheckLevel.L0_L1,
) -> CheckerVerdict:
    """Convenience: construct a :class:`Checker` and run it (contract §6.1)."""
    return Checker(mode=mode, level=level).check(pack)
