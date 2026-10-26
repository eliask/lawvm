"""Unit-owned selected-path redirect: poison, wire, unavailable terminals.

Production-path guard-liveness for the amendment-vertical unit-owned subject.
Does not claim programme-complete.
"""


import ast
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


_FOREIGN_STATE_OWNERS = frozenset({"ReplayState", "StatuteContext"})
_FOREIGN_STATE_REENTRY_ATTRS = frozenset({"revision"})
_FOREIGN_STATE_REENTRY_CALLS = frozenset({"from_xml", "with_ir"})
_STATUTE_MODULE_NAME = "lawvm.finland.statute"
_STATUTE_PACKAGE_NAME = "lawvm.finland"
_AMENDMENT_SOURCE_UNIT_PACKAGE = "lawvm.finland.amendment_source_unit"


def _resolve_import_from_absolute_module(
    node: ast.ImportFrom, *, package: str | None
) -> str | None:
    """Resolve absolute / relative ImportFrom to an absolute module path.

    Relative forms use ``ImportFrom.level`` against ``package`` the same way
    importlib resolves ``from ..statute import …`` inside the unit package.
    Unresolvable relative imports return ``None`` (caller may fail closed).
    """
    if node.level == 0:
        return node.module
    if package is None:
        return None
    bits = package.rsplit(".", node.level - 1)
    if not bits[0]:
        return None
    base = bits[0]
    if node.module:
        return f"{base}.{node.module}"
    return base


def _import_from_looks_like_statute_owner_escape(
    node: ast.ImportFrom, *, alias_name: str
) -> bool:
    """Fail-closed relative ImportFrom shapes when absolute resolution fails."""
    if node.level <= 0:
        return False
    module = node.module or ""
    if alias_name in _FOREIGN_STATE_OWNERS:
        return module == "statute" or module.endswith(".statute")
    if alias_name == "statute":
        # ``from .. import statute`` / ``from ...finland import statute``.
        return module == "" or module == "finland" or module.endswith(".finland")
    return False


def _foreign_state_call_site_hits(
    source: str, *, source_name: str, package: str | None = None
) -> list[str]:
    """Hits for foreign ReplayState / StatuteContext reaches in one module.

    Recognizes bare names, absolute and relative ``ImportFrom`` aliases
    (``from ..statute import ReplayState as ForeignReplay``), and ordinary
    qualified constructors such as
    ``import lawvm.finland.statute as m; m.ReplayState``. Also refuses
    binding the statute module object and state re-entry attrs / factory
    calls. This is a finite AST census of normal import/call shapes, not a
    Python capability theorem.
    """
    tree = ast.parse(source, filename=source_name)
    hits: list[str] = []
    forbidden_bindings: set[str] = set(_FOREIGN_STATE_OWNERS)
    statute_module_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == _STATUTE_MODULE_NAME:
                    bound = alias.asname or alias.name.rsplit(".", 1)[-1]
                    statute_module_aliases.add(bound)
                    hits.append(f"{source_name}:Import:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_import_from_absolute_module(
                node, package=package
            )
            for alias in node.names:
                if alias.name == "*":
                    star_module = resolved or (node.module or "")
                    relative_statute_star = (
                        resolved is None
                        and node.level > 0
                        and (
                            (node.module or "") == "statute"
                            or (node.module or "").endswith(".statute")
                        )
                    )
                    if (
                        star_module
                        in {_STATUTE_MODULE_NAME, _STATUTE_PACKAGE_NAME}
                        or relative_statute_star
                    ):
                        hits.append(
                            f"{source_name}:StarImport:"
                            f"{star_module or node.module or '.'}"
                        )
                    continue
                owner_hit = False
                if (
                    resolved == _STATUTE_MODULE_NAME
                    and alias.name in _FOREIGN_STATE_OWNERS
                ):
                    owner_hit = True
                elif resolved is None and _import_from_looks_like_statute_owner_escape(
                    node, alias_name=alias.name
                ):
                    owner_hit = alias.name in _FOREIGN_STATE_OWNERS
                if owner_hit:
                    forbidden_bindings.add(alias.asname or alias.name)
                    hits.append(f"{source_name}:ImportFrom:{alias.name}")
                statute_bind = False
                if resolved == _STATUTE_PACKAGE_NAME and alias.name == "statute":
                    statute_bind = True
                elif (
                    resolved is None
                    and alias.name == "statute"
                    and _import_from_looks_like_statute_owner_escape(
                        node, alias_name="statute"
                    )
                ):
                    statute_bind = True
                if statute_bind:
                    statute_module_aliases.add(alias.asname or alias.name)
                    hits.append(f"{source_name}:ImportFrom:statute")

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id in forbidden_bindings
        ):
            hits.append(f"{source_name}:Name:{node.id}")
        if isinstance(node, ast.Attribute):
            if node.attr in _FOREIGN_STATE_OWNERS:
                hits.append(f"{source_name}:Attribute:{node.attr}")
            if node.attr in _FOREIGN_STATE_REENTRY_ATTRS:
                hits.append(f"{source_name}:Attribute:{node.attr}")
            if (
                isinstance(node.value, ast.Name)
                and node.value.id in statute_module_aliases
                and node.attr in _FOREIGN_STATE_OWNERS
            ):
                # Attribute:{owner} already recorded; keep explicit module edge.
                hits.append(
                    f"{source_name}:ModuleAttr:{node.value.id}.{node.attr}"
                )
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in (
                _FOREIGN_STATE_REENTRY_CALLS
            ):
                hits.append(f"{source_name}:Call:{func.attr}")
            if isinstance(func, ast.Name) and func.id in forbidden_bindings:
                hits.append(f"{source_name}:Call:{func.id}")
    return hits


