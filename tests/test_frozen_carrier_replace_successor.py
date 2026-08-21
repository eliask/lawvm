"""Falsifiers + CI ratchet for frozen-carrier replace vs named-successor (PY-124).

Evidence only. Does not authorize replay.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from lawvm.core.actor_mention import AmbiguousActorMention
from lawvm.core.coverage import CoverageClaim, CoverageUnit
from lawvm.core.filter_result import FilterResult
from lawvm.core.indexed_tree_snapshot import SiblingFacts
from lawvm.core.ir import LegalAddress, ScopePredicate
from lawvm.core.text_instruction_scope import (
    SourceUnitCharSpan,
    TextInstructionScopeError,
    TextSourceInstructionOccurrence,
    _fresh_occurrence,
    canonical_text_hash,
)
from lawvm.core.timeline_invariants import TimelineInvariantViolation

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_frozen_carrier_successors import (  # noqa: E402
    DISPOSITIONS,
    ClassRecord,
    ReplaceSafeRegister,
    apply_disposition_overrides,
    disposition_debt_keys,
    load_replace_safe_register,
    scan_with_register,
)

_UNIT_ID = canonical_text_hash("synthetic-unit-id")
_REGISTER_PATH = _REPO_ROOT / "tests/data/frozen_carrier_replace_safe_register.json"
_DEBT_BASELINE_PATH = (
    _REPO_ROOT / "tests/data/frozen_carrier_successor_disposition_debt_baseline.json"
)


def test_replace_recomputes_init_false_occurrence_id_from_inputs() -> None:
    """Changing an init field reruns __post_init__ and derived identity."""
    first = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    second = replace(first, span=SourceUnitCharSpan(1, 5))
    assert second.occurrence_id != first.occurrence_id
    assert second.occurrence_id == second.recompute_id()


def test_init_false_fields_cannot_be_patched_through_replace() -> None:
    """Python rejects replace() on init=False fields — callers must not bypass."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    with pytest.raises(TypeError, match="init=False"):
        replace(occurrence, occurrence_id="forged-id")


def test_post_construction_setattr_on_init_false_identity_is_stale() -> None:
    """Fresh helpers detect cached init=False identity tampering after replace."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    cloned = replace(occurrence)
    object.__setattr__(cloned, "occurrence_id", "stale-forged-id")
    with pytest.raises(TextInstructionScopeError, match="stale"):
        _fresh_occurrence(cloned)


@dataclass(frozen=True)
class _ReplaceSafeSample:
    label: str
    count: int = 0

    def __post_init__(self) -> None:
        if self.count < 0:
            raise ValueError("count must be non-negative")


def test_replace_safe_plain_validation_carrier_allows_field_patch() -> None:
    """Replace-safe: independent fields with validation-only __post_init__."""
    base = _ReplaceSafeSample(label="a", count=1)
    patched = replace(base, count=2)
    assert patched == _ReplaceSafeSample(label="a", count=2)
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, count=-1)


def test_promoted_scope_predicate_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted ScopePredicate: replace re-runs frozenset coerce + validation."""
    base = ScopePredicate(dimension="territory", includes=["FI", "AX"])
    patched = replace(base, includes=["FI"])
    assert patched.includes == frozenset({"FI"})
    assert patched.dimension == "territory"
    with pytest.raises(ValueError, match="non-empty"):
        replace(base, dimension="")


def test_promoted_sibling_facts_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted SiblingFacts: replace re-runs label/count validation."""
    base = SiblingFacts(
        child_count=2,
        normalized_labels=("a", "b"),
        duplicate_keys=(),
    )
    patched = replace(base, normalized_labels=("a", "c"))
    assert patched.normalized_labels == ("a", "c")
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, child_count=-1)


def test_promoted_coverage_claim_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted CoverageClaim: replace re-runs claim_kind + evidence checks."""
    target = LegalAddress(path=(("section", "1"),))
    base = CoverageClaim(
        claim_kind="explicit",
        target=target,
        covered_unit_ids=frozenset({"u1"}),
        evidence=("e1",),
    )
    patched = replace(base, evidence=("e1", "e2"))
    assert patched.evidence == ("e1", "e2")
    with pytest.raises(ValueError, match="unsupported CoverageClaim.claim_kind"):
        replace(base, claim_kind="nope")  # type: ignore[arg-type]


