"""Sweden frontend helpers for LawVM.

This first Sweden slice is intentionally source-layered rather than replay-first.
It consumes structured RK beta/RK-style JSON documents, the official SFS PDF +
PDF-derived text, and the consolidated sfst HTML current surface, and exposes:

- `SESourceRecord`: source/provenance metadata for one SFS act
- `SEAmendmentRegisterEntry`: structured amendment-register rows
- `parse_se_statute()`: current-text IR parser for Swedish consolidated text
- `parse_se_official_act_text()` / `compile_se_official_act_ops()`: SFS PDF/text
  acquisition and amendment-op compilation (the canonical-ops waist)
- `apply_se_ops()` / `materialize_se_statute_as_of()`: replay + point-in-time
  materialization over the IR

Acquisition, op-compile, replay, and PIT materialization are all wired and
corpus-exercised; SE is bounded by source-data availability (point-in-time
oracle snapshots), not by engine gaps — see `notes/SWEDEN_LAWVM_STATUS.md`.

Architectural observations
--------------------------
- Sweden is intentionally source-layered: the SFST-derived current surface is the
  oracle and replay runs as consistency-verification against it, not as the
  authoritative forward consolidation. This is coherent for SE's data shape
  (single-version oracle — no historical PIT snapshots exposed by the source).
- Waists that are now typed in SE: clause surface (`SEClauseSurface`/parsed
  clause records), payload surface (`SEPayloadSurface`/`SEAmendmentRegisterEntry`),
  canonical ops (`core.LegalOperation` via `compile_se_official_act_ops`), and the
  apply waist (`apply_se_ops` / `apply_se_ops_conserved` returning a typed
  `SEApplyResult` with a `FilterResult[LegalOperation]` partition per §1.8).
- The remaining architectural gap
  is that the replay-vs-oracle classification residual is emitted as a
  dict-shaped ``classification`` string rather than the shared typed
  ``agreement_residual`` object FI/UK/EE use; promotion is a documented
  parity item, not an open question.

Actionables
-----------
- Keep source acquisition/provenance concerns separate from semantic lowering.
- When widening the replay residual classification, emit the shared typed
  ``agreement_residual`` (closing the dict-shape gap above) rather than
  extending the local ``classification`` string enumeration.
"""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
SE_APPLY_RELIANCE_NONCLAIM = "se_apply.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


from collections import Counter
from collections.abc import Callable
import contextvars
from dataclasses import dataclass, field, replace
from enum import StrEnum
from itertools import pairwise
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any
from urllib.parse import quote, urljoin

