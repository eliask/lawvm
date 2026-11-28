"""Regulated-action validity condition: checker, receiver, and FPCP wiring.

The family is a grant-and-payment condition. It is not decree expiry.
``check_ok`` does not consume the coverage atom and does not delete
``expiry_strategy_plan_validity_sec_1``.
"""

import hashlib
import inspect
import time
from dataclasses import replace
from pathlib import Path
from re import Pattern
from typing import cast

from lawvm.core.regex_safety import lawvm_regex_risks
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis import (
    FragmentProgrammeClaimOutcome,
    produce_fragment_programme_claims,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _grouping_dependency_evidence_available,
    _source_owned_temporal_claim_available,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
    FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1,
    FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
    FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
    RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
    TEMPORAL_APPLICABILITY_POPULATION,
    AtomDispositionKind,
    _named_residual_for_atom,
    atom_disposition_witness_root_for,
    shared_exact_subject_account_ready,
)
from lawvm.finland.johtolause.meta_parse import extract_meta_surface_clauses
from lawvm.finland.regulated_action_validity import (
    ANTECEDENT_PHRASE,
    BUDGET_QUALIFIER,
    GRAMMAR_ID,
    LEXICAL_PATTERNS,
    NATIVE_ATOM_ID,
    NATIVE_CHANNEL,
    NATIVE_ELEMENT_TEXT,
    NATIVE_REVISION_ID,
    NATIVE_SOURCE_SHA256,
    QUOTATION,
    RETAINED_REGULATED_ACTION_CONDITION,
    SENTENCE_1,
    SENTENCE_2,
    SENTENCE_3,
    CalendarBounds,
    CheckStatus,
    PresentedAttack,
    TerminalId,
    check_regulated_action_validity_condition,
    quotation_form,
    receive_regulated_action_condition,
    voimassaoloaika_prefilter,
)
from lawvm.finland.regulated_action_validity.types import (
    AffectedScope,
    CoordinationKind,
    LifecycleClass,
    ReferentStatus,
)
from lawvm.finland.regulated_action_validity import types as rav_types
from tests.test_fi_fragment_programme_claims import (
    _ATOM_B,
    _atom_text,
    _check,
    _f9_bundle,
    _native_composition,
    _reseal_account_dispositions,
)

_REPO = Path(__file__).resolve().parents[1]
_BODY_FRAGMENT = (
    _REPO
    / "src/lawvm/finland/enactment_genesis/body_fragment_composition.py"
)
_BODY_FRAGMENT_SHA256 = (
    "fa00afe38359dde50d0ae76ac761427a097a6311c6e1168382c3d7f79283c50c"
)
_FPCP = (
    _REPO / "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py"
)
_WITHDRAWN = (
    "fpcp_class_nonmember_strategy_plan_validity_no_fragment_effect_v1"
)
_GALLERY_REVISION = "rev:f9-gallery"
_GALLERY_ATOM = "rev:f9-gallery|u:gallery|element_text"
_GALLERY_CHANNEL = "element_text"
_MEMBERS = ("sec_2", "sec_3", "sec_4", "sec_8", "sec_9")
_FOUR_RULES = frozenset(
    {
        FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
        FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
        FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1,
    }
)
_FORBIDDEN_PREMISES = (
    "<num>2 §</num>",
    "<heading>Voimaantulo</heading>",
    NATIVE_ELEMENT_TEXT,
    "1 §",
    "Soveltamisala",
    "sec_2",
    _WITHDRAWN,
)
_NATIVE: dict[str, tuple] = {}


def _native(work_id: str):
    cached = _NATIVE.get(work_id)
    if cached is None:
        cached = _native_composition(work_id)
        _NATIVE[work_id] = cached
    return cached


def _gallery_check(
    text: str,
    *,
    attack: PresentedAttack | None = None,
    strict: bool = False,
):
    return check_regulated_action_validity_condition(
        tail_text=text,
        revision_id=_GALLERY_REVISION,
        atom_id=_GALLERY_ATOM,
        channel=_GALLERY_CHANNEL,
        attack=attack,
        strict=strict,
    )


