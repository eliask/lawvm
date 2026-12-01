"""Original first-lowering custody checks for the Finnish operation partition."""

from dataclasses import replace
import copy

import pytest

from lawvm.core.clause_ast import ClauseAstLoweringDiagnostic
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationOccurrenceDerivation
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland import frontend_compile, johtolause
from lawvm.finland import process_pipeline
from lawvm.finland.johtolause.api import ClauseParseResult, parse_clause
from lawvm.finland.ops import (
    OpType,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    TargetSelectorCodecV1,
    _lo_target_record,
)
from lawvm.finland.parser_operation_partition_check import (
    OriginalLegalOperationCheckAgreement,
    OriginalLegalOperationCheckCode,
    OriginalLegalOperationCheckDisagreement,
    OriginalLegalOperationCheckResult,
    _admit_known_chapter_scope_enrichment,
    check_original_legal_operation_product,
)
from lawvm.finland.process_frontend_normalization import FrontendNormalizationCapture

_TEXT = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"


@pytest.mark.parametrize(
    ("original", "scoped", "tag"),
    (
        (
            LegalAddress(path=(("section", "7"),), special=FacetKind.HEADING),
            LegalAddress(path=(("chapter", "3"), ("section", "7")), special=FacetKind.HEADING),
            "chapter_scope_from_base_unique_section",
        ),
        (
            LegalAddress(path=(("part", "2"), ("section", "7")), ordinals=((0, 2), (1, 3)), root="supplements"),
            LegalAddress(path=(("part", "2"), ("chapter", "3"), ("section", "7")),
                         ordinals=((0, 2), (2, 3)), root="supplements"),
            "chapter_scope_from_base_unique_section",
        ),
        (
            LegalAddress(path=(("section", "7"), ("subsection", "1")), ordinals=((0, 2), (1, 3))),
            LegalAddress(path=(("part", "2"), ("chapter", "3"), ("section", "7"), ("subsection", "1")),
                         ordinals=((2, 2), (3, 3))),
            "chapter_scope_from_base_unique_descendant",
        ),
    ),
    ids=("heading-without-citation", "chapter-after-ordinal-prefix", "part-and-chapter"),
)
def test_named_chapter_scope_preserves_complete_address(
    original: LegalAddress, scoped: LegalAddress, tag: str,
) -> None:
    from lawvm.finland.ops import AmendmentOp

    before = LegalOperation(op_id="op_0", sequence=0, action=StructuralAction.REPLACE, target=original)
    expected = AmendmentOp(op_id="op_0", op_type=OpType.REPLACE, lo=before)
    confidence = ScopeConfidence(
        tag=tag,
        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="3",
    )

    def offer(address: LegalAddress) -> AmendmentOp:
        lo = replace(before, target=address, provenance_tags=(tag,), scope_confidence=confidence)
        return replace(
            expected, lo=lo, target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(lo)),
            scope_provenance_tags=(tag,), scope_confidence=confidence,
        )

    after = offer(scoped)
    descendant_scope = (
        (("part", "2"), ("chapter", "3"))
        if tag == "chapter_scope_from_base_unique_descendant"
        else None
    )
    admitted = _admit_known_chapter_scope_enrichment(
        expected=expected, expected_lo=before, after=after, descendant_scope=descendant_scope,
    )
    assert admitted == (after, after.lo)

    altered_targets = [replace(scoped, root="other")]
    if scoped.root is not None:
        altered_targets.append(replace(scoped, root=None))
    if scoped.special is not None:
        altered_targets.append(replace(scoped, special=None))
    if scoped.ordinals:
        altered_targets.extend((replace(scoped, ordinals=()), replace(scoped, ordinals=original.ordinals)))
    for altered in altered_targets:
        assert _admit_known_chapter_scope_enrichment(
            expected=expected, expected_lo=before, after=offer(altered), descendant_scope=descendant_scope,
        ) is None


@pytest.mark.parametrize("other_sink", [
    "lo_ops_out", "compiled_ops_out", "source_formula_occurrence_results_out", "canonical_op_stages",
])
def test_parser_partition_sink_alias_refuses_without_formula_request(other_sink: str) -> None:
    """Even empty destination aliases must refuse before source processing."""
    from lawvm.finland.process_call import resolve_process_amendment_call
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.process_result_builder import ProcessAmendmentSinks
    from lawvm.finland.statute import ReplayState, StatuteContext

    body = IRNode(kind=IRNodeKind.BODY)
    rows = []
    request = ProcessAmendmentRequest(
        amendment_id="2099/27",
        parent_id="2099/1",
        state=ReplayState(ir=body),
        ctx=StatuteContext(id="2099/1", title="Synthetic alias test", base_ir=body, base_xml_bytes=b"<body/>"),
    )
    sinks = ProcessAmendmentSinks(**{
        "parser_operation_partition_results_out": rows,
        other_sink: rows,
    })
    with pytest.raises(ValueError, match="FI_PARSER_OPERATION_PARTITION_SINK_ALIAS"):
        resolve_process_amendment_call(request, sinks)
    assert rows == []


def _capture_real_product(
    parse_result: ClauseParseResult,
) -> frontend_compile._LegalOperationProduct:
    diagnostics: list[ClauseAstLoweringDiagnostic] = []
    operations = tuple(
        frontend_compile.extract_johtolause_legal_ops_from_parse_result(parse_result, diagnostics_out=diagnostics)
    )
    assert operations
    return frontend_compile._capture_legal_operation_product(
        parse_result=parse_result,
        operations=operations,
        lowering_diagnostics=tuple(diagnostics),
    )


@pytest.mark.parametrize("wrong_scope_offer", [False, True], ids=("base-live", "chapter-seven"))
def test_2023_497_descendant_scope_at_operation_partition(
    monkeypatch: pytest.MonkeyPatch, wrong_scope_offer: bool,
) -> None:
    from lawvm.finland.parser_operation_partition import (
        ParserOperationPartitionProposal,
        propose_parser_operation_partition,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from tests.test_fi_parser_denominator_eligibility import _run_process

    expected = {
        31: "part:3/chapter:9/section:67/subsection:2",
        32: "part:3/chapter:9/section:67/subsection:3",
        37: "part:5/chapter:13/section:93/subsection:4",
    }
    results: list[ParserOperationPartitionResult] = []
    real_check = process_pipeline.check_parser_operation_partition

    def observe(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        normalization = inputs.normalization
        for index, target in expected.items():
            original = normalization.original_legal_operation_product.operations[index]
            offered = normalization.ops[index]
            assert str(original.target) == target.split("/", 2)[2]
            assert offered.lo is not None
            assert str(offered.lo.target) == target
            assert offered.scope_confidence is not None
            assert offered.scope_confidence.source is ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY
        if wrong_scope_offer:
            offer = normalization.ops[31]
            assert offer.lo is not None and offer.scope_confidence is not None
            confidence = replace(offer.scope_confidence, resolved_chapter="7")
            wrong = replace(
                offer.lo,
                target=LegalAddress(path=(
                    ("part", "3"), ("chapter", "7"), ("section", "67"), ("subsection", "2"),
                )),
                scope_confidence=confidence,
            )
            changed = replace(
                offer, lo=wrong, scope_confidence=confidence,
                target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(wrong)),
            )
            operations = (*normalization.ops[:31], changed, *normalization.ops[32:])
            # Keep offer roots coherent so the scope relation, not the stale-root guard, refuses it.
            roots = normalization.normalized_operation_value_roots
            roots = (*roots[:31], frontend_compile._amendment_op_value_root(changed), *roots[32:])
            inputs = replace(inputs, normalization=replace(
                normalization, ops=operations, normalized_operation_value_roots=roots,
            ))
            proposal = propose_parser_operation_partition(
                parse_result=inputs.parse_result,
                original_product=normalization.original_legal_operation_product,
                normalized_operations=operations,
            )
        result = real_check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)
        results.append(result)
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", observe)
    _run_process("2023/497", "2013/588")
    [result] = results
    if type(result) is ParserOperationOutsideFamilyAgreement:
        assert not wrong_scope_offer
        return
    assert type(result) is ParserOperationPartitionDisagreement
    subjects = {
        finding.subject for finding in result.findings
        if finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    }
    assert subjects & {f"normalized_operations[{index}]" for index in expected} == (
        {"normalized_operations[31]"} if wrong_scope_offer else set()
    ), result.findings


