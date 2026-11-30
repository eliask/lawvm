"""Typed lookup/index layer over the immutable Swiss source document."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Generic, TypeVar

from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_boundary import tree_path_from_legal_address
from lawvm.core.tree_ops import resolve
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnit, CHSourceUnitKind, _core_kind

EDITORIAL_METADATA_MARKERS = (
    "fassung gemäss",
    "fassung gemäß",
    "nouvelle teneur",
    "nouvelle version",
    "nuovo testo",
    "nuovo tenore",
    "eingefügt durch",
    "introduit par",
    "introduite par",
    "introdotto dall",
    "introdotta dalla",
    "aufgehoben",
    "abrogé",
    "abrogato",
    "abrogati",
    "in kraft seit",
    "en vigueur depuis",
    "in vigore dal",
)

class CHLookupStatus(StrEnum):
    ZERO = "zero"
    ONE = "one"
    MANY = "many"


T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class CHLookup(Generic[T]):
    values: tuple[T, ...]

    @property
    def status(self) -> CHLookupStatus:
        if not self.values:
            return CHLookupStatus.ZERO
        if len(self.values) == 1:
            return CHLookupStatus.ONE
        return CHLookupStatus.MANY

    def require_one(self, *, subject: str) -> T:
        if self.status is not CHLookupStatus.ONE:
            raise ValueError(f"ch.source.lookup_not_unique:{subject}:{self.status.value}")
        return self.values[0]


class CHAddressResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    MISSING_LABEL = "missing_label"
    UNKNOWN_ANCESTOR = "unknown_ancestor"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class CHAddressResolution:
    status: CHAddressResolutionStatus
    address: LegalAddress | None
    unit_id: str
    witness_ids: tuple[str, ...] = ()


_ADDRESS_KINDS = frozenset(
    {
        CHSourceUnitKind.TITLE,
        CHSourceUnitKind.PART,
        CHSourceUnitKind.DIVISION,
        CHSourceUnitKind.SUBDIVISION,
        CHSourceUnitKind.CHAPTER,
        CHSourceUnitKind.SUBCHAPTER,
        CHSourceUnitKind.SECTION,
        CHSourceUnitKind.SUBSECTION,
        CHSourceUnitKind.PARAGRAPH,
        CHSourceUnitKind.ITEM,
        CHSourceUnitKind.ANNEX,
    }
)


@dataclass(frozen=True, slots=True)
class CHSourceUnitIndex:
    document: CHSourceDocument
    by_id: tuple[tuple[str, CHSourceUnit], ...]
    by_eid: tuple[tuple[str, tuple[CHSourceUnit, ...]], ...]
    _by_id_lookup: Mapping[str, CHSourceUnit] = field(init=False, repr=False, compare=False)
    _by_eid_lookup: Mapping[str, tuple[CHSourceUnit, ...]] = field(
        init=False, repr=False, compare=False
    )
    _by_kind_lookup: Mapping[CHSourceUnitKind, tuple[CHSourceUnit, ...]] = field(
        init=False, repr=False, compare=False
    )

    @classmethod
    def build(cls, document: CHSourceDocument) -> CHSourceUnitIndex:
        if not isinstance(document, CHSourceDocument):
            raise TypeError("document must be CHSourceDocument")
        by_id = tuple((unit.unit_id, unit) for unit in document.units)
        grouped: dict[str, list[CHSourceUnit]] = {}
        for unit in document.units:
            if unit.raw_eid:
                grouped.setdefault(unit.raw_eid, []).append(unit)
        by_eid = tuple((key, tuple(values)) for key, values in sorted(grouped.items()))
        return cls(document=document, by_id=by_id, by_eid=by_eid)

    def __post_init__(self) -> None:
        if len({key for key, _unit in self.by_id}) != len(self.by_id):
            raise ValueError("source unit index IDs must be unique")
        if any(key != unit.unit_id for key, unit in self.by_id):
            raise ValueError("source unit index key does not match unit identity")
        if len({key for key, _values in self.by_eid}) != len(self.by_eid):
            raise ValueError("source eId index keys must be unique")
        by_kind: dict[CHSourceUnitKind, list[CHSourceUnit]] = {}
        for _key, unit in self.by_id:
            by_kind.setdefault(unit.kind, []).append(unit)
        object.__setattr__(self, "_by_id_lookup", MappingProxyType(dict(self.by_id)))
        object.__setattr__(self, "_by_eid_lookup", MappingProxyType(dict(self.by_eid)))
        object.__setattr__(
            self,
            "_by_kind_lookup",
            MappingProxyType({kind: tuple(values) for kind, values in by_kind.items()}),
        )

    def get(self, unit_id: str) -> CHLookup[CHSourceUnit]:
        value = self._by_id_lookup.get(unit_id)
        return CHLookup((value,)) if value is not None else CHLookup(())

    def by_source_eid(self, raw_eid: str) -> CHLookup[CHSourceUnit]:
        return CHLookup(self._by_eid_lookup.get(raw_eid, ()))

    def by_kind(self, kind: CHSourceUnitKind) -> CHLookup[CHSourceUnit]:
        if not isinstance(kind, CHSourceUnitKind):
            raise TypeError("kind must be CHSourceUnitKind")
        return CHLookup(self._by_kind_lookup.get(kind, ()))

    def unique_address_for_label(
        self,
        *,
        kind: CHSourceUnitKind,
        label: str,
    ) -> CHAddressResolution:
        """Resolve one labelled structural unit without recursive fallback.

        This is an index lookup, not a replay resolver: zero or multiple
        matches remain typed residual states and callers must not guess a
        sibling or another hierarchy.
        """

        if not label.strip():
            raise ValueError("ch.source.lookup_label_missing")
        matches = tuple(unit for unit in self.by_kind(kind).values if unit.label == label)
        if not matches:
            return CHAddressResolution(
                CHAddressResolutionStatus.MISSING_LABEL,
                None,
                f"{kind.value}:{label}",
            )
        if len(matches) > 1:
            return CHAddressResolution(
                CHAddressResolutionStatus.AMBIGUOUS,
                None,
                f"{kind.value}:{label}",
                tuple(unit.unit_id for unit in matches),
            )
        return self.resolve_address(matches[0].unit_id)

    def ancestors(self, unit_id: str) -> tuple[CHSourceUnit, ...]:
        current = self.get(unit_id).require_one(subject=unit_id)
        result: list[CHSourceUnit] = []
        while current.parent_id is not None:
            parent = self._by_id_lookup.get(current.parent_id)
            if parent is None:
                raise ValueError(f"ch.source.parent_missing:{current.parent_id}")
            result.append(parent)
            current = parent
        result.reverse()
        return tuple(result)

    def resolve_address(self, unit_id: str) -> CHAddressResolution:
        unit = self.get(unit_id).require_one(subject=unit_id)
        chain = (*self.ancestors(unit_id), unit)
        path: list[tuple[str, str]] = []
        for node in chain:
            if node.kind not in _ADDRESS_KINDS:
                continue
            if node.label is None:
                return CHAddressResolution(
                    CHAddressResolutionStatus.MISSING_LABEL,
                    None,
                    unit_id,
                    (node.unit_id,),
                )
            # LegalAddress uses the core IR kind vocabulary.  AKN source
            # names such as ``article``/``title`` are mapped once here (e.g.
            # article→section, title→part); replay never translates raw XML
            # names or performs a recursive fallback.
            path.append((_core_kind(node.kind).value, node.label))
        if not path:
            return CHAddressResolution(CHAddressResolutionStatus.UNKNOWN_ANCESTOR, None, unit_id, (unit.unit_id,))
        return CHAddressResolution(
            CHAddressResolutionStatus.RESOLVED,
            LegalAddress(tuple(path)),
            unit_id,
            tuple(node.unit_id for node in chain),
        )


def canonical_insert_parent_path(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    """Strip one known publisher-history suffix from an insertion parent."""
    canonical: list[tuple[str, str]] = []
    for kind, label in address.path:
        normalized = " ".join(label.split())
        folded = normalized.casefold()
        for marker in EDITORIAL_METADATA_MARKERS:
            marker_start = folded.find(marker)
            if marker_start > 0 and normalized[:marker_start].endswith((" ", "\u00a0")):
                normalized = normalized[:marker_start].rstrip()
                break
        canonical.append((kind, normalized))
    return tuple(canonical)


def insertion_address_in_before_tree(before: CHSourceDocument, published: LegalAddress) -> LegalAddress:
    """Use the editorial normalization only when its exact parent already exists."""
    published_parent = published.path[:-1]
    parent = canonical_insert_parent_path(LegalAddress(published_parent))
    if parent and parent != published_parent and resolve(
        before.to_ir_node(), tree_path_from_legal_address(LegalAddress(parent)),
    ) is not None:
        return LegalAddress((*parent, published.path[-1]))
    return published


__all__ = [
    "CHAddressResolution",
    "CHAddressResolutionStatus",
    "CHLookup",
    "CHLookupStatus",
    "CHSourceUnitIndex",
]
