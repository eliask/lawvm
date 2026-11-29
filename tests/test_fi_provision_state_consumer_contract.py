"""Cross-repo consumer-contract pins for LawVM provision-state.

Downstream consumers can pin LawVM's `provision-state` resolution as:
verdict CONFIRMED + `derived_state_hash`.  The contract is one-directional:
LawVM may fail loudly anywhere, but it must NEVER return the WRONG text-state
under a CONFIRMED verdict with a stable hash.

The current fixture set was extracted from two MeVM fact-packs (read-only):
  ../mevm/research/state_map/TRACK2_GROUNDING_FACTPACK_2026-06-10.md
  ../mevm/research/state_map/E1_LAWVM_ROUTE_GROUNDING_HANKINTALAKI.md

Each citation-backed pin re-runs the exact (statute, address, as-of,
query-type) query and requires a selected state, canonical XML locator with
a byte span, and matching `derived_state_hash`. The fact-pack queries used
`--as-of 2026-06-10 --query-type in_force -j fi`. Local draft 0.4 checks
cover checked commencement and the selected temporary overlay whose locator
is unavailable.

A divergence here is NOT a test bug to paper over: it is either a real
consolidation update (oracle text moved) or replay instability (same text,
different version metadata / hash). Both are exactly what this test exists to
catch. Known-diverging pins are marked xfail with the observed-vs-pinned hashes
inline so the divergence is auditable and a re-convergence flips the xfail to an
unexpected pass (XPASS) loudly.

If the Finland corpus (data/finlex.farchive) is unavailable, the whole module
skips rather than fails.
"""
import hashlib
from pathlib import Path
from typing import Literal

import pytest

# --- corpus availability gate -------------------------------------------------
_LAWVM_ROOT = Path(__file__).resolve().parents[1]
_FINLEX_FARCHIVE = _LAWVM_ROOT / "data" / "finlex.farchive"
_CORPUS_AVAILABLE = _FINLEX_FARCHIVE.exists()

pytestmark = [
    pytest.mark.consumer_contract,
    pytest.mark.skipif(
        not _CORPUS_AVAILABLE,
        reason=f"Finland corpus not available at {_FINLEX_FARCHIVE}",
    ),
]

# Pin shape: (statute_id, provision, as_of, query_type, derived_state_hash).
# as_of/query_type are uniform across both fact-packs (2026-06-10 / in_force).
_AS_OF = "2026-06-10"
_QT = "in_force"

