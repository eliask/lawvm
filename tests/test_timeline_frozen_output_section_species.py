"""Frozen output relations compare decoded values by exact scalar species.

Python ``==`` merges scalar species: ``True == 1`` and ``False == 0``, also
inside lists and mappings.  A product relation checked that way accepts a
committed value of the wrong species (notes/LAWVM_TIMELINE_OUTPUT_CONTRACT.md
keeps integer versus boolean distinct).  Two owners check the frozen product:

- the producer constructor validates detachment, the frozen sections against
  the account preimage, and the serving/value-map/occurrence-mapping joins;
- the independent checker reconstructs every relation and count it claims
  (contract section 5), including coverage.

Witnesses:

- ``coverage.declared_partition_counts.<kind>`` forged to ``True``/``False``
  consistently in the account and its section, with the account root resealed.
  The checker compared it to derived counts with ``!=`` and agreed.  The
  producer does not own coverage; the production finish route runs the checker
  on every raw compile, so the forged product is refused there.
- one frozen section that differs from the account only by species;
- a value-map or occurrence-mapping address ordinal re-typed against the
  serving address, with every root resealed (producer joins);
- a ``bytearray`` section, which equals ``bytes`` under ``==``.

The leaf-flip sweep re-types every bool and every 0/1 integer leaf in every
preimage a product carries, for every supported account profile, and requires
both owners to refuse within their contracts.
"""

import dataclasses
import hashlib
import json
import operator
import re
from collections.abc import Callable, Iterator
from dataclasses import fields
from typing import Any

import pytest

import lawvm.core.timeline_output_verification as checker_module
import tests.test_compile_timelines_ex_checked_history as checked_history_tests
from lawvm.core.ir import LegalAddress
from lawvm.core.timeline import TimelineOutputVerificationRefusal, compile_timelines_ex
from lawvm.core.timeline_occurrence import (
    TimelineFrozenOutputAccount,
    TimelineFrozenOutputProduct,
    TimelineMapWorkspace,
    TimelineOutputRootInventory,
    TimelineOutputRootInventoryEntry,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    TimelineOutputVerificationDisagreementCode,
    verify_timeline_frozen_output,
)
from tests.test_compile_timelines_ex_checked_history import (
    _AFFECTED,
    _AFFECTING,
    _account,
    _benign,
    _compile_checked_waves,
    _frozen_product,
    _product_with_zero_wave_influence_profile,
    _source_compilation_negative_account,
    _statute,
    _unchanged_checked_wave,
    _unresolved,
    _zero_wave_fixture,
)
from tests.test_timeline_frozen_output_product import (
    _finish_with_accepted_standalone_event,
    _finish_with_selected_standalone_event,
)
from tests.test_timeline_output_verification import (
    _canonical_bytes,
    _finish_chronological_reseal,
    _finish_one,
    _mutated_account_product,
    _raw_carrier,
    _root,
)


_SECTIONS = (
    "declared_population",
    "production_joins",
    "produced_outputs",
    "transformations",
    "writer_coordinate_receipts",
    "reconciliation_receipts",
    "standalone_planning_inputs",
    "standalone_event_terminals",
    "residual_commitments",
    "coverage",
)
_EXPECTATIONS = (
    "checked_history_input_expectation",
    "checked_history_composition_expectation",
    "ordinary_history_composition_expectation",
)
_PARTITIONS = ("base", "operation", "temporal_event", "migration", "committed_contribution")
_SECTION_MISMATCH = "frozen account section does not match its root preimage"


# --- product surgery -------------------------------------------------------


def _account_fields(product: TimelineFrozenOutputProduct) -> dict[str, Any]:
    account = product.output_account
    return {f.name: getattr(account, f.name) for f in fields(TimelineFrozenOutputAccount)}


def _product_fields(
    product: TimelineFrozenOutputProduct,
    account: TimelineFrozenOutputAccount,
) -> dict[str, Any]:
    return {
        "serving_value_map_projection": product.serving_value_map_projection,
        "placement_relation_projection": product.placement_relation_projection,
        "output_account": account,
        "root_inventory": product.root_inventory,
    }


