"""Production-path tests for the Finnish 2023/127 original-enactment join.

Every hostile enters ``compute_original_enactment_source_completeness``.
``SOURCE_DENOMINATOR_ACCOUNTED`` is reached only through the complete
predicate. J1 stays open.
"""

import inspect
from dataclasses import fields, replace
from typing import Literal, Protocol, runtime_checkable

import pytest
from lxml import etree

from lawvm.finland.base_source_set.roles import BaseSourceRole, BaseSourceRoleTerminal
from lawvm.finland.compiler_source_selection.requirement import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    RequirementRole,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadOutcome,
)
from lawvm.finland.compiler_source_selection.selection import (
    _SUPPORTED_SOURCE_UNIT_SCOPES,
)
from lawvm.finland.compiler_source_selection.universe import (
    _W3A_REVIEWED_REVISION_POPULATION,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _grouping_dependency_evidence_available,
    _source_owned_temporal_claim_available,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
    SourceWrapperKind,
)
from lawvm.finland.exact_source_topology.syntax import (
    FrozenSyntaxAdmissionKind,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceCompartmentStatus,
    AbsenceLocatorSource,
    assess_absence_from_units,
    assess_original_enactment_absence,
)
from lawvm.finland.original_enactment_source_completeness.account import (
    CompletenessComputationDisposition,
    CompletenessOutcome,
    CompletenessRowTerminal,
    OriginalEnactmentCompletenessComputation,
    OriginalEnactmentSourceCompletenessAccount,
)
from lawvm.finland.original_enactment_source_completeness.check import (
    check_original_enactment_source_completeness,
)
from lawvm.finland.original_enactment_source_completeness.compute import (
    OriginalEnactmentCompletenessRequest,
    ProposedContentFamilyValue,
    ProposedFamilyValueKind,
    RoleByteOffer,
    _predicate_would_account,
    compute_original_enactment_source_completeness,
    offered_revision_identity_is_prefix,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ProjectedSectionTerminal,
    SourceSpanRole,
    project_unsupported_section,
    table_contribution_is_checked,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ABSENCE_SEARCH_RULE_ID,
    AMENDMENT_DIGEST,
    AMENDMENT_LABELS,
    AMENDMENT_REQUIREMENT_ID,
    ASSEMBLY_PAIRING_GROUP,
    CANONICAL_REQUIREMENT_IDS,
    DENOMINATOR_MEMBER_IDS,
    FRAGMENT_CLAIMED_SCOPE,
    FRAGMENT_COMPOSITION_PROFILE_ID,
    FRAGMENT_CONTENT_PROFILE_ID,
    HTML_PUBLICATION_DIGEST,
    HTML_PUBLICATION_LOCATOR,
    INLINE_PRESERVED_PARAGRAPH_FAMILY_ID,
    MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID,
    OPERATIVE_TABLE_FAMILY_ID,
    LATER_AMENDMENT_DIGESTS,
    OPEN_STOPS,
    ORIGINAL_ENACTMENT_BYTE_LENGTH,
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_EXACT_REVISION_SET_ID,
    ORIGINAL_ENACTMENT_LOCATOR,
    ORIGINAL_ENACTMENT_REVISION_ID,
    ORIGINAL_ENACTMENT_WORK_ID,
    PAIRING_GROUP,
    POPULATION_AMENDMENT,
    POPULATION_FRAGMENT,
    POPULATION_ORIGINAL,
    RECORDING_INCLUDED_LEGAL_CONTENT,
    RECORDING_PUBLICATION_WITNESS,
    REMAINDER_ROWS,
    SECTION_IDS,
    TRACK_B_CITE_CHECK_ROOT,
)
from lawvm.finland.original_enactment_source_completeness.selected_read import (
    OriginalEnactmentReadAttempt,
)
from lawvm.finland.original_enactment_source_completeness.requirement import (
    OriginalEnactmentRequirementVariant,
    fi_original_enactment_source_w3a_primary_v0,
    original_enactment_requirements_for_work,
)
from lawvm.finland.original_enactment_source_completeness.selection import (
    OriginalEnactmentSelectionOutcome,
    select_original_enactment_sources,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverseMember,
    observed_original_enactment_universe,
    original_enactment_universe,
)
from lawvm.finland.source_model import content_digest_witness

_EMITTED = ("sec_2", "sec_3", "sec_4", "sec_8", "sec_9")
_FAMILY_TERMINALS = {
    "sec_1": CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH,
    "sec_5": CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION,
    "sec_6": CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE,
    "sec_7": CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE,
}
_SWEDISH_LOCATOR = "finlex://sd/2023/127/swe/main.xml"
_AMENDMENT_LOCATOR = "finlex://sd/2026/87/fin/main.xml"
_CONS_LOCATORS = (
    "finlex://sd-cons/2023/127/fin@20230127/main.xml",
    "finlex://sd-cons/2023/127/fin@20260087/main.xml",
)
_EXCLUSION_INTRO = "Luonnonhaittakorvausta ei makseta:"
_SEC6_LEAD = (
    "Luonnonhaittakorvausta voidaan myöntää tukialueittain seuraava "
    "euromäärä hehtaarilta:"
)
_SEC7_LEAD = (
    "Luonnonhaittakorvausta voidaan myöntää maatilan koon mukaan seuraavasti:"
)
_ADVERSE_MEDIA = (
    "finlex://sd/2024/716/fin/media/8238.pdf",
    "finlex://sd/2024/716/fin/media/8240.pdf",
    "finlex://sd/2024/716/swe/media/8237.pdf",
    "finlex://sd/2024/716/swe/media/8239.pdf",
)


def _spans() -> dict[str, bytes]:
    corpus = get_corpus()
    locators = (
        ORIGINAL_ENACTMENT_LOCATOR,
        _SWEDISH_LOCATOR,
        _AMENDMENT_LOCATOR,
        *_CONS_LOCATORS,
        HTML_PUBLICATION_LOCATOR,
    )
    loaded: dict[str, bytes] = {}
    for locator in locators:
        raw = corpus.read_locator(locator)
        assert raw is not None, locator
        loaded[locator] = raw
    source = corpus.read_source("2023/127")
    assert source == loaded[ORIGINAL_ENACTMENT_LOCATOR]
    return loaded


@pytest.fixture(scope="module")
def spans() -> dict[str, bytes]:
    return _spans()


@runtime_checkable
class _EnumerableArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, url: str) -> bytes | None: ...


class _ArchiveLocatorSource:
    """Closed locator universe backed by the corpus archive."""

    def __init__(self, archive: _EnumerableArchive) -> None:
        self._archive = archive

    def locators(self, pattern: str) -> list[str]:
        return list(self._archive.locators(pattern))

    def read_locator(self, locator: str) -> bytes | None:
        return self._archive.get(locator)


class _MappedLocatorSource:
    """Explicit locator map. A missing read stays unread."""

    def __init__(
        self, rows: dict[str, tuple[tuple[str, bytes | None], ...]]
    ) -> None:
        self._rows = rows

    def locators(self, pattern: str) -> list[str]:
        return [locator for locator, _raw in self._rows.get(pattern, ())]

    def read_locator(self, locator: str) -> bytes | None:
        for found in self._rows.values():
            for candidate, raw in found:
                if candidate == locator:
                    return raw
        return None


def _real_absence_source() -> _ArchiveLocatorSource:
    corpus = get_corpus()
    archive = getattr(corpus, "_archive", None)
    if not isinstance(archive, _EnumerableArchive):
        raise RuntimeError("original-enactment absence test requires an enumerable archive")
    return _ArchiveLocatorSource(archive)


def _attempt(replica_id: str, owned_bytes: bytes | None) -> OriginalEnactmentReadAttempt:
    return OriginalEnactmentReadAttempt(
        replica_id=replica_id,
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        owned_bytes=owned_bytes,
    )


