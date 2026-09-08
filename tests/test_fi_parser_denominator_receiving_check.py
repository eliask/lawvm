"""Independent-checker and field-freedom tests for process receiving."""

import ast
from collections.abc import Callable, Iterator
import contextlib
import copy
import dataclasses
import importlib
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from lawvm.finland import parser_denominator_receiving as relation_owner
from lawvm.finland import parser_denominator_receiving_check as checker
from lawvm.finland.johtolause.api import (
    ClauseParseResult,
    ClauseParserEvidenceTape,
    parse_clause,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    check_source_expression_denominator,
)
from lawvm.finland.metadata import (
    FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
    get_johtolause_source_selection,
)
from lawvm.finland.parser_denominator_receiving import (
    FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
    FinlandParserDenominatorParseEvidenceUnavailable,
    FinlandParserDenominatorParseEvidenceUnavailableCode,
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorReceivedKind,
    FinlandParserDenominatorReceivingRelation,
    FinlandParserDenominatorSelectionDisposition,
    FinlandParserDenominatorSelectionUnavailable,
    FinlandParserDenominatorTokenSpan,
    FinlandParserDenominatorUnavailableSelectionCode,
    build_finland_parser_denominator_receiving_relation,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FINLAND_PARSER_DENOMINATOR_RECEIVING_CHECKER_ID,
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    check_finland_parser_denominator_receiving,
)


_TEXT = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
_OTHER_TEXT = "kumotaan asetuksen (127/2023) 9 §"
_XML = f"""\
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <preamble>
      <formula name="enactingClause">
        <p>Valtioneuvoston päätöksen mukaisesti</p>
        <blockContainer>
          <block name="substitutions"><p>{_TEXT}</p></block>
        </blockContainer>
      </formula>
    </preamble>
    <body/>
  </act>
</akomaNtoso>
""".encode()
_WITHHELD_XML = b"""\
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act><body/></act>
</akomaNtoso>
"""
Code = FinlandParserDenominatorReceivingDisagreementCode
_CHECKER_RESERVED_OWNER_NAMES = frozenset(
    {
        "SourceExpressionDenominatorRecorder",
        "SourceExpressionParseObserver",
        "build_finland_parser_denominator_receiving_relation",
        "get_johtolause_source_selection",
        "parse_clause",
        "prepare_clause_parser_evidence",
        "process_muutoslaki",
        "process_muutoslaki_resolved",
        "snapshot_finland_parser_denominator_parse_result",
    }
)


@dataclasses.dataclass(frozen=True, slots=True)
class _Fixture:
    relation: FinlandParserDenominatorReceivingRelation
    check_arguments: dict[str, Any]
    parse_result: ClauseParseResult


def _fixture(
    *,
    text: str = _TEXT,
    raw_source_bytes: bytes = _XML,
    acquisition_raw_clause_text: str | None = None,
    acquisition_preamble_text: str | None = None,
    acquisition_selected_lane: str = "preamble",
    selection: (
        FinlandOperativeClauseSelection
        | FinlandParserDenominatorSelectionUnavailable
        | None
    ) = None,
    affecting_work_id: str = "2026/87",
    affected_work_id: str = "2023/127",
    parse_result: ClauseParseResult | None = None,
    emitted_account_check: SourceExpressionDenominatorAgreement | None = None,
) -> _Fixture:
    selected = (
        get_johtolause_source_selection(raw_source_bytes)
        if selection is None
        else selection
    )
    parsed = parse_clause(text) if parse_result is None else parse_result
    account = parsed.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    account_check = (
        check_source_expression_denominator(
            account,
            parser_input_text=text,
        )
        if emitted_account_check is None
        else emitted_account_check
    )
    assert type(account_check) is SourceExpressionDenominatorAgreement
    raw_clause = (
        text
        if acquisition_raw_clause_text is None
        else acquisition_raw_clause_text
    )
    preamble = (
        text
        if acquisition_preamble_text is None
        else acquisition_preamble_text
    )
    relation = build_finland_parser_denominator_receiving_relation(
        raw_source_bytes=raw_source_bytes,
        acquired_clause_text=text,
        acquisition_raw_clause_text=raw_clause,
        acquisition_preamble_text=preamble,
        acquisition_selected_lane=acquisition_selected_lane,
        selection=selected,
        received_denominator=account,
        parse_result=parsed,
        emitted_account_check=account_check,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
    )
    evidence = parsed.parser_evidence
    assert type(evidence) is ClauseParserEvidenceTape
    return _Fixture(
        relation=relation,
        check_arguments={
            "raw_source_bytes": raw_source_bytes,
            "acquired_clause_text": text,
            "acquisition_raw_clause_text": raw_clause,
            "acquisition_preamble_text": preamble,
            "acquisition_selected_lane": acquisition_selected_lane,
            "selection": selected,
            "received_denominator": account,
            "parser_input_text": parsed.parser_input_text,
            "normalized_parser_text": evidence.parser_text,
            "parser_tokens": evidence.parser_tokens,
            "normalization_rule_ids": evidence.normalization_rule_ids,
            "emitted_account_check": account_check,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
        },
        parse_result=parsed,
    )


def _check(fixture: _Fixture):
    return check_finland_parser_denominator_receiving(
        fixture.relation,
        **fixture.check_arguments,
    )


