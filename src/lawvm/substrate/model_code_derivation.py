"""The model-code derivation ladder — proof-graded city↔city / city→ORC edges.

This substrate producer emits a checked ``verified_textual_derivation`` relation
on the evidence plane.  Its ``DeltaVerificationAssessment`` binds exact value
roots and an independent checker/profile; the relation carries no execution
permission. Everything below it is a profile of the SAME
``lawvm.legal_relation_edge.v0`` algebra, never a special architecture (design
§25.6 three transclusions / §25.7 three adoption shapes / §25.9 Step 3).

Concrete instance (the verified target). US municipal traffic codes built on the
Walter Drane "Part Three / Chapter 33x" template are reprinted VERBATIM across
dozens of Ohio cities. As enacted law they are uncopyrightable (Georgia v.
Public.Resource.Org, 2020), so the clean byte-reproducible derivation axis is
**city ↔ city**: one city is the BASELINE WITNESS, a sibling is an ADOPTER whose
provision text is reconstructed byte-for-byte from the baseline by a trivial
delta (often only a markdown header-level shift, ``## 337.17`` vs ``### 337.17``,
the section body identical). The ``(ORC 4511.xx)`` provenance cites the ordinance
carries are a LOOSER upstream signal: the city NAMES an Ohio Revised Code section
it localizes — it does NOT reproduce the ORC text — so that axis is
``incorporates_by_reference`` (evidence plane), NEVER a verified derivation.

The ladder, per provision (and the exact matrix-legal mapping each tier earns):

* **kinship** — two city provisions share a normalized title skeleton (the same
  dotted number + the same normalized heading). A discovery-only resemblance:
  ``authority_plane=overlay``, ``verification_level=induced_similarity``,
  ``effect_execution_authorization=false`` (§25.3 weak-evidence rule). NEVER legal-state.
* **incorporates_by_reference** — the provision body NAMES an ``(ORC 4xxx.xx)``
  section. The city text asserts the cite; it does not reproduce the ORC:
  ``authority_plane=evidence``, ``verification_level=source_asserted``,
  ``effect_execution_authorization=false``.
* **verified_textual_derivation** — a deterministic edit script
  (:func:`compute_edit_script`) from the BASELINE provision text to the SIBLING
  provision text, REPLAYED (:func:`apply_edit_script`) to reproduce the sibling
  text BYTE-FOR-BYTE. Only then an evidence-plane relation with
  ``verification_level=delta_verified`` is emitted. The edge body carries the
  assessment and endpoint roots; it never authorizes mutation. If replay does
  NOT reproduce the sibling exactly, the engine FALLS BACK to a kinship edge and
  records a typed residual — it NEVER fabricates a verified relation.

Every edge is asserted matrix-legal (``edge_authority_violation(body) is None``)
before it leaves the builder, exactly as the §14 reference bridge does. The
classifier is deterministic and fail-loud: every (baseline, sibling) provision
pair yields edges across ALL applicable tiers — successes AND residuals — never a
silent drop.
"""

import difflib
import math
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING
from collections.abc import Sequence

from lawvm.core.regex_safety import compile_classifier_regex

if TYPE_CHECKING:
    from lawvm.substrate.locus import LocusRow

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
    _make_verified_delta_assessment,
    _register_delta_producer,
    build_relation_edge,
    edge_authority_violation,
)
from lawvm.substrate.roots import leaf_hash

# --------------------------------------------------------------------------- #
# Provision model                                                             #
# --------------------------------------------------------------------------- #

# An Ohio Revised Code cite as it appears INSIDE municipal-ordinance body text:
# ``(ORC 4511.21)``, ``(ORC 4513.99)``, ``(ORC 959.131)``. The numeric form is
# ``<chapter>.<section>`` (chapter is 1–5 digits; section 1–3 digits). The
# parenthesised ``ORC`` label is the Walter-Drane provenance convention.
_ORC_CITE = compile_classifier_regex(
    r"\(ORC\s+([0-9]+\.[0-9]+)\)",
    classifier_id="substrate.model_code_derivation.orc_cite",
    enable_prefilter=True,
)

# A normalized-skeleton title is the dotted section number + the heading words.
# We strip the markdown ``#`` prefix and collapse whitespace/case so two cities'
# ``## 337.17 ...`` and ``### 337.17 ...`` share a skeleton (the markdown level is
# NOT a legal-state signal — it is exactly the trivial delta the derivation tier
# reproduces).
_MD_PREFIX = compile_classifier_regex(
    r"^#+\s*",
    classifier_id="substrate.model_code_derivation.md_prefix",
    enable_prefilter=False,
)
_WS = compile_classifier_regex(
    r"\s+",
    classifier_id="substrate.model_code_derivation.whitespace",
    enable_prefilter=False,
)

