from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace
import zipfile
from typing import Any, cast

from farchive import Farchive
import pytest

from lawvm.tools import import_zip
from lawvm.tools.import_zip import import_consolidated_zip, import_statute_zip

@dataclass(frozen=True)
class _Span:
    status: str
    digest: str


@dataclass
class _StoreCall:
    locator: str
    data: bytes
    observed_at: datetime | None
    storage_class: str | None
    metadata: dict[str, Any] | None
    digest: str


@dataclass
class _FakeFarchive:
    current: dict[str, str] = field(default_factory=dict)
    calls: list[_StoreCall] = field(default_factory=list)

    def resolve(self, locator: str) -> _Span | None:
        digest = self.current.get(locator)
        if digest is None:
            return None
        return _Span(status="current", digest=digest)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime | None = None,
        storage_class: str | None = None,
        metadata: dict | None = None,
    ) -> str:
        digest = hashlib.sha256(data).hexdigest()
        self.calls.append(
            _StoreCall(
                locator=locator,
                data=data,
                observed_at=observed_at,
                storage_class=storage_class,
                metadata=cast(dict[str, Any] | None, metadata),
                digest=digest,
            ),
        )
        self.current[locator] = digest
        return digest


class _FakeHTTPResponse:
    def __init__(self, data: bytes) -> None:
        self._bio = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._bio.read(size)

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


def _consolidated_xml(pit_version: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRExpression>
          <FRBRlanguage language="fin"/>
          <FRBRversionNumber value="{pit_version}"/>
        </FRBRExpression>
      </identification>
    </meta>
    <body><section eId="sec_1"><num>1</num></section></body>
  </act>
</akomaNtoso>
""".encode()


def _statute_xml() -> bytes:
    return b"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRExpression>
          <FRBRlanguage language="fin"/>
          <FRBRversionNumber value=""/>
        </FRBRExpression>
      </identification>
    </meta>
    <body><section eId="sec_1"><num>1</num></section></body>
  </act>
</akomaNtoso>
"""


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_import_consolidated_zip_uses_xml_version_for_all_stored_locators(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@/media/corrigenda/46.gif",
            b"GIF89a",
        )
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@/main.xml",
            _consolidated_xml("19880046"),
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive, batch_size=1)

    assert report.total_errors == 0
    assert len(archive.calls) == 2
    gif_call = archive.calls[0]
    xml_call = archive.calls[1]
    assert gif_call.locator == "finlex://sd-cons/1988/46/fin@19880046/media/corrigenda/46.gif"
    assert "sd-cons-old" not in gif_call.locator
    assert gif_call.storage_class == "gif"
    assert gif_call.observed_at is None
    assert gif_call.data == b"GIF89a"
    assert gif_call.metadata is not None
    assert gif_call.metadata["source_url"] == str(zip_path)
    assert gif_call.metadata["source_surface"] == "statute-consolidated-zip"
    assert gif_call.metadata["entry_name"] == "akn/fi/act/statute-consolidated/1988/46/fin@/media/corrigenda/46.gif"
    assert gif_call.metadata["pit_version"] == "19880046"
    assert "zip_entry_mtime" in gif_call.metadata

    assert xml_call.locator == "finlex://sd-cons/1988/46/fin@19880046/main.xml"
    assert "sd-cons-old" not in xml_call.locator
    assert xml_call.storage_class == "xml"
    assert xml_call.observed_at is None
    assert xml_call.data == _consolidated_xml("19880046")
    assert xml_call.metadata is not None
    assert xml_call.metadata["source_url"] == str(zip_path)
    assert xml_call.metadata["source_surface"] == "statute-consolidated-zip"
    assert xml_call.metadata["entry_name"] == "akn/fi/act/statute-consolidated/1988/46/fin@/main.xml"
    assert xml_call.metadata["pit_version"] == "19880046"
    assert "zip_entry_mtime" in xml_call.metadata


