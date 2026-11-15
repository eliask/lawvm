"""Tests for Phase 7 meta/effect surface clause extraction and parse_clause() integration.

Covers:
  - extract_meta_surface_clauses: commencement, expiry, transition, delegation
  - Empty input / purely structural input → empty meta_clauses
  - parse_clause(): returns ClauseParseResult with meta_clauses populated
  - parse_clause(): structural parse still works alongside meta extraction
  - SurfaceMetaClause meta_kind values and rule_id witness tracking
"""

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.johtolause.meta_parse import (
    PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
    PENDING_MATTER_PRIOR_RULES_RULE_ID,
    PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
    REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    SPECIAL_RIGHT_GRANT_RULE_ID,
    CommencementCue,
    EnactingFormulaOpeningKind,
    SplitTargetProvisionFrame,
    TargetProvisionFrame,
    extract_meta_surface_clauses,
    extract_target_framed_meta_surface_clauses,
    recognize_affected_document_target_provision_frame,
    recognize_commencement_cue,
    recognize_enacting_formula_opening,
    recognize_split_target_provision_frame,
    recognize_target_provision_frame,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.johtolause.api import parse_clause, ClauseParseResult

# ---------------------------------------------------------------------------
# extract_meta_surface_clauses: basic classification
# ---------------------------------------------------------------------------


def test_combined_commencement_expiry_sentence_emits_both_clauses() -> None:
    """A single sentence can state commencement and validity together."""

    clauses = extract_meta_surface_clauses(
        "Tämä laki tulee voimaan 22 päivänä heinäkuuta 2024 ja on "
        "voimassa vuoden voimaantulosta.",
        split_combined_commencement_expiry=True,
    )
    assert [clause.kind for clause in clauses] == [
        MetaClauseKind.COMMENCEMENT,
        MetaClauseKind.EXPIRY,
    ]
    assert clauses[0].effective_date == "2024-07-22"
    assert (
        clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    )
    assert clauses[1].text == (
        "Tämä laki tulee voimaan 22 päivänä heinäkuuta 2024 ja on "
        "voimassa vuoden voimaantulosta."
    )


def test_combined_commencement_expiry_split_is_opt_in() -> None:
    """The default keeps the single-classification contract."""

    text = (
        "Tämä laki tulee voimaan 22 päivänä heinäkuuta 2024 ja on "
        "voimassa vuoden voimaantulosta."
    )
    default = extract_meta_surface_clauses(text)
    assert [clause.kind for clause in default] == [MetaClauseKind.EXPIRY]
    split = extract_meta_surface_clauses(
        text,
        split_combined_commencement_expiry=True,
    )
    assert [clause.kind for clause in split] == [
        MetaClauseKind.COMMENCEMENT,
        MetaClauseKind.EXPIRY,
    ]


@pytest.mark.parametrize(
    ("surface", "expected_kind"),
    (
        (
            "Eduskunnan päätöksen mukaisesti",
            EnactingFormulaOpeningKind.PARLIAMENT_DECISION,
        ),
        (
            "Valtioneuvoston päätöksen mukaisesti",
            EnactingFormulaOpeningKind.GOVERNMENT_DECISION,
        ),
        (
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty "
            "liikenne- ja viestintäministeriön esittelystä",
            EnactingFormulaOpeningKind.GOVERNMENT_PRESENTATION,
        ),
        (
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty "
            "liikenne- ja viestintäministeriön esittelystä,",
            EnactingFormulaOpeningKind.GOVERNMENT_PRESENTATION,
        ),
        (
            "Valtioneuvoston päätöksen mukaisesti:",
            EnactingFormulaOpeningKind.GOVERNMENT_DECISION,
        ),
        (
            "Maa- ja metsätalousministeriön päätöksen mukaisesti",
            EnactingFormulaOpeningKind.MINISTRY_DECISION,
        ),
        (
            "Liikenneministeriö on",
            EnactingFormulaOpeningKind.MINISTRY_ASSERTION,
        ),
        (
            "Maa- ja metsätalousministeriö on",
            EnactingFormulaOpeningKind.MINISTRY_ASSERTION,
        ),
        (
            "Valtiovarainministeriön hallinnonalaan kuuluvia asioita "
            "käsittelemään määrätyn ministerin esittelystä",
            EnactingFormulaOpeningKind.ASSIGNED_MINISTER_PRESENTATION,
        ),
        (
            "Kirkolliskokouksen päätöksen mukaisesti",
            EnactingFormulaOpeningKind.CHURCH_ASSEMBLY_DECISION,
        ),
    ),
)
def test_enacting_formula_opening_is_typed_and_full_span(
    surface: str,
    expected_kind: EnactingFormulaOpeningKind,
) -> None:
    opening = recognize_enacting_formula_opening(surface)

    assert opening is not None
    assert opening.kind is expected_kind
    assert opening.surface_text == surface
    assert (opening.char_start, opening.char_end) == (0, len(surface))
    assert opening.rule_id.startswith("meta_parse:enacting_opening_")


@pytest.mark.parametrize(
    "surface",
    (
        "Tämä laki astuu voimaan 23 päivänä lokakuuta 2018.",
        "Eduskunnan päätöksen mukaisesti ylimääräinen",
        "Valtioneuvoston päätöksen mukaisesti, joka on tehty esittelystä",
        "Valtioneuvoston päätöksen mukaisesti;",
        "Ministeriön päätöksen mukaisesti ylimääräinen",
        "Päätämme maa- ja metsätalousministeriön päätöksen mukaisesti",
        (
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty presidentti "
            "päätti maa- ja metsätalousministeriön esittelystä,"
        ),
        f"{'A' * 70}ministeriön päätöksen mukaisesti",
        "Maa-, ja metsätalousministeriön päätöksen mukaisesti",
        "Ministeriö ehkä on",
        (
            "Valtiovarainministeriön hallinnonalaan kuuluvia asioita "
            "käsittelemään määrätyn ministerin päätöksestä"
        ),
        (
            "Tuntemattoman hallinnonalaan kuuluvia asioita käsittelemään "
            "määrätyn ministerin esittelystä"
        ),
        "Kirkolliskokouksen esityksen mukaisesti",
    ),
)
def test_enacting_formula_opening_rejects_unowned_surface(
    surface: str,
) -> None:
    assert recognize_enacting_formula_opening(surface) is None


def test_extract_commencement_clause():
    """'tulee voimaan' → one SurfaceMetaClause(meta_kind='commencement')."""
    text = "muutetaan rikoslain 6 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    clauses = extract_meta_surface_clauses(text)
    commencement = [c for c in clauses if c.kind == MetaClauseKind.COMMENCEMENT]
    assert len(commencement) == 1
    assert "voimaan" in commencement[0].text.lower()
    assert isinstance(commencement[0], SurfaceMetaClause)
    assert commencement[0].scope is MetaClauseScope.LAW_WIDE
    assert commencement[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE


def test_provision_commencement_scope_remains_unresolved():
    clauses = extract_meta_surface_clauses(
        "Lain 5 § tulee voimaan 1 päivänä tammikuuta 2025."
    )
    assert len(clauses) == 1
    assert clauses[0].kind is MetaClauseKind.COMMENCEMENT
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED


_ANAPHORIC_PROVISION_COMMENCEMENT = (
    "Sen 18 luvun 19 § tulee kuitenkin voimaan jo 1 päivänä toukokuuta 2019."
)


def test_anaphoric_provision_commencement_cue_stores_jo_date() -> None:
    cue = recognize_commencement_cue(_ANAPHORIC_PROVISION_COMMENCEMENT)
    clauses = extract_meta_surface_clauses(_ANAPHORIC_PROVISION_COMMENCEMENT)

    assert isinstance(cue, CommencementCue)
    assert cue.scope is MetaClauseScope.TARGET_PROVISION
    assert cue.rule_id == "meta_parse:commencement_target_provision"
    assert (
        _ANAPHORIC_PROVISION_COMMENCEMENT[cue.char_start : cue.char_end]
        == "Sen 18 luvun 19 § tulee kuitenkin voimaan"
    )
    assert "kuitenkin" in _ANAPHORIC_PROVISION_COMMENCEMENT[cue.char_start : cue.char_end]
    assert _ANAPHORIC_PROVISION_COMMENCEMENT[cue.char_end :].lstrip().startswith("jo ")
    assert len(clauses) == 1
    assert clauses[0].kind is MetaClauseKind.COMMENCEMENT
    assert clauses[0].scope is MetaClauseScope.TARGET_PROVISION
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == "2019-05-01"
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:commencement_target_provision"
    assert clauses[0].target_instrument_id == ""
    assert clauses[0].target_statute_id == ""
    assert clauses[0].temporal_qualifier == "jo"
    assert clauses[0].provision == LegalAddress(
        path=(("chapter", "18"), ("section", "19"))
    )


def test_anaphoric_provision_commencement_vasta_stores_no_date() -> None:
    text = (
        "Sen 18 luvun 19 § tulee kuitenkin voimaan vasta "
        "1 päivänä toukokuuta 2019."
    )
    cue = recognize_commencement_cue(text)
    clauses = extract_meta_surface_clauses(text)

    assert isinstance(cue, CommencementCue)
    assert text[cue.char_end :].lstrip().startswith("vasta ")
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_PROVISION
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:commencement_target_provision"
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.COMPLEX_OR_PHASED
    assert clauses[0].effective_date == ""
    assert clauses[0].temporal_qualifier == ""
    assert clauses[0].target_statute_id == ""
    assert clauses[0].provision == LegalAddress(
        path=(("chapter", "18"), ("section", "19"))
    )


def test_law_wide_jo_infix_stays_complex() -> None:
    text = "Tämä laki tulee voimaan jo 1 päivänä toukokuuta 2019."
    cue = recognize_commencement_cue(text)
    clauses = extract_meta_surface_clauses(text)

    assert isinstance(cue, CommencementCue)
    assert cue.scope is MetaClauseScope.LAW_WIDE
    assert cue.rule_id == "meta_parse:commencement"
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:commencement"
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.COMPLEX_OR_PHASED
    assert clauses[0].effective_date == ""


@pytest.mark.parametrize(
    "text",
    (
        "Sen 18 luku tulee kuitenkin voimaan jo 1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 §:n 1 momentti tulee kuitenkin voimaan jo "
        "1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 ja 20 § tulee kuitenkin voimaan jo "
        "1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 ja 20 § tulevat kuitenkin voimaan jo "
        "1 päivänä toukokuuta 2019.",
        "Sen 18 luvun 19 § tulevat kuitenkin voimaan jo "
        "1 päivänä toukokuuta 2019.",
    ),
)
def test_anaphoric_provision_commencement_near_shapes_stay_outside(
    text: str,
) -> None:
    assert recognize_commencement_cue(text) is None
    assert extract_meta_surface_clauses(text) == []


def test_amended_commencement_provision_is_typed_as_target_provision() -> None:
    clauses = extract_meta_surface_clauses(
        "muutetaan lain voimaantulosäännös näin kuuluvaksi:"
        "Tämä laki tulee voimaan 1 päivänä marraskuuta 1984."
    )
    assert len(clauses) == 1
    clause = clauses[0]
    assert clause.scope is MetaClauseScope.TARGET_PROVISION
    assert clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clause.witness is not None
    assert clause.witness.rule_id == "meta_parse:commencement_target_provision"


def test_amended_commencement_provision_seuraavasti_is_target_provision() -> None:
    clauses = extract_meta_surface_clauses(
        "muutetaan asetuksen voimaantulosäännös, sellaisena kuin se on "
        "asetuksessa 533/2005, seuraavasti:"
        "Tämä asetus tulee voimaan 1 päivänä lokakuuta 2003."
    )
    assert len(clauses) == 1
    clause = clauses[0]
    assert clause.scope is MetaClauseScope.TARGET_PROVISION
    assert clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clause.witness is not None
    assert clause.witness.rule_id == "meta_parse:commencement_target_provision"


def test_target_commencement_frame_survives_numbered_sentence_split() -> None:
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text=(
            "muutetaan asetuksen voimaantulosäännöksen 1 momentti seuraavasti:"
        ),
        payload_text="1. Tämä asetus tulee voimaan 1 päivänä elokuuta 1997.",
    )
    commencement = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    assert len(commencement) == 1
    assert commencement[0].scope is MetaClauseScope.TARGET_PROVISION
    assert commencement[0].witness is not None
    assert (
        commencement[0].witness.rule_id
        == "meta_parse:commencement_target_provision"
    )


def test_target_commencement_frame_owns_section_specific_payload() -> None:
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text=(
            "muutetaan asetuksen voimaantulosäännöksen 2 momentti seuraavasti:"
        ),
        payload_text=(
            "2. Auton kääntyvyyttä koskeva 41 c § tulee voimaan "
            "4 päivänä huhtikuuta 2002."
        ),
    )
    commencement = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    assert len(commencement) == 1
    assert commencement[0].scope is MetaClauseScope.TARGET_PROVISION
    assert commencement[0].witness is not None
    assert (
        commencement[0].witness.rule_id
        == "meta_parse:commencement_target_provision"
    )


