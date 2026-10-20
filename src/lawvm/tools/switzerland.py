"""CLI status and rebuildable evidence surfaces for Switzerland."""

import json
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, cast

from lxml.etree import XMLSyntaxError
from lawvm.substrate.canonical_json import JsonValue

from lawvm.corpus_store import resolve_data_path
from lawvm.switzerland.acquisition import resolve_ch_farchive_path
from lawvm.switzerland.sources import (
    CH_DISPLAY_SCOPE,
    CHArtifactRole,
    CHArtifactWitness,
    CH_INTERNAL_AUTHORITY_LEVEL,
    CHLanguage,
    CHManifestationRelation,
    CH_PUBLICATION_BOUNDARY,
    CHSourceRole,
    CH_SUPPORTED_LANGUAGES,
    CH_JURISDICTION_CODE,
)
from lawvm.switzerland.source_tree import parse_source_document
from lawvm.switzerland.source_units import CHSourceUnitIndex


def _default_ch_archive() -> Path:
    return resolve_ch_farchive_path()[0]


_DEFAULT_CH_ARCHIVE = _default_ch_archive()
_DEFAULT_CH_MANIFEST_DIR = resolve_data_path("switzerland", "manifests")


def _read_jsonl(path: Path) -> tuple[dict[str, object], ...]:
    if not path.exists():
        return ()
    rows: list[dict[str, object]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"ERROR: cannot read {path}: {type(exc).__name__}") from exc
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"ERROR: invalid JSONL {path}:{number}: {exc.msg}") from exc
        if not isinstance(raw, dict):
            raise SystemExit(f"ERROR: JSONL row is not an object {path}:{number}")
        rows.append(cast(dict[str, object], raw))
    return tuple(rows)


def _projection_payload(payload: dict[str, object], *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    print(f"schema           : {payload.get('schema', '')}")
    print(f"replay claim     : {'yes' if payload.get('replay_claim') else 'none (projection only)'}")
    residuals = payload.get("residual_ids", ())
    if isinstance(residuals, list):
        print(f"residuals        : {len(residuals)}")


def _artifact_from_row(row: dict[str, object]) -> CHArtifactWitness:
    def text(name: str) -> str:
        value = row.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"artifact row field {name} is missing")
        return value

    byte_length = row.get("byte_length")
    if type(byte_length) is not int or byte_length < 0:
        raise ValueError("artifact row byte_length is invalid")
    return CHArtifactWitness(
        work_uri=text("work_uri"),
        expression_uri=text("expression_uri"),
        manifestation_uri=text("manifestation_uri"),
        exemplar_uri=text("exemplar_uri"),
        exemplar_relation=CHManifestationRelation(text("exemplar_relation")),
        language=CHLanguage(text("language")),
        media_type=text("media_type"),
        source_role=CHSourceRole(text("source_role")),
        artifact_role=CHArtifactRole(text("artifact_role")),
        retrieved_at=text("retrieved_at"),
        archive_locator=text("archive_locator"),
        sha256=text("sha256"),
        byte_length=byte_length,
    )


def _manifest_dir(args: Namespace, attribute: str = "ch_manifest_dir") -> Path:
    value = getattr(args, attribute, None)
    return (
        Path(value)
        if isinstance(value, str) and value
        else _DEFAULT_CH_MANIFEST_DIR
    )


