"""Typed projection-loss receipts for lossy public projections.

Pro 21e §24 requires every lossy projection to state:

* source schema/root;
* target schema/root;
* omitted dimensions;
* collapsed distinctions;
* mapping version;
* reversibility class;
* retained exact-source locator.

A receipt is evidence only.  It never authorizes mutation or replay.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, set_root

PROJECTION_LOSS_PROTOCOL_ID: Final[str] = "lawvm.projection_loss.protocol.v1"
SCHEMA_PROJECTION_LOSS_RECEIPT: Final[str] = (
    "lawvm.projection_loss.receipt.internal.v0"
)
PROJECTION_LOSS_MAPPING_VERSION: Final[str] = "lawvm.projection_loss.mapping.v1"

_RECEIPT_DOMAIN: Final[str] = "projection_loss_receipt"
_RESIDUAL_DOMAIN: Final[str] = "projection_loss_residual"
_RECEIPTS_ROOT_DOMAIN: Final[str] = "projection_loss_receipts"


class ProjectionLossError(ValueError):
    """Malformed projection-loss receipt or conservation failure."""


class ReversibilityClass(StrEnum):
    """Whether the projection can recover the omitted source distinction."""

    LOSSLESS = "lossless"
    RECOVERABLE_FROM_LOCATOR = "recoverable_from_locator"
    IRREVERSIBLE = "irreversible"


class ProjectionLossResidualCode(StrEnum):
    """Closed residuals for silent or incomplete projection-loss accounting."""

    SILENT_LOSS = "silent_loss"
    MISSING_RECEIPT = "missing_receipt"
    RECEIPT_ROOT_MISMATCH = "receipt_root_mismatch"
    EMPTY_LOSS_CLAIM = "empty_loss_claim"
    LOCATOR_MISSING = "locator_missing"


def _text(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise ProjectionLossError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip() or not value:
        raise ProjectionLossError(f"{field_name} must be non-empty stripped NFC text")
    return value


def _hash(value: JsonValue, field_name: str) -> str:
    text = _text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise ProjectionLossError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise ProjectionLossError(f"{field_name} has non-hex digest text") from exc
    return text


def _texts(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise ProjectionLossError(f"{field_name} must be exactly tuple[str, ...]")
    normalized = tuple(
        _text(item, f"{field_name}[{index}]") for index, item in enumerate(values)
    )
    if len(normalized) != len(set(normalized)):
        raise ProjectionLossError(f"{field_name} must not contain duplicates")
    return tuple(sorted(normalized))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CollapsedDistinction:
    """One named source distinction collapsed into a coarser target token."""

    source_dimension: str
    source_value: str
    target_dimension: str
    target_value: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "source_dimension", _text(self.source_dimension, "source_dimension")
        )
        object.__setattr__(self, "source_value", _text(self.source_value, "source_value"))
        object.__setattr__(
            self, "target_dimension", _text(self.target_dimension, "target_dimension")
        )
        object.__setattr__(self, "target_value", _text(self.target_value, "target_value"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "source_dimension": self.source_dimension,
            "source_value": self.source_value,
            "target_dimension": self.target_dimension,
            "target_value": self.target_value,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProjectionLossReceipt:
    """Machine-readable account of one lossy projection step."""

    source_schema: str
    source_root: str
    target_schema: str
    target_root: str
    omitted_dimensions: tuple[str, ...]
    collapsed_distinctions: tuple[CollapsedDistinction, ...]
    mapping_version: str
    reversibility_class: ReversibilityClass
    retained_exact_source_locator: str
    receipt_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_schema", _text(self.source_schema, "source_schema"))
        object.__setattr__(self, "source_root", _hash(self.source_root, "source_root"))
        object.__setattr__(self, "target_schema", _text(self.target_schema, "target_schema"))
        object.__setattr__(self, "target_root", _hash(self.target_root, "target_root"))
        object.__setattr__(
            self,
            "omitted_dimensions",
            _texts(self.omitted_dimensions, "omitted_dimensions"),
        )
        if type(self.collapsed_distinctions) is not tuple:
            raise ProjectionLossError(
                "collapsed_distinctions must be exactly tuple[CollapsedDistinction, ...]"
            )
        collapses = tuple(self.collapsed_distinctions)
        for item in collapses:
            if type(item) is not CollapsedDistinction:
                raise ProjectionLossError(
                    "collapsed_distinctions members must be CollapsedDistinction"
                )
        object.__setattr__(self, "collapsed_distinctions", collapses)
        object.__setattr__(
            self, "mapping_version", _text(self.mapping_version, "mapping_version")
        )
        if not isinstance(self.reversibility_class, ReversibilityClass):
            raise ProjectionLossError(
                "reversibility_class must be ReversibilityClass"
            )
        object.__setattr__(
            self,
            "retained_exact_source_locator",
            _text(
                self.retained_exact_source_locator,
                "retained_exact_source_locator",
            ),
        )
        if (
            not self.omitted_dimensions
            and not self.collapsed_distinctions
            and self.reversibility_class is not ReversibilityClass.LOSSLESS
        ):
            raise ProjectionLossError(
                "lossy receipts must name omitted dimensions or collapsed distinctions"
            )
        if self.reversibility_class is ReversibilityClass.LOSSLESS and (
            self.omitted_dimensions or self.collapsed_distinctions
        ):
            raise ProjectionLossError(
                "lossless receipts must not claim omitted or collapsed distinctions"
            )
        object.__setattr__(
            self, "receipt_id", leaf_hash(_RECEIPT_DOMAIN, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PROJECTION_LOSS_RECEIPT,
            "protocol_id": PROJECTION_LOSS_PROTOCOL_ID,
            "source_schema": self.source_schema,
            "source_root": self.source_root,
            "target_schema": self.target_schema,
            "target_root": self.target_root,
            "omitted_dimensions": list(self.omitted_dimensions),
            "collapsed_distinctions": [
                item.to_canonical_dict() for item in self.collapsed_distinctions
            ],
            "mapping_version": self.mapping_version,
            "reversibility_class": self.reversibility_class.value,
            "retained_exact_source_locator": self.retained_exact_source_locator,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "receipt_id": self.receipt_id}

    @property
    def is_lossy(self) -> bool:
        return self.reversibility_class is not ReversibilityClass.LOSSLESS


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProjectionLossResidual:
    """Typed residual when a lossy projection lacks a conserved receipt."""

    code: ProjectionLossResidualCode
    detail: str
    subject_locator: str
    residual_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, ProjectionLossResidualCode):
            raise ProjectionLossError("code must be ProjectionLossResidualCode")
        object.__setattr__(self, "detail", _text(self.detail, "detail"))
        object.__setattr__(
            self, "subject_locator", _text(self.subject_locator, "subject_locator")
        )
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                _RESIDUAL_DOMAIN,
                {
                    "schema": "lawvm.projection_loss.residual.internal.v0",
                    "code": self.code.value,
                    "detail": self.detail,
                    "subject_locator": self.subject_locator,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.projection_loss.residual.internal.v0",
            "code": self.code.value,
            "detail": self.detail,
            "subject_locator": self.subject_locator,
            "residual_id": self.residual_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def mint_projection_loss_receipt(
    *,
    source_schema: str,
    source_root: str,
    target_schema: str,
    target_root: str,
    omitted_dimensions: Sequence[str] = (),
    collapsed_distinctions: Sequence[CollapsedDistinction] = (),
    mapping_version: str = PROJECTION_LOSS_MAPPING_VERSION,
    reversibility_class: ReversibilityClass,
    retained_exact_source_locator: str,
) -> ProjectionLossReceipt:
    """Mint one projection-loss receipt; validation lives on the carrier."""

    return ProjectionLossReceipt(
        source_schema=source_schema,
        source_root=source_root,
        target_schema=target_schema,
        target_root=target_root,
        omitted_dimensions=tuple(omitted_dimensions),
        collapsed_distinctions=tuple(collapsed_distinctions),
        mapping_version=mapping_version,
        reversibility_class=reversibility_class,
        retained_exact_source_locator=retained_exact_source_locator,
    )


def projection_loss_receipts_root(receipts: Iterable[ProjectionLossReceipt]) -> str:
    """Permutation-stable root over a receipt set."""

    ordered = tuple(sorted({receipt.receipt_id for receipt in receipts}))
    return set_root(_RECEIPTS_ROOT_DOMAIN, ordered)


def assert_lossy_projection_conserved(
    *,
    claimed_lossy: bool,
    receipts: Sequence[ProjectionLossReceipt],
    subject_locator: str,
) -> None:
    """Fail loud when a lossy projection claim lacks a matching receipt.

    Strongest silent-loss falsifier for the shared protocol: a public
    projection that drops a semantic distinction must not proceed as if
    lossless merely because no receipt was attached.
    """

    locator = _text(subject_locator, "subject_locator")
    if type(receipts) is not tuple and not isinstance(receipts, list):
        raise ProjectionLossError("receipts must be a sequence of ProjectionLossReceipt")
    typed = tuple(receipts)
    for receipt in typed:
        if type(receipt) is not ProjectionLossReceipt:
            raise ProjectionLossError("receipts must contain ProjectionLossReceipt only")
    lossy_receipts = tuple(receipt for receipt in typed if receipt.is_lossy)
    if claimed_lossy and not lossy_receipts:
        residual = ProjectionLossResidual(
            code=ProjectionLossResidualCode.SILENT_LOSS,
            detail=(
                "lossy projection claimed without a projection-loss receipt; "
                "silent distinction loss is forbidden"
            ),
            subject_locator=locator,
        )
        raise ProjectionLossError(
            f"{residual.code.value}: {residual.detail} "
            f"(subject={residual.subject_locator!r}; residual_id={residual.residual_id})"
        )
    if not claimed_lossy and lossy_receipts:
        raise ProjectionLossError(
            "non-lossy projection claim carries lossy projection-loss receipts"
        )
