"""Polish target references and exact core-address resolution."""

from dataclasses import dataclass, replace
from enum import StrEnum
from collections.abc import Iterable

from lawvm.core import tree_ops
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.poland.amendment_ast import PLTargetKind, PLTargetRef
from lawvm.poland.structural_source import POLAND_FLATTENED_ANNEX_ATTR
from lawvm.core.semantic_types import StructuralAction

POLAND_TARGET_RESOLUTION_SCHEMA = "lawvm.poland.target_resolution.v1"
_POSITION_INSERT_RULE_ID = "POLAND.AST.INSERT_POSITION"
_POSITION_PART_CONTEXT_RULE_ID = "POLAND.TARGET.POSITION_PART_CONTEXT"
_POSITION_PART_CONTEXT_AMBIGUOUS_RULE_ID = "POLAND.TARGET.POSITION_PART_CONTEXT_AMBIGUOUS"
_UNSERVED_ADDRESS_RULE_ID = "POLAND.TARGET.ADDRESS_SCOPE_UNSERVED"
_UNSERVED_ADDRESS_REASON = "the Polish body projection cannot resolve the stated root, ordinal or facet"


class PLTargetDisposition(StrEnum):
    RESOLVED = "resolved"
    ABSENT = "target_absent"
    AMBIGUOUS = "target_ambiguous"
    INVALID = "target_invalid"


class PLTargetBindingDisposition(StrEnum):
    """Outcome for one operation-address binding component."""

    EXACT = "exact"
    RECOVERED = "recovered"
    DEFERRED = "deferred"
    ABSENT = "absent"
    AMBIGUOUS = "ambiguous"


class PLTargetBindingComponent(StrEnum):
    """Address component owned by the Polish target-binding phase."""

    TARGET = "target"
    TARGET_PARENT = "target_parent"
    ANCHOR = "anchor"
    DESTINATION = "destination"