def _codes(result: object) -> tuple[Code, ...]:
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    return tuple(finding.code for finding in result.findings)


def test_checker_agrees_from_detached_selected_facts() -> None:
    fixture = _fixture()
    result = _check(fixture)
    assert type(result) is FinlandParserDenominatorReceivingAgreement
    assert result.checker_id == (
        FINLAND_PARSER_DENOMINATOR_RECEIVING_CHECKER_ID
    )
    assert (
        result.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    )
    assert result.affecting_work_id == "2026/87"
    assert result.affected_work_id == "2023/127"
    assert result.relation is fixture.relation
    assert result.relation_root == fixture.relation.relation_root
    assert result.guard_count == checker._GUARD_COUNT
    assert type(result).authorizes_mutation is False
    assert type(result).replay_authorized is False


def test_genuine_withheld_and_unavailable_selections_remain_nonpositive() -> None:
    withheld = FinlandOperativeClauseSelection(
        selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
        rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        candidate_count=0,
        detail="no structural operative block was available",
    )
    withheld_fixture = _fixture(
        text=_OTHER_TEXT,
        raw_source_bytes=_WITHHELD_XML,
        acquisition_raw_clause_text=_OTHER_TEXT,
        acquisition_preamble_text="",
        acquisition_selected_lane="sec1_fallback_pre_routing",
        selection=withheld,
    )
    withheld_result = _check(withheld_fixture)
    assert type(withheld_result) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert (
        withheld_result.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.WITHHELD
    )

    unavailable = FinlandParserDenominatorSelectionUnavailable(
        code=(
            FinlandParserDenominatorUnavailableSelectionCode
            .SELECTOR_FAILURE
        ),
        selector_id=FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
        exception_type="SyntheticSelectorError",
        detail="synthetic selector could not report a structural selection",
    )
    unavailable_fixture = _fixture(selection=unavailable)
    unavailable_result = _check(unavailable_fixture)
    assert type(unavailable_result) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert (
        unavailable_result.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
    )
    assert not hasattr(unavailable_result.relation, "eligible")
    assert not hasattr(unavailable_result.relation, "operation")


def test_selected_paths_must_name_the_acquired_preamble_clause() -> None:
    fixture = _fixture()
    substituted_text = fixture.relation.acquisition_preamble_text + " mismatch"
    relation = dataclasses.replace(
        fixture.relation,
        acquisition_raw_clause_text=substituted_text,
        acquisition_preamble_text=substituted_text,
    )
    arguments = dict(fixture.check_arguments)
    arguments["acquisition_raw_clause_text"] = substituted_text
    arguments["acquisition_preamble_text"] = substituted_text
    result = check_finland_parser_denominator_receiving(
        relation,
        **arguments,
    )
    assert _codes(result) == (Code.SELECTION,)


def test_constructor_rejections_and_derived_roots() -> None:
    with pytest.raises(TypeError, match="exactly typed"):
        FinlandParserDenominatorSelectionUnavailable(
            code="selector_failure",  # ty: ignore[invalid-argument-type]
            selector_id=FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
            exception_type="Synthetic",
            detail="synthetic detail",
        )
    with pytest.raises(ValueError, match="token_index"):
        FinlandParserDenominatorTokenSpan(
            token_index=-1,
            text="x",
            category="WORD",
            char_start=0,
            char_end=1,
        )
    token = FinlandParserDenominatorTokenSpan(
        token_index=0,
        text="x",
        category="WORD",
        char_start=0,
        char_end=1,
    )
    with pytest.raises(TypeError, match="parser_tokens"):
        FinlandParserDenominatorParseFacts(
            parser_input_text="x",
            normalized_parser_text="x",
            parser_tokens=[token],  # ty: ignore[invalid-argument-type]
            normalization_rule_ids=(),
            received_kind=FinlandParserDenominatorReceivedKind.ACCOUNT,
            received_ref="sha256:" + "1" * 64,
            received_source_hash="1" * 64,
            received_parser_token_count=1,
        )
    with pytest.raises(
        ValueError,
        match="cannot carry account hash/count",
    ):
        FinlandParserDenominatorParseFacts(
            parser_input_text="x",
            normalized_parser_text="x",
            parser_tokens=(token,),
            normalization_rule_ids=(),
            received_kind=(
                FinlandParserDenominatorReceivedKind.TYPED_ABSENCE
            ),
            received_ref="result_not_from_maintained_parse",
            received_source_hash="1" * 64,
            received_parser_token_count=1,
        )
    fixture = _fixture()
    with pytest.raises(ValueError, match="source_xml_hash"):
        dataclasses.replace(fixture.relation, source_xml_hash="bad")
    with pytest.raises(TypeError, match="relation must be exactly typed"):
        FinlandParserDenominatorReceivingAgreement(
            relation=object(),  # ty: ignore[invalid-argument-type]
        )
    with pytest.raises(ValueError, match="at least one finding"):
        FinlandParserDenominatorReceivingDisagreement(
            relation=fixture.relation,
            findings=(),
        )
    assert "relation_root" not in {
        field.name
        for field in dataclasses.fields(
            FinlandParserDenominatorReceivingRelation
        )
        if field.init
    }
    assert "parser_input_hash" not in {
        field.name
        for field in dataclasses.fields(
            FinlandParserDenominatorParseFacts
        )
        if field.init
    }
    assert {
        field.name
        for field in dataclasses.fields(
            FinlandParserDenominatorReceivingAgreement
        )
        if field.init
    } == {"relation"}


