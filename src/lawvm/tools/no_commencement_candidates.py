"""Compatibility shim — canonical owner is :mod:`lawvm.norway.commencement_candidates`."""

import argparse
import json
from pathlib import Path

from lawvm.norway.commencement_candidates import build_no_commencement_candidate_report

__all__ = ["build_no_commencement_candidate_report"]


def main(args):  # noqa: ANN001
    from lawvm.norway.commencement import build_no_commencement_candidate_artifact

    data_dir_arg = getattr(args, "data_dir", None)
    data_dir = Path(data_dir_arg) if data_dir_arg else None
    index_arg = getattr(args, "index", None)
    index_path = Path(index_arg) if index_arg else None
    report = build_no_commencement_candidate_report(
        source_id=args.source_id,
        data_dir=data_dir,
        index_path=index_path,
        limit=int(getattr(args, "limit", 20) or 20),
        direct_only=bool(getattr(args, "direct_only", False)),
    )

    output_arg = getattr(args, "output", None)
    if output_arg:
        artifact = build_no_commencement_candidate_artifact(
            report, data_dir=data_dir, index_path=index_path
        )
        Path(output_arg).write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    print()
    print("=== Norway Commencement Candidates ===")
    print(f"  source id           : {report['source_id']}")
    if report["source_title"]:
        print(f"  title               : {report['source_title']}")
    print(f"  effective status    : {report['source_effective_status']}")
    print(f"  raw date in force   : {report['source_raw_date_in_force']}")
    print(f"  direct only         : {'yes' if report['direct_only'] else 'no'}")
    print(f"  candidates          : {report['candidate_count']}")
    print(f"  local candidates    : {report.get('local_candidate_count', 0)}")
    print(f"  statsrad evidence   : {report.get('statsrad_candidate_count', 0)}")
    if report.get("statsrad_event_artifact_diagnostic_count"):
        print(
            f"  statsrad diagnostics: {report['statsrad_event_artifact_diagnostic_count']}"
        )
    if report.get("local_candidates"):
        print("  local candidates:")
        for item in report["local_candidates"]:
            marker = "yes" if item["commencement_marker"] else "no"
            direct = "yes" if item["direct_match"] else "no"
            print(
                f"  {item['source_id']} | score={item['score']} | direct={direct} | commencement={marker}"
                f" | {item['title'] or '(untitled)'}"
            )
            for match in item["matches"]:
                print(f"    [{match['kind']}] {match['needle']}")
                print(f"      {match['excerpt']}")
    if report.get("statsrad_candidates"):
        print("  statsrad evidence:")
        for item in report["statsrad_candidates"]:
            marker = "yes" if item["commencement_marker"] else "no"
            direct = "yes" if item["direct_match"] else "no"
            print(
                f"  {item['source_id']} | score={item['score']} | direct={direct} | commencement={marker}"
                f" | {item['title'] or '(untitled)'}"
            )
            for match in item["matches"]:
                print(f"    [{match['kind']}] {match['needle']}")
                print(f"      {match['excerpt']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Find likely Norway force-setting source candidates."
    )
    parser.add_argument("source_id")
    parser.add_argument("--data-dir")
    parser.add_argument("--index")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--direct-only", action="store_true")
    parser.add_argument(
        "--output",
        metavar="FILE",
        help="write a serialized commencement candidate artifact",
    )
    parser.add_argument("--json", action="store_true")
    main(parser.parse_args())
