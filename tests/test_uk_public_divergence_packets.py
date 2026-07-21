from __future__ import annotations

import hashlib
import io
import json
import urllib.error
from pathlib import Path
from typing import Any, cast

from scripts import uk_public_divergence_packets as packets


def _write_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload))
    return path


def test_packet_uses_supplement_operation_evidence_without_replay_claims(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2010/37",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["section-3"],
                }
            ]
        },
    )
    supplement_path = _write_json(
        tmp_path / "supplement.json",
        [
            {
                "statute_id": "ukpga/2010/37",
                "retained_targets": ["section-3"],
                "current_urls": [
                    "https://www.legislation.gov.uk/ukpga/2010/37/section/3"
                ],
                "base_source": "https://www.legislation.gov.uk/ukpga/2010/37/enacted/data.xml",
                "oracle_source": "https://www.legislation.gov.uk/ukpga/2010/37/data.xml",
                "matched_ops": [
                    {
                        "action": "repeal",
                        "affected": "s. 3",
                        "source_statute": "uksi/2010/2996",
                        "affecting_provisions": "art. 2",
                        "effect_type": "repealed",
                        "effective_date": "2010-12-21",
                        "source_preview": "section 3 of the Superannuation Act 2010 is repealed",
                        "affecting_source_sha256": "abc123",
                        "auth": "effect_execution_authorization",
                    }
                ],
            }
        ],
    )

    rows = packets.load_packets(candidates_path, supplement_path=supplement_path)
    payload = json.loads(packets._emit_json(rows))

    assert payload["truth_claim"] == "public_review_packet_not_legal_conclusion"
    assert payload["automated_consolidation_claims"] is False
    assert payload["source_truth_claims"] is False
    assert "review_lead_as_automatic_consolidation_change" in payload["summary"][
        "forbidden_shortcuts"
    ]
    row = payload["rows"][0]
    assert row["review_family"] == (
        "current_page_retains_apparently_repealed_or_omitted_provision"
    )
    assert row["current_page_urls"] == [
        "https://www.legislation.gov.uk/ukpga/2010/37/section/3"
    ]
    assert row["amending_source_urls"] == [
        "https://www.legislation.gov.uk/uksi/2010/2996",
        "https://www.legislation.gov.uk/uksi/2010/2996/article/2",
    ]
    assert row["operation_evidence"][0]["affecting_source_id"] == "uksi/2010/2996"
    assert "auth" not in row["operation_evidence"][0]
    assert row["missing_standalone_evidence"] == ["public_response_snapshots"]


def test_packet_without_supplement_marks_missing_operation_fragment(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "eur/2020/2220",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["article-6"],
                }
            ]
        },
    )

    row = packets.load_packets(candidates_path)[0]

    assert row.current_page_urls == (
        "https://www.legislation.gov.uk/eur/2020/2220/article/6",
    )
    assert row.operation_evidence == ()
    assert row.missing_standalone_evidence == (
        "amending_source_operation_fragment",
        "public_response_snapshots",
    )


def test_require_standalone_evidence_filters_before_limit(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/1920/50",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["/whole_act"],
                },
                {
                    "statute_id": "ukpga/2010/37",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["section-3"],
                },
            ]
        },
    )
    supplement_path = _write_json(
        tmp_path / "supplement.json",
        [
            {
                "statute_id": "ukpga/2010/37",
                "retained_targets": ["section-3"],
                "current_urls": [
                    "https://www.legislation.gov.uk/ukpga/2010/37/section/3"
                ],
                "matched_ops": [
                    {
                        "action": "repeal",
                        "affected": "s. 3",
                        "source_statute": "uksi/2010/2996",
                        "affecting_provisions": "art. 2",
                        "effect_type": "repealed",
                        "source_preview": "section 3 is repealed",
                    }
                ],
            }
        ],
    )

    def fetcher(url: str):
        return url, 200, "text/xml", f"<body>{url}</body>".encode()

    rows = packets.load_packets(
        candidates_path,
        supplement_path=supplement_path,
        fetch_public_snapshots=True,
        snapshot_dir=tmp_path / "snapshots",
        require_standalone_evidence=True,
        limit=1,
        fetcher=fetcher,
    )

    assert len(rows) == 1
    assert rows[0].statute_id == "ukpga/2010/37"
    assert rows[0].missing_standalone_evidence == ()


