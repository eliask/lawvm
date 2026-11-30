"""Tests for UK structural review dump (lawvm structural-review -j uk --dump).

Unit tests (no archive required):
  - Per-EID classifier on synthetic {eid:text} maps
  - Bucket grouping
  - Compact mode rendering
  - Section filter

Integration tests (require data/uk_legislation.farchive):
  - dump_uk_statute for ukpga/1978/30 returns non-empty output with expected
    structure (statute id in header, at least one divergence marker, no 'same'
    nodes when compact=True)
"""
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.tools.uk_structural_review import (
    _CLASS_ONLY_ORACLE,
    _CLASS_ONLY_REPLAY,
    _CLASS_SAME,
    _CLASS_TEXT_DIFF,
    _bucket_eid,
    _classify_eids,
    _coordinate_guarded_comparison,
    _build_causal_node_evidence,
    _keeper_pit_date,
    _normalize_text,
    _render_diff,
)
from lawvm.tools.uk_structural_comparison_v2 import compare_snapshots, snapshot_from_ir
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminal,
    UKApplyTerminalStatus,
    UKEffectBindingStatus,
    UKEffectOperationBinding,
)
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurabilityStatus,
    UKCoordinateDimension,
    UKCoordinateDimensionName,
    UKCoordinateDimensionStatus,
    UKEffectCheckpoint,
    UKEffectCheckpointKind,
    UKKeeperManifestation,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
)

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _review_coordinate() -> UKLegalStateCoordinate:
    def dimension(name: UKCoordinateDimensionName, value: str = "") -> UKCoordinateDimension:
        return UKCoordinateDimension(
            name=name,
            status=(
                UKCoordinateDimensionStatus.RESOLVED
                if name
                in {
                    UKCoordinateDimensionName.LEGAL_AS_OF,
                    UKCoordinateDimensionName.SOURCE_CUTOFF,
                }
                else UKCoordinateDimensionStatus.NOT_APPLICABLE
            ),
            value=value
            if name
            in {
                UKCoordinateDimensionName.LEGAL_AS_OF,
                UKCoordinateDimensionName.SOURCE_CUTOFF,
            }
            else "",
            evidence_refs=(f"test:{name.value}",),
        )

    return UKLegalStateCoordinate(
        statute_id="ukpga/test/review",
        legal_as_of=dimension(UKCoordinateDimensionName.LEGAL_AS_OF, "2026-01-01"),
        extent=dimension(UKCoordinateDimensionName.EXTENT),
        application=dimension(UKCoordinateDimensionName.APPLICATION),
        purpose=dimension(UKCoordinateDimensionName.PURPOSE),
        savings=dimension(UKCoordinateDimensionName.SAVINGS),
        expiry=dimension(UKCoordinateDimensionName.EXPIRY),
        prospective=dimension(UKCoordinateDimensionName.PROSPECTIVE),
        source_cutoff=dimension(UKCoordinateDimensionName.SOURCE_CUTOFF, "2026-02-01"),
        effect_checkpoint=UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff="2026-02-01",
        ),
        keeper_manifestation=UKKeeperManifestation(
            kind=UKKeeperManifestationKind.LATEST_REVISED,
            locator="https://example.test/latest.xml",
            digest="b" * 64,
            legal_as_of="",
            effect_checkpoint=UKEffectCheckpointKind.APPLIED_ONLY,
            outstanding_unapplied_effects=False,
        ),
    )

# ---------------------------------------------------------------------------
# Unit: _normalize_text
# ---------------------------------------------------------------------------

def test_normalize_text_lowercases_and_strips_punctuation() -> None:
    assert _normalize_text("Hello, World!") == "hello world"
    assert _normalize_text("  foo   bar  ") == "foo bar"
    assert _normalize_text("section 1(2)(a)") == "section 12a"

def test_normalize_text_empty() -> None:
    assert _normalize_text("") == ""

def test_coordinate_guard_blocks_rows_when_keeper_coordinate_is_missing() -> None:
    statute = IRStatute(
        statute_id="ukpga/test/review",
        title="Review",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),),
        ),
    )
    snapshot = snapshot_from_ir(statute)
    result = _coordinate_guarded_comparison(
        snapshot,
        snapshot,
        replay_coordinate=_review_coordinate(),
        oracle_coordinate=None,
        commensurability=None,
    )

    assert result is not None
    assert result.comparable is False
    assert result.rows == ()

