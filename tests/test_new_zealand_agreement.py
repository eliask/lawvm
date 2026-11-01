from lawvm.new_zealand.agreement import compare_source_documents
from lawvm.new_zealand.benchmark import _diff_snapshot_account
from lawvm.new_zealand.source_history_adapter import _delta_relation
from lawvm.new_zealand.source_history_qualification import qualify_nz_source_history
from lawvm.new_zealand.source_tree import parse_nz_source_document
from lawvm.new_zealand.version_diff import diff_source_documents
from lawvm.substrate.source_history import UnitDeltaRelation
from lawvm.tools.cli import _build_parser

def test_compare_source_documents_reports_candidate_oracle_agreement_partitions() -> None:
    candidate_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body></prov>
    <prov id="S2"><label>2</label><heading>Changed</heading><prov.body><para><text>Candidate text</text></para></prov.body></prov>
    <prov id="S3"><label>3</label><heading>Candidate only</heading></prov>
  </body>
</act>
"""
    oracle_xml = b"""\
<act>
  <body>
    <prov id="S1O"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body></prov>
    <prov id="S2O"><label>2</label><heading>Changed</heading><prov.body><para><text>Oracle text</text></para></prov.body></prov>
    <prov id="S4O"><label>4</label><heading>Oracle only</heading></prov>
  </body>
</act>
"""

    report = compare_source_documents(
        parse_nz_source_document(candidate_xml, xml_locator="candidate", version_id="candidate-v1"),
        parse_nz_source_document(oracle_xml, xml_locator="oracle", version_id="oracle-v1"),
    )

    assert report.to_jsonable()["report_kind"] == "candidate_oracle_source_tree_agreement"
    assert report.to_jsonable()["replay_claims"] is False
    assert report.summary()["agreement_status"] == "mismatch"
    assert report.summary()["status_counts"] == {
        "text_exact_identity_drift": 1,
        "changed": 1,
        "candidate_only": 1,
        "oracle_only": 1,
    }
    assert report.summary()["exact_ratio"] == 0.0


def test_compare_source_documents_reports_exact_agreement() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body></prov>
  </body>
</act>
"""

    report = compare_source_documents(
        parse_nz_source_document(xml, xml_locator="candidate"),
        parse_nz_source_document(xml, xml_locator="oracle"),
    )

    assert report.summary()["agreement_status"] == "exact"
    assert report.summary()["exact_ratio"] == 1.0


def test_compare_source_documents_does_not_hide_history_drift() -> None:
    candidate_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body></prov>
  </body>
</act>
"""
    oracle_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body>
      <notes><history-note>Section 1: amended, on 1 January 2025, by section 3 of the Example Amendment Act 2025 (2025 No 4).</history-note></notes>
    </prov>
  </body>
</act>
"""

    report = compare_source_documents(
        parse_nz_source_document(candidate_xml, xml_locator="candidate"),
        parse_nz_source_document(oracle_xml, xml_locator="oracle"),
    )

    assert report.summary()["status_counts"] == {"text_exact_history_drift": 1}
    assert report.rows[0].candidate_history_count == 0
    assert report.rows[0].oracle_history_count == 1


def test_compare_source_documents_preserves_duplicate_source_paths() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>First duplicate</heading></prov>
    <prov id="S1A"><label>1</label><heading>Second duplicate</heading></prov>
  </body>
</act>
"""

    report = compare_source_documents(
        parse_nz_source_document(xml, xml_locator="candidate"),
        parse_nz_source_document(xml, xml_locator="oracle"),
    )

    assert report.summary()["rows"] == 2
    assert report.summary()["status_counts"] == {"exact": 2}
    assert [row.path for row in report.rows] == [("prov:1",), ("prov:1",)]
    assert [row.candidate_xml_id for row in report.rows] == ["S1", "S1A"]
    assert [row.oracle_xml_id for row in report.rows] == ["S1", "S1A"]
    residual_ids = [residual.residual_id for residual in report.agreement_residuals()]
    assert len(set(residual_ids)) == len(residual_ids) == 2


def _duplicate_path_act(*provisions: tuple[str, str]) -> bytes:
    body = "".join(
        f'<prov id="{xml_id}"><label>1</label><heading>{heading}</heading></prov>'
        for xml_id, heading in provisions
    )
    return f"<act><body>{body}</body></act>".encode()


def test_same_xml_id_and_text_is_exact_and_has_no_version_diff() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Same text</text></para></prov.body></prov>
  </body>
</act>
"""
    candidate = parse_nz_source_document(xml, xml_locator="candidate", version_id="candidate")
    oracle = parse_nz_source_document(xml, xml_locator="oracle", version_id="oracle")

    report = compare_source_documents(candidate, oracle)
    diff = diff_source_documents(candidate, oracle)

    assert report.summary()["status_counts"] == {"exact": 1}
    assert report.summary()["exact_ratio"] == 1.0
    assert report.to_jsonable()["replay_claims"] is False
    assert diff.summary()["changes"] == 0


