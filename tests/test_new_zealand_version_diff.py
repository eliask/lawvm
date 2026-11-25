import json
import sys
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.runtime_frame_reserve import cli_main

from lawvm.new_zealand.source_tree import parse_nz_source_document
from lawvm.new_zealand.version_diff import (
    archived_xml_version_change_window,
    archived_xml_version_date_window,
    archived_xml_versions_for_work,
    diff_source_documents,
    previous_archived_xml_version_for_work,
)
from lawvm.tools.cli import _build_parser

class _FakeArchive:
    def __init__(self, rows: dict[str, bytes]) -> None:
        self.rows = rows

    def get(self, locator: str, *, at: object | None = None) -> bytes | None:
        return self.rows.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        prefix = pattern[:-1] if pattern.endswith("%") else pattern
        return sorted(locator for locator in self.rows if locator.startswith(prefix))

    def close(self) -> None:
        pass


def test_diff_source_documents_reports_added_removed_changed_nodes() -> None:
    before_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>Old text</text></para></prov.body></prov>
    <prov id="S2"><label>2</label><heading>Removed</heading></prov>
  </body>
</act>
"""
    after_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading><prov.body><para><text>New text</text></para></prov.body></prov>
    <prov id="S3"><label>3</label><heading>Added</heading></prov>
  </body>
</act>
"""

    diff = diff_source_documents(
        parse_nz_source_document(before_xml, version_id="before"),
        parse_nz_source_document(after_xml, version_id="after"),
    )

    assert diff.summary()["change_counts"] == {"changed": 1, "removed": 1, "added": 1}
    assert ["/".join(change.path) for change in diff.changes] == ["prov:1", "prov:2", "prov:3"]


def test_diff_source_documents_preserves_duplicate_source_paths() -> None:
    before_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>First duplicate</heading></prov>
    <prov id="S1A"><label>1</label><heading>Second duplicate</heading></prov>
  </body>
</act>
"""
    after_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>First duplicate changed</heading></prov>
    <prov id="S1A"><label>1</label><heading>Second duplicate</heading></prov>
  </body>
</act>
"""

    diff = diff_source_documents(
        parse_nz_source_document(before_xml, version_id="before"),
        parse_nz_source_document(after_xml, version_id="after"),
    )

    assert diff.summary()["change_counts"] == {"changed": 1}
    assert diff.changes[0].path == ("prov:1",)
    assert diff.changes[0].before_xml_id == "S1"
    assert diff.changes[0].after_xml_id == "S1"
    assert diff.changes[0].before_heading == "First duplicate"
    assert diff.changes[0].after_heading == "First duplicate changed"


