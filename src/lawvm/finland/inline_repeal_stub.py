"""Finlex italic paragraph repeal notices in the consolidated comparison tree."""

from typing import Any

from lxml import etree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.editorial_notice import complete_repeal_notice
from lawvm.semantic.projection import register_inline_repeal_stub_detector

_PARAGRAPH_SLOT = compile_classifier_regex(
    r"para_\d++(?:v\d{8})?+",
    classifier_id="fi.finlex.inline_repeal_paragraph_slot",
)


def _element_text(element: etree._Element) -> str:
    return " ".join(etree.tostring(element, method="text", encoding="unicode", with_tail=False).split())


def _detect_fi_inline_repeal_stub(node: object) -> dict[str, Any] | None:
    """Read the cited repeal of an unnumbered, italic Finlex paragraph slot."""
    if not isinstance(node, etree._Element) or not isinstance(node.tag, str):
        return None
    eid = node.get("eId", "")
    if (
        etree.QName(node).localname != "paragraph"
        or not _PARAGRAPH_SLOT.fullmatch(eid.rsplit("__", 1)[-1])
        or node.find("{*}num") is not None
    ):
        return None
    italic = node.find(".//{*}i")
    if italic is None:
        return None
    text = _element_text(node)
    if text != _element_text(italic):
        return None
    notice = complete_repeal_notice(text)
    if (
        notice is None or notice.start != 0 or not notice.ordinals
        or notice.unit not in {"section", "subsection", "item"}
        or ":" not in notice.authority or "." not in notice.citation
        or "," in notice.spec or " ja " in notice.spec
    ):
        return None
    return {
        "kind": "FINLEX_INLINE_REPEAL_STUB",
        "eId": eid,
        "target_range": list(notice.ordinals),
        "amendment_id": notice.amendment_id,
    }


register_inline_repeal_stub_detector("fi", _detect_fi_inline_repeal_stub)
