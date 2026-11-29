"""Typed Polish amendment-language AST.

The AST is deliberately a surface-to-semantic waist, not a replay kernel.  It
records what the Polish recognizer proved from one source clause and keeps an
explicit residual for everything it did not prove.  Lowering is a separate
phase; a parser result never authorizes a tree mutation by itself.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.scope_confidence import ScopeConfidence
from lawvm.substrate.canonical_json import JsonValue
from lawvm.poland.drafting_rules import PLDraftingPolicyId

POLAND_AMENDMENT_AST_SCHEMA = "lawvm.poland.amendment_ast.v1"


class PLTargetKind(StrEnum):
    """Explicit Polish structural address levels.

    The labels are source-language names.  They are not core ``LegalAddress``
    kinds and are converted only by the target-resolution phase.
    """

    BOOK = "book"
    TITLE = "title"
    DIVISION = "division"
    CHAPTER = "chapter"
    SUBCHAPTER = "subchapter"
    ARTICLE = "article"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    POINT = "point"
    SUBPOINT = "subpoint"
    LETTER = "letter"
    POSITION = "position"
    DASH = "dash"
    DOUBLE_DASH = "double_dash"
    ANNEX = "annex"


class PLInstructionKind(StrEnum):
    """Instruction families admitted by the first Polish lowering slice."""

    REPLACE_UNIT = "replace_unit"
    INSERT_UNIT = "insert_unit"
    REPEAL_UNIT = "repeal_unit"
    REPEAL_LIST = "repeal_list"
    REPLACE_TEXT = "replace_text"
    INSERT_TEXT = "insert_text"
    DELETE_TEXT = "delete_text"
    RENUMBER_UNIT = "renumber_unit"
    REPLACE_RANGE = "replace_range"
    COMPOUND_SEQUENCE = "compound_sequence"
    UNSUPPORTED = "unsupported"


class PLParserDisposition(StrEnum):
    """Terminal result for one source clause."""

    PARSED = "parsed"
    BENIGN = "benign_non_effect"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLSourceSpan:
    """A source-text span carried as evidence, never as replay authority."""

    start: int
    end: int
    unit: str = "char"

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise TypeError("PLSourceSpan offsets must be integers")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("PLSourceSpan must be a non-empty half-open span")
        if self.unit not in {"char", "byte"}:
            raise ValueError("PLSourceSpan.unit must be 'char' or 'byte'")

    def to_jsonable(self) -> dict[str, object]:
        return {"start": self.start, "end": self.end, "unit": self.unit}


@dataclass(frozen=True, slots=True)
class PLTargetRef:
    """One explicit target component, optionally nested below a parent."""

    kind: PLTargetKind
    label: str
    parent: PLTargetRef | None = None
    source_text: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.kind, PLTargetKind):
            raise TypeError("PLTargetRef.kind must be PLTargetKind")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("PLTargetRef.label must be a non-empty string")
        object.__setattr__(self, "label", self.label.strip())
        if self.parent is not None and not isinstance(self.parent, PLTargetRef):
            raise TypeError("PLTargetRef.parent must be PLTargetRef or None")

    def chain(self) -> tuple["PLTargetRef", ...]:
        """Return the outer-to-inner target chain."""

        if self.parent is None:
            return (self,)
        return (*self.parent.chain(), self)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "label": self.label,
            "parent": self.parent.to_jsonable() if self.parent is not None else None,
            "source_text": self.source_text,
        }


@dataclass(frozen=True, slots=True)
class PLScopeConfidence(ScopeConfidence):
    """Frontend-owned scope rung carried into the canonical operation."""

    rung_id: str
    reason: str = ""

    def __post_init__(self) -> None:
        if self.rung_id not in {
            "explicit_source",
            "explicit_source_with_context",
            "inferred_from_group",
            "inferred_from_payload",
            "inferred_from_live_unique",
            "fallback",
        }:
            raise ValueError(f"unsupported Polish scope-confidence rung: {self.rung_id!r}")

    def detached_scope_confidence(self) -> "PLScopeConfidence":  # pep649-forward-ref: concrete self type
        """Reconstruct the Polish witness for durable core capture."""

        return PLScopeConfidence(rung_id=self.rung_id, reason=self.reason)

    def custody_projection(self) -> JsonValue:
        """Exact value of every Polish-local field for custody commitment."""

        return {"rung_id": self.rung_id, "reason": self.reason}

    def to_jsonable(self) -> dict[str, object]:
        return {"rung_id": self.rung_id, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class PLTextPayload:
    """Quoted or structural replacement payload owned by the AST."""

    text: str
    source_span: PLSourceSpan | None = None
    normalized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("PLTextPayload.text must be a string")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "text": self.text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "normalized": self.normalized,
        }


@dataclass(frozen=True, slots=True)
class PLTextEdit:
    """One exact text edit in a source-enumerated edit family."""

    old_text: PLTextPayload
    new_text: PLTextPayload | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.old_text, PLTextPayload) or not self.old_text.text:
            raise ValueError("PLTextEdit.old_text must carry non-empty text")
        if self.new_text is not None and not isinstance(self.new_text, PLTextPayload):
            raise TypeError("PLTextEdit.new_text must be PLTextPayload or None")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.text_edit.v1",
            "old_text": self.old_text.to_jsonable(),
            "new_text": self.new_text.to_jsonable() if self.new_text is not None else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCompoundMember:
    """One source-enumerated member of a compound Polish instruction.

    The member keeps its own target, payload, and source span.  The enclosing
    instruction owns the grouping and action family; a later lowering phase may
    expand the members into canonical operations only after every member has
    been validated against the same source enumeration.
    """

    member_id: str
    target: PLTargetRef
    payload: PLTextPayload
    source_text: str
    source_span: PLSourceSpan | None = None

    def __post_init__(self) -> None:
        if not self.member_id.strip():
            raise ValueError("PLCompoundMember.member_id must be non-empty")
        if not isinstance(self.target, PLTargetRef):
            raise TypeError("PLCompoundMember.target must be PLTargetRef")
        if not isinstance(self.payload, PLTextPayload):
            raise TypeError("PLCompoundMember.payload must be PLTextPayload")
        if not self.source_text:
            raise ValueError("PLCompoundMember.source_text must be non-empty")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.compound_member.v1",
            "member_id": self.member_id,
            "target": self.target.to_jsonable(),
            "payload": self.payload.to_jsonable(),
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTargetListMember:
    """One source-enumerated target in a structural repeal list."""

    member_id: str
    target: PLTargetRef
    source_text: str
    source_span: PLSourceSpan | None = None

    def __post_init__(self) -> None:
        if not self.member_id.strip():
            raise ValueError("PLTargetListMember.member_id must be non-empty")
        if not isinstance(self.target, PLTargetRef):
            raise TypeError("PLTargetListMember.target must be PLTargetRef")
        if not self.source_text:
            raise ValueError("PLTargetListMember.source_text must be non-empty")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.target_list_member.v1",
            "member_id": self.member_id,
            "target": self.target.to_jsonable(),
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTargetCitationBoundary:
    """Typed source witness for a publication citation excluded from scope.

    Historical Polish formulae can put a publication citation between a
    target (for example ``Art. 9``) and the action verb.  The citation is
    evidence about the cited instrument, not a nested target.  The parser
    carries this boundary explicitly so later phases can report the
    normalization without re-scanning raw source text.
    """

    rule_id: str
    source_span: PLSourceSpan
    source_text: str
    excluded_target_tokens: tuple[str, ...]
    reason: str

    def __post_init__(self) -> None:
        if not self.rule_id.strip():
            raise ValueError("PLTargetCitationBoundary.rule_id is required")
        if not isinstance(self.source_span, PLSourceSpan):
            raise TypeError("PLTargetCitationBoundary.source_span must be PLSourceSpan")
        if not self.source_text:
            raise ValueError("PLTargetCitationBoundary.source_text is required")
        if not self.excluded_target_tokens:
            raise ValueError(
                "PLTargetCitationBoundary.excluded_target_tokens is required"
            )
        if not self.reason.strip():
            raise ValueError("PLTargetCitationBoundary.reason is required")
        object.__setattr__(
            self,
            "excluded_target_tokens",
            tuple(self.excluded_target_tokens),
        )
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.target_citation_boundary.v1",
            "rule_id": self.rule_id,
            "source_span": self.source_span.to_jsonable(),
            "source_text": self.source_text,
            "excluded_target_tokens": list(self.excluded_target_tokens),
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCompoundOperation:
    """One typed step in a source-owned multi-operation clause.

    This carrier is intentionally narrower than a general command language:
    v1 admits only the operation kinds that a recognizer has proved for the
    containing clause.  The enclosing instruction preserves source order and
    group identity; lowering expands the steps into ordinary canonical
    operations without re-reading the source text.
    """

    operation_id: str
    kind: PLInstructionKind
    target: PLTargetRef
    source_text: str
    rule_id: str
    source_span: PLSourceSpan | None = None
    scope_confidence: PLScopeConfidence | None = None
    anchor: PLTargetRef | None = None
    payload: PLTextPayload | None = None
    old_text: PLTextPayload | None = None
    new_text: PLTextPayload | None = None
    destination: PLTargetRef | None = None

    def __post_init__(self) -> None:
        if not self.operation_id.strip():
            raise ValueError("PLCompoundOperation.operation_id must be non-empty")
        if self.kind not in {
            PLInstructionKind.REPLACE_TEXT,
            PLInstructionKind.INSERT_TEXT,
            PLInstructionKind.INSERT_UNIT,
            PLInstructionKind.RENUMBER_UNIT,
        }:
            raise ValueError(
                "PLCompoundOperation.kind must be REPLACE_TEXT, INSERT_TEXT, INSERT_UNIT, "
                "or RENUMBER_UNIT"
            )
        if not isinstance(self.target, PLTargetRef):
            raise TypeError("PLCompoundOperation.target must be PLTargetRef")
        if not self.source_text:
            raise ValueError("PLCompoundOperation.source_text must be non-empty")
        if not self.rule_id.strip():
            raise ValueError("PLCompoundOperation.rule_id must be non-empty")
        if self.kind in {PLInstructionKind.REPLACE_TEXT, PLInstructionKind.INSERT_TEXT}:
            append_only = (
                self.kind is PLInstructionKind.INSERT_TEXT
                and self.rule_id == "POLAND.AST.TEXT_INSERT_AFTER_PUNCTUATION"
            )
            if self.new_text is None or (not append_only and self.old_text is None):
                raise ValueError("compound text edit requires typed old/new text")
            if append_only and self.old_text is not None:
                raise ValueError("punctuation text insertion cannot carry old text")
            if self.payload is not None or self.anchor is not None or self.destination is not None:
                raise ValueError(
                    "compound text replacement cannot carry payload/anchor/destination"
                )
        elif self.kind is PLInstructionKind.INSERT_UNIT:
            if self.payload is None:
                raise ValueError("compound insertion requires a typed payload")
            if self.old_text is not None or self.new_text is not None or self.destination is not None:
                raise ValueError(
                    "compound insertion cannot carry old/new text/destination"
                )
        else:
            if self.destination is None:
                raise ValueError("compound renumber requires a typed destination")
            if (
                self.payload is not None
                or self.anchor is not None
                or self.old_text is not None
                or self.new_text is not None
            ):
                raise ValueError(
                    "compound renumber cannot carry payload/anchor/old/new text"
                )
        if self.destination is not None and not isinstance(self.destination, PLTargetRef):
            raise TypeError("compound operation destination must be PLTargetRef or None")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.compound_operation.v1",
            "operation_id": self.operation_id,
            "kind": self.kind.value,
            "target": self.target.to_jsonable(),
            "source_text": self.source_text,
            "rule_id": self.rule_id,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "scope_confidence": (
                self.scope_confidence.to_jsonable()
                if self.scope_confidence is not None
                else None
            ),
            "anchor": self.anchor.to_jsonable() if self.anchor is not None else None,
            "payload": self.payload.to_jsonable() if self.payload is not None else None,
            "old_text": self.old_text.to_jsonable() if self.old_text is not None else None,
            "new_text": self.new_text.to_jsonable() if self.new_text is not None else None,
            "destination": (
                self.destination.to_jsonable() if self.destination is not None else None
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentInstruction:
    """One typed instruction extracted from one Polish source clause."""

    instruction_id: str
    kind: PLInstructionKind
    target: PLTargetRef | None
    source_work_id: str
    target_work_id: str
    source_text: str
    source_span: PLSourceSpan | None
    rule_id: str
    scope_confidence: PLScopeConfidence | None = None
    anchor: PLTargetRef | None = None
    payload: PLTextPayload | None = None
    old_text: PLTextPayload | None = None
    new_text: PLTextPayload | None = None
    text_edits: tuple[PLTextEdit, ...] = ()
    destination: PLTargetRef | None = None
    members: tuple[PLCompoundMember, ...] = ()
    target_members: tuple[PLTargetListMember, ...] = ()
    target_citation_boundaries: tuple[PLTargetCitationBoundary, ...] = ()
    compound_operations: tuple[PLCompoundOperation, ...] = ()
    group_id: str = ""
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.instruction_id.strip():
            raise ValueError("PLAmendmentInstruction.instruction_id must be non-empty")
        if not isinstance(self.kind, PLInstructionKind):
            raise TypeError("PLAmendmentInstruction.kind must be PLInstructionKind")
        if not self.source_work_id.strip():
            raise ValueError("PLAmendmentInstruction.source_work_id must be non-empty")
        if not self.source_text:
            raise ValueError("PLAmendmentInstruction.source_text must be non-empty")
        if not self.rule_id.strip():
            raise ValueError("PLAmendmentInstruction.rule_id must be non-empty")
        if not isinstance(self.group_id, str):
            raise TypeError("PLAmendmentInstruction.group_id must be a string")
        object.__setattr__(self, "members", tuple(self.members))
        object.__setattr__(self, "target_members", tuple(self.target_members))
        object.__setattr__(
            self,
            "target_citation_boundaries",
            tuple(self.target_citation_boundaries),
        )
        if any(
            not isinstance(boundary, PLTargetCitationBoundary)
            for boundary in self.target_citation_boundaries
        ):
            raise TypeError(
                "target_citation_boundaries must be PLTargetCitationBoundary values"
            )
        object.__setattr__(self, "text_edits", tuple(self.text_edits))
        object.__setattr__(self, "compound_operations", tuple(self.compound_operations))
        if self.text_edits and self.kind is not PLInstructionKind.DELETE_TEXT:
            raise ValueError("text_edits are currently admitted only for DELETE_TEXT")
        if self.text_edits and (self.old_text is not None or self.new_text is not None):
            raise ValueError("text_edits cannot be combined with singular old/new text")
        if self.members:
            if self.kind is not PLInstructionKind.REPLACE_RANGE:
                raise ValueError("compound members are only valid for replace_range")
            if self.target is not None or self.payload is not None:
                raise ValueError("replace_range owns members instead of one target/payload")
        elif self.kind is PLInstructionKind.REPLACE_RANGE:
            raise ValueError("replace_range requires at least one compound member")
        if self.target_members:
            if self.kind is not PLInstructionKind.REPEAL_LIST:
                raise ValueError("target_members are only valid for repeal_list")
            if (
                self.target is not None
                or self.payload is not None
                or self.anchor is not None
                or self.old_text is not None
                or self.new_text is not None
                or self.text_edits
                or self.destination is not None
                or self.members
                or self.compound_operations
            ):
                raise ValueError("repeal_list owns target_members exclusively")
        elif self.kind is PLInstructionKind.REPEAL_LIST:
            raise ValueError("repeal_list requires at least one target member")
        if self.compound_operations:
            if self.kind is not PLInstructionKind.COMPOUND_SEQUENCE:
                raise ValueError(
                    "compound_operations are only valid for compound_sequence"
                )
            if self.target is not None or self.payload is not None:
                raise ValueError(
                    "compound_sequence owns operations instead of one target/payload"
                )
            if self.anchor is not None or self.old_text is not None or self.new_text is not None:
                raise ValueError(
                    "compound_sequence cannot carry singular anchor/old/new text"
                )
            if self.text_edits or self.destination is not None or self.members:
                raise ValueError(
                    "compound_sequence cannot combine text edits, destination, or members"
                )
        elif self.kind is PLInstructionKind.COMPOUND_SEQUENCE:
            raise ValueError("compound_sequence requires at least one operation")
        object.__setattr__(self, "notes", tuple(self.notes))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.amendment_instruction.v1",
            "instruction_id": self.instruction_id,
            "kind": self.kind.value,
            "target": self.target.to_jsonable() if self.target is not None else None,
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "scope_confidence": self.scope_confidence.to_jsonable() if self.scope_confidence is not None else None,
            "anchor": self.anchor.to_jsonable() if self.anchor is not None else None,
            "payload": self.payload.to_jsonable() if self.payload is not None else None,
            "old_text": self.old_text.to_jsonable() if self.old_text is not None else None,
            "new_text": self.new_text.to_jsonable() if self.new_text is not None else None,
            "text_edits": [edit.to_jsonable() for edit in self.text_edits],
            "destination": self.destination.to_jsonable() if self.destination is not None else None,
            "members": [member.to_jsonable() for member in self.members],
            "target_members": [member.to_jsonable() for member in self.target_members],
            "target_citation_boundaries": [
                boundary.to_jsonable()
                for boundary in self.target_citation_boundaries
            ],
            "compound_operations": [
                operation.to_jsonable() for operation in self.compound_operations
            ],
            "group_id": self.group_id,
            "notes": list(self.notes),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLParserResidual:
    """A source clause the recognizer did not admit as an instruction."""

    source_work_id: str
    target_work_id: str
    source_text: str
    source_span: PLSourceSpan | None
    rule_id: str
    reason: str
    maximum_claim: str = "no replay operation authorized"
    disposition: PLParserDisposition = PLParserDisposition.RESIDUAL

    def __post_init__(self) -> None:
        if not self.source_work_id.strip():
            raise ValueError("PLParserResidual.source_work_id must be non-empty")
        if not self.source_text:
            raise ValueError("PLParserResidual.source_text must be non-empty")
        if not self.rule_id.strip():
            raise ValueError("PLParserResidual.rule_id must be non-empty")
        if not self.reason.strip():
            raise ValueError("PLParserResidual.reason must be non-empty")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.parser_residual.v1",
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "maximum_claim": self.maximum_claim,
            "disposition": self.disposition.value,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentParseResult:
    """Total result for one clause: one instruction or one residual."""

    source_work_id: str
    target_work_id: str
    source_text: str
    instruction: PLAmendmentInstruction | None = None
    residual: PLParserResidual | None = None
    disposition: PLParserDisposition = PLParserDisposition.RESIDUAL

    def __post_init__(self) -> None:
        if not self.source_text:
            raise ValueError("PLAmendmentParseResult.source_text must be non-empty")
        if (self.instruction is None) == (self.residual is None):
            raise ValueError("parse result must carry exactly one instruction or residual")
        expected = (
            PLParserDisposition.PARSED
            if self.instruction is not None
            else PLParserDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("parse result disposition does not match its carrier")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.amendment_parse_result.v1",
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "source_text": self.source_text,
            "instruction": self.instruction.to_jsonable() if self.instruction is not None else None,
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "disposition": self.disposition.value,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceClause:
    """Input unit for a program parser."""

    source_work_id: str
    target_work_id: str
    text: str
    span: PLSourceSpan | None = None
    article_label: str = ""
    scope: PLTargetRef | None = None
    # Structural ELI heading for this source unit.  This is separate from
    # ``article_label`` because a paragraph leaf is nested below an article
    # but carries its own ``§ N`` heading; the parser may use this witness to
    # exclude the source heading from the target chain without re-scanning
    # raw prose for authority.
    source_heading: PLTargetRef | None = None
    # Independently marked members inside one quotation, relative to `text`.
    quoted_paragraph_spans: tuple[PLSourceSpan, ...] = ()
    # The admitted act name is source evidence separate from the action operands.
    quoted_act_span: PLSourceSpan | None = None

    def __post_init__(self) -> None:
        if not self.source_work_id.strip():
            raise ValueError("PLSourceClause.source_work_id must be non-empty")
        if not self.text:
            raise ValueError("PLSourceClause.text must be non-empty")
        if self.source_heading is not None and not isinstance(
            self.source_heading, PLTargetRef
        ):
            raise TypeError("PLSourceClause.source_heading must be PLTargetRef or None")
        if self.quoted_act_span is not None and (
            self.quoted_act_span.unit != "char" or self.quoted_act_span.end > len(self.text)
        ):
            raise ValueError("PLSourceClause quoted act span must lie in its source text")

    def to_jsonable(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "text": self.text,
            "span": self.span.to_jsonable() if self.span is not None else None,
            "article_label": self.article_label,
            "scope": self.scope.to_jsonable() if self.scope is not None else None,
            "source_heading": (
                self.source_heading.to_jsonable()
                if self.source_heading is not None
                else None
            ),
        }
        if self.quoted_act_span is not None:
            payload["quoted_act_span"] = self.quoted_act_span.to_jsonable()
        return payload


@dataclass(frozen=True, slots=True)
class PLAmendmentProgram:
    """Ordered AST for one amendatory source article."""

    source_work_id: str
    target_work_id: str
    source_article: str
    declared_scope: PLTargetRef | None
    changes: tuple[PLAmendmentInstruction, ...]
    residuals: tuple[PLParserResidual, ...]
    source_spans: tuple[PLSourceSpan, ...] = ()
    drafting_policy_id: PLDraftingPolicyId = PLDraftingPolicyId.UNSELECTED
    schema: str = POLAND_AMENDMENT_AST_SCHEMA

    def __post_init__(self) -> None:
        if not self.source_work_id.strip():
            raise ValueError("PLAmendmentProgram.source_work_id must be non-empty")
        if not self.target_work_id.strip():
            raise ValueError("PLAmendmentProgram.target_work_id must be non-empty")
        object.__setattr__(self, "changes", tuple(self.changes))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "source_spans", tuple(self.source_spans))
        if not isinstance(self.drafting_policy_id, PLDraftingPolicyId):
            raise TypeError("PLAmendmentProgram.drafting_policy_id must be PLDraftingPolicyId")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "source_article": self.source_article,
            "declared_scope": self.declared_scope.to_jsonable() if self.declared_scope is not None else None,
            "changes": [change.to_jsonable() for change in self.changes],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "source_spans": [span.to_jsonable() for span in self.source_spans],
            "drafting_policy_id": self.drafting_policy_id.value,
            "replay_authorized": False,
        }


__all__ = [
    "PLAmendmentInstruction",
    "PLAmendmentParseResult",
    "PLAmendmentProgram",
    "PLCompoundMember",
    "PLCompoundOperation",
    "PLTargetCitationBoundary",
    "PLTargetListMember",
    "PLInstructionKind",
    "PLParserDisposition",
    "PLParserResidual",
    "PLScopeConfidence",
    "PLSourceClause",
    "PLSourceSpan",
    "PLTargetKind",
    "PLTargetRef",
    "PLTextPayload",
    "PLTextEdit",
    "PLDraftingPolicyId",
    "POLAND_AMENDMENT_AST_SCHEMA",
]
