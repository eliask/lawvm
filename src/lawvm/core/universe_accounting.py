"""Narrow universe-accounting protocol.

This is **not** a universal Result type. It owns three carriers that make a
population claim checkable:

* :class:`UniverseDeclaration` — what population is being closed, under which
  enumeration policy, by which enumerator, with which item-ID root;
* :class:`UniverseEnumerationReceipt` — what the enumerator discovered,
  rejected/unreadable regions, and whether enumeration terminated;
* :class:`UniverseComparison` — an independent or differently-derived
  enumeration checked against a producer receipt.

``ASSERTED_COMPLETE`` coverage (see :mod:`lawvm.core.stage_result`) requires a
non-empty universe identity **backed by** a declaration/receipt root. A bare
member-count zero, or a producer unit label alone, is not a closed universe.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, set_root

__all__ = [
    "EnumerationPolicy",
    "EnumerationTermination",
    "UniverseComparisonDisposition",
    "UniverseDeclaration",
    "UniverseRejectedRegion",
    "UniverseEnumerationReceipt",
    "UniverseComparison",
    "universe_member_set_identity",
    "declare_universe",
    "enumerate_universe",
    "compare_universe_enumerations",
    "producer_declared_partition_receipt",
]

_DECLARATION_DOMAIN = "lawvm.universe_accounting.declaration.v1"
_MEMBER_DOMAIN = "lawvm.universe_accounting.members.v1"
_RECEIPT_DOMAIN = "lawvm.universe_accounting.receipt.v1"
_COMPARISON_DOMAIN = "lawvm.universe_accounting.comparison.v1"
_PARTITION_INPUT_DOMAIN = "lawvm.universe_accounting.producer_partition.v1"


class EnumerationPolicy(StrEnum):
    """How the population is closed."""

    PRODUCER_DECLARED = "producer_declared"
    EXTERNAL_MANIFEST = "external_manifest"
    INDEPENDENT_SCAN = "independent_scan"


class EnumerationTermination(StrEnum):
    """Whether enumeration finished owning every reachable region."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    ABORTED = "aborted"


class UniverseComparisonDisposition(StrEnum):
    """Outcome of comparing two enumerations of the same declared population."""

    AGREED = "agreed"
    DIVERGED = "diverged"
    INCOMPARABLE = "incomparable"


def _require_non_empty_string[T](field_name: str, value: T) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value.strip():
        raise ValueError(f"{field_name} must be non-empty")
    return value


def _require_string_tuple(field_name: str, values: Sequence[str]) -> tuple[str, ...]:
    out: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name}[{index}] must be a non-empty string")
        out.append(value)
    return tuple(out)


