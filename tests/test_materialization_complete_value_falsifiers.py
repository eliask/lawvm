"""Materialization-contract §13 falsifiers against the current default consumer.

The serving complete-parent query is ``materialize_verified_parent_pit_ex``.
It independently checks a ``TimelineRawQueryObservation`` and then serves the
tree built by the legacy per-address materializer
(``_materialize_pit_ex_captured``) plus Finland post-PIT reconstruction in
``replay_products.build_replay_products``.  These tests falsify the reading
that the checked observation is the serving owner of the final tree:

- a nested base-seeded descendant can overlay a selected complete parent
  even when the writes are disjoint, because the mask/overlay relation is
  decided by local ``snapshot_ownership``/content heuristics, not by an
  explicit snapshot relation;
- a rejected checked observation is carried as evidence while the same tree
  is produced anyway, so the observation cannot be the deciding owner;
- the served Finland tree additionally passes through post-observation
  reconstruction helpers that the observation never sees.

Negative/consumer controls keep the claims honest: disabling the legacy
materializer stops the consumer, and disabling the observation checker does
not change the served tree.  Nothing here qualifies a positive source or a
complete legal-state value; every subject remains observation-only.
"""

import hashlib
from collections.abc import Callable
from typing import ParamSpec, TypeVar

import pytest

from lawvm.core import timeline, timeline_selection as selection
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash, irnode_to_text
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    TimelineRequiredEffectInfluenceAccount,
)
from lawvm.substrate.canonical_json import canonical_json_bytes
from tests.test_fi_outside_ordinary_composition import (
    _honest_ordinary_run,
    _permit_synthetic_parent_query_setup,
)


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _root(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def _addr(*path: tuple[str, str]) -> LegalAddress:
    return LegalAddress(path=tuple(path))


def _version(
    *,
    content: IRNode | None,
    effective: str,
    source: OperationSource | None = None,
    sequence: int = 0,
    ownership: str = "unresolved",
) -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        content=content,
        source=source,
        operation_sequence=sequence,
        snapshot_ownership=ownership,
        content_hash=irnode_content_hash(content),
    )


# --- F1: nested base-seeded descendant overlays a selected complete parent ---
#
# Base: chapter 2 carrying section 3 (subsections 1, 2) and section 4.
# One amendment writes only chapter[2] with a payload containing section 5.
# The base-seeded descendants at /chapter[2]/section[3] and
# /chapter[2]/section[4] have no amendment write: the two write families are
# disjoint.  Whether those descendants reappear inside the selected chapter
# is decided by the materializer's local ownership/content heuristic, not by
# a committed snapshot relation.

_BASE_SECTION3 = IRNode(
    kind=IRNodeKind.SECTION,
    label="3",
    children=(
        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base s3 sub1 text"),
        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="base s3 sub2 text"),
    ),
)
_BASE_SECTION4 = IRNode(kind=IRNodeKind.SECTION, label="4", text="base s4 text")
_BASE_CHAPTER = IRNode(
    kind=IRNodeKind.CHAPTER,
    label="2",
    children=(_BASE_SECTION3, _BASE_SECTION4),
)
_BASE = IRStatute(
    statute_id="falsifier/1",
    title="Falsifier act",
    body=IRNode(kind=IRNodeKind.BODY, children=(_BASE_CHAPTER,)),
)
_NEW_CHAPTER = IRNode(
    kind=IRNodeKind.CHAPTER,
    label="2",
    children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="new s5 text"),),
)
_SOURCE = OperationSource(
    statute_id="2026/1",
    raw_text="synthetic amendment",
    effective="2026-01-01",
    enacted="2025-12-01",
)


