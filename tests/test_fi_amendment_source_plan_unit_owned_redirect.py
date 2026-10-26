"""Unit-owned selected-path redirect: poison, wire, unavailable terminals.

Production-path guard-liveness for the amendment-vertical unit-owned subject.
Does not claim programme-complete.
"""


import copy

import pytest

from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentCompilationValue,
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationCheckOutcome,
    FinlandAmendmentUnitIncumbentComparisonOutcome,
)
from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
    COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND,
    CanonicalStageUnavailableForAmendmentVerticalV0,
    OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
    SourceGroupBindingUnavailable,
)
from lawvm.finland.source_compilation_plan.ordinary_remainder import (
    FinlandAmendmentVerticalOrdinaryRemainderOutcome,
)
from lawvm.finland.source_formula_carriage import (
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.source_group_binding import FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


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


def _process(
    *,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    sinks: ProcessAmendmentSinks | None = None,
):
    bundle = _require_bundle(amendment_id, parent_id)
    ctx = _parent_context(parent_id)
    if sinks is None:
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


def _poison_normalize_and_compile(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Fail closed if normalize or compile_amendment_ops are invoked."""
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    counts = {"normalize": 0, "compile": 0}

    def _boom_normalize(*_a, **_k):
        counts["normalize"] += 1
        raise AssertionError(
            "ProcessFrontendNormalizationContext.run must stay poisoned "
            "on the unit-owned selected path"
        )

    def _boom_compile(*_a, **_k):
        counts["compile"] += 1
        raise AssertionError(
            "compile_amendment_ops must stay poisoned on the unit-owned "
            "selected path"
        )

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext,
        "run",
        _boom_normalize,
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _boom_compile)
    return counts


def _poison_predecessor_handoff_constructor(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, int]:
    """Fail closed if the displaced predecessor handoff constructor runs."""
    import lawvm.finland.process_pipeline as pipeline_mod

    counts = {"predecessor_handoff": 0}

    def _boom(**_kwargs):
        counts["predecessor_handoff"] += 1
        raise AssertionError(
            "predecessor _construct_checked_compiled_exact_section_replace "
            "must stay poisoned on the unit-owned selected path"
        )

    monkeypatch.setattr(
        pipeline_mod,
        "_construct_checked_compiled_exact_section_replace",
        _boom,
    )
    return counts


def test_unit_owned_poison_normalize_and_compile_on_primary_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counts = _poison_normalize_and_compile(monkeypatch)
    result, sinks = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert type(result) is FinlandProcessPhaseResult
    assert result.amendment_vertical_shadow_observations
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert shadow.ordinary_remainder_account is not None
    assert (
        shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
    )
    assert sinks.member_effect_populations_out
    assert FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0


def test_unit_owned_poison_normalize_and_compile_on_replication_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counts = _poison_normalize_and_compile(monkeypatch)
    result, _sinks = _process(
        amendment_id="2026/100",
        parent_id="2024/716",
        labels=("1",),
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert type(result) is FinlandProcessPhaseResult
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0


def test_unit_owned_checked_handoff_consumes_unit_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production handoff must be built from the unit product, not compile."""
    import lawvm.finland.amendment_source_unit.build_checked_handoff_from_unit as bridge

    counts = _poison_normalize_and_compile(monkeypatch)
    calls: list[
        tuple[
            FinlandAmendmentCompilationValue,
            FinlandAmendmentSourceUnitCompilationAccount,
        ]
    ] = []
    real_bridge = bridge.build_finland_checked_compiled_exact_section_replace_from_unit_value

    def _wrap(
        *,
        value: FinlandAmendmentCompilationValue,
        account: FinlandAmendmentSourceUnitCompilationAccount,
    ):
        calls.append((value, account))
        return real_bridge(value=value, account=account)

    # Local import inside the unit-owned path reads this module attribute.
    monkeypatch.setattr(
        bridge,
        "build_finland_checked_compiled_exact_section_replace_from_unit_value",
        _wrap,
    )

    result, sinks = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert calls, "unit-product handoff bridge must run on the production path"
    value, account = calls[0]
    assert account.value is value or (
        account.value is not None and account.value.value_root == value.value_root
    )
    assert sinks.member_effect_populations_out
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )


def test_unit_owned_incumbent_comparison_refused_without_incumbent_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Poisoned predecessor cannot mint AGREED by copying unit roots."""
    poison = _poison_normalize_and_compile(monkeypatch)
    predecessor = _poison_predecessor_handoff_constructor(monkeypatch)
    result, _sinks = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert poison["normalize"] == 0
    assert poison["compile"] == 0
    assert predecessor["predecessor_handoff"] == 0
    shadow = result.amendment_vertical_shadow_observations[0]
    comparison = shadow.incumbent_comparison_account
    assert comparison is not None
    assert (
        comparison.outcome is FinlandAmendmentUnitIncumbentComparisonOutcome.REFUSED
    )
    assert comparison.incumbent_compiled_account_root is None
    assert comparison.incumbent_population_root is None
    assert comparison.unit_compiled_account_root is not None
    assert comparison.unit_population_root is not None
    assert (
        comparison.incumbent_compiled_account_root
        != comparison.unit_compiled_account_root
    )


def test_unit_owned_compile_derived_signal_profile_absent_no_stage_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No-stage-sink success retains typed compile-signal profile absence."""
    counts = _poison_normalize_and_compile(monkeypatch)
    result, _sinks = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    kinds = {finding.kind for finding in result.findings()}
    assert COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND in kinds
    assert "EVID.FI_AMENDMENT_VERTICAL_CANONICAL_STAGE_UNAVAILABLE" not in kinds


def test_unit_owned_compile_derived_signal_profile_absent_with_stage_sinks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stage sinks armed: both stage-unavailable and compile-signal absence."""
    counts = _poison_normalize_and_compile(monkeypatch)
    binding_out: list = []
    dossier_out: list = []
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        source_group_binding_results_out=binding_out,
        ordinary_candidate_dossiers_out=dossier_out,
    )
    result, _ = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    kinds = {finding.kind for finding in result.findings()}
    assert COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND in kinds
    assert "EVID.FI_AMENDMENT_VERTICAL_CANONICAL_STAGE_UNAVAILABLE" in kinds
    assert type(binding_out[0]) is SourceGroupBindingUnavailable


def test_unit_owned_compile_derived_signal_absent_on_unit_withheld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-positive unit still accounts compile-signal profile absence."""
    import lawvm.finland.amendment_source_unit.compile_whole_section_replace as compile_mod
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        FinlandAmendmentUnitCompilationOutcome,
        compute_unit_account_root,
    )

    counts = _poison_normalize_and_compile(monkeypatch)
    real_compile = compile_mod.compile_finland_amendment_whole_section_replace

    def _withhold(request):
        _value, account = real_compile(request)
        detail = "unit_compile_withheld_for_unavailable_terminal_control"
        withheld = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
            checked_plan_membership_ref=account.checked_plan_membership_ref,
            selected_input_root=account.selected_input_root,
            label_scope=account.label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
                checked_plan_membership_ref=account.checked_plan_membership_ref,
                selected_input_root=account.selected_input_root,
                label_scope=account.label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, withheld

    monkeypatch.setattr(
        compile_mod,
        "compile_finland_amendment_whole_section_replace",
        _withhold,
    )
    result, _ = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    kinds = {finding.kind for finding in result.findings()}
    assert COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND in kinds
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_account is not None
    assert (
        shadow.unit_account.outcome
        is FinlandAmendmentUnitCompilationOutcome.WITHHELD
    )


