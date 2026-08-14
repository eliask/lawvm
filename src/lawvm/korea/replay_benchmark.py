"""Corpus-scale semantic replay accounting for the Korean observed rail.

This benchmark is deliberately narrower than a legal-state compiler.  It pairs
adjacent source snapshots by the typed ``law_id`` and promulgation coordinates,
parses every supported quoted-replacement claim, and replays each claim through
the shared tree-op seam.  Missing Gazette/history witnesses, source residuals,
unsupported drafting families, and non-exact results remain counted; no metric
promotes a candidate to legal authority.
"""

from __future__ import annotations

import json
import hashlib
import re
import sys
import time
from argparse import Namespace
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

from lawvm.korea.acquisition import KoreanArchive
from lawvm.korea.history_witness import (
    KoreanHistoryWitnessCache,
    KoreanHistoryWitnessStatus,
)
from lawvm.korea.observed_state import (
    KoreanObservedSourceIdentity,
    KoreanObservedState,
    observe_korean_archive_locator,
)
from lawvm.korea.replay import (
    KoreanReplayStatus,
    KoreanStrictStatus,
    parse_korean_quoted_replacement_batch,
    replay_korean_claim_batch,
    replay_korean_quoted_replacement,
)


class KoreanReplayBenchArchive(KoreanArchive, Protocol):
    """Read-only archive surface required by the replay benchmark."""

    def locators(self, pattern: str = "%") -> Sequence[str]: ...


_DETAIL_LOCATOR_RE = re.compile(r"^kr://legalize/cache/detail/[0-9]+\.xml$")
_HISTORY_REFRESH_EVERY_PAIRS = 512


def _sorted_counts(counter: Counter[str]) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(counter.items()))


@dataclass(frozen=True, slots=True)
class _ReplayLocator:
    locator: str
    identity: KoreanObservedSourceIdentity

    @property
    def sort_key(self) -> tuple[str, str, str]:
        return (
            self.identity.promulgation_date or "99999999",
            self.identity.promulgation_number or "",
            self.locator,
        )


