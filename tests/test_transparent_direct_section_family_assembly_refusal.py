"""Transparent direct-section family assembly: route + non-positive refusal.

Drives the enclosing ``assemble_replay_products`` / ``replay_xml`` path with
raising predecessor sentinels. Positive fold-free assembly is not claimed.
"""

from contextlib import ExitStack
from dataclasses import fields, replace
from typing import Any, cast
from unittest.mock import patch

import pytest
from lxml import etree

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis import (
    FinlandEnactmentGenesisComputation,
    FinlandEnactmentGenesisRequest,
    FragmentCompositionCheckViolation,
    FragmentCompositionOutcome,
    FragmentElaborationOutcome,
    InterpretationResidualScopeKind,
)
from lawvm.finland.ops import get_replay_profile
from lawvm.finland.replay_capture import ReplayCaptureSinks
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
from lawvm.finland.replay_product_assembly import (
    ReplayProductAssemblyRequest,
    assemble_replay_products,
)
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentDirectSectionFamilyAssemblyRefusal,
    TransparentFamilyAdmissionDisposition,
    TransparentFamilyAssemblyBinding,
    TransparentFamilyRouteMembership,
    evaluate_transparent_direct_section_family_assembly,
    refuse_protected_transparent_family_assembly,
)


def _assembly_request(
    *,
    parent_id: str,
    owned_bytes: bytes,
    expected_binding: object | None = None,
) -> ReplayProductAssemblyRequest:
    body = IRNode(kind=IRNodeKind.BODY)
    ctx = StatuteContext(
        id=parent_id,
        title=parent_id,
        base_ir=body,
        base_xml_bytes=owned_bytes,
    )
    plan = ReplayPlan(
        parent_id=parent_id,
        replay_mode="legal_pit",
        replay_profile=get_replay_profile("legal_pit"),
        ctx=ctx,
        initial_state=ReplayState(ir=body),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    return ReplayProductAssemblyRequest(
        parent_id=parent_id,
        mode="legal_pit",
        as_of="2024-01-01",
        profile=get_replay_profile("legal_pit"),
        plan=plan,
        corpus=object(),
        oracle_selector=None,
        replay_fold_state=plan.initial_state,
        capture_sinks=ReplayCaptureSinks(
            compiled_ops=[],
            legal_operations=[],
            failed_ops=[],
        ),
        signals=ReplaySignalBuffers.empty(),
        build_full_products=False,
        strict_johto_temporal=False,
        replay_meta_out={},
        replay_print=lambda _message: None,
        debug_enabled=False,
        debug_log=lambda _label, _value: None,
        quiet=True,
        transparent_family_expected_binding=cast(Any, expected_binding),
    )


def _patch_oracle_and_sentinels(assembly_module: Any, *, build_should_run: bool):
    """Patch oracle lookups and raise if fold predecessors are reached wrongly."""

    class _PredecessorSentinel(RuntimeError):
        pass

    def _raise_build(**kwargs: object) -> object:
        if (
            kwargs.get("build_full_products") is False
            and kwargs.get("timeline_compilation_out") is not None
        ):
            # Private history construction is admissible on the protected
            # route. It produces no selected-cut evidence in these refusal
            # fixtures, so the outward guard still refuses.
            return None
        raise _PredecessorSentinel(
            "full fold-backed build must not run on protected route"
        )

    def _raise_project(materialized: IRNode, _fold: IRNode) -> IRNode:
        raise _PredecessorSentinel(
            "project_materialized_provisions_wrapper must not run on protected route"
        )

    def _raise_split(materialized: IRNode, _fold: IRNode) -> IRNode:
        raise _PredecessorSentinel(
            "_split_operatives_from_attachments_wrapper must not run on protected route"
        )

    patches = [
        patch.object(
            assembly_module,
            "get_consolidated_oracle_absent_repeal_target_versions",
            return_value=set(),
        ),
        patch.object(
            assembly_module,
            "get_consolidated_oracle_reflected_section_original_versions",
            return_value={},
        ),
        patch.object(
            assembly_module,
            "get_consolidated_oracle_single_future_repeal_overlay_versions",
            return_value=set(),
        ),
        patch.object(
            assembly_module,
            "get_consolidated_oracle_reflected_section_versions",
            return_value={},
        ),
        patch.object(
            assembly_module,
            "get_consolidated_oracle_inspection",
            return_value=cast(
                Any,
                type(
                    "Insp",
                    (),
                    {
                        "locator": "",
                        "version_tag": "",
                        "manifestation_digest": "",
                        "oracle_version_amendment_id": "",
                        "cutoff_date": None,
                    },
                )(),
            ),
        ),
        patch.object(assembly_module, "_base_chapter_expiries_from_base", return_value={}),
        patch.object(
            assembly_module,
            "project_materialized_provisions_wrapper",
            side_effect=_raise_project,
        ),
        patch.object(
            assembly_module,
            "_split_operatives_from_attachments_wrapper",
            side_effect=_raise_split,
        ),
    ]
    if build_should_run:
        build_calls: list[int] = []

        def _record_build(**_kwargs: object) -> object:
            build_calls.append(1)

            class _Products:
                materialized_state = type(
                    "S", (), {"ir": IRNode(kind=IRNodeKind.BODY)}
                )()
                replay_fold_state = type(
                    "S", (), {"ir": IRNode(kind=IRNodeKind.BODY)}
                )()
                materialization_issues = ()
                source_effects = ()

            return _Products()

        patches.append(
            patch.object(assembly_module, "build_replay_products", side_effect=_record_build)
        )
        return patches, build_calls, _PredecessorSentinel

    patches.append(
        patch.object(assembly_module, "build_replay_products", side_effect=_raise_build)
    )
    return patches, None, _PredecessorSentinel


def test_default_request_and_option_variants_refuse_before_build() -> None:
    """Ordinary/default requests refuse; retained option cannot deactivate."""
    from lawvm.finland import replay_product_assembly as assembly_module

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    honest = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=owned
    )

    for request in (
        _assembly_request(parent_id="2023/127", owned_bytes=owned),
        _assembly_request(
            parent_id="2023/127",
            owned_bytes=owned,
            expected_binding=honest.binding,
        ),
        replace(
            _assembly_request(parent_id="2023/127", owned_bytes=owned),
            build_full_products=True,
            strict_johto_temporal=True,
            capture_sinks=ReplayCaptureSinks(
                compiled_ops=None,
                legal_operations=None,
                failed_ops=None,
            ),
        ),
    ):
        patches, _calls, sentinel = _patch_oracle_and_sentinels(
            assembly_module, build_should_run=False
        )
        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
                assemble_replay_products(request)
        assert raised.value.evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
        assert (
            raised.value.evaluation.admission
            is TransparentFamilyAdmissionDisposition.WITHHELD
        )


