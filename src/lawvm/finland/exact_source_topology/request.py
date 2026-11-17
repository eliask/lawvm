"""Exact Finland source-topology request over fixed BSS selected uses + bytes.

Consumes already-selected BSS use/read identity and caller-owned bytes. Does
not open archives, reselect BSS roles/compartments, reopen CSS, or call
chapter seed / replay / timeline / PIT / oracle.
"""

from dataclasses import dataclass

from lawvm.finland.base_source_set.account import (
    BaseSourceSetOutcome,
    FinlandBaseSourceSetComputation,
)
from lawvm.finland.base_source_set.request import (
    FinlandBaseSourceReadBinding,
    FinlandSelectedBaseSourceUse,
)
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
)
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.source_model import content_digest_witness
from lawvm.substrate.roots import leaf_hash, set_root

FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0 = (
    "fi_exact_source_topology_original_enactment_akn_v0"
)


@dataclass(frozen=True, slots=True)
class FinlandOwnedSourceByteRow:
    """Caller-owned bytes for one selected revision under fixed BSS digests."""

    revision_id: str
    owned_bytes: bytes
    observed_content_digest: str
    expected_content_digest: str
    selected_use_roots: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.selected_use_roots) is not tuple or any(type(item) is not str for item in self.selected_use_roots):
            raise TypeError("FinlandOwnedSourceByteRow.selected_use_roots must be deeply immutable tuple[str, ...]")
        if type(self.owned_bytes) is not bytes or any(
            type(value) is not str
            for value in (self.revision_id, self.observed_content_digest, self.expected_content_digest)
        ):
            raise TypeError("FinlandOwnedSourceByteRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandExactSourceTopologyRequest:
    """Sealed request for observation-only exact source topology.

    Retains the canonical selected-use records so revision/role/digest/work
    correspondence can be proved without inventing surrogate revision ids.
    """

    profile_id: str
    tip_pin: str
    work_id: str
    parser_freeze_policy_id: str
    bss_request_root: str
    bss_account_root: str
    bss_claim_root: str
    bss_source_set_root: str | None
    bss_outcome: BaseSourceSetOutcome
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...]
    selected_use_roots: tuple[str, ...]
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...]
    owned_byte_rows: tuple[FinlandOwnedSourceByteRow, ...]
    inherited_bss_gap: bool
    request_root: str

    def __post_init__(self) -> None:
        if type(self.selected_uses) is not tuple or any(
            type(item) is not FinlandSelectedBaseSourceUse for item in self.selected_uses
        ):
            raise TypeError(
                "FinlandExactSourceTopologyRequest.selected_uses must be deeply immutable tuple[FinlandSelectedBaseSourceUse, ...]"
            )
        if type(self.selected_use_roots) is not tuple or any(type(item) is not str for item in self.selected_use_roots):
            raise TypeError(
                "FinlandExactSourceTopologyRequest.selected_use_roots must be deeply immutable tuple[str, ...]"
            )
        if type(self.read_bindings) is not tuple or any(
            type(item) is not FinlandBaseSourceReadBinding for item in self.read_bindings
        ):
            raise TypeError(
                "FinlandExactSourceTopologyRequest.read_bindings must be deeply immutable tuple[FinlandBaseSourceReadBinding, ...]"
            )
        if type(self.owned_byte_rows) is not tuple or any(
            type(item) is not FinlandOwnedSourceByteRow for item in self.owned_byte_rows
        ):
            raise TypeError(
                "FinlandExactSourceTopologyRequest.owned_byte_rows must be deeply immutable tuple[FinlandOwnedSourceByteRow, ...]"
            )
        if (
            self.bss_source_set_root is not None
            and type(self.bss_source_set_root) is not str
            or type(self.bss_outcome) is not BaseSourceSetOutcome
            or any(
                type(value) is not str
                for value in (
                    self.profile_id,
                    self.tip_pin,
                    self.work_id,
                    self.parser_freeze_policy_id,
                    self.bss_request_root,
                    self.bss_account_root,
                    self.bss_claim_root,
                    self.request_root,
                )
            )
            or (type(self.inherited_bss_gap) is not bool)
        ):
            raise TypeError("FinlandExactSourceTopologyRequest requires exact immutable fields")
        for use in self.selected_uses:
            _require_immutable_selected_use(use)
        for binding in self.read_bindings:
            _require_immutable_read_binding(binding)


