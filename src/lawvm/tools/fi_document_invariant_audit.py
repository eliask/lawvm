"""Streaming corpus runner for the multilingual document invariant audit.

The runner intentionally keeps only one statute's parsed trees alive.  It
checks the official Finnish and Swedish source XML when present, plus the flat
document projection derived from each tree.  Findings are observations of the
corpus and LawVM's parser; they never authorize a repair or silently choose a
language as canonical.
"""

from collections import Counter
from dataclasses import dataclass
from collections.abc import Callable, Sequence

from lxml import etree

from lawvm.api.document_invariants import (
    DocumentInvariantFinding,
    DocumentInvariantReport,
    audit_document_trees,
)
from lawvm.api.profiles import adapter_for
from lawvm.api.service import SourceDocumentReader, _flat_rows
from lawvm.corpus_store import CorpusStore, get_corpus_store
from lawvm.core.ir import IRNode
from lawvm.core.address_label_residue import address_label_residues
from lawvm.finland.editorial_num_label import editorial_num_label_findings

@dataclass(frozen=True, slots=True)
class FiDocumentInvariantSummary:
    """Bounded aggregate for a corpus run; per-work reports can be streamed."""

    statutes_requested: int
    statutes_checked: int
    source_missing: int
    parse_errors: int
    bilingual_works: int
    source_language_counts: tuple[tuple[str, int], ...]
    finding_counts: tuple[tuple[str, int], ...]
    severity_counts: tuple[tuple[str, int], ...]
    example_findings: tuple[DocumentInvariantFinding, ...]

    @property
    def error_count(self) -> int:
        return sum(
            count
            for severity, count in self.severity_counts
            if severity == "error"
        )

    def to_jsonable(self) -> dict[str, object]:
        return {
            "kind": "lawvm.fi.document_invariant_audit.v1",
            "statutes_requested": self.statutes_requested,
            "statutes_checked": self.statutes_checked,
            "source_missing": self.source_missing,
            "parse_errors": self.parse_errors,
            "bilingual_works": self.bilingual_works,
            "source_language_counts": {
                language: count for language, count in self.source_language_counts
            },
            "finding_counts": {
                code: count for code, count in self.finding_counts
            },
            "severity_counts": {
                severity: count for severity, count in self.severity_counts
            },
            "errors": self.error_count,
            "example_findings": [
                finding.to_jsonable() for finding in self.example_findings
            ],
        }


