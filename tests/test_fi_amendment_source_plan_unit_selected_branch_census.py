"""Process selected-cone StatuteContext/ReplayState census allowlist.

Finite AST census over the CLEAR-accepted followed bodies for the amendment
vertical selected Replace cone. Categories are evidence/accounting only —
not mint, serving, or programme-complete claims. The former temporal
``ctx.base_ir`` LEGACY-UNUSED-CARRIAGE occurrence is physically retired;
``assert_legacy_base_ir_carriage_contract`` pins absence of that carriage
on the receiving chain. The shared-temporal ``kw:state=state`` pass and
the three draft ``kw:context=ctx`` verification/admission passes remain
proved-nonfiring selected-profile terminals on the checked Replace
witnesses (Route B), not open blocks or draft-pilot deletions.

Governing: temporal receiving-chain base_ir carriage absence (authorized
capability-trim GO_IMPL). Does not claim mint/serving, §4.4 deletion,
packets B/C/D, or ``StatuteContext.base_ir`` /
``ProcessFrontendNormalizationContext.base_ir`` field deletion.
"""

import ast
import copy
import datetime as dt
import hashlib
import inspect
import sys
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import StructuralAction
import lawvm.finland.fi_dry_run_shadow as _fi_dry_run_shadow
import lawvm.finland.fi_local_execution_admission as _fi_local_admission
import lawvm.finland.process_pipeline as _process_pipeline
import lawvm.finland.process_temporal_postprocessing as _temporal_postprocess
import lawvm.finland.temporal_rewrites as _temporal_rewrites
from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentUnitCompilationCheckOutcome,
)
from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.fi_substitutions_occurrence import FI_DRAFT_AMENDING_WORK_ID
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.ops import OpType
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_formula_carriage import (
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


_REPO_ROOT = Path(__file__).resolve().parents[1]
_PROCESS_PIPELINE = (
    _REPO_ROOT / "src" / "lawvm" / "finland" / "process_pipeline.py"
)
_PROCESS_TEMPORAL = (
    _REPO_ROOT
    / "src"
    / "lawvm"
    / "finland"
    / "process_temporal_postprocessing.py"
)
_TEMPORAL_REWRITES = (
    _REPO_ROOT / "src" / "lawvm" / "finland" / "temporal_rewrites.py"
)
_PROCESS_HANDOFF = (
    _REPO_ROOT
    / "src"
    / "lawvm"
    / "finland"
    / "compiler_source_selection"
    / "process_handoff.py"
)

_OWNERS = frozenset(
    {
        "state",
        "ctx",
        "process_post_state",
        "final_state",
        "attempted_state",
        "shadow_state",
    }
)
# Discovery accounts for every owner Attribute read (no interest whitelist).
# Unknown attributes surface as uncategorized hits rather than silent omits.

_PRED_PROFILE = (
    "ordinary_candidate_dossier_requested and "
    "parent_id == FI_2026_87_AFFECTED_WORK_ID"
)
_PRED_DOSSIER = (
    "ordinary_candidate_dossier_requested and "
    "not amendment_vertical_stage_unavailable_emitted"
)
# ast.unparse may parenthesize the `not` conjunct.
_PRED_DOSSIER_UNPARSE = (
    "ordinary_candidate_dossier_requested and "
    "(not amendment_vertical_stage_unavailable_emitted)"
)
_PRED_HISTORY_BLOCKED = "shared_after_handoff+blocked_consumer"
_PRED_HISTORY_ACCEPTED = "shared_after_handoff+accepted_consumer"
# Exact structural guard for the shared temporal construction/run body.
_PRED_TEMPORAL = "not original_operation_capture_refusal_active"
_CONSTRUCTOR_BASENAMES = frozenset({"ReplayState", "StatuteContext"})

_ALLOWED_CATEGORIES = frozenset(
    {
        "RETAIN-required",
        "RETAIN-observer",
        "BYPASS-poisoned",
        "LEGACY-UNUSED-CARRIAGE",
        "OPEN-BLOCKING",
        "PROVED-NONFIRING-SELECTED-PROFILE",
    }
)

# Route B witnesses: native selected Replace profile only. Disposition is not
# a theorem for all whole-section Replace sources, histories, or sinks.
_PROVED_NONFIRING_TEMPORAL_STATE_WITNESSES: tuple[
    tuple[str, str, tuple[str, ...]],
    ...,
] = (
    ("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),
    ("2026/100", "2024/716", ("1",)),
)
# Draft context Route B reuses the same checked selected Replace pairs.
_PROVED_NONFIRING_DRAFT_CONTEXT_WITNESSES = (
    _PROVED_NONFIRING_TEMPORAL_STATE_WITNESSES
)

_TEMPORAL_STATE_PASS_KEY = (
    "_process_muutoslaki_resolved_body",
    "pass",
    "kw:state=state",
    "call:ProcessTemporalPostprocessContext",
    "shared_temporal",
)

_LEGACY_BASE_IR_KEY = (
    "_process_muutoslaki_resolved_body",
    "attr",
    "ctx.base_ir",
    "assign:temporal_postprocess/call:ProcessTemporalPostprocessContext",
    "shared_temporal",
)

# Same two checked Replace witnesses as temporal-state Route B. Absence of
# the retired temporal base_ir carriage is pinned by the LEGACY contract
# (not relabeled PROVED-NONFIRING / RETAIN by cosmetics).
_LEGACY_BASE_IR_WITNESSES = _PROVED_NONFIRING_TEMPORAL_STATE_WITNESSES

_LEGACY_REWRITE_HELPERS: tuple[str, ...] = (
    "_rewrite_lo_op_source_effective",
    "_rewrite_lo_op_source_effective_for_chapters",
)

_LEGACY_FORWARD_HELPER_BY_METHOD: dict[str, str] = {
    "apply_chapter_commencement_overrides": (
        "_rewrite_lo_op_source_effective_for_chapters"
    ),
    "apply_section_commencement_overrides": "_rewrite_lo_op_source_effective",
}

# Closed receiving-module AST pins (sha256 of whole-module ast.dump without
# attributes). Tip drift of process_pipeline, process_temporal_postprocessing,
# or temporal_rewrites invalidates the absence contract until the module is
# re-inspected and the digest updated deliberately. This is the fail-closed
# contract for effective receiving bindings — not an open list of binder
# spellings. Per-method / per-helper body pins below remain requalification
# witnesses inside those modules.
_LEGACY_RECEIVING_MODULE_AST_PINS: dict[str, str] = {
    "process_pipeline.py": (
        "0ab54a51066bf8aceccd9aecac914e85b58cb53014c429af80a8fd88192d6680"
    ),
    "process_temporal_postprocessing.py": (
        "ed55738e2751b7a8cf2541b97de86f0656340707595e2a53bf9e9e30e5a9e4d2"
    ),
    "temporal_rewrites.py": (
        "089d8ddcc5779593fbed74a4a5dd89ea08cc1d3f6e05953cf1005829593be054"
    ),
}

_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH = "receiving-module AST pin"

# Finite receiving-chain body pins (sha256 of ast.dump without attributes).
# Tip drift of any admitted context method or rewrite helper invalidates
# the absence contract until the bodies are re-inspected and the digests
# updated deliberately. No admitted context method or rewrite helper may
# carry, forward, or Name-Load temporal base_ir.
_LEGACY_CONTEXT_METHODS: frozenset[str] = frozenset(
    {
        "run",
        "reconcile_temporal_occupancy_observations",
        "collect_law_level_text_patches",
        "apply_commencement_expiry_overrides",
        "apply_chapter_commencement_overrides",
        "apply_section_commencement_overrides",
        "apply_later_effective_group_rewrites",
        "apply_kumotaan_replay_product_rewrites",
        "_emit_pure_kumotaan_injection_findings",
        "_append_scoped_commencement",
        "_commence_event",
    }
)

_LEGACY_RECEIVING_CHAIN_BODY_PINS: dict[str, str] = {
    "run": (
        "c01fd53920e0b7721b00403af81b3e97d7c2eadc3b25e0474f50fef0a59f166e"
    ),
    "reconcile_temporal_occupancy_observations": (
        "fec5c465c22dc7ee89f4d45d31671f6f61ea5cfafca8550a88e7721e97aa7c34"
    ),
    "collect_law_level_text_patches": (
        "cc8b328ba3b3e99cd868a1805cafe0fc45754316e315c788ccb4bbeab49772b8"
    ),
    "apply_commencement_expiry_overrides": (
        "4b91f3a2f306fbdff85863069ebcb9235b76dd43f7e8dc4684b80c3d6eb16328"
    ),
    "apply_chapter_commencement_overrides": (
        "75e196780a8eec252faff86f95f3fa2d4ecf424b5388557c42e664d12173a33a"
    ),
    "apply_section_commencement_overrides": (
        "130cff826063037bbac135da96b3c69c3adb51fb4d5732507522a3090e53b639"
    ),
    "apply_later_effective_group_rewrites": (
        "a1b4ad71f00331401dd88926abd92f5acaf53123957a2acd77a0634dfaf57292"
    ),
    "apply_kumotaan_replay_product_rewrites": (
        "6e765f1cfb349ff87d3d8fffa7eb438064e597d7d5540061630bcf32cb3e4b56"
    ),
    "_emit_pure_kumotaan_injection_findings": (
        "dfb6911da939e687d8a6ea6263e7d1a732dcea776dbdd8d74690065114a4dcb3"
    ),
    "_append_scoped_commencement": (
        "1be2e0833c464ae7611ced9a42283caf38b7ff469e9f8b9a9eb0e42223323827"
    ),
    "_commence_event": (
        "8f9c0e906bb9fd1779a61823345c6f8468521ba8829fdf179c1d7f8e4b0fe2e9"
    ),
    "_rewrite_lo_op_source_effective": (
        "3c069475aff97073152c2d26b15862ebc02cf689100cb06a1d4967477ae119a8"
    ),
    "_rewrite_lo_op_source_effective_for_chapters": (
        "697de6f53250237afd0cf22035a607b41212f91f9f1774b0aab1a0dc166df0d3"
    ),
}

_DRAFT_CONTEXT_PASS_KEYS: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "_process_muutoslaki_resolved_body",
        "pass",
        "kw:context=ctx",
        "call:verify_fi_draft_dry_run_transition",
        "draft_verification",
    ),
    (
        "_process_muutoslaki_resolved_body",
        "pass",
        "kw:context=ctx",
        "call:try_admit_and_commit_fi_draft_transition",
        "draft_admission",
    ),
    (
        "_process_muutoslaki_resolved_body",
        "pass",
        "kw:context=ctx",
        "call:try_admit_fi_draft_transition",
        "draft_admission",
    ),
)

_DRAFT_CONSUMER_CALLEES: tuple[str, ...] = (
    "verify_fi_draft_dry_run_transition",
    "try_admit_and_commit_fi_draft_transition",
    "try_admit_fi_draft_transition",
)

_DRAFT_FLAG_NAME = "draft_sink_requested"
_DRAFT_FLAG_INITIAL = "False"
_DRAFT_FLAG_ARMED = "amendment_id == FI_DRAFT_AMENDING_WORK_ID"
_DRAFT_PILOT_WORK_ID = "2000/1021"

# Finite accepted binding grammar for ``draft_sink_requested`` in
# ``_process_muutoslaki_resolved_body`` locals (AGENTS.md §5.1):
# exactly two direct ``Assign`` ``Name`` stores — initial False, then the
# sink-armed pilot comparison. Every other local binding of the enclosing
# flag fails closed (visited+classified, or unsupported — never silently
# skipped). String-field witnesses + three mechanism families below.
_DRAFT_FLAG_UNSUPPORTED_BINDING_HOSTILES: tuple[
    tuple[str, str, str],
    ...,
] = (
    # --- string-field / declaration-name witnesses (REWORK2 FIXED) ---
    (
        "match_as",
        (
            "        match True:\n"
            "            case draft_sink_requested:\n"
            "                pass\n"
        ),
        "match_as|unsupported.*binding",
    ),
    (
        "import_alias",
        "        from builtins import bool as draft_sink_requested\n",
        "import_alias|unsupported.*binding",
    ),
    (
        "function_def",
        (
            "        def draft_sink_requested():\n"
            "            return True\n"
        ),
        "function_def|unsupported.*binding",
    ),
    (
        "class_def",
        (
            "        class draft_sink_requested:\n"
            "            pass\n"
        ),
        "class_def|unsupported.*binding",
    ),
    # --- mechanism 1: outer bindings in expressions of another scope ---
    (
        "list_comprehension_walrus",
        "        [(draft_sink_requested := True) for _ in (0,)]\n",
        "named_expr|unsupported.*binding",
    ),
    (
        "set_comprehension_walrus",
        "        {(draft_sink_requested := True) for _ in (0,)}\n",
        "named_expr|unsupported.*binding",
    ),
    (
        "dict_comprehension_walrus",
        "        {0: (draft_sink_requested := True) for _ in (0,)}\n",
        "named_expr|unsupported.*binding",
    ),
    (
        "generator_expression_walrus",
        (
            "        tuple(\n"
            "            (draft_sink_requested := True) for _ in (0,)\n"
            "        )\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "comprehension_filter_walrus",
        (
            "        [0 for _ in (0,) "
            "if (draft_sink_requested := True)]\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "function_default_walrus",
        (
            "        def harmless("
            "value=(draft_sink_requested := True)):\n"
            "            pass\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "function_kwdefault_walrus",
        (
            "        def harmless(*"
            ", value=(draft_sink_requested := True)):\n"
            "            pass\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "async_function_default_walrus",
        (
            "        async def harmless("
            "value=(draft_sink_requested := True)):\n"
            "            pass\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "lambda_default_walrus",
        (
            "        lambda value="
            "(draft_sink_requested := True): value\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    # --- mechanism 2: incomplete executable AST field traversal ---
    (
        "call_keyword_walrus",
        "        dict(value=(draft_sink_requested := True))\n",
        "named_expr|unsupported.*binding",
    ),
    (
        "assignment_target_index_walrus",
        (
            "        box = {}\n"
            "        box[(draft_sink_requested := True)] = 0\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    (
        "try_star_assign",
        (
            "        try:\n"
            "            draft_sink_requested = True\n"
            "        except* Exception:\n"
            "            pass\n"
        ),
        r"exactly two|unsupported.*binding",
    ),
    (
        "except_type_walrus",
        (
            "        try:\n"
            "            raise ValueError()\n"
            "        except ("
            "(draft_sink_requested := True) and ValueError):\n"
            "            pass\n"
        ),
        "named_expr|unsupported.*binding",
    ),
    # --- mechanism 3: nested scope writes to the enclosing cell ---
    (
        "nested_nonlocal_cell",
        (
            "        def harmless():\n"
            "            nonlocal draft_sink_requested\n"
            "            draft_sink_requested = True\n"
            "        harmless()\n"
        ),
        "nonlocal_cell|unsupported.*binding",
    ),
    (
        "class_nonlocal_cell",
        (
            "        class Harmless:\n"
            "            nonlocal draft_sink_requested\n"
            "            draft_sink_requested = True\n"
        ),
        "nonlocal_cell|unsupported.*binding",
    ),
)

_KUMOTAAN_INJECTOR_NAMES = (
    "_inject_authorized_pure_kumotaan_repeal_ops",
    "_inject_pure_kumotaan_subsection_repeal_ops",
    "_inject_pure_kumotaan_item_repeal_ops",
)

# Synthetic temporal-ingress hostiles (johto splice on production process
# shape). Not checked selected-source artifacts.
_TEMPORAL_KUMOTAAN_GUARD_LIVENESS_CLAUSES: tuple[
    tuple[str, tuple[str, ...]],
    ...,
] = (
    ("kumotaan 1 §.", ()),
    (
        "kumotaan 1 §:n 1 momentti.",
        ("_inject_pure_kumotaan_subsection_repeal_ops",),
    ),
    (
        "kumotaan 1 §:n 1 momentin 1 kohta.",
        ("_inject_pure_kumotaan_item_repeal_ops",),
    ),
    # Explicit-chapter numeric-range path (index walk in account builder).
    ("kumotaan 4 luvun 27-39 §.", ()),
)


@dataclass(frozen=True, slots=True)
class ProcessSelectedConeAllowlistEntry:
    owner_function: str
    form: str
    receiver_or_arg: str
    consumer: str
    branch_predicate: str
    category: str
    expected_occurrence_population: int


@dataclass(frozen=True, slots=True)
class ProcessSelectedConeHit:
    owner_function: str
    form: str
    receiver_or_arg: str
    consumer: str
    branch_predicate: str
    lineno: int


def _short_call(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Call):
            return f".{func.attr}"
        if isinstance(func.value, ast.Name):
            return f"{func.value.id}.{func.attr}"
        return f".{func.attr}"
    return ast.unparse(func)


def _build_parents(fn: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(fn):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _tagged_branch(
    parents: dict[ast.AST, ast.AST], node: ast.AST
) -> tuple[tuple[str, str], ...]:
    items: list[tuple[str, str]] = []
    cur: ast.AST | None = node
    while cur in parents:
        parent = parents[cur]
        if isinstance(parent, ast.If):
            orelse_nodes: set[ast.AST] = set()
            for item in parent.orelse:
                orelse_nodes.add(item)
                for nested in ast.walk(item):
                    orelse_nodes.add(nested)
            side = "orelse" if cur in orelse_nodes else "body"
            items.append((side, ast.unparse(parent.test)))
        cur = parent
    return tuple(reversed(items))


def _nearest(
    parents: dict[ast.AST, ast.AST],
    node: ast.AST,
    pred,
) -> ast.AST | None:
    cur: ast.AST | None = node
    while cur in parents:
        parent = parents[cur]
        if pred(parent):
            return parent
        cur = parent
    return None


def _refine_consumer(
    parents: dict[ast.AST, ast.AST], node: ast.AST
) -> str:
    assign = _nearest(parents, node, lambda p: isinstance(p, ast.Assign))
    call = _nearest(parents, node, lambda p: isinstance(p, ast.Call))
    if call is None or not isinstance(call, ast.Call):
        return "local"
    cname = _short_call(call)
    if assign is not None and isinstance(assign, ast.Assign):
        targets = ",".join(ast.unparse(t) for t in assign.targets)
        outer = _nearest(
            parents,
            call,
            lambda p: isinstance(p, ast.Call) and p is not call,
        )
        if isinstance(outer, ast.Call):
            for kw in outer.keywords:
                if kw.arg and (
                    kw.value is call or call in set(ast.walk(kw.value))
                ):
                    return f"assign:{targets}/kw:{kw.arg}/call:{cname}"
        return f"assign:{targets}/call:{cname}"
    outer = _nearest(
        parents,
        call,
        lambda p: isinstance(p, ast.Call) and p is not call,
    )
    if isinstance(outer, ast.Call):
        for kw in outer.keywords:
            if kw.arg and (
                kw.value is call or call in set(ast.walk(kw.value))
            ):
                return f"kw:{kw.arg}/call:{cname}"
    return f"call:{cname}"


def _and_conjuncts(expr: ast.AST) -> tuple[ast.AST, ...]:
    """Flatten nested ``BoolOp(And)`` into conjunct expressions."""
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.And):
        out: list[ast.AST] = []
        for value in expr.values:
            out.extend(_and_conjuncts(value))
        return tuple(out)
    return (expr,)


def _profile_short_circuit_preconditions_hold(
    parents: dict[ast.AST, ast.AST], node: ast.AST
) -> bool:
    """Require ordered And short-circuit guards before the identity read.

    Finite accepted shape: ``ordinary_candidate_profile_bound =`` an And
    chain whose flattened conjuncts place both guards *before* the exact
    conjunct that owns ``node`` (the ``ctx.id`` Attribute), and that
    conjunct is the ``engine_statute_id(...)`` compare. Guard presence
    elsewhere in the expression is not enough — reordering so the identity
    read evaluates first must fail closed.
    """
    assign = _nearest(
        parents,
        node,
        lambda p: (
            isinstance(p, ast.Assign)
            and len(p.targets) == 1
            and isinstance(p.targets[0], ast.Name)
            and p.targets[0].id == "ordinary_candidate_profile_bound"
        ),
    )
    if assign is None or not isinstance(assign, ast.Assign):
        return False
    if node not in set(ast.walk(assign.value)):
        return False
    conjuncts = _and_conjuncts(assign.value)
    identity_idx: int | None = None
    for index, conjunct in enumerate(conjuncts):
        if node in set(ast.walk(conjunct)):
            identity_idx = index
            break
    if identity_idx is None:
        return False
    identity_text = ast.unparse(conjuncts[identity_idx])
    if not (
        identity_text.startswith("engine_statute_id(")
        and "FI_2026_87_AFFECTED_WORK_ID" in identity_text
    ):
        return False
    preceding = {ast.unparse(c) for c in conjuncts[:identity_idx]}
    required = {
        "ordinary_candidate_dossier_requested",
        "parent_id == FI_2026_87_AFFECTED_WORK_ID",
    }
    return required.issubset(preceding)

def _dossier_branch_side_holds(branch: tuple[tuple[str, str], ...]) -> bool:
    """Dossier reads must sit in the positive ``if`` body, not ``else``."""
    return any(
        side == "body"
        and test in {_PRED_DOSSIER, _PRED_DOSSIER_UNPARSE}
        for side, test in branch
    )


def _temporal_branch_side_holds(branch: tuple[tuple[str, str], ...]) -> bool:
    """Temporal state pass must sit in the refusal-inactive ``if`` body.

    Opposite-arm (``else``) placement under the same guard string must not
    inherit ``shared_temporal`` — Exact GO_IMPL item 4 moved-state-pass.
    """
    return any(
        side == "body" and test == _PRED_TEMPORAL for side, test in branch
    )


def _draft_sink_requested_positive_body_holds(
    parents: dict[ast.AST, ast.AST],
    node: ast.AST,
) -> bool:
    """Require draft ``context=ctx`` pass in a positive body with bare flag.

    Finite accepted shape: some enclosing ``if`` owns ``node`` inside its
    ``body`` statement subtree (not ``test``, not ``orelse``), and its
    And-flattened conjuncts include the bare name ``draft_sink_requested``
    as a necessary positive conjunct. Consumer name alone, placement in the
    guard condition, textual presence inside ``not`` / ``or`` / a sibling
    arm, or an opposite-arm move must fail closed.
    """
    cur: ast.AST | None = node
    while cur in parents:
        parent = parents[cur]
        if isinstance(parent, ast.If):
            body_nodes: set[ast.AST] = set()
            for item in parent.body:
                body_nodes.add(item)
                for nested in ast.walk(item):
                    body_nodes.add(nested)
            if cur in body_nodes:
                for conjunct in _and_conjuncts(parent.test):
                    if (
                        isinstance(conjunct, ast.Name)
                        and conjunct.id == "draft_sink_requested"
                    ):
                        return True
        cur = parent
    return False


def _history_consumer_branch_relation(
    branch: tuple[tuple[str, str], ...]
) -> str | None:
    """Map history ingress to blocked vs accepted consumer type-check body."""
    if any(
        side == "body"
        and test
        == "type(consumer_result) is FinlandStructuralReplaceConsumerBlocked"
        for side, test in branch
    ):
        return _PRED_HISTORY_BLOCKED
    if any(
        side == "body"
        and test
        == "type(consumer_result) is FinlandStructuralReplaceConsumerAccount"
        for side, test in branch
    ):
        return _PRED_HISTORY_ACCEPTED
    return None


def _classify_branch(
    branch: tuple[tuple[str, str], ...],
    *,
    consumer: str,
    parents: dict[ast.AST, ast.AST] | None = None,
    node: ast.AST | None = None,
) -> str:
    """Derive branch evidence from structure; category stays on the allowlist.

    Unexpected profile/dossier/history shapes fail closed via labels that do
    not match allowlist keys (uncategorized / population mismatch).
    """
    if "verify_fi_draft_dry_run_transition" in consumer:
        if (
            parents is not None
            and node is not None
            and _draft_sink_requested_positive_body_holds(parents, node)
        ):
            return "draft_verification"
        return "unexpected_draft_verification_branch"
    if (
        "try_admit_and_commit_fi_draft_transition" in consumer
        or "try_admit_fi_draft_transition" in consumer
    ):
        if (
            parents is not None
            and node is not None
            and _draft_sink_requested_positive_body_holds(parents, node)
        ):
            return "draft_admission"
        return "unexpected_draft_admission_branch"
    if "ordinary_candidate_profile_bound" in consumer:
        if (
            parents is not None
            and node is not None
            and _profile_short_circuit_preconditions_hold(parents, node)
        ):
            return _PRED_PROFILE
        return "unexpected_profile_shape"
    if any(
        test in {_PRED_DOSSIER, _PRED_DOSSIER_UNPARSE} for _side, test in branch
    ):
        if _dossier_branch_side_holds(branch):
            return _PRED_DOSSIER
        return "unexpected_dossier_branch_side"
    if any(
        side == "orelse"
        and test
        in {
            "unit_owned_selected_path",
            "selected_family_blocks_predecessor",
        }
        for side, test in branch
    ):
        if any(
            "observer_full_normalized_ops" in test for _side, test in branch
        ):
            return "observer_non_unit"
        if "ProcessFrontendNormalizationContext" in consumer:
            return "residual_§4.4"
        if "compile_amendment_ops" in consumer:
            return "residual_§4.4"
        if any(
            "draft_section_attempt_recorder" in test for _side, test in branch
        ):
            return "observer_non_unit"
        return "residual_§4.4"
    if any(
        "draft_section_attempt_recorder" in test for _side, test in branch
    ):
        return "observer_non_unit"
    if any("checked_handoff is not None" in test for _side, test in branch):
        if (
            consumer
            == "call:_build_checked_transition_history_process_evidence"
        ):
            relation = _history_consumer_branch_relation(branch)
            if relation is not None:
                return relation
            return "unexpected_history_consumer_branch"
        return "shared_after_handoff"
    if any(test == _PRED_TEMPORAL for _side, test in branch):
        if _temporal_branch_side_holds(branch):
            return "shared_temporal"
        return "unexpected_temporal_branch_side"
    if any(
        "final_candidate_admission.rejected_items" in test
        for _side, test in branch
    ):
        return "shared_apply_rollback"
    if any(
        "retain_composition_process_evidence" in test
        for _side, test in branch
    ):
        return "shared_composition"
    if any(
        "compiler_source_handoff" in test
        or "SelectedHandoff" in test
        or "not _selected_handoff_ready" in test
        or "should_apply" in test
        or "precompile_selection" in test
        for _side, test in branch
    ):
        return "shared_admission"
    return "shared"


def _branch_predicate_for(
    parents: dict[ast.AST, ast.AST],
    node: ast.AST,
    *,
    consumer: str,
) -> str:
    return _classify_branch(
        _tagged_branch(parents, node),
        consumer=consumer,
        parents=parents,
        node=node,
    )


def _record_owner_alias(
    *,
    target: str,
    source: str,
    owner_names: set[str],
    alias_of: dict[str, str],
) -> None:
    if source not in owner_names or target in _OWNERS:
        return
    canonical = alias_of.get(source, source)
    owner_names.add(target)
    alias_of[target] = canonical


def _is_constructor_call(
    func: ast.AST, constructor_names: set[str]
) -> bool:
    full = ast.unparse(func)
    if full in constructor_names:
        return True
    if full.endswith(tuple(f".{name}" for name in _CONSTRUCTOR_BASENAMES)):
        return True
    return False


def _owner_names_in(expr: ast.AST, owner_names: set[str]) -> tuple[str, ...]:
    found: list[str] = []
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name) and sub.id in owner_names:
            found.append(sub.id)
    return tuple(found)


def _discover_function_hits(
    fn: ast.FunctionDef, *, owner_function: str
) -> list[ProcessSelectedConeHit]:
    parents = _build_parents(fn)
    hits: list[ProcessSelectedConeHit] = []
    # Local aliases of owner names remain discoverable. First pass collects
    # Assign + AnnAssign aliases and local constructor import aliases so
    # unordered ast.walk still sees them.
    owner_names: set[str] = set(_OWNERS)
    alias_of: dict[str, str] = {}
    constructor_names: set[str] = set(_CONSTRUCTOR_BASENAMES)
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Name)
        ):
            _record_owner_alias(
                target=node.targets[0].id,
                source=node.value.id,
                owner_names=owner_names,
                alias_of=alias_of,
            )
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
            and isinstance(node.value, ast.Name)
        ):
            _record_owner_alias(
                target=node.target.id,
                source=node.value.id,
                owner_names=owner_names,
                alias_of=alias_of,
            )
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _CONSTRUCTOR_BASENAMES:
                    constructor_names.add(alias.asname or alias.name)

    def _is_owner_name(name: str) -> bool:
        return name in owner_names

    # Recognized forms claim the exact owner Name Load nodes they cover.
    # Any remaining owner Load is a blocking unsupported-escape residual —
    # finite grammar with checked remainder, not an open dataflow analysis.
    claimed_owner_loads: set[int] = set()

    def _claim_owner_loads(*nodes: ast.AST) -> None:
        for root in nodes:
            for sub in ast.walk(root):
                if (
                    isinstance(sub, ast.Name)
                    and isinstance(sub.ctx, ast.Load)
                    and _is_owner_name(sub.id)
                ):
                    claimed_owner_loads.add(id(sub))

    def _emit(
        *,
        form: str,
        receiver_or_arg: str,
        consumer: str,
        node: ast.AST,
    ) -> None:
        hits.append(
            ProcessSelectedConeHit(
                owner_function=owner_function,
                form=form,
                receiver_or_arg=receiver_or_arg,
                consumer=consumer,
                branch_predicate=_branch_predicate_for(
                    parents, node, consumer=consumer
                ),
                lineno=getattr(node, "lineno", 0),
            )
        )

    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            if (
                len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Name)
                and node.targets[0].id in alias_of
            ):
                alias = node.targets[0].id
                _emit(
                    form="bind",
                    receiver_or_arg=alias,
                    consumer=f"alias_of:{alias_of[alias]}",
                    node=node,
                )
                _claim_owner_loads(node.value)
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in _OWNERS:
                    _emit(
                        form="bind",
                        receiver_or_arg=target.id,
                        consumer=(
                            "from:"
                            + ast.unparse(node.value).split("(", 1)[0][:50]
                        ),
                        node=node,
                    )
                    # Direct owner←owner rebind claims the RHS Name Load;
                    # nested loads stay for Attribute/Call handlers.
                    if isinstance(node.value, ast.Name):
                        _claim_owner_loads(node.value)
        if isinstance(node, ast.AnnAssign):
            if (
                isinstance(node.target, ast.Name)
                and node.value is not None
                and isinstance(node.value, ast.Name)
                and node.target.id in alias_of
            ):
                alias = node.target.id
                _emit(
                    form="bind",
                    receiver_or_arg=alias,
                    consumer=f"alias_of:{alias_of[alias]}",
                    node=node,
                )
                _claim_owner_loads(node.value)
            if (
                isinstance(node.target, ast.Name)
                and node.target.id in _OWNERS
                and node.value is not None
            ):
                _emit(
                    form="bind",
                    receiver_or_arg=node.target.id,
                    consumer=(
                        "from:"
                        + ast.unparse(node.value).split("(", 1)[0][:50]
                    ),
                    node=node,
                )
                if isinstance(node.value, ast.Name):
                    _claim_owner_loads(node.value)
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _CONSTRUCTOR_BASENAMES:
                    surface = alias.asname or alias.name
                    _emit(
                        form="import",
                        receiver_or_arg=surface,
                        consumer=f"from:{node.module}",
                        node=node,
                    )
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "with_ir"
                and isinstance(node.func.value, ast.Name)
                and _is_owner_name(node.func.value.id)
            ):
                surface = node.func.value.id
                _emit(
                    form="with_ir",
                    receiver_or_arg=f"{surface}.with_ir",
                    consumer="fold_commit",
                    node=node,
                )
                _claim_owner_loads(node.func.value)
            if _is_constructor_call(node.func, constructor_names):
                _emit(
                    form="construct",
                    receiver_or_arg=ast.unparse(node.func),
                    consumer="local",
                    node=node,
                )
            call_name = _short_call(node)
            for arg in node.args:
                if isinstance(arg, ast.Name) and _is_owner_name(arg.id):
                    _emit(
                        form="pass",
                        receiver_or_arg=f"pos:{arg.id}",
                        consumer=f"call:{call_name}",
                        node=node,
                    )
                    _claim_owner_loads(arg)
                elif isinstance(arg, ast.Starred):
                    for surface in _owner_names_in(arg.value, owner_names):
                        _emit(
                            form="unsupported_escape",
                            receiver_or_arg=f"starred:{surface}",
                            consumer=f"call:{call_name}",
                            node=node,
                        )
                    _claim_owner_loads(arg.value)
            for kw in node.keywords:
                if kw.arg is None and kw.value is not None:
                    for surface in _owner_names_in(kw.value, owner_names):
                        _emit(
                            form="unsupported_escape",
                            receiver_or_arg=f"kwargs_star:{surface}",
                            consumer=f"call:{call_name}",
                            node=node,
                        )
                    _claim_owner_loads(kw.value)
                elif (
                    kw.arg
                    and isinstance(kw.value, ast.Name)
                    and _is_owner_name(kw.value.id)
                ):
                    _emit(
                        form="pass",
                        receiver_or_arg=f"kw:{kw.arg}={kw.value.id}",
                        consumer=f"call:{call_name}",
                        node=node,
                    )
                    _claim_owner_loads(kw.value)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and _is_owner_name(node.value.id)
        ):
            parent = parents.get(node)
            if isinstance(parent, ast.Call) and parent.func is node:
                # Method call site: only with_ir has an owned special emission
                # (claimed above). Other methods leave the receiver unclaimed
                # so the remainder residual fires.
                continue
            consumer = _refine_consumer(parents, node)
            _emit(
                form="attr",
                receiver_or_arg=f"{node.value.id}.{node.attr}",
                consumer=consumer,
                node=node,
            )
            _claim_owner_loads(node.value)
        if isinstance(node, ast.Compare):
            text = ast.unparse(node)
            if text.startswith("type(") and (
                "ReplayState" in text or "StatuteContext" in text
            ):
                _emit(
                    form="typecheck",
                    receiver_or_arg=text,
                    consumer="local",
                    node=node,
                )
                _claim_owner_loads(node)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and node.args
            and isinstance(node.args[0], ast.Name)
            and _is_owner_name(node.args[0].id)
        ):
            _emit(
                form="unsupported_escape",
                receiver_or_arg=f"getattr:{node.args[0].id}",
                consumer="local",
                node=node,
            )
            _claim_owner_loads(node.args[0])

    # Checked remainder: every owner Load must be claimed by a recognized form.
    for node in ast.walk(fn):
        if not (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and _is_owner_name(node.id)
            and id(node) not in claimed_owner_loads
        ):
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.Call):
            consumer = f"call:{_short_call(parent)}"
        elif isinstance(parent, ast.Attribute):
            consumer = _refine_consumer(parents, parent)
        else:
            consumer = (
                f"expr:{type(parent).__name__}" if parent is not None else "local"
            )
        _emit(
            form="unsupported_escape",
            receiver_or_arg=f"unowned_load:{node.id}",
            consumer=consumer,
            node=node,
        )
    return hits