def _require_immutable_selected_use(value: FinlandSelectedBaseSourceUse) -> None:
    if type(value) is not FinlandSelectedBaseSourceUse:
        raise TypeError("FinlandSelectedBaseSourceUse must be exact for topology reuse")
    if type(value.role) is not BaseSourceRole:
        raise TypeError("FinlandSelectedBaseSourceUse.role must be deeply immutable BaseSourceRole")
    if any(
        type(value) is not str
        for value in (
            value.work_id,
            value.revision_id,
            value.content_digest,
            value.expression_language,
            value.selected_use_root,
        )
    ):
        raise TypeError("FinlandSelectedBaseSourceUse requires exact str fields")


def _require_immutable_read_binding(value: FinlandBaseSourceReadBinding) -> None:
    if type(value) is not FinlandBaseSourceReadBinding:
        raise TypeError("FinlandBaseSourceReadBinding must be exact for topology reuse")
    if type(value.role) is not BaseSourceRole:
        raise TypeError("FinlandBaseSourceReadBinding.role must be deeply immutable BaseSourceRole")
    if value.observed_digest is not None and type(value.observed_digest) is not str:
        raise TypeError("FinlandBaseSourceReadBinding.observed_digest must be deeply immutable str | None")
    if any(
        type(value) is not str
        for value in (
            value.expected_digest,
            value.pairing_group,
        )
    ):
        raise TypeError("FinlandBaseSourceReadBinding requires exact str fields")
    if type(value.abridged_gap_marker_present) is not bool:
        raise TypeError("FinlandBaseSourceReadBinding.abridged_gap_marker_present must be an exact bool")


def owned_byte_row_leaf(row: FinlandOwnedSourceByteRow) -> str:
    return leaf_hash(
        "fi.exact_source_topology.owned_byte_row",
        {
            "revision_id": row.revision_id,
            "observed_content_digest": row.observed_content_digest,
            "expected_content_digest": row.expected_content_digest,
            "selected_use_roots_root": set_root(
                "fi.exact_source_topology.owned_byte_row.uses",
                row.selected_use_roots,
            ),
            # Bind actual bytes via content digest only in the root — bytes
            # themselves remain on the sealed request carrier.
            "byte_binding_digest": content_digest_witness(row.owned_bytes).digest,
        },
    )


def selected_use_record_leaf(use: FinlandSelectedBaseSourceUse) -> str:
    return leaf_hash(
        "fi.exact_source_topology.selected_use_record",
        {
            "role": str(use.role),
            "work_id": use.work_id,
            "revision_id": use.revision_id,
            "content_digest": use.content_digest,
            "expression_language": use.expression_language,
            "selected_use_root": use.selected_use_root,
        },
    )


def exact_source_topology_request_root(
    *,
    profile_id: str,
    tip_pin: str,
    work_id: str,
    parser_freeze_policy_id: str,
    bss_request_root: str,
    bss_account_root: str,
    bss_claim_root: str,
    bss_source_set_root: str | None,
    bss_outcome: BaseSourceSetOutcome,
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
    selected_use_roots: tuple[str, ...],
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
    owned_byte_rows: tuple[FinlandOwnedSourceByteRow, ...],
    inherited_bss_gap: bool,
) -> str:
    binding_leaves = [
        leaf_hash(
            "fi.exact_source_topology.read_binding",
            {
                "role": str(binding.role),
                "expected_digest": binding.expected_digest,
                "observed_digest": binding.observed_digest,
                "abridged_gap_marker_present": binding.abridged_gap_marker_present,
                "pairing_group": binding.pairing_group,
            },
        )
        for binding in read_bindings
    ]
    return leaf_hash(
        "fi.exact_source_topology.request",
        {
            "profile_id": profile_id,
            "tip_pin": tip_pin,
            "work_id": work_id,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "bss_request_root": bss_request_root,
            "bss_account_root": bss_account_root,
            "bss_claim_root": bss_claim_root,
            "bss_source_set_root": bss_source_set_root,
            "bss_outcome": str(bss_outcome),
            "selected_uses_root": set_root(
                "fi.exact_source_topology.request.selected_uses",
                (selected_use_record_leaf(use) for use in selected_uses),
            ),
            "selected_use_roots_root": set_root(
                "fi.exact_source_topology.request.uses",
                selected_use_roots,
            ),
            "read_bindings_root": set_root(
                "fi.exact_source_topology.request.reads",
                binding_leaves,
            ),
            "owned_byte_rows_root": set_root(
                "fi.exact_source_topology.request.bytes",
                (owned_byte_row_leaf(row) for row in owned_byte_rows),
            ),
            "inherited_bss_gap": inherited_bss_gap,
        },
    )


