"""Typed derivation-edge classification for Finnish works — four DISTINCT kinds.

The motivating honesty rule:

    "deduplication is not authority; shared bytes do not prove shared legal
    origin."

When one piece of Finnish legal text relates to another, that relationship is
NOT a single thing. There are at least four *categorically different* ways two
provisions can be related, and the substrate relation-edge algebra
(``lawvm.legal_relation_edge.v0``) already types them on different authority
planes. They must NEVER be conflated:

* **textual** (:data:`DerivationKind.TEXTUAL`) — shared / copied WORDING. Two
  provisions reproduce the same bytes (after NFC normalization), reproducible by
  a deterministic edit-script replay. This is the ONLY kind a byte comparison
  can establish, and it establishes ONLY shared wording — it says *nothing*
  about which provision is the legal ancestor, whether one was modelled on the
  other, or whether either conforms to anything. The bounded output is an
  evidence-plane ``verified_textual_derivation`` relation backed by a separate
  ``DeltaVerificationAssessment``; it carries no replay permission.

* **model_code** (:data:`DerivationKind.MODEL_CODE`) — one provision MODELLED on
  another (a template/model-code kinship). This is a claim about LINEAGE, and
  lineage is *not* computable from bytes alone — two acts can share text by
  coincidence, by common upstream source, or by genuine modelling, and bytes
  cannot tell them apart. Therefore model-code kinship is, by default, a
  ``kinship`` edge on the ``overlay`` plane (``induced_similarity``,
  ``effect_execution_authorization=false``): a *discovery-only resemblance*, explicitly
  typed-UNKNOWN as to legal lineage. We never upgrade shared bytes to a lineage
  claim without external authority.

* **conformance** (:data:`DerivationKind.CONFORMANCE`) — an act CONFORMS to / is
  the national transposition of an EU directive. Conformance is an external
  legal assessment we do not perform. The honest posture is a single
  ``conformance_assessment`` edge that records the ABSENCE of an assessment
  (``overlay`` plane, ``external_assessment``, ``status=open``) — paired with the
  act's own ``source_claimed_transposition`` evidence edge when it declares it.

* **citation** (:data:`DerivationKind.CITATION`) — the text POINTS AT a target
  (a cross-reference). Source-anchored evidence, never legal state: ``citation``
  on the ``surface`` plane.

The classifier here is a FINLAND-LAYER projection. It does NOT live in, and does
NOT modify, ``lawvm.substrate`` source — it only *imports* the substrate
relation-edge constructors (``build_relation_edge`` / ``edge_authority_violation``
/ the ``RelationKind`` etc. enums) read-only, exactly the way a jurisdiction
adapter is meant to feed the universal edge algebra. The substrate already has a
US-municipal model-code ladder (``substrate.model_code_derivation``); that ladder
is *not* wired into the Finnish export path and is hard-coded to Ohio-Revised-Code
conventions (``(ORC 4511.21)`` cites, Walter-Drane skeletons). This module is the
Finnish-layer counterpart, built from FI provision text + FI reference / EU
transposition extraction, with the SAME four-way non-conflation discipline.

HONESTY BOUNDARY (what is computed vs. not):

* ``textual``  — COMPUTED from bytes only (NFC + deterministic edit-script replay
  + a copy-coverage gate). An evidence-plane derivation relation is emitted ONLY
  when an independent checker reproduces the target byte-for-byte and the target
  is substantially the source's bytes. Otherwise a ``kinship`` resemblance edge
  + a typed residual — never a fabricated lineage claim or mutation permit.
* ``model_code`` — NOT decidable from bytes. Emitted as a ``kinship`` edge whose
  ``effective_scope`` carries ``lineage_decided=False`` and
  ``lineage_basis="bytes_only_not_lineage"``: a structurally-honest
  typed-UNKNOWN, never a guessed ancestry.
* ``conformance`` — NOT assessed here. The ``conformance_assessment`` edge is the
  ABSENCE marker (``status=open``); the directive binding is taken verbatim from
  the act's own declaration (``source_claimed_transposition``), with the binding
  status (resolved / ambiguous / statute_only) carried through unchanged.
* ``citation`` — COMPUTED structurally from the citing text's pointer; the target
  identity is registry-resolved or source-asserted, never invented.
"""

from __future__ import annotations

import difflib
import enum
import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.relation_edge import (
    AuthorityPlane,
    DeltaVerificationAssessment,
    DeltaVerificationStatus,
    DeltaVerificationWitness,
    EdgeStatus,
    DerivationEvidenceRelation,
    RelationKind,
    TargetSetSemantics,
    VerificationLevel,
    DerivationResidualProtocol,
    _make_verified_delta_assessment,
    _register_delta_producer,
    build_relation_edge,
    edge_authority_violation,
)
from lawvm.substrate.roots import leaf_hash

# --------------------------------------------------------------------------- #
# The four kinds — the non-conflation taxonomy.                               #
# --------------------------------------------------------------------------- #


class DerivationKind(enum.Enum):
    """The four categorically-distinct ways one FI provision relates to another.

    These are NOT interchangeable. A byte match establishes ``TEXTUAL`` only; it
    does not license ``MODEL_CODE`` (lineage), ``CONFORMANCE`` (EU transposition),
    or ``CITATION`` (a pointer). Each maps to a different substrate
    :class:`RelationKind` on a different authority plane.
    """

    TEXTUAL = "textual"
    """Shared / copied WORDING — byte-reproducible. The only byte-decidable kind.
    Says nothing about lineage, conformance, or citation."""

    MODEL_CODE = "model_code"
    """One provision MODELLED on another (template kinship). LINEAGE — not
    decidable from bytes; emitted as a typed-UNKNOWN resemblance."""

    CONFORMANCE = "conformance"
    """An act CONFORMS to / transposes an EU directive. External legal assessment
    we do NOT perform; emitted as an absence-of-assessment marker."""

    CITATION = "citation"
    """The text POINTS AT a target (a cross-reference). Source-anchored evidence,
    never legal state."""


