"""Typed, evidence-only semantic diff rows for benchmark run exports.

The semantic comparison producer owns the event.  This module only provides a
small projection carrier and a JSONL writer for persisted benchmark evidence;
rows never authorize replay or alter a benchmark score.
"""
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
from collections.abc import Iterable
from lawvm.contracts import WireValue
_SCHEMA = 'lawvm.semantic_bench_event.v2'
_RULE_ID = 'bench.semantic_event_export.v1'

def _safe_path_token(token: str) -> str:
    """Hide internal synthetic labels from the projection surface."""
    kind, separator, label = str(token).partition(':')
    if separator and label.startswith('__'):
        return kind
    return str(token)

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BenchSemanticDiffEventRow:
    """One comparison event with explicit evidence/projection coordinates."""
    work_id: str
    language: str
    state_coordinate: str
    section_key: str
    event_id: str
    left_root_digest: str
    right_root_digest: str
    kind: str
    semantic_path: tuple[str, ...]
    match_basis: str
    unit_kind: str
    unit_label: str
    facet_kind: str
    left_text: str
    right_text: str
    left_badge: str
    right_badge: str
    oracle_diagnosis: str
    comparison_disposition: str
    attribution_causes: tuple[str, ...] = ()
    attribution_witness_refs: tuple[str, ...] = ()
    candidate_rule_ids: tuple[str, ...] = ()
    candidate_witness_refs: tuple[str, ...] = ()
    source_pathology_codes: tuple[str, ...] = ()
    oracle_presentation_rule_ids: tuple[str, ...] = ()
    terminal_evidence: tuple[tuple[str, str], ...] = ()
    raw_edit_mass: int | None = None
    cnf_edit_mass: int | None = None
    producer_event_id: str = ''
    event_multiplicity: int = 1
    identity_collision: bool = False

    def __post_init__(self) -> None:
        value = self.work_id
        if type(value) is not str or not value.strip():
            raise ValueError('work_id must be non-empty text')
        value = self.language
        if type(value) is not str or not value.strip():
            raise ValueError('language must be non-empty text')
        value = self.state_coordinate
        if type(value) is not str or not value.strip():
            raise ValueError('state_coordinate must be non-empty text')
        value = self.section_key
        if type(value) is not str or not value.strip():
            raise ValueError('section_key must be non-empty text')
        value = self.event_id
        if type(value) is not str or not value.strip():
            raise ValueError('event_id must be non-empty text')
        value = self.left_root_digest
        if type(value) is not str or not value.strip():
            raise ValueError('left_root_digest must be non-empty text')
        value = self.right_root_digest
        if type(value) is not str or not value.strip():
            raise ValueError('right_root_digest must be non-empty text')
        value = self.kind
        if type(value) is not str or not value.strip():
            raise ValueError('kind must be non-empty text')
        value = self.match_basis
        if type(value) is not str or not value.strip():
            raise ValueError('match_basis must be non-empty text')
        value = self.unit_kind
        if type(value) is not str or not value.strip():
            raise ValueError('unit_kind must be non-empty text')
        value = self.comparison_disposition
        if type(value) is not str or not value.strip():
            raise ValueError('comparison_disposition must be non-empty text')
        if self.raw_edit_mass is not None and self.raw_edit_mass < 0:
            raise ValueError('raw_edit_mass must be non-negative or None')
        if self.cnf_edit_mass is not None and self.cnf_edit_mass < 0:
            raise ValueError('cnf_edit_mass must be non-negative or None')
        value = self.attribution_witness_refs
        if type(value) is not tuple or any(type(item) is not str or not item.strip() for item in value):
            raise TypeError('attribution_witness_refs must be a tuple of non-empty strings')
        value = self.candidate_rule_ids
        if type(value) is not tuple or any(type(item) is not str or not item.strip() for item in value):
            raise TypeError('candidate_rule_ids must be a tuple of non-empty strings')
        value = self.candidate_witness_refs
        if type(value) is not tuple or any(type(item) is not str or not item.strip() for item in value):
            raise TypeError('candidate_witness_refs must be a tuple of non-empty strings')
        value = self.oracle_presentation_rule_ids
        if type(value) is not tuple or any(type(item) is not str or not item.strip() for item in value):
            raise TypeError('oracle_presentation_rule_ids must be a tuple of non-empty strings')
        if self.event_multiplicity < 1:
            raise ValueError('event_multiplicity must be positive')
        if self.producer_event_id and (not self.producer_event_id.strip()):
            raise ValueError('producer_event_id must be non-empty when supplied')
        if self.identity_collision and (not self.producer_event_id):
            raise ValueError('identity_collision requires producer_event_id')

    def to_dict(self) -> dict[str, WireValue]:
        payload: dict[str, WireValue] = {'schema': _SCHEMA, 'rule_id': _RULE_ID, 'work_id': self.work_id, 'language': self.language, 'state_coordinate': self.state_coordinate, 'section_key': self.section_key, 'event_id': self.event_id, 'left_root_digest': self.left_root_digest, 'right_root_digest': self.right_root_digest, 'kind': self.kind, 'semantic_path': [_safe_path_token(token) for token in self.semantic_path], 'match_basis': self.match_basis, 'unit_kind': self.unit_kind, 'comparison_disposition': self.comparison_disposition}
        optional_text = {'unit_label': self.unit_label, 'facet_kind': self.facet_kind, 'left_text': self.left_text, 'right_text': self.right_text, 'left_badge': self.left_badge, 'right_badge': self.right_badge, 'oracle_diagnosis': self.oracle_diagnosis}
        payload.update({key: value for key, value in optional_text.items() if value})
        if self.attribution_causes:
            payload['attribution_causes'] = list(self.attribution_causes)
        if self.attribution_witness_refs:
            payload['attribution_witness_refs'] = list(self.attribution_witness_refs)
        if self.candidate_rule_ids:
            payload['candidate_rule_ids'] = list(self.candidate_rule_ids)
        if self.candidate_witness_refs:
            payload['candidate_witness_refs'] = list(self.candidate_witness_refs)
        if self.source_pathology_codes:
            payload['source_pathology_codes'] = list(self.source_pathology_codes)
        if self.oracle_presentation_rule_ids:
            payload['oracle_presentation_rule_ids'] = list(self.oracle_presentation_rule_ids)
        if self.terminal_evidence:
            payload['terminal_evidence'] = dict(self.terminal_evidence)
        if self.raw_edit_mass is not None:
            payload['raw_edit_mass'] = self.raw_edit_mass
        if self.cnf_edit_mass is not None:
            payload['cnf_edit_mass'] = self.cnf_edit_mass
        if self.producer_event_id:
            payload['producer_event_id'] = self.producer_event_id
        if self.event_multiplicity != 1:
            payload['event_multiplicity'] = self.event_multiplicity
        if self.identity_collision:
            payload['identity_collision'] = True
        return payload