def _compute(
    raw: bytes,
    *,
    requirement_ids: tuple[str, ...] | None = None,
    denominator_member_ids: tuple[str, ...] | None = None,
    offered_revision_identity: str | None = None,
    role_byte_offers: tuple[RoleByteOffer, ...] = (),
    proposed_family_values: tuple[ProposedContentFamilyValue, ...] = (),
    act_claim: Literal["denominator", "fragment_count"] = "denominator",
    closure_claim: Literal["none", "base_source_set_produced"] = "none",
    selected_state_claim: Literal["none", "track_b_produced"] = "none",
    benign_emission_claim: bool = False,
    absence_claim: Literal["uncertified", "zero_element_count"] = "uncertified",
    absence_locator_source: AbsenceLocatorSource | None = None,
    admit_despite_shape_eid: str | None = None,
    dispose_by_sec_9_heading: bool = False,
) -> OriginalEnactmentCompletenessComputation:
    return compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(_attempt(ORIGINAL_ENACTMENT_LOCATOR, raw),),
            requirement_ids=requirement_ids,
            denominator_member_ids=denominator_member_ids,
            offered_revision_identity=offered_revision_identity,
            role_byte_offers=role_byte_offers,
            proposed_family_values=proposed_family_values,
            act_claim=act_claim,
            closure_claim=closure_claim,
            selected_state_claim=selected_state_claim,
            benign_emission_claim=benign_emission_claim,
            absence_claim=absence_claim,
            absence_locator_source=absence_locator_source,
            admit_despite_shape_eid=admit_despite_shape_eid,
            dispose_by_sec_9_heading=dispose_by_sec_9_heading,
        )
    )


def _account(
    raw: bytes,
    *,
    proposed_family_values: tuple[ProposedContentFamilyValue, ...] = (),
    act_claim: Literal["denominator", "fragment_count"] = "denominator",
    closure_claim: Literal["none", "base_source_set_produced"] = "none",
    selected_state_claim: Literal["none", "track_b_produced"] = "none",
    benign_emission_claim: bool = False,
    absence_claim: Literal["uncertified", "zero_element_count"] = "uncertified",
    absence_locator_source: AbsenceLocatorSource | None = None,
    admit_despite_shape_eid: str | None = None,
    dispose_by_sec_9_heading: bool = False,
) -> OriginalEnactmentSourceCompletenessAccount:
    computation = _compute(
        raw,
        proposed_family_values=proposed_family_values,
        act_claim=act_claim,
        closure_claim=closure_claim,
        selected_state_claim=selected_state_claim,
        benign_emission_claim=benign_emission_claim,
        absence_claim=absence_claim,
        absence_locator_source=absence_locator_source,
        admit_despite_shape_eid=admit_despite_shape_eid,
        dispose_by_sec_9_heading=dispose_by_sec_9_heading,
    )
    assert computation.account is not None
    return computation.account


def _assert_open_stops(account: OriginalEnactmentSourceCompletenessAccount) -> None:
    assert account.completeness_outcome is CompletenessOutcome.OPEN
    assert account.selected_legal_state_present is False
    assert account.j1_open is True
    assert account.open_stops == OPEN_STOPS
    assert account.publication_witness_is_selected_read is False
    assert account.publication_witness_locator == HTML_PUBLICATION_LOCATOR
    assert account.publication_witness_digest == HTML_PUBLICATION_DIGEST
    names = {field.name for field in fields(account)}
    assert "j4_closure" not in names
    assert "checked_finland_base_origin" not in names
    assert "selected_legal_state_cut" not in names
    assert all(
        row.terminal is not CompletenessRowTerminal.ABSENCE_CHECKED
        for row in account.denominator_rows
    )
    by_population = {row.population_id: row for row in account.populations}
    assert set(by_population) == {
        POPULATION_ORIGINAL,
        POPULATION_FRAGMENT,
        POPULATION_AMENDMENT,
    }
    original = by_population[POPULATION_ORIGINAL]
    fragment = by_population[POPULATION_FRAGMENT]
    amendment = by_population[POPULATION_AMENDMENT]
    assert all(section_id in original.member_keys for section_id in SECTION_IDS)
    assert "statuteProvisionsWrapper" in original.member_keys
    assert fragment.identity == (
        f"{FRAGMENT_CONTENT_PROFILE_ID}|{FRAGMENT_COMPOSITION_PROFILE_ID}"
    )
    assert set(amendment.member_keys) == {"label:3", "label:4"}
    assert set(amendment.member_keys).isdisjoint(SECTION_IDS)
    assert original.member_keys != fragment.member_keys
    assert account.amendment_citation_requirement_id == AMENDMENT_REQUIREMENT_ID
    assert account.amendment_citation_digest == AMENDMENT_DIGEST
    assert account.amendment_citation_labels == AMENDMENT_LABELS
    assert account.later_amendment_digests == LATER_AMENDMENT_DIGESTS
    remainder = {(row.locator, row.content_digest) for row in account.remainder_rows}
    assert remainder == {(locator, digest) for locator, digest, _reason in REMAINDER_ROWS}


def _assert_emitted_families(account: OriginalEnactmentSourceCompletenessAccount) -> None:
    """Witness the frozen XML shape. A flattened string is not an emission."""
    rows = {row.row_id: row for row in account.denominator_rows}
    for section_id, terminal in _FAMILY_TERMINALS.items():
        assert rows[section_id].terminal is terminal
    assert account.unclassified_content == ()
    assert len(account.inline_contributions) == 1
    inline = account.inline_contributions[0]
    assert inline.family_id == INLINE_PRESERVED_PARAGRAPH_FAMILY_ID
    assert inline.section_eid == "sec_1"
    assert inline.section_occurrence_id == rows["sec_1"].occurrence_id
    assert inline.checked is True
    assert inline.unconsumed_sibling_occurrence_ids == ()
    assert [span.role for span in inline.spans] == [
        SourceSpanRole.HOST_TEXT,
        SourceSpanRole.INLINE,
        SourceSpanRole.TAIL,
    ]
    assert [len(span.text) for span in inline.spans] == [582, 20, 332]
    assert [span.char_start for span in inline.spans] == [0, 582, 602]
    assert inline.spans[-1].char_end == 934
    assert inline.spans[1].text == "luonnonhaittakorvaus"
    assert inline.spans[2].text.startswith(") ja sen toimeenpanosta")
    assert "luonnonhaittakorvaus" not in inline.spans[0].text
    assert inline.spans[0].inline_occurrence_id is None
    assert inline.spans[1].inline_occurrence_id == inline.spans[2].inline_occurrence_id
    assert all(
        span.paragraph_occurrence_id == inline.paragraph_occurrence_id
        for span in inline.spans
    )

    assert len(account.exclusion_contributions) == 1
    exclusion = account.exclusion_contributions[0]
    assert exclusion.family_id == MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID
    assert exclusion.section_eid == "sec_5"
    assert exclusion.section_occurrence_id == rows["sec_5"].occurrence_id
    assert exclusion.intro_text == _EXCLUSION_INTRO
    assert exclusion.intro_occurrence_id != exclusion.intro_paragraph_occurrence_id
    assert len(exclusion.items) == 7
    assert [item.order for item in exclusion.items] == list(range(1, 8))
    assert [item.paragraph_eid for item in exclusion.items] == [
        f"sec_5__subsec_1__para_{index}" for index in range(1, 8)
    ]
    assert [item.label_text for item in exclusion.items] == [
        f"{index})\u2002" for index in range(1, 8)
    ]
    assert exclusion.items[0].item_text == "kasvimaasta; "
    assert len({item.item_text for item in exclusion.items}) == 7
    assert exclusion.intro_text != "".join(item.item_text for item in exclusion.items)
    assert len({item.paragraph_occurrence_id for item in exclusion.items}) == 7

    tables = {item.section_eid: item for item in account.operative_table_contributions}
    assert set(tables) == {"sec_6", "sec_7"}
    for section_id, table in tables.items():
        assert table.family_id == OPERATIVE_TABLE_FAMILY_ID
        assert table.checked is True
        assert table.section_occurrence_id == rows[section_id].occurrence_id
        assert table.row_count == 4
        assert all(cell.local_name == "td" for cell in table.cells)
        assert len(table.prose_siblings) == 1
        assert table.prose_siblings[0].occurrence_id not in {
            cell.cell_occurrence_id for cell in table.cells
        }
    sec_6 = tables["sec_6"]
    assert sec_6.cell_count == 12
    assert sec_6.prose_siblings[0].raw_text == _SEC6_LEAD
    empty = {
        (cell.row_index, cell.col_index) for cell in sec_6.cells if cell.empty
    }
    assert empty == {(0, 0), (0, 2), (1, 0)}
    by_coord = {(cell.row_index, cell.col_index): cell.raw_text for cell in sec_6.cells}
    assert "euroa ha" in by_coord[0, 1]
    assert "EU-osarahoitteinen luonnonhaittakorvaus" in by_coord[1, 1]
    assert "kokonaan kansallisesti rahoitettava luonnonhaittakorvaus" in by_coord[1, 2]
    assert "tukialue AB" in by_coord[2, 0]
    assert "68" in by_coord[2, 1]
    assert "149" in by_coord[2, 2]
    assert "tukialue C" in by_coord[3, 0]
    assert "93" in by_coord[3, 1]
    sec_7 = tables["sec_7"]
    assert sec_7.cell_count == 8
    assert sec_7.prose_siblings[0].raw_text == _SEC7_LEAD
    assert not any(cell.empty for cell in sec_7.cells)
    percent = {
        (cell.row_index, cell.col_index): cell.raw_text
        for cell in sec_7.cells
        if cell.col_index == 1 and cell.row_index > 0
    }
    assert all("\u00a0" in text for text in percent.values())


