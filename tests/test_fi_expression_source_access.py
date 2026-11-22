"""D1 expression-aware source access fire drills (QA3 §10 Tranche 3).

These drills drive the PRODUCTION store surface (``TransparentCorpusStore``
methods that resolve a ``LegalExpressionRef``), never a private helper in
isolation. The drilled scenarios from QA3 §10 Tranche 3:

    FI→SV load order          — reading FI then SV for one work yields two
                                independent, digest-distinct source expressions
    SV→FI load order          — reverse order yields the same result (order
                                independence)
    negative-cache poisoning  — a Finnish missing-source marker for a work must
                                NOT suppress that work's Swedish source, and
                                vice versa (language-partitioned negative cache)
    strict missing-SV         — absent SV source returns None on the value
                                surface; the staged surface carries the honest
                                evidence account (no silent Finnish fallback)
    FRBR-language mismatch    — oracle selection for an SV expression selects
                                ONLY ``swe`` artifacts and never crosses to a
                                ``fin`` PIT for the same tag
    same work/version both    — fin@tag and swe@tag artifacts coexist; each
                                expression's oracle is its own artifact

The negative-cache partition is the guard under test: the locator
``finlex://missing/sd/{sid}/fin/main.xml`` must not satisfy a lookup for the
``swe/main.xml`` expression. This is the AGENTS.md §2.9 guard-liveness concern
inverted: a *real* guard (language isolation) must fire from production.
"""

from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.finland.language import (
    FinlandExpressionLanguage,
    finland_sid_to_work_ref,
)
from lawvm.finland.transparent_store import TransparentCorpusStore

def _make_source_xml(sid: str, lang: str, body_marker: str) -> bytes:
    year, num = sid.split("/", 1)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">\n'
        f'  <act name="statute">\n'
        f'    <meta><identification><FRBRWork><FRBRthis value="/akn/fi/act/statute/'
        f'{year}/{num}/{lang}@/main.xml"/></FRBRWork></identification></meta>\n'
        f'    <body><section eId="sec_1"><num>1</num><heading>Test</heading>'
        f'<content><p>{body_marker}</p></content></section></body>\n'
        f'  </act>\n'
        '</akomaNtoso>\n'
    ).encode()


def _make_oracle_xml(sid: str, lang: str, version: str, body_marker: str) -> bytes:
    """A consolidated PIT XML with a real FRBRExpression language+version."""
    year, num = sid.split("/", 1)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">\n'
        f'  <act name="statute">\n'
        f'    <meta><identification><FRBRWork><FRBRthis value="/akn/fi/act/statute-consolidated/'
        f'{year}/{num}/{lang}@{version}/!main"/></FRBRWork>'
        f'<FRBRExpression>'
        f'<FRBRlanguage language="{lang}"/>'
        f'<FRBRversionNumber value="{version}"/>'
        f'</FRBRExpression>'
        f'<FRBRManifestation><FRBRdate name="dateConsolidated" date="2024-01-01"/>'
        f'</FRBRManifestation></identification></meta>\n'
        f'    <body><section eId="sec_1"><num>1</num><heading>Test</heading>'
        f'<content><p>{body_marker}</p></content></section></body>\n'
        f'  </act>\n'
        '</akomaNtoso>\n'
    ).encode()


@pytest.fixture()
def archive(tmp_path: Path) -> Farchive:
    return Farchive(tmp_path / "test_expression_access.farchive")


@pytest.fixture()
def store(archive: Farchive) -> TransparentCorpusStore:
    return TransparentCorpusStore(archive=archive, cache_only=True)


def _refs() -> tuple[LegalExpressionRef, LegalExpressionRef, str]:
    work = finland_sid_to_work_ref("2012/688")
    fi_ref = LegalExpressionRef(work=work, language=LanguageTag(value=FinlandExpressionLanguage.FI.value))
    sv_ref = LegalExpressionRef(work=work, language=LanguageTag(value=FinlandExpressionLanguage.SV.value))
    return fi_ref, sv_ref, "2012/688"


# ---------------------------------------------------------------------------
# Fire drill: FI→SV and SV→FI load order (order independence)
# ---------------------------------------------------------------------------


def test_fi_then_sv_load_order(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd/{sid}/fin/main.xml",
        _make_source_xml(sid, "fin", "finnish-marker"),
        storage_class="xml",
    )
    store._archive.store(
        f"finlex://sd/{sid}/swe/main.xml",
        _make_source_xml(sid, "swe", "swedish-marker"),
        storage_class="xml",
    )

    fi_bytes = store.read_source_expression(fi_ref)
    sv_bytes = store.read_source_expression(sv_ref)

    assert fi_bytes is not None and b"finnish-marker" in fi_bytes
    assert sv_bytes is not None and b"swedish-marker" in sv_bytes
    assert fi_bytes != sv_bytes, "FI and SV source expressions must be distinct artifacts"


