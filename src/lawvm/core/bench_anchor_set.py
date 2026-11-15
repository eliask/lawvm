"""BenchAnchorSet + residual-set diff (Fable correctness-metric slice).

.. warning::

    **EXPERIMENTAL — REPORT-ONLY. NOT A CORRECTNESS/MERGE GATE.**

    This module is quarantined as experimental *reporting* only (adversarial measurement review
    2026-07-16 §T7). It can produce **false benign passes**, and its "benign" /
    state-loss exceptions are **not proof-carrying** (see ``REPAIRS_NEEDED``
    below). Every scalar it emits is **telemetry-only**. A green /
    ``ResidualSetDiff.passed`` / ``RESULT: PASS`` result from
    ``diff_residual_sets`` is:

    * **NOT** a certification that a change is benign;
    * **NOT** a saved-run proof (a scalar-only regression can pass silently when
      the residual producer emits nothing — ``REPAIRS_NEEDED`` (c));
    * **NOT** authority to merge, and **NOT** authority to declare an FI-apply,
      replay, or other semantic change benign;
    * **NOT** replay authority of any kind (authority is minted only at an
      explicit promotion boundary, never here).

    Use it to *look at* residual movement while iterating. Do not consume its
    verdict as a gate, and do not cite a pass as evidence a change is safe until
    the ``REPAIRS_NEEDED`` bindings below are repaired. The words "FAILURE" /
    "regression" / "convict" throughout this module name experimental *report
    signals*, never certified verdicts.

This is the first executable slice of the correctness-metric contract §3
(drift-invariant anchors) and §5 (unified residual verdict). It renders the
metric as an experimental report over typed residuals:

    An experimental "regression" signal is a NEW ``replay_bug`` or ``unknown``
    residual, or a disappearance of legal state (over-repeal) — NOT scalar
    movement against a drifting oracle. This is a report, not a gate verdict.

Two objects live here.

``BenchAnchorSet``
    The *frozen measurement set* an experimental comparison reports against. A
    BASE-vs-HEAD comparison is only meaningful when BOTH sides are scored against
    the identical anchor set — otherwise the "score" is a function of two moving
    inputs (code AND oracle), the exact confusion FABLE §0/§3.2 names. The
    anchor set therefore content-addresses everything that could move the
    measurement out from under the code: source bundle, oracle manifestation,
    the statute + PIT query populations, the scorer profile, and (adversarial merge contract
    rescope) the code revision, source snapshot, selection horizon, authority
    regime, policy/profile fingerprints, denominators, exclusions, and the
    diagnostic-registry root. ``anchor_set_id()`` is the sha256 over all of it;
    the comparison refuses to compare two residual sets whose anchor ids differ.
    KNOWN DEFECT (``REPAIRS_NEEDED`` (a)): ``code_revision`` is part of this
    frozen identity, so an honest BASE-vs-HEAD *code* comparison is impossible —
    a headline reason this module is report-only.

``diff_residual_sets``
    The residual-set diff (experimental report, NOT a gate). Given a BASE and a
    HEAD ``ResidualSet`` (each a per-unit typed residual verdict anchored to the
    SAME ``BenchAnchorSet``), it partitions every movement into:

    * ``replay_bug`` / ``unknown`` increase  -> reported FAILURE signal;
    * over-repeal (legal state disappeared with no witnessed authorizing
      repeal) -> reported FAILURE signal, *even when no new replay_bug and even
      when the scalar did not move* (AGENTS §0: over-repeal is the forbidden
      failure, over-retention the safe wrong);
    * a benign-family increase (``oracle_editorial_pathology`` /
      ``temporal_mismatch`` / ``state_index`` / ``cnf_unsupported``) that carries
      a source-witnessed ``MovementAdjudication`` -> typed MOVEMENT, non-billable
      to replay;
    * a benign-family increase WITHOUT a source witness -> reclassified to
      ``unknown`` -> reported FAILURE signal. (adversarial merge contract: a movement label inferred
      from scalar movement ALONE is still ``unknown`` — the label is earned by a
      source witness, never by the number moving.)

    Legacy structural / Levenshtein scalar scores are carried as
    ``ScalarTelemetry`` and NEVER gate. A HEAD whose scalar *worsens* while only
    witnessed oracle/editorial residuals move (and no state disappears) is
    reported PASS — but see ``REPAIRS_NEEDED`` (c): this is only honest if the
    upstream residual producer is total, which this module does not verify.

The module is jurisdiction-agnostic and reuses the residual-verdict family
vocabulary from ``ctsf_residual_report`` (single unified taxonomy, FABLE §5.2).

REPAIRS_NEEDED (adversarial measurement review 2026-07-16 §T7) — the typed residual defects that
keep this module report-only. See the ``REPAIRS_NEEDED`` module constant below
for the machine-readable list.
"""

