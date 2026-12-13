"""Norway declared-target coverage: population, outcome binding and gaps.

The check reads the source's own declaration markup (``document-change``
``data-document`` and the ``changesToDocuments`` list), not the ops lowering
emitted. Missing declarations are unavailable, not an empty complete
population; blank and malformed occurrences are retained and defeat strict
completeness; and only ops or a producer-bound refusal for the exact declared
act admit coverage.
"""
import io
import json
import tarfile

import pytest

from lawvm.norway.declared_targets import (
    ADJUDICATION_ROLE_CONTEXT,
    ADJUDICATION_ROLE_RAW_REFUSAL,
    ADJUDICATION_ROLE_TARGET_REFUSAL,
    COVERAGE_INCOMPLETE_SOURCE_REJECTED,
    COVERAGE_INCOMPLETE_SOURCE_REVISION_CONFLICT,
    DECLARATIONS_AVAILABLE,
    DECLARATIONS_UNAVAILABLE,
    DECLARATION_DEFECT_BLANK_ATTRIBUTE,
    DECLARATION_DEFECT_BLANK_ENTRY,
    DECLARATION_DEFECT_LOOSE_TEXT,
    DECLARATION_DEFECT_MISSING_ATTRIBUTE,
    DECLARATION_KIND_CHANGES_TO_DOCUMENTS,
    DECLARATION_KIND_DOCUMENT_CHANGE,
    NO_DECLARED_TARGET_IDENTITY_UNRESOLVED,
    NO_DECLARED_TARGET_MARKUP_MALFORMED,
    NO_DECLARED_TARGET_WITHOUT_OUTCOME,
    NO_DECLARED_TARGETS_UNAVAILABLE,
    OUTCOME_CONTEXT_ONLY,
    OUTCOME_OPERATION,
    OUTCOME_REFUSAL,
    OUTCOME_REFUSAL_IDENTITY_UNRESOLVED,
    NODeclaredTargetPopulation,
    account_no_declared_targets,
    build_no_declared_target_report,
    classify_adjudications,
    cli,
)
from lawvm.norway.grafter import (
    iter_no_document_change_ops,
    lovdata_amendment_filename_to_id,
    lovdata_filename_to_id,
)
from lawvm.norway.sources import (
    NO_ARCHIVE_MEMBER_NOT_REGULAR_REASON_CODE,
    iter_no_amendment_artifacts,
)


_SOURCE_ID = "no/lovtid/2025-02-10-1"

_ACT_A = "lov/2025-01-01-1"
_ACT_B = "lov/2025-02-02-2"
_ACT_A_BASE = "no/lov/2025-01-01-1"
_ACT_B_BASE = "no/lov/2025-02-02-2"

_CROSS_BASE_KIND = "no_parse_cross_base_structured_target_skipped"
_SAME_BASE_REFUSAL_KIND = "no_parse_unresolved_structured_target_skipped"
_RAW_REFUSAL_KIND = "no_parse_document_change_base_unresolved"
_LEAD_CONFLICT_KIND = "no_parse_unstructured_lead_act_conflict"
_LEAD_UNMATCHED_KIND = "no_parse_unstructured_lead_unmatched"


def _document(body: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<html lang="nb"><body>\n'
        f"{body}\n</body></html>\n"
    ).encode()


def _endrer(*refs: str) -> str:
    items = "".join(f"<li>{ref}</li>" for ref in refs)
    return (
        '<dl><dt class="changesToDocuments">Endrer</dt>'
        f'<dd class="changesToDocuments"><ul>{items}</ul></dd></dl>'
    )


def _document_change(body: str, document: str | None = None) -> str:
    attrs = "" if document is None else f' data-document="{document}"'
    return f'<article class="document-change"{attrs}>{body}</article>'


def _change_part(path: str, text: str) -> str:
    return (
        f'<article class="change" data-change-part="{path}">'
        f'<article class="legalP">{text}</article></article>'
    )


def _lowering_block(document: str, section: str) -> str:
    return _document_change(
        _change_part(f"{document}/§{section}", f"§ {section} skal lyde: Oppdatert paragraftekst."),
        document,
    )


def _empty_block(document: str) -> str:
    return _document_change(
        '<article class="defaultP"><strong>2.</strong> I lov 2. februar 2025 nr. 2 '
        "oppheves del II.</article>",
        document,
    )


def _fully_accounted_xml() -> bytes:
    return _document(
        _endrer(_ACT_A, _ACT_B) + _lowering_block(_ACT_A, "1") + _lowering_block(_ACT_B, "2")
    )


def _missing_outcome_xml() -> bytes:
    return _document(_endrer(_ACT_A, _ACT_B) + _lowering_block(_ACT_A, "1") + _empty_block(_ACT_B))


def _unresolved_declaration_xml() -> bytes:
    return _document(
        _document_change(_change_part(f"{_ACT_A}/§1", "§ 1 skal lyde: Tekst."), "not-a-lovdata-ref")
    )


def _raw_refusal_and_valid_xml() -> bytes:
    return _document(
        _endrer(_ACT_A)
        + _lowering_block(_ACT_A, "1")
        + _document_change(_change_part(f"{_ACT_A}/§1", "§ 1 skal lyde: Tekst."), "not-a-lovdata-ref")
    )


