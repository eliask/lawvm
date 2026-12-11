'The FI STATUTE assessment adapter — enumerate the complete PDF↔XML section universe, emit the bundle.\n\nThe statute analogue of :mod:`lawvm.finland.he_disposition_adapter` . It ORCHESTRATES the\ntwo DISJOINT-lineage lowerings into a TOTAL per-section disposition account and emits a\nschema-conformant ``lawvm.assessment_bundle/v1`` whose HEADLINE is a per-section DISPOSITION\ncensus — NOT a %-exact. It re-implements no equivalence:\n\n  * SOURCE (candidate) — the PDF reading lowered through the INDEPENDENT statute-spine lowerer\n    (:func:`lawvm.finland.statute_pdf_source_lowering.lower_pdf_statute_sections`): pdfium text layer\n    → Phase-0 spine recogniser → per-section occurrences. NEVER touches XML.\n  * REFERENCE — the official statute XML lowered through :func:`lawvm.finland.xml_ir.fi_xml_to_ir_node`\n    (libxml2/lxml) → per-section occurrences.\n  * MATCHED-cell resolution — a STRICT byte-identity comparison of the two independently-serialized\n    section bodies: ``ReferenceExact`` ONLY when the pdfium-read body is byte-identical to the\n    lxml-read body (the sole reliance-grade case, an EMPTY fired receipt), else a typed\n    ``Unresolved(CONTENT_DIFFERENCE)``. No substitution toward the reference — the source reading is\n    bound as the candidate claim and the reference reading as the (disjoint-lineage) reference claim.\n\nRegistering the spine-lowerer class is deferred future work, surfaced in the note.)\n\nThe generic accounting + wire emission live in the jurisdiction-neutral\n:mod:`lawvm.core.assessment_bundle`; this module supplies only the FI statute lowering + the\nmatched-cell resolver.\n'
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from lawvm.core.assessment_bundle import (
    ENGINE_LINEAGE_KIND,
    MatchedOutcome,
    Occurrence,
    UniverseAccount,
    assess_universe,
    build_assessment_bundle,
    canonical_json,
    structural_check,
)
from lawvm.core.ir import IRNode
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.assessment_reason_projection import ASSESSMENT_V1_REASON_PROJECTION
from lawvm.finland.statute_pdf_source_lowering import (
    LOWERING_ID as SOURCE_LOWERING_ID,
    SECTION_ACTION,
    iter_sections,
    lower_pdf_statute_sections,
    serialize_section_body_text,
)
from lawvm.finland.xml_ir import fi_xml_to_ir_node

__all__ = [
    "StatuteAssessmentInputs",
    "StatuteDispositionReport",
    "FrozenStatuteIdentity",
    "PRODUCER_ID",
    "CONSUMER_PROFILE_ID",
    "POLICY_ID",
    "STATUTE_SOURCE_ENGINE_LINEAGE_CLASSES",
    "STATUTE_REFERENCE_ENGINE_LINEAGE_CLASSES",
    "REFERENCE_LOWERING_ID",
    "EQUIVALENCE_IMPL_DIGEST",
    "assess_statute_sections",
    "lower_reference_sections",
    "run_from_farchive",
]

#: The opaque producer identity stamped on every statute bundle.
PRODUCER_ID = "lawvm.finland.statute_disposition_adapter/v1"

CONSUMER_PROFILE_ID = "lawvm.consumer.statute_section_reference_exact/v1"
#: The accepted-basis policy id the sealed view must satisfy (consumer-owned; producer declares none).
POLICY_ID = "lawvm.policy.statute_reference_exact_view/v1"

#: The stable id of the XML/AKN REFERENCE lowering (libxml2/lxml + fi_xml_to_ir_node).
REFERENCE_LOWERING_ID = "lawvm.finland.xml_ir.fi_xml_to_ir_node@statute"

#: The registered ENGINE_LINEAGE class(es) the born-digital PDF SOURCE lane declares. Only the honest,

#: a registered engine class — see the module docstring). Disjoint from the reference lane's classes.
STATUTE_SOURCE_ENGINE_LINEAGE_CLASSES: tuple[str, ...] = ("engine:pdfium_text_layer",)

#: The registered ENGINE_LINEAGE classes the XML/AKN REFERENCE lane declares (lxml/libxml2 parse +
#: independent AKN lowerer). DISJOINT from :data:`STATUTE_SOURCE_ENGINE_LINEAGE_CLASSES`.
STATUTE_REFERENCE_ENGINE_LINEAGE_CLASSES: tuple[str, ...] = (
    "engine:lxml_libxml2_xml_parse",
    "engine:akn_lowerer",
)

#: The strict (empty-fold) byte-identity equivalence-implementation digest stamped on the bundle.
EQUIVALENCE_IMPL_DIGEST = f"strict_byte_identity:{SOURCE_LOWERING_ID}:{REFERENCE_LOWERING_ID}"

