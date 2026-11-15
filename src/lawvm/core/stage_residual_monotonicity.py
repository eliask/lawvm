"""Cross-stage residual-ledger monotonicity sweep (registry row EV-03).

EV-03 — *residual ledger monotone per unit*
===========================================
The §0 conservation question (``LAWVM_INVARIANT_GENERATOR_V0`` §3.B — *no silent
loss*) applied to the per-stage account ledger the certificate dossier folds
(``lawvm.tools.certificate_bundle`` builds one ``stage_account_row`` per pipeline
stage, each carrying a committed ``coverage_row`` + ``residual_rows`` projected
off that stage's :class:`~lawvm.core.stage_result.StageResult`). A residual that a
stage's coverage account COUNTS in its signal-bearing class (the
``unowned_violation`` / ``violation`` bucket) must not SILENTLY vanish from that
stage's committed residual ledger: it must be present as ≥1 typed residual record
(a witness), or the count is a phantom — a residual counted but not recorded, the
exact "uncertainty recorded then dropped without a trace" EV-03 forbids.

WHY THIS IS A REAL CHECK (NOT by-construction-asserted)
=======================================================
``certificate_bundle._verify_stage_accounts`` already proves each committed
``residual_rows`` HASHES to its committed ``residual_subroot`` (tamper integrity:
a row dropped AFTER commit diverges), and ``_verify_coverage_row_arithmetic``
proves the four coverage classes SUM to ``total``. Neither cross-checks that a
coverage-counted ``violation`` actually has a committed residual RECORD. A
producer/aggregator bug that increments ``coverage.violation`` but forgets to
append the ``unowned_violation`` :class:`~lawvm.core.stage_result.Residual` (the
"built-then-severed" class at the stage-account boundary) passes both existing
checks today. EV-03 is the conservation assertion that closes that gap.

THE HONEST PREDICATE
====================
Stages do not share one residual cardinality. SEAM-B aggregators
(``replay_products.aggregate_structural_stage`` / ``aggregate_canonical_op_stage``)
hold one residual per declined op or unexplained write, and their coverage unit
is ``paths`` or ``candidate_ops``. For those units the sweep requires
``blocking residual count == coverage.violation``. One blocking row does not
discharge a larger violation count, and extra blocking rows are
``recorded_not_counted``.

SEAM-A read-offs count tokens or nodes: the forest stage's ``coverage.violation``
is a token count while its residual records are span records. When ``unit`` is
absent or outside ``{candidate_ops, paths}``, the sweep keeps the presence law
(``violation > 0`` implies at least one blocking row, and a blocking row implies
``violation > 0``) so a token/span stage does not false-fire on cardinality.

Separately, ``coverage.residual > 0`` requires at least one committed
non-blocking residual-class row (``kind`` other than ``unowned_violation``).
That arm does not require the residual count to equal the row count.

OBSERVATION-ROLE, GREEN-SILENT
==============================
On the green corpus every stage carries ``violation == 0`` and no blocking
residual, so the sweep is silent (0-delta). The blocking signal that a real
broken-ref / dropped-universe-member carries already rides the existing #5/#10
status-contribution arm in the dossier; EV-03 is the additive *conservation*
assertion over the committed ledger, surfaced as an OBSERVATION finding (a
non-monotone ledger is a producer defect to fix, not a corpus fact to block on).
The synthetic stage-account bite is the guard-liveness fire-drill.

The sweep is PURE: it reads the already-committed ``stage_account_rows`` and
returns typed finding records; no production behavior changes.
"""
from dataclasses import dataclass
from collections.abc import Mapping, Sequence

from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.substrate.canonical_json import JsonValue

# ---------------------------------------------------------------------------
# Finding code (registered in core/observation_registry.py)
# ---------------------------------------------------------------------------

RESIDUAL_LEDGER_NONMONOTONE = "EVID.RESIDUAL_LEDGER_NONMONOTONE"
STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID = "stage_residual_ledger.row_shape"
ONE_RESIDUAL_PER_VIOLATION_UNITS = frozenset({"candidate_ops", "paths"})

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualLedgerMonotonicityFinding:
    """One EV-03 conservation fact about a stage's committed residual ledger.

    Attributes:
        code:                ``EVID.RESIDUAL_LEDGER_NONMONOTONE``.
        stage:               The pipeline stage id whose account is non-monotone.
        coverage_violation:  The stage coverage's ``violation`` count (signal-bearing
                             unowned units the account claims).
        blocking_residuals:  The number of BLOCKING residual records committed in
                             that stage's residual ledger.
        direction:           ``"counted_not_recorded"`` (violation units without a
                             matching blocking record), ``"recorded_not_counted"``
                             (blocking records the coverage count forgot), or
                             ``"residual_counted_not_recorded"`` (``coverage.residual``
                             with no residual-class row).
        detail:              SELF-EVIDENCING message naming the stage, the coverage
                             violation count, and the blocking-residual-record count,
                             so the finding is auditable from the record alone.
    """

    code: str
    stage: str
    coverage_violation: int
    blocking_residuals: int
    direction: str
    detail: str


