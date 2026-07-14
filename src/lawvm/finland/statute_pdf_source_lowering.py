"""The INDEPENDENT PDF→statute-IR SOURCE lowering (task #48) — the disjoint-lineage source lane.

This lowers a born-digital statute **PDF reading** (the pdfium text layer) into per-SECTION
op-occurrences for the Sequence-A statute IR-equivalence census, through a path that shares NO
parser/engine lineage with the XML reference lane. It is the statute analogue of
:mod:`lawvm.finland.he_independent_lowering`: the reference lane parses the official XML with
libxml2/lxml + :func:`lawvm.finland.xml_ir.fi_xml_to_ir_node`; THIS lane never touches XML — it runs
the Phase-0 statute-spine recogniser (:func:`lawvm.finland.attachment_ir.pdf_text_to_ir_node`) over
the pdfium TEXT and reads sections off the resulting spine IR. A REFERENCE_EXACT minted over a matched
section therefore rests on two genuinely disjoint reading engines (``engine:pdfium_text_layer`` vs
``engine:lxml_libxml2_xml_parse``), never a shared parser.

THE INDEPENDENCE FIREWALL (reliance-critical)
---------------------------------------------
This module MUST NOT import the XML reference lowerer or any lxml/XML-parse symbol — importing them
would collapse the two lanes into one shared-parser lineage (a false-certification hazard #18). The
firewall is an AST-level test (``tests/test_seqA_statute_ir_census.py``), mirroring the
``he_independent_lowering`` ⟂ ``he_branch_parser`` firewall. The source body serializer here is a
LOCAL, XML-free IRNode text walk written for this purpose, never a borrow from ``xml_statute``.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from lawvm.core.assessment_bundle import Occurrence, UnitRecord
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_document.disposition import Unresolved, UnresolvedReason

__all__ = [
    "LOWERING_ID",
    "SECTION_ACTION",
    "serialize_section_body_text",
    "iter_sections",
    "lower_pdf_statute_sections",
]

#: The stable id of THIS independent source lowering (bumped on any behaviour change).
LOWERING_ID = "lawvm.finland.statute_pdf_source_lowering@a1"

#: The single op-verb every statute SECTION unit carries. A statute is a tree of sections (not a set
#: of amendment ops), so the comparison unit is a section-body reading; the "action" axis is constant.
SECTION_ACTION = "section"


def serialize_section_body_text(node: IRNode) -> str:
    """Concatenate the operative text of a SECTION subtree — a LOCAL, XML-free IRNode walk.

    Depth-first over ``node`` and its descendants, joining every non-empty ``.text`` with single
    spaces (collapsing incidental whitespace). Deterministic and pure. Used for BOTH the source and
    the reference side (imported by the adapter), so a byte-identity match reflects genuine agreement
    of the two independent readings, not a serializer artefact.
    """
    parts: list[str] = []

    def _walk(n: IRNode) -> None:
        if n.text:
            piece = " ".join(n.text.split())
            if piece:
                parts.append(piece)
        for child in n.children:
            _walk(child)

    _walk(node)
    return " ".join(parts)


def iter_sections(root: IRNode) -> list[IRNode]:
    """Every ``SECTION`` node in the tree, in document order."""
    out: list[IRNode] = []

    def _walk(n: IRNode) -> None:
        if n.kind is IRNodeKind.SECTION:
            out.append(n)
        for child in n.children:
            _walk(child)

    _walk(root)
    return out


def _stable_local_id(label: str, body: str) -> str:
    """A STABLE, NON-POSITIONAL side-local id keyed on the section identity (label + body)."""
    digest = hashlib.sha256(f"{label}\x00{body}".encode("utf-8")).hexdigest()[:16]
    return f"source:{digest}"


@dataclass(frozen=True, slots=True)
class StatuteSourceUniverse:
    """The TOTAL source lowering: comparable section-occurrences + enumeration-DROP sentinels."""

    occurrences: tuple[Occurrence, ...]
    sentinels: tuple[UnitRecord, ...]


def lower_pdf_statute_sections(reading_text: str, statute_id: str) -> StatuteSourceUniverse:
    """Lower the PDF reading into (ordered section-occurrences, DROP sentinels) — TOTAL, no drop.

    Runs the Phase-0 statute-spine recogniser over the pdfium text and reads each ``SECTION`` off the
    spine IR as one comparable occurrence (match key = the section label; payload = the serialized
    section body). A section the recogniser produced with NO usable label is inventoried as a typed
    ``Unresolved(CENSUS_INCOMPLETE)`` sentinel rather than silently dropped (the universal-census
    discipline). A reading that yields no spine section returns an empty source universe (every
    reference section then becomes ``reference_only``).
    """
    # Local import: attachment_ir pulls pdf_layout/pdf_text lazily. It reads TEXT, never XML — so the
    # source lane stays engine-disjoint from the lxml reference lane.
    from lawvm.finland.attachment_ir import pdf_text_to_ir_node

    spine = pdf_text_to_ir_node(reading_text, source_ref=f"finlex-statute:{statute_id}")
    occurrences: list[Occurrence] = []
    sentinels: list[UnitRecord] = []
    used: dict[str, int] = {}
    for sec in iter_sections(spine):
        label = str(sec.label) if sec.label is not None else ""
        body = serialize_section_body_text(sec)
        if not label:
            digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
            base = f"drop:source:unlabelled_section:{digest}"
            n = used.get(base, 0)
            used[base] = n + 1
            unit_id = base if n == 0 else f"{base}#{n}"
            sentinels.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="enumeration_incomplete",
                    disposition=Unresolved(
                        reason=UnresolvedReason.CENSUS_INCOMPLETE,
                        required_action="resolve_section_label",
                    ),
                )
            )
            continue
        occurrences.append(
            Occurrence(
                side="source",
                local_id=_stable_local_id(label, body),
                match_key=label,
                action=SECTION_ACTION,
                payload=body,
                raw_ref=label,
            )
        )
    return StatuteSourceUniverse(occurrences=tuple(occurrences), sentinels=tuple(sentinels))
