"""Work budget of one raw timeline workspace computation, landing to finish.

The observation is how many times the finish path recomputes a version's
intrinsic projection, its content hash, and a row root for a fixed
population. Counting uses ``sys.setprofile`` on the exact code objects:
callers bind these functions as default arguments, so a module-attribute
patch would not see the calls the production path makes.

The same file proves the workspace version memo is confined to the workspace
computation: it is absent after finish, inside the independent verifier and
at the finish-bundle receiving cuts, and inert when a caller injects its own
projection, hash or content-hash callable.
"""

from collections import Counter
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
import sys
from types import CodeType, FrameType

import pytest

from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    BaseVersionProducer,
    OperationVersionProducer,
    TemporalEventVersionProducer,
    TimelineDeclaredProducerPopulation,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    TimelineMapWorkspaceFinishBundle,
    _VERSION_ROOT_SCOPE,
    _compute_row_root,
    _decode_timeline_canonical_preimage,
    _decoded_timeline_root_preimage,
    _intrinsic_final_version_projection,
    _provision_version_root,
    _validate_final_version_carrier,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
    verify_timeline_frozen_output,
)

_INPUT = "sha256:" + ("11" * 32)
_BASE_COUNT = 6
_DESCENDANT_COUNT = 2


def _root(index: int) -> str:
    return "sha256:" + (f"{index:02x}" * 32)


def _version(text: str, *, expires: str = "") -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective="1990-01-01",
        enacted="1990-01-01",
        expires=expires,
        content=content,
        content_hash=irnode_content_hash(content),
    )


def _address(index: int) -> LegalAddress:
    return LegalAddress(path=(("section", str(index)),))


def _base(index: int) -> BaseVersionProducer:
    return BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=_INPUT,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=index,
        ),
        base_occurrence_root=_root(index + 1),
        terminal_receipt_root=_root(index + 1),
        seed_kind="structural",
    )


_OPERATION = OperationVersionProducer(
    input_occurrence_ref=TimelineInputOccurrenceRef(
        input_account_root=_INPUT,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        occurrence_coordinate=_BASE_COUNT,
    ),
    operation_occurrence_root=_root(80),
    execution_terminal_receipt_root=_root(80),
    candidate_occurrence_root=_root(80),
)
_EVENT = TemporalEventVersionProducer(
    event_occurrence_ref=TimelineInputOccurrenceRef(
        input_account_root=_INPUT,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    ),
    event_occurrence_root=_root(90),
)


class _Population:
    """The fixed fixture population, built before any counting starts."""

    def __init__(self) -> None:
        self.bases = tuple(_base(index) for index in range(_BASE_COUNT))
        self.base_versions = tuple(
            _version(f"base {index}") for index in range(_BASE_COUNT)
        )
        self.primary = _version("operation primary")
        self.descendants = tuple(
            _version(f"descendant {index}") for index in range(_DESCENDANT_COUNT)
        )
        self.enriched = _version("base 0", expires="2000-01-01")

    @property
    def distinct_versions(self) -> int:
        return len(self.base_versions) + 1 + len(self.descendants) + 1

    @property
    def rows(self) -> int:
        return len(self.base_versions) + 1 + len(self.descendants)


def _build(population: _Population) -> TimelineMapWorkspace:
    workspace = TimelineMapWorkspace(input_account_root=_INPUT)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=population.bases,
            operation=(_OPERATION,),
            temporal_event=(_EVENT,),
            migration=(),
            committed_contribution=(),
        )
    )
    return workspace


def _write(workspace: TimelineMapWorkspace, population: _Population) -> None:
    for index, (producer, version) in enumerate(
        zip(population.bases, population.base_versions, strict=True)
    ):
        workspace.seed_base_structural_version(
            address=_address(index),
            version=version,
            producer=producer,
        )
    root = _OPERATION.operation_occurrence_root
    landing = {
        "occurrence_coordinate": _BASE_COUNT,
        "candidate_occurrence_root": root,
        "operation_occurrence_root": root,
        "execution_terminal_receipt_root": root,
    }
    workspace.land_operation_primary(
        address=_address(100),
        version=population.primary,
        **landing,
    )
    for index, version in enumerate(population.descendants):
        workspace.land_payload_descendant(
            address=_address(101 + index),
            version=version,
            **landing,
        )
    workspace.enrich_landed_version(
        address=_address(0),
        occurrence_handle=0,
        before_version=population.base_versions[0],
        after_version=population.enriched,
        temporal_event_producer=_EVENT,
        creator_producer_root=population.bases[0].producer_root,
    )


