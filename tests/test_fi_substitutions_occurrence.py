import hashlib
from dataclasses import replace

import pytest
from lxml import etree

from lawvm.corpus_store import CorpusStore
from lawvm.core.source_read_result import SourceReadDisposition, SourceReadProduced
from lawvm.core.source_witness import DigestWitness
from lawvm.core.text_instruction_scope import canonical_text_hash
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.fi_machine_cue_account import (
    FiCueAccountRejection,
    FiMachineCueAccount,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_SOURCE_LANE,
    FI_DRAFT_SOURCE_LOCATOR,
    FI_DRAFT_STRUCTURAL_LOCATOR,
    FI_DRAFT_SUBSTITUTIONS_TEXT_HASH,
    FI_DRAFT_TARGET_CITATION_SURFACE,
    FI_DRAFT_TARGET_WORK_ID,
    FiOccurrenceRejection,
    FiOccurrenceScope,
    build_fi_2000_1021_occurrence_scope,
    extract_fi_substitutions_instruction_container,
)

def _xml() -> bytes:
    xml = get_corpus_store().read_source("2000/1021")
    assert xml is not None
    return xml


def _build(xml_bytes: bytes | None = None):
    store = get_corpus_store()
    staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    assert staged.evidence.witnesses
    assert staged.authority().source_admission is not None
    return build_fi_2000_1021_occurrence_scope(
        xml_bytes if xml_bytes is not None else staged.value.data,
        staged_source_witness=staged.evidence.witnesses[0],
        source_admission=staged.authority().source_admission,
    )


class _PilotStageStore(CorpusStore):
    def __init__(self, inner: CorpusStore, *, mode: str) -> None:
        self._inner = inner
        self._mode = mode

    def read_source(self, sid: str) -> bytes | None:
        return self._inner.read_source(sid)

    def read_oracle(self, sid: str) -> bytes | None:
        return self._inner.read_oracle(sid)

    def read_media(self, sid: str, filename: str) -> bytes | None:
        return self._inner.read_media(sid, filename)

    def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
        return self._inner.read_corrigendum_media(sid, filename)

    def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
        return self._inner.read_attachment_media(sid, filename)

    def list_statute_ids(self) -> list[str]:
        return self._inner.list_statute_ids()

    def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
        return self._inner.oracle_path_index(**kwargs)

    def read_locator(self, locator: str) -> bytes | None:
        return self._inner.read_locator(locator)

    def read_source_staged(self, sid: str):  # type: ignore[override]
        if sid == FI_DRAFT_AMENDING_WORK_ID and self._mode == "missing":
            return self._inner.read_source_staged(sid).unavailable(
                disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
                reason="test provider reports the requested source absent",
            )
        staged = self._inner.read_source_staged(sid)
        if sid == FI_DRAFT_AMENDING_WORK_ID:
            from lawvm.core.stage_result import AuthoritySurface, EvidenceBundle

            if self._mode == "no_witness":
                return replace(
                    staged,
                    account=replace(staged.account, evidence=EvidenceBundle(())),
                )
            if self._mode == "generic_no_admission":
                witness = staged.evidence.witnesses[0]
                generic_witness = replace(witness, locator="", source_lane="")
                return replace(
                    staged,
                    account=replace(
                        staged.account,
                        evidence=EvidenceBundle((generic_witness,)),
                        authority=AuthoritySurface(),
                    ),
                )
            if self._mode == "non_bytes_value":
                changed_stage = replace(staged)
                object.__setattr__(changed_stage, "value", object())
                return changed_stage
            if self._mode == "malformed_evidence_carrier":
                changed_evidence = replace(staged.evidence)
                object.__setattr__(changed_evidence, "witnesses", object())
                changed_account = replace(staged.account)
                object.__setattr__(changed_account, "evidence", changed_evidence)
                return replace(staged, account=changed_account)
            witness = staged.evidence.witnesses[0]
            if self._mode == "malformed_xml":
                malformed = b"<akomaNtoso><broken>"
                changed_witness = replace(
                    witness,
                    digest=DigestWitness(
                        digest_algorithm="sha256",
                        digest=hashlib.sha256(malformed).hexdigest(),
                    ),
                )
                return replace(
                    staged,
                    value=SourceReadProduced(data=malformed),
                    account=replace(
                        staged.account,
                        evidence=EvidenceBundle((changed_witness,)),
                    ),
                )
            if self._mode == "malformed_digest_carrier":
                changed_witness = replace(witness)
                object.__setattr__(changed_witness, "digest", object())
                return replace(
                    staged,
                    account=replace(
                        staged.account,
                        evidence=EvidenceBundle((changed_witness,)),
                    ),
                )
            if self._mode == "forged_provenance":
                changed_witness = replace(
                    witness,
                    source_role="wrong",
                    artifact_id="wrong",
                    locator="wrong",
                    source_lane="wrong",
                )
                staged_admission = staged.authority().source_admission
                assert staged_admission is not None
                changed_admission = replace(
                    staged_admission,
                    assertion_id="forged:assertion",
                    policy_id="forged:policy",
                    source_lane="wrong",
                )
                return replace(
                    staged,
                    account=replace(
                        staged.account,
                        evidence=EvidenceBundle((changed_witness,)),
                        authority=AuthoritySurface(source_admission=changed_admission),
                    ),
                )
        return staged