# The fraction of the TARGET bytes that must come verbatim from the SOURCE for a
# textual match to count as a genuine copy (rather than a coincidental overlap of
# boilerplate). Mirrors substrate.model_code_derivation's coverage gate so the FI
# and US ladders share the same evidence threshold.
TEXTUAL_COPY_COVERAGE_MIN = 0.80


# --------------------------------------------------------------------------- #
# Provenance + residual records.                                              #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class DerivationResidual:
    """A typed, self-evidencing residual — a relationship that did NOT earn its
    strong edge (e.g. a textual candidate whose replay was not byte-identical, so
    it is owned as a resemblance, never as a fabricated derivation)."""

    kind: str
    detail: str

    def to_json(self) -> dict[str, JsonValue]:
        return {"kind": self.kind, "detail": nfc(self.detail)}


@dataclass(slots=True)
class DerivationEdgeSet:
    """The DISTINCT typed edges produced for a set of FI relationships.

    Each list holds ``lawvm.legal_relation_edge.v0`` bodies of exactly one
    :class:`DerivationKind`. They are kept SEPARATE by construction so a consumer
    physically cannot read a textual match as a lineage / conformance / citation
    claim — the non-conflation is structural, not a convention.
    """

    textual: list[dict[str, JsonValue]] = field(default_factory=list)
    model_code: list[dict[str, JsonValue]] = field(default_factory=list)
    conformance: list[dict[str, JsonValue]] = field(default_factory=list)
    citation: list[dict[str, JsonValue]] = field(default_factory=list)
    residuals: list[DerivationResidualProtocol] = field(default_factory=list)
    assessments: list[DeltaVerificationAssessment] = field(default_factory=list)
    relations: list[DerivationEvidenceRelation] = field(default_factory=list)

    def all_edges(self) -> list[dict[str, JsonValue]]:
        """All edges, kind-grouped order (textual, model_code, conformance, cite)."""
        return [*self.textual, *self.model_code, *self.conformance, *self.citation]

    def kind_of(self, _edge: dict[str, JsonValue]) -> DerivationKind:
        """Return the :class:`DerivationKind` an emitted edge belongs to.

        Derived purely from the substrate ``relation_kind`` + authority posture —
        the same byte that a consumer reads — so the taxonomy round-trips."""
        edge = _edge
        rk = edge.get("relation_kind")
        plane = edge.get("authority_plane")
        if rk == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value:
            return DerivationKind.TEXTUAL
        if rk == RelationKind.KINSHIP.value:
            return DerivationKind.MODEL_CODE
        if rk in (
            RelationKind.CONFORMANCE_ASSESSMENT.value,
            RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value,
            RelationKind.TIMELINESS_FACT.value,
        ):
            return DerivationKind.CONFORMANCE
        if rk == RelationKind.CITATION.value:
            return DerivationKind.CITATION
        raise ValueError(
            f"edge relation_kind={rk!r} (plane={plane!r}) is not a "
            f"derivation-edge kind this classifier emits"
        )


# --------------------------------------------------------------------------- #
# Provision model + deterministic edit-script replay (the textual core).      #
# --------------------------------------------------------------------------- #


def _collapse_ws(text: str) -> str:
    """Collapse all runs of whitespace to a single space and strip the ends.

    Deterministic + bounded (``str.split`` over Unicode whitespace) — no regex,
    so this semantic-plane module carries no raw ``re.compile`` smell."""
    return " ".join(text.split())


@dataclass(frozen=True, slots=True)
class FiProvision:
    """One addressable Finnish provision (e.g. ``2 §`` of an act).

    ``work_id`` is the act's stable engine id; ``address`` is the section/pykälä
    address (the join key with the related work); ``text`` is the provision body
    (raw, NFC applied on read). Bodies are compared as bytes — no semantic
    interpretation — because the textual kind is, by definition, byte-only.

    ``header`` is the provision's heading line (e.g. ``2 § Soveltamisala``). It
    drives ONLY the model-code resemblance key (:meth:`title_skeleton`) — two
    same-titled provisions *resemble* each other regardless of body. Defaults to
    the address so a header-less provision still has a stable skeleton.
    """

    work_id: str
    address: str
    text: str
    header: str = ""

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id or "#" in self.work_id:
            raise ValueError(
                "DERIVATION_ENDPOINT_WORK_ID_INVALID: work_id must be non-empty "
                "and cannot contain the provision-ref separator '#'")
        if type(self.address) is not str or not self.address or "#" in self.address:
            raise ValueError(
                "DERIVATION_ENDPOINT_ADDRESS_INVALID: address must be non-empty "
                "and cannot contain the provision-ref separator '#'")
        if type(self.text) is not str or type(self.header) is not str:
            raise TypeError("DERIVATION_ENDPOINT_TEXT_INVALID: provision text must be str")

    @property
    def normalized_text(self) -> str:
        """NFC-normalized provision text — the byte string a textual edge matches.

        NFC only: we do NOT collapse whitespace or case here, because a
        ``verified_textual_derivation`` reproduces the target BYTE-FOR-BYTE; any
        whitespace difference is a real, replay-checkable delta, not erased."""
        return nfc(self.text)

    def ref(self) -> str:
        """A content-addressable provision ref ``fi-provision:<work>#<address>``."""
        return f"fi-provision:{self.work_id}#{self.address}"

    def value_root(self) -> str:
        """Return this bounded family's immutable provision-value root.

        The root binds the provision reference and NFC text bytes.  It is a
        value root for this exact endpoint, not a whole-statute snapshot,
        cross-snapshot continuity, public identity, or replay permit.
        """
        return leaf_hash(
            "fi_derivation_provision_value",
            {"provision_ref": self.ref(), "text_hash": _text_hash(self.normalized_text)},
        )

    def title_skeleton(self) -> str:
        """Whitespace-collapsed, case-folded HEADING — the kinship resemblance key.

        Used ONLY for the model-code resemblance tier: two provisions whose
        normalized headings match *resemble* each other (a same-titled section is
        a model-code candidate). This is a weaker signal than a byte match and
        NEVER licenses a lineage claim. The address is included so two acts'
        identically-titled ``2 § Soveltamisala`` share a skeleton even when their
        bodies diverge entirely."""
        head = self.header or self.address
        return _collapse_ws(nfc(head)).casefold()


