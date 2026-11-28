"""Original-IR → maintained exporter → LocalService projection witnesses.

Replay/materialization are controlled seams, not a full source compilation or
corpus claim. No expected source text/population is derived from the selector.
"""

import itertools
import sqlite3
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from lawvm.api.domain import TimelineQuery
from lawvm.api.service import LocalService, LocalServiceConfig, SourceDocumentReader
from lawvm.api.profiles import adapter_for
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError, covering_units
from lawvm.tools import export_transition_graph as etg
from tests import test_fi_export_transition_graph as fixtures

DATES = ("2020-01-01", "2021-01-01", "2022-01-01")
WORK = "100/2010"


def _node(kind: str, label: str | None = None, text: str = "", *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind(kind), label=label, text=text, children=children)


def _body(*children: IRNode, text: str = "") -> IRNode:
    return _node("body", None, text, *children)


def _export(monkeypatch: pytest.MonkeyPatch, path: Path, trees: tuple[IRNode, ...], *, granularity: str = "subsection", bundle=None) -> None:
    getattr(fixtures.patched_engine, "__wrapped__")(monkeypatch)  # noqa: B009 - pytest exposes the fixture func here, stubs omit it
    original = trees[0]
    source_bundle = bundle or fixtures._make_bundle()
    result = SimpleNamespace(**vars(source_bundle.result))
    result.ctx = SimpleNamespace(**vars(result.ctx))
    result.ctx.base_ir = original
    captured = replace(source_bundle, result=result, change_dates=list(DATES[:len(trees)]))
    by_date = dict(zip(captured.change_dates, trees, strict=True))
    etg.export_transition_graph(
        WORK, path, quiet=True, granularity=granularity,
        replay_runner=lambda *args, **kwargs: captured,
        tree_materializer=lambda _bundle, date, _cache: by_date[date],
    )


def _service(path: Path) -> LocalService:
    source = SourceDocumentReader(adapter_for("fi"), locator_reader=lambda _locator: None, archive_locators=lambda _prefix: [])
    return LocalService(LocalServiceConfig(transition_dir=path.parent), source_reader=source)


@pytest.mark.parametrize("shapes", list(itertools.product(("absent", "flat", "container"), repeat=3)))
def test_actual_export_history_and_timeline_follow_checkpoint_shape(monkeypatch, tmp_path, shapes) -> None:
    def tree(shape):
        if shape == "absent":
            return _body()
        child = _node("content", text="source prose")
        if shape == "container":
            child = _node("subsection", "1", "", child)
        return _body(_node("section", "1", "", child))

    path = tmp_path / "shape.db"
    _export(monkeypatch, path, tuple(map(tree, shapes)))
    service = _service(path)
    history = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    timeline = service.timeline(TimelineQuery(statute_id=WORK, provision="section:1"))
    for date, shape in zip(DATES, shapes, strict=True):
        for versions in (history.versions, timeline.versions):
            active = [v for v in versions if v.effective <= date and (v.expires is None or date < v.expires)]
            assert len(active) == (shape != "absent")
        if shape != "absent":
            assert any(v.content == "source prose" and v.effective <= date and (v.expires is None or date < v.expires) for v in history.versions)


@pytest.mark.parametrize("location", ["own", "intro", "num", "heading", "wrapUp", "chapter", "whitespace", "root"])
def test_unrepresented_original_occurrence_refuses_without_replacing_destination(monkeypatch, tmp_path, location) -> None:
    subsection = _node("subsection", "1", "", _node("content", text="child source"))
    extras = () if location in {"own", "chapter", "root"} else (_node("content" if location == "whitespace" else location, text=" \t\n" if location == "whitespace" else "ancestor source"),)
    section = _node("section", "1", "own source" if location == "own" else "", *extras, subsection)
    root = _body(_node("chapter", "1", "chapter source", section)) if location == "chapter" else _body(section, text="root source" if location == "root" else "")
    path = tmp_path / "keep.db"
    path.write_bytes(b"existing database")
    path.with_suffix(".db.l2.json").write_bytes(b"existing sidecar")
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        _export(monkeypatch, path, (root,))
    assert path.read_bytes() == b"existing database"
    assert path.with_suffix(".db.l2.json").read_bytes() == b"existing sidecar"
    assert not list(tmp_path.glob(".lawvm-transition-*"))


