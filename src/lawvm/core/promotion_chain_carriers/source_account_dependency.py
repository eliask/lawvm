"""Read-only source-account to promotion dependency adapter.

The substrate source owner and the promotion-chain first link deliberately use
different carriers.  ``SourceBundleVersion`` commits the selected source
membership, while ``SourceWitnessSet`` commits the source records and lane
evidence consumed by a promotion dossier.  This adapter is the small, explicit
crosswalk between those owners.

It does not select a source, replace a source account, or grant execution
authority.  A bundle id is used as the dependency head because it is the
content-addressed commit point of the selected source membership; every
membership/witness mismatch remains a typed ``PromotionResidual``.

This is an internal evidence seam (not a public source schema).  The adapter's
content address is useful for a dossier/dependency checker, but it is never a
portable capability and ``authorizes_mutation`` is permanently false.
"""

from dataclasses import dataclass, field
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue

from lawvm.substrate.source import SourceBundleVersion

from .hashing import JsonValue, content_address
from .source_set import SourceWitnessSet
from .types import DependencyHead, DependencyStatus, PromotionResidual

_ADAPTER_DOMAIN = "source_account_to_promotion_dependency.v0"
_DETAIL_DOMAIN = "source_account_to_promotion_dependency_detail.v0"
_ADAPTER_VERSION = "v0"