@dataclass(frozen=True, slots=True, match_args=False)
class Provision:
    """One addressable provision of a municipal code (baseline or sibling).

    ``address`` is the induced dotted section number (``337.17``) — the join key
    between a baseline witness and a sibling adopter. ``header`` is the raw
    section heading line (carries the markdown level, e.g. ``## 337.17 ...``);
    ``body`` is the section text. ``derivation_text`` (the bytes the derivation
    tier reproduces) is the header + body joined — so a header-level-only delta is
    a REAL, computable difference, not an invisible one.
    """

    address: str
    header: str
    body: str
    work_id: str = ""

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or (self.work_id and "#" in self.work_id):
            raise ValueError(
                "DERIVATION_ENDPOINT_WORK_ID_INVALID: work_id cannot contain "
                "the provision-ref separator '#'")
        if type(self.address) is not str or not self.address or "#" in self.address:
            raise ValueError(
                "DERIVATION_ENDPOINT_ADDRESS_INVALID: address must be non-empty "
                "and cannot contain the provision-ref separator '#'")
        if type(self.header) is not str or type(self.body) is not str:
            raise TypeError("DERIVATION_ENDPOINT_TEXT_INVALID: provision text must be str")

    def bound_to_work(self, work_id: str) -> Provision:
        """Bind this immutable provision value to one explicit work id.

        A non-empty prebinding cannot be silently rerouted to another work. An
        unbound LOCUS row is bound once at the classifier seam, before any root
        or relation is emitted.
        """
        if self.work_id and self.work_id != work_id:
            raise ValueError(
                "DERIVATION_ENDPOINT_WORK_MISMATCH: provision is already bound "
                f"to {self.work_id!r}, not {work_id!r}"
            )
        return self if self.work_id else replace(self, work_id=work_id)

    @property
    def derivation_text(self) -> str:
        """The full reproducible surface = header line + body, NFC-normalized.

        This is the byte string a ``verified_textual_derivation`` reproduces. We
        include the header so a markdown-level-only change (``##`` vs ``###``) is
        a genuine, replay-checkable delta rather than a silently-ignored one.
        """
        return nfc(f"{self.header}\n{self.body}")

    @property
    def title_skeleton(self) -> str:
        """Normalized ``<dotted-number> <heading-words>`` skeleton for kinship.

        Markdown level stripped, whitespace collapsed, case-folded. Two cities'
        same-numbered same-titled provisions share a skeleton even when their
        markdown header level and surrounding spacing differ.
        """
        stripped = _MD_PREFIX.sub("", nfc(self.header)).strip()
        return _WS.sub(" ", stripped).casefold()

    def orc_cites(self) -> tuple[str, ...]:
        """Distinct ``(ORC <chapter>.<section>)`` cites in the body, in order.

        Returns the numeric forms (``4511.21``), de-duplicated but order-stable.
        These are the adoption/provenance signal → ``incorporates_by_reference``.
        """
        seen: list[str] = []
        for m in _ORC_CITE.finditer(nfc(self.body)):
            cite = m.group(1)
            if cite not in seen:
                seen.append(cite)
        return tuple(seen)

    def value_root(self, work_id: str | None = None) -> str:
        """Return this bounded immutable provision-value commitment.

        The work id is the caller's source binding for this local model-code
        pack.  This is deliberately not a legal-state snapshot root or a
        cross-snapshot identity claim.
        """
        bound_work_id = self.work_id if work_id is None else work_id
        if not bound_work_id:
            raise ValueError("DERIVATION_ENDPOINT_WORK_UNBOUND: value root needs a work id")
        if self.work_id and self.work_id != bound_work_id:
            raise ValueError(
                "DERIVATION_ENDPOINT_WORK_MISMATCH: value root work id disagrees "
                "with the immutable endpoint binding"
            )
        return leaf_hash(
            "model_code_derivation_provision_value",
            {
                "provision_ref": _provision_ref(bound_work_id, self.address),
                "text_hash": _text_hash(self.derivation_text),
            },
        )


# --------------------------------------------------------------------------- #
# Deterministic edit script + replay (the delta_verified core)                #
# --------------------------------------------------------------------------- #

# Edit-script op kinds. ``copy`` reproduces a span of the BASELINE; ``insert``
# emits literal SIBLING text absent from the baseline. (A replace/delete is
# expressed as copy-the-unchanged + insert-the-new; we never need an explicit
# delete because replay reads the baseline only through ``copy`` spans.)
_OP_COPY = "copy"
_OP_INSERT = "insert"


@dataclass(frozen=True, slots=True, match_args=False)
class EditOp:
    """One edit-script operation. ``copy`` carries ``[start, end)`` baseline
    indices; ``insert`` carries the literal sibling ``text``."""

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


# A derivation is a VERBATIM-adoption claim: the sibling is reproduced FROM the
# baseline by a BOUNDED delta. An edit script always reproduces its target (it is
# a full diff), so "replay reproduces the sibling" alone is necessary but NOT
# sufficient — a script that COPIES nothing of the baseline (a fresh local text)
# replays fine yet is no derivation. The copy-coverage gate makes the evidence
# relation meaningful: the sibling must be SUBSTANTIALLY the baseline's bytes.
# Below this fraction the pair is kinship + residual, never a derivation relation.
DERIVATION_COPY_COVERAGE_MIN = 0.80


@dataclass(frozen=True, slots=True, match_args=False)
class EditScript:
    """A deterministic baseline→sibling edit script + its content hash.

    The ops are produced by :func:`compute_edit_script` from
    ``difflib.SequenceMatcher`` opcodes (deterministic for a fixed input pair).
    ``edit_script_id`` content-addresses the ops together with the baseline/
    sibling text hashes, so the delta is a checkable, tamper-evident object: the
    edge body references it, and recomputing the hash detects any corruption.

    ``copy_coverage`` is the fraction of the SIBLING bytes that came from a
    ``copy`` op (verbatim from the baseline) rather than an ``insert`` — the
    measure of how much the sibling is a verbatim adoption of the baseline. A
    derivation requires it ≥ :data:`DERIVATION_COPY_COVERAGE_MIN`.
    """

    ops: tuple[EditOp, ...]
    baseline_text_hash: str
    sibling_text_hash: str
    copy_coverage: float = 1.0
    edit_script_id: str = ""

    def to_json(self) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "ops": [op.to_json() for op in self.ops],
            "baseline_text_hash": self.baseline_text_hash,
            "sibling_text_hash": self.sibling_text_hash,
            "copy_coverage": _coverage_commitment(self.copy_coverage),
        }
        return body


_DOMAIN_EDIT_SCRIPT = "model_code_edit_script"


def _text_hash(text: str) -> str:
    """Content hash of a provision text (NFC already applied upstream)."""
    return leaf_hash("model_code_text", {"text": text})