def test_import_statute_zip_error_retains_entry_witness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zip_path = tmp_path / "broken-statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute/1988/46/fin@/main.xml",
            _statute_xml(),
        )

    def fail_read(*_args, **_kwargs):
        raise RuntimeError("read exploded")

    monkeypatch.setattr(import_zip, "safe_zip_read", fail_read)
    report = import_statute_zip(zip_path, cast(Any, _FakeFarchive()))

    assert report.total_errors == 1
    assert report.errors == [
        {
            "rule_id": "finlex_import_entry_read_failed",
            "phase": "acquisition",
            "family": "transport_cleanup",
            "reason": "RuntimeError: read exploded",
            "source": "broken-statute.zip",
            "entry_name": "akn/fi/act/statute/1988/46/fin@/main.xml",
            "locator": "finlex://sd/1988/46/fin/main.xml",
        }
    ]


def test_import_consolidated_zip_dry_run_does_not_store(tmp_path: Path) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@/main.xml",
            _consolidated_xml("19880046"),
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive, dry_run=True)

    assert report.total_errors == 0
    assert archive.calls == []


def test_import_zip_main_dry_run_does_not_create_missing_dest(tmp_path: Path) -> None:
    zip_path = tmp_path / "statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute/1988/46/fin@/main.xml",
            _statute_xml(),
        )
    dest = tmp_path / "unused"

    import_zip.main(
        SimpleNamespace(
            statute_zip=str(zip_path),
            consolidated_zip=None,
            dest=str(dest),
            skip_existing=False,
            dry_run=True,
            batch_size=1,
        )
    )

    assert not dest.exists()


def test_import_zip_main_rejects_missing_extensionless_dest(tmp_path: Path) -> None:
    zip_path = tmp_path / "statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute/1988/46/fin@/main.xml",
            _statute_xml(),
        )
    dest = tmp_path / "unused"

    with pytest.raises(ValueError, match="extensionless farchive destination"):
        import_zip.main(
            SimpleNamespace(
                statute_zip=str(zip_path),
                consolidated_zip=None,
                dest=str(dest),
                skip_existing=False,
                dry_run=False,
                batch_size=1,
            )
        )

    assert not dest.exists()


def test_import_consolidated_zip_keeps_each_family_root_identity(tmp_path: Path) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@20200001/main.xml",
            _consolidated_xml("20200001"),
        )
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@19990001/main.xml",
            _consolidated_xml("19990001"),
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_errors == 0
    assert [call.locator for call in archive.calls] == [
        "finlex://sd-cons/1988/46/fin@20200001/main.xml",
        "finlex://sd-cons/1988/46/fin@19990001/main.xml",
    ]


def test_import_statute_zip_accepts_url_and_streams_download(monkeypatch: Any) -> None:
    zip_bytes = _make_zip_bytes(
        {
            "akn/fi/act/statute/1988/46/fin@/main.xml": _statute_xml(),
        },
    )
    seen_urls: list[str] = []

    def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
        seen_urls.append(getattr(req, "full_url", str(req)))
        return _FakeHTTPResponse(zip_bytes)

    monkeypatch.setattr(import_zip.urllib.request, "urlopen", fake_urlopen)
    archive = cast(Any, _FakeFarchive())
    report = import_statute_zip(
        "https://www.finlex.fi/api/assets/open-data/archives/statute.zip",
        archive,
    )

    assert report.total_errors == 0
    assert seen_urls == ["https://www.finlex.fi/api/assets/open-data/archives/statute.zip"]
    assert len(archive.calls) == 1
    call = archive.calls[0]
    assert call.locator == "finlex://sd/1988/46/fin/main.xml"
    assert call.storage_class == "xml"
    assert call.observed_at is None
    assert call.metadata is not None
    assert call.metadata["source_url"] == "https://www.finlex.fi/api/assets/open-data/archives/statute.zip"
    assert call.metadata["source_surface"] == "statute-zip"
    assert call.metadata["entry_name"] == "akn/fi/act/statute/1988/46/fin@/main.xml"


def test_import_statute_zip_imports_swedish_source_expression(tmp_path: Path) -> None:
    zip_path = tmp_path / "statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute/2026/312/swe@/main.xml",
            _statute_xml(),
        )

    archive = cast(Any, _FakeFarchive())
    report = import_statute_zip(zip_path, archive)

    assert report.total_errors == 0
    assert [call.locator for call in archive.calls] == [
        "finlex://sd/2026/312/swe/main.xml",
    ]
    assert archive.calls[0].metadata is not None
    assert archive.calls[0].metadata["entry_name"].endswith("/swe@/main.xml")