def test_generic_amendment_payload_frame_owns_law_wide_looking_replacement() -> None:
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text="muutetaan lain 2 § seuraavasti:",
        payload_text="Tämä laki tulee voimaan 1 päivänä huhtikuuta 2020.",
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_PROVISION
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        "meta_parse:commencement_target_provision"
    )


def test_ministry_perfect_tense_payload_frame_owns_target_effect() -> None:
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text=(
            "Kauppa- ja teollisuusministeriö on muuttanut päätöksen liitettä "
            "seuraavasti:"
        ),
        payload_text=(
            "(a): ellei enimmäismäärää ole asetettu, tulee voimaan "
            "enimmäismäärä."
        ),
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_PROVISION


def test_hyphenated_multiline_commencement_target_frame_is_owned() -> None:
    preamble = (
        "muutetaan lain voimaantulo-säännös,\n"
        "sellaisena kuin se on laissa 1158/2020, seuraavasti:"
    )
    frame = recognize_target_provision_frame(preamble)
    assert isinstance(frame, TargetProvisionFrame)
    assert frame.action_family == "commencement_provision"
    assert preamble[frame.char_start : frame.char_end].endswith(":")
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text=preamble,
        payload_text="Tämä laki tulee voimaan 1 päivänä heinäkuuta 2018.",
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_PROVISION