def test_preserved_field_freedoms_change_roots_without_constructor_rejection() -> None:
    first = _fixture(
        affecting_work_id="test-affecting/1",
        affected_work_id="test-affected/1",
    )
    second = _fixture(
        affecting_work_id="test-affecting/2",
        affected_work_id="test-affected/2",
    )
    assert type(_check(first)) is FinlandParserDenominatorReceivingAgreement
    assert type(_check(second)) is FinlandParserDenominatorReceivingAgreement
    assert first.relation.relation_root != second.relation.relation_root

    unavailable_a = FinlandParserDenominatorSelectionUnavailable(
        code=(
            FinlandParserDenominatorUnavailableSelectionCode
            .SELECTOR_FAILURE
        ),
        selector_id=FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
        exception_type="A",
        detail="first bounded diagnostic",
    )
    unavailable_b = dataclasses.replace(
        unavailable_a,
        exception_type="B",
        detail="second bounded diagnostic",
    )
    assert unavailable_a != unavailable_b
    absent = FinlandParserDenominatorParseEvidenceUnavailable(
        code=(
            FinlandParserDenominatorParseEvidenceUnavailableCode
            .EVIDENCE_ABSENT
        ),
        detail="parser evidence is absent",
    )
    malformed = dataclasses.replace(
        absent,
        code=(
            FinlandParserDenominatorParseEvidenceUnavailableCode
            .EVIDENCE_MALFORMED
        ),
        detail="parser evidence is malformed",
    )
    assert absent != malformed


def test_same_clause_text_does_not_supply_either_work_binding() -> None:
    fixture = _fixture()
    wrong_affecting = dict(fixture.check_arguments)
    wrong_affecting["affecting_work_id"] = "2026/999"
    wrong_affected = dict(fixture.check_arguments)
    wrong_affected["affected_work_id"] = "2023/999"
    assert _codes(
        check_finland_parser_denominator_receiving(
            fixture.relation,
            **wrong_affecting,
        )
    ) == (Code.WORK_PAIR,)
    assert _codes(
        check_finland_parser_denominator_receiving(
            fixture.relation,
            **wrong_affected,
        )
    ) == (Code.WORK_PAIR,)


def test_account_check_is_reconstructed_not_trusted() -> None:
    fixture = _fixture()
    original = fixture.check_arguments["emitted_account_check"]
    assert type(original) is SourceExpressionDenominatorAgreement
    substituted = dataclasses.replace(
        original,
        account_root="sha256:" + "0" * 64,
    )
    relation = dataclasses.replace(
        fixture.relation,
        emitted_account_check=substituted,
    )
    arguments = dict(fixture.check_arguments)
    arguments["emitted_account_check"] = substituted
    assert _codes(
        check_finland_parser_denominator_receiving(
            relation,
            **arguments,
        )
    ) == (Code.ACCOUNT_CHECK,)


def test_nonsemantic_account_population_permutation_is_preserved() -> None:
    parsed = parse_clause(
        "muutetaan 3 ja 4 § sekä kumotaan 9 §"
    )
    account = parsed.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    assert len(account.expressions) >= 2
    permuted = dataclasses.replace(
        account,
        expressions=tuple(reversed(account.expressions)),
    )
    assert permuted.account_root == account.account_root
    parsed.source_expression_denominator = permuted
    emitted_check = check_source_expression_denominator(
        permuted,
        parser_input_text=parsed.parser_input_text,
    )
    assert type(emitted_check) is SourceExpressionDenominatorAgreement
    raw_source_bytes = _XML.replace(
        _TEXT.encode(),
        parsed.parser_input_text.encode(),
    )
    fixture = _fixture(
        text=parsed.parser_input_text,
        raw_source_bytes=raw_source_bytes,
        parse_result=parsed,
        emitted_account_check=emitted_check,
    )
    assert type(_check(fixture)) is (
        FinlandParserDenominatorReceivingAgreement
    )


def _forge_source(fixture: _Fixture) -> _Fixture:
    arguments = dict(fixture.check_arguments)
    arguments["raw_source_bytes"] = _XML + b"\n"
    return dataclasses.replace(fixture, check_arguments=arguments)


def _forge_selection(fixture: _Fixture) -> _Fixture:
    arguments = dict(fixture.check_arguments)
    arguments["selection"] = FinlandOperativeClauseSelection(
        selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
        rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        candidate_count=0,
        detail="synthetic independent withheld fact",
    )
    return dataclasses.replace(fixture, check_arguments=arguments)


def _forge_work(fixture: _Fixture) -> _Fixture:
    arguments = dict(fixture.check_arguments)
    arguments["affecting_work_id"] = "2026/999"
    return dataclasses.replace(fixture, check_arguments=arguments)


def _forge_parse(fixture: _Fixture) -> _Fixture:
    arguments = dict(fixture.check_arguments)
    arguments["normalized_parser_text"] = (
        arguments["normalized_parser_text"] + " "
    )
    return dataclasses.replace(fixture, check_arguments=arguments)


