"""Finland structural section comparison for attribution and review surfaces."""
import warnings
from dataclasses import dataclass
from typing import Any, Literal

from lxml import etree

from lawvm.finland.ctsf_fi_rules import fi_printed_ordinal_wording
from lawvm.semantic.model import SemanticDiffEvent, SemanticStructureNode
from lawvm.corpus_store import CorpusStore
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.statute import ReplayResult

warnings.filterwarnings("ignore", message=".*out-of-order.*")
warnings.filterwarnings("ignore", message=".*duplicate.*label.*")

@dataclass(frozen=True, slots=True)
class StructuralSectionComparison:
    """Typed live comparison for one canonical section key.

    ``support`` remains the compatibility projection consumed by the viewer and
    review UI.  The semantic nodes and events are carried separately so an
    evidence exporter does not have to reconstruct legal structure from that
    lossier JSON projection.  This object is observational only: it contains no
    execution-authorized operation or replay capability.
    """

    key: str
    replay: SemanticStructureNode | None
    oracle: SemanticStructureNode | None
    events: tuple[SemanticDiffEvent, ...]
    diff_kind: str
    diff_summary: str
    support: dict[str, Any]
    exact_text_relayout: bool = False
    amb_alternate_match: bool = False
    amb_witness: str | None = None
    seg_displacement_match: bool = False


def _selector_from_mode(selector_mode: str):
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector

    if selector_mode == "bench_comparable":
        return ConsolidatedArtifactSelector.bench_comparable()
    if selector_mode == "latest_cached_editorial":
        return ConsolidatedArtifactSelector.latest_cached_editorial()
    raise ValueError(f"unsupported oracle selector mode for structural review: {selector_mode}")

def is_oracle_content_absent(oracle_root: etree._Element | None) -> bool:
    """Return True if the oracle XML marks this statute as contentAbsent.

    Checks for an hcontainer element with name="contentAbsent" anywhere in
    the parsed lxml element tree.
    """
    if oracle_root is None:
        return False
    if not isinstance(oracle_root, etree._Element):
        raise TypeError("oracle content-absence input must be an etree element or None")
    for elem in oracle_root.iter():
        if elem.get("name") == "contentAbsent":
            return True
    return False


