"""Typed, observation-only envelope metadata for three FI apply guard drills.

The envelope driver owns only the repeated outer obligations: phase/family,
registry blocking polarity, stable drill identity, and production-entrypoint
receipt.  The existing drill functions remain the semantic witnesses and keep
their bespoke state factories and negative assertions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, cast

import tests.test_fi_guard_liveness as fire_drills

from lawvm.core.observation_registry import FINDING_REGISTRY


_REPO_ROOT = Path(__file__).resolve().parents[1]
_MANIFEST_PATH = _REPO_ROOT / "tests/data/fi_apply_guard_envelopes_v1.json"
MANIFEST_SCHEMA = "lawvm.fi.apply_guard_envelopes"
MANIFEST_VERSION = 1
PRODUCTION_ENTRYPOINT = (
    "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority"
)

EnvelopeStatus = Literal["pass"]


@dataclass(frozen=True, slots=True)
class ApplyGuardEnvelope:
    """The repeated, non-semantic wrapper around one existing fire-drill."""

    finding_code: str
    drill_function: str
    phase: Literal["apply"]
    family: Literal["per_op_apply_gate"]
    expected_blocking: bool
    witness_class: str
    production_entrypoint: str


@dataclass(frozen=True, slots=True)
class ApplyGuardEnvelopeResult:
    """A closure receipt; the drill remains the deciding semantic assertion."""

    finding_code: str
    drill_function: str
    status: EnvelopeStatus
    expected_blocking: bool
    registry_enforcement: str
    production_entrypoint: str


_DRILLS: dict[str, Callable[[], None]] = {
    "drill_granularity_escalation_at_op_apply_lane": fire_drills.drill_granularity_escalation_at_op_apply_lane,
    "drill_payload_smuggling_at_op_apply_lane": fire_drills.drill_payload_smuggling_at_op_apply_lane,
    "drill_unstated_migration_at_op_apply_lane": fire_drills.drill_unstated_migration_at_op_apply_lane,
}


def _required_string(value: object, *, field: str, row: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"manifest entries[{row}].{field} must be a non-empty string; "
            "rule_id=fi_apply_guard_envelope_manifest"
        )
    return value.strip()


def _required_bool(value: object, *, field: str, row: int) -> bool:
    if type(value) is not bool:
        raise ValueError(
            f"manifest entries[{row}].{field} must be a boolean; "
            "rule_id=fi_apply_guard_envelope_manifest"
        )
    return value


def _load_manifest(path: Path = _MANIFEST_PATH) -> tuple[ApplyGuardEnvelope, ...]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"cannot load FI apply guard envelope manifest {path}; "
            f"rule_id=fi_apply_guard_envelope_manifest; {type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):
        raise ValueError(
            "FI apply guard envelope manifest must be a JSON object; "
            "rule_id=fi_apply_guard_envelope_manifest"
        )
    fields = cast(dict[str, object], raw)
    if fields.get("schema_id") != MANIFEST_SCHEMA or fields.get("schema_version") != MANIFEST_VERSION:
        raise ValueError(
            "FI apply guard envelope manifest schema mismatch; "
            "rule_id=fi_apply_guard_envelope_manifest"
        )
    entries = fields.get("entries")
    if not isinstance(entries, list):
        raise ValueError(
            "FI apply guard envelope manifest entries must be a list; "
            "rule_id=fi_apply_guard_envelope_manifest"
        )
    result: list[ApplyGuardEnvelope] = []
    for row, raw_entry in enumerate(entries):
        if not isinstance(raw_entry, dict) or not all(
            isinstance(key, str) for key in raw_entry
        ):
            raise ValueError(
                f"manifest entries[{row}] must be an object; "
                "rule_id=fi_apply_guard_envelope_manifest"
            )
        entry = cast(dict[str, object], raw_entry)
        phase = _required_string(entry.get("phase"), field="phase", row=row)
        family = _required_string(entry.get("family"), field="family", row=row)
        production_entrypoint = _required_string(
            entry.get("production_entrypoint"), field="production_entrypoint", row=row
        )
        if phase != "apply" or family != "per_op_apply_gate":
            raise ValueError(
                f"manifest entries[{row}] has unsupported phase/family; "
                "rule_id=fi_apply_guard_envelope_manifest"
            )
        if production_entrypoint != PRODUCTION_ENTRYPOINT:
            raise ValueError(
                f"manifest entries[{row}] names a non-canonical production entrypoint; "
                "rule_id=fi_apply_guard_envelope_manifest"
            )
        result.append(
            ApplyGuardEnvelope(
                finding_code=_required_string(
                    entry.get("finding_code"), field="finding_code", row=row
                ),
                drill_function=_required_string(
                    entry.get("drill_function"), field="drill_function", row=row
                ),
                phase=cast(Literal["apply"], phase),
                family=cast(Literal["per_op_apply_gate"], family),
                expected_blocking=_required_bool(
                    entry.get("expected_blocking"), field="expected_blocking", row=row
                ),
                witness_class=_required_string(
                    entry.get("witness_class"), field="witness_class", row=row
                ),
                production_entrypoint=production_entrypoint,
            )
        )
    return tuple(result)


def run_envelope(envelope: ApplyGuardEnvelope) -> ApplyGuardEnvelopeResult:
    """Run an existing production-path drill after validating its outer envelope."""

    spec = FINDING_REGISTRY.get(envelope.finding_code)
    if spec is None:
        raise ValueError(
            f"envelope names unregistered finding {envelope.finding_code!r}; "
            "rule_id=fi_apply_guard_envelope.registry"
        )
    drill = _DRILLS.get(envelope.drill_function)
    if drill is None:
        raise ValueError(
            f"envelope names an unmanaged drill {envelope.drill_function!r}; "
            "rule_id=fi_apply_guard_envelope.drill"
        )
    registry_blocking = spec.default_enforcement in ("hard_fail", "strict_fail")
    if registry_blocking != envelope.expected_blocking:
        raise ValueError(
            f"envelope blocking polarity disagrees with registry for "
            f"{envelope.finding_code}; rule_id=fi_apply_guard_envelope.polarity"
        )
    drill()
    return ApplyGuardEnvelopeResult(
        finding_code=envelope.finding_code,
        drill_function=envelope.drill_function,
        status="pass",
        expected_blocking=envelope.expected_blocking,
        registry_enforcement=spec.default_enforcement,
        production_entrypoint=envelope.production_entrypoint,
    )


def load_envelopes(path: Path = _MANIFEST_PATH) -> tuple[ApplyGuardEnvelope, ...]:
    """Load the small declared envelope set for the test-facing owner."""

    return _load_manifest(path)
