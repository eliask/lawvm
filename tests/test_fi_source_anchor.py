"""Byte-level source-clause anchoring (SourceAnchor) end-to-end.

These pin the vertical slice that retires the deferred source-anchor debt:

1. ``compute_source_anchor`` captures a verbatim contiguous byte span and is
   fail-loud (returns None, never fabricates) when the clause is absent or
   ambiguous.
2. A real landed receipt produced by the PRODUCTION receipt collector
   (``_collect_op_write_receipt``) carries the anchor it inherited from the
   resolved op's ``OperationSource`` — proving the anchor is not severed before
   the apply boundary.
3. The certificate writer flips ``CERT.SOURCE_ANCHOR_UNAVAILABLE`` to a
   certified ``source_anchor`` only when the anchor RE-VERIFIES against the
   bundled source bytes, and keeps the fail-loud residual otherwise.

The first two are self-contained (no corpus). The certificate flip is tested at
the writer-logic level here; a real-corpus end-to-end build is in
``tests/test_certificate_bundle.py``-adjacent coverage.
"""

import copy
import hashlib
from typing import Any, List, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.provenance import (
    OperationSource,
    SourceAnchor,
    compute_source_anchor,
    compute_source_anchor_after_unique_context,
)
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland import frontend_compile
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpSinks,
    _collect_op_write_receipt,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.frontend_compile import (
    _source_anchor_from_parse_witness,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
from lawvm.finland.johtolause.api import parse_clause, prepare_clause_parser_evidence
from lawvm.finland.metadata import _normalize_johtolause_verbs, get_johtolause
from lawvm.finland.ops import AmendmentOp, ResolvedOp
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_selector_facades import fi_section_target

# ---------------------------------------------------------------------------
# 1. primitive: capture + fail-loud
# ---------------------------------------------------------------------------


_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]


def test_compute_source_anchor_captures_verbatim_span() -> None:
    raw = b"<formula>Muutetaan lain 5 pykala seuraavasti:</formula>"
    clause = "Muutetaan lain 5 pykala seuraavasti:"
    anchor = compute_source_anchor(
        source_artifact_id="2020/1", raw_bytes=raw, clause_text=clause
    )
    assert anchor is not None
    # The byte span re-extracts the exact clause and the quote_hash matches.
    quoted = raw[anchor.byte_offset : anchor.byte_offset + anchor.byte_len]
    assert quoted.decode("utf-8") == clause
    assert anchor.quote_hash == "sha256:" + hashlib.sha256(quoted).hexdigest()
    assert anchor.source_artifact_id == "2020/1"


def test_compute_source_anchor_absent_clause_is_fail_loud() -> None:
    raw = b"<formula>Muutetaan lain 5 pykala</formula>"
    assert (
        compute_source_anchor(
            source_artifact_id="2020/1", raw_bytes=raw, clause_text="not present"
        )
        is None
    )


def test_compute_source_anchor_ambiguous_clause_is_fail_loud() -> None:
    # The clause occurs twice — we cannot certify which occurrence drove a write.
    raw = b"kumotaan 1 pykala. kumotaan 1 pykala."
    assert (
        compute_source_anchor(
            source_artifact_id="2020/1",
            raw_bytes=raw,
            clause_text="kumotaan 1 pykala.",
        )
        is None
    )


def test_parse_witness_span_projects_to_unique_raw_source_anchor() -> None:
    clause = "muutetaan 18 §:n 1 momentti seuraavasti:"
    evidence = prepare_clause_parser_evidence(clause)
    start = next(
        index for index, token in enumerate(evidence.parser_tokens) if token.text == "18"
    )
    end = next(
        index
        for index, token in enumerate(evidence.parser_tokens[start:], start)
        if token.text == "momentti"
    ) + 1
    raw = f"<muutos>{clause}</muutos>".encode()

    anchor = _source_anchor_from_parse_witness(
        source_artifact_id="2020/1",
        source_bytes=raw,
        parse_witness=ParseWitness(
            rule_id="fi.section_ref",
            source_span=(start, end),
        ),
        parser_evidence=evidence,
    )

    assert anchor is not None
    assert raw[anchor.byte_offset : anchor.byte_offset + anchor.byte_len] == (
        "18 §:n 1 momentti"
    ).encode()