def test_same_subject_cut2_produced_and_nonpositive_both_refuse_via_replay_xml() -> None:
    """Fixed binding through replay_xml; PRODUCED vs seam-injected non-positive.

    Non-positive arm injects at the producer→consumer composition seam only.
    Checker source-relation helpers stay unpatched; inconsistent candidates may
    refuse as CONTRADICTED with retained named diagnostics.
    """
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland import transparent_direct_section_family_assembly as gate_module

    class _BuildSentinel(RuntimeError):
        pass

    class _ProjectSentinel(RuntimeError):
        pass

    class _SplitSentinel(RuntimeError):
        pass

    class _ReconcileSentinel(RuntimeError):
        pass

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    native_compute = gate_module._compute_body_fragment_composition_given_genesis_check

    def _inject_nonpositive_at_producer_seam(
        request: FinlandEnactmentGenesisRequest,
        *args: Any,
    ) -> Any:
        honest = native_compute(request, *args)
        # Typed non-positive dependency claim at the consumer seam: cut-2 and
        # outer composition outcomes are withheld without altering checker
        # source-relation derivation over the honest genesis request.
        cut2 = replace(honest.cut2, outcome=FragmentElaborationOutcome.WITHHELD)
        account = replace(
            honest.account,
            cut2_outcome=FragmentElaborationOutcome.WITHHELD,
        )
        return replace(
            honest,
            cut2=cut2,
            account=account,
            outcome=FragmentCompositionOutcome.WITHHELD,
        )

    def _run(*, nonpositive_cut2: bool) -> TransparentDirectSectionFamilyAssemblyRefusal:
        def _build_side_effect(**kwargs: object) -> object:
            if (
                kwargs.get("build_full_products") is False
                and kwargs.get("timeline_compilation_out") is not None
            ):
                return None
            raise _BuildSentinel("build must not run")

        patches = [
            patch.object(
                assembly_module,
                "build_replay_products",
                side_effect=_build_side_effect,
            ),
            patch.object(
                assembly_module,
                "project_materialized_provisions_wrapper",
                side_effect=_ProjectSentinel("project must not run"),
            ),
            patch.object(
                assembly_module,
                "_split_operatives_from_attachments_wrapper",
                side_effect=_SplitSentinel("split must not run"),
            ),
            patch.object(
                assembly_module,
                "_normalize_product_trees",
                side_effect=_ReconcileSentinel("reconcile must not run"),
            ),
        ]
        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            if nonpositive_cut2:
                stack.enter_context(
                    patch.object(
                        gate_module,
                        "_compute_body_fragment_composition_given_genesis_check",
                        side_effect=_inject_nonpositive_at_producer_seam,
                    )
                )
            with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
                replay_xml(
                    request=ReplayXmlRequest(
                        parent_id="2023/127",
                        mode="legal_pit",
                        quiet=True,
                        build_full_products=False,
                    )
                )
        return raised.value

    produced = _run(nonpositive_cut2=False)
    assert produced.evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert produced.evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
    assert produced.evaluation.cut2_outcome is FragmentElaborationOutcome.PRODUCED
    assert produced.evaluation.selected_legal_state_present is False
    assert produced.evaluation.composition_check_violations == ()

    nonpositive = _run(nonpositive_cut2=True)
    assert nonpositive.evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert (
        nonpositive.evaluation.admission
        is TransparentFamilyAdmissionDisposition.CONTRADICTED
    )
    assert nonpositive.evaluation.selected_legal_state_present is False
    assert nonpositive.evaluation.cut2_outcome is FragmentElaborationOutcome.WITHHELD
    assert nonpositive.evaluation.reason_code == "fragment_composition_check_failed"
    # Named diagnostics required for this inconsistent seam inject. Diagnostic
    # erasure (empty violation tuple) must fail these membership pins.
    violations = nonpositive.evaluation.composition_check_violations
    assert FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in violations
    assert FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT in violations

    for field in fields(TransparentFamilyAssemblyBinding):
        assert getattr(produced.evaluation.binding, field.name) == getattr(
            nonpositive.evaluation.binding, field.name
        ), field.name


