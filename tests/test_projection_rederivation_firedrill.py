"""Fire-drill for D9 ``PROJECTION.REDERIVATION_DRIFT`` (guard-liveness).

The deciding guard is
``core.projection_rederivation_audit.assert_projection_rows_rederivable``.
Its production projection-row producer is
``tools.certificate_bundle.build_certificate_bundle``, which writes seam
wrapper rows to ``projections/seam_rows.jsonl``.

Two obligations stay separate:

* ``482/2024`` is a source-backed safety regression. The checked-arm
  writer refuses while replaying, before any seam row exists. That test
  does not call the projection audit and does not establish projection
  coverage. Native bundle capability for this statute stays unrecovered.

* ``1485/1994`` is a statute whose writer finishes a bundle on the current
  tip. Its tests load that bundle, run ``verify_bundle``, and drive the
  audit over the committed seam rows (clean arm and one hand-edited row).

Corpus absence skips through ``resolve_farchive_path``. A skip is an
unavailable source, not a passing projection drill.
"""
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from lawvm.core.projection_rederivation_audit import (
    PROJECTION_REDERIVATION_DRIFT,
    assert_projection_rows_rederivable,
)
from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentReceivingFindingCode,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.replay_entrypoint import (
    FinlandParentCompositionReceivingOutcomeRefusal,
)
from lawvm.tools.certificate_bundle import SEAM_HASH_EXCLUDED_MEMBERS

_FINLEX_ARCHIVE, _FINLEX_RULE = resolve_farchive_path("finlex.farchive")
_corpus_skip = pytest.mark.skipif(
    not _FINLEX_ARCHIVE.is_file(),
    reason=(
        "Finlex corpus archive is unavailable "
        f"({_FINLEX_ARCHIVE}; precedence {_FINLEX_RULE})"
    ),
)

# Canonical num/year ids. 482/2024's amending source 2025/368 is unresolved
# on the checked arm. 1485/1994 completes the writer on this tip.
_REFUSAL_STATUTE = "482/2024"
_REFUSAL_SOURCE = "2025/368"
_ROUND_TRIP_STATUTE = "1485/1994"


def _read_seam_rows(bundle_dir: Path) -> list[dict[str, Any]]:
    seam_path = bundle_dir / "projections" / "seam_rows.jsonl"
    return [
        json.loads(line)
        for line in seam_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@_corpus_skip
def test_482_2024_certificate_writer_refuses_unresolved_parent_source_terminal(
    tmp_path: Path,
) -> None:
    """Safety regression: 482/2024 never reaches a projection row.

    The checked parent receiver refuses the first selected source. This
    pins that refusal from the certificate writer. It does not drive
    ``assert_projection_rows_rederivable`` and is not projection coverage.
    """
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    out = tmp_path / "bundle"
    with pytest.raises(FinlandParentCompositionReceivingOutcomeRefusal) as caught:
        build_certificate_bundle(
            _REFUSAL_STATUTE,
            out,
            graph_store_root=tmp_path / "provenance_graph",
        )

    refusal = caught.value
    assert str(refusal) == (
        "FI_PARENT_COMPOSITION_RECEIVING_OUTCOME_REFUSED: "
        "parent_source_terminal_unresolved:source_terminals[0].terminal_kind"
    )
    findings = refusal.finland_disagreement.findings
    assert findings
    primary = findings[0]
    assert primary.code is FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED
    assert primary.path == "source_terminals[0].terminal_kind"
    assert primary.detail == "selected source ended as unresolved"
    terminal = refusal.finland_disagreement.candidate.source_terminals[0]
    assert terminal.source_work_id == _REFUSAL_SOURCE
    assert terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
    assert terminal.unresolved_detail == (
        "source process parser operation partition result is missing or disagreed"
    )
    assert not (out / "projections" / "seam_rows.jsonl").exists()


@pytest.fixture(scope="module")
def round_trip_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One real writer emission for the reachable projection witness."""
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    root = tmp_path_factory.mktemp("projection_round_trip")
    out = root / "bundle"
    build_certificate_bundle(
        _ROUND_TRIP_STATUTE,
        out,
        graph_store_root=root / "provenance_graph",
    )
    return out


@_corpus_skip
def test_1485_1994_writer_load_check_rederives_committed_seam_rows(
    round_trip_bundle: Path,
) -> None:
    """Writer, load, self-check, then a clean projection rederivation.

    ``1485/1994`` is the statute that finishes a bundle. The audit must
    stay silent on the rows that writer committed. This does not cover
    ``482/2024``.
    """
    from lawvm.tools.certificate_bundle import verify_bundle

    checked = verify_bundle(round_trip_bundle)
    assert isinstance(checked.get("projection_root"), str)
    assert checked["projection_root"]
    assert isinstance(checked.get("certificate_root"), str)

    rows = _read_seam_rows(round_trip_bundle)
    assert rows, (
        f"certificate bundle for {_ROUND_TRIP_STATUTE} emitted no seam rows; "
        "the projection drill would be vacuous"
    )
    findings = assert_projection_rows_rederivable(
        rows,
        hash_excluded_members=SEAM_HASH_EXCLUDED_MEMBERS,
        source_statute=_ROUND_TRIP_STATUTE,
    )
    assert findings == (), (
        "PROJECTION.REDERIVATION_DRIFT fired over a faithfully written "
        f"certificate bundle for {_ROUND_TRIP_STATUTE}: "
        f"{[finding.detail for finding in findings]}"
    )


@_corpus_skip
def test_1485_1994_hand_edited_seam_row_emits_rederivation_drift(
    round_trip_bundle: Path,
) -> None:
    """A hand-edited committed payload makes the projection audit fire.

    One committed row's ``provision_status`` is changed and its committed
    hash is left intact. The audit must emit one drift finding for that
    row. The unedited bundle still rederives.
    """
    rows = _read_seam_rows(round_trip_bundle)
    assert rows

    tampered = copy.deepcopy(rows)
    payload = tampered[0]["projection_payload"]
    assert isinstance(payload, dict)
    payload["provision_status"] = "HAND-EDITED-AFTER-COMMIT"

    findings = assert_projection_rows_rederivable(
        tampered,
        hash_excluded_members=SEAM_HASH_EXCLUDED_MEMBERS,
        source_statute=_ROUND_TRIP_STATUTE,
    )
    assert len(findings) == 1, (
        "the rederivation audit must emit exactly one finding for one "
        f"hand-edited committed row; got {len(findings)}"
    )
    finding = findings[0]
    assert finding.kind == PROJECTION_REDERIVATION_DRIFT
    assert finding.source_statute == _ROUND_TRIP_STATUTE
    detail = finding.detail
    assert detail["expected_hash"] != detail["actual_hash"]
    assert tuple(detail["hash_excluded_members"]) == tuple(SEAM_HASH_EXCLUDED_MEMBERS)
    assert detail["reason"] == (
        "committed_projection_hash_does_not_recompute_from_payload"
    )
    assert detail["row_index"] == 0

    clean = assert_projection_rows_rederivable(
        rows,
        hash_excluded_members=SEAM_HASH_EXCLUDED_MEMBERS,
        source_statute=_ROUND_TRIP_STATUTE,
    )
    assert clean == ()
