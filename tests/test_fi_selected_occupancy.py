"""Checked selected-state serving across a real whole-section repeal.

The reader asks what 2016/607 said before and after 2020/681 took effect.
The history contains both a checked replacement (2019/1080) and an ordinary
repeal. Neither input may disappear or execute twice when they are composed.
"""

import json
import sys

import pytest

from lawvm.core.address_occupancy_materialization import (
    AddressOccupancyMaterializationCompleted,
)
from lawvm.core.ir import CommittedContributionWriteOrigin, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.selected_legal_state_cut import MaterializationCompleted
from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml
from lawvm.finland.replay_products import validate_replay_products
from lawvm.finland.statute import ReplayResult
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentDirectSectionFamilyAssemblyRefusal,
)


@pytest.fixture(scope="module", params=("2020-12-31", "2021-01-01"))
def selected(request: pytest.FixtureRequest) -> ReplayResult:
    return replay_xml(request=ReplayXmlRequest(
        parent_id="2016/607", mode="legal_pit", as_of=request.param,
        quiet=True, build_full_products=True,
    ))


def test_real_selected_value_preserves_mixed_history_and_repeal_date(
    selected: ReplayResult,
) -> None:
    products = selected.products
    outcome = products.selected_legal_state
    assert type(outcome) in (
        MaterializationCompleted, AddressOccupancyMaterializationCompleted,
    )
    occupancy = products.selected_legal_state_occupancy
    assert type(occupancy) is AddressOccupancyMaterializationCompleted
    positive = occupancy.value.positive
    labels = tuple(section.label for section in positive.body.children)
    assert products.materialization_spec is not None
    if products.materialization_spec.as_of == "2020-12-31":
        assert type(outcome) is MaterializationCompleted
        assert labels == ("1", "2", "3", "4")
        assert occupancy.value.vacant == ()
        assert products.tombstones == ()
    else:
        assert type(outcome) is AddressOccupancyMaterializationCompleted
        assert labels == ("1", "3", "4")
        (vacancy,) = occupancy.value.vacant
        assert vacancy.address == LegalAddress(path=(("section", "2"),))
        assert vacancy.binding.source_statute == "2020/681"
        assert vacancy.effective == "2021-01-01"
        assert vacancy.binding.address == vacancy.binding.original_target
        assert vacancy.binding.address == vacancy.binding.landed_target
        assert vacancy.binding.compile_context_root.startswith("sha256:")
        (tombstone,) = products.tombstones
        assert tombstone.address == vacancy.address
        assert tombstone.source_statute == vacancy.binding.source_statute
        assert tombstone.effective == vacancy.effective
        assert tombstone.op_id == vacancy.binding.op_id
        assert tombstone.enacted == ""

    text = irnode_to_text(products.materialized_state.ir)
    assert "Digi- ja väestötietovirasto" in text
    assert "Väestörekisterikeskus" not in text
    timelines = products.timelines
    assert timelines is not None
    one = timelines[LegalAddress(path=(("section", "1"),))]
    two = timelines[LegalAddress(path=(("section", "2"),))]
    assert sum(
        type(v.replay_origin) is CommittedContributionWriteOrigin
        and v.replay_origin.affecting_work_id == "2019/1080"
        for v in one.versions
    ) == 1
    # The future repeal remains accounted in history before selection.
    assert sum(v.source is not None and v.source.statute_id == "2020/681" for v in two.versions) == 1
    assert validate_replay_products(selected.ctx, products, statute_id="2016/607") == []


def test_real_replay_cli_serves_vacancy_without_v1_producer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.core import selected_legal_state_cut as old
    from lawvm.finland import replay_product_assembly as assembly
    from lawvm.tools import cli

    reason_codes: list[str] = []
    evaluate = assembly._evaluate_transparent_family_selected_state_admitted

    def capture_evaluation(*args, **kwargs):
        result = evaluate(*args, **kwargs)
        assert result.checked_origin is not None
        assert result.genesis_initial_history is not None
        reason_codes.append(result.reason_code)
        return result

    def retired(*_args, **_kwargs):
        pytest.fail("the FI occupancy route called the retired V1 producer")

    monkeypatch.setattr(old, "compute_selected_legal_state", retired)
    monkeypatch.setattr(assembly, "_evaluate_transparent_family_selected_state_admitted", capture_evaluation)
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "replay", "2016/607", "--as-of", "2021-01-01", "--json",
    ])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    value = payload["selected_legal_state"]
    assert value["profile"] == "address-occupancy-legal-state-value-profile-v1"
    assert [row["label"] for row in value["body"]["children"]] == ["1", "3", "4"]
    assert value["vacant"] == [{
        "address": {"path": [["section", "2"]], "special": None,
                    "ordinals": [], "root": None},
        "reason": "exact_permanent_whole_node_repeal",
        "effective": "2021-01-01", "source_statute": "2020/681",
        "op_id": "landed_exact_timeline_op_0",
    }]
    assert payload["selected_legal_state_residuals"]["unresolved_outside_fragment_count"] == 0
    (reason_code,) = reason_codes
    assert reason_code.startswith("selected_legal_state_present;checked_occupancy_v1;")
    assert "vacancies=1" in reason_code.split(";")


def test_real_replay_cli_refuses_rejected_occupancy_candidate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.core import address_occupancy_materialization as guard
    from lawvm.tools import cli

    monkeypatch.setattr(guard, "_check_address_occupancy_legal_state_admitted",
                        lambda _request, _candidate: ("vacant",))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "replay", "2016/607", "--as-of", "2021-01-01", "--json",
    ])
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as caught:
        cli.main()
    evaluation = caught.value.evaluation
    assert not evaluation.selected_legal_state_present
    assert type(evaluation.selected_legal_state_occupancy_outcome) is AddressOccupancyMaterializationCompleted
    assert evaluation.selected_legal_state_occupancy_check_violations == ("vacant",)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("json_output", (False, True))
def test_real_show_cli_reports_checked_repeal(
    json_output: bool,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.tools import cli

    arguments = [
        "lawvm", "show", "2016/607", "--as-of", "2021-01-01",
        "--address", "section:2", "--hyperlinks", "never",
    ]
    if json_output:
        arguments.append("--json")
    monkeypatch.setattr(sys, "argv", arguments)
    cli.main()
    output = capsys.readouterr()
    assert output.err == ""
    if json_output:
        payload = json.loads(output.out)
        assert payload["address"] == "section:2"
        (tombstone,) = payload["tombstones"]
        assert tombstone["source_statute"] == "2020/681"
        assert tombstone["effective"] == "2021-01-01"
        assert tombstone["op_id"] == "landed_exact_timeline_op_0"
        assert tombstone["enacted"] == ""
        assert tombstone["disposition"] == "repeal"
    else:
        assert "2 § [TOMBSTONED" in output.out
        assert 'source="2020/681"' in output.out
        assert 'effective="2021-01-01"' in output.out