def _amendment_source_unit_root():
    from pathlib import Path

    return (
        Path(__file__).resolve().parents[1]
        / "src"
        / "lawvm"
        / "finland"
        / "amendment_source_unit"
    )


def _unit_modules_foreign_state_census_hits() -> list[str]:
    """Unit-package census only; does not scan process_pipeline selected branch."""
    hits: list[str] = []
    for path in sorted(_amendment_source_unit_root().glob("*.py")):
        hits.extend(
            _foreign_state_call_site_hits(
                path.read_text(encoding="utf-8"),
                source_name=path.name,
                package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
            )
        )
    return hits


def test_unit_modules_forbid_replay_state_call_site_census() -> None:
    """Unit modules must not construct or re-enter foreign ReplayState.

    Scope: ``amendment_source_unit/*.py`` only. Design full census also
    requires categorized ``process_pipeline`` selected-branch
    StatuteContext/ReplayState reads; this scanner does not cover that
    process-branch inventory and does not claim to.
    """
    assert _unit_modules_foreign_state_census_hits() == []


def test_foreign_state_census_passing_control_allows_unrelated_helpers() -> None:
    """Honest free control: ordinary helpers name no foreign state owner."""
    clean = (
        "def compile_product(*, checked_population):\n"
        "    return adapt_population(checked_population=checked_population)\n"
    )
    assert (
        _foreign_state_call_site_hits(clean, source_name="clean_control.py")
        == []
    )