def test_existing_coarse_profile_preserves_all_source_prose_and_child_query(monkeypatch, tmp_path) -> None:
    section = _node("section", "1", "lead", _node("num", text="1 §"), _node("heading", text="Heading"), _node("subsection", "1", "", _node("content", text="child")), _node("wrapUp", text="tail"))
    root = _body(section)
    path = tmp_path / "coarse.db"
    _export(monkeypatch, path, (root,), granularity="section")
    service = _service(path)
    full = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    child = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1/subsection:1")
    assert full.versions[0].content == "lead 1 § Heading child tail"
    assert child.versions[0].content == "child"
    assert child.versions[0].content_hash is None  # derived child hash isn't a stored key
    assert child.versions[0].transition_id is None  # parent delta isn't a child event
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT content_hash FROM active_at").fetchone()[0] == structural_subtree_hash(section)
    assert covering_units(root, granularity="section") == [("section:1", section)]


@pytest.mark.parametrize("same_text", [True, False])
def test_colliding_selected_original_occurrences_refuse(monkeypatch, tmp_path, same_text) -> None:
    root = _body(_node("section", "1", "", _node("subsection", "1", "first")), _node("section", "1/subsection:1", "first" if same_text else "second"))
    with pytest.raises(TransitionGraphProjectionError, match="covering_address_collision"):
        _export(monkeypatch, tmp_path / "collision.db", (root,))


@pytest.mark.parametrize("delimiter", ["\x00", "\x01", "\x02"])
@pytest.mark.parametrize("field", ["label", "text", "nested_text"])
def test_export_refuses_unsupported_frozen_hash_fields(monkeypatch, tmp_path, delimiter, field) -> None:
    root = _body(_node("section", "1" + delimiter if field == "label" else "1", "unsafe" + delimiter if field == "text" else "", _node("content", text="nested" + delimiter if field == "nested_text" else "ordinary")))
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        _export(monkeypatch, tmp_path / "unsafe.db", (root,))


@pytest.mark.parametrize("value", ["ordinary é 😀\n\r\t", " \t\n", ""])
def test_admitted_unicode_whitespace_and_legacy_hash_remain_exact(monkeypatch, tmp_path, value) -> None:
    section = _node("section", "1", "", _node("content", text=value))
    path = tmp_path / "valid.db"
    _export(monkeypatch, path, (_body(section),))
    result = _service(path).provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    assert result.versions[0].content == value
    assert result.versions[0].content_hash == structural_subtree_hash(section)


def test_fully_resealed_legacy_control_blob_refuses_at_actual_receiver(monkeypatch, tmp_path) -> None:
    path = tmp_path / "legacy.db"
    root = _body(_node("section", "1", "", _node("content", text="alpha"), _node("content", text="beta")))
    _export(monkeypatch, path, (root,))
    poisoned = _node("section", "1", "", _node("content", text="alpha\x01\x02content\x00\x00beta"))
    digest = structural_subtree_hash(poisoned)
    # Exact Core framing collision preserves every existing map/checkpoint/
    # initial/transition hash. This is a coherently committed unsafe legacy
    # artifact, not an unrelated broken-checkpoint refusal.
    assert digest == structural_subtree_hash(root.children[0])
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM content_blobs")
        conn.execute("INSERT INTO content_blobs VALUES (?, ?)", (digest, etg._subtree_json(poisoned)))
        conn.execute("UPDATE active_at SET content_hash = ?", (digest,))
        conn.execute("DELETE FROM meta WHERE key IN ('covering_admission_profile', 'chronology_profile', 'source_boundary_profile')")
    service = _service(path)
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        service.timeline(TimelineQuery(statute_id=WORK, provision="section:1"))


def test_ancestor_missing_is_uncertain_not_absent_and_exact_missing_is_unavailable(monkeypatch, tmp_path) -> None:
    path = tmp_path / "missing.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "", _node("paragraph", "a", "child"))),), granularity="section")
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM content_blobs")
    service = _service(path)
    with pytest.raises(TransitionGraphProjectionError, match="containing_blob_unavailable"):
        service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1/paragraph:a")
    exact = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    assert exact.versions and not exact.versions[0].content_available
    assert exact.note


