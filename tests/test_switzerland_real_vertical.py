import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from lawvm.corpus_store import resolve_data_path
from lawvm.switzerland.acquisition import resolve_ch_farchive_path
from lawvm.switzerland.alignment import build_alignment
from lawvm.switzerland.amendment_surface import CHCandidateDisposition
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.switzerland.cross_language_admission import (
    CHAdmissionDisposition,
    CHSourceBoundAdmissionRequest,
    admit_source_bound_cross_language,
)
from lawvm.switzerland.dry_run import CHExpressionState
from lawvm.switzerland.evidence import build_evidence_packet, build_replay_evidence_projection
from lawvm.switzerland.agreement import CHAgreementRelation
from lawvm.switzerland.expected_expression import evaluate_swiss_expression
from lawvm.switzerland.identity import adapt_expression_ref, adapt_work_ref
from lawvm.switzerland.lowering import lower_admitted_operation
from lawvm.switzerland.parsers.de import parse_de_document
from lawvm.switzerland.parsers.fr import parse_fr_document
from lawvm.switzerland.parsers.it import parse_it_document
from lawvm.switzerland.replay import dry_run_admitted_operations
from lawvm.switzerland.source_tree import CHSourceUnitKind, parse_source_document
from lawvm.switzerland.source_dossier import build_source_dossier
from lawvm.switzerland.source_units import CHAddressResolutionStatus, CHSourceUnitIndex
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHConsolidationVersion,
    CHImpactWitness,
    CHLanguage,
    CHLanguageArtifactSet,
    CHManifestationRelation,
    CHSourceRole,
    CHTransitionBundle,
    CHTransitionKey,
)
from tests._switzerland_test_support import archive_has_manifest_artifacts

_CH_ARCHIVE = resolve_ch_farchive_path()[0]

pytestmark = pytest.mark.skipif(
    not (
        archive_has_manifest_artifacts(
            _CH_ARCHIVE,
            (
                resolve_data_path(
                    "switzerland",
                    "epochs",
                    "20260812-oc-2025-178-html",
                    "manifests",
                    "artifact_manifest.jsonl",
                ),
                resolve_data_path(
                    "switzerland",
                    "epochs",
                    "20260812-cc-1984-1122-20250101-current",
                    "manifests",
                    "artifact_manifest.jsonl",
                ),
                resolve_data_path(
                    "switzerland",
                    "epochs",
                    "20260812-cc-1984-1122-20250401-current",
                    "manifests",
                    "artifact_manifest.jsonl",
                ),
            ),
            artifact_roles=frozenset({"official_xml", "official_rendered", "classified_xml"}),
        )
    ),
    reason="archived Swiss OC/CC vertical fixture bytes are not present",
)

farchive = pytest.importorskip("farchive")

_OC_MANIFEST = resolve_data_path(
    "switzerland",
    "epochs",
    "20260812-oc-2025-178-html",
    "manifests",
    "artifact_manifest.jsonl",
)
_CC_MANIFEST = resolve_data_path(
    "switzerland",
    "epochs",
    "20260812-cc-1984-1122-20250101-current",
    "manifests",
    "artifact_manifest.jsonl",
)
_CC_AFTER_MANIFEST = resolve_data_path(
    "switzerland",
    "epochs",
    "20260812-cc-1984-1122-20250401-current",
    "manifests",
    "artifact_manifest.jsonl",
)
_TARGET_WORK_URI = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"


def _artifacts(path: Path, role: CHArtifactRole) -> dict[CHLanguage, CHArtifactWitness]:
    rows: dict[CHLanguage, CHArtifactWitness] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)
        if raw.get("artifact_role") != role.value:
            continue
        artifact = CHArtifactWitness(
            work_uri=raw["work_uri"],
            expression_uri=raw["expression_uri"],
            manifestation_uri=raw["manifestation_uri"],
            exemplar_uri=raw["exemplar_uri"],
            exemplar_relation=CHManifestationRelation(raw["exemplar_relation"]),
            language=CHLanguage(raw["language"]),
            media_type=raw["media_type"],
            source_role=CHSourceRole(raw["source_role"]),
            artifact_role=CHArtifactRole(raw["artifact_role"]),
            retrieved_at=raw["retrieved_at"],
            archive_locator=raw["archive_locator"],
            sha256=raw["sha256"],
            byte_length=raw["byte_length"],
        )
        rows[artifact.language] = artifact
    return rows


