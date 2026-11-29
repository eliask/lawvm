"""CTSF residual-set-diff GATE — pure core checker .

Jurisdiction-specific corpus scoring, anchor manifests, and the PRIMARY CLI live in
``lawvm.tools.ctsf_gate_corpus`` (re-exported via ``lawvm.tools.ctsf_gate``).

This module owns the deterministic diff engine: synthetic corpus, typed-residual
set projection, baseline JSON loading, and :func:`residual_set_diff_gate`.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal, NamedTuple, Optional

_LOG = logging.getLogger(__name__)

from lawvm.core.agreement_residual import AgreementResidual
from lawvm.core.ctsf_residual_report import (
    RESIDUAL_VERDICT_FAMILIES,
    CTSFResidualReport,
    residual_set_report,
)
from lawvm.core.ctsf_state_index import StateIndex
from lawvm.core.frozen_values import FrozenDict
from lawvm.contracts import WireValue
from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode

# The gate baseline artifact (committed, frozen). The current typed-residual set of
# ``frozen_gate_corpus`` is snapshotted here; the gate diffs against it.
GATE_BASELINE_PATH = Path("tests/data/ctsf_gate_residual_baseline.json")

CTSF_BASELINE_JSON_SHAPE_RULE_ID = "ctsf.baseline_json.shape"

GATE_VERSION = "v0"

# The gate is now PRIMARY / load-bearing : a NEW billable residual vs the
# frozen baseline flips the exit code red. (Was "parallel/report" in Phase 3.)
GATE_MODE = "PRIMARY"

# The legacy scalar bench-regression guard (``lawvm.tools.bench_regression_guard``) is
# an operator-run comparison over saved bench runs — NOT an automatic ci.sh stage. As
# of the flip it is demoted to telemetry: still computable/reportable, no longer the
# correctness authority (the CTSF residual verdict is).
#
# GATE-RETIREMENT ASSESSMENT : the scalar guard has NO
# automatic GATE role to retire. It is invoked only by the operator-facing
# ``lawvm bench-regression-guard`` CLI subcommand (its ``main`` does
# ``raise SystemExit(run_guard(...))`` — an exit code returned to a human operator) and
# by its own unit tests over synthetic ``tmp_path`` fixtures. It is not wired into
# ``scripts/ci.sh``, any Makefile/tox/pre-commit/CI-workflow, or any test that fails red
# on committed real bench data. So there is no fail-red CI stage to remove: CTSF (now
# PRIMARY, covering FI/EE/UK real anchor corpora) already IS the sole automatic
# correctness authority.
#
# The operator tool is KEPT (not retired) because it is still load-bearing as a
# performance/telemetry diagnostic that CTSF does NOT subsume: CTSF is a correctness
# residual-SET diff with no timing/memory lane, whereas the guard offers
# ``--max-duration-regressions`` (wall-clock), ``--max-rss-regressions`` (process
# high-water RSS), and ``--max-phase-regressions``/``--phase`` (per-phase timing)
# comparisons over two arbitrary saved runs across FI/EE/UK. It is also a documented CLI
# contract (``JURISDICTION_CLI_TOOLING_CONTRACT.md``, ``UK_REPLAY_LIVING_SPEC.md``).
# Retirement is therefore not a matter of removing dead gating — there is none — and
# deleting the tool would drop live diagnostic capability with no replacement.
SCALAR_GATE_STATUS = "telemetry_no_gate_to_retire_tool_kept_as_diagnostic"

# The two billable-to-replay families whose APPEARANCE (a new one vs baseline) is a
# hard FAIL. Everything else is typed, evidence-backed, and non-billable to replay —
# a move in those is a WARN (telemetry), never a red gate.
FAIL_FAMILIES: tuple[str, ...] = ("replay_bug", "unknown")

GateVerdict = Literal["PASS", "WARN", "FAIL"]

def audit_agreement_residual_family_typing(
    residuals: Iterable[AgreementResidual],
    *,
    billable_rule_ids: frozenset[str],
) -> tuple[AgreementResidual, ...]:
    """Secondary fail-closed audit: surface residuals whose family MIS-TYPES a bug.

    A residual whose ``rule_id`` is a canonical genuine replay-defect (see
    :func:`canonical_billable_replay_defect_rule_ids`) MUST carry a FAIL family
    (``replay_bug`` / ``unknown``). Any such residual carrying a NON-failing family
    is a mis-typing — a real defect laundered into a benign family that the primary
    verdict-diff gate cannot see — and is returned so the gate surfaces it rather
    than passing green. Independent of the classifier's ``family`` verdict by
    construction (it keys off the raw diagnostic ``rule_id``).
    """
    ids = billable_rule_ids
    return tuple(
        residual
        for residual in residuals
        if residual.rule_id in ids and residual.family not in FAIL_FAMILIES
    )
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GateAnchor:
    """One frozen (replay, oracle) anchor pair the gate scores.

    ``replay`` / ``oracle`` are the two logical-IR renderings to compare;
    ``replay_index`` / ``oracle_index`` are the per-side STATE_INDEX coordinates
    (omitted ⇒ commensurable, straight to CTSF content comparison — the fail-open
    default). Built one-sided, frozen, deterministic.
    """

    sid: str
    replay: SemanticStructureNode
    oracle: SemanticStructureNode
    replay_index: Optional[StateIndex] = None
    oracle_index: Optional[StateIndex] = None

    def report(self) -> CTSFResidualReport:
        return residual_set_report(
            self.replay,
            self.oracle,
            sid=self.sid,
            replay_index=self.replay_index,
            oracle_index=self.oracle_index,
        )
def _wording(text: str) -> tuple[SemanticStructureFacet, ...]:
    return (SemanticStructureFacet(kind="wording", text=text),)
def _sec(label: str, *, text: str = "") -> SemanticStructureNode:
    return SemanticStructureNode(
        kind="section", label=label, facets=_wording(text) if text else ()
    )
def frozen_gate_corpus() -> tuple[GateAnchor, ...]:
    """The frozen, deterministic corpus of anchor pairs the gate scores.

    Explicit in-code so the gate has NO hidden input: each anchor is a fixed
    (replay, oracle) pair chosen to exercise every verdict lane the gate reasons
    over — a clean CTSF-equal pass, a state-index short-circuit (typed, non-billable),
    an editorial-elision agreement (dot-leaders / label-redundant ordinal), a
    capability-gap (CNF_UNSUPPORTED) row. The baseline snapshots THIS corpus's
    typed-residual set; the gate re-scores it and diffs.

    Deliberately NO ``unknown``/``replay_bug`` row in the baseline corpus: the
    frozen baseline is the "clean" residual set, so the gate's FAIL lane is proven
    by INJECTING a synthetic new billable residual in the tests, not baked into the
    baseline.
    """
    anchors: list[GateAnchor] = [
        # 1. CTSF-equal after editorial normalization (dot-leaders elided) — no
        #    residual at all; the clean-pass lane.
        GateAnchor(
            sid="ctsf_gate/dot_leaders",
            replay=_sec("5", text="maksu 20"),
            oracle=_sec("5", text="maksu.......... 20"),
        ),
        # 2. Label-redundant leading ordinal — CTSF-equal through the shared
        #    wording normalization (semantic.diff strips a leading "N." equal to
        #    the unit label); still no residual (agreement).
        GateAnchor(
            sid="ctsf_gate/momentti_ordinal",
            replay=SemanticStructureNode(
                kind="subsection", label="2", facets=_wording("momentin teksti")
            ),
            oracle=SemanticStructureNode(
                kind="subsection", label="2", facets=_wording("2. momentin teksti")
            ),
        ),
        # 3. State-index incommensurable (oracle embedded a future-effective
        #    version) — short-circuits to a typed ``state_index`` residual BEFORE
        #    content comparison; the content divergence is NOT billed. Non-billable.
        GateAnchor(
            sid="ctsf_gate/state_index_future_effective",
            replay=_sec("5", text="maksu 20"),
            oracle=_sec("5", text="maksu 30"),
            replay_index=StateIndex(as_of="2020-01-01"),
            oracle_index=StateIndex(as_of="2020-06-01", effective_date="2021-06-01"),
        ),
        # 4. Capability gap — the oracle carries a logical table CTSF v0 cannot
        #    address; a typed ``cnf_unsupported`` residual (a standing gap, not a
        #    content diff). Non-billable.
        GateAnchor(
            sid="ctsf_gate/cnf_table",
            replay=_sec("9", text="t"),
            oracle=_cnf_table_oracle(),
        ),
    ]
    return tuple(anchors)
def _cnf_table_oracle() -> SemanticStructureNode:
    from lawvm.core.table_model import TableBody

    return SemanticStructureNode(
        kind="section",
        label="9",
        facets=(
            SemanticStructureFacet(
                kind="wording",
                text="t",
                tables=(TableBody(table_id="t1", caption="", columns=(), rows=()),),
            ),
        ),
    )
def _load_baseline_residuals(
    path: Path,
    *,
    baseline_name: str,
) -> dict[str, dict[str, int]]:
    """Load one frozen baseline without coercing or dropping its residual set."""

    try:
        decoded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{baseline_name} baseline contains invalid JSON at {path}; "
            f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
        ) from exc
    if not isinstance(decoded, Mapping):
        raise TypeError(
            f"{baseline_name} baseline root must be a JSON object; "
            f"got {type(decoded).__name__}; "
            f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
        )
    if "residuals" not in decoded:
        raise ValueError(
            f"{baseline_name} baseline is missing required field 'residuals'; "
            f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
        )
    residuals = decoded["residuals"]
    if not isinstance(residuals, Mapping):
        raise TypeError(
            f"{baseline_name} baseline field 'residuals' must be a JSON object; "
            f"got {type(residuals).__name__}; "
            f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
        )
    normalized: dict[str, dict[str, int]] = {}
    for statute_id, families in residuals.items():
        if type(statute_id) is not str or not statute_id:
            raise TypeError(
                f"{baseline_name} residual subject ids must be non-empty strings; "
                f"got {type(statute_id).__name__}; "
                f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
            )
        if not isinstance(families, Mapping):
            raise TypeError(
                f"{baseline_name} residual families for {statute_id!r} "
                f"must be a JSON object; got {type(families).__name__}; "
                f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
            )
        normalized_families: dict[str, int] = {}
        for family, count in families.items():
            if type(family) is not str or not family:
                raise TypeError(
                    f"{baseline_name} residual family names must be non-empty strings; "
                    f"got {type(family).__name__}; "
                    f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
                )
            if type(count) is not int or count < 0:
                raise TypeError(
                    f"{baseline_name} residual count for {statute_id!r}/{family!r} "
                    f"must be a non-negative integer; got {type(count).__name__}; "
                    f"rule_id={CTSF_BASELINE_JSON_SHAPE_RULE_ID}"
                )
            normalized_families[family] = count
        normalized[statute_id] = dict(sorted(normalized_families.items()))
    return dict(sorted(normalized.items()))
def residual_set(reports: Iterable[CTSFResidualReport]) -> dict[str, dict[str, int]]:
    """Project a corpus's reports into the diffable typed-residual set.

    ``{sid: {family: count}}`` — only NON-ZERO family counts are retained (a sid
    with a fully-clean verdict is present with an empty family map, so the diff
    still sees the sid, but noise is not carried). Deterministic in sid order.
    """
    out: dict[str, dict[str, int]] = {}
    for rep in reports:
        families = {}
        for family in RESIDUAL_VERDICT_FAMILIES:
            count = rep.verdict.get(family)
            if count:
                families[family] = count
        out[rep.sid] = families
    return dict(sorted(out.items()))
def score_corpus(
    corpus: Iterable[GateAnchor] | None = None,
) -> dict[str, dict[str, int]]:
    """Score the (frozen) corpus into its typed-residual set. Pure + deterministic."""
    anchors = tuple(corpus) if corpus is not None else frozen_gate_corpus()
    return residual_set(a.report() for a in anchors)

def _admit_residual_family_count[T](count: T) -> int:
    """Admit an exact residual-family count (``bool`` rejected)."""
    if type(count) is int:
        return count
    raise TypeError(
        "residual family count requires type(x) is int "
        f"(bool rejected); got {type(count).__name__}"
    )


def _freeze_residual_set(
    residual_set_map: Mapping[str, Mapping[str, int]],
) -> Mapping[str, Mapping[str, int]]:
    """Copy + freeze a ``{sid: {family: count}}`` report snapshot."""
    frozen_rows: dict[str, Mapping[str, int]] = {}
    for sid, families in residual_set_map.items():
        frozen_rows[sid] = FrozenDict(
            {
                family: _admit_residual_family_count(count)
                for family, count in families.items()
            }
        )
    return FrozenDict(frozen_rows)


def _residual_set_as_wire(
    residual_set_map: Mapping[str, Mapping[str, int]],
) -> dict[str, WireValue]:
    """Project a frozen residual-set snapshot to plain wire dicts."""
    out: dict[str, WireValue] = {}
    for sid, families in residual_set_map.items():
        family_wire: dict[str, WireValue] = {
            family: count for family, count in families.items()
        }
        out[sid] = family_wire
    return out


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GateResult:
    """The residual-set-diff gate verdict for a corpus vs the frozen baseline.

    ``verdict`` is FAIL iff ``new_billable`` is non-empty (a new ``replay_bug`` or
    ``unknown`` residual appeared — the ``has_replay_bug_or_unknown`` predicate over
    the diff); WARN iff the set MOVED but only in typed non-billable families; PASS
    iff the set equals the baseline exactly. In the PRIMARY gate a FAIL flips the exit
    code red (:func:`run_gate` / :func:`main`); WARN/PASS exit 0.
    """

    verdict: GateVerdict
    new_billable: tuple[str, ...]
    typed_moves: tuple[str, ...]
    resolved: tuple[str, ...]
    current: Mapping[str, Mapping[str, int]]
    baseline: Mapping[str, Mapping[str, int]]

    def __post_init__(self) -> None:
        # Report envelope: freeze the residual-set snapshots so callers cannot
        # mutate the gate verdict's evidence after construction.
        object.__setattr__(self, "current", _freeze_residual_set(self.current))
        object.__setattr__(self, "baseline", _freeze_residual_set(self.baseline))

    def failed(self) -> bool:
        return self.verdict == "FAIL"

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "gate_version": GATE_VERSION,
            "verdict": self.verdict,
            "new_billable": list(self.new_billable),
            "typed_moves": list(self.typed_moves),
            "resolved": list(self.resolved),
            "current": _residual_set_as_wire(self.current),
            "baseline": _residual_set_as_wire(self.baseline),
        }
class _DiffLinesResult(NamedTuple):
    new_billable: list[str]
    typed_moves: list[str]
    resolved: list[str]


def _diff_lines(
    current: dict[str, dict[str, int]],
    baseline: dict[str, dict[str, int]],
) -> _DiffLinesResult:
    """Return (new_billable, typed_moves, resolved) diff lines.

    * ``new_billable``: a ``(sid, family)`` whose current count EXCEEDS the baseline
      count AND ``family`` is a FAIL family — a new billable residual appeared.
    * ``typed_moves``: any other ``(sid, family)`` whose count rose vs baseline (a
      typed non-billable move — WARN telemetry).
    * ``resolved``: a ``(sid, family)`` whose count FELL vs baseline (a residual
      cleared — reported so an unexpected drop is visible, never silently eaten).
    """
    new_billable: list[str] = []
    typed_moves: list[str] = []
    resolved: list[str] = []

    all_sids = sorted(set(current) | set(baseline))
    for sid in all_sids:
        cur_fam = current[sid] if sid in current else {}
        base_fam = baseline[sid] if sid in baseline else {}
        families = sorted(set(cur_fam) | set(base_fam))
        for family in families:
            cur_raw = cur_fam.get(family)
            base_raw = base_fam.get(family)
            cur = 0 if cur_raw is None else cur_raw
            base = 0 if base_raw is None else base_raw
            if cur > base:
                line = f"{sid}:{family} {base}->{cur}"
                if family in FAIL_FAMILIES:
                    new_billable.append(line)
                else:
                    typed_moves.append(line)
            elif cur < base:
                resolved.append(f"{sid}:{family} {base}->{cur}")
    return _DiffLinesResult(new_billable, typed_moves, resolved)


def residual_set_diff_gate(
    current: dict[str, dict[str, int]],
    baseline: dict[str, dict[str, int]],
) -> GateResult:
    """Diff the current typed-residual set against the frozen baseline → verdict.

    Pure function. FAIL iff a NEW ``replay_bug``/``unknown`` residual appeared
    (``has_replay_bug_or_unknown`` over the diff); WARN iff the set moved only in
    typed non-billable families (incl. a resolved residual); PASS iff unchanged.
    """
    new_billable, typed_moves, resolved = _diff_lines(current, baseline)
    if new_billable:
        verdict: GateVerdict = "FAIL"
    elif typed_moves or resolved:
        verdict = "WARN"
    else:
        verdict = "PASS"
    return GateResult(
        verdict=verdict,
        new_billable=tuple(new_billable),
        typed_moves=tuple(typed_moves),
        resolved=tuple(resolved),
        current=current,
        baseline=baseline,
    )
def load_baseline(path: Path | None = None) -> dict[str, dict[str, int]]:
    """Load the frozen typed-residual baseline ({sid: {family: count}})."""
    p = path if path is not None else _repo_root() / GATE_BASELINE_PATH
    return _load_baseline_residuals(p, baseline_name="FI")
def _repo_root() -> Path:
    # src/lawvm/core/ctsf_gate.py → parents[3] == repo root.
    return Path(__file__).resolve().parents[3]
def emit_verdict_signals(result: GateResult) -> None:
    """Make the verdict OBSERVABLE (never silent): log FAIL at ERROR, WARN at WARNING.

    A WARN — a move only in typed non-billable families (or a resolved residual) — is
    surfaced as telemetry rather than swallowed; a FAIL (a new billable residual) is
    logged at ERROR alongside flipping the exit code red.
    """
    if result.verdict == "FAIL":
        _LOG.error(
            "CTSF gate FAIL: new billable (replay_bug/unknown) residual(s) vs "
            "baseline: %s",
            ", ".join(result.new_billable),
        )
    elif result.verdict == "WARN":
        _LOG.warning(
            "CTSF gate WARN: typed non-billable residual move(s) (telemetry, not a "
            "regression): moves=%s resolved=%s",
            ", ".join(result.typed_moves) or "-",
            ", ".join(result.resolved) or "-",
        )
def format_report(
    result: GateResult,
    corpus_label: str = "the REAL #183 FI touch-relation anchor corpus",
) -> str:
    """Human-readable rendering of the PRIMARY gate verdict.

    Labels the mode as PRIMARY so no reader mistakes it for telemetry: a FAIL flips
    the exit code red. The legacy scalar bench-regression guard is demoted to
    telemetry (an operator diagnostic, no longer the correctness authority).
    ``corpus_label`` names which jurisdiction's corpus this verdict is over (defaults
    to FI for back-compat; the EE fold passes its own label).
    """
    cur_total = sum(sum(f.values()) for f in result.current.values())
    base_total = sum(sum(f.values()) for f in result.baseline.values())
    lines = [
        "CTSF residual-set-diff gate (Phase 3) — PRIMARY GATE (load-bearing)",
        f"  over {corpus_label}",
        "  (legacy scalar bench gate DEMOTED to telemetry; this verdict is the "
        "correctness authority — a new billable FAILs red)",
        f"  verdict: {result.verdict}",
        f"  corpus residuals: {cur_total}   baseline residuals: {base_total}",
    ]
    if result.new_billable:
        lines.append("  NEW billable (replay_bug/unknown) residuals:")
        lines += [f"    {line}" for line in result.new_billable]
    if result.typed_moves:
        lines.append("  typed non-billable moves (WARN telemetry):")
        lines += [f"    {line}" for line in result.typed_moves]
    if result.resolved:
        lines.append("  resolved residuals (fell vs baseline):")
        lines += [f"    {line}" for line in result.resolved]
    return "\n".join(lines)