def _load_function(source: str, *, filename: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source, filename=filename)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"missing function {name} in {filename}")


def discover_process_selected_cone_hits(
    *,
    process_pipeline_source: str | None = None,
    process_handoff_source: str | None = None,
) -> list[ProcessSelectedConeHit]:
    """Discover recognized state/context forms in the followed selected cone."""
    pipeline_src = (
        process_pipeline_source
        if process_pipeline_source is not None
        else _PROCESS_PIPELINE.read_text(encoding="utf-8")
    )
    handoff_src = (
        process_handoff_source
        if process_handoff_source is not None
        else _PROCESS_HANDOFF.read_text(encoding="utf-8")
    )
    hits: list[ProcessSelectedConeHit] = []
    pipeline_tree = ast.parse(
        pipeline_src, filename=str(_PROCESS_PIPELINE)
    )
    for node in pipeline_tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in {"ReplayState", "StatuteContext"}:
                    hits.append(
                        ProcessSelectedConeHit(
                            owner_function="process_pipeline",
                            form="import",
                            receiver_or_arg=alias.name,
                            consumer=f"from:{node.module}",
                            branch_predicate="shared",
                            lineno=node.lineno,
                        )
                    )
    root = _load_function(
        pipeline_src,
        filename=str(_PROCESS_PIPELINE),
        name="_process_muutoslaki_resolved_body",
    )
    history = _load_function(
        pipeline_src,
        filename=str(_PROCESS_PIPELINE),
        name="_build_checked_transition_history_process_evidence",
    )
    handoff = _load_function(
        handoff_src,
        filename=str(_PROCESS_HANDOFF),
        name="evaluate_selected_process_handoff_gates",
    )
    hits.extend(
        _discover_function_hits(
            root, owner_function="_process_muutoslaki_resolved_body"
        )
    )
    hits.extend(
        _discover_function_hits(
            history,
            owner_function="_build_checked_transition_history_process_evidence",
        )
    )
    hits.extend(
        _discover_function_hits(
            handoff,
            owner_function="evaluate_selected_process_handoff_gates",
        )
    )
    return hits


def _hit_match_key(hit: ProcessSelectedConeHit) -> tuple:
    return (
        hit.owner_function,
        hit.form,
        hit.receiver_or_arg,
        hit.consumer,
        hit.branch_predicate,
    )



ALLOWLIST_ENTRIES = (
    ProcessSelectedConeAllowlistEntry(
        owner_function='process_pipeline',
        form='import',
        receiver_or_arg='ReplayState',
        consumer='from:lawvm.finland.statute',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[327]
    ProcessSelectedConeAllowlistEntry(
        owner_function='evaluate_selected_process_handoff_gates',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[466]
    ProcessSelectedConeAllowlistEntry(
        owner_function='evaluate_selected_process_handoff_gates',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='call:_finland_work_canonical_id',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[466]
    ProcessSelectedConeAllowlistEntry(
        owner_function='evaluate_selected_process_handoff_gates',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='call:SelectedHandoffGateRefusal',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[473]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_build_checked_transition_history_process_evidence',
        form='typecheck',
        receiver_or_arg='type(process_post_state) is not ReplayState',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[1256]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_build_checked_transition_history_process_evidence',
        form='pass',
        receiver_or_arg='pos:process_post_state',
        consumer='call:type',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[1256]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_build_checked_transition_history_process_evidence',
        form='attr',
        receiver_or_arg='process_post_state.ir',
        consumer='assign:process_post_snapshot/call:ImmutableIRStateSnapshot',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[1261]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_build_checked_transition_history_process_evidence',
        form='attr',
        receiver_or_arg='process_post_state.revision',
        consumer='assign:checkpoint/call:HistoryIngressProcessCheckpointExpectation',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[1267]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='state',
        consumer='from:process_call.state',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[2605]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='assign:composition_initial_snapshot/call:ImmutableIRStateSnapshot',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[2628]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='ctx',
        consumer='from:process_call.ctx',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[2644]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:fi_member_slot_account_requested/call:engine_statute_id',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[2996]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:ctx=ctx',
        consumer='call:evaluate_selected_process_handoff_gates',
        branch_predicate='shared_admission',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[3338]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:state',
        consumer='call:_finish_process_amendment',
        branch_predicate='shared_admission',
        category='RETAIN-required',
        expected_occurrence_population=5,
    ),  # L[maintained-missing-binding(+seeded terminal), gate-refusal, acquire-missing, selected-publish]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.title',
        consumer='assign:acquired/call:ProcessAcquisitionContext',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[4075]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.issue_date',
        consumer='assign:acquired/call:ProcessAcquisitionContext',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[4076]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.title',
        consumer='assign:route_rejection/call:ProcessRouteRejectionContext',
        branch_predicate='shared_admission',
        category='RETAIN-required',
        expected_occurrence_population=2,
    ),  # L[4156, 4218]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:state',
        consumer='call:_finish_and_publish_selected',
        branch_predicate='shared_admission',
        category='RETAIN-required',
        expected_occurrence_population=3,
    ),  # L[4199, 4264, 4334]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.title',
        consumer='call:_accepted_route_should_use_vts_side_repeal_only',
        branch_predicate='shared_admission',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[4206]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.title',
        consumer='assign:precompile_selection/call:ProcessPrecompileSelectionContext',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[4285]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:state=state',
        consumer='call:ProcessFrontendNormalizationContext',
        branch_predicate='residual_§4.4',
        category='BYPASS-poisoned',
        expected_occurrence_population=1,
    ),  # L[5082]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.base_ir',
        consumer='assign:phase2_result/call:ProcessFrontendNormalizationContext',
        branch_predicate='residual_§4.4',
        category='BYPASS-poisoned',
        expected_occurrence_population=1,
    ),  # L[5087]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:ops/call:ProcessStructuralPrepareContext',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5378]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:ordinary_candidate_profile_bound/call:engine_statute_id',
        branch_predicate='ordinary_candidate_dossier_requested and parent_id == FI_2026_87_AFFECTED_WORK_ID',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[5420]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='local',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=2,
    ),  # L[5504, 5523]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:state',
        consumer='call:compile_amendment_ops',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[5506]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:observer_compile_result/call:compile_amendment_ops',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[5516]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:state',
        consumer='call:compile_amendment_ops',
        branch_predicate='residual_§4.4',
        category='BYPASS-poisoned',
        expected_occurrence_population=1,
    ),  # L[5548]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:compile_result/call:compile_amendment_ops',
        branch_predicate='residual_§4.4',
        category='BYPASS-poisoned',
        expected_occurrence_population=1,
    ),  # L[5558]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='kw:current_affected_work_id/call:engine_statute_id',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5952]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='assign:initial_snapshot/call:_ConsumerBeforeSnapshot',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5955]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='assign:transition_context/call:FinlandStructuralReplaceTransitionContext',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5960]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='assign:e2_capture/call:begin_finland_e2_capture_buffer',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5971]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='assign:seal_result/call:seal_finland_structural_replace_transition_population',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5978]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='assign:seal_result/call:seal_finland_structural_replace_transition_population',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[5979]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:process_post_state=state',
        consumer='call:_build_checked_transition_history_process_evidence',
        branch_predicate=_PRED_HISTORY_BLOCKED,
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # blocked consumer history ingress
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:process_post_state=state',
        consumer='call:_build_checked_transition_history_process_evidence',
        branch_predicate=_PRED_HISTORY_ACCEPTED,
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # accepted consumer history ingress
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='state',
        consumer='from:state.with_ir',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6088]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='with_ir',
        receiver_or_arg='state.with_ir',
        consumer='fold_commit',
        branch_predicate='shared_after_handoff',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6088]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.base_xml_bytes',
        consumer='assign:source_population/call:build_fi_2026_87_source_history_population',
        branch_predicate='ordinary_candidate_dossier_requested and not amendment_vertical_stage_unavailable_emitted',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6270]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.base_xml_bytes',
        consumer='assign:actual_affected_hash/call:hashlib.sha256',
        branch_predicate='ordinary_candidate_dossier_requested and not amendment_vertical_stage_unavailable_emitted',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6282]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='call:FiHistoricalSourceResidual',
        branch_predicate='ordinary_candidate_dossier_requested and not amendment_vertical_stage_unavailable_emitted',
        category='RETAIN-observer',
        expected_occurrence_population=2,
    ),  # L[6326, 6328]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6595]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6596]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='shadow_state',
        consumer='from:replace',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6688]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:state',
        consumer='call:replace',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6688]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='assign:shadow_state/kw:ir/call:_copy.deepcopy',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6690]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='assign:shadow_state/call:replace',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6691]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:state=shadow_state',
        consumer='call:ApplyOpsRequest',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6707]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:ctx=ctx',
        consumer='call:ApplyOpsRequest',
        branch_predicate='observer_non_unit',
        category='RETAIN-observer',
        expected_occurrence_population=1,
    ),  # L[6707]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='final_state',
        consumer='from:_apply_ops_to_tree_typed',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6775]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:state=state',
        consumer='call:ApplyOpsRequest',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6776]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:ctx=ctx',
        consumer='call:ApplyOpsRequest',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6776]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='call:ImmutableIRStateSnapshot',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[6976]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.revision',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=2,
    ),  # L[6977, 7529]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='final_state',
        consumer='from:replace',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=2,
    ),  # L[6978, 7563]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:final_state',
        consumer='call:replace',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=2,
    ),  # L[6978, 7563]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:context=ctx',
        consumer='call:verify_fi_draft_dry_run_transition',
        branch_predicate='draft_verification',
        category='PROVED-NONFIRING-SELECTED-PROFILE',
        expected_occurrence_population=1,
    ),  # Route B: draft verification body retained; nonfiring on checked witnesses
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:context=ctx',
        consumer='call:try_admit_and_commit_fi_draft_transition',
        branch_predicate='draft_admission',
        category='PROVED-NONFIRING-SELECTED-PROFILE',
        expected_occurrence_population=1,
    ),  # Route B: draft admission+commit body retained; nonfiring on checked witnesses
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:context=ctx',
        consumer='call:try_admit_fi_draft_transition',
        branch_predicate='draft_admission',
        category='PROVED-NONFIRING-SELECTED-PROFILE',
        expected_occurrence_population=1,
    ),  # Route B: draft admission-only body retained; nonfiring on checked witnesses
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='kw:state=state',
        consumer='call:ProcessTemporalPostprocessContext',
        branch_predicate='shared_temporal',
        category='PROVED-NONFIRING-SELECTED-PROFILE',
        expected_occurrence_population=1,
    ),  # L[7259] Route B: stage entry retained; kumotaan live-state nonfiring on checked witnesses
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='ctx.id',
        consumer='assign:temporal_postprocess/call:ProcessTemporalPostprocessContext',
        branch_predicate='shared_temporal',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7262]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='composition_attempted_state',
        consumer='alias_of:final_state',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7315]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='attempted_state',
        consumer='from:final_state',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7322]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='final_state',
        consumer='from:state',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7376]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.revision',
        consumer='call:replace',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7402]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='attempted_state.revision',
        consumer='call:replace',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7403]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.revision',
        consumer='call:replace',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7404]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='state.ir',
        consumer='call:closed_ir_projection',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7406]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='attempted_state.ir',
        consumer='call:closed_ir_projection',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7409]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='call:closed_ir_projection',
        branch_predicate='shared_apply_rollback',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7412]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:final_state',
        consumer='call:.govern_all',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7480]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='bind',
        receiver_or_arg='final_state',
        consumer='from:_run_process_stage',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7493]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:final_state',
        consumer='call:normalize_process_apply_fold',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7495]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='assign:returned_snapshot/call:ImmutableIRStateSnapshot',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7524]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='assign:projected_ir/call:strip_fi_projection_markers',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7558]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='local',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7559]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='call:payload_realization_findings',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7576]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='composition_attempted_state.ir',
        consumer='assign:attempted_snapshot/call:ImmutableIRStateSnapshot',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7652]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.ir',
        consumer='assign:returned_snapshot/call:ImmutableIRStateSnapshot',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7655]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='composition_attempted_state.revision',
        consumer='assign:emission_projection_account/call:FiProcessEmissionProjectionAccount',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7670]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.revision',
        consumer='assign:emission_projection_account/call:FiProcessEmissionProjectionAccount',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7672]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='composition_attempted_state.revision',
        consumer='assign:result_builder.composition_process_evidence/call:FinlandCompositionProcessEvidence',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7679]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='attr',
        receiver_or_arg='final_state.revision',
        consumer='assign:result_builder.composition_process_evidence/call:FinlandCompositionProcessEvidence',
        branch_predicate='shared_composition',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7681]
    ProcessSelectedConeAllowlistEntry(
        owner_function='_process_muutoslaki_resolved_body',
        form='pass',
        receiver_or_arg='pos:final_state',
        consumer='call:_finish_and_publish_selected',
        branch_predicate='shared',
        category='RETAIN-required',
        expected_occurrence_population=1,
    ),  # L[7739]
)



