"""Typed observed-state parsing for archived Korean Law Center XML.

This module is the first post-acquisition Korea frontend seam.  It owns one
source-language construction family (the structured ``법령`` detail response)
and produces an immutable observed snapshot.  The result is deliberately not
an amendment program: source text, article hierarchy, supplementary provisions
and annexes remain evidence until a future Korean amendment compiler proves
their authority.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from argparse import Namespace
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.korea.acquisition import KoreanArchive


class KoreanObservedNodeKind(StrEnum):
    """Structured units owned by the observed Korean XML parser."""

    ARTICLE = "article"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    ITEM = "item"
    SUBITEM = "subitem"
    SUPPLEMENTARY = "supplementary"
    ANNEX = "annex"
    FORM = "form"


class KoreanIdentityStatus(StrEnum):
    """Whether a source unit has a safe intrinsic identity."""

    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class KoreanObservedFinding:
    """Typed parser observation; findings never authorize replay."""

    code: str
    message: str
    source_path: str
    source_snippet: str = ""
    blocking: bool = False

    def __post_init__(self) -> None:
        if not self.code or not self.message or not self.source_path:
            raise ValueError("KoreanObservedFinding identity fields are required")
        if len(self.source_snippet) > 400:
            raise ValueError("KoreanObservedFinding.source_snippet must be <= 400 characters")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "source_path": self.source_path,
            "source_snippet": self.source_snippet,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanObservedField:
    """A scalar XML field retained for evidence instead of being discarded."""

    tag: str
    value: str

    def __post_init__(self) -> None:
        if not self.tag:
            raise ValueError("KoreanObservedField.tag is required")

    def to_jsonable(self) -> dict[str, str]:
        return {"tag": self.tag, "value": self.value}


@dataclass(frozen=True, slots=True)
class KoreanObservedIdentity:
    """Intrinsic source identity for one observed legal unit."""

    key: str | None
    status: KoreanIdentityStatus
    reason: str = ""

    def __post_init__(self) -> None:
        if self.status is KoreanIdentityStatus.RESOLVED and not self.key:
            raise ValueError("resolved Korean identity requires a key")
        if self.status is not KoreanIdentityStatus.RESOLVED and self.key is not None:
            raise ValueError("unresolved Korean identity cannot carry a key")

    def to_jsonable(self) -> dict[str, object]:
        return {"key": self.key, "status": self.status.value, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class KoreanObservedMarker:
    """Typed source marker such as movement, change, or effective-date data."""

    tag: str
    value: str

    def __post_init__(self) -> None:
        if not self.tag:
            raise ValueError("KoreanObservedMarker.tag is required")

    def to_jsonable(self) -> dict[str, str]:
        return {"tag": self.tag, "value": self.value}


@dataclass(frozen=True, slots=True)
class KoreanObservedNode:
    """One source-ordered legal unit, including its typed descendants."""

    kind: KoreanObservedNodeKind
    identity: KoreanObservedIdentity
    label: str
    title: str
    text: str
    source_tag: str
    source_path: str
    source_key: str = ""
    children: tuple["KoreanObservedNode", ...] = ()
    markers: tuple[KoreanObservedMarker, ...] = ()
    fields: tuple[KoreanObservedField, ...] = ()

    def __post_init__(self) -> None:
        if not self.source_tag or not self.source_path:
            raise ValueError("KoreanObservedNode source fields are required")

    def to_jsonable(self, *, include_text: bool = True) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "identity": self.identity.to_jsonable(),
            "label": self.label,
            "title": self.title,
            "text": self.text if include_text else "",
            "text_sha256": hashlib.sha256(self.text.encode("utf-8")).hexdigest(),
            "source_tag": self.source_tag,
            "source_path": self.source_path,
            "source_key": self.source_key,
            "children": [child.to_jsonable(include_text=include_text) for child in self.children],
            "markers": [marker.to_jsonable() for marker in self.markers],
            "fields": [field.to_jsonable() for field in self.fields],
        }

    def walk(self) -> Iterable["KoreanObservedNode"]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(frozen=True, slots=True)
class KoreanObservedSourceIdentity:
    """Law-level identity and revision coordinates from ``기본정보``."""

    root_key: str
    law_id: str
    mst: str | None
    title: str
    law_type: str
    law_type_code: str
    promulgation_date: str
    promulgation_number: str
    effective_date: str
    amendment_kind: str
    raw_sha256: str

    def __post_init__(self) -> None:
        required = {
            "root_key": self.root_key,
            "law_id": self.law_id,
            "title": self.title,
            "raw_sha256": self.raw_sha256,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"KoreanObservedSourceIdentity missing: {', '.join(missing)}")
        if re.fullmatch(r"[0-9a-f]{64}", self.raw_sha256) is None:
            raise ValueError("KoreanObservedSourceIdentity.raw_sha256 must be hexadecimal SHA-256")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "root_key": self.root_key,
            "law_id": self.law_id,
            "mst": self.mst,
            "title": self.title,
            "law_type": self.law_type,
            "law_type_code": self.law_type_code,
            "promulgation_date": self.promulgation_date,
            "promulgation_number": self.promulgation_number,
            "effective_date": self.effective_date,
            "amendment_kind": self.amendment_kind,
            "raw_sha256": self.raw_sha256,
        }


@dataclass(frozen=True, slots=True)
class KoreanObservedState:
    """Complete account for one archived structured Korean law response."""

    source_locator: str
    observed_at: str
    raw_sha256: str
    identity: KoreanObservedSourceIdentity | None
    articles: tuple[KoreanObservedNode, ...] = ()
    headings: tuple[KoreanObservedNode, ...] = ()
    supplementary: tuple[KoreanObservedNode, ...] = ()
    annexes: tuple[KoreanObservedNode, ...] = ()
    forms: tuple[KoreanObservedNode, ...] = ()
    amendment_text: str = ""
    amendment_reason: str = ""
    fields: tuple[KoreanObservedField, ...] = ()
    findings: tuple[KoreanObservedFinding, ...] = ()

    def __post_init__(self) -> None:
        if not self.source_locator:
            raise ValueError("KoreanObservedState.source_locator is required")
        if not self.observed_at:
            raise ValueError("KoreanObservedState.observed_at is required")
        if self.raw_sha256 and re.fullmatch(r"[0-9a-f]{64}", self.raw_sha256) is None:
            raise ValueError("KoreanObservedState.raw_sha256 must be hexadecimal SHA-256")

    @property
    def nodes(self) -> tuple[KoreanObservedNode, ...]:
        return self.articles + self.headings + self.supplementary + self.annexes + self.forms

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings)

    @property
    def node_count(self) -> int:
        return sum(1 for node in self.nodes for _ in node.walk())

    def as_summary(self) -> dict[str, object]:
        counts = Counter(node.kind.value for root in self.nodes for node in root.walk())
        return {
            "schema": "lawvm.kr.observed_state.v1",
            "source_locator": self.source_locator,
            "observed_at": self.observed_at,
            "raw_sha256": self.raw_sha256,
            "identity": self.identity.to_jsonable() if self.identity else None,
            "article_roots": len(self.articles),
            "heading_roots": len(self.headings),
            "supplementary_roots": len(self.supplementary),
            "annex_roots": len(self.annexes),
            "form_roots": len(self.forms),
            "node_count": self.node_count,
            "node_kinds": dict(sorted(counts.items())),
            "findings": len(self.findings),
            "blocking": self.blocking,
            "authority": "observed_source_witness_only",
            "replay_operations": 0,
        }

    def to_jsonable(self, *, include_text: bool = True) -> dict[str, object]:
        return {
            **self.as_summary(),
            "amendment_text": self.amendment_text if include_text else "",
            "amendment_reason": self.amendment_reason if include_text else "",
            "fields": [field.to_jsonable() for field in self.fields],
            "articles": [node.to_jsonable(include_text=include_text) for node in self.articles],
            "headings": [node.to_jsonable(include_text=include_text) for node in self.headings],
            "supplementary": [node.to_jsonable(include_text=include_text) for node in self.supplementary],
            "annexes": [node.to_jsonable(include_text=include_text) for node in self.annexes],
            "forms": [node.to_jsonable(include_text=include_text) for node in self.forms],
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


_ARTICLE_TAG = "조문단위"
_SUPPLEMENTARY_TAG = "부칙단위"
_ANNEX_TAG = "별표단위"
_FORM_TAG = "서식단위"
_MARKER_TAGS = frozenset(
    {
        "조문시행일자",
        "조문이동이전",
        "조문이동이후",
        "조문변경여부",
        "항제개정유형",
        "항제개정일자문자열",
        "호제개정유형",
        "호제개정일자문자열",
        "목제개정유형",
        "목제개정일자문자열",
    }
)
_CHILD_TAGS = {
    "항": (KoreanObservedNodeKind.PARAGRAPH, "항번호", "항내용"),
    "호": (KoreanObservedNodeKind.ITEM, "호번호", "호내용"),
    "목": (KoreanObservedNodeKind.SUBITEM, "목번호", "목내용"),
}
_EDITORIAL_REVISION_RE = compile_classifier_regex(
    r"<개정 [^<>]{1,200}>",
    classifier_id="kr.observe.editorial_revision_marker.v1",
)
_STRUCTURAL_HEADING_RE = compile_classifier_regex(
    r"^제[0-9]{1,4}(?P<family>편|장|절|관)(?=\s|의|<|$)",
    classifier_id="kr.observe.structural_heading.v1",
)
_EDITORIAL_TITLE_HEADING_RE = compile_classifier_regex(
    r"^\[제목개정 [^\[\]]{1,200}\]$",
    classifier_id="kr.observe.editorial_title_heading.v1",
)
_LEADING_CHILD_ORDINAL_RE = compile_classifier_regex(
    r"^(?P<label>[0-9]{1,4}의[0-9]{1,2}|[0-9]{1,4}|[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳])[.)]",
    classifier_id="kr.observe.child_label_text_recovery.v1",
)


@dataclass(frozen=True, slots=True)
class _PendingObservedChild:
    """First-pass child record used before sibling identities are resolved."""

    kind: KoreanObservedNodeKind
    source_tag: str
    source_index: int
    source_element: ElementTree.Element
    source_path: str
    label: str
    normalized_label: str
    text: str
    editorial_markers: tuple[KoreanObservedMarker, ...]
    implicit_item_container: bool


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _clean(value: str | None) -> str:
    return " ".join((value or "").split())


def _snippet(element: ElementTree.Element) -> str:
    return _clean("".join(element.itertext()))[:400]


def _normalize_child_label(label: str) -> str:
    return _clean(label).rstrip(".")


def _leading_child_ordinal(text: str) -> str:
    """Return an explicit child ordinal carried by the child's own text."""

    match = _LEADING_CHILD_ORDINAL_RE.match(text)
    return _normalize_child_label(match.group("label")) if match is not None else ""


