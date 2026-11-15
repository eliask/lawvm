"""FI adapter: project one fully-elaborated `ResolvedOp` into the neutral
`closed_executable_operation` mapping the `ExecutionSubjectDescriptor` binds.

This is step 3.2b-i of the promotion-spine consolidation. The neutral carrier
(`lawvm.core.promotion_chain_carriers.execution_subject`) is a FROZEN v3 contract
(sol 2026-07-16, six adversarial passes); it validates the generic-typed lanes it
owns and delegates the FI-local subrecord grammar to the adapter named in the
projection's `projection_schema` tag — this module. `ResolvedOp` and every
frontend-private type stay on THIS side of the waist; only the closed canonical
mapping crosses.

SCOPE (3.2b-i): `extract_closed_executable_operation(rop)` — the self-contained
projection of one `ResolvedOp` into the closed mapping, plus the FI subrecord
projectors and a versioned read-set manifest. It is READ-ONLY over `rop`; it does
not touch the apply/replay waist or re-parse raw source text. It FAILS CLOSED
(typed `EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`) when a
required runner read is absent/unprojectable, so an incomplete op can never yield a
silently-degraded subject.

SCOPE HONESTY (sol pass-3/4): over its accepted domain this projection AIMS to be
TREE/TIMELINE-faithful — every ResolvedOp field that selects the executed tree, the
write identity, or the timeline group/source identity is either projected or blocked
(the `_RESOLVED_OP_DISPOSITIONS` manifest + `_enforce_v0_read_set`). It is NOT yet a
complete FINDINGS/execution ACCOUNT: the occupancy `ExecutionContract`, the strict
mutation-boundary read set (`lo.payload`/boundary key), and the raw provenance-bag
witnesses (`extraction_/target_guessing_/scope_provenance_tags`, `witness_rule_id`,
`_stamped_recognizers`, `_from_fallback`) affect emitted FINDINGS, not the selected
mutation path; their parity is DEFERRED to 3.2b-ii member/permit assembly (sol allows
this only while the artifact is an unreachable tree projection, never a bound account).

DEFERRED to later 3.2b sub-steps (sol's frozen forward-requirements, NOT done here):
member/claim assembly + claim↔candidate-set membership + full `ResolverBinding`
recompute + region containment + typed action↔intent↔claim reconciliation + the
occupancy-contract / mutation-boundary / raw-provenance-bag FINDINGS parity above
(3.2b-ii); the dry-run + immediate-pre-apply extraction seams and the three-way
re-elaboration equality (3.2b-iii). This module builds ONLY the closed projection;
possession of it is evidence, never authority.
"""

import dataclasses as _dc
import datetime as dt
import copy as _copy
import sys
from typing import TYPE_CHECKING, cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.canonical_intent import (
    FacetTarget,
    Insert,
    Move,
    NodeTarget,
    Relabel,
    Repeal,
    Replace,
    TextPatch,
    TextTarget,
)
from collections.abc import Mapping

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import (
    IRNode,
    LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS,
    LegalAddress,
    LegalOperation,
    ScopePredicate,
)
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectRejectionCode,
    UnrepresentableSubjectError,
    closed_address_projection,
    closed_ir_projection,
    closed_legal_operation_projection,
    closed_scope_predicate_projection,
)
from lawvm.core.mutation_boundary_proof import (
    PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
)
from lawvm.core.promotion_chain_carriers.hashing import (
        canonical_json_hash,
    is_content_hash,
)
from lawvm.core.provenance import (
    COMMENCED_STATUS,
    ENACTED_AUTHORITY,
    OperationSource,
    SourceAnchor,
)
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.op_provenance import (
    ConfidenceTier,
    Parsed,
    RecognitionCoverage,
    RecognizerId,
    Recovered,
    RecoverySurface,
    serialize_provenance,
)
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ResolvedOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    SectionPathResolutionReason,
)
from lawvm.finland.fallback_op_ids import (
    FI_INTRINSIC_OPERATION_ID_SCHEMA_V1,
    intrinsic_operation_id_v1,
)
from lawvm.core.compile_result import AdmissibleBindingCoverage
from lawvm.finland.payload_normalize import (
    SparsePayloadSlotBinding,
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.scope import (
    SourceDescendantScopeDisposition,
    SourceDescendantScopeResult,
    _source_descendant_scope_text_hash,
    normalize_section_host_address,
    source_descendant_scope_result_is_well_formed,
)
from lawvm.finland.source_normalize import strip_native_source_positional_witnesses
if TYPE_CHECKING:
    from lawvm.core.canonical_intent import CanonicalIntent

# The registered `LegalOperation.action` (StructuralAction) -> effective `OpType`
# relation, incl. the FI collapse rules (HEADING_REPLACE/META/TEXT_PATCH -> REPLACE).
# A nested `lo.action` whose mapped OpType != rop.resolved_action_type is a divergent
# write-identity owner (sol pass-3 §2); MOVE has no OpType and is never reached here
# (move-clause riders / raw_text block those ops earlier).
_STRUCTURAL_ACTION_TO_OPTYPE: dict[StructuralAction, OpType] = {
    StructuralAction.REPLACE: OpType.REPLACE,
    StructuralAction.HEADING_REPLACE: OpType.REPLACE,
    StructuralAction.META: OpType.REPLACE,
    StructuralAction.TEXT_PATCH: OpType.REPLACE,
    StructuralAction.REPEAL: OpType.REPEAL,
    StructuralAction.INSERT: OpType.INSERT,
    StructuralAction.RENUMBER: OpType.RENUMBER,
}

# The pinned projection-schema identity the neutral carrier records so a consumer
# can tie the FI-local subrecords to THIS adapter grammar + read-set (sol req #1).
# v8 (was v7): core's typed ``parameter_update`` lane is committed even when
# empty, so a core projection-field addition cannot silently evade this
# frontend read-set recipe.  v9 adds the FI-owned versioned composite
# operation projection and its typed artifact/crosswalk; v8 is the last
# generation whose operation identity was core-only.
# v10 (was v9): complete deterministic sparse subsection-slot assignment is
# projected into the closed elaboration bundle, including selected payload,
# binding rows, and one-to-one admissibility certificates.
# v9 (was v8): scope-confidence is validated and committed by the FI adapter
# without teaching core how to serialize the frontend-private rider.  The
# unscoped compatibility lane intentionally retains the detached core hash.
# v7 (was v6): the adapter commits the neutral LegalOperation projection and
# frontend read-set recipe.
# v9 (was v8): core's typed ``insert_order`` lane is committed in the neutral
# LegalOperation projection and therefore in this FI boundary read set.
# v10 (was v9): core's typed ``range_migration`` lane is included in the
# mutation-boundary read-set manifest; ordinary FI operations carry the exact
# null value while Japan may populate the rider.
# v8 (was v7): the adapter commits the neutral LegalOperation projection and
# canonical FI materialization-wrapper recipe used by independent mutation-
# boundary validation.  The read set grows because every core-owned
# LegalOperation projection lane now participates in this binding.
# v5 (was v4): a non-empty raw source clause is representable when ``cross_ir``
# is absent, because the only mutation-driving raw-text predicate is then
# unreachable and the descendant-scope carrier commits the exact source-text
# hash. A populated cross-heading payload still blocks.
# v3 (was v2): the source execution slice now owns both the OperationSource
# title and the resolved issue-date/title runner views.  The latter are distinct
# late-waist reads and are projected separately so a divergence cannot hide
# behind their common source origin.
# v2 (was v1): the descendant-scope read is now a source/target-bound closed
# disposition rather than an unbound boolean; the read-set manifest changes too.
# v1 (was v0): the `scope_confidence.confidence` projection KEY was renamed to
# `scope_resolution_confidence` (sol V2-rework-5 MED 3 — the bare `confidence` key is
# control-relevant, driving FI `is_explicit` resolution, not §11.8 diagnostic metadata),
# and the FI subrecord carriers are now typed-total before projection (sol HIGH 1/2). The
# READ SET (which ResolvedOp fields are read) is unchanged, so the read-set manifest id holds.
FI_EXECUTION_SUBJECT_ADAPTER_ID = "fi.execution_subject_adapter"
FI_EXECUTION_SUBJECT_ADAPTER_VERSION = "v10"
FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID = "fi.execution_subject_read_set.v9"
FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX = (("hcontainer", ""),)
FI_OPERATION_PROJECTION_SCHEMA = "lawvm.fi.operation_projection.v1"
FI_OPERATION_PROJECTION_DOMAIN = "lawvm.fi.operation_projection"
FI_OPERATION_COMPARISON_SCHEMA = "lawvm.fi.operation_comparison_projection.v1"
FI_OPERATION_COMPARISON_DOMAIN = "lawvm.fi.operation_comparison_projection"
FI_OPERATION_PROJECTION_VERSION = "v1"
FI_OPERATION_PROJECTION_ARTIFACT_SCHEMA = "lawvm.fi.operation_projection_artifact.v1"
FI_OPERATION_CORE_SCHEMA = "lawvm.core.legal_operation_projection.v1"
FI_OPERATION_CORE_DOMAIN = "lawvm.core.closed_legal_operation_projection"
_FI_INTRINSIC_OPERATION_ID_ROLE = (
    "source_local_evidence_not_replay_or_public_join_key"
)
_FI_OPERATION_ID_QUALIFICATION_RESIDUAL = (
    "FI_INTRINSIC_OPERATION_V1_SOURCE_ARTIFACT_DIGEST_UNBOUND"
)

_UNPROJECTED = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT

@_dc.dataclass(frozen=True, slots=True)
class FiCompositeOperationProjection:
    """One FI-owned LegalOperation projection and its two hash domains.

    ``core_projection``/``core_hash`` are the detached, unchanged core recipe.
    ``projection`` carries the exact FI scope rider, while ``composite_hash``
    commits that projection under a versioned FI domain.  ``selected_hash`` is
    deliberately the old core hash for an unscoped operation: the current
    unscoped 2026/87 vertical therefore remains byte/identity-compatible while
    the scoped migration is prepared and can be enabled atomically.  A scoped
    operation can never use that compatibility hash.
    """

    core_projection: dict[str, JsonValue]
    projection: dict[str, JsonValue]
    scope_projection: JsonValue
    core_hash: str
    composite_hash: str
    target_chapter: str | None

    @property
    def selected_hash(self) -> str:
        return self.core_hash if self.scope_projection is None else self.composite_hash

    @property
    def scoped(self) -> bool:
        return self.scope_projection is not None

    @property
    def selected_projection(self) -> dict[str, JsonValue]:
        """Return the identity projection selected for this scope lane.

        The unscoped compatibility lane must remain byte-identical to the
        incumbent core projection.  A populated scope rider selects the FI
        composite projection instead; callers that commit operation identity
        must use this property rather than the always-rider-bearing diagnostic
        ``projection`` field.
        """

        return self.projection if self.scoped else self.core_projection


@_dc.dataclass(frozen=True, slots=True)
class FiOperationProjectionCrosswalk:
    """Typed old-core → new-FI projection migration evidence.

    This carrier is evidence only.  It proves that the old hash was computed
    from exactly the detached core read set and that the new hash commits the
    same core projection plus the FI rider; it is never accepted as an
    execution-authorizing capability.
    """

    old_schema: str
    old_domain: str
    old_hash: str
    new_schema: str
    new_domain: str
    new_hash: str
    core_equivalence_hash: str
    semantic_equivalence: bool

    def __post_init__(self) -> None:
        values = (
            ("old_schema", self.old_schema),
            ("old_domain", self.old_domain),
            ("old_hash", self.old_hash),
            ("new_schema", self.new_schema),
            ("new_domain", self.new_domain),
            ("new_hash", self.new_hash),
            ("core_equivalence_hash", self.core_equivalence_hash),
        )
        for name, value in values:
            if type(value) is not str or not value:
                raise TypeError(f"{name} must be a non-empty str")
        if type(self.semantic_equivalence) is not bool:
            raise TypeError("semantic_equivalence must be exactly bool")
        if self.old_schema == self.new_schema or self.old_domain == self.new_domain:
            raise ValueError("projection crosswalk must bind distinct old/new schemas and domains")
        if not self.semantic_equivalence:
            raise ValueError("projection crosswalk requires semantic equivalence")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.operation_projection_crosswalk.v1",
            "old_schema": self.old_schema,
            "old_domain": self.old_domain,
            "old_hash": self.old_hash,
            "new_schema": self.new_schema,
            "new_domain": self.new_domain,
            "new_hash": self.new_hash,
            "core_equivalence_hash": self.core_equivalence_hash,
            "semantic_equivalence": self.semantic_equivalence,
        }


