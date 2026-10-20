"""Cross-frontend RENUMBER :class:`WriteReceipt` certificate census (ledger #29).

Binds each production-shaped RENUMBER receipt lane (EE/EU/NO/SE/UK/US) into the
same certificate-bundle predicates the FI dossier uses:

* action ``renumber``, non-empty ``migration_rule_ids``, ``divergence_explained``;
* :func:`lawvm.finland.apply_replay_authorization._receipt_boundary_authorized`;
* :func:`lawvm.finland.apply_replay_authorization.assess_apply_outcome_consistency`
  with empty findings is ``CONSISTENT``;
* :func:`lawvm.finland.replay_products.aggregate_structural_stage` has
  ``coverage.violation == 0`` and no blocking residuals.

Receipts are minted through each frontend's production emitter helper (mirroring
``tests/test_ee_write_receipt.py``, ``tests/test_eu_apply_conserved.py``,
``tests/test_no_renumber_migration.py``, ``tests/test_uk_write_receipts.py``,
``tests/test_us_write_receipts.py``, and the SE renumber receipt regression in
``tests/test_sweden_fetch.py``) on synthetic before/after trees shaped like the
focused lane tests — not a second receipt constructor.

Out of census scope: NZ (no RENUMBER action family in chain replay); FI (separate
authority-stage corpus); JP/US structured ``renumber_migration_rule_ids`` profile
sites (documented below).
"""
from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_write_receipts import (
    EE_SECTION_RENUMBER_RELABEL_RULE_ID,
    emit_ee_op_receipt,
)
from lawvm.eu.pipeline import _eu_emit_one_op_receipt
from lawvm.finland.apply_replay_authorization import (
    _receipt_boundary_authorized,
    assess_apply_outcome_consistency,
)
from lawvm.finland.replay_products import aggregate_structural_stage
from lawvm.norway.grafter import _no_emit_one_op_receipt
from lawvm.sweden.grafter import _se_emit_one_op_receipt
from lawvm.uk_legislation.uk_write_receipts import (
    UK_SECTION_RENUMBER_RELABEL_RULE_ID,
    emit_uk_op_receipt,
)
from lawvm.us_federal.us_write_receipts import (
    US_SECTION_REDESIGNATE_RELABEL_RULE_ID,
    emit_us_op_receipt,
)

_SECTION_FROM = "2"
_SECTION_TO = "3"
_RENUMBER_TEXT = "Renumber census witness text."


def _section_body(label: str, text: str = _RENUMBER_TEXT) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _body_with_sections(*labels: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(_section_body(label) for label in labels),
    )


def _renumber_op(op_id: str, frm: str, to: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", frm),)),
        destination=LegalAddress(path=(("section", to),)),
        source=OperationSource(statute_id="census/amend/2026"),
    )


def _mint_via_body_emitter(
    emit: Callable[[IRNode, IRNode, LegalOperation], WriteReceipt | None],
    *,
    op_id: str,
    helper_prefix: str,
) -> WriteReceipt:
    before = _body_with_sections(_SECTION_FROM, "5")
    after = _body_with_sections(_SECTION_TO, "5")
    op = _renumber_op(op_id, _SECTION_FROM, _SECTION_TO)
    receipt = emit(before, after, op)
    assert receipt is not None, (
        f"{helper_prefix} returned None for a synthetic RENUMBER with a non-empty "
        "before/after diff — the production emitter must surface a receipt."
    )
    return receipt


def _mint_ee_renumber_receipt() -> WriteReceipt:
    return _mint_via_body_emitter(emit_ee_op_receipt, op_id="ee-census-renumber", helper_prefix="emit_ee_op_receipt")


def _mint_eu_renumber_receipt() -> WriteReceipt:
    return _mint_via_body_emitter(_eu_emit_one_op_receipt, op_id="eu-census-renumber", helper_prefix="_eu_emit_one_op_receipt")


def _mint_no_renumber_receipt() -> WriteReceipt:
    return _mint_via_body_emitter(_no_emit_one_op_receipt, op_id="no-census-renumber", helper_prefix="_no_emit_one_op_receipt")


def _mint_se_renumber_receipt() -> WriteReceipt:
    # SE RENUMBER uses §2 → §4 in the production regression to avoid collisions.
    before = _body_with_sections("2", "5")
    after = _body_with_sections("4", "5")
    op = _renumber_op("se-census-renumber", "2", "4")
    receipt = _se_emit_one_op_receipt(before, after, op)
    assert receipt is not None, "_se_emit_one_op_receipt returned None for synthetic RENUMBER"
    return receipt


def _mint_uk_renumber_receipt() -> WriteReceipt:
    op = _renumber_op("uk-census-renumber", "5", "5A")
    before = IRStatute(
        statute_id="ukpga/2000/1",
        title="Census Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(_section_body("5"),)),
    )
    after = IRStatute(
        statute_id="ukpga/2000/1",
        title="Census Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(_section_body("5A"),)),
    )
    receipt = emit_uk_op_receipt(before, after, op)
    assert receipt is not None, "emit_uk_op_receipt returned None for synthetic RENUMBER"
    return receipt


