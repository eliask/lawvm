"""Typed source authority for Finland fixed entry-into-force clauses."""

import datetime as dt
import hashlib
from collections.abc import Iterable
from dataclasses import replace
from typing import Any, cast

import lxml.etree as etree
import pytest

from lawvm.core.ir import LegalAddress
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateClosureReason,
    _decide_fixed_authority,
)
from lawvm.finland.amendment_selection import (
    AmendmentSelectionCandidate,
    _read_amendment_candidates,
    _record_for_candidate,
)
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.effective_date_authority import (
    FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID,
    FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID,
    FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID,
    FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID,
    FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
    FI_OWN_LAW_PROVISION_SCOPED_COMMENCEMENT_RULE_ID,
    FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    EffectiveDateAuthorityProjectionError,
    CrossSourceCommencementTrigger,
    EffectiveDateAuthoritySourceBindingError,
    ExcludedTargetStateCommencement,
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    OwnLawProvisionScopedCommencement,
    _bounded_failure_snippet,
    project_fixed_entry_into_force_authority,
    project_fixed_entry_into_force_qualification,
    qualify_fixed_entry_into_force_authority,
    restore_fixed_entry_into_force_authority,
    restore_fixed_entry_into_force_qualification,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.affected_statute import (
    parse_insertion_affected_statute,
    parse_routing_surface,
)
from lawvm.finland.metadata import (
    CommencementTemporalQualifier,
    ExactAddressCommencementOverride,
    _amendment_expiry_date,
    _scoped_commencement_effective_overrides,
    parse_whole_law_validity,
)
from lawvm.finland.johtolause.meta_parse import (
    ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID,
    PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
    PENDING_MATTER_PRIOR_RULES_RULE_ID,
    PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
    REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    SPECIAL_RIGHT_GRANT_RULE_ID,
    extract_meta_surface_clauses,
)
from lawvm.finland.process_temporal_authority import (
    ConflictingEffectiveDateAuthority,
    ProcessTemporalAuthorityContext,
    UnresolvedAmendmentCommencementAuthority,
)
from lawvm.finland.replay_pipeline import _selection_metadata_by_amendment_record
from lawvm.finland.source_model import AmendmentSourceModel, SourceMetadataSeed

def _xml(paragraphs: str, *, extra: str = "") -> bytes:
    return (
        "<akomaNtoso><act><meta><identification><FRBRWork>"
        '<FRBRdate name="dateIssued" date="2000-11-30"/>'
        "</FRBRWork></identification></meta>"
        '<body><hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
        f"{paragraphs}</content></hcontainer>{extra}</body></act></akomaNtoso>"
    ).encode()


def _qualify(source_bytes: bytes) -> FixedEntryIntoForceQualification:
    return qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )


def _authority(source_bytes: bytes) -> FixedEntryIntoForceAuthority:
    authority = _qualify(source_bytes).authority
    assert authority is not None
    return authority