def _safe_script_commitment(script: EditScript) -> str:
    """Keep malformed candidate ids typed when assessment hashing fails."""
    try:
        value = script.edit_script_id
    except AttributeError:
        return "unavailable:edit_script_id"
    return value if isinstance(value, str) and value else "unavailable:edit_script_id"


def _checked_replay_witness(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    address: str,
    baseline_text: str,
    sibling_text: str,
    script: EditScript,
    baseline_provision: Provision,
    sibling_provision: Provision,
) -> DeltaVerificationWitness:
    """Construct a witness only after this producer checks its concrete delta.

    The seam accepts immutable endpoint carriers plus the candidate edit script,
    not caller-supplied refs/roots/checker strings. It performs the independent
    replay/coverage check itself so a caller cannot mint a positive assessment by
    invoking a raw-string helper with fabricated commitments.
    """
    if type(baseline_provision) is not Provision or type(sibling_provision) is not Provision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: checked replay requires exact "
            "Provision endpoints"
        )
    baseline_provision = baseline_provision.bound_to_work(baseline_work_id)
    sibling_provision = sibling_provision.bound_to_work(sibling_work_id)
    if (
        baseline_provision.address != address
        or sibling_provision.address != address
        or baseline_provision.derivation_text != baseline_text
        or sibling_provision.derivation_text != sibling_text
    ):
        raise ValueError(
            "DERIVATION_ENDPOINT_TEXT_MISMATCH: checked replay text/address must "
            "equal the immutable Provision endpoints"
        )
    _require_verified_edit_script(baseline_text, sibling_text, script)
    basis_ref = _provision_ref(baseline_work_id, address)
    derived_ref = _provision_ref(sibling_work_id, address)
    basis_value_root = baseline_provision.value_root(baseline_work_id)
    derived_value_root = sibling_provision.value_root(sibling_work_id)
    witness = object.__new__(DeltaVerificationWitness)
    for name, value in (
        ("basis_ref", basis_ref),
        ("derived_ref", derived_ref),
        ("basis_value_root", basis_value_root),
        ("derived_value_root", derived_value_root),
        ("operation_commitment", script.edit_script_id),
        ("checker_id", "lawvm.substrate.model_code_derivation.delta_checker"),
        ("checker_profile", "model_code_textual_copy_v1"),
        ("value_root_profile", "model_code_provision_value_v1"),
        ("replayed_value_root", derived_value_root),
        ("_basis_text", baseline_text),
        ("_derived_text", sibling_text),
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
        "baseline_text_hash": script.baseline_text_hash,
        "sibling_text_hash": script.sibling_text_hash,
        "copy_coverage": _coverage_commitment(script.copy_coverage),
    }


def compute_edit_script(baseline_text: str, sibling_text: str) -> EditScript:
    """Compute a DETERMINISTIC baseline→sibling edit script (copy/insert ops).

    Uses ``difflib.SequenceMatcher`` over the two strings (character-level). Its
    opcodes are deterministic for a fixed input pair; we lower them to a
    copy/insert script: ``equal`` → copy the baseline span; ``replace`` /
    ``insert`` → insert the sibling span; ``delete`` → drop the baseline span (no
    op). Replaying the script (:func:`apply_edit_script`) over the baseline MUST
    reproduce the sibling; this is asserted at the call site before any
    verified relation is emitted.
    """
    matcher = difflib.SequenceMatcher(a=baseline_text, b=sibling_text, autojunk=False)
    ops: list[EditOp] = []
    copied = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            ops.append(EditOp(op=_OP_COPY, start=i1, end=i2))
            copied += len(baseline_text[i1:i2].encode("utf-8"))
        elif tag in ("replace", "insert"):
            ops.append(EditOp(op=_OP_INSERT, text=sibling_text[j1:j2]))
        # ``delete`` contributes nothing to the output (baseline-only span).
    sibling_bytes = len(sibling_text.encode("utf-8"))
    coverage = (copied / sibling_bytes) if sibling_bytes else 1.0
    body = _edit_script_body(
        EditScript(
            ops=tuple(ops),
            baseline_text_hash=_text_hash(baseline_text),
            sibling_text_hash=_text_hash(sibling_text),
            copy_coverage=coverage,
        )
    )
    edit_script_id = leaf_hash(_DOMAIN_EDIT_SCRIPT, body)
    return EditScript(
        ops=tuple(ops),
        baseline_text_hash=_text_hash(baseline_text),
        sibling_text_hash=_text_hash(sibling_text),
        copy_coverage=coverage,
        edit_script_id=edit_script_id,
    )