def test_character_reference_and_missing_bytes_refuse_protectively() -> None:
    """Equivalent encoded XML and empty bytes are protective, not continuation."""
    from lawvm.finland import replay_product_assembly as assembly_module

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    encoded = owned.replace(
        b"statuteProvisionsWrapper",
        b"statuteProvisionsWrappe&#114;",
    )
    assert encoded != owned
    assert etree.tostring(etree.fromstring(owned)) == etree.tostring(
        etree.fromstring(encoded)
    )

    encoded_eval = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=encoded
    )
    assert encoded_eval.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert encoded_eval.admission is TransparentFamilyAdmissionDisposition.WITHHELD

    empty_eval = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=b""
    )
    assert empty_eval.route is TransparentFamilyRouteMembership.UNKNOWN
    assert empty_eval.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert empty_eval.reason_code == "owned_source_bytes_missing"

    for payload, expected_route in (
        (encoded, TransparentFamilyRouteMembership.IN_FAMILY),
        (b"", TransparentFamilyRouteMembership.UNKNOWN),
    ):
        request = _assembly_request(parent_id="2023/127", owned_bytes=payload)
        patches, _calls, _sentinel = _patch_oracle_and_sentinels(
            assembly_module, build_should_run=False
        )
        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
                assemble_replay_products(request)
        assert raised.value.evaluation.route is expected_route

    corpus = get_corpus()
    native = corpus.read_source

    def _encoded_source(statute_id: str, *args: object, **kwargs: object) -> bytes | None:
        payload = native(statute_id, *args, **kwargs)
        if statute_id == "2023/127" and payload is not None:
            return payload.replace(
                b"statuteProvisionsWrapper",
                b"statuteProvisionsWrappe&#114;",
            )
        return payload

    with patch.object(corpus, "read_source", side_effect=_encoded_source):
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2023/127",
                    mode="legal_pit",
                    quiet=True,
                    build_full_products=False,
                )
            )
    assert raised.value.evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert (
        raised.value.evaluation.admission
        is TransparentFamilyAdmissionDisposition.WITHHELD
    )