def _drive_production_pilot(
    store: CorpusStore,
    accounts: list | None,
    *,
    cue_accounts: list | None = None,
):
    import copy

    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.process_pipeline import process_muutoslaki
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.process_result_builder import ProcessAmendmentSinks
    from lawvm.finland.statute import ReplayState, StatuteContext

    parent_xml = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert parent_xml is not None
    ctx = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    return process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            corpus=store,
        ),
        ProcessAmendmentSinks(
            draft_occurrence_scopes_out=accounts,
            draft_target_cue_accounts_out=cue_accounts,
        ),
    )


def test_real_2000_1021_source_occurrence_is_account_closed_only() -> None:
    result = _build()
    assert type(result) is FiOccurrenceScope
    assert result.supplied_occurrence_account_reconciled
    assert result.extraction.raw_xml_root.startswith("sha256:")
    assert result.extraction.canonical_text_hash == FI_DRAFT_SUBSTITUTIONS_TEXT_HASH
    assert len(result.extraction.canonical_text) == 227
    assert result.source_unit.source_locator.source_id == FI_DRAFT_STRUCTURAL_LOCATOR
    assert result.binding.occurrence.span.start == 0
    assert result.binding.occurrence.span.end == 227
    assert result.source_witness_record.residuals == ()
    assert result.source_witness_record.lane_selection.selected_lane == FI_DRAFT_SOURCE_LANE
    assert result.source_witness_record.lane_selection.selected_locator == FI_DRAFT_SOURCE_LOCATOR
    assert result.scope_validation.issues == ()
    assert not result.proves_candidate_population_complete
    assert not result.reliance_denominator_eligible
    assert not result.effect_execution_authorization


def test_source_identity_does_not_embed_resolved_target_or_operation() -> None:
    result = _build()
    assert type(result) is FiOccurrenceScope
    occurrence = result.binding.occurrence.to_canonical_dict()
    rendered = str(occurrence)
    assert FI_DRAFT_AMENDING_WORK_ID == "2000/1021"
    assert FI_DRAFT_TARGET_CITATION_SURFACE == "283/1995"
    assert FI_DRAFT_TARGET_WORK_ID == "1995/283"
    assert FI_DRAFT_TARGET_WORK_ID not in rendered
    assert FI_DRAFT_TARGET_CITATION_SURFACE not in rendered
    assert "replace" not in rendered.lower()


def test_formula_context_and_whitespace_are_explicitly_accounted() -> None:
    result = _build()
    assert type(result) is FiOccurrenceScope
    reasons = {item.reason_code for item in result.extraction.exclusions}
    assert "fi_xml_formatting_whitespace_outside_instruction_container" in reasons
    assert "fi_2000_1021_exact_enacting_presentation_context" in reasons
    assert all(not item.blocking for item in result.extraction.exclusions)


