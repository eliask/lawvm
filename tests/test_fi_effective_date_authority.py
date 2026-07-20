"""Typed source authority for Finland fixed entry-into-force clauses."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any, cast

import lxml.etree as etree
import pytest

from lawvm.finland.amendment_selection import (
    AmendmentSelectionCandidate,
    _record_for_candidate,
)
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.effective_date_authority import (
    FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID,
    FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
    FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    EffectiveDateAuthorityProjectionError,
    EffectiveDateAuthoritySourceBindingError,
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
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


def test_real_wrapper_without_payload_boundary_defers_both_target_scoped_dates() -> None:
    source_bytes = get_corpus_store().read_source("2008/555")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2008/555",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_legacy_family_deferred"
    )
    assert qualification.authority is None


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


def test_real_target_only_flat_wrapper_stays_in_owned_compatibility_lane() -> None:
    source_bytes = get_corpus_store().read_source("2000/1184")
    assert source_bytes is not None

    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2000/1184",
        source_bytes=source_bytes,
    )

    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    )
    assert qualification.reason_code == (
        "fi_statute_text_wrapper_commencement_legacy_family_deferred"
    )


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
        "<akomaNtoso><act><body/><attachments><attachment><meta>"
        '<dateEntryIntoForce date="2099-01-01"/>'
        "</meta></attachment></attachments></act></akomaNtoso>"
    ).encode()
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
        "<akomaNtoso><act><meta><identification><FRBRWork>"
        '<FRBRdate name="dateIssued" date="2000-11-30"/>'
        "</FRBRWork></identification><proprietary>"
        '<dateEntryIntoForce date="2000-12-08"/>'
        "</proprietary></meta><body/></act></akomaNtoso>"
    ).encode()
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
        "<akomaNtoso><act><meta><identification><FRBRWork>"
        '<FRBRdate name="dateIssued" date="2000-11-30"/>'
        "</FRBRWork></identification><lifecycle>"
        '<dateEntryIntoForce date="2000-12-08"/>'
        "</lifecycle></meta><body/></act></akomaNtoso>"
    ).encode()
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
        "accepted_independent_steps": ("metadata", "separate_commencement_law"),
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
        selection_basis="source_edge",
    )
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
