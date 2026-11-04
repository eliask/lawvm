"""All returned reads matter; full-source eligibility keeps missing premises."""

from dataclasses import replace
import hashlib

import pytest
from farchive import Farchive
from lxml import etree

from lawvm.corpus_store import get_corpus_store
from lawvm.finland.archive_store import ArchiveCorpusStore
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.enactment_genesis import original_source_scope as scope
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.original_enactment_source_completeness import absence
from tests.test_fi_original_body_programme import native as body_native

WORK = "2023/127"
FI = f"finlex://sd/{WORK}/fin/main.xml"
SV = f"finlex://sd/{WORK}/swe/main.xml"


@pytest.fixture(scope="module")
def native():
    return body_native.__wrapped__()


@pytest.fixture(scope="module")
def capture():
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        return store.capture_original_source_population(WORK)
    finally:
        store.close()


def _replace_read(capture, locator, payload):
    return replace(capture, queries=tuple(
        replace(query, reads=tuple(
            replace(read, owned_bytes=payload) if read.locator == locator else read
            for read in query.reads
        )) for query in capture.queries
    ))


def _read(capture, locator):
    return next(read.owned_bytes for query in capture.queries for read in query.reads if read.locator == locator)


def _annex(payload, name="attachments"):
    root = etree.fromstring(payload)
    namespace = root.nsmap[None]
    act = root[0]
    annex = etree.SubElement(act, f"{{{namespace}}}{name}")
    etree.SubElement(annex, f"{{{namespace}}}p").text = "An additional source compartment."
    return etree.tostring(root)


def test_native_all_read_absence_positive_is_not_source_regime_or_semantic_closure(native, capture):
    value = absence.assess_captured_original_absence(capture, selected_main_bytes=native.payload)
    assert value.assessment.unresolved_obligations == ()
    assert value.assessment.attachment_status is absence.AbsenceCompartmentStatus.CHECKED
    assert value.assessment.supplement_status is absence.AbsenceCompartmentStatus.CHECKED
    assert {row.read.locator for row in value.reads} == {FI, SV}
    assert all(row.syntax_root and not row.hits for row in value.reads)
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    assert scope.check_original_source_scope(request, native.composition, candidate) == ()
    assert scope.OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED in candidate.blockers
    assert scope.OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED in candidate.blockers
    selected = [row for row in candidate.source_dispositions if row.source_locator is not None and row.source_locator == FI]
    ancillary = [row for row in candidate.source_dispositions if row.source_locator is not None and row.source_locator == SV]
    assert len({row.unit_id for row in selected if row.unit_id is not None}) == 198
    assert ancillary and all(row.revision_id is None for row in ancillary)
    assert not any(row.terminal is scope.OriginalSourceDispositionKind.LEGAL_CONTRIBUTION for row in ancillary)
    assignment_roots = {row.assignment_root for row in native.composition.cut2.account.assignments}
    legal = [row for row in candidate.source_dispositions if row.terminal is scope.OriginalSourceDispositionKind.LEGAL_CONTRIBUTION]
    assert legal and all(row.construction_ref in assignment_roots for row in legal)
    retained = {row.construction_ref for row in candidate.source_dispositions
                if row.terminal is scope.OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED}
    assert "signing_issuance_date_2023_01_26_v1" in retained
    assert "enacting_authority_government_decision_act_1333_2022_v1" in retained
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.status is original.WholeWorkOriginalConsumptionStatus.WITHHELD
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert not received.sections and received.checked_programme is None
    assert native.composition.account.checked_finland_base_origin is None
    # Existing honest reading capability is unchanged, not upgraded to origin.
    assert native.composition.whole_work_original.status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(native.composition.whole_work_original.sections) == 9


