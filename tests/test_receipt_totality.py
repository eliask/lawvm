"""B-enforcement increment 5: the universal receipt-totality CONTRACT (observe).

Design reference: ``notes/B_ENFORCEMENT_STATUS.md`` §6 (the FI-battery →
seam-status table; the ``receipt-totality`` row) + §6.2 (second bullet:
"Receipt-totality → contract-checked seam output") + §3(c). FI reference:
``finland/apply_resolved_op._collect_op_write_receipt`` (the per-op
``WriteReceipt`` producer the seam's ``emit_receipts`` generalizes).

WHAT THIS CONTRACT IS. The seam already SYNTHESIZES the per-op
:class:`~lawvm.core.write_receipt.WriteReceipt` (``apply_seam._synthesize_receipt``,
gated on ``profile.emit_receipts``). What was MISSING is the TOTALITY contract —
the receipt analogue of coverage-totality:

    every landed write ⇒ exactly one receipt; no receipt without a landed write
    (i.e. landed-writes ↔ receipts is a bijection).

``core/receipt_totality.check_receipt_totality`` is the pure, dependency-light
contract over an accumulated per-op ledger. The seam runs it over the per-op slice
(a one-entry ledger of THIS op's (landed, receipt) outcome) and routes a broken-arm
witness — one non-blocking ``APPLY.RECEIPT_TOTALITY_OBSERVED`` observation — to the
SEPARATE :attr:`AppliedOp.observations` lane, NEVER to :attr:`AppliedOp.findings`.
That separation is the byte-identity mechanism (the six byte-identity gates read
``findings``/receipts, not ``observations``).

THE DEFAULT IS 0-DELTA. The receipt-emitting tree profiles synthesize exactly one
receipt per landed write on the same ``landed`` seam branch, so the contract is
silent for them; the non-emitting profiles set ``emit_receipts=False``
(``receipts_expected=False``), so a landed write with no receipt is a declared
no-receipt fold, not a broken bijection. This test asserts the CONTRACT MECHANISM
on a synthetic profile — receipt present → quiet; spurious receipt → exactly
one observation — and separately pins the seam's content-identical no-op
normalization. It does not depend on any frontend's transient receipt count
(EE, which a sibling lane is concurrently making emit receipts, would change).
"""
from __future__ import annotations

import lawvm.core.apply_seam as apply_seam_module
from typing import Any, cast

import pytest
from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    RECEIPT_TOTALITY_OBSERVED_FINDING_CODE,
    ApplyProfile,
    AppliedOp,
    MaterializeResult,
    apply_op,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.phase_result import Finding
from lawvm.core.receipt_totality import (
    RECEIPT_TOTALITY_REQUIRED_FINDING_CODE,
    ReceiptLedgerEntry,
    ReceiptTotalityFindingDetail,
    ReceiptTotalityMode,
    check_receipt_totality,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.write_receipt import WriteReceipt


# ── A small tree materializer + op corpus shared across the cases ─────────────


def _addr(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _op(op_id: str, label: str, action: StructuralAction) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=action,
        target=_addr(label),
        payload=IRNode(kind=IRNodeKind.SECTION, label=label, text=f"new {label}"),
        source=OperationSource(statute_id="act/2025", effective="2026-01-01"),
    )


def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(
            IRNode(kind=IRNodeKind.SECTION, label=str(n), text=f"Original {n}")
            for n in (1, 2, 3)
        ),
    )


def _tree_materializer(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
    """A minimal section-patch materializer that lands a CoW write on the target."""
    label = op.target.leaf_label()
    path = tree_ops.find(before, "section", label) if label else None
    if path is None:
        return MaterializeResult(new_state=before, applied=False)
    node = tree_ops.resolve(before, list(path))
    if node is None:
        return MaterializeResult(new_state=before, applied=False)
    new_node = IRNode(kind=node.kind, label=node.label, text="patched")
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, new_node))


def _profile(
    jurisdiction: str = "syn",
    *,
    emit_receipts: bool = True,
    receipt_totality_mode: ReceiptTotalityMode = "block",
) -> ApplyProfile[IRNode]:
    """A representative ``boundary_mode="off"`` tree profile (the production shape)."""
    return ApplyProfile(
        jurisdiction=jurisdiction,
        materializer=_tree_materializer,
        boundary_mode="off",
        emit_receipts=emit_receipts,
        receipt_totality_mode=receipt_totality_mode,
        emit_coverage=False,
    )


def _wr(op_id: str = "r") -> WriteReceipt:
    return WriteReceipt(
        op_id=op_id,
        helper="syn::apply_op::replace::section",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
    )


