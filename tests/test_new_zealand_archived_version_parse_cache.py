"""The dry-run archived-version memo is not locator-only.

Locators are date-rewritten URLs. A second ``NZArchivedVersion`` with the same
locator and a different ``version_id`` must be parsed from its own bytes, and a
cache miss must keep the text ``parse_nz_source_document`` produces.
"""

from __future__ import annotations

from lawvm.new_zealand.dry_run import _parse_archived_version
from lawvm.new_zealand.source_tree import NZSourceDocument, parse_nz_source_document
from lawvm.new_zealand.version_diff import NZArchivedVersion

_LOCATOR = "https://www.legislation.govt.nz/act/public/1957/0087/latest/whole.html"


class _BytesArchive:
    def __init__(self, payloads: dict[str, bytes | None]) -> None:
        self.payloads = payloads
        self.gets: list[str] = []

    def get(self, locator: str) -> bytes | None:
        self.gets.append(locator)
        return self.payloads[locator]


def _act(sentence: str) -> bytes:
    return (
        "<act>"
        "<body><prov id='S1'><label>1</label>"
        "<prov.body><para><text>"
        f"{sentence}"
        "</text></para></prov.body></prov></body></act>"
    ).encode()


def _node_text(document: NZSourceDocument) -> tuple[tuple[str, str], ...]:
    return tuple((node.kind, node.text) for node in document.nodes)


def test_same_locator_different_version_id_does_not_reuse_the_first_document() -> None:
    shared = _act("This Act is the first consolidation.")
    archive = _BytesArchive({_LOCATOR: shared})
    cache: dict[str, NZSourceDocument | None] = {}
    first_version = NZArchivedVersion(version_id="act_public_1957_0087_en_2020-01-01", xml_locator=_LOCATOR)
    second_version = NZArchivedVersion(version_id="act_public_1957_0087_en_2024-06-01", xml_locator=_LOCATOR)

    first = _parse_archived_version(archive, first_version, cache)
    second = _parse_archived_version(archive, second_version, cache)

    assert first is not None and second is not None
    assert second is not first
    assert first.version_id == first_version.version_id
    assert second.version_id == second_version.version_id
    direct_second = parse_nz_source_document(
        shared,
        xml_locator=_LOCATOR,
        version_id=second_version.version_id,
    )
    assert _node_text(second) == _node_text(direct_second)
    assert archive.gets == [_LOCATOR, _LOCATOR]

    archive.payloads[_LOCATOR] = _act("This Act is the later consolidation.")
    later = _parse_archived_version(archive, second_version, cache)
    assert later is second
    assert archive.gets == [_LOCATOR, _LOCATOR]
    kept = "".join(text for _kind, text in _node_text(later))
    assert "first consolidation" in kept
    assert "later consolidation" not in kept


def test_cache_miss_keeps_direct_parse_text_for_distinct_bytes() -> None:
    first_bytes = _act("Alpha consolidation text.")
    second_bytes = _act("Beta consolidation text.")
    archive = _BytesArchive({_LOCATOR: first_bytes})
    cache: dict[str, NZSourceDocument | None] = {}
    first_version = NZArchivedVersion(version_id="v-alpha", xml_locator=_LOCATOR, version_date="2020-01-01")
    second_version = NZArchivedVersion(version_id="v-beta", xml_locator=_LOCATOR, version_date="2024-06-01")
    other_locator = "https://www.legislation.govt.nz/act/public/1957/0087/1.0/whole.html"
    archive.payloads[other_locator] = second_bytes
    same_id_other_locator = NZArchivedVersion(version_id="v-alpha", xml_locator=other_locator)

    first = _parse_archived_version(archive, first_version, cache)
    archive.payloads[_LOCATOR] = second_bytes
    second = _parse_archived_version(archive, second_version, cache)
    other = _parse_archived_version(archive, same_id_other_locator, cache)
    again = _parse_archived_version(archive, first_version, cache)

    assert first is not None and second is not None and other is not None
    assert again is first
    assert second is not first
    assert other is not first
    assert second.version_id == "v-beta"
    assert other.xml_locator == other_locator
    assert _node_text(first) == _node_text(
        parse_nz_source_document(first_bytes, xml_locator=_LOCATOR, version_id="v-alpha")
    )
    assert _node_text(second) == _node_text(
        parse_nz_source_document(second_bytes, xml_locator=_LOCATOR, version_id="v-beta")
    )
    assert _node_text(other) == _node_text(
        parse_nz_source_document(second_bytes, xml_locator=other_locator, version_id="v-alpha")
    )
    assert archive.gets == [_LOCATOR, _LOCATOR, other_locator]