def _mint_us_renumber_receipt() -> WriteReceipt:
    op = LegalOperation(
        op_id="us-census-redesignate",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("title", "11"), ("section", "109"))),
        destination=LegalAddress(path=(("title", "11"), ("section", "110"))),
    )
    receipt = emit_us_op_receipt(op, before_text="payload", after_text="payload")
    return receipt


@dataclass(frozen=True, slots=True)
class RenumberWriteReceiptCensusLane:
    lane_id: str
    migration_rule_id: str
    mint: Callable[[], WriteReceipt]


RENUMBER_WRITE_RECEIPT_CENSUS: tuple[RenumberWriteReceiptCensusLane, ...] = (
    RenumberWriteReceiptCensusLane("ee", EE_SECTION_RENUMBER_RELABEL_RULE_ID, _mint_ee_renumber_receipt),
    RenumberWriteReceiptCensusLane("eu", "eu_renumber_relabel", _mint_eu_renumber_receipt),
    RenumberWriteReceiptCensusLane("no", "no_section_renumber_relabel", _mint_no_renumber_receipt),
    RenumberWriteReceiptCensusLane("se", "se_renumber_relabel", _mint_se_renumber_receipt),
    RenumberWriteReceiptCensusLane("uk", UK_SECTION_RENUMBER_RELABEL_RULE_ID, _mint_uk_renumber_receipt),
    RenumberWriteReceiptCensusLane("us", US_SECTION_REDESIGNATE_RELABEL_RULE_ID, _mint_us_renumber_receipt),
)

_CENSUS_MIGRATION_RULE_IDS = frozenset(lane.migration_rule_id for lane in RENUMBER_WRITE_RECEIPT_CENSUS)

# ``renumber_migration_rule_ids=`` on ApplyProfile — lanes outside ledger #29 census.
_PROFILE_RENUMBER_RULES_OUT_OF_CENSUS = frozenset(
    {
        "japan.renumber.migration.v1",
        "us_structured_state_relabel_migration",
    }
)


def _assert_renumber_receipt_dossier_ready(receipt: WriteReceipt, *, expected_rule_id: str) -> None:
    assert receipt.action == "renumber"
    assert receipt.migration_rule_ids, "RENUMBER receipt must name at least one migration rule"
    assert expected_rule_id in receipt.migration_rule_ids
    assert receipt.divergence_explained is True
    assert _receipt_boundary_authorized(receipt)

    consistency = assess_apply_outcome_consistency(write_receipts=(receipt,), findings=())
    assert consistency.consistent is True, consistency.to_row()

    materialized_ir = IRNode(kind=IRNodeKind.BODY, children=())
    stage = aggregate_structural_stage(materialized_ir=materialized_ir, write_receipts=(receipt,))
    assert stage.coverage.violation == 0
    assert stage.residuals == ()
    assert not stage.has_blocking_residual
    assert stage.coverage.is_clean


@pytest.mark.parametrize(
    "lane",
    RENUMBER_WRITE_RECEIPT_CENSUS,
    ids=[lane.lane_id for lane in RENUMBER_WRITE_RECEIPT_CENSUS],
)
def test_renumber_write_receipt_lane_is_dossier_ready(lane: RenumberWriteReceiptCensusLane) -> None:
    receipt = lane.mint()
    _assert_renumber_receipt_dossier_ready(receipt, expected_rule_id=lane.migration_rule_id)


_RENUMBER_PROFILE_ASSIGNMENT_RE = re.compile(
    r"renumber_migration_rule_ids\s*=\s*\(([^)]*)\)",
    re.MULTILINE,
)


def _literal_strings_from_tuple_source(source: str) -> tuple[str, ...]:
    try:
        node = ast.parse(f"x = ({source})", mode="exec")
    except SyntaxError:
        return ()
    assign = node.body[0]
    if not isinstance(assign, ast.Assign):
        return ()
    value = assign.value
    if not isinstance(value, ast.Tuple):
        return ()
    out: list[str] = []
    for elt in value.elts:
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
            out.append(elt.value)
    return tuple(out)


def test_production_renumber_migration_rule_ids_sites_are_census_listed_or_scoped() -> None:
    """Every ``renumber_migration_rule_ids=`` literal is in the census or scoped out."""
    repo_root = Path(__file__).resolve().parents[1]
    src_root = repo_root / "src" / "lawvm"
    unknown: list[str] = []
    for path in sorted(src_root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in _RENUMBER_PROFILE_ASSIGNMENT_RE.finditer(text):
            for rule_id in _literal_strings_from_tuple_source(match.group(1)):
                if rule_id in _CENSUS_MIGRATION_RULE_IDS:
                    continue
                if rule_id in _PROFILE_RENUMBER_RULES_OUT_OF_CENSUS:
                    continue
                unknown.append(f"{path.relative_to(repo_root)}: {rule_id}")
    assert unknown == [], (
        "renumber_migration_rule_ids site not covered by RENUMBER_WRITE_RECEIPT_CENSUS "
        f"or _PROFILE_RENUMBER_RULES_OUT_OF_CENSUS: {unknown}"
    )
