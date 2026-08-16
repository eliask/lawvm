"""WAIST #6 carrier — ``ReplayProducts.canonical_op_stage``.

Gates the producer-side carrier that THREADS the per-amendment canonical-op
``StageResult`` account out of ``compile_amendment_ops`` (where it is already
built, via ``build_canonical_op_stage``) up to the replay assembly, where it is
aggregated onto ``ReplayProducts.canonical_op_stage``.

The carrier is ADDITIVE: it only COLLECTS the already-built per-amendment
accounts via the returned ``ReplayResult.source_compilation`` owner. The decline VERDICT still
rides the existing #6 single-channel
(``reconstruct_findings_from_canonical_op_stage``) unchanged — that is gated by
``tests/test_fi_canonical_op_stage.py``.

Cases:
  (a) the carrier is POPULATED on a green replay; ``coverage.is_partition()``
      holds; unit/empty-decline shape is the candidate-op partition.
  (b) FAITHFUL aggregation — the carrier is the fold over the EXACT per-amendment
      producer ``StageResult`` accounts returned by the source-compilation
      ``ReplayResult.source_compilation`` owner, NOT a re-derivation from the
      stage-tagless union findings. The returned tuple owns immutable producer
      records; the aggregate must equal an independent fold over those exact
      objects field-for-field.
"""

from __future__ import annotations

from typing import Any

import pytest

