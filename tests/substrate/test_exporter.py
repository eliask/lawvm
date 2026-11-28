"""Unit + e2e tests for the ``pack-work`` exporter (P3).

The unit tests drive the exporter with a SYNTHETIC adapter (a tiny replay bundle
+ a per-date IR tree builder) so they run in milliseconds and never touch the
5.9 GB farchive. They assert the load-bearing invariants:

* the emitted pack passes ``check_pack`` with a clean VALID verdict;
* content leaves are deduped by text-only hash (the 80x win);
* the pack carries NO dense ``active_at`` / ``display_nodes`` keys anywhere
  (map §8 gotcha 3);
* every semantic hash is ``"sha256:"``-prefixed exactly once and ``ensure_ascii``
  is honored (a non-ASCII glyph is escaped in the on-disk bytes).

A marked slow e2e replays a real FI statute end to end.
"""

import json
import dataclasses
from pathlib import Path
from typing import Any, Self

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate import exporter as exporter_mod
from lawvm.substrate.canonical_json import JsonValue, semantic_hash, wrap_row
from lawvm.substrate.certification_rc import (
    SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
    SCHEMA_DISPOSITION_MATRIX_RC0,
    SCHEMA_RESIDUAL_DISPOSITION_RC0,
    SCHEMA_RESIDUAL_HEAD_MAP_RC0,
    SCHEMA_RESIDUAL_UNIVERSE_RC0,
    CertificationTrustAnchorRC0,
    PolicyBindingsRC0,
    ResidualDispositionRC0,
    ResidualEffectRC0,
    ResidualFactRC0,
)
from lawvm.substrate.checker import (
    ROOT_GROUP_SCHEMAS,
    CertificationVerdict,
    CheckMode,
    Checker,
    IntegrityVerdict,
    SourceAvailability,
    TopLineVerdict,
    ViolationCode,
    assemble_manifest_roots,
    check_pack,
)
from lawvm.substrate.exporter import export_work_pack, load_pack_for_check
from lawvm.substrate.roots import leaf_hash, map_root, set_root
from lawvm.substrate.selection import (
    PROFILE_GOVERNING_TEXT,
    ScopePredicate,
    SelectionCellCoordinateRC0,
    SelectionRow,
    applicability_fact_id_from_canonical_dict,
    v0_profiles,
)
from lawvm.substrate.selection_certification_rc import (
    SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0,
    SelectionCandidateUniverseMemberRC0,
    SelectionCandidateUniverseRC0Error,
    SelectionCompletenessTrustAnchorRC0,
    build_selection_candidate_universe_root_rc0,
)
from lawvm.substrate.signature_attestation import (
    AttestationSigner,
    AttestationSubject,
    SCHEMA_SIGNATURE_ATTESTATION,
    SignatureAttestation,
    signature_attestation_root,
)
from lawvm.substrate.totality import TotalityShortfallCode, TotalityVerdict

# --------------------------------------------------------------------------- #
# Synthetic adapter                                                            #
# --------------------------------------------------------------------------- #


class _FakeProfile:
    def canonical_statute_id(self, raw: str) -> str:
        # Accept "1/2000" or "2000/1"; normalize to num/year.
        a, b = raw.split("/")
        if len(a) == 4:  # year/num
            return f"{b}/{a}"
        return raw

    def engine_statute_id(self, canonical: str) -> str:
        num, year = canonical.split("/")
        return f"{year}/{num}"

    def commencement_date(self, _timelines: dict[Any, Any]) -> str:
        return "2000-01-01"


def _fake_bundle() -> Any:
    from lawvm.tools.export_transition_graph import ReplayBundle

    return ReplayBundle(
        statute_id="1/2000",
        engine_id="2000/1",
        title="Testilaki ä ö",  # non-ASCII on purpose
        result=None,
        lo_ops=[],
        timelines={},
        change_dates=["2000-01-01", "2005-01-01", "2010-01-01"],
        replay_findings=[],
        failed_ops=[],
        source_pathologies=[],
    )


def _section(label: str, text: str) -> IRNode:
    # A section whose single covering unit (it has no subsection child) is itself.
    return IRNode(kind=IRNodeKind("section"), label=label, text=text)


def _tree_for_date(_bundle: Any, date: str, _cache: Any) -> IRNode:
    """A tiny statute tree that changes across the three dates.

    section:1 stays constant (its text is reused so its content leaf dedups
    across all three dates). section:2 changes text at 2005. section:3 appears
    only from 2010.
    """
    children = [
        _section("1", "Pysyvä teksti ä"),  # constant -> dedup
    ]
    if date < "2005-01-01":
        children.append(_section("2", "Alkuperäinen kakkospykälä"))
    else:
        children.append(_section("2", "Muutettu kakkospykälä"))
    if date >= "2010-01-01":
        children.append(_section("3", "Uusi kolmospykälä"))
    return IRNode(kind=IRNodeKind("body"), label=None, text="", children=tuple(children))


class _FakeAdapter:
    def __init__(self) -> None:
        self.profile = _FakeProfile()
        self.tree_materializer = _tree_for_date

    def replay_runner(self, _engine_id: str, *, profile: Any) -> Any:
        return _fake_bundle()


@pytest.fixture()
def synthetic_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    adapter = _FakeAdapter()
    monkeypatch.setattr(
        "lawvm.substrate.transition_graph_jurisdictions.transition_graph_adapter_for_jurisdiction",
        lambda _j: adapter,
    )
    out = tmp_path / "pack"
    result = export_work_pack("1/2000", out, jurisdiction="fi", quiet=True)
    assert result.n_change_dates == 3
    return out


# --------------------------------------------------------------------------- #
# Tests                                                                        #
# --------------------------------------------------------------------------- #


def test_synthetic_pack_is_valid(synthetic_pack: Path) -> None:
    pack = load_pack_for_check(synthetic_pack)
    verdict = check_pack(pack, mode=CheckMode.BROWSE)
    assert verdict.integrity is IntegrityVerdict.VALID, [
        v.to_canonical_dict() for v in verdict.violations
    ]
    # The legacy pack has no independent certification proof inputs.
    assert (
        verdict.top_line_verdict().value == "CERTIFICATION_NOT_COMPUTED"
    ), verdict.to_canonical_dict()
    assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_VERIFIED)
    assert not verdict.has_code(ViolationCode.CANDIDATE_PARITY_MISMATCH)
    assert verdict.totality.verdict is TotalityVerdict.NOT_COMPUTED
    certificate = json.loads(
        (synthetic_pack / "cert" / "certificate.json").read_text(encoding="utf-8")
    )["object"]
    assert "certification_status" not in certificate


def test_rc0_candidate_universe_requires_and_matches_external_anchor(
    synthetic_pack: Path,
) -> None:
    loaded = load_pack_for_check(synthetic_pack)
    unanchored = check_pack(loaded, mode=CheckMode.BROWSE)
    assert unanchored.has_code(ViolationCode.CANDIDATE_UNIVERSE_NOT_COMPUTED)
    assert not unanchored.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert unanchored.totality.verdict is TotalityVerdict.NOT_COMPUTED

    anchored = Checker(
        selection_completeness_trust_anchor=_selection_completeness_anchor(
            synthetic_pack
        )
    ).check(loaded)
    assert anchored.integrity is IntegrityVerdict.VALID
    assert anchored.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert anchored.certification is CertificationVerdict.NOT_COMPUTED
    assert anchored.totality.verdict is TotalityVerdict.NOT_COMPUTED
    assert (
        anchored.top_line_verdict()
        is TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    )

    wrong_source = Checker(
        selection_completeness_trust_anchor=dataclasses.replace(
            _selection_completeness_anchor(synthetic_pack),
            expected_source_bundle_root="sha256:wrong-source-scope",
        )
    ).check(loaded)
    assert wrong_source.has_code(ViolationCode.CANDIDATE_UNIVERSE_MISMATCH)
    assert not wrong_source.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert wrong_source.totality.verdict is TotalityVerdict.NOT_COMPUTED


def test_totality_rejects_rerooted_selection_status_as_ownership(
    synthetic_pack: Path,
) -> None:
    """Producer status rewrites cannot produce a positive totality verdict."""

    anchor = _selection_completeness_anchor(synthetic_pack)

    def rewrite_row(row: dict[str, Any]) -> None:
        row["selection_status"] = "absent"
        row["selected_node_version_id"] = None

    _fully_reroot_selection_candidate_mutation(
        synthetic_pack,
        mutate_referring_row=rewrite_row,
    )
    verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(load_pack_for_check(synthetic_pack))

    assert verdict.integrity is IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_MISMATCH)
    assert not verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert verdict.totality.verdict is TotalityVerdict.NOT_COMPUTED
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED


def test_totality_rejects_rerooted_base_address_deletion(
    synthetic_pack: Path,
) -> None:
    """Anchored selection ownership exposes a deleted base address."""

    anchor = _selection_completeness_anchor(synthetic_pack)
    base_rows = _read_layer(synthetic_pack / "base" / "base.jsonl")
    address_rows = [
        row
        for row in base_rows
        if row["object"].get("schema") == "lawvm.address_node.v1"
    ]
    assert len(address_rows) > 1
    deleted_id = address_rows[0]["object"]["struct_node_id"]
    rewritten = [row for row in base_rows if row is not address_rows[0]]
    _reroot_pack_after_base_rewrite(synthetic_pack, rewritten)

    verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(load_pack_for_check(synthetic_pack))

    assert verdict.integrity is IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert verdict.totality.verdict is TotalityVerdict.INCOMPLETE
    shortfall = next(
        item
        for item in verdict.totality.shortfalls
        if item.code is TotalityShortfallCode.OWNED_ADDRESS_NOT_ADDRESSABLE
    )
    assert shortfall.subject == deleted_id
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED


def test_rc0_candidate_universe_root_binds_fact_identity_and_unique_cell() -> None:
    member = SelectionCandidateUniverseMemberRC0(
        cell_id="sha256:cell",
        fact_id="sha256:fact-a",
        node_version_id="node:1",
        rail="permanent",
        effect_interval=("2000-01-01", None),
        scope_predicate_id="sha256:scope",
    )
    original = build_selection_candidate_universe_root_rc0((member,))
    changed_fact = build_selection_candidate_universe_root_rc0(
        (dataclasses.replace(member, fact_id="sha256:fact-b"),)
    )
    assert original != changed_fact
    with pytest.raises(SelectionCandidateUniverseRC0Error, match="duplicate"):
        build_selection_candidate_universe_root_rc0((member, member))


def test_content_leaf_dedup(synthetic_pack: Path) -> None:
    """section:1's constant text must produce ONE content leaf, not three."""
    base_rows = _read_layer(synthetic_pack / "base" / "base.jsonl")
    leaves = [
        r["object"]
        for r in base_rows
        if r["object"].get("schema") == "lawvm.content_leaf.v1"
    ]
    texts = [leaf["text"] for leaf in leaves]
    # The constant "Pysyvä teksti ä" appears exactly once despite three dates.
    assert texts.count("Pysyvä teksti ä") == 1
    # All content-leaf hashes are unique (dedup invariant).
    hashes = [leaf["content_leaf_hash"] for leaf in leaves]
    assert len(hashes) == len(set(hashes))
    # No per-work provenance smuggled onto the shared leaf — the body is pure
    # text identity (design §22.1). source_locators / work_id live on the
    # node_version instead, never here.
    for leaf in leaves:
        assert set(leaf.keys()) == {"schema", "text", "content_leaf_hash"}, leaf


