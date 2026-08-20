"""Read-only conservation audit for Japan acquisition run receipts.

The long-running acquisition writer emits a mutable progress report plus
immutable manifest, failure and retry projections.  This module audits those
source-plane artifacts after a run (or while it is still active) without
fetching, rewriting, or treating any artifact as replay authority.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from typing import Protocol, cast
from collections.abc import Mapping

from lawvm.japan.models import content_digest


class JapanAcquisitionAuditArchive(Protocol):
    def get(self, locator: str) -> bytes | None: ...

    def locators(self, pattern: str = "%") -> list[str]: ...


@dataclass(frozen=True, slots=True)
class JapanAcquisitionAuditFinding:
    """One durable source-accounting discrepancy."""

    rule_id: str
    detail: str
    blocking: bool = True

    def as_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "detail": self.detail,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class JapanAcquisitionAudit:
    """Audited receipt linkage for one acquisition run."""

    run_id: str
    report_locator: str
    report_status: str
    catalog_terminal_status: str
    catalog_expected_laws: int | None
    catalog_law_count: int
    history_requested: int
    revision_requested: int
    manifest_locator: str
    manifest_status: str
    retry_queue_locator: str
    retry_queue_status: str
    failure_locator_count: int
    report_failure_count: int
    retry_item_count: int
    report_retry_queue_count: int
    phase_terminal_counts: tuple[tuple[str, tuple[tuple[str, int], ...]], ...]
    findings: tuple[JapanAcquisitionAuditFinding, ...] = ()
    retry_only: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "run_id",
            "report_locator",
            "report_status",
            "catalog_terminal_status",
            "manifest_locator",
            "manifest_status",
            "retry_queue_locator",
            "retry_queue_status",
        ):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        for field_name in (
            "catalog_law_count",
            "history_requested",
            "revision_requested",
            "failure_locator_count",
            "report_failure_count",
            "retry_item_count",
            "report_retry_queue_count",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if self.catalog_expected_laws is not None and (
            type(self.catalog_expected_laws) is not int
            or self.catalog_expected_laws < 0
        ):
            raise ValueError("catalog_expected_laws must be non-negative or None")
        object.__setattr__(self, "phase_terminal_counts", tuple(self.phase_terminal_counts))
        object.__setattr__(self, "findings", tuple(self.findings))
        if not all(isinstance(item, JapanAcquisitionAuditFinding) for item in self.findings):
            raise TypeError("findings must contain JapanAcquisitionAuditFinding values")
        if type(self.retry_only) is not bool:
            raise TypeError("retry_only must be bool")

    @property
    def clean(self) -> bool:
        """Whether all audited source-accounting checks passed."""

        return not self.findings

    def as_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "report_locator": self.report_locator,
            "report_status": self.report_status,
            "catalog_terminal_status": self.catalog_terminal_status,
            "catalog_expected_laws": self.catalog_expected_laws,
            "catalog_law_count": self.catalog_law_count,
            "history_requested": self.history_requested,
            "revision_requested": self.revision_requested,
            "manifest_locator": self.manifest_locator,
            "manifest_status": self.manifest_status,
            "retry_queue_locator": self.retry_queue_locator,
            "retry_queue_status": self.retry_queue_status,
            "failure_locator_count": self.failure_locator_count,
            "report_failure_count": self.report_failure_count,
            "retry_item_count": self.retry_item_count,
            "report_retry_queue_count": self.report_retry_queue_count,
            "phase_terminal_counts": {
                phase: dict(counts) for phase, counts in self.phase_terminal_counts
            },
            "retry_only": self.retry_only,
            "clean": self.clean,
            "findings": [item.as_dict() for item in self.findings],
        }


def audit_japan_acquisition_run(
    archive: JapanAcquisitionAuditArchive, run_id: str | None = None
) -> JapanAcquisitionAudit:
    """Audit one persisted run, selecting the newest report when unspecified."""

    report_locators = sorted(
        locator
        for locator in archive.locators("jp://acquisition/run/%.json")
        if _is_run_report_locator(locator)
    )
    findings: list[JapanAcquisitionAuditFinding] = []
    selected_locator = ""
    selected_payload: dict[str, object] = {}
    if run_id is not None:
        selected_locator = f"jp://acquisition/run/{run_id}.json"
    else:
        for locator in reversed(report_locators):
            payload = _json_mapping(archive.get(locator))
            if payload is not None:
                selected_locator = locator
                selected_payload = payload
                break
    if not selected_locator:
        return _empty_audit(
            run_id or "",
            "japan_acquisition_report_missing",
            "no persisted top-level acquisition run report was found",
        )
    if not selected_payload:
        selected_payload = _json_mapping(archive.get(selected_locator)) or {}
    expected_run_id = run_id or _run_id_from_report_locator(selected_locator)
    actual_run_id = selected_payload.get("run_id")
    if actual_run_id != expected_run_id:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_report_identity_mismatch",
                f"locator_run_id={expected_run_id!r}; report_run_id={actual_run_id!r}",
            )
        )
    report_status = _report_status(selected_payload)
    retry_only = selected_payload.get("retry_only") is True
    if report_status == "active":
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_run_still_active",
                "run report has no ended_at; acquisition completion cannot be claimed "
                "until the writer publishes a terminal report",
            )
        )
    catalog_terminal_status = _text(selected_payload.get("catalog_terminal_status"))
    raw_catalog_expected_laws = selected_payload.get("catalog_expected_laws")
    catalog_expected_laws = _optional_nonnegative_int(raw_catalog_expected_laws)
    if raw_catalog_expected_laws is not None and catalog_expected_laws is None:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_catalog_expected_count_invalid",
                f"catalog_expected_laws={raw_catalog_expected_laws!r}",
            )
        )
    catalog_law_count = _nonnegative_int(selected_payload.get("catalog_laws"))
    history_requested = _nonnegative_int(selected_payload.get("history_requested"))
    revision_requested = _nonnegative_int(selected_payload.get("revision_requested"))
    if catalog_terminal_status not in {
        "running",
        "complete",
        "scope_capped",
        "partial_unresolved",
    }:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_catalog_terminal_status_invalid",
                f"catalog_terminal_status={catalog_terminal_status!r}",
            )
        )
    manifest_locator = _text(selected_payload.get("manifest_locator"))
    manifest_status = "missing"
    if not manifest_locator:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_manifest_link_missing",
                "run report has no immutable manifest locator",
            )
        )
    else:
        manifest_raw = archive.get(manifest_locator)
        manifest_payload = _json_mapping(manifest_raw)
        if manifest_raw is None or manifest_payload is None:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_manifest_unreadable",
                    f"manifest_locator={manifest_locator}",
                )
            )
        else:
            manifest_status = "valid"
            if manifest_payload.get("run_id") != expected_run_id:
                findings.append(
                    JapanAcquisitionAuditFinding(
                        "japan_acquisition_manifest_identity_mismatch",
                        f"manifest_run_id={manifest_payload.get('run_id')!r}; expected={expected_run_id!r}",
                    )
                )
            declared_digest = _text(selected_payload.get("manifest_digest"))
            actual_digest = content_digest(manifest_raw)
            if declared_digest != actual_digest:
                findings.append(
                    JapanAcquisitionAuditFinding(
                        "japan_acquisition_manifest_digest_mismatch",
                        f"declared={declared_digest!r}; actual={actual_digest!r}",
                    )
                )

    failure_locators = [
        locator
        for locator in archive.locators(
            f"jp://acquisition/run/{expected_run_id}/failure/%.json"
        )
    ]
    failure_locator_count = len(failure_locators)
    report_failure_count = _nonnegative_int(selected_payload.get("failure_count"))
    if failure_locator_count != report_failure_count:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_failure_count_mismatch",
                f"report={report_failure_count}; locators={failure_locator_count}",
            )
        )
    failure_phase_counts: Counter[tuple[str, str]] = Counter()
    retryable_failure_keys: list[str] = []
    for locator in failure_locators:
        payload = _json_mapping(archive.get(locator))
        if payload is None:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_failure_receipt_unreadable",
                    f"failure_locator={locator}",
                )
            )
            continue
        phase = _text(payload.get("phase"))
        disposition = _text(payload.get("disposition"))
        if not phase or not disposition:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_failure_receipt_identity_missing",
                    f"failure_locator={locator}; phase={phase!r}; disposition={disposition!r}",
                )
            )
            continue
        failure_phase_counts[(phase, disposition)] += 1
        if disposition in {"transport_retryable", "systemic_pending"}:
            retryable_failure_keys.append(_canonical_item_key(payload))

    retry_queue_locator = f"jp://acquisition/run/{expected_run_id}/retry_queue.json"
    retry_queue_status = "missing"
    retry_item_count = 0
    retry_payload = _json_mapping(archive.get(retry_queue_locator))
    if retry_payload is None:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_retry_queue_unreadable",
                f"retry_queue_locator={retry_queue_locator}",
            )
        )
    else:
        retry_queue_status = "valid"
        items = retry_payload.get("items")
        declared_count = retry_payload.get("count")
        if not isinstance(items, list) or type(declared_count) is not int:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_queue_shape_invalid",
                    f"items={type(items).__name__}; count={declared_count!r}",
                )
            )
        else:
            retry_item_count = len(items)
            if declared_count != retry_item_count:
                findings.append(
                    JapanAcquisitionAuditFinding(
                        "japan_acquisition_retry_queue_count_mismatch",
                        f"declared={declared_count}; actual={retry_item_count}",
                    )
                )
            _audit_retry_items(cast(list[object], items), findings)
        if retry_payload.get("run_id") != expected_run_id:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_queue_identity_mismatch",
                    f"queue_run_id={retry_payload.get('run_id')!r}; expected={expected_run_id!r}",
                )
            )
        if manifest_locator and retry_payload.get("manifest_locator") != manifest_locator:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_queue_manifest_mismatch",
                    f"queue_manifest={retry_payload.get('manifest_locator')!r}; report_manifest={manifest_locator!r}",
                )
            )

    if retry_payload is not None:
        items = retry_payload.get("items")
        if isinstance(items, list):
            retry_queue_keys = [
                _canonical_item_key(cast(dict[str, object], item))
                for item in items
                if isinstance(item, dict)
            ]
            if Counter(retry_queue_keys) != Counter(retryable_failure_keys):
                findings.append(
                    JapanAcquisitionAuditFinding(
                        "japan_acquisition_retry_receipt_set_mismatch",
                        "retry queue items do not conserve the retryable persisted failure receipts",
                    )
                )

    report_retry_queue_count = _nonnegative_int(selected_payload.get("retry_queue_count"))
    if retry_item_count != report_retry_queue_count:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_retry_count_mismatch",
                f"report={report_retry_queue_count}; queue={retry_item_count}",
            )
        )
    phase_terminal_counts = _phase_terminal_counts(selected_payload.get("phase_terminal_counts"), findings)
    phase_count_map = {
        (phase, disposition): count
        for phase, counts in phase_terminal_counts
        for disposition, count in counts
    }
    if report_status == "complete" and not retry_only:
        history_count = sum(
            count for (phase, _disposition), count in phase_count_map.items() if phase == "history"
        )
        if history_requested != history_count:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_history_request_account_mismatch",
                    f"report={history_requested}; phase_ledger={history_count}",
                )
            )
        revision_count = sum(
            count
            for (phase, _disposition), count in phase_count_map.items()
            if phase == "revision_xml"
        )
        if revision_requested != revision_count:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_revision_request_account_mismatch",
                    f"report={revision_requested}; phase_ledger={revision_count}",
                )
            )
    if catalog_terminal_status == "complete":
        if catalog_expected_laws is None:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_catalog_expected_count_missing",
                    "a complete catalog phase must retain its publisher expected-law count",
                )
            )
        elif catalog_law_count != catalog_expected_laws:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_catalog_count_mismatch",
                    f"catalog_laws={catalog_law_count}; expected={catalog_expected_laws}",
                )
            )
    for key, failure_count in sorted(failure_phase_counts.items()):
        phase_count = phase_count_map.get(key, 0)
        if phase_count != failure_count:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_failure_phase_account_mismatch",
                    f"phase={key[0]!r}; disposition={key[1]!r}; report={phase_count}; receipts={failure_count}",
                )
            )
    return JapanAcquisitionAudit(
        run_id=expected_run_id,
        report_locator=selected_locator,
        report_status=report_status,
        catalog_terminal_status=catalog_terminal_status,
        catalog_expected_laws=catalog_expected_laws,
        catalog_law_count=catalog_law_count,
        history_requested=history_requested,
        revision_requested=revision_requested,
        manifest_locator=manifest_locator,
        manifest_status=manifest_status,
        retry_queue_locator=retry_queue_locator,
        retry_queue_status=retry_queue_status,
        failure_locator_count=failure_locator_count,
        report_failure_count=report_failure_count,
        retry_item_count=retry_item_count,
        report_retry_queue_count=report_retry_queue_count,
        phase_terminal_counts=phase_terminal_counts,
        findings=tuple(findings),
        retry_only=retry_only,
    )


def _audit_retry_items(
    items: list[object], findings: list[JapanAcquisitionAuditFinding]
) -> None:
    allowed = {"transport_retryable", "systemic_pending"}
    for index, raw_item in enumerate(items):
        if not isinstance(raw_item, dict):
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_item_invalid",
                    f"index={index}; type={type(raw_item).__name__}",
                )
            )
            continue
        item = cast(dict[str, object], raw_item)
        required = ("phase", "locator", "rule_id", "disposition")
        missing = tuple(
            name
            for name in required
            if not isinstance(item.get(name), str) or not str(item.get(name)).strip()
        )
        if missing:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_item_fields_missing",
                    f"index={index}; missing={','.join(missing)}",
                )
            )
        if item.get("disposition") not in allowed:
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_retry_item_not_retryable",
                    f"index={index}; disposition={item.get('disposition')!r}",
                )
            )


def _phase_terminal_counts(
    raw: object, findings: list[JapanAcquisitionAuditFinding]
) -> tuple[tuple[str, tuple[tuple[str, int], ...]], ...]:
    if raw is None:
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_phase_account_missing",
                "run report has no phase_terminal_counts object",
            )
        )
        return ()
    if not isinstance(raw, dict):
        findings.append(
            JapanAcquisitionAuditFinding(
                "japan_acquisition_phase_account_invalid",
                f"type={type(raw).__name__}",
            )
        )
        return ()
    typed_raw = cast(dict[str, object], raw)
    result: list[tuple[str, tuple[tuple[str, int], ...]]] = []
    for phase, counts_raw in sorted(typed_raw.items()):
        if not isinstance(phase, str) or not isinstance(counts_raw, dict):
            findings.append(
                JapanAcquisitionAuditFinding(
                    "japan_acquisition_phase_account_entry_invalid",
                    f"phase={phase!r}; type={type(counts_raw).__name__}",
                )
            )
            continue
        typed_counts = cast(dict[str, object], counts_raw)
        counts: list[tuple[str, int]] = []
        for disposition, count_raw in sorted(typed_counts.items()):
            if not isinstance(disposition, str) or type(count_raw) is not int or count_raw < 0:
                findings.append(
                    JapanAcquisitionAuditFinding(
                        "japan_acquisition_phase_count_invalid",
                        f"phase={phase!r}; disposition={disposition!r}; count={count_raw!r}",
                    )
                )
                continue
            counts.append((disposition, count_raw))
        result.append((phase, tuple(counts)))
    return tuple(result)


def _empty_audit(
    run_id: str, rule_id: str, detail: str
) -> JapanAcquisitionAudit:
    return JapanAcquisitionAudit(
        run_id=run_id,
        report_locator="",
        report_status="missing",
        catalog_terminal_status="missing",
        catalog_expected_laws=None,
        catalog_law_count=0,
        history_requested=0,
        revision_requested=0,
        manifest_locator="",
        manifest_status="missing",
        retry_queue_locator="",
        retry_queue_status="missing",
        failure_locator_count=0,
        report_failure_count=0,
        retry_item_count=0,
        report_retry_queue_count=0,
        phase_terminal_counts=(),
        findings=(JapanAcquisitionAuditFinding(rule_id, detail),),
        retry_only=False,
    )


def _is_run_report_locator(locator: str) -> bool:
    prefix = "jp://acquisition/run/"
    return locator.startswith(prefix) and locator.endswith(".json") and "/" not in locator[len(prefix) : -5]


def _run_id_from_report_locator(locator: str) -> str:
    prefix = "jp://acquisition/run/"
    if locator.startswith(prefix) and locator.endswith(".json"):
        return locator[len(prefix) : -5]
    return ""


def _json_mapping(raw: bytes | None) -> dict[str, object] | None:
    if raw is None:
        return None
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, Mapping):
        return None
    return dict(cast(Mapping[str, object], payload))


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _canonical_item_key(item: Mapping[str, object]) -> str:
    """Canonicalize one JSON receipt for multiset conservation checks."""

    return json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _nonnegative_int(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def _optional_nonnegative_int(value: object) -> int | None:
    if value is None:
        return None
    return value if type(value) is int and value >= 0 else None


def _report_status(payload: dict[str, object]) -> str:
    return "complete" if isinstance(payload.get("ended_at"), str) and payload["ended_at"] else "active"


__all__ = [
    "JapanAcquisitionAudit",
    "JapanAcquisitionAuditArchive",
    "JapanAcquisitionAuditFinding",
    "audit_japan_acquisition_run",
]
