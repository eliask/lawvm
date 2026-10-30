"""lawvm read — the clean L1 analyst reading surface.

``read`` is a thin façade over the existing engines. It does NOT introduce a new
replay or reconstruction kernel:

  - Provision scope (a §-selector given) → replay-L1 via ``provision-state``
    (``lawvm.provision_state.resolve_provision_state``), rendered cleanly by
    default; ``--json`` returns the byte-identical ``lawvm.provision_state.v1``
    pin that MeVM depends on.
  - Statute scope (no selector) → whole-statute replay (the same engine the
    ``replay --as-of --show-text`` command uses).
  - ``--raw`` / ``--raw --temporal-labels`` → selected L0 consolidated snapshot
    prose at the SAME selector (delegates to ``oracle-text``); ``--as-of`` does
    not select a historical raw snapshot.
  - ``--xml`` → drill down to the raw archived source XML at the same selector
    (delegates to ``source-dump``).

The shared ``§a:b.c.d`` selector (``core.selector``) is lowered to the legacy
locator form before being handed to any engine, so the analyst never has to
retype a different grammar across the drill-down ladder.
"""
import json
import sys
from typing import Any

from lawvm.core.selector import to_locator_string

READ_RAW_AS_OF_UNSUPPORTED = "LAWVM_READ_RAW_AS_OF_UNSUPPORTED"
READ_XML_AS_OF_UNSUPPORTED = "LAWVM_READ_XML_AS_OF_UNSUPPORTED"
_READ_EXIT_2_STATUSES = frozenset({
    "invalid_address",
    "invalid_query",
    "unsupported_jurisdiction",
    "ambiguous_address",
})


def _provenance_footer(payload: dict[str, Any]) -> str:
    """One-line provenance footer: eff <date> · src <amendment> · query <type>."""
    version = payload.get("version") or {}
    source = payload.get("source") or {}
    query = payload.get("query") or {}
    eff = version.get("effective") or "—"
    if eff in ("0000-00-00", ""):
        eff = "(base)"
    src = source.get("statute_id") or "(base statute)"
    qt = query.get("query_type") or "in_force"
    state = version.get("content_state") or ""
    bits = [f"eff {eff}", f"src {src}", f"query {qt}"]
    if state and state != "live":
        bits.append(state)
    return "── " + " · ".join(bits)


def _render_provision_human(payload: dict[str, Any]) -> str:
    """Clean human render of a resolved replay-L1 provision-state payload."""
    lines: list[str] = []
    statute = payload.get("statute_id", "")
    query = payload.get("query") or {}
    # Prefer the human-typed selector (e.g. "§3:1") over the lowered locator.
    provision = payload.get("display_selector") or query.get("provision", "")
    as_of = query.get("as_of", "")
    title = payload.get("title", "")

    header = f"{statute} {provision}".rstrip()
    # Caption follows the RETURNED payload query context (not argv). An
    # in-force date claim requires text that was actually selected. A
    # governing caption still follows the returned query, including a refusal.
    status = payload.get("provision_status", "")
    text_payload = payload.get("text") or {}
    rendered_text = text_payload.get("rendered", "") or ""
    text_available = bool(text_payload.get("available", False)) and bool(rendered_text)
    qt = query.get("query_type")
    if as_of and qt == "in_force" and status == "selected" and text_available:
        header += f"  (in force @ {as_of})"
    elif as_of and qt == "governing":
        header += f"  (governing @ {as_of})"
    lines.append(header)
    if title:
        lines.append(f"  {title}")

    if status != "selected":
        # Surface non-resolution honestly rather than printing empty text.
        lines.append("")
        lines.append(f"  [{status}]")
        candidates = payload.get("address_candidates") or []
        if candidates:
            lines.append("  candidate addresses:")
            for c in candidates:
                lines.append(f"    - {c.get('text', '')}")
        return "\n".join(lines)

    rendered = rendered_text
    available = text_available
    lines.append("")
    if available and rendered:
        lines.append(f"  {rendered}")
    elif (payload.get("version") or {}).get("content_state") == "tombstone":
        lines.append("  [tombstone — provision repealed / no live text at this date]")
    else:
        lines.append("  [no text available]")

    lines.append("")
    lines.append("  " + _provenance_footer(payload))
    return "\n".join(lines)


def _resolve_replay_l1(args: Any, locator: str) -> dict[str, Any]:
    from lawvm.provision_state import resolve_provision_state

    return resolve_provision_state(
        statute_id=args.statute_id,
        jurisdiction=getattr(args, "jurisdiction", "fi"),
        provision=locator,
        as_of=_require_explicit_as_of(args),
        query_type=getattr(args, "query_type", "in_force"),
        territory=getattr(args, "territory", None),
        include_ir=getattr(args, "include_ir", False),
        status_stream=sys.stderr,
    )