@pytest.mark.parametrize("omit_sidecar", [False, True], ids=("archived", "without-citation-sidecar"))
def test_2025_933_insert_citations_agree_at_strict_partition(
    monkeypatch: pytest.MonkeyPatch, omit_sidecar: bool,
) -> None:
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from tests.test_fi_parser_denominator_eligibility import _farchive_available, _run_process

    if not _farchive_available():
        pytest.skip("configured archive required for 2025/933")

    if omit_sidecar:
        check = process_pipeline.check_parser_operation_partition

        def without_bindings(
            *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
            producer_capture: FrontendNormalizationCapture | None,
        ) -> ParserOperationPartitionResult:
            assert inputs.parse_result.target_version_bindings
            parsed = replace(inputs.parse_result, target_version_bindings=())
            return check(
                inputs=replace(inputs, parse_result=parsed, normalization=replace(inputs.normalization, parse_result=parsed)),
                proposal=replace(proposal, parse_result=parsed),
                producer_capture=producer_capture,
            )

        monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", without_bindings)

    run = _run_process("2025/933", "2013/588")
    assert type(run.result) is FinlandProcessPhaseResult
    [partition] = run.result.parser_operation_partition_results
    assert type(partition) is ParserOperationOutsideFamilyAgreement, partition
    assert partition.authorizes_mutation is False
    assert tuple(
        (str(op.lo.target), op.target_version_statute_id, op.lo.target_version_dependency)
        for op in partition.normalized_operations
        if op.lo is not None and op.lo.action is StructuralAction.INSERT and op.target_version_statute_id is not None
    ) == (
        ("part:2/chapter:2/section:4/subsection:3", "2021/730", None),
        ("part:2/chapter:3/section:13/subsection:2/item:2b", "2025/201", None),
    )


