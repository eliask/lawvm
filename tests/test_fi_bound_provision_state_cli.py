"""Exact-archive regression for the review-only i16040 CLI policy."""

import json
import os
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from lawvm.core.phase_result import PhaseResult
from lawvm.corpus_store import get_corpus_store
from lawvm.finland import amendment_index, process_pipeline, replay_entrypoint
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.statute import ReplayResult, ReplayState
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.provision_state import (
    _checked_base_overrides,
    compile_provision_state_runtime,
    resolve_provision_state,
)
from lawvm.runtime_frame_reserve import cli_main

_AMENDMENT_URI = "finlex://sd/2026/87/fin/main.xml"
_AMENDMENT_DIGEST = "5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae"
_SECTION_4_STATE_HASH = "30e0d968ffb7acb2854a51c6206d916701d5748b7002dbcb5360b7f95dc71995"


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
    section: str,
    state_hash: str,
) -> None:
    _dated_section(monkeypatch, "2023/127", section, "2026-01-26")
    (request,) = process_requests
    assert request.strict_profile is FINLAND_INGESTION_V1
    assert request.amendment_id == "2026/87"
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["effective"] == "2026-01-26"
    assert emitted["resolved_address"]["text"] == section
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
@pytest.mark.parametrize("defect", ["sibling", "duplicate", "missing_read", "changed_revision"])
def test_bound_cli_withholds_unmatched_installed_write_locator(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    defect: str,
) -> None:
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
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["hashes"]["derived_state_hash"] == _SECTION_4_STATE_HASH
    assert emitted["source"] is None
    assert emitted["source_locator"] is None
    assert emitted["source_locator_status"] == "unavailable_no_source"


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_keeps_day_before_base_locator(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-25")
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["enacted"] == "2023-01-26"
    assert emitted["source_locator_status"] == "canonical_document_locator"
    locator = emitted["source_locator"]
    assert locator["document_uri"] == "finlex://sd/2023/127/fin/main.xml"
    assert locator["artifact_kind"] == "base_statute_xml"
    assert locator["byte_span"] == [6863, 7921]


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
def test_bound_cli_withholds_locator_without_selected_compiler_source(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _dated_section(monkeypatch, "2022/368", "section:1", "2023-01-01")
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["effective"] == "2023-01-01"
    assert emitted["source"] is None
    assert emitted["source_locator"] is None
    assert emitted["source_locator_status"] == "unavailable_no_source"


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("changed_work", ["2023/127", "2026/87"], ids=["original", "amendment"])
def test_bound_cli_refuses_changed_source_revision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    changed_work: str,
) -> None:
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
        _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-26")
    assert refused.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "2023/127 section:4 as of 2026-01-26" in output.err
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
    with pytest.raises(SystemExit) as refused:
        _dated_section(monkeypatch, "2024/716", "section:1", "2026-02-01")
    assert refused.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "2024/716 section:1 as of 2026-02-01" in output.err
    assert "missing_checked_base_origin" in output.err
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