import hashlib
import json
from dataclasses import dataclass
from collections.abc import Mapping, Sequence

from lawvm.contracts import WireValue
from lawvm.core.ctsf_residual_report import RESIDUAL_VERDICT_FAMILIES

# The residual-verdict families that raise a reported FAILURE signal when they
# GROW (experimental report-only — never a gate; see the module warning).
FAILURE_FAMILIES: frozenset[str] = frozenset({"replay_bug", "unknown"})

# Everything else is a benign, non-billable-to-replay movement family — but an
# INCREASE in one still needs a source witness to pass (adversarial merge contract), else it is
# reclassified to ``unknown``.
MOVEMENT_FAMILIES: frozenset[str] = frozenset(RESIDUAL_VERDICT_FAMILIES) - FAILURE_FAMILIES

# The finer labels a source-witnessed adjudication may assign to a benign
# movement (task §7 / adversarial merge contract). These are DESCRIPTIVE of the witnessed cause;
# they never gate on their own.
MOVEMENT_LABELS: tuple[str, ...] = (
    "oracle_newer",
    "editorial",
    "source_pathology",
    "state_index",
)
_MOVEMENT_LABELS: frozenset[str] = frozenset(MOVEMENT_LABELS)

# The reason codes the experimental report can emit for a FAILURE signal.
FailureReason = str
FAILURE_REASONS: tuple[str, ...] = (
    "anchor_set_mismatch",
    "anchor_coverage_mismatch",
    "replay_bug",
    "over_repeal",
    "unwitnessed_movement",
)

# ---------------------------------------------------------------------------
# REPAIRS_NEEDED — the typed-residual defect ledger that keeps this module
# EXPERIMENTAL / report-only (adversarial measurement review 2026-07-16 §T7). Each entry is a
# concrete binding that must be repaired before a PASS from this module could be
# read as a benign-change certification or a merge/replay authority. Until then a
# green result is telemetry, not proof (see the module docstring warning).
# ---------------------------------------------------------------------------

