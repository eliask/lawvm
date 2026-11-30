"""Per-amendment op dump and diff between two compiler revisions.

A *unit* is one (target statute, amending act) pair. ``dump`` runs a frontend's
production compile entry for each target and writes, per unit, three lists:
the operations the compiler emitted for that target; the typed residual rows
that account for what it did not emit; and observation rows, which the
compiler emits whatever happened (stage bookkeeping, classifications every
input receives, the backstop that names an input as having produced nothing)
and which therefore account for nothing. ``diff`` reads two dumps (one from
each revision) and puts every unit in exactly one bucket:

``equal``
    Same operations, residual rows and observation rows.
``new_residual``
    The head keeps every base operation and residual row and adds a residual.
    This report groups a target and amending act together, so it does not infer
    that a new residual accounts for a dropped operation within that act.
``new_only``
    The head keeps every base operation and adds one or more operations, without
    losing any prior residual or observation row.
``differ``
    Anything else, including dropped operations even when an unbound residual
    was added, lost prior residual or observation rows, or changed operations.
    Each one is read against the source.
``missing``
    A unit absent from one of the dumps: the evidence is incomplete.

The population is declared before any filtering from a list the parser does
not produce (the UK effects feed, the NZ reprint endnotes, the EE
consolidation's amendment list). Units the dumps hold outside the population
(an unattributed bucket, an act the list does not name) are bucketed too and
reported separately. ``diff`` exits 1 when a population unit is missing or an
outside unit is not ``equal``. An in-population ``differ`` is report data for
source review and does not make the measured population incomplete or change
that exit policy. Run the base revision from its own checkout so its parser is
the one measured::

    cd <base checkout> && uv run python -I -B <head>/src/lawvm/tools/op_diff.py \\
        dump --frontend uk --targets targets.txt --out base.jsonl
    uv run python -m lawvm.tools.op_diff dump --frontend uk --targets targets.txt --out head.jsonl
    uv run python -m lawvm.tools.op_diff population --frontend uk --targets targets.txt --out pop.txt
    uv run python -m lawvm.tools.op_diff diff --population pop.txt base.jsonl head.jsonl

Archives are opened read-only and no adapter makes a network call.

The module imports only the standard library at top level so it can run as a
script against another checkout's ``lawvm`` package.
"""

import argparse
import contextlib
import dataclasses
import enum
import functools
import json
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from farchive import Farchive

    from lawvm.estonia.replay import EEPitResult

UNIT_SEPARATOR = "|"
UNATTRIBUTED_ACT = "<unattributed>"

Bucket = Literal["equal", "new_residual", "new_only", "differ", "missing"]
BUCKETS: tuple[Bucket, ...] = ("equal", "new_residual", "new_only", "differ", "missing")


def unit_id(target: str, act: str) -> str:
    return f"{target}{UNIT_SEPARATOR}{act}"


