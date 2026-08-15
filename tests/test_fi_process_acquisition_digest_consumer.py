"""Source-correction findings consume the model's content digests.

These tests pin the consumer side of ``AmendmentSourceModel.source_digest`` /
``pre_correction_digest``: the corrigendum-correction findings carry the model's
content-hash pair (not just an ``op_id`` name), and a name-vs-content drift
cross-check fires when bytes changed under correction with no owning patch op.
"""

from __future__ import annotations

from typing import Any, cast

import lxml.etree as etree
import pytest

from lawvm.core.phase_result import Finding
from lawvm.core.expression_account import LanguageTag
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.finland.process_acquisition import (
    AmendmentSourceCorrectionApplication,
    AmendmentSourceCorrectionBindingError,
    FiSourceWitnessProjection,
    ProcessAcquisitionContext,
    project_fi_source_witness,
)
from lawvm.finland.corrigendum import (
    AmendmentSourceCorrectionEvidence,
    AmendmentSourceCorrectionInvariantError,
    restore_amendment_source_correction_evidence,
)
from lawvm.finland.effective_date_authority import (
    EffectiveDateAuthoritySourceBindingError,
    project_fixed_entry_into_force_qualification,
    qualify_fixed_entry_into_force_authority,
    restore_fixed_entry_into_force_qualification,
)
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.source_model import AmendmentSourceModel, SourceMetadataSeed

_POST_XML = (
    b"<akomaNtoso><act><preamble>muutetaan 3 ss seuraavasti:</preamble>"
    b"<body><section><num>3 ss</num></section></body></act></akomaNtoso>"
)
_PRE_XML = (
    b"<akomaNtoso><act><preamble>muutetaan 2 ss seuraavasti:</preamble>"
    b"<body><section><num>3 ss</num></section></body></act></akomaNtoso>"
)


def _context(amendment_id: str = "2020/100") -> ProcessAcquisitionContext:
    return ProcessAcquisitionContext(
        amendment_id=amendment_id,
        parent_id="1990/1",
        parent_title="Test laki",
        parent_issue_date="1990-01-01",
        xml_bytes=_POST_XML,
        strict_profile=None,
        processed_amendment_titles={},
        effect_relation_signals=[],
        finding_recorder=ProcessFindingRecorder(process_findings=[]),
        record_finding=lambda **_kwargs: pytest.fail("record_finding must not run"),
        replay_print=lambda _msg: None,
        tree_title=lambda _tree: "",
        amendment_lacks_operative_structure=lambda _tree: (False, []),
    )


def _model(post: bytes, pre: bytes | None) -> AmendmentSourceModel:
    return AmendmentSourceModel.from_tree(
        etree.fromstring(post),
        source_ref="2020/100",
        source_bytes=post,
        pre_correction_bytes=pre,
    )


def _matching_seed(
    xml_bytes: bytes,
    *,
    correction_evidence: AmendmentSourceCorrectionEvidence | None = None,
) -> SourceMetadataSeed:
    surface = _model(xml_bytes, None).metadata_surface()
    return SourceMetadataSeed(
        source_issue_date=surface.source_issue_date,
        source_title=surface.source_title,
        effective_date=surface.effective_date,
        effective_date_step=surface.effective_date_step,
        effective_date_qualification=surface.effective_date_qualification,
        source_correction_evidence=correction_evidence,
    )


def _findings(ctx: ProcessAcquisitionContext) -> list[Finding]:
    return ctx.finding_recorder.process_findings


def test_patch_finding_carries_model_content_digest_pair() -> None:
    ctx = _context()
    model = _model(_POST_XML, _PRE_XML)
    assert model.source_digest is not None
    assert model.pre_correction_digest is not None

    ctx._record_source_correction_findings(model, ("op-1",))

    findings = _findings(ctx)
    assert len(findings) == 1
    assert findings[0].role == "obligation"
    detail = findings[0].detail
    assert detail["op_id"] == "op-1"
    # The asserted content change is anchored to the model's content hashes,
    # not reconstructed from the op_id name.
    assert detail["source_digest"]["digest"] == model.source_digest.digest
    assert detail["pre_correction_digest"]["digest"] == model.pre_correction_digest.digest
    assert detail["content_change_witnessed"] is True
    assert "digest_drift" not in detail


def test_applied_payload_patch_finding_keeps_obligation_role() -> None:
    """The applied FI-SV payload correction must satisfy the finding registry."""

    ctx = _context()
    ctx.record_finding = ctx.finding_recorder.record
    payload_post = b"<akomaNtoso><act><body><section><num>1</num></section></body></act></akomaNtoso>"
    payload_pre = b"<akomaNtoso><act><body><section><num>2</num></section></body></act></akomaNtoso>"
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(_POST_XML),
        source_ref="2020/100",
        source_bytes=_POST_XML,
        payload_tree=etree.fromstring(payload_post),
        payload_source_bytes=payload_post,
        payload_language=LanguageTag(value="sv"),
        payload_pre_correction_bytes=payload_pre,
    )
    assert model.payload_source_digest is not None
    assert model.payload_pre_correction_digest is not None
    evidence = AmendmentSourceCorrectionEvidence(
        correction_op_ids=("payload-patch",),
        pre_correction_digest=model.payload_pre_correction_digest,
        corrected_digest=model.payload_source_digest,
    )

    ctx._record_payload_source_correction_findings(
        model,
        AmendmentSourceCorrectionApplication(
            source_bytes=payload_post,
            applied_evidence=evidence,
            rejected_evidence=None,
        ),
    )

    finding = _findings(ctx)[0]
    assert finding.kind == "APPLY.SOURCE_CORRECTED_BY_PATCH"
    assert finding.role == "obligation"


