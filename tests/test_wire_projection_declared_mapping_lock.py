'\nSol ruling 2026-07-15 (VERIFIED wire-projection mismatch): LawVM\'s INTERNAL promotion\n(:func:`lawvm.finland.he_independent_lowering.independent_promotion`) checks the FULL operation\ntuple ``(action, target, payload)``. But the wire emitter\n(:mod:`lawvm.finland.assessment_bundle_wire`) DISCARDS the operation claim and publishes each HE\n``ReferenceExact`` cell as a payload-text-only ``codepoint_sequence`` claim over the DECLARED PDF\nunicode mapping (``/ToUnicode``). So a wire ``reference_exact`` certifies ONLY declared-PDF-mapping\npayload byte-equality at the matched locus — NOT the visible-PDF codepoints (K-22A) and NOT the\ncomplete operation tuple (action + target are NOT on the wire).\n\nThis ratchet LOCKS that projection so it cannot silently drift to claiming operation-tuple or\nsource-native/visible-PDF exactness. It asserts every emitted unit-universe row + every candidate /\nreference claim carries EXACTLY:\n\n  * ``claim_kind = codepoint_sequence``\n  * ``dimension = unicode_codepoints`` (unit-universe ``dimension`` + claim ``subject_dimension``)\n  * ``claim_family = declared_pdf_unicode_mapping``\n  * a payload-text-only claim value (``{"kind": "codepoint_sequence", "codepoints": [...]}``) with\n    NO ``action`` / ``target`` / operation key smuggled into the certified value.\n\nPlus a GUARD-LIVENESS self-test: a mutated emitter output that stamps ``source_native_unicode`` /\na visible-PDF family, or bundles ``action`` / ``target`` into the value, or an operation-tuple\nmarker onto a ``reference_exact`` ledger row, MUST FAIL :func:`assert_declared_mapping_projection`.\n\nThe always-on cells come from the committed golden bundle (:mod:`test_he_assessment_bundle_golden`,\nwhich drives the SAME :func:`build_assessment_bundle` HE emits through); a farchive-gated case\nre-runs a real HE bundle for reinforcement.\n'
import copy
from collections.abc import Mapping
from typing import cast

import pytest

from lawvm.finland import assessment_bundle_wire as ab

# The DECLARED-mapping, payload-only projection tokens (the pinned wire contract this ratchet locks).
_DECLARED_DIMENSION = "unicode_codepoints"
_DECLARED_CLAIM_FAMILY = "declared_pdf_unicode_mapping"
_DECLARED_CLAIM_KIND = "codepoint_sequence"
_ALLOWED_CLAIM_VALUE_KEYS = frozenset({"kind", "codepoints"})

# Keys whose presence in a certified claim value OR a reference_exact ledger disposition would mean
# the wire had drifted to carrying the operation tuple (action/target) or a source-native mint.
_OPERATION_TUPLE_KEYS = frozenset(
    {"action", "target", "op", "verb", "operation", "address", "target_ref", "payload"}
)
_FORBIDDEN_CLAIM_FAMILIES = frozenset(
    {"source_native_unicode", "visible_pdf_unicode", "visible_pdf_codepoints", "operation_tuple"}
)

class WireProjectionError(AssertionError):
    """A wire bundle whose projection is NOT declared-PDF-mapping / payload-only (fail-closed)."""


