"""SelectedCompilerSourceInput → ProcessAcquisitionContext consume (pre-cutover)."""

import pytest

from lawvm.core.source_read_result import SourceReadProduced
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    PinnedUniverseMember,
    admit_selected_compiler_source_from_staged_store,
    build_pinned_candidate_universe,
    reviewed_farchive_revision_id,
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
from lawvm.finland.strict_profile import default_finland_strict_profile


def test_real_2026_87_selected_input_consumes_into_pac_acquire() -> None:
    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")

    digest = content_digest_witness(staged.value.data).digest
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert admission.input_computation.input is not None
    assert admission.source_admission is not None

    consume = consume_selected_compiler_source_input(
        admission.input_computation.input,
        parent_id="2023/127",
        source_admission=admission.source_admission,
        strict_profile=default_finland_strict_profile(),
        run_acquire=True,
    )
    assert consume.acquisition is not None
    assert consume.acquisition.source_model.source_bytes == admission.owned_bytes
    assert (
        check_selected_compiler_source_consume(
            admission.input_computation.input,
            consume,
            expected_parent_id="2023/127",
            require_acquire=True,
        )
        == ()
    )
    assert consume.context.amendment_id == "2026/87"
    assert consume.context.strict_profile is not None
    assert consume.context.strict_profile.allows_source_correction_rules is False


def test_paired_affected_work_substitution_under_stale_roots_fails() -> None:
    """Astra F1 regression: change affected on request+input, keep old roots."""
    from dataclasses import replace

    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    digest = content_digest_witness(staged.value.data).digest
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    admission = admit_selected_compiler_source_from_staged_store(
        store, make_selected_source_read_request(use)
    )
    assert admission.input_computation.input is not None
    forged_use = replace(use, work_binding_affected="2099/1")
    forged_request = replace(
        admission.input_computation.read_account.request,
        selected_use=forged_use,
    )
    forged_account = replace(
        admission.input_computation.read_account,
        request=forged_request,
    )
    forged_input = replace(
        admission.input_computation.input,
        selected_use=forged_use,
    )
    forged_comp = replace(
        admission.input_computation,
        input=forged_input,
        read_account=forged_account,
    )
    from lawvm.finland.compiler_source_selection import (
        check_selected_compiler_source_input,
        check_selected_source_read_binding,
    )

    assert check_selected_source_read_binding(forged_account) != ()
    assert (
        check_selected_compiler_source_input(
            forged_comp,
            owned_bytes=forged_input.owned_bytes,
            source_witness=forged_input.source_witness,
        )
        != ()
    )


def test_affected_work_substitution_fails_input_checker() -> None:
    from dataclasses import replace

    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    digest = content_digest_witness(staged.value.data).digest
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    admission = admit_selected_compiler_source_from_staged_store(
        store, make_selected_source_read_request(use)
    )
    assert admission.input_computation.input is not None
    forged = replace(
        admission.input_computation.input,
        selected_use=replace(use, work_binding_affected="2099/1"),
    )
    forged_comp = replace(admission.input_computation, input=forged)
    from lawvm.finland.compiler_source_selection import (
        check_selected_compiler_source_input,
    )

    assert (
        check_selected_compiler_source_input(
            forged_comp,
            owned_bytes=forged.owned_bytes,
            source_witness=forged.source_witness,
        )
        != ()
    )


def test_missing_admission_refuses_consume() -> None:
    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    digest = content_digest_witness(staged.value.data).digest
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    admission = admit_selected_compiler_source_from_staged_store(
        store, make_selected_source_read_request(use)
    )
    assert admission.input_computation.input is not None
    with pytest.raises(ValueError, match="SourceBundleAdmission"):
        consume_selected_compiler_source_input(
            admission.input_computation.input,
            parent_id="2023/127",
            source_admission=None,
            run_acquire=False,
        )
