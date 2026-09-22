"""Synthetic inclusion demo: selection, freeze, reproduce, and compare."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind

from scripts.legal_inclusion_demo import (
    AddressSpec,
    compare_frozen,
    format_comparison,
    format_frozen_reference,
    format_live_reference,
    freeze_inclusion,
    frozen_from_json,
    frozen_json_text,
    main,
    reproduce_frozen,
    select_address,
    structural_nodes,
    synthetic_fixture_bytes,
    write_frozen,
)

_SECTION_TEXT = "Section one text."
_ADDRESS_JSON = json.dumps(
    {"path": [["section", "1"]], "root": None, "ordinals": [], "facet": None},
    separators=(",", ":"),
)


def _spec(
    path: tuple[tuple[str, str], ...] = (("section", "1"),),
    *,
    root: str | None = None,
    ordinals: tuple[tuple[int, int], ...] = (),
    facet: str | None = None,
) -> AddressSpec:
    return AddressSpec(path=path, root=root, ordinals=ordinals, facet=facet)


def _statute(
    text: str = _SECTION_TEXT,
    *,
    statute_id: str = "synthetic-1",
) -> IRStatute:
    return IRStatute(
        statute_id=statute_id,
        title="Synthetic",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    label=None,
                    text="wrapper text must not be selected",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text=text,
                        ),
                    ),
                ),
            ),
        ),
    )


def _freeze(statute: IRStatute, *, locator: str = "synthetic-test"):
    source = synthetic_fixture_bytes(statute)
    return freeze_inclusion(
        statute=statute,
        spec=_spec(),
        source_bytes=source,
        work_locator=locator,
        synthetic=True,
        archive_relpath=None,
    )


def test_labelled_section_returns_its_stored_text() -> None:
    statute = _statute()
    result = select_address(statute, _spec())
    assert result.selected is True
    assert result.reason == "selected"
    assert result.text == _SECTION_TEXT
    assert result.address is not None
    assert result.address.path == (("section", "1"),)
    assert result.address.root is None
    assert result.address.ordinals == ()
    assert result.address.special is None


def test_missing_address_is_explicit_non_selection(capsys: pytest.CaptureFixture[str]) -> None:
    statute = _statute()
    result = select_address(statute, _spec((("section", "999"),)))
    assert result.selected is False
    assert result.reason == "address_absent"
    assert result.text is None
    assert result.address is None

    code = main(
        [
            "--synthetic",
            "--address-json",
            json.dumps(
                {"path": [["section", "999"]], "root": None, "ordinals": [], "facet": None},
                separators=(",", ":"),
            ),
        ]
    )
    assert code == 2
    out = capsys.readouterr().out
    assert "selection=address_absent" in out
    assert "extracted_text=null" in out
    assert "failure=address_absent" in out
    assert "frozen sha256=" not in out
    assert 'extracted_text=""' not in out


def test_frozen_json_reproduces(tmp_path: Path) -> None:
    statute = _statute()
    record = _freeze(statute)
    payload = json.loads(frozen_json_text(record))
    assert payload["synthetic"] is True
    assert payload["extracted_text"] == _SECTION_TEXT
    assert payload["legal_date"] == "unsupported"
    assert payload["not_decided"] == [
        "legal_date",
        "commencement",
        "language_alternatives",
    ]
    path = tmp_path / "frozen.json"
    write_frozen(path, record)
    reproduce_frozen(frozen_from_json(path.read_text(encoding="utf-8")), repo=tmp_path)
    assert main(["--reproduce", str(path), "--repo", str(tmp_path)]) == 0


def test_tampered_text_or_hash_fails_reproduce(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    record = _freeze(_statute())
    parsed = json.loads(frozen_json_text(record))
    assert isinstance(parsed, dict)
    original: dict[str, object] = parsed

    text_path = tmp_path / "text.json"
    tampered_text = dict(original)
    tampered_text["extracted_text"] = _SECTION_TEXT + " tampered"
    text_path.write_text(json.dumps(tampered_text), encoding="utf-8")
    text_code = main(["--reproduce", str(text_path), "--repo", str(tmp_path)])
    assert text_code == 3
    assert "failure=text_mismatch" in capsys.readouterr().out

    hash_path = tmp_path / "hash.json"
    tampered_hash = dict(original)
    digest = tampered_hash["source_sha256"]
    assert isinstance(digest, str)
    last = "a" if digest[-1] != "a" else "b"
    tampered_hash["source_sha256"] = digest[:-1] + last
    hash_path.write_text(json.dumps(tampered_hash), encoding="utf-8")
    hash_code = main(["--reproduce", str(hash_path), "--repo", str(tmp_path)])
    assert hash_code == 3
    assert "failure=hash_mismatch" in capsys.readouterr().out


def test_live_and_frozen_references_differ(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_path = tmp_path / "frozen.json"
    code = main(
        [
            "--synthetic",
            "--address-json",
            _ADDRESS_JSON,
            "--out",
            str(out_path),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    live = next(line for line in out.splitlines() if line.startswith("live "))
    frozen = next(line for line in out.splitlines() if line.startswith("frozen "))
    assert live != frozen
    assert "legal_date=unsupported" in live
    assert "knowledge=unfrozen" in live
    assert "sha256=" not in live
    assert "legal_date=unsupported" not in frozen
    assert "knowledge=unfrozen" not in frozen
    assert "sha256=" in frozen
    assert "not_decided=legal_date,commencement,language_alternatives" in frozen
    assert "synthetic=true" in frozen

    record = frozen_from_json(out_path.read_text(encoding="utf-8"))
    assert record.synthetic is True
    library_live = format_live_reference(
        work_locator=record.work_locator,
        path=record.address_path,
        root=record.address_root,
        ordinals=record.address_ordinals,
        facet=record.address_facet,
    )
    library_frozen = format_frozen_reference(record)
    assert library_live != library_frozen
    assert library_live == live
    assert library_frozen == frozen


def test_compare_does_not_claim_one_legal_state(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    left = _freeze(_statute(statute_id="left"), locator="synthetic-left")
    right = _freeze(_statute(statute_id="right"), locator="synthetic-right")
    different_hash = compare_frozen(left, right)
    assert different_hash.same_address is True
    assert different_hash.same_address_different_source_hash is True
    assert different_hash.same_source_hash is False
    assert different_hash.one_legal_state is False

    different_text = compare_frozen(
        left,
        replace(left, extracted_text=left.extracted_text + " other"),
    )
    assert different_text.same_source_hash_different_text is True
    assert different_text.same_source_hash is True
    assert different_text.same_extracted_text is False
    assert different_text.one_legal_state is False

    identical = compare_frozen(left, left)
    assert identical.one_legal_state is False
    rendered = format_comparison(left, right, different_hash)
    assert "one_legal_state=false" in rendered
    assert "one_legal_state=true" not in rendered
    assert "same_address_different_source_hash=true" in rendered
    assert different_hash.nonclaim in rendered
    assert "merged_text" not in rendered
    assert not hasattr(different_hash, "merged_text")

    left_path = tmp_path / "left.json"
    right_path = tmp_path / "right.json"
    write_frozen(left_path, left)
    write_frozen(right_path, right)
    assert main(["--compare", str(left_path), str(right_path)]) == 0
    compared = capsys.readouterr().out
    assert "one_legal_state=false" in compared
    assert "one_legal_state=true" not in compared
    assert "same_address_different_source_hash=true" in compared


def test_missing_archive_is_explicit_and_does_not_download(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(
        [
            "--locator",
            "finlex://sd/2023/127/fin/main.xml",
            "--archive",
            "data/missing-finlex.farchive",
            "--address-json",
            _ADDRESS_JSON,
            "--repo",
            str(tmp_path),
        ]
    )
    assert code == 1
    out = capsys.readouterr().out
    assert "failure=archive_missing" in out
    assert "refusing to download" in out
    assert not (tmp_path / "data" / "missing-finlex.farchive").exists()


def test_label_none_wrapper_is_not_a_selected_address() -> None:
    statute = _statute()
    nodes = structural_nodes(statute)
    assert len(nodes) == 1
    address, node = nodes[0]
    assert node.label == "1"
    assert all(item.label is not None for _address, item in nodes)
    assert address.path == (("section", "1"),)

    wrapper = select_address(statute, _spec((("hcontainer", ""),)))
    assert wrapper.selected is False
    assert wrapper.reason == "address_absent"
    assert wrapper.text is None

    nested = select_address(
        statute,
        _spec((("hcontainer", ""), ("section", "1"))),
    )
    assert nested.selected is False
    assert nested.text is None

    selected = select_address(statute, _spec())
    assert selected.text == _SECTION_TEXT
    assert selected.text is not None
    assert "wrapper" not in selected.text
