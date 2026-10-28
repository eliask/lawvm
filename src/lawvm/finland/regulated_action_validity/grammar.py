"""One parser for the regulated-action validity condition.

The cue ``voimassaoloaika`` is a prefilter. Binding the typed fields is
the parse. Lexical date and year-range tests are module-scope classifiers
with bounded quantifiers. This module does not emit an expiry instant and
does not decide an FPCP disposition.
"""

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.regulated_action_validity.types import (
    Absence,
    ActionSpan,
    AffectedScope,
    CalendarBounds,
    CoordinationKind,
    ExternalCondition,
    FamilyLabel,
    LifecycleClass,
    Modality,
    ModalityKind,
    Polarity,
    Qualifier,
    QualifierClass,
    Referent,
    ReferentStatus,
    RegulatedActions,
    RegulatedSubject,
    SemanticValue,
    TemporalRelation,
    TemporalRelationKind,
    TextSpan,
    Voice,
)

_ISO_DATE_RE = compile_classifier_regex(
    r"\d{4}-\d{2}-\d{2}",
    classifier_id="fi.regulated_action_validity.iso_date",
)
_DOT_DATE_RE = compile_classifier_regex(
    r"\d{1,2}\.\d{1,2}\.\d{4}",
    classifier_id="fi.regulated_action_validity.dot_date",
)
_YEAR_RANGE_RE = compile_classifier_regex(
    r"\d{4}[\u2013-]\d{4}",
    classifier_id="fi.regulated_action_validity.year_range",
)

LEXICAL_PATTERNS: tuple[tuple[str, object], ...] = (
    ("iso_date", _ISO_DATE_RE),
    ("dot_date", _DOT_DATE_RE),
    ("year_range", _YEAR_RANGE_RE),
)

_EXCEPTION_CUES = frozenset({"jos", "kun", "jollei", "ellei"})

SENTENCE_1 = ") ja sen toimeenpanosta."
SENTENCE_2 = (
    "Luonnonhaittakorvaus on osa Euroopan komission hyväksymää "
    "Suomen yhteisen maatalouspolitiikan strategiasuunnitelmaa "
    "vuosille 2023\u20132027."
)
SENTENCE_3 = (
    "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
    "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
    "osoitettujen varojen rajoissa."
)
QUOTATION = f"{SENTENCE_1} {SENTENCE_2} {SENTENCE_3}"
ANTECEDENT_PHRASE = (
    "Suomen yhteisen maatalouspolitiikan strategiasuunnitelmaa"
)
BUDGET_QUALIFIER = (
    "valtion talousarviossa osoitettujen varojen rajoissa"
)
_SUBJECT = "Luonnonhaittakorvausta"
_REFERENT = "strategiasuunnitelman"
_CUE = "voimassaoloaikana"


def voimassaoloaika_prefilter(text: str) -> bool:
    """Necessary cue. A hit does not establish the family."""

    return "voimassaoloaika" in text.casefold()


def quotation_form(text: str) -> bool:
    """True when ``text`` is the pinned quotation plus optional whitespace."""

    if not text.startswith(QUOTATION):
        return False
    return text[len(QUOTATION):].strip() == ""


def _span(text: str, start: int, end: int, role: str, reason: str) -> TextSpan:
    return TextSpan(
        start=start,
        end=end,
        text=text[start:end],
        role=role,
        reason=reason,
    )


def layout_tail(text: str) -> tuple[TextSpan, ...]:
    """Partition one tail into sentences and the whitespace between them."""

    spans: list[TextSpan] = []
    length = len(text)
    index = 0
    while index < length:
        if text[index].isspace():
            end = index + 1
            while end < length and text[end].isspace():
                end += 1
            if index == 0:
                reason = "leading_whitespace"
            elif end == length:
                reason = "trailing_whitespace"
            else:
                reason = "whitespace_between_sentences"
            spans.append(
                _span(text, index, end, "unconsumed_whitespace", reason)
            )
            index = end
            continue
        end = index
        while end < length and not (
            text[end] == "."
            and (end + 1 == length or text[end + 1].isspace())
        ):
            end += 1
        if end < length and text[end] == ".":
            end += 1
        sentence = text[index:end]
        if sentence == SENTENCE_1:
            role, reason = (
                "unconsumed_sentence_1",
                "definition_continuation",
            )
        elif sentence == SENTENCE_2:
            role, reason = (
                "unconsumed_sentence_2",
                "plan_membership_antecedent",
            )
        elif sentence == SENTENCE_3:
            role, reason = (
                "consumed_sentence_3",
                "regulated_action_condition",
            )
        elif voimassaoloaika_prefilter(sentence):
            role, reason = ("family_sentence", "prefilter_sentence")
        else:
            role, reason = ("other_sentence", "not_this_family")
        spans.append(_span(text, index, end, role, reason))
        index = end
    return tuple(spans)


