"""Heading-optional plain-section profile for original provisions."""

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
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
    FragmentProgrammeClaimOutcome,
    _source_bytes_from_request,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    check_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.interpretation_check import (
    check_plain_direct_section_content,
)
from lawvm.finland.enactment_genesis.request import (
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    make_enactment_genesis_request,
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
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
)


def _request(work: str, profile_id: str):
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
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


def test_2021_186_and_2022_368_close_on_the_plain_section_source_scope() -> None:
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
            assert result.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
            assert [section.section_eid for section in result.sections] == section_eids
            assert composition.fpcp is not None
            assert (
                composition.fpcp.profile_id
                == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
            )
            assert composition.fpcp.account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
            assert composition.fpcp.profile_id != (
                "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v5"
            )
    finally:
        store.close()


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