REPAIRS_NEEDED: tuple[dict[str, str], ...] = (
    {
        "id": "a",
        "defect": "code_revision_in_anchor_identity",
        "detail": (
            "code_revision is part of the frozen BenchAnchorSet identity, so an "
            "honest BASE-vs-HEAD comparison is impossible: two code revisions "
            "either mismatch on anchor_set_id (anchor_set_mismatch) or must be "
            "falsely given the same revision. Code-under-test revision belongs on "
            "each result/run identity, NOT in the shared frozen measurement "
            "coordinates."
        ),
    },
    {
        "id": "b",
        "defect": "free_text_source_witness_is_sufficient",
        "detail": (
            "MovementAdjudication / StateLossAdjudication accept a non-empty "
            "free-text source_witness string as sufficient. There is no typed "
            "source identity/span/root, adjudication rule, policy binding, or "
            "binding to the delta/targets/count. Evidence TEXT can therefore "
            "suppress a reported failure — the witness is unverifiable prose."
        ),
    },
    {
        "id": "c",
        "defect": "scalar_only_worsening_passes_when_producer_silent",
        "detail": (
            "A worse scalar with no residual/live_state movement is reported "
            "PASS. This is only safe if upstream residual reconciliation is "
            "TOTAL. This module does not prove residual totality: it does not "
            "verify 'structural_err > 0 iff residual total > 0', nor bind "
            "denominators to the actual records. A producer that fails to emit a "
            "residual can turn a semantic regression into a scalar-only pass. The "
            "diff must CONSUME a proved reconciliation/coverage account, not "
            "assume one."
        ),
    },
    {
        "id": "d",
        "defect": "residual_decrease_passes_without_crosswalk_witness",
        "detail": (
            "The diff examines only POSITIVE deltas. A decrease in unknown / "
            "replay_bug / any family passes with no reclassification/crosswalk "
            "witness. That violates monotone evidence accounting if the decrease "
            "came from a classifier/diagnostic DISAPPEARING rather than a repaired "
            "state — evidence can vanish silently."
        ),
    },
    {
        "id": "e",
        "defect": "over_repeal_proxy_under_bound",
        "detail": (
            "live_state_count is a single scalar per statute, and ONE free-text "
            "StateLossAdjudication exempts any size/identity of live_state loss "
            "for that statute. The proxy does not prove WHICH nodes disappeared "
            "or that the witnessed repeal authorized exactly those paths."
        ),
    },
)


# ---------------------------------------------------------------------------
# The frozen measurement set.
# ---------------------------------------------------------------------------


def _admit_exact_count[T](value: T, name: str) -> int:
    """Admit a count/ordinal only when ``type(value) is int`` (bool rejected)."""
    if type(value) is not int:
        raise TypeError(
            f"{name} requires type(x) is int (bool rejected); got {type(value).__name__}"
        )
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BenchAnchorSet:
    """A frozen, content-addressed benchmark measurement set.

    Every field is part of the identity: two anchor sets are the *same* frozen
    measurement iff every field matches (``anchor_set_id()`` equality). The
    experimental BASE-vs-HEAD comparison refuses unless both carry the identical
    id, so a silently-refreshed oracle or a widened statute set can never
    masquerade as a code delta. (But see ``REPAIRS_NEEDED`` (a): ``code_revision``
    is currently in this identity, which is itself a defect that blocks honest
    code comparison — the module is report-only until it is repaired.)
    """

    # -- what was measured --
    source_bundle_hash: str
    oracle_manifestation_hash: str
    oracle_zip_id: str  # the oracle zip / dateConsolidated identity
    statute_ids: tuple[str, ...]  # the frozen statute population
    pit_queries: tuple[str, ...]  # the frozen point-in-time query set
    scorer_profile: str

    # -- adversarial merge contract rescope: everything else that can move the measurement --
    code_revision: str
    source_snapshot: str
    selection_horizon: str
    authority_regime: str
    policy_fingerprint: str
    profile_fingerprint: str
    denominators: Mapping[str, int]
    exclusions: tuple[str, ...]
    diagnostic_registry_root: str

    def __post_init__(self) -> None:
        required = {
            "source_bundle_hash": self.source_bundle_hash,
            "oracle_manifestation_hash": self.oracle_manifestation_hash,
            "oracle_zip_id": self.oracle_zip_id,
            "scorer_profile": self.scorer_profile,
            "code_revision": self.code_revision,
            "source_snapshot": self.source_snapshot,
            "selection_horizon": self.selection_horizon,
            "authority_regime": self.authority_regime,
            "policy_fingerprint": self.policy_fingerprint,
            "profile_fingerprint": self.profile_fingerprint,
            "diagnostic_registry_root": self.diagnostic_registry_root,
        }
        missing = sorted(name for name, value in required.items() if not str(value).strip())
        if missing:
            raise ValueError(
                f"BenchAnchorSet is missing required identity field(s): {', '.join(missing)}. "
                "A frozen anchor set must fully pin what was measured — an unnamed "
                "coordinate lets the oracle/source move out from under the code."
            )
        if not self.statute_ids:
            raise ValueError("BenchAnchorSet.statute_ids must be non-empty (the frozen population)")
        if len(set(self.statute_ids)) != len(self.statute_ids):
            raise ValueError("BenchAnchorSet.statute_ids must not contain duplicates")

    @property
    def statute_id_set(self) -> frozenset[str]:
        return frozenset(self.statute_ids)

    def canonical_payload(self) -> dict[str, WireValue]:
        """The deterministic, order-independent payload the id hashes over."""
        return {
            "source_bundle_hash": self.source_bundle_hash,
            "oracle_manifestation_hash": self.oracle_manifestation_hash,
            "oracle_zip_id": self.oracle_zip_id,
            "statute_ids": sorted(self.statute_ids),
            "pit_queries": sorted(self.pit_queries),
            "scorer_profile": self.scorer_profile,
            "code_revision": self.code_revision,
            "source_snapshot": self.source_snapshot,
            "selection_horizon": self.selection_horizon,
            "authority_regime": self.authority_regime,
            "policy_fingerprint": self.policy_fingerprint,
            "profile_fingerprint": self.profile_fingerprint,
            "denominators": {
                k: _admit_exact_count(v, f"denominators[{k!r}]")
                for k, v in sorted(self.denominators.items())
            },
            "exclusions": sorted(self.exclusions),
            "diagnostic_registry_root": self.diagnostic_registry_root,
        }

    def anchor_set_id(self) -> str:
        """sha256 over the canonical payload — the frozen-set identity."""
        blob = json.dumps(self.canonical_payload(), sort_keys=True, ensure_ascii=False)
        return "anchor:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, WireValue]:
        payload = self.canonical_payload()
        payload["anchor_set_id"] = self.anchor_set_id()
        return payload