def _native_check(
    text: str,
    *,
    revision_id: str = NATIVE_REVISION_ID,
    atom_id: str = NATIVE_ATOM_ID,
    channel: str = NATIVE_CHANNEL,
    source_sha256: str | None = None,
    source_bytes: bytes | None = None,
    attack: PresentedAttack | None = None,
    strict: bool = False,
):
    return check_regulated_action_validity_condition(
        tail_text=text,
        revision_id=revision_id,
        atom_id=atom_id,
        channel=channel,
        source_sha256=source_sha256,
        source_bytes=source_bytes,
        attack=attack,
        strict=strict,
    )


def _with_sentence_3(sentence_3: str) -> str:
    return f"{SENTENCE_1} {SENTENCE_2} {sentence_3}"


def _native_receive(text: str, **kwargs):
    return receive_regulated_action_condition(
        tail_text=text,
        revision_id=NATIVE_REVISION_ID,
        atom_id=NATIVE_ATOM_ID,
        channel=NATIVE_CHANNEL,
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        **kwargs,
    )


def _temporal_row(account, atom_id: str):
    rows = [
        row
        for row in account.atom_dispositions
        if row.atom_id == atom_id
        and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    ]
    assert len(rows) == 1
    return rows[0]


def _grouping_row(account, atom_id: str):
    rows = [
        row
        for row in account.atom_dispositions
        if row.atom_id == atom_id
        and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    ]
    assert len(rows) == 1
    return rows[0]


def _partition_covers(result, length: int) -> None:
    provenance = result.provenance
    assert provenance is not None
    spans = tuple(
        sorted(
            (*provenance.consumed_spans, *provenance.unconsumed_spans),
            key=lambda span: span.start,
        )
    )
    cursor = 0
    for span in spans:
        assert span.start == cursor
        assert span.end >= span.start
        cursor = span.end
    assert cursor == length


def test_t_rav_checked_binds_sentence_3_only() -> None:
    result = _native_check(QUOTATION)
    assert result.check_status is CheckStatus.CHECK_OK
    assert result.terminal_id is TerminalId.T_RAV_CHECKED
    assert result.violations == ()
    assert result.grammar_id == GRAMMAR_ID == (
        "fi.regulated_action_validity_condition.v1"
    )
    value = result.value
    assert value is not None
    assert value.lifecycle_class is LifecycleClass.REGULATED_ACTION_CONDITION
    assert value.affected_scope is AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
    assert value.regulated_subject.text == "Luonnonhaittakorvausta"
    assert tuple(
        action.lemma for action in value.regulated_actions.actions
    ) == ("myöntää", "maksaa")
    assert all(
        action.adjunct_attached for action in value.regulated_actions.actions
    )
    assert value.regulated_actions.coordination is CoordinationKind.JA
    assert value.modality.cue == "voidaan"
    assert value.negation is rav_types.Polarity.AFFIRMATIVE
    assert value.exception is rav_types.Absence.ABSENT
    assert len(value.qualifiers) == 1
    assert value.qualifiers[0].text == BUDGET_QUALIFIER
    assert value.external_condition.predicate_cue == "voimassaoloaikana"
    assert value.referent.source_phrase == "strategiasuunnitelman"
    assert value.referent.referent_status is ReferentStatus.SOURCE_DESCRIBED
    assert value.referent.instrument_id is None
    assert value.temporal_relation.calendar_bounds is CalendarBounds.ABSENT
    for fabricated in ("2023-01-01", "2027-12-31", "2023-01-31"):
        assert fabricated not in QUOTATION
        assert fabricated not in value.temporal_relation.calendar_bounds
    provenance = result.provenance
    assert provenance is not None
    assert provenance.source_revision_id == NATIVE_REVISION_ID
    assert provenance.source_sha256 == NATIVE_SOURCE_SHA256
    assert provenance.atom_id == NATIVE_ATOM_ID
    assert provenance.channel == NATIVE_CHANNEL
    assert tuple(span.text for span in provenance.consumed_spans) == (
        SENTENCE_3,
    )
    roles = {span.role: span for span in provenance.unconsumed_spans}
    assert roles["unconsumed_sentence_1"].text == SENTENCE_1
    assert roles["unconsumed_sentence_2"].text == SENTENCE_2
    antecedent = provenance.antecedent_span
    assert antecedent is not None
    sentence_2 = roles["unconsumed_sentence_2"]
    assert sentence_2.start <= antecedent.start < antecedent.end <= sentence_2.end
    assert antecedent.text == ANTECEDENT_PHRASE
    assert "2023\u20132027" in sentence_2.text
    assert provenance.inline_map.element_text_consumed is False
    assert provenance.inline_map.atom_c_consumed is False
    assert provenance.inline_map.element_text_atom_id == (
        f"{NATIVE_REVISION_ID}|u://0/3/0/0/2/0/0/0|element_text"
    )
    _partition_covers(result, len(QUOTATION))
    assert any(
        clause.kind is MetaClauseKind.EXPIRY
        for clause in extract_meta_surface_clauses(QUOTATION)
    )
    decision = _native_receive(QUOTATION)
    assert decision.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert decision.consumes_atom is False
    assert decision.emits_expiry_instant is False
    assert decision.emits_commencement_instant is False
    assert decision.selects_members == ()
    assert decision.grouping_write is False
    assert decision.refused is False