def _blocking_residual_count(residual_rows: Sequence[Mapping[str, JsonValue]]) -> int:
    """Count BLOCKING residual records in one stage's committed residual ledger.

    Reads the committed ``residual_rows`` (the projection
    ``stage_result_ledger.residual_row`` produced) — ``blocking`` is the row field
    that says the residual forbids a clean claim. Row shape is validated before
    this helper runs; a missing or non-boolean ``blocking`` field is therefore a
    named boundary failure rather than an implicit non-blocking default.
    """
    return sum(1 for row in residual_rows if row["blocking"])


def _validated_account_rows(
    account_rows: Sequence[Mapping[str, JsonValue]],
) -> tuple[Mapping[str, JsonValue], ...]:
    """Validate the minimal committed shape consumed by EV-03.

    The monotonicity sweep is a read-only invariant, but it still sits at a
    semantic boundary: a missing stage, coverage count, or residual blocking
    flag must not be interpreted as a clean account.  The full certificate row
    carries additional subroots; EV-03 deliberately validates only the fields
    it owns so abbreviated synthetic witnesses remain legal.
    """

    if isinstance(account_rows, (str, bytes, bytearray, Mapping)):
        raise TypeError(
            f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: account_rows must be a sequence"
        )
    try:
        rows = tuple(account_rows)
    except TypeError as exc:
        raise TypeError(
            f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: account_rows must be a sequence"
        ) from exc

    validated: list[Mapping[str, JsonValue]] = []
    for index, account_row in enumerate(rows):
        row = require_string_key_mapping(
            account_row,
            owner="StageResidualLedger",
            field_name=f"account_rows[{index}]",
            rule_id=STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID,
        )
        if "stage" not in row:
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].stage is required"
            )
        stage = row["stage"]
        if not isinstance(stage, str):
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].stage must be a string"
            )
        if not stage.strip():
            raise ValueError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].stage must be a non-empty string"
            )

        if "coverage_row" not in row:
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].coverage_row is required"
            )
        coverage = require_string_key_mapping(
            row["coverage_row"],
            owner="StageResidualLedger",
            field_name=f"account_rows[{index}].coverage_row",
            rule_id=STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID,
        )
        if "violation" not in coverage:
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].coverage_row.violation is required"
            )
        violation = coverage["violation"]
        if type(violation) is not int or violation < 0:
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].coverage_row.violation "
                "must be a non-negative integer"
            )

        if "residual_rows" not in row:
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].residual_rows is required"
            )
        residual_rows = row["residual_rows"]
        if isinstance(residual_rows, (str, bytes, bytearray)) or not isinstance(
            residual_rows, (list, tuple)
        ):
            raise TypeError(
                f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                f"StageResidualLedger.account_rows[{index}].residual_rows "
                "must be a list/tuple of mappings"
            )
        for residual_index, residual_row in enumerate(residual_rows):
            residual = require_string_key_mapping(
                residual_row,
                owner="StageResidualLedger",
                field_name=(
                    f"account_rows[{index}].residual_rows[{residual_index}]"
                ),
                rule_id=STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID,
            )
            if "blocking" not in residual:
                raise TypeError(
                    f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                    f"StageResidualLedger.account_rows[{index}].residual_rows"
                    f"[{residual_index}].blocking is required"
                )
            if type(residual["blocking"]) is not bool:
                raise TypeError(
                    f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                    f"StageResidualLedger.account_rows[{index}].residual_rows"
                    f"[{residual_index}].blocking must be a boolean"
                )
        if "unit" in coverage:
            unit = coverage["unit"]
            if type(unit) is not str:
                raise TypeError(
                    f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                    f"StageResidualLedger.account_rows[{index}].coverage_row.unit "
                    "must be a string"
                )
        if "residual" in coverage:
            residual_count = coverage["residual"]
            if type(residual_count) is not int or residual_count < 0:
                raise TypeError(
                    f"{STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID}: "
                    f"StageResidualLedger.account_rows[{index}].coverage_row.residual "
                    "must be a non-negative integer"
                )
        validated.append(row)
    return tuple(validated)


def _residual_class_count(residual_rows: Sequence[Mapping[str, JsonValue]]) -> int:
    """Count non-blocking rows that are not ``unowned_violation`` records."""
    count = 0
    for row in residual_rows:
        if row["blocking"]:
            continue
        if row.get("kind") == "unowned_violation":
            continue
        count += 1
    return count