def test_anchored_sparse_ordinal_and_transparent_wrappers(monkeypatch, tmp_path) -> None:
    first = _node("section", "1", "", _node("paragraph", "a", "first"))
    second = _node("section", "1", "", _node("intro", None, "", _node("paragraph", "a", "second one")), _node("intro", None, "", _node("paragraph", "a", "second two")))
    path = tmp_path / "ordinals.db"
    _export(monkeypatch, path, (_body(first, second),), granularity="section")
    service = _service(path)
    result = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1[ordinals:0=2]/paragraph:a[ordinals:1=2]")
    assert [v.content for v in result.versions] == ["second two"]


def test_duplicate_and_overlapping_rows_are_refused_before_reduction(monkeypatch, tmp_path) -> None:
    path = tmp_path / "overlap.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT date, address, content_hash, transition_id FROM active_at").fetchone()
        conn.execute("INSERT INTO active_at VALUES (?, ?, ?, ?)", (row[0], "section:1/subsection:1", row[2], row[3]))
    with pytest.raises(TransitionGraphProjectionError, match="covering_overlap"):
        _service(path).timeline(TimelineQuery(statute_id=WORK, provision="section:1"))


def test_source_inventory_survives_first_date_multiple_sources_and_no_net_checkpoint(monkeypatch, tmp_path) -> None:
    getattr(fixtures.patched_same_day_engine, "__wrapped__")(monkeypatch)  # noqa: B009 - pytest exposes the fixture func here, stubs omit it
    bundle = fixtures._make_same_day_bundle()
    original = bundle.result.ctx.base_ir
    op = bundle.lo_ops[0]
    second = SimpleNamespace(**vars(op))
    second.source = SimpleNamespace(**vars(op.source))
    second.source.statute_id = "841/2020"
    second.op_id = "second"
    no_net = SimpleNamespace(**vars(op))
    no_net.source = SimpleNamespace(**vars(op.source))
    no_net.source.statute_id = "842/2020"
    no_net.source.effective = "2021-05-01"  # outside checkpoint dates
    no_net.source.expires = "2021-06-01"
    no_net.op_id = "no-net"
    bundle = replace(bundle, lo_ops=[op, second, no_net], commencement_date=DATES[0])
    path = tmp_path / "inventory.db"
    _export(monkeypatch, path, (original, original), bundle=bundle)
    with sqlite3.connect(path) as conn:
        # The complete inventory must not consult the scalar predecessor or sidecar.
        conn.execute("UPDATE transitions SET source_id = 'poison'")
    path.with_suffix(".db.l2.json").unlink()
    service = _service(path)
    def retired_scalar_receiver(*args):
        raise AssertionError("retired scalar inventory receiver must not serve this query")
    monkeypatch.setattr(service._reader, "version_sources", retired_scalar_receiver)
    result = service.work_versions(WORK, jurisdiction="fi")
    assert result.commencement == DATES[0]
    assert [(v.kind, v.source_id) for v in result.versions if v.effective == DATES[0]] == [("original", None), ("amendment", "840/2020"), ("amendment", "841/2020")]
    assert ("2021-05-01", "amendment", "842/2020") in [(v.effective, v.kind, v.source_id) for v in result.versions]
    assert ("2021-06-01", "expiry", "842/2020") in [(v.effective, v.kind, v.source_id) for v in result.versions]
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE source_boundaries")
    with pytest.raises(TransitionGraphProjectionError, match="source_boundaries_unavailable"):
        _service(path).work_versions(WORK, jurisdiction="fi")


def test_legacy_has_unknown_commencement_and_only_its_scalar_source_approximation(monkeypatch, tmp_path) -> None:
    path = tmp_path / "legacy.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "original")), _body(_node("section", "1", "changed"))))
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM meta WHERE key IN ('chronology_profile', 'commencement_date', 'source_boundary_profile')")
    result = _service(path).work_versions(WORK, jurisdiction="fi")
    assert result.commencement is None
    assert all(v.kind != "original" for v in result.versions)


