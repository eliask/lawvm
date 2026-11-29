"""Finnish amendment normalization, title repeal and body recovery."""

import re
from dataclasses import dataclass
from typing import cast

import lxml.etree as etree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
)
from lawvm.finland.references.lemma_gate import head_case_forms
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_part_target,
    fi_section_target,
)

# ---------------------------------------------------------------------------
# Compiled regex patterns (module-level constants)
# Note: Only static patterns are pre-compiled. Patterns with dynamic components
# (e.g., re.escape(var), f-strings, etc.) remain as bare calls for clarity.
# ---------------------------------------------------------------------------

_RE_WHITESPACE = compile_classifier_regex(
    r"\s+",
    classifier_id="fi.normalize.whitespace",
    enable_prefilter=False,
)
_RE_PARENS_STATUTE_REF = compile_classifier_regex(
    r"\(\s*(\d+)\s*/\s*(\d{2,4})\s*\)",
    classifier_id="fi.normalize.parens_statute_ref",
    enable_prefilter=False,
)
_RE_SECTION_SIGN = re.compile(r"\b\d+\s*[a-z]?\s*§")
_RE_NUMBERED_LIST = compile_classifier_regex(
    r"\b\d+\)\s",
    classifier_id="fi.normalize.numbered_list",
    enable_prefilter=True,
)
_RE_LUU_OR_OSA = compile_classifier_regex(
    r"\b(?:luku|osa)\b",
    classifier_id="fi.normalize.luu_or_osa",
    enable_prefilter=True,
)
_RE_MUUTOS_VERBS = compile_classifier_regex(
    r"\b(muutetaan|lisätään|korvataan|otetaan)\b",
    classifier_id="fi.normalize.muutos_verbs",
    enable_prefilter=True,
)

# Sub-provision unit alternation for the omnibus-repeal fallback discriminator
# (``§:n kohta/momentti ...``). The ``kohta`` (NOM/GEN) and ``momentti`` (NOM/GEN)
# case forms are GENERATED from the M1 morphology engine (paradigm inversion)
# rather than hand-enumerated, so this lane shares the single source of
# inflection truth with the reference lanes. ``johdantokappale`` is a fixed
# nominative compound (no case enumeration), kept as an explicit literal.
# The generated set reproduces the prior hand-written alternation byte-for-byte
# (``kohta|kohdan|momentti|momentin``); longest-first for alternation safety.
_SUBPROVISION_UNIT_ALT = "|".join(
    sorted(
        {
            *head_case_forms("kohta", (("NOM", "SG"), ("GEN", "SG"))),
            *head_case_forms("momentti", (("NOM", "SG"), ("GEN", "SG"))),
            "johdantokappale",
        },
        key=lambda s: (-len(s), s),
    )
)
_RE_SUBPROVISION_TARGET = re.compile(
    r"§:?n?\s+(?:\d[\d.]*\s+)?(?:" + _SUBPROVISION_UNIT_ALT + r")",
    flags=re.I,
)


@dataclass(frozen=True, slots=True)
class _NormalizeTargetView:
    """Typed target fields used by fallback-op normalization and deduplication."""

    target_unit_kind: TargetUnitKind
    target_part: str | None
    target_chapter: str | None
    target_section: str
    target_paragraph: int | None
    target_item: str | None
    target_special: str | None


def _normalize_target_view(op: AmendmentOp) -> _NormalizeTargetView:
    """Read fallback-normalization fields from the owned typed selector."""

    selector = op.target_selector
    focus = selector.relative_path[0]
    target_paragraph_label = next(
        (
            segment.label
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    target_paragraph = (
        int(target_paragraph_label)
        if target_paragraph_label is not None
        else None
    )
    return _NormalizeTargetView(
        target_unit_kind=cast(TargetUnitKind, selector.major_kind()),
        target_part=next(
            (segment.label for segment in selector.scope.path if segment.kind == "part"),
            None,
        ),
        target_chapter=next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "chapter"
            ),
            None,
        ),
        target_section=focus.label,
        target_paragraph=target_paragraph,
        target_item=next(
            (segment.label for segment in selector.relative_path if segment.kind == "item"),
            None,
        ),
        target_special=selector.special_raw,
    )


