"""Heading-optional plain-section profile for original provisions."""

from dataclasses import replace

import pytest

from lawvm.corpus_store import get_corpus_store
from lawvm.finland.compiler_source_selection.universe import (
    reviewed_farchive_revision_id,
)
from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import (
    whole_work_original_consumption as original,
)
from lawvm.finland.enactment_genesis.compute import (
    compute_finland_enactment_genesis,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
    FPCP_IRREL_CONCLUSIONS_FRAME_V1,
    FPCP_IRREL_DOCUMENT_IDENTITY_V1,
    FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
    FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1,
    FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1,
    FPCP_IRREL_PREAMBLE_NO_META_CLAUSE_V1,
    FPCP_IRREL_SIGNING_ISSUANCE_V1,
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    TEMPORAL_APPLICABILITY_POPULATION,
    AtomDispositionKind,
    CoverageAtom,
    CoverageChannel,
    FragmentProgrammeClaimOutcome,
    FpcpCheckViolation,
    TemporalExpressionKind,
    check_fragment_programme_claims,
    _source_bytes_from_request,
    reconstruct_coverage_atoms,
)
from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
    produce_inline_source_scope_evidence,
    produce_plain_inline_source_scope_evidence,
    produce_rich_inline_source_scope_evidence,
)
from lawvm.finland.enactment_genesis import rich_inline_source_scope as source_scope
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FragmentCompositionOutcome,
    check_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.interpretation_check import (
    check_plain_direct_section_content,
)
from lawvm.finland.enactment_genesis.request import (
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    FinlandEnactmentGenesisRequest,
    make_enactment_genesis_request,
)
from lawvm.finland.enactment_genesis.original_source_scope import (
    OriginalSourceScopeRequest,
    SourceRegimeProductKind,
    _source_scope_from_original,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    checked_commencement,
    consume_full_scope_whole_work_original,
    plan_finland_genesis_origin,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.original_enactment_source_completeness.requirement import (
    original_enactment_requirements_for_work,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverseMember,
    observed_original_enactment_universe,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.original_enactment_source_completeness.content_families import (
    SourceSpanRole,
    SourceTextSpan,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
    WholeWorkOriginalWithholdReason,
)
from lawvm.substrate.roots import leaf_hash


def _request(
    work: str,
    profile_id: str,
    *,
    payload_override: bytes | None = None,
):
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        main = (
            payload_override
            if payload_override is not None
            else store.read_source(work)
        )
        if main is None:
            pytest.skip(f"{work} is not in this archive")
        digest = content_digest_witness(main).digest
        member = OriginalEnactmentUniverseMember(
            work_id=work,
            revision_id=reviewed_farchive_revision_id(digest),
            content_digest=digest,
            expression_language="fi",
            locator_witness=f"finlex://sd/{work}/fin/main.xml",
        )
        universe = observed_original_enactment_universe(
            original_enactment_requirements_for_work(work),
            (member,),
        )
        captures = []
        real = body.compute_finland_body_fragment_composition

        def capture_composition(request, **kwargs):
            value = real(request, **kwargs)
            if kwargs.get("checked_account_profile_id") is None:
                captures.append(value)
            return value

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                body,
                "compute_finland_body_fragment_composition",
                capture_composition,
            )
            original.compose_owned_whole_work_original(
                work_id=work,
                payload=main,
                source_universe=universe,
            )
        assert len(captures) == 1
        base = captures[0].request
    finally:
        store.close()
    return make_enactment_genesis_request(
        tip_pin=base.tip_pin,
        base_source_set=base.base_source_set,
        exact_source_topology=base.exact_source_topology,
        predecessor_observations=base.predecessor_observations,
        exact_negative_absence_rule_ids=base.exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=base.allow_collapse_rule_ids,
        interpretation_observation_policy_id=(
            base.interpretation_observation_policy_id
        ),
        plain_direct_section_content_profile_id=profile_id,
        revision_syntax_bindings=base.revision_syntax_bindings,
    )


def test_2022_368_plain_sections_admit_without_headings() -> None:
    request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    genesis = compute_finland_enactment_genesis(request)
    account = genesis.elaboration.account.plain_section_content
    assert account.contribution_count == 2
    assert {row.source_section_eid for row in account.contributions} == {
        "sec_1",
        "sec_2",
    }
    for contribution in account.contributions:
        assert [
            child.kind.value for child in contribution.section_value.children
        ] == ["num", "subsection"]
    assert (
        check_plain_direct_section_content(
            request,
            account,
            structural_occurrence_rows=(
                genesis.elaboration.account.structural_occurrence_rows
            ),
        )
        == ()
    )


def test_2022_368_heading_required_profile_keeps_the_sections_unsupported() -> None:
    request = _request("2022/368", FI_PLAIN_DIRECT_SECTION_CONTENT_V1)
    genesis = compute_finland_enactment_genesis(request)
    account = genesis.elaboration.account.plain_section_content
    assert account.contribution_count == 0
    assert account.unsupported_count > 0
    assert (
        check_plain_direct_section_content(
            request,
            account,
            structural_occurrence_rows=(
                genesis.elaboration.account.structural_occurrence_rows
            ),
        )
        == ()
    )


def test_heading_optional_profile_keeps_2023_127_heading_frames() -> None:
    request = _request(
        "2023/127",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    genesis = compute_finland_enactment_genesis(request)
    account = genesis.elaboration.account.plain_section_content
    assert account.contribution_count > 0
    for contribution in account.contributions:
        assert "heading" in [
            child.kind.value for child in contribution.section_value.children
        ]
    assert (
        check_plain_direct_section_content(
            request,
            account,
            structural_occurrence_rows=(
                genesis.elaboration.account.structural_occurrence_rows
            ),
        )
        == ()
    )


def test_2022_368_heading_optional_composition_consumes_two_plain_sections() -> None:
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        main = store.read_source("2022/368")
        assert main is not None
        digest = content_digest_witness(main).digest
        member = OriginalEnactmentUniverseMember(
            work_id="2022/368",
            revision_id=reviewed_farchive_revision_id(digest),
            content_digest=digest,
            expression_language="fi",
            locator_witness="finlex://sd/2022/368/fin/main.xml",
        )
        universe = observed_original_enactment_universe(
            original_enactment_requirements_for_work("2022/368"),
            (member,),
        )
        captures = []
        real = body.compute_finland_body_fragment_composition

        def capture_composition(request, **kwargs):
            value = real(request, **kwargs)
            if kwargs.get("checked_account_profile_id") is None:
                captures.append((request, value))
            return value

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                body,
                "compute_finland_body_fragment_composition",
                capture_composition,
            )
            result = original.compose_owned_whole_work_original(
                work_id="2022/368",
                payload=main,
                source_universe=universe,
                plain_direct_section_content_profile_id=(
                    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
                ),
            )
    finally:
        store.close()
    assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert result.withhold_reason is None
    assert [section.section_eid for section in result.sections] == [
        "sec_1",
        "sec_2",
    ]
    assert all(section.heading_text == "" for section in result.sections)
    assert len(captures) == 1
    request, composition = captures[0]
    assert check_finland_body_fragment_composition(request, composition) == ()


@pytest.mark.parametrize(
    ("work", "section_eid"),
    [
        ("2020/1002", "sec_1"),
        ("2023/1036", "sec_3"),
        ("2024/1025", "sec_2"),
        ("2024/1025", "sec_4"),
        ("2024/716", "sec_3"),
    ],
)
def test_mixed_subsection_shapes_admit_on_the_plain_section_owner(
    work: str, section_eid: str
) -> None:
    request = _request(work, FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1)
    genesis = compute_finland_enactment_genesis(request)
    account = genesis.elaboration.account.plain_section_content
    matched = [
        row for row in account.contributions if row.source_section_eid == section_eid
    ]
    assert len(matched) == 1
    section = matched[0].section_value
    assert [child.kind.value for child in section.children if child.kind.value == "num"] == [
        "num"
    ]
    assert any(child.kind.value == "subsection" for child in section.children)
    assert (
        check_plain_direct_section_content(
            request,
            account,
            structural_occurrence_rows=(
                genesis.elaboration.account.structural_occurrence_rows
            ),
        )
        == ()
    )


def test_2021_186_and_2022_368_produce_after_named_relation_rules() -> None:
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        for work, section_eids in (
            ("2022/368", ["sec_1", "sec_2"]),
            ("2021/186", ["sec_1", "sec_2", "sec_3", "sec_4"]),
        ):
            main = store.read_source(work)
            if main is None:
                pytest.skip(f"{work} is not in this archive")
            digest = content_digest_witness(main).digest
            member = OriginalEnactmentUniverseMember(
                work_id=work,
                revision_id=reviewed_farchive_revision_id(digest),
                content_digest=digest,
                expression_language="fi",
                locator_witness=f"finlex://sd/{work}/fin/main.xml",
            )
            universe = observed_original_enactment_universe(
                original_enactment_requirements_for_work(work),
                (member,),
            )
            captures = []
            real = body.compute_finland_body_fragment_composition

            def capture_composition(request, _real=real, _captures=captures, **kwargs):
                value = _real(request, **kwargs)
                if kwargs.get("checked_account_profile_id") is None:
                    _captures.append(value)
                return value

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(
                    body,
                    "compute_finland_body_fragment_composition",
                    capture_composition,
                )
                result = original.compose_owned_whole_work_original(
                    work_id=work,
                    payload=main,
                    source_universe=universe,
                )
            assert len(captures) == 1
            composition = captures[0]
            request = composition.request
            assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
            assert [section.section_eid for section in result.sections] == section_eids
            assert composition.fpcp is not None
            assert (
                composition.fpcp.profile_id
                == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
            )
            account = composition.fpcp.account
            assert composition.fpcp.profile_id != (
                "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v5"
            )
            rows = {
                (row.atom_id, row.relation_id): row
                for row in account.atom_dispositions
            }
            binding = request.revision_syntax_bindings[0]
            assert binding.syntax is not None
            units = index_syntax_units(binding.syntax)
            legal_body_atoms = tuple(
                atom
                for atom in reconstruct_coverage_atoms(request)
                if atom.revision_id == binding.revision_id
                and atom.section_eid is not None
                and units[atom.unit_id].local_name == "p"
            )
            assert legal_body_atoms
            assert account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
            assert all(
                rows[(atom.atom_id, relation)].disposition
                is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
                for atom in legal_body_atoms
                for relation in (
                    TEMPORAL_APPLICABILITY_POPULATION,
                    GENESIS_GROUPING_DEPENDENCY_POPULATION,
                )
            )
            if work == "2022/368":
                assert {
                    FPCP_IRREL_DOCUMENT_IDENTITY_V1,
                    FPCP_IRREL_SIGNING_ISSUANCE_V1,
                    FPCP_IRREL_CONCLUSIONS_FRAME_V1,
                    FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1,
                    FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1,
                    FPCP_IRREL_PREAMBLE_NO_META_CLAUSE_V1,
                } <= {
                    row.irrelevance_rule_id for row in account.atom_dispositions
                }
            else:
                expire = [
                    occ
                    for occ in account.temporal_occurrences
                    if occ.expression_kind
                    is TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY
                ]
                assert len(expire) == 1
                assert expire[0].payload.calendar_date == "2021-04-30"
                sec_4_atom = next(
                    atom
                    for atom in legal_body_atoms
                    if atom.unit_id == "u://0/3/0/3/1/0/0"
                )
                temporal = rows[
                    (sec_4_atom.atom_id, TEMPORAL_APPLICABILITY_POPULATION)
                ]
                assert (
                    temporal.disposition
                    is AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
                )
                assert temporal.irrelevance_rule_id is None
    finally:
        store.close()


def test_2021_186_mints_checked_origin_with_separate_expiry() -> None:
    """An original-act expiry is a retained fact, not a second genesis wave."""

    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentTemporalClaimKind,
    )

    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        capture = store.capture_original_source_population("2021/186")
    finally:
        store.close()
    request = _request(
        "2021/186",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    composition = body.compute_finland_body_fragment_composition(request)
    scope_request = OriginalSourceScopeRequest(
        original=request,
        capture=capture,
        claimed_product=SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
    )
    source_scope = _source_scope_from_original(scope_request, composition)
    assert source_scope.blockers == ()
    result = consume_full_scope_whole_work_original(
        scope_request,
        composition,
        source_scope,
    )
    assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    origin = result.full_work_checked_origin
    assert origin is not None
    assert checked_commencement(origin) == "2021-03-11"
    facts = {
        fact.claim_kind: fact.calendar_date
        for fact in origin.source_owned_closure.fixed_dates
    }
    assert (
        facts[FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED]
        == "2021-03-11"
    )
    assert facts[FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY] == "2021-04-30"
    assert composition.fpcp is not None
    planned = plan_finland_genesis_origin(
        origin,
        fpcp_account=composition.fpcp.account,
        branch_id="test:2021/186",
    )
    assert planned.withheld_members == ()
    assert [
        (wave.instant, len(wave.member_refs)) for wave in planned.waves
    ] == [("2021-03-11", 4)]


_2021_186_FIXED_TERM = (
    "Tämä asetus tulee voimaan 11 päivänä maaliskuuta 2021. "
    "Asetus on voimassa 30 päivään huhtikuuta 2021."
)


def _compose_2021_186_with_fixed_term(text: str) -> body.FinlandBaseBodyFragmentComputation:
    store = get_corpus_store(readonly=True)
    try:
        archived = store.read_source("2021/186")
    finally:
        store.close()
    if archived is None:
        pytest.skip("2021/186 is not in this archive")
    source = _2021_186_FIXED_TERM.encode()
    assert archived.count(source) == 1
    request = _request(
        "2021/186",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
        payload_override=archived.replace(source, text.encode()),
    )
    return body.compute_finland_body_fragment_composition(request)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Tämä asetus", "Tämä  asetus"),
        ("asetus tulee", "asetus\ntulee"),
        ("Tämä asetus", "Tämä\nasetus"),
        ("Tämä asetus", "  Tämä asetus"),
        ("Tämä asetus", "Tämä\u00a0asetus"),
        ("huhtikuuta 2021.", "huhtikuuta 2021.  "),
        ("huhtikuuta 2021.", "huhtikuuta 2021.\u00a0"),
        ("huhtikuuta 2021.", "huhtikuuta 2021.\n"),
    ],
)
def test_original_source_preserves_bare_expiry_with_whitespace(before: str, after: str) -> None:
    assert _2021_186_FIXED_TERM.count(before) == 1
    text = _2021_186_FIXED_TERM.replace(before, after)
    composition = _compose_2021_186_with_fixed_term(text)
    assert composition.outcome is FragmentCompositionOutcome.PRODUCED
    assert composition.source_owned_closure.closed
    assert composition.fpcp is not None
    occurrences = composition.fpcp.account.temporal_occurrences
    assert [(occ.expression_kind, occ.payload.calendar_date) for occ in occurrences] == [
        (TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT, "2021-03-11"),
        (TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY, "2021-04-30"),
    ]
    commencement, expiry = text.split(". ", maxsplit=1)
    for occurrence, surface in zip(occurrences, (commencement.strip() + ".", expiry.strip()), strict=True):
        witness = occurrence.syntax_witness
        assert text[witness.char_span_start:witness.char_span_end] == surface
        assert witness.surface_text_digest == leaf_hash("fi.fpcp.surface_text", {"text": surface})


