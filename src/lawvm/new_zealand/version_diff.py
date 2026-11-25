"""Version-to-version structural diffs for archived NZ XML.

This is an oracle/witness comparison layer, not amendment replay. It compares
two parsed consolidated XML versions and reports which source paths were added,
removed, changed, or left unmatched when available source identity does not
establish a pair. Later replay work can use this to approximate effect
frontiers before lowering amendment Acts.
"""

import json
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import Any
from collections.abc import Mapping

from lawvm.core.source_version_window import (
    iso_date_prefix,
    select_source_version_change_window,
    select_source_version_date_window,
)
from lawvm.new_zealand.acquisition import open_farchive
from lawvm.new_zealand.agreement import NZSourceNodeCorrespondence, correspond_nz_source_documents
from lawvm.new_zealand.dependencies import latest_xml_locator_for_work
from lawvm.new_zealand.source_tree import (
    NZSourceDocument,
    NZSourceNode,
    parse_nz_archived_diff_source,
)

@dataclass(frozen=True)
class NZNodeChange:
    path: tuple[str, ...]
    change_type: str
    before_xml_id: str = ""
    after_xml_id: str = ""
    before_heading: str = ""
    after_heading: str = ""

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "path": list(self.path),
            "change_type": self.change_type,
            "before_xml_id": self.before_xml_id,
            "after_xml_id": self.after_xml_id,
            "before_heading": self.before_heading,
            "after_heading": self.after_heading,
        }


@dataclass(frozen=True)
class NZArchivedVersion:
    """One archived consolidated XML witness for a NZ work.

    ``version_date`` is a publication/version suffix from the API ``version_id``.
    It is not an effective-date or commencement claim.
    """

    version_id: str
    xml_locator: str
    version_date: str = ""

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "version_id": self.version_id,
            "xml_locator": self.xml_locator,
            "version_date": self.version_date,
        }


@dataclass(frozen=True)
class NZArchivedVersionDateWindow:
    work_id: str
    requested_version_date: str
    on_or_before: NZArchivedVersion | None
    on_or_after: NZArchivedVersion | None
    rule_id: str = "nz_archived_xml_version_date_window_source_only"
    truth_claim: str = "source_version_date_window_not_effective_date"
    replay_claims: bool = False

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "requested_version_date": self.requested_version_date,
            "rule_id": self.rule_id,
            "truth_claim": self.truth_claim,
            "replay_claims": self.replay_claims,
            "on_or_before": self.on_or_before.to_jsonable() if self.on_or_before else None,
            "on_or_after": self.on_or_after.to_jsonable() if self.on_or_after else None,
        }


@dataclass(frozen=True)
class NZArchivedVersionChangeWindow:
    work_id: str
    requested_version_date: str
    before: NZArchivedVersion | None
    on_or_after: NZArchivedVersion | None
    rule_id: str = "nz_archived_xml_version_change_window_source_only"
    truth_claim: str = "source_change_window_not_effective_date"
    replay_claims: bool = False

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "requested_version_date": self.requested_version_date,
            "rule_id": self.rule_id,
            "truth_claim": self.truth_claim,
            "replay_claims": self.replay_claims,
            "before": self.before.to_jsonable() if self.before else None,
            "on_or_after": self.on_or_after.to_jsonable() if self.on_or_after else None,
        }


@dataclass(frozen=True)
class NZVersionDiff:
    before_version_id: str
    after_version_id: str
    before_xml_locator: str
    after_xml_locator: str
    changes: tuple[NZNodeChange, ...]
    # Identity-pair order conflict. Separate from known content changes.
    order_inverted: bool = False
    # False when a duplicate path still has an unmatched population on both sides.
    correspondence_complete: bool = True

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for change in self.changes:
            counts[change.change_type] = counts.get(change.change_type, 0) + 1
        payload: dict[str, Any] = {
            "before_version_id": self.before_version_id,
            "after_version_id": self.after_version_id,
            "before_xml_locator": self.before_xml_locator,
            "after_xml_locator": self.after_xml_locator,
            "changes": len(self.changes),
            "change_counts": counts,
        }
        # Defaults stay omitted so a complete, order-preserving diff keeps its
        # existing evidence bytes. A caller must not treat a missing key as a
        # reason to ignore the fields on the diff object.
        if self.order_inverted:
            payload["order_inverted"] = True
        if not self.correspondence_complete:
            payload["correspondence_complete"] = False
        return payload

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "changes": [change.to_jsonable() for change in self.changes],
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _NZVersionDiffProjection:
    diff: NZVersionDiff
    # Links terminal rows to their own source occurrence, not to the other capture.
    ambiguous_by_row: Mapping[int, NZSourceNodeCorrespondence]


