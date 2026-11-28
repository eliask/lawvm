"""Bounded Estonia exact whole-section replacement elaboration.

This module owns one deliberately narrow payload boundary.  The Estonia PEG
currently emits many structural replacement payloads as ``IRNodeKind.CONTENT``
because the source text is still flat at the operation waist.  A small subset
is source-shaped enough to elaborate without consulting the live tree beyond
the already-resolved target:

* the operation is the structural ``REPLACE`` family (not a heading facet);
* its target is an exact, occupied section binding;
* the payload is the canonical source section marker ``§ N.`` and the marker
  names that exact target; and
* no typed narrow/sentence/rewrite rider is attached.

The parser is injected by the Estonia frontend so this module does not create
a second section grammar.  The returned ``StageResult`` is a neutral,
non-authoritative elaboration account.  Replay may consume the candidate only
after the frontend's local admission step; residuals are blocking and retain a
bounded source snippet so a failed candidate is never silently widened.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
import re
from typing import ClassVar

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.core.tree_ops import Path
from lawvm.estonia.ee_instruction_waist import (
    read_sentence_target_meta,
    read_subsection_text_scope_meta,
)

EE_EXACT_SECTION_REPLACE_RULE_ID = "ee_exact_whole_section_replace_payload_elaboration"
EE_STRUCTURAL_REPLACE_WITNESS_RULE_ID = "ee_structural_replace_from_amending_act"

# This is a single fixed-shape classifier.  It is deliberately not a grammar:
# the canonical section parser remains in ``estonia.grafter`` and is injected
# into the elaborator below.  The bound label keeps the source witness narrow.
_EE_SECTION_MARKER_RE = compile_classifier_regex(
    r"^\s*+§\s*+(?P<label>\d{1,3}+(?:[\s_]\d{1,3}+){0,32})\s*+\.\s*+",
    classifier_id="ee.exact_replace.section_marker_re",
)
_EE_TEXT_REWRITE_ATTR_KEYS = frozenset(
    {
        "old_text",
        "rewrite_mode",
        "mode",
        "case_inflected",
        "scope_chapters",
        "exclude_paths",
        "generic_minister_plural",
        "old_titles",
        "appendix_table_update",
        "appendix_marker",
        "appendix_table_categories",
        "rewrite_witness",
        "persistent_postpost",
        "persistent_postpass",
    }
)


class EEExactSectionResidualCode(StrEnum):
    """Blocking residuals for the bounded exact-section family."""

    ACTION_OUT_OF_SCOPE = "action_out_of_scope"
    TARGET_BINDING_MISMATCH = "target_binding_mismatch"
    TARGET_NOT_EXACT_SECTION = "target_not_exact_section"
    TARGET_PRESTATE_NOT_SECTION = "target_prestate_not_section"
    PAYLOAD_MISSING = "payload_missing"
    PAYLOAD_KIND_OUT_OF_SCOPE = "payload_kind_out_of_scope"
    WITNESS_RULE_OUT_OF_SCOPE = "witness_rule_out_of_scope"
    NARROW_RIDER_PRESENT = "narrow_rider_present"
    SOURCE_SECTION_MARKER_MISSING = "source_section_marker_missing"
    SOURCE_SECTION_MARKER_MISMATCH = "source_section_marker_mismatch"
    PARSED_PAYLOAD_KIND_MISMATCH = "parsed_payload_kind_mismatch"
    PARSED_PAYLOAD_EMPTY = "parsed_payload_empty"


@dataclass(frozen=True, slots=True)
class EEExactSectionBinding:
    """Frontend-owned exact prestate binding for one section replacement."""

    operation_target: LegalAddress
    resolved_path: Path
    target_node: IRNode

    def __post_init__(self) -> None:
        if type(self.operation_target) is not LegalAddress:
            raise TypeError("operation_target must be exactly LegalAddress")
        path = tuple(self.resolved_path)
        if not path:
            raise ValueError("resolved_path must be non-empty")
        for index, segment in enumerate(path):
            if (
                type(segment) is not tuple
                or len(segment) != 2
                or any(type(value) is not str or not value for value in segment)
            ):
                raise TypeError(f"resolved_path[{index}] must be a non-empty (kind, label) tuple")
        if path[-1][0] != IRNodeKind.SECTION.value:
            raise ValueError("resolved_path must terminate at a section")
        if type(self.target_node) is not IRNode:
            raise TypeError("target_node must be exactly IRNode")
        if self.target_node.kind is not IRNodeKind.SECTION:
            raise ValueError("target_node must be a section")
        if not self.target_node.label:
            raise ValueError("target_node must carry a section label")
        if path[-1][1] != self.target_node.label:
            raise ValueError("resolved_path leaf must equal target_node.label")
        if self.operation_target.special is not None:
            raise ValueError("operation_target must be structural, not a facet")
        if not self.operation_target.path or self.operation_target.path[-1][0] != IRNodeKind.SECTION.value:
            raise ValueError("operation_target must terminate at a section")
        if self.operation_target.path[-1][1] != self.target_node.label:
            raise ValueError("operation_target leaf must equal target_node.label")
        object.__setattr__(self, "resolved_path", path)


@dataclass(frozen=True, slots=True)
class EEExactSectionReplaceCandidate:
    """A typed, source-witnessed section payload proposal.

    The candidate is an elaboration value, not a capability.  In particular it
    cannot authorize replay by itself; the class-level flags make that firewall
    explicit for projection/checker code.
    """

    operation: LegalOperation
    binding: EEExactSectionBinding
    payload: IRNode
    source_text: str
    source_marker_label: str
    preserved_heading: bool
    rule_id: str = EE_EXACT_SECTION_REPLACE_RULE_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if type(self.binding) is not EEExactSectionBinding:
            raise TypeError("binding must be exactly EEExactSectionBinding")
        if type(self.payload) is not IRNode or self.payload.kind is not IRNodeKind.SECTION:
            raise TypeError("payload must be a section IRNode")
        if type(self.source_text) is not str or not self.source_text.strip():
            raise ValueError("source_text must be non-empty")
        if type(self.source_marker_label) is not str or not self.source_marker_label:
            raise ValueError("source_marker_label must be non-empty")
        if type(self.preserved_heading) is not bool:
            raise TypeError("preserved_heading must be bool")
        if self.operation.target != self.binding.operation_target:
            raise ValueError("candidate operation target does not match its exact binding")
        if self.payload.label != self.binding.target_node.label:
            raise ValueError("candidate payload label must equal the bound section label")


def _normalize_section_label(raw: str) -> str:
    """Normalize only the marker's numeric spacing, never its legal meaning."""

    return re.sub(r"\s+", "_", raw.strip())