def _defective_declarations_xml() -> bytes:
    payload = "§ 1 skal lyde: Tekst."
    return _document(
        _endrer(_ACT_A, "   ")
        + _lowering_block(_ACT_A, "1")
        + _document_change(_change_part(f"{_ACT_A}/§1", payload))
        + _document_change(_change_part(f"{_ACT_A}/§1", payload), "   ")
    )


def _no_declarations_with_ops_xml() -> bytes:
    return _document(
        '<main><section data-name="kapI">'
        '<article class="defaultP">I lov 1. januar 2025 nr. 1 gjøres følgende endringer:</article>'
        '<article class="defaultP">§ 1 skal lyde:</article>'
        '<article class="legalP">Ny tekst.</article>'
        "</section></main>"
    )


def _empty_declaration_list_xml() -> bytes:
    return _document('<dl><dd class="changesToDocuments"><ul></ul></dd></dl>')


def _loose_endrer_text_xml() -> bytes:
    return _document(
        '<dl><dt class="changesToDocuments">Endrer</dt>'
        f'<dd class="changesToDocuments">{_ACT_B}</dd></dl>'
        + _lowering_block(_ACT_A, "1")
    )


def _nested_declaration_container_xml() -> bytes:
    return _document(
        '<dl><dt class="changesToDocuments">Endrer</dt>'
        '<dd class="changesToDocuments"><ul class="changesToDocuments">'
        f"<li>{_ACT_A}</li></ul></dd></dl>"
        + _lowering_block(_ACT_A, "1")
    )


def _repeated_entries_xml() -> bytes:
    return _document(_endrer(_ACT_A, _ACT_A) + _lowering_block(_ACT_A, "1"))


def _spaced_raw_refusal_xml() -> bytes:
    return _document(
        _document_change(
            _change_part(f"{_ACT_A}/§1", "§ 1 skal lyde: Tekst."),
            "uidentifisert  regel",
        )
    )


def _padded_fully_accounted_xml(minimum_bytes: int) -> bytes:
    padding = "p" * max(0, minimum_bytes)
    return _document(
        _endrer(_ACT_A, _ACT_B)
        + _lowering_block(_ACT_A, "1")
        + _lowering_block(_ACT_B, "2")
        + f"<!--{padding}-->"
    )


def _unstructured_lead_conflict_xml() -> bytes:
    return _document(
        _endrer(_ACT_A)
        + '<main><section data-name="kapI">'
        '<article class="defaultP">I lov 2. februar 2025 nr. 2 om straff skal § 3 lyde:</article>'
        '<article class="legalP">Ny tekst.</article>'
        "</section></main>"
    )


def _unstructured_unmatched_lead_xml() -> bytes:
    return _document(
        _endrer(_ACT_A)
        + '<main><section data-name="kapI">'
        '<article class="defaultP">I lov 1. januar 2025 nr. 1 skal § 3 oppheves.</article>'
        '<article class="legalP">Tekst.</article>'
        "</section></main>"
    )


def _cross_base_structured_xml() -> bytes:
    return _document(
        _endrer(_ACT_A, _ACT_B)
        + _document_change(_change_part(f"{_ACT_B}/§2", "2 skal lyde: Tekst."), _ACT_A)
    )


def _same_base_refusal_xml() -> bytes:
    return _document(
        _endrer(_ACT_A)
        + _document_change(_change_part(f"{_ACT_A}/xyzq", "Tekst."), _ACT_A)
    )


def _account(payload: bytes):
    population = NODeclaredTargetPopulation()
    adjudications = []
    groups = iter_no_document_change_ops(
        payload,
        _SOURCE_ID,
        adjudications_out=adjudications,
        declarations_out=population,
    )
    coverage = account_no_declared_targets(
        source_id=_SOURCE_ID,
        declarations=tuple(population.occurrences),
        markup_present=population.markup_present,
        groups=tuple(groups),
        adjudications=tuple(adjudications),
    )
    return coverage, population, groups, adjudications