def assert_process_selected_cone_census(
    hits: list[ProcessSelectedConeHit] | None = None,
) -> list[ProcessSelectedConeHit]:
    """Fail closed on uncategorized, stale, or multiply-owned hits."""
    discovered = (
        hits if hits is not None else discover_process_selected_cone_hits()
    )
    for entry in ALLOWLIST_ENTRIES:
        assert entry.category in _ALLOWED_CATEGORIES, entry
        assert entry.expected_occurrence_population >= 1, entry

    allow_by_key: dict[tuple, ProcessSelectedConeAllowlistEntry] = {}
    for entry in ALLOWLIST_ENTRIES:
        key = _hit_match_key_from_entry(entry)
        assert key not in allow_by_key, f"duplicate allowlist ownership: {key}"
        allow_by_key[key] = entry

    grouped: dict[tuple, list[ProcessSelectedConeHit]] = defaultdict(list)
    for hit in discovered:
        if hit.form == "unsupported_escape":
            raise AssertionError(
                f"UNSUPPORTED-ESCAPE blocking residual: {hit}"
            )
        grouped[_hit_match_key(hit)].append(hit)

    uncategorized = sorted(
        key for key in grouped if key not in allow_by_key
    )
    assert not uncategorized, (
        "UNCATEGORIZED process selected-cone hits:\n"
        + "\n".join(repr(k) for k in uncategorized)
    )

    stale = sorted(key for key in allow_by_key if key not in grouped)
    assert not stale, (
        "stale allowlist entries with zero tip occurrences:\n"
        + "\n".join(repr(k) for k in stale)
    )

    for key, entry in allow_by_key.items():
        observed = len(grouped[key])
        assert observed == entry.expected_occurrence_population, (
            f"occurrence population mismatch for {key}: "
            f"expected {entry.expected_occurrence_population}, got {observed}"
        )
    return discovered


def _hit_match_key_from_entry(
    entry: ProcessSelectedConeAllowlistEntry,
) -> tuple:
    return (
        entry.owner_function,
        entry.form,
        entry.receiver_or_arg,
        entry.consumer,
        entry.branch_predicate,
    )


def test_process_selected_cone_census_unmodified_tip_categorized() -> None:
    """Unmodified tip selected cone: every hit has unique allowlist ownership."""
    hits = assert_process_selected_cone_census()
    assert hits
    categories = {e.category for e in ALLOWLIST_ENTRIES}
    assert "RETAIN-required" in categories
    assert "RETAIN-observer" in categories
    assert "BYPASS-poisoned" in categories
    assert "PROVED-NONFIRING-SELECTED-PROFILE" in categories
    assert "OUT-OF-SCOPE-DRAFT-ADMISSION" not in categories
    assert "OUT-OF-SCOPE-DRAFT-VERIFICATION" not in categories
    # Temporal base_ir carriage retirement removed the sole
    # LEGACY-UNUSED-CARRIAGE tip occurrence; the absence contract owns
    # that proof. Do not relabel it PROVED-NONFIRING.
    assert "LEGACY-UNUSED-CARRIAGE" not in categories
    # Route B replaced the sole former OPEN-BLOCKING tip entry and the three
    # draft OUT-OF-SCOPE residuals; keep residual accounting explicit rather
    # than asserting a global "no residuals".
    assert "OPEN-BLOCKING" not in categories
    temporal_state = [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) == _TEMPORAL_STATE_PASS_KEY
    ]
    assert len(temporal_state) == 1
    assert temporal_state[0].category == "PROVED-NONFIRING-SELECTED-PROFILE"
    draft_context = [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) in _DRAFT_CONTEXT_PASS_KEYS
    ]
    assert len(draft_context) == 3
    assert {e.category for e in draft_context} == {
        "PROVED-NONFIRING-SELECTED-PROFILE"
    }
    assert {e.branch_predicate for e in draft_context} == {
        "draft_verification",
        "draft_admission",
    }
    # R3: profile vs dossier predicates stay split.
    profile = [
        e
        for e in ALLOWLIST_ENTRIES
        if e.branch_predicate == _PRED_PROFILE
    ]
    dossier = [
        e
        for e in ALLOWLIST_ENTRIES
        if e.branch_predicate == _PRED_DOSSIER
    ]
    assert profile and all(e.category == "RETAIN-observer" for e in profile)
    assert dossier and all(e.category == "RETAIN-observer" for e in dossier)
    assert profile[0].branch_predicate != dossier[0].branch_predicate
    # History helper both call loci retained, distinguished by consumer branch.
    history_passes = [
        e
        for e in ALLOWLIST_ENTRIES
        if e.consumer
        == "call:_build_checked_transition_history_process_evidence"
        and e.form == "pass"
    ]
    assert {e.branch_predicate for e in history_passes} == {
        _PRED_HISTORY_BLOCKED,
        _PRED_HISTORY_ACCEPTED,
    }
    assert all(e.expected_occurrence_population == 1 for e in history_passes)
    # Route-entry checker body is not a followed root.
    assert all(
        e.owner_function != "_check_fixed_date_plan_route_entry"
        for e in ALLOWLIST_ENTRIES
    )


def test_process_selected_cone_profile_dossier_predicate_split() -> None:
    """Profile identity read is not gated by the dossier unavailable flag."""
    hits = discover_process_selected_cone_hits()
    profile_hits = [
        h
        for h in hits
        if "ordinary_candidate_profile_bound" in h.consumer
        and h.receiver_or_arg == "ctx.id"
    ]
    dossier_hits = [
        h for h in hits if h.branch_predicate == _PRED_DOSSIER
    ]
    assert len(profile_hits) == 1
    assert profile_hits[0].branch_predicate == _PRED_PROFILE
    assert dossier_hits
    assert all(h.branch_predicate == _PRED_DOSSIER for h in dossier_hits)


def _with_substituted_process_pipeline(
    monkeypatch: pytest.MonkeyPatch, mutated: str
) -> tuple[str, Callable[..., str]]:
    """In-memory substitute process_pipeline source; restore via real read."""
    path = _PROCESS_PIPELINE.resolve()
    real_read_text: Callable[..., str] = Path.read_text
    original = real_read_text(path, encoding="utf-8")

    def _read_text(
        self: Path,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> str:
        if self.resolve() == path:
            return mutated
        return real_read_text(
            self, encoding=encoding, errors=errors, newline=newline
        )

    monkeypatch.setattr(Path, "read_text", _read_text)
    return original, real_read_text


def test_hostile_constructor_insertion_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _PROCESS_PIPELINE
    needle = "    state = process_call.state\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _census_probe = ReplayState(ir=state.ir)\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|construct"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_unlisted_state_read_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = state.revision  # census unlisted read probe\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_whole_context_helper_escape_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = _census_unlisted_helper(context=ctx)\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_duplicate_retained_read_into_compile_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moving/copying a retained fold read into compile args must not inherit."""
    path = _PROCESS_PIPELINE
    needle = "            compile_result = compile_amendment_ops(\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        "            _ = state.ir  # duplicated retained fold read\n" + needle,
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_alias_receiver_rebinding_is_discovered_or_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Local receiver alias of state must not silently escape the census."""
    path = _PROCESS_PIPELINE
    needle = "    state = process_call.state\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    alias = state\n    _ = alias.ir\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
        escaped = base.replace(
            needle,
            needle + '    _ = getattr(state, "ir")\n',
            1,
        )
        with pytest.raises(AssertionError, match="UNSUPPORTED-ESCAPE"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=escaped
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def _profile_bound_assign_span(source: str) -> str:
    """Exact source span of the profile-bound assignment (lineno-based)."""
    tree = ast.parse(source)
    for fn in tree.body:
        if (
            isinstance(fn, ast.FunctionDef)
            and fn.name == "_process_muutoslaki_resolved_body"
        ):
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id
                    == "ordinary_candidate_profile_bound"
                ):
                    lines = source.splitlines(keepends=True)
                    start = node.lineno - 1
                    end = node.end_lineno or node.lineno
                    span = "".join(lines[start:end])
                    assert source.count(span) == 1
                    return span
    raise AssertionError("ordinary_candidate_profile_bound assign missing")


def test_hostile_profile_guards_removed_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stripping profile short-circuit guards must not keep the profile label."""
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    span = _profile_bound_assign_span(base)
    stripped = (
        "    ordinary_candidate_profile_bound = (\n"
        "        engine_statute_id(ctx.id) == FI_2026_87_AFFECTED_WORK_ID\n"
        "    )\n"
    )
    mutated = base.replace(span, stripped, 1)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(
            AssertionError,
            match="UNCATEGORIZED|unexpected_profile|population|stale",
        ):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_dossier_moved_to_else_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moving dossier body into else must not keep the positive dossier predicate."""
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    tree = ast.parse(base)
    target: ast.If | None = None
    for fn in tree.body:
        if (
            isinstance(fn, ast.FunctionDef)
            and fn.name == "_process_muutoslaki_resolved_body"
        ):
            for node in ast.walk(fn):
                if isinstance(node, ast.If) and ast.unparse(node.test) in {
                    _PRED_DOSSIER,
                    _PRED_DOSSIER_UNPARSE,
                }:
                    target = node
                    break
    assert target is not None
    lines = base.splitlines(keepends=True)
    start = target.lineno - 1
    end = target.end_lineno or target.lineno
    span = "".join(lines[start:end])
    assert base.count(span) == 1
    # Keep the original condition; move body into else; leave pass in body.
    moved = ast.If(
        test=target.test,
        body=[ast.Pass()],
        orelse=list(target.body),
    )
    lead = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
    moved_src = ast.unparse(moved)
    moved_block = "".join(
        (lead + line + "\n") if line else "\n"
        for line in moved_src.splitlines()
    )
    mutated = base.replace(span, moved_block, 1)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(
            AssertionError,
            match="UNCATEGORIZED|unexpected_dossier|population|stale",
        ):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_temporal_state_pass_moved_to_else_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Balanced move of temporal construction into the refusal-active else.

    Exact GO_IMPL item 4: opposite-arm placement must not keep
    ``shared_temporal`` / the proved-nonfiring state-pass disposition.
    """
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    # Balanced textual move matching the acceptance counterexample: keep the
    # guard, leave ``pass`` in the body, and shift construction/run to else.
    needle = (
        "    if not original_operation_capture_refusal_active:\n"
        "        temporal_postprocess = ProcessTemporalPostprocessContext(\n"
    )
    assert base.count(needle) == 1
    moved = base.replace(
        needle,
        "    if not original_operation_capture_refusal_active:\n"
        "        pass\n"
        "    else:\n"
        "        temporal_postprocess = ProcessTemporalPostprocessContext(\n",
        1,
    )
    ast.parse(moved)
    control = assert_process_selected_cone_census(
        discover_process_selected_cone_hits()
    )
    assert len(control) == 97
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, moved
    )
    try:
        with pytest.raises(
            AssertionError,
            match=(
                "UNCATEGORIZED|unexpected_temporal|population|stale"
            ),
        ):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=moved
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_temporal_state_pass_duplicated_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Added/duplicated temporal ``state=state`` pass must fail census population."""
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    needle = (
        "        temporal_postprocess = ProcessTemporalPostprocessContext(\n"
    )
    assert base.count(needle) == 1
    # Minimal second constructor in the same refusal-inactive body: same
    # ``kw:state=state`` / ``call:ProcessTemporalPostprocessContext`` key.
    duplicated = base.replace(
        needle,
        "        _census_dup_temporal = ProcessTemporalPostprocessContext(\n"
        "            state=state,\n"
        "        )\n"
        + needle,
        1,
    )
    ast.parse(duplicated)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, duplicated
    )
    try:
        with pytest.raises(AssertionError, match="population|UNCATEGORIZED"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=duplicated
                )
            )
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_blocked_history_moved_to_accepted_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Balanced move: blocked history into accepted branch must fail closed."""
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    # Unique contextual needles — the two history assigns are text-identical.
    blocked_needle = (
        "            if type(consumer_result) is "
        "FinlandStructuralReplaceConsumerBlocked:\n"
        "                # Selected-domain unresolved required effects "
        "continue as history\n"
        "                # evidence: keep the original unchanged process "
        "state, withhold the\n"
        "                # fold, and retain genuine positive/negative "
        "terminals. Selected-\n"
        "                # family AmendmentOps were already excluded by "
        "partition.\n"
        "                result_builder.checked_transition_history_evidence "
        "= (\n"
        "                    _build_checked_transition_history_process_"
        "evidence(\n"
    )
    assert base.count(blocked_needle) == 1
    blocked_pass = (
        "            if type(consumer_result) is "
        "FinlandStructuralReplaceConsumerBlocked:\n"
        "                pass\n"
    )
    # After the accepted history assignment closes, duplicate it once.
    accepted_close = (
        "                        process_post_state=state,\n"
        "                    )\n"
        "                )\n"
        "            else:\n"
        '                raise TypeError("checked consumer result has '
        'unknown species")\n'
    )
    assert base.count(accepted_close) == 1
    accepted_dup = (
        "                        process_post_state=state,\n"
        "                    )\n"
        "                )\n"
        "                result_builder.checked_transition_history_evidence "
        "= (\n"
        "                    _build_checked_transition_history_process_"
        "evidence(\n"
        "                        checked_handoff=checked_handoff,\n"
        "                        checked_plan=checked_plan,\n"
        "                        expected_source_wave=expected_source_wave,\n"
        "                        seal_result=seal_result,\n"
        "                        transition_context=transition_context,\n"
        "                        member_effect_population=population,\n"
        "                        consumer_result=consumer_result,\n"
        "                        initial_snapshot=initial_snapshot,\n"
        "                        process_post_state=state,\n"
        "                    )\n"
        "                )\n"
        "            else:\n"
        '                raise TypeError("checked consumer result has '
        'unknown species")\n'
    )
    # Replace blocked branch body first; then duplicate accepted ingress.
    # Truncate blocked needle through the assignment opener and replace the
    # whole blocked if-body via a unique prefix-to-elif window.
    blocked_window_start = base.index(blocked_needle)
    elif_marker = (
        "            elif type(consumer_result) is "
        "FinlandStructuralReplaceConsumerAccount:\n"
    )
    blocked_window_end = base.index(elif_marker, blocked_window_start)
    mutated = (
        base[:blocked_window_start]
        + blocked_pass
        + base[blocked_window_end:]
    )
    mutated = mutated.replace(accepted_close, accepted_dup, 1)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(
            AssertionError,
            match=(
                "UNCATEGORIZED|unexpected_history|population|stale|"
                r"shared_after_handoff\+blocked"
            ),
        ):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_unlisted_real_context_field_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Declared StatuteContext field omitted from allowlist must surface."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = ctx.base_body_xml_bytes\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_annotated_state_alias_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AnnAssign alias of state must not silently escape discovery."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    alias: object = state\n    _ = alias.ir\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_starred_whole_context_escape_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Star-unpack of whole context must be a blocking unsupported escape."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = _census_unlisted_helper(*(ctx,))\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNSUPPORTED-ESCAPE"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_local_aliased_state_constructor_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Local ImportFrom alias of ReplayState must still detect construction."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle
        + "    from lawvm.finland.statute import ReplayState as RS\n"
        + "    _ = RS(ir=None)\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(
            AssertionError, match="UNCATEGORIZED|construct|population"
        ):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_profile_identity_before_guards_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reordering so ctx.id evaluates before And guards must fail closed.

    Intact expression remains the passing control; membership of the same
    conjuncts in a set is not enough — order to the exact read matters.
    """
    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    # Control: unmodified tip still categorizes.
    assert_process_selected_cone_census()
    span = _profile_bound_assign_span(base)
    reordered = (
        "    ordinary_candidate_profile_bound = (\n"
        "        engine_statute_id(ctx.id) == FI_2026_87_AFFECTED_WORK_ID\n"
        "        and ordinary_candidate_dossier_requested\n"
        "        and parent_id == FI_2026_87_AFFECTED_WORK_ID\n"
        "    )\n"
    )
    mutated = base.replace(span, reordered, 1)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(
            AssertionError,
            match="UNCATEGORIZED|unexpected_profile|population|stale",
        ):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_tuple_whole_context_escape_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unstarred tuple wrap of whole context is an unsupported owner escape."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = _census_unlisted_helper((ctx,))\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNSUPPORTED-ESCAPE"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_destructured_state_alias_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tuple-destructure alias of state must not silently escape discovery."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    alias, = (state,)\n    _ = alias.ir\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNSUPPORTED-ESCAPE"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_hostile_unknown_owner_method_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Method attr is owned only with a special emission (with_ir); else residual."""
    path = _PROCESS_PIPELINE
    needle = "    ctx = process_call.ctx\n"
    base = path.read_text(encoding="utf-8")
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "    _ = state._census_unlisted_method()\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNSUPPORTED-ESCAPE"):
            assert_process_selected_cone_census()
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def _formula_request(amendment_id: str, parent_id: str, labels: tuple[str, ...]):
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=labels,
    )


def _parent_context(parent_id: str) -> StatuteContext:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    if parent_xml is None:
        pytest.skip(f"parent {parent_id} not present in local farchive")
    return StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)


def _require_bundle(amendment_id: str, parent_id: str):
    store = get_corpus_store()
    bundle = construct_selected_compiler_source_process_handoff(
        store, amendment_id=amendment_id, parent_id=parent_id
    )
    if bundle is None:
        pytest.skip(f"no selected-family bundle for {amendment_id}→{parent_id}")
    return bundle


def _process(*, amendment_id: str, parent_id: str, labels: tuple[str, ...]):
    bundle = _require_bundle(amendment_id, parent_id)
    ctx = _parent_context(parent_id)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
    )
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=bundle,
            source_formula_occurrence_request=_formula_request(
                amendment_id, parent_id, labels
            ),
        ),
        sinks=sinks,
    )
    return result, sinks


def test_unit_owned_normalize_compile_poison_nonregress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unit-owned selected path still poisons normalize/compile (S1/S2)."""
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    counts = {"normalize": 0, "compile": 0}

    def _boom_normalize(*_a, **_k):
        counts["normalize"] += 1
        raise AssertionError("normalize must stay poisoned on unit-owned path")

    def _boom_compile(*_a, **_k):
        counts["compile"] += 1
        raise AssertionError("compile must stay poisoned on unit-owned path")

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _boom_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _boom_compile)
    result, _sinks = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert type(result) is FinlandProcessPhaseResult
    assert FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0


def test_residual_section_4_4_history_still_runs_normalize_compile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Honest outside-profile compatibility retains normalize/compile.

    Grounded in ``maintained_selected_family_requirement_set`` returning None
    for the pair (not a disclosure flag on a maintained pair). Disclosure
    retains residual §4.4 reachability without deleting capability.
    """
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    outside_amendment = "2019/222"
    outside_parent = "2004/699"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=outside_amendment, parent_id=outside_parent
        )
        is None
    )
    counts = {"normalize": 0, "compile": 0}
    real_normalize = norm_mod.ProcessFrontendNormalizationContext.run
    real_compile = compile_mod.compile_amendment_ops

    def _count_normalize(self, *a, **k):
        counts["normalize"] += 1
        return real_normalize(self, *a, **k)

    def _count_compile(*a, **k):
        counts["compile"] += 1
        return real_compile(*a, **k)

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _count_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _count_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _count_compile)
    ctx = _parent_context(outside_parent)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
    )
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=outside_amendment,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=outside_parent,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
            explicit_outside_selected_family_compatibility=True,
        ),
        sinks=sinks,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert counts["normalize"] >= 1
    assert counts["compile"] >= 1