def test_foreign_state_census_rejects_bare_aliased_and_qualified_constructors() -> (
    None
):
    """Violating inputs: bare, ImportFrom-aliased, and module-qualified forms."""
    bare = (
        "from lawvm.finland.statute import ReplayState\n"
        "def bad(ir):\n"
        "    return ReplayState(ir=ir)\n"
    )
    bare_hits = _foreign_state_call_site_hits(bare, source_name="bare.py")
    assert any(h.endswith(":ImportFrom:ReplayState") for h in bare_hits)
    assert any(h.endswith(":Call:ReplayState") for h in bare_hits)

    aliased = (
        "from lawvm.finland.statute import ReplayState as ForeignReplay\n"
        "def bad(ir):\n"
        "    return ForeignReplay(ir=ir)\n"
    )
    aliased_hits = _foreign_state_call_site_hits(
        aliased, source_name="aliased.py"
    )
    assert any(h.endswith(":ImportFrom:ReplayState") for h in aliased_hits)
    assert any(h.endswith(":Call:ForeignReplay") for h in aliased_hits)

    qualified = (
        "import lawvm.finland.statute as foreign_statute\n"
        "def bad(ir):\n"
        "    foreign_state = foreign_statute.ReplayState(ir=ir)\n"
        "    return len(foreign_state.index)\n"
    )
    qualified_hits = _foreign_state_call_site_hits(
        qualified, source_name="qualified.py"
    )
    assert any(
        h.endswith(":Import:lawvm.finland.statute") for h in qualified_hits
    )
    assert any(h.endswith(":Attribute:ReplayState") for h in qualified_hits)
    assert any(
        h.endswith(":ModuleAttr:foreign_statute.ReplayState")
        for h in qualified_hits
    )

    statute_ctx = (
        "from lawvm.finland import statute as foreign_statute\n"
        "def bad(xml):\n"
        "    return foreign_statute.StatuteContext.from_xml(xml)\n"
    )
    ctx_hits = _foreign_state_call_site_hits(
        statute_ctx, source_name="statute_ctx.py"
    )
    assert any(h.endswith(":ImportFrom:statute") for h in ctx_hits)
    assert any(h.endswith(":Attribute:StatuteContext") for h in ctx_hits)
    assert any(h.endswith(":Call:from_xml") for h in ctx_hits)

    relative_replay = (
        "from ..statute import ReplayState as ForeignReplay\n"
        "def bad(ir):\n"
        "    foreign_state = ForeignReplay(ir=ir)\n"
        "    return len(foreign_state.index)\n"
    )
    relative_replay_hits = _foreign_state_call_site_hits(
        relative_replay,
        source_name="relative_replay.py",
        package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
    )
    assert any(
        h.endswith(":ImportFrom:ReplayState") for h in relative_replay_hits
    )
    assert any(
        h.endswith(":Call:ForeignReplay") for h in relative_replay_hits
    )

    relative_ctx = (
        "from ..statute import StatuteContext as ForeignCtx\n"
        "def bad(xml):\n"
        "    return ForeignCtx.from_xml(xml)\n"
    )
    relative_ctx_hits = _foreign_state_call_site_hits(
        relative_ctx,
        source_name="relative_ctx.py",
        package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
    )
    assert any(
        h.endswith(":ImportFrom:StatuteContext") for h in relative_ctx_hits
    )
    assert any(h.endswith(":Name:ForeignCtx") for h in relative_ctx_hits)
    assert any(h.endswith(":Call:from_xml") for h in relative_ctx_hits)

    relative_statute_mod = (
        "from .. import statute as foreign_statute\n"
        "def bad(ir):\n"
        "    return foreign_statute.ReplayState(ir=ir)\n"
    )
    relative_mod_hits = _foreign_state_call_site_hits(
        relative_statute_mod,
        source_name="relative_mod.py",
        package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
    )
    assert any(h.endswith(":ImportFrom:statute") for h in relative_mod_hits)
    assert any(h.endswith(":Attribute:ReplayState") for h in relative_mod_hits)
    assert any(
        h.endswith(":ModuleAttr:foreign_statute.ReplayState")
        for h in relative_mod_hits
    )