def _write_archive(archive_path, members: list[tuple[str, bytes]]) -> None:
    with tarfile.open(archive_path, "w:bz2") as archive:
        for member_name, payload in members:
            info = tarfile.TarInfo(member_name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


def _write_archive_with_directory_member(
    archive_path, members: list[tuple[str, bytes]], directories: list[str]
) -> None:
    with tarfile.open(archive_path, "w:bz2") as archive:
        for member_name, payload in members:
            info = tarfile.TarInfo(member_name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
        for member_name in directories:
            info = tarfile.TarInfo(member_name)
            info.type = tarfile.DIRTYPE
            info.size = 0
            archive.addfile(info)


def _account_for(coverage, base_id: str):
    [account] = [account for account in coverage.accounts if account.base_id == base_id]
    return account


def test_fully_accounted_targets_have_no_gap() -> None:
    coverage, population, groups, adjudications = _account(_fully_accounted_xml())

    assert population.markup_present is True
    assert coverage.declarations_status == DECLARATIONS_AVAILABLE
    assert coverage.fully_accounted is True
    assert coverage.source_target_pair_count == 2
    assert coverage.declaration_occurrence_count == 4
    assert coverage.unaccounted == ()
    assert coverage.diagnostic_rows() == ()
    assert adjudications == []
    assert [(base, len(ops)) for base, ops in groups] == [(_ACT_A_BASE, 1), (_ACT_B_BASE, 1)]
    assert {declaration.kind for declaration in population.occurrences} == {
        DECLARATION_KIND_CHANGES_TO_DOCUMENTS,
        DECLARATION_KIND_DOCUMENT_CHANGE,
    }
    assert _account_for(coverage, _ACT_A_BASE).outcome == OUTCOME_OPERATION


def test_declared_target_without_outcome_is_reported() -> None:
    coverage, _population, groups, adjudications = _account(_missing_outcome_xml())

    assert [base for base, _ops in groups] == [_ACT_A_BASE]
    assert adjudications == []
    assert coverage.fully_accounted is False
    [gap] = coverage.unaccounted
    assert gap.base_id == _ACT_B_BASE
    assert gap.op_count == 0
    assert gap.refusal_kinds == ()
    assert gap.context_kinds == ()

    [row] = coverage.diagnostic_rows()
    assert row["rule_id"] == NO_DECLARED_TARGET_WITHOUT_OUTCOME
    assert row["phase"] == "extraction"
    assert row["blocking"] is True
    assert row["strict_disposition"] == "block"
    assert row["base_id"] == _ACT_B_BASE
    assert row["raw_targets"] == (_ACT_B,)
    assert row["outcome"] == "silent"
    assert set(row["declaration_kinds"]) == {
        DECLARATION_KIND_CHANGES_TO_DOCUMENTS,
        DECLARATION_KIND_DOCUMENT_CHANGE,
    }


def test_unresolved_declaration_keeps_refusal_but_never_accounts(tmp_path, capsys) -> None:
    coverage, population, groups, adjudications = _account(_unresolved_declaration_xml())

    assert population.markup_present is True
    assert groups == []
    assert [binding.role for binding in classify_adjudications(adjudications)] == [
        ADJUDICATION_ROLE_RAW_REFUSAL
    ]
    assert coverage.declaration_occurrence_count == 1
    assert coverage.unresolved_declaration_occurrence_count == 1
    [account] = coverage.accounts
    assert account.base_id is None
    assert account.raw_targets == ("not-a-lovdata-ref",)
    assert account.refusal_kinds == (_RAW_REFUSAL_KIND,)
    assert account.accounted is False
    assert account.outcome == OUTCOME_REFUSAL_IDENTITY_UNRESOLVED
    assert coverage.fully_accounted is False

    [row] = coverage.diagnostic_rows()
    assert row["rule_id"] == NO_DECLARED_TARGET_IDENTITY_UNRESOLVED
    assert row["blocking"] is True
    assert row["refusal_kinds"] == (_RAW_REFUSAL_KIND,)

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _unresolved_declaration_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["declaration_occurrence_count"] == 1
    assert report["unresolved_source_target_pair_count"] == 1
    assert report["rule_counts"] == {NO_DECLARED_TARGET_IDENTITY_UNRESOLVED: 1}


def test_refusal_naming_the_raw_spelling_does_not_cover_a_resolved_declaration() -> None:
    coverage, _population, _groups, adjudications = _account(_raw_refusal_and_valid_xml())

    [binding] = [
        binding for binding in classify_adjudications(adjudications) if binding.kind == _RAW_REFUSAL_KIND
    ]
    assert binding.role == ADJUDICATION_ROLE_RAW_REFUSAL
    assert coverage.declaration_occurrence_count == 3
    assert coverage.source_target_pair_count == 2
    assert _account_for(coverage, _ACT_A_BASE).accounted is True
    [gap] = coverage.unaccounted
    assert gap.base_id is None
    assert gap.accounted is False
    assert coverage.fully_accounted is False


def test_blank_and_missing_declaration_occurrences_are_retained(tmp_path, capsys) -> None:
    coverage, population, _groups, _adjudications = _account(_defective_declarations_xml())

    assert coverage.declarations_status == DECLARATIONS_AVAILABLE
    assert coverage.declaration_occurrence_count == 5
    assert coverage.defective_declaration_occurrence_count == 3
    assert dict(coverage.declaration_defect_counts) == {
        DECLARATION_DEFECT_MISSING_ATTRIBUTE: 1,
        DECLARATION_DEFECT_BLANK_ATTRIBUTE: 1,
        DECLARATION_DEFECT_BLANK_ENTRY: 1,
    }
    assert coverage.source_target_pair_count == 2
    assert _account_for(coverage, _ACT_A_BASE).accounted is True
    [gap] = coverage.unaccounted
    assert gap.base_id is None
    assert gap.raw_targets == ("",)
    assert set(gap.declaration_defects) == {
        DECLARATION_DEFECT_MISSING_ATTRIBUTE,
        DECLARATION_DEFECT_BLANK_ATTRIBUTE,
        DECLARATION_DEFECT_BLANK_ENTRY,
    }
    assert gap.declaration_occurrence_count == 3
    assert gap.accounted is False
    assert len(population.occurrences) == 5

    [row] = coverage.diagnostic_rows()
    assert row["rule_id"] == NO_DECLARED_TARGET_MARKUP_MALFORMED
    assert row["blocking"] is True

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _defective_declarations_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["defective_declaration_occurrence_count"] == 3
    assert report["rule_counts"] == {NO_DECLARED_TARGET_MARKUP_MALFORMED: 1}


def test_missing_declarations_are_unavailable_not_an_empty_population() -> None:
    coverage, population, groups, _adjudications = _account(_no_declarations_with_ops_xml())

    assert population.markup_present is False
    assert population.occurrences == []
    assert [base for base, _ops in groups] == [_ACT_A_BASE]
    assert coverage.declarations_status == DECLARATIONS_UNAVAILABLE
    assert coverage.source_target_pair_count == 0
    assert coverage.fully_accounted is False

    [row] = coverage.diagnostic_rows()
    assert row["rule_id"] == NO_DECLARED_TARGETS_UNAVAILABLE
    assert row["blocking"] is False
    assert row["strict_disposition"] == "record"


def test_empty_declaration_list_is_an_available_zero_population() -> None:
    coverage, population, groups, _adjudications = _account(_empty_declaration_list_xml())

    assert population.markup_present is True
    assert population.occurrences == []
    assert groups == []
    assert coverage.declarations_status == DECLARATIONS_AVAILABLE
    assert coverage.source_target_pair_count == 0
    assert coverage.fully_accounted is True
    assert coverage.diagnostic_rows() == ()


def test_unstructured_lead_comparison_grants_no_coverage(tmp_path, capsys) -> None:
    coverage, _population, groups, adjudications = _account(_unstructured_lead_conflict_xml())

    assert groups == []
    kinds = [adjudication.kind for adjudication in adjudications]
    assert set(kinds) == {_LEAD_CONFLICT_KIND}
    [binding] = classify_adjudications(adjudications)
    assert binding.role == ADJUDICATION_ROLE_CONTEXT
    assert binding.context_keys == (f"base:{_ACT_B_BASE}", f"base:{_ACT_A_BASE}")

    assert coverage.source_target_pair_count == 1
    [gap] = coverage.accounts
    assert gap.base_id == _ACT_A_BASE
    assert gap.accounted is False
    assert gap.refusal_kinds == ()
    assert gap.context_kinds == (_LEAD_CONFLICT_KIND,)
    assert gap.outcome == OUTCOME_CONTEXT_ONLY

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _unstructured_lead_conflict_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["rule_counts"] == {NO_DECLARED_TARGET_WITHOUT_OUTCOME: 1}


def test_unstructured_unmatched_lead_is_context_not_coverage(tmp_path, capsys) -> None:
    coverage, _population, _groups, adjudications = _account(_unstructured_unmatched_lead_xml())

    assert set(adjudication.kind for adjudication in adjudications) == {_LEAD_UNMATCHED_KIND}
    [gap] = coverage.accounts
    assert gap.base_id == _ACT_A_BASE
    assert gap.accounted is False
    assert gap.refusal_kinds == ()
    assert gap.context_kinds == (_LEAD_UNMATCHED_KIND,)
    assert coverage.fully_accounted is False

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _unstructured_unmatched_lead_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["rule_counts"] == {NO_DECLARED_TARGET_WITHOUT_OUTCOME: 1}


def test_structured_cross_base_reference_grants_no_coverage(tmp_path, capsys) -> None:
    coverage, _population, groups, adjudications = _account(_cross_base_structured_xml())

    assert groups == []
    [binding] = classify_adjudications(adjudications)
    assert binding.kind == _CROSS_BASE_KIND
    assert binding.role == ADJUDICATION_ROLE_CONTEXT

    assert coverage.source_target_pair_count == 2
    assert coverage.unaccounted == coverage.accounts
    host = _account_for(coverage, _ACT_A_BASE)
    foreign = _account_for(coverage, _ACT_B_BASE)
    assert host.refusal_kinds == ()
    assert foreign.refusal_kinds == ()
    assert host.context_kinds == (_CROSS_BASE_KIND,)
    assert foreign.context_kinds == (_CROSS_BASE_KIND,)
    assert host.outcome == OUTCOME_CONTEXT_ONLY
    assert foreign.outcome == OUTCOME_CONTEXT_ONLY

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _cross_base_structured_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["rule_counts"] == {NO_DECLARED_TARGET_WITHOUT_OUTCOME: 2}


def test_structured_same_base_refusal_accounts_for_the_declared_act(tmp_path, capsys) -> None:
    coverage, _population, groups, adjudications = _account(_same_base_refusal_xml())

    assert groups == []
    [binding] = classify_adjudications(adjudications)
    assert binding.kind == _SAME_BASE_REFUSAL_KIND
    assert binding.role == ADJUDICATION_ROLE_TARGET_REFUSAL
    assert binding.base_id == _ACT_A_BASE

    [account] = coverage.accounts
    assert account.base_id == _ACT_A_BASE
    assert account.refusal_kinds == (_SAME_BASE_REFUSAL_KIND,)
    assert account.accounted is True
    assert account.outcome == OUTCOME_REFUSAL
    assert coverage.fully_accounted is True

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _same_base_refusal_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is True
    assert report["adjudication_role_counts"] == {
        _SAME_BASE_REFUSAL_KIND: {ADJUDICATION_ROLE_TARGET_REFUSAL: 1}
    }


def test_declaration_sink_does_not_change_parsing() -> None:
    def signature(groups, adjudications):
        return (
            [
                (
                    base,
                    [
                        (op.op_id, op.sequence, str(op.action), op.target.path, op.group_id)
                        for op in ops
                    ],
                )
                for base, ops in groups
            ],
            [
                (a.kind, a.source_statute, a.blocking, a.phase, a.op_id, dict(a.detail))
                for a in adjudications
            ],
        )

    for payload in (
        _fully_accounted_xml(),
        _missing_outcome_xml(),
        _cross_base_structured_xml(),
        _unstructured_lead_conflict_xml(),
        _defective_declarations_xml(),
    ):
        silent_adjudications = []
        silent_groups = iter_no_document_change_ops(
            payload, _SOURCE_ID, adjudications_out=silent_adjudications
        )
        population = NODeclaredTargetPopulation()
        observed_adjudications = []
        observed_groups = iter_no_document_change_ops(
            payload,
            _SOURCE_ID,
            adjudications_out=observed_adjudications,
            declarations_out=population,
        )
        assert signature(silent_groups, silent_adjudications) == signature(
            observed_groups, observed_adjudications
        )


def _two_source_units_archive(tmp_path) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [
            (
                "lti/2025/nl-20250210-001.xml",
                _document(
                    _endrer(_ACT_A)
                    + _lowering_block(_ACT_A, "1")
                    + _lowering_block(_ACT_A, "1")
                ),
            ),
            ("lti/2025/nl-20250211-001.xml", _document(_endrer(_ACT_A) + _empty_block(_ACT_A))),
        ],
    )


def test_report_separates_occurrence_pair_and_key_units(tmp_path, capsys) -> None:
    _two_source_units_archive(tmp_path)

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 2
    assert report["declaration_occurrence_count"] == 5
    assert report["source_target_pair_count"] == 2
    assert report["accounted_source_target_pair_count"] == 1
    assert report["unaccounted_source_target_pair_count"] == 1
    assert report["declared_key_count"] == 1
    assert report["key_with_gap_count"] == 1
    assert report["key_fully_accounted_count"] == 0
    assert report["unaccounted_source_count"] == 1
    assert report["coverage_complete"] is False

    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    strict_report = json.loads(capsys.readouterr().out)
    assert strict_report["source_target_pair_count"] == 2
    assert strict_report["declared_key_count"] == 1


def test_gap_row_limit_caps_rows_only(tmp_path, capsys) -> None:
    _two_source_units_archive(tmp_path)

    assert cli(["--data-dir", str(tmp_path), "--json", "--limit", "0"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["gaps"] == []
    assert report["gap_row_count"] == 1
    assert report["gap_rows_truncated"] is True
    assert report["unaccounted_source_target_pair_count"] == 1

    assert cli(["--data-dir", str(tmp_path), "--json", "--limit", "5"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["gaps"]) == 1
    assert report["gap_rows_truncated"] is False


def test_nonpositive_scan_cap_and_negative_row_limit_are_rejected(tmp_path) -> None:
    _two_source_units_archive(tmp_path)

    with pytest.raises(SystemExit) as scan_cap:
        cli(["--data-dir", str(tmp_path), "--max-sources", "0"])
    assert scan_cap.value.code == 2
    with pytest.raises(SystemExit) as row_limit:
        cli(["--data-dir", str(tmp_path), "--limit", "-1"])
    assert row_limit.value.code == 2
    with pytest.raises(ValueError):
        build_no_declared_target_report(tmp_path, max_sources=0)
    with pytest.raises(ValueError):
        build_no_declared_target_report(tmp_path, limit=-1)


def test_truncated_scan_cannot_certify_completeness(tmp_path, capsys) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [
            ("lti/2025/nl-20250210-001.xml", _fully_accounted_xml()),
            ("lti/2025/nl-20250211-001.xml", _fully_accounted_xml()),
        ],
    )

    report = build_no_declared_target_report(tmp_path, max_sources=1)

    assert report["source_count"] == 1
    assert report["scan_complete"] is False
    assert report["sample_coverage_complete"] is True
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == ["scan-truncated"]

    assert cli(["--data-dir", str(tmp_path), "--max-sources", "1", "--strict"]) == 1

    full = build_no_declared_target_report(tmp_path)
    assert full["scan_complete"] is True
    assert full["coverage_complete"] is True
    assert cli(["--data-dir", str(tmp_path), "--strict"]) == 0


def test_empty_scan_is_not_complete(tmp_path, capsys) -> None:
    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 0
    assert report["scan_complete"] is False
    assert report["sample_coverage_complete"] is False
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == ["empty-scan"]

    assert cli(["--data-dir", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()


def test_text_report_names_the_counting_units(tmp_path, capsys) -> None:
    _two_source_units_archive(tmp_path)

    assert cli(["--data-dir", str(tmp_path), "--limit", "1"]) == 0
    text = capsys.readouterr().out

    assert "declaration occurrences" in text
    assert "source-target pairs" in text
    assert "distinct declared keys" in text
    assert "coverage complete" in text
    assert "unaccounted source-target pairs (showing 1 of 1)" in text


def test_report_is_complete_for_a_fully_accounted_source(tmp_path) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _fully_accounted_xml())],
    )

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 1
    assert report["declarations_unavailable_source_count"] == 0
    assert report["unaccounted_source_target_pair_count"] == 0
    assert report["coverage_complete"] is True
    assert report["gaps"] == []


def test_corpus_smoke_reports_declared_targets_without_crashing() -> None:
    report = build_no_declared_target_report(max_sources=5)
    if report["source_count"] == 0:
        pytest.skip("no Norway amendment archive available for the corpus smoke")

    assert report["declaration_occurrence_count"] >= report["source_target_pair_count"]
    assert (
        report["accounted_source_target_pair_count"]
        + report["unaccounted_source_target_pair_count"]
        == report["source_target_pair_count"]
    )
    assert (
        report["key_fully_accounted_count"] + report["key_with_gap_count"]
        == report["declared_key_count"]
    )
    assert report["scan_complete"] is False
    assert report["max_sources"] == 5
    for gap in report["gaps"]:
        assert gap["source_id"].startswith("no/lovtid/")
        assert gap["raw_targets"]
        assert gap["rule_id"] in {
            NO_DECLARED_TARGET_WITHOUT_OUTCOME,
            NO_DECLARED_TARGET_IDENTITY_UNRESOLVED,
            NO_DECLARED_TARGET_MARKUP_MALFORMED,
        }


def test_rejected_archive_member_cannot_certify_the_declared_population(
    tmp_path, capsys, monkeypatch
) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [
            ("lti/2025/nl-20250210-001.xml", _fully_accounted_xml()),
            ("lti/2025/nl-20250211-001.xml", _padded_fully_accounted_xml(2000)),
        ],
    )

    monkeypatch.delenv("LAWVM_MAX_ARCHIVE_MEMBER_BYTES", raising=False)
    at_default_cap = build_no_declared_target_report(tmp_path)
    assert at_default_cap["source_count"] == 2
    assert at_default_cap["eligible_source_count"] == 2
    assert at_default_cap["rejected_source_count"] == 0
    assert at_default_cap["source_admission_complete"] is True
    assert at_default_cap["coverage_complete"] is True
    assert cli(["--data-dir", str(tmp_path), "--strict"]) == 0
    capsys.readouterr()

    monkeypatch.setenv("LAWVM_MAX_ARCHIVE_MEMBER_BYTES", "1024")
    report = build_no_declared_target_report(tmp_path)
    assert report["source_count"] == 1
    assert report["eligible_source_count"] == 2
    assert report["rejected_source_count"] == 1
    assert report["sample_coverage_complete"] is True
    assert report["source_admission_complete"] is False
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == [COVERAGE_INCOMPLETE_SOURCE_REJECTED]
    [rejected] = report["rejected_sources"]
    assert rejected == {
        "archive": "lovtidend-avd1-2025.tar.bz2",
        "member_name": "lti/2025/nl-20250211-001.xml",
        "reason_code": "no_archive_member_too_large",
        "declared_size": rejected["declared_size"],
        "cap_bytes": 1024,
    }
    assert rejected["declared_size"] > 1024

    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    strict_report = json.loads(capsys.readouterr().out)
    assert strict_report["sample_coverage_complete"] is True
    assert strict_report["source_admission_complete"] is False
    assert strict_report["coverage_complete"] is False
    assert strict_report["rejected_sources"] == report["rejected_sources"]

    assert cli(["--data-dir", str(tmp_path), "--strict"]) == 1
    text = capsys.readouterr().out
    assert "amendment sources admitted" in text
    assert "source admission complete" in text
    assert "sample coverage complete" in text
    assert "incomplete because" in text
    assert COVERAGE_INCOMPLETE_SOURCE_REJECTED in text
    assert "no_archive_member_too_large" in text
    assert "lti/2025/nl-20250211-001.xml" in text


def test_rejected_member_without_an_admitted_source_is_incomplete(
    tmp_path, capsys, monkeypatch
) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _padded_fully_accounted_xml(2000))],
    )
    monkeypatch.setenv("LAWVM_MAX_ARCHIVE_MEMBER_BYTES", "1024")

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 0
    assert report["eligible_source_count"] == 1
    assert report["rejected_source_count"] == 1
    assert report["sample_coverage_complete"] is False
    assert report["source_admission_complete"] is False
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == ["empty-scan", COVERAGE_INCOMPLETE_SOURCE_REJECTED]
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    capsys.readouterr()