from lawvm.contracts import WireValue
from lawvm.core import tree_ops
import datetime as _dt
from lawvm.core.effect_intent import Expiry
from lawvm.core.effect_lowering import temporal_event_from_effect_intent
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.apply_seam import (
    ApplyProfile,
    AppliedOp,
    MaterializeResult,
    apply_op,
    default_phase_local_admission,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.op_ordering import OrderingProfile, order_ops
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.diagnostic_records import diagnostic_detail, QuirksDisposition
from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
)
from lawvm.core.phase_result import Finding
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.provenance import ExpiryOverride
from lawvm.core.ir_helpers import (
    irnode_from_dict,
    materialize_ir_statute_as_of,
    structural_subtree_hash,
)
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    diff_ir_paths_identity_pruned,
    unexplained_changed_paths,
)
from lawvm.core.semantic_types import (
    FacetKind,
    IRNodeKind,
    StructuralAction,
    TextPatchKindEnum,
    is_text_patch_replace,
    legacy_text_action_value,
    structural_action_from_str,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.sweden.mutation_boundary_per_op_probe import (
    drain_seam_boundary_observations as _se_drain_seam_boundary_observations,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.core.totalization import (
    FailureClass,
    NoopIdempotent,
    Reject,
)
from lawvm.sweden.totalization_table import SE_TOTALIZATION_TABLE
from lawvm.core.regex_safety import compile_classifier_regex

class SeCapabilityGap(NotImplementedError):
    """A named, non-billable Sweden replay/rebuild capability gap.

    Sweden has the fleet's weakest anchor surface (single-version, latest-only
    RK consolidations), so a handful of older-base-rebuild / effect-lowering
    edges are guard rails rather than fully-implementable capability: the data
    to satisfy them may simply be absent (no historical base IR seed, an
    uncompiled prior-amendment chain step, an effect shape the lowerer does not
    yet emit an op for). §1.10 forbids letting such a gap propagate as a bare
    ``NotImplementedError`` that the top-level scan lane would swallow into an
    uncaught CRASH (billable) — a genuine *capability gap* must be typed as a
    non-scored SOURCE_UNAVAILABLE row, not a correctness failure LawVM is
    charged for.

    Subclasses :class:`NotImplementedError` so every existing
    ``except NotImplementedError`` catcher (the analyze/compile lanes at
    ``fetch.py`` that map the raise to :class:`SeOpsStatus.UNSUPPORTED`) keeps
    working byte-for-byte, while the structured ``gap_code`` gives the bench /
    scan lane a typed field to route on instead of substring-matching the
    message. ``gap_code`` values are greppable ``se_capability_gap__*`` tokens;
    ``billable`` is ``False`` by construction — a capability gap is a
    source/coverage frontier, never a replay bug.
    """

    #: Stable, greppable capability-gap code (``se_capability_gap__*``).
    gap_code: str
    #: Human-facing reason (also the exception ``args[0]`` message).
    reason: str
    #: A capability gap is a coverage frontier, never a billable replay bug.
    billable: bool = False

    def __init__(
        self,
        gap_code: str,
        reason: str,
        *,
        residuals: tuple[CompileAdjudication, ...] = (),
    ) -> None:
        self.gap_code = gap_code
        self.reason = reason
        self.residuals = residuals
        self.billable = False
        super().__init__(f"[{gap_code}] {reason}")


_SFS_ID_RE = compile_classifier_regex(r"\b(\d{4}:\d+)\b", classifier_id="sweden.grafter.module.168", enable_prefilter=True)
_DATE_RE = compile_classifier_regex(r"(\d{4}-\d{2}-\d{2})", classifier_id="sweden.grafter.module.169", enable_prefilter=True)
_CHAPTER_RE = compile_classifier_regex(r"^(?P<label>\d+[a-z]?|[IVXLC]+)\s{1,5}kap\.\s{0,5}(?P<title>.{0,500})$", re.IGNORECASE, classifier_id="sweden.grafter.module.170", enable_prefilter=True)
_SECTION_RE = re.compile(r"^(?P<label>\d+\s*[a-z]?)\s*§(?P<tail>.*)$", re.IGNORECASE)
# Cross-reference continuation idiom — a Swedish drafting shape in which one
# section's text wraps onto a new line that begins with ``<N> § <ordinal>
# stycket`` (e.g. ``64 § första stycket och 67 §.``). The ``<N> §`` there is a
# cross-reference *inside* the previous paragraph, not a new section start;
# without this guard the parser emits a duplicate provision under label ``N``
# that silently overwrites the legitimate one in the ``official_provisions``
# dict the replay-vs-oracle check consults (real corpus witness: 2001:606
# §64, where the wrapping "64 § första stycket och 67 §." line displaced the
# real §64 oracle text).
_SE_CROSS_REFERENCE_STYCKET_RE = compile_classifier_regex(
    r"^(?:första|andra|tredje|fjärde|femte|sjätte|sjunde|åttonde|nionde|tionde)\s+stycket\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.181",
    enable_prefilter=True,
)
# Multi-section plural-citation continuation idiom: a Swedish drafting shape in
# which a citation to several sections shares one ``§§`` symbol and wraps
# across lines so that the tail of the leading ``<N> §`` line starts with
# ``§ <text>`` (one additional section symbol). The shape is
# ``enligt 25–28, 30 och\n31 §§ socialtjänstlagen (1980:620)`` — the parser
# would otherwise match the wrapped line as a new section start ``label='31'``
# whose tail starts with ``§ socialtjänstlagen...`` (real corpus witness:
# 2001:416 §11, where §31 §§ socialtjänstlagen wraps and is misfolded as a
# separate provision, displacing the actual §11 oracle text). The signal is the
# leading additional ``§`` in the tail — a legitimate section start would
# never carry that, because the section marker comes before the text, not after.
_SE_CROSS_REFERENCE_PLURAL_SECTION_RE = compile_classifier_regex(r"^\s*§", re.IGNORECASE, classifier_id="sweden.grafter.module.196", enable_prefilter=True)
# A numbered transitional-provision list item — the SFS ``Övergångsbestämmelser``
# shape that follows the last amended/inserted section, e.g.
# ``1. Denna lag träder i kraft den 30 juni 2009 ...`` / ``2. Utgifter ...``. The
# single (unnumbered) transitional line already opens with ``Denna lag`` /
# ``Denna förordning`` and is caught by the ``startswith("denna ")`` guard; the
# numbered list form starts with ``<N>. Denna ...`` so it needs its own anchor.
# Once the block starts, subsequent list items (``<N>. ...``) belong to it too
# (handled by the ``effective_lines`` carry-over). Without this the numbered
# transitional list leaks into the last provision's body (was previously masked
# because a truncating wrap-split spilled it into a since-removed ghost provision;
# real witnesses: 2009:538 §9a, 2014:313 §42).
_SE_TRANSITIONAL_LIST_ITEM_RE = compile_classifier_regex(
    r"^\d+\.\s+Denna\s+(?:lag|förordning|balk)\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.208",
    enable_prefilter=True,
)
_ITEM_RE = compile_classifier_regex(r"^(?P<label>\d+|[a-z])[\.\)]\s{1,5}(?P<text>.{1,2000})$", re.IGNORECASE, classifier_id="sweden.grafter.module.212", enable_prefilter=True)
_APPENDIX_RE = compile_classifier_regex(r"^(Bilaga)(\s{0,5}\*\s{0,5}|\s{1,5}|)(?P<label>\d+[a-z]|\d+|[A-Z]|)\s{0,5}(?P<title>.{0,500})$", re.IGNORECASE, classifier_id="sweden.grafter.module.213", enable_prefilter=True)
_MARKER_RE = compile_classifier_regex(r"/(?P<phrase>[^/\n]{1,200}) (?P<kind>[IU]):(?P<date>\d{4}-\d{2}-\d{2})/", classifier_id="sweden.grafter.module.214", enable_prefilter=False)
_PROP_RE = compile_classifier_regex(r"\bProp\. {0,5}([^,;]{1,200})", classifier_id="sweden.grafter.module.215", enable_prefilter=True)
_BET_RE = compile_classifier_regex(r"\bbet\. {0,5}([^,;]{1,200})", re.IGNORECASE, classifier_id="sweden.grafter.module.216", enable_prefilter=True)
_RSKR_RE = compile_classifier_regex(r"\brskr\. {0,5}([^,;]{1,200})", re.IGNORECASE, classifier_id="sweden.grafter.module.217", enable_prefilter=True)
_PDF_HREF_RE = compile_classifier_regex(r'href=["\']([^"\']+\.pdf(|\?[^"\']{0,500}))["\']', re.IGNORECASE, classifier_id="sweden.grafter.module.218", enable_prefilter=True)
_FOOTNOTE_LINE_RE = compile_classifier_regex(
    r"^\d+\s+"
    r"(?:Jfr\b|Senaste lydelse\b|Tidigare lydelse\b|Lydelse enligt\b|"
    r"Paragrafen\b|Rubriken\b|Förordningen omtryckt\b|Prop\.\s*\d{4}).+$",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.219",
    enable_prefilter=True,
)
_SE_PRIOR_WORDING_NOTE_RE = compile_classifier_regex(
    r"Senaste lydelse (?P<sfs_id>[0-9]{4}:[0-9]{1,5})\.",
    re.IGNORECASE,
    classifier_id="sweden.grafter.prior_wording_note",
    enable_prefilter=False,
)
_SE_INTERSTITIAL_REPLACE_RULE = "se_official_interstitial_range_replacement"
# UNNUMBERED footnote-start lines. ``_FOOTNOTE_LINE_RE`` matches only the numbered
# footnote shape (``<N> Senaste lydelse ...`` / ``<N> Prop. ...``), but the SFS PDF
# text extractor frequently drops the superscript marker digit, leaving a bare
# footnote line the numbered matcher misses. These then get interleaved into a
# provision body (a page-bottom footnote physically placed between two lines of a
# wrapped provision, or trailing the last provision). None is provision text:
#   * ``Prop. 2008/09:178, bet. 2008/09:SkU32, rskr. 2008/09:246.`` — the bill /
#     committee / riksdag-communication provenance triad, optionally ``Jfr``-led.
#   * ``Ändringen innebär att andra stycket upphävs.`` — an editorial change note.
#   * ``Jfr Europaparlamentets och rådets direktiv 2014/59/EU ...`` — an EU-law
#     comparison note (wraps across several lines).
#   * ``Senaste lydelse 2007:340.`` / ``Tidigare lydelse ...`` — the prior-wording
#     provenance stamp.
# Each shape is unambiguous (a provision sentence never opens with any of them).
# Anchored to the line start so only a footnote is stripped, never substantive body
# text. Real witnesses: 2009:538 §4b (Prop/Ändringen mid-body), 2015:1037 §2 (Jfr
# tail) + §4 (Senaste lydelse mid-body), 2026:249 §10a (numbered Prop tail).
_SE_UNNUMBERED_FOOTNOTE_START_RE = re.compile(
    r"^(?:"
    r"(?:Jfr\s+)?[Pp]rop\.\s*\d{4}(?:/\d{2,4})?:\d+\b"
    r"|Ändringen\s+innebär\b"
    r"|Jfr\s+Europa"
    r"|Senaste\s+lydelse\b"
    r"|Tidigare\s+lydelse\b"
    r"|Lydelse\s+enligt\b"
    r")",
    re.IGNORECASE,
)


def _is_se_body_footnote_line(line: str) -> bool:
    """True when ``line`` starts a standalone unnumbered footnote (bill provenance,
    editorial change note, EU-law ``Jfr`` comparison, or ``Senaste/Tidigare lydelse``
    stamp) that a PDF page break interleaved into a provision body. See
    ``_SE_UNNUMBERED_FOOTNOTE_START_RE``."""
    # lawvm-regex: owning_parser feeds parse_se_official_act_text's footnote extractor
    return bool(_SE_UNNUMBERED_FOOTNOTE_START_RE.match(line.strip()))


_TITLE_BASE_SFS_RE = compile_classifier_regex(r"\((\d{4}:\d+)\)", classifier_id="sweden.grafter.module.264", enable_prefilter=True)
_SV_DATE_TEXT_RE = compile_classifier_regex(
    r"\b(?P<day>\d{1,2})\s+"
    r"(?P<month>januari|februari|mars|april|maj|juni|juli|augusti|september|oktober|november|december)\s+"
    r"(?P<year>\d{4})\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.272",
    enable_prefilter=True,
)
_AMENDING_TITLE_RE = compile_classifier_regex(r"\bom ändring i\b", re.IGNORECASE, classifier_id="sweden.grafter.module.278", enable_prefilter=True)
_TABLE_COLUMN_SPLIT_RE = compile_classifier_regex(r"\t+|\s{2,}", classifier_id="sweden.grafter.module.279", enable_prefilter=False)
_TABLE_ROW_START_RE = compile_classifier_regex(r"^\s{0,5}(\d+)\.\s{0,5}(.{1,2000}?) {0,5}$", classifier_id="sweden.grafter.module.280", enable_prefilter=True)

_SV_MONTHS = {
    "januari": "01",
    "februari": "02",
    "mars": "03",
    "april": "04",
    "maj": "05",
    "juni": "06",
    "juli": "07",
    "augusti": "08",
    "september": "09",
    "oktober": "10",
    "november": "11",
    "december": "12",
}


@dataclass
class _SEMutableNode:
    """Local mutable builder used only inside Sweden parsing before freezing to core IR."""

    kind: str
    label: str | None = None
    text: str = ""
    attrs: dict[str, object] = field(default_factory=dict)
    children: list["_SEMutableNode"] = field(default_factory=list)

    def to_irnode(self) -> IRNode:
        return IRNode(
            kind=IRNodeKind(self.kind),
            label=self.label,
            text=self.text,
            attrs=dict(self.attrs),
            children=tuple(child.to_irnode() for child in self.children),
        )


class SESourceConfidence(StrEnum):
    OFFICIAL_PDF_ONLY = "OFFICIAL_PDF_ONLY"
    CURRENT_TEXT_ONLY = "CURRENT_TEXT_ONLY"
    CURRENT_TEXT_PLUS_REGISTER = "CURRENT_TEXT_PLUS_REGISTER"
    PDF_PLUS_REGISTER = "PDF_PLUS_REGISTER"
    PDF_PLUS_REGISTER_PLUS_BASE_VIEW = "PDF_PLUS_REGISTER_PLUS_BASE_VIEW"
    HISTORICAL_SNAPSHOT_CONFIRMED = "HISTORICAL_SNAPSHOT_CONFIRMED"


@dataclass(frozen=True)
class SESourceUrls:
    official_sfs_doc_url: str | None = None
    official_sfs_pdf_url: str | None = None
    rk_sfst_url: str | None = None
    rk_beta_base_url: str | None = None
    rk_beta_current_url: str | None = None
    rk_sfsr_url: str | None = None
    riksdagen_sfs_url: str | None = None


@dataclass(frozen=True)
class SEParliamentaryPackageLink:
    sfs_id: str
    prop_id: str = ""
    bet_id: str = ""
    rskr_id: str = ""
    eu_reference: str = ""
    riksdagen_document_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class SEAmendmentRegisterEntry:
    base_sfs_id: str
    amending_sfs_id: str
    amending_title: str
    scope_text: str
    effective_date: str = ""
    has_overgangsbestammelser: bool = False
    preparatory_works: str = ""
    parliamentary_links: tuple[SEParliamentaryPackageLink, ...] = ()
    raw_row_text: str = ""


@dataclass(frozen=True)
class SESourceRecord:
    sfs_id: str
    title: str
    act_type: str
    department: str = ""
    issued_date: str = ""
    published_date: str = ""
    effective_markers: tuple[str, ...] = ()
    amended_through_sfs: str = ""
    repealed: bool = False
    repealed_by_sfs: str = ""
    repeal_date: str = ""
    source_urls: SESourceUrls = field(default_factory=SESourceUrls)
    source_text_kind: str = ""
    source_confidence: SESourceConfidence = SESourceConfidence.CURRENT_TEXT_ONLY
    parliamentary_links: tuple[SEParliamentaryPackageLink, ...] = ()
    amendment_register: tuple[SEAmendmentRegisterEntry, ...] = ()
    source_diagnostics: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class SEOfficialProvisionText:
    label: str
    text: str


@dataclass(frozen=True)
class SEOfficialHeadingText:
    before_label: str
    text: str


@dataclass(frozen=True)
class SEOfficialAppendixText:
    label: str
    title: str = ""
    text: str = ""


@dataclass(frozen=True)
class SEOfficialActText:
    sfs_id: str
    title: str
    act_type: str
    amended_act_sfs_id: str = ""
    is_amending_act: bool = False
    published_date: str = ""
    issued_date: str = ""
    enacting_clause: str = ""
    effective_clause: str = ""
    affected_section_labels: tuple[str, ...] = ()
    provisions: tuple[SEOfficialProvisionText, ...] = ()
    inserted_headings: tuple[SEOfficialHeadingText, ...] = ()
    appendices: tuple[SEOfficialAppendixText, ...] = ()
    signatories: tuple[str, ...] = ()
    footnotes: tuple[str, ...] = ()
    truncated_enacting_clause: str = ""
    printed_wrapped_replacement_clause: str = ""
    wrapped_body_needs_layout: bool = False
    printed_chapter_heading_target: LegalAddress | None = None
    printed_independent_insertions: tuple[LegalAddress, ...] = ()
    printed_appendix_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class _SEOfficialReplacementRange:
    first: int
    last: int

    def contains_interstitial(self, label: str) -> bool:
        number, suffix, _ = _se_label_sort_key(label)
        return bool(suffix) and (self.first, "") < (number, suffix) < (self.last, "")


@dataclass(frozen=True)
class SEOfficialClauseSurface:
    """Typed clause surface for Sweden official-act lowering."""

    sfs_id: str
    title: str
    amended_act_sfs_id: str = ""
    is_amending_act: bool = False
    enacting_clause: str = ""
    effective_clause: str = ""
    affected_section_labels: tuple[str, ...] = ()
    repealed_section_labels: tuple[str, ...] = ()
    renumber_pairs: tuple[tuple[str, str], ...] = ()
    replace_section_labels: tuple[str, ...] = ()
    replace_section_ranges: tuple[_SEOfficialReplacementRange, ...] = ()
    inserted_section_labels: tuple[str, ...] = ()
    inserted_appendix_labels: tuple[str, ...] = ()
    replaced_appendix_labels: tuple[str, ...] = ()
    effective_date: str = ""


@dataclass(frozen=True)
class SEOfficialPayloadSurface:
    """Typed payload surface for Sweden official-act lowering."""

    provisions: tuple[SEOfficialProvisionText, ...] = ()
    inserted_headings: tuple[SEOfficialHeadingText, ...] = ()
    appendices: tuple[SEOfficialAppendixText, ...] = ()


@dataclass(frozen=True)
class SEOfficialElaboratedIntent:
    """Typed elaboration between Sweden source surfaces and canonical lowering."""

    clause_surface: SEOfficialClauseSurface
    payload_surface: SEOfficialPayloadSurface
    issued_date: str = ""
    provision_labels: tuple[str, ...] = ()
    supported_section_labels: tuple[str, ...] = ()
    inserted_heading_labels: tuple[str, ...] = ()
    appendix_labels: tuple[str, ...] = ()
    interstitial_replacements: tuple[_SEOfficialInterstitialReplacement, ...] = ()
    printed_chapter_heading_target: LegalAddress | None = None
    printed_independent_insertions: tuple[LegalAddress, ...] = ()
    archived_appendix_labels: tuple[str, ...] | None = None
    chapter_insert_range: tuple[LegalAddress, ...] = ()


@dataclass(frozen=True)
class _SEOfficialInterstitialReplacement:
    label: str
    span: _SEOfficialReplacementRange
    prior_sfs_id: str


@dataclass(frozen=True)
class SEOfficialEffectPlanItem:
    """One planned canonical effect before lowering to `LegalOperation`.

    ``is_temporal_expiry`` / ``expiry_boundary_date`` carry the §2.1/§6.4
    correctness distinction for ``kind == "repeal"`` items that were compiled
    from a Sweden "upphöra att gälla" (cease-to-apply) clause: the provision is
    modelled as a TEMPORAL EXPIRY on the timeline rail (a companion EXPIRY
    ``TemporalEvent`` with an ``expires`` boundary + a ``temporary_expiry``
    tombstone disposition), not a structural repeal.  The tree-level mechanics
    stay a REPEAL (the section leaves the in-force surface exactly as the oracle
    consolidation shows), but the modelled character — "valid until t", revivable,
    expiry-not-repeal citation — is now first-classed rather than lost.
    ``expiry_boundary_date`` is the prose-inclusive last in-force day (ISO
    ``YYYY-MM-DD``) or ``""`` for an open-ended expiry keyed off the amending
    act's own commencement.
    """

    kind: str
    target_label: str = ""
    destination_label: str = ""
    payload_label: str = ""
    text_patch: TextPatchSpec | None = None
    is_temporal_expiry: bool = False
    expiry_boundary_date: str = ""
    interstitial_replacement: _SEOfficialInterstitialReplacement | None = None
    target_address: LegalAddress | None = None
    heading_scope_unproved: bool = False


@dataclass(frozen=True)
class SEOfficialEffectsPlan:
    """Typed canonical-effects plan for Sweden official-act lowering."""

    sfs_id: str
    title: str
    amended_act_sfs_id: str = ""
    is_amending_act: bool = False
    enacting_clause: str = ""
    effective_clause: str = ""
    effective_date: str = ""
    issued_date: str = ""
    elaboration: SEOfficialElaboratedIntent | None = None
    frontier_classification: str = ""
    frontier_detail: str = ""
    planned_items: tuple[SEOfficialEffectPlanItem, ...] = ()
    planned_operation_count: int = 0


def _coerce_document(payload: bytes | str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("expected Sweden source document to decode to a JSON object")
    return data


def _date_only(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    match = _DATE_RE.search(value)
    return match.group(1) if match else ""


def _normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _join_wrapped_lines(lines: list[str]) -> str:
    parts: list[str] = []
    for line in lines:
        if not line:
            continue
        if parts and parts[-1].endswith("-"):
            parts[-1] = parts[-1][:-1] + line
        else:
            parts.append(line)
    return _normalize_space(" ".join(parts))


def _join_preserving_paragraphs(lines: list[str]) -> str:
    paragraphs: list[str] = []
    current: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            if current:
                paragraphs.append(_join_wrapped_lines(current))
                current = []
            continue
        current.append(line)
    if current:
        paragraphs.append(_join_wrapped_lines(current))
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph)


def _text_blocks(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[str] = []
    current: list[str] = []
    for raw_line in normalized.split("\n"):
        line = raw_line.strip()
        if not line:
            if current:
                blocks.append(_join_wrapped_lines(current))
                current = []
            continue
        current.append(line)
    if current:
        blocks.append(_join_wrapped_lines(current))
    return [block for block in blocks if block]


def _parse_swedish_date_text(text: str) -> str:
    match = _SV_DATE_TEXT_RE.search(text)
    if not match:
        return ""
    month = _SV_MONTHS.get(match.group("month").lower())
    if not month:
        return ""
    return f"{match.group('year')}-{month}-{int(match.group('day')):02d}"


# --------------------------------------------------------------------------- #
# Temporal-expiry boundary extraction for "upphöra att gälla" clauses (#186).
#
# §2.1/§6.4 of the amendment algebra: SE "upphör att gälla" (cease-to-apply)
# is a TEMPORAL EXPIRY event on the timeline rail, not a structural REPEAL —
# the provision was valid *until* a boundary and carries expiry (not repeal)
# tombstone/citation semantics.  These helpers recover the boundary date from
# the two Swedish surface forms so the companion EXPIRY ``TemporalEvent`` can
# stamp an ``expires`` value under ExpiryChainMonotone:
#   - "vid utgången av <month> <year>"  -> last calendar day of that month
#   - "vid utgången av <year>"          -> 31 december <year>
#   - "den <day> <month> <year>" / bare "<day> <month> <year>" -> that day
# The boundary is prose-INCLUSIVE (the last in-force day), matching
# ``effect_intent.Expiry.expiry_date``; lowering converts it to the kernel's
# exclusive cutoff via ``expires_on_from_valid_until``.
_SE_MONTH_LAST_DAY = {
    "01": 31, "02": 28, "03": 31, "04": 30, "05": 31, "06": 30,
    "07": 31, "08": 31, "09": 30, "10": 31, "11": 30, "12": 31,
}
_SE_EXPIRY_END_OF_MONTH_RE = compile_classifier_regex(
    r"vid\s+utgången\s+av\s+"
    r"(?P<month>januari|februari|mars|april|maj|juni|juli|augusti|september|oktober|november|december)\s+"
    r"(?P<year>\d{4})\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.603",
    enable_prefilter=True,
)
_SE_EXPIRY_END_OF_YEAR_RE = compile_classifier_regex(
    r"vid\s+utgången\s+av\s+(?P<year>\d{4})\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.609",
    enable_prefilter=True,
)


def _is_se_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def extract_se_expiry_boundary_date(clause: str) -> str:
    """Recover the prose-inclusive last in-force day from a Sweden expiry clause.

    Returns an ISO ``YYYY-MM-DD`` string, or ``""`` when the clause carries no
    determinable boundary (an open-ended "upphör att gälla" — the provision
    simply ceases as of the amending act's own effective date, so the timeline
    boundary is supplied by the act's commencement, not by an explicit date).
    """
    normalized = _normalize_space(clause)
    month_match = _SE_EXPIRY_END_OF_MONTH_RE.search(normalized)
    if month_match is not None:
        month = _SV_MONTHS.get(month_match.group("month").lower())
        if month:
            year = int(month_match.group("year"))
            last_day = _SE_MONTH_LAST_DAY[month]
            if month == "02" and _is_se_leap_year(year):
                last_day = 29
            return f"{year:04d}-{month}-{last_day:02d}"
    year_match = _SE_EXPIRY_END_OF_YEAR_RE.search(normalized)
    if year_match is not None:
        return f"{int(year_match.group('year')):04d}-12-31"
    # Fall back to an explicit "den <day> <month> <year>" boundary if present.
    return _parse_swedish_date_text(normalized)


def _se_expires_exclusive_from_inclusive(inclusive_iso: str) -> str:
    """Convert a prose-inclusive last-valid day to the kernel exclusive cutoff.

    Mirrors ``statute_validity.expires_on_from_valid_until`` (``+1 day``) at the
    string boundary the SE lowering works in, so the ``expires`` provenance tag
    and the companion ``TemporalEvent.expires`` agree.  Returns ``""`` when the
    input is empty or unparseable.
    """
    if not inclusive_iso:
        return ""
    try:
        inclusive = _dt.date.fromisoformat(inclusive_iso)
    except ValueError:
        return ""
    return (inclusive + _dt.timedelta(days=1)).isoformat()


def se_op_is_temporal_expiry(op: LegalOperation) -> bool:
    """True when ``op`` is a Sweden "upphöra att gälla" temporal-expiry repeal.

    Reads the ``se_temporal_expiry=1`` provenance tag stamped at lowering time
    (§2.1/§6.4).  A genuine (non-expiry) SE structural repeal returns ``False``.
    """
    return op.action is StructuralAction.REPEAL and "se_temporal_expiry=1" in op.provenance_tags


def se_op_tombstone_disposition(op: LegalOperation) -> str:
    """Return the tombstone disposition a landed SE repeal op produces.

    First-classes the §6.4 ``TOMBSTONE(expired)`` vs ``TOMBSTONE(repealed)``
    distinction, reusing the ``TombstoneRecord.disposition`` vocabulary
    (commit 80d6b109): ``"temporary_expiry"`` for an "upphöra att gälla" op,
    ``"repeal"`` for a genuine structural repeal.  Non-repeal ops return ``""``.
    """
    if op.action is not StructuralAction.REPEAL:
        return ""
    return "temporary_expiry" if se_op_is_temporal_expiry(op) else "repeal"


def _se_op_expiry_boundary_inclusive(op: LegalOperation) -> str:
    for tag in op.provenance_tags:
        if tag.startswith("expiry_boundary_inclusive="):
            return tag.split("=", 1)[1]
    return ""


def se_temporal_expiry_event(
    op: LegalOperation, *, base_statute_id: str = ""
) -> TemporalEvent | None:
    """Build the timeline-rail EXPIRY ``TemporalEvent`` for an expiry-repeal op.

    §2.1/§6.4: the "upphöra att gälla" op's temporal character lives on the
    version rail, not the tree.  This projects the op into an additive
    ``TemporalEvent(kind="expire")`` scoped to the repealed section, carrying the
    ``expires`` boundary (exclusive) under ExpiryChainMonotone.  Returns ``None``
    for a non-expiry op.  An open-ended expiry (no explicit boundary date) still
    produces an event with an empty ``expires`` — the boundary is then the
    amending act's own commencement, supplied by the version's effective date.
    """
    if not se_op_is_temporal_expiry(op):
        return None
    inclusive = _se_op_expiry_boundary_inclusive(op)
    expiry_date = None
    if inclusive:
        try:
            expiry_date = _dt.date.fromisoformat(inclusive)
        except ValueError:
            expiry_date = None
    source = op.source
    target_statute = base_statute_id or ""
    event = temporal_event_from_effect_intent(
        Expiry(expiry_date=expiry_date, raw_text=(op.raw_text or (source.raw_text if source else ""))),
        event_id=f"se_expiry::{op.op_id}",
        group_id=op.group_id or "",
        source_ref=source.statute_id if source else "",
        source_title=source.title if source else "",
        source_issue_date=_se_optional_iso_date(source.enacted if source else ""),
        source_effective_date=_se_optional_iso_date(source.effective if source else ""),
        target_statute=target_statute,
    )
    # Re-scope from statute-wide to the exact repealed section address so the
    # rail boundary lands on the provision, not the whole act.
    return replace(
        event,
        scope=TemporalScope(target_statute=target_statute, exact_addresses=(op.target,)),
    )


def _se_optional_iso_date(value: str) -> _dt.date | None:
    if not value:
        return None
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        return None


def se_temporal_events_for_ops(
    ops: "list[LegalOperation]", *, base_statute_id: str = ""
) -> tuple[TemporalEvent, ...]:
    """Project the EXPIRY temporal events for every expiry-repeal op in ``ops``.

    The timeline-rail companion to the structural op list: one
    ``TemporalEvent(kind="expire")`` per "upphöra att gälla" op, in op order.
    Structural repeals and every other action contribute nothing.
    """
    events: list[TemporalEvent] = []
    for op in ops:
        event = se_temporal_expiry_event(op, base_statute_id=base_statute_id)
        if event is not None:
            events.append(event)
    return tuple(events)


def _split_paragraphs_preserve_lines(text: str) -> list[list[str]]:
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw_line.strip():
            if current:
                paragraphs.append(current)
                current = []
            continue
        current.append(raw_line.rstrip())
    if current:
        paragraphs.append(current)
    return paragraphs


def _split_se_current_raw_blocks(text: str) -> list[list[str]]:
    """Split RK current fulltext into raw blocks, forcing new blocks at top-level sections."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw_line.strip()
        cleaned_line, _, _ = _extract_markers(stripped)
        is_top_level_section = raw_line == raw_line.lstrip(" \t") and bool(_SECTION_RE.match(cleaned_line))
        if is_top_level_section and current:
            blocks.append(current)
            current = []
        if not stripped:
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(raw_line.rstrip())
    if current:
        blocks.append(current)
    return blocks


_SE_SFS_ID_RE = compile_classifier_regex(r"\b\d{4}:\d+\b", classifier_id="sweden.grafter.module.795", enable_prefilter=False)


def _extract_section_labels_from_clause(clause: str) -> tuple[str, ...]:
    point_labels = _extract_point_labels_from_clause(clause)
    if point_labels:
        return point_labels
    match = re.search(r"\batt\s+(.+?)\s+§{1,2}(?:\s|$)", clause, re.IGNORECASE)
    if not match:
        return ()
    # Same span expansion as the lydelse list. An unsupported span is not
    # stored as its endpoints.
    return _extract_labels_from_label_list(match.group(1))


def _extract_point_labels_from_clause(clause: str) -> tuple[str, ...]:
    # ``punkten 2015:284 3 i`` names point 3. The serial must be gone before
    # the list match, or the colon stops the match and the point is lost.
    clause = _SE_SFS_ID_RE.sub(" ", clause)
    out: list[str] = []
    for match in re.finditer(
        r"\bpunkt(?:en|erna)?\s+((?:\d+\s*[a-z]?\s*(?:,|\s+och\s+)?\s*)+)(?=\s+i\b)",
        clause,
        re.IGNORECASE,
    ):
        for label in _extract_labels_from_label_list(match.group(1)):
            if label not in out:
                out.append(label)
    return tuple(out)


# A plain span such as ``1–3`` is every integer member. Wider than this, or
# reversed, the span is not a list of endpoints. A same-base letter run
# ``1a–1c`` is 1a, 1b, 1c, not the numeric span 1–3.
_SE_PLAIN_RANGE_LIMIT = 200
_SE_PLAIN_SECTION_RANGE_RE = compile_classifier_regex(
    r"(?<![:\d])(?P<start>\d+)\s{0,3}(?P<start_letter>[A-Za-z])?"
    r"\s{0,3}[-\u2013\u2014]\s{0,3}"
    r"(?<![:\d])(?P<end>\d+)\s{0,3}(?P<end_letter>[A-Za-z])?"
    r"(?![A-Za-z\d])",
    classifier_id="sweden.grafter.module.830",
    enable_prefilter=False,
)


def _plain_section_span_members(match: re.Match[str]) -> tuple[str, ...] | None:
    """Supported span members, or None when the span must not be endpoint-scanned."""

    start = int(match.group("start"))
    end = int(match.group("end"))
    start_letter = (match.group("start_letter") or "").lower()
    end_letter = (match.group("end_letter") or "").lower()
    if start_letter or end_letter:
        if not start_letter or not end_letter or start != end:
            return None
        width = ord(end_letter) - ord(start_letter)
        if width < 0:
            return None
        return tuple(
            f"{start}{chr(ord(start_letter) + offset)}" for offset in range(width + 1)
        )
    width = end - start
    if width < 0 or width > _SE_PLAIN_RANGE_LIMIT:
        return None
    return tuple(str(number) for number in range(start, end + 1))


def _expand_plain_section_ranges(text: str) -> str:
    """Write each member of a supported section span.

    ``1–3`` names sections 1, 2, and 3. ``1a–1c`` names 1a, 1b, and 1c. An
    unsupported span is removed here. Returning it unchanged lets the label
    scanner keep only the endpoints.
    """

    def replace(match: re.Match[str]) -> str:
        members = _plain_section_span_members(match)
        if members is None:
            return " "
        return " ".join(members)

    return _SE_PLAIN_SECTION_RANGE_RE.sub(replace, text)


def _unsupported_plain_section_spans(text: str) -> tuple[str, ...]:
    """Spans whose endpoints are not the declared section population."""

    found: list[str] = []
    for match in _SE_PLAIN_SECTION_RANGE_RE.finditer(_SE_SFS_ID_RE.sub(" ", text)):
        if _plain_section_span_members(match) is not None:
            continue
        raw = _normalize_space(match.group(0))
        if raw and raw not in found:
            found.append(raw)
    return tuple(found)


def _extract_labels_from_label_list(text: str) -> tuple[str, ...]:
    """Section or point labels in one list. An SFS serial is not a label."""

    text = _expand_plain_section_ranges(_SE_SFS_ID_RE.sub(" ", text))
    return tuple(dict.fromkeys(
        _label_norm(label) for label in re.findall(r"\b(\d+\s*[a-z]?)\b", text, re.IGNORECASE)
    ))


# Compiled at module scope per §1.11.  The tempered-greedy idiom
# (?:(?!anchor).)+? stops at the negative-lookahead anchor but was unbounded,
# risking O(N^2) backtracking on long inputs.  Bounding with
# {0,400}? caps the per-segment scan depth while preserving the stop-at-anchor
# semantic: "up to 400 chars before the dels-att anchor."
# The lookahead previously used \bdels\s+att\b which embeds MAX_REPEAT (\s+) inside
# the outer MAX_REPEAT group — a nested backtracking quantifier.
# Using the literal "dels att" (single space) in the lookahead is safe for
# normalised Swedish statutory text where multiple consecutive spaces are rare.
_SE_REPLACE_CLAUSE_RE = compile_classifier_regex(
    r"(?:dels\s+att|att)\s{1,50}((?:(?!dels att).){0,400}?)\s{1,50}ska(?:ll)? ha följande lydelse",
    re.IGNORECASE | re.DOTALL,
    classifier_id="sweden.grafter.module.911",
    enable_prefilter=True,
)
_SE_REPEAL_CLAUSE_RE = compile_classifier_regex(
    r"(?:dels\s+att|att)\s{1,50}((?:(?!dels att).){0,400}?)\s{1,50}ska(?:ll)? upphöra att gälla",
    re.IGNORECASE | re.DOTALL,
    classifier_id="sweden.grafter.module.915",
    enable_prefilter=True,
)
# Renumber patterns: .+? lazy captures bounded to 200 chars per segment —
# typical section-label lists are under 50 chars.
_SE_RENUMBER_CLAUSE_RE = compile_classifier_regex(
    r"nuvarande\s{1,50}(.{1,200}?)\s{0,10}§{1,2}\s{0,10}ska(?:ll)? betecknas\s{1,50}(.{1,200}?)\s{0,10}§{1,2}",
    re.IGNORECASE | re.DOTALL,
    classifier_id="sweden.grafter.module.921",
    enable_prefilter=True,
)
# A colon binds the number to an SFS serial (``2015:284``). The lookbehind
# also rejects a digit so ``284`` cannot shrink to ``84``. ``284 §`` still is.
# A hyphen or dash joins a span (``1–3``) so the start stays inside the capture.
# Without it the match is only the last endpoint.
_SE_SECTION_LABEL_LIST = (
    r"((?:(?<![:\d])\d+\s{0,3}[a-z]?\b"
    r"(?:\s{0,3}[-\u2013\u2014]\s{0,3}(?<![:\d])\d+\s{0,3}[a-z]?\b)?"
    r"\s{0,3}(?:,|\s{1,5}och\s{1,5})?\s{0,3})+)"
)
_SE_REPLACE_SECTION_LABELS_RE = re.compile(
    r"(?:den\s+nya\s+)?" + _SE_SECTION_LABEL_LIST + r"\s*§{1,2}",
    re.IGNORECASE,
)
_SE_REPEAL_SECTION_LABELS_RE = re.compile(
    _SE_SECTION_LABEL_LIST + r"\s*§{1,2}",
    re.IGNORECASE,
)
_SE_RANGE_SUBJECT_ACT_RE = compile_classifier_regex(
    r"i (?:lagen|förordningen|kungörelsen) \([0-9]{4}:[0-9]{1,5}\)",
    classifier_id="sweden.grafter.range_subject_act",
    enable_prefilter=False,
)
_SE_RANGE_SUBJECT_TITLE_RE = compile_classifier_regex(
    r"rubriken till (?:lagen|förordningen|kungörelsen) \([0-9]{4}:[0-9]{1,5}\) om .{1,300} och",
    classifier_id="sweden.grafter.range_subject_title",
    enable_prefilter=False,
)


def _extract_replace_section_scope(
    clause: str,
) -> tuple[tuple[str, ...], tuple[_SEOfficialReplacementRange, ...]]:
    # Fast guard: "följande lydelse" is required by the regex terminal.
    if 'följande lydelse' not in clause and 'följande lydelse' not in clause.lower():
        return (), ()
    unchaptered = "kap." not in clause.casefold()
    out: list[str] = []
    ranges: list[_SEOfficialReplacementRange] = []
    for match in _SE_REPLACE_CLAUSE_RE.finditer(clause):
        segment = match.group(1)
        for section_match in _SE_REPLACE_SECTION_LABELS_RE.finditer(segment):
            section_list = section_match.group(1)
            for label in _extract_labels_from_label_list(section_list):
                if label not in out:
                    out.append(label)
            prefix = _normalize_space(segment[:section_match.start()]).casefold()
            if not unchaptered or segment[section_match.end():].strip() or (
                prefix and not _SE_RANGE_SUBJECT_ACT_RE.fullmatch(prefix) and not _SE_RANGE_SUBJECT_TITLE_RE.fullmatch(prefix)
            ):
                continue
            # lawvm-regex: owning_parser keeps the replacement clause's explicit numeric endpoints.
            for span in _SE_PLAIN_SECTION_RANGE_RE.finditer(section_list):
                if not span['start_letter'] and not span['end_letter'] and _plain_section_span_members(span):
                    ranges.append(_SEOfficialReplacementRange(int(span['start']), int(span['end'])))
    return tuple(out), tuple(ranges)


def _extract_replace_section_labels_from_clause(clause: str) -> tuple[str, ...]:
    return _extract_replace_section_scope(clause)[0]


def _extract_repealed_section_labels_from_clause(clause: str) -> tuple[str, ...]:
    # Fast guard: "upphöra att gälla" is required by the regex terminal.
    if 'upphöra att gälla' not in clause and 'upphöra att gälla' not in clause.lower():
        return ()
    out: list[str] = []
    for match in _SE_REPEAL_CLAUSE_RE.finditer(clause):
        segment = match.group(1)
        for section_match in _SE_REPEAL_SECTION_LABELS_RE.finditer(segment):
            for label in _extract_labels_from_label_list(section_match.group(1)):
                if label not in out:
                    out.append(label)
    return tuple(out)


def _extract_inserted_section_labels_from_clause(clause: str) -> tuple[str, ...]:
    out: list[str] = []
    for match in re.finditer(
        r"(?:ny|nya)\s+paragra(?:f|fer),\s*(.+?)\s*§{1,2}",
        clause,
        re.IGNORECASE,
    ):
        for label in _extract_labels_from_label_list(match.group(1)):
            if label not in out:
                out.append(label)
    return tuple(out)


# The insertion verb governs the complete authored list. Appendix numbers
# elsewhere in the clause can belong to replacements or quoted language.
_SE_APPENDIX_INSERT_COUNTS = {"en ny bilaga": 1, "två nya bilagor": 2, "tre nya bilagor": 3, "fyra nya bilagor": 4}
_SE_APPENDIX_NAMED_LABEL_RE = compile_classifier_regex(
    r"bilaga (?P<label>[0-9]{1,5}[a-z]?|[a-z])",
    classifier_id="sweden.grafter.appendix_named_label",
    enable_prefilter=False,
)
_SE_SECTION_AND_APPENDIX_INSERT_RE = compile_classifier_regex(
    r"en ny paragraf, [0-9]{1,4} ?[a-z]? §, och en ny bilaga, bilaga (?P<appendix>[0-9]{1,5}[a-z]?|[a-z]),",
    classifier_id="sweden.grafter.section_and_appendix_insert",
    enable_prefilter=False,
)
_SE_APPENDIX_WITH_SECTION_INSERT_RE = compile_classifier_regex(
    r"en ny paragraf, (?P<section>[0-9]{1,4} ?[a-z]?) §, "
    r"en ny bilaga, bilaga (?P<appendix>[0-9]{1,5}[a-z]?|[a-z]), "
    r"och närmast före (?P<anchor>[0-9]{1,4} ?[a-z]?) § en ny rubrik",
    classifier_id="sweden.grafter.appendix_insert_with_section",
    enable_prefilter=False,
)


_SE_COORDINATED_ISSUER_RE = compile_classifier_regex(
    r"(?:enligt riksdagens beslut[0-9]{0,2} föreskrivs[0-9]{0,2}|regeringen föreskriver[0-9]{0,2})",
    classifier_id="sweden.grafter.coordinated_issuer",
    enable_prefilter=False,
)


def _se_published_amendment_work(act: SEOfficialActText) -> str:
    title = _normalize_space(act.title).casefold().removeprefix(f"sfs {act.sfs_id} ")
    return title.partition(" utkom från trycket ")[0].partition(" om ändring i ")[2].removesuffix(";")


def _se_named_appendix_list(text: str) -> tuple[str, ...]:
    if len(text) > 80 or text.count(" och ") > 1 or ", och " in text:
        return ()
    initial, conjunction, last = text.rpartition(" och ")
    if conjunction and "," in last:
        return ()
    terms = initial.split(", ") + [last] if conjunction else [text]
    matches = tuple(_SE_APPENDIX_NAMED_LABEL_RE.fullmatch(term) for term in terms)
    return tuple(match["label"] for match in matches if match is not None) if all(matches) else ()


@dataclass(frozen=True)
class _SEAppendixClauses:
    inserted: tuple[str, ...] = ()
    replaced: tuple[str, ...] = ()


def _extract_appendix_clauses(act: SEOfficialActText) -> _SEAppendixClauses:
    if len(act.enacting_clause) > 1200:
        return _SEAppendixClauses()
    clause = _normalize_space(act.enacting_clause).casefold().removesuffix(".")
    if " bilaga" not in clause:
        return _SEAppendixClauses()
    coordinated = " dels att " in clause
    published = _se_published_amendment_work(act)
    if not published or not act.amended_act_sfs_id or _SE_SFS_ID_RE.findall(published) != [act.amended_act_sfs_id]:
        return _SEAppendixClauses()
    if coordinated:
        if (
            _SE_COORDINATED_ISSUER_RE.fullmatch(clause.partition(" i fråga om ")[0]) is None
            or not _se_declared_work_matches_published_title(act)
        ):
            return _SEAppendixClauses()
        clauses = clause.partition(" dels att ")[2].split(", dels att ")
    else:
        issuer = _SE_REPLACEMENT_ISSUER_RE.match(clause)
        if issuer is None:
            return _SEAppendixClauses()
        clauses = [clause[issuer.end():]]
    permitted_works = {f"i {published}"}
    if coordinated:
        permitted_works.add("")
        work_kind = {"lag": "lagen", "förordning": "förordningen", "kungörelse": "kungörelsen"}.get(act.act_type)
        if work_kind and published.split(" ", 1)[0].endswith(work_kind):
            permitted_works.add(f"i {work_kind}")
    inserted: list[str] = []
    replaced: list[str] = []
    unresolved_sibling = False
    for instruction in clauses:
        replacement = next((terminal for terminal in _SE_REPLACEMENT_TERMINALS if
            instruction.endswith(terminal.removesuffix("."))), "")
        if replacement:
            subject = instruction.removesuffix(replacement.removesuffix("."))
            if coordinated:
                section_labels, section_mark, tail = subject.partition(" §")
                if section_mark and tail in {"", "§"} and all(
                    _SE_CLOSED_REPLACEMENT_TERM_RE.fullmatch(term)
                    for term in section_labels.replace(" och ", ", ").split(", ")
                ):
                    continue
            else:
                subject, binding, work = subject.partition(" till ")
                if not binding or work != published:
                    subject = ""
            if labels := _se_named_appendix_list(subject):
                replaced.extend(labels)
                continue
        subject, verb, body = instruction.partition(" införas ")
        items, terminal, rest = body.partition(" av följande lydelse")
        if verb and terminal and not rest and subject.startswith("det "):
            work, _, modal = subject.removeprefix("det ").rpartition(" ")
            if modal in {"ska", "skall"} and work in permitted_works:
                count_text, _, list_text = items.partition(", ")
                if count := _SE_APPENDIX_INSERT_COUNTS.get(count_text):
                    labels = _se_named_appendix_list(list_text.removesuffix(","))
                    if len(labels) == count:
                        inserted.extend(labels)
                        continue
                elif (match := _SE_APPENDIX_WITH_SECTION_INSERT_RE.fullmatch(items)) and (
                    _label_norm(match["section"]) == _label_norm(match["anchor"])
                ):
                    inserted.append(_label_norm(match["appendix"]))
                    continue
                elif match := _SE_SECTION_AND_APPENDIX_INSERT_RE.fullmatch(items):
                    inserted.append(_label_norm(match["appendix"]))
                    continue
        unresolved_sibling = True
    if unresolved_sibling:
        inserted.clear()
    counts = Counter(inserted)
    return _SEAppendixClauses(
        inserted=tuple(label for label in counts if counts[label] == 1 and label not in replaced),
        replaced=tuple(dict.fromkeys(replaced)),
    )


def _extract_inserted_point_labels_from_clause(clause: str) -> tuple[str, ...]:
    """Recover inserted transition-point labels that are named in the clause."""
    out: list[str] = []
    for match in re.finditer(
        r"ny\s+punkt(?:er)?(?:,|\s+)(.+?)\s+av\s+följande\s+lydelse",
        clause,
        re.IGNORECASE | re.DOTALL,
    ):
        for label in _extract_labels_from_label_list(match.group(1)):
            if label and label not in out:
                out.append(label)
    return tuple(out)


def _extract_section_renumber_pairs_from_clause(clause: str) -> tuple[tuple[str, str], ...]:
    # Fast guard: "betecknas" is required by the regex.
    lo = clause.lower()
    if 'betecknas' not in lo:
        return ()
    out: list[tuple[str, str]] = []
    for match in _SE_RENUMBER_CLAUSE_RE.finditer(clause):
        sources = _extract_labels_from_label_list(match.group(1))
        destinations = _extract_labels_from_label_list(match.group(2))
        if len(sources) != len(destinations):
            continue
        for src, dst in zip(sources, destinations, strict=False):
            if src and dst and (src, dst) not in out:
                out.append((src, dst))
    return tuple(out)


def _section_renumber_arity_mismatch_diagnostics(clause: str, sfs_id: str) -> tuple[dict[str, Any], ...]:
    # Fast guard: "betecknas" is required by the regex.
    lo = clause.lower()
    if 'betecknas' not in lo:
        return ()
    diagnostics: list[dict[str, Any]] = []
    for match in _SE_RENUMBER_CLAUSE_RE.finditer(clause):
        sources = _extract_labels_from_label_list(match.group(1))
        destinations = _extract_labels_from_label_list(match.group(2))
        if len(sources) == len(destinations):
            continue
        diagnostics.append(
            diagnostic_detail(
                rule_id="se_official_clause_renumber_arity_mismatch",
                family="source_pathology",
                phase="parse",
                blocking=True,
                reason=(
                    "Sweden official act renumber clause was skipped because source "
                    "and destination label counts differed."
                ),
                sfs_id=sfs_id,
                source_labels=list(sources),
                destination_labels=list(destinations),
                source_fragment=_normalize_space(match.group(1)),
                destination_fragment=_normalize_space(match.group(2)),
            )
        )
    return tuple(diagnostics)


# A number glued to a colon is an SFS serial tail (``2015:284.``), not a
# point. ``: 1.`` still starts a point because the digit is not glued.
_SE_POINT_PROVISION_RE = compile_classifier_regex(
    r"(?:^|(?<=[\.\n\r:;,]))\s*(?<![:\d])(?P<label>\d+\s*[a-z]?)\.\s+",
    re.IGNORECASE,
    classifier_id="sweden.grafter.module.1065",
    enable_prefilter=True,
)


def _extract_point_provisions_from_payload_text(payload_text: str) -> tuple[SEOfficialProvisionText, ...]:
    """Recover numbered transition-point payloads embedded after the clause marker."""
    matches = list(_SE_POINT_PROVISION_RE.finditer(payload_text))
    if not matches:
        return ()
    provisions: list[SEOfficialProvisionText] = []
    for index, match in enumerate(matches):
        label = _label_norm(match.group("label"))
        if not label:
            continue
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(payload_text)
        text = payload_text[start:end].strip()
        if text:
            provisions.append(SEOfficialProvisionText(label=label, text=text))
    return tuple(provisions)


def _infer_amended_act_sfs_id_from_clause(act: SEOfficialActText) -> str:
    """Recover a missing amended-act SFS ID from a uniquely named enacting clause."""

    if act.amended_act_sfs_id:
        return act.amended_act_sfs_id

    candidates: list[str] = []
    for match in _SFS_ID_RE.finditer(act.enacting_clause):
        candidate = match.group(1)
        if candidate and candidate != act.sfs_id and candidate not in candidates:
            candidates.append(candidate)
    if len(candidates) == 1:
        return candidates[0]
    return ""


def _marker_active(attrs: dict[str, str], as_of: str) -> bool:
    start = attrs.get("RestrictStartDate", "")
    end = attrs.get("RestrictEndDate", "")
    if start and as_of < start:
        return False
    if end and as_of >= end:
        return False
    return True


def extract_se_current_section_texts(payload: bytes | str | dict[str, Any], as_of: str) -> dict[str, str]:
    """Extract active raw section texts from Sweden RK current fulltext at one date."""
    document = _coerce_document(payload)
    fulltext_value = document.get("fulltext") or {}
    if isinstance(fulltext_value, dict):
        fulltext = str(fulltext_value.get("forfattningstext") or "")
    else:
        fulltext = str(fulltext_value or "")
    paragraphs = _split_se_current_raw_blocks(fulltext)
    sections: dict[str, str] = {}
    current_label = ""
    current_blocks: list[str] = []
    current_active = False
    pending_section_attrs: dict[str, str] = {}

    def _flush() -> None:
        if current_label and current_active:
            text = "\n\n".join(block for block in current_blocks if block.strip()).strip()
            if text:
                sections[current_label] = text

    for index, paragraph in enumerate(paragraphs):
        raw_block = "\n".join(line.rstrip() for line in paragraph).strip()
        cleaned_block, block_attrs, block_markers = _extract_markers(
            _join_wrapped_lines([line.strip() for line in paragraph])
        )
        if not cleaned_block and block_markers:
            pending_section_attrs.update(block_attrs)
            continue

        next_cleaned_block = ""
        if index + 1 < len(paragraphs):
            next_cleaned_block, _, _ = _extract_markers(
                _join_wrapped_lines([line.strip() for line in paragraphs[index + 1]])
            )

        section_match = _SECTION_RE.match(cleaned_block)
        if section_match:
            _flush()
            attrs = dict(pending_section_attrs)
            attrs.update(block_attrs)
            current_label = _label_norm(section_match.group("label"))
            current_blocks = []
            pending_section_attrs.clear()
            current_active = _marker_active(attrs, as_of)
            tail = _normalize_space(section_match.group("tail") or "")
            if current_active and tail:
                current_blocks.append(tail)
            continue

        pending_section_attrs.clear()
        if current_active and current_label and _looks_like_heading(cleaned_block, next_cleaned_block):
            _flush()
            current_label = ""
            current_blocks = []
            current_active = False
            continue

        if current_active and current_label and raw_block:
            current_blocks.append(raw_block)
    _flush()
    return sections


def canonicalize_se_table_section_text(text: str) -> str:
    """Canonicalize Sweden two-column table sections into a stable row signature."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"\s*Förordning\s+\(\d{4}:\d+\)\.\s*$", "", normalized.strip())
    if "Uppgift lämnas av" not in normalized:
        return _normalize_space(normalized)

    def _finalize_row(
        rows: list[str],
        row_num: str,
        authority_parts: list[str],
        desc_parts: list[str],
    ) -> None:
        authority = _normalize_space(" ".join(part for part in authority_parts if part.strip()))
        desc = _normalize_space(" ".join(part for part in desc_parts if part.strip()))
        rows.append(f"{row_num}:{authority}|{desc}")

    rows: list[str] = []
    intro_parts: list[str] = []
    row_num = ""
    authority_parts: list[str] = []
    desc_parts: list[str] = []

    # If a numbered row was glued onto the previous paragraph, force a split.
    normalized = re.sub(r"(?<=\.)\s+(\d+\.\s+[A-ZÅÄÖ])", r"\n\n\1", normalized)
    paragraphs = _split_paragraphs_preserve_lines(normalized)
    current_style = any(
        any(("\t" in line or _TABLE_COLUMN_SPLIT_RE.search(line)) and _TABLE_ROW_START_RE.match(line) for line in para)
        for para in paragraphs
    )

    if current_style:
        for para in paragraphs:
            for raw_line in para:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                if "Uppgift lämnas av" in stripped and "Uppgift lämnas om" in stripped:
                    continue
                if stripped in {"Uppgift lämnas av", "Uppgift lämnas om"}:
                    continue
                row_match = _TABLE_ROW_START_RE.match(stripped)
                if row_match:
                    if row_num:
                        _finalize_row(rows, row_num, authority_parts, desc_parts)
                    row_num = row_match.group(1)
                    authority_parts = []
                    desc_parts = []
                    remainder = row_match.group(2)
                    split = _TABLE_COLUMN_SPLIT_RE.split(remainder, maxsplit=1)
                    authority_parts.append(split[0].strip())
                    if len(split) > 1 and split[1].strip():
                        desc_parts.append(split[1].strip())
                    continue
                if not row_num:
                    intro_parts.append(stripped)
                    continue
                split = _TABLE_COLUMN_SPLIT_RE.split(raw_line.rstrip(), maxsplit=1)
                if len(split) > 1:
                    left = split[0].strip()
                    right = split[1].strip()
                    if left:
                        authority_parts.append(left)
                    if right:
                        desc_parts.append(right)
                else:
                    desc_parts.append(stripped)
        if row_num:
            _finalize_row(rows, row_num, authority_parts, desc_parts)
    else:
        for para in paragraphs:
            block = _join_wrapped_lines([line.strip() for line in para])
            if not block:
                continue
            if block in {"Uppgift lämnas av", "Uppgift lämnas om"}:
                continue
            if block == "Uppgift lämnas av Uppgift lämnas om":
                continue
            row_match = _TABLE_ROW_START_RE.match(block)
            if row_match:
                if row_num:
                    _finalize_row(rows, row_num, authority_parts, desc_parts)
                row_num = row_match.group(1)
                authority_parts = [row_match.group(2)]
                desc_parts = []
                continue
            if not row_num:
                intro_parts.append(block)
            else:
                desc_parts.append(block)
        if row_num:
            _finalize_row(rows, row_num, authority_parts, desc_parts)

    intro = _normalize_space(" ".join(intro_parts))
    intro = re.sub(r"\s+Uppgift lämnas av(?:\s+Uppgift lämnas om)?\s*$", "", intro).strip()
    if intro:
        return " || ".join([intro, *rows])
    return " || ".join(rows)


def _se_source_urls_to_dict(urls: SESourceUrls) -> dict[str, Any]:
    return {
        "official_sfs_doc_url": urls.official_sfs_doc_url,
        "official_sfs_pdf_url": urls.official_sfs_pdf_url,
        "rk_sfst_url": urls.rk_sfst_url,
        "rk_beta_base_url": urls.rk_beta_base_url,
        "rk_beta_current_url": urls.rk_beta_current_url,
        "rk_sfsr_url": urls.rk_sfsr_url,
        "riksdagen_sfs_url": urls.riksdagen_sfs_url,
    }


def _se_parliamentary_package_link_to_dict(link: SEParliamentaryPackageLink) -> dict[str, Any]:
    return {
        "sfs_id": link.sfs_id,
        "prop_id": link.prop_id,
        "bet_id": link.bet_id,
        "rskr_id": link.rskr_id,
        "eu_reference": link.eu_reference,
        "riksdagen_document_urls": list(link.riksdagen_document_urls),
    }


def _se_amendment_register_entry_to_dict(entry: SEAmendmentRegisterEntry) -> dict[str, Any]:
    return {
        "base_sfs_id": entry.base_sfs_id,
        "amending_sfs_id": entry.amending_sfs_id,
        "amending_title": entry.amending_title,
        "scope_text": entry.scope_text,
        "effective_date": entry.effective_date,
        "has_overgangsbestammelser": entry.has_overgangsbestammelser,
        "preparatory_works": entry.preparatory_works,
        "parliamentary_links": [
            _se_parliamentary_package_link_to_dict(link)
            for link in entry.parliamentary_links
        ],
        "raw_row_text": entry.raw_row_text,
    }


def se_source_record_to_dict(source_record: SESourceRecord) -> dict[str, Any]:
    return {
        "sfs_id": source_record.sfs_id,
        "title": source_record.title,
        "act_type": source_record.act_type,
        "department": source_record.department,
        "issued_date": source_record.issued_date,
        "published_date": source_record.published_date,
        "effective_markers": list(source_record.effective_markers),
        "amended_through_sfs": source_record.amended_through_sfs,
        "repealed": source_record.repealed,
        "repealed_by_sfs": source_record.repealed_by_sfs,
        "repeal_date": source_record.repeal_date,
        "source_urls": _se_source_urls_to_dict(source_record.source_urls),
        "source_text_kind": source_record.source_text_kind,
        "source_confidence": source_record.source_confidence.value,
        "parliamentary_links": [
            _se_parliamentary_package_link_to_dict(link)
            for link in source_record.parliamentary_links
        ],
        "amendment_register": [
            _se_amendment_register_entry_to_dict(entry)
            for entry in source_record.amendment_register
        ],
        "source_diagnostics": [dict(item) for item in source_record.source_diagnostics],
    }


def se_compile_adjudication_to_dict(item: CompileAdjudication) -> dict[str, Any]:
    return {
        "kind": item.kind,
        "message": item.message,
        "source_statute": item.source_statute,
        "blocking": item.blocking,
        "phase": item.phase,
        "op_id": item.op_id,
        "detail": dict(item.detail),
    }


def _se_official_provision_text_to_dict(item: SEOfficialProvisionText) -> dict[str, Any]:
    return {"label": item.label, "text": item.text}


def _se_official_heading_text_to_dict(item: SEOfficialHeadingText) -> dict[str, Any]:
    return {"before_label": item.before_label, "text": item.text}


def _se_official_appendix_text_to_dict(item: SEOfficialAppendixText) -> dict[str, Any]:
    return {"label": item.label, "title": item.title, "text": item.text}


def _se_text_patch_spec_to_dict(text_patch: TextPatchSpec) -> dict[str, Any]:
    selector = text_patch.selector
    selection: dict[str, WireValue] = {
        "match_text": selector.match_text,
        "occurrence": selector.occurrence,
    }
    if selector.end_match_text is not None:
        selection["end_match_text"] = selector.end_match_text
    if selector.end_occurrence:
        selection["end_occurrence"] = selector.end_occurrence
    if selector.occurrence_mode != "Auto":
        selection["occurrence_mode"] = selector.occurrence_mode
    if selector.selection is not None:
        selection["selection"] = selector.selection.value
    return {
        "kind": text_patch.kind.value,
        "selector": selection,
        "replacement": text_patch.replacement,
    }


def se_official_act_text_to_dict(act_text: SEOfficialActText) -> dict[str, Any]:
    return {
        "sfs_id": act_text.sfs_id,
        "title": act_text.title,
        "act_type": act_text.act_type,
        "amended_act_sfs_id": act_text.amended_act_sfs_id,
        "is_amending_act": act_text.is_amending_act,
        "published_date": act_text.published_date,
        "issued_date": act_text.issued_date,
        "enacting_clause": act_text.enacting_clause,
        "effective_clause": act_text.effective_clause,
        "affected_section_labels": list(act_text.affected_section_labels),
        "provisions": [
            _se_official_provision_text_to_dict(item) for item in act_text.provisions
        ],
        "inserted_headings": [
            _se_official_heading_text_to_dict(item) for item in act_text.inserted_headings
        ],
        "appendices": [
            _se_official_appendix_text_to_dict(item) for item in act_text.appendices
        ],
        "signatories": list(act_text.signatories),
        "footnotes": list(act_text.footnotes),
    }


def se_official_clause_surface_to_dict(clause_surface: SEOfficialClauseSurface) -> dict[str, Any]:
    return {
        "sfs_id": clause_surface.sfs_id,
        "title": clause_surface.title,
        "amended_act_sfs_id": clause_surface.amended_act_sfs_id,
        "is_amending_act": clause_surface.is_amending_act,
        "enacting_clause": clause_surface.enacting_clause,
        "effective_clause": clause_surface.effective_clause,
        "affected_section_labels": list(clause_surface.affected_section_labels),
        "repealed_section_labels": list(clause_surface.repealed_section_labels),
        "renumber_pairs": [list(pair) for pair in clause_surface.renumber_pairs],
        "replace_section_labels": list(clause_surface.replace_section_labels),
        "inserted_section_labels": list(clause_surface.inserted_section_labels),
        "inserted_appendix_labels": list(clause_surface.inserted_appendix_labels),
        "replaced_appendix_labels": list(clause_surface.replaced_appendix_labels),
        "effective_date": clause_surface.effective_date,
    }


def se_official_payload_surface_to_dict(payload_surface: SEOfficialPayloadSurface) -> dict[str, Any]:
    return {
        "provisions": [
            _se_official_provision_text_to_dict(item) for item in payload_surface.provisions
        ],
        "inserted_headings": [
            _se_official_heading_text_to_dict(item)
            for item in payload_surface.inserted_headings
        ],
        "appendices": [
            _se_official_appendix_text_to_dict(item) for item in payload_surface.appendices
        ],
    }


def se_official_elaboration_to_dict(elaboration: SEOfficialElaboratedIntent) -> dict[str, Any]:
    return {
        "clause_surface": se_official_clause_surface_to_dict(elaboration.clause_surface),
        "payload_surface": se_official_payload_surface_to_dict(elaboration.payload_surface),
        "issued_date": elaboration.issued_date,
        "provision_labels": list(elaboration.provision_labels),
        "supported_section_labels": list(elaboration.supported_section_labels),
        "inserted_heading_labels": list(elaboration.inserted_heading_labels),
        "appendix_labels": list(elaboration.appendix_labels),
    }


def _se_official_effect_plan_item_to_dict(item: SEOfficialEffectPlanItem) -> dict[str, Any]:
    row = {
        "kind": item.kind,
        "target_label": item.target_label,
        "destination_label": item.destination_label,
        "payload_label": item.payload_label,
        "text_patch": (
            _se_text_patch_spec_to_dict(item.text_patch)
            if item.text_patch is not None
            else None
        ),
        "is_temporal_expiry": item.is_temporal_expiry,
        "expiry_boundary_date": item.expiry_boundary_date,
    }
    if proof := item.interstitial_replacement:
        row["interstitial_replacement"] = {
            "first_section": str(proof.span.first),
            "last_section": str(proof.span.last),
            "prior_sfs_id": proof.prior_sfs_id,
        }
    if item.target_address is not None:
        row["target_path"] = [list(step) for step in item.target_address.path]
    if item.heading_scope_unproved:
        row["heading_scope_unproved"] = True
    return row


def se_official_effect_plan_to_dict(plan: SEOfficialEffectsPlan) -> dict[str, Any]:
    return {
        "sfs_id": plan.sfs_id,
        "title": plan.title,
        "amended_act_sfs_id": plan.amended_act_sfs_id,
        "is_amending_act": plan.is_amending_act,
        "enacting_clause": plan.enacting_clause,
        "effective_clause": plan.effective_clause,
        "effective_date": plan.effective_date,
        "issued_date": plan.issued_date,
        "elaboration": (
            se_official_elaboration_to_dict(plan.elaboration)
            if plan.elaboration is not None
            else None
        ),
        "frontier_classification": plan.frontier_classification,
        "frontier_detail": plan.frontier_detail,
        "planned_items": [
            _se_official_effect_plan_item_to_dict(item) for item in plan.planned_items
        ],
        "planned_operation_count": plan.planned_operation_count,
    }


def _se_expiry_override_to_dict(override: ExpiryOverride) -> dict[str, Any]:
    return {
        "source_statute_id": override.source_statute_id,
        "source_title": override.source_title,
        "enacted": override.enacted,
        "effective": override.effective,
        "new_expires": override.new_expires,
        "section_labels": list(override.section_labels),
    }


def _se_operation_source_to_dict(source: OperationSource) -> dict[str, Any]:
    return {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": [
            _se_expiry_override_to_dict(item) for item in source.expiry_chain
        ],
        "raw_text": source.raw_text,
        "source_anchor": (
            source.source_anchor.as_jsonable()
            if source.source_anchor is not None
            else None
        ),
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }


def _se_scope_predicate_to_dict(predicate: ScopePredicate) -> dict[str, Any]:
    return {
        "dimension": predicate.dimension,
        "includes": list(predicate.includes),
    }


def _record_se_official_act_payload_row_diagnostic(
    diagnostics_out: list[dict[str, Any]] | None,
    *,
    rule_id: str,
    reason: str,
    sfs_id: str,
    row_family: str,
    row_index: int,
) -> None:
    if diagnostics_out is None:
        return
    diagnostics_out.append(
        diagnostic_detail(
            rule_id=rule_id,
            family="source_pathology",
            phase="payload",
            blocking=True,
            reason=reason,
            sfs_id=sfs_id,
            row_family=row_family,
            row_index=row_index,
        )
    )


def _se_legal_address_to_dict(address: LegalAddress | None) -> dict[str, WireValue] | None:
    if address is None:
        return None
    row: dict[str, WireValue] = {
        "path": [list(step) for step in address.path],
        "special": address.special.value if address.special else None,
    }
    if address.ordinals:
        row["ordinals"] = [list(frame) for frame in address.ordinals]
    if address.root is not None:
        row["root"] = address.root
    return row


def _se_legal_address_from_dict(row: dict[str, Any]) -> LegalAddress:
    return LegalAddress(
        path=tuple((str(kind), str(label)) for kind, label in row.get("path", [])),
        special=FacetKind(row["special"]) if row.get("special") else None,
        ordinals=tuple((index, ordinal) for index, ordinal in row.get("ordinals", [])),
        root=row.get("root"),
    )


def se_legal_operation_to_dict(op: LegalOperation) -> dict[str, Any]:
    patch = op.text_patch
    data = {
        "op_id": op.op_id,
        "sequence": op.sequence,
        "action": op.action.value,
        "target": _se_legal_address_to_dict(op.target),
        "payload": op.payload.to_jsonable_dict() if op.payload is not None else None,
        "anchor": _se_legal_address_to_dict(op.anchor),
        "destination": _se_legal_address_to_dict(op.destination),
        "source": _se_operation_source_to_dict(op.source) if op.source is not None else None,
        "applicability": [
            _se_scope_predicate_to_dict(predicate) for predicate in op.applicability
        ],
        "provenance_tags": list(op.provenance_tags),
        "group_id": op.group_id,
        "text_patch": _se_text_patch_spec_to_dict(patch) if patch is not None else None,
    }
    return data


# Earlier Sweden rows serialized Python Enum display names. Keep that exact
# wire spelling readable alongside the current values and older flat rows.
_SE_HISTORICAL_TEXT_PATCH_KINDS = {str(kind): kind.value for kind in TextPatchKindEnum}


def se_legal_operation_from_dict(data: dict[str, Any]) -> LegalOperation:
    action_str = str(data.get("action") or "replace")
    # Route through the codec so persisted rows written before the TEXT_PATCH
    # collapse (§2.1 O6) — action strings "text_replace" / "text_repeal" — still
    # round-trip; both alias to StructuralAction.TEXT_PATCH.
    action = structural_action_from_str(action_str)
    target = _se_legal_address_from_dict(data.get("target") or {})
    payload = irnode_from_dict(data["payload"]) if isinstance(data.get("payload"), dict) else None
    source = OperationSource(**data["source"]) if isinstance(data.get("source"), dict) else None
    anchor_dict = data.get("anchor")
    anchor = _se_legal_address_from_dict(anchor_dict) if isinstance(anchor_dict, dict) and anchor_dict else None
    destination_dict = data.get("destination")
    destination = (
        _se_legal_address_from_dict(destination_dict)
        if isinstance(destination_dict, dict) and destination_dict
        else None
    )
    text_patch_data = data.get("text_patch")
    text_patch = None
    if isinstance(text_patch_data, dict):
        selector_raw = text_patch_data.get("selector")
        selector_data = selector_raw if isinstance(selector_raw, dict) else {}
        match_text = str(selector_data.get("match_text") or "")
        if match_text:
            stored_kind = str(text_patch_data.get("kind") or "replace")
            kind = TextPatchKindEnum(_SE_HISTORICAL_TEXT_PATCH_KINDS.get(stored_kind, stored_kind))
            stored_selection = selector_data.get("selection")
            text_patch = TextPatchSpec(
                kind=kind,
                selector=TextSelector(
                    match_text=match_text,
                    occurrence=int(selector_data.get("occurrence") or 0),
                    end_match_text=selector_data.get("end_match_text"),
                    end_occurrence=int(selector_data.get("end_occurrence") or 0),
                    occurrence_mode=selector_data.get("occurrence_mode", "Auto"),
                    selection=TextOccurrenceSelection(stored_selection) if stored_selection is not None else None,
                ),
                replacement=None if kind is TextPatchKindEnum.DELETE else text_patch_data.get("replacement"),
            )
    if text_patch is None:
        legacy_match = str(data.get("text_match") or "")
        if legacy_match:
            legacy_replacement = data.get("text_replacement")
            legacy_occurrence = int(data.get("text_occurrence") or 0)
            # ``action_str == "text_repeal"`` preserves the pre-collapse
            # TEXT_REPEAL signal now that both text actions parse to TEXT_PATCH.
            if action_str == "text_repeal" or legacy_replacement is None:
                text_patch = TextPatchSpec(
                    kind=TextPatchKindEnum.DELETE,
                    selector=TextSelector(
                        match_text=legacy_match,
                        occurrence=legacy_occurrence,
                    ),
                )
            else:
                text_patch = TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(
                        match_text=legacy_match,
                        occurrence=legacy_occurrence,
                    ),
                    replacement=str(legacy_replacement),
                )
    return LegalOperation(
        op_id=str(data.get("op_id") or ""),
        sequence=int(data.get("sequence") or 0),
        action=action,
        target=target,
        payload=payload,
        anchor=anchor,
        destination=destination,
        source=source,
        provenance_tags=tuple(str(note) for note in data.get("provenance_tags", [])),
        text_patch=text_patch,
        group_id=data.get("group_id"),
    )


def _extract_markers(text: str) -> tuple[str, dict[str, str], list[str]]:
    attrs: dict[str, str] = {}
    markers: list[str] = []
    for match in _MARKER_RE.finditer(text):
        phrase = _normalize_space(match.group("phrase"))
        kind = match.group("kind")
        date = match.group("date")
        markers.append(f"{phrase} {date}".strip())
        if kind == "I":
            attrs["RestrictStartDate"] = date
        elif kind == "U":
            attrs["RestrictEndDate"] = date
    cleaned = _normalize_space(_MARKER_RE.sub("", text))
    return cleaned, attrs, markers


def _label_norm(label: str) -> str:
    return _normalize_space(label.replace("§", "")).replace(" ", "")


def _build_rk_urls(sfs_id: str) -> SESourceUrls:
    encoded = quote(sfs_id, safe="")
    doc_token = sfs_id.replace(":", "")
    return SESourceUrls(
        official_sfs_doc_url=f"https://svenskforfattningssamling.se/doc/{doc_token}.html",
        rk_sfst_url=f"https://rkrattsbaser.gov.se/sfst?bet={sfs_id}",
        rk_beta_base_url=f"https://beta.rkrattsbaser.gov.se/sfs/item?bet={encoded}&tab=grundforfattning",
        rk_beta_current_url=f"https://beta.rkrattsbaser.gov.se/sfs/item?bet={encoded}&tab=forfattningstext",
        rk_sfsr_url=f"https://rkrattsbaser.gov.se/sfsr?bet={sfs_id}",
    )


def se_official_doc_url(sfs_id: str) -> str:
    """Return the official Svensk författningssamling document page URL."""
    return _build_rk_urls(sfs_id).official_sfs_doc_url or ""


def parse_se_official_pdf_url(doc_html: bytes | str, doc_url: str) -> str | None:
    """Extract the official PDF URL from an SFS document page HTML blob."""
    if isinstance(doc_html, bytes):
        doc_html = doc_html.decode("utf-8", errors="replace")
    match = _PDF_HREF_RE.search(doc_html)
    if not match:
        return None
    return urljoin(doc_url, match.group(1))


def enrich_se_source_record_with_doc_page(
    source_record: SESourceRecord,
    doc_html: bytes | str,
    doc_url: str | None = None,
) -> SESourceRecord:
    """Attach official SFS page-derived URLs to an existing source record."""
    resolved_doc_url = (
        doc_url or source_record.source_urls.official_sfs_doc_url or se_official_doc_url(source_record.sfs_id)
    )
    pdf_url = parse_se_official_pdf_url(doc_html, resolved_doc_url)
    return replace(
        source_record,
        source_urls=replace(
            source_record.source_urls,
            official_sfs_doc_url=resolved_doc_url,
            official_sfs_pdf_url=pdf_url,
        ),
    )


def se_pdf_bytes_to_text(
    pdf_bytes: bytes,
    *,
    pdftotext_bin: str = "pdftotext",
    timeout: int = 30,
    findings_out: list[Finding] | None = None,
) -> str | None:
    """Extract plain text from PDF bytes using `pdftotext` subprocess.

    Unexpected failures (any exception other than ``FileNotFoundError`` /
    ``OSError`` / ``subprocess.TimeoutExpired``) are witnessed via a typed
    ``Finding(kind=UNEXPECTED_PHASE_FAILURE)`` carrying ``rule_id`` /
    ``clause_text`` (the offending pdf_bytes head, truncated 400 chars) /
    ``source_artifact`` (the pdftotext binary name). When the caller plumbs
    ``findings_out`` the Finding is appended there (per-statute audit-trail
    sink, threaded from the caller); otherwise ``log_emitter`` keeps stderr
    WARNING visibility so the swallow is still observed — never silent
    (AGENTS.md §1.10). The ``cleanup_unlink`` swallow inside ``finally``
    shares the same sink-dispatch (it inherits ``findings_out``).
    """
    tmp_path: str | None = None
    try:
        # ``tempfile.TemporaryDirectory`` context manager cleans up the
        # intermediate PDF on every exit path (normal return, exception,
        # early-return). The prior ``NamedTemporaryFile(delete=False)`` shape
        # placed the cleanup ``Path(tmp_path).unlink(missing_ok=True)`` in the
        # ``finally`` block below — necessary because the file was created
        # outside a context manager and had to be manually unlinked; with the
        # directory-scoped tempdir the context manager already handles cleanup
        # by the time the ``finally`` block runs, so the ``Path.unlink`` there
        # is now defense-in-depth (a no-op for the current tempdir-scoped
        # pdf_path, retained so the ``cleanup_unlink`` named_swallow witness
        # path below stays reachable for any future codepath that escapes the
        # tempdir). Mirrors the corrigendum.py ``_pdf_page_count`` migration
        # at iter2 W6 LOW-1 (tests/test_corrigendum_fail_loud.py).
        with tempfile.TemporaryDirectory(prefix="se_grafter_pdf_") as tmpdir:
            pdf_path = Path(tmpdir) / "input.pdf"
            pdf_path.write_bytes(pdf_bytes)
            tmp_path = str(pdf_path)
            result = subprocess.run(
                [pdftotext_bin, tmp_path, "-"],
                capture_output=True,
                timeout=timeout,
            )
            if result.returncode != 0:
                return None
            return result.stdout.decode("utf-8", errors="replace")
    except FileNotFoundError:
        # pdftotext binary is not installed.
        return None
    except (OSError, subprocess.TimeoutExpired):
        # Expected sub-process failures: file-system I/O errors, timeout, etc.
        # — narrow and silent (matches the prior swallow's intent).
        return None
    except Exception as exc:
        # Unexpected exception: route through named_swallow so a typed Finding
        # witnesses the swallow (AGENTS.md §1.10). Previously this branch was
        # ``except Exception: return None`` silently. Sink dispatch mirrors
        # the corpus.py:122 named_swallow precedent: when the caller plumbed
        # ``findings_out``, the Finding lands in that per-statute audit-trail
        # list; otherwise ``log_emitter`` keeps stderr WARNING visibility.
        from lawvm.core.named_swallow import build_named_swallow_finding, log_emitter

        finding = build_named_swallow_finding(
            rule_id="se_grafter_pdf_bytes_to_text_subprocess",
            exception=exc,
            op_id=None,
            clause_text=(
                pdf_bytes[:400].decode("utf-8", errors="replace")
                if pdf_bytes
                else ""
            ),
            jurisdiction="se",
            source_artifact=pdftotext_bin,
        )
        if findings_out is not None:
            findings_out.append(finding)
        else:
            log_emitter()(finding)
        return None
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                # Expected (file already removed by SIGCHLD race, etc.) — silent.
                pass
            except Exception as exc:
                # Cleanup-path unexpected: witnessed via named_swallow (§1.10).
                # Shared sink dispatch with the main-body swallow above — the
                # cleanup path inherits ``findings_out`` so a plumbed caller
                # sees both swallows in the same per-statute audit-trail list.
                from lawvm.core.named_swallow import build_named_swallow_finding, log_emitter

                finding = build_named_swallow_finding(
                    rule_id="se_grafter_pdf_bytes_to_text_cleanup_unlink",
                    exception=exc,
                    op_id=None,
                    clause_text=f"tmp_path={tmp_path}",
                    jurisdiction="se",
                    source_artifact=pdftotext_bin,
                )
                if findings_out is not None:
                    findings_out.append(finding)
                else:
                    log_emitter()(finding)


def _parse_parliamentary_links(sfs_id: str, raw_text: str) -> tuple[SEParliamentaryPackageLink, ...]:
    raw_text = _normalize_space(raw_text)
    if not raw_text:
        return ()
    prop_match = _PROP_RE.search(raw_text)  # lawvm-regex: witness_only prop id is source metadata written to the link record; no replay branch reads it
    bet_match = _BET_RE.search(raw_text)  # lawvm-regex: witness_only bet id is source metadata written to the link record; no replay branch reads it
    rskr_match = _RSKR_RE.search(raw_text)  # lawvm-regex: witness_only rskr id is source metadata written to the link record; no replay branch reads it
    if not any((prop_match, bet_match, rskr_match)):
        return ()
    return (
        SEParliamentaryPackageLink(
            sfs_id=sfs_id,
            prop_id=_normalize_space(prop_match.group(1)) if prop_match else "",
            bet_id=_normalize_space(bet_match.group(1)) if bet_match else "",
            rskr_id=_normalize_space(rskr_match.group(1)) if rskr_match else "",
        ),
    )


def _parse_amended_through(raw_text: Any) -> str:
    if not isinstance(raw_text, str):
        return ""
    match = _SFS_ID_RE.search(raw_text)
    return match.group(1) if match else ""


def _classify_source_confidence(document: dict[str, Any]) -> SESourceConfidence:
    fulltext = document.get("fulltext") or {}
    if isinstance(fulltext, dict):
        fulltext_text = str(fulltext.get("forfattningstext") or "")
    else:
        fulltext_text = str(fulltext or "")
    has_fulltext = bool(fulltext_text.strip())
    has_register_rows = bool(document.get("andringsforfattningar"))
    if has_fulltext and has_register_rows:
        return SESourceConfidence.CURRENT_TEXT_PLUS_REGISTER
    if has_fulltext:
        return SESourceConfidence.CURRENT_TEXT_ONLY
    return SESourceConfidence.OFFICIAL_PDF_ONLY


def _record_se_amendment_register_diagnostic(
    diagnostics_out: list[dict[str, Any]] | None,
    *,
    rule_id: str,
    reason: str,
    base_sfs_id: str,
    register_type: str,
    row_index: int | None = None,
    row_type: str = "",
) -> None:
    if diagnostics_out is None:
        return
    extra: dict[str, Any] = {}
    if row_index is not None:
        extra["row_index"] = row_index
        extra["row_type"] = row_type
    diagnostics_out.append(
        diagnostic_detail(
            rule_id=rule_id,
            family="source_pathology",
            phase="extraction",
            blocking=True,
            reason=reason,
            base_sfs_id=base_sfs_id,
            register_type=register_type,
            **extra,
        )
    )


def _record_se_current_text_diagnostic(
    diagnostics_out: list[dict[str, Any]],
    *,
    rule_id: str,
    reason: str,
    sfs_id: str,
    block_index: int,
    item_label: str = "",
    item_text: str = "",
    marker_text: str = "",
    next_block_text: str = "",
) -> None:
    detail: dict[str, Any] = {}
    if item_label:
        detail["item_label"] = item_label
    if item_text:
        detail["item_text"] = _normalize_space(item_text)
    if marker_text:
        detail["marker_text"] = _normalize_space(marker_text)
    if next_block_text:
        detail["next_block_text"] = _normalize_space(next_block_text)
    diagnostics_out.append(
        diagnostic_detail(
            rule_id=rule_id,
            family="source_pathology",
            phase="extraction",
            blocking=True,
            reason=reason,
            sfs_id=sfs_id,
            block_index=block_index,
            detail=detail,
        )
    )


def parse_se_amendment_register(
    payload: bytes | str | dict[str, Any],
    *,
    diagnostics_out: list[dict[str, Any]] | None = None,
) -> list[SEAmendmentRegisterEntry]:
    """Parse Sweden amendment-register rows from an RK-style JSON document."""
    document = _coerce_document(payload)
    base_sfs_id = str(document.get("beteckning") or "")
    raw_rows = document.get("andringsforfattningar")
    rows = raw_rows if raw_rows is not None else []
    if not isinstance(rows, list):
        _record_se_amendment_register_diagnostic(
            diagnostics_out,
            rule_id="se_official_amendment_register_invalid_shape",
            reason="official amendment register field did not contain a JSON array",
            base_sfs_id=base_sfs_id,
            register_type=type(rows).__name__,
        )
        return []

    entries: list[SEAmendmentRegisterEntry] = []
    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            _record_se_amendment_register_diagnostic(
                diagnostics_out,
                rule_id="se_official_amendment_register_row_invalid_shape",
                reason="official amendment register row was skipped because it was not a JSON object",
                base_sfs_id=base_sfs_id,
                register_type=type(rows).__name__,
                row_index=row_index,
                row_type=type(row).__name__,
            )
            continue
        scope_text = _normalize_space(str(row.get("anteckningar") or ""))
        preparatory_works = _normalize_space(str(row.get("forarbeten") or ""))
        raw_row_text = _normalize_space(
            " | ".join(
                part
                for part in (
                    str(row.get("beteckning") or ""),
                    str(row.get("rubrik") or ""),
                    scope_text,
                    preparatory_works,
                )
                if part
            )
        )
        entries.append(
            SEAmendmentRegisterEntry(
                base_sfs_id=base_sfs_id,
                amending_sfs_id=str(row.get("beteckning") or ""),
                amending_title=_normalize_space(str(row.get("rubrik") or "")),
                scope_text=scope_text,
                effective_date=_date_only(row.get("ikraftDateTime")),
                has_overgangsbestammelser=bool(row.get("ikraftOvergangsbestammelse")),
                preparatory_works=preparatory_works,
                parliamentary_links=_parse_parliamentary_links(
                    str(row.get("beteckning") or ""),
                    preparatory_works,
                ),
                raw_row_text=raw_row_text,
            )
        )
    return entries


def parse_se_source_record(payload: bytes | str | dict[str, Any]) -> SESourceRecord:
    """Build a typed Sweden SourceRecord from an RK-style JSON document."""
    document = _coerce_document(payload)
    fulltext = document.get("fulltext") or {}
    if not isinstance(fulltext, dict):
        fulltext = {"forfattningstext": str(fulltext)}
    organisation = document.get("organisation") or {}
    if not isinstance(organisation, dict):
        organisation = {}
    register = document.get("register") or {}
    if not isinstance(register, dict):
        register = {}
    title = _normalize_space(str(document.get("rubrik") or ""))
    sfs_id = str(document.get("beteckning") or "")
    source_diagnostics: list[dict[str, Any]] = []
    amendment_register = tuple(
        parse_se_amendment_register(
            document,
            diagnostics_out=source_diagnostics,
        )
    )

    marker_values: list[str] = []
    effective_date = _date_only(document.get("ikraftDateTime"))
    if effective_date:
        marker_values.append(f"Ikraft {effective_date}")
    if bool(document.get("ikraftOvergangsbestammelse")):
        marker_values.append("Ikraft via overgangsbestammelse")
    repeal_date = _date_only(document.get("upphavdDateTime"))
    if repeal_date:
        marker_values.append(f"Upphavd {repeal_date}")

    return SESourceRecord(
        sfs_id=sfs_id,
        title=title,
        act_type=_normalize_space(str(document.get("forfattningstypNamn") or "")).lower(),
        department=_normalize_space(str(organisation.get("namnOchEnhet") or organisation.get("namn") or "")),
        issued_date=_date_only(fulltext.get("utfardadDateTime")),
        published_date=_date_only(document.get("publiceradDateTime")),
        effective_markers=tuple(marker_values),
        amended_through_sfs=_parse_amended_through(fulltext.get("andringInford")),
        repealed=bool(document.get("upphavdDateTime") or fulltext.get("upphavdGenom")),
        repealed_by_sfs=_parse_amended_through(fulltext.get("upphavdGenom")),
        repeal_date=repeal_date,
        source_urls=_build_rk_urls(sfs_id),
        source_text_kind="current_consolidated_html" if fulltext.get("forfattningstext") else "",
        source_confidence=_classify_source_confidence(document),
        parliamentary_links=_parse_parliamentary_links(
            sfs_id,
            str(register.get("forarbeten") or ""),
        ),
        amendment_register=amendment_register,
        source_diagnostics=tuple(source_diagnostics),
    )


def _append_subsection(section: _SEMutableNode, text: str) -> _SEMutableNode:
    subsection_count = sum(1 for child in section.children if child.kind == "subsection")
    node = _SEMutableNode(kind="subsection", label=str(subsection_count + 1), text=text)
    section.children.append(node)
    return node


def _last_subsection(section: _SEMutableNode) -> _SEMutableNode | None:
    for child in reversed(section.children):
        if child.kind == "subsection":
            return child
    return None


def _append_item(section: _SEMutableNode, label: str, text: str) -> None:
    subsection = _last_subsection(section)
    if subsection is None:
        subsection = _append_subsection(section, "")
    subsection.children.append(_SEMutableNode(kind="item", label=label, text=text))


def _container_last_subsection(container: _SEMutableNode) -> _SEMutableNode | None:
    for child in reversed(container.children):
        if child.kind == "subsection":
            return child
    return None


def _append_container_subsection(container: _SEMutableNode, text: str) -> _SEMutableNode:
    subsection_count = sum(1 for child in container.children if child.kind == "subsection")
    node = _SEMutableNode(kind="subsection", label=str(subsection_count + 1), text=text)
    container.children.append(node)
    return node


def _append_container_item(container: _SEMutableNode, label: str, text: str) -> None:
    subsection = _container_last_subsection(container)
    if subsection is None:
        subsection = _append_container_subsection(container, "")
    subsection.children.append(_SEMutableNode(kind="item", label=label, text=text))


def _lookup_se_section(body: IRNode, label: str) -> tuple[tree_ops.Path | None, bool]:
    """Resolve one section label to a unique path.

    Returns ``(path, ambiguous)``. A missing label is ``(None, False)``.
    Duplicate labels are ``(None, True)`` — never the first DFS hit.
    """
    try:
        return tree_ops.find_unique(body, "section", label), False
    except tree_ops.AmbiguousLookupError:
        return None, True


def _reject_se_ambiguous_section(
    adjudications_out: list[CompileAdjudication] | None,
    op: LegalOperation,
    *,
    label: str,
    message: str,
) -> None:
    _append_se_replay_adjudication(
        adjudications_out,
        kind="se_replay_target_ambiguous",
        message=message,
        op=op,
        detail={"action": op.action, "target": label},
    )


def _se_admitted_match_indexes(
    match_count: int,
    selector: TextSelector,
) -> tuple[str, tuple[int, ...]]:
    """Return ``(status, 0-based indexes)`` for one text selector.

    ``occurrence_mode`` First/Last admits exactly one occurrence.
    ``occurrence=-1`` admits every match. ``occurrence=0`` (the unqualified
    default) admits the match only when it is unique — a different live count
    is not that selection. A positive ``occurrence`` is 1-based and admits
    that one hit, or the inclusive range through ``end_occurrence`` when set.
    """
    if selector.selection is not None or selector.end_match_text is not None:
        return "selection_mismatch", ()
    if match_count <= 0:
        return "no_match", ()
    if selector.occurrence_mode == "First":
        return "ok", (0,)
    if selector.occurrence_mode == "Last":
        return "ok", (match_count - 1,)
    occurrence = selector.occurrence
    if occurrence == -1:
        return "ok", tuple(range(match_count))
    if occurrence == 0:
        if match_count != 1:
            return "selection_mismatch", ()
        return "ok", (0,)
    end = selector.end_occurrence or occurrence
    if end < occurrence or occurrence > match_count or end > match_count:
        return "selection_mismatch", ()
    return "ok", tuple(range(occurrence - 1, end))


def _replace_se_text_in_node(
    node: IRNode,
    old_text: str,
    new_text: str,
    *,
    selector: TextSelector,
) -> tuple[IRNode, str]:
    """Rewrite only the selector's admitted occurrences inside ``node``.

    The walk stops at this node. Sibling and ancestor text is not visible.
    Status is ``replaced``, ``no_match``, or ``selection_mismatch``.
    """
    pattern = re.compile(rf"(?<!\w){re.escape(old_text)}(?!\w)")
    hits: list[tuple[tuple[int, ...], int, int]] = []

    def _collect(current: IRNode, prefix: tuple[int, ...]) -> None:
        if current.text:
            for match in pattern.finditer(current.text):
                hits.append((prefix, match.start(), match.end()))
        for index, child in enumerate(current.children):
            _collect(child, prefix + (index,))

    _collect(node, ())
    status, indexes = _se_admitted_match_indexes(len(hits), selector)
    if status != "ok":
        return node, status
    selected = [hits[index] for index in indexes]
    spans_at: dict[tuple[int, ...], list[tuple[int, int]]] = {}
    for prefix, start, end in selected:
        spans_at.setdefault(prefix, []).append((start, end))

    def _splice(text: str, spans: list[tuple[int, int]]) -> str:
        updated = text
        for start, end in sorted(spans, reverse=True):
            updated = updated[:start] + new_text + updated[end:]
        return updated

    def _rewrite(current: IRNode, prefix: tuple[int, ...]) -> IRNode:
        spans = spans_at.get(prefix)
        text = _splice(current.text, spans) if spans and current.text else current.text
        children = tuple(
            _rewrite(child, prefix + (index,)) for index, child in enumerate(current.children)
        )
        if text == current.text and children == current.children:
            return current
        return IRNode(
            kind=current.kind,
            label=current.label,
            text=text,
            attrs=dict(current.attrs),
            children=children,
        )

    return _rewrite(node, ()), "replaced"


def _looks_like_heading(block: str, next_block: str) -> bool:
    if block.endswith((".", ":", ";")):
        return False
    if _ITEM_RE.match(block):
        return False
    if _SFS_ID_RE.fullmatch(block):
        return False
    return bool(
        _SECTION_RE.match(next_block)
        or _CHAPTER_RE.match(next_block)
        or _APPENDIX_RE.match(next_block)
        or next_block.lower() == "overgångsbestämmelser"
    )


def _clean_official_section_tail(raw_line: str, tail: str) -> str:
    cleaned_tail = _normalize_space(tail)
    if not cleaned_tail:
        return ""
    if re.match(r"^\d+\s*[a-z]?\s*§\d+\s+\S", raw_line, re.IGNORECASE):
        stripped = re.sub(r"^\d+\s+", "", cleaned_tail, count=1)
        if stripped:
            cleaned_tail = stripped
    return cleaned_tail


def _is_bare_official_section_citation(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}:\d+\.?", text))


def _is_cross_reference_continuation(tail: str) -> bool:
    """Detect a wrapped-paragraph cross-reference of form `'<ordinal> stycket...'`.

    When a section's sentence wraps onto a new line whose tail (the text after
    the ``<N> §`` section-marker) begins with ``<ordinal> stycket`` (första / andra
    / tredje / ...), that ``<N> §`` is a cross-reference *inside* the previous
    paragraph, not a new section start. Folding the line back into the current
    section's text avoids emitting a duplicate provision under label ``N`` that
    would otherwise displace the legitimate one in the provision dict.
    """
    normalized_tail = _normalize_space(tail)
    return bool(
        _SE_CROSS_REFERENCE_STYCKET_RE.match(normalized_tail)
        or _SE_CROSS_REFERENCE_PLURAL_SECTION_RE.match(normalized_tail)
    )


# A wrapped mid-sentence cross-reference whose continuation begins with an
# ordinary lowercase word. An amended/inserted SFS provision body is a full
# Swedish sentence and therefore ALWAYS opens with a capital letter (or a digit
# list-enumerator). So when a line matches ``_SECTION_RE`` but the text after the
# ``<N> §`` marker begins with a lowercase letter, that ``<N> §`` is a
# cross-reference *inside* the previous section's sentence that wrapped onto a new
# line — not a new section start. Examples the SE #183 metric surfaced:
#   * 2009:538 §9a: ``...arbete som avses i`` \n ``4 a § ska även innehålla...``
#   * 2021:1035 §9: ``...finns i 2 kap.`` \n ``7 § brottsbalken.``
#   * 2026:249 §10a: ``...som avses i 3 kap.`` \n ``11 § första stycket lagen...``
# The prior parser split each of these at the wrapped ``<N> §``, truncating the
# host provision and spawning a ghost provision (and a ghost INSERT op) under the
# cross-referenced label. Folding the line back into the host reconstructs the
# full provision text (real clean-corpus precedent: 2014:313 §42, whose
# ``...enligt 3 kap.`` \n ``1 § lagen (2009:62)...`` wrap is the same shape).
_SE_CROSS_REFERENCE_LOWERCASE_ONLY_RE = compile_classifier_regex(r"^[a-zåäö]", classifier_id="sweden.grafter.module.2318", enable_prefilter=True)


def _is_lowercase_wrapped_cross_reference(tail: str) -> bool:
    """True when the ``<N> §`` marker's tail begins a lowercase mid-sentence wrap.

    A genuine amended/inserted provision body opens with a capital letter, so a
    ``<N> §`` line whose tail starts lowercase can only be a cross-reference that
    wrapped onto a new line inside the previous section's sentence. Only the
    lowercase-letter start is required — an empty tail (a bare section marker whose
    body follows on the next line) is NOT folded here (that is a legitimate
    section-start shape handled by the normal split path).
    """
    normalized_tail = _normalize_space(tail)
    # lawvm-regex: owning_parser feeds parse_se_official_act_text section-boundary split
    return bool(normalized_tail) and bool(
        _SE_CROSS_REFERENCE_LOWERCASE_ONLY_RE.match(normalized_tail)
    )


def parse_se_statute(payload: bytes | str | dict[str, Any], statute_id: str | None = None) -> IRStatute:
    """Parse Sweden current-text JSON into the shared IRStatute tree.

    The parser is intentionally deterministic and conservative:

    - consumes RK-style `fulltext.forfattningstext`
    - preserves chapter/section/subsection/item structure
    - preserves inline temporal markers in node attrs
    - groups `Övergångsbestämmelser` into a dedicated transition container
    """
    document = _coerce_document(payload)
    source_record = parse_se_source_record(document)
    source_diagnostics = list(source_record.source_diagnostics)
    fulltext = document.get("fulltext") or {}
    if isinstance(fulltext, dict):
        fulltext_text = str(fulltext.get("forfattningstext") or "")
    else:
        fulltext_text = str(fulltext or "")
    blocks = _text_blocks(fulltext_text)

    body_children: list[_SEMutableNode] = []
    supplements: list[_SEMutableNode] = []
    current_chapter: _SEMutableNode | None = None
    current_section: _SEMutableNode | None = None
    current_transition: _SEMutableNode | None = None
    current_schedule: _SEMutableNode | None = None
    pending_section_attrs: dict[str, str] = {}
    pending_section_markers: list[str] = []

    def active_container() -> list[_SEMutableNode]:
        if current_schedule is not None:
            return current_schedule.children
        if current_transition is not None:
            return current_transition.children
        if current_chapter is not None:
            return current_chapter.children
        return body_children

    def parent_container() -> list[_SEMutableNode]:
        if current_schedule is not None:
            return current_schedule.children
        if current_chapter is not None:
            return current_chapter.children
        return body_children

    def clear_unclaimed_section_markers(block_index: int, next_block_text: str) -> None:
        if not pending_section_markers:
            return
        _record_se_current_text_diagnostic(
            source_diagnostics,
            rule_id="se_current_text_orphan_temporal_marker_skipped",
            reason=(
                "Sweden current-text parser skipped a marker-only temporal block because "
                "the following block was not a section that could own it."
            ),
            sfs_id=source_record.sfs_id,
            block_index=block_index,
            marker_text=" | ".join(pending_section_markers),
            next_block_text=next_block_text,
        )
        pending_section_attrs.clear()
        pending_section_markers.clear()

    for index, block in enumerate(blocks):
        cleaned_block, block_attrs, block_markers = _extract_markers(block)
        if not cleaned_block and block_markers:
            pending_section_attrs.update(block_attrs)
            pending_section_markers.extend(block_markers)
            continue

        next_block = blocks[index + 1] if index + 1 < len(blocks) else ""
        cleaned_next_block, _, _ = _extract_markers(next_block)

        appendix_match = _APPENDIX_RE.match(cleaned_block)
        if appendix_match:
            clear_unclaimed_section_markers(index, cleaned_block)
            current_section = None
            current_transition = None
            current_chapter = None
            current_schedule = _SEMutableNode(
                kind="appendix",
                label=appendix_match.group("label") or None,
                attrs=dict(block_attrs),
            )
            title = _normalize_space(appendix_match.group("title") or "")
            if title:
                current_schedule.children.append(_SEMutableNode(kind="heading", text=title, attrs=dict(block_attrs)))
            supplements.append(current_schedule)
            continue

        if cleaned_block.lower() == "övergångsbestämmelser":
            clear_unclaimed_section_markers(index, cleaned_block)
            current_section = None
            current_schedule = None
            current_transition = _SEMutableNode(
                kind="part",
                label="overgangsbestammelser",
                attrs={"role": "transition"},
            )
            current_transition.children.append(_SEMutableNode(kind="heading", text=block, attrs=dict(block_attrs)))
            parent_container().append(current_transition)
            continue

        chapter_match = _CHAPTER_RE.match(cleaned_block)
        if chapter_match and current_schedule is None and current_transition is None:
            clear_unclaimed_section_markers(index, cleaned_block)
            current_section = None
            current_chapter = _SEMutableNode(
                kind="chapter",
                label=_label_norm(chapter_match.group("label")),
                attrs=dict(block_attrs),
            )
            title = _normalize_space(chapter_match.group("title") or "")
            if title:
                current_chapter.children.append(_SEMutableNode(kind="heading", text=title, attrs=dict(block_attrs)))
            body_children.append(current_chapter)
            continue

        section_match = _SECTION_RE.match(cleaned_block)
        if section_match:
            attrs: dict[str, object] = dict(pending_section_attrs)
            attrs.update(block_attrs)
            markers = [*pending_section_markers, *block_markers]
            if markers:
                attrs["TemporalMarkers"] = " | ".join(markers)
            current_section = _SEMutableNode(
                kind="section",
                label=_label_norm(section_match.group("label")),
                attrs=attrs,
            )
            active_container().append(current_section)
            pending_section_attrs.clear()
            pending_section_markers.clear()
            section_text = _normalize_space(section_match.group("tail") or "")
            if section_text:
                _append_subsection(current_section, section_text)
            continue

        clear_unclaimed_section_markers(index, cleaned_block)

        item_match = _ITEM_RE.match(cleaned_block)
        if item_match:
            if current_section is not None:
                _append_item(current_section, _label_norm(item_match.group("label")), item_match.group("text"))
                continue
            if current_transition is not None:
                _append_container_item(
                    current_transition,
                    _label_norm(item_match.group("label")),
                    item_match.group("text"),
                )
                continue
            if current_schedule is not None:
                _append_container_item(
                    current_schedule,
                    _label_norm(item_match.group("label")),
                    item_match.group("text"),
                )
                continue
            _record_se_current_text_diagnostic(
                source_diagnostics,
                rule_id="se_current_text_orphan_item_skipped",
                reason="Sweden current-text parser skipped a numbered item because no section, transition, or appendix parent was active.",
                sfs_id=source_record.sfs_id,
                block_index=index,
                item_label=_label_norm(item_match.group("label")),
                item_text=item_match.group("text"),
            )
            continue

        if current_section is not None and not _looks_like_heading(cleaned_block, cleaned_next_block):
            _append_subsection(current_section, cleaned_block)
            continue

        if current_transition is not None:
            _append_container_subsection(current_transition, cleaned_block)
            continue

        if current_schedule is not None:
            _append_container_subsection(current_schedule, cleaned_block)
            continue

        current_section = None
        active_container().append(_SEMutableNode(kind="heading", text=cleaned_block, attrs=dict(block_attrs)))

    metadata: dict[str, Any] = {
        "jurisdiction": "se",
        "source_confidence": source_record.source_confidence.value,
        "source_text_kind": source_record.source_text_kind,
        "amended_through_sfs": source_record.amended_through_sfs,
        "effective_markers": list(source_record.effective_markers),
    }
    if source_diagnostics:
        metadata["source_diagnostics"] = source_diagnostics
    return IRStatute(
        statute_id=statute_id or source_record.sfs_id,
        title=source_record.title,
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(child.to_irnode() for child in body_children)),
        supplements=tuple(supplement.to_irnode() for supplement in supplements),
        metadata=metadata,
    )


_SE_CLOSED_REPLACEMENT_LABEL = r"[0-9]{1,5}(?: ?[a-z])?"
_SE_CLOSED_REPLACEMENT_TERM_RE = re.compile(
    rf"{_SE_CLOSED_REPLACEMENT_LABEL}(?: ?[-–—] ?{_SE_CLOSED_REPLACEMENT_LABEL})?", re.IGNORECASE,
)
_SE_REPLACEMENT_ISSUER_RE = compile_classifier_regex(
    r"(?:Enligt riksdagens beslut[0-9]{0,2} föreskrivs[0-9]{0,2}"
    r"|Regeringen föreskriver[0-9]{0,2}|Härigenom föreskrivs[0-9]{0,2}) att ",
    re.IGNORECASE,
    classifier_id="sweden.grafter.replacement_issuer",
    enable_prefilter=True,
)
_SE_REPLACEMENT_TERMINALS = (" ska ha följande lydelse.", " skall ha följande lydelse.")
_SE_WRAPPED_REPLACEMENT_LIMIT = 400  # The ordinary lydelse clause extractor has the same scan width.
_SE_NAMED_STATUTE_RE = compile_classifier_regex(
    r"\b[a-zåäö]{0,50}(?:lag(?:en)?|förordning(?:en)?|kungörelse(?:n)?|balk(?:en)?"
    r"|stadga(?:n)?|föreskrift(?:en|er|erna)?)\b",
    re.IGNORECASE,
    classifier_id="sweden.grafter.named_statute",
    enable_prefilter=False,
)


def _se_closed_replacement_operands(clause: str) -> tuple[str, str] | None:
    if len(clause) > _SE_WRAPPED_REPLACEMENT_LIMIT:
        return None
    folded = clause.casefold()
    issuer = _SE_REPLACEMENT_ISSUER_RE.match(folded)
    terminal = next((ending for ending in _SE_REPLACEMENT_TERMINALS if folded.endswith(ending)), "")
    if issuer is None or not terminal:
        return None
    label_text, separator, stated_title = folded[issuer.end():-len(terminal)].partition("§")
    stated_title = stated_title.removeprefix("§").removeprefix(" ")
    name, _, serial = stated_title.partition(" ")
    if not separator or not _SE_NAMED_STATUTE_RE.fullmatch(name) or not _TITLE_BASE_SFS_RE.match(serial):
        return None
    leading, conjunction, last_term = label_text.strip().partition(" och ")
    terms = leading.removesuffix(",").split(", ") if conjunction else leading.split(", ")
    if conjunction:
        terms.append(last_term)
    if not all(_SE_CLOSED_REPLACEMENT_TERM_RE.fullmatch(term) for term in terms):
        return None
    return label_text, stated_title


def _se_has_plain_commencement(clause: str, act_type: str) -> bool:
    onset = _normalize_space(clause).casefold().removesuffix(".")
    subject, separator, day = onset.partition(" träder i kraft ")
    return bool(
        separator and subject == f"denna {act_type}"
        and _SV_DATE_TEXT_RE.fullmatch(day.removeprefix("den "))
        and _se_optional_iso_date(_parse_swedish_date_text(day)) is not None
    )


def _se_wrapped_replacement_opening(lines: list[str]) -> tuple[int, int] | None:
    """Find the premature section break and the printed end of its formula."""
    if not lines or not _SE_REPLACEMENT_ISSUER_RE.match(lines[0]):
        return None
    first_marker: int | None = None
    suffix = ""
    terminal_width = max(map(len, _SE_REPLACEMENT_TERMINALS))
    for index, line in enumerate(lines[:16]):
        if not line:
            break
        if _SECTION_RE.match(line) and first_marker is None:
            first_marker = index
        suffix = (suffix + " " + line[-terminal_width:]).casefold()[-terminal_width:]
        if suffix.endswith(_SE_REPLACEMENT_TERMINALS):
            return None if first_marker is None else (first_marker, index + 1)
    return None


def _se_proves_closed_section_wording(
    clause: str,
    label_text: str,
    stated_title: str,
    body_lines: list[str],
    *,
    act_type: str,
    base_title: str,
    amended_act_sfs_id: str,
) -> bool | None:
    """Return whether the closed formula's body needs PDF layout evidence."""
    if (
        not amended_act_sfs_id
        or _SE_SFS_ID_RE.findall(base_title) != [amended_act_sfs_id]
        or not stated_title.startswith(base_title)
    ):
        return None
    marker = stated_title.removeprefix(base_title)
    if marker and (len(marker) > 2 or not marker.isascii() or not marker.isdecimal()):
        return None
    name, citation, description = base_title.partition(f" ({amended_act_sfs_id})")
    if (
        not citation or not _SE_NAMED_STATUTE_RE.fullmatch(name)
        or (description and not description.startswith((" om ", " med anledning av ")))
        or _SE_NAMED_STATUTE_RE.search(description)
    ):
        return None
    if _unsupported_plain_section_spans(label_text):
        return None
    labels = _extract_labels_from_label_list(label_text)
    if not labels or _extract_replace_section_labels_from_clause(clause) != labels:
        return None
    first_body_line = next((line for line in body_lines if line), "")
    first_section = _SECTION_RE.match(first_body_line)
    if first_section is None or _label_norm(first_section["label"]) != labels[0]:
        return None
    # Prove the same commencement boundary the ordinary body reader uses.
    first_temporal_line = next(
        (i for i, line in enumerate(body_lines)
         if line.casefold().startswith("denna ") or _SE_TRANSITIONAL_LIST_ITEM_RE.match(line)),
        len(body_lines),
    )
    if not _se_has_plain_commencement(" ".join(body_lines[first_temporal_line:]), act_type):
        return None
    printed_labels: list[str] = []
    needs_layout = False
    for index, body_line in enumerate(body_lines[:first_temporal_line]):
        if not body_line:
            continue
        if _APPENDIX_RE.match(body_line):
            return None
        if chapter := _CHAPTER_RE.match(body_line):
            previous = body_lines[index - 1].casefold() if index else ""
            citation = _SECTION_RE.match(chapter["title"])
            if not (
                previous.endswith((" enligt", " i"))
                and citation is not None
                and (
                    _is_cross_reference_continuation(citation["tail"])
                    or _is_lowercase_wrapped_cross_reference(citation["tail"])
                )
            ):
                return None
        if section := _SECTION_RE.match(body_line):
            tail = _clean_official_section_tail(body_line, section["tail"])
            if (
                not _is_bare_official_section_citation(tail)
                and not _is_cross_reference_continuation(tail)
                and not _is_lowercase_wrapped_cross_reference(tail)
            ):
                printed_labels.append(_label_norm(section["label"]))
                needs_layout |= not tail.endswith((".", "?", "!"))
                continue
        needs_layout = True
    return needs_layout if tuple(printed_labels) == labels else None


_SE_SINGLE_CHAPTER_HEADING_INSERT_RE = compile_classifier_regex(
    r"(?:Regeringen föreskriver[0-9]{0,2}|Enligt riksdagens beslut[0-9]{0,2} föreskrivs[0-9]{0,2})"
    r" att det i (?P<work>[a-zåäö][a-zåäö -]{0,119} \([0-9]{4}:[0-9]{1,5}\))"
    r" (?:ska|skall) införas en ny paragraf, (?P<chapter>[0-9]{1,3} ?[a-z]?) kap\."
    r" (?P<section>[0-9]{1,3} ?[a-z]?) §,? (?:och|samt) närmast före "
    r"(?P<heading_chapter>[0-9]{1,3} ?[a-z]?) kap\. (?P<heading_section>[0-9]{1,3} ?[a-z]?)"
    r" § en ny rubrik av följande lydelse\.",
    re.IGNORECASE,
    classifier_id="sweden.grafter.single_chapter_heading_insert",
    enable_prefilter=False,
)


def _se_has_chapter_heading_context(clause: str) -> bool:
    normalized = clause.casefold()
    return "rubrik" in normalized and any(word in normalized for word in ("kap.", "kapitel", "kapitl"))


_SE_INDEPENDENT_UNSCOPED_INSERT_RE = compile_classifier_regex(
    r"det i förordningen (?:ska|skall) införas (?P<count>två|tre|fyra|fem) nya paragrafer, "
    r"(?P<labels>[0-9a-zåäö, –-]{1,80}) §§,? av följande lydelse",
    classifier_id="sweden.grafter.independent_unscoped_insert",
    enable_prefilter=False,
)


def _se_independent_unscoped_insert_labels(act: SEOfficialActText, original_heading: str) -> tuple[str, ...]:
    """Recognize a flat insertion bounded by equally ranked enacting clauses."""
    # A separately announced instrument title may follow the enacting
    # sentence. Only the coordinated operative clauses name insertions.
    formula = _normalize_space(act.enacting_clause.partition("\n\n")[0]).casefold().removesuffix(".")
    opening, sep, coordinated = formula.partition(" dels att ")
    if not sep or not opening.startswith("regeringen föreskriver i fråga om förordningen ("):
        return ()
    base_title = act.title.casefold().partition(" om ändring i ")[2].removesuffix(";")
    declared_work = opening.removeprefix("regeringen föreskriver i fråga om ")
    if not base_title.startswith(f"förordningen ({act.amended_act_sfs_id}) "):
        return ()
    if declared_work != base_title:
        title_citation = declared_work.removeprefix(base_title)
        if (
            " enligt " not in base_title
            or _TITLE_BASE_SFS_RE.fullmatch(title_citation.strip()) is None
            or f" om ändring i {declared_work};" not in original_heading
        ):
            return ()
    clauses = coordinated.split(", dels att ")
    if not any(replacement in clauses for replacement in (
        "förordningens rubrik skall ha följande lydelse", "förordningens rubrik ska ha följande lydelse",
    )):
        return ()
    # A chapter in the work's title is a reference in that title. A chapter
    # outside it could qualify an amendment operand, so do not admit these
    # as independent body-root insertions.
    if any("kap." in clause or "kapit" in clause or "närmast " in clause for clause in clauses):
        return ()
    matches = [match for clause in clauses if (match := _SE_INDEPENDENT_UNSCOPED_INSERT_RE.fullmatch(clause))]
    if len(matches) != 1:
        return ()
    (match,) = matches
    operands = match["labels"].replace(" och ", ", ").split(", ")
    if not all(_SE_CLOSED_REPLACEMENT_TERM_RE.fullmatch(term) for term in operands):
        return ()
    labels = _extract_labels_from_label_list(match["labels"])
    return labels if len(labels) == {"två": 2, "tre": 3, "fyra": 4, "fem": 5}[match["count"]] else ()


_SE_INDEPENDENT_CHAPTER_INSERT_RE = compile_classifier_regex(
    r"det i lagen (?:ska|skall) införas (?P<count>tre|fyra|fem) nya paragrafer, "
    r"(?P<chapter>[0-9]{1,3}) kap\. (?P<first>[0-9]{1,3})[–-](?P<last>[0-9]{1,3}) §§,? "
    r"samt närmast före (?P<anchor_chapter>[0-9]{1,3}) kap\. (?P<anchor>[0-9]{1,3}) § en ny rubrik av följande lydelse",
    classifier_id="sweden.grafter.independent_chapter_insert",
    enable_prefilter=False,
)


def _se_independent_chapter_insertions(clause: str) -> tuple[LegalAddress, ...]:
    """Read the expressly named members and first-section heading anchor."""
    opening, sep, instruction = _normalize_space(clause).casefold().removesuffix(".").rpartition(" dels att ")
    if not sep or not (opening.startswith("enligt riksdagens beslut") and " i fråga om " in opening):
        return ()
    match = _SE_INDEPENDENT_CHAPTER_INSERT_RE.fullmatch(instruction)
    if match is None or match["chapter"] != match["anchor_chapter"] or match["first"] != match["anchor"]:
        return ()
    first, last = int(match["first"]), int(match["last"])
    if last - first + 1 != {"tre": 3, "fyra": 4, "fem": 5}[match["count"]]:
        return ()
    return tuple(
        LegalAddress(path=(("chapter", match["chapter"]), ("section", str(label))))
        for label in range(first, last + 1)
    )


def _se_declared_work_matches_published_title(act: SEOfficialActText) -> bool:
    opening = _normalize_space(act.enacting_clause).casefold()
    declared = opening.partition(" i fråga om ")[2].partition(" dels att ")[0]
    published = _se_published_amendment_work(act)
    note = declared.removeprefix(published)
    return (
        bool(published) and _SE_SFS_ID_RE.findall(published) == [act.amended_act_sfs_id]
        and (not note or (len(note) <= 2 and note.isascii() and note.isdecimal()))
    )


def _se_printed_chapter_heading_target(
    clause: str,
    title: str,
    body_lines: list[str],
    provisions: list[SEOfficialProvisionText],
    headings: list[SEOfficialHeadingText],
) -> LegalAddress | None:
    """Bind a complete single section-and-heading formula to its printed opening."""
    if len(provisions) != 1 or len(headings) != 1 or not _se_has_chapter_heading_context(clause):
        return None
    match = _SE_SINGLE_CHAPTER_HEADING_INSERT_RE.fullmatch(_normalize_space(clause))
    if match is None or title.casefold().partition(" om ändring i ")[2].removesuffix(";") != match["work"].casefold():
        return None
    chapter, section = _label_norm(match["chapter"]), _label_norm(match["section"])
    if _label_norm(match["heading_chapter"]) != chapter or _label_norm(match["heading_section"]) != section:
        return None
    opening = [line for line in body_lines if line][:3]
    if len(opening) != 3:
        return None
    printed_chapter = _CHAPTER_RE.fullmatch(opening[0])
    printed_section = _SECTION_RE.match(opening[2])
    if (
        printed_chapter is None or printed_chapter["title"] or _label_norm(printed_chapter["label"]) != chapter
        or printed_section is None or _label_norm(printed_section["label"]) != section
        or headings[0] != SEOfficialHeadingText(before_label=section, text=opening[1])
        or provisions[0].label != section or not provisions[0].text
    ):
        return None
    return LegalAddress(path=(("chapter", chapter), ("section", section)))


def parse_se_official_act_text(
    text: str, sfs_id: str, *, recover_wrapped: bool = False,
) -> SEOfficialActText:
    """Parse official text. The archive reader checks wrapped source proposals."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in normalized.split("\n")]

    while lines and not lines[0]:
        lines.pop(0)
    if lines and lines[0].lower() == "svensk författningssamling":
        lines.pop(0)

    title_lines: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line:
            i += 1
            continue
        lower = line.lower()
        if lower == "publicerad" or lower.startswith("utfärdad den ") or lower == "utkom från trycket":
            break
        title_lines.append(line)
        i += 1

    title = _normalize_space(" ".join(title_lines))
    act_type = _normalize_space(title_lines[0]).lower() if title_lines else ""
    amended_act_match = _TITLE_BASE_SFS_RE.search(title) if _AMENDING_TITLE_RE.search(title) else None
    amended_act_sfs_id = amended_act_match.group(1) if amended_act_match else ""
    is_amending_act = bool(amended_act_sfs_id) or bool(_AMENDING_TITLE_RE.search(title))

    published_date = ""
    issued_date = ""
    if i < len(lines) and lines[i].lower() == "publicerad":
        if i + 1 < len(lines):
            published_date = _parse_swedish_date_text(lines[i + 1])
        i += 2
    elif (
        i < len(lines)
        and lines[i].lower() == "utkom från trycket"
        and i + 1 < len(lines)
    ):
        # Older SFS PDFs publish the date on the line following the
        # "Utkom från trycket" header (e.g. "den 13 december 1999"). Newer
        # layouts use a standalone "Publicerad" line instead. Recognizing the
        # older shape keeps the publication date out of the title and lets the
        # typed act surface carry it where downstream date inference can see it.
        published_date = _parse_swedish_date_text(lines[i + 1]) or _parse_swedish_date_text(
            f"{lines[i]} {lines[i + 1]}"
        )
        i += 2
    while i < len(lines) and not lines[i]:
        i += 1
    if i < len(lines) and lines[i].lower().startswith("utfärdad den "):
        issued_date = _parse_swedish_date_text(lines[i])
        i += 1

    body_lines = lines[i:]
    signoff_index = next(
        (idx for idx, line in enumerate(body_lines) if line.lower() == "på regeringens vägnar"),
        len(body_lines),
    )
    main_lines = body_lines[:signoff_index]
    trailing_lines = body_lines[signoff_index + 1 :] if signoff_index < len(body_lines) else []

    main_lines, footnotes = _extract_footnotes(main_lines)

    enacting_clause_lines: list[str] = []
    truncated_enacting_clause = ""
    printed_wrapped_replacement_clause = ""
    wrapped_body_needs_layout = False
    if recover_wrapped and (boundary := _se_wrapped_replacement_opening(main_lines)):
        old_end, clause_end = boundary
        formula = _normalize_space(" ".join(main_lines[:clause_end]))
        category, separator, base_title = title.casefold().removesuffix(";").partition(" om ändring i ")
        if operands := _se_closed_replacement_operands(formula):
            label_text, stated_title = operands
            printed_wrapped_replacement_clause = formula
            if separator and category in {"lag", "förordning", "kungörelse"} and not any(
                _APPENDIX_RE.match(line) for line in trailing_lines
            ):
                needs_layout = _se_proves_closed_section_wording(
                    formula, label_text, stated_title, main_lines[clause_end:], act_type=category,
                    base_title=base_title, amended_act_sfs_id=amended_act_sfs_id,
                )
                if needs_layout is not None:
                    wrapped_body_needs_layout = needs_layout
                    truncated_enacting_clause = _join_preserving_paragraphs(main_lines[:old_end])
                    enacting_clause_lines = main_lines[:clause_end]
                    main_lines = main_lines[clause_end:]
    provision_lines: list[str] = []
    effective_lines: list[str] = []
    seen_section = False
    for line in main_lines:
        if not line:
            if not seen_section:
                if enacting_clause_lines and enacting_clause_lines[-1]:
                    enacting_clause_lines.append("")
            elif provision_lines and provision_lines[-1]:
                provision_lines.append("")
            continue
        if _SECTION_RE.match(line):
            seen_section = True
        if seen_section:
            # lawvm-regex: owning_parser transitional-clause split in parse_se_official_act_text
            if line.lower().startswith("denna ") or _SE_TRANSITIONAL_LIST_ITEM_RE.match(line):
                effective_lines.append(line)
            elif effective_lines:
                effective_lines.append(line)
            else:
                provision_lines.append(line)
        else:
            enacting_clause_lines.append(line)

    # Some acts insert a heading immediately before the first inserted section.
    # In the PDF text surface, that heading can appear after the enacting clause
    # and before the first section start, so peel it back out of the clause block.
    enacting_clause_probe = " ".join(line.strip().lower() for line in enacting_clause_lines if line.strip())
    if "ny rubrik" in enacting_clause_probe and enacting_clause_lines and provision_lines:
        split_index = -1
        for idx in range(len(enacting_clause_lines) - 1, -1, -1):
            if not enacting_clause_lines[idx]:
                split_index = idx
                break
        if split_index >= 0:
            trailing_heading_lines = [line for line in enacting_clause_lines[split_index + 1 :] if line]
            if trailing_heading_lines:
                enacting_clause_lines = enacting_clause_lines[:split_index]
                provision_lines = trailing_heading_lines + provision_lines

    provisions: list[SEOfficialProvisionText] = []
    inserted_headings: list[SEOfficialHeadingText] = []
    current_label: str | None = None
    current_lines: list[str] = []

    def _flush_current() -> None:
        if current_label is not None:
            provisions.append(
                SEOfficialProvisionText(
                    label=current_label,
                    text=_join_preserving_paragraphs(current_lines),
                )
            )

    def _next_meaningful_line(start_index: int) -> str:
        for candidate in provision_lines[start_index + 1 :]:
            if not candidate:
                continue
            candidate_match = _SECTION_RE.match(candidate)
            if candidate_match:
                candidate_tail = _clean_official_section_tail(candidate, candidate_match.group("tail") or "")
                if _is_bare_official_section_citation(candidate_tail):
                    continue
            return candidate
        return ""

    for index, line in enumerate(provision_lines):
        if _is_se_body_footnote_line(line):
            # A page-bottom bill-provenance / editorial footnote the PDF text
            # extractor interleaved into a provision body. Drop it so it does not
            # fold into the current section's text (real witness: 2009:538 §4b).
            continue
        next_line = _next_meaningful_line(index)
        match = _SECTION_RE.match(line)
        if match:
            next_label = _label_norm(match.group("label"))
            tail = _clean_official_section_tail(line, match.group("tail") or "")
            if _is_bare_official_section_citation(tail):
                continue
            if _is_cross_reference_continuation(tail):
                # The "<N> § <ordinal> stycket" idiom is a wrapped cross-reference
                # inside the previous section's text, not a new section start:
                # fold the line back into the current section's text instead of
                # emitting a duplicate provision under ``next_label`` (which would
                # otherwise displace the legitimate oracle text for that label).
                if current_label is not None:
                    current_lines.append(line)
                continue
            if current_label is not None and _is_lowercase_wrapped_cross_reference(tail):
                # A "<N> §" whose tail starts lowercase is a cross-reference that
                # wrapped onto a new line inside the current section's sentence
                # (a genuine provision body opens with a capital). Fold it back
                # into the host provision instead of splitting — otherwise the host
                # is truncated at the wrap and a ghost provision (and INSERT op) is
                # spawned under the cross-referenced label (SE #183 witnesses
                # 2009:538 §9a, 2021:1035 §9, 2026:249 §10a).
                current_lines.append(line)
                continue
            if current_label is not None and next_label == current_label:
                current_lines.append(line)
                continue
            _flush_current()
            current_label = next_label
            current_lines = [tail] if tail else []
            continue
        _heading_next_match = _SECTION_RE.match(next_line)
        if (
            line
            and _looks_like_heading(line, next_line)
            and _heading_next_match
            # The "heading" candidate must precede a GENUINE section start. When the
            # following "<N> §" line is really a lowercase-tail cross-reference that
            # wrapped mid-sentence (see ``_is_lowercase_wrapped_cross_reference``),
            # ``line`` is the wrapping sentence's prior fragment, not a heading —
            # do not peel it out as an inserted heading (real witness: 2026:249
            # §10a, whose "...som avses i det i" line preceded the wrapped
            # "9 a § angivna..." cross-reference and was mis-read as a §9a heading).
            and not _is_lowercase_wrapped_cross_reference(
                _clean_official_section_tail(next_line, _heading_next_match.group("tail") or "")
            )
        ):
            if current_label is not None:
                _flush_current()
                current_label = None
                current_lines = []
            next_label = _label_norm(_heading_next_match.group("label"))
            inserted_headings.append(SEOfficialHeadingText(before_label=next_label, text=line))
            continue
        if current_label is not None:
            current_lines.append(line)
    _flush_current()

    if not effective_lines:
        recovered_effective = next(
            (line for line in footnotes if line.lower().startswith("denna ")),
            "",
        )
        if recovered_effective:
            effective_lines.append(recovered_effective)

    appendix_start = next(
        (idx for idx, line in enumerate(trailing_lines) if _APPENDIX_RE.match(line)),
        len(trailing_lines),
    )
    signatories = tuple(line for line in trailing_lines[:appendix_start] if line and not _FOOTNOTE_LINE_RE.match(line))
    appendices = _parse_se_official_appendices(trailing_lines[appendix_start:])
    if not appendices:
        appendices = _parse_embedded_se_official_appendices(main_lines)
    main_text = _join_preserving_paragraphs(main_lines)
    if (
        not provisions
        and not inserted_headings
        and not appendices
        and not any(_SECTION_RE.match(line) for line in main_lines)
    ):
        marker_matches = list(
            re.finditer(
                r"\b(?:ska|skall)\s+ha\s+följande\s+lydelse\.\s*|\bav\s+följande\s+lydelse\.\s*",
                main_text,
                re.IGNORECASE,
            )
        )
        marker_match = marker_matches[-1] if marker_matches else None
        if marker_match is not None:
            payload_text = main_text[marker_match.end() :]
            payload_stop = len(payload_text)
            for sentinel in (" Denna ", " På regeringens vägnar "):
                sentinel_index = payload_text.find(sentinel)
                if sentinel_index >= 0:
                    payload_stop = min(payload_stop, sentinel_index)
            payload_text = payload_text[:payload_stop].strip()
            point_provisions = _extract_point_provisions_from_payload_text(payload_text) if payload_text else ()
            if point_provisions:
                provisions = list(point_provisions)
            else:
                # Some older full-text replacement clauses do not expose a structured
                # section payload, but the target label is still recoverable from the
                # amendment clause itself. Prefer the dedicated replacement-label
                # extractor so we do not mistake citation noise for the target.
                replace_labels = _extract_replace_section_labels_from_clause(
                    _join_preserving_paragraphs(enacting_clause_lines)
                )
                if len(replace_labels) == 1:
                    provisions = [
                        SEOfficialProvisionText(
                            label=replace_labels[0],
                            text=payload_text,
                        )
                    ]
                else:
                    label = _extract_section_labels_from_clause(_join_preserving_paragraphs(enacting_clause_lines))
                    if len(label) == 1:
                        provisions = [
                            SEOfficialProvisionText(
                                label=label[0],
                                text=payload_text,
                            )
                        ]
    enacting_clause = _join_preserving_paragraphs(enacting_clause_lines)
    return SEOfficialActText(
        sfs_id=sfs_id,
        title=title,
        act_type=act_type,
        amended_act_sfs_id=amended_act_sfs_id,
        is_amending_act=is_amending_act,
        published_date=published_date,
        issued_date=issued_date,
        enacting_clause=enacting_clause,
        effective_clause=_join_preserving_paragraphs(effective_lines),
        affected_section_labels=_extract_section_labels_from_clause(enacting_clause),
        provisions=tuple(provisions),
        inserted_headings=tuple(inserted_headings),
        appendices=appendices,
        signatories=signatories,
        footnotes=footnotes,
        truncated_enacting_clause=truncated_enacting_clause,
        printed_wrapped_replacement_clause=printed_wrapped_replacement_clause,
        wrapped_body_needs_layout=wrapped_body_needs_layout,
        printed_chapter_heading_target=(
            _se_printed_chapter_heading_target(enacting_clause, title, provision_lines, provisions, inserted_headings)
            if not appendices else None
        ),
    )


def _coerce_official_act(
    payload: bytes | str | dict[str, Any],
    diagnostics_out: list[dict[str, Any]] | None = None,
) -> SEOfficialActText:
    document = _coerce_document(payload)
    sfs_id = str(document.get("sfs_id") or "")
    provisions: list[SEOfficialProvisionText] = []
    seen_labels: set[str] = set()
    # Labels absorbed as cross-reference continuation ghosts during the
    # provisions loop and dropped silently (their text folds into the prior
    # legitimate provision's text). The companion inserted_heading rows whose
    # ``before_label`` matches one of these labels MUST also be dropped — the
    # heading was a parser artifact of the same wrap (the line just before the
    # false ``<N> §§`` section-marker match) and its ``before_label`` no longer
    # names an extant section in the coerced act.
    folded_ghost_labels: set[str] = set()
    for index, provision in enumerate(document.get("provisions", [])):
        if not isinstance(provision, dict):
            _record_se_official_act_payload_row_diagnostic(
                diagnostics_out,
                rule_id="se_official_act_payload_row_invalid_shape",
                reason="Sweden official act provision payload row was skipped because it was not an object.",
                sfs_id=sfs_id,
                row_family="provisions",
                row_index=index,
            )
            continue
        label = _label_norm(str(provision.get("label") or ""))
        if not label:
            _record_se_official_act_payload_row_diagnostic(
                diagnostics_out,
                rule_id="se_official_act_payload_row_unlabeled",
                reason="Sweden official act provision payload row was skipped because it had no label.",
                sfs_id=sfs_id,
                row_family="provisions",
                row_index=index,
            )
            continue
        text = str(provision.get("text") or "")
        if _is_cross_reference_continuation(text) and provisions:
            # Cached legacy payloads (built before the parser learned to fold
            # wrapped cross-reference continuations back into their host
            # section) can carry a separate "ghost" provision whose text is the
            # tail of a wrapped cross-reference continuation — the row the live
            # parser no longer emits. Two shapes to recognize here:
            # (1) ``<ordinal> stycket`` continuation under a duplicate label
            #     (e.g. 2001:606 §64: ``64 § första stycket och 67 §.`` was
            #     cached as a separate provision under label ``64``).
            # (2) ``§ <text>`` continuation under a NEW label (e.g. 2001:416
            #     §11: ``31 §§ socialtjänstlagen (1980:620)`` wrapped to
            #     ``31 §`` + ``§ socialtjänstlagen...`` was cached as a
            #     separate provision under label ``31``).
            # A legitimate SFS replacement-provision body would never start with
            # the leftover section symbol ``§`` or an ``<ordinal> stycket``
            # idiom — both are wrap-leftover shapes. Recognize them and fold
            # the text into the prior provision's text (its original host)
            # rather than admit a ghost provision whose label is not in the
            # enacting clause's affected-section enumeration. This way the
            # downstream replay-vs-oracle lookup returns the legitimate replace
            # text instead of an artifact row.
            last = provisions[-1]
            provisions[-1] = SEOfficialProvisionText(
                label=last.label,
                text=_join_preserving_paragraphs([last.text, text]) if text else last.text,
            )
            # Record the absorbed label so the companion inserted_heading (whose
            # before_label matches this ghost-provision label) is dropped below
            # — without recording, only the ghost provision gets folded and the
            # heading keeps its before_label as if it were a legitimate unclaimed
            # inserted_heading the effect-plan would surface through adjudication.
            folded_ghost_labels.add(label)
            continue
        if label in seen_labels:
            # Genuinely ambiguous duplicate label that is NOT a cross-reference
            # continuation — fold stays visible as a typed diagnostic so the
            # adjudication lane can catch a real schema drift.
            _record_se_official_act_payload_row_diagnostic(
                diagnostics_out,
                rule_id="se_official_act_payload_row_duplicate_label",
                reason="Sweden official act provision payload row was skipped because its label duplicates an earlier provision in the same act.",
                sfs_id=sfs_id,
                row_family="provisions",
                row_index=index,
            )
            continue
        seen_labels.add(label)
        provisions.append(SEOfficialProvisionText(label=label, text=text))
    inserted_headings: list[SEOfficialHeadingText] = []
    for index, heading in enumerate(document.get("inserted_headings", [])):
        if not isinstance(heading, dict):
            _record_se_official_act_payload_row_diagnostic(
                diagnostics_out,
                rule_id="se_official_act_payload_row_invalid_shape",
                reason="Sweden official act inserted-heading payload row was skipped because it was not an object.",
                sfs_id=sfs_id,
                row_family="inserted_headings",
                row_index=index,
            )
            continue
        before_label = _label_norm(str(heading.get("before_label") or ""))
        if not before_label:
            _record_se_official_act_payload_row_diagnostic(
                diagnostics_out,
                rule_id="se_official_act_payload_row_unlabeled",
                reason="Sweden official act inserted-heading payload row was skipped because it had no before_label.",
                sfs_id=sfs_id,
                row_family="inserted_headings",
                row_index=index,
            )
            continue
        # Ghost-heading companion to a folded cross-reference continuation: the
        # OLD pre-fix parser emitted both a ghost heading (whose text was the
        # preceding paragraph's final line that the parser mistook as a heading)
        # AND a ghost provision (the wrapped cross-reference continuation). The
        # folded cross-reference continuation can leave the heading orphaned —
        # before_label matches a section label that no longer has a credible
        # provision entry. Drop the orphan silently: it was bundled with the
        # ghost provision the runtime-coercion just folded, never a legitimate
        # heading (real witness: 2001:416 — the §11-prose line that wrapped
        # onto a `31 §§ socialtjänstlagen` cross-reference was cached as an
        # inserted_heading with before_label='31').
        if before_label in folded_ghost_labels:
            continue
        inserted_headings.append(
            SEOfficialHeadingText(
                before_label=before_label,
                text=str(heading.get("text") or ""),
            )
        )
    appendices = tuple(
        SEOfficialAppendixText(
            label=_label_norm(str(appendix.get("label") or "")),
            title=_normalize_space(str(appendix.get("title") or "")),
            text=str(appendix.get("text") or ""),
        )
        for appendix in document.get("appendices", [])
        if isinstance(appendix, dict)
    )
    return SEOfficialActText(
        sfs_id=sfs_id,
        title=_normalize_space(str(document.get("title") or "")),
        act_type=_normalize_space(str(document.get("act_type") or "")).lower(),
        amended_act_sfs_id=str(document.get("amended_act_sfs_id") or ""),
        is_amending_act=bool(document.get("is_amending_act")),
        published_date=str(document.get("published_date") or ""),
        issued_date=str(document.get("issued_date") or ""),
        enacting_clause=str(document.get("enacting_clause") or ""),
        effective_clause=str(document.get("effective_clause") or ""),
        affected_section_labels=tuple(
            _label_norm(str(label)) for label in document.get("affected_section_labels", []) if str(label).strip()
        ),
        provisions=tuple(provisions),
        inserted_headings=tuple(inserted_headings),
        appendices=appendices,
        signatories=tuple(str(value) for value in document.get("signatories", []) if str(value).strip()),
        footnotes=tuple(str(value) for value in document.get("footnotes", []) if str(value).strip()),
    )


def _build_se_official_clause_surface(act: SEOfficialActText) -> SEOfficialClauseSurface:
    enacting_clause = act.enacting_clause
    amended_act_sfs_id = _infer_amended_act_sfs_id_from_clause(act)
    repealed_labels = _extract_repealed_section_labels_from_clause(enacting_clause)
    renumber_pairs = tuple(
        sorted(
            _extract_section_renumber_pairs_from_clause(enacting_clause),
            key=lambda pair: _se_label_sort_key(pair[0]),
            reverse=True,
        )
    )
    replace_labels, replace_ranges = _extract_replace_section_scope(enacting_clause)
    inserted_section_label_list: list[str] = []
    for label in _extract_inserted_section_labels_from_clause(enacting_clause):
        if label:
            inserted_section_label_list.append(label)
    for label in _extract_inserted_point_labels_from_clause(enacting_clause):
        if label:
            inserted_section_label_list.append(label)
    inserted_section_labels = tuple(sorted(dict.fromkeys(inserted_section_label_list), key=_se_label_sort_key))
    appendix_clauses = _extract_appendix_clauses(act)
    # A section is replaced only where a ``följande lydelse`` clause names it.
    # A label the clause mentions without any action phrase is not a replace.
    return SEOfficialClauseSurface(
        sfs_id=act.sfs_id,
        title=act.title,
        amended_act_sfs_id=amended_act_sfs_id,
        is_amending_act=act.is_amending_act,
        enacting_clause=enacting_clause,
        effective_clause=act.effective_clause,
        affected_section_labels=act.affected_section_labels,
        repealed_section_labels=repealed_labels,
        renumber_pairs=renumber_pairs,
        replace_section_labels=replace_labels,
        replace_section_ranges=replace_ranges,
        inserted_section_labels=inserted_section_labels,
        inserted_appendix_labels=appendix_clauses.inserted,
        replaced_appendix_labels=appendix_clauses.replaced,
        effective_date=_parse_swedish_date_text(act.effective_clause) if act.effective_clause else "",
    )


def _build_se_official_payload_surface(act: SEOfficialActText) -> SEOfficialPayloadSurface:
    """Typed payload surface for official-act body material.

    Clause extraction and payload shaping are intentionally separate seams so
    the lowering path can stay explicit as Sweden grows.
    """

    return SEOfficialPayloadSurface(
        provisions=act.provisions,
        inserted_headings=act.inserted_headings,
        appendices=act.appendices,
    )


def _se_prior_wording_note_ids(text: str) -> dict[str, str]:
    """Read unambiguous numbered prior-wording references from SFS PDF text."""
    notes: dict[str, list[str]] = {}
    sections: dict[str, list[str]] = {}
    previous_line = ""
    for raw_line in text.splitlines():
        line = _normalize_space(raw_line)
        if not line:
            continue
        first_word, _separator, tail = line.partition(" ")
        on_line_marker = first_word.isdecimal()
        if note := _SE_PRIOR_WORDING_NOTE_RE.fullmatch(tail if on_line_marker else line):
            marker = first_word if on_line_marker else previous_line
            if marker.isdecimal():
                notes.setdefault(marker, []).append(note['sfs_id'])
        if section := _SECTION_RE.fullmatch(line):
            marker, separator, _ = section['tail'].partition(" ")
            if marker.isdecimal() and separator:
                sections.setdefault(marker, []).append(_label_norm(section['label']))
        previous_line = line
    return {
        labels[0]: notes[marker][0]
        for marker, labels in sections.items()
        if len(labels) == 1 and len(notes.get(marker, ())) == 1
        and sum(labels[0] in occurrences for occurrences in sections.values()) == 1
    }


def _se_has_single_dated_base(act: SEOfficialActText, base_sfs_id: str) -> bool:
    title_words = act.title.split()
    printed_ids = [following for word, following in pairwise(title_words) if word == "SFS"]
    title = act.title.removeprefix(f"SFS {act.sfs_id} ")
    act_type, _space, _rest = title.casefold().partition(" ")
    return bool(
        act.is_amending_act
        and printed_ids == [act.sfs_id]
        and act.amended_act_sfs_id == base_sfs_id
        and act_type in {"lag", "förordning", "kungörelse"}
        and _se_has_plain_commencement(act.effective_clause, act_type)
        # lawvm-regex: owning_parser verifies the same single base in title and operative clause.
        and {match[1] for match in _SFS_ID_RE.finditer(act.enacting_clause)} == {base_sfs_id}
    )


def _prove_se_interstitial_replacements(
    act: SEOfficialActText,
    surface: SEOfficialClauseSurface,
    load_official_text: Callable[[str], str | None] | None,
) -> tuple[_SEOfficialInterstitialReplacement, ...]:
    if load_official_text is None or not surface.replace_section_ranges or not surface.effective_date:
        return ()
    explicit = set(surface.replace_section_labels) | set(surface.inserted_section_labels)
    explicit.update(surface.repealed_section_labels)
    explicit.update(label for pair in surface.renumber_pairs for label in pair)
    counts = Counter(provision.label for provision in act.provisions)
    candidates = {
        provision.label: spans[0]
        for provision in act.provisions
        if provision.label not in explicit and counts[provision.label] == 1 and provision.text
        if len(spans := [span for span in surface.replace_section_ranges if span.contains_interstitial(provision.label)]) == 1
    }
    if not candidates or not (current_text := load_official_text(act.sfs_id)):
        return ()
    publication = parse_se_official_act_text(current_text, act.sfs_id)
    if (
        publication.enacting_clause != act.enacting_clause
        or publication.effective_clause != act.effective_clause
        or not _se_has_single_dated_base(publication, surface.amended_act_sfs_id)
    ):
        return ()
    note_ids = _se_prior_wording_note_ids(current_text)
    prior_acts: dict[str, SEOfficialActText | None] = {}
    proved: list[_SEOfficialInterstitialReplacement] = []
    payload_by_label = {provision.label: _normalize_space(provision.text) for provision in act.provisions}
    published_positions: dict[str, list[int]] = {}
    for index, provision in enumerate(publication.provisions):
        published_positions.setdefault(provision.label, []).append(index)
    for label, span in candidates.items():
        first, member, last = (published_positions.get(key, ()) for key in (str(span.first), label, str(span.last)))
        if (
            len(first) != 1 or len(member) != 1 or len(last) != 1
            or not first[0] < member[0] < last[0]
            or _normalize_space(publication.provisions[member[0]].text) != payload_by_label[label]
        ):
            continue
        prior_id = note_ids.get(label)
        if not prior_id or prior_id == act.sfs_id:
            continue
        if prior_id not in prior_acts:
            prior_text = load_official_text(prior_id)
            prior_acts[prior_id] = parse_se_official_act_text(prior_text, prior_id) if prior_text else None
        prior = prior_acts[prior_id]
        if prior is None or not _se_has_single_dated_base(prior, surface.amended_act_sfs_id):
            continue
        prior_surface = _build_se_official_clause_surface(prior)
        if (
            prior_surface.effective_date
            and prior_surface.effective_date < surface.effective_date
            and label in (*prior_surface.inserted_section_labels, *prior_surface.replace_section_labels)
            and sum(item.label == label and bool(item.text) for item in prior.provisions) == 1
            and label not in prior_surface.repealed_section_labels
            and all(label not in pair for pair in prior_surface.renumber_pairs)
            and "kap." not in prior.enacting_clause.casefold()
            and "punkt" not in prior.enacting_clause.casefold()
        ):
            proved.append(_SEOfficialInterstitialReplacement(label, span, prior_id))
    return tuple(proved)


def _build_se_official_elaboration(
    act: SEOfficialActText, load_official_text: Callable[[str], str | None] | None = None,
    printed_act: SEOfficialActText | None = None,
    require_archived_appendices: bool = False,
) -> SEOfficialElaboratedIntent:
    """Combine the clause and payload waists into a typed elaboration object."""
    clause_surface = _build_se_official_clause_surface(act)
    chapter_insert_range = _se_independent_chapter_insertions(clause_surface.enacting_clause)
    if chapter_insert_range:
        clause_surface = replace(
            clause_surface, inserted_section_labels=tuple(target.leaf_label() for target in chapter_insert_range),
        )
    payload_surface = _build_se_official_payload_surface(act)
    provision_labels = tuple(
        _label_norm(provision.label) for provision in payload_surface.provisions if _label_norm(provision.label)
    )
    supported_section_labels_set: set[str] = set(clause_surface.replace_section_labels)
    supported_section_labels_set.update(clause_surface.inserted_section_labels)
    interstitial_replacements = _prove_se_interstitial_replacements(act, clause_surface, load_official_text)
    supported_section_labels_set.update(item.label for item in interstitial_replacements)
    supported_section_labels = tuple(sorted(supported_section_labels_set, key=_se_label_sort_key))
    inserted_heading_labels = tuple(
        _label_norm(heading.before_label)
        for heading in payload_surface.inserted_headings
        if _label_norm(heading.before_label)
    )
    appendix_labels = tuple(
        _label_norm(appendix.label) for appendix in payload_surface.appendices if _label_norm(appendix.label)
    )
    chapter_heading = None
    independent_insertions: tuple[LegalAddress, ...] = ()
    archived_appendix_labels: tuple[str, ...] | None = () if require_archived_appendices else None
    if (
        printed_act is not None and printed_act.sfs_id == act.sfs_id
        and printed_act.amended_act_sfs_id == clause_surface.amended_act_sfs_id
        and _normalize_space(printed_act.enacting_clause) == _normalize_space(act.enacting_clause)
        and _normalize_space(printed_act.effective_clause) == _normalize_space(act.effective_clause)
    ):
        if require_archived_appendices:
            archived_appendix_labels = tuple(
                label for label in printed_act.printed_appendix_labels
                if tuple(p for p in printed_act.appendices if _label_norm(p.label) == label)
                == tuple(p for p in payload_surface.appendices if _label_norm(p.label) == label)
            )
        independent: list[LegalAddress] = []
        for target in printed_act.printed_independent_insertions:
            label = target.leaf_label()
            printed = tuple(provision for provision in printed_act.provisions if provision.label == label)
            retained = tuple(provision for provision in payload_surface.provisions if provision.label == label)
            if len(printed) == 1 and printed == retained:
                independent.append(target)
        independent_insertions = tuple(independent)
        if (
            printed_act.printed_chapter_heading_target is not None
            and printed_act.provisions == payload_surface.provisions
            and printed_act.inserted_headings == payload_surface.inserted_headings
            and not payload_surface.appendices
        ):
            chapter_heading = printed_act.printed_chapter_heading_target
            # The complete clause names one inserted section twice, once for
            # its text and once as the heading anchor.
            label = chapter_heading.leaf_label()
            clause_surface = replace(clause_surface, affected_section_labels=(label,), inserted_section_labels=(label,))
            supported_section_labels = (label,)
    return SEOfficialElaboratedIntent(
        clause_surface=clause_surface,
        payload_surface=payload_surface,
        issued_date=act.issued_date,
        provision_labels=provision_labels,
        supported_section_labels=supported_section_labels,
        inserted_heading_labels=inserted_heading_labels,
        appendix_labels=appendix_labels,
        interstitial_replacements=interstitial_replacements,
        printed_chapter_heading_target=chapter_heading,
        printed_independent_insertions=independent_insertions,
        chapter_insert_range=chapter_insert_range,
        archived_appendix_labels=archived_appendix_labels,
    )


def _build_se_official_effect_plan_items(intent: SEOfficialElaboratedIntent) -> tuple[SEOfficialEffectPlanItem, ...]:
    surface = intent.clause_surface
    payload_surface = intent.payload_surface
    items: list[SEOfficialEffectPlanItem] = []
    # SE ``repealed_section_labels`` are extracted exclusively from the
    # "upphöra att gälla" (cease-to-apply) terminal (``_SE_REPEAL_CLAUSE_RE``),
    # which the amendment algebra names (§2.1) as a TEMPORAL EXPIRY, not a
    # structural repeal.  Mark every such item as a temporal expiry and recover
    # its boundary date once from the enacting clause so the companion EXPIRY
    # TemporalEvent can stamp an ``expires`` under ExpiryChainMonotone.
    expiry_boundary_date = (
        extract_se_expiry_boundary_date(surface.enacting_clause)
        if surface.repealed_section_labels
        else ""
    )
    for label in surface.repealed_section_labels:
        items.append(
            SEOfficialEffectPlanItem(
                kind="repeal",
                target_label=label,
                is_temporal_expiry=True,
                expiry_boundary_date=expiry_boundary_date,
            )
        )
    for source_label, destination_label in surface.renumber_pairs:
        items.append(
            SEOfficialEffectPlanItem(
                kind="renumber",
                target_label=source_label,
                destination_label=destination_label,
            )
        )
    replace_labels = set(surface.replace_section_labels)
    inserted_section_labels = set(surface.inserted_section_labels)
    chapter_heading = intent.printed_chapter_heading_target
    independent_insertions = {
        target.leaf_label(): target for target in intent.printed_independent_insertions
    }
    unresolved_heading_scope = _se_has_chapter_heading_context(surface.enacting_clause) and chapter_heading is None
    compound_chapter = intent.chapter_insert_range
    interstitial_replacements = {item.label: item for item in intent.interstitial_replacements}
    for provision in payload_surface.provisions:
        label = _label_norm(provision.label)
        if not label:
            continue
        if label in replace_labels or label in interstitial_replacements:
            kind = "replace_section"
        elif label in inserted_section_labels:
            kind = "insert_section"
        else:
            continue
        items.append(
            SEOfficialEffectPlanItem(
                kind=kind,
                target_label=label,
                payload_label=label,
                interstitial_replacement=interstitial_replacements.get(label),
                target_address=(
                    (chapter_heading or independent_insertions.get(label)) if kind == "insert_section" else None
                ),
                heading_scope_unproved=(
                    (kind == "insert_section" and unresolved_heading_scope and label not in independent_insertions)
                    or (kind == "replace_section" and bool(compound_chapter))
                ),
            )
        )
    for heading in payload_surface.inserted_headings:
        label = _label_norm(heading.before_label)
        if not label or label not in inserted_section_labels:
            continue
        items.append(
            SEOfficialEffectPlanItem(
                kind="insert_heading",
                target_label=label,
                payload_label=label,
                target_address=chapter_heading,
                heading_scope_unproved=unresolved_heading_scope,
            )
        )
    if compound_chapter:
        existing_insertions = {item.target_label for item in items if item.kind == "insert_section"}
        for address in compound_chapter:
            label = address.leaf_label()
            if label not in existing_insertions:
                items.append(SEOfficialEffectPlanItem(
                    kind="insert_section", target_label=label, payload_label=label, target_address=address,
                    heading_scope_unproved=True,
                ))
        anchor = compound_chapter[0]
        label = anchor.leaf_label()
        if not any(item.kind == "insert_heading" and item.target_label == label for item in items):
            items.append(SEOfficialEffectPlanItem(
                kind="insert_heading", target_label=label, payload_label=label, target_address=anchor,
                heading_scope_unproved=True,
            ))
    for label in surface.replaced_appendix_labels:
        items.append(SEOfficialEffectPlanItem(kind="replace_appendix", target_label=label, payload_label=label))
    for label in surface.inserted_appendix_labels:
        items.append(SEOfficialEffectPlanItem(kind="insert_appendix", target_label=label, payload_label=label))
    # A typed lydelse or insert target stays planned when a sibling section
    # already has a payload and this member's payload is absent. The clause
    # surface already named every member; scanning the raw clause for a label
    # immediately before § drops earlier members of ``1 och 2 §§`` and
    # ``1, 2 och 3 §§``. A plain span ``1–3 §§`` is already expanded in those
    # labels. Point amendments stay with the point planner: their clause text
    # cites sections that are not planned effects.
    clause_text = surface.enacting_clause or ""
    if payload_surface.provisions and "punkt" not in clause_text.lower():
        covered_section_labels = {
            item.target_label
            for item in items
            if item.kind in {"replace_section", "insert_section"}
        }
        normalized_inserted_labels = {_label_norm(label) for label in surface.inserted_section_labels}
        for label in (*surface.replace_section_labels, *surface.inserted_section_labels):
            normalized_label = _label_norm(label)
            if not normalized_label or normalized_label in covered_section_labels:
                continue
            kind = "insert_section" if normalized_label in normalized_inserted_labels else "replace_section"
            items.append(
                SEOfficialEffectPlanItem(
                    kind=kind,
                    target_label=normalized_label,
                    payload_label=normalized_label,
                )
            )
            covered_section_labels.add(normalized_label)
    # A word substitution lowers only as the clause's sole effect; beside
    # other effects or payload it is accounted as not lowered.
    if not items and not (payload_surface.provisions or payload_surface.appendices):
        word_substitution = _admit_se_official_word_substitution(
            surface.enacting_clause, surface.affected_section_labels
        )
        if word_substitution is not None and not word_substitution.refusal:
            for label in word_substitution.section_labels:
                items.append(
                    SEOfficialEffectPlanItem(
                        kind="text_replace",
                        target_label=label,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=TextSelector(match_text=word_substitution.old_text),
                            replacement=word_substitution.new_text,
                        ),
                    )
                )
    return tuple(items)


def _classify_se_official_effects_plan_frontier(
    intent: SEOfficialElaboratedIntent, planned_items: tuple[SEOfficialEffectPlanItem, ...]
) -> str:
    surface = intent.clause_surface
    payload_surface = intent.payload_surface
    if not surface.is_amending_act:
        return "non_amending"
    if not surface.amended_act_sfs_id:
        return "missing_base_act"
    if planned_items:
        return "supported"
    if payload_surface.provisions or payload_surface.inserted_headings or payload_surface.appendices:
        return "empty_effect_plan_with_payload"
    if (
        surface.repealed_section_labels
        or surface.renumber_pairs
        or surface.replace_section_labels
        or surface.inserted_section_labels
        or surface.inserted_appendix_labels
        or "bilaga" in _normalize_space(surface.enacting_clause).lower()
        or _admit_se_official_word_substitution(surface.enacting_clause, surface.affected_section_labels) is not None
    ):
        return "empty_effect_plan_with_clause_targets"
    return "empty_effect_plan_without_targets"


def _classify_se_official_effects_plan_frontier_detail(
    intent: SEOfficialElaboratedIntent,
    planned_items: tuple[SEOfficialEffectPlanItem, ...],
    frontier_classification: str,
) -> str:
    if frontier_classification != "empty_effect_plan_with_clause_targets":
        return ""
    clause = _normalize_space(intent.clause_surface.enacting_clause).lower()
    if "upphöra att gälla" in clause:
        return "repeal_clause_only"
    word_substitution = _admit_se_official_word_substitution(
        intent.clause_surface.enacting_clause, intent.clause_surface.affected_section_labels
    )
    if word_substitution is not None:
        return f"word_substitution_{word_substitution.refusal or 'clause_only'}"
    if "punkt" in clause:
        return "point_clause_only"
    if "bilaga" in clause:
        if intent.clause_surface.inserted_appendix_labels:
            return "appendix_clause_only_labeled"
        return "appendix_clause_only_unlabeled"
    if (
        intent.clause_surface.repealed_section_labels
        or intent.clause_surface.renumber_pairs
        or intent.clause_surface.replace_section_labels
        or intent.clause_surface.inserted_section_labels
        or intent.clause_surface.inserted_appendix_labels
    ):
        return "clause_targets_without_payload"
    return "unclassified_clause_targets"


# Bounded — two unbounded .*? / .* with DOTALL risked
# O(N^2) backtracking.  400 chars per segment covers any realistic
# word-substitution clause in Swedish legislation.
_SE_WORD_SUBSTITUTION_RE = compile_classifier_regex(
    r"\b(?:ordet|orden)\b.{0,400}?(?:bytas ut mot|ersättas med).{0,400}",
    re.IGNORECASE | re.DOTALL,
    classifier_id="sweden.grafter.module.3256",
    enable_prefilter=True,
)


# Any word-substitution phrase, read broadly: ``ordet``/``orden``/
# ``uttrycket``/``beteckningen``/… with ``bytas ut mot``/``ersättas med``/
# ``ändras till``. Only used to account for a phrase that did not lower.
_SE_WORD_SUBSTITUTION_PHRASE_RE = compile_classifier_regex(
    r"\b(?:ordet|orden|uttrycket|uttrycken|beteckningen|beteckningarna|benämningen|benämningarna"
    r"|namnet|hänvisningen|hänvisningarna|talet|siffran|beloppet|årtalet)\b.{0,400}?"
    r"(?:bytas ut mot|ersättas med|ändras till)",
    re.IGNORECASE,
    classifier_id="sweden.grafter.SE_WORD_SUBSTITUTION_PHRASE_RE",
    enable_prefilter=True,
)
_SE_QUOTED_TEXT_RE = compile_classifier_regex(
    r"[\"“”][^\"“”]{1,400}[\"“”]",
    classifier_id="sweden.grafter.SE_QUOTED_TEXT_RE",
    enable_prefilter=False,
)
# ``ordet ”a” ska bytas ut mot ”b”``; an inflection note (``i olika
# böjningsformer``) may follow the old text.
_SE_WORD_SUBSTITUTION_PAIR_RE = compile_classifier_regex(
    r"\b(?:ordet|orden) [\"“”](?P<old>[^\"“”]{1,400})[\"“”](?: i olika böjningsformer)?"
    r" (?:(?:ska|skall) )?(?:bytas ut mot|ersättas med) (?:ordet |orden )?[\"“”](?P<new>[^\"“”]{1,400})[\"“”]",
    re.IGNORECASE,
    classifier_id="sweden.grafter.SE_WORD_SUBSTITUTION_PAIR_RE",
    enable_prefilter=True,
)
# ``att i 2 och 6 §§ förordningen …``: the plain sections the substitution
# applies to. A chapter (``4 kap. 2 §``) or point (``punkt 3 i …``) is not one.
_SE_WORD_SUBSTITUTION_SECTIONS_RE = compile_classifier_regex(
    r"\batt i (?P<labels>[0-9a-z ,–-]{1,120}) §§?(?: |$)",
    re.IGNORECASE,
    classifier_id="sweden.grafter.SE_WORD_SUBSTITUTION_SECTIONS_RE",
    enable_prefilter=True,
)


@dataclass(frozen=True)
class SEWordSubstitutionAdmission:
    """One word-substitution clause and the plain sections it names.

    ``refusal`` is empty when the clause lowers to one text patch per named
    section, and otherwise names why it does not.
    """

    old_text: str
    new_text: str
    section_labels: tuple[str, ...]
    refusal: str


def _admit_se_official_word_substitution(
    clause: str, affected_section_labels: tuple[str, ...]
) -> SEWordSubstitutionAdmission | None:
    """Read a Sweden word-substitution enacting clause; ``None`` when it is not one.

    The clause lowers only with exactly one quoted pair and explicitly named
    plain sections that agree with the act's affected-section labels.
    """
    normalized = _normalize_space(clause)
    if not normalized or not _SE_WORD_SUBSTITUTION_RE.search(normalized):
        return None

    def refused(reason: str) -> SEWordSubstitutionAdmission:
        return SEWordSubstitutionAdmission(old_text="", new_text="", section_labels=(), refusal=reason)

    if len(_SE_QUOTED_TEXT_RE.findall(normalized)) != 2:
        return refused("not_exactly_one_quoted_pair")
    pair = _SE_WORD_SUBSTITUTION_PAIR_RE.search(normalized)
    if pair is None:
        return refused("pair_shape_unrecognized")
    old_text = _normalize_space(pair.group("old"))
    new_text = _normalize_space(pair.group("new"))
    if not old_text or not new_text:
        return refused("pair_shape_unrecognized")
    sections = _SE_WORD_SUBSTITUTION_SECTIONS_RE.search(normalized[: pair.start()])
    if sections is None:
        return refused("sections_not_named")
    named_labels = _extract_labels_from_label_list(sections.group("labels"))
    affected_labels = tuple(label for label in (_label_norm(raw) for raw in affected_section_labels) if label)
    if not named_labels or set(named_labels) != set(affected_labels):
        return refused("named_sections_disagree_with_affected_labels")
    return SEWordSubstitutionAdmission(
        old_text=old_text,
        new_text=new_text,
        section_labels=affected_labels,
        refusal="",
    )


def _append_se_official_section_without_action_residuals(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    plan: SEOfficialEffectsPlan,
    source_id: str,
) -> None:
    """A section the clause names under no action phrase is a residual, not a replace.

    Read where section payload is planned and the clause has no ``följande
    lydelse`` list: there every affected label that no repeal, renumber, insert
    or planned effect claims has no witnessed action. Point clauses cite
    sections that are not effects and stay with the point planner.
    """
    intent = plan.elaboration
    if adjudications_out is None or intent is None:
        return
    surface = intent.clause_surface
    if (
        surface.replace_section_labels
        or not intent.payload_surface.provisions
        or "punkt" in surface.enacting_clause.lower()
    ):
        return
    claimed = {
        *surface.repealed_section_labels,
        *surface.inserted_section_labels,
        *(label for pair in surface.renumber_pairs for label in pair),
        *(item.target_label for item in plan.planned_items),
        *(item.destination_label for item in plan.planned_items),
        *(item.payload_label for item in plan.planned_items),
    }
    claimed_labels = {_label_norm(label) for label in claimed if label}
    unclaimed = dict.fromkeys(
        label
        for label in (_label_norm(raw) for raw in surface.affected_section_labels)
        if label and label not in claimed_labels
    )
    for label in unclaimed:
        adjudications_out.append(
            CompileAdjudication(
                kind="se_official_effect_lowering_skipped",
                message=(
                    "Sweden official-act clause names a section under no action phrase; "
                    "it is not lowered as a replacement."
                ),
                source_statute=source_id or plan.sfs_id,
                blocking=True,
                phase="lowering",
                detail=diagnostic_detail(
                    rule_id="se_official_clause_section_without_action",
                    phase="lowering",
                    family="unsupported_or_unresolved_action",
                    blocking=True,
                    section_label=label,
                    clause_text=_normalize_space(surface.enacting_clause)[:400],
                ),
            )
        )


def _append_se_official_word_substitution_not_lowered(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    plan: SEOfficialEffectsPlan,
    source_id: str,
) -> None:
    """A word-substitution phrase that lowered to no text patch is a residual.

    The phrase is detected more broadly than the substitution lowering reads
    it, so a clause that also replaces or inserts sections does not lose its
    substitution part silently.
    """
    if adjudications_out is None or plan.elaboration is None:
        return
    if any(item.kind == "text_replace" for item in plan.planned_items):
        return
    clause = _normalize_space(plan.elaboration.clause_surface.enacting_clause)
    if _SE_WORD_SUBSTITUTION_PHRASE_RE.search(clause) is None:
        return
    adjudications_out.append(
        CompileAdjudication(
            kind="se_official_effect_lowering_skipped",
            message="Sweden official-act clause contains a word substitution that lowered to no text patch.",
            source_statute=source_id or plan.sfs_id,
            blocking=True,
            phase="lowering",
            detail=diagnostic_detail(
                rule_id="se_official_word_substitution_not_lowered",
                phase="lowering",
                family="unsupported_or_unresolved_action",
                blocking=True,
                clause_text=clause[:400],
            ),
        )
    )


def _build_se_official_effects_plan(intent: SEOfficialElaboratedIntent) -> SEOfficialEffectsPlan:
    """Package the elaboration into a canonical-effects plan artifact."""
    clause_surface = intent.clause_surface
    planned_items = _build_se_official_effect_plan_items(intent)
    frontier_classification = _classify_se_official_effects_plan_frontier(intent, planned_items)
    frontier_detail = _classify_se_official_effects_plan_frontier_detail(intent, planned_items, frontier_classification)
    return SEOfficialEffectsPlan(
        sfs_id=clause_surface.sfs_id,
        title=clause_surface.title,
        amended_act_sfs_id=clause_surface.amended_act_sfs_id,
        is_amending_act=clause_surface.is_amending_act,
        enacting_clause=clause_surface.enacting_clause,
        effective_clause=clause_surface.effective_clause,
        effective_date=clause_surface.effective_date,
        issued_date=intent.issued_date,
        elaboration=intent,
        frontier_classification=frontier_classification,
        frontier_detail=frontier_detail,
        planned_items=planned_items,
        planned_operation_count=len(planned_items),
    )


def _append_se_official_lowering_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    plan: SEOfficialEffectsPlan,
    item: SEOfficialEffectPlanItem,
    reason_code: str,
    message: str,
) -> None:
    """Record a planned Sweden effect that could not be lowered to an op."""
    if adjudications_out is None:
        return
    detail = diagnostic_detail(
        rule_id=reason_code,
        phase="lowering",
        family="unsupported_or_unresolved_action",
        blocking=True,
        item_kind=item.kind,
        target_label=item.target_label,
        destination_label=item.destination_label,
        payload_label=item.payload_label,
        frontier_classification=plan.frontier_classification,
        frontier_detail=plan.frontier_detail,
    )
    if item.heading_scope_unproved or item.kind in {"insert_appendix", "replace_appendix"}:
        detail["clause_text"] = _normalize_space(plan.enacting_clause)[:400]
    adjudications_out.append(
        CompileAdjudication(
            kind="se_official_effect_lowering_skipped",
            message=message,
            source_statute=plan.sfs_id,
            blocking=True,
            phase="lowering",
            detail=detail,
        )
    )


def _append_se_official_plan_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    plan: SEOfficialEffectsPlan,
    source_id: str,
    kind: str,
    message: str,
    rule_id: str,
    phase: str,
    blocking: bool,
) -> None:
    if adjudications_out is None:
        return
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=message,
            source_statute=source_id or plan.sfs_id,
            blocking=blocking,
            phase=phase,
            detail=diagnostic_detail(
                rule_id=rule_id,
                phase=phase,
                family="source_pathology",
                blocking=blocking,
                sfs_id=plan.sfs_id,
                amended_act_sfs_id=plan.amended_act_sfs_id,
                is_amending_act=plan.is_amending_act,
                frontier_classification=plan.frontier_classification,
                frontier_detail=plan.frontier_detail,
                planned_operation_count=plan.planned_operation_count,
            ),
        )
    )


def _append_se_official_payload_row_adjudications(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    source_id: str,
    diagnostics: list[dict[str, Any]],
) -> None:
    if adjudications_out is None:
        return
    for diagnostic in diagnostics:
        adjudications_out.append(
            CompileAdjudication(
                kind="se_official_act_payload_row_skipped",
                message=str(diagnostic.get("reason") or "Sweden official act payload row was skipped."),
                source_statute=source_id or str(diagnostic.get("sfs_id") or ""),
                blocking=True,
                phase="lowering",
                detail=dict(diagnostic),
            )
        )


def _append_se_official_clause_diagnostic_adjudications(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    source_id: str,
    diagnostics: tuple[dict[str, Any], ...],
) -> None:
    if adjudications_out is None:
        return
    for diagnostic in diagnostics:
        adjudications_out.append(
            CompileAdjudication(
                kind="se_official_clause_surface_skipped",
                message=str(diagnostic.get("reason") or "Sweden official act clause surface was skipped."),
                source_statute=source_id or str(diagnostic.get("sfs_id") or ""),
                blocking=True,
                phase="lowering",
                detail=dict(diagnostic),
            )
        )


def _append_se_official_unclaimed_payload_adjudications(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    plan: SEOfficialEffectsPlan,
) -> None:
    if adjudications_out is None or plan.elaboration is None:
        return
    intent = plan.elaboration
    payload_surface = intent.payload_surface
    planned_heading_labels = {
        item.payload_label or item.target_label
        for item in plan.planned_items
        if item.kind == "insert_heading"
    }
    planned_appendix_labels = {
        item.payload_label or item.target_label
        for item in plan.planned_items
        if item.kind in {"insert_appendix", "replace_appendix"}
    }
    diagnostics: list[dict[str, object]] = []
    planned_section_labels = {
        item.payload_label or item.target_label
        for item in plan.planned_items
        if item.kind in {"replace_section", "insert_section"}
    }
    for provision in payload_surface.provisions:
        label = _label_norm(provision.label)
        if label and label in planned_section_labels:
            continue
        diagnostics.append(
            {
                "payload_kind": "provision",
                "payload_label": label,
                "payload_text": _normalize_space(provision.text or "")[:400],
            }
        )
    for heading in payload_surface.inserted_headings:
        label = _label_norm(heading.before_label)
        if label and label in planned_heading_labels:
            continue
        diagnostics.append(
            {
                "payload_kind": "inserted_heading",
                "payload_label": label,
                "payload_text": _normalize_space(heading.text),
            }
        )
    for appendix in payload_surface.appendices:
        label = _label_norm(appendix.label)
        if label and label in planned_appendix_labels:
            continue
        diagnostics.append(
            {
                "payload_kind": "appendix",
                "clause_text": _normalize_space(plan.enacting_clause)[:400],
                "payload_label": label,
                "payload_text": _normalize_space(appendix.title or appendix.text),
            }
        )
    for diagnostic in diagnostics:
        adjudications_out.append(
            CompileAdjudication(
                kind="se_official_unclaimed_payload_skipped",
                message="Sweden official-act payload surface was not claimed by any planned effect.",
                source_statute=plan.sfs_id,
                blocking=True,
                phase="lowering",
                detail=diagnostic_detail(
                    rule_id="se_official_effect_plan_unclaimed_payload",
                    phase="lowering",
                    family="source_pathology",
                    blocking=True,
                    sfs_id=plan.sfs_id,
                    frontier_classification=plan.frontier_classification,
                    frontier_detail=plan.frontier_detail,
                    detail=diagnostic,
                ),
            )
        )


def _se_op_source_with_clause(source: OperationSource, clause_text: str) -> OperationSource:
    """Return a per-op ``OperationSource`` carrying this op's specific clause text.

    The byte-span ``SourceAnchor`` program  anchors ``source.raw_text``
    against the published UTF-8 anchor artifact. The act-level ``source`` (built
    once in :func:`_lower_se_official_effects_plan`) carries the whole enacting
    clause; replace/insert/heading/appendix/text-replace ops instead carry the
    SPECIFIC operative text they derive from (the new section/heading/appendix
    body, or the patch text), so anchors become per-op like EE/NO when that text
    is a unique verbatim run of the artifact. Repeal/renumber ops have no per-op
    body text — only a section label named in the act-level enacting clause — so
    they keep the act-level ``raw_text`` and anchor at act granularity (honest).

    Additive provenance only: ``raw_text`` is excluded from the apply-input
    digest (AGENTS.md §0 grounding-neutral), so per-op clause text never changes
    replay output.
    """
    clause = clause_text.strip()
    if not clause or clause == source.raw_text:
        return source
    return replace(source, raw_text=clause)


def _lower_se_official_effect_plan_item(
    plan: SEOfficialEffectsPlan,
    item: SEOfficialEffectPlanItem,
    source: OperationSource,
    sequence: int,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Lower one planned Sweden canonical effect into replay operations."""
    intent = plan.elaboration
    if intent is None:
        return [], sequence
    surface = intent.clause_surface
    payload_surface = intent.payload_surface
    if item.heading_scope_unproved:
        _append_se_official_lowering_adjudication(
            adjudications_out, plan=plan, item=item,
            reason_code="se_official_effect_plan_unsupported",
            message="Sweden official wording does not establish this effect's complete text and placement.",
        )
        return [], sequence
    if item.kind == "repeal":
        label = item.target_label
        # §2.1/§6.4: an "upphöra att gälla" item is a TEMPORAL EXPIRY, tagged so
        # the timeline-rail EXPIRY TemporalEvent and the ``temporary_expiry``
        # tombstone disposition are recoverable downstream (see
        # ``se_op_tombstone_disposition`` / ``se_temporal_expiry_event``).  The
        # structural action stays REPEAL: the section leaves the in-force
        # surface exactly as the consolidated oracle shows, and genuine repeal
        # replay/receipt mechanics are unchanged.
        provenance_tags: tuple[str, ...] = (
            "sweden_official_act_v1",
            f"base_sfs_id={surface.amended_act_sfs_id}",
            f"repeal_section={label}",
        )
        if item.is_temporal_expiry:
            expiry_tags: list[str] = [
                "se_temporal_expiry=1",
                "tombstone_disposition=temporary_expiry",
            ]
            expires_exclusive = _se_expires_exclusive_from_inclusive(item.expiry_boundary_date)
            if expires_exclusive:
                expiry_tags.append(f"expiry_boundary_inclusive={item.expiry_boundary_date}")
                expiry_tags.append(f"expires={expires_exclusive}")
            provenance_tags = provenance_tags + tuple(expiry_tags)
        op = LegalOperation(
            op_id=f"se_official_repeal_{surface.sfs_id}_{label}",
            sequence=sequence,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", label),)),
            source=source,
            provenance_tags=provenance_tags,
            group_id=f"se_official_act::{surface.sfs_id}",
        )
        return [op], sequence + 1
    if item.kind == "renumber":
        source_label = item.target_label
        destination_label = item.destination_label
        op = LegalOperation(
            op_id=f"se_official_renumber_{surface.sfs_id}_{source_label}_to_{destination_label}",
            sequence=sequence,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", source_label),)),
            destination=LegalAddress(path=(("section", destination_label),)),
            source=source,
            provenance_tags=(
                "sweden_official_act_v1",
                f"base_sfs_id={surface.amended_act_sfs_id}",
                f"renumber_section={source_label}->{destination_label}",
            ),
            group_id=f"se_official_act::{surface.sfs_id}",
        )
        return [op], sequence + 1
    if item.kind in {"replace_section", "insert_section"}:
        provision = next(
            (
                provision
                for provision in payload_surface.provisions
                if _label_norm(provision.label) == item.payload_label
                or _label_norm(provision.label) == item.target_label
            ),
            None,
        )
        if provision is None:
            _append_se_official_lowering_adjudication(
                adjudications_out,
                plan=plan,
                item=item,
                reason_code="se_official_effect_payload_not_found",
                message="Sweden official-act lowering skipped planned section effect: payload provision not found.",
            )
            return [], sequence
        label = _label_norm(provision.label)
        action_kind = StructuralAction.REPLACE if item.kind == "replace_section" else StructuralAction.INSERT
        action_str = "replace" if item.kind == "replace_section" else "insert"
        proof = item.interstitial_replacement
        range_tags = (
            _SE_INTERSTITIAL_REPLACE_RULE,
            f"replace_range={proof.span.first}–{proof.span.last}",
            f"prior_wording_sfs_id={proof.prior_sfs_id}",
        ) if proof else ()
        op = LegalOperation(
            op_id=f"se_official_{action_str}_{surface.sfs_id}_{label}",
            sequence=sequence,
            action=action_kind,
            target=item.target_address or LegalAddress(path=(("section", label),)),
            payload=_parse_se_official_provision_payload(provision),
            source=_se_op_source_with_clause(source, provision.text or ""),
            provenance_tags=(
                "sweden_official_act_v1",
                f"base_sfs_id={surface.amended_act_sfs_id}",
                f"target_section={label}",
                *range_tags,
            ),
            group_id=f"se_official_act::{surface.sfs_id}",
            witness_rule_id=_SE_INTERSTITIAL_REPLACE_RULE if proof else None,
        )
        return [op], sequence + 1
    if item.kind == "insert_heading":
        heading = next(
            (
                heading
                for heading in payload_surface.inserted_headings
                if _label_norm(heading.before_label) == item.payload_label
                or _label_norm(heading.before_label) == item.target_label
            ),
            None,
        )
        if heading is None:
            _append_se_official_lowering_adjudication(
                adjudications_out,
                plan=plan,
                item=item,
                reason_code="se_official_effect_payload_not_found",
                message="Sweden official-act lowering skipped planned heading insert: heading payload not found.",
            )
            return [], sequence
        label = _label_norm(heading.before_label)
        anchor = item.target_address or LegalAddress(path=(("section", label),))
        op = LegalOperation(
            op_id=f"se_official_insert_heading_{surface.sfs_id}_{label}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=replace(anchor, special=FacetKind.HEADING),
            anchor=anchor,
            payload=IRNode(kind=IRNodeKind.HEADING, text=_normalize_space(heading.text)),
            source=_se_op_source_with_clause(source, heading.text or ""),
            provenance_tags=(
                "sweden_official_act_v1",
                f"base_sfs_id={surface.amended_act_sfs_id}",
                f"target_heading_before_section={label}",
            ),
            group_id=f"se_official_act::{surface.sfs_id}",
        )
        return [op], sequence + 1
    if item.kind == "replace_appendix":
        _append_se_official_lowering_adjudication(
            adjudications_out, plan=plan, item=item, reason_code="se_official_effect_plan_unsupported",
            message="Sweden official appendix replacement could not be lowered.",
        )
        return [], sequence
    if item.kind == "insert_appendix":
        label = item.target_label
        candidates = tuple(appendix for appendix in payload_surface.appendices if _label_norm(appendix.label) == label)
        if len(candidates) != 1 or not (candidates[0].text.strip() or candidates[0].title.strip()) or (
            intent.archived_appendix_labels is not None and label not in intent.archived_appendix_labels
        ):
            _append_se_official_lowering_adjudication(
                adjudications_out,
                plan=plan,
                item=item,
                reason_code="se_official_effect_payload_not_found",
                message="Sweden appendix insertion has no uniquely verified wording at the named label.",
            )
            return [], sequence
        (appendix,) = candidates
        op = LegalOperation(
            op_id=f"se_official_insert_appendix_{surface.sfs_id}_{label}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            # The bilaga/appendix lives in the ``supplements`` compartment root,
            # not the statute ``body`` (§5.3 / §7 delta #6). Naming the root on
            # the ADDRESS makes annex INSERT/REPLACE/REPEAL ordinary resolution:
            # the SE materializer dispatches to ``supplements`` off ``root_kind``,
            # not a bespoke ``leaf_kind == "appendix"`` grafter sniff.
            target=LegalAddress(path=(("appendix", label),), root="supplements"),
            payload=_parse_se_official_appendix_payload(appendix),
            source=_se_op_source_with_clause(source, appendix.text or ""),
            provenance_tags=(
                "sweden_official_act_v1",
                f"base_sfs_id={surface.amended_act_sfs_id}",
                f"target_appendix={label}",
            ),
            group_id=f"se_official_act::{surface.sfs_id}",
        )
        return [op], sequence + 1
    if item.kind == "text_replace":
        patch = item.text_patch
        old_text = _normalize_space(patch.selector.match_text if patch is not None else "")
        new_text = _normalize_space(patch.replacement if patch is not None and patch.replacement is not None else "")
        if not old_text or not new_text:
            _append_se_official_lowering_adjudication(
                adjudications_out,
                plan=plan,
                item=item,
                reason_code="se_official_effect_text_patch_incomplete",
                message="Sweden official-act lowering skipped planned text replacement: old or new text missing.",
            )
            return [], sequence
        text_patch = patch
        if text_patch is None:
            _append_se_official_lowering_adjudication(
                adjudications_out,
                plan=plan,
                item=item,
                reason_code="se_official_effect_text_patch_missing",
                message="Sweden official-act lowering skipped planned text replacement: text_patch missing.",
            )
            return [], sequence
        op = LegalOperation(
            op_id=f"se_official_text_replace_{surface.sfs_id}_{item.target_label}",
            sequence=sequence,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", item.target_label),)),
            source=_se_op_source_with_clause(source, new_text),
            text_patch=text_patch,
            provenance_tags=(
                "sweden_official_act_v1",
                f"base_sfs_id={surface.amended_act_sfs_id}",
                f"target_section={item.target_label}",
                f"text_replace={old_text}->{new_text}",
            ),
            group_id=f"se_official_act::{surface.sfs_id}",
        )
        return [op], sequence + 1
    # Defensive schema-drift guard: the effect-plan builder
    # (:func:`_build_se_official_effect_plan_items`) emits exactly the seven
    # kinds handled above (repeal / renumber / replace_section / insert_section
    # / insert_heading / insert_appendix / text_replace); every one has a
    # branch. An unhandled ``item.kind`` reaching here therefore means a NEW
    # effect kind was added to the builder without a lowering branch — a typed
    # capability gap (§1.10 named-failure), not a billable replay bug. Surface
    # it as a named ``SeCapabilityGap`` so the analyze/compile lane types the
    # act ``SeOpsStatus.UNSUPPORTED`` (non-scored) rather than crashing.
    raise SeCapabilityGap(
        "se_capability_gap__unsupported_effect_plan_item_kind",
        f"Sweden official-act lowering has no op-emitter for effect-plan item kind {item.kind!r}",
    )


def _extract_footnotes(lines: list[str]) -> tuple[list[str], tuple[str, ...]]:
    kept: list[str] = []
    footnotes: list[str] = []
    footnote_ref_line_re = re.compile(r"^\d+\s*[a-z]?\s*§\s+\d{4}:\d+\.?$", re.IGNORECASE)
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not _FOOTNOTE_LINE_RE.match(line) and not _is_se_body_footnote_line(line):
            kept.append(line)
            idx += 1
            continue
        # A multi-line ``Jfr Europa...`` EU-law comparison footnote wraps onto
        # continuation lines that begin with a directive/regulation NUMBER
        # (``2011/35/EU, 2012/30/EU ...``) rather than a lowercase word, so the
        # default lowercase/hyphen wrap heuristic below would stop early and leak
        # the numeric tail into the provision body. When the footnote START is this
        # EU-comparison shape, greedily absorb every following line until the
        # bounded break conditions (a new footnote / section / ``Denna`` / signoff)
        # fire — the guards below already stop at those boundaries. Real witness:
        # 2015:1037 §2, whose ``Jfr ... 2011/35/EU, 2012/30/EU och 2013/36/EU ...``
        # continuation started with a digit.
        # lawvm-regex: owning_parser footnote-wrap detection in parse_se_official_act_text
        greedy_eu_footnote = bool(re.match(r"^Jfr\s+Europa", line.strip(), re.IGNORECASE))
        parts = [line]
        while idx + 1 < len(lines):
            next_line = lines[idx + 1]
            if not next_line:
                if idx + 2 < len(lines):
                    cont_line = lines[idx + 2]
                    if cont_line and footnote_ref_line_re.match(cont_line):
                        parts.append(cont_line)
                        idx += 2
                        continue
                    if cont_line and parts[-1].endswith("-") and cont_line[:1].islower():
                        parts.append(cont_line)
                        idx += 2
                        continue
                break
            if (
                _FOOTNOTE_LINE_RE.match(next_line)
                or _is_se_body_footnote_line(next_line)
                or _SECTION_RE.match(next_line)
            ):
                break
            if next_line.lower().startswith("denna ") or next_line.lower() == "på regeringens vägnar":
                break
            if footnote_ref_line_re.match(next_line):
                parts.append(next_line)
                idx += 1
                continue
            if greedy_eu_footnote or parts[-1].endswith("-") or next_line[:1].islower():
                parts.append(next_line)
                idx += 1
                continue
            break
        footnotes.append(_join_wrapped_lines(parts))
        idx += 1
    return kept, tuple(footnotes)


def _parse_se_official_appendices(lines: list[str]) -> tuple[SEOfficialAppendixText, ...]:
    blocks = _text_blocks("\n".join(lines))
    appendices: list[SEOfficialAppendixText] = []
    current_label: str | None = None
    current_title = ""
    current_blocks: list[str] = []

    def _flush() -> None:
        if current_label is not None:
            appendices.append(
                SEOfficialAppendixText(
                    label=current_label,
                    title=current_title,
                    text="\n\n".join(block for block in current_blocks if block.strip()),
                )
            )

    for block in blocks:
        block_lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not block_lines:
            continue
        head = block_lines[0]
        if (
            current_label is not None
            and current_label == ""
            and not current_title
            and not current_blocks
            and not head.lower().startswith("bilaga")
        ):
            current_title = _normalize_space(head)
            if len(block_lines) > 1:
                current_blocks.append(_join_wrapped_lines(block_lines[1:]))
            continue
        appendix_match = _APPENDIX_RE.match(head)
        if appendix_match:
            _flush()
            current_label = _label_norm(appendix_match.group("label") or "")
            current_title = _normalize_space(appendix_match.group("title") or "")
            if len(current_label) == 1 and current_title and current_title[:1].islower():
                current_title = f"{current_label}{current_title}"
                current_label = ""
            current_blocks = []
            remainder_lines = block_lines[1:]
            if current_label == "" and not current_title and remainder_lines:
                current_title = _normalize_space(remainder_lines[0])
                remainder_lines = remainder_lines[1:]
            if remainder_lines:
                current_blocks.append(_join_wrapped_lines(remainder_lines))
            continue
        if current_label is not None:
            current_blocks.append(block)
    _flush()
    return tuple(appendices)


def _parse_embedded_se_official_appendices(lines: list[str]) -> tuple[SEOfficialAppendixText, ...]:
    """Recover appendix payloads embedded in the main act text."""
    appendix_start = next((idx for idx, line in enumerate(lines) if _APPENDIX_RE.match(line)), len(lines))
    if appendix_start >= len(lines):
        return ()
    appendix_end = next(
        (
            idx
            for idx in range(appendix_start + 1, len(lines))
            if lines[idx].lower().startswith("denna ") or lines[idx].lower() == "på regeringens vägnar"
        ),
        len(lines),
    )
    appendices = _parse_se_official_appendices(lines[appendix_start:appendix_end])
    if not appendices:
        return ()
    if not any(_normalize_space(appendix.label) for appendix in appendices):
        return ()
    return appendices


def _parse_se_official_provision_payload(provision: SEOfficialProvisionText) -> IRNode:
    section = _SEMutableNode(kind="section", label=_label_norm(provision.label))
    current_subsection: _SEMutableNode | None = None
    subsection_count = 0
    for block in _text_blocks(provision.text):
        item_match = _ITEM_RE.match(block)
        if item_match:
            if current_subsection is None:
                subsection_count += 1
                current_subsection = _SEMutableNode(kind="subsection", label=str(subsection_count))
                section.children.append(current_subsection)
            current_subsection.children.append(
                _SEMutableNode(
                    kind="item",
                    label=_label_norm(item_match.group("label")),
                    text=_normalize_space(item_match.group("text")),
                )
            )
            continue
        subsection_count += 1
        current_subsection = _SEMutableNode(
            kind="subsection",
            label=str(subsection_count),
            text=_normalize_space(block),
        )
        section.children.append(current_subsection)
    return section.to_irnode()


def _parse_se_official_appendix_payload(appendix: SEOfficialAppendixText) -> IRNode:
    node = _SEMutableNode(kind="appendix", label=appendix.label or None)
    if appendix.title:
        node.children.append(_SEMutableNode(kind="heading", text=appendix.title))
    blocks = _text_blocks(appendix.text)
    subsection_count = 0
    for block in blocks:
        item_match = re.match(r"^(?P<label>\d+)[\.\)]\s+(?P<text>.+)$", block)
        if item_match:
            subsection_count += 1
            subsection = _SEMutableNode(kind="subsection", label=str(subsection_count))
            subsection.children.append(
                _SEMutableNode(
                    kind="item",
                    label=_label_norm(item_match.group("label")),
                    text=_normalize_space(item_match.group("text")),
                )
            )
            node.children.append(subsection)
            continue
        subsection_count += 1
        node.children.append(
            _SEMutableNode(kind="subsection", label=str(subsection_count), text=_normalize_space(block))
        )
    return node.to_irnode()


def build_se_official_base_statute(
    payload: bytes | str | dict[str, Any],
    *,
    statute_id: str | None = None,
) -> IRStatute:
    """Build a first IR seed from a non-amending official Sweden act."""
    act = _coerce_official_act(payload)
    if act.is_amending_act:
        raise ValueError(f"official act {act.sfs_id or statute_id or ''} is amending; not a base act seed")

    payload_surface = _build_se_official_payload_surface(act)
    body_children: list[IRNode] = []
    supplements: list[IRNode] = []
    headings_by_label: dict[str, list[SEOfficialHeadingText]] = {}
    for heading in payload_surface.inserted_headings:
        label = _label_norm(heading.before_label)
        if not label:
            continue
        headings_by_label.setdefault(label, []).append(heading)

    for provision in payload_surface.provisions:
        label = _label_norm(provision.label)
        for heading in headings_by_label.pop(label, []):
            if heading.text.strip():
                body_children.append(IRNode(kind=IRNodeKind.HEADING, text=_normalize_space(heading.text)))
        body_children.append(_parse_se_official_provision_payload(provision))

    for remaining in headings_by_label.values():
        for heading in remaining:
            if heading.text.strip():
                body_children.append(IRNode(kind=IRNodeKind.HEADING, text=_normalize_space(heading.text)))

    for appendix in payload_surface.appendices:
        supplements.append(_parse_se_official_appendix_payload(appendix))

    statute = IRStatute(
        statute_id=statute_id or act.sfs_id,
        title=act.title,
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(body_children)),
        supplements=tuple(supplements),
        metadata={
            "jurisdiction": "se",
            "source_confidence": SESourceConfidence.OFFICIAL_PDF_ONLY.value,
            "source_text_kind": "official_pdf_act",
            "published_date": act.published_date,
            "issued_date": act.issued_date,
        },
    )
    return statute