def test_real_oc_cc_art24_three_language_vertical_slice() -> None:
    archive = farchive.Farchive(str(_CH_ARCHIVE), readonly=True)
    try:
        oc_artifacts = _artifacts(_OC_MANIFEST, CHArtifactRole.OFFICIAL_XML)
        oc_rendered = _artifacts(_OC_MANIFEST, CHArtifactRole.OFFICIAL_RENDERED)
        cc_artifacts = _artifacts(_CC_MANIFEST, CHArtifactRole.CLASSIFIED_XML)
        cc_after_artifacts = _artifacts(_CC_AFTER_MANIFEST, CHArtifactRole.CLASSIFIED_XML)
        oc_documents = {
            language: parse_source_document(artifact, archive.get(artifact.archive_locator))
            for language, artifact in oc_artifacts.items()
        }
        cc_documents = {
            language: parse_source_document(artifact, archive.get(artifact.archive_locator))
            for language, artifact in cc_artifacts.items()
        }
        cc_after_documents = {
            language: parse_source_document(artifact, archive.get(artifact.archive_locator))
            for language, artifact in cc_after_artifacts.items()
        }
        resolutions = {
            language: CHSourceUnitIndex.build(document).unique_address_for_label(
                kind=CHSourceUnitKind.SECTION,
                label="24",
            )
            for language, document in cc_documents.items()
        }
        assert all(item.status is CHAddressResolutionStatus.RESOLVED for item in resolutions.values())
        work = adapt_work_ref(_TARGET_WORK_URI)
        parsers = {
            CHLanguage.DE: parse_de_document,
            CHLanguage.FR: parse_fr_document,
            CHLanguage.IT: parse_it_document,
        }
        accounts = tuple(
            parsers[language](
                oc_documents[language], target_work=work, effect_date=date(2025, 4, 1),
                before_document=cc_documents[language],
            )
            .select_target_label("24", address=resolutions[language].address)
            .selected
            for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        )
        alignment = build_alignment(
            accounts,
            work_id=work.canonical_id,
            legal_time_scope="2025-04-01",
        )

        before_version_uri = f"{_TARGET_WORK_URI}/20250101"
        after_version_uri = f"{_TARGET_WORK_URI}/20250401"
        before_version = CHConsolidationVersion(
            version_uri=before_version_uri,
            abstract_uri=_TARGET_WORK_URI,
            applicable_from=date(2025, 1, 1),
            applicable_through=date(2025, 3, 31),
            published=date(2025, 1, 1),
            expression_artifact_ids=tuple(artifact.artifact_id for artifact in cc_artifacts.values()),
        )
        after_version = CHConsolidationVersion(
            version_uri=after_version_uri,
            abstract_uri=_TARGET_WORK_URI,
            applicable_from=date(2025, 4, 1),
            applicable_through=None,
            published=date(2025, 4, 1),
            expression_artifact_ids=tuple(artifact.artifact_id for artifact in cc_after_artifacts.values()),
        )
        impact = CHImpactWitness(
            impact_uri=f"{oc_artifacts[CHLanguage.DE].work_uri}/legal-analysis/LegalResourceImpact/vertical-art24",
            source_node_uri=f"{oc_artifacts[CHLanguage.DE].work_uri}/lvl_I",
            source_work_uri=oc_artifacts[CHLanguage.DE].work_uri,
            target_node_uri=f"{_TARGET_WORK_URI}/article/24",
            target_work_uri=_TARGET_WORK_URI,
            impact_date=date(2025, 4, 1),
            impact_type_uri="https://fedlex.data.admin.ch/vocabulary/impact-type/amendment",
            impact_type_label="amendment",
            information_source_uri="https://fedlex.data.admin.ch/vocabulary/information-source/data-from-legiconso",
            consolidated_by_uri=after_version_uri,
            historical_impact=False,
            target_subdivision_type="https://fedlex.data.admin.ch/vocabulary/subdivision-type/art",
            target_subdivision_label="24",
            raw_response_locator="farchive://ch/real-vertical/impact-art24",
        )
        key = CHTransitionKey(_TARGET_WORK_URI, after_version_uri, date(2025, 4, 1))
        source_sets = tuple(
            CHLanguageArtifactSet(
                language,
                (oc_artifacts[language], oc_rendered[language]),
            )
            for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        )
        bundle = CHTransitionBundle(
            key=key,
            impact_witnesses=(impact,),
            affecting_publications=tuple(
                artifact
                for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
                for artifact in (oc_artifacts[language], oc_rendered[language])
            ),
            before_expressions=tuple(
                CHLanguageArtifactSet(language, (cc_artifacts[language],))
                for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
            ),
            after_expressions=tuple(
                CHLanguageArtifactSet(language, (cc_after_artifacts[language],))
                for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
            ),
            source_expressions=source_sets,
            source_complete=True,
            before_version=before_version,
            after_version=after_version,
        )
        dossier = build_source_dossier(bundle, archive)
        assert dossier.source_complete
        assert dossier.profile_complete
        assert all(cell.status.value == "present" for cell in dossier.cells)

        policy_results = tuple(
            evaluate_swiss_expression(
                work_id=account.expression.work.canonical_id,
                work_kind=account.expression.work.work_kind,
                work_subkind=None,
                work_date=date(2025, 4, 1),
                expression_role="authentic_enacted_text",
                language=account.expression.language,
                source_presence_status="present",
                strict=False,
            )
            for account in accounts
        )
        admission = admit_source_bound_cross_language(
            CHSourceBoundAdmissionRequest(
                dossier=dossier,
                accounts=accounts,
                alignment=alignment,
                impact_id=impact.impact_id,
                policy_results=policy_results,
            )
        )
        assert admission.disposition is CHAdmissionDisposition.ADMITTED
        assert admission.occurrence is not None
        assert admission.occurrence.source_binding is not None
        assert admission.occurrence.core.affecting_work.canonical_id == accounts[0].expression.work.canonical_id
        lowered = lower_admitted_operation(admission)
        states = tuple(
            CHExpressionState.from_root(account.expression, cc_documents[language].to_ir_node())
            for language, account in zip(
                (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True
            )
        )
        replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))
        assert replay.clean
        assert len(replay.expression_states) == 3
        assert len({state.state_root for state in replay.expression_states}) == 3

        forged_accounts = []
        for account in accounts:
            original, = account.ready_candidates
            assert original.payload is not None
            fabricated_node = replace(original.payload.ir_node(), text="Fabricated Article 24.", children=())
            fabricated = replace(original.payload, _ir_node=fabricated_node)
            forged_accounts.append(replace(account, candidates=(replace(original, payload=fabricated),)))
        forged = tuple(forged_accounts)
        forged_admission = admit_source_bound_cross_language(CHSourceBoundAdmissionRequest(
            dossier=dossier, accounts=forged,
            alignment=build_alignment(forged, work_id=work.canonical_id, legal_time_scope="2025-04-01"),
            impact_id=impact.impact_id, policy_results=policy_results,
        ))
        assert forged_admission.occurrence is None
        assert all(
            f"ch.admission.occurrence.native_source_unproved:{language.value}" in forged_admission.blocking_reasons
            for language in parsers
        )

        wrong_manifestation_candidate = replace(
            accounts[0].ready_candidates[0],
            source_manifestation_id=f"{accounts[0].ready_candidates[0].source_manifestation_id}/wrong",
        )
        wrong_manifestation_account = replace(accounts[0], candidates=(wrong_manifestation_candidate,))
        wrong_manifestation_accounts = (wrong_manifestation_account, *accounts[1:])
        wrong_manifestation_admission = admit_source_bound_cross_language(
            CHSourceBoundAdmissionRequest(
                dossier=dossier,
                accounts=wrong_manifestation_accounts,
                alignment=build_alignment(
                    wrong_manifestation_accounts,
                    work_id=work.canonical_id,
                    legal_time_scope="2025-04-01",
                ),
                impact_id=impact.impact_id,
                policy_results=policy_results,
            )
        )
        assert wrong_manifestation_admission.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
        assert any("manifestation_mismatch:de" in reason for reason in wrong_manifestation_admission.blocking_reasons)

        foreign_expression = adapt_expression_ref(
            "https://fedlex.data.admin.ch/eli/oc/2025/foreign",
            CHLanguage.DE,
        )
        foreign_candidate = replace(
            accounts[0].ready_candidates[0],
            expression=foreign_expression,
        )
        foreign_account = replace(
            accounts[0],
            expression=foreign_expression,
            candidates=(foreign_candidate,),
        )
        foreign_accounts = (foreign_account, *accounts[1:])
        foreign_policy_results = (
            replace(policy_results[0], work_id=foreign_expression.work.canonical_id),
            *policy_results[1:],
        )
        foreign_admission = admit_source_bound_cross_language(
            CHSourceBoundAdmissionRequest(
                dossier=dossier,
                accounts=foreign_accounts,
                alignment=build_alignment(
                    foreign_accounts,
                    work_id=work.canonical_id,
                    legal_time_scope="2025-04-01",
                ),
                impact_id=impact.impact_id,
                policy_results=foreign_policy_results,
            )
        )
        assert foreign_admission.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
        assert any("source_work_mismatch:de" in reason for reason in foreign_admission.blocking_reasons)

        swapped_alignment = build_alignment(
            accounts,
            work_id="ch:cc:foreign-target",
            legal_time_scope="2025-04-01",
        )
        swapped_admission = admit_source_bound_cross_language(
            CHSourceBoundAdmissionRequest(
                dossier=dossier,
                accounts=accounts,
                alignment=swapped_alignment,
                impact_id=impact.impact_id,
                policy_results=policy_results,
            )
        )
        assert swapped_admission.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
        assert "ch.admission.occurrence.alignment_target_mismatch" in swapped_admission.blocking_reasons

        observed_roots = {
            account.expression.derived_id(): structural_subtree_hash(
                cc_after_documents[language].to_ir_node()
            )
            for account, language in zip(
                accounts,
                (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT),
                strict=True,
            )
        }
        evidence = build_replay_evidence_projection(
            replay,
            observed_state_roots=observed_roots,
        )
        assert len(evidence.expression_rows) == 3
        for row in evidence.expression_rows:
            agreement = row.agreement
            assert agreement is not None
            assert agreement.relation is not CHAgreementRelation.UNCHECKABLE
        packet = build_evidence_packet(
            dossier,
            alignment=alignment,
            admission=admission,
            replay=replay,
        )
        packet_json = packet.to_jsonable()
        binding_json = cast(dict[str, object], packet_json["occurrence_source_binding"])
        assert binding_json["impact_id"] == impact.impact_id
        assert binding_json["replay_authorized"] is False
        alignment_json = cast(dict[str, object], packet_json["alignment"])
        assert alignment_json["relation"] == "exact"
        alignment_partition = cast(list[dict[str, object]], alignment_json["partition"])
        assert len(alignment_partition) == 3
        assert all(row["proof_refs"] for row in alignment_partition)
        assert evidence.to_jsonable()["replay_authorized"] is False
    finally:
        archive.close()