def test_eligible_member_without_a_regular_file_cannot_certify_the_population(
    tmp_path, capsys
) -> None:
    directory_member = "lti/2025/nl-20250212-001.xml"
    # The reader's own amendment rule accepts the name; only the tar entry is
    # unusable, so the source is refused rather than absent.
    assert lovdata_amendment_filename_to_id(directory_member) == "no/lovtid/2025-02-12-1"

    _write_archive_with_directory_member(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _fully_accounted_xml())],
        [directory_member],
    )

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 1
    assert report["eligible_source_count"] == 2
    assert report["rejected_source_count"] == 1
    assert report["sample_coverage_complete"] is True
    assert report["source_admission_complete"] is False
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == [COVERAGE_INCOMPLETE_SOURCE_REJECTED]
    assert report["rejected_sources"] == [
        {
            "archive": "lovtidend-avd1-2025.tar.bz2",
            "member_name": directory_member,
            "reason_code": "no_archive_member_not_regular_file",
            "declared_size": None,
            "cap_bytes": None,
        }
    ]

    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    strict_report = json.loads(capsys.readouterr().out)
    assert strict_report["source_admission_complete"] is False
    assert strict_report["coverage_complete"] is False
    assert strict_report["rejected_sources"] == report["rejected_sources"]

    assert cli(["--data-dir", str(tmp_path), "--strict"]) == 1
    text = capsys.readouterr().out
    assert "no_archive_member_not_regular_file" in text
    assert directory_member in text