def _overlap_timelines(parent_ownership: str) -> dict[LegalAddress, ProvisionTimeline]:
    base_seed = _version(content=_BASE_CHAPTER, effective="0000-00-00")
    return {
        _addr(("chapter", "2")): ProvisionTimeline(
            address=_addr(("chapter", "2")),
            versions=(
                base_seed,
                _version(
                    content=_NEW_CHAPTER,
                    effective="2026-01-01",
                    source=_SOURCE,
                    sequence=7,
                    ownership=parent_ownership,
                ),
            ),
        ),
        _addr(("chapter", "2"), ("section", "3")): ProvisionTimeline(
            address=_addr(("chapter", "2"), ("section", "3")),
            versions=(_version(content=_BASE_SECTION3, effective="0000-00-00"),),
        ),
        _addr(("chapter", "2"), ("section", "4")): ProvisionTimeline(
            address=_addr(("chapter", "2"), ("section", "4")),
            versions=(_version(content=_BASE_SECTION4, effective="0000-00-00"),),
        ),
    }


def _raw_population_for_overlap(parent_ownership: str) -> selection._RawQueryPopulation:
    """The same subject as the raw observation would see over the map."""

    request = selection.TimelineRawQueryRequest(
        query=TimelineInfluenceQuery(
            affected_work_id="falsifier/1",
            instant="2026-06-01",
            query_type=TimelineInfluenceQueryType.GOVERNING,
            requested_path=None,
        ),
        territory=None,
        expires_as_of="",
        compiler_branch=DEFAULT_ENACTED_CONTEXT,
        normalization_policy_id=None,
    )
    loci: list[selection._RawQueryLocus] = []
    for address, timeline_rows in sorted(
        _overlap_timelines(parent_ownership).items(),
        key=lambda item: canonical_json_bytes(selection._raw_address(item[0])),
    ):
        candidates = tuple(
            selection._RawQueryCandidate(
                output_occurrence_id=_root(
                    f"{address.path}/{coordinate}/{version.effective}/{version.snapshot_ownership}"
                ),
                version=version,
                state_key=canonical_json_bytes(
                    {
                        "content": (
                            None
                            if version.content is None
                            else version.content.to_jsonable_dict()
                        ),
                        "metadata": selection._raw_candidate_metadata(version),
                    }
                ),
                output_role=(
                    "base_structural_seed" if version.source is None else "operation_primary"
                ),
                enrichment_chain_root=None,
            )
            for coordinate, version in enumerate(timeline_rows.versions)
        )
        loci.append(selection._RawQueryLocus(address=address, candidates=candidates))
    return selection._RawQueryPopulation(
        request=request,
        input_root=_root("input"),
        output_root=_root("output"),
        serving_root=_root("serving"),
        metadata_root=_root("metadata"),
        loci=tuple(loci),
        producer_terminals=(
            selection.TimelineRawProducerTerminal(
                producer_root=_root("producer"),
                terminal_root=_root("terminal"),
                output_count=0,
            ),
        ),
        influences=TimelineRequiredEffectInfluenceAccount(
            affected_work_id="falsifier/1",
            influences=(),
        ),
        normalization_labels=(),
        label_norm=None,
        transformation_count=0,
    )


@pytest.mark.parametrize(
    ("parent_ownership", "expected_sections"),
    [
        ("complete_subtree", ("5",)),
        ("unresolved", ("3", "4", "5")),
    ],
)
def test_base_seeded_descendant_overlaps_complete_parent_disjoint_writes(
    parent_ownership: str,
    expected_sections: tuple[str, ...],
) -> None:
    """Disjoint base-seeded descendants overlay a selected complete parent.

    Both ``snapshot_ownership`` values are admitted by the raw-query first
    family (``_raw_candidate_unsupported`` rejects only values outside
    ``{complete_subtree, unresolved}``).  The checked per-locus outcomes are
    identical across the two variants — CONTENT at the parent and CONTENT at
    each base-seeded descendant — while the served tree differs.  The
    mask/overlay decision therefore lives in the legacy materializer's
    ownership/content heuristic, not in any checked snapshot relation.
    """
    result = timeline.materialize_pit_ex(
        _overlap_timelines(parent_ownership),
        "2026-06-01",
        base=_BASE,
    )
    assert result.materialization_status == "materialized"
    chapter = result.statute.body.children[0]
    assert tuple(child.label for child in chapter.children) == expected_sections

    observation = selection._propose_timeline_raw_query(
        _raw_population_for_overlap(parent_ownership)
    )
    assert all(
        locus.outcome is selection.RawQueryLocusOutcome.CONTENT
        for locus in observation.loci
    )
    assert not observation.unsupported_reasons