@pytest.mark.parametrize(
    ("antecedent", "expiry"),
    [
        ("Tämä asetus", "Laki on voimassa 30 päivään huhtikuuta 2021."),
        ("Tämä\u00a0asetus", "Laki on voimassa 30 päivään huhtikuuta 2021."),
        ("Toinen asetus", "Asetus on voimassa 30 päivään huhtikuuta 2021."),
        ("Tämä asetus", "Toinen asetus on voimassa 30 päivään huhtikuuta 2021."),
        ("Tämä asetus", "Erityisasetus on voimassa 30 päivään huhtikuuta 2021."),
        ("Tämä asetus", '"Asetus on voimassa 30 päivään huhtikuuta 2021."'),
        ("Tämä asetus", "Jos asetus on voimassa 30 päivään huhtikuuta 2021."),
        ("Tämä asetus", "Asetus on voimassa 30 päivään huhtikuuta 2021, jos valmius jatkuu."),
        (
            "Tämä asetus",
            "Asetus on voimassa 30 päivään huhtikuuta 2021. Asetus on voimassa vuoden 2022 loppuun.",
        ),
    ],
)
def test_original_source_withholds_unbound_follow_on_expiry(antecedent: str, expiry: str) -> None:
    composition = _compose_2021_186_with_fixed_term(
        f"{antecedent} tulee voimaan 11 päivänä maaliskuuta 2021. {expiry}",
    )
    assert composition.outcome is FragmentCompositionOutcome.WITHHELD
    assert composition.source_owned_closure is not None
    assert all(
        fact.claim_kind is not body.FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY
        for fact in composition.source_owned_closure.fixed_dates
    )


