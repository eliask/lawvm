"""Guard-liveness for the 2026-10-30 substrate and corpus-XML interaction fixes.

Synthetic packs and projections drive the production checker entry points.
They are not a corpus proof.
"""

from collections.abc import Mapping
from dataclasses import replace

import lawvm.core.xml_parse as xml_parse
from lawvm.core.cnf_checker import (
    CNFExpectedUniverse,
    CNFIndependentCheckCode,
    CNFIndependentCheckStatus,
    check_cnf_projection_against_expected,
)
from lawvm.core.cnf_foundation import (
    CNF_SCHEMA,
    CNFAccount,
    CNFDisposition,
    CNFIntrinsicIdentity,
    CNFProfile,
    CNFProjection,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    CNFStatus,
    _DOMAIN_CNF,
    _DOMAIN_COVERAGE,
    _DOMAIN_INPUT_POPULATION,
    _DOMAIN_OUTPUT_POPULATION,
    _DOMAIN_RESIDUAL,
    _DOMAIN_WITNESS,
    _population_root,
    check_cnf_projection,
    project_selected_state,
)
from lawvm.core.xml_parse import parse_corpus_xml, parse_recovering_lovdata_markup
from lawvm.substrate.canonical_json import JsonValue, wrap_row
from lawvm.substrate.checker import (
    CheckLevel,
    CheckMode,
    IntegrityVerdict,
    Pack,
    PackLayerData,
    ViolationCode,
    assemble_manifest_roots,
    check_pack,
)
from lawvm.substrate.manifest import PackLayer, PackManifest, PackProvenance
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.substrate.source import InitialStateEvent, SourceRecord
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckCode,
    SourceAccountCheckInput,
    SourceAccountCheckStatus,
    SourceAccountExpectedUniverse,
    check_source_account,
)
from lawvm.substrate.source_history import SourceAccount


def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _layer(kind: str, objects: list[Mapping[str, JsonValue]]) -> PackLayerData:
    rows = tuple(wrap_row(obj) for obj in objects)
    hashes = [str(row["object_hash"]) for row in rows]
    root = set_root(kind, hashes)
    return PackLayerData(kind=kind, domain=kind, root_fn="SetRoot", root=root, rows=rows)


def _genesis(source_ref: str) -> dict[str, JsonValue]:
    return InitialStateEvent(
        work_id="work:fixture",
        genesis_kind="original_enactment",
        effective_date="2020-01-01",
        prior_history_status="none",
        source_refs=(source_ref,),
    ).to_canonical_dict()


def _pack(
    objects: list[Mapping[str, JsonValue]],
    roots: Mapping[str, str],
    *,
    known_schemas: frozenset[str] = frozenset(),
    certificate_body: Mapping[str, JsonValue] | None = None,
    source_refs: tuple[str, ...] = (),
) -> Pack:
    layer = _layer("base", objects)
    descriptor = PackLayer(
        kind="base",
        path="base/base.jsonl",
        row_schema="lawvm.mixed",
        codec="identity",
        dict_id="",
        uncompressed_sha256="sha256:aa",
        storage_sha256="sha256:aa",
        root=layer.root,
        root_fn=layer.root_fn,
        row_count=len(layer.rows),
    )
    manifest = PackManifest(
        pack_kind="work_pack",
        work_ids=("fi:act:fixture",),
        corpus_version="corpus:2026-10-30",
        identity_encoding="lawvm.canonical_json.v1",
        storage_codec="identity",
        dict_id="",
        profiles=("lawvm.canon.semantic_text.v1",),
        selection_profiles=("lawvm.selection.governing_text.v1",),
        schemas={"lawvm.initial_state_event.v1": "sha256:schema"},
        layers=(descriptor,),
        roots=dict(roots),
        required_layers_for_browse=("base",),
        required_layers_for_audit=("base",),
        optional_layers=("surface",),
        provenance=PackProvenance(
            lawvm_git_commit="abc123",
            engine_version="lawvm-0.1",
            source_policy_id="keeper_latest_semantic",
            checkable_source_bundle_policy="archival_exact",
            created_at="2026-10-30T00:00:00Z",
            dirty_tree=False,
        ),
    )
    return Pack(
        manifest=manifest,
        layers={"base": layer},
        source_refs=source_refs,
        recompute_manifest_roots=True,
        certificate_body=certificate_body,
        known_schemas=known_schemas,
    )