def test_structural_review_production_path_blocks_wrong_enacted_manifestation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A locator mismatch is rejected before an enacted body enters replay."""

    import farchive

    from lawvm.tools import uk_replay
    from lawvm.tools.uk_structural_review import dump_uk_statute

    body = b"""<?xml version=\"1.0\"?>
<Legislation xmlns=\"http://www.legislation.gov.uk/namespaces/legislation\"
    NumberOfProvisions=\"1\">
  <Body><P1 id=\"section-1\"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    class _FakeArchive:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> "_FakeArchive":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get(self, _locator: str) -> bytes:
            return body

        def locators(self, *_patterns: str) -> tuple[str, ...]:
            return ()

    archive_path = tmp_path / "fake.farchive"
    archive_path.touch()
    monkeypatch.setattr(farchive, "Farchive", _FakeArchive)
    monkeypatch.setattr(
        uk_replay,
        "_archive_url_for_statute",
        lambda statute_id, *, pit_date, enacted: (
            f"https://example.test/{statute_id}/data.xml"
        ),
    )

    output = dump_uk_statute("ukpga/test", db_path=archive_path)

    assert "SOURCE_BLOCKED" in output
    assert "wrong_manifestation" in output

@pytest.mark.parametrize(
    ("jurisdiction", "options", "message"),
    [
        ("uk", ["--replay-only"], "UK structural review supports --dump"),
        ("uk", ["--dump", "--oracle-only"], "UK structural review supports --dump"),
        ("uk", ["--stats"], "UK structural review supports --dump"),
        ("ee", ["--dump"], "Structural review for ee is unavailable"),
    ],
)
def test_structural_review_only_runs_modes_owned_by_the_selected_jurisdiction(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    jurisdiction: str, options: list[str], message: str,
) -> None:
    from lawvm.tools import cli

    monkeypatch.setattr("sys.argv", ["lawvm", "structural-review", "-j", jurisdiction, "ukpga/1860/106", *options])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    streams = capsys.readouterr()
    assert streams.out == ""
    assert message in streams.err


def test_coordinate_guard_runs_rows_only_for_matching_exact_coordinates() -> None:
    statute = IRStatute(
        statute_id="ukpga/test/review",
        title="Review",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),),
        ),
    )
    snapshot = snapshot_from_ir(statute)
    coordinate = _review_coordinate()
    result = _coordinate_guarded_comparison(
        snapshot,
        snapshot,
        replay_coordinate=coordinate,
        oracle_coordinate=coordinate,
        commensurability=None,
    )

    assert result is not None
    assert result.comparable is True
    assert result.rows

def test_coordinate_guard_production_path_blocks_wrong_snapshot_subject() -> None:
    """The structural-review seam keeps an exact coordinate bound to its work."""

    statute = IRStatute(
        statute_id="ukpga/test/review",
        title="Review",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),),
        ),
    )
    replay_snapshot = snapshot_from_ir(statute)
    oracle_snapshot = snapshot_from_ir(
        replace(statute, statute_id="ukpga/other/99")
    )
    coordinate = _review_coordinate()

    result = _coordinate_guarded_comparison(
        replay_snapshot,
        oracle_snapshot,
        replay_coordinate=coordinate,
        oracle_coordinate=coordinate,
        commensurability=None,
    )

    assert result is not None
    assert result.commensurability.status is UKCheckpointCommensurabilityStatus.NON_COMMENSURATE
    assert "snapshot_statute_id" in result.commensurability.mismatched_dimensions
    assert result.rows == ()