def test_content_leaf_hash_is_independent_text_only_recompute() -> None:
    """content_leaf_hash == sha256 of canonical {schema, text} — principled, not circular."""
    import hashlib

    from lawvm.substrate.canonical_json import canonical_json_bytes, nfc

    known_text = "Pysyvä teksti ä — sama jokaisessa työssä."
    clh, body = exporter_mod._content_leaf_body(known_text)

    expected = (
        "sha256:"
        + hashlib.sha256(
            b"lawvm:content_leaf\x00"
            + canonical_json_bytes(
                {"schema": "lawvm.content_leaf.v1", "text": nfc(known_text)}
            )
        ).hexdigest()
    )
    assert clh == expected
    assert body == {
        "schema": "lawvm.content_leaf.v1",
        "text": nfc(known_text),
        "content_leaf_hash": expected,
    }


def test_content_leaf_dedups_across_two_different_works() -> None:
    """THE dedup property (would FAIL under the source_locators-in-leaf bug).

    Two distinct works carry per-work source spans, but identical leaf TEXT must
    yield the byte-identical content leaf — same ``content_leaf_hash`` AND same
    wrapped-row ``object_hash`` — so a shared store deduplicates it. The fix
    moves ``source_locators`` to the node_version; if they rode on the leaf, the
    two works' leaves would hash differently and this assertion would fail.
    """
    from lawvm.substrate.canonical_json import wrap_row

    shared_text = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2000."
    clh_a, body_a = exporter_mod._content_leaf_body(shared_text)
    clh_b, body_b = exporter_mod._content_leaf_body(shared_text)

    assert clh_a == clh_b
    assert body_a == body_b
    # The wire-level dedup key (object_hash) must also match across works.
    assert wrap_row(body_a)["object_hash"] == wrap_row(body_b)["object_hash"]

    # And the per-occurrence node_version DOES distinguish the two works via its
    # source_locators (provenance is preserved, just relocated off the leaf).
    _, nv_a = exporter_mod._node_version_body(
        "sha256:struct", clh_a, ("2000-01-01", None), "permanent", "genesis:x",
        ["farchive:fi:work:1/2000"],
    )
    _, nv_b = exporter_mod._node_version_body(
        "sha256:struct", clh_b, ("2000-01-01", None), "permanent", "genesis:x",
        ["farchive:fi:work:2/2000"],
    )
    assert nv_a["source_locators"] == ["farchive:fi:work:1/2000"]
    assert nv_b["source_locators"] == ["farchive:fi:work:2/2000"]
    # node_version_id is identity-stable (locators excluded from the id tuple)…
    assert nv_a["node_version_id"] == nv_b["node_version_id"]
    # …but the wrapped object_hash differs (locators ARE a visible body member).
    assert wrap_row(nv_a)["object_hash"] != wrap_row(nv_b)["object_hash"]


def test_no_dense_keys_anywhere(synthetic_pack: Path) -> None:
    """No active_at / display_nodes / per-date duplicated dense escape (gotcha 3)."""
    forbidden = {"active_at", "display_nodes", "active_node", "display_node"}
    for jsonl in synthetic_pack.rglob("*.jsonl"):
        for row in _read_layer(jsonl):
            _assert_no_forbidden_keys(row, forbidden, jsonl)
    manifest = json.loads((synthetic_pack / "manifest.json").read_text())
    _assert_no_forbidden_keys(manifest, forbidden, synthetic_pack / "manifest.json")
    # No SQLite db smuggled in.
    assert not list(synthetic_pack.rglob("*.db"))
    assert not list(synthetic_pack.rglob("*.sqlite"))


def test_hash_prefix_and_ensure_ascii(synthetic_pack: Path) -> None:
    """Every object_hash is single-prefixed; on-disk bytes are ASCII-escaped."""
    for jsonl in synthetic_pack.rglob("*.jsonl"):
        raw = jsonl.read_bytes()
        # ensure_ascii: the non-ASCII ä must be unicode-escaped, never raw UTF-8.
        assert "ä".encode() not in raw, f"raw non-ASCII bytes in {jsonl}"
        for row in _read_layer(jsonl):
            oh = row["object_hash"]
            assert oh.startswith("sha256:"), oh
            assert not oh.startswith("sha256:sha256:"), f"double prefix: {oh}"


def test_universe_keystone_present(synthetic_pack: Path) -> None:
    """The selection universe + at least one selected row exist (omission keystone)."""
    state_rows = _read_layer(synthetic_pack / "state" / "state.jsonl")
    universes = [
        r for r in state_rows if r["object"].get("schema") == "lawvm.selection_universe.v1"
    ]
    rows = [r for r in state_rows if r["object"].get("schema") == "lawvm.selection_row.v1"]
    assert len(universes) == 1
    assert len(rows) >= 1
    # Every selection row carries an explicit selection_key (checker L0.6 contract).
    for r in rows:
        assert isinstance(r["object"].get("selection_key"), str)


@pytest.mark.slow
def test_e2e_real_statute(tmp_path: Path) -> None:
    """End-to-end replay of a real FI statute → pack → VALID (slow; needs farchive)."""
    farchive = resolve_farchive_path("finlex.farchive")[0]
    if not farchive.exists():
        pytest.skip("finlex farchive not reachable")
    out = tmp_path / "pack_real"
    result = export_work_pack("301/2004", out, jurisdiction="fi", quiet=True)
    assert result.n_selection_rows > 0
    pack = load_pack_for_check(out)
    verdict = check_pack(pack, mode=CheckMode.BROWSE)
    assert verdict.integrity in (
        IntegrityVerdict.VALID,
        IntegrityVerdict.VALID_WITH_UNSUPPORTED_LAYERS,
    ), [v.to_canonical_dict() for v in verdict.violations]


# --------------------------------------------------------------------------- #
# FIX-1/FIX-2 hardening fire drills — RE-DERIVED forge adversary.              #
#                                                                              #
# The original drills (test_checker.py) tamper ONE cell WITHOUT re-deriving    #
# the dependent roots — a strawman the layer-root check (L0.3) already caught. #
# These drills re-derive the layer roots the forger MUST rebuild to get past   #
# L0.3, and prove the checker STILL catches them via the roots-of-roots        #
# recompute (FIX-1) and the now-live closure / omission checks (FIX-2). Each   #
# runs through the REAL production lane (on-disk pack → load_pack_for_check →   #
# check_pack), and each is shown to BITE: valid integrity before the bytes are #
# tampered, a typed integrity violation after.                                 #
# --------------------------------------------------------------------------- #


def _write_layer(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(r, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
            for r in rows
        ),
        encoding="utf-8",
    )


def _load_manifest(pack: Path) -> dict[str, Any]:
    return json.loads((pack / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(pack: Path, manifest_row: dict[str, Any]) -> None:
    (pack / "manifest.json").write_text(
        json.dumps(manifest_row, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )


def _rederive_layer_descriptor_root(
    manifest_body: dict[str, Any], kind: str, rows: list[dict[str, Any]]
) -> None:
    """Rebuild ONLY the layer descriptor root (L0.3) — what a forger must do to
    get past the per-layer root check after editing rows. Leaves manifest.roots
    (the roots-of-roots map, FIX-1's target) untouched."""
    hashes = [str(r["object_hash"]) for r in rows]
    for layer in manifest_body["layers"]:
        if layer["kind"] == kind:
            domain = {"base": "base", "state": "state", "trace": "trace", "proof": "proof"}[kind]
            fn = set_root if layer["root_fn"] == "SetRoot" else None
            assert fn is not None, "drill only re-derives SetRoot layers"
            layer["root"] = fn(domain, hashes)
            layer["row_count"] = len(rows)


def _candidate_universe_root_from_state_rows(
    state_rows: list[dict[str, Any]],
) -> str:
    """Hostile-producer rebuild of the declared fact population root."""
    facts = [
        row["object"]
        for row in state_rows
        if row["object"].get("schema") == "lawvm.applicability_fact.v1"
    ]
    candidate_sets = {
        row["object_hash"]: row["object"]
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_candidate_set.v1"
    }
    members: list[SelectionCandidateUniverseMemberRC0] = []
    for wrapped in state_rows:
        row = wrapped["object"]
        if row.get("schema") != "lawvm.selection_row.v1":
            continue
        candidate_set = candidate_sets.get(row.get("candidate_set_hash"))
        if candidate_set is None:
            continue
        matches = [
            fact
            for fact in facts
            if fact["work_id"] == row["work_id"]
            and fact["branch_id"] == row["branch_id"]
            and fact["address_id"] == row["address_id"]
            and fact["scope_predicate_id"] == row["scope_query_id"]
            and fact["effect_interval"] == row["effect_interval"]
            and fact["account_interval"] == row["account_interval"]
        ]
        if len(matches) != 1:
            continue
        fact = matches[0]
        members.append(
            SelectionCandidateUniverseMemberRC0(
                cell_id=str(candidate_set["selection_key"]),
                fact_id=applicability_fact_id_from_canonical_dict(fact),
                node_version_id=str(fact["node_version_id"]),
                rail=str(fact["rail"]),
                effect_interval=(
                    str(fact["effect_interval"][0]),
                    (
                        str(fact["effect_interval"][1])
                        if fact["effect_interval"][1] is not None
                        else None
                    ),
                ),
                scope_predicate_id=str(fact["scope_predicate_id"]),
            )
        )
    return build_selection_candidate_universe_root_rc0(tuple(members))


_SYNTHETIC_CANDIDATE_UNIVERSE_ROOT_RC0 = (
    "sha256:96fa115a524fa42f5459af14e9a188c6cb33a8fa279bc87e6318a149a360b415"
)
_SYNTHETIC_SELECTION_PROFILE_ROOT = (
    "sha256:ee8f60f6aebfec07517ea37c8ff96c6c4a8b9d1c31d2f731b402bb1819de9f55"
)
_SYNTHETIC_SOURCE_BUNDLE_ROOT = (
    "sha256:54f2df0c305718793457b9513402c24251d972cec81d6a92e143990c96dc4c46"
)


def _selection_completeness_anchor(pack: Path) -> SelectionCompletenessTrustAnchorRC0:
    """Load the fixture but anchor it to independently frozen expected roots."""
    loaded = load_pack_for_check(pack)
    state = loaded.layers["state"]
    profile_hashes = [
        str(row["object_hash"])
        for row in state.rows
        if row["object"].get("schema") == "lawvm.selection_profile.v1"
    ]
    observed_profile_root = set_root("selection_profile", profile_hashes)
    assert (
        loaded.manifest.roots[SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0]
        == _SYNTHETIC_CANDIDATE_UNIVERSE_ROOT_RC0
    )
    assert observed_profile_root == _SYNTHETIC_SELECTION_PROFILE_ROOT
    assert (
        loaded.manifest.roots["source_bundle_root"]
        == _SYNTHETIC_SOURCE_BUNDLE_ROOT
    )
    return SelectionCompletenessTrustAnchorRC0(
        expected_universe_root=_SYNTHETIC_CANDIDATE_UNIVERSE_ROOT_RC0,
        expected_selection_profile_root=_SYNTHETIC_SELECTION_PROFILE_ROOT,
        expected_source_bundle_root=_SYNTHETIC_SOURCE_BUNDLE_ROOT,
    )


def _reroot_pack_after_state_rewrite(
    pack: Path, state_rows: list[dict[str, Any]]
) -> None:
    """Rebuild every pack commitment downstream of rewritten state rows."""
    state_path = pack / "state" / "state.jsonl"
    _write_layer(state_path, state_rows)
    manifest_row = _load_manifest(pack)
    manifest_body = manifest_row["object"]
    _rederive_layer_descriptor_root(manifest_body, "state", state_rows)

    loaded = load_pack_for_check(pack)
    grouped: dict[str, list[str]] = {tag: [] for tag in ROOT_GROUP_SCHEMAS}
    schema_to_tag = {schema: tag for tag, schema in ROOT_GROUP_SCHEMAS.items()}
    for layer in loaded.layers.values():
        for row in layer.rows:
            body = row.get("object")
            object_hash = row.get("object_hash")
            if not isinstance(body, dict) or not isinstance(object_hash, str):
                continue
            tag = schema_to_tag.get(body.get("schema"))
            if tag is not None:
                grouped[tag].append(object_hash)
    trace_hashes = [
        str(row["object_hash"])
        for row in loaded.layers["trace"].rows
        if isinstance(row.get("object_hash"), str)
    ]
    roots = assemble_manifest_roots(
        content_leaf_hashes=grouped["content_leaf"],
        node_version_hashes=grouped["node_version"],
        selection_profile_hashes=grouped["selection_profile"],
        selection_universe_hashes=grouped["selection_universe"],
        scope_predicate_hashes=grouped["scope_predicate"],
        applicability_fact_hashes=grouped["applicability_fact"],
        candidate_set_hashes=grouped["candidate_set"],
        selection_row_hashes=grouped["selection_row"],
        trace_hashes=trace_hashes,
        source_refs=loaded.source_refs,
    )
    roots[SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0] = (
        _candidate_universe_root_from_state_rows(state_rows)
    )
    # This helper mutates only state. The loader intentionally lacks enough
    # source bytes to re-derive the original bundle root, so preserve the
    # unchanged source-plane commitment rather than fabricate an empty bundle.
    roots["source_bundle_root"] = manifest_body["roots"]["source_bundle_root"]
    manifest_body["roots"] = roots

    cert_path = pack / "cert" / "certificate.json"
    cert_row = json.loads(cert_path.read_text(encoding="utf-8"))
    cert_body = cert_row["object"]
    cert_body["materialization_root"] = roots["materialization_root"]
    cert_body["selection_index_root"] = roots["selection_index_root"]
    cert_body["certificate_root"] = roots["certificate_root"]
    cert_path.write_text(
        json.dumps(
            wrap_row(cert_body),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )

    rebuilt = exporter_mod._manifest_from_body(manifest_body)
    manifest_body["pack_id"] = rebuilt.pack_id()
    _write_manifest(pack, wrap_row(manifest_body))


def _reroot_pack_after_base_rewrite(
    pack: Path,
    base_rows: list[dict[str, Any]],
) -> None:
    """Rebuild the pack identity after a hostile base-row deletion."""

    _write_layer(pack / "base" / "base.jsonl", base_rows)
    manifest_row = _load_manifest(pack)
    manifest_body = manifest_row["object"]
    _rederive_layer_descriptor_root(manifest_body, "base", base_rows)
    rebuilt = exporter_mod._manifest_from_body(manifest_body)
    manifest_body["pack_id"] = rebuilt.pack_id()
    _write_manifest(pack, wrap_row(manifest_body))


def _fully_reroot_selection_candidate_mutation(
    pack: Path,
    mutate_candidates: Any | None = None,
    *,
    mutate_candidate_set: Any | None = None,
    mutate_referring_row: Any | None = None,
) -> None:
    """Re-root every dependency after a candidate-set rewrite.

    This models the stronger hostile producer: candidate set, referring row,
    declared selection universe, state-layer root, manifest roots, certificate,
    and pack identity all become internally self-consistent. The RC0 parity
    observation must therefore bite on semantics, not stale hashes.
    """
    state_path = pack / "state" / "state.jsonl"
    state_rows = _read_layer(state_path)
    candidate_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_candidate_set.v1"
    ]
    assert len(candidate_rows) >= 2
    target = candidate_rows[0]
    old_candidate_hash = target["object_hash"]
    if mutate_candidates is not None:
        target["object"]["candidates"] = mutate_candidates(
            target["object"]["candidates"],
            candidate_rows[1]["object"]["candidates"],
        )
    if mutate_candidate_set is not None:
        mutate_candidate_set(target["object"])
    target["object_hash"] = semantic_hash(target["object"])

    referring_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_row.v1"
        and row["object"].get("candidate_set_hash") == old_candidate_hash
    ]
    assert len(referring_rows) == 1
    referring = referring_rows[0]
    referring_body = referring["object"]
    referring_body["candidate_set_hash"] = target["object_hash"]
    if mutate_referring_row is not None:
        mutate_referring_row(referring_body)
    identity_body = dict(referring_body)
    identity_body.pop("selection_key")
    referring_body["selection_key"] = leaf_hash("selection_row", identity_body)
    referring["object_hash"] = semantic_hash(referring_body)

    present_selection_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_row.v1"
    ]
    expected = {
        str(row["object"]["selection_key"]): str(row["object_hash"])
        for row in present_selection_rows
    }
    universe_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_universe.v1"
    ]
    assert len(universe_rows) == 1
    universe_rows[0]["object"]["selection_key_root"] = map_root(
        "selection_universe", expected
    )
    universe_rows[0]["object_hash"] = semantic_hash(universe_rows[0]["object"])
    _reroot_pack_after_state_rewrite(pack, state_rows)