def _section_text(raw: bytes, eid: str) -> str:
    root = etree.fromstring(raw)
    for element in root.iter():
        if isinstance(element.tag, str) and element.tag.endswith("}section"):
            if element.get("eId") == eid:
                return "".join(str(part) for part in element.itertext())
    raise AssertionError(eid)


def _replace_section(original: bytes, amendment: bytes, eid: str) -> bytes:
    original_root = etree.fromstring(original)
    amendment_root = etree.fromstring(amendment)
    original_section = None
    amendment_section = None
    for element in original_root.iter():
        if isinstance(element.tag, str) and element.tag.endswith("}section"):
            if element.get("eId") == eid:
                original_section = element
    for element in amendment_root.iter():
        if isinstance(element.tag, str) and element.tag.endswith("}section"):
            if element.get("eId") == eid:
                amendment_section = element
    assert original_section is not None
    assert amendment_section is not None
    parent = original_section.getparent()
    assert parent is not None
    index = list(parent).index(original_section)
    parent.remove(original_section)
    parent.insert(index, amendment_section)
    mutated = etree.tostring(original_root, xml_declaration=False, encoding="UTF-8")
    assert isinstance(mutated, bytes)
    return mutated


def test_sibling_requirement_does_not_widen_amendment_selection() -> None:
    requirement_set = fi_original_enactment_source_w3a_primary_v0()
    assert requirement_set.set_id == "fi_original_enactment_source_w3a_primary_v0"
    assert tuple(row.requirement_id for row in requirement_set.requirements) == (
        CANONICAL_REQUIREMENT_IDS
    )
    roles = {
        OriginalEnactmentRequirementVariant.METADATA: BaseSourceRole.METADATA_EXPRESSION,
        OriginalEnactmentRequirementVariant.STRUCTURE: (
            BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        ),
        OriginalEnactmentRequirementVariant.PAYLOAD_TEXT: (
            BaseSourceRole.BODY_TEXT_EXPRESSION
        ),
    }
    for requirement in requirement_set.requirements:
        assert requirement.base_role is roles[requirement.variant]
        assert requirement.source_unit_scope == "original_enactment_xml"
        assert requirement.content_digest is None
        assert requirement.locator is None
        assert requirement.candidate_revision_id is None
        assert requirement.amending_work_id is None
        assert requirement.section_labels == ()
        assert requirement.currentness_required is False
    universe = original_enactment_universe(requirement_set)
    assert len(universe.members) == 1
    member = universe.members[0]
    assert member.work_id == ORIGINAL_ENACTMENT_WORK_ID
    assert not hasattr(member, "amendment_id")
    selection = select_original_enactment_sources(universe)
    assert len(selection.selected) == 3
    assert len({row.content_digest for row in selection.selected}) == 1
    assert RequirementRole.__args__ == ("amendment_instruction_source",)
    assert _SUPPORTED_SOURCE_UNIT_SCOPES == frozenset({"amendment_instruction_xml"})
    assert all(
        amendment_id != ORIGINAL_ENACTMENT_WORK_ID
        for _tip, amendment_id in _W3A_REVIEWED_REVISION_POPULATION
    )
    assert (
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.requirements[0].requirement_id
        == AMENDMENT_REQUIREMENT_ID
    )
    for helper in (
        _source_owned_temporal_claim_available,
        _grouping_dependency_evidence_available,
    ):
        source = inspect.getsource(helper)
        assert "return False" in source
        assert "return True" not in source


def test_exact_revision_requirements_name_a_work_outside_the_pin() -> None:
    """The same selector names another work. The pinned universe stays one member."""
    pinned = fi_original_enactment_source_w3a_primary_v0()
    pinned_universe = original_enactment_universe(pinned)
    same_member = observed_original_enactment_universe(
        pinned,
        pinned_universe.members,
    )
    assert same_member.population_root == pinned_universe.population_root
    other = original_enactment_requirements_for_work("2010/373")
    assert other.set_id == ORIGINAL_ENACTMENT_EXACT_REVISION_SET_ID
    assert tuple(row.work_id for row in other.requirements) == ("2010/373",) * 3
    assert tuple(row.requirement_id for row in other.requirements) != (
        CANONICAL_REQUIREMENT_IDS
    )
    member = OriginalEnactmentUniverseMember(
        work_id="2010/373",
        revision_id="rev:candidate:2010/373",
        content_digest="digest-a",
        expression_language="fi",
        locator_witness="witness://2010/373",
    )
    rival = OriginalEnactmentUniverseMember(
        work_id="2010/373",
        revision_id="rev:candidate:2010/373:other",
        content_digest="digest-b",
        expression_language="fi",
        locator_witness="witness://2010/373/other",
    )
    selected = select_original_enactment_sources(
        observed_original_enactment_universe(other, (member,))
    )
    assert selected.outcome is OriginalEnactmentSelectionOutcome.PRODUCED
    assert {row.work_id for row in selected.selected} == {"2010/373"}
    assert {row.content_digest for row in selected.selected} == {"digest-a"}
    refused = select_original_enactment_sources(
        observed_original_enactment_universe(other, (member, rival))
    )
    assert refused.outcome is OriginalEnactmentSelectionOutcome.CONTRADICTED
    assert refused.selected == ()
    missed = select_original_enactment_sources(
        observed_original_enactment_universe(other, pinned_universe.members)
    )
    assert missed.outcome is OriginalEnactmentSelectionOutcome.UNAVAILABLE
    assert missed.selected == ()