def _append_se_official_unsupported_span_residuals(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    clause: str,
    source_id: str,
) -> None:
    """Record a span whose endpoints cannot authorize individual effects."""

    if adjudications_out is None:
        return
    for span in _unsupported_plain_section_spans(clause):
        adjudications_out.append(
            CompileAdjudication(
                kind="se_official_effect_lowering_skipped",
                message=(
                    "Sweden official-act section span is not a supported plain range, "
                    "so endpoint labels are not a complete effect plan."
                ),
                source_statute=source_id,
                blocking=True,
                phase="lowering",
                detail=diagnostic_detail(
                    rule_id="se_official_effect_lowering_skipped",
                    phase="lowering",
                    family="unsupported_or_unresolved_action",
                    blocking=True,
                    reason="unsupported section span",
                    clause_text=_normalize_space(clause)[:400],
                    section_span=span,
                ),
            )
        )


def _lower_se_official_effects_plan(
    plan: SEOfficialEffectsPlan,
    *,
    source_id: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Lower a typed Sweden canonical-effects plan into canonical operations."""
    intent = plan.elaboration
    if intent is None:
        _append_se_official_plan_adjudication(
            adjudications_out,
            plan=plan,
            source_id=source_id,
            kind="se_official_effect_plan_missing_elaboration",
            message="Sweden official effect plan skipped: elaboration missing.",
            rule_id="se_official_effect_plan_missing_elaboration",
            phase="elaboration",
            blocking=True,
        )
        return []
    surface = intent.clause_surface
    sid = source_id or surface.sfs_id
    if not surface.is_amending_act:
        _append_se_official_plan_adjudication(
            adjudications_out,
            plan=plan,
            source_id=sid,
            kind="se_official_non_amending_act_ops_skipped",
            message="Sweden official op lowering skipped non-amending act.",
            rule_id="se_official_non_amending_act_ops_skipped",
            phase="lowering",
            blocking=False,
        )
        return []
    if not surface.amended_act_sfs_id:
        _append_se_official_plan_adjudication(
            adjudications_out,
            plan=plan,
            source_id=sid,
            kind="se_official_effect_plan_unsupported",
            message="Sweden official effect plan skipped: base act missing.",
            rule_id="se_official_effect_plan_missing_base_act",
            phase="lowering",
            blocking=True,
        )
        # The amending act's clause surface names no base act to graft onto —
        # an extraction/coverage frontier (the "vilken lag ändras" target was
        # not recoverable), not a billable replay bug. A blocking adjudication
        # was already recorded above; raise the typed capability gap so the
        # analyze/compile lane types it ``SeOpsStatus.UNSUPPORTED`` (non-scored)
        # instead of an uncaught CRASH.
        raise SeCapabilityGap(
            "se_capability_gap__effect_plan_missing_base_act",
            f"Sweden official act {sid} does not identify a base act "
            f"[{plan.frontier_classification or 'missing_base_act'}]",
        )
    _append_se_official_unsupported_span_residuals(
        adjudications_out,
        clause=surface.enacting_clause,
        source_id=sid,
    )
    _append_se_official_section_without_action_residuals(adjudications_out, plan=plan, source_id=sid)
    _append_se_official_word_substitution_not_lowered(adjudications_out, plan=plan, source_id=sid)
    _append_se_official_unclaimed_payload_adjudications(adjudications_out, plan=plan)

    if not plan.planned_items:
        _append_se_official_plan_adjudication(
            adjudications_out,
            plan=plan,
            source_id=sid,
            kind="se_official_effect_plan_unsupported",
            message="Sweden official effect plan skipped: no planned canonical effects.",
            rule_id="se_official_effect_plan_unsupported",
            phase="lowering",
            blocking=True,
        )
        # The amending act coerced to zero planned canonical effects — the
        # extractor recovered no repeal/renumber/replace/insert/text targets
        # from the enacting clause + payload. A coverage frontier (the act's
        # effect shape is not yet extractable), not a billable replay bug. The
        # blocking adjudication above records it; raise the typed capability gap
        # so the lane types it ``SeOpsStatus.UNSUPPORTED`` (non-scored).
        raise SeCapabilityGap(
            "se_capability_gap__effect_plan_empty",
            f"Sweden official act {sid} has no planned canonical effects "
            f"[{plan.frontier_classification or 'empty_effect_plan_without_targets'}]",
        )

    source = OperationSource(
        statute_id=surface.sfs_id,
        title=surface.title,
        enacted=intent.issued_date,
        effective=surface.effective_date,
        raw_text=surface.enacting_clause,
    )
    ops: list[LegalOperation] = []
    next_sequence = 1
    for item in plan.planned_items:
        planned_ops, next_sequence = _lower_se_official_effect_plan_item(
            plan,
            item,
            source,
            next_sequence,
            adjudications_out=adjudications_out,
        )
        ops.extend(planned_ops)
    return ops


def se_statute_invariant_violation_records(statute: IRStatute) -> list[tree_ops.TreeInvariantViolation]:
    violations = list(_check_se_invariant_records(statute.body))
    for supplement in statute.supplements:
        root_path = (
            ("supplement", supplement.label or ""),
            (str(supplement.kind), supplement.label),
        )
        violations.extend(_check_se_invariant_records(supplement, root_path=root_path))
    return violations


def se_statute_invariant_violations(statute: IRStatute) -> list[str]:
    violations = [f"body:{violation.message}" for violation in _check_se_invariant_records(statute.body)]
    for supplement in statute.supplements:
        for violation in _check_se_invariant_records(supplement):
            violations.append(f"supplement:{supplement.label or ''}:{violation.message}")
    return violations


@dataclass(frozen=True, slots=True)
class SEOfficialActCompilation:
    """Lowered ops plus every residual the effect-plan population produced.

    ``residuals`` is the compilation's own record. Callers that omit
    ``adjudications_out`` still receive the lowering skips here; reconstruction
    must not treat the operation list as the whole planned population.
    """

    operations: tuple[LegalOperation, ...]
    residuals: tuple[CompileAdjudication, ...]
    planned_operation_count: int


def _bound_official_source_id(requested: str, sfs_id: str) -> str:
    if not sfs_id or (requested and requested not in (sfs_id, f"se/{sfs_id}")):
        raise ValueError(f"Swedish official act under {requested} identifies itself as {sfs_id!r}")
    return requested or sfs_id


def _build_se_official_compilation_plan(
    payload: bytes | str | dict[str, Any],
    source_id: str,
    residuals: list[CompileAdjudication],
    *,
    load_official_text: Callable[[str], str | None] | None = None,
    printed_act: SEOfficialActText | None = None,
    require_archived_appendices: bool = False,
) -> SEOfficialEffectsPlan:
    payload_row_diagnostics: list[dict[str, Any]] = []
    act = _coerce_official_act(payload, diagnostics_out=payload_row_diagnostics)
    source_id = _bound_official_source_id(source_id, act.sfs_id)
    _append_se_official_payload_row_adjudications(
        residuals,
        source_id=source_id,
        diagnostics=payload_row_diagnostics,
    )
    _append_se_official_clause_diagnostic_adjudications(
        residuals,
        source_id=source_id,
        diagnostics=_section_renumber_arity_mismatch_diagnostics(
            act.enacting_clause,
            source_id,
        ),
    )
    return _build_se_official_effects_plan(_build_se_official_elaboration(
        act, load_official_text, printed_act, require_archived_appendices,
    ))


def compile_se_official_act_compilation(
    payload: bytes | str | dict[str, Any],
    source_id: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
    *,
    load_official_text: Callable[[str], str | None] | None = None,
) -> SEOfficialActCompilation:
    """Compile official-act ops and retain the effect-plan lowering residuals.

    The optional ``adjudications_out`` sink, when passed, is the same list the
    lowerer appends to, including when lowering raises. A caller that does not
    pass a sink still gets those residuals on the returned compilation.
    """
    residuals = adjudications_out if adjudications_out is not None else []
    plan = _build_se_official_compilation_plan(
        payload, source_id, residuals, load_official_text=load_official_text,
    )
    return _compile_se_official_effects_plan(plan, source_id, residuals)


def _compile_se_official_effects_plan(
    plan: SEOfficialEffectsPlan, source_id: str, residuals: list[CompileAdjudication],
) -> SEOfficialActCompilation:
    ops = _lower_se_official_effects_plan(plan, source_id=source_id, adjudications_out=residuals)
    return SEOfficialActCompilation(
        operations=tuple(ops),
        residuals=tuple(residuals),
        planned_operation_count=plan.planned_operation_count,
    )


def compile_se_official_act_ops(
    payload: bytes | str | dict[str, Any],
    source_id: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Compile a first-pass Sweden amendment op set from official act JSON.

    Supported shape:
    - whole-section replacements named in the enacting clause
    - inserted sections named as `ny paragraf`
    - inserted heading payloads that sit immediately before an inserted section
    - inserted appendices named as `ny bilaga`

    Architectural note:
    this is intentionally narrow. Sweden routes official-act compilation
    through explicit clause-surface, payload-surface, elaboration, and
    canonical-effects plan waists before lowering to canonical execution
    artifacts. Lowering residuals are retained by
    :func:`compile_se_official_act_compilation` even when this wrapper's
    caller does not pass ``adjudications_out``.
    """
    return list(
        compile_se_official_act_compilation(
            payload,
            source_id=source_id,
            adjudications_out=adjudications_out,
        ).operations
    )


def materialize_se_statute_as_of(statute: IRStatute, as_of: str) -> IRStatute:
    """Materialize the Sweden current-text surface through the core waist."""
    return materialize_ir_statute_as_of(statute, as_of)


def _se_label_sort_key(label: str | None) -> tuple[int, str, int]:
    normalized = _label_norm(label or "")
    match = re.fullmatch(r"(\d+)([a-z]*)", normalized, flags=re.IGNORECASE)
    if match:
        return (int(match.group(1)), match.group(2).lower(), 0)
    return (10**9, normalized.lower(), 0)


def se_section_text_map(statute: IRStatute) -> dict[str, str]:
    label_map: dict[str, str] = {}

    def _full_text(node: IRNode) -> str:
        parts: list[str] = []
        if node.text:
            parts.append(node.text)
        for child in node.children:
            child_text = _full_text(child)
            if child_text:
                parts.append(child_text)
        return " ".join(parts)

    def _walk(node: IRNode) -> None:
        if node.kind is IRNodeKind.SECTION and node.label:
            label_map[_label_norm(node.label)] = _full_text(node)
        for child in node.children:
            _walk(child)

    _walk(statute.body)
    for schedule in statute.supplements:
        _walk(schedule)
    return label_map


def se_appendix_text_map(statute: IRStatute) -> dict[str, str]:
    def _full_text(node: IRNode) -> str:
        parts: list[str] = []
        if node.text:
            parts.append(node.text)
        for child in node.children:
            child_text = _full_text(child)
            if child_text:
                parts.append(child_text)
        return " ".join(parts)

    return {
        _label_norm(schedule.label or ""): _full_text(schedule)
        for schedule in statute.supplements
        if schedule.kind is IRNodeKind.APPENDIX and schedule.label
    }


def se_heading_before_section_map(statute: IRStatute) -> dict[str, str]:
    headings: dict[str, str] = {}

    def _walk(node: IRNode) -> None:
        last_heading = ""
        for child in node.children:
            if child.kind is IRNodeKind.HEADING:
                last_heading = _normalize_space(child.text)
                continue
            if child.kind is IRNodeKind.SECTION and child.label and last_heading:
                headings[_label_norm(child.label)] = last_heading
            _walk(child)

    _walk(statute.body)
    return headings


# Raw-amendment-source context for the byte-span SourceAnchor program (task
# #92, mirroring the Estonia pilot at estonia/peg.py and the Norway arm at
# norway/grafter.py). The raw official-act JSON bytes are in scope only at the
# top entry ``parse_se_amendment_ops``. The top entry publishes the raw artifact
# in this ContextVar for the duration of one act's compile; the uniform
# provenance post-pass (:func:`mint_se_source_anchors`) reads it and mints a TRUE
# SourceAnchor for every op whose recorded clause text (``source.raw_text``) is a
# single verbatim, unique byte run of the raw artifact. When it is not (e.g. the
# canonical compile artifact is ``json.dumps(act).encode()`` with the default
# ``ensure_ascii=True``, so Swedish non-ASCII in the enacting clause — ``ö`` ->
# ``ö``, ``§`` -> ``§`` — is escaped and the clause is therefore NOT a
# verbatim UTF-8 byte substring), ``compute_source_anchor`` returns None and the
# anchor is honestly left absent — never fabricated. See
# tests/test_se_source_anchor.py for the measured reachability and the proof that
# every absence is justified (the clause is genuinely not a unique verbatim run
# of these bytes), so the post-pass is fail-loud, not defective.
_SE_RAW_SOURCE_CTX: "contextvars.ContextVar[tuple[str, bytes] | None]" = contextvars.ContextVar(
    "se_raw_source_ctx", default=None
)


def set_se_raw_source_context(
    source_artifact_id: str, raw_bytes: bytes
) -> "contextvars.Token[tuple[str, bytes] | None]":
    """Publish the raw act artifact for SourceAnchor minting in this compile.

    Returns a token the caller MUST pass to :func:`reset_se_raw_source_context`
    in a ``finally`` so the context never leaks across acts.
    """
    return _SE_RAW_SOURCE_CTX.set((source_artifact_id, raw_bytes))


def reset_se_raw_source_context(
    token: "contextvars.Token[tuple[str, bytes] | None]",
) -> None:
    """Clear the raw-source context published by :func:`set_se_raw_source_context`."""
    _SE_RAW_SOURCE_CTX.reset(token)


def mint_se_source_anchors(ops: list[LegalOperation]) -> list[LegalOperation]:
    """Stamp a TRUE byte-span :class:`SourceAnchor` on every anchorable op.

    Final, uniform post-pass over the WHOLE emitted op stream (every mint path),
    run by :func:`parse_se_amendment_ops` once the raw act artifact has been
    published in the compile context (see :func:`set_se_raw_source_context`).

    For each op that already carries an ``OperationSource`` but no anchor, the
    op's recorded clause text (``source.raw_text`` — falling back to the op's
    ``raw_text``) is located in the raw artifact bytes via
    :func:`lawvm.core.provenance.compute_source_anchor`. The anchor is built on
    that EXACT recorded clause string, so a verifier re-slicing the raw bytes at
    the anchor span gets back precisely the clause text. When the clause is not a
    single verbatim, unique byte run of the artifact, ``compute_source_anchor``
    returns ``None`` and the anchor is honestly left absent — never fabricated.

    Additive metadata only: it touches solely ``source.source_anchor`` and never
    an apply-authoritative field, so SE replay output is byte-identical
    (AGENTS.md §0 grounding-neutral). Idempotent: an op that already carries an
    anchor is left untouched. A no-op when no raw artifact is in context.
    """
    raw_ctx = _SE_RAW_SOURCE_CTX.get()
    if raw_ctx is None or not ops:
        return ops
    artifact_id, raw_bytes = raw_ctx
    anchored: list[LegalOperation] = []
    for op in ops:
        src = op.source
        if src is None or src.source_anchor is not None:
            anchored.append(op)
            continue
        clause = src.raw_text or op.raw_text or ""
        anchor = (
            compute_source_anchor(
                source_artifact_id=artifact_id,
                raw_bytes=raw_bytes,
                clause_text=clause,
            )
            if clause
            else None
        )
        if anchor is None:
            anchored.append(op)
            continue
        anchored.append(replace(op, source=replace(src, source_anchor=anchor)))
    return anchored


def se_utf8_anchor_artifact(json_bytes: bytes, source_id: str) -> tuple[str, bytes]:
    """Derive the UTF-8 anchor artifact + its id from the canonical act JSON bytes.

    The byte-span ``SourceAnchor`` program  anchors per-op clause text
    against a UTF-8 serialization of the act, NOT the canonical compile artifact.
    The canonical artifact is ``json.dumps(act).encode()`` with the default
    ``ensure_ascii=True`` (the SE sampler/compile path both build it that way);
    its Swedish non-ASCII (``ö``/``ä``/``å``/``§``) is ``\\uXXXX``-escaped, so a
    clause is not a verbatim UTF-8 byte run and ``compute_source_anchor``
    correctly returns ``None`` (the recorded BLOCKED verdict, task #92).

    This helper re-parses those SAME canonical bytes and re-serializes them with
    ``ensure_ascii=False`` to UTF-8 — a DISTINCT anchor artifact, logically equal
    to the act, in which a verbatim Swedish clause IS a contiguous UTF-8 byte run.
    The canonical ``json_bytes`` are NOT mutated and still feed
    ``compile_se_official_act_ops`` unchanged (so hashes/determinism/cert roots
    are byte-identical). The returned id tags the anchor as deriving from this
    UTF-8 source (``…#utf8`` suffix), keeping it distinct from the canonical
    artifact id.

    The SFS number in the document binds the id on the returned bytes.
    """
    act = _coerce_document(json_bytes)
    source_id = _bound_official_source_id(source_id, str(act.get("sfs_id") or ""))
    utf8_bytes = json.dumps(act, ensure_ascii=False).encode("utf-8")
    return f"{source_id}#utf8", utf8_bytes


def parse_se_amendment_ops(json_bytes: bytes, source_id: str) -> list[LegalOperation]:
    """Compile first-pass Sweden ops from archived official act JSON."""
    # Publish a UTF-8 anchor artifact (DISTINCT from the canonical compile bytes)
    # so the final anchor pass (:func:`mint_se_source_anchors`, applied to the
    # assembled op stream below) can mint a TRUE byte-span SourceAnchor for every
    # op whose recorded clause text is a verbatim, unique byte run of the UTF-8
    # act bytes . The canonical ``json_bytes`` are passed UNCHANGED to
    # ``compile_se_official_act_ops`` — only the anchor source is re-serialized
    # UTF-8, sidestepping the JSON-ASCII-escaping blocker without touching any
    # canonical artifact byte / hash / cert root. The token is reset in the
    # finally below so the context never leaks across acts or to other frontends.
    anchor_artifact_id, anchor_bytes = se_utf8_anchor_artifact(json_bytes, source_id)
    _raw_source_token = set_se_raw_source_context(anchor_artifact_id, anchor_bytes)
    try:
        ops = compile_se_official_act_ops(json_bytes, source_id=source_id)
        # Final uniform byte-span anchor pass over the WHOLE op stream (every
        # mint path), while the UTF-8 anchor artifact is still published.
        return mint_se_source_anchors(ops)
    finally:
        reset_se_raw_source_context(_raw_source_token)


def _find_se_section_parent_path(body: IRNode, section_label: str) -> tuple[tuple[str, str], ...]:
    target_key = _se_label_sort_key(section_label)
    candidates: list[tuple[tuple[tuple[str, str], ...], tuple[int, str, int]]] = []

    def _walk(node: IRNode, path: tuple[tuple[str, str], ...]) -> None:
        section_labels = [
            _label_norm(child.label or "") for child in node.children if child.kind is IRNodeKind.SECTION and child.label
        ]
        if section_labels:
            lower = [label for label in section_labels if _se_label_sort_key(label) < target_key]
            upper = [label for label in section_labels if _se_label_sort_key(label) > target_key]
            score = (
                _se_label_sort_key(lower[-1]) if lower else (-1, "", 0),
                _se_label_sort_key(upper[0]) if upper else (10**9, "", 0),
            )
            candidates.append((path, score[0]))
        for child in node.children:
            if child.kind in {IRNodeKind.BODY, IRNodeKind.CHAPTER, IRNodeKind.PART}:
                child_path = path
                if child.kind is not IRNodeKind.BODY and child.label:
                    child_path = path + ((str(child.kind), child.label),)
                _walk(child, child_path)

    _walk(body, ())
    if not candidates:
        return ()
    candidates.sort(key=lambda item: item[1], reverse=True)
    return candidates[0][0]


@dataclass(frozen=True, slots=True)
class _SESectionPlacement:
    parent_path: tree_ops.Path
    parent: IRNode
    section_index: int | None

    @property
    def section(self) -> IRNode | None:
        return self.parent.children[self.section_index] if self.section_index is not None else None

    @property
    def preceding_heading(self) -> IRNode | None:
        if self.section_index:
            previous = self.parent.children[self.section_index - 1]
            if previous.kind is IRNodeKind.HEADING:
                return previous
        return None


def _bind_se_section_placement(body: IRNode, target: LegalAddress) -> _SESectionPlacement:
    """Bind a named container or an unscoped citation with one existing anchor."""
    if target.root is not None or target.ordinals or not target.leaf_label():
        raise tree_ops.MissingPathError(f"Unsupported Sweden section coordinate {target}")
    scope = target.path[:-1]
    if scope:
        if any(kind not in {"part", "chapter"} or not label for kind, label in scope):
            raise tree_ops.MissingPathError(f"Unsupported Sweden section scope {target}")
        paths = [
            path for path in tree_ops.find_all(body, *scope[-1])
            if path[-len(scope):] == scope
        ]
        if not paths:
            raise tree_ops.MissingPathError(f"No container for Sweden section {target}")
        if len(paths) != 1:
            raise tree_ops.AmbiguousLookupError(f"Several containers for Sweden section {target}")
        (parent_path,) = paths
        if parent_path != scope:
            raise tree_ops.MissingPathError(f"Unstated enclosing container for Sweden section {target}")
    else:
        section_path = tree_ops.find_unique(body, "section", target.leaf_label())
        if section_path is None:
            raise tree_ops.MissingPathError(f"No anchor for Sweden section {target}")
        parent_path = section_path[:-1]
    parent = tree_ops.resolve_unique_raw_occurrence(body, parent_path)
    indexes = [
        index for index, child in enumerate(parent.children)
        if child.kind is IRNodeKind.SECTION and _label_norm(child.label or "") == _label_norm(target.leaf_label())
    ]
    if len(indexes) > 1:
        raise tree_ops.AmbiguousLookupError(f"Several anchors for Sweden section {target}")
    return _SESectionPlacement(parent_path, parent, indexes[0] if indexes else None)


def _insert_se_appendix_sorted(supplements: list[IRNode], appendix: IRNode) -> list[IRNode]:
    target_key = _se_label_sort_key(appendix.label or "")
    out: list[IRNode] = []
    inserted = False
    for supplement in supplements:
        if not inserted and supplement.kind is IRNodeKind.APPENDIX and _se_label_sort_key(supplement.label or "") > target_key:
            out.append(appendix)
            inserted = True
        out.append(supplement)
    if not inserted:
        out.append(appendix)
    return out


def _is_expected_se_invariant_tolerance(violation: tree_ops.TreeInvariantViolation) -> bool:
    return (
        violation.kind == "unexpected_child_kind"
        and (
            (violation.parent_kind == "body" and violation.child_kind == "heading")
            or (violation.parent_kind == "subsection" and violation.child_kind == "item")
            or (violation.parent_kind == "appendix" and violation.child_kind == "subsection")
        )
    )


def _check_se_invariant_records(
    node: IRNode,
    *,
    root_path: tree_ops.InvariantPath | None = None,
) -> list[tree_ops.TreeInvariantViolation]:
    return [
        violation
        for violation in tree_ops.iter_tree_invariant_violations(node, root_path=root_path)
        if not _is_expected_se_invariant_tolerance(violation)
    ]


def _check_se_invariants(node: IRNode) -> list[str]:
    return [violation.message for violation in _check_se_invariant_records(node)]


def _se_invariant_record_dicts(violations: list[tree_ops.TreeInvariantViolation]) -> list[dict[str, WireValue]]:
    return [violation.to_dict() for violation in violations]


def _clone_se_node_with_label(node: IRNode, label: str) -> IRNode:
    return IRNode(
        kind=node.kind,
        label=label,
        text=node.text,
        attrs=dict(node.attrs),
        children=tuple(node.children),
    )


def _append_se_replay_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    kind: str,
    message: str,
    op: LegalOperation,
    detail: dict[str, object] | None = None,
) -> None:
    if adjudications_out is None:
        return
    normalized_detail = dict(detail or {})
    action_value = normalized_detail.get("action")
    if isinstance(action_value, StructuralAction):
        normalized_detail["action"] = action_value.value
    normalized_detail = diagnostic_detail(
        rule_id=kind,
        phase="replay",
        family="unsupported_or_unresolved_action",
        blocking=True,
        detail=normalized_detail,
    )
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=message,
            source_statute=op.source.statute_id if op.source else "",
            op_id=op.op_id,
            blocking=True,
            phase="replay",
            detail=normalized_detail,
        )
    )


