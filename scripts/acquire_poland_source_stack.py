#!/usr/bin/env python3
"""Acquire explicit Polish non-ELI source-stack evidence into Farchive.

The ELI crawler discovers its own request graph.  The other Poland lanes have
different publication and mutability contracts, so this command accepts only
typed planner output or an explicit request manifest.  It never derives a
PPIoP, RPL, ISAP, or EU URL from an act identifier and never promotes fetched
bytes to replay authority.

Examples::

    uv run python scripts/acquire_poland_source_stack.py \
      --archive data/poland.farchive --account-id sejm-term10-20260812 \
      --sejm-term 10 --workers 2 --min-interval 0.5 --pretty

    uv run python scripts/acquire_poland_source_stack.py \
      --archive data/poland.farchive --account-id stack-manifest-20260812 \
      --request-file .tmp/poland-source-stack-requests.json --pretty

The request-manifest form is the escape hatch for witnessed external locators
and is intentionally a local JSON boundary; every row is rebuilt as a
``PLSourceStackRequest`` before transport starts.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.acquisition import (
    POLAND_DEFAULT_ARCHIVE,
    POLAND_DEFAULT_MIN_INTERVAL_SECONDS,
    POLAND_DEFAULT_RETRIES,
    POLAND_DEFAULT_TIMEOUT_SECONDS,
    POLAND_DEFAULT_WORKERS,
)
from lawvm.poland.source_stack import (
    PLSourceStackLane,
    PLSourceStackRequest,
    PLSourceStackRequestKind,
    PLSejmPrintRef,
    build_poland_eu_relation_request,
    build_poland_isap_request,
    build_poland_ppiop_tk_request,
    build_poland_rpl_request,
    build_poland_sejm_print_requests,
    build_poland_sejm_term_page_requests,
)
from lawvm.poland.source_stack_acquisition import (
    POLAND_SOURCE_STACK_USER_AGENT,
    PLPolandSourceStackAcquirer,
    PLSourceStackAcquisitionConfig,
)


def _required_text(value: object, *, option: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"{option} requires a non-empty string")
    return value.strip()


def _assignment(value: str, *, option: str) -> tuple[str, str]:
    left, separator, right = value.partition("=")
    if not separator or not left.strip() or not right.strip():
        raise SystemExit(f"{option} expects NAME=LOCATOR")
    return left.strip(), right.strip()


def _print_ref(value: str, *, option: str) -> PLSejmPrintRef:
    term_text, separator, number_text = value.partition("/")
    if not separator or not term_text.isdigit() or not number_text.strip():
        raise SystemExit(f"{option} expects TERM/NUMBER, for example 10/383-001")
    try:
        term = int(term_text)
        number = number_text.strip()
        reference = PLSejmPrintRef(term=term, number=number)
    except ValueError as exc:
        raise SystemExit(f"{option} has an invalid term-local print identity: {exc}") from exc
    return reference


def _request_from_mapping(row: Mapping[str, object], *, index: int) -> PLSourceStackRequest:
    """Rebuild one request from a generated manifest row."""

    path = f"--request-file row {index}"
    try:
        lane = PLSourceStackLane(_required_text(row.get("lane"), option=f"{path}.lane"))
        kind = PLSourceStackRequestKind(
            _required_text(row.get("kind"), option=f"{path}.kind")
        )
        request_id = _required_text(row.get("request_id"), option=f"{path}.request_id")
        locator = _required_text(row.get("locator"), option=f"{path}.locator")
        source_id = _required_text(row.get("source_id"), option=f"{path}.source_id")
        media_type = _required_text(row.get("media_type"), option=f"{path}.media_type")
        required = row.get("required")
        if not isinstance(required, bool):
            raise SystemExit(f"{path}.required must be a JSON boolean")
        authority_status = _required_text(
            row.get("authority_status"), option=f"{path}.authority_status"
        )
        if row.get("replay_authorized") not in (None, False):
            raise SystemExit(
                f"{path}.replay_authorized must be absent or false; "
                "source-stack manifests cannot grant replay authority"
            )
        return PLSourceStackRequest(
            lane=lane,
            kind=kind,
            request_id=request_id,
            locator=locator,
            source_id=source_id,
            media_type=media_type,
            required=required,
            authority_status=authority_status,
        )
    except ValueError as exc:
        raise SystemExit(f"{path} is not a valid source-stack request: {exc}") from exc


def _load_request_file(path: Path) -> tuple[PLSourceStackRequest, ...]:
    try:
        decoded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"cannot read --request-file {path}: {exc}") from exc
    rows: object = decoded
    if isinstance(decoded, Mapping):
        rows = decoded.get("requests")
    if not isinstance(rows, list):
        raise SystemExit("--request-file must contain a JSON array or an object with a requests array")
    requests: list[PLSourceStackRequest] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise SystemExit(f"--request-file row {index} must be a JSON object")
        requests.append(
            _request_from_mapping(cast(Mapping[str, object], row), index=index)
        )
    return tuple(requests)


def _merge_requests(*groups: Iterable[PLSourceStackRequest]) -> tuple[PLSourceStackRequest, ...]:
    by_id: dict[str, PLSourceStackRequest] = {}
    for group in groups:
        for request in group:
            previous = by_id.get(request.request_id)
            if previous is not None and previous != request:
                raise SystemExit(
                    "conflicting source-stack request definitions for "
                    f"{request.request_id!r}"
                )
            by_id[request.request_id] = request
    return tuple(by_id[key] for key in sorted(by_id))


def _default_account_id() -> str:
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return f"source-stack-{stamp.replace(':', '').replace('-', '')}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--account-id", default=None)
    parser.add_argument(
        "--request-file",
        type=Path,
        action="append",
        default=[],
        help="JSON request array (or object with requests); repeatable",
    )
    parser.add_argument("--sejm-term", type=int, action="append", default=[])
    parser.add_argument(
        "--sejm-term-page",
        action="append",
        default=[],
        metavar="TERM/OFFSET/LIMIT",
        help="explicit paginated term indexes; repeatable",
    )
    parser.add_argument(
        "--sejm-page-limit",
        type=int,
        default=5000,
        help="limit for the initial page planned by --sejm-term (default: 5000)",
    )
    parser.add_argument(
        "--sejm-print",
        action="append",
        default=[],
        metavar="TERM/NUMBER",
        help="term-local Sejm print; repeatable",
    )
    parser.add_argument(
        "--attachment",
        action="append",
        default=[],
        metavar="TERM/NUMBER=FILE",
        help="attachment to fetch for a Sejm print; repeatable",
    )
    parser.add_argument(
        "--isap",
        action="append",
        default=[],
        metavar="PUBLICATION=LOCATOR",
        help="explicit ISAP unified-text locator; repeatable",
    )
    parser.add_argument(
        "--ppiop-tk",
        action="append",
        default=[],
        metavar="SOURCE_ID=LOCATOR",
        help="explicit PPIoP/TK locator; repeatable",
    )
    parser.add_argument(
        "--rpl",
        action="append",
        default=[],
        metavar="SOURCE_ID=LOCATOR",
        help="explicit RPL document locator; repeatable",
    )
    parser.add_argument(
        "--eu-relation",
        action="append",
        default=[],
        metavar="SOURCE_ID=LOCATOR",
        help="explicit EU-relation evidence locator; repeatable",
    )
    parser.add_argument("--workers", type=int, default=POLAND_DEFAULT_WORKERS)
    parser.add_argument("--min-interval", type=float, default=POLAND_DEFAULT_MIN_INTERVAL_SECONDS)
    parser.add_argument("--retries", type=int, default=POLAND_DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=POLAND_DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--user-agent", default=POLAND_SOURCE_STACK_USER_AGENT)
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    return parser


def _planned_requests(args: argparse.Namespace) -> tuple[PLSourceStackRequest, ...]:
    groups: list[Iterable[PLSourceStackRequest]] = [
        _load_request_file(path) for path in args.request_file
    ]
    for term in args.sejm_term:
        try:
            groups.append(
                build_poland_sejm_term_page_requests(
                    term,
                    offset=0,
                    limit=args.sejm_page_limit,
                )
            )
        except ValueError as exc:
            raise SystemExit(f"--sejm-term is invalid: {exc}") from exc
    for raw in args.sejm_term_page:
        parts = raw.split("/")
        if len(parts) != 3 or any(not part.isdigit() for part in parts):
            raise SystemExit("--sejm-term-page expects TERM/OFFSET/LIMIT")
        term, offset, limit = (int(part) for part in parts)
        try:
            groups.append(
                build_poland_sejm_term_page_requests(
                    term,
                    offset=offset,
                    limit=limit,
                )
            )
        except ValueError as exc:
            raise SystemExit(f"--sejm-term-page is invalid: {exc}") from exc

    attachment_names: dict[str, list[str]] = {}
    print_refs: dict[str, PLSejmPrintRef] = {}
    for raw in args.sejm_print:
        reference = _print_ref(raw, option="--sejm-print")
        print_refs[reference.identity_key] = reference
    for raw in args.attachment:
        identity_text, file_name = _assignment(raw, option="--attachment")
        reference = _print_ref(identity_text, option="--attachment")
        print_refs[reference.identity_key] = reference
        attachment_names.setdefault(reference.identity_key, []).append(file_name)
    for identity_key in sorted(print_refs):
        groups.append(
            build_poland_sejm_print_requests(
                print_refs[identity_key],
                attachment_file_names=tuple(sorted(set(attachment_names.get(identity_key, ())))),
            )
        )

    groups.append(
        build_poland_isap_request(publication_id=publication_id, locator=locator)
        for raw in args.isap
        for publication_id, locator in (_assignment(raw, option="--isap"),)
    )
    groups.append(
        build_poland_ppiop_tk_request(source_id=source_id, locator=locator)
        for raw in args.ppiop_tk
        for source_id, locator in (_assignment(raw, option="--ppiop-tk"),)
    )
    groups.append(
        build_poland_rpl_request(source_id=source_id, locator=locator)
        for raw in args.rpl
        for source_id, locator in (_assignment(raw, option="--rpl"),)
    )
    groups.append(
        build_poland_eu_relation_request(source_id=source_id, locator=locator)
        for raw in args.eu_relation
        for source_id, locator in (_assignment(raw, option="--eu-relation"),)
    )
    requests = _merge_requests(*groups)
    if not requests:
        raise SystemExit(
            "no source-stack requests were specified; use --request-file or an explicit lane option"
        )
    return requests


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    requests = _planned_requests(args)
    config = PLSourceStackAcquisitionConfig(
        workers=args.workers,
        min_interval_seconds=args.min_interval,
        retries=args.retries,
        timeout_seconds=args.timeout,
        user_agent=args.user_agent,
        force_refresh=args.force_refresh,
    )
    report = PLPolandSourceStackAcquirer(args.archive, config=config).acquire(
        requests,
        account_id=args.account_id or _default_account_id(),
    )
    print(
        json.dumps(
            report.to_jsonable(),
            ensure_ascii=False,
            sort_keys=True,
            indent=2 if args.pretty else None,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
