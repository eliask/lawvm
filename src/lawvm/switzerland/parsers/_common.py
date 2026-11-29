"""Typed construction helpers shared by the three Swiss language lanes."""

from datetime import date
import re
from re import Pattern
from typing import cast

from lawvm.core.expression_account import LegalExpressionRef, LegalWorkRef
from lawvm.core.ir import LegalAddress
from lawvm.core.regex_safety import PrefilteredPattern
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import StructuralAction
from lawvm.switzerland.amendment_surface import (
    CHCandidateDisposition,
    CHClauseUnit,
    CHLanguageOperationCandidate,
    CHModificationClause,
    CHTargetCandidate,
    CHTemporalSurface,
)
from lawvm.switzerland.payload_surface import CHPayloadSurface, CHRepealFrame, CHSectionRebirthSource
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnit, CHSourceUnitKind

_ClassifierPattern = Pattern[str] | PrefilteredPattern

_PARAGRAPH_TOKEN_RE = compile_classifier_regex(
    r"\d+[a-z]{0,12}",
    re.IGNORECASE,
    classifier_id="ch.parser.common.paragraph_token_re",
)
_PARAGRAPH_RANGE_RE = compile_classifier_regex(
    r"(?:(?P<dash_start>\d{1,12})[ \t\u00a0]*(?:–|-)[ \t\u00a0]*(?P<dash_end>\d{1,12})|"
    r"(?P<word_start>\d{1,12})[ \t\u00a0]+(?:à|a)[ \t\u00a0]+(?P<word_end>\d{1,12}))",
    re.IGNORECASE,
    classifier_id="ch.parser.common.paragraph_range_re",
)
_REFERENCE_SELECTOR_RE = compile_classifier_regex(
    r"\b(?:abs(?:atz)?\.?|bst\.?|al(?:inéa)?\.?|cpv\.?|comma|lett\.?|"
    r"sachüberschrift|titre\s+marginal|rubrica)\b",
    re.IGNORECASE,
    classifier_id="ch.parser.common.reference_selector_re",
)

def scan_article_labels(
    text: str,
    *,
    article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
    complete: bool = False,
) -> tuple[str, ...]:
    """Scan one article-reference family into an ordered label account.

    The language lane supplies the article marker and conjunction pattern;
    this shared scanner only closes the typed reference sequence.  A clause
    such as ``Art. 35b und 35bbis`` therefore yields two labels instead of
    silently allowing the first one to authorize a single target.  Text after
    the reference (for example ``Abs. 1``/``al. 1``/``cpv. 1``) is not treated
    as another article label because continuation matching is anchored at the
    end of the consumed reference and requires a conjunction or comma.
    """

    if type(text) is not str:
        raise TypeError("article reference text must be str")
    first = article_pattern.match(text) if complete else article_pattern.search(text)
    if first is None:
        return ()
    labels = [first.group(1)]
    cursor = first.end()
    while True:
        continuation = continuation_pattern.match(text, cursor)
        if continuation is None:
            break
        labels.append(continuation.group(1))
        cursor = continuation.end()
    if complete and (text[cursor:].strip() or len(set(labels)) != len(labels)):
        return ()
    return tuple(labels)