def _honest_roots(source_ref: str) -> dict[str, str]:
    return assemble_manifest_roots(
        content_leaf_hashes=[],
        node_version_hashes=[],
        selection_profile_hashes=[],
        selection_universe_hashes=[],
        scope_predicate_hashes=[],
        applicability_fact_hashes=[],
        candidate_set_hashes=[],
        selection_row_hashes=[],
        trace_hashes=[],
        source_refs=(source_ref,),
    )


def _check(pack: Pack):
    return check_pack(pack, mode=CheckMode.BROWSE, level=CheckLevel.L0)


def test_substituted_source_bundle_root_is_not_valid() -> None:
    source_ref = "farchive:fi:work:fixture"
    genesis = _genesis(source_ref)
    honest = _honest_roots(source_ref)
    # The loader harvests source_refs only from content-leaf locators, so the
    # pack tuple stays empty. The checker must still read the genesis ref.
    clean = _check(_pack([genesis], honest))
    assert clean.integrity is IntegrityVerdict.VALID, [
        (item.code, item.subject, item.detail) for item in clean.violations
    ]

    forged = dict(honest)
    forged["source_bundle_root"] = "sha256:" + "ab" * 32
    verdict = _check(_pack([genesis], forged))
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT and item.subject == "source_bundle_root"
        for item in verdict.violations
    )


def test_missing_required_manifest_root_is_not_valid() -> None:
    source_ref = "farchive:fi:work:fixture"
    roots = _honest_roots(source_ref)
    del roots["materialization_root"]
    verdict = _check(_pack([_genesis(source_ref)], roots))
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT
        and item.subject == "materialization_root"
        for item in verdict.violations
    )


def test_non_string_certificate_root_is_not_valid() -> None:
    source_ref = "farchive:fi:work:fixture"
    roots = _honest_roots(source_ref)
    honest_cert = {
        "materialization_root": roots["materialization_root"],
        "selection_index_root": roots["selection_index_root"],
        "certificate_root": roots["certificate_root"],
    }
    clean = _check(_pack([_genesis(source_ref)], roots, certificate_body=honest_cert))
    assert clean.integrity is IntegrityVerdict.VALID, [
        (item.code, item.subject, item.detail) for item in clean.violations
    ]

    for body in (
        {},
        {"materialization_root": 1, "selection_index_root": roots["selection_index_root"]},
        {
            "materialization_root": roots["materialization_root"],
            "selection_index_root": roots["selection_index_root"],
        },
    ):
        verdict = _check(_pack([_genesis(source_ref)], roots, certificate_body=body))
        assert verdict.integrity is not IntegrityVerdict.VALID
        assert any(
            item.code is ViolationCode.INVALID_MANIFEST_ROOT and item.layer == "cert"
            for item in verdict.violations
        )


def test_non_string_required_schema_is_not_skipped() -> None:
    source_ref = "farchive:fi:work:fixture"
    genesis = _genesis(source_ref)
    known = frozenset({"lawvm.initial_state_event.v1", "lawvm.content_leaf.v1"})
    clean = _check(_pack([genesis], _honest_roots(source_ref), known_schemas=known))
    assert clean.integrity is IntegrityVerdict.VALID

    for bad in (
        {"text": "no schema"},
        {"schema": None, "text": "null schema"},
        {"schema": 1, "text": "numeric schema"},
    ):
        verdict = _check(
            _pack([genesis, bad], _honest_roots(source_ref), known_schemas=known)
        )
        assert verdict.integrity is IntegrityVerdict.UNSUPPORTED_SCHEMA
        assert any(
            item.code is ViolationCode.UNSUPPORTED_SCHEMA
            and item.subject == "<non-string-schema>"
            for item in verdict.violations
        )

    unknown = _check(
        _pack(
            [genesis, {"schema": "lawvm.not-a-known-schema.v1", "text": "x"}],
            _honest_roots(source_ref),
            known_schemas=known,
        )
    )
    assert unknown.integrity is IntegrityVerdict.UNSUPPORTED_SCHEMA
    assert any(item.subject == "lawvm.not-a-known-schema.v1" for item in unknown.violations)