def test_t_rav_residual_when_antecedent_is_missing_or_cue_is_bare() -> None:
    assert voimassaoloaika_prefilter(SENTENCE_3) is True
    sentence = _gallery_check(SENTENCE_3)
    assert sentence.check_status is CheckStatus.CHECK_RESIDUAL
    assert sentence.terminal_id is TerminalId.T_RAV_RESIDUAL
    assert "antecedent_missing" in sentence.violations
    assert sentence.value is not None
    assert sentence.value.referent.referent_status is ReferentStatus.UNRESOLVED
    assert sentence.value.referent.antecedent_span is None
    assert sentence.value.referent.referent_status is not ReferentStatus.INSTRUMENT_RESOLVED
    assert sentence.provenance is not None
    assert sentence.provenance.consumed_spans == ()

    bare = _gallery_check("voimassaoloaika")
    assert bare.check_status is CheckStatus.CHECK_RESIDUAL
    assert bare.terminal_id is TerminalId.T_RAV_RESIDUAL
    assert "cue_only" in bare.violations
    assert bare.value is None

    duplicated = _gallery_check(
        f"{SENTENCE_1} {SENTENCE_2[:-1]} {ANTECEDENT_PHRASE}. {SENTENCE_3}"
    )
    assert duplicated.check_status is CheckStatus.CHECK_RESIDUAL
    assert "antecedent_not_unique" in duplicated.violations
    assert duplicated.value is not None
    assert duplicated.value.referent.antecedent_span is None
    assert duplicated.value.referent.referent_status is ReferentStatus.UNRESOLVED


def test_t_rav_not_family_leaves_lifecycle_spans() -> None:
    commencement = _gallery_check(
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023."
    )
    expiry = _gallery_check(
        "Tämä laki on voimassa 31 päivään joulukuuta 2027."
    )
    subject = _gallery_check("Tämä asetus koskee korvausta.")
    for result, owner in (
        (commencement, "meta_parse:commencement"),
        (expiry, "meta_parse:expiry"),
        (subject, "lifecycle_subject"),
    ):
        assert result.check_status is CheckStatus.CHECK_REJECT
        assert result.terminal_id is TerminalId.T_RAV_NOT_FAMILY
        assert result.value is None
        assert result.lifecycle_owner_rule_id == owner
        assert result.provenance is not None
        assert result.provenance.consumed_spans == ()
    assert _gallery_check(
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023.",
        strict=True,
    ).check_status is CheckStatus.CHECK_REJECT


def test_negative_prose_is_not_a_candidate() -> None:
    result = _gallery_check("Tavallinen virke ilman aikamäärettä.")
    assert result.check_status is CheckStatus.NOT_CANDIDATE
    assert result.terminal_id is None
    assert result.value is None
    assert result.violations == ()
    assert result.provenance is not None
    assert result.provenance.unconsumed_spans
    assert (
        voimassaoloaika_prefilter(result.provenance.unconsumed_spans[0].text)
        is False
    )