def _require_verified_edit_script(
    baseline_text: str,
    sibling_text: str,
    script: EditScript,
) -> None:
    """Validate the witness required before emitting a verified relation.

    A caller-provided ``EditScript`` is only a candidate until its source and
    target hashes, canonical id, replay output, and copy-coverage accounting all
    agree with the concrete text bytes at this seam.  The public edge builder
    calls this guard so it cannot mint authority from an unverified caller claim.
    """

    _validate_edit_script_carrier(script)
    baseline_hash = _text_hash(baseline_text)
    if script.baseline_text_hash != baseline_hash:
        raise ValueError(
            "DERIVATION_SOURCE_HASH_MISMATCH: edit script does not bind the "
            "provided baseline text"
        )
    sibling_hash = _text_hash(sibling_text)
    if script.sibling_text_hash != sibling_hash:
        raise ValueError(
            "DERIVATION_TARGET_HASH_MISMATCH: edit script does not bind the "
            "provided sibling text"
        )
    expected_id = leaf_hash(_DOMAIN_EDIT_SCRIPT, _edit_script_body(script))
    if script.edit_script_id != expected_id:
        raise ValueError(
            "DERIVATION_SCRIPT_ID_MISMATCH: edit script content hash is not "
            "consistent with its operations and text hashes"
        )
    canonical_script = compute_edit_script(baseline_text, sibling_text)
    if script != canonical_script:
        raise ValueError(
            "DERIVATION_SCRIPT_NONCANONICAL: checked model-code deltas must use "
            "the deterministic producer edit script"
        )
    copied = 0
    for op in script.ops:
        if op.op == _OP_COPY:
            if not (
                type(op.start) is int
                and type(op.end) is int
                and 0 <= op.start <= op.end <= len(baseline_text)
            ):
                raise ValueError(
                    "DERIVATION_COPY_RANGE_INVALID: copy operation is outside "
                    "the bound baseline span"
                )
            copied += len(baseline_text[op.start : op.end].encode("utf-8"))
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
    replayed = _replay_edit_script_independently(baseline_text, script)
    if replayed != sibling_text:
        raise ValueError(
            "DERIVATION_REPLAY_MISMATCH: edit script does not reproduce the "
            "provided sibling text byte-for-byte"
        )
    coverage = copied / len(sibling_text.encode("utf-8")) if sibling_text else 1.0
    if script.copy_coverage != coverage:
        raise ValueError(
            "DERIVATION_COVERAGE_ACCOUNTING_MISMATCH: edit script coverage does "
            "not equal the copied target-byte count"
        )
    if coverage < DERIVATION_COPY_COVERAGE_MIN:
        raise ValueError(
            "DERIVATION_COPY_COVERAGE_BELOW_MINIMUM: sibling text is not a "
            "sufficiently bounded derivation of the baseline"
        )


def apply_edit_script(baseline_text: str, script: EditScript) -> str:
    """REPLAY an edit script over ``baseline_text`` and return the produced text.

    Pure and deterministic: ``copy`` ops splice baseline ``[start, end)`` spans,
    ``insert`` ops emit literal text. The result is compared BYTE-FOR-BYTE to the
    sibling text by the classifier; only an exact match earns ``delta_verified``.
    A corrupted script (a tampered copy span or insert literal) reproduces the
    WRONG bytes here, so the verified relation is never emittable for it.
    """
    out: list[str] = []
    for op in script.ops:
        if op.op == _OP_COPY:
            out.append(baseline_text[op.start : op.end])
        elif op.op == _OP_INSERT:
            out.append(op.text)
        else:  # pragma: no cover — closed op vocabulary
            raise ValueError(f"unknown edit-script op {op.op!r}")
    return "".join(out)


def _replay_edit_script_independently(baseline_text: str, script: EditScript) -> str:
    """Replay a candidate script without calling the producer helper."""
    _validate_edit_script_carrier(script)
    fragments: list[str] = []
    for op in script.ops:
        if op.op == _OP_COPY:
            if not (
                type(op.start) is int
                and type(op.end) is int
                and 0 <= op.start <= op.end <= len(baseline_text)
            ):
                raise ValueError(
                    "DERIVATION_COPY_RANGE_INVALID: assessor range is outside baseline"
                )
            fragments.append(baseline_text[op.start : op.end])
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
    if type(script.baseline_text_hash) is not str or type(script.sibling_text_hash) is not str:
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
# Ladder classification result                                                #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, match_args=False)
class DerivationResidual:
    """A typed, self-evidencing residual owned by the derivation ladder.

    Residuals cover duplicate or unpaired endpoints as well as unavailable or
    non-byte-identical replay and other assessment outcomes.  Each remains a
    residual rather than a fabricated verified relation; the detail embeds the
    offending address and source context needed to triage it without rerunning
    extraction.
    """

    kind: str
    address: str
    detail: str
    baseline_work_id: str = ""
    sibling_work_id: str = ""

    def to_json(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "address": self.address,
            "detail": nfc(self.detail),
            "baseline_work_id": self.baseline_work_id,
            "sibling_work_id": self.sibling_work_id,
        }


@dataclass(slots=True, match_args=False)
class DerivationResult:
    """All edges + residuals produced for one baseline↔sibling work pair."""

    edges: list[dict[str, JsonValue]] = field(default_factory=list)
    residuals: list[DerivationResidual] = field(default_factory=list)
    n_kinship: int = 0
    n_incorporates_by_reference: int = 0
    n_verified_textual_derivation: int = 0
    n_replay_mismatch: int = 0
    assessments: list[DeltaVerificationAssessment] = field(default_factory=list)
    relations: list[DerivationEvidenceRelation] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Edge builders (each pinned to its exact matrix-legal posture)               #
# --------------------------------------------------------------------------- #

RESIDUAL_REPLAY_MISMATCH = "model_code_derivation_replay_mismatch"
RESIDUAL_ASSESSMENT = "model_code_derivation_assessment_residual"


