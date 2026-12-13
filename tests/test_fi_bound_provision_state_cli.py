"""Exact-archive regressions for the bound Finnish CLI and HTTP reads."""

import json
import os
import re
from contextlib import closing
from copy import copy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

import pytest

from lawvm import provision_state
from lawvm.core.phase_result import PhaseResult
from lawvm.corpus_store import get_corpus_store
from lawvm.finland import amendment_index, process_pipeline, replay_entrypoint
from lawvm.finland.amendment_source_unit.selected_unit_partition import (
    FinlandSelectedUnitPartitionAgreement,
)
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult, ProcessAmendmentSinks
from lawvm.finland.replay_history_emission import FiAppliedMemberEmissionCapture
from lawvm.finland.replay_pipeline import ReplayPlan
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.statute import ReplayResult, ReplayState
from lawvm.finland.strict_profile import (
    FINLAND_DATED_WHOLE_WORK_SHOW_V1,
    FINLAND_INGESTION_V1,
)
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.provision_state import (
    _checked_base_overrides,
    compile_provision_state_runtime,
    resolve_provision_state,
)
from lawvm.runtime_frame_reserve import cli_main
from lawvm.tools import show

_AMENDMENT_URI = "finlex://sd/2026/87/fin/main.xml"
_AMENDMENT_DIGEST = "5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae"
_TRANSFER_AMENDMENT_DIGEST = "c3cbc790d72ca5c14ab3a2becaed3d8a974f6e6d127017c776c8a887013f6afe"
_SECTION_4_STATE_HASH = "30e0d968ffb7acb2854a51c6206d916701d5748b7002dbcb5360b7f95dc71995"
_ALLOWANCE_ORIGINAL_DIGEST = "ca3b46207f5b5f1e8e8f8b48f3481fc96a3353bdbfa538f831722e181ec81f34"


