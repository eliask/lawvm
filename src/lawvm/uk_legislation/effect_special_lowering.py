import re
from collections.abc import Mapping
from lxml import etree as ET
from dataclasses import replace
from typing import Any

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import irnode_from_dict
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.metadata_rewrites import UKMetadataRenumberTargets
from lawvm.uk_legislation.source_nested_renumber import (
    UKNestedRenumberSplitProgram,
    UK_NESTED_RENUMBER_SPLIT_RULE_ID,
)
from lawvm.uk_legislation.source_definition_fragments import (
    UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
    UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
)
from lawvm.uk_legislation.source_definition_structural_insert import (
    UK_DEFINITION_CHILD_STRUCTURAL_INSERT_BEFORE_TAIL_CONNECTOR_RULE_ID,
    UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_RULE_ID,
    UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_RULE_ID,
    UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
)
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.source_parent_payloads import (
    UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_BLOCK_AMENDMENT_RULE_ID,
    UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_CARRIER_SHAPE_REJECTED_RULE_ID,
    UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_AT_END_SECTION_SUBSECTION_INSERT_BLOCK_AMENDMENT_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_ANCHOR_PATCH_KIND_REJECTED_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_CARRIER_SHAPE_REJECTED_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_SIBLING_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
    UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_SOURCE_CARRIED_PARENT_QUOTED_CHILD_SUBSTITUTION_RULE_ID,
    UK_SOURCE_CARRIED_PARENT_QUOTED_CHILD_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
    UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
    UK_SOURCE_CARRIED_STRUCTURED_TAIL_SUBSTITUTION_RULE_ID,
    UK_SOURCE_CARRIED_STRUCTURED_TAIL_PAYLOAD_KIND_REJECTED_RULE_ID,
    UK_SOURCE_CARRIED_STRUCTURED_TAIL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
)
from lawvm.uk_legislation.target_anchors import _target_anchor_eid
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.uk_grafter import _parse_numbered_provision
from lawvm.uk_legislation.witness_builders import (
    _uk_insertion_anchor_witness,
    _uk_target_expansion_witness,
    _uk_temporal_group_id,
    _uk_text_rewrite_spec,
)
from lawvm.uk_legislation.xml_helpers import _direct_structural_num, _tag

def _strip_payload_leading_label(node: IRNode) -> IRNode:
    label = str(node.label or "").strip()
    text = str(node.text or "")
    if label and text.lower().startswith(label.lower()) and len(text) > len(label):
        tail = text[len(label) :]
        if tail[:1].isspace():
            return replace(node, text=tail.strip())
    return node


def _address_from_serialized_path(path_text: str) -> LegalAddress:
    # Inverse of the UK address identity token.  The legacy display form names
    # a non-body compartment as ``@<root> <path>`` (§5.3 / §7 delta #6), while
    # ``legal_address_identity_token`` appends sparse occurrence selectors as
    # ``[ordinals:0=1,3=2]``.  Keep both forms readable for old source carriers,
    # but retain ordinals whenever the producer supplied them.  A path-only
    # display string is still a witness, never a scope-expansion authority.
    if not isinstance(path_text, str):
        raise TypeError("serialized address identity token must be text")
    text = path_text
    ordinals: tuple[tuple[int, int], ...] = ()
    ordinal_marker = "[ordinals:"
    if ordinal_marker in text:
        base, suffix = text.rsplit(ordinal_marker, 1)
        if not suffix.endswith("]"):
            raise ValueError("malformed address ordinal identity token")
        raw_ordinals = suffix[:-1]
        if not raw_ordinals:
            raise ValueError("address ordinal identity token is empty")
        parsed: list[tuple[int, int]] = []
        for item in raw_ordinals.split(","):
            index_text, separator, ordinal_text = item.partition("=")
            if not separator or not index_text or not ordinal_text:
                raise ValueError("malformed address ordinal identity token")
            try:
                index = int(index_text)
                ordinal = int(ordinal_text)
            except ValueError as exc:
                raise ValueError("malformed address ordinal identity token") from exc
            if index < 0 or ordinal < 1:
                raise ValueError("address ordinal identity token is out of range")
            parsed.append((index, ordinal))
        ordinals = tuple(parsed)
        if ordinals != tuple(sorted(set(ordinals))):
            raise ValueError("address ordinal identity token is not ordered")
        text = base
    root: str | None = None
    if text.startswith("@"):
        prefix, _, remainder = text[1:].partition(" ")
        if prefix:
            root = prefix
            text = remainder
    parts = []
    for part in text.split("/"):
        if ":" not in part:
            continue
        kind, label = part.split(":", 1)
        if kind:
            parts.append((kind, label))
    return LegalAddress(path=tuple(parts), ordinals=ordinals, root=root)


def _typed_parent_coordinate(
    target: LegalAddress | None,
    parent_path: tuple[tuple[str, str], ...],
) -> LegalAddress:
    """Retain the parsed target frame while reducing to a source parent.

    Source-parent carriers are allowed to extend a canonical target only when
    the source-proved parent is an exact path prefix.  The helper deliberately
    drops no root or surviving ordinal coordinate and refuses to turn a
    missing/mismatched carrier into a path-only target.
    """

    if target is None:
        raise ValueError("typed_target_carrier_missing")
    if not parent_path:
        raise ValueError("typed_target_carrier_parent_missing")
    if target.special is not None:
        raise ValueError("typed_target_carrier_special_mismatch")
    if not (
        target.path[: len(parent_path)] == parent_path
        or parent_path[: len(target.path)] == target.path
    ):
        raise ValueError("typed_target_carrier_scope_mismatch")
    parent_ordinals = tuple(
        (index, ordinal)
        for index, ordinal in target.ordinals
        if index < len(parent_path)
    )
    return LegalAddress(
        path=parent_path,
        ordinals=parent_ordinals,
        root=target.root,
    )


def _casefolded_parent_coordinate(
    target: LegalAddress | None,
    parent_path: tuple[tuple[str, str], ...],
) -> LegalAddress | None:
    """Recover only a label-case spelling difference in a source parent.

    UK provision labels such as ``9A`` are canonicalized case-insensitively by
    the effect-target parser, while the source-parent carrier preserves the
    publisher's display case.  This helper admits that representation-only
    difference *only* when kinds and every label case-fold to the exact parsed
    target prefix; it never broadens a path, drops a root, or resolves a
    different label.  The caller emits the named lowering observation so the
    recovery remains visible to strict/evidence consumers.
    """

    if target is None or target.special is not None:
        return None
    if len(target.path) < len(parent_path) or not parent_path:
        return None
    canonical_prefix = target.path[: len(parent_path)]
    if all(
        target_component[0] == source_component[0]
        and target_component[1].casefold() == source_component[1].casefold()
        for target_component, source_component in zip(
            canonical_prefix, parent_path, strict=True
        )
    ):
        if canonical_prefix == parent_path:
            return None
        parent_ordinals = tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < len(parent_path)
        )
        return LegalAddress(
            path=canonical_prefix,
            ordinals=parent_ordinals,
            root=target.root,
        )
    return None


def _typed_root_compatible(left: str | None, right: str | None) -> bool:
    """Treat an omitted body root as the explicit body compartment only."""

    if left == right:
        return True
    return left in (None, "body") and right in (None, "body")


from lawvm.uk_legislation.witness_sidecars import (
    _payload_with_rewrite_witness,
    _uk_lowered_op_provenance_tags,
)
from lawvm.uk_legislation.witnesses import (
    UKEffectWitness,
    UKLoweredOperationWitness,
    UKProvisionExtractionWitness,
    UKStructuredTailSubstitutionWitness,
)