def test_non_amendment_member_does_not_enter_the_amendment_population(tmp_path) -> None:
    unmapped = "lti/2025/vedlegg.xml"
    assert lovdata_amendment_filename_to_id(unmapped) is None
    assert lovdata_filename_to_id(unmapped) is None

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [
            ("lti/2025/nl-20250210-001.xml", _fully_accounted_xml()),
            (unmapped, b"<html><body/></html>"),
        ],
    )
    readable = build_no_declared_target_report(tmp_path)
    assert readable["source_count"] == 1
    assert readable["eligible_source_count"] == 1
    assert readable["rejected_source_count"] == 0
    assert readable["coverage_complete"] is True

    other = tmp_path / "other"
    other.mkdir()
    _write_archive_with_directory_member(
        other / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _fully_accounted_xml())],
        [unmapped],
    )
    unreadable = build_no_declared_target_report(other)
    assert unreadable["source_count"] == 1
    assert unreadable["eligible_source_count"] == 1
    assert unreadable["rejected_source_count"] == 0
    assert unreadable["rejected_sources"] == []
    assert unreadable["coverage_complete"] is True


def test_member_without_a_regular_file_keeps_sinkless_iteration(tmp_path, capsys) -> None:
    directory_member = "lti/2025/nl-20250212-001.xml"
    _write_archive_with_directory_member(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _fully_accounted_xml())],
        [directory_member],
    )

    artifacts = list(iter_no_amendment_artifacts(tmp_path))
    assert [artifact.member_name for artifact in artifacts] == ["lti/2025/nl-20250210-001.xml"]
    assert capsys.readouterr().err == ""

    rejections = []
    sunk = list(iter_no_amendment_artifacts(tmp_path, source_rejections=rejections))
    assert [artifact.member_name for artifact in sunk] == ["lti/2025/nl-20250210-001.xml"]
    assert [rejection.to_dict() for rejection in rejections] == [
        {
            "archive": "lovtidend-avd1-2025.tar.bz2",
            "member_name": directory_member,
            "reason_code": NO_ARCHIVE_MEMBER_NOT_REGULAR_REASON_CODE,
            "declared_size": None,
            "cap_bytes": None,
        }
    ]