@pytest.mark.parametrize(("old_text", "new_text", "section", "diagnostic"), (
    pytest.param(
        "osaksi laissa 730/2021, uusi 3 momentti",
        "osaksi laissa 731/2021, uusi 3 momentti",
        "4", "differs from the checked Insert occurrence citation", id="neighboring-replace",
    ),
    pytest.param(
        "osaksi laissa 201/2025, uusi 2 b kohta",
        "13 §:n 1 momentti on laissa 201/2025, uusi 2 b kohta",
        "13", "has no unique binding on the checked Insert occurrence", id="sibling-subsection",
    ),
    pytest.param(
        "osaksi laissa 730/2021, uusi 3 momentti",
        "osaksi laissa 730/2021 ja laissa 731/2021, uusi 3 momentti",
        "4", "has no unique binding on the checked Insert occurrence", id="competing-binding",
    ),
))
def test_2025_933_strict_insert_refuses_other_citation_bindings(
    monkeypatch: pytest.MonkeyPatch, old_text: str, new_text: str, section: str, diagnostic: str,
) -> None:
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.parser_operation_partition import (
        ParserOperationPartitionProposal,
        propose_parser_operation_partition,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.transparent_store import TransparentCorpusStore
    from tests.test_fi_parser_denominator_eligibility import _farchive_available, _run_process

    if not _farchive_available():
        pytest.skip("configured archive required for the 2025/933 hostile variants")

    corpus = get_corpus()
    assert isinstance(corpus, TransparentCorpusStore)
    read = corpus._read_source_bytes

    def read_variant(sid: str, lang: str = "fin") -> bytes | None:
        data = read(sid, lang)
        if sid != "2025/933" or lang != "fin":
            return data
        assert data is not None and data.count(old_text.encode()) == 1
        return data.replace(old_text.encode(), new_text.encode())

    monkeypatch.setattr(corpus, "_read_source_bytes", read_variant)
    check = process_pipeline.check_parser_operation_partition

    def offer_citation(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        assert new_text in inputs.acquired_clause_text
        assert producer_capture is not None
        normalization = inputs.normalization
        target = {
            "4": "part:2/chapter:2/section:4/subsection:3",
            "13": "part:2/chapter:3/section:13/subsection:2/item:2b",
        }[section]
        [(index, offer)] = [
            (index, op) for index, op in enumerate(normalization.ops)
            if op.lo is not None and op.lo.action is StructuralAction.INSERT and str(op.lo.target) == target
        ]
        changed = replace(offer, target_version_statute_id={"4": "2021/730", "13": "2025/201"}[section])
        ops = (*normalization.ops[:index], changed, *normalization.ops[index + 1:])
        roots = normalization.normalized_operation_value_roots
        roots = (*roots[:index], frontend_compile._amendment_op_value_root(changed), *roots[index + 1:])
        # Even a matching capture of the offered value cannot prove source attachment.
        capture = replace(producer_capture, operation_value_roots=roots)
        inputs = replace(inputs, normalization_capture=capture, normalization=replace(
            normalization, ops=ops, normalized_operation_value_roots=roots,
        ))
        proposal = propose_parser_operation_partition(
            parse_result=inputs.parse_result,
            original_product=normalization.original_legal_operation_product,
            normalized_operations=ops,
        )
        result = check(inputs=inputs, proposal=proposal, producer_capture=capture)
        assert type(result) is ParserOperationPartitionDisagreement
        [finding] = result.findings
        assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        assert finding.subject == f"normalized_operations[{index}]"
        assert diagnostic in finding.detail
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", offer_citation)
    run = _run_process("2025/933", "2013/588")
    assert type(run.result) is FinlandProcessPhaseResult
    [partition] = run.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    [block] = [finding for finding in run.result.findings() if finding.stage == "parser_operation_partition"]
    assert block.kind == "ELAB.STRICT_REJECTED_OPERATION" and block.blocking
    assert block.detail["rule_id"] == "fi.parser_operation_partition.v1"


@pytest.mark.parametrize("alteration", ["honest", "occurrence", "host", "dependency-host", "predecessor", "span"])
def test_2025_1383_insert_dependency_binds_to_exact_source_and_host(
    monkeypatch: pytest.MonkeyPatch, alteration: str,
) -> None:
    from hashlib import sha256

    from lawvm.core.ir import TargetVersionDependency
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal, propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from tests.test_fi_parser_denominator_eligibility import _farchive_available, _run_process

    if not _farchive_available():
        pytest.skip("configured archive required for 2025/1383")

    raw = get_corpus().read_source("2025/1383")
    assert raw is not None
    assert sha256(raw).hexdigest() == "c148956ea58740ed747070fb17c375352427641cd9ab8974aedf53b962385079"
    host = LegalAddress(path=(("part", "2"), ("chapter", "4"), ("section", "19")))
    wrong_host = LegalAddress(path=(("part", "3"), *host.path[1:]))
    dependency = TargetVersionDependency(
        source_statute_id="2025/933", target=host, rule_id="fi.target_version_binding", source_span=(8, 18),
    )
    check = process_pipeline.check_parser_operation_partition

    def check_offer(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        normalization = inputs.normalization
        renumber, offer = normalization.ops
        lo = offer.lo
        assert lo is not None and lo.action is StructuralAction.INSERT and lo.parse_witness is not None
        assert lo.target == LegalAddress(path=(*host.path, ("subsection", "3")))
        assert lo.target_version_dependency == dependency and offer.target_version_statute_id == "2025/933"
        if alteration == "honest":
            return check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)

        if alteration == "occurrence":
            changed_lo = replace(lo, parse_witness=replace(lo.parse_witness))
        elif alteration == "host":
            changed_lo = replace(lo, target=LegalAddress(path=(*wrong_host.path, lo.target.path[-1])))
        else:
            changed_dependency = {
                "dependency-host": replace(dependency, target=wrong_host),
                "predecessor": replace(dependency, source_statute_id="2025/201"),
                "span": replace(dependency, source_span=(9, 18)),
            }[alteration]
            changed_lo = replace(lo, target_version_dependency=changed_dependency)
        changed = replace(
            offer, lo=changed_lo, target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(changed_lo)),
        )
        ops = (renumber, changed)
        roots = (normalization.normalized_operation_value_roots[0], frontend_compile._amendment_op_value_root(changed))
        assert producer_capture is not None
        # Let the altered normalization attest to its own value, not to its source correspondence.
        capture = replace(
            producer_capture, operation_occurrences=(producer_capture.operation_occurrences[0], changed_lo),
            operation_value_roots=roots,
        )
        inputs = replace(inputs, normalization_capture=capture, normalization=replace(
            normalization, ops=ops, normalized_operation_value_roots=roots,
        ))
        proposal = propose_parser_operation_partition(
            parse_result=inputs.parse_result, original_product=normalization.original_legal_operation_product,
            normalized_operations=ops,
        )
        return check(inputs=inputs, proposal=proposal, producer_capture=capture)

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", check_offer)
    run = _run_process("2025/1383", "2013/588")
    assert type(run.result) is FinlandProcessPhaseResult
    [partition] = run.result.parser_operation_partition_results
    if alteration == "honest":
        assert type(partition) is ParserOperationOutsideFamilyAgreement, partition
        assert not partition.authorizes_mutation
    else:
        assert type(partition) is ParserOperationPartitionDisagreement
        assert (ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, "normalized_operations[1]") in {
            (finding.code, finding.subject) for finding in partition.findings
        }
        assert run.result.output.revision == 0
        [block] = [finding for finding in run.result.findings() if finding.stage == "parser_operation_partition"]
        assert block.kind == "ELAB.STRICT_REJECTED_OPERATION" and block.blocking


@pytest.mark.parametrize("alteration", ["honest", "wrong-host", "wrong-citation"])
def test_2023_497_insert_checks_section_host_and_citation(
    monkeypatch: pytest.MonkeyPatch, alteration: str,
) -> None:
    from lawvm.finland.parser_operation_partition import (
        ParserOperationPartitionProposal,
        propose_parser_operation_partition,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from tests.test_fi_parser_denominator_eligibility import _run_process

    check = process_pipeline.check_parser_operation_partition
    target = LegalAddress(path=(("part", "5"), ("chapter", "13"), ("section", "87"), ("subsection", "5")))
    index = 72

    def check_offer(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        normalization = inputs.normalization
        offer = normalization.ops[index]
        assert offer.lo is not None and offer.lo.target == target
        assert offer.lo.action is StructuralAction.INSERT
        assert offer.target_version_statute_id == "2022/695" and offer.lo.target_version_dependency is None
        if alteration != "honest":
            if alteration == "wrong-host":
                wrong = replace(offer.lo, target=replace(target, path=(("part", "3"), *target.path[1:])))
                changed = replace(
                    offer, lo=wrong, target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(wrong)),
                )
            else:
                # This act is cited, but it is not the source-last citation.
                changed = replace(offer, target_version_statute_id="2019/108")
            ops = (*normalization.ops[:index], changed, *normalization.ops[index + 1:])
            roots = normalization.normalized_operation_value_roots
            roots = (*roots[:index], frontend_compile._amendment_op_value_root(changed), *roots[index + 1:])
            inputs = replace(inputs, normalization=replace(
                normalization, ops=ops, normalized_operation_value_roots=roots,
            ))
            proposal = propose_parser_operation_partition(
                parse_result=inputs.parse_result,
                original_product=normalization.original_legal_operation_product,
                normalized_operations=ops,
            )
        return check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", check_offer)
    run = _run_process("2023/497", "2013/588")
    assert type(run.result) is FinlandProcessPhaseResult
    (partition,) = run.result.parser_operation_partition_results
    if alteration == "honest":
        assert type(partition) is ParserOperationOutsideFamilyAgreement, type(partition).__name__
        assert partition.normalized_operations[index].target_version_statute_id == "2022/695"
        return

    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    assert finding.subject == "normalized_operations[72]"
    if alteration == "wrong-host":
        assert "differs from the checked section host" in finding.detail
    else:
        assert "differs from the checked Insert occurrence citation" in finding.detail
    (block,) = (finding for finding in run.result.findings() if finding.stage == "parser_operation_partition")
    assert block.kind == "ELAB.STRICT_REJECTED_OPERATION" and block.blocking
    assert block.detail["rule_id"] == "fi.parser_operation_partition.v1"


def test_real_non_section_outside_residual_preserves_ordinary_insert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actual residual-owned source exclusion leaves Insert with ordinary owners."""
    import os
    from pathlib import Path
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.johtolause.source_expression_denominator import SourceExpressionDenominatorAccount
    from lawvm.finland.parser_denominator_eligibility import (
        FinlandEligibilityUnitKind, FinlandExactWholeSectionReplaceOutsideReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_denominator_eligibility_check import FinlandParserDenominatorEligibilityAgreement
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement, ParserOperationPartitionInputs, ParserOperationPartitionResult,
    )
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
    from tests.test_fi_parser_denominator_eligibility import _run_process

    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    if archive is None or not Path(archive).exists():
        pytest.skip("configured archive required for the actual non-section Insert")
    results: list[ParserOperationPartitionResult] = []
    real_check = process_pipeline.check_parser_operation_partition

    def capture(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        result = real_check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)
        results.append(result)
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", capture)
    operations: list[LegalOperation] = []
    run = _run_process("2020/326", "2020/87", sinks_out={"lo_ops_out": operations})
    assert len(results) == 1
    result = results[0]
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is result.evidence.inputs.normalization.ops
    assert len(run.eligibility) == 1
    eligibility = run.eligibility[0]
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    denominator = result.evidence.inputs.received_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert (denominator.unit_count, denominator.expression_count, denominator.residual_count) == (1, 0, 1)
    assert not denominator.overflows
    assert eligibility.account.denominator_account_root == denominator.account_root
    assert (eligibility.account.outside_count, eligibility.account.eligible_count,
            eligibility.account.unavailable_count, eligibility.account.contradicted_count,
            eligibility.account.invalid_count) == (1, 0, 0, 0, 0)
    (terminal,) = eligibility.account.terminals
    assert type(terminal) is OutsideExactWholeSectionReplaceFamily
    assert terminal.unit_kind is FinlandEligibilityUnitKind.RESIDUAL
    assert terminal.reason is FinlandExactWholeSectionReplaceOutsideReason.NON_SECTION_TARGET
    assert any(
        operation.source is not None and operation.source.statute_id == "2020/326"
        and operation.action is StructuralAction.INSERT
        and operation.target.path == (("section", "4"), ("subsection", "2"))
        for operation in operations
    )
    section = run.result.output.find_section("4")
    assert section is not None
    assert any(child.kind is IRNodeKind.SUBSECTION and child.label == "1" for child in section.children)
    assert any(child.kind is IRNodeKind.SUBSECTION and child.label == "2" for child in section.children)


def _first_operation_replacement(
    product: frontend_compile._LegalOperationProduct,
    operation: LegalOperation,
) -> frontend_compile._LegalOperationProduct:
    return replace(product, operations=(operation, *product.operations[1:]))


@pytest.mark.parametrize("alteration", ("stale_capture", "annex_selector"))
def test_outside_normalized_guards_are_live_before_ordinary_apply(
    monkeypatch: pytest.MonkeyPatch, alteration: str,
) -> None:
    """Refuse stale normalized values and annex selectors before Outside dispatch."""
    import os
    from pathlib import Path
    from lawvm.core.target_selector import AddressSegment, ScopeStatus, TargetScope, TargetSelector
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.parser_operation_partition_check import (
        PARSER_OPERATION_PARTITION_RULE_ID, ParserOperationPartitionCheckCode,
    )
    from lawvm.finland.process_frontend_normalization import (
        FrontendNormalizationResult, ProcessFrontendNormalizationContext,
    )
    from lawvm.finland.process_structural_prepare import ProcessStructuralPrepareContext
    from tests.test_fi_parser_denominator_eligibility import _run_process

    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    if archive is None or not Path(archive).exists():
        pytest.skip("configured archive required for the actual non-section Insert")
    real_normalize = ProcessFrontendNormalizationContext.run
    real_prepare = ProcessStructuralPrepareContext.prepare
    prepared: list[tuple[AmendmentOp, ...]] = []

    def corrupt(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        result = real_normalize(self)
        assert result.ops
        if alteration == "stale_capture":
            result.ops[0]._from_fallback = not result.ops[0]._from_fallback
            return result
        annex = AmendmentOp(
            op_type=result.ops[0].op_type,
            target_selector=TargetSelector(
                relative_path=(AddressSegment(kind="item", label="2"),),
                scope=TargetScope(
                    scope_status=ScopeStatus.EXPLICIT_SCOPE,
                    path=(AddressSegment(kind="appendix", label="E"),),
                ),
            ),
        )
        return replace(
            result, ops=(annex, *result.ops[1:]),
            normalized_operation_value_roots=(
                frontend_compile._amendment_op_value_root(annex),
                *result.normalized_operation_value_roots[1:],
            ),
        )

    def capture_prepare(self: ProcessStructuralPrepareContext) -> list[AmendmentOp]:
        prepared.append(tuple(self.ops))
        return real_prepare(self)

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", corrupt)
    monkeypatch.setattr(ProcessStructuralPrepareContext, "prepare", capture_prepare)
    operations: list[LegalOperation] = []
    run = _run_process("2020/326", "2020/87", sinks_out={"lo_ops_out": operations})
    assert prepared == [()]
    assert operations == []
    blockers = tuple(
        finding for finding in run.result.findings()
        if finding.detail.get("rule_id") == PARSER_OPERATION_PARTITION_RULE_ID
    )
    assert len(blockers) == 1
    assert blockers[0].blocking is True
    assert blockers[0].detail["clause_text"]
    expected = (
        ParserOperationPartitionCheckCode.NORMALIZED_CAPTURE if alteration == "stale_capture"
        else ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE
    )
    assert blockers[0].detail["codes"] == (expected.value,)
    section = run.result.output.find_section("4")
    assert section is not None
    assert any(child.kind is IRNodeKind.SUBSECTION and child.label == "1" for child in section.children)
    assert not any(child.kind is IRNodeKind.SUBSECTION and child.label == "2" for child in section.children)


def _codes(result: OriginalLegalOperationCheckResult) -> tuple[OriginalLegalOperationCheckCode, ...]:
    assert type(result) is OriginalLegalOperationCheckDisagreement
    return tuple(finding.code for finding in result.findings)


def test_checker_accepts_one_real_first_lowering_without_relowering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parse_result = parse_clause(_TEXT)
    real_lower = frontend_compile.extract_johtolause_legal_ops_from_parse_result
    lower_count = 0

    def counted_lower(
        parse_result: ClauseParseResult,
        diagnostics_out: list[ClauseAstLoweringDiagnostic] | None = None,
    ) -> list[LegalOperation]:
        nonlocal lower_count
        lower_count += 1
        return real_lower(parse_result, diagnostics_out=diagnostics_out)

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", counted_lower)
    product = _capture_real_product(parse_result)
    assert product.lowering_diagnostics == ()

    def reject_second_lower(*_args: object, **_kwargs: object) -> list[LegalOperation]:
        pytest.fail("the independent checker must not lower ClauseAST again")

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", reject_second_lower)
    monkeypatch.setattr(johtolause, "clause_ast_to_legal_ops_with_diagnostics", reject_second_lower)
    result = check_original_legal_operation_product(parse_result=parse_result, product=product)
    assert type(result) is OriginalLegalOperationCheckAgreement
    assert lower_count == 1
    assert result.parse_result is parse_result
    assert result.product is product
    assert result.operations is product.operations
    assert result.lowering_diagnostics is product.lowering_diagnostics
    assert len(result.operation_value_roots) == len(result.operations)


def test_checker_rejects_replaced_payload_body() -> None:
    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    changed = replace(
        product.operations[0],
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="changed body"),
    )
    result = check_original_legal_operation_product(
        parse_result=parsed, product=_first_operation_replacement(product, changed)
    )
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)


def test_checker_rejects_retargeted_original_operation() -> None:
    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    original = product.operations[0]
    path = (*original.target.path[:-1], (original.target.path[-1][0], "foreign-target"))
    changed = replace(
        original,
        target=LegalAddress(
            path=path,
            special=original.target.special,
            ordinals=original.target.ordinals,
            root=original.target.root,
        ),
    )
    result = check_original_legal_operation_product(
        parse_result=parsed, product=_first_operation_replacement(product, changed)
    )
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)


def test_checker_rejects_foreign_original_legal_operation() -> None:
    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    foreign = _capture_real_product(parse_clause("kumotaan asetuksen (127/2023) 9 §"))
    result = check_original_legal_operation_product(
        parse_result=parsed, product=_first_operation_replacement(product, foreign.operations[0])
    )
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)


def test_checker_rejects_same_object_payload_mutation_after_capture() -> None:
    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="before")
    operations = (replace(product.operations[0], payload=payload), *product.operations[1:])
    captured = frontend_compile._capture_legal_operation_product(
        parse_result=parsed,
        operations=operations,
        lowering_diagnostics=product.lowering_diagnostics,
    )
    assert type(check_original_legal_operation_product(parse_result=parsed, product=captured)) is (
        OriginalLegalOperationCheckAgreement
    )
    object.__setattr__(payload, "text", "after")
    result = check_original_legal_operation_product(parse_result=parsed, product=captured)
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)


def test_partition_candidate_joins_actual_first_lowering_witnesses() -> None:
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition

    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    proposal = propose_parser_operation_partition(
        parse_result=parsed,
        original_product=product,
        normalized_operations=(),
    )
    assert proposal.parse_result is parsed
    assert proposal.original_product is product
    assert len(proposal.expression_candidates) == 1
    members = proposal.expression_candidates[0].original_operations
    assert len(members) == len(product.operations)
    assert all(
        member is operation
        for member, operation in zip(
            members,
            product.operations,
            strict=True,
        )
    )
    assert proposal.unbound_original_operations == ()


def test_first_capture_conserves_occurrence_derivation_without_authorizing_it() -> None:
    parsed = parse_clause(_TEXT)
    product = _capture_real_product(parsed)
    original = product.operations[0]
    rider = OperationOccurrenceDerivation(
        rule_id="test.source_effect_derivation",
        parent_effect_id="sha256:" + "a" * 64,
        parent_action=original.action,
        parent_target=original.target,
    )
    object.__setattr__(original, "producer_occurrence_derivation", rider)
    result = check_original_legal_operation_product(parse_result=parsed, product=product)
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)

    captured = frontend_compile._capture_legal_operation_product(
        parse_result=parsed, operations=product.operations,
        lowering_diagnostics=product.lowering_diagnostics,
    )
    positive = check_original_legal_operation_product(parse_result=parsed, product=captured)
    assert type(positive) is OriginalLegalOperationCheckAgreement
    object.__setattr__(rider, "parent_effect_id", "sha256:" + "b" * 64)
    result = check_original_legal_operation_product(parse_result=parsed, product=captured)
    assert OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH in _codes(result)


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "labels"),
    (("2026/87", "2023/127", ("3", "4")), ("2026/100", "2024/716", ("1",))),
)
def test_partition_runs_on_actual_ordinary_process(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
) -> None:
    """Maintained handoff poisons ordinary partition for selected meaning.

    Capture still proves parse/eligibility subjects; the partition checker is
    not the selected-family member-meaning authority on a maintained attempt.
    """
    from tests.test_fi_parser_denominator_eligibility import capture_checked_subject_products
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )

    results: list[ParserOperationPartitionResult] = []
    real_check = process_pipeline.check_parser_operation_partition

    def capture_partition(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        result = real_check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)
        results.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline, "check_parser_operation_partition", capture_partition
    )
    subject = capture_checked_subject_products(
        monkeypatch, amendment_id, parent_id, labels
    )
    assert subject.labels == labels
    assert results == []


def test_partition_rechecks_coherently_regrouped_normalized_mutations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside compatibility yields production partition inputs for mutation rechecks.

    Maintained complete-bundle attempts poison normalize/partition; the retained
    compatibility outside pair keeps the production receiving-guard witness.
    """
    import os
    from pathlib import Path
    from tests.test_fi_parser_denominator_eligibility import _run_process
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionAgreement,
        ParserOperationPartitionDisagreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
        check_parser_operation_partition,
    )

    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    if archive is None or not Path(archive).exists():
        pytest.skip("configured archive required for outside partition production inputs")

    inputs_seen: list[ParserOperationPartitionInputs] = []

    def capture(
        *, inputs: ParserOperationPartitionInputs, proposal: object,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal

        assert type(proposal) is ParserOperationPartitionProposal
        result = check_parser_operation_partition(
            inputs=inputs, proposal=proposal, producer_capture=producer_capture,
        )
        assert type(result) in (
            ParserOperationPartitionAgreement,
            ParserOperationOutsideFamilyAgreement,
        ), result
        inputs_seen.append(inputs)
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", capture)
    _run_process("2020/326", "2020/87")
    (inputs,) = inputs_seen
    operations = inputs.normalization.ops
    # Outside single-op Insert: reorder of one op is a no-op agreement; keep
    # the adversarial mutations that still force disagreement.
    for mutation in ("source", "target", "body", "private_provenance", "drop", "duplicate"):
        first = copy.copy(operations[0])
        assert first.lo is not None
        if mutation == "source":
            assert first.lo.source is not None
            first.lo = replace(first.lo, source=replace(first.lo.source, effective="2099-01-01"))
            changed = (first, *operations[1:])
        elif mutation == "target":
            first = replace(first, lo=replace(first.lo, target=LegalAddress(path=(("section", "99"),))))
            changed = (first, *operations[1:])
        elif mutation == "body":
            first.lo = replace(first.lo, payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="foreign body"))
            changed = (first, *operations[1:])
        elif mutation == "private_provenance":
            first._from_fallback = True
            changed = (first, *operations[1:])
        elif mutation == "drop":
            changed = operations[1:]
        else:
            changed = (*operations, operations[0])
        altered = replace(inputs, normalization=replace(inputs.normalization, ops=changed))
        proposal = propose_parser_operation_partition(
            parse_result=altered.parse_result,
            original_product=altered.normalization.original_legal_operation_product,
            normalized_operations=changed,
        )
        result = check_parser_operation_partition(inputs=altered, proposal=proposal)
        assert type(result) is ParserOperationPartitionDisagreement, mutation
        assert result.evidence.inputs is altered
        assert result.findings


def test_partition_guard_is_live_before_structural_prepare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside compatibility keeps corrupt-normalize partition guard live.

    Maintained complete-bundle attempts poison normalize before this guard;
    the retained outside pair preserves the production receiving-path witness.
    """
    import os
    from pathlib import Path
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.parser_operation_partition_check import PARSER_OPERATION_PARTITION_RULE_ID
    from lawvm.finland.process_frontend_normalization import (
        FrontendNormalizationResult,
        ProcessFrontendNormalizationContext,
    )
    from lawvm.finland.process_structural_prepare import ProcessStructuralPrepareContext
    from tests.test_fi_parser_denominator_eligibility import _run_process

    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    if archive is None or not Path(archive).exists():
        pytest.skip("configured archive required for outside partition guard")

    real_normalize = ProcessFrontendNormalizationContext.run
    real_prepare = ProcessStructuralPrepareContext.prepare
    prepared: list[tuple[AmendmentOp, ...]] = []

    def corrupt(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        result = real_normalize(self)
        first = result.ops[0]
        assert first.lo is not None and first.lo.source is not None
        changed = replace(
            first,
            lo=replace(
                first.lo,
                source=replace(first.lo.source, effective="2099-01-01"),
            ),
        )
        return replace(result, ops=(changed, *result.ops[1:]))

    def capture_prepare(self: ProcessStructuralPrepareContext) -> list[AmendmentOp]:
        prepared.append(tuple(self.ops))
        return real_prepare(self)

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", corrupt)
    monkeypatch.setattr(ProcessStructuralPrepareContext, "prepare", capture_prepare)
    run = _run_process("2020/326", "2020/87")
    assert prepared == [()]
    blockers = tuple(
        finding
        for finding in run.result.findings()
        if finding.detail.get("rule_id") == PARSER_OPERATION_PARTITION_RULE_ID
    )
    assert len(blockers) == 1
    assert blockers[0].blocking is True
    assert blockers[0].detail["clause_text"]


def _synthetic_partition_inputs(text: str, *, withhold_selection: bool = False):
    from datetime import date
    from xml.sax.saxutils import escape
    from lawvm.core.xml_parse import parse_corpus_xml
    from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
    from lawvm.finland.johtolause.source_expression_denominator import SourceExpressionDenominatorAccount
    from lawvm.finland.metadata import get_johtolause_source_selection_from_tree
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.parser_denominator_eligibility import classify_finland_parser_denominator_eligibility
    from lawvm.finland.parser_denominator_eligibility_check import check_finland_parser_denominator_eligibility
    from lawvm.finland.parser_denominator_receiving import (
        build_finland_parser_denominator_receiving_relation,
        retain_finland_parser_denominator_emitted_account_check,
    )
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingAgreement,
        check_finland_parser_denominator_receiving,
    )
    from lawvm.finland.johtolause.source_expression_denominator_check import check_source_expression_denominator
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionInputs
    from lawvm.finland.process_frontend_normalization import FrontendNormalizationResult
    from lawvm.finland.source_model import AmendmentSourceModel

    ambiguous_block = '<block name="substitutions"></block>' if withhold_selection else ""
    raw = (
        '<root><act><preamble><formula name="enactingClause"><blockContainer>'
        f'<block name="substitutions">{escape(text)}</block>'
        f'{ambiguous_block}'
        '</blockContainer></formula></preamble></act></root>'
    ).encode()
    tree = parse_corpus_xml(raw)
    parsed = parse_clause(text, statute_id="2099/27")
    product = _capture_real_product(parsed)
    tape = parsed.parser_evidence
    assert type(tape) is ClauseParserEvidenceTape
    denominator = parsed.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    emitted = retain_finland_parser_denominator_emitted_account_check(
        check_source_expression_denominator(denominator, parser_input_text=text),
    )
    selection = get_johtolause_source_selection_from_tree(tree)
    relation = build_finland_parser_denominator_receiving_relation(
        raw_source_bytes=raw, acquired_clause_text=text,
        acquisition_raw_clause_text=text, acquisition_preamble_text=text,
        acquisition_selected_lane="preamble", selection=selection,
        received_denominator=denominator, parse_result=parsed,
        emitted_account_check=emitted,
        affecting_work_id="2099/27", affected_work_id="2023/127",
    )
    receiving = check_finland_parser_denominator_receiving(
        relation, raw_source_bytes=raw, acquired_clause_text=text,
        acquisition_raw_clause_text=text, acquisition_preamble_text=text,
        acquisition_selected_lane="preamble", selection=selection,
        received_denominator=denominator, parser_input_text=parsed.parser_input_text,
        normalized_parser_text=tape.parser_text, parser_tokens=tape.parser_tokens,
        normalization_rule_ids=tape.normalization_rule_ids,
        emitted_account_check=emitted,
        affecting_work_id="2099/27", affected_work_id="2023/127",
    )
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    account = classify_finland_parser_denominator_eligibility(
        denominator, receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id="2099/27", affected_work_id="2023/127",
    )
    eligibility = check_finland_parser_denominator_eligibility(
        account, denominator=denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id="2099/27", affected_work_id="2023/127",
    )
    metadata = frontend_compile._AmendmentTreeMetadata(
        source_issue_date=date(2026, 1, 2), source_title="Synthetic amendment",
        effective_date=date(2026, 2, 3), expiry_date=None,
        provision_expiry_overrides=(), section_expiry_overrides=(),
        source_language_witness=None,
    )
    converted = [
        op for index, original in enumerate(product.operations)
        for op in AmendmentOp.from_lo(original, index)
    ]
    normalized = tuple(frontend_compile._enrich_ops_from_amendment_tree(
        converted, "2099/27", tree, parent_id="2023/127", metadata=metadata,
        source_model=AmendmentSourceModel.from_tree(tree, source_bytes=raw),
        johto=text, parser_evidence=tape,
    ))
    normalization = FrontendNormalizationResult(
        parse_result=parsed, original_legal_operation_product=product,
        ops=normalized, temporal_events=(), source_effects=(), effect_relations=(),
        normalized_operation_value_roots=tuple(
            frontend_compile._amendment_op_value_root(operation) for operation in normalized
        ),
        effect_lifecycle_events=(), elaboration_observations=(),
        process_findings=(), canonical_stage_findings=(),
    )
    return ParserOperationPartitionInputs(
        parse_result=parsed, normalization=normalization,
        received_denominator=denominator, emitted_account_check=emitted,
        receiving_relation=relation, receiving_result=receiving,
        eligibility_account=account, eligibility_result=eligibility,
        raw_source_bytes=raw, source_revision=None, acquired_clause_text=text,
        acquisition_raw_clause_text=text, acquisition_preamble_text=text,
        acquisition_selected_lane="preamble", selection=selection,
        affecting_work_id="2099/27", affected_work_id="2023/127", metadata=metadata,
    )


def test_partition_accepts_synthetic_source_stamp_without_relowering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement, check_parser_operation_partition,
    )
    inputs = _synthetic_partition_inputs(_TEXT)

    def forbidden(*_args: object, **_kwargs: object) -> object:
        pytest.fail("partition checker reparsed, relowered or reran normalization")

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", forbidden)
    monkeypatch.setattr(frontend_compile, "_enrich_ops_from_amendment_tree", forbidden)
    monkeypatch.setattr(frontend_compile, "prepare_clause_parser_evidence", forbidden)
    monkeypatch.setattr(johtolause, "clause_ast_to_legal_ops_with_diagnostics", forbidden)
    proposal = propose_parser_operation_partition(
        parse_result=inputs.parse_result,
        original_product=inputs.normalization.original_legal_operation_product,
        normalized_operations=inputs.normalization.ops,
    )
    result = check_parser_operation_partition(inputs=inputs, proposal=proposal)
    assert type(result) is ParserOperationPartitionAgreement, result
    assert result.ordinary_operations == ()
    assert all(
        left is right
        for left, right in zip(result.selected_operations, inputs.normalization.ops, strict=True)
    )
    assert result.authorizes_mutation is False


@pytest.mark.parametrize(("root", "ordinals"), (("supplements", ()), (None, ((0, 2),))))
def test_selected_whole_section_refuses_unexpressed_occurrence_or_compartment(
    root: str | None, ordinals: tuple[tuple[int, int], ...],
) -> None:
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionCheckCode, ParserOperationPartitionDisagreement, check_parser_operation_partition,
    )

    inputs = _synthetic_partition_inputs(_TEXT)
    stage = inputs.normalization
    product = stage.original_legal_operation_product
    first, *others = product.operations
    target = replace(first.target, root=root, ordinals=ordinals)
    recaptured = frontend_compile._capture_legal_operation_product(
        parse_result=inputs.parse_result,
        operations=(replace(first, target=target), *others),
        lowering_diagnostics=product.lowering_diagnostics,
    )
    first_normalized, *normal_others = stage.ops
    assert first_normalized.lo is not None
    operations = (replace(first_normalized, lo=replace(first_normalized.lo, target=target)), *normal_others)
    normalization = replace(
        stage, original_legal_operation_product=recaptured, ops=operations,
        normalized_operation_value_roots=tuple(frontend_compile._amendment_op_value_root(op) for op in operations),
    )
    proposal = propose_parser_operation_partition(
        parse_result=inputs.parse_result, original_product=recaptured, normalized_operations=operations,
    )
    result = check_parser_operation_partition(inputs=replace(inputs, normalization=normalization), proposal=proposal)
    assert type(result) is ParserOperationPartitionDisagreement
    (finding,) = result.findings
    assert finding.code is ParserOperationPartitionCheckCode.SOURCE_TARGET


def test_complete_scoped_section_population_uses_outside_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All-SCOPED_SECTION/EXPRESSION Outside populations use OutsideAgreement."""
    from lawvm.finland.parser_denominator_eligibility import (
        FinlandEligibilityUnitKind,
        FinlandExactWholeSectionReplaceOutsideReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        check_parser_operation_partition,
    )

    text = "muutetaan asetuksen (127/2023) 2 luvun 3 § seuraavasti:"
    inputs = _synthetic_partition_inputs(text)

    def forbidden(*_args: object, **_kwargs: object) -> object:
        pytest.fail("partition checker reparsed, relowered or reran normalization")

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", forbidden)
    monkeypatch.setattr(frontend_compile, "_enrich_ops_from_amendment_tree", forbidden)
    monkeypatch.setattr(frontend_compile, "prepare_clause_parser_evidence", forbidden)
    monkeypatch.setattr(johtolause, "clause_ast_to_legal_ops_with_diagnostics", forbidden)
    proposal = propose_parser_operation_partition(
        parse_result=inputs.parse_result,
        original_product=inputs.normalization.original_legal_operation_product,
        normalized_operations=inputs.normalization.ops,
    )
    result = check_parser_operation_partition(inputs=inputs, proposal=proposal)
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is inputs.normalization.ops
    (terminal,) = inputs.eligibility_result.account.terminals  # type: ignore[union-attr]
    assert type(terminal) is OutsideExactWholeSectionReplaceFamily
    assert terminal.reason is FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION
    assert terminal.unit_kind is FinlandEligibilityUnitKind.EXPRESSION
    assert result.authorizes_mutation is False


@pytest.mark.parametrize("absence", (False, True))
def test_partition_distinguishes_outside_and_absent_populations(absence: bool) -> None:
    from lawvm.finland.johtolause.source_expression_denominator import SourceExpressionDenominatorAbsence
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionDisagreement, ParserOperationOutsideFamilyAgreement, check_parser_operation_partition,
    )
    inputs = _synthetic_partition_inputs(
        "muutetaan asetuksen (127/2023) 2 luvun 3 § seuraavasti:"
        if absence else "kumotaan asetuksen (127/2023) 8 §",
    )
    if absence:
        parsed = replace(inputs.parse_result, source_expression_denominator=(
            SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE
        ))
        inputs = replace(inputs, parse_result=parsed, received_denominator=parsed.source_expression_denominator)
    proposal = propose_parser_operation_partition(
        parse_result=inputs.parse_result,
        original_product=inputs.normalization.original_legal_operation_product,
        normalized_operations=inputs.normalization.ops,
    )
    result = check_parser_operation_partition(inputs=inputs, proposal=proposal)
    assert type(result) is (ParserOperationPartitionDisagreement if absence else ParserOperationOutsideFamilyAgreement)
    assert result.evidence.inputs.normalization.ops is inputs.normalization.ops
    if type(result) is ParserOperationPartitionDisagreement:
        assert result.findings
    else:
        assert type(result) is ParserOperationOutsideFamilyAgreement
        assert result.normalized_operations is inputs.normalization.ops
        assert result.authorizes_mutation is False