def test_happy_original_enactment_account_stays_open(spans: dict[str, bytes]) -> None:
    raw = spans[ORIGINAL_ENACTMENT_LOCATOR]
    assert len(raw) == ORIGINAL_ENACTMENT_BYTE_LENGTH
    assert content_digest_witness(raw).digest == ORIGINAL_ENACTMENT_DIGEST
    computation = _compute(raw)
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN
    assert computation.reason == "open"
    assert check_original_enactment_source_completeness(computation) == ()
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert account.semantic_digest == ORIGINAL_ENACTMENT_DIGEST
    assert account.selected_read_outcome == str(SelectedSourceReadOutcome.PRODUCED)
    assert account.selected_revision_id == ORIGINAL_ENACTMENT_REVISION_ID
    assert account.selected_revision_id == f"fi_farchive_content:{ORIGINAL_ENACTMENT_DIGEST}"
    assert account.assembly_revision_id == (
        f"rev:farchive:{ORIGINAL_ENACTMENT_WORK_ID}:{ORIGINAL_ENACTMENT_DIGEST[:16]}"
    )
    assert account.assembly_revision_id != account.selected_revision_id
    assert account.revision_join_refused is False
    assert account.scoped_topology_check_root == TRACK_B_CITE_CHECK_ROOT
    assert account.assembly_content_digest == ORIGINAL_ENACTMENT_DIGEST
    assert account.track_b_owner_selected_legal_state_present is False
    assert len(account.selected_use_roots) == 3
    assert len(set(account.selected_use_roots)) == 3
    assert account.base_source_set_outcome == "BaseSourceSetProduced"
    assert account.full_work_claim == "FullWorkGenesisNotClaimed"
    assert account.base_source_pairing_group == PAIRING_GROUP
    assert account.base_source_pairing_group != ASSEMBLY_PAIRING_GROUP
    bound = {
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    }
    observed = {role: terminal for role, terminal in account.role_terminals}
    for role in bound:
        assert observed[str(role)] == str(BaseSourceRoleTerminal.BOUND)
    assert observed[str(BaseSourceRole.ATTACHMENT_SOURCE)] == str(
        BaseSourceRoleTerminal.NOT_APPLICABLE
    )
    assert observed[str(BaseSourceRole.EVIDENCE_ONLY_SOURCE)] == str(
        BaseSourceRoleTerminal.NOT_APPLICABLE
    )
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["meta"].terminal is CompletenessRowTerminal.METADATA_BOUND
    assert rows["preface"].terminal is CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY
    assert rows["preamble"].terminal is CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY
    assert rows["body"].terminal is None
    assert rows["body"].recording == RECORDING_INCLUDED_LEGAL_CONTENT
    assert rows["statuteProvisionsWrapper"].terminal is (
        CompletenessRowTerminal.TRANSPARENT_CARRIER
    )
    assert rows["conclusions"].terminal is CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY
    for eid in _EMITTED:
        assert rows[eid].terminal is CompletenessRowTerminal.EMITTED_PLAIN_SECTION
    _assert_emitted_families(account)
    assert rows["compartment:body"].terminal is None
    assert rows["compartment:body"].recording == RECORDING_INCLUDED_LEGAL_CONTENT
    assert account.body_recording == RECORDING_INCLUDED_LEGAL_CONTENT
    assert account.attachment_element_count == 0
    assert account.absence_assessment is not None
    assert account.absence_assessment.search_ran is False
    assert account.absence_assessment.unresolved_obligations == (
        "search_universe_not_supplied",
    )
    assert rows["compartment:attachment"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )
    assert rows["compartment:supplement"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )
    assert rows["compartment:publication_media"].terminal is None
    assert rows["compartment:publication_media"].recording == RECORDING_PUBLICATION_WITNESS
    assert rows["compartment:publication_media"].terminal is not (
        CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY
    )
    assert account.fragment_claimed_scope == FRAGMENT_CLAIMED_SCOPE
    assert account.fragment_composition_outcome == "FragmentCompositionWithheld"
    assert account.fragment_contribution_eids == _EMITTED
    assert account.fragment_contribution_keys != DENOMINATOR_MEMBER_IDS
    assert _predicate_would_account(
        account.denominator_rows, account.role_terminals
    ) is False
    with pytest.raises(ValueError, match="complete predicate"):
        replace(
            account,
            completeness_outcome=CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED,
        )
    checked_attachment = tuple(
        replace(row, terminal=CompletenessRowTerminal.ABSENCE_CHECKED)
        if row.row_id == "compartment:attachment"
        else row
        for row in account.denominator_rows
    )
    with pytest.raises(ValueError, match="absence row"):
        replace(account, denominator_rows=checked_attachment)


def test_h_j4_amend_bytes_contradicts_base_role(spans: dict[str, bytes]) -> None:
    amendment = spans[_AMENDMENT_LOCATOR]
    assert content_digest_witness(amendment).digest == AMENDMENT_DIGEST
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        role_byte_offers=(
            RoleByteOffer(
                role=BaseSourceRole.BODY_TEXT_EXPRESSION,
                owned_bytes=amendment,
            ),
        ),
    )
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert account.selected_read_outcome == str(SelectedSourceReadOutcome.PRODUCED)
    observed = {role: terminal for role, terminal in account.role_terminals}
    assert observed[str(BaseSourceRole.BODY_TEXT_EXPRESSION)] == str(
        BaseSourceRoleTerminal.CONTRADICTED
    )
    assert AMENDMENT_DIGEST in account.later_amendment_digests
    assert account.completeness_outcome is not CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED


@pytest.mark.parametrize("locator", _CONS_LOCATORS)
def test_h_j4_cons_is_not_the_selected_read(
    spans: dict[str, bytes], locator: str
) -> None:
    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(attempts=(_attempt(locator, spans[locator]),))
    )
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert account.selected_read_outcome == str(SelectedSourceReadOutcome.CONTRADICTED)
    assert account.semantic_digest is None
    assert account.selected_revision_id is None


def test_h_j4_html_stays_a_publication_remainder(spans: dict[str, bytes]) -> None:
    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(_attempt(HTML_PUBLICATION_LOCATOR, spans[HTML_PUBLICATION_LOCATOR]),)
        )
    )
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    _assert_open_stops(account)
    assert account.semantic_digest != HTML_PUBLICATION_DIGEST
    assert account.publication_witness_is_selected_read is False
    assert any(
        row.locator == HTML_PUBLICATION_LOCATOR
        and row.content_digest == HTML_PUBLICATION_DIGEST
        for row in account.remainder_rows
    )


def test_h_j4_swedish_original_is_ineligible(spans: dict[str, bytes]) -> None:
    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(_attempt(_SWEDISH_LOCATOR, spans[_SWEDISH_LOCATOR]),)
        )
    )
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    _assert_open_stops(account)
    assert account.semantic_digest is None
    assert any(row.locator == _SWEDISH_LOCATOR for row in account.remainder_rows)


def test_h_j4_reselect_does_not_adopt_a_readable_consolidation(
    spans: dict[str, bytes],
) -> None:
    consolidation = _CONS_LOCATORS[0]
    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(
                _attempt(ORIGINAL_ENACTMENT_LOCATOR, None),
                _attempt(consolidation, spans[consolidation]),
            )
        )
    )
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_UNAVAILABLE
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert account.selected_read_outcome == str(SelectedSourceReadOutcome.UNAVAILABLE)
    assert account.semantic_digest is None
    assert account.selected_revision_id is None
    assert account.base_source_set_root is None
    assert account.exact_topology_root is None


def test_h_j4_collapse_refuses_one_requirement_id(spans: dict[str, bytes]) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        requirement_ids=("req:fi_base_metadata:2023/127",),
    )
    assert computation.disposition is CompletenessComputationDisposition.REFUSED
    assert computation.account is None
    assert computation.reason == "requirement_set_collapsed"
    assert check_original_enactment_source_completeness(computation) == ()


def test_h_j4_labels_are_not_the_act_denominator(spans: dict[str, bytes]) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        denominator_member_ids=AMENDMENT_LABELS,
    )
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert tuple(row.row_id for row in account.denominator_rows) == AMENDMENT_LABELS
    assert all(
        row.terminal is CompletenessRowTerminal.CONTRADICTED
        for row in account.denominator_rows
    )
    assert account.completeness_outcome is not CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED


def test_h_j4_drop_sec_contradicts_the_account(spans: dict[str, bytes]) -> None:
    declared = tuple(row_id for row_id in DENOMINATOR_MEMBER_IDS if row_id != "sec_1")
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        denominator_member_ids=declared,
    )
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    _assert_open_stops(account)
    assert "sec_1" not in {row.row_id for row in account.denominator_rows}
    assert "sec_1" in {
        key
        for row in account.populations
        if row.population_id == POPULATION_ORIGINAL
        for key in row.member_keys
    }


def test_h_j4_replace_34_contradicts_mutated_original(spans: dict[str, bytes]) -> None:
    original = spans[ORIGINAL_ENACTMENT_LOCATOR]
    amendment = spans[_AMENDMENT_LOCATOR]
    assert _section_text(original, "sec_3") != _section_text(amendment, "sec_3")
    mutated = _replace_section(original, amendment, "sec_3")
    assert _section_text(mutated, "sec_3") == _section_text(amendment, "sec_3")
    assert content_digest_witness(mutated).digest != ORIGINAL_ENACTMENT_DIGEST
    computation = _compute(mutated)
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    _assert_open_stops(account)
    assert account.selected_read_outcome == str(SelectedSourceReadOutcome.CONTRADICTED)
    assert account.semantic_digest is None


def test_h_j4_wrapper_omission_contradicts(spans: dict[str, bytes]) -> None:
    declared = tuple(
        row_id for row_id in DENOMINATOR_MEMBER_IDS if row_id != "statuteProvisionsWrapper"
    )
    assert all(section_id in declared for section_id in SECTION_IDS)
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        denominator_member_ids=declared,
    )
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
    _assert_open_stops(account)
    assert "statuteProvisionsWrapper" not in {row.row_id for row in account.denominator_rows}


