"""Bounded EE exact whole-section replacement family."""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core import tree_ops
from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationObservationCheckInput,
    OperationAccountCheckStatus,
    check_operation_observations,
)
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import replace_at, resolve
from lawvm.estonia.exact_replace import (
    EEExactSectionBinding,
    EEExactSectionResidualCode,
    EEExactSectionReplaceCandidate,
    elaborate_ee_exact_section_replace,
)
from lawvm.estonia.grafter import (
    _parse_section_payload,
    apply_ee_ops,
)


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]

def _binding(label: str = "15") -> EEExactSectionBinding:
    target = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text="Old heading",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Old body."),),
    )
    address = LegalAddress(path=(("section", label),))
    return EEExactSectionBinding(
        operation_target=address,
        resolved_path=(("chapter", "2"), ("section", label)),
        target_node=target,
    )


def _operation(
    *,
    text: str,
    witness_rule_id: str = "ee_structural_replace_from_amending_act",
    payload_attrs: dict[str, object] | None = None,
    label: str = "15",
) -> LegalOperation:
    return LegalOperation(
        op_id="ee-exact-section",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", label),)),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=text,
            attrs=payload_attrs or {},
        ),
        source=OperationSource(statute_id="ee/test", raw_text=text),
        witness_rule_id=witness_rule_id,
    )


def _elaborate(
    operation: LegalOperation,
    binding: EEExactSectionBinding | None = None,
):
    return elaborate_ee_exact_section_replace(
        operation,
        binding or _binding(),
        parse_section_payload=_parse_section_payload,
    )


def test_exact_section_elaboration_admits_explicit_source_payload() -> None:
    result = _elaborate(
        _operation(text="§ 15. New heading. (1) New body. (2) Second body.")
    )

    assert isinstance(result.value, EEExactSectionReplaceCandidate)
    assert result.residuals == ()
    assert result.coverage.is_clean()
    assert result.value.payload.kind is IRNodeKind.SECTION
    assert result.value.payload.label == "15"
    assert result.value.payload.text == "New heading."
    assert tuple(child.label for child in result.value.payload.children) == ("1", "2")
    assert result.value.preserved_heading is False
    assert result.value.replay_authorized is False
    assert result.authority.is_neutral()


def test_exact_section_elaboration_preserves_heading_only_when_source_omits_it() -> None:
    result = _elaborate(_operation(text="§ 15. (1) New body."))

    assert result.value is not None
    assert result.value.preserved_heading is True
    assert result.value.payload.text == "Old heading"
    assert result.value.payload.children[0].text == "New body."


@pytest.mark.parametrize(
    ("operation", "code"),
    (
        (
            _operation(
                text="§ 15. New body.",
                witness_rule_id="ee_structural_heading_replace_from_amending_act",
            ),
            EEExactSectionResidualCode.WITNESS_RULE_OUT_OF_SCOPE,
        ),
        (
            _operation(text="A plain sentence without an explicit section marker."),
            EEExactSectionResidualCode.SOURCE_SECTION_MARKER_MISSING,
        ),
        (
            _operation(text="§ 15. (1) Only a narrow sentence.", payload_attrs={"sentence_indexes": (1,)}),
            EEExactSectionResidualCode.NARROW_RIDER_PRESENT,
        ),
        (
            _operation(text="§ 16. Wrong target marker."),
            EEExactSectionResidualCode.SOURCE_SECTION_MARKER_MISMATCH,
        ),
        (
            replace(_operation(text="§ 15. New body."), payload=None),
            EEExactSectionResidualCode.PAYLOAD_MISSING,
        ),
    ),
)
def test_exact_section_elaboration_rejects_out_of_family_shapes(
    operation: LegalOperation,
    code: EEExactSectionResidualCode,
) -> None:
    result = _elaborate(operation)

    assert result.value is None
    assert len(result.residuals) == 1
    assert result.residuals[0].kind.endswith(f":{code.value}")
    assert result.residuals[0].blocking
    assert result.residuals[0].scope == operation.op_id
    assert result.coverage.total == 1
    assert result.coverage.residual == 1
    assert not result.authority.effect_execution_authorization


def test_exact_section_elaboration_rejects_non_section_binding() -> None:
    operation = _operation(text="§ 15. New body.")
    target = IRNode(kind=IRNodeKind.SUBSECTION, label="15", text="Old")
    with pytest.raises(ValueError, match="resolved_path must terminate at a section"):
        # Constructor validation is the typed boundary; no dynamic binding is
        # admitted merely to exercise a later residual branch.
        EEExactSectionBinding(
            operation_target=operation.target,
            resolved_path=(("subsection", "15"),),
            target_node=target,
        )