def lower_uk_metadata_renumber_effect(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    metadata_renumber_targets: UKMetadataRenumberTargets,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a source-backed UK metadata renumber into a canonical op."""
    source_target = metadata_renumber_targets.source_target
    destination = metadata_renumber_targets.destination
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=metadata_renumber_targets.rule_id,
        family="lineage_normalization",
        reason_code=metadata_renumber_targets.reason_code,
        reason=metadata_renumber_targets.reason,
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "source_target": legal_address_identity_token(source_target),
            "destination": legal_address_identity_token(destination),
            "metadata_destination": (
                legal_address_identity_token(metadata_renumber_targets.metadata_destination)
                if metadata_renumber_targets.metadata_destination is not None
                else ""
            ),
            "affected_provisions": effect.affected_provisions,
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        effect.affected_provisions,
        [effect.affected_provisions],
        original_targets_str=[effect.affected_provisions],
    )
    lowered_witness = UKLoweredOperationWitness(
        op_id=effect.effect_id,
        sequence=sequence,
        action=StructuralAction.RENUMBER,
        target=source_target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=target_expansion_witness,
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
    )
    return [
        LegalOperation(
            op_id=lowered_witness.op_id,
            sequence=lowered_witness.sequence,
            action=StructuralAction.RENUMBER,
            target=source_target,
            destination=destination,
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
            witness_rule_id=metadata_renumber_targets.rule_id,
        )
    ]


def lower_uk_nested_renumber_split_effect(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    program: UKNestedRenumberSplitProgram,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower an explicit nested-renumber source program into one typed op."""

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_NESTED_RENUMBER_SPLIT_RULE_ID,
        family="lineage_normalization",
        reason_code="explicit_subsection_creation_and_lettered_text_split",
        reason=(
            "The UK source explicitly creates subsection (1) and partitions "
            "the existing provision at named text anchors into contiguous "
            "lettered paragraphs; lowering carries that proof as a typed split "
            "program instead of reusing the whole instruction as payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "source_target": legal_address_identity_token(program.source_target),
            "destination_parent": legal_address_identity_token(program.destination_parent),
            "effect_destination": legal_address_identity_token(program.effect_destination),
            "labels": program.labels,
            "anchors": program.anchors,
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        effect.affected_provisions,
        [effect.affected_provisions],
        original_targets_str=[effect.affected_provisions],
    )
    lowered_witness = UKLoweredOperationWitness(
        op_id=effect.effect_id,
        sequence=sequence,
        action=StructuralAction.RENUMBER,
        target=program.source_target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=target_expansion_witness,
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
    )
    return [
        LegalOperation(
            op_id=lowered_witness.op_id,
            sequence=lowered_witness.sequence,
            action=StructuralAction.RENUMBER,
            target=program.source_target,
            destination=program.destination_parent,
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
            witness_rule_id=UK_NESTED_RENUMBER_SPLIT_RULE_ID,
            text_split=program.split_spec,
        )
    ]


def lower_uk_after_paragraph_insert_labelled_series(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    after_paragraph_series: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a source-owned semicolon patch plus labelled paragraph inserts."""
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(after_paragraph_series)[:400], **detail},
        )
        return []

    if not isinstance(after_paragraph_series, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-proved labelled-series carrier was not a mapping; "
                "the lowerer cannot derive an anchor or payload sequence from it."
            ),
            {"carrier_type": type(after_paragraph_series).__name__},
        )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
        family="source_context_elaboration",
        reason_code="after_paragraph_insert_semicolon_and_labelled_series",
        reason=(
            "UK source row inserts a semicolon after an existing paragraph "
            "and then a contiguous labelled paragraph series; lowering "
            "separates the punctuation patch from the inserted legal "
            "siblings instead of treating the instruction text as one "
            "payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in after_paragraph_series.items()
            if key != "rule_id"
        },
    )
    anchor_patch_kind_raw = after_paragraph_series.get("anchor_patch_kind")
    if anchor_patch_kind_raw not in {"append_text_end", "replace_final_full_stop"}:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_ANCHOR_PATCH_KIND_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="unknown_anchor_patch_kind",
            reason=(
                "The source-proved labelled-series anchor patch kind was absent "
                "or outside the append_text_end/replace_final_full_stop vocabulary; "
                "the lowerer cannot silently choose an append patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "anchor_patch_kind_type": type(anchor_patch_kind_raw).__name__,
                "anchor_patch_kind_witness": str(anchor_patch_kind_raw)[:400],
                "payload_count": (
                    len(after_paragraph_series.get("payloads", ()))
                    if isinstance(after_paragraph_series.get("payloads"), (list, tuple))
                    else 0
                ),
            },
        )
        return []
    for field_name in ("section", "subsection", "anchor_label", "semicolon_target"):
        field_value = after_paragraph_series.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _reject_payload_shape(
                "malformed_carrier_field",
                (
                    "The source-proved labelled-series carrier carried a missing "
                    f"or non-string {field_name!r} field; no legal address may "
                    "be synthesized from a coerced value."
                ),
                {
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                },
            )
    payloads_raw = after_paragraph_series.get("payloads")
    if not isinstance(payloads_raw, (list, tuple)) or not payloads_raw:
        return _reject_payload_shape(
            "malformed_payload_sequence",
            (
                "The source-proved labelled-series carrier lacked a non-empty "
                "ordered payload sequence; no sibling insert may be invented."
            ),
            {
                "payloads_type": type(payloads_raw).__name__,
                "payloads_witness": str(payloads_raw)[:400],
            },
        )
    payload_target_evidence: list[LegalAddress] = []
    for payload_index, payload in enumerate(payloads_raw):
        if not isinstance(payload, Mapping):
            return _reject_payload_shape(
                "malformed_payload_shape",
                (
                    "A source-proved labelled-series payload was not a mapping; "
                    "the lowerer cannot create a typed sibling node."
                ),
                {
                    "payload_index": payload_index,
                    "payload_type": type(payload).__name__,
                    "payload_witness": str(payload)[:400],
                },
            )
        for field_name in ("label", "text", "target_ref"):
            field_value = payload.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_payload_field",
                    (
                        "A source-proved labelled-series payload carried a missing "
                        f"or non-string {field_name!r} field; replay authority "
                        "must remain withheld from the malformed carrier."
                    ),
                    {
                        "payload_index": payload_index,
                        "payload_field": field_name,
                        "payload_field_type": type(field_value).__name__,
                        "payload_field_witness": str(field_value)[:400],
                        "payload_witness": str(payload)[:400],
                    },
                )
        try:
            payload_target_evidence.append(_parse_affected_target(payload["target_ref"]))
        except (TypeError, ValueError) as exc:
            return _reject_payload_shape(
                "malformed_payload_target",
                (
                    "A source-proved labelled-series payload carried a target "
                    "reference that could not be converted to a LegalAddress."
                ),
                {
                    "payload_index": payload_index,
                    "payload_target_witness": str(payload["target_ref"])[:400],
                    "exception_type": type(exc).__name__,
                    "exception": str(exc),
                },
            )
    parent_path = (
        ("section", str(after_paragraph_series["section"])),
        ("subsection", str(after_paragraph_series["subsection"])),
    )
    try:
        parent_coordinate = _typed_parent_coordinate(target, parent_path)
    except ValueError as exc:
        return _reject_payload_shape(
            str(exc),
            (
                "The source-proved labelled-series carrier could not be paired "
                "with the canonical affected LegalAddress; no path-only parent "
                "or compartment-crossing target may acquire replay authority."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": (
                    legal_address_identity_token(target) if target is not None else ""
                ),
                "expected_parent_path": parent_path,
            },
        )
    payload_targets: list[LegalAddress] = []
    for payload_index, (payload, evidence_target) in enumerate(
        zip(payloads_raw, payload_target_evidence, strict=True)
    ):
        label = str(payload["label"])
        expected_path = (*parent_path, ("paragraph", label))
        if not _typed_root_compatible(evidence_target.root, parent_coordinate.root) or evidence_target.path[: len(expected_path)] != expected_path:
            return _reject_payload_shape(
                "typed_payload_target_scope_mismatch",
                (
                    "A source-proved labelled-series payload target did not remain "
                    "under the canonical affected parent; lowering cannot widen "
                    "the payload from its typed source scope."
                ),
                {
                    "payload_index": payload_index,
                    "payload_target_witness": legal_address_identity_token(evidence_target),
                    "expected_payload_path": expected_path,
                },
            )
        payload_targets.append(
            LegalAddress(
                path=expected_path,
                ordinals=parent_coordinate.ordinals,
                root=parent_coordinate.root,
            )
        )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    semicolon_target = LegalAddress(
        path=(*parent_path, ("paragraph", str(after_paragraph_series["anchor_label"]))),
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    anchor_patch_kind = anchor_patch_kind_raw
    if anchor_patch_kind == "replace_final_full_stop":
        semicolon_patch = TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=".",
                occurrence=-1,
                selection=TextOccurrenceSelection.LAST,
            ),
            replacement=";",
        )
        op_text_match = "."
        op_text_occurrence = -1
    else:
        semicolon_patch = TextPatchSpec(
            kind=TextPatchKindEnum.APPEND,
            selector=TextSelector(
                match_text="TEXT_END",
                occurrence=0,
                selection=TextOccurrenceSelection.EACH,
            ),
            replacement=";",
        )
        op_text_match = "TEXT_END"
        op_text_occurrence = 0
    semicolon_rewrite = _uk_text_rewrite_spec(
        fragment_subs=[
            {
                "original": op_text_match,
                "replacement": ";",
                "rule_id": UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
                "anchor_patch_kind": anchor_patch_kind,
            }
        ],
        text_patch=semicolon_patch,
        op_text_match=op_text_match,
        op_text_replacement=";",
        op_text_occurrence=op_text_occurrence,
    )
    semicolon_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_semicolon",
        sequence=sequence,
        action=StructuralAction.TEXT_PATCH,
        target=semicolon_target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(after_paragraph_series["semicolon_target"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=semicolon_rewrite,
        insertion_anchor_witness=None,
    )
    custom_ops = [
        LegalOperation(
            op_id=semicolon_witness.op_id,
            sequence=semicolon_witness.sequence,
            action=semicolon_witness.action,
            target=semicolon_target,
            payload=None,
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(semicolon_witness),
            text_patch=semicolon_patch,
            witness_rule_id=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
        )
    ]
    preceding_target = semicolon_target
    for payload_index, (payload, payload_target) in enumerate(
        zip(payloads_raw, payload_targets, strict=True)
    ):
        payload_node = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=str(payload["label"]),
            text=str(payload["text"]),
        )
        insert_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_insert_{payload_index}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=payload_target,
            payload=payload_node,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [str(payload["target_ref"])],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=None,
            insertion_anchor_witness=_uk_insertion_anchor_witness(
                _target_anchor_eid(preceding_target),
                anchor_source=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
            ),
        )
        custom_ops.append(
            LegalOperation(
                op_id=insert_witness.op_id,
                sequence=insert_witness.sequence,
                action=insert_witness.action,
                target=payload_target,
                payload=_payload_with_rewrite_witness(payload_node, insert_witness),
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(insert_witness),
                witness_rule_id=UK_AFTER_PARAGRAPH_INSERT_LABELLED_SERIES_RULE_ID,
            )
        )
        preceding_target = payload_target
    return custom_ops


def lower_uk_definition_child_structural_sibling_insert(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    definition_child_insert: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower source-owned definition child sibling insertions."""
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(definition_child_insert)[:400], **detail},
        )
        return []

    if not isinstance(definition_child_insert, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-proved definition-child sibling carrier was not a "
                "mapping; no child insertion may be synthesized."
            ),
            {"carrier_type": type(definition_child_insert).__name__},
        )
    for field_name in ("section", "anchor_label", "definition_term"):
        field_value = definition_child_insert.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _reject_payload_shape(
                "malformed_carrier_field",
                (
                    "The source-proved definition-child sibling carrier carried a "
                    f"missing or non-string {field_name!r} field; no definition "
                    "target may be synthesized from a coerced value."
                ),
                {
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                },
            )
    subsection_raw = definition_child_insert.get("subsection")
    if subsection_raw is not None and not isinstance(subsection_raw, str):
        return _reject_payload_shape(
            "malformed_carrier_field",
            (
                "The source-proved definition-child sibling carrier carried a "
                "non-string or empty subsection context; no parent path may be "
                "chosen by coercion."
            ),
            {
                "carrier_field": "subsection",
                "carrier_field_type": type(subsection_raw).__name__,
                "carrier_field_witness": str(subsection_raw)[:400],
            },
        )
    tail_connector_raw = definition_child_insert.get("tail_connector")
    if tail_connector_raw is not None and (
        not isinstance(tail_connector_raw, str) or not tail_connector_raw.strip()
    ):
        return _reject_payload_shape(
            "malformed_carrier_field",
            (
                "The source-proved definition-child sibling carrier carried a "
                "non-string or empty tail connector; connector removal or "
                "preservation cannot be guessed."
            ),
            {
                "carrier_field": "tail_connector",
                "carrier_field_type": type(tail_connector_raw).__name__,
                "carrier_field_witness": str(tail_connector_raw)[:400],
            },
        )
    payloads_raw = definition_child_insert.get("payloads")
    if not isinstance(payloads_raw, (list, tuple)) or not payloads_raw:
        return _reject_payload_shape(
            "malformed_payload_sequence",
            (
                "The source-proved definition-child sibling carrier lacked a "
                "non-empty ordered payload sequence; no child insertion may be "
                "invented."
            ),
            {
                "payloads_type": type(payloads_raw).__name__,
                "payloads_witness": str(payloads_raw)[:400],
            },
        )
    for payload_index, payload in enumerate(payloads_raw):
        if not isinstance(payload, Mapping):
            return _reject_payload_shape(
                "malformed_payload_shape",
                (
                    "A source-proved definition-child sibling payload was not a "
                    "mapping; the lowerer cannot create a typed item."
                ),
                {
                    "payload_index": payload_index,
                    "payload_type": type(payload).__name__,
                    "payload_witness": str(payload)[:400],
                },
            )
        for field_name in ("label", "text", "target_ref"):
            field_value = payload.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_payload_field",
                    (
                        "A source-proved definition-child sibling payload carried a "
                        f"missing or non-string {field_name!r} field; replay "
                        "authority must remain withheld from the malformed carrier."
                    ),
                    {
                        "payload_index": payload_index,
                        "payload_field": field_name,
                        "payload_field_type": type(field_value).__name__,
                        "payload_field_witness": str(field_value)[:400],
                        "payload_witness": str(payload)[:400],
                    },
                )
    parent_path: tuple[tuple[str, str], ...] = (
        ("section", str(definition_child_insert["section"])),
    )
    subsection = str(definition_child_insert.get("subsection") or "").strip()
    if subsection:
        parent_path = (*parent_path, ("subsection", subsection))
    if target is None:
        return _reject_payload_shape(
            "typed_target_carrier_missing",
            (
                "The source-proved definition-child sibling carrier could not be "
                "paired with the canonical parsed LegalAddress target; no path-only "
                "definition child target may cross the lowering waist."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": "missing",
                "carrier_field_witness": str(definition_child_insert.get("target_ref") or "")[:400],
            },
        )
    if target.root not in (None, "body") or target.path[: len(parent_path)] != parent_path:
        return _reject_payload_shape(
            "typed_target_carrier_scope_mismatch",
            (
                "The canonical parsed LegalAddress does not name the source-proved "
                "body definition parent; lowering must not rebuild a target from "
                "section/subsection strings or cross a compartment root."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": legal_address_identity_token(target),
                "expected_parent_path": parent_path,
            },
        )
    parent_ordinals = tuple(
        (index, ordinal)
        for index, ordinal in target.ordinals
        if index < len(parent_path)
    )
    parent_coordinate = LegalAddress(
        path=parent_path,
        ordinals=parent_ordinals,
        root=target.root,
    )
    preceding_target = LegalAddress(
        path=(*parent_path, ("item", str(definition_child_insert["anchor_label"]))),
        ordinals=parent_ordinals,
        root=parent_coordinate.root,
    )
    rule_id = str(definition_child_insert.get("rule_id") or UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_RULE_ID)
    tail_connector = (
        tail_connector_raw.strip().lower()
        if isinstance(tail_connector_raw, str)
        else ""
    )
    lowering_detail = {
        key: value
        for key, value in definition_child_insert.items()
        if key != "rule_id"
    }
    lowering_detail.update(
        {
            "typed_target": legal_address_identity_token(parent_coordinate),
            "typed_anchor_target": legal_address_identity_token(preceding_target),
        }
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_context_elaboration",
        reason_code=(
            "definition_child_structural_insert_before_tail_connector"
            if tail_connector
            else "source_parent_definition_child_structural_sibling_series"
        ),
        reason=(
            "UK source inserts contiguous labelled definition-child siblings "
            "before an explicitly named final child-tail connector; lowering "
            "first removes the connector from the source-named anchor child "
            "and then inserts the new child siblings scoped by definition term "
            "and child label."
            if tail_connector
            else (
                "UK source parent names a definition term and the child row "
                "inserts contiguous labelled definition-child siblings after a "
                "named child; lowering emits typed sibling inserts scoped by "
                "definition term and child label instead of appending text to "
                "the broad section target."
            )
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail=lowering_detail,
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    custom_ops: list[LegalOperation] = []
    if tail_connector:
        connector_target = parent_coordinate
        connector_selector = (
            "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_"
            f"{definition_child_insert['definition_term']}{US}"
            f"{definition_child_insert['anchor_label']}{US}FINAL{US}{tail_connector}"
        )
        connector_patch = TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=connector_selector,
                occurrence=0,
                selection=TextOccurrenceSelection.EACH,
            ),
            replacement="",
        )
        connector_rewrite = _uk_text_rewrite_spec(
            fragment_subs=[
                {
                    "original": connector_selector,
                    "replacement": "",
                    "rule_id": UK_DEFINITION_CHILD_STRUCTURAL_INSERT_BEFORE_TAIL_CONNECTOR_RULE_ID,
                    "tail_connector": tail_connector,
                }
            ],
            text_patch=connector_patch,
            op_text_match=connector_selector,
            op_text_replacement="",
            op_text_occurrence=0,
        )
        connector_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_definition_child_tail_connector",
            sequence=sequence,
            action=StructuralAction.TEXT_PATCH,
            target=connector_target,
            payload=None,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [effect.affected_provisions],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=connector_rewrite,
            insertion_anchor_witness=None,
        )
        custom_ops.append(
            LegalOperation(
                op_id=connector_witness.op_id,
                sequence=connector_witness.sequence,
                action=connector_witness.action,
                target=connector_target,
                payload=None,
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(connector_witness),
                text_patch=connector_patch,
                witness_rule_id=rule_id,
            )
        )
    for payload_index, payload in enumerate(payloads_raw):
        payload_target = LegalAddress(
            path=(*parent_path, ("item", str(payload["label"]))),
            ordinals=parent_ordinals,
            root=parent_coordinate.root,
        )
        payload_text = str(payload["text"])
        if tail_connector and payload_index == len(payloads_raw) - 1:
            if not re.search(rf"\b{re.escape(tail_connector)}\b\s*$", payload_text, flags=re.I):
                payload_text = f"{payload_text.rstrip()} {tail_connector}".strip()
        payload_node = IRNode(
            kind=IRNodeKind.ITEM,
            label=str(payload["label"]),
            text=payload_text,
            attrs={
                "source_rule_id": rule_id,
                "definition_term": str(definition_child_insert["definition_term"]),
                "definition_child_label": str(payload["label"]),
                "source_anchor_child_label": str(definition_child_insert["anchor_label"])
                if payload_index == 0
                else str(payloads_raw[payload_index - 1]["label"]),
            },
        )
        insert_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_definition_child_insert_{payload_index}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=payload_target,
            payload=payload_node,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [str(payload["target_ref"])],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=None,
            insertion_anchor_witness=_uk_insertion_anchor_witness(
                _target_anchor_eid(preceding_target),
                anchor_source=rule_id,
            ),
        )
        custom_ops.append(
            LegalOperation(
                op_id=insert_witness.op_id,
                sequence=insert_witness.sequence,
                action=insert_witness.action,
                target=payload_target,
                payload=_payload_with_rewrite_witness(payload_node, insert_witness),
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(insert_witness),
                witness_rule_id=rule_id,
            )
        )
        preceding_target = payload_target
    return custom_ops