from lawvm.core.stage_result import StageResult
from lawvm.core.source_read_result import (
    SourceReadDisposition,
    SourceReadUnavailable,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_products import (
    FiSourceCompilationProduct,
    FiSourceCompilationStage,
    aggregate_canonical_op_stage,
)
from lawvm.finland.replay_request import ReplayXmlRequest
from tests.corpus_pin_helpers import replay_xml_for_test

_GREEN_PARENT = "1985/336"


@pytest.fixture(scope="module")
def green_replay():
    return replay_xml(
        request=ReplayXmlRequest(
            parent_id=_GREEN_PARENT,
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
        )
    )


# ---------------------------------------------------------------------------
# (a) the carrier is populated + the partition holds on the green corpus
# ---------------------------------------------------------------------------


def test_canonical_op_stage_carrier_populated_partition(green_replay) -> None:
    stage = green_replay.products.canonical_op_stage
    assert stage is not None, (
        "ReplayProducts.canonical_op_stage must be populated on a green replay — "
        "the per-amendment canonical-op accounts are returned in source_compilation"
    )

    # candidate-op partition: total = emitted (owned) + declined (violation).
    assert stage.coverage.unit == "candidate_ops"
    assert stage.coverage.is_partition()
    assert stage.coverage.total == stage.coverage.owned + stage.coverage.violation
    # the green replay emits canonical ops; owned is the emitted-op count.
    assert stage.coverage.owned > 0
    source_entries = green_replay.source_compilation.stages
    assert source_entries
    assert all(entry.amendment_id for entry in source_entries)
    assert all(entry.stage.value is not None for entry in source_entries)
    assert all(
        not entry.stage.value
        or all(
            operation.resolved_source_statute == entry.amendment_id
            for operation in entry.stage.value
        )
        for entry in source_entries
    )

    # one blocking residual per declined candidate op (the genuine canonical-op
    # residue). violation == number of residuals — the strict-rejection declines.
    assert len(stage.residuals) == stage.coverage.violation

    # additive carrier: the decline VERDICT rides the #6 single-channel, not the
    # carrier — so the carrier itself carries NO findings, neutral authority,
    # empty evidence, and no merged op value.
    assert stage.findings == ()
    assert stage.authority.is_neutral
    assert stage.evidence.is_empty
    assert stage.value is None


# ---------------------------------------------------------------------------
# (b) FAITHFUL aggregation — the carrier is the fold over the producer's OWN
#     per-amendment accounts returned in source_compilation, NOT a union-findings
#     re-derivation.
# ---------------------------------------------------------------------------


def test_canonical_op_stage_carrier_is_faithful_producer_aggregate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The carrier is the fold over the producer's OWN per-amendment stages.

    Wrap the PRODUCTION ``build_canonical_op_stage`` (the per-amendment
    canonical-op stage builder) to record every stage it produces during a real
    replay. Re-aggregating those recorded stages with
    ``aggregate_canonical_op_stage`` must reproduce the carrier the replay
    assembly built — proving the carrier collects the producer's typed
    per-amendment accounts (threaded into ``ReplayResult.source_compilation``),
    NOT a reconstruction from the stage-tagless union findings (which
    carry no stage tag and so cannot isolate the per-amendment canonical-op
    partition). A re-derivation would NOT, in general, match the producer fold.
    """
    import lawvm.finland.compile_amendment as compile_amendment

    real_build = compile_amendment.build_canonical_op_stage
    produced: list[StageResult[list[ResolvedOp]]] = []

    def recording_build(resolved, findings):  # type: ignore[no-untyped-def]
        stage, carriers = real_build(resolved, findings)
        produced.append(stage)
        return stage, carriers

    monkeypatch.setattr(compile_amendment, "build_canonical_op_stage", recording_build)

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id=_GREEN_PARENT,
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
        )
    )

    assert produced, "compile_amendment_ops must build per-amendment canonical-op stages"
    returned_stages = tuple(entry.stage for entry in replay.source_compilation.stages)
    assert returned_stages
    assert all(
        returned is produced_stage
        for returned, produced_stage in zip(returned_stages, produced, strict=True)
    )

    independent = aggregate_canonical_op_stage(tuple(produced))
    carrier = replay.products.canonical_op_stage
    assert carrier is not None

    # The carrier IS the fold over the producer's own per-amendment accounts —
    # field-for-field equal to an independent re-aggregation of the SAME stages.
    assert independent.coverage.owned == carrier.coverage.owned
    assert independent.coverage.violation == carrier.coverage.violation
    assert independent.coverage.total == carrier.coverage.total
    assert independent.coverage.unit == carrier.coverage.unit
    assert independent.residuals == carrier.residuals


def test_source_program_product_preserves_equal_repeated_stage_records(
    green_replay,
) -> None:
    """The immutable carrier does not deduplicate equal stage occurrences."""

    (entry,) = green_replay.source_compilation.stages[:1]
    repeated = FiSourceCompilationStage(
        amendment_id=entry.amendment_id,
        stage=entry.stage,
    )
    product = FiSourceCompilationProduct(stages=(entry, repeated))

    assert len(product.stages) == 2
    assert product.stages[0].stage == product.stages[1].stage
    assert product.stages[0] is not product.stages[1]
    assert tuple(item.amendment_id for item in product.stages) == (
        entry.amendment_id,
        entry.amendment_id,
    )


def test_source_program_product_is_sink_independent_and_repeatable() -> None:
    """Caller destinations cannot alter the returned source-program owner."""

    def source_program_projection(replay: Any) -> tuple[object, ...]:
        product = replay.source_compilation
        return tuple(
            (
                entry.amendment_id,
                tuple(
                    (
                        operation.op,
                        operation.muutos_ir,
                        operation.cross_ir,
                        operation.amend_sub_ir,
                        operation.resolved_target_address,
                        operation.resolved_action_type,
                        operation.resolved_source_statute,
                        operation.resolved_source_issue_date,
                        operation.resolved_source_title,
                        operation.payload_completeness,
                    )
                    for operation in entry.stage.value
                ),
                entry.stage.evidence,
                entry.stage.residuals,
                entry.stage.findings,
                entry.stage.coverage,
                entry.stage.authority,
            )
            for entry in product.stages
        )

    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    compiled_ops: list[object] = ["compiled-sentinel"]
    legal_operations: list[object] = ["legal-sentinel"]
    failed_operations: list[object] = ["failed-sentinel"]
    replay_meta: dict[str, object] = {"sentinel": "before"}

    observed = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        compiled_ops_out=compiled_ops,
        lo_ops_out=legal_operations,
        failed_ops_out=failed_operations,
        replay_meta_out=replay_meta,
    )
    repeated = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert source_program_projection(observed) == source_program_projection(baseline)
    assert source_program_projection(observed) == source_program_projection(repeated)
    assert observed.run_account is not None
    assert baseline.run_account is not None
    assert repeated.run_account is not None
    assert observed.run_account.account_root == baseline.run_account.account_root
    assert repeated.run_account.account_root == baseline.run_account.account_root
    assert observed.findings == baseline.findings
    assert observed.write_receipts == baseline.write_receipts
    assert observed.serialize_text() == baseline.serialize_text()
    assert compiled_ops[0] == "compiled-sentinel"
    assert legal_operations[0] == "legal-sentinel"
    assert failed_operations[0] == "failed-sentinel"


def test_source_program_product_accounts_unavailable_source_terminal() -> None:
    """An unavailable source is a typed run-account terminal, not a drop."""

    class _MissingSourceCorpus:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def read_source_staged(self, amendment_id: str) -> Any:
            if amendment_id == "2026/87":
                inner = self._inner
                staged = inner.read_source_staged(amendment_id)
                return staged.unavailable(
                    disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
                    reason="release qualification test source absent",
                )
            inner = self._inner
            return inner.read_source_staged(amendment_id)

    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        corpus=_MissingSourceCorpus(get_corpus()),
    )

    source_reads = tuple(
        item
        for item in replay.source_read_results
        if item.claim.request_id == "2026/87"
    )
    assert len(source_reads) == 1
    assert type(source_reads[0].value) is SourceReadUnavailable
    assert source_reads[0].value.disposition is SourceReadDisposition.SOURCE_NOT_PRESENT
    assert all(
        entry.amendment_id != "2026/87"
        for entry in replay.source_compilation.stages
    )
    assert replay.run_account is not None
    source_program = next(
        component
        for component in replay.run_account.component_accounts
        if component.component.value == "source_program"
    )
    assert source_program.status.value == "partial"
    assert source_program.coverage.unit == "source_program_stage"
    assert source_program.coverage.residual >= 1
    assert source_program.coverage.is_partition()
    assert replay.run_account.replay_authorized is False