@_dc.dataclass(frozen=True, slots=True)
class FiOperationComparisonProjection:
    """Domain-tagged source-group comparison projection.

    The comparison hash is never interchangeable with the exact operation
    hash.  Keeping the two in a typed carrier prevents source-group matching
    from recreating the former ad-hoc dictionary blanking at call sites.
    """

    projection: dict[str, JsonValue]
    comparison_hash: str
    exact_hash: str
    execution_projection: dict[str, JsonValue] | None = None
    execution_hash: str | None = None


@_dc.dataclass(frozen=True, slots=True)
class FiOperationProjectionArtifact:
    """Versioned serialized FI operation projection and rebuild receipt.

    The artifact is deliberately a cache/projection carrier, not an execution
    permit.  A reader accepts only the current adapter/read-set generation and
    exact field set.  Older generations are stale by construction and must be
    rebuilt from the typed ``LegalOperation`` owner.
    """

    adapter_id: str
    adapter_version: str
    read_set_manifest_id: str
    projection_schema: str
    projection_domain: str
    projection_hash: str
    core_projection_hash: str
    composite_hash: str
    scope_bound: bool
    projection: dict[str, JsonValue]

    def __post_init__(self) -> None:
        text_fields = (
            ("adapter_id", self.adapter_id),
            ("adapter_version", self.adapter_version),
            ("read_set_manifest_id", self.read_set_manifest_id),
            ("projection_schema", self.projection_schema),
            ("projection_domain", self.projection_domain),
            ("projection_hash", self.projection_hash),
            ("core_projection_hash", self.core_projection_hash),
            ("composite_hash", self.composite_hash),
        )
        for field_name, value in text_fields:
            if type(value) is not str or not value.strip():
                raise TypeError(f"{field_name} must be a non-empty str")
        if not is_content_hash(self.projection_hash):
            raise ValueError("projection_hash must be a canonical content hash")
        if not is_content_hash(self.core_projection_hash):
            raise ValueError("core_projection_hash must be a canonical content hash")
        if not is_content_hash(self.composite_hash):
            raise ValueError("composite_hash must be a canonical content hash")
        if type(self.scope_bound) is not bool:
            raise TypeError("scope_bound must be exactly bool")
        if type(self.projection) is not dict:
            raise TypeError("projection must be an exact dict")
        if self.adapter_id != FI_EXECUTION_SUBJECT_ADAPTER_ID:
            raise ValueError("projection artifact belongs to another adapter")
        if self.adapter_version != FI_EXECUTION_SUBJECT_ADAPTER_VERSION:
            raise ValueError(
                "projection artifact uses a stale FI adapter version; rebuild from LegalOperation"
            )
        if self.read_set_manifest_id != FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID:
            raise ValueError(
                "projection artifact uses a stale FI read-set manifest; rebuild from LegalOperation"
            )
        expected_schema = FI_OPERATION_PROJECTION_SCHEMA if self.scope_bound else FI_OPERATION_CORE_SCHEMA
        expected_domain = FI_OPERATION_PROJECTION_DOMAIN if self.scope_bound else FI_OPERATION_CORE_DOMAIN
        if self.projection_schema != expected_schema or self.projection_domain != expected_domain:
            raise ValueError("projection artifact schema/domain does not match scope-bound lane")
        expected_composite_hash = canonical_json_hash(
            {
                "schema": FI_OPERATION_PROJECTION_SCHEMA,
                "domain": FI_OPERATION_PROJECTION_DOMAIN,
                "version": FI_OPERATION_PROJECTION_VERSION,
                "core_projection_hash": self.core_projection_hash,
                "projection": self.projection,
            }
        )
        if expected_composite_hash != self.composite_hash:
            raise ValueError("projection artifact composite hash is stale")
        expected_projection_hash = (
            self.composite_hash
            if self.scope_bound
            else canonical_json_hash(self.projection)
        )
        if expected_projection_hash != self.projection_hash:
            raise ValueError("projection artifact selected hash is stale")
        if self.scope_bound and self.projection.get("scope_confidence") is None:
            raise ValueError("scope-bound projection artifact has no scope rider")

    @classmethod
    def from_composite(
        cls,
        composite: FiCompositeOperationProjection,
    ) -> "FiOperationProjectionArtifact":
        if type(composite) is not FiCompositeOperationProjection:
            raise TypeError("composite must be exactly FiCompositeOperationProjection")
        return cls(
            adapter_id=FI_EXECUTION_SUBJECT_ADAPTER_ID,
            adapter_version=FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
            read_set_manifest_id=FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
            projection_schema=(
                FI_OPERATION_PROJECTION_SCHEMA
                if composite.scoped
                else FI_OPERATION_CORE_SCHEMA
            ),
            projection_domain=(
                FI_OPERATION_PROJECTION_DOMAIN
                if composite.scoped
                else FI_OPERATION_CORE_DOMAIN
            ),
            projection_hash=composite.selected_hash,
            core_projection_hash=composite.core_hash,
            composite_hash=composite.composite_hash,
            scope_bound=composite.scoped,
            projection=_copy.deepcopy(
                composite.projection if composite.scoped else composite.core_projection
            ),
        )

    @classmethod
    def from_canonical_dict(
        cls,
        value: Mapping[str, JsonValue],
    ) -> "FiOperationProjectionArtifact":
        if type(value) is not dict:
            raise _block("FI operation projection artifact is not an exact dict")
        expected_keys = {
            "schema",
            "adapter_id",
            "adapter_version",
            "read_set_manifest_id",
            "projection_schema",
            "projection_domain",
            "projection_hash",
            "core_projection_hash",
            "composite_hash",
            "scope_bound",
            "projection",
        }
        if set(value) != expected_keys:
            raise _block("FI operation projection artifact field set is stale or incomplete")
        if value["schema"] != FI_OPERATION_PROJECTION_ARTIFACT_SCHEMA:
            raise _block("FI operation projection artifact schema is unsupported")
        def _text(key: str) -> str:
            raw = value[key]
            if type(raw) is not str:
                raise TypeError(f"{key} must be a str")
            return raw

        raw_scope_bound = value["scope_bound"]
        if type(raw_scope_bound) is not bool:
            raise TypeError("scope_bound must be a bool")
        raw_projection = value["projection"]
        if type(raw_projection) is not dict:
            raise TypeError("projection must be an exact dict")
        try:
            return cls(
                adapter_id=_text("adapter_id"),
                adapter_version=_text("adapter_version"),
                read_set_manifest_id=_text("read_set_manifest_id"),
                projection_schema=_text("projection_schema"),
                projection_domain=_text("projection_domain"),
                projection_hash=_text("projection_hash"),
                core_projection_hash=_text("core_projection_hash"),
                composite_hash=_text("composite_hash"),
                scope_bound=raw_scope_bound,
                projection=cast(dict[str, JsonValue], raw_projection),
            )
        except (TypeError, ValueError, KeyError) as error:
            raise _block(
                "FI operation projection artifact is stale or malformed: "
                f"{str(error).strip() or type(error).__name__}"
            ) from error

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_OPERATION_PROJECTION_ARTIFACT_SCHEMA,
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "read_set_manifest_id": self.read_set_manifest_id,
            "projection_schema": self.projection_schema,
            "projection_domain": self.projection_domain,
            "projection_hash": self.projection_hash,
            "core_projection_hash": self.core_projection_hash,
            "composite_hash": self.composite_hash,
            "scope_bound": self.scope_bound,
            "projection": _copy.deepcopy(self.projection),
        }

    def validate_against(
        self,
        composite: FiCompositeOperationProjection,
    ) -> None:
        expected = FiOperationProjectionArtifact.from_composite(composite)
        if self != expected:
            raise _block("FI operation projection artifact does not match the rebuilt owner")


def fi_operation_projection_artifact_for_operation(
    operation: LegalOperation,
) -> FiOperationProjectionArtifact:
    """Rebuild the current artifact deterministically from the typed owner."""

    return FiOperationProjectionArtifact.from_composite(
        fi_composite_operation_projection(operation)
    )


def _scope_confidence_projection(scope: ScopeConfidence | None, label: str) -> JsonValue:
    if scope is None:
        return None
    _require_scope_confidence(scope, label)
    return {
        "tag": scope.tag,
        "source": scope.source.value,
        "scope_resolution_confidence": scope.confidence.value,
        "resolved_chapter": scope.resolved_chapter,
        "fallback_reason": (
            None if scope.fallback_reason is None else scope.fallback_reason.value
        ),
        "rung_id": scope.rung_id,
    }


def _target_chapter(address: LegalAddress, label: str) -> str | None:
    if type(address) is not LegalAddress:
        raise _block(f"{label} is not exactly LegalAddress")
    chapter: str | None = None
    for index, (kind, value) in enumerate(address.path):
        if type(kind) is not str or type(value) is not str:
            raise _block(f"{label}.path[{index}] is not an exact string pair")
        if kind == "chapter":
            chapter = value
    return chapter


# Chapter absence is only a proved body/part-root scope when the witness itself
# was produced from an exact target relation.  A chapter-scope witness that
# merely failed to resolve a chapter stays unprojected.
_FI_EXACT_CHAPTERLESS_SCOPE_WITNESSES = frozenset(
    {
        (
            "target_scope_from_jolloin_renumber_pair",
            ScopeResolutionSource.EXPLICIT_CHUNK,
            ScopeResolutionConfidence.EXPLICIT,
        ),
        (
            "jolloin_renumber_scope_from_companion_target",
            ScopeResolutionSource.CARRY_FORWARD,
            ScopeResolutionConfidence.INFERRED,
        ),
        (
            "target_scope_from_vts_citation",
            ScopeResolutionSource.EXPLICIT_CHUNK,
            ScopeResolutionConfidence.EXPLICIT,
        ),
        (
            "grouped_part_scope",
            ScopeResolutionSource.GROUPED_PART,
            ScopeResolutionConfidence.INFERRED,
        ),
        # The scanner-owned jolloin clause names the exact section and both
        # moment endpoints; it does not invent an enclosing chapter.
        (
            "jolloin_moment_renumber_supplement",
            ScopeResolutionSource.EXPLICIT_CHUNK,
            ScopeResolutionConfidence.EXPLICIT,
        ),
        # The scope rewrite fires only when the section label resolves to one
        # unique live/base chapter and that chapter differs from the stated
        # one; the chapterless target is the exact section, not a failed
        # chapter lookup.  A duplicate-label strip uses a different tag and
        # stays unprojected.
        (
            "chapter_scope_stripped_unique_section",
            ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            ScopeResolutionConfidence.REWRITTEN,
        ),
        # The flat-descendant strip fires only when the live section has no
        # chapter and its label is unique, so the part/body target is exact.
        (
            "chapter_scope_stripped_flat_unique_descendant",
            ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            ScopeResolutionConfidence.REWRITTEN,
        ),
        # The cited-scope owner admits this tag only after the cited source
        # body directly roots the section under the named part with no chapter.
        (
            "chapter_scope_from_cited_version_part_root",
            ScopeResolutionSource.EXPLICIT_CHUNK,
            ScopeResolutionConfidence.EXPLICIT,
        ),
    }
)


def _require_scope_target_chapter(
    scope: ScopeConfidence | None,
    target: LegalAddress,
    *,
    label: str,
) -> str | None:
    chapter = _target_chapter(target, f"{label}.target")
    if scope is None:
        return chapter
    if scope.resolved_chapter is None:
        if chapter is not None:
            raise _block(
                f"{label} scope has no chapter but target chapter is {chapter!r}"
            )
        if (
            scope.tag,
            scope.source,
            scope.confidence,
        ) not in _FI_EXACT_CHAPTERLESS_SCOPE_WITNESSES:
            raise _block(
                f"{label} chapterless scope is not a proved exact-target witness: "
                f"tag={scope.tag!r}, source={scope.source.value!r}, "
                f"confidence={scope.confidence.value!r}"
            )
        return None
    if chapter is None:
        raise _block(
            f"{label} scope/target chapter is incomplete: "
            f"scope={scope.resolved_chapter!r}, target={chapter!r}"
        )
    if scope.resolved_chapter != chapter:
        raise _block(
            f"{label} scope chapter {scope.resolved_chapter!r} differs from "
            f"resolved target chapter {chapter!r}"
        )
    return chapter