def _is_implicit_item_container_shape(
    element: ElementTree.Element,
    *,
    kind: KoreanObservedNodeKind,
    normalized_label: str,
    text: str,
) -> bool:
    """Recognize Legalize's unlabeled paragraph wrapper around direct items."""

    return (
        kind is KoreanObservedNodeKind.PARAGRAPH
        and not normalized_label
        and not text
        and any(_local_name(child.tag) in {"호", "목"} for child in list(element))
    )


def _direct_children(element: ElementTree.Element, tag: str) -> tuple[ElementTree.Element, ...]:
    return tuple(child for child in list(element) if _local_name(child.tag) == tag)


def _field_value(
    element: ElementTree.Element | None,
    tag: str,
    *,
    source_path: str,
    findings: list[KoreanObservedFinding],
    required: bool = False,
) -> str:
    if element is None:
        if required:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.required_field_missing",
                    message=f"required source field {tag!r} is missing",
                    source_path=source_path,
                    blocking=True,
                )
            )
        return ""
    matches = _direct_children(element, tag)
    values = tuple(_clean("".join(match.itertext())) for match in matches)
    nonempty = tuple(value for value in values if value)
    if len(values) > 1:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.duplicate_scalar_field",
                message=f"source field {tag!r} occurs {len(values)} times",
                source_path=source_path,
                source_snippet=" | ".join(nonempty)[:400],
                blocking=len(set(nonempty)) > 1,
            )
        )
    return nonempty[0] if nonempty else ""


