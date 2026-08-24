"""Constructive reference semantics for closed exact whole-node REPLACE.

Trust cut (deliberately different from ``exact_node_replace_check``):

* Generative: derive expected postconditions from ``(operation, before)``
  alone, then match the produced after/receipt/footprint/identity witnesses.
* No ``leaf_hash`` / operation_root / receipt_root recomputation — root
  integrity is the production checker's job, not this reference algebra.
* Closed-region footprint algebra: every declared and observed path must lie
  in the subject cone (subject path or a descendant).  The production checker
  only requires observed ⊆ declared via prefix coverage and that the subject
  appears in declared — it permits over-declared sibling footprints.

This module must not import production apply/replay/tree_ops mutation paths,
FI adapters, or sealing code.
"""

from lawvm.core.exact_node_replace_check.carriers import (
    AddressPath,
    ExactNodeReplaceTransition,
)
from lawvm.core.exact_node_replace_translation.carriers import (
    ClosedReplaceReferenceExpectation,
    ReferenceHolds,
    ReferenceMatchResult,
    ReferenceReject,
)


def _path_in_subject_cone(path: AddressPath, subject: AddressPath) -> bool:
    return len(path) >= len(subject) and path[: len(subject)] == subject


def derive_closed_replace_reference_expectation(
    transition: ExactNodeReplaceTransition,
) -> ClosedReplaceReferenceExpectation | ReferenceReject:
    """Derive constructive Applied postconditions from operation + before only."""

    if type(transition) is not ExactNodeReplaceTransition:
        return ReferenceReject(
            residual_kind="invalid_input",
            detail="transition must be exactly ExactNodeReplaceTransition",
        )

    operation = transition.operation
    before = transition.before

    if before.subject_path != operation.subject_path:
        return ReferenceReject(
            residual_kind="subject_binding",
            detail="before snapshot subject_path does not bind the closed operation",
        )
    if before.subject_root is None:
        return ReferenceReject(
            residual_kind="subject_absent",
            detail="exact REPLACE requires the subject to exist in before-state",
        )
    if before.subject_root == operation.payload_root:
        return ReferenceReject(
            residual_kind="noop_payload",
            detail="closed REPLACE payload root must differ from before subject root",
        )

    return ClosedReplaceReferenceExpectation(
        subject_path=operation.subject_path,
        required_after_subject_root=operation.payload_root,
        before_subject_root=before.subject_root,
    )


def match_transition_to_closed_replace_reference(
    transition: ExactNodeReplaceTransition,
) -> ReferenceMatchResult:
    """Match one produced transition against the constructive reference cut."""

    if type(transition) is not ExactNodeReplaceTransition:
        return ReferenceReject(
            residual_kind="invalid_input",
            detail="transition must be exactly ExactNodeReplaceTransition",
        )

    derived = derive_closed_replace_reference_expectation(transition)
    if type(derived) is not ClosedReplaceReferenceExpectation:
        if type(derived) is ReferenceReject:
            return derived
        return ReferenceReject(
            residual_kind="invalid_input",
            detail="reference expectation derivation returned an unexpected residual",
        )
    expectation: ClosedReplaceReferenceExpectation = derived

    operation = transition.operation
    before = transition.before
    after = transition.after
    receipt = transition.receipt
    footprint = transition.footprint
    identity_effects = transition.identity_effects
    subject = expectation.subject_path

    if after.subject_path != subject:
        return ReferenceReject(
            residual_kind="subject_binding",
            detail="after snapshot subject_path does not bind the closed operation",
        )
    if after.subject_root is None:
        return ReferenceReject(
            residual_kind="payload_binding",
            detail="after-state subject root is absent after REPLACE",
        )
    if after.subject_root != expectation.required_after_subject_root:
        return ReferenceReject(
            residual_kind="payload_binding",
            detail=(
                "after-state subject root does not equal the closed REPLACE "
                "payload root"
            ),
        )
    if before.state_root == after.state_root:
        return ReferenceReject(
            residual_kind="state_unchanged",
            detail="applied REPLACE cannot claim an unchanged state root",
        )
    if before.subject_root == after.subject_root:
        return ReferenceReject(
            residual_kind="subject_unchanged",
            detail="applied REPLACE cannot claim an unchanged subject root",
        )

    if not footprint.population_complete:
        return ReferenceReject(
            residual_kind="incomplete_population",
            detail="changed-path population is marked incomplete",
        )
    if not footprint.declared_paths or not footprint.observed_paths:
        return ReferenceReject(
            residual_kind="incomplete_population",
            detail="declared or observed footprint population is empty",
        )

    # Closed-region algebra (different from production prefix-of-declared):
    # both declared and observed populations must lie inside the subject cone.
    overdeclared = tuple(
        path
        for path in footprint.declared_paths
        if not _path_in_subject_cone(path, subject)
    )
    if overdeclared:
        return ReferenceReject(
            residual_kind="overdeclared_footprint",
            detail=(
                "declared footprint escapes the closed REPLACE subject cone "
                f"({len(overdeclared)} path(s))"
            ),
        )
    escaped = tuple(
        path
        for path in footprint.observed_paths
        if not _path_in_subject_cone(path, subject)
    )
    if escaped:
        return ReferenceReject(
            residual_kind="escaped_observation",
            detail=(
                "observed changed paths escape the closed REPLACE subject cone "
                f"({len(escaped)} path(s))"
            ),
        )
    if subject not in footprint.observed_paths and not any(
        len(path) > len(subject) for path in footprint.observed_paths
    ):
        return ReferenceReject(
            residual_kind="missing_subject_observation",
            detail="observed footprint omits the closed REPLACE subject cone",
        )

    if receipt.operation_id != operation.operation_id:
        return ReferenceReject(
            residual_kind="receipt_binding",
            detail="receipt operation_id is not bound to the closed operation",
        )
    observed_set = set(footprint.observed_paths)
    receipt_set = set(receipt.changed_paths)
    if observed_set != receipt_set:
        return ReferenceReject(
            residual_kind="receipt_population",
            detail="receipt changed-path population disagrees with observation",
        )

    declared_keys = frozenset(
        (item.path, item.identity_token) for item in identity_effects.declared
    )
    observed_keys = frozenset(
        (item.path, item.identity_token) for item in identity_effects.observed
    )
    if declared_keys != observed_keys:
        return ReferenceReject(
            residual_kind="identity_effects",
            detail="declared and observed identity/address effects disagree",
        )
    if not any(path == subject for path, _token in declared_keys):
        return ReferenceReject(
            residual_kind="identity_effects",
            detail="identity effects omit the closed REPLACE subject path",
        )

    return ReferenceHolds()