_SOURCE_SIGNATURE_REF = "sig:source_pdf_spine"
_REFERENCE_SIGNATURE_REF = "sig:reference_xml_akn"

@dataclass(frozen=True, slots=True)
class StatuteAssessmentInputs:
    """The two independent witnesses of one statute plus its identity + source-package refs."""

    xml_bytes: bytes
    reading_text: str
    year: int
    number: int
    statute_id: str | None = None
    source_package_refs: tuple[str, ...] = ()
    pdf_locator: str = ""


@dataclass(frozen=True, slots=True)
class StatuteDispositionReport:
    """The primary result: the total universe account + the emitted canonical-JSON bundle."""

    statute_id: str
    account: UniverseAccount
    bundle: Mapping[str, object]

    @property
    def lawvm_census(self) -> dict[str, int]:
        return self.account.lawvm_census()

    @property
    def unit_count(self) -> int:
        return len(self.account.units)

    @property
    def reference_exact_count(self) -> int:
        return sum(1 for u in self.account.units if isinstance(u.disposition, ReferenceExact))

    def canonical_json(self) -> str:
        return canonical_json(self.bundle)


@dataclass(frozen=True, slots=True)
class FrozenStatuteIdentity:
    """The reproducible identity of ONE statute assessment run (source hashes + toolchain ids)."""

    pdf_locator: str
    xml_locator: str
    pdf_sha256: str
    xml_sha256: str
    source_lowering_id: str
    reference_lowering_id: str
    equivalence_impl_digest: str
    producer_id: str


def lower_reference_sections(xml_bytes: bytes) -> tuple[Occurrence, ...]:
    """Lower the official statute XML into per-SECTION reference occurrences (lxml lineage).

    Parses the XML with libxml2/lxml and lowers the ``<body>`` through
    :func:`lawvm.finland.xml_ir.fi_xml_to_ir_node`, then reads each ``SECTION`` as one occurrence
    (match key = the section label; payload = the section body serialized by the SAME XML-free walk
    the source side uses, so a byte-identity match reflects genuine reading agreement).
    """
    root = parse_corpus_xml(xml_bytes)
    body_el = root.find(".//{*}body")
    if body_el is None:
        body_el = root
    ir: IRNode = fi_xml_to_ir_node(body_el, _fi_label_postprocessor)
    out: list[Occurrence] = []
    for sec in iter_sections(ir):
        label = str(sec.label) if sec.label is not None else ""
        if not label:
            continue
        body = serialize_section_body_text(sec)
        digest = hashlib.sha256(f"{label}\x00{body}".encode()).hexdigest()[:16]
        out.append(
            Occurrence(
                side="reference",
                local_id=f"reference:{digest}",
                match_key=label,
                action=SECTION_ACTION,
                payload=body,
                raw_ref=label,
            )
        )
    return tuple(out)


def _resolve(source_occ: Occurrence, reference_occ: Occurrence) -> MatchedOutcome:
    """Byte-identity matched-cell resolver: ReferenceExact ONLY on identical section bodies.

    A matched section is REFERENCE_EXACT iff the pdfium-read body is byte-identical to the lxml-read
    body (an EMPTY fired receipt under the strict empty-fold relation). Otherwise it is a typed
    ``Unresolved(CONTENT_DIFFERENCE)`` — the honest terminal for two independent readings that do not
    coincide byte-for-byte (never substituted toward the reference).
    """
    src_body = source_occ.payload or ""
    ref_body = reference_occ.payload or ""
    if src_body == ref_body and src_body:
        disposition = ReferenceExact(
            reference_id=f"statute-xml-section:{reference_occ.match_key}",
            equivalence_id="spec:strict_byte_identity",
        )
        return MatchedOutcome(
            disposition=disposition,
            fired_difference_classes=(),
            candidate_payload=src_body,
            reference_payload=ref_body,
        )
    return MatchedOutcome(
        disposition=Unresolved(
            reason=UnresolvedReason.CONTENT_DIFFERENCE,
            required_action="adjudicate_section_body",
        ),
        candidate_payload=src_body,
        reference_payload=ref_body,
    )


