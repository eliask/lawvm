import json
import sys
from typing import Any, Literal

from lawvm.finland.amendment_selection import resolve_applicable_amendment_records as _resolve_applicable_amendment_records
from lawvm.finland.corpus import get_corpus, get_ground_truth_tree
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.tools._section_debug import render_node_text, resolve_section_key, score_text_pair
from lawvm.tools.section_keys import extract_ir_sections, extract_oracle_sections

def _keys_for_resolved_target(target_key: str, keys: Any) -> list[str]:
    """Return section keys that are the resolved target at another depth.

    ``part:1/chapter:2/section:12`` and ``chapter:2/section:12`` are the same
    section. ``chapter:1/section:12``, ``section:120``, and ``section:12a`` are
    not. A shorter key is kept only when that section leaf is unique, so a
    bare ``section:12`` does not stand in for one chapter while another
    chapter also has section 12.
    """
    target_parts = [part for part in target_key.split("/") if part]
    if not target_parts:
        return []
    leaf = target_parts[-1]
    leaf_count = 0
    matches: list[str] = []
    for key in keys:
        parts = [part for part in str(key).split("/") if part]
        if not parts:
            continue
        if parts[-1] == leaf:
            leaf_count += 1
        if parts == target_parts or (
            len(parts) > len(target_parts) and parts[-len(target_parts) :] == target_parts
        ):
            matches.append(str(key))
        elif len(parts) < len(target_parts) and target_parts[-len(parts) :] == parts:
            matches.append(str(key))
    if len(matches) != 1:
        return []
    only_parts = [part for part in matches[0].split("/") if part]
    target_chapters = [part for part in target_parts if part.startswith("chapter:")]
    only_chapters = [part for part in only_parts if part.startswith("chapter:")]
    # Dropping the named chapter is safe only when that section leaf is unique.
    if target_chapters != only_chapters and leaf_count != 1:
        return []
    return matches


def _section_text_from_sections(sections: Any, target_key: str) -> str:
    matches = _keys_for_resolved_target(target_key, sections)
    if len(matches) != 1:
        return ""
    return render_node_text(sections.get(matches[0]))


def _section_text_from_state(state: ReplayState, target_key: str) -> str:
    return _section_text_from_sections(extract_ir_sections(state.ir), target_key)


def build_bisect_bundle(
    statute_id: str,
    section: str,
    mode: Literal["official_consolidation", "legal_pit"],
    threshold: float,
    top: int,
    *,
    oracle_root: Any | None = None,
    corpus: Any | None = None,
) -> dict[str, Any]:
    if oracle_root is None:
        oracle_root = get_ground_truth_tree(statute_id)
    if oracle_root is None:
        raise SystemExit(f"no oracle for {statute_id}")
    oracle_sections = extract_oracle_sections(oracle_root)
    target_key = resolve_section_key(oracle_sections, section)
    oracle_text = render_node_text(oracle_sections[target_key])

    cs = corpus if corpus is not None else get_corpus()
    xml_bytes = cs.read_source(statute_id)
    if xml_bytes is None:
        raise SystemExit(f"statute not found in corpus: {statute_id}")

    ctx = StatuteContext.from_xml(xml_bytes, _fi_label_postprocessor)
    state = ReplayState(ir=ctx.base_ir)
    records, _, _ = _resolve_applicable_amendment_records(statute_id, mode)

    baseline_text = _section_text_from_state(state, target_key)
    baseline_score = score_text_pair(baseline_text, oracle_text)
    prev_score = baseline_score
    steps: list[dict[str, Any]] = []

    for index, record in enumerate(records, start=1):
        source_id = str(record["statute_id"])
        state = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=source_id,
                state=state,
                ctx=ctx,
                replay_mode=mode,
                parent_id=statute_id,
                explicit_outside_selected_family_compatibility=True,
            ),
        ).output
        current_text = _section_text_from_state(state, target_key)
        current_score = score_text_pair(current_text, oracle_text)
        steps.append(
            {
                "index": index,
                "source_id": source_id,
                "score_before": prev_score,
                "score_after": current_score,
                "delta": current_score - prev_score,
                "changed": current_text != baseline_text if index == 1 else current_text != steps[-1]["text_after"],
                "text_after": current_text,
            }
        )
        prev_score = current_score

    first_bad = next((step for step in steps if step["score_after"] < threshold), None)
    first_drop = next((step for step in steps if step["delta"] < 0), None)
    worst_drops = sorted((step for step in steps if step["delta"] < 0), key=lambda step: step["delta"])[:top]
    return {
        "statute_id": statute_id,
        "mode": mode,
        "section": target_key,
        "oracle_text": oracle_text,
        "baseline_score": baseline_score,
        "threshold": threshold,
        "first_bad_source": first_bad["source_id"] if first_bad else "",
        "first_drop_source": first_drop["source_id"] if first_drop else "",
        "worst_drops": [
            {
                "index": step["index"],
                "source_id": step["source_id"],
                "score_before": step["score_before"],
                "score_after": step["score_after"],
                "delta": step["delta"],
            }
            for step in worst_drops
        ],
        "steps": [
            {
                "index": step["index"],
                "source_id": step["source_id"],
                "score_before": step["score_before"],
                "score_after": step["score_after"],
                "delta": step["delta"],
            }
            for step in steps
        ],
    }