def test_2024_482_relative_one_year_expiry_mints_checked_origin() -> None:
    """A relative fixed term resolves from the same-sentence commencement."""

    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentTemporalClaimKind,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FPCP_IRREL_PARAGRAPH_NUM_MARKER_V1,
        FPCP_IRREL_SCOPE_ONLY_APPLICABILITY_V1,
        FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1,
    )

    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        capture = store.capture_original_source_population("2024/482")
    finally:
        store.close()
    request = _request(
        "2024/482",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    composition = body.compute_finland_body_fragment_composition(request)
    assert composition.fpcp is not None
    account = composition.fpcp.account
    assert account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
    assert account.named_residuals == ()
    assert {
        occurrence.expression_kind
        for occurrence in account.temporal_occurrences
    } == {
        TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
        TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY,
    }
    rule_ids = {
        row.irrelevance_rule_id for row in account.atom_dispositions
    }
    assert {
        FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1,
        FPCP_IRREL_PARAGRAPH_NUM_MARKER_V1,
        FPCP_IRREL_SCOPE_ONLY_APPLICABILITY_V1,
    } <= rule_ids

    scope_request = OriginalSourceScopeRequest(
        original=request,
        capture=capture,
        claimed_product=SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
    )
    source_scope = _source_scope_from_original(scope_request, composition)
    assert source_scope.blockers == ()
    result = consume_full_scope_whole_work_original(
        scope_request,
        composition,
        source_scope,
    )
    assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    origin = result.full_work_checked_origin
    assert origin is not None
    assert checked_commencement(origin) == "2024-07-22"
    facts = {
        fact.claim_kind: fact.calendar_date
        for fact in origin.source_owned_closure.fixed_dates
    }
    assert (
        facts[FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED]
        == "2024-07-22"
    )
    assert (
        facts[FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY]
        == "2025-07-21"
    )
    planned = plan_finland_genesis_origin(
        origin,
        fpcp_account=account,
        branch_id="test:2024/482",
    )
    assert planned.withheld_members == ()
    assert [
        (wave.instant, len(wave.member_refs)) for wave in planned.waves
    ] == [("2024-07-22", 7)]


def test_conditional_plain_body_commencement_remains_residual() -> None:
    """A recognized non-fixed commencement clause is not consumed by the body rule."""

    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        main = store.read_source("2022/368")
    finally:
        store.close()
    assert main is not None
    old_text = (
        "Naisten vapaaehtoista asepalvelusta suorittavalle naiselle maksetaan "
        "varusrahaa kultakin palvelusajaksi laskettavalta täydeltä "
        "kalenterivuorokaudelta 0,50 euroa."
    )
    new_text = "Tämä asetus tulee voimaan valtioneuvoston päätöksellä."
    modified = main.replace(old_text.encode(), new_text.encode())
    assert modified != main
    request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
        payload_override=modified,
    )
    composition = body.compute_finland_body_fragment_composition(request)
    assert composition.fpcp is not None
    assert composition.fpcp.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    atom = next(
        atom
        for atom in reconstruct_coverage_atoms(request)
        if atom.unit_id == "u://0/3/0/0/1/0/0"
    )
    rows = {
        (row.atom_id, row.relation_id): row
        for row in composition.fpcp.account.atom_dispositions
    }
    temporal = rows[(atom.atom_id, TEMPORAL_APPLICABILITY_POPULATION)]
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert temporal.irrelevance_rule_id is None