def test_hostile_normalize_compile_across_unit_owned_guard_poisoned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invoking compile on the unit-owned path trips runtime poison.

    Also substitutes source that moves ``compile_amendment_ops(state)`` into
    the unit-owned ``if`` body and asserts the process census fails closed.
    """
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    def _boom_normalize(*_a, **_k):
        raise AssertionError("normalize crossed unit-owned guard")

    def _boom_compile(*_a, **_k):
        raise AssertionError("compile crossed unit-owned guard")

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _boom_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _boom_compile)

    path = _PROCESS_PIPELINE
    base = path.read_text(encoding="utf-8")
    needle = (
        "    if selected_family_blocks_predecessor:\n"
        "        # Poison ProcessFrontendNormalizationContext.run as authority for\n"
        "        # member meaning on maintained selected-family attempts (success or\n"
        "        # fail-closed). Outside-profile compatibility retains normalize.\n"
        "        ops = []\n"
    )
    assert base.count(needle) == 1
    mutated = base.replace(
        needle,
        needle + "        compile_amendment_ops(state)\n",
        1,
    )
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, mutated
    )
    try:
        with pytest.raises(AssertionError, match="UNCATEGORIZED|population"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=mutated
                )
            )
        real_owns = pipeline_mod._amendment_vertical_unit_owns_selected_subject

        def _owns_then_cross(**kwargs: Any) -> bool:
            owned = real_owns(**kwargs)
            if owned:
                # Drive the poisoned compile binding; args are irrelevant
                # because the monkeypatched boom raises first.
                compile_fn: Any = pipeline_mod.compile_amendment_ops
                compile_fn(None)
            return owned

        monkeypatch.setattr(
            pipeline_mod,
            "_amendment_vertical_unit_owns_selected_subject",
            _owns_then_cross,
        )
        with pytest.raises(Exception) as raised:
            _process(
                amendment_id="2026/87",
                parent_id="2023/127",
                labels=FINLAND_SOURCE_FORMULA_LABELS,
            )
        chain: list[BaseException] = []
        cur: BaseException | None = raised.value
        while cur is not None and cur not in chain:
            chain.append(cur)
            cur = cur.__cause__ or cur.__context__
        assert any(
            isinstance(err, AssertionError)
            and "compile crossed unit-owned" in str(err)
            for err in chain
        ), chain
    finally:
        assert real_read_text(path, encoding="utf-8") == original


def test_unit_module_foreign_state_census_nonregress() -> None:
    """S2 unit-package census remains closed (does not scan process branch)."""
    from tests.test_fi_amendment_source_plan_unit_owned_redirect import (
        _unit_modules_foreign_state_census_hits,
    )

    assert _unit_modules_foreign_state_census_hits() == []


def test_followed_roots_exclude_route_entry_checker_body() -> None:
    """Route-entry checker body is TERMINAL-TYPED-INPUT, not followed."""
    source = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {
        n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)
    }
    assert "_check_fixed_date_plan_route_entry" in functions
    root = functions["_process_muutoslaki_resolved_body"]
    assert not any(
        isinstance(n, ast.FunctionDef)
        and n.name == "_check_fixed_date_plan_route_entry"
        for n in ast.walk(root)
    )
    calls = [
        n
        for n in ast.walk(root)
        if isinstance(n, ast.Call)
        and ast.unparse(n.func) == "_check_fixed_date_plan_route_entry"
    ]
    assert len(calls) == 1


class _TemporalStateTouched(AssertionError):
    """Tripwire: live ReplayState consultation during temporal kumotaan."""


def _temporal_state_pass_allowlist_entry() -> ProcessSelectedConeAllowlistEntry:
    matches = [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) == _TEMPORAL_STATE_PASS_KEY
    ]
    assert len(matches) == 1, matches
    return matches[0]


def _assert_empty_selector_builder_skips_state_loads() -> None:
    """Mechanism pin: builder call ≠ state Load when selectors/ranges empty."""

    class _TripwireState:
        def __getattribute__(self, name: str) -> Any:
            raise _TemporalStateTouched(name)

    account = _temporal_postprocess._build_kumotaan_target_candidate_account(
        labels=[],
        chapter_section_map=None,
        state=cast(ReplayState, _TripwireState()),
        amendment_id="probe/empty-selector",
        default_effective_date=dt.date(2026, 1, 1),
        primary_ownership=(),
        numeric_ranges=(),
    )
    assert account.candidates == ()
    assert account.numeric_ranges == ()


def _assert_nonempty_selector_builder_loads_state() -> None:
    """Guard for empty-selector distinction: nonempty labels do Load state."""

    reads: list[str] = []

    class _TripwireState:
        def __getattribute__(self, name: str) -> Any:
            reads.append(name)
            raise _TemporalStateTouched(name)

    with pytest.raises(_TemporalStateTouched):
        _temporal_postprocess._build_kumotaan_target_candidate_account(
            labels=["1"],
            chapter_section_map=None,
            state=cast(ReplayState, _TripwireState()),
            amendment_id="probe/nonempty-selector",
            default_effective_date=dt.date(2026, 1, 1),
            primary_ownership=(),
            numeric_ranges=(),
        )
    assert "provision_index" in reads


def _run_temporal_state_profile_case(
    *,
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    johto_override: str | None,
) -> dict[str, Any]:
    """Drive production process path with temporal tripwire instrumentation.

    Nonclaim: does not settle Route A pre-apply ``process_call.state`` vs
    ``final_state`` binding. Stage entry remains reachable; only kumotaan
    live-state consultation / product mutation is under proof.
    """
    from tests.test_fi_amendment_source_plan_unit_owned_redirect import (
        _poison_normalize_and_compile,
    )

    poison = _poison_normalize_and_compile(monkeypatch)
    active: dict[str, Any] = {
        "stage": 0,
        "kumotaan": 0,
        "accounts": 0,
        "reads": [],
        "injectors": [],
        "restored": 0,
        "clause": johto_override,
        "selectors": None,
    }

    class Tripwire:
        def __getattribute__(self, name: str) -> Any:
            active["reads"].append(name)
            raise _TemporalStateTouched(name)

    original_run = _temporal_postprocess.ProcessTemporalPostprocessContext.run
    original_kumotaan = (
        _temporal_postprocess.ProcessTemporalPostprocessContext
        .apply_kumotaan_replay_product_rewrites
    )
    original_account = _temporal_postprocess._build_kumotaan_target_candidate_account
    original_injectors = {
        name: getattr(_temporal_postprocess, name)
        for name in _KUMOTAAN_INJECTOR_NAMES
    }

    def wrapped_run(self: Any) -> None:
        active["stage"] += 1
        frame = inspect.currentframe()
        assert frame is not None
        caller = frame.f_back
        try:
            while (
                caller is not None
                and caller.f_code.co_name != "_process_muutoslaki_resolved_body"
            ):
                caller = caller.f_back
            assert caller is not None
            assert caller.f_locals["unit_owned_selected_path"] is True
            assert (
                caller.f_locals["original_operation_capture_refusal_active"]
                is False
            )
        finally:
            del caller
            del frame
        old_state = self.state
        self.state = Tripwire()
        try:
            return original_run(self)
        finally:
            self.state = old_state
            active["restored"] += 1

    def wrapped_account(**kwargs: Any) -> Any:
        active["accounts"] += 1
        active["selectors"] = (
            tuple(kwargs["labels"]),
            kwargs["chapter_section_map"],
            kwargs["numeric_ranges"],
        )
        if johto_override is None:
            assert not kwargs["labels"]
            assert not kwargs["chapter_section_map"]
            assert not kwargs["numeric_ranges"]
        result = original_account(**kwargs)
        if johto_override is None:
            assert not result.candidates
            assert not result.numeric_ranges
            assert not result.accepted
        return result

    def wrapped_kumotaan(self: Any) -> None:
        active["kumotaan"] += 1
        assert self.lo_ops_out is not None
        assert self.amendment_effective_date is not None
        assert not any(
            ownership.action is OpType.REPEAL
            for ownership in self.primary_timeline_ownership
        )
        before = copy.deepcopy(
            (
                self.lo_ops_out,
                self.process_findings,
                self.commencement_expiry_override_notes,
                self.amendment_temporal_events,
                self.compiled_ops_out,
            )
        )
        old_johto = self.johto
        if johto_override is not None:
            self.johto = johto_override
        try:
            result = original_kumotaan(self)
            after = (
                self.lo_ops_out,
                self.process_findings,
                self.commencement_expiry_override_notes,
                self.amendment_temporal_events,
                self.compiled_ops_out,
            )
            if johto_override is None:
                assert before == after
            return result
        finally:
            self.johto = old_johto

    def injector_wrapper(name: str, original: Callable[..., Any]) -> Callable[..., Any]:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            active["injectors"].append(name)
            return original(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "run",
        wrapped_run,
    )
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_kumotaan_replay_product_rewrites",
        wrapped_kumotaan,
    )
    monkeypatch.setattr(
        _temporal_postprocess,
        "_build_kumotaan_target_candidate_account",
        wrapped_account,
    )
    for name, original in original_injectors.items():
        monkeypatch.setattr(
            _temporal_postprocess,
            name,
            injector_wrapper(name, original),
        )

    touched = False
    result = None
    try:
        result, _sinks = _process(
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
        )
    except SelectedCompilerSourceCompilationFailure as failure:
        assert isinstance(failure.__cause__, _TemporalStateTouched), failure
        touched = True
    except _TemporalStateTouched:
        raise AssertionError(
            "temporal state tripwire escaped without SelectedCompilerSource"
            "CompilationFailure wrapper"
        ) from None

    assert active["stage"] == 1
    assert active["kumotaan"] == 1
    assert active["accounts"] == 1
    assert active["restored"] == 1
    assert poison == {"normalize": 0, "compile": 0}
    active["touched"] = touched
    active["result"] = result
    return active


def assert_proved_nonfiring_selected_profile_disposition(
    monkeypatch: pytest.MonkeyPatch,
    *,
    witnesses: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        _PROVED_NONFIRING_TEMPORAL_STATE_WITNESSES
    ),
) -> None:
    """Qualify the allowlist terminal only with matching native proofs.

    A missing, skipped, mismatched, or failed witness must not leave the
    PROVED-NONFIRING-SELECTED-PROFILE label standing alone.
    """
    entry = _temporal_state_pass_allowlist_entry()
    assert entry.category == "PROVED-NONFIRING-SELECTED-PROFILE"
    assert entry.expected_occurrence_population == 1
    assert witnesses == _PROVED_NONFIRING_TEMPORAL_STATE_WITNESSES, (
        "disposition witnesses must match the checked selected Replace "
        f"profile; got {witnesses!r}"
    )
    _assert_empty_selector_builder_skips_state_loads()
    for amendment_id, parent_id, labels in witnesses:
        active = _run_temporal_state_profile_case(
            monkeypatch=monkeypatch,
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
            johto_override=None,
        )
        assert active["touched"] is False
        assert active["reads"] == []
        assert active["injectors"] == []
        result = active["result"]
        assert result is not None
        unit_check = result.amendment_vertical_shadow_observations[0].unit_check
        assert (
            unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
        )


def test_temporal_state_proved_nonfiring_native_witnesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both checked Replace witnesses: stage runs; kumotaan state nonfiring."""
    assert_proved_nonfiring_selected_profile_disposition(monkeypatch)


def test_temporal_state_proved_nonfiring_mismatched_witnesses_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleted/mismatched witness set must not qualify the terminal."""
    with pytest.raises(AssertionError, match="disposition witnesses"):
        assert_proved_nonfiring_selected_profile_disposition(
            monkeypatch,
            witnesses=(("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),),
        )


@pytest.mark.parametrize(
    ("clause", "expected_injectors"),
    _TEMPORAL_KUMOTAAN_GUARD_LIVENESS_CLAUSES,
    ids=("section", "subsection", "item", "chapter_numeric_range"),
)
def test_temporal_kumotaan_guard_liveness_trips_state(
    monkeypatch: pytest.MonkeyPatch,
    clause: str,
    expected_injectors: tuple[str, ...],
) -> None:
    """Synthetic kumotaan ingress on the same process shape does hit state."""
    active = _run_temporal_state_profile_case(
        monkeypatch=monkeypatch,
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        johto_override=clause,
    )
    assert active["touched"] is True
    assert active["reads"]
    assert "provision_index" in active["reads"] or "resolve" in active["reads"]
    assert tuple(active["injectors"]) == expected_injectors


def test_temporal_empty_selector_builder_call_is_not_state_load() -> None:
    """Account-builder call with empty selectors does not Load live state."""
    _assert_empty_selector_builder_skips_state_loads()
    _assert_nonempty_selector_builder_loads_state()


def test_temporal_unconditional_state_read_fails_native_nonfiring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Future unconditional temporal state Load must fail the positive probe."""
    original_account = _temporal_postprocess._build_kumotaan_target_candidate_account

    def leaky_account(**kwargs: Any) -> Any:
        _ = kwargs["state"].provision_index
        return original_account(**kwargs)

    # Install before the profile harness captures original_account so the
    # wrapped builder still consults live state even with empty selectors.
    monkeypatch.setattr(
        _temporal_postprocess,
        "_build_kumotaan_target_candidate_account",
        leaky_account,
    )
    active = _run_temporal_state_profile_case(
        monkeypatch=monkeypatch,
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        johto_override=None,
    )
    assert active["touched"] is True
    assert "provision_index" in active["reads"]
    assert active["injectors"] == []


def test_shared_temporal_identity_and_legacy_carriage_preserved() -> None:
    """Shared-temporal keeps ctx.id RETAIN; temporal base_ir carriage is absent."""
    temporal = [
        e
        for e in ALLOWLIST_ENTRIES
        if e.branch_predicate == "shared_temporal"
    ]
    by_receiver = {e.receiver_or_arg: e for e in temporal}
    assert by_receiver["kw:state=state"].category == (
        "PROVED-NONFIRING-SELECTED-PROFILE"
    )
    assert by_receiver["ctx.id"].category == "RETAIN-required"
    assert "ctx.base_ir" not in by_receiver
    assert_legacy_base_ir_carriage_contract()
    draft = [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) in _DRAFT_CONTEXT_PASS_KEYS
    ]
    assert len(draft) == 3
    assert all(
        e.category == "PROVED-NONFIRING-SELECTED-PROFILE" for e in draft
    )
    assert "OUT-OF-SCOPE-DRAFT-ADMISSION" not in {
        e.category for e in ALLOWLIST_ENTRIES
    }
    assert "OUT-OF-SCOPE-DRAFT-VERIFICATION" not in {
        e.category for e in ALLOWLIST_ENTRIES
    }


class _LegacyBaseIrTouched(AssertionError):
    """Tripwire: semantic consultation of carried temporal base_ir."""


def _legacy_base_ir_allowlist_matches() -> list[ProcessSelectedConeAllowlistEntry]:
    """Live allowlist rows for the retired temporal base_ir key (must be empty)."""
    return [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) == _LEGACY_BASE_IR_KEY
    ]


def _helper_base_ir_param_names(fn: ast.FunctionDef) -> list[str]:
    """Parameter names equal to ``base_ir`` on a rewrite helper."""
    names: list[str] = []
    for arg in (*fn.args.args, *fn.args.kwonlyargs):
        if arg.arg == "base_ir":
            names.append(arg.arg)
    if fn.args.vararg is not None and fn.args.vararg.arg == "base_ir":
        names.append(fn.args.vararg.arg)
    if fn.args.kwarg is not None and fn.args.kwarg.arg == "base_ir":
        names.append(fn.args.kwarg.arg)
    return names


