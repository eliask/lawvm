"""lawvm pit-timeline — provision history at section level (Parquet-backed).

Shows the amendment history for a given provision by querying the ops
projection (which tracks compiled operation events per amendment).

The name 'pit-timeline' disambiguates from the existing 'lawvm timeline'
command (which does live replay-based PIT materialization for a statute).
This command is the index-backed query surface: it reads ops.parquet for
amendment history and sections.parquet for current text state.

Usage:
    lawvm pit-timeline --provision 2002/738
    lawvm pit-timeline --provision 2002/738/7
    lawvm pit-timeline --provision 2002/738 --since 2015
    lawvm pit-timeline --provision 2002/738 --until 2023
    lawvm pit-timeline --provision 2002/738 -o json

Backed by:
  - ops.parquet        — compiled operation events per amendment per provision
  - sections.parquet   — current section text (for --include-text)
  - fi_refs.parquet    — reference edges valid_at intervals (for ref context)

Per JURISDICTION_CLI_TOOLING_CONTRACT.md §4: common flags
  -j JURISDICTION   (fi only)
  -o {table|json|jsonl|csv|parquet}
  --limit N
  --data-dir PATH
"""
import sys
from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.tools._cli_duckdb import (
    find_source_file,
    require_duckdb,
    source_expr_for_path,
)
from lawvm.tools._cli_output import emit_rows

_DEFAULT_DATA_DIR = "data/fi/v1"
# Fixed-shape year flag lexeme; callers use fullmatch only.
_YEAR_ONLY = compile_classifier_regex(r"\d{4}", classifier_id="pit_timeline_year_only")

_TIMELINE_COLUMNS = [
    "amendment_id",
    "op_type",
    "target_kind",
    "target_section",
    "target_chapter",
    "target_paragraph",
    "statute_id",
]


def _build_timeline_query(
    *,
    ops_expr: str,
    provision_ref: str,
    since: str | None = None,
    until: str | None = None,
    limit: int | None = None,
) -> str:
    """Build DuckDB SQL for ops history of a provision.

    The ops projection has: statute_id, amendment_id, op_type, target_kind,
    target_section, target_chapter, target_paragraph.

    The 'provision_ref' may be:
      - YYYY/NNN         → filter on statute_id
      - YYYY/NNN/section → filter on statute_id + target_section

    A token with no slash is a statute id. It is not a substring of
    ``target_section``: ``7`` does not include section 17 or 70.
    """
    safe_ref = provision_ref.replace("'", "''")
    conditions: list[str] = []

    # Parse provision_ref into statute + section component
    parts = safe_ref.split("/")
    if len(parts) >= 2:
        # Statute ID is first two slash-separated components: YYYY/NNN
        statute_id = "/".join(parts[:2])
        conditions.append(f"statute_id = '{statute_id}'")
        if len(parts) >= 3:
            # Third component is section
            section_part = parts[2]
            conditions.append(f"target_section = '{section_part}'")
    else:
        conditions.append(f"statute_id = '{safe_ref}'")

    # Callers must already have rejected a month or day. The comparison is
    # the amendment-id year, and the bound is the whole YYYY text.
    if since:
        conditions.append(
            "CAST(SPLIT_PART(amendment_id, '/', 1) AS INTEGER) >= "
            f"{_require_amendment_year(since, '--since')}"
        )
    if until:
        conditions.append(
            "CAST(SPLIT_PART(amendment_id, '/', 1) AS INTEGER) <= "
            f"{_require_amendment_year(until, '--until')}"
        )

    where = " AND ".join(conditions)
    limit_clause = f" LIMIT {limit}" if limit else ""

    return (
        f"SELECT amendment_id, op_type, target_kind, "
        f"target_section, target_chapter, target_paragraph, statute_id "
        f"FROM {ops_expr} "
        f"WHERE {where} "
        f"ORDER BY amendment_id "
        f"{limit_clause}"
    )