def test_same_xml_id_changed_text_is_reported_by_agreement_and_version_diff() -> None:
    before = parse_nz_source_document(
        b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Before</heading><prov.body><para><text>Old</text></para></prov.body></prov>
  </body>
</act>
""",
        version_id="before",
    )
    after = parse_nz_source_document(
        b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>After</heading><prov.body><para><text>New</text></para></prov.body></prov>
  </body>
</act>
""",
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["status_counts"] == {"changed": 1}
    assert report.rows[0].candidate_xml_id == "S1"
    assert report.rows[0].oracle_xml_id == "S1"
    assert diff.summary()["change_counts"] == {"changed": 1}
    assert diff.changes[0].before_xml_id == "S1"
    assert diff.changes[0].after_xml_id == "S1"
    assert diff.changes[0].before_heading == "Before"
    assert diff.changes[0].after_heading == "After"


def test_unique_xml_ids_on_one_path_stay_exact_rows() -> None:
    xml = _duplicate_path_act(("x", "Ex"), ("y", "Why"))
    document = parse_nz_source_document(xml, version_id="v")

    report = compare_source_documents(document, document)
    diff = diff_source_documents(document, document)

    assert report.summary()["rows"] == 2
    assert report.summary()["status_counts"] == {"exact": 2}
    assert report.summary()["exact_ratio"] == 1.0
    assert {row.candidate_xml_id for row in report.rows} == {"x", "y"}
    assert "candidate_only" not in report.summary()["status_counts"]
    assert "oracle_only" not in report.summary()["status_counts"]
    assert diff.summary()["changes"] == 0
    residual_ids = [residual.residual_id for residual in report.agreement_residuals()]
    assert len(set(residual_ids)) == 2


def test_duplicate_xml_id_collision_keeps_every_occurrence() -> None:
    # The id ``x:occurrence:2`` shares a path with two copies of ``x``.
    # Rewriting a later copy as ``x:occurrence:2`` would drop the first heading.
    before_xml = _duplicate_path_act(
        ("x:occurrence:2", "Alpha"),
        ("x", "Beta"),
        ("x", "Gamma"),
    )
    after_xml = _duplicate_path_act(
        ("x:occurrence:2", "Alpha changed"),
        ("x", "Beta"),
        ("x", "Gamma"),
    )
    before = parse_nz_source_document(before_xml, xml_locator="before", version_id="before")
    after = parse_nz_source_document(after_xml, xml_locator="after", version_id="after")

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.to_jsonable()["replay_claims"] is False
    assert report.summary()["rows"] == 5
    assert report.summary()["status_counts"] == {"ambiguous": 4, "changed": 1}
    assert report.summary()["exact_ratio"] == 0.0
    assert report.summary()["agreement_status"] != "exact"
    changed = [row for row in report.rows if row.agreement_status == "changed"]
    assert len(changed) == 1
    assert changed[0].candidate_heading == "Alpha"
    assert changed[0].oracle_heading == "Alpha changed"
    assert changed[0].candidate_xml_id == "x:occurrence:2"
    assert changed[0].oracle_xml_id == "x:occurrence:2"
    assert changed[0].candidate_xml_id == before.nodes[0].xml_id
    ambiguous = [row for row in report.rows if row.agreement_status == "ambiguous"]
    assert len(ambiguous) == 4
    assert sorted(row.candidate_heading for row in ambiguous if row.candidate_heading) == ["Beta", "Gamma"]
    assert sorted(row.oracle_heading for row in ambiguous if row.oracle_heading) == ["Beta", "Gamma"]
    assert all((row.candidate_heading == "") ^ (row.oracle_heading == "") for row in ambiguous)
    residual_ids = [residual.residual_id for residual in report.agreement_residuals()]
    assert len(set(residual_ids)) == len(residual_ids) == 5
    assert diff.summary()["change_counts"] == {"ambiguous": 4, "changed": 1}
    assert diff.correspondence_complete is False
    changed_diff = [change for change in diff.changes if change.change_type == "changed"]
    assert len(changed_diff) == 1
    assert changed_diff[0].before_xml_id == "x:occurrence:2"
    assert changed_diff[0].after_xml_id == "x:occurrence:2"
    assert changed_diff[0].before_heading == "Alpha"
    assert changed_diff[0].after_heading == "Alpha changed"
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED
    assert _diff_snapshot_account(diff) == (1, "unresolved")


def test_duplicate_xml_ids_do_not_pair_by_snapshot_order() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(
            ("x:occurrence:2", "Alpha"),
            ("x", "Beta"),
            ("x", "Gamma"),
        ),
        version_id="before",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(
            ("x", "Beta"),
            ("x", "Gamma"),
            ("x:occurrence:2", "Alpha changed"),
        ),
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["status_counts"] == {"ambiguous": 4, "changed": 1}
    assert report.summary()["exact_ratio"] == 0.0
    assert report.summary()["agreement_status"] != "exact"
    changed = [row for row in report.rows if row.agreement_status == "changed"]
    assert len(changed) == 1
    assert changed[0].candidate_heading == "Alpha"
    assert changed[0].oracle_heading == "Alpha changed"
    assert changed[0].candidate_xml_id == "x:occurrence:2"
    assert diff.summary()["change_counts"] == {"ambiguous": 4, "changed": 1}
    assert diff.correspondence_complete is False
    changed_diff = [change for change in diff.changes if change.change_type == "changed"]
    assert changed_diff[0].before_heading == "Alpha"
    assert changed_diff[0].after_heading == "Alpha changed"
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED


def test_undetermined_duplicate_xml_ids_stay_unmatched() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("x", "Beta")),
        version_id="before",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(("x", "Gamma"), ("x", "Delta")),
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["rows"] == 4
    assert report.summary()["status_counts"] == {"ambiguous": 4}
    assert report.summary()["exact_ratio"] == 0.0
    assert sorted(row.candidate_heading for row in report.rows if row.candidate_heading) == ["Alpha", "Beta"]
    assert sorted(row.oracle_heading for row in report.rows if row.oracle_heading) == ["Delta", "Gamma"]
    assert all((row.candidate_heading == "") ^ (row.oracle_heading == "") for row in report.rows)
    residual_ids = [residual.residual_id for residual in report.agreement_residuals()]
    assert len(set(residual_ids)) == 4
    assert diff.summary()["change_counts"] == {"ambiguous": 4}
    assert {change.before_heading for change in diff.changes if change.before_heading} == {"Alpha", "Beta"}
    assert {change.after_heading for change in diff.changes if change.after_heading} == {"Gamma", "Delta"}
    assert diff.correspondence_complete is False
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED
    assert _diff_snapshot_account(diff) == (0, "unresolved")