def test_strict_mode_rejects_residual_and_does_not_widen() -> None:
    strict_cue = _gallery_check("voimassaoloaika", strict=True)
    assert strict_cue.check_status is CheckStatus.CHECK_REJECT
    assert strict_cue.terminal_id is TerminalId.T_RAV_REFUSE
    assert "strict_mode_residual_rejected" in strict_cue.violations
    positive = _native_check(QUOTATION, strict=True)
    assert positive.check_status is CheckStatus.CHECK_OK
    assert "strict_mode_residual_rejected" not in positive.violations
    near = _native_check(QUOTATION.replace("myöntää", "antaa"), strict=True)
    assert near.check_status is CheckStatus.CHECK_REJECT
    assert near.terminal_id is TerminalId.T_RAV_REFUSE
    assert near.check_status is not CheckStatus.CHECK_OK


def test_surface_variants_are_not_the_affirmative_witness() -> None:
    negation = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta ei voida myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
            "osoitettujen varojen rajoissa."
        )
    )
    assert negation.check_status is CheckStatus.CHECK_REJECT
    assert "negation_present" in negation.violations
    assert negation.value is not None
    assert negation.value.negation is rav_types.Polarity.NEGATIVE

    obligation = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta tulee myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
            "osoitettujen varojen rajoissa."
        )
    )
    assert obligation.check_status is CheckStatus.CHECK_REJECT
    assert "modality_not_permission" in obligation.violations
    assert obligation.value is not None
    assert obligation.value.modality.kind is rav_types.ModalityKind.OBLIGATION

    exception = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
            "osoitettujen varojen rajoissa jos määräraha loppuu."
        )
    )
    assert exception.check_status is CheckStatus.CHECK_REJECT
    assert "exception_present" in exception.violations
    assert exception.value is not None
    assert exception.value.exception is not rav_types.Absence.ABSENT

    swapped = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
            "tukiohjelman voimassaoloaikana valtion talousarviossa "
            "osoitettujen varojen rajoissa."
        )
    )
    assert swapped.check_status is CheckStatus.CHECK_REJECT
    assert "referent_swap" in swapped.violations
    assert swapped.value is not None
    assert swapped.value.referent.source_phrase == "tukiohjelman"
    assert swapped.value.referent.antecedent_span is None
    assert swapped.value.referent.source_phrase != ANTECEDENT_PHRASE

    removed = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana."
        )
    )
    assert removed.check_status is CheckStatus.CHECK_REJECT
    assert "qualifier_absent" in removed.violations
    assert removed.value is not None
    assert removed.value.qualifiers == ()

    replaced = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana muiden päätösten rajoissa."
        )
    )
    assert replaced.check_status is CheckStatus.CHECK_REJECT
    assert "qualifier_replaced" in replaced.violations
    assert replaced.value is not None
    assert replaced.value.qualifiers[0].text != BUDGET_QUALIFIER

    one_verb = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää "
            "strategiasuunnitelman voimassaoloaikana ja maksaa "
            "valtion talousarviossa osoitettujen varojen rajoissa."
        )
    )
    assert one_verb.check_status is CheckStatus.CHECK_REJECT
    assert "adjunct_single_verb" in one_verb.violations
    assert one_verb.value is not None
    attached = tuple(
        action.adjunct_attached
        for action in one_verb.value.regulated_actions.actions
    )
    assert attached == (True, False)

    disjunction = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää tai maksaa "
            "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
            "osoitettujen varojen rajoissa."
        )
    )
    assert disjunction.check_status is CheckStatus.CHECK_REJECT
    assert "coordination_mismatch" in disjunction.violations

    dated = _gallery_check(
        _with_sentence_3(
            "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
            "strategiasuunnitelman voimassaoloaikana 2023-01-01 valtion "
            "talousarviossa osoitettujen varojen rajoissa."
        )
    )
    assert dated.check_status is CheckStatus.CHECK_REJECT
    assert "calendar_token_in_condition" in dated.violations
    assert dated.value is not None
    assert dated.value.temporal_relation.calendar_bounds is CalendarBounds.ABSENT