def test_sv_then_fi_load_order(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd/{sid}/fin/main.xml",
        _make_source_xml(sid, "fin", "finnish-marker"),
        storage_class="xml",
    )
    store._archive.store(
        f"finlex://sd/{sid}/swe/main.xml",
        _make_source_xml(sid, "swe", "swedish-marker"),
        storage_class="xml",
    )

    sv_bytes = store.read_source_expression(sv_ref)
    fi_bytes = store.read_source_expression(fi_ref)

    assert sv_bytes is not None and b"swedish-marker" in sv_bytes
    assert fi_bytes is not None and b"finnish-marker" in fi_bytes


# ---------------------------------------------------------------------------
# Fire drill: negative-cache poisoning is language-partitioned
# ---------------------------------------------------------------------------


def test_fi_missing_marker_does_not_suppress_sv_source(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(f"finlex://missing/sd/{sid}/fin/main.xml", b"404", storage_class="text")
    store._archive.store(
        f"finlex://sd/{sid}/swe/main.xml",
        _make_source_xml(sid, "swe", "swedish-marker"),
        storage_class="xml",
    )

    assert store.read_source_expression(fi_ref) is None
    sv_bytes = store.read_source_expression(sv_ref)
    assert sv_bytes is not None and b"swedish-marker" in sv_bytes


def test_sv_missing_marker_does_not_suppress_fi_source(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(f"finlex://missing/sd/{sid}/swe/main.xml", b"404", storage_class="text")
    store._archive.store(
        f"finlex://sd/{sid}/fin/main.xml",
        _make_source_xml(sid, "fin", "finnish-marker"),
        storage_class="xml",
    )

    assert store.read_source_expression(sv_ref) is None
    fi_bytes = store.read_source_expression(fi_ref)
    assert fi_bytes is not None and b"finnish-marker" in fi_bytes


# ---------------------------------------------------------------------------
# Fire drill: strict missing-SV — None on the value surface, honest staged read
# ---------------------------------------------------------------------------


def test_strict_missing_sv_no_silent_finnish_fallback(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd/{sid}/fin/main.xml",
        _make_source_xml(sid, "fin", "finnish-marker"),
        storage_class="xml",
    )

    assert store.read_source_expression(sv_ref) is None, (
        "an absent Swedish source must not silently fall back to Finnish"
    )
    assert store.read_source_expression(fi_ref) is not None

    staged = store.read_source_expression_staged(sv_ref)
    assert staged is None


def test_staged_sv_read_carries_witness(store: TransparentCorpusStore) -> None:
    _fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd/{sid}/swe/main.xml",
        _make_source_xml(sid, "swe", "swedish-marker"),
        storage_class="xml",
    )
    staged = store.read_source_expression_staged(sv_ref)
    assert staged is not None
    assert b"swedish-marker" in staged.value
    assert staged.evidence.witnesses, "staged SV read must carry a content witness"
    assert staged.authority.source_admission is not None
    assert staged.authority.effect_execution_authorization is False, (
        "source admission is footing, never replay authority"
    )


# ---------------------------------------------------------------------------
# Fire drill: FRBR-language mismatch — oracle selection stays in-language
# ---------------------------------------------------------------------------


def test_oracle_selection_never_crosses_language(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd-cons/{sid}/fin@20230671/main.xml",
        _make_oracle_xml(sid, "fin", "20230671", "finnish-oracle"),
        storage_class="xml",
    )
    store._archive.store(
        f"finlex://sd-cons/{sid}/swe@20230671/main.xml",
        _make_oracle_xml(sid, "swe", "20230671", "swedish-oracle"),
        storage_class="xml",
    )

    sv_oracle = store.read_oracle_expression(sv_ref)
    assert sv_oracle is not None and b"swedish-oracle" in sv_oracle, (
        "SV oracle selection must return the swe artifact"
    )
    fi_oracle = store.read_oracle_expression(fi_ref)
    assert fi_oracle is not None and b"finnish-oracle" in fi_oracle


def test_oracle_absent_in_sv_returns_none_not_fi(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd-cons/{sid}/fin@20230671/main.xml",
        _make_oracle_xml(sid, "fin", "20230671", "finnish-oracle"),
        storage_class="xml",
    )

    assert store.read_oracle_expression(sv_ref) is None, (
        "absent SV oracle must not be satisfied by the fin PIT of the same tag"
    )
    assert store.read_oracle_expression(fi_ref) is not None


# ---------------------------------------------------------------------------
# Fire drill: same work/version in both languages simultaneously
# ---------------------------------------------------------------------------


def test_same_work_and_version_in_both_languages(store: TransparentCorpusStore) -> None:
    fi_ref, sv_ref, sid = _refs()
    store._archive.store(
        f"finlex://sd-cons/{sid}/fin@20230671/main.xml",
        _make_oracle_xml(sid, "fin", "20230671", "finnish-oracle"),
        storage_class="xml",
    )
    store._archive.store(
        f"finlex://sd-cons/{sid}/swe@20230671/main.xml",
        _make_oracle_xml(sid, "swe", "20230671", "swedish-oracle"),
        storage_class="xml",
    )

    fi_oracle, fi_tag = store.read_oracle_expression_with_info(fi_ref)
    sv_oracle, sv_tag = store.read_oracle_expression_with_info(sv_ref)

    assert fi_tag == sv_tag == "20230671", "same keeper tag across both languages"
    assert fi_oracle is not None and sv_oracle is not None
    assert fi_oracle != sv_oracle, "both-language PITs coexist as distinct artifacts"

    versions = store.list_expression_versions(sv_ref)
    assert "20230671" in versions


@pytest.mark.parametrize(
    ("present_language", "archive_code", "absent_language"),
    [("fi", "fin", "sv"), ("sv", "swe", "fi")],
)
def test_expression_enumerator_excludes_missing_language(
    store: TransparentCorpusStore,
    present_language: str,
    archive_code: str,
    absent_language: str,
) -> None:
    _, _, sid = _refs()
    store._archive.store(
        f"finlex://sd/{sid}/{archive_code}/main.xml",
        _make_source_xml(sid, archive_code, "single-language source"),
        storage_class="xml",
    )

    assert store.list_expression_statute_ids(present_language) == [sid]
    assert store.list_expression_statute_ids(absent_language) == []


# ---------------------------------------------------------------------------
# Corpus drill: expression-aware reads against the real archive (offline)
# ---------------------------------------------------------------------------

_REAL_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]