def build_bisect_bundles_batch(
    statute_id: str,
    sections: list[str],
    mode: Literal["official_consolidation", "legal_pit"],
    threshold: float,
    top: int,
    *,
    oracle_root: Any | None = None,
    corpus: Any | None = None,
) -> dict[str, dict[str, Any]]:
    """Bisect multiple sections with a single replay pass.

    Returns {section_key: bisect_bundle} for each requested section.
    O(A) instead of O(S × A) where S=sections, A=amendments.
    """
    if not sections:
        return {}
    if oracle_root is None:
        oracle_root = get_ground_truth_tree(statute_id)
    if oracle_root is None:
        raise SystemExit(f"no oracle for {statute_id}")
    oracle_sections = extract_oracle_sections(oracle_root)

    # Resolve all target keys and oracle texts upfront
    targets: dict[str, str] = {}  # key -> oracle_text
    for section in sections:
        try:
            target_key = resolve_section_key(oracle_sections, section)
        except (ValueError, KeyError):
            continue
        targets[target_key] = render_node_text(oracle_sections[target_key])

    if not targets:
        return {}

    cs = corpus if corpus is not None else get_corpus()
    xml_bytes = cs.read_source(statute_id)
    if xml_bytes is None:
        raise SystemExit(f"statute not found in corpus: {statute_id}")

    ctx = StatuteContext.from_xml(xml_bytes, _fi_label_postprocessor)
    state = ReplayState(ir=ctx.base_ir)
    records, _, _ = _resolve_applicable_amendment_records(statute_id, mode)

    def _section_text_from_ir_sections(ir_sections: dict[str, Any], target_key: str) -> str:
        """Look up section text from a pre-extracted IR sections dict.

        The oracle key may name a leading part the replay key does not. The
        match keeps that chapter and section, and it does not take section 120.
        """
        return _section_text_from_sections(ir_sections, target_key)

    # Initialize per-section tracking — extract IR sections once for baseline
    baseline_ir_sections = extract_ir_sections(state.ir)
    per_section: dict[str, dict[str, Any]] = {}
    for key, oracle_text in targets.items():
        baseline_text = _section_text_from_ir_sections(baseline_ir_sections, key)
        baseline_score = score_text_pair(baseline_text, oracle_text)
        per_section[key] = {
            "oracle_text": oracle_text,
            "baseline_score": baseline_score,
            "prev_score": baseline_score,
            "prev_text": baseline_text,
            "steps": [],
        }

    # Single replay pass — extract IR sections once per amendment, score all sections
    for index, record in enumerate(records, start=1):
        source_id = str(record["statute_id"])
        state = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=source_id,
                state=state,
                ctx=ctx,
                replay_mode=mode,
                parent_id=statute_id,
                explicit_outside_selected_family_compatibility=True,
            ),
        ).output
        # Extract once per amendment step instead of once per (amendment, section) pair.
        # This avoids O(S × A) calls to extract_ir_sections (which traverses the full IR
        # tree each time) — critical for statutes with many sections and many amendments.
        step_ir_sections = extract_ir_sections(state.ir)
        for key, tracker in per_section.items():
            current_text = _section_text_from_ir_sections(step_ir_sections, key)
            current_score = score_text_pair(current_text, tracker["oracle_text"])
            tracker["steps"].append({
                "index": index,
                "source_id": source_id,
                "score_before": tracker["prev_score"],
                "score_after": current_score,
                "delta": current_score - tracker["prev_score"],
                "changed": current_text != tracker["prev_text"],
            })
            tracker["prev_score"] = current_score
            tracker["prev_text"] = current_text

    # Build output bundles
    result: dict[str, dict[str, Any]] = {}
    for key, tracker in per_section.items():
        steps = tracker["steps"]
        first_bad = next((s for s in steps if s["score_after"] < threshold), None)
        first_drop = next((s for s in steps if s["delta"] < 0), None)
        worst_drops = sorted((s for s in steps if s["delta"] < 0), key=lambda s: s["delta"])[:top]
        result[key] = {
            "statute_id": statute_id,
            "mode": mode,
            "section": key,
            "oracle_text": tracker["oracle_text"],
            "baseline_score": tracker["baseline_score"],
            "threshold": threshold,
            "first_bad_source": first_bad["source_id"] if first_bad else "",
            "first_drop_source": first_drop["source_id"] if first_drop else "",
            "worst_drops": [
                {
                    "index": s["index"],
                    "source_id": s["source_id"],
                    "score_before": s["score_before"],
                    "score_after": s["score_after"],
                    "delta": s["delta"],
                }
                for s in worst_drops
            ],
            "steps": [
                {
                    "index": s["index"],
                    "source_id": s["source_id"],
                    "score_before": s["score_before"],
                    "score_after": s["score_after"],
                    "delta": s["delta"],
                }
                for s in steps
            ],
        }
    return result