TYPE_CODES = {"P", "L", "O"}


def _sec1_fallback_peg_skip_required(
    johto: str,
    parent_id: str,
    *,
    parser_has_structural_targets: bool = False,
) -> bool:
    """True when sec_1 fallback text should suppress PEG extraction.

    The skip is only justified for omnibus repeal structures where the fallback
    text is still cross-statute or citation-free after parent restriction. If
    the remaining text is explicitly scoped to the current parent statute, PEG
    should still run even when sec_1 uses numbered enumeration.
    """
    if not johto or "kumotaan" not in johto.lower():
        return False
    if _RE_NUMBERED_LIST.search(johto) is None and _RE_LUU_OR_OSA.search(johto) is None and "§" not in johto:
        return False

    refs = _RE_PARENS_STATUTE_REF.findall(johto)
    if not refs:
        # Citation-free sec_1 fallback is the classic omnibus-repeal shape, but
        # parent-restricted fallback text can also be citation-free while still
        # naming explicit § targets that PEG should parse normally.
        if "§" in johto and _RE_SECTION_SIGN.search(johto):
            return False
        return True

    lower_tail = johto.lower().split("kumotaan", 1)[1]
    has_non_repeal_ops = bool(_RE_MUUTOS_VERBS.search(lower_tail))
    has_explicit_section_targets = bool(_RE_SECTION_SIGN.search(lower_tail))
    has_subprovision_targets = bool(_RE_SUBPROVISION_TARGET.search(lower_tail))
    if parser_has_structural_targets and (
        has_explicit_section_targets or has_subprovision_targets
    ):
        return False

    try:
        parent_year, parent_num = parent_id.split("/")
        parent_num_i = int(parent_num)
    except (ValueError, AttributeError):
        return True

    parent_year_short = parent_year[-2:]
    normalized_refs: list[tuple[int, str]] = []
    for ref_num, ref_year in refs:
        try:
            normalized_refs.append((int(ref_num), ref_year))
        except ValueError:
            return True

    for ref_num_i, ref_year in normalized_refs:
        if ref_num_i == parent_num_i and ref_year in {parent_year, parent_year_short}:
            continue
        return True
    if has_explicit_section_targets:
        return False
    if has_subprovision_targets:
        return False
    return not has_non_repeal_ops


def _extract_root_replace_ops_from_body_fallback(
    johto: str,
    muutos_tree: etree._Element,
) -> list[AmendmentOp]:
    """Recover whole-section replaces from generic ``muutetaan ..., seuraavasti:`` johtolause.

    Some amendment acts restate a small decision almost in full and use only a
    generic lead-in like ``muutetaan [act], seuraavasti:`` without enumerating the
    affected sections in prose. In that narrow shape, the direct body sections are
    the operative replace targets.

    FALLBACK: Body-structure inference for amendments with no explicit section
    targets.  Unlike the insert fallbacks, this may be genuinely irreducible
    (target must be inferred from body, not johtolause).  Remove only if PEG3
    gains body-aware extraction -- verify with bench on generic-lead amendments.
    """
    cleaned = _RE_WHITESPACE.sub(" ", johto).strip().lower()
    if not cleaned.startswith("muutetaan"):
        return []
    if "seuraavasti" not in cleaned:
        return []
    if "kumotaan" in cleaned or "lisätään" in cleaned:
        return []
    # lawvm-regex: owning_parser N-body-replace §-presence guard over passed-in johto
    if re.search(r"\d+\s*[a-z]?\s*§", cleaned, flags=re.I):
        return []

    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    direct_sections = body.findall("./{*}section")
    if not direct_sections:
        direct_sections = body.findall("./{*}hcontainer/{*}section")
    if len(direct_sections) < 2:
        return []
    if body.find(".//{*}chapter") is not None or body.find(".//{*}part") is not None:
        return []

    ops: list[AmendmentOp] = []
    for sec in direct_sections:
        num_el = sec.find("{*}num")
        if num_el is None or not (num_el.text or "").strip():
            continue
        label = _norm_num_token(num_el.text or "")
        if not label:
            continue
        ops.append(AmendmentOp(op_id="", op_type=OpType.REPLACE, **fi_section_target(label)))
    return _dedupe_fallback_ops_ir(ops)