def test_promoted_filter_result_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted FilterResult: replace re-runs lane coerce + type checks."""
    base = FilterResult(accepted_items=[1, 2], rejected_items=())
    patched = replace(base, accepted_items=(1,))
    assert patched.accepted_items == (1,)
    with pytest.raises(ValueError, match="RejectedItem"):
        replace(base, rejected_items=("bad",))  # type: ignore[arg-type]


def test_promoted_coverage_unit_replace_patches_and_rejects_invalid() -> None:
    """Batch2 CoverageUnit: replace re-runs tags frozenset coerce + unit_id checks."""
    base = CoverageUnit(
        unit_id="u1",
        kind="section",
        observed_label=None,
        parent_label=None,
        payload_ref=None,
        tags=["a"],
    )
    patched = replace(base, tags=["a", "b"])
    assert patched.tags == frozenset({"a", "b"})
    with pytest.raises(ValueError, match="non-empty"):
        replace(base, unit_id="")


def test_promoted_ambiguous_actor_mention_replace_patches_and_rejects_invalid() -> None:
    """Batch2 AmbiguousActorMention: replace re-runs candidate id tuple coerce."""
    base = AmbiguousActorMention(
        rule_id="r",
        phase="extract",
        source_statute_id="s",
        source_provision_ref="p",
        actor_phrase="x",
        candidate_canonical_ids=["c1"],
        reason="ambiguous",
    )
    patched = replace(base, candidate_canonical_ids=["c1", "c2"])
    assert patched.candidate_canonical_ids == ("c1", "c2")
    with pytest.raises(TypeError, match="iterable of strings"):
        replace(base, candidate_canonical_ids="bad")  # type: ignore[arg-type]


def test_promoted_timeline_invariant_violation_replace_patches_detail() -> None:
    """Batch2 TimelineInvariantViolation: replace re-runs detail freeze_mapping."""
    base = TimelineInvariantViolation(
        kind="content_mismatch",
        section_label="1",
        address_path="section:1",
        message="m",
        detail={"k": 1},
    )
    patched = replace(base, detail={"k": 2})
    assert dict(patched.detail) == {"k": 2}


def _load_debt_baseline() -> dict[str, object]:
    assert _DEBT_BASELINE_PATH.exists(), (
        "Missing frozen-carrier disposition debt baseline. Generate with "
        "`uv run python scripts/inventory_frozen_carrier_successors.py "
        "--update-debt-baseline`."
    )
    return json.loads(_DEBT_BASELINE_PATH.read_text(encoding="utf-8"))


class TestFrozenCarrierReplaceSafeRegister:
    def test_register_schema_and_override_values(self) -> None:
        register = load_replace_safe_register(_REGISTER_PATH)
        assert register.replace_safe
        assert set(register.disposition_overrides).issubset(set(register.replace_safe))
        for key, disposition in register.disposition_overrides.items():
            assert disposition in DISPOSITIONS, (key, disposition)
            assert key in register.override_reasons, f"missing override_reason for {key}"

    def test_replace_safe_keys_exist_and_are_effectively_replace_safe(self) -> None:
        records, summary, register = scan_with_register()
        by_key = {record.key: record for record in records}
        missing = [key for key in register.replace_safe if key not in by_key]
        assert missing == [], f"replace_safe keys missing from census: {missing}"
        not_safe = [
            f"{key} -> {by_key[key].disposition} (heuristic={by_key[key].heuristic_disposition})"
            for key in register.replace_safe
            if by_key[key].disposition != "REPLACE_SAFE"
        ]
        assert not_safe == [], (
            "replace_safe register keys must have effective disposition REPLACE_SAFE:\n  "
            + "\n  ".join(not_safe)
        )
        assert summary["overrides_missing_from_census"] == []

    def test_no_forbidden_shape_in_replace_safe_register(self) -> None:
        records, _summary, register = scan_with_register()
        by_key = {record.key: record for record in records}
        forbidden = [
            key
            for key in register.replace_safe
            if by_key[key].disposition == "FORBIDDEN_SHAPE"
            or by_key[key].heuristic_disposition == "FORBIDDEN_SHAPE"
        ]
        assert forbidden == [], (
            "FORBIDDEN_SHAPE carriers must not appear in replace_safe:\n  "
            + "\n  ".join(forbidden)
        )

    def test_override_keys_exist_in_census(self) -> None:
        records, summary, register = scan_with_register()
        by_key = {record.key: record for record in records}
        missing = sorted(set(register.disposition_overrides) - set(by_key))
        assert missing == [], f"override keys missing from census: {missing}"
        assert summary["overrides_missing_from_census"] == []


class TestFrozenCarrierDispositionDebtRatchet:
    def test_debt_keys_only_shrink(self) -> None:
        """Current non-REPLACE_SAFE keys must be ⊆ baseline (paid-down shrink OK)."""
        records, _summary, _register = scan_with_register()
        current = set(disposition_debt_keys(records))
        baseline = _load_debt_baseline()
        allowed_raw = baseline["debt_keys"]
        assert isinstance(allowed_raw, list)
        allowed = {str(key) for key in allowed_raw}
        new_debt = sorted(current - allowed)
        if new_debt:
            sample = "\n".join(f"  - {key}" for key in new_debt[:20])
            extra = ""
            if len(new_debt) > 20:
                extra = f"\n  ... and {len(new_debt) - 20} more"
            pytest.fail(
                "New frozen-carrier disposition debt keys "
                f"({len(new_debt)} not in baseline):\n{sample}{extra}\n\n"
                "Qualify/fix the carrier, or regenerate the baseline only after "
                "review via "
                "`uv run python scripts/inventory_frozen_carrier_successors.py "
                "--update-debt-baseline`."
            )


class TestFrozenCarrierOverrideLiveness:
    def test_synthetic_override_changes_effective_disposition(self) -> None:
        heuristic = ClassRecord(
            key="synthetic.module:NormalizationCarrier",
            path="synthetic/module.py",
            line=1,
            frozen=True,
            kw_only=False,
            disposition="FACTORY_ONLY",
            heuristic_disposition="FACTORY_ONLY",
            init_false_fields=(),
            initvar_fields=(),
            has_post_init=True,
            post_init_setattr_count=1,
            has_custom_init=False,
            has_custom_new=False,
            compare_false_fields=(),
            identity_like_fields=(),
            named_successor_methods=(),
            factory_methods=(),
            replace_call_count=0,
            reasons=("post_init_setattr_normalization",),
        )
        register = ReplaceSafeRegister(
            replace_safe=("synthetic.module:NormalizationCarrier",),
            disposition_overrides={
                "synthetic.module:NormalizationCarrier": "REPLACE_SAFE",
            },
            override_reasons={
                "synthetic.module:NormalizationCarrier": "liveness: validation-only setattr",
            },
            raw={},
        )
        effective, summary = apply_disposition_overrides([heuristic], register)
        assert len(effective) == 1
        assert effective[0].heuristic_disposition == "FACTORY_ONLY"
        assert effective[0].disposition == "REPLACE_SAFE"
        assert effective[0].override_applied is True
        assert summary["overrides_applied"] == ["synthetic.module:NormalizationCarrier"]
        assert disposition_debt_keys(effective) == []