def _require_amendment_year(value: str, flag: str) -> str:
    """Return a YYYY amendment-id year. A month or day is not applied."""

    text = value.strip()
    if _YEAR_ONLY.fullmatch(text):
        return text
    print(
        "ERROR: LAWVM_PIT_TIMELINE_DATE_PRECISION_IGNORED: "
        f"{flag} {text} is not an amendment-id year prefix (YYYY). "
        "Ops rows have no month or day; that extra precision was not applied.",
        file=sys.stderr,
    )
    raise SystemExit(2)


def _reject_ignored_date_precision(since: str | None, until: str | None) -> None:
    """Exit 2 before any projection is opened when a bound is not YYYY."""

    errors: list[str] = []
    for flag, value in (("--since", since), ("--until", until)):
        if value is None:
            continue
        text = value.strip()
        if _YEAR_ONLY.fullmatch(text):
            continue
        errors.append(
            "ERROR: LAWVM_PIT_TIMELINE_DATE_PRECISION_IGNORED: "
            f"{flag} {text} is not an amendment-id year prefix (YYYY). "
            "Ops rows have no month or day; that extra precision was not applied."
        )
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        raise SystemExit(2)


def run_pit_timeline(
    *,
    provision: str,
    since: str | None = None,
    until: str | None = None,
    include_amendments: bool = False,
    limit: int | None = None,
    data_dir: str = _DEFAULT_DATA_DIR,
    output_format: str = "table",
    jurisdiction: str = "fi",
) -> None:
    """Run the pit-timeline command."""
    if jurisdiction != "fi":
        print(
            f"error: 'lawvm pit-timeline' currently only supports jurisdiction 'fi'; "
            f"got {jurisdiction!r}",
            file=sys.stderr,
        )
        sys.exit(1)

    if include_amendments:
        print(
            "ERROR: LAWVM_PIT_TIMELINE_INCLUDE_AMENDMENTS_UNSUPPORTED: "
            "--include-amendments is not implemented; the HE join does not exist.",
            file=sys.stderr,
        )
        sys.exit(2)

    _reject_ignored_date_precision(since, until)

    print(f"Using projections from {data_dir}/ (override with --data-dir)", file=sys.stderr)

    ops_path = find_source_file(data_dir, "ops")
    if ops_path is None:
        print(
            f"No ops.parquet or ops.jsonl found in {data_dir}/\n\n"
            "Run 'lawvm export-projections' first to generate ops projection.\n"
            "Or pass --data-dir to point to the projection directory.",
            file=sys.stderr,
        )
        sys.exit(1)

    duckdb = require_duckdb()
    ops_expr = source_expr_for_path(ops_path)

    query = _build_timeline_query(
        ops_expr=ops_expr,
        provision_ref=provision,
        since=since,
        until=until,
        limit=limit,
    )

    con = duckdb.connect(":memory:")
    try:
        result = con.execute(query)
        columns = [desc[0] for desc in result.description]
        rows = result.fetchall()

        if not rows:
            print(
                f"(0 rows) — no amendment history found for provision {provision!r}.\n"
                "Check --provision format (e.g. '2002/738' or '2002/738/7'), "
                "--since/--until range, or --data-dir.",
                file=sys.stderr,
            )

        emit_rows(
            columns=columns,
            rows=rows,
            output_format=output_format,
            data_dir=data_dir,
            result_stem="_pit_timeline_result",
            duckdb_query=query,
            duckdb_con=con,
        )
    finally:
        con.close()


def main(args: Any) -> None:
    run_pit_timeline(
        provision=args.provision,
        since=getattr(args, "since", None),
        until=getattr(args, "until", None),
        include_amendments=getattr(args, "include_amendments", False),
        limit=getattr(args, "limit", None),
        data_dir=getattr(args, "data_dir", _DEFAULT_DATA_DIR),
        output_format=getattr(args, "output_format", "table"),
        jurisdiction=getattr(args, "jurisdiction", "fi"),
    )
