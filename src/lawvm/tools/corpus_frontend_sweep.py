"""Availability sweep across frontend corpora.

Each slot names the archive, the locator pattern, and the parser product.
Missing archives stay missing. Japan and Korea are not ``IRStatute``
producers: a probe calls their own parsers and reports native labels
against the structural-identifier check. It does not invent a
``LegalAddress`` for them.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lawvm.core.address_label_residue import structural_label_residue
from lawvm.corpus_store import resolve_farchive_path

@dataclass(frozen=True, slots=True)
class FrontendCorpusSlot:
    """One frontend's archive and the product its parser actually returns."""

    code: str
    archive_name: str
    explicit_env: str
    locator_pattern: str
    product: str


SLOTS: tuple[FrontendCorpusSlot, ...] = (
    FrontendCorpusSlot("fi", "finlex.farchive", "LAWVM_FARCHIVE_DB", "finlex://sd/%/fin/main.xml", "irstatute"),
    FrontendCorpusSlot("uk", "uk_legislation.farchive", "LAWVM_UK_FARCHIVE_DB", "%.xml", "irstatute"),
    FrontendCorpusSlot("no", "norway.farchive", "LAWVM_NO_FARCHIVE_DB", "%.xml", "irstatute"),
    FrontendCorpusSlot("se", "sweden.farchive", "LAWVM_SE_FARCHIVE_DB", "%.html", "not_irstatute_bytes"),
    FrontendCorpusSlot("ee", "ee_riigiteataja.farchive", "LAWVM_EE_FARCHIVE_DB", "%.xml", "no_irstatute_adapter"),
    FrontendCorpusSlot("nz", "nz_legislation.farchive", "LAWVM_NZ_FARCHIVE_DB", "%.xml", "no_irstatute_adapter"),
    FrontendCorpusSlot("us", "us_federal.farchive", "LAWVM_US_FARCHIVE_DB", "%.xml", "no_irstatute_adapter"),
    FrontendCorpusSlot("eu", "eu_cellar.farchive", "LAWVM_EU_FARCHIVE_DB", "%.fmx4.xml", "no_irstatute_adapter"),
    FrontendCorpusSlot("jp", "japan.farchive", "LAWVM_JAPAN_FARCHIVE_DB", "jp://law/%/revision/%.xml", "jp_law_document"),
    FrontendCorpusSlot("kr", "korea.farchive", "LAWVM_KOREA_FARCHIVE_DB", "kr://legalize/cache/detail/%.xml", "kr_observed_state"),
)


def slot_path(slot: FrontendCorpusSlot) -> tuple[Path, str]:
    """Resolve the archive path without creating it."""

    return resolve_farchive_path(slot.archive_name, explicit_env=slot.explicit_env)


def _label_rows(kind: str, label: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "label": label,
        "residue": list(structural_label_residue(kind, label)),
    }


def exercise_japan_witness() -> dict[str, Any]:
    """Parse one synthetic Law XML document and list native article labels.

    The title ``第一条`` is display text. The structural number is ``Num``.
    """

    from lawvm.japan.law_xml import parse_japanese_law_xml
    from lawvm.japan.models import JPRevisionId

    raw = """<?xml version="1.0" encoding="UTF-8"?>
<Law Era="Reiwa" Lang="ja" LawType="Act" Num="001" Year="06">
  <LawNum>令和六年法律第一号</LawNum>
  <LawBody><LawTitle>試験法</LawTitle><MainProvision>
    <Article Num="1"><ArticleTitle>第一条</ArticleTitle>
      <Paragraph Num="1"><Sentence>本文</Sentence></Paragraph>
    </Article>
  </MainProvision></LawBody>
</Law>
""".encode()
    revision = JPRevisionId.parse("401AC0000000001_20240101_000000000000000")
    document = parse_japanese_law_xml(
        raw,
        law_id="401AC0000000001",
        revision_id=revision,
        source_locator="jp://law/401AC0000000001/revision/witness.xml",
    )
    article = document.main_provision.descendants("article")[0] if document.main_provision else None
    rows = []
    if article is not None:
        rows.append(_label_rows("article", article.label or ""))
        title = next(
            (child.surface_text for child in article.children if child.role == "article_title"),
            "",
        )
        rows.append(_label_rows("article_title", title))
    return {
        "synthetic": True,
        "product": type(document).__name__,
        "title": document.title,
        "labels": rows,
    }


def exercise_korea_witness() -> dict[str, Any]:
    """Parse one synthetic 법령 document and list native identity keys."""

    from lawvm.korea.observed_state import parse_korean_law_xml

    raw = """<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="0022521998021915639">
  <기본정보><법령명_한글>시험령</법령명_한글><시행일자>19980219</시행일자></기본정보>
  <조문><조문단위 조문키="0001001"><조문번호>1</조문번호><조문제목>목적</조문제목>
    <조문내용>제1조(목적)</조문내용>
    <항><항번호>①</항번호><항내용>내용</항내용></항>
  </조문단위></조문>
</법령>
""".encode()
    state = parse_korean_law_xml(raw, source_locator="kr://fixture/witness.xml", mst="253527")
    rows = []
    if state.articles:
        article = state.articles[0]
        key = article.identity.key or ""
        leaf = key.split("/")[-1].split(":", 1)[-1]
        rows.append(_label_rows("article_key", leaf))
        rows.append(_label_rows("article_key_full", key))
        if article.children and article.children[0].identity.key:
            marker = article.children[0].identity.key.split(":")[-1]
            rows.append(_label_rows("paragraph", marker))
    return {
        "synthetic": True,
        "product": type(state).__name__,
        "authority": state.as_summary().get("authority"),
        "replay_operations": state.as_summary().get("replay_operations"),
        "labels": rows,
        "blocking": state.blocking,
    }


def _probe_archive(slot: FrontendCorpusSlot, path: Path, limit: int) -> dict[str, Any]:
    from farchive import Farchive

    archive = Farchive(str(path), readonly=True)
    try:
        locators = archive.locators(slot.locator_pattern)
    finally:
        archive.close()
    return {
        "probe_status": "archive_present",
        "locator_count": len(locators),
        "locator_sample": locators[:limit],
    }


def sweep_slot(slot: FrontendCorpusSlot, *, probe_limit: int) -> dict[str, Any]:
    """Report one frontend. Does not download and does not create an archive."""

    path, rule = slot_path(slot)
    row: dict[str, Any] = {
        "code": slot.code,
        "product": slot.product,
        "archive": str(path),
        "path_rule": rule,
        "locator_pattern": slot.locator_pattern,
    }
    if not path.exists():
        row["probe_status"] = "archive_missing"
        return row
    try:
        row.update(_probe_archive(slot, path, probe_limit))
    except Exception as exc:  # lawvm-failloud: probe boundary reports archive read failures as row status
        row["probe_status"] = "probe_failed"
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def sweep_frontends(*, probe_limit: int = 3, exercise_parsers: bool = False) -> dict[str, Any]:
    """Sweep every registered frontend slot."""

    report: dict[str, Any] = {
        "schema": "lawvm.frontend_corpus_sweep.v1",
        "nonclaim": (
            "Archive presence is not an IRStatute population. Japan and Korea "
            "parsers are not replay authority. Identifier residue on their "
            "native labels is a report, not a repaired address."
        ),
        "slots": [sweep_slot(slot, probe_limit=probe_limit) for slot in SLOTS],
    }
    if exercise_parsers:
        report["japan_witness"] = exercise_japan_witness()
        report["korea_witness"] = exercise_korea_witness()
    return report