def _all_scalar_fields(element: ElementTree.Element | None) -> tuple[KoreanObservedField, ...]:
    if element is None:
        return ()
    fields: list[KoreanObservedField] = []
    for child in list(element):
        if list(child):
            continue
        fields.append(KoreanObservedField(tag=_local_name(child.tag), value=_clean(child.text)))
    return tuple(fields)


def _record_unmodeled_nested_children(
    element: ElementTree.Element | None,
    *,
    source_path: str,
    known_tags: frozenset[str],
    findings: list[KoreanObservedFinding],
) -> None:
    """Account for nested source fields not owned by a local grammar seam."""

    if element is None:
        return
    for index, child in enumerate(list(element)):
        tag = _local_name(child.tag)
        if tag not in known_tags and list(child):
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.unmodeled_nested_tag",
                    message=f"nested source tag {tag!r} is not modeled by the observed grammar",
                    source_path=f"{source_path}/{tag}[{index}]",
                    source_snippet=_snippet(child),
                    blocking=False,
                )
            )


def _identity_for(
    *,
    kind: KoreanObservedNodeKind,
    source_key: str,
    parent_key: str | None,
    label: str,
    duplicate: bool,
) -> KoreanObservedIdentity:
    if duplicate:
        return KoreanObservedIdentity(key=None, status=KoreanIdentityStatus.AMBIGUOUS, reason="duplicate sibling label")
    if source_key:
        return KoreanObservedIdentity(key=f"{kind.value}:{source_key}", status=KoreanIdentityStatus.RESOLVED)
    if parent_key and label:
        return KoreanObservedIdentity(
            key=f"{parent_key}/{kind.value}:{label}",
            status=KoreanIdentityStatus.RESOLVED,
        )
    return KoreanObservedIdentity(key=None, status=KoreanIdentityStatus.UNRESOLVED, reason="missing source key and label")


def _markers(element: ElementTree.Element) -> tuple[KoreanObservedMarker, ...]:
    values: list[KoreanObservedMarker] = []
    for child in list(element):
        tag = _local_name(child.tag)
        if tag in _MARKER_TAGS:
            value = _clean("".join(child.itertext()))
            if value:
                values.append(KoreanObservedMarker(tag=tag, value=value))
    return tuple(values)


def _split_editorial_revision_marker(
    text: str,
) -> tuple[str, tuple[KoreanObservedMarker, ...]]:
    """Move publisher ``<개정 ...>`` annotations to typed markers.

    The usual form is a trailing suffix, but historical Legalize snapshots
    also put the same annotation inside an article's parenthesized heading
    (sometimes with a second trailing copy).  Only that bounded heading form,
    or a wholly trailing suffix, is admitted.  Other placements remain raw
    text so the parser cannot silently erase operative wording.
    """

    matches = tuple(_EDITORIAL_REVISION_RE.finditer(text))
    if not matches:
        return text, ()
    heading_end = text.find(")")
    inline_matches = (
        tuple(match for match in matches if heading_end >= 0 and match.start() < heading_end)
        if heading_end >= 0
        else ()
    )
    if inline_matches:
        non_inline_matches = tuple(match for match in matches if match not in inline_matches)
        if len(non_inline_matches) > 1 or (
            non_inline_matches
            and text[non_inline_matches[0].end() :].strip()
        ):
            return text, ()
        selected = inline_matches + non_inline_matches
        markers = tuple(
            KoreanObservedMarker(
                tag=(
                    "editorial_revision_inline_heading"
                    if match in inline_matches
                    else "editorial_revision"
                ),
                value=text[match.start() : match.end()].strip(),
            )
            for match in selected
        )
    else:
        match = matches[0]
        if text[match.end() :].strip():
            return text, ()
        markers = (
            KoreanObservedMarker(
                tag="editorial_revision",
                value=text[match.start() : match.end()].strip(),
            ),
        )
        selected = (match,)
    output = text
    for match in reversed(selected):
        output = output[: match.start()] + output[match.end() :]
    return output.rstrip(), markers


def _repeal_placeholder_marker(text: str) -> KoreanObservedMarker | None:
    """Recognize one publisher repeal tombstone as a typed source marker.

    A consolidated Legalize snapshot commonly retains a repealed article as
    ``제N조 삭제 <date>``.  This is an editorial occupancy witness, not
    operative amendment text.  The marker is carried on the observed node so
    replay can compare effective live state without re-scanning raw prose.
    """

    normalized = _clean(text)
    cursor = 0
    if not normalized.startswith("제"):
        return None
    cursor += 1
    article_start = cursor
    while (
        cursor < len(normalized)
        and normalized[cursor].isdigit()
        and cursor - article_start < 4
    ):
        cursor += 1
    if cursor == article_start:
        return None
    if normalized.startswith("의", cursor):
        cursor += 1
        variant_start = cursor
        while (
            cursor < len(normalized)
            and normalized[cursor].isdigit()
            and cursor - variant_start < 2
        ):
            cursor += 1
        if cursor == variant_start:
            return None
    if not normalized.startswith("조", cursor):
        return None
    cursor += 1
    if normalized.startswith("의", cursor):
        cursor += 1
        variant_start = cursor
        while (
            cursor < len(normalized)
            and normalized[cursor].isdigit()
            and cursor - variant_start < 2
        ):
            cursor += 1
        if cursor == variant_start:
            return None
    while cursor < len(normalized) and normalized[cursor].isspace():
        cursor += 1
    if not normalized.startswith("삭제", cursor):
        return None
    cursor += len("삭제")
    if cursor == len(normalized):
        return KoreanObservedMarker(tag="repeal_placeholder", value=normalized)
    while cursor < len(normalized) and normalized[cursor].isspace():
        cursor += 1
    if cursor == len(normalized):
        return KoreanObservedMarker(tag="repeal_placeholder", value=normalized)
    if normalized[cursor] != "<" or not normalized.endswith(">"):
        return None
    payload = normalized[cursor + 1 : -1]
    if not payload or len(payload) > 32 or "<" in payload or ">" in payload:
        return None
    return KoreanObservedMarker(tag="repeal_placeholder", value=normalized)


