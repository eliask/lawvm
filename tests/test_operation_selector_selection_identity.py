"""Explicit text-selector selection is part of operation identity.

``selection is None`` keeps the historical selector bytes. Core does not map
the legacy occurrence integer onto Each, First, Last, or Nth. The projection
does not authorize a text patch.
"""

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
)
from lawvm.core.operation_calculus import (
    SELECTOR_LEGACY_SELECTION_ABSENT_RULE_ID,
    _selector_projection,
    project_operation_identity,
    project_operation_identity_population,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_legal_operation_projection,
)
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.finland.fallback_op_ids import intrinsic_operation_id_v1
from lawvm.uk_legislation.amendment_program import _operation_key, _selector_payload

_LEGACY_PATCH_EFFECT = "sha256:7abd64c8feb5f52c89cb89dc2783ff5389e70ff5555a3cea3bdf2f95137daa6c"
_LEGACY_PATCH_PRODUCER = "sha256:d35ede68fd09f826cfd3319b6aa75bd2bc8b53ccd8b0155ba808634fe444f23f"
_LEGACY_SPLIT_EFFECT = "sha256:a32242f9c59124baea614f4b395ef83684be0f08ed860e85093e8dc32c71d78a"
_LEGACY_SPLIT_PRODUCER = "sha256:49b820245ef18abe4846c1153b60d152761073e64ddb47f6e9ecbcb21d4fd27d"


def _source() -> OperationSource:
    clause = "replace the word"
    return OperationSource(
        statute_id="act/2025",
        effective="2025-01-01",
        raw_text=clause,
        source_anchor=compute_source_anchor(
            source_artifact_id="act/2025.xml",
            raw_bytes=clause.encode(),
            clause_text=clause,
        ),
    )


def _payload() -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="1", text="same")


def _target() -> LegalAddress:
    return LegalAddress(path=(("section", "1"),))


def _selector(
    selection: TextOccurrenceSelection | None,
    *,
    match_text: str = "old",
    occurrence: int = 0,
) -> TextSelector:
    return TextSelector(
        match_text=match_text,
        occurrence=occurrence,
        selection=selection,
    )


def _patch(selection: TextOccurrenceSelection | None) -> LegalOperation:
    return LegalOperation(
        op_id="op",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=_target(),
        payload=_payload(),
        source=_source(),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=_selector(selection),
            replacement="new",
        ),
    )


def _split(
    selection: TextOccurrenceSelection | None,
    *,
    child_selection: TextOccurrenceSelection | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id="op",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=_target(),
        payload=_payload(),
        source=_source(),
        text_split=TextSplitSpec(
            prefix_selector=_selector(selection),
            children=(
                TextSplitChildSpec(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    end_selector=_selector(
                        child_selection,
                        match_text="end",
                    ),
                ),
                TextSplitChildSpec(kind=IRNodeKind.SUBSECTION, label="2"),
            ),
            source_rule_id="core.selector.selection.identity",
        ),
    )


def _effect_and_producer(operation: LegalOperation) -> tuple[str, str]:
    identity = project_operation_identity(operation)
    population = project_operation_identity_population((operation,))
    assert identity.replay_authorized is False
    assert population.replay_authorized is False
    assert identity.residuals == ()
    return (
        identity.effect_id,
        population.rows[0].producer_identity.producer_occurrence_root,
    )


def test_legacy_absent_selection_keeps_selector_bytes_and_occurrence_zero() -> None:
    assert SELECTOR_LEGACY_SELECTION_ABSENT_RULE_ID == ("core.operation_identity.selector_legacy_selection_absent.v1")
    default = TextSelector(match_text="old")
    explicit_absent = _selector(None)
    terminal_integer = TextSelector(match_text="old", occurrence=-1)
    assert default.occurrence == 0
    assert default.selection is None
    for selector in (default, explicit_absent, terminal_integer):
        projected = _selector_projection(selector)
        assert "selection" not in projected
        assert projected["occurrence"] == selector.occurrence
        assert projected["occurrence_mode"] == "Auto"
    assert _selector_projection(default) == _selector_projection(explicit_absent)
    assert _selector_projection(terminal_integer)["occurrence"] == -1


