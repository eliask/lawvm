"""Shared proof-surface read model.

``EvidenceSurfaceReport`` declares what a report claims. ``ProofSurface`` is a
queryable row relation over proof/evidence/frontier/residual objects. It is a
read model only: it does not authorize replay and does not replace phase-local
compiler decisions.
"""

import hashlib
from lawvm.substrate.canonical_json import JsonValue
import json
from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import (
    require_mapping_rows,
    require_string_key_mapping,
    require_string_tuple,
)

PROOF_SURFACE_ROW_DETAIL_RULE_ID = "proof_surfaces.row_detail_mapping"
PROOF_SURFACE_SUMMARY_RULE_ID = "proof_surfaces.summary_mapping"
PROOF_SURFACE_SOURCE_WITNESS_SEQUENCE_RULE_ID = (
    "proof_surfaces.source_witness_sequence"
)
PROOF_SURFACE_REFERENCE_SEQUENCE_RULE_ID = "proof_surfaces.reference_sequence"
PROOF_SURFACE_ROW_STRING_RULE_ID = "proof_surfaces.row_string"
PROOF_SURFACE_FILTER_STRING_RULE_ID = "proof_surfaces.filter_string"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProofSurfaceRow:
    """One queryable proof-surface row."""

    row_id: str
    subject_id: str
    row_kind: str
    proof_status: str
    source_refs: tuple[str, ...] = ()
    witness_refs: tuple[str, ...] = ()
    assertion_refs: tuple[str, ...] = ()
    proof_refs: tuple[str, ...] = ()
    authorization_ref: str = ""
    residual_refs: tuple[str, ...] = ()
    frontier_ref: str = ""
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "row_id", _required_string("row_id", self.row_id, owner="ProofSurfaceRow"))
        object.__setattr__(self, "subject_id", _required_string("subject_id", self.subject_id, owner="ProofSurfaceRow"))
        object.__setattr__(self, "row_kind", _required_string("row_kind", self.row_kind, owner="ProofSurfaceRow"))
        object.__setattr__(self, "proof_status", _required_string("proof_status", self.proof_status, owner="ProofSurfaceRow"))
        object.__setattr__(self, "source_refs", _string_tuple("source_refs", self.source_refs))
        object.__setattr__(self, "witness_refs", _string_tuple("witness_refs", self.witness_refs))
        object.__setattr__(self, "assertion_refs", _string_tuple("assertion_refs", self.assertion_refs))
        object.__setattr__(self, "proof_refs", _string_tuple("proof_refs", self.proof_refs))
        object.__setattr__(
            self,
            "authorization_ref",
            _optional_string("authorization_ref", self.authorization_ref, owner="ProofSurfaceRow"),
        )
        object.__setattr__(self, "residual_refs", _string_tuple("residual_refs", self.residual_refs))
        object.__setattr__(
            self,
            "frontier_ref",
            _optional_string("frontier_ref", self.frontier_ref, owner="ProofSurfaceRow"),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="ProofSurfaceRow",
            field_name="detail",
            rule_id=PROOF_SURFACE_ROW_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    def to_dict(self) -> dict[str, WireValue]:
        payload: dict[str, WireValue] = {
            "row_id": self.row_id,
            "subject_id": self.subject_id,
            "row_kind": self.row_kind,
            "proof_status": self.proof_status,
            "source_refs": list(self.source_refs),
            "witness_refs": list(self.witness_refs),
            "assertion_refs": list(self.assertion_refs),
            "proof_refs": list(self.proof_refs),
            "residual_refs": list(self.residual_refs),
            "detail": _wire_mapping(self.detail, path="ProofSurfaceRow.detail"),
        }
        if self.authorization_ref:
            payload["authorization_ref"] = self.authorization_ref
        if self.frontier_ref:
            payload["frontier_ref"] = self.frontier_ref
        return payload


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProofSurface:
    """Typed queryable surface over proof rows."""

    surface_id: str
    surface_kind: str
    jurisdiction: str
    source_bundle_hash: str = ""
    profile_id: str = ""
    graph_snapshot_hash: str = ""
    generated_at: str = ""
    claim_flags: Mapping[str, bool] = field(default_factory=FrozenDict)
    summary: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    rows: tuple[ProofSurfaceRow, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "surface_id", _required_string("surface_id", self.surface_id))
        object.__setattr__(
            self,
            "surface_kind",
            _required_string("surface_kind", self.surface_kind),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "source_bundle_hash",
            _optional_string("source_bundle_hash", self.source_bundle_hash),
        )
        object.__setattr__(
            self,
            "profile_id",
            _optional_string("profile_id", self.profile_id),
        )
        object.__setattr__(
            self,
            "graph_snapshot_hash",
            _optional_string("graph_snapshot_hash", self.graph_snapshot_hash),
        )
        object.__setattr__(
            self,
            "generated_at",
            _optional_string("generated_at", self.generated_at),
        )
        if not isinstance(self.claim_flags, Mapping):
            raise ValueError("ProofSurface.claim_flags must be a mapping")
        object.__setattr__(self, "claim_flags", freeze_mapping(_claim_flags(self.claim_flags, strict=True)))
        summary = require_string_key_mapping(
            self.summary,
            owner="ProofSurface",
            field_name="summary",
            rule_id=PROOF_SURFACE_SUMMARY_RULE_ID,
        )
        if not isinstance(self.rows, tuple):
            raise TypeError("ProofSurface.rows must be a tuple")
        rows = self.rows
        if not all(isinstance(row, ProofSurfaceRow) for row in rows):
            raise ValueError("ProofSurface.rows must contain ProofSurfaceRow objects")
        duplicate_row_ids = _duplicate_values(tuple(row.row_id for row in rows))
        if duplicate_row_ids:
            duplicates = ", ".join(duplicate_row_ids)
            raise ValueError(f"ProofSurface.rows must have unique row_id values: {duplicates}")
        object.__setattr__(self, "summary", freeze_mapping(summary))
        object.__setattr__(self, "rows", rows)

    def to_dict(self) -> dict[str, WireValue]:
        payload: dict[str, WireValue] = {
            "surface_id": self.surface_id,
            "surface_kind": self.surface_kind,
            "jurisdiction": self.jurisdiction,
            "source_bundle_hash": self.source_bundle_hash,
            "profile_id": self.profile_id,
            "graph_snapshot_hash": self.graph_snapshot_hash,
            "generated_at": self.generated_at,
            "claim_flags": _wire_mapping(self.claim_flags, path="ProofSurface.claim_flags"),
            "summary": _wire_mapping(self.summary, path="ProofSurface.summary"),
            "rows": [row.to_dict() for row in self.rows],
        }
        return {key: value for key, value in payload.items() if value not in ("", None)}


def proof_surface_from_evidence_report(
    report: EvidenceSurfaceReport | Mapping[str, JsonValue],
    *,
    surface_id: str = "",
    surface_kind: str = "",
    source_bundle_hash: str = "",
    profile_id: str = "",
    graph_snapshot_hash: str = "",
    generated_at: str = "",
) -> ProofSurface:
    """Build a queryable proof surface from an evidence report envelope."""
    data = report.to_dict() if isinstance(report, EvidenceSurfaceReport) else dict(report)
    report_kind = _required_report_string(data, "report_kind")
    jurisdiction = _required_report_string(data, "jurisdiction")
    filters = _report_mapping(data, "filters")
    summary = _report_mapping(data, "summary")
    rows_value = data.get("rows")
    rows = tuple(
        _proof_surface_row_from_mapping(
            row,
            report_kind=report_kind,
            index=index,
        )
        for index, row in enumerate(
            require_mapping_rows(
                rows_value,
                owner="ProofSurface",
                field_name="rows",
                allow_single_mapping=False,
            ),
            start=1,
        )
    )
    return ProofSurface(
        surface_id=surface_id or _default_surface_id(data),
        surface_kind=surface_kind or report_kind,
        jurisdiction=jurisdiction,
        source_bundle_hash=source_bundle_hash,
        profile_id=profile_id or _filter_string(filters, "profile"),
        graph_snapshot_hash=graph_snapshot_hash,
        generated_at=generated_at,
        claim_flags=_report_claim_flags(data),
        summary=summary,
        rows=rows,
    )


def _proof_surface_row_from_mapping(
    row: Mapping[str, JsonValue],
    *,
    report_kind: str,
    index: int,
) -> ProofSurfaceRow:
    row_kind = _first_present(row, ("surface", "row_kind")) or report_kind
    candidate_set_row_id = _candidate_set_scoped_row_id(row)
    row_id = _first_present(
        row,
        (
            "row_id",
            "proof_id",
            "work_item_id",
            "residual_id",
        ),
    ) or candidate_set_row_id or _first_present(
        row,
        (
            "authorization_rule_id",
            "candidate_set_kind",
        ),
    ) or _stable_row_id(report_kind, index, row)
    return ProofSurfaceRow(
        row_id=row_id,
        subject_id=_row_subject_id(row, row_id=row_id),
        row_kind=row_kind,
        proof_status=_row_status(row),
        source_refs=_source_refs(row),
        witness_refs=_refs(row, ("witness_ref", "witness_refs")),
        assertion_refs=_refs(row, ("assertion_ref", "assertion_refs", "assertion_id")),
        proof_refs=_refs(row, ("proof_ref", "proof_refs", "proof_id")),
        authorization_ref=_first_present(
            row,
            ("authorization_ref", "authorization_rule_id", "policy_id"),
        ),
        residual_refs=_refs(row, ("residual_ref", "residual_refs", "residual_id")),
        frontier_ref=_first_present(row, ("frontier_ref", "work_item_id")),
        detail=row,
    )


def _row_subject_id(row: Mapping[str, JsonValue], *, row_id: str) -> str:
    return _first_present(
        row,
        (
            "subject_id",
            "source_artifact_id",
            "statute_id",
            "source_statute",
            "artifact_id",
            "source",
        ),
    ) or row_id


def _row_status(row: Mapping[str, JsonValue]) -> str:
    return _first_present(
        row,
        (
            "row_status",
            "status",
            "boundary_proof_status",
            "proof_status",
            "projection_status",
            "binding_status",
            "elaboration_status",
            "acquisition_status",
            "attestation_status",
            "admission_status",
            "evidence_status",
            "phase_status",
            "capability_status",
            "parse_status",
            "closure_status",
            "authorization_status",
            "frontier_status",
            "completeness_status",
            "strict_disposition",
        ),
    ) or "reported"


def _candidate_set_scoped_row_id(row: Mapping[str, JsonValue]) -> str:
    candidate_set_kind = _row_string(row, "candidate_set_kind")
    scope_id = _row_string(row, "scope_id")
    if not candidate_set_kind or not scope_id:
        return ""
    completeness_status = _row_string(row, "completeness_status")
    digest_payload = {
        "candidate_set_kind": candidate_set_kind,
        "scope_id": scope_id,
        "completeness_status": completeness_status,
    }
    digest = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()[:16]
    return f"candidate-set:{digest}"


def _source_refs(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    refs = list(
        _refs(
            row,
            ("source_ref", "source_refs", "source", "source_statute"),
            allow_mappings=("source",),
        )
    )
    if _is_source_witness_mapping(row):
        refs.extend(_source_witness_refs(row))
    for witness in _nested_source_witnesses(row):
        refs.extend(_source_witness_refs(witness))
    return tuple(dict.fromkeys(refs))


def _nested_source_witnesses(row: Mapping[str, JsonValue]) -> tuple[Mapping[str, JsonValue], ...]:
    """Return nested source witnesses carried by common report-edge row shapes."""

    witnesses: list[Mapping[str, JsonValue]] = []
    for key, value in row.items():
        if key.endswith("source_witness") and isinstance(value, Mapping):
            witnesses.append(value)
    if "source_witnesses" not in row:
        return tuple(witnesses)
    source_witnesses = row["source_witnesses"]
    if not isinstance(source_witnesses, (list, tuple)):
        raise TypeError(
            "ProofSurface.source_witnesses must be a list/tuple of mappings; "
            f"rule_id={PROOF_SURFACE_SOURCE_WITNESS_SEQUENCE_RULE_ID}"
        )
    for index, witness in enumerate(source_witnesses):
        if not isinstance(witness, Mapping):
            raise TypeError(
                f"ProofSurface.source_witnesses[{index}] must be a mapping; "
                f"rule_id={PROOF_SURFACE_SOURCE_WITNESS_SEQUENCE_RULE_ID}"
            )
        witnesses.append(witness)
    return tuple(witnesses)


def _is_source_witness_mapping(row: Mapping[str, JsonValue]) -> bool:
    """Identify rows that are already flattened ``SourceWitness`` mappings."""

    if _row_string(row, "source_role"):
        return True
    surface = _first_present(row, ("surface", "row_kind"))
    return surface.endswith("source_witness") or surface == "source_witness"


def _source_witness_refs(witness: Mapping[str, JsonValue]) -> tuple[str, ...]:
    refs: list[str] = []
    for key in ("artifact_id", "source_unit_id", "locator", "source_path"):
        value = _row_string(witness, key)
        if value:
            refs.append(value)
    return tuple(dict.fromkeys(refs))


def _refs(
    row: Mapping[str, JsonValue],
    keys: tuple[str, ...],
    *,
    allow_mappings: tuple[str, ...] = (),
) -> tuple[str, ...]:
    refs: list[str] = []
    for key in keys:
        value = row.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            if value:
                refs.append(value)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                if not isinstance(item, str):
                    raise TypeError(
                        f"ProofSurface.{key} must contain strings; "
                        f"invalid index={index}; "
                        f"rule_id={PROOF_SURFACE_REFERENCE_SEQUENCE_RULE_ID}"
                    )
                if not item.strip():
                    raise ValueError(
                        f"ProofSurface.{key}[{index}] must be non-blank; "
                        f"rule_id={PROOF_SURFACE_REFERENCE_SEQUENCE_RULE_ID}"
                    )
                refs.append(item)
        elif isinstance(value, Mapping) and key in allow_mappings:
            continue
        elif isinstance(value, Mapping):
            raise TypeError(f"ProofSurface.{key} must be a string or sequence of strings")
        else:
            raise TypeError(f"ProofSurface.{key} must be a string or sequence of strings")
    return tuple(dict.fromkeys(refs))


def _first_present(row: Mapping[str, JsonValue], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = _row_string(row, key, allow_mappings=("source",))
        if value:
            return value
    return ""


def _row_string(
    row: Mapping[str, JsonValue],
    key: str,
    *,
    allow_mappings: tuple[str, ...] = (),
) -> str:
    """Read an optional row identifier without stringifying malformed data."""

    if key not in row or row[key] is None:
        return ""
    value = row[key]
    if isinstance(value, Mapping) and key in allow_mappings:
        return ""
    if not isinstance(value, str):
        raise TypeError(
            f"ProofSurface.{key} must be a string; "
            f"rule_id={PROOF_SURFACE_ROW_STRING_RULE_ID}"
        )
    if value and not value.strip():
        raise ValueError(
            f"ProofSurface.{key} must be non-blank; "
            f"rule_id={PROOF_SURFACE_ROW_STRING_RULE_ID}"
        )
    return value


def _filter_string(filters: Mapping[str, JsonValue], key: str) -> str:
    """Read an optional report filter without stringifying malformed data."""

    value = filters.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(
            f"ProofSurface.filters.{key} must be a string; "
            f"rule_id={PROOF_SURFACE_FILTER_STRING_RULE_ID}"
        )
    if value and not value.strip():
        raise ValueError(
            f"ProofSurface.filters.{key} must be non-blank; "
            f"rule_id={PROOF_SURFACE_FILTER_STRING_RULE_ID}"
        )
    return value


def _default_surface_id(data: Mapping[str, JsonValue]) -> str:
    jurisdiction = str(data.get("jurisdiction") or "unknown")
    report_kind = str(data.get("report_kind") or "evidence_surface_report")
    filters = _mapping(data.get("filters"))
    filter_suffix = json.dumps(filters, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(filter_suffix.encode("utf-8")).hexdigest()[:16]
    return f"{jurisdiction}:{report_kind}:{digest}"


def _stable_row_id(report_kind: str, index: int, row: Mapping[str, JsonValue]) -> str:
    payload = json.dumps(
        to_wire_jsonable(row, path="ProofSurface.row_identity"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"{report_kind}:row:{index}:{digest}"


def _mapping(value: JsonValue | None) -> Mapping[str, JsonValue]:
    return value if isinstance(value, Mapping) else {}


def _required_report_string(data: Mapping[str, JsonValue], field_name: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str):
        raise TypeError(f"ProofSurface.report.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"ProofSurface.report.{field_name} is required")
    return text


def _report_mapping(data: Mapping[str, JsonValue], field_name: str) -> Mapping[str, JsonValue]:
    value = data[field_name] if field_name in data else {}
    if not isinstance(value, Mapping):
        raise TypeError(f"ProofSurface.report.{field_name} must be a mapping")
    return value


def _report_claim_flags(data: Mapping[str, JsonValue]) -> Mapping[str, bool]:
    return _claim_flags(data, strict=True)


def _claim_flags(
    values: Mapping[str, JsonValue],
    *,
    strict: bool = False,
) -> Mapping[str, bool]:
    flags: dict[str, bool] = {}
    for key in (
        "replay_claims",
        "canonical_effect_claims",
        "candidate_effect_claims",
        "dry_run_claims",
        "agreement_claims",
    ):
        value = values.get(key)
        if value is None:
            value = False
        if strict and not isinstance(value, bool):
            raise TypeError(f"ProofSurface.claim_flags.{key} must be boolean")
        flags[key] = value if isinstance(value, bool) else bool(value)
    return flags


def _duplicate_values(values: JsonValue | None) -> tuple[str, ...]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    if values is None:
        return ()
    if not isinstance(values, (list, tuple)):
        raise TypeError("ProofSurface duplicate check requires a sequence")
    for value in values:
        text = str(value)
        if text in seen:
            duplicates.add(text)
        seen.add(text)
    return tuple(sorted(duplicates))


def _required_string(
    field_name: str,
    value: JsonValue | None,
    *,
    owner: str = "ProofSurface",
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{owner}.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"{owner}.{field_name} is required")
    return text


def _optional_string(
    field_name: str,
    value: JsonValue | None,
    *,
    owner: str = "ProofSurface",
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{owner}.{field_name} must be a string")
    return value


def _string_tuple(field_name: str, values: JsonValue | None) -> tuple[str, ...]:
    return require_string_tuple(
        values,
        subject=f"ProofSurfaceRow.{field_name}",
        rule_id=PROOF_SURFACE_REFERENCE_SEQUENCE_RULE_ID,
    )


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project proof-surface mappings through the exact wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