def test_2022_368_checked_origin_from_farchive_main_xml_census() -> None:
    """The farchive fin/main.xml census alone qualifies the original expression.

    The captured fin/swe main-XML population is the source boundary. The
    Swedish member is a parallel expression and contributes no legal state.
    """

    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceDispositionKind,
    )

    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        capture = store.capture_original_source_population("2022/368")
    finally:
        store.close()

    genesis_request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    composition = body.compute_finland_body_fragment_composition(genesis_request)
    assert composition.outcome is FragmentCompositionOutcome.PRODUCED
    scope_request = OriginalSourceScopeRequest(
        original=genesis_request,
        capture=capture,
        claimed_product=SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
    )
    source_scope = _source_scope_from_original(scope_request, composition)
    assert source_scope.blockers == ()
    assert source_scope.qualified_regime is not None
    assert (
        source_scope.qualified_regime.product
        is SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED
    )

    result = consume_full_scope_whole_work_original(
        scope_request,
        composition,
        source_scope,
    )
    assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert result.withhold_reason is None
    origin = result.full_work_checked_origin
    assert origin is not None
    assert origin.work_id == "2022/368"
    assert (
        origin.product
        is SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED
    )
    assert origin.title == "Puolustusministeriön asetus varusrahasta"
    assert [section.section_eid for section in origin.sections] == ["sec_1", "sec_2"]

    fin_rows = tuple(
        row
        for row in source_scope.source_dispositions
        if row.source_locator is not None
        and row.source_locator.endswith("/fin/main.xml")
    )
    swe_rows = tuple(
        row
        for row in source_scope.source_dispositions
        if row.source_locator is not None
        and row.source_locator.endswith("/swe/main.xml")
    )
    assert fin_rows and swe_rows
    assert any(
        row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
        for row in fin_rows
    )
    assert all(
        row.terminal is not OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
        for row in swe_rows
    )


