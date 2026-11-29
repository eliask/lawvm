"""A validity clause that names a provision does not lower to an unscoped Expiry.

``Expiry`` has no provision scope: through ``compile_amendment_ops`` it becomes
an ``expire`` temporal event for the whole amendment group.  A clause such as
``Lain 5 § on voimassa ...`` therefore must not produce one; it is kept as a
typed ``PARSE.PROVISION_SCOPED_EXPIRY_UNLOWERED`` residual.
"""

import hashlib

import lxml.etree as etree
import pytest

from lawvm.core.clause_ast import MetaClause
from lawvm.core.effect_intent import Expiry
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind, MetaClauseKind
from lawvm.core.timeline import compile_timelines, select_active_version
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.effect_lowering import (
    PROVISION_SCOPED_EXPIRY_RULE_ID,
    lower_meta_clause,
)
from lawvm.finland.helpers import _fi_label_postprocessor, _norm_num_token
from lawvm.finland.metadata import _amendment_expiry_date, _normalize_fi_parse_text, get_johtolause_from_tree
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1
from lawvm.finland.transparent_store import TransparentCorpusStore

_EMPTY_AMENDMENT = b"""<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act name="amendment"><body/></act>
</akomaNtoso>"""


def _compile(johto: str, *, source_ref: str, muutos_tree: "etree._Element | None" = None, strict: bool = False):
    tree = muutos_tree if muutos_tree is not None else etree.fromstring(_EMPTY_AMENDMENT)
    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Perusteksti."),),
        )
    )
    return compile_amendment_ops(
        state,
        [],
        source_model=AmendmentSourceModel.from_tree(tree, source_ref=source_ref),
        johto=johto,
        replay_mode="official_consolidation",
        source_ref=source_ref,
        strict_profile=FINLAND_INGESTION_V1 if strict else None,
    )


def _provision_scoped_residuals(result) -> list:
    return [
        finding
        for finding in result.findings()
        if finding.kind == PROVISION_SCOPED_EXPIRY_RULE_ID
        and finding.detail["reason_code"] == "provision_scoped_expiry_not_law_wide"
    ]


def test_law_wide_expiry_still_lowers_to_an_expire_event() -> None:
    result = _compile("Tämä laki on voimassa 31 päivään joulukuuta 2026.", source_ref="2026/1", strict=True)

    assert [(event.kind, event.expires) for event in result.temporal_events] == [
        ("expire", "2027-01-01")
    ]
    assert _provision_scoped_residuals(result) == []
    assert not result.has_blocking


@pytest.mark.parametrize(
    "johto",
    [
        "Lain 5 § on voimassa 31 päivään joulukuuta 2025.",
        "Lain 3 luku on voimassa 31 päivään joulukuuta 2025.",
        "Sen 2 §:n 3 momentti on voimassa vuoden 2025 loppuun.",
    ],
)
def test_provision_scoped_expiry_is_a_residual_not_an_amendment_expiry(johto: str) -> None:
    result = _compile(johto, source_ref="2026/2")

    assert [event.kind for event in result.temporal_events] == []
    residuals = _provision_scoped_residuals(result)
    assert len(residuals) == 1
    assert residuals[0].role == "obligation"
    assert not result.has_blocking
    assert residuals[0].source_statute == "2026/2"
    assert residuals[0].detail["raw_text"] == johto
    assert residuals[0].detail["clause_kind"] == MetaClauseKind.EXPIRY.value
    strict = _compile(johto, source_ref="2026/2", strict=True)
    assert strict.has_blocking
    assert strict.temporal_events == ()
    [residual] = _provision_scoped_residuals(strict)
    assert residual.blocking


def test_commencement_clause_with_scoped_expiry_tail_does_not_lower_to_expiry() -> None:
    scoped = MetaClause(
        kind=MetaClauseKind.COMMENCEMENT,
        raw_text=(
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025 ja sen 5 § "
            "on voimassa 31 päivään joulukuuta 2025."
        ),
    )
    law_wide = MetaClause(
        kind=MetaClauseKind.COMMENCEMENT,
        raw_text=(
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025 "
            "ja on voimassa 31 päivään joulukuuta 2025."
        ),
    )

    assert lower_meta_clause(scoped) is None
    lowered = lower_meta_clause(law_wide)
    assert isinstance(lowered, Expiry)
    assert lowered.expiry_date is not None
    assert lowered.expiry_date.isoformat() == "2025-12-31"


