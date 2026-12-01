#!/usr/bin/env python3
"""Baseline-red ledger for the CI shard gate.

The ledger records previously observed test failures by pytest node id and a
short failure signature.  It is evidence for attribution.  It does not waive a
red unless the gate is invoked with ``--allow-baseline-reds``, and even then
only an exact node-id and signature match is inherited.  A different signature
is a new red.

Regeneration adds newly observed reds and keeps every previous entry whose
node id disappeared or is now skipped.  Those retained ids are reported and
are not counted as improvements.  A banked id has disappeared only when the
completed selection observed it passing; an id the selection never collected,
or one the run left without a complete node-id account, is reported separately
and never as a disappearance.

The committed file starts empty.  Fill it from a real junit or log run:

    uv run python scripts/ci_baseline_reds.py regenerate \\
        --baseline tests/data/ci_baseline_reds.json \\
        --junit-dir .tmp/ci-shard-junit/<run-id> \\
        --out tests/data/ci_baseline_reds.json
"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

SCHEMA = "lawvm_ci_baseline_reds.v1"
SIGNATURE_LIMIT = 180
DEFAULT_BASELINE_RELATIVE = Path("tests/data/ci_baseline_reds.json")

_SUMMARY_RE = re.compile(
    r"=+\s*(?P<body>\d[\d\w ,+]+?)\s+in\s+[0-9.]+s(?:\s+\([^)]*\))?\s*=+"
)
_COUNT_RE = re.compile(
    r"(?P<count>\d+)\s+(?P<kind>failed|passed|error|errors|skipped)\b"
)
_NODE_RE = re.compile(
    r"^(?P<kind>FAILED|ERROR|SKIPPED)\s+(?P<node>\S+?)(?:\s+-\s+(?P<message>.*))?$"
)
_COUNT_KINDS = {
    "failed": "failed",
    "passed": "passed",
    "error": "errors",
    "errors": "errors",
    "skipped": "skipped",
}


@dataclass(frozen=True, slots=True)
class BaselineRed:
    """One banked failure: node id plus the normalized signature."""

    node_id: str
    signature: str


@dataclass(frozen=True, slots=True)
class ObservedFailure:
    """One failure or error observed in a shard log or junit file."""

    shard: str
    node_id: str
    outcome: Literal["failed", "error"]
    signature: str


@dataclass(frozen=True, slots=True)
class ShardObservation:
    """Counted result of one shard, plus the node ids used for attribution."""

    shard: str
    exit_code: int
    elapsed_seconds: float
    passed: int | None
    failed: int | None
    errors: int | None
    skipped: int | None
    failures: tuple[ObservedFailure, ...]
    skipped_ids: tuple[str, ...]
    observed_ids: tuple[str, ...]
    identity_population_known: bool
    unattributed: bool

    @property
    def status(self) -> Literal["pass", "fail", "error"]:
        if self.unattributed:
            return "error"
        if (
            self.failures
            or (self.failed or 0) > 0
            or (self.errors or 0) > 0
            or self.exit_code != 0
        ):
            return "fail"
        return "pass"


@dataclass(frozen=True, slots=True)
class BaselineReport:
    """Classification of one run against the ledger."""

    inherited: tuple[ObservedFailure, ...]
    new_reds: tuple[ObservedFailure, ...]
    signature_changed: tuple[tuple[BaselineRed, ObservedFailure], ...]
    disappeared: tuple[BaselineRed, ...]
    not_observed: tuple[BaselineRed, ...]
    unjudged: tuple[BaselineRed, ...]
    newly_skipped: tuple[BaselineRed, ...]
    disappearance_assessed: bool


def failure_signature(message: str) -> str:
    """Collapse a failure message to the short ledger signature."""

    collapsed = " ".join(message.replace("\r", " ").replace("\n", " ").split())
    if len(collapsed) > SIGNATURE_LIMIT:
        return collapsed[:SIGNATURE_LIMIT]
    return collapsed


def _require_object(value: object, label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise ValueError(f"{label} must be a JSON object")
    return cast(dict[str, object], value)


def load_baseline(path: Path) -> tuple[BaselineRed, ...]:
    """Load the ledger.  Unknown shape is an error, not an empty ledger."""

    payload = _require_object(json.loads(path.read_text(encoding="utf-8")), str(path))
    if set(payload) != {"schema", "entries"}:
        raise ValueError(f"{path} keys must be exactly schema and entries")
    if payload.get("schema") != SCHEMA:
        raise ValueError(f"{path} schema must be {SCHEMA!r}")
    raw_entries = payload.get("entries")
    if type(raw_entries) is not list:
        raise ValueError(f"{path} entries must be a list")
    entries: list[BaselineRed] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_entries):
        item = _require_object(raw, f"{path} entries[{index}]")
        if set(item) != {"node_id", "signature"}:
            raise ValueError(f"{path} entries[{index}] keys must be node_id and signature")
        node_id = item.get("node_id")
        signature = item.get("signature")
        if type(node_id) is not str or not _node_id_ok(node_id):
            raise ValueError(f"{path} entries[{index}] node_id is not a test id")
        if type(signature) is not str:
            raise ValueError(f"{path} entries[{index}] signature must be a string")
        if node_id in seen:
            raise ValueError(f"{path} contains duplicate node_id {node_id!r}")
        seen.add(node_id)
        entries.append(BaselineRed(node_id=node_id, signature=signature))
    entries.sort(key=lambda item: item.node_id)
    return tuple(entries)


def dump_baseline(entries: tuple[BaselineRed, ...]) -> str:
    """Serialize the ledger in node-id order."""

    ordered = tuple(sorted(entries, key=lambda item: item.node_id))
    payload = {
        "schema": SCHEMA,
        "entries": [
            {"node_id": item.node_id, "signature": item.signature}
            for item in ordered
        ],
    }
    return json.dumps(payload, indent=2) + "\n"


def resolve_baseline(explicit: str | None) -> Path | None:
    """Return the ledger path, or None when attribution is explicitly off.

    An explicit path that does not exist is an error.  The default committed
    ledger is used when it is present and the caller did not disable it.
    """

    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise ValueError(f"baseline red ledger not found: {path}")
        return path
    env = os.environ.get("LAWVM_CI_BASELINE_REDS", "").strip()
    if env in {"0", "none"}:
        return None
    if env:
        path = Path(env)
        if not path.is_file():
            raise ValueError(f"baseline red ledger not found: {path}")
        return path
    default = Path(__file__).resolve().parents[1] / DEFAULT_BASELINE_RELATIVE
    if default.is_file():
        return default
    return None


def _node_id_ok(node_id: str) -> bool:
    return "::" in node_id or node_id.endswith(".py")


def _parse_summary_counts(text: str) -> dict[str, int] | None:
    matches = list(_SUMMARY_RE.finditer(text))
    if not matches:
        return None
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for count_text, kind in _COUNT_RE.findall(matches[-1].group("body")):
        counts[_COUNT_KINDS[kind]] = int(count_text)
    return counts


def _parse_log_records(
    text: str,
) -> tuple[list[tuple[Literal["failed", "error"], str, str]], list[str]]:
    failures: list[tuple[Literal["failed", "error"], str, str]] = []
    skipped: list[str] = []
    for line in text.splitlines():
        match = _NODE_RE.match(line.strip())
        if match is None:
            continue
        node_id = match.group("node")
        if not _node_id_ok(node_id):
            continue
        kind = match.group("kind")
        message = match.group("message") or ""
        if kind == "SKIPPED":
            skipped.append(node_id)
            continue
        outcome: Literal["failed", "error"] = "error" if kind == "ERROR" else "failed"
        failures.append((outcome, node_id, failure_signature(message)))
    return failures, skipped


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def node_id_from_testcase(case: ET.Element) -> str:
    """Rebuild a pytest node id from a junit testcase element."""

    file_attr = case.get("file") or ""
    name = case.get("name") or ""
    classname = case.get("classname") or ""
    if file_attr:
        file_parts = Path(file_attr).with_suffix("").parts
        class_parts = classname.split(".") if classname else []
        index = 0
        for part in file_parts:
            if index < len(class_parts) and class_parts[index] == part:
                index += 1
            else:
                break
        extra = [part for part in class_parts[index:] if part]
        pieces = [file_attr, *extra]
        if name:
            pieces.append(name)
        return "::".join(pieces)
    if classname and name:
        return f"{classname}::{name}"
    return name or classname


def _parse_junit(
    junit_text: str,
) -> tuple[dict[str, int], list[tuple[Literal["failed", "error"], str, str]], list[str], list[str]]:
    try:
        root = ET.fromstring(junit_text)
    except ET.ParseError as exc:
        raise ValueError(f"junit XML is not parseable: {exc}") from exc
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    failures: list[tuple[Literal["failed", "error"], str, str]] = []
    skipped: list[str] = []
    observed: list[str] = []
    for case in root.iter():
        if _local_name(case.tag) != "testcase":
            continue
        node_id = node_id_from_testcase(case)
        if not _node_id_ok(node_id):
            raise ValueError(f"junit testcase has no test id: {node_id!r}")
        observed.append(node_id)
        failure = next((child for child in case if _local_name(child.tag) == "failure"), None)
        error = next((child for child in case if _local_name(child.tag) == "error"), None)
        skip = next((child for child in case if _local_name(child.tag) == "skipped"), None)
        if failure is not None:
            counts["failed"] += 1
            failures.append(("failed", node_id, failure_signature(failure.get("message") or failure.text or "")))
        elif error is not None:
            counts["errors"] += 1
            failures.append(("error", node_id, failure_signature(error.get("message") or error.text or "")))
        elif skip is not None:
            counts["skipped"] += 1
            skipped.append(node_id)
        else:
            counts["passed"] += 1
    return counts, failures, skipped, observed


def observe_shard(
    *,
    shard: str,
    exit_code: int,
    elapsed_seconds: float,
    log_text: str,
    junit_text: str = "",
) -> ShardObservation:
    """Build one shard account from pytest log text and optional junit XML.

    Junit wins for counts, signatures, and the collected node-id population.
    Log lines fill in failures and skips that the junit file does not name.
    """

    if type(exit_code) is not int:
        raise TypeError("exit_code must be an int")
    if type(elapsed_seconds) is not float and type(elapsed_seconds) is not int:
        raise TypeError("elapsed_seconds must be a number")
    if elapsed_seconds < 0:
        raise ValueError("elapsed_seconds must be non-negative")
    log_failures, log_skipped = _parse_log_records(log_text)
    summary = _parse_summary_counts(log_text)
    junit_failures: list[tuple[Literal["failed", "error"], str, str]] = []
    junit_skipped: list[str] = []
    observed_ids: list[str] = []
    identity_known = False
    if junit_text.strip():
        counts, junit_failures, junit_skipped, observed_ids = _parse_junit(junit_text)
        summary = counts
        identity_known = True
    by_node: dict[str, ObservedFailure] = {}
    for outcome, node_id, signature in log_failures:
        by_node[node_id] = ObservedFailure(
            shard=shard,
            node_id=node_id,
            outcome=outcome,
            signature=signature,
        )
    for outcome, node_id, signature in junit_failures:
        by_node[node_id] = ObservedFailure(
            shard=shard,
            node_id=node_id,
            outcome=outcome,
            signature=signature,
        )
    skipped_ids = tuple(dict.fromkeys([*log_skipped, *junit_skipped]))
    failures = tuple(sorted(by_node.values(), key=lambda item: item.node_id))
    passed = None if summary is None else summary["passed"]
    failed = None if summary is None else summary["failed"]
    errors = None if summary is None else summary["errors"]
    skipped_count = None if summary is None else summary["skipped"]
    accounted_failed = sum(1 for item in failures if item.outcome == "failed")
    accounted_errors = sum(1 for item in failures if item.outcome == "error")
    unattributed = False
    if failed is not None and failed != accounted_failed:
        unattributed = True
    if errors is not None and errors != accounted_errors:
        unattributed = True
    if exit_code != 0 and failed is None and errors is None and not failures:
        unattributed = True
    if identity_known:
        observed = tuple(dict.fromkeys([*observed_ids, *(item.node_id for item in failures), *skipped_ids]))
    else:
        observed = ()
        identity_known = False
    return ShardObservation(
        shard=shard,
        exit_code=exit_code,
        elapsed_seconds=float(elapsed_seconds),
        passed=passed,
        failed=failed,
        errors=errors,
        skipped=skipped_count,
        failures=failures,
        skipped_ids=skipped_ids,
        observed_ids=observed,
        identity_population_known=identity_known,
        unattributed=unattributed,
    )


def classify(
    ledger: tuple[BaselineRed, ...],
    observations: tuple[ShardObservation, ...] | list[ShardObservation],
) -> BaselineReport:
    """Classify observed reds.  Missing ledger ids are not treated as fixes.

    Disappearance is assessed only when every shard published a junit node-id
    population and that account is fully attributed.  A crash must not make
    unrun ledger ids look like they passed.  A skip named in the log or junit
    is reported even when the rest of the population is incomplete.

    A banked id has disappeared only when the completed selection observed it
    passing.  An id the selection never collected is reported as not observed,
    and an id the incomplete account cannot judge is reported as unjudged.
    """

    failed_by_id: dict[str, ObservedFailure] = {}
    for observation in observations:
        for failure in observation.failures:
            failed_by_id.setdefault(failure.node_id, failure)
    skipped_ids = {
        node_id
        for observation in observations
        for node_id in observation.skipped_ids
        if node_id not in failed_by_id
    }
    population_known = bool(observations) and all(
        observation.identity_population_known and not observation.unattributed
        for observation in observations
    )
    ledger_by_id = {item.node_id: item for item in ledger}
    inherited: list[ObservedFailure] = []
    new_reds: list[ObservedFailure] = []
    signature_changed: list[tuple[BaselineRed, ObservedFailure]] = []
    for failure in sorted(failed_by_id.values(), key=lambda item: item.node_id):
        banked = ledger_by_id.get(failure.node_id)
        if banked is not None and banked.signature == failure.signature:
            inherited.append(failure)
            continue
        if banked is not None:
            signature_changed.append((banked, failure))
        new_reds.append(failure)
    disappeared: list[BaselineRed] = []
    not_observed: list[BaselineRed] = []
    unjudged: list[BaselineRed] = []
    newly_skipped: list[BaselineRed] = []
    observed_passing = {
        node_id
        for observation in observations
        for node_id in observation.observed_ids
        if node_id not in failed_by_id and node_id not in skipped_ids
    }
    for entry in ledger:
        if entry.node_id in failed_by_id:
            continue
        if entry.node_id in skipped_ids:
            newly_skipped.append(entry)
            continue
        if entry.node_id in observed_passing:
            disappeared.append(entry)
        elif population_known:
            not_observed.append(entry)
        else:
            unjudged.append(entry)
    return BaselineReport(
        inherited=tuple(inherited),
        new_reds=tuple(new_reds),
        signature_changed=tuple(signature_changed),
        disappeared=tuple(disappeared),
        not_observed=tuple(not_observed),
        unjudged=tuple(unjudged),
        newly_skipped=tuple(newly_skipped),
        disappearance_assessed=population_known,
    )


def regenerate_ledger(
    ledger: tuple[BaselineRed, ...],
    observations: tuple[ShardObservation, ...] | list[ShardObservation],
) -> tuple[tuple[BaselineRed, ...], BaselineReport]:
    """Add new reds.  Keep disappeared and newly skipped entries in place.

    A signature change does not overwrite the banked signature.  The report
    names that change; dropping or rewriting it would count as an improvement
    the run did not establish.
    """

    report = classify(ledger, observations)
    by_id = {item.node_id: item for item in ledger}
    for failure in report.new_reds:
        if failure.node_id not in by_id:
            by_id[failure.node_id] = BaselineRed(
                node_id=failure.node_id,
                signature=failure.signature,
            )
    entries = tuple(sorted(by_id.values(), key=lambda item: item.node_id))
    return entries, report


def gate_exit_code(
    report: BaselineReport,
    observations: tuple[ShardObservation, ...] | list[ShardObservation],
    *,
    allow_baseline_reds: bool,
    stage_failures: tuple[str, ...] = (),
) -> int:
    """Return 0 only when every required failure is an exact inherited red.

    Stage failures, unattributed shard errors, and new or signature-changed
    reds always fail.  Inherited reds fail unless ``allow_baseline_reds``.
    Disappeared and newly skipped ids do not change the exit by themselves.
    """

    if stage_failures or report.new_reds:
        return 1
    if any(observation.unattributed or observation.status == "error" for observation in observations):
        return 1
    inherited_ids = {item.node_id for item in report.inherited}
    if report.inherited and not allow_baseline_reds:
        return 1
    for observation in observations:
        if observation.exit_code == 0:
            continue
        if not allow_baseline_reds:
            return 1
        if not observation.failures:
            return 1
        if any(item.node_id not in inherited_ids for item in observation.failures):
            return 1
    return 0


def _count_cell(value: int | None) -> str:
    if value is None:
        return "-"
    return str(value)


def format_summary(
    observations: tuple[ShardObservation, ...] | list[ShardObservation],
    report: BaselineReport,
    *,
    allow_baseline_reds: bool,
    baseline_path: str | None,
    stage_failures: tuple[str, ...] = (),
) -> str:
    """Render the shard table and the inherited/new/disappeared account."""

    inherited_ids = {item.node_id for item in report.inherited}
    new_ids = {item.node_id for item in report.new_reds}
    lines = ["=== shard result table ==="]
    header = (
        f"{'shard':<28} {'status':<6} {'passed':>7} {'failed':>7} "
        f"{'errors':>7} {'duration_s':>11} {'inherited':>10} {'new':>5}"
    )
    lines.append(header)
    for observation in observations:
        inherited_count = sum(1 for item in observation.failures if item.node_id in inherited_ids)
        new_count = sum(1 for item in observation.failures if item.node_id in new_ids)
        lines.append(
            f"{observation.shard:<28} {observation.status:<6} "
            f"{_count_cell(observation.passed):>7} {_count_cell(observation.failed):>7} "
            f"{_count_cell(observation.errors):>7} {observation.elapsed_seconds:11.3f} "
            f"{inherited_count:10d} {new_count:5d}"
        )
    if baseline_path is None:
        lines.append("baseline: (none); every parsed red is new")
    else:
        lines.append(f"baseline: {baseline_path}")
    lines.append(
        "baseline reds: "
        f"inherited={len(report.inherited)} "
        f"new={len(report.new_reds)} "
        f"signature_changed={len(report.signature_changed)}"
    )
    if report.inherited:
        lines.append("inherited reds:")
        for failure in report.inherited:
            lines.append(f"  {failure.node_id} [{failure.outcome}] {failure.signature}")
    if allow_baseline_reds:
        lines.append("allow-baseline-reds: inherited signature matches do not fail the gate")
    else:
        lines.append("allow-baseline-reds: off; inherited reds still fail the gate")
    if report.signature_changed:
        lines.append("signature changed (counted as new, banked signature retained):")
        for banked, observed in report.signature_changed:
            lines.append(f"  {observed.node_id}")
            lines.append(f"    banked: {banked.signature}")
            lines.append(f"    observed: {observed.signature}")
    if report.new_reds:
        lines.append("new reds:")
        for failure in report.new_reds:
            lines.append(f"  {failure.node_id} [{failure.outcome}] {failure.signature}")
    if report.disappearance_assessed:
        lines.append(
            "disappeared ledger ids (retained, not an improvement): "
            f"{len(report.disappeared)} (observed passing in the selected population)"
        )
        for entry in report.disappeared:
            lines.append(f"  {entry.node_id}")
        lines.append(
            "banked ids outside the selected test population (retained, not an improvement): "
            f"{len(report.not_observed)}"
        )
        for entry in report.not_observed:
            lines.append(f"  {entry.node_id}")
    else:
        lines.append(
            "disappearance not assessed: shard account incomplete; "
            f"unjudged ledger ids: {len(report.unjudged)}"
        )
    lines.append(
        "newly skipped ledger ids (retained, not an improvement): "
        f"{len(report.newly_skipped)}"
    )
    for entry in report.newly_skipped:
        lines.append(f"  {entry.node_id}")
    if stage_failures:
        lines.append("stage failures:")
        for name in stage_failures:
            lines.append(f"  {name}")
    for observation in observations:
        if observation.unattributed:
            lines.append(f"unattributed shard error: {observation.shard} exit={observation.exit_code}")
    return "\n".join(lines) + "\n"


def format_regenerate_report(report: BaselineReport, *, added: int) -> str:
    """Report ledger edits without describing retention as an improvement."""

    lines = [
        f"added={added}",
        f"signature changes left banked={len(report.signature_changed)}",
        (
            "disappeared ledger ids (retained, not an improvement): "
            f"{len(report.disappeared)} (observed passing in the selected population)"
        ),
        (
            "banked ids outside the selected test population (retained, not an improvement): "
            f"{len(report.not_observed)}"
        ),
    ]
    for entry in report.disappeared:
        lines.append(f"  {entry.node_id}")
    for entry in report.not_observed:
        lines.append(f"  {entry.node_id}")
    lines.append(
        "newly skipped ledger ids (retained, not an improvement): "
        f"{len(report.newly_skipped)}"
    )
    for entry in report.newly_skipped:
        lines.append(f"  {entry.node_id}")
    if not report.disappearance_assessed:
        lines.append(
            "disappearance not assessed: shard account incomplete; "
            f"unjudged ledger ids: {len(report.unjudged)}"
        )
    return "\n".join(lines) + "\n"


def _read_exits(path: Path) -> dict[str, tuple[int, float]]:
    exits: dict[str, tuple[int, float]] = {}
    if not path.is_file():
        return exits
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        payload = _require_object(json.loads(line), f"{path}:{line_number}")
        shard = payload.get("shard")
        exit_code = payload.get("exit_code")
        elapsed = payload.get("elapsed_seconds")
        if type(shard) is not str or not shard:
            raise ValueError(f"{path}:{line_number} shard must be text")
        if type(exit_code) is not int:
            raise ValueError(f"{path}:{line_number} exit_code must be an int")
        if type(elapsed) is int:
            elapsed_seconds = float(elapsed)
        elif type(elapsed) is float:
            elapsed_seconds = elapsed
        else:
            raise ValueError(f"{path}:{line_number} elapsed_seconds must be a number")
        exits[shard] = (exit_code, elapsed_seconds)
    return exits


def observations_from_disk(
    *,
    junit_dir: Path | None,
    log_dir: Path | None,
    exits_path: Path | None,
    junit_paths: tuple[Path, ...] = (),
    log_paths: tuple[Path, ...] = (),
) -> tuple[ShardObservation, ...]:
    """Load per-shard logs, junit files, and exit records."""

    logs: dict[str, str] = {}
    junits: dict[str, str] = {}
    exits: dict[str, tuple[int, float]] = {}
    if exits_path is not None:
        exits.update(_read_exits(exits_path))
    junit_files = list(junit_paths)
    if junit_dir is not None and junit_dir.is_dir():
        junit_files.extend(sorted(junit_dir.glob("*.xml")))
    for path in junit_files:
        junits[path.stem] = path.read_text(encoding="utf-8")
    log_files = list(log_paths)
    if log_dir is not None and log_dir.is_dir():
        log_files.extend(sorted(log_dir.glob("*.log")))
    for path in log_files:
        logs[path.stem] = path.read_text(encoding="utf-8")
    names = sorted({*logs, *junits, *exits})
    observations: list[ShardObservation] = []
    for shard in names:
        exit_code, elapsed = exits.get(shard, (0, 0.0))
        if shard not in exits and shard in junits:
            # A junit file with failures still has to fail the gate when the
            # runner did not record an exit.  Infer a nonzero exit from reds
            # after parse; observe_shard applies the caller's exit first.
            exit_code = 0
        observation = observe_shard(
            shard=shard,
            exit_code=exit_code,
            elapsed_seconds=elapsed,
            log_text=logs.get(shard, ""),
            junit_text=junits.get(shard, ""),
        )
        if shard not in exits and (observation.failed or 0) + (observation.errors or 0) > 0:
            observation = ShardObservation(
                shard=observation.shard,
                exit_code=1,
                elapsed_seconds=observation.elapsed_seconds,
                passed=observation.passed,
                failed=observation.failed,
                errors=observation.errors,
                skipped=observation.skipped,
                failures=observation.failures,
                skipped_ids=observation.skipped_ids,
                observed_ids=observation.observed_ids,
                identity_population_known=observation.identity_population_known,
                unattributed=observation.unattributed,
            )
        observations.append(observation)
    return tuple(observations)


def _collect_named_paths(values: list[Path] | None) -> tuple[Path, ...]:
    if not values:
        return ()
    return tuple(values)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    regenerate = subparsers.add_parser("regenerate", help="add observed reds; retain disappeared ids")
    regenerate.add_argument("--baseline", type=Path, required=True)
    regenerate.add_argument("--out", type=Path, required=True)
    regenerate.add_argument("--junit", type=Path, action="append", dest="junit_paths")
    regenerate.add_argument("--junit-dir", type=Path)
    regenerate.add_argument("--log", type=Path, action="append", dest="log_paths")
    regenerate.add_argument("--log-dir", type=Path)
    regenerate.add_argument("--exits", type=Path)
    gate = subparsers.add_parser("gate", help="print the shard table and return the gate status")
    gate.add_argument("--baseline", type=Path)
    gate.add_argument("--junit", type=Path, action="append", dest="junit_paths")
    gate.add_argument("--junit-dir", type=Path)
    gate.add_argument("--log", type=Path, action="append", dest="log_paths")
    gate.add_argument("--log-dir", type=Path)
    gate.add_argument("--exits", type=Path)
    gate.add_argument("--allow-baseline-reds", action="store_true")
    gate.add_argument("--stage-failure", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == "regenerate":
            if args.baseline.is_file():
                ledger = load_baseline(args.baseline)
            else:
                ledger = ()
            observations = observations_from_disk(
                junit_dir=args.junit_dir,
                log_dir=args.log_dir,
                exits_path=args.exits,
                junit_paths=_collect_named_paths(args.junit_paths),
                log_paths=_collect_named_paths(args.log_paths),
            )
            updated, report = regenerate_ledger(ledger, observations)
            added = len(updated) - len(ledger)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(dump_baseline(updated), encoding="utf-8")
            sys.stdout.write(format_regenerate_report(report, added=added))
            print(f"wrote {args.out}")
            return 0
        if args.command == "gate":
            if args.baseline is not None:
                ledger_path: Path | None = args.baseline
                ledger = load_baseline(args.baseline)
            else:
                ledger_path = resolve_baseline(None)
                ledger = () if ledger_path is None else load_baseline(ledger_path)
            observations = observations_from_disk(
                junit_dir=args.junit_dir,
                log_dir=args.log_dir,
                exits_path=args.exits,
                junit_paths=_collect_named_paths(args.junit_paths),
                log_paths=_collect_named_paths(args.log_paths),
            )
            report = classify(ledger, observations)
            stage_failures = tuple(args.stage_failure)
            sys.stdout.write(
                format_summary(
                    observations,
                    report,
                    allow_baseline_reds=args.allow_baseline_reds,
                    baseline_path=None if ledger_path is None else str(ledger_path),
                    stage_failures=stage_failures,
                )
            )
            return gate_exit_code(
                report,
                observations,
                allow_baseline_reds=args.allow_baseline_reds,
                stage_failures=stage_failures,
            )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
