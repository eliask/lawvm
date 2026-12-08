"""Read-only acquisition-gap inventory at the Estonia corpus boundary.

The report answers one question per predeclared group, day and pair: is that
population bound to admitted source evidence, or is it only accounted?  Each
affirmative disposition names the proposition that was checked, because none
of them is a generic verification:

- ``current_members``: every listed revision answers with exact current
  group-bound act XML;
- ``matches_declared_collection``: the day's checked reads match the caller's
  declaration of one collection, which does not establish that the writer
  acquired those pages together;
- ``source_reads_verified``: the base, amendment and oracle reads are exact
  current source reads with no unadmitted external attachments, and no comparison ran.

It never compares legal text, so it cannot produce an agreement or a divergence
count.  The denominator it establishes is what a later comparison receiver
needs before scoring can be enabled; :data:`SCORING_REQUIRED_BINDINGS` names
the bindings that receiver must carry from one replay attempt.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from lawvm.estonia.rt_archive import RTArchiveReader, RTSourceError
from lawvm.substrate.canonical_json import JsonValue
from lawvm.estonia.rt_discovery import (
    RTChronologyDiscovery,
    RTDayCollection,
    RTDayCollectionPage,
    RTDiscoveryFinding,
    RTDiscoveryStatus,
    RTMemberBinding,
    RTMemberDisposition,
    RTRedactionList,
    admit_json,
    discover_chronology,
    discover_redaction_list,
    normalize_publication_day,
    read_member_binding,
)
from lawvm.estonia.rt_xml import rt_group_id


class EEInventoryManifestError(ValueError):
    """An explicit manifest does not declare what the report can check."""

    def __init__(self, field: str, detail: str) -> None:
        self.field = field
        self.detail = detail
        super().__init__(f"ee_inventory_manifest: {field}: {detail}")


@dataclass(frozen=True, slots=True)
class EEGroupDeclaration:
    group: str
    verify_members: bool = True


@dataclass(frozen=True, slots=True)
class EEDayDeclaration:
    day: date
    collection: RTDayCollection | None = None


@dataclass(frozen=True, slots=True)
class EEPairDeclaration:
    group: str
    base: str
    amendments: tuple[str, ...]
    oracle: str

    @property
    def key(self) -> str:
        return f"{self.base}+{','.join(self.amendments)}->{self.oracle} ({self.group})"


@dataclass(frozen=True, slots=True)
class EEAcquisitionManifest:
    """The exact populations a reader asks this report to account for."""

    groups: tuple[EEGroupDeclaration, ...]
    days: tuple[EEDayDeclaration, ...]
    pairs: tuple[EEPairDeclaration, ...]
    path: str = ""
    sha256: str = ""


class EEInventoryKind(StrEnum):
    GROUP = "group"
    DAY = "day"
    PAIR = "pair"


class EEInventoryDisposition(StrEnum):
    """What the report can claim for one predeclared population."""

    CURRENT_MEMBERS = "current_members"
    MATCHES_DECLARED_COLLECTION = "matches_declared_collection"
    SOURCE_READS_VERIFIED = "source_reads_verified"
    OBSERVATION_ONLY = "observation_only"
    MISSING = "missing"
    MALFORMED = "malformed"
    INCOMPLETE = "incomplete"
    AMBIGUOUS_EMPTY = "ambiguous_empty"
    DUPLICATE = "duplicate"
    INCONSISTENT = "inconsistent"
    HISTORICAL = "historical"
    UNHELD = "unheld"
    REJECTED = "rejected"
    UNBOUND = "unbound"
    WRONG_GROUP = "wrong_group"


_DISPOSITION_ORDER: tuple[EEInventoryDisposition, ...] = tuple(EEInventoryDisposition)

_PAIR_READ_DISPOSITIONS: dict[RTMemberDisposition, EEInventoryDisposition] = {
    RTMemberDisposition.HISTORICAL: EEInventoryDisposition.HISTORICAL,
    RTMemberDisposition.UNHELD: EEInventoryDisposition.UNHELD,
    RTMemberDisposition.REJECTED: EEInventoryDisposition.REJECTED,
    RTMemberDisposition.UNBOUND: EEInventoryDisposition.UNBOUND,
    RTMemberDisposition.WRONG_GROUP: EEInventoryDisposition.WRONG_GROUP,
}

_NON_CLAIM_DISPOSITIONS: dict[RTDiscoveryStatus, EEInventoryDisposition] = {
    RTDiscoveryStatus.MISSING: EEInventoryDisposition.MISSING,
    RTDiscoveryStatus.MALFORMED: EEInventoryDisposition.MALFORMED,
    RTDiscoveryStatus.INCOMPLETE: EEInventoryDisposition.INCOMPLETE,
    RTDiscoveryStatus.DUPLICATE: EEInventoryDisposition.DUPLICATE,
    RTDiscoveryStatus.INCONSISTENT: EEInventoryDisposition.INCONSISTENT,
    RTDiscoveryStatus.AMBIGUOUS_EMPTY: EEInventoryDisposition.AMBIGUOUS_EMPTY,
    RTDiscoveryStatus.HISTORICAL: EEInventoryDisposition.HISTORICAL,
    RTDiscoveryStatus.UNVERIFIED: EEInventoryDisposition.OBSERVATION_ONLY,
}


@dataclass(frozen=True, slots=True)
class EEPairReading:
    """The exact base, amendment and oracle reads declared for one pair."""

    group: str
    base: RTMemberBinding
    amendments: tuple[RTMemberBinding, ...]
    oracle: RTMemberBinding

    @property
    def reads(self) -> tuple[RTMemberBinding, ...]:
        return (self.base, *self.amendments, self.oracle)


@dataclass(frozen=True, slots=True)
class EEInventoryItem:
    kind: EEInventoryKind
    key: str
    disposition: EEInventoryDisposition
    reason: str
    group: RTRedactionList | None = None
    day: RTChronologyDiscovery | None = None
    pair: EEPairReading | None = None

    def __post_init__(self) -> None:
        carriers = (self.group is not None, self.day is not None, self.pair is not None)
        if sum(carriers) != 1:
            raise ValueError(f"{self.kind} inventory item must carry exactly one evidence record")

    @property
    def findings(self) -> tuple[RTDiscoveryFinding, ...]:
        if self.group is not None:
            return self.group.findings
        if self.day is not None:
            return self.day.findings
        return ()


@dataclass(frozen=True, slots=True)
class EEAcquisitionInventory:
    archive_label: str
    manifest: EEAcquisitionManifest
    items: tuple[EEInventoryItem, ...]

    def counts(self) -> tuple[tuple[EEInventoryDisposition, int], ...]:
        observed: dict[EEInventoryDisposition, int] = {disposition: 0 for disposition in _DISPOSITION_ORDER}
        for item in self.items:
            observed[item.disposition] += 1
        return tuple((disposition, count) for disposition, count in observed.items() if count)


SCORING_REQUIRED_BINDINGS: tuple[str, ...] = (
    "attempt_id: one identity for the replay attempt that produced the base, amendment and oracle reads",
    "per read: exact revision, locator, lane, span_id, digest, current flag and terviktekstiGrupiID from that attempt",
    "day collection: collection_id, request day, ordered offsets and the span_id/digest admitted for each page",
    "comparison_performed: whether a body comparison ran for that attempt, kept apart from consistent=true/false",
    "source outcomes: failed amendments and missing required attachments retained as outcomes, not divergences",
    "archive window: the oracle read belongs to the same read-only archive snapshot as the base and amendment reads",
)

SCORING_STATUS = "disabled: this report performs no comparison and counts no agreement or divergence"

DECLARATION_MATCH_SCOPE = (
    "the day's checked read offsets, spans and digests match the caller's declared collection; "
    "this does not establish that the writer acquired those pages in one attempt"
)

READ_VERIFICATION_SCOPE = "source-read verification only; no comparison was performed"


def _require_object(value: object, where: str, allowed: frozenset[str]) -> dict[str, object]:
    if type(value) is not dict:
        raise EEInventoryManifestError(where, f"expected a JSON object, found {type(value).__name__}")
    result: dict[str, object] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise EEInventoryManifestError(where, f"non-string member name {key!r}")
        result[key] = item
    unknown = sorted(set(result) - allowed)
    if unknown:
        raise EEInventoryManifestError(where, f"unknown members {unknown!r}; allowed {sorted(allowed)!r}")
    return result


def _require_list(value: object, where: str) -> list[object]:
    if type(value) is not list:
        raise EEInventoryManifestError(where, f"expected a JSON array, found {type(value).__name__}")
    return [item for item in value]


def _require_member(obj: dict[str, object], key: str, where: str) -> object:
    if key not in obj:
        raise EEInventoryManifestError(where, f"missing required member {key!r}")
    return obj[key]


def _require_text(value: object, where: str) -> str:
    if type(value) is not str or not value:
        raise EEInventoryManifestError(where, f"expected a non-empty string, found {value!r}")
    return value


def _require_count(value: object, where: str) -> int:
    if type(value) is not int or value < 0:
        raise EEInventoryManifestError(where, f"expected a non-negative integer, found {value!r}")
    return value


def _require_revision(value: object, where: str) -> str:
    text = _require_text(value, where)
    if not text.isascii() or not text.isdecimal() or int(text) <= 0:
        raise EEInventoryManifestError(where, f"expected a positive decimal act revision, found {text!r}")
    return text


def _require_group(value: object, where: str) -> str:
    text = _require_text(value, where)
    try:
        return rt_group_id(text)
    except ValueError as exc:
        raise EEInventoryManifestError(where, str(exc)) from exc


def _group_declaration(value: object, where: str) -> EEGroupDeclaration:
    obj = _require_object(value, where, frozenset({"group", "verify_members"}))
    verify = obj.get("verify_members", True)
    if type(verify) is not bool:
        raise EEInventoryManifestError(f"{where}.verify_members", f"expected a boolean, found {verify!r}")
    return EEGroupDeclaration(group=_require_group(_require_member(obj, "group", where), f"{where}.group"), verify_members=verify)


def _collection_page(value: object, where: str) -> RTDayCollectionPage:
    obj = _require_object(value, where, frozenset({"offset", "span_id", "digest"}))
    try:
        return RTDayCollectionPage(
            offset=_require_count(_require_member(obj, "offset", where), f"{where}.offset"),
            span_id=_require_count(_require_member(obj, "span_id", where), f"{where}.span_id"),
            digest=_require_text(_require_member(obj, "digest", where), f"{where}.digest"),
        )
    except ValueError as exc:
        raise EEInventoryManifestError(where, str(exc)) from exc


def _day_declaration(value: object, where: str) -> EEDayDeclaration:
    obj = _require_object(value, where, frozenset({"day", "collection"}))
    day = _require_day(obj, "day", where)
    if "collection" not in obj:
        return EEDayDeclaration(day=day)
    collection_obj = _require_object(
        _require_member(obj, "collection", where), f"{where}.collection", frozenset({"id", "day", "pages"})
    )
    collection_id = _require_text(
        _require_member(collection_obj, "id", f"{where}.collection"), f"{where}.collection.id"
    )
    collection_day = _require_day(collection_obj, "day", f"{where}.collection")
    pages = _require_list(_require_member(collection_obj, "pages", f"{where}.collection"), f"{where}.collection.pages")
    declared = tuple(_collection_page(item, f"{where}.collection.pages[{index}]") for index, item in enumerate(pages))
    try:
        collection = RTDayCollection(collection_id=collection_id, day=collection_day, pages=declared)
    except ValueError as exc:
        raise EEInventoryManifestError(f"{where}.collection", str(exc)) from exc
    return EEDayDeclaration(day=day, collection=collection)


def _require_day(obj: dict[str, object], key: str, where: str) -> date:
    text = _require_text(_require_member(obj, key, where), f"{where}.{key}")
    try:
        return normalize_publication_day(text)
    except ValueError as exc:
        raise EEInventoryManifestError(f"{where}.{key}", str(exc)) from exc


def _pair_declaration(value: object, where: str) -> EEPairDeclaration:
    obj = _require_object(value, where, frozenset({"group", "base", "amendments", "oracle"}))
    group = _require_group(_require_member(obj, "group", where), f"{where}.group")
    base = _require_revision(_require_member(obj, "base", where), f"{where}.base")
    oracle = _require_revision(_require_member(obj, "oracle", where), f"{where}.oracle")
    raw_amendments = _require_list(_require_member(obj, "amendments", where), f"{where}.amendments")
    amendments = tuple(
        _require_revision(item, f"{where}.amendments[{index}]") for index, item in enumerate(raw_amendments)
    )
    if not amendments:
        raise EEInventoryManifestError(f"{where}.amendments", "a pair declares at least one amendment revision")
    revisions = (base, *amendments, oracle)
    if len(set(revisions)) != len(revisions):
        raise EEInventoryManifestError(where, f"base, amendments and oracle repeat a revision: {revisions!r}")
    return EEPairDeclaration(group=group, base=base, amendments=amendments, oracle=oracle)


def decode_manifest(data: bytes, locator: str = "manifest", *, path: str = "") -> EEAcquisitionManifest:
    """Admit one explicit manifest; every declared population becomes reportable."""

    try:
        document = admit_json(data, locator)
    except RTSourceError as exc:
        raise EEInventoryManifestError(locator, f"{exc.kind}: {exc.detail}") from exc
    obj = _require_object(document, "manifest", frozenset({"groups", "days", "pairs"}))
    groups = tuple(
        _group_declaration(item, f"groups[{index}]")
        for index, item in enumerate(_require_list(obj.get("groups", []), "groups"))
    )
    days = tuple(
        _day_declaration(item, f"days[{index}]")
        for index, item in enumerate(_require_list(obj.get("days", []), "days"))
    )
    pairs = tuple(
        _pair_declaration(item, f"pairs[{index}]")
        for index, item in enumerate(_require_list(obj.get("pairs", []), "pairs"))
    )
    if not groups and not days and not pairs:
        raise EEInventoryManifestError("manifest", "declares no groups, days or pairs")
    duplicate_groups = _duplicates(declaration.group for declaration in groups)
    if duplicate_groups:
        raise EEInventoryManifestError("groups", f"declares the same group more than once: {duplicate_groups!r}")
    duplicate_days = _duplicates(declaration.day.isoformat() for declaration in days)
    if duplicate_days:
        raise EEInventoryManifestError("days", f"declares the same day more than once: {duplicate_days!r}")
    duplicate_pairs = _duplicates(declaration.key for declaration in pairs)
    if duplicate_pairs:
        raise EEInventoryManifestError("pairs", f"declares the same pair more than once: {duplicate_pairs!r}")
    return EEAcquisitionManifest(
        groups=groups,
        days=days,
        pairs=pairs,
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _duplicates(values: Iterable[str]) -> tuple[str, ...]:
    seen: dict[str, int] = {}
    for text in values:
        seen[text] = seen.get(text, 0) + 1
    return tuple(sorted(text for text, count in seen.items() if count > 1))


def _finding_reason(findings: tuple[RTDiscoveryFinding, ...], fallback: str) -> str:
    if not findings:
        return fallback
    rules = ", ".join(finding.rule_id for finding in findings)
    return f"{rules}: {findings[0].reason} [{findings[0].locator}]"


def _member_counts(members: tuple[RTMemberBinding, ...]) -> str:
    counts: dict[RTMemberDisposition, int] = {disposition: 0 for disposition in RTMemberDisposition}
    for member in members:
        counts[member.disposition] += 1
    parts = [f"{disposition.value}={count}" for disposition, count in counts.items() if count]
    return ", ".join(parts)


def _group_item(archive: RTArchiveReader, declaration: EEGroupDeclaration) -> EEInventoryItem:
    found = discover_redaction_list(archive, declaration.group, verify_members=declaration.verify_members)
    if found.list_status is not RTDiscoveryStatus.COMPLETE:
        return EEInventoryItem(
            kind=EEInventoryKind.GROUP,
            key=declaration.group,
            disposition=_NON_CLAIM_DISPOSITIONS[found.list_status],
            reason=_finding_reason(found.findings, f"redaction list is {found.list_status.value}"),
            group=found,
        )
    if not declaration.verify_members:
        return EEInventoryItem(
            kind=EEInventoryKind.GROUP,
            key=declaration.group,
            disposition=EEInventoryDisposition.OBSERVATION_ONLY,
            reason="member XML verification was not requested; the list's group binding rests on the archive key alone",
            group=found,
        )
    if len(found.members_checked) == len(found.members):
        return EEInventoryItem(
            kind=EEInventoryKind.GROUP,
            key=declaration.group,
            disposition=EEInventoryDisposition.CURRENT_MEMBERS,
            reason="",
            group=found,
        )
    return EEInventoryItem(
        kind=EEInventoryKind.GROUP,
        key=declaration.group,
        disposition=EEInventoryDisposition.OBSERVATION_ONLY,
        reason=f"{len(found.members_checked)}/{len(found.members)} listed revisions have current, group-bound XML ({_member_counts(found.members)})",
        group=found,
    )


def _day_item(archive: RTArchiveReader, declaration: EEDayDeclaration) -> EEInventoryItem:
    found = discover_chronology(archive, declaration.day, collection=declaration.collection)
    if found.discovery_status is RTDiscoveryStatus.COMPLETE:
        disposition = EEInventoryDisposition.MATCHES_DECLARED_COLLECTION
        reason = DECLARATION_MATCH_SCOPE
    elif found.discovery_status is RTDiscoveryStatus.UNVERIFIED:
        disposition = EEInventoryDisposition.OBSERVATION_ONLY
        reason = _finding_reason(found.findings, "no admitted day collection binds the pages")
    else:
        disposition = _NON_CLAIM_DISPOSITIONS[found.discovery_status]
        reason = _finding_reason(found.findings, f"day chronology is {found.discovery_status.value}")
    return EEInventoryItem(
        kind=EEInventoryKind.DAY,
        key=declaration.day.isoformat(),
        disposition=disposition,
        reason=reason,
        day=found,
    )


def _pair_item(archive: RTArchiveReader, declaration: EEPairDeclaration) -> EEInventoryItem:
    reading = EEPairReading(
        group=declaration.group,
        base=read_member_binding(
            archive, declaration.base, role="base", group=declaration.group, require_embedded_attachments=True,
        ),
        amendments=tuple(
            read_member_binding(archive, revision, role="amendment", group=None, require_embedded_attachments=True)
            for revision in declaration.amendments
        ),
        oracle=read_member_binding(
            archive, declaration.oracle, role="oracle", group=declaration.group, require_embedded_attachments=True,
        ),
    )
    unqualified = tuple(member for member in reading.reads if member.disposition is not RTMemberDisposition.CURRENT)
    if not unqualified:
        disposition = EEInventoryDisposition.SOURCE_READS_VERIFIED
        reason = (
            "base and oracle are exact current group-bound reads and amendments are exact current reads; "
            "none requires unadmitted external attachments; "
            f"{READ_VERIFICATION_SCOPE}"
        )
    else:
        disposition = _PAIR_READ_DISPOSITIONS[unqualified[0].disposition]
        reason = "; ".join(
            f"{member.role} {member.revision}: {member.disposition.value} ({member.reason})" for member in unqualified
        )
    return EEInventoryItem(
        kind=EEInventoryKind.PAIR,
        key=declaration.key,
        disposition=disposition,
        reason=reason,
        pair=reading,
    )


def build_inventory(archive: RTArchiveReader, manifest: EEAcquisitionManifest, *, archive_label: str) -> EEAcquisitionInventory:
    """Read every declared population once; the archive is only ever read."""

    items: list[EEInventoryItem] = []
    for declaration in manifest.groups:
        items.append(_group_item(archive, declaration))
    for day in manifest.days:
        items.append(_day_item(archive, day))
    for pair in manifest.pairs:
        items.append(_pair_item(archive, pair))
    return EEAcquisitionInventory(archive_label=archive_label, manifest=manifest, items=tuple(items))


def _part_counts(discovery: RTChronologyDiscovery) -> tuple[tuple[str, int], ...]:
    """Count parts after the full day is accounted; the filter never changes it."""

    counts: dict[str, int] = {}
    for row in discovery.rows:
        part = row.publication_notice.part
        counts[part] = counts.get(part, 0) + 1
    return tuple(sorted(counts.items()))


def _findings_payload(findings: tuple[RTDiscoveryFinding, ...]) -> list[JsonValue]:
    return [
        {
            "rule_id": finding.rule_id,
            "reason": finding.reason,
            "locator": finding.locator,
            "blocking": finding.blocking,
            "detail": finding.detail,
        }
        for finding in findings
    ]


def _member_payload(member: RTMemberBinding) -> dict[str, JsonValue]:
    return {
        "role": member.role,
        "revision": member.revision,
        "disposition": member.disposition.value,
        "locator": member.locator,
        "lane": member.lane,
        "span_id": member.span_id,
        "digest": member.digest,
        "current": member.current,
        "group": member.group,
        "reason": member.reason,
    }


def _item_evidence(item: EEInventoryItem) -> dict[str, JsonValue]:
    if item.group is not None:
        found = item.group
        return {
            "locator": found.locator,
            "span_id": found.span_id,
            "digest": found.digest,
            "current": found.current,
            "list_status": found.list_status.value,
            "revisions": list(found.revisions),
            "current_revision": found.current_revision or "",
            "members": [_member_payload(member) for member in found.members],
            "findings": _findings_payload(found.findings),
        }
    if item.day is not None:
        found = item.day
        return {
            "collection_id": found.collection_id,
            "matches_declared_collection": found.collection_bound,
            "reported_total": found.reported_total,
            "accounted_rows": found.accounted_rows,
            "unaccounted_rows": found.unaccounted_rows,
            "excess_rows": found.excess_rows,
            "pages": [
                {
                    "offset": page.offset,
                    "span_id": page.span_id,
                    "digest": page.digest,
                    "current": page.current,
                    "reported_total": page.reported_total,
                    "rows": len(page.rows),
                }
                for page in found.pages
            ],
            "publication_parts": {part: count for part, count in _part_counts(found)},
            "findings": _findings_payload(found.findings),
        }
    assert item.pair is not None
    return {
        "group": item.pair.group,
        "comparison_performed": False,
        "reads": [_member_payload(member) for member in item.pair.reads],
    }


def inventory_payload(inventory: EEAcquisitionInventory) -> dict[str, JsonValue]:
    """The JSON a consumer of this report reads; it carries no scored result."""

    manifest = inventory.manifest
    return {
        "archive": {"path": inventory.archive_label, "readonly": True},
        "manifest": {
            "path": manifest.path,
            "sha256": manifest.sha256,
            "groups": len(manifest.groups),
            "days": len(manifest.days),
            "pairs": len(manifest.pairs),
        },
        "items": [
            {
                "kind": item.kind.value,
                "key": item.key,
                "disposition": item.disposition.value,
                "reason": item.reason,
                "evidence": _item_evidence(item),
            }
            for item in inventory.items
        ],
        "summary": {disposition.value: count for disposition, count in inventory.counts()},
        "scoring": {
            "scoring_status": SCORING_STATUS,
            "required_bindings": list(SCORING_REQUIRED_BINDINGS),
        },
    }


def render_inventory(inventory: EEAcquisitionInventory) -> str:
    """Render the report a reader inspects before relying on any later count."""

    manifest = inventory.manifest
    lines = [
        "EE acquisition-gap inventory (read-only)",
        f"  archive : {inventory.archive_label}",
        f"  manifest: {manifest.path} sha256={manifest.sha256}",
        f"  declared: groups={len(manifest.groups)} days={len(manifest.days)} pairs={len(manifest.pairs)}",
        f"  scoring : {SCORING_STATUS}",
        "",
    ]
    for item in inventory.items:
        lines.append(f"{item.kind.value:<5} {item.key:<40} {item.disposition.value}")
        if item.reason:
            lines.append(f"      reason: {item.reason}")
        lines.extend(_item_text(item))
    lines.append("")
    summary = ", ".join(f"{disposition.value}={count}" for disposition, count in inventory.counts())
    lines.append(f"summary: {summary}")
    lines.append("limits: matches_declared_collection is a caller declaration match, not acquisition custody")
    lines.append(
        "        current_members is held source XML; source_reads_verified is source-read verification, not a comparison"
    )
    lines.append("before scoring, the comparison receiver must carry:")
    lines.extend(f"  - {binding}" for binding in SCORING_REQUIRED_BINDINGS)
    return "\n".join(lines)


def _item_text(item: EEInventoryItem) -> list[str]:
    if item.group is not None:
        found = item.group
        shown = ", ".join(found.revisions[:3]) + (", ..." if len(found.revisions) > 3 else "")
        lines = [
            f"      list: {found.list_status.value} span={found.span_id} digest={found.digest} current={str(found.current).lower()}",
            f"      revisions: {len(found.revisions)}" + (f" ({shown})" if shown else ""),
        ]
        if found.members:
            lines.append(f"      members: {_member_counts(found.members)}")
            for member in found.members:
                if member.disposition is not RTMemberDisposition.CURRENT:
                    lines.append(f"        {member.role} {member.evidence}: {member.disposition.value} ({member.reason})")
        for finding in _unrepeated(item, found.findings):
            lines.append(f"      finding: {finding.rule_id} [{finding.locator}] {finding.reason}")
        return lines
    if item.day is not None:
        found = item.day
        lines = [
            "      pages: "
            + (
                ", ".join(f"offset={page.offset} rows={len(page.rows)} span={page.span_id}" for page in found.pages)
                or "none"
            ),
            f"      rows: {found.accounted_rows}/{found.reported_total if found.reported_total is not None else '?'}"
            f" unaccounted={found.unaccounted_rows} excess={found.excess_rows}",
            f"      collection: {found.collection_id or '(none)'}"
            f" matches_declared_collection={str(found.collection_bound).lower()}",
            "      parts: " + (", ".join(f"{part}={count}" for part, count in _part_counts(found)) or "none"),
        ]
        for finding in _unrepeated(item, found.findings):
            lines.append(f"      finding: {finding.rule_id} [{finding.locator}] {finding.reason}")
        return lines
    assert item.pair is not None
    lines = []
    for member in item.pair.reads:
        lines.append(f"      {member.role}: {member.evidence}: {member.disposition.value} ({member.reason or 'ok'})")
    lines.append("      comparison: performed=false (source-read verification only)")
    return lines


def _unrepeated(item: EEInventoryItem, findings: tuple[RTDiscoveryFinding, ...]) -> tuple[RTDiscoveryFinding, ...]:
    """Skip the finding already quoted on the item's reason line."""

    return tuple(finding for finding in findings if not item.reason.startswith(finding.rule_id))