@pytest.mark.parametrize(
    ("statute_id", "named_provision"),
    [
        # "... sanotussa laissa muutetut pykälät ja 7 luvun otsake tulevat
        # jälleen voimaan ..." — the validity end belongs to another act and
        # the clause names chapter 7.  Base lowered it to an amendment-wide
        # Expiry dated 1932-02-12 (the cited act's issue date).
        ("1934/432", "7 luvun otsake"),
        # "... opintotukilakiin ... väliaikaisesti lisätty 10 a§, jonka
        # voimassaoloaikaa on jatkettu ..." — a repeal johtolause.  Base
        # lowered it to an amendment-wide Expiry dated 1972-01-14.
        ("1990/684", "10 a§"),
    ],
)
def test_real_johtolause_naming_a_provision_emits_no_expire_event(
    statute_id: str, named_provision: str
) -> None:
    source = get_corpus_store(readonly=True).read_source(statute_id)
    assert source is not None, f"{statute_id} missing from the Finlex archive"
    tree = etree.fromstring(source)
    johto = _normalize_fi_parse_text(get_johtolause_from_tree(tree))
    assert named_provision in johto

    result = _compile(johto, source_ref=statute_id, muutos_tree=tree)

    assert [event.kind for event in result.temporal_events if event.kind == "expire"] == []
    residuals = _provision_scoped_residuals(result)
    assert len(residuals) == 1
    assert named_provision in str(residuals[0].detail["raw_text"])


def _process_archived_amendment(
    parent: str, amendment: str, *, strict: bool = False, retain_captures: bool = False,
):
    store = get_corpus_store(readonly=True)
    raw = store.read_source(parent)
    assert raw is not None
    ctx = StatuteContext.from_xml(raw, _fi_label_postprocessor)
    state = ReplayState(ir=ctx.base_ir)
    operations = []
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment,
            parent_id=parent,
            state=state,
            ctx=ctx,
            replay_mode="legal_pit",
            corpus=store,
            explicit_outside_selected_family_compatibility=True,
            retain_history_composition_process_evidence=retain_captures,
            strict_profile=FINLAND_INGESTION_V1 if strict else None,
        ),
        ProcessAmendmentSinks(lo_ops_out=operations),
    )
    return ctx, result, operations


def _replace_archived_amendment(
    monkeypatch: pytest.MonkeyPatch, amendment_id: str, root: etree._Element,
) -> None:
    replacement = etree.tostring(root)
    original_read = TransparentCorpusStore._read_source_bytes

    def read_varying_source(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        return replacement if (sid, lang) == (amendment_id, "fin") else original_read(self, sid, lang)

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_varying_source)


def test_archived_2021_632_defers_each_member_of_the_section_range() -> None:
    ctx, result, operations = _process_archived_amendment("2016/66", "2021/632", retain_captures=True)
    expected = {"chapter:4/section:19", "chapter:4/section:19a", "chapter:4/section:19b", "chapter:4/section:19c"}
    assert {str(op.target) for op in operations if op.source and op.source.effective == "2023-01-01"} == expected
    assert {op.source.effective for op in operations if op.source and str(op.target) not in expected} == {"2021-07-01"}
    [scoped] = [event for event in result.temporal_events if event.effective == "2023-01-01"]
    assert {str(address) for address in scoped.scope.exact_addresses} == expected
    [process] = result.composition_process_evidence
    [captured] = [
        capture.emitted_operation for capture in process.member_emission_captures
        if str(capture.emitted_operation.target) == "chapter:4/section:19"
    ]
    assert captured.source is not None and captured.source.effective == "2023-01-01"
    assert any(operation is captured for operation in operations)
    assert any(operation is captured for operation in process.emitted_operations)
    assert any(operation is captured for operation in process.candidate_admission.input_items)
    timelines = compile_timelines(
        IRStatute(statute_id="2016/66", title=ctx.title, body=ctx.base_ir),
        operations,
        base_date="2016-03-31",
        label_norm=_norm_num_token,
        temporal_events=result.temporal_events,
    )
    for address in scoped.scope.exact_addresses:
        before = select_active_version(timelines[address], "2022-12-31", query_type="in_force")
        after = select_active_version(timelines[address], "2023-01-01", query_type="in_force")
        if str(address) == "chapter:4/section:19":
            assert before is not None and before.content is not None
            assert "Jäsenyhteisöjen maksuosuudet" in irnode_to_text(before.content)
            assert after is not None and after.content is not None
            assert "Jäsenyhteisöjen maksut Kevan" in irnode_to_text(after.content)
        else:
            assert before is None
        assert after is not None and after.source is not None
        assert after.effective == "2023-01-01"
        assert after.source.statute_id == "2021/632"