# ---------------------------------------------------------------------------
# The per-unit residual record and the anchored residual set.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnitResidualRecord:
    """One unit's typed residual verdict within a residual set.

    ``verdict`` is a family -> count multiset (the ``CTSFResidualReport.verdict``
    shape). ``live_state_count`` is the number of live/addressable units the
    replay side rendered for this unit — the over-repeal detector compares it
    across BASE and HEAD. The scalar axes are legacy telemetry ONLY (never gate).
    """

    sid: str
    verdict: Mapping[str, int]
    live_state_count: int
    structural_err: float | None = None
    text_err: float | None = None

    def __post_init__(self) -> None:
        unknown_families = sorted(set(self.verdict) - set(RESIDUAL_VERDICT_FAMILIES))
        if unknown_families:
            raise ValueError(
                f"UnitResidualRecord {self.sid!r} has residual families outside the unified "
                f"taxonomy: {unknown_families}. Allowed: {sorted(RESIDUAL_VERDICT_FAMILIES)}"
            )
        for family, count in self.verdict.items():
            admitted = _admit_exact_count(count, f"verdict[{family!r}]")
            if admitted < 0:
                raise ValueError(
                    f"UnitResidualRecord {self.sid!r} has a negative residual count"
                )
        if self.live_state_count < 0:
            raise ValueError(f"UnitResidualRecord {self.sid!r} has negative live_state_count")

    def count(self, family: str) -> int:
        if family not in self.verdict:
            return 0
        value = self.verdict[family]
        return _admit_exact_count(value, f"verdict[{family!r}]")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualSet:
    """A residual verdict for every unit in a frozen ``BenchAnchorSet``."""

    anchor_set: BenchAnchorSet
    records: tuple[UnitResidualRecord, ...]

    def __post_init__(self) -> None:
        sids = [r.sid for r in self.records]
        if len(set(sids)) != len(sids):
            raise ValueError("ResidualSet has duplicate unit sids")

    def by_sid(self) -> dict[str, UnitResidualRecord]:
        return {r.sid: r for r in self.records}