def test_store_locator_without_payload_is_a_rejected_eligible_input(
    tmp_path, monkeypatch
) -> None:
    from lawvm.norway import sources as no_sources

    class _LocatorOnlyArchive:
        def locators(self, pattern: str) -> list[str]:
            assert pattern == "no://lovtid/%/amendment.xml"
            return ["no://lovtid/2025-02-10-1/amendment.xml"]

        def get(self, locator: str) -> bytes | None:
            return None

        def close(self) -> None:
            return None

    monkeypatch.setattr(no_sources, "open_no_archive", lambda *_args, **_kwargs: _LocatorOnlyArchive())
    db_path = tmp_path / "norway.farchive"
    db_path.write_bytes(b"")

    report = build_no_declared_target_report(db_path)

    assert report["source_count"] == 0
    assert report["rejected_source_count"] == 1
    assert report["rejected_sources"] == [
        {
            "archive": str(db_path),
            "member_name": "no://lovtid/2025-02-10-1/amendment.xml",
            "reason_code": "no_archive_locator_without_payload",
            "declared_size": None,
            "cap_bytes": None,
        }
    ]
    assert report["source_admission_complete"] is False
    assert report["coverage_complete"] is False


def test_loose_endrer_text_is_a_malformed_occurrence_not_a_target(
    tmp_path, capsys
) -> None:
    coverage, population, _groups, _adjudications = _account(_loose_endrer_text_xml())

    assert population.markup_present is True
    assert coverage.declarations_status == DECLARATIONS_AVAILABLE
    assert coverage.declaration_occurrence_count == 2
    assert coverage.defective_declaration_occurrence_count == 1
    assert dict(coverage.declaration_defect_counts) == {DECLARATION_DEFECT_LOOSE_TEXT: 1}
    assert _account_for(coverage, _ACT_A_BASE).accounted is True

    [loose] = [account for account in coverage.accounts if account.base_id is None]
    assert loose.raw_targets == (_ACT_B,)
    assert loose.declaration_defects == (DECLARATION_DEFECT_LOOSE_TEXT,)
    assert loose.accounted is False
    assert coverage.fully_accounted is False
    assert _ACT_B_BASE not in {account.base_id for account in coverage.accounts}

    [row] = coverage.diagnostic_rows()
    assert row["rule_id"] == NO_DECLARED_TARGET_MARKUP_MALFORMED
    assert row["declaration_defects"] == (DECLARATION_DEFECT_LOOSE_TEXT,)

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _loose_endrer_text_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["coverage_complete"] is False
    assert report["rule_counts"] == {NO_DECLARED_TARGET_MARKUP_MALFORMED: 1}
    assert report["gaps"][0]["refusal_kinds"] == []