def _syntax_occurrences(syntax) -> tuple[FinlandSourceStructuralOccurrence, ...]:
    """Link frozen elements in source order. The table producer reads this link."""
    document = syntax.document_element
    assert document is not None
    rows: list[FinlandSourceStructuralOccurrence] = []

    def walk(unit, parent_id: str | None) -> str:
        occurrence_id = f"table-span:{unit.unit_id}"
        child_ids = tuple(walk(child, occurrence_id) for child in unit.children)
        source_eid = None
        for key, value in unit.attributes:
            if key.rsplit("}", 1)[-1] == "eId":
                source_eid = value
        rows.append(
            FinlandSourceStructuralOccurrence(
                revision_id="table-span",
                occurrence_id=occurrence_id,
                parent_occurrence_id=parent_id,
                ordered_child_ids=child_ids,
                channel=SourcePopulationChannel.IN_POPULATION,
                region=SourceRegionKind.BODY,
                carrier_marker=SourceCarrierMarker.NONE,
                wrapper_kind=SourceWrapperKind.UNKNOWN,
                namespace_uri=unit.namespace_uri,
                local_name=unit.local_name,
                source_eid=source_eid,
                source_path=unit.source_path,
                syntax_unit_id=unit.unit_id,
            )
        )
        return occurrence_id

    walk(document, None)
    return tuple(rows)


def _project_table(raw: bytes, eid: str):
    admission = admit_finland_frozen_source_syntax(raw)
    assert admission.kind is FrozenSyntaxAdmissionKind.ADMITTED
    assert admission.syntax is not None
    occurrences = _syntax_occurrences(admission.syntax)
    section_rows = [
        row for row in occurrences if row.local_name == "section" and row.source_eid == eid
    ]
    assert len(section_rows) == 1
    return project_unsupported_section(
        section_eid=eid,
        section=section_rows[0],
        by_id={row.occurrence_id: row for row in occurrences},
        units=index_syntax_units(admission.syntax),
        blocked=False,
    )


def _cell_grid(table) -> tuple[tuple[int, int, str, str, bool], ...]:
    return tuple(
        (cell.row_index, cell.col_index, cell.local_name, cell.raw_text, cell.empty)
        for cell in table.cells
    )


def _assert_checked_archive_table(projection, *, cell_count: int, lead: str):
    assert projection.terminal is ProjectedSectionTerminal.TABLE
    table = projection.table
    assert table is not None
    assert table.checked is True
    assert table_contribution_is_checked(table)
    assert table.family_id == OPERATIVE_TABLE_FAMILY_ID
    assert table.cell_count == cell_count
    assert table.row_count == 4
    assert len(table.prose_siblings) == 1
    assert table.prose_siblings[0].raw_text == lead
    return table


def _section_cells(raw: bytes, eid: str) -> list[etree._Element]:
    return _section_cells_in(etree.fromstring(raw), eid)


def _section_cells_in(root: etree._Element, eid: str) -> list[etree._Element]:
    for element in root.iter():
        if isinstance(element.tag, str) and element.tag.endswith("}section"):
            if element.get("eId") == eid:
                return [
                    cell
                    for cell in element.iter()
                    if isinstance(cell.tag, str)
                    and (cell.tag.endswith("}td") or cell.tag.endswith("}th"))
                ]
    raise AssertionError(eid)


def _rewrite_cell_spans(
    raw: bytes,
    eid: str,
    spans: tuple[tuple[int, str, str], ...],
) -> bytes:
    root = etree.fromstring(raw)
    cells = _section_cells_in(root, eid)
    for index, name, value in spans:
        cells[index].set(name, value)
    rewritten = etree.tostring(root, xml_declaration=False, encoding="UTF-8")
    assert isinstance(rewritten, bytes)
    return rewritten


def test_operative_table_keeps_absent_and_explicit_unit_spans(
    spans: dict[str, bytes],
) -> None:
    """2023/127 sections 6 and 7 stay checked when no cell span carries extent."""
    raw = spans[ORIGINAL_ENACTMENT_LOCATOR]
    for eid, cell_count in (("sec_6", 12), ("sec_7", 8)):
        cells = _section_cells(raw, eid)
        assert len(cells) == cell_count
        assert all(cell.get("rowspan") is None and cell.get("colspan") is None for cell in cells)
    published = {
        item.section_eid: item
        for item in _account(raw).operative_table_contributions
    }
    leads = {"sec_6": _SEC6_LEAD, "sec_7": _SEC7_LEAD}
    counts = {"sec_6": 12, "sec_7": 8}
    reserialized = etree.tostring(
        etree.fromstring(raw), xml_declaration=False, encoding="UTF-8"
    )
    assert isinstance(reserialized, bytes)
    for eid in ("sec_6", "sec_7"):
        produced = _assert_checked_archive_table(
            _project_table(raw, eid), cell_count=counts[eid], lead=leads[eid]
        )
        assert _cell_grid(produced) == _cell_grid(published[eid])
        reserialized_table = _assert_checked_archive_table(
            _project_table(reserialized, eid),
            cell_count=counts[eid],
            lead=leads[eid],
        )
        assert _cell_grid(reserialized_table) == _cell_grid(produced)
        explicit = raw
        for name in ("rowspan", "colspan"):
            explicit = _rewrite_cell_spans(
                explicit,
                eid,
                tuple((index, name, "1") for index in range(counts[eid])),
            )
        explicit_table = _assert_checked_archive_table(
            _project_table(explicit, eid),
            cell_count=counts[eid],
            lead=leads[eid],
        )
        assert _cell_grid(explicit_table) == _cell_grid(produced)
        assert table_contribution_is_checked(explicit_table)


@pytest.mark.parametrize(
    ("attribute", "value"),
    [
        ("colspan", "2"),
        ("rowspan", "2"),
        ("colspan", "0"),
        ("rowspan", ""),
        ("colspan", "01"),
        ("colspan", "1 "),
        ("{http://www.w3.org/1999/xhtml}colspan", "2"),
    ],
)
@pytest.mark.parametrize("eid", ["sec_6", "sec_7"])
def test_operative_table_withholds_nontrivial_span(
    spans: dict[str, bytes], eid: str, attribute: str, value: str
) -> None:
    """A span other than explicit 1 is not returned as the unspanned grid."""
    raw = spans[ORIGINAL_ENACTMENT_LOCATOR]
    absent = _project_table(raw, eid)
    assert absent.table is not None and table_contribution_is_checked(absent.table)
    withheld = _project_table(
        _rewrite_cell_spans(raw, eid, ((-1, attribute, value),)),
        eid,
    )
    assert withheld.terminal is ProjectedSectionTerminal.UNSUPPORTED
    assert withheld.table is None
    assert withheld.inline is None
    assert withheld.exclusion is None
    assert withheld.table != absent.table


_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _channel_section(eid: str, content: str) -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN}"><act><body><section eId="{eid}">'
        f"<num>1</num><heading>H</heading>"
        f'<subsection eId="{eid}__subsec_1"><content>{content}</content>'
        f"</subsection></section></body></act></akomaNtoso>"
    ).encode()


def _assert_withheld(content: str) -> None:
    projection = _project_table(_channel_section("sec_t", content), "sec_t")
    assert projection.terminal is ProjectedSectionTerminal.UNSUPPORTED
    assert projection.table is None
    assert projection.inline is None
    assert projection.exclusion is None


def test_direct_table_text_is_ordered_or_withheld() -> None:
    """Cell text stays in source order. Text the grid cannot own is withheld."""
    wrapped = _project_table(
        _channel_section(
            "sec_t",
            "<p>Lead</p><table><tr><td><p>one</p></td><td><p>two</p></td></tr></table>",
        ),
        "sec_t",
    )
    assert wrapped.terminal is ProjectedSectionTerminal.TABLE
    assert wrapped.table is not None
    assert wrapped.table.prose_siblings[0].raw_text == "Lead"
    assert [cell.raw_text for cell in wrapped.table.cells] == ["one", "two"]

    direct = _project_table(
        _channel_section(
            "sec_t",
            "<p>Lead</p><table><tr><td>alpha</td>"
            "<td>before<p>mid</p>after</td></tr></table>",
        ),
        "sec_t",
    )
    assert direct.terminal is ProjectedSectionTerminal.TABLE
    assert direct.table is not None
    assert [cell.raw_text for cell in direct.table.cells] == ["alpha", "beforemidafter"]
    assert direct.table.cells[0].content_occurrence_id is None
    assert direct.table.cells[1].content_occurrence_id is not None

    _assert_withheld(
        "<p>Lead</p><table>NOTE<tr><td><p>one</p></td></tr></table>"
    )
    _assert_withheld(
        "<p>Lead</p><table><tr>NOTE<td><p>one</p></td></tr></table>"
    )
    _assert_withheld(
        "<p>Lead</p><table><tr><td>a</td></tr><!--c-->MORE<tr><td>b</td></tr></table>"
    )