def test_archived_2018_392_publishes_the_unmarked_sibling_date() -> None:
    ctx, result, operations = _process_archived_amendment("1993/666", "2018/392")
    assert {
        str(op.target): op.source.effective for op in operations if op.source is not None
    } == {
        "section:6": "2019-02-01",
        "section:7": "2019-02-01",
        "section:23": "2018-06-01",
        "section:24": "2018-06-01",
    }
    [event] = result.temporal_events
    assert {str(address) for address in event.scope.exact_addresses} == {"section:6", "section:7"}
    timelines = compile_timelines(
        IRStatute(statute_id="1993/666", title=ctx.title, body=ctx.base_ir),
        operations,
        base_date="1993-08-01",
        label_norm=_norm_num_token,
        temporal_events=result.temporal_events,
    )
    for address in event.scope.exact_addresses:
        previous = select_active_version(timelines[address], "2019-01-31", query_type="in_force")
        current = select_active_version(timelines[address], "2019-02-01", query_type="in_force")
        assert previous is not None and previous.effective == "1993-08-01"
        assert current is not None and current.source is not None
        assert current.source.statute_id == "2018/392"
        assert previous.content is not None and current.content is not None
        assert irnode_to_text(previous.content) != irnode_to_text(current.content)


@pytest.mark.parametrize("strict", [False, True])
def test_archived_2001_124_withholds_contingent_sibling_commencement(strict: bool) -> None:
    ctx, result, operations = _process_archived_amendment("1994/719", "2001/124", strict=strict)
    assert result.output.ir == ctx.base_ir
    assert operations == []
    assert result.temporal_events == ()
    [refusal] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert refusal.blocking
    assert "13 b §:n 1 ja 2 momentti" in refusal.detail["clause_text"]
    assert "asetuksella säädettävänä ajankohtana" in refusal.detail["clause_text"]


def test_archived_2009_1223_keeps_the_introductory_paragraph_commencement() -> None:
    _, result, operations = _process_archived_amendment("2007/568", "2009/1223")
    [dated] = [
        op for op in operations
        if op.source is not None and op.source.effective == "2011-01-01"
    ]
    assert dated.target.path[-3:] == (("section", "72"), ("subsection", "2"), ("intro", ""))
    [event] = result.temporal_events
    assert event.scope.exact_addresses == (dated.target,)


def test_archived_2019_511_does_not_use_the_general_date_for_an_unsplit_payload() -> None:
    ctx, result, operations = _process_archived_amendment("2012/746", "2019/511", strict=True)
    assert result.output.ir == ctx.base_ir
    assert operations == []
    [refusal] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert refusal.blocking
    assert refusal.detail["reason"] == "scoped_commencement_payload_boundary_unproved"
    assert "8 luvun 8 §:n 1 ja 2 momentti tulee voimaan" in refusal.detail["clause_text"]


def test_archived_2026_31_preserves_both_chapter_commencement_populations() -> None:
    _, result, operations = _process_archived_amendment("1978/38", "2026/31", strict=True)
    assert len(operations) == 41
    chapters_by_date = {
        event.effective: {address.path[0][1] for address in event.scope.exact_addresses}
        for event in result.temporal_events
    }
    assert chapters_by_date == {
        "2026-06-19": {"1", "6", "6a"},
        "2026-11-20": {"7", "7a"},
    }