def _forge_account_check(fixture: _Fixture) -> _Fixture:
    arguments = dict(fixture.check_arguments)
    agreement = arguments["emitted_account_check"]
    assert type(agreement) is SourceExpressionDenominatorAgreement
    substituted = dataclasses.replace(
        agreement,
        account_root="sha256:" + "0" * 64,
    )
    relation = dataclasses.replace(
        fixture.relation,
        emitted_account_check=substituted,
    )
    arguments["emitted_account_check"] = substituted
    return _Fixture(
        relation=relation,
        check_arguments=arguments,
        parse_result=fixture.parse_result,
    )


def _forge_root(fixture: _Fixture) -> _Fixture:
    relation = copy.copy(fixture.relation)
    object.__setattr__(relation, "relation_root", "sha256:" + "0" * 64)
    return dataclasses.replace(fixture, relation=relation)


_GUARD_FORGERIES = (
    ("_guard_source_acquisition", _forge_source, Code.SOURCE_ACQUISITION),
    ("_guard_selection", _forge_selection, Code.SELECTION),
    ("_guard_work_pair", _forge_work, Code.WORK_PAIR),
    ("_guard_parse_binding", _forge_parse, Code.PARSE_BINDING),
    ("_guard_account_check", _forge_account_check, Code.ACCOUNT_CHECK),
    ("_guard_relation_root", _forge_root, Code.RELATION_ROOT),
)