_OUTSIDE_WITH_UNRESOLVED_AMENDMENT = "kumotaan asetuksen (127/2023) 8 § ja muutetaan asetusta"


@pytest.mark.parametrize("text", (
    _OUTSIDE_WITH_UNRESOLVED_AMENDMENT,
    "kumotaan asetuksen (127/2023) 8 §, muutetaan 3 ja 3 §",
))
def test_outside_handoff_refuses_complete_mixed_negative_population(text: str) -> None:
    """An Outside unit cannot launder a neighbouring unresolved selected unit."""
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionDisagreement, check_parser_operation_partition
    inputs = _synthetic_partition_inputs(text)
    proposal = propose_parser_operation_partition(
        parse_result=inputs.parse_result,
        original_product=inputs.normalization.original_legal_operation_product,
        normalized_operations=inputs.normalization.ops,
    )
    result = check_parser_operation_partition(inputs=inputs, proposal=proposal)
    assert type(result) is ParserOperationPartitionDisagreement
    assert result.findings


def test_outside_forward_admits_continuation_consumed_beside_section_subreference() -> None:
    """Outside subsection + CONTINUATION_CONSUMED residual forwards ordinary custody.

    Discriminates the P2 Outside correspondence family for sellaisena-kuin
    sentinel accounting: SECTION_SUBREFERENCE Outside beside PARSER_RESIDUAL /
    CONTINUATION_CONSUMED must reach OutsideFamilyAgreement without admitting
    other parser residuals (bare amendment / duplicate-label negatives stay refused).
    """
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionResidualKind,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityUnavailable,
        FinlandExactWholeSectionReplaceOutsideReason,
        FinlandExactWholeSectionReplaceUnavailableReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        check_parser_operation_partition,
    )

    text = (
        "muutetaan asetuksen (127/2023) 2 §:n 2 momentti, sellaisena kuin se on "
        "laissa 99/2022, seuraavasti:"
    )
    inputs = _synthetic_partition_inputs(text)
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    assert (account.outside_count, account.eligible_count, account.unavailable_count) == (1, 0, 1)
    assert any(
        type(terminal) is OutsideExactWholeSectionReplaceFamily
        and terminal.reason
        is FinlandExactWholeSectionReplaceOutsideReason.SECTION_SUBREFERENCE
        for terminal in account.terminals
    )
    assert any(
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.PARSER_RESIDUAL
        for terminal in account.terminals
    )
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )

    denominator = inputs.parse_result.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert any(
        residual.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
        for residual in denominator.residuals
    )
    result = check_parser_operation_partition(
        inputs=inputs,
        proposal=propose_parser_operation_partition(
            parse_result=inputs.parse_result,
            original_product=inputs.normalization.original_legal_operation_product,
            normalized_operations=inputs.normalization.ops,
        ),
    )
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is inputs.normalization.ops
    assert result.authorizes_mutation is False