def test_causal_join_canonicalizes_body_root_and_keeps_terminal_reason() -> None:
    """The production evidence join binds rootless body ops to rooted rows."""

    before = IRStatute(
        statute_id="ukpga/test/review",
        title="Review",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    after = replace(
        before,
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),),
        ),
    )
    operation = LegalOperation(
        op_id="op-1",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            selector=TextSelector(match_text="old"),
            replacement="new",
            kind=TextPatchKindEnum.REPLACE,
        ),
    )
    binding = UKEffectOperationBinding(
        op_id="op-1",
        effect_digest=None,
        effect_id=None,
        binding_status=UKEffectBindingStatus.MISSING,
        reason_code="uk_effect_operation_binding_effect_missing",
        candidate_count=0,
    )
    terminal = UKApplyTerminal(
        input_index=0,
        op_id="op-1",
        terminal_status=UKApplyTerminalStatus.NO_WRITE,
        before_root="sha256:" + "a" * 64,
        after_root="sha256:" + "a" * 64,
        reason_code="uk_apply_terminal_no_write",
    )

    rows = compare_snapshots(snapshot_from_ir(before), snapshot_from_ir(after))
    evidence = _build_causal_node_evidence(
        statute_id=before.statute_id,
        ops=(operation,),
        effect_bindings=(binding,),
        apply_terminals=(terminal,),
        write_audits=(),
        mutation_events=(),
        rows=rows,
    )

    section_evidence = next(
        item for item in evidence if item.key.address.leaf_kind() == "section"
    )
    assert section_evidence.key.address.root == "body"
    assert section_evidence.operation_ids == ("op-1",)
    assert section_evidence.apply_terminals == (terminal,)
    assert section_evidence.finding_ids == (
        "uk_effect_operation_binding_effect_missing",
        "uk_apply_terminal_no_write",
    )

def test_keeper_pit_date_uses_its_own_typed_date() -> None:
    coordinate = _review_coordinate()
    pit = replace(
        coordinate,
        keeper_manifestation=replace(
            coordinate.keeper_manifestation,
            kind=UKKeeperManifestationKind.POINT_IN_TIME,
            legal_as_of="2026-01-01",
        ),
    )

    assert _keeper_pit_date(pit) == "2026-01-01"
    assert _keeper_pit_date(coordinate) is None

def test_keeper_pit_date_rejects_mismatch_instead_of_replaying_date() -> None:
    coordinate = _review_coordinate()
    mismatched = replace(
        coordinate,
        keeper_manifestation=replace(
            coordinate.keeper_manifestation,
            kind=UKKeeperManifestationKind.POINT_IN_TIME,
            legal_as_of="2025-12-31",
        ),
    )

    assert _keeper_pit_date(mismatched) is None

# ---------------------------------------------------------------------------
# Unit: _bucket_eid
# ---------------------------------------------------------------------------

def test_bucket_eid_section_family() -> None:
    assert _bucket_eid("section-1") == "section-1"
    assert _bucket_eid("section-1-2-a") == "section-1"
    assert _bucket_eid("section-23a-3") == "section-23a"

def test_bucket_eid_schedule() -> None:
    assert _bucket_eid("schedule-1-paragraph-2") == "schedule-1"
    assert _bucket_eid("schedule-1") == "schedule-1"

def test_bucket_eid_bare_type() -> None:
    assert _bucket_eid("section") == "section"

def test_bucket_eid_empty() -> None:
    assert _bucket_eid("") == ""

# ---------------------------------------------------------------------------
# Unit: _classify_eids
# ---------------------------------------------------------------------------

def _make_classify(
    replay_raw_texts: dict[str, str],
    oracle_norm_text_map: dict[str, str],
    replay_eids: set[str],
    oracle_eids: set[str],
) -> dict[str, dict]:
    """Helper: build a simple classification without normalization complexity."""
    # For unit tests: normalized == raw (we pick simple lowercase EIDs)
    return _classify_eids(
        replay_raw_texts=replay_raw_texts,
        oracle_norm_text_map=oracle_norm_text_map,
        replay_norm_set=frozenset(replay_eids),
        oracle_norm_set=frozenset(oracle_eids),
        replay_norm_to_raw={eid: eid for eid in replay_eids},
        # The synthetic EIDs are flat (no hierarchy) so they are all tree leaves;
        # mark them so text_diff classification is exercised.
        replay_leaf_eids=frozenset(replay_eids),
    )

def test_classify_only_replay() -> None:
    classified = _make_classify(
        replay_raw_texts={"section-1": "text one"},
        oracle_norm_text_map={},
        replay_eids={"section-1"},
        oracle_eids=set(),
    )
    assert classified["section-1"]["kind"] == _CLASS_ONLY_REPLAY
    assert classified["section-1"]["replay_text"] == "text one"
    assert classified["section-1"]["oracle_text"] == ""