def _context_base_ir_field_nodes(cls: ast.ClassDef) -> list[ast.AST]:
    """Class-body field bindings named ``base_ir``."""
    fields: list[ast.AST] = []
    for node in cls.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "base_ir"
        ):
            fields.append(node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "base_ir":
                    fields.append(node)
                    break
    return fields


def _legacy_direct_scope_target_names(target: ast.AST) -> set[str]:
    """Bare names bound by a direct assignment/delete target (not attrs)."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for elt in target.elts:
            names.update(_legacy_direct_scope_target_names(elt))
        return names
    if isinstance(target, ast.Starred):
        return _legacy_direct_scope_target_names(target.value)
    return set()


def _legacy_direct_scope_bound_name_occurrences(
    stmt: ast.stmt,
) -> list[str] | None:
    """Binding-name occurrences for one admitted direct-scope statement.

    Returns a list (multiplicity preserved: two import aliases of the same
    local name are two occurrences). Returns ``[]`` for admitted non-binders
    (``Expr``, ``Pass``). Returns ``None`` for compound or otherwise
    unsupported statement forms — callers must fail closed when those forms
    conceal a watched binding rather than treat them as an empty population.
    """
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    if isinstance(stmt, ast.Assign):
        names: list[str] = []
        for target in stmt.targets:
            names.extend(sorted(_legacy_direct_scope_target_names(target)))
        return names
    if isinstance(stmt, ast.AnnAssign):
        return sorted(_legacy_direct_scope_target_names(stmt.target))
    if isinstance(stmt, ast.AugAssign):
        return sorted(_legacy_direct_scope_target_names(stmt.target))
    if isinstance(stmt, ast.Delete):
        names = []
        for target in stmt.targets:
            names.extend(sorted(_legacy_direct_scope_target_names(target)))
        return names
    if isinstance(stmt, ast.Import):
        return [_import_alias_bound_name(alias) for alias in stmt.names]
    if isinstance(stmt, ast.ImportFrom):
        if any(alias.name == "*" for alias in stmt.names):
            return None
        return [
            _import_alias_bound_name(alias)
            for alias in stmt.names
            if alias.name != "*"
        ]
    if isinstance(stmt, (ast.Expr, ast.Pass)):
        return []
    return None


def _legacy_nested_binding_names(stmt: ast.stmt) -> frozenset[str]:
    """Names a statement tree can bind (defs, stores, import aliases)."""
    names: set[str] = set()
    for node in ast.walk(stmt):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.alias) and node.name != "*":
            names.add(_import_alias_bound_name(node))
    return frozenset(names)


def _assert_legacy_effective_scope_binding(
    body: list[ast.stmt],
    name: str,
    admitted: ast.AST,
    *,
    scope: str,
) -> None:
    """Fail closed unless ``admitted`` is the sole effective binder of ``name``.

    Unique FunctionDef / method population alone is not enough: a later
    assignment, duplicate import alias, or compound-statement rebind can
    replace the effective callable while leaving the inspected declaration
    intact. Unsupported / compound statements that bind ``name`` reject
    rather than contributing an empty binder population.
    """
    occurrences: list[ast.stmt] = []
    for stmt in body:
        bound = _legacy_direct_scope_bound_name_occurrences(stmt)
        if bound is None:
            if name in _legacy_nested_binding_names(stmt):
                raise AssertionError(
                    f"unsupported binding drift for {name} in {scope}: "
                    f"compound or unrecognized statement binds the name"
                )
            if isinstance(stmt, ast.ImportFrom) and any(
                alias.name == "*" for alias in stmt.names
            ):
                raise AssertionError(
                    f"unsupported star-import binding in {scope}"
                )
            continue
        for bound_name in bound:
            if bound_name == name:
                occurrences.append(stmt)
    assert occurrences, f"missing effective binding for {name} in {scope}"
    assert len(occurrences) == 1, (
        f"ambiguous effective binding for {name} in {scope}: "
        f"inspected declaration is not the sole scope binder "
        f"(got {len(occurrences)} binders)"
    )
    assert occurrences[0] is admitted, (
        f"effective binding for {name} in {scope} is not the "
        f"inspected declaration"
    )


def _function_def_by_name(tree: ast.AST, name: str) -> ast.FunctionDef:
    """Return the unique admitted FunctionDef binding for ``name``.

    Module trees require exactly one top-level ``FunctionDef`` of that name.
    Callers that claim inspected-to-effective identity must also run
    ``_assert_legacy_effective_scope_binding`` so a later assignment rebind
    fails closed. Non-module trees require exactly one match.
    """
    if isinstance(tree, ast.Module):
        matches = [
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == name
        ]
    else:
        matches = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == name
        ]
    assert matches, f"missing function {name}"
    assert len(matches) == 1, (
        f"ambiguous function binding for {name}: "
        f"expected exactly one definition, got {len(matches)}"
    )
    return matches[0]


def _class_def_by_name(tree: ast.Module, name: str) -> ast.ClassDef:
    matches = [
        n
        for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name == name
    ]
    assert matches, f"missing class {name}"
    assert len(matches) == 1, (
        f"ambiguous class binding for {name}: "
        f"expected exactly one definition, got {len(matches)}"
    )
    return matches[0]


def _name_loads_of(fn: ast.FunctionDef, name: str) -> list[ast.Name]:
    return [
        n
        for n in ast.walk(fn)
        if isinstance(n, ast.Name)
        and n.id == name
        and isinstance(n.ctx, ast.Load)
    ]


def _base_ir_attr_loads(fn: ast.AST) -> list[ast.Attribute]:
    """Every Attribute Load of ``base_ir``, including context-alias receivers."""
    return [
        n
        for n in ast.walk(fn)
        if isinstance(n, ast.Attribute)
        and n.attr == "base_ir"
        and isinstance(n.ctx, ast.Load)
    ]


def _legacy_receiving_chain_body_pin(fn: ast.AST) -> str:
    """Exact finite body pin; tip drift requires deliberate requalification."""
    dump = ast.dump(fn, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(dump.encode("utf-8")).hexdigest()


def _assert_legacy_receiving_chain_body_pin(name: str, fn: ast.AST) -> None:
    expected = _LEGACY_RECEIVING_CHAIN_BODY_PINS[name]
    actual = _legacy_receiving_chain_body_pin(fn)
    assert actual == expected, (
        f"{name} diverged from finite receiving-chain body pin; "
        f"requalify before updating digest (got {actual})"
    )


def _legacy_receiving_module_ast_pin(source: str) -> str:
    """Whole-module AST digest; any unsupported construct drift fails closed."""
    dump = ast.dump(
        ast.parse(source), annotate_fields=True, include_attributes=False
    )
    return hashlib.sha256(dump.encode("utf-8")).hexdigest()


def _assert_legacy_receiving_module_ast_pin(label: str, source: str) -> None:
    expected = _LEGACY_RECEIVING_MODULE_AST_PINS[label]
    actual = _legacy_receiving_module_ast_pin(source)
    assert actual == expected, (
        f"{label} diverged from {_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}; "
        f"requalify before updating digest (got {actual})"
    )


def _concealed_base_ir_consultations(fn: ast.AST) -> list[str]:
    """Fail-closed residual forms that could hide base_ir consultation."""
    hits: list[str] = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            func = n.func
            if isinstance(func, ast.Name) and func.id in {
                "getattr",
                "hasattr",
                "vars",
                "dir",
            }:
                if any(
                    isinstance(arg, ast.Constant) and arg.value == "base_ir"
                    for arg in n.args[1:]
                ) or any(
                    isinstance(kw.value, ast.Constant)
                    and kw.value.value == "base_ir"
                    for kw in n.keywords
                ):
                    hits.append(f"call:{func.id}")
            if isinstance(func, ast.Attribute) and func.attr in {
                "getattr",
                "hasattr",
            }:
                if any(
                    isinstance(arg, ast.Constant) and arg.value == "base_ir"
                    for arg in n.args[1:]
                ):
                    hits.append(f"attr_call:{func.attr}")
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
            # Reflective string-attr via getattr already covered; bare
            # ``.__dict__["base_ir"]`` / subscript on self is unsupported.
            pass
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load):
            if (
                isinstance(n.value, ast.Attribute)
                and n.value.attr == "__dict__"
                and isinstance(n.slice, ast.Constant)
                and n.slice.value == "base_ir"
            ):
                hits.append("dict_subscript:base_ir")
    return hits


def assert_legacy_base_ir_carriage_contract(
    *,
    process_pipeline_source: str | None = None,
    process_temporal_source: str | None = None,
    temporal_rewrites_source: str | None = None,
) -> None:
    """Closed receiving-module absence contract for temporal base_ir.

    Primary gate: whole-module AST pins over ``process_pipeline.py``,
    ``process_temporal_postprocessing.py``, and ``temporal_rewrites.py``.
    Any unsupported receiving-path drift (expression rebind, import
    redirection, method attribute store, class decorator, local constructor
    shadow, or other unenumerated spelling) fails closed by module digest
    mismatch — not by extending an open binder-recognizer list.

    Inside those pinned modules, asserts absence of the retired temporal
    ``base_ir`` capability: no process constructor keyword, no context
    field, no method Attribute Load / concealment / forward, and no rewrite
    helper parameter or Name Load — while retaining imported constructor
    binding, context-class identity, the full admitted method population
    (per-method body pins), uniquely bound rewrite-helper bodies, and
    sole-binder checks. The residual §4.4 ``ctx.base_ir`` peer remains a
    distinct BYPASS-poisoned allowlist row. The retired LEGACY allowlist
    key must stay absent (not restored as a fictitious live occurrence and
    not relabeled PROVED-NONFIRING).
    """
    assert not _legacy_base_ir_allowlist_matches(), (
        "retired temporal base_ir LEGACY allowlist row must stay absent; "
        "do not restore a fictitious live occurrence or relabel it"
    )
    # §4.4 peer remains a distinct BYPASS-poisoned residual (not this contract).
    peer = [
        e
        for e in ALLOWLIST_ENTRIES
        if e.receiver_or_arg == "ctx.base_ir"
        and e.branch_predicate == "residual_§4.4"
    ]
    assert len(peer) == 1
    assert peer[0].category == "BYPASS-poisoned"
    assert set(_LEGACY_RECEIVING_CHAIN_BODY_PINS) == (
        _LEGACY_CONTEXT_METHODS | set(_LEGACY_REWRITE_HELPERS)
    ), (
        "receiving-chain body pin table must enumerate every admitted "
        "context method and rewrite helper"
    )
    assert set(_LEGACY_RECEIVING_MODULE_AST_PINS) == {
        "process_pipeline.py",
        "process_temporal_postprocessing.py",
        "temporal_rewrites.py",
    }, "receiving-module AST pin table must enumerate the three receivers"

    pipeline_src = (
        process_pipeline_source
        if process_pipeline_source is not None
        else _PROCESS_PIPELINE.read_text(encoding="utf-8")
    )
    temporal_src = (
        process_temporal_source
        if process_temporal_source is not None
        else _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    )
    rewrites_src = (
        temporal_rewrites_source
        if temporal_rewrites_source is not None
        else _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    )
    _assert_legacy_receiving_module_ast_pin("process_pipeline.py", pipeline_src)
    _assert_legacy_receiving_module_ast_pin(
        "process_temporal_postprocessing.py", temporal_src
    )
    _assert_legacy_receiving_module_ast_pin("temporal_rewrites.py", rewrites_src)

    pipeline_tree = ast.parse(pipeline_src)
    resolved = _function_def_by_name(
        pipeline_tree, "_process_muutoslaki_resolved_body"
    )
    parents = _build_parents(resolved)
    ctor_calls = [
        n
        for n in ast.walk(resolved)
        if isinstance(n, ast.Call)
        and ast.unparse(n.func) == "ProcessTemporalPostprocessContext"
    ]
    assert len(ctor_calls) == 1, (
        "expected exactly one ProcessTemporalPostprocessContext construction"
    )
    ctor = ctor_calls[0]
    assert _temporal_branch_side_holds(_tagged_branch(parents, ctor)), (
        "temporal constructor must sit under shared_temporal body"
    )
    base_ir_keywords = [kw for kw in ctor.keywords if kw.arg == "base_ir"]
    assert not base_ir_keywords, (
        "temporal ProcessTemporalPostprocessContext construction must not "
        "carry base_ir= (capability retired)"
    )
    pipeline_ctor_imports = [
        stmt
        for stmt in pipeline_tree.body
        if isinstance(stmt, ast.ImportFrom)
        and stmt.module == "lawvm.finland.process_temporal_postprocessing"
        and any(
            alias.name != "*"
            and alias.name == "ProcessTemporalPostprocessContext"
            and _import_alias_bound_name(alias)
            == "ProcessTemporalPostprocessContext"
            for alias in stmt.names
        )
    ]
    assert len(pipeline_ctor_imports) == 1, (
        "expected exactly one process_pipeline import binding for "
        "ProcessTemporalPostprocessContext; "
        f"got {len(pipeline_ctor_imports)}"
    )
    _assert_legacy_effective_scope_binding(
        pipeline_tree.body,
        "ProcessTemporalPostprocessContext",
        pipeline_ctor_imports[0],
        scope="process_pipeline module",
    )

    temporal_tree = ast.parse(temporal_src)
    ctx_cls = _class_def_by_name(temporal_tree, "ProcessTemporalPostprocessContext")
    _assert_legacy_effective_scope_binding(
        temporal_tree.body,
        "ProcessTemporalPostprocessContext",
        ctx_cls,
        scope="process_temporal_postprocessing module",
    )
    base_ir_fields = _context_base_ir_field_nodes(ctx_cls)
    assert not base_ir_fields, (
        "ProcessTemporalPostprocessContext must not declare base_ir field "
        f"(capability retired); got {len(base_ir_fields)}"
    )
    method_defs = [
        n
        for n in ctx_cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    method_names = [n.name for n in method_defs]
    assert len(method_names) == len(set(method_names)), (
        "ambiguous ProcessTemporalPostprocessContext method binding: "
        f"duplicate definitions among {method_names}"
    )
    method_by_name = {n.name: n for n in method_defs}
    assert set(method_by_name) == _LEGACY_CONTEXT_METHODS, (
        "ProcessTemporalPostprocessContext method population drifted from "
        f"finite receiving-chain pin set; got {sorted(method_by_name)}"
    )
    for helper_name in _LEGACY_REWRITE_HELPERS:
        import_binders = [
            stmt
            for stmt in temporal_tree.body
            if isinstance(stmt, ast.ImportFrom)
            and stmt.module == "lawvm.finland.temporal_rewrites"
            and any(
                alias.name != "*"
                and _import_alias_bound_name(alias) == helper_name
                for alias in stmt.names
            )
        ]
        assert len(import_binders) == 1, (
            f"expected exactly one temporal_rewrites import binding "
            f"for {helper_name}; got {len(import_binders)}"
        )
        _assert_legacy_effective_scope_binding(
            temporal_tree.body,
            helper_name,
            import_binders[0],
            scope="process_temporal_postprocessing module",
        )
    for method_name in sorted(_LEGACY_CONTEXT_METHODS):
        method = method_by_name[method_name]
        _assert_legacy_effective_scope_binding(
            ctx_cls.body,
            method_name,
            method,
            scope="ProcessTemporalPostprocessContext",
        )
        _assert_legacy_receiving_chain_body_pin(method_name, method)
        loads = _base_ir_attr_loads(method)
        assert not loads, (
            f"{method_name} must not Load *.base_ir "
            f"(capability retired); got {len(loads)}"
        )
        concealed = _concealed_base_ir_consultations(method)
        assert not concealed, (
            f"{method_name} concealed base_ir consultation: {concealed}"
        )
        helper_name = _LEGACY_FORWARD_HELPER_BY_METHOD.get(method_name)
        if helper_name is not None:
            # Keep the admitted helper call site; only the retired base_ir=
            # forward is forbidden (already covered by Attribute Load check).
            helper_calls = [
                n
                for n in ast.walk(method)
                if isinstance(n, ast.Call) and ast.unparse(n.func) == helper_name
            ]
            assert helper_calls, (
                f"{method_name} must still call {helper_name} after carriage trim"
            )
            for call in helper_calls:
                assert not any(kw.arg == "base_ir" for kw in call.keywords), (
                    f"{method_name} must not forward base_ir= to {helper_name}"
                )

    rewrites_tree = ast.parse(rewrites_src)
    for helper_name in _LEGACY_REWRITE_HELPERS:
        helper = _function_def_by_name(rewrites_tree, helper_name)
        _assert_legacy_effective_scope_binding(
            rewrites_tree.body,
            helper_name,
            helper,
            scope="temporal_rewrites module",
        )
        _assert_legacy_receiving_chain_body_pin(helper_name, helper)
        params = _helper_base_ir_param_names(helper)
        assert not params, (
            f"{helper_name} must not declare base_ir parameter "
            f"(capability retired); got {params}"
        )
        loads = _name_loads_of(helper, "base_ir")
        assert not loads, (
            f"{helper_name} must not Name-Load base_ir "
            f"(capability retired); got {len(loads)}"
        )
        concealed = _concealed_base_ir_consultations(helper)
        assert not concealed, (
            f"{helper_name} concealed base_ir consultation: {concealed}"
        )


def _run_legacy_base_ir_profile_case(
    *,
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
) -> dict[str, Any]:
    """Drive production process path after temporal base_ir carriage retirement.

    Instruments stage entry and chapter/section rewrite helpers. Does not
    restore a dummy ``base_ir`` field. Nonclaim: does not prove overrides
    unreachable on other sources; records whether they fire on this exact
    witness.
    """
    from tests.test_fi_amendment_source_plan_unit_owned_redirect import (
        _poison_normalize_and_compile,
    )

    poison = _poison_normalize_and_compile(monkeypatch)
    active: dict[str, Any] = {
        "stage": 0,
        "section": 0,
        "chapter": 0,
        "reads": [],
    }

    original_run = _temporal_postprocess.ProcessTemporalPostprocessContext.run
    original_section = _temporal_postprocess._rewrite_lo_op_source_effective
    original_chapter = (
        _temporal_postprocess._rewrite_lo_op_source_effective_for_chapters
    )

    def wrapped_run(self: Any) -> None:
        active["stage"] += 1
        frame = inspect.currentframe()
        assert frame is not None
        caller = frame.f_back
        try:
            while (
                caller is not None
                and caller.f_code.co_name != "_process_muutoslaki_resolved_body"
            ):
                caller = caller.f_back
            assert caller is not None
            assert caller.f_locals["unit_owned_selected_path"] is True
            assert (
                caller.f_locals["original_operation_capture_refusal_active"]
                is False
            )
            assert "base_ir" not in getattr(self, "__dataclass_fields__", {})
        finally:
            del caller
            del frame
        return original_run(self)

    def wrapped_section(*args: Any, **kwargs: Any) -> Any:
        active["section"] += 1
        assert "base_ir" not in kwargs
        return original_section(*args, **kwargs)

    def wrapped_chapter(*args: Any, **kwargs: Any) -> Any:
        active["chapter"] += 1
        assert "base_ir" not in kwargs
        return original_chapter(*args, **kwargs)

    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "run",
        wrapped_run,
    )
    monkeypatch.setattr(
        _temporal_postprocess,
        "_rewrite_lo_op_source_effective",
        wrapped_section,
    )
    monkeypatch.setattr(
        _temporal_postprocess,
        "_rewrite_lo_op_source_effective_for_chapters",
        wrapped_chapter,
    )

    touched = False
    result = None
    try:
        result, _sinks = _process(
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
        )
    except SelectedCompilerSourceCompilationFailure as failure:
        cause = failure.__cause__
        if isinstance(cause, _LegacyBaseIrTouched):
            touched = True
            active["reads"].append(str(cause))
        elif isinstance(cause, AttributeError) and "base_ir" in str(cause):
            # Honest narrow API: missing field rejects a real consult attempt.
            touched = True
            active["reads"].append(str(cause))
        else:
            raise
    except _LegacyBaseIrTouched as touched_exc:
        raise AssertionError(
            "legacy base_ir tripwire escaped without SelectedCompilerSource"
            "CompilationFailure wrapper"
        ) from touched_exc
    except AttributeError as attr_exc:
        if "base_ir" not in str(attr_exc):
            raise
        raise AssertionError(
            "legacy base_ir AttributeError escaped without SelectedCompiler"
            "SourceCompilationFailure wrapper"
        ) from attr_exc

    assert active["stage"] == 1
    assert poison == {"normalize": 0, "compile": 0}
    active["touched"] = touched
    active["result"] = result
    return active


def assert_legacy_unused_carriage_selected_profile_disposition(
    monkeypatch: pytest.MonkeyPatch,
    *,
    witnesses: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        _LEGACY_BASE_IR_WITNESSES
    ),
    process_pipeline_source: str | None = None,
    process_temporal_source: str | None = None,
    temporal_rewrites_source: str | None = None,
) -> None:
    """Qualify temporal base_ir absence with matching native + structural proofs.

    Missing, skipped, mismatched, or hostile-reintroducing witnesses must not
    leave the absence contract standing alone. Alternate inspected sources may
    be checked structurally but cannot silently certify via a different
    subject's native run.
    """
    assert not _legacy_base_ir_allowlist_matches()
    assert_legacy_base_ir_carriage_contract(
        process_pipeline_source=process_pipeline_source,
        process_temporal_source=process_temporal_source,
        temporal_rewrites_source=temporal_rewrites_source,
    )
    tip_pipeline = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    tip_temporal = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tip_rewrites = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    if process_pipeline_source is not None and process_pipeline_source != tip_pipeline:
        raise AssertionError(
            "legacy base_ir native evidence requires the tip "
            "process_pipeline implementation; alternate "
            "process_pipeline_source is not bound to native execution"
        )
    if process_temporal_source is not None and process_temporal_source != tip_temporal:
        raise AssertionError(
            "legacy base_ir native evidence requires the tip "
            "process_temporal_postprocessing implementation; alternate "
            "process_temporal_source is not bound to native execution"
        )
    if (
        temporal_rewrites_source is not None
        and temporal_rewrites_source != tip_rewrites
    ):
        raise AssertionError(
            "legacy base_ir native evidence requires the tip "
            "temporal_rewrites implementation; alternate "
            "temporal_rewrites_source is not bound to native execution"
        )
    assert witnesses == _LEGACY_BASE_IR_WITNESSES, (
        "legacy disposition witnesses must match the checked selected Replace "
        f"profile; got {witnesses!r}"
    )
    for amendment_id, parent_id, labels in witnesses:
        active = _run_legacy_base_ir_profile_case(
            monkeypatch=monkeypatch,
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
        )
        assert active["touched"] is False
        assert active["reads"] == []
        assert active["section"] == 0
        assert active["chapter"] == 0
        result = active["result"]
        assert result is not None
        unit_check = result.amendment_vertical_shadow_observations[0].unit_check
        assert (
            unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
        )


def test_legacy_base_ir_unused_carriage_native_witnesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both checked Replace witnesses: temporal stage runs; base_ir absent."""
    assert_legacy_unused_carriage_selected_profile_disposition(monkeypatch)


def test_legacy_base_ir_mismatched_witnesses_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleted/mismatched witness set must not qualify the LEGACY terminal."""
    with pytest.raises(AssertionError, match="legacy disposition witnesses"):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            witnesses=(("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),),
        )


def test_legacy_base_ir_kind_read_fails_native_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deliberate base_ir consult reintroduction on the run path fails absence."""
    attempts: list[str] = []

    def leaky_run(self: Any) -> None:
        # Real receiving-entry access: evaluate self.base_ir.kind on the
        # honest slotted context (no dummy field). Rejection must be the
        # resulting AttributeError, not a manufactured tripwire.
        attempts.append("base_ir.kind")
        _ = self.base_ir.kind

    # Install before the profile harness captures original_run so the wrapped
    # stage still sees the deliberate consult on the actual entry point.
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "run",
        leaky_run,
    )
    active = _run_legacy_base_ir_profile_case(
        monkeypatch=monkeypatch,
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert attempts == ["base_ir.kind"]
    assert active["touched"] is True
    assert active["stage"] == 1
    assert any("base_ir" in read for read in active["reads"])


def test_legacy_base_ir_kind_read_fails_disposition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disposition entry: census/state qualification is not enough under consult."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    run = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef) and n.name == "run"
    )
    run.body.insert(
        0,
        ast.Expr(
            value=ast.Attribute(
                value=ast.Attribute(
                    value=ast.Name(id="self", ctx=ast.Load()),
                    attr="base_ir",
                    ctx=ast.Load(),
                ),
                attr="kind",
                ctx=ast.Load(),
            )
        ),
    )
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    # Banked gap: census + temporal-state qualification still PASS under this
    # AST-only hostile. Absence disposition must refuse it.
    assert_process_selected_cone_census()
    assert_proved_nonfiring_selected_profile_disposition(monkeypatch)
    with pytest.raises(AssertionError):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )


def test_legacy_base_ir_carriage_contract_on_tip() -> None:
    """Unmodified tip satisfies the finite LEGACY receiving-chain contract."""
    assert_legacy_base_ir_carriage_contract()


@pytest.mark.parametrize("helper_name", _LEGACY_REWRITE_HELPERS)
def test_legacy_hostile_helper_base_ir_name_load_fails_contract(
    helper_name: str,
) -> None:
    """Helper-body base_ir Name Load fails structural contract (native may stay green)."""
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    helper = _function_def_by_name(tree, helper_name)
    # Insert a semantic Load at the top of the body; restores nothing on tip.
    helper.body.insert(
        0,
        ast.Expr(
            value=ast.Attribute(
                value=ast.Name(id="base_ir", ctx=ast.Load()),
                attr="kind",
                ctx=ast.Load(),
            )
        ),
    )
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "Name-Load base_ir|concealed|receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )
    # Tip runtime helpers remain zero-Load; native census unchanged.
    assert_process_selected_cone_census()


def test_legacy_hostile_forwarding_escape_fails_contract() -> None:
    """Extra self.base_ir Load on temporal context run fails structural guard."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    run = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef) and n.name == "run"
    )
    run.body.insert(
        0,
        ast.Expr(
            value=ast.Attribute(
                value=ast.Attribute(
                    value=ast.Name(id="self", ctx=ast.Load()),
                    attr="base_ir",
                    ctx=ast.Load(),
                ),
                attr="kind",
                ctx=ast.Load(),
            )
        ),
    )
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            r"must not Load \*\.base_ir|concealed|receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )


def test_legacy_hostile_getattr_concealment_fails_contract() -> None:
    """getattr(self, 'base_ir') concealment in a forwarder fails closed."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    method = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "apply_section_commencement_overrides"
    )
    method.body.insert(
        0,
        ast.Expr(
            value=ast.Call(
                func=ast.Name(id="getattr", ctx=ast.Load()),
                args=[
                    ast.Name(id="self", ctx=ast.Load()),
                    ast.Constant(value="base_ir"),
                ],
                keywords=[],
            )
        ),
    )
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "concealed|receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )


def _legacy_mutate_forwarder_alias_source(tip: str) -> str:
    """Context-alias receiver.base_ir.kind in the retired section override body."""
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    method = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "apply_section_commencement_overrides"
    )
    branch = next(n for n in method.body if isinstance(n, ast.If))
    branch.body[0:0] = ast.parse(
        "receiver = self\n_ = receiver.base_ir.kind"
    ).body
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_ensure_helper_base_ir_param(helper: ast.FunctionDef) -> None:
    """Reintroduce retired base_ir kwonly param on a hostile helper mutation."""
    if any(arg.arg == "base_ir" for arg in helper.args.kwonlyargs):
        return
    helper.args.kwonlyargs.append(ast.arg(arg="base_ir"))
    helper.args.kw_defaults.append(ast.Constant(value=None))


def _legacy_mutate_helper_locals_concealment_source(
    tip: str, helper_name: str
) -> str:
    """Reflective parameter read that avoids Name Load of base_ir."""
    tree = ast.parse(tip)
    helper = _function_def_by_name(tree, helper_name)
    _legacy_ensure_helper_base_ir_param(helper)
    helper.body[1:1] = ast.parse('_ = locals()["base_ir"].kind').body
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_install_mutated_unit(
    *,
    path: Path,
    unit_name: str,
    mutated_source: str,
    destination_module: Any,
    class_owner: type | None = None,
) -> Any:
    """Compile one mutated FunctionDef into destination_module; return it."""
    tree = ast.parse(mutated_source)
    if class_owner is not None:
        ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
        fn = next(
            n
            for n in ctx_cls.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == unit_name
        )
    else:
        fn = _function_def_by_name(tree, unit_name)
    namespace = dict(vars(destination_module))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(fn),
        ],
        type_ignores=[],
    )
    exec(
        compile(ast.fix_missing_locations(unit), str(path), "exec"),
        namespace,
    )
    return namespace[unit_name]


def test_legacy_hostile_forwarder_alias_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Context-alias base_ir Load fails structural + coupled entry."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_forwarder_alias_source(tip)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin|"
            r"must not Load \*\.base_ir|concealed"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_forwarder = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    replacement = _legacy_install_mutated_unit(
        path=_PROCESS_TEMPORAL,
        unit_name="apply_section_commencement_overrides",
        mutated_source=mutated,
        destination_module=_temporal_postprocess,
        class_owner=_temporal_postprocess.ProcessTemporalPostprocessContext,
    )
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin|"
            r"must not Load \*\.base_ir|concealed"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    # Mutated forwarder consults receiver.base_ir; drive it with a namespace
    # rather than restoring a dummy field on the honest slotted context.
    ctx = SimpleNamespace(
        source_model=SimpleNamespace(
            section_commencement_effective_override=lambda _: (
                "1995/454",
                {None: {"4a"}},
                dt.date(1995, 5, 1),
            )
        ),
        amendment_id="synthetic-review-control",
        base_ir=Unreadable(),
        lo_ops_out=[],
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_forwarder
    )


@pytest.mark.parametrize("helper_name", _LEGACY_REWRITE_HELPERS)
def test_legacy_hostile_helper_locals_concealment_fails_receiving_chain(
    helper_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """locals()['base_ir'] concealment fails structural + coupled entry."""
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_helper_locals_concealment_source(tip, helper_name)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    original_helper = getattr(_temporal_rewrites, helper_name)
    replacement = _legacy_install_mutated_unit(
        path=_TEMPORAL_REWRITES,
        unit_name=helper_name,
        mutated_source=mutated,
        destination_module=_temporal_rewrites,
    )
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        if helper_name == "_rewrite_lo_op_source_effective":
            replacement(
                _legacy_synthetic_section_ops(),
                "1995/454",
                dt.date(1995, 5, 1),
                chapter_section_map={None: {"4a"}},
                base_ir=Unreadable(),
            )
        else:
            replacement(
                _legacy_synthetic_chapter_ops(),
                "2025/212",
                dt.date(2026, 11, 20),
                chapter_labels=frozenset({"7"}),
                new_group_id="synthetic-review-control",
                base_ir=Unreadable(),
            )
    assert getattr(_temporal_rewrites, helper_name) is not original_helper


def _legacy_mutate_context_getattr_alias_source(
    tip: str, method_name: str
) -> str:
    """Insert getattr-alias base_ir.kind consultation into a NO_BASE_IR method."""
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    method = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef) and n.name == method_name
    )
    hostile = ast.parse(
        'reader = getattr\n_ = reader(self, "base_ir").kind'
    ).body
    if method_name == "run":
        branch = ast.parse(
            "if self.source_model.section_commencement_effective_override("
            "self.amendment_id) is not None:\n"
            "    pass"
        ).body[0]
        assert isinstance(branch, ast.If)
        branch.body = hostile
        method.body.insert(0, branch)
    elif method_name == "apply_commencement_expiry_overrides":
        branch = next(
            n
            for n in method.body
            if isinstance(n, ast.If)
            and ast.unparse(n.test) == "accepted is not None"
        )
        branch.body[0:0] = hostile
    else:
        raise AssertionError(f"unsupported context hostile host {method_name}")
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_duplicate_helper_definition_source(
    tip: str, helper_name: str
) -> str:
    """Append a later same-name helper def that consults base_ir.kind."""
    tree = ast.parse(tip)
    original = _function_def_by_name(tree, helper_name)
    duplicate = copy.deepcopy(original)
    _legacy_ensure_helper_base_ir_param(duplicate)
    duplicate.body[1:1] = ast.parse("_ = base_ir.kind").body
    tree.body.append(duplicate)
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_helper_assignment_rebind_source(
    tip: str, helper_name: str
) -> str:
    """Keep the pinned helper def; rebind its name to a kind-reading copy."""
    tree = ast.parse(tip)
    original = _function_def_by_name(tree, helper_name)
    rebound = copy.deepcopy(original)
    rebound.name = "_legacy_rebound_helper"
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    assignment = ast.parse(f"{helper_name} = _legacy_rebound_helper").body[0]
    tree.body.extend((rebound, assignment))
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_context_method_assignment_rebind_source(tip: str) -> str:
    """Keep pinned methods; class-body assign replaces section forwarder."""
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    assignment = ast.parse(
        "apply_section_commencement_overrides = lambda self: ("
        "self.base_ir.kind if "
        "self.source_model.section_commencement_effective_override("
        "self.amendment_id) is not None else None)"
    ).body[0]
    ctx_cls.body.append(assignment)
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_section_forwarder_hostile_assignment() -> ast.Assign:
    """Dormant-on-native section-forwarder rebind that reads base_ir.kind."""
    assignment = ast.parse(
        "apply_section_commencement_overrides = lambda self: ("
        "self.base_ir.kind if "
        "self.source_model.section_commencement_effective_override("
        "self.amendment_id) is not None else None)"
    ).body[0]
    assert isinstance(assignment, ast.Assign)
    return assignment


