"""FI replay data inputs resolve through the canonical data root and fail loud.

Defect (fixed here): the FI amendment-source correction waist
(``corrigendum.get_patch_table`` -> ``CorrigendumPatchTable.load_from_source``)
read ``data/finland/*`` through repo-relative module constants that ignored
``LAWVM_CANONICAL_DATA_ROOT`` and returned an empty patch table when a file was
absent.  Replaying 2009/1599 from a checkout without ``data/`` then found the
farchive through the canonical root but silently dropped the official Finlex
corrigendum for amendment 2022/661 (johtolause "17 §:ään uusi 3, 5 ja 6
momentti" -> "uusi 2, 3, 5 ja 6 momentti"), so section 17 lost its second
subsection with no error and no finding.

Each REQUIRED input is now refused by name when absent; the OPTIONAL attachment
IR store records a named finding on the replay result.
"""

from pathlib import Path
import json

import pytest
import yaml

from lawvm.corpus_store import resolve_data_path
from lawvm.finland import corrigendum, corrigendum_records

_REQUIRED_CORRIGENDUM_INPUTS = (
    "corrigendum_official_fi.jsonl",
    "corrigendum_retry_overlays_fi.jsonl",
    "corrigendum_unresolvable_fi.yaml",
    "source_defect_fixes_fi.yaml",
)

# 2022/661 johtolause before and after the official Finlex corrigendum of
# 1.9.2022 (stable_id .../2009/1599/media/corrigenda/sk20220661_1.pdf#0).
_2022_661_UNCORRECTED = "17 §:ään uusi 3, 5 ja 6 momentti"
_2022_661_CORRECTED = "17 §:ään uusi 2, 3, 5 ja 6 momentti"


def _canonical_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, missing: str = "") -> Path:
    """A canonical data root linking the real FI corrigendum inputs, minus ``missing``.

    The farchive keeps its real resolved path (``LAWVM_FARCHIVE_DB``) so only
    the ``data/finland`` inputs move to the canonical root.
    """
    from lawvm.core.farchive_paths import resolve_farchive_path

    real_inputs = {name: resolve_data_path("finland", name) for name in _REQUIRED_CORRIGENDUM_INPUTS}
    farchive, _rule = resolve_farchive_path("finlex.farchive")
    finland = tmp_path / "canonical" / "data" / "finland"
    finland.mkdir(parents=True)
    for name, real in real_inputs.items():
        if name != missing:
            (finland / name).symlink_to(real)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(farchive))
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path / "canonical"))
    return finland


def _read_2022_661() -> bytes:
    from lawvm.corpus_store import CorpusArchiveMissingError, get_corpus_store

    try:
        store = get_corpus_store(readonly=True)
    except CorpusArchiveMissingError as exc:
        pytest.skip(f"finlex farchive unavailable in this checkout: {exc}")
    xml = store.read_amendment("2022/661")
    if xml is None:
        pytest.skip("2022/661 amendment source absent from the finlex farchive")
    return xml


def _synthetic_correction_root(root: Path) -> Path:
    finland = root / "data" / "finland"
    finland.mkdir(parents=True)
    for name in _REQUIRED_CORRIGENDUM_INPUTS:
        (finland / name).write_text("", encoding="utf-8")
    (finland / "source_defect_fixes_fi.yaml").write_text(
        "- amendment_id: 123/2020\n  correction_type: body_text\n"
        "  wrong_text: old text\n  correct_text: first text\n", encoding="utf-8"
    )
    return finland


def _correct_synthetic_source() -> bytes:
    return corrigendum.apply_amendment_source_corrections(
        b"<body><p>old text</p></body>", "2020/123"
    ).source_bytes


def test_warm_table_follows_root_replacement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    _synthetic_correction_root(first)
    second_fi = _synthetic_correction_root(second)
    source = second_fi / "source_defect_fixes_fi.yaml"
    source.write_text(source.read_text(encoding="utf-8").replace("first text", "other text"), encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(first))
    assert b"first text" in _correct_synthetic_source()
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(second))
    assert b"other text" in _correct_synthetic_source()
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path / "missing"))
    with pytest.raises(corrigendum_records.FiRequiredDataInputMissing):
        _correct_synthetic_source()
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(first))
    assert b"first text" in _correct_synthetic_source()


@pytest.mark.parametrize("name", _REQUIRED_CORRIGENDUM_INPUTS)
def test_warm_table_refuses_removal_and_reloads_restoration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    assert b"first text" in _correct_synthetic_source()
    first_table = corrigendum.get_patch_table()
    path = finland / name
    saved = path.read_bytes()
    path.unlink()
    with pytest.raises(corrigendum_records.FiRequiredDataInputMissing) as refused:
        _correct_synthetic_source()
    assert refused.value.path == path
    path.write_bytes(saved)
    assert b"first text" in _correct_synthetic_source()
    assert corrigendum.get_patch_table() is not first_table


@pytest.mark.parametrize("name", _REQUIRED_CORRIGENDUM_INPUTS)
def test_warm_table_reloads_replaced_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    import os

    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    first_table = corrigendum.get_patch_table()
    path = finland / name
    state = path.stat()
    replacement = finland / "replacement"
    replacement.write_bytes(path.read_bytes())
    os.utime(replacement, ns=(state.st_atime_ns, state.st_mtime_ns))
    replacement.replace(path)  # same size/mtime, different inode
    assert b"first text" in _correct_synthetic_source()
    assert corrigendum.get_patch_table() is not first_table


def test_warm_table_checks_files_without_reparsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    table = corrigendum.get_patch_table()
    calls = []
    original_stat = Path.stat

    def counting_stat(path, *args, **kwargs):
        if path.parent == finland:
            calls.append(path.name)
        return original_stat(path, *args, **kwargs)

    def forbidden_reload(cls):
        pytest.fail("unchanged inputs must reuse the parsed table")

    monkeypatch.setattr(Path, "stat", counting_stat)
    monkeypatch.setattr(corrigendum.CorrigendumPatchTable, "load_from_source", classmethod(forbidden_reload))
    assert corrigendum.get_patch_table() is table
    assert sorted(calls) == sorted(_REQUIRED_CORRIGENDUM_INPUTS)