# ---------------------------------------------------------------------------
# Source-witnessed adjudications (the ONLY thing that promotes a movement).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MovementAdjudication:
    """A source-witnessed ruling promoting a benign-family movement to a label.

    Without one of these, an increase in a benign family is still ``unknown``
    (adversarial merge contract). ``source_witness`` *should* be a real, auditable pointer (a source
    span, an amendment id, an oracle-erratum tag) — NOT a restatement of the
    scalar movement.

    KNOWN DEFECT (``REPAIRS_NEEDED`` (b)): the carrier only checks that
    ``source_witness`` is a non-empty STRING. There is no typed source
    identity/span/root, adjudication rule, policy, or binding to the
    delta/targets/count, so free-text evidence can suppress a reported failure.
    This is a headline reason the module is report-only.
    """

    sid: str
    family: str
    label: str
    source_witness: str

    def __post_init__(self) -> None:
        if self.family not in MOVEMENT_FAMILIES:
            raise ValueError(
                f"MovementAdjudication family must be a benign movement family "
                f"{sorted(MOVEMENT_FAMILIES)}, got {self.family!r} "
                "(replay_bug/unknown movements are never adjudicated benign)"
            )
        if self.label not in _MOVEMENT_LABELS:
            raise ValueError(
                f"MovementAdjudication label must be one of {MOVEMENT_LABELS}, got {self.label!r}"
            )
        if not self.source_witness.strip():
            raise ValueError(
                f"MovementAdjudication for {self.sid!r}/{self.family!r} has an empty "
                "source_witness — a label with no source witness is still `unknown`"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StateLossAdjudication:
    """A source-witnessed ruling that a drop in live state is an authorized repeal.

    Over-repeal is forbidden by default (AGENTS §0). A genuine repeal that
    removes live state is only benign with a witnessed authorizing instruction.

    KNOWN DEFECT (``REPAIRS_NEEDED`` (b), (e)): like ``MovementAdjudication`` the
    witness is only checked non-empty; and because ``live_state_count`` is a
    single scalar, ONE such ruling exempts any size/identity of loss for the
    statute without proving which nodes vanished or that the repeal authorized
    exactly those paths.
    """

    sid: str
    source_witness: str

    def __post_init__(self) -> None:
        if not self.source_witness.strip():
            raise ValueError(
                f"StateLossAdjudication for {self.sid!r} has an empty source_witness — "
                "a disappearance of legal state needs a witnessed authorizing repeal"
            )


# ---------------------------------------------------------------------------
# The diff gate.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualDiffFailure:
    """A reported FAILURE signal, typed by reason and pinned to a unit (or ``""``).

    REPORT-ONLY: this records an experimental report signal, not a gate verdict.
    """

    sid: str
    reason: FailureReason
    detail: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TypedMovement:
    """A benign, source-witnessed residual movement (does NOT gate)."""

    sid: str
    family: str
    label: str
    delta: int
    source_witness: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScalarTelemetry:
    """Legacy structural/Levenshtein movement — REPORT ONLY, never gates.

    ``delta_err`` positive == the scalar WORSENED. ``worsened_units`` is the list
    of units whose structural error rose. A gate PASS with a positive
    ``delta_err`` is exactly the drift-robustness property: the number moved,
    the typed residuals did not convict replay.
    """

    base_mean_err: float | None
    head_mean_err: float | None
    delta_err: float | None
    worsened_units: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualSetDiff:
    """The EXPERIMENTAL report of a residual-set diff over a frozen anchor set.

    REPORT-ONLY (adversarial measurement review §T7). ``passed`` is a telemetry signal, NOT a
    benign-change certification, saved-run proof, or merge/replay authority; it
    can be a false benign pass (see ``REPAIRS_NEEDED``).
    """

    anchor_set_id: str
    failures: tuple[ResidualDiffFailure, ...]
    movements: tuple[TypedMovement, ...]
    scalar_telemetry: ScalarTelemetry

    @property
    def passed(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "anchor_set_id": self.anchor_set_id,
            "passed": self.passed,
            "failures": [
                {"sid": f.sid, "reason": f.reason, "detail": f.detail} for f in self.failures
            ],
            "movements": [
                {
                    "sid": m.sid,
                    "family": m.family,
                    "label": m.label,
                    "delta": m.delta,
                    "source_witness": m.source_witness,
                }
                for m in self.movements
            ],
            "scalar_telemetry": {
                "base_mean_err": self.scalar_telemetry.base_mean_err,
                "head_mean_err": self.scalar_telemetry.head_mean_err,
                "delta_err": self.scalar_telemetry.delta_err,
                "worsened_units": list(self.scalar_telemetry.worsened_units),
            },
        }


def _scalar_telemetry(
    base_by_sid: Mapping[str, UnitResidualRecord],
    head_by_sid: Mapping[str, UnitResidualRecord],
    common: Sequence[str],
) -> ScalarTelemetry:
    base_errs: list[float] = []
    head_errs: list[float] = []
    worsened: list[str] = []
    for sid in common:
        b = base_by_sid[sid].structural_err
        h = head_by_sid[sid].structural_err
        if b is None or h is None:
            continue
        base_errs.append(b)
        head_errs.append(h)
        if h > b:
            worsened.append(sid)
    if not base_errs:
        return ScalarTelemetry(
            base_mean_err=None,
            head_mean_err=None,
            delta_err=None,
            worsened_units=(),
        )
    base_mean = sum(base_errs) / len(base_errs)
    head_mean = sum(head_errs) / len(head_errs)
    return ScalarTelemetry(
        base_mean_err=base_mean,
        head_mean_err=head_mean,
        delta_err=head_mean - base_mean,
        worsened_units=tuple(sorted(worsened)),
    )


def diff_residual_sets(
    base: ResidualSet,
    head: ResidualSet,
    *,
    movement_adjudications: Sequence[MovementAdjudication] = (),
    state_loss_adjudications: Sequence[StateLossAdjudication] = (),
) -> ResidualSetDiff:
    """Compare two anchored residual sets and produce a typed EXPERIMENTAL report.

    REPORT-ONLY — NOT a correctness/merge gate (see the module warning and
    ``REPAIRS_NEEDED``). A ``passed`` result is telemetry, not a benign-change
    certification, saved-run proof, or merge/replay authority.

    See the module docstring for the full rule set. It reports a FAILURE signal
    on: an anchor id mismatch, a statute-population mismatch against the frozen
    anchor, a NEW ``replay_bug``/``unknown`` residual, an unwitnessed benign
    movement, or an unwitnessed disappearance of legal state (over-repeal).
    Everything else — in particular a worsened *scalar* whose residual movement
    is fully witnessed — is reported PASS, with the scalar carried as telemetry.
    """
    base_id = base.anchor_set.anchor_set_id()
    head_id = head.anchor_set.anchor_set_id()

    # Gate 0: both sides MUST be scored against the identical frozen anchor set.
    if base_id != head_id:
        return ResidualSetDiff(
            anchor_set_id=head_id,
            failures=(
                ResidualDiffFailure(
                    sid="",
                    reason="anchor_set_mismatch",
                    detail=(
                        f"base anchor id {base_id} != head anchor id {head_id}; a bench gate "
                        "may only compare residual sets frozen to the SAME anchor set"
                    ),
                ),
            ),
            movements=(),
            scalar_telemetry=ScalarTelemetry(
                base_mean_err=None,
                head_mean_err=None,
                delta_err=None,
                worsened_units=(),
            ),
        )

    failures: list[ResidualDiffFailure] = []

    # Gate 1: both residual sets must cover exactly the frozen statute population.
    anchor_sids = head.anchor_set.statute_id_set
    base_by_sid = base.by_sid()
    head_by_sid = head.by_sid()
    for label, by_sid in (("base", base_by_sid), ("head", head_by_sid)):
        covered = frozenset(by_sid)
        if covered != anchor_sids:
            missing = sorted(anchor_sids - covered)
            extra = sorted(covered - anchor_sids)
            failures.append(
                ResidualDiffFailure(
                    sid="",
                    reason="anchor_coverage_mismatch",
                    detail=(
                        f"{label} residual set does not cover the frozen anchor population "
                        f"(missing={missing[:10]}, extra={extra[:10]})"
                    ),
                )
            )

    # Index the source-witnessed adjudications.
    movement_index: dict[tuple[str, str], MovementAdjudication] = {}
    for adj in movement_adjudications:
        movement_index[(adj.sid, adj.family)] = adj
    state_loss_index: dict[str, StateLossAdjudication] = {
        adj.sid: adj for adj in state_loss_adjudications
    }

    movements: list[TypedMovement] = []
    common = sorted(frozenset(base_by_sid) & frozenset(head_by_sid))

    for sid in common:
        b = base_by_sid[sid]
        h = head_by_sid[sid]

        # -- failure-family growth: a new replay_bug / unknown is a regression --
        for family in sorted(FAILURE_FAMILIES):
            delta = h.count(family) - b.count(family)
            if delta > 0:
                failures.append(
                    ResidualDiffFailure(
                        sid=sid,
                        reason="replay_bug" if family == "replay_bug" else "unknown",
                        detail=(
                            f"{family} residual grew {b.count(family)} -> {h.count(family)} "
                            f"(+{delta}) — a new {family} is a benchmark regression"
                        ),
                    )
                )

        # -- benign-family growth: witnessed => movement, else => unknown --
        for family in sorted(MOVEMENT_FAMILIES):
            delta = h.count(family) - b.count(family)
            if delta <= 0:
                continue
            adj = movement_index.get((sid, family))
            if adj is None:
                failures.append(
                    ResidualDiffFailure(
                        sid=sid,
                        reason="unwitnessed_movement",
                        detail=(
                            f"{family} residual grew {b.count(family)} -> {h.count(family)} "
                            f"(+{delta}) with no source-witnessed adjudication; a movement "
                            "label inferred from the number alone is still `unknown`"
                        ),
                    )
                )
            else:
                movements.append(
                    TypedMovement(
                        sid=sid,
                        family=family,
                        label=adj.label,
                        delta=delta,
                        source_witness=adj.source_witness,
                    )
                )

        # -- over-repeal: disappearance of live state is forbidden by default --
        if h.live_state_count < b.live_state_count and sid not in state_loss_index:
            failures.append(
                ResidualDiffFailure(
                    sid=sid,
                    reason="over_repeal",
                    detail=(
                        f"live state dropped {b.live_state_count} -> {h.live_state_count} "
                        "with no witnessed authorizing repeal; a worse-or-equal scalar does "
                        "NOT make a disappearance of legal state safe (over-repeal is the "
                        "forbidden failure)"
                    ),
                )
            )

    scalar_telemetry = _scalar_telemetry(base_by_sid, head_by_sid, common)

    return ResidualSetDiff(
        anchor_set_id=head_id,
        failures=tuple(failures),
        movements=tuple(movements),
        scalar_telemetry=scalar_telemetry,
    )


__all__ = [
    "BenchAnchorSet",
    "FAILURE_FAMILIES",
    "FAILURE_REASONS",
    "MOVEMENT_FAMILIES",
    "MOVEMENT_LABELS",
    "MovementAdjudication",
    "REPAIRS_NEEDED",
    "ResidualDiffFailure",
    "ResidualSet",
    "ResidualSetDiff",
    "ScalarTelemetry",
    "StateLossAdjudication",
    "TypedMovement",
    "UnitResidualRecord",
    "diff_residual_sets",
]