def _format_text(bundle: dict[str, Any], verbose: bool) -> str:
    lines = [
        f"Statute       : {bundle['statute_id']}",
        f"Mode          : {bundle['mode']}",
        f"Section       : {bundle['section']}",
        f"Baseline score: {bundle['baseline_score']:.1%}",
        f"Threshold     : {bundle['threshold']:.1%}",
        f"First drop    : {bundle.get('first_drop_source') or '(none)'}",
        f"First bad     : {bundle['first_bad_source'] or '(none)'}",
        "",
    ]
    if bundle.get("worst_drops"):
        lines.append("Worst drops:")
        for step in bundle["worst_drops"]:
            lines.append(
                f"  [{step['index']}] {step['source_id']}: "
                f"{step['score_before']:.1%} -> {step['score_after']:.1%} ({step['delta']:+.1%})"
            )
        lines.append("")
    if verbose:
        lines.append("All steps:")
        for step in bundle["steps"]:
            lines.append(
                f"  [{step['index']}] {step['source_id']}: "
                f"{step['score_before']:.1%} -> {step['score_after']:.1%} ({step['delta']:+.1%})"
            )
    return "\n".join(lines).rstrip()


def main(args) -> None:
    try:
        _mode: Literal["official_consolidation", "legal_pit"] = getattr(args, "mode", "legal_pit")
        bundle = build_bisect_bundle(
            statute_id=args.statute_id,
            section=args.section,
            mode=_mode,
            threshold=getattr(args, "threshold", 0.9999),
            top=getattr(args, "top", 5),
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    if getattr(args, "json", False):
        print(json.dumps(bundle, ensure_ascii=False, indent=2))
        return
    print(_format_text(bundle, verbose=getattr(args, "verbose", False)))