# Citation-backed CONFIRMED pins from the consumer fact-packs.
_PINS: list[tuple[str, str, str, str, str]] = [
    # --- TRACK2_GROUNDING_FACTPACK_2026-06-10.md ---
    ("2011/805", "chapter:3/section:1", _AS_OF, _QT,
     "59fd111c2d37efd4b81b5c797a61c0d5cab494eb84db045f2ed00e524ef55550"),  # R1 esitutkintalaki 3 luku 1 §; current-head PIT materialization is source-owned by the latest compatible 2026/269 subsection overlay while retaining the parent temporal identity.
    ("2009/273", "section:6a", _AS_OF, _QT,
     "f0aae8ddd0a36fd69a53b2b7da5a9bfb2ae5ca8d20a4f2604d5192bff86538a7"),  # R4 vaalirahoituslaki 6 a § (survival witness)
    # --- E1_LAWVM_ROUTE_GROUNDING_HANKINTALAKI.md (hankintalaki 1397/2016 + kilpailulaki 948/2011) ---
    ("2011/948", "section:30a", _AS_OF, _QT,
     "c39a4feccbb8bb530ef6f7d70e09f55d5353614ddd3617138d1e0cf9dd8a587d"),  # kilpailulaki 30a §; re-pinned after 2021/546 chapter-start migration evidence was corrected from five bogus moves to one owned move; text/content hash and selected version stayed stable.
    ("2011/948", "section:30b", _AS_OF, _QT,
     "e2c8ca0177e4b679673385447e2e2eeabe8002f2fbd9744b6f344b80f1f206b1"),  # kilpailulaki 30b §; same 2011/948 lineage-count re-pin, no text-state drift.
    ("2011/948", "section:30c", _AS_OF, _QT,
     "f8eee6d46493ca284b74c090464b2165a42976032849e313eecb81c9d608e819"),  # kilpailulaki 30c §; same 2011/948 lineage-count re-pin, no text-state drift.
    # --- RE-CONVERGED original-enactment-base pins (see history note below) ---
    # The build briefly seeded compatibility base-provision
    # `enacted` from the 0000-00-00 effective date instead of the statute's
    # enactment (FRBR signature) date, so `enacted` reported 0000-00-00 and the
    # `enacted`-derived hash diverged even though no text/consolidation changed
    # (content_hash was byte-identical throughout). Restoring base-provision
    # `enacted` from the Finland FRBR signature date re-converged every hash to
    # its mint value, so these are back in the reproduce set.
    #   - hankintalaki 1397/2016 §§75/124/132/133/134/139/146/154: enacted 2016-12-29
    #   - asiakastietolaki 703/2023 §17: enacted 2023-04-14
    #   - hallintoprosessilaki 808/2019 §7: enacted 2019-07-05
    ("2023/703", "section:17", _AS_OF, _QT,
     "322471b0175c767b22157e7b0229935464e9dd566903185dbf50975369f19a64"),  # base, enacted 2023-04-14; current corpus snapshot reproducibly yields this selected base state at canonical part:1/chapter:4/section:17.
    ("2016/1397", "section:132", _AS_OF, _QT,
     "af197e910ebf9ddb5221ae2dab3b16fb7b87e36acfa8c2ad50c8a7951afe214b"),  # base, enacted 2016-12-29; re-converged on the current corpus and promoted out of the stale-divergence list.
    ("2016/1397", "section:75", _AS_OF, _QT,
     "7a1b3b40f552f0d725b24fbafae990cb01e55c0a38824811587b4125fa79d17a"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:124", _AS_OF, _QT,
     "32bf132b4daa9975e1c5dd72c43c50cfaaf0b24579ea38d4f04b4f0c81ed604a"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:133", _AS_OF, _QT,
     "db254c43636d4547033961666fe6d1bc985cabd77d9960b5a898171e59f627c3"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:134", _AS_OF, _QT,
     "c1f4978560dc043b451f3487a68dad9f859f51a765971cb82defda0e9b3bd267"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:139", _AS_OF, _QT,
     "a986f6f7d2865ef92938945b12668c0ebdc1eaf23ff534c8a732d0e6c1f6923e"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:146", _AS_OF, _QT,
     "d9c88bcd69b767c36685bd4282d9d2167caf4288e596af70daa499d6a62872de"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:154", _AS_OF, _QT,
     "7d255ffda812786844d0a9cfa812461202e41b117d711fea7bec56c1951a32d1"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2016/1397", "section:163", _AS_OF, _QT,
     "5bfe2d811d82ba0c96ddeb166953c753d7accac5846566da05158b01d70f9ee7"),  # base, enacted 2016-12-29; re-converged on the current corpus.
    ("2019/808", "section:7", _AS_OF, _QT,
     "37c477024692bdd63dfb2cc6952edd5666185106e7a888217b6e54e754ff092e"),  # base, enacted 2019-07-05; current-head source snapshot reproducibly yields the canonical chapter:2/section:7 state.
]

# KNOWN DIVERGENCES (xfail). New divergences (real consolidation updates or
# fresh replay instability) get added here as strict xfail with the
# observed-vs-pinned hashes inline, so a later re-convergence flips to XPASS.
_KNOWN_DIVERGENT: list[tuple[str, str, str, str, str, str]] = [
    # (statute, provision, as_of, qt, pinned_hash, reason)
    (
        "2016/1397",
        "section:141",
        _AS_OF,
        _QT,
        "3fc5276b4c9956e9968898440e8a6b943f42a6cd450360e4cae7efe66ba6af0e",
        "current-corpus divergence reproduced on clean HEAD; current derived "
        "7d426795e7c6dedf2bf7beaff0a7887164a0193c1c2ca9e084a7d9fabe31a500, "
        "content b1cba16bb1455fc16228f11ad988f589b213500c3a82b4b55d56a789dd4d47a4",
    ),
]