@pytest.mark.parametrize("mutation", ["missing", "surplus", "transplanted"])
def test_rc0_candidate_fact_parity_survives_fully_rerooted_hostile_pack(
    synthetic_pack: Path,
    mutation: str,
) -> None:
    """The real export→load→check lane catches semantic candidate rewrites."""

    def mutate(
        original: list[dict[str, Any]],
        other: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if mutation == "missing":
            return []
        if mutation == "surplus":
            extra = dict(original[0])
            extra["node_version_id"] = f"{extra['node_version_id']}:surplus"
            return [*original, extra]
        assert mutation == "transplanted"
        return [dict(other[0])]

    _fully_reroot_selection_candidate_mutation(synthetic_pack, mutate)
    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is IntegrityVerdict.VALID, verdict.to_canonical_dict()
    assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_MISMATCH)
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED
    assert (
        verdict.top_line_verdict()
        is TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    )


@pytest.mark.parametrize(
    "attack",
    ["coherent_cell_deletion", "coherent_cell_addition", "fact_identity_rewrite"],
)
def test_rc0_external_candidate_universe_anchor_catches_fully_rerooted_population(
    synthetic_pack: Path,
    attack: str,
) -> None:
    """A pack cannot coherently rewrite the population behind a frozen anchor."""
    anchor = _selection_completeness_anchor(synthetic_pack)
    state_path = synthetic_pack / "state" / "state.jsonl"
    state_rows = _read_layer(state_path)
    selection_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_row.v1"
    ]
    target_row = selection_rows[0]
    target = target_row["object"]
    matching_facts = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.applicability_fact.v1"
        and row["object"]["work_id"] == target["work_id"]
        and row["object"]["branch_id"] == target["branch_id"]
        and row["object"]["address_id"] == target["address_id"]
        and row["object"]["scope_predicate_id"] == target["scope_query_id"]
        and row["object"]["effect_interval"] == target["effect_interval"]
        and row["object"]["account_interval"] == target["account_interval"]
    ]
    assert len(matching_facts) == 1

    if attack == "coherent_cell_deletion":
        removed_hashes = {
            target_row["object_hash"],
            target["candidate_set_hash"],
            matching_facts[0]["object_hash"],
        }
        state_rows = [
            row for row in state_rows if row["object_hash"] not in removed_hashes
        ]
    elif attack == "coherent_cell_addition":
        new_address = f"{target['address_id']}:hostile"
        new_node_version = f"{target['selected_node_version_id']}:hostile"

        fact_body = dict(matching_facts[0]["object"])
        fact_body["address_id"] = new_address
        fact_body["node_version_id"] = new_node_version
        fact_body["produced_by_transition_id"] = "hostile:addition"
        fact_wrapped = wrap_row(fact_body)

        old_candidate = next(
            row
            for row in state_rows
            if row["object_hash"] == target["candidate_set_hash"]
        )
        candidate_body = dict(old_candidate["object"])
        candidates = [dict(item) for item in candidate_body["candidates"]]
        candidates[0]["node_version_id"] = new_node_version
        candidate_body["candidates"] = candidates
        governing = next(
            profile
            for profile in v0_profiles()
            if profile.profile_id == PROFILE_GOVERNING_TEXT
        )
        candidate_body["selection_key"] = SelectionCellCoordinateRC0(
            work_id=str(target["work_id"]),
            query_profile_id=PROFILE_GOVERNING_TEXT,
            profile_content_id=governing.profile_content_id(),
            branch_id=str(target["branch_id"]),
            address_id=new_address,
            scope_query_id=str(target["scope_query_id"]),
            effect_interval=(
                str(target["effect_interval"][0]),
                (
                    str(target["effect_interval"][1])
                    if target["effect_interval"][1] is not None
                    else None
                ),
            ),
            account_interval=(
                str(target["account_interval"][0]),
                (
                    str(target["account_interval"][1])
                    if target["account_interval"][1] is not None
                    else None
                ),
            ),
            source_policy_id=str(target["source_policy_id"]),
        ).cell_id()
        candidate_wrapped = wrap_row(candidate_body)

        row_body = dict(target)
        row_body["address_id"] = new_address
        row_body["candidate_set_hash"] = candidate_wrapped["object_hash"]
        row_body["selected_node_version_id"] = new_node_version
        decision_basis = dict(row_body["decision_basis"])
        decision_basis["applicability_fact_refs"] = [
            applicability_fact_id_from_canonical_dict(fact_body)
        ]
        row_body["decision_basis"] = decision_basis
        row_body.pop("selection_key")
        row_body["selection_key"] = leaf_hash("selection_row", row_body)
        row_wrapped = wrap_row(row_body)
        state_rows.extend([fact_wrapped, candidate_wrapped, row_wrapped])
    else:
        assert attack == "fact_identity_rewrite"
        fact_body = matching_facts[0]["object"]
        fact_body["produced_by_transition_id"] += ":hostile"
        matching_facts[0]["object_hash"] = semantic_hash(fact_body)
        basis = dict(target["decision_basis"])
        basis["applicability_fact_refs"] = [
            applicability_fact_id_from_canonical_dict(fact_body)
        ]
        target["decision_basis"] = basis
        target.pop("selection_key")
        target["selection_key"] = leaf_hash("selection_row", target)
        target_row["object_hash"] = semantic_hash(target)

    present_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_row.v1"
    ]
    expected_rows = {
        str(row["object"]["selection_key"]): str(row["object_hash"])
        for row in present_rows
    }
    universe_rows = [
        row
        for row in state_rows
        if row["object"].get("schema") == "lawvm.selection_universe.v1"
    ]
    assert len(universe_rows) == 1
    universe_rows[0]["object"]["selection_key_root"] = map_root(
        "selection_universe", expected_rows
    )
    universe_rows[0]["object_hash"] = semantic_hash(universe_rows[0]["object"])
    _reroot_pack_after_state_rewrite(synthetic_pack, state_rows)

    verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(load_pack_for_check(synthetic_pack))
    assert verdict.integrity is IntegrityVerdict.VALID, verdict.to_canonical_dict()
    assert verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_MISMATCH)
    assert not verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED


def test_rc0_candidate_fact_parity_ignores_author_eligibility_fields(
    synthetic_pack: Path,
) -> None:
    """Eligibility prose cannot alter the checker-owned fact projection."""
    anchor = _selection_completeness_anchor(synthetic_pack)

    def mutate(
        original: list[dict[str, Any]],
        _other: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        rewritten = dict(original[0])
        rewritten["eligible"] = False
        rewritten["rejected_reason"] = "producer_assertion_only"
        return [rewritten]

    _fully_reroot_selection_candidate_mutation(synthetic_pack, mutate)
    rewritten = load_pack_for_check(synthetic_pack)
    assert (
        anchor.expected_source_bundle_root
        == rewritten.manifest.roots["source_bundle_root"]
    )
    verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(rewritten)
    assert verdict.integrity is IntegrityVerdict.VALID, verdict.to_canonical_dict()
    assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_VERIFIED)
    assert not verdict.has_code(ViolationCode.CANDIDATE_PARITY_MISMATCH)
    assert verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)