def _child_repeal_placeholder_marker(
    label: str,
    text: str,
) -> KoreanObservedMarker | None:
    """Recognize a child tombstone whose explicit label owns the marker.

    Legalize child records commonly retain ``②삭제 <date>`` or
    ``2. 삭제 <date>`` in the child body without a dedicated ``*제개정유형``
    field.  The label/text agreement is required before the source is typed as
    an editorial occupancy marker; ordinary prose containing ``삭제`` does not
    qualify.
    """

    normalized = _clean(text)
    normalized_label = _normalize_child_label(label)
    if not normalized or not normalized_label:
        return None
    cursor = 0
    if normalized.startswith(normalized_label):
        cursor = len(normalized_label)
    elif normalized_label.endswith(".") and normalized.startswith(normalized_label[:-1]):
        cursor = len(normalized_label) - 1
    else:
        return None
    if cursor < len(normalized) and normalized[cursor] == ".":
        cursor += 1
    while cursor < len(normalized) and normalized[cursor].isspace():
        cursor += 1
    if not normalized.startswith("삭제", cursor):
        return None
    cursor += len("삭제")
    while cursor < len(normalized) and normalized[cursor].isspace():
        cursor += 1
    if cursor == len(normalized):
        return KoreanObservedMarker(tag="repeal_placeholder", value=normalized)
    if normalized[cursor] != "<" or not normalized.endswith(">"):
        return None
    payload = normalized[cursor + 1 : -1]
    if not payload or len(payload) > 32 or "<" in payload or ">" in payload:
        return None
    return KoreanObservedMarker(tag="repeal_placeholder", value=normalized)


def _heading_descriptor(text: str) -> tuple[str, str] | None:
    """Recognize publisher heading units using one typed source grammar.

    Legalize emits chapter/section headings as ``조문단위`` records and often
    reuses the surrounding article key.  The heading prefix and the editorial
    title marker are source-shape productions, not replay predicates; a
    recognized unit is moved to the observed heading lane with its own
    intrinsic discriminator.
    """

    structural = _STRUCTURAL_HEADING_RE.match(text)
    if structural is not None:
        family = structural.group("family")
        prefix = structural.group(0).strip()
        if family == "장" and text[len(prefix) :].startswith("의"):
            suffix = text[len(prefix) + 1 :]
            digit_count = 0
            while digit_count < len(suffix) and suffix[digit_count] in "0123456789":
                digit_count += 1
            if digit_count == 0 or digit_count > 2:
                return None
            if suffix[digit_count:] and suffix[digit_count] not in " \t<":
                return None
            prefix = f"{prefix}의{suffix[:digit_count]}"
        return family, prefix
    if _EDITORIAL_TITLE_HEADING_RE.fullmatch(text) is not None:
        return "editorial_title", text
    return None


def _article_heading_descriptor(
    element: ElementTree.Element,
    *,
    source_path: str,
) -> tuple[str, str] | None:
    """Apply the heading grammar only to title-less ``조문단위`` records."""

    title = _field_value(element, "조문제목", source_path=source_path, findings=[])
    if title:
        return None
    text = _field_value(element, "조문내용", source_path=source_path, findings=[])
    text, _ = _split_editorial_revision_marker(text)
    return _heading_descriptor(text)


def _heading_identity(
    *,
    descriptor: tuple[str, str],
    duplicate: bool,
) -> KoreanObservedIdentity:
    family, discriminator = descriptor
    if duplicate:
        return KoreanObservedIdentity(
            key=None,
            status=KoreanIdentityStatus.AMBIGUOUS,
            reason="duplicate structural heading discriminator",
        )
    digest = hashlib.sha256(discriminator.encode("utf-8")).hexdigest()[:16]
    return KoreanObservedIdentity(
        key=f"heading:{family}:{digest}",
        status=KoreanIdentityStatus.RESOLVED,
    )


def _mark_subtree_ambiguous(node: KoreanObservedNode, *, reason: str) -> KoreanObservedNode:
    """Keep duplicate children visible while preventing identity promotion."""

    return KoreanObservedNode(
        kind=node.kind,
        identity=KoreanObservedIdentity(key=None, status=KoreanIdentityStatus.AMBIGUOUS, reason=reason),
        label=node.label,
        title=node.title,
        text=node.text,
        source_tag=node.source_tag,
        source_path=node.source_path,
        source_key=node.source_key,
        children=tuple(_mark_subtree_ambiguous(child, reason=reason) for child in node.children),
        markers=node.markers,
        fields=node.fields,
    )


