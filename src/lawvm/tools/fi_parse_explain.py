"""lawvm fi-parse-explain — one-clause johtolause parse diagnostic dump.

Given a statute id, fetch its enacting clause (johtolause) from the corpus and
dump everything needed to diagnose how that ONE clause parses, WITHOUT
reverse-engineering the pipeline by hand. This composes existing public APIs;
it re-implements no parsing.

What it dumps:
  1. The raw johtolause text (whitespace-normalized).
  2. Whether the grammar owned or declined the clause, and for a decline its
     reason and bounded source witness.
  3. The totality predicate result: n_ops + any flagged-drop labels with text.
  4. (--ops) the parsed op codes.

Usage:
    lawvm fi-parse-explain 2002/375
    lawvm fi-parse-explain 2002/375 --ops
    lawvm fi-parse-explain 2002/375 --json
"""

import argparse
import json
from dataclasses import dataclass
from typing import Any
from lawvm.core.regex_safety import compile_classifier_regex

_WS_RE = compile_classifier_regex(r"\s+", classifier_id="tools.fi_parse_explain.WS_RE", enable_prefilter=False)

@dataclass(frozen=True, slots=True)
class ParseExplainFailure:
    """Typed source/parser failure retained by the one-clause diagnostic."""

    rule_id: str
    detail: str


class ParseExplainSourceError(RuntimeError):
    """Source extraction boundary carrying a typed failure witness."""

    def __init__(self, failure: ParseExplainFailure) -> None:
        self.failure = failure
        super().__init__(f"{failure.rule_id}: {failure.detail}")


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _load_johtolause(sid: str) -> str | None:
    """Fetch the enacting clause text for ``sid`` from the corpus store.

    Mirrors the exact source-fetch idiom used by the census/parse-bench
    harnesses (``read_source`` falling back to ``read_amendment``).
    """
    from farchive import Farchive

    from lawvm.finland.metadata import get_johtolause
    from lawvm.finland.transparent_store import TransparentCorpusStore
    from lawvm.tools.parse_bench import _archive_path

    store = TransparentCorpusStore(Farchive(_archive_path(), readonly=True))
    xb = store.read_source(sid) or store.read_amendment(sid)
    if not xb:
        return None
    try:
        return get_johtolause(xb) or ""
    except Exception as exc:
        raise ParseExplainSourceError(
            ParseExplainFailure(
                rule_id="fi_parse_explain_johtolause_extract_failed",
                detail=f"{type(exc).__name__}: {exc}"[:400],
            )
        ) from exc