def _selected_projection():
    profile = CNFProfile.conservative()
    context = CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="synthetic",
        work_id="zz:work",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="main",
        selected_source_id="source:1",
        history_head=_root("history"),
        source_account_head=_root("source-account"),
        transition_account_head=_root("transition-account"),
    )
    selected = CNFSelectedState(
        context=context,
        context_root=context.context_root(),
        profile_id=profile.profile_id,
        profile_root=profile.profile_root(),
        legal_state_root=_root("legal-state"),
        units=(
            CNFStateUnit.build(
                identity=CNFIntrinsicIdentity("entity:one", "inc:one"),
                kind="section",
                label="1",
                order_key="1",
                text_payload="typed state",
            ),
        ),
    )
    return project_selected_state(selected, profile), selected, profile


def _expected(projection: CNFProjection) -> CNFExpectedUniverse:
    body = {
        "schema": "lawvm.cnf.independent_expected_universe.v1",
        "context_root": projection.context_root,
        "profile_root": projection.profile_root,
        "selected_state_root": projection.selected_state_root,
        "status": projection.status,
        "input_unit_hashes": [item.input_unit_hash for item in projection.dispositions],
        "disposition_hashes": [item.disposition_hash() for item in projection.dispositions],
        "output_unit_hashes": [item.output_unit_hash() for item in projection.projected_units],
        "witness_ids": [item.witness_id() for item in projection.witnesses],
        "residual_ids": [item.residual_id for item in projection.residuals],
        "account_root": projection.account_root,
        "cnf_root": projection.cnf_root(),
    }
    return CNFExpectedUniverse(
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        selected_state_root=projection.selected_state_root,
        status=projection.status,
        input_unit_hashes=tuple(body["input_unit_hashes"]),
        disposition_hashes=tuple(body["disposition_hashes"]),
        output_unit_hashes=tuple(body["output_unit_hashes"]),
        witness_ids=tuple(body["witness_ids"]),
        residual_ids=tuple(body["residual_ids"]),
        account_root=projection.account_root,
        cnf_root=projection.cnf_root(),
        expected_universe_root=leaf_hash("lawvm.cnf.independent_expected_universe.v1", body),
    )


def _complete_with_blocked(
    *, positive_root: bool
) -> tuple[CNFProjection, CNFSelectedState, CNFProfile]:
    projection, selected, profile = _selected_projection()
    assert projection.status == CNFStatus.COMPLETE.value
    assert projection.cnf_root() is not None
    blocked = replace(
        projection.dispositions[0],
        disposition=CNFDisposition.BLOCKED.value,
        residual_ids=(),
        witness_ids=(),
        output_identity_key=None,
    )
    dispositions = (blocked,)
    projected_units = ()
    residuals = ()
    output_population_root = _population_root(
        _DOMAIN_OUTPUT_POPULATION, (unit.output_unit_hash() for unit in projected_units)
    )
    cnf_root = None
    if positive_root:
        cnf_root = leaf_hash(
            _DOMAIN_CNF,
            {
                "schema": f"{CNF_SCHEMA}.projection",
                "context_root": projection.context_root,
                "profile_root": projection.profile_root,
                "output_population_root": output_population_root,
            },
        )
    account = CNFAccount(
        status=CNFStatus.COMPLETE.value,
        selected_state_root=projection.selected_state_root,
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        input_population_root=_population_root(
            _DOMAIN_INPUT_POPULATION, (item.input_unit_hash for item in dispositions)
        ),
        output_population_root=output_population_root,
        coverage_root=_population_root(
            _DOMAIN_COVERAGE, (item.disposition_hash() for item in dispositions)
        ),
        witness_root=_population_root(_DOMAIN_WITNESS, ()),
        residual_root=_population_root(_DOMAIN_RESIDUAL, ()),
        cnf_root=cnf_root,
        strict=projection.strict,
    )
    forged = replace(
        projection,
        status=CNFStatus.COMPLETE.value,
        projected_units=projected_units,
        dispositions=dispositions,
        witnesses=(),
        residuals=residuals,
        account=account,
    )
    return forged, selected, profile