def test_source_bytes_from_request_uses_the_bound_revision() -> None:
    request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    source = _source_bytes_from_request(request)
    assert source is not None
    assert (
        content_digest_witness(source).digest
        == request.revision_syntax_bindings[0].owned_bytes_digest
    )


def test_generic_source_role_shortcut_is_refused_by_the_checker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The checker's rule allowlist independently refuses the removed shortcut."""

    from dataclasses import replace

    import lawvm.finland.enactment_genesis.fragment_programme_claims as fpc
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceDispositionKind,
    )

    request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )

    def generic_source_role_shortcut(request, atoms, rows, source_scope):
        classified: set[tuple[str, str, str]] = set()
        for disposition in source_scope.source_dispositions:
            if disposition.revision_id is None or disposition.terminal not in (
                OriginalSourceDispositionKind.LEGAL_CONTRIBUTION,
                OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
            ):
                continue
            if type(disposition.unit_id) is str:
                classified.add(
                    (
                        disposition.revision_id,
                        disposition.unit_id,
                        str(disposition.channel),
                    )
                )
        atoms_by_id = {atom.atom_id: atom for atom in atoms}
        out = []
        for row in rows:
            atom = atoms_by_id.get(row.atom_id)
            if (
                row.disposition
                not in (
                    fpc.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                    fpc.AtomDispositionKind.RESIDUAL_UNCONSUMED,
                )
                or atom is None
                or (atom.revision_id, atom.unit_id, str(atom.channel))
                not in classified
            ):
                out.append(row)
                continue
            rule_id = "test.generic_source_role_shortcut"
            out.append(
                replace(
                    row,
                    disposition=fpc.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                    irrelevance_rule_id=rule_id,
                    residual_id=None,
                    consumed_span_start=None,
                    consumed_span_end=None,
                    witness_root=fpc.atom_disposition_witness_root_for(
                        atom_id=row.atom_id,
                        relation_id=row.relation_id,
                        disposition=fpc.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                        irrelevance_rule_id=rule_id,
                        residual_id=None,
                        consumed_span_start=None,
                        consumed_span_end=None,
                    ),
                )
            )
        return out

    monkeypatch.setattr(
        fpc,
        "_apply_plain_section_source_scope_overlay",
        generic_source_role_shortcut,
    )
    composition = body.compute_finland_body_fragment_composition(request)
    assert composition.fpcp is not None
    assert (
        composition.fpcp.account.outcome
        is FragmentProgrammeClaimOutcome.CONTRADICTED
    )
    assert (
        fpc.FpcpCheckViolation.IRRELEVANCE_LEMMA
        in composition.fpcp.check_violations
    )