def write_bench_semantic_event_rows(path: Path, rows: Iterable[BenchSemanticDiffEventRow]) -> int:
    """Write rows in deterministic order while preserving identity collisions.

    Equal duplicate observations are represented once with an explicit
    multiplicity.  Distinct rows sharing a producer ID receive a stable
    content-derived projection ID and retain the colliding producer ID.  No
    ordinal or worker-order identity is introduced, and the collision remains
    visible to downstream adjudication.
    """
    grouped: dict[str, list[BenchSemanticDiffEventRow]] = {}
    for row in rows:
        grouped.setdefault(row.event_id, []).append(row)
    projected: list[BenchSemanticDiffEventRow] = []
    for producer_id, group in grouped.items():
        fingerprints: dict[str, list[BenchSemanticDiffEventRow]] = {}
        for row in group:
            payload = row.to_dict()
            payload.pop('event_id', None)
            payload.pop('producer_event_id', None)
            payload.pop('event_multiplicity', None)
            payload.pop('identity_collision', None)
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            fingerprint = hashlib.sha256(encoded.encode('utf-8')).hexdigest()
            fingerprints.setdefault(fingerprint, []).append(row)
        if len(fingerprints) == 1:
            representative: BenchSemanticDiffEventRow = next(iter(fingerprints.values()))[0]
            projected.append(replace(representative, event_multiplicity=len(group)))
            continue
        for fingerprint, fingerprint_rows in sorted(fingerprints.items()):
            projection_id = hashlib.sha256(f'{producer_id}:{fingerprint}'.encode('ascii')).hexdigest()
            representative = fingerprint_rows[0]
            projected.append(replace(representative, event_id=projection_id, producer_event_id=producer_id, event_multiplicity=len(fingerprint_rows), identity_collision=True))
    ordered = sorted(projected, key=lambda row: (row.work_id, row.section_key, row.event_id))
    if not ordered:
        if path.exists():
            path.unlink()
        return 0
    with path.open('w', encoding='utf-8') as handle:
        for row in ordered:
            handle.write(json.dumps(row.to_dict(), ensure_ascii=False, sort_keys=True))
            handle.write('\n')
    return len(ordered)
__all__ = ('BenchSemanticDiffEventRow', 'write_bench_semantic_event_rows')
