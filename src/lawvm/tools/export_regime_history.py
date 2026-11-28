"""Export a branch/merge-capable, projection-only regime-history descriptor.

This exporter composes validated transition-graph projections and an explicit,
witnessed edge dossier.  It never infers a regime from titles,
dates, or text similarity, and it never writes a synthetic replay database.
The resulting JSON is intentionally separate from ``statute-family.v1``: the
older artifact remains a compact linear compatibility projection, while this
descriptor preserves many-to-many transition endpoints and scoped effects.
"""

import argparse
import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from collections.abc import Iterable

from lawvm.core.regime_history import (
    ClaimBoundary,
    ComponentSnapshotRef,
    CorrespondenceBasis,
    CorrespondenceDisposition,
    CrossWorkComparison,
    CrossWorkCorrespondenceAssertion,
    ComparisonAccount,
    RelationAxis,
    RegimeTransition,
    RegimeTransitionEffect,
    RegimeTransitionGraph,
    RegimeWork,
    TransitionDisposition,
    TransitionSubject,
    regime_graph_to_dict,
)
from lawvm.core.statute_family import (
    FamilyMatch,
    FamilyMatchStatus,
    FamilyTransitionEffect,
    compare_segment_nodes,
    rank_cross_work_correspondence,
)
from lawvm.contracts import WireValue
from lawvm.tools.export_statute_family import (
    BaselineArtifact,
    StatuteFamilyExportError,
    _resolve_edge_endpoint,
    read_baseline,
)

REGIME_GRAPH_SCHEMA_VERSION = "lawvm.regime_transition_graph.v1"
_LEGACY_EFFECT_KINDS = frozenset(
    {
        FamilyTransitionEffect.SAVINGS_RULE,
        FamilyTransitionEffect.LEGACY_EFFECT_CONVERSION,
        FamilyTransitionEffect.DELEGATED_INSTRUMENT_CONTINUATION,
        FamilyTransitionEffect.PERMIT_CONTINUATION,
        FamilyTransitionEffect.DECISION_CONTINUATION,
        FamilyTransitionEffect.PENDING_PROCEEDING_CONTINUATION,
        FamilyTransitionEffect.APPLICATION_TO_OLD_FACTS,
    }
)


@dataclass(frozen=True, slots=True)
class _RegimeEffectSpec:
    effect: FamilyTransitionEffect
    source_subjects: tuple[TransitionSubject, ...]
    target_subjects: tuple[TransitionSubject, ...]
    valid_from: dt.date
    effective_until: dt.date | None
    disposition: TransitionDisposition
    rule_id: str
    witness_ids: tuple[str, ...]
    claim: ClaimBoundary
    scope: str


@dataclass(frozen=True, slots=True)
class _RegimeEdgeSpec:
    predecessor_work_ids: tuple[str, ...]
    successor_work_ids: tuple[str, ...]
    effective_from: dt.date
    disposition: TransitionDisposition
    witness_ids: tuple[str, ...]
    witness_text: str
    rule_id: str
    effects: tuple[_RegimeEffectSpec, ...] = ()
    comparison: CrossWorkComparison | None = None


def export_regime_history(
    *,
    regime_id: str,
    title: str,
    segment_specs: Iterable[tuple[str, str | Path]],
    edge_path: str | Path,
    out_path: str | Path,
) -> dict[str, WireValue]:
    """Compose explicit segment artifacts into one regime descriptor."""

    if not isinstance(regime_id, str) or not regime_id.strip():
        raise StatuteFamilyExportError("regime_id must be non-empty")
    if not isinstance(title, str) or not title.strip():
        raise StatuteFamilyExportError("regime title must be non-empty")
    specs = tuple((work_id.strip(), Path(path)) for work_id, path in segment_specs)
    if not specs:
        raise StatuteFamilyExportError("at least one --segment WORK_ID=PATH is required")
    baselines = _load_baselines(specs)
    edges = _read_regime_edges(edge_path, baselines)
    graph = _build_graph(regime_id, title, baselines, edges)
    payload = regime_graph_to_dict(graph)
    payload["artifact_kind"] = "regime_history"
    payload["source_schema"] = REGIME_GRAPH_SCHEMA_VERSION
    payload["comparisons"] = [
        transition["comparison"]
        for transition in cast(list[dict[str, WireValue]], payload.get("transitions", []))
        if transition.get("comparison") is not None
    ]
    payload["segment_artifacts"] = [
        {"work_id": baseline.work_id, "artifact": baseline.artifact}
        for baseline in baselines
    ]
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def _load_baselines(specs: tuple[tuple[str, Path], ...]) -> tuple[BaselineArtifact, ...]:
    baselines: list[BaselineArtifact] = []
    seen: set[str] = set()
    for specified, path in specs:
        if specified in seen:
            raise StatuteFamilyExportError(f"duplicate regime work id {specified!r}")
        baseline = read_baseline(path, allow_legacy_v1=True)
        if specified != baseline.work_id:
            raise StatuteFamilyExportError(
                f"segment id {specified!r} does not match artifact meta.statute_id {baseline.work_id!r}"
            )
        seen.add(specified)
        baselines.append(baseline)
    return tuple(baselines)


