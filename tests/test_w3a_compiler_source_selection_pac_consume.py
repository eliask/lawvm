"""SelectedCompilerSourceInput → ProcessAcquisitionContext consume (pre-cutover)."""

import pytest

from lawvm.core.source_read_result import SourceReadProduced
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    admit_selected_compiler_source_from_staged_store,
    build_pinned_candidate_universe,
    make_selected_source_read_request,
    primary_selected_use,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.check_consume_selected_input import (
    check_selected_compiler_source_consume,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    consume_selected_compiler_source_input,
)
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.source_model import content_digest_witness


def test_real_2026_87_selected_input_consumes_into_pac_acquire() -> None:
    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")

    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=(("2026/87", "amends"),),
        archive_presence={"2026/87": True},
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    digest = content_digest_witness(staged.value.data).digest
    request = make_selected_source_read_request(use, expected_content_digest=digest)
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert admission.input_computation.input is not None

    consume = consume_selected_compiler_source_input(
        admission.input_computation.input,
        parent_id="2023/127",
        source_admission=admission.source_admission,
        run_acquire=True,
    )
    assert consume.acquisition is not None
    assert (
        check_selected_compiler_source_consume(
            admission.input_computation.input,
            consume,
            expected_parent_id="2023/127",
            require_acquire=True,
        )
        == ()
    )
    # Consume must not reopen archive for a different amendment id.
    assert consume.context.amendment_id == "2026/87"
    assert consume.context.xml_bytes == admission.owned_bytes