def fi_composite_operation_projection(
    operation: LegalOperation,
    *,
    scope_confidence: ScopeConfidence | None | object = _dc.MISSING,
    target_address: LegalAddress | None = None,
) -> FiCompositeOperationProjection:
    """Project one FI LegalOperation through the versioned composite recipe.

    The core projector always receives a detached copy with its opaque rider
    removed.  The exact FI projection then adds only the validated rider and
    the composite envelope is hashed under a distinct domain.  A missing
    ``scope_confidence`` argument means "use the LegalOperation rider"; passing
    an explicit value proves the caller's owner parity instead of silently
    replacing it.
    """

    if type(operation) is not LegalOperation:
        raise _block(
            "FI composite operation projection requires an exact LegalOperation"
        )
    semantic_payload = (
        strip_native_source_positional_witnesses(operation.payload)
        if operation.payload is not None
        else None
    )
    semantic_operation = (
        operation
        if semantic_payload is operation.payload
        else _dc.replace(operation, payload=semantic_payload)
    )
    scope = (
        semantic_operation.scope_confidence
        if scope_confidence is _dc.MISSING
        else scope_confidence
    )
    if scope is not None and type(scope) is not ScopeConfidence:
        raise _block(
            "FI composite operation projection scope_confidence is not exactly "
            f"ScopeConfidence: {type(scope).__name__}"
        )
    if semantic_operation.scope_confidence is not scope:
        # Dataclass equality is intentionally not used here: a caller may not
        # substitute an equal-looking rider for the LegalOperation owner.
        raise _block("LegalOperation scope_confidence owner differs from requested FI rider")
    target = semantic_operation.target if target_address is None else target_address
    target_chapter = _require_scope_target_chapter(scope, target, label="FI composite projection")
    _scope_confidence_projection(scope, "LegalOperation.scope_confidence")
    detached = _dc.replace(semantic_operation, scope_confidence=None)
    try:
        core_projection = closed_legal_operation_projection(detached)
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        raise _block(
            "detached LegalOperation cannot be projected: "
            f"{str(error).strip() or type(error).__name__}"
        ) from error
    core_hash = canonical_json_hash(core_projection)
    projection = dict(core_projection)
    projection["scope_confidence"] = _scope_confidence_projection(
        scope, "LegalOperation.scope_confidence"
    )
    envelope: dict[str, JsonValue] = {
        "schema": FI_OPERATION_PROJECTION_SCHEMA,
        "domain": FI_OPERATION_PROJECTION_DOMAIN,
        "version": FI_OPERATION_PROJECTION_VERSION,
        "core_projection_hash": core_hash,
        "projection": projection,
    }
    return FiCompositeOperationProjection(
        core_projection=core_projection,
        projection=projection,
        scope_projection=projection["scope_confidence"],
        core_hash=core_hash,
        composite_hash=canonical_json_hash(envelope),
        target_chapter=target_chapter,
    )


def fi_composite_operation_projection_for_resolved_op(
    resolved_op: ResolvedOp,
) -> FiCompositeOperationProjection:
    """Project a ResolvedOp after proving all three FI scope owners agree."""

    if type(resolved_op) is not ResolvedOp:
        raise _block("FI composite projection requires an exact ResolvedOp")
    operation = resolved_op.op.lo
    if type(operation) is not LegalOperation:
        raise _block("ResolvedOp has no exact LegalOperation scope owner")
    lo_scope = operation.scope_confidence
    stored_scope = resolved_op.scope_confidence
    live_scope = resolved_op.resolved_scope_confidence
    for label, scope in (
        ("LegalOperation.scope_confidence", lo_scope),
        ("ResolvedOp.scope_confidence", stored_scope),
        ("ResolvedOp.resolved_scope_confidence", live_scope),
    ):
        if scope is not None:
            _require_scope_confidence(scope, label)
    if stored_scope != lo_scope or live_scope != lo_scope:
        raise _block("LegalOperation/ResolvedOp/live scope-confidence owners disagree")
    parity = resolved_op.scope_authority_parity
    if type(parity.matches) is not bool or not parity.matches:
        raise _block(
            "ResolvedOp.scope_authority_parity does not match: "
            f"{parity.mismatch_kind or 'unknown mismatch'}"
        )
    target = resolved_op.resolved_target_address
    if type(target) is not LegalAddress:
        raise _block("ResolvedOp has no exact resolved target address for scope projection")
    return fi_composite_operation_projection(
        operation,
        scope_confidence=lo_scope,
        target_address=target,
    )


def fi_operation_projection_crosswalk(
    projection: FiCompositeOperationProjection,
    *,
    old_projection: Mapping[str, JsonValue],
) -> FiOperationProjectionCrosswalk:
    """Build an exact old-core→new-FI crosswalk after semantic equivalence."""

    if type(projection) is not FiCompositeOperationProjection:
        raise TypeError("projection must be exactly FiCompositeOperationProjection")
    if type(old_projection) is not dict:
        raise TypeError("old_projection must be an exact dict projection")
    old_scope = old_projection.get("scope_confidence")
    if old_scope is not None:
        if old_projection != projection.projection:
            raise ValueError(
                "old projection carries a scope rider that differs from the new composite"
            )
    elif old_projection != projection.core_projection:
        raise ValueError("old projection differs from the complete detached core read set")
    old_hash = canonical_json_hash(old_projection)
    if old_hash != projection.core_hash:
        raise ValueError("old projection hash is stale")
    equivalence_hash = canonical_json_hash(
        {
            "schema": "lawvm.fi.operation_projection_equivalence.v1",
            "old_projection": old_projection,
            "new_core_projection": projection.core_projection,
        }
    )
    return FiOperationProjectionCrosswalk(
        old_schema="lawvm.core.legal_operation_projection.v1",
        old_domain="lawvm.core.closed_legal_operation_projection",
        old_hash=old_hash,
        new_schema=FI_OPERATION_PROJECTION_SCHEMA,
        new_domain=FI_OPERATION_PROJECTION_DOMAIN,
        new_hash=projection.composite_hash,
        core_equivalence_hash=equivalence_hash,
        semantic_equivalence=True,
    )


def fi_comparison_operation_projection_for_resolved_op(
    resolved_op: ResolvedOp,
) -> FiOperationComparisonProjection:
    """Create the source-group comparison hash without mutating exact identity."""

    exact = fi_composite_operation_projection_for_resolved_op(resolved_op)
    projection = _copy.deepcopy(exact.selected_projection)
    projection["op_id"] = ""
    projection["sequence"] = 0
    envelope: dict[str, JsonValue] = {
        "schema": FI_OPERATION_COMPARISON_SCHEMA,
        "domain": FI_OPERATION_COMPARISON_DOMAIN,
        "version": FI_OPERATION_PROJECTION_VERSION,
        "projection": projection,
    }
    return FiOperationComparisonProjection(
        projection=projection,
        comparison_hash=canonical_json_hash(envelope),
        exact_hash=exact.selected_hash,
    )


def fi_comparison_execution_projection_for_resolved_op(
    resolved_op: ResolvedOp,
) -> FiOperationComparisonProjection:
    """Project the exact closed execution mapping into the comparison domain."""

    comparison = fi_comparison_operation_projection_for_resolved_op(resolved_op)
    exact_execution = extract_closed_executable_operation(resolved_op)
    execution = _copy.deepcopy(exact_execution)
    identity_value = execution.get("operation_identity")
    if type(identity_value) is not dict:
        raise _block("closed execution operation_identity is not an exact dict")
    identity = cast("dict[str, JsonValue]", identity_value)
    identity["op_id"] = ""
    identity["amendment_op_id"] = ""
    identity["legal_operation_id"] = ""
    binding_value = execution.get("mutation_boundary_binding")
    if type(binding_value) is not dict:
        raise _block("closed execution mutation_boundary_binding is not an exact dict")
    binding = cast("dict[str, JsonValue]", binding_value)
    binding["legal_operation_projection_hash"] = comparison.comparison_hash
    envelope: dict[str, JsonValue] = {
        "schema": "lawvm.fi.operation_comparison_execution.v1",
        "domain": FI_OPERATION_COMPARISON_DOMAIN,
        "version": FI_OPERATION_PROJECTION_VERSION,
        "projection": execution,
    }
    return FiOperationComparisonProjection(
        projection=comparison.projection,
        comparison_hash=comparison.comparison_hash,
        exact_hash=comparison.exact_hash,
        execution_projection=execution,
        execution_hash=canonical_json_hash(envelope),
    )


def _block(message: str) -> UnrepresentableSubjectError:
    return UnrepresentableSubjectError(_UNPROJECTED, message)


def _project_routing_intent(intent: "CanonicalIntent") -> dict[str, JsonValue]:
    """Project the `CanonicalIntent` variant + its target/relocation lanes.

    The variant TAG (Replace/Insert/Repeal/TextPatch/Relabel/Move — the capitalized
    class name) is the wire ``kind``. Target family/facet/leaf come from the Axis-2
    target union; relabel/move addresses come from the relocation variants.
    """

    relabel_source: JsonValue = None
    relabel_destination: JsonValue = None
    move_source: JsonValue = None
    move_destination_parent: JsonValue = None

    if isinstance(intent, (Replace, Insert, Repeal)):
        target = intent.target
        if isinstance(target, NodeTarget):
            family, address, facet = "node", target.address, None
        elif isinstance(target, FacetTarget):
            family, address, facet = "facet", target.host, target.facet.value
        else:  # pragma: no cover - Replace/Insert/Repeal targets are Node|Facet
            raise _block(f"unsupported {type(intent).__name__} target {type(target).__name__}")
    elif isinstance(intent, TextPatch):
        target = intent.target
        if not isinstance(target, TextTarget):  # pragma: no cover - typed invariant
            raise _block(f"TextPatch target must be a TextTarget, got {type(target).__name__}")
        family, address, facet = "text", target.host, None
    elif isinstance(intent, Relabel):
        family, address, facet = "node", intent.source.address, None
        relabel_source = closed_address_projection(intent.source.address)
        relabel_destination = closed_address_projection(intent.destination.address)
    elif isinstance(intent, Move):
        family, address, facet = "node", intent.source.address, None
        move_source = closed_address_projection(intent.source.address)
        move_destination_parent = closed_address_projection(intent.destination_parent)
    else:  # pragma: no cover - the union is closed
        raise _block(f"unknown CanonicalIntent variant {type(intent).__name__}")

    return {
        "kind": type(intent).__name__,
        "target_family": family,
        "target_leaf_kind": address.leaf_kind(),
        "target_facet": facet,
        "relabel_source": relabel_source,
        "relabel_destination": relabel_destination,
        "move_source": move_source,
        "move_destination_parent": move_destination_parent,
    }


def _project_scope_confidence(rop: ResolvedOp) -> JsonValue:
    """Project the FI `ScopeConfidence` (all-enum-value fields; no floats).

    The carrier + its enum owners are proved genuine by ``_require_scope_confidence``
    (called from ``_enforce_typed_carriers`` before any projector runs), so a foreign
    same-value enum can never reach here. The ``confidence`` value is emitted under the
    explicitly-scoped key ``scope_resolution_confidence`` (sol V2-rework-5 MED 3): it is
    the same ``ScopeResolutionConfidence`` whose identity drives FI ``is_explicit``
    resolution, so it is a control-relevant cross-phase value, NOT §11.8 bare-`confidence`
    diagnostic metadata, and must not ride a bare `confidence` key.
    """

    return _scope_confidence_projection(
        rop.resolved_scope_confidence,
        "ResolvedOp.resolved_scope_confidence",
    )


def _project_execution_provenance(rop: ResolvedOp) -> dict[str, JsonValue]:
    """Project the typed `OpProvenance` sum via the canonical serializer.

    A `None` provenance is the LEGITIMATE no-recovery stamp of an ordinary
    grammar-parsed op (`serialize_provenance` returns None; strict apply admits
    Parsed OR None), so it projects an explicit closed absence variant
    ``{"variant": "none"}`` — NOT a fabricated Parsed and NOT a fail-closed block
    (sol 3.2b-i MED 6). ``serialize_provenance`` sorts recognizer ids and lists
    coverage spans (canonical-JSON safe) but emits the discriminant under ``kind``;
    the neutral carrier requires ``variant``, so rename it and guard a collision.
    """

    serialized = serialize_provenance(rop.provenance)
    if serialized is None:
        return {"variant": "none"}
    if "variant" in serialized:  # pragma: no cover - serializer emits kind, never variant
        raise _block("serialized provenance already carries a 'variant' key")
    projection: dict[str, JsonValue] = {}
    for key, value in serialized.items():
        projection["variant" if key == "kind" else key] = value
    if not isinstance(projection.get("variant"), str):  # pragma: no cover - kind is a str
        raise _block("serialized provenance is missing its variant discriminant")
    return projection