@pytest.fixture(scope="module")
def provision_state_runtime_for_statute():
    from lawvm.provision_state import compile_provision_state_runtime

    runtimes = {}

    def runtime_for(statute_id: str):
        runtime = runtimes.get(statute_id)
        if runtime is None:
            runtime = compile_provision_state_runtime(statute_id=statute_id)
            runtimes[statute_id] = runtime
        return runtime

    return runtime_for


def _resolve_hash(statute_id: str, provision: str, as_of: str, query_type: str) -> tuple[str, str, str]:
    """Re-run the consumer's exact seam path; return (status, derived_hash, content_hash)."""
    from lawvm.provision_state import resolve_provision_state

    payload = resolve_provision_state(
        statute_id=statute_id,
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        jurisdiction="fi",
    )
    hashes = payload["hashes"]
    return payload["provision_status"], hashes["derived_state_hash"], hashes["content_hash"]


def _assert_source_locator_span(payload: dict) -> None:
    """Consumer pins need source footing, not only a stable derived state hash."""
    locator = payload.get("source_locator") or {}
    detail = locator.get("detail") or {}
    assert payload.get("source_locator_status") == "canonical_document_locator"
    assert locator.get("artifact_digest")
    assert locator.get("artifact_digest_algorithm") == "sha256"
    assert locator.get("char_span"), "source_locator must expose an XML character span"
    assert locator.get("byte_span"), "source_locator must expose an XML byte span"
    assert detail.get("hash_role") == "excluded_from_derived_state_hash"
    artifact_kind = locator.get("artifact_kind")
    if artifact_kind == "base_statute_xml":
        assert detail.get("source_xml_span_status") == "available"
        assert detail.get("char_span_status") == "finlex_raw_xml_eid_element_scan"
    elif artifact_kind == "operation_source_statute_xml":
        assert detail.get("operation_source_xml_span_status") == "available"
        assert str(detail.get("char_span_status") or "").startswith("operation_source_raw_xml_")
        witness = detail.get("source_witness") or {}
        assert witness.get("artifact_span_status") == detail.get("char_span_status")
        assert witness.get("artifact_char_span") == locator.get("char_span")
        assert witness.get("artifact_byte_span") == locator.get("byte_span")
    else:
        raise AssertionError(f"unexpected source locator artifact_kind: {artifact_kind!r}")


# Composite reads whose whole-statute materialization currently carries a
# blocking account (seam 0.4: one equal_rank_same_source_selection_conflict at
# 2009/273 §11a degrades the whole statute). Out of positive CONFIRMED
# eligibility per the §7.5 producer invariant — NOT re-pinned as permanent
# blockers: the pinned hash remains the recovery target, and when the blocking
# cause is repaired these rows must reproduce as selected with that hash.
_MATERIALIZATION_GATED: list[tuple[str, str, str, str, str]] = [
    ("2009/273", "section:6", _AS_OF, _QT,
     "dc091ad938ef246a20540eba93330ab175aa97f03670b0af9972aba189a6d5ac"),  # R3 vaalirahoituslaki 6 §
    ("2009/273", "section:10", _AS_OF, _QT,
     "5a9befa6db18265984f0e48945e47a58bffbb94da2d744870e02bbb80ce20be1"),  # R5 vaalirahoituslaki 10 §; earlier re-converged after the stale carried-subsection pin.
]