def _cross_act_xml(
    *,
    href: str = "/akn/fi/act/statute/2018/414",
    extra_content: str = "",
    schedule_text: str = "",
    operative_verb: str = "muutetaan",
    own_text: str = "",
) -> bytes:
    schedule = schedule_text or (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
        "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
        "1 päivänä marraskuuta 2018."
    )
    own = own_text or (
        "Tämä laki tulee voimaan 22 päivänä lokakuuta 2018."
    )
    return (
        "<akomaNtoso><act><meta><identification><FRBRWork>"
        '<FRBRdate name="dateIssued" date="2018-10-19"/>'
        "</FRBRWork></identification></meta><preface><p><docTitle>"
        "Laki Harmaan talouden selvitysyksiköstä annetun lain 6 §:n "
        "muuttamisesta annetun lain voimaantulosäännöksen muuttamisesta"
        "</docTitle></p></preface><preamble>"
        '<formula name="enactingClause"><blockContainer>'
        f'<block name="substitutions"><i>{operative_verb}</i> Harmaan talouden '
        "selvitysyksiköstä annetun lain 6 §:n muuttamisesta annetun lain "
        "(<affectedDocument "
        f'href="{href}">414/2018</affectedDocument> '
        ") voimaantulosäännös seuraavasti:</block></blockContainer></formula>"
        '</preamble><body><hcontainer name="statuteTextWrapper"><content>'
        f"<p>{schedule}</p><p>{own}</p>{extra_content}"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()


def _split_cross_act_target_xml() -> bytes:
    return _cross_act_xml().replace(
        b" voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s seuraavasti:</block>",
        (
            b" voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s,</block>"
            b'<block name="substitutions-originals">'
            b"sellaisena kuin se on laissa 500/2018, seuraavasti:</block>"
        ),
    )


def test_fixed_law_wide_clause_is_parser_owned_and_byte_anchored() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    qualification = _qualify(_xml(f"<p>{clause}</p>"))
    authority = qualification.authority

    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    assert authority is not None
    assert authority.rule_id == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert authority.scope is MetaClauseScope.LAW_WIDE
    assert authority.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert authority.effective_date == dt.date(2000, 12, 7)
    assert authority.activation_rule.kind == "fixed_date"
    assert authority.activation_rule.raw_text == clause
    assert authority.source_anchor.byte_offset > 0
    assert authority.source_anchor.byte_len == len(clause.encode())


def test_qualified_law_wide_subject_is_parser_owned_and_byte_anchored() -> None:
    clause = "Tämä eduskunnan päätös tulee voimaan 1 päivänä tammikuuta 2001."
    qualification = _qualify(_xml(f"<p>{clause}</p>"))
    authority = qualification.authority

    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    assert authority is not None
    assert authority.scope is MetaClauseScope.LAW_WIDE
    assert authority.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert authority.effective_date == dt.date(2001, 1, 1)
    assert authority.clause_text == clause
    assert authority.source_anchor.byte_len == len(clause.encode())


def test_fixed_commencement_with_typed_transition_tail_is_qualified() -> None:
    clause = (
        "Tämä päätös tulee voimaan 1 päivänä huhtikuuta 1991. "
        "Ennen päätöksen voimaantuloa voidaan ryhtyä sen täytäntöönpanoa "
        "varten tarvittaviin toimenpiteisiin."
    )
    qualification = _qualify(_xml(f"<p>{clause}</p>"))
    authority = qualification.authority

    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    assert authority is not None
    assert authority.effective_date == dt.date(1991, 4, 1)
    assert authority.clause_text == "Tämä päätös tulee voimaan 1 päivänä huhtikuuta 1991."
    assert authority.source_anchor.byte_len == len(authority.clause_text.encode())


def test_fixed_commencement_and_transition_in_separate_paragraphs_are_qualified() -> None:
    commencement = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2010."
    transition = (
        "Ennen lain voimaantuloa voidaan ryhtyä lain täytäntöönpanon "
        "edellyttämiin toimenpiteisiin."
    )
    qualification = _qualify(
        _xml(f"<p>{commencement}</p><p>{transition}</p>")
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.clause_text == commencement
    assert qualification.authority.effective_date == dt.date(2010, 1, 1)


def test_fixed_commencement_and_repeal_notice_in_separate_paragraphs_are_qualified() -> None:
    commencement = "Tämä asetus tulee voimaan 1 päivänä tammikuuta 2010."
    repeal_notice = (
        "Tällä asetuksella kumotaan 30 päivänä joulukuuta 1992 annettu "
        "valtioneuvoston päätös (1672/1992)."
    )
    qualification = _qualify(
        _xml(f"<p>{commencement}</p><p>{repeal_notice}</p>")
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.clause_text == commencement
    assert qualification.authority.effective_date == dt.date(2010, 1, 1)


def test_entry_into_force_repeal_tail_is_closed_to_the_repeal_construction() -> None:
    clauses = extract_meta_surface_clauses(
        "Tällä asetuksella kumotaan 30 päivänä joulukuuta 1992 annettu "
        "valtioneuvoston päätös (1672/1992)."
    )
    assert len(clauses) == 1
    assert clauses[0].kind.value == "other"
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID
    assert extract_meta_surface_clauses(
        "Tällä asetuksella muutetaan 1 §:ää."
    ) == []


def test_separate_paragraph_with_unowned_tail_stays_deferred() -> None:
    commencement = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2010."
    qualification = _qualify(
        _xml(f"<p>{commencement}</p><p>Toinen kappale.</p>")
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.authority is None
    assert qualification.reason_code == (
        "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
    )


def test_fixed_date_embedded_in_exact_enacting_action_block_is_qualified() -> None:
    clause = "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
    source_bytes = (
        "<akomaNtoso><act><meta/><preamble>"
        '<formula name="enactingClause"><p>Ministeriö on</p><blockContainer>'
        '<block name="substitutions">muuttanut päätöksen liitteitä.'
        f"{clause}Ennen voimaantuloa voidaan ryhtyä täytäntöönpanotoimiin."
        "</block></blockContainer></formula></preamble><body>"
        '<hcontainer name="statuteTextWrapper"><content/></hcontainer>'
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    assert qualification.authority is not None
    assert qualification.authority.rule_id == (
        FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID
    )
    assert qualification.authority.clause_text == clause
    assert qualification.authority.effective_date == dt.date(1996, 1, 1)
    assert qualification.authority.source_anchor.byte_len == len(clause.encode())


def test_embedded_formula_owns_one_canonical_precommencement_transition() -> None:
    clause = "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
    transition = (
        "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä sen "
        "täytäntöönpanon edellyttämiin toimenpiteisiin."
    )
    source_bytes = (
        "<akomaNtoso><act><meta/><preamble>"
        '<formula name="enactingClause"><p>Ministeriö on</p><blockContainer>'
        '<block name="substitutions">muuttanut päätöksen liitteitä.'
        f"{clause}{transition}"
        "</block></blockContainer></formula></preamble><body>"
        '<hcontainer name="statuteTextWrapper"><content/></hcontainer>'
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.rule_id == (
        FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID
    )
    assert qualification.authority.clause_text == clause
    assert qualification.authority.effective_date == dt.date(1996, 1, 1)


@pytest.mark.parametrize(
    "additional_meta",
    (
        (
            "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin."
            "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin."
        ),
        "Tämä päätös on voimassa vuoden 1996 loppuun.",
    ),
)
def test_embedded_formula_rejects_unowned_typed_meta_siblings(
    additional_meta: str,
) -> None:
    source_bytes = (
        "<akomaNtoso><act><meta/><preamble>"
        '<formula name="enactingClause"><p>Ministeriö on</p><blockContainer>'
        '<block name="substitutions">muuttanut päätöksen liitteitä.'
        "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
        f"{additional_meta}"
        "</block></blockContainer></formula></preamble><body/>"
        "</act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_enacting_clause_embedded_commencement_shape_ambiguous"
    )
    assert qualification.authority is None


def test_embedded_formula_shape_with_extra_sibling_cannot_authorize() -> None:
    source_bytes = (
        "<akomaNtoso><act><meta/><preamble>"
        '<formula name="enactingClause"><p>Ministeriö on</p><p>ylimääräinen</p>'
        '<blockContainer><block name="substitutions">muuttanut päätöstä.'
        "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
        "</block></blockContainer></formula></preamble><body/></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.authority is None
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == (
        "fi_enacting_clause_embedded_commencement_shape_ambiguous"
    )


@pytest.mark.parametrize("other_layout", ("entry", "wrapper"))
def test_embedded_formula_cannot_compete_with_another_law_wide_layout(
    other_layout: str,
) -> None:
    formula = (
        '<preamble><formula name="enactingClause"><p>Ministeriö on</p>'
        '<blockContainer><block name="substitutions">muuttanut päätöstä.'
        "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
        "</block></blockContainer></formula></preamble>"
    )
    if other_layout == "entry":
        body = (
            '<body><hcontainer name="entryIntoForce"><content>'
            "<p>Tämä päätös tulee voimaan 1 päivänä helmikuuta 1996.</p>"
            "</content></hcontainer></body>"
        )
    else:
        body = (
            '<body><hcontainer name="statuteTextWrapper"><content>'
            "<p>Tämä päätös tulee voimaan 1 päivänä helmikuuta 1996.</p>"
            "</content></hcontainer></body>"
        )
    source_bytes = f"<akomaNtoso><act><meta/>{formula}{body}</act></akomaNtoso>".encode()

    qualification = _qualify(source_bytes)

    assert qualification.authority is None
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == (
        "fi_enacting_clause_embedded_commencement_cross_layout_conflict"
    )


def test_real_1995_1786_embedded_formula_authority_is_byte_anchored() -> None:
    source_bytes = get_corpus_store().read_source("1995/1786")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="1995/1786",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    assert qualification.authority is not None
    assert qualification.authority.rule_id == (
        FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID
    )
    assert qualification.authority.effective_date == dt.date(1996, 1, 1)
    anchor = qualification.authority.source_anchor
    assert source_bytes[anchor.byte_offset : anchor.byte_offset + anchor.byte_len].decode() == (
        qualification.authority.clause_text
    )


def test_real_2009_1293_split_commencement_tail_is_qualified() -> None:
    source_bytes = get_corpus_store().read_source("2009/1293")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2009/1293",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2010, 1, 1)
    assert qualification.authority.clause_text == (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2010."
    )


def test_real_2014_877_split_applicability_tail_is_qualified() -> None:
    source_bytes = get_corpus_store().read_source("2014/877")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2014/877",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2014, 11, 21)
    assert qualification.authority.clause_text == (
        "Tämä laki tulee voimaan 21 päivänä marraskuuta 2014."
    )


@pytest.mark.parametrize(
    ("source_ref", "expected_date"),
    (("2001/1485", dt.date(2002, 1, 1)), ("2001/360", dt.date(2001, 5, 1))),
)
def test_real_repeal_notice_tail_does_not_block_fixed_commencement(
    source_ref: str,
    expected_date: dt.date,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == expected_date


def test_real_1984_404_target_formula_does_not_override_wrapper_authority() -> None:
    source_bytes = get_corpus_store().read_source("1984/404")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="1984/404",
        source_bytes=source_bytes,
    )
    block = tree.find(
        './{*}act/{*}preamble/{*}formula[@name="enactingClause"]/'
        '{*}blockContainer/{*}block[@name="substitutions"]'
    )
    assert block is not None
    formula_parse = parse_clause(
        "".join(cast(Iterable[str], block.itertext())).strip()
    )

    assert any(
        clause.scope is MetaClauseScope.TARGET_PROVISION
        for clause in formula_parse.meta_clauses
    )
    assert qualification.authority is not None
    assert qualification.authority.rule_id == (
        FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID
    )
    assert qualification.authority.effective_date == dt.date(1984, 6, 1)


@pytest.mark.parametrize(
    "paragraphs",
    (
        "<p>Lain 5 § tulee voimaan 7 päivänä joulukuuta 2000.</p>",
        "<p>Tämä asetus tulee voimaan.</p>",
        (
            "<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>"
            "<p>Toinen kappale.</p>"
        ),
    ),
)
def test_out_of_family_scope_date_or_population_is_explicitly_deferred(
    paragraphs: str,
) -> None:
    qualification = _qualify(_xml(paragraphs))
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.authority is None
    assert qualification.clause_snippet


def test_explicit_retroactive_fixed_date_is_qualified() -> None:
    qualification = _qualify(
        _xml("<p>Tämä asetus tulee voimaan 7 päivänä marraskuuta 2000.</p>")
    )
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(2000, 11, 7)


def test_real_2021_1331_retroactive_authority_is_observed() -> None:
    source_bytes = get_corpus_store().read_source("2021/1331")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2021/1331",
        source_bytes=source_bytes,
    )
    authority = qualification.authority
    assert authority is not None
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2021/1331",
        source_bytes=source_bytes,
    )
    finding_rows: list[dict[str, object]] = []

    def record_finding(**kwargs: object):
        finding_rows.append(dict(kwargs))
        return None

    ProcessTemporalAuthorityContext(
        amendment_id="2021/1331",
        parse_result=parse_clause(""),
        source_model=model,
        record_finding=cast(Any, record_finding),
    ).derive()
    retroactive = [
        row
        for row in finding_rows
        if row["kind"] == "TIME.RETROACTIVE_EFFECTIVE_DATE_AUTHORITY"
    ]
    assert len(retroactive) == 1
    issue_date = model.issue_date()
    assert issue_date is not None
    assert retroactive[0]["detail"] == {
        "effective_date": authority.effective_date.isoformat(),
        "issue_date": issue_date.isoformat(),
        "source_locator": authority.source_locator,
        "source_anchor": authority.source_anchor.as_jsonable(),
    }


def test_real_1976_668_terminal_flat_wrapper_clause_is_qualified() -> None:
    source_bytes = get_corpus_store().read_source("1976/668")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="1976/668",
        source_bytes=source_bytes,
    )

    assert qualification.reason_code == FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(1977, 1, 1)
    assert "unique-law-wide-fixed-date" in authority.source_locator


def test_real_foreign_schedule_residual_does_not_block_own_date() -> None:
    source_bytes = get_corpus_store().read_source("2008/555")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2008/555",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert (
        qualification.reason_code
        == FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(2008, 9, 10)
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert (
        residual.reason_code
        == "fi_cross_act_commencement_preamble_unqualified"
    )
    assert residual.replay_authorized is False
    assert qualification.cross_act_commencement_change is None
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert (
        restore_fixed_entry_into_force_qualification(projection)
        == qualification
    )


def test_cross_act_residual_projection_cannot_claim_replay_authority() -> None:
    source_bytes = get_corpus_store().read_source("2008/555")
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2008/555",
        source_bytes=source_bytes,
    )
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert projection is not None
    residual = projection["cross_act_commencement_residual"]
    assert residual is not None
    residual["replay_authorized"] = True

    with pytest.raises(
        EffectiveDateAuthorityProjectionError,
        match="cannot carry replay authority",
    ):
        restore_fixed_entry_into_force_qualification(projection)


def test_real_historical_appendix_frame_keeps_own_date_out_of_cross_act_lane() -> None:
    source_bytes = get_corpus_store().read_source("1996/1203")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="1996/1203",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(1997, 1, 1)
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is None


def test_affected_document_without_operative_terminator_is_not_schedule_claim() -> None:
    source_bytes = _cross_act_xml(
        schedule_text=(
            "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1997."
        ),
        own_text=(
            "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä "
            "täytäntöönpanotoimiin."
        ),
    ).replace(
        (
            b"<i>muutetaan</i> Harmaan talouden selvitysyksik\xc3\xb6st\xc3\xa4 "
            b"annetun lain 6 \xc2\xa7:n muuttamisesta annetun lain "
            b"(<affectedDocument "
            b'href="/akn/fi/act/statute/2018/414">414/2018'
            b"</affectedDocument> ) voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s "
            b"seuraavasti:"
        ),
        (
            b"<i>on muuttanut</i> Harmaan talouden selvitysyksik\xc3\xb6st\xc3\xa4 "
            b"annetun lain 6 \xc2\xa7:n muuttamisesta annetun lain "
            b"(<affectedDocument "
            b'href="/akn/fi/act/statute/2018/414">414/2018'
            b"</affectedDocument> ) liitteess\xc3\xa4 olevat maksut."
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="1996/1203",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(1997, 1, 1)
    assert qualification.cross_act_commencement_residual is None


def test_real_cross_layout_target_payload_does_not_conflict_with_own_clause() -> None:
    source_bytes = get_corpus_store().read_source("2005/533")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2005/533",
        source_bytes=source_bytes,
    )

    authority = qualification.authority
    assert authority is not None
    assert authority.rule_id == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert authority.effective_date == dt.date(2005, 8, 1)
    assert len(authority.excluded_target_state_commencements) == 1
    assert "1 päivänä lokakuuta 2003" in (
        authority.excluded_target_state_commencements[0].clause_text
    )


def test_real_contingent_cross_act_wrapper_stays_typed_unresolved() -> None:
    source_bytes = get_corpus_store().read_source("2000/1184")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2000/1184",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_cross_act_commencement_pending_decree_unresolved"
    )
    assert qualification.clause_snippet == (
        "Tämä laki tulee voimaan asetuksella säädettävänä ajankohtana."
    )
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_pending_decree_unresolved"
    )
    assert residual.clause_snippet == qualification.clause_snippet
    assert residual.replay_authorized is False


@pytest.mark.parametrize("source_ref", ("2011/224", "2011/225"))
def test_real_fixed_application_preserves_exact_own_date_and_residual(
    source_ref: str,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == (
        FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID
    )
    assert qualification.clause_snippet == (
        "Tämä laki tulee voimaan 31 päivänä maaliskuuta 2011."
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(2011, 3, 31)
    assert authority.activation_rule.effective_date == "2011-03-31"
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_provision_"
        "fixed_application_unrepresented"
    )
    assert residual.clause_snippet == (
        "Voimaantulosäännöksen 3\u2009momenttia sovelletaan kuitenkin "
        "1\u2009päivästä tammikuuta 2011."
    )
    assert residual.replay_authorized is False


def test_cross_act_temporal_frontier_near_miss_keeps_generic_exclusion() -> None:
    source_bytes = _cross_act_xml(
        extra_content=(
            "<p>Voimaantulosäännöksen 3 momenttia sovelletaan "
            "1 päivästä tammikuuta 2011.</p>"
        )
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )


def test_typed_fixed_application_does_not_erase_terminal_own_date() -> None:
    application = (
        "Voimaantulosäännöksen 3 momenttia sovelletaan kuitenkin "
        "1 päivästä tammikuuta 2011."
    )
    transition = (
        "Ennen lain voimaantuloa voidaan ryhtyä lain "
        "täytäntöönpanon edellyttämiin toimiin."
    )
    source_bytes = _cross_act_xml(
        extra_content=f"<p>{application}</p><p>{transition}</p>"
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == (
        FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_provision_"
        "fixed_application_unrepresented"
    )
    assert residual.clause_snippet == application
    assert residual.replay_authorized is False


def test_real_cross_act_extra_transition_preserves_own_date_with_residual() -> None:
    source_bytes = get_corpus_store().read_source("1996/1130")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="1996/1130",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(1997, 8, 1)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert model.effective_date_with_step() == (
        dt.date(1997, 8, 1),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


@pytest.mark.parametrize(
    ("source_ref", "expected_date"),
    (
        ("2006/105", dt.date(2006, 2, 15)),
        ("2013/947", dt.date(2014, 1, 1)),
        ("2014/379", dt.date(2014, 6, 1)),
        ("2012/196", dt.date(2012, 5, 1)),
        ("2006/1085", dt.date(2007, 1, 1)),
        ("2014/1083", dt.date(2015, 1, 1)),
        ("2010/1245", dt.date(2011, 1, 1)),
        ("2010/1415", dt.date(2011, 1, 1)),
        ("2011/1517", dt.date(2012, 1, 1)),
        ("2022/289", dt.date(2022, 8, 1)),
        ("2023/386", dt.date(2025, 1, 1)),
    ),
)
def test_real_multi_paragraph_cross_act_schedule_preserves_terminal_own_date(
    source_ref: str,
    expected_date: dt.date,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == (
        FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.rule_id == FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID
    assert authority.effective_date == expected_date
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert residual.replay_authorized is False
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert (
        restore_fixed_entry_into_force_qualification(projection)
        == qualification
    )


@pytest.mark.parametrize(
    (
        "source_ref",
        "expected_date",
        "expected_authority_rule",
        "expected_residual_reason",
    ),
    (
        (
            "1997/539",
            dt.date(1997, 7, 1),
            FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID,
            "fi_cross_act_commencement_wrapper_unqualified",
        ),
        (
            "1998/548",
            dt.date(1998, 8, 1),
            FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID,
            "fi_cross_act_commencement_wrapper_unqualified",
        ),
        (
            "1998/1014",
            dt.date(1999, 1, 1),
            FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "2000/548",
            dt.date(2000, 7, 1),
            FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID,
            "fi_cross_act_commencement_wrapper_unqualified",
        ),
    ),
)
def test_real_historical_opening_family_preserves_terminal_own_date(
    source_ref: str,
    expected_date: dt.date,
    expected_authority_rule: str,
    expected_residual_reason: str,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == expected_authority_rule
    assert qualification.authority is not None
    assert qualification.authority.rule_id == expected_authority_rule
    assert qualification.authority.effective_date == expected_date
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None
    assert qualification.cross_act_commencement_residual.reason_code == (
        expected_residual_reason
    )
    assert (
        qualification.cross_act_commencement_residual.replay_authorized
        is False
    )


@pytest.mark.parametrize(
    "opening",
    (
        (
            "Valtiovarainministeriön hallinnonalaan kuuluvia asioita "
            "käsittelemään määrätyn ministerin esittelystä"
        ),
        "Kirkolliskokouksen päätöksen mukaisesti",
    ),
)
def test_historical_opening_family_reaches_bound_cross_act_proof(
    opening: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b'<formula name="enactingClause"><blockContainer>',
        (
            b'<formula name="enactingClause"><p>'
            + opening.encode()
            + b"</p> <blockContainer>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.reason_code == (
        FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID
    )
    assert qualification.authority is not None
    assert qualification.cross_act_commencement_change is not None
    assert qualification.cross_act_commencement_residual is None


def test_church_assembly_signature_family_is_exact_and_fail_closed() -> None:
    source_ref = "1998/1014"
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    malformed_source = source_bytes.replace(
        b"Kirkolliskokouksen puolesta",
        b"Toimikunnan puolesta",
    )
    assert malformed_source != source_bytes

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(malformed_source),
        source_ref=source_ref,
        source_bytes=malformed_source,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None
    assert (
        qualification.cross_act_commencement_residual.replay_authorized
        is False
    )


def test_real_attachment_participle_cross_act_stays_typed_frontier() -> None:
    source_ref = "2000/588"
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert "liitteen 3 kohdan 1 voimaantulosäännöksen" in (
        residual.clause_snippet
    )
    assert residual.replay_authorized is False


def test_flat_wrapper_non_paragraph_unit_is_not_silently_ignored() -> None:
    clause = "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="statuteTextWrapper"><content>'
        f"<block>Operative payload</block><p>{clause}</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_units_unaccounted"
    )
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )


def test_unique_nonterminal_historical_wrapper_clause_is_qualified() -> None:
    clause = "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><preamble><formula><p>Säädetään:</p></formula></preamble>"
        '<body><hcontainer name="statuteTextWrapper"><content>'
        f"<p>{clause}</p><p>Siirtymäsäännös.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2000, 12, 7)


def test_flat_wrapper_terminal_conflict_cannot_enter_compatibility() -> None:
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="statuteTextWrapper"><content><p>Operative.</p><p>'
        "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000. "
        "Tämä laki tulee voimaan 8 päivänä joulukuuta 2000."
        "</p></content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == "fi_entry_into_force_legacy_family_conflict"
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )


def test_flat_wrapper_earlier_law_wide_conflict_is_not_silently_ignored() -> None:
    source_bytes = (
        "<akomaNtoso><act><preamble><formula><p>Säädetään:</p></formula></preamble>"
        '<body><hcontainer name="statuteTextWrapper"><content>'
        "<p>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == "fi_entry_into_force_legacy_family_conflict"
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )


def test_two_target_framed_dates_do_not_gain_own_law_authority_by_position() -> None:
    source_bytes = (
        "<akomaNtoso><act><preamble><formula><p>"
        "muutetaan asetuksen voimaantulosäännös seuraavasti:"
        "</p></formula></preamble><body>"
        '<hcontainer name="statuteTextWrapper"><content>'
        "<p>Tämä asetus tulee voimaan 1 päivänä tammikuuta 2000.</p>"
        "<p>Tämä asetus tulee voimaan 1 päivänä helmikuuta 2000.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_legacy_family_deferred"
    )
    assert qualification.authority is None


def test_multiple_flat_wrappers_cannot_be_resolved_by_candidate_coincidence() -> None:
    clause = "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="statuteTextWrapper"><content><p>Operative.</p>'
        "</content></hcontainer>"
        '<hcontainer name="statuteTextWrapper"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_container_ambiguous"
    )


def test_standard_and_flat_wrapper_commencement_claims_conflict() -> None:
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="entryIntoForce"><content>'
        "<p>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer>"
        '<hcontainer name="statuteTextWrapper"><content>'
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == "fi_entry_into_force_cross_layout_conflict"
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )


@pytest.mark.parametrize(
    "named_container_text",
    (
        "Valitusosoitus tähän päätökseen.",
        "Tämän päätöksen voimaantuloajankohta on 2 päivänä tammikuuta 2017.",
        "Päätöstä sovelletaan 2 päivästä tammikuuta 2017 lukien.",
        "Voimaantulo 2 päivänä tammikuuta 2017.",
    ),
)
def test_parser_silence_in_named_container_cannot_authorize_wrapper(
    named_container_text: str,
) -> None:
    clause = "Tämä päätös tulee voimaan 1 päivänä tammikuuta 2017."
    source_bytes = (
        "<akomaNtoso><act><preamble><formula><p>Päätetään:</p></formula></preamble>"
        '<body><hcontainer name="statuteTextWrapper"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        '<hcontainer name="entryIntoForce"><content>'
        f"<p>{named_container_text}</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.reason_code == "fi_entry_into_force_cross_layout_conflict"
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None


def test_real_2016_396_named_container_layout_stays_explicitly_unresolved() -> None:
    source_bytes = get_corpus_store().read_source("2016/396")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2016/396",
        source_bytes=source_bytes,
    )

    assert qualification.reason_code == "fi_entry_into_force_cross_layout_conflict"
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None


def test_nonterminal_flat_wrapper_claim_cannot_hide_behind_operative_tail() -> None:
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="entryIntoForce"><content>'
        "<p>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer>"
        '<hcontainer name="statuteTextWrapper"><content>'
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "<p>Operative tail.</p>"
        "</content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == "fi_entry_into_force_cross_layout_conflict"


def test_metadata_cannot_hide_nonterminal_flat_wrapper_claim() -> None:
    source_bytes = (
        "<akomaNtoso><act><meta><proprietary>"
        '<dateEntryIntoForce date="2000-12-08"/>'
        "</proprietary></meta><body>"
        '<hcontainer name="statuteTextWrapper"><content>'
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "<p>Operative tail.</p>"
        "</content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_entry_into_force_explicit_metadata_prose_conflict"
    )


def test_two_incompatible_law_wide_dates_do_not_enter_compatibility_lane() -> None:
    qualification = _qualify(
        _xml(
            "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
            "<p>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        )
    )
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == "fi_entry_into_force_legacy_family_conflict"


def test_two_incompatible_dates_in_one_paragraph_do_not_enter_compatibility_lane() -> None:
    qualification = _qualify(
        _xml(
            "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000. "
            "Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        )
    )
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == "fi_entry_into_force_legacy_family_conflict"


def test_nonunique_verbatim_clause_is_strict_compatibility_deferred() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    qualification = _qualify(_xml(f"<p>{clause}</p>", extra=f"<note>{clause}</note>"))
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == "fi_entry_into_force_anchor_nonunique_legacy_deferred"


def test_sibling_entry_into_force_units_do_not_silently_disappear() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer eId="entryIntoForce" name="entryIntoForce">'
        "<heading>Poikkeus</heading>"
        f"<content><p>{clause}</p></content>"
        "</hcontainer></body></act></akomaNtoso>"
    ).encode()
    assert _qualify(source_bytes).reason_code == "fi_entry_into_force_container_units_unaccounted"


def test_attachment_entry_into_force_container_does_not_gain_act_authority() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><body/><attachment><doc><mainBody>"
        '<hcontainer name="entryIntoForce"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        "</mainBody></doc></attachment></act></akomaNtoso>"
    ).encode()
    assert _qualify(source_bytes).reason_code == "fi_entry_into_force_container_outside_act_body"


def test_valid_direct_container_cannot_hide_attachment_container() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><body>"
        '<hcontainer name="entryIntoForce"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        "</body><attachments><attachment>"
        '<hcontainer name="entryIntoForce"><content>'
        "<p>Tämä asetus tulee voimaan 8 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer></attachment></attachments>"
        "</act></akomaNtoso>"
    ).encode()
    qualification = _qualify(source_bytes)
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == "fi_entry_into_force_container_outside_act_body"


def test_multiple_direct_acts_or_bodies_are_not_first_wins() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    multiple_acts = (
        "<akomaNtoso>"
        f"<act><body><hcontainer name=\"entryIntoForce\"><content><p>{clause}</p>"
        "</content></hcontainer></body></act>"
        "<act><body/></act></akomaNtoso>"
    ).encode()
    act_result = _qualify(multiple_acts)
    assert act_result.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert act_result.reason_code == "fi_entry_into_force_act_ambiguous"

    multiple_bodies = (
        "<akomaNtoso><act>"
        f"<body><hcontainer name=\"entryIntoForce\"><content><p>{clause}</p>"
        "</content></hcontainer></body><body/></act></akomaNtoso>"
    ).encode()
    body_result = _qualify(multiple_bodies)
    assert body_result.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert body_result.reason_code == "fi_entry_into_force_body_ambiguous"


def test_attachment_metadata_does_not_gain_act_temporal_authority() -> None:
    source_bytes = (
        b"<akomaNtoso><act><body/><attachments><attachment><meta>"
        b'<dateEntryIntoForce date="2099-01-01"/>'
        b"</meta></attachment></attachments></act></akomaNtoso>"
    )
    qualification = _qualify(source_bytes)
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    assert qualification.reason_code == "fi_entry_into_force_explicit_metadata_outside_act_meta"
    assert qualification.clause_snippet == "2099-01-01"


def test_explicit_metadata_conflicting_with_prose_is_unresolved() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><meta><proprietary>"
        '<dateEntryIntoForce date="2000-12-08"/>'
        "</proprietary></meta><body>"
        '<hcontainer name="entryIntoForce"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()
    qualification = _qualify(source_bytes)
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_entry_into_force_explicit_metadata_prose_conflict"
    )
    assert qualification.authority is None


def test_explicit_metadata_matching_prose_is_corroborated_without_precedence() -> None:
    clause = "Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000."
    source_bytes = (
        "<akomaNtoso><act><meta><proprietary>"
        '<dateEntryIntoForce date="2000-12-07"/>'
        "</proprietary></meta><body>"
        '<hcontainer name="entryIntoForce"><content>'
        f"<p>{clause}</p></content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA
    )
    assert qualification.reason_code == (
        "fi_entry_into_force_explicit_metadata_present"
    )


@pytest.mark.parametrize(
    "unaccounted_unit",
    (
        "<p>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</p>",
        "<heading>Tämä laki tulee voimaan 8 päivänä joulukuuta 2000.</heading>",
    ),
)
def test_metadata_cannot_bypass_entry_container_unit_accounting(
    unaccounted_unit: str,
) -> None:
    source_bytes = (
        "<akomaNtoso><act><meta><proprietary>"
        '<dateEntryIntoForce date="2000-12-07"/>'
        "</proprietary></meta><body>"
        '<hcontainer name="entryIntoForce">'
        f"{unaccounted_unit}<content>"
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()

    qualification = _qualify(source_bytes)

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.reason_code == (
        "fi_entry_into_force_container_units_unaccounted"
    )


def test_authority_and_qualification_projection_round_trip() -> None:
    qualification = _qualify(
        _xml("<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>")
    )
    authority = qualification.authority
    assert authority is not None
    authority_projection = project_fixed_entry_into_force_authority(authority)
    assert restore_fixed_entry_into_force_authority(authority_projection) == authority
    qualification_projection = project_fixed_entry_into_force_qualification(qualification)
    assert restore_fixed_entry_into_force_qualification(qualification_projection) == qualification


def test_exact_cross_act_commencement_schedule_is_typed_and_round_trips() -> None:
    source_bytes = _cross_act_xml()
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    change = qualification.cross_act_commencement_change
    assert change is not None
    assert change.target_statute == "2018/414"
    assert change.default_effective_date == dt.date(2019, 1, 1)
    assert change.exception_effective_date == dt.date(2018, 11, 1)
    assert change.target_address.path == (
        ("section", "6"),
        ("subsection", "1"),
        ("item", "22"),
    )
    assert change.operative_verb.value == "muuttaa"
    assert change.operative_verb_text == "muutetaan"
    assert change.affected_document_href == (
        "/akn/fi/act/statute/2018/414"
    )
    assert change.operative_source_anchor.byte_len == len(
        b"muutetaan"
    )
    assert change.affected_document_source_anchor.byte_len == len(
        b"/akn/fi/act/statute/2018/414"
    )
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert (
        restore_fixed_entry_into_force_qualification(projection)
        == qualification
    )


def test_cross_act_target_payload_without_own_commencement_defers_legacy_owner() -> None:
    tree = etree.fromstring(_cross_act_xml())
    content = tree.find(
        "./act/body/hcontainer[@name='statuteTextWrapper']/content"
    )
    assert content is not None
    content.clear()
    target_payload = etree.SubElement(content, "p")
    target_payload.text = (
        "5. Hakemukseen sovelletaan aikaisemman lain säännöksiä."
    )
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_legacy_family_deferred"
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert "aikaisemman lain säännöksiä" in residual.clause_snippet
    assert residual.replay_authorized is False


def test_real_1967_653_cross_act_target_payload_keeps_legacy_own_date() -> None:
    source_bytes = get_corpus_store().read_source("1967/653")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="1967/653",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.ABSENT
    )
    assert qualification.reason_code == "fi_entry_into_force_container_absent"
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is None
    assert model.effective_date_with_step() == (
        dt.date(1967, 12, 29),
        "publication_date",
    )


def test_real_1967_653_reaches_amendment_selection_without_blocking_residual() -> None:
    candidates, residuals = _read_amendment_candidates(
        "1967/550",
        get_corpus_store(),
    )

    matching = tuple(
        candidate
        for candidate in candidates
        if candidate.amendment_id == "1967/653"
    )
    assert len(matching) == 1
    candidate = matching[0]
    assert candidate.effective_date == dt.date(1967, 12, 29)
    assert candidate.effective_date_step == "publication_date"
    qualification = candidate.effective_date_qualification
    assert qualification is not None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.ABSENT
    )
    assert not any(
        residual.amendment_id == "1967/653"
        for residual in residuals
    )


def test_cross_act_equal_default_and_exception_dates_stay_typed_residual() -> None:
    source_bytes = _cross_act_xml(
        schedule_text=(
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
            "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
            "1 päivänä tammikuuta 2019."
        )
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_schedule_unqualified"
    )


def test_cross_act_extra_unparsed_unit_preserves_own_date_and_typed_residual() -> None:
    source_bytes = _cross_act_xml(
        own_text="Tämä laki astuu voimaan 22 päivänä lokakuuta 2018.",
        extra_content=(
            "<p>Tämä laki tulee voimaan 22 päivänä lokakuuta 2018.</p>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert "astuu voimaan" in residual.clause_snippet


def test_cross_act_tail_commencement_cannot_escape_typed_accounting() -> None:
    source_bytes = _cross_act_xml().replace(
        b") voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s seuraavasti:",
        (
            b") T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
            b"tammikuuta 2019. voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s seuraavasti:"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert "Tämä laki tulee voimaan" in residual.clause_snippet


@pytest.mark.parametrize(
    (
        "metadata_date",
        "expected_status",
        "expected_reason",
        "expected_residual_reason",
    ),
    (
        (
            "2099-01-01",
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_explicit_metadata_prose_conflict",
            "fi_cross_act_commencement_metadata_conflict",
        ),
        (
            "2018-10-22",
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
            "fi_entry_into_force_explicit_metadata_present",
            "fi_cross_act_commencement_metadata_deferred",
        ),
    ),
)
def test_cross_act_metadata_is_accounted_before_change_authorization(
    metadata_date: str,
    expected_status: FixedEntryIntoForceQualificationStatus,
    expected_reason: str,
    expected_residual_reason: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b"<meta><identification>",
        (
            b"<meta><proprietary><dateEntryIntoForce date=\""
            + metadata_date.encode()
            + b"\"/></proprietary><identification>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is expected_status
    assert qualification.reason_code == expected_reason
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == expected_residual_reason
    assert metadata_date in residual.clause_snippet


def test_cross_act_projection_rejects_nonfinite_action_form() -> None:
    source_bytes = _cross_act_xml()
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert projection is not None
    change = projection["cross_act_commencement_change"]
    assert change is not None
    mutated_clause = change["operative_clause_text"].replace(
        "muutetaan",
        "muuttanut",
        1,
    )
    change["operative_clause_text"] = mutated_clause
    change["operative_verb_text"] = "muuttanut"
    change["operative_anchor_byte_len"] = len(b"muuttanut")
    change["operative_anchor_quote_hash"] = (
        "sha256:"
        + hashlib.sha256(b"muuttanut").hexdigest()
    )

    with pytest.raises(
        EffectiveDateAuthorityProjectionError,
        match="carrier validation",
    ):
        restore_fixed_entry_into_force_qualification(projection)


@pytest.mark.parametrize(
    "schedule_text",
    (
        (
            "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
            "1 päivänä marraskuuta 2018. "
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019."
        ),
        (
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
            "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
            "1 päivänä helmikuuta 2019."
        ),
        (
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
            "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan vasta "
            "1 päivänä marraskuuta 2018."
        ),
    ),
)
def test_cross_act_schedule_order_and_temporal_qualifier_are_load_bearing(
    schedule_text: str,
) -> None:
    source_bytes = _cross_act_xml(schedule_text=schedule_text)

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_schedule_unqualified"
    )


@pytest.mark.parametrize(
    ("needle", "replacement"),
    (
        (b"<act>", b'<act status="repealed">'),
        (b"<meta>", b'<meta status="repealed">'),
        (b"<preface>", b'<preface status="repealed">'),
        (b"<preface><p>", b'<preface><p status="repealed">'),
        (b"<docTitle>", b'<docTitle status="repealed">'),
        (b"<preamble>", b'<preamble status="repealed">'),
        (
            b'<formula name="enactingClause">',
            b'<formula name="enactingClause" status="repealed">',
        ),
        (b"<blockContainer>", b'<blockContainer status="repealed">'),
        (
            b'<block name="substitutions">',
            b'<block name="substitutions" status="repealed">',
        ),
        (b"<i>", b'<i status="repealed">'),
        (
            b'<affectedDocument href="',
            b'<affectedDocument showAs="evil" href="',
        ),
        (b"<body>", b'<body status="repealed">'),
        (
            b'<hcontainer name="statuteTextWrapper">',
            b'<hcontainer name="statuteTextWrapper" status="repealed">',
        ),
        (b"<content>", b'<content status="repealed">'),
        (
            b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1",
            b'<p status="repealed">T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1',
        ),
    ),
)
def test_cross_act_surplus_load_bearing_attributes_cannot_authorize(
    needle: bytes,
    replacement: bytes,
) -> None:
    source_bytes = _cross_act_xml().replace(
        needle,
        replacement,
        1,
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None


@pytest.mark.parametrize(
    "source_bytes",
    (
        _cross_act_xml()
        .replace(b"<akomaNtoso>", b"<evil>", 1)
        .replace(b"</akomaNtoso>", b"</evil>", 1),
        _cross_act_xml().replace(
            b"<akomaNtoso>",
            b'<akomaNtoso xmlns="urn:evil">',
            1,
        ),
        _cross_act_xml().replace(
            b"<akomaNtoso>",
            b"<akomaNtoso>UNOWNED ROOT TEXT",
            1,
        ),
        _cross_act_xml().replace(
            b"</akomaNtoso>",
            b"<evil>UNOWNED ROOT SIBLING</evil></akomaNtoso>",
            1,
        ),
    ),
)
def test_cross_act_document_root_frame_is_closed(
    source_bytes: bytes,
) -> None:
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None


@pytest.mark.parametrize(
    ("source_bytes", "offending_text"),
    (
        (
            _cross_act_xml().replace(
                b"<docTitle>Laki ",
                b"<docTitle>Evil. Laki ",
                1,
            ),
            "Evil.",
        ),
        (
            _cross_act_xml().replace(
                b"<preface><p><docTitle>",
                (
                    b"<preface><p><docNumber>999/2099</docNumber>"
                    b"<docTitle>"
                ),
                1,
            ),
            "999/2099",
        ),
    ),
)
def test_cross_act_title_and_doc_number_are_fully_bound(
    source_bytes: bytes,
    offending_text: str,
) -> None:
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert offending_text in residual.clause_snippet


@pytest.mark.parametrize(
    "target_path",
    (
        (("item", ""),),
        (("item", "22"), ("section", "6")),
        (("section", "6"), ("section", "7")),
        (("section", "6"), ("subitem", "a")),
        (("section", " "),),
        (("section", "evil"),),
    ),
)
def test_cross_act_projection_rejects_impossible_target_address(
    target_path: tuple[tuple[str, str], ...],
) -> None:
    source_bytes = _cross_act_xml()
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert projection is not None
    change = projection["cross_act_commencement_change"]
    assert change is not None
    change["target_address_path"] = target_path

    with pytest.raises(
        EffectiveDateAuthorityProjectionError,
        match="carrier validation",
    ):
        restore_fixed_entry_into_force_qualification(projection)


@pytest.mark.parametrize(
    "source_bytes",
    (
        _cross_act_xml().replace(
            b"</body>",
            (
                b'<hcontainer name="entryIntoForce"><content>'
                b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan 22 "
                b"p\xc3\xa4iv\xc3\xa4n\xc3\xa4 lokakuuta 2018.</p>"
                b"</content></hcontainer></body>"
            ),
            1,
        ),
        _cross_act_xml().replace(
            b"</formula>",
            b"<blockContainer/></formula>",
            1,
        ),
        _cross_act_xml().replace(
            b"</content></hcontainer></body>",
            b"</content><content/></hcontainer></body>",
            1,
        ),
        _cross_act_xml().replace(
            b"</body>",
            (
                b'<hcontainer name="statuteTextWrapper"><content/>'
                b"</hcontainer></body>"
            ),
            1,
        ),
        _cross_act_xml().replace(
            b"</act>",
            b"<body/></act>",
            1,
        ),
    ),
)
def test_cross_act_competing_layout_stays_owned_as_residual(
    source_bytes: bytes,
) -> None:
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None


@pytest.mark.parametrize(
    "body_tail",
    (
        (
            '<hcontainer xmlns:finlex="http://data.finlex.fi/schema/finlex" '
            'finlex:outline="Esityöt ja allekirjoitukset" '
            'name="conclusions">'
            '<hcontainer finlex:outline="Esityöt" name="preliminaryWork">'
            "<content><p>HE 1/2018</p></content></hcontainer>"
            '<hcontainer finlex:outline="Allekirjoitukset" name="signatures">'
            "<content><p>Tämä laki tulee voimaan 1 päivänä tammikuuta "
            "2099.</p></content></hcontainer></hcontainer>"
        ),
        (
            '<hcontainer xmlns:finlex="http://data.finlex.fi/schema/finlex" '
            'finlex:outline="Esityöt ja allekirjoitukset" '
            'name="conclusions">'
            '<hcontainer finlex:outline="Esityöt" name="preliminaryWork">'
            "<content><p>HE 1/2018</p></content></hcontainer>"
            '<hcontainer finlex:outline="Allekirjoitukset" name="signatures">'
            "<content><p>Helsingissä 19 päivänä lokakuuta 2018</p>"
            "<p><signature><role refersTo=\"\">Tasavallan Presidentti</role>"
            "<person refersTo=\"\">Sauli Niinistö</person></signature></p>"
            "</content></hcontainer></hcontainer>"
            '<hcontainer name="attachments"><content>'
            "<p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2099.</p>"
            "</content></hcontainer>"
        ),
    ),
)
def test_cross_act_optional_body_tail_cannot_hide_commencement(
    body_tail: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b"</body>",
        body_tail.encode() + b"</body>",
        1,
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert "2099" in residual.clause_snippet


def test_cross_act_long_schedule_residual_keeps_offending_trailing_unit() -> None:
    source_bytes = _cross_act_xml(
        schedule_text=(
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019."
            + (" " * 300)
            + "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
            "1 päivänä marraskuuta 2018."
        ),
        extra_content=(
            "<p>Tämä laki astuu voimaan 23 päivänä lokakuuta 2018.</p>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert "astuu voimaan" in residual.clause_snippet
    assert len(residual.clause_snippet) <= 400


@pytest.mark.parametrize("offender_length", (397, 398, 399))
def test_bounded_failure_snippet_never_expands_near_limit_offender(
    offender_length: int,
) -> None:
    offender = "O" * offender_length

    snippet = _bounded_failure_snippet(
        context="C" * 500,
        offending_text=offender,
    )

    assert snippet == offender
    assert len(snippet) <= 400


def test_exact_split_target_frame_uses_one_canonical_target_parser() -> None:
    source_bytes = _split_cross_act_target_xml()

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is not None
    assert qualification.cross_act_commencement_residual is None


@pytest.mark.parametrize(
    ("source_bytes", "expected_reason", "expected_effective_date"),
    (
        (
            _split_cross_act_target_xml().replace(
                b'<block name="substitutions-originals">',
                (
                    b'<block name="unexpected">Selite.</block>'
                    b'<block name="substitutions-originals">'
                ),
            ),
            "fi_cross_act_commencement_preamble_unqualified",
            None,
        ),
        (
            _split_cross_act_target_xml().replace(
                b"sellaisena kuin se on laissa 500/2018, seuraavasti:",
                b"sellaisena kuin se on laissa 500/2018.",
            ),
            "fi_cross_act_commencement_target_unqualified",
            dt.date(2018, 10, 22),
        ),
        (
            _split_cross_act_target_xml().replace(
                (
                    b" voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s,</block>"
                    b'<block name="substitutions-originals">sellaisena'
                ),
                (
                    b" voimaantulo,</block>"
                    b'<block name="substitutions-originals">'
                    b"s\xc3\xa4\xc3\xa4nn\xc3\xb6s, sellaisena"
                ),
            ),
            "fi_cross_act_commencement_target_unqualified",
            dt.date(2018, 10, 22),
        ),
        (
            _split_cross_act_target_xml().replace(
                (
                    b" voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s,</block>"
                    b'<block name="substitutions-originals">sellaisena'
                ),
                (
                    b",</block>"
                    b'<block name="substitutions-originals">'
                    b"voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s, sellaisena"
                ),
            ),
            "fi_cross_act_commencement_target_unqualified",
            dt.date(2018, 10, 22),
        ),
        (
            _split_cross_act_target_xml().replace(
                b"sellaisena kuin se on laissa 500/2018, seuraavasti:",
                b"seuraavasti:",
            ),
            "fi_cross_act_commencement_target_unqualified",
            dt.date(2018, 10, 22),
        ),
    ),
)
def test_split_target_frame_with_extra_or_unclosed_block_is_typed_residual(
    source_bytes: bytes,
    expected_reason: str,
    expected_effective_date: dt.date | None,
) -> None:
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == expected_reason
    assert model.effective_date_with_step() == (
        expected_effective_date,
        (
            FI_TYPED_ENTRY_INTO_FORCE_STEP
            if expected_effective_date is not None
            else FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP
        ),
    )


def test_reversed_split_target_blocks_are_typed_residual() -> None:
    tree = etree.fromstring(_split_cross_act_target_xml())
    container = tree.find(
        "./{*}act/{*}preamble/{*}formula[@name='enactingClause']/"
        "{*}blockContainer"
    )
    assert container is not None
    blocks = tuple(container)
    assert len(blocks) == 2
    container[:] = reversed(blocks)
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )


@pytest.mark.parametrize(
    "target_phrase",
    (
        "muu säännös, ei voimaantulosäännös",
        "voimaantulosäännöksessä tarkoitettu maksu",
        "muu säännös ja voimaantulosäännös",
        (
            "voimaantulosäännös, sellaisena kuin se on laissa 1/2020, "
            "koskeva maksu"
        ),
        (
            "voimaantulosäännös, sellaisena kuin se on muu säännös "
            "laissa 1/2020"
        ),
    ),
)
def test_incidental_commencement_noun_is_owned_without_minting_change(
    target_phrase: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        "voimaantulosäännös".encode(),
        target_phrase.encode(),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.authority is None


def test_affected_document_not_bound_to_target_can_only_emit_residual() -> None:
    source_bytes = _cross_act_xml().replace(
        "voimaantulosäännös".encode(),
        "muu säännös, voimaantulosäännös".encode(),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )


@pytest.mark.parametrize(
    "inserted_after_verb",
    (
        "sana. ",
        "sana ja ",
        "muu säännös sekä ",
        ", jos ",
        "ehdollisesti ",
    ),
)
def test_unbound_action_mention_cannot_mint_cross_act_change(
    inserted_after_verb: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b"</i> Harmaan talouden",
        b"</i> " + inserted_after_verb.encode() + b"Harmaan talouden",
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


def test_unbound_participle_cannot_mint_cross_act_change() -> None:
    source_bytes = _cross_act_xml(operative_verb="muuttanut")

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


def test_ministry_opening_cannot_bind_parliamentary_finite_verb() -> None:
    source_bytes = _cross_act_xml().replace(
        b'<formula name="enactingClause"><blockContainer>',
        (
            b'<formula name="enactingClause">'
            b"<p>Liikenneministeri\xc3\xb6 on</p><blockContainer>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


def test_real_version_qualifier_href_is_not_misbound_as_target_statute() -> None:
    source_bytes = get_corpus_store().read_source("1987/1")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="1987/1",
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="1987/1",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(1987, 1, 15)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert model.effective_date_with_step() == (
        dt.date(1987, 1, 15),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


@pytest.mark.parametrize(
    ("source_bytes", "reason_code", "expected_status"),
    (
        (
            _cross_act_xml(href="/akn/fi/act/statute/2018/414/extra"),
            "fi_cross_act_commencement_target_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
    ),
)
def test_cross_act_commencement_near_misses_bank_non_authorizing_residual(
    source_bytes: bytes,
    reason_code: str,
    expected_status: FixedEntryIntoForceQualificationStatus,
) -> None:
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is expected_status
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == reason_code
    assert residual.replay_authorized is False


def test_cross_act_lane_preserves_own_date_across_typed_benign_tail() -> None:
    source_bytes = _cross_act_xml(
        extra_content=(
            "<p>Ennen tämän lain voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin.</p>"
        )
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert residual.replay_authorized is False


@pytest.mark.parametrize(
    "gap_location",
    ("content_text", "schedule_tail", "own_tail", "transition_tail"),
)
def test_cross_act_direct_mixed_text_gap_blocks_all_authority(
    gap_location: str,
) -> None:
    source_bytes = _cross_act_xml(
        extra_content=(
            "<p>Ennen tämän lain voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin.</p>"
        )
    )
    tree = etree.fromstring(source_bytes)
    act = tree.find("./{*}act")
    assert act is not None
    content = act.find(
        "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/{*}content"
    )
    assert content is not None
    semantic_gap = (
        "Tämä laki astuu voimaan 23 päivänä lokakuuta 2018."
    )
    if gap_location == "content_text":
        content.text = semantic_gap
    else:
        child_index = {
            "schedule_tail": 0,
            "own_tail": 1,
            "transition_tail": 2,
        }[gap_location]
        content[child_index].tail = semantic_gap
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert semantic_gap in residual.clause_snippet
    assert model.effective_date_with_step() == (
        None,
        FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    )


def test_cross_act_direct_whitespace_gaps_preserve_qualified_change() -> None:
    tree = etree.fromstring(_cross_act_xml())
    act = tree.find("./{*}act")
    assert act is not None
    content = act.find(
        "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/{*}content"
    )
    assert content is not None
    content.text = "\n    "
    for paragraph in content:
        paragraph.tail = "\n    "
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.cross_act_commencement_change is not None
    assert qualification.cross_act_commencement_residual is None


@pytest.mark.parametrize(
    "gap_location",
    (
        "act_text",
        "meta_tail",
        "preface_tail",
        "preamble_tail",
        "body_tail",
        "preamble_text",
        "formula_text",
        "block_container_text",
        "block_tail",
        "formula_tail",
        "block_container_tail",
    ),
)
def test_cross_act_direct_source_frame_gap_blocks_all_authority(
    gap_location: str,
) -> None:
    tree = etree.fromstring(_cross_act_xml())
    act = tree.find("./{*}act")
    assert act is not None
    elements = {
        "meta": act.find("./{*}meta"),
        "preface": act.find("./{*}preface"),
        "preamble": act.find("./{*}preamble"),
        "body": act.find("./{*}body"),
        "formula": act.find("./{*}preamble/{*}formula"),
        "block_container": act.find(
            "./{*}preamble/{*}formula/{*}blockContainer"
        ),
        "block": act.find(
            "./{*}preamble/{*}formula/{*}blockContainer/{*}block"
        ),
    }
    assert all(element is not None for element in elements.values())
    semantic_gap = (
        "Tämä laki astuu voimaan 23 päivänä lokakuuta 2018."
    )
    if gap_location == "act_text":
        act.text = semantic_gap
    else:
        element_name, slot = gap_location.rsplit("_", 1)
        element = elements[element_name]
        assert element is not None
        if slot == "text":
            element.text = semantic_gap
        else:
            element.tail = semantic_gap
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )
    assert model.effective_date_with_step() == (
        None,
        FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    )


def test_cross_act_unowned_optional_formula_opening_blocks_all_authority() -> None:
    tree = etree.fromstring(_cross_act_xml())
    formula = tree.find(
        "./{*}act/{*}preamble/{*}formula[@name='enactingClause']"
    )
    assert formula is not None
    opening = etree.Element("p")
    opening.text = (
        "Tämä laki astuu voimaan 23 päivänä lokakuuta 2018."
    )
    formula.insert(0, opening)
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


@pytest.mark.parametrize(
    "node_kind",
    ("none", "comment", "processing_instruction"),
)
def test_cross_act_one_schedule_unit_is_typed_unresolved(
    node_kind: str,
) -> None:
    tree = etree.fromstring(_cross_act_xml())
    content = tree.find(
        "./{*}act/{*}body/"
        "{*}hcontainer[@name='statuteTextWrapper']/{*}content"
    )
    assert content is not None
    content.remove(content[1])
    if node_kind != "none":
        unit = (
            etree.Comment("semantic")
            if node_kind == "comment"
            else etree.ProcessingInstruction("semantic", "value")
        )
        content.append(unit)
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )


@pytest.mark.parametrize("node_kind", ("comment", "processing_instruction"))
def test_cross_act_non_element_body_unit_is_typed_unresolved(
    node_kind: str,
) -> None:
    tree = etree.fromstring(_cross_act_xml())
    body = tree.find("./{*}act/{*}body")
    assert body is not None
    unit = (
        etree.Comment("semantic")
        if node_kind == "comment"
        else etree.ProcessingInstruction("semantic", "value")
    )
    body.insert(0, unit)
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )


@pytest.mark.parametrize(
    ("container_role", "expected_reason"),
    (
        (
            "act",
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "preface",
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "body",
            "fi_cross_act_commencement_wrapper_unqualified",
        ),
    ),
)
def test_cross_act_unexpected_source_unit_is_typed_unresolved(
    container_role: str,
    expected_reason: str,
) -> None:
    tree = etree.fromstring(_cross_act_xml())
    act = tree.find("./{*}act")
    assert act is not None
    container = (
        act
        if container_role == "act"
        else act.find(f"./{{*}}{container_role}")
    )
    assert container is not None
    unexpected = etree.SubElement(container, "unexpected")
    unexpected.text = (
        "Tämä laki astuu voimaan 23 päivänä lokakuuta 2018."
    )
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == expected_reason


@pytest.mark.parametrize("node_kind", ("comment", "processing_instruction"))
@pytest.mark.parametrize("insertion_index", (0, 2, 3))
def test_cross_act_non_element_content_unit_is_typed_unresolved(
    node_kind: str,
    insertion_index: int,
) -> None:
    source_bytes = _cross_act_xml(
        extra_content=(
            "<p>Ennen tämän lain voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin.</p>"
        )
    )
    tree = etree.fromstring(source_bytes)
    act = tree.find("./{*}act")
    assert act is not None
    content = act.find(
        "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/{*}content"
    )
    assert content is not None
    unit = (
        etree.Comment("semantic")
        if node_kind == "comment"
        else etree.ProcessingInstruction("semantic", "value")
    )
    content.insert(insertion_index, unit)
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert model.effective_date_with_step() == (
        None,
        FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    )


@pytest.mark.parametrize(
    "node_role",
    (
        "act",
        "preface",
        "title_paragraph",
        "doc_title",
        "preamble",
        "formula",
        "block_container",
        "substitutions_block",
        "operative_verb",
        "affected_document",
        "body",
        "wrapper",
        "content",
        "schedule_paragraph",
        "own_paragraph",
        "transition_paragraph",
    ),
)
def test_cross_act_foreign_namespace_on_load_bearing_node_cannot_authorize(
    node_role: str,
) -> None:
    source_bytes = _cross_act_xml(
        extra_content=(
            "<p>Ennen tämän lain voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin.</p>"
        )
    )
    tree = etree.fromstring(source_bytes)
    act = tree.find("./{*}act")
    assert act is not None
    paths = {
        "preface": "./{*}preface",
        "title_paragraph": "./{*}preface/{*}p",
        "doc_title": "./{*}preface/{*}p/{*}docTitle",
        "preamble": "./{*}preamble",
        "formula": "./{*}preamble/{*}formula",
        "block_container": (
            "./{*}preamble/{*}formula/{*}blockContainer"
        ),
        "substitutions_block": (
            "./{*}preamble/{*}formula/{*}blockContainer/{*}block"
        ),
        "operative_verb": (
            "./{*}preamble/{*}formula/{*}blockContainer/{*}block/{*}i"
        ),
        "affected_document": (
            "./{*}preamble/{*}formula/{*}blockContainer/{*}block/"
            "{*}affectedDocument"
        ),
        "body": "./{*}body",
        "wrapper": (
            "./{*}body/{*}hcontainer[@name='statuteTextWrapper']"
        ),
        "content": (
            "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/{*}content"
        ),
        "schedule_paragraph": (
            "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/"
            "{*}content/{*}p[1]"
        ),
        "own_paragraph": (
            "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/"
            "{*}content/{*}p[2]"
        ),
        "transition_paragraph": (
            "./{*}body/{*}hcontainer[@name='statuteTextWrapper']/"
            "{*}content/{*}p[3]"
        ),
    }
    node = act if node_role == "act" else act.find(paths[node_role])
    assert node is not None
    node.tag = (
        "{urn:lawvm:test:foreign}"
        + etree.QName(node).localname
    )
    source_bytes = etree.tostring(tree, encoding="utf-8")
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    late_operative_roles = {"operative_verb", "affected_document"}
    if node_role in late_operative_roles:
        assert (
            qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.QUALIFIED
        )
        assert qualification.authority is not None
        assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    else:
        assert (
            qualification.qualification_status
            is FixedEntryIntoForceQualificationStatus.UNRESOLVED
        )
        assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.replay_authorized is False
    expected_step = (
        (
            dt.date(2018, 10, 22),
            FI_TYPED_ENTRY_INTO_FORCE_STEP,
        )
        if node_role in late_operative_roles
        else (
            None,
            FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
        )
    )
    assert model.effective_date_with_step() == expected_step


@pytest.mark.parametrize(
    "extra_content",
    (
        (
            "<p>Tämä laki tulee voimaan 23 päivänä lokakuuta "
            "2018.</p>"
        ),
        (
            "<p><quotedText>Tämä laki tulee voimaan 23 päivänä "
            "lokakuuta 2018.</quotedText></p>"
        ),
        (
            "<p>Tämä laki on voimassa 31 päivään joulukuuta "
            "2018.</p>"
        ),
        "<p>Unowned trailing unit.</p>",
        (
            "<p>Tämä laki astuu voimaan 23 päivänä lokakuuta "
            "2018.</p>"
        ),
        (
            "<p>Tämän lain voimaantulopäivä on 23 päivänä "
            "lokakuuta 2018.</p>"
        ),
        (
            "<p>Tämä laki saatetaan voimaan 23 päivänä lokakuuta "
            "2018.</p>"
        ),
        (
            "<p>Lain voimassaolo alkaa 23 päivänä lokakuuta "
            "2018.</p>"
        ),
        (
            "<p>Voimaantulo tapahtuu 23 päivänä lokakuuta "
            "2018.</p>"
        ),
        (
            "<p>Valtioneuvoston asetuksella säädetään tämän lain "
            "voimaantulosta.</p>"
        ),
    ),
)
def test_cross_act_trailing_meta_claim_blocks_positional_own_authority(
    extra_content: str,
) -> None:
    source_bytes = _cross_act_xml(extra_content=extra_content)
    tree = etree.fromstring(source_bytes)
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_wrapper_unqualified"
    )
    assert model.effective_date_with_step() == (
        None,
        FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    )


def test_unrelated_affected_document_wrapper_never_emits_cross_act_residual() -> None:
    source_bytes = _cross_act_xml(
        extra_content="<p>Unowned trailing unit.</p>"
    ).replace(
        b"voimaantulos\xc3\xa4\xc3\xa4nn\xc3\xb6s seuraavasti:",
        b"liitteess\xc3\xa4 olevat maksut seuraavasti:",
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is None


@pytest.mark.parametrize(
    ("source_bytes", "reason_code", "expected_status"),
    (
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta ja 2 luku tulevat "
                    "kuitenkin voimaan jo 1 päivänä marraskuuta 2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta ja tuntematon kohde "
                    "tulevat kuitenkin voimaan jo 1 päivänä marraskuuta "
                    "2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n otsikko tulee kuitenkin voimaan jo "
                    "1 päivänä marraskuuta 2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta, mutta ei 23 kohta, "
                    "tulee kuitenkin voimaan jo 1 päivänä marraskuuta "
                    "2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin "
                    "voimaan jo 1 päivänä marraskuuta 2018. "
                    "Lain 6 §:n 1 momentin 23 kohta tulee kuitenkin "
                    "voimaan jo 2 päivänä marraskuuta 2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin "
                    "voimaan jo 1 päivänä marraskuuta 2018 ja lain "
                    "6 §:n 1 momentin 23 kohta tulee kuitenkin voimaan jo "
                    "2 päivänä marraskuuta 2018."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text=(
                    "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
                    "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin "
                    "voimaan jo 1 päivänä marraskuuta 2018 ja 23 kohta "
                    "kumotaan."
                )
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text="Tunnistamaton voimaantuloaineisto."
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                schedule_text="Tunnistamaton voimaantuloaineisto.",
                own_text="Tunnistamaton oma voimaantuloaineisto.",
            ),
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        ),
        (
            _cross_act_xml(
                own_text="Tunnistamaton oma voimaantuloaineisto.",
            ),
            "fi_cross_act_commencement_own_clause_unqualified",
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        ),
        (
            _cross_act_xml(
                schedule_text="Tunnistamaton voimaantuloaineisto."
            ).replace(
                b"<i>muutetaan</i> Harmaan talouden",
                b"<span><i>muutetaan</i></span> Harmaan talouden",
            ),
            "fi_cross_act_commencement_preamble_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(
                href="/malformed/affected-document",
                schedule_text="Tunnistamaton voimaantuloaineisto.",
            ),
            "fi_cross_act_commencement_target_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            _cross_act_xml(operative_verb="kumotaan"),
            "fi_cross_act_commencement_preamble_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
    ),
)
def test_exact_foreign_cross_act_frame_accounts_for_residual_and_own_date(
    source_bytes: bytes,
    reason_code: str,
    expected_status: FixedEntryIntoForceQualificationStatus,
) -> None:
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is expected_status
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == reason_code
    assert residual.replay_authorized is False
    if expected_status is FixedEntryIntoForceQualificationStatus.QUALIFIED:
        authority = qualification.authority
        assert authority is not None
        assert authority.effective_date == dt.date(2018, 10, 22)
    else:
        assert qualification.authority is None


def test_cross_act_malformed_affected_document_href_is_self_evidencing() -> None:
    malformed_href = "/malformed/affected-document"
    source_bytes = _cross_act_xml(href=malformed_href)

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert malformed_href in residual.clause_snippet
    assert "muutetaan" in residual.clause_snippet


def test_cross_act_competing_affected_documents_are_self_evidencing() -> None:
    source_bytes = _cross_act_xml().replace(
        b"</affectedDocument> ",
        (
            b"</affectedDocument>"
            b'<affectedDocument href="/akn/fi/act/statute/2017/999">'
            b"999/2017</affectedDocument> "
        ),
        1,
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert "414/2018" in residual.clause_snippet
    assert "999/2017" in residual.clause_snippet
    assert len(residual.clause_snippet) <= 400


@pytest.mark.parametrize("element_name", ("quotedText", "quotedStructure", "mod"))
@pytest.mark.parametrize(
    ("paragraph_index", "reason_code", "expected_status"),
    (
        (
            1,
            "fi_cross_act_commencement_schedule_unqualified",
            FixedEntryIntoForceQualificationStatus.QUALIFIED,
        ),
        (
            2,
            "fi_cross_act_commencement_own_clause_unqualified",
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        ),
    ),
)
def test_cross_act_semantic_descendant_markup_is_typed_unresolved(
    element_name: str,
    paragraph_index: int,
    reason_code: str,
    expected_status: FixedEntryIntoForceQualificationStatus,
) -> None:
    tree = etree.fromstring(_cross_act_xml())
    paragraph = tree.find(
        "./{*}act/{*}body/{*}hcontainer[@name='statuteTextWrapper']/"
        f"{{*}}content/{{*}}p[{paragraph_index}]"
    )
    assert paragraph is not None
    paragraph_text = paragraph.text
    assert paragraph_text
    paragraph.text = None
    descendant = etree.SubElement(paragraph, element_name)
    descendant.text = paragraph_text
    source_bytes = etree.tostring(tree, encoding="utf-8")

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert qualification.cross_act_commencement_change is None
    assert qualification.qualification_status is expected_status
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == reason_code
    assert residual.replay_authorized is False


def test_typed_generic_target_frame_prevents_cross_act_surface_reclassification() -> None:
    source_bytes = _cross_act_xml(
        schedule_text="Tunnistamaton voimaantuloaineisto."
    ).replace(
        "voimaantulosäännös".encode(),
        "voimaantulosääntö".encode(),
    )

    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is None
    assert model.effective_date_with_step() == (
        dt.date(2018, 10, 22),
        "text_regex",
    )


@pytest.mark.parametrize(
    "malformed_target",
    (
        "voimaantulosäännös. seuraavasti:",
        "voimaantulo!!!säännös seuraavasti:",
    ),
)
def test_malformed_one_block_target_cannot_reopen_text_regex_lane(
    malformed_target: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        "voimaantulosäännös seuraavasti:".encode(),
        malformed_target.encode(),
    )
    tree = etree.fromstring(source_bytes)
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    qualification = model.effective_date_qualification()

    assert qualification is not None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_target_unqualified"
    )
    assert model.effective_date_with_step() == (
        dt.date(2018, 10, 22),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


def test_compound_own_clause_is_typed_unresolved_without_constructor_failure() -> None:
    source_bytes = _cross_act_xml(
        own_text=(
            "Tämä laki tulee voimaan 22 päivänä lokakuuta 2018. "
            "Ennen lain voimaantuloa voidaan ryhtyä täytäntöönpanotoimiin."
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_own_clause_unqualified"
    )


def test_real_2018_826_owns_its_date_and_exact_foreign_schedule() -> None:
    source_bytes = get_corpus_store().read_source("2018/826")
    assert source_bytes is not None
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert model.effective_date_with_step() == (
        dt.date(2018, 10, 22),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )
    change = model.cross_act_commencement_change()
    assert change is not None
    assert change.target_statute == "2018/414"
    assert change.target_address.path[-1] == ("item", "22")
    assert change.exception_effective_date == dt.date(2018, 11, 1)


def test_real_2020_92_multi_target_schedule_stays_typed_residual() -> None:
    source_bytes = get_corpus_store().read_source("2020/92")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2020/92",
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2020/92",
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2020, 3, 1)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )
    assert model.effective_date_with_step() == (
        dt.date(2020, 3, 1),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


@pytest.mark.parametrize(
    ("source_ref", "expected_date"),
    (
        ("2011/574", dt.date(2011, 6, 1)),
        ("2022/509", dt.date(2022, 8, 1)),
        ("2023/1074", dt.date(2023, 12, 15)),
        ("2024/750", dt.date(2025, 1, 1)),
        ("2025/41", dt.date(2025, 4, 1)),
        ("2018/512", dt.date(2018, 7, 2)),
        ("2021/519", dt.date(2021, 6, 29)),
        ("2004/778", dt.date(2004, 8, 25)),
    ),
)
def test_real_closed_opening_variant_preserves_only_own_date(
    source_ref: str,
    expected_date: dt.date,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == expected_date
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


@pytest.mark.parametrize(
    "opening",
    (
        "Valtioneuvoston päätöksen mukaisesti:",
        (
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty "
            "maa- ja metsätalousministeriön esittelystä,"
        ),
        "Maa- ja metsätalousministeriön päätöksen mukaisesti",
    ),
)
def test_closed_opening_variant_cannot_authorize_foreign_schedule(
    opening: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b'<formula name="enactingClause"><blockContainer>',
        (
            b'<formula name="enactingClause"><p>'
            + opening.encode()
            + b"</p><blockContainer>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2018, 10, 22)
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


@pytest.mark.parametrize(
    "opening",
    (
        "Päätämme maa- ja metsätalousministeriön päätöksen mukaisesti",
        (
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty presidentti "
            "päätti maa- ja metsätalousministeriön esittelystä,"
        ),
        f"{'A' * 70}ministeriön päätöksen mukaisesti",
        "Maa-, ja metsätalousministeriön päätöksen mukaisesti",
    ),
)
def test_unclosed_opening_variant_cannot_authorize_own_or_foreign_state(
    opening: str,
) -> None:
    source_bytes = _cross_act_xml().replace(
        b'<formula name="enactingClause"><blockContainer>',
        (
            b'<formula name="enactingClause"><p>'
            + opening.encode()
            + b"</p><blockContainer>"
        ),
    )

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.UNRESOLVED
    )
    assert qualification.authority is None
    assert qualification.cross_act_commencement_change is None
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )


def test_flat_cross_act_schedule_preserves_terminal_own_date() -> None:
    source_ref = "2014/1083"
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(2015, 1, 1)
    assert qualification.reason_code == (
        FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID
    )
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None


@pytest.mark.parametrize(
    ("source_ref", "expected_date", "expected_residual_reason"),
    (
        (
            "2001/1272",
            dt.date(2002, 1, 1),
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "1994/1274",
            dt.date(1995, 1, 1),
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "1990/246",
            dt.date(1990, 3, 15),
            "fi_cross_act_commencement_target_unqualified",
        ),
        (
            "1995/1089",
            dt.date(1995, 9, 1),
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "1995/1242",
            dt.date(1995, 11, 1),
            "fi_cross_act_commencement_preamble_unqualified",
        ),
        (
            "2024/602",
            dt.date(2025, 1, 1),
            "fi_cross_act_commencement_schedule_unqualified",
        ),
    ),
)
def test_real_inflected_or_hyphenated_cross_act_target_preserves_own_date(
    source_ref: str,
    expected_date: dt.date,
    expected_residual_reason: str,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.authority is not None
    assert qualification.authority.effective_date == expected_date
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == expected_residual_reason
    assert model.effective_date_with_step() == (
        expected_date,
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


@pytest.mark.parametrize(
    "source_ref",
    ("1997/1011", "1997/1012", "1997/1013", "1997/1014"),
)
def test_real_split_cross_act_target_preserves_own_date(
    source_ref: str,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )

    assert qualification.authority is not None
    assert qualification.authority.effective_date == dt.date(1998, 1, 1)
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_preamble_unqualified"
    )
    assert model.effective_date_with_step() == (
        dt.date(1998, 1, 1),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("scope", "unknown_scope"),
        ("activation_kind", "unknown_kind"),
        ("anchor_byte_offset", -1),
        ("anchor_byte_len", -1),
        ("anchor_quote_hash", "sha256:bad"),
        ("rule_id", "wrong_rule"),
        ("source_locator", "wrong/locator"),
    ),
)
def test_malformed_authority_projection_fails_named(
    field: str,
    value: object,
) -> None:
    authority = _authority(
        _xml("<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>")
    )
    projection = project_fixed_entry_into_force_authority(authority)
    assert projection is not None
    cast(dict[str, Any], projection)[field] = value
    with pytest.raises(EffectiveDateAuthorityProjectionError):
        restore_fixed_entry_into_force_authority(projection)


def test_restored_anchor_is_reverified_against_acquired_source_bytes() -> None:
    source_bytes = _xml(
        "<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>"
    )
    qualification = _qualify(source_bytes)
    authority = qualification.authority
    assert authority is not None
    projected = project_fixed_entry_into_force_authority(authority)
    assert projected is not None
    projected["anchor_byte_offset"] = authority.source_anchor.byte_offset + 1
    restored = restore_fixed_entry_into_force_authority(projected)
    assert restored is not None
    tampered_qualification = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.QUALIFIED,
        reason_code=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
        clause_snippet=restored.clause_text,
        authority=restored,
    )
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Unknown",
            effective_date=restored.effective_date,
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            effective_date_qualification=tampered_qualification,
        ),
    )
    with pytest.raises(EffectiveDateAuthoritySourceBindingError):
        model.metadata_surface()


def test_seed_authority_is_reverified_against_claimed_xml_structure() -> None:
    source_bytes = _xml(
        "<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>"
    )
    qualification = _qualify(source_bytes)
    authority = qualification.authority
    assert authority is not None
    changed_bytes = source_bytes.replace(b'name="entryIntoForce"', b'name="entryIntoForcz"')
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(changed_bytes),
        source_ref="2000/1021",
        source_bytes=changed_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Unknown",
            effective_date=authority.effective_date,
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            effective_date_qualification=qualification,
        ),
    )
    with pytest.raises(EffectiveDateAuthoritySourceBindingError):
        model.metadata_surface()


def test_seed_source_issue_title_and_date_are_reverified() -> None:
    source_bytes = _xml(
        "<p>Tämä asetus tulee voimaan 7 päivänä joulukuuta 2000.</p>"
    )
    qualification = _qualify(source_bytes)
    authority = qualification.authority
    assert authority is not None
    for seed in (
        SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 29),
            source_title="Unknown",
            effective_date=authority.effective_date,
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            effective_date_qualification=qualification,
        ),
        SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Forged title",
            effective_date=authority.effective_date,
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            effective_date_qualification=qualification,
        ),
    ):
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(source_bytes),
            source_ref="2000/1021",
            source_bytes=source_bytes,
            metadata_seed=seed,
        )
        with pytest.raises(EffectiveDateAuthoritySourceBindingError):
            model.metadata_surface()


def test_metadata_deferred_seed_cannot_forge_effective_date() -> None:
    source_bytes = (
        b"<akomaNtoso><act><meta><identification><FRBRWork>"
        b'<FRBRdate name="dateIssued" date="2000-11-30"/>'
        b"</FRBRWork></identification><proprietary>"
        b'<dateEntryIntoForce date="2000-12-08"/>'
        b"</proprietary></meta><body/></act></akomaNtoso>"
    )
    qualification = _qualify(source_bytes)
    assert qualification.qualification_status is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Unknown",
            effective_date=dt.date(2000, 12, 9),
            effective_date_step="metadata",
            effective_date_qualification=qualification,
        ),
    )
    with pytest.raises(EffectiveDateAuthoritySourceBindingError):
        model.metadata_surface()


def test_metadata_date_conflicting_with_typed_clause_blocks_temporal_authority() -> None:
    source_bytes = (
        b"<akomaNtoso><act><meta><identification><FRBRWork>"
        b'<FRBRdate name="dateIssued" date="2000-11-30"/>'
        b"</FRBRWork></identification><lifecycle>"
        b'<dateEntryIntoForce date="2000-12-08"/>'
        b"</lifecycle></meta><body/></act></akomaNtoso>"
    )
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    finding_rows: list[dict[str, object]] = []

    def record_finding(**kwargs: object):
        finding_rows.append(dict(kwargs))
        return None

    with pytest.raises(ConflictingEffectiveDateAuthority):
        ProcessTemporalAuthorityContext(
            amendment_id="2000/1021",
            parse_result=parse_clause(
                "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
            ),
            source_model=model,
            record_finding=cast(Any, record_finding),
        ).derive()
    assert [row["kind"] for row in finding_rows] == [
        "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY"
    ]


def test_fixed_typed_clause_without_source_model_date_emits_named_blocker() -> None:
    source_bytes = b"<akomaNtoso><act><body/></act></akomaNtoso>"
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    finding_rows: list[dict[str, object]] = []

    def record_finding(**kwargs: object):
        finding_rows.append(dict(kwargs))
        return None

    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
    ):
        ProcessTemporalAuthorityContext(
            amendment_id="2000/1021",
            parse_result=parse_clause(
                "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
            ),
            source_model=model,
            record_finding=cast(Any, record_finding),
        ).derive()
    assert finding_rows[0]["kind"] == "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED"
    assert finding_rows[0]["detail"] == {
        "effective_step": "absent",
        "effective_date": "",
        "activation_rule_date": "2000-12-07",
        "accepted_independent_steps": (
            "metadata",
            "separate_commencement_law",
            "typed_cross_source_commencement_trigger",
        ),
        "operative_formula_clause_texts": (
            "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.",
        ),
    }


def test_legacy_text_regex_cannot_corroborate_its_own_fixed_clause() -> None:
    source_bytes = (
        b"<akomaNtoso><act><body><p>"
        b"T\xc3\xa4m\xc3\xa4 laki tulee voimaan 7 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 joulukuuta 2000."
        b"</p></body></act></akomaNtoso>"
    )
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    assert model.effective_date_with_step() == (dt.date(2000, 12, 7), "text_regex")

    with pytest.raises(
        UnresolvedAmendmentCommencementAuthority,
        match="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
    ):
        ProcessTemporalAuthorityContext(
            amendment_id="2000/1021",
            parse_result=parse_clause(
                "Tämä laki tulee voimaan 7 päivänä joulukuuta 2000."
            ),
            source_model=model,
            record_finding=cast(Any, lambda **_kwargs: None),
        ).derive()


def test_explicit_legacy_compatibility_owner_can_supply_matching_fixed_date() -> None:
    fixed_clause = "Tämä laki tulee voimaan 1 päivänä helmikuuta 1971."
    source_bytes = (
        "<akomaNtoso><act><meta><identification><FRBRWork>"
        '<FRBRdate name="dateIssued" date="1970-12-23"/>'
        "</FRBRWork></identification></meta>"
        "<preamble><formula name=\"enactingClause\"><p>Eduskunnan "
        "päätöksen mukaisesti säädetään:</p></formula></preamble><body>"
        '<hcontainer name="statuteTextWrapper"><content>'
        "<p>Täten kumotaan oikeudenkäymiskaaren 8 luvun 2 §:n 5 kohta.</p>"
        f"<p>{fixed_clause} Kuitenkin on aikaisempaa lakia sovellettava "
        "vireillä oleviin asioihin.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="1970/829",
        source_bytes=source_bytes,
    )
    qualification = model.effective_date_qualification()
    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert model.effective_date_with_step() == (dt.date(1971, 2, 1), "text_regex")
    finding_rows: list[dict[str, object]] = []

    result = ProcessTemporalAuthorityContext(
        amendment_id="1970/829",
        parse_result=parse_clause(fixed_clause),
        source_model=model,
        record_finding=cast(
            Any,
            lambda **kwargs: finding_rows.append(dict(kwargs)),
        ),
    ).derive()

    assert result.effective_date == dt.date(1971, 2, 1)
    assert result.effective_step == "text_regex"
    assert any(
        row["kind"] == "TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED"
        for row in finding_rows
    )

    conflict_rows: list[dict[str, object]] = []
    with pytest.raises(ConflictingEffectiveDateAuthority):
        ProcessTemporalAuthorityContext(
            amendment_id="1970/829",
            parse_result=parse_clause(
                "Tämä laki tulee voimaan 1 päivänä maaliskuuta 1971."
            ),
            source_model=model,
            record_finding=cast(
                Any,
                lambda **kwargs: conflict_rows.append(dict(kwargs)),
            ),
        ).derive()
    assert conflict_rows[-1]["kind"] == "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY"

    no_typed_clause = ProcessTemporalAuthorityContext(
        amendment_id="1970/829",
        parse_result=parse_clause("Täten kumotaan lain 2 §."),
        source_model=model,
        record_finding=cast(Any, lambda **_kwargs: None),
    ).derive()
    assert no_typed_clause.effective_date == dt.date(1971, 2, 1)
    assert no_typed_clause.effective_step == "text_regex"


def test_real_deferred_text_regex_without_typed_clause_remains_accounted() -> None:
    source_bytes = get_corpus_store().read_source("1927/70")
    assert source_bytes is not None
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="1927/70",
        source_bytes=source_bytes,
    )
    qualification = model.effective_date_qualification()
    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )

    result = ProcessTemporalAuthorityContext(
        amendment_id="1927/70",
        parse_result=parse_clause(""),
        source_model=model,
        record_finding=cast(Any, lambda **_kwargs: None),
    ).derive()

    assert result.effective_step == "text_regex"
    assert result.effective_date is not None