def test_repeated_xml_id_text_swap_stays_ambiguous() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("x", "Beta")),
        xml_locator="before.xml",
        version_id="act_example_en_2020-01-01",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(("x", "Beta"), ("x", "Alpha")),
        xml_locator="after.xml",
        version_id="act_example_en_2021-01-01",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["rows"] == 4
    assert report.summary()["status_counts"] == {"ambiguous": 4}
    assert report.summary()["exact_ratio"] == 0.0
    assert report.summary()["agreement_status"] != "exact"
    assert diff.summary()["changes"] == 4
    assert diff.order_inverted is False
    assert _delta_relation(diff) is not UnitDeltaRelation.EQUIVALENT
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED
    qualified = qualify_nz_source_history(work_id="act_example", before=before, after=after, diff=diff)
    assert qualified.source_facts.correspondence_complete is False
    assert {item.change_kind.value for item in qualified.source_facts.changes} == {"ambiguous"}


def test_unique_xml_id_order_inversion_is_not_exact_or_equivalent() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("y", "Beta")),
        version_id="before",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(("y", "Beta"), ("x", "Alpha")),
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["rows"] == 2
    assert report.summary()["status_counts"] == {"exact": 2}
    assert report.summary()["agreement_status"] == "order_inverted"
    assert report.summary()["exact_ratio"] is None
    assert report.summary()["order_inverted"] is True
    assert all(row.order_inverted for row in report.rows)
    assert {row.candidate_xml_id for row in report.rows} == {"x", "y"}
    assert diff.summary()["changes"] == 0
    assert diff.order_inverted is True
    assert diff.correspondence_complete is True
    assert diff.summary()["order_inverted"] is True
    assert "correspondence_complete" not in diff.summary()
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED
    assert _diff_snapshot_account(diff) == (0, "order_inverted")
    residuals = report.agreement_residuals()
    assert residuals
    assert all(residual.detail["order_inverted"] is True for residual in residuals)
    surface = report.agreement_surface()
    assert surface.exact_ratio is None


