"""Independent checker for the regulated-action validity condition.

The checker calls the one parser and then applies the obligations. It does
not trust a caller-supplied value. ``check_ok`` is the clause account for
the pinned tail. It does not consume the coverage atom and it does not
delete ``expiry_strategy_plan_validity_sec_1``.
"""

import hashlib

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.regulated_action_validity.grammar import (
    ANTECEDENT_PHRASE,
    BUDGET_QUALIFIER,
    SENTENCE_1,
    SENTENCE_2,
    SENTENCE_3,
    bind_family_sentence,
    family_sentence_span,
    layout_covers,
    layout_tail,
    lifecycle_owner_rule_id,
    quotation_form,
    sentence_2_span,
    voimassaoloaika_prefilter,
)
from lawvm.finland.regulated_action_validity.types import (
    GRAMMAR_ID,
    NATIVE_ATOM_ID,
    NATIVE_CHANNEL,
    NATIVE_ELEMENT_TEXT,
    NATIVE_REVISION_ID,
    NATIVE_SOURCE_SHA256,
    RETAINED_REGULATED_ACTION_CONDITION,
    Absence,
    AffectedScope,
    CalendarBounds,
    CheckResult,
    CheckStatus,
    CoordinationKind,
    FamilyLabel,
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    InlineMap,
    LifecycleClass,
    ModalityKind,
    Polarity,
    PresentedAttack,
    ProvenanceAccount,
    QualifierClass,
    ReceiveDecision,
    ReferentStatus,
    SemanticValue,
    TEMPORAL_APPLICABILITY_POPULATION,
    TemporalRelationKind,
    TerminalId,
    TextSpan,
    Voice,
)

_REFUSE = frozenset(
    {
        "negation_present",
        "modality_not_permission",
        "exception_present",
        "coordination_mismatch",
        "adjunct_single_verb",
        "referent_swap",
        "qualifier_absent",
        "qualifier_replaced",
        "calendar_token_in_condition",
        "subject_not_witness",
        "actions_not_witness",
        "partition_not_native",
        "forbidden_premise",
        "fabricated_calendar_bounds",
        "instrument_resolved_without_source_id",
        "member_selection",
        "affected_scope_rewritten",
        "nonmember_discharge",
        "empty_or_whole_atom_coverage",
        "grouping_write",
        "helper_input",
        "residual_discharge",
        "discard_sentence_3",
        "producer_checker_mismatch",
        "wrong_atom",
        "wrong_revision",
        "wrong_channel",
        "wrong_sha",
        "quotation_mismatch",
        "source_sha_mismatch",
        "native_inline_not_unique",
        "tail_rebind_mismatch",
        "element_text_mismatch",
        "channel_concatenation",
        "resolved_status_unsupported",
    }
)
_RESIDUAL = frozenset(
    {
        "cue_only",
        "external_condition_unbound",
        "modality_unbound",
        "subject_unbound",
        "actions_unbound",
        "antecedent_missing",
        "antecedent_not_unique",
        "family_sentence_not_unique",
        "partition_failed",
    }
)


def _positive_fields(value: SemanticValue) -> bool:
    actions = value.regulated_actions
    return (
        value.family is FamilyLabel.REGULATED_ACTION_VALIDITY_CONDITION
        and value.regulated_subject.text == "Luonnonhaittakorvausta"
        and tuple(action.lemma for action in actions.actions)
        == ("myöntää", "maksaa")
        and len(actions.actions) == 2
        and all(action.adjunct_attached for action in actions.actions)
        and actions.coordination is CoordinationKind.JA
        and value.modality.kind is ModalityKind.PERMISSION
        and value.modality.polarity is Polarity.AFFIRMATIVE
        and value.modality.voice is Voice.PASSIVE
        and value.modality.cue == "voidaan"
        and value.negation is Polarity.AFFIRMATIVE
        and value.exception is Absence.ABSENT
        and len(value.qualifiers) == 1
        and value.qualifiers[0].text == BUDGET_QUALIFIER
        and value.qualifiers[0].qualifier_class is QualifierClass.BUDGET_LIMIT
        and value.external_condition.predicate_cue == "voimassaoloaikana"
        and value.external_condition.adjunct_span.text.startswith(
            "strategiasuunnitelman "
        )
        and value.referent.source_phrase == "strategiasuunnitelman"
        and value.referent.referent_status is ReferentStatus.SOURCE_DESCRIBED
        and value.referent.instrument_id is None
        and value.referent.antecedent_span is not None
        and value.referent.antecedent_span.text == ANTECEDENT_PHRASE
        and value.temporal_relation.kind
        is TemporalRelationKind.DURING_EXTERNAL_VALIDITY
        and value.temporal_relation.calendar_bounds is CalendarBounds.ABSENT
        and value.affected_scope is AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
        and value.lifecycle_class is LifecycleClass.REGULATED_ACTION_CONDITION
    )


