"""Source correction and acquisition projection for ``process_muutoslaki``."""

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING
from collections.abc import Callable, Sequence

import lxml.etree as etree

from lawvm.core.compile_result import StrictProfile
from lawvm.core.expression_account import LanguageTag
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.hashing import content_address
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.provenance import SourceAnchor
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.acquisition import (
    AmendmentAcquisitionResult,
    build_amendment_acquisition_result,
)
from lawvm.finland.citation_routing import (
    FI_SEC1_PARENT_MISMATCH,
    ExpressionCitationWitness,
    johtolause_cited_target_ids,
    title_targets_pending_amendment_title,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelection,
    get_johtolause_source_selection,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionUnavailable,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaObserverFailure,
    bounded_exception_type_and_message,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.corrigendum import (
    AmendmentSourceCorrectionEvidence,
    AmendmentSourceCorrectionInvariantError,
    apply_amendment_source_corrections,
)
from lawvm.finland.effect_lifecycle_signals import EffectRelationSignal
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.source_model import (
    AmendmentSourceModel,
    EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_PROOF_REF,
    EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_RULE_ID,
    SourceMetadataSeed,
    content_digest_witness,
)
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)
from lawvm.finland.expression_lane import (
    FinlandExpressionLane,
    FinlandExpressionSourcePair,
)

if TYPE_CHECKING:
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBindingStatus,
)
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.source import (
    Availability,
    Locator,
    LogicalKind,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)
RecordProcessFinding = Callable[..., Finding]
ReplayPrint = Callable[[str], None]
TreeTitle = Callable[[etree._Element], str]
OperativeStructureCheck = Callable[[etree._Element], tuple[bool, list[str]]]

class AmendmentSourceCorrectionBindingError(
    AmendmentSourceCorrectionInvariantError
):
    """Selection and acquisition disagree about the corrected source artifact."""

    def __init__(
        self,
        *,
        amendment_id: str,
        expected_applied: AmendmentSourceCorrectionEvidence | None,
        actual_applied: AmendmentSourceCorrectionEvidence | None,
        expected_rejected: AmendmentSourceCorrectionEvidence | None,
        actual_rejected: AmendmentSourceCorrectionEvidence | None,
    ) -> None:
        self.amendment_id = amendment_id
        self.expected_applied = expected_applied
        self.actual_applied = actual_applied
        self.expected_rejected = expected_rejected
        self.actual_rejected = actual_rejected
        super().__init__(
            "selection source-correction evidence disagrees with acquisition for "
            f"{amendment_id}; expected_applied={expected_applied!r}; "
            f"actual_applied={actual_applied!r}; "
            f"expected_rejected={expected_rejected!r}; "
            f"actual_rejected={actual_rejected!r}; "
            "fix the shared correction waist or its replay-plan projection"
        )


FI_SOURCE_WITNESS_PROJECTION_RULE_ID = (
    "fi.process.acquisition.source_witness_record.v1"
)
_FI_SOURCE_WITNESS_RESIDUAL_DOMAIN = "fi.source_witness_projection_residual.v1"


@dataclass(frozen=True, slots=True)
class FiSourceWitnessProjection:
    """Evidence-only source-record projection for one acquired amendment.

    The staged read already proves the artifact bytes.  This carrier binds that
    witness to the substrate ``SourceRecord``/``SourceManifestation``/
    ``SourceUnit`` spine so a later promotion account can reference an exact
    source-witness leaf instead of a statute id or a dynamic migration witness.
    It never authorizes parsing, replay, or publication.  When the staged read
    is only a digest, or its lane profile is not the closed FI amendment lane,
    the projection carries a blocking residual rather than guessing a locator.
    """

    source_statute: str
    record: SourceWitnessRecord | None
    residuals: tuple[PromotionResidual, ...] = ()

    authorizes_mutation = False
    replay_authorized = False

    def __post_init__(self) -> None:
        if (
            type(self.source_statute) is not str
            or not self.source_statute
            or self.source_statute != self.source_statute.strip()
            or self.source_statute != nfc(self.source_statute)
        ):
            raise ValueError("source_statute must be canonical non-empty text")
        if self.record is not None and type(self.record) is not SourceWitnessRecord:
            raise TypeError("record must be exactly SourceWitnessRecord or None")
        if type(self.residuals) is not tuple or any(
            type(residual) is not PromotionResidual
            for residual in self.residuals
        ):
            raise TypeError("residuals must be an exact PromotionResidual tuple")
        if self.record is None and not self.residuals:
            raise ValueError("an unavailable source projection requires a residual")
        if self.record is not None and self.residuals:
            raise ValueError("a source projection cannot carry both a record and residuals")

    @property
    def qualified(self) -> bool:
        return self.record is not None and not self.record.residuals

    def recompute_id(self) -> str:
        return content_address(
            _FI_SOURCE_WITNESS_RESIDUAL_DOMAIN,
            {
                "source_statute": self.source_statute,
                "record_leaf_hash": (
                    self.record.recompute_leaf_hash() if self.record is not None else ""
                ),
                "residual_ids": [residual.recompute_id() for residual in self.residuals],
            },
        )


