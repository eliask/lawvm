"""Evidence-only frontier obligation dependency-cycle detector.

Operational progress among unfinished frontier obligations can deadlock when
``A`` waits on ``B`` and ``B`` waits on ``A`` (or a longer cycle).  This module
projects a tiny :class:`ProgressObligation` view — typically over
:class:`~lawvm.core.frontier_work_item.FrontierWorkItem` rows plus an explicit
``depends_on`` edge map — and reports cycles as typed residuals.

Nonclaims (deliberate):
- Does **not** authorize mutation, close claims, invalidate artifacts, clear
  blocking findings, or auto-unblock frontier work.
- Does **not** classify semantic-rule meaning changes or supersede claims
  (that invalidation lane waits on a sealed premise graph).
- Unknown ``depends_on`` targets are ignored for cycle membership (no phantom
  nodes); duplicate obligation ids are rejected at the account boundary.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Final, Literal

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.projection_rows import require_string_tuple

PROGRESS_OBLIGATION_SCHEMA: Final[str] = (
    "lawvm.frontier.progress_obligation.internal.v0"
)
OBLIGATION_CYCLE_ACCOUNT_SCHEMA: Final[str] = (
    "lawvm.frontier.obligation_cycle_account.internal.v0"
)
OBLIGATION_CYCLE_RESIDUAL_SCHEMA: Final[str] = (
    "lawvm.frontier.obligation_cycle_residual.internal.v0"
)

FRONTIER_OBLIGATION_CYCLE_RULE_ID: Final[str] = (
    "frontier.obligation_dependency_cycle.v0"
)
FRONTIER_OBLIGATION_STRING_RULE_ID: Final[str] = (
    "frontier.obligation_cycle.string_field"
)
FRONTIER_OBLIGATION_SEQUENCE_RULE_ID: Final[str] = (
    "frontier.obligation_cycle.string_sequence"
)


class ObligationCycleResidualCode(StrEnum):
    """Closed residual vocabulary for frontier obligation-graph evidence."""

    OBLIGATION_DEPENDENCY_CYCLE = "FRONTIER.OBLIGATION_DEPENDENCY_CYCLE"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProgressObligation:
    """Evidence-only progress node projected from frontier / proof obligations.

    ``depends_on`` names other ``obligation_id`` values this node waits on.
    Edges are caller-supplied; this carrier never invents dependencies from
    text, list position, or shared missing-proof labels.
    """

    obligation_id: str
    work_item_id: str
    depends_on: tuple[str, ...] = ()
    owner_phase: str = ""
    missing_proofs: tuple[str, ...] = ()
    frontier_family: str = ""

    schema: ClassVar[str] = PROGRESS_OBLIGATION_SCHEMA
    replay_authorized: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "obligation_id",
            _required_string("obligation_id", self.obligation_id),
        )
        object.__setattr__(
            self,
            "work_item_id",
            _required_string("work_item_id", self.work_item_id),
        )
        object.__setattr__(
            self,
            "owner_phase",
            _optional_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(
            self,
            "frontier_family",
            _optional_string("frontier_family", self.frontier_family),
        )
        depends = require_string_tuple(
            self.depends_on,
            subject="ProgressObligation.depends_on",
            rule_id=FRONTIER_OBLIGATION_SEQUENCE_RULE_ID,
        )
        if len(set(depends)) != len(depends):
            raise ValueError(
                "ProgressObligation.depends_on must be unique; "
                f"rule_id={FRONTIER_OBLIGATION_SEQUENCE_RULE_ID}"
            )
        object.__setattr__(self, "depends_on", tuple(sorted(depends)))
        object.__setattr__(
            self,
            "missing_proofs",
            require_string_tuple(
                self.missing_proofs,
                subject="ProgressObligation.missing_proofs",
                rule_id=FRONTIER_OBLIGATION_SEQUENCE_RULE_ID,
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "obligation_id": self.obligation_id,
            "work_item_id": self.work_item_id,
            "depends_on": list(self.depends_on),
            "owner_phase": self.owner_phase,
            "missing_proofs": list(self.missing_proofs),
            "frontier_family": self.frontier_family,
            "replay_authorized": False,
            "effect_execution_authorization": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObligationCycleResidual:
    """One typed cycle residual; evidence only, never a mutation permit."""

    code: ObligationCycleResidualCode
    cycle_obligation_ids: tuple[str, ...]
    detail: str
    blocking: bool = True

    schema: ClassVar[str] = OBLIGATION_CYCLE_RESIDUAL_SCHEMA
    replay_authorized: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not ObligationCycleResidualCode:
            raise TypeError(
                "ObligationCycleResidual.code must be ObligationCycleResidualCode"
            )
        ids = require_string_tuple(
            self.cycle_obligation_ids,
            subject="ObligationCycleResidual.cycle_obligation_ids",
            rule_id=FRONTIER_OBLIGATION_SEQUENCE_RULE_ID,
        )
        if len(ids) < 1:
            raise ValueError(
                "ObligationCycleResidual.cycle_obligation_ids must be non-empty"
            )
        if len(set(ids)) != len(ids):
            raise ValueError(
                "ObligationCycleResidual.cycle_obligation_ids must be unique"
            )
        object.__setattr__(self, "cycle_obligation_ids", ids)
        object.__setattr__(
            self,
            "detail",
            _required_string("detail", self.detail),
        )
        if type(self.blocking) is not bool:
            raise TypeError("ObligationCycleResidual.blocking must be bool")

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "code": str(self.code),
            "cycle_obligation_ids": list(self.cycle_obligation_ids),
            "detail": self.detail,
            "blocking": self.blocking,
            "replay_authorized": False,
            "effect_execution_authorization": False,
            "rule_id": FRONTIER_OBLIGATION_CYCLE_RULE_ID,
        }


ObligationCycleAccountStatus = Literal["clean", "cycles_present"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObligationCycleAccount:
    """Whole-graph evidence account for frontier obligation dependency cycles.

    ``cycles_present`` is an accounting outcome for unfinished-work progress,
    not permission to mutate legal state or retire frontier rows.
    """

    account_status: ObligationCycleAccountStatus
    examined_obligation_ids: tuple[str, ...]
    residuals: tuple[ObligationCycleResidual, ...]
    dependency_edges: tuple[tuple[str, str], ...] = ()

    schema: ClassVar[str] = OBLIGATION_CYCLE_ACCOUNT_SCHEMA
    replay_authorized: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.account_status not in {"clean", "cycles_present"}:
            raise ValueError(
                "ObligationCycleAccount.account_status must be "
                "'clean' or 'cycles_present'"
            )
        ids = require_string_tuple(
            self.examined_obligation_ids,
            subject="ObligationCycleAccount.examined_obligation_ids",
            rule_id=FRONTIER_OBLIGATION_SEQUENCE_RULE_ID,
        )
        if len(set(ids)) != len(ids):
            raise ValueError(
                "ObligationCycleAccount.examined_obligation_ids must be unique"
            )
        object.__setattr__(self, "examined_obligation_ids", ids)
        if type(self.residuals) is not tuple or any(
            type(item) is not ObligationCycleResidual for item in self.residuals
        ):
            raise TypeError(
                "ObligationCycleAccount.residuals must be ObligationCycleResidual"
            )
        if type(self.dependency_edges) is not tuple:
            raise TypeError(
                "ObligationCycleAccount.dependency_edges must be a tuple"
            )
        for edge in self.dependency_edges:
            if (
                type(edge) is not tuple
                or len(edge) != 2
                or type(edge[0]) is not str
                or type(edge[1]) is not str
                or not edge[0].strip()
                or not edge[1].strip()
            ):
                raise TypeError(
                    "ObligationCycleAccount.dependency_edges must be "
                    "(origin, destination) non-empty string pairs"
                )
        if self.account_status == "clean" and self.residuals:
            raise ValueError(
                "ObligationCycleAccount(account_status='clean') forbids residuals"
            )
        if self.account_status == "cycles_present" and not self.residuals:
            raise ValueError(
                "ObligationCycleAccount(account_status='cycles_present') "
                "requires residuals"
            )

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "account_status": self.account_status,
            "examined_obligation_ids": list(self.examined_obligation_ids),
            "dependency_edges": [
                [origin, destination] for origin, destination in self.dependency_edges
            ],
            "residuals": [residual.to_dict() for residual in self.residuals],
            "replay_authorized": False,
            "effect_execution_authorization": False,
            "rule_id": FRONTIER_OBLIGATION_CYCLE_RULE_ID,
            "closes_claims": False,
            "invalidates_artifacts": False,
        }


def progress_obligation_from_frontier_fields(
    *,
    work_item_id: str,
    depends_on: Sequence[str] = (),
    owner_phase: str = "",
    missing_proofs: Sequence[str] = (),
    frontier_family: str = "",
    obligation_id: str | None = None,
) -> ProgressObligation:
    """Build one progress node from frontier work-item fields + explicit deps."""
    oid = work_item_id if obligation_id is None else obligation_id
    return ProgressObligation(
        obligation_id=oid,
        work_item_id=work_item_id,
        depends_on=tuple(depends_on),
        owner_phase=owner_phase,
        missing_proofs=tuple(missing_proofs),
        frontier_family=frontier_family,
    )


def detect_obligation_dependency_cycles(
    obligations: Sequence[ProgressObligation],
) -> ObligationCycleAccount:
    """Detect dependency cycles among progress obligations (evidence only).

    Only edges whose destination exists in the examined set participate.
    Unknown dependency targets are omitted from the retained edge account so
    the detector never invents nodes.
    """
    if type(obligations) is not tuple and not isinstance(obligations, list):
        raise TypeError("obligations must be a sequence of ProgressObligation")
    rows = tuple(obligations)
    if any(type(row) is not ProgressObligation for row in rows):
        raise TypeError("obligations must contain only ProgressObligation")

    by_id: dict[str, ProgressObligation] = {}
    for row in rows:
        if row.obligation_id in by_id:
            raise ValueError(
                "duplicate ProgressObligation.obligation_id="
                f"{row.obligation_id!r}; "
                f"rule_id={FRONTIER_OBLIGATION_CYCLE_RULE_ID}"
            )
        by_id[row.obligation_id] = row

    examined = tuple(sorted(by_id))
    adjacency: dict[str, set[str]] = {obligation_id: set() for obligation_id in by_id}
    edges: list[tuple[str, str]] = []
    for obligation_id, row in by_id.items():
        for dependency in row.depends_on:
            if dependency not in by_id:
                continue
            if dependency not in adjacency[obligation_id]:
                adjacency[obligation_id].add(dependency)
                edges.append((obligation_id, dependency))

    cycles = _enumerate_cycles(adjacency)
    residuals = tuple(
        ObligationCycleResidual(
            code=ObligationCycleResidualCode.OBLIGATION_DEPENDENCY_CYCLE,
            cycle_obligation_ids=cycle,
            detail=(
                "frontier obligation dependency graph contains a cycle: "
                + " -> ".join((*cycle, cycle[0]))
            ),
            blocking=True,
        )
        for cycle in cycles
    )
    account_status: ObligationCycleAccountStatus = (
        "cycles_present" if residuals else "clean"
    )
    return ObligationCycleAccount(
        account_status=account_status,
        examined_obligation_ids=examined,
        residuals=residuals,
        dependency_edges=tuple(sorted(edges)),
    )


def _enumerate_cycles(
    adjacency: Mapping[str, set[str]],
) -> tuple[tuple[str, ...], ...]:
    """Return canonical simple cycles (rotated to the lexicographic minimum)."""
    nodes = sorted(adjacency)
    found: set[tuple[str, ...]] = set()

    def visit(start: str, node: str, path: list[str], blocked: set[str]) -> None:
        neighbors = adjacency[node] if node in adjacency else ()
        for nxt in sorted(neighbors):
            if nxt == start:
                found.add(_canonicalize_cycle((*path, start)))
                continue
            if nxt in blocked or nxt < start:
                # Restrict starts so each cycle is discovered once from its
                # lexicographically smallest member.
                continue
            blocked.add(nxt)
            path.append(nxt)
            visit(start, nxt, path, blocked)
            path.pop()
            blocked.remove(nxt)

    for start in nodes:
        visit(start, start, [start], {start})

    return tuple(sorted(found, key=lambda cycle: (len(cycle), cycle)))


def _canonicalize_cycle(nodes: tuple[str, ...]) -> tuple[str, ...]:
    """Rotate a cycle so it starts at the lexicographically smallest id."""
    if len(nodes) < 2:
        return nodes
    # Input ends with a repeat of the start; drop the closing echo.
    body = nodes[:-1] if nodes[0] == nodes[-1] else nodes
    if len(body) == 1:
        return body
    pivot = min(range(len(body)), key=lambda index: body[index])
    return tuple(body[pivot:] + body[:pivot])


def _required_string[T](field_name: str, value: T) -> str:
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be a string; "
            f"rule_id={FRONTIER_OBLIGATION_STRING_RULE_ID}"
        )
    text = value.strip()
    if not text or text != value:
        # Reject surrounding whitespace so ids stay canonical.
        if not value.strip():
            raise ValueError(
                f"{field_name} must be non-empty text; "
                f"rule_id={FRONTIER_OBLIGATION_STRING_RULE_ID}"
            )
        raise ValueError(
            f"{field_name} must be canonical text without surrounding whitespace; "
            f"rule_id={FRONTIER_OBLIGATION_STRING_RULE_ID}"
        )
    return text


def _optional_string[T](field_name: str, value: T) -> str:
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be a string; "
            f"rule_id={FRONTIER_OBLIGATION_STRING_RULE_ID}"
        )
    if not value:
        return ""
    text = value.strip()
    if text != value:
        raise ValueError(
            f"{field_name} must be canonical text without surrounding whitespace; "
            f"rule_id={FRONTIER_OBLIGATION_STRING_RULE_ID}"
        )
    return text


def obligation_cycle_account_to_wire(
    account: ObligationCycleAccount,
) -> dict[str, WireValue]:
    """Wire projection helper; preserves the non-authority flags."""
    payload = account.to_dict()
    return to_wire_jsonable(payload, path="ObligationCycleAccount")  # type: ignore[return-value]


__all__ = [
    "FRONTIER_OBLIGATION_CYCLE_RULE_ID",
    "OBLIGATION_CYCLE_ACCOUNT_SCHEMA",
    "OBLIGATION_CYCLE_RESIDUAL_SCHEMA",
    "PROGRESS_OBLIGATION_SCHEMA",
    "ObligationCycleAccount",
    "ObligationCycleResidual",
    "ObligationCycleResidualCode",
    "ProgressObligation",
    "detect_obligation_dependency_cycles",
    "obligation_cycle_account_to_wire",
    "progress_obligation_from_frontier_fields",
]
