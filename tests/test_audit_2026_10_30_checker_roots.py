"""Manifest-root and optional-schema outcomes for the pack checker.

Synthetic packs drive ``check_pack``. They are not a corpus proof. Integrity
failures here are byte commitments, not certification.
"""

from collections.abc import Mapping

import pytest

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
from lawvm.substrate.selection_certification_rc import (
    SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
    build_selection_candidate_universe_root_rc0,
)
from lawvm.substrate.source import InitialStateEvent

_CLEAN = {
    IntegrityVerdict.VALID,
    IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS,
}
_KNOWN = frozenset(
    {
        "lawvm.initial_state_event.v1",
        "lawvm.content_leaf.v1",
        "lawvm.overlay.known.v1",
    }
)


def _layer(kind: str, objects: list[Mapping[str, JsonValue]]) -> PackLayerData:
    rows = tuple(wrap_row(obj) for obj in objects)
    hashes = [str(row["object_hash"]) for row in rows]
    return PackLayerData(
        kind=kind,
        domain=kind,
        root_fn="SetRoot",
        root=set_root(kind, hashes),
        rows=rows,
    )


def _descriptor(layer: PackLayerData) -> PackLayer:
    return PackLayer(
        kind=layer.kind,
        path=f"{layer.kind}/{layer.kind}.jsonl",
        row_schema="lawvm.mixed",
        codec="identity",
        dict_id="",
        uncompressed_sha256="sha256:aa",
        storage_sha256="sha256:aa",
        root=layer.root,
        root_fn=layer.root_fn,
        row_count=len(layer.rows),
    )


def _genesis(source_ref: str) -> dict[str, JsonValue]:
    return InitialStateEvent(
        work_id="work:fixture",
        genesis_kind="original_enactment",
        effective_date="2020-01-01",
        prior_history_status="none",
        source_refs=(source_ref,),
    ).to_canonical_dict()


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


def _pack(
    layers: dict[str, PackLayerData],
    roots: Mapping[str, str],
    *,
    optional_layers: tuple[str, ...] = ("surface",),
    required_layers: tuple[str, ...] = ("base",),
) -> Pack:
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
        layers=tuple(_descriptor(layer) for layer in layers.values()),
        roots=dict(roots),
        required_layers_for_browse=required_layers,
        required_layers_for_audit=required_layers,
        optional_layers=optional_layers,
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
        layers=layers,
        recompute_manifest_roots=True,
        known_schemas=_KNOWN,
    )


def _check(pack: Pack):
    return check_pack(pack, mode=CheckMode.BROWSE, level=CheckLevel.L0)


def _base_pack(roots: Mapping[str, str]) -> Pack:
    source_ref = "farchive:fi:work:fixture"
    return _pack({"base": _layer("base", [_genesis(source_ref)])}, roots)


def _source() -> tuple[str, dict[str, str]]:
    source_ref = "farchive:fi:work:fixture"
    return source_ref, _honest_roots(source_ref)


@pytest.mark.parametrize(
    "root_name",
    (
        "materialization_root",
        "selection_index_root",
        "certificate_root",
        "source_bundle_root",
    ),
)
def test_removed_required_manifest_root_is_not_clean(root_name: str) -> None:
    _source_ref, roots = _source()
    del roots[root_name]
    verdict = _check(_base_pack(roots))
    assert verdict.integrity not in _CLEAN
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT and item.subject == root_name
        for item in verdict.violations
    )


def test_changed_candidate_universe_root_is_not_clean() -> None:
    _source_ref, roots = _source()
    roots[SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0] = "sha256:" + "ab" * 32
    verdict = _check(_base_pack(roots))
    assert verdict.integrity not in _CLEAN
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT
        and item.subject == SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0
        for item in verdict.violations
    )
    assert verdict.certification.value != "VALID_CLEAN"


def test_changed_residual_fact_root_is_not_clean() -> None:
    _source_ref, roots = _source()
    roots["residual_fact_root_rc0"] = "sha256:" + "cd" * 32
    verdict = _check(_base_pack(roots))
    assert verdict.integrity not in _CLEAN
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT
        and item.subject == "residual_fact_root_rc0"
        for item in verdict.violations
    )