def compute_statute_section_comparisons(
    statute_id: str,
    *,
    corpus: CorpusStore | None = None,
    mode: str = "official_consolidation",
    oracle_selector_mode: str = "bench_comparable",
    oracle_selector: ConsolidatedArtifactSelector | None = None,
    as_of: str | None = None,
    replay_master: ReplayResult | None = None,
    support_mode: Literal["full", "diff_only"] = "full",
    lang: str = "fin",
) -> tuple[dict[str, StructuralSectionComparison], bool]:
    """Compute typed per-section semantic comparisons for one statute.

    Performs replay + oracle parse, extracts and reconciles section maps, and
    calls ``build_semantic_support()`` for each section.

    Returns ``(sections, oracle_content_absent)`` where:
    - ``sections`` is a ``dict[section_key, StructuralSectionComparison]`` (may
      be empty).
    - ``oracle_content_absent`` is True when the oracle XML carries the
      ``contentAbsent`` marker, meaning LawVM cannot replay the statute.

    Pass ``replay_master`` to reuse an already-replayed master (avoids a second
    replay call when the caller has already replayed the statute, e.g. bench).

    ``oracle_selector`` threads an EXPLICIT
    :class:`~lawvm.finland.consolidated_artifacts.ConsolidatedArtifactSelector`
    for both the replay's oracle observation and the oracle fetch. It is
    additive: when ``None`` (the default), the selector is resolved from
    ``oracle_selector_mode`` exactly as before, so every existing caller is
    byte-identical. The all-historical-PIT bench mode passes an
    ``exact_embedded_version(version_tag)`` selector here to score against one
    specific published consolidation snapshot rather than the bench-comparable
    latest.

    ``as_of`` is the ISO date cutoff threaded into the replay request (only
    meaningful when ``replay_master`` is not supplied and ``mode == 'legal_pit'``).
    Additive: ``None``/empty leaves the request's ``as_of`` empty, preserving
    existing behaviour.
    """
    from lawvm.finland.corpus import get_corpus, get_ground_truth_tree
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.language import FinlandExpressionLanguage
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.semantic.contracts import (
        build_semantic_diff_support,
        build_semantic_support,
    )
    from lawvm.semantic.structure import (
        semantic_structure_from_ir,
        semantic_structure_from_oracle,
    )
    from lawvm.finland.section_keys import (
        extract_ir_sections,
        extract_oracle_section_alternates,
        extract_oracle_sections,
        oracle_amb_alternate_match,
        reconcile_unique_unscoped_aliases,
    )
    from lawvm.finland.oracle_comparison import is_segmentation_displacement_neutralized
    from lawvm.finland.replay_request import ReplayXmlRequest, call_replay_xml
    from typing import cast

    if corpus is None:
        corpus = get_corpus()

    resolved_selector = (
        oracle_selector
        if oracle_selector is not None
        else _selector_from_mode(oracle_selector_mode)
    )

    if lang == "sv":
        import importlib

        # Swedish editorial wording belongs to the Swedish frontend.  Register
        # it before projecting the oracle; the shared projector only dispatches
        # by the explicit jurisdiction key.
        importlib.import_module("lawvm.sweden.inline_repeal_stub")
        expression_lane = FinlandExpressionLane.fi_johtolause_payload_body(
            payload_language=FinlandExpressionLanguage.SV
        )
    elif lang in {"fi", "fin"}:
        expression_lane = None
    else:
        raise ValueError(f"unsupported Finland structural-review language {lang!r}")

    if replay_master is None:
        replay_master = call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=statute_id,
                mode=cast(Literal["official_consolidation", "legal_pit"], mode),
                as_of=as_of or "",
                quiet=True,
                corpus=corpus,
                oracle_selector=resolved_selector,
                expression_lane=expression_lane,
            ),
        )
    if not isinstance(replay_master, ReplayResult):
        raise TypeError("replay_master must be a ReplayResult or None")
    oracle_root = get_ground_truth_tree(
        statute_id,
        corpus=corpus,
        selector=resolved_selector,
        lang=lang,
    )

    if is_oracle_content_absent(oracle_root):
        return {}, True

    replay_sections = extract_ir_sections(replay_master.materialized_state.ir)
    oracle_sections = extract_oracle_sections(oracle_root) if oracle_root is not None else {}
    oracle_alternates = (
        extract_oracle_section_alternates(oracle_root) if oracle_root is not None else {}
    )
    replay_sections, oracle_sections = reconcile_unique_unscoped_aliases(
        replay_sections, oracle_sections,
    )

    # amb cleaners: must match the bench's chosen-candidate comparison cleaners so
    # "matches an alternate" means exactly "would have been a text match against
    # that version". Lazy import avoids a module-load cycle (bench imports this).
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.comparison_cleaners import clean_comparison_text as _clean, clean_oracle_section_text as _clean_oracle_section_text

    sections: dict[str, StructuralSectionComparison] = {}
    for key in sorted(set(replay_sections) | set(oracle_sections)):
        replay_node = replay_sections.get(key)
        oracle_node = oracle_sections.get(key)
        replay_sem = semantic_structure_from_ir(replay_node) if replay_node is not None else None
        oracle_sem = (
            semantic_structure_from_oracle(
                oracle_node,
                jurisdiction="sv" if lang == "sv" else "fi",
            )
            if oracle_node is not None
            else None
        )
        if support_mode == "full":
            item = build_semantic_support(replay_sem, oracle_sem, ordinal_reader=fi_printed_ordinal_wording)
        elif support_mode == "diff_only":
            item = build_semantic_diff_support(replay_sem, oracle_sem, ordinal_reader=fi_printed_ordinal_wording)
        else:
            raise ValueError(f"unsupported structural diff support mode: {support_mode}")
        if item:
            # A bilingual source payload can be text-identical while the
            # keeper's consolidation repartitions it across sibling
            # subsections/items (for example, a sentence moved from item 5 to
            # the next subsection).  Preserve this as comparison evidence so
            # the benchmark does not charge a legal-state defect for a pure
            # segmentation/relayout difference.  The check is deliberately
            # whole-section and text-only; it never authorizes a replay write.
            sd_for_relayout = item.get("semantic_diff")
            if (
                isinstance(sd_for_relayout, dict)
                and (sd_for_relayout.get("structural") or sd_for_relayout.get("label"))
                and replay_node is not None
                and oracle_node is not None
            ):
                from lawvm.core.ir_helpers import irnode_to_text
                from lawvm.xml_ingest import xml_element_to_text

                replay_text = " ".join(irnode_to_text(replay_node).split())
                oracle_text = " ".join(xml_element_to_text(oracle_node).split())
                if (
                    replay_text
                    and oracle_text
                    and _clean_oracle_section_text(replay_text, lang=lang)
                    == _clean_oracle_section_text(oracle_text, lang=lang)
                ):
                    sd_for_relayout["exact_text_relayout"] = True
            # amb verdict: replay matched a genuine-but-not-chosen oracle version
            # of this exact slot -> stash so _structural_sim /
            # bench_penalized_section_keys forgive it IDENTICALLY to
            # _semantic_section_score (the "exact set the bench scores" contract).
            amb_witness = (
                oracle_amb_alternate_match(
                    key,
                    _clean(irnode_to_text(replay_node)),
                    oracle_alternates.get(key),
                    _clean_oracle_section_text,
                )
                if replay_node is not None
                else None
            )
            if amb_witness is not None:
                item["amb_alternate_match"] = True
                item["amb_witness"] = amb_witness
            else:
                # Segmentation-displacement neutralizer (amb-style): the same
                # provision text surfaces as both a unit_missing_left and a
                # unit_missing_right in this section -> a unit displaced to a
                # different tree position, zero information loss. Stash the verdict
                # so bench_penalized_section_keys forgives it IDENTICALLY to the
                # headline _semantic_section_score path ("exact set the bench
                # scores" contract). Only the amb-not-matched branch reaches here,
                # mirroring the bench ordering (amb is tried first).
                sd_payload = item.get("semantic_diff")
                if isinstance(sd_payload, dict):
                    sd_events = (
                        sd_payload["events"] if "events" in sd_payload else []
                    )
                    if isinstance(sd_events, list) and is_segmentation_displacement_neutralized(
                        sd_payload, sd_events
                    ):
                        item["seg_displacement_match"] = True
            from lawvm.semantic.diff import semantic_diff, semantic_diff_events

            diff_result = semantic_diff(replay_sem, oracle_sem, ordinal_reader=fi_printed_ordinal_wording)
            semantic_diff_payload = (
                item["semantic_diff"] if "semantic_diff" in item else None
            )
            sections[key] = StructuralSectionComparison(
                key=key,
                replay=replay_sem,
                oracle=oracle_sem,
                events=semantic_diff_events(replay_sem, oracle_sem, ordinal_reader=fi_printed_ordinal_wording),
                diff_kind=diff_result.kind,
                diff_summary=diff_result.summary,
                support=item,
                exact_text_relayout=bool(
                    semantic_diff_payload["exact_text_relayout"]
                    if isinstance(semantic_diff_payload, dict)
                    and "exact_text_relayout" in semantic_diff_payload
                    else False
                ),
                amb_alternate_match=bool(item.get("amb_alternate_match")),
                amb_witness=item.get("amb_witness")
                if isinstance(item.get("amb_witness"), str)
                else None,
                seg_displacement_match=bool(item.get("seg_displacement_match")),
            )

    return sections, False
