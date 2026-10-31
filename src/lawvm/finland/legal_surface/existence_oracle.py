"""As-of-now provision-existence oracle for cross-statute surface graphs."""

from dataclasses import dataclass
from typing import Any, Protocol

from lawvm.core.locator import HierarchicalLocator, LocatorSegment
from lawvm.core.xml_parse import parse_corpus_xml

_CONTENT_ABSENT = "contentAbsent"

STATUS_PRESENT = "PRESENT"
STATUS_DANGLING = "DANGLING"
STATUS_EXISTENCE_UNKNOWN = "EXISTENCE_UNKNOWN"

REASON_PRESENT = "target_provision_present"
REASON_DANGLING_ABSENT = "target_provision_absent_in_current_text"
REASON_UNKNOWN_ACT_ABSENT = "target_act_absent_from_corpus"
REASON_UNKNOWN_CONTENT_ABSENT = "target_act_body_not_materialized"
REASON_UNKNOWN_NO_STATUTE_ID = "target_has_no_statute_identity"
REASON_UNKNOWN_UNPARSEABLE_XML = "target_act_xml_unparseable"


@dataclass(frozen=True, slots=True)
class ExistenceLoadFailure:
    """Bounded witness for an existence-oracle read or XML-parse failure."""

    statute_id: str
    stage: str
    detail: str
    rule_id: str = "lawvm_dangling_existence_load_failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "statute_id", self.statute_id[:200])
        object.__setattr__(self, "stage", self.stage[:80])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def to_dict(self) -> dict[str, str]:
        return {
            "rule_id": self.rule_id,
            "statute": self.statute_id,
            "stage": self.stage,
            "detail": self.detail,
        }


def _provision_ref_to_locator(
    target_statute_id: str, target_provision_ref_str: str
) -> HierarchicalLocator | None:
    rest = target_provision_ref_str
    prefix = target_statute_id + "/"
    if rest.startswith(prefix):
        rest = rest[len(prefix) :]
    elif rest == target_statute_id:
        return None
    tokens = [t for t in rest.split("/") if t]
    segments: list[LocatorSegment] = []
    for tok in tokens:
        if tok.startswith("ch"):
            segments.append(LocatorSegment(kind="chapter", label=tok[2:]))
        elif tok.startswith("k") or tok.startswith("s"):
            continue
        elif tok.isdigit() and segments and segments[-1].kind == "section":
            continue
        else:
            segments.append(LocatorSegment(kind="section", label=tok))
    if not segments:
        return None
    return HierarchicalLocator(segments=tuple(segments))


def _body_is_content_absent(root: Any) -> bool:
    has_section = False
    has_absent = False
    for el in root.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        eid = el.get("eId") or ""
        if "sec_" in eid:
            has_section = True
        if tag.endswith("hcontainer") and el.get("name") == _CONTENT_ABSENT:
            has_absent = True
    return has_absent and not has_section


class ExistenceOracle(Protocol):
    """Structural interface for a three-way provision-existence classifier."""

    def classify(
        self, target_statute_id: str, target_provision_ref_str: str, /
    ) -> tuple[str, str]: ...


class CurrentStateExistenceOracle:
    """As-of-NOW provision-existence oracle over the current consolidated oracle XML."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._cache: dict[str, tuple[Any, bool, bool]] = {}
        self.load_failures: list[ExistenceLoadFailure] = []
        from lawvm.finland.section_resolver import FinnishAKNResolver

        self._resolver = FinnishAKNResolver()

    def _load(self, statute_id: str) -> tuple[Any, bool, bool]:
        cached = self._cache.get(statute_id)
        if cached is not None:
            return cached
        from lxml import etree

        try:
            xml = self._store.read_oracle(statute_id)
        except Exception as exc:
            self.load_failures.append(
                ExistenceLoadFailure(
                    statute_id=statute_id,
                    stage="read_oracle",
                    detail=f"{type(exc).__name__}: {exc}",
                    rule_id="lawvm_dangling_existence_read_failed",
                )
            )
            xml = None
        if xml is None:
            result = (None, False, False)
            self._cache[statute_id] = result
            return result
        try:
            root = parse_corpus_xml(xml)
        except etree.XMLSyntaxError as exc:
            self.load_failures.append(
                ExistenceLoadFailure(
                    statute_id=statute_id,
                    stage="parse_xml",
                    detail=f"{type(exc).__name__}: {exc}",
                    rule_id="lawvm_dangling_existence_parse_failed",
                )
            )
            result = (None, False, True)
            self._cache[statute_id] = (None, False, True)
            return self._cache[statute_id]
        content_absent = _body_is_content_absent(root)
        result = (root, content_absent, True)
        self._cache[statute_id] = result
        return result

    def classify(
        self, target_statute_id: str, target_provision_ref_str: str
    ) -> tuple[str, str]:
        if not target_statute_id:
            return (STATUS_EXISTENCE_UNKNOWN, REASON_UNKNOWN_NO_STATUTE_ID)

        root, content_absent, had_xml = self._load(target_statute_id)
        if not had_xml:
            return (STATUS_EXISTENCE_UNKNOWN, REASON_UNKNOWN_ACT_ABSENT)
        if root is None:
            return (STATUS_EXISTENCE_UNKNOWN, REASON_UNKNOWN_UNPARSEABLE_XML)
        if content_absent:
            return (STATUS_EXISTENCE_UNKNOWN, REASON_UNKNOWN_CONTENT_ABSENT)

        locator = _provision_ref_to_locator(
            target_statute_id, target_provision_ref_str
        )
        if locator is None:
            return (STATUS_PRESENT, REASON_PRESENT)

        element = self._resolver.resolve(root, locator)
        if element is not None or self._resolver.has_structural_suffix(root, locator):
            return (STATUS_PRESENT, REASON_PRESENT)

        if (
            len(locator.segments) == 1
            and locator.segments[-1].kind == "section"
        ):
            by_num = self._resolver._find_by_num_text(  # noqa: SLF001
                root, locator.segments[-1].label
            )
            if by_num is not None:
                return (STATUS_PRESENT, REASON_PRESENT)

        return (STATUS_DANGLING, REASON_DANGLING_ABSENT)


__all__ = [
    "CurrentStateExistenceOracle",
    "ExistenceLoadFailure",
    "ExistenceOracle",
    "REASON_UNKNOWN_NO_STATUTE_ID",
    "REASON_PRESENT",
    "STATUS_DANGLING",
    "STATUS_EXISTENCE_UNKNOWN",
    "STATUS_PRESENT",
]
