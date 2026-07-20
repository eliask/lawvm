"""Source correction and acquisition projection for ``process_muutoslaki``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import lxml.etree as etree

from lawvm.core.compile_result import StrictProfile
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import SourceAnchor
from lawvm.finland.acquisition import (
    AmendmentAcquisitionResult,
    build_amendment_acquisition_result,
)
from lawvm.finland.citation_routing import (
    johtolause_cited_target_ids,
    title_targets_pending_amendment_title,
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
    SourceMetadataSeed,
    content_digest_witness,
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
    lacks_operative_structure: bool
    operative_tags: tuple[str, ...]
    johto: str
    source_title: str
    acquisition: AmendmentAcquisitionResult
    used_preamble_body_fallback: bool
    sec1_text: str
    source_anchor: "SourceAnchor | None" = None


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

    def acquire(self) -> ProcessAcquisitionResult:
        pre_correction_bytes = self.xml_bytes
        correction_application = self._apply_source_corrections(pre_correction_bytes)
        xml_bytes = correction_application.source_bytes
        source_patch_op_ids = (
            correction_application.applied_evidence.correction_op_ids
            if correction_application.applied_evidence is not None
            else ()
        )
        muutos_tree = etree.fromstring(xml_bytes)
        source_model = AmendmentSourceModel.from_tree(
            muutos_tree,
            source_ref=self.amendment_id,
            source_bytes=xml_bytes,
            pre_correction_bytes=pre_correction_bytes,
            metadata_seed=self.selection_metadata,
        )
        self._record_source_correction_findings(source_model, source_patch_op_ids)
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
        lacks_operative_structure, operative_tags = self.amendment_lacks_operative_structure(muutos_tree)
        source_title = self.tree_title(muutos_tree)
        acquisition = self._build_acquisition(
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            parent_id=self.parent_id,
            source_title=source_title,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
        )
        acquisition = self._compose_pending_target_if_available(
            acquisition=acquisition,
            xml_bytes=xml_bytes,
            muutos_tree=muutos_tree,
            source_title=source_title,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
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
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=tuple(operative_tags),
            johto=acquisition.decision.chosen_normalized_text,
            source_title=source_title,
            acquisition=acquisition,
            used_preamble_body_fallback=(
                acquisition.decision.pre_routing_sec1_applied
                or acquisition.decision.post_routing_sec1_applied
                or acquisition.decision.preamble_body_lead_combine_applied
            ),
            sec1_text=sec1_text,
            source_anchor=acquisition.source_anchor,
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