def test_residual_one_to_one_is_not_paired_by_text() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("x", "Beta")),
        version_id="before",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("x", "Gamma")),
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["status_counts"] == {"ambiguous": 4}
    assert "changed" not in report.summary()["status_counts"]
    assert "exact" not in report.summary()["status_counts"]
    assert diff.summary()["change_counts"] == {"ambiguous": 4}
    assert _delta_relation(diff) is UnitDeltaRelation.UNCLASSIFIED


def test_one_sided_duplicate_remainder_stays_added_or_removed() -> None:
    before = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha"), ("y", "Beta")),
        version_id="before",
    )
    after = parse_nz_source_document(
        _duplicate_path_act(("x", "Alpha")),
        version_id="after",
    )

    report = compare_source_documents(before, after)
    diff = diff_source_documents(before, after)

    assert report.summary()["status_counts"] == {"candidate_only": 1, "exact": 1}
    assert report.summary()["exact_ratio"] == 0.5
    assert diff.correspondence_complete is True
    assert diff.summary()["change_counts"] == {"removed": 1}
    assert _delta_relation(diff) is UnitDeltaRelation.DELETED


def test_empty_source_population_does_not_claim_exact_ratio() -> None:
    empty = parse_nz_source_document(b"<act></act>", xml_locator="empty.xml", version_id="empty")
    report = compare_source_documents(empty, empty)
    diff = diff_source_documents(empty, empty)

    assert report.summary()["rows"] == 0
    assert report.summary()["exact_ratio"] is None
    assert report.summary()["agreement_status"] == "empty"
    assert report.agreement_surface().exact_ratio is None
    assert diff.summary()["changes"] == 0
    assert diff.correspondence_complete is True
    assert _delta_relation(diff) is UnitDeltaRelation.EQUIVALENT


def test_nz_agreement_cli_parse_defaults() -> None:
    parser = _build_parser()

    args = parser.parse_args(
        [
            "nz-corpus",
            "agreement",
            "--candidate-xml-locator",
            "candidate",
            "--oracle-xml-locator",
            "oracle",
        ]
    )

    assert args.command == "nz-corpus"
    assert args.nz_corpus_command == "agreement"
    assert args.db == "data/nz_legislation.farchive"
    assert args.candidate_xml_locator == "candidate"
    assert args.oracle_xml_locator == "oracle"
    assert args.from_actual_replay is False


def test_nz_agreement_cli_parse_from_actual_replay() -> None:
    parser = _build_parser()

    args = parser.parse_args(
        [
            "nz-corpus",
            "agreement",
            "--from-actual-replay",
            "--work-id",
            "act_public_1992_122",
        ]
    )

    assert args.nz_corpus_command == "agreement"
    assert args.from_actual_replay is True
    assert args.work_id == "act_public_1992_122"
    assert args.families == "all"
    # The XML locators are optional in this mode (replay output is the candidate).
    assert args.candidate_xml_locator == ""
    assert args.oracle_xml_locator == ""