def _section_species_tampered_account(
    product: TimelineFrozenOutputProduct,
    *,
    section: str,
    path: tuple[str | int, ...],
    species_value: Any,
) -> tuple[TimelineFrozenOutputAccount, bytes, bytes]:
    """Return the public account with only one section re-typed at ``path``.

    The account preimage, both roots, and every other section are untouched, so
    the account root still commits the exact-int value.
    """

    original_bytes = getattr(product.output_account, section)
    decoded = json.loads(original_bytes)
    holder = decoded
    for step in path[:-1]:
        holder = holder[step]
    assert holder[path[-1]] == species_value  # Python equality: same value ...
    assert type(holder[path[-1]]) is not type(species_value)  # ... other species
    holder[path[-1]] = species_value
    tampered_bytes = _canonical_bytes(decoded)
    assert tampered_bytes != original_bytes
    carried = _account_fields(product)
    carried[section] = tampered_bytes
    return TimelineFrozenOutputAccount(**carried), original_bytes, tampered_bytes


def _resealed_product(
    product: TimelineFrozenOutputProduct,
    *,
    serving: Any = None,
    value_map: Any = None,
    occurrence_mapping: Any = None,
    account: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Public carriers for replaced primitives, with every top-level root resealed.

    The producer recomputes the three inventory roots and the account's copies
    of the value-map and occurrence-mapping roots, so a tamperer recomputes
    exactly those.  The result is constructor keyword arguments.
    """

    inventory = product.root_inventory
    account_value = json.loads(product.output_account.canonical_preimage) if account is None else account
    value_value = json.loads(inventory.value_map.canonical_preimage) if value_map is None else value_map
    occurrence_value = (
        json.loads(inventory.occurrence_mapping.canonical_preimage)
        if occurrence_mapping is None
        else occurrence_mapping
    )
    account_value["value_map_root"] = _root(value_value)
    account_value["occurrence_mapping_root"] = _root(occurrence_value)

    def entry(old: TimelineOutputRootInventoryEntry, value: Any) -> TimelineOutputRootInventoryEntry:
        return TimelineOutputRootInventoryEntry(
            domain=old.domain,
            schema=old.schema,
            profile=old.profile,
            canonical_preimage=_canonical_bytes(value),
            baseline_root=_root(value),
        )

    carried = _account_fields(product)
    carried.update({name: _canonical_bytes(account_value[name]) for name in _SECTIONS})
    carried["canonical_preimage"] = _canonical_bytes(account_value)
    occurrence_bytes = _canonical_bytes(occurrence_value)
    return {
        "serving_value_map_projection": (
            product.serving_value_map_projection if serving is None else _canonical_bytes(serving)
        ),
        "placement_relation_projection": occurrence_bytes,
        "output_account": TimelineFrozenOutputAccount(**carried),
        "root_inventory": TimelineOutputRootInventory(
            value_map=entry(inventory.value_map, value_value),
            occurrence_mapping=entry(inventory.occurrence_mapping, occurrence_value),
            output_account=entry(inventory.output_account, account_value),
        ),
    }


def _consistent_coverage_forge(
    product: TimelineFrozenOutputProduct,
    partition: str,
) -> TimelineFrozenOutputProduct:
    """Re-type one partition count in the account and its section, then reseal."""

    def mutate(account: dict[str, Any]) -> None:
        counts = account["coverage"]["declared_partition_counts"]
        assert type(counts[partition]) is int and counts[partition] in (0, 1)
        counts[partition] = bool(counts[partition])

    return _mutated_account_product(product, mutate=mutate)


# --- exact section species --------------------------------------------------


_SPECIES_CASES = pytest.mark.parametrize(
    ("section", "path", "species_value"),
    [
        ("coverage", ("declared_partition_counts", "operation"), True),
        ("coverage", ("declared_partition_counts", "base"), False),
        (
            "declared_population",
            ("partitions", "operation", 0, "input_occurrence", "occurrence_coordinate"),
            False,
        ),
    ],
    ids=["operation_1_as_true", "base_0_as_false", "list_element_leaf_0_as_false"],
)


def test_untampered_product_is_accepted_by_producer_and_checker() -> None:
    product = _finish_one()

    rebuilt = TimelineFrozenOutputProduct(**_product_fields(product, product.output_account))

    assert type(verify_timeline_frozen_output(rebuilt)) is TimelineOutputVerificationAgreement


@_SPECIES_CASES
def test_species_tamper_leaves_account_root_and_all_other_bytes_unchanged(
    section: str,
    path: tuple[str | int, ...],
    species_value: Any,
) -> None:
    product = _finish_one()

    account, original, tampered = _section_species_tampered_account(
        product, section=section, path=path, species_value=species_value
    )

    assert json.loads(original) == json.loads(tampered)  # Python equality merges them
    assert account.canonical_preimage == product.output_account.canonical_preimage
    assert account.canonical_preimage == product.root_inventory.output_account.canonical_preimage
    assert getattr(account, section) == tampered != getattr(product.output_account, section)


@_SPECIES_CASES
def test_producer_refuses_section_that_differs_from_account_only_by_species(
    section: str,
    path: tuple[str | int, ...],
    species_value: Any,
) -> None:
    product = _finish_one()
    account, _original, _tampered = _section_species_tampered_account(
        product, section=section, path=path, species_value=species_value
    )

    with pytest.raises(ValueError, match=_SECTION_MISMATCH):
        TimelineFrozenOutputProduct(**_product_fields(product, account))


@_SPECIES_CASES
def test_checker_refuses_section_that_differs_from_account_only_by_species(
    section: str,
    path: tuple[str | int, ...],
    species_value: Any,
) -> None:
    product = _finish_one()
    account, _original, _tampered = _section_species_tampered_account(
        product, section=section, path=path, species_value=species_value
    )
    tampered_product = _raw_carrier(TimelineFrozenOutputProduct, **_product_fields(product, account))

    result = verify_timeline_frozen_output(tampered_product)

    assert type(result) is TimelineOutputVerificationDisagreement
    assert result.code is TimelineOutputVerificationDisagreementCode.FROZEN_SECTION
    assert result.path == f"output_account.{section}"


def test_finish_bundle_frozen_consistency_refuses_a_species_tampered_section() -> None:
    bundle = _finish_with_accepted_standalone_event((0, 1))
    product = bundle.frozen_product
    account, _original, _tampered = _section_species_tampered_account(
        product,
        section="coverage",
        path=("declared_partition_counts", "temporal_event"),
        species_value=True,
    )
    object.__setattr__(
        bundle,
        "frozen_product",
        _raw_carrier(TimelineFrozenOutputProduct, **_product_fields(product, account)),
    )

    with pytest.raises(ValueError, match=_SECTION_MISMATCH):
        bundle.require_frozen_consistency()


def test_producer_refuses_a_bytearray_section() -> None:
    product = _finish_one()
    carried = _account_fields(product)
    carried["coverage"] = bytearray(carried["coverage"])
    account = _raw_carrier(TimelineFrozenOutputAccount, **carried)

    with pytest.raises(ValueError, match=_SECTION_MISMATCH):
        TimelineFrozenOutputProduct(**_product_fields(product, account))


# --- coverage counts ---------------------------------------------------------


@pytest.mark.parametrize("partition", _PARTITIONS)
def test_checker_refuses_consistently_forged_boolean_partition_count(partition: str) -> None:
    product = _consistent_coverage_forge(_finish_one(), partition)

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationDisagreement
    assert result.code is TimelineOutputVerificationDisagreementCode.COVERAGE
    assert result.path == "account.coverage.declared_partition_counts"


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Out of the producer's scope: it validates detachment, sections against the "
        "account, and the serving/value-map/occurrence-mapping joins.  Reconstructing "
        "coverage belongs to the independent checker (contract section 5), which the "
        "finish route runs on every raw compile before serving the product."
    ),
)
def test_producer_refuses_consistently_forged_boolean_partition_count() -> None:
    forged = _consistent_coverage_forge(_finish_one(), "operation")
    account = json.loads(forged.output_account.canonical_preimage)

    with pytest.raises((ValueError, TypeError)):
        TimelineFrozenOutputProduct(**_resealed_product(forged, account=account))


def test_compile_refuses_a_finished_product_with_a_boolean_partition_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production finish route serves no product the checker refuses."""

    from lawvm.core.timeline_occurrence import _freeze_timeline_output_product

    original_finish = TimelineMapWorkspace.finish
    forged: list[TimelineFrozenOutputProduct] = []

    def forging_finish(self: TimelineMapWorkspace, *args: Any, **kwargs: Any) -> Any:
        def freeze(**freeze_kwargs: Any) -> TimelineFrozenOutputProduct:
            honest = _freeze_timeline_output_product(**freeze_kwargs)
            counts = json.loads(honest.output_account.coverage)["declared_partition_counts"]
            partition = next(name for name in _PARTITIONS if counts[name] in (0, 1))
            raw = _consistent_coverage_forge(honest, partition)
            product = TimelineFrozenOutputProduct(
                **_resealed_product(raw, account=json.loads(raw.output_account.canonical_preimage))
            )
            forged.append(product)
            return product

        return original_finish(self, *args, _freeze_product=freeze, **kwargs)

    monkeypatch.setattr(TimelineMapWorkspace, "finish", forging_finish)

    with pytest.raises(TimelineOutputVerificationRefusal) as refusal:
        compile_timelines_ex(_statute(statute_id=_AFFECTED), [])

    assert len(forged) == 1
    assert refusal.value.disagreement.code is TimelineOutputVerificationDisagreementCode.COVERAGE
    assert refusal.value.disagreement.path == "account.coverage.declared_partition_counts"


# --- producer joins ------------------------------------------------------------


def _ordinal_product() -> TimelineFrozenOutputProduct:
    return _finish_one(address=LegalAddress(path=(("chapter", "1"), ("section", "1")), ordinals=((1, 1),)))


def test_producer_refuses_value_map_address_ordinal_of_another_species() -> None:
    product = _ordinal_product()
    value_map = json.loads(product.root_inventory.value_map.canonical_preimage)
    assert value_map["timelines"][0]["address"]["ordinals"] == [[1, 1]]
    value_map["timelines"][0]["address"]["ordinals"] = [[True, 1]]

    with pytest.raises(ValueError, match="serving values do not join the value-map commitment preimage"):
        TimelineFrozenOutputProduct(**_resealed_product(product, value_map=value_map))


def test_producer_refuses_occurrence_address_ordinal_of_another_species() -> None:
    product = _ordinal_product()
    occurrence = json.loads(product.root_inventory.occurrence_mapping.canonical_preimage)
    assert occurrence["placements"][0]["address"]["ordinals"] == [[1, 1]]
    occurrence["placements"][0]["address"]["ordinals"] = [[1, True]]

    with pytest.raises(
        ValueError,
        match="serving values do not join the occurrence-mapping address/coordinate preimage",
    ):
        TimelineFrozenOutputProduct(**_resealed_product(product, occurrence_mapping=occurrence))


# --- leaf-flip sweep -------------------------------------------------------------


def _flip_sites(value: Any, path: tuple[str | int, ...] = ()) -> Iterator[tuple[tuple[str | int, ...], Any]]:
    """Yield every bool leaf as int and every 0/1 int leaf as bool."""

    if type(value) is dict:
        for key, item in value.items():
            yield from _flip_sites(item, (*path, key))
    elif type(value) is list:
        for index, item in enumerate(value):
            yield from _flip_sites(item, (*path, index))
    elif type(value) is bool:
        yield path, int(value)
    elif type(value) is int and value in (0, 1):
        yield path, bool(value)


def _with_leaf(value: Any, path: tuple[str | int, ...], leaf: Any) -> Any:
    copied = json.loads(json.dumps(value))
    holder = copied
    for step in path[:-1]:
        holder = holder[step]
    holder[path[-1]] = leaf
    return copied


def _carried_preimages(product: TimelineFrozenOutputProduct) -> dict[str, bytes]:
    account = product.output_account
    inventory = product.root_inventory
    preimages = {
        "serving": product.serving_value_map_projection,
        "value_map": inventory.value_map.canonical_preimage,
        "occurrence_mapping": inventory.occurrence_mapping.canonical_preimage,
        "output_account": account.canonical_preimage,
    }
    preimages.update({f"section.{name}": getattr(account, name) for name in _SECTIONS})
    preimages.update({name: getattr(account, name) for name in _EXPECTATIONS if getattr(account, name) is not None})
    return preimages


def _unsealed_product(
    product: TimelineFrozenOutputProduct,
    name: str,
    preimage: bytes,
) -> TimelineFrozenOutputProduct:
    """Replace one carried preimage, keeping every root string and its copies."""

    inventory = product.root_inventory
    carried = _account_fields(product)
    entries = {
        "value_map": inventory.value_map,
        "occurrence_mapping": inventory.occurrence_mapping,
        "output_account": inventory.output_account,
    }
    serving = product.serving_value_map_projection
    placement = product.placement_relation_projection
    if name == "serving":
        serving = preimage
    elif name in entries:
        entries[name] = dataclasses.replace(entries[name], canonical_preimage=preimage)
        if name == "occurrence_mapping":
            placement = preimage
        if name == "output_account":
            account = json.loads(preimage)
            carried["canonical_preimage"] = preimage
            carried.update({section: _canonical_bytes(account[section]) for section in _SECTIONS})
    elif name.startswith("section."):
        carried[name.removeprefix("section.")] = preimage
    else:
        carried[name] = preimage
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=serving,
        placement_relation_projection=placement,
        output_account=_raw_carrier(TimelineFrozenOutputAccount, **carried),
        root_inventory=_raw_carrier(TimelineOutputRootInventory, **entries),
    )


