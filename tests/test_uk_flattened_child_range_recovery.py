"""Source-owned recovery for flat UK subsection child ranges.

The recovery is intentionally narrow: source must name the exact section and
subsection, the payload must be a labelled structural child, and the live
section text must contain one exact quoted range preimage.  A missing preimage
is a retained source-chain residual, never permission to synthesize a parent.
"""

from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.mutation_accounting import check_mutation_accounting
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.uk_amendment_replay import replay_uk_ops
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.source_fragment_context import (
    UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID,
)
from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]

def _marker(*, start: str = "twenty years") -> dict[str, str]:
    return {
        "source_recovery_rule_id": UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID,
        "source_parent_id": "schedule-19-paragraph-11-1",
        "source_parent_instruction": (
            "In subsection (1) of section 36 for the words from "
            "\u201ctwenty years\u201d to the end there shall be substituted the words\u2014"
        ),
        "source_parent_section_label": "36",
        "source_parent_subsection_label": "1",
        "source_parent_range_start": start,
        "source_parent_range_end": "END",
        "payload_shape": "flat_numbered_rows_text",
        "eId": "section-36-1-a",
    }


def _op(
    *, host_text: str, marker: dict[str, str] | None = None
) -> tuple[UKReplayExecutor, list[CompileAdjudication]]:
    statute = IRStatute(
        statute_id="ukpga/test/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="36",
                    text=host_text,
                    children=(IRNode(kind=IRNodeKind.HEADING, text="Heading"),),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(
        LegalOperation(
            op_id="uk-test-flattened-child-range",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("section", "36"),
                    ("subsection", "1"),
                    ("paragraph", "a"),
                )
            ),
            payload=IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="a",
                text="replacement paragraph",
                attrs=marker or _marker(),
            ),
            source=OperationSource(statute_id="ukpga/source/1"),
        )
    )
    return executor, adjudications


def _synthetic_statute(host_text: str) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/test/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="36",
                    text=host_text,
                    children=(IRNode(kind=IRNodeKind.HEADING, text="Heading"),),
                ),
            ),
        ),
    )


def _replacement_op(marker: dict[str, str] | None = None) -> LegalOperation:
    return LegalOperation(
        op_id="uk-test-flattened-child-range-pipeline",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "36"),
                ("subsection", "1"),
                ("paragraph", "a"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="a",
            text="replacement paragraph",
            attrs=marker or _marker(),
        ),
        source=OperationSource(statute_id="ukpga/source/1"),
    )


def test_flattened_child_range_recovery_runs_through_replay_seam() -> None:
    """The source-owned recovery must be live on the production replay path."""
    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    replayed = replay_uk_ops(
        _synthetic_statute("Prefix text twenty years legacy tail."),
        [_replacement_op()],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    section = replayed.body.children[0]
    assert section.text == ""
    subsection = section.children[1]
    assert subsection.kind is IRNodeKind.SUBSECTION
    assert subsection.label == "1"
    assert subsection.text == "Prefix text"
    assert [(child.kind, child.label) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a")
    ]
    assert sum(
        item.kind == "uk_replay_source_parent_flattened_child_range_recovered"
        for item in adjudications
    ) == 1
    assert len(mutation_events) == 1
    assert not any(
        row.startswith("REPLAY_UNKNOWN_MUTATION_OUTCOME")
        for row in check_mutation_accounting(mutation_events)
    )
    assert not any(
        item.kind == "uk_replay_missing_parent_grandparent_present_gap"
        for item in adjudications
    )


def test_flattened_child_range_recovery_requires_one_exact_preimage() -> None:
    executor, adjudications = _op(host_text="Prefix text twenty years legacy tail.")

    section = executor.statute.body.children[0]
    assert section.text == ""
    subsection = section.children[1]
    assert subsection.kind is IRNodeKind.SUBSECTION
    assert subsection.label == "1"
    assert subsection.text == "Prefix text"
    assert [(child.kind, child.label, child.text) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a", "replacement paragraph")
    ]
    recovered = [
        item
        for item in adjudications
        if item.kind == "uk_replay_source_parent_flattened_child_range_recovered"
    ]
    assert len(recovered) == 1
    assert recovered[0].detail["strict_disposition"] == "block"
    assert recovered[0].detail["source_range_start"] == "twenty years"


def test_flattened_child_range_recovery_withholds_ambiguous_preimage() -> None:
    executor, adjudications = _op(
        host_text="Prefix twenty years first; another twenty years second."
    )

    section = executor.statute.body.children[0]
    assert section.text == "Prefix twenty years first; another twenty years second."
    assert all(
        item.kind != "uk_replay_source_parent_flattened_child_range_recovered"
        for item in adjudications
    )
    assert any(
        item.kind == "uk_replay_missing_parent_grandparent_present_gap"
        and item.detail["strict_disposition"] == "block"
        for item in adjudications
    )


def test_real_finance_1994_marker_does_not_override_missing_source_chain() -> None:
    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(
            row
            for row in effects
            if row.effect_id == "key-3e861b0d876f124975c187fa97b8ac39"
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering: list[dict[str, object]] = []
        ops = compile_effect_to_ir_ops(
            effect,
            selection.extracted_el,
            payload_extracted_el=selection.payload_element,
            lowering_rejections_out=lowering,
            source_root=selection.source_context.root,
            source_authority_layer=selection.source_context.authority_layer,
        )
        assert len(ops) == 2
        assert all(
            op.payload is not None
            and op.payload.attrs["source_recovery_rule_id"]
            == UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID
            for op in ops
        )
        assert any(
            row.get("rule_id") == UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID
            for row in lowering
        )

        xml_bytes = archive.get(
            "https://www.legislation.gov.uk/ukpga/1970/9/enacted/data.xml"
        )
        assert xml_bytes is not None
        base = parse_uk_statute_ir_bytes(
            xml_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="archive://ukpga/1970/9/enacted/data.xml",
        )
        adjudications: list[CompileAdjudication] = []
        executor = UKReplayExecutor(base, adjudications_out=adjudications)
        for op in ops:
            executor.apply_op(op)
        def find_section(node: IRNode) -> IRNode | None:
            if node.kind is IRNodeKind.SECTION and node.label == "36":
                return node
            for child in node.children:
                found = find_section(child)
                if found is not None:
                    return found
            return None

        section = find_section(executor.statute.body)
        assert section is not None
        assert "twenty years" not in section.text
        assert not any(
            item.kind == "uk_replay_source_parent_flattened_child_range_recovered"
            for item in adjudications
        )
        assert sum(
            item.kind == "uk_replay_missing_parent_grandparent_present_gap"
            for item in adjudications
        ) == 2
        evict_source_root_caches(selection.source_context.root)