def test_complete_blocked_disposition_is_not_a_clean_cnf_projection() -> None:
    code = "CNF.COMPLETE_WITH_BLOCKED_DISPOSITION"
    for positive_root in (False, True):
        forged, selected, profile = _complete_with_blocked(positive_root=positive_root)
        assert forged.residuals == ()
        assert forged.dispositions[0].disposition == CNFDisposition.BLOCKED.value
        assert forged.status == CNFStatus.COMPLETE.value
        in_process = check_cnf_projection(forged, selected, profile)
        independent = check_cnf_projection_against_expected(forged, _expected(forged))
        assert code in {item.code for item in in_process.issues}
        assert independent.has_code(CNFIndependentCheckCode.COMPLETE_WITH_BLOCKED_DISPOSITION)
        assert in_process.valid() is False
        assert independent.valid() is False
        assert independent.status is not CNFIndependentCheckStatus.VERIFIED
        assert in_process.status != "valid"
        if not positive_root:
            assert forged.cnf_root() is None

    projection, selected, profile = _selected_projection()
    clean = check_cnf_projection(projection, selected, profile)
    agreed = check_cnf_projection_against_expected(projection, _expected(projection))
    assert clean.valid() is True
    assert agreed.status is CNFIndependentCheckStatus.VERIFIED
    assert "CNF.COMPLETE_WITH_BLOCKED_DISPOSITION" not in {item.code for item in clean.issues}


def test_empty_source_account_is_not_verified() -> None:
    expected = SourceAccountExpectedUniverse(
        source_record_ids=(),
        manifestation_ids=(),
        coordinate_ids=(),
        revision_ids=(),
        delta_account_ids=(),
        correction_event_ids=(),
        events=(),
    )
    result = check_source_account(SourceAccountCheckInput(SourceAccount(), expected))
    assert result.status is SourceAccountCheckStatus.UNCHECKABLE
    assert result.has_code(SourceAccountCheckCode.EMPTY_POPULATION)
    assert result.valid() is False

    record = SourceRecord("fi", "checker", "official_pdf", "fixture")
    account = SourceAccount(records=(record,))
    populated = SourceAccountExpectedUniverse(
        source_record_ids=(record.source_record_id(),),
        manifestation_ids=(),
        coordinate_ids=(),
        revision_ids=(),
        delta_account_ids=(),
        correction_event_ids=(),
        events=(),
    )
    checked = check_source_account(SourceAccountCheckInput(account, populated))
    assert checked.status is SourceAccountCheckStatus.VERIFIED
    assert checked.valid() is True


def test_corpus_xml_parsers_are_not_shared_across_calls(monkeypatch) -> None:
    created: list[object] = []
    real_xml = xml_parse.etree.XMLParser
    real_html = xml_parse.etree.HTMLParser

    def xml_factory(**kwargs):
        parser = real_xml(**kwargs)
        created.append(parser)
        return parser

    def html_factory(**kwargs):
        parser = real_html(**kwargs)
        created.append(parser)
        return parser

    monkeypatch.setattr(xml_parse.etree, "XMLParser", xml_factory)
    monkeypatch.setattr(xml_parse.etree, "HTMLParser", html_factory)

    first = parse_corpus_xml(b"<a>one</a>")
    second = parse_corpus_xml(b"<b>two</b>")
    recovered = parse_corpus_xml(b"<c>three</c>", recover=True)
    markup = parse_recovering_lovdata_markup(b"not markup at all")

    assert first.tag == "a" and first.text == "one"
    assert second.tag == "b" and second.text == "two"
    assert recovered.tag == "c" and recovered.text == "three"
    assert markup.root.tag == "html"
    # Two strict XML parses, one recovering XML parse, then Lovdata's
    # recovering XML attempt plus its HTML fallback. None share a parser.
    assert len(created) == 5
    assert len(set(map(id, created))) == 5
