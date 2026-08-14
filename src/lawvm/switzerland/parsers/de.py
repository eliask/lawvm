"""German Swiss amendment parser for the guarded whole-article family."""

from __future__ import annotations

import re
from datetime import date

from lawvm.core.expression_account import LegalExpressionRef, LegalWorkRef
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import StructuralAction
from lawvm.switzerland.amendment_surface import CHClauseUnit, CHLanguageOperationCandidate, CHLanguageSurfaceAccount
from lawvm.switzerland.identity import adapt_expression_ref
from lawvm.switzerland.payload_surface import (
    CHPayloadSurface,
    payload_from_article_migration,
    payload_from_article_selector_modification,
    payload_from_partial_article_item_modification,
    payload_from_modification,
    payload_from_partial_article_modification,
    payload_from_partial_article_repeal,
    payload_from_section_rebirth_modification,
)
from lawvm.switzerland.parsers._common import (
    candidate_from_match,
    modification_clauses,
    scan_article_labels,
    scan_article_heading,
    scan_explicit_insertion_labels,
    adjacent_heading_placement_insert_labels,
    scan_paragraph_labels,
    scan_paragraph_range,
    scan_item_labels,
    language_local_paragraph_labels,
    quoted_structure_is_language_local,
    adjacent_section_rebirth_sources,
)
from lawvm.switzerland.source_tree import CHSourceDocument
from lawvm.switzerland.source_tree import CHSourceUnitKind
from lawvm.switzerland.source_units import CHAddressResolutionStatus, CHSourceUnitIndex

_ARTICLE_RE = compile_classifier_regex(
    r"\b(?:Art(?:ikel)?\.?|Artikel)\s*(\d+[a-z]{0,12})\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.article_re",
)
_ARTICLE_CONTINUATION_RE = compile_classifier_regex(
    r"\s*(?:und|,)\s*(\d+[a-z]{0,12})\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.article_continuation_re",
)
_PARAGRAPH_MARKER_RE = compile_classifier_regex(
    r"\bAbs\.\s*",
    re.IGNORECASE,
    classifier_id="ch.parser.de.paragraph_marker_re",
)
_ITEM_MARKER_RE = compile_classifier_regex(
    r"\bBst\.\s*([a-z]{1,3})\.?",
    re.IGNORECASE,
    classifier_id="ch.parser.de.item_marker_re",
)
_ITEM_CONTINUATION_RE = compile_classifier_regex(
    r"\s*(?:und|,)\s*([a-z]{1,3})\.?",
    re.IGNORECASE,
    classifier_id="ch.parser.de.item_continuation_re",
)
_ARTICLE_SELECTOR_RE = compile_classifier_regex(
    r"\b(?:Sachüberschrift)\b.{0,80}\bAbs\.\s*1\b.{0,80}\bBst\.\s*o\b.{0,40}\b1bis\b",
    re.IGNORECASE | re.DOTALL,
    classifier_id="ch.parser.de.article_selector_re",
)
_ARTICLE_MIGRATION_RE = compile_classifier_regex(
    r"\bBisheriger\s+Art\.?\s*(\d+[a-z]{0,12})\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.article_migration_re",
)
_PARTIAL_REPEAL_TEXT_RE = compile_classifier_regex(
    r"\baufgehoben\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.partial_article_repeal_text_re",
)
_INSERT_RE = compile_classifier_regex(
    r"\beinfügen\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.insert_re",
)
_SECTION_REBIRTH_PLACEMENT_RE = compile_classifier_regex(
    r"\bEinfügen\s+vor\s+dem\s+4\.\s+Titel\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.section_rebirth_placement_re",
)
_SECTION_HEADING_RE = compile_classifier_regex(
    r"(?P<section_label>\d+[a-z]{0,12}\.\s*Abschnitt:)(?P<heading>[ \t\u00a0][^\r\n]{1,399})$",
    re.IGNORECASE | re.DOTALL,
    classifier_id="ch.parser.de.section_rebirth_heading_re",
)
_LANGUAGE_ONLY_RE = compile_classifier_regex(
    # AKN paragraph numbers are often serialized without a separating space
    # (``1Betrifft ...``); a word boundary would therefore miss the typed
    # language-local marker.  Keep the left guard letter-aware so a larger
    # German word cannot trigger the rule.
    r"(?<![A-Za-z])(?:betrifft\s+nur\s+den\s+italienischen\s+text)(?![A-Za-z])",
    re.IGNORECASE,
    classifier_id="ch.parser.de.language_only_text_re",
)
_INTRO_ONLY_RE = compile_classifier_regex(
    r"\bEinleitungssatz\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.intro_only_re",
)
_HEADING_AFTER_ARTICLE_RE = compile_classifier_regex(
    r"\bGliederungstitel\s+nach\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.heading_after_article_re",
)
_HEADING_BEFORE_ARTICLE_RE = compile_classifier_regex(
    r"\bGliederungstitel\s+vor\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.heading_before_article_re",
)
_REPLACE_RE = compile_classifier_regex(
    r"\b(?:wird|werden)\b.{0,120}\b(?:wie folgt|neu)\b.{0,120}\b(?:ersetzt|gefasst)\b",
    re.IGNORECASE | re.DOTALL,
    classifier_id="ch.parser.de.replace_re",
)
_UNSUPPORTED_RE = compile_classifier_regex(
    r"\b(?:aufgehoben|eingefügt|ersetzt|gestrichen|geändert)\b",
    re.IGNORECASE,
    classifier_id="ch.parser.de.unsupported_re",
)