@dataclass(frozen=True, slots=True)
class KoreanReplayBenchMetrics:
    """Complete accounting for one bounded adjacent-snapshot replay run."""

    pattern: str
    built_at: str
    requested_limit: int | None
    locators_available: int
    locators_scanned: int
    law_groups: int
    adjacent_pairs: int
    amendment_candidates: int
    parse_claims: int
    parse_target_count: int
    replay_attempts: int
    exact_accounts: int
    target_exact_accounts: int
    divergent_accounts: int
    unresolved_accounts: int
    blocked_accounts: int
    composed_attempts: int
    composed_exact_accounts: int
    composed_divergent_accounts: int
    composed_blocked_accounts: int
    history_witness_verified_pairs: int
    history_witness_residual_pairs: int
    history_witness_rule_counts: tuple[tuple[str, int], ...]
    strict_exact_accounts: int
    strict_blocked_accounts: int
    residual_counts: tuple[tuple[str, int], ...]
    elapsed_seconds: float

    def __post_init__(self) -> None:
        counters = (
            ("locators_available", self.locators_available),
            ("locators_scanned", self.locators_scanned),
            ("law_groups", self.law_groups),
            ("adjacent_pairs", self.adjacent_pairs),
            ("amendment_candidates", self.amendment_candidates),
            ("parse_claims", self.parse_claims),
            ("parse_target_count", self.parse_target_count),
            ("replay_attempts", self.replay_attempts),
            ("exact_accounts", self.exact_accounts),
            ("target_exact_accounts", self.target_exact_accounts),
            ("divergent_accounts", self.divergent_accounts),
            ("unresolved_accounts", self.unresolved_accounts),
            ("blocked_accounts", self.blocked_accounts),
            ("composed_attempts", self.composed_attempts),
            ("composed_exact_accounts", self.composed_exact_accounts),
            ("composed_divergent_accounts", self.composed_divergent_accounts),
            ("composed_blocked_accounts", self.composed_blocked_accounts),
            ("history_witness_verified_pairs", self.history_witness_verified_pairs),
            ("history_witness_residual_pairs", self.history_witness_residual_pairs),
            ("strict_exact_accounts", self.strict_exact_accounts),
            ("strict_blocked_accounts", self.strict_blocked_accounts),
        )
        for field_name, value in counters:
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if self.locators_scanned > self.locators_available:
            raise ValueError("locators_scanned cannot exceed locators_available")
        if self.replay_attempts > self.parse_claims:
            raise ValueError("replay_attempts cannot exceed parse_claims")
        if self.composed_attempts > self.adjacent_pairs:
            raise ValueError("composed_attempts cannot exceed adjacent_pairs")
        if (
            self.composed_exact_accounts
            + self.composed_divergent_accounts
            + self.composed_blocked_accounts
            != self.composed_attempts
        ):
            raise ValueError("composed account statuses must conserve composed attempts")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")

    @property
    def blocking(self) -> bool:
        return (
            self.blocked_accounts > 0
            or self.unresolved_accounts > 0
            or self.divergent_accounts > 0
            or any(count for _, count in self.residual_counts)
        )

    @property
    def continuation_required(self) -> bool:
        """Any parser/replay residual keeps the Korea lane open."""

        return self.blocking or self.replay_attempts < self.parse_claims

    @property
    def semantic_exact_rate(self) -> float | None:
        return (
            (self.exact_accounts + self.target_exact_accounts) / self.replay_attempts
            if self.replay_attempts
            else None
        )

    @property
    def target_exact_rate(self) -> float | None:
        return self.target_exact_accounts / self.replay_attempts if self.replay_attempts else None

    @property
    def composed_exact_rate(self) -> float | None:
        return (
            self.composed_exact_accounts / self.composed_attempts
            if self.composed_attempts
            else None
        )

    @property
    def replay_error_rate(self) -> float | None:
        """Fraction of per-claim attempts that are not exact or target-exact."""

        errors = self.divergent_accounts + self.unresolved_accounts + self.blocked_accounts
        return errors / self.replay_attempts if self.replay_attempts else None

    @property
    def composed_error_rate(self) -> float | None:
        """Fraction of composed amendment pairs that are not exact."""

        errors = self.composed_divergent_accounts + self.composed_blocked_accounts
        return errors / self.composed_attempts if self.composed_attempts else None

    @property
    def strict_error_rate(self) -> float | None:
        """Fraction of attempts that remain blocked under strict evidence rules."""

        return self.strict_blocked_accounts / self.replay_attempts if self.replay_attempts else None

    @property
    def history_witness_coverage_rate(self) -> float | None:
        """Fraction of attempted history checks admitted as verified witnesses."""

        attempted = self.history_witness_verified_pairs + self.history_witness_residual_pairs
        return self.history_witness_verified_pairs / attempted if attempted else None

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.replay_bench.v1",
            "pattern": self.pattern,
            "built_at": self.built_at,
            "requested_limit": self.requested_limit,
            "locators_available": self.locators_available,
            "locators_scanned": self.locators_scanned,
            "law_groups": self.law_groups,
            "adjacent_pairs": self.adjacent_pairs,
            "amendment_candidates": self.amendment_candidates,
            "parse_claims": self.parse_claims,
            "parse_target_count": self.parse_target_count,
            "replay_attempts": self.replay_attempts,
            "exact_accounts": self.exact_accounts,
            "target_exact_accounts": self.target_exact_accounts,
            "divergent_accounts": self.divergent_accounts,
            "unresolved_accounts": self.unresolved_accounts,
            "blocked_accounts": self.blocked_accounts,
            "composed_attempts": self.composed_attempts,
            "composed_exact_accounts": self.composed_exact_accounts,
            "composed_divergent_accounts": self.composed_divergent_accounts,
            "composed_blocked_accounts": self.composed_blocked_accounts,
            "history_witness_verified_pairs": self.history_witness_verified_pairs,
            "history_witness_residual_pairs": self.history_witness_residual_pairs,
            "history_witness_rule_counts": dict(self.history_witness_rule_counts),
            "strict_exact_accounts": self.strict_exact_accounts,
            "strict_blocked_accounts": self.strict_blocked_accounts,
            "semantic_exact_rate": self.semantic_exact_rate,
            "target_exact_rate": self.target_exact_rate,
            "composed_exact_rate": self.composed_exact_rate,
            "replay_error_rate": self.replay_error_rate,
            "composed_error_rate": self.composed_error_rate,
            "strict_error_rate": self.strict_error_rate,
            "history_witness_coverage_rate": self.history_witness_coverage_rate,
            "residual_counts": dict(self.residual_counts),
            "continuation_required": self.continuation_required,
            "blocking": self.blocking,
            "authority": "conditional_replay_candidate",
            "replay_authorized": False,
        }

    def to_jsonable(self) -> dict[str, object]:
        return {**self.as_summary(), "elapsed_seconds": self.elapsed_seconds}