def test_patch_finding_flags_drift_when_digests_not_distinct() -> None:
    ctx = _context()
    # A patch claims a change, but the model carries no distinct pre/post pair
    # (no pre_correction_bytes): the name-based claim diverged from content.
    model = _model(_POST_XML, None)
    assert model.pre_correction_digest is None

    ctx._record_source_correction_findings(model, ("op-1",))

    detail = _findings(ctx)[0].detail
    assert detail["content_change_witnessed"] is False
    assert detail["digest_drift"] == "patch_claimed_change_without_distinct_digests"


def test_no_patch_quiet_when_content_unchanged() -> None:
    ctx = _context()
    model = _model(_POST_XML, None)

    ctx._record_source_correction_findings(model, ())

    assert _findings(ctx) == []


def test_strict_correction_observation_is_quiet_when_no_correction_exists() -> None:
    from lawvm.core.compile_result import StrictProfile

    ctx = _context()
    ctx.strict_profile = StrictProfile(name="no_correction")

    application = ctx._apply_source_corrections(_POST_XML)

    assert application.source_bytes == _POST_XML
    assert application.applied_evidence is None
    assert application.rejected_evidence is None


def test_no_patch_flags_unowned_content_drift() -> None:
    ctx = _context()
    # Content changed under correction (distinct pre/post digests) but no patch
    # op claims ownership: surface the drift instead of letting it stay silent.
    model = _model(_POST_XML, _PRE_XML)

    assert model.source_digest is not None
    assert model.pre_correction_digest is not None

    ctx._record_source_correction_findings(model, ())

    findings = _findings(ctx)
    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == "APPLY.SOURCE_CORRECTION_DIGEST_DRIFT"
    assert finding.detail["source_digest"]["digest"] == model.source_digest.digest
    assert (
        finding.detail["pre_correction_digest"]["digest"]
        == model.pre_correction_digest.digest
    )
    assert finding.detail["digest_drift"] == "content_changed_without_owning_patch"


def test_source_witness_projection_keeps_digest_only_footing_unqualified() -> None:
    model = _model(_POST_XML, None)
    assert model.source_digest is not None

    projection = project_fi_source_witness(
        amendment_id="2020/100",
        source_model=model,
        read_witness=DigestWitness(
            digest_algorithm="sha256",
            digest=model.source_digest.digest,
        ),
        source_admission=None,
    )

    assert type(projection) is FiSourceWitnessProjection
    assert projection.record is None
    assert not projection.qualified
    assert projection.authorizes_mutation is False
    assert projection.replay_authorized is False
    assert [residual.code for residual in projection.residuals] == [
        "fi_source_witness_lane_locator_unavailable"
    ]


def test_source_witness_projection_rejects_unbound_source_correction() -> None:
    model = _model(_POST_XML, _PRE_XML)
    assert model.pre_correction_digest is not None

    projection = project_fi_source_witness(
        amendment_id="2020/100",
        source_model=model,
        read_witness=SourceWitness(
            source_role="amendment_source_xml",
            artifact_id="2020/100",
            locator="finlex://sd/2020/100/fin/main.xml",
            source_lane="finlex_farchive_cache",
            digest=DigestWitness(
                digest_algorithm="sha256",
                digest=model.pre_correction_digest.digest,
            ),
        ),
        source_admission=None,
    )

    assert projection.record is None
    assert [residual.code for residual in projection.residuals] == [
        "fi_source_witness_correction_unbound"
    ]


def test_acquisition_uses_selection_metadata_seed_when_source_is_uncorrected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = _matching_seed(_POST_XML)
    ctx = _context()
    ctx.selection_metadata = seed
    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "_apply_source_corrections",
        lambda self, xml_bytes: AmendmentSourceCorrectionApplication(
            source_bytes=xml_bytes,
            applied_evidence=None,
            rejected_evidence=None,
        ),
    )

    acquired = ctx.acquire()

    assert acquired.source_model.metadata_seed is seed


def test_acquisition_revalidates_selection_seed_when_source_is_corrected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corrected_model = _model(_PRE_XML, _POST_XML)
    assert corrected_model.pre_correction_digest is not None
    assert corrected_model.source_digest is not None
    evidence = AmendmentSourceCorrectionEvidence(
        correction_op_ids=("patch-op",),
        pre_correction_digest=corrected_model.pre_correction_digest,
        corrected_digest=corrected_model.source_digest,
    )
    seed = _matching_seed(_PRE_XML, correction_evidence=evidence)
    ctx = _context()
    ctx.selection_metadata = seed
    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "_apply_source_corrections",
        lambda self, xml_bytes: AmendmentSourceCorrectionApplication(
            source_bytes=_PRE_XML,
            applied_evidence=evidence,
            rejected_evidence=None,
        ),
    )

    acquired = ctx.acquire()

    assert acquired.source_model.metadata_seed is seed


