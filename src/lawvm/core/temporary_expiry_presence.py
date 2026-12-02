"""Bounded account for provisions that disappear solely at temporary expiry.

This owner accounts for one materialization fact: an expired temporary version
or a checked standalone end left no eligible version at the exact PIT address.
The checked row supplies evidence for the downstream tombstone projection. The
account is not a replay permit, a lifecycle store, or an original-enactment claim.
"""

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, NamedTuple

from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.timeline_addresses import (
    LegalAddressSortKey,
    legal_address_identity_token,
    legal_address_sort_key,
)
from lawvm.core.timeline_occurrence import StandaloneEventReplaceVersion
from lawvm.core.timeline_results import TombstoneRecord
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root


TEMPORARY_EXPIRY_PRESENCE_SCHEMA = "lawvm.temporary_expiry_presence_account.v1"
TEMPORARY_EXPIRY_PRESENCE_RULE_ID = "core.temporary_expiry_presence.v1"


class TemporaryExpiryPresenceResidualCode(StrEnum):
    """Closed residual vocabulary for this bounded account."""

    UNSOURCED_VERSION = "temporary_expiry_unsourced_version"
    PROJECTED_ADDRESS_MISSING = "temporary_expiry_projected_address_missing"
    PROJECTED_ADDRESS_COLLISION = "temporary_expiry_projected_address_collision"
    VERSION_CONFLICT = "temporary_expiry_version_conflict"
    MATERIALIZED_ADDRESS_PRESENT = "temporary_expiry_address_still_present"


class TemporaryExpiryPresenceDisposition(StrEnum):
    OWNED_PIT_ABSENCE = "owned_pit_absence"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryPresenceSubject:
    """Independent subject/query binding supplied by the materializer."""

    work_id: str
    as_of: str
    expiry_horizon: str
    query_type: Literal["governing", "in_force"]
    territory: str | None

    def __post_init__(self) -> None:
        _require_text(self.work_id, "TemporaryExpiryPresenceSubject.work_id")
        _require_date(self.as_of, "TemporaryExpiryPresenceSubject.as_of")
        _require_date(self.expiry_horizon, "TemporaryExpiryPresenceSubject.expiry_horizon")
        if self.query_type not in {"governing", "in_force"}:
            raise ValueError("TemporaryExpiryPresenceSubject.query_type is unsupported")
        if self.territory is not None:
            _require_text(self.territory, "TemporaryExpiryPresenceSubject.territory")


def _require_text(value: JsonValue, name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} must be an exact str")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _require_date(value: str, name: str, *, allow_empty: bool = False) -> str:
    _require_text(value, name, allow_empty=allow_empty)
    if not value:
        return value
    if value == "0000-00-00":
        return value
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO calendar date") from exc
    return value


def _address_payload(address: LegalAddress) -> dict[str, JsonValue]:
    return {
        "path": [[kind, label] for kind, label in address.path],
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "special": address.special.value if address.special is not None else None,
        "root": address.root,
    }


def _version_content_hash(version: ProvisionVersion) -> str:
    if version.content_hash:
        return version.content_hash
    return structural_subtree_hash(version.content)