def parse_de_clause(
    clause: CHClauseUnit,
    *,
    expression: LegalExpressionRef,
    target_work: LegalWorkRef,
    effect_date: date | None,
    payload: CHPayloadSurface | None,
    structural_whole_article: bool = False,
    source_manifestation_id: str | None = None,
    whole_article_repeal: bool = False,
    target_label_override: str | None = None,
    partial_article: bool = False,
    item_partial: bool = False,
    partial_article_repeal: bool = False,
    article_selector: bool = False,
    article_migration_insert: bool = False,
    whole_article_insert: bool = False,
    section_rebirth_insert: bool = False,
    language_local: bool = False,
    extra_residual_ids: tuple[str, ...] = (),
) -> CHLanguageOperationCandidate:
    """Parse one German clause; all misses remain typed candidates/residuals."""

    if _HEADING_AFTER_ARTICLE_RE.search(clause.text) is not None:
        rule_id = "ch.parser.de.heading_after_article_out_of_scope.v1"
        heading_labels = scan_article_labels(
            clause.text,
            article_pattern=_ARTICLE_RE,
            continuation_pattern=_ARTICLE_CONTINUATION_RE,
        )
        heading_residual = (
            f"{rule_id}:{heading_labels[0]}" if len(heading_labels) == 1 else rule_id
        )
        return candidate_from_match(
            expression=expression,
            clause=clause,
            parser_rule_id=rule_id,
            target_work=target_work,
            target_label=None,
            effect_date=effect_date,
            payload=None,
            action=None,
            supported=False,
            matched_replacement=False,
            language_code="de",
            source_manifestation_id=source_manifestation_id,
            target_residual_ids=(heading_residual,),
            construction_family="heading_after_article",
        )

    labels = scan_article_labels(
        clause.text,
        article_pattern=_ARTICLE_RE,
        continuation_pattern=_ARTICLE_CONTINUATION_RE,
    )
    target_label = (
        target_label_override
        if target_label_override is not None
        else labels[0]
        if len(labels) == 1
        else None
    )
    target_residual_ids = (
        ("ch.parser.de.target_ambiguous",)
        if len(labels) > 1 and target_label_override is None
        else ()
    )
    replacement = (
        structural_whole_article
        or partial_article
        or item_partial
        or partial_article_repeal
        or article_selector
        or _REPLACE_RE.search(clause.text) is not None
    )
    unsupported = _UNSUPPORTED_RE.search(clause.text) is not None
    action = (
        StructuralAction.REPEAL
        if whole_article_repeal
        else StructuralAction.INSERT
        if whole_article_insert or article_migration_insert or section_rebirth_insert
        else StructuralAction.REPLACE
        if replacement
        else StructuralAction.REPEAL
        if "aufgehoben" in clause.text.lower()
        else StructuralAction.INSERT
        if "eingefügt" in clause.text.lower()
        else None
    )
    supported_family = (
        (replacement and action is StructuralAction.REPLACE)
        or (whole_article_repeal and action is StructuralAction.REPEAL)
        or (
            (whole_article_insert or article_migration_insert or section_rebirth_insert)
            and action is StructuralAction.INSERT
        )
    )
    return candidate_from_match(
        expression=expression,
        clause=clause,
        parser_rule_id=(
            "ch.parser.de.language_local_variant.v1"
            if language_local
            else "ch.parser.de.whole_article_repeal.v1"
            if whole_article_repeal
            else "ch.parser.de.whole_article_insert.v1"
            if whole_article_insert
            else "ch.parser.de.section_rebirth_insert.v1"
            if section_rebirth_insert
            else "ch.parser.de.article_migration_insert.v1"
            if article_migration_insert
            else "ch.parser.de.partial_article_repeal.v1"
            if partial_article_repeal
            else "ch.parser.de.article_selector_replace.v1"
            if article_selector
            else "ch.parser.de.partial_article_replace.v1"
            if partial_article
            else "ch.parser.de.partial_article_item_replace.v1"
            if item_partial
            else "ch.parser.de.mod_whole_article_replace.v1"
            if structural_whole_article
            else "ch.parser.de.article_whole_replace.v1"
        ),
        target_work=target_work,
        target_label=target_label,
        effect_date=effect_date,
        payload=payload,
        action=action,
        supported=supported_family,
        matched_replacement=(
            replacement
            or whole_article_repeal
            or whole_article_insert
            or article_migration_insert
            or section_rebirth_insert
        ),
        language_code="de",
        source_manifestation_id=source_manifestation_id,
        target_residual_ids=target_residual_ids,
        extra_residual_ids=extra_residual_ids,
        language_local=language_local,
        construction_family=(
            "language_local_variant"
            if language_local
            else "section_rebirth_insert"
            if section_rebirth_insert
            else "whole_article_replace"
        ),
        allow_repeal_without_payload=whole_article_repeal,
    ) if labels or unsupported else candidate_from_match(
        expression=expression,
        clause=clause,
        parser_rule_id="ch.parser.de.unparsed_clause.v1",
        target_work=target_work,
        target_label=None,
        effect_date=effect_date,
        payload=payload,
        action=None,
        supported=False,
        matched_replacement=False,
        language_code="de",
        source_manifestation_id=source_manifestation_id,
        target_residual_ids=target_residual_ids,
        extra_residual_ids=extra_residual_ids,
    )


