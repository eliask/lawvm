"""Hermetic soundness tests for the corroboration comparator + blind-carrier split.

These pin the T0.5a / T0.5d fixes with stubbed reader strings (no :8080, no farchive,
no vision model) — each assertion is a fact about the code that runs in production:

  * T0.5a — agreement is decided by the audited non-masking fold quotient
    (:func:`text_equivalence`), NOT a token-Jaccard floor. The two adversarial pairs the
    old comparator falsely read as agreement (a NEGATION flip that shares a word set, and
    an EMPTY candidate that fail-opens) no longer certify agreement; a genuinely
    equivalence-equal pair does. The decision is a CLOSED verdict, never a bare bool.
  * T0.5d — the first read rides a candidate-FREE :class:`BlindReadTask`: the blind reader
    has NO programmatic path to the candidate (blindness is a TYPE, not a convention).
"""
from __future__ import annotations

import dataclasses

from lawvm.ingest.corroboration import (
    AdjudicationTask,
    BlindReadTask,
    EscalationKind,
    EscalationPending,
    adjudication_for,
    blind_task_for,
    corroborate,
)
from lawvm.ingest.suspect_region import (
    FOLD_SET_FINGERPRINT,
    AgreementVerdict,
    classify_reads,
)


def _pending(*, candidate: str) -> EscalationPending:
    return EscalationPending(
        unit_id="HE 1/2020 vp",
        kind=EscalationKind.PAYLOAD_DISPUTE,
        reason="payload dispute (test)",
        region="akn/fi/.../main.pdf#p1",
        candidate_text=candidate,
    )


# --------------------------------------------------------------------------- #
# T0.5a — the token-Jaccard false agreements are gone.                          #
# --------------------------------------------------------------------------- #


def test_negation_flip_is_not_agreement() -> None:
    """``"shall not apply"`` vs ``"shall apply"`` — a shared word set the old Jaccard floor
    read as agreement (Jaccard 2/3 ≥ 0.6) — is NOT ``SUPPORTS_EXACT`` and NOT agreed."""
    res = classify_reads("shall apply", "shall not apply")
    assert res.verdict is not AgreementVerdict.SUPPORTS_EXACT
    assert res.agreed is False
    # The reads are both plausible prose, so it is an unresolved residual, not a caught
    # false-exact — an AMBIGUOUS to hand to adjudication, never a silent agreement.
    assert res.verdict is AgreementVerdict.AMBIGUOUS


def test_semantic_opposite_pair_is_not_agreement_through_corroborate() -> None:
    """The same adversarial pair, driven through ``corroborate`` with a stub witness,
    yields a receipt that is NOT agreed (the disposition must mean what it says)."""
    pending = _pending(candidate="shall not apply")
    receipt = corroborate(pending, vision_reader=lambda p: "shall apply")
    assert receipt is not None
    assert receipt.agreed is False
    assert receipt.result is not None
    assert receipt.result.verdict is AgreementVerdict.AMBIGUOUS


def test_empty_candidate_is_missing_candidate_never_agreed() -> None:
    """An empty candidate fail-OPENED to agreed under the old comparator; now it fails
    CLOSED to ``MISSING_CANDIDATE`` (there is nothing to corroborate)."""
    res = classify_reads("shall apply", "")
    assert res.verdict is AgreementVerdict.MISSING_CANDIDATE
    assert res.agreed is False

    # And through corroborate: a non-empty witness over an empty candidate → a recorded
    # MISSING_CANDIDATE receipt, never an agreed ✔.
    receipt = corroborate(_pending(candidate=""), vision_reader=lambda p: "shall apply")
    assert receipt is not None
    assert receipt.agreed is False
    assert receipt.result is not None
    assert receipt.result.verdict is AgreementVerdict.MISSING_CANDIDATE


def test_empty_reader_is_unreadable_never_agreed() -> None:
    """An empty READER read is absence of a second read → ``UNREADABLE``, never agreement."""
    res = classify_reads("", "shall apply")
    assert res.verdict is AgreementVerdict.UNREADABLE
    assert res.agreed is False