def test_import_statute_zip_excludes_directory_records_from_scanned(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute/1988/", b"")
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.xml", _statute_xml())
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.pdf", b"%PDF-1.7")
        zf.writestr(
            "akn/fi/act/statute/1988/46/fin@/main_pdf-wrapper.xml",
            b"<wrapper/>",
        )

    archive = cast(Any, _FakeFarchive())
    report = import_statute_zip(zip_path, archive)

    # The no-import members are reported by category, but the directory record
    # is not part of ``scanned`` because it is not a candidate ZIP member.
    assert report.total_scanned == 3
    assert report.total_imported == 1
    assert report.total_skipped == 0
    assert report.excluded.directory_entries == 1
    assert report.excluded.main_pdf_renditions == 1
    assert report.excluded.pdf_wrappers == 1


def test_import_zip_summary_reports_directories_and_filtered_members(
    tmp_path: Path, capsys: Any
) -> None:
    zip_path = tmp_path / "statute.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute/1988/", b"")
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.xml", _statute_xml())
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.pdf", b"%PDF-1.7")
        zf.writestr(
            "akn/fi/act/statute/1988/46/fin@/main_pdf-wrapper.xml",
            b"<wrapper/>",
        )

    import_zip.main(
        SimpleNamespace(
            statute_zip=str(zip_path),
            consolidated_zip=None,
            dest=str(tmp_path / "unused.farchive"),
            skip_existing=False,
            dry_run=True,
            batch_size=1,
        )
    )

    err = capsys.readouterr().err
    assert "statute: scanned=3  imported=1  skipped=0  errors=0" in err
    assert "directory entries ignored (not counted as scanned): 1" in err
    assert "excluded before import: main.pdf renditions=1  pdf-wrapper members=1" in err


def test_import_consolidated_zip_counts_corrigendum_once_and_ignores_directory_records(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute-consolidated/1988/", b"")
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/fin@/main.xml",
            _consolidated_xml("19880046"),
        )
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/media/corrigenda/sk46.pdf",
            b"%PDF-1.7",
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_scanned == 2
    assert report.total_imported == 2
    assert report.excluded.directory_entries == 1
    assert report.excluded.non_expression_members == 0
    assert [call.storage_class for call in archive.calls] == ["xml", "pdf"]