def test_comment_tail_remains_in_the_inline_channel() -> None:
    """A comment body is not a span, and text after the comment stays in order."""
    control = _project_table(
        _channel_section("sec_i", "<p>Hello there <i>term</i> tail</p>"),
        "sec_i",
    )
    commented = _project_table(
        _channel_section(
            "sec_i",
            "<p>Hello<!--secret--> there <i>te<!--hide-->rm</i> tail</p>",
        ),
        "sec_i",
    )
    assert control.terminal is ProjectedSectionTerminal.INLINE
    assert commented.terminal is ProjectedSectionTerminal.INLINE
    assert control.inline is not None and commented.inline is not None
    assert [span.text for span in commented.inline.spans] == [
        span.text for span in control.inline.spans
    ]
    assert [span.text for span in commented.inline.spans] == [
        "Hello there ",
        "term",
        " tail",
    ]
    assert [span.role for span in commented.inline.spans] == [
        SourceSpanRole.HOST_TEXT,
        SourceSpanRole.INLINE,
        SourceSpanRole.TAIL,
    ]
    assert "secret" not in "".join(span.text for span in commented.inline.spans)
    assert "hide" not in "".join(span.text for span in commented.inline.spans)


def test_comment_body_stays_out_of_table_cell_text() -> None:
    projection = _project_table(
        _channel_section(
            "sec_t",
            "<p>Lead</p><table><tr>"
            "<td>legal<!--secret--> text</td>"
            "<td><p>before<!--no-->after</p></td>"
            "</tr></table>",
        ),
        "sec_t",
    )
    assert projection.terminal is ProjectedSectionTerminal.TABLE
    assert projection.table is not None
    assert [cell.raw_text for cell in projection.table.cells] == [
        "legal text",
        "beforeafter",
    ]
    assert projection.table.prose_siblings[0].raw_text == "Lead"
    joined = "".join(cell.raw_text for cell in projection.table.cells)
    assert "secret" not in joined
    assert "no" not in joined


def test_h_j4_flatten_table_does_not_emit(spans: dict[str, bytes]) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        proposed_family_values=(
            ProposedContentFamilyValue(
                section_eid="sec_6",
                kind=ProposedFamilyValueKind.FLATTENED_CONTENT_STRING,
            ),
            ProposedContentFamilyValue(
                section_eid="sec_7",
                kind=ProposedFamilyValueKind.FLATTENED_CONTENT_STRING,
            ),
        ),
    )
    account = computation.account
    assert account is not None
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN
    _assert_open_stops(account)
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["sec_6"].terminal is CompletenessRowTerminal.UNSUPPORTED_SHAPE
    assert rows["sec_7"].terminal is CompletenessRowTerminal.UNSUPPORTED_SHAPE
    assert rows["sec_1"].terminal is (
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH
    )
    assert account.operative_table_contributions == ()
    assert account.unclassified_content == ()
    assert {item.section_eid for item in account.family_refusals} == {"sec_6", "sec_7"}
    assert all(
        item.proposal_kind == str(ProposedFamilyValueKind.FLATTENED_CONTENT_STRING)
        for item in account.family_refusals
    )


def test_h_j4_drop_inline_does_not_emit(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        proposed_family_values=(
            ProposedContentFamilyValue(
                section_eid="sec_1",
                kind=ProposedFamilyValueKind.DROPPED_INLINE,
            ),
        ),
    )
    _assert_open_stops(account)
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["sec_1"].terminal is CompletenessRowTerminal.UNSUPPORTED_SHAPE
    assert account.inline_contributions == ()
    assert account.unclassified_content == ()
    assert rows["sec_5"].terminal is (
        CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION
    )
    assert account.family_refusals[0].section_eid == "sec_1"
    assert account.family_refusals[0].row_terminal == str(
        CompletenessRowTerminal.UNSUPPORTED_SHAPE
    )
    assert "sec_1" not in account.fragment_contribution_eids


def test_h_j4_drop_paragraph_does_not_emit(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        proposed_family_values=(
            ProposedContentFamilyValue(
                section_eid="sec_5",
                kind=ProposedFamilyValueKind.DROPPED_PARAGRAPH,
                paragraph_eid="para_1",
            ),
        ),
    )
    _assert_open_stops(account)
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["sec_5"].terminal is CompletenessRowTerminal.UNSUPPORTED_SHAPE
    assert account.exclusion_contributions == ()
    assert account.unclassified_content == ()
    assert rows["sec_1"].terminal is (
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH
    )
    assert account.family_refusals[0].paragraph_eid == "para_1"
    assert account.family_refusals[0].row_terminal == str(
        CompletenessRowTerminal.UNSUPPORTED_SHAPE
    )


def test_h_j4_fragment_count_is_not_the_act(spans: dict[str, bytes]) -> None:
    account = _account(spans[ORIGINAL_ENACTMENT_LOCATOR], act_claim="fragment_count")
    _assert_open_stops(account)
    assert account.fragment_count_refused_as_act is True
    assert account.fragment_contribution_keys != DENOMINATOR_MEMBER_IDS
    assert account.completeness_outcome is CompletenessOutcome.OPEN


def test_h_j4_bss_produced_is_not_j4_closure(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        closure_claim="base_source_set_produced",
    )
    _assert_open_stops(account)
    assert account.closure_claim_refused is True
    assert account.full_work_claim == "FullWorkGenesisNotClaimed"
    assert "STOP-C-SCOPE-COMPLETE" in account.open_stops
    assert account.completeness_outcome is CompletenessOutcome.OPEN


def test_h_j4_topology_is_not_selected_legal_state(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        selected_state_claim="track_b_produced",
    )
    _assert_open_stops(account)
    assert account.selected_legal_state_present is False
    assert account.track_b_owner_selected_legal_state_present is False
    assert account.scoped_topology_check_root == TRACK_B_CITE_CHECK_ROOT


def test_h_j4_benign_syntax_is_not_content_emission(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        benign_emission_claim=True,
    )
    _assert_open_stops(account)
    assert account.benign_emission_refused is True
    _assert_emitted_families(account)


def test_h_j4_zero_attachments_are_not_absence_checked(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        absence_claim="zero_element_count",
    )
    _assert_open_stops(account)
    assert account.absence_claim_refused is True
    assert account.attachment_element_count == 0
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )
    assert rows["compartment:supplement"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )


def test_h_j4_eid_does_not_admit_a_failed_shape(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        admit_despite_shape_eid="sec_1",
    )
    _assert_open_stops(account)
    assert account.eid_admission_refused == ("sec_1",)
    assert "sec_1" not in account.fragment_contribution_eids
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["sec_1"].terminal is (
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH
    )


def test_h_j4_sec_9_heading_does_not_dispose_j1(spans: dict[str, bytes]) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        dispose_by_sec_9_heading=True,
    )
    _assert_open_stops(account)
    assert account.heading_disposal_refused is True
    assert account.j1_open is True
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["sec_1"].terminal is (
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH
    )
    assert rows["sec_9"].terminal is CompletenessRowTerminal.EMITTED_PLAIN_SECTION
    assert "sec_1" not in account.fragment_contribution_eids


@pytest.mark.parametrize(
    "offered",
    (
        ORIGINAL_ENACTMENT_DIGEST[:16],
        f"rev:farchive:{ORIGINAL_ENACTMENT_WORK_ID}:{ORIGINAL_ENACTMENT_DIGEST[:16]}",
    ),
)
def test_h_j4_prefix_does_not_join(spans: dict[str, bytes], offered: str) -> None:
    assert offered_revision_identity_is_prefix(offered, ORIGINAL_ENACTMENT_DIGEST)
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        offered_revision_identity=offered,
    )
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN
    account = computation.account
    assert account is not None
    _assert_open_stops(account)
    assert account.revision_join_refused is True
    assert account.scoped_topology_check_root is None
    assert account.selected_revision_id == ORIGINAL_ENACTMENT_REVISION_ID
    assert account.selected_revision_id != offered
    assert check_original_enactment_source_completeness(computation) == ()


def _assert_accounted_does_not_close_j4(
    account: OriginalEnactmentSourceCompletenessAccount,
) -> None:
    assert account.completeness_outcome is CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED
    assert account.j1_open is True
    assert account.open_stops == OPEN_STOPS
    assert account.selected_legal_state_present is False
    assert account.publication_witness_is_selected_read is False
    assert account.full_work_claim == "FullWorkGenesisNotClaimed"
    assert account.fragment_contribution_eids == _EMITTED
    assert account.fragment_contribution_keys != DENOMINATOR_MEMBER_IDS
    names = {field.name for field in fields(account)}
    assert "j4_closure" not in names
    assert "checked_finland_base_origin" not in names
    assert "selected_legal_state_cut" not in names
    assert account.scoped_topology_check_root == TRACK_B_CITE_CHECK_ROOT


