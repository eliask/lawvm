"""Exact-source qualification for the ordinary 2016/607 §2 read.

This selects existing legal-time replay for the ordinary Finnish governing read
of the body §2, on the day before or the day of commencement (2020-12-31 or
2021-01-01 on the qualified revisions). The source is the clause of 2020/681
repealing 2016/607 §2, followed by its commencement provision. The earlier
2019/1080 slot belongs to the checked history. No strict profile is selected.

Replace this exception only with an independently checked reusable selector
which derives the same typed relation on this witness and a materially different
archived enactment, and rejects foreign revisions, populations, addresses and
dates. The selector does not supply an operation or a dated value.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from typing import TYPE_CHECKING

from lawvm.core.ir import LegalAddress, StructuralAction

if TYPE_CHECKING:
    from lawvm.corpus_store import CorpusStore
    from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
    from lawvm.finland.replay_products import ReplayProducts

PARENT = "2016/607"
_ADDRESS = LegalAddress(path=(("section", "2"),))
_PRIOR = "2019/1080"
_REPEAL = "2020/681"
_REVISIONS = {
    PARENT: "7ae0988f8484d0c764028145c7d14d7484211aa777362b248b69bff31cd3e237",
    _PRIOR: "931b5e217b22d049301814a044ee94d028882327e0e7e90907999dc43e081659",
    _REPEAL: "13ffd19901cf909f41c3dc9f08d46260888c3b624517cbde807bfe735bc448e3",
}


def _matches_revision(work: str, source: bytes | None) -> bool:
    return source is not None and sha256(source).hexdigest() == _REVISIONS[work]


@dataclass(frozen=True, slots=True)
class OrdinaryRepealRead:
    """Private intent for one ordinary, governing FI query with no territory."""

    address: LegalAddress
    as_of: date

    def names_provision(self, parent_id: str) -> bool:
        return parent_id == PARENT and self.address == _ADDRESS

    def matches_request(self, parent_id: str, corpus: CorpusStore) -> bool:
        return self.names_provision(parent_id) and all(
            _matches_revision(work, corpus.read_source(work)) for work in _REVISIONS
        )

    def qualified_transition(self, plan: ReplayPlan) -> date | None:
        base = plan.base_source_correction
        if (
            plan.parent_id != PARENT
            or plan.amendment_ids != [_PRIOR, _REPEAL]
            or len(plan.amendment_records) != 2
            or plan.amendment_selection_residuals
            or base is None
            or not _matches_revision(plan.parent_id, base.source_bytes)
        ):
            return None
        prior, repeal = plan.amendment_records
        if (
            prior["statute_id"] != _PRIOR
            or repeal["statute_id"] != _REPEAL
            or any(
                row["source_parent_id"] != plan.parent_id or row["source_correction_evidence"]
                for row in (prior, repeal)
            )
            or repeal["edge_kind"] != "source_vts_explicit"
            or not repeal["effective_date"]
        ):
            return None
        transition = date.fromisoformat(repeal["effective_date"])
        return transition if (transition - self.as_of).days in (0, 1) else None


class OrdinaryRepealReadRefusal(ValueError):
    """The scoped replay did not establish the archived relation it was tried for."""


def require_checked_repeal(
    signals: ReplaySignalBuffers, products: ReplayProducts, transition: date,
) -> None:
    """Check the actual attempt after the incumbent composition checks."""
    terminals = signals.parent_source_terminals
    population = signals.parent_source_population
    if (
        products.verified_parent_receiving_subject is None
        or population is None
        or tuple(slot.source_work_id for slot in population.source_slots) != (_PRIOR, _REPEAL)
        or tuple(row.source_work_id for row in terminals) != (_PRIOR, _REPEAL)
        or len(signals.parent_normalization_captures) != len(population.source_slots)
    ):
        raise OrdinaryRepealReadRefusal("checked replay population unavailable for 2016/607 §2")
    for slot, capture in zip(
        population.source_slots, signals.parent_normalization_captures, strict=True,
    ):
        if (
            capture is None or capture.source_slot is not slot
            or capture.source_revision is None
            or capture.source_revision.manifestation.raw_witness_hash
            != f"sha256:{_REVISIONS[slot.source_work_id]}"
        ):
            raise OrdinaryRepealReadRefusal(f"replayed source revision differs for {slot.source_work_id}")
    operations = terminals[-1].operations
    if len(operations) == 1:
        (op,) = operations
        source = op.source
        if (
            op.action is StructuralAction.REPEAL and op.target == _ADDRESS
            and not op.applicability and source is not None
            and source.statute_id == _REPEAL and source.effective == transition.isoformat()
            and not source.expires
        ):
            return
    raise OrdinaryRepealReadRefusal("checked replay did not establish the permanent 2020/681 repeal of 2016/607 §2")


def require_locator_revisions(read_source: Callable[[str], bytes | None]) -> None:
    """The projection reads an independent source snapshot; do not cite another revision."""
    for work in (PARENT, _REPEAL):
        if not _matches_revision(work, read_source(work)):
            raise OrdinaryRepealReadRefusal(f"source locator revision differs for {work}")
