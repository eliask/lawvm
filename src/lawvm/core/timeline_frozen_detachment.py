"""Explicit ownership reconstruction for the frozen timeline serving graph.

The frozen-product boundary serves a carrier graph and commits a projection of
that same graph.  This module reconstructs every reachable non-scalar carrier
owned by a :class:`ProvisionVersion`; it does not use generic copy machinery
and it does not change ordinary compilation's pre-finish sharing model.
"""

from collections.abc import Mapping
from enum import Enum

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    ParameterUpdateSpec,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
)
from lawvm.core.parse_witness import ParseWitness, ResolutionWitness
from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.scope_confidence import ScopeConfidence, UnregisteredScopeConfidence
from lawvm.substrate.canonical_json import JsonValue


def _detach_timeline_frozen_json_value(value: JsonValue) -> JsonValue:
    """Reconstruct one admitted frozen JSON/container value recursively."""

    if value is None or type(value) in {str, int, float, bool}:
        return value
    if isinstance(value, Enum):
        return value
    if type(value) is FrozenDict:
        return _detach_timeline_frozen_mapping(value)
    if type(value) is dict:
        return _detach_timeline_frozen_mapping(value)
    if type(value) is tuple:
        return tuple(
            _detach_timeline_frozen_json_value(item) for item in value
        )
    if type(value) is list:
        return [
            _detach_timeline_frozen_json_value(item) for item in value
        ]
    if type(value) is frozenset:
        return frozenset(
            _detach_timeline_frozen_json_value(item) for item in value
        )
    if type(value) is set:
        return {
            _detach_timeline_frozen_json_value(item) for item in value
        }
    raise TypeError(
        "frozen timeline JSON ownership does not admit "
        f"{type(value).__name__}"
    )


def _detach_timeline_frozen_mapping(
    values: Mapping[str, JsonValue],
) -> dict[str, JsonValue]:
    """Return fresh mapping/container storage for one frozen detail mapping."""

    detached: dict[str, JsonValue] = {}
    for key, value in values.items():
        if type(key) is not str:
            raise TypeError("frozen timeline mappings require exact string keys")
        detached[key] = _detach_timeline_frozen_json_value(value)
    return detached


def _detach_timeline_frozen_address(address: LegalAddress) -> LegalAddress:
    if type(address) is not LegalAddress:
        raise TypeError("frozen timeline addresses must be exact LegalAddress values")
    return LegalAddress(
        path=tuple((kind, label) for kind, label in address.path),
        special=address.special,
        ordinals=tuple((index, ordinal) for index, ordinal in address.ordinals),
        root=address.root,
    )


def _detach_timeline_frozen_ir_node(node: IRNode) -> IRNode:
    if type(node) is not IRNode:
        raise TypeError("frozen timeline content must contain exact IRNode values")
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=_detach_timeline_frozen_mapping(node.attrs),
        children=tuple(
            _detach_timeline_frozen_ir_node(child) for child in node.children
        ),
    )


def _detach_timeline_frozen_scope_predicate(
    predicate: ScopePredicate,
) -> ScopePredicate:
    if type(predicate) is not ScopePredicate:
        raise TypeError(
            "frozen timeline applicability must contain exact ScopePredicate values"
        )
    return ScopePredicate(
        dimension=predicate.dimension,
        includes=frozenset(value for value in predicate.includes),
    )


def _detach_timeline_frozen_text_selector(
    selector: TextSelector,
) -> TextSelector:
    if type(selector) is not TextSelector:
        raise TypeError("frozen timeline text selectors must be exact")
    return TextSelector(
        match_text=selector.match_text,
        occurrence=selector.occurrence,
        end_occurrence=selector.end_occurrence,
        end_match_text=selector.end_match_text,
        occurrence_mode=selector.occurrence_mode,
        selection=selector.selection,
    )


def _detach_timeline_frozen_text_patch(
    patch: TextPatchSpec,
) -> TextPatchSpec:
    if type(patch) is not TextPatchSpec:
        raise TypeError("frozen timeline text patches must be exact")
    return TextPatchSpec(
        kind=patch.kind,
        selector=_detach_timeline_frozen_text_selector(patch.selector),
        replacement=patch.replacement,
    )