def _read_regime_edges(
    path: str | Path,
    baselines: tuple[BaselineArtifact, ...],
) -> tuple[_RegimeEdgeSpec, ...]:
    """Read pairwise or many-endpoint witnessed transition rows.

    The compact family exporter accepts only the canonical pairwise edge
    carrier.  A regime graph additionally accepts explicit
    ``predecessor_work_ids``/``successor_work_ids`` arrays, preserving
    branches and merges instead of flattening them by iteration order.  The
    array form is still a source/evidence projection; no text or title-based
    edge is inferred here.
    """

    edge_path = Path(path)
    if not edge_path.is_file():
        raise StatuteFamilyExportError(f"successor-edge JSONL does not exist: {edge_path}")
    try:
        raw_lines = edge_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise StatuteFamilyExportError(f"cannot read successor-edge JSONL {edge_path}: {exc}") from exc
    rows: list[tuple[int, dict[str, object]]] = []
    for line_no, raw in enumerate(raw_lines, 1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} is invalid: {exc.msg}") from exc
        if not isinstance(value, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} must be an object")
        row = cast(dict[str, object], value)
        if any(key in row for key in {
            "repealing_work_id", "promotion_witness_id", "promotion_witness_text",
            "promotion_rule_id", "candidate_status", "promotion_status",
            "claim_status", "validator_status",
        }):
            raise StatuteFamilyExportError(
                "regime edge JSONL must contain promoted witnessed edges; promotion claims/candidates "
                f"need the FI promotion gate first (line {line_no})"
            )
        rows.append((line_no, row))
    if not rows:
        return ()
    result: list[_RegimeEdgeSpec] = []
    segment_ids = {baseline.work_id for baseline in baselines}
    for line_no, row in rows:
        result.append(_parse_regime_edge_row(row, line_no, segment_ids))
    return tuple(result)


def _parse_regime_edge_row(
    row: dict[str, object],
    line_no: int,
    segment_ids: set[str],
) -> _RegimeEdgeSpec:
    predecessor_ids = _endpoint_ids(row, "predecessor_work_ids", "predecessor_work_id", line_no)
    successor_ids = _endpoint_ids(row, "successor_work_ids", "successor_work_id", line_no)
    predecessor_ids = tuple(_resolve_edge_endpoint(value, segment_ids, endpoint="predecessor_work_id") for value in predecessor_ids)
    successor_ids = tuple(_resolve_edge_endpoint(value, segment_ids, endpoint="successor_work_id") for value in successor_ids)
    if set(predecessor_ids) & set(successor_ids):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} reuses a work on both transition sides")
    effective_raw = _required_row_text(row, "effective_from", line_no)
    try:
        effective = dt.date.fromisoformat(effective_raw)
    except ValueError as exc:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} effective_from must be an ISO date") from exc
    disposition = _parse_disposition(row.get("transition_status", row.get("disposition", "source_explicit")), line_no)
    witness_ids = _witness_ids(row, line_no, disposition)
    witness_text = _required_row_text(row, "witness_text", line_no)
    rule_id = _optional_row_text(row, "rule_id", line_no) or "fi.reference_successor.witnessed_edge"
    effects = _parse_regime_effects(
        row.get("effects", ()),
        row.get("effect_evidence", ()),
        line_no=line_no,
        effective_from=effective,
        disposition=disposition,
        rule_id=rule_id,
        predecessor_ids=predecessor_ids,
        successor_ids=successor_ids,
        edge_witness_ids=witness_ids,
    )
    comparison = _parse_comparison(
        row.get("comparison", row.get("correspondences")), line_no, effective
    )
    return _RegimeEdgeSpec(
        predecessor_work_ids=predecessor_ids,
        successor_work_ids=successor_ids,
        effective_from=effective,
        disposition=disposition,
        witness_ids=witness_ids,
        witness_text=witness_text,
        rule_id=rule_id,
        effects=effects,
        comparison=comparison,
    )


def _endpoint_ids(
    row: dict[str, object], array_key: str, scalar_key: str, line_no: int,
) -> tuple[str, ...]:
    if array_key in row:
        raw = row[array_key]
        if not isinstance(raw, list) or not raw:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} field {array_key} must be a non-empty string array")
        values = tuple(_required_text(value, f"{array_key}[]", line_no) for value in raw)
    else:
        values = (_required_row_text(row, scalar_key, line_no),)
    if len(set(values)) != len(values):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} field {array_key} contains duplicate endpoints")
    return values


def _required_text(value: object, field: str, line_no: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} field {field} must be non-empty text")
    return value.strip()


def _required_row_text(row: dict[str, object], field: str, line_no: int) -> str:
    return _required_text(row.get(field), field, line_no)


def _optional_row_text(row: dict[str, object], field: str, line_no: int) -> str | None:
    value = row.get(field)
    if value is None:
        return None
    return _required_text(value, field, line_no)


def _parse_disposition(value: object, line_no: int) -> TransitionDisposition:
    if not isinstance(value, str):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} transition disposition must be text")
    try:
        return TransitionDisposition(value)
    except ValueError as exc:
        raise StatuteFamilyExportError(
            f"edge JSONL line {line_no} has unknown transition disposition {value!r}"
        ) from exc


def _witness_ids(
    row: dict[str, object], line_no: int, disposition: TransitionDisposition,
) -> tuple[str, ...]:
    if "witness_ids" in row:
        raw = row["witness_ids"]
        if not isinstance(raw, list):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} witness_ids must be a string array")
        result = tuple(_required_text(value, "witness_ids[]", line_no) for value in raw)
    else:
        result = (_required_row_text(row, "witness_id", line_no),)
    if disposition.authoritative and not result:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} authoritative transition needs a witness")
    return result


