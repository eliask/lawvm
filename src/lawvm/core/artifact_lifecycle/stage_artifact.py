"""Narrow stage-artifact lifecycle owner over the shared protocol.

Stage artifacts use family-local subject ids (artifact content roots) and the
shared append-only event kinds.  This module does not define a universal
``ArtifactStatus`` and does not authorize replay or cache serve.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, Final

from lawvm.core.artifact_lifecycle.protocol import (
    ArtifactFamilyId,
    ArtifactLifecycleAccount,
    ArtifactLifecycleEventRecord,
    ArtifactLifecycleQuery,
    CurrentHeadCommitment,
    LifecycleActorBinding,
    LifecycleEventKind,
    LifecycleTimeBinding,
    LifecycleViewKind,
    query_artifact_lifecycle,
)
from lawvm.core.artifact_lifecycle.store import ArtifactLifecycleStore
from lawvm.substrate.roots import leaf_hash

STAGE_ARTIFACT_FAMILY: Final[ArtifactFamilyId] = ArtifactFamilyId.STAGE_ARTIFACT
STAGE_ARTIFACT_LIFECYCLE_OWNER_ID: Final[str] = "lawvm.stage_artifact_lifecycle.v1"


def stage_artifact_account_id(*, stage_id: str, request_root: str) -> str:
    """Derive the lifecycle account id for one stage request universe."""

    return leaf_hash(
        "stage_artifact_lifecycle_account",
        {
            "schema": "lawvm.stage_artifact_lifecycle.account.internal.v0",
            "owner_id": STAGE_ARTIFACT_LIFECYCLE_OWNER_ID,
            "stage_id": stage_id,
            "request_root": request_root,
        },
    )


def stage_artifact_subject_id(*, artifact_root: str) -> str:
    """Family-local subject id for one stage artifact content root."""

    return leaf_hash(
        "stage_artifact_lifecycle_subject",
        {
            "schema": "lawvm.stage_artifact_lifecycle.subject.internal.v0",
            "artifact_root": artifact_root,
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageArtifactLifecycleOwner:
    """Narrow owner: stage-artifact family only; store-backed current heads."""

    store: ArtifactLifecycleStore
    stage_id: str
    request_root: str
    account_id: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.store) is not ArtifactLifecycleStore:
            raise TypeError("store must ArtifactLifecycleStore")
        if type(self.stage_id) is not str or not self.stage_id.strip():
            raise ValueError("stage_id must be non-empty text")
        if type(self.request_root) is not str or not self.request_root.strip():
            raise ValueError("request_root must be non-empty text")
        account_id = self.account_id or stage_artifact_account_id(
            stage_id=self.stage_id,
            request_root=self.request_root,
        )
        object.__setattr__(self, "account_id", account_id)
        self.store.open_account(family_id=STAGE_ARTIFACT_FAMILY, account_id=account_id)

    def publish(
        self,
        *,
        artifact_root: str,
        reason_code: str = "stage_artifact_published",
        witness_root: str,
        actor: LifecycleActorBinding | None = None,
        times: LifecycleTimeBinding | None = None,
        dependency_heads: Sequence[tuple[str, str]] | Mapping[str, str] = (),
    ) -> tuple[ArtifactLifecycleEventRecord, CurrentHeadCommitment]:
        return self.store.append(
            family_id=STAGE_ARTIFACT_FAMILY,
            account_id=self.account_id,
            subject_id=stage_artifact_subject_id(artifact_root=artifact_root),
            event_kind=LifecycleEventKind.PUBLICATION,
            reason_code=reason_code,
            witness_root=witness_root,
            actor=actor,
            times=times,
            dependency_heads=dependency_heads,
            family_payload_root=artifact_root,
        )

    def record(
        self,
        *,
        artifact_root: str,
        event_kind: LifecycleEventKind,
        reason_code: str,
        witness_root: str,
        actor: LifecycleActorBinding | None = None,
        times: LifecycleTimeBinding | None = None,
        replacement_artifact_root: str = "",
        dependency_heads: Sequence[tuple[str, str]] | Mapping[str, str] = (),
    ) -> tuple[ArtifactLifecycleEventRecord, CurrentHeadCommitment]:
        replacement = (
            stage_artifact_subject_id(artifact_root=replacement_artifact_root)
            if replacement_artifact_root
            else ""
        )
        return self.store.append(
            family_id=STAGE_ARTIFACT_FAMILY,
            account_id=self.account_id,
            subject_id=stage_artifact_subject_id(artifact_root=artifact_root),
            event_kind=event_kind,
            reason_code=reason_code,
            witness_root=witness_root,
            actor=actor,
            times=times,
            replacement_subject_id=replacement,
            dependency_heads=dependency_heads,
            family_payload_root=artifact_root,
        )

    def current_head(self) -> CurrentHeadCommitment | None:
        return self.store.current_head(STAGE_ARTIFACT_FAMILY, self.account_id)

    def query_current(
        self,
        events: Sequence[ArtifactLifecycleEventRecord] | None = None,
        *,
        expected_dependency_heads: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
    ) -> ArtifactLifecycleQuery:
        return self.store.query_current(
            family_id=STAGE_ARTIFACT_FAMILY,
            account_id=self.account_id,
            events=events,
            expected_dependency_heads=expected_dependency_heads,
        )

    def query_historical(
        self,
        events: Sequence[ArtifactLifecycleEventRecord] | ArtifactLifecycleAccount | None = None,
        *,
        at_sequence: int | None = None,
    ) -> ArtifactLifecycleQuery:
        if events is None:
            account = self.store.get(STAGE_ARTIFACT_FAMILY, self.account_id)
            if account is None:
                events = ()
            else:
                return query_artifact_lifecycle(
                    account,
                    view_kind=LifecycleViewKind.HISTORICAL,
                    at_sequence=at_sequence,
                )
        return query_artifact_lifecycle(
            events,
            family_id=STAGE_ARTIFACT_FAMILY,
            account_id=self.account_id,
            view_kind=LifecycleViewKind.HISTORICAL,
            at_sequence=at_sequence,
        )