def test_native_source_denominator_is_accounted(spans: dict[str, bytes]) -> None:
    raw = spans[ORIGINAL_ENACTMENT_LOCATOR]
    source = _real_absence_source()
    computation = _compute(raw, absence_locator_source=source)
    assert computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN
    assert computation.reason == "source_denominator_accounted"
    assert check_original_enactment_source_completeness(computation) == ()
    account = computation.account
    assert account is not None
    _assert_accounted_does_not_close_j4(account)
    _assert_emitted_families(account)
    assert account.attachment_element_count == 0
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is CompletenessRowTerminal.ABSENCE_CHECKED
    assert rows["compartment:supplement"].terminal is CompletenessRowTerminal.ABSENCE_CHECKED
    assessment = account.absence_assessment
    assert assessment is not None
    assert assessment.rule_id == ABSENCE_SEARCH_RULE_ID
    assert assessment.search_ran is True
    assert assessment.unresolved_obligations == ()
    assert assessment.hits == ()
    assert assessment.attachment_status is AbsenceCompartmentStatus.CHECKED
    assert assessment.supplement_status is AbsenceCompartmentStatus.CHECKED
    assert {query.query_id: query.pattern for query in assessment.queries} == {
        "sd_fin_tree": "finlex://sd/2023/127/fin/%",
        "sd_swe_tree": "finlex://sd/2023/127/swe/%",
    }
    located = {locator for query in assessment.queries for locator in query.locators}
    assert located == {
        "finlex://sd/2023/127/fin/main.xml",
        "finlex://sd/2023/127/swe/main.xml",
    }
    assert all("2023/1270" not in locator for locator in located)
    assert all(query.unreadable_locators == () for query in assessment.queries)
    assert all(query.enumeration_closed for query in assessment.queries)
    with pytest.raises(ValueError, match="checked contribution"):
        replace(account, inline_contributions=())


def test_j1_writer_span_binding_is_shape_only(spans: dict[str, bytes]) -> None:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        bind_inline_source_spans,
    )

    account = _compute(spans[ORIGINAL_ENACTMENT_LOCATOR]).account
    assert account is not None
    binding = bind_inline_source_spans(account)
    assert binding is not None
    assert [(s.role, s.start, s.end) for s in binding.tail_layout][-1] == (
        "unconsumed_whitespace", 303, 332
    )
    assert binding.contribution.spans[-1].char_start == 602
    contribution = binding.contribution
    tail = contribution.spans[-1]
    adversaries = (
        replace(account, semantic_digest="wrong"),
        replace(account, selected_revision_id="wrong"),
        replace(account, inline_contributions=(replace(
            contribution, spans=(*contribution.spans[:-1], replace(
                tail, text=tail.text[:303], char_end=tail.char_start + 303
            ))
        ),)),
    )
    assert all(bind_inline_source_spans(adverse) is None for adverse in adversaries)
    for invalid in (
        (),
        (replace(contribution, checked=False),),
        (replace(contribution, spans=(
            *contribution.spans[:-1], replace(tail, char_start=0)
        )),),
    ):
        with pytest.raises(ValueError, match="checked contribution"):
            replace(account, inline_contributions=invalid)


def test_j1_writer_channels_rebind_to_native_bytes(spans: dict[str, bytes]) -> None:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        bind_inline_source_spans,
        rebind_inline_source_condition,
    )
    from lawvm.finland.regulated_action_validity import SENTENCE_3

    source = spans[ORIGINAL_ENACTMENT_LOCATOR]
    account = _compute(source).account
    assert account is not None
    binding = bind_inline_source_spans(account)
    assert binding is not None
    result = rebind_inline_source_condition(binding, source)
    assert result is not None and result.provenance is not None
    consumed = result.provenance.consumed_spans
    assert [(span.start, span.end, span.text) for span in consumed] == [
        (161, 303, SENTENCE_3)
    ]
    assert not result.provenance.inline_map.atom_c_consumed
    assert not result.provenance.inline_map.element_text_consumed
    assert rebind_inline_source_condition(binding, source + b" ") is None
    host = binding.contribution.spans[0]
    forged = replace(
        binding,
        contribution=replace(
            binding.contribution,
            spans=(replace(host, text="X" + host.text[1:]), *binding.contribution.spans[1:]),
        ),
    )
    assert rebind_inline_source_condition(forged, source) is None


def test_h_j4_fragment_count_stays_open_when_rows_account(
    spans: dict[str, bytes],
) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        act_claim="fragment_count",
        absence_locator_source=_real_absence_source(),
    )
    assert computation.reason == "open"
    account = computation.account
    assert account is not None
    assert account.completeness_outcome is CompletenessOutcome.OPEN
    assert account.fragment_count_refused_as_act is True
    assert account.j1_open is True
    assert _predicate_would_account(
        account.denominator_rows, account.role_terminals
    ) is True
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is CompletenessRowTerminal.ABSENCE_CHECKED
    assert check_original_enactment_source_completeness(computation) == ()


def test_h_j4_bss_closure_claim_does_not_block_source_accounting(
    spans: dict[str, bytes],
) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        closure_claim="base_source_set_produced",
        absence_locator_source=_real_absence_source(),
    )
    account = computation.account
    assert account is not None
    assert computation.reason == "source_denominator_accounted"
    _assert_accounted_does_not_close_j4(account)
    assert account.closure_claim_refused is True
    assert "STOP-C-SCOPE-COMPLETE" in account.open_stops
    assert check_original_enactment_source_completeness(computation) == ()


def test_h_j4_zero_element_shortcut_ignores_a_closed_universe(
    spans: dict[str, bytes],
) -> None:
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        absence_claim="zero_element_count",
        absence_locator_source=_real_absence_source(),
    )
    _assert_open_stops(account)
    assert account.absence_claim_refused is True
    assert account.attachment_element_count == 0
    assessment = account.absence_assessment
    assert assessment is not None
    assert assessment.search_ran is False
    assert assessment.unresolved_obligations == ("search_universe_not_supplied",)
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )
    assert rows["compartment:supplement"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )


def test_h_j4_empty_enumerator_is_not_proved_absence(spans: dict[str, bytes]) -> None:
    computation = _compute(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        absence_locator_source=_MappedLocatorSource({}),
    )
    account = computation.account
    assert account is not None
    assert computation.reason == "open"
    assert account.completeness_outcome is CompletenessOutcome.OPEN
    assessment = account.absence_assessment
    assert assessment is not None
    assert assessment.search_ran is True
    assert "selected_expression_absent_from_fin_tree" in assessment.unresolved_obligations
    assert assessment.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert assessment.supplement_status is AbsenceCompartmentStatus.NOT_PROVED
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )
    assert check_original_enactment_source_completeness(computation) == ()


def test_h_j4_unreadable_media_stays_unresolved(spans: dict[str, bytes]) -> None:
    source = _MappedLocatorSource(
        {
            "finlex://sd/2023/127/fin/%": (
                ("finlex://sd/2023/127/fin/main.xml", b"fin"),
                ("finlex://sd/2023/127/fin/media/missing.pdf", None),
            ),
            "finlex://sd/2023/127/swe/%": (
                ("finlex://sd/2023/127/swe/main.xml", b"swe"),
            ),
        }
    )
    account = _account(
        spans[ORIGINAL_ENACTMENT_LOCATOR],
        absence_locator_source=source,
    )
    assessment = account.absence_assessment
    assert assessment is not None
    assert assessment.search_ran is True
    assert (
        "unreadable:finlex://sd/2023/127/fin/media/missing.pdf"
        in assessment.unresolved_obligations
    )
    assert any(hit.kind == "media" for hit in assessment.hits)
    assert assessment.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert assessment.supplement_status is AbsenceCompartmentStatus.NOT_PROVED
    assert account.completeness_outcome is CompletenessOutcome.OPEN
    rows = {row.row_id: row for row in account.denominator_rows}
    assert rows["compartment:attachment"].terminal is (
        CompletenessRowTerminal.ABSENCE_NOT_PROVED
    )