def _provision_state_exits_2(payload: dict[str, Any]) -> bool:
    return payload.get("provision_status") in _READ_EXIT_2_STATUSES


def _require_explicit_as_of(args: Any) -> str:
    """Return the caller-supplied PIT date. Never substitute the wall clock."""

    from lawvm.tools.reconcile import canonical_calendar_as_of

    raw = getattr(args, "as_of", None)
    try:
        return canonical_calendar_as_of(raw, owner="read")
    except ValueError as exc:
        message = str(exc)
        if message.startswith("LAWVM_AS_OF_REQUIRED"):
            print(
                "ERROR: LAWVM_AS_OF_REQUIRED: read requires --as-of; "
                "the wall-clock date is not a legal point in time.",
                file=sys.stderr,
            )
        else:
            shown = raw if isinstance(raw, str) else str(raw or "")
            print(
                f"ERROR: LAWVM_AS_OF_INVALID: read --as-of {shown!r} "
                "is not a calendar date; the wall-clock date is not a substitute.",
                file=sys.stderr,
            )
        raise SystemExit(2) from None


def _read_jurisdiction(args: Any) -> str:
    return str(getattr(args, "jurisdiction", "fi") or "fi")


def _reject_non_finland_read(args: Any) -> None:
    jurisdiction = _read_jurisdiction(args)
    if jurisdiction == "fi":
        return
    print(
        "ERROR: LAWVM_READ_JURISDICTION_UNSUPPORTED: "
        f"lawvm read replays Finland only; refusing -j {jurisdiction} before replay.",
        file=sys.stderr,
    )
    raise SystemExit(2)


# source_dump.main implements Finland and the UK archive. Every other
# jurisdiction falls through to the Finland corpus; refuse those first.
_READ_XML_SOURCE_DUMP_JURISDICTIONS = frozenset({"fi", "uk"})


def _reject_unimplemented_read_xml(args: Any) -> None:
    jurisdiction = _read_jurisdiction(args)
    if jurisdiction in _READ_XML_SOURCE_DUMP_JURISDICTIONS:
        return
    print(
        "ERROR: LAWVM_READ_XML_JURISDICTION_UNSUPPORTED: "
        f"lawvm read --xml has no source dump for -j {jurisdiction}.",
        file=sys.stderr,
    )
    raise SystemExit(2)


def _emit_invalid_provision_state_diagnostic(payload: dict[str, Any]) -> None:
    from lawvm.provision_state_response import _emit_cli_diagnostic

    _emit_cli_diagnostic(payload, stream=sys.stderr)


def _run_raw(args: Any, selector: str) -> None:
    """Drill down to L0 consolidated prose (oracle-text) at the same selector."""
    from lawvm.tools.oracle_text import build_oracle_text_bundle, _format_text

    # oracle-text takes the legacy section_filter (eId or chapter:/section:).
    section_filter = to_locator_string(selector) if selector else ""
    bundle = build_oracle_text_bundle(
        args.statute_id,
        section_filter=section_filter,
        at_amendment=getattr(args, "at_amendment", "") or "",
        show_subsections=getattr(args, "subsections", False),
        temporal_labels=getattr(args, "temporal_labels", False),
    )
    if getattr(args, "json", False):
        print(json.dumps(bundle, ensure_ascii=False, indent=2, default=str))
    else:
        print(_format_text(bundle))


def _warn_raw_as_of_unsupported(args: Any) -> None:
    """Report that raw snapshot mode has no date-based source selector."""

    as_of = getattr(args, "as_of", None)
    if not as_of:
        return
    print(
        f"WARNING: {READ_RAW_AS_OF_UNSUPPORTED}: --as-of {as_of} is ignored in "
        "--raw mode and does not select a date-specific source; raw mode displays the selected "
        "oracle snapshot. Remove --raw to query replay point-in-time text, or "
        "use oracle-text --at-amendment ID to select an explicit raw version.",
        file=sys.stderr,
    )


def _warn_xml_as_of_unsupported(args: Any) -> None:
    """Report that xml source mode has no date-based source selector."""

    as_of = getattr(args, "as_of", None)
    if not as_of:
        return
    print(
        f"WARNING: {READ_XML_AS_OF_UNSUPPORTED}: --as-of {as_of} is ignored in "
        "--xml mode and does not select a date-specific source; xml mode displays "
        "the archived source XML. Remove --xml to query replay point-in-time text, "
        "or use oracle-text --at-amendment ID to select an explicit raw version.",
        file=sys.stderr,
    )