@pytest.mark.parametrize("locator,compartment", ((SV, "attachments"), (FI, "attachments"), (SV, "supplement"), (SV, "appendix"), (SV, "schedule")))
def test_each_native_returned_expression_participates(native, capture, locator, compartment):
    changed = _replace_read(capture, locator, _annex(_read(capture, locator), compartment))
    selected = _read(changed, FI) if locator == FI else native.payload
    value = absence.assess_captured_original_absence(changed, selected_main_bytes=selected)
    assert value.assessment.hits
    hit_read = next(row for row in value.reads if row.read.locator == locator)
    assert hit_read.hits
    if compartment == "supplement":
        assert value.assessment.supplement_status is absence.AbsenceCompartmentStatus.NOT_PROVED
    else:
        assert value.assessment.attachment_status is absence.AbsenceCompartmentStatus.NOT_PROVED


@pytest.mark.parametrize("mutation", ("empty", "missing_query", "duplicate_query", "missing_main", "duplicate_read", "unreadable_sv", "malformed_sv", "wrong_selected", "foreign_work", "wrong_language", "media", "out_of_pattern"))
def test_unfiltered_capture_failures_are_not_absence(native, capture, mutation):
    first, second = capture.queries
    changed = {
        "empty": replace(capture, queries=()),
        "missing_query": replace(capture, queries=(first,)),
        "duplicate_query": replace(capture, queries=(first, first, second)),
        "missing_main": replace(capture, queries=(replace(first, reads=()), second)),
        "duplicate_read": replace(capture, queries=(replace(first, reads=first.reads * 2), second)),
        "unreadable_sv": _replace_read(capture, SV, None),
        "malformed_sv": _replace_read(capture, SV, b"<bad"),
        "wrong_selected": _replace_read(capture, FI, _read(capture, FI) + b"\n"),
        "foreign_work": _replace_read(capture, SV, _read(capture, SV).replace(b"2023/127", b"2023/128")),
        "wrong_language": _replace_read(capture, SV, _read(capture, FI)),
        "media": replace(capture, queries=(replace(first, reads=(*first.reads, absence.CapturedOriginalRead(FI.replace("main.xml", "media/a.pdf"), b"pdf"))), second)),
        "out_of_pattern": replace(capture, queries=(replace(first, reads=(*first.reads, absence.CapturedOriginalRead("foreign", b"xml"))), second)),
    }[mutation]
    result = absence.assess_captured_original_absence(changed, selected_main_bytes=native.payload)
    assert result.assessment.unresolved_obligations
    assert result.assessment.attachment_status is absence.AbsenceCompartmentStatus.NOT_PROVED
    assert result.assessment.supplement_status is absence.AbsenceCompartmentStatus.NOT_PROVED


def test_actual_original_receiver_rechecks_captured_swedish_read_and_blockers(native, capture, monkeypatch):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    changed_capture = _replace_read(capture, SV, _annex(_read(capture, SV)))
    changed = replace(request, capture=changed_capture)
    # Coherent old absence evidence cannot replace independently held input.
    forged = replace(candidate, blockers=())
    received = original.consume_full_scope_whole_work_original(changed, native.composition, forged)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(scope, "check_original_source_scope", lambda *args: ())
    exposed = original.consume_full_scope_whole_work_original(changed, native.composition, forged)
    assert exposed.status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(exposed.sections) == 9
    # Guard-disabled exposure is not an honest complete-origin positive.
    assert exposed.checked_programme is None


def _append_read(capture, locator, payload):
    first, *rest = capture.queries
    return replace(capture, queries=(replace(first, reads=(*first.reads, absence.CapturedOriginalRead(locator, payload))), *rest))