def test_archived_xml_versions_for_work_lists_xml_witnesses_newest_first() -> None:
    work_id = "act_public_1957_87"
    older = "act_public_1957_87_en_2024-01-01"
    latest = "act_public_1957_87_en_2026-04-05B"
    archive = _FakeArchive(
        {
            f"https://api.legislation.govt.nz/v0/versions/{older}/": json.dumps(
                {
                    "version_id": older,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{latest}/": json.dumps(
                {
                    "version_id": latest,
                    "formats": [
                        {
                            "format": "XML",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/latest.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05B.xml": b"<act />",
            "https://api.legislation.govt.nz/v0/versions/act_public_1957_87_en_2025-01-01/": json.dumps(
                {
                    "version_id": "act_public_1957_87_en_2025-01-01",
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2025-01-01.xml",
                        }
                    ],
                }
            ).encode(),
        }
    )

    versions = archived_xml_versions_for_work(archive, work_id)

    assert [version.version_id for version in versions] == [latest, older]
    assert versions[0].version_date == "2026-04-05B"
    assert versions[0].xml_locator.endswith("/2026-04-05B.xml")


def test_previous_archived_xml_version_for_work_uses_inventory_order() -> None:
    work_id = "act_public_1957_87"
    older = "act_public_1957_87_en_2024-01-01"
    latest = "act_public_1957_87_en_2026-04-05"
    archive = _FakeArchive(
        {
            f"https://api.legislation.govt.nz/v0/versions/{older}/": json.dumps(
                {
                    "version_id": older,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{latest}/": json.dumps(
                {
                    "version_id": latest,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05.xml": b"<act />",
        }
    )

    previous = previous_archived_xml_version_for_work(archive, work_id=work_id, after_version_id=latest)

    assert previous is not None
    assert previous.version_id == older
    assert previous_archived_xml_version_for_work(archive, work_id=work_id, after_version_id=older) is None
    assert previous_archived_xml_version_for_work(
        archive, work_id=work_id, after_version_id="act_public_1957_87_en_2025-01-01"
    ) is None


def test_archived_xml_version_date_window_is_source_version_bracket_only() -> None:
    work_id = "act_public_1957_87"
    first = "act_public_1957_87_en_2024-01-01"
    second = "act_public_1957_87_en_2025-04-05B"
    third = "act_public_1957_87_en_2026-04-05"
    archive = _FakeArchive(
        {
            f"https://api.legislation.govt.nz/v0/versions/{first}/": json.dumps(
                {
                    "version_id": first,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{second}/": json.dumps(
                {
                    "version_id": second,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2025-04-05B.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2025-04-05B.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{third}/": json.dumps(
                {
                    "version_id": third,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05.xml": b"<act />",
        }
    )

    window = archived_xml_version_date_window(archive, work_id=work_id, version_date="2025-06-01")

    assert window.truth_claim == "source_version_date_window_not_effective_date"
    assert window.on_or_before is not None
    assert window.on_or_before.version_id == second
    assert window.on_or_after is not None
    assert window.on_or_after.version_id == third


def test_archived_xml_version_change_window_uses_strict_before_witness() -> None:
    work_id = "act_public_1957_87"
    before = "act_public_1957_87_en_2025-04-05"
    exact = "act_public_1957_87_en_2025-06-01"
    after = "act_public_1957_87_en_2025-08-27"
    archive = _FakeArchive(
        {
            f"https://api.legislation.govt.nz/v0/versions/{before}/": json.dumps(
                {
                    "version_id": before,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2025-04-05.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2025-04-05.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{exact}/": json.dumps(
                {
                    "version_id": exact,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2025-06-01.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2025-06-01.xml": b"<act />",
            f"https://api.legislation.govt.nz/v0/versions/{after}/": json.dumps(
                {
                    "version_id": after,
                    "formats": [
                        {
                            "type": "xml",
                            "url": "https://www.legislation.govt.nz/act/public/1957/87/en/2025-08-27.xml",
                        }
                    ],
                }
            ).encode(),
            "https://www.legislation.govt.nz/act/public/1957/87/en/2025-08-27.xml": b"<act />",
        }
    )

    window = archived_xml_version_change_window(archive, work_id=work_id, version_date="2025-06-01")

    assert window.truth_claim == "source_change_window_not_effective_date"
    assert window.before is not None
    assert window.before.version_id == before
    assert window.on_or_after is not None
    assert window.on_or_after.version_id == exact


def test_nz_version_diff_cli_parse_defaults() -> None:
    parser = _build_parser()

    args = parser.parse_args(["nz-corpus", "version-diff", "--work-id", "act_public_1957_87"])

    assert args.command == "nz-corpus"
    assert args.nz_corpus_command == "version-diff"
    assert args.work_id == "act_public_1957_87"
    assert args.before_version_id == ""
    assert args.after_version_id == ""
    assert args.list_versions is False
    assert args.version_date == ""
    assert args.change_window is False


def test_nz_version_diff_cli_parse_list_versions() -> None:
    parser = _build_parser()

    args = parser.parse_args(
        [
            "nz-corpus",
            "version-diff",
            "--work-id",
            "act_public_1957_87",
            "--list-versions",
            "--version-date",
            "2025-06-01",
            "--change-window",
        ]
    )

    assert args.list_versions is True
    assert args.version_date == "2025-06-01"
    assert args.change_window is True


@pytest.mark.parametrize("reverse", [False, True], ids=["ordered", "reversed"])
def test_nz_version_diff_cli_orders_same_date_revisions(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], reverse: bool,
) -> None:
    work_id = "act_public_1957_87"
    older = f"{work_id}_en_2026-04-05"
    newer = f"{older}B"
    captures = {}
    for version, xml in (
        (older, b"<act><body/></act>"),
        (newer, b'<act><body><prov id="S1"><label>1</label></prov></body></act>'),
    ):
        locator = f"https://www.legislation.govt.nz/act/public/1957/87/en/{version.rsplit('_', 1)[1]}.xml"
        captures[f"https://api.legislation.govt.nz/v0/versions/{version}/"] = json.dumps(
            {"version_id": version, "formats": [{"type": "xml", "url": locator}]},
        ).encode()
        captures[locator] = xml
    monkeypatch.setattr("lawvm.new_zealand.version_diff.open_farchive", lambda _: _FakeArchive(captures))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--work-id", work_id, "--json",
        "--before-version-id", newer if reverse else older,
        *(("--after-version-id", older) if reverse else ()),
    ])

    if reverse:
        with pytest.raises(SystemExit, match="before version .* is newer than after version"):
            cli_main()
        assert capsys.readouterr().out == ""
    else:
        cli_main()
        summary = json.loads(capsys.readouterr().out)["summary"]
        assert summary["after_version_id"] == newer
        assert summary["change_counts"] == {"added": 1}


@pytest.fixture
def nz_archive_path() -> Path:
    path, _ = resolve_farchive_path("nz_legislation.farchive", explicit_env="LAWVM_NZ_FARCHIVE_DB")
    if not path.exists():
        pytest.skip("NZ farchive is not available")
    return path


@pytest.mark.parametrize(
    ("version_args", "diagnostic"),
    [
        (("--after-version-id", "act_public_2005_87_en_2007-09-03"), "no earlier archived XML version"),
        (("--after-version-id", "act_public_2005_87_en_2016-01-01"), "after XML version .* is not archived"),
        (
            ("--before-version-id", "act_public_2009_38_en_2012-02-13", "--after-version-id", "act_public_2005_87_en_2017-03-01"),
            "before version .* does not belong to",
        ),
        (("--after-version-id", "act_public_2009_38_en_2012-02-13"), "after version .* does not belong to"),
        (
            ("--before-version-id", "act_public_2005_87_en_2017-03-01", "--after-version-id", "act_public_2005_87_en_2007-09-03"),
            "before version .*2017-03-01.* is newer than after version .*2007-09-03",
        ),
    ],
    ids=["oldest", "missing-after", "foreign-before", "foreign-after", "reversed"],
)
def test_nz_version_diff_cli_rejects_invalid_pair(
    nz_archive_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    version_args: tuple[str, ...],
    diagnostic: str,
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--db", str(nz_archive_path),
        "--work-id", "act_public_2005_87", "--json", *version_args,
    ])

    with pytest.raises(SystemExit, match=diagnostic):
        cli_main()
    assert capsys.readouterr().out == ""


def test_nz_version_diff_cli_uses_predecessor_of_explicit_nonlatest_version(
    nz_archive_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--db", str(nz_archive_path),
        "--work-id", "act_public_2005_87", "--json", "--after-version-id", "act_public_2005_87_en_2017-03-01",
    ])

    cli_main()

    summary = json.loads(capsys.readouterr().out)["summary"]
    assert summary["before_version_id"] == "act_public_2005_87_en_2007-09-03"
    assert summary["after_version_id"] == "act_public_2005_87_en_2017-03-01"
    assert summary["change_counts"]["changed"] > 0


def test_nz_version_diff_cli_keeps_ambiguity_on_its_own_side(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    work_id = "act_public_1957_87"
    before = f"{work_id}_en_2025-04-05"
    after = f"{work_id}_en_2026-04-05"
    before_xml = b"""<act><body>
      <prov id="known"><label>1</label><heading>Old</heading></prov>
      <prov><label>1</label><heading>First</heading></prov>
      <prov><label>1</label><heading>Second</heading></prov>
    </body></act>"""
    after_xml = b"""<act><body>
      <prov><label>1</label><heading>Second</heading></prov>
      <prov id="known"><label>1</label><heading>New</heading></prov>
      <prov><label>1</label><heading>First</heading></prov>
    </body></act>"""
    captures = {}
    for version, xml in ((before, before_xml), (after, after_xml)):
        locator = f"https://www.legislation.govt.nz/act/public/1957/87/en/{version.rsplit('_', 1)[1]}.xml"
        captures[f"https://api.legislation.govt.nz/v0/versions/{version}/"] = json.dumps(
            {"version_id": version, "formats": [{"type": "xml", "url": locator}]},
        ).encode()
        captures[locator] = xml
    monkeypatch.setattr("lawvm.new_zealand.version_diff.open_farchive", lambda _: _FakeArchive(captures))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--work-id", work_id,
        "--before-version-id", before, "--after-version-id", after,
    ])

    cli_main()

    _, *rows = capsys.readouterr().out.splitlines()
    assert set(rows) == {
        "changed\tprov:1\tOld -> New",
        "ambiguous\tprov:1\tFirst -> -\tbefore_xml_path=/act/body/prov[2]",
        "ambiguous\tprov:1\tSecond -> -\tbefore_xml_path=/act/body/prov[3]",
        "ambiguous\tprov:1\t- -> Second\tafter_xml_path=/act/body/prov[1]",
        "ambiguous\tprov:1\t- -> First\tafter_xml_path=/act/body/prov[3]",
    }


@pytest.mark.parametrize("case", ["unique-slot", "competing-slot", "reused-heading-id"])
def test_nz_version_diff_cli_matches_anonymous_schedule_quotes_by_heading(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str,
) -> None:
    work_id = "act_public_1957_87"
    before = f"{work_id}_en_2025-04-05"
    after = f"{work_id}_en_2026-04-05"

    def block(heading_id: str, text: str) -> str:
        # Both publisher headings have the same caption. The competing quote
        # has a node ID, so ID matching can consume it but must not erase the
        # original multiplicity of the slot under heading A.
        competitor = '<subprov id="known"><label>4</label><para><text>Same</text></para></subprov>'
        extra = competitor if case == "competing-slot" and heading_id == "A" else ""
        return (
            f'<head5 id="{heading_id}"><emphasis>Clause 3</emphasis></head5>'
            f'<para><text>Add:</text><amend><subprov><label>4</label><heading>{text}</heading></subprov>'
            f'{extra}</amend></para>'
        )

    reused_heading = '<head5 id="A"><emphasis>Another clause</emphasis></head5>' if case == "reused-heading-id" else ""
    captures = {}
    for version, blocks in (
        (before, block("A", "Same") + block("B", "Old")),
        (after, block("B", "New") + block("A", "Same") + reused_heading),
    ):
        locator = f"https://www.legislation.govt.nz/act/public/1957/87/en/{version.rsplit('_', 1)[1]}.xml"
        captures[f"https://api.legislation.govt.nz/v0/versions/{version}/"] = json.dumps(
            {"version_id": version, "formats": [{"type": "xml", "url": locator}]},
        ).encode()
        captures[locator] = (
            '<act><schedule.group><schedule id="S"><label>1</label><schedule.misc>'
            f'{blocks}</schedule.misc></schedule></schedule.group></act>'
        ).encode()
    monkeypatch.setattr("lawvm.new_zealand.version_diff.open_farchive", lambda _: _FakeArchive(captures))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--work-id", work_id,
        "--before-version-id", before, "--after-version-id", after,
    ])

    cli_main()

    summary, *rows = capsys.readouterr().out.splitlines()
    quote_rows = [row for row in rows if "\tschedule:1/subprov:4\t" in row]
    changed = "changed\tschedule:1/subprov:4\tOld -> New"
    if case == "unique-slot":
        assert quote_rows == [changed]
        assert "correspondence_complete=True" in summary
    else:
        prefix = "/act/schedule.group/schedule/schedule.misc"
        index = "[1]" if case == "competing-slot" else ""
        assert sorted(quote_rows) == sorted([
            changed,
            f"ambiguous\tschedule:1/subprov:4\tSame -> -\tbefore_xml_path={prefix}/para[1]/amend/subprov{index}",
            f"ambiguous\tschedule:1/subprov:4\t- -> Same\tafter_xml_path={prefix}/para[2]/amend/subprov{index}",
        ])
        assert "correspondence_complete=False" in summary


def test_nz_version_diff_cli_pairs_archived_schedule_quotes(
    nz_archive_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "nz-corpus", "version-diff", "--db", str(nz_archive_path),
        "--work-id", "act_public_2005_87", "--json",
        "--before-version-id", "act_public_2005_87_en_2007-09-03",
        "--after-version-id", "act_public_2005_87_en_2017-03-01",
    ])

    cli_main()

    report = json.loads(capsys.readouterr().out)
    # Clause 3, Clause 10 and Clause 23 each own one unchanged quoted (4).
    # The surrounding schedule still changed, so there must be a schedule row.
    assert not any(row["path"] == ["schedule:1", "subprov:4"] for row in report["changes"])
    schedule, = (row for row in report["changes"] if row["path"] == ["schedule:1"])
    assert schedule["change_type"] == "changed"