def test_nested_declaration_container_counts_each_entry_once(capsys) -> None:
    coverage, population, _groups, _adjudications = _account(
        _nested_declaration_container_xml()
    )

    assert len(population.occurrences) == 2
    assert coverage.declaration_occurrence_count == 2
    assert coverage.source_target_pair_count == 1
    assert coverage.fully_accounted is True

    coverage_plain, _population, _groups, _adjudications = _account(
        _document(
            '<dl><dt class="changesToDocuments">Endrer</dt>'
            f'<dd class="changesToDocuments"><ul><li>{_ACT_A}</li></ul></dd></dl>'
            + _lowering_block(_ACT_A, "1")
        )
    )
    assert coverage_plain.declaration_occurrence_count == coverage.declaration_occurrence_count


def test_repeated_declarations_in_distinct_entries_stay_distinct_occurrences() -> None:
    coverage, population, _groups, _adjudications = _account(_repeated_entries_xml())

    assert len(population.occurrences) == 3
    assert coverage.declaration_occurrence_count == 3
    assert coverage.source_target_pair_count == 1
    assert coverage.fully_accounted is True


def test_byte_identical_aliases_are_one_logical_source_with_custody(tmp_path) -> None:
    payload = _fully_accounted_xml()
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [
            ("nl-20250708-9.xml", payload),
            ("lti/2025/nl-20250708-9.xml", payload),
        ],
    )

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 1
    assert report["eligible_source_count"] == 1
    assert report["aliased_source_count"] == 1
    assert report["source_conflicts"] == []
    [group] = report["duplicate_source_groups"]
    assert group["source_id"] == "no/lovtid/2025-07-08-9"
    assert group["locator"] == "no://lovtid/2025-07-08-9/amendment.xml"
    assert {entry["member_name"] for entry in group["custody"]} == {
        "nl-20250708-9.xml",
        "lti/2025/nl-20250708-9.xml",
    }
    assert {entry["payload_digest"] for entry in group["custody"]} == {
        group["payload_digest"]
    }
    assert report["declaration_occurrence_count"] == 4
    assert report["source_target_pair_count"] == 2
    assert report["coverage_complete"] is True


