"""The capability-split regex constructors in ``lawvm.core.regex_safety``.

A lexeme decides what one isolated string is; a scanner splits running text
into named tokens; a literal locator finds an exact needle under a uniqueness
policy. Each refuses the shapes outside its capability at construction.
"""

import re

import pytest

from lawvm.core.regex_safety import (
    LiteralPolicy,
    ScanToken,
    compile_lexeme_regex,
    compile_scanner_regex,
    literal_locator,
)


# --- lexeme ---
def test_lexeme_fullmatches_only_the_whole_value() -> None:
    year = compile_lexeme_regex(r"(?P<year>\d{4})-(?P<month>\d{2})", lexeme_id="test.year_month")
    m = year.fullmatch("2024-05")
    assert m is not None and m.group("year") == "2024"
    assert year.fullmatch("x2024-05") is None
    assert year.fullmatch("2024-05 ") is None


def test_lexeme_has_no_search_surface() -> None:
    label = compile_lexeme_regex(r"\d+[a-z]?", lexeme_id="test.label")
    assert not hasattr(label, "search") and not hasattr(label, "finditer")


@pytest.mark.parametrize("pattern", [r"a.*", r"(?:x.)+", r"[0-9].{0,40}", r"(?s:.)+?b"])
def test_lexeme_rejects_a_repeated_wildcard(pattern: str) -> None:
    with pytest.raises(ValueError, match="repeats a wildcard"):
        compile_lexeme_regex(pattern, lexeme_id="test.wildcard")


def test_lexeme_allows_a_single_wildcard() -> None:
    assert compile_lexeme_regex(r"a.b", lexeme_id="test.one_any").fullmatch("a-b") is not None


def test_lexeme_runs_the_safety_lint() -> None:
    with pytest.raises(ValueError, match="unsafe lexeme regex"):
        compile_lexeme_regex(r"(a+)+$", lexeme_id="test.nested")


# --- scanner ---
_SCAN = compile_scanner_regex(
    r"(?P<number>\d+[a-z]?)|(?P<section>§)|(?P<word>[^\W\d_]+)|(?P<punct>[.,:;()])",
    flags=re.IGNORECASE,
    scanner_id="test.coordinates",
)


def test_scanner_yields_named_kinds_with_spans() -> None:
    assert _SCAN.tokens("12 a §, luku") == (
        ScanToken(kind="number", start=0, end=2),
        ScanToken(kind="word", start=3, end=4),
        ScanToken(kind="section", start=5, end=6),
        ScanToken(kind="punct", start=6, end=7),
        ScanToken(kind="word", start=8, end=12),
    )


def test_scanner_skips_characters_no_group_names() -> None:
    assert _SCAN.tokens("  ~  ") == ()


@pytest.mark.parametrize(
    "pattern",
    [r"\d+|(?P<word>[a-z]+)", r"(?P<a>\d+)x|(?P<b>[a-z]+)", r"(\d+)|(?P<b>[a-z]+)", r"[a-z]+"],
)
def test_scanner_requires_each_alternative_to_be_one_named_group(pattern: str) -> None:
    with pytest.raises(ValueError, match="named group"):
        compile_scanner_regex(pattern, scanner_id="test.bad_scanner")


def test_scanner_rejects_an_empty_token_at_scan_time() -> None:
    scanner = compile_scanner_regex(r"(?P<maybe>a?)", scanner_id="test.empty")
    with pytest.raises(ValueError, match="empty token"):
        scanner.tokens("b")


# --- literal locator ---
def test_unique_locator_is_satisfied_by_exactly_one_occurrence() -> None:
    loc = literal_locator("vuoden", LiteralPolicy.UNIQUE)
    one = loc.locate("vuoden 2020 alusta")
    assert one.satisfied and one.occurrences == ((0, 6),)
    two = loc.locate("vuoden 2020 ja vuoden 2021")
    assert not two.satisfied and two.occurrences == ((0, 6), (15, 21))
    assert not loc.locate("ei osumaa").satisfied


def test_each_locator_finds_non_overlapping_occurrences_left_to_right() -> None:
    loc = literal_locator("aa", LiteralPolicy.EACH)
    found = loc.locate("aaaa a aa")
    assert found.satisfied and found.occurrences == ((0, 2), (2, 4), (7, 9))
    assert not loc.locate("a").satisfied


def test_locator_treats_regex_metacharacters_literally() -> None:
    loc = literal_locator("1.2 (a)", LiteralPolicy.UNIQUE)
    assert loc.locate("see 1.2 (a) here").occurrences == ((4, 11),)
    assert loc.locate("see 1x2 (a) here").occurrences == ()


def test_locator_needs_a_literal_and_a_policy() -> None:
    with pytest.raises(ValueError):
        literal_locator("", LiteralPolicy.UNIQUE)
