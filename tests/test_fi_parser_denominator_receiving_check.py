"""Independent-checker and field-freedom tests for process receiving."""

import ast
from collections.abc import Callable
import copy
import dataclasses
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
        "compile",
        "eval",
        "exec",
        "import_module",
        "importlib",
        "modules",
        "sys",
    }
)


def _mentioned_identifiers(source: str) -> frozenset[str]:
    """Every identifier one candidate source mentions.

    A top-level owner cannot be reached without naming it somewhere: in an
    import, as a bare name, or as an attribute. Matching mentions rather
    than call expressions is what makes this pin total over the static
    grammar. It needs no enumeration of call forms — a decorator, a
    ``metaclass=`` keyword, a default argument, an annotation, a class
    base and an ordinary call are all covered by the same rule — and no
    enumeration of binding forms, since an assignment alias still has to
    name the owner once to bind it.

    The rule is therefore stronger than "does not call": the checker must
    not NAME any owner, even to compare a type against it.

    Reaching an owner without naming it means looking it up from a
    computed string, which needs a producer module OBJECT to look in. A
    module object is obtained either by an import statement, closed by
    ``_bound_producer_modules``, or at runtime, closed by
    ``_runtime_module_access_sites``. Those three together are what make
    the pin total rather than a list of call shapes.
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
    return frozenset(mentioned)


def _bound_producer_modules(source: str) -> tuple[str, ...]:
    """Every producer module the source binds as a module OBJECT.

    A computed-string lookup — ``getattr``, ``vars``, ``globals``,
    ``operator.attrgetter``, an indexed module dictionary — reaches an
    owner only through a module object holding it. Enumerating the lookup
    helpers would be open-ended; enumerating the five producer-owning
    modules is finite, so this closes the escape at the object rather than
    at the spelling.

    ``from M import <carrier>`` binds carriers, not the module, and stays
    free: that is how the checker legitimately takes typed values from a
    module that also owns a producer. What is refused is ``import M``,
    ``from P import M`` where ``P.M`` is a producer module, and any star
    import, which publishes producer names into the candidate namespace.
    """

    bound: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for imported in node.names:
                if imported.name in _PRODUCER_OWNING_MODULES:
                    bound.add(f"import {imported.name}")
        elif isinstance(node, ast.ImportFrom):
            if any(imported.name == "*" for imported in node.names):
                bound.add(f"star import from {node.module}")
            for imported in node.names:
                qualified = f"{node.module}.{imported.name}"
                if node.module and qualified in _PRODUCER_OWNING_MODULES:
                    bound.add(f"from {node.module} import {imported.name}")
    return tuple(sorted(bound))


def _runtime_module_access_sites(source: str) -> tuple[str, ...]:
    """Every construct that could obtain a module object at runtime.

    A candidate that imports nothing forbidden and names no owner can
    still load the producer module from a computed string. The ways to
    obtain a module object at runtime are finite — the import machinery,
    the interpreter's own module table, and arbitrary code execution — so
    this closes the residue the other two rules leave.
    """

    found = _mentioned_identifiers(source) & _RUNTIME_MODULE_ACCESS_NAMES
    return tuple(sorted(found))


def test_checker_ast_cannot_reenter_producers_or_process() -> None:
    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _mentioned_identifiers(source).isdisjoint(_CHECKER_RESERVED_OWNER_NAMES)


def test_checker_binds_no_producer_module_object() -> None:
    """A statically imported producer module object must be absent."""

    source = Path(checker.__file__).read_text(encoding="utf-8")
    assert _bound_producer_modules(source) == ()


def test_checker_obtains_no_module_object_at_runtime() -> None:
    """The last way past the pin must be closed, not assumed."""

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
    """Every owner is rejected through every shape that can reach it."""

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
    """A computed-string reach names no owner but must still be refused.

    Each candidate reaches a producer through a string the mention rule
    cannot see. None is caught by naming; every one is caught by the
    module object it needs.
    """

    source = Path(checker.__file__).read_text(encoding="utf-8")
    candidate = source + addition
    assert _mentioned_identifiers(candidate).isdisjoint(
        _CHECKER_RESERVED_OWNER_NAMES
    ), escape_name
    assert _bound_producer_modules(candidate) == expected_binds


def test_fully_computed_reach_is_closed_at_runtime_module_access() -> None:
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
