"""Lower the Polish AST into canonical ``LegalOperation`` carriers.

Lowering performs only typed conversions.  It does not resolve a target against
live state and does not invent a missing payload; those remain explicit
residuals for the replay phase.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Optional

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.poland.amendment_ast import (
    PLAmendmentInstruction,
    PLCompoundMember,
    PLCompoundOperation,
    PLAmendmentProgram,
    PLInstructionKind,
    PLSourceSpan,
    PLTargetListMember,
)
from lawvm.poland.payloads import (
    PLPayloadDisposition,
    PLPayloadResult,
    build_poland_payload,
)
from lawvm.poland.target_resolution import (
    PLTargetResolutionError,
    poland_target_address,
)


POLAND_AMENDATORY_SCHEMA = "lawvm.poland.amendatory.v1"


class PLLoweringDisposition(StrEnum):
    LOWERED = "lowered"
    PARTIAL = "partially_lowered"
    RESIDUAL = "lowering_residual"


@dataclass(frozen=True, slots=True)
class PLLoweringContext:
    """Source-owned facts required to mint one canonical operation."""

    source_work_id: str
    target_work_id: str
    enacted_date: str = ""
    effective_date: str = ""
    source_artifact_id: str = ""
    source_bytes: bytes = b""
    title: str = ""
    group_id: str = ""

    def __post_init__(self) -> None:
        if not self.source_work_id.strip():
            raise ValueError("PLLoweringContext.source_work_id must be non-empty")
        if not self.target_work_id.strip():
            raise ValueError("PLLoweringContext.target_work_id must be non-empty")
        if not isinstance(self.source_bytes, bytes):
            raise TypeError("PLLoweringContext.source_bytes must be bytes")


@dataclass(frozen=True, slots=True)
class PLLoweringFinding:
    rule_id: str
    reason: str
    source_text: str
    source_span: Optional[PLSourceSpan]
    blocking: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.rule_id.strip() or not self.reason.strip():
            raise ValueError("PLLoweringFinding requires rule_id and reason")
        if self.replay_authorized:
            raise ValueError("lowering findings cannot authorize replay")


@dataclass(frozen=True, slots=True)
class PLLoweringResult:
    disposition: PLLoweringDisposition
    operation: Optional[LegalOperation] = None
    operations: tuple[LegalOperation, ...] = ()
    findings: tuple[PLLoweringFinding, ...] = ()
    residuals: tuple[PLLoweringFinding, ...] = ()
    payload_result: Optional[PLPayloadResult] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "findings", tuple(self.findings))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        operations = tuple(self.operations)
        if self.operation is not None:
            if operations:
                raise ValueError("lowering result cannot duplicate operation and operations")
            operations = (self.operation,)
        object.__setattr__(self, "operations", operations)
        if self.disposition is PLLoweringDisposition.LOWERED and not operations:
            raise ValueError("lowered result requires at least one LegalOperation")
        if self.disposition is PLLoweringDisposition.PARTIAL and (not operations or not self.residuals):
            raise ValueError("partially lowered result requires operations and residuals")
        if self.disposition is PLLoweringDisposition.RESIDUAL and operations:
            raise ValueError("residual result must not carry LegalOperations")
        if self.disposition is PLLoweringDisposition.RESIDUAL and not self.residuals:
            raise ValueError("residual result requires at least one residual finding")


@dataclass(frozen=True, slots=True)
class PLLoweredProgram:
    operations: tuple[LegalOperation, ...]
    residuals: tuple[PLLoweringFinding, ...]
    findings: tuple[PLLoweringFinding, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "operations", tuple(self.operations))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "findings", tuple(self.findings))


def _target_citation_findings(
    instruction: PLAmendmentInstruction,
) -> tuple[PLLoweringFinding, ...]:
    """Report parser-owned citation boundaries without re-reading source text."""

    return tuple(
        PLLoweringFinding(
            rule_id=boundary.rule_id,
            reason=boundary.reason,
            source_text=instruction.source_text,
            source_span=boundary.source_span,
            blocking=False,
        )
        for boundary in instruction.target_citation_boundaries
    )


def _residual(
    instruction: PLAmendmentInstruction,
    *,
    rule_id: str,
    reason: str,
    blocking: bool = False,
) -> PLLoweringResult:
    finding = PLLoweringFinding(
        rule_id=rule_id,
        reason=f"{reason}; source={instruction.source_text[:400]!r}",
        source_text=instruction.source_text,
        source_span=instruction.source_span,
        blocking=blocking,
    )
    return PLLoweringResult(
        disposition=PLLoweringDisposition.RESIDUAL,
        operation=None,
        findings=(finding,),
        residuals=(finding,),
    )


def _text_patch(
    instruction: PLAmendmentInstruction,
) -> tuple[TextPatchSpec, IRNode | None] | None:
    old = instruction.old_text
    new = instruction.new_text
    if instruction.rule_id == "POLAND.AST.TEXT_INSERT_AT_END_EXACT":
        if new is None:
            return None
        payload = IRNode(
            kind=IRNodeKind.CONTENT,
            text=new.text,
            attrs={
                "lawvm_poland_terminal_insert": True,
                "lawvm_poland_replay_authorized": False,
            },
        )
        return (
            TextPatchSpec(
                kind=TextPatchKindEnum.APPEND,
                selector=TextSelector(match_text="TEXT_END", occurrence=0),
                # The source's ``wyrazy``/``zdanie`` operand is quoted
                # without a leading separator.  Keep that payload exact and
                # make the terminal word-boundary policy explicit at the
                # typed lowering seam.
                replacement=" " + new.text,
            ),
            payload,
        )
    if instruction.rule_id == "POLAND.AST.TEXT_INSERT_AFTER_PUNCTUATION":
        if new is None:
            return None
        payload = IRNode(
            kind=IRNodeKind.CONTENT,
            text=new.text,
            attrs={
                "lawvm_poland_punctuation_insert": True,
                "lawvm_poland_replay_authorized": False,
            },
        )
        return (
            TextPatchSpec(
                kind=TextPatchKindEnum.APPEND,
                selector=TextSelector(match_text="TEXT_END", occurrence=0),
                replacement=" " + new.text,
            ),
            payload,
        )
    if old is None:
        return None
    selector = TextSelector(match_text=old.text, occurrence_mode="First")
    if instruction.kind is PLInstructionKind.DELETE_TEXT:
        return TextPatchSpec(kind=TextPatchKindEnum.DELETE, selector=selector), None
    if new is None:
        return None
    replacement = new.text
    if instruction.kind is PLInstructionKind.INSERT_TEXT:
        # The exact-word insertion recognizer owns the source construction
        # ``po wyrazach ... dodaje się wyrazy ...``.  Its typed operation is
        # an insertion *after* a word sequence, so the inserted words need the
        # word-boundary separator that the quoted payload deliberately omits.
        # Keep the quote payload source-faithful and make the separator policy
        # explicit here; do not re-scan the source clause during lowering.
        separator = (
            " "
            if instruction.rule_id
            in {
                "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS",
                "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS_COMPOUND",
            }
            else ""
        )
        replacement = old.text + separator + new.text
    patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=selector,
        replacement=replacement,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new.text,
        attrs={
            "lawvm_poland_old_text": old.text,
            "lawvm_poland_replay_authorized": False,
        },
    )
    return patch, payload


def _destination_address(target: LegalAddress, destination_label: str) -> LegalAddress:
    parent = target.parent()
    if parent is None:
        return LegalAddress(path=((target.leaf_kind(), destination_label),), root=target.root)
    return LegalAddress(
        path=parent.path + ((target.leaf_kind(), destination_label),),
        root=target.root,
    )


def _compound_member_instruction(
    instruction: PLAmendmentInstruction,
    member: PLCompoundMember,
    *,
    index: int,
) -> PLAmendmentInstruction:
    """Elaborate one validated compound member into the ordinary unit family."""

    return PLAmendmentInstruction(
        instruction_id=member.member_id,
        kind=PLInstructionKind.REPLACE_UNIT,
        target=member.target,
        source_work_id=instruction.source_work_id,
        target_work_id=instruction.target_work_id,
        source_text=member.source_text,
        source_span=member.source_span,
        rule_id=f"{instruction.rule_id}.MEMBER",
        scope_confidence=instruction.scope_confidence,
        payload=member.payload,
        group_id=instruction.group_id or instruction.instruction_id,
        notes=(f"compound_group={instruction.instruction_id}", f"compound_index={index}"),
    )


def _compound_operation_instruction(
    instruction: PLAmendmentInstruction,
    operation: PLCompoundOperation,
    *,
    index: int,
) -> PLAmendmentInstruction:
    """Project one validated sequence step into the ordinary instruction waist."""

    return PLAmendmentInstruction(
        instruction_id=operation.operation_id,
        kind=operation.kind,
        target=operation.target,
        source_work_id=instruction.source_work_id,
        target_work_id=instruction.target_work_id,
        source_text=operation.source_text,
        source_span=operation.source_span,
        rule_id=operation.rule_id,
        scope_confidence=operation.scope_confidence or instruction.scope_confidence,
        anchor=operation.anchor,
        payload=operation.payload,
        old_text=operation.old_text,
        new_text=operation.new_text,
        destination=operation.destination,
        group_id=instruction.group_id or instruction.instruction_id,
        notes=(
            f"compound_group={instruction.instruction_id}",
            f"compound_index={index}",
        ),
    )


def _repeal_list_member_instruction(
    instruction: PLAmendmentInstruction,
    target_member: PLTargetListMember,
    *,
    index: int,
) -> PLAmendmentInstruction:
    """Project one validated repeal-list target into the singular waist."""

    return PLAmendmentInstruction(
        instruction_id=target_member.member_id,
        kind=PLInstructionKind.REPEAL_UNIT,
        target=target_member.target,
        source_work_id=instruction.source_work_id,
        target_work_id=instruction.target_work_id,
        source_text=instruction.source_text,
        source_span=target_member.source_span or instruction.source_span,
        rule_id=f"{instruction.rule_id}.MEMBER",
        scope_confidence=instruction.scope_confidence,
        group_id=instruction.group_id or instruction.instruction_id,
        notes=(
            f"repeal_list_group={instruction.instruction_id}",
            f"repeal_list_index={index}",
            f"repeal_list_member_source={target_member.source_text}",
        ),
    )


def _lower_compound_instruction(
    instruction: PLAmendmentInstruction,
    context: PLLoweringContext,
    *,
    sequence: int,
) -> PLLoweringResult:
    if not instruction.members:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.COMPOUND_MEMBERS_MISSING",
            reason="replace_range instruction has no typed members",
            blocking=True,
        )
    operations: list[LegalOperation] = []
    findings: list[PLLoweringFinding] = list(_target_citation_findings(instruction))
    residuals: list[PLLoweringFinding] = []
    for index, member in enumerate(instruction.members):
        result = lower_poland_instruction(
            _compound_member_instruction(instruction, member, index=index),
            context,
            sequence=sequence + index,
        )
        operations.extend(result.operations)
        findings.extend(result.findings)
        residuals.extend(result.residuals)
    if residuals and operations:
        disposition = PLLoweringDisposition.PARTIAL
    elif residuals:
        disposition = PLLoweringDisposition.RESIDUAL
    else:
        disposition = PLLoweringDisposition.LOWERED
    return PLLoweringResult(
        disposition=disposition,
        operations=tuple(operations),
        findings=tuple(findings),
        residuals=tuple(residuals),
    )


def _lower_compound_sequence(
    instruction: PLAmendmentInstruction,
    context: PLLoweringContext,
    *,
    sequence: int,
) -> PLLoweringResult:
    """Lower an explicitly ordered source sequence without reinterpreting it."""

    if not instruction.compound_operations:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.COMPOUND_OPERATIONS_MISSING",
            reason="compound_sequence instruction has no typed operations",
            blocking=True,
        )
    operations: list[LegalOperation] = []
    findings: list[PLLoweringFinding] = list(_target_citation_findings(instruction))
    residuals: list[PLLoweringFinding] = []
    for index, compound_operation in enumerate(instruction.compound_operations):
        result = lower_poland_instruction(
            _compound_operation_instruction(
                instruction,
                compound_operation,
                index=index,
            ),
            context,
            sequence=sequence + index,
        )
        operations.extend(result.operations)
        findings.extend(result.findings)
        residuals.extend(result.residuals)
    if residuals and operations:
        disposition = PLLoweringDisposition.PARTIAL
    elif residuals:
        disposition = PLLoweringDisposition.RESIDUAL
    else:
        disposition = PLLoweringDisposition.LOWERED
    return PLLoweringResult(
        disposition=disposition,
        operations=tuple(operations),
        findings=tuple(findings),
        residuals=tuple(residuals),
    )


def _lower_repeal_list_instruction(
    instruction: PLAmendmentInstruction,
    context: PLLoweringContext,
    *,
    sequence: int,
) -> PLLoweringResult:
    """Lower a source-complete repeal list without re-reading Polish text."""

    if not instruction.target_members:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.REPEAL_TARGET_LIST_MISSING",
            reason="repeal_list instruction has no typed target members",
            blocking=True,
        )
    operations: list[LegalOperation] = []
    findings: list[PLLoweringFinding] = list(_target_citation_findings(instruction))
    residuals: list[PLLoweringFinding] = []
    for index, target_member in enumerate(instruction.target_members):
        result = lower_poland_instruction(
            _repeal_list_member_instruction(instruction, target_member, index=index),
            context,
            sequence=sequence + index,
        )
        operations.extend(result.operations)
        findings.extend(result.findings)
        residuals.extend(result.residuals)
    if residuals and operations:
        disposition = PLLoweringDisposition.PARTIAL
    elif residuals:
        disposition = PLLoweringDisposition.RESIDUAL
    else:
        disposition = PLLoweringDisposition.LOWERED
    return PLLoweringResult(
        disposition=disposition,
        operations=tuple(operations),
        findings=tuple(findings),
        residuals=tuple(residuals),
    )


def lower_poland_instruction(
    instruction: PLAmendmentInstruction,
    context: PLLoweringContext,
    *,
    sequence: int,
) -> PLLoweringResult:
    """Lower one instruction; unsupported families remain typed residuals."""

    if instruction.source_work_id != context.source_work_id:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.SOURCE_WORK_MISMATCH",
            reason="instruction source identity differs from lowering context",
            blocking=True,
        )
    if instruction.kind is PLInstructionKind.REPLACE_RANGE:
        return _lower_compound_instruction(instruction, context, sequence=sequence)
    if instruction.kind is PLInstructionKind.COMPOUND_SEQUENCE:
        return _lower_compound_sequence(instruction, context, sequence=sequence)
    if instruction.kind is PLInstructionKind.REPEAL_LIST:
        return _lower_repeal_list_instruction(instruction, context, sequence=sequence)
    if instruction.target is None:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.TARGET_MISSING",
            reason="instruction has no explicit target carrier",
            blocking=True,
        )
    try:
        target = poland_target_address(instruction.target)
        anchor = (
            poland_target_address(instruction.anchor)
            if instruction.anchor is not None
            else None
        )
    except PLTargetResolutionError as exc:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.TARGET_MAPPING",
            reason=str(exc),
            blocking=True,
        )

    action: StructuralAction
    payload: Optional[IRNode] = None
    text_patch: Optional[TextPatchSpec] = None
    text_patch_specs: tuple[tuple[TextPatchSpec, IRNode | None], ...] = ()
    destination: Optional[LegalAddress] = None
    payload_result: Optional[PLPayloadResult] = None

    if instruction.kind in {PLInstructionKind.REPLACE_UNIT, PLInstructionKind.INSERT_UNIT}:
        if instruction.payload is None:
            return _residual(
                instruction,
                rule_id="POLAND.LOWER.PAYLOAD_MISSING",
                reason="structural instruction has no typed payload",
                blocking=True,
            )
        payload_result = build_poland_payload(
            instruction.target,
            instruction.payload,
            source_work_id=context.source_work_id,
            instruction_rule_id=instruction.rule_id,
        )
        if payload_result.disposition is not PLPayloadDisposition.BUILT:
            return PLLoweringResult(
                disposition=PLLoweringDisposition.RESIDUAL,
                operation=None,
                findings=(
                    PLLoweringFinding(
                        rule_id="POLAND.LOWER.PAYLOAD_RESIDUAL",
                        reason="payload builder did not admit a replay payload",
                        source_text=instruction.source_text,
                        source_span=instruction.source_span,
                        blocking=True,
                    ),
                ),
                residuals=(
                    PLLoweringFinding(
                        rule_id="POLAND.LOWER.PAYLOAD_RESIDUAL",
                        reason="payload builder did not admit a replay payload",
                        source_text=instruction.source_text,
                        source_span=instruction.source_span,
                        blocking=True,
                    ),
                ),
                payload_result=payload_result,
            )
        payload = payload_result.payload
        action = (
            StructuralAction.REPLACE
            if instruction.kind is PLInstructionKind.REPLACE_UNIT
            else StructuralAction.INSERT
        )
    elif instruction.kind is PLInstructionKind.REPEAL_UNIT:
        action = StructuralAction.REPEAL
    elif instruction.kind in {
        PLInstructionKind.REPLACE_TEXT,
        PLInstructionKind.INSERT_TEXT,
        PLInstructionKind.DELETE_TEXT,
    }:
        if instruction.text_edits:
            text_patch_specs = tuple(
                (
                    TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=TextSelector(
                            match_text=edit.old_text.text,
                            occurrence_mode="First",
                        ),
                    ),
                    None,
                )
                for edit in instruction.text_edits
            )
            text_patch, payload = text_patch_specs[0]
            action = StructuralAction.TEXT_PATCH
            # The source parser owns the complete edit list; do not fall back
            # to the singular raw-text carrier when any member is missing.
            if instruction.kind is not PLInstructionKind.DELETE_TEXT:
                return _residual(
                    instruction,
                    rule_id="POLAND.LOWER.TEXT_EDIT_LIST_KIND",
                    reason="typed text edit list is only admitted for DELETE_TEXT",
                    blocking=True,
                )
        else:
            patch_and_payload = _text_patch(instruction)
            if patch_and_payload is None:
                return _residual(
                    instruction,
                    rule_id="POLAND.LOWER.TEXT_PAYLOAD_MISSING",
                    reason="text instruction lacks exact old/new text carriers",
                    blocking=True,
                )
            text_patch, payload = patch_and_payload
            action = StructuralAction.TEXT_PATCH
    elif instruction.kind is PLInstructionKind.RENUMBER_UNIT:
        if instruction.destination is None:
            return _residual(
                instruction,
                rule_id="POLAND.LOWER.RENUMBER_DESTINATION_MISSING",
                reason="renumber instruction lacks a typed destination",
                blocking=True,
            )
        try:
            # A same-level renumber carries only the destination label in the
            # ordinary AST.  The source-owned compound content split carries
            # an explicit nested destination parent; preserve that typed path
            # instead of collapsing it to the source level.
            destination = (
                poland_target_address(instruction.destination)
                if instruction.destination.parent is not None
                else _destination_address(target, instruction.destination.label)
            )
        except (TypeError, ValueError) as exc:
            return _residual(
                instruction,
                rule_id="POLAND.LOWER.RENUMBER_DESTINATION_INVALID",
                reason=str(exc),
                blocking=True,
            )
        action = StructuralAction.RENUMBER
    else:
        return _residual(
            instruction,
            rule_id="POLAND.LOWER.UNSUPPORTED_FAMILY",
            reason=f"instruction family {instruction.kind.value!r} is not admitted in v1",
        )

    raw_source = context.source_bytes
    artifact_id = context.source_artifact_id or context.source_work_id
    source_anchor = (
        compute_source_anchor(
            source_artifact_id=artifact_id,
            raw_bytes=raw_source,
            clause_text=instruction.source_text,
        )
        if raw_source
        else None
    )
    findings: list[PLLoweringFinding] = list(_target_citation_findings(instruction))
    if raw_source and source_anchor is None:
        findings.append(
            PLLoweringFinding(
                rule_id="POLAND.LOWER.SOURCE_ANCHOR_UNAVAILABLE",
                reason="instruction text is absent or non-unique in the raw source bytes",
                source_text=instruction.source_text,
                source_span=instruction.source_span,
            )
        )
    source = OperationSource(
        statute_id=context.source_work_id,
        title=context.title,
        enacted=context.enacted_date,
        effective=context.effective_date,
        raw_text=instruction.source_text,
        source_anchor=source_anchor,
    )
    def _operation(
        patch: TextPatchSpec | None,
        operation_payload: IRNode | None,
        index: int,
    ) -> LegalOperation:
        return LegalOperation(
            op_id=(
                f"{instruction.instruction_id}:edit:{index}"
                if text_patch_specs
                else instruction.instruction_id
            ),
            sequence=sequence + index,
            action=action,
            target=target,
            payload=operation_payload,
            anchor=anchor,
            destination=destination,
            source=source,
            group_id=(
                instruction.instruction_id
                if text_patch_specs
                else instruction.group_id or context.group_id or None
            ),
            witness_rule_id=instruction.rule_id,
            parse_witness=ParseWitness(rule_id=instruction.rule_id),
            scope_confidence=instruction.scope_confidence,
            raw_text=instruction.source_text,
            text_patch=patch,
        )

    if text_patch_specs:
        return PLLoweringResult(
            disposition=PLLoweringDisposition.LOWERED,
            operations=tuple(
                _operation(patch, operation_payload, index)
                for index, (patch, operation_payload) in enumerate(text_patch_specs)
            ),
            findings=tuple(findings),
            payload_result=payload_result,
        )
    operation = _operation(text_patch, payload, 0)
    return PLLoweringResult(
        disposition=PLLoweringDisposition.LOWERED,
        operation=operation,
        findings=tuple(findings),
        payload_result=payload_result,
    )


def lower_poland_program(
    program: PLAmendmentProgram,
    context: PLLoweringContext,
) -> PLLoweredProgram:
    """Lower parsed changes in source order and conserve parser residuals."""

    operations: list[LegalOperation] = []
    residuals: list[PLLoweringFinding] = []
    findings: list[PLLoweringFinding] = []
    sequence = 0
    for instruction in program.changes:
        result = lower_poland_instruction(instruction, context, sequence=sequence)
        findings.extend(result.findings)
        operations.extend(result.operations)
        residuals.extend(result.residuals)
        sequence += max(1, len(result.operations))
    for parser_residual in program.residuals:
        residual = PLLoweringFinding(
            rule_id=parser_residual.rule_id,
            reason=parser_residual.reason,
            source_text=parser_residual.source_text,
            source_span=parser_residual.source_span,
        )
        residuals.append(residual)
        findings.append(residual)
    return PLLoweredProgram(
        operations=tuple(operations),
        residuals=tuple(residuals),
        findings=tuple(findings),
    )


__all__ = [
    "PLLoweringContext",
    "PLLoweringDisposition",
    "PLLoweringFinding",
    "PLLoweringResult",
    "PLLoweredProgram",
    "POLAND_AMENDATORY_SCHEMA",
    "lower_poland_instruction",
    "lower_poland_program",
]