_JSON_TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*"|true|false')


def _species_blind_key(data: bytes) -> bytes:
    """Hash-input key that ignores bool/int species outside JSON strings."""

    def token(match: re.Match[bytes]) -> bytes:
        text = match.group()
        return b"1" if text == b"true" else b"0" if text == b"false" else text

    return _JSON_TOKEN.sub(token, data)


class _ResealingDigests:
    """Checker SHA-256 that simulates a tamperer who reseals every root.

    A recording pass on the honest product maps each hash input, keyed without
    bool/int species, to its real digest.  Afterwards an input that differs from
    a recorded one only by species hashes to the recorded digest, so every
    carried root, nested or top-level, still matches.  The attacker modelled is
    at least as strong as one who recomputes every root, so an agreement here
    is a species defect or a self-consistent product; a refusal is not a hash.
    """

    def __init__(self) -> None:
        self.recording = True
        self._digests: dict[bytes, str | None] = {}

    def __call__(self, data: bytes = b"") -> "_ResealingDigests._Hash":
        return _ResealingDigests._Hash(self, data)

    class _Hash:
        def __init__(self, owner: "_ResealingDigests", data: bytes) -> None:
            self._owner = owner
            self._chunks = [bytes(data)]

        def update(self, data: bytes) -> None:
            self._chunks.append(bytes(data))

        def hexdigest(self) -> str:
            data = b"".join(self._chunks)
            real = hashlib.sha256(data).hexdigest()
            key = _species_blind_key(data)
            digests = self._owner._digests
            if self._owner.recording:
                if digests.setdefault(key, real) not in (None, real):
                    digests[key] = None
                return real
            recorded = digests.get(key)
            return real if recorded is None else recorded


