from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import resolve
from lawvm.switzerland.acquisition import resolve_ch_farchive_path
from lawvm.switzerland.agreement import CHAgreementRelation
from lawvm.switzerland.alignment import build_alignment
from lawvm.switzerland.cross_language_admission import (
    CHAdmissionDisposition,
    CHSourceBoundAdmissionRequest,
    admit_source_bound_cross_language,
)
from lawvm.switzerland.dry_run import CHExpressionState
from lawvm.switzerland.expected_expression import evaluate_swiss_expression
from lawvm.switzerland.fixture_manifest import verify_fixture_manifest
from lawvm.switzerland.identity import adapt_work_ref
from lawvm.switzerland.lowering import lower_admitted_operation
from lawvm.switzerland.parsers import parse_de_document, parse_fr_document, parse_it_document
from lawvm.switzerland.replay import dry_run_admitted_operations
from lawvm.switzerland.replay_audit import (
    CHReplayAuditStatus,
    audit_source_complete_fixture,
)
from lawvm.switzerland.source_tree import CHSourceUnitKind
from lawvm.switzerland.source_units import CHSourceUnitIndex
from lawvm.switzerland.sources import CHArtifactRole, CHLanguage
from tests._switzerland_test_support import archive_has_fixture_artifacts

_FIXTURE = Path(
    "jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json"
)
_CH_ARCHIVE = resolve_ch_farchive_path()[0]

pytestmark = pytest.mark.skipif(
    not archive_has_fixture_artifacts(_CH_ARCHIVE, _FIXTURE),
    reason="verified Swiss source-complete fixture bytes are not present",
)

farchive = pytest.importorskip("farchive")


def test_source_bound_replay_rechecks_received_acts_against_archived_wording() -> None:
    with farchive.Farchive(str(_CH_ARCHIVE), readonly=True) as archive:
        verification = verify_fixture_manifest(_FIXTURE, archive)
    bundle = verification.bundle
    dossier = verification.dossier
    work = adapt_work_ref(bundle.key.target_consolidation_abstract_uri)
    effective = bundle.key.applicability_date
    parsers = {
        CHLanguage.DE: parse_de_document, CHLanguage.FR: parse_fr_document, CHLanguage.IT: parse_it_document,
    }
    source_accounts = {}
    before_documents = {}
    for language, parser in parsers.items():
        original_artifact, = (
            artifact for artifact in bundle.affecting_publications
            if artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_XML
        )
        earlier_artifact, = (
            artifact for group in bundle.before_expressions for artifact in group.artifacts
            if group.language is language and artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML
        )
        original, = dossier.documents_for_artifact(original_artifact)
        before, = dossier.documents_for_artifact(earlier_artifact)
        before_documents[language] = before
        source_accounts[language] = parser(original, target_work=work, effect_date=effective, before_document=before)

    for label, alterations in (
        ("35b", ("redated", "wrong_address", "wrong_clause", "wrong_governing_level")),
        ("35c", (
            "wrong_action", "wrong_replacement", "wrong_source_and_replacement", "missing_classified",
            "wrong_compartment", "wrong_ordinal",
        )),
        ("32e", ("wrong_replacement",)),
    ):
        impact, = (item for item in bundle.impact_witnesses if item.target_subdivision_label == label)
        selected = []
        states = []
        addresses = []
        for language, before in before_documents.items():
            address = CHSourceUnitIndex.build(before).unique_address_for_label(
                kind=CHSourceUnitKind.SECTION, label=label,
            ).address
            assert address is not None
            account = source_accounts[language].select_target_label(label, address=address).selected
            assert len(account.ready_candidates) == 1
            addresses.append(address)
            selected.append(account)
            states.append(CHExpressionState.from_root(account.expression, before.to_ir_node()))
        before_states = tuple(states)
        policies = tuple(
            evaluate_swiss_expression(
                work_id=account.expression.work.canonical_id, work_kind=account.expression.work.work_kind,
                work_subkind=None, work_date=effective, expression_role="authentic_enacted_text",
                language=account.expression.language, source_presence_status="present", strict=False,
            )
            for account in selected
        )
        for case in ("original", *alterations):
            accounts = []
            for account in selected:
                candidate, = account.ready_candidates
                if case == "redated":
                    candidate = replace(candidate, temporal=replace(
                        candidate.temporal, effective_date=effective + timedelta(days=1),
                    ))
                elif case == "wrong_address":
                    target, = candidate.target_candidates
                    candidate = replace(candidate, target_candidates=(replace(
                        target, address=LegalAddress((("chapter", "7"), ("section", label))),
                    ),))
                elif case in {"wrong_compartment", "wrong_ordinal"}:
                    target, = candidate.target_candidates
                    address = (
                        replace(target.address, root="supplements")
                        if case == "wrong_compartment"
                        else replace(target.address, ordinals=((len(target.address.path) - 1, 2),))
                    )
                    candidate = replace(candidate, target_candidates=(replace(target, address=address),))
                elif case == "wrong_clause":
                    clause = replace(candidate.clause, text="Article 35b is merely quoted.")
                    account = replace(account, clauses=(clause,))
                    candidate = replace(candidate, clause=clause)
                elif case == "wrong_action":
                    candidate = replace(candidate, action=StructuralAction.REPEAL)
                elif case in {"wrong_replacement", "wrong_source_and_replacement"}:
                    assert candidate.payload is not None
                    wrong_node = replace(candidate.payload.ir_node(), children=(), text="Fabricated wording.")
                    candidate = replace(candidate, payload=replace(candidate.payload, _ir_node=wrong_node))
                    if case == "wrong_source_and_replacement":
                        candidate = replace(
                            candidate,
                            parser_rule_id=f"ch.parser.{candidate.expression.language.value}.quoted_article_replace.v1",
                        )
                accounts.append(replace(account, candidates=(candidate,)))
            supplied = tuple(accounts)
            alignment = build_alignment(supplied, work_id=work.canonical_id, legal_time_scope=effective.isoformat())
            request_dossier, request_impact = dossier, impact
            if case == "wrong_governing_level":
                request_impact = replace(impact, source_node_uri=f"{impact.source_work_uri}/lvl_IV")
                request_dossier = replace(dossier, transition=replace(
                    bundle,
                    impact_witnesses=tuple(request_impact if item == impact else item for item in bundle.impact_witnesses),
                ))
            elif case == "missing_classified":
                before_ids = {
                    item.artifact_id for group in bundle.before_expressions for item in group.artifacts
                }
                request_dossier = replace(dossier, artifacts=tuple(
                    replace(item, document=None) if item.record.artifact_id in before_ids else item
                    for item in dossier.artifacts
                ))
            admission = admit_source_bound_cross_language(CHSourceBoundAdmissionRequest(
                dossier=request_dossier, accounts=supplied, alignment=alignment, impact_id=request_impact.impact_id,
                policy_results=policies,
            ))
            if case == "original":
                assert admission.disposition is CHAdmissionDisposition.ADMITTED
                operations = lower_admitted_operation(admission)
            else:
                assert admission.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
                assert admission.occurrence is None
                assert all(
                    f"ch.admission.occurrence.native_source_unproved:{language.value}" in admission.blocking_reasons
                    for language in parsers
                )
                operations = ()
            replay = dry_run_admitted_operations(before_states, operations, effect_date=effective)
            assert replay.clean
            for state, prior, address in zip(replay.expression_states, before_states, addresses, strict=True):
                original = resolve(prior.root, address.path)
                after = resolve(state.root, address.path)
                assert original is not None
                if case != "original":
                    assert state.root == prior.root
                elif label == "35b":
                    assert after is None
                else:
                    assert after is not None and after != original
                    if label == "32e":
                        assert tuple(
                            item.label for item in after.children if item.kind is IRNodeKind.PARAGRAPH
                        ) == ("1", "1bis", "2", "2bis")