def _parse_children(
    element: ElementTree.Element,
    *,
    parent_key: str | None,
    source_path: str,
    findings: list[KoreanObservedFinding],
) -> tuple[KoreanObservedNode, ...]:
    pending: list[_PendingObservedChild] = []
    raw_labels: Counter[tuple[str, str]] = Counter()
    _record_unmodeled_nested_children(
        element,
        source_path=source_path,
        known_tags=frozenset(_CHILD_TAGS),
        findings=findings,
    )
    for source_index, child in enumerate(list(element)):
        tag = _local_name(child.tag)
        specification = _CHILD_TAGS.get(tag)
        if specification is None:
            continue
        kind, label_tag, text_tag = specification
        label = _field_value(child, label_tag, source_path=f"{source_path}/{tag}", findings=findings)
        text = _field_value(child, text_tag, source_path=f"{source_path}/{tag}", findings=findings)
        text, editorial_markers = _split_editorial_revision_marker(text)
        normalized_label = _normalize_child_label(label)
        implicit_item_container = _is_implicit_item_container_shape(
            child,
            kind=kind,
            normalized_label=normalized_label,
            text=text,
        )
        if not label and not implicit_item_container:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.child_label_missing",
                    message=f"{tag} has no explicit {label_tag} label; identity remains unresolved",
                    source_path=f"{source_path}/{tag}",
                    source_snippet=_snippet(child),
                    blocking=False,
                )
            )
        raw_labels[(kind.value, normalized_label)] += 1
        pending.append(
            _PendingObservedChild(
                kind=kind,
                source_tag=tag,
                source_index=source_index,
                source_element=child,
                source_path=f"{source_path}/{tag}[{source_index}]",
                label=label,
                normalized_label=normalized_label,
                text=text,
                editorial_markers=editorial_markers,
                implicit_item_container=implicit_item_container,
            )
        )

    # A small, conservative source-pathology recovery: some historical
    # Legalize records repeat an XML child label (for example ``5.``) while
    # the child's own text begins with the actual ordinal (``5의2.``).  The
    # XML label remains the source witness, but a body ordinal may own the
    # observed identity only when it is explicit and collision-free.
    candidates: dict[int, str] = {}
    for index, child in enumerate(pending):
        if raw_labels[(child.kind.value, child.normalized_label)] <= 1:
            continue
        candidate = _leading_child_ordinal(child.text)
        if candidate and candidate != child.normalized_label:
            candidates[index] = candidate
    candidate_counts = Counter(
        (pending[index].kind.value, candidate) for index, candidate in candidates.items()
    )
    effective_labels: dict[int, str] = {}
    recovered_markers: dict[int, KoreanObservedMarker] = {}
    repeal_markers: dict[int, KoreanObservedMarker] = {}
    for index, candidate in candidates.items():
        child = pending[index]
        if candidate_counts[(child.kind.value, candidate)] != 1:
            continue
        if raw_labels[(child.kind.value, candidate)] > 0:
            continue
        effective_labels[index] = candidate
        recovered_markers[index] = KoreanObservedMarker(
            tag="child_label_recovered_from_text",
            value=f"{child.normalized_label}->{candidate}",
        )
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.child_label_recovered_from_text.v1",
                message=(
                    f"duplicate XML child label {child.normalized_label!r} recovered as "
                    f"explicit body ordinal {candidate!r}; the XML label remains a source witness"
                ),
                source_path=child.source_path,
                source_snippet=child.text[:400],
                blocking=False,
            )
        )

    for index, child in enumerate(pending):
        marker = _child_repeal_placeholder_marker(child.label, child.text)
        if marker is None:
            continue
        repeal_markers[index] = marker
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.repeal_placeholder.v1",
                message="child text is an editorial repeal tombstone; retain it as occupancy evidence",
                source_path=child.source_path,
                source_snippet=child.text,
                blocking=False,
            )
        )

    effective_counts: Counter[tuple[str, str]] = Counter()
    for index, child in enumerate(pending):
        effective_counts[(child.kind.value, effective_labels.get(index, child.normalized_label))] += 1

    finalized: list[KoreanObservedNode] = []
    for index, child in enumerate(pending):
        normalized_label = effective_labels.get(index, child.normalized_label)
        duplicate = effective_counts[(child.kind.value, normalized_label)] > 1
        identity = _identity_for(
            kind=child.kind,
            source_key="",
            parent_key=parent_key,
            label=normalized_label,
            duplicate=duplicate,
        )
        if duplicate:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.ambiguous_child_identity",
                    message="duplicate sibling labels prevent intrinsic child identity",
                    source_path=child.source_path,
                    source_snippet=child.text[:400],
                    blocking=True,
                )
            )
        nested_parent = (
            f"{parent_key}/{child.kind.value}:{normalized_label}"
            if parent_key and normalized_label
            else parent_key if parent_key and child.implicit_item_container else None
        )
        nested = _parse_children(
            child.source_element,
            parent_key=nested_parent,
            source_path=child.source_path,
            findings=findings,
        )
        finalized_children = nested
        if duplicate:
            finalized_children = tuple(
                _mark_subtree_ambiguous(child, reason="ambiguous parent identity")
                for child in finalized_children
            )
        node_markers = _markers(child.source_element) + child.editorial_markers
        if child.implicit_item_container:
            node_markers += (
                KoreanObservedMarker(
                    tag="implicit_paragraph_container",
                    value="항번호 생략; direct item children retained under article context",
                ),
            )
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.implicit_paragraph_container.v1",
                    message=(
                        "unlabeled 항 is a source container for direct 호/목 children; "
                        "child identities retain the article parent context"
                    ),
                    source_path=child.source_path,
                    source_snippet=_snippet(child.source_element),
                    blocking=False,
                )
            )
        recovered_marker = recovered_markers.get(index)
        if recovered_marker is not None:
            node_markers += (recovered_marker,)
        repeal_marker = repeal_markers.get(index)
        if repeal_marker is not None:
            node_markers += (repeal_marker,)
        finalized.append(
            KoreanObservedNode(
                kind=child.kind,
                identity=identity,
                label=normalized_label if recovered_marker is not None else child.label,
                title="",
                text=child.text,
                source_tag=child.source_tag,
                source_path=child.source_path,
                source_key="",
                children=finalized_children,
                markers=node_markers,
                fields=_all_scalar_fields(child.source_element),
            )
        )
    return tuple(finalized)