def test_classify_only_oracle() -> None:
    classified = _make_classify(
        replay_raw_texts={},
        oracle_norm_text_map={"section-2": "oracle text two"},
        replay_eids=set(),
        oracle_eids={"section-2"},
    )
    assert classified["section-2"]["kind"] == _CLASS_ONLY_ORACLE
    assert classified["section-2"]["replay_text"] == ""
    assert classified["section-2"]["oracle_text"] == "oracle text two"

def test_classify_same() -> None:
    # replay raw text normalizes to same as oracle norm text
    classified = _make_classify(
        replay_raw_texts={"section-3": "Hello, World!"},
        # oracle stores already-normalized text: "hello world"
        oracle_norm_text_map={"section-3": "hello world"},
        replay_eids={"section-3"},
        oracle_eids={"section-3"},
    )
    assert classified["section-3"]["kind"] == _CLASS_SAME

def test_classify_text_diff() -> None:
    classified = _make_classify(
        replay_raw_texts={"section-4": "version A"},
        oracle_norm_text_map={"section-4": "version b"},
        replay_eids={"section-4"},
        oracle_eids={"section-4"},
    )
    assert classified["section-4"]["kind"] == _CLASS_TEXT_DIFF

def test_classify_text_diff_suppressed_for_container() -> None:
    # A node whose text differs but is NOT a tree leaf is a container: its
    # text is a subtree concatenation that the replay IR and oracle XML walk
    # differently, so the difference is tokenization noise, not a real divergence.
    classified = _classify_eids(
        replay_raw_texts={"section-4": "version A"},
        oracle_norm_text_map={"section-4": "version b"},
        replay_norm_set=frozenset({"section-4"}),
        oracle_norm_set=frozenset({"section-4"}),
        replay_norm_to_raw={"section-4": "section-4"},
        replay_leaf_eids=frozenset(),  # section-4 is a container here
    )
    assert classified["section-4"]["kind"] == _CLASS_SAME

def test_classify_mixed() -> None:
    classified = _make_classify(
        replay_raw_texts={
            "section-1": "only in replay",
            "section-3": "same text",
            "section-4": "replay version",
        },
        oracle_norm_text_map={
            "section-2": "only in oracle",
            "section-3": "same text",
            "section-4": "oracle version",
        },
        replay_eids={"section-1", "section-3", "section-4"},
        oracle_eids={"section-2", "section-3", "section-4"},
    )
    assert classified["section-1"]["kind"] == _CLASS_ONLY_REPLAY
    assert classified["section-2"]["kind"] == _CLASS_ONLY_ORACLE
    assert classified["section-3"]["kind"] == _CLASS_SAME
    assert classified["section-4"]["kind"] == _CLASS_TEXT_DIFF

# ---------------------------------------------------------------------------
# Unit: _render_diff -- compact mode
# ---------------------------------------------------------------------------

def test_render_diff_compact_omits_same() -> None:
    classified = {
        "section-1": {"kind": _CLASS_ONLY_REPLAY, "replay_text": "some text", "oracle_text": ""},
        "section-2": {"kind": _CLASS_SAME, "replay_text": "same", "oracle_text": "same"},
    }
    lines = _render_diff(classified, compact=True, section_filter=None)
    rendered = "\n".join(lines)
    assert "section-1" in rendered
    assert "+REPLAY" in rendered
    # compact mode: same node must not appear
    assert "section-2" not in rendered
    assert "=SAME" not in rendered

def test_render_diff_non_compact_includes_same() -> None:
    classified = {
        "section-1": {"kind": _CLASS_ONLY_REPLAY, "replay_text": "some text", "oracle_text": ""},
        "section-2": {"kind": _CLASS_SAME, "replay_text": "same", "oracle_text": "same"},
    }
    lines = _render_diff(classified, compact=False, section_filter=None)
    rendered = "\n".join(lines)
    assert "section-1" in rendered
    assert "section-2" in rendered
    assert "=SAME" in rendered

