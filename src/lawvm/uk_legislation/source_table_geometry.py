"""Typed validation of geometry attributes on source-owned UK tables."""

from dataclasses import dataclass
from lawvm.core.regex_safety import compile_classifier_regex

from lxml import etree as ET

from lawvm.uk_legislation.xml_helpers import _tag

_TABLE_CELL_TAGS = frozenset({"td", "th", "entry"})
_TABLE_GEOMETRY_ATTRIBUTES = ("rowspan", "morerows", "colspan")
_UNSIGNED_INT_RE = compile_classifier_regex(r"[0-9]+", classifier_id="uk_legislation.source_table_geometry.unsigned_int_re", enable_prefilter=True)


@dataclass(frozen=True, slots=True)
class UKSourceTableGeometryIssue:
    """One explicit malformed geometry attribute in a source table.

    ``source_path`` is physical source evidence only.  It is never promoted
    to a legal address or node identity; the source id is carried separately
    when the publisher supplied one.
    """

    source_path: tuple[str, ...]
    source_id: str
    attribute: str
    raw_value: str
    reason_code: str = "malformed_table_geometry_attribute"

    def to_detail(self) -> dict[str, object]:
        return {
            "source_path": self.source_path,
            "source_id": self.source_id,
            "attribute": self.attribute,
            "raw_value": self.raw_value,
            "reason_code": self.reason_code,
        }


def _source_path_token(el: ET._Element, ordinal: int) -> str:
    tag = _tag(el).lower() or "element"
    source_id = str(el.get("eId") or el.get("id") or "").strip()
    if source_id:
        return f"{tag}({source_id[:120]})"
    return f"{tag}[{ordinal}]"


def _geometry_issue(
    *,
    source_path: tuple[str, ...],
    source_id: str,
    attribute: str,
    raw_value: str,
) -> UKSourceTableGeometryIssue | None:
    value = raw_value.strip()
    if _UNSIGNED_INT_RE.fullmatch(value) is not None:
        if attribute == "morerows" or value.lstrip("0"):
            return None
    return UKSourceTableGeometryIssue(
        source_path=source_path,
        source_id=source_id,
        attribute=attribute,
        raw_value=raw_value[:120],
    )


def uk_source_table_geometry_issues(
    root: ET._Element | None,
) -> tuple[UKSourceTableGeometryIssue, ...]:
    """Return explicit malformed table geometry under ``root``.

    Missing attributes retain the established unit-span defaults.  Present
    empty, negative, fractional, boolean-looking, zero ``rowspan``/``colspan``
    or otherwise non-numeric values remain typed evidence instead of being
    coerced into a span.  Callers decide whether the source construction they
    are lowering requires a blocking residual.
    """

    if root is None:
        return ()
    issues: list[UKSourceTableGeometryIssue] = []

    def walk(el: ET._Element, source_path: tuple[str, ...]) -> None:
        tag = _tag(el).lower()
        if tag in _TABLE_CELL_TAGS:
            source_id = str(el.get("eId") or el.get("id") or "").strip()
            for attribute in _TABLE_GEOMETRY_ATTRIBUTES:
                if attribute not in el.attrib:
                    continue
                raw_value = el.get(attribute)
                if raw_value is None:
                    raw_value = "<null>"
                issue = _geometry_issue(
                    source_path=source_path,
                    source_id=source_id,
                    attribute=attribute,
                    raw_value=raw_value,
                )
                if issue is not None:
                    issues.append(issue)

        sibling_ordinals: dict[str, int] = {}
        for child in el:
            child_tag = _tag(child).lower() or "element"
            ordinal = sibling_ordinals.get(child_tag, 0)
            sibling_ordinals[child_tag] = ordinal + 1
            walk(child, (*source_path, _source_path_token(child, ordinal)))

    walk(root, (_source_path_token(root, 0),))
    return tuple(issues)


__all__ = ["UKSourceTableGeometryIssue", "uk_source_table_geometry_issues"]
