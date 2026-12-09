"""Source-backed eligibility for one Finnish local dated whole-work read.

The local dated reader compiles a work's whole-work cut at an instant. That
attempt replays the work's amendment history, and for an arbitrary archived
work it can cost tens of seconds and still refuse. This module decides, from
the work's own archived original alone, whether that attempt may start.

The deciding fact is the owned original's section scope, received through
``consume_whole_work_original`` -- the same receiver the programme composition
uses for its original. Every original section must be placed and contributed;
otherwise the receiver's typed withhold reason is the finding (for example
``source_placement_unresolved`` for a source family the plain direct-section
programme cannot place).

Eligibility admits an attempt. It does not authorize an answer: the attempt's
own receiver still decides whether a value may be served, and the reviewed
work population keeps its own gate. A withheld decision is not evidence of
absence, and an eligible decision is not a legal state.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import Protocol

from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
    WholeWorkOriginalWithholdReason,
    owned_original_source_universe,
    receive_owned_whole_work_original_scope,
)

FI_DATED_READ_ELIGIBILITY_FAMILY = "FI_DATED_READ_ELIGIBILITY_V1"

ELIGIBLE_RULE_ID = "FI.DATED_READ.ELIGIBLE"
SOURCE_UNAVAILABLE_RULE_ID = "FI.DATED_READ.SOURCE_UNAVAILABLE"
ORIGINAL_SCOPE_WITHHELD_RULE_ID = "FI.DATED_READ.ORIGINAL_SCOPE_WITHHELD"


class DatedReadSource(Protocol):
    """The one archive read this decision needs."""

    def read_source(self, work_id: str, /) -> bytes | None: ...


def _exact_archive_work_key(work_id: str) -> str:
    """Return one exact archive work key.

    Finnish corpus keys are ``year/number``, and the number is not always
    digits only (``1734/1-000`` is an archived work). The decision needs one
    literal key, not a pattern, so wildcard characters are refused here.
    """
    if type(work_id) is not str or not work_id:
        raise ValueError("dated read eligibility requires a work id")
    if "%" in work_id or "_" in work_id:
        raise ValueError("dated read eligibility requires an exact archive work key")
    year, separator, number = work_id.partition("/")
    if not separator or not year.isdigit() or not number or "/" in number:
        raise ValueError("dated read eligibility requires an exact archive work key")
    return work_id


class CheckedDatedReadEligibilityDecision(StrEnum):
    """The pre-attempt admission decision. Only ``ELIGIBLE`` starts a replay."""

    ELIGIBLE = "eligible"
    WITHHELD = "withheld"


@dataclass(frozen=True, slots=True)
class CheckedDatedReadEligibility:
    """One pre-attempt decision and the source facts it read.

    ``source_digest`` is the SHA-256 of the archived original bytes this
    decision was computed from. ``original_scope_status`` and
    ``withhold_reason`` are the original receiver's own verdict; they are not
    a cut, a version, or an absence claim. ``as_of`` is the request instant the
    decision is issued for; this rule does not read it.
    """

    work_id: str
    as_of: str
    decision: CheckedDatedReadEligibilityDecision
    rule_id: str
    source_digest: str | None
    section_count: int | None
    original_scope_status: WholeWorkOriginalConsumptionStatus | None
    withhold_reason: WholeWorkOriginalWithholdReason | None

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id:
            raise ValueError("dated read eligibility requires a work id")
        if type(self.as_of) is not str or date.fromisoformat(self.as_of).isoformat() != self.as_of:
            raise ValueError("dated read eligibility requires one exact ISO instant")
        if type(self.decision) is not CheckedDatedReadEligibilityDecision:
            raise TypeError("dated read eligibility requires its exact decision")
        if self.source_digest is not None:
            if type(self.source_digest) is not str or len(self.source_digest) != 64:
                raise ValueError("dated read eligibility digest is not a sha256 hex digest")
            try:
                bytes.fromhex(self.source_digest)
            except ValueError as exc:
                raise ValueError("dated read eligibility digest is not a sha256 hex digest") from exc
        if self.section_count is not None and (type(self.section_count) is not int or self.section_count < 0):
            raise ValueError("dated read eligibility section count is not a count")
        if self.original_scope_status is not None and (
            type(self.original_scope_status) is not WholeWorkOriginalConsumptionStatus
        ):
            raise TypeError("dated read eligibility requires the receiver's own status")
        if self.withhold_reason is not None and (type(self.withhold_reason) is not WholeWorkOriginalWithholdReason):
            raise TypeError("dated read eligibility requires the receiver's own withhold reason")
        if self.decision is CheckedDatedReadEligibilityDecision.ELIGIBLE:
            if (
                self.rule_id != ELIGIBLE_RULE_ID
                or self.source_digest is None
                or self.original_scope_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
                or self.withhold_reason is not None
                or self.section_count is None
                or self.section_count < 1
            ):
                raise ValueError("an eligible dated read carries a consumed section scope")
            return
        if self.rule_id == SOURCE_UNAVAILABLE_RULE_ID:
            if (
                self.source_digest is not None
                or self.original_scope_status is not None
                or self.withhold_reason is not None
                or self.section_count is not None
            ):
                raise ValueError("an unavailable source carries no scope facts")
            return
        if self.rule_id == ORIGINAL_SCOPE_WITHHELD_RULE_ID:
            if (
                self.source_digest is None
                or self.original_scope_status is not WholeWorkOriginalConsumptionStatus.WITHHELD
                or self.withhold_reason is None
                or self.section_count != 0
            ):
                raise ValueError("a withheld original scope carries its receiver's reason")
            return
        raise ValueError("a withheld dated read names its own rule")


def checked_dated_read_eligibility(
    *,
    work_id: str,
    as_of: str,
    corpus: DatedReadSource,
) -> CheckedDatedReadEligibility:
    """Decide whether the local dated reader may start one whole-work attempt."""
    key = _exact_archive_work_key(work_id)
    instant = date.fromisoformat(as_of).isoformat()
    payload = corpus.read_source(key)
    if not payload:
        return CheckedDatedReadEligibility(
            work_id=key,
            as_of=instant,
            decision=CheckedDatedReadEligibilityDecision.WITHHELD,
            rule_id=SOURCE_UNAVAILABLE_RULE_ID,
            source_digest=None,
            section_count=None,
            original_scope_status=None,
            withhold_reason=None,
        )
    receipt = receive_owned_whole_work_original_scope(
        work_id=key,
        payload=payload,
        source_universe=owned_original_source_universe(key),
    )
    digest = sha256(payload).hexdigest()
    if receipt.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED:
        return CheckedDatedReadEligibility(
            work_id=key,
            as_of=instant,
            decision=CheckedDatedReadEligibilityDecision.ELIGIBLE,
            rule_id=ELIGIBLE_RULE_ID,
            source_digest=digest,
            section_count=len(receipt.sections),
            original_scope_status=receipt.consumption_status,
            withhold_reason=None,
        )
    return CheckedDatedReadEligibility(
        work_id=key,
        as_of=instant,
        decision=CheckedDatedReadEligibilityDecision.WITHHELD,
        rule_id=ORIGINAL_SCOPE_WITHHELD_RULE_ID,
        source_digest=digest,
        section_count=0,
        original_scope_status=receipt.consumption_status,
        withhold_reason=receipt.withhold_reason,
    )