def _project_source_slice(rop: ResolvedOp) -> dict[str, JsonValue]:
    source = rop.resolved_op_source
    source_statute = rop.resolved_source_statute
    if not source_statute:
        raise _block("ResolvedOp has no resolved source statute; cannot project the source slice")
    source_anchor: JsonValue = None
    enacted = ""
    effective = ""
    expires = ""
    operation_source_title = ""
    if source is not None:
        enacted = source.enacted
        effective = source.effective
        expires = source.expires
        operation_source_title = source.title
        if source.source_anchor is not None:
            source_anchor = source.source_anchor.as_jsonable()
    resolved_source_issue_date = rop.resolved_source_issue_date
    resolved_source_title = rop.resolved_source_title
    descendant = rop._source_descendant_scope_result
    if descendant is None:
        raise _block("ResolvedOp has no lowering-owned descendant-scope result")
    if type(descendant) is not SourceDescendantScopeResult:
        raise _block(
            "ResolvedOp._source_descendant_scope_result is not exactly "
            "SourceDescendantScopeResult"
        )
    if descendant is not None:
        if not source_descendant_scope_result_is_well_formed(descendant):
            raise _block("SourceDescendantScopeResult is not a closed well-formed result")
        if type(descendant.disposition) is not SourceDescendantScopeDisposition:
            raise _block(
                "SourceDescendantScopeResult.disposition is not exactly "
                "SourceDescendantScopeDisposition"
            )
        if descendant.cue_text is not None and type(descendant.cue_text) is not str:
            raise _block("SourceDescendantScopeResult.cue_text is neither None nor a str")
        resolved_address = rop.resolved_target_address
        expected_address = (
            resolved_address
            if descendant.disposition
            is SourceDescendantScopeDisposition.NOT_APPLICABLE
            else normalize_section_host_address(resolved_address)
        )
        if (
            type(expected_address) is not LegalAddress
            or descendant.target_address != expected_address
        ):
            raise _block(
                "SourceDescendantScopeResult.target_address does not bind the "
                "ResolvedOp section-host address"
            )
        bound_statute = source.statute_id if source is not None else ""
        bound_text = source.raw_text if source is not None else ""
        if (
            type(descendant.source_statute) is not str
            or descendant.source_statute != bound_statute
        ):
            raise _block(
                "SourceDescendantScopeResult.source_statute does not bind the "
                "ResolvedOp OperationSource"
            )
        if (
            type(descendant.source_text_hash) is not str
            or descendant.source_text_hash != _source_descendant_scope_text_hash(bound_text)
        ):
            raise _block(
                "SourceDescendantScopeResult.source_text_hash does not bind the "
                "ResolvedOp OperationSource.raw_text"
            )
    return {
        "source_statute": source_statute,
        "enacted": enacted,
        "effective": effective,
        "expires": expires,
        "operation_source_title": operation_source_title,
        "resolved_source_issue_date": (
            resolved_source_issue_date.isoformat()
            if resolved_source_issue_date is not None
            else ""
        ),
        "resolved_source_title": resolved_source_title,
        "source_anchor": source_anchor,
        "descendant_scope_result": (
            None
            if descendant is None
            else {
                "disposition": descendant.disposition.value,
                "cue_text": descendant.cue_text,
                "source_statute": descendant.source_statute,
                "source_text_hash": descendant.source_text_hash,
                "target_address": {
                    "path": [list(pair) for pair in descendant.target_address.path],
                    "ordinals": [
                        list(pair) for pair in descendant.target_address.ordinals
                    ],
                    "root": descendant.target_address.root,
                },
            }
        ),
    }


def _payload_materiality_kind(rop: ResolvedOp, selected_slot_ir: object) -> str:
    """Effective payload materiality over EVERY executable payload lane (sol MED 7)."""

    if rop.is_repeal_action:
        return "tombstone"
    if rop.muutos_ir is not None or rop.amend_sub_ir is not None or selected_slot_ir is not None:
        return "payload"
    return "no_payload"


def _project_slot_binding(
    binding: SparsePayloadSlotBinding,
    *,
    admissibility: str,
    certificate: AdmissibleBindingCoverage,
) -> dict[str, JsonValue]:
    """Project one typed sparse binding and its owner-side certificate."""

    if type(binding) is not SparsePayloadSlotBinding:
        raise _block(
            "ResolvedOp.slot_assignment.sparse_slot_bindings contains a non-typed row"
        )
    for label, value in (
        ("op_description", binding.op_description),
        ("op_type", binding.op_type),
        ("payload_slot_label", binding.payload_slot_label),
        ("binding_rule_id", binding.binding_rule_id),
        ("op_id", binding.op_id),
    ):
        if type(value) is not str:
            raise _block(f"ResolvedOp.slot_assignment.{label} is not exactly str")
    if not binding.op_id:
        raise _block("ResolvedOp.slot_assignment binding has no stable operation id")
    if type(binding.payload_slot_index) is not int or isinstance(
        binding.payload_slot_index, bool
    ) or binding.payload_slot_index < 0:
        raise _block(
            "ResolvedOp.slot_assignment.payload_slot_index is not a non-negative int"
        )
    for label, value in (
        ("target_paragraph", binding.target_paragraph),
        ("target_item", binding.target_item),
        ("target_special", binding.target_special),
    ):
        if value is not None and type(value) not in (int, str):
            raise _block(
                f"ResolvedOp.slot_assignment.{label} has an invalid typed value"
            )
        if label == "target_paragraph" and isinstance(value, bool):
            raise _block(
                "ResolvedOp.slot_assignment.target_paragraph must not be bool"
            )
    if type(admissibility) is not str or admissibility != "single":
        raise _block(
            "ResolvedOp.slot_assignment binding is not a single admissible binding"
        )
    if type(certificate) is not AdmissibleBindingCoverage:
        raise _block(
            "ResolvedOp.slot_assignment binding certificate has the wrong exact type"
        )
    if (
        type(certificate.slot_id) is not int
        or isinstance(certificate.slot_id, bool)
        or certificate.slot_id < 0
        or type(certificate.amendment_id) is not str
        or type(certificate.candidate_count) is not int
        or isinstance(certificate.candidate_count, bool)
        or certificate.candidate_count < 0
        or type(certificate.admissibility) is not str
    ):
        raise _block(
            "ResolvedOp.slot_assignment binding certificate has an invalid typed field"
        )
    if (
        certificate.slot_id != binding.payload_slot_index
        or certificate.candidate_count != 1
        or certificate.admissibility != "single"
    ):
        raise _block(
            "ResolvedOp.slot_assignment binding certificate does not denote its row"
        )
    return {
        "op_description": binding.op_description,
        "op_type": binding.op_type,
        "target_paragraph": binding.target_paragraph,
        "target_item": binding.target_item,
        "target_special": binding.target_special,
        "payload_slot_index": binding.payload_slot_index,
        "payload_slot_label": binding.payload_slot_label,
        "binding_rule_id": binding.binding_rule_id,
        "op_id": binding.op_id,
        "binding_admissibility": admissibility,
        "binding_certificate": {
            "slot_id": certificate.slot_id,
            "amendment_id": certificate.amendment_id,
            "candidate_count": certificate.candidate_count,
            "admissibility": certificate.admissibility,
        },
    }


def _project_slot_assignment(
    rop: ResolvedOp,
) -> tuple[JsonValue, list[JsonValue]]:
    """Project the exact deterministic subset consumed by FI subsection apply.

    Unassigned slots, fallback-order mismatches, and elaboration observations
    are not silently discarded.  They remain outside this closed subject
    grammar and therefore fail closed.
    """

    assignment = rop.slot_assignment
    if assignment is None:
        return None, []
    if type(assignment) is not SubsectionSlotAssignmentResult:
        raise _block("ResolvedOp.slot_assignment is not the exact typed carrier")
    if SubsectionSlotAssignmentResult.is_exactly_empty(assignment):
        return None, []
    if type(assignment.subsec_map) is not SubsectionSlotMap:
        raise _block("ResolvedOp.slot_assignment.subsec_map is not the exact typed map")
    if type(assignment.unassigned_payload_slots) is not tuple or any(
        type(slot) is not str for slot in assignment.unassigned_payload_slots
    ):
        raise _block(
            "ResolvedOp.slot_assignment.unassigned_payload_slots is not an exact text tuple"
        )
    if type(assignment.fallback_order_mismatches) is not tuple:
        raise _block(
            "ResolvedOp.slot_assignment.fallback_order_mismatches is not an exact tuple"
        )
    if type(assignment.binding_observations) is not tuple:
        raise _block(
            "ResolvedOp.slot_assignment.binding_observations is not an exact tuple"
        )
    if type(assignment.used_subs) is not tuple or any(
        type(value) is not int or isinstance(value, bool) or value < 0
        for value in assignment.used_subs
    ):
        raise _block("ResolvedOp.slot_assignment.used_subs is not a non-negative int tuple")
    if assignment.unassigned_payload_slots:
        raise _block(
            "ResolvedOp.slot_assignment has unassigned payload slots; exact subject "
            "projection cannot claim a complete payload"
        )
    if assignment.fallback_order_mismatches:
        raise _block(
            "ResolvedOp.slot_assignment has fallback-order mismatches; exact subject "
            "projection cannot claim deterministic payload ownership"
        )
    if assignment.binding_observations:
        raise _block(
            "ResolvedOp.slot_assignment carries unprojected elaboration observations"
        )
    stable_map = assignment.subsec_map._by_stable_op_id
    object_map = assignment.subsec_map._by_op_id
    identity_map = assignment.subsec_map._stable_id_by_identity_key
    if type(stable_map) is not dict or type(object_map) is not dict or type(identity_map) is not dict:
        raise _block("ResolvedOp.slot_assignment.subsec_map has an invalid internal shape")
    if any(
        type(key) is not str or type(value) is not IRNode
        for key, value in stable_map.items()
    ):
        raise _block("ResolvedOp.slot_assignment.subsec_map has an invalid stable mapping")
    if any(
        type(key) is not int or type(value) is not IRNode
        for key, value in object_map.items()
    ):
        raise _block("ResolvedOp.slot_assignment.subsec_map has an invalid identity mapping")
    if any(
        type(key) is not int or type(value) is not str
        for key, value in identity_map.items()
    ):
        raise _block("ResolvedOp.slot_assignment.subsec_map has an invalid identity crosswalk")
    if set(object_map) != set(identity_map) or {
        identity_map[key] for key in object_map
    } != set(stable_map):
        raise _block(
            "ResolvedOp.slot_assignment.subsec_map stable/object mappings are not total"
        )
    if type(assignment.sparse_slot_bindings) is not tuple:
        raise _block("ResolvedOp.slot_assignment.sparse_slot_bindings is not a tuple")
    if type(assignment.binding_certificates) is not tuple:
        raise _block("ResolvedOp.slot_assignment.binding_certificates is not a tuple")
    if len(assignment.sparse_slot_bindings) != len(assignment.binding_certificates):
        raise _block(
            "ResolvedOp.slot_assignment bindings and certificates are not one-to-one"
        )
    if type(assignment.binding_admissibility_by_op_id) is not tuple:
        raise _block(
            "ResolvedOp.slot_assignment.binding_admissibility_by_op_id is not a tuple"
        )
    admissibility_rows = assignment.binding_admissibility_by_op_id
    if any(
        type(row) is not tuple
        or len(row) != 2
        or type(row[0]) is not str
        or type(row[1]) is not str
        for row in admissibility_rows
    ):
        raise _block("ResolvedOp.slot_assignment admissibility rows are not typed pairs")
    admissibility = dict(admissibility_rows)
    if len(admissibility) != len(admissibility_rows):
        raise _block("ResolvedOp.slot_assignment has duplicate admissibility operation ids")
    rows: list[JsonValue] = []
    operation_ids: set[str] = set()
    for binding, certificate in zip(
        assignment.sparse_slot_bindings,
        assignment.binding_certificates,
        strict=True,
    ):
        if type(binding) is not SparsePayloadSlotBinding:
            raise _block("ResolvedOp.slot_assignment has a non-typed sparse binding")
        if binding.op_id in operation_ids:
            raise _block("ResolvedOp.slot_assignment has duplicate sparse operation ids")
        operation_ids.add(binding.op_id)
        if binding.op_id not in stable_map or binding.op_id not in admissibility:
            raise _block(
                "ResolvedOp.slot_assignment sparse row is not joined to its stable map"
            )
        if certificate.amendment_id != rop.resolved_source_statute:
            raise _block(
                "ResolvedOp.slot_assignment certificate source statute differs from operation"
            )
        rows.append(
            _project_slot_binding(
                binding,
                admissibility=admissibility[binding.op_id],
                certificate=certificate,
            )
        )
    if operation_ids != set(stable_map) or set(admissibility) != operation_ids:
        raise _block(
            "ResolvedOp.slot_assignment stable mappings and sparse rows are not total"
        )
    selected = stable_map.get(rop.op_id)
    if selected is None:
        raise _block(
            f"ResolvedOp.slot_assignment has no stable payload mapping for {rop.op_id!r}"
        )
    _require_ir_node(selected, "ResolvedOp.slot_assignment.selected_subsection")
    if admissibility.get(rop.op_id) != "single":
        raise _block(
            "ResolvedOp.slot_assignment current operation is not single-admissible"
        )
    return closed_ir_projection(selected), rows


