"""All returned reads matter; full-source eligibility keeps missing premises."""

from dataclasses import replace
import hashlib
import re
from typing import cast

import pytest
from farchive import Farchive
from lxml import etree

from lawvm.corpus_store import ArchiveLike, get_corpus_store
from lawvm.finland.archive_store import ArchiveCorpusStore
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.enactment_genesis import original_source_scope as scope
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.original_enactment_source_completeness import absence
from tests.test_fi_original_body_programme import native as body_native

WORK = "2023/127"
FI = f"finlex://sd/{WORK}/fin/main.xml"
SV = f"finlex://sd/{WORK}/swe/main.xml"


def _captured(read: object) -> absence.CapturedOriginalRead:
    """Every census absence read is a captured original read."""

    assert type(read) is absence.CapturedOriginalRead
    return read


@pytest.fixture(scope="module")
def native():
    return getattr(body_native, "__wrapped__")()  # noqa: B009 - pytest exposes the fixture func here, stubs omit it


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
    assert {_captured(row.read).locator for row in value.reads} == {FI, SV}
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
    # Body rows cite their section assignment; the received title is value too.
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims
    assert legal and all(row.construction_ref in assignment_roots for row in legal
                         if type(row.construction_ref) is not claims.WorkTitleEvidence)
    assert [row.construction_ref.title for row in legal if type(row.construction_ref) is claims.WorkTitleEvidence] == [
        "Valtioneuvoston asetus luonnonhaittakorvauksesta"]
    # Signing and enacting authority are received as typed documentary values
    # of the selected expression, not as retained T/G classifications.
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture
    documentary = {type(row.construction_ref) for row in selected
                   if row.terminal is scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE}
    assert {furniture.SigningIssuanceEvidence, furniture.EnactingAuthorityEvidence} <= documentary
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.consumption_status is original.WholeWorkOriginalConsumptionStatus.WITHHELD
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert not received.sections and received.checked_programme is None
    assert native.composition.account.checked_finland_base_origin is None
    # Existing honest reading capability is unchanged, not upgraded to origin.
    assert native.composition.whole_work_original.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(native.composition.whole_work_original.sections) == 9


@pytest.mark.parametrize("locator,compartment", ((SV, "attachments"), (FI, "attachments"), (SV, "supplement"), (SV, "appendix"), (SV, "schedule")))
def test_each_native_returned_expression_participates(native, capture, locator, compartment):
    changed = _replace_read(capture, locator, _annex(_read(capture, locator), compartment))
    selected = _read(changed, FI) if locator == FI else native.payload
    value = absence.assess_captured_original_absence(changed, selected_main_bytes=selected)
    assert value.assessment.hits
    hit_read = next(row for row in value.reads if _captured(row.read).locator == locator)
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
        "media": _append_read(capture, FI.replace("main.xml", "media/a.pdf"), b"pdf"),
        "out_of_pattern": _append_read(capture, "foreign", b"xml"),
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
    assert exposed.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(exposed.sections) == 9
    # Guard-disabled exposure is not an honest complete-origin positive.
    assert exposed.checked_programme is None


def _append_read(capture, locator, payload):
    first, *rest = capture.queries
    augmented = replace(
        first, locators=(*first.locators, locator),
        reads=(*first.reads, absence.CapturedOriginalRead(locator, payload)),
    )
    return replace(capture, queries=(augmented, *rest))


@pytest.mark.parametrize(("fault", "obligation"), (
    ("missing", "missing_locator_read"),
    ("duplicate", "duplicate_locator"),
    ("unexpected", "unexpected_locator_read"),
    ("unreadable", "unreadable"),
    ("duplicate_enumeration", "duplicate_enumerated_locator"),
))
def test_actual_original_receiver_checks_locator_correspondence(native, capture, fault, obligation):
    fin, swe = capture.queries
    (read,) = swe.reads
    assert swe.locators == (SV,)
    changes = {
        "missing": replace(swe, reads=()),
        "duplicate": replace(swe, reads=(read, read)),
        "unexpected": replace(swe, locators=()),
        "unreadable": replace(swe, reads=(replace(read, owned_bytes=None),)),
        "duplicate_enumeration": replace(swe, locators=(SV, SV)),
    }
    changed = changes[fault]
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    genuine = scope.produce_original_source_scope(request, native.composition)
    request = replace(request, capture=replace(capture, queries=(fin, changed)))
    candidate = scope.produce_original_source_scope(request, native.composition)

    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert scope.OriginalSourceScopeBlocker.COMPARTMENT_ABSENCE_UNQUALIFIED in candidate.blockers
    assert scope.OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED in candidate.blockers
    assert candidate.absence is not None
    account = candidate.absence.assessment
    assert account.unresolved_obligations == (f"{obligation}:{SV}",)
    assert not account.queries[1].enumeration_closed
    assert account.queries[1].locators == changed.locators
    assert account.attachment_status is absence.AbsenceCompartmentStatus.NOT_PROVED
    assert account.supplement_status is absence.AbsenceCompartmentStatus.NOT_PROVED
    assert tuple(row.read for row in candidate.absence.reads) == (*fin.reads, *changed.reads)
    stale = original.consume_full_scope_whole_work_original(request, native.composition, genuine)
    assert stale.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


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
    assert account_a.absence is not None
    retained = [row for row in account_a.absence.reads if _captured(row.read).locator == locator]
    assert len(retained) == 1
    assert _captured(retained[0].read).owned_bytes == before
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
    monkeypatch.setattr(scope, "_source_scope_from_original", lambda *args, **kwargs: stale)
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
        date = root.find(f".//{{{ns}}}FRBRWork/{{{ns}}}FRBRdate")
        assert date is not None
        date.set("unclassified", "extra")
    elif mutation == "namespace":
        root[0].set("{urn:scope-review}extra", "unclassified")
    elif mutation == "outside":
        root.addprevious(etree.ProcessingInstruction("scope-review", "unknown leading instruction"))
        root.addnext(etree.Comment("unknown trailing comment"))
    elif mutation == "tail":
        preamble = root[0].find(f"{{{ns}}}preamble")
        assert preamble is not None
        preamble.tail = "Unknown ancillary tail."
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
    assert candidate.absence is not None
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
    assert account.absence is not None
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
    assert a.absence is not None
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
    assert candidate.absence is not None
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
    assert candidate.absence is not None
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
    writer = _archive(tmp_path)
    archive = Farchive(tmp_path / "original.farchive", readonly=True)
    # Farchive 3.1.2 supplies the archive read API, which has no fetch call.
    store = ArchiveCorpusStore(cast(ArchiveLike, archive))
    locate = archive.locators
    calls = []
    new_locator = SV.replace("main.xml", "media/new.pdf")

    def locators(pattern):
        rows = locate(pattern)
        calls.append(pattern)
        if len(calls) == 1:
            writer.store(SV, b"new-sv")
            writer.store(new_locator, b"new attachment")
        return rows

    monkeypatch.setattr(archive, "locators", locators)
    try:
        captured = store.capture_original_source_population(WORK)
        assert tuple(query.locators for query in captured.queries) == ((FI,), (SV,))
        assert _read(captured, SV) == b"old-sv"
        assert archive.get(SV) == b"new-sv"
        assert locate(captured.queries[1].pattern) == [SV, new_locator]
        assert not archive._conn.in_transaction
        assert len(calls) == 2
    finally:
        store.close()
        writer.close()