def test_same_checked_locus_decisions_produce_different_served_trees() -> None:
    """Identical checked outcomes, different trees: the relation is missing."""

    outcomes = []
    texts = []
    for ownership in ("complete_subtree", "unresolved"):
        observation = selection._propose_timeline_raw_query(
            _raw_population_for_overlap(ownership)
        )
        outcomes.append(
            tuple(locus.outcome for locus in observation.loci)
        )
        statute = timeline.materialize_pit_ex(
            _overlap_timelines(ownership),
            "2026-06-01",
            base=_BASE,
        ).statute
        texts.append(irnode_to_text(statute.body))
    assert outcomes[0] == outcomes[1]
    assert "base s3 sub1 text" not in texts[0]
    assert "base s3 sub1 text" in texts[1]


# --- F2: a rejected checked observation does not gate the served tree ---


def test_rejected_checked_observation_does_not_gate_served_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The verified-parent consumer materializes identically under rejection.

    ``materialize_verified_parent_pit_ex`` attaches the rejected observation
    as evidence and still calls the legacy materializer.  A served tree that
    is byte-identical with and without a passing check proves the observation
    is not the deciding owner of that tree.
    """
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    products = run.replay_result.products
    observation = products.materialized_timeline_population
    assert type(observation) is selection.TimelineRawQueryObservation
    control_body = canonical_json_bytes(products.materialized_state.ir.to_jsonable_dict())

    with monkeypatch.context() as forged:
        forged.setattr(
            selection,
            "_check_timeline_raw_query",
            lambda *args: ("forged_disagreement",),
        )
        forged_run, *_ = _honest_ordinary_run(forged, mode="legal_pit")
    forged_products = forged_run.replay_result.products
    assert type(forged_products.materialized_timeline_population) is (
        selection.TimelineRawQueryRejection
    )
    assert (
        canonical_json_bytes(forged_products.materialized_state.ir.to_jsonable_dict())
        == control_body
    )


def test_disabled_observation_checker_and_disabled_materializer_disagree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Consumer controls: the legacy materializer still decides the tree.

    With the independent checker disabled the same tree is served; with the
    legacy per-address materializer disabled the consumer cannot produce one.
    """
    _permit_synthetic_parent_query_setup(monkeypatch)
    with monkeypatch.context() as disabled:
        disabled.setattr(selection, "_check_timeline_raw_query", lambda *args: ())
        run, *_ = _honest_ordinary_run(disabled, mode="legal_pit")
    assert type(run.replay_result.products.materialized_timeline_population) is (
        selection.TimelineRawQueryObservation
    )

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("verified-parent consumer required the legacy materializer")

    with monkeypatch.context() as disabled:
        disabled.setattr(timeline, "_materialize_pit_ex_captured", forbidden)
        with pytest.raises(pytest.fail.Exception, match="legacy materializer"):
            _honest_ordinary_run(disabled, mode="legal_pit")


# --- F3: FI post-PIT reconstruction is a live post-observation mutation seam ---