def test_warm_table_reloads_same_size_in_place_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    assert b"first text" in _correct_synthetic_source()
    path = finland / "source_defect_fixes_fi.yaml"
    state = path.stat()
    path.write_text(path.read_text(encoding="utf-8").replace("first text", "other text"), encoding="utf-8")
    os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns))
    assert b"other text" in _correct_synthetic_source()


def test_absent_corrigendum_data_is_refused_not_an_empty_patch_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "no_data"
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(root))

    with pytest.raises(corrigendum_records.FiRequiredDataInputMissing) as refused:
        corrigendum.CorrigendumPatchTable.load_from_source()

    error = refused.value
    assert error.rule_id == "FI.DATA_INPUT_MISSING"
    assert error.path == root.resolve() / "data" / "finland" / "corrigendum_official_fi.jsonl"
    assert error.resolution_root == root.resolve() / "data"
    assert str(error.path) in str(error) and str(error.resolution_root) in str(error)


def test_corrigendum_records_path_honours_canonical_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canonical = tmp_path / "canonical"
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(canonical))
    finland = canonical.resolve() / "data" / "finland"

    assert corrigendum_records.default_official_records_path() == finland / "corrigendum_official_fi.jsonl"
    assert corrigendum_records.default_retry_overlays_path() == finland / "corrigendum_retry_overlays_fi.jsonl"
    assert corrigendum_records.default_unresolvable_overrides_path() == finland / "corrigendum_unresolvable_fi.yaml"
    assert corrigendum_records.default_source_defect_fixes_path() == finland / "source_defect_fixes_fi.yaml"


@pytest.mark.parametrize("missing", _REQUIRED_CORRIGENDUM_INPUTS)
def test_missing_required_input_refuses_amendment_source_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Adverse: each REQUIRED input, removed alone, refuses the real correction waist.

    The repo-local ``data/finland`` copy of the same file is present, so the
    refusal also shows the loader no longer reads it behind the canonical root.
    """
    xml = _read_2022_661()
    finland = _canonical_root(tmp_path, monkeypatch, missing=missing)
    assert (Path(__file__).resolve().parents[1] / "data" / "finland" / missing).exists()

    with pytest.raises(corrigendum_records.FiRequiredDataInputMissing) as refused:
        corrigendum.apply_amendment_source_corrections(xml, "2022/661")

    assert refused.value.path == finland.resolve() / missing


def test_canonical_root_checkout_applies_2022_661_official_corrigendum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control: inputs found only through the canonical root still correct 2022/661."""
    xml = _read_2022_661()
    _canonical_root(tmp_path, monkeypatch)
    assert _2022_661_UNCORRECTED.encode() in xml

    result = corrigendum.apply_amendment_source_corrections(xml, "2022/661")

    assert _2022_661_CORRECTED.encode() in result.source_bytes
    assert _2022_661_UNCORRECTED.encode() not in result.source_bytes
    assert result.johtolause_patch_op_ids


def _canonical_root_for_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, missing: str = "") -> Path:
    """``_canonical_root`` plus the already-built amendment index (else replay rebuilds it)."""
    from lawvm.finland import amendment_index

    index_csv = amendment_index._default_cache_csv().resolve()
    finland = _canonical_root(tmp_path, monkeypatch, missing=missing)
    monkeypatch.setenv("LAWVM_FINLAND_AMENDMENT_INDEX_CACHE", str(index_csv))
    return finland


def _replay_2019_1497_base(*, strict: bool):
    """Replay 2019/1497 (attachment PDF links) up to its only amendment, 2020/758."""
    from lawvm.finland.strict_profile import default_finland_strict_profile
    from tests.corpus_pin_helpers import replay_xml_for_test

    return replay_xml_for_test(
        "2019/1497",
        mode="legal_pit",
        stop_before="2020/758",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile() if strict else None,
    )


@pytest.mark.parametrize("strict", [False, True])
def test_missing_required_input_refuses_replay_in_every_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict: bool
) -> None:
    """Adverse, replay entry: strict and permissive replays both refuse."""
    _read_2022_661()  # skip cleanly when the farchive is absent
    finland = _canonical_root_for_replay(tmp_path, monkeypatch, missing="corrigendum_official_fi.jsonl")

    with pytest.raises(corrigendum_records.FiRequiredDataInputMissing) as refused:
        _replay_2019_1497_base(strict=strict)

    assert refused.value.path == finland.resolve() / "corrigendum_official_fi.jsonl"


def _damage_input(path: Path, fault: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """Change only the selected file; never write through corpus symlinks."""
    if fault == "unreadable":
        read_text = Path.read_text

        def refused_read(candidate, *args, **kwargs):
            if candidate == path:
                raise PermissionError("correction input read denied")
            return read_text(candidate, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", refused_read)
        return "PermissionError"
    if path.is_symlink():
        path.unlink()
    jsonl = path.suffix == ".jsonl"
    damaged, expected = {
        "parse": ("{\n" if jsonl else ":\n", "JSONDecodeError" if jsonl else "ParserError"),
        "shape": ("[]\n" if jsonl else "{}\n", "expected"),
        "row": ("{}\n" if jsonl else "- {}\n", "expected"),
        "encoding": (b"\xff", "UnicodeDecodeError"),
    }[fault]
    path.write_bytes(damaged.encode() if isinstance(damaged, str) else damaged)
    return expected


@pytest.mark.parametrize("name", _REQUIRED_CORRIGENDUM_INPUTS)
@pytest.mark.parametrize("fault", ["parse", "shape", "row", "encoding", "unreadable"])
def test_unusable_required_input_refuses_source_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, fault: str
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    assert b"first text" in _correct_synthetic_source()  # warm process, supported control
    expected = _damage_input(finland / name, fault, monkeypatch)
    # Read failures can occur without a stat change: exercise a cold read in
    # that case. The cache's contract is the declared filesystem identity.
    if fault == "unreadable":
        (finland / name).touch()
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _correct_synthetic_source()
    error = refused.value
    assert error.rule_id == "FI.DATA_INPUT_UNUSABLE"
    assert error.path == finland / name
    assert str(error.path) in str(error) and expected in str(error)


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("name", _REQUIRED_CORRIGENDUM_INPUTS)
@pytest.mark.parametrize("fault", ["parse", "shape", "unreadable"])
def test_unusable_required_input_refuses_replay_in_every_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, fault: str, strict: bool
) -> None:
    _read_2022_661()
    finland = _canonical_root_for_replay(tmp_path, monkeypatch)
    expected = _damage_input(finland / name, fault, monkeypatch)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _replay_2019_1497_base(strict=strict)
    assert refused.value.path == finland / name
    assert expected in str(refused.value)


def test_source_defect_corpus_patch_is_required_after_warm_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lawvm.corpus_store import get_corpus_store

    _read_2022_661()
    xml = get_corpus_store(readonly=True).read_source("1995/1776")
    assert xml is not None
    finland = _canonical_root(tmp_path, monkeypatch)
    wrong = b"ei saada sen vakuutema olevasta pantista"
    correct = b"ei saada sen vakuutena olevasta pantista"
    assert wrong in xml
    good = corrigendum.apply_amendment_source_corrections(xml, "1995/1776")
    assert wrong not in good.source_bytes and correct in good.source_bytes
    assert "body_patch/1995/1776/0" in good.body_patch_op_ids
    _damage_input(finland / "source_defect_fixes_fi.yaml", "parse", monkeypatch)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable):
        corrigendum.apply_amendment_source_corrections(xml, "1995/1776")