def build_korean_replay_bench(
    archive: KoreanReplayBenchArchive,
    *,
    pattern: str = "kr://legalize/cache/detail/%.xml",
    max_locators: int | None = None,
    built_at: str | None = None,
) -> KoreanReplayBenchMetrics:
    """Pair adjacent source snapshots and account every typed replay result.

    The first pass retains only typed identity metadata.  Source trees are
    reparsed for candidate pairs, keeping memory bounded for the full archive.
    Same-coordinate rows are retained as an ambiguity residual rather than
    selected by iteration order.
    """

    if max_locators is not None and max_locators < 0:
        raise ValueError("max_locators must be non-negative or None")
    started = time.perf_counter()
    locators = sorted(str(locator) for locator in archive.locators(pattern))
    available = len(locators)
    if max_locators is not None:
        locators = locators[:max_locators]
    records: list[_ReplayLocator] = []
    residuals: Counter[str] = Counter()
    for locator in locators:
        if _DETAIL_LOCATOR_RE.fullmatch(locator) is None:
            residuals["kr.replay_bench.non_detail_locator"] += 1
            continue
        state = observe_korean_archive_locator(archive, locator)
        if state.identity is None:
            residuals["kr.replay_bench.identity_missing"] += 1
            continue
        records.append(
            _ReplayLocator(
                locator=locator,
                identity=state.identity,
            )
        )

    groups: dict[str, list[_ReplayLocator]] = defaultdict(list)
    for record in records:
        groups[record.identity.law_id].append(record)
    for group in groups.values():
        group.sort(key=lambda record: record.sort_key)

    adjacent_pairs = 0
    amendment_candidates = 0
    parse_claims = 0
    parse_target_count = 0
    replay_attempts = 0
    exact_accounts = 0
    target_exact_accounts = 0
    divergent_accounts = 0
    unresolved_accounts = 0
    blocked_accounts = 0
    composed_attempts = 0
    composed_exact_accounts = 0
    composed_divergent_accounts = 0
    composed_blocked_accounts = 0
    history_witness_verified_pairs = 0
    history_witness_residual_pairs = 0
    history_witness_rule_counts: Counter[str] = Counter()
    history_cache = KoreanHistoryWitnessCache()
    history_locator_count: int | None = None
    strict_exact_accounts = 0
    strict_blocked_accounts = 0

    for group in groups.values():
        # A sorted law group forms a chain: the post snapshot of one
        # adjacent pair is the pre snapshot of the next.  Carry exactly that
        # one typed state across the boundary so the benchmark does not
        # reparse the same XML twice.  The carry is discarded whenever a
        # pair is not eligible, keeping memory bounded and preserving the
        # existing accounting for coordinate residuals.
        carried_record: _ReplayLocator | None = None
        carried_state: KoreanObservedState | None = None
        for pre_record, post_record in zip(group, group[1:], strict=False):
            if not pre_record.identity.promulgation_date or not post_record.identity.promulgation_date:
                residuals["kr.replay_bench.promulgation_coordinate_missing"] += 1
                carried_record = None
                carried_state = None
                continue
            if pre_record.identity.promulgation_date == post_record.identity.promulgation_date:
                residuals["kr.replay_bench.same_promulgation_coordinate"] += 1
                carried_record = None
                carried_state = None
                continue
            adjacent_pairs += 1
            if carried_record is not None and carried_record.locator == pre_record.locator:
                if carried_state is None:
                    raise RuntimeError("kr.replay_bench.state_carry_missing")
                # The mirror may be writing newer observations concurrently.
                # Reuse the parsed state only when the current source bytes
                # still carry the same witness digest; otherwise fall back to
                # the normal parser and retain the changed source as the
                # phase-local observation.
                current_raw = archive.get(pre_record.locator)
                if (
                    current_raw is not None
                    and carried_state.raw_sha256
                    == hashlib.sha256(current_raw).hexdigest()
                ):
                    pre_state = carried_state
                else:
                    pre_state = observe_korean_archive_locator(archive, pre_record.locator)
            else:
                pre_state = observe_korean_archive_locator(archive, pre_record.locator)
            post_state = observe_korean_archive_locator(archive, post_record.locator)
            if pre_state.blocking:
                residuals["kr.replay_bench.pre_state_blocking_residual"] += 1
            if post_state.blocking:
                residuals["kr.replay_bench.post_state_blocking_residual"] += 1
            parsed = parse_korean_quoted_replacement_batch(post_state.amendment_text)
            if post_state.amendment_text.strip():
                amendment_candidates += 1
            for finding in parsed.findings:
                residuals[finding.code] += 1
            parse_claims += len(parsed.claims)
            parse_target_count += sum(len(claim.targets) for claim in parsed.claims)
            chain_witness = None
            if parsed.claims:
                # The mirror can add title histories while this long read-only
                # benchmark is running.  Recheck the bounded history locator
                # inventory occasionally and invalidate only negative cache
                # entries when it changes; parsed documents remain immutable.
                if (adjacent_pairs - 1) % _HISTORY_REFRESH_EVERY_PAIRS == 0:
                    current_history_locator_count = len(
                        archive.locators("kr://legalize/cache/history/%.json")
                    )
                    if (
                        history_locator_count is not None
                        and current_history_locator_count != history_locator_count
                    ):
                        history_cache.refresh_missing()
                    history_locator_count = current_history_locator_count
                history_resolution = history_cache.resolve(
                    archive,
                    pre_state,
                    post_state,
                )
                chain_witness = history_resolution.witness
                if history_resolution.status is KoreanHistoryWitnessStatus.VERIFIED:
                    history_witness_verified_pairs += 1
                    history_witness_rule_counts[history_resolution.locator_rule_id] += 1
                else:
                    # A missing history file is itself an acquisition
                    # residual.  The replay account already carries the
                    # strict blocking ``revision_chain_witness_missing``
                    # finding; keep the aggregate witness denominator honest
                    # as well instead of making an absent history rail look
                    # like an unattempted check.
                    history_witness_residual_pairs += 1
                    residuals[
                        f"kr.replay_bench.{history_resolution.reason or history_resolution.status.value}"
                    ] += 1
            if parsed.claims:
                composed_attempts += 1
                composed = replay_korean_claim_batch(
                    pre_state,
                    post_state,
                    parsed.claims,
                )
                for finding in composed.findings:
                    residuals[finding.code] += 1
                if composed.replay_status is KoreanReplayStatus.EXACT:
                    composed_exact_accounts += 1
                elif composed.replay_status is KoreanReplayStatus.DIVERGENT:
                    composed_divergent_accounts += 1
                else:
                    composed_blocked_accounts += 1
            for claim in parsed.claims:
                account = replay_korean_quoted_replacement(
                    pre_state,
                    post_state,
                    claim,
                    chain_witness=chain_witness,
                )
                for finding in account.findings:
                    residuals[finding.code] += 1
                if any(
                    finding.code == "kr.replay.batch_apply.renumber_destination_occupied"
                    for finding in account.findings
                ):
                    # A same-parent relabel whose destination is occupied in
                    # the pre snapshot is not independently replayable: its
                    # proof depends on a sibling renumber vacating that slot.
                    # Keep the account and its blocking finding in the
                    # residual ledger, but reserve per-claim status accounting
                    # for the composed fold, which owns operation ordering.
                    residuals[
                        "kr.replay_bench.migration_requires_composed_context"
                    ] += 1
                    continue
                replay_attempts += 1
                if account.replay_status is KoreanReplayStatus.EXACT:
                    exact_accounts += 1
                elif account.replay_status is KoreanReplayStatus.TARGET_EXACT:
                    target_exact_accounts += 1
                elif account.replay_status is KoreanReplayStatus.DIVERGENT:
                    divergent_accounts += 1
                elif account.replay_status is KoreanReplayStatus.UNRESOLVED:
                    unresolved_accounts += 1
                else:
                    blocked_accounts += 1
                if account.strict_status is KoreanStrictStatus.EXACT:
                    strict_exact_accounts += 1
                else:
                    strict_blocked_accounts += 1
            carried_record = post_record
            carried_state = post_state

    elapsed = time.perf_counter() - started
    return KoreanReplayBenchMetrics(
        pattern=pattern,
        built_at=built_at or datetime.now(UTC).isoformat(),
        requested_limit=max_locators,
        locators_available=available,
        locators_scanned=len(locators),
        law_groups=len(groups),
        adjacent_pairs=adjacent_pairs,
        amendment_candidates=amendment_candidates,
        parse_claims=parse_claims,
        parse_target_count=parse_target_count,
        replay_attempts=replay_attempts,
        exact_accounts=exact_accounts,
        target_exact_accounts=target_exact_accounts,
        divergent_accounts=divergent_accounts,
        unresolved_accounts=unresolved_accounts,
        blocked_accounts=blocked_accounts,
        composed_attempts=composed_attempts,
        composed_exact_accounts=composed_exact_accounts,
        composed_divergent_accounts=composed_divergent_accounts,
        composed_blocked_accounts=composed_blocked_accounts,
        history_witness_verified_pairs=history_witness_verified_pairs,
        history_witness_residual_pairs=history_witness_residual_pairs,
        history_witness_rule_counts=_sorted_counts(history_witness_rule_counts),
        strict_exact_accounts=strict_exact_accounts,
        strict_blocked_accounts=strict_blocked_accounts,
        residual_counts=_sorted_counts(residuals),
        elapsed_seconds=elapsed,
    )