def _parse_article(
    element: ElementTree.Element,
    *,
    index: int,
    findings: list[KoreanObservedFinding],
    key_counts: Mapping[str, int],
    heading_counts: Mapping[tuple[str, str], int],
) -> KoreanObservedNode:
    path = f"/법령/조문/조문단위[{index}]"
    source_key = element.attrib.get("조문키", "")
    number = _field_value(element, "조문번호", source_path=path, findings=findings, required=True)
    variant = _field_value(element, "조문가지번호", source_path=path, findings=findings)
    label = f"{number}의{variant}" if variant else number
    title = _field_value(element, "조문제목", source_path=path, findings=findings)
    raw_text = _field_value(element, "조문내용", source_path=path, findings=findings)
    text, editorial_markers = _split_editorial_revision_marker(raw_text)
    if any(marker.tag == "editorial_revision_inline_heading" for marker in editorial_markers):
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.editorial_revision_inline_heading.v1",
                message=(
                    "publisher <개정 ...> annotation inside an article heading was "
                    "moved to the typed editorial marker lane"
                ),
                source_path=path,
                source_snippet=raw_text[:400],
                blocking=False,
            )
        )
    repeal_marker = _repeal_placeholder_marker(text)
    if repeal_marker is not None:
        editorial_markers = editorial_markers + (repeal_marker,)
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.repeal_placeholder.v1",
                message="article text is an editorial repeal tombstone; retain it as occupancy evidence",
                source_path=path,
                source_snippet=text,
                blocking=False,
            )
        )
    duplicate = not source_key or key_counts.get(source_key, 0) > 1
    descriptor = _heading_descriptor(text) if not title else None
    node_kind = KoreanObservedNodeKind.HEADING if descriptor is not None else KoreanObservedNodeKind.ARTICLE
    if descriptor is not None:
        family, discriminator = descriptor
        duplicate_heading = heading_counts.get(descriptor, 0) > 1
        identity = _heading_identity(descriptor=descriptor, duplicate=duplicate_heading)
        if duplicate_heading:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.ambiguous_heading_identity",
                    message=f"structural heading discriminator {discriminator!r} occurs more than once",
                    source_path=path,
                    source_snippet=_snippet(element),
                    # Heading units are retained as source evidence and are
                    # excluded from the article replay lane; unresolved
                    # heading identity therefore cannot block article
                    # promotion, but the ambiguity remains a typed finding.
                    blocking=False,
                )
            )
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.article_heading_reclassified",
                message=(
                    f"Legalize article unit is a {family} heading; preserve it in the typed heading lane"
                ),
                source_path=path,
                source_snippet=_snippet(element),
                blocking=False,
            )
        )
        editorial_markers = editorial_markers + (
            KoreanObservedMarker(tag="structural_heading", value=family),
        )
        duplicate = False
    else:
        identity = _identity_for(
            kind=KoreanObservedNodeKind.ARTICLE,
            source_key=source_key,
            parent_key=None,
            label=label,
            duplicate=duplicate,
        )
    if node_kind is KoreanObservedNodeKind.ARTICLE and not source_key:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.article_source_key_missing",
                message="article has no 조문키 source discriminator",
                source_path=path,
                source_snippet=_snippet(element),
                blocking=True,
            )
        )
    if node_kind is KoreanObservedNodeKind.ARTICLE and duplicate and source_key:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.duplicate_article_source_key",
                message=f"article source key {source_key!r} occurs more than once",
                source_path=path,
                source_snippet=_snippet(element),
                blocking=True,
            )
        )
    return KoreanObservedNode(
        kind=node_kind,
        identity=identity,
        label=label,
        title=title,
        text=text,
        source_tag=_ARTICLE_TAG,
        source_path=path,
        source_key=source_key,
        children=_parse_children(element, parent_key=identity.key, source_path=path, findings=findings),
        markers=_markers(element) + editorial_markers,
        fields=_all_scalar_fields(element),
    )


def _parse_leaf_group(
    group: ElementTree.Element | None,
    *,
    tag: str,
    kind: KoreanObservedNodeKind,
    key_tag: str,
    label_tag: str,
    title_tag: str,
    text_tag: str,
    findings: list[KoreanObservedFinding],
) -> tuple[KoreanObservedNode, ...]:
    if group is None:
        return ()
    nodes: list[KoreanObservedNode] = []
    elements = _direct_children(group, tag)
    key_counts = Counter(element.attrib.get(key_tag, "") for element in elements)
    for index, element in enumerate(elements):
        path = f"/법령/{_local_name(group.tag)}/{tag}[{index}]"
        source_key = element.attrib.get(key_tag, "")
        label = _field_value(element, label_tag, source_path=path, findings=findings)
        title = _field_value(element, title_tag, source_path=path, findings=findings)
        text = _field_value(element, text_tag, source_path=path, findings=findings)
        text, editorial_markers = _split_editorial_revision_marker(text)
        duplicate = not source_key or key_counts[source_key] > 1
        if not source_key:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.source_key_missing",
                    message=f"{tag} has no {key_tag} source discriminator",
                    source_path=path,
                    source_snippet=_snippet(element),
                    blocking=True,
                )
            )
        identity = _identity_for(kind=kind, source_key=source_key, parent_key=None, label=label, duplicate=duplicate)
        if duplicate and source_key:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.duplicate_source_key",
                    message=f"{tag} source key {source_key!r} occurs more than once",
                    source_path=path,
                    source_snippet=_snippet(element),
                    blocking=True,
                )
            )
        nodes.append(
            KoreanObservedNode(
                kind=kind,
                identity=identity,
                label=label,
                title=title,
                text=text,
                source_tag=tag,
                source_path=path,
                source_key=source_key,
                markers=_markers(element) + editorial_markers,
                fields=_all_scalar_fields(element),
            )
        )
        _record_unmodeled_nested_children(
            element,
            source_path=path,
            known_tags=frozenset({label_tag, title_tag, text_tag, *_MARKER_TAGS}),
            findings=findings,
        )
    return tuple(nodes)