def audit_fi_corpus(
    *,
    corpus: CorpusStore | None = None,
    statute_ids: Sequence[str] | None = None,
    limit: int = 0,
    include_flat: bool = True,
    on_report: Callable[[DocumentInvariantReport], None] | None = None,
    example_limit: int = 25,
) -> FiDocumentInvariantSummary:
    """Audit a bounded prefix (or all) of the available Finlex source corpus.

    ``limit=0`` means all source IDs.  The source reader has a one-tree cache;
    no list of parsed roots is retained.  If a language XML cannot be parsed,
    the error is emitted as ``DOC.SOURCE.PARSE_ERROR`` on that work's report
    and the other available language can still be audited.
    """

    owns_corpus = corpus is None
    active_corpus = corpus or get_corpus_store(readonly=True)
    try:
        selected_ids = tuple(sorted(statute_ids or active_corpus.list_statute_ids()))
        if limit > 0:
            selected_ids = selected_ids[:limit]
        adapter = adapter_for("fi")
        # One retained tree is enough to avoid reparsing within a work while
        # keeping the long corpus sweep bounded in memory.
        reader = SourceDocumentReader(adapter, cache_size=1)
        source_language_counts: Counter[str] = Counter()
        finding_counts: Counter[str] = Counter()
        severity_counts: Counter[str] = Counter()
        examples: list[DocumentInvariantFinding] = []
        source_missing = 0
        parse_errors = 0
        bilingual_works = 0

        for statute_id in selected_ids:
            engine_id = adapter.engine_work_id(statute_id)
            trees: dict[str, IRNode] = {}
            raw_num_labels: dict[str, dict[str, str]] = {}
            parse_findings: list[DocumentInvariantFinding] = []
            for language in adapter.language_codes():
                xml = reader.source_xml(engine_id, language)
                if xml is None:
                    continue
                source_language_counts[language] += 1
                try:
                    trees[language] = adapter.parse_document(xml, language)
                    raw_num_labels[language] = _raw_num_labels_by_e_id(xml)
                except Exception as exc:  # explicit per-source diagnostic boundary
                    parse_errors += 1
                    parse_findings.append(
                        DocumentInvariantFinding(
                            code="DOC.SOURCE.PARSE_ERROR",
                            severity="error",
                            work_id=statute_id,
                            language=language,
                            detail=(
                                f"{type(exc).__name__}: {str(exc)[:360]} "
                                f"(locator={adapter.source_locator(engine_id, language)!r})"
                            )[:400],
                        )
                    )

            if not trees:
                source_missing += 1
                parse_findings.append(
                    DocumentInvariantFinding(
                        code="DOC.SOURCE.MISSING",
                        severity="warning",
                        work_id=statute_id,
                        language=adapter.default_language,
                        detail="no supported-language source XML was available",
                    )
                )
            if len(trees) > 1:
                bilingual_works += 1

            flat_rows = (
                {language: tuple(_flat_rows(tree)) for language, tree in trees.items()}
                if include_flat
                else None
            )
            report = audit_document_trees(
                statute_id,
                trees,
                flat_rows=flat_rows,
                raw_num_labels=raw_num_labels,
            )
            for language, tree in trees.items():
                for residue in address_label_residues(tree):
                    parse_findings.append(
                        DocumentInvariantFinding(
                            code=f"DOC.SOURCE.{residue.code.upper()}",
                            severity="error",
                            work_id=statute_id,
                            language=language,
                            address="/".join(
                                f"{kind}:{label}"
                                for kind, label in residue.address.path
                            ),
                            detail=residue.detail()[:400],
                        )
                    )
                for leak in editorial_num_label_findings(statute_id, language, tree):
                    parse_findings.append(
                        DocumentInvariantFinding(
                            code=leak.code,
                            severity="error",
                            work_id=statute_id,
                            language=language,
                            address="/".join(
                                f"{kind}:{label}" for kind, label in leak.path
                            ),
                            detail=leak.detail()[:400],
                        )
                    )
            if parse_findings:
                report = DocumentInvariantReport(
                    work_id=report.work_id,
                    languages=report.languages,
                    node_counts=report.node_counts,
                    addressed_counts=report.addressed_counts,
                    checked_language_pairs=report.checked_language_pairs,
                    flat_languages=report.flat_languages,
                    findings=report.findings + tuple(parse_findings),
                    source_eid_coverage=report.source_eid_coverage,
                )
            for finding in report.findings:
                finding_counts[finding.code] += 1
                severity_counts[finding.severity] += 1
                if len(examples) < example_limit:
                    examples.append(finding)
            if on_report is not None:
                on_report(report)

        return FiDocumentInvariantSummary(
            statutes_requested=len(selected_ids),
            statutes_checked=len(selected_ids),
            source_missing=source_missing,
            parse_errors=parse_errors,
            bilingual_works=bilingual_works,
            source_language_counts=tuple(sorted(source_language_counts.items())),
            finding_counts=tuple(sorted(finding_counts.items())),
            severity_counts=tuple(sorted(severity_counts.items())),
            example_findings=tuple(examples),
        )
    finally:
        if owns_corpus:
            active_corpus.close()


__all__ = ["FiDocumentInvariantSummary", "audit_fi_corpus"]


def _raw_num_labels_by_e_id(xml: bytes) -> dict[str, str]:
    """Return source ``<num>`` witnesses keyed by the source eId."""

    root = etree.fromstring(xml)
    labels: dict[str, str] = {}
    for element in root.iter():
        e_id = element.get("eId")
        if not e_id:
            continue
        number = element.find("{*}num")
        if number is None:
            continue
        text_parts: list[str] = [
            part for part in number.itertext() if isinstance(part, str) and part
        ]
        raw = " ".join("".join(text_parts).split())
        if raw and e_id not in labels:
            labels[e_id] = raw
    return labels
