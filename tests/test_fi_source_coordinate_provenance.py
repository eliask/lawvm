"""Bounded tests for Finland source-coordinate provenance."""

import dataclasses
import hashlib
import os
from dataclasses import fields, replace
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.corpus import get_corpus
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulationRequest,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelectionStatus,
    get_johtolause,
    get_johtolause_source_selection_from_tree,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateFormulaRole,
    FinlandSourceCoordinateRelation,
    FinlandSourceCoordinateStatus,
    FinlandSourceCoordinateTerminalCode,
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_coordinate_provenance import _scan_selected_xml
from lawvm.substrate.source import (
    Availability,
    LogicalKind,
    Locator,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

_STATUTE_ID = "2026/87"
_CLAUSE = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"


def _xml(clause: str = _CLAUSE) -> bytes:
    return (
        "<root><act><preamble><formula name=\"enactingClause\"><blockContainer>"
        f"<block name=\"substitutions\">{clause}</block>"
        "</blockContainer></formula></preamble></act>"
        "<docTitle>3 ja 4 §</docTitle></root>"
    ).encode()


def _witness(raw: bytes, statute_id: str = _STATUTE_ID) -> SourceWitnessRecord:
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    locator = f"finlex://source/{statute_id}"
    record = SourceRecord(
        jurisdiction="fi",
        keeper="test-farchive",
        logical_kind=LogicalKind.ACT_XML,
        logical_key=statute_id,
        work_id_hint=statute_id,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=digest,
        media_type="application/xml",
        fetched_at="not-recorded",
        locator=Locator("farchive", locator, len(raw)),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    unit = SourceUnit(
        manifestation_id=manifestation.manifestation_id(),
        source_record_id=record.source_record_id(),
        work_id=statute_id,
        source_role=SourceRole.AMENDMENT,
        extraction_profile="fi_test_amendment_xml",
        canonical_text=raw.decode("utf-8"),
        source_locator=SourceLocatorRef(
            jurisdiction="fi",
            artifact_kind="amendment_xml",
            source_id=statute_id,
            quote_hash=digest,
            normalization_policy="whole_xml_test_witness",
        ),
    )
    lane = SourceLaneSelectionEvidence(
        rule_id="fi.test.source_witness",
        phase="acquire",
        reason="test source lane supplied the selected amendment bytes",
        selected_lane="test-farchive",
        selected_locator=locator,
        attempts=(
            SourceLaneAttempt(
                lane="test-farchive",
                locator=locator,
                lane_attempt_status="selected",
            ),
        ),
    )
    return SourceWitnessRecord(
        source_record=record,
        source_unit=unit,
        manifestation=manifestation,
        lane_selection=lane,
    )


def _inputs(raw: bytes, clause: str = _CLAUSE):
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))
    parsed = parse_clause(
        clause,
        statute_id=_STATUTE_ID,
        source_expression_request=(
            SourceExpressionPopulationRequest.exact_whole_section_replace(
                statute_id=_STATUTE_ID,
            )
        ),
    )
    assert parsed.parser_evidence is not None
    assert parsed.source_expression_population is not None
    return _witness(raw), selection, parsed


def _run(raw: bytes, clause: str = _CLAUSE):
    witness, selection, parsed = _inputs(raw, clause)
    return build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )


def _codes(observation) -> set[FinlandSourceCoordinateTerminalCode]:
    return {terminal.code for terminal in observation.terminals}


def test_exact_coordinate_join_is_structurally_selected_and_non_authorizing() -> None:
    observation = _run(_xml())

    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.terminals == ()
    assert observation.coverage.total == 1
    assert observation.coverage.owned == 1
    assert observation.authorizes_mutation is False
    assert observation.provenance is not None
    assert (
        observation.source_expression_observation_root
        == observation.provenance.source_expression_observation_root
    )
    assert observation.provenance.expression_source_byte_span_contiguous is not None
    assert observation.provenance.formula_role is FinlandSourceCoordinateFormulaRole.ENACTING_CLAUSE
    assert observation.provenance.source_relation is FinlandSourceCoordinateRelation.SELECTED_FORMULA_SUBSTITUTIONS_BLOCK
    assert observation.provenance.members[0].label == "3"
    assert observation.provenance.members[1].label == "4"
    assert observation.provenance.formula_xml_path[-1] == ("formula", "0")
    assert observation.provenance.block_xml_path[-1] == ("block", "0")