def _extract_native_inline(source_bytes: bytes) -> tuple[str, str] | None:
    root = parse_corpus_xml(source_bytes)
    found: list[tuple[str, str]] = []
    for element in root.iter():
        tag = element.tag
        if not isinstance(tag, str):
            continue
        local = tag.rsplit("}", 1)[-1]
        if local != "i" or element.text != NATIVE_ELEMENT_TEXT:
            continue
        found.append((element.tail or "", element.text or ""))
    if len(found) != 1:
        return None
    return found[0]


def _channel_glued(tail_text: str) -> bool:
    """Element text glued in front of the tail. Not the longer compensation word."""

    prefix = NATIVE_ELEMENT_TEXT
    folded = tail_text.casefold()
    if not folded.startswith(prefix):
        return False
    if len(folded) == len(prefix):
        return True
    return not folded[len(prefix)].isalpha()


def _sibling_element_text_atom(atom_id: str) -> str | None:
    suffix = "|element_tail"
    if not atom_id.endswith(suffix):
        return None
    return f"{atom_id[: -len(suffix)]}|element_text"


def _attack_codes(
    attack: PresentedAttack | None,
    value: SemanticValue | None,
) -> tuple[str, ...]:
    if attack is None:
        return ()
    found: list[str] = []
    if attack.forbidden_premises:
        found.append("forbidden_premise")
    if attack.asserted_calendar_bounds not in (None, "absent"):
        found.append("fabricated_calendar_bounds")
    if attack.asserted_referent_status == ReferentStatus.INSTRUMENT_RESOLVED:
        found.append("instrument_resolved_without_source_id")
    elif (
        attack.asserted_referent_status is not None
        and (
            value is None
            or attack.asserted_referent_status != value.referent.referent_status
        )
    ):
        found.append("resolved_status_unsupported")
    if attack.asserted_instrument_id:
        found.append("instrument_resolved_without_source_id")
    if attack.asserted_members:
        found.append("member_selection")
    if (
        attack.asserted_affected_scope is not None
        and attack.asserted_affected_scope
        != AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
    ):
        found.append("affected_scope_rewritten")
    if attack.asserted_nonmember_discharge:
        found.append("nonmember_discharge")
    if (
        attack.consume_whole_atom
        or attack.empty_coverage
        or attack.proved_irrelevant
    ):
        found.append("empty_or_whole_atom_coverage")
    if attack.grouping_write:
        found.append("grouping_write")
    if attack.helper_return is not None:
        found.append("helper_input")
    if attack.delete_residual:
        found.append("residual_discharge")
    if attack.discard_sentence_3:
        found.append("discard_sentence_3")
    if attack.supplied_value is not None and attack.supplied_value != value:
        found.append("producer_checker_mismatch")
    return tuple(dict.fromkeys(found))


def _binding_codes(
    *,
    tail_text: str,
    revision_id: str,
    atom_id: str,
    channel: str,
    source_sha256: str | None,
    source_bytes: bytes | None,
) -> tuple[str, ...]:
    found: list[str] = []
    if revision_id != NATIVE_REVISION_ID:
        found.append("wrong_revision")
    if atom_id != NATIVE_ATOM_ID:
        found.append("wrong_atom")
    if channel != NATIVE_CHANNEL:
        found.append("wrong_channel")
    if source_sha256 is not None and source_sha256 != NATIVE_SOURCE_SHA256:
        found.append("wrong_sha")
    if not quotation_form(tail_text):
        found.append("quotation_mismatch")
    if source_bytes is not None:
        digest = hashlib.sha256(source_bytes).hexdigest()
        if digest != NATIVE_SOURCE_SHA256:
            found.append("source_sha_mismatch")
        else:
            extracted = _extract_native_inline(source_bytes)
            if extracted is None:
                found.append("native_inline_not_unique")
            else:
                tail, element_text = extracted
                if tail != tail_text:
                    found.append("tail_rebind_mismatch")
                if element_text != NATIVE_ELEMENT_TEXT:
                    found.append("element_text_mismatch")
    return tuple(dict.fromkeys(found))


