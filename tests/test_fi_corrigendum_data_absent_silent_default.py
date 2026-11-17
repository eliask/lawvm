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

import pytest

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


@pytest.fixture(autouse=True)
def _fresh_patch_table():
    # The patch table is a process singleton; each test resolves its own root.
    corrigendum.reset_patch_table()
    yield
    corrigendum.reset_patch_table()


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