def diff_source_documents(
    before: NZSourceDocument,
    after: NZSourceDocument,
) -> NZVersionDiff:
    return _project_source_diff(before, after, correspond_nz_source_documents(before, after)).diff


def _project_source_diff(
    before: NZSourceDocument,
    after: NZSourceDocument,
    correspondences: tuple[NZSourceNodeCorrespondence, ...],
) -> _NZVersionDiffProjection:
    changes: list[NZNodeChange] = []
    ambiguous_by_row: dict[int, NZSourceNodeCorrespondence] = {}
    for correspondence in correspondences:
        change = _diff_change(correspondence)
        if change is not None:
            if correspondence.pairing == "ambiguous":
                ambiguous_by_row[len(changes)] = correspondence
            changes.append(change)
    return _NZVersionDiffProjection(
        diff=NZVersionDiff(
            before_version_id=before.version_id,
            after_version_id=after.version_id,
            before_xml_locator=before.xml_locator,
            after_xml_locator=after.xml_locator,
            changes=tuple(changes),
            order_inverted=any(item.order_inverted for item in correspondences),
            correspondence_complete=all(item.pairing != "ambiguous" for item in correspondences),
        ),
        ambiguous_by_row=MappingProxyType(ambiguous_by_row),
    )


class NZVersionDiffInputError(RuntimeError):
    """The requested pair of archived XML witnesses could not be selected."""


def diff_archived_versions(
    *,
    db_path: Path,
    work_id: str,
    before_version_id: str = "",
    after_version_id: str = "",
) -> NZVersionDiff:
    return _project_archived_diff(
        db_path=db_path,
        work_id=work_id,
        before_version_id=before_version_id,
        after_version_id=after_version_id,
    ).diff


def _project_archived_diff(
    *,
    db_path: Path,
    work_id: str,
    before_version_id: str,
    after_version_id: str,
) -> _NZVersionDiffProjection:
    for side, version_id in (("before", before_version_id), ("after", after_version_id)):
        if version_id and version_id.rpartition("_en_")[0] != work_id:
            raise NZVersionDiffInputError(f"{side} version {version_id!r} does not belong to work {work_id!r}")

    archive = open_farchive(db_path)
    try:
        if not after_version_id:
            after_version_id, after_locator = latest_xml_locator_for_work(archive, work_id)
        else:
            after_locator = _xml_locator_for_version(archive, after_version_id)
        after_bytes = archive.get(after_locator) if after_locator else None
        if after_bytes is None:
            if not after_version_id:
                raise NZVersionDiffInputError(f"no archived XML version for work {work_id!r}")
            raise NZVersionDiffInputError(f"after XML version {after_version_id!r} is not archived")

        if not before_version_id:
            previous = previous_archived_xml_version_for_work(archive, work_id=work_id, after_version_id=after_version_id)
            if previous is None:
                raise NZVersionDiffInputError(
                    f"no earlier archived XML version for {after_version_id!r}; use --list-versions to inspect the archive"
                )
            before_version_id, before_locator = previous.version_id, previous.xml_locator
        else:
            before_locator = _xml_locator_for_version(archive, before_version_id)
        before_bytes = archive.get(before_locator) if before_locator else None
        if before_bytes is None:
            raise NZVersionDiffInputError(f"before XML version {before_version_id!r} is not archived")
    finally:
        archive.close()

    # Use archive inventory order, including any same-date revision suffix.
    if _version_date_from_version_id(before_version_id) > _version_date_from_version_id(after_version_id):
        raise NZVersionDiffInputError(
            f"before version {before_version_id!r} is newer than after version {after_version_id!r}; "
            "pass the older version to --before-version-id"
        )
    before = parse_nz_archived_diff_source(before_bytes, xml_locator=before_locator, version_id=before_version_id)
    after = parse_nz_archived_diff_source(after_bytes, xml_locator=after_locator, version_id=after_version_id)
    return _project_source_diff(before.document, after.document, correspond_nz_source_documents(before, after))


def _node_changed(before: NZSourceNode, after: NZSourceNode) -> bool:
    return (
        before.heading != after.heading
        or before.deletion_status != after.deletion_status
        or before.text != after.text
        or tuple(witness.text for witness in before.history) != tuple(witness.text for witness in after.history)
    )