@pytest.mark.parametrize(
    "target_surface",
    (
        "voimaantulosäännös",
        "voimaantulosäännöksen",
        "voimaantulo-säännös",
        "voimaantulo-säännöksen",
    ),
)
def test_commencement_target_noun_precedes_generic_action_classification(
    target_surface: str,
) -> None:
    frame = recognize_target_provision_frame(
        f"muutetaan lain {target_surface} seuraavasti:"
    )

    assert isinstance(frame, TargetProvisionFrame)
    assert frame.action_family == "commencement_provision"


def test_split_target_frame_accounts_for_both_actual_block_surfaces() -> None:
    head = (
        "muutetaan lain (414/2018) voimaantulosäännös,"
    )
    continuation = (
        "sellaisena kuin se on laissa 500/2018, seuraavasti:"
    )

    frame = recognize_split_target_provision_frame(
        head,
        continuation,
    )

    assert isinstance(frame, SplitTargetProvisionFrame)
    assert head[frame.head_char_start : frame.head_char_end] == (
        "voimaantulosäännös,"
    )
    assert continuation[
        frame.continuation_char_start : frame.continuation_char_end
    ] == continuation
    assert frame.action_family == "commencement_provision"


@pytest.mark.parametrize(
    ("head", "continuation"),
    (
        (
            "muutetaan lain (414/2018) voimaantulo,",
            "säännös, sellaisena kuin se on laissa 500/2018, seuraavasti:",
        ),
        (
            "muutetaan lain (414/2018),",
            (
                "voimaantulosäännös, sellaisena kuin se on laissa "
                "500/2018, seuraavasti:"
            ),
        ),
        (
            "muutetaan lain (414/2018) voimaantulosäännös,",
            "seuraavasti:",
        ),
        (
            "muutetaan lain (414/2018) voimaantulosäännös;",
            "sellaisena kuin se on laissa 500/2018, seuraavasti:",
        ),
    ),
)
def test_split_target_frame_rejects_unowned_block_boundaries(
    head: str,
    continuation: str,
) -> None:
    assert (
        recognize_split_target_provision_frame(head, continuation)
        is None
    )


def test_nearby_non_commencement_target_stays_generic_amendment_payload() -> None:
    frame = recognize_target_provision_frame(
        "muutetaan lain voimaantulosääntö seuraavasti:"
    )

    assert isinstance(frame, TargetProvisionFrame)
    assert frame.action_family == "amendment_payload"


