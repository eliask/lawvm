from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from typing import Protocol, cast

import pytest

from lawvm.new_zealand import source_history_adapter as adapter_module
from lawvm.new_zealand.acquisition import open_farchive as open_real_farchive
from lawvm.new_zealand.source_history_adapter import (
    NZSourceHistoryAdapterError,
    NZSourceHistoryStrictError,
    NZSourceHistoryTransitionCodec,
    build_nz_source_history_from_archive,
)
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckStatus,
    SourceAccountExpectedEvent,
    SourceAccountExpectedUniverse,
    check_source_account,
    SourceAccountCheckInput,
)
from lawvm.substrate.source_history import (
    SourceAccountHead,
    SourceCurrentnessStatus,
    SourceCorrectionEvent,
)


_ROOT = Path(__file__).resolve().parents[1]
_ARCHIVE = _ROOT / "data" / "nz_legislation.farchive"
_WORK_ID = "act_public_1908_196"
_CORPUS_VERSION = "nz:archive:act_public_1908_196:v1"
_OLDEST_VERSION = "act_public_1908_196_en_2007-09-03"

# Independent census committed from the archive's source-account population.
# These are deliberately not computed from the adapter result: the checker must
# compare producer output with an external population and head commitment.
_SOURCE_RECORD_IDS = (
    "sha256:3ed190c923e004100dd33136b57e4fc50e15423c8ca98cddb25ad75172c05290",
)
_COORDINATE_IDS = (
    "sha256:98ec68a2a9af778871d742b04f6dfe15aaf99ca2f7aba290ddc61f4002468b5d",
)
_MANIFESTATION_IDS = (
    "sha256:947c70c34d1827def9a11190fdc0eff09a6bb8efdeee5aa880eca6af81f60c64",
    "sha256:18a1f5866cbb08ee7d665a76ae5ef4b0ac20f42826439ff8b9af8e8d9431e34a",
    "sha256:be111ecc3aa85847d501d3edafcc52d064ad3a0eef58771378b1cd562f8e3be6",
    "sha256:50d124beee8c96a32d23cbcf97c1355702be75dca4916541b7b0897136c12135",
    "sha256:8344668db30f3d4c2bfdfe8673e0c8bcd22106e5700df379dcd5766b8724db98",
)
_REVISION_IDS = (
    "sha256:2f6dd934a9eee7dde5219683304e7be72c7f39a8107dbeb24bb3db56685dcd33",
    "sha256:8137f59dbff2693726eb8d391a5cc1ea1fa379c99d4c3a04c1968f5d25d9b53b",
    "sha256:2613337a5fedc2b27b77beb7e1085fea15728129f5b4fc274a5d0915851f1307",
    "sha256:b7c688982b9706f9b4770dbe95fd2abb7d39842e605cdfa9d67173869c70a5c7",
    "sha256:b0891c7ab8f10509a1aeb579407f3345b197c415966eac2ff385d27dde4a7a38",
)
_DELTA_IDS = (
    "sha256:ceffc8dea354692644802132c9e0dd8308e584360f2cbb01c2c1b7af66fce7b7",
    "sha256:d3e75a750940ffa413e318c4c0bd5f98bfec163f31ee5795d45424fff8fc02b0",
    "sha256:be80878dc843a866a7d65ade3a76cdd30afe5564f901c4c1c85670476dbacd64",
    "sha256:53ed25928e95e8481f44d01732acf1b60fbda6baf1642ee59242cd03f19adb03",
)
_CORRECTION_IDS = (
    "sha256:5634fb77da44fbe3e2a84b7b221a60eeba25acd791ab606335d2637ae699244c",
    "sha256:a59be5728cefc8686c467de624693b9e250518054cd8e466a6075eb260142993",
    "sha256:8c15cd1d12c063bfd216d4c12f9e4d5ea5d5476a842ca9ddc7bbbffd00043145",
    "sha256:95c5ebafa809c7dbc4ec67478fcf2b15454ff05695347d70cd67de5a8a02961a",
)
_EVENT_IDS = (
    "sha256:1594e2f099634f62f938b0d4ece61f4b10ed23c118ea457b156d8dc4c18c3ec3",
    "sha256:e2e8eeef3f9d68100790947bd7cdd840511794e1083b539a9a96370f4d7d2a10",
    "sha256:b2d2ed105f864d1ead0df19e155617a506f7259e6df284810f3b3c4508e552f8",
    "sha256:1b0b8f71baad09005e9787e4280ac35753d30d8f4d660cad2daf7e7d05f64cb5",
    "sha256:c99a158ff2432fb255ec0d3eaf80616ff001887e5734e08e0114677029f45a56",
    "sha256:5874c406846341a7cc9fb88295b2ac13816d9652b72047d5880fad16c94d4fe4",
    "sha256:b215573e81798d66dcce8c00a29a7d1800030990ccfac90c7f31345e6405c680",
    "sha256:af61fabe4b3be5a4232ee19f474fcafc3bd90a6f87c0fd3b413a353b5b463a17",
    "sha256:6636e4d5f6605a117260e89be3c79e676d24d8c6476f51c0d7efec13c91c6e0f",
    "sha256:4d45685f18029c5c6bf2452745b7a5aca5a7dedad553984fe4c8310b170bfe16",
    "sha256:bdfb722eadb1f293e98d92717dd2521228e98eb039c0b3b641ca81cb77636886",
    "sha256:684304a2d17af2e56bc704903399cbb13542312544d7a200d178cb7b6966d9f0",
    "sha256:4c3321baabfd1925969097c05fc3ef16aca4cf1ac08bcebb12e324a66ca3f9e3",
    "sha256:ff09e036ef84e45df9bd2218158f7478bbea5fdb52f3966b0404f474d6cb05dc",
    "sha256:0e44238dc9652367c2b2b9977aefba31611dc99ee8e43e695d5e665279306f79",
    "sha256:b0b861df1ec9aa2f04f15e391260a1bf7c8bd4bc760cdd99dc033c7e30881f86",
    "sha256:42a8d3ac7549bda82c4401b8604f229ba9a8379535b24909c8e29a9e2891a5b1",
    "sha256:1a5e0019c7c2aa5582ed796f78f61ff7032985be0598327f6910ba801eece2ec",
    "sha256:5faa80492f44a278178d4ad28e4b25271092f1ad1a1afbc6001b26c6ea30f83e",
    "sha256:1c6c4d835bb8646761827ee5513649b51f492140bb6f45762e9b4eda993a862a",
    "sha256:5a45d94b0fed0114f800944c24a25ca1e8e5941441042fde2d700177fcac10b0",
    "sha256:6bb5d8033230c347d40b2e34c01b3e9a3bbb3abab010603fda070c60e9eae822",
    "sha256:9355f07bdd88125531e90013acfd94380c73a80ae70e382e5a8bc6b342ed519f",
    "sha256:d4d1ca24be71a45c5f49de1dbe25b2feafa9eff001e7118adbe1382ba6fa54a2",
)
_EXPECTED_HEAD = SourceAccountHead(
    source_ledger_head=24,
    event_root="sha256:4ec22c802f9695e15dc0455c22d53560189a5f27db9e2fa9d072182badb5b5cb",
    source_record_root="sha256:4137a14e042ba576eeeb5c2ee2a72064d431454502adfe62e532da9f8c7a38cb",
    coordinate_root="sha256:41de999d8d3f92f4a2286ae9b597da6730c7d0aaccb42cc66cc2525bf7f6d68b",
    manifestation_root="sha256:c05e4d45e526e6205cc3f78200a81b25484a6cdd7142183e67abcf2cc3e27fdd",
    revision_root="sha256:cdb47a7cb2b211d77f4aaaf7402abc8d7e17f25eabe3eca042cfb51ef4aa74d0",
    delta_root="sha256:1ae27126ff65d59431c0cfd7db0b6aefe2c315bad879b1741948b249bce99f7d",
    correction_root="sha256:e6740e9b53dba62415071e9d1175c4878f6a43a6bc17378d6f7f48b62c7bac1e",
    source_account_root="sha256:daa845b849f71d7c2f668eec3b0047e4f04c78f12b3b4f79bc6102c852c3e3be",
)