def test_production_apply_consumes_only_the_admitted_exact_family() -> None:
    statute = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="15",
                            text="Old heading",
                            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Old body."),),
                        ),
                    ),
                ),
            ),
        ),
    )
    operation = _operation(text="§ 15. New heading. (1) New body.")
    result = apply_ee_ops(statute, [operation])

    section = result.body.children[0].children[0]
    assert section.kind is IRNodeKind.SECTION
    assert section.label == "15"
    assert section.text == "New heading."
    assert section.children[0].text == "New body."
    expected = replace_at(
        statute.body,
        (("chapter", "2"), ("section", "15")),
        IRNode(
            kind=IRNodeKind.SECTION,
            label="15",
            text="New heading.",
            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="New body."),),
        ),
    )
    assert result.body == expected


def test_generic_operation_checker_does_not_bind_exact_section_candidate_payload() -> None:
    """Qualification finding: the generic checker does not bind candidate payloads.

    This is intentionally an observation-only falsifier, not a production
    assertion of correctness.  The independent observation checker proves the
    operation identity/footprint/outcome, but it has no typed input for the
    ``EEExactSectionReplaceCandidate.payload``.  Landing a different section
    while retaining the same operation occurrence and observed transition
    therefore remains ``VERIFIED``.  A serving migration must reject this
    shape before the predecessor dispatch can be deleted.
    """

    operation = _operation(
        text="§ 1. New heading. (1) New body.",
        label="1",
        witness_rule_id="ee_structural_replace_from_amending_act",
    )
    assert operation.source is not None
    anchor = compute_source_anchor(
        source_artifact_id="ee-exact-section-payload-substitution.xml",
        raw_bytes=operation.source.raw_text.encode("utf-8"),
        clause_text=operation.source.raw_text,
    )
    assert anchor is not None
    operation = replace(
        operation,
        source=replace(
            operation.source,
            effective="2026-01-01",
            source_anchor=anchor,
        ),
    )
    candidate_result = _elaborate(operation, _binding(label="1"))
    assert isinstance(candidate_result.value, EEExactSectionReplaceCandidate)
    candidate = candidate_result.value
    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
    )
    landed_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Different heading.",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Different body."),),
    )

    def materialize(state: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        path = tree_ops.find(state, "section", op.target.leaf_label() or "")
        assert path is not None
        return MaterializeResult(new_state=tree_ops.replace_at(state, path, landed_payload))

    applied = apply_op(
        before,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="ee-exact-section-qualification",
            materializer=materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified(), [residual.detail for residual in capture.check.residuals]
    landed = resolve(applied.new_state, (("section", "1"),))
    assert landed is not None
    assert landed != candidate.payload
    check = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=capture.snapshot)
    )
    assert check.status is OperationAccountCheckStatus.VERIFIED, [
        (residual.code.value, residual.detail) for residual in check.residuals
    ]
    assert not any(
        residual.code is OperationAccountCheckCode.IDENTITY_UNRESOLVED
        for residual in check.residuals
    )


def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


@pytest.mark.slow
def test_real_ee_full_section_payload_matches_existing_replay() -> None:
    """Archive witness: the admitted family is parity-clean on a real act."""

    archive_path = _archive_path()
    if archive_path is None:
        pytest.skip("EE archive unavailable")
    from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
    from lawvm.estonia.grafter_parse import parse_ee_statute
    from lawvm.estonia.grafter import apply_ee_ops_conserved, parse_ee_amendment_ops

    archive = open_rt_archive(archive_path, readonly=True)
    try:
        base_id = "ee/116122014012"
        amendment_id = "ee/112032015001"
        base = parse_ee_statute(fetch_rt_xml(base_id.removeprefix("ee/"), archive), base_id)
        operations = parse_ee_amendment_ops(
            fetch_rt_xml(amendment_id.removeprefix("ee/"), archive),
            amendment_id,
            target_title=base.title,
        )
        operation = next(
            item
            for item in operations
            if item.op_id == "ee-replace-section:15-7-ee/112032015001"
        )
        before_node_path = (("chapter", "2"), ("section", "15"))
        target_node = resolve(base.body, before_node_path)
        assert target_node is not None
        binding = EEExactSectionBinding(
            operation_target=operation.target,
            resolved_path=before_node_path,
            target_node=target_node,
        )
        elaborated = elaborate_ee_exact_section_replace(
            operation,
            binding,
            parse_section_payload=_parse_section_payload,
        )
        assert elaborated.value is not None, elaborated.residuals
        assert elaborated.value.payload.kind is IRNodeKind.SECTION

        production = apply_ee_ops_conserved(base, [operation])
        assert production.applied_ops
        expected = replace_at(base.body, before_node_path, elaborated.value.payload)
        assert production.statute.body == expected
    finally:
        archive.close()