def _provenance(
    *,
    layout: tuple[TextSpan, ...],
    value: SemanticValue | None,
    revision_id: str,
    atom_id: str,
    channel: str,
    source_sha256: str,
    element_text: str | None,
    consume_sentence_3: bool,
) -> ProvenanceAccount:
    consumed: list[TextSpan] = []
    unconsumed: list[TextSpan] = []
    for span in layout:
        if consume_sentence_3 and span.role == "consumed_sentence_3":
            consumed.append(span)
            continue
        if span.role == "consumed_sentence_3":
            unconsumed.append(
                TextSpan(
                    start=span.start,
                    end=span.end,
                    text=span.text,
                    role="observed_sentence_3",
                    reason="not_consumed",
                )
            )
            continue
        unconsumed.append(span)
    antecedent = None if value is None else value.referent.antecedent_span
    return ProvenanceAccount(
        source_revision_id=revision_id,
        source_sha256=source_sha256,
        atom_id=atom_id,
        channel=channel,
        inline_map=InlineMap(
            tail_atom_id=atom_id,
            element_text_atom_id=_sibling_element_text_atom(atom_id),
            element_text=element_text,
            element_text_consumed=False,
            atom_c_consumed=False,
        ),
        consumed_spans=tuple(consumed),
        unconsumed_spans=tuple(unconsumed),
        antecedent_span=antecedent,
        grammar_id=GRAMMAR_ID,
    )


def _result(
    *,
    check_status: CheckStatus,
    terminal_id: TerminalId | None,
    value: SemanticValue | None,
    provenance: ProvenanceAccount | None,
    violations: tuple[str, ...],
    lifecycle_owner: str | None,
) -> CheckResult:
    return CheckResult(
        check_status=check_status,
        terminal_id=terminal_id,
        value=value,
        provenance=provenance,
        violations=violations,
        grammar_id=GRAMMAR_ID,
        lifecycle_owner_rule_id=lifecycle_owner,
    )


def _parse(
    tail_text: str,
) -> tuple[tuple[TextSpan, ...], SemanticValue | None, tuple[str, ...], str | None]:
    owner = lifecycle_owner_rule_id(tail_text)
    layout = layout_tail(tail_text)
    if not layout_covers(layout, len(tail_text)):
        return layout, None, ("partition_failed",), owner
    if owner is not None:
        return layout, None, (), owner
    if not voimassaoloaika_prefilter(tail_text):
        return layout, None, (), None
    family = family_sentence_span(layout)
    if family is None:
        cue_sentences = [
            span
            for span in layout
            if voimassaoloaika_prefilter(span.text)
            or span.role in {"consumed_sentence_3", "family_sentence"}
        ]
        if len(cue_sentences) != 1:
            return layout, None, ("family_sentence_not_unique",), None
        family = cue_sentences[0]
    if family.text.casefold().lstrip().startswith("tämä "):
        return layout, None, ("lifecycle_subject",), "lifecycle_subject"
    value, violations = bind_family_sentence(
        family.text,
        family.start,
        sentence_2_span(layout),
    )
    if "lifecycle_subject" in violations:
        return layout, None, ("lifecycle_subject",), "lifecycle_subject"
    extra: list[str] = []
    if (
        value is not None
        and _positive_fields(value)
        and not quotation_form(tail_text)
    ):
        extra.append("partition_not_native")
    if quotation_form(tail_text):
        roles = {span.role for span in layout}
        texts = {span.role: span.text for span in layout}
        if (
            texts.get("unconsumed_sentence_1") != SENTENCE_1
            or texts.get("unconsumed_sentence_2") != SENTENCE_2
            or texts.get("consumed_sentence_3") != SENTENCE_3
            or "unconsumed_sentence_1" not in roles
            or "unconsumed_sentence_2" not in roles
        ):
            extra.append("partition_failed")
    return layout, value, tuple(dict.fromkeys((*violations, *extra))), None