def test_parse_witness_anchor_cache_reuses_typed_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated cited compilation reuses only the exact evidence projection."""

    clause = "muutetaan 18 §:n 1 momentti seuraavasti:"
    evidence = prepare_clause_parser_evidence(clause)
    start = next(
        index for index, token in enumerate(evidence.parser_tokens) if token.text == "18"
    )
    end = next(
        index
        for index, token in enumerate(evidence.parser_tokens[start:], start)
        if token.text == "momentti"
    ) + 1
    raw = f"<muutos>{clause}</muutos>".encode()
    witness = ParseWitness(rule_id="fi.section_ref", source_span=(start, end))
    source_digest = hashlib.sha256(raw).hexdigest()
    parser_digest = hashlib.sha256(evidence.parser_text.encode("utf-8")).hexdigest()

    calls = 0
    uncached = frontend_compile._source_anchor_from_parse_witness_uncached

    def counted_uncached(**kwargs: Any) -> SourceAnchor | None:
        nonlocal calls
        calls += 1
        return uncached(**kwargs)

    monkeypatch.setattr(
        frontend_compile,
        "_source_anchor_from_parse_witness_uncached",
        counted_uncached,
    )
    frontend_compile._source_anchor_cache.clear()
    try:
        first = _source_anchor_from_parse_witness(
            source_artifact_id="2020/1",
            source_bytes=raw,
            parse_witness=witness,
            parser_evidence=evidence,
            source_sha256=source_digest,
            parser_text_sha256=parser_digest,
        )
        second = _source_anchor_from_parse_witness(
            source_artifact_id="2020/1",
            source_bytes=raw,
            parse_witness=witness,
            parser_evidence=evidence,
            source_sha256=source_digest,
            parser_text_sha256=parser_digest,
        )
        assert first is not None
        assert second == first
        assert calls == 1
    finally:
        frontend_compile._source_anchor_cache.clear()


def test_parse_witness_repeated_clause_uses_preceding_citation_context() -> None:
    clause = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
    evidence = prepare_clause_parser_evidence(clause)
    start = next(
        index for index, token in enumerate(evidence.parser_tokens) if token.text == "3"
    )
    end = next(
        index
        for index, token in enumerate(evidence.parser_tokens[start:], start)
        if token.text == "§"
    ) + 1
    raw = (
        b"<title>muutetaan asetuksen 3 ja 4 \xc2\xa7 seuraavasti:</title>"
        b"<formula>muutetaan asetuksen <affectedDocument>127/2023</affectedDocument> "
        b"3 ja 4 \xc2\xa7 seuraavasti:</formula>"
    )

    anchor = _source_anchor_from_parse_witness(
        source_artifact_id="2026/87",
        source_bytes=raw,
        parse_witness=ParseWitness(
            rule_id="fi.section_ref",
            source_span=(start, end),
        ),
        parser_evidence=evidence,
    )

    assert anchor is not None
    assert anchor.byte_offset == raw.rfind("3 ja 4 §".encode())
    assert raw[anchor.byte_offset : anchor.byte_offset + anchor.byte_len] == (
        "3 ja 4 §"
    ).encode()


def test_parse_witness_repeated_clause_rejects_duplicate_citation_context() -> None:
    clause = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
    evidence = prepare_clause_parser_evidence(clause)
    start = next(
        index for index, token in enumerate(evidence.parser_tokens) if token.text == "3"
    )
    end = next(
        index
        for index, token in enumerate(evidence.parser_tokens[start:], start)
        if token.text == "§"
    ) + 1
    raw = (
        b"<title>muutetaan asetuksen 3 ja 4 \xc2\xa7 seuraavasti:</title>"
        b"<old>127/2023</old>"
        b"<formula>muutetaan asetuksen <affectedDocument>127/2023</affectedDocument> "
        b"3 ja 4 \xc2\xa7 seuraavasti:</formula>"
    )

    assert (
        _source_anchor_from_parse_witness(
            source_artifact_id="2026/87",
            source_bytes=raw,
            parse_witness=ParseWitness(
                rule_id="fi.section_ref",
                source_span=(start, end),
            ),
            parser_evidence=evidence,
        )
        is None
    )


def test_parse_witness_span_anchor_refuses_ambiguous_or_invalid_projection() -> None:
    clause = "muutetaan 18 §:n 1 momentti seuraavasti:"
    evidence = prepare_clause_parser_evidence(clause)
    start = next(
        index for index, token in enumerate(evidence.parser_tokens) if token.text == "18"
    )
    end = next(
        index
        for index, token in enumerate(evidence.parser_tokens[start:], start)
        if token.text == "momentti"
    ) + 1
    raw = (clause + " " + clause).encode("utf-8")
    witness = ParseWitness(rule_id="fi.section_ref", source_span=(start, end))

    assert (
        _source_anchor_from_parse_witness(
            source_artifact_id="2020/1",
            source_bytes=raw,
            parse_witness=witness,
            parser_evidence=evidence,
        )
        is None
    )
    assert (
        _source_anchor_from_parse_witness(
            source_artifact_id="2020/1",
            source_bytes=raw,
            parse_witness=ParseWitness(
                rule_id="fi.section_ref",
                source_span=(start, len(evidence.parser_tokens) + 1),
            ),
            parser_evidence=evidence,
        )
        is None
    )


_OPERATIVE_LIST = "8 §:n 3 momentti, 42 §:n 2 momentti ja 57 §"
_REPEATED_MEMBER = "42 §:n 2 momentti"
_PROVENANCE = f", sellaisena kuin niistä on {_REPEATED_MEMBER} laissa 321/2020, sekä"


def _list_fixture(list_tail: str, *, outside_formula: str = "") -> bytes:
    return (
        '<act><preamble><formula name="enactingClause">'
        '<blockContainer><block name="substitutions">'
        f'<i>muutetaan</i>\n {list_tail}</block></blockContainer>'
        '<blockContainer><block name="insertions">'
        '<i>lisätään</i> 7 §:ään uusi 4 momentti seuraavasti:'
        '</block></blockContainer></formula></preamble>'
        f'{outside_formula}</act>'
    ).encode()


def _project_subsection_witness(
    *, raw: bytes, parser_input: bytes, statute_id: str, op_index: int, section: str, subsection: str,
) -> SourceAnchor | None:
    parsed = parse_clause(_normalize_johtolause_verbs(get_johtolause(parser_input)), statute_id=statute_id)
    op = extract_legal_ops_from_parse_result(parsed)[op_index]
    assert op.target.path[-2:] == (("section", section), ("subsection", subsection))
    assert op.parse_witness is not None and op.parse_witness.source_span is not None
    assert parsed.parser_evidence is not None
    return _source_anchor_from_parse_witness(
        source_artifact_id=statute_id, source_bytes=raw,
        parse_witness=op.parse_witness, parser_evidence=parsed.parser_evidence,
    )


def test_repeated_operative_list_member_projects_its_canonical_occurrence() -> None:
    tail = _OPERATIVE_LIST + _PROVENANCE
    # The citation phrase appears on both sides of the operative occurrence.
    raw = _list_fixture(tail, outside_formula=f"<note>{_REPEATED_MEMBER}</note>").replace(
        b"<preamble>", f"<note>{_REPEATED_MEMBER}</note><preamble>".encode(),
    )
    assert raw.count(_REPEATED_MEMBER.encode()) == 4
    anchor = _project_subsection_witness(
        raw=raw, parser_input=raw, statute_id="2020/1", op_index=1, section="42", subsection="2",
    )
    prefix = "8 §:n 3 momentti, ".encode()
    assert anchor is not None
    assert anchor.byte_offset == raw.index(prefix) + len(prefix)
    assert raw[anchor.byte_offset:anchor.byte_offset + anchor.byte_len] == _REPEATED_MEMBER.encode()


@pytest.mark.parametrize("alteration", ["ambiguous", "wrong-neighbor", "citation-only", "context-in-note"])
def test_repeated_operative_list_member_refuses_unverified_context(alteration: str) -> None:
    tail = _OPERATIVE_LIST + _PROVENANCE
    original = _list_fixture(tail)
    if alteration == "ambiguous":
        block = f'<blockContainer><block name="substitutions"><i>muutetaan</i>\n {tail}</block></blockContainer>'.encode()
        raw = original.replace(block, block + block)
        assert raw != original
    elif alteration == "wrong-neighbor":
        raw = _list_fixture(tail.replace("57 §", "58 §"))
    elif alteration == "citation-only":
        # Only the citation contains the exact quote bytes in this artifact.
        raw = _list_fixture(_OPERATIVE_LIST.replace("42 §:n", "42 <b>§:n</b>") + _PROVENANCE)
        assert raw.count(_REPEATED_MEMBER.encode()) == 1
        # Acquire and parse the altered artifact itself; inline markup is flattened.
        original = raw
    else:
        note = f"<note><i>muutetaan</i> {tail}</note>"
        raw = _list_fixture(tail.replace("57 §", "58 §"), outside_formula=note)
        assert raw.count(tail.encode()) == 1
    assert _project_subsection_witness(
        raw=raw, parser_input=original, statute_id="2020/1", op_index=1, section="42", subsection="2",
    ) is None


def test_repeated_operative_list_member_refuses_a_second_matching_parser_run() -> None:
    tail = _OPERATIVE_LIST + _PROVENANCE
    raw = _list_fixture(tail).replace(
        b"<blockContainer>", f"<p>muutetaan {tail} </p><blockContainer>".encode(), 1,
    )
    # The first witness belongs to the formula-level run, not the block below it.
    assert _project_subsection_witness(
        raw=raw, parser_input=raw, statute_id="2020/1", op_index=1, section="42", subsection="2",
    ) is None


@pytest.mark.skipif(not _FINLEX_ARCHIVE.exists(), reason="frozen Finlex archive unavailable")
def test_2021_730_operative_list_member_projects_before_its_citation_repeat() -> None:
    from lawvm.corpus_store import get_corpus_store

    raw = get_corpus_store(readonly=True).read_source("2021/730")
    assert raw is not None
    assert hashlib.sha256(raw).hexdigest() == "3935dfdf3b1678086d658be94a1a9cec2f92a58573bd5a7e5b33b63a9e9dcf9d"
    anchor = _project_subsection_witness(
        raw=raw, parser_input=raw, statute_id="2021/730", op_index=3, section="26a", subsection="1",
    )
    assert anchor is not None
    assert anchor.byte_offset == 4175
    quoted = "26 a §:n 1 momentti".encode()
    assert raw[anchor.byte_offset:anchor.byte_offset + anchor.byte_len] == raw[4275:4275 + len(quoted)] == quoted
    assert anchor.quote_hash == "sha256:" + hashlib.sha256(quoted).hexdigest()


def test_repeated_clause_can_be_anchored_after_unique_content_context() -> None:
    clause = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2014."
    context = "Kohdesäännöksen siirtymä säilyy."
    raw = (
        f"<p>{clause}</p><p>{context}</p><p>{clause}</p>"
    ).encode()

    anchor = compute_source_anchor_after_unique_context(
        source_artifact_id="2013/947",
        raw_bytes=raw,
        clause_text=clause,
        preceding_context_text=context,
    )

    assert anchor is not None
    assert raw[anchor.byte_offset : anchor.byte_offset + anchor.byte_len] == (
        clause.encode()
    )
    assert anchor.byte_offset == raw.rfind(clause.encode())


@pytest.mark.parametrize(
    "raw",
    (
        b"<p>context</p><p>same</p><p>same</p>",
        b"<p>context</p><p>same</p><p>context</p><p>same</p>",
        b"<p>same</p>",
    ),
)
def test_contextual_source_anchor_rejects_nonunique_or_missing_ownership(
    raw: bytes,
) -> None:
    assert (
        compute_source_anchor_after_unique_context(
            source_artifact_id="test/1",
            raw_bytes=raw,
            clause_text="same",
            preceding_context_text="context",
        )
        is None
    )


def test_compute_source_anchor_empty_inputs_fail_loud() -> None:
    assert compute_source_anchor(source_artifact_id="x", raw_bytes=b"", clause_text="a") is None
    assert compute_source_anchor(source_artifact_id="x", raw_bytes=b"abc", clause_text="") is None
    assert compute_source_anchor(source_artifact_id="", raw_bytes=b"abc", clause_text="a") is None


def test_source_anchor_jsonable_is_byte_unit() -> None:
    anchor = SourceAnchor(
        source_artifact_id="2020/1",
        byte_offset=3,
        byte_len=10,
        quote_hash="sha256:" + "0" * 64,
    )
    j = anchor.as_jsonable()
    assert j["span_unit"] == "byte"
    assert j["byte_offset"] == 3
    assert j["byte_len"] == 10
    assert j["source_artifact_id"] == "2020/1"


def test_source_anchor_rejects_untyped_coordinates_and_identity() -> None:
    with pytest.raises(TypeError, match="source_artifact_id must be a string"):
        SourceAnchor(
            source_artifact_id=cast(Any, object()),
            byte_offset=0,
            byte_len=1,
            quote_hash="sha256:" + "0" * 64,
        )
    with pytest.raises(ValueError, match="source_artifact_id must be non-empty"):
        SourceAnchor(
            source_artifact_id="  ",
            byte_offset=0,
            byte_len=1,
            quote_hash="sha256:" + "0" * 64,
        )
    with pytest.raises(TypeError, match="byte_offset must be an int"):
        SourceAnchor(
            source_artifact_id="2020/1",
            byte_offset=cast(Any, 1.5),
            byte_len=1,
            quote_hash="sha256:" + "0" * 64,
        )
    with pytest.raises(TypeError, match="byte_len must be an int"):
        SourceAnchor(
            source_artifact_id="2020/1",
            byte_offset=0,
            byte_len=cast(Any, True),
            quote_hash="sha256:" + "0" * 64,
        )
    with pytest.raises(TypeError, match="quote_hash must be a string"):
        SourceAnchor(
            source_artifact_id="2020/1",
            byte_offset=0,
            byte_len=1,
            quote_hash=cast(Any, object()),
        )


@pytest.mark.parametrize("quote_hash", ["sha256:short", "sha256:" + "g" * 64])
def test_source_anchor_rejects_malformed_quote_hash(quote_hash: str) -> None:
    with pytest.raises(ValueError, match="lowercase 64-hex digest"):
        SourceAnchor(
            source_artifact_id="2020/1",
            byte_offset=0,
            byte_len=1,
            quote_hash=quote_hash,
        )


# ---------------------------------------------------------------------------
# 2. the anchor reaches the production receipt consumer (not severed)
# ---------------------------------------------------------------------------


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _sec(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=(_content(text),))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _resolved_op_with_anchor(op_id: str, anchor: SourceAnchor | None) -> ResolvedOp:
    op = AmendmentOp(
        op_id=op_id,
        op_type=cast("Any", "REPLACE"),
        **fi_section_target("1"),
        source_statute="2020/1",
    )
    source = OperationSource(statute_id="2020/1", source_anchor=anchor)
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        op_source=source,
    )


def test_landed_receipt_carries_source_anchor_to_production_consumer() -> None:
    """A landed write's receipt carries the op's SourceAnchor — not severed.

    This drives the SAME production receipt collector the replay fold uses
    (``_collect_op_write_receipt``), so the anchor demonstrably survives all the
    way to ``ApplyOpsSinks.write_receipts_out`` — the accumulator the
    certificate stage reads via ``ReplayResult.write_receipts``.
    """
    anchor = SourceAnchor(
        source_artifact_id="2020/1",
        byte_offset=11,
        byte_len=20,
        quote_hash="sha256:" + "a" * 64,
    )
    before = _body(_sec("1", "one"), _sec("2", "two"))
    after = _body(_sec("1", "ONE"), _sec("2", "two"))
    prev_state, new_state = ReplayState(ir=before), ReplayState(ir=after)
    rop = _resolved_op_with_anchor("anchored_op", anchor)
    findings: List[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings)

    _collect_op_write_receipt(
        prev_state,
        new_state,
        rop=rop,
        strict_profile=None,
        source_statute="2020/1",
        sinks=sinks,
    )

    assert len(sinks.write_receipts_out) == 1
    receipt = sinks.write_receipts_out[0]
    assert receipt.source_anchor is anchor


def test_landed_receipt_without_anchor_stays_none() -> None:
    """When the op carries no anchor, the receipt's anchor stays None (fail-loud)."""
    before = _body(_sec("1", "one"))
    after = _body(_sec("1", "ONE"))
    prev_state, new_state = ReplayState(ir=before), ReplayState(ir=after)
    rop = _resolved_op_with_anchor("unanchored_op", None)
    findings: List[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings)

    _collect_op_write_receipt(
        prev_state,
        new_state,
        rop=rop,
        strict_profile=None,
        source_statute="2020/1",
        sinks=sinks,
    )
    assert len(sinks.write_receipts_out) == 1
    assert sinks.write_receipts_out[0].source_anchor is None


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus test",
)
def test_real_fi_process_binds_source_anchor_and_operation_identity() -> None:
    """A real FI parse witness reaches operation identity without fallbacks.

    ``2022/526`` is a production amendment whose parser-owned target spans map
    to unique byte runs in the acquired source.  The test drives the ordinary
    ``process_muutoslaki`` path from the real parent source and checks the
    resulting ``LegalOperation.source`` carrier directly.  It intentionally
    does not use an operation id, position, label, or rendered text as an
    identity substitute.
    """
    corpus = get_corpus()
    parent_id = "2021/978"
    amendment_id = "2022/526"
    parent_xml = corpus.read_source(parent_id)
    amendment_xml = corpus.read_source(amendment_id)
    assert parent_xml is not None
    assert amendment_xml is not None

    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    operations: list[LegalOperation] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
        ),
        ProcessAmendmentSinks(lo_ops_out=operations),
    )

    assert operations
    projections = [project_operation_identity(operation) for operation in operations]
    assert all(projection.effect_id for projection in projections)
    assert all(projection.occurrence_id for projection in projections)
    assert all(not projection.residuals for projection in projections)
    for operation, projection in zip(operations, projections, strict=True):
        assert operation.parse_witness is not None
        assert operation.source is not None
        assert operation.source.statute_id == amendment_id
        assert operation.source.effective
        anchor = operation.source.source_anchor
        assert anchor is not None
        assert anchor.source_artifact_id == amendment_id
        quoted = amendment_xml[anchor.byte_offset : anchor.byte_offset + anchor.byte_len]
        assert quoted
        assert anchor.quote_hash == "sha256:" + hashlib.sha256(quoted).hexdigest()
        assert project_operation_identity(operation) == projection


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus test",
)
def test_real_fi_2026_process_binds_two_contextual_anchors_and_receipts() -> None:
    """The repeated 2026/87 formula phrase gets one byte-valid anchor for both members."""

    corpus = get_corpus()
    parent_id = "2023/127"
    amendment_id = "2026/87"
    parent_xml = corpus.read_source(parent_id)
    amendment_xml = corpus.read_source(amendment_id)
    assert parent_xml is not None
    assert amendment_xml is not None

    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    operations: list[LegalOperation] = []
    receipts: list[WriteReceipt] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
        ),
        ProcessAmendmentSinks(
            lo_ops_out=operations,
            write_receipts_out=receipts,
        ),
    )

    source_operations = tuple(
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == amendment_id
    )
    assert len(source_operations) == 2
    projections = tuple(project_operation_identity(operation) for operation in source_operations)
    assert all(projection.occurrence_id for projection in projections)
    assert all(not projection.residuals for projection in projections)
    anchors = tuple(operation.source.source_anchor for operation in source_operations if operation.source)
    assert len(anchors) == 2
    assert anchors[0] is not None
    assert anchors[0] == anchors[1]
    assert anchors[0].source_artifact_id == amendment_id
    quoted = amendment_xml[
        anchors[0].byte_offset : anchors[0].byte_offset + anchors[0].byte_len
    ]
    assert quoted == "3 ja 4 §".encode()
    assert anchors[0].quote_hash == "sha256:" + hashlib.sha256(quoted).hexdigest()

    source_receipts = tuple(
        receipt
        for receipt in receipts
        if receipt.source_anchor is not None
        and receipt.source_anchor.source_artifact_id == amendment_id
    )
    assert len(source_receipts) == 2
    assert all(receipt.source_anchor == anchors[0] for receipt in source_receipts)