def test_delimiter_guard_is_live_against_actual_equal_root_source_loss(monkeypatch, tmp_path) -> None:
    from lawvm.substrate import transition_graph_replay as replay

    original = _body(_node("section", "1", "", _node("content", text="alpha"), _node("content", text="beta")))
    transferred = _body(_node("section", "1", "", _node("content", text="alpha\x01\x02content\x00\x00beta")))
    assert structural_subtree_hash(original.children[0]) == structural_subtree_hash(transferred.children[0])
    path = tmp_path / "collision.db"
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        _export(monkeypatch, path, (original, transferred))
    monkeypatch.setattr(replay, "check_structural_hash_field_domain", lambda *args, **kwargs: None)
    _export(monkeypatch, path, (original, transferred))
    result = _service(path).provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")
    # The disabled producer guard deduplicates away the changed original source.
    # Retained safe blob A also passes the API's still-enabled receiving guard.
    assert len(result.versions) == 1
    assert result.versions[0].content == "alpha beta"
    assert result.versions[0].expires is None


@pytest.mark.parametrize("replacement", ["missing", "wrong-profile", "wrong-species", "invalid-date"])
def test_declared_chronology_does_not_fallback_on_malformed_metadata(monkeypatch, tmp_path, replacement) -> None:
    import json

    path = tmp_path / "chronology.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "ordinary")),))
    with sqlite3.connect(path) as conn:
        if replacement == "missing":
            conn.execute("DELETE FROM meta WHERE key = 'commencement_date'")
        elif replacement == "wrong-profile":
            conn.execute("UPDATE meta SET value = ? WHERE key = 'chronology_profile'", (json.dumps("future"),))
        else:
            conn.execute("UPDATE meta SET value = ? WHERE key = 'commencement_date'", (json.dumps(True if replacement == "wrong-species" else "2020-02-31"),))
    with pytest.raises(TransitionGraphProjectionError, match="chronology_profile_unsupported|commencement_invalid"):
        _service(path).work_versions(WORK, jurisdiction="fi")


def test_containing_blob_root_is_bound_to_its_stored_coordinate(monkeypatch, tmp_path) -> None:
    path = tmp_path / "root-coordinate.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "", _node("paragraph", "a", "source"))),), granularity="section")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE active_at SET address = 'section:99'")
    with pytest.raises(TransitionGraphProjectionError, match="containing_blob_address_mismatch"):
        _service(path).provision_history(WORK, jurisdiction="fi", language="fi", address="section:99/paragraph:a")


def test_contained_observation_is_computed_once_per_unique_anchored_blob(monkeypatch, tmp_path) -> None:
    from lawvm.api import service as service_owner

    path = tmp_path / "reuse.db"
    root = _body(_node("section", "1", "", _node("paragraph", "a", "source")))
    _export(monkeypatch, path, (root, root, root), granularity="section")
    original = service_owner._TransitionGraphReader._contained_node
    original_hash = service_owner.structural_subtree_hash
    counts = {"resolution": 0, "hash": 0}

    def resolve(*args):
        counts["resolution"] += 1
        return original(*args)

    def hash_node(node):
        counts["hash"] += 1
        return original_hash(node)

    monkeypatch.setattr(service_owner._TransitionGraphReader, "_contained_node", staticmethod(resolve))
    monkeypatch.setattr(service_owner, "structural_subtree_hash", hash_node)
    history = _service(path).provision_history(WORK, jurisdiction="fi", language="fi", address="section:1/paragraph:a")
    assert [v.content for v in history.versions] == ["source"]
    assert counts == {"resolution": 1, "hash": 1}


def test_fi_runner_uses_one_resolved_profile_result(monkeypatch) -> None:
    from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile
    from lawvm.finland.transition_graph_replay import run_fi_transition_graph_replay

    calls = []
    def resolve(_timelines):
        calls.append("resolve")
        return "2020-07-01" if len(calls) == 1 else "2021-07-01"

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", lambda *args, **kwargs: SimpleNamespace(timelines={}, title="Source", findings=()))
    profile = replace(finland_transition_graph_export_profile(), commencement_date=resolve)
    bundle = run_fi_transition_graph_replay("2020/100", profile=profile)
    assert calls == ["resolve"]
    assert bundle.commencement_date == "2020-07-01"
    assert bundle.change_dates == ["2020-07-01"]


