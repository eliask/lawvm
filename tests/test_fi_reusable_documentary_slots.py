"""Reusable documentary slots: printed identity and signing issuance."""

from dataclasses import replace
from datetime import date

import pytest

from lawvm.finland.corpus import get_corpus
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.enactment_genesis import furniture_source_construction as furniture
from lawvm.finland.enactment_genesis import original_source_scope as scope
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis.furniture_source_construction import (
    DocumentaryCheckResult,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    CoverageChannel,
    check_documentary_evidence_in_units,
    propose_documentary_evidence_in_units,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.reusable_documentary_slots import (
    ReusableDocumentIdentityEvidence,
    ReusableSigningIssuanceEvidence,
    check_reusable_documentary_evidence_in_units,
    propose_reusable_documentary_evidence_in_units,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.original_enactment_source_completeness.requirement import (
    original_enactment_requirements_for_work,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverseMember,
    observed_original_enactment_universe,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.compiler_source_selection.universe import (
    reviewed_farchive_revision_id,
)


def _units(work_id: str):
    raw = get_corpus().read_source(work_id)
    if raw is None:
        pytest.skip(f"{work_id} is not in this archive")
    admission = admit_finland_frozen_source_syntax(raw)
    assert admission.syntax is not None, admission.diagnostic
    return index_syntax_units(admission.syntax)


def _unit(units, local_name: str, *, text_prefix: str | None = None):
    candidates = [
        unit
        for unit in units.values()
        if unit.local_name == local_name
        and (
            text_prefix is None
            or (unit.text is not None and unit.text.startswith(text_prefix))
        )
    ]
    assert len(candidates) == 1, (local_name, text_prefix, candidates)
    return candidates[0]


def _synthetic(
    unit_id: str,
    local_name: str,
    *,
    text: str | None = None,
    children=(),
    attributes=(),
    namespace_uri: str = AKN_NS,
) -> FinlandFrozenSyntaxUnit:
    return FinlandFrozenSyntaxUnit(
        unit_id=unit_id,
        kind=FrozenSyntaxUnitKind.ELEMENT,
        namespace_uri=namespace_uri,
        local_name=local_name,
        attributes=attributes,
        text=text,
        tail=None,
        children=tuple(children),
        source_path="",
        document_order_index=0,
    )


def _index(root: FinlandFrozenSyntaxUnit):
    units: dict[str, FinlandFrozenSyntaxUnit] = {}

    def walk(unit: FinlandFrozenSyntaxUnit) -> None:
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(root)
    return units


def test_reusable_identity_and_signing_slots_on_2022_368() -> None:
    units = _units("2022/368")
    year = _unit(units, "documentYear")
    signing = _unit(units, "p", text_prefix="Helsingissä")

    identity = propose_reusable_documentary_evidence_in_units(
        units,
        unit_id=year.unit_id,
        section_eid=None,
        channel=CoverageChannel.ELEMENT_TEXT,
        text=year.text or "",
        work_id="2022/368",
    )
    assert identity == ReusableDocumentIdentityEvidence(
        year="2022",
        number="368/2022",
        title="Puolustusministeriön asetus varusrahasta",
    )
    assert identity.rule_id == "fi.documentary.document_identity.v1"
    assert (
        check_reusable_documentary_evidence_in_units(
            units,
            identity,
            unit_id=year.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text=year.text or "",
            work_id="2022/368",
        )
        is True
    )

    issuance = propose_reusable_documentary_evidence_in_units(
        units,
        unit_id=signing.unit_id,
        section_eid=None,
        channel=CoverageChannel.ELEMENT_TEXT,
        text=signing.text or "",
        work_id="2022/368",
    )
    assert issuance == ReusableSigningIssuanceEvidence(
        place="Helsingissä",
        issued_on=date(2022, 5, 23),
    )
    assert issuance.rule_id == "fi.documentary.signing_issuance.v1"
    assert (
        check_reusable_documentary_evidence_in_units(
            units,
            issuance,
            unit_id=signing.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text=signing.text or "",
            work_id="2022/368",
        )
        is True
    )


def test_reusable_signing_rejects_prefixes_and_suffixes() -> None:
    units = _units("2022/368")
    signing = _unit(units, "p", text_prefix="Helsingissä")
    for text in (
        " Helsingissä 23.5.2022",
        "\nHelsingissä 23.5.2022",
        "\tHelsingissä 23.5.2022",
        "suffixHelsingissä 23.5.2022",
        "Helsingissä 23.5.2022 suffix",
        "Helsingissä 23.5.2022 ",
    ):
        mutated = dict(units)
        mutated[signing.unit_id] = replace(signing, text=text)
        assert (
            propose_reusable_documentary_evidence_in_units(
                mutated,
                unit_id=signing.unit_id,
                section_eid=None,
                channel=CoverageChannel.ELEMENT_TEXT,
                text=text,
                work_id="2022/368",
            )
            is None
        ), text


def test_reusable_identity_requires_the_printed_work_number() -> None:
    units = _units("2022/368")
    year = _unit(units, "documentYear")
    assert (
        propose_reusable_documentary_evidence_in_units(
            units,
            unit_id=year.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text=year.text or "",
            work_id="2022/369",
        )
        is None
    )
    assert (
        check_reusable_documentary_evidence_in_units(
            units,
            ReusableDocumentIdentityEvidence(
                year="2023",
                number="368/2023",
                title="Puolustusministeriön asetus varusrahasta",
            ),
            unit_id=year.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text=year.text or "",
            work_id="2022/368",
        )
        is False
    )


def test_exact_2023_127_furniture_path_is_unchanged() -> None:
    units = _units("2023/127")
    year = _unit(units, "documentYear")
    value = propose_documentary_evidence_in_units(
        units,
        unit_id=year.unit_id,
        section_eid=None,
        channel=CoverageChannel.ELEMENT_TEXT,
        text=year.text or "",
        work_id="2023/127",
        revision_id=furniture.ORIGINAL_REVISION_ID,
    )
    assert type(value) is furniture.DocumentIdentityEvidence
    assert (
        check_documentary_evidence_in_units(
            units,
            value,
            unit_id=year.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text=year.text or "",
            work_id="2023/127",
            revision_id=furniture.ORIGINAL_REVISION_ID,
        )
        is DocumentaryCheckResult.MATCHES
    )


def test_2022_368_scope_classifies_the_two_documentary_rows_only() -> None:
    work = "2022/368"
    store = get_corpus_store(readonly=True)
    assert type(store) is TransparentCorpusStore
    try:
        capture = store.capture_original_source_population(work)
        main = store.read_source(work)
        assert main is not None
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
        composition = captures[0]
        request = scope.OriginalSourceScopeRequest(
            composition.request,
            capture,
        )
        value = scope.produce_original_source_scope(request, composition)
    finally:
        store.close()

    reusable = tuple(
        row
        for row in value.source_dispositions
        if type(row.construction_ref) in (
            ReusableDocumentIdentityEvidence,
            ReusableSigningIssuanceEvidence,
        )
    )
    assert len(reusable) == 2
    assert {type(row.construction_ref) for row in reusable} == {
        ReusableDocumentIdentityEvidence,
        ReusableSigningIssuanceEvidence,
    }
    assert all(
        row.terminal is scope.OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
        for row in reusable
    )
    assert (
        scope.OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED
        in value.blockers
    )
    assert (
        scope.OriginalSourceScopeBlocker.SOURCE_MEMBER_UNSUPPORTED
        in value.blockers
    )


def test_identity_number_must_belong_to_the_same_act() -> None:
    year = _synthetic("u://0/0/2/2", "documentYear", text="2022", namespace_uri=FINLEX_NS)
    proprietary = _synthetic(
        "u://0/0/2",
        "proprietary",
        children=(year,),
        attributes=(("source", "#organization_fi.finlex"),),
    )
    meta = _synthetic("u://0/0", "meta", children=(proprietary,))
    act_a = _synthetic(
        "u://0",
        "act",
        children=(meta,),
        attributes=(("contains", "originalVersion"),),
    )
    number = _synthetic("u://1/1/0/0", "docNumber", text="368/2022")
    title = _synthetic("u://1/1/0/1", "docTitle", text="Other act title")
    paragraph = _synthetic("u://1/1/0", "p", children=(number, title))
    preface = _synthetic("u://1/1", "preface", children=(paragraph,))
    act_b = _synthetic(
        "u://1",
        "act",
        children=(preface,),
        attributes=(("contains", "originalVersion"),),
    )
    units = _index(
        _synthetic("u:/", "akomaNtoso", children=(act_a, act_b))
    )
    assert (
        propose_reusable_documentary_evidence_in_units(
            units,
            unit_id=year.unit_id,
            section_eid=None,
            channel=CoverageChannel.ELEMENT_TEXT,
            text="2022",
            work_id="2022/368",
        )
        is None
    )


def test_signing_line_outside_the_original_body_is_not_documentary() -> None:
    for container_name in ("attachment", "annex"):
        signing = _synthetic(
            "u://0/0/0/0",
            "p",
            text="Helsingissä 23.5.2022",
        )
        content = _synthetic("u://0/0/0", "content", children=(signing,))
        signatures = _synthetic(
            "u://0/0",
            "hcontainer",
            children=(content,),
            attributes=(("name", "signatures"),),
        )
        container = _synthetic(
            "u://0",
            container_name,
            children=(signatures,),
        )
        act = _synthetic(
            "u:/0",
            "act",
            children=(container,),
            attributes=(("contains", "originalVersion"),),
        )
        units = _index(_synthetic("u:/", "akomaNtoso", children=(act,)))
        assert (
            propose_reusable_documentary_evidence_in_units(
                units,
                unit_id=signing.unit_id,
                section_eid=None,
                channel=CoverageChannel.ELEMENT_TEXT,
                text=signing.text or "",
                work_id="2022/368",
            )
            is None
        ), container_name