@pytest.mark.parametrize(("name", "malformed"), [
    ("corrigendum_official_fi.jsonl", '{"amendment_id":"123/2020","correction_type":"body_text","wrong_text":"old text","correct_text":"other text","location_desc":[]}\n'),
    ("corrigendum_retry_overlays_fi.jsonl", '{"stable_id":"x#0","amendment_id":"123/2020","patches":[[]]}\n'),
    ("corrigendum_retry_overlays_fi.jsonl", '{"stable_id":"x#0","amendment_id":"123/2020","span_verified":"false","patches":[{"wrong_text":"old text","correct_text":"other text"}]}\n'),
    ("corrigendum_retry_overlays_fi.jsonl", '{"stable_id":"x#0","amendment_id":"123/2020","patches":[{"wrong_text":"old text","correct_text":"other text","expected_apply_count":"many"}]}\n'),
    ("corrigendum_retry_overlays_fi.jsonl", '{"stable_id":"x#0","amendment_id":"123/2020","patches":[{"wrong_text":"old text","correct_text":"other text"}]}\n' * 2),
    ("corrigendum_unresolvable_fi.yaml", '- stable_id: x#0\n  evidence: {kind: []}\n'),
    ("source_defect_fixes_fi.yaml", '- amendment_id: 123/2020\n  wrong_text: old text\n  correct_text: other text\n  correction_type: []\n'),
    ("source_defect_fixes_fi.yaml", '- amendment_id: 123/2020\n  wrong_text: old text\n  correct_text: other text\n  expected_apply_count: many\n'),
])
def test_required_record_fields_cannot_coerce_wrong_shapes_to_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, malformed: str
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    assert b"first text" in _correct_synthetic_source()
    (finland / name).write_text(malformed, encoding="utf-8")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _correct_synthetic_source()
    assert refused.value.path == finland / name
    assert refused.value.reason


_RECORD_NAMES = dict(zip(("official", "overlay", "unresolvable", "source_defect"), _REQUIRED_CORRIGENDUM_INPUTS, strict=True))


def _correction_record(kind: str) -> dict:
    official = {
        "stable_id": "target#0", "source_pdf": "target", "amendment_id": "123/2020",
        "correction_type": "prose", "wrong_text": "old text", "correct_text": "official text",
    }
    return {
        "official": official,
        "overlay": {
            "stable_id": "target#0", "amendment_id": "123/2020", "correction_type": "body_text",
            "patches": [{"wrong_text": "old text", "correct_text": "overlaid text"}],
        },
        "unresolvable": {"stable_id": "target#0", "evidence": {"kind": "byte_anchor_absent"}},
        "source_defect": {
            "amendment_id": "123/2020", "correction_type": "body_text",
            "wrong_text": "old text", "correct_text": "defect text",
        },
    }[kind]


def _write_correction_record(finland: Path, kind: str, row: dict) -> Path:
    """Use actual JSONL line numbers, not the number of nonblank records."""
    path = finland / _RECORD_NAMES[kind]
    if path.suffix == ".jsonl":
        path.write_text("\n\n" + json.dumps(row) + "\n", encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump([row], allow_unicode=True), encoding="utf-8")
    return path