def _detach_timeline_frozen_text_split(
    split: TextSplitSpec,
) -> TextSplitSpec:
    if type(split) is not TextSplitSpec:
        raise TypeError("frozen timeline text splits must be exact")
    return TextSplitSpec(
        prefix_selector=_detach_timeline_frozen_text_selector(
            split.prefix_selector
        ),
        children=tuple(
            TextSplitChildSpec(
                kind=child.kind,
                label=child.label,
                end_selector=(
                    _detach_timeline_frozen_text_selector(child.end_selector)
                    if child.end_selector is not None
                    else None
                ),
            )
            for child in split.children
        ),
        source_rule_id=split.source_rule_id,
    )


def _detach_timeline_frozen_target_version_dependency(
    dependency: TargetVersionDependency,
) -> TargetVersionDependency:
    if type(dependency) is not TargetVersionDependency:
        raise TypeError("frozen timeline target-version dependencies must be exact")
    span_start, span_end = dependency.source_span
    return TargetVersionDependency(
        source_statute_id=dependency.source_statute_id,
        target=_detach_timeline_frozen_address(dependency.target),
        rule_id=dependency.rule_id,
        source_span=(span_start, span_end),
    )


def _detach_timeline_frozen_operation_derivation(
    derivation: OperationOccurrenceDerivation,
) -> OperationOccurrenceDerivation:
    if type(derivation) is not OperationOccurrenceDerivation:
        raise TypeError("frozen timeline operation derivations must be exact")
    return OperationOccurrenceDerivation(
        rule_id=derivation.rule_id,
        parent_effect_id=derivation.parent_effect_id,
        parent_action=derivation.parent_action,
        parent_target=_detach_timeline_frozen_address(
            derivation.parent_target
        ),
    )


def _detach_timeline_frozen_operation_source(
    source: OperationSource,
) -> OperationSource:
    if type(source) is not OperationSource:
        raise TypeError("frozen timeline sources must be exact OperationSource values")
    source_anchor = source.source_anchor
    return OperationSource(
        statute_id=source.statute_id,
        title=source.title,
        enacted=source.enacted,
        effective=source.effective,
        expires=source.expires,
        expires_original=source.expires_original,
        expiry_chain=tuple(
            ExpiryOverride(
                source_statute_id=override.source_statute_id,
                source_title=override.source_title,
                enacted=override.enacted,
                effective=override.effective,
                new_expires=override.new_expires,
                section_labels=frozenset(
                    label for label in override.section_labels
                ),
            )
            for override in source.expiry_chain
        ),
        raw_text=source.raw_text,
        source_anchor=(
            SourceAnchor(
                source_artifact_id=source_anchor.source_artifact_id,
                byte_offset=source_anchor.byte_offset,
                byte_len=source_anchor.byte_len,
                quote_hash=source_anchor.quote_hash,
            )
            if source_anchor is not None
            else None
        ),
        corrected_by=source.corrected_by,
        commencement_source=source.commencement_source,
        commencement_title=source.commencement_title,
        authority_layer=source.authority_layer,
        legal_status=source.legal_status,
        branch_id=source.branch_id,
        scenario_id=source.scenario_id,
        expected_apply_count=source.expected_apply_count,
    )


def _detach_timeline_frozen_parse_witness(
    witness: ParseWitness | None,
) -> ParseWitness | None:
    if witness is None:
        return None
    if type(witness) is not ParseWitness:
        raise TypeError("frozen timeline parse witnesses must be exact")
    source_span: tuple[int, int] | None = None
    if witness.source_span is not None:
        source_start, source_end = witness.source_span
        source_span = (source_start, source_end)
    resolution = witness.resolution
    detached_resolution: ResolutionWitness | None = None
    if resolution is not None:
        if type(resolution) is not ResolutionWitness:
            raise TypeError("frozen timeline resolution witnesses must be exact")
        antecedent_span: tuple[int, int] | None = None
        if resolution.antecedent_span is not None:
            antecedent_start, antecedent_end = resolution.antecedent_span
            antecedent_span = (antecedent_start, antecedent_end)
        detached_resolution = ResolutionWitness(
            resolver_rule_id=resolution.resolver_rule_id,
            antecedent_span=antecedent_span,
            context=(
                _detach_timeline_frozen_mapping(resolution.context)
                if resolution.context is not None
                else None
            ),
        )
    return ParseWitness(
        rule_id=witness.rule_id,
        source_span=source_span,
        resolution=detached_resolution,
    )