def test_2022_1169_plain_scope_applies_fixed_date_commencement_grouping_lemma() -> None:
    request = _request("2022/1169", FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1)
    composition = body.compute_finland_body_fragment_composition(request)
    contribution_keys = tuple(composition.cut2.account.ordered_contribution_keys)
    assert len(contribution_keys) == 15
    assert any("eid:sec_2" in key for key in contribution_keys)
    assert any("eid:sec_4" in key for key in contribution_keys)
    assert composition.fpcp is not None
    assert composition.fpcp.account is not None
    assert any(
        row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        and row.irrelevance_rule_id
        == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
        for row in composition.fpcp.account.atom_dispositions
    )


def test_2022_1169_rich_inline_scope_preserves_condition_residual() -> None:
    request = _request("2022/1169", FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1)
    composition = body.compute_finland_body_fragment_composition(request)
    assert composition.fpcp is not None
    account = composition.fpcp.account
    assert (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
    )
    assert account.inline_source_scope_root

    evidence = produce_inline_source_scope_evidence(
        request, composition.observation_genesis
    )
    assert len(evidence.bindings) == 10
    assert {row.section_eid for row in evidence.bindings} == {
        "sec_1",
        "sec_2",
        "sec_4",
    }
    plain_eids = {
        row.source_section_eid
        for row in composition.observation_genesis.elaboration.account.plain_section_content.contributions
    }
    assert "sec_1" not in plain_eids
    assert {"sec_2", "sec_4"} <= plain_eids
    rich = produce_rich_inline_source_scope_evidence(
        request, composition.observation_genesis
    )
    plain = produce_plain_inline_source_scope_evidence(
        request, composition.observation_genesis
    )
    assert {row.section_eid for row in rich.bindings} == {"sec_1"}
    assert {row.section_eid for row in plain.bindings} == {"sec_2", "sec_4"}
    assert all(
        row.owner_kind == "rich_section" for row in rich.bindings
    )
    assert all(
        row.owner_kind == "plain_contribution" for row in plain.bindings
    )
    assert all(
        row.atom_span_start == 0 and row.atom_span_end == len(row.text)
        for row in evidence.bindings
    )

    grouping_residuals = [
        row
        for row in account.atom_dispositions
        if row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        and row.disposition.name.startswith("RESIDUAL")
    ]
    assert len(grouping_residuals) == 1
    condition = grouping_residuals[0]
    assert condition.residual_id == "fpcp_cue_directed_dependency_edellyttaen_v1"
    atom = next(
        row for row in account.coverage_atoms if row.atom_id == condition.atom_id
    )
    assert atom.section_eid == "sec_6"
    assert not any(row.atom_id == atom.atom_id for row in evidence.bindings)
    # Attachment alone proves no applicability or grouping fact. The local
    # condition and the repeal of another work both retain their residuals.
    remaining = [
        row for row in account.atom_dispositions
        if row.disposition.name.startswith("RESIDUAL")
    ]
    assert len(remaining) == 2
    assert {
        a.section_eid for a in account.coverage_atoms
        if a.atom_id in {row.atom_id for row in remaining}
    } == {"sec_6", "sec_16"}

    from dataclasses import replace

    source_scope = body._plain_section_source_scope(
        request,
        composition.observation_genesis,
        composition.cut2,
        composition.cut3,
    )
    forged = replace(
        account,
        inline_source_scope_root="sha256:" + "0" * 64,
    )
    violations = check_fragment_programme_claims(
        request,
        composition.observation_genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        source_scope=source_scope,
    )
    assert FpcpCheckViolation.ATOM_TOTALITY in violations


