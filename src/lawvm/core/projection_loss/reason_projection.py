"""Declared projection of LawVM's closed unresolved-reason vocabulary onto a consumer vocabulary.

:class:`~lawvm.core.source_document.disposition.UnresolvedReason` is LawVM's closed escalation
vocabulary. A consumer that speaks a DIFFERENT reason vocabulary cannot accept those tokens as
they are, so the producer DECLARES, for every member, the token that consumer accepts
(:class:`ReasonProjection`).

A member is lossless exactly when the target token IS the LawVM token. Any other target drops a
LawVM distinction, so the projection must declare it (``collapsed``) and the precise reason is
then conserved by a
:class:`~lawvm.core.projection_loss.receipt.ProjectionLossReceipt` that names both roots and
retains the exact-source locator. Construction refuses a silently lossy entry AND a declared
collapse that drops nothing, so a projection cannot be quietly narrowed in either direction.

The carrier owns no consumer vocabulary of its own: the target schema, its token dimension and
the mapping version are declared by whoever projects. Receipts are evidence and never authorize
replay or mutation.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from lawvm.core.projection_loss.receipt import (
    CollapsedDistinction,
    ProjectionLossError,
    ProjectionLossReceipt,
    ReversibilityClass,
    assert_lossy_projection_conserved,
    mint_projection_loss_receipt,
    projection_loss_receipts_root,
)
from lawvm.core.source_document.disposition import UnresolvedReason
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.roots import leaf_hash

__all__ = ["ReasonProjection"]

#: The LawVM-side reason vocabulary this carrier projects FROM (a fixed core identity).
SOURCE_SCHEMA: Final[str] = "lawvm.unresolved_reason.v1"
#: The receipt dimension that names a precise LawVM reason.
SOURCE_DIMENSION: Final[str] = "lawvm_unresolved_reason"
#: The receipt dimension reporting that the target cannot name the exact LawVM member.
OMITTED_DIMENSION: Final[str] = "lawvm_unresolved_reason_exact_member"

_TOKEN_DOMAIN: Final[str] = "projection_loss_reason_token"


def _text(value: str, field_name: str) -> str:
    if type(value) is not str:
        raise ProjectionLossError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip() or not value:
        raise ProjectionLossError(f"{field_name} must be non-empty stripped NFC text")
    return value


def _reason_root(schema: str, value: str) -> str:
    return leaf_hash(_TOKEN_DOMAIN, {"schema": schema, "value": value})


def _locator(reason: UnresolvedReason) -> str:
    return f"lawvm.unresolved_reason:{reason.value}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReasonProjection:
    """A declared, total projection of :class:`UnresolvedReason` onto a target vocabulary.

    ``tokens`` is the DECLARATION: one ``(lawvm_reason, target_token)`` pair per closed
    :class:`UnresolvedReason` member, in vocabulary order. ``collapsed`` names the members whose
    target token differs from the LawVM token, i.e. the members the target cannot state exactly;
    each of them owes a projection-loss receipt. Both directions are validated in
    ``__post_init__`` (validation only — nothing is rewritten).
    """

    target_schema: str
    target_dimension: str
    mapping_version: str
    tokens: tuple[tuple[str, str], ...]
    collapsed: frozenset[str]

    def __post_init__(self) -> None:
        _text(self.target_schema, "target_schema")
        _text(self.target_dimension, "target_dimension")
        _text(self.mapping_version, "mapping_version")
        if type(self.tokens) is not tuple:
            raise ProjectionLossError("tokens must be exactly tuple[tuple[str, str], ...]")
        if type(self.collapsed) is not frozenset:
            raise ProjectionLossError("collapsed must be exactly frozenset[str]")

        declared: dict[str, str] = {}
        for entry in self.tokens:
            if type(entry) is not tuple or len(entry) != 2:
                raise ProjectionLossError("tokens entries must be (reason, target_token) pairs")
            reason, target = entry
            _text(target, f"target token for {reason!r}")
            if reason in declared:
                raise ProjectionLossError(f"source reason {reason!r} is declared twice")
            declared[reason] = target

        members = {member.value for member in UnresolvedReason}
        missing = sorted(members - set(declared))
        if missing:
            raise ProjectionLossError(f"projection is not total; no token for {missing}")
        foreign = sorted(set(declared) - members)
        if foreign:
            raise ProjectionLossError(f"projection names non-member reasons {foreign}")

        stray = sorted(self.collapsed - set(declared))
        if stray:
            raise ProjectionLossError(
                f"declared collapse(s) {stray} are not projected source reasons"
            )
        for reason, target in sorted(declared.items()):
            drops_distinction = target != reason
            is_declared = reason in self.collapsed
            if drops_distinction and not is_declared:
                raise ProjectionLossError(
                    f"reason {reason!r} -> {target!r} drops the LawVM distinction without a "
                    "declared collapse (silent loss)"
                )
            if is_declared and not drops_distinction:
                raise ProjectionLossError(
                    f"reason {reason!r} -> {target!r} declares a collapse that drops no distinction"
                )

    def token(self, reason: UnresolvedReason) -> str:
        """The target-vocabulary token for ``reason``."""
        if not isinstance(reason, UnresolvedReason):
            raise ProjectionLossError("reason must be an UnresolvedReason member")
        for source, target in self.tokens:
            if source == reason.value:
                return target
        raise ProjectionLossError(f"no token projected for reason {reason.value!r}")

    def receipt(self, reason: UnresolvedReason) -> ProjectionLossReceipt | None:
        """The projection-loss receipt a collapsed ``reason`` owes; ``None`` when exact."""
        target = self.token(reason)
        if reason.value not in self.collapsed:
            return None
        return mint_projection_loss_receipt(
            source_schema=SOURCE_SCHEMA,
            source_root=_reason_root(SOURCE_SCHEMA, reason.value),
            target_schema=self.target_schema,
            target_root=_reason_root(self.target_schema, target),
            omitted_dimensions=(OMITTED_DIMENSION,),
            collapsed_distinctions=(
                CollapsedDistinction(
                    source_dimension=SOURCE_DIMENSION,
                    source_value=reason.value,
                    target_dimension=self.target_dimension,
                    target_value=target,
                ),
            ),
            mapping_version=self.mapping_version,
            reversibility_class=ReversibilityClass.RECOVERABLE_FROM_LOCATOR,
            retained_exact_source_locator=_locator(reason),
        )

    def assert_conserved(self, reason: UnresolvedReason) -> ProjectionLossReceipt | None:
        """Require the receipt a collapsed ``reason`` owes; refuse silent loss."""
        receipt = self.receipt(reason)
        assert_lossy_projection_conserved(
            claimed_lossy=receipt is not None,
            receipts=() if receipt is None else (receipt,),
            subject_locator=_locator(reason),
        )
        return receipt

    def project(self, reason: UnresolvedReason) -> str:
        """``reason`` as its target token, with any collapse conserved by its receipt."""
        self.assert_conserved(reason)
        return self.token(reason)

    def receipts(self, reasons: Iterable[UnresolvedReason]) -> tuple[ProjectionLossReceipt, ...]:
        """Unique receipts for ``reasons``, ordered by receipt id (permutation-stable)."""
        receipts: dict[str, ProjectionLossReceipt] = {}
        for reason in reasons:
            receipt = self.receipt(reason)
            if receipt is not None:
                receipts[receipt.receipt_id] = receipt
        return tuple(sorted(receipts.values(), key=lambda item: item.receipt_id))

    def receipts_root(self, reasons: Iterable[UnresolvedReason]) -> str:
        """Permutation-stable root over :meth:`receipts`."""
        return projection_loss_receipts_root(self.receipts(reasons))