def project_closed_elaboration_bundle(rop: ResolvedOp) -> dict[str, JsonValue]:
    """Project the payload lanes owned by FI elaboration, without claiming executability.

    This is the single payload projector used by both the full execution-subject
    adapter and pre-authorization candidate evidence.  A non-empty slot assignment
    is admitted only through the exact deterministic projection validated by
    ``_project_slot_assignment``.  An exact empty assignment is evidence-equivalent
    to no selected slot for this payload projection.
    """

    if type(rop) is not ResolvedOp:
        raise _block(f"elaboration bundle input is not exactly ResolvedOp: {type(rop).__name__}")
    _require_ir_node(rop.muutos_ir, "ResolvedOp.muutos_ir")
    _require_ir_node(rop.cross_ir, "ResolvedOp.cross_ir")
    _require_ir_node(rop.amend_sub_ir, "ResolvedOp.amend_sub_ir")
    _require_payload_completeness(rop.payload_completeness)

    selected_slot_ir, sparse_slot_bindings = _project_slot_assignment(rop)

    def semantic_ir(node: IRNode | None) -> IRNode | None:
        return (
            strip_native_source_positional_witnesses(node)
            if node is not None
            else None
        )

    primary_ir = semantic_ir(rop.muutos_ir)
    cross_ir = semantic_ir(rop.cross_ir)
    assigned_subsection_ir = semantic_ir(rop.amend_sub_ir)
    return {
        "payload_materiality_kind": _payload_materiality_kind(rop, selected_slot_ir),
        "primary_ir": closed_ir_projection(primary_ir),
        "cross_ir": closed_ir_projection(cross_ir),
        "assigned_subsection_ir": closed_ir_projection(assigned_subsection_ir),
        "selected_slot_ir": selected_slot_ir,
        "sparse_slot_bindings": sparse_slot_bindings,
        "payload_completeness": (
            rop.payload_completeness.to_dict()
            if rop.payload_completeness is not None
            else None
        ),
    }


# ---------------------------------------------------------------------------
# The v0 read-set manifest (sol 3.2b-i HIGH 3): an EXHAUSTIVE disposition of every
# ResolvedOp field, ratchet-tested against `dataclasses.fields(ResolvedOp)` so a NEW
# runner read cannot be added invisibly. Dispositions:
#   PROJECTED — faithfully committed to the closed projection;
#   DERIVED   — folded into a projected typed value (provenance/scope); its raw form is
#               not read by the per-op apply tree path (findings only);
#   NESTED    — the inner AmendmentOp: its still-live per-op reads are validated below;
#   BLOCKED   — v0 cannot faithfully represent it; POPULATED (truthy) => fail closed.
# ---------------------------------------------------------------------------
_PROJECTED = "projected"
_DERIVED = "derived"
_NESTED = "nested_validated"
_BLOCKED = "blocked"

_RESOLVED_OP_DISPOSITIONS: dict[str, str] = {
    "op": _NESTED,
    "muutos_ir": _PROJECTED,
    "cross_ir": _PROJECTED,
    "amend_sub_ir": _PROJECTED,
    "target_norm": _PROJECTED,  # validated == resolved target leaf label below
    "target_unit_kind": _PROJECTED,
    "op_id": _PROJECTED,
    "_op_type_seed": _PROJECTED,  # -> resolved_action_type
    "_target_special_override": _PROJECTED,  # -> effective_special_mode
    "move_clause_target_unit_kind": _BLOCKED,
    "move_clause_target_chapter": _BLOCKED,
    "move_clause_target_part": _BLOCKED,
    "post_repeal_item_shift_label": _BLOCKED,
    "post_repeal_item_shift_effect": _BLOCKED,
    "body_chapter_move_from": _BLOCKED,
    "named_row_targets": _BLOCKED,
    "numbered_table_targets": _BLOCKED,
    "voimaantulo_repeal": _BLOCKED,
    "extraction_provenance_tags": _DERIVED,
    "target_guessing_provenance_tags": _DERIVED,
    "scope_provenance_tags": _DERIVED,
    "scope_confidence": _PROJECTED,
    "is_temporary": _BLOCKED,
    "temporal_activation": _BLOCKED,
    "witness_rule_id": _DERIVED,
    "_op_source_override": _PROJECTED,  # -> source slice (subfields validated below)
    "_target_address_override": _PROJECTED,  # -> resolved_target_address
    "_destination_address_override": _PROJECTED,  # -> resolved_destination_address
    "_source_statute_override": _PROJECTED,  # -> source_statute
    "_source_issue_date_override": _PROJECTED,
    "_source_title_override": _PROJECTED,
    "target_version_statute_id": _BLOCKED,
    "slot_assignment": _PROJECTED,  # exact deterministic bindings are committed in the bundle
    "payload_completeness": _PROJECTED,
    "_source_descendant_scope_result": _PROJECTED,
    "intent": _PROJECTED,
    "_provenance": _PROJECTED,  # -> execution_provenance
    # Sparse source-LO transport proof: the executed operation is already the
    # transported `lo` selected by the lowerer, and
    # `checked_transition_history_ingress_check` re-checks this proof against
    # the original preparation before emission.  The v0 projection does not
    # read the evidence a second time.
    "source_lo_transport": _DERIVED,
    "_stamped_recognizers": _DERIVED,
    "_from_fallback": _DERIVED,
}

# Exact core-owned LegalOperation lanes newly read by the v7 boundary binding.
# Keep this static and ratchet it against dataclasses.fields(LegalOperation):
# adding a core lane must force an adapter/read-set version decision instead of
# silently changing the hash recipe.
_LEGAL_OPERATION_BOUNDARY_READ_SET = frozenset(
    {
        "op_id",
        "sequence",
        "action",
        "target",
        "payload",
        "anchor",
        "insert_order",
        "destination",
        "source",
        "applicability",
        "provenance_tags",
        "text_patch",
        "group_id",
        "witness_rule_id",
        "parse_witness",
        "scope_confidence",
        "move_destination",
        "raw_text",
        "execution_authorization",
        "snapshot_ownership",
        "target_version_dependency",
        "text_split",
        "parameter_update",
        "range_migration",
    }
)
_LEGAL_OPERATION_NON_BOUNDARY_IDENTITY_SET = (
    LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS
)

# OperationSource lanes: these six are projected in the source slice; ``raw_text`` is
# committed by the lowering-owned descendant-scope result and is blocked when a
# cross-heading payload makes the legacy raw-text mutation predicate reachable.
# Every OTHER field alters emitted tree/timeline
# provenance and must be at its dataclass default, else fail closed.
_SOURCE_PROJECTED = frozenset(
    {"statute_id", "enacted", "effective", "expires", "title", "source_anchor"}
)

_RESOLVED_OP_BLOCKED_FIELD_DEFAULTS: dict[str, object] = {
    "move_clause_target_unit_kind": None,
    "move_clause_target_chapter": None,
    "move_clause_target_part": None,
    "post_repeal_item_shift_label": None,
    "post_repeal_item_shift_effect": None,
    "body_chapter_move_from": None,
    "named_row_targets": (),
    "numbered_table_targets": (),
    "voimaantulo_repeal": False,
    "is_temporary": False,
    "temporal_activation": None,
    "target_version_statute_id": None,
}

_OPERATION_SOURCE_UNPROJECTED_FIELD_DEFAULTS: tuple[tuple[str, object], ...] = (
    ("expires_original", ""),
    ("expiry_chain", ()),
    ("corrected_by", ""),
    ("commencement_source", ""),
    ("commencement_title", ""),
    ("authority_layer", ENACTED_AUTHORITY),
    ("legal_status", COMMENCED_STATUS),
    ("branch_id", ""),
    ("scenario_id", ""),
    ("expected_apply_count", 1),
)


def _is_canonical_default(value: object, default: object) -> bool:
    """Whether ``value`` is EXACTLY the canonical ``default`` — type-aware, not `==` (sol V2-rework-8).

    Python cross-type equality forges absence (`0 == False`, `True == 1`, a `__eq__`-lying object
    `== None`/`== ""`), so a plain `value == default` admits mistyped look-alikes into a lane the
    projection assumes is at its exact default. Use identity for `None`/`bool` singletons and an
    exact-type-plus-equality check otherwise. (`value == default` for a lying `__eq__` can also raise;
    the exact-type guard runs first so such a value fails on type, not by raising.)
    """

    if default is None:
        return value is None
    if default is True or default is False:
        return value is default
    return type(value) is type(default) and value == default


def _require_scope_confidence(scope: object, label: str) -> None:
    """Prove a genuine, fully-typed FI `ScopeConfidence` (sol V2-rework-5/6 HIGH 1).

    `ScopeConfidence.is_explicit`/`is_rewritten`/`rung_id` are VIRTUAL properties FI apply +
    the adapter branch on by IDENTITY, so neither a foreign same-`value` enum in
    `source`/`confidence` NOR a `ScopeConfidence` SUBCLASS overriding those properties may be
    accepted: both would project byte-identically while selecting a DIFFERENT executed branch.
    Require the EXACT carrier class (the FI `ScopeConfidence` is the sole concrete producer) and
    genuine enum owners, so the projected `.value`s and the derived `rung_id` are trustworthy.
    """

    if type(scope) is not ScopeConfidence:
        raise _block(
            f"{label} is not exactly a ScopeConfidence (a subclass could override the virtual "
            f"is_explicit/rung_id the adapter+apply branch on by identity): {type(scope).__name__}"
        )
    if type(scope.source) is not ScopeResolutionSource:
        raise _block(
            f"ScopeConfidence.source is not a ScopeResolutionSource: {type(scope.source).__name__} "
            "(a foreign same-value enum would select a different FI resolution branch)"
        )
    if type(scope.confidence) is not ScopeResolutionConfidence:
        raise _block(
            "ScopeConfidence.confidence is not a ScopeResolutionConfidence: "
            f"{type(scope.confidence).__name__} (drives is_explicit by identity)"
        )
    if scope.fallback_reason is not None and type(
        scope.fallback_reason
    ) is not SectionPathResolutionReason:
        raise _block(
            "ScopeConfidence.fallback_reason is neither None nor a SectionPathResolutionReason: "
            f"{type(scope.fallback_reason).__name__}"
        )
    if type(scope.tag) is not str or not scope.tag.strip():
        raise _block(f"ScopeConfidence.tag is not a str: {type(scope.tag).__name__}")
    if scope.resolved_chapter is not None and type(scope.resolved_chapter) is not str:
        raise _block(
            f"ScopeConfidence.resolved_chapter is neither None nor a str: "
            f"{type(scope.resolved_chapter).__name__}"
        )
    rung_id = scope.rung_id
    if type(rung_id) is not str or not rung_id.strip():
        raise _block(
            f"{label}.rung_id must be a non-empty str: {type(rung_id).__name__}"
        )


# Documented depth/nesting budgets (sol V2-rework-7 HIGH 3): the projectors + the neutral
# validator recurse UNBOUNDED, so an input-controlled deep/cyclic graph would exhaust Python's
# recursion limit as a RAW `RecursionError`. Real legal IR / JSON metadata is shallow (< ~30);
# a validator-side budget well under the interpreter limit converts a pathological graph into a
# typed block BEFORE any projector recurses.
_MAX_JSON_DEPTH = 200
_MAX_IR_DEPTH = 200

# The interpreter's int→decimal rendering limit (`sys.get_int_max_str_digits()`, 0 = unlimited). An
# int at/above `10**limit` cannot be rendered by `repr`/`str`, so the set-sorter (`sorted(...,
# key=repr)`) and the JSON encoder raw-raise `ValueError` (sol V2-rework-11 R4). A big-int
# comparison is safe (no decimal conversion), so reject before any render.
#
# The limit is MUTABLE at runtime via `sys.set_int_max_str_digits()`; an import-time cached bound
# could both over-block (limit later raised) and under-block (limit later lowered, letting a now-
# unrenderable int reach the set-sorter) — sol V2-rework-12. So read the limit LIVE on every call so
# validation tracks the exact bound the encoder/set-sorter will apply. Memoize only the expensive
# `10**limit` power, keyed on the live limit, so a stable limit costs one exponentiation.
_INT_LIMIT_CACHE: dict[int, int] = {}