@pytest.mark.parametrize(
    ("guard_name", "forge", "expected_code"),
    _GUARD_FORGERIES,
    ids=[row[0] for row in _GUARD_FORGERIES],
)
def test_removing_each_runtime_guard_admits_its_isolating_forgery(
    guard_name: str,
    forge: Any,
    expected_code: Code,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forged = forge(_fixture())
    assert _codes(_check(forged)) == (expected_code,)
    monkeypatch.setattr(checker, guard_name, lambda *args, **kwargs: ())
    assert type(_check(forged)) is (
        FinlandParserDenominatorReceivingAgreement
    )


def test_authority_guard_is_load_bearing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture()
    monkeypatch.setattr(
        FinlandParserDenominatorReceivingRelation,
        "authorizes_mutation",
        True,
    )
    assert _codes(_check(fixture)) == (Code.AUTHORITY_CONSTANT,)
    monkeypatch.setattr(checker, "_guard_authority", lambda *_args: ())
    assert type(_check(fixture)) is (
        FinlandParserDenominatorReceivingAgreement
    )


def test_closed_diagnostic_vocabulary_has_an_isolating_witness() -> None:
    covered = {
        Code.AUTHORITY_CONSTANT,
        *(row[2] for row in _GUARD_FORGERIES),
        Code.RELATION_SPECIES,
    }
    assert covered == set(Code)
    assert _codes(
        check_finland_parser_denominator_receiving(
            object(),  # ty: ignore[invalid-argument-type]
            **_fixture().check_arguments,
        )
    ) == (Code.RELATION_SPECIES,)


def test_relation_root_is_deterministic_across_python_hash_seeds() -> None:
    script = """
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.source_expression_denominator_check import check_source_expression_denominator
from lawvm.finland.metadata import get_johtolause_source_selection
from lawvm.finland.parser_denominator_receiving import build_finland_parser_denominator_receiving_relation
text = 'muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:'
raw = ('''<akomaNtoso xmlns=\"http://docs.oasis-open.org/legaldocml/ns/akn/3.0\"><act><preamble><formula name=\"enactingClause\"><p>Valtioneuvoston päätöksen mukaisesti</p><blockContainer><block name=\"substitutions\"><p>''' + text + '''</p></block></blockContainer></formula></preamble><body/></act></akomaNtoso>''').encode()
parsed = parse_clause(text)
account = parsed.source_expression_denominator
checked = check_source_expression_denominator(account, parser_input_text=text)
relation = build_finland_parser_denominator_receiving_relation(
    raw_source_bytes=raw,
    acquired_clause_text=text,
    acquisition_raw_clause_text=text,
    acquisition_preamble_text=text,
    acquisition_selected_lane='preamble',
    selection=get_johtolause_source_selection(raw),
    received_denominator=account,
    parse_result=parsed,
    emitted_account_check=checked,
    affecting_work_id='2026/87',
    affected_work_id='2023/127',
)
print(relation.relation_root)
"""
    outputs = []
    for seed in ("1", "17", "101"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.strip())
    assert len(set(outputs)) == 1


_PRODUCER_OWNING_MODULES = frozenset(
    {
        "lawvm.finland.johtolause.api",
        "lawvm.finland.johtolause.source_expression_denominator",
        "lawvm.finland.metadata",
        "lawvm.finland.parser_denominator_receiving",
        "lawvm.finland.process_pipeline",
    }
)
_RUNTIME_MODULE_ACCESS_NAMES = frozenset(
    {
        "__import__",
        "builtins",
        "compile",
        "eval",
        "exec",
        "import_module",
        "importlib",
        "modules",
        "sys",
    }
)
_REFUSED_MODULE_BINDINGS = frozenset(
    _PRODUCER_OWNING_MODULES
    | {
        "lawvm.finland",
        "lawvm.finland.johtolause",
    }
)


def _refuses_module_path(dotted: str) -> bool:
    """Whether a dotted path names a refused module, however anchored.

    A relative import carries only its trailing segments here, so a
    suffix match is used. It over-matches a same-named module from
    another package, which is an accepted cost for an alert.
    """

    return any(
        dotted == refused or refused.endswith(f".{dotted}")
        for refused in _REFUSED_MODULE_BINDINGS
    )


def _mentioned_identifiers(source: str) -> frozenset[str]:
    """Identifiers the source mentions, for the source-change alert.

    This is an ALERT, not an admission boundary. It collects the node
    kinds listed below; a candidate can reach an owner without appearing
    here, so a clean result is NOT evidence of independence. The property
    itself is observed by ``_producer_reentry_tripwires``, which sees the
    call however it is spelled.

    Known uncollected reaches, kept here so the limit is not rediscovered
    as a surprise: an attribute retrieved through a package re-export or a
    parent package object, and a name derived at runtime. Widening this
    list preserves regressions; it does not make the alert complete.
    """

    mentioned: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            mentioned.add(node.id)
        elif isinstance(node, ast.Attribute):
            mentioned.add(node.attr)
        elif isinstance(node, ast.alias):
            mentioned.update(node.name.split("."))
            if node.asname is not None:
                mentioned.add(node.asname)
        elif isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            mentioned.add(node.name)
        elif isinstance(node, ast.arg):
            mentioned.add(node.arg)
        elif isinstance(node, ast.keyword) and node.arg is not None:
            mentioned.add(node.arg)
        elif isinstance(node, ast.MatchClass):
            mentioned.update(node.kwd_attrs)
        elif isinstance(node, ast.MatchMapping) and node.rest is not None:
            mentioned.add(node.rest)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            if node.name is not None:
                mentioned.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            mentioned.update(node.names)
        elif isinstance(
            node, (ast.TypeVar, ast.TypeVarTuple, ast.ParamSpec)
        ):
            mentioned.add(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name is not None:
            mentioned.add(node.name)
    return frozenset(mentioned)


def _bound_producer_modules(source: str) -> tuple[str, ...]:
    """Producer modules the source binds as a module OBJECT.

    Part of the same source-change alert. ``from M import <carrier>``
    binds carriers, not the module, and stays free: that is how the
    checker legitimately takes typed values out of a module that also
    owns a producer. Refused are ``import M``, ``from P import M`` where
    ``P.M`` is a producer module or one of its parent packages, and any
    star import.

    A relative import is compared by its trailing segments because this
    alert reads one file without resolving its package context. That is a
    deliberate approximation, and another reason a clean result is not
    evidence of independence.
    """

    bound: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for imported in node.names:
                if imported.name in _REFUSED_MODULE_BINDINGS:
                    bound.add(f"import {imported.name}")
        elif isinstance(node, ast.ImportFrom):
            if any(imported.name == "*" for imported in node.names):
                bound.add(f"star import from {node.module}")
            base = node.module or ""
            for imported in node.names:
                qualified = f"{base}.{imported.name}" if base else imported.name
                if _refuses_module_path(qualified):
                    bound.add(f"from {base} import {imported.name}")
    return tuple(sorted(bound))


def _runtime_module_access_sites(source: str) -> tuple[str, ...]:
    """Named constructs that could obtain a module object at runtime.

    The last part of the source-change alert, and the most clearly
    incomplete: it is a finite sample of spellings, not a capability
    boundary. ``builtins`` reaches the same import machinery without
    naming anything in this set. It is retained because it catches the
    obvious regression cheaply, not because it closes anything.
    """

    found = _mentioned_identifiers(source) & _RUNTIME_MODULE_ACCESS_NAMES
    return tuple(sorted(found))


_PRODUCER_REENTRY_TRIPWIRES = (
    ("lawvm.finland.johtolause.api", "parse_clause"),
    ("lawvm.finland.johtolause.api", "prepare_clause_parser_evidence"),
    ("lawvm.finland.johtolause", "parse_clause"),
    ("lawvm.finland.metadata", "get_johtolause_source_selection"),
    ("lawvm.finland.process_pipeline", "process_muutoslaki"),
    ("lawvm.finland.process_pipeline", "process_muutoslaki_resolved"),
    (
        "lawvm.finland.parser_denominator_receiving",
        "build_finland_parser_denominator_receiving_relation",
    ),
    (
        "lawvm.finland.parser_denominator_receiving",
        "snapshot_finland_parser_denominator_parse_result",
    ),
    (
        "lawvm.finland.johtolause.source_expression_denominator",
        "SourceExpressionDenominatorRecorder",
    ),
    (
        "lawvm.finland.johtolause.source_expression_denominator",
        "SourceExpressionParseObserver",
    ),
)


@contextlib.contextmanager
def _producer_reentry_tripwires() -> Iterator[list[str]]:
    """Replace each producer entry point with a recording tripwire.

    This OBSERVES the property the pin is for — the checker does not
    re-enter a producer while checking — instead of deciding it from
    spelling. A tripwire fires however the call was written: an aliased
    import, a package re-export, a pattern-matched attribute, an
    ``operator.attrgetter``, ``sys.modules``, or ``builtins.__import__``.

    Its limit is coverage, not spelling: it reports the paths the caller
    actually exercises and says nothing about unexercised ones. That is a
    different and more tractable limit than deciding reachability from
    source, which is why it carries the proposition and the source-change
    alert does not.

    The re-export in ``lawvm.finland.johtolause`` is armed alongside its
    defining module because a package alias is a real second route to the
    same producer.
    """

    fired: list[str] = []
    saved: list[tuple[object, str, object]] = []
    armed = [*_PRODUCER_REENTRY_TRIPWIRES]
    # A module-level import in the checker would hold its own reference,
    # so arm the checker's namespace for any owner name it ever binds.
    armed.extend(
        (checker.__name__, owner)
        for owner in sorted(_CHECKER_RESERVED_OWNER_NAMES)
        if hasattr(checker, owner)
    )
    for module_name, attribute in armed:
        module = importlib.import_module(module_name)
        original = getattr(module, attribute)

        def tripwire(
            *arguments: object,
            _owner: str = f"{module_name}::{attribute}",
            **keywords: object,
        ) -> object:
            fired.append(_owner)
            raise AssertionError(f"checker re-entered {_owner}")

        saved.append((module, attribute, original))
        setattr(module, attribute, tripwire)
    try:
        yield fired
    finally:
        for module, attribute, original in reversed(saved):
            setattr(module, attribute, original)


def test_checker_does_not_reenter_producers_while_checking() -> None:
    """The checker completes with every producer entry point armed."""

    fixture = _fixture()
    with _producer_reentry_tripwires() as fired:
        result = _check(fixture)
    assert fired == []
    assert type(result) is FinlandParserDenominatorReceivingAgreement


def test_checker_does_not_reenter_producers_on_nonpositive_paths() -> None:
    """Disagreement and withheld routes must not re-enter either."""

    withheld = FinlandOperativeClauseSelection(
        selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
        rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        candidate_count=0,
        detail="no structural operative block was available",
    )
    unavailable = FinlandParserDenominatorSelectionUnavailable.from_diagnostic(
        exception_type="SelectorError",
        detail="selector failed",
    )
    fixtures = [
        _fixture(raw_source_bytes=_WITHHELD_XML, selection=withheld),
        _fixture(selection=unavailable),
        _fixture(affecting_work_id="2026/99"),
        _fixture(text=_OTHER_TEXT),
    ]
    disagreeing = _fixture()
    swapped = dict(disagreeing.check_arguments)
    swapped["acquired_clause_text"] = _OTHER_TEXT
    with _producer_reentry_tripwires() as fired:
        for fixture in fixtures:
            _check(fixture)
        check_finland_parser_denominator_receiving(
            disagreeing.relation, **swapped
        )
    assert fired == []


@pytest.mark.parametrize(
    ("module_name", "attribute"),
    _PRODUCER_REENTRY_TRIPWIRES,
    ids=[f"{m}::{a}" for m, a in _PRODUCER_REENTRY_TRIPWIRES],
)
def test_producer_reentry_tripwires_fire_when_a_producer_is_called(
    module_name: str,
    attribute: str,
) -> None:
    """The observation must be able to fail, or it proves nothing."""

    with _producer_reentry_tripwires() as fired:
        module = importlib.import_module(module_name)
        with pytest.raises(AssertionError):
            getattr(module, attribute)()
    assert fired == [f"{module_name}::{attribute}"]


def test_producer_reentry_tripwires_restore_every_entry_point() -> None:
    """An observation that leaked a tripwire would poison later tests."""

    before = {
        (module_name, attribute): getattr(
            importlib.import_module(module_name), attribute
        )
        for module_name, attribute in _PRODUCER_REENTRY_TRIPWIRES
    }
    with _producer_reentry_tripwires():
        pass
    after = {
        (module_name, attribute): getattr(
            importlib.import_module(module_name), attribute
        )
        for module_name, attribute in _PRODUCER_REENTRY_TRIPWIRES
    }
    assert before == after


def _reach_by_match_class() -> object:
    import lawvm.finland.johtolause as package

    match package:
        case object(parse_clause=reached):
            return reached(_TEXT)
    raise AssertionError("pattern did not match")


def _reach_by_parent_package_attribute() -> object:
    import lawvm.finland.johtolause as package

    return getattr(package.api, "parse" + "_clause")(_TEXT)


def _reach_by_builtins_import() -> object:
    import builtins

    module = getattr(builtins, "__im" + "port__")(
        "lawvm.finland.johtolause.api", fromlist=["*"]
    )
    return getattr(module, "parse" + "_clause")(_TEXT)


def _reach_by_module_table() -> object:
    return sys.modules["lawvm.finland.johtolause.api"].__dict__[
        "parse" + "_clause"
    ](_TEXT)


_ALERT_BLIND_REACHES = (
    ("match_class_attribute", _reach_by_match_class),
    ("parent_package_attribute", _reach_by_parent_package_attribute),
    ("builtins_import", _reach_by_builtins_import),
    ("interpreter_module_table", _reach_by_module_table),
)


@pytest.mark.parametrize(
    ("reach_name", "reach"),
    _ALERT_BLIND_REACHES,
    ids=[name for name, _ in _ALERT_BLIND_REACHES],
)
def test_runtime_tripwires_catch_reaches_the_source_alert_misses(
    reach_name: str,
    reach: "Callable[[], object]",
) -> None:
    """The observation carries the proposition the alert cannot.

    Each of these reaches the real parser. Written into a candidate
    checker they would leave the source alert clean, which is why the
    alert is not the independence evidence. The tripwire fires on every
    one, because it watches the entry point rather than the spelling.
    """

    with _producer_reentry_tripwires() as fired:
        with pytest.raises(AssertionError):
            reach()
    assert len(fired) == 1, reach_name


def test_checker_source_names_no_producer_owner() -> None:
    """Source-change alert: today's checker names no owner.

    This is not the independence evidence. That is
    ``test_checker_does_not_reenter_producers_while_checking``.
    """

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _mentioned_identifiers(source).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    )


def test_checker_binds_no_producer_module_object() -> None:
    """Source-change alert: no producer module object is imported."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _bound_producer_modules(source) == ()


def test_checker_obtains_no_module_object_at_runtime() -> None:
    """The obvious runtime-module-access spellings stay absent."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _runtime_module_access_sites(source) == ()


def _module_direct_call(owner: str) -> str:
    return f"\n\ndef synthetic_escape() -> None:\n    {owner}()\n"


def _module_aliased_import(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\ndef synthetic_escape() -> None:\n    _aliased()\n"
    )


def _module_attribute_call(owner: str) -> str:
    return (
        "\n\nimport lawvm.synthetic as _owner_module\n"
        f"\n\ndef synthetic_escape() -> None:\n    _owner_module.{owner}()\n"
    )


def _function_local_import(owner: str) -> str:
    return (
        "\n\ndef synthetic_escape() -> None:\n"
        f"    from lawvm.synthetic import {owner} as _local\n"
        "    _local()\n"
    )


def _method_local_import(owner: str) -> str:
    return (
        "\n\nclass SyntheticEscape:\n"
        "    def escape(self) -> None:\n"
        f"        from lawvm.synthetic import {owner} as _local\n"
        "        _local()\n"
    )


def _class_body_import(owner: str) -> str:
    return (
        "\n\nclass SyntheticEscape:\n"
        f"    from lawvm.synthetic import {owner} as _local\n"
        "    values = [_local() for _ in (0,)]\n"
    )


def _argument_default(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\ndef synthetic_escape(value=_aliased()) -> object:\n"
        "    return value\n"
    )


def _annotation_expression(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\ndef synthetic_escape() -> _aliased():\n    return None\n"
    )


def _decorator_reference(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\n@_aliased\ndef synthetic_escape() -> None:\n    return None\n"
    )


def _class_base_expression(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\nclass SyntheticEscape(type(_aliased())):\n    pass\n"
    )


def _metaclass_keyword(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "\n\nclass SyntheticEscape(metaclass=_aliased):\n    pass\n"
    )


def _assignment_alias_hop(owner: str) -> str:
    return (
        f"\n\nfrom lawvm.synthetic import {owner} as _aliased\n"
        "_hop = _aliased\n"
        "\n\ndef synthetic_escape() -> None:\n    _hop()\n"
    )


def _conditional_import(owner: str) -> str:
    return (
        "\n\ndef synthetic_escape() -> None:\n"
        "    if True:\n"
        f"        from lawvm.synthetic import {owner} as _local\n"
        "        _local()\n"
    )


_PIN_REACHING_SHAPES = (
    ("module_direct_call", _module_direct_call),
    ("module_aliased_import", _module_aliased_import),
    ("module_attribute_call", _module_attribute_call),
    ("function_local_import", _function_local_import),
    ("method_local_import", _method_local_import),
    ("class_body_import", _class_body_import),
    ("argument_default", _argument_default),
    ("annotation_expression", _annotation_expression),
    ("decorator_reference", _decorator_reference),
    ("class_base_expression", _class_base_expression),
    ("metaclass_keyword", _metaclass_keyword),
    ("assignment_alias_hop", _assignment_alias_hop),
    ("conditional_import", _conditional_import),
)


@pytest.mark.parametrize(
    "reserved_owner", sorted(_CHECKER_RESERVED_OWNER_NAMES)
)
@pytest.mark.parametrize(
    ("shape_name", "shape"),
    _PIN_REACHING_SHAPES,
    ids=[name for name, _ in _PIN_REACHING_SHAPES],
)
def test_checker_ast_pin_recognizes_each_named_owner(
    reserved_owner: str,
    shape_name: str,
    shape: Callable[[str], str],
) -> None:
    """Each owner is flagged through each enumerated reaching shape."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert (
        _mentioned_identifiers(source + shape(reserved_owner))
        & _CHECKER_RESERVED_OWNER_NAMES
        == {reserved_owner}
    ), shape_name


_PIN_PRESERVED_FREEDOMS = (
    (
        "ordinary_attribute_call",
        "\n\ndef synthetic_helper(text: str) -> str:\n"
        "    return text.strip()\n",
    ),
    (
        "module_attribute_call",
        "\n\nimport json as _local_json\n"
        "\n\ndef synthetic_helper(value: object) -> str:\n"
        "    return _local_json.dumps(value)\n",
    ),
    (
        "unrelated_imported_helper",
        "\n\nfrom lawvm.synthetic import unrelated_helper as _helper\n"
        "\n\ndef synthetic_helper() -> object:\n    return _helper()\n",
    ),
    (
        "reused_local_name_in_two_scopes",
        "\n\ndef synthetic_first() -> object:\n"
        "    from lawvm.synthetic import first_helper as _local\n"
        "    return _local()\n"
        "\n\ndef synthetic_second() -> object:\n"
        "    from lawvm.synthetic import second_helper as _local\n"
        "    return _local()\n",
    ),
    (
        "accepted_checker_call_under_its_alias",
        "\n\ndef synthetic_reconstruction(account: object) -> object:\n"
        "    return _check_received_denominator(\n"
        "        account, parser_input_text=\"muutetaan 3 §\"\n"
        "    )\n",
    ),
)


@pytest.mark.parametrize(
    ("freedom_name", "addition"),
    _PIN_PRESERVED_FREEDOMS,
    ids=[name for name, _ in _PIN_PRESERVED_FREEDOMS],
)
def test_checker_ast_pin_preserves_owned_helper_freedom(
    freedom_name: str,
    addition: str,
) -> None:
    """Checker-owned code that names no owner must stay free."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _mentioned_identifiers(source + addition).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    ), freedom_name


_COMPUTED_LOOKUP_ESCAPES = (
    (
        "getattr_on_module_object",
        "\n\nimport lawvm.finland.johtolause.api\n"
        "\n\ndef synthetic_escape() -> None:\n"
        '    getattr(lawvm.finland.johtolause.api, "parse" + "_clause")()\n',
        ("import lawvm.finland.johtolause.api",),
    ),
    (
        "vars_on_aliased_module",
        "\n\nimport lawvm.finland.johtolause.api as _api\n"
        "\n\ndef synthetic_escape() -> None:\n"
        '    vars(_api)["parse" + "_clause"]()\n',
        ("import lawvm.finland.johtolause.api",),
    ),
    (
        "attrgetter_on_aliased_module",
        "\n\nimport operator\n"
        "\n\nimport lawvm.finland.johtolause.api as _api\n"
        "\n\ndef synthetic_escape() -> None:\n"
        '    operator.attrgetter("parse" + "_clause")(_api)()\n',
        ("import lawvm.finland.johtolause.api",),
    ),
    (
        "globals_after_star_import",
        "\n\nfrom lawvm.finland.johtolause.api import *\n"
        "\n\ndef synthetic_escape() -> None:\n"
        '    globals()["parse" + "_clause"]()\n',
        ("star import from lawvm.finland.johtolause.api",),
    ),
    (
        "submodule_bound_by_from_import",
        "\n\nfrom lawvm.finland.johtolause import api\n"
        "\n\ndef synthetic_escape() -> None:\n"
        '    vars(api)["parse" + "_clause"]()\n',
        ("from lawvm.finland.johtolause import api",),
    ),
)


@pytest.mark.parametrize(
    ("escape_name", "addition", "expected_binds"),
    _COMPUTED_LOOKUP_ESCAPES,
    ids=[name for name, _, _ in _COMPUTED_LOOKUP_ESCAPES],
)
def test_computed_lookup_escapes_are_closed_at_the_module_object(
    escape_name: str,
    addition: str,
    expected_binds: tuple[str, ...],
) -> None:
    """A computed-string reach names no owner but is still flagged.

    Each candidate reaches a producer through a string the mention alert
    cannot see; each is flagged instead by the module object it binds.
    Other computed reaches are NOT flagged here — see
    ``test_runtime_tripwires_catch_reaches_the_source_alert_misses``.
    """

    source = Path(checker.__file__).read_text(encoding="utf-8")
    candidate = source + addition
    assert _mentioned_identifiers(candidate).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    ), escape_name
    assert _bound_producer_modules(candidate) == expected_binds