def _legacy_mutate_helper_conditional_rebind_source(
    tip: str, helper_name: str
) -> str:
    """Rebind a helper inside ``if True`` (unsupported compound binding drift)."""
    tree = ast.parse(tip)
    original = _function_def_by_name(tree, helper_name)
    rebound = copy.deepcopy(original)
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.name = "_legacy_rebound_helper"
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    tree.body.append(rebound)
    tree.body.extend(
        ast.parse(f"if True:\n    {helper_name} = _legacy_rebound_helper").body
    )
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_context_method_conditional_rebind_source(tip: str) -> str:
    """Class-body ``if True`` assignment replaces the section forwarder."""
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    ctx_cls.body.append(
        ast.If(
            test=ast.Constant(True),
            body=[_legacy_section_forwarder_hostile_assignment()],
            orelse=[],
        )
    )
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_helper_same_import_alias_rebind_sources(
    tip_temporal: str,
    tip_rewrites: str,
    helper_name: str,
) -> tuple[str, str]:
    """Second alias in the same temporal_rewrites import rebinds the helper."""
    rewrites_tree = ast.parse(tip_rewrites)
    original = _function_def_by_name(rewrites_tree, helper_name)
    rebound = copy.deepcopy(original)
    rebound.name = "_legacy_rebound_helper"
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    rewrites_tree.body.append(rebound)
    temporal_tree = ast.parse(tip_temporal)
    imports = next(
        n
        for n in temporal_tree.body
        if isinstance(n, ast.ImportFrom)
        and n.module == "lawvm.finland.temporal_rewrites"
        and any(
            alias.name != "*"
            and _import_alias_bound_name(alias) == helper_name
            for alias in n.names
        )
    )
    imports.names.append(
        ast.alias(name="_legacy_rebound_helper", asname=helper_name)
    )
    return (
        ast.unparse(ast.fix_missing_locations(temporal_tree)),
        ast.unparse(ast.fix_missing_locations(rewrites_tree)),
    )


def _legacy_mutate_context_class_rebind_source(tip: str) -> str:
    """Subclass + module assignment replaces ProcessTemporalPostprocessContext."""
    tree = ast.parse(tip)
    subclass = ast.parse(
        "class _LegacyReviewContext(ProcessTemporalPostprocessContext):\n"
        "    pass\n"
        "ProcessTemporalPostprocessContext = _LegacyReviewContext"
    ).body
    assert isinstance(subclass[0], ast.ClassDef)
    subclass[0].body = [_legacy_section_forwarder_hostile_assignment()]
    tree.body.extend(subclass)
    return ast.unparse(ast.fix_missing_locations(tree))


@pytest.mark.parametrize(
    "method_name",
    (
        "run",
        "apply_commencement_expiry_overrides",
    ),
)
def test_legacy_hostile_context_getattr_alias_fails_receiving_chain(
    method_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """getattr alias in a NO_BASE_IR context method fails structural + coupled."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_getattr_alias_source(tip, method_name)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin|concealed|must not Load"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_method = getattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext, method_name
    )
    replacement = _legacy_install_mutated_unit(
        path=_PROCESS_TEMPORAL,
        unit_name=method_name,
        mutated_source=mutated,
        destination_module=_temporal_postprocess,
        class_owner=_temporal_postprocess.ProcessTemporalPostprocessContext,
    )
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        method_name,
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "receiving-chain body pin|concealed|must not Load"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.amendment_id = "synthetic-review-control"
    ctx.base_ir = Unreadable()
    ctx.section_expiry_overrides = ()
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object(),
        commencement_expiry_override=lambda *args, **kwargs: object(),
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        getattr(
            _temporal_postprocess.ProcessTemporalPostprocessContext,
            method_name,
        )
        is not original_method
    )


@pytest.mark.parametrize("helper_name", _LEGACY_REWRITE_HELPERS)
def test_legacy_hostile_duplicate_helper_definition_fails_receiving_chain(
    helper_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Later duplicate helper definition fails unique-binding receiving contract."""
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_duplicate_helper_definition_source(tip, helper_name)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous function binding|receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    # Effective runtime binding is the last definition; compile that body.
    tree = ast.parse(mutated)
    last_def = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == helper_name
    ][-1]
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(last_def),
        ],
        type_ignores=[],
    )
    exec(
        compile(ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"),
        namespace,
    )
    replacement = namespace[helper_name]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous function binding|receiving-chain body pin"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        if helper_name == "_rewrite_lo_op_source_effective":
            replacement(
                _legacy_synthetic_section_ops(),
                "1995/454",
                dt.date(1995, 5, 1),
                chapter_section_map={None: {"4a"}},
                base_ir=Unreadable(),
            )
        else:
            replacement(
                _legacy_synthetic_chapter_ops(),
                "2025/212",
                dt.date(2026, 11, 20),
                chapter_labels=frozenset({"7"}),
                new_group_id="synthetic-review-control",
                base_ir=Unreadable(),
            )


@pytest.mark.parametrize("helper_name", _LEGACY_REWRITE_HELPERS)
def test_legacy_hostile_helper_assignment_rebind_fails_receiving_chain(
    helper_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Later assignment rebind of a helper fails sole effective-binding contract."""
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_helper_assignment_rebind_source(tip, helper_name)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous effective binding|effective binding"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    tree = ast.parse(mutated)
    rebound = _function_def_by_name(tree, "_legacy_rebound_helper")
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
            ast.parse(f"{helper_name} = _legacy_rebound_helper").body[0],
        ],
        type_ignores=[],
    )
    exec(
        compile(ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"),
        namespace,
    )
    replacement = namespace[helper_name]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous effective binding|effective binding"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        if helper_name == "_rewrite_lo_op_source_effective":
            replacement(
                _legacy_synthetic_section_ops(),
                "1995/454",
                dt.date(1995, 5, 1),
                chapter_section_map={None: {"4a"}},
                base_ir=Unreadable(),
            )
        else:
            replacement(
                _legacy_synthetic_chapter_ops(),
                "2025/212",
                dt.date(2026, 11, 20),
                chapter_labels=frozenset({"7"}),
                new_group_id="synthetic-review-control",
                base_ir=Unreadable(),
            )


def test_legacy_hostile_context_method_assignment_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Class-body assignment rebind of a context method fails effective binding."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_method_assignment_rebind_source(tip)
    assert mutated != tip
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous effective binding|effective binding"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_method = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    namespace = dict(vars(_temporal_postprocess))
    exec(
        compile(
            ast.parse(
                "apply_section_commencement_overrides = lambda self: ("
                "self.base_ir.kind if "
                "self.source_model.section_commencement_effective_override("
                "self.amendment_id) is not None else None)"
            ),
            str(_PROCESS_TEMPORAL),
            "exec",
        ),
        namespace,
    )
    replacement = namespace["apply_section_commencement_overrides"]
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            "ambiguous effective binding|effective binding"
        ),
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_method
    )


_LEGACY_BINDING_DRIFT_MATCH = (
    f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
    "unsupported binding drift|ambiguous effective binding|effective binding"
)


@pytest.mark.parametrize("helper_name", _LEGACY_REWRITE_HELPERS)
def test_legacy_hostile_helper_conditional_rebind_fails_receiving_chain(
    helper_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compound ``if True`` helper rebind fails closed effective-binding contract."""
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_helper_conditional_rebind_source(tip, helper_name)
    assert mutated != tip
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    tree = ast.parse(mutated)
    rebound = _function_def_by_name(tree, "_legacy_rebound_helper")
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
            ast.parse(f"{helper_name} = _legacy_rebound_helper").body[0],
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"
        ),
        namespace,
    )
    replacement = namespace[helper_name]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        if helper_name == "_rewrite_lo_op_source_effective":
            replacement(
                _legacy_synthetic_section_ops(),
                "1995/454",
                dt.date(1995, 5, 1),
                chapter_section_map={None: {"4a"}},
                base_ir=Unreadable(),
            )
        else:
            replacement(
                _legacy_synthetic_chapter_ops(),
                "2025/212",
                dt.date(2026, 11, 20),
                chapter_labels=frozenset({"7"}),
                new_group_id="synthetic-review-control",
                base_ir=Unreadable(),
            )


def test_legacy_hostile_context_method_conditional_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Class-body ``if True`` method rebind fails closed effective binding."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_method_conditional_rebind_source(tip)
    assert mutated != tip
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_method = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    namespace = dict(vars(_temporal_postprocess))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            _legacy_section_forwarder_hostile_assignment(),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit),
            str(_PROCESS_TEMPORAL),
            "exec",
        ),
        namespace,
    )
    replacement = namespace["apply_section_commencement_overrides"]
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_method
    )


def test_legacy_hostile_helper_same_import_alias_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Duplicate alias in one temporal_rewrites import fails sole binding."""
    helper_name = "_rewrite_lo_op_source_effective"
    tip_temporal = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tip_rewrites = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated_temporal, mutated_rewrites = (
        _legacy_mutate_helper_same_import_alias_rebind_sources(
            tip_temporal, tip_rewrites, helper_name
        )
    )
    assert mutated_temporal != tip_temporal
    assert mutated_rewrites != tip_rewrites
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated_temporal,
            temporal_rewrites_source=mutated_rewrites,
        )

    original_read = Path.read_text
    rebound = _function_def_by_name(
        ast.parse(mutated_rewrites), "_legacy_rebound_helper"
    )
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"
        ),
        namespace,
    )
    replacement = namespace["_legacy_rebound_helper"]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated_temporal
        if self == _TEMPORAL_REWRITES:
            return mutated_rewrites
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated_temporal,
            temporal_rewrites_source=mutated_rewrites,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(
            _legacy_synthetic_section_ops(),
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
            base_ir=Unreadable(),
        )


def test_legacy_hostile_context_class_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Module assignment replacing the context class fails effective binding."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_class_rebind_source(tip)
    assert mutated != tip
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_owner = _temporal_postprocess.ProcessTemporalPostprocessContext
    namespace = dict(vars(_temporal_postprocess))
    subclass_nodes = ast.parse(mutated)
    # Install only the appended subclass + assignment from the mutated tip.
    appended = [
        n
        for n in subclass_nodes.body
        if isinstance(n, ast.ClassDef) and n.name == "_LegacyReviewContext"
    ]
    assert len(appended) == 1
    assign = next(
        n
        for n in subclass_nodes.body
        if isinstance(n, ast.Assign)
        and any(
            isinstance(t, ast.Name) and t.id == "ProcessTemporalPostprocessContext"
            for t in n.targets
        )
    )
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(appended[0]),
            copy.deepcopy(assign),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_PROCESS_TEMPORAL), "exec"
        ),
        namespace,
    )
    new_owner = namespace["ProcessTemporalPostprocessContext"]
    replacement = new_owner.apply_section_commencement_overrides
    monkeypatch.setattr(
        _temporal_postprocess, "ProcessTemporalPostprocessContext", new_owner
    )
    monkeypatch.setattr(
        _process_pipeline, "ProcessTemporalPostprocessContext", new_owner
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(AssertionError, match=_LEGACY_BINDING_DRIFT_MATCH):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert _temporal_postprocess.ProcessTemporalPostprocessContext is not original_owner


def _legacy_mutate_helper_expression_walrus_rebind_source(
    tip: str, helper_name: str
) -> str:
    """Expr-statement walrus rebind; partial binder treated Expr as empty."""
    tree = ast.parse(tip)
    original = _function_def_by_name(tree, helper_name)
    rebound = copy.deepcopy(original)
    rebound.name = "_legacy_rebound_helper"
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    tree.body.append(rebound)
    tree.body.extend(
        ast.parse(f"({helper_name} := _legacy_rebound_helper)").body
    )
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_helper_assignment_rhs_walrus_rebind_source(
    tip: str, helper_name: str
) -> str:
    """Assignment RHS walrus rebind; target-name scan misses the named expr."""
    tree = ast.parse(tip)
    original = _function_def_by_name(tree, helper_name)
    rebound = copy.deepcopy(original)
    rebound.name = "_legacy_rebound_helper"
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    tree.body.append(rebound)
    tree.body.extend(
        ast.parse(
            f"_legacy_unused = ({helper_name} := _legacy_rebound_helper)"
        ).body
    )
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_helper_import_reroute_sources(
    tip_temporal: str,
    tip_rewrites: str,
    helper_name: str,
) -> tuple[str, str]:
    """Import alias under watched local name from a different helper symbol."""
    rewrites_tree = ast.parse(tip_rewrites)
    original = _function_def_by_name(rewrites_tree, helper_name)
    rebound = copy.deepcopy(original)
    rebound.name = "_legacy_rebound_helper"
    _legacy_ensure_helper_base_ir_param(rebound)
    rebound.body[1:1] = ast.parse("_ = base_ir.kind").body
    rewrites_tree.body.append(rebound)
    temporal_tree = ast.parse(tip_temporal)
    imports = next(
        n
        for n in temporal_tree.body
        if isinstance(n, ast.ImportFrom)
        and n.module == "lawvm.finland.temporal_rewrites"
        and any(
            alias.name != "*"
            and _import_alias_bound_name(alias) == helper_name
            for alias in n.names
        )
    )
    alias = next(
        a
        for a in imports.names
        if a.name != "*" and _import_alias_bound_name(a) == helper_name
    )
    alias.name = "_legacy_rebound_helper"
    alias.asname = helper_name
    return (
        ast.unparse(ast.fix_missing_locations(temporal_tree)),
        ast.unparse(ast.fix_missing_locations(rewrites_tree)),
    )


def _legacy_mutate_context_method_attribute_store_source(tip: str) -> str:
    """Module-level attribute store replaces a context method without class rebind."""
    tree = ast.parse(tip)
    assignment = _legacy_section_forwarder_hostile_assignment()
    assignment.targets = [
        ast.Attribute(
            value=ast.Name(
                id="ProcessTemporalPostprocessContext", ctx=ast.Load()
            ),
            attr="apply_section_commencement_overrides",
            ctx=ast.Store(),
        )
    ]
    tree.body.append(assignment)
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_context_class_decorator_rebind_source(tip: str) -> str:
    """Outer class decorator replaces a method while method ASTs stay pinned."""
    tree = ast.parse(tip)
    decorator = ast.parse(
        "def _legacy_decorate(cls):\n"
        "    cls.apply_section_commencement_overrides = None\n"
        "    return cls"
    ).body[0]
    assert isinstance(decorator, ast.FunctionDef)
    decorator_assign = decorator.body[0]
    assert isinstance(decorator_assign, ast.Assign)
    decorator_assign.value = copy.deepcopy(
        _legacy_section_forwarder_hostile_assignment().value
    )
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    tree.body.insert(tree.body.index(ctx_cls), decorator)
    ctx_cls.decorator_list.insert(
        0, ast.Name(id=decorator.name, ctx=ast.Load())
    )
    return ast.unparse(ast.fix_missing_locations(tree))


def _legacy_mutate_pipeline_local_constructor_shadow_source(tip: str) -> str:
    """Local constructor shadow inside resolved body after accepted import."""
    tree = ast.parse(tip)
    subclass = ast.parse(
        "class _LegacyReviewContext(ProcessTemporalPostprocessContext):\n"
        "    pass"
    ).body[0]
    assert isinstance(subclass, ast.ClassDef)
    subclass.body = [_legacy_section_forwarder_hostile_assignment()]
    fn = _function_def_by_name(tree, "_process_muutoslaki_resolved_body")
    fn.body.insert(
        1,
        ast.parse(
            "ProcessTemporalPostprocessContext = _LegacyReviewContext"
        ).body[0],
    )
    tree.body.insert(tree.body.index(fn), subclass)
    return ast.unparse(ast.fix_missing_locations(tree))


def test_legacy_hostile_helper_expression_walrus_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expr walrus helper rebind fails closed whole-module receiving pin."""
    helper_name = "_rewrite_lo_op_source_effective"
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_helper_expression_walrus_rebind_source(
        tip, helper_name
    )
    assert mutated != tip
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    tree = ast.parse(mutated)
    rebound = _function_def_by_name(tree, "_legacy_rebound_helper")
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
            ast.parse(f"{helper_name} = _legacy_rebound_helper").body[0],
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"
        ),
        namespace,
    )
    replacement = namespace[helper_name]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(
            _legacy_synthetic_section_ops(),
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
            base_ir=Unreadable(),
        )


def test_legacy_hostile_helper_assignment_rhs_walrus_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Assignment-RHS walrus helper rebind fails closed whole-module pin."""
    helper_name = "_rewrite_lo_op_source_effective"
    tip = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated = _legacy_mutate_helper_assignment_rhs_walrus_rebind_source(
        tip, helper_name
    )
    assert mutated != tip
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            temporal_rewrites_source=mutated
        )

    original_read = Path.read_text
    tree = ast.parse(mutated)
    rebound = _function_def_by_name(tree, "_legacy_rebound_helper")
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
            ast.parse(f"{helper_name} = _legacy_rebound_helper").body[0],
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"
        ),
        namespace,
    )
    replacement = namespace[helper_name]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _TEMPORAL_REWRITES:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            temporal_rewrites_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(
            _legacy_synthetic_section_ops(),
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
            base_ir=Unreadable(),
        )


def test_legacy_hostile_helper_import_reroute_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Import alias reroute under watched local name fails whole-module pin."""
    helper_name = "_rewrite_lo_op_source_effective"
    tip_temporal = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tip_rewrites = _TEMPORAL_REWRITES.read_text(encoding="utf-8")
    mutated_temporal, mutated_rewrites = (
        _legacy_mutate_helper_import_reroute_sources(
            tip_temporal, tip_rewrites, helper_name
        )
    )
    assert mutated_temporal != tip_temporal
    assert mutated_rewrites != tip_rewrites
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated_temporal,
            temporal_rewrites_source=mutated_rewrites,
        )

    original_read = Path.read_text
    rebound = _function_def_by_name(
        ast.parse(mutated_rewrites), "_legacy_rebound_helper"
    )
    namespace = dict(vars(_temporal_rewrites))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(rebound),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_TEMPORAL_REWRITES), "exec"
        ),
        namespace,
    )
    replacement = namespace["_legacy_rebound_helper"]
    monkeypatch.setattr(_temporal_rewrites, helper_name, replacement)
    monkeypatch.setattr(_temporal_postprocess, helper_name, replacement)

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated_temporal
        if self == _TEMPORAL_REWRITES:
            return mutated_rewrites
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated_temporal,
            temporal_rewrites_source=mutated_rewrites,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(
            _legacy_synthetic_section_ops(),
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
            base_ir=Unreadable(),
        )


def test_legacy_hostile_context_method_attribute_store_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Module attribute store replacing a context method fails whole-module pin."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_method_attribute_store_source(tip)
    assert mutated != tip
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_method = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    namespace = dict(vars(_temporal_postprocess))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            _legacy_section_forwarder_hostile_assignment(),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit),
            str(_PROCESS_TEMPORAL),
            "exec",
        ),
        namespace,
    )
    replacement = namespace["apply_section_commencement_overrides"]
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_method
    )


def test_legacy_hostile_context_class_decorator_rebind_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Class decorator method replacement fails closed whole-module pin."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    mutated = _legacy_mutate_context_class_decorator_rebind_source(tip)
    assert mutated != tip
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_read = Path.read_text
    original_method = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    namespace = dict(vars(_temporal_postprocess))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            _legacy_section_forwarder_hostile_assignment(),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit),
            str(_PROCESS_TEMPORAL),
            "exec",
        ),
        namespace,
    )
    replacement = namespace["apply_section_commencement_overrides"]
    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        replacement,
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_TEMPORAL:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_temporal_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_method
    )