_OP_COPY = "copy"
_OP_INSERT = "insert"
_DOMAIN_EDIT_SCRIPT = "fi_derivation_edit_script"
_DOMAIN_TEXT = "fi_derivation_text"


def _text_hash(text: str) -> str:
    return leaf_hash(_DOMAIN_TEXT, {"text": text})


def _safe_script_commitment(script: EditScript) -> str:
    """Keep malformed candidate ids typed when assessment hashing fails."""
    try:
        value = script.edit_script_id
    except AttributeError:
        return "unavailable:edit_script_id"
    return value if isinstance(value, str) and value else "unavailable:edit_script_id"


def _checked_replay_witness(
    *,
    source: FiProvision,
    target: FiProvision,
    source_text: str,
    target_text: str,
    script: EditScript,
) -> DeltaVerificationWitness:
    """Construct a witness only after this producer checks its concrete delta.

    The seam deliberately accepts immutable endpoint carriers plus the candidate
    edit script, not caller-supplied refs/roots/checker strings.  It performs the
    independent replay/coverage check itself so a caller cannot mint a positive
    assessment by invoking a raw-string helper with fabricated commitments.
    """
    if type(source) is not FiProvision or type(target) is not FiProvision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: checked replay requires exact "
            "FiProvision endpoints"
        )
    if source_text != source.normalized_text or target_text != target.normalized_text:
        raise ValueError(
            "DERIVATION_ENDPOINT_TEXT_MISMATCH: checked replay text must equal the "
            "immutable FiProvision endpoints"
        )
    _require_verified_edit_script(source_text, target_text, script)
    basis_ref = source.ref()
    derived_ref = target.ref()
    basis_value_root = source.value_root()
    derived_value_root = target.value_root()
    witness = object.__new__(DeltaVerificationWitness)
    for name, value in (
        ("basis_ref", basis_ref),
        ("derived_ref", derived_ref),
        ("basis_value_root", basis_value_root),
        ("derived_value_root", derived_value_root),
        ("operation_commitment", script.edit_script_id),
        ("checker_id", "lawvm.fi.derivation_edges.delta_checker"),
        ("checker_profile", "fi_textual_copy_v1"),
        ("value_root_profile", "fi_provision_value_v1"),
        ("replayed_value_root", derived_value_root),
        ("_basis_text", source_text),
        ("_derived_text", target_text),
        ("_replay_ops", tuple(op.to_json() for op in script.ops)),
    ):
        object.__setattr__(witness, name, value)
    return DeltaVerificationWitness._from_checked_replay(witness)


def _coverage_commitment(value: float) -> str:
    """Encode coverage as canonical text; canonical JSON forbids floats."""
    if type(value) is not float or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(
            "DERIVATION_COVERAGE_VALUE_INVALID: copy_coverage must be a finite "
            "float in [0, 1]"
        )
    return format(value, ".17g")


def _edit_script_body(script: EditScript) -> dict[str, JsonValue]:
    """Return the canonical, content-addressed body of an edit script."""
    return {
        "ops": [op.to_json() for op in script.ops],
        "source_text_hash": script.source_text_hash,
        "target_text_hash": script.target_text_hash,
        "copy_coverage": _coverage_commitment(script.copy_coverage),
    }


@dataclass(frozen=True, slots=True)
class EditOp:
    """One edit-script operation. ``copy`` carries ``[start, end)`` source indices;
    ``insert`` carries the literal target ``text``."""

    op: str
    start: int = 0
    end: int = 0
    text: str = ""

    def to_json(self) -> JsonValue:
        # Bind every carrier field into the script commitment. Inactive fields
        # are validated as canonical defaults at the replay seam below.
        return {
            "op": self.op,
            "start": self.start,
            "end": self.end,
            "text": self.text,
        }


@dataclass(frozen=True, slots=True)
class EditScript:
    """A deterministic source→target edit script + its content hash + coverage."""

    ops: tuple[EditOp, ...]
    source_text_hash: str
    target_text_hash: str
    copy_coverage: float
    edit_script_id: str