def test_conflicting_revisions_are_surfaced_instead_of_combined(tmp_path) -> None:
    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250708-9.xml", _fully_accounted_xml())],
    )
    _write_archive(
        tmp_path / "lovtidend-avd1-2026.tar.bz2",
        [("lti/2025/nl-20250708-9.xml", _padded_fully_accounted_xml(64))],
    )

    report = build_no_declared_target_report(tmp_path)

    assert report["source_count"] == 0
    assert report["conflicting_source_count"] == 1
    assert report["aliased_source_count"] == 0
    assert report["duplicate_source_groups"] == []
    [conflict] = report["source_conflicts"]
    assert conflict["source_id"] == "no/lovtid/2025-07-08-9"
    assert len(conflict["payload_digests"]) == 2
    assert {entry["archive"] for entry in conflict["custody"]} == {
        "lovtidend-avd1-2025.tar.bz2",
        "lovtidend-avd1-2026.tar.bz2",
    }
    assert report["source_admission_complete"] is False
    assert report["coverage_complete"] is False
    assert report["coverage_incomplete_reasons"] == [
        "empty-scan",
        COVERAGE_INCOMPLETE_SOURCE_REVISION_CONFLICT,
    ]


def test_spaced_raw_refusal_matches_its_producer_occurrence(tmp_path, capsys) -> None:
    coverage, population, _groups, adjudications = _account(_spaced_raw_refusal_xml())

    [binding] = [
        binding
        for binding in classify_adjudications(adjudications)
        if binding.kind == _RAW_REFUSAL_KIND
    ]
    assert binding.role == ADJUDICATION_ROLE_RAW_REFUSAL
    assert binding.raw_target == "uidentifisert  regel"
    assert binding.raw_target_key == "raw:uidentifisert regel"

    assert population.occurrences[0].raw_target == "uidentifisert regel"
    [account] = coverage.accounts
    assert account.base_id is None
    assert account.raw_targets == ("uidentifisert regel",)
    assert account.refusal_kinds == (_RAW_REFUSAL_KIND,)
    assert account.refusal_witnesses == ("uidentifisert  regel",)
    assert account.outcome == OUTCOME_REFUSAL_IDENTITY_UNRESOLVED
    assert account.accounted is False

    _write_archive(
        tmp_path / "lovtidend-avd1-2025.tar.bz2",
        [("lti/2025/nl-20250210-001.xml", _spaced_raw_refusal_xml())],
    )
    assert cli(["--data-dir", str(tmp_path), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["gaps"][0]["refusal_kinds"] == [_RAW_REFUSAL_KIND]
    assert report["gaps"][0]["refusal_witnesses"] == ["uidentifisert  regel"]