class _ArchiveHandle(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str, *, at: object | None = None) -> bytes | None: ...

    def history(self, locator: str) -> list[object]: ...

    def close(self) -> None: ...


def _expected() -> SourceAccountExpectedUniverse:
    return SourceAccountExpectedUniverse(
        source_record_ids=_SOURCE_RECORD_IDS,
        manifestation_ids=_MANIFESTATION_IDS,
        coordinate_ids=_COORDINATE_IDS,
        revision_ids=_REVISION_IDS,
        delta_account_ids=_DELTA_IDS,
        correction_event_ids=_CORRECTION_IDS,
        events=tuple(
            SourceAccountExpectedEvent(sequence, event_id)
            for sequence, event_id in enumerate(_EVENT_IDS, start=1)
        ),
        expected_head=_EXPECTED_HEAD,
    )


def _report(*, strict: bool = False, historical_version_id: str | None = None):
    if not _ARCHIVE.exists():
        pytest.skip("real NZ farchive is not present in this checkout")
    return build_nz_source_history_from_archive(
        _ARCHIVE,
        work_id=_WORK_ID,
        expected=_expected(),
        corpus_version=_CORPUS_VERSION,
        historical_version_id=historical_version_id,
        strict=strict,
    )


def test_nz_real_archive_source_account_has_independent_head_and_correction_owner() -> None:
    report = _report(strict=True, historical_version_id=_OLDEST_VERSION)

    assert report.qualified
    assert report.account_check.status is SourceAccountCheckStatus.VERIFIED
    assert report.account_check.valid
    assert report.account.account_head == _EXPECTED_HEAD
    assert report.selection.account_head == 4
    assert report.current_selection.account_head == 24
    assert report.currentness.status is SourceCurrentnessStatus.SUPERSEDED
    assert len(report.account.manifestations) == 5
    assert len(report.account.revisions) == 5
    assert len(report.account.delta_accounts) == 4
    assert len(report.account.corrections) == 4
    assert len(report.correction_evidence) == 4
    assert report.correction_closure.closed
    assert all(
        item.transition_kind == "source_version_transition"
        and item.legal_effect == "evidence_only"
        and not item.authorizes_mutation
        and not item.replay_authorized
        for item in report.correction_evidence
    )
    correction_events = tuple(
        event for event in report.account.events if isinstance(event, SourceCorrectionEvent)
    )
    assert len(correction_events) == 4
    assert all(
        event.correction_kind == "source_correction"
        and event.legal_effect == "evidence_only"
        and not event.authorizes_mutation
        and not event.replay_authorized
        for event in correction_events
    )
    assert not report.authorizes_mutation
    assert not report.replay_authorized
    assert not report.production_adapter.authorizes_mutation
    assert not report.production_adapter.replay_authorized
    assert report.production_adapter.acquisition_crosswalk is not None
    assert report.production_adapter.acquisition_crosswalk.source_record_id == _SOURCE_RECORD_IDS[0]
    assert report.production_adapter.acquisition_crosswalk.manifestation_id == _MANIFESTATION_IDS[-1]
    assert not report.production_adapter.acquisition_crosswalk.authorizes_mutation
    assert not report.production_adapter.acquisition_crosswalk.replay_authorized
    assert not report.work_binding_residuals
    assert report.work_binding_assessment.candidate_work_id == _WORK_ID
    assert report.work_binding_assessment.revision_id == report.account.revisions[-1].revision_id
    assert not report.work_binding_assessment.authorizes_mutation
    assert not report.work_binding_assessment.replay_authorized
    assert report.coordinate_crosswalk.disposition.value == "mapped"
    assert report.coordinate_crosswalk.legacy_coordinate_id != report.coordinate_crosswalk.source_local_coordinate_id
    assert report.coordinate_crosswalk.source_local_coordinate_id == report.account.coordinates[0].coordinate_id