def test_acquisition_revalidates_seed_on_changed_bytes_without_reported_op(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = _matching_seed(_POST_XML)
    ctx = _context()
    ctx.selection_metadata = seed
    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "_apply_source_corrections",
        lambda self, xml_bytes: AmendmentSourceCorrectionApplication(
            source_bytes=_PRE_XML,
            applied_evidence=None,
            rejected_evidence=None,
        ),
    )

    with pytest.raises(AmendmentSourceCorrectionInvariantError):
        ctx.acquire()


def test_acquisition_binding_mismatch_is_named_and_carries_both_accounts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corrected_model = _model(_PRE_XML, _POST_XML)
    pre_correction_digest = corrected_model.pre_correction_digest
    corrected_digest = corrected_model.source_digest
    assert pre_correction_digest is not None
    assert corrected_digest is not None
    expected = AmendmentSourceCorrectionEvidence(
        correction_op_ids=("selection-op",),
        pre_correction_digest=pre_correction_digest,
        corrected_digest=corrected_digest,
    )
    seed = _matching_seed(_PRE_XML, correction_evidence=expected)
    ctx = _context()
    ctx.selection_metadata = seed
    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "_apply_source_corrections",
        lambda self, xml_bytes: AmendmentSourceCorrectionApplication(
            source_bytes=_PRE_XML,
            applied_evidence=AmendmentSourceCorrectionEvidence(
                correction_op_ids=("acquisition-op",),
                pre_correction_digest=pre_correction_digest,
                corrected_digest=corrected_digest,
            ),
            rejected_evidence=None,
        ),
    )

    with pytest.raises(AmendmentSourceCorrectionBindingError) as exc_info:
        ctx.acquire()

    assert exc_info.value.amendment_id == "2020/100"
    assert exc_info.value.expected_applied is expected
    assert exc_info.value.actual_applied is not None
    assert exc_info.value.actual_applied.correction_op_ids == ("acquisition-op",)
    assert "fix the shared correction waist" in str(exc_info.value)


def test_acquisition_rebinds_restored_temporal_anchor_before_compilation() -> None:
    source_bytes = (
        b"<akomaNtoso><act><meta><identification><FRBRWork>"
        b'<FRBRdate name="dateIssued" date="2000-11-30"/>'
        b"</FRBRWork></identification></meta><body>"
        b'<hcontainer name="entryIntoForce"><content><p>'
        b"T\xc3\xa4m\xc3\xa4 laki tulee voimaan 7 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 joulukuuta 2000."
        b"</p></content></hcontainer></body></act></akomaNtoso>"
    )
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2020/100",
        source_bytes=source_bytes,
    )
    authority = qualification.authority
    assert authority is not None
    projected = project_fixed_entry_into_force_qualification(qualification)
    assert projected is not None
    projected_authority = cast(dict[str, object], projected["authority"])
    projected_authority["anchor_byte_offset"] = authority.source_anchor.byte_offset + 1
    restored = restore_fixed_entry_into_force_qualification(projected)
    assert restored is not None
    ctx = _context()
    ctx.xml_bytes = source_bytes
    ctx.selection_metadata = SourceMetadataSeed(
        source_issue_date=_model(source_bytes, None).metadata_surface().source_issue_date,
        source_title="Unknown",
        effective_date=authority.effective_date,
        effective_date_step="typed_entry_into_force_clause",
        effective_date_qualification=restored,
    )

    with pytest.raises(EffectiveDateAuthoritySourceBindingError):
        ctx.acquire()


@pytest.mark.parametrize(
    "mutate",
    (
        lambda value: value["correction_op_ids"].__setitem__(0, 7),
        lambda value: value["pre_correction_digest"].__setitem__("digest", 7),
        lambda value: value["corrected_digest"].__setitem__("digest_algorithm", True),
        lambda value: value["pre_correction_digest"].__setitem__("surplus", "x"),
    ),
)
def test_correction_evidence_projection_rejects_coercions_and_surplus_fields(
    mutate,
) -> None:
    model = _model(_PRE_XML, _POST_XML)
    assert model.pre_correction_digest is not None
    assert model.source_digest is not None
    evidence = AmendmentSourceCorrectionEvidence(
        correction_op_ids=("patch-op",),
        pre_correction_digest=model.pre_correction_digest,
        corrected_digest=model.source_digest,
    )
    projected = cast(dict[str, Any], evidence.as_jsonable())
    correction_op_ids = projected["correction_op_ids"]
    assert isinstance(correction_op_ids, tuple)
    projected["correction_op_ids"] = list(correction_op_ids)
    mutate(projected)

    with pytest.raises(AmendmentSourceCorrectionInvariantError):
        restore_amendment_source_correction_evidence(projected)