def _assert_legal(body: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Guard: every edge MUST be matrix-legal before it leaves the engine."""
    reason = edge_authority_violation(body)
    if reason is not None:
        raise AssertionError("model_code_derivation produced a matrix-ILLEGAL edge "
        f"(authority_plane={body.get('authority_plane')!r}, "
        f"verification_level={body.get('verification_level')!r}, "
        f"effect_execution_authorization={body.get('effect_execution_authorization')!r}): {reason}")
    return body


def _provision_ref(work_id: str, address: str) -> str:
    """A content-addressable provision ref ``provision:<work_id>#<address>``."""
    return f"provision:{work_id}#{address}"


def _assess_model_code_delta(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    address: str,
    baseline_text: str,
    sibling_text: str,
    script: EditScript,
    baseline_provision: Provision,
    sibling_provision: Provision,
) -> DeltaVerificationAssessment:
    """Independently classify one municipal delta and retain failures."""
    if type(baseline_provision) is not Provision or type(sibling_provision) is not Provision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: assessment requires exact "
            "Provision endpoints"
        )
    baseline_provision = baseline_provision.bound_to_work(baseline_work_id)
    sibling_provision = sibling_provision.bound_to_work(sibling_work_id)
    basis_ref = _provision_ref(baseline_work_id, address)
    derived_ref = _provision_ref(sibling_work_id, address)
    if (
        baseline_provision.address != address
        or sibling_provision.address != address
        or baseline_provision.derivation_text != baseline_text
        or sibling_provision.derivation_text != sibling_text
    ):
        return DeltaVerificationAssessment(
            basis_ref=basis_ref,
            derived_ref=derived_ref,
            basis_value_root=baseline_provision.value_root(baseline_work_id),
            derived_value_root=sibling_provision.value_root(sibling_work_id),
            operation_commitment=_safe_script_commitment(script),
            checker_id="lawvm.substrate.model_code_derivation.delta_checker",
            checker_profile="model_code_textual_copy_v1",
            value_root_profile="model_code_provision_value_v1",
            status=DeltaVerificationStatus.RESIDUAL,
            residual_code="DERIVATION_ENDPOINT_TEXT_MISMATCH",
            residual_detail=(
                "caller-supplied text or address does not equal the immutable "
                f"Provision endpoints for {address!r}"
            ),
        )
    basis_root = baseline_provision.value_root(baseline_work_id)
    derived_root = sibling_provision.value_root(sibling_work_id)
    try:
        witness = _checked_replay_witness(
            baseline_work_id=baseline_work_id,
            sibling_work_id=sibling_work_id,
            address=address,
            baseline_text=baseline_text,
            sibling_text=sibling_text,
            script=script,
            baseline_provision=baseline_provision,
            sibling_provision=sibling_provision,
        )
    except (TypeError, ValueError) as exc:
        message = str(exc)
        code = message.split(":", 1)[0]
        status = (
            DeltaVerificationStatus.MISMATCH
            if "REPLAY_MISMATCH" in code
            else DeltaVerificationStatus.RESIDUAL
        )
        return DeltaVerificationAssessment(
            basis_ref=basis_ref,
            derived_ref=derived_ref,
            basis_value_root=basis_root,
            derived_value_root=derived_root,
            operation_commitment=_safe_script_commitment(script),
            checker_id="lawvm.substrate.model_code_derivation.delta_checker",
            checker_profile="model_code_textual_copy_v1",
            value_root_profile="model_code_provision_value_v1",
            status=status,
            residual_code=code,
            residual_detail=message,
        )
    return _make_verified_delta_assessment(witness)


def _orc_ref(orc_section: str) -> str:
    """A stable ref for an Ohio Revised Code section (the incorporation target)."""
    return f"us-oh-orc:section:{orc_section}"