def assert_declared_mapping_projection(bundle: Mapping[str, object]) -> None:
    """Raise :class:`WireProjectionError` unless ``bundle`` carries the declared-mapping projection.

    Enforced over EVERY unit-universe row and EVERY candidate / reference claim (not only the
    ``reference_exact`` cells): the dimension, claim family, claim kind, and a payload-codepoint-only
    claim value with no operation key smuggled in. ``reference_exact`` ledger rows must additionally
    carry no operation-tuple / source-native marker.
    """
    unit_rows = _as_list(bundle, "unit_universe")
    if not unit_rows:
        raise WireProjectionError("empty unit_universe (nothing to project)")
    for row in unit_rows:
        unit = row.get("unit")
        dim = row.get("dimension")
        fam = row.get("claim_family")
        if dim != _DECLARED_DIMENSION:
            raise WireProjectionError(
                f"unit {unit!r} dimension {dim!r} != declared {_DECLARED_DIMENSION!r}"
            )
        if fam != _DECLARED_CLAIM_FAMILY:
            raise WireProjectionError(
                f"unit {unit!r} claim_family {fam!r} != declared {_DECLARED_CLAIM_FAMILY!r}"
            )
        if fam in _FORBIDDEN_CLAIM_FAMILIES:
            raise WireProjectionError(
                f"unit {unit!r} claim_family {fam!r} is a forbidden source-native/visible-PDF family"
            )

    for namespace in ("candidate_claims", "reference_claims"):
        for claim in _as_list(bundle, namespace):
            ref = claim.get("claim_ref")
            if claim.get("claim_kind") != _DECLARED_CLAIM_KIND:
                raise WireProjectionError(
                    f"{namespace} {ref!r} claim_kind {claim.get('claim_kind')!r} != "
                    f"{_DECLARED_CLAIM_KIND!r}"
                )
            if claim.get("subject_dimension") != _DECLARED_DIMENSION:
                raise WireProjectionError(
                    f"{namespace} {ref!r} subject_dimension {claim.get('subject_dimension')!r} != "
                    f"{_DECLARED_DIMENSION!r}"
                )
            value_raw = claim.get("value")
            if not isinstance(value_raw, Mapping):
                raise WireProjectionError(f"{namespace} {ref!r} claim value is not an object")
            value = cast(Mapping[str, object], value_raw)
            keys = set(value)
            # A payload-codepoint-only value: EXACTLY {kind, codepoints}. Any extra key (an
            # action/target smuggled into the certified value) fails here.
            if keys != _ALLOWED_CLAIM_VALUE_KEYS:
                raise WireProjectionError(
                    f"{namespace} {ref!r} claim value keys {sorted(keys)} != payload-codepoint-only "
                    f"{sorted(_ALLOWED_CLAIM_VALUE_KEYS)} (no action/target may be smuggled in)"
                )
            if value.get("kind") != _DECLARED_CLAIM_KIND:
                raise WireProjectionError(
                    f"{namespace} {ref!r} value.kind {value.get('kind')!r} != {_DECLARED_CLAIM_KIND!r}"
                )
            codepoints = value.get("codepoints")
            if not isinstance(codepoints, list) or any(
                not isinstance(cp, int) for cp in codepoints
            ):
                raise WireProjectionError(
                    f"{namespace} {ref!r} value.codepoints must be a list of ints"
                )

    for row in _as_list(bundle, "disposition_ledger"):
        disp_raw = row.get("disposition")
        if not isinstance(disp_raw, Mapping):
            raise WireProjectionError("disposition_ledger row missing disposition object")
        disp = cast(Mapping[str, object], disp_raw)
        if disp.get("variant") != "reference_exact":
            continue
        smuggled = _OPERATION_TUPLE_KEYS & set(disp)
        if smuggled:
            raise WireProjectionError(
                f"reference_exact ledger row for {row.get('unit')!r} carries operation-tuple "
                f"key(s) {sorted(smuggled)} (the wire cell certifies declared-mapping payload "
                "equality only, not the operation tuple)"
            )
        if disp.get("equivalence_spec_ref") != ab.STRICT_EQUIVALENCE_SPEC_REF:
            raise WireProjectionError(
                f"reference_exact for {row.get('unit')!r} equivalence_spec_ref "
                f"{disp.get('equivalence_spec_ref')!r} != strict byte-identity "
                f"{ab.STRICT_EQUIVALENCE_SPEC_REF!r}"
            )


