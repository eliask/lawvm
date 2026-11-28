import hashlib
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.text_instruction_scope import canonical_text_hash
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.fi_machine_cue_account import (
    FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED,
    FI_DRAFT_HUMAN_ATTESTATION_MISSING,
    FiCueAccountError,
    FiCueAccountRejection,
    FiCueFamily,
    FiMachineCueAccount,
    FiSpanKind,
    build_fi_2000_1021_machine_cue_account,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FiOccurrenceScope,
    build_fi_2000_1021_occurrence_scope,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.mutation_boundary_proof_projector import (
    mutation_boundary_proof_rows,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks

def _staged():
    staged = get_corpus_store().read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert staged.authority().source_admission is not None
    return staged


def _occurrence() -> FiOccurrenceScope:
    staged = _staged()
    result = build_fi_2000_1021_occurrence_scope(
        staged.value.data,
        staged_source_witness=staged.evidence.witnesses[0],
        source_admission=staged.authority().source_admission,
    )
    assert type(result) is FiOccurrenceScope
    return result


def _account() -> FiMachineCueAccount:
    staged = _staged()
    result = build_fi_2000_1021_machine_cue_account(staged.value.data, _occurrence())
    assert type(result) is FiMachineCueAccount
    return result


def test_real_pinned_span_and_cue_ledgers_reconcile_without_authority() -> None:
    account = _account()
    assert account.supplied_machine_cue_inventory_reconciled
    assert account.recompute_account_root() == account.cue_account_root
    assert account.issues == ()
    assert account.shortfall_cue_ids == ()
    assert account.surplus_cue_ids == ()
    assert len(account.cues) == 14
    assert len(account.declared_cue_ids) == 14
    assert not account.authorizes_mutation
    assert not account.grants_execution_permit
    assert not account.effect_execution_authorization
    assert not account.proves_candidate_population_complete
    assert not account.reliance_denominator_eligible
    assert {row.code for row in account.residuals} == {
        FI_DRAFT_HUMAN_ATTESTATION_MISSING,
        FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED,
    }


def test_total_span_ledger_partitions_all_227_source_characters() -> None:
    account = _account()
    assert account.spans[0].span.start == 0
    assert account.spans[-1].span.end == 227
    assert all(
        left.span.end == right.span.start
        for left, right in zip(account.spans, account.spans[1:], strict=False)
    )
    assert "".join(row.text for row in account.spans) == account.source_text
    assert {row.origin for row in account.spans} == {
        "block.text",
        "i[0].text",
        "i[0].tail",
        "affectedDocument[1].text",
        "affectedDocument[1].tail",
    }
    lexical = [row for row in account.spans if row.kind is FiSpanKind.LEXICAL]
    assert len(lexical) == len(account.cues) == 14


def test_canonical_lexer_coordinates_are_explicitly_crosswalked_to_source() -> None:
    account = _account()
    verb = account.cues[0]
    section_two = next(
        row
        for row in account.cues
        if row.surface == "2" and row.family is FiCueFamily.NUMERAL_SURFACE
    )
    assert (verb.normalized_span.start, verb.normalized_span.end) == (0, 9)
    assert (verb.source_span.start, verb.source_span.end) == (25, 34)
    assert (section_two.normalized_span.start, section_two.normalized_span.end) == (
        92,
        93,
    )
    assert (section_two.source_span.start, section_two.source_span.end) == (190, 191)
    counts = dict(account.family_counts)
    assert set(counts) == {family.value for family in FiCueFamily}
    assert counts[FiCueFamily.RANGE_SEPARATOR_SURFACE.value] == 0


def test_builder_rejects_xml_bytes_not_owned_by_occurrence_scope() -> None:
    staged = _staged()
    altered = staged.value.data.replace(b"<meta>", b"<!--different manifestation--><meta>", 1)
    result = build_fi_2000_1021_machine_cue_account(altered, _occurrence())
    assert type(result) is FiCueAccountRejection
    assert result.code == "fi_pilot_cue_xml_occurrence_root_mismatch"
    assert result.source_root == f"sha256:{hashlib.sha256(altered).hexdigest()}"
    assert not result.authorizes_mutation


def test_declared_observed_shortfall_and_surplus_are_symmetric() -> None:
    account = _account()
    short = replace(account, cues=account.cues[:-1])
    assert not short.supplied_machine_cue_inventory_reconciled
    assert short.shortfall_cue_ids
    assert not short.surplus_cue_ids

    extra = replace(account, cues=(*account.cues, account.cues[-1]))
    assert not extra.supplied_machine_cue_inventory_reconciled
    assert extra.surplus_cue_ids
    assert not extra.shortfall_cue_ids


def test_complete_cue_shape_and_total_span_ledger_are_jointly_checked() -> None:
    account = _account()
    forged = replace(account.cues[0], surface="FORGED-SURFACE")
    changed = replace(account, cues=(forged, *account.cues[1:]))
    assert not changed.supplied_machine_cue_inventory_reconciled
    assert changed.shortfall_cue_ids
    assert changed.surplus_cue_ids
    assert any("cue_slice_mismatch" in issue for issue in changed.issues)


def test_post_construction_tampering_fails_live_recomputation() -> None:
    account = _account()
    object.__setattr__(account, "source_text", "tampered")
    assert not account.supplied_machine_cue_inventory_reconciled
    with pytest.raises(FiCueAccountError, match="source_text_hash is stale"):
        account.recompute_account_root()


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("shortfall_cue_ids", ("sha256:" + "0" * 64,)),
        ("surplus_cue_ids", ("sha256:" + "1" * 64,)),
        ("issues", ("forged-visible-issue",)),
    ),
)
def test_cached_reconciliation_rows_cannot_be_tampered(
    field: str,
    value: tuple[str, ...],
) -> None:
    account = _account()
    object.__setattr__(account, field, value)
    assert not account.supplied_machine_cue_inventory_reconciled