def test_foreign_state_census_relative_alias_fail_closed_without_package() -> (
    None
):
    """Unresolved relative ImportFrom of forbidden owners still rejects."""
    relative = (
        "from ..statute import ReplayState as ForeignReplay\n"
        "def bad(ir):\n"
        "    return ForeignReplay(ir=ir)\n"
    )
    hits = _foreign_state_call_site_hits(
        relative, source_name="relative_no_pkg.py"
    )
    assert any(h.endswith(":ImportFrom:ReplayState") for h in hits)
    assert any(h.endswith(":Call:ForeignReplay") for h in hits)

    ctx = (
        "from ..statute import StatuteContext as ForeignCtx\n"
        "def bad(xml):\n"
        "    return ForeignCtx.from_xml(xml)\n"
    )
    ctx_hits = _foreign_state_call_site_hits(ctx, source_name="ctx_no_pkg.py")
    assert any(h.endswith(":ImportFrom:StatuteContext") for h in ctx_hits)
    assert any(h.endswith(":Name:ForeignCtx") for h in ctx_hits)
    assert any(h.endswith(":Call:from_xml") for h in ctx_hits)


def _assert_unit_adapter_foreign_state_mutation_fails_census(
    monkeypatch: pytest.MonkeyPatch,
    *,
    injection: str,
    expected_hit_suffix: str,
) -> None:
    """Shared selected-path hostile: mutate live adapter bytes under real census."""
    from pathlib import Path

    import lawvm.finland.amendment_source_unit.member_population_product as product

    path = Path(product.__file__)
    original = path.read_text(encoding="utf-8")
    needle = "    compiled = adapt_finland_amendment_member_effect_population("
    assert original.count(needle) == 1
    assert (
        _foreign_state_call_site_hits(
            original,
            source_name=path.name,
            package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
        )
        == []
    )

    mutated = original.replace(needle, injection + needle, 1)
    mutated_hits = _foreign_state_call_site_hits(
        mutated,
        source_name=path.name,
        package=_AMENDMENT_SOURCE_UNIT_PACKAGE,
    )
    assert any(
        h.endswith(expected_hit_suffix) for h in mutated_hits
    ), mutated_hits

    real_read_text = Path.read_text

    def _read_text(
        self: Path,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> str:
        if self.resolve() == path.resolve():
            return mutated
        return real_read_text(
            self, encoding=encoding, errors=errors, newline=newline
        )

    monkeypatch.setattr(Path, "read_text", _read_text)
    with pytest.raises(AssertionError):
        test_unit_modules_forbid_replay_state_call_site_census()
    assert real_read_text(path, encoding="utf-8") == original


def test_unit_adapter_qualified_foreign_state_mutation_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected-path hostile: qualified constructor in the live adapter fails census.

    Uses the real ``member_population_product`` source bytes and the production
    unit-module census entry point, not a disconnected syntax-only fixture.
    """
    _assert_unit_adapter_foreign_state_mutation_fails_census(
        monkeypatch,
        injection=(
            "    import lawvm.finland.statute as foreign_statute\n"
            "    foreign_state = foreign_statute.ReplayState("
            "ir=_probe_foreign_ir)\n"
            "    _ = len(foreign_state.index)\n"
        ),
        expected_hit_suffix=":Attribute:ReplayState",
    )


def test_unit_adapter_relative_aliased_foreign_state_mutation_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected-path hostile: relative ImportFrom alias fails real unit census.

    Astra counterexample: ``from ..statute import ReplayState as ForeignReplay``
    inside ``amendment_source_unit`` previously escaped absolute-module matching.
    """
    _assert_unit_adapter_foreign_state_mutation_fails_census(
        monkeypatch,
        injection=(
            "    from ..statute import ReplayState as ForeignReplay\n"
            "    foreign_state = ForeignReplay(ir=_probe_foreign_ir)\n"
            "    _ = len(foreign_state.index)\n"
        ),
        expected_hit_suffix=":Call:ForeignReplay",
    )


def test_unit_adapter_relative_aliased_statute_context_mutation_fails_census(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected-path hostile: relative StatuteContext alias fails real unit census."""
    _assert_unit_adapter_foreign_state_mutation_fails_census(
        monkeypatch,
        injection=(
            "    from ..statute import StatuteContext as ForeignCtx\n"
            "    _ = ForeignCtx.from_xml(_probe_foreign_xml)\n"
        ),
        expected_hit_suffix=":ImportFrom:StatuteContext",
    )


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