def _raw_record_cases():
    # This inventory is independent of the validators. Each consumed field
    # gets hostile decoded types; missing required values and value constraints
    # are separate cases. Optional JSON/YAML null fields mean absent.
    text_fields = {
        "official": ("amendment_id", "stable_id", "source_pdf", "statute_id", "correction_type",
                     "location_desc", "wrong_text", "correct_text", "extraction_source", "lang"),
        "overlay": ("stable_id", "amendment_id", "rule_id", "family", "source_pdf_witness",
                    "correction_type", "verified_at", "patches.0.wrong_text", "patches.0.correct_text"),
        "unresolvable": ("stable_id", "amendment_id", "rule_id", "source_pdf_witness", "correction_type",
                         "verified_at", "evidence.kind", "evidence.detail"),
        "source_defect": ("amendment_id", "correction_type", "wrong_text", "correct_text", "notes"),
    }
    for kind, fields in text_fields.items():
        for field in fields:
            required = {
                "official": {"amendment_id", "correction_type", "wrong_text", "correct_text"},
                "overlay": {"amendment_id", "stable_id", "patches.0.wrong_text", "patches.0.correct_text"},
                "unresolvable": {"stable_id", "evidence.kind"},
                "source_defect": {"amendment_id", "wrong_text", "correct_text"},
            }[kind]
            for bad in ((None,) if field in required else ()) + (False, 7, [], {}):
                yield pytest.param(kind, field, bad, id=f"{kind}-{field}-{type(bad).__name__}")
    for field in ("parse_error", "date_published"):
        for bad in (False, 7, [], {}):
            yield pytest.param("official", field, bad, id=f"official-{field}-{type(bad).__name__}")
    for kind in _RECORD_NAMES:
        for bad in ("", " ", "not-an-id", "123/2020x", "1776/1995x", "2020/123x", "2020/-1",
                    "123/2020/7", "123/1800", "123 /2020", "2020/ 123", "123/20²0", "20²0/123", "¹²³/2020", "2020/¹²³",
                    "١٢٣/2020", "2020/١٢٣", "１２３/2020", "2020/１２３"):
            yield pytest.param(kind, "amendment_id", bad, id=f"{kind}-amendment_id-{bad!r}")
    for kind, field, minimum in (("official", "correction_index", 0),
                                  ("overlay", "patches.0.expected_apply_count", 1),
                                  ("source_defect", "expected_apply_count", 1)):
        for bad in (True, False, [], {}, "1", 1.0, float("inf"), -float("inf"), float("nan"), minimum - 1):
            yield pytest.param(kind, field, bad, id=f"{kind}-{field}-{bad!r}")
    for kind, field in (("overlay", "span_verified"), ("unresolvable", "manual_review_required"),
                        ("unresolvable", "evidence.alternative_pit_filter")):
        for bad in (0, 1, "false", [], {}):
            yield pytest.param(kind, field, bad, id=f"{kind}-{field}-{bad!r}")
    for kind, field, values in (
        ("overlay", "patches", (None, {}, "patch", [], [None], [[]])),
        ("unresolvable", "evidence", (None, [], "evidence", {})),
        ("unresolvable", "evidence.kind", ("", " ")),
        ("overlay", "stable_id", ("", " ")),
        ("unresolvable", "stable_id", ("", " ")),
        ("source_defect", "wrong_text", ("", " ")),
        ("source_defect", "correct_text", ("", " ", "old text")),
    ):
        for bad in values:
            yield pytest.param(kind, field, bad, id=f"{kind}-{field}-{bad!r}")
    for kind, fields in {
        "official": ("amendment_id", "correction_type", "wrong_text", "correct_text"),
        "overlay": ("amendment_id", "stable_id", "patches", "patches.0.wrong_text", "patches.0.correct_text"),
        "unresolvable": ("stable_id", "evidence", "evidence.kind"),
        "source_defect": ("amendment_id", "wrong_text", "correct_text"),
    }.items():
        for field in fields:
            yield pytest.param(kind, field, ..., id=f"{kind}-{field}-missing")


def _change_field(row: dict, field: str, value) -> None:
    keys = field.split(".")
    target = row
    for key in keys[:-1]:
        target = target[int(key)] if key.isdigit() else target[key]
    if value is ...:
        del target[keys[-1]]
    else:
        target[keys[-1]] = value


@pytest.mark.parametrize(("kind", "field", "bad"), _raw_record_cases())
def test_raw_record_fields_refuse_before_matching_or_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, field: str, bad,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind != "source_defect":
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    _write_correction_record(finland, kind, row)
    expected = {"official": b"official text", "overlay": b"overlaid text",
                "unresolvable": b"old text", "source_defect": b"defect text"}[kind]
    assert expected in _correct_synthetic_source()  # supported, warm control
    _change_field(row, field, bad)
    path = _write_correction_record(finland, kind, row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _correct_synthetic_source()
    error = refused.value
    assert error.rule_id == "FI.DATA_INPUT_UNUSABLE"
    assert error.path == path
    assert str(path) in str(error)
    assert ("line 3" if path.suffix == ".jsonl" else "record 1") in error.reason
    assert field.split(".")[-1] in error.reason


@pytest.mark.parametrize("kind", _RECORD_NAMES)
@pytest.mark.parametrize("strict", (False, True))
def test_raw_record_refusal_propagates_through_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, strict: bool,
) -> None:
    _read_2022_661()
    finland = _canonical_root_for_replay(tmp_path, monkeypatch)
    path = finland / _RECORD_NAMES[kind]
    path.unlink()  # replace the scratch symlink, never change corpus inputs
    row = _correction_record(kind)
    row["amendment_id"] = "123/2020x"
    _write_correction_record(finland, kind, row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _replay_2019_1497_base(strict=strict)
    assert refused.value.path == path
    assert "amendment_id" in refused.value.reason


@pytest.mark.parametrize("kind", _RECORD_NAMES)
def test_empty_required_files_are_valid_no_record_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    for name in _REQUIRED_CORRIGENDUM_INPUTS:
        (finland / name).write_text("", encoding="utf-8")
    _write_correction_record(finland, kind, _correction_record(kind))
    _correct_synthetic_source()
    (finland / _RECORD_NAMES[kind]).write_text("", encoding="utf-8")
    assert _correct_synthetic_source() == b"<body><p>old text</p></body>"


@pytest.mark.parametrize("kind", _RECORD_NAMES)
@pytest.mark.parametrize("flag", (False, True))
def test_supported_optional_record_fields_preserve_correction_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, flag: bool,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind in ("overlay", "unresolvable"):
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    optional = {
        "official": {"statute_id": "2019/321", "lang": "fi", "location_desc": "",
                     "correction_index": 0, "extraction_source": "manual", "parse_error": None,
                     "date_published": "1.1.2020" if flag else None},
        "overlay": {"rule_id": "FINLAND.CORR.EXTRACTION_RETRY", "family": "extraction_retry",
                    "source_pdf_witness": "target", "span_verified": flag, "verified_at": "2026-11-17"},
        "unresolvable": {"amendment_id": "2020/123", "rule_id": "FINLAND.CORR.UNRESOLVABLE.BYTE_ANCHOR_ABSENT",
                         "source_pdf_witness": "target", "correction_type": "prose",
                         "verified_at": "2026-11-17", "manual_review_required": flag,
                         "evidence": {"kind": "byte_anchor_absent", "detail": "anchor absent",
                                      "alternative_pit_filter": flag}},
        "source_defect": {"notes": "source typo", "expected_apply_count": 1},
    }[kind]
    row.update(optional)
    if kind == "overlay":
        row["patches"][0]["expected_apply_count"] = 1
    _write_correction_record(finland, kind, row)
    expected = {"official": b"official text", "overlay": b"overlaid text",
                "unresolvable": b"old text", "source_defect": b"defect text"}[kind]
    assert expected in _correct_synthetic_source()


@pytest.mark.parametrize("kind", _RECORD_NAMES)
@pytest.mark.parametrize("amendment_id,engine_id", (("123/2020", "2020/123"), ("2020/123", "2020/123"),
                                                   ("1776/1995", "1995/1776"), ("2015/1752", "2015/1752")))
def test_supported_amendment_id_ordering_reaches_the_bound_amendment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, amendment_id: str, engine_id: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    row = _correction_record(kind)
    row["amendment_id"] = amendment_id
    if kind in ("overlay", "unresolvable"):
        official = _correction_record("official")
        official["amendment_id"] = amendment_id
        _write_correction_record(finland, "official", official)
    _write_correction_record(finland, kind, row)
    result = corrigendum.apply_amendment_source_corrections(b"<body><p>old text</p></body>", engine_id)
    expected = {"official": b"official text", "overlay": b"overlaid text",
                "unresolvable": b"old text", "source_defect": b"defect text"}[kind]
    assert expected in result.source_bytes
    assert bool(result.body_patch_op_ids) is (kind != "unresolvable")


@pytest.mark.parametrize("kind", ("overlay", "unresolvable"))
@pytest.mark.parametrize("field,bad", (("correction_index", []), ("wrong_text", None), ("amendment_id", "123/2020x")))
def test_official_fields_are_checked_even_when_a_matching_record_suppresses_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, field: str, bad,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    _write_correction_record(finland, kind, _correction_record(kind))
    row = _correction_record("official")
    _write_correction_record(finland, "official", row)
    _correct_synthetic_source()
    row[field] = bad
    path = _write_correction_record(finland, "official", row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match=field) as refused:
        _correct_synthetic_source()
    assert refused.value.path == path


def test_unextracted_tool_evidence_does_not_become_a_replay_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    row = _correction_record("official")
    del row["wrong_text"]
    path = _write_correction_record(finland, "official", row)
    assert corrigendum_records.load_official_records(path) == [row]
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="wrong_text"):
        _correct_synthetic_source()
    row["wrong_text"] = "old text"
    row["stable_id"] = 7
    _write_correction_record(finland, "official", row)
    assert corrigendum_records.load_official_records(path)[0]["stable_id"] == "7"
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="stable_id"):
        _correct_synthetic_source()


