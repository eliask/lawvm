"""Exact Finland base-source-set request and supplied selected-use inputs.

Consumes already-selected base source uses and read bindings. Does not open
archives, call compiler-source selection, chapter seed, replay, timeline, PIT,
or oracle code.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.compartments import (
    DEFAULT_DECLARED_BASE_COMPARTMENTS,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.roles import (
    DEFAULT_DECLARED_BASE_SOURCE_ROLES,
    BaseSourceRole,
)
from lawvm.substrate.roots import leaf_hash, set_root

FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0 = (
    "fi_base_source_set_original_enactment_observation_v0"
)


class BaseSourceHorizon(StrEnum):
    ORIGINAL_ENACTMENT = "OriginalEnactmentSourceHorizon"
    IMPORTED_SNAPSHOT = "ImportedSnapshotSourceHorizon"
    UNRESOLVED = "SourceHorizonUnresolved"


class BaseSourceSetClaimedScope(StrEnum):
    FULL_WORK = "full_work"
    BODY_ONLY = "body_only"
    # The selected Finnish expression. Not a full-work claim and not a
    # package-member terminal copied onto the three expression uses.
    FINNISH_EXPRESSION = "finnish_original_expression_as_published"


@dataclass(frozen=True, slots=True)
class FinlandSelectedBaseSourceUse:
    """One immutable selected base-source use for a declared role."""

    role: BaseSourceRole
    work_id: str
    revision_id: str
    content_digest: str
    expression_language: str
    selected_use_root: str


@dataclass(frozen=True, slots=True)
class FinlandBaseSourceReadBinding:
    """Exact read correspondence for one selected base-source use.

    Marker fields are observation evidence already derived from selected bytes;
    the checker does not re-parse payloads to invent them.
    """

    role: BaseSourceRole
    expected_digest: str
    observed_digest: str | None
    abridged_gap_marker_present: bool
    pairing_group: str


@dataclass(frozen=True, slots=True)
class FinlandBaseSourceSetRequest:
    profile_id: str
    tip_pin: str
    work_id: str
    claimed_scope: BaseSourceSetClaimedScope
    source_horizon: BaseSourceHorizon
    declared_roles: tuple[BaseSourceRole, ...]
    declared_compartments: tuple[BaseCompartmentKind, ...]
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...]
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...]
    later_amendment_digests: tuple[str, ...]
    request_root: str
    unresolved_owned_digest: str | None = None
    unresolved_owned_revision_id: str | None = None


def selected_base_source_use_root(
    *,
    role: BaseSourceRole,
    work_id: str,
    revision_id: str,
    content_digest: str,
    expression_language: str,
) -> str:
    return leaf_hash(
        "fi.base_source_set.selected_use",
        {
            "role": str(role),
            "work_id": work_id,
            "revision_id": revision_id,
            "content_digest": content_digest,
            "expression_language": expression_language,
            "policy": FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def make_selected_base_source_use(
    *,
    role: BaseSourceRole,
    work_id: str,
    revision_id: str,
    content_digest: str,
    expression_language: str = "fi",
) -> FinlandSelectedBaseSourceUse:
    return FinlandSelectedBaseSourceUse(
        role=role,
        work_id=work_id,
        revision_id=revision_id,
        content_digest=content_digest,
        expression_language=expression_language,
        selected_use_root=selected_base_source_use_root(
            role=role,
            work_id=work_id,
            revision_id=revision_id,
            content_digest=content_digest,
            expression_language=expression_language,
        ),
    )


def base_source_set_request_root(
    *,
    profile_id: str,
    tip_pin: str,
    work_id: str,
    claimed_scope: BaseSourceSetClaimedScope,
    source_horizon: BaseSourceHorizon,
    declared_roles: tuple[BaseSourceRole, ...],
    declared_compartments: tuple[BaseCompartmentKind, ...],
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
    later_amendment_digests: tuple[str, ...],
    unresolved_owned_digest: str | None = None,
    unresolved_owned_revision_id: str | None = None,
) -> str:
    binding_leaves = [
        leaf_hash(
            "fi.base_source_set.read_binding",
            {
                "role": str(binding.role),
                "expected_digest": binding.expected_digest,
                "observed_digest": binding.observed_digest,
                "abridged_gap_marker_present": binding.abridged_gap_marker_present,
                "pairing_group": binding.pairing_group,
            },
        )
        for binding in read_bindings
    ]
    payload: dict[str, object] = {
        "profile_id": profile_id,
        "tip_pin": tip_pin,
        "work_id": work_id,
        "claimed_scope": str(claimed_scope),
        "source_horizon": str(source_horizon),
        "declared_roles": [str(role) for role in declared_roles],
        "declared_compartments": [str(kind) for kind in declared_compartments],
        "selected_uses_root": set_root(
            "fi.base_source_set.request.uses",
            (use.selected_use_root for use in selected_uses),
        ),
        "read_bindings_root": set_root(
            "fi.base_source_set.request.reads",
            binding_leaves,
        ),
        "later_amendment_digests_root": set_root(
            "fi.base_source_set.request.later_amendments",
            (
                leaf_hash(
                    "fi.base_source_set.later_amendment_digest",
                    {"digest": digest},
                )
                for digest in later_amendment_digests
            ),
        ),
    }
    if unresolved_owned_digest is not None or unresolved_owned_revision_id is not None:
        # Omitted when absent so an existing selected-use request root stays put.
        payload["unresolved_owned_digest"] = unresolved_owned_digest
        payload["unresolved_owned_revision_id"] = unresolved_owned_revision_id
    return leaf_hash("fi.base_source_set.request", payload)


def make_base_source_set_request(
    *,
    work_id: str,
    tip_pin: str,
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
    claimed_scope: BaseSourceSetClaimedScope = BaseSourceSetClaimedScope.FULL_WORK,
    source_horizon: BaseSourceHorizon = BaseSourceHorizon.ORIGINAL_ENACTMENT,
    declared_roles: tuple[BaseSourceRole, ...] = DEFAULT_DECLARED_BASE_SOURCE_ROLES,
    declared_compartments: tuple[
        BaseCompartmentKind, ...
    ] = DEFAULT_DECLARED_BASE_COMPARTMENTS,
    later_amendment_digests: tuple[str, ...] = (),
    profile_id: str = FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
    unresolved_owned_digest: str | None = None,
    unresolved_owned_revision_id: str | None = None,
) -> FinlandBaseSourceSetRequest:
    request_root = base_source_set_request_root(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=work_id,
        claimed_scope=claimed_scope,
        source_horizon=source_horizon,
        declared_roles=declared_roles,
        declared_compartments=declared_compartments,
        selected_uses=selected_uses,
        read_bindings=read_bindings,
        later_amendment_digests=later_amendment_digests,
        unresolved_owned_digest=unresolved_owned_digest,
        unresolved_owned_revision_id=unresolved_owned_revision_id,
    )
    return FinlandBaseSourceSetRequest(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=work_id,
        claimed_scope=claimed_scope,
        source_horizon=source_horizon,
        declared_roles=declared_roles,
        declared_compartments=declared_compartments,
        selected_uses=selected_uses,
        read_bindings=read_bindings,
        later_amendment_digests=later_amendment_digests,
        request_root=request_root,
        unresolved_owned_digest=unresolved_owned_digest,
        unresolved_owned_revision_id=unresolved_owned_revision_id,
    )
