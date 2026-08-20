"""Independent checker for the bounded temporary-expiry presence account."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace as dc_replace
from typing import NamedTuple

from lawvm.core.ir import IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.timeline_addresses import (
    _address_prefix_matches,
    _iter_statute_nodes_with_address,
    legal_address_sort_key,
)
from lawvm.core.timeline_lineage import (
    LineageBranchAmbiguityError,
    current_address_from_migration_events,
)
from lawvm.core.timeline_selection import select_active_version_ex
from lawvm.core.provenance import MigrationEvent
from lawvm.core.timeline_results import Timelines
from lawvm.core.temporary_expiry_presence import (
    TemporaryExpiryPresenceAccount,
    TemporaryExpiryPresenceResidualCode,
    TemporaryExpiryPresenceResidual,
    TemporaryExpiryPresenceRow,
    TemporaryExpiryPresenceSubject,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryPresenceCheckResult:
    """Independent account/check result."""

    valid: bool
    issue_codes: tuple[str, ...]
    recomputed_root: str
    projectable_row_ids: tuple[str, ...] = ()


def _version_key(version: ProvisionVersion) -> tuple[str, ...]:
    return (
        version.expires,
        version.effective,
        version.enacted,
        _checker_content_hash(version),
        version.source.statute_id if version.source is not None else "",
    )


def _checker_content_hash(version: ProvisionVersion) -> str:
    if version.content_hash:
        return version.content_hash
    return structural_subtree_hash(version.content)


def _checker_address_payload(address: LegalAddress) -> dict[str, JsonValue]:
    return {
        "path": [[kind, label] for kind, label in address.path],
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "special": address.special.value if address.special is not None else None,
        "root": address.root,
    }


def _checker_version_discriminator(version: ProvisionVersion) -> str:
    source_statute = version.source.statute_id if version.source is not None else ""
    return leaf_hash(
        "core.temporary_expiry_presence.version.v1",
        {
            "source_statute": source_statute,
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "content_hash": _checker_content_hash(version),
        },
    )


def _checker_row_wire(row: TemporaryExpiryPresenceRow) -> dict[str, JsonValue]:
    version_discriminator = _checker_version_discriminator_from_row(row)
    row_id = _checker_row_id(row, version_discriminator=version_discriminator)
    return {
        "row_id": row_id,
        "source_address": _checker_address_payload(row.source_address),
        "address": _checker_address_payload(row.address),
        "source_statute": row.source_statute,
        "effective": row.effective,
        "enacted": row.enacted,
        "expires": row.expires,
        "content_hash": row.content_hash,
        "version_discriminator": version_discriminator,
        "disposition": row.disposition.value,
    }


def _checker_version_discriminator_from_row(row: TemporaryExpiryPresenceRow) -> str:
    return leaf_hash(
        "core.temporary_expiry_presence.version.v1",
        {
            "source_statute": row.source_statute,
            "effective": row.effective,
            "enacted": row.enacted,
            "expires": row.expires,
            "content_hash": row.content_hash,
        },
    )


def _checker_row_id(
    row: TemporaryExpiryPresenceRow,
    *,
    version_discriminator: str | None = None,
) -> str:
    return leaf_hash(
        "core.temporary_expiry_presence.row.v1",
        {
            "source_address": _checker_address_payload(row.source_address),
            "address": _checker_address_payload(row.address),
            "version_discriminator": (
                version_discriminator
                if version_discriminator is not None
                else _checker_version_discriminator_from_row(row)
            ),
            "disposition": row.disposition.value,
        },
    )


def _checker_residual_wire(
    residual: TemporaryExpiryPresenceResidual,
) -> dict[str, JsonValue]:
    """Canonicalize a typed residual without calling its producer helper."""

    code = residual.code.value
    detail = residual.detail
    address = residual.address
    blocking = residual.blocking
    return {
        "code": code,
        "detail": detail,
        "address": _checker_address_payload(address) if address is not None else None,
        "blocking": blocking,
    }


class _ExpectedRowsResult(NamedTuple):
    rows: tuple[TemporaryExpiryPresenceRow, ...]
    issues: tuple[str, ...]
    blocked_addresses: tuple[LegalAddress, ...]
    global_blocked: bool


def _derive_expected_rows(
    *,
    account: TemporaryExpiryPresenceAccount,
    timelines: Timelines,
    materialized: IRStatute,
    repeal_tombstone_addresses: Iterable[LegalAddress],
    migration_events: tuple[MigrationEvent, ...],
) -> _ExpectedRowsResult:
    """Re-select candidates from typed timelines without calling the producer."""

    expected_candidates: list[tuple[LegalAddress, LegalAddress | None, ProvisionVersion]] = []
    issues: list[str] = []
    blocked_addresses: set[LegalAddress] = set()
    global_blocked = False
    for source_address, timeline in sorted(
        timelines.items(), key=lambda item: legal_address_sort_key(item[0])
    ):
        selection = select_active_version_ex(
            timeline,
            account.as_of,
            query_type=account.query_type,
            territory=account.territory,
            expires_as_of=account.expiry_horizon
            if account.expiry_horizon != account.as_of
            else "",
        )
        if selection.selection_status != "absent":
            # A selected permanent version is the strongest negative witness:
            # an expired temporary overlay must not mint an absence over it.
            continue
        expired = tuple(
            version
            for version in timeline.versions
            if version.expires and version.expires <= account.expiry_horizon
        )
        temporary = tuple(
            version for version in expired if version.variant_kind == "temporary"
        )
        if not temporary or len(temporary) != len(expired):
            continue
        ordered = tuple(sorted(temporary, key=_version_key, reverse=True))
        latest_expiry = ordered[0].expires
        latest_cutoff = tuple(
            version for version in ordered if version.expires == latest_expiry
        )
        latest_rank = max(
            (version.effective, version.enacted) for version in latest_cutoff
        )
        latest = tuple(
            version
            for version in latest_cutoff
            if (version.effective, version.enacted) == latest_rank
        )
        if len({_checker_version_discriminator(version) for version in latest}) > 1:
            issues.append("temporary_expiry_version_conflict")
            conflict_address: LegalAddress | None = source_address
            if migration_events:
                try:
                    conflict_address = current_address_from_migration_events(
                        source_address,
                        migration_events,
                        as_of_date=account.as_of,
                        address_prefix_matches=_address_prefix_matches,
                    )
                except LineageBranchAmbiguityError:
                    conflict_address = None
                    global_blocked = True
            if conflict_address is not None:
                blocked_addresses.add(conflict_address)
            continue
        version = ordered[0]
        projected: LegalAddress | None = source_address
        if migration_events:
            try:
                projected = current_address_from_migration_events(
                    source_address,
                    migration_events,
                    as_of_date=account.as_of,
                    address_prefix_matches=_address_prefix_matches,
                )
            except LineageBranchAmbiguityError:
                projected = None
                issues.append("temporary_expiry_projected_address_missing")
                global_blocked = True
        expected_candidates.append((source_address, projected, version))

    supplement_kinds = {str(node.kind) for node in materialized.supplements}

    def normalize_projected(address: LegalAddress) -> LegalAddress:
        if (
            address.root is None
            and address.path
            and address.path[0][0] in supplement_kinds
        ):
            return dc_replace(address, root="supplements")
        return address

    expected_candidates = [
        (source, normalize_projected(projected) if projected is not None else None, version)
        for source, projected, version in expected_candidates
    ]
    candidate_addresses = {
        projected for _source, projected, _version in expected_candidates if projected is not None
    }
    projected_sources: dict[LegalAddress, set[LegalAddress]] = {}
    for source_address, projected, _version in expected_candidates:
        if projected is not None:
            projected_sources.setdefault(projected, set()).add(source_address)
    if any(len(sources) > 1 for sources in projected_sources.values()):
        issues.append("temporary_expiry_projected_address_collision")
        blocked_addresses.update(
            projected
            for projected, sources in projected_sources.items()
            if len(sources) > 1
        )
        expected_candidates = [
            candidate
            for candidate in expected_candidates
            if candidate[1] is None
            or len(
                projected_sources[candidate[1]]
                if candidate[1] in projected_sources
                else set()
            ) == 1
        ]
        candidate_addresses = {
            projected
            for _source, projected, _version in expected_candidates
            if projected is not None
        }
    already_tombstoned = set(repeal_tombstone_addresses)

    def has_tombstoned_ancestor(address: LegalAddress) -> bool:
        ancestor = address.parent()
        while ancestor is not None:
            if ancestor in already_tombstoned or ancestor in candidate_addresses:
                return True
            ancestor = ancestor.parent()
        return False

    live_addresses = {
        address
        for address, _node in _iter_statute_nodes_with_address(
            materialized,
            preserve_compartment_roots=True,
        )
    }
    rows: list[TemporaryExpiryPresenceRow] = []
    for source_address, projected, version in expected_candidates:
        if projected is None:
            continue
        if projected in already_tombstoned or has_tombstoned_ancestor(projected):
            continue
        if projected in live_addresses:
            issues.append("temporary_expiry_address_still_present")
            blocked_addresses.add(projected)
            continue
        source = version.source
        if source is None or not source.statute_id:
            issues.append("temporary_expiry_unsourced_version")
            blocked_addresses.add(projected)
            continue
        rows.append(
            TemporaryExpiryPresenceRow(
                source_address=source_address,
                address=projected,
                source_statute=source.statute_id,
                effective=version.effective,
                enacted=source.enacted or version.enacted,
                expires=version.expires,
                content_hash=_checker_content_hash(version),
            )
        )

    normalized_blocked_addresses = {
        normalize_projected(address) for address in blocked_addresses
    }
    return _ExpectedRowsResult(
        tuple(sorted(rows, key=lambda row: (legal_address_sort_key(row.address), row.row_id))),
        tuple(sorted(set(issues))),
        tuple(sorted(normalized_blocked_addresses, key=legal_address_sort_key)),
        global_blocked,
    )


def _root_without_producer(account: TemporaryExpiryPresenceAccount) -> str:
    """Duplicate the account root recipe instead of calling its property."""

    # Keep this recipe visibly separate from ``temporary_expiry_presence._account_root``.
    # The checker must detect a producer/root mismatch, not bless it by reuse.
    from lawvm.substrate.roots import leaf_hash as checker_leaf_hash, seq_root as checker_seq_root

    return checker_leaf_hash(
        "core.temporary_expiry_presence.account.v1",
        {
            "schema": account.schema,
            "work_id": account.work_id,
            "as_of": account.as_of,
            "expiry_horizon": account.expiry_horizon,
            "query_type": account.query_type,
            "territory": account.territory,
            "rows_root": checker_seq_root(
                "core.temporary_expiry_presence.rows.v1",
                [_checker_row_id(row) for row in account.rows],
            ),
            "rows": [_checker_row_wire(row) for row in account.rows],
            "residuals": [_checker_residual_wire(residual) for residual in account.residuals],
            "replay_authorized": account.replay_authorized,
        },
    )


def check_temporary_expiry_presence_account(
    account: TemporaryExpiryPresenceAccount,
    *,
    subject: TemporaryExpiryPresenceSubject,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    materialized: IRStatute,
    repeal_tombstone_addresses: Iterable[LegalAddress] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
) -> TemporaryExpiryPresenceCheckResult:
    """Recompute the candidate population and exact PIT absence independently."""

    issues: list[str] = []
    if (
        account.work_id != subject.work_id
        or account.as_of != subject.as_of
        or account.expiry_horizon != subject.expiry_horizon
        or account.query_type != subject.query_type
        or account.territory != subject.territory
    ):
        issues.append("account_subject_mismatch")
    if materialized.statute_id != subject.work_id:
        issues.append("materialized_work_id_mismatch")
    materialized_as_of = materialized.metadata.get("materialized_as_of")
    if materialized_as_of != subject.as_of:
        issues.append("materialized_as_of_mismatch")
    if account.replay_authorized:
        issues.append("replay_authorized_must_be_false")
    if tuple(sorted(account.rows, key=lambda row: (legal_address_sort_key(row.address), row.row_id))) != account.rows:
        issues.append("rows_not_intrinsically_sorted")
    if len({row.address for row in account.rows}) != len(account.rows):
        issues.append("duplicate_projected_address")
    if account.residuals:
        issues.append("account_contains_residuals")

    (
        expected_rows,
        expected_issues,
        expected_blocked_addresses,
        expected_global_blocked,
    ) = _derive_expected_rows(
        account=account,
        timelines=dict(timelines),
        materialized=materialized,
        repeal_tombstone_addresses=repeal_tombstone_addresses,
        migration_events=migration_events,
    )
    issues.extend(expected_issues)
    if account.rows != expected_rows:
        issues.append("row_population_mismatch")
    recomputed_root = _root_without_producer(account)
    if recomputed_root != account.account_root:
        issues.append("account_root_mismatch")

    # Exact address equality, including root and sparse ordinals, prevents a
    # same-label node in another compartment from satisfying this check.
    live_addresses = {
        address
        for address, _node in _iter_statute_nodes_with_address(
            materialized,
            preserve_compartment_roots=True,
        )
    }
    if any(row.address in live_addresses for row in account.rows):
        issues.append(TemporaryExpiryPresenceResidualCode.MATERIALIZED_ADDRESS_PRESENT.value)

    projectable_row_ids: tuple[str, ...] = ()
    partial_issue_codes = {
        "account_contains_residuals",
        "temporary_expiry_unsourced_version",
        "temporary_expiry_projected_address_missing",
        "temporary_expiry_projected_address_collision",
        "temporary_expiry_version_conflict",
    }
    if account.rows == expected_rows and not expected_global_blocked and not (
        set(issues) - partial_issue_codes
    ):
        residual_addresses = tuple(
            residual.address for residual in account.residuals if residual.address is not None
        )
        blocked_addresses = (*residual_addresses, *expected_blocked_addresses)

        def related(left: LegalAddress, right: LegalAddress) -> bool:
            if left.root != right.root:
                return False
            if left == right:
                return True
            ancestor = right.parent()
            while ancestor is not None:
                if ancestor == left:
                    return True
                ancestor = ancestor.parent()
            ancestor = left.parent()
            while ancestor is not None:
                if ancestor == right:
                    return True
                ancestor = ancestor.parent()
            return False

        projectable_row_ids = tuple(
            row.row_id
            for row in account.rows
            if not any(related(row.address, address) for address in blocked_addresses)
        )
        if any(residual.address is None for residual in account.residuals):
            projectable_row_ids = ()

    return TemporaryExpiryPresenceCheckResult(
        valid=not issues,
        issue_codes=tuple(sorted(set(issues))),
        recomputed_root=recomputed_root,
        projectable_row_ids=projectable_row_ids,
    )


__all__ = [
    "TemporaryExpiryPresenceCheckResult",
    "check_temporary_expiry_presence_account",
]
