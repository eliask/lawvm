"""Duplicate-preserving indexes for source-tree paths.

Multiplicity is an occurrence beside the path, never a synthetic segment of
the path. A real path that happens to look like a historical duplicate suffix
stays that path and stays in the index.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TypeVar, final
from collections.abc import Callable, Iterable

T = TypeVar("T")
SourcePath = tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourcePathOccurrence:
    """One indexed source occurrence: the original path and which time it occurred.

    ``occurrence`` is the 0-based position of this path among equal paths in
    input order. It is not a path segment and it is not a legal address.
    """

    source_path: SourcePath
    occurrence: int

    def __post_init__(self) -> None:
        path = tuple(self.source_path)
        if any(type(part) is not str for part in path):
            raise TypeError("SourcePathOccurrence.source_path must contain strings")
        if type(self.occurrence) is not int or self.occurrence < 0:
            raise ValueError("SourcePathOccurrence.occurrence must be a non-negative integer")
        object.__setattr__(self, "source_path", path)


def duplicate_preserving_source_path_index(
    items: Iterable[T],
    *,
    path_of: Callable[[T], SourcePath],
    duplicate_id_of: Callable[[T], str] | None = None,
    duplicate_segment_prefix: str = "source-duplicate",
) -> dict[SourcePathOccurrence, T]:
    """Index items by original source path and occurrence without dropping duplicates.

    ``duplicate_id_of`` and ``duplicate_segment_prefix`` remain in the signature
    so existing callers do not pass an unknown argument. They are not written
    into ``source_path``. Occurrence identity is input order, not a suffix in
    the path namespace.
    """

    del duplicate_id_of, duplicate_segment_prefix
    item_tuple = tuple(items)
    paths = tuple(tuple(str(part) for part in path_of(item)) for item in item_tuple)
    seen_by_path: Counter[SourcePath] = Counter()
    indexed: dict[SourcePathOccurrence, T] = {}
    for item, path in zip(item_tuple, paths, strict=True):
        occurrence = seen_by_path[path]
        seen_by_path[path] += 1
        indexed[SourcePathOccurrence(source_path=path, occurrence=occurrence)] = item
    return indexed