def test_outside_forward_admits_continuation_consumed_with_accounted_expression_overflow() -> None:
    """Outside retained units + CONTINUATION_CONSUMED + EXPRESSIONS overflow forward.

    Discriminates the bounded-denominator conservation family: accounted
    expression-overflow digests must not force PartitionDisagreement when every
    retained expression is Outside or selection-unavailable and the lone residual
    is CONTINUATION_CONSUMED.
    """
    from lawvm.finland.johtolause.source_expression_denominator import (
        MAX_RETAINED_EXPRESSIONS,
        SourceExpressionDenominatorAccount,
        SourceExpressionOverflowCategory,
        SourceExpressionResidualKind,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityUnavailable,
        FinlandExactWholeSectionReplaceOutsideReason,
        FinlandExactWholeSectionReplaceUnavailableReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        check_parser_operation_partition,
    )

    # Chapter-scoped refs stay SCOPED_SECTION Outside (live 2025/572 family).
    # Bare "N §" / unscoped kumotaan mint EligibleExactWholeSectionReplace.
    sections = ", ".join(
        f"2 luvun {index} §" for index in range(1, MAX_RETAINED_EXPRESSIONS + 6)
    )
    text = (
        f"muutetaan asetuksen (127/2023) {sections}, sellaisena kuin se on "
        "laissa 99/2022, seuraavasti:"
    )
    inputs = _synthetic_partition_inputs(text)
    denominator = inputs.parse_result.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert len(denominator.expressions) == MAX_RETAINED_EXPRESSIONS
    assert denominator.overflows
    (overflow,) = denominator.overflows
    assert overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS
    assert overflow.omitted_count == 5
    assert any(
        residual.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
        for residual in denominator.residuals
    )
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    assert account.eligible_count == 0
    assert account.subject_count == 0
    assert account.outside_count > 0
    assert any(
        type(terminal) is OutsideExactWholeSectionReplaceFamily
        and terminal.reason
        is FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION
        for terminal in account.terminals
    )
    assert any(
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.EXPRESSION_OVERFLOW
        and terminal.source_unit_root == overflow.root
        for terminal in account.terminals
    )
    result = check_parser_operation_partition(
        inputs=inputs,
        proposal=propose_parser_operation_partition(
            parse_result=inputs.parse_result,
            original_product=inputs.normalization.original_legal_operation_product,
            normalized_operations=inputs.normalization.ops,
        ),
    )
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.authorizes_mutation is False