def test_fully_computed_reach_is_flagged_at_runtime_module_access() -> None:
    """Naming neither the owner nor the module still leaves a site."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    candidate = (
        source
        + "\n\ndef synthetic_escape() -> None:\n"
        + '    module = importlib.import_module("lawvm.finland" + ".johtolause.api")\n'
        + '    getattr(module, "parse" + "_clause")()\n'
    )
    assert _mentioned_identifiers(candidate).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    )
    assert _bound_producer_modules(candidate) == ()
    assert _runtime_module_access_sites(candidate) == (
        "import_module",
        "importlib",
    )


def test_carrier_from_import_of_a_producer_module_stays_free() -> None:
    """Taking a typed value from a producer module is not binding it."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    candidate = (
        source
        + "\n\nfrom lawvm.finland.metadata import (\n"
        + "    FinlandOperativeClauseSelectionStatus as _status,\n"
        + ")\n"
        + "\n\ndef synthetic_helper() -> object:\n    return _status\n"
    )
    assert _bound_producer_modules(candidate) == ()
    assert _mentioned_identifiers(candidate).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    )


def test_new_modules_have_no_decision_or_operation_symbols() -> None:
    forbidden_fragments = (
        "eligib",
        "subject",
        "activation",
        "resolvedop",
        "legaloperation",
    )
    for module in (relation_owner, checker):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        symbols: list[str] = []
        for node in ast.walk(tree):
            if isinstance(
                node,
                (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                symbols.append(node.name)
            elif isinstance(node, ast.Name):
                symbols.append(node.id)
            elif isinstance(node, ast.Attribute):
                symbols.append(node.attr)
            elif isinstance(node, ast.arg):
                symbols.append(node.arg)
        assert all(
            fragment not in symbol.lower()
            for fragment in forbidden_fragments
            for symbol in symbols
        )