def _patched_replay_with_anchor(monkeypatch: Any, anchor: SourceAnchor) -> None:
    """Make the certificate writer's replay attach ``anchor`` to its receipt.

    Drives the REAL ``build_certificate_bundle`` writer; only the landed
    receipt's anchor is substituted, exactly as a parse that captured a genuine
    byte span would have produced.
    """
    import dataclasses

    import lawvm.tools.certificate_bundle as cb

    real_run = cb.run_engine_replay

    def patched(engine_id: str, *, as_of: str = "9999-12-31") -> Any:
        bundle = real_run(engine_id, as_of=as_of)
        if as_of != "9999-12-31":
            return bundle
        receipts = list(bundle.result.write_receipts)
        assert receipts, "fixture statute must land at least one receipt"
        receipts[0] = dataclasses.replace(receipts[0], source_anchor=anchor)
        bundle.result.write_receipts = tuple(receipts)
        return bundle

    monkeypatch.setattr(cb, "run_engine_replay", patched)


def _anchor_over_bundled_source(statute_id: str, byte_offset: int, byte_len: int) -> SourceAnchor:
    from lawvm.finland.corpus import _get_corpus_store

    raw = _get_corpus_store().read_amendment(statute_id)
    assert raw is not None
    quoted = raw[byte_offset : byte_offset + byte_len]
    return SourceAnchor(
        source_artifact_id=statute_id,
        byte_offset=byte_offset,
        byte_len=byte_len,
        quote_hash="sha256:" + hashlib.sha256(quoted).hexdigest(),
    )


