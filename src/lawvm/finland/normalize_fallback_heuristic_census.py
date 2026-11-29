"""Count final Finnish operations carrying title recovery or historical clause-guessing provenance.

The census reads the operations actually emitted by production replay, including
partial output before a replay failure. A missing tag describes that observed
output only. The title recovery still runs when the body supplies no operations.
"""

import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Literal, cast

from lawvm.finland.op_provenance import (
    ProvenanceBag,
    _as_serialized_provenance,
    serialized_provenance_bag,
)

JOHTO_FALLBACK_TAG = "extraction_fallback_heuristic"
TITLE_FALLBACK_TAG = "extraction_title_fallback"

#: report order for the heuristic lanes.
HEURISTIC_TAGS: tuple[str, ...] = (JOHTO_FALLBACK_TAG, TITLE_FALLBACK_TAG)

@dataclass(frozen=True)
class HeuristicCensusResult:
    """Outcome of a whole-corpus load-bearing census of the fallback heuristics."""

    #: statutes the production replay was attempted over (the denominator).
    total_scanned: int
    #: tag -> number of statutes with >= 1 final compiled op carrying the tag.
    load_bearing_statutes: dict[str, int]
    #: tag -> total number of final compiled ops carrying the tag.
    load_bearing_ops: dict[str, int]
    #: tag -> sorted sample of statute ids carrying the tag (spot-audit witness).
    sample_sids: dict[str, list[str]] = field(default_factory=dict)


def _scan_one(sid: str) -> tuple[str, dict[str, int]] | None:
    """Replay one statute; return (sid, {tag: n_compiled_ops_with_tag})."""
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import (
        ReplayXmlRequest,
        ReplayXmlSinks,
        call_replay_xml,
    )

    compiled_ops: list[dict[str, object]] = []
    try:
        call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=sid,
                mode=cast(
                    Literal["official_consolidation", "legal_pit"],
                    "official_consolidation",
                ),
                quiet=True,
                build_full_products=True,
            ),
            sinks=ReplayXmlSinks(compiled_ops_out=compiled_ops),
        )
    except (NameError, TypeError, AttributeError):
        # Programming errors are not per-statute data faults — surface them.
        raise
    except Exception:  # lawvm-failloud: per-statute replay data fault is counted+skipped (no compiled ops to census); replay-all tracks crashes separately
        # A data fault still produced whatever compiled ops preceded it; count
        # those (the sink is populated in-place as ops compile).
        pass
    counts: dict[str, int] = {tag: 0 for tag in HEURISTIC_TAGS}
    for row in compiled_ops:
        tags = serialized_provenance_bag(
            _as_serialized_provenance(row.get("provenance")),
            ProvenanceBag.EXTRACTION,
        )
        for tag in HEURISTIC_TAGS:
            if tag in tags:
                counts[tag] += 1
    if not any(counts.values()):
        return None
    return sid, counts


def _enumerate_statute_ids() -> list[str]:
    from lawvm.finland.corpus import enumerate_statute_ids

    return enumerate_statute_ids()


def census_heuristic_load_bearing(
    limit: int = 0,
    *,
    workers: int = 16,
    sample_cap: int = 25,
) -> HeuristicCensusResult:
    """Census the load-bearing output of title recovery and retired clause extraction.

    Runs the production replay over every statute (or the first ``limit`` ids)
    and counts the FINAL compiled ops carrying each heuristic's
    extraction-provenance tag. Requires the canonical Finlex corpus
    (``LAWVM_CANONICAL_DATA_ROOT`` / a populated ``data/finlex.farchive``).
    """
    ids = _enumerate_statute_ids()
    if limit:
        ids = ids[:limit]

    lb_statutes: Counter[str] = Counter()
    lb_ops: Counter[str] = Counter()
    samples: dict[str, list[str]] = {tag: [] for tag in HEURISTIC_TAGS}

    def _consume(res: tuple[str, dict[str, int]] | None) -> None:
        if res is None:
            return
        sid, counts = res
        for tag, n in counts.items():
            if n <= 0:
                continue
            lb_statutes[tag] += 1
            lb_ops[tag] += n
            if len(samples[tag]) < sample_cap:
                samples[tag].append(sid)

    if workers and workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(_scan_one, ids, chunksize=64):
                _consume(res)
    else:
        for sid in ids:
            _consume(_scan_one(sid))

    return HeuristicCensusResult(
        total_scanned=len(ids),
        load_bearing_statutes={tag: lb_statutes.get(tag, 0) for tag in HEURISTIC_TAGS},
        load_bearing_ops={tag: lb_ops.get(tag, 0) for tag in HEURISTIC_TAGS},
        sample_sids={tag: sorted(samples[tag]) for tag in HEURISTIC_TAGS},
    )


def result_to_json(result: HeuristicCensusResult) -> dict:
    """Render the census result as a deterministic, machine-readable dict."""
    return {
        "schema": "fi_normalize_fallback_heuristic_census.v1",
        "total_scanned": result.total_scanned,
        "load_bearing_statutes": {
            tag: result.load_bearing_statutes[tag] for tag in HEURISTIC_TAGS
        },
        "load_bearing_ops": {
            tag: result.load_bearing_ops[tag] for tag in HEURISTIC_TAGS
        },
        "sample_sids": {tag: (result.sample_sids[tag] if tag in result.sample_sids else []) for tag in HEURISTIC_TAGS},
    }


def format_report(result: HeuristicCensusResult) -> str:
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("FI normalize rank-3 fallback-heuristic LOAD-BEARING census (whole corpus)")
    lines.append("=" * 72)
    lines.append(f"  statutes scanned : {result.total_scanned}")
    lines.append("-" * 72)
    for tag in HEURISTIC_TAGS:
        lines.append(
            f"  {tag:<32}: {result.load_bearing_statutes[tag]:6d} statutes  "
            f"{result.load_bearing_ops[tag]:6d} ops"
        )
        sids = (result.sample_sids[tag] if tag in result.sample_sids else [])
        if sids:
            lines.append(f"      sample sids: {', '.join(sids[:10])}")
    lines.append("=" * 72)
    return "\n".join(lines)


def main() -> None:
    import sys

    args = sys.argv[1:]
    emit_json = "--json" in args
    positional = [a for a in args if not a.startswith("-")]
    limit = int(positional[0]) if positional else 0
    result = census_heuristic_load_bearing(limit=limit)
    if emit_json:
        print(json.dumps(result_to_json(result), indent=2, ensure_ascii=False))
    else:
        print(format_report(result))


if __name__ == "__main__":
    main()