def _int_render_limit() -> int | None:
    max_digits = sys.get_int_max_str_digits()
    if not max_digits:  # 0 = unlimited
        return None
    limit = _INT_LIMIT_CACHE.get(max_digits)
    if limit is None:
        limit = 10**max_digits
        _INT_LIMIT_CACHE[max_digits] = limit
    return limit


def _require_int_representable(value: int, label: str) -> None:
    limit = _int_render_limit()
    if limit is not None and (value >= limit or value <= -limit):
        raise _block(
            f"{label} is an oversized integer (> {sys.get_int_max_str_digits()} decimal digits) "
            "that the canonical encoder / set-sorter cannot render"
        )


def _require_ir_attrs_jsonable(value: object, label: str, depth: int, seen: frozenset[int]) -> None:
    """Mirror `core.ir._jsonable_value` (which RAW-raises during `to_jsonable_dict`), typed + bounded.

    The `attrs` projector accepts only ``dict`` (not an arbitrary `Mapping`), string keys, and
    JSON-primitive / list / tuple / set leaves; anything else raises a raw `TypeError` mid-projection
    (sol V2-rework-7 HIGH 2). Prove that exact grammar here, cycle-aware + depth-bounded.
    """

    if depth > _MAX_JSON_DEPTH:
        raise _block(f"{label} exceeds the max JSON nesting depth {_MAX_JSON_DEPTH}")
    if value is None or isinstance(value, (str, float, bool)):
        return
    if isinstance(value, int):  # non-bool int (bool caught above)
        _require_int_representable(value, label)
        return
    marker = id(value)
    # EXACT dict/FrozenDict (sol pass-9): the projector re-reads via a SECOND `items()` traversal,
    # so a `dict` subclass overriding `items()` to flip on the second read would project something
    # other than what was validated. Real attrs are `dict`/`FrozenDict`; a hostile subclass blocks.
    if type(value) in (dict, FrozenDict):
        if marker in seen:
            raise _block(f"{label} is a cyclic mapping")
        nested = seen | {marker}
        for key, inner in cast("dict[object, object]", value).items():
            if not isinstance(key, str):
                raise _block(f"{label} has a non-string key of type {type(key).__name__} (the attrs projector requires str keys)")
            _require_ir_attrs_jsonable(inner, f"{label}.{key}", depth + 1, nested)
        return
    if isinstance(value, (list, tuple)):
        if marker in seen:
            raise _block(f"{label} is a cyclic sequence")
        nested = seen | {marker}
        for index, inner in enumerate(value):
            _require_ir_attrs_jsonable(inner, f"{label}[{index}]", depth + 1, nested)
        return
    if isinstance(value, (set, frozenset)):
        for inner in value:
            _require_ir_attrs_jsonable(inner, f"{label}[]", depth + 1, seen)
        return
    raise _block(f"{label} is not JSON-serializable: {type(value).__name__}")


def _require_bounded_acyclic(value: object, label: str, depth: int, seen: frozenset[int]) -> None:
    """Prove a value's container graph is acyclic, depth-bounded, and canonical-JSON-scalar at the leaves.

    For lenient projectors like `PayloadCompletenessWitness.detail`'s `_plain_jsonable` (which
    accepts any `Mapping`, coerces keys, and sorts sets with `key=repr`) the RAW failures are a
    cycle / unbounded depth (`RecursionError`) AND a leaf whose `repr` raw-raises before the neutral
    canonical-JSON gate (an oversized int, or an ordinary object like `Fraction(10**5000, 1)` whose
    `repr` embeds one — sol V2-rework-12 R5.2). So bound depth, detect cycles, and require each leaf
    to be a simple scalar (str/float/bool/None or a representable int). This is a SUPERSET of the
    LawVM canonical-JSON scalar set (`str|int|bool|None`): `float` is admitted here and then rejected
    typed by the downstream canonical gate — safe over-admission, never an over-block or a raw escape.
    So it never blocks a value that would have serialized, and no non-scalar leaf whose `repr` could
    raw-raise reaches the projector's `sorted(..., key=repr)` (sol V2-rework-13).
    """

    if depth > _MAX_JSON_DEPTH:
        raise _block(f"{label} exceeds the max JSON nesting depth {_MAX_JSON_DEPTH}")
    marker = id(value)
    # EXACT dict/FrozenDict (sol pass-9): `_plain_jsonable` re-reads via a SECOND `items()`
    # traversal, so an arbitrary `Mapping`/`dict` subclass could return a different (or raising)
    # mapping on the second read. Real `detail` is a `FrozenDict` (frozen at __post_init__).
    if type(value) in (dict, FrozenDict):
        if marker in seen:
            raise _block(f"{label} is a cyclic mapping")
        nested = seen | {marker}
        for key, inner in cast("dict[object, object]", value).items():
            # `_plain_jsonable` calls `str(key)` (sol V2-rework-8 HIGH 2): a non-string key is
            # SILENTLY coerced into an accepted JSON key, and a key whose `__str__` raises escapes
            # raw. Require genuine string keys (checked before any `str()` is invoked).
            if not isinstance(key, str):
                raise _block(f"{label} has a non-string key of type {type(key).__name__}")
            _require_bounded_acyclic(inner, f"{label}.{key}", depth + 1, nested)
        return
    if isinstance(value, Mapping):
        # A non-dict/FrozenDict Mapping the projector would still re-traverse (`_plain_jsonable`
        # accepts any Mapping) — block rather than treat as a leaf (sol pass-9).
        raise _block(f"{label} is a non-dict/FrozenDict mapping: {type(value).__name__}")
    if isinstance(value, (list, tuple)):
        if marker in seen:
            raise _block(f"{label} is a cyclic sequence")
        nested = seen | {marker}
        for inner in value:
            _require_bounded_acyclic(inner, f"{label}[]", depth + 1, nested)
        return
    if isinstance(value, (set, frozenset)):
        for inner in value:
            _require_bounded_acyclic(inner, f"{label}[]", depth + 1, seen)
        return
    # Leaf: require an exact canonical-JSON scalar. `_plain_jsonable` sorts every set member with
    # `key=repr` and the neutral encoder renders each scalar, so a non-scalar leaf whose `repr`
    # embeds an oversized int (e.g. an ordinary stdlib `Fraction(10**5000, 1)` — hashable, so a
    # legal set member) would raw-raise `ValueError` in the projector's set-sorter BEFORE the typed
    # canonical-JSON gate can reject it (sol V2-rework-12 R5.2). Admitting non-scalar leaves for
    # "later neutral rejection" is therefore unsafe; bound the int and block any other leaf typed.
    # (A hostile str/float subclass with a lying `__repr__` remains the scoped class-2 R2 tail.)
    if value is None or isinstance(value, (str, float, bool)):
        return
    if isinstance(value, int):  # non-bool int (bool caught above)
        _require_int_representable(value, label)
        return
    raise _block(f"{label} is not a canonical-JSON scalar leaf: {type(value).__name__}")


def _require_ir_node(node: object, label: str, depth: int = 0, seen: frozenset[int] = frozenset()) -> None:
    """Recursively prove a genuine, fully-typed, cycle-safe, depth-bounded `IRNode`.

    `IRNode.to_jsonable_dict` projects `kind` via ``str(self.kind)`` and recursively trusts every
    child + `attrs`, so a FOREIGN enum whose ``__str__`` returns a real kind value projects
    byte-identically while `kind is IRNodeKind.SECTION` (which FI apply branches on) flips
    (sol V2-rework-6 HIGH 1B); a corrupted `attrs`/`children`, a cyclic child graph, or a very deep
    tree raw-crashes the projector (sol V2-rework-7 HIGH 2/3). Prove the genuine `IRNodeKind`, the
    owned scalar grammar, the exact JSON `attrs` grammar, and every child — cycle-aware +
    depth-bounded — before any string projection.
    """

    if depth > _MAX_IR_DEPTH:
        raise _block(f"{label} exceeds the max IR nesting depth {_MAX_IR_DEPTH}")
    if node is None:
        return
    if type(node) is not IRNode:
        raise _block(f"{label} is neither None nor an IRNode: {type(node).__name__}")
    marker = id(node)
    if marker in seen:
        raise _block(f"{label} is a cyclic IR node graph")
    if not isinstance(node.kind, IRNodeKind):
        raise _block(
            f"{label}.kind is not a genuine IRNodeKind (a foreign same-text enum loses the "
            f"identity FI apply branches on): {type(node.kind).__name__}"
        )
    if node.label is not None and not isinstance(node.label, str):
        raise _block(f"{label}.label is neither None nor a str: {type(node.label).__name__}")
    if not isinstance(node.text, str):
        raise _block(f"{label}.text is not a str: {type(node.text).__name__}")
    # `to_jsonable_dict` projects attrs via `_jsonable_value`, which requires exactly a ``dict``
    # (a `FrozenDict` is a dict subclass; a `MappingProxyType` is NOT and raw-raises). Require the
    # EXACT dict/FrozenDict type so a `dict` subclass with a flipping `items()` cannot pass the
    # validation and then project differently on the projector's second traversal (sol pass-9).
    if type(node.attrs) not in (dict, FrozenDict):
        raise _block(f"{label}.attrs is not a dict/FrozenDict: {type(node.attrs).__name__}")
    _require_ir_attrs_jsonable(node.attrs, f"{label}.attrs", 0, frozenset())
    if not isinstance(node.children, tuple):
        raise _block(f"{label}.children is not a tuple: {type(node.children).__name__}")
    nested = seen | {marker}
    for index, child in enumerate(node.children):
        _require_ir_node(child, f"{label}.children[{index}]", depth + 1, nested)


def _require_legal_address(address: object, label: str) -> None:
    """Deeply prove a genuine `LegalAddress` owned grammar (sol V2-rework-6 HIGH 2).

    `closed_address_projection` iterates `path`/`ordinals` and dereferences `special.value`,
    so a corrupted-but-`LegalAddress` carrier (path/ordinals not iterable, a foreign `special`
    enum) raw-crashes or forges identity. Prove the full owned shape before projection.
    """

    if address is None:
        return
    if type(address) is not LegalAddress:
        raise _block(f"{label} is neither None nor a LegalAddress: {type(address).__name__}")
    if not isinstance(address.path, tuple):
        raise _block(f"{label}.path is not a tuple: {type(address.path).__name__}")
    for element in address.path:
        if (
            not isinstance(element, tuple)
            or len(element) != 2
            or not isinstance(element[0], str)
            or not isinstance(element[1], str)
        ):
            raise _block(f"{label}.path element is not a (str, str) pair (type {type(element).__name__})")
    if not isinstance(address.ordinals, tuple):
        raise _block(f"{label}.ordinals is not a tuple: {type(address.ordinals).__name__}")
    for pair in address.ordinals:
        if (
            not isinstance(pair, tuple)
            or len(pair) != 2
            or not isinstance(pair[0], int)
            or isinstance(pair[0], bool)
            or not isinstance(pair[1], int)
            or isinstance(pair[1], bool)
        ):
            raise _block(f"{label}.ordinals element is not an (int, int) pair (type {type(pair).__name__})")
    if address.special is not None and not isinstance(address.special, FacetKind):
        raise _block(
            f"{label}.special is neither None nor a genuine FacetKind: {type(address.special).__name__}"
        )
    if address.root is not None and not isinstance(address.root, str):
        raise _block(f"{label}.root is neither None nor a str: {type(address.root).__name__}")


def _require_source_anchor(anchor: object) -> None:
    if anchor is None:
        return
    if type(anchor) is not SourceAnchor:
        raise _block(
            f"OperationSource.source_anchor is neither None nor a SourceAnchor: "
            f"{type(anchor).__name__}"
        )
    if not isinstance(anchor.source_artifact_id, str):
        raise _block("SourceAnchor.source_artifact_id is not a str")
    if not isinstance(anchor.byte_offset, int) or isinstance(anchor.byte_offset, bool):
        raise _block("SourceAnchor.byte_offset is not an int")
    if not isinstance(anchor.byte_len, int) or isinstance(anchor.byte_len, bool):
        raise _block("SourceAnchor.byte_len is not an int")
    if not isinstance(anchor.quote_hash, str):
        raise _block("SourceAnchor.quote_hash is not a str")


def _require_spans(spans: object, label: str) -> None:
    if not isinstance(spans, tuple):
        raise _block(f"{label} is not a tuple: {type(spans).__name__}")
    for span in spans:
        if (
            not isinstance(span, tuple)
            or len(span) != 2
            or not isinstance(span[0], int)
            or isinstance(span[0], bool)
            or not isinstance(span[1], int)
            or isinstance(span[1], bool)
        ):
            raise _block(f"{label} element is not an (int, int) span (type {type(span).__name__})")