def compute_edit_script(source_text: str, target_text: str) -> EditScript:
    """Compute a DETERMINISTIC source→target copy/insert edit script.

    Character-level ``difflib.SequenceMatcher`` opcodes (deterministic for a fixed
    input pair) lowered to copy (verbatim source span) / insert (literal target
    span) ops. ``copy_coverage`` is the fraction of TARGET bytes that came from a
    copy op — how much of the target is verbatim source."""
    matcher = difflib.SequenceMatcher(a=source_text, b=target_text, autojunk=False)
    ops: list[EditOp] = []
    copied = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            ops.append(EditOp(op=_OP_COPY, start=i1, end=i2))
            copied += len(source_text[i1:i2].encode("utf-8"))
        elif tag in ("replace", "insert"):
            ops.append(EditOp(op=_OP_INSERT, text=target_text[j1:j2]))
        # ``delete`` contributes nothing to the output (source-only span).
    target_bytes = len(target_text.encode("utf-8"))
    coverage = (copied / target_bytes) if target_bytes else 1.0
    body = _edit_script_body(
        EditScript(
            ops=tuple(ops),
            source_text_hash=_text_hash(source_text),
            target_text_hash=_text_hash(target_text),
            copy_coverage=coverage,
            edit_script_id="",
        )
    )
    return EditScript(
        ops=tuple(ops),
        source_text_hash=_text_hash(source_text),
        target_text_hash=_text_hash(target_text),
        copy_coverage=coverage,
        edit_script_id=leaf_hash(_DOMAIN_EDIT_SCRIPT, body),
    )


def _require_verified_edit_script(
    source_text: str,
    target_text: str,
    script: EditScript,
) -> None:
    """Validate the witness required before emitting a verified relation.

    A caller-provided ``EditScript`` is only a candidate until its source and
    target hashes, canonical id, replay output, and copy-coverage accounting all
    agree with the concrete text bytes at this seam.  The public edge builder
    calls this guard so it cannot mint authority from an unverified caller claim.
    """

    _validate_edit_script_carrier(script)
    source_hash = _text_hash(source_text)
    if script.source_text_hash != source_hash:
        raise ValueError(
            "DERIVATION_SOURCE_HASH_MISMATCH: edit script does not bind the "
            "provided source text"
        )
    target_hash = _text_hash(target_text)
    if script.target_text_hash != target_hash:
        raise ValueError(
            "DERIVATION_TARGET_HASH_MISMATCH: edit script does not bind the "
            "provided target text"
        )
    expected_id = leaf_hash(_DOMAIN_EDIT_SCRIPT, _edit_script_body(script))
    if script.edit_script_id != expected_id:
        raise ValueError(
            "DERIVATION_SCRIPT_ID_MISMATCH: edit script content hash is not "
            "consistent with its operations and text hashes"
        )
    canonical_script = compute_edit_script(source_text, target_text)
    if script != canonical_script:
        raise ValueError(
            "DERIVATION_SCRIPT_NONCANONICAL: checked textual deltas must use "
            "the deterministic producer edit script"
        )
    copied = 0
    for op in script.ops:
        if op.op == _OP_COPY:
            if not (
                type(op.start) is int
                and type(op.end) is int
                and 0 <= op.start <= op.end <= len(source_text)
            ):
                raise ValueError(
                    "DERIVATION_COPY_RANGE_INVALID: copy operation is outside "
                    "the bound source span"
                )
            copied += len(source_text[op.start : op.end].encode("utf-8"))
            if op.text != "":
                raise ValueError(
                    "DERIVATION_COPY_TEXT_FIELD_INVALID: copy operation carries "
                    "non-canonical inactive text"
                )
        elif op.op == _OP_INSERT:
            if type(op.text) is not str:
                raise ValueError(
                    "DERIVATION_INSERT_TEXT_INVALID: insert operation text is "
                    "not a string"
                )
            if (
                type(op.start) is not int
                or type(op.end) is not int
                or op.start != 0
                or op.end != 0
            ):
                raise ValueError(
                    "DERIVATION_INSERT_RANGE_FIELD_INVALID: insert operation carries "
                    "non-canonical inactive range"
                )
        else:
            raise ValueError(
                f"DERIVATION_EDIT_OP_UNKNOWN: unsupported edit operation {op.op!r}"
            )
    replayed = _replay_edit_script_independently(source_text, script)
    if replayed != target_text:
        raise ValueError(
            "DERIVATION_REPLAY_MISMATCH: edit script does not reproduce the "
            "provided target text byte-for-byte"
        )
    coverage = copied / len(target_text.encode("utf-8")) if target_text else 1.0
    if script.copy_coverage != coverage:
        raise ValueError(
            "DERIVATION_COVERAGE_ACCOUNTING_MISMATCH: edit script coverage does "
            "not equal the copied target-byte count"
        )
    if coverage < TEXTUAL_COPY_COVERAGE_MIN:
        raise ValueError(
            "DERIVATION_COPY_COVERAGE_BELOW_MINIMUM: target text is not a "
            "sufficiently bounded derivation of the source"
        )


def apply_edit_script(source_text: str, script: EditScript) -> str:
    """REPLAY an edit script over ``source_text`` and return the produced text.

    Pure + deterministic. The result is compared BYTE-FOR-BYTE to the target by
    the classifier; only an exact match earns ``delta_verified``."""
    out: list[str] = []
    for op in script.ops:
        if op.op == _OP_COPY:
            out.append(source_text[op.start : op.end])
        elif op.op == _OP_INSERT:
            out.append(op.text)
        else:  # pragma: no cover — closed op vocabulary
            raise ValueError(f"unknown edit-script op {op.op!r}")
    return "".join(out)