def se_ordering_profile() -> OrderingProfile:
    """The SE jurisdiction ordering profile fed to the unified kernel.

    Wave 0 (``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.2 / §4): SE's
    ordering is sequence-only with same-moment cross-act detection delegated to
    the shared ``cross_act_same_moment`` detector. The profile encodes exactly
    that prior contract so ``order_ops`` reproduces the old direct-detector path
    byte-for-byte:

    - ``finder_kind_prefix="se"`` — the prefix the direct call used.
    - ``incompatible_payload_predicate=None`` — the detector's *default*
      conservative predicate (SE carries no jurisdiction-specific predicate).
    - ``temporal_key=default_temporal_key`` (implicit) — sequence-identity, so
      the temporal sort is input order (SE has no commencement dating lane).
    - ``lex_posterior=False`` (implicit) — SE's tiebreak is ``op.sequence``.
    - no ``precedence_claims`` — SE has no validated precedence-rule registry.
    - ``prospective_gate`` / ``renumber_vacate`` unset — later-wave hooks.
    """
    return OrderingProfile(finder_kind_prefix="se")


# ── EV-05 execution-authorization: SE proof minting + resolver ────────────────
#
# The genuine authority for an SE state-mutating op is its AFFECTING ACT — the
# official SFS amending act whose planned effects directed the change. SE stamps
# that act's identity onto every lowered op as ``op.source.statute_id`` (the
# affecting act's ``surface.sfs_id``, set at the op-construction site in
# ``_lower_se_official_effect_plan_item`` / ``_build_se_official_ops``). When an
# op carries that real affecting-act id it has a GENUINELY KNOWN authority, so
# ``_mint_se_execution_authorization`` projects it into a typed
# :class:`ExecutionAuthorization` proof whose ``authorization_rule_id`` names the
# concrete act (``se_affecting_act:<statute_id>``). The SE resolver
# (:func:`_se_execution_authorization`) prefers a proof already minted onto the
# op's carrier and otherwise mints one HERE from the op's source identity, so SE
# need not re-stamp every upstream op-construction site (byte-identity-safe). An
# op with NO affecting-act identity (``op.source`` is ``None`` / blank
# ``statute_id``) has UNKNOWN authority — no proof is fabricated, so the EV-05
# observe gate fires honestly on it (the real unauthorized residue).