@pytest.mark.parametrize("source_pdf", (None, "", " "))
def test_missing_official_id_requires_a_bindable_derivation_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_pdf: str | None,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    row = _correction_record("official")
    del row["stable_id"]
    if source_pdf is None:
        del row["source_pdf"]
    else:
        row["source_pdf"] = source_pdf
    path = _write_correction_record(finland, "official", row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="source_pdf") as refused:
        _correct_synthetic_source()
    assert refused.value.path == path


@pytest.mark.parametrize("kind", ("unresolvable", "source_defect"))
def test_yaml_refusal_names_the_actual_record_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    first = _correction_record(kind)
    second = _correction_record(kind)
    second["amendment_id"] = "not-an-id"
    path = finland / _RECORD_NAMES[kind]
    path.write_text(yaml.safe_dump([first, second]), encoding="utf-8")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _correct_synthetic_source()
    assert refused.value.path == path
    assert "record 2: amendment_id:" in refused.value.reason


@pytest.mark.parametrize("stable_id", (None, "", " "))
@pytest.mark.parametrize("index", (None, 0, 2))
def test_missing_official_id_derives_only_from_checked_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stable_id: str | None, index: int | None,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    row = _correction_record("official")
    if stable_id is None:
        del row["stable_id"]  # omission and optional null both permit checked derivation
    else:
        row["stable_id"] = stable_id
    if index is not None:
        row["correction_index"] = index
    _write_correction_record(finland, "official", row)
    overlay = _correction_record("overlay")
    overlay["stable_id"] = f"target#{index if index is not None else 0}"
    _write_correction_record(finland, "overlay", overlay)
    assert b"overlaid text" in _correct_synthetic_source()
    row["source_pdf"] = ""
    _write_correction_record(finland, "official", row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="source_pdf"):
        _correct_synthetic_source()


@pytest.mark.parametrize("bad", (7, ["target#0"]))
def test_malformed_official_identity_cannot_match_unresolvable_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    skip = _correction_record("unresolvable")
    skip["stable_id"] = str(bad)
    _write_correction_record(finland, "unresolvable", skip)
    official = _correction_record("official")
    _write_correction_record(finland, "official", official)
    assert b"official text" in _correct_synthetic_source()
    official["stable_id"] = bad
    _write_correction_record(finland, "official", official)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="stable_id"):
        _correct_synthetic_source()


@pytest.mark.parametrize("kind", ("official", "overlay"))
@pytest.mark.parametrize("residual", ("empty", "same", "parse_error"))
def test_extraction_residuals_still_validate_all_record_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, residual: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    row = _correction_record(kind)
    patch = row if kind == "official" else row["patches"][0]
    if residual == "empty":
        patch["wrong_text"] = ""
    elif residual == "same":
        patch["correct_text"] = patch["wrong_text"]
    elif kind == "official":
        row["parse_error"] = "extractor could not read the text"
    else:
        patch["wrong_text"] = " "
    _write_correction_record(finland, kind, row)
    corrigendum.clear_misapplied_records()
    assert _correct_synthetic_source() == b"<body><p>old text</p></body>"
    if kind == "overlay":
        assert any(r["reason"] == "FINLAND.CORRIGENDUM_RETRY_OVERLAY_EMPTY_PATCHES"
                   for r in corrigendum.get_misapplied_records())
    # A residual's index/expected count is still a record field: classification
    # must not hide its malformed raw value.
    field = "correction_index" if kind == "official" else "expected_apply_count"
    (row if kind == "official" else patch)[field] = []
    _write_correction_record(finland, kind, row)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match=field):
        _correct_synthetic_source()


def test_source_defect_invalid_id_refuses_archived_source_after_warm_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.corpus_store import get_corpus_store

    _read_2022_661()
    xml = get_corpus_store(readonly=True).read_source("1995/1776")
    assert xml is not None
    finland = _canonical_root(tmp_path, monkeypatch)
    wrong = b"ei saada sen vakuutema olevasta pantista"
    correct = b"ei saada sen vakuutena olevasta pantista"
    good = corrigendum.apply_amendment_source_corrections(xml, "1995/1776")
    assert wrong not in good.source_bytes and correct in good.source_bytes
    assert "body_patch/1995/1776/0" in good.body_patch_op_ids
    path = finland / _RECORD_NAMES["source_defect"]
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))
    selected = [row for row in rows if row["wrong_text"] == wrong.decode()]
    assert len(selected) == 1
    selected[0]["amendment_id"] = "1776/1995x"
    path.unlink()
    path.write_text(yaml.safe_dump(rows, allow_unicode=True), encoding="utf-8")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable, match="amendment_id") as refused:
        corrigendum.apply_amendment_source_corrections(xml, "1995/1776")
    assert refused.value.path == path