def _detach_timeline_frozen_parameter_update(
    update: ParameterUpdateSpec,
) -> ParameterUpdateSpec:
    if type(update) is not ParameterUpdateSpec:
        raise TypeError("frozen timeline parameter updates must be exact")
    return ParameterUpdateSpec(
        rule_id=update.rule_id,
        kind=update.kind,
        before_value=update.before_value,
        after_value=update.after_value,
        source_clause_digest=update.source_clause_digest,
    )


def _detach_timeline_frozen_range_migration(
    migration: RangeMigrationSpec,
) -> RangeMigrationSpec:
    if type(migration) is not RangeMigrationSpec:
        raise TypeError("frozen timeline range migrations must be exact")
    return RangeMigrationSpec(
        steps=tuple(
            RangeMigrationStep(
                source=_detach_timeline_frozen_address(step.source),
                destination=_detach_timeline_frozen_address(
                    step.destination
                ),
            )
            for step in migration.steps
        ),
        rule_id=migration.rule_id,
    )


def _detach_timeline_frozen_execution_authorization(
    authorization: ExecutionAuthorization | None,
) -> ExecutionAuthorization | None:
    if authorization is None:
        return None
    if type(authorization) is not ExecutionAuthorization:
        raise TypeError("frozen timeline execution authorizations must be exact")
    return ExecutionAuthorization(
        assessment_verdict=authorization.assessment_verdict,
        authorization_status=authorization.authorization_status,
        authorization_rule_id=authorization.authorization_rule_id,
        owner_phase=authorization.owner_phase,
        strict_disposition=authorization.strict_disposition,
        quirks_disposition=authorization.quirks_disposition,
        validator_status=authorization.validator_status,
        required_proofs=tuple(
            proof for proof in authorization.required_proofs
        ),
        safe_default=authorization.safe_default,
        forbidden_shortcuts=tuple(
            shortcut for shortcut in authorization.forbidden_shortcuts
        ),
        detail=_detach_timeline_frozen_mapping(authorization.detail),
    )


def _detach_timeline_frozen_scope_confidence(
    scope_confidence: ScopeConfidence | None,
) -> ScopeConfidence | None:
    if scope_confidence is None:
        return None
    if ScopeConfidence not in type(scope_confidence).__mro__:
        raise UnregisteredScopeConfidence(scope_confidence)
    detached = scope_confidence.detached_scope_confidence()
    if type(detached) is not type(scope_confidence):
        raise TypeError(
            "frozen timeline scope-confidence detachment must preserve exact type"
        )
    if detached is scope_confidence:
        raise TypeError(
            "frozen timeline scope-confidence detachment must return fresh ownership"
        )
    return detached


def _detach_timeline_frozen_legal_operation(
    operation: LegalOperation,
) -> LegalOperation:
    if type(operation) is not LegalOperation:
        raise TypeError("frozen timeline sealed operations must be exact")
    return LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=_detach_timeline_frozen_address(operation.target),
        payload=(
            _detach_timeline_frozen_ir_node(operation.payload)
            if operation.payload is not None
            else None
        ),
        anchor=(
            _detach_timeline_frozen_address(operation.anchor)
            if operation.anchor is not None
            else None
        ),
        destination=(
            _detach_timeline_frozen_address(operation.destination)
            if operation.destination is not None
            else None
        ),
        source=(
            _detach_timeline_frozen_operation_source(operation.source)
            if operation.source is not None
            else None
        ),
        applicability=tuple(
            _detach_timeline_frozen_scope_predicate(predicate)
            for predicate in operation.applicability
        ),
        provenance_tags=tuple(tag for tag in operation.provenance_tags),
        text_patch=(
            _detach_timeline_frozen_text_patch(operation.text_patch)
            if operation.text_patch is not None
            else None
        ),
        group_id=operation.group_id,
        witness_rule_id=operation.witness_rule_id,
        parse_witness=_detach_timeline_frozen_parse_witness(
            operation.parse_witness
        ),
        scope_confidence=_detach_timeline_frozen_scope_confidence(
            operation.scope_confidence
        ),
        move_destination=(
            _detach_timeline_frozen_address(operation.move_destination)
            if operation.move_destination is not None
            else None
        ),
        raw_text=operation.raw_text,
        execution_authorization=(
            _detach_timeline_frozen_execution_authorization(
                operation.execution_authorization
            )
        ),
        target_version_dependency=(
            _detach_timeline_frozen_target_version_dependency(
                operation.target_version_dependency
            )
            if operation.target_version_dependency is not None
            else None
        ),
        producer_occurrence_derivation=(
            _detach_timeline_frozen_operation_derivation(
                operation.producer_occurrence_derivation
            )
            if operation.producer_occurrence_derivation is not None
            else None
        ),
        text_split=(
            _detach_timeline_frozen_text_split(operation.text_split)
            if operation.text_split is not None
            else None
        ),
        parameter_update=(
            _detach_timeline_frozen_parameter_update(
                operation.parameter_update
            )
            if operation.parameter_update is not None
            else None
        ),
        insert_order=operation.insert_order,
        range_migration=(
            _detach_timeline_frozen_range_migration(
                operation.range_migration
            )
            if operation.range_migration is not None
            else None
        ),
        snapshot_ownership=operation.snapshot_ownership,
    )