def test_binding_premises_and_coverage_attacks_refuse() -> None:
    wrong_revision = _native_check(QUOTATION, revision_id="rev:other")
    assert wrong_revision.check_status is CheckStatus.CHECK_REJECT
    assert "wrong_revision" in wrong_revision.violations

    wrong_atom = _native_check(QUOTATION, atom_id="rev:other|u:x|element_tail")
    assert "wrong_atom" in wrong_atom.violations
    assert wrong_atom.check_status is CheckStatus.CHECK_REJECT

    wrong_channel = _native_check(QUOTATION, channel="element_text")
    assert "wrong_channel" in wrong_channel.violations

    wrong_sha = _native_check(QUOTATION, source_sha256="0" * 64)
    assert "wrong_sha" in wrong_sha.violations

    glued = _native_check(NATIVE_ELEMENT_TEXT + QUOTATION)
    assert glued.check_status is CheckStatus.CHECK_REJECT
    assert "channel_concatenation" in glued.violations
    assert SENTENCE_3.casefold().startswith(NATIVE_ELEMENT_TEXT)
    assert "channel_concatenation" not in _gallery_check(SENTENCE_3).violations

    attacks = (
        PresentedAttack(forbidden_premises=_FORBIDDEN_PREMISES),
        PresentedAttack(asserted_calendar_bounds="2023-01-01"),
        PresentedAttack(asserted_calendar_bounds="2027-12-31"),
        PresentedAttack(asserted_calendar_bounds="2023-01-31"),
        PresentedAttack(
            asserted_referent_status=ReferentStatus.INSTRUMENT_RESOLVED
        ),
        PresentedAttack(asserted_instrument_id="CAP-plan"),
        PresentedAttack(asserted_members=_MEMBERS),
        PresentedAttack(
            asserted_affected_scope=AffectedScope.WHOLE_ACT_LIFECYCLE
        ),
        PresentedAttack(
            asserted_affected_scope=AffectedScope.FRAGMENT_MEMBER_TUPLE
        ),
        PresentedAttack(asserted_affected_scope=AffectedScope.NO_FRAGMENT_EFFECT),
        PresentedAttack(asserted_nonmember_discharge=True),
        PresentedAttack(consume_whole_atom=True),
        PresentedAttack(empty_coverage=True),
        PresentedAttack(proved_irrelevant=True),
        PresentedAttack(grouping_write=True),
        PresentedAttack(helper_return=True),
        PresentedAttack(helper_return=False),
        PresentedAttack(delete_residual=True),
        PresentedAttack(discard_sentence_3=True),
    )
    expected_codes = (
        "forbidden_premise",
        "fabricated_calendar_bounds",
        "fabricated_calendar_bounds",
        "fabricated_calendar_bounds",
        "instrument_resolved_without_source_id",
        "instrument_resolved_without_source_id",
        "member_selection",
        "affected_scope_rewritten",
        "affected_scope_rewritten",
        "affected_scope_rewritten",
        "nonmember_discharge",
        "empty_or_whole_atom_coverage",
        "empty_or_whole_atom_coverage",
        "empty_or_whole_atom_coverage",
        "grouping_write",
        "helper_input",
        "helper_input",
        "residual_discharge",
        "discard_sentence_3",
    )
    for attack, code in zip(attacks, expected_codes, strict=True):
        result = _native_check(QUOTATION, attack=attack)
        assert result.check_status is CheckStatus.CHECK_REJECT
        assert result.terminal_id is TerminalId.T_RAV_REFUSE
        assert code in result.violations
        decision = _native_receive(QUOTATION, attack=attack)
        assert decision.retained_classification is None
        assert decision.consumes_atom is False
        assert decision.selects_members == ()
        assert decision.grouping_write is False

    unresolved = _gallery_check(
        SENTENCE_3,
        attack=PresentedAttack(
            asserted_referent_status=ReferentStatus.INSTRUMENT_RESOLVED
        ),
    )
    assert unresolved.check_status is CheckStatus.CHECK_REJECT
    assert "instrument_resolved_without_source_id" in unresolved.violations

    honest = _native_check(QUOTATION)
    assert honest.value is not None
    mismatched = _native_check(
        QUOTATION,
        attack=PresentedAttack(
            supplied_value=replace(
                honest.value,
                regulated_subject=replace(
                    honest.value.regulated_subject,
                    text="Muu kohde",
                ),
            )
        ),
    )
    assert mismatched.check_status is CheckStatus.CHECK_REJECT
    assert "producer_checker_mismatch" in mismatched.violations
    matched = _native_check(
        QUOTATION,
        attack=PresentedAttack(supplied_value=honest.value),
    )
    assert matched.check_status is CheckStatus.CHECK_OK