def to_wire(value: Any) -> Any:
    """Generic JSON projection of a compiler carrier (dataclasses, enums, mappings)."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, enum.Enum):
        return to_wire(value.value)
    if isinstance(value, Mapping):
        return {str(k): to_wire(value[k]) for k in sorted(value, key=str)}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_wire(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (frozenset, set)):
        return sorted((to_wire(v) for v in value), key=_canonical_json)
    if isinstance(value, (tuple, list)):
        return [to_wire(v) for v in value]
    if isinstance(value, bytes):
        return {"bytes_len": len(value)}
    raise TypeError(f"op_diff.to_wire has no projection for {type(value).__qualname__}")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitRecord:
    """What one amending act contributed to one target in one revision."""

    unit: str
    ops: tuple[Any, ...]
    residuals: tuple[Any, ...]
    observations: tuple[Any, ...] = ()

    @property
    def accounted(self) -> bool:
        """An op or a residual row; observation rows account for nothing."""
        return bool(self.ops or self.residuals)

    def to_json(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "ops": list(self.ops),
            "residuals": list(self.residuals),
            "observations": list(self.observations),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetDump:
    """Every unit one compile of ``target`` produced.

    ``population`` is the target's amending acts from the frontend's
    parser-independent list; ``units`` holds a record for each of them (empty
    when the compile produced nothing for it) and for any other act the
    compile attributed rows to.
    """

    target: str
    population: tuple[str, ...]
    units: Mapping[str, UnitRecord]
    population_issue: str = ""

    def unaccounted(self) -> tuple[str, ...]:
        """Population acts that contributed no op and no residual to the target."""
        return tuple(
            act for act in self.population if not self.units[unit_id(self.target, act)].accounted
        )


Rows = Mapping[str, Sequence[Any]]


def build_target_dump(
    target: str,
    population: Iterable[str],
    ops_by_act: Rows,
    residuals_by_act: Rows,
    observations_by_act: Rows | None = None,
    *,
    population_issue: str = "",
) -> TargetDump:
    observed = observations_by_act or {}
    pop = tuple(dict.fromkeys(population))
    acts = list(pop) + sorted(
        (set(ops_by_act) | set(residuals_by_act) | set(observed)) - set(pop)
    )
    units = {
        unit_id(target, act): UnitRecord(
            unit=unit_id(target, act),
            ops=tuple(ops_by_act.get(act, ())),
            residuals=tuple(residuals_by_act.get(act, ())),
            observations=tuple(observed.get(act, ())),
        )
        for act in acts
    }
    return TargetDump(target=target, population=pop, units=units, population_issue=population_issue)


# ---------------------------------------------------------------------------
# Bucketing
# ---------------------------------------------------------------------------


def _multiset(rows: Sequence[Any]) -> Counter[str]:
    return Counter(_canonical_json(r) for r in rows)


def classify_unit(base: UnitRecord | None, head: UnitRecord | None) -> Bucket:
    if base is None or head is None:
        return "missing"
    base_ops, head_ops = _multiset(base.ops), _multiset(head.ops)
    base_res, head_res = _multiset(base.residuals), _multiset(head.residuals)
    if (
        base_ops == head_ops
        and base_res == head_res
        and _multiset(base.observations) == _multiset(head.observations)
    ):
        return "equal"
    base_observations = _multiset(base.observations)
    head_observations = _multiset(head.observations)
    if (
        head_ops == base_ops
        and base_res < head_res
        and base_observations <= head_observations
    ):
        return "new_residual"
    if (
        base_ops < head_ops
        and base_res <= head_res
        and base_observations <= head_observations
    ):
        return "new_only"
    return "differ"


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitDelta:
    unit: str
    bucket: Bucket
    base_only_ops: tuple[Any, ...] = ()
    head_only_ops: tuple[Any, ...] = ()
    base_only_residuals: tuple[Any, ...] = ()
    head_only_residuals: tuple[Any, ...] = ()
    base_only_observations: tuple[Any, ...] = ()
    head_only_observations: tuple[Any, ...] = ()
    missing_from: tuple[str, ...] = ()


def _multiset_minus(a: Sequence[Any], b: Sequence[Any]) -> tuple[Any, ...]:
    remaining = _multiset(b)
    out = []
    for x in a:
        key = _canonical_json(x)
        if remaining[key]:
            remaining[key] -= 1
        else:
            out.append(x)
    return tuple(out)


def diff_unit(unit: str, base: UnitRecord | None, head: UnitRecord | None) -> UnitDelta:
    bucket = classify_unit(base, head)
    if base is None or head is None:
        missing = tuple(side for side, rec in (("base", base), ("head", head)) if rec is None)
        return UnitDelta(unit=unit, bucket=bucket, missing_from=missing)
    return UnitDelta(
        unit=unit,
        bucket=bucket,
        base_only_ops=_multiset_minus(base.ops, head.ops),
        head_only_ops=_multiset_minus(head.ops, base.ops),
        base_only_residuals=_multiset_minus(base.residuals, head.residuals),
        head_only_residuals=_multiset_minus(head.residuals, base.residuals),
        base_only_observations=_multiset_minus(base.observations, head.observations),
        head_only_observations=_multiset_minus(head.observations, base.observations),
    )


def _bucket_counts(deltas: Sequence[UnitDelta]) -> dict[str, int]:
    c = Counter(d.bucket for d in deltas)
    return {b: c.get(b, 0) for b in BUCKETS}


def _delta_json(d: UnitDelta) -> dict[str, Any]:
    return {k: v for k, v in dataclasses.asdict(d).items() if v not in ((), "")}


@dataclass(frozen=True, slots=True, kw_only=True)
class DumpDiff:
    population: tuple[str, ...]
    deltas: tuple[UnitDelta, ...]
    outside_deltas: tuple[UnitDelta, ...]

    def counts(self) -> dict[str, int]:
        return _bucket_counts(self.deltas)

    def outside_counts(self) -> dict[str, int]:
        return _bucket_counts(self.outside_deltas)

    @property
    def complete(self) -> bool:
        """All population units exist and every unit outside it is unchanged.

        In-population deltas are the report's subject, not an incomplete run.
        """
        return not self.counts()["missing"] and all(
            d.bucket == "equal" for d in self.outside_deltas
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "population_size": len(self.population),
            "buckets": self.counts(),
            "outside_population_buckets": self.outside_counts(),
            "units": [_delta_json(d) for d in self.deltas if d.bucket != "equal"],
            "outside_population_units": [
                _delta_json(d) for d in self.outside_deltas if d.bucket != "equal"
            ],
        }


def diff_dumps(
    population: Sequence[str],
    base: Mapping[str, UnitRecord],
    head: Mapping[str, UnitRecord],
) -> DumpDiff:
    pop = tuple(dict.fromkeys(population))
    outside = sorted((set(base) | set(head)) - set(pop))
    return DumpDiff(
        population=pop,
        deltas=tuple(diff_unit(u, base.get(u), head.get(u)) for u in pop),
        outside_deltas=tuple(diff_unit(u, base.get(u), head.get(u)) for u in outside),
    )


# ---------------------------------------------------------------------------
# Dump files
# ---------------------------------------------------------------------------


def _source_checkout() -> dict[str, str]:
    root = _repo_root()
    commit = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return {"source_root": str(root), "commit": commit}


def write_dump(path: Path, frontend: str, dumps: Iterable[TargetDump]) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        pending = Path(directory) / path.name
        with pending.open("w", encoding="utf-8") as fh:
            header = {"kind": "header", "frontend": frontend, **_source_checkout()}
            fh.write(_canonical_json(header) + "\n")
            for dump in dumps:
                for record in dump.units.values():
                    fh.write(_canonical_json({"kind": "unit", **record.to_json()}) + "\n")
        pending.replace(path)


def read_dump(path: Path) -> tuple[dict[str, Any], dict[str, UnitRecord]]:
    header: dict[str, Any] | None = None
    units: dict[str, UnitRecord] = {}
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{line_no}: dump row must be a JSON object")
        kind = row.get("kind")
        if line_no == 1:
            if kind != "header":
                raise ValueError(f"{path}:{line_no}: first dump row must be the header")
            if any(type(row.get(field)) is not str or not row[field] for field in (
                "frontend", "source_root", "commit"
            )):
                raise ValueError(
                    f"{path}:{line_no}: dump header requires frontend, source_root, and commit"
                )
            header = row
            continue
        if kind == "header":
            raise ValueError(f"{path}:{line_no}: dump must contain exactly one leading header")
        if kind != "unit":
            raise ValueError(f"{path}:{line_no}: expected an explicit unit row")
        unit = row.get("unit")
        if type(unit) is not str or not unit:
            raise ValueError(f"{path}:{line_no}: unit row requires a non-empty unit id")
        if any(not isinstance(row.get(field), list) for field in ("ops", "residuals", "observations")):
            raise ValueError(
                f"{path}:{line_no}: unit row requires ops, residuals, and observations arrays"
            )
        if unit in units:
            raise ValueError(f"{path}:{line_no}: duplicate unit {unit!r}")
        units[unit] = UnitRecord(
            unit=unit,
            ops=tuple(row["ops"]),
            residuals=tuple(row["residuals"]),
            observations=tuple(row["observations"]),
        )
    if header is None:
        raise ValueError(f"{path}: no leading header record")
    return header, units


def read_lines(path: Path) -> list[str]:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("#")]


# ---------------------------------------------------------------------------
# Frontend adapters: each calls that frontend's production compile entry.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class FrontendAdapter:
    """``population(target)`` lists unit ids from a parser-independent source;
    ``dump(target)`` compiles the target through the production entry."""

    population: Callable[[str], tuple[str, ...]]
    dump: Callable[[str], TargetDump]


def _repo_root() -> Path:
    """Checkout of the ``lawvm`` package being run (its archives are under data/)."""
    import lawvm

    return Path(lawvm.__file__).resolve().parents[2]


def _repo_data(name: str) -> Path:
    return _repo_root() / "data" / name


# --- Finland: unit = (statute, amendment); population = the amendments the
# published consolidation versions name. Replay compiles each amendment against
# the state the earlier ones left, so the unit is read from the per-amendment
# checkpoint offsets of one full replay. An exact whole-section replace that
# replay installs through the checked structural route emits no operation; its
# checked member terminal is that amendment's operation here.


def _fi_population_acts(target: str) -> tuple[str, ...]:
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.corpus import _archive_from_source
    from lawvm.tools.fi_aux_pit_probe import plan_snapshots

    archive = _archive_from_source(get_corpus_store(readonly=True))
    if archive is None:
        raise RuntimeError("Finlex corpus archive is absent")
    plans = plan_snapshots(archive, target)
    return tuple(dict.fromkeys(p.amendment_id for p in plans if p.amendment_id))


def _fi_population(target: str) -> tuple[str, ...]:
    return tuple(unit_id(target, act) for act in _fi_population_acts(target))


def _fi_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # Op ids and sequence numbers are positional within the amendment.
    wire.pop("op_id", None)
    wire.pop("sequence", None)
    return wire


def _fi_terminal_wire(terminal: Any) -> dict[str, Any]:
    # Prior-state roots and revisions change whenever an earlier amendment does;
    # keep what this amendment landed.
    return {
        "terminal": type(terminal).__name__,
        "source_terminal_kind": to_wire(terminal.source_terminal_kind),
        "resolved_target_path": to_wire(terminal.resolved_target_path),
        "transition_instant": terminal.transition_instant,
        "landed_section_root": terminal.landed_section_root,
    }


def _fi_refusal_types() -> tuple[type[Exception], ...]:
    """Typed whole-statute refusals: replay withholds the statute as a whole."""
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandParentOutsideCompositionOutcomeRefusal,
        FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
    )
    from lawvm.finland.replay_entrypoint import FinlandParentCompositionReceivingOutcomeRefusal
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    return (
        FinlandParentOutsideCompositionOutcomeRefusal,
        FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
        FinlandParentCompositionReceivingOutcomeRefusal,
        TransparentDirectSectionFamilyAssemblyRefusal,
    )


def _fi_dump(target: str) -> TargetDump:
    from lawvm.core.replay_contracts import ReplayCheckpoint
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml

    checkpoints: list[ReplayCheckpoint] = []

    def record_checkpoint(checkpoint: ReplayCheckpoint) -> None:
        checkpoints.append(checkpoint)

    legal_ops: list[Any] = []
    failed: list[Any] = []
    findings: list[Any] = []
    pathologies: list[Any] = []
    population = _fi_population_acts(target)
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    observations_by_act: dict[str, list[Any]] = defaultdict(list)
    try:
        result = call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=target,
                mode="legal_pit",
                quiet=True,
                corpus=get_corpus_store(readonly=True),
                checkpoint_callback=record_checkpoint,
            ),
            sinks=ReplayXmlSinks(
                lo_ops_out=legal_ops,
                failed_ops_out=failed,
                checkpoint_findings_out=findings,
                source_pathologies_out=pathologies,
            ),
        )
    except _fi_refusal_types() as refusal:
        # Checkpoint offsets are delivered only with a result, so the sinks are
        # attributed by the carriers' own amendment ids, and every listed
        # amendment carries the typed refusal that withheld the statute.
        for op in legal_ops:
            act = op.source.statute_id if op.source is not None else UNATTRIBUTED_ACT
            ops_by_act[act].append(_fi_op_wire(op))
        for op in failed:
            residuals_by_act[op.amendment_id or UNATTRIBUTED_ACT].append(
                {"sink": "failed_op", **to_wire(op)}
            )
        withheld = {
            "sink": "replay_refused",
            "refusal": type(refusal).__name__,
            "message": str(refusal),
        }
        for act in population:
            residuals_by_act[act].append(withheld)
        return build_target_dump(
            target, population, ops_by_act, residuals_by_act, observations_by_act
        )
    for cp in checkpoints:
        act = cp.amendment_id
        offsets = cp.signal_offsets
        if offsets is None:
            raise RuntimeError(f"FI checkpoint for {act} carries no signal offsets")
        lo = offsets.legal_operations
        ops_by_act[act].extend(_fi_op_wire(op) for op in legal_ops[lo.start : lo.end])
        fo = offsets.failed_ops
        residuals_by_act[act].extend(
            {"sink": "failed_op", **to_wire(op)} for op in failed[fo.start : fo.end]
        )
        sp = offsets.source_pathologies
        residuals_by_act[act].extend(
            {"sink": "source_pathology", **to_wire(row)} for row in pathologies[sp.start : sp.end]
        )
        fd = offsets.findings
        # Observation findings are stage bookkeeping every amendment receives.
        for finding in findings[fd.start : fd.end]:
            sink_rows = (
                observations_by_act if to_wire(finding.role) == "observation" else residuals_by_act
            )
            sink_rows[act].append({"sink": "finding", **to_wire(finding)})
    history = result.products.verified_parent_receiving_subject.compiled.history_input
    for wave in history.composition.waves:
        account = wave.account
        ops_by_act[account.affecting_work_id].extend(
            {"sink": "checked_member", **_fi_terminal_wire(t)} for t in account.member_terminals
        )
        residuals_by_act[account.affecting_work_id].extend(
            {"sink": "checked_residual", **_fi_terminal_wire(t)}
            for t in account.account_residual_terminals
        )
    return build_target_dump(target, population, ops_by_act, residuals_by_act, observations_by_act)


# --- United Kingdom: unit = (affected act, affecting act); population = effects feed.

# Rows that account for nothing. The source-pathology classification is emitted
# for every effect that reaches the compile loop, whatever its outcome. The
# three no-ops backstops are emitted exactly when an effect lowered to no
# operation and lowering recorded no reason: they name a drop, they do not
# account for it. The manual-frontier classification is emitted for every
# effect too; it is an account only when it classified the effect.
_UK_OBSERVATION_RULE_IDS = frozenset(
    {
        "uk_effect_source_pathology_classified",
        "uk_effect_lowering_no_ops_rejected",
        "uk_effect_nonstructural_lowering_no_ops_rejected",
        "uk_effect_nonstructural_unsupported_no_ops_observed",
    }
)
_UK_FRONTIER_RULE_ID = "uk_manual_compile_frontier_classified"
_UK_FRONTIER_RESIDUAL_STATUSES = frozenset({
    "manual_compile_candidate", "source_insufficient", "non_textual_or_out_of_scope",
    "deterministic_frontend_candidate", "source_or_feed_target_conflict",
})


def _uk_row_is_observation(row: Mapping[str, Any]) -> bool:
    rule_id = row.get("rule_id")
    if rule_id in _UK_OBSERVATION_RULE_IDS:
        return True
    if rule_id == _UK_FRONTIER_RULE_ID:
        return row.get("manual_compile_status") not in _UK_FRONTIER_RESIDUAL_STATUSES
    # Successful extraction, target expansion and source selection are diagnostics
    # too. Only a recorded refusal can explain why no operation was produced.
    if not rule_id or (row.get("blocking") is not True and row.get("strict_disposition") != "block"):
        return True
    from lawvm.core.compile_records import CompileRecord

    return not CompileRecord.from_mapping(row).is_blocking()


def _uk_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # ``sequence`` is the effect's position in the compile loop and moves whenever
    # an earlier effect changes; the rewrite witness tag embeds it.
    wire.pop("sequence", None)
    wire["provenance_tags"] = [
        t for t in wire.get("provenance_tags", []) if not str(t).startswith("rewrite_witness:")
    ]
    return wire


def _uk_population(target: str) -> tuple[str, ...]:
    from farchive import Farchive

    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive

    with Farchive(str(_repo_data("uk_legislation.farchive")), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive(target, archive)
    return tuple(unit_id(target, act) for act in sorted({e.affecting_act_id for e in effects}))


def _uk_dump(target: str) -> TargetDump:
    from farchive import Farchive

    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

    lowering: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    authority: list[dict[str, Any]] = []
    feed_parse: list[dict[str, Any]] = []
    with Farchive(str(_repo_data("uk_legislation.farchive")), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive(
            target, archive, parse_rejections_out=feed_parse
        )
        ops = UKReplayPipeline(_repo_root()).compile_ops_for_statute(
            target,
            archive=archive,
            preloaded_effects=effects or None,
            lowering_rejections_out=lowering,
            effect_diagnostics_out=diagnostics,
            authority_rejections_out=authority,
        )
    act_of_effect = {e.effect_id: e.affecting_act_id for e in effects}
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    for op in ops:
        act = op.source.statute_id if op.source is not None else UNATTRIBUTED_ACT
        ops_by_act[act].append(_uk_op_wire(op))
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    observations_by_act: dict[str, list[Any]] = defaultdict(list)
    for sink, rows in (
        ("lowering", lowering),
        ("effect_diagnostic", diagnostics),
        ("authority", authority),
        ("feed_parse", feed_parse),
    ):
        for row in rows:
            act = row.get("affecting_act_id") or act_of_effect.get(str(row.get("effect_id") or ""))
            sink_rows = observations_by_act if _uk_row_is_observation(row) else residuals_by_act
            sink_rows[act or UNATTRIBUTED_ACT].append({"sink": sink, **to_wire(row)})
    population = sorted({e.affecting_act_id for e in effects})
    # Only the native loader's feed defects can make this source list
    # unavailable. A downstream lowering refusal can still account for an act.
    population_issues = dict.fromkeys(
        str(row["reason"])
        for row in feed_parse
        if row.get("blocking") is True
        or row.get("rule_id") == "uk_effect_feed_pages_absent_recorded"
    )
    return build_target_dump(
        target, population, ops_by_act, residuals_by_act, observations_by_act,
        population_issue=" ".join(population_issues),
    )


# --- New Zealand: unit = (work, amending work); population = reprint endnotes.


def _nz_amending_works(target: str) -> tuple[str, ...]:
    from lawvm.new_zealand.acquisition import open_farchive
    from lawvm.new_zealand.dependencies import (
        extract_dependency_report,
        latest_xml_locator_for_work,
    )

    archive = open_farchive(_repo_data("nz_legislation.farchive"))
    try:
        version_id, locator = latest_xml_locator_for_work(archive, target)
        xml_bytes = archive.get(locator)
        if xml_bytes is None:
            raise RuntimeError(f"NZ latest version {locator} of {target} is not in the archive")
        report = extract_dependency_report(
            xml_bytes=xml_bytes,
            xml_locator=locator,
            work_id=target,
            version_id=version_id,
        )
    finally:
        archive.close()
    return tuple(sorted({w.work_id for w in report.amending_works} - {target}))


def _nz_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # Row ids and op ids are positional (``nz-opw-<index>``).
    wire.pop("row_id", None)
    if isinstance(wire.get("operation"), dict):
        wire["operation"].pop("op_id", None)
    return wire


def _nz_dump(target: str) -> TargetDump:
    from lawvm.new_zealand.chain_replay import build_archived_work_chain_replay

    report = build_archived_work_chain_replay(_repo_data("nz_legislation.farchive"), target, families="all")
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    for transition in report.transitions:
        for op in transition.all_ops:
            ops_by_act[op.amending_work_id or UNATTRIBUTED_ACT].append(_nz_op_wire(op))
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    for row in report.preflight.candidate_report.rows:
        if row.blocking_rule_id:
            wire = to_wire(row)
            wire.pop("row_id", None)
            wire.pop("operation_row_id", None)
            residuals_by_act[row.amending_work_id or UNATTRIBUTED_ACT].append(
                {"sink": "preflight", **wire}
            )
    for skip in report.skips:
        wire = to_wire(skip)
        wire.pop("row_id", None)
        residuals_by_act[skip.amending_work_id or UNATTRIBUTED_ACT].append(
            {"sink": "chain_skip", **wire}
        )
    return build_target_dump(target, _nz_amending_works(target), ops_by_act, residuals_by_act)


def _nz_population(target: str) -> tuple[str, ...]:
    return tuple(unit_id(target, act) for act in _nz_amending_works(target))


# --- Estonia: unit = (consolidation window, amending act); population = the
# oracle consolidation's amendment list (``muutmismarge``) not in the base.

@contextlib.contextmanager
def _ee_archive_only_access() -> Generator[None]:
    """Route RT fetches to the archive alone for the duration; a miss raises.

    The previously installed access is restored on exit.
    """
    import lawvm.estonia.acquisition.rt_defaults  # noqa: F401 - installs defaults first
    from lawvm.estonia.fetch import _BASE_URL, _looks_like_html, open_rt_archive
    from lawvm.estonia.rt_source_access import (
        RtSourceAccess,
        get_rt_source_access,
        install_rt_source_access,
    )
    from lawvm.estonia.rt_xml import normalize_aktviide

    def fetch_from_archive(akt_viide: str, archive: Any) -> bytes:
        url = f"{_BASE_URL}/akt/{normalize_aktviide(akt_viide)}.xml"
        data = archive.get(url)
        if not data or _looks_like_html(data):
            raise RuntimeError(f"Failed to fetch: {url} (archive-only access)")
        return data

    def no_oracle_lookup(*_args: Any) -> str | None:
        raise RuntimeError("op_diff passes oracle_id explicitly; no redactions-feed lookup")

    def open_readonly(db_path: Path | None = None, *, readonly: bool | None = None) -> Any:
        return open_rt_archive(db_path, readonly=True)

    previous = get_rt_source_access()
    install_rt_source_access(
        RtSourceAccess(
            fetch_rt_xml=fetch_from_archive,
            get_oracle_aktviide_for_pit=no_oracle_lookup,
            open_rt_archive=open_readonly,
        )
    )
    try:
        yield
    finally:
        install_rt_source_access(previous)


def _ee_window(target: str) -> tuple[str, str, str]:
    """``base_akt@as_of@oracle_akt`` names one EE consolidation window."""
    parts = target.split("@")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"EE target must be base_akt@as_of@oracle_akt; got {target!r}")
    return parts[0], parts[1], parts[2]


@contextlib.contextmanager
def _ee_archive() -> Generator["Farchive"]:
    from lawvm.estonia.fetch import open_rt_archive

    with _ee_archive_only_access():
        with contextlib.closing(
            open_rt_archive(_repo_data("ee_riigiteataja.farchive"), readonly=True)
        ) as archive:
            yield archive


def _ee_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # Replay re-stamps every op with its position in the whole stream.
    wire.pop("sequence", None)
    op_id = str(wire.get("op_id") or "")
    head, sep, tail = op_id.rpartition("-")
    if sep and tail.isdigit():
        wire["op_id"] = head
    return wire


def _ee_listed_acts(base: str, as_of: str, oracle: str, archive: Farchive) -> tuple[str, ...]:
    from lawvm.estonia.pair_planning import plan_ee_oracle_pair
    from lawvm.estonia.rt_source_access import fetch_rt_xml

    plan = plan_ee_oracle_pair(
        base_id=base, as_of=as_of, oracle_id=oracle,
        base_xml=fetch_rt_xml(base, archive), archive=archive,
    ).plan
    in_base = {ref.aktViide for ref in plan.base_refs}
    refs = [*plan.amendments_to_apply, *(r for r in plan.oracle_refs if r.aktViide not in in_base)]
    return tuple(dict.fromkeys(f"ee/{ref.aktViide}" for ref in refs))


def _ee_population(target: str) -> tuple[str, ...]:
    with _ee_archive() as archive:
        acts = _ee_listed_acts(*_ee_window(target), archive)
    return tuple(unit_id(target, act) for act in acts)


def _ee_dump(target: str) -> TargetDump:
    from lawvm.estonia.replay import replay_ee_to_pit

    base, as_of, oracle = _ee_window(target)
    with _ee_archive() as archive:
        listed_acts = _ee_listed_acts(base, as_of, oracle, archive)
        result = replay_ee_to_pit(base, as_of=as_of, archive=archive, oracle_id=oracle)
    if result.pair_plan is None:
        raise RuntimeError(f"EE window {target} has no pair plan: {result.error}")
    return _ee_attempt_dump(target, listed_acts, result)


def _ee_attempt_dump(target: str, listed_acts: tuple[str, ...], result: EEPitResult) -> TargetDump:
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    for op in result.compiled_ops:
        act = op.source.statute_id if op.source is not None else UNATTRIBUTED_ACT
        ops_by_act[act].append(_ee_op_wire(op))
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    for adj in result.adjudications:
        residuals_by_act[adj.source_statute or UNATTRIBUTED_ACT].append(
            {"sink": "adjudication", **to_wire(adj)}
        )
    rejected = result.apply_filter_result.rejected_items if result.apply_filter_result else ()
    for item in rejected:
        op = item.item
        act = op.source.statute_id if op.source is not None else UNATTRIBUTED_ACT
        residuals_by_act[act].append(
            {
                "sink": "apply_rejected",
                "reason_code": item.reason_code,
                "reason": item.reason,
                "blocking": item.blocking,
                "op": _ee_op_wire(op),
            }
        )
    return build_target_dump(target, listed_acts, ops_by_act, residuals_by_act)


# --- Norway: unit = (base act, amending act); population = the amending acts'
# own ``changesToDocuments`` header (Lovdata metadata, not the change parser).


@functools.cache
def _no_header_index() -> Mapping[str, tuple[str, ...]]:
    from lxml import etree
    from lxml import html as lxml_html

    from lawvm.norway.grafter import normalize_lovdata_refid
    from lawvm.norway.sources import open_no_archive

    by_base: dict[str, set[str]] = defaultdict(set)
    archive = open_no_archive(_repo_data("norway.farchive"), readonly=True)
    try:
        for locator in archive.locators("no://lovtid/%/amendment.xml"):
            data = archive.get(locator)
            if not data:
                continue
            act = "no/lovtid/" + locator.removeprefix("no://lovtid/").removesuffix(
                "/amendment.xml"
            )
            root = lxml_html.fromstring(data)
            for dd in cast(
                list[etree._Element],
                root.xpath(
                    "//*[contains(concat(' ', normalize-space(@class), ' '), "
                    "' changesToDocuments ')]"
                ),
            ):
                for li in cast(list[etree._Element], dd.xpath(".//li")):
                    text = "".join(str(part) for part in li.itertext())
                    ref = normalize_lovdata_refid(" ".join(text.split()))
                    if ref is not None:
                        by_base[ref].add(act)
    finally:
        archive.close()
    return {base: tuple(sorted(acts)) for base, acts in by_base.items()}


def _no_window(target: str) -> tuple[str, str]:
    """``base@as_of``; a bare corpus anchor id takes its frozen as_of."""
    base, sep, as_of = target.partition("@")
    if sep:
        return base, as_of
    from lawvm.tools.no_anchor_manifest import REAL_ANCHOR_NO_CORPUS

    for anchor, anchor_as_of in REAL_ANCHOR_NO_CORPUS:
        if anchor == base:
            return base, anchor_as_of
    raise ValueError(f"NO target {target!r} is not a corpus anchor; write base@as_of")


@functools.cache
def _no_amendment_index() -> Any:
    from lawvm.norway.index import build_no_amendment_index
    from lawvm.norway.sources import resolve_no_source_path

    return build_no_amendment_index(resolve_no_source_path(_repo_data("norway.farchive")))


def _no_listed_acts(base: str, as_of: str) -> tuple[str, ...]:
    # Act ids start with their date, so the as_of bound is a string compare.
    return tuple(
        act for act in _no_header_index().get(base, ()) if act.removeprefix("no/lovtid/")[:10] <= as_of
    )


def _no_population(target: str) -> tuple[str, ...]:
    base, as_of = _no_window(target)
    return tuple(unit_id(base, act) for act in _no_listed_acts(base, as_of))


def _no_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # One counter per amending document, across all its bases.
    for key in ("op_id", "group_id", "sequence"):
        wire.pop(key, None)
    return wire


def _no_dump(target: str) -> TargetDump:
    from lawvm.norway.replay import replay_no_to_pit
    from lawvm.norway.sources import resolve_no_source_path

    base, as_of = _no_window(target)
    result = replay_no_to_pit(
        base,
        as_of,
        data_dir=resolve_no_source_path(_repo_data("norway.farchive")),
        index=_no_amendment_index(),
    )
    if result.error:
        raise RuntimeError(f"NO replay of {target} failed: {result.error}")
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    applied = result.apply_filter_result
    for op in (applied.accepted_items if applied else ()):
        ops_by_act[op.source.statute_id if op.source else UNATTRIBUTED_ACT].append(_no_op_wire(op))
    for item in (applied.rejected_items if applied else ()):
        op = item.item
        act = op.source.statute_id if op.source else UNATTRIBUTED_ACT
        ops_by_act[act].append(_no_op_wire(op))
        residuals_by_act[act].append(
            {
                "sink": "apply_rejected",
                "reason_code": item.reason_code,
                "reason": item.reason,
                "blocking": item.blocking,
                "op": _no_op_wire(op),
            }
        )
    for adj in result.adjudications:
        # A multi-target document's parser findings arrive on every base it names.
        detail_base = adj.detail.get("base_id") if adj.detail else None
        if detail_base not in (None, "", base):
            continue
        residuals_by_act[adj.source_statute or UNATTRIBUTED_ACT].append(
            {"sink": "adjudication", **to_wire(adj)}
        )
    return build_target_dump(base, _no_listed_acts(base, as_of), ops_by_act, residuals_by_act)


# --- Sweden: target = one amending act; unit = (its base act, the act). There is
# no amendment register in the archive, so the base comes from the act's own
# compiled metadata and the population is the act itself.


def _se_dump(target: str) -> TargetDump:
    from lawvm.sweden.fetch import (
        load_se_official_act_from_archive,
        open_se_archive,
        se_amending_act_base_sfs_id,
    )
    from lawvm.sweden.grafter import SeCapabilityGap, compile_se_official_act_compilation

    archive = open_se_archive(_repo_data("sweden.farchive"), readonly=True)
    try:
        base = se_amending_act_base_sfs_id(archive, target)
        act = load_se_official_act_from_archive(archive, target)
    finally:
        archive.close()
    ops: list[Any] = []
    residuals: list[Any] = []
    observations: list[Any] = []
    if act is None:
        # Missing data is not an account: the unit stays unaccounted.
        observations.append({"sink": "source", "rule_id": "op_diff_se_official_act_absent"})
    else:
        adjudications: list[Any] = []
        try:
            compilation = compile_se_official_act_compilation(
                act, source_id=target, adjudications_out=adjudications
            )
        except SeCapabilityGap as gap:
            residuals.append({"sink": "capability_gap", "gap_code": gap.gap_code})
        else:
            ops = [to_wire(op) for op in compilation.operations]
        residuals.extend({"sink": "adjudication", **to_wire(a)} for a in adjudications)
    return build_target_dump(
        base, (target,), {target: ops}, {target: residuals}, {target: observations}
    )


def _se_population(target: str) -> tuple[str, ...]:
    from lawvm.sweden.fetch import open_se_archive, se_amending_act_base_sfs_id

    archive = open_se_archive(_repo_data("sweden.farchive"), readonly=True)
    try:
        return (unit_id(se_amending_act_base_sfs_id(archive, target), target),)
    finally:
        archive.close()


# --- European Union: unit = (base act, amending act); population = the frozen
# Cellar ``amends`` closure of the base. Lowering through the production
# ``EUReplayPipeline._compile_formex`` (whose diagnostic blocking flags decide
# account versus observation), then legal ordering; the apply fold is not run.


def _eu_amends_edges(target: str) -> tuple[Any, ...]:
    from lawvm.tools.eu_anchor_manifest import REAL_ANCHOR_EU_AMENDMENT_CLOSURE

    if target not in REAL_ANCHOR_EU_AMENDMENT_CLOSURE:
        raise ValueError(f"EU target {target!r} has no frozen amendment closure")
    return tuple(e for e in REAL_ANCHOR_EU_AMENDMENT_CLOSURE[target] if e.relation_kind == "amends")


def _eu_population(target: str) -> tuple[str, ...]:
    return tuple(unit_id(target, e.celex) for e in _eu_amends_edges(target))


def _eu_op_wire(op: Any) -> Any:
    wire = to_wire(op)
    # ``<celex>-<seq>.<k>`` ids and ``seq*1000+k`` sequences are positional.
    wire.pop("op_id", None)
    wire.pop("sequence", None)
    return wire


def _eu_dump(target: str) -> TargetDump:
    from lawvm.eu.eu_ordering import order_eu_ops
    from lawvm.eu.pipeline import EUReplayPipeline
    from lawvm.tools.eu_anchor_manifest import _default_db

    edges = _eu_amends_edges(target)
    ops_by_act: dict[str, list[Any]] = defaultdict(list)
    residuals_by_act: dict[str, list[Any]] = defaultdict(list)
    observations_by_act: dict[str, list[Any]] = defaultdict(list)
    lowered: list[Any] = []
    with tempfile.TemporaryDirectory(prefix="op_diff_eu_") as cache_dir:
        pipeline = EUReplayPipeline(cache_dir=Path(cache_dir), source_archive=_default_db())
        with contextlib.closing(pipeline):
            for edge in edges:
                source = pipeline._read_archive_source(edge.celex, "fmx4", role="amendment", report_missing=False)
                if source is None:
                    xhtml = pipeline._read_archive_source(edge.celex, "xhtml", role="amendment", report_missing=False)
                    if xhtml is None:
                        observations_by_act[edge.celex].append(
                            {"sink": "source", "rule_id": "op_diff_eu_amender_not_stored"}
                        )
                    else:
                        pipeline._record_xhtml_extraction_residual(edge.celex, xhtml.data, source=xhtml.selection)
                    continue
                lowered.extend(pipeline._compile_formex(source.data, edge.celex, target).ops)
        for diagnostic in pipeline.diagnostics:
            sink_rows = residuals_by_act if diagnostic.blocking else observations_by_act
            sink_rows[diagnostic.celex].append({"sink": "lowering", **to_wire(diagnostic)})
    ordered = order_eu_ops(lowered)
    for op in ordered.ops:
        ops_by_act[op.source.statute_id if op.source else UNATTRIBUTED_ACT].append(_eu_op_wire(op))
    for item in ordered.dispositions.rejected_items:
        op = item.item
        act = op.source.statute_id if op.source else UNATTRIBUTED_ACT
        ops_by_act[act].append(_eu_op_wire(op))
        residuals_by_act[act].append(
            {"sink": "ordering_rejected", "reason_code": item.reason_code, "op": _eu_op_wire(op)}
        )
    return build_target_dump(
        target, (e.celex for e in edges), ops_by_act, residuals_by_act, observations_by_act
    )

ADAPTERS: dict[str, FrontendAdapter] = {
    "fi": FrontendAdapter(population=_fi_population, dump=_fi_dump),
    "uk": FrontendAdapter(population=_uk_population, dump=_uk_dump),
    "nz": FrontendAdapter(population=_nz_population, dump=_nz_dump),
    "ee": FrontendAdapter(population=_ee_population, dump=_ee_dump),
    "no": FrontendAdapter(population=_no_population, dump=_no_dump),
    "se": FrontendAdapter(population=_se_population, dump=_se_dump),
    "eu": FrontendAdapter(population=_eu_population, dump=_eu_dump),
}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cmd_dump(args: argparse.Namespace) -> int:
    adapter = ADAPTERS[args.frontend]
    targets = read_lines(Path(args.targets))
    write_dump(Path(args.out), args.frontend, (adapter.dump(t) for t in targets))
    return 0


def _cmd_population(args: argparse.Namespace) -> int:
    adapter = ADAPTERS[args.frontend]
    lines = [u for target in read_lines(Path(args.targets)) for u in adapter.population(target)]
    Path(args.out).write_text("".join(f"{ln}\n" for ln in lines), encoding="utf-8")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    base_header, base = read_dump(Path(args.base))
    head_header, head = read_dump(Path(args.head))
    if base_header["frontend"] != head_header["frontend"]:
        raise SystemExit(
            f"dumps are for different frontends: {base_header['frontend']} vs "
            f"{head_header['frontend']}"
        )
    result = diff_dumps(read_lines(Path(args.population)), base, head)
    report = {
        "frontend": base_header["frontend"],
        "base": {k: base_header[k] for k in ("source_root", "commit")},
        "head": {k: head_header[k] for k in ("source_root", "commit")},
        **result.to_json(),
    }
    text = json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    print(
        "population:",
        " ".join(f"{b}={n}" for b, n in result.counts().items()),
        "| outside population:",
        " ".join(f"{b}={n}" for b, n in result.outside_counts().items()),
        file=sys.stderr,
    )
    return 0 if result.complete else 1


def add_subcommands(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="op_diff_command", required=True)
    dump_p = sub.add_parser("dump", help="dump per-unit ops and residuals for targets")
    dump_p.add_argument("--frontend", choices=sorted(ADAPTERS), required=True)
    dump_p.add_argument("--targets", required=True, help="file with one target per line")
    dump_p.add_argument("--out", required=True)
    pop_p = sub.add_parser(
        "population", help="write the parser-independent unit population for targets"
    )
    pop_p.add_argument("--frontend", choices=sorted(ADAPTERS), required=True)
    pop_p.add_argument("--targets", required=True)
    pop_p.add_argument("--out", required=True)
    diff_p = sub.add_parser("diff", help="bucket two dumps over a population")
    diff_p.add_argument("--population", required=True)
    diff_p.add_argument("--out", default=None)
    diff_p.add_argument("base")
    diff_p.add_argument("head")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="op-diff", description=__doc__.split("\n\n")[0] if __doc__ else None
    )
    add_subcommands(parser)
    return parser


def run(args: argparse.Namespace) -> int:
    if args.op_diff_command == "dump":
        return _cmd_dump(args)
    if args.op_diff_command == "population":
        return _cmd_population(args)
    return _cmd_diff(args)


def main(argv: list[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
