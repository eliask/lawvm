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
    "sha256:099e40127bf89cd9fd5f1d1412e1d940694a687663d7bbccfbde9e0a05e6db39",
)
_MANIFESTATION_IDS = (
    "sha256:947c70c34d1827def9a11190fdc0eff09a6bb8efdeee5aa880eca6af81f60c64",
    "sha256:18a1f5866cbb08ee7d665a76ae5ef4b0ac20f42826439ff8b9af8e8d9431e34a",
    "sha256:be111ecc3aa85847d501d3edafcc52d064ad3a0eef58771378b1cd562f8e3be6",
    "sha256:50d124beee8c96a32d23cbcf97c1355702be75dca4916541b7b0897136c12135",
    "sha256:8344668db30f3d4c2bfdfe8673e0c8bcd22106e5700df379dcd5766b8724db98",
)
_REVISION_IDS = (
    "sha256:f6883aea4baf24114e59bc724e87ba809160952e084b1bf42b4f77a022a8834c",
    "sha256:91abf01e0ea2fcb97c30372eb83187d252a4aba8790c927b489ee40045dbabc0",
    "sha256:4c11bac8977d86216c827933f062e4cfe03f95e1e352b01764a5b2d23be3213a",
    "sha256:ae09e962b131a796f06c9393f127dae138657431cb8b510f01907eb4c407c05f",
    "sha256:ef0db9af3614a0815f6afacc6a20b461fa749e39786b31055c978c15c96609f8",
)
_DELTA_IDS = (
    "sha256:8376980bf659af595bc8ca43b9601a87d2d23c821a1b66684f92c9587bc0457f",
    "sha256:b7b4bcb4c03b900af2d516f2c81c3810e96f5e455650ef35a5cfca8d9f21e88e",
    "sha256:91b9698d63faac22a854d22ef4cf33c9c7c43f68f6cdfae5b766f8365200335d",
    "sha256:e98c907a5ff6cad2cfeaa85f3deaf349ce15d01d173982ec008ac2877a8af595",
)
_CORRECTION_IDS = (
    "sha256:74da12cc91f1e1e867bc7038eddb828f97e12c4e29358069a83bfe689ef9c6ed",
    "sha256:9fc08194b0b5f48284546aa4f33486f1e898d2314829674811aba0f299f312d8",
    "sha256:85bf13c060944f544f4d3ff58b48d7a8396601288ad31306184c1ee034f90cdf",
    "sha256:7903c488d305a18ab0d1bcf88d613d46466a90b4c0c704c46ca3e4c2fccb8f5d",
)
_EVENT_IDS = (
    "sha256:1594e2f099634f62f938b0d4ece61f4b10ed23c118ea457b156d8dc4c18c3ec3",
    "sha256:e2e8eeef3f9d68100790947bd7cdd840511794e1083b539a9a96370f4d7d2a10",
    "sha256:30d965a564867bcb1eaf4a84de407c5137107db865cbf1cb16595a9e801131b2",
    "sha256:1b0b8f71baad09005e9787e4280ac35753d30d8f4d660cad2daf7e7d05f64cb5",
    "sha256:c99a158ff2432fb255ec0d3eaf80616ff001887e5734e08e0114677029f45a56",
    "sha256:8eb6ebb1a78b90ae750ad4061815aad12c0b5583aa6166f6efa32b45d808e9eb",
    "sha256:b215573e81798d66dcce8c00a29a7d1800030990ccfac90c7f31345e6405c680",
    "sha256:084a46da9328fbaf4a0274a996c45fcfa5a5e71b7499ae8b057393cf05374a65",
    "sha256:6636e4d5f6605a117260e89be3c79e676d24d8c6476f51c0d7efec13c91c6e0f",
    "sha256:4d45685f18029c5c6bf2452745b7a5aca5a7dedad553984fe4c8310b170bfe16",
    "sha256:06676fc663f857dda9b86c8b6d88185949c44a0e93fdccb9737631b4e32d95e5",
    "sha256:684304a2d17af2e56bc704903399cbb13542312544d7a200d178cb7b6966d9f0",
    "sha256:cdc8d1aae173e8d074c4c26da0f0ae6bf58bb3fdd1b3a79906419d1a3254e5aa",
    "sha256:ff09e036ef84e45df9bd2218158f7478bbea5fdb52f3966b0404f474d6cb05dc",
    "sha256:0e44238dc9652367c2b2b9977aefba31611dc99ee8e43e695d5e665279306f79",
    "sha256:e8910bc120982c8e88b9db4acdd0382dca40ba2030a955252db482948259eac9",
    "sha256:42a8d3ac7549bda82c4401b8604f229ba9a8379535b24909c8e29a9e2891a5b1",
    "sha256:1a0aac0a2f65ae55d0b27672223ebf56bb9f3785318318a7cfeefc480fb13278",
    "sha256:5faa80492f44a278178d4ad28e4b25271092f1ad1a1afbc6001b26c6ea30f83e",
    "sha256:1c6c4d835bb8646761827ee5513649b51f492140bb6f45762e9b4eda993a862a",
    "sha256:721f6ec75e999155e9703d894ead8111d3e3a70e28b69e8d8fb47443cd60aeec",
    "sha256:6bb5d8033230c347d40b2e34c01b3e9a3bbb3abab010603fda070c60e9eae822",
    "sha256:47d9e5e73b05e6482533f3e6deb7c3af4b80e999fb538a35d71e32ed4812f6dc",
    "sha256:d4d1ca24be71a45c5f49de1dbe25b2feafa9eff001e7118adbe1382ba6fa54a2",
)
_EXPECTED_HEAD = SourceAccountHead(
    source_ledger_head=24,
    event_root="sha256:2a93c629d2b0c325dbf751ca851ab34a7f16eb90baae4e223d251cd36d73dbdf",
    source_record_root="sha256:4137a14e042ba576eeeb5c2ee2a72064d431454502adfe62e532da9f8c7a38cb",
    coordinate_root="sha256:3905b025854fea669e824a6663968f566705e0f3aadc542327f10b0f59b81513",
    manifestation_root="sha256:c05e4d45e526e6205cc3f78200a81b25484a6cdd7142183e67abcf2cc3e27fdd",
    revision_root="sha256:294324c2c3699eb126ccb453831656a7ad86311fcba205d374ed6bf86322067c",
    delta_root="sha256:11a49e3acb070a4a4f3b7efadd1b23ee10ba5e50634b13a782c4c53722f713ed",
    correction_root="sha256:fd2273bb2da42118face5ad5ea7290525abc4c202d91ffb91dcf51efbcd5e08d",
    source_account_root="sha256:d4f0edd816a755eac638b15c88ef661edf4c8ca8b6501cf96b5e7ecd64adea22",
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
