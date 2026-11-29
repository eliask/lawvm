"""UK whole-Act admission rules.

An untyped whole-Act effect is admitted only for the closed sentence form
"The whole Act is repealed." A typed whole-Act repeal needs an exact,
unqualified source instruction naming the whole Act or its affected title.
Table-bearing source is left to the table compiler because a surrounding
table does not bind a repeal extent to this effect's target. A whole-Act word
patch needs a bare all-occurrences substitution.
"""

from lawvm.core.regex_safety import compile_classifier_regex

UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID = (
    "uk_effect_simple_whole_act_all_occurrences_substitution_text_patch"
)

# The instruction's own number or letter ("2", "12A", "(b)", "aa", "iv").
_INSTRUCTION_ENUMERATOR_RE = compile_classifier_regex(
    r"\(?(?:[0-9]{1,4}[A-Z]{0,3}|[a-z]{1,2}|[ivxlcdm]{1,6})\)?",
    classifier_id="uk_legislation.whole_act_text_patch.instruction_enumerator_re",
    enable_prefilter=False,
)
_WHOLE_ACT_REPEAL_SENTENCE_RE = compile_classifier_regex(
    r"[Tt]he whole Act is repealed ?\.?",
    classifier_id="uk_legislation.whole_act_text_patch.whole_act_repeal_sentence_re",
    enable_prefilter=False,
)
_CLOSED_ACT_TITLE_RE = compile_classifier_regex(
    r"[A-Z][^.;“”\"]{0,220}? Act (?:1[0-9]{3}|20[0-9]{2})",
    classifier_id="uk_legislation.whole_act_text_patch.closed_act_title_re",
    enable_prefilter=False,
)
# The words after "for": quoted words, an all-occurrences phrase, and the
# quoted substitute, closing the sentence or the list item ("; and").
_ALL_OCCURRENCES_SUBSTITUTION = (
    r"[“\"](?P<original>[^”\"']{1,240})[”\"] "
    r"(?:"
    r"in each place where (?:those words|that word) occurs?"
    r"|\(?in each place\)?"
    r"|wherever (?:it|they|those words|that word) occurs?"
    r") substitute [“\"](?P<replacement>[^”\"']{1,240})[”\"] ?(?:\.|;|; and|; or)?"
)
_TITLED_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RE = compile_classifier_regex(
    r"[Ii]n the (?P<title>[A-Z][^.;“”\"]{0,220}? Act (?:1[0-9]{3}|20[0-9]{2})),? for "
    + _ALL_OCCURRENCES_SUBSTITUTION,
    classifier_id="uk_legislation.whole_act_text_patch.titled_whole_act_all_occurrences_substitution_re",
    enable_prefilter=False,
)
_TARGET_CARRIED_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RE = compile_classifier_regex(
    r"[Ff]or " + _ALL_OCCURRENCES_SUBSTITUTION,
    classifier_id="uk_legislation.whole_act_text_patch.target_carried_whole_act_all_occurrences_substitution_re",
    enable_prefilter=False,
)
# Lower-case words a short title may contain.  Any other lower-case word in the
# title slot ("other than", "except", "as inserted by") is a carve-out, not a
# title.
_SHORT_TITLE_CONNECTIVES = frozenset({"and", "for", "in", "of", "on", "the", "to", "with"})


def _instruction_sentences(text: str | None) -> tuple[str, ...]:
    """Return the normalized instruction, and it without each of up to two
    leading enumerators (a paragraph number and its sub-paragraph label)."""
    sentences = [" ".join(str(text or "").split())]
    for _ in range(2):
        head, _, rest = sentences[-1].partition(" ")
        if not rest or _INSTRUCTION_ENUMERATOR_RE.fullmatch(head) is None:
            break
        sentences.append(rest)
    return tuple(sentences)


def _is_short_title(title: str) -> bool:
    if title.count("(") != title.count(")"):
        return False
    for word in title.replace(",", " ").replace("(", " ").replace(")", " ").split():
        if not (word[0].isupper() or word[0].isdigit() or word in _SHORT_TITLE_CONNECTIVES):
            return False
    return True


def _is_simple_all_occurrences_substitution(sentence: str) -> bool:
    if _TARGET_CARRIED_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RE.fullmatch(sentence) is not None:
        return True
    titled = _TITLED_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RE.fullmatch(sentence)
    return titled is not None and _is_short_title(titled.group("title"))


def explicit_whole_act_repeal_sentence(text: str | None) -> bool:
    """Return True when the instruction is exactly "The whole Act is repealed."."""
    return any(
        _WHOLE_ACT_REPEAL_SENTENCE_RE.fullmatch(sentence) is not None
        for sentence in _instruction_sentences(text)
    )


def explicit_unqualified_whole_act_repeal(
    text: str | None, affected_title: str | None
) -> bool:
    """Return True for a closed repeal sentence that names the whole target.

    Exact matching leaves savings, territorial limits, exceptions, and table
    rows unadmitted. A final ``(repealed)`` on the feed title is publication
    status metadata; the source still has to name the remaining title exactly.
    """
    accepted = {"the whole act is repealed"}
    title = " ".join(str(affected_title or "").split())
    if title.casefold().endswith(" (repealed)"):
        title = title[: -len(" (repealed)")]
    if (
        title
        and _CLOSED_ACT_TITLE_RE.fullmatch(title) is not None
        and _is_short_title(title)
    ):
        title = title.casefold()
        accepted.update(
            {
                f"the {title} is repealed",
                f"the {title} ceases to have effect",
            }
        )
    return any(
        sentence.casefold().removesuffix(".").rstrip() in accepted
        for sentence in _instruction_sentences(text)
    )


def simple_whole_act_all_occurrences_substitution(text: str | None) -> bool:
    """Return True when the instruction is exactly a bare all-occurrences substitution."""
    return any(
        _is_simple_all_occurrences_substitution(sentence)
        for sentence in _instruction_sentences(text)
    )