def test_changed_but_well_formed_bytes_fail_the_pinned_source_root() -> None:
    changed = _xml().replace(b"Valtioneuvoston", b"Valtioneuvoston ", 1)
    result = _build(changed)
    assert type(result) is FiOccurrenceRejection
    assert result.code == "fi_pilot_source_root_mismatch"
    assert result.source_snippet
    assert not result.authorizes_mutation


def test_direct_builder_rejects_every_noncanonical_admission_field() -> None:
    store = get_corpus_store()
    staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    witness = staged.evidence.witnesses[0]
    admission = staged.authority().source_admission
    assert admission is not None
    changes = (
        {"assertion_id": "forged:assertion"},
        {"admission_status": "forged"},
        {"policy_id": "forged:policy"},
        {"source_lane": "forged:lane"},
        {"missing_attestation_kinds": ("forged",)},
        {"blocking_attestation_ids": ("forged",)},
        {"safe_default": "trust_me"},
        {"forbidden_shortcuts": ()},
        {"detail": {"jurisdiction": "fi"}},
    )
    for change in changes:
        result = build_fi_2000_1021_occurrence_scope(
            staged.value.data,
            staged_source_witness=witness,
            source_admission=replace(admission, **change),
        )
        assert type(result) is FiOccurrenceRejection
        assert result.code == "fi_pilot_staged_source_binding_invalid"
        assert not result.authorizes_mutation


def test_direct_builder_rejects_generic_source_without_archival_admission() -> None:
    store = get_corpus_store()
    staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    witness = staged.evidence.witnesses[0]
    generic_witness = replace(witness, locator="", source_lane="")
    result = build_fi_2000_1021_occurrence_scope(
            staged.value.data,
        staged_source_witness=generic_witness,
        source_admission=None,
    )
    assert type(result) is FiOccurrenceRejection
    assert result.code == "fi_pilot_staged_source_binding_invalid"
    assert "archival-exact" in result.message
    assert not result.authorizes_mutation


def test_malformed_source_returns_typed_rejection_with_snippet() -> None:
    result = extract_fi_substitutions_instruction_container(
        b"<akomaNtoso><broken>", source_ref="synthetic/malformed"
    )
    assert type(result) is FiOccurrenceRejection
    assert result.code == "fi_pilot_source_xml_malformed"
    assert "<akomaNtoso>" in result.source_snippet


def test_missing_or_duplicate_substitutions_block_is_typed() -> None:
    missing = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><p>x</p></formula></act>",
        source_ref="synthetic/missing",
    )
    duplicate = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><block name='substitutions'>a</block>"
        b"<block name='substitutions'>b</block></formula></act>",
        source_ref="synthetic/duplicate",
    )
    assert type(missing) is FiOccurrenceRejection
    assert type(duplicate) is FiOccurrenceRejection
    assert missing.code == "fi_pilot_substitutions_block_cardinality"
    assert duplicate.code == "fi_pilot_substitutions_block_cardinality"


def test_other_enacting_block_family_remains_blocking_and_visible() -> None:
    result = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><block name='substitutions'>a</block>"
        b"<block name='repeals'>b</block></formula></act>",
        source_ref="synthetic/other-family",
    )
    assert not isinstance(result, FiOccurrenceRejection)
    blockers = [item for item in result.exclusions if item.blocking]
    assert blockers
    assert any(
        item.reason_code == "fi_unaccounted_enacting_block_family_outside_pilot_scope"
        for item in blockers
    )


def test_unknown_nonwhitespace_outside_container_is_blocking() -> None:
    result = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><span>unowned</span>"
        b"<block name='substitutions'>a</block></formula></act>",
        source_ref="synthetic/unowned-text",
    )
    assert not isinstance(result, FiOccurrenceRejection)
    assert any(
        item.reason_code
        == "fi_unaccounted_enacting_element_outside_instruction_container"
        and item.blocking
        for item in result.exclusions
    )