def _plan_2019_1497(*, strict: bool):
    """The production replay planner with the collaborators ``replay_xml`` passes it.

    A full ``replay_xml`` of 2019/1497 currently ends in the inherited
    transparent-family assembly refusal, so the plan (which ``replay_xml``
    forwards into its findings) is the observed product here.
    """
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.amendment_selection import resolve_applicable_amendment_records
    from lawvm.finland.corpus import get_consolidated_oracle_suspect
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.replay_pipeline import prepare_replay_plan
    from lawvm.finland.strict_profile import default_finland_strict_profile

    return prepare_replay_plan(
        "2019/1497",
        mode="legal_pit",
        strict_profile=default_finland_strict_profile() if strict else None,
        corpus=get_corpus_store(readonly=True),
        stop_before="2020/758",
        label_postprocessor=_fi_label_postprocessor,
        get_replay_profile=get_replay_profile,
        resolve_applicable_amendment_records=resolve_applicable_amendment_records,
        get_consolidated_oracle_suspect=get_consolidated_oracle_suspect,
        extract_inline_corrections=corrigendum.extract_inline_corrections,
    )


@pytest.fixture(scope="module")
def shared_attachment_parse_cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("attachment_ir_cache")


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("store_present", [False, True])
def test_absent_attachment_ir_store_is_a_named_replay_observation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shared_attachment_parse_cache: Path,
    store_present: bool,
    strict: bool,
) -> None:
    """OPTIONAL input: the plan stays lenient (strict too) and names the absent store.

    The replay fold does not consume attachment supplements, so legal state is
    unchanged; the observation tells the reader the supplements were parsed
    live instead of read from the store.
    """
    _read_2022_661()  # skip cleanly when the farchive is absent
    finland = _canonical_root_for_replay(tmp_path, monkeypatch)
    # Share one content-addressed parse memo across the parameters: it only
    # saves re-parsing the same PDF bytes live.
    (finland / ".attachment_ir_cache").symlink_to(shared_attachment_parse_cache)
    if store_present:
        (finland / "attachment_ir").mkdir()

    plan = _plan_2019_1497(strict=strict)

    assert plan.ctx.attachment_supplements  # supplements were still built
    observed = [f for f in plan.data_input_findings if f.kind == "FI.ATTACHMENT_IR_STORE_ABSENT"]
    if store_present:
        assert observed == []
        return
    assert len(observed) == 1
    finding = observed[0]
    assert finding.role == "observation" and finding.blocking is False
    assert finding.source_statute == "2019/1497"
    assert finding.detail["store_path"] == str(finland.resolve() / "attachment_ir")
    assert finding.detail["attachment_pdfs"]


@pytest.mark.parametrize("kind", _RECORD_NAMES)
def test_optional_null_fields_mean_absent_at_replay_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind in ("overlay", "unresolvable"):
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    if kind == "source_defect":
        del row["correction_type"]
    _write_correction_record(finland, kind, row)
    xml = (b'<act><preamble><block name="substitutions">old text</block></preamble><body/></act>'
           if kind == "source_defect" else b'<body><p>old text</p></body>')
    before = corrigendum.apply_amendment_source_corrections(xml, "2020/123")
    assert bool(before.correction_op_ids) is (kind != "unresolvable")
    fields = {
        "official": ("stable_id", "statute_id", "location_desc", "extraction_source", "lang",
                     "parse_error", "date_published", "correction_index"),
        "overlay": ("rule_id", "family", "source_pdf_witness", "verified_at", "span_verified"),
        "unresolvable": ("amendment_id", "rule_id", "source_pdf_witness", "correction_type",
                         "verified_at", "manual_review_required"),
        "source_defect": ("correction_type", "notes", "expected_apply_count"),
    }[kind]
    row.update(dict.fromkeys(fields))
    if kind == "overlay":
        row["patches"][0]["expected_apply_count"] = None
    if kind == "unresolvable":
        row["evidence"].update(detail=None, alternative_pit_filter=None)
    _write_correction_record(finland, kind, row)
    assert corrigendum.apply_amendment_source_corrections(xml, "2020/123") == before


@pytest.mark.parametrize("kind", ("official", "overlay", "unresolvable"))
def test_maintenance_writer_roundtrip_remains_eligible_for_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind in ("overlay", "unresolvable"):
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    if kind == "overlay":
        del row["correction_type"]  # writer emits null; replay defaults to johtolause
    if kind == "official":
        del row["source_pdf"]  # stable_id supplies the identity
    path = _write_correction_record(finland, kind, row)
    load, write = {
        "official": (corrigendum_records.load_official_records, corrigendum_records.write_official_records),
        "overlay": (corrigendum_records.load_retry_overlay_records, corrigendum_records.write_retry_overlay_records),
        "unresolvable": (corrigendum_records.load_unresolvable_overrides, corrigendum_records.write_unresolvable_overrides),
    }[kind]
    xml = (b'<act><preamble><block name="substitutions">old text</block></preamble><body/></act>'
           if kind == "overlay" else b'<body><p>old text</p></body>')
    before = corrigendum.apply_amendment_source_corrections(xml, "2020/123")
    loaded = load(path)
    assert loaded == [row]
    write(loaded, path)
    reloaded = load(path)
    assert len(reloaded) == 1
    assert all(reloaded[0][field] == value for field, value in row.items())
    after = corrigendum.apply_amendment_source_corrections(xml, "2020/123")
    assert after == before
    assert bool(after.correction_op_ids) is (kind != "unresolvable")