def _as_list(bundle: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    value = bundle[name]
    assert isinstance(value, list), f"{name} must be a list"
    return [cast(Mapping[str, object], v) for v in value if isinstance(v, Mapping)]


def _golden_bundle() -> dict:
    from tests.test_he_assessment_bundle_golden import build_golden_bundle

    return build_golden_bundle()


# --------------------------------------------------------------------------- #
# 1. The emitter's projection CONSTANTS + the claim-row shape are declared-only. #
# --------------------------------------------------------------------------- #


def test_emitter_projection_constants_are_declared_pdf_mapping_only() -> None:
    # Lock the pinned wire tokens at the source (a rename in the emitter is caught here).
    assert ab._DIMENSION_UNICODE_CODEPOINTS == _DECLARED_DIMENSION
    assert ab._CLAIM_FAMILY == _DECLARED_CLAIM_FAMILY
    # The claim row emits a codepoint_sequence over the PAYLOAD content only — no action/target.
    row = ab._claim_row("cand:unit:x", "unit:x", "Aä", "deadbeef")
    assert row["claim_kind"] == _DECLARED_CLAIM_KIND
    assert row["subject_dimension"] == _DECLARED_DIMENSION
    value = cast(Mapping[str, object], row["value"])
    assert set(value) == _ALLOWED_CLAIM_VALUE_KEYS
    assert value == {"kind": _DECLARED_CLAIM_KIND, "codepoints": [ord("A"), ord("ä")]}


# --------------------------------------------------------------------------- #
# 2. An emitted bundle carries the declared-mapping projection over ALL cells.   #
# --------------------------------------------------------------------------- #


def test_golden_bundle_is_declared_mapping_payload_only() -> None:
    assert_declared_mapping_projection(_golden_bundle())


@pytest.mark.slow
def test_real_he_bundle_is_declared_mapping_payload_only() -> None:
    """Reinforcement: a real HE bundle (farchive-gated) carries the same declared-mapping projection."""
    from pathlib import Path

    from lawvm.finland import he_op_equivalence_slice as slice_mod

    farchive = Path(slice_mod.FARCHIVE_REL)
    if not farchive.exists():
        pytest.skip(f"{slice_mod.FARCHIVE_REL} not available")
    import json

    from lawvm.tools.fi_he_assessment_bundle import run_from_farchive

    # HE 2/2023 carries a reliance-grade RX cell (see the equivalence_census census) — a concrete real emission.
    n = 2
    report, _identity = run_from_farchive(
        farchive_path=str(farchive),
        pdf_locator=slice_mod.pdf_locator(n),
        xml_locator=slice_mod.xml_locator(n),
        he_year=slice_mod.SLICE_YEAR,
        he_number=n,
        he_id=slice_mod.he_id(n),
    )
    bundle = json.loads(report.canonical_json())
    assert_declared_mapping_projection(bundle)
    # The real bundle actually contains a reference_exact cell (else this reinforcement is vacuous).
    assert any(
        row["disposition"]["variant"] == "reference_exact" for row in bundle["disposition_ledger"]
    )


# --------------------------------------------------------------------------- #
# 3. GUARD-LIVENESS: a drifted projection MUST fail the checker (not silently pass). #
# --------------------------------------------------------------------------- #


class TestGuardLiveness:
    def test_baseline_golden_passes(self) -> None:
        assert_declared_mapping_projection(_golden_bundle())

    def test_source_native_family_fails(self) -> None:
        bundle = _golden_bundle()
        bundle["unit_universe"][0]["claim_family"] = "source_native_unicode"
        with pytest.raises(WireProjectionError, match="source-native/visible-PDF|claim_family"):
            assert_declared_mapping_projection(bundle)

    def test_visible_pdf_family_fails(self) -> None:
        bundle = _golden_bundle()
        bundle["unit_universe"][0]["claim_family"] = "visible_pdf_codepoints"
        with pytest.raises(WireProjectionError):
            assert_declared_mapping_projection(bundle)

    def test_action_target_smuggled_into_claim_value_fails(self) -> None:
        bundle = _golden_bundle()
        # bundle the operation verb + target into the certified claim value.
        for claim in bundle["candidate_claims"]:
            claim["value"] = dict(claim["value"], action="replace", target="1501/1993/26j")
        with pytest.raises(WireProjectionError, match="no action/target may be smuggled in"):
            assert_declared_mapping_projection(bundle)

    def test_operation_tuple_marker_on_reference_exact_ledger_fails(self) -> None:
        bundle = _golden_bundle()
        for row in bundle["disposition_ledger"]:
            if row["disposition"]["variant"] == "reference_exact":
                row["disposition"]["action"] = "replace"
                row["disposition"]["target"] = "1501/1993/26j"
        with pytest.raises(WireProjectionError, match="operation-tuple key"):
            assert_declared_mapping_projection(bundle)

    def test_drifted_subject_dimension_fails(self) -> None:
        bundle = _golden_bundle()
        bundle["candidate_claims"][0]["subject_dimension"] = "visible_glyph_codepoints"
        with pytest.raises(WireProjectionError, match="subject_dimension"):
            assert_declared_mapping_projection(bundle)

    def test_drifted_claim_kind_fails(self) -> None:
        bundle = _golden_bundle()
        bundle["candidate_claims"][0]["claim_kind"] = "operation_tuple"
        with pytest.raises(WireProjectionError, match="claim_kind"):
            assert_declared_mapping_projection(bundle)

    def test_mutation_survives_deepcopy_independence(self) -> None:
        # A mutated copy must not corrupt a fresh golden (the fixtures are independent per call).
        mutated = _golden_bundle()
        mutated["unit_universe"][0]["claim_family"] = "source_native_unicode"
        with pytest.raises(WireProjectionError):
            assert_declared_mapping_projection(mutated)
        assert_declared_mapping_projection(_golden_bundle())
        # copy.deepcopy of a clean bundle still passes (defensive: no shared mutable state).
        assert_declared_mapping_projection(copy.deepcopy(_golden_bundle()))