def _ops_payload(parsed_ops: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for op in parsed_ops:
        out.append(
            {
                "verb": op.verb,
                "kind": op.kind,
                "part": op.part,
                "chapter": op.chapter,
                "number": op.number,
                "momentti": op.momentti,
                "item": op.item,
                "facet": str(op.facet) if op.facet is not None else None,
                "renumber_dest": op.renumber_dest,
                "raw": op.raw,
            }
        )
    return out


def _collect(sid: str, *, want_ops: bool, want_partial: bool = False) -> dict[str, Any]:
    """Compose the diagnostic record for ``sid`` from the public APIs.

    Returns a JSON-serializable dict. On a missing source / empty clause the
    record carries an ``error`` key and the rest is left absent.
    """
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland.johtolause.totality import predicate

    try:
        raw = _load_johtolause(sid)
    except ParseExplainSourceError as exc:
        return {
            "statute_id": sid,
            "error": str(exc),
            "error_rule_id": exc.failure.rule_id,
            "error_detail": exc.failure.detail,
        }
    if raw is None:
        return {"statute_id": sid, "error": "no source for statute id"}
    johto = _normalize_ws(raw)
    if not johto:
        return {"statute_id": sid, "error": "no johtolause (non-amendment or empty)"}

    record: dict[str, Any] = {"statute_id": sid, "johtolause": johto}

    # (2) grammar owned or declined — the canonical pipeline's own report.
    result = parse_clause(johto, statute_id=sid, retain_provisional_groups=want_partial)
    record["parser_lane"] = result.parser_lane
    record["grammar_decline_evidence"] = (
        result.grammar_decline_evidence.to_detail()
        if result.grammar_decline_evidence is not None
        else None
    )
    record["parse_error"] = result.parse_error
    if want_partial and result.grammar_decline_evidence is not None:
        from lawvm.finland.johtolause.grammar.diff import canonicalize_surface_node

        record["provisional_groups"] = [
            {"verb": group.verb.name.lower(), "nodes": [canonicalize_surface_node(node) for node in group.nodes]}
            for group in result.grammar_decline_evidence.provisional_groups
        ]

    # (3) totality predicate — n_ops + flagged silent-drop candidates.
    flagged, n_ops = predicate(johto)
    record["totality"] = {
        "n_ops": n_ops,
        "flagged_drops": [
            {
                "label": fd.label.label,
                "struct_cat": fd.label.struct_cat,
                "reason": fd.reason,
                "source_text": fd.source_text,
            }
            for fd in flagged
        ],
    }

    # (4) optional parsed op codes.
    if want_ops:
        record["parsed_ops"] = _ops_payload(result.parsed_ops)

    return record


def _print_human(record: dict[str, Any], *, want_ops: bool) -> None:
    sid = record["statute_id"]
    if "error" in record:
        print(f"statute {sid}: {record['error']}")
        return

    print("=" * 72)
    print(f"fi-parse-explain  {sid}")
    print("=" * 72)
    print()
    evidence = record.get("grammar_decline_evidence")
    print("johtolause (normalized):")
    print(f"  {(evidence and evidence.get('parser_text')) or record['johtolause']}")
    print()

    print(f"parser_lane            : {record['parser_lane']}")
    if evidence:
        print(f"grammar_decline_reason : {evidence['reason']}")
        print(f"grammar_decline_source : {evidence['source_snippet']!r}")
        if evidence.get("source_snippet_truncated"):
            print("grammar_decline_source : (bounded to 400 characters)")
        if evidence.get("source_span") is not None:
            print(f"Literal token range (normalized clause): {evidence['source_span']}")
        if evidence.get("annotation_source_span") is not None:
            print(f"Annotation range (normalized clause): {evidence['annotation_source_span']}")
    if record.get("parse_error"):
        print(f"parse_error            : {record['parse_error']}")
    if "provisional_groups" in record:
        print("Provisional syntax recognized before the decline. The unresolved clause may qualify these groups.")
        for group in record["provisional_groups"]:
            print(f"  {group['verb']}")
            for node in group["nodes"]:
                print(f"    {json.dumps(node, ensure_ascii=False)}")
    print()

    tot = record["totality"]
    print(f"totality predicate: n_ops={tot['n_ops']}")
    if tot["flagged_drops"]:
        print(f"  {len(tot['flagged_drops'])} flagged drop(s):")
        for fd in tot["flagged_drops"]:
            print(
                f"    [{fd['struct_cat']}] {fd['label']!r}  "
                f"({fd['reason']})  src={fd['source_text']!r}"
            )
    else:
        print("  no flagged drops")
    print()

    if want_ops:
        ops = record.get("parsed_ops", [])
        print(f"parsed ops ({len(ops)}):")
        for i, op in enumerate(ops, 1):
            facet = f" facet={op['facet']}" if op["facet"] else ""
            dest = f" renumber_dest={op['renumber_dest']!r}" if op["renumber_dest"] else ""
            print(
                f"  [{i}] verb={op['verb']} kind={op['kind']} "
                f"number={op['number']!r} momentti={op['momentti']} "
                f"item={op['item']!r} chapter={op['chapter']!r} "
                f"part={op['part']!r}{facet}{dest}"
            )
        if not ops:
            print("  (none)")


def main(args: argparse.Namespace) -> None:
    want_ops: bool = bool(getattr(args, "ops", False))
    record = _collect(args.sid, want_ops=want_ops, want_partial=bool(getattr(args, "partial", False)))
    if getattr(args, "json", False):
        print(json.dumps(record, indent=2, default=str))
        return
    _print_human(record, want_ops=want_ops)