@pytest.mark.parametrize("separator", (" ", "\u2028", "\u2029", "\u0085"))
@pytest.mark.parametrize("kind", ("official", "overlay"))
def test_jsonl_writer_unicode_roundtrip_still_corrects_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, separator: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind == "overlay":
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    field = "location_desc" if kind == "official" else "source_pdf_witness"
    row[field] = f"first{separator}second"
    load, write = {
        "official": (corrigendum_records.load_official_records, corrigendum_records.write_official_records),
        "overlay": (corrigendum_records.load_retry_overlay_records, corrigendum_records.write_retry_overlay_records),
    }[kind]
    path = finland / _RECORD_NAMES[kind]
    write([row], path)
    # The real writers emit these characters literally in a single valid JSON row.
    assert json.loads(path.read_text(encoding="utf-8"))[field] == row[field]
    loaded = load(path)
    assert len(loaded) == 1
    assert loaded[0][field] == row[field]
    result = corrigendum.apply_amendment_source_corrections(
        b"<body><p>old text</p></body>", "2020/123"
    )
    expected = b"official text" if kind == "official" else b"overlaid text"
    assert expected in result.source_bytes and b"old text" not in result.source_bytes
    assert result.body_patch_op_ids == ("body_patch/2020/123/0",)


@pytest.mark.parametrize("terminator", (b"\n", b"\r\n"))
def test_jsonl_physical_lines_keep_positions_and_parse_errors(
    tmp_path: Path, terminator: bytes,
) -> None:
    path = tmp_path / "records.jsonl"
    row = {"text": "first\u2028second\u2029third\u0085fourth"}
    encoded = json.dumps(row, ensure_ascii=False).encode("utf-8")
    content = terminator + encoded + terminator * 2 + b"{}" + terminator
    path.write_bytes(content)
    assert list(corrigendum_records.read_correction_jsonl(path, effect="test")) == [
        ("line 2", row), ("line 4", {}),
    ]
    path.write_bytes(content + b"{" + terminator)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        list(corrigendum_records.read_correction_jsonl(path, effect="test"))
    assert refused.value.path == path
    assert "line 5: JSONDecodeError" in str(refused.value)
    assert isinstance(refused.value.__cause__, json.JSONDecodeError)


@pytest.mark.parametrize("terminator", ("\n", "\r\n"))
@pytest.mark.parametrize("kind", ("official", "overlay"))
def test_jsonl_whitespace_only_lines_preserve_records_positions_and_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, terminator: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind == "overlay":
        _write_correction_record(finland, "official", _correction_record("official"))
    first = _correction_record(kind)
    second = _correction_record(kind)
    second.update(stable_id="other#0", amendment_id="124/2020")
    path = finland / _RECORD_NAMES[kind]
    content = terminator.join((" ", json.dumps(first), " \t\u0085\v\f ", json.dumps(second), "\t", ""))
    path.write_bytes(content.encode("utf-8"))
    load = (corrigendum_records.load_official_records if kind == "official"
            else corrigendum_records.load_retry_overlay_records)
    assert load(path) == [first, second]
    assert list(corrigendum_records.read_correction_jsonl(path, effect="test")) == [
        ("line 2", first), ("line 4", second),
    ]
    result = corrigendum.apply_amendment_source_corrections(
        b"<body><p>old text</p></body>", "2020/123"
    )
    expected = b"official text" if kind == "official" else b"overlaid text"
    assert b"<p>" + expected + b"</p>" in result.source_bytes
    assert b"old text" not in result.source_bytes
    assert result.body_patch_op_ids == ("body_patch/2020/123/0",)
    path.write_bytes((content + "{" + terminator).encode("utf-8"))
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _correct_synthetic_source()
    assert refused.value.path == path
    assert "line 6: JSONDecodeError" in str(refused.value)
    assert isinstance(refused.value.__cause__, json.JSONDecodeError)


def test_jsonl_rejects_objects_separated_by_bare_cr(tmp_path: Path) -> None:
    path = tmp_path / "records.jsonl"
    path.write_bytes(b"\n{}\r{}\n")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        list(corrigendum_records.read_correction_jsonl(path, effect="test"))
    assert "line 2: JSONDecodeError" in str(refused.value)


_YAML_SCALAR_FAILURES = (
    pytest.param("!!timestamp invalid", AttributeError, id="tagged-timestamp"),
    pytest.param("!!bool invalid", KeyError, id="tagged-bool"),
    pytest.param("!!int ''", IndexError, id="empty-int"),
    pytest.param("!!int '+'", IndexError, id="sign-only-int"),
    pytest.param("!!float ''", IndexError, id="empty-float"),
    pytest.param("2026-13-01", ValueError, id="invalid-date"),
)


@pytest.mark.parametrize(("scalar", "cause"), _YAML_SCALAR_FAILURES)
@pytest.mark.parametrize("kind", ("unresolvable", "source_defect"))
def test_yaml_scalar_failure_names_input_at_maintenance_and_source_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, scalar: str, cause: type[Exception],
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    path = finland / _RECORD_NAMES[kind]
    document = yaml.safe_dump([_correction_record(kind)])
    load = (corrigendum_records.load_unresolvable_overrides if kind == "unresolvable"
            else corrigendum_records.load_source_defect_records)
    path.write_text(document + "  verified_at: " + json.dumps(scalar) + "\n", encoding="utf-8")
    assert load(path)[0]["verified_at"] == scalar
    expected = b"first text" if kind == "unresolvable" else b"defect text"
    assert expected in _correct_synthetic_source()  # Quoted metadata remains text.
    path.write_text(document + "  verified_at: " + scalar + "\n", encoding="utf-8")
    for consume in (lambda: load(path), _correct_synthetic_source):
        with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
            consume()
        assert refused.value.path == path
        assert "FI.DATA_INPUT_UNUSABLE" in str(refused.value)
        assert str(path) in str(refused.value) and cause.__name__ in str(refused.value)
        assert isinstance(refused.value.__cause__, cause)


@pytest.mark.parametrize(("scalar", "cause"), _YAML_SCALAR_FAILURES)
@pytest.mark.parametrize("strict", (False, True))
@pytest.mark.parametrize("kind", ("unresolvable", "source_defect"))
def test_yaml_scalar_failure_propagates_through_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, strict: bool,
    scalar: str, cause: type[Exception],
) -> None:
    _read_2022_661()
    finland = _canonical_root_for_replay(tmp_path, monkeypatch)
    path = finland / _RECORD_NAMES[kind]
    path.unlink()  # Never write through a real-data symlink.
    path.write_text(
        yaml.safe_dump([_correction_record(kind)]) + "  verified_at: " + scalar + "\n",
        encoding="utf-8",
    )
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _replay_2019_1497_base(strict=strict)
    assert refused.value.path == path
    assert "FI.DATA_INPUT_UNUSABLE" in str(refused.value)
    assert str(path) in str(refused.value) and cause.__name__ in str(refused.value)
    assert isinstance(refused.value.__cause__, cause)


