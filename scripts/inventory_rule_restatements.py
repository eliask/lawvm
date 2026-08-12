#!/usr/bin/env python3
"""Enumerate rule restatement surfaces without creating a new rule owner.

This is the bounded A2 observation lane.  It starts from the existing
``FINDING_REGISTRY`` and probes the maintained consumers that repeat or project
its meaning: strict disposition, production liveness, codec/projection,
schema, shard ownership, and documentation.  The report is evidence only;
neither the probe list nor its JSON projection can authorize replay or strict
behavior.

The first scope is the three FI apply-guard findings covered by the A1 envelope.
The scope is intentionally small so an owner can be selected and the exact
parity obligations reviewed before any mechanical view generation is allowed.
Unknown codes and unreadable probe files fail loudly.  A missing probe anchor is
reported as a typed ``not_measured`` row rather than silently becoming an empty
success.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping, Sequence, cast

from lawvm.core.observation_registry import FINDING_REGISTRY
from lawvm.substrate.canonical_json import JsonValue


_REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ID = "lawvm.rule_restatement_inventory"
SCHEMA_VERSION = 1
CANONICAL_OWNER = "lawvm.core.observation_registry.FINDING_REGISTRY"

RestatementCategory = Literal[
    "registration",
    "strict_disposition",
    "liveness",
    "codec",
    "schema_listing",
    "shard_ownership",
    "projection",
    "documentation",
]
SurfaceStatus = Literal["measured", "not_measured"]
SurfaceRole = Literal[
    "canonical_owner",
    "derived_consumer",
    "production_witness",
    "schema_contract",
    "coverage_mapping",
    "normative_documentation",
]


def _strict_json_object(
    value: object, *, expected: set[str], context: str
) -> Mapping[str, object]:
    """Return a closed JSON object or raise a named codec diagnostic."""

    if not isinstance(value, Mapping):
        raise TypeError(
            f"{context} must be a JSON object; "
            "rule_id=rule_restatement_generated_view.codec_shape"
        )
    if any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{context} has a non-string key; "
            "rule_id=rule_restatement_generated_view.codec_shape"
        )
    body = cast(Mapping[str, object], value)
    actual = set(body)
    unknown = sorted(actual - expected)
    missing = sorted(expected - actual)
    if unknown or missing:
        raise ValueError(
            f"{context} fields do not match the closed schema; "
            f"unknown={unknown!r}, missing={missing!r}; "
            "rule_id=rule_restatement_generated_view.codec_fields"
        )
    return body


def _json_text(value: object, path: str) -> str:
    if not isinstance(value, str):
        raise TypeError(
            f"{path} must be a JSON string; "
            "rule_id=rule_restatement_generated_view.codec_type"
        )
    return value


def _json_int(value: object, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(
            f"{path} must be a JSON integer; "
            "rule_id=rule_restatement_generated_view.codec_type"
        )
    return value


def _json_text_list(value: object, path: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise TypeError(
            f"{path} must be a JSON list; "
            "rule_id=rule_restatement_generated_view.codec_type"
        )
    if any(not isinstance(item, str) for item in value):
        raise TypeError(
            f"{path} must contain only JSON strings; "
            "rule_id=rule_restatement_generated_view.codec_type"
        )
    return tuple(cast(list[str], value))


@dataclass(frozen=True, slots=True)
class SurfaceProbe:
    """One reviewed source anchor used to measure a restatement surface."""

    category: RestatementCategory
    path: str
    anchor: str
    role: SurfaceRole
    source_reason: str


@dataclass(frozen=True, slots=True)
class SurfaceEvidence:
    """Typed evidence for one category/code pair."""

    finding_code: str
    category: RestatementCategory
    path: str
    anchor: str
    role: SurfaceRole
    status: SurfaceStatus
    line: int | None
    literal_reference_lines: tuple[int, ...]
    source_reason: str
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class RuleRestatementInventory:
    """Observation-only report over one bounded finding-code scope."""

    schema_id: str
    schema_version: int
    authority: Literal["observation_only"]
    canonical_owner: str
    finding_codes: tuple[str, ...]
    surfaces: tuple[SurfaceEvidence, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        """Return the report projection; this is not a replay carrier."""

        rows: list[JsonValue] = []
        for surface in self.surfaces:
            rows.append(
                {
                    "finding_code": surface.finding_code,
                    "category": surface.category,
                    "path": surface.path,
                    "anchor": surface.anchor,
                    "role": surface.role,
                    "status": surface.status,
                    "line": surface.line,
                    "literal_reference_lines": list(surface.literal_reference_lines),
                    "source_reason": surface.source_reason,
                    "reason": surface.reason,
                }
            )
        return {
            "schema_id": self.schema_id,
            "schema_version": self.schema_version,
            "authority": self.authority,
            "canonical_owner": self.canonical_owner,
            "finding_codes": list(self.finding_codes),
            "surfaces": rows,
        }


@dataclass(frozen=True, slots=True)
class GeneratedRuleViewRow:
    """Mechanical, non-authoritative view of one canonical finding row."""

    finding_code: str
    phase: str
    family: str
    default_enforcement: str
    owner: str
    proof_categories: tuple[str, ...]
    role: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        """Return a generated projection, never an execution carrier."""

        return {
            "finding_code": self.finding_code,
            "phase": self.phase,
            "family": self.family,
            "default_enforcement": self.default_enforcement,
            "owner": self.owner,
            "proof_categories": list(self.proof_categories),
            "role": self.role,
        }

    @classmethod
    def from_jsonable(cls, value: object) -> "GeneratedRuleViewRow":
        """Decode one row with a closed, strict JSON shape.

        This is a transport codec for the observation projection only.  It does
        not create a registry entry or an execution-authorized carrier.
        Unknown/missing fields are rejected so a hand-edited projection cannot
        silently acquire a new meaning.
        """

        body = _strict_json_object(
            value,
            expected={
                "finding_code",
                "phase",
                "family",
                "default_enforcement",
                "owner",
                "proof_categories",
                "role",
            },
            context="generated rule view row",
        )
        return cls(
            finding_code=_json_text(body["finding_code"], "row.finding_code"),
            phase=_json_text(body["phase"], "row.phase"),
            family=_json_text(body["family"], "row.family"),
            default_enforcement=_json_text(
                body["default_enforcement"], "row.default_enforcement"
            ),
            owner=_json_text(body["owner"], "row.owner"),
            proof_categories=_json_text_list(
                body["proof_categories"], "row.proof_categories"
            ),
            role=_json_text(body["role"], "row.role"),
        )


@dataclass(frozen=True, slots=True)
class GeneratedRuleView:
    """Generated A2 view derived solely from ``FINDING_REGISTRY``."""

    schema_id: str
    schema_version: int
    generated: bool
    authority: Literal["observation_only"]
    canonical_owner: str
    finding_codes: tuple[str, ...]
    rows: tuple[GeneratedRuleViewRow, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema_id": self.schema_id,
            "schema_version": self.schema_version,
            "generated": self.generated,
            "authority": self.authority,
            "canonical_owner": self.canonical_owner,
            "finding_codes": list(self.finding_codes),
            "rows": [row.to_jsonable() for row in self.rows],
        }

    @classmethod
    def from_jsonable(cls, value: object) -> "GeneratedRuleView":
        """Decode and validate a generated view without creating authority.

        The decoder is intentionally stricter than a generic JSON loader: the
        schema marker, authority marker, sorted code set, row order, and every
        row's registry-derived field must agree.  This makes codec parity a
        checkable A2 obligation while keeping the registry authoritative.
        """

        body = _strict_json_object(
            value,
            expected={
                "schema_id",
                "schema_version",
                "generated",
                "authority",
                "canonical_owner",
                "finding_codes",
                "rows",
            },
            context="generated rule view",
        )
        schema_id = _json_text(body["schema_id"], "schema_id")
        if schema_id != GENERATED_VIEW_SCHEMA_ID:
            raise ValueError(
                f"generated rule view schema_id {schema_id!r} does not equal "
                f"{GENERATED_VIEW_SCHEMA_ID!r}; rule_id=rule_restatement_generated_view.schema"
            )
        schema_version = _json_int(body["schema_version"], "schema_version")
        if schema_version != GENERATED_VIEW_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported generated rule view schema_version {schema_version!r}; "
                "rule_id=rule_restatement_generated_view.schema"
            )
        generated = body["generated"]
        if generated is not True:
            raise ValueError(
                "generated rule view must carry generated=true; "
                "rule_id=rule_restatement_generated_view.generated"
            )
        authority = _json_text(body["authority"], "authority")
        if authority != "observation_only":
            raise ValueError(
                "generated rule view authority must be observation_only; "
                "rule_id=rule_restatement_generated_view.authority"
            )
        canonical_owner = _json_text(body["canonical_owner"], "canonical_owner")
        if canonical_owner != CANONICAL_OWNER:
            raise ValueError(
                f"generated rule view canonical_owner {canonical_owner!r} does not equal "
                f"{CANONICAL_OWNER!r}; rule_id=rule_restatement_generated_view.owner"
            )
        finding_codes = _json_text_list(body["finding_codes"], "finding_codes")
        if finding_codes != tuple(sorted(set(finding_codes))):
            raise ValueError(
                "generated rule view finding_codes must be sorted and unique; "
                "rule_id=rule_restatement_generated_view.order"
            )
        validated_codes = _validated_codes(finding_codes)
        raw_rows = body["rows"]
        if not isinstance(raw_rows, list):
            raise TypeError(
                "generated rule view rows must be a JSON list; "
                "rule_id=rule_restatement_generated_view.rows"
            )
        rows = tuple(GeneratedRuleViewRow.from_jsonable(row) for row in raw_rows)
        row_codes = tuple(row.finding_code for row in rows)
        if row_codes != validated_codes:
            raise ValueError(
                "generated rule view rows must have the same sorted code sequence as "
                "finding_codes; rule_id=rule_restatement_generated_view.rows"
            )
        for row in rows:
            spec = FINDING_REGISTRY[row.finding_code]
            expected = GeneratedRuleViewRow(
                finding_code=row.finding_code,
                phase=spec.phase,
                family=spec.family,
                default_enforcement=spec.default_enforcement,
                owner=spec.owner,
                proof_categories=tuple(spec.proof_categories),
                role=spec.role,
            )
            if row != expected:
                raise ValueError(
                    f"generated rule view row {row.finding_code!r} disagrees with "
                    f"{CANONICAL_OWNER}; rule_id=rule_restatement_generated_view.parity"
                )
        return cls(
            schema_id=schema_id,
            schema_version=schema_version,
            generated=True,
            authority="observation_only",
            canonical_owner=canonical_owner,
            finding_codes=validated_codes,
            rows=rows,
        )


DEFAULT_FINDING_CODES: tuple[str, ...] = (
    "APPLY.GRANULARITY_ESCALATION_AT_OP",
    "APPLY.PAYLOAD_SMUGGLING_AT_OP",
    "APPLY.UNSTATED_MIGRATION_AT_OP",
)

GENERATED_VIEW_SCHEMA_ID = "lawvm.rule_restatement_generated_view"
GENERATED_VIEW_SCHEMA_VERSION = 1


# This is an observation probe list, not a registry.  It records the existing
# owners/consumers that must be considered before A2 can generate a mechanical
# view.  A probe can be ``not_measured``; that state is deliberately visible.
SURFACE_PROBES: tuple[SurfaceProbe, ...] = (
    SurfaceProbe(
        "registration",
        "src/lawvm/core/observation_registry.py",
        "FINDING_REGISTRY",
        "canonical_owner",
        "the core registry documents itself as the single finding authority",
    ),
    SurfaceProbe(
        "strict_disposition",
        "src/lawvm/core/compile_result.py",
        'default_enforcement in ("strict_fail", "hard_fail")',
        "derived_consumer",
        "strict verdict selection reads the registered enforcement metadata",
    ),
    SurfaceProbe(
        "liveness",
        "tests/test_fi_guard_liveness.py",
        "FIRE_DRILLS",
        "production_witness",
        "FI guard-liveness drills partition blocking registry codes",
    ),
    SurfaceProbe(
        "codec",
        "src/lawvm/tools/certificate_bundle.py",
        "build_disposition_matrix",
        "derived_consumer",
        "certificate disposition rows derive from FINDING_REGISTRY",
    ),
    SurfaceProbe(
        "schema_listing",
        "notes/CERTIFICATE_SCHEMA_V0.md",
        "schema: lawvm.certificate.v0",
        "schema_contract",
        "the certificate schema is a separate documented contract",
    ),
    SurfaceProbe(
        "shard_ownership",
        "scripts/test_shard.py",
        "test_fi_guard_liveness.py",
        "coverage_mapping",
        "the shard map owns execution coverage for the liveness witness",
    ),
    SurfaceProbe(
        "projection",
        "src/lawvm/finland/replay_findings.py",
        "spec.default_enforcement",
        "derived_consumer",
        "replay findings project registry enforcement into a typed finding",
    ),
    SurfaceProbe(
        "documentation",
        "notes/LAWVM_PIPELINE_CONTRACT.md",
        "FINDING_REGISTRY",
        "normative_documentation",
        "the pipeline contract states the registry/liveness obligation",
    ),
)


def _validated_codes(codes: Sequence[str]) -> tuple[str, ...]:
    normalized = tuple(sorted(set(codes)))
    if not normalized:
        raise ValueError(
            "at least one finding code is required; "
            "rule_id=rule_restatement_inventory.scope"
        )
    unknown = tuple(code for code in normalized if code not in FINDING_REGISTRY)
    if unknown:
        raise ValueError(
            f"finding code(s) are absent from {CANONICAL_OWNER}: {list(unknown)!r}; "
            "rule_id=rule_restatement_inventory.scope"
        )
    return normalized


def _read_probe(repo_root: Path, probe: SurfaceProbe) -> str:
    path = repo_root / probe.path
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"cannot read restatement probe {path}: {type(exc).__name__}: {exc}; "
            "rule_id=rule_restatement_inventory.probe_read"
        ) from exc


def measure_surface(
    repo_root: Path,
    finding_code: str,
    probe: SurfaceProbe,
) -> SurfaceEvidence:
    """Measure one source anchor and preserve missing-anchor uncertainty."""

    text = _read_probe(repo_root, probe)
    lines = text.splitlines()
    anchor_line = next(
        (index for index, line in enumerate(lines, start=1) if probe.anchor in line),
        None,
    )
    literal_lines = tuple(
        index for index, line in enumerate(lines, start=1) if finding_code in line
    )
    if anchor_line is None:
        return SurfaceEvidence(
            finding_code=finding_code,
            category=probe.category,
            path=probe.path,
            anchor=probe.anchor,
            role=probe.role,
            status="not_measured",
            line=None,
            literal_reference_lines=literal_lines,
            source_reason=probe.source_reason,
            reason=(
                "reviewed probe anchor is absent; no empty-success interpretation "
                "is permitted"
            ),
        )
    return SurfaceEvidence(
        finding_code=finding_code,
        category=probe.category,
        path=probe.path,
        anchor=probe.anchor,
        role=probe.role,
        status="measured",
        line=anchor_line,
        literal_reference_lines=literal_lines,
        source_reason=probe.source_reason,
    )


def build_inventory(
    *, repo_root: Path = _REPO_ROOT,
    finding_codes: Sequence[str] = DEFAULT_FINDING_CODES,
) -> RuleRestatementInventory:
    """Build the bounded report from the existing canonical registry."""

    codes = _validated_codes(finding_codes)
    surfaces = tuple(
        measure_surface(repo_root, code, probe)
        for code in codes
        for probe in SURFACE_PROBES
    )
    return RuleRestatementInventory(
        schema_id=SCHEMA_ID,
        schema_version=SCHEMA_VERSION,
        authority="observation_only",
        canonical_owner=CANONICAL_OWNER,
        finding_codes=codes,
        surfaces=surfaces,
    )


def build_generated_view(
    *, finding_codes: Sequence[str] = DEFAULT_FINDING_CODES
) -> GeneratedRuleView:
    """Project canonical registry rows without introducing another owner."""

    codes = _validated_codes(finding_codes)
    rows = tuple(
        GeneratedRuleViewRow(
            finding_code=code,
            phase=FINDING_REGISTRY[code].phase,
            family=FINDING_REGISTRY[code].family,
            default_enforcement=FINDING_REGISTRY[code].default_enforcement,
            owner=FINDING_REGISTRY[code].owner,
            proof_categories=tuple(FINDING_REGISTRY[code].proof_categories),
            role=FINDING_REGISTRY[code].role,
        )
        for code in codes
    )
    return GeneratedRuleView(
        schema_id=GENERATED_VIEW_SCHEMA_ID,
        schema_version=GENERATED_VIEW_SCHEMA_VERSION,
        generated=True,
        authority="observation_only",
        canonical_owner=CANONICAL_OWNER,
        finding_codes=codes,
        rows=rows,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--code",
        dest="finding_codes",
        action="append",
        help="finding code to include (repeatable; defaults to the A1 FI scope)",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="repository root containing the reviewed source probes",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the observation-only report as deterministic JSON",
    )
    parser.add_argument(
        "--generated-view",
        action="store_true",
        help="emit the generated observation-only registry view instead of the census",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    finding_codes = args.finding_codes or DEFAULT_FINDING_CODES
    if args.generated_view:
        try:
            generated_view = build_generated_view(finding_codes=finding_codes)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(generated_view.to_jsonable(), ensure_ascii=True, sort_keys=True))
        else:
            print(
                f"schema={generated_view.schema_id}.v{generated_view.schema_version}; "
                f"generated={generated_view.generated}; authority={generated_view.authority}; "
                f"rows={len(generated_view.rows)}; canonical_owner={generated_view.canonical_owner}"
            )
        return 0
    try:
        inventory = build_inventory(repo_root=args.repo_root, finding_codes=finding_codes)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(inventory.to_jsonable(), ensure_ascii=True, sort_keys=True))
    else:
        measured = sum(surface.status == "measured" for surface in inventory.surfaces)
        total = len(inventory.surfaces)
        print(
            f"schema={inventory.schema_id}.v{inventory.schema_version}; "
            f"authority={inventory.authority}; codes={len(inventory.finding_codes)}; "
            f"surfaces_measured={measured}/{total}; canonical_owner={inventory.canonical_owner}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