def _checker_accepted_flips(
    product: TimelineFrozenOutputProduct,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[int, list[tuple[str, tuple[str | int, ...], Any]]]:
    digests = _ResealingDigests()
    with monkeypatch.context() as patch:
        patch.setattr(checker_module, "_checker_sha256", digests)
        assert type(verify_timeline_frozen_output(product)) is TimelineOutputVerificationAgreement
        digests.recording = False
        flips = 0
        accepted: list[tuple[str, tuple[str | int, ...], Any]] = []
        for name, preimage in _carried_preimages(product).items():
            unchanged = _unsealed_product(product, name, preimage)
            assert type(verify_timeline_frozen_output(unchanged)) is TimelineOutputVerificationAgreement
            decoded = json.loads(preimage)
            for path, leaf in _flip_sites(decoded):
                flips += 1
                tampered = _unsealed_product(product, name, _canonical_bytes(_with_leaf(decoded, path, leaf)))
                if type(verify_timeline_frozen_output(tampered)) is TimelineOutputVerificationAgreement:
                    accepted.append((name, path, leaf))
    return flips, accepted


def _producer_accepted_flips(
    product: TimelineFrozenOutputProduct,
) -> tuple[int, list[tuple[str, tuple[str | int, ...], Any]]]:
    """Flip leaves the producer's joins own; reseal every root it recomputes."""

    TimelineFrozenOutputProduct(**_resealed_product(product))  # the reseal itself is honest
    flips = 0
    accepted: list[tuple[str, tuple[str | int, ...], Any]] = []
    for name, preimage in _carried_preimages(product).items():
        decoded = json.loads(preimage)
        for path, leaf in _flip_sites(decoded):
            flipped = _with_leaf(decoded, path, leaf)
            if name == "serving":
                kwargs = _resealed_product(product, serving=flipped)
            elif name == "value_map":
                kwargs = _resealed_product(product, value_map=flipped)
            elif name == "occurrence_mapping":
                kwargs = _resealed_product(product, occurrence_mapping=flipped)
            elif name.startswith("section."):
                carried = _account_fields(product)
                carried[name.removeprefix("section.")] = _canonical_bytes(flipped)
                kwargs = _product_fields(product, TimelineFrozenOutputAccount(**carried))
            else:
                continue  # account and expectation content: checker-owned (see xfail above)
            flips += 1
            try:
                TimelineFrozenOutputProduct(**kwargs)
            except ValueError, TypeError:
                continue
            accepted.append((name, path, leaf))
    return flips, accepted


def _v8(terminal: Callable[[], Any]) -> TimelineFrozenOutputProduct:
    return _frozen_product(
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=_account((terminal(),), ()),
        )
    )