def assess_statute_sections(inputs: StatuteAssessmentInputs) -> StatuteDispositionReport:
    """Assess one statute's sections end-to-end: enumerate the universe, resolve, emit the bundle.

    Independently lowers the PDF source and the XML reference to per-section occurrences, enumerates
    the COMPLETE comparison universe up front, assigns every ``(unit, dimension)`` EXACTLY ONE
    terminal disposition (a matched cell via the byte-identity resolver; source-only / reference-only
    / duplicate via the generic account), and emits a structurally-conformant bundle whose headline is
    the disposition census. Malformed reference XML marks the reference enumeration incomplete (a
    BLOCKING typed sentinel), never an empty-success total; any other lowering exception is a defect
    and propagates.
    """
    statute_id = inputs.statute_id or f"{inputs.number}/{inputs.year}"

    reference_enumeration_complete = True
    reference_occ: tuple[Occurrence, ...] = ()
    try:
        reference_occ = lower_reference_sections(inputs.xml_bytes)
    except etree.XMLSyntaxError:  # lawvm-failloud: malformed reference XML is a BLOCKING incomplete reference enumeration (typed enumeration:reference sentinel), never an empty-success total
        reference_enumeration_complete = False

    # The source lane is a pure text parser over the already-extracted PDF reading; it has no
    # data-condition exception, so any raise is a defect and propagates.
    src_universe = lower_pdf_statute_sections(inputs.reading_text, statute_id)

    account = assess_universe(
        src_universe.occurrences,
        reference_occ,
        resolve_matched=_resolve,
        source_lowering_id=SOURCE_LOWERING_ID,
        reference_lowering_id=REFERENCE_LOWERING_ID,
        reference_enumeration_complete=reference_enumeration_complete,
        extra_units=src_universe.sentinels,
    )

    bundle = build_assessment_bundle(
        account,
        reason_projection=ASSESSMENT_V1_REASON_PROJECTION,
        producer_id=PRODUCER_ID,
        consumer_profile_id=CONSUMER_PROFILE_ID,
        policy_id=POLICY_ID,
        source_package_refs=inputs.source_package_refs,
        source_signature_ref=_SOURCE_SIGNATURE_REF,
        source_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in STATUTE_SOURCE_ENGINE_LINEAGE_CLASSES
        ],
        reference_signature_ref=_REFERENCE_SIGNATURE_REF,
        reference_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in STATUTE_REFERENCE_ENGINE_LINEAGE_CLASSES
        ],
        equivalence_implementation_digest=EQUIVALENCE_IMPL_DIGEST,
        candidate_grounding_component_hex=hashlib.sha256(
            inputs.reading_text.encode("utf-8")
        ).hexdigest(),
        reference_grounding_component_hex=hashlib.sha256(inputs.xml_bytes).hexdigest(),
    )
    structural_check(bundle)
    return StatuteDispositionReport(statute_id=statute_id, account=account, bundle=bundle)


def _content_ref(kind: str, blob: bytes) -> str:
    return f"{kind}:sha256:{hashlib.sha256(blob).hexdigest()}"


def run_from_farchive(
    *,
    farchive_path: str,
    pdf_locator: str,
    xml_locator: str,
    year: int,
    number: int,
    statute_id: str | None = None,
    out_path: Path | None = None,
    reading_text: str | None = None,
) -> tuple[StatuteDispositionReport, FrozenStatuteIdentity]:
    """Assess one REAL statute straight from the farchive via the production pdfium reader.

    Reads the PDF + XML bytes for ``pdf_locator`` / ``xml_locator``, extracts the PDF reading through
    the native pdfium text layer (the same reader the HE lane uses), runs
    :func:`assess_statute_sections`, and (if ``out_path`` is given) writes the canonical-JSON bundle.
    Returns the report + the :class:`FrozenStatuteIdentity` recording the frozen source hashes.
    """
    from farchive import Farchive

    from lawvm.finland.he_proposed_effect_reading import _pdfium_text_layer

    fa = Farchive(farchive_path, readonly=True)
    try:
        pdf_bytes = fa.get(pdf_locator)
        xml_bytes = fa.get(xml_locator)
    finally:
        fa.close()
    if not pdf_bytes:
        raise ValueError(f"statute main.pdf not found in farchive: {pdf_locator}")
    if not xml_bytes:
        raise ValueError(f"statute main.xml not found in farchive: {xml_locator}")
    if reading_text is None:
        reading_text = _pdfium_text_layer(pdf_bytes, 5000)

    inputs = StatuteAssessmentInputs(
        xml_bytes=xml_bytes,
        reading_text=reading_text,
        year=year,
        number=number,
        statute_id=statute_id,
        source_package_refs=(
            _content_ref("pdf", pdf_bytes),
            _content_ref("xml", xml_bytes),
        ),
        pdf_locator=pdf_locator,
    )
    report = assess_statute_sections(inputs)
    identity = FrozenStatuteIdentity(
        pdf_locator=pdf_locator,
        xml_locator=xml_locator,
        pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        xml_sha256=hashlib.sha256(xml_bytes).hexdigest(),
        source_lowering_id=SOURCE_LOWERING_ID,
        reference_lowering_id=REFERENCE_LOWERING_ID,
        equivalence_impl_digest=EQUIVALENCE_IMPL_DIGEST,
        producer_id=PRODUCER_ID,
    )
    if out_path is not None:
        Path(out_path).write_text(report.canonical_json(), encoding="utf-8")
    return report, identity
