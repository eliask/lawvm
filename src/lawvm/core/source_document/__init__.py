"""SourceDocumentIR ingestion — generic carrier + adjudication boundary (D0).

Jurisdiction-neutral source-document induction: EVERY extractor (pdfplumber,
OCR, layout, a vision model, a prior layer) is a noisy candidate producer, none
privileged. High assurance comes from an ``Adjudicator`` — an LLM workflow, a
human — that reconciles several candidates and composes a higher-quality node,
possibly iteratively. Assurance is a property of adjudication, not of producer
species (the pdfplumber-vs-model dichotomy is false). See
.

This package owns the LawVM IR + proof boundary for unstructured legal sources.
External document parsers are *replaceable candidate producers*: they emit
``ExtractionAssertion`` proposals, never LawVM truth
.

Public surface (D0): ``SourceManifestation`` input; ``SourceAnchor``;
``ExtractionRun`` / ``ExtractionAssertion`` / ``SourceExtractionBackend``
Protocol; ``SourceDocumentNode`` carrier + governed kinds + producer-neutral
``AssuranceTier``; structural pre-adjudication gates (``validate_anchored`` …);
the ``Adjudicator`` protocol + ``Adjudication`` carrier + ``assurance_for``
policy; coverage partition + residual taxonomy. Per-frontend document families +
lowerers land in each frontend's ``source_document`` package (D2+); product
lowerers (InitialStateEvent / ProposalPackage) land in D6/D7.
"""
from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.coverage import (
    CoverageReport,
    QualityIssue,
    QualityIssueFamily,
    RegionOwnership,
    Residual,
    ResidualFamily,
    coverage_report,
    detect_quality_issues,
)
from lawvm.core.source_document.adjudication import (
    Adjudication,
    AdjudicationMethod,
    Adjudicator,
    assurance_for,
)
from lawvm.core.source_document.extraction import (
    ExtractionAffordances,
    ExtractionAssertion,
    ExtractionRun,
    SourceExtractionBackend,
    SourceManifestation,
)
from lawvm.core.source_document.composition import (
    ComposedDocument,
    ContinuationJudge,
    DefaultContinuationJudge,
    compose_pages,
)
from lawvm.core.source_document.disposition import (
    Corroborated,
    Disposition,
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
    census_key,
    compose_equivalence,
    meet,
    prose_inert_equivalence,
    reference_equivalent_under_parser,
)
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.core.source_document.proposal import (
    CandidateOperation,
    ConditionalBranch,
    ProposalAuthorityStatus,
    ProposalPackage,
)
from lawvm.core.source_document.validation import (
    ValidationResult,
    is_structurally_valid,
    validate_anchored,
    validate_governed_kind,
)

__all__ = [
    "Adjudication",
    "AdjudicationMethod",
    "Adjudicator",
    "AssuranceTier",
    "BBox",
    "CandidateOperation",
    "ComposedDocument",
    "ConditionalBranch",
    "ContinuationJudge",
    "Corroborated",
    "CoverageReport",
    "DefaultContinuationJudge",
    "Disposition",
    "ProposalAuthorityStatus",
    "ProposalPackage",
    "ExtractionAffordances",
    "ExtractionAssertion",
    "ExtractionRun",
    "QualityIssue",
    "QualityIssueFamily",
    "ReferenceExact",
    "RegionOwnership",
    "Residual",
    "ResidualFamily",
    "SourceAnchor",
    "SourceDocumentNode",
    "SourceDocumentNodeKind",
    "SourceExtractionBackend",
    "SourceManifestation",
    "Unresolved",
    "UnresolvedReason",
    "ValidationResult",
    "assurance_for",
    "census_key",
    "compose_equivalence",
    "compose_pages",
    "coverage_report",
    "detect_quality_issues",
    "is_structurally_valid",
    "meet",
    "prose_inert_equivalence",
    "reference_equivalent_under_parser",
    "validate_anchored",
    "validate_governed_kind",
]