def test_nested_markup_produces_noncontiguous_coordinate_segments() -> None:
    source_clause = "muutetaan asetuksen (127/2023) 3 <i></i> ja 4 § seuraavasti:"
    observation = _run(_xml(source_clause), _CLAUSE)

    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.provenance is not None
    assert observation.provenance.expression_source_byte_span_contiguous is None
    assert len(observation.provenance.expression_source_byte_span.segments) >= 2


def test_numeric_entities_are_mapped_without_phrase_search() -> None:
    clause = "muutetaan asetuksen (127/2023) 3 &#x6a;&#97; 4 § seuraavasti:"
    parser_clause = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
    observation = _run(_xml(clause), parser_clause)

    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.provenance is not None
    assert len(observation.provenance.expression_source_byte_span.segments) >= 1


def test_utf8_and_crlf_coordinates_are_reversible() -> None:
    source_clause = "\r\n" + _CLAUSE + "\r\n"
    observation = _run(_xml(source_clause), _CLAUSE)

    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.provenance is not None
    assert observation.provenance.expression_source_byte_span_contiguous is not None


def test_acquisition_withholds_ambiguous_structural_selection() -> None:
    raw = (
        b"<root><act><preamble><formula name=\"enactingClause\"><blockContainer>"
        b"<block name=\"substitutions\">one</block>"
        b"<block name=\"substitutions\">two</block>"
        b"</blockContainer></formula></preamble></act></root>"
    )
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))

    assert selection.selection_status is FinlandOperativeClauseSelectionStatus.WITHHELD
    assert selection.candidate_count == 2


def test_acquisition_counts_all_operative_block_families() -> None:
    raw = (
        b"<root><act><preamble><formula name=\"enactingClause\"><blockContainer>"
        b"<block name=\"substitutions\">one</block>"
        b"<block name=\"repeals\">two</block>"
        b"</blockContainer></formula></preamble></act></root>"
    )
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))

    assert selection.selection_status is FinlandOperativeClauseSelectionStatus.WITHHELD
    assert selection.candidate_count == 2


def test_namespace_expanded_selection_paths_are_consumed_exactly() -> None:
    raw = (
        '<root xmlns="urn:finlex"><act><preamble><formula name="enactingClause">'
        "<blockContainer><block name=\"substitutions\">"
        f"{_CLAUSE}</block></blockContainer></formula></preamble></act></root>"
    ).encode()
    observation = _run(raw)

    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.provenance is not None
    assert observation.provenance.formula_xml_path[-1] == ("{urn:finlex}formula", "0")
    assert observation.provenance.block_xml_path[-1] == ("{urn:finlex}block", "0")


def test_selection_path_is_not_caller_authority() -> None:
    raw = _xml()
    witness, selection, parsed = _inputs(raw)
    forged = replace(selection, block_xml_path=selection.block_container_xml_path)

    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=forged,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )

    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH in _codes(observation)


def test_selection_rule_and_profile_are_bound_before_coordinates() -> None:
    witness, selection, parsed = _inputs(_xml())
    forged_selection = replace(selection, rule_id="caller_selected_path")
    rule_observation = build_finland_source_coordinate_provenance(
        raw_bytes=_xml(),
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=forged_selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    assert rule_observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH in _codes(rule_observation)

    with pytest.raises(ValueError, match="exact source-expression profile"):
        replace(
            parsed.source_expression_population,
            request=replace(
                parsed.source_expression_population.request,
                expected_labels=("3", "5"),
            ),
        )


@pytest.mark.parametrize("tamper_nested", (False, True))
def test_population_liveness_is_checked_before_coordinate_field_reads(
    tamper_nested: bool,
) -> None:
    raw = _xml()
    witness, selection, parsed = _inputs(raw)
    population = parsed.source_expression_population
    assert population is not None
    if tamper_nested:
        object.__setattr__(population.observed_expressions[0], "chapter_scope", object())
    else:
        object.__setattr__(population, "observation_root", "sha256:" + "0" * 64)

    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=population,
    )

    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD in _codes(
        observation
    )


def test_parser_decline_and_source_request_mismatch_are_typed() -> None:
    witness, selection, parsed = _inputs(_xml())
    declined = build_finland_source_coordinate_provenance(
        raw_bytes=_xml(),
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
        parser_lane="legacy_reference_fallback",
    )
    assert declined.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.PARSER_DECLINED in _codes(declined)

    mismatched = replace(
        parsed.source_expression_population,
        request=replace(parsed.source_expression_population.request, statute_id="2023/127"),
    )
    request_mismatch = build_finland_source_coordinate_provenance(
        raw_bytes=_xml(),
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=mismatched,
    )
    assert request_mismatch.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.SOURCE_REQUEST_MISMATCH in _codes(request_mismatch)