def test_direct_paragraph_is_not_benign_by_position() -> None:
    result = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><p>kumotaan 3 pykala</p>"
        b"<block name='substitutions'>a</block></formula></act>",
        source_ref="synthetic/operative-paragraph",
    )
    assert not isinstance(result, FiOccurrenceRejection)
    assert any(
        item.reason_code == "fi_unaccounted_enacting_element_outside_instruction_container"
        and item.blocking
        for item in result.exclusions
    )


def test_empty_unknown_element_and_attributes_remain_blocking() -> None:
    result = extract_fi_substitutions_instruction_container(
        b"<act><formula name='enactingClause'><mystery action='repeal'/>"
        b"<block name='substitutions'>a</block></formula></act>",
        source_ref="synthetic/unknown-element",
    )
    assert not isinstance(result, FiOccurrenceRejection)
    assert any(
        item.reason_code == "fi_unaccounted_enacting_element_outside_instruction_container"
        and item.blocking
        and "action" in item.text_snippet
        for item in result.exclusions
    )


def test_formula_and_selected_container_extra_attributes_remain_blocking() -> None:
    documents = (
        b"<act><formula name='enactingClause' action='repeal'>"
        b"<block name='substitutions'>a</block></formula></act>",
        b"<act><formula name='enactingClause'>"
        b"<block name='substitutions' action='repeal'>a</block></formula></act>",
    )
    for xml_bytes in documents:
        result = extract_fi_substitutions_instruction_container(
            xml_bytes,
            source_ref="synthetic/selected-attribute",
        )
        assert not isinstance(result, FiOccurrenceRejection)
        assert any(
            item.reason_code == "fi_unaccounted_selected_attribute"
            and item.blocking
            and "action=repeal" in item.text_snippet
            for item in result.exclusions
        )
def test_comments_and_processing_instructions_are_typed_blockers() -> None:
    for extra in (b"<!--operative?-->", b"<?lawvm operative?>"):
        result = extract_fi_substitutions_instruction_container(
            b"<act><formula name='enactingClause'>"
            + extra
            + b"<block name='substitutions'>a</block></formula></act>",
            source_ref="synthetic/non-element-node",
        )
        assert not isinstance(result, FiOccurrenceRejection)
        assert any(
            item.reason_code
            == "fi_unaccounted_enacting_non_element_node_outside_instruction_container"
            and item.blocking
            for item in result.exclusions
        )


def test_composite_rejects_mixed_source_or_extraction_graphs() -> None:
    result = _build()
    assert type(result) is FiOccurrenceScope
    with pytest.raises(ValueError, match="witness-owned source unit|scope validation differs"):
        replace(result, source_unit=replace(result.source_unit, canonical_text="UNRELATED"))
    altered_extraction = replace(
        result.extraction,
        canonical_text="UNRELATED",
        canonical_text_hash=canonical_text_hash("UNRELATED"),
    )
    with pytest.raises(ValueError, match="pinned complete structural inventory"):
        replace(result, extraction=altered_extraction)
    with pytest.raises(ValueError, match="pinned complete structural inventory"):
        replace(result, extraction=replace(result.extraction, exclusions=()))


def test_composite_live_revalidation_detects_post_construction_mutation() -> None:
    result = _build()
    assert type(result) is FiOccurrenceScope
    object.__setattr__(
        result,
        "source_unit",
        replace(result.source_unit, canonical_text="UNRELATED"),
    )
    assert not result.supplied_occurrence_account_reconciled
    with pytest.raises(ValueError, match="witness-owned source unit"):
        result.recompute_account_root()


def test_production_process_source_boundary_carries_pilot_account() -> None:
    store = get_corpus_store()
    accounts = []
    phase = _drive_production_pilot(store, accounts)
    assert phase.output is not None
    assert len(accounts) == 1
    account = accounts[0]
    assert type(account) is FiOccurrenceScope
    assert account.supplied_occurrence_account_reconciled
    assert not account.effect_execution_authorization


def test_production_process_source_boundary_carries_inert_cue_account() -> None:
    store = get_corpus_store()
    cue_accounts = []
    phase = _drive_production_pilot(store, None, cue_accounts=cue_accounts)
    assert phase.output is not None
    assert len(cue_accounts) == 1
    account = cue_accounts[0]
    assert type(account) is FiMachineCueAccount
    assert account.supplied_machine_cue_inventory_reconciled
    assert not account.proves_candidate_population_complete
    assert not account.effect_execution_authorization