def _checked_wave(tag: str, affecting: str, effective: str) -> Any:
    return _unchanged_checked_wave(
        tag=tag,
        affecting_work_id=affecting,
        effective_date=effective,
        state_root="sha256:" + ("ab" * 32),
    )


def _v9() -> TimelineFrozenOutputProduct:
    compiled, _composition, _projection = _compile_checked_waves(
        (
            _checked_wave("sweep-v9-a", _AFFECTING, "2026-01-26"),
            _checked_wave("sweep-v9-b", f"{_AFFECTING}/later", "2026-02-02"),
        )
    )
    return _frozen_product(compiled)


def _v10() -> TimelineFrozenOutputProduct:
    compiled, _composition, _projection = _compile_checked_waves(
        (_checked_wave("sweep-v10", _AFFECTING, "2026-01-26"),)
    )
    return _frozen_product(compiled)


def _v11() -> TimelineFrozenOutputProduct:
    product, projection, _terminal, _source_root = _zero_wave_fixture()
    return _product_with_zero_wave_influence_profile(product, projection)


def _v12() -> TimelineFrozenOutputProduct:
    from lawvm.core.timeline_results import timeline_ordinary_history_composition_output_projection
    from tests.test_timeline_ordinary_history_composition import (
        _build_two_source_fixture,
        _fixture_custody,
        _product_with_ordinary_profile,
    )

    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    return _product_with_ordinary_profile(_frozen_product(compiled), projection)