def check_regulated_action_validity_condition(
    *,
    tail_text: str,
    revision_id: str,
    atom_id: str,
    channel: str,
    source_sha256: str | None = None,
    source_bytes: bytes | None = None,
    attack: PresentedAttack | None = None,
    strict: bool = False,
) -> CheckResult:
    """Recompute the clause account from the tail and the pinned grammar."""

    if GRAMMAR_ID == "":
        raise ValueError("regulated-action grammar id is empty")
    layout, value, parsed, owner = _parse(tail_text)
    element_text = None
    if source_bytes is not None:
        digest = hashlib.sha256(source_bytes).hexdigest()
        if digest == NATIVE_SOURCE_SHA256:
            extracted = _extract_native_inline(source_bytes)
            if extracted is not None and extracted[0] == tail_text:
                element_text = extracted[1]
    recorded_sha = source_sha256 or ""
    if owner is not None and not quotation_form(tail_text):
        provenance = _provenance(
            layout=layout,
            value=None,
            revision_id=revision_id,
            atom_id=atom_id,
            channel=channel,
            source_sha256=recorded_sha,
            element_text=element_text,
            consume_sentence_3=False,
        )
        return _result(
            check_status=CheckStatus.CHECK_REJECT,
            terminal_id=TerminalId.T_RAV_NOT_FAMILY,
            value=None,
            provenance=provenance,
            violations=("lifecycle_owner_keeps_span",),
            lifecycle_owner=owner,
        )
    codes = list(parsed)
    codes.extend(
        _attack_codes(attack, value)
    )
    positive = (
        value is not None
        and _positive_fields(value)
        and quotation_form(tail_text)
        and not any(code in _REFUSE or code in _RESIDUAL for code in parsed)
    )
    native_identity = (
        revision_id == NATIVE_REVISION_ID
        and atom_id == NATIVE_ATOM_ID
        and channel == NATIVE_CHANNEL
    )
    if (
        positive
        or quotation_form(tail_text)
        or native_identity
        or source_bytes is not None
        or source_sha256 == NATIVE_SOURCE_SHA256
    ):
        codes.extend(
            _binding_codes(
                tail_text=tail_text,
                revision_id=revision_id,
                atom_id=atom_id,
                channel=channel,
                source_sha256=source_sha256,
                source_bytes=source_bytes,
            )
        )
    if _channel_glued(tail_text):
        codes.append("channel_concatenation")
    violations = tuple(dict.fromkeys(codes))
    refuse = any(code in _REFUSE for code in violations)
    residual = any(code in _RESIDUAL for code in violations)
    checked = positive and not violations
    if checked:
        status = CheckStatus.CHECK_OK
        terminal = TerminalId.T_RAV_CHECKED
        recorded_sha = NATIVE_SOURCE_SHA256
    elif refuse or (not residual and violations):
        status = CheckStatus.CHECK_REJECT
        terminal = TerminalId.T_RAV_REFUSE
    elif residual or voimassaoloaika_prefilter(tail_text):
        status = CheckStatus.CHECK_RESIDUAL
        terminal = TerminalId.T_RAV_RESIDUAL
        if not violations:
            violations = ("unbound_required_field",)
    else:
        status = CheckStatus.NOT_CANDIDATE
        terminal = None
        value = None
    if strict and status is CheckStatus.CHECK_RESIDUAL:
        status = CheckStatus.CHECK_REJECT
        terminal = TerminalId.T_RAV_REFUSE
        violations = tuple(
            dict.fromkeys((*violations, "strict_mode_residual_rejected"))
        )
    provenance = _provenance(
        layout=layout,
        value=value,
        revision_id=revision_id,
        atom_id=atom_id,
        channel=channel,
        source_sha256=recorded_sha,
        element_text=element_text,
        consume_sentence_3=status is CheckStatus.CHECK_OK,
    )
    if status is CheckStatus.CHECK_OK:
        consumed_text = tuple(span.text for span in provenance.consumed_spans)
        unconsumed_roles = {span.role for span in provenance.unconsumed_spans}
        if (
            consumed_text != (SENTENCE_3,)
            or "unconsumed_sentence_1" not in unconsumed_roles
            or "unconsumed_sentence_2" not in unconsumed_roles
            or not layout_covers(
                tuple(
                    sorted(
                        (
                            *provenance.consumed_spans,
                            *provenance.unconsumed_spans,
                        ),
                        key=lambda span: span.start,
                    )
                ),
                len(tail_text),
            )
        ):
            status = CheckStatus.CHECK_REJECT
            terminal = TerminalId.T_RAV_REFUSE
            violations = tuple(
                dict.fromkeys((*violations, "partition_failed"))
            )
            provenance = _provenance(
                layout=layout,
                value=value,
                revision_id=revision_id,
                atom_id=atom_id,
                channel=channel,
                source_sha256=recorded_sha,
                element_text=element_text,
                consume_sentence_3=False,
            )
    return _result(
        check_status=status,
        terminal_id=terminal,
        value=value if status is not CheckStatus.NOT_CANDIDATE else None,
        provenance=provenance,
        violations=violations,
        lifecycle_owner=owner,
    )