def test_2022_1169_rich_handoff_reaches_checked_origin_consumer() -> None:
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        capture = store.capture_original_source_population("2022/1169")
    finally:
        store.close()
    request = _request("2022/1169", FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1)
    composition = body.compute_finland_body_fragment_composition(request)
    scope_request = OriginalSourceScopeRequest(
        original=request,
        capture=capture,
        claimed_product=(
            SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED
        ),
    )
    source_scope = _source_scope_from_original(scope_request, composition)
    assert source_scope.blockers == ()
    result = consume_full_scope_whole_work_original(
        scope_request,
        composition,
        source_scope,
    )
    assert result.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert (
        result.withhold_reason
        is WholeWorkOriginalWithholdReason.CHECKED_ORIGIN_UNQUALIFIED
    )




def test_prerequisite_on_delegated_commencement_remains_grouping_residual() -> None:
    """A controlled source mutation reaches the real FPCP receiver.

    Unique POWER attachment is a surface fact even when the action decides
    commencement. It cannot supply a no-genesis-edge disposition.
    """
    request = _request("2022/1169", FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1)
    composition = body.compute_finland_body_fragment_composition(request)
    source = _source_bytes_from_request(request)
    assert source is not None
    syntax = request.revision_syntax_bindings[0].syntax
    assert syntax is not None
    texts = (unit.text for unit in index_syntax_units(syntax).values())
    condition = next(
        text for text in texts
        if text is not None and "edellyttäen, että asukastoimikunta" in text
    )
    assert source.count(condition.encode()) == 1
    delegated = (
        "Valtioneuvosto päättää lain voimaantulosta edellyttäen, että "
        "valmiudet ovat olemassa."
    )
    hostile = _request(
        "2022/1169", FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
        payload_override=source.replace(condition.encode(), delegated.encode()),
    )
    result = body.compute_finland_body_fragment_composition(hostile)
    from lawvm.finland.enactment_genesis.fragment_programme_claims import _atom_text
    from lawvm.finland.legal_surface.condition_exception_parse import (
        ATTACH_RESOLVED, parse_condition_exception_sentence,
    )
    surface = parse_condition_exception_sentence(delegated)
    assert len(surface.cores) == 1 and len(surface.qualifiers) == 1
    assert surface.qualifiers[0].attachment_status == ATTACH_RESOLVED
    assert result.fpcp is not None
    atom = next(
        row for row in result.fpcp.account.coverage_atoms
        if _atom_text(hostile, row) == delegated
    )
    disposition = next(
        row for row in result.fpcp.account.atom_dispositions
        if row.atom_id == atom.atom_id
        and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    )
    assert disposition.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert disposition.irrelevance_rule_id is None
    assert result.outcome is FragmentCompositionOutcome.WITHHELD