def _residual(
    operation: LegalOperation,
    code: EEExactSectionResidualCode,
    detail: str,
    *,
    source_text: str = "",
) -> Residual:
    # The source snippet is deliberately bounded and remains an evidence
    # witness.  It is not reread by replay after this elaboration boundary.
    return Residual(
        kind=f"{EE_EXACT_SECTION_REPLACE_RULE_ID}:{code.value}",
        reason=detail,
        scope=operation.op_id,
        source_unit_id=operation.source.statute_id if operation.source is not None else "",
        text=source_text[:400],
        blocking=True,
    )


def _result(
    value: EEExactSectionReplaceCandidate | None,
    residuals: tuple[Residual, ...],
) -> StageResult[EEExactSectionReplaceCandidate | None]:
    return StageResult(
        value=value,
        residuals=residuals,
        coverage=CoverageCertificate(
            unit="ee_exact_section_replace_candidate",
            total=1,
            owned=1 if value is not None else 0,
            residual=0 if value is not None else 1,
        ),
    )


def elaborate_ee_exact_section_replace(
    operation: LegalOperation,
    binding: EEExactSectionBinding,
    *,
    parse_section_payload: Callable[[str, IRNodeKind], IRNode],
) -> StageResult[EEExactSectionReplaceCandidate | None]:
    """Elaborate one bounded EE exact whole-section replacement.

    ``parse_section_payload`` is the already-canonical Estonia section parser;
    injecting it prevents this family boundary from becoming a second parser.
    A returned candidate is neutral evidence.  Any failed predicate produces a
    blocking residual and no candidate, so callers cannot silently fall back to
    a broader exact family.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(binding) is not EEExactSectionBinding:
        raise TypeError("binding must be exactly EEExactSectionBinding")
    if not callable(parse_section_payload):
        raise TypeError("parse_section_payload must be callable")

    source_text = operation.payload.text if operation.payload is not None else ""

    def reject(code: EEExactSectionResidualCode, detail: str) -> StageResult[EEExactSectionReplaceCandidate | None]:
        return _result(None, (_residual(operation, code, detail, source_text=source_text),))

    if operation.action is not StructuralAction.REPLACE:
        return reject(
            EEExactSectionResidualCode.ACTION_OUT_OF_SCOPE,
            "operation action is not structural REPLACE",
        )
    if operation.target != binding.operation_target:
        return reject(
            EEExactSectionResidualCode.TARGET_BINDING_MISMATCH,
            "operation target is not the exact frontend-owned prestate binding",
        )
    if (
        operation.target.special is not None
        or not operation.target.path
        or operation.target.path[-1][0] != IRNodeKind.SECTION.value
    ):
        return reject(
            EEExactSectionResidualCode.TARGET_NOT_EXACT_SECTION,
            "target is not a structural section address",
        )
    if binding.target_node.kind is not IRNodeKind.SECTION:
        return reject(
            EEExactSectionResidualCode.TARGET_PRESTATE_NOT_SECTION,
            "bound prestate node is not a section",
        )
    payload = operation.payload
    if payload is None:
        return reject(
            EEExactSectionResidualCode.PAYLOAD_MISSING,
            "structural replacement carries no payload",
        )
    if payload.kind is not IRNodeKind.CONTENT:
        return reject(
            EEExactSectionResidualCode.PAYLOAD_KIND_OUT_OF_SCOPE,
            "exact EE family admits only the source CONTENT payload waist",
        )
    if operation.witness_rule_id != EE_STRUCTURAL_REPLACE_WITNESS_RULE_ID:
        return reject(
            EEExactSectionResidualCode.WITNESS_RULE_OUT_OF_SCOPE,
            "operation witness is not the structural amending-act replacement rule",
        )
    if (
        operation.anchor is not None
        or operation.destination is not None
        or operation.move_destination is not None
        or operation.text_patch is not None
    ):
        return reject(
            EEExactSectionResidualCode.NARROW_RIDER_PRESENT,
            "replacement carries a relocation, anchor, or text-patch rider outside the exact family",
        )
    if (
        read_sentence_target_meta(payload) is not None
        or read_subsection_text_scope_meta(payload) is not None
        or any(key in payload.attrs for key in _EE_TEXT_REWRITE_ATTR_KEYS)
    ):
        return reject(
            EEExactSectionResidualCode.NARROW_RIDER_PRESENT,
            "replacement payload carries typed sentence, subsection-scope, or rewrite metadata",
        )

    # lawvm-regex: prefilter marker gate only; a miss rejects, and parse_section_payload is what admits the section node
    marker = _EE_SECTION_MARKER_RE.match(payload.text)
    if marker is None:
        return reject(
            EEExactSectionResidualCode.SOURCE_SECTION_MARKER_MISSING,
            "source payload does not begin with an explicit section marker",
        )
    marker_label = _normalize_section_label(marker.group("label"))
    target_label = binding.target_node.label or ""
    if marker_label != target_label:
        return reject(
            EEExactSectionResidualCode.SOURCE_SECTION_MARKER_MISMATCH,
            f"source section marker {marker_label!r} does not name bound target {target_label!r}",
        )

    parsed = parse_section_payload(payload.text, IRNodeKind.SECTION)
    if type(parsed) is not IRNode or parsed.kind is not IRNodeKind.SECTION:
        return reject(
            EEExactSectionResidualCode.PARSED_PAYLOAD_KIND_MISMATCH,
            "canonical section parser did not return a section IRNode",
        )
    title = parsed.text if parsed.text else binding.target_node.text
    children = tuple(parsed.children)
    if not title and not children:
        return reject(
            EEExactSectionResidualCode.PARSED_PAYLOAD_EMPTY,
            "canonical section parser produced an empty whole-section payload",
        )
    candidate_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label=target_label,
        text=title,
        children=children,
    )
    return _result(
        EEExactSectionReplaceCandidate(
            operation=operation,
            binding=binding,
            payload=candidate_payload,
            source_text=payload.text,
            source_marker_label=marker_label,
            preserved_heading=not bool(parsed.text),
        ),
        (),
    )


__all__ = [
    "EE_EXACT_SECTION_REPLACE_RULE_ID",
    "EE_STRUCTURAL_REPLACE_WITNESS_RULE_ID",
    "EEExactSectionResidualCode",
    "EEExactSectionBinding",
    "EEExactSectionReplaceCandidate",
    "elaborate_ee_exact_section_replace",
]