def test_unit_owned_sink_armed_primary_unavailable_terminals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Armed binding/dossier sinks get typed unavailable terminals, not empty success."""
    counts = _poison_normalize_and_compile(monkeypatch)
    binding_out: list = []
    dossier_out: list = []
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        source_group_binding_results_out=binding_out,
        ordinary_candidate_dossiers_out=dossier_out,
    )
    assert FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID == "2026/87"
    result, _ = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert binding_out, "binding sink must receive unavailable terminal"
    assert type(binding_out[0]) is SourceGroupBindingUnavailable
    assert dossier_out, "dossier sink must receive unavailable terminal"
    assert (
        type(dossier_out[0])
        is OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0
    )
    kinds = {finding.kind for finding in result.findings()}
    assert "EVID.FI_AMENDMENT_VERTICAL_CANONICAL_STAGE_UNAVAILABLE" in kinds
    assert COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND in kinds
    # No empty StageResult success masquerading as observed empty stages.
    assert not any(
        type(item).__name__.startswith("StageResult") for item in binding_out
    )


def test_unit_owned_sink_armed_unavailable_on_unit_withheld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unavailable terminals fire on unit failure as well as success."""
    import lawvm.finland.amendment_source_unit.compile_whole_section_replace as compile_mod
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        FinlandAmendmentUnitCompilationOutcome,
        compute_unit_account_root,
    )

    counts = _poison_normalize_and_compile(monkeypatch)
    real_compile = compile_mod.compile_finland_amendment_whole_section_replace

    def _withhold(request):
        _value, account = real_compile(request)
        detail = "unit_compile_withheld_for_unavailable_terminal_control"
        withheld = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
            checked_plan_membership_ref=account.checked_plan_membership_ref,
            selected_input_root=account.selected_input_root,
            label_scope=account.label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
                checked_plan_membership_ref=account.checked_plan_membership_ref,
                selected_input_root=account.selected_input_root,
                label_scope=account.label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, withheld

    monkeypatch.setattr(
        compile_mod,
        "compile_finland_amendment_whole_section_replace",
        _withhold,
    )
    binding_out: list = []
    dossier_out: list = []
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        source_group_binding_results_out=binding_out,
        ordinary_candidate_dossiers_out=dossier_out,
    )
    result, _ = _process(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert type(binding_out[0]) is SourceGroupBindingUnavailable
    assert (
        type(dossier_out[0])
        is OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_account is not None
    assert (
        shadow.unit_account.outcome
        is FinlandAmendmentUnitCompilationOutcome.WITHHELD
    )
    # Named terminal species remains constructible for inventory.
    _ = CanonicalStageUnavailableForAmendmentVerticalV0.build(
        amendment_id="2026/87",
        reason_code="unit_owned_canonical_stage_unavailable",
        detail="control",
    )


def test_unit_owned_state_revision_stable_when_removed_path_poisoned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removed normalize/compile path must not mutate state.revision."""
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    revision_mutations = {"compile": 0, "normalize": 0}

    def _boom_normalize(self, *_a, **_k):
        revision_mutations["normalize"] += 1
        self.state.revision = self.state.revision + 1
        raise AssertionError(
            "normalize must not run or mutate revision on unit-owned path"
        )

    def _boom_compile(state, *_a, **_k):
        revision_mutations["compile"] += 1
        state.revision = state.revision + 1
        raise AssertionError(
            "compile_amendment_ops must not run or mutate revision on "
            "unit-owned path"
        )

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _boom_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _boom_compile)
    predecessor = _poison_predecessor_handoff_constructor(monkeypatch)

    for amendment_id, parent_id, labels in (
        ("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),
        ("2026/100", "2024/716", ("1",)),
    ):
        bundle = _require_bundle(amendment_id, parent_id)
        ctx = _parent_context(parent_id)
        state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
        before = state.revision
        sinks = ProcessAmendmentSinks(
            member_effect_populations_out=[],
            source_formula_occurrence_results_out=[],
            selected_compiler_source_compilation_accounts_out=[],
            amendment_vertical_shadow_observations_out=[],
        )
        result = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=amendment_id,
                state=state,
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
        assert type(result) is FinlandProcessPhaseResult
        assert revision_mutations["compile"] == 0
        assert revision_mutations["normalize"] == 0
        assert predecessor["predecessor_handoff"] == 0
        assert state.revision == before


def test_unit_owned_single_adapter_call_site_census() -> None:
    """Production adapt of member population is owned only by the unit helper."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "finland"
    owner = (
        root
        / "amendment_source_unit"
        / "member_population_product.py"
    )
    assert owner.is_file()
    call_sites: list[str] = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = None
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            if name == "adapt_finland_amendment_member_effect_population":
                call_sites.append(str(path.relative_to(root.parent.parent.parent)))
    assert call_sites == [
        "src/lawvm/finland/amendment_source_unit/member_population_product.py"
    ], call_sites


def test_unit_modules_forbid_replay_state_call_site_census() -> None:
    """H9 call-site census: unit modules must not look up ReplayState."""
    import ast
    from pathlib import Path

    unit_root = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "lawvm"
        / "finland"
        / "amendment_source_unit"
    )
    forbidden_names = {"ReplayState", "StatuteContext"}
    hits: list[str] = []
    for path in sorted(unit_root.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_names:
                hits.append(f"{path.name}:Name:{node.id}")
            if isinstance(node, ast.Attribute) and node.attr == "revision":
                # Foreign state.revision lookup would re-enter process state.
                hits.append(f"{path.name}:Attribute:revision")
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr in {
                    "from_xml",
                    "with_ir",
                }:
                    hits.append(f"{path.name}:Call:{func.attr}")
    assert hits == [], hits


def test_unit_owned_path_does_not_call_peer_construct_on_primary_and_replication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Peer _construct stays deleted from the unit-owned selected path."""
    poison = _poison_normalize_and_compile(monkeypatch)
    predecessor = _poison_predecessor_handoff_constructor(monkeypatch)
    for amendment_id, parent_id, labels in (
        ("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS),
        ("2026/100", "2024/716", ("1",)),
    ):
        result, _sinks = _process(
            amendment_id=amendment_id,
            parent_id=parent_id,
            labels=labels,
        )
        assert type(result) is FinlandProcessPhaseResult
        assert poison["normalize"] == 0
        assert poison["compile"] == 0
        assert predecessor["predecessor_handoff"] == 0
        shadow = result.amendment_vertical_shadow_observations[0]
        assert shadow.unit_check is not None
        assert (
            shadow.unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
        )