def test_write_receipt_rejects_malformed_footprint_paths() -> None:
    """Receipt footprints cannot smuggle invalid or mutable path shapes."""
    with pytest.raises(ValueError, match="created_paths"):
        WriteReceipt(
            op_id="bad-kind",
            helper="test",
            action="replace",
            bound_target_path=None,
            landed_primary_path=None,
            created_paths=((("", "1"),),),
        )
    with pytest.raises(TypeError, match="replaced_paths"):
        WriteReceipt(
            op_id="mutable-paths",
            helper="test",
            action="replace",
            bound_target_path=None,
            landed_primary_path=None,
            replaced_paths=cast(Any, [(('section', '1'),)]),
        )
    with pytest.raises(TypeError, match="renumbered_paths"):
        WriteReceipt(
            op_id="mutable-renumber",
            helper="test",
            action="renumber",
            bound_target_path=None,
            landed_primary_path=None,
            renumbered_paths=cast(Any, []),
        )


# ── The registry contract for the new codes (fresh observation + STAGED twin) ──


def test_observation_code_registered_as_observation_role() -> None:
    """The new code is a fresh observation-role twin of the strict block."""
    spec = get_finding_spec(RECEIPT_TOTALITY_OBSERVED_FINDING_CODE)
    assert spec is not None
    assert spec.role == "observation"
    assert spec.default_enforcement == "warn"


def test_required_code_registered_as_staged_violation_twin() -> None:
    """The STAGED strict-blocking twin is a DISTINCT violation-role code."""
    required = get_finding_spec(RECEIPT_TOTALITY_REQUIRED_FINDING_CODE)
    assert required is not None
    assert required.role == "violation"
    assert required.default_enforcement == "hard_fail"
    assert (
        RECEIPT_TOTALITY_OBSERVED_FINDING_CODE != RECEIPT_TOTALITY_REQUIRED_FINDING_CODE
    )


# ── The contract function: the bijection arms over an accumulated ledger ───────


def test_clean_one_to_one_ledger_is_total_and_silent() -> None:
    """A landed write WITH exactly one receipt: bijection holds, no witness."""
    ledger = (
        ReceiptLedgerEntry(op_id="a", landed=True, receipt=_wr("a")),
        ReceiptLedgerEntry(op_id="b", landed=True, receipt=_wr("b")),
        # A skipped op with no receipt is fine (it landed no write).
        ReceiptLedgerEntry(op_id="c", landed=False, receipt=None),
    )
    report = check_receipt_totality(ledger, receipts_expected=True)
    assert report.is_total
    assert report.findings == ()
    assert report.landed_writes == 2
    assert report.receipts == 2


def test_missing_receipt_for_landed_write_fires_one_observation() -> None:
    """A landed write with NO receipt (receipts expected) → exactly one witness."""
    ledger = (
        ReceiptLedgerEntry(op_id="a", landed=True, receipt=_wr("a")),
        ReceiptLedgerEntry(op_id="gap", landed=True, receipt=None),  # the break
    )
    report = check_receipt_totality(
        ledger, receipts_expected=True, source_statute="act/2025", jurisdiction="syn"
    )
    assert not report.is_total
    assert report.missing_receipt_op_ids == ("gap",)
    assert report.spurious_receipt_op_ids == ()
    assert len(report.findings) == 1
    obs = report.findings[0]
    assert isinstance(obs, Finding)
    assert obs.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
    assert obs.role == "observation"
    assert obs.blocking is False
    assert obs.detail["arm"] == "missing_receipt"
    assert obs.detail["op_id"] == "gap"
    assert obs.detail["owner"] == "apply_seam_receipt_totality"


def test_spurious_receipt_without_landed_write_fires_one_observation() -> None:
    """A receipt whose op did NOT land a write → exactly one witness (any setting)."""
    ledger = (ReceiptLedgerEntry(op_id="ghost", landed=False, receipt=_wr("ghost")),)
    # Spurious is a violation even when receipts are NOT expected (a receipt is the
    # record of a LANDED write; one with no landed write is a lie the audit sees).
    report = check_receipt_totality(ledger, receipts_expected=False)
    assert not report.is_total
    assert report.spurious_receipt_op_ids == ("ghost",)
    assert report.missing_receipt_op_ids == ()
    assert len(report.findings) == 1
    assert report.findings[0].detail["arm"] == "spurious_receipt"


def test_missing_receipt_is_silent_when_receipts_not_expected() -> None:
    """``emit_receipts=False`` lands writes with no receipt: a declared no-receipt fold."""
    ledger = (ReceiptLedgerEntry(op_id="a", landed=True, receipt=None),)
    report = check_receipt_totality(ledger, receipts_expected=False)
    assert report.is_total
    assert report.findings == ()