def test_real_archive_expression_reads_offline() -> None:
    """Drive the production surface against the real archived corpus.

    Requires the locally mirrored ``data/finlex.farchive`` (present in dev);
    skipped when absent so CI stays hermetic. Asserts that 2012/688 exposes both
    language expressions and that oracle selection is language-isolated.
    """
    if not _REAL_ARCHIVE.exists():
        pytest.skip("data/finlex.farchive not present")
    store = TransparentCorpusStore(Farchive(_REAL_ARCHIVE, readonly=True), cache_only=True)
    try:
        fi_ref, sv_ref, sid = _refs()
        fi_src = store.read_source_expression(fi_ref)
        sv_src = store.read_source_expression(sv_ref)
        assert fi_src is not None and sv_src is not None
        assert fi_src != sv_src

        fi_or, fi_tag = store.read_oracle_expression_with_info(fi_ref)
        sv_or, sv_tag = store.read_oracle_expression_with_info(sv_ref)
        assert fi_or is not None and sv_or is not None
        assert fi_tag == sv_tag != "", "shared keeper tag across languages"
        assert fi_or != sv_or
    finally:
        store.close()


def test_real_archive_expression_enumerator_keeps_fin_and_swe_lanes_separate() -> None:
    """Check archive-backed enumeration and the exact source bytes for 2026/312."""
    if not _REAL_ARCHIVE.exists():
        pytest.skip("data/finlex.farchive not present")
    archive = Farchive(_REAL_ARCHIVE, readonly=True)
    store = TransparentCorpusStore(archive, cache_only=True)
    try:
        sid = "2026/312"
        work = finland_sid_to_work_ref(sid)
        fi_ids = set(store.list_expression_statute_ids("fi"))
        sv_ids = set(store.list_expression_statute_ids("sv"))
        assert {sid, "2012/688"} <= fi_ids
        assert {sid, "2012/688"} <= sv_ids

        fi_source = archive.get("finlex://sd/2026/312/fin/main.xml")
        sv_source = archive.get("finlex://sd/2026/312/swe/main.xml")
        assert fi_source and sv_source and fi_source != sv_source
        assert store.read_source_expression(
            LegalExpressionRef(work=work, language=LanguageTag(value="fi"))
        ) == fi_source
        assert store.read_source_expression(
            LegalExpressionRef(work=work, language=LanguageTag(value="sv"))
        ) == sv_source
    finally:
        store.close()