def test_actual_http_refusal_preserves_projection_diagnostic(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient
    from lawvm.api.app import create_app

    path = tmp_path / "http.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "", _node("paragraph", "a", "source"))),), granularity="section")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE active_at SET address = 'section:99'")
        conn.execute("DROP TABLE source_boundaries")
    with TestClient(create_app(_service(path))) as client:
        history = client.post("/v1/works/100-2010/provisions/history", json={"jurisdiction": "fi", "language": "fi", "address": "section:99/paragraph:a"})
        assert history.status_code == 422
        assert history.json()["rule_id"] == "transition_graph.containing_blob_address_mismatch"
        inventory = client.get("/v1/works/100-2010/versions", params={"jurisdiction": "fi"})
        assert inventory.status_code == 422
        assert inventory.json()["rule_id"] == "transition_graph.source_boundaries_unavailable"


@pytest.mark.parametrize("commencement", [True, "2020-02-31", "2020-12-31"])
def test_producer_rejects_invalid_declared_commencement_before_replacing_destination(monkeypatch, tmp_path, commencement) -> None:
    path = tmp_path / "keep.db"
    path.write_bytes(b"existing")
    bundle = replace(fixtures._make_bundle(), commencement_date=commencement)
    with pytest.raises(TransitionGraphProjectionError, match="commencement_invalid"):
        _export(monkeypatch, path, (_body(_node("section", "1", "source")),), bundle=bundle)
    assert path.read_bytes() == b"existing"


@pytest.mark.parametrize("value", [False, 0, [], {}])
def test_actual_api_rejects_falsey_non_string_blob_text(monkeypatch, tmp_path, value) -> None:
    import json
    from lawvm.api.service import ContentBlobUndecodable

    path = tmp_path / "text-species.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "", _node("content", text=""))),))
    with sqlite3.connect(path) as conn:
        digest, raw = conn.execute("SELECT content_hash, content_json FROM content_blobs").fetchone()
        node = json.loads(raw)
        node["children"][0]["text"] = value
        conn.execute("UPDATE content_blobs SET content_json=? WHERE content_hash=?", (json.dumps(node), digest))
    with pytest.raises(ContentBlobUndecodable, match="core.ir_json.text_shape"):
        _service(path).provision_history(WORK, jurisdiction="fi", language="fi", address="section:1")


def test_work_inventory_keeps_one_artifact_generation_during_atomic_reexport(monkeypatch, tmp_path) -> None:
    import os

    before = tmp_path / "before"
    after = tmp_path / "after"
    before.mkdir()
    after.mkdir()
    first = fixtures._make_same_day_bundle()
    op = first.lo_ops[0]
    second_op = SimpleNamespace(**vars(op))
    second_op.source = SimpleNamespace(**vars(op.source))
    second_op.source.statute_id = "841/2020"
    second_op.source.effective = DATES[1]
    first = replace(first, commencement_date=DATES[0])
    second = replace(first, lo_ops=[second_op], commencement_date=DATES[1])
    trees = (_body(_node("section", "1", "source")),) * 2
    _export(monkeypatch, before / "work.db", trees, bundle=first)
    _export(monkeypatch, after / "work.db", trees, bundle=second)
    service = _service(before / "work.db")
    reader = service._reader
    assert reader is not None
    original = reader._source_boundaries
    replaced = False

    def receive(conn, work):
        nonlocal replaced
        if not replaced:
            os.replace(after / "work.db", before / "work.db")
            replaced = True
        return original(conn, work)

    monkeypatch.setattr(service._reader, "_source_boundaries", receive)
    old = service.work_versions(WORK, jurisdiction="fi")
    assert old.commencement == DATES[0]
    assert [(v.effective, v.source_id) for v in old.versions if v.source_id] == [(DATES[0], "840/2020")]
    current = service.work_versions(WORK, jurisdiction="fi")
    assert current.commencement == DATES[1]
    assert [(v.effective, v.source_id) for v in current.versions if v.source_id] == [(DATES[1], "841/2020")]


def test_inventory_retains_checkpoint_rows_missing_from_legacy_date_metadata(monkeypatch, tmp_path) -> None:
    path = tmp_path / "checkpoint.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO checkpoints(date, address_prefix, tree_hash, active_node_count) SELECT '2021-01-01',address_prefix,tree_hash,active_node_count FROM checkpoints LIMIT 1")
    result = _service(path).work_versions(WORK, jurisdiction="fi")
    assert any(v.effective == "2021-01-01" and v.kind == "checkpoint" for v in result.versions)