def make_owned_byte_row(
    *,
    revision_id: str,
    owned_bytes: bytes,
    expected_content_digest: str,
    selected_use_roots: tuple[str, ...],
) -> FinlandOwnedSourceByteRow:
    observed = content_digest_witness(owned_bytes).digest
    return FinlandOwnedSourceByteRow(
        revision_id=revision_id,
        owned_bytes=bytes(owned_bytes),
        observed_content_digest=observed,
        expected_content_digest=expected_content_digest,
        selected_use_roots=selected_use_roots,
    )


def selected_revisions_from_uses(
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
) -> tuple[str, ...]:
    """Distinct selected revision ids in first-seen order (no surrogates)."""
    seen: dict[str, None] = {}
    for use in selected_uses:
        seen.setdefault(use.revision_id, None)
    return tuple(seen)


def uses_for_revision(
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
    revision_id: str,
) -> tuple[FinlandSelectedBaseSourceUse, ...]:
    return tuple(use for use in selected_uses if use.revision_id == revision_id)


def make_exact_source_topology_request(
    *,
    tip_pin: str,
    bss_computation: FinlandBaseSourceSetComputation,
    owned_bytes_by_revision: dict[str, bytes] | None = None,
    profile_id: str = FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    parser_freeze_policy_id: str = FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
) -> FinlandExactSourceTopologyRequest:
    """Seal a topology request from a fixed BSS computation + owned bytes.

    Retains canonical selected-use records. Does not recompute BSS roles.
    Digests are observed via ``content_digest_witness`` on supplied bytes.
    """
    bss_request = bss_computation.request
    owned_bytes_by_revision = owned_bytes_by_revision or {}
    selected_uses = bss_request.selected_uses
    selected_use_roots = tuple(use.selected_use_root for use in selected_uses)

    rows: list[FinlandOwnedSourceByteRow] = []
    by_revision: dict[str, list[FinlandSelectedBaseSourceUse]] = {}
    for use in selected_uses:
        by_revision.setdefault(use.revision_id, []).append(use)
    for revision_id, uses in by_revision.items():
        raw = owned_bytes_by_revision.get(revision_id)
        if raw is None:
            continue
        expected = uses[0].content_digest
        rows.append(
            make_owned_byte_row(
                revision_id=revision_id,
                owned_bytes=raw,
                expected_content_digest=expected,
                selected_use_roots=tuple(use.selected_use_root for use in uses),
            )
        )
    unresolved_digest = bss_request.unresolved_owned_digest
    unresolved_revision = bss_request.unresolved_owned_revision_id
    if (
        not selected_uses
        and unresolved_digest is not None
        and unresolved_revision is not None
        and len(owned_bytes_by_revision) == 1
    ):
        revision_id, raw = next(iter(owned_bytes_by_revision.items()))
        if (
            revision_id == unresolved_revision
            and content_digest_witness(raw).digest == unresolved_digest
        ):
            rows.append(
                make_owned_byte_row(
                    revision_id=revision_id,
                    owned_bytes=raw,
                    expected_content_digest=unresolved_digest,
                    selected_use_roots=(),
                )
            )

    inherited_bss_gap = (
        bss_computation.outcome is not BaseSourceSetOutcome.PRODUCED
        or bss_computation.source_set_root is None
        or any(
            binding.abridged_gap_marker_present
            for binding in bss_request.read_bindings
        )
    )

    request_root = exact_source_topology_request_root(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=bss_request.work_id,
        parser_freeze_policy_id=parser_freeze_policy_id,
        bss_request_root=bss_request.request_root,
        bss_account_root=bss_computation.account.account_root,
        bss_claim_root=bss_computation.claim_root,
        bss_source_set_root=bss_computation.source_set_root,
        bss_outcome=bss_computation.outcome,
        selected_uses=selected_uses,
        selected_use_roots=selected_use_roots,
        read_bindings=bss_request.read_bindings,
        owned_byte_rows=tuple(rows),
        inherited_bss_gap=inherited_bss_gap,
    )
    return FinlandExactSourceTopologyRequest(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=bss_request.work_id,
        parser_freeze_policy_id=parser_freeze_policy_id,
        bss_request_root=bss_request.request_root,
        bss_account_root=bss_computation.account.account_root,
        bss_claim_root=bss_computation.claim_root,
        bss_source_set_root=bss_computation.source_set_root,
        bss_outcome=bss_computation.outcome,
        selected_uses=selected_uses,
        selected_use_roots=selected_use_roots,
        read_bindings=bss_request.read_bindings,
        owned_byte_rows=tuple(rows),
        inherited_bss_gap=inherited_bss_gap,
        request_root=request_root,
    )