def test_si_paragraph_and_schedule_source_urls_are_exposed() -> None:
    urls = packets._public_source_urls("uksi/1994/1443", "para. 3(2) Sch. 4")

    assert urls == (
        "https://www.legislation.gov.uk/uksi/1994/1443",
        "https://www.legislation.gov.uk/uksi/1994/1443/schedule/4",
        "https://www.legislation.gov.uk/uksi/1994/1443/article/3",
    )


def test_source_urls_extract_plural_citation_lists() -> None:
    urls = packets._public_source_urls("ukpga/2021/22", "ss. 36, 49(1)(b)")

    assert urls == (
        "https://www.legislation.gov.uk/ukpga/2021/22",
        "https://www.legislation.gov.uk/ukpga/2021/22/section/36",
        "https://www.legislation.gov.uk/ukpga/2021/22/section/49",
    )


def test_oracle_extra_review_supplement_generates_commentary_operation_lead(
    tmp_path,
) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2017/2",
                    "candidate_family": "oracle_extra_state_source_chain_lead",
                    "confidence": "source_chain_lead",
                    "oracle_only_samples": [
                        "schedule-2-part-3-crossheading-successor-accounts-for-certain-helptosave-accounts"
                    ],
                }
            ]
        },
    )
    review_path = _write_json(
        tmp_path / "oracle_extra_review.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2017/2",
                    "target": (
                        "schedule-2-part-3-crossheading-successor-accounts-for-certain-helptosave-accounts"
                    ),
                    "oracle_markup_kinds": ["Addition"],
                    "oracle_commentaries": [
                        (
                            "Sch. 2 para. 13A inserted (29.4.2021) by "
                            "Financial Services Act 2021 (c. 22) , ss. 36 , 49(1)(b)"
                        )
                    ],
                }
            ]
        },
    )

    row = packets.load_packets(candidates_path, supplement_path=review_path)[0]
    payload = json.loads(packets._emit_json([row]))
    emitted = payload["rows"][0]["operation_evidence"][0]

    assert emitted["action"] == "insert"
    assert emitted["affected_provision"] == "Sch. 2 para. 13A inserted (29.4.2021)"
    assert emitted["affecting_source_id"] == "ukpga/2021/22"
    assert emitted["affecting_provisions"] == "ss. 36 , 49(1)(b)"
    assert emitted["effective_date"] == "2021-04-29"
    assert emitted["source_fragment_role"] == "oracle_commentary_source_chain_lead"
    assert emitted["proof_boundary"] == (
        "oracle_commentary_lead_only_not_affecting_source_fragment"
    )
    assert emitted["public_source_urls"] == [
        "https://www.legislation.gov.uk/ukpga/2021/22",
        "https://www.legislation.gov.uk/ukpga/2021/22/section/36",
        "https://www.legislation.gov.uk/ukpga/2021/22/section/49",
    ]
    assert "evidence_status" not in emitted
    assert payload["source_truth_claims"] is False
    assert row.missing_standalone_evidence == (
        "amending_source_operation_fragment",
        "public_response_snapshots",
    )