def test_unknown_attribute_residual_is_protective_not_outside() -> None:
    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    changed = owned.replace(
        b'name="statuteProvisionsWrapper"',
        b'name="statuteProvisionsWrapper" unknown="review-probe"',
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=changed
    )
    assert evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert evaluation.outside_family_residual_ids == ()
    assert "unknown_attribute" in evaluation.detail
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal):
        refuse_protected_transparent_family_assembly(evaluation)


def test_binding_field_mismatches_refuse_protectively_including_work_id() -> None:
    from lawvm.finland import replay_product_assembly as assembly_module

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    honest = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=owned
    )
    assert len(fields(TransparentFamilyAssemblyBinding)) == 12
    for field in fields(TransparentFamilyAssemblyBinding):
        wrong = replace(honest.binding, **{field.name: "review:foreign-binding"})
        mismatch = evaluate_transparent_direct_section_family_assembly(
            work_id="2023/127",
            owned_bytes=owned,
            require_profiles=wrong,
        )
        assert mismatch.route is TransparentFamilyRouteMembership.UNKNOWN
        assert (
            mismatch.admission
            is TransparentFamilyAdmissionDisposition.UNAVAILABLE
        )
        assert mismatch.reason_code == "binding_profile_or_revision_mismatch"
        assert field.name in mismatch.detail

        request = _assembly_request(
            parent_id="2023/127",
            owned_bytes=owned,
            expected_binding=wrong,
        )
        patches, _calls, _sentinel = _patch_oracle_and_sentinels(
            assembly_module, build_should_run=False
        )
        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
                assemble_replay_products(request)
        assert raised.value.evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
        assert field.name in raised.value.evaluation.detail


