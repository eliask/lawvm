"""§1.7 same-moment cross-act incompatible-payload ambiguity findings.

Two affecting acts that change the same target at the same effective date with
incompatible whole-target payloads are today resolved by ``affecting_act_id``
lexical order in ``_order_uk_effects_for_replay``'s sort key. That silent pick is
a §1.7 "legal conflict resolved by Python accident." These tests assert that the
ambiguity is now made VISIBLE as an additive finding without changing which op
wins by default.

Real corpus witness (verified against the farchive baseline): SI 2000/1043
reg. 11(3) is substituted at 2005-07-16 by BOTH uksi/2005/894 and wsi/2005/1806;
the order-based pick is uksi/2005/894 and was previously unrecorded.
"""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.ordering import (
    UKSameMomentConflictMode,
    _order_uk_effects_for_replay,
    filter_uk_effects_for_same_moment_conflicts,
)

_CONFLICT_RULE_ID = "uk_same_moment_cross_act_incompatible_payload_ambiguous"


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]

def _effect(
    *,
    effect_id: str,
    affecting_number: str,
    effect_type: str,
    effective_date: str,
    affected_provisions: str = "s. 5",
    affecting_class: str = "UnitedKingdomPublicGeneralAct",
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type=effect_type,
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="/id/ukpga/2000/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions=affected_provisions,
        affecting_uri=f"/id/ukpga/2010/{affecting_number}",
        affecting_class=affecting_class,
        affecting_year="2010",
        affecting_number=affecting_number,
        affecting_provisions="s. 1",
        affecting_title="Test Affecting Act",
        in_force_dates=[{"date": effective_date, "prospective": "false"}],
    )


def _conflict_findings(diagnostics: list[dict]) -> list[dict]:
    return [d for d in diagnostics if d.get("rule_id") == _CONFLICT_RULE_ID]