def _diff_change(correspondence: NZSourceNodeCorrespondence) -> NZNodeChange | None:
    before = correspondence.left
    after = correspondence.right
    if correspondence.pairing == "ambiguous":
        return NZNodeChange(
            path=correspondence.path,
            change_type="ambiguous",
            before_xml_id=before.xml_id if before is not None else "",
            after_xml_id=after.xml_id if after is not None else "",
            before_heading=before.heading if before is not None else "",
            after_heading=after.heading if after is not None else "",
        )
    if before is None and after is not None:
        return NZNodeChange(
            path=correspondence.path,
            change_type="added",
            after_xml_id=after.xml_id,
            after_heading=after.heading,
        )
    if before is not None and after is None:
        return NZNodeChange(
            path=correspondence.path,
            change_type="removed",
            before_xml_id=before.xml_id,
            before_heading=before.heading,
        )
    if before is not None and after is not None and _node_changed(before, after):
        return NZNodeChange(
            path=correspondence.path,
            change_type="changed",
            before_xml_id=before.xml_id,
            after_xml_id=after.xml_id,
            before_heading=before.heading,
            after_heading=after.heading,
        )
    return None


def previous_archived_xml_version_for_work(
    archive: Any,
    *,
    work_id: str,
    after_version_id: str,
) -> NZArchivedVersion | None:
    """Return the preceding archived XML witness, if the named version has one.

    This uses archive version inventory order only. It is not a legal temporal
    precedence rule and must not be treated as amendment-effect proof.
    """
    versions = archived_xml_versions_for_work(archive, work_id)
    for after, before in pairwise(versions):
        if after.version_id == after_version_id:
            return before
    return None


def archived_xml_versions_for_work(archive: Any, work_id: str) -> tuple[NZArchivedVersion, ...]:
    """Return newest-first archived XML version witnesses for ``work_id``.

    This is an archive/source inventory. It deliberately does not infer legal
    effect dates, target validity, or replay correctness from version order.
    """

    prefix = f"https://api.legislation.govt.nz/v0/versions/{work_id}_en_"
    versions: list[NZArchivedVersion] = []
    for detail_locator in archive.locators(prefix + "%"):
        version_id = detail_locator.rstrip("/").rsplit("/", 1)[-1]
        xml_locator = _xml_locator_for_version(archive, version_id)
        if xml_locator and archive.get(xml_locator) is not None:
            versions.append(
                NZArchivedVersion(
                    version_id=version_id,
                    xml_locator=xml_locator,
                    version_date=_version_date_from_version_id(version_id),
                )
            )
    return tuple(sorted(versions, key=_archived_version_sort_key, reverse=True))


def archived_xml_version_date_window(
    archive: Any,
    *,
    work_id: str,
    version_date: str,
) -> NZArchivedVersionDateWindow:
    """Find archived XML witnesses bracketing a source version-date.

    ``version_date`` must be an ISO ``YYYY-MM-DD`` date. Returned witnesses are
    selected by API version suffix only; this is not a commencement/effect
    selector and must not be used as legal replay proof by itself.
    """

    window = select_source_version_date_window(
        archived_xml_versions_for_work(archive, work_id),
        requested_version_date=version_date,
        version_date=lambda version: version.version_date,
    )
    return NZArchivedVersionDateWindow(
        work_id=work_id,
        requested_version_date=window.requested_version_date,
        on_or_before=window.on_or_before,
        on_or_after=window.on_or_after,
    )


def archived_xml_version_change_window(
    archive: Any,
    *,
    work_id: str,
    version_date: str,
) -> NZArchivedVersionChangeWindow:
    """Find strict-before and on-or-after XML witnesses for change evidence.

    This is useful for source text-change investigation where an exact version
    dated to the amendment cannot serve as both pre- and post-change witness.
    It is still not a commencement/effect selector or replay proof.
    """

    window = select_source_version_change_window(
        archived_xml_versions_for_work(archive, work_id),
        requested_version_date=version_date,
        version_date=lambda version: version.version_date,
    )
    return NZArchivedVersionChangeWindow(
        work_id=work_id,
        requested_version_date=window.requested_version_date,
        before=window.before,
        on_or_after=window.on_or_after,
    )


def _archived_xml_versions_for_work(archive: Any, work_id: str) -> list[tuple[str, str]]:
    return [(version.version_id, version.xml_locator) for version in archived_xml_versions_for_work(archive, work_id)]


