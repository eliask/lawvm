"""Frontend finding emitters for Finnish amendment replay.

Pure analysis functions that inspect a list of AmendmentOps and a johtolause
and return direct Finding records.  They have no side effects and do not read
or mutate replay state.

All emitted Finding kinds are registered in
``lawvm.core.observation_registry.FINDING_REGISTRY``.
"""

import re
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING

from lawvm.core.named_swallow import build_named_swallow_finding
from lawvm.core.phase_result import Finding
from lawvm.finland.op_provenance import representative_scope_tag
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ScopeResolutionSource,
    projection_scope_confidence,
)
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.johtolause import parse_clause, derive_features

if TYPE_CHECKING:
    from lawvm.finland.johtolause import ClauseParseResult

def _target_detail_for_unit_kind(
    target_unit_kind: str,
    *,
    target_norm: str = "",
    target_chapter: str = "",
) -> dict[str, object]:
    canonical_chapter = (
        canonical_structural_label("chapter", _norm_num_token(target_chapter))
        if target_chapter
        else ""
    )
    return {
        "target_unit_kind": target_unit_kind,
        "target_norm": target_norm,
        "target_chapter": canonical_chapter,
        **(
            {"target_chapter_surface": target_chapter}
            if canonical_chapter != target_chapter
            else {}
        ),
    }