def universe_member_set_identity(
    member_ids: Sequence[str],
    *,
    population_kind: str,
) -> str:
    """Commit a population's member set into a non-empty universe identity.

    Deleting, adding, or renaming a member changes the root. An empty member
    sequence is still a closed empty population: the identity remains non-empty
    because ``population_kind`` participates in the leaf.
    """
    kind = _require_non_empty_string("population_kind", population_kind)
    members = _require_string_tuple("member_ids", member_ids)
    member_leaves = [
        leaf_hash(f"{_MEMBER_DOMAIN}.member", member_id) for member_id in members
    ]
    member_root = set_root(_MEMBER_DOMAIN, member_leaves)
    return leaf_hash(
        _MEMBER_DOMAIN,
        {
            "population_kind": kind,
            "member_root": member_root,
            "member_count": len(members),
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseDeclaration:
    """Exact subject + enumeration contract for one population."""

    subject_id: str
    input_root: str
    population_kind: str
    enumeration_policy: EnumerationPolicy
    enumerator_implementation: str
    item_id_root: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "subject_id",
            _require_non_empty_string("UniverseDeclaration.subject_id", self.subject_id),
        )
        object.__setattr__(
            self,
            "input_root",
            _require_non_empty_string("UniverseDeclaration.input_root", self.input_root),
        )
        object.__setattr__(
            self,
            "population_kind",
            _require_non_empty_string(
                "UniverseDeclaration.population_kind", self.population_kind
            ),
        )
        if not isinstance(self.enumeration_policy, EnumerationPolicy):
            raise TypeError(
                "UniverseDeclaration.enumeration_policy must be EnumerationPolicy"
            )
        object.__setattr__(
            self,
            "enumerator_implementation",
            _require_non_empty_string(
                "UniverseDeclaration.enumerator_implementation",
                self.enumerator_implementation,
            ),
        )
        object.__setattr__(
            self,
            "item_id_root",
            _require_non_empty_string(
                "UniverseDeclaration.item_id_root", self.item_id_root
            ),
        )

    @property
    def declaration_id(self) -> str:
        body: dict[str, JsonValue] = {
            "subject_id": self.subject_id,
            "input_root": self.input_root,
            "population_kind": self.population_kind,
            "enumeration_policy": str(self.enumeration_policy),
            "enumerator_implementation": self.enumerator_implementation,
            "item_id_root": self.item_id_root,
        }
        return leaf_hash(_DECLARATION_DOMAIN, body)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseRejectedRegion:
    """A region the enumerator could not admit into the member set."""

    region_id: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "region_id",
            _require_non_empty_string(
                "UniverseRejectedRegion.region_id", self.region_id
            ),
        )
        object.__setattr__(
            self,
            "reason",
            _require_non_empty_string("UniverseRejectedRegion.reason", self.reason),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseEnumerationReceipt:
    """Result of enumerating a declared population once."""

    declaration: UniverseDeclaration
    requested_population: str
    discovered_members: tuple[str, ...]
    rejected_regions: tuple[UniverseRejectedRegion, ...]
    termination_status: EnumerationTermination

    def __post_init__(self) -> None:
        if type(self.declaration) is not UniverseDeclaration:
            raise TypeError(
                "UniverseEnumerationReceipt.declaration must be UniverseDeclaration"
            )
        object.__setattr__(
            self,
            "requested_population",
            _require_non_empty_string(
                "UniverseEnumerationReceipt.requested_population",
                self.requested_population,
            ),
        )
        object.__setattr__(
            self,
            "discovered_members",
            _require_string_tuple(
                "UniverseEnumerationReceipt.discovered_members",
                self.discovered_members,
            ),
        )
        regions = tuple(self.rejected_regions)
        for index, region in enumerate(regions):
            if type(region) is not UniverseRejectedRegion:
                raise TypeError(
                    "UniverseEnumerationReceipt.rejected_regions"
                    f"[{index}] must be UniverseRejectedRegion"
                )
        object.__setattr__(self, "rejected_regions", regions)
        if not isinstance(self.termination_status, EnumerationTermination):
            raise TypeError(
                "UniverseEnumerationReceipt.termination_status must be "
                "EnumerationTermination"
            )
        if (
            self.termination_status is EnumerationTermination.COMPLETE
            and self.rejected_regions
        ):
            raise ValueError(
                "UniverseEnumerationReceipt cannot terminate COMPLETE while "
                "rejected_regions is non-empty"
            )

    @property
    def universe_identity(self) -> str:
        """Member-set identity committed under the declaration's population kind."""
        return universe_member_set_identity(
            self.discovered_members,
            population_kind=self.declaration.population_kind,
        )

    @property
    def receipt_root(self) -> str:
        """Stable root for the whole enumeration act (declaration + members)."""
        rejected_leaves = [
            leaf_hash(
                f"{_RECEIPT_DOMAIN}.rejected",
                {"region_id": region.region_id, "reason": region.reason},
            )
            for region in self.rejected_regions
        ]
        body: dict[str, JsonValue] = {
            "declaration_id": self.declaration.declaration_id,
            "requested_population": self.requested_population,
            "universe_identity": self.universe_identity,
            "rejected_root": set_root(f"{_RECEIPT_DOMAIN}.rejected", rejected_leaves),
            "termination_status": str(self.termination_status),
            "member_count": len(self.discovered_members),
        }
        return leaf_hash(_RECEIPT_DOMAIN, body)

    @property
    def supports_asserted_complete(self) -> bool:
        return self.termination_status is EnumerationTermination.COMPLETE


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseComparison:
    """Independent or differently-derived enumeration vs a producer receipt."""

    producer_receipt: UniverseEnumerationReceipt
    comparison_receipt: UniverseEnumerationReceipt
    comparison_kind: str
    disposition: UniverseComparisonDisposition
    only_in_producer: tuple[str, ...]
    only_in_comparison: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.producer_receipt) is not UniverseEnumerationReceipt:
            raise TypeError("producer_receipt must be UniverseEnumerationReceipt")
        if type(self.comparison_receipt) is not UniverseEnumerationReceipt:
            raise TypeError("comparison_receipt must be UniverseEnumerationReceipt")
        object.__setattr__(
            self,
            "comparison_kind",
            _require_non_empty_string(
                "UniverseComparison.comparison_kind", self.comparison_kind
            ),
        )
        if not isinstance(self.disposition, UniverseComparisonDisposition):
            raise TypeError(
                "UniverseComparison.disposition must be UniverseComparisonDisposition"
            )
        object.__setattr__(
            self,
            "only_in_producer",
            _require_string_tuple("only_in_producer", self.only_in_producer),
        )
        object.__setattr__(
            self,
            "only_in_comparison",
            _require_string_tuple("only_in_comparison", self.only_in_comparison),
        )

    @property
    def comparison_root(self) -> str:
        body: dict[str, JsonValue] = {
            "producer_receipt_root": self.producer_receipt.receipt_root,
            "comparison_receipt_root": self.comparison_receipt.receipt_root,
            "comparison_kind": self.comparison_kind,
            "disposition": str(self.disposition),
            "only_in_producer_root": set_root(
                f"{_COMPARISON_DOMAIN}.only_producer",
                [
                    leaf_hash(f"{_COMPARISON_DOMAIN}.member", member_id)
                    for member_id in self.only_in_producer
                ],
            ),
            "only_in_comparison_root": set_root(
                f"{_COMPARISON_DOMAIN}.only_comparison",
                [
                    leaf_hash(f"{_COMPARISON_DOMAIN}.member", member_id)
                    for member_id in self.only_in_comparison
                ],
            ),
        }
        return leaf_hash(_COMPARISON_DOMAIN, body)


