"""B-enforcement: LS-01 mutation-boundary block-mode promotion — the
measure-then-flip safety gate for the tree frontends (task #102).

The universal apply seam (``core/apply_seam.apply_op``) is the always-on LS-01
mutation-boundary OBSERVER for every ``boundary_mode="off"`` tree profile (inc 2):
on every landed write it runs the SAME core ``audit_op_mutation_boundary`` the
in-fold env-probes run and routes any ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP``
escape witness (a write whose changed paths escaped its declared
target/migration/recovery boundary) to the SEPARATE ``AppliedOp.observations``
lane — NEVER to production ``findings``. This module is the per-frontend
measure-then-flip gate that decides whether each tree frontend's profile can be
promoted ``boundary_mode="off"`` → ``"block"`` (escapes fail loud in production
``findings``), following EE's inc-4 occupancy template: flip ONLY if the
frontend's corpus is MEASURED boundary-clean (zero escapes), so the flip is
byte-identical; otherwise KEEP observe and surface the escape as a typed report.

THE DRAIN. Each tree frontend's production apply lane (``apply_no_ops`` /
``apply_se_ops`` / ``apply_ee_ops`` / ``replay_uk_ops``) gained an additive
``seam_observations_out: list[Finding] | None`` parameter (default ``None`` = a
pure no-op: production never allocates or reads it, so byte-identity is
unconditional — the exact EE inc-4 pattern). When provided, the per-op
``AppliedOp.observations`` (the boundary witnesses) are appended verbatim. This
is the corpus boundary-cleanliness MEASUREMENT carrier.

THE MEASURED OUTCOME (this task). Driving each frontend's representative op set
(the fixtures the seam parallel-run byte-identity gates certify cover every apply
action family) through its production apply lane with the drain, plus EE's REAL
replayable corpus (measured out-of-band with the archive present — recorded in
``notes/B_ENFORCEMENT_STATUS.md`` §8):

* **NO** — representative op set: 0 escapes. Real corpus NOT replayable in this
  environment (no NO original-act source). KEEP OBSERVE (unproven-clean).
* **SE** — representative op set: 0 escapes. No production corpus replay lane /
  committed corpus exists. KEEP OBSERVE (unproven-clean).
* **EE** — representative op set: 0 escapes. The REAL replayable corpus surfaced
  escapes in observe mode that #108-EE proved were ALL ONE declaration artifact
  (a flat PEG op target vs the chapter-nested body); once
  ``_ee_resolved_boundary_prefixes`` corrected the DECLARATION (never a write) the
  escape count went to 0 over the 30/120/300-statute samples with off-vs-block
  body-hash byte-identity, so EE was PROMOTED off -> block (the one frontend that
  completed the flip; guarded by ``tests/test_ee_boundary_enforcement.py``).
* **UK** — representative op set: **0 escapes** after task #108-UK. A REPLACE on
  a missing leaf RECOVERED as an INSERT at the body root WAS read as an escape
  because UK's materializer did not thread its recovery retarget into
  ``declared_recovery_prefixes``; that instrumentation gap is now closed (UK's
  missing-leaf REPLACE→INSERT lane records the resolved write-parent path on the
  per-op carrier, surfaced on the ``MaterializeResult``, exactly like NO/EE). The
  declaration changes NO write — the recovered section is still inserted; replay
  is byte-identical. UK still KEEPS OBSERVE: no real UK corpus replay lane exists
  in this environment, so op-set-cleanliness is not a flip authorization (§8.2:
  op-set-clean ≠ corpus-clean).

So EE alone flips to block — and ONLY after its real corpus was proven clean
(#108-EE); the two op-set-clean frontends (NO, SE) cannot have their real corpora
verified here, and UK's op set is clean but has no verifiable real corpus here,
so flipping any of the three would be unsafe speculation and they KEEP OBSERVE.
This is the honest outcome of the safety-first discipline — a representative op
set can dramatically UNDER-report escapes, so only a proven-clean corpus
authorizes the flip. The ``boundary_mode`` block path is wired and ready; the
flip is one profile field per frontend once its corpus is proven clean, as EE
demonstrated.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, ClassVar, Literal, cast

from lawvm.core.mutation_boundary_proof import MUTATION_BOUNDARY_FINDING_AT_OP_CODE
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind, TextPatchKindEnum
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import TreePath, TreePaths
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.canonical_json import semantic_hash


# ── shared helpers ────────────────────────────────────────────────────────────


def _count_boundary_escapes(observations: list[Finding]) -> int:
    """Count the LS-01 boundary-escape witnesses in a drained observe lane.

    ``audit_op_mutation_boundary`` emits a ``MUTATION_BOUNDARY_FINDING_AT_OP``
    finding ONLY on an out-of-boundary escape (a within-boundary op emits
    nothing), so this count IS the per-op escape count — the measure-then-flip
    signal. Zero ⇒ the run is boundary-clean ⇒ a block flip would be
    byte-identical; non-zero ⇒ a real latent escape ⇒ keep observe.
    """
    return sum(
        1
        for f in observations
        if f.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    )


def _measure_no() -> int:
    from tests.test_no_apply_seam_parallel_run import _op_sets, _statute
    from lawvm.norway.grafter import apply_no_ops

    total = 0
    for _name, ops in _op_sets():
        obs: list[Finding] = []
        apply_no_ops(_statute(), ops, seam_observations_out=obs)
        total += _count_boundary_escapes(obs)
    return total


def _measure_se() -> int:
    from tests.test_se_apply_seam_parallel_run import _op_sets, _statute
    from lawvm.sweden.grafter import apply_se_ops

    total = 0
    for _name, ops in _op_sets():
        obs: list[Finding] = []
        apply_se_ops(_statute(), ops, seam_observations_out=obs)
        total += _count_boundary_escapes(obs)
    return total


def _measure_ee() -> int:
    from tests.test_ee_apply_seam_parallel_run import _op_sets, _statute
    from lawvm.estonia.grafter import apply_ee_ops

    total = 0
    for _name, ops in _op_sets():
        obs: list[Finding] = []
        apply_ee_ops(_statute(), ops, seam_observations_out=obs)
        total += _count_boundary_escapes(obs)
    return total


def _measure_uk() -> tuple[int, list[Finding]]:
    from tests.test_uk_apply_seam_parallel_run import _op_sets, _statute
    from lawvm.uk_legislation.replay_executor import replay_uk_ops

    total = 0
    escapes: list[Finding] = []
    for _name, ops in _op_sets():
        obs: list[Finding] = []
        replay_uk_ops(_statute(), ops, seam_observations_out=obs)
        n = _count_boundary_escapes(obs)
        total += n
        escapes.extend(
            f for f in obs if f.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
        )
    return total, escapes


# ── 1. MEASURED per-frontend escape counts drive the flip decision ────────────


def test_no_representative_op_set_is_boundary_clean() -> None:
    """NO's representative op set produces zero boundary escapes (op-set clean).

    NO is NOT flipped to block: its REAL corpus is not replayable in this
    environment (no NO original-act source), so the op-set-clean result is not a
    clean-corpus proof — keep observe (the safety-first discipline).
    """
    assert _measure_no() == 0


def test_se_representative_op_set_is_boundary_clean() -> None:
    """SE's representative op set produces zero boundary escapes (op-set clean).

    SE is NOT flipped to block: it has no production corpus replay lane /
    committed replayable corpus, so the op-set-clean result is not a clean-corpus
    proof — keep observe.
    """
    assert _measure_se() == 0


def test_ee_representative_op_set_is_boundary_clean() -> None:
    """EE's representative op set produces zero boundary escapes (op-set clean).

    The safety-first measure-then-flip lesson still holds: the tiny representative
    op set reports ZERO escapes, so op-set-cleanliness was NEVER the flip
    authorization. EE's REAL replayable corpus was what surfaced escapes in
    observe mode; #108-EE proved they were all ONE declaration artifact,
    corrected the declaration (never a write), re-measured 0 over the
    30/120/300-statute samples, and only THEN promoted EE to block. So the real
    corpus — not this op set — is what authorized EE's flip (see
    ``test_ee_frontend_promoted_to_boundary_block``).
    """
    assert _measure_ee() == 0  # op set is clean (it always was).


def test_uk_representative_op_set_is_boundary_clean_after_recovery_declaration() -> None:
    """UK's representative op set is boundary-clean once the recovery retarget is
    declared (task #108-UK closed the instrumentation gap).

    A REPLACE on a missing leaf (section "999") is RECOVERED as an INSERT at the
    body root. Previously UK's ``_uk_materialize_one`` did NOT thread that
    recovery retarget into ``MaterializeResult.declared_recovery_prefixes`` (unlike
    NO/EE), so the seam observer read the authorized body-root write as an
    UNDECLARED escape (count == 1). The missing-leaf REPLACE→INSERT recovery lane
    now records the resolved write-parent path (the body root) on the per-op
    carrier, surfaced on the ``MaterializeResult``, so the seam's always-on LS-01
    audit treats the retargeted write as in-boundary. The op set therefore now
    reports ZERO escapes — a benign instrumentation gap closed, NOT a write change
    (the recovered section is still inserted; production replay is byte-identical).

    Op-set-cleanliness still does NOT authorize a ``boundary_mode`` flip to block:
    no real UK corpus replay lane exists in this environment, so per §8.2's
    safety discipline (op-set-clean ≠ corpus-clean) UK stays OBSERVE. The flip is
    a staged step (see ``test_unproven_frontends_keep_boundary_mode_off``; EE is
    the one frontend that completed it in #108-EE —
    ``test_ee_frontend_promoted_to_boundary_block``).
    """
    count, escapes = _measure_uk()
    assert count == 0
    assert escapes == []


# ── 2. NO frontend was flipped to block (the safety-first outcome) ────────────


def test_unproven_frontends_keep_boundary_mode_off() -> None:
    """The tree frontends WITHOUT a proven-clean real corpus keep ``boundary_mode``
    "off": NO / SE / UK each build their ``ApplyProfile`` with ``boundary_mode="off"``.

    This pins the safety-first half of the measure-then-flip gate: NO/SE are
    op-set-clean but have no clean-corpus proof, and UK's op set is clean but has
    no verifiable real corpus in this environment, so NONE of the three qualifies
    for the block promotion — each stays OBSERVE. A future edit that flips any of
    these profiles to block WITHOUT first proving its corpus boundary-clean (the
    way EE did in #108-EE, see ``test_ee_frontend_promoted_to_boundary_block``)
    breaks this gate loudly.
    """
    import inspect

    import lawvm.norway.grafter as no_g
    import lawvm.sweden.grafter as se_g
    import lawvm.uk_legislation.replay_executor as uk_x

    no_src = inspect.getsource(no_g.apply_no_ops)
    se_src = inspect.getsource(se_g.apply_se_ops)
    uk_src = inspect.getsource(uk_x.UKReplayExecutor._uk_seam_apply_profile)

    for src in (no_src, se_src, uk_src):
        assert 'boundary_mode="off"' in src
        assert 'boundary_mode="block"' not in src


def test_ee_frontend_promoted_to_boundary_block() -> None:
    """EE's production profile WAS promoted ``boundary_mode`` off -> "block" (#108-EE).

    This is the other, earned half of the measure-then-flip gate: EE replayed its
    REAL corpus in observe mode, found every escape was the one chapter-nesting
    DECLARATION artifact, corrected the declaration WITHOUT changing any write
    (``_ee_resolved_boundary_prefixes``), re-measured 0 escapes over the
    30/120/300-statute samples, proved off-vs-block body-hash byte-identity, and
    only THEN flipped its ``ApplyProfile.boundary_mode`` to "block" — the second
    enforcing apply-seam gate after LS-03 occupancy. So EE alone carries
    ``boundary_mode="block"`` and NOT "off".

    The promotion is not free-floating: its corpus-clean proof and block-mode
    enforcement live in the dedicated ``tests/test_ee_boundary_enforcement.py``.
    This assertion anchors the profile marker to that guard so a future edit that
    reverts EE to observe (or promotes it without the proof) is caught here.
    """
    import importlib
    import inspect

    import lawvm.estonia.grafter as ee_g

    ee_src = inspect.getsource(ee_g.apply_ee_ops)
    assert 'boundary_mode="block"' in ee_src
    assert 'boundary_mode="off"' not in ee_src

    # The block promotion is anchored to its corpus-clean enforcement guard: the
    # declaration-correcting helper that drove the escape count to zero must
    # exist, and its dedicated block-mode enforcement test suite must import.
    assert hasattr(ee_g, "_ee_resolved_boundary_prefixes")
    importlib.import_module("tests.test_ee_boundary_enforcement")


# ── 3. The measurement drain is byte-identical (default None = no-op) ──────────


def _ee_replace(label: str, text: str) -> LegalOperation:
    return LegalOperation(
        op_id=f"r{label}",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", label),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label=label, text=text),
        source=OperationSource(statute_id="ee/amend"),
    )


def _ee_body(*sections: IRNode) -> IRStatute:
    return IRStatute(
        statute_id="ee/base",
        title="Base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=tuple(sections),
        ),
        supplements=(),
    )


def test_seam_observations_drain_is_byte_identical_to_no_drain() -> None:
    """Passing ``seam_observations_out`` does NOT change the materialized output.

    The drain is additive evidence: with it absent vs present, the production
    apply lane returns the identical materialized statute (the §2.7
    grounding-neutral invariant — observation never becomes authority, EV-04).
    """
    from lawvm.estonia.grafter import apply_ee_ops

    statute = _ee_body(
        IRNode(kind=IRNodeKind.SECTION, label="1", text="Original"),
    )
    op = _ee_replace("1", "Amended")

    without = apply_ee_ops(statute, [op])
    obs: list[Finding] = []
    with_drain = apply_ee_ops(statute, [op], seam_observations_out=obs)

    from lawvm.core.ir_helpers import structural_subtree_hash

    assert structural_subtree_hash(without.body) == structural_subtree_hash(
        with_drain.body
    )
    assert without.title == with_drain.title


# ── E3: exact-prestate cross-frontend falsification (observation only) ────────
#
# E3 deliberately lives on this existing core apply shard.  These carriers are
# private test evidence: they do not enter ``LegalAddress``, replay products, or
# any production admission/materialization owner.  The folds below remain the
# only producers of state and receipt facts; this layer merely normalizes their
# already-typed outputs so a proposed exact-address proposition can be compared
# without inventing a shared resolver.


@dataclass(frozen=True, slots=True)
class _E3ExactCandidate:
    frontend: Literal["ee", "se"]
    fixture_id: str
    exact_work_id: str
    compartment: Literal["body"]
    operation: LegalOperation
    candidate_population_root: str
    declared_read_region: TreePaths
    declared_write_region: TreePaths

    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class _E3BeforeSubject:
    value_root: str
    target_occupied: bool
    parent_occupied: bool
    target_kind: str | None
    target_key: str | None
    candidate_population_root: str

    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class _E3NormalizedOutcome:
    candidate_population_root: str
    decision: Literal["admitted", "rejected", "unresolved", "violation"]
    before_value_root: str
    candidate_value_root: str | None
    after_value_root: str
    declared_read_region: TreePaths
    declared_write_region: TreePaths
    observed_write_region: TreePaths
    boundary_status: Literal["not_run", "clean"]
    landed_write: bool
    terminal_disposition: str
    producer_reason_code: str
    residual_population_root: str
    finding_population_root: str
    receipt_footprint_root: str
    production_attempted: bool

    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class _E3CaseObservation:
    case_id: str
    ee: _E3NormalizedOutcome
    se: _E3NormalizedOutcome

    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class _E3RealWitness:
    """One production-owned E3-3 witness, retained only in test evidence."""

    frontend: Literal["ee", "se"]
    source_artifact_id: str
    work_id: str
    operation_id: str
    action: Literal["replace", "insert", "repeal", "renumber"]
    target: TreePath
    operation: LegalOperation
    payload_kind: str | None
    source_witness_present: bool
    outcome: _E3NormalizedOutcome

    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class _E3TextPatchCase:
    """One typed selector subject for the optional E3-4 tier.

    This remains a test-only evidence carrier.  The selector/cardinality
    policy is deliberately carried separately from rendered text so the test
    can distinguish a common exact-one proposition from a frontend-local
    implementation that silently broadens it.
    """

    case_id: str
    target_text: str
    selector_text: str
    replacement: str
    occurrence_mode: Literal["Auto", "First", "Last"] = "Auto"

    replay_authorized: ClassVar[bool] = False


def _e3_path(address: LegalAddress) -> TreePath:
    return tuple((str(kind), str(label)) for kind, label in address.path)


def _e3_node_kind(node: IRNode | None) -> str | None:
    if node is None:
        return None
    value = getattr(node.kind, "value", node.kind)
    return str(value)


def _e3_text_match_count(node: IRNode, match_text: str) -> int:
    """Count literal selector matches over the complete exact target subtree."""

    return node.text.count(match_text) + sum(
        _e3_text_match_count(child, match_text) for child in node.children
    )


def _e3_unique_resolve(root: IRNode, path: TreePath) -> tuple[IRNode | None, bool]:
    """Resolve one exact path without choosing a duplicate by Python order."""

    current = root
    for kind, label in path:
        matches = [
            child
            for child in current.children
            if _e3_node_kind(child) == kind and child.label == label
        ]
        if len(matches) > 1:
            return None, True
        if not matches:
            return None, False
        current = matches[0]
    return current, False


def _e3_candidate_root(fixture_id: str, operation: LegalOperation) -> str:
    payload = operation.payload
    text_patch = operation.text_patch
    return semantic_hash(
        {
            "schema": "lawvm.e3.exact_candidate_population.v1",
            "fixture_id": fixture_id,
            "operation_id": operation.op_id,
            "sequence": operation.sequence,
            "action": operation.action.value,
            "target": [[kind, label] for kind, label in operation.target.path],
            "payload_kind": _e3_node_kind(payload),
            "payload_label": payload.label if payload is not None else None,
            "payload_root": structural_subtree_hash(payload) if payload is not None else None,
            "text_patch": (
                {
                    "kind": text_patch.kind.value,
                    "selector": {
                        "match_text": text_patch.selector.match_text,
                        "occurrence": text_patch.selector.occurrence,
                        "end_occurrence": text_patch.selector.end_occurrence,
                        "end_match_text": text_patch.selector.end_match_text,
                        "occurrence_mode": text_patch.selector.occurrence_mode,
                    },
                    "replacement": text_patch.replacement,
                }
                if text_patch is not None
                else None
            ),
        }
    )


def _e3_candidate(
    frontend: Literal["ee", "se"],
    case_id: str,
    operation: LegalOperation,
) -> _E3ExactCandidate:
    target_path = _e3_path(operation.target)
    parent_path = target_path[:-1]
    if operation.action is StructuralAction.INSERT:
        read_region = (parent_path, target_path)
        write_region = (parent_path,)
    else:
        read_region = (target_path,)
        write_region = (target_path,)
    return _E3ExactCandidate(
        frontend=frontend,
        fixture_id=f"e3/{case_id}",
        exact_work_id=f"e3/{frontend}/work",
        compartment="body",
        operation=operation,
        candidate_population_root=_e3_candidate_root(f"e3/{case_id}", operation),
        declared_read_region=read_region,
        declared_write_region=write_region,
    )


def _e3_statute(frontend: Literal["ee", "se"], *, extra: bool = False) -> IRStatute:
    sections = [
        IRNode(kind=IRNodeKind.SECTION, label="1", text="Original 1."),
        IRNode(kind=IRNodeKind.SECTION, label="2", text="Original 2."),
        IRNode(kind=IRNodeKind.SECTION, label="5", text="Original 5."),
    ]
    if extra:
        sections.append(IRNode(kind=IRNodeKind.SECTION, label="9", text="Outside."))
    return IRStatute(
        statute_id=f"e3/{frontend}/work",
        title=f"E3 {frontend}",
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(sections)),
        supplements=(),
    )


def _e3_operation(
    frontend: Literal["ee", "se"],
    case_id: str,
    action: StructuralAction,
    target: LegalAddress,
    *,
    payload: IRNode | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id=f"e3-{frontend}-{case_id}",
        sequence=1,
        action=action,
        target=target,
        payload=payload,
        source=OperationSource(statute_id=f"e3/{frontend}/amendment"),
    )


def _e3_section_payload(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _e3_text_patch_operation(
    frontend: Literal["ee", "se"], case: _E3TextPatchCase
) -> LegalOperation:
    """Build one already-typed text patch without source-text interpretation."""

    base = _e3_operation(
        frontend,
        case.case_id,
        StructuralAction.TEXT_PATCH,
        LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=case.replacement,
            attrs={"old_text": case.selector_text},
        ),
    )
    return replace(
        base,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=case.selector_text,
                occurrence_mode=case.occurrence_mode,
            ),
            replacement=case.replacement,
        ),
    )


def _e3_text_statute(
    frontend: Literal["ee", "se"], target_text: str, *, outside_text: str = "Outside."
) -> IRStatute:
    return IRStatute(
        statute_id=f"e3/{frontend}/work",
        title=f"E3 {frontend} text patch",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text=target_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text=outside_text),
            ),
        ),
        supplements=(),
    )


def _e3_case_operation(
    frontend: Literal["ee", "se"], case_id: str
) -> LegalOperation:
    body_target = LegalAddress(path=(("section", "1"),))
    if case_id == "replace_occupied":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.REPLACE,
            body_target,
            payload=_e3_section_payload("1", "Amended 1."),
        )
    if case_id == "replace_absent":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.REPLACE,
            LegalAddress(path=(("section", "4"),)),
            payload=_e3_section_payload("4", "Amended 4."),
        )
    if case_id == "replace_wrong_payload":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.REPLACE,
            body_target,
            payload=IRNode(kind=IRNodeKind.CONTENT, text="wrong payload"),
        )
    if case_id == "insert_absent":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.INSERT,
            LegalAddress(path=(("section", "4"),)),
            payload=_e3_section_payload("4", "Inserted 4."),
        )
    if case_id == "insert_occupied":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.INSERT,
            body_target,
            payload=_e3_section_payload("1", "Inserted 1."),
        )
    if case_id == "repeal_occupied":
        return _e3_operation(frontend, case_id, StructuralAction.REPEAL, body_target)
    if case_id == "repeal_absent":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.REPEAL,
            LegalAddress(path=(("section", "4"),)),
        )
    if case_id == "content_identical":
        return _e3_operation(
            frontend,
            case_id,
            StructuralAction.REPLACE,
            body_target,
            payload=_e3_section_payload("1", "Original 1."),
        )
    raise AssertionError(f"unregistered E3 case: {case_id}")


def _e3_before_subject(
    candidate: _E3ExactCandidate, statute: IRStatute
) -> tuple[_E3BeforeSubject, str | None]:
    target_path = _e3_path(candidate.operation.target)
    target, ambiguous = _e3_unique_resolve(statute.body, target_path)
    parent, parent_ambiguous = _e3_unique_resolve(statute.body, target_path[:-1])
    before = _E3BeforeSubject(
        value_root=structural_subtree_hash(statute.body),
        target_occupied=target is not None,
        parent_occupied=parent is not None,
        target_kind=_e3_node_kind(target),
        target_key=target.label if target is not None else None,
        candidate_population_root=candidate.candidate_population_root,
    )
    if ambiguous or parent_ambiguous:
        return before, "ambiguous_exact_target"
    return before, None


def _e3_precondition_reason(
    candidate: _E3ExactCandidate,
    before: _E3BeforeSubject,
    statute: IRStatute,
    *,
    enforce_exact_state: bool,
) -> str | None:
    operation = candidate.operation
    if candidate.exact_work_id != statute.statute_id:
        return "wrong_work"
    if candidate.compartment != "body" or operation.target.root_kind() is not None:
        return "wrong_compartment"
    if operation.target.ordinals:
        return "unsupported_ordinal"
    if candidate.candidate_population_root != _e3_candidate_root(
        candidate.fixture_id, operation
    ):
        return "candidate_root_mismatch"
    if not operation.target.path:
        return "incomplete_target"
    if not enforce_exact_state:
        return None
    if operation.action is StructuralAction.REPLACE:
        if not before.target_occupied:
            return "target_absent"
        if operation.payload is None or _e3_node_kind(operation.payload) != "section":
            return "payload_incompatible"
    elif operation.action is StructuralAction.INSERT:
        if before.target_occupied:
            return "target_occupied"
        if not before.parent_occupied:
            return "parent_absent"
        if operation.payload is None or _e3_node_kind(operation.payload) != "section":
            return "payload_incompatible"
    elif operation.action is StructuralAction.REPEAL:
        if not before.target_occupied:
            return "target_absent"
    elif operation.action is StructuralAction.TEXT_PATCH:
        if not before.target_occupied:
            return "target_absent"
        patch = operation.text_patch
        if (
            patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or not patch.selector.match_text
            or patch.replacement is None
        ):
            return "payload_incompatible"
        if enforce_exact_state:
            target, _ambiguous = _e3_unique_resolve(
                statute.body, _e3_path(operation.target)
            )
            if target is None:
                return "target_absent"
            match_count = _e3_text_match_count(target, patch.selector.match_text)
            if match_count == 0:
                return "selector_no_match"
            if match_count != 1:
                return "selector_cardinality"
    else:
        return "unsupported_action"
    return None


def _e3_receipt_root(receipts: tuple[WriteReceipt, ...]) -> str:
    rows: list[dict[str, str | list[list[str] | str]]] = []
    for receipt in receipts:
        # Both frontend receipt carriers are the same typed WriteReceipt.  The
        # projection intentionally excludes helper/op spelling and retains only
        # the footprint proposition E3 compares.
        rows.append(
            {
                "action": str(receipt.action),
                "bound": [[kind, label] for kind, label in (receipt.bound_target_path or ())],
                "landed": [[kind, label] for kind, label in (receipt.landed_primary_path or ())],
                "created": [str(path) for path in receipt.created_paths],
                "replaced": [str(path) for path in receipt.replaced_paths],
                "removed": [str(path) for path in receipt.removed_paths],
            }
        )
    return semantic_hash({"schema": "lawvm.e3.receipt_footprint.v1", "rows": rows})


def _e3_run(
    candidate: _E3ExactCandidate,
    statute: IRStatute,
    *,
    enforce_exact_state: bool = True,
) -> _E3NormalizedOutcome:
    before, ambiguity = _e3_before_subject(candidate, statute)
    reason = ambiguity or _e3_precondition_reason(
        candidate,
        before,
        statute,
        enforce_exact_state=enforce_exact_state,
    )
    if reason is not None:
        reason_root = semantic_hash(
            {"schema": "lawvm.e3.precondition_residual.v1", "reason": reason}
        )
        return _E3NormalizedOutcome(
            candidate_population_root=candidate.candidate_population_root,
            decision="rejected" if reason != "ambiguous_exact_target" else "unresolved",
            before_value_root=before.value_root,
            candidate_value_root=None,
            after_value_root=before.value_root,
            declared_read_region=candidate.declared_read_region,
            declared_write_region=candidate.declared_write_region,
            observed_write_region=(),
            boundary_status="not_run",
            landed_write=False,
            terminal_disposition=reason,
            producer_reason_code=reason,
            residual_population_root=reason_root,
            finding_population_root=reason_root,
            receipt_footprint_root=_e3_receipt_root(()),
            production_attempted=False,
        )

    if candidate.frontend == "ee":
        from lawvm.estonia.grafter import apply_ee_ops_conserved

        receipts: list[WriteReceipt] = []
        applied = apply_ee_ops_conserved(
            statute,
            [candidate.operation],
            write_receipts_out=receipts,
        )
        after_statute = applied.statute
        accepted = applied.applied_ops
        rejected = applied.skipped_items
    else:
        from lawvm.sweden.grafter import apply_se_ops_conserved

        applied = apply_se_ops_conserved(
            statute,
            [candidate.operation],
            emit_receipts=True,
        )
        after_statute = applied.statute
        accepted = applied.applied_ops
        rejected = applied.skipped_items
        receipts = list(applied.write_receipts)

    assert len(accepted) + len(rejected) == 1
    after_root = structural_subtree_hash(after_statute.body)
    producer_reason_code = "admitted" if accepted else rejected[0].reason_code
    if accepted:
        terminal = "admitted"
        decision: Literal["admitted", "rejected", "unresolved", "violation"] = "admitted"
    elif "target_not_found" in producer_reason_code:
        terminal = "target_absent"
        decision = "rejected"
    elif "payload_missing" in producer_reason_code:
        terminal = "payload_incompatible"
        decision = "rejected"
    elif "occupied" in producer_reason_code or "block_violation" in producer_reason_code:
        terminal = "target_occupied"
        decision = "rejected"
    elif (
        candidate.operation.action is StructuralAction.INSERT
        and before.target_occupied
    ):
        # SE's strict INSERT guard is surfaced as the generic unsupported-action
        # code, while EE's occupancy gate names the block explicitly.  E3 keeps
        # the typed producer reason above and normalizes this shared proposition
        # to the exact occupancy cell.
        terminal = "target_occupied"
        decision = "rejected"
    elif "noop" in producer_reason_code:
        terminal = "content_identical"
        decision = "rejected"
    else:
        terminal = "producer_rejected"
        decision = "rejected"
    observed_region: TreePaths = ()
    if receipts:
        observed_paths: list[TreePath] = []
        for receipt in receipts:
            observed_paths.extend(receipt.declared_footprint)
        observed_region = tuple(observed_paths)
    reason_root = semantic_hash(
        {
            "schema": "lawvm.e3.producer_residual.v1",
            "reason_code": producer_reason_code,
            "terminal": terminal,
        }
    )
    return _E3NormalizedOutcome(
        candidate_population_root=candidate.candidate_population_root,
        decision=decision,
        before_value_root=before.value_root,
        candidate_value_root=after_root if accepted else None,
        after_value_root=after_root,
        declared_read_region=candidate.declared_read_region,
        declared_write_region=candidate.declared_write_region,
        observed_write_region=observed_region,
        boundary_status="clean",
        landed_write=bool(accepted) and after_root != before.value_root,
        terminal_disposition=terminal,
        producer_reason_code=producer_reason_code,
        residual_population_root=reason_root,
        finding_population_root=reason_root,
        receipt_footprint_root=_e3_receipt_root(tuple(receipts)),
        production_attempted=True,
    )


def _e3_observe_case(case_id: str) -> _E3CaseObservation:
    ee_statute = _e3_statute("ee")
    se_statute = _e3_statute("se")
    ee_candidate = _e3_candidate(
        "ee", case_id, _e3_case_operation("ee", case_id)
    )
    se_candidate = _e3_candidate(
        "se", case_id, _e3_case_operation("se", case_id)
    )
    # The fixture work id is intentionally derived from each frontend's exact
    # statute id; no ambient/global identity is consulted.
    ee_candidate = replace(ee_candidate, exact_work_id=ee_statute.statute_id)
    se_candidate = replace(se_candidate, exact_work_id=se_statute.statute_id)
    return _E3CaseObservation(
        case_id=case_id,
        # E3-1 observes the existing frontend owners even on cells whose
        # proposed exact predicate would reject before dispatch.  The strict
        # predicate itself is exercised by the guard tests below.
        ee=_e3_run(ee_candidate, ee_statute, enforce_exact_state=False),
        se=_e3_run(se_candidate, se_statute, enforce_exact_state=False),
    )


def _e3_parity_signature(outcome: _E3NormalizedOutcome) -> tuple[object, ...]:
    """Compare propositions, not frontend diagnostic spellings or roots."""

    return (
        outcome.decision,
        outcome.terminal_disposition,
        outcome.landed_write,
        outcome.declared_read_region,
        outcome.declared_write_region,
        outcome.observed_write_region,
        outcome.receipt_footprint_root,
    )


def _e3_collect_real_ee_witnesses() -> dict[str, _E3RealWitness]:
    """Capture one accepted real EE operation per structural action family.

    The parser and the conserved apply wrapper remain the only semantic owners.
    This helper merely walks the exact sequential production prestate and
    projects the first accepted ``REPLACE``/``INSERT``/``REPEAL`` operation into
    the private E3 evidence carrier.
    """

    from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
    from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops
    from lawvm.estonia.grafter_parse import parse_ee_statute

    amendment_id = "ee/120112024001"
    base_id = "ee/122122022020"
    target_title = "Meditsiiniseadme seadus"
    archive = open_rt_archive(readonly=True)
    try:
        base = parse_ee_statute(
            fetch_rt_xml(base_id.removeprefix("ee/"), archive),
            base_id,
        )
        operations = parse_ee_amendment_ops(
            fetch_rt_xml(amendment_id.removeprefix("ee/"), archive),
            amendment_id,
            target_title=target_title,
        )
        current = base
        witnesses: dict[str, _E3RealWitness] = {}
        for operation in operations:
            production = apply_ee_ops_conserved(current, [operation])
            action = operation.action.value
            if (
                action in {"replace", "insert", "repeal"}
                and production.applied_ops
                and action not in witnesses
            ):
                assert operation.source is not None
                assert operation.source.statute_id == amendment_id
                assert operation.source.raw_text
                assert operation.source.source_anchor is not None
                assert operation.source.source_anchor.source_artifact_id == amendment_id
                candidate = replace(
                    _e3_candidate(
                        "ee",
                        f"real/{amendment_id}/{operation.op_id}",
                        operation,
                    ),
                    exact_work_id=current.statute_id,
                )
                outcome = _e3_run(candidate, current, enforce_exact_state=False)
                assert outcome.production_attempted
                assert outcome.decision == "admitted"
                assert outcome.landed_write
                assert outcome.receipt_footprint_root != _e3_receipt_root(())
                witnesses[action] = _E3RealWitness(
                    frontend="ee",
                    source_artifact_id=amendment_id,
                    work_id=current.statute_id,
                    operation_id=operation.op_id,
                    action=cast(Literal["replace", "insert", "repeal"], action),
                    target=_e3_path(operation.target),
                    operation=operation,
                    payload_kind=_e3_node_kind(operation.payload),
                    source_witness_present=True,
                    outcome=outcome,
                )
            current = production.statute
        return witnesses
    finally:
        archive.close()


def _e3_collect_real_se_witnesses() -> tuple[dict[str, _E3RealWitness], _E3RealWitness]:
    """Capture accepted SE action families and one real rejected residual."""

    from lawvm.sweden.fetch import (
        load_se_official_act_from_archive,
        load_se_official_ops_from_archive,
        open_se_archive,
    )
    from lawvm.sweden.grafter import (
        apply_se_ops_conserved,
        build_se_official_base_statute,
        se_legal_operation_from_dict,
    )

    amendment_id = "2026:63"
    archive = open_se_archive(readonly=True)
    try:
        amendment = load_se_official_act_from_archive(archive, amendment_id)
        assert amendment is not None
        base_id = amendment["amended_act_sfs_id"]
        base_record = load_se_official_act_from_archive(archive, base_id)
        assert base_record is not None
        rows = load_se_official_ops_from_archive(archive, amendment_id)
        assert rows is not None
        operations = tuple(se_legal_operation_from_dict(row) for row in rows)
        current = build_se_official_base_statute(base_record)
        witnesses: dict[str, _E3RealWitness] = {}
        rejected_witness: _E3RealWitness | None = None
        for operation in operations:
            production = apply_se_ops_conserved(current, [operation], emit_receipts=True)
            action = operation.action.value
            if (
                action in {"replace", "insert", "repeal"}
                and production.applied_ops
                and action not in witnesses
            ):
                assert operation.source is not None
                assert operation.source.statute_id == amendment_id
                assert operation.source.raw_text
                candidate = replace(
                    _e3_candidate(
                        "se",
                        f"real/{amendment_id}/{operation.op_id}",
                        operation,
                    ),
                    exact_work_id=current.statute_id,
                )
                outcome = _e3_run(candidate, current, enforce_exact_state=False)
                assert outcome.production_attempted
                assert outcome.decision == "admitted"
                assert outcome.landed_write
                assert outcome.receipt_footprint_root != _e3_receipt_root(())
                witnesses[action] = _E3RealWitness(
                    frontend="se",
                    source_artifact_id=amendment_id,
                    work_id=current.statute_id,
                    operation_id=operation.op_id,
                    action=cast(Literal["replace", "insert", "repeal"], action),
                    target=_e3_path(operation.target),
                    operation=operation,
                    payload_kind=_e3_node_kind(operation.payload),
                    source_witness_present=True,
                    outcome=outcome,
                )
            elif (
                rejected_witness is None
                and not production.applied_ops
                and production.skipped_items
            ):
                candidate = replace(
                    _e3_candidate(
                        "se",
                        f"real/{amendment_id}/{operation.op_id}",
                        operation,
                    ),
                    exact_work_id=current.statute_id,
                )
                outcome = _e3_run(candidate, current, enforce_exact_state=False)
                assert outcome.production_attempted
                assert outcome.decision == "rejected"
                assert outcome.before_value_root == outcome.after_value_root
                assert not outcome.landed_write
                rejected_witness = _E3RealWitness(
                    frontend="se",
                    source_artifact_id=amendment_id,
                    work_id=current.statute_id,
                    operation_id=operation.op_id,
                    action=cast(Literal["replace", "insert", "repeal", "renumber"], action),
                    target=_e3_path(operation.target),
                    operation=operation,
                    payload_kind=_e3_node_kind(operation.payload),
                    source_witness_present=operation.source is not None
                    and bool(operation.source.raw_text),
                    outcome=outcome,
                )
            current = production.statute
        assert rejected_witness is not None
        return witnesses, rejected_witness
    finally:
        archive.close()


def test_e3_real_production_witnesses_capture_exact_prestates_and_receipts() -> None:
    """E3-3: selected archive-backed operations remain owner-produced.

    This is deliberately an evidence test.  The real parser/official-op loader
    and each jurisdiction's conserved fold produce the operations and state;
    E3 only captures the exact evolving prestate and normalizes the returned
    terminal/receipt proposition.  No shared resolver or replay authority is
    introduced.
    """

    ee = _e3_collect_real_ee_witnesses()
    se, se_rejected = _e3_collect_real_se_witnesses()
    expected_actions = {"replace", "insert", "repeal"}
    assert set(ee) == expected_actions
    assert set(se) == expected_actions
    for witnesses in (ee, se):
        for action, witness in witnesses.items():
            assert witness.frontend in {"ee", "se"}
            assert witness.source_witness_present
            assert witness.source_artifact_id
            assert witness.work_id
            assert witness.operation_id
            assert witness.action == action
            assert witness.target
            if action in {"replace", "insert"}:
                assert witness.payload_kind is not None
            assert witness.outcome.candidate_population_root.startswith("sha256:")
            assert witness.outcome.before_value_root != witness.outcome.after_value_root
            assert witness.outcome.boundary_status == "clean"
            assert witness.outcome.decision == "admitted"
            assert witness.outcome.production_attempted
    assert se_rejected.frontend == "se"
    assert se_rejected.source_witness_present
    assert se_rejected.outcome.decision == "rejected"
    assert se_rejected.outcome.before_value_root == se_rejected.outcome.after_value_root
    assert se_rejected.outcome.landed_write is False


def test_e3_real_replace_payload_kind_divergence_is_typed_counterexample() -> None:
    """The real EE/SE REPLACE witnesses are not one common payload family.

    EE's selected production replacement still carries a ``CONTENT`` payload,
    while Sweden's selected whole-section replacement carries a ``SECTION``
    payload.  The exact-node projection rejects the former as unelaborated, so
    X11 must retain this as a typed counterexample rather than erase the
    distinction or introduce a raw-content fallback.
    """

    ee = _e3_collect_real_ee_witnesses()
    se, _ = _e3_collect_real_se_witnesses()
    assert ee["replace"].payload_kind == "content"
    assert se["replace"].payload_kind == "section"
    assert ee["replace"].payload_kind != se["replace"].payload_kind


def test_e3_real_replace_payload_boundary_is_typed_and_neutral() -> None:
    """The exact-node boundary records the real payload distinction.

    The proposal below is deliberately observation-only.  It gives the EE
    ``CONTENT`` operation a target-shaped proposal so the validator can report
    the originating unelaborated payload, while Sweden's already target-shaped
    ``SECTION`` operation is accepted by the neutral projection.  This is a
    typed counterexample to a common X11 execution family, not permission to
    coerce EE content or to reread its raw clause later.
    """

    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
        validate_exact_node_replace_projection,
    )

    ee = _e3_collect_real_ee_witnesses()["replace"].operation
    se = _e3_collect_real_se_witnesses()[0]["replace"].operation

    def proposal(operation: LegalOperation) -> Replace:
        assert operation.payload is not None
        payload = operation.payload
        if payload.kind is IRNodeKind.CONTENT:
            payload = IRNode(
                kind=IRNodeKind(operation.target.leaf_kind()),
                label=operation.target.leaf_label(),
                text=payload.text,
            )
        return Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(operation.target),
            payload=cast(Any, payload),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        )

    ee_result = validate_exact_node_replace_projection(ee, proposal(ee))
    se_result = validate_exact_node_replace_projection(se, proposal(se))

    assert ee_result.value is None
    assert {
        residual.reason.split(":", 1)[0] for residual in ee_result.residuals
    } == {"operation_payload_raw_content"}
    assert se_result.value is not None
    assert se_result.residuals == ()
    assert se_result.authority.is_neutral
    assert not se_result.authority.effect_execution_authorization


def test_e3_exact_prestate_matrix_records_bounded_frontend_parity() -> None:
    """Run the E3-1 matrix through both maintained production apply folds.

    The common proposition is intentionally narrow.  The current payload-kind
    result is a real counterexample (EE accepts a content payload for a section
    replace while SE rejects it), so the test records that bounded negative
    rather than weakening a frontend or introducing a shared resolver.
    """

    cases = (
        "replace_occupied",
        "replace_absent",
        "replace_wrong_payload",
        "insert_absent",
        "insert_occupied",
        "repeal_occupied",
        "repeal_absent",
        "content_identical",
    )
    observations = tuple(_e3_observe_case(case_id) for case_id in cases)
    by_case = {observation.case_id: observation for observation in observations}
    for case_id in cases:
        observation = by_case[case_id]
        assert observation.ee.production_attempted
        assert observation.se.production_attempted
        assert observation.ee.declared_read_region == observation.se.declared_read_region
        assert observation.ee.declared_write_region == observation.se.declared_write_region
        if case_id != "replace_wrong_payload":
            assert _e3_parity_signature(observation.ee) == _e3_parity_signature(observation.se), case_id

    wrong_payload = by_case["replace_wrong_payload"]
    assert wrong_payload.ee.decision == "admitted"
    assert wrong_payload.se.decision == "rejected"
    assert wrong_payload.se.terminal_disposition == "payload_incompatible"
    assert wrong_payload.ee.terminal_disposition == "admitted"


def test_e3_rejections_are_state_preserving_and_partition_total() -> None:
    """Every exact-prestate rejection keeps the before root and one terminal."""

    for case_id in (
        "replace_absent",
        "insert_occupied",
        "repeal_absent",
        "content_identical",
    ):
        observation = _e3_observe_case(case_id)
        for outcome in (observation.ee, observation.se):
            assert outcome.decision == "rejected"
            assert outcome.before_value_root == outcome.after_value_root
            assert outcome.candidate_value_root is None
            assert outcome.landed_write is False
            assert outcome.production_attempted is True
            assert outcome.terminal_disposition
            assert outcome.receipt_footprint_root == _e3_receipt_root(())


def test_e3_exact_prestate_guard_rejects_invalid_occupancy_and_payload() -> None:
    """The proposed exact predicate rejects invalid cells before frontend apply."""

    for case_id, expected_reason in (
        ("replace_absent", "target_absent"),
        ("replace_wrong_payload", "payload_incompatible"),
        ("insert_occupied", "target_occupied"),
        ("repeal_absent", "target_absent"),
    ):
        for frontend in ("ee", "se"):
            typed_frontend: Literal["ee", "se"] = frontend
            statute = _e3_statute(typed_frontend)
            operation = _e3_case_operation(typed_frontend, case_id)
            candidate = replace(
                _e3_candidate(typed_frontend, case_id, operation),
                exact_work_id=statute.statute_id,
            )
            outcome = _e3_run(candidate, statute)
            assert outcome.production_attempted is False
            assert outcome.decision == "rejected"
            assert outcome.terminal_disposition == expected_reason
            assert outcome.before_value_root == outcome.after_value_root


def test_e3_duplicate_exact_key_is_unresolved_without_order_winner() -> None:
    """A duplicate label cannot be resolved by the first child in a tuple."""

    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        statute = IRStatute(
            statute_id=f"e3/{typed_frontend}/work",
            title="E3 duplicate",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="1", text="First."),
                    IRNode(kind=IRNodeKind.SECTION, label="1", text="Second."),
                ),
            ),
            supplements=(),
        )
        operation = _e3_case_operation(typed_frontend, "replace_occupied")
        candidate = replace(
            _e3_candidate(typed_frontend, "duplicate", operation),
            exact_work_id=statute.statute_id,
        )
        outcome = _e3_run(candidate, statute)
        assert outcome.production_attempted is False
        assert outcome.decision == "unresolved"
        assert outcome.terminal_disposition == "ambiguous_exact_target"
        assert outcome.before_value_root == outcome.after_value_root


def test_e3_exact_prestate_repeat_is_deterministic() -> None:
    """Repeated runs produce identical normalized propositions and evidence roots."""

    for case_id in (
        "replace_occupied",
        "insert_absent",
        "repeal_occupied",
        "content_identical",
    ):
        first = _e3_observe_case(case_id)
        second = _e3_observe_case(case_id)
        assert first == second


def test_e3_outside_footprint_does_not_change_the_exact_decision() -> None:
    """Changing a section outside the declared read region is non-interfering."""

    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        statute = _e3_statute(typed_frontend)
        outside = _e3_statute(typed_frontend, extra=True)
        operation = _e3_case_operation(typed_frontend, "replace_occupied")
        candidate = replace(
            _e3_candidate(typed_frontend, "outside", operation),
            exact_work_id=statute.statute_id,
        )
        outside_candidate = replace(candidate, exact_work_id=outside.statute_id)
        base = _e3_run(candidate, statute)
        changed = _e3_run(outside_candidate, outside)
        assert _e3_parity_signature(base) == _e3_parity_signature(changed)
        assert base.before_value_root != changed.before_value_root


def test_e3_candidate_root_work_and_compartment_guards_fail_before_apply() -> None:
    """Identity/compartment mismatches cannot reach either production fold."""

    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        statute = _e3_statute(typed_frontend)
        operation = _e3_case_operation(typed_frontend, "replace_occupied")
        candidate = replace(
            _e3_candidate(typed_frontend, "identity", operation),
            exact_work_id=statute.statute_id,
        )
        wrong_root = replace(candidate, candidate_population_root="sha256:" + "0" * 64)
        wrong_work = replace(candidate, exact_work_id="foreign/work")
        wrong_compartment = replace(
            candidate,
            operation=replace(
                operation,
                target=LegalAddress(path=(("section", "1"),), root="supplements"),
            ),
        )
        for tampered, reason in (
            (wrong_root, "candidate_root_mismatch"),
            (wrong_work, "wrong_work"),
            (wrong_compartment, "wrong_compartment"),
        ):
            outcome = _e3_run(tampered, statute)
            assert outcome.production_attempted is False
            assert outcome.decision == "rejected"
            assert outcome.terminal_disposition == reason
            assert outcome.before_value_root == outcome.after_value_root
            assert outcome.receipt_footprint_root == _e3_receipt_root(())


def test_e3_insert_with_absent_parent_is_unresolved_without_broadening() -> None:
    """An exact nested insert never falls back to a unique top-level label."""

    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        statute = _e3_statute(typed_frontend)
        operation = _e3_operation(
            typed_frontend,
            "insert_parent_absent",
            StructuralAction.INSERT,
            LegalAddress(path=(("chapter", "9"), ("section", "4"))),
            payload=_e3_section_payload("4", "Inserted 4."),
        )
        candidate = replace(
            _e3_candidate(typed_frontend, "insert_parent_absent", operation),
            exact_work_id=statute.statute_id,
        )
        outcome = _e3_run(candidate, statute)
        assert outcome.production_attempted is False
        assert outcome.decision == "rejected"
        assert outcome.terminal_disposition == "parent_absent"
        assert outcome.before_value_root == outcome.after_value_root


def test_e3_text_patch_exact_one_and_no_match_are_accounted() -> None:
    """E3-4: typed exact-one and no-match selector propositions stay bounded."""

    cases = (
        _E3TextPatchCase(
            case_id="text_exact_one",
            target_text="needle here.",
            selector_text="needle",
            replacement="replacement",
            occurrence_mode="First",
        ),
        _E3TextPatchCase(
            case_id="text_no_match",
            target_text="different text.",
            selector_text="needle",
            replacement="replacement",
            occurrence_mode="First",
        ),
        _E3TextPatchCase(
            case_id="text_selector_outside_target",
            target_text="target only.",
            selector_text="needle",
            replacement="replacement",
            occurrence_mode="First",
        ),
    )
    for case in cases:
        outcomes: dict[str, _E3NormalizedOutcome] = {}
        for frontend in ("ee", "se"):
            typed_frontend: Literal["ee", "se"] = frontend
            statute = _e3_text_statute(
                typed_frontend,
                case.target_text,
                outside_text="outside needle.",
            )
            operation = _e3_text_patch_operation(typed_frontend, case)
            candidate = replace(
                _e3_candidate(typed_frontend, case.case_id, operation),
                exact_work_id=statute.statute_id,
            )
            observed = _e3_run(candidate, statute, enforce_exact_state=False)
            strict = _e3_run(candidate, statute, enforce_exact_state=True)
            outcomes[frontend] = observed
            assert strict.production_attempted is (case.case_id == "text_exact_one")
            if case.case_id == "text_exact_one":
                assert strict.decision == "admitted"
                assert observed.decision == "admitted"
                assert observed.landed_write
            else:
                assert strict.production_attempted is False
                assert strict.terminal_disposition in {
                    "selector_no_match",
                    "selector_cardinality",
                }
                assert observed.decision == "rejected"
                assert observed.before_value_root == observed.after_value_root
                assert not observed.landed_write
        if case.case_id == "text_exact_one":
            assert outcomes["ee"].after_value_root == outcomes["se"].after_value_root
            assert outcomes["ee"].receipt_footprint_root != _e3_receipt_root(())
            assert outcomes["se"].receipt_footprint_root != _e3_receipt_root(())
        else:
            assert outcomes["ee"].before_value_root == outcomes["ee"].after_value_root
            assert outcomes["se"].before_value_root == outcomes["se"].after_value_root


def test_e3_text_patch_multiple_match_is_not_common_exact_one_semantics() -> None:
    """E3-4: current folds broaden a fixed-one selector; retain the counterexample."""

    case = _E3TextPatchCase(
        case_id="text_multiple_fixed_one",
        target_text="needle and needle.",
        selector_text="needle",
        replacement="replacement",
        occurrence_mode="First",
    )
    observed: dict[str, _E3NormalizedOutcome] = {}
    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        statute = _e3_text_statute(typed_frontend, case.target_text)
        operation = _e3_text_patch_operation(typed_frontend, case)
        candidate = replace(
            _e3_candidate(typed_frontend, case.case_id, operation),
            exact_work_id=statute.statute_id,
        )
        producer = _e3_run(candidate, statute, enforce_exact_state=False)
        strict = _e3_run(candidate, statute, enforce_exact_state=True)
        observed[frontend] = producer
        # The current production folds both replace every occurrence.  The
        # proposed common E3-4 predicate correctly refuses to admit the
        # cardinality-mismatched candidate before either fold runs.
        assert producer.decision == "admitted"
        assert producer.landed_write
        assert strict.production_attempted is False
        assert strict.decision == "rejected"
        assert strict.terminal_disposition == "selector_cardinality"
    assert observed["ee"].after_value_root == observed["se"].after_value_root
    assert observed["ee"].terminal_disposition == "admitted"
    assert observed["se"].terminal_disposition == "admitted"


def test_e3_text_patch_outside_footprint_is_noninterfering() -> None:
    """E3-4: unrelated text changes do not alter a fixed target decision."""

    case = _E3TextPatchCase(
        case_id="text_outside_footprint",
        target_text="needle here.",
        selector_text="needle",
        replacement="replacement",
        occurrence_mode="First",
    )
    for frontend in ("ee", "se"):
        typed_frontend: Literal["ee", "se"] = frontend
        base_statute = _e3_text_statute(typed_frontend, case.target_text)
        changed_statute = _e3_text_statute(
            typed_frontend,
            case.target_text,
            outside_text="unrelated text changed outside the exact target.",
        )
        operation = _e3_text_patch_operation(typed_frontend, case)
        base_candidate = replace(
            _e3_candidate(typed_frontend, case.case_id, operation),
            exact_work_id=base_statute.statute_id,
        )
        changed_candidate = replace(
            base_candidate,
            exact_work_id=changed_statute.statute_id,
        )
        base = _e3_run(base_candidate, base_statute, enforce_exact_state=False)
        changed = _e3_run(
            changed_candidate,
            changed_statute,
            enforce_exact_state=False,
        )
        assert base.decision == changed.decision == "admitted"
        assert base.terminal_disposition == changed.terminal_disposition == "admitted"
        assert base.declared_read_region == changed.declared_read_region
        assert base.declared_write_region == changed.declared_write_region
        assert base.receipt_footprint_root == changed.receipt_footprint_root
        assert base.before_value_root != changed.before_value_root