def test_generic_original_wrapper_preserves_body_text_before_baseline_admission(monkeypatch, tmp_path) -> None:
    from lawvm.core.ir import IRStatute

    getattr(fixtures.patched_engine, "__wrapped__")(monkeypatch)  # noqa: B009 - pytest exposes the fixture func here, stubs omit it
    original = IRStatute(statute_id=WORK, title="Original", body=_body(text="original root-owned source"))
    bundle = replace(fixtures._make_bundle(), result=SimpleNamespace(base_ir=original), change_dates=[DATES[0]], lo_ops=[])
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        etg.export_transition_graph(
            WORK, tmp_path / "generic.db", quiet=True,
            replay_runner=lambda *args, **kwargs: bundle,
            # The later snapshot cannot redefine the original denominator.
            tree_materializer=lambda *args, **kwargs: _body(),
        )


def _exact_child_observation(conn, date, child, *, event=None, source="840/2020") -> None:
    """Supply one retained legacy observation, not a new producer frontier rule."""
    import json

    digest = structural_subtree_hash(child)
    conn.execute("DELETE FROM active_at WHERE date=?", (date,))
    if event is not None:
        conn.row_factory = sqlite3.Row
        row = dict(conn.execute("SELECT * FROM transitions LIMIT 1").fetchone())
        row.update(transition_id=event, effective_date=date, target_address="section:1/subsection:1", source_id=source,
                   pre_hash=digest, post_hash=digest, payload_hash=digest)
        columns = list(row)
        conn.execute("INSERT INTO transitions (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")", [row[name] for name in columns])
    conn.execute("INSERT INTO active_at VALUES (?,?,?,?)", (date, "section:1/subsection:1", digest, event))
    # Availability is deliberately controlled separately for the missing case.
    if event is not None:
        conn.execute("INSERT OR IGNORE INTO content_blobs VALUES (?,?)", (digest, json.dumps(child.to_jsonable_dict())))


def _child_observations(path):
    service = _service(path)
    history = service.provision_history(WORK, jurisdiction="fi", language="fi", address="section:1/subsection:1")
    timeline = service.timeline(TimelineQuery(statute_id=WORK, provision="section:1/subsection:1"))
    return history, timeline


def test_missing_exact_then_available_derived_observations_remain_distinct(monkeypatch, tmp_path) -> None:
    child = _node("subsection", "1", "", _node("content", text="same child"))
    root = _body(_node("section", "1", "parent lead", child))
    path = tmp_path / "missing-to-derived.db"
    _export(monkeypatch, path, (root, root, root), granularity="section")
    with sqlite3.connect(path) as conn:
        _exact_child_observation(conn, DATES[0], child)
    history, timeline = _child_observations(path)
    assert [(v.effective, v.expires) for v in history.versions] == [(DATES[0], DATES[1]), (DATES[1], None)]
    assert [(v.effective, v.expires) for v in timeline.versions] == [(DATES[0], DATES[1]), (DATES[1], None)]
    assert [(v.content, v.content_available) for v in history.versions] == [("", False), ("same child", True)]
    assert [v.content_hash for v in history.versions] == [structural_subtree_hash(child), None]
    assert [v.content_hash for v in timeline.versions] == [structural_subtree_hash(child), None]
    assert all(v.content_state == "live" for v in timeline.versions)
    assert structural_subtree_hash(child) in history.note


def test_derived_exact_event_derived_keeps_source_at_its_observation_date(monkeypatch, tmp_path) -> None:
    child = _node("subsection", "1", "", _node("content", text="same child"))
    root = _body(_node("section", "1", "parent lead", child))
    path = tmp_path / "derived-exact-derived.db"
    _export(monkeypatch, path, (root, root, root), granularity="section")
    with sqlite3.connect(path) as conn:
        _exact_child_observation(conn, DATES[1], child, event="later-exact")
    history, timeline = _child_observations(path)
    for versions in (history.versions, timeline.versions):
        assert [(v.effective, v.expires) for v in versions] == [(DATES[0], DATES[1]), (DATES[1], DATES[2]), (DATES[2], None)]
        assert [v.content_hash for v in versions] == [None, structural_subtree_hash(child), None]
        assert [v.transition_id for v in versions] == [None, "later-exact", None]
        assert [v.source_id for v in versions] == [None, "840/2020", None]
    assert all(v.content == "same child" and v.content_available for v in history.versions)
    assert not history.note