def test_legacy_hostile_pipeline_local_constructor_shadow_fails_receiving_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Local constructor shadow in resolved body fails whole-module pin."""
    tip = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    mutated = _legacy_mutate_pipeline_local_constructor_shadow_source(tip)
    assert mutated != tip
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_base_ir_carriage_contract(
            process_pipeline_source=mutated
        )

    original_read = Path.read_text
    tree = ast.parse(mutated)
    subclass = next(
        n
        for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name == "_LegacyReviewContext"
    )
    fn = _function_def_by_name(tree, "_process_muutoslaki_resolved_body")
    namespace = dict(vars(_process_pipeline))
    unit = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")],
                level=0,
            ),
            copy.deepcopy(subclass),
            copy.deepcopy(fn),
        ],
        type_ignores=[],
    )
    exec(
        compile(
            ast.fix_missing_locations(unit), str(_PROCESS_PIPELINE), "exec"
        ),
        namespace,
    )
    new_owner = namespace["_LegacyReviewContext"]
    replacement = new_owner.apply_section_commencement_overrides
    monkeypatch.setattr(
        _process_pipeline, "_process_muutoslaki_resolved_body", namespace[fn.name]
    )

    def read_current(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == _PROCESS_PIPELINE:
            return mutated
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_current)
    with pytest.raises(
        AssertionError, match=_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH
    ):
        assert_legacy_unused_carriage_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=mutated,
        )

    class Unreadable:
        def __getattribute__(self, name: str) -> Any:
            raise _LegacyBaseIrTouched(name)

    ctx = SimpleNamespace()
    ctx.base_ir = Unreadable()
    ctx.amendment_id = "synthetic-review-control"
    ctx.source_model = SimpleNamespace(
        section_commencement_effective_override=lambda _: object()
    )
    with pytest.raises(_LegacyBaseIrTouched, match="kind"):
        replacement(ctx)


def _legacy_synthetic_section_ops() -> list[LegalOperation]:
    return [
        LegalOperation(
            op_id="legacy_synth_section_4a",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "4a"),)),
            source=OperationSource(
                statute_id="1995/454",
                enacted="1995-03-24",
                effective="1995-04-01",
            ),
            group_id="finland-johto:1995/454",
        ),
        LegalOperation(
            op_id="legacy_synth_unrelated",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
            source=OperationSource(
                statute_id="1995/454",
                enacted="1995-03-24",
                effective="1995-04-01",
            ),
            group_id="finland-johto:1995/454",
        ),
    ]


def _legacy_synthetic_chapter_ops() -> list[LegalOperation]:
    return [
        LegalOperation(
            op_id="legacy_synth_ch7",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "7"), ("section", "2"))),
            source=OperationSource(
                statute_id="2025/212",
                effective="2025-07-01",
            ),
            group_id="finland-johto:2025/212",
        ),
        LegalOperation(
            op_id="legacy_synth_ch6",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "6"), ("section", "1"))),
            source=OperationSource(
                statute_id="2025/212",
                effective="2025-07-01",
            ),
            group_id="finland-johto:2025/212",
        ),
    ]


def test_legacy_synthetic_section_override_rejects_extra_base_ir_argument() -> None:
    """Synthetic control: honest section rewrite needs no carried base_ir tree."""
    ops = _legacy_synthetic_section_ops()
    section_rewrite = cast(
        Any, _temporal_rewrites._rewrite_lo_op_source_effective
    )
    with pytest.raises(TypeError, match="base_ir"):
        section_rewrite(
            ops,
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
            base_ir=object(),
        )
    changed = _temporal_rewrites._rewrite_lo_op_source_effective(
        ops,
        "1995/454",
        dt.date(1995, 5, 1),
        chapter_section_map={None: {"4a"}},
    )
    assert changed is True
    assert ops[0].source is not None
    assert ops[0].source.effective == "1995-05-01"
    assert ops[0].action is StructuralAction.REPLACE
    assert ops[1].source is not None
    assert ops[1].source.effective == "1995-04-01"
    assert ops[1].action is StructuralAction.REPLACE


def test_legacy_synthetic_chapter_override_rejects_extra_base_ir_argument() -> None:
    """Synthetic control: honest chapter rewrite needs no carried base_ir tree."""
    ops = _legacy_synthetic_chapter_ops()
    chapter_rewrite = cast(
        Any, _temporal_rewrites._rewrite_lo_op_source_effective_for_chapters
    )
    with pytest.raises(TypeError, match="base_ir"):
        chapter_rewrite(
            ops,
            "2025/212",
            dt.date(2026, 11, 20),
            chapter_labels=frozenset({"7"}),
            new_group_id="finland-johto:2025/212:chapter_commencement",
            base_ir=object(),
        )
    touched = _temporal_rewrites._rewrite_lo_op_source_effective_for_chapters(
        ops,
        "2025/212",
        dt.date(2026, 11, 20),
        chapter_labels=frozenset({"7"}),
        new_group_id="finland-johto:2025/212:chapter_commencement",
    )
    assert touched == (
        LegalAddress(path=(("chapter", "7"), ("section", "2"))),
    )
    assert ops[0].source is not None
    assert ops[0].source.effective == "2026-11-20"
    assert ops[0].action is StructuralAction.REPLACE
    assert ops[1].source is not None
    assert ops[1].source.effective == "2025-07-01"


def test_legacy_synthetic_section_override_deliberate_tree_read_trips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Receiving-chain hostile: reintroduced section base_ir forward fails absence."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    method = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "apply_section_commencement_overrides"
    )
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) == "_rewrite_lo_op_source_effective"
        ):
            node.keywords.append(
                ast.keyword(
                    arg="base_ir",
                    value=ast.Attribute(
                        value=ast.Name(id="self", ctx=ast.Load()),
                        attr="base_ir",
                        ctx=ast.Load(),
                    ),
                )
            )
            break
    else:
        raise AssertionError("missing section rewrite helper call")
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            r"must not Load \*\.base_ir|must not forward base_ir|"
            "receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    # Install and execute the altered receiving entry: evaluating
    # base_ir=self.base_ir on an honest context (no dummy field) must
    # AttributeError; structural pin alone is not enough evidence.
    original_forwarder = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
    )
    replacement = _legacy_install_mutated_unit(
        path=_PROCESS_TEMPORAL,
        unit_name="apply_section_commencement_overrides",
        mutated_source=mutated,
        destination_module=_temporal_postprocess,
        class_owner=_temporal_postprocess.ProcessTemporalPostprocessContext,
    )
    entries: list[str] = []

    def installed(self: Any) -> None:
        entries.append("apply_section_commencement_overrides")
        return replacement(self)

    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_section_commencement_overrides",
        installed,
    )
    ctx = SimpleNamespace(
        source_model=SimpleNamespace(
            section_commencement_effective_override=lambda _: (
                "1995/454",
                {None: {"4a"}},
                dt.date(1995, 5, 1),
            )
        ),
        amendment_id="synthetic-deliberate-section-forward",
        lo_ops_out=_legacy_synthetic_section_ops(),
    )
    with pytest.raises(AttributeError, match="base_ir"):
        installed(ctx)
    assert entries == ["apply_section_commencement_overrides"]
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_section_commencement_overrides
        is not original_forwarder
    )

    # Active honest control remains green on the tip helper.
    ops = _legacy_synthetic_section_ops()
    assert (
        _temporal_rewrites._rewrite_lo_op_source_effective(
            ops,
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"4a"}},
        )
        is True
    )
    no_match = _legacy_synthetic_section_ops()
    assert (
        _temporal_rewrites._rewrite_lo_op_source_effective(
            no_match,
            "1995/454",
            dt.date(1995, 5, 1),
            chapter_section_map={None: {"no-such-section"}},
        )
        is False
    )


def test_legacy_synthetic_chapter_override_deliberate_tree_read_trips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Receiving-chain hostile: reintroduced chapter base_ir forward fails absence."""
    tip = _PROCESS_TEMPORAL.read_text(encoding="utf-8")
    tree = ast.parse(tip)
    ctx_cls = _class_def_by_name(tree, "ProcessTemporalPostprocessContext")
    method = next(
        n
        for n in ctx_cls.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "apply_chapter_commencement_overrides"
    )
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func)
            == "_rewrite_lo_op_source_effective_for_chapters"
        ):
            node.keywords.append(
                ast.keyword(
                    arg="base_ir",
                    value=ast.Attribute(
                        value=ast.Name(id="self", ctx=ast.Load()),
                        attr="base_ir",
                        ctx=ast.Load(),
                    ),
                )
            )
            break
    else:
        raise AssertionError("missing chapter rewrite helper call")
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    with pytest.raises(
        AssertionError,
        match=(
            f"{_LEGACY_RECEIVING_MODULE_AST_PIN_MATCH}|"
            r"must not Load \*\.base_ir|must not forward base_ir|"
            "receiving-chain body pin"
        ),
    ):
        assert_legacy_base_ir_carriage_contract(
            process_temporal_source=mutated
        )

    original_forwarder = (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_chapter_commencement_overrides
    )
    replacement = _legacy_install_mutated_unit(
        path=_PROCESS_TEMPORAL,
        unit_name="apply_chapter_commencement_overrides",
        mutated_source=mutated,
        destination_module=_temporal_postprocess,
        class_owner=_temporal_postprocess.ProcessTemporalPostprocessContext,
    )
    entries: list[str] = []

    def installed(self: Any) -> None:
        entries.append("apply_chapter_commencement_overrides")
        return replacement(self)

    monkeypatch.setattr(
        _temporal_postprocess.ProcessTemporalPostprocessContext,
        "apply_chapter_commencement_overrides",
        installed,
    )
    ctx = SimpleNamespace(
        source_model=SimpleNamespace(
            chapter_commencement_effective_overrides=lambda _: (
                (
                    "2025/212",
                    frozenset({"7"}),
                    dt.date(2026, 11, 20),
                ),
            )
        ),
        amendment_id="synthetic-deliberate-chapter-forward",
        lo_ops_out=_legacy_synthetic_chapter_ops(),
    )
    with pytest.raises(AttributeError, match="base_ir"):
        installed(ctx)
    assert entries == ["apply_chapter_commencement_overrides"]
    assert (
        _temporal_postprocess.ProcessTemporalPostprocessContext.apply_chapter_commencement_overrides
        is not original_forwarder
    )

    ops = _legacy_synthetic_chapter_ops()
    assert _temporal_rewrites._rewrite_lo_op_source_effective_for_chapters(
        ops,
        "2025/212",
        dt.date(2026, 11, 20),
        chapter_labels=frozenset({"7"}),
        new_group_id="finland-johto:2025/212:chapter_commencement",
    ) == (LegalAddress(path=(("chapter", "7"), ("section", "2"))),)
    no_match = _legacy_synthetic_chapter_ops()
    assert (
        _temporal_rewrites._rewrite_lo_op_source_effective_for_chapters(
            no_match,
            "2025/212",
            dt.date(2026, 11, 20),
            chapter_labels=frozenset({"99"}),
            new_group_id="finland-johto:2025/212:chapter_commencement",
        )
        == ()
    )


def _draft_context_allowlist_entries() -> tuple[
    ProcessSelectedConeAllowlistEntry, ...
]:
    matches = [
        e
        for e in ALLOWLIST_ENTRIES
        if _hit_match_key_from_entry(e) in _DRAFT_CONTEXT_PASS_KEYS
    ]
    assert len(matches) == 3, matches
    return tuple(matches)


@dataclass(frozen=True, slots=True)
class _DraftFlagBindingSite:
    """One local-scope binding of ``draft_sink_requested``."""

    kind: str
    node: ast.AST


def _import_alias_bound_name(alias: ast.alias) -> str:
    if alias.asname is not None:
        return alias.asname
    return alias.name.split(".", 1)[0]


def _nested_body_shares_draft_flag_cell(body: list[ast.stmt]) -> bool:
    """True if a nested body declares ``nonlocal`` for the draft flag."""
    for node in body:
        for child in ast.walk(node):
            if (
                isinstance(child, ast.Nonlocal)
                and _DRAFT_FLAG_NAME in child.names
            ):
                return True
    return False


def _collect_draft_flag_pattern_bindings(
    pattern: ast.pattern,
    sites: list[_DraftFlagBindingSite],
) -> None:
    """Record match-pattern bindings of the draft flag name."""
    name = _DRAFT_FLAG_NAME
    if isinstance(pattern, ast.MatchAs):
        if pattern.name == name:
            sites.append(_DraftFlagBindingSite("match_as", pattern))
        if pattern.pattern is not None:
            _collect_draft_flag_pattern_bindings(pattern.pattern, sites)
    elif isinstance(pattern, ast.MatchStar):
        if pattern.name == name:
            sites.append(_DraftFlagBindingSite("match_star", pattern))
    elif isinstance(pattern, ast.MatchMapping):
        for child in pattern.patterns:
            _collect_draft_flag_pattern_bindings(child, sites)
        if pattern.rest == name:
            sites.append(_DraftFlagBindingSite("match_mapping_rest", pattern))
    elif isinstance(pattern, ast.MatchSequence):
        for child in pattern.patterns:
            _collect_draft_flag_pattern_bindings(child, sites)
    elif isinstance(pattern, ast.MatchClass):
        for child in pattern.patterns:
            _collect_draft_flag_pattern_bindings(child, sites)
        for child in pattern.kwd_patterns:
            _collect_draft_flag_pattern_bindings(child, sites)
    elif isinstance(pattern, ast.MatchOr):
        for child in pattern.patterns:
            _collect_draft_flag_pattern_bindings(child, sites)


def _collect_draft_flag_arguments_enclosing(
    args: ast.arguments,
    sites: list[_DraftFlagBindingSite],
) -> None:
    """Walk defaults / annotations evaluated in the enclosing function scope."""
    for default in args.defaults:
        _collect_draft_flag_expr_bindings(default, sites)
    for default in args.kw_defaults:
        if default is not None:
            _collect_draft_flag_expr_bindings(default, sites)
    for arg in (
        *args.posonlyargs,
        *args.args,
        *args.kwonlyargs,
    ):
        if arg.annotation is not None:
            _collect_draft_flag_expr_bindings(arg.annotation, sites)
    if args.vararg is not None and args.vararg.annotation is not None:
        _collect_draft_flag_expr_bindings(args.vararg.annotation, sites)
    if args.kwarg is not None and args.kwarg.annotation is not None:
        _collect_draft_flag_expr_bindings(args.kwarg.annotation, sites)


def _collect_draft_flag_target_bindings(
    target: ast.AST,
    sites: list[_DraftFlagBindingSite],
    *,
    kind: str = "name_store",
) -> None:
    """Record assignment-like targets that bind the draft flag name.

    Also walks evaluated subexpressions inside complex targets (subscript
    slices, attribute bases) so enclosing walrus bindings are not skipped.
    """
    if isinstance(target, ast.Name):
        if target.id == _DRAFT_FLAG_NAME:
            sites.append(_DraftFlagBindingSite(kind, target))
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_draft_flag_target_bindings(elt, sites, kind=kind)
        return
    if isinstance(target, ast.Starred):
        _collect_draft_flag_target_bindings(target.value, sites, kind=kind)
        return
    if isinstance(target, ast.Subscript):
        _collect_draft_flag_expr_bindings(target.value, sites)
        _collect_draft_flag_expr_bindings(target.slice, sites)
        return
    if isinstance(target, ast.Attribute):
        _collect_draft_flag_expr_bindings(target.value, sites)
        return
    sites.append(
        _DraftFlagBindingSite(
            f"unsupported_target:{type(target).__name__}", target
        )
    )


def _collect_draft_flag_comprehension_generators(
    generators: list[ast.comprehension],
    sites: list[_DraftFlagBindingSite],
) -> None:
    """Walk comprehension iters/filters for enclosing-scope walrus bindings.

    Comprehension assignment targets bind the comprehension scope, not the
    enclosing function; only evaluated exprs (iter / ifs) are scanned.
    """
    for gen in generators:
        _collect_draft_flag_expr_bindings(gen.iter, sites)
        for if_expr in gen.ifs:
            _collect_draft_flag_expr_bindings(if_expr, sites)


def _collect_draft_flag_expr_bindings(
    expr: ast.AST,
    sites: list[_DraftFlagBindingSite],
) -> None:
    """Walk expressions for enclosing-scope draft-flag bindings.

    Traversal completeness: every expression position that can bind the
    enclosing flag is visited. Comprehension bodies/filters and function /
    lambda defaults evaluate (or walrus-bind) in the enclosing function;
    nested lambda/function *bodies* are separate scopes and are not scanned
    for ordinary locals (shared-cell ``nonlocal`` is handled at stmt level).
    """
    if isinstance(expr, ast.NamedExpr):
        _collect_draft_flag_target_bindings(
            expr.target, sites, kind="named_expr"
        )
        _collect_draft_flag_expr_bindings(expr.value, sites)
        return
    if isinstance(expr, ast.Lambda):
        _collect_draft_flag_arguments_enclosing(expr.args, sites)
        return
    if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        _collect_draft_flag_expr_bindings(expr.elt, sites)
        _collect_draft_flag_comprehension_generators(expr.generators, sites)
        return
    if isinstance(expr, ast.DictComp):
        _collect_draft_flag_expr_bindings(expr.key, sites)
        _collect_draft_flag_expr_bindings(expr.value, sites)
        _collect_draft_flag_comprehension_generators(expr.generators, sites)
        return
    if isinstance(expr, ast.Call):
        _collect_draft_flag_expr_bindings(expr.func, sites)
        for arg in expr.args:
            _collect_draft_flag_expr_bindings(arg, sites)
        for keyword in expr.keywords:
            _collect_draft_flag_expr_bindings(keyword.value, sites)
        return
    if isinstance(expr, ast.Slice):
        if expr.lower is not None:
            _collect_draft_flag_expr_bindings(expr.lower, sites)
        if expr.upper is not None:
            _collect_draft_flag_expr_bindings(expr.upper, sites)
        if expr.step is not None:
            _collect_draft_flag_expr_bindings(expr.step, sites)
        return
    for child in ast.iter_child_nodes(expr):
        if isinstance(child, ast.expr):
            _collect_draft_flag_expr_bindings(child, sites)
        elif isinstance(child, ast.keyword):
            _collect_draft_flag_expr_bindings(child.value, sites)
        elif isinstance(child, ast.pattern):
            _collect_draft_flag_pattern_bindings(child, sites)
        elif isinstance(child, ast.comprehension):
            _collect_draft_flag_comprehension_generators([child], sites)
        elif isinstance(child, ast.arguments):
            _collect_draft_flag_arguments_enclosing(child, sites)


def _collect_draft_flag_except_handlers(
    handlers: list[ast.ExceptHandler],
    sites: list[_DraftFlagBindingSite],
) -> None:
    name = _DRAFT_FLAG_NAME
    for handler in handlers:
        if handler.type is not None:
            _collect_draft_flag_expr_bindings(handler.type, sites)
        if handler.name == name:
            sites.append(_DraftFlagBindingSite("except_handler", handler))
        for child in handler.body:
            _collect_draft_flag_stmt_bindings(child, sites)


def _collect_draft_flag_stmt_bindings(
    stmt: ast.stmt,
    sites: list[_DraftFlagBindingSite],
) -> None:
    """Record enclosing-scope draft-flag bindings under one statement.

    Fail closed: unknown / unhandled statement forms become unsupported
    binding sites rather than silent skips.
    """
    name = _DRAFT_FLAG_NAME
    if isinstance(stmt, ast.Assign):
        for target in stmt.targets:
            _collect_draft_flag_target_bindings(target, sites)
        _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    if isinstance(stmt, ast.AnnAssign):
        _collect_draft_flag_target_bindings(
            stmt.target, sites, kind="ann_assign"
        )
        if stmt.annotation is not None:
            _collect_draft_flag_expr_bindings(stmt.annotation, sites)
        if stmt.value is not None:
            _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    if isinstance(stmt, ast.AugAssign):
        _collect_draft_flag_target_bindings(
            stmt.target, sites, kind="aug_assign"
        )
        _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if stmt.name == name:
            sites.append(_DraftFlagBindingSite("function_def", stmt))
        for decorator in stmt.decorator_list:
            _collect_draft_flag_expr_bindings(decorator, sites)
        _collect_draft_flag_arguments_enclosing(stmt.args, sites)
        if stmt.returns is not None:
            _collect_draft_flag_expr_bindings(stmt.returns, sites)
        type_params = getattr(stmt, "type_params", None)
        if type_params:
            for param in type_params:
                for child in ast.iter_child_nodes(param):
                    if isinstance(child, ast.expr):
                        _collect_draft_flag_expr_bindings(child, sites)
        if _nested_body_shares_draft_flag_cell(stmt.body):
            sites.append(_DraftFlagBindingSite("nonlocal_cell", stmt))
        return
    if isinstance(stmt, ast.ClassDef):
        if stmt.name == name:
            sites.append(_DraftFlagBindingSite("class_def", stmt))
        for decorator in stmt.decorator_list:
            _collect_draft_flag_expr_bindings(decorator, sites)
        for base in stmt.bases:
            _collect_draft_flag_expr_bindings(base, sites)
        for keyword in stmt.keywords:
            _collect_draft_flag_expr_bindings(keyword.value, sites)
        type_params = getattr(stmt, "type_params", None)
        if type_params:
            for param in type_params:
                for child in ast.iter_child_nodes(param):
                    if isinstance(child, ast.expr):
                        _collect_draft_flag_expr_bindings(child, sites)
        if _nested_body_shares_draft_flag_cell(stmt.body):
            sites.append(_DraftFlagBindingSite("nonlocal_cell", stmt))
        return
    if isinstance(stmt, ast.Import):
        for alias in stmt.names:
            if _import_alias_bound_name(alias) == name:
                sites.append(_DraftFlagBindingSite("import_alias", alias))
        return
    if isinstance(stmt, ast.ImportFrom):
        for alias in stmt.names:
            if alias.name == "*":
                continue
            if _import_alias_bound_name(alias) == name:
                sites.append(_DraftFlagBindingSite("import_alias", alias))
        return
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        _collect_draft_flag_target_bindings(stmt.target, sites, kind="for_target")
        _collect_draft_flag_expr_bindings(stmt.iter, sites)
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        for child in stmt.orelse:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        for item in stmt.items:
            _collect_draft_flag_expr_bindings(item.context_expr, sites)
            if item.optional_vars is not None:
                _collect_draft_flag_target_bindings(
                    item.optional_vars, sites, kind="with_target"
                )
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, ast.Try):
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        _collect_draft_flag_except_handlers(stmt.handlers, sites)
        for child in stmt.orelse:
            _collect_draft_flag_stmt_bindings(child, sites)
        for child in stmt.finalbody:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar):
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        _collect_draft_flag_except_handlers(stmt.handlers, sites)
        for child in stmt.orelse:
            _collect_draft_flag_stmt_bindings(child, sites)
        for child in stmt.finalbody:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, ast.Match):
        _collect_draft_flag_expr_bindings(stmt.subject, sites)
        for case in stmt.cases:
            _collect_draft_flag_pattern_bindings(case.pattern, sites)
            if case.guard is not None:
                _collect_draft_flag_expr_bindings(case.guard, sites)
            for child in case.body:
                _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, ast.If):
        _collect_draft_flag_expr_bindings(stmt.test, sites)
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        for child in stmt.orelse:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, ast.While):
        _collect_draft_flag_expr_bindings(stmt.test, sites)
        for child in stmt.body:
            _collect_draft_flag_stmt_bindings(child, sites)
        for child in stmt.orelse:
            _collect_draft_flag_stmt_bindings(child, sites)
        return
    if isinstance(stmt, ast.Expr):
        _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    if isinstance(stmt, ast.Return):
        if stmt.value is not None:
            _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    if isinstance(stmt, ast.Raise):
        if stmt.exc is not None:
            _collect_draft_flag_expr_bindings(stmt.exc, sites)
        if stmt.cause is not None:
            _collect_draft_flag_expr_bindings(stmt.cause, sites)
        return
    if isinstance(stmt, ast.Assert):
        _collect_draft_flag_expr_bindings(stmt.test, sites)
        if stmt.msg is not None:
            _collect_draft_flag_expr_bindings(stmt.msg, sites)
        return
    if isinstance(stmt, ast.Delete):
        for target in stmt.targets:
            _collect_draft_flag_target_bindings(
                target, sites, kind="delete_target"
            )
        return
    if isinstance(stmt, ast.Global):
        if name in stmt.names:
            sites.append(_DraftFlagBindingSite("global_decl", stmt))
        return
    if isinstance(stmt, ast.Nonlocal):
        if name in stmt.names:
            sites.append(_DraftFlagBindingSite("nonlocal_decl", stmt))
        return
    if isinstance(stmt, (ast.Pass, ast.Break, ast.Continue)):
        return
    if hasattr(ast, "TypeAlias") and isinstance(stmt, ast.TypeAlias):
        _collect_draft_flag_target_bindings(
            stmt.name, sites, kind="type_alias"
        )
        _collect_draft_flag_expr_bindings(stmt.value, sites)
        return
    sites.append(
        _DraftFlagBindingSite(
            f"unsupported_stmt:{type(stmt).__name__}", stmt
        )
    )


def _iter_local_draft_flag_bindings(
    root: ast.FunctionDef,
) -> list[_DraftFlagBindingSite]:
    """Finite enclosing-scope binding population for the draft sink flag.

    Two claims (kept distinct):

    1. **Admitted producer** — exactly two direct ``Assign``→``Name``
       bindings (initial ``False``, then the sink-armed pilot compare).
    2. **Traversal completeness** — every AST position that can bind or
       write this local in the enclosing function is visited and
       classified, or else recorded as fail-closed unsupported. Never
       silently skipped: comprehension bodies/filters, function/async/
       lambda defaults, call keywords, evaluated assignment-target
       components, ``TryStar``, exception-handler types, and nested
       ``nonlocal`` shared-cell writes.

    Nested function/class *bodies* are not scanned for ordinary locals;
    an explicit ``nonlocal draft_sink_requested`` inside them is.
    """
    sites: list[_DraftFlagBindingSite] = []
    args = root.args
    for arg in (
        *args.posonlyargs,
        *args.args,
        *args.kwonlyargs,
    ):
        if arg.arg == _DRAFT_FLAG_NAME:
            sites.append(_DraftFlagBindingSite("function_arg", arg))
    if args.vararg is not None and args.vararg.arg == _DRAFT_FLAG_NAME:
        sites.append(_DraftFlagBindingSite("function_arg", args.vararg))
    if args.kwarg is not None and args.kwarg.arg == _DRAFT_FLAG_NAME:
        sites.append(_DraftFlagBindingSite("function_arg", args.kwarg))
    _collect_draft_flag_arguments_enclosing(args, sites)
    if root.returns is not None:
        _collect_draft_flag_expr_bindings(root.returns, sites)
    for stmt in root.body:
        _collect_draft_flag_stmt_bindings(stmt, sites)
    return sites