# ---------------------------------------------------------------------------
# Op dedup / merge helpers
# ---------------------------------------------------------------------------


def _dedupe_fallback_ops_ir(ops: list[AmendmentOp]) -> list[AmendmentOp]:
    deduped: list[AmendmentOp] = []
    seen: set[
        tuple[
            str,
            str,
            str,
            int | None,
            str | None,
            str | None,
            str | None,
            str | None,
            str | None,
        ]
    ] = set()
    for op in ops:
        destination_label: str | None = None
        if op.lo is not None and op.lo.destination is not None:
            dest_path = tuple(op.lo.destination.path)
            if dest_path:
                destination_label = "/".join(f"{kind}:{label}" for kind, label in dest_path if label)
        target = _normalize_target_view(op)
        key = (
            op.op_type,
            target.target_unit_kind,
            _norm_num_token(target.target_section) if target.target_section else "",
            target.target_paragraph,
            target.target_item,
            target.target_special,
            _norm_num_token(target.target_chapter) if target.target_chapter else None,
            _norm_num_token(target.target_part) if target.target_part else None,
            destination_label,
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(op)
    return deduped


def parse_ops_title_fallback(title: str) -> list[AmendmentOp]:
    """Recover narrow title-only amendment semantics when the body yields no ops (RETAINED).

    Motivating statute: `1998/745` amendment `2005/636`, whose operative effect is
    entirely visible in the title `... lain 5 luvun kumoamisesta` while the parsed
    johtolause/LLM path returns `NONE`. Keeping this fallback title-driven and
    repeal-only avoids smearing broader semantic guessing into the front-end.

    RETAINED (not deprecated): the whole-corpus census
    (:mod:`lawvm.finland.normalize_fallback_heuristic_census`) proves these
    title-driven chapter/part/section repeal ops reach the FINAL compiled output
    on a real load-bearing set of statutes whose body yields no ops — operative
    effect that lives only in the title and that the body-text grammar cannot
    recover. A sound grammar rule for "effect in the title only" cannot be
    derived from the body-decline, so this residual is required.
    """
    cleaned = _RE_WHITESPACE.sub(" ", title or "").strip().lower()
    if not cleaned:
        return []

    ops: list[AmendmentOp] = []

    # lawvm-regex: owning_parser N-title-fallback chapter-repeal title op-minter
    for chapter in re.findall(r"(\d+[a-z]?)\s+luvun\s+kumoamisesta", cleaned, flags=re.I):
        ops.append(AmendmentOp(op_id="", op_type=OpType.REPEAL, **fi_chapter_target(chapter)))

    # lawvm-regex: owning_parser N-title-fallback part-repeal title op-minter
    for part in re.findall(r"(\d+[a-z]?)\s+osan\s+kumoamisesta", cleaned, flags=re.I):
        ops.append(AmendmentOp(op_id="", op_type=OpType.REPEAL, **fi_part_target(part)))

    # lawvm-regex: owning_parser N-title-fallback section-repeal title op-minter
    for sec in re.findall(r"(\d+[a-z]?)\s*§(?::n)?\s+kumoamisesta", cleaned, flags=re.I):
        ops.append(
            AmendmentOp(
                op_id="",
                op_type=OpType.REPEAL,
                **fi_section_target(_RE_WHITESPACE.sub("", sec)),
            )
        )

    deduped: list[AmendmentOp] = []
    seen: set[tuple[str, str, str]] = set()
    for op in ops:
        target = _normalize_target_view(op)
        key = (
            op.op_type,
            target.target_unit_kind,
            _norm_num_token(target.target_section),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(op)
    return deduped