def test_plain_inline_owner_requires_exact_revision_occurrence_and_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(
        "2022/1169",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    genesis = compute_finland_enactment_genesis(request)
    indexes = source_scope._attempt_indices(request)
    assert len(indexes) == 1
    base = indexes[0]
    section = next(
        occurrence
        for occurrence in base.attempt.occurrences
        if occurrence.source_eid == "sec_2"
    )
    contribution = next(
        row
        for row in genesis.elaboration.account.plain_section_content.contributions
        if row.source_section_eid == "sec_2"
    )
    assert contribution.source_section_occurrence_id == section.occurrence_id

    other_attempt = replace(
        base.attempt,
        revision_id=base.attempt.revision_id + ":other",
    )
    other = source_scope._AttemptIndex(
        other_attempt,
        base.by_id,
        base.units,
    )
    foreign_section = replace(section, namespace_uri="urn:foreign:test")
    foreign_occurrences = tuple(
        foreign_section if row.occurrence_id == section.occurrence_id else row
        for row in base.attempt.occurrences
    )
    foreign_attempt = replace(base.attempt, occurrences=foreign_occurrences)
    foreign_by_id = dict(base.by_id)
    foreign_by_id[section.occurrence_id] = foreign_section
    foreign = source_scope._AttemptIndex(
        foreign_attempt,
        foreign_by_id,
        base.units,
    )
    monkeypatch.setattr(
        source_scope,
        "_attempt_indices",
        lambda _request: (base, other, foreign),
    )

    owners = source_scope._plain_inline_owners(request, genesis)

    assert owners
    assert {owner.revision_id for owner in owners} == {base.attempt.revision_id}
    assert {owner.section_eid for owner in owners} == {"sec_2", "sec_4"}


def test_rich_inline_owner_does_not_cross_revision_plain_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(
        "2022/1169",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    genesis = compute_finland_enactment_genesis(request)
    indexes = source_scope._attempt_indices(request)
    assert len(indexes) == 1
    base = indexes[0]
    section = next(
        occurrence
        for occurrence in base.attempt.occurrences
        if occurrence.source_eid == "sec_1"
    )
    plain = genesis.elaboration.account.plain_section_content
    sample = plain.contributions[0]
    other_revision = base.attempt.revision_id + ":other"
    synthetic_plain_row = replace(
        sample,
        revision_id=other_revision,
        source_section_eid=section.source_eid or "",
        source_section_occurrence_id=section.occurrence_id,
    )
    synthetic_plain = replace(
        plain,
        contributions=plain.contributions + (synthetic_plain_row,),
    )
    synthetic_account = replace(
        genesis.elaboration.account,
        plain_section_content=synthetic_plain,
    )
    synthetic_elaboration = replace(
        genesis.elaboration,
        account=synthetic_account,
    )
    synthetic_genesis = replace(genesis, elaboration=synthetic_elaboration)
    other_attempt = replace(base.attempt, revision_id=other_revision)
    other = source_scope._AttemptIndex(
        other_attempt,
        base.by_id,
        base.units,
    )
    monkeypatch.setattr(
        source_scope,
        "_attempt_indices",
        lambda _request: (base, other),
    )

    owners = source_scope._rich_inline_owners(request, synthetic_genesis)

    assert any(
        owner.revision_id == base.attempt.revision_id
        and owner.section_eid == "sec_1"
        for owner in owners
    )
    assert not any(
        owner.revision_id == other_revision and owner.section_eid == "sec_1"
        for owner in owners
    )




def test_source_scope_atom_lookup_keeps_revision_owner_and_heading_roots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.enactment_genesis.fragment_programme_claims as fpc

    request = _request(
        "2022/368",
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )
    owner = source_scope._SourceScopeOwner(
        revision_id="revision-a",
        section_eid="sec-synthetic",
        section_occurrence_id="occ-synthetic",
        family_id="family-synthetic",
        spans=(
            SourceTextSpan(
                span_id="host-span",
                role=SourceSpanRole.HOST_TEXT,
                order=0,
                text="host-a",
                char_start=0,
                char_end=6,
                paragraph_occurrence_id="paragraph",
                syntax_unit_id="unit-host",
                inline_occurrence_id=None,
            ),
        ),
        owner_kind="rich_section",
        owner_root="owner-root-a",
        heading_unit_id="unit-heading",
    )
    atoms = tuple(
        CoverageAtom(
            atom_id=f"{revision}:{unit}",
            revision_id=revision,
            unit_id=unit,
            channel=CoverageChannel.ELEMENT_TEXT,
            section_eid="sec-synthetic",
            text_digest="digest",
            text_length=len(text),
            atom_root=f"atom-root-{revision}-{unit}",
        )
        for revision in ("revision-a", "revision-b")
        for unit, text in (("unit-host", "host-a"), ("unit-heading", "heading-a"))
    )
    text_by_atom_id = {
        atom.atom_id: (
            "host-a" if atom.unit_id == "unit-host" else "heading-a"
        )
        for atom in atoms
    }

    def fake_reconstruct(
        _request: FinlandEnactmentGenesisRequest,
    ) -> tuple[CoverageAtom, ...]:
        return atoms

    def fake_atom_text(
        _request: FinlandEnactmentGenesisRequest,
        atom: CoverageAtom,
    ) -> str:
        return text_by_atom_id[atom.atom_id]

    monkeypatch.setattr(fpc, "reconstruct_coverage_atoms", fake_reconstruct)
    monkeypatch.setattr(fpc, "_atom_text", fake_atom_text)

    bindings = source_scope._build_evidence(request, (owner,))

    assert len(bindings) == 2
    assert {binding.revision_id for binding in bindings} == {"revision-a"}
    assert {binding.owner_root for binding in bindings} == {"owner-root-a"}
    assert {binding.text for binding in bindings} == {"host-a", "heading-a"}
    assert all(binding.atom_id.startswith("revision-a:") for binding in bindings)
