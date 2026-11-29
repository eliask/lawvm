"""The Finnish amendment grammar owns coordinated chapter, part and section targets."""
from lawvm.finland.johtolause.api import parse_clause


def test_extract_grouped_container_targets_chapter_list() -> None:
    johto = "kumotaan 3, 4, 6 ja 7 luku"
    assert [op.code() for op in parse_clause(johto).parsed_ops] == ["K L 3", "K L 4", "K L 6", "K L 7"]


def test_extract_grouped_container_targets_empty_when_no_match() -> None:
    johto = "muutetaan 3 § seuraavasti"
    assert [op.code() for op in parse_clause(johto).parsed_ops] == ["M P 3"]


def test_extract_grouped_container_targets_part_noun() -> None:
    johto = "kumotaan 2 ja 3 osa"
    assert [op.code() for op in parse_clause(johto).parsed_ops] == ["K O 2", "K O 3"]


def test_expand_numeric_section_list_simple_list() -> None:
    assert [op.number for op in parse_clause("muutetaan 1, 2, 3 §").parsed_ops] == ["1", "2", "3"]


def test_expand_numeric_section_list_range() -> None:
    assert [op.number for op in parse_clause("muutetaan 5-8 §").parsed_ops] == ["5", "6", "7", "8"]


def test_expand_numeric_section_list_mixed() -> None:
    assert [op.number for op in parse_clause("muutetaan 1, 3-5, 7 §").parsed_ops] == ["1", "3", "4", "5", "7"]


def test_expand_numeric_section_list_ja_separator() -> None:
    assert [op.number for op in parse_clause("muutetaan 2 ja 4 §").parsed_ops] == ["2", "4"]