def _element_text(element: etree._Element) -> str:
    parts = tuple(element.itertext())
    if any(type(part) is not str for part in parts):
        raise TypeError("source element text must contain exact strings")
    return "".join(cast(tuple[str, ...], parts))


def _named_elements(
    tree: etree._Element,
    localname: str,
) -> tuple[etree._Element, ...]:
    return tuple(
        element
        for element in tree.iter()
        if type(element.tag) is str and etree.QName(element).localname == localname
    )


_LAW_WIDE_2020 = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2020."
_CLOSED_PROVISION_SENTENCE = (
    "Sen 18 luvun 19 § tulee kuitenkin voimaan jo 1 päivänä toukokuuta 2019."
)
_INSERTION_ENACTING_CLAUSE = (
    "muutetaan 2 §, sellaisina kuin ne ovat laissa (611/2017), "
    "ja lisätään vesilain (587/2011) 18 lukuun uusi 19 § seuraavasti:"
)


def _own_law_xml(
    paragraphs: str,
    *,
    enacting: str = _INSERTION_ENACTING_CLAUSE,
) -> bytes:
    return (
        "<akomaNtoso><act><preamble>"
        f'<formula name="enactingClause"><p>{enacting}</p></formula>'
        "</preamble><body>"
        '<hcontainer name="entryIntoForce"><content>'
        f"{paragraphs}</content></hcontainer>"
        "</body></act></akomaNtoso>"
    ).encode()


