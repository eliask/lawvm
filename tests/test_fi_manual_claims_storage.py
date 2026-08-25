"""Tests for manual claims storage layer.

Covers storage round-trip, event log append-only invariant, state
materialization, and by-kind convenience views.
"""
import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from lawvm.core.manual_claims.hashing import canonical_payload, compute_claim_id
from lawvm.core.manual_claims.primitive import (
    ClaimConfidence,
    ClaimLayer,
    ClaimScope,
    ClaimState,
    ClaimStateEvent,
    ClaimStatus,
    ManualCompilationClaim,
    Producer,
    _ProfileTagDeprecated as ProfileTag,
    ReviewStatus,
    SourceLocator,
    SourceWitnessType,
    ValidatorStatus,
)
from lawvm.core.manual_claims.storage import (
    MANUAL_CLAIM_DATE_SHAPE_RULE_ID,
    MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID,
    MANUAL_CLAIM_ENUM_SHAPE_RULE_ID,
    MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID,
    MANUAL_CLAIM_PAIR_SHAPE_RULE_ID,
    MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID,
    MANUAL_CLAIM_STATE_CONFIDENCE_FIELD,
    ClaimStore,
    ManualClaimStorageCodec,
)
from lawvm.core.manual_claims.state import project_state

# Re-use helper from primitive tests
def _make_producer() -> Producer:
    return Producer(
        producer_kind="operator",
        handle="test",
        model_id=None,
        timestamp=datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc),
        environment="test",
    )


def _make_claim(statute_id: str = "711/2022") -> ManualCompilationClaim:
    partial = ManualCompilationClaim(
        claim_id="placeholder",
        schema_version="v1",
        jurisdiction="fi",
        claim_kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        claim_layer=ClaimLayer.EXTRACTION,
        claim_scope=ClaimScope(
            statute_id=statute_id,
            provision_ref="section:3",
            valid_at_start=date(2022, 1, 1),
            valid_at_end=None,
        ),
        target=(("statute_id", statute_id), ("mention_span", (100, 120))),
        value=(("resolved_statute_id", "1234/2020"), ("citation_form", "lain 1234/2020")),
        source_witness_type=SourceWitnessType.OPERATOR_FILING,
        producer=_make_producer(),
        cited_source_locator=SourceLocator(
            artifact_kind="finlex_akn",
            statute_id=statute_id,
            he_id=None,
            version_id=None,
        ),
        cited_source_span=(100, 120),
        cited_source_hash="a" * 64,
        dependency_fingerprint=(("target_hash", "abc123"),),
        valid_at=(date(2022, 1, 1), None),
        supersedes=(),
        supersession_delta_reason=None,
        disputes=(),
        requested_profiles=(ProfileTag.STRICT_WITH_ATTESTED_CLAIMS,),
        rationale=f"test claim for {statute_id}",
    )
    claim_id = compute_claim_id(partial)
    return ManualCompilationClaim(
        claim_id=claim_id,
        schema_version="v1",
        jurisdiction="fi",
        claim_kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        claim_layer=ClaimLayer.EXTRACTION,
        claim_scope=ClaimScope(
            statute_id=statute_id,
            provision_ref="section:3",
            valid_at_start=date(2022, 1, 1),
            valid_at_end=None,
        ),
        target=(("statute_id", statute_id), ("mention_span", (100, 120))),
        value=(("resolved_statute_id", "1234/2020"), ("citation_form", "lain 1234/2020")),
        source_witness_type=SourceWitnessType.OPERATOR_FILING,
        producer=_make_producer(),
        cited_source_locator=SourceLocator(
            artifact_kind="finlex_akn",
            statute_id=statute_id,
            he_id=None,
            version_id=None,
        ),
        cited_source_span=(100, 120),
        cited_source_hash="a" * 64,
        dependency_fingerprint=(("target_hash", "abc123"),),
        valid_at=(date(2022, 1, 1), None),
        supersedes=(),
        supersession_delta_reason=None,
        disputes=(),
        requested_profiles=(ProfileTag.STRICT_WITH_ATTESTED_CLAIMS,),
        rationale=f"test claim for {statute_id}",
    )


def _make_state(claim_id: str, status: ClaimStatus = ClaimStatus.PROPOSED) -> ClaimState:
    return ClaimState(
        claim_id=claim_id,
        claim_state_status=status,
        review_status=ReviewStatus.PROPOSED,
        validator_status=ValidatorStatus.UNVALIDATED,
        claim_confidence=ClaimConfidence.MEDIUM,
        last_updated=datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc),
    )