def test_packet_preserves_source_fragment_boundary_metadata(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/1980/60",
                    "candidate_family": "oracle_extra_state_source_chain_lead",
                    "confidence": "source_chain_lead",
                    "oracle_only_samples": ["section-6-1a"],
                }
            ]
        },
    )
    supplement_path = _write_json(
        tmp_path / "supplement.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/1980/60",
                    "retained_targets": ["section-6-1a"],
                    "matched_ops": [
                        {
                            "action": "effect_feed:inserted",
                            "affected": "s. 6(1A)",
                            "source_statute": "uksi/1988/1984",
                            "affecting_provisions": "art. 3(3)",
                            "effect_id": "d30p378",
                            "oracle_change_ids": ["d30p378"],
                            "oracle_commentaries": ["S. 6(1A) inserted."],
                            "effect_type": "inserted",
                            "effective_date": "1988-09-01",
                            "source_preview": "In section 6 insert subsection (1A).",
                            "affecting_source_sha256": "abc123",
                            "source_fragment_role": (
                                "oracle_changeid_effect_feed_affecting_source_fragment"
                            ),
                            "proof_boundary": (
                                "source_chain_review_fragment_not_replay_authorization"
                            ),
                            "auth": "effect_execution_authorization",
                        }
                    ],
                }
            ]
        },
    )

    row = packets.load_packets(candidates_path, supplement_path=supplement_path)[0]
    emitted = json.loads(packets._emit_json([row]))["rows"][0]["operation_evidence"][0]

    assert emitted["effect_id"] == "d30p378"
    assert emitted["oracle_change_ids"] == ["d30p378"]
    assert emitted["oracle_commentaries"] == ["S. 6(1A) inserted."]
    assert emitted["source_fragment_role"] == (
        "oracle_changeid_effect_feed_affecting_source_fragment"
    )
    assert emitted["proof_boundary"] == (
        "source_chain_review_fragment_not_replay_authorization"
    )
    assert "auth" not in emitted
    assert row.missing_standalone_evidence == ("public_response_snapshots",)


def test_oracle_only_samples_seed_public_page_targets_for_review() -> None:
    row = packets._packet_from_candidate(
        {
            "statute_id": "eur/2020/532",
            "candidate_family": "oracle_extra_state_without_replay_residual",
            "confidence": "medium",
            "oracle_only_samples": ["article-4a"],
        },
        {},
        fetch_public_snapshots=False,
        fetch_current_timeline_xml=False,
        snapshot_dir=None,
        fetcher=None,
    )

    assert row.review_family == (
        "current_page_contains_oracle_extra_state_requiring_source_review"
    )
    assert row.current_targets == ("article-4a",)
    assert row.current_page_urls == (
        "https://www.legislation.gov.uk/eur/2020/532/article/4a",
    )


def test_fetch_public_snapshots_writes_digest_backed_bytes(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2010/37",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["section-3"],
                }
            ]
        },
    )
    bodies = {
        "https://www.legislation.gov.uk/ukpga/2010/37/section/3": b"<html>section 3</html>",
        "https://www.legislation.gov.uk/ukpga/2010/37/enacted/data.xml": b"<xml>enacted</xml>",
        "https://www.legislation.gov.uk/ukpga/2010/37/data.xml": b"<xml>current</xml>",
    }

    def fetcher(url: str):
        return url + "/final", 200, "text/xml", bodies[url]

    rows = packets.load_packets(
        candidates_path,
        fetch_public_snapshots=True,
        snapshot_dir=tmp_path / "snapshots",
        fetcher=fetcher,
    )

    assert rows[0].missing_standalone_evidence == (
        "amending_source_operation_fragment",
    )
    snapshots = rows[0].public_snapshots
    assert [snapshot.role for snapshot in snapshots] == [
        "current_page",
        "enacted_source_xml",
        "current_source_xml",
    ]
    for snapshot in snapshots:
        body = bodies[snapshot.requested_url]
        assert snapshot.sha256 == hashlib.sha256(body).hexdigest()
        assert Path(snapshot.storage_path).read_bytes() == body


def test_current_page_status_witness_extracts_no_outstanding_effects(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2011/22",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["section-4"],
                }
            ]
        },
    )
    html = b"""
      <div id="timelineData">
        <ul>
          <li><a href="/ukpga/2011/22/section/4/2012-02-14">old</a></li>
          <li class="currentVersion"><a href="/ukpga/2011/22/section/4/2012-09-14">current</a></li>
        </ul>
      </div></div>
      <div id="statusWarning" class="uptoDate">
        <p class="intro">There are currently no known outstanding effects for
        the London Olympic Games and Paralympic Games (Amendment) Act 2011,
        Section 4.<a href="#help">Help</a></p>
      </div>
    """
    bodies = {
        "https://www.legislation.gov.uk/ukpga/2011/22/section/4": html,
        "https://www.legislation.gov.uk/ukpga/2011/22/enacted/data.xml": b"<xml>enacted</xml>",
        "https://www.legislation.gov.uk/ukpga/2011/22/data.xml": b"<xml>current</xml>",
    }

    def fetcher(url: str):
        return url, 200, "text/html", bodies[url]

    row = packets.load_packets(
        candidates_path,
        fetch_public_snapshots=True,
        snapshot_dir=tmp_path / "snapshots",
        fetcher=fetcher,
    )[0]

    assert len(row.current_page_status_witnesses) == 1
    witness = row.current_page_status_witnesses[0]
    assert witness.status_warning_class == "uptoDate"
    assert witness.no_known_outstanding_effects is True
    assert witness.timeline_version_dates == ("2012-02-14", "2012-09-14")
    assert witness.current_timeline_date == "2012-09-14"
    assert witness.current_timeline_source_xml_url == (
        "https://www.legislation.gov.uk/ukpga/2011/22/section/4/2012-09-14/data.xml"
    )
    assert witness.current_timeline_source_xml_snapshot_sha256 == ""
    assert witness.current_timeline_source_xml_snapshot_path == ""
    assert witness.current_timeline_source_xml_byte_count == 0
    assert witness.snapshot_sha256 == hashlib.sha256(html).hexdigest()