@pytest.mark.parametrize("earlier_event", [None, "earlier-exact"])
def test_same_mode_later_event_opens_interval_then_no_event_checkpoint_extends_it(monkeypatch, tmp_path, earlier_event) -> None:
    child = _node("subsection", "1", "", _node("content", text="same child"))
    root = _body(_node("section", "1", "parent lead", child))
    path = tmp_path / "same-mode-event.db"
    _export(monkeypatch, path, (root, root, root), granularity="section")
    with sqlite3.connect(path) as conn:
        _exact_child_observation(conn, DATES[0], child, event=earlier_event, source="840/2020")
        _exact_child_observation(conn, DATES[1], child, event="later-exact", source="841/2020")
        _exact_child_observation(conn, DATES[2], child)
    history, timeline = _child_observations(path)
    for versions in (history.versions, timeline.versions):
        assert [(v.effective, v.expires) for v in versions] == [(DATES[0], DATES[1]), (DATES[1], None)]
        assert [v.transition_id for v in versions] == [earlier_event, "later-exact"]
        assert [v.source_id for v in versions] == ["840/2020" if earlier_event else None, "841/2020"]
        assert all(v.content_hash == structural_subtree_hash(child) for v in versions)
    assert all(v.content == "same child" and v.content_available for v in history.versions)


def test_same_mode_original_event_coalesces_without_later_new_event(monkeypatch, tmp_path) -> None:
    child = _node("subsection", "1", "", _node("content", text="same child"))
    root = _body(_node("section", "1", "parent lead", child))
    path = tmp_path / "coalesced-original-event.db"
    _export(monkeypatch, path, (root, root, root), granularity="section")
    with sqlite3.connect(path) as conn:
        _exact_child_observation(conn, DATES[0], child, event="original-exact")
        for date in DATES[1:]:
            _exact_child_observation(conn, date, child)
    history, timeline = _child_observations(path)
    for versions in (history.versions, timeline.versions):
        assert [(v.effective, v.expires, v.transition_id) for v in versions] == [(DATES[0], None, "original-exact")]
    assert history.versions[0].content == "same child"
    assert history.versions[0].content_available


def test_derived_child_coalesces_across_parent_only_changes_without_claiming_parent_event(monkeypatch, tmp_path) -> None:
    child = _node("subsection", "1", "", _node("content", text="same child"))
    roots = tuple(_body(_node("section", "1", lead, child)) for lead in ("lead one", "lead two", "lead three"))
    path = tmp_path / "parent-only.db"
    _export(monkeypatch, path, roots, granularity="section")
    history, timeline = _child_observations(path)
    for versions in (history.versions, timeline.versions):
        assert [(v.effective, v.expires, v.content_hash, v.transition_id) for v in versions] == [(DATES[0], None, None, None)]
        assert versions[0].source_id is None
    assert history.versions[0].content == "same child"
    assert history.versions[0].content_available


@pytest.mark.parametrize("dates", [[True], [False], [0], [None], ["not-a-date"], ["2020-02-31"], ["2020-1-01"], ["20200101"], ["2020-W01-3"], ["２０２０-01-01"], ["0000-00-00"], ["2020-01-01", True], True, 0, {}, "not-a-date"])
def test_profiled_calendar_population_refuses_invalid_metadata_at_actual_consumers(monkeypatch, tmp_path, dates) -> None:
    import json

    path = tmp_path / "calendar.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='change_dates'", (json.dumps(dates),))
    service = _service(path)
    with pytest.raises(TransitionGraphProjectionError, match="transition_graph.change_dates_invalid"):
        service.work_versions(WORK, jurisdiction="fi")
    with pytest.raises(TransitionGraphProjectionError, match="transition_graph.change_dates_invalid"):
        service.work(WORK, "fi")
    with pytest.raises(TransitionGraphProjectionError, match="transition_graph.change_dates_invalid"):
        service.timeline(TimelineQuery(statute_id=WORK, provision="section:1"))