def temporary_expiry_version_discriminator(version: ProvisionVersion) -> str:
    """Return the intrinsic identity of one typed temporary version.

    The discriminator intentionally excludes ``operation_sequence`` and list
    position.  It is evidence for a bounded snapshot account, not a durable
    cross-snapshot identity.
    """

    source_statute = version.source.statute_id if version.source is not None else ""
    return leaf_hash(
        "core.temporary_expiry_presence.version.v1",
        {
            "source_statute": source_statute,
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "content_hash": _version_content_hash(version),
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryCandidate:
    """Typed candidate crossing the materialization selection boundary."""

    source_address: LegalAddress
    projected_address: LegalAddress | None
    version: ProvisionVersion

    def __post_init__(self) -> None:
        if type(self.source_address) is not LegalAddress or not self.source_address.path:
            raise TypeError("TemporaryExpiryCandidate.source_address must be a non-empty LegalAddress")
        if self.projected_address is not None and type(self.projected_address) is not LegalAddress:
            raise TypeError("TemporaryExpiryCandidate.projected_address must be LegalAddress or None")
        if type(self.version) is not ProvisionVersion:
            raise TypeError("TemporaryExpiryCandidate.version must be ProvisionVersion")
        if self.version.variant_kind != "temporary" or not self.version.expires:
            raise ValueError("TemporaryExpiryCandidate.version must be an expiring temporary version")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryPresenceRow:
    """One exact projected address owned as a temporary-expiry absence."""

    source_address: LegalAddress
    address: LegalAddress
    source_statute: str
    effective: str
    enacted: str
    expires: str
    content_hash: str
    disposition: TemporaryExpiryPresenceDisposition = (
        TemporaryExpiryPresenceDisposition.OWNED_PIT_ABSENCE
    )

    def __post_init__(self) -> None:
        for name, value in (
            ("source_address", self.source_address),
            ("address", self.address),
        ):
            if type(value) is not LegalAddress or not value.path:
                raise TypeError(f"TemporaryExpiryPresenceRow.{name} must be a non-empty LegalAddress")
        _require_text(self.source_statute, "TemporaryExpiryPresenceRow.source_statute")
        _require_date(self.effective, "TemporaryExpiryPresenceRow.effective")
        _require_date(self.enacted, "TemporaryExpiryPresenceRow.enacted", allow_empty=True)
        _require_date(self.expires, "TemporaryExpiryPresenceRow.expires")
        if self.effective > self.expires:
            raise ValueError("temporary expiry row expires before it is effective")
        _require_text(self.content_hash, "TemporaryExpiryPresenceRow.content_hash")
        if type(self.disposition) is not TemporaryExpiryPresenceDisposition:
            raise TypeError("TemporaryExpiryPresenceRow.disposition must be typed")

    def version_discriminator(self) -> str:
        return leaf_hash(
            "core.temporary_expiry_presence.version.v1",
            {
                "source_statute": self.source_statute,
                "effective": self.effective,
                "enacted": self.enacted,
                "expires": self.expires,
                "content_hash": self.content_hash,
            },
        )

    @property
    def row_id(self) -> str:
        return leaf_hash(
            "core.temporary_expiry_presence.row.v1",
            {
                "source_address": _address_payload(self.source_address),
                "address": _address_payload(self.address),
                "version_discriminator": self.version_discriminator(),
                "disposition": self.disposition.value,
            },
        )

    def to_wire(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "source_address": _address_payload(self.source_address),
            "address": _address_payload(self.address),
            "source_statute": self.source_statute,
            "effective": self.effective,
            "enacted": self.enacted,
            "expires": self.expires,
            "content_hash": self.content_hash,
            "version_discriminator": self.version_discriminator(),
            "disposition": self.disposition.value,
        }

    def to_tombstone_record(self) -> TombstoneRecord:
        """Project the checked row into the legacy additive evidence surface."""

        kind, label = self.address.path[-1]
        return TombstoneRecord(
            address=self.address,
            kind=kind,
            label=label,
            source_statute=self.source_statute,
            # TombstoneRecord.effective is the exclusive expiry cutoff.  This
            # preserves the historical projection while the account retains
            # the version's own effective date separately.
            effective=self.expires,
            enacted=self.enacted,
            variant_kind="temporary",
            op_id="",
            disposition="temporary_expiry",
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryPresenceResidual:
    code: TemporaryExpiryPresenceResidualCode
    detail: str
    address: LegalAddress | None = None
    blocking: bool = True

    def __post_init__(self) -> None:
        if type(self.code) is not TemporaryExpiryPresenceResidualCode:
            raise TypeError("TemporaryExpiryPresenceResidual.code must be typed")
        _require_text(self.detail, "TemporaryExpiryPresenceResidual.detail")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("TemporaryExpiryPresenceResidual.address must be LegalAddress or None")
        if type(self.blocking) is not bool:
            raise TypeError("TemporaryExpiryPresenceResidual.blocking must be bool")

    def to_wire(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "detail": self.detail,
            "address": _address_payload(self.address) if self.address is not None else None,
            "blocking": self.blocking,
        }


class _TemporaryExpiryPresenceSortKey(NamedTuple):
    address: LegalAddressSortKey
    source_address: LegalAddressSortKey
    version_discriminator: str
    row_id: str


def _row_sort_key(
    row: TemporaryExpiryPresenceRow,
) -> _TemporaryExpiryPresenceSortKey:
    address_key = legal_address_sort_key(row.address)
    source_key = legal_address_sort_key(row.source_address)
    return _TemporaryExpiryPresenceSortKey(
        address_key,
        source_key,
        row.version_discriminator(),
        row.row_id,
    )


def _residual_sort_key(
    residual: TemporaryExpiryPresenceResidual,
) -> tuple[str | int, ...]:
    return (
        residual.code.value,
        legal_address_identity_token(residual.address) if residual.address else "",
        residual.detail,
        residual.blocking,
    )


def _account_root_for_parts(
    *,
    schema: str,
    work_id: str,
    as_of: str,
    expiry_horizon: str,
    query_type: Literal["governing", "in_force"],
    territory: str | None,
    rows: tuple[TemporaryExpiryPresenceRow, ...],
    residuals: tuple[TemporaryExpiryPresenceResidual, ...],
    replay_authorized: bool,
) -> str:
    return leaf_hash(
        "core.temporary_expiry_presence.account.v1",
        {
            "schema": schema,
            "work_id": work_id,
            "as_of": as_of,
            "expiry_horizon": expiry_horizon,
            "query_type": query_type,
            "territory": territory,
            "rows_root": seq_root(
                "core.temporary_expiry_presence.rows.v1",
                [row.row_id for row in rows],
            ),
            "rows": tuple(row.to_wire() for row in rows),
            "residuals": tuple(residual.to_wire() for residual in residuals),
            "replay_authorized": replay_authorized,
        },
    )


def _recomputed_account_root(account: TemporaryExpiryPresenceAccount) -> str:
    return _account_root_for_parts(
        schema=account.schema,
        work_id=account.work_id,
        as_of=account.as_of,
        expiry_horizon=account.expiry_horizon,
        query_type=account.query_type,
        territory=account.territory,
        rows=account.rows,
        residuals=account.residuals,
        replay_authorized=account.replay_authorized,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryPresenceAccount:
    work_id: str
    as_of: str
    expiry_horizon: str
    query_type: Literal["governing", "in_force"]
    territory: str | None
    account_root: str
    rows: tuple[TemporaryExpiryPresenceRow, ...] = ()
    residuals: tuple[TemporaryExpiryPresenceResidual, ...] = ()
    schema: str = TEMPORARY_EXPIRY_PRESENCE_SCHEMA
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        _require_text(self.work_id, "TemporaryExpiryPresenceAccount.work_id")
        _require_date(self.as_of, "TemporaryExpiryPresenceAccount.as_of")
        _require_date(self.expiry_horizon, "TemporaryExpiryPresenceAccount.expiry_horizon")
        if self.query_type not in {"governing", "in_force"}:
            raise ValueError("TemporaryExpiryPresenceAccount.query_type is unsupported")
        if self.territory is not None:
            _require_text(self.territory, "TemporaryExpiryPresenceAccount.territory")
        if self.schema != TEMPORARY_EXPIRY_PRESENCE_SCHEMA:
            raise ValueError("TemporaryExpiryPresenceAccount.schema is unsupported")
        _require_text(self.account_root, "TemporaryExpiryPresenceAccount.account_root")
        rows = tuple(self.rows)
        residuals = tuple(self.residuals)
        if any(type(row) is not TemporaryExpiryPresenceRow for row in rows):
            raise TypeError("TemporaryExpiryPresenceAccount.rows must contain typed rows")
        if any(type(residual) is not TemporaryExpiryPresenceResidual for residual in residuals):
            raise TypeError("TemporaryExpiryPresenceAccount.residuals must contain typed residuals")
        if rows != tuple(sorted(rows, key=_row_sort_key)):
            raise ValueError("TemporaryExpiryPresenceAccount.rows must be intrinsically sorted")
        if residuals != tuple(sorted(residuals, key=_residual_sort_key)):
            raise ValueError("TemporaryExpiryPresenceAccount.residuals must be intrinsically sorted")
        if len({row.row_id for row in rows}) != len(rows):
            raise ValueError("TemporaryExpiryPresenceAccount.rows must have unique row ids")
        if len({row.address for row in rows}) != len(rows):
            raise ValueError("TemporaryExpiryPresenceAccount.rows must have unique addresses")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TemporaryExpiryPresenceAccount.replay_authorized is fixed false")
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "residuals", residuals)

    def complete(self) -> bool:
        return not self.residuals

    def to_wire(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "rule_id": TEMPORARY_EXPIRY_PRESENCE_RULE_ID,
            "work_id": self.work_id,
            "as_of": self.as_of,
            "expiry_horizon": self.expiry_horizon,
            "query_type": self.query_type,
            "territory": self.territory,
            "rows": [row.to_wire() for row in self.rows],
            "residuals": [residual.to_wire() for residual in self.residuals],
            "account_root": self.account_root,
            "replay_authorized": self.replay_authorized,
        }

    def to_tombstone_records(
        self,
        *,
        row_ids: Collection[str] | None = None,
    ) -> tuple[TombstoneRecord, ...]:
        """Project rows explicitly admitted by the independent checker.

        The no-argument form remains fail-closed for callers that have not
        supplied a checked row set.  A checker may admit address-local rows
        from a globally residual account when unrelated candidates remain
        unresolved; the residual stays visible on the account and materializer.
        """

        if row_ids is None and not self.complete():
            return ()
        selected_ids = set(row_ids) if row_ids is not None else None
        return tuple(
            row.to_tombstone_record()
            for row in self.rows
            if selected_ids is None or row.row_id in selected_ids
        )


def _candidate_version_sort_key(candidate: TemporaryExpiryCandidate) -> tuple[str | int, ...]:
    version = candidate.version
    return (
        version.expires,
        version.effective,
        version.enacted,
        _version_content_hash(version),
        version.source.statute_id if version.source is not None else "",
    )


def build_temporary_expiry_presence_account(
    *,
    work_id: str,
    as_of: str,
    expiry_horizon: str,
    query_type: Literal["governing", "in_force"],
    territory: str | None,
    candidates: Sequence[TemporaryExpiryCandidate],
    active: Mapping[LegalAddress, IRNode | None],
    active_versions: Mapping[LegalAddress, ProvisionVersion],
    already_tombstoned: Collection[LegalAddress],
    scope_end: StandaloneEventReplaceVersion | None = None,
) -> TemporaryExpiryPresenceAccount:
    """Build the closed account from typed materialization candidates."""

    candidate_values = tuple(candidates)
    grouped: dict[LegalAddress, list[TemporaryExpiryCandidate]] = {}
    residuals: list[TemporaryExpiryPresenceResidual] = []
    for candidate in candidate_values:
        if type(candidate) is not TemporaryExpiryCandidate:
            raise TypeError(
                "build_temporary_expiry_presence_account.candidates must contain "
                "TemporaryExpiryCandidate values"
            )
        if candidate.projected_address is None:
            residuals.append(
                TemporaryExpiryPresenceResidual(
                    code=TemporaryExpiryPresenceResidualCode.PROJECTED_ADDRESS_MISSING,
                    address=candidate.source_address,
                    detail=(
                        "temporary expiry candidate has no projected PIT address; "
                        "migration branch/continuity remains outside this bounded account"
                    ),
                )
            )
            continue
        grouped.setdefault(candidate.projected_address, []).append(candidate)

    selected: list[TemporaryExpiryCandidate] = []
    for projected_address, group in sorted(grouped.items(), key=lambda item: legal_address_sort_key(item[0])):
        unique_versions = {
            temporary_expiry_version_discriminator(candidate.version): candidate
            for candidate in group
        }
        if len({candidate.source_address for candidate in group}) > 1:
            residuals.append(
                TemporaryExpiryPresenceResidual(
                    code=TemporaryExpiryPresenceResidualCode.PROJECTED_ADDRESS_COLLISION,
                    address=projected_address,
                    detail=(
                        "multiple source addresses project to one temporary-expiry "
                        f"PIT address: {tuple(sorted(legal_address_identity_token(item.source_address) for item in group))!r}"
                    ),
                )
            )
            continue
        if len(unique_versions) > 1:
            ordered = tuple(sorted(group, key=_candidate_version_sort_key, reverse=True))
            latest_expiry = ordered[0].version.expires
            latest_cutoff = tuple(
                item for item in ordered if item.version.expires == latest_expiry
            )
            latest_rank = max(
                (item.version.effective, item.version.enacted)
                for item in latest_cutoff
            )
            latest = tuple(
                item
                for item in latest_cutoff
                if (item.version.effective, item.version.enacted) == latest_rank
            )
            if len(
                {
                    temporary_expiry_version_discriminator(item.version)
                    for item in latest
                }
            ) > 1:
                residuals.append(
                    TemporaryExpiryPresenceResidual(
                        code=TemporaryExpiryPresenceResidualCode.VERSION_CONFLICT,
                        address=projected_address,
                        detail=(
                            "temporary-expiry versions have an unresolved same-cutoff "
                            f"conflict at {legal_address_identity_token(projected_address)}"
                        ),
                    )
                )
                continue
            selected.append(ordered[0])
        else:
            selected.append(next(iter(unique_versions.values())))

    candidate_addresses = {
        candidate.projected_address
        for candidate in selected
        if candidate.projected_address is not None
    }
    already_tombstoned_set = set(already_tombstoned)

    def has_tombstoned_ancestor(address: LegalAddress) -> bool:
        ancestor = address.parent()
        while ancestor is not None:
            if ancestor in already_tombstoned_set or ancestor in candidate_addresses:
                return True
            ancestor = ancestor.parent()
        return False

    rows: list[TemporaryExpiryPresenceRow] = []
    for candidate in selected:
        projected_address = candidate.projected_address
        version = candidate.version
        if projected_address is None or has_tombstoned_ancestor(projected_address):
            continue
        if projected_address in already_tombstoned_set:
            continue
        if active.get(projected_address) is not None or active_versions.get(projected_address) is not None:
            continue
        source = version.source
        if (
            scope_end is not None
            and candidate.source_address == projected_address == scope_end.address
            and version == scope_end.successor_version
        ):
            # The end act witnesses absence, not the creation of the wording.
            source = scope_end.event_subject.event.source
        if source is None or not source.statute_id:
            residuals.append(
                TemporaryExpiryPresenceResidual(
                    code=TemporaryExpiryPresenceResidualCode.UNSOURCED_VERSION,
                    address=projected_address,
                    detail=(
                        "temporary-expiry candidate has no source statute; "
                        "the absence remains unowned"
                    ),
                )
            )
            continue
        rows.append(
            TemporaryExpiryPresenceRow(
                source_address=candidate.source_address,
                address=projected_address,
                source_statute=source.statute_id,
                effective=version.effective,
                enacted=source.enacted or version.enacted,
                expires=version.expires,
                content_hash=_version_content_hash(version),
            )
        )

    rows_tuple = tuple(sorted(rows, key=_row_sort_key))
    residuals_tuple = tuple(sorted(residuals, key=_residual_sort_key))
    account_root = _account_root_for_parts(
        schema=TEMPORARY_EXPIRY_PRESENCE_SCHEMA,
        work_id=work_id,
        as_of=as_of,
        expiry_horizon=expiry_horizon,
        query_type=query_type,
        territory=territory,
        rows=rows_tuple,
        residuals=residuals_tuple,
        replay_authorized=False,
    )
    return TemporaryExpiryPresenceAccount(
        work_id=work_id,
        as_of=as_of,
        expiry_horizon=expiry_horizon,
        query_type=query_type,
        territory=territory,
        account_root=account_root,
        rows=rows_tuple,
        residuals=residuals_tuple,
    )


__all__ = [
    "TEMPORARY_EXPIRY_PRESENCE_RULE_ID",
    "TEMPORARY_EXPIRY_PRESENCE_SCHEMA",
    "TemporaryExpiryCandidate",
    "TemporaryExpiryPresenceAccount",
    "TemporaryExpiryPresenceDisposition",
    "TemporaryExpiryPresenceResidual",
    "TemporaryExpiryPresenceResidualCode",
    "TemporaryExpiryPresenceRow",
    "TemporaryExpiryPresenceSubject",
    "build_temporary_expiry_presence_account",
    "temporary_expiry_version_discriminator",
]