def test_source_complete_replay_audit_retains_blockers_and_proves_zero_error_replayable() -> None:
    archive = farchive.Farchive(str(_CH_ARCHIVE), readonly=True)
    try:
        report = audit_source_complete_fixture(_FIXTURE, archive)
    finally:
        archive.close()

    assert report.target_group_count == 20
    # The replay denominator is intentionally allowed to grow as a typed
    # source/parser family is closed; pin its conservation and zero-error
    # properties rather than a fragile historical count.
    assert report.replayable_group_count >= 20
    assert report.error_group_count == 0
    assert report.blocked_group_count == report.target_group_count - report.replayable_group_count
    assert report.error_rate == 0.0
    assert report.zero_error_replayable

    repeal = next(row for row in report.rows if row.target_label == "35b")
    assert repeal.status is CHReplayAuditStatus.COMPARED_EXACT
    assert repeal.replay_authorized is False
    assert repeal.authorizes_mutation is False
    assert len(repeal.agreements) == 3
    assert all(agreement.relation is CHAgreementRelation.EXACT for agreement in repeal.agreements)
    assert all(agreement.replay_authorized is False for agreement in repeal.agreements)
    partial = next(row for row in report.rows if row.target_label == "35c")
    assert partial.status is CHReplayAuditStatus.COMPARED_EXACT
    assert all(agreement.relation is CHAgreementRelation.EXACT for agreement in partial.agreements)
    assert all(
        "ch.replay_audit.repeal_marker_shape.v1" in agreement.comparison_rule_ids
        for agreement in partial.agreements
    )
    inserted_paragraph_article = next(row for row in report.rows if row.target_label == "49")
    assert inserted_paragraph_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert inserted_paragraph_article.residual_ids == ()
    partial_repeal_article = next(row for row in report.rows if row.target_label == "32e")
    assert partial_repeal_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert partial_repeal_article.residual_ids == ()
    assert all(
        "ch.replay_audit.repealed_paragraph_range_marker.v1"
        in agreement.comparison_rule_ids
        for agreement in partial_repeal_article.agreements
    )
    for inserted_label in ("32ebis", "32eter"):
        inserted = next(row for row in report.rows if row.target_label == inserted_label)
        assert inserted.status is CHReplayAuditStatus.COMPARED_EXACT
        assert inserted.residual_ids == ()
        assert all(
            "ch.replay_audit.insert_target_absent_before.v1"
            in agreement.comparison_rule_ids
            and "ch.replay_audit.inserted_article_num_editorial.v1"
            in agreement.comparison_rule_ids
            for agreement in inserted.agreements
        )
    adjacent_inserted = next(row for row in report.rows if row.target_label == "62a")
    assert adjacent_inserted.status is CHReplayAuditStatus.COMPARED_EXACT
    assert adjacent_inserted.residual_ids == ()
    assert all(
        "ch.replay_audit.insert_target_absent_before.v1" in agreement.comparison_rule_ids
        and "ch.replay_audit.inserted_article_num_editorial.v1" in agreement.comparison_rule_ids
        for agreement in adjacent_inserted.agreements
    )
    selector_article = next(row for row in report.rows if row.target_label == "60")
    assert selector_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert selector_article.residual_ids == ()
    assert all(
        "ch.replay_audit.editorial_item_label_metadata.v1"
        in agreement.comparison_rule_ids
        for agreement in selector_article.agreements
    )
    language_only = next(row for row in report.rows if row.target_label == "32d")
    assert language_only.status is CHReplayAuditStatus.COMPARED_EXACT
    assert language_only.residual_ids == ()
    local_agreements = tuple(
        agreement
        for agreement in language_only.agreements
        if agreement.expression_id.endswith("@de") or agreement.expression_id.endswith("@fr")
    )
    assert local_agreements
    assert all(
        "ch.replay_audit.language_local_unchanged.v1" in agreement.comparison_rule_ids
        for agreement in local_agreements
    )
    language_only_insert = next(row for row in report.rows if row.target_label == "32dbis")
    assert language_only_insert.status is CHReplayAuditStatus.COMPARED_EXACT
    assert language_only_insert.residual_ids == ()
    scoped_frontier = next(row for row in report.rows if row.target_label == "32c")
    assert scoped_frontier.status is CHReplayAuditStatus.COMPARED_EXACT
    assert scoped_frontier.residual_ids == ()
    assert all(
        "ch.replay_audit.editorial_metadata_only.v1" in agreement.comparison_rule_ids
        for agreement in scoped_frontier.agreements
    )
    article_53 = next(row for row in report.rows if row.target_label == "53")
    assert article_53.status is CHReplayAuditStatus.COMPARED_EXACT
    assert len(article_53.residual_ids) == 3
    assert all(
        residual.startswith(
            "ch.replay_audit.heading_after_article_out_of_scope_receipt.v1:"
        )
        for residual in article_53.residual_ids
    )
    article_53a = next(row for row in report.rows if row.target_label == "53a")
    assert article_53a.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_53a.residual_ids == ()
    assert all(
        "ch.replay_audit.insert_parent_editorial_metadata.v1"
        in agreement.comparison_rule_ids
        for agreement in article_53a.agreements
    )
    article_61 = next(row for row in report.rows if row.target_label == "61")
    assert article_61.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_61.residual_ids == ()
    assert all(
        "ch.replay_audit.source_event_ordered_same_target_item.v1"
        in agreement.comparison_rule_ids
        for agreement in article_61.agreements
    )
    assert all(
        "ch.replay_audit.ordered_item_rebase_current_state.v1"
        in agreement.comparison_rule_ids
        for agreement in article_61.agreements
    )
    # The adjacent Article 53 heading clause is retained as a typed scope
    # receipt, so it no longer poisons the Article 53 parser lane.  Article 59
    # is a source-proven same-label rebirth: the former 59 moves to 58a, a
    # section 5 wrapper is inserted, and a new 59 is quoted beneath it.
    article_59 = next(row for row in report.rows if row.target_label == "59")
    assert article_59.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_59.residual_ids == ()
    assert all(
        "ch.replay_audit.section_rebirth_compound_insert.v1"
        in agreement.comparison_rule_ids
        for agreement in article_59.agreements
    )
    assert not any(
        row.target_label == "61"
        and row.status is CHReplayAuditStatus.BLOCKED_ADMISSION
        for row in report.rows
    )

    projection = report.to_jsonable()
    assert projection["error_rate"] == f"0/{report.replayable_group_count}"
    assert projection["zero_error_replayable"] is True
    assert projection["replay_authorized"] is False
    assert {row.status for row in report.rows} == {CHReplayAuditStatus.COMPARED_EXACT}
    assert all(row.to_jsonable()["status"] == "compared_exact" for row in report.rows)
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_EXACT")
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_DIVERGENT")