def _detach_timeline_frozen_write_origin(
    origin: ProvisionWriteOrigin,
) -> ProvisionWriteOrigin:
    if type(origin) is not ProvisionWriteOrigin:
        raise TypeError("frozen timeline replay origins must be exact")
    original_target = _detach_timeline_frozen_address(origin.original_target)
    landed_target = _detach_timeline_frozen_address(origin.landed_target)
    declared_destination = (
        _detach_timeline_frozen_address(origin.declared_destination)
        if origin.declared_destination is not None
        else None
    )
    if origin._seal is None:
        return ProvisionWriteOrigin(
            op_id=origin.op_id,
            action=origin.action,
            original_target=original_target,
            landed_target=landed_target,
            declared_destination=declared_destination,
            resolved_effective=origin.resolved_effective,
        )
    detached_operation = _detach_timeline_frozen_legal_operation(
        origin._seal.operation
    )
    return ProvisionWriteOrigin._from_compilation(
        detached_operation,
        landed_target,
        original_target=original_target,
        declared_destination=declared_destination,
        resolved_effective=origin.resolved_effective,
        compile_context_root=origin.compile_context_root(),
        accepted_operation_root=origin.accepted_operation_root(),
    )


def detach_timeline_frozen_provision_version(
    version: ProvisionVersion,
) -> ProvisionVersion:
    """Reconstruct the complete carrier graph reachable from one version."""

    if type(version) is not ProvisionVersion:
        raise TypeError("frozen timeline versions must be exact ProvisionVersion values")
    origin = version.replay_origin
    if origin is None:
        detached_origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None = (
            None
        )
    elif type(origin) is ProvisionWriteOrigin:
        detached_origin = _detach_timeline_frozen_write_origin(origin)
    elif type(origin) is CommittedContributionWriteOrigin:
        # Reconstruct from fields so post-construction carrier drift cannot
        # change served provenance while roots still agree.  The tagged
        # frozen projection owns the codec shape; detachment rebuilds the
        # exact origin species rather than returning the caller's object.
        detached_origin = CommittedContributionWriteOrigin(
            compiled_occurrence_root=origin.compiled_occurrence_root,
            plan_value_root=origin.plan_value_root,
            plan_member_ref=origin.plan_member_ref,
            checked_transition_outcome_root=origin.checked_transition_outcome_root,
            affecting_work_id=origin.affecting_work_id,
            affected_work_id=origin.affected_work_id,
            resolved_target_path=origin.resolved_target_path,
            transition_instant=origin.transition_instant,
            state_revision=origin.state_revision,
            contribution_producer_root=origin.contribution_producer_root,
        )
        if detached_origin.origin_root != origin.origin_root:
            raise ValueError(
                "detached committed-contribution origin root does not recompute"
            )
    else:
        raise TypeError(
            "frozen timeline replay origins must be exactly "
            "ProvisionWriteOrigin, CommittedContributionWriteOrigin, or None"
        )
    return ProvisionVersion(
        effective=version.effective,
        enacted=version.enacted,
        expires=version.expires,
        variant_kind=version.variant_kind,
        content=(
            _detach_timeline_frozen_ir_node(version.content)
            if version.content is not None
            else None
        ),
        source=(
            _detach_timeline_frozen_operation_source(version.source)
            if version.source is not None
            else None
        ),
        operation_sequence=version.operation_sequence,
        applicability=tuple(
            _detach_timeline_frozen_scope_predicate(predicate)
            for predicate in version.applicability
        ),
        content_hash=version.content_hash,
        replay_origin=detached_origin,
        snapshot_ownership=version.snapshot_ownership,
    )