@pytest.mark.parametrize("locator,before,after", (
    (FI.replace("main.xml", "media/a.pdf"), b"pdf-A", b"pdf-B"),
    (FI.replace("main.xml", "unknown.bin"), b"unknown-A", b"unknown-B"),
    (FI.replace("main.xml", "unknown.bin"), None, b""),
    (FI.replace("main.xml", "unknown.bin"), b"", None),
    (SV, None, b""),
))
def test_every_original_returned_read_remains_bound_at_actual_receiver(native, capture, locator, before, after):
    first = _replace_read(capture, locator, before) if locator == SV else _append_read(capture, locator, before)
    second = _replace_read(first, locator, after)
    request_a = scope.OriginalSourceScopeRequest(native.request, first)
    request_b = replace(request_a, capture=second)
    account_a = scope.produce_original_source_scope(request_a, native.composition)
    account_b = scope.produce_original_source_scope(request_b, native.composition)
    retained = [row for row in account_a.absence.reads if row.read.locator == locator]
    assert len(retained) == 1 and retained[0].read.owned_bytes == before
    assert retained[0].content_digest == (None if before is None else hashlib.sha256(before).hexdigest())
    assert account_a != account_b
    honest = original.consume_full_scope_whole_work_original(request_b, native.composition, account_b)
    stale = original.consume_full_scope_whole_work_original(request_b, native.composition, account_a)
    assert honest.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert stale.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    assert not honest.sections and not stale.sections
    assert honest.checked_programme is None and stale.checked_programme is None


def test_unsupported_read_binding_guard_is_live_at_actual_owned_original(native, capture, monkeypatch):
    locator = FI.replace("main.xml", "media/a.pdf")
    first = _append_read(capture, locator, b"pdf-A")
    changed = _replace_read(first, locator, b"pdf-B")
    request = scope.OriginalSourceScopeRequest(native.request, changed)
    stale = scope.produce_original_source_scope(replace(request, capture=first), native.composition)
    assert original.consume_full_scope_whole_work_original(request, native.composition, stale).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(scope, "_source_scope_from_original", lambda *args: stale)
    exposed = original.consume_full_scope_whole_work_original(request, native.composition, stale)
    assert exposed.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert exposed.checked_programme is None  # no full-origin escape is claimed


def _alter_ancillary(payload, mutation):
    root = etree.fromstring(payload)
    ns = root.nsmap[None]
    if mutation == "paragraph":
        child = etree.SubElement(root[0], f"{{{ns}}}p")
        child.text = "Unclassified added Swedish source evidence."
    elif mutation == "metadata":
        root.find(f".//{{{ns}}}FRBRWork/{{{ns}}}FRBRdate").set("unclassified", "extra")
    elif mutation == "namespace":
        root[0].set("{urn:scope-review}extra", "unclassified")
    elif mutation == "outside":
        root.addprevious(etree.ProcessingInstruction("scope-review", "unknown leading instruction"))
        root.addnext(etree.Comment("unknown trailing comment"))
    elif mutation == "tail":
        root[0].find(f"{{{ns}}}preamble").tail = "Unknown ancillary tail."
    else:
        raise AssertionError(mutation)
    return etree.tostring(root.getroottree())


