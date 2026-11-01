from dataclasses import dataclass

from lawvm.core.source_path_index import (
    SourcePathOccurrence,
    duplicate_preserving_source_path_index,
)


@dataclass(frozen=True)
class _SourceRow:
    path: tuple[str, ...]
    source_id: str = ""


def test_duplicate_preserving_source_path_index_keeps_unique_paths_plain() -> None:
    row = _SourceRow(path=("prov:1",), source_id="S1")

    assert duplicate_preserving_source_path_index(
        [row],
        path_of=lambda item: item.path,
        duplicate_id_of=lambda item: item.source_id,
    ) == {SourcePathOccurrence(source_path=("prov:1",), occurrence=0): row}


def test_duplicate_preserving_source_path_index_keeps_duplicate_paths_intact() -> None:
    first = _SourceRow(path=("prov:1",), source_id="S1")
    second = _SourceRow(path=("prov:1",), source_id="S1A")

    indexed = duplicate_preserving_source_path_index(
        [first, second],
        path_of=lambda item: item.path,
        duplicate_id_of=lambda item: item.source_id,
    )

    assert indexed == {
        SourcePathOccurrence(source_path=("prov:1",), occurrence=0): first,
        SourcePathOccurrence(source_path=("prov:1",), occurrence=1): second,
    }
    assert {key.source_path for key in indexed} == {("prov:1",)}


def test_duplicate_preserving_source_path_index_uses_ordinals_without_ids() -> None:
    first = _SourceRow(path=("prov:1",))
    second = _SourceRow(path=("prov:1",))

    assert tuple(
        duplicate_preserving_source_path_index(
            [first, second],
            path_of=lambda item: item.path,
            duplicate_id_of=lambda item: item.source_id,
        )
    ) == (
        SourcePathOccurrence(source_path=("prov:1",), occurrence=0),
        SourcePathOccurrence(source_path=("prov:1",), occurrence=1),
    )


def test_duplicate_preserving_source_path_index_keeps_paths_that_match_suffix_text() -> None:
    paths = (
        ("a",),
        ("a",),
        ("a", "source-duplicate:ordinal:1"),
        ("a", "source-duplicate:ordinal:1", "source-duplicate:ordinal:0"),
    )

    indexed = duplicate_preserving_source_path_index(
        tuple(enumerate(paths)),
        path_of=lambda item: item[1],
    )

    assert sorted(ordinal for ordinal, _path in indexed.values()) == [0, 1, 2, 3]
    assert [key.source_path for key in indexed] == list(paths)
    assert [key.occurrence for key in indexed] == [0, 1, 0, 0]