def test_archived_2023_1241_binds_anaphoric_commencement_after_own_application_clause() -> None:
    _, result, operations = _process_archived_amendment("2014/938", "2023/1241", strict=True)
    expected = {"chapter:1/section:7", "chapter:2/section:9", "chapter:8/section:52"}
    assert {
        str(op.target) for op in operations if op.source is not None and op.source.effective == "2025-01-01"
    } == expected
    [commencement] = result.temporal_events
    assert commencement.effective == "2025-01-01"
    assert {str(address) for address in commencement.scope.exact_addresses} == expected


@pytest.mark.parametrize("strict", [False, True])
def test_chapter_and_section_overlap_withholds_before_rewriting_either_scope(monkeypatch, strict: bool) -> None:
    store = get_corpus_store(readonly=True)
    raw = store.read_source("2026/31")
    assert raw is not None
    root = etree.fromstring(raw)
    content = root.find('./{*}act/{*}body/{*}hcontainer[@name="entryIntoForce"]/{*}content')
    assert content is not None
    etree.SubElement(content, f"{{{etree.QName(content).namespace}}}p").text = (
        "Lain 7 luvun 16 b § tulee voimaan 1 päivänä tammikuuta 2027."
    )
    _replace_archived_amendment(monkeypatch, "2026/31", root)
    ctx, result, operations = _process_archived_amendment("1978/38", "2026/31", strict=strict)
    assert operations == []
    assert result.temporal_events == ()
    assert result.output.ir == ctx.base_ir
    refusals = [f for f in result.findings() if f.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert len(refusals) == 2
    assert all(f.blocking and f.detail["reason"] == "chapter_section_commencement_overlap_unresolved" for f in refusals)
    assert any("7 ja 7 a luku" in f.detail["clause_text"] for f in refusals)
    assert any("7 luvun 16 b §" in f.detail["clause_text"] for f in refusals)


@pytest.mark.parametrize("foreign", [False, True])
def test_enacted_commencement_withholds_a_quoted_or_foreign_section(monkeypatch, foreign: bool) -> None:
    store = get_corpus_store(readonly=True)
    raw = store.read_source("2026/31")
    assert raw is not None
    root = etree.fromstring(raw)
    content = root.find('./{*}act/{*}body/{*}hcontainer[@name="entryIntoForce"]/{*}content')
    assert content is not None
    prefix = f"{{{etree.QName(content).namespace}}}"
    scope = "7 luvun 16 b § tulee voimaan 1 päivänä tammikuuta 2027."
    if foreign:
        etree.SubElement(content, prefix + "p").text = (
            "Laki esimerkkilaista (275/2017) tulee voimaan 1 päivänä tammikuuta 2024."
        )
        etree.SubElement(content, prefix + "p").text = f"Sen {scope}"
    else:
        quote = etree.SubElement(content, prefix + "quotedStructure")
        etree.SubElement(quote, prefix + "p").text = f"Lain {scope}"
    _replace_archived_amendment(monkeypatch, "2026/31", root)
    ctx, result, operations = _process_archived_amendment("1978/38", "2026/31", strict=True)
    assert operations == []
    assert result.temporal_events == ()
    assert result.output.ir == ctx.base_ir
    findings = [f for f in result.findings() if f.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert any(
        f.blocking and f.detail["reason"] == "scoped_commencement_source_boundary_unproved"
        and "7 luvun 16 b §" in f.detail["clause_text"] for f in findings
    )


def test_archived_2009_116_retains_all_dates_in_the_unbound_annex_clause() -> None:
    ctx, result, operations = _process_archived_amendment("2007/680", "2009/116", strict=True)
    assert result.output.ir == ctx.base_ir
    assert operations == []
    [refusal] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert refusal.blocking
    assert "Liitteen 3.2 kohta" in refusal.detail["clause_text"]
    assert "3.3 kohta" in refusal.detail["clause_text"] and "3.5 kohta" in refusal.detail["clause_text"]


def test_archived_2013_546_reads_commencement_after_the_horizontal_separator() -> None:
    _, result, operations = _process_archived_amendment("2003/352", "2013/546")
    assert {
        (str(op.target), op.action.value, op.source.effective) for op in operations if op.source
    } == {
        ("chapter:1/section:1", "repeal", "2014-01-01"),
        ("chapter:3/section:6", "repeal", "2014-01-01"),
        ("chapter:3/section:9", "repeal", "2014-01-01"),
        ("chapter:4/section:13", "repeal", "2014-01-01"),
    }
    [boundary] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_SOURCE_BOUNDARY"]
    assert boundary.detail["excluded_from_section"] is None
    assert "Asetuksen 25 § tulee kuitenkin voimaan" in boundary.detail["clause_text"]


def test_archived_2018_1309_keeps_commencement_out_of_the_last_replacement_payload() -> None:
    source = get_corpus_store(readonly=True).read_source("2018/1309")
    assert source is not None
    _, result, operations = _process_archived_amendment("2007/893", "2018/1309", retain_captures=True)
    [process] = result.composition_process_evidence
    [delayed] = [op for op in operations if op.source and op.source.effective == "2019-01-01"]
    assert str(delayed.target) == "chapter:6/section:21/subsection:3"
    assert any(capture.emitted_operation is delayed for capture in process.member_emission_captures)
    assert any(candidate is delayed for candidate in process.candidate_admission.input_items)
    [last] = [op for op in operations if str(op.target) == "chapter:9/section:38"]
    assert last.source is not None and last.source.effective == "2018-12-31"
    assert last.payload is not None
    rendered = irnode_to_text(last.payload)
    assert "umpirenkain tai telaketjuin varustettu" in rendered
    assert "tulee voimaan" not in rendered
    [boundary] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_SOURCE_BOUNDARY"]
    assert boundary.detail["excluded_from_section"] == "38"
    assert boundary.detail["source_sha256"] == hashlib.sha256(source).hexdigest()


def test_nonterminal_scope_paragraph_withholds_instead_of_cutting_payload(monkeypatch) -> None:
    store = get_corpus_store(readonly=True)
    raw = store.read_source("2018/1309")
    assert raw is not None
    root = etree.fromstring(raw)
    [last] = [node for node in root.iterfind(".//{*}section") if node.findtext("./{*}num") == "38 §"]
    trailer = last[-1]
    last.remove(trailer)
    last.insert(len(last) - 1, trailer)
    _replace_archived_amendment(monkeypatch, "2018/1309", root)
    ctx, result, operations = _process_archived_amendment("2007/893", "2018/1309", strict=True)
    assert operations == []
    assert result.output.ir == ctx.base_ir
    [refusal] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert refusal.blocking
    assert refusal.detail["reason"] == "scoped_commencement_source_boundary_unproved"


@pytest.mark.parametrize("strict", [False, True])
def test_archived_2014_163_is_withheld_when_a_sibling_scope_is_unread(strict: bool) -> None:
    ctx, result, operations = _process_archived_amendment("1999/48", "2014/163", strict=strict)
    assert result.output.ir == ctx.base_ir
    assert operations == []
    assert result.temporal_events == ()
    [refusal] = [finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"]
    assert refusal.blocking
    assert "18 k–18 o, 129 ja 130 §:n" in refusal.detail["clause_text"]


@pytest.mark.parametrize(
    ("parent", "amendment"),
    [
        ("2008/946", "2010/1415"),
        ("2008/946", "2011/1517"),
        ("2020/697", "2020/1273"),
        ("2020/697", "2021/582"),
        ("2021/1380", "2022/289"),
    ],
)
def test_archived_embedded_provision_validity_does_not_expire_the_amendment(parent, amendment) -> None:
    raw = get_corpus_store(readonly=True).read_source(amendment)
    assert raw is not None
    assert _amendment_expiry_date(etree.fromstring(raw)) is None

    ctx, result, operations = _process_archived_amendment(parent, amendment)
    assert result.output.ir == ctx.base_ir
    assert operations == []
    assert result.temporal_events == ()
    assert any(
        finding.kind == "TIME.TEMPORARY_SCOPE_UNRESOLVED" and finding.blocking
        for finding in result.findings()
    )