def lower_uk_definition_child_structural_substitution(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    definition_child_substitution: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a source-owned definition child structural substitution."""
    rule_id = UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_RULE_ID
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(definition_child_substitution)[:400], **detail},
        )
        return []

    if not isinstance(definition_child_substitution, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-proved definition-child substitution carrier was not "
                "a mapping; no child replacement may be synthesized."
            ),
            {"carrier_type": type(definition_child_substitution).__name__},
        )
    for field_name in (
        "section",
        "subsection",
        "definition_term",
        "child_label",
        "tail_connector",
        "target_ref",
    ):
        field_value = definition_child_substitution.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _reject_payload_shape(
                "malformed_carrier_field",
                (
                    "The source-proved definition-child substitution carrier carried "
                    f"a missing or non-string {field_name!r} field; no target or "
                    "definition identity may be coerced."
                ),
                {
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                },
            )
    payload_raw = definition_child_substitution.get("payload")
    if not isinstance(payload_raw, Mapping):
        return _reject_payload_shape(
            "malformed_payload_shape",
            (
                "The source-proved definition-child substitution payload was not "
                "a mapping; the lowerer cannot create a typed child node."
            ),
            {
                "payload_type": type(payload_raw).__name__,
                "payload_witness": str(payload_raw)[:400],
            },
        )
    payload_text = payload_raw.get("text")
    if not isinstance(payload_text, str) or not payload_text.strip():
        return _reject_payload_shape(
            "malformed_payload_field",
            (
                "The source-proved definition-child substitution payload carried a "
                "missing or non-string 'text' field; no replacement body may be "
                "coerced from an arbitrary value."
            ),
            {
                "payload_field": "text",
                "payload_field_type": type(payload_text).__name__,
                "payload_field_witness": str(payload_text)[:400],
                "payload_witness": str(payload_raw)[:400],
            },
        )
    children_raw = payload_raw.get("children")
    if not isinstance(children_raw, (list, tuple)):
        return _reject_payload_shape(
            "malformed_child_sequence",
            (
                "The source-proved definition-child substitution payload lacked an "
                "ordered child sequence; no child granularity may be guessed."
            ),
            {
                "children_type": type(children_raw).__name__,
                "children_witness": str(children_raw)[:400],
            },
        )
    for child_index, child in enumerate(children_raw):
        if not isinstance(child, Mapping):
            return _reject_payload_shape(
                "malformed_child_shape",
                (
                    "A source-proved definition-child substitution child was not a "
                    "mapping; the lowerer cannot create a typed subparagraph."
                ),
                {
                    "child_index": child_index,
                    "child_type": type(child).__name__,
                    "child_witness": str(child)[:400],
                },
            )
        for field_name in ("label", "text"):
            field_value = child.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_child_field",
                    (
                        "A source-proved definition-child substitution child carried "
                        f"a missing or non-string {field_name!r} field; replay "
                        "authority must remain withheld from the malformed carrier."
                    ),
                    {
                        "child_index": child_index,
                        "child_field": field_name,
                        "child_field_type": type(field_value).__name__,
                        "child_field_witness": str(field_value)[:400],
                        "child_witness": str(child)[:400],
                    },
                )
    payload = dict(payload_raw)
    child_label = definition_child_substitution["child_label"]
    parent_path = (
        ("section", str(definition_child_substitution["section"])),
        ("subsection", str(definition_child_substitution["subsection"])),
    )
    try:
        parent_coordinate = _typed_parent_coordinate(target, parent_path)
    except ValueError as exc:
        return _reject_payload_shape(
            str(exc),
            (
                "The source-proved definition-child substitution could not be "
                "paired with the canonical affected LegalAddress; no path-only "
                "child target may acquire replay authority."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": (
                    legal_address_identity_token(target) if target is not None else ""
                ),
                "expected_parent_path": parent_path,
            },
        )
    target = LegalAddress(
        path=(*parent_path, ("item", str(child_label))),
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_context_elaboration",
        reason_code="definition_child_structural_substitution_with_tail_connector",
        reason=(
            "UK source substitutes one named child inside a named definition and "
            "explicitly includes that child's final connector; lowering emits a "
            "bounded structural replacement scoped by definition term and child "
            "label instead of rewriting the containing subsection."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            **{
                key: value
                for key, value in definition_child_substitution.items()
                if key != "rule_id"
            },
            "typed_target": legal_address_identity_token(target),
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    child_label = str(child_label)
    child_nodes = tuple(
        IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label=str(child["label"]),
            text=str(child["text"]),
        )
        for child in children_raw
    )
    payload_node = IRNode(
        kind=IRNodeKind.ITEM,
        label=child_label,
        text=str(payload["text"]),
        children=child_nodes,
        attrs={
            "source_rule_id": rule_id,
            "definition_term": str(definition_child_substitution["definition_term"]),
            "definition_child_label": child_label,
            "included_tail_connector": str(definition_child_substitution["tail_connector"]),
        },
    )
    witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_definition_child_structural_substitution",
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload_node,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(definition_child_substitution["target_ref"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
    )
    return [
        LegalOperation(
            op_id=witness.op_id,
            sequence=witness.sequence,
            action=witness.action,
            target=target,
            payload=_payload_with_rewrite_witness(payload_node, witness),
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(witness),
            witness_rule_id=rule_id,
        )
    ]


def lower_uk_after_paragraph_insert_connector_sibling(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    after_paragraph_connector: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a connector-tail append plus one labelled paragraph insert."""
    rule_id = UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_SIBLING_RULE_ID
    if not isinstance(after_paragraph_connector, Mapping):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_carrier_shape",
            reason=(
                "The source-proved connector-sibling carrier was not a mapping; "
                "the lowerer cannot derive an anchor patch or sibling payload "
                "without coercing an untyped value."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "carrier_type": type(after_paragraph_connector).__name__,
                "carrier_witness": str(after_paragraph_connector)[:400],
            },
        )
        return []
    for field_name in ("anchor_target", "anchor_patch"):
        field_value = after_paragraph_connector.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code="malformed_carrier_field",
                reason=(
                    "The source-proved connector-sibling carrier carried a "
                    f"missing or non-string {field_name!r} field; no anchor "
                    "address or text patch may be synthesized from it."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                    "carrier_witness": str(after_paragraph_connector)[:400],
                },
            )
            return []
    try:
        anchor_target_evidence = _address_from_serialized_path(
            after_paragraph_connector["anchor_target"]
        )
    except (TypeError, ValueError) as exc:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_anchor_target",
            reason=(
                "The source-proved connector-sibling carrier carried an anchor "
                "target that could not be converted to a LegalAddress."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "anchor_target_witness": str(
                    after_paragraph_connector["anchor_target"]
                )[:400],
                "exception_type": type(exc).__name__,
                "exception": str(exc),
                "carrier_witness": str(after_paragraph_connector)[:400],
            },
        )
        return []
    if not anchor_target_evidence.path or any(
        not kind.strip() or not label.strip()
        for kind, label in anchor_target_evidence.path
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_anchor_target",
            reason=(
                "The source-proved connector-sibling carrier carried an anchor "
                "target with no complete kind/label path."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "anchor_target_witness": str(
                    after_paragraph_connector["anchor_target"]
                )[:400],
                "carrier_witness": str(after_paragraph_connector)[:400],
            },
        )
        return []
    target_mode = after_paragraph_connector.get("target_mode", "parent")
    if target_mode not in {"parent", "inserted_child"}:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_target_mode",
            reason=(
                "The source-proved connector-sibling carrier carried an unknown "
                "target mode; lowering cannot infer whether the affected target "
                "is the containing parent or the inserted child."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_mode_type": type(target_mode).__name__,
                "target_mode_witness": str(target_mode)[:400],
            },
        )
        return []
    if target_mode == "inserted_child":
        if target is None or len(target.path) < 2:
            parent_path: tuple[tuple[str, str], ...] = ()
        else:
            parent_path = target.path[:-1]
    else:
        parent_path = target.path if target is not None else ()
    try:
        parent_coordinate = _typed_parent_coordinate(target, parent_path)
    except ValueError as exc:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=str(exc),
            reason=(
                "The source-proved connector-sibling carrier could not be paired "
                "with the canonical affected LegalAddress; no path-only parent "
                "or compartment-crossing target may acquire replay authority."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "carrier_field": "target",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": (
                    legal_address_identity_token(target) if target is not None else ""
                ),
                "target_mode": target_mode,
            },
        )
        return []
    anchor_label = after_paragraph_connector.get("anchor_label")
    if not isinstance(anchor_label, str) or not anchor_label.strip():
        anchor_label = anchor_target_evidence.path[-1][1]
    anchor_kind = anchor_target_evidence.path[-1][0]
    anchor_target = LegalAddress(
        path=(*parent_coordinate.path, (anchor_kind, anchor_label)),
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    if (
        not _typed_root_compatible(anchor_target_evidence.root, anchor_target.root)
        or anchor_target_evidence.path != anchor_target.path
        or anchor_target_evidence.ordinals != anchor_target.ordinals
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="typed_anchor_target_scope_mismatch",
            reason=(
                "The serialized source anchor disagrees with the canonical "
                "parent/root frame; the display witness cannot widen or reroute "
                "the typed target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "anchor_target_witness": legal_address_identity_token(anchor_target_evidence),
                "typed_anchor_target": legal_address_identity_token(anchor_target),
            },
        )
        return []
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_context_elaboration",
        reason_code="after_paragraph_insert_connector_sibling",
        reason=(
            "UK source row inserts connector text at an existing paragraph "
            "tail and a new labelled sibling; lowering separates the tail "
            "text patch from the structural insert."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            **{
                key: value
                for key, value in after_paragraph_connector.items()
                if key != "rule_id"
            },
            "typed_parent_target": legal_address_identity_token(parent_coordinate),
            "typed_anchor_target": legal_address_identity_token(anchor_target),
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    anchor_patch_text = after_paragraph_connector["anchor_patch"]
    anchor_patch = TextPatchSpec(
        kind=TextPatchKindEnum.APPEND,
        selector=TextSelector(
            match_text="TEXT_END",
            occurrence=0,
            selection=TextOccurrenceSelection.EACH,
        ),
        replacement=anchor_patch_text,
    )
    anchor_rewrite = _uk_text_rewrite_spec(
        fragment_subs=[
            {
                "original": "TEXT_END",
                "replacement": anchor_patch_text,
                "rule_id": rule_id,
            }
        ],
        text_patch=anchor_patch,
        op_text_match="TEXT_END",
        op_text_replacement=anchor_patch_text,
        op_text_occurrence=0,
    )
    anchor_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_anchor_tail",
        sequence=sequence,
        action=StructuralAction.TEXT_PATCH,
        target=anchor_target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(after_paragraph_connector["anchor_target"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=anchor_rewrite,
        insertion_anchor_witness=None,
    )
    payload = after_paragraph_connector.get("payload")
    payload_witness = str(payload)[:400]
    if not isinstance(payload, Mapping):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_payload_shape",
            reason=(
                "The source-proved connector-sibling payload was not a mapping; "
                "no default payload kind or structural target may be invented."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_type": type(payload).__name__,
                "payload_witness": payload_witness,
            },
        )
        return []
    for field_name in ("kind", "label", "text", "target"):
        field_value = payload.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code="malformed_payload_field",
                reason=(
                    "The source-proved connector-sibling payload carried a "
                    f"missing or non-string {field_name!r} field; the lowerer "
                    "must preserve the unresolved carrier instead of coercing it."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "payload_field": field_name,
                    "payload_field_type": type(field_value).__name__,
                    "payload_field_witness": str(field_value)[:400],
                    "payload_witness": payload_witness,
                },
            )
            return []
    payload_kind_text = payload["kind"]
    try:
        payload_kind = IRNodeKind(payload_kind_text)
    except ValueError:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="unknown_payload_kind",
            reason=(
                "The source-proved connector-sibling payload carried an unknown "
                "IR node kind; no fallback kind may acquire replay authority."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_field": "kind",
                "payload_field_type": type(payload_kind_text).__name__,
                "payload_field_witness": str(payload_kind_text)[:400],
                "payload_witness": payload_witness,
            },
        )
        return []
    try:
        payload_target_evidence = _address_from_serialized_path(payload["target"])
    except (TypeError, ValueError) as exc:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_payload_target",
            reason=(
                "The source-proved connector-sibling payload target could not be "
                "converted to a typed display witness."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_target_witness": str(payload["target"])[:400],
                "exception_type": type(exc).__name__,
                "exception": str(exc),
            },
        )
        return []
    payload_target = LegalAddress(
        path=(*parent_coordinate.path, (payload_kind.value, payload["label"])),
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    if (
        not _typed_root_compatible(payload_target_evidence.root, payload_target.root)
        or payload_target_evidence.path != payload_target.path
        or payload_target_evidence.ordinals != payload_target.ordinals
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_CONNECTOR_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="typed_payload_target_scope_mismatch",
            reason=(
                "The serialized source payload target disagrees with the "
                "canonical connector parent/root frame; lowering cannot widen "
                "the inserted sibling."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_target_witness": legal_address_identity_token(payload_target_evidence),
                "typed_payload_target": legal_address_identity_token(payload_target),
            },
        )
        return []
    payload_node = IRNode(
        kind=payload_kind,
        label=payload["label"],
        text=payload["text"],
    )
    insert_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_insert",
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=payload_target,
        payload=payload_node,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(payload["target"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=_uk_insertion_anchor_witness(
            _target_anchor_eid(anchor_target),
            anchor_source=rule_id,
        ),
    )
    return [
        LegalOperation(
            op_id=anchor_witness.op_id,
            sequence=anchor_witness.sequence,
            action=anchor_witness.action,
            target=anchor_target,
            payload=None,
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(anchor_witness),
            text_patch=anchor_patch,
            witness_rule_id=rule_id,
        ),
        LegalOperation(
            op_id=insert_witness.op_id,
            sequence=insert_witness.sequence,
            action=insert_witness.action,
            target=payload_target,
            payload=_payload_with_rewrite_witness(payload_node, insert_witness),
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(insert_witness),
            witness_rule_id=rule_id,
        ),
    ]


def lower_uk_definition_child_range_substitution(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    definition_child_range: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower same-label definition-child range substitutions into child rewrites."""
    rule_id = UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RULE_ID
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="definition_entry_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(definition_child_range)[:400], **detail},
        )
        return []

    if not isinstance(definition_child_range, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-proved definition-child range carrier was not a mapping; "
                "no child text patches may be synthesized."
            ),
            {"carrier_type": type(definition_child_range).__name__},
        )
    target_ref = definition_child_range.get("target_ref")
    if not isinstance(target_ref, str) or not target_ref.strip():
        return _reject_payload_shape(
            "malformed_carrier_field",
            (
                "The source-proved definition-child range carrier carried a missing "
                "or non-string target reference; no parent scope may be coerced."
            ),
            {
                "carrier_field": "target_ref",
                "carrier_field_type": type(target_ref).__name__,
                "carrier_field_witness": str(target_ref)[:400],
            },
        )
    try:
        target_evidence = _parse_affected_target(target_ref)
    except (TypeError, ValueError) as exc:
        return _reject_payload_shape(
            "malformed_target_reference",
            (
                "The source-proved definition-child range target reference could not "
                "be converted to a LegalAddress."
            ),
            {
                "target_ref_witness": target_ref[:400],
                "exception_type": type(exc).__name__,
                "exception": str(exc),
            },
        )
    if target is None:
        return _reject_payload_shape(
            "typed_target_carrier_missing",
            (
                "The source-proved definition-child range carrier could not be "
                "paired with the canonical affected LegalAddress; no path-only "
                "parent text patch may acquire replay authority."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": "missing",
                "carrier_field_witness": target_ref[:400],
            },
        )
    if (
        not _typed_root_compatible(target_evidence.root, target.root)
        or target_evidence.path != target.path
    ):
        return _reject_payload_shape(
            "typed_target_carrier_scope_mismatch",
            (
                "The source-proved definition-child range target reference does not "
                "match the canonical affected LegalAddress; lowering cannot "
                "rebuild a parent from the serialized path."
            ),
            {
                "carrier_field": "target_ref",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": legal_address_identity_token(target),
                "target_ref_witness": legal_address_identity_token(target_evidence),
            },
        )
    fragments_raw = definition_child_range.get("fragments")
    if not isinstance(fragments_raw, (list, tuple)) or not fragments_raw:
        return _reject_payload_shape(
            "malformed_fragment_sequence",
            (
                "The source-proved definition-child range carrier lacked a non-empty "
                "ordered fragment sequence; no child patch set may be invented."
            ),
            {
                "fragments_type": type(fragments_raw).__name__,
                "fragments_witness": str(fragments_raw)[:400],
            },
        )
    for fragment_index, fragment in enumerate(fragments_raw):
        if not isinstance(fragment, Mapping):
            return _reject_payload_shape(
                "malformed_fragment_shape",
                (
                    "A source-proved definition-child range fragment was not a "
                    "mapping; no text patch may be synthesized."
                ),
                {
                    "fragment_index": fragment_index,
                    "fragment_type": type(fragment).__name__,
                    "fragment_witness": str(fragment)[:400],
                },
            )
        for field_name in (
            "original",
            "replacement",
            "source_definition_term",
            "source_child_label",
            "rule_id",
        ):
            field_value = fragment.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_fragment_field",
                    (
                        "A source-proved definition-child range fragment carried a "
                        f"missing or non-string {field_name!r} field; replay "
                        "authority must remain withheld from the malformed patch."
                    ),
                    {
                        "fragment_index": fragment_index,
                        "fragment_field": field_name,
                        "fragment_field_type": type(field_value).__name__,
                        "fragment_field_witness": str(field_value)[:400],
                        "fragment_witness": str(fragment)[:400],
                    },
                )
    fragments = tuple(fragments_raw)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="definition_entry_elaboration",
        reason_code="definition_child_range_same_label_payload",
        reason=(
            "UK source substitutes a range of definition child paragraphs "
            "with replacement children carrying the same labels; lowering "
            "emits bounded definition-child text replacements for each child "
            "instead of rewriting the parent provision."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            **{
                key: value
                for key, value in definition_child_range.items()
                if key != "rule_id"
            },
            "typed_target": legal_address_identity_token(target),
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    ops: list[LegalOperation] = []
    for index, fragment in enumerate(fragments):
        text_patch = TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=str(fragment["original"]),
                occurrence=0,
                selection=TextOccurrenceSelection.EACH,
            ),
            replacement=str(fragment["replacement"]),
        )
        rewrite = _uk_text_rewrite_spec(
            fragment_subs=[dict(fragment)],
            text_patch=text_patch,
            op_text_match=str(fragment["original"]),
            op_text_replacement=str(fragment["replacement"]),
            op_text_occurrence=0,
        )
        witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_definition_child_{fragment['source_child_label']}_{index}",
            sequence=sequence,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            payload=None,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [str(definition_child_range["target_ref"])],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=rewrite,
            insertion_anchor_witness=None,
        )
        ops.append(
            LegalOperation(
                op_id=witness.op_id,
                sequence=witness.sequence,
                action=witness.action,
                target=target,
                payload=None,
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(witness),
                text_patch=text_patch,
                witness_rule_id=rule_id,
            )
        )
    return ops


def lower_uk_after_paragraph_insert_single_label(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    after_paragraph_insert: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a source-owned single labelled paragraph insert."""
    if not isinstance(after_paragraph_insert, Mapping):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_carrier_shape",
            reason=(
                "The source-proved single-label carrier was not a mapping; the "
                "lowerer cannot derive an anchor or payload without coercing "
                "an untyped value."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "carrier_type": type(after_paragraph_insert).__name__,
                "carrier_witness": str(after_paragraph_insert)[:400],
            },
        )
        return []
    for field_name in ("section", "subsection", "anchor_label"):
        field_value = after_paragraph_insert.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_CARRIER_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code="malformed_carrier_field",
                reason=(
                    "The source-proved single-label carrier carried a missing or "
                    f"non-string {field_name!r} field; no sibling anchor may be "
                    "synthesized from a coerced value."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                    "carrier_witness": str(after_paragraph_insert)[:400],
                },
            )
            return []
    rule_id = str(
        after_paragraph_insert.get("rule_id")
        or UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_RULE_ID
    )
    parent_path = (
        ("section", str(after_paragraph_insert["section"])),
        ("subsection", str(after_paragraph_insert["subsection"])),
    )
    parent_path_case_normalized = False
    source_parent_path = parent_path
    try:
        parent_coordinate = _typed_parent_coordinate(target, parent_path)
    except ValueError as exc:
        recovered_parent = (
            _casefolded_parent_coordinate(target, parent_path)
            if str(exc) == "typed_target_carrier_scope_mismatch"
            else None
        )
        if recovered_parent is None:
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_CARRIER_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code=str(exc),
                reason=(
                    "The source-proved single-label carrier could not be paired with "
                    "the canonical affected LegalAddress; no path-only parent or "
                    "compartment-crossing target may acquire replay authority."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "carrier_field": "target",
                    "carrier_field_type": type(target).__name__,
                    "carrier_field_witness": (
                        legal_address_identity_token(target) if target is not None else ""
                    ),
                    "expected_parent_path": parent_path,
                },
            )
            return []
        parent_coordinate = recovered_parent
        parent_path = recovered_parent.path
        parent_path_case_normalized = True
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_context_elaboration",
        reason_code=(
            "after_paragraph_insert_single_label_target_case_normalized"
            if parent_path_case_normalized
            else "after_paragraph_insert_single_label"
        ),
        reason=(
            "UK source row inserts one labelled paragraph after an existing "
            "paragraph; lowering emits a typed sibling insert instead of "
            "treating the instruction prose as payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            **{
                key: value
                for key, value in after_paragraph_insert.items()
                if key != "rule_id"
            },
            "typed_parent_target": legal_address_identity_token(parent_coordinate),
            "source_parent_path": source_parent_path,
            "target_path_case_normalized": parent_path_case_normalized,
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    payload = after_paragraph_insert.get("payload")
    payload_witness = str(payload)[:400]
    if not isinstance(payload, Mapping):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_payload_shape",
            reason=(
                "The source-proved single-label paragraph payload was not a "
                "mapping; the lowerer cannot invent a paragraph payload."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_type": type(payload).__name__,
                "payload_witness": payload_witness,
            },
        )
        return []
    for field_name in ("kind", "label", "text", "target_ref"):
        field_value = payload.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code="malformed_payload_field",
                reason=(
                    "The source-proved single-label paragraph payload carried a "
                    f"missing or non-string {field_name!r} field; replay authority "
                    "must remain withheld from the malformed carrier."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "payload_field": field_name,
                    "payload_field_type": type(field_value).__name__,
                    "payload_field_witness": str(field_value)[:400],
                    "payload_witness": payload_witness,
                },
            )
            return []
    payload_kind_text = payload["kind"]
    try:
        payload_kind = IRNodeKind(payload_kind_text)
    except (TypeError, ValueError) as exc:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="unknown_payload_kind",
            reason=(
                "The source-proved single-label paragraph payload carried an "
                "unknown IR node kind; no fallback kind may acquire replay "
                "authority."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_field": "kind",
                "payload_field_type": type(payload_kind_text).__name__,
                "payload_field_witness": str(payload_kind_text)[:400],
                "payload_witness": payload_witness,
                "exception": str(exc),
            },
        )
        return []
    if payload_kind is not IRNodeKind.PARAGRAPH:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="payload_kind_granularity_mismatch",
            reason=(
                "The single-label source family proves a paragraph payload; a "
                f"{payload_kind.value} carrier cannot be lowered at paragraph "
                "granularity."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_field": "kind",
                "payload_field_witness": payload_kind.value,
                "payload_witness": payload_witness,
            },
        )
        return []
    try:
        payload_target_evidence = _parse_affected_target(payload["target_ref"])
        payload_node = irnode_from_dict(dict(payload))
    except (KeyError, TypeError, ValueError) as exc:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_payload_tree",
            reason=(
                "The source-proved single-label paragraph payload could not be "
                "converted into a typed paragraph node or target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_witness": payload_witness,
                "exception_type": type(exc).__name__,
                "exception": str(exc),
            },
        )
        return []
    expected_payload_path = (*parent_path, ("paragraph", str(payload["label"])))
    if (
        not _typed_root_compatible(payload_target_evidence.root, parent_coordinate.root)
        or payload_target_evidence.path != expected_payload_path
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_PARAGRAPH_INSERT_SINGLE_LABEL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="typed_payload_target_scope_mismatch",
            reason=(
                "The serialized source payload target disagrees with the "
                "canonical affected parent/root frame; lowering cannot widen "
                "the inserted paragraph."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_target_witness": legal_address_identity_token(payload_target_evidence),
                "expected_payload_path": expected_payload_path,
            },
        )
        return []
    payload_target = LegalAddress(
        path=expected_payload_path,
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    anchor_target = LegalAddress(
        path=(
            *parent_path,
            ("paragraph", str(after_paragraph_insert["anchor_label"])),
        ),
        ordinals=parent_coordinate.ordinals,
        root=parent_coordinate.root,
    )
    insert_witness = UKLoweredOperationWitness(
        op_id=effect.effect_id,
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=payload_target,
        payload=payload_node,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(payload["target_ref"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=_uk_insertion_anchor_witness(
            _target_anchor_eid(anchor_target),
            anchor_source=rule_id,
        ),
    )
    return [
        LegalOperation(
            op_id=insert_witness.op_id,
            sequence=insert_witness.sequence,
            action=insert_witness.action,
            target=payload_target,
            payload=_payload_with_rewrite_witness(payload_node, insert_witness),
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(insert_witness),
            witness_rule_id=rule_id,
        )
    ]


def lower_uk_after_section_subsection_range_insert_block_amendment(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    after_section_subsection_range_insert: Mapping[str, Any],
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower a source-owned contiguous subsection range insert."""
    if not isinstance(after_section_subsection_range_insert, Mapping):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_CARRIER_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="malformed_carrier_shape",
            reason=(
                "The source-proved subsection-range insertion carrier was not a "
                "mapping; the lowerer cannot derive an anchor or payload range "
                "without coercing an untyped value."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "carrier_type": type(after_section_subsection_range_insert).__name__,
                "carrier_witness": str(after_section_subsection_range_insert)[:400],
            },
        )
        return []
    for field_name in ("section", "anchor_label"):
        field_value = after_section_subsection_range_insert.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_CARRIER_SHAPE_REJECTED_RULE_ID,
                family="source_context_elaboration",
                reason_code="malformed_carrier_field",
                reason=(
                    "The source-proved subsection-range insertion carrier carried "
                    f"a missing or non-string {field_name!r} field; no sibling "
                    "anchor may be synthesized from a coerced value."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                    "carrier_witness": str(after_section_subsection_range_insert)[:400],
                },
            )
            return []
    rule_id = str(
        after_section_subsection_range_insert.get("rule_id")
        or UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_BLOCK_AMENDMENT_RULE_ID
    )
    at_end_single = rule_id == UK_AT_END_SECTION_SUBSECTION_INSERT_BLOCK_AMENDMENT_RULE_ID
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_context_elaboration",
        reason_code=(
            "at_end_section_subsection_insert_block_amendment"
            if at_end_single
            else "after_section_subsection_range_insert_block_amendment"
        ),
        reason=(
            "UK source row inserts labelled subsection payloads after an "
            "existing subsection; lowering emits typed sibling inserts "
            "instead of treating the instruction prose as the target payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in after_section_subsection_range_insert.items()
            if key != "rule_id"
        },
    )
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_AFTER_SECTION_SUBSECTION_RANGE_INSERT_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"at_end_single": at_end_single, **detail},
        )
        return []
    if extracted_el is None:
        return _reject_payload_shape(
            "missing_extracted_source",
            (
                "The source-proved subsection-range insertion carrier had no "
                "extracted amendment payload; no structural sibling may be invented."
            ),
            {"payload_witness": str(after_section_subsection_range_insert)[:400]},
        )
    amendment = next(
        (
            candidate
            for candidate in extracted_el.iter()
            if _tag(candidate) == "BlockAmendment"
        ),
        None,
    )
    if amendment is None:
        return _reject_payload_shape(
            "missing_block_amendment",
            (
                "The source-proved subsection-range insertion carrier did not "
                "contain a BlockAmendment payload; lowering remains blocked."
            ),
            {"source_tag": _tag(extracted_el)},
        )
    payload_children = tuple(child for child in list(amendment) if _tag(child) == "P2")
    expected_labels_raw = after_section_subsection_range_insert.get("payload_labels")
    if not isinstance(expected_labels_raw, (list, tuple)) or not expected_labels_raw:
        return _reject_payload_shape(
            "malformed_payload_labels",
            (
                "The source-proved subsection-range insertion carrier lacked a "
                "non-empty ordered payload-label sequence."
            ),
            {
                "payload_labels_type": type(expected_labels_raw).__name__,
                "payload_labels_witness": str(expected_labels_raw)[:400],
            },
        )
    if any(not isinstance(label, str) or not label.strip() for label in expected_labels_raw):
        return _reject_payload_shape(
            "malformed_payload_labels",
            (
                "The source-proved subsection-range insertion carrier carried a "
                "non-string or empty payload label."
            ),
            {"payload_labels_witness": str(expected_labels_raw)[:400]},
        )
    expected_labels = tuple(expected_labels_raw)
    if not payload_children:
        return _reject_payload_shape(
            "missing_payload_children",
            (
                "The source-proved subsection-range insertion carrier contained "
                "no P2 payload children for its claimed range."
            ),
            {"expected_labels": expected_labels},
        )
    payload_by_label = {
        str(_direct_structural_num(child) or "").strip().strip("()").lower(): child
        for child in payload_children
    }
    if tuple(payload_by_label) != expected_labels:
        return _reject_payload_shape(
            "payload_labels_do_not_match_source",
            (
                "The extracted P2 payload labels do not exactly match the "
                "source-proved ordered subsection range."
            ),
            {
                "expected_labels": expected_labels,
                "actual_labels": tuple(payload_by_label),
            },
        )
    for field_name in ("section", "anchor_label"):
        field_value = after_section_subsection_range_insert.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _reject_payload_shape(
                "malformed_anchor_field",
                (
                    "The source-proved subsection-range insertion carrier carried "
                    f"a missing or non-string {field_name!r} anchor field."
                ),
                {
                    "anchor_field": field_name,
                    "anchor_field_type": type(field_value).__name__,
                    "anchor_field_witness": str(field_value)[:400],
                },
            )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    custom_ops: list[LegalOperation] = []
    preceding_target = _parse_affected_target(
        f"s. {after_section_subsection_range_insert['section']}"
        f"({after_section_subsection_range_insert['anchor_label']})"
    )
    for index, label in enumerate(expected_labels):
        payload_el = payload_by_label[label]
        payload_node = _strip_payload_leading_label(
            _parse_numbered_provision(
                payload_el,
                "body",
                force_active=True,
                pit_date=None,
            )
        )
        target_ref = f"s. {after_section_subsection_range_insert['section']}({label})"
        payload_target = _parse_affected_target(target_ref)
        insert_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_insert_{index}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=payload_target,
            payload=payload_node,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [target_ref],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=None,
            insertion_anchor_witness=_uk_insertion_anchor_witness(
                _target_anchor_eid(preceding_target),
                anchor_source=rule_id,
            ),
        )
        custom_ops.append(
            LegalOperation(
                op_id=insert_witness.op_id,
                sequence=insert_witness.sequence,
                action=insert_witness.action,
                target=payload_target,
                payload=_payload_with_rewrite_witness(payload_node, insert_witness),
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(insert_witness),
                witness_rule_id=rule_id,
            )
        )
        preceding_target = payload_target
    return custom_ops


def lower_uk_source_carried_structured_tail_substitution(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    structured_tail_substitution: Mapping[str, Any],
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower `from X to the end` substitutions carrying labelled children."""
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_STRUCTURED_TAIL_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(structured_tail_substitution)[:400], **detail},
        )
        return []

    if not isinstance(structured_tail_substitution, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-carried structured-tail carrier was not a mapping; "
                "the lowerer cannot derive a payload kind or child sequence."
            ),
            {"carrier_type": type(structured_tail_substitution).__name__},
        )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_SOURCE_CARRIED_STRUCTURED_TAIL_SUBSTITUTION_RULE_ID,
        family="source_context_elaboration",
        reason_code="source_carried_structured_tail_substitution",
        reason=(
            "UK source substitutes a parent text tail with visibly labelled "
            "child paragraphs; lowering emits child replace operations and "
            "records the parent trim selector instead of flattening the child "
            "payload into host text."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in structured_tail_substitution.items()
            if key != "rule_id"
        },
    )
    payload_kind_raw = structured_tail_substitution.get("payload_kind")
    if not isinstance(payload_kind_raw, str) or payload_kind_raw not in {
        "paragraph",
        "item",
    }:
        payloads_raw = structured_tail_substitution.get("payloads")
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_STRUCTURED_TAIL_PAYLOAD_KIND_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code="unknown_payload_kind",
            reason=(
                "The source-carried structured-tail payload kind was absent or "
                "outside the proved paragraph/item vocabulary; the lowerer "
                "cannot default it to paragraph."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "payload_kind_type": type(payload_kind_raw).__name__,
                "payload_kind_witness": str(payload_kind_raw)[:400],
                "payload_count": (
                    len(payloads_raw)
                    if isinstance(payloads_raw, (list, tuple))
                    else 0
                ),
            },
        )
        return []
    payloads_raw = structured_tail_substitution.get("payloads")
    if not isinstance(payloads_raw, (list, tuple)) or not payloads_raw:
        return _reject_payload_shape(
            "malformed_payload_sequence",
            (
                "The source-carried structured-tail carrier lacked a non-empty "
                "ordered payload sequence; no child replacement may be invented."
            ),
            {
                "payloads_type": type(payloads_raw).__name__,
                "payloads_witness": str(payloads_raw)[:400],
            },
        )
    payload_targets: list[LegalAddress] = []
    for payload_index, payload in enumerate(payloads_raw):
        if not isinstance(payload, Mapping):
            return _reject_payload_shape(
                "malformed_payload_shape",
                (
                    "A source-carried structured-tail payload was not a mapping; "
                    "the lowerer cannot create a typed child replacement."
                ),
                {
                    "payload_index": payload_index,
                    "payload_type": type(payload).__name__,
                    "payload_witness": str(payload)[:400],
                },
            )
        for field_name in ("label", "text", "target_ref"):
            field_value = payload.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_payload_field",
                    (
                        "A source-carried structured-tail payload carried a missing "
                        f"or non-string {field_name!r} field; replay authority "
                        "must remain withheld from the malformed carrier."
                    ),
                    {
                        "payload_index": payload_index,
                        "payload_field": field_name,
                        "payload_field_type": type(field_value).__name__,
                        "payload_field_witness": str(field_value)[:400],
                        "payload_witness": str(payload)[:400],
                    },
                )
        try:
            payload_targets.append(_parse_affected_target(payload["target_ref"]))
        except (TypeError, ValueError) as exc:
            return _reject_payload_shape(
                "malformed_payload_target",
                (
                    "A source-carried structured-tail payload carried a target "
                    "reference that could not be converted to a LegalAddress."
                ),
                {
                    "payload_index": payload_index,
                    "payload_target_witness": str(payload["target_ref"])[:400],
                    "exception_type": type(exc).__name__,
                    "exception": str(exc),
                },
            )
    trim_selector = structured_tail_substitution.get("trim_selector")
    source_anchor = structured_tail_substitution.get("source_anchor")
    trim_mode = structured_tail_substitution.get(
        "trim_mode", "from_quoted_text_to_end"
    )
    if (
        not isinstance(trim_selector, str)
        or not trim_selector
        or not isinstance(source_anchor, str)
        or not source_anchor
        or not isinstance(trim_mode, str)
        or not trim_mode
    ):
        return _reject_payload_shape(
            "malformed_trim_selector",
            (
                "The source-carried structured-tail carrier lacked a typed trim "
                "selector, quoted anchor, or range mode; replay authority remains "
                "withheld rather than reconstructed from raw source text."
            ),
            {
                "trim_selector_type": type(trim_selector).__name__,
                "source_anchor_type": type(source_anchor).__name__,
                "trim_mode_type": type(trim_mode).__name__,
            },
        )
    try:
        structured_tail_witness = UKStructuredTailSubstitutionWitness(
            trim_selector=trim_selector,
            source_anchor=source_anchor,
            trim_mode=trim_mode,
        )
    except ValueError as exc:
        return _reject_payload_shape(
            "malformed_trim_selector",
            (
                "The source-carried structured-tail trim carrier failed its "
                "typed validation; replay authority remains withheld."
            ),
            {"exception_type": type(exc).__name__, "exception": str(exc)},
        )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    ops: list[LegalOperation] = []
    for payload_index, (payload, payload_target) in enumerate(
        zip(payloads_raw, payload_targets, strict=True)
    ):
        payload_kind = IRNodeKind.ITEM if payload_kind_raw == "item" else IRNodeKind.PARAGRAPH
        payload_node = IRNode(
            kind=payload_kind,
            label=str(payload["label"]),
            text=str(payload["text"]),
        )
        lowered_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_structured_tail_{payload_index}",
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=payload_target,
            payload=payload_node,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=_uk_target_expansion_witness(
                effect.affected_provisions,
                [str(payload["target_ref"])],
                original_targets_str=[effect.affected_provisions],
            ),
            text_rewrite_witness=None,
            insertion_anchor_witness=None,
            structured_tail_witness=structured_tail_witness,
        )
        ops.append(
            LegalOperation(
                op_id=lowered_witness.op_id,
                sequence=lowered_witness.sequence,
                action=lowered_witness.action,
                target=payload_target,
                payload=_payload_with_rewrite_witness(payload_node, lowered_witness),
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
                witness_rule_id=UK_SOURCE_CARRIED_STRUCTURED_TAIL_SUBSTITUTION_RULE_ID,
            )
        )
    return ops


