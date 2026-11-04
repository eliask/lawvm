"""In-memory durable append-only store for artifact-family lifecycle accounts.

The store is the canonical current-head owner for registered family accounts.
Replay rebuilds an account from its immutable event tuple without adopting
it; a mutated persisted root remains a typed residual. Installation initializes
an absent/empty account or repeats its exact current value. Existing accounts
advance through append, never by replacing their history with a rebuilt prefix.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar

from lawvm.core.artifact_lifecycle.protocol import (
    EMPTY_ACCOUNT_HEAD_ROOT,
    ArtifactFamilyId,
    ArtifactLifecycleAccount,
    ArtifactLifecycleError,
    ArtifactLifecycleEventRecord,
    ArtifactLifecycleResidual,
    ArtifactLifecycleResidualCode,
    CurrentHeadCommitment,
    LifecycleActorBinding,
    LifecycleEventKind,
    LifecycleTimeBinding,
    LifecycleViewKind,
    derive_account_head_root,
    project_artifact_lifecycle,
)
from lawvm.substrate.roots import leaf_hash


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DependencyStalenessObservation:
    """Evidence that a live dependency head diverged from an event binding."""

    family_id: ArtifactFamilyId
    account_id: str
    role: str
    bound_root: str
    live_root: str
    observation_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, ArtifactFamilyId):
            raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
        object.__setattr__(
            self,
            "observation_id",
            leaf_hash(
                "artifact_lifecycle_dependency_stale",
                {
                    "family_id": self.family_id.value,
                    "account_id": self.account_id,
                    "role": self.role,
                    "bound_root": self.bound_root,
                    "live_root": self.live_root,
                },
            ),
        )

    def to_residual(self) -> ArtifactLifecycleResidual:
        return ArtifactLifecycleResidual(
            code=ArtifactLifecycleResidualCode.DEPENDENCY_STALE,
            subject=self.account_id,
            detail=f"dependency role {self.role!r} is stale relative to live context",
            references=(self.bound_root, self.live_root),
        )


def _normalize_dependency_heads(
    dependency_heads: Sequence[tuple[str, str]] | Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    if isinstance(dependency_heads, Mapping):
        for role, root in dependency_heads.items():
            pairs.append((str(role), str(root)))
    else:
        for role, root in dependency_heads:
            pairs.append((str(role), str(root)))
    pairs.sort()
    return tuple(pairs)


def observe_dependency_staleness(
    *,
    family_id: ArtifactFamilyId,
    account_id: str,
    bound_heads: Mapping[str, str] | Sequence[tuple[str, str]],
    live_heads: Mapping[str, str] | Sequence[tuple[str, str]],
) -> tuple[DependencyStalenessObservation, ...]:
    """Compare bound dependency heads against a live context (evidence only)."""

    bound_items: list[tuple[str, str]] = []
    if isinstance(bound_heads, Mapping):
        for role, root in bound_heads.items():
            bound_items.append((str(role), str(root)))
    else:
        for role, root in bound_heads:
            bound_items.append((str(role), str(root)))
    bound_items.sort()
    live_map: dict[str, str] = {}
    if isinstance(live_heads, Mapping):
        for role, root in live_heads.items():
            live_map[str(role)] = str(root)
    else:
        for role, root in live_heads:
            live_map[str(role)] = str(root)
    observations: list[DependencyStalenessObservation] = []
    for role, bound_root in bound_items:
        live_root = live_map.get(role)
        if live_root is not None and live_root != bound_root:
            observations.append(
                DependencyStalenessObservation(
                    family_id=family_id,
                    account_id=account_id,
                    role=role,
                    bound_root=bound_root,
                    live_root=live_root,
                )
            )
    return tuple(observations)


def _installation_preserves_current_head(
    current: ArtifactLifecycleAccount | None,
    candidate: ArtifactLifecycleAccount,
) -> bool:
    """Initialization or an exact retry cannot erase a known later event."""
    return current is None or not current.events or current.account_root == candidate.account_root


class ArtifactLifecycleStore:
    """Append-only in-memory store; one writer per (family_id, account_id)."""

    __slots__ = ("_accounts",)

    def __init__(
        self,
        _accounts: dict[tuple[ArtifactFamilyId, str], ArtifactLifecycleAccount]
        | None = None,
    ) -> None:
        self._accounts = {} if _accounts is None else _accounts

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def get(self, family_id: ArtifactFamilyId, account_id: str) -> ArtifactLifecycleAccount | None:
        return self._accounts.get((family_id, account_id))

    def current_head(
        self, family_id: ArtifactFamilyId, account_id: str
    ) -> CurrentHeadCommitment | None:
        account = self.get(family_id, account_id)
        if account is None:
            return None
        return account.current_head_commitment()

    def open_account(
        self,
        *,
        family_id: ArtifactFamilyId,
        account_id: str,
    ) -> ArtifactLifecycleAccount:
        existing = self.get(family_id, account_id)
        if existing is not None:
            return existing
        account = ArtifactLifecycleAccount(
            family_id=family_id,
            account_id=account_id,
            events=(),
        )
        self._accounts[(family_id, account_id)] = account
        return account

    def append(
        self,
        *,
        family_id: ArtifactFamilyId,
        account_id: str,
        subject_id: str,
        event_kind: LifecycleEventKind,
        reason_code: str,
        witness_root: str,
        actor: LifecycleActorBinding | None = None,
        times: LifecycleTimeBinding | None = None,
        replacement_subject_id: str = "",
        dependency_heads: Sequence[tuple[str, str]] | Mapping[str, str] = (),
        family_payload_root: str = "",
    ) -> tuple[ArtifactLifecycleEventRecord, CurrentHeadCommitment]:
        """Append one event and advance the store-owned current head."""

        prior = self.open_account(family_id=family_id, account_id=account_id)
        prior_projection = project_artifact_lifecycle(
            family_id=family_id,
            account_id=account_id,
            events=prior.events,
            view_kind=LifecycleViewKind.HISTORICAL,
        )
        if prior_projection.residuals:
            raise ArtifactLifecycleError(
                "cannot append to an account with residuals: "
                + ", ".join(item.code.value for item in prior_projection.residuals)
            )
        next_sequence = prior.head_sequence + 1
        predecessor = (
            EMPTY_ACCOUNT_HEAD_ROOT
            if not prior.events
            else prior.account_head_root
        )
        candidate_states = {
            subject: (kind, "")
            for subject, kind in prior_projection.subject_kinds
        }
        # Preserve replacement ids from prior events when present.
        for event in prior.events:
            candidate_states[event.subject_id] = (
                event.event_kind,
                event.replacement_subject_id,
            )
        candidate_states[subject_id] = (event_kind, replacement_subject_id)
        account_head = derive_account_head_root(
            {
                sid: (kind, replacement)
                for sid, (kind, replacement) in candidate_states.items()
            }
        )
        event = ArtifactLifecycleEventRecord(
            family_id=family_id,
            account_id=account_id,
            subject_id=subject_id,
            sequence=next_sequence,
            event_kind=event_kind,
            reason_code=reason_code,
            witness_root=witness_root,
            predecessor_event_root=predecessor,
            account_head_root=account_head,
            actor=LifecycleActorBinding() if actor is None else actor,
            times=LifecycleTimeBinding() if times is None else times,
            replacement_subject_id=replacement_subject_id,
            dependency_heads=_normalize_dependency_heads(dependency_heads),
            family_payload_root=family_payload_root,
        )
        new_account = ArtifactLifecycleAccount(
            family_id=family_id,
            account_id=account_id,
            events=(*prior.events, event),
        )
        check = project_artifact_lifecycle(
            family_id=family_id,
            account_id=account_id,
            events=new_account.events,
            view_kind=LifecycleViewKind.HISTORICAL,
        )
        if check.residuals:
            raise ArtifactLifecycleError(
                "constructed lifecycle event is not admissible: "
                + ", ".join(item.code.value for item in check.residuals)
            )
        self._accounts[(family_id, account_id)] = new_account
        return event, new_account.current_head_commitment()

    def install_account(self, account: ArtifactLifecycleAccount) -> CurrentHeadCommitment:
        """Initialize an absent/empty account or retry its exact current value.

        A valid historical account is not permission to replace a nonempty
        head. Use append to advance an existing account.
        """

        if type(account) is not ArtifactLifecycleAccount:
            raise ArtifactLifecycleError("account must ArtifactLifecycleAccount")
        rebuilt, root_residuals = self.replay(account)
        if root_residuals:
            raise ArtifactLifecycleError(
                "cannot install an account with persisted account disagreements: "
                + ", ".join(item.subject for item in root_residuals)
            )
        check = project_artifact_lifecycle(
            family_id=rebuilt.family_id,
            account_id=rebuilt.account_id,
            events=rebuilt.events,
            view_kind=LifecycleViewKind.HISTORICAL,
        )
        if check.residuals:
            raise ArtifactLifecycleError(
                "cannot install an account with residuals: "
                + ", ".join(item.code.value for item in check.residuals)
            )
        key = (rebuilt.family_id, rebuilt.account_id)
        current = self.get(*key)
        if not _installation_preserves_current_head(current, rebuilt):
            raise ArtifactLifecycleError(
                "cannot replace a nonempty lifecycle account; append new events"
            )
        self._accounts[key] = rebuilt
        return rebuilt.current_head_commitment()

    def replay(
        self,
        account: ArtifactLifecycleAccount,
    ) -> tuple[ArtifactLifecycleAccount, tuple[ArtifactLifecycleResidual, ...]]:
        """Rebuild historical evidence without installing a current head."""

        if type(account) is not ArtifactLifecycleAccount:
            raise ArtifactLifecycleError("account must ArtifactLifecycleAccount")
        if any(type(root) is not str for root in (
            account.event_root, account.account_head_root, account.account_root,
        )):
            raise ArtifactLifecycleError("persisted account roots must be exact strings")
        rebuilt = ArtifactLifecycleAccount(
            family_id=account.family_id,
            account_id=account.account_id,
            events=account.events,
        )
        residuals: list[ArtifactLifecycleResidual] = []
        if account.event_root != rebuilt.event_root:
            residuals.append(
                ArtifactLifecycleResidual(
                    code=ArtifactLifecycleResidualCode.ACCOUNT_ROOT_MISMATCH,
                    subject="event_root",
                    detail="persisted event root does not rederive from immutable events",
                    references=(rebuilt.event_root, account.event_root),
                )
            )
        if account.account_head_root != rebuilt.account_head_root:
            residuals.append(
                ArtifactLifecycleResidual(
                    code=ArtifactLifecycleResidualCode.ACCOUNT_HEAD_MISMATCH,
                    subject="account_head_root",
                    detail="persisted account head does not rederive from immutable events",
                    references=(rebuilt.account_head_root, account.account_head_root),
                )
            )
        if account.account_root != rebuilt.account_root:
            residuals.append(
                ArtifactLifecycleResidual(
                    code=ArtifactLifecycleResidualCode.ACCOUNT_ROOT_MISMATCH,
                    subject="account_root",
                    detail="persisted account root does not rederive from immutable events",
                    references=(rebuilt.account_root, account.account_root),
                )
            )
        recorded_sequence = account.head_sequence
        if type(recorded_sequence) is not int or recorded_sequence != rebuilt.head_sequence:
            detail = (
                f"persisted head sequence {recorded_sequence!r} differs from rebuilt {rebuilt.head_sequence}"
                if type(recorded_sequence) in {int, bool}
                else "persisted head sequence must be an exact integer"
            )
            residuals.append(
                ArtifactLifecycleResidual(
                    code=ArtifactLifecycleResidualCode.ACCOUNT_HEAD_MISMATCH,
                    subject="head_sequence",
                    detail=detail,
                    references=(rebuilt.account_head_root, account.account_head_root),
                )
            )
        return rebuilt, tuple(residuals)

    def query_current(
        self,
        *,
        family_id: ArtifactFamilyId,
        account_id: str,
        events: Sequence[ArtifactLifecycleEventRecord] | None = None,
        expected_dependency_heads: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
    ):
        """Current-head query: store commitment is mandatory.

        Callers may supply a candidate event tuple (e.g. a historical prefix).
        Currentness is granted only when that tuple matches the store head.
        """

        head = self.current_head(family_id, account_id)
        if events is None:
            account = self.get(family_id, account_id)
            if account is None:
                return project_artifact_lifecycle(
                    family_id=family_id,
                    account_id=account_id,
                    events=(),
                    view_kind=LifecycleViewKind.CURRENT,
                    current_head=None,
                    expected_dependency_heads=expected_dependency_heads,
                )
            return project_artifact_lifecycle(
                family_id=family_id,
                account_id=account_id,
                events=account.events,
                view_kind=LifecycleViewKind.CURRENT,
                current_head=head,
                expected_dependency_heads=expected_dependency_heads,
            )
        return project_artifact_lifecycle(
            family_id=family_id,
            account_id=account_id,
            events=events,
            view_kind=LifecycleViewKind.CURRENT,
            current_head=head,
            expected_dependency_heads=expected_dependency_heads,
        )
