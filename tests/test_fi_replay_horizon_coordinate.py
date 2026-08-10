from __future__ import annotations

import datetime as dt

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.replay_horizon import ReplayHorizonRequest, choose_replay_horizon


def _future_repeal_request(*, as_of: str) -> ReplayHorizonRequest:
    compiled_op: dict[str, object] = {
        "source_statute": "2005/886",
        "action": "repeal",
    }
    source = OperationSource(
        statute_id="2005/886",
        effective="2006-01-01",
    )
    legal_operation = LegalOperation(
        op_id="repeal-19",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "19"),)),
        source=source,
    )
    return ReplayHorizonRequest(
        mode="official_consolidation",
        as_of=as_of,
        cutoff_date=dt.date(2005, 11, 11),
        amendment_records=[
            {
                "included": True,
                "statute_id": "2005/886",
                "effective_date": dt.date(2006, 1, 1),
                "issue_date": dt.date(2005, 11, 11),
            }
        ],
        oracle_version_amendment_id="2005/886",
        compiled_ops=(compiled_op,),
        compiled_ops=(compiled_op,),
        legal_operations=(legal_operation,),
        oracle_reflected_section_original_versions=(),
        oracle_single_future_repeal_overlay_versions=(),
        oracle_absent_repeal_target_versions=("2005/886",),
        replay_print=lambda _message: None,
    )


def test_explicit_pit_coordinate_constrains_expiry_horizon() -> None:
    decision = choose_replay_horizon(_future_repeal_request(as_of="2005-11-11"))

    assert decision.oracle_materialize_as_of == "2006-01-01"
    assert decision.materialize_as_of == "2005-11-11"
    assert decision.expires_as_of == "2005-11-11"


def test_detached_official_horizon_is_preserved_without_explicit_coordinate() -> None:
    decision = choose_replay_horizon(_future_repeal_request(as_of=""))

    assert decision.materialize_as_of == "2006-01-01"
    assert decision.expires_as_of == "2006-01-01"