@pytest.mark.parametrize("dates", [["2022-02-28", "2020-01-01"], ["2020-02-29", "2022-02-28"], "2022-02-28"])
def test_profiled_calendar_population_accepts_real_dates_without_inferring_commencement(monkeypatch, tmp_path, dates) -> None:
    import json

    path = tmp_path / "calendar-valid.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='change_dates'", (json.dumps(dates),))
    result = _service(path).work_versions(WORK, jurisdiction="fi")
    expected = set(dates if isinstance(dates, list) else [dates]) | {"2015-01-01", "2020-01-01"}
    assert {v.effective for v in result.versions} == expected
    assert [v.effective for v in result.versions] == sorted(v.effective for v in result.versions)
    assert result.commencement is None
    assert all(v.kind != "original" for v in result.versions)


@pytest.mark.parametrize("metadata", ["absent", None, []])
@pytest.mark.parametrize("explicit_commencement", [False, True])
def test_optional_calendar_metadata_preserves_independent_rows_and_explicit_commencement(monkeypatch, tmp_path, metadata, explicit_commencement) -> None:
    import json

    path = tmp_path / "calendar-independent.db"
    bundle = replace(fixtures._make_bundle(), commencement_date=DATES[0] if explicit_commencement else None)
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),), bundle=bundle)
    with sqlite3.connect(path) as conn:
        if metadata == "absent":
            conn.execute("DELETE FROM meta WHERE key='change_dates'")
        else:
            conn.execute("UPDATE meta SET value=? WHERE key='change_dates'", (json.dumps(metadata),))
    result = _service(path).work_versions(WORK, jurisdiction="fi")
    assert {v.effective for v in result.versions} == {"2015-01-01", DATES[0]}
    assert result.commencement == (DATES[0] if explicit_commencement else None)
    assert [v.effective for v in result.versions if v.kind == "original"] == ([DATES[0]] if explicit_commencement else [])
    assert any(v.effective == "2015-01-01" and v.source_id == "12/2015" for v in result.versions)


def test_legacy_calendar_metadata_keeps_its_existing_approximation_route(monkeypatch, tmp_path) -> None:
    import json

    path = tmp_path / "legacy-calendar.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM meta WHERE key IN ('chronology_profile','source_boundary_profile')")
        conn.execute("UPDATE meta SET value=? WHERE key='change_dates'", (json.dumps([True]),))
    # Explicit malformed legacy approximation is unchanged by this bounded
    # new-profile admission; it is not a supported real-calendar claim.
    result = _service(path).work_versions(WORK, jurisdiction="fi")
    assert result.commencement is None
    assert any(v.effective == "True" and v.kind == "checkpoint" for v in result.versions)


@pytest.mark.parametrize("population", ["checkpoint", "source_boundary", "commencement"])
def test_profiled_calendar_other_population_uses_canonical_calendar_owner(monkeypatch, tmp_path, population) -> None:
    import json

    path = tmp_path / "canonical-calendar.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        if population == "checkpoint":
            conn.execute("UPDATE checkpoints SET date='２０２０-01-01'")
        elif population == "source_boundary":
            conn.execute("UPDATE source_boundaries SET boundary_date='２０１５-01-01' WHERE boundary_kind='effective'")
        else:
            conn.execute("UPDATE meta SET value=? WHERE key='commencement_date'", (json.dumps("２０２０-01-01"),))
    with pytest.raises(TransitionGraphProjectionError, match="checkpoint_date_invalid|source_boundary_invalid|commencement_invalid"):
        _service(path).work_versions(WORK, jurisdiction="fi")


def test_actual_http_calendar_refusal_is_named_and_not_a_partial_inventory(monkeypatch, tmp_path) -> None:
    import json
    from fastapi.testclient import TestClient
    from lawvm.api.app import create_app

    path = tmp_path / "calendar-http.db"
    _export(monkeypatch, path, (_body(_node("section", "1", "source")),))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='change_dates'", (json.dumps([True]),))
    with TestClient(create_app(_service(path))) as client:
        result = client.get("/v1/works/100-2010/versions", params={"jurisdiction": "fi"})
    assert result.status_code == 422
    assert result.json()["rule_id"] == "transition_graph.change_dates_invalid"
    assert "versions" not in result.json()