def test_in_family_retains_outside_fragment_obligations_on_refusal() -> None:
    from lawvm.finland import transparent_direct_section_family_assembly as gate_module

    owned = get_corpus().read_source("2009/1182")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2009/1182", owned_bytes=owned
    )
    assert evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert evaluation.outside_fragment_residual_count > 0
    assert len(evaluation.outside_fragment_residuals) == (
        evaluation.outside_fragment_residual_count
    )
    original_rows = evaluation.outside_fragment_residuals
    first = original_rows[0]
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
        refuse_protected_transparent_family_assembly(evaluation)
    retained = raised.value.evaluation.outside_fragment_residuals
    assert retained == original_rows
    assert first in retained
    assert "outside_fragment_residuals=" in raised.value.evaluation.reason_code

    captured_genesis: list[FinlandEnactmentGenesisComputation] = []
    native_genesis = gate_module.compute_finland_enactment_genesis

    def _capture_genesis(
        request: FinlandEnactmentGenesisRequest,
    ) -> FinlandEnactmentGenesisComputation:
        result = native_genesis(request)
        captured_genesis.append(result)
        return result

    with patch.object(
        gate_module, "compute_finland_enactment_genesis", side_effect=_capture_genesis
    ):
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as via_replay:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2009/1182",
                    mode="legal_pit",
                    quiet=True,
                    build_full_products=False,
                )
            )
    assert captured_genesis
    producer_rows = tuple(
        row
        for row in captured_genesis[
            -1
        ].elaboration.account.interpretation_observation.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    )
    replay_rows = via_replay.value.evaluation.outside_fragment_residuals
    assert replay_rows == producer_rows
    assert len(replay_rows) == via_replay.value.evaluation.outside_fragment_residual_count
    assert len(producer_rows) > 1

    # Fixed-count swap injected into refusal transport must differ from producer.
    swapped = (producer_rows[1],) + producer_rows[1:]
    assert len(swapped) == len(producer_rows)
    assert swapped != producer_rows
    honest_eval = via_replay.value.evaluation
    corrupted = replace(honest_eval, outside_fragment_residuals=swapped)
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as transported:
        refuse_protected_transparent_family_assembly(corrupted)
    assert transported.value.evaluation.outside_fragment_residuals == swapped
    assert transported.value.evaluation.outside_fragment_residuals != producer_rows


def _with_outside_sibling_under_body(payload: bytes) -> bytes:
    root = etree.fromstring(payload)
    body = root.find(".//{*}body")
    assert body is not None
    ns = etree.QName(body).namespace
    outer = etree.SubElement(body, f"{{{ns}}}hcontainer", name="reviewOutside")
    etree.SubElement(outer, f"{{{ns}}}hcontainer", name="statuteProvisionsWrapper")
    return etree.tostring(root)


def _replay_xml_with_payload_and_sentinels(
    *,
    parent_id: str,
    payload: bytes,
    assembly_module: Any,
):
    """Drive replay_xml over in-memory bytes; raise if predecessors are reached."""

    class _BuildReached(RuntimeError):
        pass

    corpus = get_corpus()
    native_read = corpus.read_source

    def _read(statute_id: str, *args: object, **kwargs: object) -> bytes | None:
        result = native_read(statute_id, *args, **kwargs)
        if statute_id == parent_id and result is not None:
            return payload
        return result

    with ExitStack() as stack:
        stack.enter_context(patch.object(corpus, "read_source", side_effect=_read))
        def _build_side_effect(**kwargs: object) -> object:
            if (
                kwargs.get("build_full_products") is False
                and kwargs.get("timeline_compilation_out") is not None
            ):
                # History-only construction is admissible; this fixture has
                # no verified history to append.
                return None
            raise _BuildReached("build_replay_products")

        stack.enter_context(
            patch.object(
                assembly_module,
                "build_replay_products",
                side_effect=_build_side_effect,
            )
        )
        for name in (
            "project_materialized_provisions_wrapper",
            "_split_operatives_from_attachments_wrapper",
        ):
            stack.enter_context(
                patch.object(
                    assembly_module,
                    name,
                    side_effect=_BuildReached(name),
                )
            )
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id=parent_id,
                    mode="legal_pit",
                    quiet=True,
                    build_full_products=False,
                )
            )
    return raised.value.evaluation