def _require_provenance(provenance: object) -> None:
    """Deeply prove the `Parsed | Recovered | None` provenance sum (sol V2-rework-6 HIGH 2).

    `serialize_provenance` treats any non-`Parsed` non-`None` as `Recovered` and dereferences
    `.surface.value`/`.tier.value`, the `recognizer_ids` set, and the coverage spans, so a
    corrupted-but-`Recovered` carrier raw-crashes. Prove every nested owner before serializing.
    """

    if provenance is None:
        return
    if type(provenance) is Parsed:
        if not isinstance(provenance.grammar_rule_id, str):
            raise _block("Parsed.grammar_rule_id is not a str")
        return
    if type(provenance) is not Recovered:
        raise _block(
            f"ResolvedOp.provenance is not a Parsed|Recovered|None: {type(provenance).__name__}"
        )
    if not isinstance(provenance.surface, RecoverySurface):
        raise _block(f"Recovered.surface is not a RecoverySurface: {type(provenance.surface).__name__}")
    if not isinstance(provenance.tier, ConfidenceTier):
        raise _block(f"Recovered.tier is not a ConfidenceTier: {type(provenance.tier).__name__}")
    if not isinstance(provenance.recognizer_ids, frozenset):
        raise _block(
            f"Recovered.recognizer_ids is not a frozenset: {type(provenance.recognizer_ids).__name__}"
        )
    for recognizer in provenance.recognizer_ids:
        if not isinstance(recognizer, RecognizerId):
            raise _block(f"Recovered.recognizer_ids member is not a RecognizerId: type {type(recognizer).__name__}")
    if not isinstance(provenance.from_fallback_provenance, bool):
        raise _block("Recovered.from_fallback_provenance is not a bool")
    if type(provenance.coverage) is not RecognitionCoverage:
        raise _block(
            f"Recovered.coverage is not a RecognitionCoverage: {type(provenance.coverage).__name__}"
        )
    _require_spans(provenance.coverage.recognized_spans, "Recovered.coverage.recognized_spans")
    _require_spans(provenance.coverage.skipped_spans, "Recovered.coverage.skipped_spans")


def _require_payload_completeness(completeness: object) -> None:
    """Prove the fields `PayloadCompletenessWitness.to_dict` dereferences (sol V2-rework-6)."""

    if completeness is None:
        return
    if type(completeness) is not PayloadCompletenessWitness:
        raise _block(
            "ResolvedOp.payload_completeness is neither None nor a PayloadCompletenessWitness: "
            f"{type(completeness).__name__}"
        )
    if not isinstance(completeness.kind, str):
        raise _block("PayloadCompletenessWitness.kind is not a str")
    if not isinstance(completeness.reasons, tuple) or any(
        not isinstance(reason, str) for reason in completeness.reasons
    ):
        raise _block("PayloadCompletenessWitness.reasons is not a tuple of str")
    if not isinstance(completeness.tail_policy, str):
        raise _block("PayloadCompletenessWitness.tail_policy is not a str")
    if type(completeness.detail) not in (dict, FrozenDict):
        raise _block(
            f"PayloadCompletenessWitness.detail is not a dict/FrozenDict: "
            f"{type(completeness.detail).__name__}"
        )
    # `to_dict` calls `_plain_jsonable(detail)`, an unbounded recursive conversion that raw-raises
    # `RecursionError` on a cyclic/very-deep mapping (sol V2-rework-7 HIGH 2) and re-traverses via a
    # second `items()` (sol V2-rework-9). Prove it acyclic + depth-bounded + str-keyed + exact-typed.
    _require_bounded_acyclic(completeness.detail, "PayloadCompletenessWitness.detail", 0, frozenset())


def _require_scope_predicate(predicate: object, label: str) -> None:
    if type(predicate) is not ScopePredicate:
        raise _block(f"{label} is not a ScopePredicate: {type(predicate).__name__}")
    if not isinstance(predicate.dimension, str):
        raise _block(f"{label}.dimension is not a str: {type(predicate.dimension).__name__}")
    if not isinstance(predicate.includes, (frozenset, set)):
        raise _block(
            f"{label}.includes is not a set/frozenset: {type(predicate.includes).__name__}"
        )
    for member in predicate.includes:
        if not isinstance(member, str):
            raise _block(f"{label}.includes contains a non-string member of type {type(member).__name__}")


def _enforce_typed_carriers(rop: ResolvedOp, lo: LegalOperation) -> None:
    """Prove every nested carrier the projectors dereference is DEEPLY, genuinely typed.

    The neutral grammar/representability gate runs only AFTER `extract_...` returns a mapping,
    so a corrupted-but-declared carrier that makes a helper projector raise a raw
    `TypeError`/`AttributeError` (or serialize a foreign same-value enum whose identity FI apply
    branches on) would escape the typed boundary (sol V2-rework-5/6 HIGH 1/2). Prove the COMPLETE
    owned object graph of each dereferenced owner here, BEFORE any projector or derived accessor
    runs, so extraction is typed-total: every rejection is a typed
    `EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`, never a raw exception or an identity-forging
    projection. Outer-`isinstance` is not enough — an `object.__setattr__`-corrupted frozen carrier
    or a virtual-property-overriding subclass must also fail closed.
    """

    # Scalar/derived owners consumed by `_enforce_v0_read_set` / the resolved-scope properties before
    # any other proof (sol pass-9): `target_unit_kind` (equality + scope reads), the stored source
    # statute override (`resolved_source_statute` does an unguarded truthiness on it), and
    # `scope_provenance_tags` (the scope recognizer, reached via `rop.resolved_scope_confidence`
    # below, iterates + stringifies it). These MUST be proved first — the scope-confidence read a
    # few lines down triggers the recognizer.
    if not isinstance(rop.target_unit_kind, str):
        raise _block(f"ResolvedOp.target_unit_kind is not a str: {type(rop.target_unit_kind).__name__}")
    statute_override = rop._source_statute_override
    if statute_override is not None and not isinstance(statute_override, str):
        raise _block(
            "ResolvedOp._source_statute_override is neither None nor a str: "
            f"{type(statute_override).__name__}"
        )
    scope_tags = rop.scope_provenance_tags
    if not isinstance(scope_tags, tuple) or any(not isinstance(tag, str) for tag in scope_tags):
        raise _block("ResolvedOp.scope_provenance_tags is not a tuple of str")
    # IR payload lanes — recursive genuine IRNodeKind + children.
    _require_ir_node(rop.muutos_ir, "ResolvedOp.muutos_ir")
    _require_ir_node(rop.cross_ir, "ResolvedOp.cross_ir")
    _require_ir_node(rop.amend_sub_ir, "ResolvedOp.amend_sub_ir")
    _require_ir_node(lo.payload, "LegalOperation.payload")
    # Target/relocation addresses — deep owned grammar + genuine FacetKind special.
    _require_legal_address(rop.resolved_target_address, "ResolvedOp.resolved_target_address")
    _require_legal_address(
        rop.resolved_destination_address, "ResolvedOp.resolved_destination_address"
    )
    _require_legal_address(lo.move_destination, "LegalOperation.move_destination")
    # Source slice owners (`_project_source_slice` + `_enforce_v0_read_set` deref these).
    source = rop.resolved_op_source
    if source is not None:
        if type(source) is not OperationSource:
            raise _block(
                f"ResolvedOp.resolved_op_source is not an OperationSource: {type(source).__name__}"
            )
        # Every `OperationSource` str field the source-slice projector reads, AND `raw_text` —
        # which `_enforce_v0_read_set` gates by TRUTHINESS (sol V2-rework-7 MED 4): a corrupted
        # falsey `raw_text=0` would otherwise pass the truthy gate and be fed to the descendant
        # recognizer as look-alike absence. Prove exact `str` before any truthiness/recognition.
        for field_name in (
            "statute_id",
            "enacted",
            "effective",
            "expires",
            "title",
            "raw_text",
        ):
            if type(getattr(source, field_name)) is not str:
                raise _block(
                    f"OperationSource.{field_name} is not a str: "
                    f"{type(getattr(source, field_name)).__name__}"
                )
        _require_source_anchor(source.source_anchor)
    stored_source_issue_date = rop._source_issue_date_override
    if (
        stored_source_issue_date is not None
        and type(stored_source_issue_date) is not dt.date
    ):
        raise _block(
            "ResolvedOp._source_issue_date_override is neither None nor exactly date"
        )
    stored_source_title = rop._source_title_override
    if stored_source_title is not None and type(stored_source_title) is not str:
        raise _block(
            "ResolvedOp._source_title_override is neither None nor exactly str"
        )
    source_issue_date = rop.resolved_source_issue_date
    if source_issue_date is not None and type(source_issue_date) is not dt.date:
        raise _block(
            "ResolvedOp.resolved_source_issue_date is neither None nor exactly date"
        )
    if type(rop.resolved_source_title) is not str:
        raise _block("ResolvedOp.resolved_source_title is not exactly str")
    # FI scope-confidence subrecord: prove the STORED carrier BEFORE the runtime normalizer
    # reads `.resolved_chapter` (else a corrupted stored field raw-crashes in normalization),
    # then prove the derived carrier the projector actually emits.
    stored_scope = rop.scope_confidence
    if stored_scope is not None:
        _require_scope_confidence(stored_scope, "ResolvedOp.scope_confidence (stored)")
    resolved_scope = rop.resolved_scope_confidence
    if resolved_scope is not None:
        _require_scope_confidence(resolved_scope, "resolved_scope_confidence")
    # Payload-completeness carrier (`.to_dict()` deref of its owned fields).
    _require_payload_completeness(rop.payload_completeness)
    # Typed provenance sum — deep Parsed|Recovered owners the serializer dereferences.
    _require_provenance(rop.provenance)
    # Applicability tuple — genuine ScopePredicate + string `includes` container/members.
    applicability = lo.applicability
    if not isinstance(applicability, tuple):
        raise _block(
            f"LegalOperation.applicability is not a tuple: {type(applicability).__name__}"
        )
    for index, predicate in enumerate(applicability):
        _require_scope_predicate(predicate, f"LegalOperation.applicability[{index}]")
    # `lo.target` is compared by equality in `_enforce_v0_read_set` and its `.path` is read live by
    # FI apply; prove it deeply + exactly (sol pass-9 decisive: a LegalAddress subclass lying via
    # __eq__ / overriding .path forged a target).
    _require_legal_address(lo.target, "LegalOperation.target")