@pytest.mark.parametrize(("scalar", "cause"), (
    ("!!int invalid", ValueError),
    ("1" + ":00" * 200 + ".1", OverflowError),
), ids=("invalid-int", "overflowing-float"))
def test_yaml_numeric_scalar_failure_names_input(
    tmp_path: Path, scalar: str, cause: type[Exception],
) -> None:
    path = tmp_path / "records.yaml"
    path.write_text("value: " + scalar + "\n", encoding="utf-8")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        corrigendum_records.read_correction_yaml(path, effect="test")
    assert refused.value.path == path
    assert cause.__name__ in str(refused.value)
    assert isinstance(refused.value.__cause__, cause)


@pytest.mark.parametrize("kind", ("jsonl", "yaml"))
@pytest.mark.parametrize("failure", (Exception, TypeError, RuntimeError))
def test_decoder_call_exceptions_name_input_and_keep_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, failure: type[Exception],
) -> None:
    path = tmp_path / ("records." + kind)
    path.write_text("[]\n", encoding="utf-8")
    error = failure("unexpected decoder failure")

    def fail(_text):
        raise error

    monkeypatch.setattr(json if kind == "jsonl" else yaml, "loads" if kind == "jsonl" else "safe_load", fail)
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        if kind == "jsonl":
            list(corrigendum_records.read_correction_jsonl(path, effect="test"))
        else:
            corrigendum_records.read_correction_yaml(path, effect="test")
    assert refused.value.path == path
    assert str(path) in str(refused.value) and failure.__name__ in str(refused.value)
    assert refused.value.__cause__ is error
    if kind == "jsonl":
        assert "line 1" in str(refused.value)


@pytest.mark.parametrize("kind", ("jsonl", "yaml"))
def test_decoder_memory_error_propagates_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    path = tmp_path / ("records." + kind)
    path.write_text("[]\n", encoding="utf-8")
    error = MemoryError("decoder allocation failed")

    def fail(_text):
        raise error

    monkeypatch.setattr(json if kind == "jsonl" else yaml, "loads" if kind == "jsonl" else "safe_load", fail)
    with pytest.raises(MemoryError) as raised:
        if kind == "jsonl":
            list(corrigendum_records.read_correction_jsonl(path, effect="test"))
        else:
            corrigendum_records.read_correction_yaml(path, effect="test")
    assert raised.value is error


@pytest.mark.parametrize("kind", ("official", "overlay"))
def test_jsonl_integer_limit_names_input_at_maintenance_and_source_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    finland = _synthetic_correction_root(tmp_path)
    (finland / _RECORD_NAMES["source_defect"]).write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    if kind == "overlay":
        _write_correction_record(finland, "official", _correction_record("official"))
    row = _correction_record(kind)
    row["correction_index"] = 2
    path = _write_correction_record(finland, kind, row)
    load = (corrigendum_records.load_official_records if kind == "official"
            else corrigendum_records.load_retry_overlay_records)
    assert load(path)[0]["correction_index"] == 2
    expected = b"official text" if kind == "official" else b"overlaid text"
    assert expected in _correct_synthetic_source()
    path.write_text("\n\n" + json.dumps(row).replace('"correction_index": 2', '"correction_index": ' + "1" * 5000) + "\n",
                    encoding="utf-8")
    for consume in (lambda: load(path), _correct_synthetic_source):
        with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
            consume()
        assert refused.value.path == path
        assert "FI.DATA_INPUT_UNUSABLE" in str(refused.value)
        assert str(path) in str(refused.value) and "line 3: ValueError" in str(refused.value)
        assert isinstance(refused.value.__cause__, ValueError)


@pytest.mark.parametrize("strict", (False, True))
@pytest.mark.parametrize("kind", ("official", "overlay"))
def test_jsonl_integer_limit_propagates_through_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, strict: bool,
) -> None:
    _read_2022_661()
    finland = _canonical_root_for_replay(tmp_path, monkeypatch)
    path = finland / _RECORD_NAMES[kind]
    path.unlink()
    row = _correction_record(kind)
    path.write_text("\n\n" + json.dumps(row)[:-1] + ', "correction_index": ' + "1" * 5000 + "}\n",
                    encoding="utf-8")
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        _replay_2019_1497_base(strict=strict)
    assert refused.value.path == path
    assert "FI.DATA_INPUT_UNUSABLE" in str(refused.value)
    assert str(path) in str(refused.value) and "line 3: ValueError" in str(refused.value)
    assert isinstance(refused.value.__cause__, ValueError)


@pytest.mark.parametrize("kind", ("official", "overlay", "adjudication", "source"))
@pytest.mark.parametrize("raw_row", (None, False, 3, "text", ["item"]))
def test_maintenance_jsonl_consumers_name_nonmapping_rows(
    tmp_path: Path, kind: str, raw_row: object,
) -> None:
    """Maintenance may retain incomplete fields, but every record is a mapping."""
    loaders = {
        "official": corrigendum_records.load_official_records,
        "overlay": corrigendum_records.load_retry_overlay_records,
        "adjudication": corrigendum_records.load_adjudication_records,
        "source": corrigendum_records.load_source_records,
    }
    path = tmp_path / f"{kind}.jsonl"
    first = {"stable_id": "first", "unfinished_extraction": True}
    path.write_text(json.dumps(first) + "\n" + json.dumps(raw_row) + "\n", encoding="utf-8")
    assert list(corrigendum_records.read_correction_jsonl(path, effect="test")) == [
        ("line 1", first), ("line 2", raw_row),
    ]
    with pytest.raises(corrigendum_records.FiRequiredDataInputUnusable) as refused:
        loaders[kind](path)
    assert refused.value.path == path
    assert refused.value.reason == "line 2: expected a mapping"
    assert "FI.DATA_INPUT_UNUSABLE" in str(refused.value)
    assert str(path) in str(refused.value)
    path.write_text(json.dumps(first) + "\n", encoding="utf-8")
    assert loaders[kind](path) == [first]