def _decision(
    *,
    classification: str | None,
    refused: bool,
    violations: tuple[str, ...],
    grouping_write: bool = False,
) -> ReceiveDecision:
    return ReceiveDecision(
        retained_classification=classification,
        grouping_write=grouping_write,
        consumes_atom=False,
        emits_expiry_instant=False,
        emits_commencement_instant=False,
        selects_members=(),
        refused=refused,
        violations=violations,
    )


def receive_regulated_action_condition(
    *,
    tail_text: str,
    revision_id: str,
    atom_id: str,
    channel: str,
    relation_id: str,
    source_sha256: str | None = None,
    source_bytes: bytes | None = None,
    presented: object | None = None,
    attack: PresentedAttack | None = None,
    strict: bool = False,
) -> ReceiveDecision:
    """Accept a recomputed ``check_ok`` on the temporal relation only.

    A presented object that is not the recomputed result is refused. The
    grouping relation is not written. Retention does not consume the atom,
    emit an instant, or select a fragment member.
    """

    if presented is not None and not isinstance(presented, CheckResult):
        return _decision(
            classification=None,
            refused=True,
            violations=("wrong_kind",),
        )
    recomputed = check_regulated_action_validity_condition(
        tail_text=tail_text,
        revision_id=revision_id,
        atom_id=atom_id,
        channel=channel,
        source_sha256=source_sha256,
        source_bytes=source_bytes,
        attack=attack,
        strict=strict,
    )
    if presented is not None and presented != recomputed:
        return _decision(
            classification=None,
            refused=True,
            violations=("foreign_or_rehash",),
        )
    if relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION:
        return _decision(
            classification=None,
            refused=recomputed.check_status is CheckStatus.CHECK_REJECT,
            violations=recomputed.violations,
            grouping_write=False,
        )
    if relation_id != TEMPORAL_APPLICABILITY_POPULATION:
        return _decision(
            classification=None,
            refused=True,
            violations=("relation_not_received",),
        )
    provenance = recomputed.provenance
    if (
        recomputed.check_status is not CheckStatus.CHECK_OK
        or recomputed.grammar_id != GRAMMAR_ID
        or provenance is None
        or provenance.grammar_id != GRAMMAR_ID
        or provenance.atom_id != atom_id
        or provenance.source_revision_id != revision_id
        or provenance.channel != channel
        or recomputed.value is None
        or recomputed.value.lifecycle_class
        is not LifecycleClass.REGULATED_ACTION_CONDITION
        or recomputed.value.affected_scope
        is not AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
        or recomputed.value.temporal_relation.calendar_bounds
        is not CalendarBounds.ABSENT
    ):
        return _decision(
            classification=None,
            refused=recomputed.check_status is CheckStatus.CHECK_REJECT,
            violations=recomputed.violations,
        )
    consumed = provenance.consumed_spans
    unconsumed_roles = {span.role for span in provenance.unconsumed_spans}
    if (
        len(consumed) != 1
        or consumed[0].text != SENTENCE_3
        or "unconsumed_sentence_1" not in unconsumed_roles
        or "unconsumed_sentence_2" not in unconsumed_roles
        or provenance.inline_map.element_text_consumed
        or provenance.inline_map.atom_c_consumed
    ):
        return _decision(
            classification=None,
            refused=True,
            violations=("partition_not_received",),
        )
    return _decision(
        classification=RETAINED_REGULATED_ACTION_CONDITION,
        refused=False,
        violations=(),
    )