@pytest.mark.parametrize(
    "statute_id,provision,as_of,query_type,pinned_hash",
    _MATERIALIZATION_GATED,
    ids=[f"{p[0]}:{p[1]}@{p[2]}" for p in _MATERIALIZATION_GATED],
)
def test_materialization_gated_pin_refuses_and_matches_the_producer_account(
    provision_state_runtime_for_statute,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    pinned_hash: str,
) -> None:
    """Unconditional refusal pin plus producer-to-seam derivation equivalence.

    273/2009 at 2026-06-10 carries one whole-statute blocker; both composite
    reads pin the conservative blanket refusal AND its exact derivation from
    the independently computed producer account (seam blocking iff
    MaterializationAccount.is_degraded). The pinned hash stays documented as
    the recovery target: when the section:11a conflict is repaired this test
    fails loudly and the row must be deliberately moved back into _PINS. It
    does not assert that a future certified query-scope proof profile (spec
    S2.5) must keep refusing.
    """
    from lawvm.core.timeline import materialize_pit_ex

    runtime = provision_state_runtime_for_statute(statute_id)
    producer = materialize_pit_ex(
        dict(runtime.timelines),
        as_of,
        base=runtime.base,
        query_type=query_type,
        admission_context=runtime.absence_admission_context,
    )
    assert producer.is_degraded(), (
        "the producer became clean: move this row back into _PINS with its "
        f"recovery hash {pinned_hash}"
    )

    payload = runtime.resolve(
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        jurisdiction="fi",
    )
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["value_disposition"] == "withheld"
    # COMPLETE producer-to-seam derivation equivalence: the emitted wire
    # equals the projection independently derived from the producer account
    # bound to this exact selector — every member (schema, selector binding,
    # structured cause addresses, ambiguity, dimensions, coverage), not a
    # rule-id set summary.
    from lawvm.provision_state_response import _materialization_integrity_projection

    expected_wire = _materialization_integrity_projection(
        producer.account.with_selector_context(
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=None,
        ),
        value_disposition="withheld",
    ).to_wire()
    assert account == expected_wire
    # The exact current blocker, address included.
    assert [cause["rule_id"] for cause in account["blocking_causes"]] == [
        "timeline.equal_rank_same_source_selection_conflict"
    ]
    assert account["blocking_causes"][0]["address"]["text"] == (
        "section:11a/subsection:1"
    )
    # The refusal is never the recovery identity.
    assert payload["hashes"]["derived_state_hash"] != pinned_hash


@pytest.mark.parametrize(
    "statute_id,provision,as_of,query_type,pinned_hash",
    _PINS,
    ids=[f"{p[0]}:{p[1]}@{p[2]}" for p in _PINS],
)
def test_provision_state_consumer_pin_reproduces(
    provision_state_runtime_for_statute,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: str,
    pinned_hash: str,
) -> None:
    """A CONFIRMED consumer pin must reproduce its hash on the current build."""
    payload = provision_state_runtime_for_statute(statute_id).resolve(
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        jurisdiction="fi",
    )
    hashes = payload["hashes"]
    status = payload["provision_status"]
    derived_hash = hashes["derived_state_hash"]
    assert status == "selected", (
        f"{statute_id} {provision}: expected status 'selected' for CONFIRMED, got {status!r}"
    )
    # A selected row that attempted whole-statute materialization pins a
    # CLEAN value-bearing projection; the hash pin alone does not say so.
    attempted = payload.get("materialization_integrity")
    if attempted is not None:
        assert attempted["blocking_status"] == "clean"
        assert attempted["value_disposition"] in (
            "substituted",
            "equal_no_substitution",
            "embedded_projection",
        )
    _assert_source_locator_span(payload)
    assert derived_hash == pinned_hash, (
        f"{statute_id} {provision} @{as_of}/{query_type}: derived_state_hash DIVERGED.\n"
        f"  pinned : {pinned_hash}\n"
        f"  current: {derived_hash}\n"
        f"This is a consolidation update or replay instability — investigate, do not re-pin blindly."
    )


@pytest.mark.parametrize(
    "statute_id,provision,as_of,query_type,pinned_hash,reason",
    _KNOWN_DIVERGENT,
    ids=[f"{p[0]}:{p[1]}@{p[2]}" for p in _KNOWN_DIVERGENT],
)
@pytest.mark.xfail(reason="known derived_state_hash divergence; see inline reason", strict=True)
def test_provision_state_consumer_pin_known_divergent(
    statute_id: str, provision: str, as_of: str, query_type: str, pinned_hash: str, reason: str
) -> None:
    """Pins known to diverge on the current build (xfail, strict).

    Strict xfail means an unexpected PASS (re-convergence) fails the suite loudly,
    forcing a deliberate move back into _PINS.
    """
    status, derived_hash, _content_hash = _resolve_hash(statute_id, provision, as_of, query_type)
    assert status == "selected"
    assert derived_hash == pinned_hash, f"{reason}: pinned={pinned_hash} current={derived_hash}"