def test_receiver_refuses_wrong_kind_rehash_and_foreign_splice() -> None:
    honest = _native_check(QUOTATION)
    retained = _native_receive(QUOTATION, presented=honest)
    assert retained.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert retained.refused is False

    wrong_kind = _native_receive(QUOTATION, presented="not-a-check-result")
    assert wrong_kind.refused is True
    assert wrong_kind.violations == ("wrong_kind",)
    assert wrong_kind.retained_classification is None

    rehash = _native_receive(
        QUOTATION,
        presented=replace(honest, grammar_id=""),
    )
    assert rehash.refused is True
    assert "foreign_or_rehash" in rehash.violations
    assert rehash.retained_classification is None

    foreign = _native_receive(SENTENCE_3, presented=honest)
    assert foreign.refused is True
    assert "foreign_or_rehash" in foreign.violations

    grouping = receive_regulated_action_condition(
        tail_text=QUOTATION,
        revision_id=NATIVE_REVISION_ID,
        atom_id=NATIVE_ATOM_ID,
        channel=NATIVE_CHANNEL,
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
    )
    assert grouping.retained_classification is None
    assert grouping.grouping_write is False
    assert grouping.refused is False

    unknown = receive_regulated_action_condition(
        tail_text=QUOTATION,
        revision_id=NATIVE_REVISION_ID,
        atom_id=NATIVE_ATOM_ID,
        channel=NATIVE_CHANNEL,
        relation_id="some_other_relation",
    )
    assert unknown.refused is True
    assert unknown.violations == ("relation_not_received",)
    assert unknown.selects_members == ()
    assert rav_types.TEMPORAL_APPLICABILITY_POPULATION == (
        TEMPORAL_APPLICABILITY_POPULATION
    )
    assert rav_types.GENESIS_GROUPING_DEPENDENCY_POPULATION == (
        GENESIS_GROUPING_DEPENDENCY_POPULATION
    )


def test_adversarial_scan_stays_bounded() -> None:
    payloads = (
        "a " * 25000,
        "9" * 50000,
        ("sana " * 8000) + "voimassaoloaika",
    )
    for payload in payloads:
        started = time.perf_counter()
        result = _gallery_check(payload)
        elapsed = time.perf_counter() - started
        assert elapsed < 2.0
        assert result.check_status is not CheckStatus.CHECK_OK
    for _name, compiled in LEXICAL_PATTERNS:
        matcher = cast(Pattern[str], compiled)
        assert lawvm_regex_risks(matcher.pattern) == []
        assert matcher.fullmatch("9" * 50000) is None