def _v13() -> TimelineFrozenOutputProduct:
    from lawvm.core.timeline_results import TimelineCheckedHistorySiblingSourceNegative

    sibling_work = f"{_AFFECTING}/sweep-sibling"
    sibling = TimelineCheckedHistorySiblingSourceNegative(
        source_work_id=sibling_work,
        source_slot_order=1,
        account=_source_compilation_negative_account(
            tag="sweep-v13",
            affecting_work_id=sibling_work,
            affected_work_id=_AFFECTED,
        ),
    )
    compiled, _composition, _projection = _compile_checked_waves(
        (_checked_wave("sweep-v13", _AFFECTING, "2026-01-26"),),
        sibling=sibling,
    )
    return _frozen_product(compiled)


def _v14() -> TimelineFrozenOutputProduct:
    """Capture the product the v14 positive test freezes and verifies.

    Its plural retained-influence composition has no smaller builder; the test
    owns that construction and asserts the checker agrees on it.
    """

    captured: list[Any] = []
    original_extract = checker_module._extract_product

    def extract(product: Any) -> Any:
        captured.append(product)
        return original_extract(product)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(checker_module, "_extract_product", extract)
        checked_history_tests.test_zero_wave_plural_retained_influence_reaches_v14_freeze_and_verify()
    return captured[-1]