def _qualify_own_law(source_bytes: bytes) -> FixedEntryIntoForceQualification:
    return qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2019/505",
        source_bytes=source_bytes,
    )


def _assert_vesilaki_companion(authority: FixedEntryIntoForceAuthority) -> None:
    assert authority.effective_date == dt.date(2020, 1, 1)
    assert authority.rule_id == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert authority.surface_rule_id == "meta_parse:commencement"
    assert authority.excluded_target_state_commencements == ()
    assert len(authority.provision_scoped_commencements) == 1
    companion = authority.provision_scoped_commencements[0]
    assert type(companion) is OwnLawProvisionScopedCommencement
    assert type(companion) is not ExcludedTargetStateCommencement
    assert type(companion) is not CrossSourceCommencementTrigger
    assert type(companion) is not ExactAddressCommencementOverride
    assert companion.target_statute_id == "2011/587"
    assert companion.provision == LegalAddress(
        path=(("chapter", "18"), ("section", "19"))
    )
    assert companion.effective_date == dt.date(2019, 5, 1)
    assert companion.effective_date < authority.effective_date
    assert companion.temporal_qualifier is CommencementTemporalQualifier.JO
    assert companion.rule_id == FI_OWN_LAW_PROVISION_SCOPED_COMMENCEMENT_RULE_ID
    assert companion.surface_rule_id == "meta_parse:commencement_target_provision"
    assert companion.scope is MetaClauseScope.TARGET_PROVISION
    assert companion.source_locator.startswith("hcontainer:name=entryIntoForce/")
    assert not companion.source_locator.startswith(
        "hcontainer:name=statuteTextWrapper"
    )


