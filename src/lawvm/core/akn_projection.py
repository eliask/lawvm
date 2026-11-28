"""Deterministic Akoma Ntoso projections for LawVM legal-state trees.

This module is deliberately a projection boundary.  It does not parse source
XML, apply operations, or decide which version is legally active.  Callers
provide an already-owned :class:`~lawvm.core.ir.IRStatute` and identify whether
the result is an original/source expression or a point-in-time consolidation.

The projection keeps the AKN vocabulary separate from the replay IR.  AKN is a
wire representation, not replay authority.  Every unsupported/ambiguous IR
shape is retained as a typed projection diagnostic and is reflected in the
``lawvm`` proprietary metadata block; it is never silently discarded.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Literal
from collections.abc import Sequence

import lxml.etree as etree

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind

AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
LAWVM_AKN_NS = "https://lawvm.org/schema/akn"
AKN_CANONICAL_PROFILE_URI = "https://lawvm.org/profiles/akn-canonical-v1"
AKN_SOURCE_PROFILE = "lawvm.source"
AKN_SOURCE_PROFILE_URI = "https://lawvm.org/profiles/lawvm.source"
AKN_CANONICAL_PROFILE = "lawvm.akn.canonical.v1"
AKN_DISPLAY_FI_PROFILE = "lawvm.akn.display.fi.v1"
AKN_DISPLAY_SV_PROFILE = "lawvm.akn.display.sv.v1"
AKN_DISPLAY_FI_PROFILE_URI = "https://lawvm.org/profiles/akn-display-fi-v1"
AKN_DISPLAY_SV_PROFILE_URI = "https://lawvm.org/profiles/akn-display-sv-v1"
# Public compatibility name for callers that imported the old default; it now
# deliberately denotes the standards-oriented canonical profile.
AKN_PROFILE_URI = AKN_CANONICAL_PROFILE_URI

ProjectionKind = Literal["source", "pit"]
ProjectionStatus = Literal["complete", "qualified"]
ProjectionQueryType = Literal["governing", "in_force"]
# The normal projection already carries its typed diagnostic ledger in the
# LawVM proprietary metadata.  ``all`` is the one opt-in diagnostic rendering
# mode: it keeps that ledger and additionally emits a human-readable XML
# comment for every diagnostic.  There is deliberately no second inline/
# metadata/strictness matrix at this boundary yet.
AknDiagnosticMode = Literal["all"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AknDocumentMetadata:
    """Metadata known independently of the projected tree.

    The fields are intentionally small and typed.  Frontends may retain richer
    source dossiers, but the exporter must not receive an unbounded metadata
    dictionary and guess at legal identity late in the pipeline.
    """

    jurisdiction: str = "fi"
    language: str = "fi"
    date_issued: str | None = None
    date_published: str | None = None
    source_uri: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AknProjectionDiagnostic:
    """A self-evidencing projection residual/finding."""

    code: str
    path: str
    detail: str
    blocking: bool = False

    @property
    def severity(self) -> Literal["warning", "error"]:
        """Wire-level severity derived from the typed blocking disposition."""

        return "error" if self.blocking else "warning"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AknLifecycleEvent:
    """A source-owned lifecycle event carried into a PIT projection.

    ``eventRef`` is deliberately fed by the replay/source provenance seam,
    never reconstructed from rendered text.  The source id is used to create
    a deterministic reference in the AKN ``references`` block.
    """

    date: str
    source_id: str
    event_type: str = "amendment"
    href: str | None = None

    def __post_init__(self) -> None:
        if not self.date.strip():
            raise ValueError("AknLifecycleEvent.date must be non-empty")
        if not self.source_id.strip():
            raise ValueError("AknLifecycleEvent.source_id must be non-empty")
        if not self.event_type.strip():
            raise ValueError("AknLifecycleEvent.event_type must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AknProjectionResult:
    """XML plus the account needed to interpret the XML honestly."""

    xml: bytes
    profile: str
    profile_uri: str
    kind: ProjectionKind
    statute_id: str
    language: str
    as_of: str | None
    status: ProjectionStatus
    diagnostics: tuple[AknProjectionDiagnostic, ...]
    node_count: int
    content_sha256: str
    diagnostic_mode: AknDiagnosticMode | None = None
    query_type: ProjectionQueryType = "governing"
    territory: str | None = None

    def __post_init__(self) -> None:
        if type(self.xml) is not bytes:
            raise TypeError(
                "AknProjectionResult.xml must be exact bytes "
                "(copy buffer aliases at the admission boundary; PY-121)"
            )

    @property
    def diagnostic_count(self) -> int:
        return len(self.diagnostics)

    @property
    def blocking_diagnostic_count(self) -> int:
        return sum(1 for diagnostic in self.diagnostics if diagnostic.blocking)


_STRUCTURAL_TAGS: dict[IRNodeKind, str] = {
    IRNodeKind.PART: "part",
    IRNodeKind.CHAPTER: "chapter",
    IRNodeKind.SECTION: "section",
    IRNodeKind.SUBSECTION: "subsection",
    IRNodeKind.PARAGRAPH: "paragraph",
    IRNodeKind.SUBPARAGRAPH: "subparagraph",
    IRNodeKind.ITEM: "point",
    IRNodeKind.DIVISION: "division",
    IRNodeKind.SUBDIVISION: "subdivision",
    IRNodeKind.SENTENCE: "sentence",
    IRNodeKind.RECITAL: "recital",
    IRNodeKind.CROSS_HEADING: "crossHeading",
    IRNodeKind.CROSSHEADING: "crossHeading",
    IRNodeKind.INTRO: "intro",
    IRNodeKind.WRAP_UP: "wrapUp",
    IRNodeKind.HEADING: "heading",
    IRNodeKind.NUM: "num",
    IRNodeKind.P: "p",
    IRNodeKind.I: "i",
    IRNodeKind.OMISSION: "omissis",
    IRNodeKind.BLOCK: "block",
    IRNodeKind.TABLE: "table",
    IRNodeKind.ROW: "tr",
    IRNodeKind.CELL: "td",
    IRNodeKind.HEADER_CELL: "th",
}

_HCONTAINER_KINDS = frozenset(
    {
        IRNodeKind.HCONTAINER,
        IRNodeKind.APPENDIX,
        IRNodeKind.SCHEDULE,
        IRNodeKind.SCHEDULE_ENTRY,
        IRNodeKind.P1GROUP,
        IRNodeKind.PGROUP,
    }
)

_CONTAINER_KINDS = frozenset(
    {
        IRNodeKind.PART,
        IRNodeKind.CHAPTER,
        IRNodeKind.SECTION,
        IRNodeKind.SUBSECTION,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.SUBPARAGRAPH,
        IRNodeKind.ITEM,
        IRNodeKind.DIVISION,
        IRNodeKind.SUBDIVISION,
        IRNodeKind.SENTENCE,
        IRNodeKind.RECITAL,
        IRNodeKind.CROSS_HEADING,
        IRNodeKind.CROSSHEADING,
        IRNodeKind.INTRO,
        IRNodeKind.WRAP_UP,
        IRNodeKind.BLOCK,
        IRNodeKind.TABLE,
        IRNodeKind.ROW,
        IRNodeKind.CELL,
        IRNodeKind.HEADER_CELL,
        IRNodeKind.CONTENT,
        IRNodeKind.PREAMBLE,
        IRNodeKind.FINAL,
        *_HCONTAINER_KINDS,
    }
)

# These semantic structural kinds require a canonical coordinate before a
# canonical AKN projection can represent them.  Source-only realizations such
# as ``NUM`` are deliberately not in this set: they are skipped from the
# canonical tree and regenerated from the owning structural node's label.
_REQUIRED_CANONICAL_LABEL_KINDS = frozenset(
    {
        IRNodeKind.PART,
        IRNodeKind.CHAPTER,
        IRNodeKind.SECTION,
        IRNodeKind.SUBSECTION,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.SUBPARAGRAPH,
        IRNodeKind.ITEM,
        IRNodeKind.DIVISION,
        IRNodeKind.SUBDIVISION,
    }
)

_IDENTITY_ATTRS = frozenset({"eId", "eid", "id"})
_LAYOUT_ATTRS = frozenset({"rowspan", "colspan"})
_WITNESS_ONLY_ATTRS = frozenset(
    {
        "auto_created",
        "auto_opened",
        "boundary_marker",
        "caption",
        "facet",
        "label_kind",
        "liite_label",
        "osa_label",
        "page",
        "positional",
        "row_anchor",
        "source_ref",
        "source_text",
    }
)


def project_akn_statute(
    statute: IRStatute,
    *,
    metadata: AknDocumentMetadata | None = None,
    kind: ProjectionKind = "source",
    as_of: str | None = None,
    release_id: str = "dev",
    profile: str = AKN_CANONICAL_PROFILE,
    profile_uri: str = AKN_CANONICAL_PROFILE_URI,
    diagnostics: Sequence[AknProjectionDiagnostic] = (),
    lifecycle: Sequence[AknLifecycleEvent] = (),
    diagnostic_mode: AknDiagnosticMode | None = None,
    query_type: ProjectionQueryType = "governing",
    territory: str | None = None,
) -> AknProjectionResult:
    """Project an owned IR statute into deterministic AKN 3.0 XML.

    ``kind='source'`` emits ``originalVersion``.  ``kind='pit'`` emits
    ``singleVersion`` and records the PIT date in LawVM metadata.  The
    serializer is deliberately total over the current IR enum: kinds without a
    direct AKN equivalent use a named ``hcontainer`` shape and receive a
    non-blocking diagnostic.  A truly unknown enum/value is blocking.
    """

    if kind not in {"source", "pit"}:
        raise ValueError(f"unsupported AKN projection kind: {kind!r}")
    if kind == "pit" and not as_of:
        raise ValueError("PIT AKN projection requires an as_of date")
    if profile == AKN_SOURCE_PROFILE and kind == "pit":
        raise ValueError("lawvm.source is a source-expression profile, not a PIT profile")
    if query_type not in {"governing", "in_force"}:
        raise ValueError(f"unsupported AKN query type: {query_type!r}")
    if kind == "source" and (query_type != "governing" or territory is not None):
        raise ValueError("source AKN projection does not accept a PIT query selector")
    if territory is not None and not territory.strip():
        raise ValueError("AKN territory must be non-empty when supplied")
    if diagnostic_mode not in {None, "all"}:
        raise ValueError(f"unsupported AKN diagnostic mode: {diagnostic_mode!r}")
    document_metadata = metadata or AknDocumentMetadata()
    context = _ProjectionContext(
        statute=statute,
        metadata=document_metadata,
        kind=kind,
        as_of=as_of,
        release_id=release_id,
        diagnostics=list(diagnostics),
        lifecycle=tuple(lifecycle),
        diagnostic_mode=diagnostic_mode,
        query_type=query_type,
        territory=territory.strip() if territory is not None else None,
    )
    root = context.build_root(profile=profile, profile_uri=profile_uri)
    xml = etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)
    projection_status: ProjectionStatus = "qualified" if any(d.blocking for d in context.diagnostics) else "complete"
    return AknProjectionResult(
        xml=xml,
        profile=profile,
        profile_uri=profile_uri,
        kind=kind,
        statute_id=statute.statute_id,
        language=document_metadata.language,
        as_of=as_of,
        status=projection_status,
        diagnostics=tuple(context.diagnostics),
        node_count=context.node_count,
        content_sha256=hashlib.sha256(xml).hexdigest(),
        diagnostic_mode=diagnostic_mode,
        query_type=query_type,
        territory=territory.strip() if territory is not None else None,
    )


class _ProjectionContext:
    def __init__(
        self,
        *,
        statute: IRStatute,
        metadata: AknDocumentMetadata,
        kind: ProjectionKind,
        as_of: str | None,
        release_id: str,
        diagnostics: list[AknProjectionDiagnostic],
        lifecycle: tuple[AknLifecycleEvent, ...],
        diagnostic_mode: AknDiagnosticMode | None,
        query_type: ProjectionQueryType,
        territory: str | None,
    ) -> None:
        self.statute = statute
        self.metadata = metadata
        self.kind = kind
        self.as_of = as_of
        self.release_id = release_id
        self.diagnostics = diagnostics
        self.lifecycle = lifecycle
        self.diagnostic_mode = diagnostic_mode
        self.query_type = query_type
        self.territory = territory
        self.node_count = 0
        self._eids: set[str] = set()
        self._eid_ordinals: dict[str, int] = {}
        self.profile = ""

    def build_root(self, *, profile: str, profile_uri: str) -> etree._Element:
        self.profile = profile
        # The fixed envelope preserves AKN's default namespace and the LawVM
        # extension prefix.  Using the parser here keeps the runtime shape
        # exact despite lxml's published ``nsmap`` stub rejecting ``None`` as
        # the default-namespace key.
        root = etree.fromstring(
            (
                f'<akomaNtoso xmlns="{AKN_NS}" '
                f'xmlns:lawvm="{LAWVM_AKN_NS}"/>'
            ).encode()
        )
        act = etree.SubElement(root, _akn("act"), contains="originalVersion" if self.kind == "source" else "singleVersion", name="main")
        projection = self._build_meta(act, profile=profile, profile_uri=profile_uri)
        if self.statute.title:
            preface = etree.SubElement(act, _akn("preface"))
            long_title = etree.SubElement(preface, _akn("longTitle"))
            etree.SubElement(long_title, _akn("docNumber")).text = self.statute.statute_id
            etree.SubElement(long_title, _akn("docTitle")).text = self.statute.title
        body = etree.SubElement(act, _akn("body"))
        self._emit_body(self.statute.body, body, parent_eid="")
        if self.statute.supplements:
            attachments = etree.SubElement(act, _akn("attachments"))
            for supplement in self.statute.supplements:
                self._emit_node(supplement, attachments, parent_eid="")
        self._write_diagnostics(projection)
        if self.diagnostic_mode == "all":
            self._write_inline_diagnostics(act)
        projection.set("status", self._status())
        return root

    def _build_meta(self, act: etree._Element, *, profile: str, profile_uri: str) -> etree._Element:
        meta = etree.SubElement(act, _akn("meta"))
        identification = etree.SubElement(meta, _akn("identification"), source="#lawvm")
        work_uri = _work_uri(self.metadata.jurisdiction, self.statute.statute_id)
        expression_uri = f"{work_uri}/{self.metadata.language}"
        manifestation_uri = f"{expression_uri}/!lawvm.xml"

        work = etree.SubElement(identification, _akn("FRBRWork"))
        etree.SubElement(work, _akn("FRBRthis"), value=f"{work_uri}/!main")
        etree.SubElement(work, _akn("FRBRuri"), value=work_uri)
        self._date(work, self.metadata.date_issued, "dateIssued")
        etree.SubElement(work, _akn("FRBRauthor"), attrib={"href": "#lawvm", "as": "#role_editor"})
        etree.SubElement(work, _akn("FRBRcountry"), value=self.metadata.jurisdiction)
        etree.SubElement(work, _akn("FRBRnumber"), value=self.statute.statute_id)

        expression = etree.SubElement(identification, _akn("FRBRExpression"))
        etree.SubElement(expression, _akn("FRBRthis"), value=f"{expression_uri}/!main")
        etree.SubElement(expression, _akn("FRBRuri"), value=expression_uri)
        self._date(expression, self.as_of or self.metadata.date_issued, "dateAsOf" if self.kind == "pit" else "dateIssued")
        etree.SubElement(expression, _akn("FRBRlanguage"), language=self.metadata.language)

        manifestation = etree.SubElement(identification, _akn("FRBRManifestation"))
        etree.SubElement(manifestation, _akn("FRBRthis"), value=manifestation_uri)
        etree.SubElement(manifestation, _akn("FRBRuri"), value=f"{expression_uri}.akn")
        self._date(manifestation, self.as_of or self.metadata.date_published, "dateProduced")
        etree.SubElement(manifestation, _akn("FRBRauthor"), attrib={"href": "#lawvm", "as": "#role_editor"})
        etree.SubElement(manifestation, _akn("FRBRformat"), value="xml")

        if self.kind == "pit":
            lifecycle = etree.SubElement(meta, _akn("lifecycle"), source="#lawvm")
            if not self.lifecycle:
                self.diagnostics.append(
                    AknProjectionDiagnostic(
                        code="AKN.INCOMPLETE_LIFECYCLE",
                        path="meta.lifecycle",
                        detail=(
                            "singleVersion requires source-owned lifecycle events; "
                            "the caller supplied none"
                        ),
                        blocking=True,
                    )
                )
            for index, event in enumerate(self.lifecycle, start=1):
                source_ref = self._lifecycle_source_ref(event.source_id)
                event_id = f"event_{index}_{_slug(event.date)}_{_slug(event.source_id)}"
                event_ref_attrs = {
                    "eId": event_id,
                    "date": event.date,
                    "source": source_ref,
                    "type": event.event_type,
                }
                if event.href:
                    event_ref_attrs["href"] = event.href
                etree.SubElement(lifecycle, _akn("eventRef"), attrib=event_ref_attrs)

        references = etree.SubElement(meta, _akn("references"), source="#lawvm")
        etree.SubElement(references, _akn("TLCOrganization"), attrib={"eId": "lawvm", "href": "/akn/ontology/organization/lawvm", "showAs": "LawVM"})
        etree.SubElement(references, _akn("TLCRole"), attrib={"eId": "role_editor", "href": "/akn/ontology/role/editor", "showAs": "editor"})
        emitted_reference_ids = {"lawvm"}
        for event in self.lifecycle:
            reference_id = self._lifecycle_source_id(event.source_id)
            if reference_id in emitted_reference_ids:
                continue
            emitted_reference_ids.add(reference_id)
            etree.SubElement(
                references,
                _akn("TLCDocument"),
                eId=reference_id,
                href=event.href or f"lawvm://source/{event.source_id}",
                showAs=event.source_id,
            )

        proprietary = etree.SubElement(meta, _akn("proprietary"), source="#lawvm")
        projection = etree.SubElement(
            proprietary,
            _lawvm("projection"),
            profile=profile,
            profileUri=profile_uri,
            kind=self.kind,
            release=self.release_id,
            status="qualified" if any(d.blocking for d in self.diagnostics) else "complete",
        )
        if self.diagnostic_mode == "all":
            projection.set("diagnostics", "all")
        etree.SubElement(projection, _lawvm("statuteId")).text = self.statute.statute_id
        etree.SubElement(projection, _lawvm("language")).text = self.metadata.language
        if self.as_of:
            etree.SubElement(projection, _lawvm("asOf")).text = self.as_of
        etree.SubElement(projection, _lawvm("queryType")).text = self.query_type
        if self.territory:
            etree.SubElement(projection, _lawvm("territory")).text = self.territory
        if self.metadata.source_uri:
            etree.SubElement(projection, _lawvm("sourceUri")).text = self.metadata.source_uri
        return projection

    def _write_diagnostics(self, projection: etree._Element) -> None:
        for child in tuple(projection):
            if child.tag == _lawvm("diagnostic"):
                projection.remove(child)
        for diagnostic in self.diagnostics:
            etree.SubElement(
                projection,
                _lawvm("diagnostic"),
                code=diagnostic.code,
                path=diagnostic.path,
                blocking=str(diagnostic.blocking).lower(),
                severity=diagnostic.severity,
            ).text = diagnostic.detail

    def _write_inline_diagnostics(self, act: etree._Element) -> None:
        """Emit non-authoritative comments for every diagnostic.

        Comments intentionally live at the ``act`` level rather than being
        attached heuristically to a nearby legal node: many findings describe
        metadata, lifecycle, or whole-projection residuals and have no exact
        eId target.  The typed ``lawvm:diagnostic`` elements remain the
        machine-readable authority.
        """

        for diagnostic in self.diagnostics:
            values = (
                f"code={_comment_value(diagnostic.code)}",
                f"severity={diagnostic.severity}",
                f"blocking={str(diagnostic.blocking).lower()}",
                f"path={_comment_value(diagnostic.path)}",
                f"detail={_comment_value(diagnostic.detail)}",
            )
            act.append(etree.Comment("lawvm diagnostic " + " ".join(values)))

    def _status(self) -> str:
        return "qualified" if any(d.blocking for d in self.diagnostics) else "complete"

    def _lifecycle_source_id(self, source_id: str) -> str:
        if source_id == "lawvm":
            return "lawvm"
        digest = hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8]
        return f"source_{_slug(source_id)}_{digest}"

    def _lifecycle_source_ref(self, source_id: str) -> str:
        return f"#{self._lifecycle_source_id(source_id)}"

    def _date(self, parent: etree._Element, value: str | None, name: str) -> None:
        if value:
            etree.SubElement(parent, _akn("FRBRdate"), date=value, name=name)
        else:
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.MISSING_METADATA_DATE",
                    path="meta.identification",
                    detail=f"no source date is available for {name}; the expression remains projection-qualified",
                    blocking=False,
                )
            )

    def _emit_body(self, node: IRNode, parent: etree._Element, *, parent_eid: str) -> None:
        self._record_unprojected_attrs(node)
        if node.kind is IRNodeKind.BODY:
            if node.text:
                self._emit_text_block(node.text, parent)
            for child in node.children:
                if child.kind is IRNodeKind.NUM:
                    continue
                self._emit_node(child, parent, parent_eid=parent_eid)
            return
        self._emit_node(node, parent, parent_eid=parent_eid)

    def _emit_node(self, node: IRNode, parent: etree._Element, *, parent_eid: str) -> etree._Element | None:
        self.node_count += 1
        kind = node.kind
        if kind is IRNodeKind.BODY:
            self._emit_body(node, parent, parent_eid=parent_eid)
            return None
        self._record_unprojected_attrs(node)

        if kind is IRNodeKind.CONTENT:
            element = etree.SubElement(parent, _akn("content"))
            if node.text:
                self._emit_text_block(node.text, element)
            for child in node.children:
                if child.kind is IRNodeKind.NUM:
                    continue
                self._emit_node(child, element, parent_eid=parent_eid)
            return element

        if kind is IRNodeKind.PREAMBLE:
            element = etree.SubElement(parent, _akn("preamble"))
            self._emit_text_and_children(node, element, parent_eid=parent_eid)
            return element

        if kind is IRNodeKind.FINAL:
            element = etree.SubElement(parent, _akn("conclusions"))
            self._emit_text_and_children(node, element, parent_eid=parent_eid)
            return element

        if isinstance(kind, IRNodeKind) and kind in _HCONTAINER_KINDS:
            kind_name = _kind_name(kind)
            name = _attr_text(node, "name") or kind_name
            element = etree.SubElement(parent, _akn("hcontainer"), name=name)
            eid = self._set_eid(element, node, parent_eid)
            self._emit_canonical_num(node, element)
            self._emit_text_and_children(node, element, parent_eid=eid)
            if kind is not IRNodeKind.HCONTAINER:
                self.diagnostics.append(
                    AknProjectionDiagnostic(
                        code="AKN.PROFILE_HCONTAINER_MAPPING",
                        path=kind_name,
                        detail=f"{kind_name} is represented as an AKN hcontainer named {name!r}",
                        blocking=False,
                    )
                )
            return element

        tag = _STRUCTURAL_TAGS.get(kind) if isinstance(kind, IRNodeKind) else None
        kind_name = _kind_name(kind)
        if tag is None:
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.UNKNOWN_IR_KIND",
                    path=kind_name,
                    detail=f"IR kind {kind_name!r} has no AKN mapping; emitted as a qualified hcontainer",
                    blocking=True,
                )
            )
            element = etree.SubElement(parent, _akn("hcontainer"), name=f"lawvm-{_slug(kind_name)}")
            eid = self._set_eid(element, node, parent_eid)
            self._emit_text_and_children(node, element, parent_eid=eid)
            return element

        element = etree.SubElement(parent, _akn(tag))
        eid = self._set_eid(element, node, parent_eid) if kind not in {IRNodeKind.HEADING, IRNodeKind.NUM, IRNodeKind.P, IRNodeKind.I, IRNodeKind.INTRO, IRNodeKind.WRAP_UP, IRNodeKind.OMISSION} else parent_eid
        if isinstance(kind, IRNodeKind) and kind in _CONTAINER_KINDS:
            self._emit_canonical_num(node, element)
        self._emit_layout_attrs(node, element)
        if kind is IRNodeKind.OMISSION:
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.OMISSION_PROJECTION",
                    path=_node_path(node),
                    detail="LawVM omission marker is rendered as AKN omissis; source/replay meaning remains in the audit ledger",
                    blocking=False,
                )
            )
        self._emit_text_and_children(node, element, parent_eid=eid)
        return element

    def _emit_text_and_children(self, node: IRNode, parent: etree._Element, *, parent_eid: str) -> None:
        if node.text:
            if isinstance(node.kind, IRNodeKind) and node.kind in {
                IRNodeKind.HEADING,
                IRNodeKind.NUM,
                IRNodeKind.P,
                IRNodeKind.I,
                IRNodeKind.INTRO,
                IRNodeKind.WRAP_UP,
                IRNodeKind.OMISSION,
                IRNodeKind.SENTENCE,
            }:
                parent.text = node.text
            else:
                self._emit_text_block(node.text, parent)
        for child in node.children:
            # A source NUM is evidence for the parent coordinate, not a
            # second semantic owner.  Canonical AKN emits exactly one NUM from
            # the parent's normalized label.
            if child.kind is IRNodeKind.NUM:
                continue
            self._emit_node(child, parent, parent_eid=parent_eid)

    def _emit_text_block(self, text: str, parent: etree._Element) -> etree._Element:
        content = parent
        if parent.tag != _akn("content"):
            content = etree.SubElement(parent, _akn("content"))
        paragraph = etree.SubElement(content, _akn("p"))
        paragraph.text = text
        return paragraph

    def _emit_layout_attrs(self, node: IRNode, element: etree._Element) -> None:
        if node.kind not in {IRNodeKind.ROW, IRNodeKind.CELL, IRNodeKind.HEADER_CELL}:
            return
        for key in _LAYOUT_ATTRS:
            value = node.attrs.get(key)
            if (type(value) is str or type(value) is int) and str(value):
                element.set(key, str(value))

    def _record_unprojected_attrs(self, node: IRNode) -> None:
        consumed = set(_IDENTITY_ATTRS)
        if node.kind in _HCONTAINER_KINDS:
            consumed.add("name")
        if node.kind in {IRNodeKind.ROW, IRNodeKind.CELL, IRNodeKind.HEADER_CELL}:
            consumed.update(_LAYOUT_ATTRS)
        for raw_key in node.attrs:
            key = str(raw_key)
            if key in consumed:
                continue
            if key in _WITNESS_ONLY_ATTRS or key.startswith("lawvm_") or key.startswith("__"):
                code = "AKN.IR_ATTRIBUTE_WITNESS_ONLY"
                detail = f"IR attribute {key!r} is retained only as a replay/source witness"
                blocking = False
            else:
                code = "AKN.UNMAPPED_IR_ATTRIBUTE"
                detail = f"IR attribute {key!r} has no declared AKN mapping"
                blocking = True
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code=code,
                    path=_node_path(node),
                    detail=detail,
                    blocking=blocking,
                )
            )

    def _emit_canonical_num(self, node: IRNode, parent: etree._Element) -> None:
        if not node.label:
            if node.kind in _REQUIRED_CANONICAL_LABEL_KINDS:
                self.diagnostics.append(
                    AknProjectionDiagnostic(
                        code="AKN.MISSING_CANONICAL_LABEL",
                        path=_node_path(node),
                        detail=(
                            "canonical AKN requires a normalized label for this "
                            "addressable structural node; source NUM text is not "
                            "a permitted source-text recovery"
                        ),
                        blocking=True,
                    )
                )
            return
        num = etree.SubElement(parent, _akn("num"))
        num.text = _render_num_for_profile(node, self.metadata.language, self.profile)
        if not _has_known_num_style(node, self.metadata.language, self.profile):
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.NUM_STYLE_UNMAPPED",
                    path=_node_path(node),
                    detail=(
                        f"profile {self.profile!r} has no declared numbering style "
                        f"for language {self.metadata.language!r}; emitted the bare "
                        "canonical label instead"
                    ),
                    blocking=False,
                )
            )

    def _set_eid(self, element: etree._Element, node: IRNode, parent_eid: str) -> str:
        # Source eIds identify one occurrence in one manifestation.  They are
        # not semantic identity and therefore never enter canonical AKN
        # output.  Generate the projection id solely from the normalized kind,
        # label, and canonical parent path.
        base = _generated_eid(node, parent_eid)
        ordinal = (self._eid_ordinals[base] if base in self._eid_ordinals else 0) + 1
        self._eid_ordinals[base] = ordinal
        eid = base if ordinal == 1 else f"{base}__{ordinal}"
        if eid in self._eids:
            # This can only happen if an independently generated base already
            # contains the same ordinal suffix.  Keep the repair deterministic
            # without using source text/content as identity.
            candidate = ordinal + 1
            while f"{base}__{candidate}" in self._eids:
                candidate += 1
            eid = f"{base}__{candidate}"
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.DUPLICATE_EID_REPAIRED",
                    path=base,
                    detail=f"duplicate projected eId repaired to {eid!r}",
                    blocking=True,
                )
            )
        elif ordinal > 1:
            self.diagnostics.append(
                AknProjectionDiagnostic(
                    code="AKN.DUPLICATE_EID_REPAIRED",
                    path=base,
                    detail=f"duplicate projected eId repaired to {eid!r}",
                    blocking=True,
                )
            )
        self._eids.add(eid)
        element.set("eId", eid)
        return eid


def _akn(tag: str) -> str:
    return f"{{{AKN_NS}}}{tag}"


def _lawvm(tag: str) -> str:
    return f"{{{LAWVM_AKN_NS}}}{tag}"


def _attr_text(node: IRNode, key: str) -> str | None:
    value = node.attrs.get(key)
    return value if isinstance(value, str) and value else None


def _kind_name(kind) -> str:
    return kind.value if isinstance(kind, IRNodeKind) else str(kind)


def _slug(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower()
    return result or "node"


def _work_uri(jurisdiction: str, statute_id: str) -> str:
    return f"/akn/{_slug(jurisdiction)}/act/statute/{_slug(statute_id)}"


def _render_num_for_profile(node: IRNode, language: str, profile: str) -> str:
    """Render a projection-only ``<num>`` from a canonical IR label.

    ``IRNode.label`` is the language-neutral coordinate.  A source ``NUM``
    child, when present, remains source evidence but is not emitted by the
    canonical serializer.  This function is the sole projection owner for the
    AKN ``<num>`` value; putting the generated spelling back into legal-state
    IR would make presentation affect identity and tree hashes.  The explicit
    ``lawvm.akn.canonical.v1`` uses the bare label.  The repaired source
    profile and the explicit display profiles may use language-rich spelling;
    unknown profiles/languages deliberately use the bare canonical label
    rather than guessing a suffix.
    """

    if profile == AKN_CANONICAL_PROFILE:
        return node.label or ""
    language_key = language.strip().lower()
    display_language = {
        AKN_DISPLAY_FI_PROFILE: "fi",
        AKN_DISPLAY_SV_PROFILE: "sv",
    }.get(profile)
    if profile == AKN_SOURCE_PROFILE:
        display_language = language_key if language_key in {"fi", "sv"} else None
    if display_language is None or language_key != display_language:
        return node.label or ""
    if node.kind is IRNodeKind.SECTION:
        return f"{node.label} §"
    if node.kind is IRNodeKind.CHAPTER:
        suffix = {"fi": "luku", "sv": "kap."}.get(language_key)
        return f"{node.label} {suffix}" if suffix else (node.label or "")
    if node.kind is IRNodeKind.PART:
        suffix = {
            "fi": "osa",
            "sv": "avdelningen",
        }.get(language_key)
        return f"{node.label} {suffix}" if suffix else (node.label or "")
    if node.kind is IRNodeKind.ITEM:
        return f"{node.label})"
    return node.label or ""


def _has_known_num_style(node: IRNode, language: str, profile: str) -> bool:
    """Return whether the projection knows the language style for ``node``."""

    if profile == AKN_CANONICAL_PROFILE:
        return True
    if node.kind not in {IRNodeKind.CHAPTER, IRNodeKind.PART}:
        return True
    if profile == AKN_SOURCE_PROFILE:
        return language.strip().lower() in {"fi", "sv"}
    return {
        AKN_DISPLAY_FI_PROFILE: "fi",
        AKN_DISPLAY_SV_PROFILE: "sv",
    }.get(profile) == language.strip().lower()


def _node_signature(node: IRNode) -> str:
    child_signature = "/".join(_node_signature(child) for child in node.children)
    return f"{_kind_name(node.kind)}|{node.label or ''}|{node.text}|{child_signature}"


def _generated_eid(node: IRNode, parent_eid: str) -> str:
    base = _slug(_kind_name(node.kind))
    if node.label:
        base = f"{base}_{_slug(node.label)}"
    else:
        digest = hashlib.sha256(_node_signature(node).encode("utf-8")).hexdigest()[:12]
        base = f"{base}_{digest}"
    return f"{parent_eid}__{base}" if parent_eid else base


def _node_path(node: IRNode) -> str:
    kind_name = _kind_name(node.kind)
    return f"{kind_name}:{node.label}" if node.label else kind_name


def _comment_value(value: str) -> str:
    """Keep untrusted diagnostic text legal inside an XML comment."""

    result = str(value).replace("\r", " ").replace("\n", " ").replace("--", "- -").strip()
    return f"{result} " if result.endswith("-") else result


__all__ = [
    "AKN_CANONICAL_PROFILE",
    "AKN_CANONICAL_PROFILE_URI",
    "AKN_DISPLAY_FI_PROFILE",
    "AKN_DISPLAY_FI_PROFILE_URI",
    "AKN_DISPLAY_SV_PROFILE",
    "AKN_DISPLAY_SV_PROFILE_URI",
    "AKN_SOURCE_PROFILE",
    "AKN_NS",
    "AKN_PROFILE_URI",
    "AKN_SOURCE_PROFILE_URI",
    "AknDiagnosticMode",
    "AknDocumentMetadata",
    "AknLifecycleEvent",
    "AknProjectionDiagnostic",
    "AknProjectionResult",
    "LAWVM_AKN_NS",
    "ProjectionQueryType",
    "project_akn_statute",
]