def test_nz_transition_codec_roundtrip_legacy_read_and_integrity_guards() -> None:
    report = _report(strict=True, historical_version_id=_OLDEST_VERSION)
    evidence = report.correction_evidence[0]
    codec = NZSourceHistoryTransitionCodec()
    encoded = codec.encode_transition(evidence)

    assert encoded == codec.encode_transition(evidence)
    assert codec.decode_transition(encoded) == evidence
    assert codec.decode_transition(
        json.dumps(evidence.to_canonical_dict(), sort_keys=True).encode()
    ) == evidence

    envelope = json.loads(encoded)
    assert envelope["schema"] == "lawvm.nz.source_history.codec.v1"
    assert envelope["kind"] == "transition_evidence"

    bad_schema = dict(envelope)
    bad_schema["schema"] = "lawvm.nz.source_history.codec.attacker.v1"
    with pytest.raises(ValueError, match="codec schema"):
        codec.decode_transition(json.dumps(bad_schema).encode())

    missing_field = dict(envelope)
    del missing_field["payload_hash"]
    with pytest.raises(ValueError, match="missing or extra fields"):
        codec.decode_transition(json.dumps(missing_field).encode())

    extra_field = dict(envelope)
    extra_field["unexpected"] = True
    with pytest.raises(ValueError, match="missing or extra fields"):
        codec.decode_transition(json.dumps(extra_field).encode())

    bad_hash = dict(envelope)
    bad_hash["payload_hash"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="payload hash mismatch"):
        codec.decode_transition(json.dumps(bad_hash).encode())

    bad_length = dict(envelope)
    bad_length["payload_length"] += 1
    with pytest.raises(ValueError, match="payload length mismatch"):
        codec.decode_transition(json.dumps(bad_length).encode())