def assert_draft_sink_flag_producer_contract(
    process_pipeline_source: str | None = None,
) -> None:
    """Bind nonfiring qualification to the finite draft flag binding grammar.

    Scope: enclosing local namespace of ``_process_muutoslaki_resolved_body``.

    **Admitted producer** (exactly two bindings, in source order):
      1. ``draft_sink_requested = False`` — direct ``Assign`` to ``Name``
      2. under sink arming:
         ``draft_sink_requested = amendment_id == FI_DRAFT_AMENDING_WORK_ID``
         — direct ``Assign`` to ``Name``, pilot id ``2000/1021``

    **Traversal completeness** (fail closed): every other enclosing-scope
    binding or shared-cell write of the name is visited and rejected —
    match captures, import aliases, nested def/class names, except
    handlers, parameters, AnnAssign/AugAssign/walrus/for/with targets,
    comprehension/filter/default/keyword walrus, ``TryStar`` bodies,
    handler type expressions, nested ``nonlocal`` cells, exotic targets,
    and unhandled statement forms. Silent skips are forbidden.
    """
    assert FI_DRAFT_AMENDING_WORK_ID == _DRAFT_PILOT_WORK_ID
    source = (
        process_pipeline_source
        if process_pipeline_source is not None
        else _PROCESS_PIPELINE.read_text(encoding="utf-8")
    )
    tree = ast.parse(source)
    root = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    parents = _build_parents(root)
    sites = _iter_local_draft_flag_bindings(root)
    assignments: list[ast.Assign] = []
    for site in sites:
        if site.kind != "name_store":
            raise AssertionError(
                "unsupported draft_sink_requested binding form "
                f"{site.kind}; accepted grammar admits only direct Assign "
                "Name stores (assign_name)"
            )
        parent = parents.get(site.node)
        if (
            not isinstance(parent, ast.Assign)
            or site.node not in parent.targets
        ):
            raise AssertionError(
                "draft_sink_requested write is not a direct Assign Name "
                f"target; got "
                f"{type(parent).__name__ if parent is not None else None}"
            )
        if parent not in assignments:
            assignments.append(parent)
    assignments.sort(key=lambda node: (node.lineno, node.col_offset))
    assert len(assignments) == 2, (
        "draft_sink_requested must have exactly two assignments; "
        f"got {[ast.unparse(a.value) for a in assignments]}"
    )
    assert len(sites) == 2, (
        "draft_sink_requested must have exactly two accepted local bindings; "
        f"got {len(sites)} kinds={[s.kind for s in sites]}"
    )
    assert ast.unparse(assignments[0].value) == _DRAFT_FLAG_INITIAL
    assert ast.unparse(assignments[1].value) == _DRAFT_FLAG_ARMED
    armed = assignments[1]
    guard = parents.get(armed)
    while guard is not None and not isinstance(guard, ast.If):
        guard = parents.get(guard)
    assert isinstance(guard, ast.If), (
        "armed draft_sink_requested assignment must sit under a sink-arming if"
    )
    assert armed in set(ast.walk(guard.body[0])) or any(
        armed in set(ast.walk(stmt)) for stmt in guard.body
    )


def _move_draft_consumer_call_to_orelse(
    source: str, consumer_name: str
) -> str:
    """Balanced opposite-arm move of one draft consumer's enclosing guard body."""
    tree = ast.parse(source)
    root = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    call = next(
        n
        for n in ast.walk(root)
        if isinstance(n, ast.Call) and ast.unparse(n.func) == consumer_name
    )
    parents = _build_parents(root)
    assert _draft_sink_requested_positive_body_holds(parents, call)
    guard = next(
        n
        for n in root.body
        if isinstance(n, ast.If)
        and call in set(ast.walk(n))
        and any(
            isinstance(conjunct, ast.Name)
            and conjunct.id == "draft_sink_requested"
            for conjunct in _and_conjuncts(n.test)
        )
    )
    assert not guard.orelse
    guard.orelse = list(guard.body)
    guard.body = [ast.Pass()]
    return ast.unparse(ast.fix_missing_locations(tree))


def _move_draft_consumer_call_to_condition(
    source: str, consumer_name: str
) -> str:
    """Balanced move of one draft ``context=ctx`` call into its outer ``If.test``.

    Removes the original call expression and inserts a single
    ``consumer(context=ctx)`` as the leading conjunct of the enclosing
    ``draft_sink_requested`` guard. The occurrence then sits in the condition
    arm, not the positive body.
    """
    tree = ast.parse(source)
    root = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    call = next(
        n
        for n in ast.walk(root)
        if isinstance(n, ast.Call) and ast.unparse(n.func) == consumer_name
    )
    parents = _build_parents(root)
    assert _draft_sink_requested_positive_body_holds(parents, call)
    guard = next(
        n
        for n in root.body
        if isinstance(n, ast.If)
        and call in set(ast.walk(n))
        and any(
            isinstance(conjunct, ast.Name)
            and conjunct.id == "draft_sink_requested"
            for conjunct in _and_conjuncts(n.test)
        )
    )
    parent = parents[call]
    for field, value in ast.iter_fields(parent):
        if value is call:
            setattr(parent, field, ast.Constant(value=None))
        elif isinstance(value, list):
            setattr(
                parent,
                field,
                [
                    ast.Constant(value=None) if item is call else item
                    for item in value
                ],
            )
    moved = ast.Call(
        func=ast.Name(id=consumer_name, ctx=ast.Load()),
        args=[],
        keywords=[
            ast.keyword(
                arg="context",
                value=ast.Name(id="ctx", ctx=ast.Load()),
            )
        ],
    )
    guard.test = ast.BoolOp(op=ast.And(), values=[moved, guard.test])
    mutated = ast.unparse(ast.fix_missing_locations(tree))
    parents_after = _build_parents(
        next(
            n
            for n in ast.parse(mutated).body
            if isinstance(n, ast.FunctionDef)
            and n.name == "_process_muutoslaki_resolved_body"
        )
    )
    moved_after = next(
        n
        for n in parents_after
        if isinstance(n, ast.Call) and ast.unparse(n.func) == consumer_name
    )
    assert not _draft_sink_requested_positive_body_holds(
        parents_after, moved_after
    )
    return mutated


def _place_draft_consumer_outside_guard(
    source: str, consumer_name: str
) -> str:
    """Move one draft ``context=ctx`` call outside any draft_sink_requested body."""
    needle = f"    {consumer_name}(context=ctx)\n"
    # Prefer a minimal stand-alone call placed before flag init; remove is not
    # required — duplication outside the guard already fails population, and
    # a pre-init placement yields unexpected_draft_* via classification.
    anchor = "    draft_sink_requested = False\n"
    assert source.count(anchor) == 1
    assert needle.strip() not in source.split(anchor, 1)[0]
    return source.replace(
        anchor,
        f"    {consumer_name}(context=ctx)\n" + anchor,
        1,
    )


def _draft_guard_trace_linenos(source: str) -> frozenset[int]:
    """First executable Name lineno in each draft outer guard test."""
    tree = ast.parse(source)
    root = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    names = set(_DRAFT_CONSUMER_CALLEES)
    lines: set[int] = set()
    for node in root.body:
        if not isinstance(node, ast.If):
            continue
        if not any(
            isinstance(conjunct, ast.Name)
            and conjunct.id == "draft_sink_requested"
            for conjunct in _and_conjuncts(node.test)
        ):
            continue
        if not any(
            isinstance(child, ast.Call) and ast.unparse(child.func) in names
            for child in ast.walk(node)
        ):
            continue
        name_nodes = [
            child
            for child in ast.walk(node.test)
            if isinstance(child, ast.Name) and child.lineno is not None
        ]
        assert name_nodes
        lines.add(min(child.lineno for child in name_nodes))
    assert len(lines) == 2, lines
    return frozenset(lines)


def _run_draft_context_profile_case(
    *,
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    sink_fields: tuple[str, ...],
) -> dict[str, Any]:
    """Drive production process with draft callee tripwires + flag observation."""
    from tests.test_fi_amendment_source_plan_unit_owned_redirect import (
        _poison_normalize_and_compile,
        _process as _owned_process,
    )

    assert amendment_id != FI_DRAFT_AMENDING_WORK_ID
    poison = _poison_normalize_and_compile(monkeypatch)
    source = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    guard_lines = _draft_guard_trace_linenos(source)
    targets = (
        (_fi_dry_run_shadow, "verify_fi_draft_dry_run_transition"),
        (_fi_local_admission, "try_admit_and_commit_fi_draft_transition"),
        (_fi_local_admission, "try_admit_fi_draft_transition"),
    )
    calls: list[str] = []

    def trap(*_args: Any, **_kwargs: Any) -> Any:
        calls.append("draft call")
        raise AssertionError(
            "draft callee reached on selected Replace witness"
        )

    for module, name in targets:
        monkeypatch.setattr(module, name, trap)

    observed: dict[int, tuple[bool, bool]] = {}
    code = _process_pipeline._process_muutoslaki_resolved_body.__code__
    old_trace = sys.gettrace()

    def trace(frame: Any, event: str, _arg: Any) -> Any:
        if frame.f_code is not code:
            return None
        if event == "line" and frame.f_lineno in guard_lines:
            observed[frame.f_lineno] = (
                frame.f_locals["draft_sink_requested"],
                frame.f_locals["unit_owned_selected_path"],
            )
        return trace

    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        **{name: [] for name in sink_fields},
    )
    sys.settrace(trace)
    try:
        result, returned_sinks = _owned_process(
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
            sinks=sinks,
        )
    finally:
        sys.settrace(old_trace)

    assert returned_sinks is sinks
    assert observed == {line: (False, True) for line in guard_lines}, observed
    assert calls == []
    assert poison == {"normalize": 0, "compile": 0}, poison
    unit_check = result.amendment_vertical_shadow_observations[0].unit_check
    assert (
        unit_check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    for name in sink_fields:
        rows = getattr(sinks, name)
        assert len(rows) == 1, (name, rows)
        if name == "draft_repeated_shadows_out":
            assert type(rows[0]) is _fi_dry_run_shadow.FiRepeatedShadowRejected
        else:
            assert type(rows[0]) is _fi_local_admission.FiLocalAdmissionRejected
        assert rows[0].code.name == "OUT_OF_SCOPE"
    return {
        "result": result,
        "sinks": sinks,
        "observed": observed,
        "calls": calls,
        "poison": poison,
    }


def assert_proved_nonfiring_draft_selected_profile_disposition(
    monkeypatch: pytest.MonkeyPatch,
    *,
    witnesses: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        _PROVED_NONFIRING_DRAFT_CONTEXT_WITNESSES
    ),
    process_pipeline_source: str | None = None,
) -> None:
    """Qualify the three draft terminals only with matching native proofs.

    Omitted, mismatched, skipped, or failing witnesses cannot leave the
    PROVED-NONFIRING-SELECTED-PROFILE draft labels standing alone. Native
    evidence always executes the tip ``process_pipeline`` implementation; an
    alternate ``process_pipeline_source`` may be checked structurally but
    cannot silently certify via a different subject's native run.
    """
    entries = _draft_context_allowlist_entries()
    assert all(
        e.category == "PROVED-NONFIRING-SELECTED-PROFILE" for e in entries
    )
    assert {e.branch_predicate for e in entries} == {
        "draft_verification",
        "draft_admission",
    }
    assert sum(
        1 for e in entries if e.branch_predicate == "draft_admission"
    ) == 2
    assert_draft_sink_flag_producer_contract(process_pipeline_source)
    tip_source = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    if (
        process_pipeline_source is not None
        and process_pipeline_source != tip_source
    ):
        raise AssertionError(
            "draft nonfiring native evidence requires the tip "
            "process_pipeline implementation; alternate "
            "process_pipeline_source is not bound to native execution"
        )
    assert witnesses == _PROVED_NONFIRING_DRAFT_CONTEXT_WITNESSES, (
        "draft disposition witnesses must match the checked selected Replace "
        f"profile; got {witnesses!r}"
    )
    sink_modes: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ordinary", ()),
        ("verification", ("draft_repeated_shadows_out",)),
        ("admission", ("draft_admitted_attempts_out",)),
        ("commit", ("draft_local_transition_commits_out",)),
        (
            "combined",
            (
                "draft_repeated_shadows_out",
                "draft_admitted_attempts_out",
                "draft_local_transition_commits_out",
            ),
        ),
    )
    for amendment_id, parent_id, labels in witnesses:
        for _mode, fields in sink_modes:
            _run_draft_context_profile_case(
                monkeypatch=monkeypatch,
                amendment_id=amendment_id,
                parent_id=parent_id,
                labels=labels,
                sink_fields=fields,
            )


def test_draft_context_proved_nonfiring_native_witnesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both checked Replace witnesses: draft guards reached; callees nonfire."""
    assert_proved_nonfiring_draft_selected_profile_disposition(monkeypatch)


def test_draft_context_proved_nonfiring_mismatched_witnesses_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleted/mismatched witness set must not qualify the draft terminals."""
    with pytest.raises(AssertionError, match="draft disposition witnesses"):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            witnesses=(("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),),
        )


@pytest.mark.parametrize("consumer_name", _DRAFT_CONSUMER_CALLEES)
def test_hostile_draft_consumer_moved_to_else_fails_census(
    monkeypatch: pytest.MonkeyPatch,
    consumer_name: str,
) -> None:
    """Opposite-arm move must not keep draft_verification/admission labels."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    control = assert_process_selected_cone_census(
        discover_process_selected_cone_hits()
    )
    assert len(control) == 97
    moved = _move_draft_consumer_call_to_orelse(base, consumer_name)
    assert moved != base
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, moved
    )
    try:
        with pytest.raises(
            AssertionError,
            match=(
                "UNCATEGORIZED|unexpected_draft|population|stale"
            ),
        ):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=moved
                )
            )
    finally:
        assert real_read_text(_PROCESS_PIPELINE, encoding="utf-8") == original


@pytest.mark.parametrize("consumer_name", _DRAFT_CONSUMER_CALLEES)
def test_hostile_draft_consumer_moved_to_condition_fails_census(
    monkeypatch: pytest.MonkeyPatch,
    consumer_name: str,
) -> None:
    """Condition-arm placement must not keep draft_verification/admission labels."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    control = assert_process_selected_cone_census(
        discover_process_selected_cone_hits()
    )
    assert len(control) == 97
    moved = _move_draft_consumer_call_to_condition(base, consumer_name)
    assert moved != base
    assert_draft_sink_flag_producer_contract(moved)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, moved
    )
    try:
        with pytest.raises(
            AssertionError,
            match=(
                "UNCATEGORIZED|unexpected_draft|population|stale"
            ),
        ):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=moved
                )
            )
    finally:
        assert real_read_text(_PROCESS_PIPELINE, encoding="utf-8") == original


@pytest.mark.parametrize("consumer_name", _DRAFT_CONSUMER_CALLEES)
def test_hostile_draft_consumer_outside_guard_fails_census(
    monkeypatch: pytest.MonkeyPatch,
    consumer_name: str,
) -> None:
    """Placement outside the draft_sink_requested body must fail census."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    outside = _place_draft_consumer_outside_guard(base, consumer_name)
    assert outside != base
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, outside
    )
    try:
        with pytest.raises(
            AssertionError,
            match="UNCATEGORIZED|unexpected_draft|population|stale",
        ):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=outside
                )
            )
    finally:
        assert real_read_text(_PROCESS_PIPELINE, encoding="utf-8") == original


@pytest.mark.parametrize("consumer_name", _DRAFT_CONSUMER_CALLEES)
def test_hostile_draft_consumer_duplicated_fails_census(
    monkeypatch: pytest.MonkeyPatch,
    consumer_name: str,
) -> None:
    """Duplicate draft ``context=ctx`` call before flag init fails population."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    anchor = "    draft_sink_requested = False\n"
    assert base.count(anchor) == 1
    duplicated = base.replace(
        anchor,
        f"    {consumer_name}(context=ctx)\n" + anchor,
        1,
    )
    ast.parse(duplicated)
    original, real_read_text = _with_substituted_process_pipeline(
        monkeypatch, duplicated
    )
    try:
        with pytest.raises(AssertionError, match="population|UNCATEGORIZED"):
            assert_process_selected_cone_census(
                discover_process_selected_cone_hits(
                    process_pipeline_source=duplicated
                )
            )
    finally:
        assert real_read_text(_PROCESS_PIPELINE, encoding="utf-8") == original


def test_hostile_draft_flag_forced_true_fails_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forced-true flag producer must refuse coupled nonfiring qualification."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    forced = base.replace(
        "draft_sink_requested = amendment_id == FI_DRAFT_AMENDING_WORK_ID",
        "draft_sink_requested = True",
        1,
    )
    assert forced != base
    # Body ownership alone still categorizes; flag contract must refuse.
    hits = assert_process_selected_cone_census(
        discover_process_selected_cone_hits(process_pipeline_source=forced)
    )
    assert len(hits) == 97
    with pytest.raises(AssertionError, match="draft_sink_requested|True|2"):
        assert_draft_sink_flag_producer_contract(forced)
    with pytest.raises(AssertionError):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=forced,
        )


def test_hostile_draft_pilot_id_mismatch_fails_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pilot-ID comparison mismatch must refuse coupled nonfiring qualification."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    mismatched = base.replace(
        "draft_sink_requested = amendment_id == FI_DRAFT_AMENDING_WORK_ID",
        'draft_sink_requested = amendment_id == "2026/87"',
        1,
    )
    assert mismatched != base
    hits = assert_process_selected_cone_census(
        discover_process_selected_cone_hits(
            process_pipeline_source=mismatched
        )
    )
    assert len(hits) == 97
    with pytest.raises(AssertionError, match="FI_DRAFT_AMENDING_WORK_ID|2"):
        assert_draft_sink_flag_producer_contract(mismatched)
    with pytest.raises(AssertionError):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=mismatched,
        )


def test_hostile_draft_flag_tuple_reassignment_fails_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tuple-target flag store must refuse producer and coupled qualification."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    anchor = (
        "        draft_sink_requested = "
        "amendment_id == FI_DRAFT_AMENDING_WORK_ID\n"
    )
    assert base.count(anchor) == 1
    mutated = base.replace(
        anchor,
        anchor + "        draft_sink_requested, = (True,)\n",
        1,
    )
    assert mutated != base
    tree = ast.parse(mutated)
    root = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    stores = [
        n
        for n in ast.walk(root)
        if isinstance(n, ast.Name)
        and n.id == "draft_sink_requested"
        and isinstance(n.ctx, ast.Store)
    ]
    assert len(stores) == 3
    hits = assert_process_selected_cone_census(
        discover_process_selected_cone_hits(process_pipeline_source=mutated)
    )
    assert len(hits) == 97
    with pytest.raises(
        AssertionError,
        match="direct Assign Name|Tuple|draft_sink_requested",
    ):
        assert_draft_sink_flag_producer_contract(mutated)
    with pytest.raises(AssertionError):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=mutated,
        )


def test_hostile_draft_alternate_source_not_natively_qualified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Alternate source must not certify via tip native execution."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    # Comment-only delta: AST flag producer stays exact; subject differs.
    altered = base.replace(
        "    draft_sink_requested = False\n",
        "    draft_sink_requested = False  # census-subject-probe\n",
        1,
    )
    assert altered != base
    assert_draft_sink_flag_producer_contract(altered)
    with pytest.raises(
        AssertionError,
        match="alternate process_pipeline_source|not bound to native",
    ):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=altered,
        )


def _reduced_draft_flag_binding_truthy(extra_binding_source: str) -> bool:
    """Independent reduced control: non-pilot ID + extra binding → truthy flag.

    Retains the two accepted assignments, then applies one unsupported binding
    form inside a nested function so ``nonlocal`` cell writes are valid.
    Synthetic demonstration of Python binding semantics — not a native
    production run of a modified process_pipeline.
    """
    ns: dict[str, Any] = {}
    extra = "".join(
        (f"    {line}" if line.strip() else line)
        for line in extra_binding_source.splitlines(keepends=True)
    )
    if extra and not extra.endswith("\n"):
        extra += "\n"
    script = (
        "def _probe():\n"
        f"    {_DRAFT_FLAG_NAME} = False\n"
        "    amendment_id = '2026/87'\n"
        f"    {_DRAFT_FLAG_NAME} = amendment_id == {_DRAFT_PILOT_WORK_ID!r}\n"
        f"{extra}"
        f"    return bool({_DRAFT_FLAG_NAME})\n"
        "_result = _probe()\n"
    )
    exec(compile(script, "<draft-flag-binding-hostile>", "exec"), ns, ns)
    return bool(ns["_result"])


@pytest.mark.parametrize(
    ("binding_kind", "splice", "match"),
    _DRAFT_FLAG_UNSUPPORTED_BINDING_HOSTILES,
    ids=[row[0] for row in _DRAFT_FLAG_UNSUPPORTED_BINDING_HOSTILES],
)
def test_hostile_draft_flag_unsupported_binding_fails_qualification(
    monkeypatch: pytest.MonkeyPatch,
    binding_kind: str,
    splice: str,
    match: str,
) -> None:
    """Non-Assign local bindings of the flag must fail the finite grammar."""
    base = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    anchor = (
        "        draft_sink_requested = "
        "amendment_id == FI_DRAFT_AMENDING_WORK_ID\n"
    )
    assert base.count(anchor) == 1
    mutated = base.replace(anchor, anchor + splice, 1)
    assert mutated != base
    ast.parse(mutated)
    # Reduced executable: same two assignments + this binding → truthy flag.
    dedented = "\n".join(
        line[8:] if line.startswith("        ") else line
        for line in splice.splitlines(keepends=True)
    )
    assert _reduced_draft_flag_binding_truthy(dedented) is True, binding_kind
    hits = assert_process_selected_cone_census(
        discover_process_selected_cone_hits(process_pipeline_source=mutated)
    )
    assert len(hits) == 97
    with pytest.raises(AssertionError, match=match):
        assert_draft_sink_flag_producer_contract(mutated)
    with pytest.raises(AssertionError):
        assert_proved_nonfiring_draft_selected_profile_disposition(
            monkeypatch,
            process_pipeline_source=mutated,
        )


def test_draft_sink_flag_producer_contract_on_tip() -> None:
    """Unmodified tip exposes the exact accepted draft flag producer."""
    assert_draft_sink_flag_producer_contract()
    tip = _PROCESS_PIPELINE.read_text(encoding="utf-8")
    root = next(
        n
        for n in ast.parse(tip).body
        if isinstance(n, ast.FunctionDef)
        and n.name == "_process_muutoslaki_resolved_body"
    )
    kinds = [site.kind for site in _iter_local_draft_flag_bindings(root)]
    assert kinds == ["name_store", "name_store"]