def _read_jsonl(path: Any) -> list[dict[str, Any]]:
    import json

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_certificate_flips_to_certified_anchor_when_verified(
    monkeypatch: Any, tmp_path: Any
) -> None:
    """A receipt anchor that re-verifies against bundled bytes is CERTIFIED.

    The amending source of 482/2024 is 2025/368; we attach a byte anchor over
    its real bundled source bytes and assert: (1) the transition driven by that
    source carries the certified ``source_anchor`` in the trace; (2) that
    (transition, ref) pair no longer emits a CERT.SOURCE_ANCHOR_UNAVAILABLE
    residual; (3) the rebuilt bundle re-verifies (roots recompute from disk).
    """
    from lawvm.tools.certificate_bundle import build_certificate_bundle, verify_bundle

    anchor = _anchor_over_bundled_source("2025/368", byte_offset=200, byte_len=50)
    _patched_replay_with_anchor(monkeypatch, anchor)

    out = tmp_path / "bundle"
    build_certificate_bundle("482/2024", out, graph_store_root=tmp_path / "graph")

    rows = _read_jsonl(out / "trace" / "certified_tree_transitions.jsonl")
    anchored = [r for r in rows if r.get("source_anchors")]
    assert len(anchored) >= 1
    cert_anchor = anchored[0]["source_anchors"][0]
    assert cert_anchor["span_unit"] == "byte"
    assert cert_anchor["source_artifact_id"] == "2025/368"
    assert cert_anchor["byte_offset"] == 200 and cert_anchor["byte_len"] == 50

    residuals = _read_jsonl(out / "residue" / "residuals.jsonl")
    # The exact (transition_id, ref) pairs that earned a certified anchor must
    # NOT appear as fail-loud CERT.SOURCE_ANCHOR_UNAVAILABLE residuals. Refs that
    # earned no anchor still keep their residual.
    anchored_pairs: set[tuple[str, str]] = set()
    for row in anchored:
        for a in row["source_anchors"]:
            # The transition's source_ref is the bundle artifact id; match the
            # residual rows by (transition_id, ref) below using the row refs.
            for ref in row["source_refs"]:
                anchored_pairs.add((row["transition_id"], ref))

    unavailable_pairs: set[tuple[str, str]] = set()
    for resid in residuals:
        if resid.get("diagnostic_code") != "CERT.SOURCE_ANCHOR_UNAVAILABLE":
            continue
        tid = resid.get("transition_id", "")
        for ref in resid.get("source_refs", []):
            unavailable_pairs.add((tid, ref))

    # At least one anchored pair exists, and none of the anchored pairs are
    # still emitted as fail-loud.
    assert anchored_pairs
    assert not (anchored_pairs & unavailable_pairs)

    # Self-consistent: roots recompute from the written bundle.
    verify_bundle(out)


