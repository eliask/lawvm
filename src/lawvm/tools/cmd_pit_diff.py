"""lawvm pit-diff — ops between two amendment-id year prefixes.

Ops rows store an amendment id (YYYY/NNN), not a month or day. ``--t1`` and
``--t2`` are year prefixes. A value that includes a month or day exits 2
because that precision is not applied. ``--include-text`` is the current
sections projection, matched on the canonical section leaf, not text at t1 or t2.

The name 'pit-diff' disambiguates from the existing 'lawvm diff' command
(which does per-provision replay-vs-oracle similarity scoring).

Usage:
    lawvm pit-diff --provision 2002/738 --t1 2020 --t2 2024
    lawvm pit-diff --provision 2002/738/7 --t1 2019 --t2 2023
    lawvm pit-diff --provision 2002/738 --t1 2020 --t2 2024 --include-text
    lawvm pit-diff --provision 2002/738 --t1 2020 --t2 2024 --include-refs

Output:
    Amendment operations (from ops.parquet) whose amendment-id year is between
    t1 and t2, optionally with current projection section text
    (sections.parquet) and reference state diff (fi_refs.parquet valid_at
    intervals, which do use the full date).

Backed by:
  - ops.parquet       — amendment operations indexed by statute+provision
  - sections.parquet  — current section text (for --include-text)
  - fi_refs.parquet   — reference validity intervals (for --include-refs)

Per JURISDICTION_CLI_TOOLING_CONTRACT.md §4: common flags
  -j JURISDICTION   (fi only)
  -o {table|json|jsonl|csv|parquet}
  --limit N
  --data-dir PATH
"""
import sys
from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.provision_ref_locator import parse_provision_ref_serialized
from lawvm.finland.section_keys import norm_section_label
from lawvm.tools._cli_duckdb import (
    find_source_file,
    require_duckdb,
    source_expr_for_path,
    sql_like_literal,
    sql_quote,
)
from lawvm.tools._cli_output import emit_rows

_DEFAULT_DATA_DIR = "data/fi/v1"
# Fixed-shape --t1/--t2 flag lexemes; callers use fullmatch only.
_YEAR_ONLY = compile_classifier_regex(r"\d{4}", classifier_id="pit_diff_year_only")
_YEAR_WITH_MONTH_OR_DAY = compile_classifier_regex(
    r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}",
    classifier_id="pit_diff_year_with_month_or_day",
)


def _reject_ignored_date_precision(t1: str, t2: str) -> None:
    """Exit 2 unless each bound is exactly an amendment-id year prefix."""

    errors: list[str] = []
    for flag, value in (("--t1", t1), ("--t2", t2)):
        text = value.strip()
        if _YEAR_ONLY.fullmatch(text):
            continue
        if _YEAR_WITH_MONTH_OR_DAY.fullmatch(text) or (
            len(text) > 4 and text[:4].isdigit() and text[4] in "-/"
        ):
            detail = (
                "includes a month or day, but ops rows only have "
                "an amendment-id year prefix. That month/day was not applied."
            )
        else:
            detail = (
                "is not an amendment-id year prefix (YYYY). "
                "Extra characters were not applied."
            )
        errors.append(
            "ERROR: LAWVM_PIT_DIFF_DATE_PRECISION_IGNORED: "
            f"{flag} {text} {detail}"
        )
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        raise SystemExit(2)


def _include_text_section_where(provision_ref: str) -> str:
    """Statute predicate, plus the canonical section leaf when one was requested.

    Projection keys are ``section:7`` or ``chapter:1/section:7``. Token ``7``
    matches that leaf in every chapter. It does not match ``section:70`` or
    ``section:7a``. ``_`` and ``%`` in the token stay literal. A whole-statute
    request adds no section predicate.
    """

    parts = provision_ref.split("/")
    if len(parts) >= 2:
        statute_id = "/".join(parts[:2])
        sec_where = f"statute_id = '{sql_quote(statute_id)}'"
        if len(parts) >= 3:
            label = norm_section_label(parts[2])
            if not label:
                return f"{sec_where} AND section_key = ''"
            leaf = f"section:{label}"
            sec_where += (
                " AND ("
                f"section_key = '{sql_quote(leaf)}' OR "
                f"section_key LIKE '%/{sql_like_literal(leaf)}' ESCAPE '\\'"
                ")"
            )
        return sec_where
    return f"statute_id = '{sql_quote(provision_ref)}'"