def test_scoped_sibling_outside_residual_does_not_clear_unresolved_carrier() -> None:
    """Sibling NESTED_OR_FOREIGN must not promote an unresolved carrier to outside."""
    from lawvm.finland import replay_product_assembly as assembly_module

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    unknown = owned.replace(
        b'name="statuteProvisionsWrapper"',
        b'name="statuteProvisionsWrapper" unknown="review-probe"',
    )
    native_plus_sibling = _with_outside_sibling_under_body(owned)
    unresolved_plus_sibling = _with_outside_sibling_under_body(unknown)

    # 1. Native control refuses in-family.
    native_eval = _replay_xml_with_payload_and_sentinels(
        parent_id="2023/127",
        payload=owned,
        assembly_module=assembly_module,
    )
    assert native_eval.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert native_eval.admission is TransparentFamilyAdmissionDisposition.WITHHELD

    # 2. Unknown attribute alone is protective UNKNOWN.
    unknown_eval = _replay_xml_with_payload_and_sentinels(
        parent_id="2023/127",
        payload=unknown,
        assembly_module=assembly_module,
    )
    assert unknown_eval.route is TransparentFamilyRouteMembership.UNKNOWN
    assert unknown_eval.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE

    # 3. Outside sibling under body: native carrier still IN_FAMILY / refuse.
    sibling_eval = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=native_plus_sibling
    )
    assert sibling_eval.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert any(
        "nested_or_foreign_wrapper" in residual_id
        for residual_id in sibling_eval.outside_family_residual_ids
    )
    sibling_replay = _replay_xml_with_payload_and_sentinels(
        parent_id="2023/127",
        payload=native_plus_sibling,
        assembly_module=assembly_module,
    )
    assert sibling_replay.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert sibling_replay.admission is TransparentFamilyAdmissionDisposition.WITHHELD

    # 4. Same sibling + unknown on native carrier: must refuse, never build.
    combined = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=unresolved_plus_sibling
    )
    assert combined.route is TransparentFamilyRouteMembership.UNKNOWN
    assert combined.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert any(
        "nested_or_foreign_wrapper" in residual_id
        for residual_id in combined.outside_family_residual_ids
    )
    assert "unknown_attribute" in combined.detail or "carrier_text_tail" in combined.detail
    combined_replay = _replay_xml_with_payload_and_sentinels(
        parent_id="2023/127",
        payload=unresolved_plus_sibling,
        assembly_module=assembly_module,
    )
    assert combined_replay.route is TransparentFamilyRouteMembership.UNKNOWN
    assert (
        combined_replay.admission
        is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    )


def test_outside_family_control_reaches_build_not_refusal() -> None:
    """Independently established mixed-wrapper control may use predecessors."""
    from lawvm.finland import replay_product_assembly as assembly_module

    owned = get_corpus().read_source("2002/1248")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2002/1248", owned_bytes=owned
    )
    assert evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY
    refuse_protected_transparent_family_assembly(evaluation)

    request = _assembly_request(parent_id="2002/1248", owned_bytes=owned)
    patches, build_calls, _sentinel = _patch_oracle_and_sentinels(
        assembly_module, build_should_run=True
    )
    with ExitStack() as stack:
        for item in patches:
            stack.enter_context(item)
        stack.enter_context(
            patch.object(
                assembly_module,
                "_normalize_product_trees",
                side_effect=lambda products: products,
            )
        )
        stack.enter_context(
            patch.object(
                assembly_module,
                "_apply_law_level_patches_if_needed",
                side_effect=lambda products, _request: products,
            )
        )
        stack.enter_context(
            patch.object(
                assembly_module,
                "project_materialized_provisions_wrapper",
                side_effect=lambda materialized, _fold: materialized,
            )
        )
        stack.enter_context(
            patch.object(
                assembly_module,
                "_split_operatives_from_attachments_wrapper",
                side_effect=lambda materialized, _fold: materialized,
            )
        )
        products = assemble_replay_products(request)
    assert build_calls == [1]
    assert products.materialized_state.ir.kind is IRNodeKind.BODY