def test_rc0_candidate_universe_ignores_author_complete_assertion(
    synthetic_pack: Path,
) -> None:
    anchor = _selection_completeness_anchor(synthetic_pack)

    def clear_complete(candidate_set: dict[str, Any]) -> None:
        candidate_set["complete"] = False

    _fully_reroot_selection_candidate_mutation(
        synthetic_pack, mutate_candidate_set=clear_complete
    )
    complete_verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(load_pack_for_check(synthetic_pack))
    assert complete_verdict.has_code(ViolationCode.CANDIDATE_INCOMPLETE)
    assert complete_verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert complete_verdict.certification is CertificationVerdict.NOT_COMPUTED


@pytest.mark.parametrize("row_attack", ["decision_basis", "scope_compatibility"])
def test_rc0_candidate_universe_rejects_rerooted_row_evidence_rewrite(
    synthetic_pack: Path,
    row_attack: str,
) -> None:
    anchor = _selection_completeness_anchor(synthetic_pack)

    def rewrite_row(row: dict[str, Any]) -> None:
        if row_attack == "decision_basis":
            basis = dict(row["decision_basis"])
            basis["selection_rule_id"] = "hostile:rule"
            basis["applicability_fact_refs"] = ["sha256:wrong-fact"]
            basis["transition_refs"] = ["hostile:transition"]
            row["decision_basis"] = basis
        else:
            assert row_attack == "scope_compatibility"
            row["required_scope_dimensions"] = ["territory"]

    _fully_reroot_selection_candidate_mutation(
        synthetic_pack, mutate_referring_row=rewrite_row
    )
    verdict = Checker(
        selection_completeness_trust_anchor=anchor
    ).check(load_pack_for_check(synthetic_pack))
    assert verdict.integrity is IntegrityVerdict.VALID, verdict.to_canonical_dict()
    assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_MISMATCH)
    assert verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_MISMATCH)
    assert not verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED


@pytest.mark.parametrize("opt_out", ["marker", "candidate_link"])
def test_rc0_candidate_fact_parity_accounts_for_fully_rerooted_opt_out(
    synthetic_pack: Path,
    opt_out: str,
) -> None:
    """Erasing the marker/link yields typed NOT_COMPUTED, never silence."""

    def erase_marker(candidate_set: dict[str, Any]) -> None:
        candidate_set["completion_basis"] = "hostile_marker_erasure"

    def erase_link(row: dict[str, Any]) -> None:
        row["candidate_set_hash"] = None

    _fully_reroot_selection_candidate_mutation(
        synthetic_pack,
        mutate_candidate_set=erase_marker if opt_out == "marker" else None,
        mutate_referring_row=erase_link if opt_out == "candidate_link" else None,
    )
    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    if opt_out == "candidate_link":
        # Erasing the row-to-set link makes the declared candidate-universe
        # root unrecomputable from the committed rows. The root contract
        # refuses that as an unchecked root instead of verifying a smaller
        # universe, so the opt-out is loud rather than silent.
        assert verdict.integrity is IntegrityVerdict.INVALID_ROOT, (
            verdict.to_canonical_dict()
        )
        assert verdict.has_code(ViolationCode.INVALID_MANIFEST_ROOT)
    else:
        assert verdict.integrity is IntegrityVerdict.VALID, (
            verdict.to_canonical_dict()
        )
        assert verdict.has_code(ViolationCode.CANDIDATE_PARITY_NOT_COMPUTED)
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED
    expected_top_line = (
        TopLineVerdict.INVALID_ROOT
        if opt_out == "candidate_link"
        else TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    )
    assert verdict.top_line_verdict() is expected_top_line


def test_rc0_cell_identity_is_independent_of_legacy_row_outcome_identity() -> None:
    """Candidate/result changes move row_id, never the query-coordinate cell_id."""
    scope_id = ScopePredicate(dimensions={}).scope_predicate_id()
    governing = next(
        profile
        for profile in v0_profiles()
        if profile.profile_id == PROFILE_GOVERNING_TEXT
    )
    coordinate = SelectionCellCoordinateRC0(
        work_id="fi/2000/1",
        query_profile_id=PROFILE_GOVERNING_TEXT,
        profile_content_id=governing.profile_content_id(),
        branch_id="actual",
        address_id="section:1",
        scope_query_id=scope_id,
        effect_interval=("2000-01-01", None),
        account_interval=("corpus:test", None),
        source_policy_id="archival_exact",
    )
    first = SelectionRow(
        work_id="fi/2000/1",
        query_profile_id=PROFILE_GOVERNING_TEXT,
        branch_id="actual",
        address_id="section:1",
        scope_query_id=scope_id,
        effect_interval=("2000-01-01", None),
        account_interval=("corpus:test", None),
        source_policy_id="archival_exact",
        selection_status="selected",
        candidate_set_hash="sha256:first",
        selected_node_version_id="node:1",
    )
    second = dataclasses.replace(first, candidate_set_hash="sha256:second")

    cell_id_before = coordinate.cell_id()
    assert first.selection_key() != second.selection_key()
    assert coordinate.cell_id() == cell_id_before


def test_baseline_real_pack_integrity_valid_certification_uncomputed(
    synthetic_pack: Path,
) -> None:
    """Sanity anchor: the untouched pack is valid but not certified."""
    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert (
        verdict.top_line_verdict()
        is TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    ), verdict.to_canonical_dict()
    assert verdict.integrity is IntegrityVerdict.VALID


def test_signature_attestation_wire_status_survives_real_pack_boundary(
    synthetic_pack: Path,
) -> None:
    """A coherently rerooted wire row cannot claim cryptographic validity."""

    attestation = SignatureAttestation(
        subject=AttestationSubject(
            "pack_manifest_hash",
            "sha256:detached-subject",
        ),
        claim_kind="compiler_output",
        signer=AttestationSigner(
            "lawvm.build",
            "LawVM Build",
            "compiler",
        ),
        signature_profile="lawvm.dsse.v1",
        signed_at="2026-07-30T00:00:00Z",
        signature_bytes_ref="sha256:detached-signature",
    )
    signature_rows = [wrap_row(attestation.to_canonical_dict())]
    signature_path = synthetic_pack / "signatures" / "signatures.jsonl"
    signature_path.parent.mkdir(exist_ok=True)
    _write_layer(signature_path, signature_rows)
    manifest_row = _load_manifest(synthetic_pack)
    manifest_body = manifest_row["object"]
    manifest_body["layers"].append(
        {
            "kind": "signatures",
            "path": "signatures/signatures.jsonl",
            "row_schema": SCHEMA_SIGNATURE_ATTESTATION,
            "codec": "identity",
            "dict_id": "",
            "uncompressed_sha256": "sha256:fixture",
            "storage_sha256": "sha256:fixture",
            "root": set_root(
                "signatures",
                [str(signature_rows[0]["object_hash"])],
            ),
            "root_fn": "SetRoot",
            "row_count": 1,
        }
    )
    manifest_body["optional_layers"] = sorted(
        {*manifest_body["optional_layers"], "signatures"}
    )
    manifest_body["schemas"]["signatures"] = SCHEMA_SIGNATURE_ATTESTATION
    manifest_body["signature_attestation_root"] = (
        signature_attestation_root([attestation])
    )
    manifest_body["signatures"] = [attestation.attestation_id()]
    rebuilt = exporter_mod._manifest_from_body(manifest_body)
    manifest_body["pack_id"] = rebuilt.pack_id()
    _write_manifest(synthetic_pack, wrap_row(manifest_body))

    valid = check_pack(
        load_pack_for_check(synthetic_pack),
        mode=CheckMode.BROWSE,
    )
    assert valid.integrity is IntegrityVerdict.VALID
    assert valid.certification is CertificationVerdict.NOT_COMPUTED

    second_attestation = dataclasses.replace(
        attestation,
        claim_kind="reviewed_finding_set",
    )
    two_attestations = (attestation, second_attestation)
    two_rows = [
        wrap_row(item.to_canonical_dict()) for item in two_attestations
    ]
    _write_layer(signature_path, two_rows)
    reordered_manifest_row = _load_manifest(synthetic_pack)
    reordered_manifest_body = reordered_manifest_row["object"]
    for layer in reordered_manifest_body["layers"]:
        if layer["kind"] == "signatures":
            layer["root"] = set_root(
                "signatures",
                [str(row["object_hash"]) for row in two_rows],
            )
            layer["row_count"] = 2
    reordered_manifest_body["signature_attestation_root"] = (
        signature_attestation_root(two_attestations)
    )
    reordered_manifest_body["signatures"] = list(
        reversed(
            sorted(item.attestation_id() for item in two_attestations)
        )
    )
    reordered_manifest = exporter_mod._manifest_from_body(
        reordered_manifest_body
    )
    reordered_manifest_body["pack_id"] = reordered_manifest.pack_id()
    _write_manifest(
        synthetic_pack,
        wrap_row(reordered_manifest_body),
    )
    reordered = check_pack(
        load_pack_for_check(synthetic_pack),
        mode=CheckMode.BROWSE,
    )
    assert reordered.integrity is IntegrityVerdict.VALID

    duplicate_rows = [signature_rows[0], signature_rows[0]]
    _write_layer(signature_path, duplicate_rows)
    duplicate_manifest_row = _load_manifest(synthetic_pack)
    duplicate_manifest_body = duplicate_manifest_row["object"]
    for layer in duplicate_manifest_body["layers"]:
        if layer["kind"] == "signatures":
            layer["root"] = set_root(
                "signatures",
                [str(signature_rows[0]["object_hash"])],
            )
            layer["row_count"] = 2
    duplicate_manifest_body["signature_attestation_root"] = (
        signature_attestation_root([attestation])
    )
    duplicate_manifest_body["signatures"] = [attestation.attestation_id()]
    duplicate_manifest = exporter_mod._manifest_from_body(
        duplicate_manifest_body
    )
    duplicate_manifest_body["pack_id"] = duplicate_manifest.pack_id()
    _write_manifest(
        synthetic_pack,
        wrap_row(duplicate_manifest_body),
    )
    duplicate = check_pack(
        load_pack_for_check(synthetic_pack),
        mode=CheckMode.BROWSE,
    )
    assert duplicate.has_code(ViolationCode.INVALID_ATTESTATION_WIRE)

    active_body = attestation.to_canonical_dict()
    active_body["attestation_status"] = "active"
    active_rows = [wrap_row(active_body)]
    _write_layer(signature_path, active_rows)
    active_id = leaf_hash("signature_attestation", active_body)
    attacked_manifest_row = _load_manifest(synthetic_pack)
    attacked_manifest_body = attacked_manifest_row["object"]
    for layer in attacked_manifest_body["layers"]:
        if layer["kind"] == "signatures":
            layer["root"] = set_root(
                "signatures",
                [str(active_rows[0]["object_hash"])],
            )
            layer["row_count"] = 1
    attacked_manifest_body["signature_attestation_root"] = set_root(
        "signature_attestation",
        [active_id],
    )
    attacked_manifest_body["signatures"] = [active_id]
    attacked_manifest = exporter_mod._manifest_from_body(
        attacked_manifest_body
    )
    attacked_manifest_body["pack_id"] = attacked_manifest.pack_id()
    _write_manifest(
        synthetic_pack,
        wrap_row(attacked_manifest_body),
    )

    forged = check_pack(
        load_pack_for_check(synthetic_pack),
        mode=CheckMode.BROWSE,
    )
    assert forged.integrity is IntegrityVerdict.INVALID_ATTESTATION_WIRE
    assert (
        forged.top_line_verdict()
        is TopLineVerdict.INVALID_ATTESTATION_WIRE
    )
    assert forged.has_code(ViolationCode.INVALID_ATTESTATION_WIRE)