_PROFILE_BUILDERS: dict[str, tuple[str, Callable[[], TimelineFrozenOutputProduct]]] = {
    "v7_one_output": ("v7", _finish_one),
    "v7_address_ordinals": ("v7", _ordinal_product),
    "v7_chronological_reseal": ("v7", _finish_chronological_reseal),
    "v7_accepted_standalone_event": (
        "v7",
        lambda: _finish_with_accepted_standalone_event((0, 1)).frozen_product,
    ),
    "v7_selected_standalone_event": (
        "v7",
        lambda: _finish_with_selected_standalone_event(effective="2000-01-01").frozen_product,
    ),
    "v8_zero_only_unresolved": ("v8", lambda: _v8(_unresolved)),
    "v8_zero_only_benign": ("v8", lambda: _v8(_benign)),
    "v9_two_wave_composition": ("v9", _v9),
    "v10_single_wave_composition": ("v10", _v10),
    "v11_zero_wave_influence": ("v11", _v11),
    "v12_ordinary_history_composition": ("v12", _v12),
    "v13_single_wave_sibling_source_negative": ("v13", _v13),
    "v14_zero_wave_influence_population": ("v14", _v14),
}


def _profile_product(label: str) -> TimelineFrozenOutputProduct:
    version, build = _PROFILE_BUILDERS[label]
    product = build()
    assert product.root_inventory.output_account.schema == f"timeline.output_account_root.internal.{version}"
    return product


def test_sweep_covers_every_supported_account_profile() -> None:
    supported = {
        getattr(checker_module, name) for name in dir(checker_module) if name.endswith("OUTPUT_ACCOUNT_SCHEMA")
    }
    swept = {f"timeline.output_account_root.internal.{version}" for version, _build in _PROFILE_BUILDERS.values()}

    assert swept == supported


@pytest.mark.parametrize("label", sorted(_PROFILE_BUILDERS))
def test_checker_refuses_every_resealed_scalar_species_flip(
    label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flips, accepted = _checker_accepted_flips(_profile_product(label), monkeypatch)

    assert flips > 0
    assert accepted == []


@pytest.mark.parametrize("label", sorted(_PROFILE_BUILDERS))
def test_producer_refuses_every_resealed_join_or_section_species_flip(label: str) -> None:
    flips, accepted = _producer_accepted_flips(_profile_product(label))

    assert flips > 0
    assert accepted == []


def test_sweep_sees_the_defect_when_checker_compares_with_python_equality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liveness of the sweep itself: Python ``==`` reopens the coverage witness."""

    monkeypatch.setattr(checker_module, "_same_primitive", operator.eq)

    _flips, accepted = _checker_accepted_flips(_finish_one(), monkeypatch)

    assert {
        path[-1]
        for name, path, _leaf in accepted
        if name == "output_account" and path[:-1] == ("coverage", "declared_partition_counts")
    } == set(_PARTITIONS)