def test_replay_xml_in_family_witness_raises_typed_refusal() -> None:
    """Real production entrypoint: native WITHHOLD subject refuses on route."""
    from lawvm.finland.scoped_source_legal_topology import (
        FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        ScopedSourceToLegalOutcome,
    )

    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
        replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127",
                mode="legal_pit",
                quiet=True,
                build_full_products=False,
            )
        )
    evaluation = raised.value.evaluation
    assert evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
    assert evaluation.selected_legal_state_present is False
    assert evaluation.cut2_outcome is FragmentElaborationOutcome.PRODUCED
    # B-H4 receiving path: scoped topology evidence may be Produced without
    # flipping selected legal state or discharging the cut-unavailable reason.
    assert evaluation.scoped_source_legal_topology_outcome in (
        ScopedSourceToLegalOutcome.PRODUCED,
        ScopedSourceToLegalOutcome.WITHHELD,
    )
    assert (
        evaluation.scoped_source_legal_topology_profile_id
        == FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0
    )
    assert evaluation.scoped_source_legal_topology_check_violations == ()
    # The farchive `fin/main.xml` census supplies the checked base origin;
    # history itself is still uncompiled on this no-strict-profile request.
    assert evaluation.reason_code.startswith(
        "selected_legal_state_cut_unavailable:history_not_compiled"
    )
    assert evaluation.private_history_refusal is not None
    assert evaluation.private_history_refusal.refusal_kind == (
        "FinlandParentCompositionReceivingOutcomeRefusal"
    )
    assert "private_history_refused:" in evaluation.reason_code