def scan_paragraph_labels(
    text: str,
    *,
    marker_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Extract the finite paragraph-label list after one language marker.

    This is a surface prefilter only.  The caller must still prove that the
    quoted structure contains exactly these labelled paragraph units before a
    partial-article payload can be admitted.
    """

    marker = marker_pattern.search(text)
    if marker is None:
        return ()
    return cast(tuple[str, ...], tuple(_PARAGRAPH_TOKEN_RE.findall(text[marker.end() :])))


def paragraph_range_labels(label: str) -> tuple[str, ...]:
    """Expand one explicitly written numeric paragraph range.

    This recognizes only the finite range grammar used by the Swiss source
    lanes (``3–6``, ``3 à 6``, ``3 a 6``).  A malformed or excessively wide
    range remains unowned rather than authorizing a guessed expansion.
    """

    if type(label) is not str:
        raise TypeError("paragraph range label must be str")
    match = _PARAGRAPH_RANGE_RE.fullmatch(label.strip())
    if match is None:
        return ()
    start_text = match.group("dash_start") or match.group("word_start")
    end_text = match.group("dash_end") or match.group("word_end")
    if start_text is None or end_text is None:
        return ()
    start = int(start_text)
    end = int(end_text)
    if end < start or end - start > 1000:
        return ()
    return tuple(str(value) for value in range(start, end + 1))


def scan_paragraph_range(
    text: str,
    *,
    marker_pattern: _ClassifierPattern,
    article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Recognize one finite paragraph range after a language marker.

    The marker is supplied by the language parser; the shared recognizer only
    closes the numeric range and requires that no unowned suffix remains.
    """

    if type(text) is not str:
        raise TypeError("paragraph range text must be str")
    marker = marker_pattern.search(text)
    if marker is None:
        return ()
    if len(scan_article_labels(
        text[:marker.start()].strip().removesuffix(",").rstrip(),
        article_pattern=article_pattern,
        continuation_pattern=continuation_pattern,
        complete=True,
    )) != 1:
        return ()
    return paragraph_range_labels(text[marker.end() :].strip())


def scan_item_labels(
    text: str,
    *,
    marker_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Extract one finite drafting-language item selector.

    The marker/continuation pair is supplied by the language lane (for
    example ``Bst. h und i`` or ``let. h et i``).  This helper owns only the
    typed reference sequence; the payload elaborator must still prove that
    the quoted structure contains exactly those item nodes.
    """

    if type(text) is not str:
        raise TypeError("item reference text must be str")
    marker = marker_pattern.search(text)
    if marker is None:
        return ()
    labels = [marker.group(1).rstrip(".")]
    cursor = marker.end()
    while True:
        continuation = continuation_pattern.match(text, cursor)
        if continuation is None:
            break
        labels.append(continuation.group(1).rstrip("."))
        cursor = continuation.end()
    return tuple(labels)


def scan_explicit_insertion_labels(
    document: CHSourceDocument,
    *,
    article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
    insertion_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Collect article labels named by one explicit insertion declaration.

    The declaration is a source-owned placement witness (for example,
    ``Art. 32ebis und 32eter Einfügen vor ...``).  Full article payload rows
    are admitted as INSERT only when their labels occur in this declaration;
    a bare new article row or a target merely absent from the prior text stays
    blocked.
    """

    labels: list[str] = []
    rows = modification_clauses(document)
    for row_index, row in enumerate(rows):
        if insertion_pattern.search(row.clause.text) is None:
            continue
        row_labels = scan_article_labels(
            row.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        if len(row_labels) > 1:
            labels.extend(row_labels)
            continue

        # Fedlex also emits a placement declaration without repeating the
        # article label (for example ``Insérer avant le titre 6``).  The
        # following modification row is the source-owned payload declaration
        # in this shape.  Admit it only when the rows are adjacent, the next
        # row names exactly one article, and it carries a quoted structure;
        # selector-bearing or payload-less rows remain unowned.
        if row_labels or row_index + 1 >= len(rows):
            continue
        following = rows[row_index + 1]
        following_labels = scan_article_labels(
            following.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        if (
            len(following_labels) == 1
            and following.quoted_structure_unit_id is not None
            and _REFERENCE_SELECTOR_RE.search(following.clause.text) is None
        ):
            labels.extend(following_labels)
    return tuple(dict.fromkeys(labels))


def scan_article_heading(
    text: str,
    *,
    article_pattern: _ClassifierPattern,
    label: str,
) -> str | None:
    """Recognize a single article reference's structural heading witness.

    An AKN ``ref`` may carry ``Art. 65a Heading`` while the quoted structure
    deliberately carries only paragraphs.  This parser-owned helper admits
    the suffix as a heading only for a source-leading, single-label reference
    with no paragraph/letter selector.  Selector-bearing or multi-target
    references remain unowned and return ``None``; callers preserve any
    already-owned before heading rather than guessing from prose.
    """

    if not label.strip() or type(text) is not str:
        raise ValueError("ch.parser.common.article_heading_input_invalid")
    match = article_pattern.search(text)
    if match is None or match.group(1) != label or text[: match.start()].strip():
        return None
    suffix = text[match.end() :].strip(" \t\r\n:,-")
    if not suffix or _REFERENCE_SELECTOR_RE.search(suffix) is not None:
        return None
    return " ".join(suffix.split())


def modification_clauses(document: CHSourceDocument) -> tuple[CHModificationClause, ...]:
    """Extract AKN ``mod`` units without assigning legal action semantics.

    The language parser owns the interpretation of each reference.  This
    helper only closes source ownership: one modification, its reference text,
    and at most one quoted-structure payload witness.
    """

    rows: list[CHModificationClause] = []
    for modification in document.by_local_name("mod"):
        children = tuple(document.unit(child_id) for child_id in modification.child_ids)
        references = tuple(child for child in children if child.local_name == "ref")
        quoted = tuple(child for child in children if child.local_name == "quotedStructure")
        if len(references) > 1 or len(quoted) > 1:
            text = modification.full_text.strip()
            clause = CHClauseUnit(
                unit_id=f"{modification.unit_id}:clause",
                text=text or modification.local_name,
                source_span=(
                    f"{modification.span.start}:{modification.span.end}"
                    if modification.span
                    else f"unit:{modification.unit_id}"
                ),
                source_event_id=modification.unit_id,
            )
            rows.append(CHModificationClause(clause, modification.unit_id, None))
            continue
        reference = references[0] if references else modification
        quoted_id = quoted[0].unit_id if quoted else None
        clause = CHClauseUnit(
            unit_id=f"{modification.unit_id}:clause",
            text=reference.full_text.strip() or modification.full_text.strip() or modification.local_name,
            source_span=(
                f"{modification.span.start}:{modification.span.end}"
                if modification.span
                else f"unit:{modification.unit_id}"
            ),
            payload_unit_id=quoted_id,
            source_event_id=modification.unit_id,
        )
        rows.append(CHModificationClause(clause, modification.unit_id, quoted_id))
    return tuple(rows)


def _standalone_repeal_quote(
    document: CHSourceDocument, row: CHModificationClause, quote: CHSourceUnit,
) -> bool:
    """Recognize the physical Fedlex frame for an unqualified repeal marker."""
    mod = document.unit(row.modification_unit_id)
    if mod.parent_id is None or len(mod.child_ids) != 2 or mod.child_ids[1] != quote.unit_id:
        return False
    reference = document.unit(mod.child_ids[0])
    if (
        reference.local_name != "ref"
        or any(
            (key == "href" and value) or (key.rsplit("}", 1)[-1] == "role" and value != "modification-reference")
            for _, key, value in reference.attributes
        )
        or any(text.strip() for text in (mod.direct_text, reference.tail_text, quote.tail_text))
    ):
        return False
    parent = document.unit(mod.parent_id)
    if parent.local_name != "p" or parent.child_ids != (mod.unit_id,) or mod.tail_text.strip():
        return False
    namespace = document.unit(document.root_unit_id).namespace_uri
    containers = {"p", "content", "level", "body", "mainBody", "doc", "component", "components", "act", "akomaNtoso"}
    while True:
        if (
            parent.local_name not in containers or parent.namespace_uri != namespace
            or parent.direct_text.strip() or parent.tail_text.strip()
        ):
            return False
        if parent.parent_id is None:
            break
        parent = document.unit(parent.parent_id)
    if mod.namespace_uri != namespace or quote.namespace_uri != namespace:
        return False
    pending = [reference]
    while pending:
        unit = pending.pop()
        if unit.namespace_uri != namespace:
            return False
        children = tuple(document.unit(child_id) for child_id in unit.child_ids)
        if any(child.local_name not in {"i", "sup", "inline"} for child in children):
            return False
        pending.extend(children)
    marker = quote
    for name in ("paragraph", "content", "p"):
        if len(marker.child_ids) != 1 or marker.direct_text.strip():
            return False
        marker = document.unit(marker.child_ids[0])
        if marker.local_name != name or marker.namespace_uri != namespace or marker.tail_text.strip():
            return False
    if not marker.child_ids:
        return True
    if len(marker.child_ids) != 1 or marker.direct_text.strip():
        return False
    italic = document.unit(marker.child_ids[0])
    return (
        italic.local_name == "i" and italic.namespace_uri == namespace
        and not italic.child_ids and not italic.tail_text.strip()
    )


def read_repeal_frame(
    document: CHSourceDocument, row: CHModificationClause, *,
    singular: str, plural: str, article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern, paragraph_pattern: _ClassifierPattern,
) -> CHRepealFrame | None:
    """Bind a complete article list or one qualified paragraph range to a bare marker."""
    if row.quoted_structure_unit_id is None:
        return None
    quote = document.unit(row.quoted_structure_unit_id)
    marker = quote.full_text.strip().removesuffix(".").casefold()
    if marker not in {singular, plural}:
        return None
    if _standalone_repeal_quote(document, row, quote):
        text = row.clause.text
        articles = scan_article_labels(
            text, article_pattern=article_pattern, continuation_pattern=continuation_pattern, complete=True,
        )
        if articles and marker == (singular if len(articles) == 1 else plural):
            return CHRepealFrame(quote, articles)
        if marker == plural and (paragraphs := scan_paragraph_range(
            text, marker_pattern=paragraph_pattern,
            article_pattern=article_pattern, continuation_pattern=continuation_pattern,
        )):
            articles = scan_article_labels(text, article_pattern=article_pattern, continuation_pattern=continuation_pattern)
            return CHRepealFrame(quote, articles, paragraphs)
    return CHRepealFrame(quote)


def adjacent_heading_placement_insert_labels(
    document: CHSourceDocument,
    *,
    article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
    heading_after_pattern: _ClassifierPattern,
    heading_before_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Find article payloads bracketed by source-owned heading placements.

    Fedlex may encode a new article between two targetless heading rows rather
    than spelling ``insert`` on the article reference itself.  The article is
    admitted only when the exact source order is ``heading after Art. N`` →
    quoted article → ``heading before Art. M``; the neighboring references and
    quote ownership remain retained on the surrounding clause account.
    """

    rows = modification_clauses(document)
    labels: list[str] = []
    for index, row in enumerate(rows):
        if (
            index == 0
            or index + 1 >= len(rows)
            or row.quoted_structure_unit_id is None
        ):
            continue
        current_labels = scan_article_labels(
            row.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        previous = rows[index - 1]
        following = rows[index + 1]
        if (
            len(current_labels) != 1
            or heading_after_pattern.search(previous.clause.text) is None
            or heading_before_pattern.search(following.clause.text) is None
        ):
            continue
        previous_labels = scan_article_labels(
            previous.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        following_labels = scan_article_labels(
            following.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        if len(previous_labels) == 1 and len(following_labels) == 1:
            labels.append(current_labels[0])
    return tuple(dict.fromkeys(labels))


def adjacent_section_rebirth_sources(
    document: CHSourceDocument,
    *,
    article_pattern: _ClassifierPattern,
    continuation_pattern: _ClassifierPattern,
    migration_pattern: _ClassifierPattern,
    placement_pattern: _ClassifierPattern,
    section_heading_pattern: _ClassifierPattern,
) -> tuple[CHSectionRebirthSource, ...]:
    """Close the three-row source grammar for a section/article rebirth.

    The accepted source order is deliberately exact: ``former article`` →
    ``insert section heading`` → ``new article``.  A placement row without a
    quoted section heading, a non-adjacent row, or a multi-target reference
    remains outside this family and therefore cannot authorize an insertion.
    """

    rows = modification_clauses(document)
    witnesses: list[CHSectionRebirthSource] = []
    for index in range(2, len(rows)):
        migration, placement, article = rows[index - 2 : index + 1]
        if (
            migration.quoted_structure_unit_id is None
            or placement.quoted_structure_unit_id is None
            or article.quoted_structure_unit_id is None
        ):
            continue
        migration_labels = scan_article_labels(
            migration.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        article_labels = scan_article_labels(
            article.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        )
        if len(migration_labels) != 1 or len(article_labels) != 1:
            continue
        migration_quote = document.unit(migration.quoted_structure_unit_id)
        placement_quote = document.unit(placement.quoted_structure_unit_id)
        if migration_pattern.search(migration_quote.full_text) is None:
            continue
        if placement_pattern.search(placement.clause.text) is None:
            continue
        if scan_article_labels(
            placement.clause.text,
            article_pattern=article_pattern,
            continuation_pattern=continuation_pattern,
        ):
            continue
        migration_match = migration_pattern.search(migration_quote.full_text)
        section_match = section_heading_pattern.search(placement_quote.full_text)
        if migration_match is None or section_match is None:
            continue
        try:
            migration_source_label = migration_match.group(1)
            section_label_raw = section_match.group("section_label")
            heading_raw = section_match.group("heading")
        except IndexError as exc:
            raise ValueError("ch.parser.section_rebirth.named_capture_missing") from exc
        if not migration_source_label or not section_label_raw or not heading_raw:
            continue
        if article_labels[0] != migration_source_label:
            continue
        section_label = " ".join(section_label_raw.split())
        if "abschnitt" in section_label.casefold():
            section_label = re.sub(r"(?<=\d)\.(?=Abschnitt)", ". ", section_label)
        heading_text = " ".join(heading_raw.split()).strip(" :;-\t\r\n")
        if not section_label or not heading_text:
            continue
        witnesses.append(
            CHSectionRebirthSource(
                migration_modification_unit_id=migration.modification_unit_id,
                migration_quoted_structure_unit_id=migration.quoted_structure_unit_id,
                placement_modification_unit_id=placement.modification_unit_id,
                placement_quoted_structure_unit_id=placement.quoted_structure_unit_id,
                article_modification_unit_id=article.modification_unit_id,
                article_quoted_structure_unit_id=article.quoted_structure_unit_id,
                migration_source_label=migration_source_label,
                article_label=article_labels[0],
                section_label=section_label,
                heading_text=heading_text,
            )
        )
    return tuple(witnesses)


def quoted_structure_is_language_local(
    document: CHSourceDocument,
    quoted_structure_unit_id: str | None,
    marker_pattern: _ClassifierPattern,
) -> bool:
    """Recognize a quote made entirely of language-local marker paragraphs.

    A marker can occur inside a mixed article amendment (the German/French
    Art. 32c quotes real changes plus a paragraph saying that only Italian is
    affected).  Such a quote is not a no-op for the whole article.  The
    language-local disposition is therefore admitted only when every owned
    quoted child matches the marker family; the source tree, not a substring
    over the flattened quote, owns this distinction.
    """

    if quoted_structure_unit_id is None:
        return False
    quoted = document.unit(quoted_structure_unit_id)
    if not quoted.child_ids:
        return False
    return all(
        marker_pattern.search(document.unit(child_id).full_text) is not None
        for child_id in quoted.child_ids
    )


def language_local_paragraph_labels(
    document: CHSourceDocument,
    quoted_structure_unit_id: str | None,
    marker_pattern: _ClassifierPattern,
) -> tuple[str, ...]:
    """Return explicitly marked paragraph labels in a mixed article quote.

    The helper only closes source ownership.  It admits the scoped payload
    normalizer when the quoted structure is a finite list of labelled
    paragraphs and at least one paragraph carries the language-local marker;
    the marker remains a witness on the source child and is never replayed as
    legal text.
    """

    if quoted_structure_unit_id is None:
        return ()
    quoted = document.unit(quoted_structure_unit_id)
    children = tuple(document.unit(child_id) for child_id in quoted.child_ids)
    if (
        not children
        or any(child.kind is not CHSourceUnitKind.PARAGRAPH or child.label is None for child in children)
        or len({child.label for child in children}) != len(children)
    ):
        return ()
    return tuple(
        child.label
        for child in children
        if child.label is not None and marker_pattern.search(child.full_text) is not None
    )


def candidate_from_match(
    *,
    expression: LegalExpressionRef,
    clause: CHClauseUnit,
    parser_rule_id: str,
    target_work: LegalWorkRef,
    target_label: str | None,
    effect_date: date | None,
    payload: CHPayloadSurface | None,
    action: StructuralAction | None,
    supported: bool,
    matched_replacement: bool,
    language_code: str,
    source_manifestation_id: str | None = None,
    target_residual_ids: tuple[str, ...] = (),
    extra_residual_ids: tuple[str, ...] = (),
    allow_repeal_without_payload: bool = False,
    language_local: bool = False,
    construction_family: str = "whole_article_replace",
) -> CHLanguageOperationCandidate:
    temporal = CHTemporalSurface(
        effective_date=effect_date,
        derivation="source_event_metadata" if effect_date is not None else "unresolved",
        source_text=clause.text,
    )
    if len(set(extra_residual_ids)) != len(extra_residual_ids):
        raise ValueError("candidate residual IDs must be unique")
    if target_label is None:
        residuals = tuple(
            dict.fromkeys(
                (*extra_residual_ids, *(target_residual_ids or (f"ch.parser.{language_code}.target_unresolved",)))
            )
        )
        return CHLanguageOperationCandidate(
            expression=expression,
            clause=clause,
            parser_rule_id=parser_rule_id,
            action=action,
            target_candidates=(),
            temporal=temporal,
            payload=payload,
            disposition=CHCandidateDisposition.PATHOLOGY,
            residual_ids=residuals,
            construction_family=construction_family,
            source_manifestation_id=source_manifestation_id or expression.derived_id(),
        )
    if target_residual_ids:
        return CHLanguageOperationCandidate(
            expression=expression,
            clause=clause,
            parser_rule_id=parser_rule_id,
            action=action,
            target_candidates=(),
            temporal=temporal,
            payload=None,
            disposition=CHCandidateDisposition.PATHOLOGY,
            residual_ids=tuple(dict.fromkeys((*extra_residual_ids, *target_residual_ids))),
            construction_family=construction_family,
            source_manifestation_id=source_manifestation_id or expression.derived_id(),
        )
    target = CHTargetCandidate(
        target_work=target_work,
        address=LegalAddress((("section", target_label),)),
        level="section",
        source_basis=f"{language_code}.typed_article_reference",
    )
    if language_local:
        return CHLanguageOperationCandidate(
            expression=expression,
            clause=clause,
            parser_rule_id=parser_rule_id,
            action=None,
            target_candidates=(target,),
            temporal=temporal,
            payload=None,
            disposition=CHCandidateDisposition.LANGUAGE_LOCAL,
            residual_ids=extra_residual_ids,
            construction_family=construction_family,
            source_manifestation_id=source_manifestation_id or expression.derived_id(),
        )
    if extra_residual_ids:
        disposition = CHCandidateDisposition.BLOCKED
        residuals = extra_residual_ids
    elif not supported:
        disposition = CHCandidateDisposition.UNSUPPORTED_FAMILY
        residuals = (f"ch.parser.{language_code}.unsupported_action_family",)
    elif not matched_replacement:
        disposition = CHCandidateDisposition.BLOCKED
        residuals = (f"ch.parser.{language_code}.replacement_clause_unresolved",)
    elif effect_date is None:
        disposition = CHCandidateDisposition.BLOCKED
        residuals = (f"ch.parser.{language_code}.effective_date_unresolved",)
    elif payload is None:
        if allow_repeal_without_payload and action is StructuralAction.REPEAL:
            disposition = CHCandidateDisposition.READY
            residuals = ()
        else:
            disposition = CHCandidateDisposition.BLOCKED
            residuals = (f"ch.parser.{language_code}.payload_unowned",)
    elif payload.label != target_label:
        disposition = CHCandidateDisposition.BLOCKED
        residuals = (f"ch.parser.{language_code}.payload_target_mismatch",)
    else:
        disposition = CHCandidateDisposition.READY
        residuals = ()
    return CHLanguageOperationCandidate(
        expression=expression,
        clause=clause,
        parser_rule_id=parser_rule_id,
        action=action,
        target_candidates=(target,),
        temporal=temporal,
        payload=payload,
        disposition=disposition,
        residual_ids=residuals,
        construction_family=construction_family,
        source_manifestation_id=source_manifestation_id or expression.derived_id(),
    )