@contextmanager
def _counting(codes: dict[str, CodeType]) -> Generator[Counter[str]]:
    by_code = {code: name for name, code in codes.items()}
    counts: Counter[str] = Counter()

    def profile(frame: FrameType, event: str, _arg: object) -> None:
        if event == "call":
            name = by_code.get(frame.f_code)
            if name is not None:
                counts[name] += 1

    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        yield counts
    finally:
        sys.setprofile(previous)


_CODES = {
    "projection": _intrinsic_final_version_projection.__code__,
    "content_hash": irnode_content_hash.__code__,
    "row_root": _compute_row_root.__code__,
}


def test_workspace_computation_projects_hashes_and_roots_each_value_once() -> None:
    population = _Population()
    workspace = _build(population)
    with _counting(_CODES) as counts:
        _write(workspace, population)
        bundle = workspace.finish()
    rows = population.rows
    assert bundle.produced_version_population.row_count == rows
    # One content-hash check per distinct version object.
    assert counts["content_hash"] == population.distinct_versions
    # One stored root per draft (the enrichment adds a successor draft) and
    # one independent recomputation by each finished row carrier.
    assert counts["row_root"] == rows + 1 + rows
    # Version roots: one per distinct landed version, plus one per detached
    # serving copy frozen at finish. Row roots project their final value once
    # per root computed above. The serving map and the produced-output
    # primitive project each map version and each row's two versions.
    # (The predecessor path projected 293 times for this population.)
    drafts = rows + 1
    assert counts["projection"] <= (
        population.distinct_versions + rows + (drafts + rows) + 3 * rows
    )


def test_version_memo_is_confined_to_the_workspace_computation() -> None:
    population = _Population()
    workspace = _build(population)
    assert _VERSION_ROOT_SCOPE.get() is None
    seen: list[object] = []

    def observe_totality(**_values: object) -> None:
        seen.append(_VERSION_ROOT_SCOPE.get())

    _write(workspace, population)
    assert _VERSION_ROOT_SCOPE.get() is None
    bundle = workspace.finish(_require_totality=observe_totality)
    assert seen and seen[0] is not None
    assert _VERSION_ROOT_SCOPE.get() is None
    assert workspace._version_roots is None

    receiving: list[object] = []

    def observe_receiving(_bundle: TimelineMapWorkspaceFinishBundle) -> None:
        receiving.append(_VERSION_ROOT_SCOPE.get())

    # A receiving cut called from inside a writer still runs unmemoized.
    memo = seen[0]
    token = _VERSION_ROOT_SCOPE.set(memo)  # ty: ignore[invalid-argument-type]
    try:
        bundle.require_frozen_consistency(_require_consistency=observe_receiving)
        bundle.require_frozen_population_consistency(
            _require_consistency=observe_receiving
        )
    finally:
        _VERSION_ROOT_SCOPE.reset(token)
    assert receiving == [None, None]
    bundle.require_frozen_consistency()
    bundle.require_frozen_population_consistency()