def _required_text(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.strip():
        raise TypeError(f"{field_name} must be an exact non-empty string")
    return value.strip()


def _detail_hash(payload: dict[str, JsonValue]) -> str:
    return content_address(_DETAIL_DOMAIN, payload)


def _residual(
    code: str,
    subject_id: str,
    *,
    detail: dict[str, JsonValue] | None = None,
) -> PromotionResidual:
    return PromotionResidual(
        code=code,
        blocking=True,
        subject_id=subject_id,
        detail_hash=_detail_hash(detail) if detail is not None else "",
    )


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountPromotionDependency:
    """A source-account head crosswalk for the promotion evidence plane.

    The selected source bundle and witness set are retained as typed inputs;
    only their content identities and the typed membership checks cross the
    adapter waist.  ``dependency_head`` is an evidence dependency row, not an
    execution permit.  ``is_bound`` is deliberately false whenever any
    upstream witness residual or crosswalk residual remains open.
    """

    source_bundle_version: SourceBundleVersion
    source_witness_set: SourceWitnessSet
    dependency_id: str
    source_bundle_version_id: str = field(init=False)
    source_witness_set_id: str = field(init=False)
    dependency_head: DependencyHead = field(init=False)
    residuals: tuple[PromotionResidual, ...] = field(init=False)
    adapter_id: str = field(init=False)

    # Explicit evidence-plane declarations prevent this adapter from being
    # mistaken for a source-selection or replay-authority carrier.
    authority_plane: ClassVar[str] = "evidence"
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source_bundle_version) is not SourceBundleVersion:
            raise TypeError("source_bundle_version must be exactly SourceBundleVersion")
        if type(self.source_witness_set) is not SourceWitnessSet:
            raise TypeError("source_witness_set must be exactly SourceWitnessSet")
        object.__setattr__(
            self,
            "dependency_id",
            _required_text(self.dependency_id, "dependency_id"),
        )

        bundle_id = self.source_bundle_version.source_bundle_version_id
        witness_id = self.source_witness_set.source_witness_set_id
        object.__setattr__(self, "source_bundle_version_id", bundle_id)
        object.__setattr__(self, "source_witness_set_id", witness_id)
        object.__setattr__(
            self,
            "dependency_head",
            DependencyHead(
                dependency_id=self.dependency_id,
                head_hash=bundle_id,
                dependency_status=DependencyStatus.ACTIVE,
            ),
        )
        object.__setattr__(self, "residuals", self._compute_residuals())
        object.__setattr__(self, "adapter_id", self.recompute_id())

    def _compute_residuals(self) -> tuple[PromotionResidual, ...]:
        bundle = self.source_bundle_version
        witness_set = self.source_witness_set
        bundle_id = bundle.source_bundle_version_id
        witness_id = witness_set.recompute_id()
        rows: list[PromotionResidual] = []

        if self.source_bundle_version_id != bundle_id:
            rows.append(
                _residual(
                    "source_account_bundle_identity_stale",
                    bundle_id,
                    detail={
                        "declared": self.source_bundle_version_id,
                        "recomputed": bundle_id,
                    },
                )
            )
        if self.dependency_head.head_hash != bundle_id:
            rows.append(
                _residual(
                    "source_account_dependency_head_stale",
                    self.dependency_id,
                    detail={
                        "declared": self.dependency_head.head_hash,
                        "recomputed": bundle_id,
                    },
                )
            )

        if witness_set.source_witness_set_id != witness_id:
            rows.append(
                _residual(
                    "source_account_witness_set_identity_stale",
                    witness_id,
                    detail={
                        "declared": witness_set.source_witness_set_id,
                        "recomputed": witness_id,
                    },
                )
            )

        # Preserve all upstream witness residuals.  The adapter cannot promote
        # an incomplete or non-authorizing witness by merely attaching a head.
        rows.extend(witness_set.recompute_all_residuals())
        bundle_manifestations = frozenset(bundle.manifestation_ids)
        bundle_units = frozenset(bundle.source_unit_ids)
        for record in witness_set.records:
            unit_id = record.source_unit.source_unit_id
            manifestation_id = record.manifestation.manifestation_id
            if unit_id not in bundle_units:
                rows.append(
                    _residual(
                        "source_account_witness_unit_absent_from_bundle",
                        unit_id,
                        detail={"source_bundle_version_id": bundle_id},
                    )
                )
            if manifestation_id not in bundle_manifestations:
                rows.append(
                    _residual(
                        "source_account_witness_manifestation_absent_from_bundle",
                        manifestation_id,
                        detail={"source_bundle_version_id": bundle_id},
                    )
                )
            live_record_id = record.recompute_leaf_hash()
            if record.record_leaf_hash != live_record_id:
                rows.append(
                    _residual(
                        "source_account_witness_record_identity_stale",
                        unit_id,
                        detail={
                            "declared": record.record_leaf_hash,
                            "recomputed": live_record_id,
                        },
                    )
                )

        if not witness_set.records:
            rows.append(
                _residual(
                    "source_account_witness_set_empty",
                    bundle_id,
                    detail={"source_witness_set_id": witness_set.source_witness_set_id},
                )
            )

        # Deduplicate by residual identity while preserving deterministic order;
        # upstream and adapter-local checks can legitimately report the same
        # subject, but never silently erase a distinct detail commitment.
        unique = {item.residual_id: item for item in rows}
        return tuple(sorted(unique.values(), key=lambda item: item.residual_id))

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "adapter_version": _ADAPTER_VERSION,
            "authority_plane": self.authority_plane,
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "dependency_id": self.dependency_id,
            "source_bundle_version_id": self.source_bundle_version.source_bundle_version_id,
            "source_witness_set_id": self.source_witness_set.recompute_id(),
            "dependency_head": self.dependency_head.to_canonical_dict(),
            "residual_ids": [item.residual_id for item in self._compute_residuals()],
        }

    def recompute_id(self) -> str:
        """Recompute the adapter identity from the live source graph."""

        return content_address(_ADAPTER_DOMAIN, self._identity_body())

    def recompute_residuals(self) -> tuple[PromotionResidual, ...]:
        """Return live crosswalk residuals rather than cached transport rows."""

        return self._compute_residuals()

    @property
    def is_bound(self) -> bool:
        """Whether source membership and witness evidence are complete enough to bind."""

        return not self.recompute_residuals()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        """Return an internal, evidence-only projection (no public schema)."""

        return {
            **self._identity_body(),
            "source_policy_fingerprint": self.source_witness_set.source_policy_fingerprint,
            "dependency_head": self.dependency_head.to_canonical_dict(),
            "residuals": [item.to_canonical_dict() for item in self.recompute_residuals()],
            "is_bound": self.is_bound,
        }


def adapt_source_account_to_promotion(
    *,
    source_bundle_version: SourceBundleVersion,
    source_witness_set: SourceWitnessSet,
    dependency_id: str,
) -> SourceAccountPromotionDependency:
    """Build the explicit source-account/promotion dependency crosswalk.

    The caller supplies the dependency id; the adapter never invents one from
    a label or source text.  The returned object remains evidence-only even when
    ``is_bound`` is true.
    """

    return SourceAccountPromotionDependency(
        source_bundle_version=source_bundle_version,
        source_witness_set=source_witness_set,
        dependency_id=dependency_id,
    )


__all__ = [
    "SourceAccountPromotionDependency",
    "adapt_source_account_to_promotion",
]