def test_provision_scoped_commencement_qualifies_beside_ordering_date() -> None:
    routing = parse_routing_surface(_INSERTION_ENACTING_CLAUSE, source_year=2019)
    assert all(
        citation.normalized_id != "2011/587" for citation in routing.target_citations
    )
    one_paragraph = _qualify_own_law(
        _own_law_xml(
            f"<p>{_LAW_WIDE_2020} {_CLOSED_PROVISION_SENTENCE}</p>"
        )
    )
    across_paragraphs = _qualify_own_law(
        _own_law_xml(
            f"<p>{_LAW_WIDE_2020}</p><p>{_CLOSED_PROVISION_SENTENCE}</p>"
        )
    )
    for qualification in (one_paragraph, across_paragraphs):
        assert qualification.qualification_status is (
            FixedEntryIntoForceQualificationStatus.QUALIFIED
        )
        assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
        assert qualification.cross_source_commencement_trigger is None
        assert qualification.cross_act_commencement_change is None
        authority = qualification.authority
        assert authority is not None
        _assert_vesilaki_companion(authority)
        projected = project_fixed_entry_into_force_authority(authority)
        assert projected is not None
        assert restore_fixed_entry_into_force_authority(projected) == authority
        missing_key = dict(projected)
        del missing_key["provision_scoped_commencements"]
        with pytest.raises(EffectiveDateAuthorityProjectionError):
            restore_fixed_entry_into_force_authority(missing_key)
        companion = authority.provision_scoped_commencements[0]
        with pytest.raises(ValueError, match="statuteTextWrapper"):
            replace(
                companion,
                source_locator=(
                    "hcontainer:name=statuteTextWrapper/content/p"
                    "[provision-scoped@byte:0]"
                ),
            )
        failures: list[str] = []
        walked = _decide_fixed_authority(authority, failures=failures)
        assert failures == []
        assert walked["reason_code"] is (
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
        )
        empty_failures: list[str] = []
        without_companion = replace(authority, provision_scoped_commencements=())
        empty_walk = _decide_fixed_authority(
            without_companion,
            failures=empty_failures,
        )
        assert empty_failures == []
        assert empty_walk["evidence_commitment_root"] != walked["evidence_commitment_root"]