def sweep_stage_residual_ledger(
    account_rows: Sequence[Mapping[str, JsonValue]],
) -> tuple[ResidualLedgerMonotonicityFinding, ...]:
    """Assert residual-ledger conservation over the committed stage accounts (EV-03).

    For each committed ``stage_account_row`` (``coverage_row`` + ``residual_rows``):

    * for ``unit`` in ``{candidate_ops, paths}``, blocking residual count must
      equal ``coverage.violation``;
    * otherwise presence: ``violation > 0`` requires a blocking row, and a
      blocking row requires ``violation > 0``;
    * ``coverage.residual > 0`` requires at least one non-blocking
      residual-class row (``residual_counted_not_recorded``).

    Args:
        account_rows: The per-stage account rows the dossier folds (each a mapping
            with ``stage`` / ``coverage_row`` / ``residual_rows``).

    Returns:
        A tuple of :class:`ResidualLedgerMonotonicityFinding`, sorted by stage id.
        Empty when every stage's counted violations are discharged by a committed
        blocking residual record and vice versa (the green-corpus norm).

    Discipline (no re-derivation): the sweep NEVER recomputes a stage's partition
    or re-buckets a token. It reads the stage's OWN committed coverage count and its
    OWN committed residual records. Cardinality is required only for the
    one-residual-per-violation units; other units keep the presence law.
    """
    findings: list[ResidualLedgerMonotonicityFinding] = []
    for row in _validated_account_rows(account_rows):
        stage = row["stage"]
        coverage = row["coverage_row"]
        violation = coverage["violation"]
        residual_rows = row["residual_rows"]
        blocking = _blocking_residual_count(residual_rows)
        unit = coverage["unit"] if "unit" in coverage else None
        if unit in ONE_RESIDUAL_PER_VIOLATION_UNITS and blocking != violation:
            if violation > blocking:
                findings.append(
                    ResidualLedgerMonotonicityFinding(
                        code=RESIDUAL_LEDGER_NONMONOTONE,
                        stage=stage,
                        coverage_violation=violation,
                        blocking_residuals=blocking,
                        direction="counted_not_recorded",
                        detail=(
                            f"stage {stage!r} coverage counts {violation} signal-bearing "
                            f"violation unit(s) but its committed residual ledger holds "
                            f"{blocking} blocking residual record(s): one blocking row "
                            f"does not discharge every counted violation (non-monotone)"
                        ),
                    )
                )
            else:
                findings.append(
                    ResidualLedgerMonotonicityFinding(
                        code=RESIDUAL_LEDGER_NONMONOTONE,
                        stage=stage,
                        coverage_violation=violation,
                        blocking_residuals=blocking,
                        direction="recorded_not_counted",
                        detail=(
                            f"stage {stage!r} commits {blocking} blocking residual "
                            f"record(s) but its coverage account counts {violation} "
                            f"violation unit(s): a recorded residual the coverage "
                            f"partition forgot to count (non-monotone)"
                        ),
                    )
                )
        elif unit not in ONE_RESIDUAL_PER_VIOLATION_UNITS:
            if violation > 0 and blocking == 0:
                findings.append(
                    ResidualLedgerMonotonicityFinding(
                        code=RESIDUAL_LEDGER_NONMONOTONE,
                        stage=stage,
                        coverage_violation=violation,
                        blocking_residuals=blocking,
                        direction="counted_not_recorded",
                        detail=(
                            f"stage {stage!r} coverage counts {violation} signal-bearing "
                            f"violation unit(s) but its committed residual ledger holds 0 "
                            f"blocking residual record(s): a residual counted in coverage "
                            f"vanished from the ledger with no witness (non-monotone)"
                        ),
                    )
                )
            elif violation == 0 and blocking > 0:
                findings.append(
                    ResidualLedgerMonotonicityFinding(
                        code=RESIDUAL_LEDGER_NONMONOTONE,
                        stage=stage,
                        coverage_violation=violation,
                        blocking_residuals=blocking,
                        direction="recorded_not_counted",
                        detail=(
                            f"stage {stage!r} commits {blocking} blocking residual "
                            f"record(s) but its coverage account counts 0 violation "
                            f"unit(s): a recorded residual the coverage partition forgot "
                            f"to count (non-monotone)"
                        ),
                    )
                )
        residual_count = coverage["residual"] if "residual" in coverage else None
        if (
            type(residual_count) is int
            and residual_count > 0
            and _residual_class_count(residual_rows) == 0
        ):
            findings.append(
                ResidualLedgerMonotonicityFinding(
                    code=RESIDUAL_LEDGER_NONMONOTONE,
                    stage=stage,
                    coverage_violation=violation,
                    blocking_residuals=blocking,
                    direction="residual_counted_not_recorded",
                    detail=(
                        f"stage {stage!r} coverage counts {residual_count} residual "
                        f"unit(s) but its committed residual ledger holds 0 "
                        f"non-blocking residual-class record(s): a counted residual "
                        f"vanished from the ledger with no witness (non-monotone)"
                    ),
                )
            )
    findings.sort(key=lambda f: f.stage)
    return tuple(findings)


__all__ = [
    "ONE_RESIDUAL_PER_VIOLATION_UNITS",
    "RESIDUAL_LEDGER_NONMONOTONE",
    "STAGE_RESIDUAL_LEDGER_ROW_SHAPE_RULE_ID",
    "ResidualLedgerMonotonicityFinding",
    "sweep_stage_residual_ledger",
]