def _replay_edit_script_independently(source_text: str, script: EditScript) -> str:
    """Replay a candidate script without calling the producer helper.

    The relation assessment uses this separate reconstruction path so a
    producer's success flag or ``apply_edit_script`` implementation is not its
    only proof.  The operation vocabulary and source bounds are checked again.
    """
    _validate_edit_script_carrier(script)
    fragments: list[str] = []
    for op in script.ops:
        if op.op == _OP_COPY:
            if not (
                type(op.start) is int
                and type(op.end) is int
                and 0 <= op.start <= op.end <= len(source_text)
            ):
                raise ValueError(
                    "DERIVATION_COPY_RANGE_INVALID: assessor range is outside source"
                )
            fragments.append(source_text[op.start : op.end])
            if op.text != "":
                raise ValueError(
                    "DERIVATION_COPY_TEXT_FIELD_INVALID: assessor copy carries "
                    "non-canonical inactive text"
                )
        elif op.op == _OP_INSERT:
            if type(op.text) is not str:
                raise ValueError(
                    "DERIVATION_INSERT_TEXT_INVALID: assessor insert is not text"
                )
            if (
                type(op.start) is not int
                or type(op.end) is not int
                or op.start != 0
                or op.end != 0
            ):
                raise ValueError(
                    "DERIVATION_INSERT_RANGE_FIELD_INVALID: assessor insert carries "
                    "non-canonical inactive range"
                )
            fragments.append(op.text)
        else:
            raise ValueError(f"DERIVATION_EDIT_OP_UNKNOWN: assessor saw {op.op!r}")
    return "".join(fragments)


def _validate_edit_script_carrier(script: EditScript) -> None:
    """Reject malformed candidate containers before canonical hashing/replay."""
    if type(script) is not EditScript:
        raise TypeError("DERIVATION_EDIT_SCRIPT_CARRIER_INVALID: expected EditScript")
    if type(script.ops) is not tuple:
        raise TypeError("DERIVATION_EDIT_OPS_CONTAINER_INVALID: ops must be a tuple")
    _coverage_commitment(script.copy_coverage)
    if type(script.source_text_hash) is not str or type(script.target_text_hash) is not str:
        raise TypeError("DERIVATION_EDIT_SCRIPT_HASH_INVALID: text hashes must be strings")
    if type(script.edit_script_id) is not str:
        raise TypeError("DERIVATION_EDIT_SCRIPT_ID_INVALID: edit_script_id must be a string")
    for index, op in enumerate(script.ops):
        if type(op) is not EditOp:
            raise TypeError(
                "DERIVATION_EDIT_OP_CARRIER_INVALID: "
                f"operation at index {index} is not an EditOp"
            )
        if type(op.op) is not str:
            raise TypeError(
                "DERIVATION_EDIT_OP_KIND_INVALID: "
                f"operation at index {index} has a non-string op kind"
            )


# --------------------------------------------------------------------------- #
# Edge builders — each pinned to its exact matrix-legal posture.              #
# --------------------------------------------------------------------------- #