@pytest.mark.parametrize(
    "tail",
    (
        "Sen 18 luvun 19 § tulee kuitenkin voimaan vasta 1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 § tulee kuitenkin voimaan jo heti 1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 § tulee kuitenkin voimaan jo 1 päivänä toukokuuta 2019 ja sovelletaan.",
        "Tämä laki tulee voimaan jo 1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 § tulee kuitenkin voimaan 1 päivänä toukokuuta 2019.",
    ),
)
def test_provision_commencement_outside_the_closed_production_stays_deferred(
    tail: str,
) -> None:
    if tail.startswith("Sen 18") or tail.startswith("Tämä laki tulee voimaan jo"):
        clauses = extract_meta_surface_clauses(tail)
        if tail.startswith("Tämä laki tulee voimaan jo"):
            assert clauses[0].temporal_shape is MetaClauseTemporalShape.COMPLEX_OR_PHASED
            assert clauses[0].effective_date == ""
        elif " vasta " in tail or "jo heti" in tail or tail.endswith("sovelletaan."):
            assert clauses[0].effective_date == ""
            assert clauses[0].temporal_qualifier == ""
        else:
            assert clauses[0].effective_date == "2019-05-01"
            assert clauses[0].temporal_qualifier == ""
    qualification = _qualify_own_law(
        _own_law_xml(f"<p>{_LAW_WIDE_2020} {tail}</p>")
    )
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )


def test_second_law_wide_date_and_later_companion_stay_deferred() -> None:
    second_law_wide = _qualify_own_law(
        _own_law_xml(
            "<p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2020. "
            "Tämä laki tulee voimaan 2 päivänä tammikuuta 2020. "
            f"{_CLOSED_PROVISION_SENTENCE}</p>"
        )
    )
    later_companion = _qualify_own_law(
        _own_law_xml(
            "<p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
            f"{_CLOSED_PROVISION_SENTENCE}</p>"
        )
    )
    assert second_law_wide.authority is None
    assert second_law_wide.reason_code == "fi_entry_into_force_legacy_family_conflict"
    assert later_companion.authority is None
    assert later_companion.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )


@pytest.mark.parametrize(
    "enacting",
    (
        (
            "muutetaan 2 §, sellaisina kuin se on laissa 611/2017, "
            "ja lisätään 18 lukuun uusi 19 § seuraavasti:"
        ),
        (
            "muutetaan vesilain (587/2011) ja maankäyttö- ja rakennuslain "
            "(132/1999) 3 §, sellaisina kuin ne ovat laissa 611/2017, "
            "ja lisätään 18 lukuun uusi 19 § seuraavasti:"
        ),
        "muutetaan vesilain (587/2011) 2 § seuraavasti:",
    ),
)
def test_missing_insertion_statute_keeps_the_container_deferred(enacting: str) -> None:
    assert parse_insertion_affected_statute(enacting, 2019) is None
    qualification = _qualify_own_law(
        _own_law_xml(
            f"<p>{_LAW_WIDE_2020} {_CLOSED_PROVISION_SENTENCE}</p>",
            enacting=enacting,
        )
    )
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )


def test_unparsed_paragraph_blocks_the_provision_companion() -> None:
    qualification = _qualify_own_law(
        _own_law_xml(
            f"<p>{_LAW_WIDE_2020}</p><p>Toinen kappale.</p>"
            f"<p>{_CLOSED_PROVISION_SENTENCE}</p>"
        )
    )
    assert qualification.authority is None
    assert qualification.reason_code == (
        "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
    )


def _entry_paragraph_texts(tree: etree._Element) -> tuple[str, ...]:
    return tuple(
        _element_text(paragraph)
        for container in _named_elements(tree, "hcontainer")
        if container.get("name") == "entryIntoForce"
        for paragraph in container.iter()
        if type(paragraph.tag) is str and etree.QName(paragraph).localname == "p"
    )


def test_2019_505_attaches_the_provision_companion_beside_2020() -> None:
    source_bytes = get_corpus_store().read_source("2019/505")
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2019/505",
        source_bytes=source_bytes,
    )
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    authority = qualification.authority
    assert authority is not None
    _assert_vesilaki_companion(authority)
    readings = _scoped_commencement_effective_overrides(tree, "2019/505")
    assert not readings.refusals
    [override] = readings.sections
    assert override.target_statute == "2019/505"
    assert override.chapter_section_map() == {"18": {"19"}}
    assert override.effective_date == dt.date(2019, 5, 1)
    assert authority.provision_scoped_commencements[0].target_statute_id != override.target_statute
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2019/505",
        source_bytes=source_bytes,
    )
    assert model.effective_date_with_step() == (
        dt.date(2020, 1, 1),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )


def _assert_law_wide_ordering_date(
    source_ref: str,
    expected_date: dt.date,
) -> FixedEntryIntoForceAuthority:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert qualification.reason_code != (
        "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == expected_date
    assert authority.surface_rule_id == "meta_parse:commencement"
    assert authority.provision_scoped_commencements == ()
    assert qualification.cross_source_commencement_trigger is None
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert model.effective_date_with_step() == (
        expected_date,
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )
    return authority


def _witness_ids(paragraph: str) -> tuple[str, ...]:
    return tuple(
        clause.witness.rule_id
        for clause in extract_meta_surface_clauses(paragraph)
        if clause.witness is not None
    )


def test_accounted_transition_tails_qualify_with_the_law_wide_date() -> None:
    _assert_law_wide_ordering_date("2017/257", dt.date(2017, 5, 16))
    _assert_law_wide_ordering_date("2017/611", dt.date(2018, 1, 1))
    _assert_law_wide_ordering_date("2017/975", dt.date(2018, 1, 1))

    store = get_corpus_store()
    savings_bytes = store.read_source("2017/257")
    assert savings_bytes is not None
    savings_paragraphs = _entry_paragraph_texts(etree.fromstring(savings_bytes))
    assert _witness_ids(savings_paragraphs[1]) == (
        PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
    )

    pending_bytes = store.read_source("2017/611")
    assert pending_bytes is not None
    pending_paragraphs = _entry_paragraph_texts(etree.fromstring(pending_bytes))
    assert _witness_ids(pending_paragraphs[1]) == (
        PENDING_MATTER_PRIOR_RULES_RULE_ID,
    )
    assert PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID not in _witness_ids(
        pending_paragraphs[1]
    )
    assert _witness_ids(pending_paragraphs[2]) == (
        REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    )
    assert _witness_ids(pending_paragraphs[3]) == (
        SPECIAL_RIGHT_GRANT_RULE_ID,
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    )

    remand_bytes = store.read_source("2017/975")
    assert remand_bytes is not None
    remand_paragraphs = _entry_paragraph_texts(etree.fromstring(remand_bytes))
    assert len(remand_paragraphs) == 4
    assert _witness_ids(remand_paragraphs[1]) == (
        "meta_parse:precommencement_applicability_transition",
    )
    assert set(_witness_ids(remand_paragraphs[2])) == {
        "meta_parse:precommencement_applicability_transition",
    }
    assert len(_witness_ids(remand_paragraphs[2])) == 2
    assert _witness_ids(remand_paragraphs[3]) == (
        REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    )


def test_remand_tail_is_admitted_without_the_broad_transition_cue() -> None:
    commencement = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2018."
    remand = (
        "Jos muutoksenhakutuomioistuin kumoaa päätöksen, johon on sovellettava "
        "tämän lain voimaan tullessa voimassa olleita säännöksiä ja palauttaa "
        "asian kokonaisuudessaan uudelleen käsiteltäväksi, asia käsitellään ja "
        "ratkaistaan tämän lain säännösten mukaisesti."
    )
    qualification = _qualify(_xml(f"<p>{commencement}</p><p>{remand}</p>"))
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(2018, 1, 1)
    assert authority.clause_text == commencement
    assert "sovelletaan" not in remand
    assert "voimaantuloa" not in remand

    continuation = (
        "Oikeus voidaan myöntää myös, jos oikeus käyttää määräajan toiselle "
        "kuuluvaa vesivoimaa on perustunut asianosaisten väliseen sopimukseen."
    )
    deferred = _qualify(_xml(f"<p>{commencement}</p><p>{continuation}</p>"))
    assert deferred.authority is None
    assert deferred.reason_code == (
        "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
    )

    heading = _qualify(
        _xml(f"<p>{commencement}</p><p>Siirtymäsäännös.</p>")
    )
    assert heading.authority is None
    assert heading.reason_code == (
        "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
    )


_ORDERING_DATE_SENTENCE = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2027."
_NAMED_IMPLEMENTATION_TAIL = (
    "Ennen tämän lain voimaantuloa voidaan ryhtyä lain "
    "täytäntöönpanon edellyttämiin toimenpiteisiin."
)
_NAMED_IMPLEMENTATION_FOR_CLAUSE_TAIL = (
    "Ennen tämän lain voimaantuloa voidaan ryhtyä sen "
    "täytäntöönpanoa varten tarvittaviin toimenpiteisiin."
)
_NAMED_APPLICABILITY_TAIL = (
    "Muutoksenhaussa ennen tämän lain voimaantuloa annettuun "
    "hallintopäätökseen sovelletaan tämän lain voimaan tullessa voimassa "
    "olleita säännöksiä."
)
_NAMED_REMAND_TAIL = (
    "Jos muutoksenhakutuomioistuin kumoaa päätöksen, johon on sovellettava "
    "tämän lain voimaan tullessa voimassa olleita säännöksiä ja palauttaa "
    "asian kokonaisuudessaan uudelleen käsiteltäväksi, asia käsitellään ja "
    "ratkaistaan tämän lain säännösten mukaisesti."
)
_NAMED_SAVINGS_TAIL = (
    "Hankkeeseen, jonka ympäristövaikutukset on arvioitu "
    "ympäristövaikutusten arviointimenettelystä annetun lain (468/1994) "
    "mukaisesti, sovelletaan tämän lain voimaan tullessa voimassa ollutta "
    "11 luvun 3 ja 21 §:ää."
)
_NAMED_PENDING_MATTER_TAIL = (
    "Hallintoviranomaisessa tai tuomioistuimessa tämän lain voimaan "
    "tullessa vireillä olevaan asiaan sovelletaan lain voimaan tullessa "
    "voimassa olleita säännöksiä."
)
_NAMED_PENDING_APPEAL_TAIL = (
    "Tämän lain voimaan tullessa tuomioistuimessa vireillä olevat "
    "valitukset ratkaistaan noudattaen tätä lakia."
)
_NAMED_PENDING_PERMIT_TAIL = (
    "Ennen tämän lain voimaantuloa vireille tullut lupa-asia käsitellään "
    "noudattaen tämän lain voimaan tullessa voimassa olleita säännöksiä."
)
_NAMED_PENDING_MATTERS_TAIL = (
    "Ennen tämän lain voimaantuloa vireille tulleet asiat käsitellään "
    "lain voimaan tullessa voimassa olleiden säännösten mukaisesti."
)
_NAMED_PENDING_APPLICATIONS_TAIL = (
    "Ennen lain voimaantuloa vireille tulleet lupahakemukset käsitellään "
    "lain voimaan tullessa voimassa olleiden säännösten mukaisesti."
)
_NAMED_PENDING_EXCEPTION_TAIL = (
    "Ennen lain voimaantuloa vireille pantu hakemus poikkeuksen saamiseksi "
    "käsitellään kuitenkin tämän lain voimaantullessa voimassa olleiden "
    "säännösten mukaan."
)
_SPECIAL_RIGHT_GRANT_SENTENCE = (
    "Hankkeesta vastaavalle, jolle on myönnetty ennen tämän lain "
    "voimaantuloa voimassa olleiden säännösten nojalla lupa voimalaitoksen "
    "rakentamiseen ja oikeus käyttää määräajan toiselle kuuluvaa vesivoimaa, "
    "voidaan myöntää 8 luvun 5 §:ssä tarkoitettu oikeus siinäkin tapauksessa, "
    "että hanketta ei ole pidettävä energiahuollon turvaamisen kannalta "
    "yleisen tarpeen vaatimana."
)
_SPECIAL_RIGHT_CONTINUATION_SENTENCE = (
    "Oikeus voidaan myöntää myös, jos oikeus käyttää määräajan toiselle "
    "kuuluvaa vesivoimaa on perustunut asianosaisten väliseen sopimukseen."
)
_GENERIC_APPLICABILITY_TAIL = (
    "Tätä lakia sovelletaan, kun Euroopan komissio on hyväksynyt järjestelmän."
)
_BARE_TRANSITION_HEADING = "Siirtymäsäännös."
_ONE_PARAGRAPH_UNACCOUNTED_TAIL = (
    "fi_entry_into_force_unrecognized_clause_legacy_family_deferred"
)
_SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL = (
    "fi_entry_into_force_multi_paragraph_legacy_family_deferred"
)
_COMPOUND_CLAUSE_DEFERRED = (
    "fi_entry_into_force_compound_clause_legacy_family_deferred"
)


def _qualify_sentence_layouts(
    sentences: tuple[str, ...],
) -> tuple[FixedEntryIntoForceQualification, FixedEntryIntoForceQualification]:
    separate = "".join(f"<p>{sentence}</p>" for sentence in sentences)
    return (
        _qualify(_xml(f"<p>{' '.join(sentences)}</p>")),
        _qualify(_xml(separate)),
    )


def _assert_ordering_date_qualified(
    qualification: FixedEntryIntoForceQualification,
) -> None:
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    authority = qualification.authority
    assert authority is not None
    assert authority.effective_date == dt.date(2027, 1, 1)
    assert authority.clause_text == _ORDERING_DATE_SENTENCE


def _assert_both_layouts_deferred(
    one_paragraph: FixedEntryIntoForceQualification,
    separate_paragraphs: FixedEntryIntoForceQualification,
    *,
    one_paragraph_reason: str = _ONE_PARAGRAPH_UNACCOUNTED_TAIL,
) -> None:
    assert one_paragraph.authority is None
    assert one_paragraph.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert one_paragraph.reason_code == one_paragraph_reason
    assert separate_paragraphs.authority is None
    assert separate_paragraphs.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert separate_paragraphs.reason_code == _SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL


def test_bare_heading_and_generic_applicability_defer_in_both_layouts() -> None:
    assert _witness_ids(_BARE_TRANSITION_HEADING) == ("meta_parse:transition",)
    assert _witness_ids(_GENERIC_APPLICABILITY_TAIL) == ("meta_parse:transition",)
    for tail in (_BARE_TRANSITION_HEADING, _GENERIC_APPLICABILITY_TAIL):
        one_paragraph, separate_paragraphs = _qualify_sentence_layouts(
            (_ORDERING_DATE_SENTENCE, tail)
        )
        _assert_both_layouts_deferred(one_paragraph, separate_paragraphs)
    heading_first = _qualify(
        _xml(f"<p>{_BARE_TRANSITION_HEADING} {_ORDERING_DATE_SENTENCE}</p>")
    )
    assert heading_first.authority is None
    assert heading_first.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert heading_first.reason_code == _ONE_PARAGRAPH_UNACCOUNTED_TAIL


@pytest.mark.parametrize(
    ("tail", "rule_id"),
    (
        (
            _NAMED_IMPLEMENTATION_TAIL,
            "meta_parse:precommencement_implementation_transition",
        ),
        (
            _NAMED_IMPLEMENTATION_FOR_CLAUSE_TAIL,
            "meta_parse:precommencement_implementation_transition_for_clause",
        ),
        (
            _NAMED_APPLICABILITY_TAIL,
            "meta_parse:precommencement_applicability_transition",
        ),
        (_NAMED_SAVINGS_TAIL, PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID),
        (_NAMED_PENDING_MATTER_TAIL, PENDING_MATTER_PRIOR_RULES_RULE_ID),
        (_NAMED_REMAND_TAIL, REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID),
        (_NAMED_PENDING_APPEAL_TAIL, PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID),
        (
            _NAMED_PENDING_PERMIT_TAIL,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _NAMED_PENDING_MATTERS_TAIL,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _NAMED_PENDING_APPLICATIONS_TAIL,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _NAMED_PENDING_EXCEPTION_TAIL,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
    ),
)
def test_named_transition_tail_qualifies_in_both_layouts(
    tail: str,
    rule_id: str,
) -> None:
    assert _witness_ids(tail) == (rule_id,)
    one_paragraph, separate_paragraphs = _qualify_sentence_layouts(
        (_ORDERING_DATE_SENTENCE, tail)
    )
    _assert_ordering_date_qualified(one_paragraph)
    _assert_ordering_date_qualified(separate_paragraphs)


def test_unaccounted_conditions_defer_beside_the_implementation_tail() -> None:
    base = (_ORDERING_DATE_SENTENCE, _NAMED_IMPLEMENTATION_TAIL)
    second_commencement = "Tämä laki tulee voimaan 2 päivänä helmikuuta 2027."
    one_paragraph, separate_paragraphs = _qualify_sentence_layouts(
        (*base, second_commencement)
    )
    for qualification in (one_paragraph, separate_paragraphs):
        assert qualification.authority is None
        assert qualification.qualification_status is (
            FixedEntryIntoForceQualificationStatus.UNRESOLVED
        )
        assert qualification.reason_code == (
            "fi_entry_into_force_legacy_family_conflict"
        )

    expiry = "Tämä laki on voimassa 31 päivään joulukuuta 2028."
    assert _witness_ids(expiry) == ("meta_parse:expiry",)
    one_paragraph, separate_paragraphs = _qualify_sentence_layouts((*base, expiry))
    _assert_both_layouts_deferred(one_paragraph, separate_paragraphs)

    for sentence in (
        "Tätä lakia sovelletaan vain Ahvenanmaan maakunnassa.",
        (
            "Ennen lain voimaantuloa vireille tulleisiin asioihin "
            "ei sovelleta tätä lakia."
        ),
        (
            "Poikkeuksena edellisestä tätä lakia sovelletaan vain, "
            "jos valtioneuvosto niin päättää."
        ),
    ):
        assert _witness_ids(sentence) == ("meta_parse:transition",)
        one_paragraph, separate_paragraphs = _qualify_sentence_layouts(
            (*base, sentence)
        )
        _assert_both_layouts_deferred(one_paragraph, separate_paragraphs)

    rewritten = (
        "Ennen tämän lain voimaantuloa voidaan ryhtyä lain "
        "täytäntöönpanon edellyttämiin toimenpiteisiin, paitsi Ahvenanmaalla."
    )
    assert extract_meta_surface_clauses(rewritten) == []
    one_paragraph, separate_paragraphs = _qualify_sentence_layouts(
        (_ORDERING_DATE_SENTENCE, rewritten)
    )
    _assert_both_layouts_deferred(
        one_paragraph,
        separate_paragraphs,
        one_paragraph_reason=_COMPOUND_CLAUSE_DEFERRED,
    )


def test_special_right_continuation_stays_inside_one_extraction() -> None:
    one_paragraph, successive = _qualify_sentence_layouts(
        (
            _ORDERING_DATE_SENTENCE,
            _SPECIAL_RIGHT_GRANT_SENTENCE,
            _SPECIAL_RIGHT_CONTINUATION_SENTENCE,
        )
    )
    _assert_ordering_date_qualified(one_paragraph)
    together = _qualify(
        _xml(
            f"<p>{_ORDERING_DATE_SENTENCE}</p>"
            f"<p>{_SPECIAL_RIGHT_GRANT_SENTENCE} "
            f"{_SPECIAL_RIGHT_CONTINUATION_SENTENCE}</p>"
        )
    )
    _assert_ordering_date_qualified(together)
    assert _witness_ids(
        f"{_SPECIAL_RIGHT_GRANT_SENTENCE} {_SPECIAL_RIGHT_CONTINUATION_SENTENCE}"
    ) == (
        SPECIAL_RIGHT_GRANT_RULE_ID,
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    )

    bare_continuation = _qualify_sentence_layouts(
        (_ORDERING_DATE_SENTENCE, _SPECIAL_RIGHT_CONTINUATION_SENTENCE)
    )
    assert extract_meta_surface_clauses(_SPECIAL_RIGHT_CONTINUATION_SENTENCE) == []
    _assert_both_layouts_deferred(
        *bare_continuation,
        one_paragraph_reason=_COMPOUND_CLAUSE_DEFERRED,
    )

    interrupted = (
        f"{_ORDERING_DATE_SENTENCE} {_SPECIAL_RIGHT_GRANT_SENTENCE} "
        f"Muu lause. {_SPECIAL_RIGHT_CONTINUATION_SENTENCE}"
    )
    assert SPECIAL_RIGHT_CONTINUATION_RULE_ID not in _witness_ids(interrupted)
    interrupted_qualification = _qualify(_xml(f"<p>{interrupted}</p>"))
    assert interrupted_qualification.authority is None
    assert interrupted_qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert interrupted_qualification.reason_code == _ONE_PARAGRAPH_UNACCOUNTED_TAIL

    assert successive.authority is None
    assert successive.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert successive.reason_code == _SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL


def _assert_fused_same_sentence_qualification(
    source_ref: str,
    *,
    commencement: dt.date,
    inclusive_sunset: dt.date,
) -> FixedEntryIntoForceQualification:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert (
        qualification.reason_code
        == FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
    )
    authority = qualification.authority
    assert authority is not None
    assert authority.rule_id == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert authority.effective_date == commencement
    companion = qualification.same_sentence_whole_act_validity
    assert companion is not None
    assert companion.validity_parse.valid_until == inclusive_sunset
    assert companion.validity_parse.effective_from == commencement
    assert companion.sentence_text in source_bytes.decode("utf-8")
    projection = project_fixed_entry_into_force_qualification(qualification)
    assert (
        restore_fixed_entry_into_force_qualification(projection)
        == qualification
    )
    return qualification


@pytest.mark.parametrize(
    ("source_ref", "commencement", "inclusive_sunset"),
    (
        ("2022/1145", dt.date(2023, 1, 1), dt.date(2028, 12, 31)),
        ("2022/1146", dt.date(2023, 1, 1), dt.date(2028, 12, 31)),
        ("2022/1147", dt.date(2023, 1, 1), dt.date(2028, 12, 31)),
        ("1995/910", dt.date(1995, 7, 1), dt.date(1995, 8, 31)),
    ),
)
def test_fused_same_sentence_whole_act_validity_qualifies_on_archive(
    source_ref: str,
    commencement: dt.date,
    inclusive_sunset: dt.date,
) -> None:
    _assert_fused_same_sentence_qualification(
        source_ref,
        commencement=commencement,
        inclusive_sunset=inclusive_sunset,
    )


def test_fused_sunset_container_qualifies_with_pending_appeal_sibling() -> None:
    source_bytes = get_corpus_store().read_source("2022/1145")
    assert source_bytes is not None
    qualification = _assert_fused_same_sentence_qualification(
        "2022/1145",
        commencement=dt.date(2023, 1, 1),
        inclusive_sunset=dt.date(2028, 12, 31),
    )
    paragraphs = _entry_paragraph_texts(etree.fromstring(source_bytes))
    sunset_clauses = extract_meta_surface_clauses(paragraphs[0])
    assert len(sunset_clauses) == 1
    assert sunset_clauses[0].kind.value == "expiry"
    assert sunset_clauses[0].witness is not None
    assert sunset_clauses[0].witness.rule_id == "meta_parse:expiry"
    appeal_clauses = extract_meta_surface_clauses(paragraphs[1])
    assert len(appeal_clauses) == 1
    assert appeal_clauses[0].witness is not None
    assert appeal_clauses[0].witness.rule_id == PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID
    assert appeal_clauses[0].effective_date == ""
    assert qualification.same_sentence_whole_act_validity is not None
    assert (
        qualification.authority is not None
        and qualification.authority.clause_text
        in qualification.same_sentence_whole_act_validity.sentence_text
    )

    fused = (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023 ja on voimassa "
        "31 päivään joulukuuta 2028."
    )
    appeal = (
        "Tämän lain voimaan tullessa tuomioistuimessa vireillä olevat "
        "valitukset ratkaistaan noudattaen tätä lakia."
    )
    synthetic = _qualify(_xml(f"<p>{fused}</p><p>{appeal}</p>"))
    assert synthetic.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert (
        synthetic.reason_code
        == FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
    )


def test_plain_fixed_date_qualification_rejects_fused_companion() -> None:
    source_bytes = get_corpus_store().read_source("2019/766")
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2019/766",
        source_bytes=source_bytes,
    )
    assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert qualification.same_sentence_whole_act_validity is None


def test_fused_same_sentence_rejects_equal_commencement_and_sunset() -> None:
    fused = (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023 ja on voimassa "
        "1 päivään tammikuuta 2023."
    )
    qualification = _qualify(_xml(f"<p>{fused}</p>"))
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )


def test_fused_same_sentence_rejects_sunset_before_commencement() -> None:
    fused = (
        "Tämä laki tulee voimaan 31 päivänä joulukuuta 2028 ja on voimassa "
        "1 päivään tammikuuta 2023."
    )
    qualification = _qualify(_xml(f"<p>{fused}</p>"))
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )


def test_fused_same_sentence_rejects_unknown_paragraph_remainder() -> None:
    fused = (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023 ja on voimassa "
        "31 päivään joulukuuta 2028."
    )
    qualification = _qualify(_xml(f"<p>{fused} Lisätekstiä.</p>"))
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == (
        "fi_entry_into_force_compound_clause_legacy_family_deferred"
    )
    assert qualification.same_sentence_whole_act_validity is None


def test_separated_commencement_and_expiry_paragraphs_stay_deferred() -> None:
    commencement = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023."
    expiry = "Tämä laki on voimassa 31 päivään joulukuuta 2028."
    qualification = _qualify(_xml(f"<p>{commencement}</p><p>{expiry}</p>"))
    assert qualification.authority is None
    assert qualification.reason_code == _SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL
    assert qualification.same_sentence_whole_act_validity is None


_PENDING_PRIOR_RULES_MEMBERS = (
    ("2019/765", dt.date(2020, 9, 1)),
    ("2019/766", dt.date(2020, 9, 1)),
    ("2019/769", dt.date(2020, 9, 1)),
    ("2019/770", dt.date(2020, 9, 1)),
    ("2019/771", dt.date(2020, 9, 1)),
    ("2019/772", dt.date(2020, 9, 1)),
    ("2014/410", dt.date(2014, 7, 15)),
    ("2015/1510", dt.date(2016, 5, 1)),
    ("2009/928", dt.date(2009, 12, 3)),
    ("1991/1510", dt.date(1992, 1, 1)),
)


@pytest.mark.parametrize(
    ("source_ref", "expected_date"),
    _PENDING_PRIOR_RULES_MEMBERS,
)
def test_pending_prior_rules_savings_qualifies_beside_the_fixed_date(
    source_ref: str,
    expected_date: dt.date,
) -> None:
    authority = _assert_law_wide_ordering_date(source_ref, expected_date)
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    paragraphs = _entry_paragraph_texts(tree)
    assert authority.clause_text == paragraphs[0]
    assert _witness_ids(paragraphs[0]) == ("meta_parse:commencement",)
    assert _witness_ids(paragraphs[1]) == (
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    )
    savings = extract_meta_surface_clauses(paragraphs[1])
    assert len(savings) == 1
    assert savings[0].effective_date == ""
    assert savings[0].target_instrument_id == ""
    assert _amendment_expiry_date(tree) is None
    assert parse_whole_law_validity(paragraphs[1]) is None
    if source_ref == "2009/928":
        assert _witness_ids(paragraphs[2]) == (
            "meta_parse:precommencement_implementation_transition",
        )


def test_identical_savings_sentence_leaves_an_unowned_sibling_deferred() -> None:
    source_ref = "2010/1112"
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == _SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL
    paragraphs = _entry_paragraph_texts(tree)
    assert _witness_ids(paragraphs[1]) == (
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    )
    assert extract_meta_surface_clauses(paragraphs[2]) == []
    assert _witness_ids(paragraphs[3]) == (
        "meta_parse:precommencement_implementation_transition",
    )
    assert _amendment_expiry_date(tree) is None


@pytest.mark.parametrize(
    "source_ref",
    (
        "2009/377",
        "1995/1711",
        "2015/423",
        "2013/1190",
        "2021/481",
        "2019/768",
        "1998/228",
    ),
)
def test_pending_prior_rules_hostile_containers_stay_deferred(
    source_ref: str,
) -> None:
    source_bytes = get_corpus_store().read_source(source_ref)
    assert source_bytes is not None
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert qualification.authority is None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == _SEPARATE_PARAGRAPH_UNACCOUNTED_TAIL
    paragraphs = _entry_paragraph_texts(tree)
    assert all(
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID not in _witness_ids(paragraph)
        for paragraph in paragraphs
    )


def test_2019_766_leaves_the_2011_587_selection_residual() -> None:
    candidates, residuals = _read_amendment_candidates(
        "2011/587",
        get_corpus_store(),
    )
    assert all(residual.amendment_id != "2019/766" for residual in residuals)
    candidate = next(
        item for item in candidates if item.amendment_id == "2019/766"
    )
    assert candidate.effective_date == dt.date(2020, 9, 1)
    qualification = candidate.effective_date_qualification
    assert qualification is not None
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    assert qualification.reason_code == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
    assert all(residual.amendment_id != "2022/1145" for residual in residuals)


def test_typed_seed_step_requires_exact_qualification_carrier() -> None:
    with pytest.raises(ValueError, match="requires its qualification carrier"):
        SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Invalid seed",
            effective_date=dt.date(2000, 12, 7),
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
        )


def test_real_2000_1021_authority_survives_source_metadata_seed() -> None:
    source_bytes = get_corpus_store().read_source("2000/1021")
    assert source_bytes is not None
    unseeded = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    surface = unseeded.metadata_surface()
    qualification = surface.effective_date_qualification
    assert qualification is not None
    authority = qualification.authority
    assert authority is not None
    assert authority.source_anchor.byte_offset == 5792
    assert authority.source_anchor.byte_len == 57
    assert authority.source_anchor.quote_hash == (
        "sha256:38cc3c0b0b71e6842c3b777d9c10ad8fec2537ecf1ffb34ac5ad032de5657eb0"
    )

    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=surface.source_issue_date,
            source_title=surface.source_title,
            effective_date=surface.effective_date,
            effective_date_step=surface.effective_date_step,
            effective_date_qualification=qualification,
        ),
    )
    assert model.effective_date_with_step() == (
        dt.date(2000, 12, 7),
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
    )
    assert model.effective_date_authority() == authority


def test_selection_record_to_replay_seed_preserves_typed_qualification() -> None:
    source_bytes = get_corpus_store().read_source("2000/1021")
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    authority = qualification.authority
    assert authority is not None
    record = _record_for_candidate(
        sequence=1,
        candidate=AmendmentSelectionCandidate(
            amendment_id="2000/1021",
            effective_date=authority.effective_date,
            effective_date_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
            issue_date=dt.date(2000, 11, 30),
            title="Pinned amendment",
            effective_date_qualification=qualification,
        ),
        mode="legal_pit",
        parent_id="2000/1",
        selection_basis="source_edge",
    )
    assert record["source_parent_id"] == "2000/1"
    restored = _selection_metadata_by_amendment_record([record])
    assert restored["2000/1021"].effective_date_qualification == qualification

    projected_qualification = record["effective_date_qualification"]
    assert type(projected_qualification) is dict
    projected_authority = cast(dict[str, object], projected_qualification)["authority"]
    assert type(projected_authority) is dict
    cast(dict[str, object], projected_authority)["source_ref"] = "2000/9999"
    with pytest.raises(EffectiveDateAuthorityProjectionError, match="source_ref disagrees"):
        _selection_metadata_by_amendment_record([record])


def test_compatibility_handoff_survives_selection_seed_and_source_rebinding() -> None:
    source_bytes = _xml(
        "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
        "<p>Siirtymäsäännös.</p>"
    )
    unseeded = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
    )
    surface = unseeded.metadata_surface()
    qualification = surface.effective_date_qualification
    assert qualification is not None
    assert (
        qualification.qualification_status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    record = _record_for_candidate(
        sequence=1,
        candidate=AmendmentSelectionCandidate(
            amendment_id="2000/1021",
            effective_date=surface.effective_date,
            effective_date_step=surface.effective_date_step,
            issue_date=surface.source_issue_date,
            title=surface.source_title,
            effective_date_qualification=qualification,
        ),
        mode="official_consolidation",
        parent_id="2000/1",
        selection_basis="source_edge",
    )
    seed = _selection_metadata_by_amendment_record([record])["2000/1021"]
    rebound = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2000/1021",
        source_bytes=source_bytes,
        metadata_seed=seed,
    )
    assert rebound.metadata_surface().effective_date_qualification == qualification
    assert rebound.effective_date_with_step() == (
        surface.effective_date,
        surface.effective_date_step,
    )


def test_compatibility_handoff_rejects_unknown_temporal_step() -> None:
    qualification = _qualify(
        _xml(
            "<p>Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.</p>"
            "<p>Siirtymäsäännös.</p>"
        )
    )
    with pytest.raises(ValueError, match="unknown effective step"):
        SourceMetadataSeed(
            source_issue_date=dt.date(2000, 11, 30),
            source_title="Unknown",
            effective_date=dt.date(2000, 12, 7),
            effective_date_step="evil",
            effective_date_qualification=qualification,
        )
    with pytest.raises(ValueError, match="unknown effective step"):
        AmendmentSelectionCandidate(
            amendment_id="2000/1021",
            effective_date=dt.date(2000, 12, 7),
            effective_date_step="evil",
            issue_date=dt.date(2000, 11, 30),
            title="Unknown",
            effective_date_qualification=qualification,
        )