def _run_xml(args: Any, selector: str) -> None:
    """Drill down to the raw archived source XML (source-dump) at the same selector."""
    _warn_xml_as_of_unsupported(args)
    from lawvm.tools.source_dump import main as source_dump_main

    # source-dump consumes args.address (a locator) + args.statute_id + args.json.
    address = to_locator_string(selector) if selector else None
    # Build a shim args object carrying exactly what source-dump reads.
    shim = _Shim(
        statute_id=args.statute_id,
        address=address,
        json=getattr(args, "json", False),
        jurisdiction=getattr(args, "jurisdiction", "fi"),
        db=getattr(args, "db", None),
    )
    source_dump_main(shim)


def _statute_scope_rows(
    timelines: Any,
    *,
    as_of: str,
    query_type: str,
) -> list[tuple[str, str, str | None]]:
    """Select statute-scope rows. None text is a masked repeal placeholder.

    A version with ``content is None`` is omitted. That absence is not printed
    as a row. A repeal placeholder is kept, but its ``num`` text is not.
    """

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.timeline_selection import (
        content_is_repeal_placeholder,
        select_active_version_ex,
    )

    rows: list[tuple[str, str, str | None]] = []
    for addr, timeline in timelines.items():
        sel = select_active_version_ex(timeline, as_of=as_of, query_type=query_type)
        ver = sel.version
        if ver is None or ver.content is None:
            continue
        if content_is_repeal_placeholder(ver.content):
            rows.append((str(addr), ver.effective or "", None))
            continue
        rows.append((str(addr), ver.effective or "", irnode_to_text(ver.content)))
    return rows


def _run_statute_scope(args: Any) -> None:
    """No selector → whole-statute replay (== replay --as-of --show-text)."""
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, call_replay_xml

    as_of = _require_explicit_as_of(args)
    query_type = getattr(args, "query_type", "in_force") or "in_force"
    result = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id=args.statute_id,
            mode="legal_pit",
            as_of=as_of,
            quiet=True,
        ),
    )
    rows = _statute_scope_rows(result.timelines, as_of=as_of, query_type=query_type)
    live_text = any(text for _addr, _eff, text in rows)

    if getattr(args, "json", False):
        sections: list[dict[str, Any]] = []
        for addr, eff, text in rows:
            if text is None:
                sections.append(
                    {
                        "address": addr,
                        "effective": eff,
                        "text": "",
                        "content_state": "tombstone",
                    }
                )
            else:
                sections.append(
                    {
                        "address": addr,
                        "effective": eff,
                        "text": text,
                    }
                )
        print(json.dumps(
            {
                "statute_id": args.statute_id,
                "title": result.title,
                "as_of": as_of,
                "query_type": query_type,
                "sections": sections,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ))
        return

    header = f"{args.statute_id} — {result.title}"
    if live_text and query_type == "in_force":
        header += f"  (in force @ {as_of})"
    elif live_text and query_type == "governing":
        header += f"  (governing @ {as_of})"
    print(header)
    print()
    for addr, eff, text in rows:
        print(f"§ {addr}   (eff {eff or '—'})")
        if text is None:
            print("  [tombstone — repeal placeholder; num text withheld]")
        else:
            print(f"  {text}")
        print()


class _Shim:
    """Minimal attribute carrier for delegating to engines that read args.*"""

    def __init__(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)

    def __getattr__(self, name: str) -> Any:  # default for unread attrs
        return None


def main(args: Any) -> None:
    selector = getattr(args, "selector", "") or ""

    # Drill-down modes route the SAME selector into L0 engines.
    # Reject a jurisdiction the engine does not implement before it can
    # open the Finland corpus or the Finland oracle bundle.
    if getattr(args, "xml", False):
        _reject_unimplemented_read_xml(args)
        _run_xml(args, selector)
        return
    if getattr(args, "raw", False):
        _reject_non_finland_read(args)
        _warn_raw_as_of_unsupported(args)
        _run_raw(args, selector)
        return

    _reject_non_finland_read(args)

    # No selector → whole-statute replay scope.
    if not selector:
        _run_statute_scope(args)
        return

    # Provision scope → replay-L1 via provision-state.
    locator = to_locator_string(selector)
    payload = _resolve_replay_l1(args, locator)
    invalid = _provision_state_exits_2(payload)
    if invalid:
        _emit_invalid_provision_state_diagnostic(payload)
    if getattr(args, "json", False):
        # Byte-identical to provision-state --json (the MeVM contract).
        # NOTE: display_selector is NOT injected here — JSON stays the pin.
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
        if invalid:
            raise SystemExit(2)
        return
    # Human render only: carry the typed selector for the header, without
    # touching the JSON pin shape.
    payload_for_render = dict(payload)
    payload_for_render["display_selector"] = selector
    print(_render_provision_human(payload_for_render))
    if invalid:
        raise SystemExit(2)