def test_drill_bogus_manifest_roots_entry(synthetic_pack: Path) -> None:
    """(a) A bogus ``manifest.roots`` entry (Hole A) — the checker never used to
    recompute the roots-of-roots map. FIX-1: now an INVALID_MANIFEST_ROOT."""
    manifest_row = _load_manifest(synthetic_pack)
    body = manifest_row["object"]
    body["roots"]["materialization_root"] = "sha256:BOGUS"
    body["roots"]["certificate_root"] = "sha256:BOGUS"
    _write_manifest(synthetic_pack, manifest_row)

    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.INVALID_MANIFEST_ROOT)
    subjects = {v.subject for v in verdict.violations if v.code is ViolationCode.INVALID_MANIFEST_ROOT}
    assert {"materialization_root", "certificate_root"} <= subjects


def test_drill_rederived_content_forge(synthetic_pack: Path) -> None:
    """(b) A re-derived content forge: rewrite a content_leaf text, re-wrap the
    row, recompute the BASE layer descriptor root (so L0.3 passes), and rebuild
    the manifest — but the forger does NOT rebuild manifest.roots. FIX-1's
    ``selection_index_root`` recompute (over the forged content_leaf) catches it.
    The forge changes a root the checker now recomputes (verified by asserting
    the violating subject IS selection_index_root)."""
    base_rows = _read_layer(synthetic_pack / "base" / "base.jsonl")
    forged = False
    for row in base_rows:
        if row["object"].get("schema") == "lawvm.content_leaf.v1":
            row["object"]["text"] = "FORGED LAW TEXT"
            # Re-wrap: a real forger recomputes the object_hash so L0.2 passes.
            row["object_hash"] = semantic_hash(row["object"])
            forged = True
            break
    assert forged, "no content_leaf to forge"
    _write_layer(synthetic_pack / "base" / "base.jsonl", base_rows)

    manifest_row = _load_manifest(synthetic_pack)
    body = manifest_row["object"]
    _rederive_layer_descriptor_root(body, "base", base_rows)  # forger passes L0.3
    _write_manifest(synthetic_pack, manifest_row)

    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.INVALID_MANIFEST_ROOT)
    subjects = {v.subject for v in verdict.violations if v.code is ViolationCode.INVALID_MANIFEST_ROOT}
    # The forged content propagates into content_leaf_root → selection_index_root,
    # which the forger did NOT rebuild in manifest.roots.
    assert "selection_index_root" in subjects, subjects


def test_drill_referential_closure_break(synthetic_pack: Path) -> None:
    """(c) Drop a content_leaf row so a node_version→content_leaf ref dangles.
    FIX-2 makes L0.5 live (referenced_hashes populated from real refs)."""
    base_rows = _read_layer(synthetic_pack / "base" / "base.jsonl")
    kept = [r for r in base_rows if r["object"].get("schema") != "lawvm.content_leaf.v1"]
    assert len(kept) < len(base_rows), "expected at least one content_leaf to drop"
    _write_layer(synthetic_pack / "base" / "base.jsonl", kept)

    manifest_row = _load_manifest(synthetic_pack)
    body = manifest_row["object"]
    _rederive_layer_descriptor_root(body, "base", kept)  # forger rebuilds L0.3 root
    _write_manifest(synthetic_pack, manifest_row)

    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.INVALID_MISSING_OBJECT) or verdict.has_code(
        ViolationCode.INVALID_MANIFEST_ROOT
    )


def test_drill_shrunken_universe(synthetic_pack: Path) -> None:
    """(d) Remove a selection_row (shrink the universe). FIX-2 takes the universe
    MapRoot from the COMMITTED universe row, so present!=declared now fires
    (omission honesty was dead when the root was rebuilt from present rows)."""
    state_rows = _read_layer(synthetic_pack / "state" / "state.jsonl")
    rows = [r for r in state_rows if r["object"].get("schema") == "lawvm.selection_row.v1"]
    assert len(rows) >= 1
    drop_hash = rows[0]["object_hash"]
    kept = [r for r in state_rows if r["object_hash"] != drop_hash]
    _write_layer(synthetic_pack / "state" / "state.jsonl", kept)

    manifest_row = _load_manifest(synthetic_pack)
    body = manifest_row["object"]
    _rederive_layer_descriptor_root(body, "state", kept)  # forger rebuilds L0.3 root
    _write_manifest(synthetic_pack, manifest_row)

    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is not IntegrityVerdict.VALID
    # The committed universe MapRoot no longer matches the present rows, and the
    # selection_index_root (over the shrunken selection_row family) shifts too.
    assert verdict.has_code(ViolationCode.INVALID_ROOT) or verdict.has_code(
        ViolationCode.INVALID_MANIFEST_ROOT
    )


def test_drill_empty_present_population_keeps_committed_universe_live(
    synthetic_pack: Path,
) -> None:
    """Dropping ALL selection rows must not turn a committed universe into None.

    This drives the real loader/checker seam.  The universe singleton retains
    the non-empty MapRoot the producer committed, while the present population
    is empty; L0 must compare those facts and emit the specific omission-root
    failure rather than skipping L0.6 on falsey ``{}``.
    """
    state_path = synthetic_pack / "state" / "state.jsonl"
    state_rows = _read_layer(state_path)
    kept = [
        row
        for row in state_rows
        if row["object"].get("schema") != "lawvm.selection_row.v1"
    ]
    assert len(kept) < len(state_rows), "expected selection rows to remove"
    _write_layer(state_path, kept)

    manifest_row = _load_manifest(synthetic_pack)
    _rederive_layer_descriptor_root(manifest_row["object"], "state", kept)
    _write_manifest(synthetic_pack, manifest_row)

    loaded = load_pack_for_check(synthetic_pack)
    assert loaded.selection_universe == {}
    assert loaded.selection_universe_root is not None

    verdict = check_pack(loaded, mode=CheckMode.BROWSE)
    assert verdict.has_code(ViolationCode.INVALID_ROOT)
    assert any(
        violation.subject == "selection_universe_root"
        for violation in verdict.violations
        if violation.code is ViolationCode.INVALID_ROOT
    )


@pytest.mark.parametrize(
    (
        "matrix_effect",
        "selection_anchor_mode",
        "source_mode",
        "expected_certification",
    ),
    [
        ("blocks", "absent", "available", CertificationVerdict.VALID_BLOCKED),
        ("blocks", "valid", "available", CertificationVerdict.VALID_BLOCKED),
        ("blocks", "wrong", "available", CertificationVerdict.VALID_BLOCKED),
        (
            "blocks",
            "valid",
            "audit_digest_only",
            CertificationVerdict.UNCHECKABLE_DIGEST_ONLY,
        ),
        ("qualifies", "absent", "available", CertificationVerdict.NOT_COMPUTED),
        ("qualifies", "valid", "available", CertificationVerdict.NOT_COMPUTED),
        ("qualifies", "wrong", "available", CertificationVerdict.NOT_COMPUTED),
    ],
)
def test_rc0_residual_verification_survives_real_pack_load(
    synthetic_pack: Path,
    matrix_effect: str,
    selection_anchor_mode: str,
    source_mode: str,
    expected_certification: CertificationVerdict,
) -> None:
    """RC0 derives BLOCKED only; no-blocker proof cannot claim qualified/clean."""
    selection_anchor = _selection_completeness_anchor(synthetic_pack)
    proof_path = synthetic_pack / "proof" / "proof.jsonl"
    proof_rows = _read_layer(proof_path)
    # A producer-authored legacy flag remains transport evidence only.
    for row in proof_rows:
        body = row["object"]
        if body.get("schema") == "lawvm.residual.v1":
            body["blocking"] = False
            row["object_hash"] = semantic_hash(body)

    registry: dict[str, JsonValue] = {
        "schema": SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
        "codes": ["TEST.BLOCKER"],
    }
    registry_root = leaf_hash("diagnostic_registry_rc0", registry)
    matrix: dict[str, JsonValue] = {
        "schema": SCHEMA_DISPOSITION_MATRIX_RC0,
        "effects": {"TEST.BLOCKER": matrix_effect},
    }
    matrix_root = leaf_hash("disposition_matrix_rc0", matrix)
    bindings = PolicyBindingsRC0(
        diagnostic_registry_root=registry_root,
        profile_manifest_root=None,
        disposition_matrix_root=matrix_root,
        source_policy_root=None,
        selection_profile_root=None,
    )
    bindings_root = bindings.policy_bindings_root()
    source_rows = _read_layer(synthetic_pack / "base" / "base.jsonl")
    origin_ref = next(
        str(row["object_hash"])
        for row in source_rows
        if row["object"].get("schema") == "lawvm.source_artifact.v1"
    )
    fact_seed = ResidualFactRC0(
        code="TEST.BLOCKER",
        subject_id="fi:act:1/2000",
        detail_hash="sha256:detail",
        origin_ref=origin_ref,
        residual_id="",
    )
    fact = dataclasses.replace(
        fact_seed, residual_id=fact_seed.computed_residual_id()
    )
    fact_body = fact.identity_body()
    fact_body["residual_id"] = fact.residual_id
    disposition_seed = ResidualDispositionRC0(
        residual_id=fact.residual_id,
        policy_bindings_root=bindings_root,
        evaluation_head=bindings_root,
        cached_effect=ResidualEffectRC0(matrix_effect),
        state="open",
        resolving_proof_ids=(),
        supersedes_id=None,
        disposition_id="",
    )
    disposition = dataclasses.replace(
        disposition_seed,
        disposition_id=disposition_seed.computed_disposition_id(),
    )
    disposition_body = disposition.identity_body()
    disposition_body["disposition_id"] = disposition.disposition_id
    heads = {fact.residual_id: disposition.disposition_id}
    residual_roots = {
        "residual_fact_root_rc0": set_root(
            "residual_fact_root_rc0", [fact.residual_id]
        ),
        "residual_disposition_root_rc0": set_root(
            "residual_disposition_root_rc0", [disposition.disposition_id]
        ),
        "residual_current_head_map_root_rc0": map_root(
            "residual_current_head_map_root_rc0", heads
        ),
        "residual_evaluation_head_root_rc0": set_root(
            "residual_evaluation_head_rc0", [bindings_root]
        ),
    }
    rc0_bodies: tuple[dict[str, JsonValue], ...] = (
        fact_body,
        disposition_body,
        {
            "schema": SCHEMA_RESIDUAL_HEAD_MAP_RC0,
            "current_heads": heads,
        },
        {
            "schema": SCHEMA_RESIDUAL_UNIVERSE_RC0,
            "fact_root": residual_roots["residual_fact_root_rc0"],
            "disposition_root": residual_roots["residual_disposition_root_rc0"],
            "current_head_map_root": residual_roots[
                "residual_current_head_map_root_rc0"
            ],
            "evaluation_head_root": residual_roots[
                "residual_evaluation_head_root_rc0"
            ],
        },
        registry,
        matrix,
        bindings.to_canonical_dict(),
    )
    proof_rows.extend(wrap_row(body) for body in rc0_bodies)
    _write_layer(proof_path, proof_rows)

    manifest_row = _load_manifest(synthetic_pack)
    manifest_body = manifest_row["object"]
    _rederive_layer_descriptor_root(manifest_body, "proof", proof_rows)
    manifest_body["roots"].update(
        residual_roots
        | {
            "diagnostic_registry_root_rc0": registry_root,
            "disposition_matrix_root_rc0": matrix_root,
            "policy_bindings_root_rc0": bindings_root,
        }
    )
    rebuilt = exporter_mod._manifest_from_body(manifest_body)
    manifest_body["pack_id"] = rebuilt.pack_id()
    _write_manifest(synthetic_pack, wrap_row(manifest_body))

    loaded = load_pack_for_check(synthetic_pack)
    if source_mode == "audit_digest_only":
        loaded = dataclasses.replace(
            loaded,
            source_availability={origin_ref: SourceAvailability.digest_only},
            audited_source_refs=(origin_ref,),
        )
    assert source_mode in {"available", "audit_digest_only"}
    checker_selection_anchor = (
        None
        if selection_anchor_mode == "absent"
        else (
            selection_anchor
            if selection_anchor_mode == "valid"
            else dataclasses.replace(
                selection_anchor,
                expected_universe_root="sha256:wrong-selection-universe",
            )
        )
    )
    assert selection_anchor_mode in {"absent", "valid", "wrong"}
    verdict = Checker(
        mode=(
            CheckMode.AUDIT
            if source_mode == "audit_digest_only"
            else CheckMode.BROWSE
        ),
        certification_trust_anchor=CertificationTrustAnchorRC0(
            expected_policy_bindings_root=bindings_root,
            expected_residual_fact_root=residual_roots[
                "residual_fact_root_rc0"
            ],
        ),
        selection_completeness_trust_anchor=checker_selection_anchor,
    ).check(loaded)
    assert verdict.integrity is IntegrityVerdict.VALID
    assert verdict.certification is expected_certification
    if (
        matrix_effect == "blocks"
        and selection_anchor_mode == "valid"
        and source_mode == "available"
    ):
        attacked_proof_rows = [
            row
            for row in _read_layer(proof_path)
            if row["object"].get("schema")
            not in {
                "lawvm.residual_fact.rc0",
                SCHEMA_RESIDUAL_DISPOSITION_RC0,
                SCHEMA_RESIDUAL_HEAD_MAP_RC0,
                SCHEMA_RESIDUAL_UNIVERSE_RC0,
            }
        ]
        empty_residual_roots = {
            "residual_fact_root_rc0": set_root(
                "residual_fact_root_rc0", []
            ),
            "residual_disposition_root_rc0": set_root(
                "residual_disposition_root_rc0", []
            ),
            "residual_current_head_map_root_rc0": map_root(
                "residual_current_head_map_root_rc0", {}
            ),
            "residual_evaluation_head_root_rc0": set_root(
                "residual_evaluation_head_rc0", []
            ),
        }
        attacked_proof_rows.extend(
            (
                wrap_row(
                    {
                        "schema": SCHEMA_RESIDUAL_HEAD_MAP_RC0,
                        "current_heads": {},
                    }
                ),
                wrap_row(
                    {
                        "schema": SCHEMA_RESIDUAL_UNIVERSE_RC0,
                        "fact_root": empty_residual_roots[
                            "residual_fact_root_rc0"
                        ],
                        "disposition_root": empty_residual_roots[
                            "residual_disposition_root_rc0"
                        ],
                        "current_head_map_root": empty_residual_roots[
                            "residual_current_head_map_root_rc0"
                        ],
                        "evaluation_head_root": empty_residual_roots[
                            "residual_evaluation_head_root_rc0"
                        ],
                    }
                ),
            )
        )
        _write_layer(proof_path, attacked_proof_rows)
        attacked_manifest_row = _load_manifest(synthetic_pack)
        attacked_manifest_body = attacked_manifest_row["object"]
        _rederive_layer_descriptor_root(
            attacked_manifest_body,
            "proof",
            attacked_proof_rows,
        )
        attacked_manifest_body["roots"].update(empty_residual_roots)
        attacked_manifest = exporter_mod._manifest_from_body(
            attacked_manifest_body
        )
        attacked_manifest_body["pack_id"] = attacked_manifest.pack_id()
        _write_manifest(
            synthetic_pack,
            wrap_row(attacked_manifest_body),
        )
        attacked = load_pack_for_check(synthetic_pack)
        deletion_verdict = Checker(
            certification_trust_anchor=CertificationTrustAnchorRC0(
                expected_policy_bindings_root=bindings_root,
                expected_residual_fact_root=residual_roots[
                    "residual_fact_root_rc0"
                ],
            ),
            selection_completeness_trust_anchor=checker_selection_anchor,
        ).check(attacked)
        assert (
            deletion_verdict.integrity is IntegrityVerdict.VALID
        )
        assert (
            deletion_verdict.certification
            is CertificationVerdict.NOT_COMPUTED
        )
        assert deletion_verdict.has_code(
            ViolationCode.CERTIFICATION_POLICY_UNTRUSTED
        )
    if expected_certification is CertificationVerdict.UNCHECKABLE_DIGEST_ONLY:
        assert verdict.has_code(ViolationCode.CANDIDATE_UNIVERSE_VERIFIED)
        assert (
            verdict.top_line_verdict()
            is TopLineVerdict.UNCHECKABLE_MISSING_SOURCE
        )
        assert verdict.has_code(ViolationCode.UNCHECKABLE_MISSING_SOURCE)
        assert not verdict.has_code(
            ViolationCode.CERTIFICATION_ACTIVATION_DEFERRED
        )
    elif expected_certification is CertificationVerdict.VALID_BLOCKED:
        assert verdict.top_line_verdict() is TopLineVerdict.VALID_BLOCKED
        assert not verdict.has_code(
            ViolationCode.CERTIFICATION_ACTIVATION_DEFERRED
        )
    else:
        assert (
            verdict.top_line_verdict()
            is TopLineVerdict.CERTIFICATION_NOT_COMPUTED
        )
        if selection_anchor_mode == "valid":
            assert verdict.has_code(
                ViolationCode.CERTIFICATION_ACTIVATION_DEFERRED
            )
            assert not verdict.has_code(
                ViolationCode.CERTIFICATION_INPUTS_MISSING
            )
        elif selection_anchor_mode == "absent":
            assert verdict.has_code(ViolationCode.CERTIFICATION_INPUTS_MISSING)
        else:
            assert verdict.has_code(ViolationCode.CERTIFICATION_PROOF_INVALID)
            assert not verdict.has_code(
                ViolationCode.CERTIFICATION_ACTIVATION_DEFERRED
            )


