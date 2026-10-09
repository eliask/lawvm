"""Typed cumulative resource budgets and ingress conservation accounts."""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash

RESOURCE_BUDGET_PROTOCOL_ID: Final[str] = "lawvm.resource_budget.protocol.v1"
_BUDGET_DOMAIN: Final[str] = "resource_budget"
_ACCOUNT_DOMAIN: Final[str] = "ingress_account"
_MEMBER_DOMAIN: Final[str] = "ingress_member"
_EXHAUSTION_DOMAIN: Final[str] = "budget_exhaustion"

# Secure defaults mirror archive_safety's 1 GiB per-member spirit while
# adding cumulative dimensions represented by this evidence model.  Callers pass explicit
# budgets at ingress boundaries; ambient process env is never consulted.
_DEFAULT_EXPANDED_BYTES: Final[int] = 1024 * 1024 * 1024
_DEFAULT_MEMBER_COUNT: Final[int] = 100_000
_DEFAULT_NESTING_DEPTH: Final[int] = 32
_DEFAULT_STREAMED_BYTES: Final[int] = 1024 * 1024 * 1024
_DEFAULT_WALL_TIME_MS: Final[int] = 3_600_000
_DEFAULT_MEMORY_BYTES: Final[int] = 1024 * 1024 * 1024
_DEFAULT_DUPLICATE_NAME_COUNT: Final[int] = 1_000
_DEFAULT_MAX_COMPRESSION_RATIO: Final[int] = 200


class ResourceBudgetError(ValueError):
    """Malformed resource-budget carrier or protocol misuse."""


class BudgetDimension(StrEnum):
    """Closed set of cumulative ingress resource dimensions."""

    EXPANDED_BYTES = "expanded_bytes"
    MEMBER_COUNT = "member_count"
    NESTING_DEPTH = "nesting_depth"
    COMPRESSION_RATIO = "compression_ratio"
    STREAMED_BYTES = "streamed_bytes"
    WALL_TIME_MS = "wall_time_ms"
    MEMORY_BYTES = "memory_bytes"
    DUPLICATE_NAME_COUNT = "duplicate_name_count"
    PATHOLOGICAL_NAME_COUNT = "pathological_name_count"


class IngressMemberDisposition(StrEnum):
    """Per-member conservation disposition (accepted or rejected)."""

    ACCEPTED = "accepted"
    REJECTED_BUDGET = "rejected_budget"
    REJECTED_POLICY = "rejected_policy"


class IngressAccountStatus(StrEnum):
    """Whole-ingress account status — never silent success after exhaustion."""

    OPEN = "open"
    COMPLETE = "complete"
    BLOCKED_BUDGET = "blocked_budget"
    PARTIAL_BLOCKED = "partial_blocked"


def _require_text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise ResourceBudgetError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip():
        raise ResourceBudgetError(f"{field_name} must be stripped NFC text")
    if not allow_empty and not value:
        raise ResourceBudgetError(f"{field_name} must be non-empty")
    return value