def _parse_regime_effects(
    raw_effects: object,
    raw_evidence: object,
    *,
    line_no: int,
    effective_from: dt.date,
    disposition: TransitionDisposition,
    rule_id: str,
    predecessor_ids: tuple[str, ...],
    successor_ids: tuple[str, ...],
    edge_witness_ids: tuple[str, ...],
) -> tuple[_RegimeEffectSpec, ...]:
    if raw_effects is None or raw_effects == ():
        raw_effects = []
    if not isinstance(raw_effects, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects must be an array")
    evidence_rows: list[dict[str, object]] = []
    if raw_evidence is None or raw_evidence == ():
        raw_evidence = []
    if not isinstance(raw_evidence, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} effect_evidence must be an array")
    for index, raw in enumerate(raw_evidence):
        if not isinstance(raw, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effect_evidence[{index}] must be an object")
        evidence_rows.append(cast(dict[str, object], raw))
    effects: list[_RegimeEffectSpec] = []
    for index, raw in enumerate(raw_effects):
        if isinstance(raw, str):
            try:
                effect = FamilyTransitionEffect(raw)
            except ValueError as exc:
                raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[{index}] has unknown effect {raw!r}") from exc
            matching = [row for row in evidence_rows if row.get("effect") == raw]
            if not matching:
                raise StatuteFamilyExportError(
                    f"edge JSONL line {line_no} declared effect {raw!r} lacks effect-specific evidence"
                )
            first = matching[0]
            effect_disposition = _parse_disposition(first.get("disposition", disposition.value), line_no)
            first_witnesses = first.get("witness_ids")
            witness_ids = (
                tuple(
                    _required_text(item, "effect_evidence.witness_ids[]", line_no)
                    for item in first_witnesses
                )
                if isinstance(first_witnesses, list)
                else (_required_text(first.get("witness_id"), "effect_evidence.witness_id", line_no),)
            )
            effects.append(_effect_spec(
                effect=effect,
                raw=first,
                line_no=line_no,
                effective_from=effective_from,
                disposition=effect_disposition,
                rule_id=rule_id,
                predecessor_ids=predecessor_ids,
                successor_ids=successor_ids,
                witness_ids=witness_ids,
            ))
            continue
        if not isinstance(raw, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[{index}] must be a string or object")
        effect_row = cast(dict[str, object], raw)
        effect_value = _required_text(effect_row.get("effect"), f"effects[{index}].effect", line_no)
        try:
            effect = FamilyTransitionEffect(effect_value)
        except ValueError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[{index}] has unknown effect {effect_value!r}") from exc
        effects.append(_effect_spec(
            effect=effect,
            raw=effect_row,
            line_no=line_no,
            effective_from=effective_from,
            disposition=_parse_disposition(effect_row.get("disposition", disposition.value), line_no),
            rule_id=_optional_row_text(effect_row, "rule_id", line_no) or rule_id,
            predecessor_ids=predecessor_ids,
            successor_ids=successor_ids,
            witness_ids=_parse_witness_list(effect_row, line_no, edge_witness_ids, disposition),
        ))
    if len({effect.effect for effect in effects}) != len(effects):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} declares duplicate transition effects")
    return tuple(effects)


def _parse_witness_list(
    row: dict[str, object], line_no: int, fallback: tuple[str, ...], disposition: TransitionDisposition,
) -> tuple[str, ...]:
    raw = row.get("witness_ids")
    if raw is None:
        raw = row.get("witness_id")
    if isinstance(raw, list):
        result = tuple(_required_text(item, "effects[].witness_ids[]", line_no) for item in raw)
    elif raw is None:
        result = fallback
    else:
        result = (_required_text(raw, "effects[].witness_id", line_no),)
    if disposition.authoritative and not result:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} authoritative effect needs a witness")
    return result


def _effect_spec(
    *,
    effect: FamilyTransitionEffect,
    raw: dict[str, object],
    line_no: int,
    effective_from: dt.date,
    disposition: TransitionDisposition,
    rule_id: str,
    predecessor_ids: tuple[str, ...],
    successor_ids: tuple[str, ...],
    witness_ids: tuple[str, ...],
) -> _RegimeEffectSpec:
    valid_from_value = raw.get("valid_from")
    valid_from = effective_from
    if valid_from_value is not None:
        valid_text = _required_text(valid_from_value, "effects[].valid_from", line_no)
        try:
            valid_from = dt.date.fromisoformat(valid_text)
        except ValueError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[].valid_from must be an ISO date") from exc
    until_value = raw.get("effective_until")
    effective_until = None
    if until_value is not None:
        until_text = _required_text(until_value, "effects[].effective_until", line_no)
        try:
            effective_until = dt.date.fromisoformat(until_text)
        except ValueError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[].effective_until must be an ISO date") from exc
    default_sources = () if effect is FamilyTransitionEffect.WORK_COMMENCEMENT else predecessor_ids
    default_targets = () if effect in {
        FamilyTransitionEffect.WORK_REPEAL,
        FamilyTransitionEffect.PARTIAL_REPEAL,
    } else successor_ids
    source_subjects = _parse_subjects(raw.get("source_subjects"), line_no, default_sources, "predecessor_work")
    target_subjects = _parse_subjects(raw.get("target_subjects"), line_no, default_targets, "successor_work")
    claim_value = raw.get("claim")
    if claim_value is None:
        claim = ClaimBoundary(maximum_axis=_claim_axis(effect), excluded_axes=_excluded_axes(effect))
    else:
        if not isinstance(claim_value, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[].claim must be an object")
        claim_row = cast(dict[str, object], claim_value)
        axis_value = _required_text(claim_row.get("maximum_axis"), "effects[].claim.maximum_axis", line_no)
        try:
            axis = RelationAxis(axis_value)
        except ValueError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} has unknown claim axis {axis_value!r}") from exc
        excluded_raw = claim_row.get("excluded_axes", [])
        if not isinstance(excluded_raw, list):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[].claim.excluded_axes must be an array")
        try:
            excluded = tuple(RelationAxis(_required_text(value, "effects[].claim.excluded_axes[]", line_no)) for value in excluded_raw)
            claim = ClaimBoundary(maximum_axis=axis, excluded_axes=excluded)
        except ValueError as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} has an unknown excluded claim axis") from exc
    scope = raw.get("scope", "")
    if not isinstance(scope, str):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} effects[].scope must be text")
    return _RegimeEffectSpec(
        effect=effect,
        source_subjects=source_subjects,
        target_subjects=target_subjects,
        valid_from=valid_from,
        effective_until=effective_until,
        disposition=disposition,
        rule_id=rule_id,
        witness_ids=witness_ids,
        claim=claim,
        scope=scope,
    )