def test_production_pilot_sink_owns_missing_source() -> None:
    accounts = []
    phase = _drive_production_pilot(
        _PilotStageStore(get_corpus_store(), mode="missing"),
        accounts,
    )
    assert phase.output is not None
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiOccurrenceRejection
    assert rejection.code == "fi_pilot_staged_source_missing"


def test_production_cue_sink_owns_missing_source() -> None:
    cue_accounts = []
    phase = _drive_production_pilot(
        _PilotStageStore(get_corpus_store(), mode="missing"),
        None,
        cue_accounts=cue_accounts,
    )
    assert phase.output is not None
    assert len(cue_accounts) == 1
    rejection = cue_accounts[0]
    assert type(rejection) is FiCueAccountRejection
    assert rejection.code == "fi_pilot_cue_staged_source_missing"


def test_production_pilot_sink_owns_staged_witness_failure_before_raise() -> None:
    accounts = []
    with pytest.raises(ValueError, match="returned no content witness"):
        _drive_production_pilot(
            _PilotStageStore(get_corpus_store(), mode="no_witness"),
            accounts,
        )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiOccurrenceRejection
    assert rejection.code == "fi_pilot_staged_source_verification_failed"


def test_production_cue_sink_owns_staged_witness_failure_before_raise() -> None:
    cue_accounts = []
    with pytest.raises(ValueError, match="returned no content witness"):
        _drive_production_pilot(
            _PilotStageStore(get_corpus_store(), mode="no_witness"),
            None,
            cue_accounts=cue_accounts,
        )
    assert len(cue_accounts) == 1
    rejection = cue_accounts[0]
    assert type(rejection) is FiCueAccountRejection
    assert rejection.code == "fi_pilot_cue_staged_source_verification_failed"


def test_production_pilot_sink_owns_generic_source_admission_rejection() -> None:
    accounts = []
    phase = _drive_production_pilot(
        _PilotStageStore(get_corpus_store(), mode="generic_no_admission"),
        accounts,
    )
    assert phase.output is not None
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiOccurrenceRejection
    assert rejection.code == "fi_pilot_staged_source_binding_invalid"
    assert not rejection.authorizes_mutation


@pytest.mark.parametrize(
    "mode",
    (
        "malformed_digest_carrier",
        "forged_provenance",
        "non_bytes_value",
        "malformed_evidence_carrier",
    ),
)
def test_production_pilot_sink_owns_invalid_nested_provenance_before_raise(
    mode: str,
) -> None:
    accounts = []
    with pytest.raises(ValueError):
        _drive_production_pilot(
            _PilotStageStore(get_corpus_store(), mode=mode),
            accounts,
        )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiOccurrenceRejection
    assert rejection.code == "fi_pilot_staged_source_verification_failed"


def test_production_pilot_sink_owns_source_result_before_xml_parse_failure() -> None:
    accounts = []
    with pytest.raises(etree.XMLSyntaxError):
        _drive_production_pilot(
            _PilotStageStore(get_corpus_store(), mode="malformed_xml"),
            accounts,
        )
    assert len(accounts) == 1
    rejection = accounts[0]
    assert type(rejection) is FiOccurrenceRejection
    assert rejection.code == "fi_pilot_source_root_mismatch"
    assert rejection.source_snippet


def test_production_cue_sink_owns_occurrence_rejection_before_xml_parse_failure() -> None:
    cue_accounts = []
    with pytest.raises(etree.XMLSyntaxError):
        _drive_production_pilot(
            _PilotStageStore(get_corpus_store(), mode="malformed_xml"),
            None,
            cue_accounts=cue_accounts,
        )
    assert len(cue_accounts) == 1
    rejection = cue_accounts[0]
    assert type(rejection) is FiCueAccountRejection
    assert rejection.code == "fi_pilot_cue_occurrence_unavailable"
    assert rejection.source_snippet