def test_h_j4_work_id_wildcard_is_not_a_closed_key() -> None:
    assessment = assess_absence_from_units(
        work_id="2023/127%",
        units={},
        source=_MappedLocatorSource({}),
    )
    assert assessment.search_ran is False
    assert assessment.unresolved_obligations == ("work_id_not_a_closed_locator_key",)
    assert assessment.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert assessment.supplement_status is AbsenceCompartmentStatus.NOT_PROVED


def test_adverse_2024_716_attachment_is_not_certified_by_zero_elements() -> None:
    corpus = get_corpus()
    raw = corpus.read_locator("finlex://sd/2024/716/fin/main.xml")
    assert raw is not None
    assessment = assess_original_enactment_absence(
        work_id="2024/716",
        owned_bytes=raw,
        source=_real_absence_source(),
    )
    assert assessment.rule_id == ABSENCE_SEARCH_RULE_ID
    assert assessment.search_ran is True
    assert assessment.unresolved_obligations == ()
    assert not any(hit.kind == "element" for hit in assessment.hits)
    hcontainers = [hit for hit in assessment.hits if hit.kind == "hcontainer"]
    assert hcontainers
    assert all(hit.compartment == "attachment" for hit in hcontainers)
    media = {hit.witness for hit in assessment.hits if hit.kind == "media"}
    assert media == set(_ADVERSE_MEDIA)
    assert assessment.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert assessment.supplement_status is AbsenceCompartmentStatus.CHECKED
    root = etree.fromstring(raw)
    attachment_text = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if etree.QName(element).localname != "hcontainer":
            continue
        if element.get("name") not in {"attachment", "attachments"}:
            continue
        collapsed = "".join(str(part) for part in element.itertext())
        attachment_text.append(" ".join(collapsed.split()))
    assert attachment_text
    assert all(text.startswith("Liitteet") for text in attachment_text)


@pytest.fixture(scope="module")
def historical_fragment(spans):
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    )
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request

    bss, raw, revision = _closed_bss(payload=spans[ORIGINAL_ENACTMENT_LOCATOR])
    request = _genesis_request(bss, raw, revision)
    value = body.compute_finland_body_fragment_composition(
        request, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    )
    assert value.check_violations == ()
    assert value.outcome is body.FragmentCompositionOutcome.WITHHELD
    assert value.cut2.outcome is body.FragmentElaborationOutcome.PRODUCED
    assert value.cut3.outcome is body.ContributionConstructionOutcome.PRODUCED
    assert value.cut4.outcome is body.ProgrammeClosureOutcome.WITHHELD
    return value


@pytest.mark.parametrize(
    "cut2_status,cut3_status,cut4_status,bss_produced,genesis_produced,failed_cut,expected",
    (
        ("PRODUCED", "PRODUCED", "PRODUCED", True, True, None, "PRODUCED"),
        ("PRODUCED", "PRODUCED", None, True, True, None, "WITHHELD"),
        ("CONTRADICTED", "PRODUCED", None, True, True, None, "CONTRADICTED"),
        ("UNAVAILABLE", "CONTRADICTED", None, False, True, None, "CONTRADICTED"),
        ("PRODUCED", "PRODUCED", "CONTRADICTED", False, True, None, "CONTRADICTED"),
        ("UNAVAILABLE", "PRODUCED", None, True, True, None, "UNAVAILABLE"),
        ("PRODUCED", "PRODUCED", None, False, True, None, "UNAVAILABLE"),
        ("WITHHELD", "WITHHELD", None, True, True, None, "OBSERVATION_ONLY_CONTINUATION"),
        ("WITHHELD", "WITHHELD", None, True, False, None, "WITHHELD"),
        ("PRODUCED", "UNAVAILABLE", None, True, True, None, "WITHHELD"),
        ("PRODUCED", "PRODUCED", "UNAVAILABLE", True, True, None, "WITHHELD"),
        ("PRODUCED", "PRODUCED", "PRODUCED", True, True, "cut2", "WITHHELD"),
        ("PRODUCED", "PRODUCED", "PRODUCED", True, True, "cut3", "WITHHELD"),
        ("PRODUCED", "PRODUCED", "PRODUCED", True, True, "cut4", "WITHHELD"),
    ),
)
def test_composition_aggregate_preserves_negative_order_and_unrequested_stage(
    historical_fragment, cut2_status, cut3_status, cut4_status, bss_produced,
    genesis_produced, failed_cut, expected,
):
    from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.enactment_genesis.account import EnactmentGenesisOutcome

    value = historical_fragment
    # These are real cut species with synthetic outcome mutations for the pure
    # aggregate's truth table, not imported certificates or legal positives.
    violation = (body.FragmentCompositionCheckViolation.CUT2_CHECK_FAILED,)
    cut2 = replace(value.cut2, outcome=body.FragmentElaborationOutcome[cut2_status],
                   check_violations=violation if failed_cut == "cut2" else ())
    cut3 = replace(value.cut3, outcome=body.ContributionConstructionOutcome[cut3_status],
                   check_violations=violation if failed_cut == "cut3" else ())
    cut4 = None if cut4_status is None else replace(
        value.cut4, outcome=body.ProgrammeClosureOutcome[cut4_status],
        check_violations=violation if failed_cut == "cut4" else (),
    )
    request = value.request if bss_produced else replace(
        value.request, base_source_set=replace(value.request.base_source_set, outcome=BaseSourceSetOutcome.CONTRADICTED),
    )
    genesis = value.observation_genesis if genesis_produced else replace(
        value.observation_genesis, outcome=EnactmentGenesisOutcome.CONTRADICTED,
    )
    assert body._fragment_composition_outcome(request, genesis, cut2, cut3, cut4) is body.FragmentCompositionOutcome[expected]


def test_j4_shape_uses_actual_cuts_with_full_body_predecessor_unavailable(spans, monkeypatch):
    from lawvm.finland.original_enactment_source_completeness import compute as owner

    def forbidden(*args, **kwargs):
        raise AssertionError("J4 rebuilt a full descendant composition")

    # Poison exactly the old producer binding; its removal is the cutover.
    monkeypatch.setattr(owner, "compute_finland_body_fragment_composition", forbidden, raising=False)
    result = _compute(spans[ORIGINAL_ENACTMENT_LOCATOR])
    assert check_original_enactment_source_completeness(result) == ()
    assert result.account is not None
    assert result.account.fragment_claimed_scope == FRAGMENT_CLAIMED_SCOPE
    assert result.account.fragment_composition_outcome == "FragmentCompositionWithheld"
    assert result.account.fragment_contribution_eids == _EMITTED
    assert result.account.selected_legal_state_present is False


@pytest.mark.parametrize("status", ("WITHHELD", "UNAVAILABLE", "CONTRADICTED"))
def test_j4_projects_actual_nonproduced_cut3_without_inventing_scope(spans, monkeypatch, status):
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.original_enactment_source_completeness import compute as owner

    real = owner._seal_cut3
    def unavailable(*args, **kwargs):
        cut = real(*args, **kwargs)
        return replace(cut, outcome=body.ContributionConstructionOutcome[status], product=None)
    monkeypatch.setattr(owner, "_seal_cut3", unavailable)
    result = _compute(spans[ORIGINAL_ENACTMENT_LOCATOR])
    assert result.account is not None
    assert result.account.fragment_claimed_scope is None
    expected = "FragmentCompositionContradicted" if status == "CONTRADICTED" else "FragmentCompositionWithheld"
    assert result.account.fragment_composition_outcome == expected
    assert result.account.selected_legal_state_present is False


def test_j4_shape_is_independent_of_outer_depth_and_restores_failed_attempt(spans, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.original_enactment_source_completeness import compute as owner

    raw = spans[ORIGINAL_ENACTMENT_LOCATOR]
    baseline = _compute(raw)
    def nested(depth):
        token = body._composition_depth.set(depth)
        try:
            result = _compute(raw)
            assert body._composition_depth.get() == depth
            return result
        finally:
            body._composition_depth.reset(token)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(nested, (0, 7)))
    assert all(result == baseline for result in results)
    real = owner._seal_cut3
    def interrupted(*args, **kwargs):
        raise RuntimeError("shape interruption")
    with monkeypatch.context() as patch:
        patch.setattr(owner, "_seal_cut3", interrupted)
        with pytest.raises(RuntimeError, match="shape interruption"):
            nested(11)
    assert body._composition_depth.get() == 0
    assert owner._seal_cut3 is real
    assert _compute(raw) == baseline
