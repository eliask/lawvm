"""Shared append-only artifact-family lifecycle protocol.

This package owns the *shared* event/account/query machinery used by
narrow per-family lifecycle owners.  It deliberately does **not** define a
universal ``ArtifactStatus``: each reliance-bearing family keeps its own
status projection vocabulary and transition rules.

Views are typed:

* ``HISTORICAL`` — reconstruct from a supplied event tuple (may be a
  prefix).  Never claims currentness.
* ``CURRENT`` — requires an exact :class:`CurrentHeadCommitment` from the
  family store.  A historically valid truncated tuple that omits a later
  withdrawal cannot pass as current merely because the prefix projects.

Family owners (public-claim evaluation, stage artifact, …) bind subjects,
payloads, and transition rules.  Events never authorize replay.
"""

from lawvm.core.artifact_lifecycle.protocol import (
    ARTIFACT_LIFECYCLE_PROTOCOL_ID,
    ArtifactFamilyId,
    ArtifactLifecycleAccount,
    ArtifactLifecycleError,
    ArtifactLifecycleEventRecord,
    ArtifactLifecycleQuery,
    ArtifactLifecycleResidual,
    ArtifactLifecycleResidualCode,
    CurrentHeadCommitment,
    LifecycleActorBinding,
    LifecycleEventKind,
    LifecycleTimeBinding,
    LifecycleViewKind,
    derive_account_head_root,
    derive_event_root,
    project_artifact_lifecycle,
    query_artifact_lifecycle,
)
from lawvm.core.artifact_lifecycle.stage_artifact import (
    STAGE_ARTIFACT_FAMILY,
    STAGE_ARTIFACT_LIFECYCLE_OWNER_ID,
    StageArtifactLifecycleOwner,
    stage_artifact_account_id,
    stage_artifact_subject_id,
)
from lawvm.core.artifact_lifecycle.store import (
    ArtifactLifecycleStore,
    DependencyStalenessObservation,
    observe_dependency_staleness,
)

__all__ = [
    "ARTIFACT_LIFECYCLE_PROTOCOL_ID",
    "STAGE_ARTIFACT_FAMILY",
    "STAGE_ARTIFACT_LIFECYCLE_OWNER_ID",
    "ArtifactFamilyId",
    "ArtifactLifecycleAccount",
    "ArtifactLifecycleError",
    "ArtifactLifecycleEventRecord",
    "ArtifactLifecycleQuery",
    "ArtifactLifecycleResidual",
    "ArtifactLifecycleResidualCode",
    "ArtifactLifecycleStore",
    "CurrentHeadCommitment",
    "DependencyStalenessObservation",
    "LifecycleActorBinding",
    "LifecycleEventKind",
    "LifecycleTimeBinding",
    "LifecycleViewKind",
    "StageArtifactLifecycleOwner",
    "derive_account_head_root",
    "derive_event_root",
    "observe_dependency_staleness",
    "project_artifact_lifecycle",
    "query_artifact_lifecycle",
    "stage_artifact_account_id",
    "stage_artifact_subject_id",
]