def _make_event(claim_id: str, kind: str = "proposed", new_status: str = "proposed") -> ClaimStateEvent:
    return ClaimStateEvent(
        claim_id=claim_id,
        event_kind=kind,
        timestamp=datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc),
        producer=_make_producer(),
        old_status=None,
        new_status=new_status,
        reason="test",
    )


class TestClaimStore:
    def test_write_and_read_claim_roundtrip(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        loaded = store.read_claim(claim.claim_id)
        assert loaded.claim_id == claim.claim_id
        assert loaded.claim_kind == claim.claim_kind
        assert loaded.jurisdiction == claim.jurisdiction
        assert loaded.rationale == claim.rationale

    def test_read_claim_verifies_hash(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["rationale"] = "tampered"
        path.write_text(json.dumps(raw))
        with pytest.raises(ValueError, match="Claim ID mismatch"):
            store.read_claim(claim.claim_id)

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("supersedes", "prior-claim"),
            ("disputes", "disputed-claim"),
            ("requested_profiles", "strict_with_attested_claims"),
        ],
    )
    def test_read_claim_rejects_scalar_sequence_carriers(
        self,
        tmp_path: Path,
        field_name: str,
        bad_value: str,
    ) -> None:
        """Malformed scalar JSON must not be split into character tuples."""
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw[field_name] = bad_value
        path.write_text(json.dumps(raw))

        with pytest.raises(
            TypeError,
            match=rf"field '{field_name}' must be a JSON list",
        ):
            store.read_claim(claim.claim_id)

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("supersedes", ["prior-claim", 7]),
            ("disputes", [7]),
            ("requested_profiles", [7]),
        ],
    )
    def test_read_claim_rejects_non_string_sequence_entries(
        self,
        tmp_path: Path,
        field_name: str,
        bad_value: list[object],
    ) -> None:
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw[field_name] = bad_value
        path.write_text(json.dumps(raw))

        with pytest.raises(
            TypeError,
            match=rf"field '{field_name}'.*entries must be strings",
        ):
            store.read_claim(claim.claim_id)

    def test_read_claim_rejects_missing_required_field(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        del raw["claim_kind"]
        path.write_text(json.dumps(raw))

        with pytest.raises(ValueError, match=MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_read_claim_rejects_malformed_nested_mapping(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["producer"] = []
        path.write_text(json.dumps(raw))

        with pytest.raises(TypeError, match=MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_read_claim_rejects_invalid_enum_and_span_shapes(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"

        raw = json.loads(path.read_text())
        raw["claim_layer"] = "not-a-claim-layer"
        path.write_text(json.dumps(raw))
        with pytest.raises(ValueError, match=MANUAL_CLAIM_ENUM_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

        raw["claim_layer"] = claim.claim_layer.value
        raw["cited_source_span"] = [100, "120"]
        path.write_text(json.dumps(raw))
        with pytest.raises(TypeError, match=MANUAL_CLAIM_PAIR_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_read_state_rejects_malformed_datetime(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        state = _make_state(claim.claim_id)
        store.write_state(state)
        path = store._states_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["last_updated"] = ""
        path.write_text(json.dumps(raw))

        with pytest.raises(TypeError, match=MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID):
            store.read_state(claim.claim_id)

    def test_read_claim_rejects_scalar_validity_end(self, tmp_path: Path):
        """A scalar validity end must not silently become open-ended."""
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["valid_at"][1] = 0
        path.write_text(json.dumps(raw))

        with pytest.raises(TypeError, match=MANUAL_CLAIM_DATE_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_read_claim_rejects_scalar_claim_scope_date(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["claim_scope"]["valid_at_end"] = []
        path.write_text(json.dumps(raw))

        with pytest.raises(TypeError, match=MANUAL_CLAIM_DATE_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_read_claim_rejects_malformed_validity_pair(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["valid_at"] = ["2022-01-01"]
        path.write_text(json.dumps(raw))

        with pytest.raises(ValueError, match=MANUAL_CLAIM_DATE_SHAPE_RULE_ID):
            store.read_claim(claim.claim_id)

    def test_write_claim_is_idempotent(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        p1 = store.write_claim(claim)
        p2 = store.write_claim(claim)
        assert p1 == p2
        assert len(list(store._objects_dir.iterdir())) == 1

    def test_write_claim_rejects_unhashed_identity_before_creating_object(
        self, tmp_path: Path
    ) -> None:
        store = ClaimStore(tmp_path / "mc")
        claim = replace(_make_claim(), claim_id="../../not-a-content-address")

        with pytest.raises(ValueError, match=r"manual_claims\.immutable_write"):
            store.write_claim(claim)

        assert not list(store._objects_dir.glob("*.json"))

    def test_idempotent_write_rechecks_existing_immutable_payload(
        self, tmp_path: Path
    ) -> None:
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        path = store._objects_dir / f"{claim.claim_id}.json"
        raw = json.loads(path.read_text())
        raw["rationale"] = "tampered before retry"
        path.write_text(json.dumps(raw))

        with pytest.raises(ValueError, match="Claim ID mismatch"):
            store.write_claim(claim)

    def test_claim_missing_raises_file_not_found(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        with pytest.raises(FileNotFoundError):
            store.read_claim("nonexistent" * 4)

    def test_write_and_read_state(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        state = _make_state(claim.claim_id)
        store.write_state(state)
        loaded = store.read_state(claim.claim_id)
        assert loaded is not None
        assert loaded.claim_id == claim.claim_id
        assert loaded.claim_state_status == ClaimStatus.PROPOSED
        assert loaded.claim_confidence == ClaimConfidence.MEDIUM

    def test_read_state_accepts_namespaced_confidence_projection(
        self, tmp_path: Path
    ) -> None:
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        state = _make_state(claim.claim_id)
        store.write_state(state)
        path = store._states_dir / f"{claim.claim_id}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[MANUAL_CLAIM_STATE_CONFIDENCE_FIELD] = payload.pop("confidence")
        path.write_text(json.dumps(payload), encoding="utf-8")

        loaded = store.read_state(claim.claim_id)
        assert loaded is not None
        assert loaded.claim_confidence == ClaimConfidence.MEDIUM

        payload["confidence"] = "high"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match="conflicting canonical and legacy"):
            store.read_state(claim.claim_id)

    def test_state_read_returns_none_when_absent(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        assert store.read_state("nonexistent") is None

    def test_events_append_only(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        e1 = _make_event(claim.claim_id, "proposed", "proposed")
        e2 = _make_event(claim.claim_id, "accepted", "accepted")

        store.append_event(e1)
        content_after_e1 = store._events_path.read_text()

        store.append_event(e2)
        content_after_e2 = store._events_path.read_text()

        # Original content is a prefix of updated content
        assert content_after_e2.startswith(content_after_e1)

        events = list(store.read_events(claim.claim_id))
        assert len(events) == 2
        assert events[0].event_kind == "proposed"
        assert events[1].event_kind == "accepted"

    def test_list_all_claim_ids(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        c1 = _make_claim("711/2022")
        c2 = _make_claim("712/2022")
        store.write_claim(c1)
        store.write_claim(c2)
        ids = store.list_all_claim_ids()
        assert c1.claim_id in ids
        assert c2.claim_id in ids

    def test_by_kind_view(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        store.write_claim(claim)
        store.write_by_kind(claim)
        ids = store.list_claims_by_kind("fi.v1.INLINE_STATUTE_RESOLUTION")
        assert claim.claim_id in ids

    def test_list_state_ids(self, tmp_path: Path):
        store = ClaimStore(tmp_path / "mc")
        claim = _make_claim()
        state = _make_state(claim.claim_id)
        store.write_state(state)
        ids = store.list_state_ids()
        assert claim.claim_id in ids


class TestManualClaimStorageCodec:
    def test_codec_payload_and_hashes_match_golden(self) -> None:
        golden = json.loads(
            (Path(__file__).parent / "data" / "manual_claims_codec_golden.json")
            .read_text(encoding="utf-8")
        )
        claim = _make_claim()
        state = _make_state(claim.claim_id)
        event = _make_event(claim.claim_id)
        codec = ManualClaimStorageCodec()

        claim_golden = golden["records"]["claim"]
        assert canonical_payload(claim) == claim_golden["hash_payload"]
        assert compute_claim_id(claim) == claim_golden["claim_id"]

        encoded_records = (
            ("claim", codec.encode_claim(claim)),
            ("state", codec.encode_state(state)),
            ("event", codec.encode_event(event)),
        )
        for kind, encoded in encoded_records:
            expected = golden["records"][kind]
            envelope = json.loads(encoded)
            assert set(envelope) == set(golden["envelope_keys"])
            assert envelope["schema"] == golden["schema"]
            assert envelope["kind"] == kind
            assert envelope["payload"] == expected["payload"]
            assert envelope["payload_hash"] == expected["payload_hash"]
            assert envelope["payload_length"] == expected["payload_length"]
            assert hashlib.sha256(encoded).hexdigest() == expected["encoded_sha256"]

    def test_codec_backed_store_roundtrip_rebuild_and_legacy_read(
        self, tmp_path: Path
    ) -> None:
        claim = _make_claim()
        first = _make_event(claim.claim_id, "proposed", "proposed")
        second = replace(
            _make_event(claim.claim_id, "accepted", "accepted"),
            old_status="proposed",
        )
        state = replace(
            _make_state(claim.claim_id, ClaimStatus.ACCEPTED),
            review_status=ReviewStatus.VERIFIED_MANUAL,
        )

        legacy_store = ClaimStore(tmp_path / "legacy")
        legacy_store.write_claim(claim)
        legacy_store.append_event(first)
        legacy_store.append_event(second)
        legacy_store.write_state(state)

        codec = ManualClaimStorageCodec()
        codec_store = ClaimStore(tmp_path / "codec", codec=codec)
        codec_store.write_claim(claim)
        codec_store.append_event(first)
        codec_store.append_event(second)
        codec_store.write_state(state)

        assert codec_store.read_claim(claim.claim_id) == claim
        events = tuple(codec_store.read_events(claim.claim_id))
        assert events == (first, second)
        assert codec_store.read_state(claim.claim_id) == state
        assert project_state(claim.claim_id, events) == state

        # A codec-backed reader must accept the pre-codec raw objects and
        # events without rewriting or reinterpreting the domain payload.
        legacy_reader = ClaimStore(tmp_path / "legacy", codec=codec)
        legacy_claim = legacy_reader.read_claim(claim.claim_id)
        assert legacy_claim.claim_id == claim.claim_id
        assert legacy_claim.claim_kind == claim.claim_kind
        assert legacy_claim.value == claim.value
        assert tuple(legacy_reader.read_events(claim.claim_id)) == (first, second)
        assert legacy_reader.read_state(claim.claim_id) == state

        envelope = json.loads(
            (tmp_path / "codec" / "objects" / "sha256" / f"{claim.claim_id}.json")
            .read_text()
        )
        assert envelope["schema"] == "lawvm.manual_claims.codec.v1"
        assert envelope["kind"] == "claim"
        assert envelope["payload_length"] == len(
            codec._canonical_payload_bytes(envelope["payload"])
        )

    def test_codec_is_deterministic_and_rejects_schema_shape_and_integrity_tamper(
        self, tmp_path: Path
    ) -> None:
        del tmp_path
        claim = _make_claim()
        codec = ManualClaimStorageCodec()
        encoded = codec.encode_claim(claim)
        assert encoded == codec.encode_claim(claim)
        assert codec.decode_claim(encoded) == claim

        envelope = json.loads(encoded)
        envelope["schema"] = "lawvm.manual_claims.codec.attacker.v1"
        with pytest.raises(ValueError, match="codec schema"):
            codec.decode_claim(json.dumps(envelope).encode())

        envelope = json.loads(encoded)
        del envelope["payload_hash"]
        with pytest.raises(ValueError, match="missing or extra fields"):
            codec.decode_claim(json.dumps(envelope).encode())

        envelope = json.loads(encoded)
        envelope["unexpected"] = True
        with pytest.raises(ValueError, match="missing or extra fields"):
            codec.decode_claim(json.dumps(envelope).encode())

        envelope = json.loads(encoded)
        envelope["payload_hash"] = "sha256:" + "0" * 64
        with pytest.raises(ValueError, match="payload hash mismatch"):
            codec.decode_claim(json.dumps(envelope).encode())

        envelope = json.loads(encoded)
        envelope["payload_length"] += 1
        with pytest.raises(ValueError, match="payload length mismatch"):
            codec.decode_claim(json.dumps(envelope).encode())

        payload = envelope["payload"]
        payload["claim_layer"] = "unknown-layer"
        legacy_payload = json.dumps(payload).encode()
        with pytest.raises(ValueError, match=MANUAL_CLAIM_ENUM_SHAPE_RULE_ID):
            codec.decode_claim(legacy_payload)

    def test_codec_decoded_event_stream_rejects_reorder_and_duplicate_transition(
        self, tmp_path: Path
    ) -> None:
        claim = _make_claim()
        first = _make_event(claim.claim_id, "proposed", "proposed")
        second = replace(
            _make_event(claim.claim_id, "accepted", "accepted"),
            old_status="proposed",
        )
        store = ClaimStore(tmp_path / "codec", codec=ManualClaimStorageCodec())
        store.append_event(first)
        store.append_event(second)
        events = tuple(store.read_events(claim.claim_id))

        with pytest.raises(ValueError, match="predecessor mismatch"):
            project_state(claim.claim_id, (events[1], events[0]))
        duplicate = replace(events[1], old_status="accepted")
        with pytest.raises(ValueError, match="Invalid status transition"):
            project_state(claim.claim_id, events + (duplicate,))
        broken = replace(events[1], old_status="rejected")
        with pytest.raises(ValueError, match="predecessor mismatch"):
            project_state(claim.claim_id, (events[0], broken))
