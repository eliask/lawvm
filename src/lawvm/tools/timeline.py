"""lawvm timeline — Finnish temporal versioning query tool (Phase 7).

Builds ProvisionTimelines from Finnish statute replay and supports:
  - Summary: provision count, amendment count, operation stats
  - List: all addressable provisions with version counts
  - Lineage: complete version history of one provision
  - PIT materialization: reconstruct statute text at a past date
  - Export: dump all timelines as JSON for external use

Usage:
    lawvm timeline 2009/953
    lawvm timeline 2009/953 --list
    lawvm timeline 2009/953 --provision section:4
    lawvm timeline 2009/953 --provision chapter:1/section:4
    lawvm timeline 2009/953 --as-of 2015-06-01
    lawvm timeline 2009/953 --export timelines.json
"""
import asyncio
import json
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineRequiredEffectInfluenceAccount

def main(args) -> None:
    asyncio.run(_main(args))


async def _main(args) -> None:
    from lawvm.core.ir import IRStatute
    from lawvm.core.timeline import materialize_pit_ex
    from lawvm.core.ir_helpers import irnode_to_text as _irnode_to_text
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml

    jurisdiction = str(getattr(args, "jurisdiction", "fi") or "fi")
    if jurisdiction != "fi":
        print(
            "ERROR: LAWVM_TIMELINE_JURISDICTION_UNSUPPORTED: "
            f"lawvm timeline replays Finland only; refusing -j {jurisdiction} before replay.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    sid = args.statute_id
    print(f"Replaying {sid}...", file=sys.stderr)

    lo_ops_out: list = []
    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(parent_id=sid, quiet=True),
        sinks=ReplayXmlSinks(lo_ops_out=lo_ops_out),
    )
    timelines = master.timelines
    base_ir = IRStatute(statute_id=sid, title=master.title, body=master.ctx.base_ir)

    query_type = getattr(args, "query_type", "governing") or "governing"

    if args.list:
        _cmd_list(timelines)
    elif args.provision:
        _cmd_provision(timelines, args.provision)
    elif args.as_of:
        _cmd_as_of(
            timelines,
            args.as_of,
            base_ir,
            _irnode_to_text,
            materialize_pit_ex,
            query_type,
            admission_context=master.products.absence_admission_context,
            required_effect_influence_account=(
                master.products.required_effect_influence_account
            ),
        )
    elif args.export:
        _cmd_export(timelines, args.export)
    else:
        _cmd_summary(timelines, lo_ops_out, sid, master.title)


def _addr_str(path: tuple[tuple[str, str], ...]) -> str:
    return "/".join(f"{k}:{v}" for k, v in path)


def _cmd_summary(timelines, lo_ops, sid: str, title: str) -> None:
    n_provisions = len(timelines)
    amended = sum(1 for tl in timelines.values() if len(tl.versions) > 1)
    n_ops = len(lo_ops)
    with_payload = sum(1 for lo in lo_ops if lo.payload is not None)
    actions: dict[str, int] = {}
    for lo in lo_ops:
        actions[lo.action] = actions.get(lo.action, 0) + 1

    print(f"Statute   : {sid}")
    if title:
        print(f"Title     : {title[:80]}")
    print(f"Provisions: {n_provisions}  (amended: {amended})")
    print(f"Operations: {n_ops}  (with payload: {with_payload})")
    for action, count in sorted(actions.items()):
        print(f"  {action}: {count}")


def _cmd_list(timelines) -> None:
    rows = []
    for addr, tl in timelines.items():
        rows.append((_addr_str(addr.path), len(tl.versions)))
    rows.sort(key=lambda r: r[0])
    for path_str, n_versions in rows:
        version_tag = f"({n_versions}v)" if n_versions > 1 else ""
        print(f"{path_str:<50} {version_tag}")