def lower_uk_source_carried_parent_quoted_child_substitution(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    parent_child_substitution: Mapping[str, Any],
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower parent quoted substitutions carrying visible child paragraphs."""
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_PARENT_QUOTED_CHILD_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"carrier_witness": str(parent_child_substitution)[:400], **detail},
        )
        return []

    if not isinstance(parent_child_substitution, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-carried parent quoted-child carrier was not a mapping; "
                "no parent text patch may be synthesized."
            ),
            {"carrier_type": type(parent_child_substitution).__name__},
        )
    for field_name in ("target_ref", "replacement", "source_anchor"):
        field_value = parent_child_substitution.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _reject_payload_shape(
                "malformed_carrier_field",
                (
                    "The source-carried parent quoted-child carrier carried a "
                    f"missing or non-string {field_name!r} field; no text patch "
                    "may be authorized by coercion."
                ),
                {
                    "carrier_field": field_name,
                    "carrier_field_type": type(field_value).__name__,
                    "carrier_field_witness": str(field_value)[:400],
                },
            )
    try:
        target = _parse_affected_target(parent_child_substitution["target_ref"])
    except (TypeError, ValueError) as exc:
        return _reject_payload_shape(
            "malformed_target_reference",
            (
                "The source-carried parent quoted-child target reference could not "
                "be converted to a LegalAddress."
            ),
            {
                "target_ref_witness": str(parent_child_substitution["target_ref"])[:400],
                "exception_type": type(exc).__name__,
                "exception": str(exc),
            },
        )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_SOURCE_CARRIED_PARENT_QUOTED_CHILD_SUBSTITUTION_RULE_ID,
        family="source_context_elaboration",
        reason_code="source_carried_parent_quoted_child_substitution",
        reason=(
            "UK source substitutes a parent quoted preimage with visibly labelled "
            "child paragraphs; lowering keeps the source-named parent target so "
            "replay can materialize the child carriers from source labels."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in parent_child_substitution.items()
            if key != "rule_id"
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    replacement = parent_child_substitution["replacement"]
    match_text = parent_child_substitution["source_anchor"]
    text_patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(
            match_text=match_text,
            occurrence=0,
            selection=TextOccurrenceSelection.EACH,
        ),
        replacement=replacement,
    )
    text_rewrite = _uk_text_rewrite_spec(
        fragment_subs=[
            {
                "original": match_text,
                "replacement": replacement,
                "rule_id": "uk_effect_source_carried_quoted_text_substitution_text_patch",
            }
        ],
        text_patch=text_patch,
        op_text_match=match_text,
        op_text_replacement=replacement,
        op_text_occurrence=0,
    )
    witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_parent_child_substitution",
        sequence=sequence,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=_uk_target_expansion_witness(
            effect.affected_provisions,
            [str(parent_child_substitution["target_ref"])],
            original_targets_str=[effect.affected_provisions],
        ),
        text_rewrite_witness=text_rewrite,
        insertion_anchor_witness=None,
    )
    return [
        LegalOperation(
            op_id=witness.op_id,
            sequence=witness.sequence,
            action=witness.action,
            target=target,
            payload=None,
            source=src,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(witness),
            text_patch=text_patch,
            witness_rule_id=UK_SOURCE_CARRIED_PARENT_QUOTED_CHILD_SUBSTITUTION_RULE_ID,
        )
    ]


def lower_uk_source_carried_inserted_subsection_child_range_substitution(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    inserted_subsection_child_range_substitution: Mapping[str, Any],
    target: LegalAddress | None,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> list[LegalOperation]:
    """Lower flattened inserted-subsection child-range substitutions."""
    def _reject_payload_shape(
        reason_code: str,
        reason: str,
        detail: dict[str, Any],
    ) -> list[LegalOperation]:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "carrier_witness": str(inserted_subsection_child_range_substitution)[:400],
                **detail,
            },
        )
        return []

    if not isinstance(inserted_subsection_child_range_substitution, Mapping):
        return _reject_payload_shape(
            "malformed_carrier_shape",
            (
                "The source-carried inserted-subsection child-range carrier was "
                "not a mapping; no replacement or repeal range may be synthesized."
            ),
            {"carrier_type": type(inserted_subsection_child_range_substitution).__name__},
        )
    payloads_raw = inserted_subsection_child_range_substitution.get("payloads")
    if not isinstance(payloads_raw, (list, tuple)) or not payloads_raw:
        return _reject_payload_shape(
            "malformed_payload_sequence",
            (
                "The source-carried inserted-subsection child-range carrier lacked "
                "a non-empty ordered replacement payload sequence."
            ),
            {
                "payloads_type": type(payloads_raw).__name__,
                "payloads_witness": str(payloads_raw)[:400],
            },
        )
    trailing_targets_raw = inserted_subsection_child_range_substitution.get(
        "trailing_targets"
    )
    if not isinstance(trailing_targets_raw, (list, tuple)):
        return _reject_payload_shape(
            "malformed_trailing_target_sequence",
            (
                "The source-carried inserted-subsection child-range carrier lacked an "
                "ordered trailing-target sequence; repeal scope cannot be guessed."
            ),
            {
                "trailing_targets_type": type(trailing_targets_raw).__name__,
                "trailing_targets_witness": str(trailing_targets_raw)[:400],
            },
        )
    payload_targets: list[LegalAddress] = []
    for payload_index, payload in enumerate(payloads_raw):
        if not isinstance(payload, Mapping):
            return _reject_payload_shape(
                "malformed_payload_shape",
                (
                    "A source-carried inserted-subsection child-range payload was "
                    "not a mapping; no replacement paragraph may be synthesized."
                ),
                {
                    "payload_index": payload_index,
                    "payload_type": type(payload).__name__,
                    "payload_witness": str(payload)[:400],
                },
            )
        for field_name in ("label", "text", "target"):
            field_value = payload.get(field_name)
            if not isinstance(field_value, str) or not field_value.strip():
                return _reject_payload_shape(
                    "malformed_payload_field",
                    (
                        "A source-carried inserted-subsection child-range payload "
                        f"carried a missing or non-string {field_name!r} field; "
                        "replay authority must remain withheld."
                    ),
                    {
                        "payload_index": payload_index,
                        "payload_field": field_name,
                        "payload_field_type": type(field_value).__name__,
                        "payload_field_witness": str(field_value)[:400],
                        "payload_witness": str(payload)[:400],
                    },
                )
        try:
            payload_targets.append(_address_from_serialized_path(payload["target"]))
        except (TypeError, ValueError) as exc:
            return _reject_payload_shape(
                "malformed_payload_target",
                (
                    "A source-carried inserted-subsection child-range payload target "
                    "could not be converted to a LegalAddress."
                ),
                {
                    "payload_index": payload_index,
                    "payload_target_witness": str(payload["target"])[:400],
                    "exception_type": type(exc).__name__,
                    "exception": str(exc),
                },
            )
    trailing_target_addresses: list[LegalAddress] = []
    for target_index, target_text in enumerate(trailing_targets_raw):
        if not isinstance(target_text, str) or not target_text.strip():
            return _reject_payload_shape(
                "malformed_trailing_target",
                (
                    "A source-carried inserted-subsection child-range trailing target "
                    "was missing or non-string; repeal scope cannot be coerced."
                ),
                {
                    "target_index": target_index,
                    "target_type": type(target_text).__name__,
                    "target_witness": str(target_text)[:400],
                },
            )
        try:
            trailing_target_addresses.append(
                _address_from_serialized_path(target_text)
            )
        except (TypeError, ValueError) as exc:
            return _reject_payload_shape(
                "malformed_trailing_target",
                (
                    "A source-carried inserted-subsection child-range trailing target "
                    "could not be converted to a LegalAddress."
                ),
                {
                    "target_index": target_index,
                    "target_witness": target_text[:400],
                    "exception_type": type(exc).__name__,
                    "exception": str(exc),
                },
            )
    trailing_labels_raw = inserted_subsection_child_range_substitution.get(
        "trailing_labels"
    )
    if not isinstance(trailing_labels_raw, (list, tuple)):
        return _reject_payload_shape(
            "malformed_trailing_label_sequence",
            (
                "The source-carried inserted-subsection child-range carrier lacked "
                "the source-owned trailing paragraph labels needed to bind each "
                "repeal target; labels may not be recovered from display paths."
            ),
            {
                "trailing_labels_type": type(trailing_labels_raw).__name__,
                "trailing_labels_witness": str(trailing_labels_raw)[:400],
            },
        )
    if len(trailing_labels_raw) != len(trailing_targets_raw) or any(
        not isinstance(label, str) or not label.strip()
        for label in trailing_labels_raw
    ):
        return _reject_payload_shape(
            "malformed_trailing_label_sequence",
            (
                "The source-carried inserted-subsection child-range trailing labels "
                "did not have one non-empty label for each repeal target."
            ),
            {
                "trailing_labels_witness": str(trailing_labels_raw)[:400],
                "trailing_target_count": len(trailing_targets_raw),
            },
        )
    section = inserted_subsection_child_range_substitution.get("section")
    parent_subsection = inserted_subsection_child_range_substitution.get(
        "parent_subsection"
    )
    nested_subsection = inserted_subsection_child_range_substitution.get(
        "nested_subsection"
    )
    if not all(
        isinstance(value, str) and value.strip()
        for value in (section, parent_subsection, nested_subsection)
    ):
        return _reject_payload_shape(
            "malformed_parent_coordinate",
            (
                "The source-carried inserted-subsection child-range carrier lacked "
                "a complete typed parent coordinate; no child target may be "
                "reconstructed from an unowned path string."
            ),
            {
                "section_type": type(section).__name__,
                "parent_subsection_type": type(parent_subsection).__name__,
                "nested_subsection_type": type(nested_subsection).__name__,
            },
        )
    parent_path = (
        ("section", str(section)),
        ("subsection", str(parent_subsection)),
    )
    try:
        parent_coordinate = _typed_parent_coordinate(target, parent_path)
    except ValueError as exc:
        return _reject_payload_shape(
            str(exc),
            (
                "The source-carried inserted-subsection child-range carrier could "
                "not be paired with the canonical affected LegalAddress; no "
                "path-only parent or compartment-crossing target may acquire "
                "replay authority."
            ),
            {
                "carrier_field": "target",
                "carrier_field_type": type(target).__name__,
                "carrier_field_witness": (
                    legal_address_identity_token(target) if target is not None else ""
                ),
                "expected_parent_path": parent_path,
            },
        )
    child_prefix = (*parent_path, ("subsection", str(nested_subsection)))
    expected_payload_targets = tuple(
        LegalAddress(
            path=(*child_prefix, ("paragraph", str(payload["label"]))),
            ordinals=parent_coordinate.ordinals,
            root=parent_coordinate.root,
        )
        for payload in payloads_raw
    )
    for payload_index, (evidence_target, expected_target) in enumerate(
        zip(payload_targets, expected_payload_targets, strict=True)
    ):
        if (
            not _typed_root_compatible(evidence_target.root, expected_target.root)
            or evidence_target.path != expected_target.path
            or evidence_target.ordinals != expected_target.ordinals
        ):
            return _reject_payload_shape(
                "typed_payload_target_scope_mismatch",
                (
                    "A source-carried inserted-subsection child-range payload target "
                    "did not remain under the canonical affected parent/root frame; "
                    "lowering cannot widen or reroute the child payload."
                ),
                {
                    "payload_index": payload_index,
                    "payload_target_witness": legal_address_identity_token(evidence_target),
                    "typed_payload_target": legal_address_identity_token(expected_target),
                },
            )
    expected_trailing_targets = tuple(
        LegalAddress(
            path=(*child_prefix, ("paragraph", str(label))),
            ordinals=parent_coordinate.ordinals,
            root=parent_coordinate.root,
        )
        for label in trailing_labels_raw
    )
    for target_index, (evidence_target, expected_target) in enumerate(
        zip(trailing_target_addresses, expected_trailing_targets, strict=True)
    ):
        if (
            not _typed_root_compatible(evidence_target.root, expected_target.root)
            or evidence_target.path != expected_target.path
            or evidence_target.ordinals != expected_target.ordinals
        ):
            return _reject_payload_shape(
                "typed_trailing_target_scope_mismatch",
                (
                    "A source-carried inserted-subsection child-range trailing target "
                    "did not remain under the canonical affected parent/root frame; "
                    "the repeal range cannot be widened or rerouted."
                ),
                {
                    "target_index": target_index,
                    "trailing_target_witness": legal_address_identity_token(evidence_target),
                    "typed_trailing_target": legal_address_identity_token(expected_target),
                },
            )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
        family="source_context_elaboration",
        reason_code="source_carried_inserted_subsection_child_range_substitution",
        reason=(
            "UK source names an affected parent, an inserted subsection, a "
            "bounded paragraph range, and visibly labelled replacement "
            "payloads; lowering emits child replace operations plus explicit "
            "trailing repeals within that source-owned range."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in inserted_subsection_child_range_substitution.items()
            if key != "rule_id"
        },
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        effect.affected_provisions,
        [
            str(payload["target"])
            for payload in payloads_raw
        ]
        + [
            str(target)
            for target in trailing_targets_raw
        ],
        original_targets_str=[effect.affected_provisions],
    )
    ops: list[LegalOperation] = []
    for index, (payload, target) in enumerate(
        zip(payloads_raw, payload_targets, strict=True)
    ):
        payload_node = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=str(payload["label"]),
            text=str(payload["text"]),
        )
        witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_inserted_subsection_child_range_replace_{index}",
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=target,
            payload=payload_node,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=target_expansion_witness,
            text_rewrite_witness=None,
            insertion_anchor_witness=None,
        )
        ops.append(
            LegalOperation(
                op_id=witness.op_id,
                sequence=witness.sequence,
                action=witness.action,
                target=target,
                payload=_payload_with_rewrite_witness(payload_node, witness),
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(witness),
                witness_rule_id=UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
            )
        )
    for index, (target_text, target) in enumerate(
        zip(trailing_targets_raw, trailing_target_addresses, strict=True)
    ):
        witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_inserted_subsection_child_range_repeal_{index}",
            sequence=sequence,
            action=StructuralAction.REPEAL,
            target=target,
            payload=None,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=target_expansion_witness,
            text_rewrite_witness=None,
            insertion_anchor_witness=None,
        )
        ops.append(
            LegalOperation(
                op_id=witness.op_id,
                sequence=witness.sequence,
                action=witness.action,
                target=target,
                payload=None,
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(witness),
                witness_rule_id=UK_SOURCE_CARRIED_INSERTED_SUBSECTION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
            )
        )
    return ops