def test_each_and_last_change_patch_and_split_identities() -> None:
    legacy_patch = _effect_and_producer(_patch(None))
    each_patch = _effect_and_producer(_patch(TextOccurrenceSelection.EACH))
    last_patch = _effect_and_producer(_patch(TextOccurrenceSelection.LAST))
    assert legacy_patch == (_LEGACY_PATCH_EFFECT, _LEGACY_PATCH_PRODUCER)
    assert each_patch[0] != last_patch[0]
    assert each_patch[1] != last_patch[1]
    assert each_patch != legacy_patch
    assert last_patch != legacy_patch
    assert _effect_and_producer(_patch(TextOccurrenceSelection.EACH)) == each_patch

    legacy_split = _effect_and_producer(_split(None))
    each_split = _effect_and_producer(_split(TextOccurrenceSelection.EACH))
    last_split = _effect_and_producer(_split(TextOccurrenceSelection.LAST))
    assert legacy_split == (_LEGACY_SPLIT_EFFECT, _LEGACY_SPLIT_PRODUCER)
    assert each_split[0] != last_split[0]
    assert each_split[1] != last_split[1]
    assert each_split != legacy_split
    assert last_split != legacy_split

    child_each = _effect_and_producer(_split(None, child_selection=TextOccurrenceSelection.EACH))
    child_last = _effect_and_producer(_split(None, child_selection=TextOccurrenceSelection.LAST))
    assert child_each != child_last
    assert child_each != legacy_split
    assert child_last != legacy_split


def test_other_semantic_identity_serializers_distinguish_selection() -> None:
    each = _patch(TextOccurrenceSelection.EACH)
    last = _patch(TextOccurrenceSelection.LAST)
    absent = _patch(None)
    assert each.text_patch is not None and last.text_patch is not None
    assert absent.text_patch is not None
    each_selector = _selector_payload(each.text_patch.selector)
    last_selector = _selector_payload(last.text_patch.selector)
    absent_selector = _selector_payload(absent.text_patch.selector)
    assert each_selector is not None and last_selector is not None
    assert absent_selector is not None
    assert each_selector["selection"] == "each"
    assert last_selector["selection"] == "last"
    assert "selection" not in absent_selector
    assert absent_selector["occurrence"] == 0
    assert _operation_key(each) != _operation_key(last)
    assert _operation_key(absent) == _operation_key(_patch(None))

    each_closed = closed_legal_operation_projection(each)
    last_closed = closed_legal_operation_projection(last)
    absent_closed = closed_legal_operation_projection(absent)
    assert each_closed != last_closed
    each_patch = each_closed["text_patch"]
    absent_patch = absent_closed["text_patch"]
    assert isinstance(each_patch, dict) and isinstance(absent_patch, dict)
    assert each_patch["selector"]["selection"] == "each"
    assert "selection" not in absent_patch["selector"]

    witness = ParseWitness(rule_id="test.selector", source_span=(0, 1))
    each_fi = intrinsic_operation_id_v1(
        LegalOperation(
            op_id=each.op_id,
            sequence=each.sequence,
            action=each.action,
            target=each.target,
            payload=each.payload,
            source=each.source,
            text_patch=each.text_patch,
            parse_witness=witness,
        ),
        source_statute="act/2025",
    )
    last_fi = intrinsic_operation_id_v1(
        LegalOperation(
            op_id=last.op_id,
            sequence=last.sequence,
            action=last.action,
            target=last.target,
            payload=last.payload,
            source=last.source,
            text_patch=last.text_patch,
            parse_witness=witness,
        ),
        source_statute="act/2025",
    )
    absent_fi = intrinsic_operation_id_v1(
        LegalOperation(
            op_id=absent.op_id,
            sequence=absent.sequence,
            action=absent.action,
            target=absent.target,
            payload=absent.payload,
            source=absent.source,
            text_patch=absent.text_patch,
            parse_witness=witness,
        ),
        source_statute="act/2025",
    )
    assert each_fi != last_fi
    assert absent_fi != each_fi
    assert absent_fi.startswith("fi-op:v1:sha256:")