@pytest.mark.parametrize("mutation", ("paragraph", "metadata", "namespace", "outside", "tail"))
def test_all_ancillary_occurrences_channels_and_attributes_are_accounted(native, capture, mutation):
    payload = _alter_ancillary(_read(capture, SV), mutation)
    changed = _replace_read(capture, SV, payload)
    request = scope.OriginalSourceScopeRequest(native.request, changed)
    candidate = scope.produce_original_source_scope(request, native.composition)
    expected = absence.admit_finland_frozen_source_syntax(payload).syntax
    assert expected is not None
    ancillary = [row for row in candidate.source_dispositions if row.source_locator is not None and row.source_locator == SV]
    structural = [row for row in ancillary if row.channel == "structure"]
    assert len(structural) == expected.unit_count
    assert len({row.unit_id for row in structural}) == expected.unit_count
    assert all(row.revision_id is None and row.declared_language == "swe" for row in ancillary)
    assert all(row.source_digest == hashlib.sha256(payload).hexdigest() for row in ancillary)
    assert not any(row.terminal is scope.OriginalSourceDispositionKind.LEGAL_CONTRIBUTION for row in ancillary)
    if mutation == "metadata":
        assert any(row.channel == "attribute:unclassified" for row in ancillary)
    if mutation == "namespace":
        assert any(row.channel == "attribute:{urn:scope-review}extra" for row in ancillary)
    if mutation in {"paragraph", "outside", "tail"}:
        assert any(row.terminal is scope.OriginalSourceDispositionKind.UNSUPPORTED for row in ancillary)
    honest = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert honest.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    omitted = replace(candidate, source_dispositions=tuple(row for row in candidate.source_dispositions if row.source_locator is None or row.source_locator != SV))
    assert original.consume_full_scope_whole_work_original(request, native.composition, omitted).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    if mutation == "paragraph":
        def units(unit):
            yield unit
            for child in unit.children:
                yield from units(child)
        added = next(unit for unit in units(expected.document_element) if unit.text == "Unclassified added Swedish source evidence.")
        omitted_one = replace(candidate, source_dispositions=tuple(
            row for row in candidate.source_dispositions
            if not (row.source_locator == SV and row.unit_id == added.unit_id)
        ))
        assert original.consume_full_scope_whole_work_original(request, native.composition, omitted_one).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_equal_unit_ids_across_expressions_do_not_allow_source_swap(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    fi = next(row for row in candidate.source_dispositions if row.source_locator is not None and row.source_locator == FI and row.channel == "structure")
    sv = next(row for row in candidate.source_dispositions if row.source_locator is not None and row.source_locator == SV and row.unit_id == fi.unit_id and row.channel == "structure")
    assert fi.source_digest != sv.source_digest
    rows = tuple(replace(row, source_locator=sv.source_locator, declared_language=sv.declared_language, source_digest=sv.source_digest) if row is fi else replace(row, source_locator=fi.source_locator, declared_language=fi.declared_language, source_digest=fi.source_digest) if row is sv else row for row in candidate.source_dispositions)
    received = original.consume_full_scope_whole_work_original(request, native.composition, replace(candidate, source_dispositions=rows))
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_identical_finnish_bytes_at_swedish_locator_cannot_gain_finnish_legal_join(native, capture):
    changed = _replace_read(capture, SV, native.payload)
    request = scope.OriginalSourceScopeRequest(native.request, changed)
    candidate = scope.produce_original_source_scope(request, native.composition)
    ancillary = [row for row in candidate.source_dispositions if row.source_locator == SV]
    assert ancillary and all(row.source_digest == hashlib.sha256(native.payload).hexdigest() for row in ancillary)
    assert all(row.revision_id is None for row in ancillary)
    assert not any(row.terminal is scope.OriginalSourceDispositionKind.LEGAL_CONTRIBUTION for row in ancillary)
    assert any("source_expression_context_unqualified" in value for value in candidate.absence.assessment.unresolved_obligations)
    assert original.consume_full_scope_whole_work_original(request, native.composition, candidate).withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED


def test_missing_capture_does_not_erase_selected_original_population(native):
    request = scope.OriginalSourceScopeRequest(native.request, None)
    candidate = scope.produce_original_source_scope(request, native.composition)
    assert len({row.unit_id for row in candidate.source_dispositions}) == 198
    assert all(row.source_locator is None for row in candidate.source_dispositions)
    assert scope.OriginalSourceScopeBlocker.SOURCE_CAPTURE_UNAVAILABLE in candidate.blockers
    assert original.consume_full_scope_whole_work_original(request, native.composition, candidate).withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED


def test_separately_captured_equal_original_values_do_not_need_pointer_identity(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    detached = replace(capture, queries=tuple(replace(query, reads=tuple(
        replace(read, owned_bytes=None if read.owned_bytes is None else bytes(bytearray(read.owned_bytes)))
        for read in query.reads
    )) for query in capture.queries))
    assert detached == capture and _read(detached, SV) is not _read(capture, SV)
    received = original.consume_full_scope_whole_work_original(replace(request, capture=detached), native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED


def test_duplicate_reads_and_unsupported_xml_keep_population_before_filter(native, capture):
    first, second = capture.queries
    duplicate = replace(capture, queries=(replace(first, reads=first.reads * 2), second))
    account = scope.produce_original_source_scope(scope.OriginalSourceScopeRequest(native.request, duplicate), native.composition)
    assert len(account.absence.reads) == 3
    assert sum(row.channel == "read" for row in account.source_dispositions) == 3
    assert sum(row.source_locator == FI and row.channel == "structure" for row in account.source_dispositions) == 396
    unknown = FI.replace("main.xml", "unclassified.xml")
    extended = _append_read(capture, unknown, _read(capture, SV))
    account = scope.produce_original_source_scope(scope.OriginalSourceScopeRequest(native.request, extended), native.composition)
    other = [row for row in account.source_dispositions if row.source_locator == unknown]
    assert other and any(row.channel == "structure" for row in other)
    assert not any(row.terminal is scope.OriginalSourceDispositionKind.LEGAL_CONTRIBUTION for row in other)


def test_invalid_work_key_does_not_drop_returned_read_values(native, capture):
    first = replace(_append_read(capture, FI.replace("main.xml", "media/a.pdf"), b"pdf-A"), work_id="invalid%")
    second = _replace_read(first, FI.replace("main.xml", "media/a.pdf"), b"pdf-B")
    a = scope.produce_original_source_scope(scope.OriginalSourceScopeRequest(native.request, first), native.composition)
    b = scope.produce_original_source_scope(scope.OriginalSourceScopeRequest(native.request, second), native.composition)
    assert len(a.absence.reads) == 3 and a != b
    assert "work_id_not_a_closed_locator_key" in a.absence.assessment.unresolved_obligations


def test_source_scope_receiver_does_not_call_candidate_producer(native, capture, monkeypatch):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    monkeypatch.setattr(scope, "produce_original_source_scope", lambda *args: pytest.fail("candidate producer called at receiving"))
    assert scope.check_original_source_scope(request, native.composition, candidate) == ()


def test_all_read_owner_displaces_legacy_absence_and_admits_each_read_once(native, capture, monkeypatch):
    real = absence.admit_finland_frozen_source_syntax
    reads = []

    def counted(payload):
        reads.append(payload)
        return real(payload)

    def forbidden(*args, **kwargs):
        pytest.fail("historical selected-syntax/readability-only absence was called")

    monkeypatch.setattr(absence, "admit_finland_frozen_source_syntax", counted)
    monkeypatch.setattr(absence, "assess_absence_from_units", forbidden)
    monkeypatch.setattr(absence, "assess_original_enactment_absence", forbidden)
    result = absence.assess_captured_original_absence(capture, selected_main_bytes=native.payload)
    assert result.assessment.attachment_status is absence.AbsenceCompartmentStatus.CHECKED
    assert reads == [_read(capture, FI), _read(capture, SV)]


@pytest.mark.parametrize("mutation", ("work", "language", "snapshot_main"))
def test_original_source_context_changes_cannot_reuse_absence(native, capture, mutation):
    if mutation == "snapshot_main":
        changed = _replace_read(capture, FI, native.payload + b"\n")
    elif mutation == "language":
        changed = _replace_read(capture, SV, _read(capture, SV).replace(b'language="swe"', b'language="fin"'))
    else:
        changed = replace(capture, work_id="2023/128")
    result = absence.assess_captured_original_absence(changed, selected_main_bytes=native.payload)
    assert result.assessment.attachment_status is absence.AbsenceCompartmentStatus.NOT_PROVED
    assert result.assessment.unresolved_obligations


def test_malformed_scope_graph_refuses_at_actual_original(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    for changed in (replace(candidate, blockers=("source_regime_adequacy_unqualified",)),
                    replace(candidate, source_dispositions=candidate.source_dispositions[1:]),
                    replace(candidate, absence=replace(candidate.absence, assessment=replace(candidate.absence.assessment, search_ran=1)))):
        received = original.consume_full_scope_whole_work_original(request, native.composition, changed)
        assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_equal_string_enum_forgeries_cannot_choose_scope_or_absence(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    fake_blocker = str.__new__(scope.OriginalSourceScopeBlocker, candidate.blockers[0].value)
    assert fake_blocker == candidate.blockers[0] and fake_blocker is not candidate.blockers[0]
    fake_status = str.__new__(absence.AbsenceCompartmentStatus, "absence_checked")
    forged_absence = replace(candidate.absence, assessment=replace(candidate.absence.assessment, attachment_status=fake_status))
    for changed in (replace(candidate, blockers=(fake_blocker, *candidate.blockers[1:])),
                    replace(candidate, absence=forged_absence)):
        received = original.consume_full_scope_whole_work_original(request, native.composition, changed)
        assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_actual_receiving_cost_one_body_check_and_two_original_xml_admissions(native, capture, monkeypatch):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    check = scope.check_finland_body_fragment_composition
    admit = absence.admit_finland_frozen_source_syntax
    index = absence.index_syntax_units
    checks = []
    xml = []
    indexes = []

    def body_check(*args, **kwargs):
        checks.append(args[1])
        return check(*args, **kwargs)

    def syntax_admit(payload):
        xml.append(payload)
        return admit(payload)

    def syntax_index(syntax):
        indexes.append(syntax.owned_bytes_digest)
        return index(syntax)

    monkeypatch.setattr(scope, "check_finland_body_fragment_composition", body_check)
    monkeypatch.setattr(absence, "admit_finland_frozen_source_syntax", syntax_admit)
    monkeypatch.setattr(absence, "index_syntax_units", syntax_index)
    monkeypatch.setattr(scope, "index_syntax_units", lambda *args: pytest.fail("captured native index was rebuilt"))
    result = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert result.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert checks == [native.composition]
    assert xml == [_read(capture, FI), _read(capture, SV)]
    assert len(indexes) == 2


def _archive(tmp_path):
    archive = Farchive(tmp_path / "original.farchive")
    archive._conn.execute("PRAGMA journal_mode=WAL")
    archive.store(FI, b"old-fi")
    archive.store(SV, b"old-sv")
    return archive


def test_acquisition_captures_both_queries_in_one_snapshot(tmp_path, monkeypatch):
    archive = _archive(tmp_path)
    writer = Farchive(tmp_path / "original.farchive")
    store = ArchiveCorpusStore(archive)
    locate = archive.locators
    calls = []

    def locators(pattern):
        rows = locate(pattern)
        calls.append(pattern)
        if len(calls) == 1:
            writer.store(SV, b"new-sv")
        return rows

    monkeypatch.setattr(archive, "locators", locators)
    try:
        captured = store.capture_original_source_population(WORK)
        assert _read(captured, SV) == b"old-sv"
        assert archive.get(SV) == b"new-sv"
        assert not archive._conn.in_transaction
        assert len(calls) == 2
    finally:
        writer.close()
        store.close()


def test_capture_preserves_caller_transaction_and_cleans_interrupt(tmp_path, monkeypatch):
    archive = _archive(tmp_path)
    store = ArchiveCorpusStore(archive)
    try:
        archive._conn.execute("BEGIN")
        store.capture_original_source_population(WORK)
        assert archive._conn.in_transaction
        archive._conn.rollback()
        real = archive.locators

        def interrupted(pattern):
            raise KeyboardInterrupt

        monkeypatch.setattr(archive, "locators", interrupted)
        with pytest.raises(KeyboardInterrupt):
            store.capture_original_source_population(WORK)
        assert not archive._conn.in_transaction
        monkeypatch.setattr(archive, "locators", real)
        assert _read(store.capture_original_source_population(WORK), FI) == b"old-fi"
    finally:
        store.close()


def test_capture_interrupt_after_begin_is_cleaned_without_late_acquired_flag(tmp_path):
    archive = _archive(tmp_path)
    connection = archive._conn

    class InterruptedBegin:
        @property
        def in_transaction(self):
            return connection.in_transaction

        def execute(self, sql):
            result = connection.execute(sql)
            if sql == "BEGIN":
                raise KeyboardInterrupt
            return result

        def rollback(self):
            connection.rollback()

    archive._conn = InterruptedBegin()
    try:
        with pytest.raises(KeyboardInterrupt):
            ArchiveCorpusStore(archive).capture_original_source_population(WORK)
        assert not connection.in_transaction
    finally:
        archive._conn = connection
        archive.close()
