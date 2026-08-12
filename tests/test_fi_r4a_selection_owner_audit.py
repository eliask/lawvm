"""Guard the real R4a finite-selection owner-fit boundary."""

from lawvm.core.timeline_selection import select_active_version_ex
from lawvm.finland.source_history_qualification import (
    FiReplaySourceHistoryQualificationStatus,
)
from tests.corpus_pin_helpers import replay_xml_for_test


def test_fi_r4a_real_four_cells_are_observed_but_population_is_unqualified() -> None:
    replay = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    target_paths = (
        (('section', '3'),),
        (('section', '4'),),
    )
    target_timelines = tuple(
        timeline
        for address, timeline in replay.timelines.items()
        if address.path in target_paths
    )
    assert len(target_timelines) == 2
    assert all(len(timeline.versions) == 2 for timeline in target_timelines)

    observed_cells = []
    for timeline in target_timelines:
        for as_of in ("2026-01-25", "2026-01-26"):
            result = select_active_version_ex(
                timeline,
                as_of,
                query_type="governing",
            )
            assert result.selection_status == "selected"
            assert result.certificate is not None
            assert result.certificate.selected_rail == "background"
            observed_cells.append(
                (
                    timeline.address,
                    as_of,
                    result.certificate.candidate_count,
                    result.version.content_hash if result.version else None,
                )
            )

    assert len(observed_cells) == 4
    assert sorted(cell[2] for cell in observed_cells) == [1, 1, 2, 2]
    assert any(finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY" for finding in replay.findings)
    assert any(finding.kind == "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED" for finding in replay.findings)
    assert replay.source_history_qualification.status is (
        FiReplaySourceHistoryQualificationStatus.NOT_COMPUTED
    )
    assert replay.identity_ledger.events == ()