def test_fetch_current_timeline_xml_writes_dated_oracle_snapshot(tmp_path) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/2011/22",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["section-4"],
                }
            ]
        },
    )
    current_page = "https://www.legislation.gov.uk/ukpga/2011/22/section/4"
    dated_xml = f"{current_page}/2012-09-14/data.xml"
    bodies = {
        current_page: b"""
          <div id="timelineData">
            <ul><li class="currentVersion"><a href="/ukpga/2011/22/section/4/2012-09-14">current</a></li></ul>
          </div></div>
          <div id="statusWarning" class="uptoDate">
            <p class="intro">There are currently no known outstanding effects.</p>
          </div>
        """,
        "https://www.legislation.gov.uk/ukpga/2011/22/enacted/data.xml": b"<xml>enacted</xml>",
        "https://www.legislation.gov.uk/ukpga/2011/22/data.xml": b"<xml>current</xml>",
        dated_xml: b"""
          <Legislation RestrictStartDate="2012-09-14" RestrictEndDate="2014-12-02">
            <Text>. . . . . . . . . . . . . . . . . . . . .</Text>
            <Commentaries>
              <Commentary Type="F"><Para><Text>S. 4 repealed (14.9.2012) by s. 10(2)</Text></Para></Commentary>
            </Commentaries>
          </Legislation>
        """,
    }

    def fetcher(url: str):
        return url, 200, "text/xml", bodies[url]

    row = packets.load_packets(
        candidates_path,
        fetch_public_snapshots=True,
        fetch_current_timeline_xml=True,
        snapshot_dir=tmp_path / "snapshots",
        fetcher=fetcher,
    )[0]

    timeline_snapshots = [
        snapshot
        for snapshot in row.public_snapshots
        if snapshot.role == "current_timeline_source_xml"
    ]
    assert len(timeline_snapshots) == 1
    assert timeline_snapshots[0].requested_url == dated_xml
    assert timeline_snapshots[0].sha256 == hashlib.sha256(bodies[dated_xml]).hexdigest()
    assert Path(timeline_snapshots[0].storage_path).read_bytes() == bodies[dated_xml]
    assert row.current_page_status_witnesses[
        0
    ].current_timeline_source_xml_snapshot_sha256 == timeline_snapshots[0].sha256
    assert row.current_page_status_witnesses[
        0
    ].current_timeline_source_xml_snapshot_path == timeline_snapshots[0].storage_path
    assert len(row.current_timeline_xml_witnesses) == 1
    xml_witness = row.current_timeline_xml_witnesses[0]
    assert xml_witness.source_xml_url == dated_xml
    assert xml_witness.snapshot_sha256 == timeline_snapshots[0].sha256
    assert xml_witness.restrict_start_date == "2012-09-14"
    assert xml_witness.restrict_end_date == "2014-12-02"
    assert xml_witness.has_dotted_repeal_text is True
    assert xml_witness.has_repeal_markup is False
    assert xml_witness.repeal_commentary_texts == (
        "S. 4 repealed (14.9.2012) by s. 10(2)",
    )
    assert xml_witness.effective_oracle_kind == "dated_current_xml_repealed"
    payload = json.loads(packets._emit_json([row]))
    assert payload["summary"]["packets_with_current_page_status_witnesses"] == 1
    assert payload["summary"]["current_timeline_source_xml_snapshot_count"] == 1
    assert payload["summary"]["current_timeline_xml_repealed_witness_count"] == 1