def test_tampered_witness_and_revision_are_withheld() -> None:
    raw = _xml()
    witness, selection, parsed = _inputs(raw)
    forged_manifestation = replace(
        witness.manifestation,
        source_record_id="sha256:" + "0" * 64,
    )
    forged_witness = replace(witness, manifestation=forged_manifestation)
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=forged_witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.SOURCE_WITNESS_RESIDUAL in _codes(observation)
    assert observation.source_expression_observation_root == parsed.source_expression_population.observation_root

    changed = raw.replace(b"2023", b"2024", 1)
    changed_observation = build_finland_source_coordinate_provenance(
        raw_bytes=changed,
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    assert changed_observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.SOURCE_REVISION_MISMATCH in _codes(changed_observation)
    assert changed_observation.source_expression_observation_root == parsed.source_expression_population.observation_root


@pytest.mark.parametrize(
    ("raw", "code"),
    (
        (b"<root><formula>", FinlandSourceCoordinateTerminalCode.XML_MALFORMED),
        (
            b"<!DOCTYPE root [<!ENTITY x 'x'>]><root></root>",
            FinlandSourceCoordinateTerminalCode.XML_DTD_ENTITY,
        ),
    ),
)
def test_xml_failures_are_typed(raw: bytes, code: FinlandSourceCoordinateTerminalCode) -> None:
    valid = _xml()
    _, selection, parsed = _inputs(valid)
    malformed_witness = _witness(raw)
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=malformed_witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert code in _codes(observation)


def test_withheld_population_is_not_filled_by_parser_derived_observation() -> None:
    # The maintained parse may derive one whole-clause observation. That
    # observation stays inert at this seam: an explicit None is withheld, not
    # silently replaced by the parser's producer-derived population.
    baseline = parse_clause(_CLAUSE, statute_id=_STATUTE_ID)
    assert baseline.source_expression_population is not None
    witness, selection, parsed = _inputs(_xml())
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=_xml(),
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=None,
    )
    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD in _codes(observation)


@pytest.mark.parametrize(
    "xml_fragment",
    (
        "<act><preamble><formula name=\"enactingClause\"><wrapper>"
        "<blockContainer><block name=\"substitutions\">CLAUSE</block>"
        "</blockContainer></wrapper></formula></preamble></act>",
        "<act><attachment><formula name=\"enactingClause\"><blockContainer>"
        "<block name=\"substitutions\">CLAUSE</block></blockContainer>"
        "</formula></attachment></act>",
    ),
)
def test_unproven_wrapper_and_attachment_contexts_are_withheld(xml_fragment: str) -> None:
    raw = ("<root>" + xml_fragment.replace("CLAUSE", _CLAUSE) + "</root>").encode()
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))

    assert selection.selection_status is FinlandOperativeClauseSelectionStatus.WITHHELD


def test_qualified_name_attributes_do_not_verify_stale_unqualified_selection() -> None:
    valid = _xml()
    witness, selection, parsed = _inputs(valid)
    raw = (
        valid.replace(b"<root>", b'<root xmlns:x="urn:attributes">')
        .replace(b'name="enactingClause"', b'x:name="enactingClause"')
        .replace(b'name="substitutions"', b'x:name="substitutions"')
    )
    assert (
        get_johtolause_source_selection_from_tree(parse_corpus_xml(raw)).selection_status
        is FinlandOperativeClauseSelectionStatus.WITHHELD
    )
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=_witness(raw),
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )

    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING in _codes(observation)


def test_qualified_name_collisions_are_withheld_by_acquisition() -> None:
    raw = (
        _xml()
        .replace(b"<root>", b'<root xmlns:x="urn:attributes">')
        .replace(
            b'name="enactingClause"',
            b'name="enactingClause" x:name="otherClause"',
        )
        .replace(
            b'name="substitutions"',
            b'name="substitutions" x:name="otherBlock"',
        )
    )
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))

    assert selection.selection_status is FinlandOperativeClauseSelectionStatus.WITHHELD


def test_character_data_chunking_preserves_coordinates() -> None:
    raw = _xml()
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))
    assert selection.selected
    expected_nodes, expected_chunks = _scan_selected_xml(raw, selection, chunk_size=64 * 1024)
    expected_tape = "".join(chunk.text for chunk in expected_chunks)
    for chunk_size in (1, 2, 17):
        nodes, chunks = _scan_selected_xml(raw, selection, chunk_size=chunk_size)
        assert nodes == expected_nodes
        assert "".join(chunk.text for chunk in chunks) == expected_tape