def _xml_locator_for_version(archive: Any, version_id: str) -> str:
    detail_locator = f"https://api.legislation.govt.nz/v0/versions/{version_id}/"
    data = archive.get(detail_locator)
    if data is None:
        return ""
    try:
        detail = json.loads(data.decode("utf-8"))
    except json.JSONDecodeError:
        return ""
    version_date = version_id.rsplit("_", 1)[-1] if "_" in version_id else ""
    formats = detail.get("formats")
    if not isinstance(formats, list):
        return ""
    for row in formats:
        if not isinstance(row, Mapping):
            continue
        url = str(row.get("url") or "")
        kind = str(row.get("type") or row.get("format") or "").lower()
        if kind == "xml" or url.endswith(".xml"):
            return url.replace("/latest.xml", f"/{version_date}.xml")
    return ""


def _archived_version_sort_key(version: NZArchivedVersion) -> tuple[str, str]:
    return version.version_date, version.version_id


def _version_date_from_version_id(version_id: str) -> str:
    return version_id.rsplit("_en_", 1)[-1] if "_en_" in version_id else ""


def _iso_date_prefix(value: str) -> str:
    return iso_date_prefix(value)


def main(args: Any) -> None:
    if args.list_versions:
        archive = open_farchive(Path(args.db))
        try:
            versions = archived_xml_versions_for_work(archive, args.work_id)
            date_window = (
                archived_xml_version_date_window(
                    archive,
                    work_id=args.work_id,
                    version_date=args.version_date,
                )
                if args.version_date
                else None
            )
            change_window = (
                archived_xml_version_change_window(
                    archive,
                    work_id=args.work_id,
                    version_date=args.version_date,
                )
                if args.version_date and args.change_window
                else None
            )
        finally:
            archive.close()
        if args.json:
            print(
                json.dumps(
                    {
                        "jurisdiction": "nz",
                        "report_kind": "archived_xml_version_inventory",
                        "truth_claim": "source_witness_inventory",
                        "replay_claims": False,
                        "work_id": args.work_id,
                        "version_date_window": date_window.to_jsonable() if date_window else None,
                        "version_change_window": change_window.to_jsonable() if change_window else None,
                        "versions": [version.to_jsonable() for version in versions],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        print(f"work_id={args.work_id} archived_xml_versions={len(versions)}")
        if date_window is not None:
            before = date_window.on_or_before.version_id if date_window.on_or_before else "-"
            after = date_window.on_or_after.version_id if date_window.on_or_after else "-"
            print(
                f"version_date_window={date_window.requested_version_date} "
                f"on_or_before={before} on_or_after={after} "
                f"truth_claim={date_window.truth_claim}"
            )
        if change_window is not None:
            before = change_window.before.version_id if change_window.before else "-"
            after = change_window.on_or_after.version_id if change_window.on_or_after else "-"
            print(
                f"version_change_window={change_window.requested_version_date} "
                f"before={before} on_or_after={after} "
                f"truth_claim={change_window.truth_claim}"
            )
        for version in versions[: args.limit]:
            print(f"{version.version_id}\t{version.version_date}\t{version.xml_locator}")
        if len(versions) > args.limit:
            print(f"... {len(versions) - args.limit} more")
        return

    try:
        projection = _project_archived_diff(
            db_path=Path(args.db),
            work_id=args.work_id,
            before_version_id=args.before_version_id or "",
            after_version_id=args.after_version_id or "",
        )
    except NZVersionDiffInputError as exc:
        raise SystemExit(f"nz-corpus version-diff: {exc}") from exc
    diff = projection.diff
    if args.json:
        print(json.dumps(diff.to_jsonable(), ensure_ascii=False, indent=2))
        return
    summary = diff.summary()
    print(
        f"before={summary['before_version_id']} after={summary['after_version_id']} "
        f"changes={summary['changes']} change_counts={summary['change_counts']} "
        f"correspondence_complete={diff.correspondence_complete} "
        f"order_inverted={diff.order_inverted}"
    )
    for index, change in enumerate(diff.changes[: args.limit]):
        row = (
            f"{change.change_type}\t{'/'.join(change.path)}\t"
            f"{change.before_heading or '-'} -> {change.after_heading or '-'}"
        )
        witness = projection.ambiguous_by_row.get(index)
        if witness is not None:
            if witness.left is not None:
                row += f"\tbefore_xml_path={witness.left.xml_path}"
            elif witness.right is not None:
                row += f"\tafter_xml_path={witness.right.xml_path}"
        print(row)
    if len(diff.changes) > args.limit:
        print(f"... {len(diff.changes) - args.limit} more")