def test_selected_state_presence_is_the_cut_owner_answer_not_a_constant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the owner answering "no prerequisite missing", presence flips.

    The protected route still refuses: presence alone is not the positive
    fold-free assembly cutover.
    """
    import lawvm.finland.transparent_direct_section_family_assembly as guard

    asked: list[str] = []

    def no_missing_premise(**kwargs: object) -> tuple[()]:
        asked.append(type(kwargs["base"]).__name__)
        return ()

    monkeypatch.setattr(guard, "selected_legal_state_premise_prerequisites", no_missing_premise)
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
        replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127", mode="legal_pit", quiet=True, build_full_products=False
            )
        )
    # The replay route evaluates the guard more than once; every consult
    # offers the owner the same unavailable base origin.
    assert asked and set(asked) == {"BaseOriginUnavailable"}
    assert raised.value.evaluation.selected_legal_state_present is True
    assert raised.value.evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD


def test_conclusions_residuals_are_documentary_outside_the_value_and_stay_accounted() -> None:
    """Owner ruling 2026-11-06 §2: conclusions are documentary, not unresolved.

    2023/127: every outside-fragment row is in the conclusions subtree.
    2024/716 (adverse): its operative attachment subtree stays unresolved.
    Renaming the 2023/127 compartment (adverse): the same publication-only
    rows are no longer documentary.
    """
    from lawvm.core.address_closed_legal_state import DocumentaryCompartmentKind

    def classified(work_id: str, owned: bytes) -> tuple[int, int]:
        evaluation = evaluate_transparent_direct_section_family_assembly(
            work_id=work_id, owned_bytes=owned
        )
        rows = evaluation.outside_fragment_residuals
        documentary = evaluation.documentary_outside_value_residuals
        # Classification drops nothing: each documentary row binds one retained row.
        roots = [row.residual_root for row in documentary]
        assert len(set(roots)) == len(roots)
        assert set(roots) <= {row.residual_root for row in rows}
        assert {row.rule_id for row in documentary} <= {"fi_documentary_compartment_residual_v1"}
        assert {row.compartment.kind for row in documentary} <= {
            DocumentaryCompartmentKind.CONCLUSIONS
        }
        unresolved = len(rows) - len(documentary)
        assert (
            f"outside_fragment_residuals={len(rows)}:documentary={len(documentary)},"
            f"unresolved={unresolved}"
        ) in evaluation.reason_code
        assert evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
        return len(documentary), unresolved

    owned_127 = get_corpus().read_source("2023/127")
    owned_716 = get_corpus().read_source("2024/716")
    assert owned_127 is not None and owned_716 is not None
    assert classified("2023/127", owned_127) == (14, 0)
    documentary_716, unresolved_716 = classified("2024/716", owned_716)
    assert documentary_716 > 0 and unresolved_716 > 0
    marker = b' name="conclusions">'
    assert owned_127.count(marker) == 1
    renamed = owned_127.replace(marker, b' name="signatures">')
    assert classified("2023/127", renamed) == (0, 14)


def test_bq3_to_bq5_corpus_receiving_path_records_scoped_topology_evidence() -> None:
    """B-Q3..Q5 receiving path: corpus subjects record scoped topology evidence."""
    from lawvm.finland.scoped_source_legal_topology import ScopedSourceToLegalOutcome

    for work_id in ("2023/127", "2024/716", "2009/1182"):
        owned = get_corpus().read_source(work_id)
        assert owned is not None
        evaluation = evaluate_transparent_direct_section_family_assembly(
            work_id=work_id, owned_bytes=owned
        )
        assert evaluation.scoped_source_legal_topology_outcome is not None
        assert evaluation.scoped_source_legal_topology_outcome in (
            ScopedSourceToLegalOutcome.PRODUCED,
            ScopedSourceToLegalOutcome.WITHHELD,
            ScopedSourceToLegalOutcome.UNAVAILABLE,
            ScopedSourceToLegalOutcome.CONTRADICTED,
        )
        assert evaluation.scoped_source_legal_topology_check_violations == ()
        assert evaluation.selected_legal_state_present is False
        if evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY:
            assert evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
            assert "selected_legal_state_cut_unavailable" in evaluation.reason_code


def test_bn_negatives_conserved_on_evaluation_surface() -> None:
    """B-N1..N3 conserved on the transparent-family evaluation surface."""
    _AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"

    # B-N1 outside-family mixed children.
    mixed = (
        f'<akomaNtoso xmlns="{_AKN}"><act><body>'
        '<hcontainer name="statuteProvisionsWrapper" eId="wrap">'
        '<section eId="s1"><num>1</num></section><p>x</p>'
        "</hcontainer></body></act></akomaNtoso>"
    ).encode()
    n1 = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/n1", owned_bytes=mixed
    )
    assert n1.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY
    assert n1.admission is None

    # B-N2 unresolved carrier qualification.
    unknown_attr = (
        f'<akomaNtoso xmlns="{_AKN}"><act><body>'
        '<hcontainer name="statuteProvisionsWrapper" eId="wrap" foreign="1">'
        '<section eId="s1"><num>1</num></section>'
        "</hcontainer></body></act></akomaNtoso>"
    ).encode()
    n2 = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/n2", owned_bytes=unknown_attr
    )
    assert n2.route is TransparentFamilyRouteMembership.UNKNOWN
    assert n2.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE

    # B-N3 topology not produced → scoped account not invented.
    n3 = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/n3", owned_bytes=b"<broken"
    )
    assert n3.reason_code == "source_topology_not_produced"
    assert n3.scoped_source_legal_topology_outcome is None


def test_archived_1920_26_stays_withheld_without_a_positive_branch() -> None:
    """No in-family success is added for a statute the route does not receive."""
    owned = get_corpus().read_source("1920/26")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="1920/26", owned_bytes=owned
    )
    assert evaluation.selected_legal_state_present is False
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
    assert evaluation.reason_code != "selected_legal_state_present;fold_free_assembly_not_wired"


def test_replay_xml_outside_family_control_reaches_predecessor_sentinel() -> None:
    """Mixed-wrapper control reaches the predecessor build seam, not family refusal."""
    from lawvm.finland import replay_product_assembly as assembly_module

    class _PredecessorBuildSentinel(RuntimeError):
        pass

    with patch.object(
        assembly_module,
        "build_replay_products",
        side_effect=_PredecessorBuildSentinel("outside-family predecessor reached"),
    ):
        with pytest.raises(_PredecessorBuildSentinel, match="outside-family predecessor"):
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2002/1248",
                    mode="legal_pit",
                    quiet=True,
                    build_full_products=False,
                )
            )