def _target_detail_for_op(
    op: AmendmentOp,
    *,
    target_norm: str | None = None,
    target_chapter: str | None = None,
) -> dict[str, object]:
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_unit_kind = selector.major_kind()
    scoped_chapter = next(
        (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
        "",
    )
    return _target_detail_for_unit_kind(
        target_unit_kind,
        target_norm=(
            target_norm
            if target_norm is not None
            else (_norm_num_token(focus.label) if focus.label else "")
        ),
        target_chapter=(
            target_chapter
            if target_chapter is not None
            else (_norm_num_token(scoped_chapter) if scoped_chapter else "")
        ),
    )


def _selector_duplicate_key(
    op: AmendmentOp,
) -> tuple[str, str, str, int | None, str | None, str | None, str | None]:
    """Return the duplicate-observation key from the stored target selector."""
    selector = op.target_selector
    focus = selector.relative_path[0]
    paragraph_label = next(
        (segment.label for segment in selector.relative_path if segment.kind == "subsection"),
        None,
    )
    paragraph = int(paragraph_label) if paragraph_label is not None else None
    item = next(
        (segment.label for segment in selector.relative_path if segment.kind == "item"),
        None,
    )
    chapter = next(
        (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
        None,
    )
    return (
        op.op_type,
        selector.major_kind(),
        _norm_num_token(focus.label) if focus.label else "",
        paragraph,
        item,
        selector.special_raw,
        _norm_num_token(chapter) if chapter else None,
    )


def _duplicate_frontend_target_observations(
    ops: list[AmendmentOp],
    source_statute: str,
    *,
    stage: str = "frontend_ops",
) -> list[Finding]:
    """Emit frontend findings for exact duplicate extracted targets.

    These are not strict failures by themselves, but they are a strong signal
    that frontend extraction/supplement logic flattened the same target more
    than once. Keep the key exact: same action, address, and special target.
    """
    grouped: dict[
        tuple[str, str, str, int | None, str | None, str | None, str | None],
        list[AmendmentOp],
    ] = {}
    for op in ops:
        key = _selector_duplicate_key(op)
        grouped.setdefault(key, []).append(op)

    findings: list[Finding] = []
    for key, dupes in grouped.items():
        if len(dupes) < 2:
            continue
        op_type, target_kind, target_norm, paragraph, item, special, chapter = key
        target_detail = _target_detail_for_op(
            dupes[0],
            target_norm=target_norm,
            target_chapter=chapter or "",
        )
        findings.append(
            Finding(
                kind="PARSE.DUPLICATE_TARGET_OP",
                role="observation",
                stage=stage,
                source_statute=source_statute,
                detail={
                    **target_detail,
                    "op_type": op_type,
                    "target_paragraph": paragraph,
                    "target_item": item or "",
                    "target_special": special or "",
                    "duplicate_count": len(dupes),
                },
                blocking=False,
            )
        )
    return findings


def _semantic_collapse_move_or_renumber_observations(
    ops: list[AmendmentOp],
    johto: str,
    source_statute: str,
    *,
    parse_result: "ClauseParseResult | None" = None,
) -> list[Finding]:
    """Emit findings when typed renumber syntax collapses into plain operations.

    The coordinated same-label move family is now grammar-owned and has no
    raw-text observation fallback here. Its typed SIIRTAA operations and move
    destinations make the former duplicate-REPLACE collapse impossible on the
    production lane.
    """
    cleaned = re.sub(r"\s+", " ", johto or "").strip().lower()

    findings: list[Finding] = []

    if "numero" not in cleaned or "mainit" not in cleaned:
        return findings
    # §1.10 (no broad exception swallowing) + §2.6 (rule of three): the prior
    # ``except (...) raise; except Exception: return findings`` was an
    # independent re-invention of the named_swallow pattern. Now the swallow
    # path uses ``build_named_swallow_finding`` (the named_swallow primitive's
    # typed constructor) to append a typed Finding(kind=UNEXPECTED_PHASE_FAILURE)
    # to ``findings`` (the function's return value) with the offending
    # johtolause clause text embedded (truncated ~400 chars). The body keeps
    # the original try/except shape so ``result``/``parsed_ops``/``johto_features``
    # bindings stay in scope for the success path (the subsequent iteration over
    # ``parsed_ops`` requires that binding).
    try:
        result = parse_result if parse_result is not None else parse_clause(johto)
        parsed_ops = result.parsed_ops
        johto_features = derive_features(johto, parsed_ops)
    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    except Exception as exc:
        findings.append(
            build_named_swallow_finding(
                rule_id="fi_frontend_observations_derive_features",
                exception=exc,
                op_id=None,
                clause_text=(johto or "")[:400],
                jurisdiction="fi",
                source_artifact=source_statute,
            )
        )
        return findings
    if "renumber" not in johto_features or not ({"backref_singular", "backref_plural"} & set(johto_features)):
        return findings

    parsed_groups: dict[tuple[str, str, str], dict[str, int]] = {}
    for parsed in parsed_ops:
        if parsed.kind != "P" or not parsed.number:
            continue
        key = (
            _norm_num_token(parsed.part) if parsed.part else "",
            _norm_num_token(parsed.chapter) if parsed.chapter else "",
            _norm_num_token(parsed.number),
        )
        bucket = parsed_groups.setdefault(key, {"whole_count": 0, "scoped_count": 0})
        if parsed.momentti or parsed.item or parsed.special:
            bucket["scoped_count"] += 1
        else:
            bucket["whole_count"] += 1

    section_replace_ops: dict[tuple[str, str], list[AmendmentOp]] = {}
    for op in ops:
        selector = op.target_selector
        focus = selector.relative_path[0]
        if op.op_type != OpType.REPLACE or focus.kind != "section" or not focus.label:
            continue
        target_chapter = next(
            (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
            None,
        )
        key = (
            _norm_num_token(target_chapter) if target_chapter else "",
            _norm_num_token(focus.label),
        )
        section_replace_ops.setdefault(key, []).append(op)

    for (_part_norm, chapter_norm, section_norm), bucket in sorted(parsed_groups.items()):
        whole_count = int(bucket.get("whole_count", 0))
        scoped_count = int(bucket.get("scoped_count", 0))
        if whole_count == 0 or (scoped_count == 0 and whole_count < 2):
            continue
        resolved_chapter = chapter_norm
        matching_ops = (section_replace_ops[(chapter_norm, section_norm)] if (chapter_norm, section_norm) in section_replace_ops else [])
        if not matching_ops:
            matching_ops = (section_replace_ops[("", section_norm)] if ("", section_norm) in section_replace_ops else [])
        if not matching_ops and not chapter_norm:
            # When the parsed clause omitted an explicit chapter for a section
            # (e.g. "3 §:n" after a section scoped in a PART block), fall back
            # to any op matching the section under any chapter.  Use the chapter
            # from the matched op as the resolved chapter for the observation.
            for (op_ch, op_sec), op_list in section_replace_ops.items():
                if op_sec == section_norm and op_list:
                    matching_ops = op_list
                    resolved_chapter = op_ch
                    break
        if not matching_ops:
            continue
        findings.append(
            Finding(
                kind="PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                role="observation",
                stage="frontend_extraction",
                source_statute=source_statute,
                detail={
                    **_target_detail_for_unit_kind(
                        "section",
                        target_norm=section_norm,
                        target_chapter=resolved_chapter,
                    ),
                    "collapse_kind": "renumber_backref_clause",
                    "whole_section_replace_count": whole_count,
                    "scoped_replace_count": scoped_count,
                },
                blocking=False,
            )
        )
    return findings


def _destinationless_move_or_relabel_observations(
    ops: list[AmendmentOp],
    johto: str,
    source_statute: str,
) -> list[Finding]:
    """Emit findings when move/relabel semantics still leave bare renumber ops.

    This is the residual producer-side gap the constitution wants surfaced
    explicitly: the clause speaks in move/relabel terms, but frontend repairs
    still leave a destination-less RENUMBER instead of typed destination data.
    """
    cleaned = re.sub(r"\s+", " ", johto or "").strip().lower()
    if "siirretään" not in cleaned and "siirret" not in cleaned:
        return []

    findings: list[Finding] = []
    seen: set[tuple[str, str, str, int | None, str | None, str | None]] = set()
    for op in ops:
        if op.op_type != OpType.RENUMBER:
            continue
        if op.lo is None or op.lo.destination is not None:
            continue
        selector_key = _selector_duplicate_key(op)
        _, target_unit_kind, target_norm, paragraph, item, special, chapter = selector_key
        if not target_norm:
            continue
        key = (
            target_unit_kind,
            target_norm,
            chapter or "",
            paragraph,
            item,
            special,
        )
        if key in seen:
            continue
        findings.append(
            Finding(
                kind="PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                role="observation",
                stage="frontend_extraction",
                source_statute=source_statute,
                detail={
                    **_target_detail_for_op(op),
                    "collapse_kind": "destinationless_move_relabel",
                    "op_type": op.op_type,
                    "target_paragraph": paragraph,
                    "target_item": item or "",
                    "target_special": special or "",
                    "destination_missing": True,
                },
                blocking=False,
            )
        )
        seen.add(key)
    return findings


def _scope_anchor_dependence_observations(
    ops: list[AmendmentOp],
    source_statute: str,
) -> list[Finding]:
    """Emit frontend findings for scope/anchor-dependent target recovery.

    The typed Finland-local scope carrier is primary. Raw scope-provenance tags
    remain debug/compat evidence and are only used as a fallback witness source.
    """
    seen: set[tuple[str, str, str, str]] = set()
    findings: list[Finding] = []
    for op in ops:
        selector = op.target_selector
        focus = selector.relative_path[0]
        target_norm = _norm_num_token(focus.label) if focus.label else ""
        scoped_chapter = next(
            (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
            None,
        )
        target_chapter = _norm_num_token(scoped_chapter) if scoped_chapter else ""
        target_paragraph_label = next(
            (segment.label for segment in selector.relative_path if segment.kind == "subsection"),
            None,
        )
        target_paragraph = (
            int(target_paragraph_label) if target_paragraph_label is not None else None
        )
        target_item = next(
            (segment.label for segment in selector.relative_path if segment.kind == "item"),
            None,
        )
        target_special = selector.special_raw
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target_chapter or None,
        )
        if witness is None:
            continue
        if not witness.tag:
            # Order-free display fallback: when the typed scope carrier left its
            # ``tag`` empty, pick ONE deterministic representative scope tag from
            # the op's typed provenance set by a fixed precedence, instead of the
            # positional ``scope_provenance_tags[0]`` (which would depend on the
            # now order-free tag-bag ordering). Cosmetic only — the obs_kind is
            # decided below off ``witness.source``, not this tag.
            display_tag = representative_scope_tag(op.provenance)
            if display_tag is not None:
                witness = dc_replace(witness, tag=display_tag)
        if witness.source is ScopeResolutionSource.CARRY_FORWARD:
            obs_kind = "LOWER.SCOPE_CARRY_FORWARD"
        elif witness.source in {
            ScopeResolutionSource.PREAMBLE,
            ScopeResolutionSource.GROUPED_PART,
            ScopeResolutionSource.GROUPED_CHAPTER,
        }:
            obs_kind = "LOWER.CONTEXT_DEPENDENT_ANCHOR"
        elif witness.source is ScopeResolutionSource.EXPLICIT_CHUNK:
            obs_kind = "LOWER.EXPLICIT_CHUNK_SCOPE"
        elif witness.source is ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE:
            obs_kind = "LOWER.EXPLICIT_SCOPE_REWRITE"
        else:
            continue
        target_unit_kind = selector.major_kind()
        key = (obs_kind, target_unit_kind, target_norm, target_chapter)
        if key in seen:
            continue
        findings.append(
            Finding(
                kind=obs_kind,
                role="observation",
                stage="frontend_scope",
                source_statute=source_statute,
                detail={
                    **_target_detail_for_op(
                        op,
                        target_norm=target_norm,
                        target_chapter=target_chapter,
                    ),
                    "tag": witness.tag,
                    "scope_source": witness.source,
                    "scope_confidence": witness.confidence,
                    "op_type": op.op_type,
                    "target_paragraph": target_paragraph,
                    "target_item": target_item or "",
                    "target_special": target_special or "",
                },
                blocking=False,
            )
        )
        seen.add(key)
    return findings