def _enforce_v0_read_set(rop: ResolvedOp) -> None:
    """Fail closed on any populated runner read this adapter cannot faithfully project.

    Makes the adapter a TOTAL, sound projector over its accepted domain: an op either
    gets a faithful closed projection or a typed block — never a silently-degraded
    subject where the leaf equals another op the runner executes differently.
    """

    # The manifest default check reads defaults from the CANONICAL ResolvedOp dataclass, so prove
    # the outer carrier is exactly `ResolvedOp` — a subclass could redefine a blocked lane's default
    # and have the manifest validate against that foreign default (sol V2-rework-8 HIGH 1).
    if type(rop) is not ResolvedOp:
        raise _block(f"ResolvedOp is not exactly the canonical ResolvedOp: {type(rop).__name__}")
    # BLOCKED riders — must be at their EXACT canonical dataclass default via a TYPE-AWARE predicate,
    # not Python `==` (sol V2-rework-8 HIGH 1): `0 == False`, `True == 1`, and a
    # `__eq__`-lying object `== None` all forge absence. Projected non-default
    # lanes (including the separately totalized exact-empty slot carrier) are
    # validated by their owner projectors below.
    for name, disposition in _RESOLVED_OP_DISPOSITIONS.items():
        if disposition != _BLOCKED:
            continue
        default = _RESOLVED_OP_BLOCKED_FIELD_DEFAULTS.get(name, _dc.MISSING)
        if default is _dc.MISSING or not _is_canonical_default(getattr(rop, name), default):
            raise _block(
                f"ResolvedOp.{name} is not at its exact v0 canonical default (a mistyped/forged "
                "look-alike); a v0-unsupported runner read"
            )

    # target_norm re-routes replay grouping/snapshot targeting independently of the
    # projected address (`resolved_group_key_view` keeps it as the STRUCTURAL-UNIT group
    # label), so it must equal the part/chapter/section label selected by target_unit_kind.
    # `resolved_target_label` FALLS BACK to target_norm when the address lacks that unit,
    # making the check vacuous (sol pass-4), so obtain the unit label DIRECTLY from the
    # address with NO fallback and block a missing selected structural unit.
    address = rop.resolved_target_address
    unit_labels = (
        [label for kind, label in address.path if kind == rop.target_unit_kind]
        if address is not None
        else []
    )
    if not unit_labels:
        raise _block(
            f"resolved target address has no {rop.target_unit_kind!r} structural unit; "
            "target_norm replay-group parity is unrepresentable"
        )
    # Prove `target_norm` is a str BEFORE the equality parity check (sol V2-rework-8 HIGH 1): a
    # `__eq__`-lying non-string that compares equal to the label would else pass while replay
    # normalizes and uses it for target selection.
    if not isinstance(rop.target_norm, str):
        raise _block(f"ResolvedOp.target_norm is not a str: {type(rop.target_norm).__name__}")
    if rop.target_norm != unit_labels[-1]:
        raise _block(
            f"ResolvedOp.target_norm {rop.target_norm!r} != {rop.target_unit_kind} label "
            f"{unit_labels[-1]!r}; a re-routed replay group label"
        )

    # NESTED AmendmentOp/LegalOperation reads that drive the executed tree/write identity.
    # The subsection heading side-effect branches on op.op_type; body-chapter move reads
    # op.body_chapter_move_from; lo.move_destination is a relocation decoy; and the landed
    # write + closure identity read lo.op_id/lo.target/lo.action, so a divergent nested owner
    # is a same-projection/different-execution op (sol pass-3 §2). Block any divergence.
    if rop.op.op_type != rop.resolved_action_type:
        raise _block(
            f"inner AmendmentOp.op_type {rop.op.op_type!r} != resolved_action_type "
            f"{rop.resolved_action_type!r}"
        )
    if rop.op.body_chapter_move_from is not None:
        raise _block("inner AmendmentOp.body_chapter_move_from is not None (a v0-unsupported read)")
    # Prove every op-id owner is a str BEFORE the equality parity checks (sol V2-rework-8 HIGH 1):
    # a `__eq__`-lying non-string id would else pass parity while closure accounting reads it as
    # write/closure identity.
    for owner, owner_id in (
        ("ResolvedOp.op_id", rop.op_id),
        ("AmendmentOp.op_id", rop.op.op_id),
    ):
        if not isinstance(owner_id, str):
            raise _block(f"{owner} is not a str: {type(owner_id).__name__}")
    if rop.op.op_id != rop.op_id:
        raise _block(f"inner AmendmentOp.op_id {rop.op.op_id!r} != ResolvedOp.op_id {rop.op_id!r}")
    lo = rop.op.lo
    if lo is not None:
        if lo.move_destination is not None:
            raise _block("LegalOperation.move_destination is populated; unvalidated move decoy")
        if not isinstance(lo.op_id, str):
            raise _block(f"LegalOperation.op_id is not a str: {type(lo.op_id).__name__}")
        # The live FI bridge still carries a blank legacy LegalOperation id for
        # parser-owned operations.  Preserve that exact runner read and carry
        # the existing source-local intrinsic-v1 evidence alongside it.  This
        # adapter does not claim an old→new crosswalk: v1 lacks the source
        # artifact digest and a population-total collision proof.  A non-empty
        # divergent legacy id remains a hard mismatch; copying the positional
        # id inward would be an unstated identity migration.
        if lo.op_id and lo.op_id != rop.op_id:
            raise _block(f"LegalOperation.op_id {lo.op_id!r} != ResolvedOp.op_id {rop.op_id!r}")
        if lo.target != rop.resolved_target_address:
            raise _block("LegalOperation.target diverges from the resolved target address")
        if _STRUCTURAL_ACTION_TO_OPTYPE.get(lo.action) != rop.resolved_action_type:
            raise _block(
                f"LegalOperation.action {lo.action!r} does not map to resolved_action_type "
                f"{rop.resolved_action_type!r}"
            )

    # Source slice: raw_text (H1); the projected source_statute must equal the actual
    # OperationSource.statute_id (they can diverge — the slice emits resolved_source_statute,
    # not source.statute_id — and both are read post-waist, sol pass-3 §3); and any non-default
    # unprojected OperationSource lane that survives into emitted timeline provenance.
    # Source PRESENCE is itself timeline-selecting (sol pass-5 HIGH): when
    # resolved_op_source is None, snapshot emission falls back to amendment-level
    # source metadata (source_title + group dates), whereas a default-valued concrete
    # source preserves its own empty title. The two project identically here but emit
    # DIFFERENT ProvisionVersion.source, so v0 must fail closed on the absent case
    # rather than silently accept an unprojected fallback branch.
    source = rop.resolved_op_source
    if source is None:
        raise _block(
            "ResolvedOp.resolved_op_source is absent; snapshot emission would fall back to "
            "amendment-level source metadata (source_title / group dates) that v0 does not "
            "project into the execution subject — divergent emitted timeline provenance"
        )
    if source.raw_text and rop.cross_ir is not None:
        raise _block(
            "OperationSource.raw_text is non-empty while cross_ir is populated; v0 "
            "cannot project the raw-text-driven cross-heading mutation predicate as "
            "a typed result"
        )
    # Exact equality (NOT truthy-guarded): a concrete OperationSource with an EMPTY
    # statute_id is emitted as the empty timeline source identity, so an empty value
    # that diverges from the projected resolved_source_statute must also block (sol pass-4).
    if source.statute_id != rop.resolved_source_statute:
        raise _block(
            f"OperationSource.statute_id {source.statute_id!r} != resolved_source_statute "
            f"{rop.resolved_source_statute!r}; divergent timeline source identity"
        )
    if not source.enacted or not source.effective:
        raise _block(
            "OperationSource enacted/effective dates are incomplete; snapshot emission "
            "would consult apply-request fallback dates that this execution subject "
            "does not bind"
        )
    for field_name, default in _OPERATION_SOURCE_UNPROJECTED_FIELD_DEFAULTS:
        if not _is_canonical_default(getattr(source, field_name), default):
            raise _block(
                f"OperationSource.{field_name} is non-default; unprojected timeline metadata"
            )

    # FI action <-> materiality parity: Replace/Insert MUST carry payload; Relabel/Move MUST
    # be payloadless (sol M7). Reject FI-impossible combinations a direct ResolvedOp can hold.
    intent_kind = type(rop.intent).__name__
    materiality = _payload_materiality_kind(rop, None)
    if intent_kind in ("Replace", "Insert") and materiality == "no_payload":
        raise _block(f"{intent_kind} intent with no payload is FI-impossible")
    if intent_kind in ("Relabel", "Move") and materiality != "no_payload":
        raise _block(f"{intent_kind} intent carrying payload is FI-impossible")


def _projection_schema() -> dict[str, JsonValue]:
    return {
        "adapter_id": FI_EXECUTION_SUBJECT_ADAPTER_ID,
        "adapter_version": FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
        "read_set_manifest_id": FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
    }


def _project_mutation_boundary_binding(
    operation: LegalOperation,
) -> dict[str, JsonValue]:
    try:
        composite = fi_composite_operation_projection(operation)
        # The boundary read set is a fixed carrier shape.  Optional core
        # riders are therefore represented explicitly as ``None`` in this
        # binding even when the detached core projection omits them.
        projection = dict(composite.core_projection)
        projection.setdefault("range_migration", None)
        operation_projection_hash = canonical_json_hash(projection)
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        raise _block(
            "LegalOperation cannot be projected into the closed mutation-boundary "
            f"read set: {str(error).strip() or type(error).__name__}"
        ) from error
    if frozenset(projection) != _LEGAL_OPERATION_BOUNDARY_READ_SET:
        raise _block(
            "core LegalOperation projection fields differ from the pinned FI "
            "mutation-boundary read set; bump and review the adapter recipe"
        )
    return {
        "legal_operation_projection_hash": operation_projection_hash,
        "strip_root_prefix": [
            [kind, label]
            for kind, label in FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX
        ],
        "recipe_id": PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
    }


def extract_closed_executable_operation(rop: ResolvedOp) -> dict[str, JsonValue]:
    """Project one fully-elaborated `ResolvedOp` into the closed executable mapping.

    Fails closed with ``EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`` when a required
    runner read is absent (no typed intent, no `LegalOperation`, no source statute,
    no typed provenance) — an incomplete op yields no subject rather than a degraded
    one. The returned mapping is validated in full by the neutral carrier's
    `_validate_closed_operation`; representability/denotation are enforced there.
    """

    if type(rop.op) is not AmendmentOp:
        raise _block(f"ResolvedOp.op is not an AmendmentOp: {type(rop.op).__name__}")
    intent = rop.intent
    if intent is None:
        raise _block("ResolvedOp has no typed CanonicalIntent; cannot project routing")
    lo = rop.op.lo
    if lo is None:
        raise _block("ResolvedOp.op has no LegalOperation; cannot project action/applicability")
    if type(lo) is not LegalOperation:
        raise _block(f"ResolvedOp.op.lo is not a LegalOperation: {type(lo).__name__}")
    address = rop.resolved_target_address
    if address is None:
        raise _block("ResolvedOp has no resolved target address")
    # Prove every nested carrier the projectors dereference is its declared type BEFORE any
    # projector runs, so a corrupted-but-declared carrier fails closed typed rather than
    # raising raw or projecting a foreign same-value enum (sol V2-rework-5 HIGH 1/2).
    _enforce_typed_carriers(rop, lo)
    # Fail closed on any populated runner read this adapter cannot faithfully
    # project (raw-text lanes and unsupported tree/timeline riders). Slot
    # assignment semantics are validated and projected by the elaboration-bundle
    # owner above; incomplete assignments remain rejected there.
    _enforce_v0_read_set(rop)

    resolved_destination = rop.resolved_destination_address

    # The intrinsic operation id is a source-local semantic discriminator.  It
    # must use the same source-witness projection as the closed payload and
    # composite operation hash; otherwise parser-order evidence changes the
    # member identity even though the executable operation is unchanged.
    semantic_lo = lo
    if lo.payload is not None:
        semantic_payload = strip_native_source_positional_witnesses(lo.payload)
        if semantic_payload is not lo.payload:
            semantic_lo = _dc.replace(lo, payload=semantic_payload)
    try:
        intrinsic_operation_id = intrinsic_operation_id_v1(
            semantic_lo,
            source_statute=rop.resolved_source_statute,
        )
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        raise _block(
            "LegalOperation cannot be projected into the intrinsic operation "
            f"identity: {str(error).strip() or type(error).__name__}"
        ) from error
    if not intrinsic_operation_id:
        raise _block(
            "LegalOperation has no provable FI intrinsic operation id; "
            "parse witness/span is incomplete"
        )

    return {
        "projection_schema": _projection_schema(),
        "operation_identity": {
            "op_id": rop.op_id,
            "amendment_op_id": rop.op.op_id,
            "legal_operation_id": lo.op_id,
            "intrinsic_operation_id": intrinsic_operation_id,
            "intrinsic_identity_schema": FI_INTRINSIC_OPERATION_ID_SCHEMA_V1,
            "intrinsic_identity_role": _FI_INTRINSIC_OPERATION_ID_ROLE,
            "qualification_residual_code": (
                _FI_OPERATION_ID_QUALIFICATION_RESIDUAL
            ),
        },
        # The EFFECTIVE FI runner action (resolved_action_type), not the lossy
        # compatibility-shell lo.action which folds HEADING_REPLACE/META/TEXT_PATCH into
        # REPLACE (sol 3.2b-i HIGH 2). Typed action<->intent<->claim reconciliation is 3.2b-ii.
        "execution_action": {"action": rop.resolved_action_type.value},
        "mutation_boundary_binding": _project_mutation_boundary_binding(lo),
        "resolved_target": {
            "address": closed_address_projection(address),
            "target_unit_kind": rop.target_unit_kind,
            "effective_special_mode": rop.effective_target_special,
        },
        "resolved_relocation": {
            # The RESOLVED destination the runner reads (canonicalized override or
            # lo.destination|lo.anchor), not the unresolved lo.destination (sol HIGH 5).
            "destination_address": (
                closed_address_projection(resolved_destination)
                if resolved_destination is not None
                else None
            ),
            "move_destination": (
                closed_address_projection(lo.move_destination)
                if lo.move_destination is not None
                else None
            ),
        },
        "routing_intent": _project_routing_intent(intent),
        "elaboration_bundle": project_closed_elaboration_bundle(rop),
        "source_execution_slice": _project_source_slice(rop),
        "scope_confidence": _project_scope_confidence(rop),
        "execution_provenance": _project_execution_provenance(rop),
        "applicability": closed_scope_predicate_projection(lo.applicability),
    }