def _empty_state(source_locator: str, *, raw_sha256: str, finding: KoreanObservedFinding) -> KoreanObservedState:
    return KoreanObservedState(
        source_locator=source_locator,
        observed_at=datetime.now(UTC).isoformat(),
        raw_sha256=raw_sha256,
        identity=None,
        findings=(finding,),
    )


def parse_korean_law_xml(
    raw: bytes,
    *,
    source_locator: str,
    mst: str | None = None,
    observed_at: str | None = None,
) -> KoreanObservedState:
    """Parse one structured ``법령`` response into an observed state.

    The parser owns the XML grammar and emits findings for every unsupported or
    identity-breaking condition.  It never lowers ``제개정문`` to replay ops.
    """

    raw_sha256 = hashlib.sha256(raw).hexdigest()
    timestamp = observed_at or datetime.now(UTC).isoformat()
    findings: list[KoreanObservedFinding] = []
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        return KoreanObservedState(
            source_locator=source_locator,
            observed_at=timestamp,
            raw_sha256=raw_sha256,
            identity=None,
            findings=(
                KoreanObservedFinding(
                    code="kr.observe.xml_invalid",
                    message=f"structured Korean source XML is not well formed: {exc}",
                    source_path="/",
                    source_snippet=raw[:400].decode("utf-8", "replace"),
                    blocking=True,
                ),
            ),
        )
    if _local_name(root.tag) != "법령":
        return _empty_state(
            source_locator,
            raw_sha256=raw_sha256,
            finding=KoreanObservedFinding(
                code="kr.observe.root_not_law",
                message=f"expected 법령 root, received {_local_name(root.tag)!r}",
                source_path="/",
                source_snippet=_snippet(root),
                blocking=True,
            ),
        )

    basic = next((child for child in list(root) if _local_name(child.tag) == "기본정보"), None)
    root_key = root.attrib.get("법령키", "")
    law_id = _field_value(basic, "법령ID", source_path="/법령/기본정보", findings=findings, required=True)
    title = _field_value(basic, "법령명_한글", source_path="/법령/기본정보", findings=findings, required=True)
    promulgation_date = _field_value(basic, "공포일자", source_path="/법령/기본정보", findings=findings)
    promulgation_number = _field_value(basic, "공포번호", source_path="/법령/기본정보", findings=findings)
    effective_date = _field_value(basic, "시행일자", source_path="/법령/기본정보", findings=findings)
    amendment_kind = _field_value(basic, "제개정구분", source_path="/법령/기본정보", findings=findings)
    basic_children = list(basic) if basic is not None else []
    law_type_element = next((_ for _ in basic_children if _local_name(_.tag) == "법종구분"), None)
    law_type = _clean("".join(law_type_element.itertext())) if law_type_element is not None else ""
    law_type_code = law_type_element.attrib.get("법종구분코드", "") if law_type_element is not None else ""
    if not root_key:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.root_source_key_missing",
                message="법령 root has no 법령키 source discriminator",
                source_path="/법령",
                source_snippet=_snippet(root),
                blocking=True,
            )
        )
    if not mst:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.mst_not_in_detail_xml",
                message="detail XML does not carry an explicit MST coordinate; retain the acquisition locator/request metadata",
                source_path="/법령",
                source_snippet=root_key,
                blocking=False,
            )
        )
    identity = None
    if root_key and law_id and title:
        identity = KoreanObservedSourceIdentity(
            root_key=root_key,
            law_id=law_id,
            mst=mst,
            title=title,
            law_type=law_type,
            law_type_code=law_type_code,
            promulgation_date=promulgation_date,
            promulgation_number=promulgation_number,
            effective_date=effective_date,
            amendment_kind=amendment_kind,
            raw_sha256=raw_sha256,
        )

    article_group = next((child for child in list(root) if _local_name(child.tag) == "조문"), None)
    article_elements = _direct_children(article_group, _ARTICLE_TAG) if article_group is not None else ()
    article_descriptors = tuple(
        _article_heading_descriptor(
            element,
            source_path=f"/법령/조문/조문단위[{index}]",
        )
        for index, element in enumerate(article_elements)
    )
    article_key_counts = Counter(
        element.attrib.get("조문키", "")
        for element, descriptor in zip(article_elements, article_descriptors, strict=True)
        if descriptor is None
    )
    heading_counts = Counter(descriptor for descriptor in article_descriptors if descriptor is not None)
    parsed_article_units = tuple(
        _parse_article(
            element,
            index=index,
            findings=findings,
            key_counts=article_key_counts,
            heading_counts=heading_counts,
        )
        for index, element in enumerate(article_elements)
    )
    articles = tuple(node for node in parsed_article_units if node.kind is KoreanObservedNodeKind.ARTICLE)
    headings = tuple(node for node in parsed_article_units if node.kind is KoreanObservedNodeKind.HEADING)
    if article_group is None:
        findings.append(
            KoreanObservedFinding(
                code="kr.observe.article_group_missing",
                message="structured response has no 조문 group",
                source_path="/법령",
                source_snippet=_snippet(root),
                blocking=False,
            )
        )
    supplementary_group = next((child for child in list(root) if _local_name(child.tag) == "부칙"), None)
    annex_group = next((child for child in list(root) if _local_name(child.tag) == "별표"), None)
    form_group = next((child for child in list(root) if _local_name(child.tag) == "서식"), None)
    supplementary = _parse_leaf_group(
        supplementary_group,
        tag=_SUPPLEMENTARY_TAG,
        kind=KoreanObservedNodeKind.SUPPLEMENTARY,
        key_tag="부칙키",
        label_tag="부칙공포번호",
        title_tag="부칙공포번호",
        text_tag="부칙내용",
        findings=findings,
    )
    annexes = _parse_leaf_group(
        annex_group,
        tag=_ANNEX_TAG,
        kind=KoreanObservedNodeKind.ANNEX,
        key_tag="별표키",
        label_tag="별표번호",
        title_tag="별표제목",
        text_tag="별표내용",
        findings=findings,
    )
    forms = _parse_leaf_group(
        form_group,
        tag=_FORM_TAG,
        kind=KoreanObservedNodeKind.FORM,
        key_tag="서식키",
        label_tag="서식번호",
        title_tag="서식명",
        text_tag="서식내용",
        findings=findings,
    )
    amendment = next((child for child in list(root) if _local_name(child.tag) == "개정문"), None)
    reason = next((child for child in list(root) if _local_name(child.tag) == "제개정이유"), None)
    amendment_text = _field_value(amendment, "개정문내용", source_path="/법령/개정문", findings=findings)
    amendment_reason = _field_value(reason, "제개정이유내용", source_path="/법령/제개정이유", findings=findings)
    _record_unmodeled_nested_children(
        basic,
        source_path="/법령/기본정보",
        known_tags=frozenset(),
        findings=findings,
    )
    _record_unmodeled_nested_children(
        amendment,
        source_path="/법령/개정문",
        known_tags=frozenset({"개정문내용"}),
        findings=findings,
    )
    _record_unmodeled_nested_children(
        reason,
        source_path="/법령/제개정이유",
        known_tags=frozenset({"제개정이유내용"}),
        findings=findings,
    )
    known_top_level = {"기본정보", "조문", "부칙", "별표", "서식", "개정문", "제개정이유"}
    for child in list(root):
        tag = _local_name(child.tag)
        if tag not in known_top_level:
            findings.append(
                KoreanObservedFinding(
                    code="kr.observe.unmodeled_top_level_section",
                    message=f"top-level source section {tag!r} is retained only in raw XML",
                    source_path=f"/법령/{tag}",
                    source_snippet=_snippet(child),
                    blocking=False,
                )
            )
    return KoreanObservedState(
        source_locator=source_locator,
        observed_at=timestamp,
        raw_sha256=raw_sha256,
        identity=identity,
        articles=articles,
        headings=headings,
        supplementary=supplementary,
        annexes=annexes,
        forms=forms,
        amendment_text=amendment_text,
        amendment_reason=amendment_reason,
        fields=_all_scalar_fields(basic),
        findings=tuple(findings),
    )