def _parse_subjects(
    raw: object,
    line_no: int,
    work_ids: tuple[str, ...],
    default_role: str,
) -> tuple[TransitionSubject, ...]:
    if raw is None:
        return tuple(TransitionSubject(work_id=work_id, role=default_role) for work_id in work_ids)
    if not isinstance(raw, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} effect subjects must be an array")
    subjects: list[TransitionSubject] = []
    for index, value in enumerate(raw):
        if not isinstance(value, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} effect subject {index} must be an object")
        item = cast(dict[str, object], value)
        work_id = _required_text(item.get("work_id"), "effects[].subjects[].work_id", line_no)
        role = _required_text(item.get("role"), "effects[].subjects[].role", line_no)
        address = item.get("address")
        if address is not None:
            address = _required_text(address, "effects[].subjects[].address", line_no)
        subjects.append(TransitionSubject(work_id=work_id, role=role, address=address))
    return tuple(subjects)


def _parse_comparison(
    raw: object, line_no: int, effective_from: dt.date,
) -> CrossWorkComparison | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        row: dict[str, object] = {"assertions": raw}
    elif isinstance(raw, dict):
        row = cast(dict[str, object], raw)
    else:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison must be an object or assertion array")
    transition_id = _optional_row_text(row, "transition_id", line_no) or "pending"
    profile = _optional_row_text(row, "comparison_profile", line_no) or "fi.cross_work.atomic_normative_units.v1"
    predecessor_date = _parse_optional_date(row.get("predecessor_snapshot_date"), line_no, "comparison.predecessor_snapshot_date")
    successor_date = _parse_optional_date(row.get("successor_snapshot_date"), line_no, "comparison.successor_snapshot_date")
    predecessor_account_raw = row.get("predecessor_account")
    successor_account_raw = row.get("successor_account")
    raw_assertions = row.get("assertions", [])
    if not isinstance(raw_assertions, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.assertions must be an array")
    assertions = tuple(_parse_assertion(cast(dict[str, object], value), line_no, index, effective_from) for index, value in enumerate(raw_assertions) if isinstance(value, dict))
    if len(assertions) != len(raw_assertions):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.assertions contains a non-object")
    predecessor_account = (
        _parse_account(predecessor_account_raw, line_no, "predecessor_account")
        if predecessor_account_raw is not None else _derive_account(assertions, predecessor=True)
    )
    successor_account = (
        _parse_account(successor_account_raw, line_no, "successor_account")
        if successor_account_raw is not None else _derive_account(assertions, predecessor=False)
    )
    # The parser initially permits the dossier to omit transition_id because
    # the exporter assigns a deterministic id after endpoint normalization.
    # Store a temporary id here; _build_graph rewrites it to the final id.
    return CrossWorkComparison(
        transition_id=transition_id,
        comparison_profile=profile,
        predecessor_snapshot_date=predecessor_date,
        successor_snapshot_date=successor_date,
        predecessor_account=predecessor_account,
        successor_account=successor_account,
        assertions=assertions,
    )


def _derive_account(
    assertions: tuple[CrossWorkCorrespondenceAssertion, ...], *, predecessor: bool,
) -> ComparisonAccount:
    """Derive an account for an explicit bounded crosswalk.

    Components not mentioned by the dossier are explicitly out of scope;
    they are never silently treated as unmatched.
    """

    endpoints: dict[tuple[str, str], CorrespondenceDisposition] = {}
    for assertion in assertions:
        components = assertion.predecessor_components if predecessor else assertion.successor_components
        for component in components:
            key = (component.work_id, component.address)
            prior = endpoints.get(key)
            if prior is None or _disposition_priority(assertion.disposition) > _disposition_priority(prior):
                endpoints[key] = assertion.disposition
    counts = {disposition: 0 for disposition in CorrespondenceDisposition}
    for disposition in endpoints.values():
        counts[disposition] += 1
    total = len(endpoints)
    return ComparisonAccount(
        total=total,
        observed=counts[CorrespondenceDisposition.OBSERVATION],
        accepted=counts[CorrespondenceDisposition.SOURCE_EXPLICIT] + counts[CorrespondenceDisposition.REVIEWED],
        candidate=counts[CorrespondenceDisposition.CANDIDATE],
        ambiguous=counts[CorrespondenceDisposition.AMBIGUOUS],
        unmapped=counts[CorrespondenceDisposition.UNMAPPED],
        blocked=counts[CorrespondenceDisposition.BLOCKED],
        out_of_scope=0,
    )


def _disposition_priority(value: CorrespondenceDisposition) -> int:
    return {
        CorrespondenceDisposition.OBSERVATION: 1,
        CorrespondenceDisposition.CANDIDATE: 2,
        CorrespondenceDisposition.AMBIGUOUS: 3,
        CorrespondenceDisposition.UNMAPPED: 1,
        CorrespondenceDisposition.BLOCKED: 4,
        CorrespondenceDisposition.SOURCE_EXPLICIT: 5,
        CorrespondenceDisposition.REVIEWED: 5,
    }[value]


def _parse_optional_date(value: object, line_no: int, field: str) -> dt.date | None:
    if value is None:
        return None
    text = _required_text(value, field, line_no)
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} {field} must be an ISO date") from exc