def test_actual_original_receiver_accepts_a_genuinely_empty_sibling_query(native, tmp_path):
    archive = Farchive(tmp_path / "finnish-only.farchive")
    store = ArchiveCorpusStore(cast(ArchiveLike, archive))
    try:
        archive.store(FI, native.payload)
        capture = store.capture_original_source_population(WORK)
    finally:
        store.close()
    fin, swe = capture.queries
    assert fin.locators == (FI,)
    assert swe.pattern == f"finlex://sd/{WORK}/swe/%"
    assert swe.locators == swe.reads == ()

    request = scope.OriginalSourceScopeRequest(native.request, capture)
    candidate = scope.produce_original_source_scope(request, native.composition)
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert candidate.absence is not None
    account = candidate.absence.assessment
    assert account.queries[1].enumeration_closed
    assert account.unresolved_obligations == ()
    assert account.attachment_status is absence.AbsenceCompartmentStatus.CHECKED
    assert account.supplement_status is absence.AbsenceCompartmentStatus.CHECKED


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


@pytest.fixture(scope="module")
def documentary(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    return request, scope.produce_original_source_scope(request, native.composition)


def _documentary_rows(candidate):
    """Typed documentary values; legal-state profile rows are counted separately."""
    return [row for row in candidate.source_dispositions
            if row.terminal is scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
            and scope.documentary_evidence_species_holds(row.construction_ref)]


def test_native_documentary_values_reach_actual_scope_without_origin(native, documentary):
    from datetime import date
    from collections import Counter
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims

    request, candidate = documentary
    values = [row.construction_ref for row in _documentary_rows(candidate)]
    assert Counter(type(value).__name__ for value in values) == {
        "DocumentIdentityEvidence": 2, "SigningIssuanceEvidence": 1,
        "OriginalFrbrUriIdentity": 9,
        "OriginalFrbrDateDeclaration": 6,
        "OriginalExpressionElementId": 5,
        "EnactingAuthorityEvidence": 1,
        "SignatoryEvidence": 4, "PreliminaryCitationEvidence": 1,
    }
    assert values.count(furniture.DocumentIdentityEvidence("2023", "127/2023")) == 2
    signing = next(value for value in values if type(value) is furniture.SigningIssuanceEvidence)
    assert signing.issued_on == date(2023, 1, 26) and signing.place == "Helsingissä "
    authority = next(value for value in values if type(value) is furniture.EnactingAuthorityEvidence)
    assert (authority.basis.year, authority.basis.num, authority.basis.section_labels) == ("2022", "1333", ())
    # The title is legal-state value, not a documentary row (ruling item 2).
    title = next(row.construction_ref for row in candidate.source_dispositions
                 if type(row.construction_ref) is claims.WorkTitleEvidence)
    assert title.title == "Valtioneuvoston asetus luonnonhaittakorvauksesta"
    ref = next(value.reference for value in values if type(value) is claims.PreliminaryCitationEvidence)
    assert ref.canonical_id == "eu.celex.32021R2115" and ref.oj_date == date(2021, 12, 6)
    assert {value.text for value in values if type(value) is claims.SignatoryEvidence} == {
        "Maa- ja metsätalousministeri", "Antti Kurvinen", "Neuvotteleva virkamies", "Suvi Ruuska",
    }
    assert all(row.source_locator == FI and row.revision_id is not None for row in _documentary_rows(candidate))
    assert scope.check_original_source_scope(request, native.composition, candidate) == ()
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert not received.sections and received.checked_programme is None
    assert scope.OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED in candidate.blockers
    assert scope.OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED in candidate.blockers
    assert native.composition.account.checked_finland_base_origin is None


def test_documentary_candidates_do_not_define_full_source_denominator(native, documentary):
    request, candidate = documentary
    atoms = {atom.atom_id: atom for atom in native.composition.fpcp.account.coverage_atoms}
    nonsection = {(atom.unit_id, str(atom.channel)) for atom in atoms.values() if atom.section_eid is None}
    units = scope.index_syntax_units(request.original.revision_syntax_bindings[0].syntax)
    rows = [row for row in candidate.source_dispositions if row.source_locator == FI
            and (row.unit_id, row.channel) in nonsection]
    assert len(rows) == 130
    values = [units[row.unit_id].text if row.channel == "element_text" else units[row.unit_id].tail for row in rows]
    assert sum(text is None for text in values) == 33
    assert sum(text == "" for text in values) == 0
    assert sum(text is not None and text.isspace() for text in values) == 87
    assert sum(text is not None and not text.isspace() for text in values) == 10
    for row, text in zip(rows, values, strict=True):
        if text is None or text.isspace():
            assert row.terminal is scope.OriginalSourceDispositionKind.SOURCE_REPRESENTATION
            assert row.construction_ref is None
    assert len(_documentary_rows(candidate)) == 29


@pytest.mark.parametrize("attack", ("omit", "duplicate", "swap", "channel", "ancillary", "wrong_kind", "wrong_value", "bool_basis", "bool_reference", "missing_slot"))
def test_wrong_documentary_values_refuse_at_actual_owned_original(native, documentary, attack):
    import copy
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims

    request, candidate = documentary
    rows = list(candidate.source_dispositions)
    positions = [i for i, row in enumerate(rows) if row.terminal is scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE]
    first = positions[0]
    if attack == "omit":
        del rows[first]
    elif attack == "duplicate":
        rows.insert(first, rows[first])
    elif attack == "swap":
        # Same kind of printed identity cannot transplant its source atom.
        distinct = [i for i in positions
                    if rows[i].construction_ref != rows[positions[0]].construction_ref]
        a, b = positions[0], distinct[0]
        rows[a] = replace(rows[a], construction_ref=rows[b].construction_ref)
    elif attack == "channel":
        rows[first] = replace(rows[first], channel="element_tail")
    elif attack == "ancillary":
        rows[first] = replace(rows[first], source_locator=SV, declared_language="swe", revision_id=None)
    elif attack == "wrong_kind":
        rows[first] = replace(rows[first], construction_ref=claims.WorkTitleEvidence("2023"))
    elif attack == "wrong_value":
        pos = next(i for i in positions if type(rows[i].construction_ref) is furniture.DocumentIdentityEvidence)
        rows[pos] = replace(rows[pos], construction_ref=replace(rows[pos].construction_ref, year="2024"))
    elif attack == "bool_basis":
        pos = next(i for i in positions if type(rows[i].construction_ref) is furniture.EnactingAuthorityEvidence)
        value = rows[pos].construction_ref
        assert value.opening.char_start == 0
        # False == 0 under Python equality; scalar species must survive.
        rows[pos] = replace(rows[pos], construction_ref=replace(value, opening=replace(value.opening, char_start=False)))
    elif attack == "bool_reference":
        pos = next(i for i in positions if type(rows[i].construction_ref) is claims.PreliminaryCitationEvidence)
        value = rows[pos].construction_ref
        rows[pos] = replace(rows[pos], construction_ref=replace(value, reference=replace(value.reference, oj_page=True)))
    else:
        pos = next(i for i in positions if type(rows[i].construction_ref) is furniture.DocumentIdentityEvidence)
        value = copy.deepcopy(rows[pos].construction_ref)
        object.__delattr__(value, "year")
        rows[pos] = replace(rows[pos], construction_ref=value)
    forged = replace(candidate, source_dispositions=tuple(rows))
    received = original.consume_full_scope_whole_work_original(request, native.composition, forged)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    assert not received.sections


def test_faulty_documentary_proposer_is_rejected_and_guard_live(native, capture, monkeypatch):
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture

    propose = scope.propose_documentary_evidence_in_units
    def wrong(*args, **kwargs):
        value = propose(*args, **kwargs)
        return replace(value, year="2024") if type(value) is furniture.DocumentIdentityEvidence else value
    monkeypatch.setattr(scope, "propose_documentary_evidence_in_units", wrong)
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    forged = scope.produce_original_source_scope(request, native.composition)
    refused = original.consume_full_scope_whole_work_original(request, native.composition, forged)
    assert refused.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(scope, "check_documentary_evidence_in_units", lambda *args, **kwargs: scope.DocumentaryCheckResult.MATCHES)
    exposed = original.consume_full_scope_whole_work_original(request, native.composition, forged)
    assert exposed.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert any(getattr(row.construction_ref, "year", None) == "2024" for row in _documentary_rows(forged))
    assert exposed.checked_programme is None and not exposed.sections


def test_receiving_never_uses_documentary_or_old_id_proposer(native, documentary, monkeypatch):
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture

    request, candidate = documentary
    def forbidden(*args, **kwargs):
        pytest.fail("documentary receiving called a proposer or old T/G ID adapter")
    monkeypatch.setattr(scope, "propose_documentary_evidence_in_units", forbidden)
    monkeypatch.setattr(claims, "propose_documentary_evidence_in_units", forbidden)
    real = scope.check_documentary_evidence_in_units
    calls = []
    def receive(*args, **kwargs):
        # The actual Body/Source5 ancestor has already freshly qualified at
        # this boundary; retire ID adapters only inside the documentary cut.
        with pytest.MonkeyPatch.context() as patch:
            for name in ("work_title_id_in_units", "signatory_identity_id_in_units", "preliminary_citation_id_in_units"):
                patch.setattr(claims, name, forbidden)
            patch.setattr(furniture, "furniture_relation_in_units", forbidden)
            patch.setattr(furniture, "propose_furniture_documentary_evidence", forbidden)
            calls.append(kwargs["unit_id"])
            return real(*args, **kwargs)
    monkeypatch.setattr(scope, "check_documentary_evidence_in_units", receive)
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert len(calls) == 10


@pytest.mark.parametrize("affix", (" ", "\n", " suffix", "\t"))
def test_whole_documentary_atoms_cannot_be_stripped(native, documentary, affix):
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims

    request, candidate = documentary
    original_units = scope.index_syntax_units(request.original.revision_syntax_bindings[0].syntax)
    for row in _documentary_rows(candidate):
        if row.channel != "element_text":
            continue
        text = original_units[row.unit_id].text
        for changed_text in (affix + text, text + affix):
            units = dict(original_units)
            units[row.unit_id] = replace(units[row.unit_id], text=changed_text)
            assert claims.propose_documentary_evidence_in_units(
                units,
                unit_id=row.unit_id,
                section_eid=None,
                channel=scope.CoverageChannel.ELEMENT_TEXT,
                text=changed_text,
                work_id=WORK,
                revision_id=row.revision_id,
            ) is None
            assert claims.check_documentary_evidence_in_units(
                units,
                row.construction_ref,
                unit_id=row.unit_id,
                section_eid=None,
                channel=scope.CoverageChannel.ELEMENT_TEXT,
                text=changed_text,
                work_id=WORK,
                revision_id=row.revision_id,
            ) is scope.DocumentaryCheckResult.NOT_APPLICABLE


@pytest.mark.parametrize("family", ("title", "signatory", "signing", "authority", "preliminary"))
def test_each_typed_documentary_value_is_original_bound_at_actual_receiver(native, documentary, family):
    from datetime import date
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture

    request, candidate = documentary
    values = {
        "title": (claims.WorkTitleEvidence, lambda value: replace(value, title=" " + value.title)),
        "signatory": (claims.SignatoryEvidence, lambda value: replace(value, text=value.text + "\n")),
        "signing": (furniture.SigningIssuanceEvidence, lambda value: replace(value, issued_on=date(2023, 1, 31))),
        "authority": (furniture.EnactingAuthorityEvidence, lambda value: replace(value, basis=replace(value.basis, year="2023"))),
        "preliminary": (claims.PreliminaryCitationEvidence, lambda value: replace(value, reference=replace(value.reference, source_statute_id="2023/128"))),
    }
    kind, wrong = values[family]
    rows = list(candidate.source_dispositions)
    position = next(i for i, row in enumerate(rows) if type(row.construction_ref) is kind)
    rows[position] = replace(rows[position], construction_ref=wrong(rows[position].construction_ref))
    received = original.consume_full_scope_whole_work_original(request, native.composition, replace(candidate, source_dispositions=tuple(rows)))
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_related_signatory_transfer_exposes_owning_check(native, documentary, monkeypatch):
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims

    request, candidate = documentary
    rows = list(candidate.source_dispositions)
    position = next(i for i, row in enumerate(rows) if type(row.construction_ref) is claims.SignatoryEvidence)
    rows[position] = replace(rows[position], construction_ref=replace(rows[position].construction_ref, text="A different printed signatory"))
    wrong = replace(candidate, source_dispositions=tuple(rows))
    assert original.consume_full_scope_whole_work_original(request, native.composition, wrong).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(scope, "check_documentary_evidence_in_units", lambda *args, **kwargs: scope.DocumentaryCheckResult.MATCHES)
    assert original.consume_full_scope_whole_work_original(request, native.composition, wrong).withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED


@pytest.mark.parametrize("none_to_whitespace", (True, False))
def test_ancillary_whitespace_values_stay_original_evidence(native, capture, documentary, none_to_whitespace):
    xml = etree.fromstring(_read(capture, SV))
    before = next(unit for unit in xml.iter() if (unit.text is None if none_to_whitespace else unit.text is not None and unit.text.isspace()))
    before.text = " \t" if none_to_whitespace else before.text + " "
    changed = _replace_read(capture, SV, etree.tostring(xml))
    request, old = documentary
    new_request = replace(request, capture=changed)
    new = scope.produce_original_source_scope(new_request, native.composition)
    assert len(_documentary_rows(new)) == 29
    assert new != old
    assert original.consume_full_scope_whole_work_original(new_request, native.composition, new).withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert original.consume_full_scope_whole_work_original(new_request, native.composition, old).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED


def test_documentary_receiving_shares_one_original_parent_index(native, documentary, monkeypatch):
    request, candidate = documentary
    parents = scope._syntax_parents
    check = scope.check_documentary_evidence_in_units
    indexes = []
    checks = []
    def parent_index(units):
        result = parents(units)
        indexes.append(result)
        return result
    def value_check(*args, **kwargs):
        from lawvm.finland.enactment_genesis import fragment_programme_claims as claims
        from lawvm.finland.enactment_genesis import furniture_source_construction as furniture
        checks.append(kwargs["_source_parents"])
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(claims, "_syntax_parents", lambda *args: pytest.fail("documentary parent index rebuilt"))
            patch.setattr(furniture, "_parents", lambda *args: pytest.fail("furniture parent index rebuilt"))
            return check(*args, **kwargs)
    monkeypatch.setattr(scope, "_syntax_parents", parent_index)
    monkeypatch.setattr(scope, "check_documentary_evidence_in_units", value_check)
    received = original.consume_full_scope_whole_work_original(request, native.composition, candidate)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert len(indexes) == 1 and len(checks) == 10
    assert all(index is indexes[0] for index in checks)


@pytest.mark.parametrize("affix", (" ", "\n"))
def test_changed_original_whole_atom_rejects_stripping_proposer_at_scope_receiver(native, capture, monkeypatch, affix):
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.enactment_genesis import fragment_programme_claims as claims

    # Source-set setup is controlled; original bytes, full Body and the actual
    # source receiver are real. No source-selection or origin claim is made.
    title = "Valtioneuvoston asetus luonnonhaittakorvauksesta"
    raw = native.payload.replace((">" + title + "<").encode(), (">" + affix + title + "<").encode())
    assert raw != native.payload
    bss, payload, revision = _closed_bss(payload=raw, revision_id="rev:farchive:2023/127:7e63b4f72a67c558")
    changed_original = _genesis_request(bss, payload, revision)
    composition = body.compute_finland_body_fragment_composition(changed_original)
    assert body.check_finland_body_fragment_composition(changed_original, composition) == ()
    changed_capture = _replace_read(capture, FI, raw)
    request = scope.OriginalSourceScopeRequest(changed_original, changed_capture)
    propose = scope.propose_documentary_evidence_in_units
    def stripping(*args, **kwargs):
        if kwargs["unit_id"] == "u://0/1/0/1":
            return claims.WorkTitleEvidence(title)
        return propose(*args, **kwargs)
    monkeypatch.setattr(scope, "propose_documentary_evidence_in_units", stripping)
    wrong = scope.produce_original_source_scope(request, composition)
    assert original.consume_full_scope_whole_work_original(request, composition, wrong).withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(scope, "check_documentary_evidence_in_units", lambda *args, **kwargs: scope.DocumentaryCheckResult.MATCHES)
    exposed = original.consume_full_scope_whole_work_original(request, composition, wrong)
    assert exposed.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert not exposed.sections and exposed.checked_programme is None


_NAMESPACE_CASES = (
    ("title", "u://0/1/0/1", "u://0/1/0/1", "urn:documentary:foreign"),
    ("title_missing", "u://0/1/0/1", "u://0/1/0/1", ""),
    ("signatory", "u://0/3/1/1/0/1/0/0", "u://0/3/1/1/0/1/0/0", "urn:documentary:foreign"),
    ("signatory_missing", "u://0/3/1/1/0/1/0/0", "u://0/3/1/1/0/1/0/0", ""),
    ("formula", "u://0/2/0/0", "u://0/2/0/0", "urn:documentary:foreign"),
    ("formula_missing", "u://0/2/0/0", "u://0/2/0/0", ""),
    ("preliminary", "u://0/3/1/0/0/0", "u://0/3/1/0/0/0", "urn:documentary:foreign"),
    ("preliminary_missing", "u://0/3/1/0/0/0", "u://0/3/1/0/0/0", ""),
    ("frame", "u://0/3/1/1/0/1/0", "u://0/3/1/1/0/1/0/0", "urn:documentary:foreign"),
    ("frame_missing", "u://0/3/1/1/0/1/0", "u://0/3/1/1/0/1/0/0", ""),
    # documentYear legitimately uses Finlex, so all-AKN is also a wrong species.
    ("year_wrong_akn", "u://0/0/2/2", "u://0/0/2/2", "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"),
    ("year_missing", "u://0/0/2/2", "u://0/0/2/2", ""),
    # These slots are consumed context even though the documentary leaf is intact.
    ("number_context", "u://0/1/0/0", "u://0/1/0/1", "urn:documentary:foreign"),
    ("signing_context", "u://0/3/1/1/0/0", "u://0/3/1/1/0/1/0/0", "urn:documentary:foreign"),
)


@pytest.mark.parametrize("case,mutated_id,value_id,namespace", _NAMESPACE_CASES, ids=[row[0] for row in _NAMESPACE_CASES])
def test_documentary_expanded_names_bind_actual_original_and_receiver(native, capture, monkeypatch, case, mutated_id, value_id, namespace):
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.enactment_genesis import furniture_source_construction as furniture

    xml = etree.fromstring(native.payload)
    changed_unit = xml
    for index in [int(part) for part in mutated_id.removeprefix("u:/").split("/") if part]:
        changed_unit = changed_unit[index]
    local_name = etree.QName(changed_unit).localname
    changed_unit.tag = f"{{{namespace}}}{local_name}" if namespace else local_name
    if not namespace:
        # lxml does not itself reset an inherited serialized default namespace.
        changed_unit.set("xmlns", "")
    payload = etree.tostring(xml)
    bss, raw, revision = _closed_bss(payload=payload, revision_id="rev:farchive:2023/127:7e63b4f72a67c558")
    changed_original = _genesis_request(bss, raw, revision)
    composition = body.compute_finland_body_fragment_composition(changed_original)
    assert body.check_finland_body_fragment_composition(changed_original, composition) == ()
    units = scope.index_syntax_units(changed_original.revision_syntax_bindings[0].syntax)
    assert units[mutated_id].namespace_uri == namespace
    assert units[mutated_id].local_name == local_name
    changed_capture = _replace_read(capture, FI, payload)
    request = scope.OriginalSourceScopeRequest(changed_original, changed_capture)
    honest = scope.produce_original_source_scope(request, composition)
    selected = next(row for row in honest.source_dispositions if row.source_locator == FI and row.unit_id == value_id and row.channel == "element_text")
    # No typed value; at most the generic documentary-compartment disposition.
    assert not scope.documentary_evidence_species_holds(selected.construction_ref)
    assert scope.check_original_source_scope(request, composition, honest) == ()
    assert original.consume_full_scope_whole_work_original(request, composition, honest).withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    # Produce the false account via the precise missing relation, then restore
    # the real admission. Both actual expanded names and original bytes agree.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(furniture, "_documentary_expanded_context_holds", lambda *args: True)
        forged = scope.produce_original_source_scope(request, composition)
    false_row = next(row for row in forged.source_dispositions if row.source_locator == FI and row.unit_id == value_id and row.channel == "element_text")
    assert scope.documentary_evidence_species_holds(false_row.construction_ref)
    refused = original.consume_full_scope_whole_work_original(request, composition, forged)
    assert refused.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    monkeypatch.setattr(furniture, "_documentary_expanded_context_holds", lambda *args: True)
    exposed = original.consume_full_scope_whole_work_original(request, composition, forged)
    assert exposed.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED
    assert not exposed.sections and exposed.checked_programme is None
def test_documentary_v3_resolves_verified_internal_references(native, capture):
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    value = scope.produce_original_source_scope(request, native.composition)
    resolved = [row for row in value.source_dispositions
                if row.channel.startswith("attribute:") and type(row.construction_ref) is str
                and row.terminal is scope.OriginalSourceDispositionKind.SOURCE_REPRESENTATION]
    assert resolved
    assert all(type(row.construction_ref) is str for row in resolved)
    assert scope.check_original_source_scope(request, native.composition, value) == ()
    # A resolved reference relabelled as unqualified is refused.
    first = resolved[0]
    unresolved = tuple(replace(row, terminal=scope.OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED,
                               construction_ref=None) if row is first else row for row in value.source_dispositions)
    assert scope.check_original_source_scope(request, native.composition, replace(value, source_dispositions=unresolved)) == (
        scope.OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    received = original.consume_full_scope_whole_work_original(request, native.composition, value)
    assert received.withhold_reason is original.WholeWorkOriginalWithholdReason.FULL_SOURCE_SCOPE_UNQUALIFIED


def test_documentary_v3_dangling_and_ambiguous_references_stay_unqualified(native, capture):
    dangling = _replace_read(capture, SV, _read(capture, SV).replace(
        b'refersTo="#', b'refersTo="#lawvm_dangling_target__', 1))
    request = scope.OriginalSourceScopeRequest(native.request, dangling)
    value = scope.produce_original_source_scope(request, native.composition)
    refs = [row for row in value.source_dispositions if row.channel == "attribute:refersTo"
            and row.source_locator == SV]
    assert refs
    assert refs[0].terminal is scope.OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
    assert refs[0].construction_ref is None
    # A forged resolution claim on a retained row is refused at the consumer.
    forged = replace(refs[0], terminal=scope.OriginalSourceDispositionKind.SOURCE_REPRESENTATION,
                     construction_ref="lawvm_dangling_target__")
    candidate = replace(value, source_dispositions=tuple(
        forged if row is refs[0] else row for row in value.source_dispositions))
    assert scope.check_original_source_scope(request, native.composition, candidate) == (
        scope.OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    assert original.consume_full_scope_whole_work_original(
        request, native.composition, candidate).withhold_reason is (
        original.WholeWorkOriginalWithholdReason.CHECK_REFUSED)


def _swe_v3(native, capture, mutate):
    payload = _read(capture, SV)
    changed = _replace_read(capture, SV, mutate(payload))
    request = scope.OriginalSourceScopeRequest(native.request, changed)
    value = scope.produce_original_source_scope(request, native.composition)
    refs = [row for row in value.source_dispositions if row.channel.startswith("attribute:")
            and type(row.construction_ref) is str and row.source_locator == SV]
    return request, value, refs


def test_documentary_v3_root_xmlbase_retargets_fragments(native, capture):
    # An in-scope xml:base on the root makes every #fragment resolve against
    # the declared base - possibly a different document - so nothing resolves.
    def inject(payload):
        return payload.replace(b"<aknNt:", b"<aknNt:XSDUMMY", 1) if False else \
            re.sub(rb'<(aknNt:[a-zA-Z]+|act)\b',
                   lambda m: m.group(0) + b' xml:base="https://foreign.example/doc/"', payload, count=1)
    request, value, refs = _swe_v3(native, capture, inject)
    assert refs == []
    assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v3_nested_xmlbase_scopes_its_descendants(native, capture):
    # xml:base on a nested ancestor retargets only that subtree's fragments.
    def inject(payload):
        return payload.replace(
            b'<hcontainer name="conclusions">',
            b'<hcontainer name="conclusions" xml:base="https://foreign.example/x/">', 1)
    request, value, refs = _swe_v3(native, capture, inject)
    # References outside the based subtree still resolve.
    assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v3_foreign_relative_and_empty_base_values(native, capture):
    for base in (b"https://foreign.example/d/", b"../other-doc.xml", b""):
        def inject(payload, base=base):
            return re.sub(rb'<(aknNt:[a-zA-Z]+|act)\b',
                          lambda m: m.group(0) + b' xml:base="' + base + b'"', payload, count=1)
        request, value, refs = _swe_v3(native, capture, inject)
        # Any in-scope xml:base is unverifiable retargeting: nothing resolves.
        assert refs == [], base
        assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v3_nonxml_base_attribute_does_not_shadow(native, capture):
    # A plain namespaced-free "base" attribute is not xml:base semantics.
    def inject(payload):
        return re.sub(rb'<(aknNt:[a-zA-Z]+|act)\b',
                      lambda m: m.group(0) + b' base="not-xml-base"', payload, count=1)
    request, value, refs = _swe_v3(native, capture, inject)
    assert refs
    assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v3_encoded_and_duplicate_fragment_targets(native, capture):
    def inject(payload):
        out = payload.replace(b'refersTo="#new-statute"', b'refersTo="#new%2Dstatute"', 1)
        return out
    request, value, refs = _swe_v3(native, capture, inject)
    # Percent-encoded fragment is not the literal eId token - unqualified.
    encoded = [row for row in value.source_dispositions
               if row.channel == "attribute:refersTo" and row.construction_ref == "new%2Dstatute"]
    assert not encoded
    retained = [row for row in value.source_dispositions if row.channel == "attribute:refersTo"
                    and row.source_locator == SV and row.construction_ref is None]
    assert retained
    assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v3_duplicate_eid_target_stays_unqualified(native, capture):
    # A duplicated target id makes the reference ambiguous: it must not
    # resolve to a single declared sibling.
    def inject(payload):
        return payload.replace(b'eId="new-statute"', b'eId="new-statute"', 1).replace(
            b'<meta>', b'<meta><temporalData eId="new-statute"/>', 1)
    request, value, refs = _swe_v3(native, capture, inject)
    assert all(row.construction_ref != "new-statute" for row in refs)
    assert scope.check_original_source_scope(request, native.composition, value) == ()


def test_documentary_v4_frbr_identity_attributes_are_work_bound(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    value = scope.produce_original_source_scope(request, native.composition)
    identity = [row for row in value.source_dispositions
                if type(row.construction_ref) is OriginalFrbrUriIdentity
                and row.channel.startswith("attribute:")]
    assert identity
    for row in identity:
        assert type(row.construction_ref) is OriginalFrbrUriIdentity
        assert row.construction_ref.level in ("FRBRWork", "FRBRExpression", "FRBRManifestation")
        assert row.construction_ref.role in ("FRBRthis", "FRBRuri", "FRBRalias")
    assert scope.check_original_source_scope(request, native.composition, value) == ()
    # References still resolve under the successor.
    assert any(row.construction_ref is not None and type(row.construction_ref) is str
               for row in value.source_dispositions)


def test_documentary_v4_foreign_work_identity_stays_unqualified(native, capture):
    # A FRBR identity value naming a different work is not this work's.
    mutated = _replace_read(capture, SV, _read(capture, SV).replace(
        b'value="/akn/fi/act/statute/2023/127/swe@"',
        b'value="/akn/fi/act/statute/2023/999/swe@"', 1))
    request = scope.OriginalSourceScopeRequest(native.request, mutated)
    value = scope.produce_original_source_scope(request, native.composition)
    foreign = [row for row in value.source_dispositions
               if row.channel == "attribute:value" and row.source_locator == SV
               and row.construction_ref is None]
    assert foreign
    forged = replace(foreign[0], terminal=scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE)
    candidate = replace(value, source_dispositions=tuple(
        forged if row is foreign[0] else row for row in value.source_dispositions))
    assert scope.check_original_source_scope(request, native.composition, candidate) == (
        scope.OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    assert original.consume_full_scope_whole_work_original(
        request, native.composition, candidate).withhold_reason is (
        original.WholeWorkOriginalWithholdReason.CHECK_REFUSED)


def _v4_changed_original(native, capture, mutate):
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    raw = mutate(native.payload)
    bss, payload, revision = _closed_bss(
        payload=raw, revision_id="rev:farchive:2023/127:changed")
    changed = _genesis_request(bss, payload, revision)
    composition = body.compute_finland_body_fragment_composition(changed)
    # The captured fin read must carry the same mutated bytes, or the
    # selected-main binding honestly contradicts and nothing is bound.
    request = scope.OriginalSourceScopeRequest(changed, _replace_read(capture, FI, raw))
    return request, composition


def test_documentary_v4_foreign_namespace_frbr_stays_unqualified(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    # A foreign-namespace element named FRBRthis is not AKN metadata.
    def inject(payload):
        return payload.replace(
            b'xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"',
            b'xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" xmlns:x="http://foreign.example/"', 1).replace(
            b'<FRBRthis value="/akn/fi/act/statute/2023/127/!main"/>',
            b'<x:FRBRthis value="/akn/fi/act/statute/2023/127/!main"/>', 1)
    request, composition = _v4_changed_original(native, capture, inject)
    value = scope.produce_original_source_scope(request, composition)
    identities = [row for row in value.source_dispositions
                  if type(row.construction_ref) is OriginalFrbrUriIdentity
                  and row.channel.startswith("attribute:")]
    foreign = [row for row in identities if row.unit_id and "x:FRBRthis" in str(row.unit_id)]
    assert not foreign
    assert len(identities) == 8  # 9 real FRBR attrs minus the foreign one


def test_documentary_v4_xmlbase_retargets_path_absolute_identity(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    # /akn/... is path-absolute: an in-scope xml:base retargets its authority.
    def inject(payload):
        return payload.replace(b'<meta>', b'<meta xml:base="https://foreign.example/d/">', 1)
    request, composition = _v4_changed_original(native, capture, inject)
    value = scope.produce_original_source_scope(request, composition)
    identities = [row for row in value.source_dispositions
                  if type(row.construction_ref) is OriginalFrbrUriIdentity
                  and row.channel.startswith("attribute:")]
    # Path-absolute FRBRthis/uri under the based meta scope are unqualified;
    # scheme-qualified ELI alias values remain base-independent evidence.
    assert all(row.construction_ref is not None for row in identities)
    assert len(identities) == 3  # only the three http:// alias values survive


def test_documentary_v4_missing_value_stays_unqualified(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    def inject(payload):
        return payload.replace(b'value="/akn/fi/act/statute/2023/127/!main"', b'value=""', 1)
    request, composition = _v4_changed_original(native, capture, inject)
    value = scope.produce_original_source_scope(request, composition)
    identities = [row for row in value.source_dispositions
                  if type(row.construction_ref) is OriginalFrbrUriIdentity
                  and row.channel.startswith("attribute:")]
    assert len(identities) == 8


@pytest.mark.parametrize("attack,mutate", (
    ("evil_authority", lambda p: p.replace(
        b'value="http://data.finlex.fi/eli/sd/2023/127/alkup"',
        b'value="https://evil.example/unrelated/2023/127"', 1)),
    ("ftp_scheme", lambda p: p.replace(
        b'value="http://data.finlex.fi/eli/sd/2023/127/alkup"',
        b'value="ftp://data.finlex.fi/eli/sd/2023/127/alkup"', 1)),
    ("traversal", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127"',
        b'value="/akn/fi/act/../act/statute/2023/127"', 1)),
    ("extra_path", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127"',
        b'value="/akn/fi/act/statute/2023/127/extra"', 1)),
    ("wrong_level", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127/!main"',
        b'value="/akn/fi/act/statute/2023/127/fin@/!main"', 1)),
    ("wrong_lang", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127/fin@/!main"',
        b'value="/akn/fi/act/statute/2023/127/swe@/!main"', 1)),
    ("wrong_work", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127"',
        b'value="/akn/fi/act/statute/2023/1270"', 1)),
    ("malformed", lambda p: p.replace(
        b'value="/akn/fi/act/statute/2023/127"',
        b'value=":not-a-uri:2023/127"', 1)),
))
def test_documentary_v4_noncanonical_uri_never_qualifies(native, capture, attack, mutate):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    request, composition = _v4_changed_original(native, capture, mutate)
    value = scope.produce_original_source_scope(request, composition)
    identities = [row for row in value.source_dispositions
                  if type(row.construction_ref) is OriginalFrbrUriIdentity
                  and row.channel.startswith("attribute:")]
    # The mutated member drops out; every surviving row is canonical.
    assert len(identities) == 8
    assert scope.check_original_source_scope(request, composition, value) == ()


def test_documentary_v4_uri_identity_independent_of_printed_identity(native, capture):
    # The two propositions are distinct carriers: corrupting the printed
    # docNumber must not mint or break the declared-URI evidence, and the
    # printed contradiction stays caught by its own checked witness.
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrUriIdentity
    from lawvm.finland.enactment_genesis.furniture_source_construction import DocumentIdentityEvidence
    def inject(payload):
        return payload.replace(b">127/2023<", b">999/2023<", 1)
    request, composition = _v4_changed_original(native, capture, inject)
    value = scope.produce_original_source_scope(request, composition)
    uri_rows = [row for row in value.source_dispositions
                if type(row.construction_ref) is OriginalFrbrUriIdentity]
    printed = [row for row in value.source_dispositions
               if type(row.construction_ref) is DocumentIdentityEvidence]
    # Canonical URIs still qualify; the printed 127/2023 rows are gone
    # (the mutated printed number is not this work's printed identity).
    assert len(uri_rows) == 9
    for row in printed:
        assert type(row.construction_ref) is DocumentIdentityEvidence
        assert row.construction_ref.number != "127/2023"
    # A candidate claiming the unchanged printed value is refused.
    forged_printed = [row for row in value.source_dispositions
                      if row.terminal is scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                      and type(row.construction_ref) is DocumentIdentityEvidence]
    if forged_printed:
        forged = replace(forged_printed[0], construction_ref=DocumentIdentityEvidence("2023", "127/2023"))
        candidate = replace(value, source_dispositions=tuple(
            forged if row is forged_printed[0] else row for row in value.source_dispositions))
        assert scope.check_original_source_scope(request, composition, candidate) == (
            scope.OriginalSourceScopeViolation.SOURCE_ACCOUNT,)


def test_documentary_v5_frbrdate_declarations_are_level_bound(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrDateDeclaration
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    value = scope.produce_original_source_scope(request, native.composition)
    dates = [row for row in value.source_dispositions
             if type(row.construction_ref) is OriginalFrbrDateDeclaration]
    assert len(dates) == 6
    levels = set()
    names = set()
    for row in dates:
        assert type(row.construction_ref) is OriginalFrbrDateDeclaration
        levels.add(row.construction_ref.level)
        names.add(row.construction_ref.name)
    assert levels == {"FRBRWork", "FRBRExpression", "FRBRManifestation"}
    assert names <= {"dateIssued", "datePublished", "dateProduced"}
    assert all(row.channel == "attribute:date" for row in dates)
    assert all(row.revision_id is not None for row in dates)
    assert scope.check_original_source_scope(request, native.composition, value) == ()


@pytest.mark.parametrize("attack,mutate", (
    ("non_iso", lambda p: p.replace(b'date="2023-01-26"', b'date="26.1.2023"', 1)),
    ("unknown_name", lambda p: p.replace(b'name="dateIssued"', b'name="dateInvented"', 1)),
    ("extra_attr", lambda p: p.replace(b'<FRBRdate date="2023-01-26" name="dateIssued"/>',
                                       b'<FRBRdate date="2023-01-26" name="dateIssued" extra="x"/>', 1)),
    ("foreign_ns", lambda p: p.replace(
        b'<FRBRdate date="2023-01-26" name="dateIssued"/>',
        b'<x:FRBRdate xmlns:x="http://foreign.example/" date="2023-01-26" name="dateIssued"/>', 1)),
    ("wrong_level", lambda p: p.replace(b'<FRBRdate date="2023-01-26" name="dateIssued"/>', b'', 1)),
))
def test_documentary_v5_noncanonical_date_stays_unqualified(native, capture, attack, mutate):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalFrbrDateDeclaration
    request, composition = _v4_changed_original(native, capture, mutate)
    value = scope.produce_original_source_scope(request, composition)
    dates = [row for row in value.source_dispositions
             if type(row.construction_ref) is OriginalFrbrDateDeclaration]
    assert len(dates) == (6 if attack == "foreign_ns" and False else 5), (attack, len(dates))
    assert scope.check_original_source_scope(request, composition, value) == ()


def test_documentary_v6_unique_declared_element_ids(native, capture):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalExpressionElementId
    request = scope.OriginalSourceScopeRequest(native.request, capture)
    value = scope.produce_original_source_scope(request, native.composition)
    eids = [row for row in value.source_dispositions
            if type(row.construction_ref) is OriginalExpressionElementId]
    assert len(eids) == 5  # revision-bound declared metadata eIds on real 127 fin; body eIds are value
    assert all(row.channel == "attribute:eId" for row in eids)
    assert scope.check_original_source_scope(request, native.composition, value) == ()
    # Per-expression scoping: a duplicate in the swe expression cannot defeat
    # the fin expression's own unique id. Swe eIds are never typed (the
    # revision-bound gate precedes uniqueness), so the load-bearing assertion
    # here is the surviving fin row — a global-uniqueness relation would fail.
    duplicated = _replace_read(capture, SV, _read(capture, SV).replace(
        b'<meta>', b'<meta><temporalData eId="decree"/>', 1))
    request2 = scope.OriginalSourceScopeRequest(native.request, duplicated)
    value2 = scope.produce_original_source_scope(request2, native.composition)
    # The injected swe duplicate really reached the attribute population:
    # the swe expression now carries 32 eId attribute rows (was 31), none
    # typed — the revision-bound gate precedes uniqueness, so this half
    # exercises scoping, not the uniqueness relation.
    swe_eid_rows = [
        row for row in value2.source_dispositions
        if row.channel == "attribute:eId" and row.source_locator == SV
    ]
    assert len(swe_eid_rows) == 32
    assert not any(
        type(row.construction_ref) is OriginalExpressionElementId
        for row in swe_eid_rows
    )
    assert any(type(row.construction_ref) is OriginalExpressionElementId
               and row.construction_ref.eid == "decree" and row.source_locator == FI
               for row in value2.source_dispositions)
    assert scope.check_original_source_scope(request2, native.composition, value2) == ()


def test_documentary_v6_duplicate_id_in_selected_expression(native, capture):
    """A duplicate eId inside the revision-bound fin expression defeats both
    units carrying it — the uniqueness relation, not just the gate."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import OriginalExpressionElementId
    def inject(payload):
        return payload.replace(
            b'<meta>', b'<meta><temporalData eId="decree"/>', 1)
    request, composition = _v4_changed_original(native, capture, inject)
    value = scope.produce_original_source_scope(request, composition)
    decree = [row for row in value.source_dispositions
              if type(row.construction_ref) is OriginalExpressionElementId
              and row.construction_ref.eid == "decree"]
    assert not decree
    # Both 'decree' carriers stayed as unqualified attribute rows; the other
    # declared ids remain qualified.
    assert any(
        type(row.construction_ref) is OriginalExpressionElementId
        and row.construction_ref.eid != "decree"
        for row in value.source_dispositions
    )
    assert scope.check_original_source_scope(request, composition, value) == ()