def layout_covers(spans: tuple[TextSpan, ...], length: int) -> bool:
    cursor = 0
    for span in spans:
        if span.start != cursor or span.end < span.start:
            return False
        cursor = span.end
    return cursor == length


def _tokens(sentence: str, base: int) -> list[tuple[str, int, int]]:
    found: list[tuple[str, int, int]] = []
    index = 0
    length = len(sentence)
    while index < length:
        while index < length and sentence[index].isspace():
            index += 1
        if index >= length:
            break
        end = index
        while end < length and not sentence[end].isspace():
            end += 1
        piece_end = end
        piece = sentence[index:end]
        if piece.endswith(".") and len(piece) > 1:
            piece = piece[:-1]
            piece_end -= 1
        if piece:
            found.append((piece, base + index, base + piece_end))
        index = end
    return found


def _lifecycle_subject(text: str) -> bool:
    head = text.casefold().lstrip()
    return (
        head.startswith("tämä laki")
        or head.startswith("tämä asetus")
        or head.startswith("tämä säännös")
    )


def commencement_shape(text: str) -> bool:
    lowered = text.casefold()
    return (
        "tulee voimaan" in lowered
        or "tulevat voimaan" in lowered
        or "tuli voimaan" in lowered
    )


def fixed_term_expiry_shape(text: str) -> bool:
    """Bounded observation of ``on voimassa … päivään``. Not an expiry proof."""

    lowered = text.casefold()
    start = lowered.find("on voimassa")
    if start < 0:
        return False
    return "päivään" in lowered[start:start + 80]


def lifecycle_owner_rule_id(text: str) -> str | None:
    """Name the existing owner when this family must leave the span alone."""

    if commencement_shape(text) and not voimassaoloaika_prefilter(text):
        return "meta_parse:commencement"
    if fixed_term_expiry_shape(text) and not voimassaoloaika_prefilter(text):
        return "meta_parse:expiry"
    if _lifecycle_subject(text) and not voimassaoloaika_prefilter(text):
        return "lifecycle_subject"
    return None


def _token_span(
    token: tuple[str, int, int],
    *,
    role: str,
    reason: str,
) -> TextSpan:
    lemma, start, end = token
    return TextSpan(
        start=start,
        end=end,
        text=lemma,
        role=role,
        reason=reason,
    )


def _absolute_span(
    sentence: str,
    base: int,
    start: int,
    end: int,
    *,
    role: str,
    reason: str,
) -> TextSpan:
    """Span text is the source slice, not a rejoined token string."""

    local_start = start - base
    local_end = end - base
    return TextSpan(
        start=start,
        end=end,
        text=sentence[local_start:local_end],
        role=role,
        reason=reason,
    )


def _calendar_violation(tokens: list[tuple[str, int, int]]) -> bool:
    for index, (token, _start, _end) in enumerate(tokens):
        if any(character.isdigit() for character in token):
            if (
                _ISO_DATE_RE.fullmatch(token) is not None
                or _DOT_DATE_RE.fullmatch(token) is not None
                or _YEAR_RANGE_RE.fullmatch(token) is not None
            ):
                return True
        if token.isdigit() and index + 1 < len(tokens):
            if tokens[index + 1][0].casefold() == "päivänä":
                return True
    return False


def _exception_span(
    sentence: str,
    base: int,
    tokens: list[tuple[str, int, int]],
) -> TextSpan | None:
    for index, token in enumerate(tokens):
        lemma = token[0].casefold()
        if lemma in _EXCEPTION_CUES:
            return _token_span(
                token, role="exception", reason="exception_cue"
            )
        if (
            lemma == "edellyttäen"
            and index + 1 < len(tokens)
            and tokens[index + 1][0].casefold() == "että"
        ):
            return _absolute_span(
                sentence,
                base,
                token[1],
                tokens[index + 1][2],
                role="exception",
                reason="exception_cue",
            )
    return None


def _antecedent_span(sentence_2: TextSpan | None) -> TextSpan | None:
    if sentence_2 is None:
        return None
    start = sentence_2.text.find(ANTECEDENT_PHRASE)
    if start < 0:
        return None
    if sentence_2.text.find(ANTECEDENT_PHRASE, start + 1) >= 0:
        return None
    absolute = sentence_2.start + start
    end = absolute + len(ANTECEDENT_PHRASE)
    return TextSpan(
        start=absolute,
        end=end,
        text=ANTECEDENT_PHRASE,
        role="antecedent_noun",
        reason="cited_unconsumed_antecedent",
    )


def _antecedent_count(sentence_2: TextSpan | None) -> int:
    if sentence_2 is None:
        return 0
    return sentence_2.text.count(ANTECEDENT_PHRASE)