@pytest.fixture
def frozen_finlex(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    index = os.environ.get("LAWVM_FINLAND_AMENDMENT_INDEX_CACHE")
    if not archive or not index or not Path(archive).is_file() or not Path(index).is_file():
        pytest.skip("requires an explicit local Finlex archive and matching amendment index")
    monkeypatch.setenv("LAWVM_TRANSPARENT_CACHE_ONLY", "1")
    store = get_corpus_store(readonly=True)
    try:
        if not amendment_index._amendment_index_cache_is_current(
            Path(index), amendment_index._corpus_source_fingerprint(store),
        ):
            pytest.skip("requires a current frozen Finlex amendment index")
    finally:
        store.close()


@pytest.fixture
def process_requests(monkeypatch: pytest.MonkeyPatch) -> list[ProcessAmendmentRequest]:
    requests: list[ProcessAmendmentRequest] = []
    process = process_pipeline.process_muutoslaki

    def observe(
        request: ProcessAmendmentRequest, sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        requests.append(request)
        return process(request, sinks)

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", observe)
    return requests


@pytest.fixture
def dated_replay_requests(monkeypatch: pytest.MonkeyPatch) -> list[ReplayXmlRequest]:
    calls: list[ReplayXmlRequest] = []
    replay = replay_entrypoint.replay_xml

    def observe(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        calls.append(request)
        return replay(request=request, sinks=sinks)

    monkeypatch.setattr(replay_entrypoint, "replay_xml", observe)
    return calls


def _dated_section(monkeypatch: pytest.MonkeyPatch, statute: str, section: str, date: str) -> None:
    monkeypatch.setattr(
        "sys.argv", ["lawvm", "provision-state", statute, "--provision", section, "--as-of", date],
    )
    cli_main()


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("section", "state_hash"),
    [
        ("section:3", "98fee88db8a4fc3122cdee38efe1f97498dfc7776dafe9f4033c82e07592888b"),
        ("section:4", _SECTION_4_STATE_HASH),
    ],
)
def test_bound_cli_selects_amended_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    dated_replay_requests: list[ReplayXmlRequest],
    section: str,
    state_hash: str,
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    _run_cli(monkeypatch, "provision-state", "2023/127", "--provision", section, "--as-of", "2026-01-26", "--include-ir")
    (replay,) = dated_replay_requests
    assert (replay.parent_id, replay.mode, replay.as_of) == ("2023/127", "legal_pit", "2026-01-26")
    (request,) = process_requests
    assert request.strict_profile is FINLAND_INGESTION_V1
    assert request.amendment_id == "2026/87" and request.replay_mode == "legal_pit"
    captured = capsys.readouterr()
    assert captured.err == "Replaying 2023/127...\n"
    emitted = json.loads(captured.out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["effective"] == "2026-01-26"
    assert emitted["resolved_address"]["text"] == section
    assert " ".join(emitted["text"]["rendered"].split()) == _archived_section_wording("2026/87")[section[-1]]
    _assert_provision_state_commitment(emitted)
    _assert_structured_commitment(emitted)
    if section == "section:4":
        text = emitted["text"]["rendered"]
        assert "enintään 25 prosenttia" in text and "1384/2022" not in text
    assert emitted["materialization_integrity"]["value_disposition"] == "equal_no_substitution"
    assert emitted["source"] is None
    assert emitted["version"]["enacted"] == ""
    assert emitted["selection"]["certificate"]["selected_enacted"] == ""
    assert emitted["hashes"]["derived_state_hash"] == state_hash
    assert emitted["source_locator_status"] == "canonical_document_locator"
    locator = emitted["source_locator"]
    assert locator["document_uri"] == _AMENDMENT_URI
    assert locator["artifact_digest"] == locator["detail"]["artifact_digest"] == _AMENDMENT_DIGEST
    assert locator["artifact_digest_algorithm"] == "sha256"
    assert locator["detail"]["precision"] == "document"
    assert {"structural_path", "xpath", "char_span", "byte_span", "quote_hash"}.isdisjoint(locator)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("ir_flags", [(), ("--include-ir",)], ids=["text", "ir"])
def test_bound_cli_selects_retained_section_from_checked_amended_work(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    dated_replay_requests: list[ReplayXmlRequest],
    ir_flags: tuple[str, ...],
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    _run_cli(monkeypatch, "provision-state", "2023/127", "--provision", "section:1", "--as-of", "2026-01-26", *ir_flags)
    (replay,) = dated_replay_requests
    assert (replay.parent_id, replay.mode, replay.as_of) == ("2023/127", "legal_pit", "2026-01-26")
    captured = capsys.readouterr()
    assert captured.err == "Replaying 2023/127...\n"
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "selected"
    assert payload["resolved_address"]["text"] == "section:1"
    assert payload["version"]["effective"] == "2023-01-31"
    assert payload["version"]["enacted"] == "2023-01-26"
    assert payload["text"]["rendered"] == _archived_section_wording("2023/127")["1"]
    assert payload["materialization_integrity"]["value_disposition"] == "equal_no_substitution"
    locator = payload["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2023/127/fin/main.xml"
    assert locator["artifact_digest"] == "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
    assert locator["detail"]["source_xml_eid"] == "sec_1"
    assert locator["byte_span"] == [3843, 5138]
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == "ce08061f31146e3c6d6af9f865b637dea7a2caf5672a34e195e86befcf209256"
    if ir_flags:
        _assert_structured_commitment(payload)
    else:
        assert "ir" not in payload


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("defect", ["sibling", "duplicate", "missing_read", "changed_revision"])
def test_bound_cli_withholds_unmatched_installed_write_locator(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    defect: str,
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    receive = replay_entrypoint._receive_installed_checked_replace_writes

    def crosswire(receiving, parent_check, source_reads):
        writes = receive(receiving, parent_check, source_reads)
        assert isinstance(writes, tuple)
        section3, section4 = sorted(writes, key=lambda write: str(write.output.address))
        assert str(section3.output.address) == "section:3"
        assert str(section4.output.address) == "section:4"
        assert section3.source_read is section4.source_read
        if defect == "sibling":
            return (section3,)
        if defect == "duplicate":
            return (*writes, section4)
        if defect == "missing_read":
            # An equal read copied from outside the replay's read population.
            return (section3, replace(section4, source_read=replace(section4.source_read)))
        changed_occurrence = replace(
            section4.source_occurrence,
            source_revision_id="sha256:" + "0" * 64,
            physical_occurrence_id="",
        )
        return (section3, replace(section4, source_occurrence=changed_occurrence))

    monkeypatch.setattr(replay_entrypoint, "_receive_installed_checked_replace_writes", crosswire)
    _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-26")
    captured = capsys.readouterr()
    assert captured.err == "Replaying 2023/127...\n"
    emitted = json.loads(captured.out)
    assert emitted["provision_status"] == "selected"
    assert emitted["hashes"]["derived_state_hash"] == _SECTION_4_STATE_HASH
    assert emitted["source"] is None
    assert emitted["source_locator"] is None
    assert emitted["source_locator_status"] == "unavailable_no_source"


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_keeps_day_before_base_locator(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    dated_replay_requests: list[ReplayXmlRequest],
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    _run_cli(monkeypatch, "provision-state", "2023/127", "--provision", "section:4", "--as-of", "2026-01-25", "--include-ir")
    (replay,) = dated_replay_requests
    assert (replay.parent_id, replay.mode, replay.as_of) == ("2023/127", "legal_pit", "2026-01-25")
    (request,) = process_requests
    assert request.strict_profile is FINLAND_INGESTION_V1
    assert request.amendment_id == "2026/87" and request.replay_mode == "legal_pit"
    captured = capsys.readouterr()
    assert captured.err == "Replaying 2023/127...\n"
    emitted = json.loads(captured.out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["enacted"] == "2023-01-26"
    assert emitted["source_locator_status"] == "canonical_document_locator"
    locator = emitted["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2023/127/fin/main.xml"
    assert locator["artifact_kind"] == "base_statute_xml"
    assert locator["byte_span"] == [6863, 7921]
    assert " ".join(emitted["text"]["rendered"].split()) == _archived_section_wording("2023/127")["4"]
    with closing(get_corpus_store(readonly=True)) as store:
        raw = store.read_source("2023/127")
    assert raw is not None and sha256(raw).hexdigest() == locator["artifact_digest"]
    start, end = locator["byte_span"]
    assert ElementTree.fromstring(raw[start:end]).get("eId") == "sec_4"
    _assert_provision_state_commitment(emitted)
    _assert_structured_commitment(emitted)
    assert emitted["hashes"]["derived_state_hash"] == "1b34d520b80f02cee26f94094e4024a1423bcee880d35aac3cae55748f392334"


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_read_without_status_stream_is_silent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    payload = resolve_provision_state(
        statute_id="2023/127", provision="section:4", as_of="2026-01-26",
        _ordinary_cli_bound_amendment_policy=True,
    )
    assert payload["provision_status"] == "selected"
    assert capsys.readouterr() == ("", "")


@pytest.mark.usefixtures("frozen_finlex")
def test_python_statute_alias_locates_the_same_original_archive_member() -> None:
    engine_id = "2022/368"
    alias = "368/2022"
    original, aliased = (
        resolve_provision_state(statute_id=sid, provision="section:1", as_of="2022-12-31")
        for sid in (engine_id, alias)
    )
    assert original["provision_status"] == aliased["provision_status"] == "selected"
    assert original["text"] == aliased["text"]
    assert aliased["statute_id"] == aliased["query"]["statute_id"] == alias
    locator = original["source_locator"]
    assert aliased["source_locator"] == locator
    assert locator["document_uri"] == "finlex://sd/2022/368/fin/main.xml"
    assert locator["statute_id"] == engine_id
    assert " ".join(original["text"]["rendered"].split()) == _archived_section_wording(engine_id)["1"]
    store = get_corpus_store(readonly=True)
    try:
        original_bytes = store.read_source(engine_id)
        assert store.read_source(alias) is None
    finally:
        store.close()
    assert original_bytes is not None
    assert locator["artifact_digest"] == sha256(original_bytes).hexdigest()
    start, end = locator["byte_span"]
    assert b"0,50 euroa" in original_bytes[start:end]


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_locates_ordinary_checked_replacement(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    _dated_section(monkeypatch, "2022/368", "section:1", "2023-01-01")
    (request,) = process_requests
    assert request.amendment_id == "2022/1050" and request.strict_profile is None
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["effective"] == "2023-01-01"
    assert " ".join(emitted["text"]["rendered"].split()) == _archived_section_wording("2022/1050")["1"]
    assert emitted["source"] is None
    assert emitted["source_locator_status"] == "canonical_document_locator"
    locator = emitted["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2022/1050/fin/main.xml"
    assert locator["artifact_digest"] == _TRANSFER_AMENDMENT_DIGEST
    assert locator["detail"]["precision"] == "document"
    assert {"structural_path", "xpath", "char_span", "byte_span", "quote_hash"}.isdisjoint(locator)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("changed_work", "section"), [
    ("2023/127", "section:4"), ("2026/87", "section:4"), ("2026/87", "section:1"),
], ids=["original", "amendment", "amendment-for-retained-section"])
def test_bound_cli_refuses_changed_source_revision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    changed_work: str,
    section: str,
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    read_source = TransparentCorpusStore._read_source_bytes

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if data is not None and sid == changed_work and lang == "fin":
            # Keep the legal text and work identity, but violate exact revision custody.
            return data + b"\n<!-- changed revision -->\n"
        return data

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    reason = (
        "missing_checked_base_origin" if changed_work == "2023/127"
        else "parent_source_terminal_unresolved:source_terminals[0]"
    )
    with pytest.raises(SystemExit) as refused:
        _run_cli(monkeypatch, "provision-state", "2023/127", "--provision", section, "--as-of", "2026-01-26", "--include-ir")
    assert refused.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "Replaying 2023/127..." not in output.err
    assert f"2023/127 {section} as of 2026-01-26" in output.err
    assert reason in output.err
    if changed_work == "2026/87":
        assert "Sources cited by replay checks: 2026/87 (unresolved)" in output.err
    (request,) = process_requests
    assert request.amendment_id == "2026/87"
    # The original check owns the original refusal downstream of the handoff.
    # A contradicted amendment read never receives the compiler profile.
    assert request.strict_profile is (FINLAND_INGESTION_V1 if changed_work == "2023/127" else None)


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_does_not_profile_other_registered_use(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    from lawvm.core import selected_legal_state_cut as core

    refused = []
    withhold = core._withheld_checked_materialization_account

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _poison_provision_state_predecessors(monkeypatch)
    _run_cli(monkeypatch, "provision-state", "2024/716", "--provision", "section:1",
             "--as-of", "2026-02-01", "--include-ir")
    output = json.loads(capsys.readouterr().out)
    assert output["provision_status"] == "materialization_unverified"
    assert output["version"] is output["selection"] is output["ir"] is output["source_locator"] is None
    assert "content_derivation" not in output
    integrity = output["materialization_integrity"]
    assert (integrity["blocking_status"], integrity["coverage_status"], integrity["value_disposition"]) == (
        "blocking", "absent", "withheld",
    )
    _assert_provision_state_commitment(output)
    assert output["hashes"]["derived_state_hash"] == "9689e787928fcbed587587abe2080b879e2cf00390af9120c3d545f8b8468cc5"
    assert output["text"] == {"available": False, "rendered": ""}
    assert refused == ["checked_main_original_capture_unavailable"]
    (request,) = process_requests
    assert request.amendment_id == "2026/100"
    assert request.strict_profile is None


@pytest.mark.usefixtures("frozen_finlex")
def test_checked_original_expiry_is_used_for_another_archived_statute() -> None:
    runtime = compile_provision_state_runtime(statute_id="217/2021")
    for query_type in ("governing", "in_force"):
        last_day = runtime.resolve(
            provision="section:3", as_of="2021-04-30", query_type=query_type,
        )
        after = runtime.resolve(
            provision="section:3", as_of="2021-05-01", query_type=query_type,
        )
        assert last_day["provision_status"] == "selected"
        assert after["provision_status"] == "expired"
        assert after["valid_until"] == "2021-04-30"
        assert after["expiry"]["source_provision"] == "section:3"
        assert after["expiry"]["source_text"] == "Asetus on voimassa 30 päivään huhtikuuta 2021."


@pytest.mark.usefixtures("frozen_finlex")
def test_same_instant_checked_replacement_withholds_legacy_original(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAWVM_ENABLE_FIXED_TERM_STATUTE_BOUNDS", "1")
    actual_replay = replay_entrypoint.replay_xml
    replays: list[ReplayResult] = []

    def observe(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = actual_replay(request=request, sinks=sinks)
        replays.append(result)
        return result

    monkeypatch.setattr(replay_entrypoint, "replay_xml", observe)
    runtime = compile_provision_state_runtime(statute_id="2021/186")
    (result,) = replays
    from lawvm.core.ir_helpers import irnode_to_text

    expiry = result.products._checked_original_fixed_term_expiry
    assert expiry is not None
    assert len(expiry.bounds) == 1
    source_expiry = expiry.bounds[0]
    assert source_expiry.effective == "2021-03-11"
    assert source_expiry.valid_until == "2021-04-30"
    assert source_expiry.expires_on == "2021-05-01"
    assert str(source_expiry.source_provision) == "section:4"
    assert source_expiry.source_version_id == "2021/186"

    assert "lukuun ottamatta Ahvenanmaan maakuntaa" in irnode_to_text(result.ir)
    for query_type in ("governing", "in_force"):
        emitted = runtime.resolve(provision="section:2", as_of="2021-04-30", query_type=query_type, include_ir=True)
        assert emitted["provision_status"] == "timeline_unverified"
        assert emitted["version"] is emitted["source"] is emitted["ir"] is None
        assert emitted["text"] == {"available": False, "rendered": ""}
        assert emitted["timeline_broken_at"] == {
            "amendment_id": "2021/194",
            "diagnostic_code": "selection.checked_same_instant_override_unverified",
        }
    before = runtime.resolve(provision="section:2", as_of="2021-03-10")
    assert before["provision_status"] == "absent"
    assert "timeline_broken_at" not in before
    sibling = runtime.resolve(provision="section:1", as_of="2021-04-30")
    assert sibling["provision_status"] == "selected" and sibling["text"]["available"]
    assert "timeline_broken_at" not in sibling
    expired = runtime.resolve(
        provision="section:1", as_of="2021-05-01", query_type="in_force"
    )
    assert expired["provision_status"] == "expired"
    assert expired["valid_until"] == "2021-04-30"
    assert expired["expires"] == "2021-05-01"
    copied = replace(runtime, title="Copy of the checked reader")
    assert copied.resolve(provision="section:1", as_of="2021-05-01")["provision_status"] == "expired"

    forged_expiry = replace(expiry, bounds=(replace(
        source_expiry, valid_until="2021-04-15", expires_on="2021-04-16",
    ),))
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        replace(runtime, checked_original_fixed_term_expiry=forged_expiry)
    with pytest.raises(TypeError, match="must retain its checked original expiry"):
        replace(runtime, _original_expiry=forged_expiry)
    from lawvm.provision_state_response import build_provision_state_response

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        build_provision_state_response(
            timelines=runtime.timelines, base=runtime.base,
            statute_id=runtime.statute_id, jurisdiction="fi",
            provision="section:1", as_of="2021-04-30",
            checked_original_fixed_term_expiry=forged_expiry,  # ty: ignore[unknown-argument]
        )
    with pytest.raises(ValueError, match="different replay base"):
        replace(runtime, base=replace(runtime.base)).resolve(
            provision="section:1", as_of="2021-04-30",
        )

    changed = runtime.resolve(provision="section:2/subsection:1", as_of="2021-04-30")
    assert changed["provision_status"] == "timeline_unverified"
    missing = runtime.resolve(provision="section:2/subsection:999", as_of="2021-04-30")
    assert missing["provision_status"] == "address_not_found"
    assert "timeline_broken_at" not in missing

    monkeypatch.setenv("LAWVM_ENABLE_TIMELINE_INTEGRITY_SURFACING", "0")
    still_withheld = runtime.resolve(provision="section:2", as_of="2021-04-30")
    assert still_withheld["provision_status"] == "timeline_unverified"

    address = next(address for address in runtime.timelines if str(address) == "section:2")
    timeline = runtime.timelines[address]
    original = next(version for version in timeline.versions if version.replay_origin is None)
    assert original.content is not None
    later_version = replace(
        original,
        effective="2021-04-28",
        content=replace(original.content, text="Later independent wording."),
    )
    later_timeline = replace(timeline, versions=(*timeline.versions, later_version))
    later_runtime = replace(runtime, timelines={**runtime.timelines, address: later_timeline})
    later = later_runtime.resolve(provision="section:2", as_of="2021-04-30")
    assert later["provision_status"] == "selected"
    assert "Later independent wording." in later["text"]["rendered"]
    assert "timeline_broken_at" not in later

    from lawvm.core.ir import LegalAddress, ProvisionTimeline
    from lawvm.core.semantic_types import IRNodeKind

    child_address = LegalAddress(path=(*address.path, ("subsection", "1")))
    child = next(node for node in original.content.children if node.kind == IRNodeKind.SUBSECTION)
    child_version = replace(later_version, content=replace(child, text="Independently selected subsection."))
    child_timeline = ProvisionTimeline(address=child_address, versions=(child_version,))
    child_runtime = replace(runtime, timelines={**runtime.timelines, child_address: child_timeline})
    later_child = child_runtime.resolve(provision="section:2/subsection:1", as_of="2021-04-30")
    assert later_child["provision_status"] == "selected"
    assert "Independently selected subsection." in later_child["text"]["rendered"]
    assert "timeline_broken_at" not in later_child

    positive = result.products
    request = positive._selected_legal_state_request
    assert request is not None and request.receiving_subject is not None
    # A content-equal verified subject from another receiving instance cannot
    # lend this request its accounting. The same cut also cannot justify a
    # ruling borrowed from the wrong legal instant.
    transferred = replace(positive, verified_parent_receiving_subject=replace(request.receiving_subject))
    moved = replace(positive, _selected_legal_state_request=replace(request, instant="2021-03-10"))
    assert _checked_base_overrides(transferred, "2021/186") == ()
    assert _checked_base_overrides(moved, "2021/186") == ()

    from lawvm.core.statute_validity import ValidityDisposition
    from lawvm.provision_state_response import FixedTermSeamOverlay

    monkeypatch.setattr(
        "lawvm.provision_state_response._fixed_term_overlay",
        lambda **_query: FixedTermSeamOverlay(
            disposition=ValidityDisposition.EXPIRED,
            diagnostic_code="",
            valid_until="2021-04-30",
            expires_on="2021-05-01",
        ),
    )
    expired = runtime.resolve(provision="section:2", as_of="2021-05-01")
    assert expired["provision_status"] == "expired"
    assert expired["expires"] == "2021-05-01"
    assert "timeline_broken_at" not in expired


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("subsection", ["introduced", "removed"])
def test_same_instant_checked_replacement_accounts_for_changed_descendant_presence(
    monkeypatch: pytest.MonkeyPatch, subsection: str,
) -> None:
    from lxml import etree

    read_source = TransparentCorpusStore._read_source_bytes

    def altered_amendment(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        raw = read_source(self, sid, lang)
        if raw is None or sid != "2021/194" or lang != "fin":
            return raw
        root = etree.fromstring(raw)
        ns = etree.QName(root).namespace
        (section,) = root.findall(f".//{{{ns}}}section[{{{ns}}}num='2 §']")
        if subsection == "introduced":
            new = etree.SubElement(section, f"{{{ns}}}subsection")
            content = etree.SubElement(new, f"{{{ns}}}content")
            etree.SubElement(content, f"{{{ns}}}p").text = "Erillinen todistajamomentti."
        else:
            (old,) = section.findall(f"{{{ns}}}subsection")
            (content,) = old.findall(f"{{{ns}}}content")
            section.replace(old, content)
        return etree.tostring(root, encoding="UTF-8", xml_declaration=True)

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", altered_amendment)
    runtime = compile_provision_state_runtime(statute_id="2021/186")
    target = "section:2/subsection:2" if subsection == "introduced" else "section:2/subsection:1"
    result = runtime.resolve(provision=target, as_of="2021-04-30")
    assert result["provision_status"] == "timeline_unverified"
    assert result["timeline_broken_at"]["amendment_id"] == "2021/194"
    assert result["text"] == {"available": False, "rendered": ""}
    assert result["version"] is None
    absent = runtime.resolve(provision="section:2/subsection:999", as_of="2021-04-30")
    assert absent["provision_status"] == "address_not_found"


def _run_cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr("sys.argv", ["lawvm", *args])
    cli_main()


def _governing_read(monkeypatch, work: str, section: str, day: str, *options: str) -> None:
    _run_cli(monkeypatch, "read", "-j", "fi", work, section, "--as-of", day, "--query-type", "governing", *options)


def _archived_section_wording(work: str) -> dict[str, str]:
    store = get_corpus_store(readonly=True)
    try:
        data = store.read_source(work)
        assert data is not None
    finally:
        store.close()
    root = ElementTree.fromstring(data)
    sections = {}
    for node in root.findall(".//{*}section"):
        number = node.findtext("{*}num")
        heading = node.findtext("{*}heading", default="")
        assert number is not None
        # Compare body wording without the list markers elided by pretty show.
        paragraphs = ["".join(p.itertext()) for p in node.iterfind(".//{*}p")]
        wording = " ".join((number, heading, *paragraphs))
        element_id = node.get("eId")
        label = element_id.removeprefix("sec_") if element_id else number.strip().removesuffix("§").strip()
        sections[label] = " ".join(wording.split())
    return sections


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("work", "as_of", "source", "sections"),
    [
        ("2022/368", "2022-12-31", "2022/368", ("1",)),
        ("2022/368", "2023-01-01", "2022/1050", ("1",)),
        ("2023/127", "2026-01-25", "2023/127", ("4",)),
        ("2023/127", "2026-01-26", "2026/87", ("3", "4")),
    ],
)
def test_checked_dated_winners_keep_archived_wording_and_source(
    monkeypatch: pytest.MonkeyPatch, work: str, as_of: str, source: str, sections: tuple[str, ...],
) -> None:
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.selected_legal_state_cut import CandidateDisposition
    from lawvm.finland.replay_products import (
        _InstalledCheckedReplaceDisagreement,
        checked_replace_source_locator_provider,
    )
    from lawvm.finland.replay_request import dated_whole_work_replay_request
    from lawvm.finland.section_keys import extract_ir_sections

    receive = replay_entrypoint._receive_installed_checked_replace_writes

    def offer_foreign_read(receiving, parent_check, source_reads):
        (read,) = source_reads
        foreign = replace(read)
        assert foreign == read and foreign is not read and foreign.value is read.value
        refused = receive(receiving, parent_check, (foreign,))
        assert isinstance(refused, _InstalledCheckedReplaceDisagreement)
        assert "consumed archived revision" in refused.detail
        return receive(receiving, parent_check, source_reads)

    if source == "2022/1050":
        monkeypatch.setattr(replay_entrypoint, "_receive_installed_checked_replace_writes", offer_foreign_read)
    request = dated_whole_work_replay_request(parent_id=work, as_of=as_of)
    result = replay_entrypoint.replay_xml(request=request)
    checked = replay_entrypoint._receive_checked_dated_whole_work(result, request=request)
    assert checked is not None
    assert checked.context is result.ctx
    assert any(read.owned_bytes == result.ctx.base_xml_bytes for read in checked.original.reads)
    history = checked.request.receiving_subject
    assert history is not None
    expected_wording = _archived_section_wording(source)
    body = extract_ir_sections(checked.selection.value.body)
    locate = checked_replace_source_locator_provider(result.products, result.source_read_results)
    for number in sections:
        key = f"section:{number}"
        (locus,) = (row for row in checked.selection.cut.loci if str(row.address) == key)
        (winner,) = (row for row in locus.candidates if row.disposition is CandidateDisposition.ELIGIBLE_SELECTED)
        (output,) = (
            row for row in history.compiled.finish_bundle.produced_version_population.rows
            if row.output_key.key_root == winner.output_occurrence_id
        )
        assert output.address == locus.address and output.final_version.content == body[key]
        assert " ".join(irnode_to_text(body[key]).split()) == expected_wording[number]
        if source != work:
            assert output.final_version.effective == as_of
            assert locate is not None
            locator = locate(locus.address, output.final_version)
            assert locator is not None
            assert locator.document_uri == f"finlex://sd/{source}/fin/main.xml"
            assert locator.detail["precision"] == "document"
            assert locator.byte_span is None and locator.char_span is None
            assert locator.artifact_digest == (_TRANSFER_AMENDMENT_DIGEST if source == "2022/1050" else _AMENDMENT_DIGEST)


@pytest.mark.usefixtures("frozen_finlex")
def test_checked_dated_receiver_rejects_crossed_equal_cuts_and_changed_inputs() -> None:
    from lawvm.core.selected_legal_state_cut import (
        CandidateDisposition,
        _check_selected_legal_state_admitted,
        _cut_root,
    )
    from lawvm.finland.replay_request import dated_whole_work_replay_request

    request = dated_whole_work_replay_request(parent_id="2022/368", as_of="2023-01-01")
    first, second = (replay_entrypoint.replay_xml(request=request) for _ in range(2))
    receive = replay_entrypoint._receive_checked_dated_whole_work
    for current, other in ((first, second), (second, first)):
        retained = receive(current, request=request)
        foreign = receive(other, request=request)
        assert retained is not None and foreign is not None
        assert retained.request.history is not foreign.request.history
        assert retained.selection is not foreign.selection
        assert retained.selection.cut.cut_root == foreign.selection.cut.cut_root
        assert _check_selected_legal_state_admitted(retained.request, foreign.selection) == ()
        crossed = replace(current, products=replace(current.products, selected_legal_state=foreign.selection))
        assert receive(crossed, request=request) is None

    checked = receive(first, request=request)
    assert checked is not None
    changed_original = replace(first.ctx, base_xml_bytes=first.ctx.base_xml_bytes + b"\n<!-- changed revision -->")
    assert receive(replace(first, ctx=changed_original), request=request) is None
    cut = checked.selection.cut
    loci = tuple(
        replace(row, candidates=tuple(
            candidate for candidate in row.candidates
            if candidate.disposition is not CandidateDisposition.ELIGIBLE_SELECTED
        )) if str(row.address) == "section:1" else row
        for row in cut.loci
    )
    bad_cut = replace(cut, loci=loci, cut_root=_cut_root(
        request_root=cut.request_root, base_value_root=cut.base_value_root,
        loci=loci, active_influence_roots=cut.active_influence_roots,
    ))
    missing = replace(checked.selection, cut=bad_cut)
    assert "locus_decision" in _check_selected_legal_state_admitted(checked.request, missing)
    offered = replace(first, products=replace(first.products, selected_legal_state=missing))
    assert receive(offered, request=request) is None


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("day", "source", "amount", "effective"),
    [("2022-12-31", "2022/368", "0,50", "2022-06-01"), ("2023-01-01", "2022/1050", "1,50", "2023-01-01")],
)
def test_checked_permanent_section_projects_stock_show_attempt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], day: str,
    source: str, amount: str, effective: str,
) -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.selected_legal_state_cut import (
        CandidateDisposition,
        CheckedBaseLegalState,
        CheckedPermanentMaterializationRefusal,
        _account_checked_permanent_cut,
        _verify_checked_permanent_section_account,
    )
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionProjection,
        _project_checked_permanent_section,
    )

    work = "2022/368"
    address = LegalAddress(path=(("section", "1"),))
    expected = _archived_section_wording(source)["1"]
    observed: list[CheckedPermanentSectionProjection] = []
    replay = show.replay_xml

    def capture(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        checked = _project_checked_permanent_section(result, request=request, address=address)
        assert isinstance(checked, CheckedPermanentSectionProjection)
        assert checked.read.selection is result.products.selected_legal_state
        assert result.products.materialization_coverage is None
        observed.append(checked)
        return result

    def forbid_legacy(*args, **kwargs):
        pytest.fail("the checked section projection ran the legacy selector")

    monkeypatch.setattr(show, "replay_xml", capture)
    monkeypatch.setattr(provision_state, "compile_provision_state_runtime", forbid_legacy)
    monkeypatch.setattr("lawvm.core.temporal_scheduler.materialize_temporal_write_windows", forbid_legacy)
    monkeypatch.setattr("lawvm.core.timeline._materialize_pit_ex_captured", forbid_legacy)
    monkeypatch.setattr("lawvm.core.timeline._original_timeline_raw_query_population", forbid_legacy)
    _run_cli(monkeypatch, "show", work, "--as-of", day)
    out = capsys.readouterr()
    assert out.err == ""
    show_section = out.out.split("\n1 §\n", 1)[1].split("\n2 §\n", 1)[0]
    show_wording = "1 § " + " ".join(re.sub(r"(?m)^  \d+ momentti\n", "", show_section).split())
    (projection,) = observed
    assert " ".join(irnode_to_text(projection.section).split()) == show_wording == expected
    assert f"{amount} euroa" in expected
    (winner,) = (
        row for locus in projection.read.selection.cut.loci if locus.address == address
        for row in locus.candidates if row.disposition is CandidateDisposition.ELIGIBLE_SELECTED
    )
    assert projection.output.output_key.key_root == winner.output_occurrence_id
    assert projection.output.final_version.effective == effective
    read = projection.read
    candidate = _account_checked_permanent_cut(read.request, read.selection)
    verified = _verify_checked_permanent_section_account(
        read.request, read.selection, address=address, output=projection.output,
        section=projection.section, candidate=candidate,
    )
    assert type(read.request.base) is CheckedBaseLegalState
    assert read.selection.cut.base_value_root == read.request.base.value.value_root
    assert {str(row.address) for row in read.selection.cut.loci} == {
        "/heading", "section:1", "section:1/subsection:1", "section:2", "section:2/subsection:1",
    }
    assert len(read.selection.relations.relations) == (0 if source == work else 1)
    assert verified.selection.version is projection.output.final_version
    assert verified.value_disposition == "equal_no_substitution"
    certificate = verified.account.certificate
    assert certificate is not None
    assert certificate.selected_address_count == (4 if source == work else 3)
    wrong_account = replace(verified.account, certificate=replace(certificate, selected_address_count=5))
    with pytest.raises(CheckedPermanentMaterializationRefusal, match="checked_permanent_materialization_account"):
        _verify_checked_permanent_section_account(
            read.request, read.selection, address=address, output=projection.output,
            section=projection.section, candidate=replace(candidate, account=wrong_account),
        )
    assert projection.locator.document_uri == f"finlex://sd/{source}/fin/main.xml"
    if source != work:
        assert projection.locator.artifact_digest == _TRANSFER_AMENDMENT_DIGEST
        assert projection.locator.detail["precision"] == "document"
        assert {"structural_path", "xpath", "char_span", "byte_span", "quote_hash"}.isdisjoint(
            projection.locator.to_dict()
        )


def _assert_provision_state_commitment(payload):
    # Independently encode the 0.4 preimage from the received response.
    preimage = {key: payload[key] for key in (
        "schema", "provision_status", "jurisdiction", "statute_id", "query",
        "resolved_address",
    )}
    preimage["version"] = payload.get("version")
    preimage["lineage"] = None if payload["resolved_address"] is None else {key: payload["lineage"][key] for key in (
        "lineage_status", "address_chain", "migration_event_count_considered",
    )}
    text = payload.get("text")
    preimage["content_hash"] = sha256(text["rendered"].encode()).hexdigest() if text and text["available"] else ""
    assert payload["hashes"]["content_hash"] == preimage["content_hash"]
    for key in ("expiry", "timeline_broken_at", "timeline_integrity", "materialization_integrity"):
        if key in payload:
            preimage[key] = payload[key]
    encoded = json.dumps(preimage, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    assert sha256(encoded).hexdigest() == payload["hashes"]["derived_state_hash"]


def _assert_structured_commitment(payload):
    preimage = json.dumps(payload["ir"], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    assert sha256(preimage).hexdigest() == payload["hashes"]["structured_content_hash"]


def _poison_provision_state_predecessors(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid(name: str):
        def fail(*args, **kwargs):
            pytest.fail(f"checked read fell through to the predecessor entry point {name}")

        return fail

    monkeypatch.setattr(provision_state, "compile_provision_state_runtime", forbid("compile_provision_state_runtime"))
    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", forbid("_compile_provision_state_runtime"))
    monkeypatch.setattr(
        "lawvm.core.temporal_scheduler.materialize_temporal_write_windows",
        forbid("materialize_temporal_write_windows"),
    )
    monkeypatch.setattr("lawvm.core.timeline._materialize_pit_ex_captured", forbid("_materialize_pit_ex_captured"))
    monkeypatch.setattr(
        "lawvm.core.timeline._original_timeline_raw_query_population",
        forbid("_original_timeline_raw_query_population"),
    )
    monkeypatch.setattr("lawvm.provision_state_response.select_active_version_ex", forbid("select_active_version_ex"))
    monkeypatch.setattr(
        "lawvm.provision_state_response._materialized_payload_version",
        forbid("_materialized_payload_version"),
    )
    monkeypatch.setattr("lawvm.provision_state_response.materialize_pit_ex", forbid("materialize_pit_ex"))
    monkeypatch.setattr(
        "lawvm.provision_state_response.resolve_address_for_query",
        forbid("resolve_address_for_query"),
    )


@pytest.mark.usefixtures("frozen_finlex")
def test_ordinary_checked_profile_does_not_authorize_unprofiled_replay(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    with pytest.raises(SystemExit) as refused:
        _run_cli(monkeypatch, "replay", "2023/127", "--as-of", "2026-01-26", "--json")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "parent_source_terminal_unresolved:source_terminals[0]" in emitted.err
    assert "Sources cited by replay checks: 2026/87 (unresolved)" in emitted.err
    (request,) = process_requests
    assert request.amendment_id == "2026/87" and request.replay_mode == "legal_pit"
    assert request.strict_profile is None


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_profile_does_not_replace_an_explicit_override(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    replay = replay_entrypoint.replay_xml

    def override(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        assert request._ordinary_dated_section_read is not None
        return replay(request=replace(request, strict_profile=FINLAND_DATED_WHOLE_WORK_SHOW_V1), sinks=sinks)

    monkeypatch.setattr(replay_entrypoint, "replay_xml", override)
    _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-26")
    (request,) = process_requests
    assert request.strict_profile is FINLAND_DATED_WHOLE_WORK_SHOW_V1
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "materialization_unverified"
    assert emitted["version"] is emitted["selection"] is emitted["source_locator"] is None


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("foreign", ["attempt", "cut", "history", "output"])
def test_bound_cli_withholds_cross_attempt_value_evidence(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], foreign: str,
) -> None:
    from lawvm.core.timeline_occurrence import TimelineProducedVersionRow
    from lawvm.finland import checked_permanent_section_read as sections

    _poison_provision_state_predecessors(monkeypatch)
    replay = replay_entrypoint.replay_xml
    winner = sections._checked_section_winner
    foreign_outputs: tuple[TimelineProducedVersionRow, ...] = ()
    offered: list[TimelineProducedVersionRow] = []

    def crosswire(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        nonlocal foreign_outputs
        intent = request._ordinary_dated_section_read
        assert intent is not None
        current = replay(request=request, sinks=sinks)
        other = replay(request=replace(request, _ordinary_dated_section_read=replace(intent)), sinks=sinks)
        current_cut, other_cut = current.products.selected_legal_state, other.products.selected_legal_state
        assert current_cut is not None and current_cut.cut is not None and other_cut is not None
        assert other_cut.cut is not None and current_cut.cut.cut_root == other_cut.cut.cut_root
        assert current_cut is not other_cut
        if foreign == "attempt":
            return other
        if foreign == "cut":
            return replace(current, products=replace(current.products, selected_legal_state=other_cut))
        other_history = other.products.verified_parent_receiving_subject
        assert other_history is not None and other_history is not current.products.verified_parent_receiving_subject
        if foreign == "history":
            return replace(current, products=replace(current.products, verified_parent_receiving_subject=other_history))
        foreign_outputs = other_history.compiled.finish_bundle.produced_version_population.rows
        return current

    def offer_other_output(loci, outputs, body):
        section, local = winner(loci, outputs, body)
        (output,) = (row for row in foreign_outputs if row.output_key == local.output_key)
        assert output is not local
        offered.append(output)
        return section, output

    if foreign == "output":
        monkeypatch.setattr(sections, "_checked_section_winner", offer_other_output)

    monkeypatch.setattr(replay_entrypoint, "replay_xml", crosswire)
    _run_cli(monkeypatch, "provision-state", "2023/127", "--provision", "section:4", "--as-of", "2026-01-26", "--include-ir")
    captured = capsys.readouterr()
    assert "Replaying 2023/127..." not in captured.err
    payload = json.loads(captured.out)
    if foreign == "output":
        assert len(offered) == 1
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["selection"] is payload["source_locator"] is payload["ir"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert payload["materialization_integrity"]["value_disposition"] == "withheld"
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("section", "day", "status"), [
    ("section:4", "2023-01-30", "absent"),
    ("section:99", "2026-01-26", "address_not_found"),
    ("section:1", "2026-01-25", "selected"),
    ("section:1", "2026-01-27", "selected"),
])
def test_bound_cli_positive_cut_excludes_unqualified_requests(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], section: str, day: str, status: str,
) -> None:
    def forbid_positive_read(**kwargs):
        pytest.fail("a request outside the reviewed positive section scope entered the checked route")

    monkeypatch.setattr(provision_state, "_ordinary_checked_section_response", forbid_positive_read)
    _dated_section(monkeypatch, "2023/127", section, day)
    assert json.loads(capsys.readouterr().out)["provision_status"] == status


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("day", "source", "amount", "effective", "enacted", "occurrence", "commitment"), [
    ("2022-12-31", "2022/368", "0,50", "2022-06-01", "2022-05-23",
     "sha256:ad4860ba07042990c24e45b13cddde9620019358cdb668d2992a886565d880b8",
     "c4e5b812db7ff395deb2f01e15f213be546c38874404cb47d96aba69140e5a78"),
    ("2023-01-01", "2022/1050", "1,50", "2023-01-01", "",
     "sha256:299ded6ee385f0001b2ee94bc3f4d8572b6fa8614366b103b08672a7b26e3f60",
     "b1bd035698773fb6f485dea6acedd8587aade2954b10cc6d06e86cd11714daaf"),
])
@pytest.mark.parametrize("surface", ["provision-state", "read"])
def test_stock_permanent_section_uses_checked_account(
    monkeypatch, capsys, day, source, amount, effective, enacted, occurrence, commitment, surface,
):
    from lawvm.core import selected_legal_state_cut as core

    _poison_provision_state_predecessors(monkeypatch)
    verify = core._verify_checked_permanent_section_account
    winners = []

    def observe(*args, **kwargs):
        result = verify(*args, **kwargs)
        output = kwargs["output"]
        assert result.selection.version is output.final_version
        winners.append(output.output_key.key_root)
        return result

    monkeypatch.setattr(core, "_verify_checked_permanent_section_account", observe)
    if surface == "read":
        def forbid_ordinary_admission(*args):
            pytest.fail("stock read consulted the ordinary dated admission family")

        monkeypatch.setattr(
            "lawvm.finland.replay_request._OrdinaryDatedSectionRead.covers", forbid_ordinary_admission,
        )
        _governing_read(monkeypatch, "2022/368", "section:1", day, "--json")
    else:
        _dated_section(monkeypatch, "2022/368", "section:1", day)
    payload = json.loads(capsys.readouterr().out)
    assert winners == [occurrence]
    assert payload["provision_status"] == "selected"
    assert payload["spec_version"] == "0.4"
    assert payload["query"]["provision"] == "section:1"
    assert payload["version"] == {
        "effective": effective, "enacted": enacted, "expires": "", "variant_kind": "permanent",
        "applicability": [], "content_state": "live",
    }
    wording = " ".join(payload["text"]["rendered"].split())
    assert wording == _archived_section_wording(source)["1"]
    assert f"{amount} euroa" in wording
    integrity = payload["materialization_integrity"]
    assert (integrity["blocking_status"], integrity["coverage_status"], integrity["value_disposition"]) == (
        "clean", "present", "equal_no_substitution",
    )
    assert integrity["blocking_causes"] == integrity["required_dimensions"] == integrity["ambiguous_addresses"] == []
    locator = payload["source_locator"]
    assert locator["document_uri"] == f"finlex://sd/{source}/fin/main.xml"
    if source == "2022/1050":
        assert locator["artifact_digest"] == _TRANSFER_AMENDMENT_DIGEST
        assert locator["detail"]["precision"] == "document"
        assert {"structural_path", "xpath", "char_span", "byte_span", "quote_hash"}.isdisjoint(locator)
    else:
        assert locator["detail"]["precision"] == "document_plus_resolved_target_legal_address"
        assert locator["artifact_digest"] == _ALLOWANCE_ORIGINAL_DIGEST
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == commitment
    if surface == "read":
        _governing_read(monkeypatch, "2022/368", "section:1", day)
        human = capsys.readouterr().out
        assert f"(governing @ {day})" in human
        assert wording in " ".join(human.split())
        assert winners == [occurrence, occurrence]


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("foreign_cut", [False, True], ids=["missing-source-reads", "foreign-equal-root-cut"])
def test_governing_read_withholds_unverified_materialization(monkeypatch, capsys, foreign_cut):
    from lawvm.core import selected_legal_state_cut as core

    _poison_provision_state_predecessors(monkeypatch)
    replay = replay_entrypoint.replay_xml
    withhold = core._withheld_checked_materialization_account
    refusals = []

    def corrupt(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None):
        intent = request._stock_section_read
        assert intent is not None
        assert request._ordinary_dated_section_read is None and not request._ordinary_cli_bound_amendment_policy
        current = replay(request=request, sinks=sinks)
        if not foreign_cut:
            assert current.run_account is not None and current.source_read_results
            return replace(current, source_read_results=(), run_account=replace(current.run_account, source_read_results=()))
        donor = replay(request=replace(request, _stock_section_read=replace(intent)))
        assert donor.products._checked_dated_cut_custody is not current.products._checked_dated_cut_custody
        selected, foreign = current.products.selected_legal_state, donor.products.selected_legal_state
        assert type(selected) is core.MaterializationCompleted and type(foreign) is core.MaterializationCompleted
        assert selected.cut is not foreign.cut and selected.cut.cut_root == foreign.cut.cut_root
        products = copy(current.products)
        products.selected_legal_state = replace(selected, cut=foreign.cut)
        return replace(current, products=products)

    def observe_refusal(**kwargs):
        refusals.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    monkeypatch.setattr(replay_entrypoint, "replay_xml", corrupt)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _governing_read(monkeypatch, "2022/368", "section:1", "2023-01-01", "--json", "--include-ir")
    payload = json.loads(capsys.readouterr().out)
    expected_reason = "checked_dated_cut_unavailable" if foreign_cut else "checked_replace_partition_custody_unavailable"
    assert refusals == [expected_reason]
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["text"] == {"rendered": "", "available": False}
    assert payload["version"] is payload["selection"] is payload["source_locator"] is payload["ir"] is None
    integrity = payload["materialization_integrity"]
    assert (integrity["blocking_status"], integrity["coverage_status"], integrity["value_disposition"]) == (
        "blocking", "absent", "withheld",
    )
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
def test_governing_read_passes_bound_fixed_term_to_compatibility(monkeypatch, capsys):
    from lawvm.finland.checked_permanent_section_read import (
        OutsidePermanentSectionProfile,
        _BoundOutsidePermanentSectionProfile,
    )

    respond = provision_state._checked_permanent_section_response
    compile_runtime = provision_state._compile_provision_state_runtime
    decisions, requests = [], []

    def observe_scope(**kwargs):
        decision = respond(**kwargs)
        assert isinstance(decision, _BoundOutsidePermanentSectionProfile)
        assert decision.reason is OutsidePermanentSectionProfile.FIXED_TERM_ORIGINAL
        assert decision.read is kwargs["read"]
        decisions.append(decision)
        return decision

    def observe_runtime(request, **kwargs):
        requests.append(request)
        return compile_runtime(request, **kwargs)

    monkeypatch.setattr(provision_state, "_checked_permanent_section_response", observe_scope)
    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", observe_runtime)
    _governing_read(monkeypatch, "2021/186", "section:1", "2021-04-14", "--json")
    (decision,), (request,) = decisions, requests
    assert request.transparent_family_expected_binding is decision.binding
    assert not request._ordinary_cli_bound_amendment_policy and request._ordinary_repeal_read is None
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == "selected"
    assert " ".join(payload["text"]["rendered"].split()) == _archived_section_wording("2021/186")["1"]


@pytest.mark.parametrize(("work", "section", "day", "options"), [
    pytest.param("2022/368", "section:1", "2023-01-01", (), id="default"),
    pytest.param("2022/368", "section:1", "2023-01-01", ("--query-type", "in_force"), id="in-force"),
    pytest.param("2022/368", "section:1", "2023-01-01", ("--query-type", "governing", "--territory", "FI-01"), id="territory"),
    pytest.param("2022/368", "§1:1", "2023-01-01", ("--query-type", "governing"), id="nested"),
    pytest.param("2023/127", "section:2", "2023-02-01", ("--query-type", "governing"), id="conditioned-exact"),
    pytest.param("2023/127", "section:4", "2026-01-26", ("--query-type", "governing"), id="whole-work-policy"),
    pytest.param("2016/607", "section:2", "2021-01-01", ("--query-type", "governing"), id="repeal-policy"),
    pytest.param("2021/186", "section:1", "2021-04-15", ("--query-type", "governing"), id="fixed-term-exact"),
])
def test_read_leaves_excluded_selectors_on_compatibility(monkeypatch, work, section, day, options):
    class CompatibilityReached(Exception):
        pass

    def compile_runtime(request, **kwargs):
        assert request.parent_id == work
        assert not request._ordinary_cli_bound_amendment_policy and request._ordinary_repeal_read is None
        assert request.transparent_family_expected_binding is None
        raise CompatibilityReached

    def forbid_checked_read(**kwargs):
        pytest.fail("an excluded selector entered checked dispatch")

    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", compile_runtime)
    monkeypatch.setattr(provision_state, "_checked_permanent_section_response", forbid_checked_read)
    monkeypatch.setattr(provision_state, "_ordinary_checked_section_response", forbid_checked_read)
    with pytest.raises(CompatibilityReached):
        _run_cli(monkeypatch, "read", "-j", "fi", work, section, "--as-of", day, "--json", *options)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("surface", ["provision-state", "read"])
def test_stock_permanent_section_transfers_to_another_archived_enactment(monkeypatch, capsys, surface):
    _poison_provision_state_predecessors(monkeypatch)
    if surface == "read":
        _governing_read(monkeypatch, "2022/948", "section:2", "2026-01-01", "--json")
    else:
        _dated_section(monkeypatch, "2022/948", "section:2", "2026-01-01")
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == "selected"
    assert payload["materialization_integrity"]["value_disposition"] == "equal_no_substitution"
    assert payload["version"]["effective"] == "2026-01-01"
    assert payload["version"]["variant_kind"] == "permanent"
    wording = " ".join(payload["text"]["rendered"].split())
    assert wording == _archived_section_wording("2025/1279")["2"]
    assert wording != _archived_section_wording("2022/948")["2"]
    locator = payload["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2025/1279/fin/main.xml"
    with closing(get_corpus_store(readonly=True)) as archive:
        amendment = archive.read_source("2025/1279")
    assert amendment is not None
    assert locator["artifact_digest"] == sha256(amendment).hexdigest()
    assert locator["detail"]["precision"] == "document"
    assert {"structural_path", "xpath", "char_span", "byte_span", "quote_hash"}.isdisjoint(locator)
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == "ac34af18024097165105ff614335a4b630c8ef80b6673d0a14d5ac3b6caac525"


@pytest.mark.usefixtures("frozen_finlex")
def test_stock_permanent_section_uses_exact_original_commencement(monkeypatch, capsys):
    from lawvm.finland import replay_product_assembly as assembly
    from lawvm.tools.certificate_bundle import check_seam_row_state_payload

    select_cut = assembly._evaluate_transparent_family_selected_state_admitted
    capture_original = assembly._farchive_original_source_capture
    replay = replay_entrypoint._attempt_checked_dated_replay
    attempts = []
    captures = []

    def observe_original(**kwargs):
        population = capture_original(**kwargs)
        assert population is not None
        (original,) = (
            row for query in population.queries for row in query.reads
            if row.locator == "finlex://sd/2022/368/fin/main.xml"
        )
        captures.append(original)
        return population

    def observe(*, request):
        attempts.append(request)
        return replay(request=request)

    def require_outside_before_cut(evaluation, *, instant, **kwargs):
        assert instant != "2022-05-31", "pre-commencement attempt required a positive cut"
        return select_cut(evaluation, instant=instant, **kwargs)

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", observe)
    with monkeypatch.context() as before:
        before.setattr(assembly, "_evaluate_transparent_family_selected_state_admitted", require_outside_before_cut)
        before.setattr(assembly, "_farchive_original_source_capture", observe_original)
        _run_cli(before, "provision-state", "2022/368", "--provision", "section:1",
                 "--as-of", "2022-05-31", "--include-ir")
    absent = json.loads(capsys.readouterr().out)
    assert [attempt.as_of for attempt in attempts] == ["2022-05-31"]
    assert absent["provision_status"] == "absent"
    assert absent["resolved_address"]["text"] == "section:1"
    assert absent["selection"] is absent["source"] is absent["version"] is absent["ir"] is None
    (original,) = captures
    assert original.owned_bytes is not None
    locator = absent["source_locator"]
    assert absent["source_locator_status"] == "canonical_document_locator"
    assert locator["document_uri"] == original.locator == "finlex://sd/2022/368/fin/main.xml"
    assert locator["artifact_digest"] == sha256(original.owned_bytes).hexdigest() == _ALLOWANCE_ORIGINAL_DIGEST
    assert locator["artifact_digest_algorithm"] == "sha256"
    assert locator["artifact_kind"] == "base_statute_xml"
    assert locator["normalization_policy"] == "finlex_statute_document_locator.v1"
    assert locator["detail"] == {"precision": "document", "hash_role": "excluded_from_derived_state_hash"}
    assert {"structural_path", "xpath", "char_span", "byte_span", "target_address_authority"}.isdisjoint(locator)
    assert absent["text"] == {"available": False, "rendered": ""}
    assert "materialization_integrity" not in absent
    _assert_provision_state_commitment(absent)
    assert absent["hashes"]["derived_state_hash"] == "f02b2120f83f9354d8faaba15fabcd19945fabc224b971e07ab1d83ddf32a606"
    check_seam_row_state_payload(absent)

    _dated_section(monkeypatch, "2022/368", "section:1", "2022-06-01")
    selected = json.loads(capsys.readouterr().out)
    assert selected["provision_status"] == "selected"
    assert " ".join(selected["text"]["rendered"].split()) == _archived_section_wording("2022/368")["1"]
    assert selected["source_locator"]["document_uri"] == "finlex://sd/2022/368/fin/main.xml"
    assert selected["source_locator"]["artifact_digest"] == _ALLOWANCE_ORIGINAL_DIGEST
    assert selected["source_locator"]["detail"]["precision"] == "document_plus_resolved_target_legal_address"
    _assert_provision_state_commitment(selected)
    assert selected["hashes"]["derived_state_hash"] == "265317844c2d55b5bae2374174387fcc850d417bd6218ecca6e23bd3a96dd679"


@pytest.mark.usefixtures("frozen_finlex")
def test_stock_pre_commencement_absence_requires_the_original_address(monkeypatch, capsys):
    """A direct section the checked original does not establish keeps its own answer."""
    replay = replay_entrypoint._attempt_checked_dated_replay
    attempts = []
    compile_runtime = provision_state._compile_provision_state_runtime
    compatibility = []

    def observe(*, request):
        attempts.append(request)
        return replay(request=request)

    def observe_compatibility(request, **kwargs):
        compatibility.append(request)
        return compile_runtime(request, **kwargs)

    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", observe_compatibility)
    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", observe)
    _dated_section(monkeypatch, "2022/368", "section:99", "2022-05-31")
    payload = json.loads(capsys.readouterr().out)
    # The commencement bound is proved, but the checked original has no such
    # section, so absence for this address is not established here.
    assert [attempt.as_of for attempt in attempts] == ["2022-05-31"]
    (compatibility_request,) = compatibility
    assert compatibility_request.transparent_family_expected_binding.content_digest == _ALLOWANCE_ORIGINAL_DIGEST
    assert payload["provision_status"] == "address_not_found"
    assert payload["resolved_address"] is payload["selection"] is None
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == "db300d69070a0f660662f8cecbd2844234e75bdbf5085f7f0cb1451a1c0aa01f"


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("fault", (
    "stale-attempt", "other-date", "other-address", "false-unknown", "lost-result", "lost-custody",
    "other-read-sharing-custody", "substituted-compatibility", "same-origin-base", "commencement",
    "base-origin", "content_digest", "work_id", "revision_id", "assembly_profile_id",
))
def test_stock_commencement_absence_refuses_foreign_evidence(monkeypatch, capsys, fault):
    """Substitute the producer's returned result after real original admission."""
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.core.address_closed_legal_state import (
        AddressClosedClosureProduced,
        AddressClosedForestInput,
        AttachmentCompleteness,
        close_address_closed_legal_state,
    )
    from lawvm.finland import checked_permanent_section_read as checked_read
    from lawvm.finland.checked_permanent_section_read import (
        OutsidePermanentSectionProfile,
        _BoundOutsidePermanentSectionProfile,
        _CheckedOriginalCommencementAbsence,
    )
    from lawvm.tools.certificate_bundle import check_seam_row_state_payload

    read_checked = checked_read._read_checked_permanent_section
    withhold = core._withheld_checked_materialization_account
    refused = []
    attempts = []
    donor = None
    section, day = "section:1", "2022-05-31"
    donor_query = {
        "stale-attempt": (section, day), "other-date": (section, "2022-05-30"),
        "other-address": ("section:2", day), "false-unknown": (section, day),
    }.get(fault)
    if fault == "false-unknown":
        section = "section:99"

    def query(provision, instant):
        _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", provision,
                 "--as-of", instant, "--include-ir")
        return json.loads(capsys.readouterr().out)

    def observe_refusal(**kwargs):
        assert type(kwargs["refusal"]) is checked_read.CheckedPermanentSectionUnavailable
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    def wrong_base(base):
        value = base.value
        assert value.title is not None
        if fault == "false-unknown":
            body = replace(value.body, children=tuple(
                replace(node, label="99") if node.label == "1" else node for node in value.body.children
            ))
            title = value.title
        else:
            body, title = value.body, replace(value.title, text="Substituted test title")
        closed = close_address_closed_legal_state(AddressClosedForestInput(
            scope=value.scope, work_reference=value.state.work_reference,
            expression_reference=value.state.expression_reference, body=body, title=title,
            attachments=value.attachments, attachment_completeness=AttachmentCompleteness.COMPLETE, documentary=(),
        ))
        assert type(closed) is AddressClosedClosureProduced
        assert closed.value.value_root != value.value_root
        return replace(base, value=closed.value)  # Keep the asserted origin, change the closed value.

    def alter(intent):
        nonlocal donor
        attempts.append(intent)
        if fault == "other-read-sharing-custody":
            other = copy(intent)
            assert other is not intent and other._pre_commencement is intent._pre_commencement
            return read_checked(other)
        decision = read_checked(intent)
        if donor_query is not None and donor is None:
            assert type(decision) is _CheckedOriginalCommencementAbsence
            donor = decision
            return decision
        if fault == "false-unknown":
            assert type(decision) is _BoundOutsidePermanentSectionProfile
            assert decision.reason is OutsidePermanentSectionProfile.ORIGINAL_ADDRESS_NOT_ESTABLISHED
            assert donor is not None
            return replace(donor, read=intent, binding=decision.binding, base=wrong_base(donor.base))
        assert type(decision) is _CheckedOriginalCommencementAbsence
        if donor is not None:
            assert donor.binding == decision.binding and donor.base.value.value_root == decision.base.value.value_root
            if fault == "stale-attempt":
                return donor
            return replace(donor, read=intent, binding=decision.binding)
        if fault == "lost-result":
            return None
        if fault == "lost-custody":
            intent._pre_commencement.decision = None
            return decision
        if fault == "substituted-compatibility":
            return _BoundOutsidePermanentSectionProfile(
                reason=OutsidePermanentSectionProfile.ORIGINAL_ADDRESS_NOT_ESTABLISHED, binding=decision.binding,
                read=intent,
            )
        if fault == "same-origin-base":
            return replace(decision, base=wrong_base(decision.base))
        if fault == "commencement":
            return replace(decision, commencement="2022-06-02")
        if fault == "base-origin":
            return replace(decision, base=replace(decision.base, origin_root="0" * 16))
        return replace(decision, binding=replace(decision.binding, **{fault: "foreign"}))

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(checked_read, "_read_checked_permanent_section", alter)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    if donor_query is not None:
        assert query(*donor_query)["provision_status"] == "absent"
    payload = query(section, day)
    assert [(str(intent.address), intent.instant) for intent in attempts] == (
        [donor_query, (section, day)] if donor_query is not None else [(section, day)]
    )
    assert refused == ["checked_commencement_absence_evidence_unavailable"]
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["resolved_address"] is payload["version"] is payload["selection"] is payload["ir"] is None
    assert payload["source_locator"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert payload["materialization_integrity"]["value_disposition"] == "withheld"
    _assert_provision_state_commitment(payload)
    check_seam_row_state_payload(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("premise", ("missing", "foreign", "mismatched", "missing-original", "wrong-wave"))
def test_stock_commencement_proof_failure_withholds_before_selection(monkeypatch, capsys, premise):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import replay_product_assembly as assembly

    evaluate = assembly.evaluate_transparent_direct_section_family_assembly
    withhold = core._withheld_checked_materialization_account
    refused = []

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    def alter(**kwargs):
        actual = evaluate(**kwargs)
        if premise == "foreign":
            capture = kwargs["replay_source"]
            population = capture.population
            assert population is not None
            foreign_population = replace(population, queries=tuple(
                replace(query, reads=tuple(replace(row) for row in query.reads)) for query in population.queries
            ))
            foreign = evaluate(**(kwargs | {"replay_source": replace(capture, population=foreign_population)}))
            assert foreign.checked_origin is not None and actual.checked_origin is not None
            assert foreign.checked_origin.origin_root == actual.checked_origin.origin_root
            return foreign
        if premise == "missing-original":
            return replace(actual, original_source_absence=None)
        if premise == "wrong-wave":
            planned = actual.planned_genesis_origin
            assert planned is not None
            (wave,) = planned.waves
            return replace(actual, planned_genesis_origin=replace(planned, waves=(replace(wave, instant="2022-06-02"),)))
        return replace(actual, checked_commencement=None if premise == "missing" else "2022-06-02")

    def forbid_cut(*args, **kwargs):
        pytest.fail("original proof failure must withhold before trying a cut")

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(assembly, "evaluate_transparent_direct_section_family_assembly", alter)
    monkeypatch.setattr(assembly, "_evaluate_transparent_family_selected_state_admitted", forbid_cut)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", "section:1",
             "--as-of", "2022-05-31", "--include-ir")
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["ir"] is payload["selection"] is payload["source_locator"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert refused == [{
        "foreign": "checked_main_original_capture_unavailable",
        "missing-original": "checked_main_original_unavailable",
    }.get(premise, "checked_original_commencement_unavailable")]
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("work", "day", "route"), [
    ("2022/368", "2022-05-31", "IN_FAMILY"),
    ("2002/1248", "2005-01-01", "OUTSIDE_FAMILY"),
])
@pytest.mark.parametrize("field", ("content_digest", "revision_id", "parser_freeze_policy_id", "capture"))
def test_stock_early_exits_require_current_source_binding(monkeypatch, capsys, work, day, route, field):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import replay_product_assembly as assembly

    evaluate = assembly.evaluate_transparent_direct_section_family_assembly
    withhold = core._withheld_checked_materialization_account
    refused = []

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    def alter(**kwargs):
        actual = evaluate(**kwargs)
        assert actual.route.name == route and actual.binding == kwargs["require_profiles"]
        if field == "capture":
            foreign = replace(kwargs["replay_source"])
            result = evaluate(**(kwargs | {"replay_source": foreign}))
            assert result == actual and result._replay_source is foreign
            return result
        values = {"content_digest": "0" * 64, "revision_id": "rev:foreign:equal-bytes", "parser_freeze_policy_id": "foreign"}
        return replace(actual, binding=replace(actual.binding, **{field: values[field]}))

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(assembly, "evaluate_transparent_direct_section_family_assembly", alter)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _run_cli(monkeypatch, "provision-state", work, "--provision", "section:1", "--as-of", day, "--include-ir")
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["ir"] is payload["selection"] is payload["source_locator"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert "content_derivation" not in payload
    assert refused == ["checked_main_original_capture_unavailable" if field == "capture" else
                       f"binding_profile_or_revision_mismatch: {field}"]
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("donor_section", "donor_day", "donor_status"), [
    ("1", "2021-04-16", "selected"), ("2", "2021-04-14", "timeline_unverified"),
], ids=["other-date", "other-address"])
def test_stock_compatibility_refuses_borrowed_authorization(
    monkeypatch, capsys, donor_section, donor_day, donor_status,
):
    # The qualified 2021-04-15 read answers from its own checked attempt now, so this
    # guard lives on a still compatibility-served arm: the fixed-term original on its
    # adjacent in-term dates.
    work, section, day = "2021/186", "1", "2021-04-14"
    from lawvm.core.ir import LegalAddress
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland.checked_permanent_section_read import (
        OutsidePermanentSectionProfile,
        _BoundOutsidePermanentSectionProfile,
    )

    respond = provision_state._checked_permanent_section_response
    decisions: list[_BoundOutsidePermanentSectionProfile] = []

    def capture(**kwargs):
        decision = respond(**kwargs)
        assert isinstance(decision, _BoundOutsidePermanentSectionProfile)
        assert decision.reason is OutsidePermanentSectionProfile.FIXED_TERM_ORIGINAL
        decisions.append(decision)
        # Substitute only after the current attempt also established its own authorization.
        return decisions[0]

    def query(section, day):
        _run_cli(monkeypatch, "provision-state", work, "--provision", f"section:{section}",
                 "--as-of", day, "--include-ir")
        return json.loads(capsys.readouterr().out)

    served = query(section, day)
    assert served["provision_status"] == "selected" and served["text"]["available"]

    monkeypatch.setattr(provision_state, "_checked_permanent_section_response", capture)
    assert query(donor_section, donor_day)["provision_status"] == donor_status

    withhold = core._withheld_checked_materialization_account
    refused = []

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _poison_provision_state_predecessors(monkeypatch)
    payload = query(section, day)
    donor, current = decisions
    assert donor.binding == current.binding
    assert donor.read is not current.read
    assert donor.read.work_id == current.read.work_id == work
    assert donor.read.instant == donor_day and donor.read.address == LegalAddress(path=(("section", donor_section),))
    assert current.read.instant == day and current.read.address == LegalAddress(path=(("section", section),))
    assert payload["query"]["as_of"] == day and payload["query"]["provision"] == f"section:{section}"
    assert refused == ["checked_compatibility_request_binding_unavailable"]
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["text"] == {"available": False, "rendered": ""}
    assert payload["version"] is payload["selection"] is payload["ir"] is payload["source_locator"] is None
    assert "content_derivation" not in payload
    integrity = payload["materialization_integrity"]
    assert (integrity["blocking_status"], integrity["coverage_status"], integrity["value_disposition"]) == (
        "blocking", "absent", "withheld",
    )
    _assert_provision_state_commitment(payload)


_FIXED_TERM_ORIGINAL = "2b2d7c6dccad582c7532a2a5af2529601d150456e2a216714dd8e06a6d933958"
_FIXED_TERM_AMENDMENT = "4d07eeb203510c57edf10ed99d432cad8c56bc1d9bfb68f9f0c668b09fd09b13"
_FIXED_TERM_CLI = ("provision-state", "2021/186", "--provision", "section:1", "--as-of", "2021-04-15")


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("ir_flags", [(), ("--include-ir",)], ids=["text", "ir"])
def test_dated_fixed_term_retains_original_after_checked_replacements(
    monkeypatch, capsys, process_requests, ir_flags,
):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole
    from lawvm.core.timeline_results import TimelineParentCheckedCompositionRelation
    from lawvm.finland.section_keys import extract_ir_sections

    replay = replay_entrypoint._attempt_checked_dated_replay
    verify = core._verify_checked_permanent_section_account
    attempts = []
    verified = []

    def capture(*, request):
        result = replay(request=request)
        attempts.append(result)
        return result

    def observe(request, outcome, **kwargs):
        accepted = verify(request, outcome, **kwargs)
        verified.append((request, outcome, kwargs["output"], accepted.selection.version))
        return accepted

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", capture)
    monkeypatch.setattr(core, "_verify_checked_permanent_section_account", observe)
    _run_cli(monkeypatch, *_FIXED_TERM_CLI, *ir_flags)
    captured = capsys.readouterr()
    assert captured.err == "Replaying 2021/186...\n"
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "selected"
    assert payload["version"]["effective"] == "2021-03-11"
    assert payload["version"]["enacted"] == "2021-03-05"
    assert payload["text"]["rendered"] == _archived_section_wording("2021/186")["1"]

    locator = payload["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2021/186/fin/main.xml"
    assert locator["artifact_kind"] == "base_statute_xml"
    assert locator["artifact_digest"] == _FIXED_TERM_ORIGINAL
    assert locator["detail"]["source_xml_eid"] == "sec_1"
    assert locator["byte_span"] == [3874, 4300] and locator["char_span"] == [3851, 4266]
    with closing(get_corpus_store(readonly=True)) as store:
        original = store.read_locator(locator["document_uri"])
        amendment = store.read_locator("finlex://sd/2021/194/fin/main.xml")
        assert original == store.read_source("2021/186") and amendment == store.read_source("2021/194")
    assert original is not None and sha256(original).hexdigest() == _FIXED_TERM_ORIGINAL
    assert amendment is not None and sha256(amendment).hexdigest() == _FIXED_TERM_AMENDMENT
    assert ElementTree.fromstring(original[3874:4300]).get("eId") == "sec_1"
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == "890c325b82632cfc9ed194f487b5cdc44cbc09702afd58fd689895254fa4ee1b"
    assert payload["hashes"]["structured_content_hash"] == "6195f58b5163a39520f64bd7d9d9fec9f01f40590274596839bf5e88e8c10dd1"
    assert payload["lineage"]["fingerprint"] == "98f531adf8cb1a3606382eb33f36ff39e9020aaedb054e566d16daf37e53e653"
    if ir_flags:
        _assert_structured_commitment(payload)
    else:
        assert "ir" not in payload

    (attempt,) = attempts
    (process_request,) = process_requests
    assert process_request.amendment_id == "2021/194" and process_request.strict_profile is None
    ((request, outcome, retained, version),) = verified
    products = attempt.products
    assert request is products._selected_legal_state_request and outcome is products.selected_legal_state
    receiving = products.verified_parent_receiving_subject
    assert receiving is not None and receiving is request.receiving_subject and receiving.compiled is request.history
    assert outcome.cut.base_value_root == "sha256:ad5041d71f2f8e8cad10207b451684a0dff695c3119d57ffc24b504e14a67c71"
    expiry = products._checked_original_fixed_term_expiry
    custody = products._checked_dated_cut_custody
    assert custody is not None and expiry is not None and expiry is custody.original_fixed_term_expiry
    (bound,) = expiry.bounds
    assert (bound.effective, bound.valid_until) == ("2021-03-11", "2021-04-30")
    assert retained.output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
    assert retained.output_key.key_root == "sha256:0217a82f07f11d392169dbff11a5fb4b65b4b1f3d349311394d801bc8df8d23e"
    assert retained.final_version is version
    outputs = receiving.compiled.finish_bundle.produced_version_population.rows
    assert any(row is retained for row in outputs)

    writes = products._installed_checked_replace_writes
    assert isinstance(writes, tuple) and len(writes) == 2
    (read,) = attempt.source_read_results
    history = receiving.compiled.history_input
    assert isinstance(history, TimelineParentCheckedCompositionRelation)
    assert history.expected_population.expected_population_root == (
        "sha256:f20892fdf5b2aabf6fb46015188fbe41a1eb2c48c67540fc68a38bb503cf4ed0"
    )
    (wave,) = history.composition.waves
    assert {id(write.terminal) for write in writes} == {id(terminal) for terminal in wave.account.member_terminals}
    body = extract_ir_sections(outcome.value.body)
    wording = _archived_section_wording("2021/194")
    for number, write in zip(("2", "3"), sorted(writes, key=lambda row: str(row.output.address)), strict=True):
        assert write.source_read is read
        assert write.source_occurrence.source_revision_id == f"sha256:{_FIXED_TERM_AMENDMENT}"
        assert write.terminal.transition_instant == "2021-03-11"
        assert str(write.output.address) == f"section:{number}"
        assert any(row is write.output for row in outputs)
        assert " ".join(irnode_to_text(body[f"section:{number}"]).split()) == wording[number]


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("fault", "reason"), [
    ("missing-history", "checked_dated_cut_unavailable"),
    ("foreign-history", "checked_dated_cut_unavailable"),
    ("missing-write", "checked_replace_write_population_unavailable"),
    ("missing-validity", "checked_fixed_term_validity_unavailable"),
    ("invalid-validity", "checked_fixed_term_validity_unavailable"),
])
def test_dated_fixed_term_withholds_incomplete_or_foreign_proof(monkeypatch, capsys, fault, reason):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import replay_product_assembly as assembly

    replay = replay_entrypoint._attempt_checked_dated_replay
    evaluate = assembly.evaluate_transparent_direct_section_family_assembly
    withhold = core._withheld_checked_materialization_account
    refusals = []

    def alter_replay(*, request):
        result = replay(request=request)
        assert result is not None and type(result.products.selected_legal_state) is core.MaterializationCompleted
        if fault == "missing-write":
            writes = result.products._installed_checked_replace_writes
            assert isinstance(writes, tuple) and len(writes) == 2
            result.products._installed_checked_replace_writes = writes[:1]
            return result
        foreign = None
        if fault == "foreign-history":
            donor = replay(request=replace(request, _ordinary_dated_section_read=replace(request._ordinary_dated_section_read)))
            assert donor is not None
            foreign = donor.products.verified_parent_receiving_subject
            own = result.products.verified_parent_receiving_subject
            assert own is not None and foreign is not None and foreign is not own
            assert foreign.compiled.input_account.account_root == own.compiled.input_account.account_root
        return replace(result, products=replace(result.products, verified_parent_receiving_subject=foreign))

    def alter_validity(**kwargs):
        result = evaluate(**kwargs)
        valid = result.checked_original_fixed_term_expiry
        assert valid is not None
        (bound,) = valid.bounds
        # Put the query beyond the forged end while keeping the original section live.
        changed = replace(bound, valid_until="2021-04-14", expires_on="2021-04-15")
        return replace(result, checked_original_fixed_term_expiry=(
            None if fault == "missing-validity" else replace(valid, bounds=(changed,))
        ))

    def observe_refusal(**kwargs):
        refusals.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    _poison_provision_state_predecessors(monkeypatch)
    if fault.endswith("validity"):
        monkeypatch.setattr(assembly, "evaluate_transparent_direct_section_family_assembly", alter_validity)
    else:
        monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", alter_replay)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _run_cli(monkeypatch, *_FIXED_TERM_CLI, "--include-ir")
    assert refusals == [reason]
    _assert_fixed_term_withheld(capsys.readouterr())


def _assert_fixed_term_withheld(captured):
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["ir"] is payload["source_locator"] is payload["selection"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert payload["materialization_integrity"]["coverage_status"] == "absent"
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("fault", "reason"), [
    ("2021/186", "checked_dated_cut_unavailable"),
    ("2021/194", "checked_fixed_term_amendment_revision_unavailable"),
    ("original-pin", "checked_fixed_term_original_revision_unavailable"),
], ids=["original-bytes", "amendment-bytes", "original-pin"])
def test_dated_fixed_term_withholds_changed_source_revision(monkeypatch, capsys, fault, reason):
    from farchive import Farchive

    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import checked_permanent_section_read as receiver
    from lawvm.finland.archive_store import statute_url

    read_source = Farchive.get
    locator = statute_url(fault) if fault != "original-pin" else None
    withhold = core._withheld_checked_materialization_account
    changed = []
    refusals = []

    def read_changed(self, url):
        data = read_source(self, url)
        if data is not None and url == locator:
            changed.append(url)
            # The source meaning is unchanged; only the raw revision has moved.
            return data + b"\n<!-- changed revision -->\n"
        return data

    def observe_refusal(**kwargs):
        refusals.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    _poison_provision_state_predecessors(monkeypatch)
    if locator is None:
        # The changed original bytes are refused upstream. Perturb the expected
        # revision as a separate fault to reach the pin check with a completed cut.
        monkeypatch.setattr(receiver, "_FIXED_TERM_ORIGINAL_DIGEST", "0" * 64)
    else:
        monkeypatch.setattr(Farchive, "get", read_changed)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _run_cli(monkeypatch, *_FIXED_TERM_CLI, "--include-ir")
    assert locator is None or changed
    assert refusals == [reason]
    _assert_fixed_term_withheld(capsys.readouterr())


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("work", "section", "day", "status", "commitment"), [
    ("2021/186", "1", "2021-04-14", "selected", "671c1f084bd1b6e25519c41d4ad9b286e3322a38def8f761d4b6ecef06888ca1"),
    ("2021/186", "1", "2022-06-01", "expired", "5ec39eaad373d5bf85cfd16aa4e738dff815a750fae9b44869b1d4831a571230"),
])
def test_stock_keeps_owned_fixed_term_answers(monkeypatch, capsys, work, section, day, status, commitment):
    compile_runtime = provision_state._compile_provision_state_runtime
    bindings = []

    def observe(request, **kwargs):
        bindings.append(request.transparent_family_expected_binding)
        return compile_runtime(request, **kwargs)

    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", observe)
    _dated_section(monkeypatch, work, f"section:{section}", day)
    payload = json.loads(capsys.readouterr().out)
    (binding,) = bindings
    assert binding is not None and binding.work_id == work
    assert payload["provision_status"] == status
    if status == "selected":
        assert " ".join(payload["text"]["rendered"].split()) == _archived_section_wording(work)[section]
    else:
        assert payload["valid_until"] == "2021-04-30" and payload["expires"] == "2021-05-01"
        assert payload["expiry"]["rule_id"] == "fi.checked_original_fixed_date_expiry.v1"
        assert payload["expiry"]["source_text"] == "Asetus on voimassa 30 päivään huhtikuuta 2021."
        assert payload["text"] == {"available": False, "rendered": ""}
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == commitment


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("section", "extra", "commitment"), [
    ("99", (), "496e6dbcf2181041356c7b6eb769423806f349dc13e71ffd65ad794ea7498bbe"),
    ("99", ("--include-ir",), "496e6dbcf2181041356c7b6eb769423806f349dc13e71ffd65ad794ea7498bbe"),
    ("3", (), "63e5cdcbeed9875c5f0e44f32380cfde631d2f3ffd1c02109dd488e29df4d30c"),
    ("3", ("--include-ir",), "63e5cdcbeed9875c5f0e44f32380cfde631d2f3ffd1c02109dd488e29df4d30c"),
], ids=["miss", "miss-with-ir-request", "nearby-hints", "nearby-hints-with-ir-request"])
def test_stock_checked_address_miss_needs_one_attempt(monkeypatch, capsys, section, extra, commitment):
    replay = replay_entrypoint._attempt_checked_dated_replay
    attempts = []

    def observe(*, request):
        attempts.append(request)
        return replay(request=request)

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", observe)
    _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", f"section:{section}",
             "--as-of", "2023-01-01", *extra)
    output = capsys.readouterr()
    payload = json.loads(output.out)
    (attempt,) = attempts
    assert attempt.mode == "legal_pit" and attempt.as_of == "2023-01-01"
    assert payload["provision_status"] == "address_not_found"
    assert payload["resolved_address"] is payload["selection"] is payload["source_locator"] is None
    assert payload["source_locator_status"] == "unavailable_unresolved_provision"
    assert payload["address_candidates"] == []
    assert payload["lineage"]["migration_event_count_considered"] == 0
    assert payload["lineage"]["address_chain"] == []
    assert {"version", "text", "ir", "timeline_integrity"}.isdisjoint(payload)
    assert payload["materialization_integrity"] == {
        "projection_schema": "lawvm.materialization_integrity_projection.v1",
        "blocking_status": "clean", "coverage_status": "present", "value_disposition": "no_value",
        "blocking_causes": [], "required_dimensions": [], "ambiguous_addresses": [],
        "selector_binding": {
            "statute_id": "statute_id", "as_of": "query.as_of", "query_type": "query.query_type", "territory": "query.territory",
        },
    }
    if section == "3":
        diagnostic = payload["diagnostic"]
        assert diagnostic["code"] == "LAWVM_PROVISION_ADDRESS_NOT_FOUND"
        assert diagnostic["suggestion_status"] == "non_authoritative_query_help_only"
        assert [row["text"] for row in diagnostic["nearby_address_candidates"]] == [
            "section:2", "section:2/subsection:1", "section:1", "section:1/subsection:1",
        ]
        assert "note: --provision 'section:3' was not found" in output.err
        assert "help: nearest materialized addresses include: section:2" in output.err
    else:
        assert "diagnostic" not in payload and output.err == ""
    _assert_provision_state_commitment(payload)
    assert payload["hashes"]["derived_state_hash"] == commitment


def _assert_unresolved_checked_miss(payload):
    from lawvm.tools.certificate_bundle import check_seam_row_state_payload

    assert payload["resolved_address"] is payload["selection"] is payload["source_locator"] is None
    assert payload["source_locator_status"] == "unavailable_unresolved_provision"
    assert payload["lineage"]["lineage_status"] == "unresolved_address"
    assert payload["address_candidates"] == []
    assert {"address_match", "diagnostic", "content_derivation"}.isdisjoint(payload)
    assert payload.get("version") is payload.get("ir") is None
    _assert_provision_state_commitment(payload)
    check_seam_row_state_payload(payload)


def _assert_unresolved_checked_miss_refusal(payload):
    _assert_unresolved_checked_miss(payload)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["ir"] is None
    assert payload["text"] == {"rendered": "", "available": False}
    integrity = payload["materialization_integrity"]
    assert integrity["blocking_status"] == "blocking" and integrity["coverage_status"] == "absent"
    assert integrity["value_disposition"] == "withheld"
    assert integrity["blocking_causes"] == [{
        "rule_id": "materialization_missing_coverage_certificate", "scope_kind": "missing_coverage_certificate",
        "address": None,
    }]


def _with_checked_miss_window(current: ReplayResult, *, target: str | None, start: str, end: str) -> ReplayResult:
    from lawvm.core.effect_lifecycle import legal_address_wire
    from lawvm.core.ir import LegalAddress
    from lawvm.core.phase_result import Finding
    from lawvm.timeline_integrity import DISJOINT_INSERT_KIND

    assert current.run_account is not None
    address = None if target is None else LegalAddress(path=(("section", target),))
    findings = (*current.findings, Finding(
        kind=DISJOINT_INSERT_KIND, role="observation", stage="apply", source_statute="2022/1050",
        detail={
            "target_address": legal_address_wire(address), "incoming_effective": start, "incoming_expires": end,
            "occupant_source_statute": "2022/368", "occupant_effective": end, "rule_id": "temporally_disjoint_twin_insert",
        },
    ))
    return replace(current, findings=findings, run_account=replace(current.run_account, findings=findings))


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("target", "start", "end", "bad_count", "status"), [
    ("99", "2022-12-01", "2023-02-01", False, "timeline_unverified"),
    ("99", "2022-12-01", "2023-02-01", True, "materialization_unverified"),
    ("99", "2024-01-01", "2024-02-01", False, "address_not_found"),
    ("99", "2024-01-01", "2024-02-01", True, "materialization_unverified"),
    ("2", "2022-12-01", "2023-02-01", False, "address_not_found"),
    (None, "2022-12-01", "2023-02-01", False, "timeline_unverified"),
], ids=["active-verified", "active-failed", "future-verified", "future-failed", "disjoint", "unknown-target"])
def test_stock_checked_address_miss_window_scope(monkeypatch, capsys, target, start, end, bad_count, status):
    from lawvm.core import selected_legal_state_cut as core

    replay = replay_entrypoint._attempt_checked_dated_replay
    account = core._account_checked_permanent_cut
    verify = core._verify_checked_permanent_cut_account
    attempts = []
    checks = []

    def with_window(*, request):
        attempts.append(request)
        current = replay(request=request)
        assert current is not None
        return _with_checked_miss_window(current, target=target, start=start, end=end)

    def wrong_count(request, outcome):
        candidate = account(request, outcome)
        certificate = candidate.account.certificate
        assert certificate is not None
        wrong = replace(certificate, selected_address_count=certificate.selected_address_count + 1)
        return replace(candidate, account=replace(candidate.account, certificate=wrong))

    def observe_check(request, outcome, *, candidate):
        try:
            result = verify(request, outcome, candidate=candidate)
        except core.CheckedPermanentMaterializationRefusal as refusal:
            checks.append(str(refusal))
            raise
        assert not candidate.account.is_degraded and candidate.account.certificate is not None
        checks.append(candidate.account.certificate.selected_address_count)
        return result

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", with_window)
    monkeypatch.setattr(core, "_verify_checked_permanent_cut_account", observe_check)
    if bad_count:
        monkeypatch.setattr(core, "_account_checked_permanent_cut", wrong_count)
    _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", "section:99", "--as-of", "2023-01-01", "--include-ir")
    (attempt,) = attempts
    assert attempt.mode == "legal_pit" and attempt.as_of == "2023-01-01"
    assert checks == (["checked_permanent_materialization_account"] if bad_count else [3])
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == status
    if bad_count:
        _assert_unresolved_checked_miss_refusal(payload)
    else:
        _assert_unresolved_checked_miss(payload)
        assert {"version", "text", "ir"}.isdisjoint(payload)
        integrity = payload["materialization_integrity"]
        assert (integrity["blocking_status"], integrity["coverage_status"], integrity["value_disposition"]) == (
            "clean", "present", "no_value",
        )
        assert integrity["blocking_causes"] == []

    if start == "2024-01-01" or target == "2":
        assert {"timeline_broken_at", "timeline_integrity"}.isdisjoint(payload)
        if not bad_count:
            assert payload["hashes"]["derived_state_hash"] == "496e6dbcf2181041356c7b6eb769423806f349dc13e71ffd65ad794ea7498bbe"
        return

    marker = {"amendment_id": "2022/1050", "diagnostic_code": "TEMPORAL.WINDOW_UNMATERIALIZED"}
    row = {
        **marker, "scope": "window", "target_unit_kind": "section", "target_section": target or "",
        "target_chapter": "", "effective": start, "reason": "temporally_disjoint_twin_insert",
        "window": {
            "start": start, "end": end, "bounds": "start_inclusive_end_exclusive", "source_statute": "2022/1050",
            "occupant_source_statute": "2022/368", "occupant_effective": end, "rule_id": "temporally_disjoint_twin_insert",
        },
    }
    assert payload["timeline_broken_at"] == marker
    expected_integrity = {"timeline_status": "timeline_broken", "blocking": True, "broken_at": row, "breaks": [row]}
    if not bad_count:
        expected_integrity["resolution_status"] = "address_not_found"
    assert payload["timeline_integrity"] == expected_integrity


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("donor_section", "donor_day"), [
    ("99", "2023-01-01"), ("3", "2023-01-01"), ("99", "2022-12-31"),
], ids=["equal-selectors", "other-address", "other-date"])
def test_stock_checked_address_miss_refuses_donor_attempt(monkeypatch, capsys, donor_section, donor_day):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import checked_permanent_section_read as read

    receive = read._read_checked_permanent_section
    attempts = []
    refusals = []
    withhold = core._withheld_checked_materialization_account

    def capture(intent):
        miss = receive(intent)
        assert type(miss) is read._CheckedPermanentSectionMiss
        attempts.append(miss)
        return attempts[0]

    def observe_refusal(**kwargs):
        refusals.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(read, "_read_checked_permanent_section", capture)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    replay = replay_entrypoint._attempt_checked_dated_replay

    def with_donor_window(*, request):
        current = replay(request=request)
        assert current is not None
        return _with_checked_miss_window(current, target=donor_section, start="2022-12-01", end="2023-02-01")

    with monkeypatch.context() as m:
        m.setattr(replay_entrypoint, "_attempt_checked_dated_replay", with_donor_window)
        _dated_section(monkeypatch, "2022/368", f"section:{donor_section}", donor_day)
    donor_payload = json.loads(capsys.readouterr().out)
    assert donor_payload["provision_status"] == "timeline_unverified"
    assert donor_payload["timeline_integrity"]["blocking"] is True
    _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", "section:99", "--as-of", "2023-01-01", "--include-ir")
    payload = json.loads(capsys.readouterr().out)
    donor, current = attempts
    assert donor.custody.stock_source_binding == current.custody.stock_source_binding
    assert donor.custody.stock_section_read is not current.custody.stock_section_read
    assert refusals == ["checked_permanent_miss_request_binding_unavailable"]
    assert payload["query"]["as_of"] == "2023-01-01" and payload["query"]["provision"] == "section:99"
    _assert_unresolved_checked_miss_refusal(payload)
    assert {"timeline_broken_at", "timeline_integrity"}.isdisjoint(payload)


@pytest.mark.usefixtures("frozen_finlex")
def test_stock_fixed_term_exit_requires_its_owned_expiry(monkeypatch, capsys):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.finland import replay_product_assembly as assembly

    evaluate = assembly.evaluate_transparent_direct_section_family_assembly
    withhold = core._withheld_checked_materialization_account
    refused = []

    def without_owned_expiry(**kwargs):
        actual = evaluate(**kwargs)
        assert actual.checked_original_fixed_term_expiry is not None
        return replace(actual, checked_original_fixed_term_expiry=None)

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    _poison_provision_state_predecessors(monkeypatch)
    monkeypatch.setattr(assembly, "evaluate_transparent_direct_section_family_assembly", without_owned_expiry)
    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)
    _run_cli(monkeypatch, "provision-state", "2021/186", "--provision", "section:1",
             "--as-of", "2021-04-14", "--include-ir")
    payload = json.loads(capsys.readouterr().out)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["ir"] is payload["source_locator"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert refused == ["checked_original_fixed_term_scope_unavailable"]
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
def test_stock_permanent_section_withholds_unverified_materialization(monkeypatch, capsys):
    from lawvm.core import selected_legal_state_cut as core
    from lawvm.core.address_closed_legal_state import (
        AddressClosedClosureProduced,
        AddressClosedForestInput,
        AttachmentCompleteness,
        LegalTitleText,
        close_address_closed_legal_state,
    )
    from lawvm.core.ir import IRNode, LegalAddress
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.tree_ops import with_children
    from lawvm.core.timeline_results import TimelineIssue
    from lawvm.finland import checked_permanent_section_read as read
    from lawvm.finland.replay_request import dated_whole_work_replay_request

    _poison_provision_state_predecessors(monkeypatch)
    request = dated_whole_work_replay_request(parent_id="2022/368", as_of="2023-01-01")
    first, second = (replay_entrypoint._attempt_checked_dated_replay(request=request) for _ in range(2))
    assert first is not None and second is not None
    outcome, foreign = first.products.selected_legal_state, second.products.selected_legal_state
    assert type(outcome) is core.MaterializationCompleted and type(foreign) is core.MaterializationCompleted
    assert outcome.cut is not foreign.cut and outcome.cut.cut_root == foreign.cut.cut_root
    custody = first.products._checked_dated_cut_custody
    assert custody is not None

    refused = []
    withhold = core._withheld_checked_materialization_account

    def observe_refusal(**kwargs):
        refused.append(str(kwargs["refusal"]))
        return withhold(**kwargs)

    monkeypatch.setattr(core, "_withheld_checked_materialization_account", observe_refusal)

    replay = replay_entrypoint.replay_xml

    def assert_withheld(reason: str, section: str = "1") -> None:
        _run_cli(monkeypatch, "provision-state", "2022/368", "--provision", f"section:{section}",
                 "--as-of", "2023-01-01", "--include-ir")
        payload = json.loads(capsys.readouterr().out)
        assert payload["provision_status"] == "materialization_unverified"
        assert payload["version"] is payload["ir"] is payload["selection"] is payload["source_locator"] is None
        assert refused.pop() == reason
        assert payload["text"] == {"rendered": "", "available": False}
        assert "content_derivation" not in payload
        integrity = payload["materialization_integrity"]
        assert integrity["value_disposition"] == "withheld"
        assert integrity["blocking_status"] == "blocking" and integrity["coverage_status"] == "absent"
        assert integrity["blocking_causes"] == [{
            "rule_id": "materialization_missing_coverage_certificate", "scope_kind": "missing_coverage_certificate",
            "address": None,
        }]
        _assert_provision_state_commitment(payload)

    crossed = replace(outcome, cut=foreign.cut)
    products = copy(first.products)
    products.selected_legal_state = crossed
    crossed_replay = replace(first, products=products)
    monkeypatch.setattr(replay_entrypoint, "replay_xml", lambda **kw: crossed_replay)
    assert_withheld("checked_dated_cut_unavailable")
    monkeypatch.setattr(replay_entrypoint, "replay_xml", lambda **kw: first)
    assert_withheld("checked_permanent_read_custody_unavailable")

    # Simulate defects on the same-attempt side of the custody check. Hashes
    # are coherent and the target winner is untouched; the Core relation must refuse.
    cut = outcome.cut
    omitted = core.selected_legal_state_cut(
        request_root=cut.request_root, base_value_root=cut.base_value_root,
        active_influence_roots=cut.active_influence_roots,
        loci=tuple(row for row in cut.loci if str(row.address) != "section:2"),
    )
    relations = outcome.relations
    (mask,) = relations.relations
    altered = (replace(mask, kind=core.SnapshotRelationKind.CONFLICT_WITHHELD),)
    bad_relation = replace(relations, relations=altered, relation_root=core._relation_root(
        selected_loci=relations.selected_loci, relations=altered,
    ))
    value = outcome.value
    wrong_forest = close_address_closed_legal_state(AddressClosedForestInput(
        work_reference=value.state.work_reference, expression_reference=value.state.expression_reference,
        scope=value.scope, title=LegalTitleText(text="Different title, identical body"),
        body=value.body, attachments=value.attachments, attachment_completeness=AttachmentCompleteness.COMPLETE,
        documentary=(),
    ))
    assert type(wrong_forest) is AddressClosedClosureProduced
    assert wrong_forest.value.body == value.body
    assert wrong_forest.value.value_root != value.value_root
    def assert_replay_withheld(changed, failed_check, *, section="1", refusal: str | None = None):
        def tamper(**kwargs):
            current = replay(**kwargs)
            products = copy(current.products)
            products.selected_legal_state = changed
            current_custody = products._checked_dated_cut_custody
            assert current_custody is not None
            products._checked_dated_cut_custody = replace(current_custody, outcome=changed)
            return replace(current, products=products)

        with monkeypatch.context() as m:
            m.setattr(replay_entrypoint, "replay_xml", tamper)
            assert_withheld(refusal or f"checked_permanent_cut: {failed_check}", section)

    assert_replay_withheld(replace(outcome, cut=omitted), "locus_population")
    assert_replay_withheld(replace(outcome, cut=omitted), "locus_population", section="99")
    assert_replay_withheld(replace(outcome, relations=bad_relation), "relations")

    # The checked forest can contain a suffix even without an exact cut locus
    # or a dedicated timeline. Re-close the altered forest rather than supply a
    # broken checksum as the distinction.
    assert value.title is not None
    nested = IRNode(kind=IRNodeKind.CHAPTER, label="19", children=(IRNode(kind=IRNodeKind.SECTION, label="99"),))
    forest_with_match = close_address_closed_legal_state(AddressClosedForestInput(
        work_reference=value.state.work_reference, expression_reference=value.state.expression_reference,
        scope=value.scope, title=value.title, body=with_children(value.body, (*value.body.children, nested)),
        attachments=value.attachments, attachment_completeness=AttachmentCompleteness.COMPLETE, documentary=(),
    ))
    assert type(forest_with_match) is AddressClosedClosureProduced
    assert_replay_withheld(replace(outcome, value=forest_with_match.value), "", section="99",
                          refusal="checked_permanent_miss_address_in_forest")

    def with_ambiguous_suffixes(**kwargs):
        from types import MappingProxyType

        current = replay(**kwargs)
        subject = current.products.verified_parent_receiving_subject
        assert subject is not None
        snapshot = dict(subject.serving_timelines)
        template = snapshot[LegalAddress(path=(("section", "1"),))]
        for chapter in ("19", "20"):
            address = LegalAddress(path=(("chapter", chapter), ("section", "99")))
            snapshot[address] = replace(template, address=address)
        object.__setattr__(subject, "serving_timelines", MappingProxyType(snapshot))
        return current

    with monkeypatch.context() as m:
        m.setattr(replay_entrypoint, "replay_xml", with_ambiguous_suffixes)
        assert_withheld("checked_permanent_miss_address_in_timelines", section="99")

    def with_missing_source_read(**kwargs):
        current = replay(**kwargs)
        assert current.run_account is not None and current.source_read_results
        return replace(current, source_read_results=(), run_account=replace(current.run_account, source_read_results=()))

    with monkeypatch.context() as m:
        m.setattr(replay_entrypoint, "replay_xml", with_missing_source_read)
        assert_withheld("checked_replace_partition_custody_unavailable", section="99")

    def with_foreign_exit_binding(field, **kwargs):
        current = replay(**kwargs)
        products = copy(current.products)
        current_custody = products._checked_dated_cut_custody
        assert current_custody is not None and current_custody.stock_source_binding is not None
        binding = replace(current_custody.stock_source_binding, **{field: "foreign:equal-bytes"})
        products._checked_dated_cut_custody = replace(current_custody, stock_source_binding=binding)
        return replace(current, products=products)

    for field in ("revision_id", "assembly_profile_id"):
        with monkeypatch.context() as m:
            m.setattr(replay_entrypoint, "replay_xml", lambda field=field, **kw: with_foreign_exit_binding(field, **kw))
            assert_withheld(f"binding_profile_or_revision_mismatch: {field}", section="99")

    # Raw fold attribution differs from failure of the actual assembly relation.
    diagnostic = TimelineIssue(kind="temporal_event_not_matched", message="synthetic unbound attribution")
    assert diagnostic.blocking

    def with_fold_diagnostic(**kwargs):
        current = replay(**kwargs)
        current_custody = current.products._checked_dated_cut_custody
        assert current_custody is not None
        history = current_custody.request.history
        assert type(history) is core.VerifiedTimelineCompilation
        object.__setattr__(history, "issues", (*history.issues, diagnostic))
        return current

    with monkeypatch.context() as m:
        m.setattr(replay_entrypoint, "replay_xml", with_fold_diagnostic)
        _dated_section(monkeypatch, "2022/368", "section:1", "2023-01-01")
        honest = json.loads(capsys.readouterr().out)
        assert honest["provision_status"] == "selected"
        _assert_provision_state_commitment(honest)
        assert honest["hashes"]["derived_state_hash"] == "b1bd035698773fb6f485dea6acedd8587aade2954b10cc6d06e86cd11714daaf"
    assert_replay_withheld(replace(outcome, value=wrong_forest.value), "value_root")

    monkeypatch.setattr(replay_entrypoint, "replay_xml", replay)
    project = read._project_checked_permanent_section
    with monkeypatch.context() as m:
        def wrong_occurrence(*args, **kwargs):
            projection = project(*args, **kwargs)
            assert type(projection) is read.CheckedPermanentSectionProjection
            history = projection.read.request.history
            assert type(history) is core.VerifiedTimelineCompilation
            (base_output,) = (
                row for row in history.finish_bundle.produced_version_population.rows
                if row.address == kwargs["address"] and row is not projection.output
            )
            return replace(projection, output=base_output)

        m.setattr(read, "_project_checked_permanent_section", wrong_occurrence)
        assert_withheld("checked_permanent_target_occurrence")

    produce = core._account_checked_permanent_cut

    def wrong_account(*args, **kwargs):
        candidate = produce(*args, **kwargs)
        certificate = candidate.account.certificate
        assert certificate is not None
        return replace(candidate, account=replace(candidate.account, certificate=replace(
            certificate, selected_address_count=certificate.selected_address_count + 1,
        )))

    monkeypatch.setattr(core, "_account_checked_permanent_cut", wrong_account)
    assert_withheld("checked_permanent_materialization_account")
    assert_withheld("checked_permanent_materialization_account", section="99")


@pytest.mark.usefixtures("frozen_finlex")
def test_checked_permanent_section_distinguishes_custody_failure_from_temporary_profile(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.selected_legal_state_cut import MaterializationCompleted
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionProjection,
        CheckedPermanentSectionUnavailable,
        OutsidePermanentSectionProfile,
        _project_checked_permanent_section,
    )
    from lawvm.finland.replay_request import dated_whole_work_replay_request

    request = dated_whole_work_replay_request(parent_id="2022/368", as_of="2023-01-01")
    address = LegalAddress(path=(("section", "1"),))
    with closing(get_corpus_store(readonly=True)) as archive:
        first, second = (
            replay_entrypoint.replay_xml(request=replace(request, corpus=archive)) for _ in range(2)
        )
        temporary_request = dated_whole_work_replay_request(parent_id="2024/482", as_of="2026-12-31")
        temporary = replay_entrypoint.replay_xml(request=replace(temporary_request, corpus=archive))
    selection = first.products.selected_legal_state
    foreign = second.products.selected_legal_state
    assert isinstance(selection, MaterializationCompleted) and isinstance(foreign, MaterializationCompleted)
    assert selection.cut is not foreign.cut and selection.cut.cut_root == foreign.cut.cut_root
    crossed = copy(first.products)
    crossed.selected_legal_state = replace(selection, cut=foreign.cut)
    with pytest.raises(CheckedPermanentSectionUnavailable, match="checked_dated_cut_unavailable"):
        _project_checked_permanent_section(replace(first, products=crossed), request=request, address=address)

    writes = first.products._installed_checked_replace_writes
    assert isinstance(writes, tuple)
    (write,) = writes
    foreign_read = replace(write.source_read)
    assert foreign_read == write.source_read and foreign_read is not write.source_read
    different_read = copy(first.products)
    different_read._installed_checked_replace_writes = (replace(write, source_read=foreign_read),)
    with pytest.raises(CheckedPermanentSectionUnavailable, match="checked_replace_partition_custody_unavailable"):
        _project_checked_permanent_section(replace(first, products=different_read), request=request, address=address)
    omitted = copy(first.products)
    omitted._installed_checked_replace_writes = ()
    with pytest.raises(CheckedPermanentSectionUnavailable, match="checked_replace_write_population_unavailable"):
        _project_checked_permanent_section(replace(first, products=omitted), request=request, address=address)
    receiving = first.products.verified_parent_receiving_subject
    assert receiving is not None
    (base_output,) = (
        row for row in receiving.compiled.finish_bundle.produced_version_population.rows
        if row.address == address and row is not write.output
    )
    wrong_output = copy(first.products)
    wrong_output._installed_checked_replace_writes = (replace(write, output=base_output),)
    with pytest.raises(CheckedPermanentSectionUnavailable, match="checked_replace_partition_custody_unavailable"):
        _project_checked_permanent_section(replace(first, products=wrong_output), request=request, address=address)

    clean = _project_checked_permanent_section(first, request=request, address=address)
    assert isinstance(clean, CheckedPermanentSectionProjection)
    assert clean.read.selection.cut is selection.cut
    assert _project_checked_permanent_section(
        temporary, request=temporary_request, address=LegalAddress(path=(("section", "7"),)),
    ) is OutsidePermanentSectionProfile.TEMPORARY
    _dated_section(monkeypatch, "2024/482", "section:7", "2026-12-31")
    stock = json.loads(capsys.readouterr().out)
    assert stock["provision_status"] == "selected" and stock["version"]["expires"] == "2027-01-01"
    assert stock["source_locator"] is None
    _assert_provision_state_commitment(stock)
    assert stock["hashes"]["derived_state_hash"] == "875e5ecee25934da7a95a9e12b553673ba8f0fa28372c34349d5fab638f5b6c8"
    _dated_section(monkeypatch, "2024/482", "section:7", "2027-01-01")
    expired = json.loads(capsys.readouterr().out)
    assert expired["provision_status"] == "expired"
    assert expired["text"] == {"available": False, "rendered": ""}
    _assert_provision_state_commitment(expired)
    assert expired["hashes"]["derived_state_hash"] == "70d924a0bbdcbfa8d75c218f4c40edc5bb96147642bc35a6b195545e2226ceb0"


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("as_of", ["2020-12-31", "2021-01-01"])
def test_bound_cli_selects_original_then_permanent_repeal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    as_of: str,
) -> None:
    _dated_section(monkeypatch, "2016/607", "section:2", as_of)
    assert [request.amendment_id for request in process_requests] == ["2019/1080", "2020/681"]
    assert all(request.strict_profile is None for request in process_requests)
    assert all(request.replay_mode == "legal_pit" for request in process_requests)
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["resolved_address"]["text"] == "section:2"
    locator = emitted["source_locator"]
    if as_of == "2020-12-31":
        assert emitted["version"]["content_state"] == "live"
        assert emitted["version"]["effective"] == "2016-07-15"
        assert locator["artifact_digest"] == "7ae0988f8484d0c764028145c7d14d7484211aa777362b248b69bff31cd3e237"
        assert emitted["text"]["available"] is True
        assert " ".join(emitted["text"]["rendered"].split()) == _archived_section_wording("2016/607")["2"]
        assert locator["document_uri"] == "finlex://sd/2016/607/fin/main.xml"
        assert locator["byte_span"] == [4471, 4964]
    else:
        assert emitted["version"]["content_state"] == "tombstone"
        assert emitted["version"]["variant_kind"] == "permanent"
        assert emitted["version"]["effective"] == "2021-01-01"
        assert emitted["text"] == {"available": False, "rendered": ""}
        assert locator["document_uri"] == "finlex://sd/2020/681/fin/main.xml"
        assert locator["artifact_digest"] == "13ffd19901cf909f41c3dc9f08d46260888c3b624517cbde807bfe735bc448e3"
        assert locator["byte_span"] == [4098, 4267]
        assert "(607/2016) 2 §" in locator["detail"]["source_witness"]["quote"]


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("section", "as_of"), [("section:1", "2021-01-01"), ("section:2", "2021-01-02")])
def test_ordinary_repeal_read_does_not_widen_cli_scope(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    section: str,
    as_of: str,
) -> None:
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", section, as_of)
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "unresolved_member_emission_population" in emitted.err
    assert [request.replay_mode for request in process_requests] == ["official_consolidation"] * 2


@pytest.mark.usefixtures("frozen_finlex")
def test_unbound_section_two_replay_still_refuses(process_requests: list[ProcessAmendmentRequest]) -> None:
    with pytest.raises(ValueError, match="unresolved_member_emission_population"):
        resolve_provision_state(statute_id="2016/607", provision="section:2", as_of="2021-01-01")
    assert [request.replay_mode for request in process_requests] == ["official_consolidation"] * 2


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("changed_work", ["2016/607", "2019/1080", "2020/681"])
def test_ordinary_repeal_read_does_not_use_changed_archive_revision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    changed_work: str,
) -> None:
    read_source = TransparentCorpusStore._read_source_bytes

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if data is not None and sid == changed_work and lang == "fin":
            return data + b"\n<!-- changed revision -->\n"
        return data

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    reason = (
        "missing_checked_base_origin" if changed_work == "2016/607" else "unresolved_member_emission_population"
    )
    assert reason in emitted.err
    assert [request.replay_mode for request in process_requests] == ["official_consolidation"] * 2


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("mismatch", ["order", "relation"])
def test_ordinary_repeal_read_does_not_use_mismatched_selection(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    mismatch: str,
) -> None:
    prepare = replay_entrypoint.prepare_replay_plan

    def prepare_changed(*args, **kwargs) -> ReplayPlan:
        plan = prepare(*args, **kwargs)
        if plan.replay_mode != "legal_pit":
            return plan
        if mismatch == "order":
            return replace(plan, amendment_ids=plan.amendment_ids[::-1], amendment_records=plan.amendment_records[::-1])
        prior, repeal = plan.amendment_records
        return replace(plan, amendment_records=[prior, {**repeal, "edge_kind": "oracle_amendedBy"}])

    monkeypatch.setattr(replay_entrypoint, "prepare_replay_plan", prepare_changed)
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "unresolved_member_emission_population" in emitted.err
    assert [request.replay_mode for request in process_requests] == ["official_consolidation"] * 2


@pytest.mark.usefixtures("frozen_finlex")
def test_ordinary_repeal_read_refuses_a_revision_changed_after_selection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    prepare = replay_entrypoint.prepare_replay_plan
    read_source = TransparentCorpusStore._read_source_bytes
    prepared = False

    def observe_plan(*args, **kwargs) -> ReplayPlan:
        nonlocal prepared
        plan = prepare(*args, **kwargs)
        prepared = plan.replay_mode == "legal_pit"
        return plan

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if prepared and data is not None and sid == "2020/681" and lang == "fin":
            return data + b"\n<!-- changed after selection -->\n"
        return data

    monkeypatch.setattr(replay_entrypoint, "prepare_replay_plan", observe_plan)
    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "replayed source revision differs for 2020/681" in emitted.err


@pytest.mark.usefixtures("frozen_finlex")
def test_ordinary_repeal_read_refuses_locator_from_another_revision(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    source_provider = provision_state._source_xml_provider

    def provider_with_changed_repeal(**kwargs):
        read = source_provider(**kwargs)

        def changed(sid: str) -> bytes | None:
            data = read(sid)
            if data is not None and sid == "2020/681":
                return data + b"\n<!-- changed only in locator snapshot -->\n"
            return data

        return changed

    monkeypatch.setattr(provision_state, "_source_xml_provider", provider_with_changed_repeal)
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "source locator revision differs for 2020/681" in emitted.err


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_refuses_repeal_capture_from_another_attempt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    process = process_pipeline.process_muutoslaki
    earlier: FiAppliedMemberEmissionCapture | None = None

    def crosswire(
        request: ProcessAmendmentRequest, sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        nonlocal earlier
        result = process(request, sinks)
        if request.amendment_id != "2020/681":
            return result
        assert type(result) is FinlandProcessPhaseResult
        (evidence,) = result.composition_process_evidence
        (capture,) = evidence.member_emission_captures
        assert type(capture) is FiAppliedMemberEmissionCapture
        if earlier is None:
            earlier = capture
            return result
        assert earlier.source_operation == capture.source_operation
        assert earlier.normalized_operation == capture.normalized_operation
        assert earlier.emitted_operation == capture.emitted_operation
        assert earlier.applied_member is not capture.applied_member
        # Substitute just the capture inside the current process return.
        altered = copy(result)
        object.__setattr__(altered, "composition_process_evidence", (
            replace(evidence, member_emission_captures=(earlier,)),
        ))
        return altered

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", crosswire)
    _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert json.loads(capsys.readouterr().out)["version"]["content_state"] == "tombstone"
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2016/607", "section:2", "2021-01-01")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "source_terminals.member_emission_captures.applied_member" in emitted.err
    assert "capture member is missing or ambiguously repeated in the actual process population" in emitted.err


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("day", "selected_work"), [("2026-01-25", "2023/127"), ("2026-01-26", "2026/87")],
)
def test_dated_show_selects_checked_whole_work(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    day: str,
    selected_work: str,
) -> None:
    results: list[ReplayResult] = []
    replay = show.replay_xml

    def observe(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        assert result is not None
        results.append(result)
        return result

    monkeypatch.setattr(show, "replay_xml", observe)
    _run_cli(monkeypatch, "show", "2023/127", "--as-of", day)
    emitted = capsys.readouterr()
    assert emitted.err == ""
    sections = re.split(r"(?m)^([1-9]) § ", emitted.out)
    assert sections[1::2] == [str(label) for label in range(1, 10)]
    rendered = dict(zip(sections[1::2], sections[2::2], strict=True))
    original = _archived_section_wording("2023/127")
    selected = original if selected_work == "2023/127" else _archived_section_wording(selected_work)
    for label, expected in (("3", selected["3"]), ("4", selected["4"]), ("5", original["5"])):
        wording = re.sub(r"(?m)^  \d+ momentti\n", "", rendered[label])
        assert f"{label} § " + " ".join(wording.split()) == expected

    (result,) = results
    outcome = result.products.selected_legal_state
    assert outcome is not None and outcome.value is not None and outcome.cut is not None
    _run_cli(monkeypatch, "replay", "2023/127", "--strict", "--as-of", day, "--json")
    strict = json.loads(capsys.readouterr().out)
    assert outcome.value.value_root == strict["selected_legal_state"]["value_root"]
    print(day, "value", outcome.value.value_root,
          "show cut", outcome.cut.cut_root, "strict cut", strict["selected_legal_state_cut"]["cut_root"])
    assert [request.amendment_id for request in process_requests] == ["2026/87", "2026/87"]
    show_request, strict_request = process_requests
    assert show_request.strict_profile is FINLAND_DATED_WHOLE_WORK_SHOW_V1
    assert strict_request.strict_profile == FINLAND_INGESTION_V1
    assert show_request.strict_profile != strict_request.strict_profile


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("args", "source", "reason"),
    [
        (("2023/127", "--as-of", "2026-01-26", "--address", "section:4"), "2026/87", "parent_source_terminal_unresolved"),
        (("2023/127",), "2026/87", "parent_source_terminal_unresolved"),
        (("2024/716", "--as-of", "2026-02-01"), "2026/100", "missing_checked_base_origin"),
    ],
    ids=["scoped", "undated", "other-registered-use"],
)
def test_show_compilation_policy_is_exact_use_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    args: tuple[str, ...],
    source: str,
    reason: str,
) -> None:
    with pytest.raises(SystemExit) as refused:
        _run_cli(monkeypatch, "show", *args)
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == "" and reason in emitted.err
    (request,) = process_requests
    assert request.amendment_id == source and request.strict_profile is None


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("changed_work", "reason"),
    [("2023/127", "missing_checked_base_origin"), ("2026/87", "parent_source_terminal_unresolved")],
    ids=["original", "amendment"],
)
def test_dated_show_refuses_changed_archive_bytes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    changed_work: str,
    reason: str,
) -> None:
    read_source = TransparentCorpusStore._read_source_bytes

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if data is not None and sid == changed_work and lang == "fin":
            return data + b"\n<!-- changed revision -->\n"
        return data

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    with pytest.raises(SystemExit) as refused:
        _run_cli(monkeypatch, "show", "2023/127", "--as-of", "2026-01-26")
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == "" and reason in emitted.err
    (request,) = process_requests
    expected = FINLAND_DATED_WHOLE_WORK_SHOW_V1 if changed_work == "2023/127" else None
    assert request.strict_profile is expected


@pytest.mark.usefixtures("frozen_finlex")
def test_dated_show_refuses_same_source_partition_from_another_attempt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    process = process_pipeline.process_muutoslaki
    earlier: FinlandSelectedUnitPartitionAgreement | None = None

    def crosswire(
        request: ProcessAmendmentRequest, sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        nonlocal earlier
        result = process(request, sinks)
        assert type(result) is FinlandProcessPhaseResult
        (partition,) = result.parser_operation_partition_results
        assert type(partition) is FinlandSelectedUnitPartitionAgreement
        if earlier is None:
            earlier = partition
            return result
        assert partition.inputs.handoff_bundle is request.compiler_source_handoff
        assert earlier.inputs.handoff_bundle is not request.compiler_source_handoff
        assert earlier.inputs.ready.selected_input.input_root == partition.inputs.ready.selected_input.input_root
        # Alter only the partition carried by the returned result, after compilation.
        altered = copy(result)
        object.__setattr__(altered, "parser_operation_partition_results", (earlier,))
        return altered

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", crosswire)
    args = ("show", "2023/127", "--as-of", "2026-01-26")
    _run_cli(monkeypatch, *args)
    assert capsys.readouterr().out
    with pytest.raises(SystemExit) as refused:
        _run_cli(monkeypatch, *args)
    assert refused.value.code == 1
    emitted = capsys.readouterr()
    assert emitted.out == ""
    assert "parser_operation_partition_results[0].inputs.handoff_bundle" in emitted.err
    assert "selected unit partition handoff is not the actual invocation handoff" in emitted.err


@pytest.fixture
def default_http_client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from lawvm.api.app import create_app

    with TestClient(create_app()) as client:
        yield client


def _get_dated_document(client, day: str, *, work: str = "127-2023"):
    return client.get(
        f"/v1/works/{work}/document",
        params={"jurisdiction": "fi", "language": "fi", "format": "tree", "as_of": day},
    )


def _document_section_wording(body: dict) -> dict[str, str]:
    """The HTTP wire lifts section numbers and headings out of the CLI tree."""
    def descendants(node, kind=None):
        if kind is None or node["kind"].lower() == kind:
            yield node
        for child in node.get("children", ()):
            yield from descendants(child, kind)

    wording = {}
    for section in descendants(body, "section"):
        num = section.get("num") or next(descendants(section, "num"))["text"]
        heading = section.get("heading") or next(descendants(section, "heading"))["text"]
        prose = [node["text"] for node in descendants(section) if node["kind"].lower() not in {"num", "heading"}]
        wording[section["label"]] = " ".join(" ".join((num, heading, *prose)).split())
    return wording


@pytest.mark.usefixtures("frozen_finlex")
def test_default_http_dated_document_matches_checked_show(
    default_http_client, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    cuts = []
    for day in ("2026-01-25", "2026-01-26"):
        _run_cli(monkeypatch, "show", "2023/127", "--as-of", day, "--json")
        cli = capsys.readouterr()
        assert cli.err == ""
        expected = json.loads(cli.out)
        response = _get_dated_document(default_http_client, day)
        assert response.status_code == 200, response.text
        document = response.json()["data"]
        assert document["available"] is True
        assert document["source"] == "selected_legal_state"
        assert (document["work_id"], document["as_of"]) == ("127/2023", day)
        assert document["title"] == expected["title"]
        actual = _document_section_wording(document["tree"])
        assert list(actual) == [str(label) for label in range(1, 10)]
        assert actual == _document_section_wording(expected["body"])
        cuts.append(actual)
    before, after = cuts
    assert {label for label in before if before[label] != after[label]} == {"3", "4"}
    assert before["5"] == after["5"] == _archived_section_wording("2023/127")["5"]


def _assert_http_withheld(response) -> None:
    assert response.status_code == 503, response.text
    document = response.json()["data"]
    assert document["available"] is False
    assert document["source"] == "selected_legal_state_unavailable"
    assert document["title"] == ""
    assert document["tree"]["children"] == []


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(
    ("changed_work", "reason"),
    [("2023/127", "missing_checked_base_origin"), ("2026/87", "parent_source_terminal_unresolved")],
)
def test_default_http_dated_document_refuses_changed_source(
    default_http_client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    changed_work: str, reason: str,
) -> None:
    read_source = TransparentCorpusStore._read_source_bytes

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if data is not None and sid == changed_work and lang == "fin":
            return data + b"\n<!-- changed revision -->\n"
        return data

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    with caplog.at_level("INFO", logger=replay_entrypoint.__name__):
        _assert_http_withheld(_get_dated_document(default_http_client, "2026-01-26"))
    assert reason in caplog.text


@pytest.mark.usefixtures("frozen_finlex")
def test_default_http_dated_document_withholds_unsupported_amendment(default_http_client) -> None:
    # The existing replication witness 2026/100 -> 2024/716 has no checked whole-work cut.
    _assert_http_withheld(_get_dated_document(default_http_client, "2026-02-01", work="716-2024"))


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("control", [
    "archived", "wrong_text", "wrong_cutoff", "detached_cut", "checked_refusal",
    "foreign_work", "different_replay_mode", "different_source", "different_amendment", "matching_official",
    "different_profile", "different_temporal_policy", "different_query_scope",
])
def test_classifier_compares_section_at_checked_cutoff(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], control: str,
) -> None:
    from contextlib import closing
    from datetime import date

    from lxml import etree

    from lawvm.core import timeline
    from lawvm.core.address_closed_legal_state import LegalStateScope
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.selected_legal_state_cut import LocusOutcome, MaterializationCompleted, SnapshotRelationKind
    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.tree_ops import remove_at_required
    from lawvm.finland import oracle_classify_impl as classifier
    from lawvm.finland.oracle_html_audit import HtmlAuditResult
    from lawvm.finland.section_keys import extract_ir_sections
    from lawvm.finland.statute import _strict_profile_fingerprint
    from lawvm.tools import classify as classify_cli

    work_id, cutoff, key = "2023/127", "2026-01-26", "section:4"
    replay_mode = "official_consolidation" if control == "matching_official" else "legal_pit"
    replay = replay_entrypoint.replay_xml
    read_source = TransparentCorpusStore.read_source

    def changed_original(self: TransparentCorpusStore, sid: str):
        original = read_source(self, sid)
        if sid == work_id and original is not None:
            # Same parsed work and section text, different source revision.
            return original + b"\n<!-- alternate original revision -->"
        return original

    store = get_corpus_store(readonly=True)
    assert isinstance(store, TransparentCorpusStore)
    with closing(store) as corpus:
        amendment = corpus.read_source("2026/87")
        assert amendment is not None and sha256(amendment).hexdigest() == _AMENDMENT_DIGEST
        master = replay(request=ReplayXmlRequest(
            parent_id=work_id, mode=replay_mode, as_of="2026-01-25", quiet=True,
            strict_profile=classifier.CLASSIFY_INGESTION_PROFILE, strict_johto_temporal=True,
            corpus=corpus,
        ))
        if control == "different_query_scope":
            selected_request = master.products._selected_legal_state_request
            assert selected_request is not None and selected_request.scope is LegalStateScope.FULL_WORK
            master = replace(master, products=replace(
                master.products, _selected_legal_state_request=replace(
                    selected_request, scope=LegalStateScope.BODY_FRAGMENT,
                ),
            ))
        if control == "different_source":
            alternate = changed_original(corpus, work_id)
            assert alternate and alternate != master.ctx.base_xml_bytes
            master = replace(master, ctx=replace(
                master.ctx, base_xml_bytes=alternate, base_body_xml_bytes=alternate,
            ))
        if control == "different_amendment":
            (source_read,) = master.source_read_results
            assert isinstance(source_read.value, SourceReadProduced)
            alternate_reads = (replace(source_read, value=SourceReadProduced(
                data=source_read.value.data + b"\n<!-- alternate amendment revision -->",
            )),)
            assert master.run_account is not None
            master = replace(master, source_read_results=alternate_reads, run_account=replace(
                master.run_account, source_read_results=alternate_reads,
            ))
        other_cut = None
        if control == "detached_cut":
            other_cut = replay(request=ReplayXmlRequest(
                parent_id=work_id, mode="legal_pit", as_of="2026-01-27", quiet=True,
                strict_profile=classifier.CLASSIFY_INGESTION_PROFILE, strict_johto_temporal=True,
                corpus=corpus,
            )).products.selected_legal_state
            assert isinstance(other_cut, MaterializationCompleted)
        if control == "foreign_work":
            foreign = replay(request=ReplayXmlRequest(
                parent_id="1966/232", mode="legal_pit", as_of="2026-01-25", quiet=True,
                strict_profile=classifier.CLASSIFY_INGESTION_PROFILE, strict_johto_temporal=True,
                corpus=corpus,
            ))
            # Crosswire only the displayed projection so the key and wording
            # cannot hide promotion from the foreign producer's evidence.
            master = replace(foreign, products=replace(
                foreign.products, materialized_state=master.materialized_state,
            ))
    # Evaluate a controlled divergence: compare the earlier replay with the
    # independently archived clause, at the effective cutoff of the comparison.
    source = etree.fromstring(amendment)
    clauses = source.xpath('//*[local-name()="section" and @eId="sec_4"]')
    assert isinstance(clauses, list) and len(clauses) == 1
    clause = clauses[0]
    assert isinstance(clause, etree._Element)
    text_parts: list[str] = []
    for part in clause.itertext():
        assert isinstance(part, str)
        text_parts.append(part)
    expected_text = " ".join("".join(text_parts).split())
    assert irnode_to_text(extract_ir_sections(master.materialized_state.ir)[key]).split() != expected_text.split()
    comparison = etree.Element("body")
    comparison.append(copy(clause))
    if control == "wrong_text":
        paragraphs = comparison.xpath('.//*[local-name()="p"]')
        assert isinstance(paragraphs, list) and len(paragraphs) == 1
        paragraph = paragraphs[0]
        assert isinstance(paragraph, etree._Element)
        paragraph_text = paragraph.text
        assert paragraph_text is not None
        assert "25 prosenttia" in paragraph_text
        paragraph.text = paragraph_text.replace("25 prosenttia", "35 prosenttia")
    oracle_version = "2026/87"
    monkeypatch.setattr(classifier, "get_consolidated_meta", lambda sid: (date.fromisoformat(cutoff), oracle_version))

    if control == "checked_refusal":
        monkeypatch.setattr(TransparentCorpusStore, "read_source", changed_original)
    admit = timeline._admit_verified_parent_subject
    admissions = []
    entered = []
    completed = []

    def observe_admission(compiled, original, *, base, label_norm=None):
        subject = admit(compiled, original, base=base, label_norm=label_norm)
        assert subject.original is original and subject.base is base is original.base
        assert subject.compiled is compiled
        assert compiled.issues == ()
        assert len(subject.serving_timelines) == len(compiled.timelines) == 26
        assert all(compiled.timelines[address] is row for address, row in subject.serving_timelines.items())
        admissions.append(subject)
        return subject

    def forbid_compatibility_pit(*args, **kwargs):
        pytest.fail("the checked classifier cutoff ran the compatibility PIT query")

    monkeypatch.setattr(timeline, "_admit_verified_parent_subject", observe_admission)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", forbid_compatibility_pit)

    def observe_replay(request: ReplayXmlRequest) -> ReplayResult:
        assert (request.parent_id, request.as_of) == (work_id, cutoff)
        entered.append(request.as_of)
        assert request.mode == "legal_pit"
        assert request.strict_profile is classifier.CLASSIFY_INGESTION_PROFILE
        assert request.strict_johto_temporal is True
        if control == "wrong_cutoff":
            request = replace(request, as_of="2026-01-27")
        if control == "different_profile":
            request = replace(request, strict_profile=FINLAND_DATED_WHOLE_WORK_SHOW_V1)
        if control == "different_temporal_policy":
            request = replace(request, strict_johto_temporal=False)
        result = replay(request=request)
        products = result.products
        selection = products.selected_legal_state
        selected_request = products._selected_legal_state_request
        assert isinstance(selection, MaterializationCompleted) and selected_request is not None
        subject = products.verified_parent_receiving_subject
        assert len(admissions) == 1, "the checked cutoff must use one admitted parent subject"
        assert subject is admissions[0] is selected_request.receiving_subject
        assert subject is not None and selected_request.history is subject.compiled
        assert products.required_effect_influence_account is subject.compiled.required_effect_influence_account
        assert selected_request.instant == request.as_of
        # Complete section snapshots mask these descendants; neither subsection is a vacancy.
        paths_by_locus = {row.state_locus: row.address.path for row in selection.cut.loci}
        assert [
            (relation.kind, paths_by_locus[relation.ancestor_locus], paths_by_locus[relation.descendant_locus])
            for relation in selection.relations.relations
        ] == [
            (SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT, (("section", "3"),),
             (("section", "3"), ("subsection", "1"))),
            (SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT, (("section", "4"),),
             (("section", "4"), ("subsection", "1"))),
        ]
        assert all(row.outcome is not LocusOutcome.VACANT for row in selection.cut.loci)
        assert irnode_to_text(extract_ir_sections(selection.value.body)[key]).split() == expected_text.split()
        account = result.run_account
        assert account is not None and request.strict_profile is not None
        profile = _strict_profile_fingerprint(request.strict_profile)
        assert account.strict_assessment.profile_fingerprint == profile
        assert account.subject.strict_johto_temporal is request.strict_johto_temporal
        completed.append((account.subject.replay_mode, request.strict_profile.name,
                          account.subject.strict_johto_temporal, selected_request.instant))
        if other_cut is not None:
            assert other_cut.cut.request_root != selection.cut.request_root
            return replace(result, products=replace(products, selected_legal_state=other_cut))
        return result

    monkeypatch.setattr(replay_entrypoint, "replay_xml", observe_replay)

    def forbid_raw(*args, **kwargs):
        pytest.fail("raw cutoff comparison entered after selecting the checked reader")

    monkeypatch.setattr(classifier, "replay_section_matches_text_at_cutoff", forbid_raw)
    attribute = classifier._attributed_checked_cutoff
    accepted = []

    def observe_attribution(*args, **kwargs):
        evidence = attribute(*args, **kwargs)
        if evidence is not None:
            accepted.append(evidence.request.instant)
        return evidence

    monkeypatch.setattr(classifier, "_attributed_checked_cutoff", observe_attribution)
    mode = "official_consolidation" if control == "different_replay_mode" else replay_mode
    no_read = control in {"different_replay_mode", "matching_official", "foreign_work"}
    master_account = master.run_account
    assert master_account is not None

    def compare(sid, classification_mode, display):
        assert (sid, classification_mode) == (work_id, mode)
        return classifier._classify_statute(
            sid, classification_mode, replay_result=display, oracle_root=comparison,
            html_audit_result=HtmlAuditResult(work_id, 1, [], 0, [], noncommensurable_reason="clause fixture"),
        )

    for site, initial in (("early", "REPLAY_EXTRA"), ("post", "MISSING")):
        admissions.clear()
        entered.clear()
        completed.clear()
        accepted.clear()
        display = master
        if site == "post":
            # Keep the replay's account and history; remove only the displayed §4.
            ir = master.materialized_state.ir
            node = extract_ir_sections(ir)[key]
            label = node.label
            assert label is not None
            reduced = remove_at_required(ir, (("section", label),))
            assert set(extract_ir_sections(reduced)) == set(extract_ir_sections(ir)) - {key}
            display = replace(master, products=replace(
                master.products, materialized_state=ReplayState(ir=reduced),
            ))
        if control in {"archived", "matching_official"}:
            monkeypatch.setattr(classify_cli, "_classify_statute", lambda sid, m, subject=display: compare(sid, m, subject))
            args = ("--mode", "legal_pit") if control == "archived" else ()
            capsys.readouterr()
            _run_cli(monkeypatch, "classify", work_id, "--json", *args)
            captured = capsys.readouterr()
            assert captured.out.lstrip().startswith("{"), captured
            observed = json.loads(captured.out)
            assert observed["mode"] == mode
            print(f"CLI {' '.join(args) or 'default'}: {observed['mode']}")
        else:
            result = compare(work_id, mode, display)
            assert result is not None
            observed = result.to_dict()
        section = next((row for row in observed["section_results"] if row["section"] == key), None)
        observation = (section["diagnosis"], section["oracle_version_amendment_id"]) if section else None
        print(f"{control} {site}: classified={mode}; replay={master_account.subject.replay_mode}; "
              f"replay_at={master_account.subject.as_of}; replay_policy={classifier.CLASSIFY_INGESTION_PROFILE.name}/"
              f"strict_johto_temporal={master_account.subject.strict_johto_temporal}; "
              f"entered={entered}; completed={completed}; admitted={accepted}; "
              f"diagnosis_and_oracle_version={observation}; error={observed['error']}")
        assert entered == ([] if no_read else [cutoff])
        assert len(admissions) == len(completed) == (0 if no_read or control == "checked_refusal" else 1)
        assert accepted == ([cutoff] if control in {"archived", "wrong_text"} else [])
        if control == "foreign_work":
            assert observed["error"] == (
                "fi_oracle_check_classify_failure:ValueError: "
                "influence account and materialization base name different affected works"
            )
            assert section is None
            continue
        assert observed["error"] is None, observed["error"]
        assert section is not None
        assert bool(section["replay_text"]) == (site == "early")
        assert section["diagnosis"] == ("ORACLE_STALE" if control == "archived" else initial)
        assert section["oracle_version_amendment_id"] == (
            oracle_version if control == "archived" and site == "post" else ""
        )


@pytest.mark.usefixtures("frozen_finlex")
def test_classifier_withholds_cutoff_at_official_reflected_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import date

    from lxml import etree

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import materialize_pit_ex
    from lawvm.core.tree_ops import remove_at_required
    from lawvm.finland import oracle_classify_impl as classifier
    from lawvm.finland.oracle_html_audit import HtmlAuditResult
    from lawvm.finland.replay_products import _retain_oracle_reflected_section_temporary_versions
    from lawvm.finland.section_keys import extract_ir_sections

    work_id, cutoff, key = "2023/127", "2026-01-26", "section:2"
    mode = "official_consolidation"
    master = replay_entrypoint.replay_xml(request=ReplayXmlRequest(
        parent_id=work_id, mode=mode, as_of=cutoff, quiet=True,
        strict_profile=classifier.CLASSIFY_INGESTION_PROFILE, strict_johto_temporal=True,
    ))
    account = master.run_account
    assert account is not None and account.subject.replay_mode == mode and account.subject.as_of == cutoff
    assert account.source_read_results is master.source_read_results
    (read,) = account.source_read_results
    assert read.is_produced()

    # Bounded temporal receiver fixture. Both projections use one base and one
    # version population; the official reflection concerns this exact source/§2.
    comparison = etree.fromstring(b"""
      <body><section eId="sec_2"><num>2 &#167;</num>
      <content><p>The permit covers storage of records.</p></content></section></body>
    """)
    wording = "2 § The permit covers storage of records."
    temporary_wording = wording + " It also covers copying and shipment of documents between registered archive facilities."
    permanent = IRNode(kind=IRNodeKind.SECTION, label="2", text=wording)
    temporary = IRNode(kind=IRNodeKind.SECTION, label="2", text=temporary_wording)
    base = IRStatute(statute_id=work_id, title=master.title,
                     body=IRNode(kind=IRNodeKind.BODY, children=(permanent,)))
    address = LegalAddress(path=(("section", "2"),))
    amendment = OperationSource(statute_id="2026/87")
    timeline = ProvisionTimeline(address=address, versions=(
        ProvisionVersion(effective="2023-04-01", content=permanent),
        ProvisionVersion(effective="2026-01-25", expires=cutoff, variant_kind="temporary",
                         content=temporary, source=amendment),
    ))
    histories = {address: timeline}
    reflected = _retain_oracle_reflected_section_temporary_versions(
        histories, oracle_reflected_section_versions={("", "2"): frozenset({amendment.statute_id})},
    )
    legal = materialize_pit_ex(histories, cutoff, base=base, expires_as_of=cutoff)
    official = materialize_pit_ex(reflected, cutoff, base=base, expires_as_of=cutoff)
    assert legal.materialization_status == official.materialization_status == "materialized"
    assert irnode_to_text(extract_ir_sections(legal.statute.body)[key]).split() == wording.split()
    assert irnode_to_text(extract_ir_sections(official.statute.body)[key]).split() == temporary_wording.split()

    def forbid_reader(*args, **kwargs):
        pytest.fail("official expiry control entered a cutoff reader")

    monkeypatch.setattr(classifier, "get_consolidated_meta", lambda sid: (date.fromisoformat(cutoff), None))
    monkeypatch.setattr(classifier, "_read_checked_dated_whole_work", forbid_reader)
    monkeypatch.setattr(classifier, "replay_section_matches_text_at_cutoff", forbid_reader)
    displayed = official.statute.body
    for site, body, expected in (
        ("early", displayed, "REPLAY_EXTRA"),
        ("post", remove_at_required(displayed, address.path), "MISSING"),
    ):
        replay = replace(master, products=replace(
            master.products, timelines=reflected, materialized_state=ReplayState(ir=body),
        ))
        assert replay.ctx is master.ctx and replay.source_read_results is account.source_read_results
        diagnosed = classifier._classify_statute(
            work_id, mode, replay_result=replay, oracle_root=comparison,
            html_audit_result=HtmlAuditResult(work_id, 1, [], 0, [], noncommensurable_reason="expiry fixture"),
        )
        assert diagnosed is not None and not diagnosed.has_error
        row, = diagnosed.section_results
        assert row["section"] == key and row["oracle_text"].split() == wording.split()
        print(f"expiry {site} {cutoff}: classified={mode}; replay={account.subject.replay_mode}; "
              f"policy={classifier.CLASSIFY_INGESTION_PROFILE.name}/strict_johto_temporal=True; "
              f"legal={wording!r}; official={temporary_wording!r}; reader=none; admitted=none; "
              f"diagnosis={row['diagnosis']}")
        assert row["diagnosis"] == expected


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("mode", ["official_consolidation", "legal_pit"])
def test_classifier_stock_editorial_comparison(monkeypatch, mode) -> None:
    from datetime import date

    from lawvm.finland import oracle_classify_impl as classifier

    def forbid_cutoff_reader(*args, **kwargs):
        pytest.fail("stock January 22 comparison entered a cutoff reader")

    assert classifier.get_consolidated_meta("2023/127") == (date(2026, 1, 22), "2026/87")
    monkeypatch.setattr(classifier, "_read_checked_dated_whole_work", forbid_cutoff_reader)
    monkeypatch.setattr(classifier, "replay_section_matches_text_at_cutoff", forbid_cutoff_reader)
    result = classifier._classify_statute("2023/127", mode)
    assert result is not None and result.error is None
    diagnoses = {
        row["section"]: row["diagnosis"] for row in result.section_results
        if row["section"] in {"section:3", "section:4"}
    }
    assert diagnoses == {"section:3": "ORACLE_STALE", "section:4": "ORACLE_STALE"}
    print(f"stock {mode} at 2026-01-22: reader=none; accepted=none; {diagnoses}")
