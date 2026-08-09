from __future__ import annotations

from lawvm.finland.source_adjudication import classify_oracle_commensurability
from lawvm.replay_adjudication import OracleCommensurabilityStatus


def _classify(*, suspect: str = "", **overrides: str):
    fields = {
        "work_id": "2015/147",
        "language": "sv",
        "legal_as_of": "2024-12-19",
        "effect_event_id": "2024/1011",
        "source_account_head": "2024/1011",
        "included_amendment_root": "2015/147",
        "observed_manifestation_id": "finlex://sd-cons/2015/147/swe@20241219/main.xml",
        "keeper_version_tag": "20241219",
        "keeper_date_consolidated": "2024-12-19",
        "pairing_policy": "fi.expression_lane.fi_johtolause_sv_body.v1",
        "oracle_suspect": suspect,
    }
    fields.update(overrides)
    return classify_oracle_commensurability(**fields)


def test_exact_checkpoint_is_explicitly_commensurate() -> None:
    row = _classify()
    assert row.status is OracleCommensurabilityStatus.EXACT_COMMENSURATE
    assert row.language == "sv"
    assert row.to_dict()["keeper_version_tag"] == "20241219"


def test_newer_oracle_is_non_scored_with_source_witness() -> None:
    row = _classify(suspect="2025/1 eff 2025-03-01 > cutoff 2024-12-19")
    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_NEWER
    assert row.reason.startswith("2025/1 eff")


def test_missing_checkpoint_identity_cannot_become_exact() -> None:
    row = _classify(keeper_version_tag="")
    assert row.status is OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