def test_equivalence_equal_pair_is_supports_exact_with_fingerprint() -> None:
    """A pair equal ONLY under the inert-encoding quotient (a whitespace fold) is
    ``SUPPORTS_EXACT``, carries the fold-set equivalence id, and records the fold trail."""
    res = classify_reads("the  section\tis amended", "the section is amended")
    assert res.verdict is AgreementVerdict.SUPPORTS_EXACT
    assert res.agreed is True
    assert res.equivalence_id == FOLD_SET_FINGERPRINT
    assert "whitespace" in res.folds


def test_more_plausible_witness_over_garble_candidate_contradicts() -> None:
    """A clean witness over a lexically garbled candidate → ``CONTRADICTS`` (caught
    false-exact), which is verdict_changed, not agreement."""
    garble = "bcdfghjklmnpqrstvwxzbcdfghjklmn"
    res = classify_reads("the section is amended as follows in this act", garble)
    assert res.verdict is AgreementVerdict.CONTRADICTS
    assert res.verdict_changed is True
    assert res.agreed is False


def test_agreement_verdict_is_a_closed_str_enum() -> None:
    import re

    values = [m.value for m in AgreementVerdict]
    assert len(values) == len(set(values))
    for m in AgreementVerdict:
        assert isinstance(m, str)
        assert re.fullmatch(r"[a-z][a-z_]*", m.value), m.value


# --------------------------------------------------------------------------- #
# T0.5d — the blind carrier structurally cannot reach the candidate.           #
# --------------------------------------------------------------------------- #


def test_blind_task_has_no_candidate_field() -> None:
    """The first-read carrier has NO field through which a reader could reach the candidate.
    Blindness is enforced by construction, not by convention."""
    field_names = {f.name for f in dataclasses.fields(BlindReadTask)}
    assert "candidate" not in field_names
    assert "candidate_text" not in field_names
    assert "reference" not in field_names
    # The carrier's fields are exactly the pinned blind-read inputs.
    assert field_names == {
        "unit_id",
        "region",
        "rendered_input",
        "language_hints",
        "script_hints",
        "output_schema",
    }


def test_blind_task_for_does_not_copy_the_candidate() -> None:
    """``blind_task_for`` builds the task WITHOUT the pending's candidate text anywhere on it."""
    pending = _pending(candidate="the SECRET candidate body text")
    task = blind_task_for(pending, language_hints=("fi",), script_hints=("Latn",))
    assert task.unit_id == pending.unit_id
    assert task.region == pending.region
    assert not hasattr(task, "candidate_text")
    # The candidate text appears on NO attribute of the blind task.
    for value in vars(task).values() if hasattr(task, "__dict__") else (
        getattr(task, f.name) for f in dataclasses.fields(task)
    ):
        assert "SECRET" not in str(value)


def test_blind_reader_receives_a_candidate_free_task() -> None:
    """A blind reader driven by ``corroborate`` is handed a :class:`BlindReadTask` and can
    verify at call time it has no candidate; corroboration still produces a closed result."""
    seen: list[object] = []

    def blind_reader(task: object) -> str:
        seen.append(task)
        assert isinstance(task, BlindReadTask)
        assert not hasattr(task, "candidate")
        assert not hasattr(task, "candidate_text")
        return "the section is amended"

    pending = _pending(candidate="the  section\tis amended")  # equal modulo whitespace
    receipt = corroborate(pending, blind_reader=blind_reader)
    assert len(seen) == 1
    assert receipt is not None
    assert receipt.result is not None
    assert receipt.result.verdict is AgreementVerdict.SUPPORTS_EXACT
    assert receipt.agreed is True


def test_adjudication_task_reveals_candidate_only_at_compare_stage() -> None:
    """The candidate is revealed ONLY on the compare-stage carrier, built AFTER the blind
    read already exists — so the blind read can never have been anchored on it."""
    pending = _pending(candidate="the section is amended")
    adj = adjudication_for(pending, "the section is amanded", other_reads=("the section is amended",))
    assert isinstance(adj, AdjudicationTask)
    assert adj.candidate == "the section is amended"
    assert adj.blind_read == "the section is amanded"
    assert adj.other_reads == ("the section is amended",)


def test_offline_no_reader_stays_pending() -> None:
    """No reader at all (the free offline sweep) → ``None`` (still escalation-pending)."""
    assert corroborate(_pending(candidate="x"), vision_reader=None, blind_reader=None) is None