def test_receipt_ledger_entry_rejects_non_boolean_landed() -> None:
    """A truthy non-bool must not masquerade as a landed write."""
    with pytest.raises(TypeError, match="landed must be a boolean"):
        ReceiptLedgerEntry(op_id="bad", landed=cast(Any, 1), receipt=None)


def test_receipt_ledger_entry_rejects_non_receipt_payload() -> None:
    """An arbitrary non-None object must not masquerade as a WriteReceipt."""
    with pytest.raises(TypeError, match="receipt must be a WriteReceipt"):
        ReceiptLedgerEntry(op_id="bad", landed=False, receipt=cast(Any, object()))


def test_receipt_totality_rejects_non_ledger_entries_at_the_typed_waist() -> None:
    """Look-alike rows fail explicitly instead of incidental attribute access."""
    with pytest.raises(TypeError, match="receipt ledger entries must be ReceiptLedgerEntry"):
        check_receipt_totality((cast(Any, object()),), receipts_expected=True)


def test_receipt_totality_requires_boolean_expectation_flag() -> None:
    """The profile contract must not branch on truthiness of a malformed flag."""
    with pytest.raises(TypeError, match="receipts_expected must be a boolean"):
        check_receipt_totality((), receipts_expected=cast(Any, 1))


def test_receipt_totality_detail_is_typed_before_legacy_projection() -> None:
    """The APPLY detail carrier validates fields before projecting the mapping."""
    detail = ReceiptTotalityFindingDetail(
        message="missing receipt",
        arm="missing_receipt",
        op_id="gap",
        jurisdiction="syn",
        owner="apply_seam_receipt_totality",
    )
    assert not hasattr(detail, "__dict__")
    assert detail.to_jsonable() == {
        "message": "missing receipt",
        "arm": "missing_receipt",
        "op_id": "gap",
        "jurisdiction": "syn",
        "owner": "apply_seam_receipt_totality",
    }
    with pytest.raises(ValueError, match="arm must be"):
        ReceiptTotalityFindingDetail(
            message="bad arm",
            arm=cast(Any, "unknown"),
            op_id="gap",
            jurisdiction="syn",
            owner="apply_seam_receipt_totality",
        )
    with pytest.raises(ValueError, match="owner must be"):
        ReceiptTotalityFindingDetail(
            message="bad owner",
            arm="missing_receipt",
            op_id="gap",
            jurisdiction="syn",
            owner="other",
        )


# ── The seam runs the contract per-op and routes the witness to observations ───