# Compatibility seeds keep their effective sentinel and report the statute's
# FRBR signature date as enacted. Both fields enter derived_state_hash.
_COMPATIBILITY_BASE_DATE_CASES: list[tuple[str, str, str, str]] = [
    ("2016/1397", "section:75", "0000-00-00", "2016-12-29"),
    ("2019/808", "section:7", "0000-00-00", "2019-07-05"),
]


@pytest.mark.parametrize(
    "statute_id,provision,expected_effective,expected_enacted",
    _COMPATIBILITY_BASE_DATE_CASES,
    ids=[f"{c[0]}:{c[1]}" for c in _COMPATIBILITY_BASE_DATE_CASES],
)
def test_base_version_reports_populated_enacted_date(
    provision_state_runtime_for_statute,
    statute_id: str,
    provision: str,
    expected_effective: str,
    expected_enacted: str,
) -> None:
    """Compatibility base versions retain their effective and enacted dates."""
    payload = provision_state_runtime_for_statute(statute_id).resolve(
        provision=provision,
        as_of=_AS_OF,
        query_type=_QT,
        jurisdiction="fi",
    )
    assert payload["provision_status"] == "selected"
    assert payload["version"]["enacted"] == expected_enacted
    assert payload["version"]["effective"] == expected_effective


def test_draft_0_5_preserves_base_june_pin(provision_state_runtime_for_statute) -> None:
    payload = provision_state_runtime_for_statute("2024/482").resolve(
        provision="section:4",
        as_of=_AS_OF,
        query_type=_QT,
        jurisdiction="fi",
    )
    assert payload["spec_version"] == "0.5"
    assert payload["provision_status"] == "selected"
    assert payload["version"]["effective"] == "2024-07-22"
    assert payload["version"]["enacted"] == "2024-07-16"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "equal_no_substitution"
    _assert_source_locator_span(payload)
    assert payload["hashes"]["derived_state_hash"] == (
        "3fc60739fc9449c1e39e34118b0481cb5d6f99776cb8e2f326e20b3296dcbd1c"
    )


def test_checked_base_is_in_force_from_commencement(provision_state_runtime_for_statute) -> None:
    runtime = provision_state_runtime_for_statute("2024/482")
    before = runtime.resolve(
        provision="section:4",
        as_of="2024-07-21",
        query_type="in_force",
        jurisdiction="fi",
    )
    assert before["provision_status"] == "absent"
    assert before["version"] is None
    assert before["text"]["available"] is False

    on_commencement = runtime.resolve(
        provision="section:4",
        as_of="2024-07-22",
        query_type="in_force",
        jurisdiction="fi",
    )
    assert on_commencement["provision_status"] == "selected"
    assert on_commencement["version"]["effective"] == "2024-07-22"
    assert on_commencement["version"]["enacted"] == "2024-07-16"
    assert on_commencement["text"]["available"] is True
    # All five subsections of the original Finlex sec_4, with display whitespace folded.
    rendered = on_commencement["text"]["rendered"]
    assert rendered.startswith("4 § Maahanpääsyn estäminen ja maasta poistaminen")
    assert hashlib.sha256(rendered.encode()).hexdigest() == (
        "facef5a56e4e42379377d3622bdbdcc082c457c2c209625e04aea5fcff8085ba"
    )


def test_draft_0_5_preserves_temporary_overlay_without_locator(
    provision_state_runtime_for_statute,
) -> None:
    payload = provision_state_runtime_for_statute("2024/482").resolve(
        provision="section:7",
        as_of=_AS_OF,
        query_type=_QT,
        jurisdiction="fi",
    )
    assert payload["spec_version"] == "0.5"
    assert payload["provision_status"] == "selected"
    assert payload["selection"]["certificate"]["selected_rail"] == "overlay"
    assert payload["text"]["available"] is True
    version = payload["version"]
    assert version["variant_kind"] == "temporary"
    assert version["effective"] == "2025-07-01"
    assert version["enacted"] == ""
    assert version["expires"] == "2027-01-01"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "equal_no_substitution"
    assert payload["source"] is None
    assert payload["source_locator"] is None
    assert payload["source_locator_status"] == "unavailable_no_source"
    assert payload["hashes"]["derived_state_hash"] == (
        "383ad7f1cf1a4d1c264cb49049b26fc375b04dc0a07cfd7b768a2c549217c601"
    )