def build_kinship_edge(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    address: str,
    skeleton: str,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """A discovery-only resemblance: ``kinship`` on the OVERLAY plane (§25.3).

    Two city provisions share a normalized title skeleton. This is NEVER
    and never an operative legal-state claim — ``induced_similarity`` evidence on the overlay plane with
    ``effect_execution_authorization=false``. Status ``qualified`` (a resemblance, not a pinned
    identity).
    """
    body = build_relation_edge(
        relation_kind=RelationKind.KINSHIP,
        source_ref=_provision_ref(sibling_work_id, address),
        target_set=(_provision_ref(baseline_work_id, address),),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.OVERLAY,
        verification_level=VerificationLevel.INDUCED_SIMILARITY,
        effect_execution_authorization=False,
        edge_status=EdgeStatus.QUALIFIED,
        effective_scope={"branch_id": "actual", "title_skeleton": skeleton},
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


def build_incorporation_edge(
    *,
    sibling_work_id: str,
    address: str,
    orc_section: str,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """A provenance cite: ``incorporates_by_reference`` on the EVIDENCE plane.

    The city body NAMES ``(ORC <orc_section>)``; it does not reproduce the ORC
    text. ``source_asserted`` evidence, evidence plane, ``effect_execution_authorization=false``,
    status ``resolved`` (the cite target is a named, identifiable ORC section).
    """
    body = build_relation_edge(
        relation_kind=RelationKind.INCORPORATES_BY_REFERENCE,
        source_ref=_provision_ref(sibling_work_id, address),
        target_set=(_orc_ref(orc_section),),
        target_set_semantics=TargetSetSemantics.SINGLE,
        authority_plane=AuthorityPlane.EVIDENCE,
        verification_level=VerificationLevel.SOURCE_ASSERTED,
        effect_execution_authorization=False,
        edge_status=EdgeStatus.RESOLVED,
        effective_scope={"branch_id": "actual", "orc_section": orc_section},
        corpus_version=corpus_version,
    )
    return _assert_legal(body)


def build_verified_derivation_edge(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    address: str,
    baseline_text: str,
    sibling_text: str,
    script: EditScript,
    baseline_provision: Provision,
    sibling_provision: Provision,
    corpus_version: str,
) -> dict[str, JsonValue]:
    """Project a positive, independently checked textual relation."""
    relation = build_verified_derivation_relation(
        baseline_work_id=baseline_work_id,
        sibling_work_id=sibling_work_id,
        address=address,
        baseline_text=baseline_text,
        sibling_text=sibling_text,
        script=script,
        baseline_provision=baseline_provision,
        sibling_provision=sibling_provision,
    )
    return _assert_legal(relation.to_edge_body(corpus_version=corpus_version))


def build_verified_derivation_relation(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    address: str,
    baseline_text: str,
    sibling_text: str,
    script: EditScript,
    baseline_provision: Provision,
    sibling_provision: Provision,
) -> DerivationEvidenceRelation:
    """Build the typed relation after checking the exact endpoint delta."""
    if type(baseline_provision) is not Provision or type(sibling_provision) is not Provision:
        raise TypeError(
            "DERIVATION_ENDPOINT_CARRIER_INVALID: relation requires exact "
            "Provision endpoints"
        )
    baseline_provision = baseline_provision.bound_to_work(baseline_work_id)
    sibling_provision = sibling_provision.bound_to_work(sibling_work_id)
    if (
        baseline_provision.address != address
        or sibling_provision.address != address
        or baseline_provision.derivation_text != baseline_text
        or sibling_provision.derivation_text != sibling_text
    ):
        raise ValueError(
            "DERIVATION_ENDPOINT_TEXT_MISMATCH: supplied delta text must equal "
            "the immutable Provision endpoints"
        )
    _require_verified_edit_script(baseline_text, sibling_text, script)
    assessment = _assess_model_code_delta(
        baseline_work_id=baseline_work_id,
        sibling_work_id=sibling_work_id,
        address=address,
        baseline_text=baseline_text,
        sibling_text=sibling_text,
        script=script,
        baseline_provision=baseline_provision,
        sibling_provision=sibling_provision,
    )
    return DerivationEvidenceRelation.from_assessment(
        assessment,
        relation_kind=RelationKind.VERIFIED_TEXTUAL_DERIVATION,
        derivation_kind="textual",
    )


# --------------------------------------------------------------------------- #
# The ladder classifier                                                       #
# --------------------------------------------------------------------------- #


def _index_by_address(
    provisions: Sequence[Provision],
) -> tuple[dict[str, Provision], tuple[str, ...]]:
    """Index provisions and retain duplicate-address residual ownership.

    The first occurrence remains in the index so the caller can account for the
    address, but every duplicate address is returned separately.  A duplicate
    address is *not* a deterministic join witness: the caller must exclude it
    from all relation tiers rather than letting insertion order select one
    endpoint and minting a positive relation from an ambiguous pair.
    """
    out: dict[str, Provision] = {}
    duplicates: list[str] = []
    for p in provisions:
        if type(p) is not Provision:
            raise TypeError(
                "DERIVATION_ENDPOINT_CARRIER_INVALID: provision sequences require "
                "exact Provision values"
            )
        if p.address in out:
            duplicates.append(p.address)
        else:
            out[p.address] = p
    return out, tuple(duplicates)


def derive_model_code_edges(
    *,
    baseline_work_id: str,
    sibling_work_id: str,
    baseline_provisions: Sequence[Provision],
    sibling_provisions: Sequence[Provision],
    corpus_version: str,
) -> DerivationResult:
    """Run the derivation ladder for one baseline witness ↔ sibling adopter pair.

    For every provision the sibling shares (by dotted address) with the baseline:

    1. emit a **kinship** edge iff the two share a normalized title skeleton
       (discovery resemblance — overlay/induced_similarity);
    2. emit an **incorporates_by_reference** edge per distinct ``(ORC x.y)`` cite
       in the SIBLING body (evidence/source_asserted) — the localized provenance;
    3. compute the city↔city delta + REPLAY it; iff it reproduces the sibling text
       byte-for-byte, emit a **verified_textual_derivation** evidence relation
       (delta_verified, no execution permission); else emit no relation, keep
       the kinship edge, and record a typed ``replay_mismatch`` residual.

    Deterministic + fail-loud: provisions are visited in sorted-address order;
    every shared provision yields edges across all applicable tiers; nothing is
    dropped silently. Sibling-only / baseline-only provisions are NOT forced into
    a derivation (no baseline witness / no adopter to derive) — they simply do not
    produce a city↔city edge here.
    """
    result = DerivationResult()
    baseline_idx, baseline_duplicates = _index_by_address(baseline_provisions)
    sibling_idx, sibling_duplicates = _index_by_address(sibling_provisions)

    for address in baseline_duplicates:
        result.residuals.append(
            DerivationResidual(
                kind="model_code_derivation_duplicate_address",
                address=address,
                baseline_work_id=baseline_work_id,
                detail=(
                    f"baseline work {baseline_work_id!r} supplied more than one "
                    f"immutable provision for address {address!r}; no occurrence "
                    "is admitted as a join witness, so all relation tiers remain "
                    "unresolved"
                ),
            )
        )
    for address in sibling_duplicates:
        result.residuals.append(
            DerivationResidual(
                kind="model_code_derivation_duplicate_address",
                address=address,
                sibling_work_id=sibling_work_id,
                detail=(
                    f"sibling work {sibling_work_id!r} supplied more than one "
                    f"immutable provision for address {address!r}; no occurrence "
                    "is admitted as a join witness, so all relation tiers remain "
                    "unresolved"
                ),
            )
        )

    for address in sorted(baseline_idx.keys() - sibling_idx.keys()):
        result.residuals.append(
            DerivationResidual(
                kind="model_code_derivation_unpaired_baseline",
                address=address,
                baseline_work_id=baseline_work_id,
                sibling_work_id=sibling_work_id,
                detail=(
                    f"baseline work {baseline_work_id!r} has provision {address!r} "
                    f"but sibling work {sibling_work_id!r} has no exact endpoint; "
                    "derivation is unavailable and no relation was emitted"
                ),
            )
        )
    for address in sorted(sibling_idx.keys() - baseline_idx.keys()):
        result.residuals.append(
            DerivationResidual(
                kind="model_code_derivation_unpaired_sibling",
                address=address,
                baseline_work_id=baseline_work_id,
                sibling_work_id=sibling_work_id,
                detail=(
                    f"sibling work {sibling_work_id!r} has provision {address!r} "
                    f"but baseline work {baseline_work_id!r} has no exact endpoint; "
                    "derivation is unavailable and no relation was emitted"
                ),
            )
        )

    # A duplicate on either endpoint makes the address ambiguous.  Keep the
    # duplicate residual(s) above as the total-accounting owner, but do not
    # select the first occurrence for kinship, incorporation, or textual
    # derivation.  Insertion order is not legal precedence.
    ambiguous_addresses = set(baseline_duplicates) | set(sibling_duplicates)
    join_addresses = (sibling_idx.keys() & baseline_idx.keys()) - ambiguous_addresses
    for address in sorted(join_addresses):
        baseline = baseline_idx[address].bound_to_work(baseline_work_id)
        sibling = sibling_idx[address].bound_to_work(sibling_work_id)

        # Tier 1 — kinship (shared normalized title skeleton).
        if baseline.title_skeleton == sibling.title_skeleton:
            result.edges.append(
                build_kinship_edge(
                    baseline_work_id=baseline_work_id,
                    sibling_work_id=sibling_work_id,
                    address=address,
                    skeleton=sibling.title_skeleton,
                    corpus_version=corpus_version,
                )
            )
            result.n_kinship += 1

        # Tier 2 — incorporates_by_reference (per distinct ORC cite in sibling).
        for orc_section in sibling.orc_cites():
            result.edges.append(
                build_incorporation_edge(
                    sibling_work_id=sibling_work_id,
                    address=address,
                    orc_section=orc_section,
                    corpus_version=corpus_version,
                )
            )
            result.n_incorporates_by_reference += 1

        # Tier 3 — verified_textual_derivation (compute delta + REPLAY).
        baseline_text = baseline.derivation_text
        sibling_text = sibling.derivation_text
        script = compute_edit_script(baseline_text, sibling_text)
        replay_error: str | None = None
        try:
            replayed = _replay_edit_script_independently(baseline_text, script)
        except (TypeError, ValueError) as exc:
            replayed = None
            replay_error = str(exc)
        replay_ok = replayed == sibling_text
        assessment = _assess_model_code_delta(
            baseline_work_id=baseline_work_id,
            sibling_work_id=sibling_work_id,
            address=address,
            baseline_text=baseline_text,
            sibling_text=sibling_text,
            script=script,
            baseline_provision=baseline,
            sibling_provision=sibling,
        )
        result.assessments.append(assessment)
        if assessment.is_verified:
            # A genuine verbatim adoption: replay reproduces the sibling AND the
            # sibling is SUBSTANTIALLY the baseline's bytes (a bounded delta).
            relation = DerivationEvidenceRelation.from_assessment(
                assessment,
                relation_kind=RelationKind.VERIFIED_TEXTUAL_DERIVATION,
                derivation_kind="textual",
            )
            result.relations.append(relation)
            result.edges.append(
                _assert_legal(relation.to_edge_body(corpus_version=corpus_version))
            )
            result.n_verified_textual_derivation += 1
        else:
            # NOT a derivation — either replay did not reproduce the sibling (a
            # tampered/invalid delta) or the sibling shares too little of the
            # baseline to be a verbatim adoption. DO NOT fabricate a derivation relation;
            # the kinship edge (if any) owns the resemblance. The residual is
            # typed + self-evidencing (embeds the offending address + measure).
            if assessment.residual_code and assessment.residual_code not in {
                "DERIVATION_REPLAY_MISMATCH",
                "DERIVATION_COPY_COVERAGE_BELOW_MINIMUM",
            }:
                reason = (
                    f"assessment {assessment.residual_code}: "
                    f"{assessment.residual_detail}"
                )
                residual_kind = RESIDUAL_ASSESSMENT
            elif replayed is None:
                reason = f"independent replay was unavailable: {replay_error}"
                residual_kind = RESIDUAL_REPLAY_MISMATCH
            elif not replay_ok:
                reason = (
                    f"edit-script replay reproduced {len(replayed.encode('utf-8'))} "
                    f"bytes, sibling is {len(sibling_text.encode('utf-8'))} bytes "
                    "(not byte-identical)"
                )
                residual_kind = RESIDUAL_REPLAY_MISMATCH
            else:
                reason = (
                    f"copy-coverage {script.copy_coverage:.3f} < "
                    f"{DERIVATION_COPY_COVERAGE_MIN} (sibling shares too little of "
                    f"the baseline to be a verbatim adoption)"
                )
                residual_kind = RESIDUAL_REPLAY_MISMATCH
            result.residuals.append(
                DerivationResidual(
                    kind=residual_kind,
                    address=address,
                    baseline_work_id=baseline_work_id,
                    sibling_work_id=sibling_work_id,
                    detail=(
                        f"provision {address!r}: {reason}; emitted kinship only, "
                        f"NOT verified_textual_derivation"
                    ),
                )
            )
            result.n_replay_mismatch += 1

    return result


# --------------------------------------------------------------------------- #
# LOCUS bridge — induce provisions from a municipal work's parquet rows        #
# --------------------------------------------------------------------------- #


def provisions_from_locus_rows(rows: Sequence["LocusRow"]) -> list[Provision]:
    """Induce a list of :class:`Provision` from one work's LOCUS rows.

    Reuses the LOCUS adapter's document-ordered :class:`AddressInducer` (the same
    induction the snapshot pack uses) so a provision's ``address`` is the induced
    dotted skeleton — the join key shared with the sibling work. Rows whose header
    induces no address, or whose induced leaf is a non-dotted container path, are
    skipped here (they cannot be a city↔city derivation join key); the snapshot
    pack already residualizes un-inducible headers, so nothing is lost — this is
    the derivation VIEW, not the totality producer. Every exact-dotted
    occurrence is retained, including duplicates, so the downstream joiner can
    own a repeated address as a terminal ambiguity instead of selecting one by
    row order.
    """
    from lawvm.substrate.locus import AddressInducer

    inducer = AddressInducer()
    out: list[Provision] = []
    for row in rows:
        induced = inducer.induce(row.header)
        if induced is None:
            continue
        # The join key is the authoritative DOTTED number (``337.17``). A
        # word-container / sequential-stack induction is not a stable cross-city
        # section key, so we only derive over exact-dotted leaves.
        if induced.method != "exact_dotted" or "." not in induced.dotted:
            continue
        address = induced.dotted
        out.append(
            Provision(
                address=address,
                header=row.header or "",
                body=row.content or "",
            )
        )
    return out


@dataclass(slots=True, match_args=False)
class ModelCodeCorpusResult:
    """Summary of a model-code corpus pack (the derivation edges + the pack)."""

    corpus_pack_dir: str
    pack_id: str
    baseline_work_id: str
    sibling_work_ids: tuple[str, ...]
    n_edges: int
    n_kinship: int
    n_incorporates_by_reference: int
    n_verified_textual_derivation: int
    n_replay_mismatch: int
    residual_addresses: tuple[str, ...]
    residuals: tuple[DerivationResidual, ...]
    assessments: tuple[DeltaVerificationAssessment, ...]
    relations: tuple[DerivationEvidenceRelation, ...]


def build_model_code_corpus_pack(
    *,
    baseline_pack_dir: str,
    baseline_provisions: Sequence[Provision],
    siblings: "Sequence[tuple[str, str, Sequence[Provision]]]",
    out_dir: str,
    corpus_version: str | None = None,
) -> ModelCodeCorpusResult:
    """Pack the baseline + siblings into a corpus whose ``edges/`` carries the
    derivation-ladder edges (§25.9 Step 3 e2e).

    Each ``siblings`` entry is ``(sibling_pack_dir, sibling_work_id,
    sibling_provisions)``. The function runs :func:`derive_model_code_edges` for
    every (baseline, sibling) pair, collects the resulting
    ``lawvm.legal_relation_edge.v0`` bodies, and emits them into the corpus pack's
    ``edges/<corpus_version>/edges.jsonl`` via :func:`corpus.build_corpus_pack`
    (additive — the edges layer is optional, so the relation-edge schema rides as
    an unsupported-but-VALID layer while L0.8 validates each edge's authority).

    The shared ``base/`` content-leaf store deduplicates the verbatim provision
    text across cities for free (identical leaf text → identical ``object_hash``).
    """
    from pathlib import Path

    from lawvm.substrate.corpus import build_corpus_pack

    member_pack_dirs: dict[str, str | Path] = {}
    baseline_work_id = _work_id_of_pack(baseline_pack_dir)
    member_pack_dirs[baseline_work_id] = baseline_pack_dir

    cv = corpus_version or "us-oh-model-code:corpus"
    all_edges: list[dict[str, JsonValue]] = []
    sibling_work_ids: list[str] = []
    totals = DerivationResult()
    residual_addresses: list[str] = []

    for sib_pack_dir, sib_work_id, sib_provisions in siblings:
        if sib_work_id in member_pack_dirs:
            raise ValueError(
                "MODEL_CODE_CORPUS_DUPLICATE_WORK_ID: sibling work id would "
                "overwrite an existing immutable member pack"
            )
        member_pack_dirs[sib_work_id] = sib_pack_dir
        sibling_work_ids.append(sib_work_id)
        res = derive_model_code_edges(
            baseline_work_id=baseline_work_id,
            sibling_work_id=sib_work_id,
            baseline_provisions=baseline_provisions,
            sibling_provisions=sib_provisions,
            corpus_version=cv,
        )
        all_edges.extend(res.edges)
        totals.n_kinship += res.n_kinship
        totals.n_incorporates_by_reference += res.n_incorporates_by_reference
        totals.n_verified_textual_derivation += res.n_verified_textual_derivation
        totals.n_replay_mismatch += res.n_replay_mismatch
        totals.residuals.extend(res.residuals)
        totals.assessments.extend(res.assessments)
        totals.relations.extend(res.relations)
        residual_addresses.extend(r.address for r in res.residuals)

    corpus = build_corpus_pack(
        member_pack_dirs=member_pack_dirs,
        out_dir=out_dir,
        resolutions=all_edges,
        corpus_version=cv,
    )
    return ModelCodeCorpusResult(
        corpus_pack_dir=corpus.out_dir,
        pack_id=corpus.pack_id,
        baseline_work_id=baseline_work_id,
        sibling_work_ids=tuple(sibling_work_ids),
        n_edges=corpus.n_edges,
        n_kinship=totals.n_kinship,
        n_incorporates_by_reference=totals.n_incorporates_by_reference,
        n_verified_textual_derivation=totals.n_verified_textual_derivation,
        n_replay_mismatch=totals.n_replay_mismatch,
        residual_addresses=tuple(residual_addresses),
        residuals=tuple(totals.residuals),
        assessments=tuple(totals.assessments),
        relations=tuple(totals.relations),
    )


def _work_id_of_pack(pack_dir: str) -> str:
    """Read the single ``work_id`` a snapshot member pack declares in its manifest."""
    import json
    from pathlib import Path

    mf = json.loads((Path(pack_dir) / "manifest.json").read_text(encoding="utf-8"))
    body = mf.get("object", mf)
    work_ids = body.get("work_ids", ())
    if not work_ids:
        raise ValueError(f"member pack {pack_dir} declares no work_ids")
    return str(work_ids[0])


__all__ = [
    "Provision",
    "EditOp",
    "EditScript",
    "DerivationResidual",
    "DerivationResult",
    "DeltaVerificationAssessment",
    "DeltaVerificationStatus",
    "DerivationEvidenceRelation",
    "RESIDUAL_REPLAY_MISMATCH",
    "compute_edit_script",
    "apply_edit_script",
    "build_kinship_edge",
    "build_incorporation_edge",
    "build_verified_derivation_edge",
    "build_verified_derivation_relation",
    "derive_model_code_edges",
    "provisions_from_locus_rows",
    "ModelCodeCorpusResult",
    "build_model_code_corpus_pack",
]


_register_delta_producer(
    __name__,
    (
        _checked_replay_witness,
        _assess_model_code_delta,
        build_verified_derivation_relation,
        derive_model_code_edges,
    ),
)