def test_seam_landed_write_with_receipt_is_quiet() -> None:
    """A receipt-emitting profile: the landed write carries one receipt → no witness."""
    op = _op("a", "1", StructuralAction.REPLACE)
    profile = _profile(
        emit_receipts=True,
        receipt_totality_mode="observe",
    )
    applied: AppliedOp[IRNode] = apply_op(
        _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert applied.applied
    assert applied.write_receipt is not None
    assert not [
        f
        for f in applied.observations
        if f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
    ]


def test_seam_landed_write_missing_receipt_fires_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A profile that claims to emit receipts but whose synthesis yielded none.

    The test perturbs only the receipt producer while driving a real structural
    write through the production seam.  Object identity is not legal-state
    reality: a fresh but structurally equal tree is correctly a no-op.
    """
    op = _op("noisediff", "1", StructuralAction.REPLACE)

    monkeypatch.setattr(
        apply_seam_module,
        "_synthesize_receipt",
        lambda *_args, **_kwargs: None,
    )
    profile = _profile(
        emit_receipts=True,
        receipt_totality_mode="observe",
    )
    applied: AppliedOp[IRNode] = apply_op(
        _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert applied.applied
    assert applied.write_receipt is None
    obs = [
        f
        for f in applied.observations
        if f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
    ]
    assert len(obs) == 1
    assert obs[0].detail["arm"] == "missing_receipt"
    assert obs[0].detail["op_id"] == "noisediff"


def test_seam_content_identical_write_is_normalized_to_noop() -> None:
    """A structurally-identical replacement cannot masquerade as a landed write.

    The materializer deliberately returns a fresh-but-identical body and claims
    ``applied=True``. The typed IR metric owns landed reality, so the seam
    normalizes the result back to the exact input identity and emits neither a
    receipt nor a receipt-totality witness.
    """
    op = _op("noisediff", "1", StructuralAction.REPLACE)

    def _identity_landing_materializer(
        before: IRNode, _op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        # ``applied=True`` but ``new_state`` is a fresh-but-structurally-identical
        # body: the typed IR metric must own the resulting no-op classification.
        return MaterializeResult(
            new_state=IRNode(kind=before.kind, label=before.label, children=before.children),
            applied=True,
        )

    profile = ApplyProfile(
        jurisdiction="syn",
        materializer=_identity_landing_materializer,
        boundary_mode="off",
        emit_receipts=True,
        receipt_totality_mode="observe",
    )
    base = _body()
    applied: AppliedOp[IRNode] = apply_op(
        base, op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert not applied.applied
    assert applied.new_state is base
    assert applied.write_receipt is None
    assert not any(
        f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
        for f in applied.observations
    )


def test_seam_non_emitting_profile_is_zero_delta() -> None:
    """A ``emit_receipts=False`` profile lands a write with no receipt: no witness."""
    op = _op("a", "1", StructuralAction.REPLACE)
    profile = _profile(emit_receipts=False)
    applied: AppliedOp[IRNode] = apply_op(
        _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert applied.applied
    assert applied.write_receipt is None
    assert not [
        f
        for f in applied.observations
        if f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
    ]


def test_seam_missing_receipt_blocks_and_rolls_back_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production default rejects a landed write with no receipt."""
    before = _body()
    op = _op("missing-receipt-block", "1", StructuralAction.REPLACE)
    monkeypatch.setattr(
        apply_seam_module,
        "_synthesize_receipt",
        lambda *_args, **_kwargs: None,
    )

    applied: AppliedOp[IRNode] = apply_op(
        before,
        op,
        provenance=op.source,
        profile=_profile(emit_receipts=True),
        source_statute="act/2025",
    )

    assert applied.new_state is before
    assert applied.applied is False
    assert applied.write_receipt is None
    assert applied.coverage_delta.claims == ()
    required = [
        finding
        for finding in applied.findings
        if isinstance(finding, Finding)
        and finding.kind == RECEIPT_TOTALITY_REQUIRED_FINDING_CODE
    ]
    assert len(required) == 1
    assert required[0].blocking is True
    assert required[0].detail["arm"] == "missing_receipt"
    assert applied.invariant_account.receipt_totality_status == "violated"
    assert applied.invariant_account.invariant_rejection_codes == (
        "receipt_totality_violation",
    )
    assert applied.invariant_account.phase_local_admission_status == "not_evaluated"


def test_seam_skipped_op_is_silent() -> None:
    """An op that lands no write: no receipt expected, no witness (either arm)."""
    op = _op("missing", "99", StructuralAction.REPLACE)  # label not in body
    profile = _profile(
        emit_receipts=True,
        receipt_totality_mode="observe",
    )
    applied: AppliedOp[IRNode] = apply_op(
        _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert not applied.applied
    assert applied.write_receipt is None
    assert not [
        f
        for f in applied.observations
        if f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
    ]


# ── The witness NEVER leaks into the production findings lane ──────────────────

def test_observation_never_leaks_into_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The missing-receipt witness lives on ``observations``, never on ``findings``."""
    op = _op("noisediff", "1", StructuralAction.REPLACE)

    monkeypatch.setattr(
        apply_seam_module,
        "_synthesize_receipt",
        lambda *_args, **_kwargs: None,
    )
    profile = _profile(
        emit_receipts=True,
        receipt_totality_mode="observe",
    )
    applied: AppliedOp[IRNode] = apply_op(
        _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
    )
    assert applied.applied
    assert applied.write_receipt is None
    assert any(
        f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE for f in applied.observations
    )
    assert not any(
        getattr(f, "kind", None) == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
        for f in applied.findings
    )


# ── 0-delta: the contract perturbs nothing on the clean default seam path ──────


def test_contract_is_zero_delta_on_clean_seam_path() -> None:
    """With no perturbation, a normal receipt-emitting apply emits no receipt witness.

    The default seam path (a real materializer that lands a real diff under
    ``emit_receipts=True``) synthesizes exactly one receipt per landed write, so
    the contract is silent: the byte-identity guarantee the production profiles
    inherit.
    """
    profile = _profile(emit_receipts=True)
    for label in ("1", "2", "3"):
        op = _op(f"op{label}", label, StructuralAction.REPLACE)
        applied: AppliedOp[IRNode] = apply_op(
            _body(), op, provenance=op.source, profile=profile, source_statute="act/2025"
        )
        assert applied.applied
        assert applied.write_receipt is not None
        assert not [
            f
            for f in applied.observations
            if f.kind == RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
        ]