@dataclass(frozen=True, slots=True)
class CHAcquisitionFrontierProjection:
    """Read-only view of the resumable acquisition checkpoint.

    The checkpoint is an orchestration/source observation.  It is deliberately
    projected separately from the static Swiss capability status and can never
    authorize replay or mutation.
    """

    manifest_dir: str
    db_path: str
    state_present: bool
    epoch: str | None
    requests_consumed: int | None
    stopped_reason: str | None
    completed_lanes: tuple[str, ...]
    hydration_blocked: bool | None
    residual_ids: tuple[str, ...]
    queued_manifestation_work_count: int | None = None
    completed_manifestation_work_count: int | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "manifest_dir": self.manifest_dir,
            "db_path": self.db_path,
            "state_present": self.state_present,
            "epoch": self.epoch,
            "requests_consumed": self.requests_consumed,
            "stopped_reason": self.stopped_reason,
            "completed_lanes": list(self.completed_lanes),
            "hydration_blocked": self.hydration_blocked,
            "residual_ids": list(self.residual_ids),
            "queued_manifestation_work_count": self.queued_manifestation_work_count,
            "completed_manifestation_work_count": self.completed_manifestation_work_count,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _acquisition_frontier_projection(
    manifest_dir: Path,
    *,
    db_path: Path,
) -> CHAcquisitionFrontierProjection:
    """Read and type-check only the small frontier fields needed by status."""

    state_path = manifest_dir / "acquisition_frontier_state.json"
    base = {
        "manifest_dir": str(manifest_dir),
        "db_path": str(db_path),
    }
    if not state_path.exists():
        return CHAcquisitionFrontierProjection(
            manifest_dir=base["manifest_dir"],
            db_path=base["db_path"],
            state_present=False,
            epoch=None,
            requests_consumed=None,
            stopped_reason=None,
            completed_lanes=(),
            hydration_blocked=None,
            residual_ids=("ch.status.frontier_state_missing",),
        )
    try:
        raw_value = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return CHAcquisitionFrontierProjection(
            manifest_dir=base["manifest_dir"],
            db_path=base["db_path"],
            state_present=True,
            epoch=None,
            requests_consumed=None,
            stopped_reason=None,
            completed_lanes=(),
            hydration_blocked=None,
            residual_ids=(f"ch.status.frontier_state_unreadable:{type(exc).__name__}",),
        )
    if not isinstance(raw_value, dict):
        return CHAcquisitionFrontierProjection(
            manifest_dir=base["manifest_dir"],
            db_path=base["db_path"],
            state_present=True,
            epoch=None,
            requests_consumed=None,
            stopped_reason=None,
            completed_lanes=(),
            hydration_blocked=None,
            residual_ids=("ch.status.frontier_state_not_object",),
        )

    residuals: list[str] = []

    def required_text(name: str) -> str | None:
        value = raw_value.get(name)
        if not isinstance(value, str):
            residuals.append(f"ch.status.frontier_field_invalid:{name}")
            return None
        return value

    epoch = required_text("epoch")
    stopped_reason = required_text("stopped_reason")
    requests_value = raw_value.get("requests_consumed")
    requests_consumed: int | None
    if type(requests_value) is int and requests_value >= 0:
        requests_consumed = requests_value
    else:
        residuals.append("ch.status.frontier_field_invalid:requests_consumed")
        requests_consumed = None
    lanes_value = raw_value.get("completed_lanes")
    if isinstance(lanes_value, list) and all(isinstance(item, str) and item.strip() for item in lanes_value):
        completed_lanes = tuple(sorted(set(lanes_value)))
    else:
        residuals.append("ch.status.frontier_field_invalid:completed_lanes")
        completed_lanes = ()
    hydration_present = "hydration_blocked" in raw_value
    hydration_value = raw_value.get("hydration_blocked")
    if type(hydration_value) is bool:
        hydration_blocked: bool | None = hydration_value
    elif hydration_present:
        residuals.append("ch.status.frontier_field_invalid:hydration_blocked")
        hydration_blocked = None
    else:
        # Older checkpoints predate this field.  Keep that history visible as
        # an unknown observation instead of treating absence as ``False``.
        residuals.append("ch.status.frontier_field_missing:hydration_blocked")
        hydration_blocked = None

    def optional_string_count(name: str) -> int | None:
        if name not in raw_value:
            return None
        value = raw_value.get(name)
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return len(value)
        residuals.append(f"ch.status.frontier_field_invalid:{name}")
        return None

    queued_manifestation_work_count = optional_string_count("queued_manifestation_uris")
    completed_manifestation_work_count = optional_string_count(
        "completed_manifestation_work_uris"
    )
    return CHAcquisitionFrontierProjection(
        **base,
        state_present=True,
        epoch=epoch,
        requests_consumed=requests_consumed,
        stopped_reason=stopped_reason,
        completed_lanes=completed_lanes,
        hydration_blocked=hydration_blocked,
        residual_ids=tuple(sorted(set(residuals))),
        queued_manifestation_work_count=queued_manifestation_work_count,
        completed_manifestation_work_count=completed_manifestation_work_count,
    )