def test_real_outside_continuation_consumed_population_uses_outside_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corpus pin: 2022/1313 Outside+CONTINUATION_CONSUMED reaches OutsideFamilyAgreement."""
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionResidualKind,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityUnavailable,
        FinlandExactWholeSectionReplaceUnavailableReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping Outside+continuation pin")
    results: list[ParserOperationPartitionResult] = []
    real_check = process_pipeline.check_parser_operation_partition

    def capture(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        result = real_check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)
        results.append(result)
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", capture)
    run = _run_process("2022/1313", "2004/1287")
    assert len(results) == 1
    result = results[0]
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is result.evidence.inputs.normalization.ops
    assert result.authorizes_mutation is False
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )

    denominator = results[0].evidence.inputs.parse_result.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert any(
        residual.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
        for residual in denominator.residuals
    )
    assert len(run.eligibility) == 1
    eligibility = run.eligibility[0]
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert eligibility.account.eligible_count == 0
    assert eligibility.account.unavailable_count > 0
    assert eligibility.account.outside_count > 0
    assert any(
        type(terminal) is OutsideExactWholeSectionReplaceFamily for terminal in eligibility.account.terminals
    )
    assert any(
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.PARSER_RESIDUAL
        for terminal in eligibility.account.terminals
    )


def test_outside_forward_admits_selection_withheld_beside_action_outside() -> None:
    """Outside + selection-withheld in-profile neighbour forwards ordinary custody.

    Discriminates the P2 Outside correspondence family: ACTION_OUTSIDE_REPLACE
    with bound ops beside a withheld whole-section Replace expression must not
    fall into unsupported_terminal / population disagreement.
    """
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityUnavailable,
        FinlandExactWholeSectionReplaceOutsideReason,
        FinlandExactWholeSectionReplaceUnavailableReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_denominator_receiving import (
        FinlandParserDenominatorSelectionDisposition,
    )
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionDisagreement,
        check_parser_operation_partition,
    )

    text = "kumotaan asetuksen (127/2023) 8 § ja muutetaan 3 §"
    withheld = _synthetic_partition_inputs(text, withhold_selection=True)
    assert (
        withheld.receiving_result.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.WITHHELD
    )
    account = withheld.eligibility_result.account  # type: ignore[union-attr]
    assert (account.outside_count, account.eligible_count, account.unavailable_count) == (1, 0, 1)
    reasons = {
        type(terminal).__name__: getattr(getattr(terminal, "reason", None), "value", None)
        for terminal in account.terminals
    }
    assert reasons[OutsideExactWholeSectionReplaceFamily.__name__] == (
        FinlandExactWholeSectionReplaceOutsideReason.ACTION_OUTSIDE_REPLACE.value
    )
    assert reasons[ExactWholeSectionReplaceEligibilityUnavailable.__name__] == (
        FinlandExactWholeSectionReplaceUnavailableReason.SELECTION_WITHHELD.value
    )
    proposal = propose_parser_operation_partition(
        parse_result=withheld.parse_result,
        original_product=withheld.normalization.original_legal_operation_product,
        normalized_operations=withheld.normalization.ops,
    )
    result = check_parser_operation_partition(inputs=withheld, proposal=proposal)
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is withheld.normalization.ops
    assert result.authorizes_mutation is False

    selected = _synthetic_partition_inputs(text)
    assert (
        selected.receiving_result.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    )
    selected_account = selected.eligibility_result.account  # type: ignore[union-attr]
    assert selected_account.eligible_count == 1
    selected_result = check_parser_operation_partition(
        inputs=selected,
        proposal=propose_parser_operation_partition(
            parse_result=selected.parse_result,
            original_product=selected.normalization.original_legal_operation_product,
            normalized_operations=selected.normalization.ops,
        ),
    )
    assert type(selected_result) is ParserOperationPartitionDisagreement
    assert selected_result.findings


def test_real_outside_selection_withheld_population_uses_outside_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corpus pin: 2018/1359 Outside+withheld mix reaches OutsideFamilyAgreement."""
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityUnavailable,
        FinlandExactWholeSectionReplaceUnavailableReason,
        OutsideExactWholeSectionReplaceFamily,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionInputs,
        ParserOperationPartitionResult,
    )
    from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping Outside+withheld pin")
    results: list[ParserOperationPartitionResult] = []
    real_check = process_pipeline.check_parser_operation_partition

    def capture(
        *, inputs: ParserOperationPartitionInputs, proposal: ParserOperationPartitionProposal,
        producer_capture: FrontendNormalizationCapture | None,
    ) -> ParserOperationPartitionResult:
        result = real_check(inputs=inputs, proposal=proposal, producer_capture=producer_capture)
        results.append(result)
        return result

    monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", capture)
    run = _run_process("2018/1359", "2004/1287")
    assert len(results) == 1
    result = results[0]
    assert type(result) is ParserOperationOutsideFamilyAgreement, result
    assert result.normalized_operations is result.evidence.inputs.normalization.ops
    assert result.authorizes_mutation is False
    assert len(run.eligibility) == 1
    eligibility = run.eligibility[0]
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert eligibility.account.eligible_count == 0
    assert eligibility.account.unavailable_count > 0
    assert eligibility.account.outside_count > 0
    assert any(
        type(terminal) is OutsideExactWholeSectionReplaceFamily for terminal in eligibility.account.terminals
    )
    assert any(
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.SELECTION_WITHHELD
        for terminal in eligibility.account.terminals
    )