def test_render_diff_section_filter() -> None:
    classified = {
        "section-1": {"kind": _CLASS_ONLY_REPLAY, "replay_text": "text", "oracle_text": ""},
        "schedule-1-paragraph-1": {"kind": _CLASS_ONLY_ORACLE, "replay_text": "", "oracle_text": "oracle"},
    }
    lines = _render_diff(classified, compact=True, section_filter="schedule")
    rendered = "\n".join(lines)
    assert "schedule-1" in rendered
    assert "section-1" not in rendered

def test_render_diff_markers() -> None:
    classified = {
        "section-10": {"kind": _CLASS_ONLY_REPLAY, "replay_text": "replay text", "oracle_text": ""},
        "section-11": {"kind": _CLASS_ONLY_ORACLE, "replay_text": "", "oracle_text": "oracle text"},
        "section-12": {"kind": _CLASS_TEXT_DIFF, "replay_text": "replay v", "oracle_text": "oracle v"},
    }
    lines = _render_diff(classified, compact=True, section_filter=None)
    rendered = "\n".join(lines)
    assert "+REPLAY" in rendered
    assert "+ORACLE" in rendered
    assert "~DIFF" in rendered

# ---------------------------------------------------------------------------
# Integration: dump_uk_statute requires archive
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    not _DB_PATH.exists(),
    reason="uk_legislation.farchive not present — skipping live pipeline test",
)
@pytest.mark.slow
def test_dump_uk_statute_basic_ukpga_1978_30(monkeypatch, capsys) -> None:
    """The public UK dump reads the local enacted and oracle sources."""
    from lawvm.tools import cli, uk_structural_review

    monkeypatch.setattr(uk_structural_review, "_DEFAULT_DB", _DB_PATH)
    monkeypatch.setattr("sys.argv", ["lawvm", "structural-review", "-j", "uk", "ukpga/1978/30", "--dump", "--compact"])
    cli.main()
    result = capsys.readouterr().out
    assert "ukpga/1978/30" in result, "statute id must appear in header"
    assert "Source enacted: quality=" in result
    assert "Source oracle: quality=" in result

@pytest.mark.skipif(
    not _DB_PATH.exists(),
    reason="uk_legislation.farchive not present — skipping live pipeline test",
)
@pytest.mark.slow
def test_dump_uk_statute_contains_divergence_marker_ukpga_1978_30() -> None:
    """dump_uk_statute compact output must contain at least one divergence."""
    from lawvm.tools.uk_structural_review import dump_uk_statute

    result = dump_uk_statute("ukpga/1978/30", compact=True, db_path=_DB_PATH)
    has_divergence = (
        "+REPLAY" in result
        or "+ORACLE" in result
        or "~DIFF" in result
    )
    assert has_divergence, (
        "expected at least one divergence marker (+REPLAY, +ORACLE, or ~DIFF) "
        f"in compact dump for ukpga/1978/30; first 500 chars:\n{result[:500]}"
    )

@pytest.mark.skipif(
    not _DB_PATH.exists(),
    reason="uk_legislation.farchive not present — skipping live pipeline test",
)
@pytest.mark.slow
def test_dump_uk_statute_compact_has_no_same_nodes_ukpga_1978_30() -> None:
    """Compact mode must not contain '=SAME' (identical nodes are omitted)."""
    from lawvm.tools.uk_structural_review import dump_uk_statute

    result = dump_uk_statute("ukpga/1978/30", compact=True, db_path=_DB_PATH)
    assert "=SAME" not in result, (
        "compact mode must omit identical/same nodes but '=SAME' appeared in output"
    )

@pytest.mark.skipif(
    not _DB_PATH.exists(),
    reason="uk_legislation.farchive not present — skipping live pipeline test",
)
@pytest.mark.slow
def test_dump_uk_statute_can_emit_coordinate_blocked_causal_account() -> None:
    """The production review path emits an evidence account without guessing coordinates."""
    from lawvm.tools.uk_structural_review import dump_uk_statute

    accounts = []
    dump_uk_statute(
        "ukpga/1978/30",
        compact=True,
        db_path=_DB_PATH,
        divergence_account_out=accounts,
    )

    assert len(accounts) == 1
    assert accounts[0].accounting_complete is True
    assert accounts[0].comparable is False
    assert accounts[0].account_root
    assert accounts[0].source.requested_manifestation == "latest_revised"
    assert accounts[0].source.source_quality_tier is not None
    assert accounts[0].source.root_counts is not None