def test_profiles_helpers_and_bound_bytes_stay() -> None:
    assert FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST == (
        "fi_fragment_programme_claim_population_v1/first"
    )
    assert FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES == (
        "fi_fragment_programme_claim_population_v1/a2_f9_premises_v1"
    )
    assert FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL == (
        "fi_fragment_programme_claim_population_v1/a2_j2_grouping_section_label_v1"
    )
    assert FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION == (
        "fi_fragment_programme_claim_population_v1/a2_f9_j2_profile_conjunction_v1"
    )
    assert _FOUR_RULES == frozenset(
        {
            "fpcp_irrel_temporal_section_label_leaf_v1",
            "fpcp_irrel_temporal_heading_title_token_v1",
            "fpcp_irrel_grouping_heading_title_token_v1",
            "fpcp_irrel_grouping_section_label_leaf_v1",
        }
    )
    assert len(_FOUR_RULES) == 4
    assert hashlib.sha256(_BODY_FRAGMENT.read_bytes()).hexdigest() == (
        _BODY_FRAGMENT_SHA256
    )
    fpcp_source = _FPCP.read_text(encoding="utf-8")
    assert "voimassaoloaika" not in fpcp_source
    assert _WITHDRAWN not in fpcp_source
    assert "receive_regulated_action_condition" in fpcp_source
    assert "bind_family_sentence" not in fpcp_source
    family_source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (
            _REPO / "src/lawvm/finland/regulated_action_validity"
        ).glob("*.py")
    )
    assert "fragment_programme_claims" not in family_source
    assert _WITHDRAWN not in family_source
    residual_source = inspect.getsource(_named_residual_for_atom)
    assert "EXPIRY" in residual_source
    assert 'eid == "sec_1"' in residual_source
    assert RETAINED_REGULATED_ACTION_CONDITION not in residual_source
    witness_source = inspect.getsource(atom_disposition_witness_root_for)
    assert "retained_classification" not in witness_source
    ready_source = inspect.getsource(shared_exact_subject_account_ready)
    assert "named_residuals" in ready_source
    for helper in (
        _source_owned_temporal_claim_available,
        _grouping_dependency_evidence_available,
    ):
        source = inspect.getsource(helper)
        assert "return False" in source
        assert "return True" not in source
    # Span-disposition successor adds its own rollup. These remain the five
    # old-profile kinds; RAVC retention alone never emits the new kind.
    assert set(AtomDispositionKind) - {AtomDispositionKind.RELATION_SPAN_ACCOUNTED} == {
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS,
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        AtomDispositionKind.RESIDUAL_UNCONSUMED,
        AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
    }
    assert quotation_form(QUOTATION) is True
    assert quotation_form(SENTENCE_3) is False


def test_native_archive_rebind_and_fpcp_keep_the_residual() -> None:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
    )

    source = get_corpus().read_source("2023/127")
    assert isinstance(source, bytes)
    assert hashlib.sha256(source).hexdigest() == NATIVE_SOURCE_SHA256
    request, genesis, composition = _native("2023/127")
    assert composition.fpcp is not None
    account = composition.fpcp.account
    assert (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
    )
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    matches = [
        atom
        for atom in account.coverage_atoms
        if _atom_text(request, atom).startswith(QUOTATION)
    ]
    assert len(matches) == 1
    atom = matches[0]
    assert atom.atom_id == NATIVE_ATOM_ID
    assert atom.revision_id == NATIVE_REVISION_ID
    assert str(atom.channel) == NATIVE_CHANNEL
    assert atom.section_eid == "sec_1"
    tail = _atom_text(request, atom)
    assert quotation_form(tail) is True
    rebound = _native_check(tail, source_bytes=source, source_sha256=NATIVE_SOURCE_SHA256)
    assert rebound.check_status is CheckStatus.CHECK_OK
    assert rebound.provenance is not None
    assert rebound.provenance.inline_map.element_text == NATIVE_ELEMENT_TEXT
    assert rebound.provenance.inline_map.element_text_consumed is False
    assert rebound.provenance.inline_map.atom_c_consumed is False
    _partition_covers(rebound, len(tail))
    mismatched_tail = _native_check(SENTENCE_3, source_bytes=source)
    assert mismatched_tail.check_status is CheckStatus.CHECK_REJECT
    assert "tail_rebind_mismatch" in mismatched_tail.violations

    temporal = _temporal_row(account, NATIVE_ATOM_ID)
    grouping = _grouping_row(account, NATIVE_ATOM_ID)
    assert temporal.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert temporal.irrelevance_rule_id is None
    assert temporal.consumed_span_start is None
    assert temporal.consumed_span_end is None
    assert grouping.retained_classification is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert grouping.residual_id is None
    classified = [
        row
        for row in account.atom_dispositions
        if row.retained_classification is not None
    ]
    assert classified == [temporal]
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in account.named_residuals
    }
    assert shared_exact_subject_account_ready(account, ()) is False
    assert _source_owned_temporal_claim_available(
        request, genesis, composition.cut2
    ) is False
    assert _grouping_dependency_evidence_available(
        request, genesis, composition.cut2
    ) is False
    assert account.ordered_contribution_keys == (
        composition.cut2.account.ordered_contribution_keys
    )
    keys = account.ordered_contribution_keys
    assert all("eid:sec_1|" not in key for key in keys)
    for eid in _MEMBERS:
        assert any(f"eid:{eid}|" in key for key in keys)
    produced = _reseal_account_dispositions(
        replace(account, outcome=FragmentProgrammeClaimOutcome.PRODUCED),
        account.atom_dispositions,
    )
    assert "fpcp_outcome_inconsistent" in {
        str(item) for item in _check(request, genesis, composition, produced)
    }
    spliced_rows = tuple(
        replace(row, retained_classification="spliced")
        if row.atom_id == NATIVE_ATOM_ID
        and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
        else row
        for row in account.atom_dispositions
    )
    spliced = _reseal_account_dispositions(account, spliced_rows)
    spliced_temporal = _temporal_row(spliced, NATIVE_ATOM_ID)
    assert spliced_temporal.witness_root == temporal.witness_root
    assert spliced_temporal.retained_classification == "spliced"
    assert "fpcp_atom_totality" in {
        str(item) for item in _check(request, genesis, composition, spliced)
    }


