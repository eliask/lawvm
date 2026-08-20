"""Title-scoped effect-candidate scan over the U.S. federal farchive.

Given a window of staged Public Laws, this surface detects which laws amend a
target USC title (default Title 11, Bankruptcy), lowers each through
``amendatory.lower_plaw_amendatory``, and aggregates the candidate
``LegalOperation`` envelopes + typed findings + a witness-anchored coverage
summary.

Honest coverage (AGENTS.md §0): this emits CANDIDATES only. It never claims
replay or agreement. Coverage is reported as lowered-vs-total amendment
instructions per law and across the window; the dry-run stage proves the
candidates against the USC oracle.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from collections.abc import Iterable

from lawvm.core.ir import LegalOperation
from lawvm.us_federal.amendatory import (
    USAmendatoryFinding,
    USAmendatoryReport,
    _operation_jsonable,
    lower_plaw_amendatory,
)
from lawvm.us_federal.sources import (
    PlawMemberIdentity,
    UsArchiveReader,
    list_plaw_identities,
    read_plaw_locator,
)

# Default scan window: the staged Congresses that include the Title 11 first target.
DEFAULT_TITLE_11_CONGRESS_WINDOW = (114, 115, 116, 117, 118)

NO_TITLE_TARGET_RULE_ID = "us_effect_scan_law_does_not_target_title"
SOURCE_UNAVAILABLE_RULE_ID = "us_effect_scan_source_unavailable"


class USCandidateSourceStatus(StrEnum):
    """Acquisition status for one enumerated Public Law candidate row."""

    LOADED = "loaded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class USCandidateSourceFinding:
    """Typed residual for an enumerated law whose source bytes could not be read."""

    rule_id: str
    message: str
    public_law: str
    locator: str

    def to_jsonable(self) -> dict[str, str]:
        return {
            "rule_id": self.rule_id,
            "message": self.message,
            "public_law": self.public_law,
            "locator": self.locator,
        }


@dataclass(frozen=True)
class USLawCandidateRow:
    """One scanned Public Law and its lowered amendatory report (if it targets the title)."""

    identity: PlawMemberIdentity
    targets_title: bool
    report: USAmendatoryReport | None = None
    source_status: USCandidateSourceStatus = USCandidateSourceStatus.LOADED
    source_finding: USCandidateSourceFinding | None = None

    @property
    def statute_id(self) -> str:
        return self.report.statute_id if self.report is not None else self.identity.public_law_label

    def operations(self) -> tuple[LegalOperation, ...]:
        return self.report.operations() if self.report is not None else ()

    def to_jsonable(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "public_law": self.identity.public_law_label,
            "locator": self.identity.locator,
            "targets_title": self.targets_title,
            "source_status": self.source_status,
            "source_finding": (
                self.source_finding.to_jsonable()
                if self.source_finding is not None
                else None
            ),
            "coverage": self.report.coverage() if self.report is not None else None,
        }
        if self.report is not None:
            # A row is an evidence projection, not just a scoreboard.  Preserve
            # the instruction carriers (including every ``extra_operations``
            # member) and typed findings so the JSON waist cannot silently lose
            # candidate ownership that remains visible in ``report``.
            report_payload = self.report.to_jsonable()
            payload["instructions"] = report_payload["instructions"]
            payload["findings"] = report_payload["findings"]
        else:
            payload["instructions"] = []
            payload["findings"] = []
        return payload


@dataclass(frozen=True)
class USTitleEffectCandidateReport:
    """Window-level candidate aggregation for one USC title."""

    title: str
    rows: tuple[USLawCandidateRow, ...]

    def title_targeting_rows(self) -> tuple[USLawCandidateRow, ...]:
        return tuple(r for r in self.rows if r.targets_title)

    def operations(self) -> tuple[LegalOperation, ...]:
        ops: list[LegalOperation] = []
        for row in self.rows:
            if row.report is None:
                continue
            # ``report.operations()`` includes every primary and extra member
            # emitted by a compound/range instruction. Iterating instructions
            # and reading only ``instr.operation`` silently dropped the rest of
            # the candidate stream from the title-scoped projection.
            for operation in row.report.operations():
                # Only emit candidates whose resolved target is on this title.
                if operation.target.path and operation.target.path[0] == (
                    "title",
                    self.title,
                ):
                    ops.append(operation)
        return tuple(ops)

    def findings(self) -> tuple[USAmendatoryFinding, ...]:
        out: list[USAmendatoryFinding] = []
        for row in self.rows:
            if row.report is not None:
                out.extend(row.report.findings)
        return tuple(out)

    def source_findings(self) -> tuple[USCandidateSourceFinding, ...]:
        return tuple(
            row.source_finding
            for row in self.rows
            if row.source_finding is not None
        )

    def coverage(self) -> dict[str, Any]:
        targeting = self.title_targeting_rows()
        total_instr = sum(len(r.report.instructions) for r in targeting if r.report)
        lowered = sum(
            sum(1 for i in r.report.instructions if i.operation is not None)
            for r in targeting
            if r.report
        )
        accepted = sum(
            sum(1 for i in r.report.instructions if i.instruction_status == "accepted")
            for r in targeting
            if r.report
        )
        title_ops = len(self.operations())
        finding_rule_counts = Counter(f.rule_id for f in self.findings())
        source_status_counts = Counter(row.source_status.value for row in self.rows)
        source_finding_rule_counts = Counter(
            finding.rule_id for finding in self.source_findings()
        )
        return {
            "title": self.title,
            "laws_scanned": len(self.rows),
            "laws_targeting_title": len(targeting),
            "laws_source_unavailable": source_status_counts[
                USCandidateSourceStatus.UNAVAILABLE.value
            ],
            "source_status_counts": dict(sorted(source_status_counts.items())),
            "law_labels_targeting_title": sorted(r.statute_id for r in targeting),
            "instructions_total": total_instr,
            "instructions_lowered": lowered,
            "instructions_accepted": accepted,
            "title_candidate_operations": title_ops,
            "finding_rule_counts": dict(sorted(finding_rule_counts.items())),
            "findings_total": len(self.findings()),
            "source_findings_total": len(self.source_findings()),
            "source_finding_rule_counts": dict(
                sorted(source_finding_rule_counts.items())
            ),
            "replay_claims": False,
            "candidate_claims": True,
        }

    def to_jsonable(self, *, include_rows: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jurisdiction": "us_federal",
            "report_kind": "title_effect_candidates",
            "truth_claim": "candidate_legal_operations_not_replayed",
            "replay_claims": False,
            "candidate_claims": True,
            "coverage": self.coverage(),
            # Keep the flattened title-scoped op stream and findings alongside
            # the per-law instruction projections.  Both are evidence only; the
            # candidate claim never grants replay authority.
            "operations": [
                _operation_jsonable(operation) for operation in self.operations()
            ],
            "findings": [finding.to_jsonable() for finding in self.findings()],
            "source_findings": [
                finding.to_jsonable() for finding in self.source_findings()
            ],
        }
        if include_rows:
            # ``laws`` is the historical title-targeting candidate subset.
            # Keep it focused for consumers that lower/review candidate rows,
            # but carry the complete scan receipt separately so the
            # ``laws_scanned`` coverage count cannot hide non-target rows at
            # the JSON waist.
            payload["laws"] = [r.to_jsonable() for r in self.rows if r.targets_title]
            payload["scanned_laws"] = [r.to_jsonable() for r in self.rows]
        return payload
def _law_targets_title(data: bytes, title: str) -> bool:
    """Witness-anchored detection that a law's amendatory text targets ``title``.

    Detects both the USLM ref href form (``/us/usc/t{N}/``) and the prose form
    ("of title {N}, United States Code"). Decode is lenient; this is only the
    cheap pre-filter, the authoritative target is the resolved LegalAddress.
    """
    text = data.decode("utf-8", "replace")
    href_marker = f'/us/usc/t{title}/'
    prose_marker = f"of title {title}, United States Code"
    prose_marker_short = f"of title {title}"
    return href_marker in text or prose_marker in text or prose_marker_short in text


def scan_title_effect_candidates(
    archive: UsArchiveReader,
    *,
    title: str = "11",
    congress_window: Iterable[int] = DEFAULT_TITLE_11_CONGRESS_WINDOW,
) -> USTitleEffectCandidateReport:
    """Scan staged Public Laws for amendments to ``title`` and emit candidates.

    For each Public Law in ``congress_window`` that targets the title, the law is
    lowered and its candidate operations + findings are aggregated. Laws that do
    not target the title are recorded (``targets_title=False``) but not lowered.
    """
    window = set(int(c) for c in congress_window)
    rows: list[USLawCandidateRow] = []
    for ident in list_plaw_identities(archive):
        if ident.congress not in window or not ident.is_public:
            continue
        data = read_plaw_locator(archive, ident.locator)
        if data is None:
            finding = USCandidateSourceFinding(
                rule_id=SOURCE_UNAVAILABLE_RULE_ID,
                message=(
                    "archive enumerated the Public Law locator but source bytes "
                    "were unavailable; title targeting and lowering were not attempted"
                ),
                public_law=ident.public_law_label,
                locator=ident.locator,
            )
            rows.append(
                USLawCandidateRow(
                    identity=ident,
                    targets_title=False,
                    source_status=USCandidateSourceStatus.UNAVAILABLE,
                    source_finding=finding,
                )
            )
            continue
        if not _law_targets_title(data, title):
            rows.append(USLawCandidateRow(identity=ident, targets_title=False))
            continue
        report = lower_plaw_amendatory(data)
        rows.append(USLawCandidateRow(identity=ident, targets_title=True, report=report))
    return USTitleEffectCandidateReport(title=title, rows=tuple(rows))
