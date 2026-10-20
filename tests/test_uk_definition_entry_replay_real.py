"""Archive-backed witnesses for UK definition-entry replay ownership."""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline, replay_uk_ops

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE
_STATUTE_ID = "ukpga/1970/9"
_WITHDRAWAL_STATUTE_ID = "ukpga/1978/30"
_SECTION_REPLACE_EFFECT_ID = "key-9f98dfc54dcf9409e59cf5c1fff741be"
_FILING_DATE_EFFECT_ID = "key-c746a1ad127e31a1514fccca47fbf7e5"
_BEFORE_EXIT_DAY_EFFECT_ID = "key-b0e2c8db4156fc2ec22843c5e97938cd"
_REGISTERED_SOURCE_EFFECT_ID = "key-241796a3657c3e0cff9d674a0a38fa66"
_REGISTERED_2018_EFFECT_ID = "key-8f952bf941c926410ddefb094c7ed051"
_AS_IF_REPEAL_APPLICATION_EFFECT_IDS = frozenset(
    {
        "key-da0ea1f80cccce36b701949a5fdb26f2",
        "key-11644cc90a879e48c653abd23ded1124",
        "key-181b504a326beb9c16d24b37018a7da1",
    }
)
_INTERPRETATION_APPLICATION_EFFECT_IDS = frozenset(
    {
        "key-dab9c78891605caa9a01e8afa549b321",
        "key-c2be9a670307235e4bf3886d0ada9134",
    }
)
_PROCEDURAL_APPLICATION_EFFECT_ID = "key-a5d837f86bb37aff1ac2ba3a5acbe29e"
_INTERPRETATION_ACT_APPLICATION_EFFECT_IDS = frozenset(
    {
        "key-2c20fee6409fddf35ca431802cf534a0",
        "key-11dc8cd279f621d8bbf7b2fe89ed3f32",
        "key-f3a5136d5e4306356152689f5c23e0b7",
        "key-fc09b11b8c615e1a64ee5d8bc37ca021",
    }
)
_SECTION_93_REPEAL_IDS = frozenset(
    {
        "key-8cab944abf284aca4898a5ca1260c949",
        "key-e5d897113024aaac40ebed701792a933",
    }
)

def _node_kind(node: IRNode) -> str:
    return str(node.kind.value if isinstance(node.kind, IRNodeKind) else node.kind)

def _find_section_93_subsection_10(node: IRNode) -> IRNode | None:
    if _node_kind(node) == "section" and str(node.label or "") == "93":
        for child in node.children:
            if _node_kind(child) == "subsection" and str(child.label or "") == "10":
                return child
    for child in node.children:
        found = _find_section_93_subsection_10(child)
        if found is not None:
            return found
    return None

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_finance_2007_filing_date_replays_against_flat_definition_parent() -> None:
    """The 2007 filing-date patch survives the preceding complete-section replace."""

    from farchive import Farchive

    enacted_url = f"https://www.legislation.gov.uk/{_STATUTE_ID}/enacted/data.xml"
    with Farchive(_DB_PATH, readonly=True) as archive:
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            _STATUTE_ID,
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        effects = [
            effect
            for effect in load_effects_for_statute_from_archive(_STATUTE_ID, archive)
            if (effect.affected_provisions or "").startswith(("s. 93", "s.93"))
        ]
        lowering_records: list[dict[str, object]] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

        section_replace = next(
            op for op in ops if op.op_id == _SECTION_REPLACE_EFFECT_ID
        )
        assert section_replace.action is StructuralAction.REPLACE
        assert section_replace.payload is not None
        assert section_replace.payload.kind is IRNodeKind.SECTION
        assert any(
            child.kind is IRNodeKind.SUBSECTION and child.label == "10"
            for child in section_replace.payload.children
        )
        filing_date_op = next(op for op in ops if op.op_id == _FILING_DATE_EFFECT_ID)
        assert filing_date_op.text_patch is not None
        assert filing_date_op.text_patch.selector.match_text == (
            "TEXT_DEFINITION_ENTRY_filing date"
        )
        assert any(
            row.get("effect_id") == _SECTION_REPLACE_EFFECT_ID
            and row.get("rule_id")
            == "uk_effect_source_complete_section_payload_structural"
            and row.get("blocking") is False
            for row in lowering_records
        )

        adjudications = []
        prefix_ops = [op for op in ops if op.op_id not in _SECTION_93_REPEAL_IDS]
        materialized = replay_uk_ops(
            base,
            prefix_ops,
            allow_oracle_alignment=False,
            adjudications_out=adjudications,
        )

    filing_hits = [
        item
        for item in adjudications
        if getattr(item, "op_id", "") == _FILING_DATE_EFFECT_ID
        or item.detail.get("op_id") == _FILING_DATE_EFFECT_ID
    ]
    filing_kinds = {item.kind for item in filing_hits}
    assert "uk_replay_definition_entry_shape_gap" not in filing_kinds
    assert "uk_replay_definition_entry_flat_target_recovered" in filing_kinds
    assert "uk_replay_definition_entry_article_normalized" in filing_kinds
    assert "uk_replay_definition_entry_text_rewrite_applied" in filing_kinds

    subsection = _find_section_93_subsection_10(materialized.body)
    assert subsection is not None
    assert subsection.attrs.get("source_definition_list_class") == "Definition"
    paragraphs = [child.text or "" for child in subsection.children]
    assert paragraphs
    assert paragraphs[0].startswith(
        '“the filing date” in respect of a return for a year of assessment'
    )
    assert "31st January of Year 2" in paragraphs[0]