def test_drill_tampered_cert_layer(synthetic_pack: Path) -> None:
    """(e) FIX-3 partial: tamper cert/certificate.json's committed root. The cert
    layer used to be never read; now it is re-rooted and a disagreement bites."""
    cert_file = synthetic_pack / "cert" / "certificate.json"
    cert_row = json.loads(cert_file.read_text(encoding="utf-8"))
    cert_row["object"]["materialization_root"] = "sha256:BOGUS_CERT"
    # Re-wrap so the cert row's own object_hash is self-consistent (a real forger
    # would; the bite must come from re-rooting, not the wrapper hash).
    cert_row["object_hash"] = semantic_hash(cert_row["object"])
    cert_file.write_text(
        json.dumps(cert_row, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    verdict = check_pack(load_pack_for_check(synthetic_pack), mode=CheckMode.BROWSE)
    assert verdict.integrity is not IntegrityVerdict.VALID
    assert verdict.has_code(ViolationCode.INVALID_MANIFEST_ROOT)


# --------------------------------------------------------------------------- #
# Faithfulness regression drills (audited exporter bugs Q6 / Q4 / blocking)    #
#                                                                              #
# Each asserts the load-bearing invariant the audit found violated. They are   #
# written so they would FAIL against the pre-fix exporter:                     #
#   * Q6 determinism — pre-fix corpus_version = date.today() → pack_id differs  #
#     across days; post-fix the SAME input → the SAME pack_id on any day.       #
#   * Q4 no-silent-drop — pre-fix the message-only projection collapsed N       #
#     distinct pathologies to a handful of identical bodies the proof SetRoot   #
#     deduped away while coverage still reported N; post-fix N distinct → N      #
#     distinct residual objects AND coverage residual == emitted-object count.  #
#   * blocking — pre-fix hardcoded False; post-fix read from the object's own   #
#     field so a blocking residual surfaces.                                    #
# --------------------------------------------------------------------------- #


class _FakePathology:
    """A synthetic source pathology mirroring the engine's ``SourcePathology``.

    Carries its distinguishing identity ONLY on ``as_detail()`` (``code``,
    ``amendment_id``, ``blocking``, …) — exactly like the real object, where
    ``blocking`` is a detail field, not a Python attribute. The message is shared
    across instances so the pre-fix message-only projection would collapse them.
    """

    _SHARED_MESSAGE = "amendment source artifact missing"

    def __init__(self, amendment_id: str, *, blocking: bool = False) -> None:
        self._amendment_id = amendment_id
        self._blocking = blocking
        self.message = self._SHARED_MESSAGE  # identical across instances

    def as_detail(self) -> dict[str, Any]:
        return {
            "code": "fi_amendment_selection_source_artifact_missing",
            "message": self._SHARED_MESSAGE,
            "amendment_id": self._amendment_id,
            "phase": "acquisition",
            "blocking": self._blocking,
            "strict_disposition": "record",
            "target_unit_kind": "",
        }


class _PathologyAdapter(_FakeAdapter):
    """A fake adapter whose replay bundle carries the given source pathologies."""

    def __init__(self, pathologies: list[Any]) -> None:
        super().__init__()
        self._pathologies = pathologies

    def replay_runner(self, _engine_id: str, *, profile: Any) -> Any:
        import dataclasses as _dc

        return _dc.replace(
            super().replay_runner(_engine_id, profile=profile),
            source_pathologies=self._pathologies,
        )


def _adapter_with_pathologies(pathologies: list[Any]) -> _FakeAdapter:
    return _PathologyAdapter(pathologies)


def _export_with_adapter(
    adapter: _FakeAdapter, out: Path, monkeypatch: pytest.MonkeyPatch
) -> Any:
    monkeypatch.setattr(
        "lawvm.substrate.transition_graph_jurisdictions.transition_graph_adapter_for_jurisdiction",
        lambda _j: adapter,
    )
    return export_work_pack("1/2000", out, jurisdiction="fi", quiet=True)


def test_q6_pack_id_deterministic_across_dates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SAME engine input must yield the SAME pack_id on different days.

    Pre-fix ``corpus_version`` was ``date.today()`` — a wall-clock value that
    flowed into the hashed manifest + every account_interval, so the pack_id
    drifted day to day (defeating content-addressing). This pins two distinct
    mocked dates to the SAME identical input and requires an identical pack_id.
    """
    import datetime as _dt

    class _FakeDate(_dt.date):
        _fake = _dt.date(2024, 1, 1)

        @classmethod
        def today(cls) -> Self:
            return cls(cls._fake.year, cls._fake.month, cls._fake.day)

    def _export_on(fakedate: str, out: Path) -> str:
        _FakeDate._fake = _dt.date.fromisoformat(fakedate)
        monkeypatch.setattr(exporter_mod._dt, "date", _FakeDate)
        return _export_with_adapter(_FakeAdapter(), out, monkeypatch).pack_id

    pack_id_day1 = _export_on("2024-01-01", tmp_path / "day1")
    pack_id_day2 = _export_on("2025-12-31", tmp_path / "day2")
    assert pack_id_day1 == pack_id_day2, (
        f"pack_id is wall-clock dependent: {pack_id_day1} != {pack_id_day2}"
    )
    # And the deterministic corpus_version carries no calendar date.
    manifest = _load_manifest(tmp_path / "day1")["object"]
    assert _dt.date.today().isoformat() not in manifest["corpus_version"]


def test_q4_distinct_pathologies_not_silently_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N distinct pathologies → N distinct residual objects; coverage == count.

    Pre-fix: distinct pathologies (different ``amendment_id``, same message)
    projected to identical residual bodies that the proof SetRoot deduped to ONE,
    while the coverage row still reported N. This requires (a) N distinct residual
    OBJECTS on disk and (b) the coverage ``residual`` count to EQUAL that — no
    internal divergence.
    """
    n = 12
    pathologies = [_FakePathology(f"19{i:02d}/{i}") for i in range(n)]
    _export_with_adapter(_adapter_with_pathologies(pathologies), tmp_path / "p", monkeypatch)

    proof_rows = _read_layer(tmp_path / "p" / "proof" / "proof.jsonl")
    residual_objs = [
        r for r in proof_rows if r["object"].get("schema") == "lawvm.residual.v1"
    ]
    distinct_hashes = {r["object_hash"] for r in residual_objs}
    assert len(distinct_hashes) == n, (
        f"silent drop: {n} distinct pathologies collapsed to {len(distinct_hashes)} objects"
    )
    # Every residual carries its distinguishing identity (amendment_id).
    amendment_ids = {
        r["object"]["detail_fields"].get("amendment_id") for r in residual_objs
    }
    assert len(amendment_ids) == n

    coverage = [
        r["object"]
        for r in proof_rows
        if r["object"].get("schema") == "lawvm.coverage_row.v1"
        and r["object"].get("coverage_class") == "residual"
    ]
    assert len(coverage) == 1
    assert coverage[0]["count"] == len(residual_objs), (
        "coverage residual count diverges from emitted residual object count"
    )


def test_replay_finding_detail_fields_remain_distinguishing() -> None:
    """Frozen replay detail retains target and reason identity in the substrate."""
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="replay",
        source_statute="2024/1",
        detail={"target_section": "7", "reason": "target missing"},
    )

    fields = exporter_mod._finding_fields(finding)

    assert fields["target_section"] == "7"
    assert fields["reason"] == "target missing"
    assert fields["source_statute"] == "2024/1"


def test_blocking_pathology_surfaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blocking source-pathology must carry ``blocking: True`` (never hardcoded).

    Pre-fix the exporter hardcoded ``blocking=False`` for every pathology, so a
    blocking source pathology was silently demoted out of the certification fold.
    """
    pathologies = [
        _FakePathology("2001/1", blocking=False),
        _FakePathology("2002/2", blocking=True),
    ]
    _export_with_adapter(_adapter_with_pathologies(pathologies), tmp_path / "b", monkeypatch)

    proof_rows = _read_layer(tmp_path / "b" / "proof" / "proof.jsonl")
    by_amendment = {
        r["object"]["detail_fields"]["amendment_id"]: r["object"]["blocking"]
        for r in proof_rows
        if r["object"].get("schema") == "lawvm.residual.v1"
    }
    assert by_amendment == {"2001/1": False, "2002/2": True}


def test_pack_with_pathologies_still_valid_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A legitimately-exported pack with residuals still passes check-pack.

    Guards the critical consistency constraint: the hardened checker recomputes
    the manifest roots over the loaded rows; the richer residual bodies must not
    break that round-trip (integrity stays VALID).
    """
    pathologies = [_FakePathology(f"190{i}/{i}") for i in range(5)]
    out = tmp_path / "v"
    _export_with_adapter(_adapter_with_pathologies(pathologies), out, monkeypatch)
    verdict = check_pack(load_pack_for_check(out), mode=CheckMode.BROWSE)
    assert verdict.integrity is IntegrityVerdict.VALID, [
        v.to_canonical_dict() for v in verdict.violations
    ]


# --------------------------------------------------------------------------- #
# Per-transition amending-act attribution                                       #
# --------------------------------------------------------------------------- #


class _FakeOpSource:
    """Minimal stand-in for ``OperationSource`` (the amending-act provenance).

    Carries exactly the fields the substrate exporter reads off ``op.source``:
    the amending act's ``statute_id`` (engine 'year/num'), ``title``, ``enacted``,
    ``effective``, ``expires``.
    """

    def __init__(
        self,
        statute_id: str,
        *,
        title: str = "",
        enacted: str = "",
        effective: str = "",
        expires: str = "",
    ) -> None:
        self.statute_id = statute_id
        self.title = title
        self.enacted = enacted
        self.effective = effective
        self.expires = expires


class _FakeOp:
    """Minimal stand-in for a resolved L2 ``LegalOperation`` (target + source)."""

    def __init__(self, target: str, source: _FakeOpSource) -> None:
        self.target = target
        self.source = source


class _AmendmentAdapter(_FakeAdapter):
    """A fake adapter whose replay bundle carries amending-act L2 ops.

    The ops attribute the 2005 change of ``section:2`` to amending act
    ``2005/581`` and the 2010 insert of ``section:3`` to act ``2010/700``;
    ``section:1`` is constant (no op → never attributed); a genesis transition at
    commencement (2000-01-01) is base-attributed.
    """

    def __init__(self, ops: list[Any]) -> None:
        super().__init__()
        self._ops = ops

    def replay_runner(self, _engine_id: str, *, profile: Any) -> Any:
        import dataclasses as _dc

        return _dc.replace(
            super().replay_runner(_engine_id, profile=profile),
            lo_ops=self._ops,
        )


def _amendment_ops() -> list[Any]:
    return [
        _FakeOp(
            "section:2",
            _FakeOpSource(
                "2005/581",
                title="Laki testilain muuttamisesta",
                enacted="2005-07-01",
                effective="2005-01-01",
            ),
        ),
        _FakeOp(
            "section:3",
            _FakeOpSource(
                "2010/700",
                title="Laki testilain 3 §:n muuttamisesta",
                enacted="2010-06-01",
                effective="2010-01-01",
            ),
        ),
    ]


def test_amendment_transition_attributes_to_amending_act(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change made by an amending act names THAT act, not the base work."""
    out = tmp_path / "attrib"
    _export_with_adapter(_AmendmentAdapter(_amendment_ops()), out, monkeypatch)
    trace = _read_layer(out / "trace" / "trace.jsonl")
    transitions = {
        (t["object"]["effective_date"], t["object"]["target_address"]): t["object"][
            "source_refs"
        ]
        for t in trace
        if t["object"].get("schema") == "lawvm.certified_tree_transition.v1"
    }
    # section:2's 2005 amendment attributes to act 2005/581 (NOT the base work).
    assert transitions[("2005-01-01", "section:2")] == ["farchive:fi:work:581/2005"]
    assert "farchive:fi:work:1/2000" not in transitions[("2005-01-01", "section:2")]


def test_genesis_transition_attributes_to_base_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commencement (genesis) transition attributes to the base/initial work."""
    out = tmp_path / "genesis"
    _export_with_adapter(_AmendmentAdapter(_amendment_ops()), out, monkeypatch)
    trace = _read_layer(out / "trace" / "trace.jsonl")
    transitions = {
        (t["object"]["effective_date"], t["object"]["target_address"]): t["object"][
            "source_refs"
        ]
        for t in trace
        if t["object"].get("schema") == "lawvm.certified_tree_transition.v1"
    }
    # section:1 first appears at commencement (2000-01-01), no amending op → base.
    assert transitions[("2000-01-01", "section:1")] == ["farchive:fi:work:1/2000"]


def test_distinct_amending_acts_distinct_source_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each distinct amending act → one source_artifact object with canonical id."""
    out = tmp_path / "arts"
    _export_with_adapter(_AmendmentAdapter(_amendment_ops()), out, monkeypatch)
    base_rows = _read_layer(out / "base" / "base.jsonl")
    arts = [
        r["object"]
        for r in base_rows
        if r["object"].get("schema") == "lawvm.source_artifact.v1"
    ]
    by_id = {a["canonical_id"]: a for a in arts}
    # The base statute + the two distinct amending acts (canonical num/year ids).
    assert by_id["1/2000"]["kind"] == "statute"
    assert by_id["581/2005"]["kind"] == "amendment"
    assert by_id["700/2010"]["kind"] == "amendment"
    # Titles carried from the amending op's source provenance (not fabricated).
    assert by_id["581/2005"]["title"] == "Laki testilain muuttamisesta"
    assert by_id["581/2005"]["date"] == "2005-07-01"
    # Distinct acts → distinct content-addressed objects.
    hashes = {r["object_hash"] for r in base_rows if r["object"].get("schema") == "lawvm.source_artifact.v1"}
    assert len(hashes) == 3


def test_unknown_act_transition_attributes_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change with NO identifiable amending op attributes to base — no fabrication.

    With NO ops at all, every transition (including the 2005 section:2 change and
    the 2010 section:3 insert) attributes honestly to the base work, never to a
    fabricated act; and only the base statute source_artifact is emitted.
    """
    out = tmp_path / "honest"
    _export_with_adapter(_AmendmentAdapter([]), out, monkeypatch)
    trace = _read_layer(out / "trace" / "trace.jsonl")
    for t in trace:
        ob = t["object"]
        if ob.get("schema") != "lawvm.certified_tree_transition.v1":
            continue
        assert ob["source_refs"] == ["farchive:fi:work:1/2000"], ob
    base_rows = _read_layer(out / "base" / "base.jsonl")
    arts = [r["object"] for r in base_rows if r["object"].get("schema") == "lawvm.source_artifact.v1"]
    assert len(arts) == 1 and arts[0]["kind"] == "statute"


def test_attributed_pack_integrity_valid_certification_uncomputed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real attribution does not substitute for certification proof inputs."""
    out = tmp_path / "valid"
    _export_with_adapter(_AmendmentAdapter(_amendment_ops()), out, monkeypatch)
    verdict = check_pack(load_pack_for_check(out), mode=CheckMode.AUDIT)
    assert verdict.integrity is IntegrityVerdict.VALID, [
        v.to_canonical_dict() for v in verdict.violations
    ]
    assert (
        verdict.top_line_verdict()
        is TopLineVerdict.CERTIFICATION_NOT_COMPUTED
    ), verdict.to_canonical_dict()


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #


def _read_layer(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _assert_no_forbidden_keys(obj: Any, forbidden: set[str], where: Path) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            assert key not in forbidden, f"forbidden dense key {key!r} in {where}"
            _assert_no_forbidden_keys(value, forbidden, where)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_forbidden_keys(item, forbidden, where)


def test_exporter_module_has_no_sqlite_import() -> None:
    """The exporter must not depend on sqlite3 (the dense escape hatch)."""
    src = Path(exporter_mod.__file__).read_text(encoding="utf-8")
    assert "import sqlite3" not in src


# Source admission is tested through the actual producer and retained consumer;
# only the replay/materialization seam is controlled by these fixtures.
def _source_tree(*children: IRNode, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind("body"), text=text, children=children)


def _source_node(kind: str, label: str | None = None, text: str = "", *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind(kind), label=label, text=text, children=children)


def _install_source_trees(monkeypatch, trees: tuple[IRNode, ...]) -> list[str]:
    calls: list[str] = []
    adapter = _FakeAdapter()
    dates = _fake_bundle().change_dates[:len(trees)]

    def replay(_engine_id, *, profile):
        calls.append("replay")
        return dataclasses.replace(_fake_bundle(), change_dates=dates)

    def materialize(_bundle, date, _cache):
        calls.append(date)
        return trees[dates.index(date)]

    monkeypatch.setattr(adapter, "replay_runner", replay)
    adapter.tree_materializer = materialize
    monkeypatch.setattr(
        "lawvm.substrate.transition_graph_jurisdictions.transition_graph_adapter_for_jurisdiction",
        lambda _j: adapter,
    )
    return calls


def _pack_bytes(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_sparse_source_admission_refuses_loss_and_coarse_pack_retains_original(monkeypatch, tmp_path) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError
    from tests.substrate.viewer_path_reconstruct import reconstruct_new

    root = _source_tree(_source_node("section", "1", "lead", _source_node("subsection", "1", "child")))
    calls = _install_source_trees(monkeypatch, (root,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        export_work_pack("1/2000", tmp_path / "fine", quiet=True)
    assert not (tmp_path / "fine").exists()
    result = export_work_pack("1/2000", tmp_path / "coarse", granularity="section", quiet=True)
    assert result.out_dir == str(tmp_path / "coarse")
    assert reconstruct_new(tmp_path / "coarse", "2000-01-01") == {"section:1": "lead child"}
    verdict = check_pack(load_pack_for_check(tmp_path / "coarse"), mode=CheckMode.BROWSE)
    assert verdict.integrity is IntegrityVerdict.VALID
    assert verdict.certification is CertificationVerdict.NOT_COMPUTED
    assert calls == ["replay", "2000-01-01", "replay", "2000-01-01"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["coarse"]


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("late", [False, True])
def test_sparse_refusal_preserves_destination_and_closes_streams(monkeypatch, tmp_path, existing, late) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    good = _source_tree(_section("1", "original"))
    bad = _source_tree(_source_node("section", "1", "lead", _source_node("subsection", "1", "child")))
    out = tmp_path / "pack"
    if existing:
        _install_source_trees(monkeypatch, (good,))
        export_work_pack("1/2000", out, quiet=True)
    before = _pack_bytes(out)
    calls = _install_source_trees(monkeypatch, (good, bad) if late else (bad,))
    opened = []
    original_init = exporter_mod._LayerWriter.__init__

    def capture(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(exporter_mod._LayerWriter, "__init__", capture)
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        export_work_pack("1/2000", out, quiet=True)
    assert _pack_bytes(out) == before
    assert out.exists() is existing
    assert calls == ["replay", "2000-01-01"] + (["2005-01-01"] if late else [])
    assert opened and all(writer._fh.closed for writer in opened)
    assert sorted(p.name for p in tmp_path.iterdir()) == (["pack"] if existing else [])


def test_sparse_partial_writer_initialization_releases_opened_files(monkeypatch, tmp_path) -> None:
    _install_source_trees(monkeypatch, (_source_tree(_section("1", "original")),))
    opened = []
    original_init = exporter_mod._LayerWriter.__init__

    def fail_third(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)
        if len(opened) == 3:
            raise OSError("writer initialization failed")

    monkeypatch.setattr(exporter_mod._LayerWriter, "__init__", fail_third)
    with pytest.raises(OSError, match="writer initialization failed"):
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)
    assert len(opened) == 3
    assert all(writer._fh.closed for writer in opened)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("same_text", [True, False])
def test_sparse_selected_coordinate_collision_refuses(monkeypatch, tmp_path, same_text) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    root = _source_tree(
        _source_node("section", "1", "", _source_node("subsection", "1", "first")),
        _section("1/subsection:1", "first" if same_text else "second"),
    )
    _install_source_trees(monkeypatch, (root,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_address_collision"):
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("kind,text", [("content", " \n\t"), ("num", "1 §"), ("heading", "Heading")])
def test_sparse_unrepresented_source_channel_refuses(monkeypatch, tmp_path, kind, text) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    root = _source_tree(_source_node("section", "1", "", _source_node(kind, text=text), _source_node("subsection", "1", "child")))
    _install_source_trees(monkeypatch, (root,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)


def test_sparse_root_prose_has_no_invented_address(monkeypatch, tmp_path) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    _install_source_trees(monkeypatch, (_source_tree(_section("1", "child"), text="root prose"),))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)


@pytest.mark.parametrize("delimiter", ["\x00", "\x01", "\x02"])
@pytest.mark.parametrize("field", ["label", "text", "nested_text"])
def test_sparse_frozen_hash_domain_refuses(monkeypatch, tmp_path, delimiter, field) -> None:
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    section = _source_node("section", "1" + delimiter if field == "label" else "1", "unsafe" + delimiter if field == "text" else "", _source_node("content", text="nested" + delimiter if field == "nested_text" else "ordinary"))
    _install_source_trees(monkeypatch, (_source_tree(section),))
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)


def test_sparse_slice_does_not_claim_unselected_ancestor_prose(monkeypatch, tmp_path) -> None:
    from tests.substrate.viewer_path_reconstruct import reconstruct_new

    root = _source_tree(_source_node("section", "1", "outside", _source_node("subsection", "1", "ordinary é 😀\nchild")))
    _install_source_trees(monkeypatch, (root,))
    out = tmp_path / "pack"
    export_work_pack("1/2000", out, slice_prefix="section:1/subsection:1", quiet=True)
    assert reconstruct_new(out, "2000-01-01") == {"section:1/subsection:1": "ordinary é 😀\nchild"}


def test_sparse_guard_disabled_exposes_omitted_source(monkeypatch, tmp_path) -> None:
    from lawvm.substrate import transition_graph_replay as replay
    from tests.substrate.viewer_path_reconstruct import reconstruct_new

    root = _source_tree(_source_node("section", "1", "lead", _source_node("subsection", "1", "child")))
    _install_source_trees(monkeypatch, (root,))
    monkeypatch.setattr(replay, "admitted_covering_units", replay.covering_units)
    out = tmp_path / "pack"
    export_work_pack("1/2000", out, quiet=True)
    assert reconstruct_new(out, "2000-01-01") == {"section:1/subsection:1": "child"}
    assert check_pack(load_pack_for_check(out), mode=CheckMode.BROWSE).integrity is IntegrityVerdict.VALID


def test_sparse_entry_no_longer_imports_raw_selector(monkeypatch, tmp_path) -> None:
    # The canonical admission still legitimately uses the historical proposer;
    # remove only the predecessor name at the exporter import cut.
    import builtins
    original_import = builtins.__import__

    def no_raw_exporter_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "lawvm.substrate.transition_graph_replay" and "covering_units" in fromlist:
            raise AssertionError("exporter raw selector predecessor reached")
        return original_import(name, globals, locals, fromlist, level)

    _install_source_trees(monkeypatch, (_source_tree(_section("1", "ordinary")),))
    monkeypatch.setattr(builtins, "__import__", no_raw_exporter_import)
    out = tmp_path / "pack"
    export_work_pack("1/2000", out, quiet=True)
    assert check_pack(load_pack_for_check(out), mode=CheckMode.BROWSE).integrity is IntegrityVerdict.VALID


@pytest.mark.parametrize("storage_codec", ["identity", "zstd"])
def test_sparse_supported_wire_parity_and_single_close(monkeypatch, tmp_path, storage_codec) -> None:
    from lawvm.substrate import transition_graph_replay as replay
    from lawvm.substrate import codec

    if storage_codec == "zstd" and not codec.zstd_available():
        pytest.skip("zstandard library not installed")
    calls = _install_source_trees(monkeypatch, tuple(_tree_for_date(None, date, None) for date in _fake_bundle().change_dates))
    closed = []
    original_close = exporter_mod._LayerWriter.close

    def close_once(self):
        assert self not in closed
        closed.append(self)
        original_close(self)

    monkeypatch.setattr(exporter_mod._LayerWriter, "close", close_once)
    current = export_work_pack("1/2000", tmp_path / "current", storage_codec=storage_codec, quiet=True)
    assert len(closed) == len(exporter_mod._FILLED_LAYERS)
    assert all(writer._fh.closed for writer in closed)
    assert calls == ["replay", *_fake_bundle().change_dates]
    monkeypatch.setattr(replay, "admitted_covering_units", replay.covering_units)
    legacy = export_work_pack("1/2000", tmp_path / "legacy", storage_codec=storage_codec, quiet=True)
    assert current.pack_id == legacy.pack_id
    current_bytes = _pack_bytes(tmp_path / "current")
    legacy_bytes = _pack_bytes(tmp_path / "legacy")
    # Only the existing hash-excluded wall clock in manifest provenance can differ.
    current_manifest = json.loads(current_bytes.pop("manifest.json"))
    legacy_manifest = json.loads(legacy_bytes.pop("manifest.json"))
    current_manifest["object"]["provenance"].pop("created_at")
    legacy_manifest["object"]["provenance"].pop("created_at")
    assert current_manifest["object"] == legacy_manifest["object"]
    assert current_bytes == legacy_bytes
    assert check_pack(load_pack_for_check(tmp_path / "current"), mode=CheckMode.BROWSE).integrity is IntegrityVerdict.VALID


def test_sparse_successful_replacement_returns_published_destination(monkeypatch, tmp_path) -> None:
    from tests.substrate.viewer_path_reconstruct import reconstruct_new

    out = tmp_path / "pack"
    _install_source_trees(monkeypatch, (_source_tree(_section("1", "before")),))
    first = export_work_pack("1/2000", out, quiet=True)
    _install_source_trees(monkeypatch, (_source_tree(_section("1", "after")),))
    second = export_work_pack("1/2000", out, quiet=True)
    assert first.pack_id != second.pack_id
    assert second.out_dir == str(out)
    assert reconstruct_new(out, "2000-01-01") == {"section:1": "after"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pack"]


@pytest.mark.parametrize("text,rendered", [("", ""), (" \n\t", ""), ("ordinary é 😀\nchild", "ordinary é 😀\nchild")])
def test_sparse_supported_source_text_projection(monkeypatch, tmp_path, text, rendered) -> None:
    from tests.substrate.viewer_path_reconstruct import reconstruct_new

    _install_source_trees(monkeypatch, (_source_tree(_section("1", text)),))
    out = tmp_path / "pack"
    export_work_pack("1/2000", out, quiet=True)
    # Existing text-leaf projection omits whitespace-only prose; admission
    # qualifies original subtree selection, not raw-text rendering equality.
    assert reconstruct_new(out, "2000-01-01") == {"section:1": rendered}
    assert check_pack(load_pack_for_check(out), mode=CheckMode.BROWSE).integrity is IntegrityVerdict.VALID


@pytest.mark.parametrize("finalized", [False, True])
def test_sparse_finalize_failure_aborts_remaining_streams_once(monkeypatch, tmp_path, finalized) -> None:
    from lawvm.substrate import codec

    if not codec.zstd_available():
        pytest.skip("zstandard library not installed")
    _install_source_trees(monkeypatch, (_source_tree(_section("1", "ordinary")),))
    out = tmp_path / "pack"
    out.mkdir()
    (out / "prior").write_bytes(b"independent previous generation")
    before = _pack_bytes(out)
    opened = []
    finalized_calls = []
    original_init = exporter_mod._LayerWriter.__init__
    original_close = exporter_mod._LayerWriter.close

    def capture(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    def fail_close(self):
        finalized_calls.append(self)
        if finalized:
            original_close(self)
        raise OSError("finalization failed")

    monkeypatch.setattr(exporter_mod._LayerWriter, "__init__", capture)
    monkeypatch.setattr(exporter_mod._LayerWriter, "close", fail_close)
    with pytest.raises(OSError, match="finalization failed"):
        export_work_pack("1/2000", out, storage_codec="zstd", quiet=True)
    assert len(finalized_calls) == 1
    assert all(writer._fh.closed for writer in opened)
    assert _pack_bytes(out) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pack"]


def test_sparse_release_failure_still_releases_every_earlier_stream(monkeypatch, tmp_path) -> None:
    """A failing release of the newest stream does not skip the earlier ones.

    The failure propagates with the export failure as its context, as stacked
    ``with`` blocks and ``ExitStack`` do; nothing is suppressed.
    """
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    bad = _source_tree(_source_node("section", "1", "lead", _source_node("subsection", "1", "child")))
    _install_source_trees(monkeypatch, (bad,))
    opened = []
    released = []
    original_init = exporter_mod._LayerWriter.__init__
    original_abort = exporter_mod._LayerWriter.abort

    def capture(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    def abort_newest_fails(self):
        released.append(self)
        original_abort(self)
        if self is opened[-1]:
            raise OSError("newest release failed")

    monkeypatch.setattr(exporter_mod._LayerWriter, "__init__", capture)
    monkeypatch.setattr(exporter_mod._LayerWriter, "abort", abort_newest_fails)
    with pytest.raises(OSError, match="newest release failed") as raised:
        export_work_pack("1/2000", tmp_path / "pack", quiet=True)
    assert type(raised.value.__context__) is TransitionGraphProjectionError
    assert len(opened) == len(exporter_mod._FILLED_LAYERS)
    assert released == list(reversed(opened))
    assert all(writer._fh.closed for writer in opened)
    assert list(tmp_path.iterdir()) == []