def test_current_timeline_xml_witness_detects_repeal_markup_with_retained_text(
    tmp_path,
) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "eur/2020/2220",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["article-3"],
                }
            ]
        },
    )
    current_page = "https://www.legislation.gov.uk/eur/2020/2220/article/3"
    dated_xml = f"{current_page}/2022-07-22/data.xml"
    bodies = {
        current_page: b"""
          <div id="timelineData">
            <ul><li class="currentVersion"><a href="/eur/2020/2220/article/3/2022-07-22">current</a></li></ul>
          </div></div>
        """,
        "https://www.legislation.gov.uk/eur/2020/2220/enacted/data.xml": b"<xml>enacted</xml>",
        "https://www.legislation.gov.uk/eur/2020/2220/data.xml": b"<xml>current</xml>",
        dated_xml: b"""
          <Legislation RestrictStartDate="2022-07-22">
            <Text><Repeal RetainText="true">retained wording</Repeal></Text>
            <Commentaries>
              <Commentary Type="F"><Para><Text>Arts. 1-4 omitted by S.S.I. 2021/33</Text></Para></Commentary>
            </Commentaries>
          </Legislation>
        """,
    }

    def fetcher(url: str):
        return url, 200, "text/xml", bodies[url]

    row = packets.load_packets(
        candidates_path,
        fetch_public_snapshots=True,
        fetch_current_timeline_xml=True,
        snapshot_dir=tmp_path / "snapshots",
        fetcher=fetcher,
    )[0]

    xml_witness = row.current_timeline_xml_witnesses[0]
    assert xml_witness.has_dotted_repeal_text is False
    assert xml_witness.has_repeal_markup is True
    assert xml_witness.repeal_commentary_texts == (
        "Arts. 1-4 omitted by S.S.I. 2021/33",
    )
    assert xml_witness.effective_oracle_kind == "dated_current_xml_repeal_markup"
    payload = json.loads(packets._emit_json([row]))
    assert payload["summary"]["current_timeline_xml_repealed_witness_count"] == 1


def test_unavailable_current_timeline_xml_is_snapshot_not_xml_witness(
    tmp_path,
) -> None:
    candidates_path = _write_json(
        tmp_path / "candidates.json",
        {
            "rows": [
                {
                    "statute_id": "ukpga/1920/50",
                    "candidate_family": "oracle_retains_source_repealed_state",
                    "confidence": "high",
                    "retained_repeal_targets": ["whole_act"],
                }
            ]
        },
    )
    current_page = "https://www.legislation.gov.uk/ukpga/1920/50"
    dated_xml = f"{current_page}/2015-05-26/data.xml"
    bodies = {
        current_page: b"""
          <div id="timelineData">
            <ul><li class="currentVersion"><a href="/ukpga/1920/50/2015-05-26">current</a></li></ul>
          </div></div>
        """,
        "https://www.legislation.gov.uk/ukpga/1920/50/enacted/data.xml": b"<xml>enacted</xml>",
        "https://www.legislation.gov.uk/ukpga/1920/50/data.xml": b"<xml>current</xml>",
    }

    def fetcher(url: str):
        if url == dated_xml:
            raise urllib.error.HTTPError(
                url,
                404,
                "Not Found",
                cast(Any, {}),
                io.BytesIO(b"missing dated XML"),
            )
        return url, 200, "text/xml", bodies[url]

    row = packets.load_packets(
        candidates_path,
        fetch_public_snapshots=True,
        fetch_current_timeline_xml=True,
        snapshot_dir=tmp_path / "snapshots",
        fetcher=fetcher,
    )[0]

    unavailable = [
        snapshot
        for snapshot in row.public_snapshots
        if snapshot.role == "current_timeline_source_xml"
    ]
    assert len(unavailable) == 1
    assert unavailable[0].status_code == 404
    assert Path(unavailable[0].storage_path).read_bytes() == b"missing dated XML"
    assert row.current_timeline_xml_witnesses == ()