def test_verifier_and_receiving_cuts_run_outside_the_memo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production compile verifies and receives with no memo installed."""

    import lawvm.core.timeline as timeline_module
    from lawvm.core.ir import IRStatute

    observed: list[object] = []
    real_verify = timeline_module.verify_timeline_frozen_output

    def observing_verify(product: object) -> object:
        observed.append(_VERSION_ROOT_SCOPE.get())
        return real_verify(product)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(
        timeline_module, "verify_timeline_frozen_output", observing_verify
    )
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="body")
    base = IRStatute(
        statute_id="test/work-counts",
        title="Work counts",
        body=IRNode(kind=IRNodeKind.BODY, children=(content,)),
    )
    result = timeline_module.compile_timelines_ex(base, [], base_date="1990-01-01")
    assert observed == [None]
    assert result.timelines
    product = result.frozen_output_product
    assert product is not None
    agreement = verify_timeline_frozen_output(product)
    assert type(agreement) is TimelineOutputVerificationAgreement


def test_memo_is_inert_for_injected_callables() -> None:
    population = _Population()
    workspace = _build(population)
    _write(workspace, population)
    version = population.base_versions[1]
    calls: list[str] = []

    def counting_hash(value: object) -> str:
        calls.append("hash")
        return timeline_identity_hash(value)

    def counting_projection(value: ProvisionVersion) -> object:
        calls.append("projection")
        return _intrinsic_final_version_projection(value)

    def lying_content_hash(_node: IRNode | None) -> str:
        calls.append("content")
        return "00" * 32

    memo = workspace._version_roots
    assert memo is not None
    token = _VERSION_ROOT_SCOPE.set(memo)
    try:
        expected = _provision_version_root(version)
        assert memo.roots[id(version)] == (version, expected)
        for _ in range(2):
            assert _provision_version_root(version, _identity_hash=counting_hash) == expected
            assert (
                _provision_version_root(
                    version,
                    _project_version=counting_projection,
                )
                == expected
            )
        assert calls == ["hash", "projection", "hash", "projection"]
        assert memo.validated.get(id(version)) is version
        with pytest.raises(ValueError, match="content_hash does not match"):
            _validate_final_version_carrier(version, _content_hash=lying_content_hash)
        assert calls[-1] == "content"
    finally:
        _VERSION_ROOT_SCOPE.reset(token)


def test_a_lying_content_hash_fails_at_its_first_landing_inside_the_memo() -> None:
    population = _Population()
    workspace = _build(population)
    lied = replace(population.base_versions[0], content_hash="ab" * 32)
    with pytest.raises(ValueError, match="content_hash does not match"):
        workspace.seed_base_structural_version(
            address=_address(0),
            version=lied,
            producer=population.bases[0],
        )
    memo = workspace._version_roots
    assert memo is not None
    assert id(lied) not in memo.validated
    assert not workspace.read_timelines()


def test_verifier_decodes_each_preimage_once_and_agrees_on_roots() -> None:
    """The checker decodes four preimages, not each section a second time."""

    from lawvm.core import timeline_output_verification as checker

    population = _Population()
    workspace = _build(population)
    _write(workspace, population)
    product = workspace.finish().frozen_product
    with _counting({"decode": checker._decode.__code__}) as counts:
        agreement = verify_timeline_frozen_output(product)
    assert type(agreement) is TimelineOutputVerificationAgreement
    # Serving map, value map, occurrence mapping, output account.
    assert counts["decode"] == 4
    inventory = product.root_inventory
    for entry, agreed in (
        (inventory.value_map, agreement.value_map_root),
        (inventory.occurrence_mapping, agreement.occurrence_mapping_root),
        (inventory.output_account, agreement.output_account_root),
    ):
        decoded = _decode_timeline_canonical_preimage(entry.canonical_preimage)
        # The plain identity hash of the decoded value, not the byte digest.
        assert agreed == timeline_identity_hash(decoded) == entry.baseline_root


def test_producer_root_from_preimage_bytes_equals_the_identity_hash() -> None:
    population = _Population()
    workspace = _build(population)
    _write(workspace, population)
    inventory = workspace.finish().frozen_product.root_inventory
    for entry in (
        inventory.value_map,
        inventory.occurrence_mapping,
        inventory.output_account,
    ):
        decoded, root = _decoded_timeline_root_preimage(
            preimage=entry.canonical_preimage,
            schema=entry.schema,
            profile=entry.profile,
        )
        assert root == timeline_identity_hash(decoded) == entry.baseline_root


def test_bundle_receiving_cut_recomputes_a_product_its_constructor_trusted() -> None:
    """Construction trusts an exact product; the receiving cut does not."""

    population = _Population()
    workspace = _build(population)
    _write(workspace, population)
    bundle = workspace.finish()
    entry = bundle.frozen_product.root_inventory.value_map
    object.__setattr__(entry, "baseline_root", _root(77))
    rebuilt = replace(bundle)
    assert rebuilt.frozen_product is bundle.frozen_product
    with pytest.raises(ValueError, match="baseline does not recompute"):
        rebuilt.require_frozen_consistency()
    disagreement = verify_timeline_frozen_output(rebuilt.frozen_product)
    assert type(disagreement) is not TimelineOutputVerificationAgreement


def test_checker_canonical_order_does_not_merge_scalar_species() -> None:
    """``True == 1`` must not let byte-unsorted rows pass as sorted."""

    from lawvm.core import timeline_output_verification as checker

    checker._require_sorted([{"a": 1}, {"a": True}], path="rows")
    with pytest.raises(ValueError, match="canonical byte order"):
        checker._require_sorted([{"a": True}, {"a": 1}], path="rows")