def _transition_row(manifest_dir: Path, transition_id: str) -> dict[str, object] | None:
    for row in _read_jsonl(manifest_dir / "transition_bundles.jsonl"):
        if row.get("bundle_id") == transition_id or row.get("transition_id") == transition_id:
            return row
    return None


def _transition_show(args: Namespace) -> None:
    manifest_dir = _manifest_dir(args, "ch_transition_manifest_dir")
    transition_id = getattr(args, "ch_transition_id", None)
    if not isinstance(transition_id, str) or not transition_id.strip():
        raise SystemExit("ERROR: transition ID is required")
    row = _transition_row(manifest_dir, transition_id)
    payload: dict[str, object] = {
        "schema": "lawvm.ch.transition_projection.v1",
        "transition_id": transition_id,
        "manifest_dir": str(manifest_dir),
        "row": row,
        "checked_classes": ["transition_bundle_manifest"],
        "unchecked_classes": ["source_tree", "parse", "admission", "replay"],
        "residual_ids": [] if row is not None else ["ch.transition.manifest_row_missing"],
        "replay_claim": False,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    _projection_payload(payload, json_output=bool(getattr(args, "json", False)))


def _source_tree_show(args: Namespace) -> None:
    artifact_id = getattr(args, "ch_source_artifact_id", None)
    if not isinstance(artifact_id, str) or not artifact_id.strip():
        raise SystemExit("ERROR: artifact ID is required")
    manifest_dir = _manifest_dir(args, "ch_source_manifest_dir")
    rows = tuple(row for row in _read_jsonl(manifest_dir / "artifact_manifest.jsonl") if row.get("artifact_id") == artifact_id)
    residual_ids: list[str] = []
    payload: dict[str, object] = {
        "schema": "lawvm.ch.source_tree_projection.v1",
        "artifact_id": artifact_id,
        "manifest_dir": str(manifest_dir),
        "checked_classes": ["artifact_manifest"],
        "unchecked_classes": ["transition_admission", "replay"],
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    if len(rows) != 1:
        residual_ids.append("ch.source_tree.artifact_not_unique")
        payload["artifact"] = None
        payload["source_units"] = []
        payload["residual_ids"] = residual_ids
        payload["replay_claim"] = False
        _projection_payload(payload, json_output=bool(getattr(args, "json", False)))
        return
    row = rows[0]
    payload["artifact"] = row
    try:
        artifact = _artifact_from_row(row)
        import farchive

        db_value = getattr(args, "ch_source_db", None)
        db_path = Path(db_value) if isinstance(db_value, str) and db_value else _default_ch_archive()
        archive = farchive.Farchive(str(db_path), readonly=True)
        try:
            raw = archive.get(artifact.archive_locator)
        finally:
            archive.close()
        if raw is None:
            residual_ids.append("ch.source_tree.archive_bytes_missing")
            payload["source_units"] = []
        elif artifact.artifact_role is not CHArtifactRole.OFFICIAL_XML and artifact.artifact_role is not CHArtifactRole.CLASSIFIED_XML:
            residual_ids.append("ch.source_tree.non_xml_artifact")
            payload["source_units"] = []
        else:
            document = parse_source_document(artifact, raw)
            index = CHSourceUnitIndex.build(document)
            payload["source_units"] = [
                {
                    "unit_id": unit.unit_id,
                    "kind": unit.kind.value,
                    "label": unit.label,
                    "source_path": unit.source_path,
                    "raw_eid": unit.raw_eid,
                    "parent_id": unit.parent_id,
                }
                for unit in document.units
            ]
            payload["source_partition_complete"] = document.partition.complete
            payload["source_unit_index_size"] = len(index.by_id)
            residual_ids.extend(item.rule_id for item in document.findings)
    except (ValueError, OSError, KeyError, XMLSyntaxError) as exc:
        residual_ids.append(f"ch.source_tree.read_failed:{type(exc).__name__}")
        payload["source_units"] = []
    payload["residual_ids"] = sorted(set(residual_ids))
    payload["replay_claim"] = False
    _projection_payload(payload, json_output=bool(getattr(args, "json", False)))


def _diagnose_phase(args: Namespace) -> None:
    transition_id = getattr(args, "ch_diagnose_transition_id", None)
    if not isinstance(transition_id, str) or not transition_id.strip():
        raise SystemExit("ERROR: transition ID is required")
    manifest_dir = _manifest_dir(args, "ch_diagnose_manifest_dir")
    language = getattr(args, "ch_diagnose_language", None)
    rows: list[dict[str, object]] = []
    for filename in ("transition_bundles.jsonl", "transition_candidates.jsonl", "impact_witnesses.jsonl", "findings.jsonl"):
        for row in _read_jsonl(manifest_dir / filename):
            identifiers = tuple(value for key, value in row.items() if key.endswith("_id") or key.endswith("_uri"))
            if transition_id not in identifiers:
                continue
            if isinstance(language, str) and language and row.get("language") not in {language, f"ch:{language}"}:
                continue
            rows.append({"manifest": filename, "row": row})
    payload = {
        "schema": "lawvm.ch.phase_diagnosis_projection.v1",
        "transition_id": transition_id,
        "language": language,
        "checked_classes": ["transition_bundle_manifest", "impact_manifest", "finding_manifest"],
        "unchecked_classes": ["source_tree", "language_parser", "admission", "replay"],
        "rows": rows,
        "residual_ids": [] if rows else ["ch.diagnose_phase.no_matching_evidence"],
        "replay_claim": False,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    _projection_payload(payload, json_output=bool(getattr(args, "json", False)))


def _dry_run_surface(args: Namespace) -> None:
    family = getattr(args, "ch_dry_run_family", None)
    corpus = getattr(args, "ch_dry_run_corpus", None)
    payload = {
        "schema": "lawvm.ch.dry_run_projection.v1",
        "family": family,
        "corpus": corpus,
        "checked_classes": ["cli_inputs"],
        "unchecked_classes": ["source_dossier", "language_parser", "admission", "core_apply"],
        "residual_ids": ["ch.dry_run.claim_profile_not_approved"],
        "status": "blocked_profile",
        "replay_claim": False,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    _projection_payload(payload, json_output=bool(getattr(args, "json", False)))


def _evidence_export(args: Namespace) -> None:
    transition_id = getattr(args, "ch_evidence_transition_id", None)
    if not isinstance(transition_id, str) or not transition_id.strip():
        raise SystemExit("ERROR: transition ID is required")
    manifest_dir = _manifest_dir(args, "ch_evidence_manifest_dir")
    row = _transition_row(manifest_dir, transition_id)
    payload: dict[str, object] = {
        "schema": "lawvm.ch.evidence_projection.v1",
        "transition_id": transition_id,
        "manifest_dir": str(manifest_dir),
        "transition": row,
        "checked_classes": ["transition_bundle_manifest"],
        "unchecked_classes": ["source_dossier", "language_parser", "admission", "replay", "agreement"],
        "residual_ids": [] if row is not None else ["ch.evidence.transition_missing"],
        "replay_claim": False,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    output = getattr(args, "ch_evidence_output", None)
    if isinstance(output, str) and output:
        Path(output).write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        payload["output"] = output
    _projection_payload(payload, json_output=bool(getattr(args, "json", False)))


def _replay_audit(args: Namespace) -> None:
    """Run the non-authorizing target-local replay audit for one fixture."""

    fixture_value = getattr(args, "ch_replay_audit_fixture", None)
    fixture_path = Path(fixture_value) if isinstance(fixture_value, str) and fixture_value else Path(
        "jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json"
    )
    db_value = getattr(args, "ch_replay_audit_db", None)
    db_path = Path(db_value) if isinstance(db_value, str) and db_value else _default_ch_archive()
    try:
        import farchive
    except ModuleNotFoundError as exc:
        raise SystemExit("ERROR: farchive is required for the Swiss replay audit") from exc
    from lawvm.switzerland.replay_audit import audit_source_complete_fixture

    archive = farchive.Farchive(str(db_path), readonly=True)
    try:
        report = audit_source_complete_fixture(fixture_path, archive)
        payload = report.to_jsonable()
    finally:
        archive.close()
    output = getattr(args, "ch_replay_audit_output", None)
    if isinstance(output, str) and output:
        Path(output).write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        payload["output"] = output
    if bool(getattr(args, "json", False)):
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    print(f"fixture          : {payload['fixture_id']}")
    print(f"target groups    : {payload['target_group_count']}")
    print(f"replayable       : {payload['replayable_group_count']}")
    print(f"errors           : {payload['error_group_count']}")
    print(f"blocked          : {payload['blocked_group_count']}")
    print(f"error rate       : {payload['error_rate'] or 'not measurable'}")
    print("replay claim     : none (audit is non-authorizing)")


@dataclass(frozen=True, slots=True)
class CHStatusPayload:
    jurisdiction: str
    scope: str
    authority_level: str
    publication_boundary: str
    languages: tuple[str, ...]
    phase: str
    replay_claim: bool
    supported_effect_families: tuple[str, ...]
    nonclaim: str
    acquisition: CHAcquisitionFrontierProjection

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "jurisdiction": self.jurisdiction,
            "scope": self.scope,
            "authority_level": self.authority_level,
            "publication_boundary": self.publication_boundary,
            "languages": list(self.languages),
            "phase": self.phase,
            "replay_claim": self.replay_claim,
            "supported_effect_families": list(self.supported_effect_families),
            "nonclaim": self.nonclaim,
            "acquisition": self.acquisition.to_jsonable(),
        }


def status_payload(
    *,
    manifest_dir: Path = _DEFAULT_CH_MANIFEST_DIR,
    db_path: Path = _DEFAULT_CH_ARCHIVE,
) -> CHStatusPayload:
    """Return a truthful capability/status projection with zero replay claims."""

    return CHStatusPayload(
        jurisdiction=CH_JURISDICTION_CODE,
        scope=CH_DISPLAY_SCOPE,
        authority_level=CH_INTERNAL_AUTHORITY_LEVEL,
        publication_boundary=CH_PUBLICATION_BOUNDARY.isoformat(),
        languages=tuple(language.value for language in CH_SUPPORTED_LANGUAGES),
        phase="native_de_fr_it_source_alignment_dry_run",
        replay_claim=False,
        supported_effect_families=(),
        nonclaim="source and expression-local dry-run evidence; strict replay requires a reviewed claim profile",
        acquisition=_acquisition_frontier_projection(manifest_dir, db_path=db_path),
    )


def main(args: Namespace) -> None:
    """Handle Swiss acquisition and read-only evidence commands."""

    command = getattr(args, "ch_corpus_command", None)
    top_level_command = getattr(args, "command", None)
    if top_level_command == "ch-transition":
        if getattr(args, "ch_transition_command", None) == "show":
            _transition_show(args)
            return
        raise SystemExit("ERROR: missing or unsupported Switzerland transition subcommand")
    if top_level_command == "ch-source-tree":
        _source_tree_show(args)
        return
    if top_level_command == "ch-diagnose-phase":
        _diagnose_phase(args)
        return
    if top_level_command == "ch-dry-run":
        _dry_run_surface(args)
        return
    if top_level_command == "ch-evidence":
        if getattr(args, "ch_evidence_command", None) == "export":
            _evidence_export(args)
            return
        raise SystemExit("ERROR: missing or unsupported Switzerland evidence subcommand")
    if command == "acquire":
        from lawvm.switzerland.corpus_acquisition import main as acquire_main

        acquire_main(args)
        return
    if command == "census":
        manifest_dir = Path(getattr(args, "ch_census_manifest_dir", None) or "data/switzerland/manifests")
        db_value = getattr(args, "ch_census_db", None)
        from lawvm.tools.switzerland_census import run_census

        payload = run_census(
            manifest_dir,
            db_path=Path(db_value) if db_value else None,
            limit=int(getattr(args, "ch_census_limit", 60)),
        ).to_jsonable()
        if bool(getattr(args, "json", False)):
            print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        else:
            print(f"manifest dir     : {payload['manifest_dir']}")
            print(f"artifacts parsed : {payload['parsed_artifacts']}/{payload['artifacts_considered']}")
            print(f"source units     : {payload['source_units']}")
            print(f"languages        : {', '.join(cast(list[str], payload['languages']))}")
            print("replay claim     : none (projection only)")
        return
    if command == "replay-audit":
        _replay_audit(args)
        return
    if command != "status":
        raise SystemExit("ERROR: missing or unsupported Switzerland corpus subcommand")
    db_value = getattr(args, "ch_status_db", None)
    db_path = Path(db_value) if isinstance(db_value, str) and db_value else _default_ch_archive()
    payload = status_payload(
        manifest_dir=_manifest_dir(args, "ch_status_manifest_dir"),
        db_path=db_path,
    )
    if bool(getattr(args, "json", False)):
        print(json.dumps(payload.to_jsonable(), ensure_ascii=False, sort_keys=True))
        return
    print(f"jurisdiction     : {payload.jurisdiction}")
    print(f"scope            : {payload.scope}")
    print(f"publication floor: {payload.publication_boundary}")
    print(f"languages        : {', '.join(payload.languages)}")
    print(f"phase            : {payload.phase}")
    frontier = payload.acquisition
    if frontier.stopped_reason:
        acquisition_state = frontier.stopped_reason
    elif frontier.state_present and frontier.epoch is not None:
        acquisition_state = "active"
    else:
        acquisition_state = "checkpoint unavailable"
    print(f"acquisition      : {acquisition_state}")
    if frontier.requests_consumed is not None:
        print(f"requests         : {frontier.requests_consumed}")
    if frontier.queued_manifestation_work_count is not None:
        print(f"manifestation q  : {frontier.queued_manifestation_work_count}")
    if frontier.completed_manifestation_work_count is not None:
        print(f"manifestation done: {frontier.completed_manifestation_work_count}")
    hydration = (
        "blocked"
        if frontier.hydration_blocked is True
        else "clear"
        if frontier.hydration_blocked is False
        else "unknown"
    )
    print(f"hydration        : {hydration}")
    print("replay claim     : none (strict profile and exact-state gate required)")


def census_payload(manifest_dir: Path) -> dict[str, object]:
    """Count manifest rows without treating a projection as semantic input."""

    if not isinstance(manifest_dir, Path):
        raise TypeError("manifest_dir must be Path")
    counts: dict[str, int] = {}
    for path in sorted(manifest_dir.glob("*.jsonl")):
        with path.open("r", encoding="utf-8") as handle:
            counts[path.stem] = sum(1 for line in handle if line.strip())
    state_path = manifest_dir / "acquisition_frontier_state.json"
    epoch = ""
    if state_path.exists():
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("epoch"), str):
            epoch = raw["epoch"]
    return {
        "schema": "lawvm.ch.census_projection.v1",
        "manifest_dir": str(manifest_dir),
        "epoch": epoch,
        "jsonl_counts": counts,
        "replay_claim": False,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }


__all__ = [
    "CHAcquisitionFrontierProjection",
    "CHStatusPayload",
    "census_payload",
    "main",
    "status_payload",
]