@pytest.mark.parametrize(
    "surface",
    (
        "muutetaan lain voimaantulosäännös. seuraavasti:",
        "muutetaan lain voimaantulo!!!säännös seuraavasti:",
    ),
)
def test_malformed_exact_commencement_target_is_typed_unresolved(
    surface: str,
) -> None:
    frame = recognize_target_provision_frame(surface)

    assert isinstance(frame, TargetProvisionFrame)
    assert frame.action_family == "unresolved_commencement_candidate"
    clauses = extract_target_framed_meta_surface_clauses(
        preamble_text=surface,
        payload_text="Tämä laki tulee voimaan 1 päivänä tammikuuta 2020.",
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE


@pytest.mark.parametrize(
    "preamble",
    (
        (
            "muutetaan lain muu säännös, ei voimaantulosäännös, "
            "seuraavasti:"
        ),
        (
            "muutetaan lain voimaantulosäännöksessä tarkoitettu maksu "
            "seuraavasti:"
        ),
        "muutetaan lain voimaantulosäännöksen 1 momentti seuraavasti:",
        (
            "muutetaan lain muu säännös ja voimaantulosäännös "
            "seuraavasti:"
        ),
        (
            "muutetaan lain voimaantulosäännös, sellaisena kuin se on "
            "laissa 1/2020, koskeva maksu seuraavasti:"
        ),
    ),
)
def test_commencement_noun_mentions_do_not_prove_whole_provision_target(
    preamble: str,
) -> None:
    frame = recognize_target_provision_frame(preamble)

    assert isinstance(frame, TargetProvisionFrame)
    assert frame.action_family == "amendment_payload"


def test_affected_document_tail_requires_target_at_its_structural_boundary() -> None:
    frame = recognize_affected_document_target_provision_frame(
        ") voimaantulosäännös, sellaisena kuin se on laissa 1/2020, "
        "seuraavasti:"
    )

    assert isinstance(frame, TargetProvisionFrame)
    assert recognize_affected_document_target_provision_frame(
        ") muu säännös, voimaantulosäännös seuraavasti:"
    ) is None


@pytest.mark.parametrize(
    "surface",
    (
        "muutetaan lain voimaantulosäännös; seuraavasti:",
        "muutetaan lain voimaantulosäännös seuraavasti;:",
        "muutetaan lain voimaantulosäännös seuraavasti: jälkisana",
        (
            "muutetaan lain voimaantulosäännös, sellaisena kuin se on "
            "laissa (1/2020, seuraavasti:"
        ),
    ),
)
def test_unclosed_target_frame_punctuation_never_proves_commencement_target(
    surface: str,
) -> None:
    frame = recognize_target_provision_frame(surface)

    assert frame is None or frame.action_family != "commencement_provision"


def test_affected_document_tail_rejects_punctuation_after_citation_close() -> None:
    assert (
        recognize_affected_document_target_provision_frame(
            "). voimaantulosäännös seuraavasti:"
        )
        is None
    )


def test_completed_replacement_frame_does_not_capture_later_own_commencement() -> None:
    clauses = extract_meta_surface_clauses(
        "muutetaan lain 2 § seuraavasti: Korvataan sana. "
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    )
    commencement = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    assert len(commencement) == 1
    assert commencement[0].scope is MetaClauseScope.LAW_WIDE


def test_hyphenated_month_compound_is_owned_by_canonical_commencement_parser() -> None:
    clauses = extract_meta_surface_clauses(
        "Tämä laki tulee voimaan 1 päivänä tammi-kuuta 2002."
    )

    assert len(clauses) == 1
    assert clauses[0].temporal_shape is (
        MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    )
    assert clauses[0].effective_date == "2002-01-01"


def test_embedded_law_wide_commencement_without_xml_whitespace_is_owned() -> None:
    clauses = extract_meta_surface_clauses(
        "muutetaan liitettä siten kuin oheisena on esitetty."
        "Tämä päätös tulee voimaan 1 päivänä tammikuuta 1996."
        "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä toimiin."
    )
    commencement = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    assert len(commencement) == 1
    assert commencement[0].scope is MetaClauseScope.LAW_WIDE
    assert (
        commencement[0].temporal_shape
        is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    )


def test_following_structural_colon_does_not_make_commencement_target_scoped() -> None:
    clauses = extract_meta_surface_clauses(
        "lisätään liitteeseen uusi kohta seuraavasti:"
        "Tämä asetus tulee voimaan 17 päivänä marraskuuta 2010"
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE


def test_named_new_instrument_commencement_is_target_state() -> None:
    clauses = extract_meta_surface_clauses(
        "Uusi perintökaari tulee voimaan 1 päivänä tammikuuta 1966."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_INSTRUMENT
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == "1966-01-01"
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:commencement_target_instrument"


@pytest.mark.parametrize(
    ("text", "effective_date"),
    (
        (
            "Tämä eduskunnan päätös tulee voimaan 1 päivänä tammikuuta 2001.",
            "2001-01-01",
        ),
        (
            "Tämä valtioneuvoston asetus tulee voimaan 1 päivänä tammikuuta 2001.",
            "2001-01-01",
        ),
        (
            "Nämä ohjesäännön muutokset tulevat voimaan 1 päivänä maaliskuuta 1992.",
            "1992-03-01",
        ),
        (
            "Tämä eduskunnan kanslian ohjesäännön muutos tulee voimaan 1 päivänä helmikuuta 2006.",
            "2006-02-01",
        ),
    ),
)
def test_qualified_law_wide_instrument_subject_is_fixed_commencement(
    text: str,
    effective_date: str,
) -> None:
    cue = recognize_commencement_cue(text)
    clauses = extract_meta_surface_clauses(text)

    assert isinstance(cue, CommencementCue)
    assert cue.scope is MetaClauseScope.LAW_WIDE
    assert text[cue.char_start : cue.char_end].endswith("voimaan")
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == effective_date


def test_fixed_commencement_with_typed_precommencement_tail_is_fully_parsed() -> None:
    clauses = extract_meta_surface_clauses(
        "Tämä päätös tulee voimaan 1 päivänä huhtikuuta 1991. "
        "Ennen päätöksen voimaantuloa voidaan ryhtyä sen täytäntöönpanoa "
        "varten tarvittaviin toimenpiteisiin."
    )

    assert [clause.kind for clause in clauses] == [
        MetaClauseKind.COMMENCEMENT,
        MetaClauseKind.TRANSITION,
    ]
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[1].witness is not None


def test_qualified_instrument_subject_inside_subordinate_clause_stays_unresolved() -> None:
    text = (
        "Jos tämä eduskunnan päätös tulee voimaan 1 päivänä tammikuuta 2001, "
        "asia käsitellään uudelleen."
    )
    clauses = extract_meta_surface_clauses(text)

    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED


@pytest.mark.parametrize("subject", ["Uusi menettely", "Uusi vaatimus"])
def test_named_new_ordinary_subject_is_not_target_instrument(
    subject: str,
) -> None:
    clauses = extract_meta_surface_clauses(
        f"{subject} tulee voimaan 1 päivänä tammikuuta 1966."
    )

    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED


def test_explicitly_cited_instrument_commencement_is_target_state() -> None:
    text = "Isyyslaki (700/75) tulee voimaan 1 päivänä lokakuuta 1976."

    cue = recognize_commencement_cue(text)
    clauses = extract_meta_surface_clauses(text)

    assert isinstance(cue, CommencementCue)
    assert text[cue.char_start : cue.char_end] == (
        "Isyyslaki (700/75) tulee voimaan"
    )
    assert cue.scope is MetaClauseScope.TARGET_INSTRUMENT
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_INSTRUMENT
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == "1976-10-01"
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        "meta_parse:commencement_target_instrument"
    )


def test_cited_instrument_version_commencement_owns_exact_target_identity() -> None:
    text = (
        "Varainsiirtoverolain 14 §:n muuttamisesta 21 päivänä tammikuuta "
        "2000 annettu laki (52/2000), sellaisena kuin se on muutettuna "
        "lailla 1184/2000, tulee voimaan 17 päivänä tammikuuta 2002."
    )

    cue = recognize_commencement_cue(text, source_year=2002)
    clauses = extract_meta_surface_clauses(text, source_year=2002)

    assert isinstance(cue, CommencementCue)
    assert cue.scope is MetaClauseScope.TARGET_INSTRUMENT
    assert cue.target_instrument_id == "2000/52"
    assert cue.target_instrument_version_ids == ("2000/1184",)
    assert text[cue.char_start : cue.char_end].endswith("tulee voimaan")
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_INSTRUMENT
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == "2002-01-17"
    assert clauses[0].target_instrument_id == "2000/52"
    assert clauses[0].target_instrument_version_ids == ("2000/1184",)


def test_near_shape_instrument_version_commencement_stays_unresolved() -> None:
    text = (
        "Varainsiirtoverolain 14 §:n muuttamisesta annettu laki (52/2000), "
        "sellaisena kuin se on ehdotettuna lailla 1184/2000, tulee voimaan "
        "17 päivänä tammikuuta 2002."
    )

    clauses = extract_meta_surface_clauses(text, source_year=2002)

    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED
    assert clauses[0].target_instrument_id == ""
    assert clauses[0].target_instrument_version_ids == ()


def test_descriptive_cited_instrument_title_is_target_state() -> None:
    clauses = extract_meta_surface_clauses(
        "Tammikuun 28 päivänä 1972 annettu kansanterveyslaki (66/72) "
        "tulee voimaan 1 päivänä huhtikuuta 1972."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.TARGET_INSTRUMENT
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE


def test_conditional_cited_instrument_commencement_remains_unresolved() -> None:
    clauses = extract_meta_surface_clauses(
        "Jos Isyyslaki (700/75) tulee voimaan 1 päivänä lokakuuta 1976, "
        "tätä lakia ei sovelleta."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED


def test_flat_wrapper_repeal_then_own_commencement_is_law_wide() -> None:
    clauses = extract_meta_surface_clauses(
        "Täten kumotaan ottolapsista 5 päivänä kesäkuuta 1925 annetun lain "
        "(208/25) 6 § Tämä laki tulee voimaan 1 päivänä joulukuuta 1969."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    assert clauses[0].effective_date == "1969-12-01"


def test_locative_section_reference_does_not_open_law_wide_clause() -> None:
    clauses = extract_meta_surface_clauses(
        "Lain 6 §:ssä tarkoitettu tämä laki tulee voimaan myöhemmin."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.UNRESOLVED


def test_subordinate_reference_to_commencement_is_not_law_wide_authority() -> None:
    clauses = extract_meta_surface_clauses(
        "Jos asian käsittely on kesken silloin kun tämä asetus tulee voimaan, "
        "asian käsittelyä jatkaa uusi hallintoelin."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.UNRESOLVED


def test_phased_law_wide_commencement_is_not_a_simple_fixed_date():
    clauses = extract_meta_surface_clauses(
        "Tämä laki tulee voimaan 5 §:n osalta 1 päivänä tammikuuta 2025 "
        "ja muilta osin 1 päivänä maaliskuuta 2025."
    )
    assert len(clauses) == 1
    assert clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert clauses[0].temporal_shape is MetaClauseTemporalShape.COMPLEX_OR_PHASED


def test_parse_clause_preserves_meta_scope_and_temporal_shape() -> None:
    result = parse_clause(
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    )
    assert len(result.meta_clauses) == 1
    assert result.meta_clauses[0].scope is MetaClauseScope.LAW_WIDE
    assert (
        result.meta_clauses[0].temporal_shape
        is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    )
    assert result.meta_clauses[0].witness is not None
    assert result.enriched_surface_clause is not None
    assert result.meta_clauses == tuple(
        result.enriched_surface_clause.meta_clauses
    )


def test_extract_expiry_clause():
    """'on voimassa' → one SurfaceMetaClause(meta_kind='expiry')."""
    text = "lisätään 3 §. Tämä laki on voimassa 31 päivään joulukuuta 2026."
    clauses = extract_meta_surface_clauses(text)
    expiry = [c for c in clauses if c.kind == MetaClauseKind.EXPIRY]
    assert len(expiry) == 1
    assert "voimassa" in expiry[0].text.lower()


def test_extract_transition_clause():
    """siirtymäsäännös/tätä lakia sovelletaan → meta_kind='transition'."""
    text = "kumotaan 3 §. Tätä lakia sovelletaan lain voimaantulon jälkeen vireille tulleisiin asioihin."
    clauses = extract_meta_surface_clauses(text)
    transition = [c for c in clauses if c.kind == MetaClauseKind.TRANSITION]
    assert len(transition) == 1
    assert transition[0].witness is not None
    assert transition[0].witness.rule_id == "meta_parse:transition"


_PRIOR_ACT_ASSESSMENT_SAVINGS = (
    "Hankkeeseen, jonka ympäristövaikutukset on arvioitu "
    "ympäristövaikutusten arviointimenettelystä annetun lain (468/1994) "
    "mukaisesti, sovelletaan tämän lain voimaan tullessa voimassa ollutta "
    "11 luvun 3 ja 21 §:ää."
)
_PENDING_MATTER_PRIOR_RULES = (
    "Hallintoviranomaisessa tai tuomioistuimessa tämän lain voimaan "
    "tullessa vireillä olevaan asiaan sovelletaan lain voimaan tullessa "
    "voimassa olleita säännöksiä."
)
_REMAND_DECIDED_UNDER_NEW_LAW = (
    "Jos muutoksenhakutuomioistuin kumoaa päätöksen, johon on sovellettava "
    "tämän lain voimaan tullessa voimassa olleita säännöksiä ja palauttaa "
    "asian kokonaisuudessaan uudelleen käsiteltäväksi, asia käsitellään ja "
    "ratkaistaan tämän lain säännösten mukaisesti."
)
_SPECIAL_RIGHT_GRANT = (
    "Hankkeesta vastaavalle, jolle on myönnetty ennen tämän lain "
    "voimaantuloa voimassa olleiden säännösten nojalla lupa voimalaitoksen "
    "rakentamiseen ja oikeus käyttää määräajan toiselle kuuluvaa vesivoimaa, "
    "voidaan myöntää 8 luvun 5 §:ssä tarkoitettu oikeus siinäkin tapauksessa, "
    "että hanketta ei ole pidettävä energiahuollon turvaamisen kannalta "
    "yleisen tarpeen vaatimana."
)
_SPECIAL_RIGHT_CONTINUATION = (
    "Oikeus voidaan myöntää myös, jos oikeus käyttää määräajan toiselle "
    "kuuluvaa vesivoimaa on perustunut asianosaisten väliseen sopimukseen."
)
_PENDING_APPEAL_UNDER_NEW_LAW = (
    "Tämän lain voimaan tullessa tuomioistuimessa vireillä olevat "
    "valitukset ratkaistaan noudattaen tätä lakia."
)
_PRECOMMENCEMENT_PENDING_PERMIT = (
    "Ennen tämän lain voimaantuloa vireille tullut lupa-asia käsitellään "
    "noudattaen tämän lain voimaan tullessa voimassa olleita säännöksiä."
)
_PRECOMMENCEMENT_PENDING_MATTERS = (
    "Ennen tämän lain voimaantuloa vireille tulleet asiat käsitellään "
    "lain voimaan tullessa voimassa olleiden säännösten mukaisesti."
)
_PRECOMMENCEMENT_PENDING_APPLICATIONS = (
    "Ennen lain voimaantuloa vireille tulleet lupahakemukset käsitellään "
    "lain voimaan tullessa voimassa olleiden säännösten mukaisesti."
)
_PRECOMMENCEMENT_PENDING_EXCEPTION = (
    "Ennen lain voimaantuloa vireille pantu hakemus poikkeuksen saamiseksi "
    "käsitellään kuitenkin tämän lain voimaantullessa voimassa olleiden "
    "säännösten mukaan."
)
_PRECOMMENCEMENT_APPLICABILITY = (
    "Muutoksenhaussa ennen tämän lain voimaantuloa annettuun "
    "hallintopäätökseen sovelletaan tämän lain voimaan tullessa voimassa "
    "olleita säännöksiä."
)


def _assert_dateless_transition(text: str, rule_id: str) -> None:
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1
    clause = clauses[0]
    assert clause.text == text
    assert clause.kind is MetaClauseKind.TRANSITION
    assert clause.witness is not None
    assert clause.witness.rule_id == rule_id
    assert clause.effective_date == ""
    assert clause.target_instrument_id == ""
    assert clause.target_instrument_version_ids == ()
    assert clause.scope is MetaClauseScope.UNRESOLVED
    assert clause.temporal_shape is MetaClauseTemporalShape.UNRESOLVED


@pytest.mark.parametrize(
    ("text", "rule_id"),
    (
        (_PRIOR_ACT_ASSESSMENT_SAVINGS, PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID),
        (_PENDING_MATTER_PRIOR_RULES, PENDING_MATTER_PRIOR_RULES_RULE_ID),
        (_REMAND_DECIDED_UNDER_NEW_LAW, REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID),
        (_SPECIAL_RIGHT_GRANT, SPECIAL_RIGHT_GRANT_RULE_ID),
        (_PENDING_APPEAL_UNDER_NEW_LAW, PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID),
        (
            _PRECOMMENCEMENT_PENDING_PERMIT,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _PRECOMMENCEMENT_PENDING_MATTERS,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _PRECOMMENCEMENT_PENDING_APPLICATIONS,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
        (
            _PRECOMMENCEMENT_PENDING_EXCEPTION,
            PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
        ),
    ),
)
def test_closed_transition_tail_owns_its_sentence(
    text: str,
    rule_id: str,
) -> None:
    _assert_dateless_transition(text, rule_id)


def test_special_right_continuation_requires_the_preceding_grant() -> None:
    assert extract_meta_surface_clauses(_SPECIAL_RIGHT_CONTINUATION) == []
    followed = extract_meta_surface_clauses(
        f"{_SPECIAL_RIGHT_GRANT} {_SPECIAL_RIGHT_CONTINUATION}"
    )
    assert [clause.witness.rule_id for clause in followed if clause.witness is not None] == [
        SPECIAL_RIGHT_GRANT_RULE_ID,
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    ]
    assert all(clause.effective_date == "" for clause in followed)
    interrupted = extract_meta_surface_clauses(
        f"{_SPECIAL_RIGHT_GRANT} Muu lause. {_SPECIAL_RIGHT_CONTINUATION}"
    )
    assert [clause.witness.rule_id for clause in interrupted if clause.witness is not None] == [
        SPECIAL_RIGHT_GRANT_RULE_ID,
    ]
    after_commencement = extract_meta_surface_clauses(
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2018. "
        f"{_SPECIAL_RIGHT_CONTINUATION}"
    )
    assert len(after_commencement) == 1
    assert after_commencement[0].witness is not None
    assert after_commencement[0].witness.rule_id == "meta_parse:commencement"


def test_closed_transition_tails_do_not_take_neighbouring_sentences() -> None:
    applicability = extract_meta_surface_clauses(_PRECOMMENCEMENT_APPLICABILITY)
    assert len(applicability) == 1
    assert applicability[0].witness is not None
    assert applicability[0].witness.rule_id == (
        "meta_parse:precommencement_applicability_transition"
    )
    pending_near_miss = _PENDING_MATTER_PRIOR_RULES.replace(
        "vireillä",
        "vireille",
    )
    remand_near_miss = _REMAND_DECIDED_UNDER_NEW_LAW.replace(
        "palauttaa asian kokonaisuudessaan",
        "palauttaa asian",
    )
    savings_near_miss = _PRIOR_ACT_ASSESSMENT_SAVINGS.replace(
        "sovelletaan",
        "koskee",
    )
    closed_ids = {
        PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
        PENDING_MATTER_PRIOR_RULES_RULE_ID,
        REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
        SPECIAL_RIGHT_GRANT_RULE_ID,
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
        PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    }
    for text in (pending_near_miss, remand_near_miss, savings_near_miss):
        assert all(
            clause.witness is None or clause.witness.rule_id not in closed_ids
            for clause in extract_meta_surface_clauses(text)
        )
    appeal = extract_meta_surface_clauses(_PENDING_APPEAL_UNDER_NEW_LAW)
    matter = extract_meta_surface_clauses(_PENDING_MATTER_PRIOR_RULES)
    assert appeal[0].witness is not None and matter[0].witness is not None
    assert appeal[0].witness.rule_id != matter[0].witness.rule_id
    assert matter[0].witness.rule_id != PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID


@pytest.mark.parametrize(
    "text",
    (
        (
            "Ennen lain voimaantuloa vireille tulleisiin asioihin "
            "ei sovelleta tätä lakia."
        ),
        (
            "Ennen tämän lain voimaantuloa vireille tulleet asiat "
            "ratkaistaan hakemuksen vireilletulohetkellä voimassa olleen "
            "lain mukaisesti."
        ),
        (
            "Ennen tämän lain voimaantuloa vireille tulleet asiat "
            "käsitellään ja ratkaistaan tämän lain voimaan tullessa "
            "voimassa olleiden säännösten mukaisesti."
        ),
        (
            "Ennen tämän lain voimaantuloa vireille tulleet lupahakemukset "
            "käsitellään lain voimaan tullessa voimassa olleiden "
            "säännösten mukaisesti."
        ),
        (
            "Ennen tämän lain voimaantuloa vireille tullut lupa-asia "
            "käsitellään noudattaen ennen tämän lain voimaantuloa voimassa "
            "olleita säännöksiä, ei kuitenkaan kumottavaa 71 §:ää."
        ),
        "Tätä lakia sovelletaan 1 päivästä tammikuuta 1998.",
        (
            "Tätä lakia sovelletaan eläkehakemuksiin, jotka tulevat "
            "vireille lain tultua voimaan."
        ),
        (
            "Tätä lakia ei sovelleta ennen tämän lain voimaantuloa "
            "vireille tulleessa riita-asiassa."
        ),
        (
            "Ennen tämän lain voimaantuloa vireille tulleen asian käsittely "
            "siirtyy tämän lain mukaan toimivaltaiselle viranomaiselle."
        ),
        (
            "Mitä tässä laissa säädetään taksinkuljettajan ajoluvasta, "
            "koskee myös ennen lain voimaantuloa myönnettyä henkilöauton "
            "ammattiajolupaa."
        ),
        _PRECOMMENCEMENT_PENDING_PERMIT.replace(
            "käsitellään noudattaen ",
            "käsitellään ",
        ),
        _PRECOMMENCEMENT_PENDING_PERMIT.removesuffix(".") + " ja muuta.",
    ),
)
def test_precommencement_pending_prior_rules_rejects_near_misses(
    text: str,
) -> None:
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:transition"
    assert clauses[0].kind is MetaClauseKind.TRANSITION


def test_precommencement_pending_prior_rules_stops_at_its_period() -> None:
    text = f"{_PRECOMMENCEMENT_PENDING_PERMIT} Toinen lause."
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1
    assert clauses[0].text == _PRECOMMENCEMENT_PENDING_PERMIT
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID
    )
    assert clauses[0].kind is not MetaClauseKind.EXPIRY


def test_precommencement_pending_prior_rules_matches_one_nbsp() -> None:
    text = _PRECOMMENCEMENT_PENDING_PERMIT.replace(" ", "\u00a0", 1)
    _assert_dateless_transition(
        text,
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    )


@pytest.mark.parametrize("owner", ("sen", "lain"))
def test_precommencement_implementation_transition_is_fully_typed(
    owner: str,
) -> None:
    text = (
        "Ennen tämän lain voimaantuloa voidaan ryhtyä "
        f"{owner} täytäntöönpanon edellyttämiin toimenpiteisiin."
    )

    clauses = extract_meta_surface_clauses(text)

    assert len(clauses) == 1
    assert clauses[0].kind is MetaClauseKind.TRANSITION
    assert clauses[0].text == text
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        "meta_parse:precommencement_implementation_transition"
    )


@pytest.mark.parametrize(
    "text",
    (
        (
            "Voimaantulosäännöksen 3 momenttia sovelletaan kuitenkin "
            "1 päivästä tammikuuta 2011."
        ),
        (
            "Voimaantulosäännöksen 3 momenttia sovelletaan kuitenkin "
            "1 päivästä tammikuuta 2031."
        ),
    ),
)
def test_fixed_commencement_provision_application_is_fully_typed(
    text: str,
) -> None:
    clauses = extract_meta_surface_clauses(text)

    assert len(clauses) == 1
    assert clauses[0].kind is MetaClauseKind.TRANSITION
    assert clauses[0].text == text
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        "meta_parse:commencement_provision_fixed_application_v1"
    )


@pytest.mark.parametrize(
    "text",
    (
        (
            "Voimaantulosäännöksen 3 momenttia sovelletaan "
            "1 päivästä tammikuuta 2011."
        ),
        (
            "Voimaantulosäännöksen 3 momenttia sovelletaan kuitenkin "
            "tämän lain voimaantulosta."
        ),
        (
            "Lain 3 momenttia sovelletaan kuitenkin "
            "1 päivästä tammikuuta 2011."
        ),
    ),
)
def test_fixed_commencement_application_near_misses_are_not_owned(
    text: str,
) -> None:
    clauses = extract_meta_surface_clauses(text)

    assert all(
        clause.witness is None
        or clause.witness.rule_id
        != "meta_parse:commencement_provision_fixed_application_v1"
        for clause in clauses
    )


@pytest.mark.parametrize(
    "text",
    (
        (
            "Ennen asetuksen voimaantuloa voidaan ryhtyä asetuksen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin."
        ),
        (
            "Ennen lain voimaantuloa voidaan ryhtyä lain täytäntöönpanon "
            "edellyttämiin toimiin."
        ),
        (
            "Ennen tämän päätöksen voimaantuloa voidaan ryhtyä sen "
            "täytäntöönpanon edellyttämiin toimenpiteisiin."
        ),
    ),
)
def test_precommencement_transition_owns_instrument_and_action_variants(
    text: str,
) -> None:
    clauses = extract_meta_surface_clauses(text)

    assert len(clauses) == 1
    assert clauses[0].kind is MetaClauseKind.TRANSITION
    assert clauses[0].text == text
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == (
        "meta_parse:precommencement_implementation_transition"
    )


def test_unowned_precommencement_variant_is_not_benign_transition_production() -> None:
    clauses = extract_meta_surface_clauses(
        "Ennen tämän lain voimaantuloa voidaan ryhtyä muihin toimenpiteisiin."
    )

    assert all(
        clause.witness is None
        or clause.witness.rule_id
        != "meta_parse:precommencement_implementation_transition"
        for clause in clauses
    )


def test_extract_delegation_clause():
    """valtuutus (antaa säännöksiä) → meta_kind='delegation'."""
    text = "muutetaan 1 §. Tarkemmista säännöksistä voidaan antaa tarkempia säännöksiä asetuksella."
    clauses = extract_meta_surface_clauses(text)
    delegation = [c for c in clauses if c.kind == MetaClauseKind.DELEGATION]
    assert len(delegation) == 1


def test_extract_empty_string():
    """Empty string → empty list."""
    assert extract_meta_surface_clauses("") == []


def test_extract_purely_structural():
    """Pure structural johtolause → empty list."""
    text = "muutetaan 3, 5 ja 7 §."
    assert extract_meta_surface_clauses(text) == []


def test_extract_multiple_meta_clauses():
    """Commencement + transition → two SurfaceMetaClause nodes."""
    text = (
        "kumotaan 3 §. "
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025. "
        "Tätä lakia sovelletaan lain voimaantulon jälkeen vireille tulleisiin asioihin."
    )
    clauses = extract_meta_surface_clauses(text)
    kinds = [c.kind for c in clauses]
    assert MetaClauseKind.COMMENCEMENT in kinds
    assert MetaClauseKind.TRANSITION in kinds
    assert len(clauses) == 2


def test_extract_witness_rule_id():
    """Witness rule_id carries 'meta_parse:<meta_kind>'."""
    text = "Tämä laki tulee voimaan 1 päivänä maaliskuuta 2026."
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1
    assert clauses[0].witness is not None
    assert clauses[0].witness.rule_id == "meta_parse:commencement"


def test_extract_text_preserved():
    """The raw sentence text is preserved in SurfaceMetaClause.text."""
    sentence = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    text = "muutetaan 3 §. " + sentence
    clauses = extract_meta_surface_clauses(text)
    assert any(sentence in c.text for c in clauses)


def test_expiry_does_not_match_commencement():
    """'on voimassa' pattern → expiry, not commencement."""
    text = "Tämä laki on voimassa 31 päivään joulukuuta 2026."
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1
    assert clauses[0].kind == MetaClauseKind.EXPIRY
    assert MetaClauseKind.COMMENCEMENT not in [c.kind for c in clauses]


def test_one_classification_per_sentence():
    """A sentence matching multiple patterns is classified once (first match wins)."""
    # Transition pattern appears before commencement in _META_PATTERNS, but
    # this sentence only has 'tulee voimaan' so it's commencement.
    text = "Tämä laki tulee voimaan asetuksella säädettävänä ajankohtana."
    clauses = extract_meta_surface_clauses(text)
    assert len(clauses) == 1


# ---------------------------------------------------------------------------
# parse_clause(): integration — ClauseParseResult with meta_clauses
# ---------------------------------------------------------------------------


def test_parse_clause_returns_clause_parse_result():
    """parse_clause() returns a ClauseParseResult instance."""
    text = "muutetaan 5 §."
    result = parse_clause(text)
    assert isinstance(result, ClauseParseResult)


def test_parse_clause_meta_clauses_empty_for_structural_only():
    """Pure structural johtolause → meta_clauses is empty tuple."""
    text = "muutetaan 3, 5 ja 7 §."
    result = parse_clause(text)
    assert result.meta_clauses == ()


def test_parse_clause_meta_clauses_populated_for_commencement():
    """'tulee voimaan' in johtolause → meta_clauses contains commencement node."""
    text = "muutetaan 5 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    result = parse_clause(text)
    assert len(result.meta_clauses) == 1
    assert isinstance(result.meta_clauses[0], SurfaceMetaClause)
    assert result.meta_clauses[0].kind == MetaClauseKind.COMMENCEMENT


def test_parse_clause_structural_parse_still_works():
    """Structural parse still produces clause_ast alongside meta extraction."""
    text = "muutetaan 5 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    result = parse_clause(text)
    # clause_ast is populated (not None) for a structural johtolause
    assert result.clause_ast is not None
    # surface_clause is populated
    assert result.surface_clause is not None


# token_tape tests removed — Phase 6 ClauseParseResult does not carry
# token_tape (that is Phase 2 bridge work, not Phase 7 scope).


def test_parse_clause_empty_string():
    """Empty string input → ClauseParseResult with empty meta_clauses."""
    result = parse_clause("")
    assert isinstance(result, ClauseParseResult)
    assert result.meta_clauses == ()


def test_parse_clause_multiple_meta_clauses():
    """Multiple meta clauses → meta_clauses tuple with multiple entries."""
    text = (
        "kumotaan 3 §. "
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025. "
        "Tätä lakia sovelletaan lain voimaantulon jälkeen vireille tulleisiin asioihin."
    )
    result = parse_clause(text)
    assert len(result.meta_clauses) == 2
    kinds = {c.kind for c in result.meta_clauses}
    assert MetaClauseKind.COMMENCEMENT in kinds
    assert MetaClauseKind.TRANSITION in kinds


# ---------------------------------------------------------------------------
# Phase 7 integration: meta clauses flow through resolve → lower pipeline
# ---------------------------------------------------------------------------


def test_meta_clauses_in_clause_ast():
    """Meta clauses injected into SurfaceClause produce MetaClause in ClauseAST."""
    from lawvm.core.clause_ast import MetaClause as ClauseASTMetaClause

    text = "muutetaan 5 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    result = parse_clause(text)
    # ClauseAST contains MetaClause nodes alongside structural RefAmend nodes
    all_nodes = [n for vg in result.clause_ast.verb_groups for n in vg.nodes]
    meta_in_ast = [n for n in all_nodes if isinstance(n, ClauseASTMetaClause)]
    assert len(meta_in_ast) == 1
    assert meta_in_ast[0].kind == MetaClauseKind.COMMENCEMENT
    assert "voimaan" in meta_in_ast[0].raw_text.lower()


def test_meta_clauses_in_clause_ast_structural_preserved():
    """Structural nodes are not lost when meta clauses are injected."""
    from lawvm.core.clause_ast import RefAmend

    text = "kumotaan 3 §, muutetaan 5 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    result = parse_clause(text)
    all_nodes = [n for vg in result.clause_ast.verb_groups for n in vg.nodes]
    ref_amends = [n for n in all_nodes if isinstance(n, RefAmend)]
    # At least the structural ops are present
    assert len(ref_amends) >= 2


def test_pure_meta_text_produces_clause_ast_meta_nodes():
    """Pure meta text with no structural verb produces MetaClause in ClauseAST."""
    from lawvm.core.clause_ast import MetaClause as ClauseASTMetaClause

    text = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
    result = parse_clause(text)
    all_nodes = [n for vg in result.clause_ast.verb_groups for n in vg.nodes]
    meta_in_ast = [n for n in all_nodes if isinstance(n, ClauseASTMetaClause)]
    assert len(meta_in_ast) == 1
    assert meta_in_ast[0].kind == MetaClauseKind.COMMENCEMENT


def test_meta_clauses_in_resolved_surface():
    """Meta clauses appear as ResolvedMetaClause in the resolved surface."""
    from lawvm.finland.johtolause.surface_resolve import (
        ResolvedSurfaceClause,
    )

    text = "muutetaan 5 §. Tämä laki on voimassa 31 päivään joulukuuta 2026."
    result = parse_clause(text)
    assert result.resolved is not None
    assert isinstance(result.resolved, ResolvedSurfaceClause)
    resolved_meta = list(result.resolved.meta_clauses)
    assert len(resolved_meta) == 1
    assert resolved_meta[0].kind == MetaClauseKind.EXPIRY
