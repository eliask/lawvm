"""Frozen output sections must match the account preimage by exact species.

The frozen product commits one account preimage that embeds every section, and
it also carries each section as separate canonical bytes.  Both the producer
consistency check and the independent checker compare the decoded section to the
decoded account entry with Python ``!=``.  ``True == 1`` and ``False == 0``, so a
section that differs from the account only by bool-versus-int species passes the
comparison, and the checker then validates a value the account root does not
commit.  The contract (notes/LAWVM_TIMELINE_OUTPUT_CONTRACT.md) says Python
equality merges scalar species, so the comparison must be exact-species or
byte-level.

Witness: ``coverage.declared_partition_counts.<kind>`` is an integer count in the
account.  A section carrying ``True``/``False`` there is accepted by the
checker, because the count is then only compared to derived counts with ``==``.
Other bool/int leaves are refused today only because a field-specific validator
happens to demand the exact species; the section-versus-account comparison
itself does not.
"""

import json
from dataclasses import fields
from typing import Any

import pytest

from lawvm.core.timeline_occurrence import (
    TimelineFrozenOutputAccount,
    TimelineFrozenOutputProduct,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    verify_timeline_frozen_output,
)
from tests.test_timeline_output_verification import (
    _canonical_bytes,
    _finish_one,
    _raw_carrier,
)


def _section_species_tampered_account(
    product: TimelineFrozenOutputProduct,
    *,
    partition: str,
    species_value: Any,
) -> tuple[TimelineFrozenOutputAccount, bytes, bytes]:
    """Return the account with only the ``coverage`` section bytes re-typed.

    The account preimage, both roots, and every other section are untouched, so
    the account root still commits the exact-int count.  Only the separate
    ``coverage`` section bytes carry the same count as a bool.
    """

    account = product.output_account
    original_bytes = account.coverage
    coverage = json.loads(original_bytes)
    counts = coverage["declared_partition_counts"]
    assert counts[partition] == species_value  # Python equality: same value ...
    assert type(counts[partition]) is not type(species_value)  # ... other species
    counts[partition] = species_value
    tampered_bytes = _canonical_bytes(coverage)
    assert tampered_bytes != original_bytes
    carried = {f.name: getattr(account, f.name) for f in fields(TimelineFrozenOutputAccount)}
    carried["coverage"] = tampered_bytes
    return (
        _raw_carrier(TimelineFrozenOutputAccount, **carried),
        original_bytes,
        tampered_bytes,
    )


def _tampered_product(
    product: TimelineFrozenOutputProduct,
    account: TimelineFrozenOutputAccount,
) -> dict[str, Any]:
    return {
        "serving_value_map_projection": product.serving_value_map_projection,
        "placement_relation_projection": product.placement_relation_projection,
        "output_account": account,
        "root_inventory": product.root_inventory,
    }


_SPECIES_CASES = pytest.mark.parametrize(
    ("partition", "species_value"),
    [("operation", True), ("base", False)],
    ids=["operation_1_as_true", "base_0_as_false"],
)


def test_untampered_product_is_accepted_by_producer_and_checker() -> None:
    product = _finish_one()

    rebuilt = TimelineFrozenOutputProduct(**_tampered_product(product, product.output_account))

    assert type(verify_timeline_frozen_output(rebuilt)) is TimelineOutputVerificationAgreement


@_SPECIES_CASES
def test_species_tamper_leaves_account_root_and_all_other_bytes_unchanged(
    partition: str,
    species_value: Any,
) -> None:
    product = _finish_one()

    account, original, tampered = _section_species_tampered_account(
        product, partition=partition, species_value=species_value
    )

    assert json.loads(original) == json.loads(tampered)  # Python equality merges them
    assert account.canonical_preimage == product.output_account.canonical_preimage
    assert account.canonical_preimage == product.root_inventory.output_account.canonical_preimage
    assert account.coverage == tampered != product.output_account.coverage


@pytest.mark.xfail(
    strict=True,
    reason=(
        "frozen-section/account species defect: "
        "_require_timeline_frozen_output_product compares decoded sections to the "
        "decoded account with Python !=, so bool-for-int passes"
    ),
)
@_SPECIES_CASES
def test_producer_refuses_section_that_differs_from_account_only_by_species(
    partition: str,
    species_value: Any,
) -> None:
    product = _finish_one()
    account, _original, _tampered = _section_species_tampered_account(
        product, partition=partition, species_value=species_value
    )

    with pytest.raises((ValueError, TypeError)):
        TimelineFrozenOutputProduct(**_tampered_product(product, account))


@pytest.mark.xfail(
    strict=True,
    reason=(
        "frozen-section/account species defect: "
        "timeline_output_verification._verify compares decoded sections to the "
        "decoded account with Python !=, so bool-for-int passes and the checker "
        "returns an Agreement over a value the account root does not commit"
    ),
)
@_SPECIES_CASES
def test_checker_refuses_section_that_differs_from_account_only_by_species(
    partition: str,
    species_value: Any,
) -> None:
    product = _finish_one()
    account, _original, _tampered = _section_species_tampered_account(
        product, partition=partition, species_value=species_value
    )
    tampered_product = _raw_carrier(TimelineFrozenOutputProduct, **_tampered_product(product, account))

    result = verify_timeline_frozen_output(tampered_product)

    assert type(result) is TimelineOutputVerificationDisagreement, (
        "checker returned an agreement for a section whose species differs from the committed account"
    )