def observe_korean_archive_locator(
    archive: KoreanArchive,
    locator: str,
    *,
    mst: str | None = None,
    observed_at: str | None = None,
) -> KoreanObservedState:
    """Parse an exact archived locator; missing bytes remain a typed finding."""

    raw = archive.get(locator)
    if raw is None:
        return KoreanObservedState(
            source_locator=locator,
            observed_at=observed_at or datetime.now(UTC).isoformat(),
            raw_sha256="",
            identity=None,
            findings=(
                KoreanObservedFinding(
                    code="kr.observe.source_locator_missing",
                    message="requested archived source locator does not exist",
                    source_path=locator,
                    blocking=True,
                ),
            ),
        )
    return parse_korean_law_xml(raw, source_locator=locator, mst=mst, observed_at=observed_at)


def observed_state_manifest_bytes(state: KoreanObservedState) -> bytes:
    """Serialize the typed dossier; raw XML remains the authoritative witness."""

    return json.dumps(
        state.to_jsonable(include_text=True),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def main(args: Namespace) -> None:
    """CLI entry point for one exact archived observed-state parse."""

    from farchive import Farchive

    db_path = Path(str(args.db))
    if not db_path.exists():
        print(f"error: Korean farchive does not exist: {db_path}", file=sys.stderr)
        raise SystemExit(2)
    locator = str(args.locator)
    archive = Farchive(db_path, readonly=True)
    try:
        state = observe_korean_archive_locator(
            archive,
            locator,
            mst=str(args.mst) or None,
            observed_at=str(args.observed_at) or None,
        )
    finally:
        archive.close()
    if bool(args.store_manifest):
        from farchive import Farchive as WritableFarchive

        run_id = str(args.run_id) or datetime.now(UTC).strftime("kr-observe-%Y%m%dT%H%M%SZ")
        manifest_locator = f"kr://runs/{run_id}/korean-observed-state.json"
        writable = WritableFarchive(db_path, readonly=False)
        try:
            writable.store(
                manifest_locator,
                observed_state_manifest_bytes(state),
                observed_at=datetime.now(UTC),
                storage_class="json",
                series_key="kr://runs/korean-observed-state",
                metadata={
                    "schema": "lawvm.kr.observed_state.v1",
                    "source_locator": locator,
                    "run_id": run_id,
                    "authority": "observed_source_witness_only",
                },
            )
        finally:
            writable.close()
    if bool(args.json):
        print(json.dumps(state.to_jsonable(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(" ".join(f"{key}={value}" for key, value in state.as_summary().items()))
        for finding in state.findings:
            print(
                f"kr-observe finding={finding.code} blocking={str(finding.blocking).lower()} "
                f"path={finding.source_path} reason={finding.message}"
            )
    if state.blocking:
        raise SystemExit(1)


__all__ = [
    "KoreanIdentityStatus",
    "KoreanObservedField",
    "KoreanObservedFinding",
    "KoreanObservedIdentity",
    "KoreanObservedMarker",
    "KoreanObservedNode",
    "KoreanObservedNodeKind",
    "KoreanObservedSourceIdentity",
    "KoreanObservedState",
    "observe_korean_archive_locator",
    "observed_state_manifest_bytes",
    "main",
    "parse_korean_law_xml",
]