def test_real_withdrawal_2020_before_definition_insert_replays_against_flat_entry() -> None:
    """The archived ``exit day`` insertion owns its parenthetical entry anchor."""

    from farchive import Farchive

    enacted_url = f"https://www.legislation.gov.uk/{_WITHDRAWAL_STATUTE_ID}/enacted/data.xml"
    with Farchive(_DB_PATH, readonly=True) as archive:
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            _WITHDRAWAL_STATUTE_ID,
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        effects = load_effects_for_statute_from_archive(
            _WITHDRAWAL_STATUTE_ID,
            archive,
        )
        lowering_records: list[dict[str, object]] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )
        before_exit_day = next(
            op for op in ops if op.op_id == _BEFORE_EXIT_DAY_EFFECT_ID
        )
        assert before_exit_day.target.root == "supplements"
        assert before_exit_day.target.path[-1] == ("schedule_entry", "exit day")
        assert before_exit_day.text_patch is not None
        assert before_exit_day.text_patch.selector.match_text == (
            "TEXT_BEFORE_DEFINITION_exit day"
        )
        prefix_ops = ops[: ops.index(before_exit_day) + 1]
        adjudications = []
        materialized = replay_uk_ops(
            base,
            prefix_ops,
            allow_oracle_alignment=False,
            adjudications_out=adjudications,
        )

    op_findings = [
        item
        for item in adjudications
        if getattr(item, "op_id", "") == _BEFORE_EXIT_DAY_EFFECT_ID
        or item.detail.get("op_id") == _BEFORE_EXIT_DAY_EFFECT_ID
    ]
    finding_kinds = {item.kind for item in op_findings}
    assert "uk_replay_definition_entry_flat_target_recovered" in finding_kinds
    assert "uk_replay_before_definition_text_rewrite_applied" in finding_kinds
    assert "uk_replay_text_match_synthetic_selector_gap" not in finding_kinds
    assert "uk_replay_text_patch_preimage_drift_multi_prior_same_target" not in finding_kinds

    def contains_text(node: IRNode, needle: str) -> bool:
        if needle in (node.text or ""):
            return True
        return any(contains_text(child, needle) for child in node.children)

    assert contains_text(materialized.supplements[0], "EU withdrawal agreement")

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_definition_substitutions_target_named_schedule_entries() -> None:
    """Source-owned complete substitutions retain their exact definition term."""

    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive(
            _WITHDRAWAL_STATUTE_ID,
            archive,
        )
        lowering_records: list[dict[str, object]] = []
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

    for effect_id in (_REGISTERED_SOURCE_EFFECT_ID, _REGISTERED_2018_EFFECT_ID):
        operation = next(op for op in operations if op.op_id == effect_id)
        assert operation.target.root == "supplements"
        assert operation.target.path[-1] == ("schedule_entry", "Registered")
        assert operation.text_patch is not None
        assert operation.text_patch.selector.match_text == (
            "TEXT_DEFINITION_ENTRY_Registered"
        )
        assert any(
            row.get("effect_id") == effect_id
            and row.get("rule_id")
            in {
                "uk_effect_source_carried_definition_entry_substitution_text_patch",
                "uk_effect_source_definition_entry_internal_text_substitution",
            }
            and row.get("blocking") is False
            for row in lowering_records
        )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_typeless_as_if_repeal_clauses_stay_non_textual() -> None:
    """Counterfactual ``as if it were a repeal`` rows never acquire a repeal op."""

    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = [
            effect
            for effect in load_effects_for_statute_from_archive(
                _WITHDRAWAL_STATUTE_ID,
                archive,
            )
            if effect.effect_id in _AS_IF_REPEAL_APPLICATION_EFFECT_IDS
        ]
        assert {
            effect.effect_id for effect in effects
        } == _AS_IF_REPEAL_APPLICATION_EFFECT_IDS
        lowering_records: list[dict[str, object]] = []
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

    assert not operations
    for effect_id in _AS_IF_REPEAL_APPLICATION_EFFECT_IDS:
        rows = [
            row
            for row in lowering_records
            if row.get("effect_id") == effect_id
        ]
        assert any(
            row.get("rule_id")
            == "uk_effect_application_overlay_no_textual_action_observed"
            and row.get("reason_code") == "application_formula_no_textual_action"
            and row.get("source_formula_production")
            == "uk_application_formula:as_if_repeal"
            and row.get("blocking") is False
            for row in rows
        )
        assert not any(
            row.get("rule_id")
            == "uk_effect_source_action_inference_unresolved_rejected"
            for row in rows
        )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_rule_application_formulas_stay_non_textual() -> None:
    """Faculty Rules ``rule 2(2)`` application clauses do not mutate the Act."""

    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = [
            effect
            for effect in load_effects_for_statute_from_archive(
                _WITHDRAWAL_STATUTE_ID,
                archive,
            )
            if effect.effect_id in _INTERPRETATION_APPLICATION_EFFECT_IDS
        ]
        assert {
            effect.effect_id for effect in effects
        } == _INTERPRETATION_APPLICATION_EFFECT_IDS
        lowering_records: list[dict[str, object]] = []
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

    assert not operations
    for effect_id in _INTERPRETATION_APPLICATION_EFFECT_IDS:
        rows = [
            row
            for row in lowering_records
            if row.get("effect_id") == effect_id
        ]
        assert any(
            row.get("rule_id")
            == "uk_effect_application_overlay_no_textual_action_observed"
            and row.get("reason_code") == "application_formula_no_textual_action"
            and row.get("source_formula_production")
            == "uk_application_formula:interpretation_act_for_interpretation"
            and row.get("blocking") is False
            for row in rows
        )
        assert not any(
            row.get("rule_id")
            in {
                "uk_effect_lowering_no_supported_action_rejected",
                "uk_effect_source_action_inference_unresolved_rejected",
            }
            and row.get("blocking") is True
            for row in rows
        )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_procedural_exception_application_formula_stays_non_textual() -> None:
    """Section 122(11)'s procedure exception does not amend section 14 text."""

    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = [
            effect
            for effect in load_effects_for_statute_from_archive(
                _WITHDRAWAL_STATUTE_ID,
                archive,
            )
            if effect.effect_id == _PROCEDURAL_APPLICATION_EFFECT_ID
        ]
        assert len(effects) == 1
        lowering_records: list[dict[str, object]] = []
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

    assert not operations
    rows = [
        row
        for row in lowering_records
        if row.get("effect_id") == _PROCEDURAL_APPLICATION_EFFECT_ID
    ]
    assert any(
        row.get("rule_id")
        == "uk_effect_application_overlay_no_textual_action_observed"
        and row.get("reason_code") == "application_formula_no_textual_action"
        and row.get("source_formula_production")
        == "uk_application_formula:procedure_despite_interpretation_act"
        and row.get("blocking") is False
        for row in rows
    )
    assert not any(
        row.get("rule_id")
        == "uk_effect_source_action_inference_unresolved_rejected"
        and row.get("blocking") is True
        for row in rows
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_interpretation_act_application_to_section_stays_non_textual() -> None:
    """Service-of-documents clauses apply Interpretation Act s. 7 by reference."""

    from farchive import Farchive

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = [
            effect
            for effect in load_effects_for_statute_from_archive(
                _WITHDRAWAL_STATUTE_ID,
                archive,
            )
            if effect.effect_id in _INTERPRETATION_ACT_APPLICATION_EFFECT_IDS
        ]
        assert {
            effect.effect_id for effect in effects
        } == _INTERPRETATION_ACT_APPLICATION_EFFECT_IDS
        lowering_records: list[dict[str, object]] = []
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            _WITHDRAWAL_STATUTE_ID,
            archive=archive,
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
            lowering_rejections_out=lowering_records,
            preloaded_effects=effects,
        )

    assert not operations
    for effect_id in _INTERPRETATION_ACT_APPLICATION_EFFECT_IDS:
        rows = [
            row
            for row in lowering_records
            if row.get("effect_id") == effect_id
        ]
        assert any(
            row.get("rule_id")
            == "uk_effect_application_overlay_no_textual_action_observed"
            and row.get("reason_code") == "application_formula_no_textual_action"
            and row.get("source_formula_production")
            == "uk_application_formula:interpretation_act_application"
            and row.get("blocking") is False
            for row in rows
        )
        assert not any(
            row.get("rule_id")
            == "uk_effect_lowering_no_supported_action_rejected"
            and row.get("blocking") is True
            for row in rows
        )
