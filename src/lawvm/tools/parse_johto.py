"""lawvm parse-johto — parse a Finnish johtolause text and show parsed ops.

Usage:
    lawvm parse-johto "muutetaan 5 §:n 2 momentti seuraavasti:"
    lawvm parse-johto "muutetaan 5 §:n 2 momentti seuraavasti:" --json
    lawvm parse-johto --statute 2006/1299 "muutetaan 5 §:n 2 momentti seuraavasti:"
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from typing import Any

from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    PARSE_TOTALITY_OFF,
    ParseTotalityMode,
    ParseTotalityPolicy,
)


def _parse_totality_policy_from_cli_environment(
    environ: Mapping[str, str],
) -> ParseTotalityPolicy:
    """Map legacy CLI environment controls to one typed policy.

    Parser/core modules never read these variables. Unset means the production
    sampled mode; ``always`` remains a CLI-only compatibility spelling for FULL.
    """

    raw_mode = str(environ.get("LAWVM_PARSE_TOTALITY", "") or "").strip().lower()
    if raw_mode in {"0", "off", "false", "no"}:
        return PARSE_TOTALITY_OFF
    if raw_mode in {"1", "on", "true", "yes", "always", "full"}:
        return PARSE_TOTALITY_FULL
    if raw_mode not in {"", "sampled"}:
        raise ValueError(
            "LAWVM_PARSE_TOTALITY must be off, sampled, or full "
            "(legacy true/always maps to full)"
        )
    raw_rate = str(
        environ.get("LAWVM_PARSE_TOTALITY_SAMPLE_RATE", "64") or "64"
    ).strip()
    try:
        sample_rate = int(raw_rate)
    except ValueError as exc:
        raise ValueError(
            "LAWVM_PARSE_TOTALITY_SAMPLE_RATE must be a positive integer"
        ) from exc
    return ParseTotalityPolicy(
        mode=ParseTotalityMode.SAMPLED,
        sample_rate=sample_rate,
    )


def main(args: argparse.Namespace) -> None:
    from lawvm.finland.johtolause.api import parse_clause

    text: str = args.text
    statute_id: str = args.statute

    totality_policy = _parse_totality_policy_from_cli_environment(os.environ)
    result = parse_clause(
        text,
        statute_id=statute_id,
        totality_policy=totality_policy,
    )

    if args.json:
        ops_data: list[dict[str, Any]] = []
        for op in result.parsed_ops:
            ops_data.append(
                {
                    "verb": op.verb,
                    "kind": op.kind,
                    "chapter": op.chapter,
                    "number": op.number,
                    "momentti": op.momentti,
                    "item": op.item,
                    "facet": str(op.facet) if op.facet is not None else None,
                    "part": op.part,
                    "raw": op.raw,
                    "renumber_dest": op.renumber_dest,
                    "notes": list(op.notes),
                }
            )
        output: dict[str, Any] = {
            "text": text,
            "statute_id": statute_id,
            "parsed_ops": ops_data,
            "diagnostics": result.diagnostics,
            "parse_error": result.parse_error,
            "parse_totality": (
                result.parse_totality_coverage.to_detail()
                if result.parse_totality_coverage is not None
                else None
            ),
        }
        print(json.dumps(output, indent=2, default=str))
        return

    if result.parse_error:
        print(f"Parse error: {result.parse_error}")

    if result.diagnostics:
        for d in result.diagnostics:
            print(f"  diag: {d}")

    if not result.parsed_ops:
        print("No ops parsed.")
        return

    print(f"Parsed {len(result.parsed_ops)} op(s) from: {text!r}")
    print()
    for i, op in enumerate(result.parsed_ops, 1):
        facet_str = f"  facet={op.facet}" if op.facet is not None else ""
        action = {"M": "replace", "K": "repeal", "L": "insert", "S": "renumber"}.get(op.verb, op.verb)
        print(
            f"  [{i}] verb={op.verb} ({action})"
            f"  kind={op.kind}"
            f"  number={op.number!r}"
            f"  momentti={op.momentti}"
            f"  item={op.item!r}"
            f"  chapter={op.chapter!r}"
            f"  part={op.part!r}"
            f"{facet_str}"
        )
        if op.renumber_dest:
            print(f"       renumber_dest={op.renumber_dest!r}")
        if op.notes:
            print(f"       notes={op.notes}")

    if args.verbose and result.clause_ast is not None:
        print()
        print("AST verb groups:")
        for vg in result.clause_ast.verb_groups:
            print(f"  verb={vg.verb}  nodes={len(vg.nodes)}")
            for node in vg.nodes:
                print(f"    {type(node).__name__}: {node!r}")