def _cmd_provision(timelines, addr_str: str) -> None:
    from lawvm.core.ir import (
        CommittedContributionWriteOrigin,
        ProvisionWriteOrigin,
        version_source_grouping_key,
    )
    from lawvm.provision_state_response import resolve_address

    resolution = resolve_address(timelines, addr_str)
    if (
        resolution.resolution_status != "resolved"
        or resolution.address is None
        or resolution.timeline is None
    ):
        print(
            "ERROR: LAWVM_TIMELINE_PROVISION_UNRESOLVED: "
            f"{addr_str} ({resolution.resolution_status})",
            file=sys.stderr,
        )
        shown = resolution.candidates or resolution.suggestions
        if shown:
            print("candidates:", file=sys.stderr)
            for candidate in shown:
                print(f"  - {candidate}", file=sys.stderr)
        else:
            print("candidates: (none)", file=sys.stderr)
        raise SystemExit(2)

    addr = resolution.address
    tl = resolution.timeline
    full_addr = _addr_str(addr.path)
    print(f"Lineage of {full_addr}  ({len(tl.versions)} version(s))")
    for v in tl.versions:
        if v.content is None:
            origin = v.replay_origin
            if type(origin) is CommittedContributionWriteOrigin:
                # Factual row only: raw None content plus the typed origin
                # species. Not an absence authorization, repeal, vacancy,
                # or operative deletion; provenance rides the suffix below.
                content_info = "NO CONTENT (committed contribution origin)"
            elif origin is None or (
                type(origin) is ProvisionWriteOrigin and not origin.op_id
            ):
                content_info = "ABSENCE (unowned; not a repeal)"
            elif (
                type(origin) is ProvisionWriteOrigin
                and origin.action.value == "repeal"
            ):
                content_info = "TOMBSTONE (repeal)"
            elif (
                type(origin) is ProvisionWriteOrigin
                and origin.action.value == "renumber"
            ):
                content_info = "VACANCY (renumber; not a repeal)"
            elif type(origin) is ProvisionWriteOrigin:
                content_info = f"ABSENCE ({origin.action.value}; not a repeal)"
            else:
                raise TypeError(
                    "timeline lineage origin must be exactly "
                    "ProvisionWriteOrigin, CommittedContributionWriteOrigin, "
                    f"or None, got {type(origin).__name__}"
                )
        else:
            child_count = len(v.content.children)
            content_info = f"{v.content.kind} ({child_count} children)"
        if v.source is not None:
            source_str = f"  [{v.source.statute_id}]"
        elif type(v.replay_origin) is CommittedContributionWriteOrigin:
            # Retained provenance, not a locator: the canonical grouping work
            # for a sourceless contribution version. Never an OperationSource.
            source_str = (
                f"  [source-grouping work {version_source_grouping_key(v)}]"
            )
        else:
            source_str = ""
        print(f"  {v.effective or '0000-00-00'}  {content_info}{source_str}")


def _cmd_as_of(
    timelines,
    date: str,
    base_ir,
    _irnode_to_text,
    materialize_pit_ex,
    query_type: str = "governing",
    *,
    admission_context=None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None,
) -> None:
    result = materialize_pit_ex(
        timelines,
        as_of=date,
        base=base_ir,
        query_type=query_type,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    if result.materialization_status != "materialized":
        print(
            "timeline materialization withheld: "
            f"{result.materialization_status}",
            file=sys.stderr,
        )
        for issue in result.issues:
            print(f"  {issue.kind}: {issue.message}", file=sys.stderr)
        raise SystemExit(2)
    text = _irnode_to_text(result.statute.body)
    qt_note = f" [{query_type}]" if query_type != "governing" else ""
    print(f"=== {result.statute.statute_id} at {date}{qt_note} ===")
    print(text)


def _cmd_export(timelines, path: str) -> None:
    data: dict = {}
    for addr, tl in timelines.items():
        key = _addr_str(addr.path)
        data[key] = [
            {
                "effective": v.effective,
                "enacted": v.enacted,
                "source": v.source.statute_id if v.source else None,
                "content": v.content.to_dict() if v.content else None,
            }
            for v in tl.versions
        ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Exported {len(data)} timelines → {path}")