def parse_de_document(
    document: CHSourceDocument,
    *,
    target_work: LegalWorkRef,
    effect_date: date | None,
    before_document: CHSourceDocument | None = None,
) -> CHLanguageSurfaceAccount:
    """Parse one OC AKN modification stream in the German lane."""

    expression = adapt_expression_ref(document.artifact.work_uri, document.language)
    clauses: list[CHClauseUnit] = []
    candidates: list[CHLanguageOperationCandidate] = []
    before_index = CHSourceUnitIndex.build(before_document) if before_document is not None else None
    explicit_insert_labels = scan_explicit_insertion_labels(
        document,
        article_pattern=_ARTICLE_RE,
        continuation_pattern=_ARTICLE_CONTINUATION_RE,
        insertion_pattern=_INSERT_RE,
    )
    heading_placement_insert_labels = adjacent_heading_placement_insert_labels(
        document,
        article_pattern=_ARTICLE_RE,
        continuation_pattern=_ARTICLE_CONTINUATION_RE,
        heading_after_pattern=_HEADING_AFTER_ARTICLE_RE,
        heading_before_pattern=_HEADING_BEFORE_ARTICLE_RE,
    )
    section_rebirth_sources = {
        witness.article_modification_unit_id: witness
        for witness in adjacent_section_rebirth_sources(
            document,
            article_pattern=_ARTICLE_RE,
            continuation_pattern=_ARTICLE_CONTINUATION_RE,
            migration_pattern=_ARTICLE_MIGRATION_RE,
            placement_pattern=_SECTION_REBIRTH_PLACEMENT_RE,
            section_heading_pattern=_SECTION_HEADING_RE,
        )
    }
    for row in modification_clauses(document):
        clause = row.clause
        clauses.append(clause)
        labels = scan_article_labels(
            clause.text,
            article_pattern=_ARTICLE_RE,
            continuation_pattern=_ARTICLE_CONTINUATION_RE,
        )
        lowered = clause.text.lower()
        whole = (
            len(labels) == 1
            and row.quoted_structure_unit_id is not None
            and "abs." not in lowered
            and "bst." not in lowered
            and "einfügen" not in lowered
            and "vor " not in lowered
            and "nach " not in lowered
        )
        quoted_text = (
            document.unit(row.quoted_structure_unit_id).full_text.lower()
            if row.quoted_structure_unit_id is not None
            else ""
        )
        migration_match = _ARTICLE_MIGRATION_RE.search(quoted_text)
        migration_source_label = migration_match.group(1) if migration_match is not None else None
        section_rebirth_source = section_rebirth_sources.get(row.modification_unit_id)
        language_only = quoted_structure_is_language_local(
            document, row.quoted_structure_unit_id, _LANGUAGE_ONLY_RE
        )
        language_local_labels = language_local_paragraph_labels(
            document, row.quoted_structure_unit_id, _LANGUAGE_ONLY_RE
        )
        intro_only = _INTRO_ONLY_RE.search(clause.text) is not None
        whole_repeal = (
            bool(labels)
            and row.quoted_structure_unit_id is not None
            and "aufgehoben" in quoted_text
            and "abs." not in lowered
            and "bst." not in lowered
            and "einfügen" not in lowered
            and "vor " not in lowered
            and "nach " not in lowered
        )
        article_selector = (
            before_document is not None
            and len(labels) == 1
            and row.quoted_structure_unit_id is not None
            and _ARTICLE_SELECTOR_RE.search(clause.text) is not None
            and not whole_repeal
            and not language_only
        )
        paragraph_labels = scan_paragraph_labels(
            clause.text,
            marker_pattern=_PARAGRAPH_MARKER_RE,
        )
        item_labels = scan_item_labels(
            clause.text,
            marker_pattern=_ITEM_MARKER_RE,
            continuation_pattern=_ITEM_CONTINUATION_RE,
        )
        paragraph_range_labels = scan_paragraph_range(
            clause.text,
            marker_pattern=_PARAGRAPH_MARKER_RE,
        )
        partial_repeal = (
            before_document is not None
            and len(labels) == 1
            and bool(paragraph_range_labels)
            and row.quoted_structure_unit_id is not None
            and not whole_repeal
            and not language_only
            and _PARTIAL_REPEAL_TEXT_RE.search(quoted_text) is not None
            and "einfügen" not in lowered
            and "vor " not in lowered
            and "nach " not in lowered
        )
        partial = (
            before_document is not None
            and len(labels) == 1
            and bool(paragraph_labels)
            and row.quoted_structure_unit_id is not None
            and not whole_repeal
            and not partial_repeal
            and not article_selector
            and not language_only
            and "bst." not in lowered
            and "einfügen" not in lowered
            and "vor " not in lowered
            and "nach " not in lowered
            and "–" not in clause.text
            and "-" not in clause.text
        )
        item_partial = (
            before_document is not None
            and len(labels) == 1
            and len(paragraph_labels) == 1
            and bool(item_labels)
            and row.quoted_structure_unit_id is not None
            and not whole_repeal
            and not partial_repeal
            and not article_selector
            and not language_only
            and not whole
            and "einfügen" not in lowered
            and "vor " not in lowered
            and "nach " not in lowered
        )
        whole_article_insert = (
            before_index is not None
            and whole
            and len(labels) == 1
            and row.quoted_structure_unit_id is not None
            and labels[0] in explicit_insert_labels
            and before_index.unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label=labels[0],
            ).status
            is CHAddressResolutionStatus.MISSING_LABEL
        )
        heading_placement_insert = (
            before_index is not None
            and whole
            and len(labels) == 1
            and row.quoted_structure_unit_id is not None
            and labels[0] in heading_placement_insert_labels
            and before_index.unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label=labels[0],
            ).status
            is CHAddressResolutionStatus.MISSING_LABEL
        )
        whole_article_insert = whole_article_insert or heading_placement_insert
        section_rebirth_insert = (
            before_index is not None
            and whole
            and section_rebirth_source is not None
            and len(labels) == 1
            and labels[0] == section_rebirth_source.article_label
            and before_index.unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label=section_rebirth_source.section_label,
            ).status
            is CHAddressResolutionStatus.MISSING_LABEL
        )
        article_migration_insert = (
            before_index is not None
            and whole
            and len(labels) == 1
            and row.quoted_structure_unit_id is not None
            and migration_source_label is not None
            and labels[0] != migration_source_label
            and before_index.unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label=labels[0],
            ).status
            is CHAddressResolutionStatus.MISSING_LABEL
            and before_index.unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label=migration_source_label,
            ).status
            is CHAddressResolutionStatus.RESOLVED
        )
        payload = None
        if section_rebirth_insert and before_document is not None and section_rebirth_source is not None:
            try:
                payload = payload_from_section_rebirth_modification(
                    document,
                    before_document,
                    section_rebirth_source,
                )
            except (KeyError, ValueError):
                payload = None
        elif article_migration_insert and before_document is not None and migration_source_label is not None:
            try:
                payload = payload_from_article_migration(
                    document,
                    before_document,
                    row.modification_unit_id,
                    source_article_label=migration_source_label,
                    target_article_label=labels[0],
                )
            except (KeyError, ValueError):
                payload = None
        elif whole:
            if before_document is not None and language_local_labels and not language_only:
                quoted = document.unit(row.quoted_structure_unit_id)
                payload = payload_from_partial_article_modification(
                    document,
                    before_document,
                    row.modification_unit_id,
                    article_label=labels[0],
                    paragraph_labels=tuple(
                        child.label
                        for child in (document.unit(child_id) for child_id in quoted.child_ids)
                        if child.label is not None
                    ),
                    language_local_paragraph_labels=language_local_labels,
                    merge_intro_only=intro_only,
                )
            else:
                payload = payload_from_modification(
                    document,
                    row.modification_unit_id,
                    label=labels[0],
                    before_document=before_document,
                    insertion=whole_article_insert,
                    placement_rule_id=(
                        "ch.payload.adjacent_heading_placement.v1"
                        if heading_placement_insert
                        else None
                    ),
                    heading_text=scan_article_heading(
                        clause.text,
                        article_pattern=_ARTICLE_RE,
                        label=labels[0],
                    ),
                )
        elif article_selector and before_document is not None:
            try:
                payload = payload_from_article_selector_modification(
                    document,
                    before_document,
                    row.modification_unit_id,
                    article_label=labels[0],
                    paragraph_label="1",
                    item_label="o.",
                    inserted_paragraph_label="1bis",
                )
            except (KeyError, ValueError):
                payload = None
        elif item_partial and before_document is not None:
            try:
                payload = payload_from_partial_article_item_modification(
                    document,
                    before_document,
                    row.modification_unit_id,
                    article_label=labels[0],
                    paragraph_label=paragraph_labels[0],
                    item_labels=item_labels,
                )
            except (KeyError, ValueError):
                payload = None
        elif partial_repeal and before_document is not None:
            try:
                payload = payload_from_partial_article_repeal(
                    document,
                    before_document,
                    row.modification_unit_id,
                    article_label=labels[0],
                    paragraph_labels=paragraph_range_labels,
                )
            except (KeyError, ValueError):
                payload = None
        elif partial:
            try:
                payload = payload_from_partial_article_modification(
                    document,
                    before_document,
                    row.modification_unit_id,
                    article_label=labels[0],
                    paragraph_labels=paragraph_labels,
                    language_local_paragraph_labels=language_local_labels,
                    merge_intro_only=intro_only,
                )
            except (KeyError, ValueError):
                # Keep the candidate in the typed blocked lane; another
                # target clause in this same source document may still parse.
                payload = None
        if whole_repeal:
            # Keep the original multi-target clause as a typed ambiguous
            # receipt.  The scoped candidates below are an elaboration of
            # that receipt, not a silent overwrite of the source account.
            candidates.append(
                parse_de_clause(
                    clause,
                    expression=expression,
                    target_work=target_work,
                    effect_date=effect_date,
                    payload=None,
                    source_manifestation_id=document.artifact.manifestation_uri,
                )
            )
            candidates.extend(
                parse_de_clause(
                    clause,
                    expression=expression,
                    target_work=target_work,
                    effect_date=effect_date,
                    payload=payload_from_modification(
                        document, row.modification_unit_id, label=label
                    ),
                    whole_article_repeal=True,
                    target_label_override=label,
                    source_manifestation_id=document.artifact.manifestation_uri,
                )
                for label in labels
            )
        else:
            candidates.append(
                parse_de_clause(
                    clause,
                    expression=expression,
                    target_work=target_work,
                    effect_date=effect_date,
                    payload=payload,
                    structural_whole_article=whole,
                    partial_article=partial,
                    item_partial=item_partial,
                    partial_article_repeal=partial_repeal,
                    article_selector=article_selector,
                    article_migration_insert=article_migration_insert,
                    whole_article_insert=whole_article_insert,
                    section_rebirth_insert=section_rebirth_insert,
                    language_local=language_only,
                    source_manifestation_id=document.artifact.manifestation_uri,
                )
            )
    return CHLanguageSurfaceAccount(expression, tuple(clauses), tuple(candidates))


__all__ = ["parse_de_clause", "parse_de_document"]