@pytest.mark.parametrize("mutation", ("private_provenance", "lo_target", "drop", "duplicate", "reorder"))
def test_outside_handoff_rechecks_original_normalized_value_capture(mutation: str) -> None:
    from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement, ParserOperationPartitionDisagreement,
        ParserOperationPartitionCheckCode, check_parser_operation_partition,
    )
    inputs = _synthetic_partition_inputs("kumotaan asetuksen (127/2023) 8 ja 9 §")
    actual = inputs.normalization.ops

    def check(current):
        return check_parser_operation_partition(
            inputs=current,
            proposal=propose_parser_operation_partition(
                parse_result=current.parse_result,
                original_product=current.normalization.original_legal_operation_product,
                normalized_operations=current.normalization.ops,
            ),
        )

    assert type(check(inputs)) is ParserOperationOutsideFamilyAgreement
    if mutation == "private_provenance":
        first = copy.copy(actual[0])
        first._from_fallback = not first._from_fallback
        changed = (first, *actual[1:])
    elif mutation == "lo_target":
        first = copy.copy(actual[0])
        assert first.lo is not None
        first.lo = replace(first.lo, target=LegalAddress(path=(("section", "99"),)))
        changed = (first, *actual[1:])
    elif mutation == "drop":
        changed = actual[1:]
    elif mutation == "duplicate":
        changed = (*actual, actual[0])
    else:
        changed = tuple(reversed(actual))
    altered = replace(inputs, normalization=replace(inputs.normalization, ops=changed))
    result = check(altered)
    assert type(result) is ParserOperationPartitionDisagreement
    assert any(finding.code is ParserOperationPartitionCheckCode.NORMALIZED_CAPTURE for finding in result.findings)