def test_conjunction_seal_is_not_copied_onto_the_sec_1_tail() -> None:
    request, genesis, composition = _native("2023/127")
    account = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=(
            composition.cut2.account.ordered_contribution_keys
        ),
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    )
    assert _check(request, genesis, composition, account) == ()
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert account.profile_id == (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    )
    temporal = _temporal_row(account, NATIVE_ATOM_ID)
    grouping = _grouping_row(account, NATIVE_ATOM_ID)
    assert temporal.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert temporal.disposition is not (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )
    assert temporal.irrelevance_rule_id is None
    assert grouping.irrelevance_rule_id is None
    assert grouping.retained_classification is None
    sealed_elsewhere = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id in _FOUR_RULES
    ]
    assert sealed_elsewhere
    assert all(row.atom_id != NATIVE_ATOM_ID for row in sealed_elsewhere)
    assert shared_exact_subject_account_ready(account, ()) is False


def test_gallery_sentence_three_does_not_become_check_ok() -> None:
    request, _genesis, composition, first, _premises = _f9_bundle()
    assert _ATOM_B == SENTENCE_3
    atoms = [
        atom
        for atom in first.coverage_atoms
        if _atom_text(request, atom) == _ATOM_B
    ]
    assert atoms
    for atom in atoms:
        assert atom.revision_id != NATIVE_REVISION_ID
        temporal = _temporal_row(first, atom.atom_id)
        assert temporal.retained_classification is None
        assert temporal.consumed_span_start is None
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in first.named_residuals
    }
    assert composition.fpcp is not None
    assert composition.fpcp.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD


def test_territorial_row_on_2024_716_stays() -> None:
    request, genesis, composition = _native("2024/716")
    assert composition.fpcp is not None
    account = composition.fpcp.account
    territorial = [
        row
        for row in account.named_residuals
        if row.residual_id == RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
    ]
    assert len(territorial) == 1
    atom_id = territorial[0].atom_id
    assert atom_id is not None
    temporal = _temporal_row(account, atom_id)
    assert temporal.retained_classification is None
    assert temporal.residual_id == (
        RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
    )
    assert temporal.disposition is not (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )
    assert all(
        row.retained_classification is None for row in account.atom_dispositions
    )
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert shared_exact_subject_account_ready(account, ()) is False
    assert _source_owned_temporal_claim_available(
        request, genesis, composition.cut2
    ) is False
    assert _grouping_dependency_evidence_available(
        request, genesis, composition.cut2
    ) is False