#: The SE execution-authorization rule family stamped into a minted proof's
#: ``detail``. The actual ``authorization_rule_id`` appends the affecting act id,
#: so the proof points at the concrete authorizing act
#: (``se_affecting_act:<statute>``).
_SE_EXECUTION_AUTHORIZATION_RULE = "se_affecting_act_authorizes_apply"


def _mint_se_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """Mint a typed ``ExecutionAuthorization`` from an SE op's affecting-act identity.

    The authority an SE op carries is its source affecting act: the official SFS
    act whose planned effects directed this change is what authorizes the apply.
    When the op carries a real ``op.source.statute_id`` (the affecting act id),
    that is a GENUINELY KNOWN authority, so we mint a replay-authorized proof
    whose ``authorization_rule_id`` names the concrete act
    (``se_affecting_act:<statute_id>``) and whose ``detail`` records the witness
    rule (read-as-witness only — §2.10). When the op carries no affecting-act
    identity (no ``source`` / blank ``statute_id``), the authority is UNKNOWN: we
    return ``None`` and never fabricate a proof, so the EV-05 gate honestly
    witnesses that op as unauthorized.

    The proof is replay-authorized (``executable``/``effect_execution_authorization`` both
    ``True``) because the affecting act IS the apply authority for SE's replay
    lane — SE's apply is the act executing its own directed changes. This is the
    honest SE footing, not a blanket pass: the gate still fires on every op whose
    authorizing act is not identified.
    """
    source = op.source
    statute_id = (source.statute_id if source is not None else "") or ""
    if not statute_id:
        return None
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id=f"se_affecting_act:{statute_id}",
        owner_phase="apply",
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        safe_default="execute_only_after_affecting_act_identity_is_known",
        required_proofs=(),
        forbidden_shortcuts=(
            "treat_op_existence_as_replay_authority_without_affecting_act",
        ),
        detail={
            "rule_family": _SE_EXECUTION_AUTHORIZATION_RULE,
            "affecting_act": statute_id,
            "witness_rule_id": op.witness_rule_id or "",
            "owner": "sweden/grafter:_mint_se_execution_authorization",
        },
    )