def test_certificate_keeps_fail_loud_when_anchor_does_not_verify(
    monkeypatch: Any, tmp_path: Any
) -> None:
    """An anchor whose bytes do not re-verify is DROPPED (stays fail-loud)."""
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    # Correct offsets but a deliberately wrong quote_hash -> re-verify fails.
    bad = SourceAnchor(
        source_artifact_id="2025/368",
        byte_offset=200,
        byte_len=50,
        quote_hash="sha256:" + "0" * 64,
    )
    _patched_replay_with_anchor(monkeypatch, bad)

    out = tmp_path / "bundle"
    build_certificate_bundle("482/2024", out, graph_store_root=tmp_path / "graph")

    rows = _read_jsonl(out / "trace" / "certified_tree_transitions.jsonl")
    assert all(not r.get("source_anchors") for r in rows)
    residuals = _read_jsonl(out / "residue" / "residuals.jsonl")
    assert any(
        r.get("diagnostic_code") == "CERT.SOURCE_ANCHOR_UNAVAILABLE" for r in residuals
    )


# ---------------------------------------------------------------------------
# 4. the typed producer IS the canonical source when source_anchor is present
#    (AGENTS.md §1.12 _MUST_TRANSITION_FROM_RECEIPT; PIPE-MUST-10 in core/must_trace)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus test",
)
def test_typed_producer_emits_canonical_transitions_when_granularity_matches(
    monkeypatch: Any, tmp_path: Any
) -> None:
    """For receipts WITH a verified source_anchor AND whose declared footprint
    matches the bundle granularity, the typed producer
    (``lawvm.core.certified_transition.certified_tree_transitions_from_receipt``)
    is the canonical transition source per AGENTS.md §1.12 / PIPE-MUST-10 —
    the typed transition row carries ``source_anchors`` from the typed producer
    directly (no state-diff reach-back). The fail-loud
    ``CERT.SOURCE_ANCHOR_UNAVAILABLE`` residual is suppressed for those
    (transition_id, source_ref) pairs.

    Builds the bundle at ``granularity='section'`` so op_0's section-level
    receipt (declared footprint ``section:7``) matches the bundle's
    granularity: at the default ``subsection`` granularity the fingerprint's
    declared footprint is at section level and the typed producer falls back
    to the state-diff + overlay step (a separate code path tested above in
    ``test_certificate_flips_to_certified_anchor_when_verified``).
    """
    from lawvm.tools.certificate_bundle import build_certificate_bundle, verify_bundle

    anchor = _anchor_over_bundled_source("2025/368", byte_offset=200, byte_len=50)
    _patched_replay_with_anchor(monkeypatch, anchor)

    out = tmp_path / "bundle"
    build_certificate_bundle(
        "482/2024",
        out,
        granularity="section",
        graph_store_root=tmp_path / "graph",
    )

    rows = _read_jsonl(out / "trace" / "certified_tree_transitions.jsonl")
    typed_rows = [r for r in rows if r.get("flags", {}).get("typed_producer")]
    assert typed_rows, (
        "expected at least one typed-producer transition for op_0 at section granularity"
    )
    cert_anchor = typed_rows[0]["source_anchors"][0]
    assert cert_anchor["span_unit"] == "byte"
    assert cert_anchor["source_artifact_id"] == "2025/368"
    assert cert_anchor["byte_offset"] == 200
    assert cert_anchor["byte_len"] == 50

    # The anchored (transition_id, source_ref) pairs MUST NOT appear in the
    # fail-loud SOURCE_ANCHOR_UNAVAILABLE residual ledger — the typed producer
    # already certified the anchor (no reach-back).
    anchored_pairs: set[tuple[str, str]] = set()
    for row in typed_rows:
        for ref in row["source_refs"]:
            anchored_pairs.add((row["transition_id"], ref))
    assert anchored_pairs

    residuals = _read_jsonl(out / "residue" / "residuals.jsonl")
    unavailable_pairs: set[tuple[str, str]] = set()
    for resid in residuals:
        if resid.get("diagnostic_code") != "CERT.SOURCE_ANCHOR_UNAVAILABLE":
            continue
        tid = resid.get("transition_id", "")
        for ref in resid.get("source_refs", []):
            unavailable_pairs.add((tid, ref))
    assert not (anchored_pairs & unavailable_pairs), (
        "anchored typed-producer pairs leaked into the SOURCE_ANCHOR_UNAVAILABLE residual ledger"
    )

    # Self-consistent: roots recompute from the written bundle.
    verify_bundle(out)


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus test",
)
def test_typed_producer_prefers_receipt_footprint_when_no_source_anchor(
    tmp_path: Any,
) -> None:
    """Production receipts lack ``source_anchor``, but aligned footprint hashes
    still project through the typed producer (empty ``source_anchors``). The
    fail-loud ``CERT.SOURCE_ANCHOR_UNAVAILABLE`` residual remains for every
    (transition, ref) pair — honest absence, not a silent anchor upgrade.
    First-materialization and other true residuals stay on the state-diff path.
    """
    from lawvm.tools.certificate_bundle import build_certificate_bundle, verify_bundle

    out = tmp_path / "bundle"
    build_certificate_bundle(
        "482/2024",
        out,
        granularity="section",
        graph_store_root=tmp_path / "graph",
    )

    rows = _read_jsonl(out / "trace" / "certified_tree_transitions.jsonl")
    typed_rows = [r for r in rows if r.get("flags", {}).get("typed_producer")]
    assert typed_rows, (
        "aligned receipt footprints must emit typed-producer transitions even"
        " without source_anchor threading"
    )
    assert all(not r.get("source_anchors") for r in rows), (
        "no receipt carries a byte anchor — certified core source_anchors stay empty"
    )
    created_state_diff = [
        r
        for r in rows
        if not r.get("flags", {}).get("typed_producer")
        and r.get("flags", {}).get("created")
    ]
    assert created_state_diff, "first materialization must remain state-diff derived"

    residuals = _read_jsonl(out / "residue" / "residuals.jsonl")
    assert any(
        r.get("diagnostic_code") == "CERT.SOURCE_ANCHOR_UNAVAILABLE" for r in residuals
    ), "no-anchor receipts MUST still emit the fail-loud SOURCE_ANCHOR_UNAVAILABLE residual"

    typed_pairs: set[tuple[str, str]] = set()
    for row in typed_rows:
        for ref in row["source_refs"]:
            typed_pairs.add((row["transition_id"], ref))
    unavailable_pairs: set[tuple[str, str]] = set()
    for resid in residuals:
        if resid.get("diagnostic_code") != "CERT.SOURCE_ANCHOR_UNAVAILABLE":
            continue
        tid = resid.get("transition_id", "")
        for ref in resid.get("source_refs", []):
            unavailable_pairs.add((tid, ref))
    assert typed_pairs <= unavailable_pairs, (
        "footprint-only typed transitions must still carry SOURCE_ANCHOR_UNAVAILABLE"
        " for every source_ref"
    )

    verify_bundle(out)