def test_real_oc_article_reference_scanner_preserves_suffix_and_multi_target_residual() -> None:
    """The real OC amendment contains both suffixed and multi-target labels."""

    archive = farchive.Farchive(str(_CH_ARCHIVE), readonly=True)
    try:
        oc_artifacts = _artifacts(_OC_MANIFEST, CHArtifactRole.OFFICIAL_XML)
        work = adapt_work_ref(_TARGET_WORK_URI)
        parsers = {
            CHLanguage.DE: parse_de_document,
            CHLanguage.FR: parse_fr_document,
            CHLanguage.IT: parse_it_document,
        }
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
            artifact = oc_artifacts[language]
            document = parse_source_document(artifact, archive.get(artifact.archive_locator))
            account = parsers[language](document, target_work=work, effect_date=date(2025, 4, 1))
            suffix = next(
                candidate
                for candidate in account.candidates
                if "32dbis" in candidate.clause.text
            )
            assert suffix.target_candidates
            assert suffix.target_candidates[0].address.path == (("section", "32dbis"),)
            assert f"ch.parser.{language.value}.target_unresolved" not in suffix.residual_ids

            multi = next(
                candidate
                for candidate in account.candidates
                if "35b" in candidate.clause.text and "35bbis" in candidate.clause.text
            )
            assert multi.disposition is CHCandidateDisposition.PATHOLOGY
            assert multi.target_candidates == ()
            assert set(multi.residual_ids) == {
                f"ch.parser.{language.value}.target_ambiguous",
                f"ch.parser.{language.value}.repeal_frame_unproved",
            }
            assert all(candidate.clause.unit_id != multi.clause.unit_id for candidate in account.ready_candidates)
    finally:
        archive.close()