def _parse_account(value: object, line_no: int, field: str) -> ComparisonAccount:
    if not isinstance(value, dict):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.{field} must be an object")
    row = cast(dict[str, object], value)
    names = ("total", "observed", "accepted", "candidate", "ambiguous", "unmapped", "blocked", "out_of_scope")
    values: dict[str, int] = {}
    for name in names:
        raw = row.get(name, 0)
        if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.{field}.{name} must be a non-negative integer")
        values[name] = raw
    try:
        return ComparisonAccount(**values)
    except ValueError as exc:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.{field} is not conservative") from exc


def _parse_assertion(
    row: dict[str, object], line_no: int, index: int, effective_from: dt.date,
) -> CrossWorkCorrespondenceAssertion:
    assertion_id = _optional_row_text(row, "assertion_id", line_no) or f"assertion:{line_no}:{index}"
    predecessor = _parse_component_refs(row.get("predecessor_components", []), line_no, "predecessor_components", effective_from)
    successor = _parse_component_refs(row.get("successor_components", []), line_no, "successor_components", effective_from)
    axis_value = _required_text(row.get("claim_axis"), "comparison.assertions[].claim_axis", line_no)
    try:
        axis = RelationAxis(axis_value)
    except ValueError as exc:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} has unknown correspondence axis {axis_value!r}") from exc
    disposition_value = _required_text(row.get("disposition", "candidate"), "comparison.assertions[].disposition", line_no)
    try:
        disposition = CorrespondenceDisposition(disposition_value)
    except ValueError as exc:
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} has unknown correspondence disposition {disposition_value!r}") from exc
    relation_kind = _required_text(row.get("relation_kind"), "comparison.assertions[].relation_kind", line_no)
    raw_basis = row.get("basis_records", [])
    if not isinstance(raw_basis, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.assertions[].basis_records must be an array")
    basis = tuple(_parse_basis(cast(dict[str, object], value), line_no) for value in raw_basis if isinstance(value, dict))
    if len(basis) != len(raw_basis):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.assertions[].basis_records contains a non-object")
    raw_refs = row.get("evidence_refs", [])
    if not isinstance(raw_refs, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.assertions[].evidence_refs must be an array")
    evidence_refs = tuple(_required_text(value, "comparison.assertions[].evidence_refs[]", line_no) for value in raw_refs)
    score = row.get("ranking_score")
    if score is not None and (not isinstance(score, (float, int)) or isinstance(score, bool)):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison assertion ranking_score must be numeric")
    claim_row = row.get("claim")
    claim = None
    if claim_row is not None:
        if not isinstance(claim_row, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison assertion claim must be an object")
        claim_map = cast(dict[str, object], claim_row)
        maximum = _required_text(claim_map.get("maximum_axis"), "comparison.assertions[].claim.maximum_axis", line_no)
        try:
            maximum_axis = RelationAxis(maximum)
            excluded_raw = claim_map.get("excluded_axes", [])
            if not isinstance(excluded_raw, list):
                raise StatuteFamilyExportError(
                    f"edge JSONL line {line_no} comparison assertion excluded_axes must be an array"
                )
            excluded = tuple(
                RelationAxis(_required_text(value, "comparison.assertions[].claim.excluded_axes[]", line_no))
                for value in excluded_raw
            )
            claim = ClaimBoundary(maximum_axis=maximum_axis, excluded_axes=excluded)
        except (ValueError, TypeError) as exc:
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison assertion claim axis is invalid") from exc
    return CrossWorkCorrespondenceAssertion(
        assertion_id=assertion_id,
        predecessor_components=predecessor,
        successor_components=successor,
        claim_axis=axis,
        relation_kind=relation_kind,
        disposition=disposition,
        basis_records=basis,
        evidence_refs=evidence_refs,
        ranking_score=float(score) if score is not None else None,
        claim=claim,
    )


def _parse_component_refs(
    value: object, line_no: int, field: str, default_date: dt.date,
) -> tuple[ComponentSnapshotRef, ...]:
    if not isinstance(value, list):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.{field} must be an array")
    refs: list[ComponentSnapshotRef] = []
    for item in value:
        if not isinstance(item, dict):
            raise StatuteFamilyExportError(f"edge JSONL line {line_no} comparison.{field} contains a non-object")
        row = cast(dict[str, object], item)
        work_id = _required_text(row.get("work_id"), f"comparison.{field}[].work_id", line_no)
        address = _required_text(row.get("address"), f"comparison.{field}[].address", line_no)
        snapshot_date = _parse_optional_date(row.get("snapshot_date"), line_no, f"comparison.{field}[].snapshot_date") or default_date
        refs.append(ComponentSnapshotRef(work_id=work_id, address=address, snapshot_date=snapshot_date))
    return tuple(refs)


def _parse_basis(row: dict[str, object], line_no: int) -> CorrespondenceBasis:
    kind = _required_text(row.get("kind"), "comparison.assertions[].basis_records[].kind", line_no)
    value = row.get("value", "")
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    score = row.get("score")
    if score is not None and (not isinstance(score, (float, int)) or isinstance(score, bool)):
        raise StatuteFamilyExportError(f"edge JSONL line {line_no} correspondence basis score must be numeric")
    return CorrespondenceBasis(kind=kind, value=value, score=float(score) if score is not None else None)


def _build_graph(
    regime_id: str,
    title: str,
    baselines: tuple[BaselineArtifact, ...],
    edges: tuple[_RegimeEdgeSpec, ...],
) -> RegimeTransitionGraph:
    by_work = {baseline.work_id: baseline for baseline in baselines}
    aliases: dict[str, set[str]] = {baseline.work_id: set() for baseline in baselines}
    incoming_dates: dict[str, list[dt.date]] = {work_id: [] for work_id in by_work}
    for edge in edges:
        for successor in edge.successor_work_ids:
            incoming_dates[successor].append(edge.effective_from)
    works = tuple(
        RegimeWork(
            work_id=baseline.work_id,
            title=baseline.title,
            jurisdiction=baseline.jurisdiction,
            language=baseline.language,
            artifact=baseline.artifact,
            effective_from=min(incoming_dates[baseline.work_id], default=None),
            aliases=tuple(sorted(aliases[baseline.work_id])),
        )
        for baseline in baselines
    )
    transitions: list[RegimeTransition] = []
    for ordinal, edge in enumerate(edges):
        transition_id = f"transition:{ordinal}:{','.join(edge.predecessor_work_ids)}->{','.join(edge.successor_work_ids)}:{edge.effective_from.isoformat()}"
        effects = tuple(
            _effect_carrier_from_spec(
                transition_id=transition_id,
                ordinal=index,
                spec=effect_spec,
            )
            for index, effect_spec in enumerate(edge.effects)
        )
        comparison = edge.comparison or _build_comparison(
            transition_id=transition_id,
            predecessor_work_ids=edge.predecessor_work_ids,
            successor_work_ids=edge.successor_work_ids,
            effective_from=edge.effective_from,
            baselines=by_work,
        )
        if comparison is not None and comparison.transition_id != transition_id:
            comparison = CrossWorkComparison(
                transition_id=transition_id,
                comparison_profile=comparison.comparison_profile,
                predecessor_snapshot_date=comparison.predecessor_snapshot_date,
                successor_snapshot_date=comparison.successor_snapshot_date,
                predecessor_account=comparison.predecessor_account,
                successor_account=comparison.successor_account,
                assertions=comparison.assertions,
            )
        transitions.append(
            RegimeTransition(
                transition_id=transition_id,
                predecessor_work_ids=edge.predecessor_work_ids,
                successor_work_ids=edge.successor_work_ids,
                effective_from=edge.effective_from,
                disposition=edge.disposition,
                witness_ids=edge.witness_ids,
                witness_text=edge.witness_text,
                rule_id=edge.rule_id,
                effects=effects,
                comparison=comparison,
            )
        )
    return RegimeTransitionGraph(
        regime_id=regime_id,
        title=title,
        works=works,
        transitions=tuple(transitions),
    )


def _effect_carrier_from_spec(
    *,
    transition_id: str,
    ordinal: int,
    spec: _RegimeEffectSpec,
) -> RegimeTransitionEffect:
    target_subjects = spec.target_subjects
    source_subjects = spec.source_subjects
    if spec.effect in {
        FamilyTransitionEffect.WORK_REPEAL,
        FamilyTransitionEffect.PARTIAL_REPEAL,
    } and spec.target_subjects:
        raise StatuteFamilyExportError(
            f"{spec.effect.value} effect cannot advertise target subjects without a scoped conversion"
        )
    return RegimeTransitionEffect(
        effect_id=f"{transition_id}:effect:{ordinal}",
        transition_id=transition_id,
        effect=spec.effect,
        source_subjects=source_subjects,
        target_subjects=target_subjects,
        valid_from=spec.valid_from,
        effective_until=spec.effective_until,
        disposition=spec.disposition,
        rule_id=spec.rule_id,
        witness_ids=spec.witness_ids,
        claim=spec.claim,
        scope=spec.scope,
    )


def _build_comparison(
    *,
    transition_id: str,
    predecessor_work_ids: tuple[str, ...],
    successor_work_ids: tuple[str, ...],
    effective_from: dt.date,
    baselines: dict[str, BaselineArtifact],
) -> CrossWorkComparison | None:
    """Build a conservative one-to-one boundary comparison.

    A branch/merge transition is still represented in the graph, but it does
    not receive a fabricated pairwise comparison.  Such a transition needs an
    explicit many-endpoint crosswalk (which the typed schema accepts) before
    any component-level comparison can be claimed.
    """

    if len(predecessor_work_ids) != 1 or len(successor_work_ids) != 1:
        return None
    predecessor_id = predecessor_work_ids[0]
    successor_id = successor_work_ids[0]
    predecessor_date, predecessor_nodes = baselines[predecessor_id].snapshot_before(effective_from)
    successor_nodes = baselines[successor_id].initial_state
    rows = compare_segment_nodes(predecessor_nodes, successor_nodes)
    similarity_rows = rank_cross_work_correspondence(predecessor_nodes, successor_nodes)
    successor_by_address = {node.address: node for node in successor_nodes}
    assertions: list[CrossWorkCorrespondenceAssertion] = []
    observed_left: set[str] = set()
    observed_right: set[str] = set()
    candidate_left: set[str] = set()
    candidate_right: set[str] = set()
    ambiguous_left: set[str] = set()
    ambiguous_right: set[str] = set()
    unmapped_left: set[str] = set()
    unmapped_right: set[str] = set()

    for ordinal, row in enumerate(rows):
        left_ref = (
            ComponentSnapshotRef(work_id=predecessor_id, address=row.predecessor_address, snapshot_date=_date_or_none(predecessor_date))
            if row.predecessor_address is not None else None
        )
        right_refs = tuple(
            ComponentSnapshotRef(work_id=successor_id, address=address, snapshot_date=None)
            for address in row.candidate_addresses
            if address in successor_by_address
        )
        right_ref = (
            ComponentSnapshotRef(work_id=successor_id, address=row.successor_address, snapshot_date=None)
            if row.successor_address is not None else None
        )
        if right_ref is not None and not right_refs:
            right_refs = (right_ref,)
        elif right_ref is not None and right_ref not in right_refs:
            right_refs = (*right_refs, right_ref)
        disposition, axis, relation = _row_claim(row.status)
        if row.predecessor_address is not None:
            if disposition is CorrespondenceDisposition.OBSERVATION:
                observed_left.add(row.predecessor_address)
            elif disposition is CorrespondenceDisposition.CANDIDATE:
                candidate_left.add(row.predecessor_address)
            elif disposition is CorrespondenceDisposition.AMBIGUOUS:
                ambiguous_left.add(row.predecessor_address)
            elif disposition is CorrespondenceDisposition.UNMAPPED:
                unmapped_left.add(row.predecessor_address)
        for ref in right_refs:
            if disposition is CorrespondenceDisposition.OBSERVATION:
                observed_right.add(ref.address)
            elif disposition is CorrespondenceDisposition.CANDIDATE:
                candidate_right.add(ref.address)
            elif disposition is CorrespondenceDisposition.AMBIGUOUS:
                ambiguous_right.add(ref.address)
        if disposition is CorrespondenceDisposition.UNMAPPED and row.successor_address is not None:
            unmapped_right.add(row.successor_address)
        if left_ref is None and not right_refs:
            continue
        assertions.append(
            CrossWorkCorrespondenceAssertion(
                assertion_id=f"{transition_id}:row:{ordinal:06d}",
                predecessor_components=(left_ref,) if left_ref is not None else (),
                successor_components=right_refs,
                claim_axis=axis,
                relation_kind=relation,
                disposition=disposition,
                basis_records=_row_basis(row),
                claim=_comparison_claim_boundary(axis),
            )
        )

    # Similarity candidates are deliberately a second, non-authorizing lane.
    # They can claim a candidate endpoint, but never erase an ambiguity row or
    # promote an unmapped row to legal identity.
    for ordinal, row in enumerate(similarity_rows):
        if row.predecessor_address in ambiguous_left or row.successor_address in ambiguous_right:
            continue
        candidate_left.add(row.predecessor_address)
        candidate_right.add(row.successor_address)
        assertions.append(
            CrossWorkCorrespondenceAssertion(
                assertion_id=f"{transition_id}:similarity:{ordinal:06d}",
                predecessor_components=(ComponentSnapshotRef(work_id=predecessor_id, address=row.predecessor_address, snapshot_date=_date_or_none(predecessor_date)),),
                successor_components=(ComponentSnapshotRef(work_id=successor_id, address=row.successor_address, snapshot_date=None),),
                claim_axis=RelationAxis.TEXTUAL,
                relation_kind="ranked_text_similarity",
                disposition=CorrespondenceDisposition.CANDIDATE,
                basis_records=(
                    CorrespondenceBasis(kind="text_similarity", value=f"{row.text_similarity:.6f}", score=row.text_similarity),
                    CorrespondenceBasis(kind="token_overlap", value=f"{row.token_overlap:.6f}", score=row.token_overlap),
                ),
                ranking_score=row.score,
                claim=_comparison_claim_boundary(RelationAxis.TEXTUAL),
            )
        )

    # Candidates/ambiguities take precedence over residual unmatched rows for
    # accounting.  This keeps the two-sided universe conservative even when a
    # ranked candidate table contains several observations for one unit.
    candidate_left.difference_update(ambiguous_left | observed_left)
    candidate_right.difference_update(ambiguous_right | observed_right)
    unmapped_left.difference_update(candidate_left | ambiguous_left | observed_left)
    unmapped_right.difference_update(candidate_right | ambiguous_right | observed_right)
    predecessor_account = ComparisonAccount(
        total=len(predecessor_nodes),
        observed=len(observed_left),
        candidate=len(candidate_left),
        ambiguous=len(ambiguous_left),
        unmapped=len(unmapped_left),
    )
    successor_account = ComparisonAccount(
        total=len(successor_nodes),
        observed=len(observed_right),
        candidate=len(candidate_right),
        ambiguous=len(ambiguous_right),
        unmapped=len(unmapped_right),
    )
    return CrossWorkComparison(
        transition_id=transition_id,
        comparison_profile="fi.cross_work.atomic_normative_units.v1",
        predecessor_snapshot_date=_date_or_none(predecessor_date),
        successor_snapshot_date=None,
        predecessor_account=predecessor_account,
        successor_account=successor_account,
        assertions=tuple(assertions),
    )


def _date_or_none(value: str) -> dt.date | None:
    if value == "0000-00-00":
        return None
    return dt.date.fromisoformat(value)


def _comparison_claim_boundary(axis: RelationAxis) -> ClaimBoundary:
    """Bound a comparison claim without excluding its own maximum axis."""

    excluded = tuple(
        candidate for candidate in (RelationAxis.IDENTITY, RelationAxis.NORMATIVE)
        if candidate is not axis
    )
    return ClaimBoundary(maximum_axis=axis, excluded_axes=excluded)


def _row_claim(status: FamilyMatchStatus) -> tuple[CorrespondenceDisposition, RelationAxis, str]:
    if status in {
        FamilyMatchStatus.SAME_COORDINATE_EQUAL_CONTENT,
        FamilyMatchStatus.SAME_COORDINATE_EQUAL_TEXT,
        FamilyMatchStatus.SAME_COORDINATE_DIFFERENT_CONTENT,
        FamilyMatchStatus.CONFLICTING_EVIDENCE,
    }:
        axis = RelationAxis.TEXTUAL if status in {
            FamilyMatchStatus.SAME_COORDINATE_EQUAL_CONTENT,
            FamilyMatchStatus.SAME_COORDINATE_EQUAL_TEXT,
        } else RelationAxis.COORDINATE
        return CorrespondenceDisposition.OBSERVATION, axis, status.value
    if status in {FamilyMatchStatus.SAME_CONTENT_CANDIDATE, FamilyMatchStatus.SAME_TEXT_CANDIDATE}:
        return CorrespondenceDisposition.CANDIDATE, RelationAxis.TEXTUAL, status.value
    if status in {FamilyMatchStatus.AMBIGUOUS_CONTENT, FamilyMatchStatus.AMBIGUOUS_TEXT}:
        return CorrespondenceDisposition.AMBIGUOUS, RelationAxis.TEXTUAL, status.value
    return CorrespondenceDisposition.UNMAPPED, RelationAxis.IDENTITY, status.value


def _row_basis(row: FamilyMatch) -> tuple[CorrespondenceBasis, ...]:
    basis: list[CorrespondenceBasis] = [CorrespondenceBasis(kind="rule", value=row.rule_id)]
    if row.predecessor_content_hash and row.successor_content_hash:
        basis.append(CorrespondenceBasis(kind="content_hash", value=row.predecessor_content_hash))
    if row.predecessor_text_hash and row.successor_text_hash:
        basis.append(CorrespondenceBasis(kind="text_hash", value=row.predecessor_text_hash))
    return tuple(basis)


def _claim_axis(effect: FamilyTransitionEffect) -> RelationAxis:
    if effect is FamilyTransitionEffect.REFERENCE_SUBSTITUTION:
        return RelationAxis.REFERENCE
    if effect in _LEGACY_EFFECT_KINDS:
        return RelationAxis.LEGACY_EFFECT
    # A lifecycle event says when a work commences/ends; it does not establish
    # provision identity or normative continuity with the other work.
    return RelationAxis.COORDINATE


def _excluded_axes(effect: FamilyTransitionEffect) -> tuple[RelationAxis, ...]:
    if effect in _LEGACY_EFFECT_KINDS or effect is FamilyTransitionEffect.REFERENCE_SUBSTITUTION:
        return (RelationAxis.IDENTITY, RelationAxis.NORMATIVE)
    return (RelationAxis.NORMATIVE, RelationAxis.TEXTUAL, RelationAxis.IDENTITY)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--regime-id", required=True, metavar="ID")
    parser.add_argument("--title", required=True)
    parser.add_argument(
        "--segment", action="append", required=True, metavar="WORK_ID=PATH",
        help=(
            "transition-graph.v2 artifact (legacy v1 is accepted by the "
            "compatibility reader); repeat for each work"
        ),
    )
    parser.add_argument("--edge-path", required=True, metavar="JSONL")
    parser.add_argument("--out", required=True, metavar="PATH")


__all__ = ["REGIME_GRAPH_SCHEMA_VERSION", "add_arguments", "export_regime_history"]