def test_post_pit_reconstruction_runs_after_checked_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FI reconstruction helpers execute after the observation is sealed.

    The helpers are invoked on the materialized statute after the checked
    raw observation exists.  A marker node injected at that seam reaches the
    served tree while both the checked observation and the Core PIT output
    are unchanged — the served tree is not bounded by the checked subject.
    """
    from lawvm.finland import replay_products

    _permit_synthetic_parent_query_setup(monkeypatch)
    query_done: list[bool] = []
    post_observation_calls: list[str] = []
    real_query = timeline.materialize_verified_parent_pit_ex

    def count_query(func: Callable[_P, _R]) -> Callable[_P, _R]:
        def counted(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            result = func(*args, **kwargs)
            query_done.append(True)
            return result

        return counted

    helper_names = (
        "_reconcile_materialized_fold_hcontainer_sections",
        "_resort_children",
        "_canonicalize_section_shell_order",
        "_strip_standalone_subsection_item_prefixes_ir",
        "_strip_redundant_paragraph_label_prefixes_ir",
    )
    monkeypatch.setattr(
        timeline, "materialize_verified_parent_pit_ex", count_query(real_query)
    )
    for name in helper_names:
        helper = getattr(replay_products, name)

        def counted(*a: object, helper_fn=helper, helper_name=name, **kw: object):
            if query_done:
                post_observation_calls.append(helper_name)
            return helper_fn(*a, **kw)

        monkeypatch.setattr(replay_products, name, counted)

    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert query_done == [True]
    assert post_observation_calls == [
        "_strip_standalone_subsection_item_prefixes_ir",
        "_strip_redundant_paragraph_label_prefixes_ir",
        "_reconcile_materialized_fold_hcontainer_sections",
        "_resort_children",
        "_canonicalize_section_shell_order",
    ]


def test_post_pit_reconstruction_can_mutate_served_tree_beyond_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-PIT mutation reaches the served tree unchecked.

    Injecting one marked node at ``_reconcile_materialized_fold_hcontainer_sections``
    lands it in ``products.materialized_state`` while the checked observation
    and the Core PIT statute are unchanged: post-observation reconstruction
    still influences the final tree.
    """
    from lawvm.finland import replay_products

    _permit_synthetic_parent_query_setup(monkeypatch)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    products = run.replay_result.products
    control_observation = products.materialized_timeline_population
    assert type(control_observation) is selection.TimelineRawQueryObservation
    control_pit = products.materialization_stage.value
    control_served = canonical_json_bytes(
        products.materialized_state.ir.to_jsonable_dict()
    )

    marker = IRNode(
        kind=IRNodeKind.SECTION,
        label="999",
        text="post-PIT injected marker",
        attrs={"lawvm_test_marker": "1"},
    )
    real_reconcile = replay_products._reconcile_materialized_fold_hcontainer_sections

    def injecting_reconcile(materialized: IRNode, replay_fold: IRNode) -> IRNode:
        result = real_reconcile(materialized, replay_fold)
        return IRNode(
            kind=result.kind,
            label=result.label,
            text=result.text,
            attrs=dict(result.attrs),
            children=(*result.children, marker),
        )

    with monkeypatch.context() as forged:
        forged.setattr(
            replay_products,
            "_reconcile_materialized_fold_hcontainer_sections",
            injecting_reconcile,
        )
        forged_run, *_ = _honest_ordinary_run(forged, mode="legal_pit")
    forged_products = forged_run.replay_result.products
    assert type(forged_products.materialized_timeline_population) is (
        selection.TimelineRawQueryObservation
    )
    assert (
        forged_products.materialized_timeline_population.observation_root
        == control_observation.observation_root
    )
    assert forged_products.materialization_stage.value == control_pit
    assert (
        canonical_json_bytes(
            forged_products.materialized_state.ir.to_jsonable_dict()
        )
        != control_served
    )
    assert "post-PIT injected marker" in irnode_to_text(
        forged_products.materialized_state.ir
    )


# --- F4: the checked observation is honestly missing the value premises ---


def test_checked_observation_declares_missing_complete_state_premises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The observation's own account cannot supply the value proposition.

    The required complete-value inputs — a separately checked base origin,
    committed legal topology, negative occupancy, and snapshot composition —
    are declared missing on the served observation.  The locus denominator is
    the raw timeline-map addresses; no explicit snapshot-relation rows exist.
    """
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    observation = run.replay_result.products.materialized_timeline_population
    assert type(observation) is selection.TimelineRawQueryObservation
    assert observation.missing_complete_state_premises() == (
        "checked_base_origin",
        "legal_topology",
        "negative_occupancy",
        "snapshot_composition",
    )
    assert observation.authorizes_mutation is False
    assert observation.qualifies_legal_state is False
    # Every locus is a timeline-map address.  There is no separate base-root
    # locus row, and no relation rows between ancestor/descendant loci.
    for locus in observation.loci:
        assert type(locus) is selection.TimelineRawLocusDecision
        assert type(locus.address) is LegalAddress