def declare_universe(
    *,
    subject_id: str,
    input_root: str,
    population_kind: str,
    enumeration_policy: EnumerationPolicy,
    enumerator_implementation: str,
    item_id_root: str,
) -> UniverseDeclaration:
    """Construct a validated :class:`UniverseDeclaration`."""
    return UniverseDeclaration(
        subject_id=subject_id,
        input_root=input_root,
        population_kind=population_kind,
        enumeration_policy=enumeration_policy,
        enumerator_implementation=enumerator_implementation,
        item_id_root=item_id_root,
    )


def enumerate_universe(
    declaration: UniverseDeclaration,
    *,
    discovered_members: Sequence[str],
    rejected_regions: Sequence[UniverseRejectedRegion] = (),
    termination_status: EnumerationTermination | None = None,
    requested_population: str | None = None,
) -> UniverseEnumerationReceipt:
    """Build an enumeration receipt for ``declaration``.

    When ``termination_status`` is omitted: ``COMPLETE`` if there are no
    rejected regions, otherwise ``BLOCKED``.
    """
    if type(declaration) is not UniverseDeclaration:
        raise TypeError("declaration must be UniverseDeclaration")
    regions = tuple(rejected_regions)
    if termination_status is None:
        termination_status = (
            EnumerationTermination.BLOCKED
            if regions
            else EnumerationTermination.COMPLETE
        )
    return UniverseEnumerationReceipt(
        declaration=declaration,
        requested_population=requested_population or declaration.population_kind,
        discovered_members=tuple(discovered_members),
        rejected_regions=regions,
        termination_status=termination_status,
    )


def compare_universe_enumerations(
    producer_receipt: UniverseEnumerationReceipt,
    comparison_receipt: UniverseEnumerationReceipt,
    *,
    comparison_kind: str = "differently_derived",
) -> UniverseComparison:
    """Compare two enumerations; disposition is AGREED only on identical sets."""
    if type(producer_receipt) is not UniverseEnumerationReceipt:
        raise TypeError("producer_receipt must be UniverseEnumerationReceipt")
    if type(comparison_receipt) is not UniverseEnumerationReceipt:
        raise TypeError("comparison_receipt must be UniverseEnumerationReceipt")
    comparison_kind = _require_non_empty_string("comparison_kind", comparison_kind)

    if (
        producer_receipt.declaration.population_kind
        != comparison_receipt.declaration.population_kind
    ):
        return UniverseComparison(
            producer_receipt=producer_receipt,
            comparison_receipt=comparison_receipt,
            comparison_kind=comparison_kind,
            disposition=UniverseComparisonDisposition.INCOMPARABLE,
            only_in_producer=(),
            only_in_comparison=(),
        )

    producer_set = frozenset(producer_receipt.discovered_members)
    comparison_set = frozenset(comparison_receipt.discovered_members)
    only_producer = tuple(sorted(producer_set - comparison_set))
    only_comparison = tuple(sorted(comparison_set - producer_set))
    disposition = (
        UniverseComparisonDisposition.AGREED
        if not only_producer and not only_comparison
        else UniverseComparisonDisposition.DIVERGED
    )
    return UniverseComparison(
        producer_receipt=producer_receipt,
        comparison_receipt=comparison_receipt,
        comparison_kind=comparison_kind,
        disposition=disposition,
        only_in_producer=only_producer,
        only_in_comparison=only_comparison,
    )


def producer_declared_partition_receipt(unit: str) -> UniverseEnumerationReceipt:
    """Explicit producer-declared receipt for a named coverage partition label.

    Legacy ``CoverageCertificate(unit=..., totality_claimed=True)`` call sites
    promote through this receipt so ``ASSERTED_COMPLETE`` is never anonymous:
    the claim is explicitly ``producer_declared`` over the partition label, not
    an independently scanned source-unit universe.
    """
    unit_text = _require_non_empty_string("unit", unit)
    declaration = declare_universe(
        subject_id=f"coverage.partition:{unit_text}",
        input_root=leaf_hash(_PARTITION_INPUT_DOMAIN, {"unit": unit_text}),
        population_kind=unit_text,
        enumeration_policy=EnumerationPolicy.PRODUCER_DECLARED,
        enumerator_implementation=(
            "lawvm.core.universe_accounting.producer_declared_partition_receipt"
        ),
        item_id_root="lawvm.coverage.partition_label.v1",
    )
    return enumerate_universe(
        declaration,
        discovered_members=(unit_text,),
        termination_status=EnumerationTermination.COMPLETE,
    )