def test_import_consolidated_zip_records_missing_pit_version_error(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    entry_name = "akn/fi/act/statute-consolidated/2026/903/fin@/main.xml"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(entry_name, _statute_xml())

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_scanned == 1
    assert report.total_imported == 0
    assert report.total_errors == 1
    assert report.errors == [
        {
            "rule_id": "finlex_import_consolidated_pit_missing",
            "phase": "acquisition",
            "family": "transport_cleanup",
            "reason": "no consolidated PIT version available from path or XML",
            "source": "consolidated.zip",
            "entry_name": entry_name,
        },
    ]


def test_import_zip_summary_prints_error_witness(
    tmp_path: Path, capsys: Any
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    entry_name = "akn/fi/act/statute-consolidated/2026/903/fin@/main.xml"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(entry_name, _statute_xml())

    with pytest.raises(SystemExit) as exc_info:
        import_zip.main(
            SimpleNamespace(
                statute_zip=None,
                consolidated_zip=str(zip_path),
                dest=str(tmp_path / "unused.farchive"),
                skip_existing=False,
                dry_run=True,
                batch_size=1,
            )
        )

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "errors (showing 1 of 1):" in err
    assert (
        f"consolidated.zip:{entry_name} -> "
        "[finlex_import_consolidated_pit_missing] "
        "no consolidated PIT version available from path or XML"
    ) in err


def test_print_import_errors_caps_at_100(capsys: Any) -> None:
    report = import_zip.ImportReport(total_errors=105)
    report.errors = [
        {
            "rule_id": "fixture_rule",
            "phase": "acquisition",
            "family": "fixture",
            "reason": f"reason {index}",
            "source": "fixture.zip",
            "entry_name": f"entry{index}.xml",
        }
        for index in range(105)
    ]

    import_zip._print_import_errors(report)

    err = capsys.readouterr().err
    assert "errors (showing 100 of 105):" in err
    assert "entry0.xml -> [fixture_rule] reason 0" in err
    assert "entry99.xml -> [fixture_rule] reason 99" in err
    assert "entry100.xml" not in err
    assert "5 more recorded error(s) not shown" in err


def test_import_consolidated_zip_accepts_url_and_streams_download(monkeypatch: Any) -> None:
    zip_bytes = _make_zip_bytes(
        {
            "akn/fi/act/statute-consolidated/1988/46/fin@/media/corrigenda/46.gif": b"GIF89a",
            "akn/fi/act/statute-consolidated/1988/46/fin@/main.xml": _consolidated_xml("19880046"),
        },
    )
    seen_urls: list[str] = []

    def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
        seen_urls.append(getattr(req, "full_url", str(req)))
        return _FakeHTTPResponse(zip_bytes)

    monkeypatch.setattr(import_zip.urllib.request, "urlopen", fake_urlopen)
    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(
        "https://www.finlex.fi/api/assets/open-data/archives/statute-consolidated.zip",
        archive,
        batch_size=1,
    )

    assert report.total_errors == 0
    assert seen_urls == ["https://www.finlex.fi/api/assets/open-data/archives/statute-consolidated.zip"]
    assert len(archive.calls) == 2
    assert archive.calls[0].storage_class == "gif"
    assert archive.calls[0].locator == "finlex://sd-cons/1988/46/fin@19880046/media/corrigenda/46.gif"
    assert "sd-cons-old" not in archive.calls[0].locator
    assert archive.calls[0].metadata is not None
    assert archive.calls[0].metadata["source_surface"] == "statute-consolidated-zip"
    assert archive.calls[1].storage_class == "xml"
    assert archive.calls[1].locator == "finlex://sd-cons/1988/46/fin@19880046/main.xml"
    assert "sd-cons-old" not in archive.calls[1].locator


def test_import_consolidated_zip_imports_swedish_expression(tmp_path: Path) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/2026/312/swe@/main.xml",
            _consolidated_xml("20260312"),
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_errors == 0
    assert [call.locator for call in archive.calls] == [
        "finlex://sd-cons/2026/312/swe@20260312/main.xml",
    ]


def test_import_statute_zip_warns_on_changed_locator(
    tmp_path: Path, capsys: Any
) -> None:
    zip_path = tmp_path / "statute.zip"
    xml = _statute_xml()
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.xml", xml)

    archive = _FakeFarchive()
    archive.current["finlex://sd/1988/46/fin/main.xml"] = hashlib.sha256(b"old").hexdigest()
    report = import_statute_zip(zip_path, archive)

    assert report.total_errors == 0
    err = capsys.readouterr().err
    assert "WARNING: finlex://sd/1988/46/fin/main.xml changed in statute.zip:" in err
    assert len(archive.calls) == 1
    assert archive.calls[0].observed_at is None


def test_import_consolidated_zip_warns_and_skips_duplicate_canonical_locator(
    tmp_path: Path, capsys: Any
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    xml = _consolidated_xml("20250061")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1961/302/fin@/main.xml",
            xml,
        )
        zf.writestr(
            "akn/fi/act/statute-consolidated/1961/302/fin@20250061/main.xml",
            xml,
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_errors == 0
    err = capsys.readouterr().err
    assert (
        "WARNING: duplicate logical locator finlex://sd-cons/1961/302/fin@20250061/main.xml "
        "in consolidated.zip: "
        "akn/fi/act/statute-consolidated/1961/302/fin@/main.xml -> "
        "akn/fi/act/statute-consolidated/1961/302/fin@20250061/main.xml; skipping later entry"
        in err
    )
    assert len(archive.calls) == 1
    assert archive.calls[0].locator == "finlex://sd-cons/1961/302/fin@20250061/main.xml"
    assert report.total_skipped == 1
    assert report.skipped_entries == [
        {
            "rule_id": "finlex_import_duplicate_logical_locator",
            "phase": "acquisition",
            "family": "source_pathology",
            "reason": "duplicate logical locator in ZIP; later entry skipped",
            "source": "consolidated.zip",
            "entry_name": "akn/fi/act/statute-consolidated/1961/302/fin@20250061/main.xml",
            "locator": "finlex://sd-cons/1961/302/fin@20250061/main.xml",
            "previous_entry_name": "akn/fi/act/statute-consolidated/1961/302/fin@/main.xml",
        },
    ]


def test_import_statute_zip_records_skip_existing_witness(
    tmp_path: Path, capsys: Any
) -> None:
    zip_path = tmp_path / "statute.zip"
    xml = _statute_xml()
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.xml", xml)

    locator = "finlex://sd/1988/46/fin/main.xml"
    archive = _FakeFarchive(current={locator: hashlib.sha256(xml).hexdigest()})
    report = import_statute_zip(zip_path, archive, skip_existing=True)

    assert report.total_errors == 0
    assert report.total_imported == 0
    assert report.total_skipped == 1
    assert archive.calls == []
    # The bulk "already have identical content" skip must stay quiet — on an
    # incremental re-import it fires per already-present entry and would flood
    # stderr. It is recorded in the report but NOT announced inline.
    assert "skipped in" not in capsys.readouterr().err
    assert report.skipped_entries == [
        {
            "rule_id": "finlex_import_existing_content_skipped",
            "phase": "acquisition",
            "family": "transport_cleanup",
            "reason": "archive already contains identical content and skip_existing was enabled",
            "source": "statute.zip",
            "entry_name": "akn/fi/act/statute/1988/46/fin@/main.xml",
            "locator": locator,
            "digest": hashlib.sha256(xml).hexdigest(),
        },
    ]


def test_import_statute_zip_announces_too_large_member_skip(
    tmp_path: Path, capsys: Any, monkeypatch: Any
) -> None:
    zip_path = tmp_path / "statute.zip"
    xml = _statute_xml()
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("akn/fi/act/statute/1988/46/fin@/main.xml", xml)

    # Cap below the member size so the read is refused as a typed skip.
    monkeypatch.setenv("LAWVM_MAX_ARCHIVE_MEMBER_BYTES", "10")
    archive = _FakeFarchive(current={})
    report = import_statute_zip(zip_path, archive, skip_existing=False)

    assert report.total_imported == 0
    assert report.total_skipped == 1
    assert report.skipped_entries[0]["rule_id"] == "finlex_import_archive_member_too_large"
    # A meaningful (non-bulk) skip is announced inline as it happens, so the
    # end-of-run ``skipped=N`` summary is never the first the operator hears.
    err = capsys.readouterr().err
    assert "finlex://sd/1988/46/fin/main.xml skipped in statute.zip:" in err


def test_import_consolidated_zip_records_corrigendum_missing_pit_skip(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1988/46/media/corrigenda/sk46.pdf",
            b"%PDF-1.7",
        )

    archive = cast(Any, _FakeFarchive())
    report = import_consolidated_zip(zip_path, archive)

    assert report.total_errors == 0
    assert report.total_imported == 0
    assert report.total_skipped == 1
    assert archive.calls == []
    assert report.skipped_entries == [
        {
            "rule_id": "finlex_import_corrigendum_pit_missing",
            "phase": "acquisition",
            "family": "source_pathology",
            "reason": "version-agnostic consolidated corrigendum had no family PIT version",
            "source": "consolidated.zip",
            "entry_name": "akn/fi/act/statute-consolidated/1988/46/media/corrigenda/sk46.pdf",
            "sid": "1988/46",
            "lang": "fin",
            "filename": "sk46.pdf",
        },
    ]


def test_import_consolidated_zip_does_not_fail_on_existing_later_observation(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "consolidated.zip"
    xml = _consolidated_xml("19790658")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "akn/fi/act/statute-consolidated/1977/142/fin@/main.xml",
            xml,
        )

    archive = Farchive(tmp_path / "import_zip_out_of_order.farchive")
    locator = "finlex://sd-cons/1977/142/fin@19790658/main.xml"
    archive.store(
        locator,
        xml,
        observed_at=datetime.now(timezone.utc) + timedelta(seconds=5),
        storage_class="xml",
        metadata={"source_surface": "api"},
    )

    report = import_consolidated_zip(zip_path, archive)

    assert report.total_errors == 0
    span = archive.resolve(locator)
    assert span is not None
    assert span.observation_count >= 2