@dataclass(frozen=True, slots=True)
class PLTargetBindingFinding:
    """Evidence for one target/anchor/destination binding decision.

    The carrier is deliberately non-authorizing.  A recovered address is
    admitted to the next phase only because this typed validator proved a
    unique full IR path; an ambiguous or absent path remains visible and the
    original operation is retained for the replay residual.
    """

    op_id: str
    component: PLTargetBindingComponent
    disposition: PLTargetBindingDisposition
    rule_id: str
    original: LegalAddress
    selected: LegalAddress | None
    candidates: tuple[LegalAddress, ...]
    reason: str
    blocking: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.op_id.strip() or not self.rule_id.strip():
            raise ValueError("PLTargetBindingFinding requires op_id and rule_id")
        if not isinstance(self.component, PLTargetBindingComponent):
            raise TypeError("PLTargetBindingFinding.component must be typed")
        if not isinstance(self.disposition, PLTargetBindingDisposition):
            raise TypeError("PLTargetBindingFinding.disposition must be typed")
        if not isinstance(self.original, LegalAddress):
            raise TypeError("PLTargetBindingFinding.original must be LegalAddress")
        if self.selected is not None and not isinstance(self.selected, LegalAddress):
            raise TypeError("PLTargetBindingFinding.selected must be LegalAddress or None")
        candidates = tuple(self.candidates)
        if any(not isinstance(candidate, LegalAddress) for candidate in candidates):
            raise TypeError("PLTargetBindingFinding.candidates must be LegalAddress values")
        object.__setattr__(self, "candidates", candidates)
        if not self.reason.strip():
            raise ValueError("PLTargetBindingFinding.reason must be non-empty")
        if self.replay_authorized:
            raise ValueError("Polish target binding is evidence-only")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.target_binding_finding.v1",
            "op_id": self.op_id,
            "component": self.component.value,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "original": str(self.original),
            "selected": str(self.selected) if self.selected is not None else None,
            "candidates": [str(candidate) for candidate in self.candidates],
            "reason": self.reason,
            "blocking": self.blocking,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTargetBindingResult:
    """Bound operation stream plus complete target-binding evidence."""

    operations: tuple[LegalOperation, ...]
    findings: tuple[PLTargetBindingFinding, ...]
    residuals: tuple[PLTargetBindingFinding, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        operations = tuple(self.operations)
        findings = tuple(self.findings)
        residuals = tuple(self.residuals)
        if any(not isinstance(operation, LegalOperation) for operation in operations):
            raise TypeError("PLTargetBindingResult.operations must be LegalOperation values")
        if any(not isinstance(finding, PLTargetBindingFinding) for finding in findings):
            raise TypeError("PLTargetBindingResult.findings must be PLTargetBindingFinding values")
        if any(not isinstance(finding, PLTargetBindingFinding) for finding in residuals):
            raise TypeError("PLTargetBindingResult.residuals must be PLTargetBindingFinding values")
        object.__setattr__(self, "operations", operations)
        object.__setattr__(self, "findings", findings)
        object.__setattr__(self, "residuals", residuals)
        if self.replay_authorized:
            raise ValueError("Polish target binding cannot authorize replay")


class PLTargetResolutionError(ValueError):
    """Invalid AST target shape; absence in a live tree is a typed result."""


_TARGET_TO_CORE_KIND: dict[PLTargetKind, str] = {
    PLTargetKind.BOOK: "hcontainer",
    PLTargetKind.TITLE: "hcontainer",
    PLTargetKind.DIVISION: "division",
    PLTargetKind.CHAPTER: "chapter",
    PLTargetKind.SUBCHAPTER: "subdivision",
    PLTargetKind.ARTICLE: "section",
    PLTargetKind.SECTION: "section",
    PLTargetKind.PARAGRAPH: "subsection",
    PLTargetKind.POINT: "item",
    PLTargetKind.SUBPOINT: "subparagraph",
    PLTargetKind.LETTER: "subparagraph",
    # In the ELI structural witness used by the v1 position lane, ``poz. N``
    # is represented as a labelled subsection.  The frontend keeps the
    # Polish source kind distinct while lowering to that witnessed core kind.
    PLTargetKind.POSITION: "subsection",
    PLTargetKind.DASH: "block",
    PLTargetKind.DOUBLE_DASH: "block",
    PLTargetKind.ANNEX: "appendix",
}


def poland_target_address(target: PLTargetRef, *, root: str | None = None) -> LegalAddress:
    """Convert an explicit Polish AST target into a core address."""

    if not isinstance(target, PLTargetRef):
        raise PLTargetResolutionError("poland_target_address requires PLTargetRef")
    path: list[tuple[str, str]] = []
    for component in target.chain():
        kind = _TARGET_TO_CORE_KIND.get(component.kind)
        if kind is None:
            raise PLTargetResolutionError(
                f"no core address mapping for Polish target kind {component.kind.value!r}"
            )
        path.append((kind, component.label))
    return LegalAddress(path=tuple(path), root=root)


@dataclass(frozen=True, slots=True)
class PLTargetResolution:
    """Evidence-bearing exact resolution against one immutable IR state."""

    target: PLTargetRef
    address: LegalAddress
    disposition: PLTargetDisposition
    node: IRNode | None
    rule_id: str
    replay_authorized: bool = False
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("PLTargetResolution.address must be LegalAddress")
        if self.node is not None and not isinstance(self.node, IRNode):
            raise TypeError("PLTargetResolution.node must be IRNode or None")
        if self.replay_authorized:
            raise ValueError("Polish target resolution is evidence-only")


def resolve_poland_target(
    state: IRNode,
    target: PLTargetRef,
    *,
    root: str | None = None,
) -> PLTargetResolution:
    """Resolve exactly once; no broadening or live-unique fallback is attempted."""

    if not isinstance(state, IRNode):
        raise TypeError("resolve_poland_target state must be IRNode")
    address = poland_target_address(target, root=root)
    if not _body_address(address):
        return PLTargetResolution(
            target=target, address=address, disposition=PLTargetDisposition.INVALID, node=None,
            rule_id=_UNSERVED_ADDRESS_RULE_ID, reason=_UNSERVED_ADDRESS_REASON,
        )
    node = tree_ops.resolve(state, address.path)
    if node is None:
        return PLTargetResolution(
            target=target,
            address=address,
            disposition=PLTargetDisposition.ABSENT,
            node=None,
            rule_id="POLAND.TARGET.EXACT_ABSENT",
            reason="declared Polish target path is not present in the live IR",
        )
    return PLTargetResolution(
        target=target,
        address=address,
        disposition=PLTargetDisposition.RESOLVED,
        node=node,
        rule_id="POLAND.TARGET.EXACT_RESOLUTION",
        reason="declared Polish target resolved by exact kind/label path",
    )


def _address_step_matches(actual: tuple[str, str], requested: tuple[str, str]) -> bool:
    """Match one core path step using the same label normalization as resolve."""

    return actual[0] == requested[0] and tree_ops.normalized_label_key(actual[1]) == tree_ops.normalized_label_key(requested[1])


def _body_address(address: LegalAddress | None) -> bool:
    return address is None or (address.root is None and not address.ordinals and address.special is None)


def _unserved_operation_addresses(
    operation: LegalOperation,
) -> tuple[tuple[PLTargetBindingComponent, LegalAddress], ...]:
    components = (
        (PLTargetBindingComponent.TARGET, operation.target),
        (PLTargetBindingComponent.ANCHOR, operation.anchor),
        (PLTargetBindingComponent.DESTINATION, operation.destination),
    )
    return tuple((component, address) for component, address in components if address is not None and not _body_address(address))


def _walk_address_paths(
    state: IRNode,
) -> Iterable[tuple[tuple[tuple[str, str], ...], IRNode]]:
    """Yield every intrinsic body path without inventing a positional identity."""

    def visit(
        node: IRNode,
        prefix: tuple[tuple[str, str], ...],
    ) -> Iterable[tuple[tuple[tuple[str, str], ...], IRNode]]:
        for child in node.children:
            child_path = prefix + ((str(child.kind), child.label or ""),)
            yield child_path, child
            yield from visit(child, child_path)

    yield from visit(state, ())


def _suffix_candidates(state: IRNode, address: LegalAddress) -> tuple[LegalAddress, ...]:
    requested = address.path
    if not requested:
        return ()
    if len(requested) > 1 and any(
        _address_step_matches((str(child.kind), child.label or ""), requested[0])
        for child in state.children
    ):
        # An existing body-relative frame still governs an absent descendant.
        return ()
    candidates: list[LegalAddress] = []
    for full_path, _node in _walk_address_paths(state):
        if len(full_path) < len(requested):
            continue
        suffix = full_path[-len(requested) :]
        if all(
            _address_step_matches(actual, wanted)
            for actual, wanted in zip(suffix, requested, strict=True)
        ):
            candidates.append(LegalAddress(path=full_path))
    return tuple(candidates)


def _position_part_candidates(
    state: IRNode,
    operation: LegalOperation,
    address: LegalAddress,
) -> tuple[LegalAddress, ...]:
    """Find a typed position anchor in a flattened ELI annex part.

    The position clause names the unnumbered annex. The ELI projection
    retains the corresponding part on its immediate body children.
    """

    if (
        operation.action is not StructuralAction.INSERT
        or operation.witness_rule_id != _POSITION_INSERT_RULE_ID
        or address.path[:-1] != (("appendix", "załącznik"),)
        or address.path[-1][0] != "subsection"
    ):
        return ()
    requested_leaf = address.path[-1]
    matches = tuple(
        node for node in state.children
        if _address_step_matches((str(node.kind), node.label or ""), requested_leaf)
    )
    if not any(node.attrs.get(POLAND_FLATTENED_ANNEX_ATTR) for node in matches):
        return ()
    # The body projection must still distinguish this structural slot.
    return tuple(LegalAddress(path=((str(node.kind), node.label or ""),)) for node in matches)


def _binding_finding(
    operation: LegalOperation,
    *,
    component: PLTargetBindingComponent,
    disposition: PLTargetBindingDisposition,
    rule_id: str,
    original: LegalAddress,
    selected: LegalAddress | None,
    candidates: tuple[LegalAddress, ...] = (),
    reason: str,
    blocking: bool = False,
) -> PLTargetBindingFinding:
    return PLTargetBindingFinding(
        op_id=operation.op_id,
        component=component,
        disposition=disposition,
        rule_id=rule_id,
        original=original,
        selected=selected,
        candidates=candidates,
        reason=reason,
        blocking=blocking,
    )


def _bind_existing_address(
    state: IRNode,
    operation: LegalOperation,
    address: LegalAddress,
    *,
    component: PLTargetBindingComponent,
) -> tuple[LegalAddress, PLTargetBindingFinding, bool]:
    """Bind an address that is expected to name an existing node.

    The boolean says whether the finding is a blocking binding residual.  Exact
    resolution is intentionally first; suffix matching is a named recovery and
    is accepted only for one full-path candidate.
    """

    exact = tree_ops.resolve(state, address.path)
    if exact is not None:
        return (
            address,
            _binding_finding(
                operation,
                component=component,
                disposition=PLTargetBindingDisposition.EXACT,
                rule_id="POLAND.TARGET.EXACT_RESOLUTION",
                original=address,
                selected=address,
                reason="declared address resolved by exact kind/label path",
            ),
            False,
        )
    candidates = _suffix_candidates(state, address)
    if len(candidates) == 1:
        selected = candidates[0]
        return (
            selected,
            _binding_finding(
                operation,
                component=component,
                disposition=PLTargetBindingDisposition.RECOVERED,
                rule_id="POLAND.TARGET.LIVE_UNIQUE_CONTEXT",
                original=address,
                selected=selected,
                candidates=candidates,
                reason=(
                    "declared Polish target chain was absent as a root-relative path "
                    "but matched exactly one full live IR path"
                ),
            ),
            False,
        )
    if len(candidates) > 1:
        finding = _binding_finding(
            operation,
            component=component,
            disposition=PLTargetBindingDisposition.AMBIGUOUS,
            rule_id="POLAND.TARGET.LIVE_CONTEXT_AMBIGUOUS",
            original=address,
            selected=None,
            candidates=candidates,
            reason=(
                "declared Polish target chain matches multiple full live IR paths; "
                "no candidate is selected"
            ),
            blocking=True,
        )
        return address, finding, True
    position_candidates = (
        _position_part_candidates(state, operation, address)
        if component is PLTargetBindingComponent.ANCHOR else ()
    )
    if len(position_candidates) == 1:
        selected = position_candidates[0]
        return (
            selected,
            _binding_finding(
                operation,
                component=component,
                disposition=PLTargetBindingDisposition.RECOVERED,
                rule_id=_POSITION_PART_CONTEXT_RULE_ID,
                original=address,
                selected=selected,
                candidates=position_candidates,
                reason=(
                    "position insertion anchor matched one immediate member of the named ELI annex"
                ),
            ),
            False,
        )
    if len(position_candidates) > 1:
        finding = _binding_finding(
            operation,
            component=component,
            disposition=PLTargetBindingDisposition.AMBIGUOUS,
            rule_id=_POSITION_PART_CONTEXT_AMBIGUOUS_RULE_ID,
            original=address,
            selected=None,
            candidates=position_candidates,
            reason=(
                "typed position insertion anchor matches multiple root-level "
                "subsections in the flattened ELI projection"
            ),
            blocking=True,
        )
        return address, finding, True
    finding = _binding_finding(
        operation,
        component=component,
        disposition=PLTargetBindingDisposition.ABSENT,
        rule_id="POLAND.TARGET.EXACT_ABSENT",
        original=address,
        selected=None,
        reason="declared address and its contextual suffix are absent from the live IR",
        blocking=True,
    )
    return address, finding, True


def _bind_insert_slot(
    state: IRNode,
    operation: LegalOperation,
    target: LegalAddress,
    *,
    anchor: LegalAddress | None,
    findings: list[PLTargetBindingFinding],
    residuals: list[PLTargetBindingFinding],
) -> tuple[LegalAddress, LegalAddress | None]:
    """Bind an insertion's existing context while preserving its vacant slot."""

    anchor_context_available = False
    if anchor is not None:
        bound_anchor, anchor_finding, anchor_residual = _bind_existing_address(
            state,
            operation,
            anchor,
            component=PLTargetBindingComponent.ANCHOR,
        )
        findings.append(anchor_finding)
        if anchor_residual:
            residuals.append(anchor_finding)
        else:
            anchor = bound_anchor
            anchor_context_available = True

    # An occupied exact slot must remain occupied; replay owns that rejection.
    if (target.parent() is not None or anchor is None) and tree_ops.resolve(state, target.path) is not None:
        finding = _binding_finding(
            operation,
            component=PLTargetBindingComponent.TARGET,
            disposition=PLTargetBindingDisposition.EXACT,
            rule_id="POLAND.TARGET.EXACT_RESOLUTION",
            original=target,
            selected=target,
            reason="insert target is already occupied at the declared path",
        )
        findings.append(finding)
    elif target.parent() is not None:
        parent = target.parent()
        if parent is None:
            raise AssertionError("insert target parent disappeared")
        bound_parent, finding, is_residual = _bind_existing_address(
            state,
            operation,
            parent,
            component=PLTargetBindingComponent.TARGET_PARENT,
        )
        findings.append(finding)
        if is_residual:
            residuals.append(finding)
        else:
            target = LegalAddress(
                path=bound_parent.path + (target.path[-1],),
                special=target.special,
                root=target.root,
            )
            slot_finding = _binding_finding(
                operation,
                component=PLTargetBindingComponent.TARGET,
                disposition=(
                    PLTargetBindingDisposition.RECOVERED
                    if bound_parent.path != parent.path
                    else PLTargetBindingDisposition.DEFERRED
                ),
                rule_id=(
                    "POLAND.TARGET.LIVE_UNIQUE_CONTEXT"
                    if bound_parent.path != parent.path
                    else "POLAND.TARGET.INSERT_SLOT_PARENT_EXACT"
                ),
                original=operation.target,
                selected=target,
                candidates=(target,),
                reason=(
                    "insert slot retained under the uniquely bound parent context"
                    if bound_parent.path != parent.path
                    else "insert slot retains its declared parent context"
                ),
            )
            findings.append(slot_finding)
    elif anchor is not None and anchor_context_available:
        # ``po X dodaje się Y`` carries a preceding-sibling anchor.  Its parent
        # is the insertion context; bind that anchor before deriving the vacant
        # target slot, never from the raw clause text.
        anchor_parent = anchor.parent()
        parent_path = anchor_parent.path if anchor_parent is not None else ()
        target = LegalAddress(
            path=parent_path + (target.path[-1],),
            special=target.special,
            root=target.root,
        )
        slot_finding = _binding_finding(
            operation,
            component=PLTargetBindingComponent.TARGET,
            disposition=(
                PLTargetBindingDisposition.RECOVERED
                if target.path != operation.target.path
                else PLTargetBindingDisposition.DEFERRED
            ),
            rule_id=(
                "POLAND.TARGET.LIVE_UNIQUE_CONTEXT"
                if target.path != operation.target.path
                else "POLAND.TARGET.INSERT_SLOT_ANCHOR_EXACT"
            ),
            original=operation.target,
            selected=target,
            candidates=(target,),
            reason="insert slot retained under the bound preceding-sibling context",
        )
        findings.append(slot_finding)
    elif anchor is not None:
        slot_finding = _binding_finding(
            operation,
            component=PLTargetBindingComponent.TARGET,
            disposition=PLTargetBindingDisposition.DEFERRED,
            rule_id="POLAND.TARGET.INSERT_SLOT_CONTEXT_BLOCKED",
            original=target,
            selected=None,
            reason="insert slot remains unbound because its preceding anchor was unresolved",
            blocking=True,
        )
        findings.append(slot_finding)
        residuals.append(slot_finding)
    else:
        findings.append(
            _binding_finding(
                operation,
                component=PLTargetBindingComponent.TARGET,
                disposition=PLTargetBindingDisposition.DEFERRED,
                rule_id="POLAND.TARGET.INSERT_SLOT_DEFERRED",
                original=target,
                selected=target,
                reason="vacant root-level insert slot has no existing context to bind",
            )
        )
    return target, anchor


def _bind_vacant_address(
    state: IRNode,
    operation: LegalOperation,
    address: LegalAddress,
    *,
    component: PLTargetBindingComponent,
) -> tuple[LegalAddress, PLTargetBindingFinding, bool]:
    """Bind only the existing parent context of a vacant address.

    RENUMBER destinations (like INSERT targets) are expected to be absent.  A
    missing destination is therefore not an ``EXACT_ABSENT`` residual; only a
    missing or ambiguous parent context blocks the operation.
    """

    if tree_ops.resolve(state, address.path) is not None:
        return (
            address,
            _binding_finding(
                operation,
                component=component,
                disposition=PLTargetBindingDisposition.EXACT,
                rule_id="POLAND.TARGET.VACANT_SLOT_OCCUPIED",
                original=address,
                selected=address,
                reason="vacant address is already occupied; replay owns the rejection",
            ),
            False,
        )
    parent = address.parent()
    if parent is None:
        return (
            address,
            _binding_finding(
                operation,
                component=component,
                disposition=PLTargetBindingDisposition.DEFERRED,
                rule_id="POLAND.TARGET.VACANT_ROOT_SLOT",
                original=address,
                selected=address,
                reason="root-level vacant address has no existing parent context to bind",
            ),
            False,
        )
    bound_parent, finding, is_residual = _bind_existing_address(
        state,
        operation,
        parent,
        component=component,
    )
    if is_residual:
        return address, finding, True
    bound_address = LegalAddress(
        path=bound_parent.path + (address.path[-1],),
        special=address.special,
        root=address.root,
    )
    return (
        bound_address,
        _binding_finding(
            operation,
            component=component,
            disposition=(
                PLTargetBindingDisposition.RECOVERED
                if bound_parent.path != parent.path
                else PLTargetBindingDisposition.DEFERRED
            ),
            rule_id=(
                "POLAND.TARGET.LIVE_UNIQUE_CONTEXT"
                if bound_parent.path != parent.path
                else "POLAND.TARGET.VACANT_PARENT_EXACT"
            ),
            original=address,
            selected=bound_address,
            candidates=(bound_address,),
            reason="vacant address retains its label under the bound parent context",
        ),
        False,
    )


def bind_poland_operation_targets(
    state: IRNode,
    operations: tuple[LegalOperation, ...] | list[LegalOperation],
) -> PLTargetBindingResult:
    """Bind explicit operation addresses to the live IR before replay.

    Exact paths remain byte-for-byte unchanged.  A missing path is recovered
    only when its complete ``(kind, label)`` chain is a unique suffix of one
    full live path.  Ambiguous and absent paths retain the original operation
    and a typed residual; no replay phase is asked to reinterpret them.
    """

    if not isinstance(state, IRNode):
        raise TypeError("bind_poland_operation_targets state must be IRNode")
    bound_operations: list[LegalOperation] = []
    findings: list[PLTargetBindingFinding] = []
    residuals: list[PLTargetBindingFinding] = []
    for operation in operations:
        if not isinstance(operation, LegalOperation):
            raise TypeError("bind_poland_operation_targets requires LegalOperation values")
        unserved = _unserved_operation_addresses(operation)
        if unserved:
            for component, address in unserved:
                finding = _binding_finding(
                    operation, component=component, disposition=PLTargetBindingDisposition.ABSENT,
                    rule_id=_UNSERVED_ADDRESS_RULE_ID, original=address, selected=None,
                    reason=_UNSERVED_ADDRESS_REASON, blocking=True,
                )
                findings.append(finding)
                residuals.append(finding)
            bound_operations.append(operation)
            continue
        target = operation.target
        anchor = operation.anchor
        destination = operation.destination
        if operation.action is StructuralAction.INSERT:
            target, anchor = _bind_insert_slot(
                state,
                operation,
                target,
                anchor=anchor,
                findings=findings,
                residuals=residuals,
            )
        else:
            target, finding, is_residual = _bind_existing_address(
                state,
                operation,
                target,
                component=PLTargetBindingComponent.TARGET,
            )
            findings.append(finding)
            if is_residual:
                residuals.append(finding)

        if operation.anchor is not None and operation.action is not StructuralAction.INSERT:
            anchor, finding, is_residual = _bind_existing_address(
                state,
                operation,
                operation.anchor,
                component=PLTargetBindingComponent.ANCHOR,
            )
            findings.append(finding)
            if is_residual:
                residuals.append(finding)

        if operation.destination is not None:
            destination_source = operation.destination
            target_parent = target.parent()
            if (
                operation.action is StructuralAction.RENUMBER
                and destination_source.parent() is None
                and target_parent is not None
            ):
                # ``_destination_address`` is source-owned same-parent
                # renumbering.  When the target itself gained a unique live
                # context, carry that proven parent to the vacant destination
                # slot; do not treat the destination label as an existing node.
                destination = LegalAddress(
                    path=target_parent.path + (destination_source.path[-1],),
                    special=destination_source.special,
                    root=destination_source.root,
                )
                finding = _binding_finding(
                    operation,
                    component=PLTargetBindingComponent.DESTINATION,
                    disposition=PLTargetBindingDisposition.RECOVERED,
                    rule_id="POLAND.TARGET.RENUMBER_DESTINATION_FROM_BOUND_TARGET",
                    original=destination_source,
                    selected=destination,
                    candidates=(destination,),
                    reason=(
                        "renumber destination retains the source-owned same-parent "
                        "relation after unique target-context binding"
                    ),
                )
                is_residual = False
            else:
                destination, finding, is_residual = _bind_vacant_address(
                    state,
                    operation,
                    destination_source,
                    component=PLTargetBindingComponent.DESTINATION,
                )
            findings.append(finding)
            if is_residual:
                residuals.append(finding)

        bound_operations.append(
            replace(
                operation,
                target=target,
                anchor=anchor,
                destination=destination,
            )
        )
    return PLTargetBindingResult(
        operations=tuple(bound_operations),
        findings=tuple(findings),
        residuals=tuple(residuals),
    )


__all__ = [
    "PLTargetBindingComponent",
    "PLTargetBindingDisposition",
    "PLTargetBindingFinding",
    "PLTargetBindingResult",
    "PLTargetDisposition",
    "PLTargetResolution",
    "PLTargetResolutionError",
    "POLAND_TARGET_RESOLUTION_SCHEMA",
    "poland_target_address",
    "bind_poland_operation_targets",
    "resolve_poland_target",
]