def test_normalized_value_capture_ignores_only_selector_memo_caches() -> None:
    inputs = _synthetic_partition_inputs("kumotaan asetuksen (127/2023) 8 §")
    (operation,) = inputs.normalization.ops
    before = frontend_compile._amendment_op_value_root(operation)
    assert operation._target_cols_cache is None
    operation.target_cols
    assert operation._target_cols_cache is not None
    assert frontend_compile._amendment_op_value_root(operation) == before


def test_outside_forward_predicate_accepts_continuation_consumed_shape() -> None:
    from lawvm.finland.parser_operation_partition_check import (
        eligibility_population_forwards_to_outside_ordinary,
    )

    inputs = _synthetic_partition_inputs(
        "muutetaan asetuksen (127/2023) 2 §:n 2 momentti, sellaisena kuin se on "
        "laissa 99/2022, seuraavasti:"
    )
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    denominator = inputs.parse_result.source_expression_denominator
    assert eligibility_population_forwards_to_outside_ordinary(
        denominator=denominator,
        eligibility_account=account,
    )


def test_outside_forward_predicate_refuses_unaccounted_residual() -> None:
    from lawvm.finland.parser_operation_partition_check import (
        eligibility_population_forwards_to_outside_ordinary,
    )

    inputs = _synthetic_partition_inputs(_OUTSIDE_WITH_UNRESOLVED_AMENDMENT)
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    denominator = inputs.parse_result.source_expression_denominator
    assert not eligibility_population_forwards_to_outside_ordinary(
        denominator=denominator,
        eligibility_account=account,
    )


def test_influence_projection_keeps_unaccounted_parser_residual() -> None:
    """A genuine residual population still mints its source-compilation negative."""

    from lawvm.finland.checked_transition_history_ingress import (
        _eligibility_source_negative_unit_specs,
    )
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
        SourceExpressionResidualKind,
    )

    inputs = _synthetic_partition_inputs(_OUTSIDE_WITH_UNRESOLVED_AMENDMENT)
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    denominator = inputs.parse_result.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    (unresolved,) = (
        unit for unit in denominator.residuals
        if unit.kind is SourceExpressionResidualKind.NO_EXPRESSION
    )
    specs = _eligibility_source_negative_unit_specs(
        account,
        denominator=denominator,
    )
    assert any(
        spec.source_unit_root == unresolved.root
        and spec.reason_code == "eligibility_unavailable:parser_residual"
        for spec in specs
    )


def test_outside_forward_predicate_accepts_accounted_expression_overflow() -> None:
    from lawvm.finland.checked_transition_history_ingress import (
        _eligibility_source_negative_unit_specs,
    )
    from lawvm.finland.johtolause.source_expression_denominator import (
        MAX_RETAINED_EXPRESSIONS,
    )
    from lawvm.finland.parser_operation_partition_check import (
        eligibility_population_forwards_with_expression_overflow,
    )

    sections = ", ".join(
        f"2 luvun {index} §" for index in range(1, MAX_RETAINED_EXPRESSIONS + 6)
    )
    inputs = _synthetic_partition_inputs(
        f"muutetaan asetuksen (127/2023) {sections}, sellaisena kuin se on "
        "laissa 99/2022, seuraavasti:"
    )
    account = inputs.eligibility_result.account  # type: ignore[union-attr]
    denominator = inputs.parse_result.source_expression_denominator
    assert eligibility_population_forwards_with_expression_overflow(
        denominator=denominator,
        eligibility_account=account,
    )
    assert (
        _eligibility_source_negative_unit_specs(
            account,
            denominator=denominator,
        )
        == ()
    )
