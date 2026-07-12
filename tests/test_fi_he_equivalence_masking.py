"""The nearest-wrong material-mutant masking RATCHET (P3.2 key deliverable).

Hermetic. MEASURES the shared-parser HE op equivalence's false-accept (masking) rate over a
pinned battery of MATERIAL mutations, and asserts ZERO material masking — i.e. the shared parser
does not silently accept a materially-different reading as EXACT on the battery.

If this ever fails with ``masked_count > 0`` the report is NOT to be muted: a masked generator is
the empirical case FOR breaking the common mode (the P3.2b "normalise at comparison time, not read
time" refactor). Baseline the nonzero count LOUDLY (record which generators + an example) rather
than relaxing the mutation set.
"""
from __future__ import annotations

from lawvm.tools.fi_he_equivalence_masking import (
    EquivalenceMaskingReport,
    measure_he_equivalence_masking,
)
from lawvm.tools.fi_he_ir_compare import HE_OP_EQUIVALENCE_SPEC


def _report() -> EquivalenceMaskingReport:
    # ``measure`` raises BaseNotExactError (fail-loud) if the synthetic base pair is not exact, so
    # a successful call already proves the base genuinely started EXACT.
    return measure_he_equivalence_masking()


def test_battery_is_nonempty_and_multi_generator() -> None:
    r = _report()
    assert r.mutant_total >= 8, r.mutant_total
    assert len(r.per_generator) == 5
    # every declared mutation family from the P3.2 brief is present
    assert {t.generator_id for t in r.per_generator} == {
        "drop_clause",
        "swap_sub_items",
        "material_confusable",
        "shift_clause_boundary",
        "alter_numeric_amount",
    }
    assert sum(t.total for t in r.per_generator) == r.mutant_total == len(r.events)


def test_zero_material_masking_on_pinned_battery() -> None:
    # THE RATCHET. No MATERIAL mutant is accepted as exact by the shared-parser equivalence.
    # A nonzero masked_count reopens the common-mode question — do NOT silence it (see module
    # docstring): the failure message names the masked generators + one example mutant.
    r = _report()
    masked = [e for e in r.events if e.masked]
    assert r.masked_count == 0 and not masked, (
        f"MASKING DETECTED: {r.masked_count}/{r.mutant_total} material mutants accepted as "
        f"exact by the shared-parser equivalence (spec {r.spec_id}). Masked: "
        + "; ".join(f"{e.generator_id}/{e.mutant_id}" for e in masked)
        + " — this is the empirical case FOR breaking the common mode (P3.2b). Baseline it "
        "loudly, do not relax the battery."
    )
    assert r.masking_rate == 0.0
    # per-generator, all zero-masked
    assert all(t.masked == 0 for t in r.per_generator), r.per_generator


def test_every_mutant_is_caught_by_a_typed_signal() -> None:
    # Beyond "not masked": each material mutant is CAUGHT by a first-class typed signal (an op
    # structure divergence or a payload_mismatch), never merely deferred/absorbed. This pins the
    # CATCH MECHANISM so a future refactor that turned a catch into a silent deferral would trip.
    r = _report()
    for e in r.events:
        assert e.outcome.startswith("caught:"), (e.mutant_id, e.outcome)
        assert e.outcome != "caught:"  # a non-empty typed divergence set caught it


def test_report_is_content_addressed_and_bound_to_spec() -> None:
    # The report is deterministic + content-addressed, and carries the spec_id of the equivalence
    # it measured (so a re-keyed equivalence invalidates a stale report).
    a, b = _report(), _report()
    assert a == b
    assert a.report_id == b.report_id
    assert a.report_id.startswith("heopmask:")
    assert a.spec_id == HE_OP_EQUIVALENCE_SPEC.spec_id