@pytest.mark.parametrize("mutation", ("conjunction_category", "target_coordinates"))
def test_parser_token_correspondence_rejects_forged_bounded_sequence(mutation: str) -> None:
    witness, selection, parsed = _inputs(_xml())
    assert parsed.parser_evidence is not None
    tokens = list(parsed.parser_evidence.parser_tokens)
    if mutation == "conjunction_category":
        tokens[3] = replace(tokens[3], text="5", lemma="5", cat="NUM")
    else:
        first_target = tokens[2]
        second_target = tokens[4]
        tokens[2] = replace(
            first_target,
            char_start=second_target.char_start,
            char_end=second_target.char_end,
        )
        tokens[4] = replace(
            second_target,
            char_start=first_target.char_start,
            char_end=first_target.char_end,
        )
    forged_evidence = replace(parsed.parser_evidence, parser_tokens=tokens)

    observation = build_finland_source_coordinate_provenance(
        raw_bytes=_xml(),
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=forged_evidence,
        source_expression_population=parsed.source_expression_population,
    )

    assert observation.observation_status is FinlandSourceCoordinateStatus.WITHHELD
    assert FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH in _codes(observation)


def test_evidence_roots_bind_the_complete_detached_observation() -> None:
    observation = _run(_xml())

    assert observation.provenance is not None
    assert observation.evidence_root == observation.recompute_evidence_root()
    assert observation.provenance.evidence_root == observation.provenance.recompute_evidence_root()
    forged = replace(
        observation.provenance,
        block_xml_path=observation.provenance.block_container_xml_path,
    )
    assert forged.evidence_root != observation.provenance.evidence_root


def test_observation_recomputes_nested_provenance_fields() -> None:
    observation = _run(_xml())
    assert observation.provenance is not None
    original_root = observation.evidence_root
    original_path = observation.provenance.block_xml_path
    object.__setattr__(
        observation.provenance,
        "block_xml_path",
        observation.provenance.block_container_xml_path,
    )
    assert observation.provenance.recompute_evidence_root() != observation.provenance.evidence_root
    assert observation.recompute_evidence_root() != original_root
    object.__setattr__(observation.provenance, "block_xml_path", original_path)


def test_observation_does_not_trust_a_cached_nested_root() -> None:
    observation = _run(_xml())
    assert observation.provenance is not None
    forged_provenance = observation.provenance
    object.__setattr__(forged_provenance, "evidence_root", "sha256:" + "0" * 64)
    assert forged_provenance.evidence_root != forged_provenance.recompute_evidence_root()
    assert observation.recompute_evidence_root() == observation.evidence_root


def test_observation_is_frozen_and_retains_no_parser_or_xml_objects() -> None:
    observation = _run(_xml())
    assert observation.provenance is not None
    for value in (observation, observation.provenance, *observation.provenance.members):
        assert dataclasses.is_dataclass(value)
        assert all(field.name not in {"raw_bytes", "parser_tokens", "clause_ast", "legal_operation", "resolved_op", "authority"} for field in fields(value))
    with pytest.raises((AttributeError, dataclasses.FrozenInstanceError, TypeError)):
        observation.observation_status = FinlandSourceCoordinateStatus.WITHHELD
    rendered = repr(observation).lower()
    assert "raw_bytes" not in rendered
    assert "parser_tokens" not in rendered
    assert "clauseast" not in rendered
    assert "resolvedop" not in rendered


def _archive_available() -> bool:
    configured_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if configured_root:
        return Path(configured_root, "data/finlex.farchive").exists()
    return resolve_farchive_path("finlex.farchive")[0].exists()


@pytest.mark.skipif(not _archive_available(), reason="canonical finlex.farchive is not available")
def test_real_2026_87_selects_operative_span_not_duplicate_title_span() -> None:
    raw = get_corpus().read_source(_STATUTE_ID)
    assert raw is not None
    witness, selection, parsed = _inputs(raw, get_johtolause(raw))
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    assert observation.observation_status is FinlandSourceCoordinateStatus.VERIFIED
    assert observation.provenance is not None
    assert observation.provenance.expression_source_byte_span_contiguous == (3938, 3947)
    assert raw[3446:3455] == raw[3938:3947]
    assert observation.provenance.expression_source_byte_span_contiguous != (3446, 3455)


def test_same_inputs_are_deterministic() -> None:
    first = _run(_xml())
    second = _run(_xml())
    assert first == second