def bind_family_sentence(
    sentence: str,
    base: int,
    sentence_2: TextSpan | None,
) -> tuple[SemanticValue | None, tuple[str, ...]]:
    """Bind one family sentence. Does not decide the check terminal."""

    tokens = _tokens(sentence, base)
    if not tokens:
        return None, ("cue_only",)
    cue_indexes = [
        index
        for index, (lemma, _start, _end) in enumerate(tokens)
        if "voimassaoloaika" in lemma.casefold()
    ]
    if len(cue_indexes) != 1:
        return None, ("external_condition_unbound",)
    cue_index = cue_indexes[0]
    cue = tokens[cue_index]
    if cue[0] != _CUE:
        return None, ("cue_only",)
    if cue_index == 0:
        return None, ("cue_only",)

    violations: list[str] = []
    if _calendar_violation(tokens):
        violations.append("calendar_token_in_condition")
    exception = _exception_span(sentence, base, tokens)
    if exception is not None:
        violations.append("exception_present")

    modal_index: int | None = None
    polarity = Polarity.AFFIRMATIVE
    kind = ModalityKind.PERMISSION
    voice = Voice.PASSIVE
    cue_text = ""
    cue_bounds = (tokens[0][1], tokens[0][2])
    scan_limit = cue_index
    for index in range(scan_limit):
        lemma = tokens[index][0]
        if lemma == "ei" and index + 1 < scan_limit:
            nxt = tokens[index + 1][0]
            if nxt in {"voida", "voidaan"}:
                modal_index = index
                polarity = Polarity.NEGATIVE
                cue_text = f"{lemma} {nxt}"
                cue_bounds = (tokens[index][1], tokens[index + 1][2])
                violations.append("negation_present")
                break
        if lemma == "voidaan":
            modal_index = index
            polarity = Polarity.AFFIRMATIVE
            kind = ModalityKind.PERMISSION
            voice = Voice.PASSIVE
            cue_text = lemma
            cue_bounds = (tokens[index][1], tokens[index][2])
            break
        if lemma == "tulee":
            modal_index = index
            kind = ModalityKind.OBLIGATION
            voice = Voice.UNSPECIFIED
            cue_text = lemma
            cue_bounds = (tokens[index][1], tokens[index][2])
            violations.append("modality_not_permission")
            break
    if modal_index is None:
        return None, tuple(dict.fromkeys((*violations, "modality_unbound")))

    if polarity is Polarity.NEGATIVE:
        action_start = modal_index + 2
    else:
        action_start = modal_index + 1
    subject_tokens = tokens[:modal_index]
    if not subject_tokens:
        return None, tuple(dict.fromkeys((*violations, "subject_unbound")))
    subject_span = _absolute_span(
        sentence,
        base,
        subject_tokens[0][1],
        subject_tokens[-1][2],
        role="regulated_subject",
        reason="source_noun_phrase",
    )
    subject_text = subject_span.text
    if _lifecycle_subject(subject_text):
        return None, ("lifecycle_subject",)

    referent = tokens[cue_index - 1]
    action_tokens = tokens[action_start:cue_index - 1]
    right = tokens[cue_index + 1:]
    actions: list[ActionSpan] = []
    coordination = CoordinationKind.NONE
    coordination_span: TextSpan | None = None
    both_attached = False
    if (
        len(action_tokens) == 3
        and action_tokens[1][0] in {"ja", "tai"}
    ):
        coordination = (
            CoordinationKind.JA
            if action_tokens[1][0] == "ja"
            else CoordinationKind.TAI
        )
        coordination_span = _token_span(
            action_tokens[1],
            role="coordination",
            reason="source_coordination",
        )
        both_attached = True
        for token in (action_tokens[0], action_tokens[2]):
            actions.append(
                ActionSpan(
                    lemma=token[0],
                    span=_token_span(
                        token, role="regulated_action", reason="source_verb"
                    ),
                    adjunct_attached=True,
                )
            )
        if coordination is not CoordinationKind.JA:
            violations.append("coordination_mismatch")
    elif (
        len(action_tokens) == 1
        and len(right) >= 2
        and right[0][0] in {"ja", "tai"}
    ):
        coordination = (
            CoordinationKind.JA if right[0][0] == "ja" else CoordinationKind.TAI
        )
        coordination_span = _token_span(
            right[0], role="coordination", reason="source_coordination"
        )
        actions.append(
            ActionSpan(
                lemma=action_tokens[0][0],
                span=_token_span(
                    action_tokens[0],
                    role="regulated_action",
                    reason="source_verb",
                ),
                adjunct_attached=True,
            )
        )
        actions.append(
            ActionSpan(
                lemma=right[1][0],
                span=_token_span(
                    right[1], role="regulated_action", reason="source_verb"
                ),
                adjunct_attached=False,
            )
        )
        both_attached = False
        violations.append("adjunct_single_verb")
        right = right[2:]
    else:
        violations.append("actions_unbound")

    if not both_attached and "adjunct_single_verb" not in violations:
        if "actions_unbound" not in violations:
            violations.append("actions_unbound")

    if right:
        qualifier_span = _absolute_span(
            sentence,
            base,
            right[0][1],
            right[-1][2],
            role="qualifier",
            reason="source_qualifier",
        )
        qualifier_text = qualifier_span.text
    else:
        qualifier_span = None
        qualifier_text = ""
    qualifiers: tuple[Qualifier, ...] = ()
    if qualifier_text == BUDGET_QUALIFIER and qualifier_span is not None:
        qualifiers = (
            Qualifier(
                text=qualifier_text,
                span=qualifier_span,
                qualifier_class=QualifierClass.BUDGET_LIMIT,
            ),
        )
    elif qualifier_text == "":
        violations.append("qualifier_absent")
    else:
        violations.append("qualifier_replaced")
        if qualifier_span is not None:
            qualifiers = (
                Qualifier(
                    text=qualifier_text,
                    span=qualifier_span,
                    qualifier_class=QualifierClass.OTHER,
                ),
            )

    antecedent = _antecedent_span(sentence_2)
    if referent[0] == _REFERENT:
        count = _antecedent_count(sentence_2)
        if count == 1 and antecedent is not None:
            referent_status = ReferentStatus.SOURCE_DESCRIBED
        elif count > 1:
            referent_status = ReferentStatus.UNRESOLVED
            antecedent = None
            violations.append("antecedent_not_unique")
        else:
            referent_status = ReferentStatus.UNRESOLVED
            antecedent = None
            violations.append("antecedent_missing")
    else:
        referent_status = ReferentStatus.UNRESOLVED
        antecedent = None
        violations.append("referent_swap")

    if subject_text != _SUBJECT:
        violations.append("subject_not_witness")
    if tuple(action.lemma for action in actions) != ("myöntää", "maksaa"):
        if "actions_unbound" not in violations:
            violations.append("actions_not_witness")

    modality_span = _absolute_span(
        sentence,
        base,
        cue_bounds[0],
        cue_bounds[1],
        role="modality",
        reason="surface_cue",
    )
    cue_text = modality_span.text
    value = SemanticValue(
        family=FamilyLabel.REGULATED_ACTION_VALIDITY_CONDITION,
        regulated_subject=RegulatedSubject(
            text=subject_text,
            span=subject_span,
        ),
        regulated_actions=RegulatedActions(
            actions=tuple(actions),
            coordination=coordination,
            coordination_span=coordination_span,
        ),
        modality=Modality(
            kind=kind,
            polarity=polarity,
            voice=voice,
            cue=cue_text,
            cue_span=modality_span,
        ),
        negation=polarity,
        exception=Absence.ABSENT if exception is None else exception,
        qualifiers=qualifiers,
        external_condition=ExternalCondition(
            predicate_cue=_CUE,
            cue_span=_token_span(cue, role="predicate_cue", reason="source_cue"),
            adjunct_span=_absolute_span(
                sentence,
                base,
                referent[1],
                cue[2],
                role="external_condition",
                reason="validity_adjunct",
            ),
        ),
        referent=Referent(
            source_phrase=referent[0],
            span=_token_span(
                referent, role="referent", reason="source_genitive"
            ),
            antecedent_span=antecedent,
            referent_status=referent_status,
            instrument_id=None,
        ),
        temporal_relation=TemporalRelation(
            kind=TemporalRelationKind.DURING_EXTERNAL_VALIDITY,
            calendar_bounds=CalendarBounds.ABSENT,
        ),
        affected_scope=AffectedScope.REGULATED_ACTIONS_IN_CLAUSE,
        lifecycle_class=LifecycleClass.REGULATED_ACTION_CONDITION,
    )
    return value, tuple(dict.fromkeys(violations))


def family_sentence_span(
    layout: tuple[TextSpan, ...],
) -> TextSpan | None:
    matches = [
        span
        for span in layout
        if span.role in {"consumed_sentence_3", "family_sentence"}
    ]
    if len(matches) != 1:
        return None
    return matches[0]


def sentence_2_span(layout: tuple[TextSpan, ...]) -> TextSpan | None:
    matches = [
        span for span in layout if span.role == "unconsumed_sentence_2"
    ]
    if len(matches) == 1:
        return matches[0]
    for span in layout:
        if span.role == "other_sentence" and ANTECEDENT_PHRASE in span.text:
            return span
    return None