def korean_replay_bench_manifest_bytes(metrics: KoreanReplayBenchMetrics) -> bytes:
    return json.dumps(
        metrics.to_jsonable(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def main(args: Namespace) -> None:
    """CLI entry point for the Korea adjacent-snapshot replay benchmark."""

    from farchive import Farchive

    db_path = Path(str(args.db))
    if not db_path.exists():
        print(f"error: Korean farchive does not exist: {db_path}", file=sys.stderr)
        raise SystemExit(2)
    max_locators_value = int(args.max_locators)
    pattern = str(args.pattern) or "kr://legalize/cache/detail/%.xml"
    archive = Farchive(db_path, readonly=True)
    try:
        metrics = build_korean_replay_bench(
            cast(KoreanReplayBenchArchive, archive),
            pattern=pattern,
            max_locators=max_locators_value or None,
        )
    finally:
        archive.close()
    if bool(args.store_manifest):
        from farchive import Farchive as WritableFarchive

        run_id = str(args.run_id) or datetime.now(UTC).strftime("kr-replay-bench-%Y%m%dT%H%M%SZ")
        writable = WritableFarchive(db_path, readonly=False)
        try:
            writable.store(
                f"kr://runs/{run_id}/korean-replay-bench.json",
                korean_replay_bench_manifest_bytes(metrics),
                observed_at=datetime.now(UTC),
                storage_class="json",
                series_key="kr://runs/korean-replay-bench",
                metadata={
                    "schema": "lawvm.kr.replay_bench.v1",
                    "run_id": run_id,
                    "authority": "conditional_replay_candidate",
                    "replay_authorized": False,
                },
            )
        finally:
            writable.close()
    if bool(args.json):
        print(json.dumps(metrics.to_jsonable(), ensure_ascii=False, sort_keys=True))
    else:
        for key, value in metrics.as_summary().items():
            print(f"{key}={value}")
        for code, count in sorted(metrics.residual_counts, key=lambda item: (-item[1], item[0]))[:12]:
            print(f"residual_top.{code}={count}")
    if metrics.continuation_required:
        raise SystemExit(1)


__all__ = [
    "KoreanReplayBenchArchive",
    "KoreanReplayBenchMetrics",
    "build_korean_replay_bench",
    "korean_replay_bench_manifest_bytes",
    "main",
]
