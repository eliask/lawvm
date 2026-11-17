"""Evidence: FI corrigendum data silently vanishes when ``data/`` is absent.

The FI amendment-source correction waist (``corrigendum.get_patch_table`` ->
``CorrigendumPatchTable.load_from_source``) reads ``data/finland/*`` through
repo-relative module constants.  It honours neither
``LAWVM_CANONICAL_DATA_ROOT`` (which the farchive resolver and
``corpus_store.resolve_data_path`` do honour) nor any fail-closed check: a
missing ``corrigendum_official_fi.jsonl`` yields an empty patch table.

Witness: replaying 2009/1599 from a checkout without ``data/`` finds the
farchive via ``LAWVM_CANONICAL_DATA_ROOT`` but silently drops the official
Finlex corrigendum for amendment 2022/661 (johtolause "17 §:ään uusi 3, 5 ja 6
momentti" -> "uusi 2, 3, 5 ja 6 momentti"), so the amendment source is 54 bytes
shorter and section 17 is split differently.  No error, no finding.

Both tests are strict xfails naming the defect; they flip to XPASS (and fail the
suite) when the reader refuses / records a named diagnostic, or resolves through
the canonical data root.
"""

from pathlib import Path

import pytest

from lawvm.finland import corrigendum, corrigendum_records


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FI corrigendum loader returns an empty patch table when its data files "
        "are absent: no refusal, no named diagnostic (root AGENTS.md section 1.10)"
    ),
)
def test_absent_corrigendum_data_is_not_a_silent_empty_patch_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "no_data" / "finland"
    monkeypatch.setattr(corrigendum_records, "_OFFICIAL_JSONL", missing / "corrigendum_official_fi.jsonl")
    monkeypatch.setattr(corrigendum_records, "_ADJUDICATIONS_JSONL", missing / "corrigendum_adjudications_fi.jsonl")
    monkeypatch.setattr(corrigendum, "_RETRY_OVERLAYS_JSONL", missing / "corrigendum_retry_overlays_fi.jsonl")
    monkeypatch.setattr(corrigendum, "_UNRESOLVABLE_YAML", missing / "corrigendum_unresolvable_fi.yaml")
    monkeypatch.setattr(corrigendum, "_SOURCE_DEFECT_YAML", missing / "source_defect_fixes_fi.yaml")
    try:
        table = corrigendum.CorrigendumPatchTable.load_from_source()
    except Exception:
        return  # refusal is an acceptable fail-closed outcome
    # A named diagnostic is the other acceptable outcome; an empty table with no
    # trace of the missing input is the defect.
    assert table.unsupported_patches(), (
        "no corrigendum data was found and the loader neither refused nor "
        "recorded a diagnostic; amendment sources are served uncorrected"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FI corrigendum paths are repo-relative and ignore LAWVM_CANONICAL_DATA_ROOT, "
        "unlike farchive_paths / corpus_store.resolve_data_path"
    ),
)
def test_corrigendum_records_path_honours_canonical_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canonical = tmp_path / "canonical"
    official = canonical / "data" / "finland" / "corrigendum_official_fi.jsonl"
    official.parent.mkdir(parents=True)
    official.write_text("", encoding="utf-8")
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(canonical))
    assert corrigendum_records.default_patch_records_path() == official