def _assert_legal(body: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Guard: every edge MUST be matrix-legal (§25.3) before it leaves here."""
    reason = edge_authority_violation(body)
    assert reason is None, (
        "fi.derivation_edges produced a matrix-ILLEGAL edge "
        f"(authority_plane={body.get('authority_plane')!r}, "
        f"verification_level={body.get('verification_level')!r}, "
        f"effect_execution_authorization={body.get('effect_execution_authorization')!r}): {reason}"
    )
    return body


def build_textual_edge(
    *,
    source: FiProvision,
    target: FiProvision,
    source_text: str,
    target_text: str,
    script: EditScript,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """Project a positive, independently checked textual relation.

    The result is an evidence-plane relation.  It carries no mutation
    permission and is not a structural admission input.
    """
    relation = build_textual_relation(
        source=source,
        target=target,
        source_text=source_text,
        target_text=target_text,
        script=script,
    )
    return _assert_legal(relation.to_edge_body(corpus_version=corpus_version))


def build_textual_relation(
    *,
    source: FiProvision,
    target: FiProvision,
    source_text: str,
    target_text: str,
    script: EditScript,
) -> DerivationEvidenceRelation:
    """Build the typed relation after checking its exact delta."""
    if type(source) is not FiProvision or type(target) is not FiProvision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: textual relations require "
            "exact FiProvision endpoints"
        )
    if source_text != source.normalized_text or target_text != target.normalized_text:
        raise ValueError(
            "DERIVATION_ENDPOINT_TEXT_MISMATCH: supplied delta text must equal the "
            "immutable FiProvision endpoint text"
        )
    assessment = _make_verified_delta_assessment(
        _checked_replay_witness(
            source=source,
            target=target,
            source_text=source_text,
            target_text=target_text,
            script=script,
        )
    )
    return DerivationEvidenceRelation.from_assessment(
        assessment,
        relation_kind=RelationKind.VERIFIED_TEXTUAL_DERIVATION,
        derivation_kind=DerivationKind.TEXTUAL.value,
    )


def build_model_code_kinship_edge(
    *,
    source: FiProvision,
    target: FiProvision,
    skeleton: str,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """A MODEL-CODE resemblance, typed-UNKNOWN as to lineage: ``kinship``.

    Lineage is NOT decidable from bytes (shared text can be coincidence, common
    upstream source, or genuine modelling — bytes cannot distinguish). So this is
    a discovery-only ``overlay`` / ``induced_similarity`` edge with
    ``effect_execution_authorization=false`` (§25.3 weak-evidence rule), status ``qualified``.
    ``effective_scope`` carries ``lineage_decided=False`` so the typed-UNKNOWN is
    explicit: we found a resemblance; we did NOT establish ancestry."""
    body = build_relation_edge(
        relation_kind=RelationKind.KINSHIP,
        source_ref=target.ref(),
        target_set=(source.ref(),),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.OVERLAY,
        verification_level=VerificationLevel.INDUCED_SIMILARITY,
        effect_execution_authorization=False,
        edge_status=EdgeStatus.QUALIFIED,
        effective_scope={
            "branch_id": "actual",
            "derivation_kind": DerivationKind.MODEL_CODE.value,
            "title_skeleton": skeleton,
            "lineage_decided": False,
            "lineage_basis": "bytes_only_not_lineage",
            "means": "resemblance_candidate_for_modelling",
            "does_not_imply": ["established_legal_lineage", "verified_textual_derivation"],
        },
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


def build_conformance_absence_edge(
    *,
    citing_work_id: str,
    directive_celex: Optional[str],
    directive_surface: str,
    binding_status: str,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """The ABSENCE-of-conformance-assessment marker: ``conformance_assessment``.

    We do NOT perform EU-conformance assessment. The honest edge records that no
    assessment exists: ``overlay`` plane, ``external_assessment``,
    ``status=open``, ``effect_execution_authorization=false``. The target is the directive (by
    CELEX when bound, else by surface) and ``effective_scope`` carries the
    binding status verbatim — never guessed."""
    target = (
        f"eu-directive:{directive_celex}"
        if directive_celex
        else f"eu-directive-surface:{directive_surface}"
    )
    body = build_relation_edge(
        relation_kind=RelationKind.CONFORMANCE_ASSESSMENT,
        source_ref=f"fi-work:{citing_work_id}",
        target_set=(target,),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.OVERLAY,
        verification_level=VerificationLevel.EXTERNAL_ASSESSMENT,
        effect_execution_authorization=False,
        edge_status=EdgeStatus.OPEN,
        effective_scope={
            "branch_id": "actual",
            "derivation_kind": DerivationKind.CONFORMANCE.value,
            "assessment_present": False,
            "directive_binding_status": binding_status,
            "directive_surface": directive_surface,
            "means": "conformance_not_assessed",
            "does_not_imply": ["verified_conformance", "verified_textual_derivation"],
        },
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


def build_conformance_claim_edge(
    *,
    citing_work_id: str,
    directive_celex: Optional[str],
    directive_surface: str,
    binding_status: str,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """The act's OWN declaration that it transposes a directive:
    ``source_claimed_transposition``.

    Evidence the act asserts ("pannaan täytäntöön ... direktiivi"), NOT a verified
    conformance: ``evidence`` plane, ``source_asserted``,
    ``effect_execution_authorization=false``, status ``resolved`` when the directive bound, else
    ``open``. This is the act's claim; the paired absence edge records that we did
    not verify it."""
    target = (
        f"eu-directive:{directive_celex}"
        if directive_celex
        else f"eu-directive-surface:{directive_surface}"
    )
    body = build_relation_edge(
        relation_kind=RelationKind.SOURCE_CLAIMED_TRANSPOSITION,
        source_ref=f"fi-work:{citing_work_id}",
        target_set=(target,),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.EVIDENCE,
        verification_level=VerificationLevel.SOURCE_ASSERTED,
        effect_execution_authorization=False,
        edge_status=(
            EdgeStatus.RESOLVED if directive_celex else EdgeStatus.OPEN
        ),
        effective_scope={
            "branch_id": "actual",
            "derivation_kind": DerivationKind.CONFORMANCE.value,
            "claim": "act_declares_transposition",
            "directive_binding_status": binding_status,
            "directive_surface": directive_surface,
            "means": "act_asserts_it_transposes_directive",
            "does_not_imply": ["verified_conformance", "verified_textual_derivation"],
        },
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


def build_citation_edge(
    *,
    citing_provision: FiProvision,
    target_ref: str,
    target_resolved: bool,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """The text POINTS AT a target: ``citation`` on the ``surface`` plane.

    Source-anchored evidence, NEVER legal state — a cross-reference says the text
    mentions a target, nothing about shared wording or lineage.
    ``registry_resolved`` when the target identity is deterministically pinned,
    else ``source_asserted``; either way ``effect_execution_authorization=false``."""
    level = (
        VerificationLevel.REGISTRY_RESOLVED
        if target_resolved
        else VerificationLevel.SOURCE_ASSERTED
    )
    body = build_relation_edge(
        relation_kind=RelationKind.CITATION,
        source_ref=citing_provision.ref(),
        target_set=(target_ref,),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.SURFACE,
        verification_level=level,
        effect_execution_authorization=False,
        edge_status=(EdgeStatus.RESOLVED if target_resolved else EdgeStatus.OPEN),
        effective_scope={
            "branch_id": "actual",
            "derivation_kind": DerivationKind.CITATION.value,
            "target_resolved": target_resolved,
            "means": "text_points_at_target",
            "does_not_imply": [
                "shared_wording",
                "model_code_lineage",
                "eu_conformance",
            ],
        },
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


# --------------------------------------------------------------------------- #
# The classifier — turn FI relationships into the four DISTINCT edge kinds.    #
# --------------------------------------------------------------------------- #

RESIDUAL_TEXTUAL_NOT_BYTE_IDENTICAL = "fi_derivation_textual_replay_not_byte_identical"
RESIDUAL_TEXTUAL_COVERAGE = "fi_derivation_textual_copy_coverage_below_min"
RESIDUAL_TEXTUAL_ASSESSMENT = "fi_derivation_textual_assessment_residual"


def _assess_textual_delta(
    *,
    source: FiProvision,
    target: FiProvision,
    source_text: str,
    target_text: str,
    script: EditScript,
) -> DeltaVerificationAssessment:
    """Independently classify one FI delta as verified or retained residual."""
    if type(source) is not FiProvision or type(target) is not FiProvision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: assessment requires exact "
            "FiProvision endpoints"
        )
    basis_root = source.value_root()
    derived_root = target.value_root()
    try:
        _require_verified_edit_script(source_text, target_text, script)
    except (TypeError, ValueError) as exc:
        message = str(exc)
        code = message.split(":", 1)[0]
        status = (
            DeltaVerificationStatus.MISMATCH
            if "REPLAY_MISMATCH" in code
            else DeltaVerificationStatus.RESIDUAL
        )
        return DeltaVerificationAssessment(
            basis_ref=source.ref(),
            derived_ref=target.ref(),
            basis_value_root=basis_root,
            derived_value_root=derived_root,
            operation_commitment=_safe_script_commitment(script),
            checker_id="lawvm.fi.derivation_edges.delta_checker",
            checker_profile="fi_textual_copy_v1",
            value_root_profile="fi_provision_value_v1",
            status=status,
            residual_code=code,
            residual_detail=message,
        )
    return _make_verified_delta_assessment(
        _checked_replay_witness(
            source=source,
            target=target,
            source_text=source_text,
            target_text=target_text,
            script=script,
        )
    )


def classify_textual(
    *,
    source: FiProvision,
    target: FiProvision,
    corpus_version: str,
) -> DerivationEdgeSet:
    """Classify the relationship between two provisions on the BYTE axis only.

    Computes a deterministic source→target edit script and REPLAYS it:

    * replay reproduces the target byte-for-byte AND copy-coverage
      ≥ :data:`TEXTUAL_COPY_COVERAGE_MIN` → an evidence-plane ``textual`` relation;
    * otherwise NO derivation relation — a ``model_code`` resemblance edge (iff the
      normalized skeletons match) owns the resemblance, plus a typed residual.

    This is the honesty boundary made operational: we NEVER fabricate a textual
    derivation; shared text that does not byte-replay stays a resemblance."""
    if type(source) is not FiProvision or type(target) is not FiProvision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: textual classification requires "
            "exact FiProvision endpoints"
        )
    result = DerivationEdgeSet()
    src_text = source.normalized_text
    tgt_text = target.normalized_text
    script = compute_edit_script(src_text, tgt_text)
    replay_error: str | None = None
    try:
        replayed = _replay_edit_script_independently(src_text, script)
    except (TypeError, ValueError) as exc:
        replayed = None
        replay_error = str(exc)
    replay_ok = replayed == tgt_text
    assessment = _assess_textual_delta(
        source=source,
        target=target,
        source_text=src_text,
        target_text=tgt_text,
        script=script,
    )
    result.assessments.append(assessment)

    if assessment.is_verified:
        relation = DerivationEvidenceRelation.from_assessment(
            assessment,
            relation_kind=RelationKind.VERIFIED_TEXTUAL_DERIVATION,
            derivation_kind=DerivationKind.TEXTUAL.value,
        )
        result.relations.append(relation)
        result.textual.append(_assert_legal(relation.to_edge_body(corpus_version=corpus_version)))
        return result

    # NOT a textual derivation. The resemblance (if any) is a model-code kinship
    # candidate — typed-UNKNOWN as to lineage — never a fabricated derivation.
    if source.title_skeleton() == target.title_skeleton():
        result.model_code.append(
            build_model_code_kinship_edge(
                source=source,
                target=target,
                skeleton=target.title_skeleton(),
                corpus_version=corpus_version,
            )
        )
    if assessment.residual_code and assessment.residual_code not in {
        "DERIVATION_REPLAY_MISMATCH",
        "DERIVATION_COPY_COVERAGE_BELOW_MINIMUM",
    }:
        result.residuals.append(
            DerivationResidual(
                kind=RESIDUAL_TEXTUAL_ASSESSMENT,
                detail=(
                    f"{target.ref()} vs {source.ref()}: assessment "
                    f"{assessment.residual_code}: {assessment.residual_detail}; "
                    "emitted model_code resemblance only, NOT a textual derivation"
                ),
            )
        )
    elif replayed is None:
        result.residuals.append(
            DerivationResidual(
                kind=RESIDUAL_TEXTUAL_NOT_BYTE_IDENTICAL,
                detail=(
                    f"{target.ref()} vs {source.ref()}: independent replay was "
                    f"unavailable ({replay_error}); emitted model_code resemblance "
                    "only, NOT a textual derivation"
                ),
            )
        )
    elif not replay_ok:
        result.residuals.append(
            DerivationResidual(
                kind=RESIDUAL_TEXTUAL_NOT_BYTE_IDENTICAL,
                detail=(
                    f"{target.ref()} vs {source.ref()}: replay reproduced "
                    f"{len(replayed.encode('utf-8'))} bytes, target is "
                    f"{len(tgt_text.encode('utf-8'))} bytes "
                    f"(not byte-identical); emitted model_code resemblance only, "
                    f"NOT a textual derivation"
                ),
            )
        )
    else:
        result.residuals.append(
            DerivationResidual(
                kind=RESIDUAL_TEXTUAL_COVERAGE,
                detail=(
                    f"{target.ref()} vs {source.ref()}: copy-coverage "
                    f"{script.copy_coverage:.3f} < {TEXTUAL_COPY_COVERAGE_MIN} "
                    f"(target shares too little of the source to be a verbatim "
                    f"copy); emitted model_code resemblance only, NOT a textual "
                    f"derivation"
                ),
            )
        )
    return result


def classify_model_code_candidate(
    *,
    source: FiProvision,
    target: FiProvision,
    corpus_version: str,
) -> Optional[dict[str, JsonValue]]:
    """Emit a MODEL-CODE resemblance edge iff the provisions resemble each other.

    A resemblance = matching normalized title skeletons. This is a discovery
    signal that the target MIGHT be modelled on the source; it is typed-UNKNOWN as
    to actual lineage. Returns ``None`` when there is no resemblance to report."""
    if source.title_skeleton() != target.title_skeleton():
        return None
    return build_model_code_kinship_edge(
        source=source,
        target=target,
        skeleton=target.title_skeleton(),
        corpus_version=corpus_version,
    )


def classify_conformance(
    *,
    citing_work_id: str,
    directive_celex: Optional[str],
    directive_surface: str,
    binding_status: str,
    corpus_version: str,
) -> list[dict[str, JsonValue]]:
    """Emit the conformance pair: the act's CLAIM + the absence-of-assessment.

    Two DISTINCT edges, never one: a ``source_claimed_transposition`` evidence
    edge (the act says it transposes the directive) and a
    ``conformance_assessment`` absence edge (we did NOT assess whether it actually
    conforms). Neither is a verified-conformance claim."""
    return [
        build_conformance_claim_edge(
            citing_work_id=citing_work_id,
            directive_celex=directive_celex,
            directive_surface=directive_surface,
            binding_status=binding_status,
            corpus_version=corpus_version,
        ),
        build_conformance_absence_edge(
            citing_work_id=citing_work_id,
            directive_celex=directive_celex,
            directive_surface=directive_surface,
            binding_status=binding_status,
            corpus_version=corpus_version,
        ),
    ]


def classify_relationships(
    *,
    textual_candidates: Sequence[tuple[FiProvision, FiProvision]] = (),
    model_code_candidates: Sequence[tuple[FiProvision, FiProvision]] = (),
    conformance_claims: Sequence[tuple[str, Optional[str], str, str]] = (),
    citations: Sequence[tuple[FiProvision, str, bool]] = (),
    corpus_version: str,
) -> DerivationEdgeSet:
    """Classify a batch of FI relationships into the four DISTINCT edge kinds.

    Inputs are kept on SEPARATE axes by the caller (the FI extractors know which
    is which — byte pairs, resemblance pairs, transposition claims, references) so
    the classifier never has to *guess* which kind a relationship is. The output
    keeps each kind in its own list — non-conflation by construction.

    * ``textual_candidates``     — ``(source, target)`` provision pairs to test on
      the byte axis (a textual edge iff byte-replay succeeds, else a resemblance).
    * ``model_code_candidates``  — ``(source, target)`` pairs to test for
      resemblance only (typed-UNKNOWN lineage).
    * ``conformance_claims``     — ``(citing_work_id, celex_or_None, surface,
      binding_status)`` from the FI EU-transposition extractor.
    * ``citations``              — ``(citing_provision, target_ref, resolved)``
      from FI reference extraction.
    """
    out = DerivationEdgeSet()

    for source, target in textual_candidates:
        sub = classify_textual(source=source, target=target, corpus_version=corpus_version)
        out.textual.extend(sub.textual)
        out.model_code.extend(sub.model_code)
        out.residuals.extend(sub.residuals)
        out.assessments.extend(sub.assessments)
        out.relations.extend(sub.relations)

    for source, target in model_code_candidates:
        edge = classify_model_code_candidate(
            source=source, target=target, corpus_version=corpus_version
        )
        if edge is not None:
            out.model_code.append(edge)

    for citing_work_id, celex, surface, binding_status in conformance_claims:
        out.conformance.extend(
            classify_conformance(
                citing_work_id=citing_work_id,
                directive_celex=celex,
                directive_surface=surface,
                binding_status=binding_status,
                corpus_version=corpus_version,
            )
        )

    for citing_provision, target_ref, resolved in citations:
        out.citation.append(
            build_citation_edge(
                citing_provision=citing_provision,
                target_ref=target_ref,
                target_resolved=resolved,
                corpus_version=corpus_version,
            )
        )

    return out


__all__ = [
    "DerivationKind",
    "TEXTUAL_COPY_COVERAGE_MIN",
    "DerivationResidual",
    "DerivationEdgeSet",
    "FiProvision",
    "EditOp",
    "EditScript",
    "compute_edit_script",
    "apply_edit_script",
    "DeltaVerificationAssessment",
    "DeltaVerificationStatus",
    "DerivationEvidenceRelation",
    "build_textual_edge",
    "build_textual_relation",
    "build_model_code_kinship_edge",
    "build_conformance_absence_edge",
    "build_conformance_claim_edge",
    "build_citation_edge",
    "RESIDUAL_TEXTUAL_NOT_BYTE_IDENTICAL",
    "RESIDUAL_TEXTUAL_COVERAGE",
    "classify_textual",
    "classify_model_code_candidate",
    "classify_conformance",
    "classify_relationships",
]


_register_delta_producer(
    __name__,
    (
        _checked_replay_witness,
        _assess_textual_delta,
        build_textual_relation,
        classify_textual,
    ),
)