def test_unknown_manifest_root_is_rejected() -> None:
    _source_ref, roots = _source()
    roots["not_a_profile_root"] = leaf_hash("not_a_profile_root", "x")
    verdict = _check(_base_pack(roots))
    assert verdict.integrity not in _CLEAN
    assert any(
        item.code is ViolationCode.INVALID_MANIFEST_ROOT
        and item.subject == "not_a_profile_root"
        for item in verdict.violations
    )


def test_known_optional_roots_are_not_a_hard_failure() -> None:
    """Roots the checker already recomputes stay valid when they match.

    A match is not a certification claim.
    """

    _source_ref, roots = _source()
    roots[SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0] = (
        build_selection_candidate_universe_root_rc0(())
    )
    roots["residual_fact_root_rc0"] = set_root("residual_fact_root_rc0", [])
    verdict = _check(_base_pack(roots))
    assert verdict.integrity is IntegrityVerdict.VALID, [
        (item.code, item.subject, item.detail) for item in verdict.violations
    ]
    assert verdict.certification.value == "NOT_COMPUTED"
    assert not verdict.has_code(ViolationCode.INVALID_MANIFEST_ROOT)


@pytest.mark.parametrize(
    "body",
    (
        {"text": "schema absent"},
        {"schema": None, "text": "null schema"},
        {"schema": 1, "text": "numeric schema"},
    ),
)
def test_malformed_optional_schema_is_not_clean(body: dict[str, JsonValue]) -> None:
    source_ref, roots = _source()
    pack = _pack(
        {
            "base": _layer("base", [_genesis(source_ref)]),
            "surface": _layer("surface", [body]),
        },
        roots,
    )
    verdict = _check(pack)
    assert verdict.integrity is IntegrityVerdict.UNSUPPORTED_SCHEMA
    assert verdict.integrity not in _CLEAN
    assert any(
        item.code is ViolationCode.UNSUPPORTED_SCHEMA
        and item.subject == "<non-string-schema>"
        and item.layer == "surface"
        for item in verdict.violations
    )


def test_unknown_optional_string_schema_is_visible_but_not_a_hard_failure() -> None:
    source_ref, roots = _source()
    pack = _pack(
        {
            "base": _layer("base", [_genesis(source_ref)]),
            "surface": _layer(
                "surface",
                [{"schema": "lawvm.overlay.v1", "text": "optional extension"}],
            ),
        },
        roots,
    )
    verdict = _check(pack)
    assert verdict.integrity is IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert "surface" in verdict.unsupported_layers
    assert not verdict.has_code(ViolationCode.UNSUPPORTED_SCHEMA)


def test_known_schema_on_optional_layer_is_not_a_hard_failure() -> None:
    source_ref, roots = _source()
    pack = _pack(
        {
            "base": _layer("base", [_genesis(source_ref)]),
            "surface": _layer(
                "surface",
                [{"schema": "lawvm.overlay.known.v1", "text": "checker already allows this"}],
            ),
        },
        roots,
    )
    verdict = _check(pack)
    assert verdict.integrity is IntegrityVerdict.VALID, [
        (item.code, item.subject, item.detail) for item in verdict.violations
    ]
    assert verdict.unsupported_layers == ()


@pytest.mark.parametrize(
    "body",
    (
        {"text": "schema absent"},
        {"schema": None, "text": "null schema"},
        {"schema": 1, "text": "numeric schema"},
        {"schema": "lawvm.not-a-known-schema.v1", "text": "unknown string"},
    ),
)
def test_required_layer_schema_failures_stay_non_clean(body: dict[str, JsonValue]) -> None:
    source_ref, roots = _source()
    verdict = _check(_pack({"base": _layer("base", [_genesis(source_ref), body])}, roots))
    assert verdict.integrity is IntegrityVerdict.UNSUPPORTED_SCHEMA
    assert verdict.integrity not in _CLEAN
    assert verdict.has_code(ViolationCode.UNSUPPORTED_SCHEMA)