def _se_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """SE ``authorization_resolver``: read a minted proof, else mint from source.

    Prefers an ``ExecutionAuthorization`` already minted onto the op's
    ``execution_authorization`` carrier (the generic
    ``core/apply_seam.read_op_execution_authorization`` path); if the op carries
    none, mints one from its affecting-act identity via
    :func:`_mint_se_execution_authorization`. Returns ``None`` only when the op's
    authority is genuinely unknown (no affecting act) — the honest EV-05 residue.
    """
    if op.execution_authorization is not None:
        return op.execution_authorization
    return _mint_se_execution_authorization(op)


def apply_se_ops(
    statute: IRStatute,
    ops: list[LegalOperation],
    adjudications_out: list[CompileAdjudication] | None = None,
    seam_observations_out: list[Finding] | None = None,
    *,
    write_receipts_out: list[WriteReceipt] | None = None,
) -> IRStatute:
    """Apply the currently supported Sweden op subset to an IRStatute."""
    # Unified ordering kernel (Wave 0). ``order_ops`` composes the temporal +
    # same-moment + sequence algebra and returns the ordered ops plus the
    # same-moment cross-act conflict findings. For SE's profile (sequence-only,
    # default predicate, no claims, no lex-posterior, hooks unset) the ordered
    # list is byte-identical to the input order when no conflict exists, proven
    # by the parallel-run equality gate in
    # ``tests/test_se_order_ops_parallel_run.py``.
    #
    # SE has no validated precedence-rule registry yet, so every detected
    # conflict is blocking and every participant is withheld with a per-op
    # conserved rejection receipt.
    ordered = order_ops(ops, se_ordering_profile())
    if adjudications_out is not None:
        adjudications_out.extend(ordered.findings)
    ops = list(ordered.ops)

    body = statute.body
    supplements = list(statute.supplements)
    applied_op_count = 0
    inserted_anchors: dict[tuple[str, str | None, LegalAddress], IRNode] = {}
    # §2.9 per-op mutation-boundary observation: the seam (``core/apply_seam
    # .apply_op``) is the UNIVERSAL always-on LS-01 observer — it runs the core
    # ``audit_op_mutation_boundary`` on every landed write and routes the witness
    # to ``AppliedOp.observations`` (``boundary_mode="off"``). The retired in-fold
    # probe is gone; ``apply_se_ops`` now DRAINS that observation into the same
    # env-gated ``se_replay_mutation_boundary_per_op_violation_observed``
    # adjudication in the seam loop below (default-off → byte-stable bench output).

    # ── SE materializer (Wave 2, design §3.1/§3.5). ──────────────────────────
    # The per-op tree dispatch — SE's section heading / RENUMBER / REPEAL /
    # TEXT_REPLACE / REPLACE / INSERT apply plus the appendix (``supplements``)
    # lane — IS the SE :class:`Materializer`. The dispatch body below is the
    # verbatim prior inline fold body (no semantic change): every prior
    # ``continue`` is now a bare ``return`` and the env-gated probe moved into a
    # ``finally``. The closures it captures (``adjudications_out``, the
    # ``supplements`` list, ``applied_op_count``) are unchanged.
    #
    # SE-SPECIFIC vs SEAM-OWNED. The ``supplements`` (appendix) lane mutates a
    # list that is NOT the ``IRNode`` body the seam threads, so the seam's
    # identity-based ``applied`` derivation (``new_state is not base_state``)
    # cannot see an appendix mutation. The materializer therefore signals
    # ``applied`` EXPLICITLY via the ``_se_op_applied`` flag (set at exactly the
    # sites the prior fold did ``applied_op_count += 1``), and that same flag
    # increments ``applied_op_count`` — preserving SE's metadata accounting
    # byte-for-byte. The seam owns the receipt/coverage outputs (disabled on the
    # bare fold) and the boundary gate (``off`` here; SE keeps its own probe).
    _se_op_applied = False

    def _se_materialize_one(
        before_body: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        nonlocal body, supplements, applied_op_count, _se_op_applied
        body = before_body
        before_supplements = tuple(supplements)
        _se_op_applied = False

        # §2.9 per-op mutation-boundary observation is RETIRED from the
        # materializer: the seam observer runs the core audit on the landed write
        # and the seam loop below drains the witness into the env-gated
        # adjudication (no per-op snapshot needed here — the seam holds the
        # before/after pair).

        def _mark_applied() -> None:
            nonlocal applied_op_count, _se_op_applied
            applied_op_count += 1
            _se_op_applied = True

        def _dispatch_supplements() -> None:
            """Resolve + apply one ``supplements``-rooted op (SE bilaga/appendix).

            Verbatim lift of the former inline ``leaf_kind == "appendix"`` branch
            (§5.3 / §7 delta #6): the compartment is now selected off the address
            ``root`` (``_dispatch`` routes here when ``root_kind() ==
            "supplements"``), so this is the ``supplements``-root resolution lane —
            REPEAL/REPLACE/INSERT-in-annex applied uniformly against the
            ``supplements`` list. The label match (``_label_norm``), the sorted
            insert (``_insert_se_appendix_sorted``), and every adjudication kind
            are byte-identical to the retired branch."""
            nonlocal supplements

            appendix_label = _label_norm(op.target.leaf_label())
            matches = [
                index for index, supplement in enumerate(supplements)
                if supplement.kind is IRNodeKind.APPENDIX and _label_norm(supplement.label or "") == appendix_label
            ]
            if len(matches) > 1:
                _refuse_placement("se_replay_target_ambiguous", "Sweden appendix placement is ambiguous.")
                return
            existing_index = matches[0] if matches else None
            if op.action is StructuralAction.REPEAL:
                if existing_index is None:
                    _append_se_replay_adjudication(
                        adjudications_out,
                        kind="se_replay_target_not_found",
                        message="Sweden appendix repeal replay skipped: target not found.",
                        op=op,
                        detail={"action": op.action, "target": appendix_label},
                    )
                    return
                supplements.pop(existing_index)
                _mark_applied()
                return
            if (
                op.payload is None or op.payload.kind is not IRNodeKind.APPENDIX
                or _label_norm(op.payload.label or "") != appendix_label
            ):
                _append_se_replay_adjudication(
                    adjudications_out,
                    kind="se_replay_payload_missing",
                    message="Sweden appendix replay requires payload for the named appendix.",
                    op=op,
                    detail={"action": op.action, "target": appendix_label},
                )
                return
            if op.action is StructuralAction.REPLACE:
                if existing_index is None:
                    _append_se_replay_adjudication(
                        adjudications_out,
                        kind="se_replay_target_not_found",
                        message="Sweden appendix replace replay skipped: target not found.",
                        op=op,
                        detail={"action": op.action, "target": appendix_label},
                    )
                    return
                supplements[existing_index] = op.payload
                _mark_applied()
                return
            if op.action is StructuralAction.INSERT:
                if existing_index is not None:
                    _append_se_replay_adjudication(
                        adjudications_out,
                        kind="se_replay_unsupported_action",
                        message="Sweden appendix insert replay skipped: appendix already exists.",
                        op=op,
                        detail={"action": op.action, "target": appendix_label},
                    )
                    return
                supplements = _insert_se_appendix_sorted(supplements, op.payload)
                _mark_applied()
                return
            _append_se_replay_adjudication(
                adjudications_out,
                kind="se_replay_unsupported_action",
                message="Sweden appendix replay skipped: unsupported action.",
                op=op,
                detail={"action": op.action, "target": appendix_label},
            )

        def _dispatch() -> None:
            """Run one op's tree dispatch (mutating the closure ``body`` /
            ``supplements``). Verbatim lift of the prior inline per-op fold body;
            each prior ``continue`` is now a bare ``return`` and each prior
            ``applied_op_count += 1`` is mirrored by ``_mark_applied()`` (which
            both increments the count and sets the per-op landed flag the
            materializer returns). The ``continue`` → ``return`` rewrite is
            purely control-flow; the mutation semantics are byte-identical."""
            nonlocal body, supplements, applied_op_count, _se_op_applied

            root = op.target.root_kind()
            if any(address.ordinals for address in (op.target, op.anchor, op.destination) if address is not None):
                _refuse_placement("se_replay_target_not_found", "Sweden replay cannot resolve an ordinal address.")
                return
            if (
                root not in {None, "supplements"}
                or any(address.root is not None for address in (op.anchor, op.destination) if address is not None)
            ):
                _refuse_placement(
                    "se_replay_unsupported_target_kind", "Sweden replay cannot place this operation in its named compartment.",
                )
                return
            if root == "supplements":
                if (
                    op.target.depth() != 1 or op.target.leaf_kind() != "appendix"
                    or not op.target.leaf_label() or op.target.special is not None
                ):
                    _refuse_placement(
                        "se_replay_unsupported_target_kind", "Sweden supplements replay requires a whole named appendix.",
                    )
                    return
                _dispatch_supplements()
                return
            leaf_kind = op.target.leaf_kind()
            if leaf_kind == "section":
                if op.target.special is FacetKind.HEADING:
                    _dispatch_heading()
                    return
                if len(op.target.path) > 1 and op.action in {StructuralAction.INSERT, StructuralAction.REPEAL}:
                    _dispatch_scoped_section()
                    return
                if op.action is StructuralAction.RENUMBER:
                    section_label = op.target.leaf_label()
                    destination_label = _label_norm(op.destination.leaf_label() if op.destination is not None else "")
                    if not destination_label:
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind="se_replay_destination_missing",
                            message="Sweden renumber replay skipped: destination not provided.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    section_path, source_ambiguous = _lookup_se_section(body, section_label)
                    if source_ambiguous:
                        _reject_se_ambiguous_section(
                            adjudications_out,
                            op,
                            label=section_label,
                            message="Sweden renumber replay skipped: source section label is ambiguous.",
                        )
                        return
                    if section_path is None:
                        # θ: (RENUMBER, target_absent) — table-sourced Reject.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.RENUMBER, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden renumber replay skipped: source section not found.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    destination_path, destination_ambiguous = _lookup_se_section(body, destination_label)
                    if destination_ambiguous:
                        _reject_se_ambiguous_section(
                            adjudications_out,
                            op,
                            label=destination_label,
                            message="Sweden renumber replay skipped: destination section label is ambiguous.",
                        )
                        return
                    if destination_path is not None:
                        # θ: (RENUMBER, dest_occupied) — table-sourced Reject (SE
                        # is the strict counterpoint to NO's remove-occupant
                        # recovery for this cell).
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.RENUMBER, FailureClass.DEST_OCCUPIED
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden renumber replay skipped: destination already exists.",
                            op=op,
                            detail={"action": op.action, "target": section_label, "destination": destination_label},
                        )
                        return
                    existing = tree_ops.resolve(body, section_path)
                    if existing is None:
                        # θ: (RENUMBER, target_absent) — the source resolved a
                        # path but the node is gone; same strict Reject cell.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.RENUMBER, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden renumber replay skipped: source section could not be resolved.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    moved = _clone_se_node_with_label(existing, destination_label)
                    body = tree_ops.remove_at(body, section_path)
                    parent_path = _find_se_section_parent_path(body, destination_label)
                    body = tree_ops.insert_sorted(body, list(parent_path), moved, sort_key_fn=_se_label_sort_key)
                    _mark_applied()
                    return
                if op.action is StructuralAction.REPEAL:
                    section_label = op.target.leaf_label()
                    section_path, section_ambiguous = _lookup_se_section(body, section_label)
                    if section_ambiguous:
                        _reject_se_ambiguous_section(
                            adjudications_out,
                            op,
                            label=section_label,
                            message="Sweden section repeal skipped: target label is ambiguous.",
                        )
                        return
                    if section_path is None:
                        # θ: (REPEAL, target_absent) — table-sourced Reject.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.REPEAL, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section repeal skipped: target not found.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    body = tree_ops.remove_at(body, section_path)
                    _mark_applied()
                    return
                if is_text_patch_replace(op):
                    section_label = op.target.leaf_label()
                    section_path, section_ambiguous = _lookup_se_section(body, section_label)
                    if section_ambiguous:
                        _reject_se_ambiguous_section(
                            adjudications_out,
                            op,
                            label=section_label,
                            message="Sweden section text replacement skipped: target label is ambiguous.",
                        )
                        return
                    if section_path is None:
                        # θ: (TEXT_REPLACE, target_absent) — table-sourced Reject.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.TEXT_PATCH, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section text replacement skipped: target not found.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    patch = op.text_patch
                    if patch is None:
                        # θ: (TEXT_REPLACE, payload_missing) — table-sourced Reject.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.TEXT_PATCH, FailureClass.PAYLOAD_MISSING
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section text replacement skipped: structured text_patch missing.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    old_text = _normalize_space(patch.selector.match_text)
                    new_text = _normalize_space(patch.replacement or "")
                    if not old_text and op.payload is not None:
                        old_text = _normalize_space(str(op.payload.attrs.get("old_text") or ""))
                    if not new_text and op.payload is not None:
                        new_text = _normalize_space(op.payload.text or "")
                    if not old_text or not new_text:
                        # θ: (TEXT_REPLACE, payload_missing) — the patch resolved
                        # but lacks old/new text; same strict Reject cell.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.TEXT_PATCH, FailureClass.PAYLOAD_MISSING
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section text replacement skipped: old or new text missing.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    section_node = tree_ops.resolve(body, section_path)
                    if section_node is None:
                        # θ: (TEXT_REPLACE, target_absent) — resolved a path but
                        # the node is gone; same strict Reject cell.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.TEXT_PATCH, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section text replacement skipped: source section could not be resolved.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    # The resolved section node is the whole write. Admitted
                    # occurrences are selected inside that node only; a sibling
                    # copy of the phrase is outside the target and is not read.
                    replaced_section, replace_status = _replace_se_text_in_node(
                        section_node,
                        old_text,
                        new_text,
                        selector=patch.selector,
                    )
                    if replace_status == "selection_mismatch":
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind="se_replay_text_replace_selection_mismatch",
                            message=(
                                "Sweden section text replacement skipped: live match "
                                "count is not the admitted occurrence selection."
                            ),
                            op=op,
                            detail={
                                "action": op.action.value,
                                "target": section_label,
                                "old_text": old_text,
                                "new_text": new_text,
                                "occurrence": patch.selector.occurrence,
                                "end_occurrence": patch.selector.end_occurrence,
                                "occurrence_mode": patch.selector.occurrence_mode,
                                "selection": patch.selector.selection.value if patch.selector.selection is not None else None,
                                "end_match_text": patch.selector.end_match_text,
                            },
                        )
                        return
                    if replace_status != "replaced":
                        # θ: (TEXT_REPLACE, selector_no_match) — the selector
                        # found no match; table-sourced Reject.
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.TEXT_PATCH, FailureClass.SELECTOR_NO_MATCH
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section text replacement skipped: old text not found in target subtree.",
                            op=op,
                            detail={
                                "action": op.action.value,
                                "target": section_label,
                                "old_text": old_text,
                                "new_text": new_text,
                            },
                        )
                        return
                    body = tree_ops.replace_at(body, section_path, replaced_section)
                    _mark_applied()
                    return
                if op.payload is None or op.payload.kind is not IRNodeKind.SECTION:
                    # θ: payload_missing on a section op — SE rejects strictly.
                    # The table declares this code for both REPLACE and INSERT
                    # (SE's payload_missing code is uniform); the guard runs
                    # before the action split, so the canonical REPLACE cell is
                    # the source of the code.
                    disposition = SE_TOTALIZATION_TABLE.lookup(
                        StructuralAction.REPLACE, FailureClass.PAYLOAD_MISSING
                    )
                    assert isinstance(disposition, Reject)
                    _append_se_replay_adjudication(
                        adjudications_out,
                        kind=disposition.code,
                        message="Sweden section replay skipped: payload missing or wrong kind.",
                        op=op,
                        detail={"action": op.action, "target": op.target.leaf_label()},
                    )
                    return
                section_label = op.target.leaf_label()
                section_path, section_ambiguous = _lookup_se_section(body, section_label)
                if section_ambiguous:
                    _reject_se_ambiguous_section(
                        adjudications_out,
                        op,
                        label=section_label,
                        message="Sweden section replay skipped: target label is ambiguous.",
                    )
                    return
                if op.action is StructuralAction.REPLACE:
                    if section_path is None:
                        # θ: (REPLACE, target_absent) — SE rejects strictly (the
                        # counterpoint to NO's REPLACE→INSERT recovery cell).
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.REPLACE, FailureClass.TARGET_ABSENT
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section replace skipped: target not found.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    body = tree_ops.replace_at(body, section_path, op.payload)
                    _mark_applied()
                    return
                if op.action is StructuralAction.INSERT:
                    if section_path is not None:
                        # θ: (INSERT, target_occupied) — SE refuses the occupied
                        # INSERT (the counterpoint to NO's INSERT→REPLACE cell).
                        disposition = SE_TOTALIZATION_TABLE.lookup(
                            StructuralAction.INSERT, FailureClass.TARGET_OCCUPIED
                        )
                        assert isinstance(disposition, Reject)
                        _append_se_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message="Sweden section insert replay skipped: section already exists.",
                            op=op,
                            detail={"action": op.action, "target": section_label},
                        )
                        return
                    parent_path = _find_se_section_parent_path(body, section_label)
                    body = tree_ops.insert_sorted(body, list(parent_path), op.payload, sort_key_fn=_se_label_sort_key)
                    _mark_applied()
                    return
                _append_se_replay_adjudication(
                    adjudications_out,
                    kind="se_replay_unsupported_action",
                    message="Sweden section replay skipped: unsupported action.",
                    op=op,
                    detail={"action": op.action, "target": section_label},
                )
                return
            _append_se_replay_adjudication(
                adjudications_out,
                kind="se_replay_unsupported_target_kind",
                message="Sweden replay skipped: unsupported target kind.",
                op=op,
                detail={"target_kind": leaf_kind, "target": op.target.leaf_label(), "action": op.action},
            )

        def _refuse_placement(kind: str, reason: str) -> None:
            _append_se_replay_adjudication(
                adjudications_out, kind=kind, message=reason, op=op,
                detail={
                    "action": op.action, "target": op.target.leaf_label(),
                    "target_path": str(op.target), "clause_text": (op.source.raw_text if op.source else "")[:400],
                },
            )

        def _placement() -> _SESectionPlacement | None:
            try:
                return _bind_se_section_placement(body, op.target)
            except tree_ops.AmbiguousLookupError:
                _refuse_placement("se_replay_target_ambiguous", "Sweden section or heading placement is ambiguous.")
            except tree_ops.MissingPathError:
                _refuse_placement("se_replay_target_not_found", "Sweden section or heading placement could not be found.")
            return None

        def _dispatch_heading() -> None:
            nonlocal body
            is_insert = op.action is StructuralAction.INSERT
            if not is_insert and op.action is not StructuralAction.REPEAL:
                _refuse_placement("se_replay_unsupported_action", "Sweden heading replay skipped: unsupported action.")
                return
            heading = op.payload
            if is_insert and (heading is None or heading.kind is not IRNodeKind.HEADING):
                _refuse_placement("se_replay_payload_missing", "Sweden heading insert skipped: payload missing or wrong kind.")
                return
            placement = _placement()
            if placement is None:
                return
            index = placement.section_index
            if index is None or (not is_insert and placement.preceding_heading is None):
                _refuse_placement("se_replay_target_not_found", "Sweden heading or its anchor section could not be found.")
                return
            if op.anchor is not None and is_insert:
                key = (op.source.statute_id if op.source else "", op.group_id, op.anchor)
                if op.anchor != replace(op.target, special=None) or placement.section is not inserted_anchors.get(key):
                    _refuse_placement("se_replay_target_not_found", "Sweden heading requires the section inserted by its paired instruction.")
                    return
            children = placement.parent.children
            if is_insert:
                assert heading is not None
                new_children = (*children[:index], heading, *children[index:])
            else:
                new_children = (*children[:index - 1], *children[index:])
            parent = tree_ops.with_children(placement.parent, new_children)
            body = tree_ops.replace_at_required(body, placement.parent_path, parent) if placement.parent_path else parent
            _mark_applied()

        def _dispatch_scoped_section() -> None:
            nonlocal body
            placement = _placement()
            if placement is None:
                return
            if op.action is StructuralAction.REPEAL:
                if placement.section is None:
                    _refuse_placement("se_replay_target_not_found", "Sweden scoped section repeal skipped: target not found.")
                    return
                path = (*placement.parent_path, ("section", placement.section.label or ""))
                body = tree_ops.remove_at(body, path)
            else:
                if placement.section is not None:
                    _refuse_placement("se_replay_unsupported_action", "Sweden scoped section insert skipped: section already exists.")
                    return
                if op.payload is None or op.payload.kind is not IRNodeKind.SECTION or op.payload.label != op.target.leaf_label():
                    _refuse_placement("se_replay_payload_missing", "Sweden scoped section insert requires the named section's payload.")
                    return
                body = tree_ops.insert_sorted(body, placement.parent_path, op.payload, sort_key_fn=_se_label_sort_key)
            _mark_applied()

        _dispatch()

        # A resolved body operation can rebuild a fresh path whose content is
        # byte-identical to the live tree.  ``core.apply_seam.apply_op``
        # normalizes that equal state back to the exact input identity, so the
        # conservation wrapper cannot recover the attempted write from the
        # seam's ``applied`` bit.  Classify the no-op here, while the frontend
        # still owns both typed compartments.  Appendix writes are included in
        # the check through the supplements snapshot; a genuine appendix write
        # remains applied even though the IR-node metric cannot see that root.
        body_changed = bool(
            diff_ir_paths_identity_pruned(before_body, body)
        )
        supplements_changed = tuple(supplements) != before_supplements
        if _se_op_applied and not body_changed and not supplements_changed:
            applied_op_count -= 1
            _se_op_applied = False
            if adjudications_out is not None:
                has_skip_adjudication = any(
                    adjudication.op_id == op.op_id
                    and adjudication.kind
                    in {
                        "se_replay_unsupported_action",
                        "se_replay_target_not_found",
                        "se_replay_noop",
                    }
                    for adjudication in adjudications_out
                )
                if not has_skip_adjudication:
                    disposition = SE_TOTALIZATION_TABLE.lookup(
                        StructuralAction.REPLACE, FailureClass.CONTENT_IDENTICAL
                    )
                    assert isinstance(disposition, NoopIdempotent)
                    _append_se_replay_adjudication(
                        adjudications_out,
                        kind=disposition.code,
                        message=(
                            "Sweden replay resolved the operation but its payload "
                            "was content-identical to the live state."
                        ),
                        op=op,
                        detail={
                            "action": op.action,
                            "target": op.target.leaf_label(),
                        },
                    )

        # ``applied`` is the explicit per-op landed flag (see the docstring): a
        # body op lands iff ``body is not before_body`` AND a no-change skip
        # (TEXT_REPLACE no-match, REPLACE/INSERT guards) returns ``applied=False``;
        # an appendix op lands without changing ``body`` so the explicit flag is
        # the only faithful signal. Returning the flag keeps SE's
        # ``applied_op_count`` and the seam's ``AppliedOp.applied`` in lockstep.
        return MaterializeResult(new_state=body, applied=_se_op_applied)

    # ── SE apply profile (Wave 2, design §3.1). ──────────────────────────────
    # ``boundary_mode="off"``: the seam's always-on observer is the SINGLE LS-01
    # producer; the in-fold probe is retired and the seam loop below drains the
    # observation into the env-gated
    # ``se_replay_mutation_boundary_per_op_violation_observed`` adjudication, so
    # the env-flag-ON output is byte-identical to the pre-cutover fold.
    # Text patches stay on this same profile. ``block`` would move the witness
    # off ``AppliedOp.observations`` (the drain's only input) onto production
    # findings and roll the write back, which the content-identical branch
    # below would then misread as ``se_replay_noop``. The text write itself is
    # confined to the resolved section and the admitted occurrence selection,
    # so an out-of-target string is not produced for a second gate to catch.
    # ``emit_receipts``/``emit_coverage`` are False on the bare fold: the
    # additive per-op receipt + coverage lanes are produced by the dedicated
    # ``se_replay_write_receipts`` / ``apply_se_ops_conserved(emit_receipts=True)``
    # callers, so the bare ``apply_se_ops`` result stays byte-identical (no new
    # artifacts). ``receipt_helper_prefix="apply_se_ops"`` +
    # ``renumber_migration_rule_ids=("se_renumber_relabel",)`` make the
    # seam-synthesized receipt byte-identical to SE's existing
    # ``_se_emit_one_op_receipt`` when receipts ARE requested (the Wave-2 gate;
    # proven in ``tests/test_se_apply_seam_parallel_run.py``).
    # ── SE EV-05 authorization resolver (this task). ─────────────────────────
    # ``authorization_resolver`` mints/reads a real ``ExecutionAuthorization``
    # proof from each op's affecting-act identity (``_se_execution_authorization``)
    # so the EV-05 observe gate goes QUIET for every op whose authorizing SFS act
    # is known and fires only on the genuinely unauthorized residue (the firewall
    # hole drops from ~100% to the real unauthorized fraction). It is OBSERVE-only:
    # the witness routes to ``AppliedOp.observations`` (never production
    # ``findings``), so SE's materialized statute + adjudication multiset stay
    # byte-identical. SE is NOT flipped to block — that is a future
    # measure-then-promote step.
    #
    # AM-01 (provenance acceptance) is NOT wired: SE's mutation-boundary v0 carries
    # NO declared_recovery and SE ops carry no Parsed-vs-Recovered / scope_confidence
    # signal at the apply seam (only act-identity / structural ``provenance_tags``),
    # so there is no acceptance verdict to resolve without fabricating one. The
    # default ``no_op_provenance`` resolver keeps that gate a 0-delta no-op.
    se_apply_profile: ApplyProfile[IRNode] = ApplyProfile(
        jurisdiction="se",
        materializer=_se_materialize_one,
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        renumber_migration_rule_ids=("se_renumber_relabel",),
        receipt_helper_prefix="apply_se_ops",
        authorization_resolver=_se_execution_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
    )

    # ── Seam loop (design §3.1): order_ops already ran; apply each op through
    # the unified per-op kernel. The SE materializer carries the substantive
    # dispatch (and the appendix lane + applied_op_count via closures); the seam
    # owns the (here-disabled) receipt/coverage outputs and the boundary gate.
    # ────────────────────────────────────────────────────────────────────────
    for op in ops:
        before_body = body
        applied_result: AppliedOp[IRNode] = apply_op(
            body,
            op,
            provenance=op.source,
            profile=se_apply_profile,
            source_statute=statute.statute_id,
        )
        body = applied_result.new_state
        if write_receipts_out is not None and applied_result.applied:
            receipt = _se_emit_one_op_receipt(before_body, body, op)
            if receipt is not None:
                write_receipts_out.append(receipt)
        if (
            applied_result.applied and op.action is StructuralAction.INSERT and op.target.leaf_kind() == "section"
            and op.target.special is None and op.source is not None and op.payload is not None
        ):
            inserted_anchors[(op.source.statute_id, op.group_id, op.target)] = op.payload

        # ── I1-strong conservation: derive the applied signal from the CONTENT
        # footprint, not object identity (#186, mirroring EE #185). ────────────
        # The seam now owns landed reality via its identity-pruned content metric.
        # Its invariant account separately retains the materializer's legacy
        # object-identity claim.  A positive claim plus ``applied=False`` is the
        # exact content-identical no-op witness; no downstream phase re-diffs the
        # tree or mistakes a fresh equal object for a legal-state write.
        #
        # SUPPLEMENTS (appendix/bilaga) ops are the one compartment the body-diff
        # cannot see: they mutate the ``supplements`` list, not ``body`` (SE's
        # per-op receipt path has the same blind spot — it returns ``None`` for
        # appendix writes). The compartment is now selected off the address
        # ``root`` (§5.3 / §7 delta #6), so this guard tests ``root_kind() !=
        # "supplements"`` — byte-identical to the retired ``leaf_kind !=
        # "appendix"`` sniff (the only supplements-rooted ops are the appendix
        # ops). For those the seam's explicit ``applied`` flag is authoritative,
        # so a supplements op is NEVER reclassified by the body diff.
        if (
            applied_result.invariant_account.materializer_claimed_applied
            and op.target.root_kind() != "supplements"
            and not applied_result.applied
        ):
            # θ: content_identical — the op resolved and applied but landed no
            # content write. The table declares this the NoopIdempotent
            # conservation cell (§2.3); the grafter detects content_identical (the
            # identity-pruned empty diff above) and reads the no-op code from the
            # table. SE's no-op code is uniform across the resolving actions
            # (REPLACE / TEXT_REPLACE), so the canonical REPLACE cell is the
            # source of the code.
            disposition = SE_TOTALIZATION_TABLE.lookup(
                StructuralAction.REPLACE, FailureClass.CONTENT_IDENTICAL
            )
            assert isinstance(disposition, NoopIdempotent)
            _append_se_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="Sweden replay emitted a content-identical no-op for operation.",
                op=op,
                detail={"action": op.action, "target": op.target.leaf_label()},
            )

        # ── B-enforcement (LS-01): drain the seam's OBSERVE lane. ─────────────
        # The universal apply seam runs the always-on per-op mutation-boundary
        # audit on every landed write (``boundary_mode="off"`` routes the
        # ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` escape witness to
        # ``AppliedOp.observations``, NEVER to ``findings`` — production output
        # stays byte-identical). When the caller asks for the observations
        # (``seam_observations_out`` provided — the corpus boundary-cleanliness
        # MEASUREMENT and the block-mode promotion decision read it), they are
        # appended verbatim. Default ``None`` is a pure no-op (byte-identical).
        if seam_observations_out is not None and applied_result.observations:
            seam_observations_out.extend(applied_result.observations)

        # ── B-enforcement (LS-01 cleanup): drain the seam's boundary observation
        # into the env-gated SE adjudication (the retired in-fold probe's surface).
        # When ``LAWVM_SE_MUTATION_BOUNDARY_PER_OP=1`` and ``adjudications_out`` is
        # supplied, project the seam's ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP``
        # observation — produced by the IDENTICAL core ``audit_op_mutation_boundary``
        # the probe consumed — into the ``se_replay_mutation_boundary_per_op_
        # violation_observed`` ``CompileAdjudication`` the in-fold probe used to emit.
        # Default (env-off or ``adjudications_out is None``) is a pure no-op →
        # byte-identical production.
        _se_drain_seam_boundary_observations(
            applied_result.observations,
            adjudications_out=adjudications_out,
            source_statute=statute.statute_id,
            op_id=op.op_id,
        )

    metadata = dict(statute.metadata)
    metadata["applied_op_count"] = metadata.get("applied_op_count", 0) + applied_op_count
    replayed_for_invariants = IRStatute(
        statute_id=statute.statute_id,
        title=statute.title,
        body=body,
        supplements=supplements,
        metadata={},
    )
    typed_invariant_violations = se_statute_invariant_violation_records(replayed_for_invariants)
    invariant_violations = se_statute_invariant_violations(replayed_for_invariants)
    if invariant_violations:
        metadata["invariant_violations"] = invariant_violations
        metadata["typed_invariant_violations"] = _se_invariant_record_dicts(typed_invariant_violations)
    return IRStatute(
        statute_id=statute.statute_id,
        title=statute.title,
        body=body,
        supplements=supplements,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Typed apply-result carrier (AGENTS.md §1.8 — replay conservation contract).
#
# The classic ``apply_se_ops`` returns only the mutated :class:`IRStatute` and
# shuttles skipped-op evidence through an ``adjudications_out`` out-parameter.
# The AGENTS.md §1.8 contract requires the apply path to return accepted AND
# rejected carriers (``FilterResult`` shape) so a downstream consumer cannot
# silently lose track of filtered ops. ``apply_se_ops_conserved`` is the
# typed wrapper that mirrors ``apply_se_ops``'s behaviour and surfaces both
# lanes via the contract-shape FilterResult[LegalOperation].
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SEApplyResult:
    """Typed apply-resultconservation carrier (AGENTS.md §1.8).

    Mirrors the FilterResult contract shape: every op in the input set is
    either in ``applied_ops`` (its binding landed in the output statute) or
    surfaces as a :class:`RejectedItem[LegalOperation]` witness in
    ``skipped_items`` with a ``reason`` / ``reason_code`` and ``blocking``
    disposition. The mutation footprint (the IRStatute returned by
    :func:`apply_se_ops`) is the ``statute`` field.

    The ``filter_result`` field is the canonical ``FilterResult`` projection
    of the same accepted/rejected partition, so callers that already consume
    the shared core type can reuse it without unpacking ``applied_ops`` /
    ``skipped_items`` separately. The partition keys on ``op_id`` and on the
    per-op skip-kind set :data:`_SE_SKIP_ADJUDICATION_KINDS` — an op is
    rejected iff its ``op_id`` appears on a per-op SKIP adjudication of one
    of those kinds. Recovery / cross-act evidence adjudications (none today,
    but reserved for future SE recovery rules mirroring EE/NO/EU) would NOT
    mark an op as rejected; the kind filter keeps them out of the partition.

    The optional ``write_receipts`` field carries per-op landed-write receipts
    (AGENTS.md §2.3 + notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §4) when
    the conserved wrapper is invoked with ``emit_receipts=True``. Default
    ``()`` so receipt-free callers (existing tests + the cheaper apply fold)
    pay no per-op snapshot overhead. Production lanes (e.g. SE fetch's
    ``check_se_official_replay``) request receipts so the §4 mutation-boundary
    contract is auditable downstream — without this, a guard that exists but
    is unreachable from production is the §2.9 worst-case silent failure.
    """

    statute: IRStatute
    filter_result: "FilterResult[LegalOperation]"
    conservation_report: "FilterConservationReport"
    write_receipts: tuple["WriteReceipt", ...] = ()

    def __post_init__(self) -> None:
        assert_filter_conservation_report_matches_result(
            self.filter_result, self.conservation_report
        )

    @property
    def applied_ops(self) -> tuple["LegalOperation", ...]:
        return self.filter_result.accepted_items

    @property
    def skipped_items(self) -> tuple["RejectedItem[LegalOperation]", ...]:
        return self.filter_result.rejected_items


# Per-op skip adjudication kinds emitted by :func:`apply_se_ops`. Each is
# emitted ONLY at a per-op skip path that emits an adjudication and then
# ``continue``s (the op is NOT applied, or its apply produced no body change).
# Mirrors the EE/NO/EU ``_<X>_SKIP_ADJUDICATION_KINDS`` frozensets: the kind
# filter keeps any future SE recovery / cross-act-evidence adjudication
# (which would carry an ``op_id`` but record a transformation that WAS applied,
# not a skip) out of the conserved-wrapper partition. Today every per-op
# adjudication SE emits is a genuine skip, so the partition is unchanged by
# the filter; the frozenset is the forward-proofing that the kind filter is
# the canonical gate (not the absence of any non-skip kind today).
_SE_SKIP_ADJUDICATION_KINDS = frozenset(
    {
        "se_replay_payload_missing",
        "se_replay_unsupported_action",
        "se_replay_destination_missing",
        "se_replay_target_not_found",
        "se_replay_renumber_collision",
        "se_replay_text_replace_no_match",
        "se_replay_text_replace_selection_mismatch",
        "se_replay_target_ambiguous",
        "se_replay_unsupported_target_kind",
        # I1-strong conservation (#186): a REPLACE / section apply whose payload
        # is content-equal to the live node lands no write. The seam loop emits
        # ``se_replay_noop`` for that (object identity ``applied=True`` + empty
        # identity-pruned body diff), and the conserved partition must reject it.
        "se_replay_noop",
        "se_same_moment_cross_act_incompatible_payload_withheld",
    }
)


def apply_se_ops_conserved(
    statute: IRStatute,
    ops: list[LegalOperation] | tuple["LegalOperation", ...],
    *,
    adjudications_out: list[CompileAdjudication] | None = None,
    emit_receipts: bool = False,
) -> SEApplyResult:
    """Apply a Sweden op set with a typed conservation receipt (§1.8).

    Mirrors :func:`apply_se_ops` exactly (same replay semantics, same
    ``adjudications_out`` side channel — when the caller passes one, both the
    conserved typed result AND the existing descriptive adjudications are
    populated). Returns a :class:`SEApplyResult` whose ``filter_result``
    partitions every input op into accepted (its replay applied) or rejected
    (its replay skipped, with a witness adjudication carrying the reason).
    The contract is monotone: every input op ends up either accepted or
    rejected, never silently dropped.

    The partition keys on ``op_id`` AND on the per-op skip-kind set
    :data:`_SE_SKIP_ADJUDICATION_KINDS` (mirrors the EE/NO/EU wrappers). Today
    every per-op adjudication SE emits is a genuine skip, so the kind filter
    is a no-op for current partition behaviour; the frozenset is the
    forward-proofing gate so a future SE recovery adjudication carrying an
    ``op_id`` cannot silently mark its op as rejected.

    When ``emit_receipts=True`` is passed, per-op landed-write receipts
    (§2.3 + notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §4) are also
    produced via :func:`se_replay_write_receipts` and surfaced on
    :attr:`SEApplyResult.write_receipts`. Each receipt records the landed
    footprint (created/replaced/removed/renumbered paths) plus pre/post
    structural subtree hashes for the covering region. Production lanes
    (SE fetch's ``check_se_official_replay``) pass ``emit_receipts=True`` so
    the §4 mutation-boundary contract is auditable downstream — without this,
    a guard that exists but is unreachable from production is the §2.9
    worst-case silent failure (the bug that previously read: conserved
    wrapper bypassed by production ``apply_se_ops`` call site).
    """
    ops_list = list(ops)
    # Conservation requires a robust op IDENTITY for the accepted/rejected
    # partition. The op_id string is NOT a safe identity key: it defaults to
    # "" (a SKIPPED op with an empty op_id would be filtered out of the
    # skipped set and silently land in the accepted lane — a §1.8
    # "never silently dropped" violation) and it is not guaranteed unique
    # (a duplicate/shared op_id mis-partitions both ops). Fail loud on either
    # degenerate case so the op_id-keyed partition below is provably bijective.
    op_ids = [op.op_id for op in ops_list]
    if any(not op_id for op_id in op_ids):
        empty_positions = [i for i, op_id in enumerate(op_ids) if not op_id]
        raise ValueError(
            "apply_se_ops_conserved requires every op to carry a non-empty op_id "
            "(the conservation partition keys on op_id and an empty op_id would be "
            f"silently dropped from the skipped lane). Empty op_id at positions {empty_positions}."
        )
    if len(set(op_ids)) != len(op_ids):
        counts = Counter(op_ids)
        duplicates = sorted(op_id for op_id, n in counts.items() if n > 1)
        raise ValueError(
            "apply_se_ops_conserved requires op_ids to be unique (the conservation "
            "partition keys on op_id and duplicate op_ids would mis-partition). "
            f"Duplicate op_ids: {duplicates}."
        )
    # Trust the bare-apply contract: ``apply_se_ops`` appends each per-op
    # adjudication to ``adjudications_out`` in place. Routing the caller's
    # list directly through bare apply means a mid-apply raise (any §1.10
    # fail-loud path) preserves the witnesses emitted BEFORE the raise on the
    # caller's accumulator — the caller can then diagnose via the partial
    # adjudications (AGENTS.md §1.0 evidence is not silently destroyed).
    # When the caller did not pass an ``adjudications_out``, use a throwaway
    # local buffer so bare-apply's mutations stay scoped and the partition
    # below still has a source to read from. Mirrors the EE/NO/EU wrappers
    # (conserved-wrapper consistency fix).
    adjudications: list[CompileAdjudication] = (
        adjudications_out if adjudications_out is not None else []
    )
    write_receipts: list[WriteReceipt] | None = [] if emit_receipts else None
    applied = apply_se_ops(
        statute, ops_list, adjudications_out=adjudications, write_receipts_out=write_receipts,
    )
    # Partition: an op is REJECTED iff its op_id appears on a per-op SKIP
    # adjudication of a kind in ``_SE_SKIP_ADJUDICATION_KINDS``. Today the kind
    # filter is a no-op (every per-op adjudication SE emits IS a genuine skip,
    # so partition is unchanged), but mirroring the EE/NO/EU wrappers keeps the
    # gate forward-proof: a future SE recovery adjudication carrying an op_id
    # (recorded when an op WAS applied via a named recovery transformation)
    # would NOT mark that op as rejected. See ``_SE_SKIP_ADJUDICATION_KINDS``
    # above.
    skipped_op_ids = {
        a.op_id
        for a in adjudications
        if a.op_id and a.kind in _SE_SKIP_ADJUDICATION_KINDS
    }
    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for op in ops_list:
        if op.op_id in skipped_op_ids:
            matching = [a for a in adjudications if a.op_id == op.op_id and a.kind in _SE_SKIP_ADJUDICATION_KINDS]
            reason = matching[0].message if matching else "Sweden replay op skipped without a typed reason."
            reason_code = matching[0].kind if matching else "se_replay_skipped_unspecified"
            rejected.append(
                RejectedItem(
                    item=op,
                    reason=reason,
                    reason_code=reason_code,
                    blocking=matching[0].blocking if matching else True,
                )
            )
        else:
            accepted.append(op)
    # Propagation: bare apply already mutated ``adjudications_out`` in place
    # (the caller's list when one was provided) — no local-copy / clear /
    # extend round-trip needed. The previous local-copy-then-extend pattern
    # silently dropped bare-apply's partial adjudication witness when bare
    # apply raised mid-fold (the §1.0 evidence-loss failure); routing the
    # caller's list directly closes that hole. Mirrors the EE/NO/EU wrappers.
    filter_result = FilterResult(
        accepted_items=tuple(accepted), rejected_items=tuple(rejected)
    )
    return SEApplyResult(
        statute=applied,
        filter_result=filter_result,
        conservation_report=assert_filter_result_conservation(ops_list, filter_result),
        write_receipts=tuple(write_receipts or ()),
    )


# ---------------------------------------------------------------------------
# Statute-level observed-write-audit (AGENTS.md §2.3 — receipt contract
# integration, first step).
#
# This is the independent before/after diff that catches mutation-boundary
# violations at the statute level. It does NOT require per-op WriteReceipts
# (that's a larger migration); instead, it computes the actual changed paths
# from the before/after IRStatute trees using core's identity-pruned diff,
# then cross-checks them against the ops' declared target regions using
# core's mutation_boundary infrastructure. Any changed path outside every
# op's declared target region is flagged as an unexplained mutation
# (§1.0 Mutation Boundary Invariant check).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SEObservedReplayAudit:
    """Independent before/after audit for a Sweden replay fold (§2.3 receipt contract).

    Compares the actual changed paths (from the IR tree diff) against the
    ops' declared target regions and reports any unexplained mutations —
    paths that changed but were NOT covered by any op's declared target.
    This is the "ObservedWriteAudit" side of the receipt contract at the
    statute level: the receipt (what the apply helper claimed it wrote)
    is the ops' target regions; the audit reads the actual tree diff.
    """

    observed_changed_paths: TreePaths
    declared_target_paths: TreePaths
    unexplained_paths: TreePaths
    op_count: int

    @property
    def status(self) -> str:
        """``clean`` — no unexplained mutations. ``violation`` — paths outside boundaries."""
        return "clean" if not self.unexplained_paths else "violation"

    @property
    def is_clean(self) -> bool:
        return not self.unexplained_paths


def _se_op_target_paths(ops: list[LegalOperation]) -> TreePaths:
    """Flatten every op's declared target path into a list of allowed prefixes.

    Each op's ``target.path`` is a tuple of ``(kind, label)`` pairs from
    :class:`LegalAddress`. These become the declared mutation-boundary prefixes
    that :func:`unexplained_changed_paths` cross-checks against the actual
    tree diff.
    """
    paths: list[TreePath] = []
    for op in ops:
        for (kind, label) in op.target.path:
            paths.append(((str(kind), str(label)),))
        # RENUMBER ops also declare a destination path — include it so the
        # destination node's relabel is also covered by the boundary.
        if op.destination is not None:
            for (kind, label) in op.destination.path:
                paths.append(((str(kind), str(label)),))
    return tuple(paths)


def se_observed_replay_audit(
    before: IRStatute,
    after: IRStatute,
    ops: list[LegalOperation],
) -> SEObservedReplayAudit:
    """Build an independent before/after replay audit (§2.3 receipt contract).

    Computes the actual changed paths by diffing ``before.body`` against
    ``after.body`` (identity-pruned for performance on persistent trees),
    then cross-checks every changed path against the ops' declared target
    regions using :func:`unexplained_changed_paths`. Unexplained paths are
    mutations that happened outside every op's declared mutation boundary
    — a §1.0 Mutation Boundary Invariant violation.

    The audit's ``status`` field is ``clean`` when every observed changed
    path falls within at least one op's declared target region, and
    ``violation`` when one or more changed paths are unexplained. A clean
    audit does NOT prove the replay is semantically correct — it only proves
    that the mutations stayed within the declared boundary (the structural
    invariant from §1.0). Semantic correctness is the replay-vs-oracle
    comparison's job.
    """
    changed = diff_ir_paths_identity_pruned(before.body, after.body)
    declared = _se_op_target_paths(ops)
    unexplained = unexplained_changed_paths(changed, declared) if changed and declared else changed
    return SEObservedReplayAudit(
        observed_changed_paths=changed,
        declared_target_paths=declared,
        unexplained_paths=unexplained,
        op_count=len(ops),
    )


# ---------------------------------------------------------------------------
# Per-op WriteReceipt emission (AGENTS.md §2.3 — receipt contract, second step).
#
# When requested, the normal apply fold records each applied operation's
# actual before/after trees. Skipped operations emit no write receipt.
# ---------------------------------------------------------------------------


def _se_legal_path_to_tree_path(addr: LegalAddress) -> TreePath:
    """Coerce a LegalAddress path into the core TreePath shape.

    ``LegalAddress.path`` is a tuple of ``(kind, label | None)`` pairs; the
    core ``TreePath`` shape requires ``str`` labels (empty string for the
    root or None labels, matching the Sweden replay's never-None leaf-label
    invariant — every leaf-level target carries a non-None label).
    """
    return tuple((str(kind), str(label or "")) for kind, label in addr.path)


def _se_emit_one_op_receipt(
    before_body: IRNode,
    after_body: IRNode,
    op: LegalOperation,
) -> WriteReceipt | None:
    """Emit a :class:`WriteReceipt` for one op's apply, or ``None`` when skipped.

    The receipt synthesizes the typed §2.3 contract fields from the actual
    before/after IR tree diff (computed via core's identity-pruned diff) and
    the op's declared target. The mutation footprint is categorized by
    ``op.action.value`` — REPLACE/text-replace → ``replaced_paths``; INSERT →
    ``created_paths``; REPEAL → ``removed_paths``; RENUMBER → ``renumbered_paths``
    sourced from ``op.target.path`` and ``op.destination.path``.

    Pre/post hashes are taken at the landed primary path's covering region
    using :func:`structural_subtree_hash` (the canonical recipe from
    CERTIFIED_TREE_TRANSITION_TRACE_V0.md §2.2). For REPEAL the pre hash is
    the section-body subtree hash that existed before; the post hash is ``""``
    (the hash of an absent subtree).
    """
    changed = diff_ir_paths_identity_pruned(before_body, after_body)
    if not changed:
        # The op was filtered/skipped (the apply path emitted an adjudication).
        # No receipt — the conserved FilterResult's rejected_items lane will
        # carry the witness instead.
        return None

    action_value = legacy_text_action_value(op)
    leaf_kind = op.target.leaf_kind() or "unknown"
    helper = f"apply_se_ops::{action_value}::{leaf_kind}"
    bound_target_path = _se_legal_path_to_tree_path(op.target)

    # Landed primary path: for INSERT and REPEAL the diff's identity-pruned
    # output reports the body-level change (children list) rather than the
    # created/removed node itself — the diff algorithm returns an empty-path
    # tuple because the change happened at the parent's children list, not
    # inside any one surviving child. Use the op's declared bound target
    # path directly for these action families so the receipt points at the
    # legible section coordinate, and so the pre/post hash resolves against
    # the right subtree (the section that was inserted or removed, not the
    # body's whole children list).
    if action_value in {"insert", "repeal"}:
        landed_primary_path: TreePath | None = bound_target_path or None
    elif action_value == "renumber":
        # RENUMBER removes the source section and re-inserts it under the
        # destination label — both are parent children-list changes, so the
        # identity-pruned diff reports the body-level change as a single
        # empty-path tuple ``((),)`` rather than any surviving coordinate.
        # Mirror the INSERT/REPEAL empty-diff handling: the section LANDED at
        # the destination, so point the receipt (and its pre/post hash) at the
        # destination path. Using ``changed[0]`` here would yield the empty
        # path ``()`` (a non-coordinate), which is falsy and would silently
        # blank the pre/post hashes — a malformed receipt.
        landed_destination_path = (
            _se_legal_path_to_tree_path(op.destination) if op.destination is not None else None
        )
        landed_primary_path = landed_destination_path or None
    else:
        landed_primary_path = changed[0] if changed else None

    created_paths: TreePaths = ()
    replaced_paths: TreePaths = ()
    removed_paths: TreePaths = ()
    renumbered_paths: tuple[tuple[TreePath, TreePath], ...] = ()

    # Same reasoning as landed_primary_path above: INSERT/REPEAL categorize
    # via the declared bound_target_path (the targeted section is the one
    # that was created/removed), not the diff's body-level change pair.
    if action_value in {"replace", "text_replace"}:
        replaced_paths = changed
    elif action_value == "insert":
        created_paths = (bound_target_path,) if bound_target_path else ()
    elif action_value == "repeal":
        removed_paths = (bound_target_path,) if bound_target_path else ()
    elif action_value == "renumber":
        if op.destination is not None:
            destination_path = _se_legal_path_to_tree_path(op.destination)
            # The RENUMBER footprint is (from_path, to_path). The from_path
            # comes from the op's declared target; the to_path from the
            # destination. Both cover the section node's identity relabel
            # (the from_path is removed; the to_path is created with the
            # source's subtree content).
            renumbered_paths = ((bound_target_path, destination_path),)
        # Do NOT fold ``changed`` into replaced_paths here. A RENUMBER is a
        # parent children-list change (source removed, destination inserted),
        # so the identity-pruned diff reports it as a single empty-path tuple
        # ``((),)`` rather than any surviving coordinate. Assigning
        # ``replaced_paths = changed`` would put the bogus empty path ``()``
        # into the receipt footprint (a non-coordinate). The meaningful
        # RENUMBER footprint is the typed (from, to) pair carried by
        # ``renumbered_paths`` above — mirroring how INSERT/REPEAL source
        # their footprint from the declared bound target, not the body-level
        # diff pair.
    # Other action families (e.g. TextPatchKindEnum-driven sets) currently
    # surface as ``replaced_paths`` by default — a conservative first step
    # that categorizes every observed change as a replacement. A finer-grained
    # categorization can be added incrementally as new action families land.

    # Per §4 of the apply-resolution/receipt contract
    # (notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md), a divergence between
    # ``bound_target_path`` (from) and ``landed_primary_path`` (to) MUST be
    # explained by a named migration rule. The RENUMBER branch above sets the
    # bound to the source label and the landed to the destination label — they
    # diverge by construction (a relabel IS the migration). The named rule
    # ``se_renumber_relabel`` (registered in spec_ledger_se_catalog.py) explains
    # that divergence so the receipt audits as ``qualified`` (not ``violation``)
    # in ``build_observed_write_audit`` and ``WriteReceipt.divergence_explained``
    # returns True. Without it, the SE RENUMBER receipt is a §1.6 unstated
    # migration violation that strict mode must reject.
    migration_rule_ids: tuple[str, ...] = ()
    if action_value == "renumber" and op.destination is not None:
        migration_rule_ids = ("se_renumber_relabel",)

    # pre/post hashes at the covering region of the landed primary path.
    # For REPEAL, the landed path's post node is absent -> post_hash is "".
    pre_hashes: dict[str, str] = {}
    post_hashes: dict[str, str] = {}
    if landed_primary_path:
        key = receipt_address_string(landed_primary_path)
        before_node = tree_ops.resolve(before_body, list(landed_primary_path))
        after_node = tree_ops.resolve(after_body, list(landed_primary_path))
        pre_hashes[key] = structural_subtree_hash(before_node) if before_node is not None else ""
        post_hashes[key] = structural_subtree_hash(after_node) if after_node is not None else ""

    return WriteReceipt(
        op_id=op.op_id or "",
        helper=helper,
        action=action_value,
        bound_target_path=bound_target_path,
        landed_primary_path=landed_primary_path,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
        removed_paths=removed_paths,
        renumbered_paths=renumbered_paths,
        migration_rule_ids=migration_rule_ids,
        pre_hashes=pre_hashes,
        post_hashes=post_hashes,
    )


def se_replay_write_receipts(
    statute: IRStatute,
    ops: list[LegalOperation] | tuple[LegalOperation, ...],
) -> tuple[IRStatute, tuple[WriteReceipt, ...]]:
    """Return the SE apply result and receipts from those same writes."""
    receipts: list[WriteReceipt] = []
    result = apply_se_ops(statute, list(ops), write_receipts_out=receipts)
    return result, tuple(receipts)