def _require_nonneg_int[T](value: T, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise ResourceBudgetError(f"{field_name} must be a non-negative int")
    return value


def _require_positive_int[T](value: T, field_name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ResourceBudgetError(f"{field_name} must be a positive int")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResourceBudget:
    """Ingress-owned cumulative resource caps.

    Per-member declared size remains owned by ``archive_safety``; this
    carrier owns the *cumulative* envelope across an ingress account.
    """

    max_expanded_bytes: int = _DEFAULT_EXPANDED_BYTES
    max_member_count: int = _DEFAULT_MEMBER_COUNT
    max_nesting_depth: int = _DEFAULT_NESTING_DEPTH
    max_streamed_bytes: int = _DEFAULT_STREAMED_BYTES
    max_wall_time_ms: int = _DEFAULT_WALL_TIME_MS
    max_memory_bytes: int = _DEFAULT_MEMORY_BYTES
    max_duplicate_name_count: int = _DEFAULT_DUPLICATE_NAME_COUNT
    max_pathological_name_count: int = _DEFAULT_DUPLICATE_NAME_COUNT
    max_compression_ratio: int = _DEFAULT_MAX_COMPRESSION_RATIO
    budget_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "max_expanded_bytes",
            _require_positive_int(self.max_expanded_bytes, "max_expanded_bytes"),
        )
        object.__setattr__(
            self,
            "max_member_count",
            _require_positive_int(self.max_member_count, "max_member_count"),
        )
        object.__setattr__(
            self,
            "max_nesting_depth",
            _require_positive_int(self.max_nesting_depth, "max_nesting_depth"),
        )
        object.__setattr__(
            self,
            "max_streamed_bytes",
            _require_positive_int(self.max_streamed_bytes, "max_streamed_bytes"),
        )
        object.__setattr__(
            self,
            "max_wall_time_ms",
            _require_positive_int(self.max_wall_time_ms, "max_wall_time_ms"),
        )
        object.__setattr__(
            self,
            "max_memory_bytes",
            _require_positive_int(self.max_memory_bytes, "max_memory_bytes"),
        )
        object.__setattr__(
            self,
            "max_duplicate_name_count",
            _require_positive_int(
                self.max_duplicate_name_count, "max_duplicate_name_count"
            ),
        )
        object.__setattr__(
            self,
            "max_pathological_name_count",
            _require_positive_int(
                self.max_pathological_name_count, "max_pathological_name_count"
            ),
        )
        object.__setattr__(
            self,
            "max_compression_ratio",
            _require_positive_int(self.max_compression_ratio, "max_compression_ratio"),
        )
        object.__setattr__(self, "budget_id", leaf_hash(_BUDGET_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.resource_budget.budget.internal.v0",
            "protocol_id": RESOURCE_BUDGET_PROTOCOL_ID,
            "max_expanded_bytes": self.max_expanded_bytes,
            "max_member_count": self.max_member_count,
            "max_nesting_depth": self.max_nesting_depth,
            "max_streamed_bytes": self.max_streamed_bytes,
            "max_wall_time_ms": self.max_wall_time_ms,
            "max_memory_bytes": self.max_memory_bytes,
            "max_duplicate_name_count": self.max_duplicate_name_count,
            "max_pathological_name_count": self.max_pathological_name_count,
            "max_compression_ratio": self.max_compression_ratio,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "budget_id": self.budget_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BudgetExhaustion:
    """Typed fail-loud residual when a cumulative budget dimension is exceeded."""

    dimension: BudgetDimension
    attempted: int
    limit: int
    member_name: str
    detail: str
    exhaustion_id: str = field(init=False)
    blocking: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.dimension, BudgetDimension):
            raise ResourceBudgetError("dimension must BudgetDimension")
        object.__setattr__(self, "attempted", _require_nonneg_int(self.attempted, "attempted"))
        object.__setattr__(self, "limit", _require_positive_int(self.limit, "limit"))
        object.__setattr__(
            self, "member_name", _require_text(self.member_name, "member_name")
        )
        object.__setattr__(self, "detail", _require_text(self.detail, "detail"))
        if type(self.blocking) is not bool:
            raise ResourceBudgetError("blocking must bool")
        object.__setattr__(
            self,
            "exhaustion_id",
            leaf_hash(
                _EXHAUSTION_DOMAIN,
                {
                    "schema": "lawvm.resource_budget.exhaustion.internal.v0",
                    "dimension": self.dimension.value,
                    "attempted": self.attempted,
                    "limit": self.limit,
                    "member_name": self.member_name,
                    "detail": self.detail,
                    "blocking": self.blocking,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.resource_budget.exhaustion.internal.v0",
            "dimension": self.dimension.value,
            "attempted": self.attempted,
            "limit": self.limit,
            "member_name": self.member_name,
            "detail": self.detail,
            "blocking": self.blocking,
            "exhaustion_id": self.exhaustion_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IngressMemberRecord:
    """One retained accepted or rejected ingress member."""

    member_name: str
    disposition: IngressMemberDisposition
    declared_expanded_bytes: int
    compressed_bytes: int
    nesting_depth: int
    streamed_bytes: int
    wall_time_ms: int
    memory_bytes: int
    is_duplicate_name: bool = False
    is_pathological_name: bool = False
    exhaustion: BudgetExhaustion | None = None
    member_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "member_name", _require_text(self.member_name, "member_name")
        )
        if not isinstance(self.disposition, IngressMemberDisposition):
            raise ResourceBudgetError("disposition must IngressMemberDisposition")
        object.__setattr__(
            self,
            "declared_expanded_bytes",
            _require_nonneg_int(self.declared_expanded_bytes, "declared_expanded_bytes"),
        )
        object.__setattr__(
            self,
            "compressed_bytes",
            _require_nonneg_int(self.compressed_bytes, "compressed_bytes"),
        )
        object.__setattr__(
            self, "nesting_depth", _require_nonneg_int(self.nesting_depth, "nesting_depth")
        )
        object.__setattr__(
            self, "streamed_bytes", _require_nonneg_int(self.streamed_bytes, "streamed_bytes")
        )
        object.__setattr__(
            self, "wall_time_ms", _require_nonneg_int(self.wall_time_ms, "wall_time_ms")
        )
        object.__setattr__(
            self, "memory_bytes", _require_nonneg_int(self.memory_bytes, "memory_bytes")
        )
        if type(self.is_duplicate_name) is not bool:
            raise ResourceBudgetError("is_duplicate_name must bool")
        if type(self.is_pathological_name) is not bool:
            raise ResourceBudgetError("is_pathological_name must bool")
        if self.exhaustion is not None and type(self.exhaustion) is not BudgetExhaustion:
            raise ResourceBudgetError("exhaustion must BudgetExhaustion|None")
        if (
            self.disposition is IngressMemberDisposition.REJECTED_BUDGET
            and self.exhaustion is None
        ):
            raise ResourceBudgetError(
                "REJECTED_BUDGET members must carry a BudgetExhaustion residual"
            )
        object.__setattr__(
            self,
            "member_id",
            leaf_hash(
                _MEMBER_DOMAIN,
                {
                    "schema": "lawvm.resource_budget.member.internal.v0",
                    "member_name": self.member_name,
                    "disposition": self.disposition.value,
                    "declared_expanded_bytes": self.declared_expanded_bytes,
                    "compressed_bytes": self.compressed_bytes,
                    "nesting_depth": self.nesting_depth,
                    "streamed_bytes": self.streamed_bytes,
                    "wall_time_ms": self.wall_time_ms,
                    "memory_bytes": self.memory_bytes,
                    "is_duplicate_name": self.is_duplicate_name,
                    "is_pathological_name": self.is_pathological_name,
                    "exhaustion": (
                        None
                        if self.exhaustion is None
                        else self.exhaustion.to_canonical_dict()
                    ),
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.resource_budget.member.internal.v0",
            "member_name": self.member_name,
            "disposition": self.disposition.value,
            "declared_expanded_bytes": self.declared_expanded_bytes,
            "compressed_bytes": self.compressed_bytes,
            "nesting_depth": self.nesting_depth,
            "streamed_bytes": self.streamed_bytes,
            "wall_time_ms": self.wall_time_ms,
            "memory_bytes": self.memory_bytes,
            "is_duplicate_name": self.is_duplicate_name,
            "is_pathological_name": self.is_pathological_name,
            "exhaustion": (
                None if self.exhaustion is None else self.exhaustion.to_canonical_dict()
            ),
            "member_id": self.member_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IngressAccount:
    """Whole-ingress conservation account: every member retained.

    Exhaustion terminates as ``BLOCKED_BUDGET`` / ``PARTIAL_BLOCKED`` with
    typed residuals — never as success or silent absence.
    """

    ingress_id: str
    budget: ResourceBudget
    members: tuple[IngressMemberRecord, ...] = ()
    ingress_status: IngressAccountStatus = IngressAccountStatus.OPEN
    expanded_bytes_used: int = 0
    streamed_bytes_used: int = 0
    wall_time_ms_used: int = 0
    memory_bytes_high_water: int = 0
    duplicate_name_count: int = 0
    pathological_name_count: int = 0
    exhaustions: tuple[BudgetExhaustion, ...] = ()
    seen_names: tuple[str, ...] = ()
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "ingress_id", _require_text(self.ingress_id, "ingress_id"))
        if type(self.budget) is not ResourceBudget:
            raise ResourceBudgetError("budget must ResourceBudget")
        if type(self.members) is not tuple:
            raise ResourceBudgetError("members must be exactly tuple")
        for member in self.members:
            if type(member) is not IngressMemberRecord:
                raise ResourceBudgetError("members must IngressMemberRecord")
        if not isinstance(self.ingress_status, IngressAccountStatus):
            raise ResourceBudgetError("ingress_status must IngressAccountStatus")
        object.__setattr__(
            self,
            "expanded_bytes_used",
            _require_nonneg_int(self.expanded_bytes_used, "expanded_bytes_used"),
        )
        object.__setattr__(
            self,
            "streamed_bytes_used",
            _require_nonneg_int(self.streamed_bytes_used, "streamed_bytes_used"),
        )
        object.__setattr__(
            self,
            "wall_time_ms_used",
            _require_nonneg_int(self.wall_time_ms_used, "wall_time_ms_used"),
        )
        object.__setattr__(
            self,
            "memory_bytes_high_water",
            _require_nonneg_int(
                self.memory_bytes_high_water, "memory_bytes_high_water"
            ),
        )
        object.__setattr__(
            self,
            "duplicate_name_count",
            _require_nonneg_int(self.duplicate_name_count, "duplicate_name_count"),
        )
        object.__setattr__(
            self,
            "pathological_name_count",
            _require_nonneg_int(
                self.pathological_name_count, "pathological_name_count"
            ),
        )
        if type(self.exhaustions) is not tuple:
            raise ResourceBudgetError("exhaustions must be exactly tuple")
        for exhaustion in self.exhaustions:
            if type(exhaustion) is not BudgetExhaustion:
                raise ResourceBudgetError("exhaustions must BudgetExhaustion")
        if type(self.seen_names) is not tuple:
            raise ResourceBudgetError("seen_names must be exactly tuple")
        for name in self.seen_names:
            _require_text(name, "seen_names[]")
        if self.ingress_status in {
            IngressAccountStatus.BLOCKED_BUDGET,
            IngressAccountStatus.PARTIAL_BLOCKED,
        } and not self.exhaustions:
            raise ResourceBudgetError(
                "blocked ingress accounts must retain at least one BudgetExhaustion"
            )
        object.__setattr__(self, "account_root", leaf_hash(_ACCOUNT_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.resource_budget.ingress_account.internal.v0",
            "protocol_id": RESOURCE_BUDGET_PROTOCOL_ID,
            "ingress_id": self.ingress_id,
            "budget": self.budget.to_canonical_dict(),
            "members": [member.to_canonical_dict() for member in self.members],
            "ingress_status": self.ingress_status.value,
            "expanded_bytes_used": self.expanded_bytes_used,
            "streamed_bytes_used": self.streamed_bytes_used,
            "wall_time_ms_used": self.wall_time_ms_used,
            "memory_bytes_high_water": self.memory_bytes_high_water,
            "duplicate_name_count": self.duplicate_name_count,
            "pathological_name_count": self.pathological_name_count,
            "exhaustions": [item.to_canonical_dict() for item in self.exhaustions],
            "seen_names": list(self.seen_names),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "account_root": self.account_root}

    @property
    def accepted_members(self) -> tuple[IngressMemberRecord, ...]:
        return tuple(
            member
            for member in self.members
            if member.disposition is IngressMemberDisposition.ACCEPTED
        )

    @property
    def rejected_members(self) -> tuple[IngressMemberRecord, ...]:
        return tuple(
            member
            for member in self.members
            if member.disposition is not IngressMemberDisposition.ACCEPTED
        )

    @property
    def claims_complete_success(self) -> bool:
        return (
            self.ingress_status is IngressAccountStatus.COMPLETE
            and not self.exhaustions
            and not self.rejected_members
        )


def open_ingress_account(*, ingress_id: str, budget: ResourceBudget) -> IngressAccount:
    """Open an empty ingress account under an explicit cumulative budget."""

    return IngressAccount(ingress_id=ingress_id, budget=budget)


def _exhaustion(
    dimension: BudgetDimension,
    *,
    attempted: int,
    limit: int,
    member_name: str,
    detail: str,
) -> BudgetExhaustion:
    return BudgetExhaustion(
        dimension=dimension,
        attempted=attempted,
        limit=limit,
        member_name=member_name,
        detail=detail,
    )


def admit_ingress_member(
    account: IngressAccount,
    *,
    member_name: str,
    declared_expanded_bytes: int,
    compressed_bytes: int = 0,
    nesting_depth: int = 0,
    streamed_bytes: int | None = None,
    wall_time_ms: int = 0,
    memory_bytes: int = 0,
    pathological_name: bool = False,
) -> IngressAccount:
    """Admit or reject one member under the account's cumulative budget.

    Always retains the member record.  Exhaustion flips the account to a
    blocked status with a typed ``BudgetExhaustion`` — fail loud, never
    silent skip.
    """

    if type(account) is not IngressAccount:
        raise ResourceBudgetError("account must IngressAccount")
    if account.ingress_status not in {
        IngressAccountStatus.OPEN,
        IngressAccountStatus.PARTIAL_BLOCKED,
    }:
        raise ResourceBudgetError(
            f"cannot admit members into a {account.ingress_status.value} ingress account"
        )

    name = _require_text(member_name, "member_name")
    expanded = _require_nonneg_int(declared_expanded_bytes, "declared_expanded_bytes")
    compressed = _require_nonneg_int(compressed_bytes, "compressed_bytes")
    depth = _require_nonneg_int(nesting_depth, "nesting_depth")
    streamed = _require_nonneg_int(
        expanded if streamed_bytes is None else streamed_bytes, "streamed_bytes"
    )
    wall = _require_nonneg_int(wall_time_ms, "wall_time_ms")
    memory = _require_nonneg_int(memory_bytes, "memory_bytes")
    if type(pathological_name) is not bool:
        raise ResourceBudgetError("pathological_name must bool")

    budget = account.budget
    is_duplicate = name in account.seen_names
    duplicate_count = account.duplicate_name_count + (1 if is_duplicate else 0)
    pathological_count = account.pathological_name_count + (1 if pathological_name else 0)
    member_count_after = len(account.members) + 1
    expanded_after = account.expanded_bytes_used + expanded
    streamed_after = account.streamed_bytes_used + streamed
    wall_after = account.wall_time_ms_used + wall
    memory_high = max(account.memory_bytes_high_water, memory)

    checks: tuple[tuple[BudgetDimension, int, int, str], ...] = (
        (
            BudgetDimension.MEMBER_COUNT,
            member_count_after,
            budget.max_member_count,
            "cumulative member count would exceed the ingress budget",
        ),
        (
            BudgetDimension.EXPANDED_BYTES,
            expanded_after,
            budget.max_expanded_bytes,
            "cumulative expanded bytes would exceed the ingress budget",
        ),
        (
            BudgetDimension.STREAMED_BYTES,
            streamed_after,
            budget.max_streamed_bytes,
            "cumulative streamed bytes would exceed the ingress budget",
        ),
        (
            BudgetDimension.NESTING_DEPTH,
            depth,
            budget.max_nesting_depth,
            "member nesting depth exceeds the ingress budget",
        ),
        (
            BudgetDimension.WALL_TIME_MS,
            wall_after,
            budget.max_wall_time_ms,
            "cumulative wall time would exceed the ingress budget",
        ),
        (
            BudgetDimension.MEMORY_BYTES,
            memory_high,
            budget.max_memory_bytes,
            "memory high-water would exceed the ingress budget",
        ),
        (
            BudgetDimension.DUPLICATE_NAME_COUNT,
            duplicate_count,
            budget.max_duplicate_name_count,
            "duplicate-name count would exceed the ingress budget",
        ),
        (
            BudgetDimension.PATHOLOGICAL_NAME_COUNT,
            pathological_count,
            budget.max_pathological_name_count,
            "pathological-name count would exceed the ingress budget",
        ),
    )
    if compressed > 0:
        ratio = expanded // compressed if expanded >= compressed else 1
        checks = (
            *checks,
            (
                BudgetDimension.COMPRESSION_RATIO,
                ratio,
                budget.max_compression_ratio,
                "declared compression ratio exceeds the ingress budget",
            ),
        )

    for dimension, attempted, limit, detail in checks:
        if attempted > limit:
            exhaustion = _exhaustion(
                dimension,
                attempted=attempted,
                limit=limit,
                member_name=name,
                detail=detail,
            )
            rejected = IngressMemberRecord(
                member_name=name,
                disposition=IngressMemberDisposition.REJECTED_BUDGET,
                declared_expanded_bytes=expanded,
                compressed_bytes=compressed,
                nesting_depth=depth,
                streamed_bytes=streamed,
                wall_time_ms=wall,
                memory_bytes=memory,
                is_duplicate_name=is_duplicate,
                is_pathological_name=pathological_name,
                exhaustion=exhaustion,
            )
            had_accepted = bool(account.accepted_members)
            status = (
                IngressAccountStatus.PARTIAL_BLOCKED
                if had_accepted
                else IngressAccountStatus.BLOCKED_BUDGET
            )
            return replace(
                account,
                members=(*account.members, rejected),
                ingress_status=status,
                exhaustions=(*account.exhaustions, exhaustion),
                seen_names=(*account.seen_names, name)
                if name not in account.seen_names
                else account.seen_names,
                # Counters freeze at pre-admit values on rejection so the
                # account does not pretend the rejected load was consumed.
            )

    accepted = IngressMemberRecord(
        member_name=name,
        disposition=IngressMemberDisposition.ACCEPTED,
        declared_expanded_bytes=expanded,
        compressed_bytes=compressed,
        nesting_depth=depth,
        streamed_bytes=streamed,
        wall_time_ms=wall,
        memory_bytes=memory,
        is_duplicate_name=is_duplicate,
        is_pathological_name=pathological_name,
    )
    return replace(
        account,
        members=(*account.members, accepted),
        expanded_bytes_used=expanded_after,
        streamed_bytes_used=streamed_after,
        wall_time_ms_used=wall_after,
        memory_bytes_high_water=memory_high,
        duplicate_name_count=duplicate_count,
        pathological_name_count=pathological_count,
        seen_names=(*account.seen_names, name)
        if name not in account.seen_names
        else account.seen_names,
        ingress_status=IngressAccountStatus.OPEN,
    )


def complete_ingress_account(account: IngressAccount) -> IngressAccount:
    """Seal an open account as COMPLETE only when no budget residual remains."""

    if type(account) is not IngressAccount:
        raise ResourceBudgetError("account must IngressAccount")
    if account.exhaustions or account.ingress_status in {
        IngressAccountStatus.BLOCKED_BUDGET,
        IngressAccountStatus.PARTIAL_BLOCKED,
    }:
        raise ResourceBudgetError(
            "cannot complete an ingress account that carries budget exhaustion"
        )
    return replace(account, ingress_status=IngressAccountStatus.COMPLETE)