def _build_ops_diff_query(
    *,
    ops_expr: str,
    provision_ref: str,
    t1: str,
    t2: str,
    limit: int | None = None,
) -> str:
    """Build DuckDB SQL for ops between t1 and t2 affecting the provision.

    The ops projection has: statute_id, amendment_id, op_type, target_kind,
    target_section, target_chapter, target_paragraph.
    amendment_id is in YYYY/NNN form. Callers must already have rejected a
    month or day; the comparison is the year prefix only.
    """
    safe_ref = provision_ref.replace("'", "''")
    conditions: list[str] = []

    parts = safe_ref.split("/")
    if len(parts) >= 2:
        statute_id = "/".join(parts[:2])
        conditions.append(f"statute_id = '{statute_id}'")
        if len(parts) >= 3:
            section_part = parts[2]
            conditions.append(f"target_section = '{section_part}'")
    else:
        conditions.append(f"statute_id = '{safe_ref}'")

    t1_year = t1.strip()
    t2_year = t2.strip()
    if _YEAR_ONLY.fullmatch(t1_year) is None or _YEAR_ONLY.fullmatch(t2_year) is None:
        raise RuntimeError("pit-diff year bounds must be validated before SQL")
    conditions.append(
        f"CAST(SPLIT_PART(amendment_id, '/', 1) AS INTEGER) >= {t1_year}"
    )
    conditions.append(
        f"CAST(SPLIT_PART(amendment_id, '/', 1) AS INTEGER) <= {t2_year}"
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


def _refs_statute_and_provision(provision_ref: str) -> tuple[str, str | None]:
    """Statute id, and the full provision ref when a tail was requested.

    Year-first ``ProvisionRef.serialized()`` strings are split by
    ``parse_provision_ref_serialized``. A stored form that owner does not
    split (``NUMBER/YEAR`` such as ``711/2022/7``) keeps the same two-segment
    statute id the ops query already uses. ``None`` is a whole-statute
    request: every section of that statute stays in scope. The returned
    provision string is the requested ref, not a section token.
    """
    statute_id, locator = parse_provision_ref_serialized(provision_ref)
    if locator is not None and provision_ref.startswith(f"{statute_id}/"):
        return statute_id, provision_ref
    if locator is None and statute_id == provision_ref and provision_ref.count("/") == 1:
        return statute_id, None
    parts = provision_ref.split("/")
    if len(parts) >= 2:
        statute = "/".join(parts[:2])
        if len(parts) >= 3 and any(part for part in parts[2:]):
            return statute, provision_ref
        return statute, None
    return provision_ref, None


def _refs_source_scope(provision_ref: str) -> str:
    """Statute predicate, plus exact-or-descendant provision scope.

    ``1992/734/7`` matches that ref and ``1992/734/7/...``. The next character
    must be ``/``, so section 7 does not include section 70 or 71. ``_`` and
    ``%`` inside the requested ref are literal. A whole-statute request adds
    no provision predicate.
    """
    statute_id, scoped_ref = _refs_statute_and_provision(provision_ref)
    scope = f"source_statute_id = '{sql_quote(statute_id)}'"
    if scoped_ref is None:
        return scope
    safe_ref = sql_quote(scoped_ref)
    like_ref = sql_like_literal(scoped_ref)
    return (
        f"{scope} AND ("
        f"source_provision_ref_str = '{safe_ref}' OR "
        f"source_provision_ref_str LIKE '{like_ref}/%' ESCAPE '\\'"
        ")"
    )


def _build_refs_diff_query(
    *,
    refs_expr: str,
    provision_ref: str,
    t1: str,
    t2: str,
    limit: int | None = None,
) -> str:
    """Build DuckDB SQL for refs that changed validity between t1 and t2.

    Shows refs that started or ended in the inclusive year window. Validity
    values are ISO dates, a bare year, or a DATE column. A DATE is read as
    its ISO text before the year is taken. The comparison uses that calendar
    year, the same bounds as the ops query. A full date in the named end
    year stays inside the window. A provision request is exact-or-descendant
    on ``source_provision_ref_str``; a whole-statute request is not narrowed
    to one section.
    """
    src_cond = _refs_source_scope(provision_ref)

    t1_year = t1.strip()
    t2_year = t2.strip()
    if _YEAR_ONLY.fullmatch(t1_year) is None or _YEAR_ONLY.fullmatch(t2_year) is None:
        raise RuntimeError("pit-diff year bounds must be validated before SQL")

    def _year_in_window(column: str) -> str:
        return (
            f"({column} IS NOT NULL AND "
            f"CAST(SPLIT_PART(CAST({column} AS VARCHAR), '-', 1) AS INTEGER) "
            f"BETWEEN {t1_year} AND {t2_year})"
        )

    window_cond = (
        f"({_year_in_window('valid_at_start')} OR {_year_in_window('valid_at_end')})"
    )
    where = f"{src_cond} AND {window_cond}"
    limit_clause = f" LIMIT {limit}" if limit else ""

    return (
        f"SELECT 'refs_change' AS change_kind, "
        f"source_provision_ref_str, target_provision_ref_str, "
        f"cite_kind, cite_confidence, valid_at_start, valid_at_end "
        f"FROM {refs_expr} "
        f"WHERE {where} "
        f"ORDER BY valid_at_start, source_provision_ref_str "
        f"{limit_clause}"
    )


def run_pit_diff(
    *,
    provision: str,
    t1: str,
    t2: str,
    include_text: bool = False,
    include_refs: bool = False,
    limit: int | None = None,
    data_dir: str = _DEFAULT_DATA_DIR,
    output_format: str = "table",
    jurisdiction: str = "fi",
) -> None:
    """Run the pit-diff command."""
    if jurisdiction != "fi":
        print(
            f"error: 'lawvm pit-diff' currently only supports jurisdiction 'fi'; "
            f"got {jurisdiction!r}",
            file=sys.stderr,
        )
        sys.exit(1)

    _reject_ignored_date_precision(t1, t2)

    print(f"Using projections from {data_dir}/ (override with --data-dir)", file=sys.stderr)

    ops_path = find_source_file(data_dir, "ops")
    if ops_path is None:
        print(
            f"No ops.parquet or ops.jsonl found in {data_dir}/\n\n"
            "Run 'lawvm export-projections' first.\n"
            "Or pass --data-dir to point to the projection directory.",
            file=sys.stderr,
        )
        sys.exit(1)

    duckdb = require_duckdb()
    ops_expr = source_expr_for_path(ops_path)

    query = _build_ops_diff_query(
        ops_expr=ops_expr,
        provision_ref=provision,
        t1=t1,
        t2=t2,
        limit=limit,
    )

    con = duckdb.connect(":memory:")
    try:
        result = con.execute(query)
        columns = [desc[0] for desc in result.description]
        rows = result.fetchall()

        if not rows:
            print(
                f"(0 rows) — no amendment ops found for {provision!r} between "
                f"{t1} and {t2}.\n"
                "Check --provision, --t1/--t2 date range, or --data-dir.",
                file=sys.stderr,
            )

        emit_rows(
            columns=columns,
            rows=rows,
            output_format=output_format,
            data_dir=data_dir,
            result_stem="_pit_diff_ops_result",
            duckdb_query=query,
            duckdb_con=con,
        )

        # Optional: include section text (current state from sections.parquet)
        if include_text:
            sections_path = find_source_file(data_dir, "sections")
            if sections_path is None:
                print(
                    f"  Warning: sections.parquet not found in {data_dir}/; "
                    "skipping --include-text.",
                    file=sys.stderr,
                )
            else:
                sec_expr = source_expr_for_path(sections_path)
                sec_where = _include_text_section_where(provision)
                sec_query = (
                    "SELECT 'current_projection' AS text_basis, "
                    "statute_id, section_key, LEFT(replay_text, 400) AS replay_text "
                    f"FROM {sec_expr} WHERE {sec_where} ORDER BY section_key"
                )
                sec_res = con.execute(sec_query)
                sec_cols = [d[0] for d in sec_res.description]
                sec_rows = sec_res.fetchall()
                if sec_rows:
                    print(
                        "\n-- Current projection section text (not the t1/t2 state) --"
                    )
                    emit_rows(
                        columns=sec_cols,
                        rows=sec_rows,
                        output_format=output_format,
                        data_dir=data_dir,
                        result_stem="_pit_diff_sections_result",
                        duckdb_query=sec_query,
                        duckdb_con=con,
                    )

        # Optional: include refs diff
        if include_refs:
            refs_path = find_source_file(data_dir, "fi_refs")
            if refs_path is None:
                print(
                    f"  Warning: fi_refs.parquet not found in {data_dir}/; "
                    "skipping --include-refs.",
                    file=sys.stderr,
                )
            else:
                refs_expr = source_expr_for_path(refs_path)
                refs_query = _build_refs_diff_query(
                    refs_expr=refs_expr,
                    provision_ref=provision,
                    t1=t1,
                    t2=t2,
                    limit=limit,
                )
                refs_res = con.execute(refs_query)
                refs_cols = [d[0] for d in refs_res.description]
                refs_rows = refs_res.fetchall()
                if refs_rows:
                    print("\n-- Reference changes --")
                    emit_rows(
                        columns=refs_cols,
                        rows=refs_rows,
                        output_format=output_format,
                        data_dir=data_dir,
                        result_stem="_pit_diff_refs_result",
                        duckdb_query=refs_query,
                        duckdb_con=con,
                    )
                elif refs_path:
                    print(
                        f"  (0 reference changes for {provision!r} between {t1} and {t2})",
                        file=sys.stderr,
                    )
    finally:
        con.close()


def main(args: Any) -> None:
    run_pit_diff(
        provision=args.provision,
        t1=args.t1,
        t2=args.t2,
        include_text=getattr(args, "include_text", False),
        include_refs=getattr(args, "include_refs", False),
        limit=getattr(args, "limit", None),
        data_dir=getattr(args, "data_dir", _DEFAULT_DATA_DIR),
        output_format=getattr(args, "output_format", "table"),
        jurisdiction=getattr(args, "jurisdiction", "fi"),
    )