def test_nz_source_account_checker_detects_tampered_event_against_committed_head() -> None:
    report = _report()
    tampered_event = replace(report.account.events[0], account_seq=99)
    tampered_account = replace(
        report.account,
        events=(tampered_event, *report.account.events[1:]),
    )
    checked = check_source_account(
        SourceAccountCheckInput(account=tampered_account, expected=_expected())
    )

    assert checked.status is SourceAccountCheckStatus.MISMATCH
    assert checked.valid is False
    assert checked.issues
    assert checked.authorizes_mutation is False
    assert checked.replay_authorized is False


def test_nz_production_path_rejects_tampered_archived_xml_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    if not _ARCHIVE.exists():
        pytest.skip("real NZ farchive is not present in this checkout")

    class _TamperedArchive:
        def __init__(self, wrapped: _ArchiveHandle) -> None:
            self._wrapped = wrapped

        def locators(self, pattern: str = "%") -> list[str]:
            return self._wrapped.locators(pattern)

        def get(self, locator: str, *, at: object | None = None) -> bytes | None:
            value = self._wrapped.get(locator, at=at)
            if value is not None and locator.endswith(".xml"):
                return value + b"\n<!-- tampered -->"
            return value

        def history(self, locator: str) -> list[object]:
            return self._wrapped.history(locator)

        def close(self) -> None:
            self._wrapped.close()

    monkeypatch.setattr(
        adapter_module,
        "open_farchive",
        lambda path, readonly=True: _TamperedArchive(
            cast(_ArchiveHandle, open_real_farchive(path, readonly=readonly))
        ),
    )
    with pytest.raises(NZSourceHistoryAdapterError, match="digest does not match"):
        build_nz_source_history_from_archive(
            _ARCHIVE,
            work_id=_WORK_ID,
            expected=_expected(),
            corpus_version=_CORPUS_VERSION,
        )


def test_nz_source_history_rejects_missing_expected_population_without_guessing() -> None:
    if not _ARCHIVE.exists():
        pytest.skip("real NZ farchive is not present in this checkout")
    expected = _expected()
    missing_manifestation = replace(
        expected,
        manifestation_ids=expected.manifestation_ids[:-1],
    )
    report = build_nz_source_history_from_archive(
        _ARCHIVE,
        work_id=_WORK_ID,
        expected=missing_manifestation,
        corpus_version=_CORPUS_VERSION,
    )

    assert report.account_check.status is SourceAccountCheckStatus.MISMATCH
    assert report.qualified is False
    assert report.account_check.issues
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False


def test_nz_source_history_strict_mode_rejects_tampered_expected_head() -> None:
    if not _ARCHIVE.exists():
        pytest.skip("real NZ farchive is not present in this checkout")
    expected = replace(
        _expected(),
        expected_head=replace(_EXPECTED_HEAD, event_root="sha256:" + "0" * 64),
    )

    with pytest.raises(NZSourceHistoryStrictError) as caught:
        build_nz_source_history_from_archive(
            _ARCHIVE,
            work_id=_WORK_ID,
            expected=expected,
            corpus_version=_CORPUS_VERSION,
            strict=True,
        )

    assert caught.value.report.account_check.status is SourceAccountCheckStatus.MISMATCH
    assert caught.value.report.authorizes_mutation is False
    assert caught.value.report.replay_authorized is False