def test_same_moment_cross_act_incompatible_payload_emits_finding() -> None:
    # Two distinct acts both substitute the whole of s. 5 at the same date.
    left = _effect(
        effect_id="eA",
        affecting_number="5",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    right = _effect(
        effect_id="eB",
        affecting_number="9",
        effect_type="substituted",
        effective_date="2021-06-01",
    )

    diagnostics: list[dict] = []
    observations: list[dict] = []
    ordered = _order_uk_effects_for_replay(
        [left, right],
        diagnostics_out=diagnostics,
        lowering_observations_out=observations,
    )

    findings = _conflict_findings(diagnostics)
    assert len(findings) == 1
    record = findings[0]
    # Both affecting acts are recorded.
    assert set(record["conflicting_affecting_acts"]) == {"ukpga/2010/5", "ukpga/2010/9"}
    # The target and date are recorded.
    assert record["affected_target"] == "s. 5"
    assert record["effective_date"] == "2021-06-01"
    # The pick is flagged as order-based and unproven.
    assert record["resolution"] == "affecting_act_id_lexical_order_unproven"
    assert record["order_based_winner_affecting_act_id"] == "ukpga/2010/5"
    # The finding is mirrored to lowering observations too.
    assert any(o.get("rule_id") == _CONFLICT_RULE_ID for o in observations)

    # Default materialized order is UNCHANGED: still lexical winner first.
    assert [e.effect_id for e in ordered] == ["eA", "eB"]


def test_repeal_versus_amend_same_moment_is_incompatible() -> None:
    repeal = _effect(
        effect_id="eRep",
        affecting_number="3",
        effect_type="repealed",
        effective_date="2021-06-01",
    )
    substitute = _effect(
        effect_id="eSub",
        affecting_number="7",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [repeal, substitute],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert len(_conflict_findings(diagnostics)) == 1


def test_finding_is_blocking_for_strict_mode() -> None:
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="repealed",
                effective_date="2021-06-01",
            ),
            _effect(
                effect_id="eB",
                affecting_number="9",
                effect_type="repealed",
                effective_date="2021-06-01",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    record = _conflict_findings(diagnostics)[0]
    # Strict mode can reject: blocking with a blocking strict disposition (§14).
    assert record["blocking"] is True
    assert record["strict_disposition"] == "block"


def test_different_effective_date_does_not_conflict() -> None:
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="substituted",
                effective_date="2021-01-01",
            ),
            _effect(
                effect_id="eB",
                affecting_number="9",
                effect_type="substituted",
                effective_date="2021-06-01",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_different_target_does_not_conflict() -> None:
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="substituted",
                effective_date="2021-06-01",
                affected_provisions="s. 5",
            ),
            _effect(
                effect_id="eB",
                affecting_number="9",
                effect_type="substituted",
                effective_date="2021-06-01",
                affected_provisions="s. 6",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_same_affecting_act_does_not_conflict() -> None:
    # Same affecting act on the same target: not a cross-act conflict (the
    # existing source-provision-order lane owns intra-act ordering).
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="repealed",
                effective_date="2021-06-01",
            ),
            _effect(
                effect_id="eB",
                affecting_number="5",
                effect_type="substituted",
                effective_date="2021-06-01",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_word_level_changes_do_not_conflict() -> None:
    # Fragment-scoped changes from different acts can legitimately coexist.
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="words inserted",
                effective_date="2021-06-01",
            ),
            _effect(
                effect_id="eB",
                affecting_number="9",
                effect_type="words substituted",
                effective_date="2021-06-01",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_table_entry_level_changes_coexist_with_other_table_fragments() -> None:
    """An entry omission is a row fragment, not a whole-table deletion."""
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eEntry",
                affecting_number="5",
                effect_type="entry omitted",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
            _effect(
                effect_id="eWords",
                affecting_number="9",
                effect_type="words inserted",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_table_entry_substitution_is_also_a_fragment() -> None:
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eEntryOmit",
                affecting_number="5",
                effect_type="entry omitted",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
            _effect(
                effect_id="eEntrySub",
                affecting_number="9",
                effect_type="entry substituted",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_table_entry_fragment_still_conflicts_with_whole_target_replacement() -> None:
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eEntry",
                affecting_number="5",
                effect_type="entry repealed",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
            _effect(
                effect_id="eReplace",
                affecting_number="9",
                effect_type="substituted",
                effective_date="2021-06-01",
                affected_provisions="s. 98 Table",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert len(_conflict_findings(diagnostics)) == 1


@pytest.mark.skipif(
    not _UK_ARCHIVE.exists(),
    reason="UK farchive is not available",
)
def test_real_table_entry_and_word_fragments_do_not_create_whole_target_conflict() -> None:
    """1970/9 has two same-date source rows that both edit table fragments."""
    from farchive import Farchive
    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive

    db_path = _UK_ARCHIVE
    effect_ids = {
        "key-66f37bfd5c6c6ad579fb13b9a91f2587",  # 2008/9 entry omitted
        "key-370caa85d2b9624c93084fda103b1011",  # 2010/8 words inserted
    }
    with Farchive(db_path, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
    selected = [effect for effect in effects if effect.effect_id in effect_ids]
    assert {effect.effect_id for effect in selected} == effect_ids
    assert {effect.affected_provisions for effect in selected} == {"s. 98 Table"}
    assert {effect.effective_date for effect in selected} == {"2010-04-01"}

    diagnostics: list[dict] = []
    result = filter_uk_effects_for_same_moment_conflicts(
        selected,
        mode=UKSameMomentConflictMode.WITHHOLD_UNRESOLVED,
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert result.rejected_items == ()
    assert _conflict_findings(diagnostics) == []


def test_commencement_entry_against_substitution_does_not_conflict() -> None:
    # A non-structural "coming into force" entry on the same target changes no
    # text, so it does not compete with a substitution.
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eSub",
                affecting_number="5",
                effect_type="substituted",
                effective_date="2021-06-01",
            ),
            _effect(
                effect_id="eCif",
                affecting_number="9",
                effect_type="coming into force",
                effective_date="2021-06-01",
            ),
        ],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_undated_effects_do_not_manufacture_conflict() -> None:
    # Two undated effects on the same target are not a same-EFFECTIVE-DATE
    # collision; their shared 9999-99-99 sentinel must not create a finding.
    a = _effect(
        effect_id="eA",
        affecting_number="5",
        effect_type="repealed",
        effective_date="",
    )
    a.in_force_dates = []
    b = _effect(
        effect_id="eB",
        affecting_number="9",
        effect_type="substituted",
        effective_date="",
    )
    b.in_force_dates = []
    diagnostics: list[dict] = []
    _order_uk_effects_for_replay(
        [a, b],
        diagnostics_out=diagnostics,
        lowering_observations_out=[],
    )
    assert _conflict_findings(diagnostics) == []


def test_no_diagnostics_sink_means_no_finding_overhead() -> None:
    # When neither sink is provided, ordering returns early without computing
    # conflict findings (the additive lane is opt-in via the out-params).
    ordered = _order_uk_effects_for_replay(
        [
            _effect(
                effect_id="eA",
                affecting_number="5",
                effect_type="substituted",
                effective_date="2021-06-01",
            ),
            _effect(
                effect_id="eB",
                affecting_number="9",
                effect_type="substituted",
                effective_date="2021-06-01",
            ),
        ],
    )
    assert [e.effect_id for e in ordered] == ["eA", "eB"]


def test_production_admission_withholds_unresolved_effects_losslessly() -> None:
    """The production gate must not let lexical act IDs authorize a collision."""
    left = _effect(
        effect_id="eA",
        affecting_number="5",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    right = _effect(
        effect_id="eB",
        affecting_number="9",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    diagnostics: list[dict] = []
    observations: list[dict] = []
    result = filter_uk_effects_for_same_moment_conflicts(
        [left, right],
        mode=UKSameMomentConflictMode.WITHHOLD_UNRESOLVED,
        diagnostics_out=diagnostics,
        lowering_observations_out=observations,
    )

    assert result.accepted_items == ()
    assert {item.item.effect_id for item in result.rejected_items} == {"eA", "eB"}
    assert all(item.blocking for item in result.rejected_items)
    assert all(
        item.reason_code == "uk_effect_same_moment_cross_act_precedence_required"
        for item in result.rejected_items
    )
    # The aggregate sensor and one source-effect owner per rejected row are both
    # present; neither lane relies on an implicit list-order winner.
    assert any(
        row.get("rule_id") == "uk_same_moment_cross_act_incompatible_payload_withheld"
        and row.get("resolution") == "withheld_pending_precedence_claim"
        and row.get("order_based_winner_affecting_act_id", "") == ""
        for row in diagnostics
    )
    effect_rows = [
        row
        for row in diagnostics
        if row.get("rule_id")
        == "uk_effect_same_moment_cross_act_precedence_required"
    ]
    assert {row.get("effect_id") for row in effect_rows} == {"eA", "eB"}
    assert len(observations) == len(diagnostics)


def test_observe_lexical_mode_is_explicitly_non_authoritative() -> None:
    left = _effect(
        effect_id="eA",
        affecting_number="5",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    right = _effect(
        effect_id="eB",
        affecting_number="9",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    result = filter_uk_effects_for_same_moment_conflicts(
        [left, right], mode=UKSameMomentConflictMode.OBSERVE_LEXICAL
    )
    assert [effect.effect_id for effect in result.accepted_items] == ["eA", "eB"]
    assert result.rejected_items == ()


def test_compile_pipeline_withholds_before_source_lowering(monkeypatch) -> None:
    """Guard liveness: the real compile path must admit no conflicting effect."""
    import lawvm.uk_legislation.uk_amendment_replay as replay_module

    left = _effect(
        effect_id="eA",
        affecting_number="5",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    right = _effect(
        effect_id="eB",
        affecting_number="9",
        effect_type="substituted",
        effective_date="2021-06-01",
    )
    # Keep this production-path test source-independent: the admission gate
    # must fire before any affecting XML is selected or lowered.
    monkeypatch.setattr(
        replay_module,
        "resolve_uk_effective_date_overrides_for_replay",
        lambda *args, **kwargs: {},
    )
    monkeypatch.setattr(
        replay_module,
        "resolve_uk_prospective_affecting_provision_dates",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        replay_module,
        "resolve_uk_affecting_source_extent_witnesses",
        lambda *args, **kwargs: None,
    )
    diagnostics: list[dict] = []
    lowering: list[dict] = []
    ops = replay_module.UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/2000/1",
        archive=object(),
        preloaded_effects=[left, right],
        effect_diagnostics_out=diagnostics,
        lowering_rejections_out=lowering,
    )
    assert ops == []
    assert {
        row.get("effect_id")
        for row in diagnostics
        if row.get("rule_id")
        == "uk_effect_same_moment_cross_act_precedence_required"
    } == {"eA", "eB"}
    assert any(
        row.get("rule_id") == "uk_same_moment_cross_act_incompatible_payload_withheld"
        for row in diagnostics
    )