def test_whitespace_reconstruction_cannot_remint_text_under_pinned_xml_root() -> None:
    account = _account()
    changed_text = " " + account.source_text[1:]
    changed_first_span = replace(
        account.spans[0],
        text=" " + account.spans[0].text[1:],
    )
    with pytest.raises(FiCueAccountError, match="differs from the pinned text"):
        replace(
            account,
            source_text=changed_text,
            source_text_hash=canonical_text_hash(changed_text),
            spans=(changed_first_span, *account.spans[1:]),
        )


def test_account_graph_contains_no_candidate_or_authority_carrier() -> None:
    rendered = repr(_account())
    assert "CandidateRecord" not in rendered
    assert "CandidateSet" not in rendered
    assert "ExecutionAuthorization" not in rendered
    assert "effect_execution_authorization=True" not in rendered
    assert "grants_execution_permit=True" not in rendered


def test_real_replay_boundary_proof_has_source_bound_nonpositional_identity() -> None:
    replay_meta: dict[str, object] = {}
    replay_xml(
        request=ReplayXmlRequest(
            parent_id="1995/283",
            mode="legal_pit",
            as_of="2000-12-07",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(replay_meta_out=replay_meta),
    )

    proof_rows = cast("list[dict[str, Any]]", replay_meta["proof_rows"])
    draft_rows = [
        row
        for row in proof_rows
        if row.get("source_artifact_id") == "2000/1021"
    ]
    assert len(draft_rows) == 1
    proof = draft_rows[0]
    assert str(proof["proof_id"]).startswith(
        "fi:1995/283:mutation-boundary:v2:sha256:"
    )
    assert proof["identity_schema"] == "lawvm.fi.mutation_boundary_proof_id.v2"
    assert proof["legacy_proof_ids"] == [
        "fi:1995/283:mutation-boundary:3:op_0"
    ]
    assert proof["operation_id_role"] == "source_local_witness_not_projection_key"
    assert proof["operation_id"] == "op_0"
    assert proof["action"] == "replace"
    assert proof["operation_parse_witness"]["rule_id"] == "fi.section_ref"
    assert proof["operation_parse_witness"]["source_span"] is not None
    assert proof["boundary_proof_status"] == "proved"
    assert proof["changed_paths"] == ["hcontainer/section:2"]
    assert proof["unexplained_changed_paths"] == []
    assert "mutation_boundary_report_as_replay_authorization" in proof[
        "forbidden_shortcuts"
    ]

    invariant_reports = cast(
        "list[dict[str, Any]]",
        replay_meta["apply_mutation_invariant_reports"],
    )
    draft_report = next(
        row for row in invariant_reports if row["source_statute"] == "2000/1021"
    )
    assert draft_report["operation_parse_witness"] == proof[
        "operation_parse_witness"
    ]
    dummy = {
        "op_id": "earlier-positional-op",
        "source_statute": "1990/1",
        "action": "replace",
        "intrinsic_operation_id": "fi-op:v1:dummy-earlier-operation",
        "helper": "apply_op",
        "outcome": "applied",
        "changed_paths": [[['section', '99']]],
        "allowed_roots": [[['section', '99']]],
    }
    perturbed_rows = mutation_boundary_proof_rows(
        (dummy, draft_report),
        statute_id="1995/283",
    )
    perturbed_pilot = next(
        row
        for row in perturbed_rows
        if row.get("source_artifact_id") == "2000/1021"
    )
    assert perturbed_pilot["proof_id"] == proof["proof_id"]
    assert perturbed_pilot["legacy_proof_ids"] != proof["legacy_proof_ids"]

    renumbered_local_op = dict(draft_report)
    renumbered_local_op["op_id"] = "op_99"
    [renumbered_proof] = mutation_boundary_proof_rows(
        (renumbered_local_op,),
        statute_id="1995/283",
    )
    assert renumbered_proof["proof_id"] == proof["proof_id"]
    assert renumbered_proof["legacy_proof_ids"] != proof["legacy_proof_ids"]