def project_fi_source_witness(
    *,
    amendment_id: str,
    source_model: AmendmentSourceModel,
    read_witness: SourceWitness | DigestWitness | None,
    source_admission: SourceBundleAdmission | None,
    pre_correction_bytes: bytes | None = None,
    checked_correction: AmendmentSourceCorrectionEvidence | None = None,
) -> FiSourceWitnessProjection:
    """Bind one staged FI amendment read to a typed source-witness record.

    Only the exact production ``amendment_source_xml`` witness shape is
    accepted.  A digest-only read cannot prove the lane locator/selection, so
    it becomes a blocking residual.  The resulting record is evidence only;
    transition-account admission still requires the later member-level source
    link and independent validation. For a corrected extraction, retain the
    raw archive manifestation and commit the checked transform on its unit.
    """

    def unavailable(code: str, detail: str) -> FiSourceWitnessProjection:
        detail_hash = content_address(
            _FI_SOURCE_WITNESS_RESIDUAL_DOMAIN,
            {"code": code, "detail": detail[:400]},
        )
        return FiSourceWitnessProjection(
            source_statute=amendment_id,
            record=None,
            residuals=(
                PromotionResidual(
                    code=code,
                    blocking=True,
                    subject_id=amendment_id,
                    detail_hash=detail_hash,
                ),
            ),
        )

    if type(source_model) is not AmendmentSourceModel:
        return unavailable(
            "fi_source_witness_source_model_unavailable",
            "acquisition did not provide the exact AmendmentSourceModel",
        )
    if type(read_witness) is not SourceWitness:
        return unavailable(
            "fi_source_witness_lane_locator_unavailable",
            "digest-only source footing cannot prove the selected FI lane locator",
        )
    if read_witness.source_role != "amendment_source_xml":
        return unavailable(
            "fi_source_witness_role_unqualified",
            f"unexpected staged source role {read_witness.source_role!r}",
        )
    raw_bytes = source_model.source_bytes
    raw_digest = source_model.source_digest
    if source_model.pre_correction_digest is not None:
        if (
            type(checked_correction) is not AmendmentSourceCorrectionEvidence
            or pre_correction_bytes is None
            or source_model.source_ref != amendment_id
            or checked_correction.pre_correction_digest != source_model.pre_correction_digest
            or checked_correction.corrected_digest != source_model.source_digest
        ):
            return unavailable(
                "fi_source_witness_correction_unbound",
                "no checked source correction binds the acquired original and corrected XML",
            )
        try:
            validate_fi_staged_source_binding(
                artifact_id=amendment_id,
                source_bytes=pre_correction_bytes,
                staged_source_witness=read_witness,
                source_admission=source_admission,
            )
        except FiStagedSourceBindingInvalid as error:
            return unavailable("fi_source_witness_correction_unbound", str(error))
        raw_bytes = pre_correction_bytes
        raw_digest = source_model.pre_correction_digest
    elif checked_correction is not None:
        return unavailable(
            "fi_source_witness_correction_unbound",
            "the checked source correction has no acquired byte change",
        )
    if read_witness.digest is None or read_witness.digest.digest_algorithm != "sha256":
        return unavailable(
            "fi_source_witness_digest_unavailable",
            "staged amendment witness has no sha256 content digest",
        )
    if raw_digest is None:
        return unavailable(
            "fi_source_witness_model_digest_unavailable",
            "acquired source model has no content digest",
        )
    if raw_digest != read_witness.digest:
        return unavailable(
            "fi_source_witness_digest_mismatch",
            "staged witness digest disagrees with the acquired source model",
        )
    if source_admission is None or not source_admission.admitted:
        return unavailable(
            "fi_source_witness_admission_unavailable",
            "the FI source bundle did not provide an admitted source lane",
        )
    if not source_admission.source_lane or not read_witness.source_lane:
        return unavailable(
            "fi_source_witness_lane_unavailable",
            "the FI source lane identity is empty",
        )
    if source_admission.source_lane != read_witness.source_lane:
        return unavailable(
            "fi_source_witness_lane_mismatch",
            "staged witness lane disagrees with source-bundle admission",
        )
    if not read_witness.locator:
        return unavailable(
            "fi_source_witness_locator_unavailable",
            "the staged amendment witness carries no locator",
        )

    try:
        raw_hash = f"sha256:{read_witness.digest.digest}"
        source_record = SourceRecord(
            jurisdiction="fi",
            keeper=source_admission.source_lane,
            logical_kind=LogicalKind.ACT_XML,
            logical_key=amendment_id,
            work_id_hint=amendment_id,
        )
        source_locator = Locator(
            # ``Locator.scheme`` is the substrate lane vocabulary, not the
            # URI scheme embedded in the value.  The FI staged lane is the
            # archival farchive lane even though its value is a ``finlex://``
            # locator.
            scheme="farchive",
            value=read_witness.locator,
            byte_count=len(raw_bytes) if raw_bytes is not None else None,
        )
        manifestation = SourceManifestation(
            source_record_id=source_record.source_record_id(),
            raw_witness_hash=raw_hash,
            media_type="application/xml",
            fetched_at="not_recorded_in_local_farchive",
            locator=source_locator,
            availability=Availability.AVAILABLE_IN_BUNDLE,
        )
        canonical_text = nfc(source_model.source_text())
        canonical_text_hash = (
            f"sha256:{hashlib.sha256(canonical_text.encode('utf-8')).hexdigest()}"
        )
        source_unit = SourceUnit(
            manifestation_id=manifestation.manifestation_id(),
            source_record_id=source_record.source_record_id(),
            work_id=amendment_id,
            source_role=SourceRole.AMENDMENT,
            extraction_profile=FI_SOURCE_WITNESS_PROJECTION_RULE_ID,
            canonical_text=canonical_text,
            source_locator=SourceLocatorRef(
                jurisdiction="fi",
                artifact_kind="amendment_xml",
                source_id=amendment_id,
                quote_hash=canonical_text_hash,
                normalization_policy=(
                    "xml_descendant_text_document_order_then_nfc"
                ),
                byte_span=None,
            ),
            semantic_metadata={
                "source_lane": source_admission.source_lane,
                "staged_source_assertion_id": source_admission.assertion_id,
                "source_role_surface": read_witness.source_role,
                **(
                    {
                        "corrected_xml_sha256": checked_correction.corrected_digest.digest,
                        "source_correction_op_ids": list(checked_correction.correction_op_ids),
                    }
                    if checked_correction is not None
                    else {}
                ),
            },
            normalization_facts=(
                "whole_amendment_xml_descendant_text",
                "unicode_nfc_at_source_unit_boundary",
            ),
        )
        lane = SourceLaneSelectionEvidence(
            rule_id=FI_SOURCE_WITNESS_PROJECTION_RULE_ID,
            phase="acquire",
            reason=(
                "staged FI amendment read and source-bundle admission agree on "
                "the content digest, lane, and locator"
            ),
            selected_lane=read_witness.source_lane,
            selected_locator=read_witness.locator,
            attempts=(
                SourceLaneAttempt(
                    lane=read_witness.source_lane,
                    locator=read_witness.locator,
                    lane_attempt_status="selected",
                ),
            ),
        )
        record = SourceWitnessRecord(
            source_record=source_record,
            source_unit=source_unit,
            manifestation=manifestation,
            lane_selection=lane,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return unavailable(
            "fi_source_witness_record_invalid",
            str(error).strip() or type(error).__name__,
        )
    return FiSourceWitnessProjection(source_statute=amendment_id, record=record)


@dataclass(frozen=True, slots=True)
class AmendmentSourceCorrectionApplication:
    """Applied-or-rejected disposition of the canonical correction result."""

    source_bytes: bytes
    applied_evidence: AmendmentSourceCorrectionEvidence | None
    rejected_evidence: AmendmentSourceCorrectionEvidence | None

    def __post_init__(self) -> None:
        if self.applied_evidence is not None and self.rejected_evidence is not None:
            raise ValueError("a source correction cannot be both applied and rejected")


@dataclass(frozen=True, slots=True)
class ProcessAcquisitionResult:
    source_model: AmendmentSourceModel
    source_witness_projection: FiSourceWitnessProjection
    lacks_operative_structure: bool
    operative_tags: tuple[str, ...]
    johto: str
    source_title: str
    acquisition: AmendmentAcquisitionResult
    used_preamble_body_fallback: bool
    sec1_text: str
    operative_clause_selection: (
        FinlandOperativeClauseSelection
        | FinlandParserDenominatorSelectionUnavailable
    )
    source_anchor: SourceAnchor | None = None
    source_formula_observer_failure: FinlandSourceFormulaObserverFailure | None = None


@dataclass(slots=True)
class ProcessAcquisitionContext:
    amendment_id: str
    parent_id: str
    parent_title: str
    parent_issue_date: str
    xml_bytes: bytes
    strict_profile: StrictProfile | None
    processed_amendment_titles: dict[str, str]
    effect_relation_signals: list[EffectRelationSignal]
    finding_recorder: ProcessFindingRecorder
    record_finding: RecordProcessFinding
    replay_print: ReplayPrint
    tree_title: TreeTitle
    amendment_lacks_operative_structure: OperativeStructureCheck
    selection_metadata: SourceMetadataSeed | None = None
    source_read_witness: SourceWitness | DigestWitness | None = None
    source_admission: SourceBundleAdmission | None = None
    expression_source_pair: FinlandExpressionSourcePair | None = None
    source_formula_occurrence_request: (
        "FinlandSourceFormulaOccurrenceRequest | None"
    ) = None

    def acquire(self) -> ProcessAcquisitionResult:
        if self.source_formula_occurrence_request is not None:
            validate_finland_source_formula_occurrence_request(
                self.source_formula_occurrence_request
            )
        pre_correction_bytes = self.xml_bytes
        correction_application = self._apply_source_corrections(pre_correction_bytes)
        xml_bytes = correction_application.source_bytes
        source_patch_op_ids = (
            correction_application.applied_evidence.correction_op_ids
            if correction_application.applied_evidence is not None
            else ()
        )
        muutos_tree = parse_corpus_xml(xml_bytes)
        source_formula_observer_failure: FinlandSourceFormulaObserverFailure | None = None
        try:
            operative_clause_selection = get_johtolause_source_selection(
                xml_bytes
            )
        # This is the maintained acquisition/selector boundary.  Ordinary
        # processing retains a typed non-positive relation instead of changing
        # control flow; the explicit request lane keeps its existing observer
        # failure projection below.
        # lawvm-failloud: selector failures remain typed and observable.
        except Exception as error:
            exception_type, exception_message = (
                bounded_exception_type_and_message(error)
            )
            operative_clause_selection = (
                FinlandParserDenominatorSelectionUnavailable.from_diagnostic(
                    exception_type=exception_type,
                    detail=exception_message,
                )
            )
            if self.source_formula_occurrence_request is not None:
                source_formula_observer_failure = (
                    FinlandSourceFormulaObserverFailure(
                        boundary="selector",
                        exception_type=exception_type,
                        exception_message=exception_message,
                    )
                )
        payload_tree: etree._Element | None = None
        payload_source_bytes: bytes | None = None
        payload_pre_correction_bytes: bytes | None = None
        payload_correction_application: AmendmentSourceCorrectionApplication | None = None
        expression_citation_witness: ExpressionCitationWitness | None = None
        if self.expression_source_pair is not None:
            if self.expression_source_pair.operation_bytes != pre_correction_bytes:
                raise ValueError(
                    "FI expression pair operation bytes diverge from the staged "
                    f"source for {self.amendment_id}"
                )
            payload_pre_correction_bytes = self.expression_source_pair.payload_bytes
            payload_correction_application = self._apply_source_corrections(
                payload_pre_correction_bytes
            )
            payload_source_bytes = payload_correction_application.source_bytes
            payload_lane = FinlandExpressionLane.fi_johtolause_payload_body(
                payload_language=self.expression_source_pair.payload_language,
            )
            payload_tree = payload_lane.normalized_payload_tree(payload_source_bytes)
            expression_citation_witness = self.expression_source_pair.citation_witness(
                operation_bytes=xml_bytes,
                payload_bytes=payload_source_bytes,
            )
        source_model = AmendmentSourceModel.from_tree(
            muutos_tree,
            source_ref=self.amendment_id,
            source_bytes=xml_bytes,
            pre_correction_bytes=pre_correction_bytes,
            metadata_seed=self.selection_metadata,
            payload_tree=payload_tree,
            payload_source_bytes=payload_source_bytes,
            payload_language=LanguageTag(
                value=self.expression_source_pair.payload_language.value
            )
            if self.expression_source_pair is not None
            else None,
            payload_pre_correction_bytes=payload_pre_correction_bytes,
        )
        self._record_source_correction_findings(source_model, source_patch_op_ids)
        if (
            self.expression_source_pair is not None
            and payload_correction_application is not None
        ):
            self._record_expression_pair_finding(source_model)
            self._record_expression_payload_binding_findings(source_model)
            self._record_payload_source_correction_findings(
                source_model,
                payload_correction_application,
            )
        checked_correction = None
        if self.selection_metadata is not None:
            actual_correction_evidence = self._source_correction_evidence(
                pre_correction_bytes=pre_correction_bytes,
                corrected_bytes=xml_bytes,
                correction_op_ids=source_patch_op_ids,
            )
            if (
                self.selection_metadata.source_correction_evidence
                != actual_correction_evidence
                or self.selection_metadata.rejected_source_correction_evidence
                != correction_application.rejected_evidence
            ):
                raise AmendmentSourceCorrectionBindingError(
                    amendment_id=self.amendment_id,
                    expected_applied=(
                        self.selection_metadata.source_correction_evidence
                    ),
                    actual_applied=actual_correction_evidence,
                    expected_rejected=(
                        self.selection_metadata.rejected_source_correction_evidence
                    ),
                    actual_rejected=correction_application.rejected_evidence,
                )
            source_model.metadata_surface()
            checked_correction = actual_correction_evidence
        source_witness_projection = project_fi_source_witness(
            amendment_id=self.amendment_id,
            source_model=source_model,
            read_witness=self.source_read_witness,
            source_admission=self.source_admission,
            pre_correction_bytes=pre_correction_bytes,
            checked_correction=checked_correction,
        )
        lacks_operative_structure, operative_tags = self.amendment_lacks_operative_structure(muutos_tree)
        source_title = self.tree_title(muutos_tree)
        acquisition = self._build_acquisition(
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            parent_id=self.parent_id,
            source_title=source_title,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
            expression_citation_witness=expression_citation_witness,
        )
        acquisition = self._compose_pending_target_if_available(
            acquisition=acquisition,
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            source_title=source_title,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
            expression_citation_witness=expression_citation_witness,
        )
        self._record_expression_pair_citation_finding(
            source_model=source_model,
            acquisition=acquisition,
            witness=expression_citation_witness,
        )
        sec1_text = acquisition.sec1_text
        if acquisition.decision.pre_routing_sec1_requested and sec1_text:
            self.finding_recorder.record_sec1_fallback(
                amendment_id=self.amendment_id,
                stage="pre_routing",
                previous_johto=acquisition.preamble_text or "",
                sec1_fallback_text=sec1_text,
                applied=acquisition.decision.pre_routing_sec1_applied,
            )

        return ProcessAcquisitionResult(
            source_model=source_model,
            source_witness_projection=source_witness_projection,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=tuple(operative_tags),
            johto=(
                sec1_text
                if acquisition.decision.route_reason == FI_SEC1_PARENT_MISMATCH
                else acquisition.decision.chosen_normalized_text
            ),
            source_title=source_title,
            acquisition=acquisition,
            used_preamble_body_fallback=(
                acquisition.decision.pre_routing_sec1_applied
                or acquisition.decision.post_routing_sec1_applied
                or acquisition.decision.preamble_body_lead_combine_applied
            ),
            sec1_text=sec1_text,
            source_anchor=acquisition.source_anchor,
            operative_clause_selection=operative_clause_selection,
            source_formula_observer_failure=source_formula_observer_failure,
        )

    def _record_expression_pair_finding(
        self,
        source_model: AmendmentSourceModel,
    ) -> None:
        """Account for the FI-johto/payload seam without granting authority."""
        pair = self.expression_source_pair
        if pair is None:
            return
        detail = pair.as_detail()
        detail["operation_source_model_digest"] = (
            source_model.source_digest.to_dict()
            if source_model.source_digest is not None
            else None
        )
        detail["payload_source_model_digest"] = (
            source_model.payload_source_digest.to_dict()
            if source_model.payload_source_digest is not None
            else None
        )
        reconciled_structure_labels = (
            source_model.reconciled_expression_structure_sections(
                pair.divergent_structure_section_labels
            )
        )
        if reconciled_structure_labels:
            detail["reconciled_structure_section_labels"] = (
                list(reconciled_structure_labels)
            )
            detail["reconciled_structure_rule_id"] = (
                EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_RULE_ID
            )
            detail["reconciled_structure_proof_ref"] = (
                EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_PROOF_REF
            )
        pair_kind = (
            "SOURCE.EXPRESSION_PAIR_CONTRADICTION"
            if pair.missing_payload_section_labels
            else "SOURCE.EXPRESSION_PAIR_BOUND"
        )
        self.record_finding(
            kind=pair_kind,
            message=(
                "Operation and payload expressions were joined at the "
                "source-model payload seam; replay remains owned by the "
                "ordinary frontend compiler/apply pipeline."
                if pair_kind == "SOURCE.EXPRESSION_PAIR_BOUND"
                else "Paired expressions disagree on typed section coverage; "
                "the payload expression is retained as evidence but is not a "
                "proved realization of the operation source."
            ),
            source_statute=self.amendment_id,
            detail=detail,
            role=("obligation" if pair_kind == "SOURCE.EXPRESSION_PAIR_CONTRADICTION" else "observation"),
            blocking=pair_kind == "SOURCE.EXPRESSION_PAIR_CONTRADICTION",
        )
        for section_label in pair.divergent_structure_section_labels:
            structure_detail = {
                **detail,
                "target_path": (("section", section_label),),
                "structure_witness_role": "direct_source_unit_shape",
            }
            self.record_finding(
                kind="SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                message=(
                    "Paired expressions have matching section coverage but "
                    "diverge in typed direct-unit structure; the payload "
                    "realization remains qualified evidence."
                ),
                source_statute=self.amendment_id,
                detail=structure_detail,
                role="observation",
                blocking=False,
            )
        if reconciled_structure_labels:
            self.record_finding(
                kind="SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED",
                message=(
                    "The typed source-model profile reconciled a raw paired-expression "
                    "unit-shape difference; the normalized payload structure remains "
                    "qualified evidence and does not authorize replay by itself."
                ),
                source_statute=self.amendment_id,
                detail={
                    **detail,
                    "target_path": tuple(
                        ("section", label) for label in reconciled_structure_labels
                    ),
                    "structure_witness_role": "normalized_source_model_shape",
                    "strict_disposition": "record_reconciled_source_shape",
                    "reconciliation_rule_id": (
                        EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_RULE_ID
                    ),
                    "reconciliation_proof_ref": (
                        EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_PROOF_REF
                    ),
                },
                role="observation",
                blocking=False,
            )

    def _record_expression_payload_binding_findings(
        self,
        source_model: AmendmentSourceModel,
    ) -> None:
        """Emit the typed payload-binding account at the live acquisition seam.

        The binding is evidence only.  In particular, this observation does
        not select a legal target or grant replay authority; the ordinary FI
        operation compiler remains the sole owner of legal-state mutation.
        """

        pair = self.expression_source_pair
        if pair is None:
            return
        effect_targets = source_model.fi_effect_target_addresses()
        for binding in source_model.payload_realization_bindings():
            self.record_finding(
                kind="SOURCE.EXPRESSION_PAYLOAD_BINDING",
                message=(
                    "An expression-local payload realization was validated "
                    "without changing the legal target."
                ),
                source_statute=self.amendment_id,
                detail={
                    **binding.as_detail(),
                    "pair_rule_id": pair.rule_id,
                    "operation_language": pair.operation_language.value,
                    "payload_language": pair.payload_language.value,
                    "fi_effect_target_addresses": tuple(
                        str(target) for target in effect_targets
                    ),
                    "strict_disposition": (
                        "source_selector_proved"
                        if binding.binding_status
                        is PayloadRealizationBindingStatus.PROVED
                        else "retain_typed_binding_residual"
                    ),
                },
                role="observation",
                blocking=False,
            )

    def _record_expression_pair_citation_finding(
        self,
        *,
        source_model: AmendmentSourceModel,
        acquisition: AmendmentAcquisitionResult,
        witness: ExpressionCitationWitness | None,
    ) -> None:
        if (
            witness is None
            or acquisition.decision.route_reason
            != "citation_typo_rewrite_expression_pair_validated"
        ):
            return
        self.record_finding(
            kind="SOURCE.EXPRESSION_PAIR_CITATION_CORRECTION",
            message=(
                "The operation-expression citation disagrees with the paired "
                "payload citation; the exact single-citation pair validated "
                "the routed parent without rewriting either source artifact."
            ),
            source_statute=self.amendment_id,
            detail={
                **witness.as_detail(),
                "route_reason": acquisition.decision.route_reason,
                "parent_id": self.parent_id,
                "operation_source_digest": (
                    source_model.source_digest.to_dict()
                    if source_model.source_digest is not None
                    else None
                ),
                "payload_source_digest": (
                    source_model.payload_source_digest.to_dict()
                    if source_model.payload_source_digest is not None
                    else None
                ),
                "strict_disposition": "record_exact_unique_pair_only",
            },
            role="observation",
            blocking=False,
        )

    def _record_payload_source_correction_findings(
        self,
        source_model: AmendmentSourceModel,
        correction: AmendmentSourceCorrectionApplication,
    ) -> None:
        evidence = correction.applied_evidence or correction.rejected_evidence
        if evidence is None:
            return
        self.record_finding(
            kind=(
                "APPLY.SOURCE_CORRECTED_BY_PATCH"
                if correction.applied_evidence is not None
                else "APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH"
            ),
            message=(
                "A named source correction was accounted for on the payload "
                "expression before structural compilation."
            ),
            source_statute=self.amendment_id,
            detail={
                "source_role": "expression_payload_body_xml",
                "payload_source_digest": (
                    source_model.payload_source_digest.to_dict()
                    if source_model.payload_source_digest is not None
                    else None
                ),
                "payload_pre_correction_digest": (
                    source_model.payload_pre_correction_digest.to_dict()
                    if source_model.payload_pre_correction_digest is not None
                    else None
                ),
                "source_correction_evidence": evidence.as_jsonable(),
                "correction_disposition": (
                    "applied"
                    if correction.applied_evidence is not None
                    else "rejected_raw_source_retained"
                ),
            },
            # The registry owns this role: an admitted source correction is
            # still an obligation-bearing source-pathology event.  It is not
            # downgraded to an observation merely because the patch applied.
            role="obligation",
            blocking=False,
        )

    @staticmethod
    def _source_correction_evidence(
        *,
        pre_correction_bytes: bytes,
        corrected_bytes: bytes,
        correction_op_ids: tuple[str, ...],
    ) -> AmendmentSourceCorrectionEvidence | None:
        changed = pre_correction_bytes != corrected_bytes
        if not changed and not correction_op_ids:
            return None
        if changed != bool(correction_op_ids):
            raise AmendmentSourceCorrectionInvariantError(
                "source-correction ownership and acquisition bytes disagree"
            )
        return AmendmentSourceCorrectionEvidence(
            correction_op_ids=correction_op_ids,
            pre_correction_digest=content_digest_witness(pre_correction_bytes),
            corrected_digest=content_digest_witness(corrected_bytes),
        )

    def _apply_source_corrections(
        self,
        xml_bytes: bytes,
    ) -> AmendmentSourceCorrectionApplication:
        # The canonical source-correction waist owns inline and patch-table
        # corrections together. Permissive profiles apply its corrected bytes;
        # strict profiles retain raw bytes and conserve the same typed evidence
        # as a rejected-correction receipt.
        correction_allowed = (
            self.strict_profile is None
            or self.strict_profile.allows_source_correction_rules
        )
        correction = apply_amendment_source_corrections(xml_bytes, self.amendment_id)
        evidence = correction.evidence
        if correction_allowed:
            return AmendmentSourceCorrectionApplication(
                source_bytes=correction.source_bytes,
                applied_evidence=evidence,
                rejected_evidence=None,
            )

        if evidence is not None:
            self.record_finding(
                kind="APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH",
                message="Named source correction rejected by strict profile",
                source_statute=self.amendment_id,
                detail={
                    "source_correction_evidence": evidence.as_jsonable(),
                    "correction_disposition": "rejected_raw_source_retained",
                },
            )
        return AmendmentSourceCorrectionApplication(
            source_bytes=xml_bytes,
            applied_evidence=None,
            rejected_evidence=evidence,
        )

    def _record_source_correction_findings(
        self,
        source_model: AmendmentSourceModel,
        source_patch_op_ids: tuple[str, ...],
    ) -> None:
        """Witness corrigendum source corrections by the model's content digests.

        Each ``APPLY.SOURCE_CORRECTED_BY_PATCH`` finding asserts that a patch
        changed the amendment source bytes before parsing. That assertion is now
        anchored to ``AmendmentSourceModel.source_digest`` /
        ``pre_correction_digest`` — the sha256 of the actual post- and
        pre-correction bytes — so the claimed content change travels as a content
        hash pair rather than only an ``op_id`` name. The model is the single
        owner of those digests; this site consumes them.
        """
        if not source_patch_op_ids:
            # No patch claimed a change: the model must agree that the bytes did
            # not change under correction. A bound pre/post pair here would mean
            # content drifted with no patch owning it — surface it, don't hide it.
            self._cross_check_no_silent_source_correction(source_model)
            return

        post_digest = source_model.source_digest
        pre_digest = source_model.pre_correction_digest
        digest_detail: dict[str, object] = {}
        if post_digest is not None:
            digest_detail["source_digest"] = post_digest.to_dict()
        if pre_digest is not None:
            digest_detail["pre_correction_digest"] = pre_digest.to_dict()

        # Drift cross-check: a patch claims a content change, so the model must
        # carry distinct pre/post digests. If the digests are absent or equal,
        # the patch's name-based claim diverged from the actual content.
        content_change_witnessed = (
            pre_digest is not None
            and post_digest is not None
            and pre_digest.digest != post_digest.digest
        )
        digest_detail["content_change_witnessed"] = content_change_witnessed
        if not content_change_witnessed:
            digest_detail["digest_drift"] = "patch_claimed_change_without_distinct_digests"

        for op_id in source_patch_op_ids:
            correction_lane = (
                "inline_corrigendum"
                if op_id.startswith("corr/inline/")
                else "corrigendum_patch_table"
            )
            self.finding_recorder.record(
                kind="APPLY.SOURCE_CORRECTED_BY_PATCH",
                message="A typed source correction changed amendment XML before parsing.",
                source_statute=self.amendment_id,
                detail={
                    "op_id": op_id,
                    "source_role": "amendment_source_xml",
                    "corrected_by": correction_lane,
                    **digest_detail,
                },
                # The finding registry declares SOURCE_CORRECTED_BY_PATCH as
                # an obligation even when the correction is admitted.  Keep
                # the role aligned with that typed contract; an applied
                # correction is still an owned source-pathology obligation,
                # not an observation.
                role="obligation",
                blocking=False,
            )

    def _cross_check_no_silent_source_correction(
        self,
        source_model: AmendmentSourceModel,
    ) -> None:
        """Flag a pre/post digest pair that no patch op owns (name-vs-content drift)."""
        pre_digest = source_model.pre_correction_digest
        post_digest = source_model.source_digest
        if (
            pre_digest is not None
            and post_digest is not None
            and pre_digest.digest != post_digest.digest
        ):
            self.finding_recorder.record(
                kind="APPLY.SOURCE_CORRECTION_DIGEST_DRIFT",
                message=(
                    "Amendment source bytes changed under correction but no "
                    "corrigendum patch op owns the change."
                ),
                source_statute=self.amendment_id,
                detail={
                    "source_role": "amendment_source_xml",
                    "source_digest": post_digest.to_dict(),
                    "pre_correction_digest": pre_digest.to_dict(),
                    "digest_drift": "content_changed_without_owning_patch",
                },
                role="observation",
                blocking=False,
            )

    def _build_acquisition(
        self,
        *,
        xml_bytes: bytes,
        muutos_tree: etree._Element,
        parent_id: str,
        source_title: str,
        parent_issue_date: str | None = None,
        lacks_operative_structure: bool,
        operative_tags: Sequence[str],
        expression_citation_witness: ExpressionCitationWitness | None = None,
    ) -> AmendmentAcquisitionResult:
        return build_amendment_acquisition_result(
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            parent_id=parent_id,
            amendment_id=self.amendment_id,
            source_title=source_title,
            parent_title=self.parent_title,
            parent_issue_date=self.parent_issue_date if parent_issue_date is None else parent_issue_date,
            strict_profile=self.strict_profile,
            lacks_operative_structure=lacks_operative_structure,
            operative_structure_tags=operative_tags,
            expression_citation_witness=expression_citation_witness,
        )

    def _compose_pending_target_if_available(
        self,
        *,
        acquisition: AmendmentAcquisitionResult,
        xml_bytes: bytes,
        muutos_tree: etree._Element,
        source_title: str,
        lacks_operative_structure: bool,
        operative_tags: Sequence[str],
        expression_citation_witness: ExpressionCitationWitness | None,
    ) -> AmendmentAcquisitionResult:
        pending_target_mid = ""
        if acquisition.decision.route_reason == "pending_amendment_of_parent_skip":
            pending_target_mid = str(acquisition.decision.route_target_amendment_id or "")
        elif acquisition.decision.route_reason == "citation_mismatch_skip":
            pending_target_mid = self._processed_pending_target_from_citation(
                acquisition=acquisition,
                source_title=source_title,
            )
        else:
            return acquisition
        pending_target_title = str(self.processed_amendment_titles.get(pending_target_mid) or "")
        if not pending_target_mid or not pending_target_title:
            return acquisition

        composed = self._build_acquisition(
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            parent_id=pending_target_mid,
            source_title=source_title,
            parent_issue_date="",
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
            expression_citation_witness=expression_citation_witness,
        )
        self.effect_relation_signals.append(
            EffectRelationSignal.pending_amendment(
                source_statute=self.amendment_id,
                target_statute=pending_target_mid,
                target_title=pending_target_title,
                base_parent_id=self.parent_id,
                message="Pending amendment-of-amendment composed onto already-processed target amendment.",
                source_finding="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
                target_resolution="target_instrument_resolved",
            )
        )
        self.record_finding(
            kind="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
            message="Pending amendment-of-amendment composed onto already-processed target amendment.",
            source_statute=self.amendment_id,
            detail={
                "target_amendment_id": pending_target_mid,
                "target_amendment_title": pending_target_title,
                "base_parent_id": self.parent_id,
                "effect_relation_id": (
                    f"fi-effect-relation:{self.amendment_id}:pending_amendment:{pending_target_mid}"
                ),
                "effect_relation_kind": "modifies_effect",
            },
            role="observation",
            blocking=False,
        )
        self.replay_print(
            f"  [{self.amendment_id}] COMPOSED — pending amendment retargeted "
            f"from {self.parent_id} onto processed target {pending_target_mid}"
        )
        return composed

    def _processed_pending_target_from_citation(
        self,
        *,
        acquisition: AmendmentAcquisitionResult,
        source_title: str,
    ) -> str:
        """Resolve a cited already-processed pending amendment target.

        The normal pending-amendment route uses the base statute title to prove
        that a citation mismatch is actually an amendment of a pending amendment
        of this parent. That misses renamed statutes: the replay context may
        still carry the base title, while the later source title names the
        pending amending act by its own title. Here the guard is stricter:
        compose only when the johtolause cites exactly one already-processed
        amendment and the source title targets that amendment's own title.
        """
        source_year_text, separator, _source_num_text = self.amendment_id.partition("/")
        if separator != "/" or not source_year_text.isdigit():
            return ""
        source_year = int(source_year_text)
        cited_ids = [
            target_id
            for target_id in johtolause_cited_target_ids(
                acquisition.decision.citation_guard_johto
                or acquisition.decision.chosen_normalized_text,
                source_year,
            )
            if target_id in self.processed_amendment_titles
        ]
        matches = [
            target_id
            for target_id in cited_ids
            if title_targets_pending_amendment_title(
                source_title,
                self.processed_amendment_titles[target_id],
            )
        ]
        if len(matches) != 1:
            return ""
        return matches[0]
