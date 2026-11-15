"""Core IR carriers for legal replay and JSON-safe projections."""

import datetime as dt
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, Literal, final, override
from collections.abc import Callable, Mapping, Sequence

from typing import TYPE_CHECKING

from lawvm.contracts import WireValue
from lawvm.core.frozen_values import FrozenDict, _jsonable_value, freeze_mapping
from lawvm.core.insert_order import InsertOrder
from lawvm.core.provenance import OperationSource
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.scope_confidence import ScopeConfidence, coerce_scope_confidence
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    # ``execution_authorization`` transitively imports ``core.ir`` (via
    # ``phase_result`` → ``effect_lifecycle``), so importing it at module scope
    # is a circular import. The ``ExecutionAuthorization`` rider on
    # ``LegalOperation`` is therefore a TYPE_CHECKING-only annotation; the
    # runtime typed-carrier validation in ``__post_init__`` lazy-imports the
    # class (the ``provenance.MigrationEvent`` precedent for the same cycle).
    from lawvm.core.execution_authorization import ExecutionAuthorization
    from lawvm.core.parse_witness import ParseWitness
    from lawvm.core.range_migration import RangeMigrationSpec

PROVISION_VERSION_DATE_RULE_ID = "core.provision_version.date_shape_v1"
PROVISION_TIMELINE_CARRIER_RULE_ID = "core.provision_timeline.carrier_shape_v1"
PROVISION_TIMELINE_CHRONOLOGICAL_SUCCESSOR_RULE_ID = (
    "core.provision_timeline.chronological_successor_v1"
)
LEGAL_ADDRESS_IDENTITY_PROJECTION_RULE_ID = (
    "core.legal_address.identity_projection_scalars_v1"
)
TIMELINE_SNAPSHOT_OWNERSHIP_VALUES = frozenset(
    {
        "complete_subtree",
        "sparse_overlay",
        "node_only",
        "tombstone",
        "unresolved",
    }
)
# Explicit non-executable LegalOperation lane.  This compile-local evidence is
# consumed only by intrinsic occurrence identity and must never enter the
# closed mutation/execution projection used by the committed replay core.
LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS = frozenset(
    {"producer_occurrence_derivation"}
)
_PROVISION_VERSION_DATE_RE = compile_classifier_regex(
    r"^\d{4}-\d{2}-\d{2}$",
    classifier_id="core.ir.provision_version_date",
    enable_prefilter=False,
)
_BASE_DATE_SENTINEL = "0000-00-00"

def _validate_provision_version_date(
    value: str,
    *,
    field: str,
    required: bool = False,
    allow_base_sentinel: bool = False,
) -> None:
    """Validate one temporal carrier before it can enter legal state.

    ``ProvisionVersion`` dates are compared lexically by the timeline
    selectors, so accepting a malformed non-empty string would silently turn
    source-pathology into temporal authority.  The base timeline uses the
    explicit ``0000-00-00`` sentinel for a pre-commencement state; it remains
    accepted only on the fields that can represent that state, never as an
    expiry bound.
    """
    if type(value) is not str:
        raise TypeError(
            f"{PROVISION_VERSION_DATE_RULE_ID}: ProvisionVersion.{field} "
            f"must be a string, got {type(value).__name__}"
        )
    if not value:
        if required:
            raise ValueError(
                f"{PROVISION_VERSION_DATE_RULE_ID}: ProvisionVersion.{field} "
                "must be a non-empty YYYY-MM-DD date"
            )
        return
    if allow_base_sentinel and value == _BASE_DATE_SENTINEL:
        return
    if not _PROVISION_VERSION_DATE_RE.fullmatch(value):
        raise ValueError(
            f"{PROVISION_VERSION_DATE_RULE_ID}: ProvisionVersion.{field} "
            "must be an exact YYYY-MM-DD date"
        )
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{PROVISION_VERSION_DATE_RULE_ID}: ProvisionVersion.{field} "
            "must be a real calendar date"
        ) from exc


@dataclass(frozen=True, slots=True, match_args=False)
class LegalAddress:
    """Jurisdiction-agnostic address for a legal structure element.

    ``ordinals`` is an OPTIONAL disambiguator for the (defective-but-enacted)
    case where a statute carries DUPLICATE labels at one level, so a ``(kind,
    label)`` path element does not uniquely name a slot. It is a *sparse* tuple
    of ``(path_index, ordinal)`` pairs: for path element ``path_index`` the
    resolver selects the ``ordinal``-th occurrence of that ``(kind, label)``
    among its siblings (1-indexed, per the US phrasing "the second paragraph
    (1)"). Path elements not named in ``ordinals`` resolve exactly as today
    (first match). The default empty tuple means "no ordinal on any element",
    which is byte-identical to the pre-ordinal ``LegalAddress``: ``path`` stays a
    plain ``Tuple[Tuple[str, str], ...]`` (every existing ``for kind, label in
    addr.path`` unpacking, comparison, and JSON projection is unchanged), and an
    ordinal-free address equals and serializes exactly as before. The field
    participates in equality/hash, so two addresses that differ only in an
    ordinal are distinct. See FABLE_UNIVERSAL_ALGEBRA §5.4.

    ``root`` is the OPTIONAL address-root COMPARTMENT selector (§1 "the address
    space has multiple roots (body, supplements/annexes/bilagor, schedules)";
    §4.2 item 6 "Compartments … genuine address-space structure"; §5.3 / §7
    delta #6 the SE-bilaga leak). The universal legal state ``Σ`` has multiple
    address roots — a statute ``body`` plus a tuple of ``supplements`` (SE
    bilaga / EU annexes / UK schedules) — and WHICH root an op targets is a
    property of the ADDRESS, not something to be re-derived from a leaf-kind
    sniff in each frontend's grafter. ``root=None`` (the default) names the
    statute ``body`` — the current, ubiquitous case — so an ordinary body
    address is byte-identical to the pre-compartment ``LegalAddress`` (equality,
    hash, ``__str__``, and the effect-graph wire projection all ignore a ``None``
    root). A non-``None`` ``root`` (e.g. ``"supplements"``) names a first-class
    compartment root, so the resolver dispatches to ``IRStatute.supplements``
    UNIFORMLY (REPLACE/INSERT/REPEAL-in-annex is ordinary resolution) instead of
    a bespoke grafter branch. Like ``ordinals`` it participates in equality/hash
    so a body address and an otherwise-identical supplements address are
    distinct. See FABLE_UNIVERSAL_ALGEBRA §5.3 / §7 delta #6.
    """

    path: tuple[tuple[str, str], ...]
    special: FacetKind | None = None
    ordinals: tuple[tuple[int, int], ...] = ()
    root: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", tuple(self.path))
        for i, (kind, _label) in enumerate(self.path):
            if not kind:
                raise ValueError(f"LegalAddress path element {i} has empty kind: {self.path!r}")
        object.__setattr__(self, "ordinals", tuple(self.ordinals))
        depth = len(self.path)
        seen_indices: set[int] = set()
        for pair in self.ordinals:
            index, ordinal = pair
            if not (0 <= index < depth):
                raise ValueError(
                    f"LegalAddress ordinal index {index} out of range for path of depth "
                    f"{depth}: {self.ordinals!r}"
                )
            if ordinal < 1:
                raise ValueError(
                    f"LegalAddress ordinal at index {index} must be 1-indexed (>= 1), got {ordinal}"
                )
            if index in seen_indices:
                raise ValueError(
                    f"LegalAddress ordinal index {index} appears more than once: {self.ordinals!r}"
                )
            seen_indices.add(index)
        # The compartment root selector is either the ``None`` body default or a
        # non-empty root-kind string (fail loud on a blank string, which would
        # silently masquerade as a distinct-from-body root — §1.10). Core stores
        # the root kind but never enumerates jurisdiction root vocabularies here
        # (§2.3 core does not interpret frontend-local values): any non-empty
        # string is a well-formed compartment name; the resolver profile decides
        # which roots exist.
        if self.root is not None and not self.root:
            raise ValueError("LegalAddress root, when set, must be a non-empty compartment name")

    def ordinal_at(self, index: int) -> int | None:
        """Return the 1-indexed ordinal disambiguator for path element ``index``.

        ``None`` when the element carries no ordinal (resolve to the first match
        — the pre-ordinal behavior). Ordinal-free addresses always return
        ``None`` for every index.
        """

        for pair_index, ordinal in self.ordinals:
            if pair_index == index:
                return ordinal
        return None

    def root_kind(self) -> str | None:
        """Return the compartment root selector (``None`` for the statute body).

        A non-``None`` value names a first-class address-root compartment (SE
        bilaga / EU annex / UK schedule) that the resolver dispatches to instead
        of ``body``. See ``root`` and FABLE_UNIVERSAL_ALGEBRA §5.3.
        """

        return self.root

    def depth(self) -> int:
        return len(self.path)

    def parent(self) -> LegalAddress | None:
        if len(self.path) <= 1:
            return None
        # Preserve any ancestor ordinals (the dropped leaf's ordinal, at index
        # ``len(path) - 1``, cannot survive and is elided). Ordinal-free
        # addresses keep the empty tuple, so the parent is byte-identical.
        parent_depth = len(self.path) - 1
        parent_ordinals = tuple(
            (index, ordinal) for index, ordinal in self.ordinals if index < parent_depth
        )
        # The compartment root is a property of the whole address (which of the
        # state's roots it lives under), so the parent stays in the same
        # compartment. ``None`` (body) is preserved as ``None`` → byte-identical.
        return LegalAddress(path=self.path[:-1], ordinals=parent_ordinals, root=self.root)

    def has_prefix(self, prefix: "LegalAddress") -> bool:  # pep649-forward-ref: runtime-name / icontract
        """Return True when ``prefix`` matches this address path and facet."""

        if self.root != prefix.root:
            return False
        if not self.has_path_prefix(prefix):
            return False
        if prefix.special:
            if prefix.special != self.special:
                return False
        return all(
            self.ordinal_at(index) == prefix.ordinal_at(index)
            for index in range(len(prefix.path))
        )

    def has_path_prefix(self, prefix: "LegalAddress | tuple[tuple[str, str], ...]") -> bool:  # pep649-forward-ref: runtime-name / icontract
        """Return True when ``prefix`` matches this address path, ignoring facets."""

        prefix_path = prefix.path if isinstance(prefix, LegalAddress) else tuple(prefix)
        if len(prefix_path) > len(self.path):
            return False
        return self.path[: len(prefix_path)] == prefix_path

    def leaf_kind(self) -> str:
        return self.path[-1][0] if self.path else ""

    def leaf_label(self) -> str:
        return self.path[-1][1] if self.path else ""

    @override
    def __str__(self) -> str:
        parts = "/".join(f"{k}:{lbl}" for k, lbl in self.path)
        if self.special:
            parts += f"/{self.special}"
        # A compartment root prefixes the rendered address (``@supplements ...``)
        # ONLY when set; a body (``root=None``) address renders exactly as before.
        if self.root is not None:
            parts = f"@{self.root} {parts}"
        return parts


def require_exact_legal_address_projection(
    address: LegalAddress,
) -> LegalAddress:
    """Validate exact scalar species before an address enters identity bytes.

    ``LegalAddress`` remains a repo-wide compatibility carrier.  Identity
    projectors call this stricter boundary so equality-colliding values such as
    ``True`` and ``1`` cannot describe different canonical JSON while comparing
    equal as Python values.
    """

    rule_id = LEGAL_ADDRESS_IDENTITY_PROJECTION_RULE_ID
    if type(address) is not LegalAddress:
        raise TypeError(f"{rule_id}: address must be exactly LegalAddress")
    if type(address.path) is not tuple:
        raise TypeError(f"{rule_id}: LegalAddress.path must be an exact tuple")
    for index, part in enumerate(address.path):
        if type(part) is not tuple or len(part) != 2:
            raise TypeError(
                f"{rule_id}: LegalAddress.path[{index}] must be an exact pair"
            )
        kind, label = part
        if type(kind) is not str:
            raise TypeError(
                f"{rule_id}: LegalAddress.path[{index}].kind must be an exact str"
            )
        if type(label) is not str:
            raise TypeError(
                f"{rule_id}: LegalAddress.path[{index}].label must be an exact str"
            )
    if address.special is not None and type(address.special) is not FacetKind:
        raise TypeError(
            f"{rule_id}: LegalAddress.special must be exactly FacetKind or None"
        )
    if type(address.ordinals) is not tuple:
        raise TypeError(
            f"{rule_id}: LegalAddress.ordinals must be an exact tuple"
        )
    for index, pair in enumerate(address.ordinals):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(
                f"{rule_id}: LegalAddress.ordinals[{index}] must be an exact pair"
            )
        path_index, ordinal = pair
        if type(path_index) is not int:
            raise TypeError(
                f"{rule_id}: LegalAddress.ordinals[{index}].path_index "
                "must be an exact int"
            )
        if type(ordinal) is not int:
            raise TypeError(
                f"{rule_id}: LegalAddress.ordinals[{index}].ordinal "
                "must be an exact int"
            )
    if address.root is not None and type(address.root) is not str:
        raise TypeError(
            f"{rule_id}: LegalAddress.root must be an exact str or None"
        )
    return address


@dataclass(frozen=True, slots=True, match_args=False)
class ScopePredicate:
    """A condition on when or where a provision version or operation applies."""

    dimension: str
    includes: frozenset[str]

    def __post_init__(self) -> None:
        if not self.dimension:
            raise ValueError("ScopePredicate.dimension must be non-empty")
        object.__setattr__(
            self,
            "includes",
            frozenset(str(value) for value in self.includes if str(value)),
        )


class TextOccurrenceSelection(Enum):
    """Explicit match selection. Not a map of the legacy ``occurrence`` integer.

    Frontends do not share one Auto conversion. ``TextSelector.selection is
    None`` leaves the integer to that frontend's own interpreter. ``NTH`` reads
    ``occurrence`` as a 1-based ordinal. ``EACH``, ``FIRST``, and ``LAST`` do
    not consult the integer.
    """

    EACH = "each"
    FIRST = "first"
    LAST = "last"
    NTH = "nth"


@dataclass(frozen=True, slots=True, match_args=False)
class TextSelector:
    """Typed selector for text-level operations.

    ``occurrence`` is a legacy integer. UK, US, NZ, and Korea do not agree on
    what ``0`` and ``-1`` mean, so core does not convert it. ``selection`` is
    the explicit choice; when it is set, apply uses that and not a shared Auto
    map. ``occurrence_mode`` remains the older Auto/First/Last carrier and is
    not a substitute for ``selection``.
    """

    match_text: str
    occurrence: int = 0
    end_occurrence: int = 0
    # Optional second text anchor that BOUNDS the deletion on the right when the
    # op deletes from `match_text` THROUGH `end_match_text` (inclusive), rather
    # than from `match_text` to the end of the target node. Used by the US
    # bounded through-tail strike family: "striking 'OLD' and all that follows
    # through 'END' and inserting 'NEW'" deletes [OLD..END] then inserts NEW.
    # When ``None``, the existing single-anchor / last-occurrence semantics
    # (``occurrence``) apply unchanged, so this field is purely additive for
    # frontends that do not need it.
    end_match_text: str | None = None
    # Older Auto/First/Last carrier. It is not a shared map of ``occurrence``.
    # A frontend that already reads ``"Last"`` keeps that terminal-anchor
    # reading. ``selection`` is the explicit Each/First/Last/Nth choice.
    occurrence_mode: Literal["Auto", "First", "Last"] = "Auto"
    # Explicit selection. None means the frontend's legacy integer interpreter.
    selection: TextOccurrenceSelection | None = None

    def __post_init__(self) -> None:
        if not self.match_text:
            raise ValueError("TextSelector.match_text must be non-empty")
        if self.occurrence < -1:
            raise ValueError("TextSelector.occurrence must be >= -1")
        if self.end_occurrence < 0:
            raise ValueError("TextSelector.end_occurrence must be >= 0")
        if self.occurrence_mode not in ("Auto", "Last", "First"):
            raise ValueError(
                f"TextSelector.occurrence_mode must be 'Auto', 'Last', or 'First', got {self.occurrence_mode!r}"
            )
        if self.selection is not None and type(self.selection) is not TextOccurrenceSelection:
            raise TypeError(
                "TextSelector.selection must be TextOccurrenceSelection or None, "
                f"got {type(self.selection).__name__}"
            )
        if self.selection is TextOccurrenceSelection.NTH and self.occurrence < 1:
            raise ValueError("TextSelector Nth selection requires occurrence >= 1")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TextPatchSpec:
    """Typed text-patch payload carried by text-level operations."""

    kind: TextPatchKindEnum
    selector: TextSelector
    replacement: str | None = None

    def __post_init__(self) -> None:
        if self.kind in {TextPatchKindEnum.REPLACE, TextPatchKindEnum.APPEND} and self.replacement is None:
            raise ValueError(f"TextPatchSpec(kind={self.kind.value!r}) requires replacement")
        if self.kind is TextPatchKindEnum.DELETE and self.replacement is not None:
            raise ValueError("TextPatchSpec(kind='delete') must not set replacement")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParameterUpdateSpec:
    """Typed source-owned parameter family attached to one operation.

    This carrier is deliberately descriptive.  Core stores it so a frontend's
    parser fact can survive lowering and replay-product projection, but core
    does not interpret the jurisdiction's parameter vocabulary and the carrier
    never authorizes a write.  A frontend may mint it only after its canonical
    source parser has identified the parameter family and the exact before/after
    values.  ``source_clause_digest`` is a digest of that typed parser output,
    not a digest recovered from rendered or oracle text.
    """

    rule_id: str
    kind: Literal["quantity", "date", "modality"]
    before_value: str
    after_value: str
    source_clause_digest: str

    def __post_init__(self) -> None:
        value = self.rule_id
        if type(value) is not str or not value.strip():
            raise ValueError("ParameterUpdateSpec.rule_id must be non-empty text")
        value = self.before_value
        if type(value) is not str or not value.strip():
            raise ValueError("ParameterUpdateSpec.before_value must be non-empty text")
        value = self.after_value
        if type(value) is not str or not value.strip():
            raise ValueError("ParameterUpdateSpec.after_value must be non-empty text")
        value = self.source_clause_digest
        if type(value) is not str or not value.strip():
            raise ValueError("ParameterUpdateSpec.source_clause_digest must be non-empty text")
        if self.kind not in {"quantity", "date", "modality"}:
            raise ValueError(
                "ParameterUpdateSpec.kind must be quantity, date, or modality"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class TextSplitChildSpec:
    """One typed child produced by a source-proven text split.

    ``end_selector`` names the exact source anchor at which this child's text
    ends (the anchor itself remains in the child).  The final child may omit
    the selector and consumes the remaining source text.  This carrier keeps
    a split program in the semantic waist; replay never has to re-scan a raw
    amendment clause to decide where a child begins or ends.
    """

    kind: IRNodeKind
    label: str
    end_selector: TextSelector | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, IRNodeKind):
            raise TypeError(
                "TextSplitChildSpec.kind must be an IRNodeKind, got "
                f"{type(self.kind).__name__}"
            )
        if type(self.label) is not str or not self.label.strip():
            raise ValueError("TextSplitChildSpec.label must be a non-empty string")
        if self.label != self.label.strip():
            raise ValueError("TextSplitChildSpec.label must be canonical (no boundary whitespace)")
        if self.end_selector is not None and not isinstance(self.end_selector, TextSelector):
            raise TypeError(
                "TextSplitChildSpec.end_selector must be a TextSelector or None"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TextSplitSpec:
    """Typed program for wrapping and splitting one existing IR node.

    The prefix selector ends the new destination container's introductory
    text.  Children then consume the source text in order.  This is deliberately
    narrower than a generic rewrite language: it models only a source-proven
    structural split and therefore remains auditable at the replay boundary.
    """

    prefix_selector: TextSelector
    children: tuple[TextSplitChildSpec, ...]
    source_rule_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.prefix_selector, TextSelector):
            raise TypeError("TextSplitSpec.prefix_selector must be a TextSelector")
        object.__setattr__(self, "children", tuple(self.children))
        if not self.children:
            raise ValueError("TextSplitSpec.children must be non-empty")
        if type(self.source_rule_id) is not str or not self.source_rule_id.strip():
            raise ValueError("TextSplitSpec.source_rule_id must be a non-empty string")
        if self.source_rule_id != self.source_rule_id.strip():
            raise ValueError("TextSplitSpec.source_rule_id must be canonical")
        labels: set[tuple[IRNodeKind, str]] = set()
        for index, child in enumerate(self.children):
            if not isinstance(child, TextSplitChildSpec):
                raise TypeError(
                    f"TextSplitSpec.children[{index}] must be TextSplitChildSpec"
                )
            key = (child.kind, child.label)
            if key in labels:
                raise ValueError(
                    "TextSplitSpec.children must not repeat a kind/label pair: "
                    f"{child.kind.value}:{child.label}"
                )
            labels.add(key)
            if index < len(self.children) - 1 and child.end_selector is None:
                raise ValueError(
                    "only the final TextSplitSpec child may omit end_selector"
                )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TargetVersionDependency:
    """Typed claim that an op addresses state produced by one cited source.

    This is a legal-state ordering carrier, not a free-form provenance tag:
    frontends mint it only from their canonical cited-version parser, and core
    may use it to order same-effective-date source waves.
    """

    source_statute_id: str
    target: LegalAddress
    rule_id: str
    source_span: tuple[int, int]

    def __post_init__(self) -> None:
        if (
            type(self.source_statute_id) is not str
            or not self.source_statute_id.strip()
            or self.source_statute_id != self.source_statute_id.strip()
        ):
            raise TypeError(
                "TargetVersionDependency.source_statute_id must be an exact "
                "non-blank str"
            )
        if (
            type(self.rule_id) is not str
            or not self.rule_id.strip()
            or self.rule_id != self.rule_id.strip()
        ):
            raise TypeError(
                "TargetVersionDependency.rule_id must be an exact non-blank str"
            )
        if type(self.target) is not LegalAddress:
            raise TypeError(
                "TargetVersionDependency.target must be an exact LegalAddress"
            )
        if (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(index) is not int for index in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] <= self.source_span[0]
        ):
            raise TypeError(
                "TargetVersionDependency.source_span must be an exact non-empty "
                "half-open tuple[int, int]"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationOccurrenceDerivation:
    """Intrinsic parent-effect fact for one generated operation occurrence.

    This non-authorizing rider identifies the semantic operation effect from
    which a generated causal step was derived.  It is deliberately separate
    from ``op_id``/``sequence`` and from mutation semantics: replay does not
    branch on it, legal-operation equality ignores it, and closed execution
    projections exclude it.  The operation-identity owner may use it only as
    evidence for a typed causal-parent proof; the proposal itself never enters
    the source-occurrence identity preimage.
    """

    rule_id: str
    parent_effect_id: str
    parent_action: StructuralAction
    parent_target: LegalAddress

    def __post_init__(self) -> None:
        if (
            type(self.rule_id) is not str
            or not self.rule_id.strip()
            or self.rule_id != self.rule_id.strip()
        ):
            raise TypeError(
                "OperationOccurrenceDerivation.rule_id must be an exact "
                "non-blank str"
            )
        if (
            type(self.parent_effect_id) is not str
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", self.parent_effect_id)
        ):
            raise TypeError(
                "OperationOccurrenceDerivation.parent_effect_id must be a "
                "sha256 content identifier"
            )
        if type(self.parent_action) is not StructuralAction:
            raise TypeError(
                "OperationOccurrenceDerivation.parent_action must be exactly "
                "StructuralAction"
            )
        if type(self.parent_target) is not LegalAddress:
            raise TypeError(
                "OperationOccurrenceDerivation.parent_target must be exactly "
                "LegalAddress"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalOperation:
    """A single compiled legal state change."""

    op_id: str
    sequence: int
    action: StructuralAction
    target: LegalAddress
    payload: IRNode | None = None
    anchor: LegalAddress | None = None
    destination: LegalAddress | None = None
    source: OperationSource | None = None
    applicability: tuple[ScopePredicate, ...] = ()
    provenance_tags: tuple[str, ...] = ()
    text_patch: TextPatchSpec | None = None
    group_id: str | None = None
    witness_rule_id: str | None = None
    parse_witness: "ParseWitness | None" = None  # pep649-forward-ref: import cycle with execution_authorization via phase_result
    # Frontend-owned typed riders. Core stores these carriers but does not
    # interpret jurisdiction-local values; ``scope_confidence`` is typed as
    # ``Optional[ScopeConfidence]`` (a nominal detached contract, see
    # ``lawvm.core.scope_confidence``) so bare strings fail loud at the
    # ``__post_init__`` boundary (AGENTS.md §1.9 typed carriers over dynamic
    # shape, §1.10 fail loud; §2.3 core does not interpret frontend-local
    # values). Frontend carriers explicitly subclass the nominal ABC and
    # implement its detachment method; an AST scan keeps the producer set and
    # contract-implementer set equal.
    scope_confidence: ScopeConfidence | None = None
    # Neutral MOVE-scope destination address (§2.1 O5 / §5.3). Replaces the
    # former FI-specific ``move_clause_target_unit_kind`` string rider: instead
    # of smuggling a bare ``"chapter"``/``"part"`` unit-kind string on the
    # neutral dataclass, a moved op now carries a properly-typed
    # ``LegalAddress`` naming the destination container. The unit-kind that the
    # old rider exposed is recovered as ``move_destination.leaf_kind()``; the
    # destination label (previously folded onto ``target``) rides on the address
    # too, so the carrier is self-describing and jurisdiction-agnostic. Distinct
    # from ``destination`` (the O5/RENUMBER relocation target on MOVE/RENUMBER
    # actions): ``move_destination`` is a move-SCOPE evidence carrier that a
    # frontend may also stamp on a destination-scoped REPLACE (FI's
    # "muutetaan X §, joka samalla siirretään Y lukuun"), so it is not guarded to
    # a single action — it is a typed side-channel like ``scope_confidence``.
    move_destination: LegalAddress | None = None
    # Per-op verbatim source substring (Option C / lightest source-anchor
    # seam): the literal source-clause text that produced THIS op, set where
    # the parser mints the LegalOperation. Distinct from the
    # amendment-level ``OperationSource.raw_text`` (the whole johtolause)
    # and from the byte-span ``OperationSource.source_anchor``: this field
    # is the per-op ``clause_text`` that ``compute_source_anchor`` looks up
    # verbatim in the raw amendment bytes to produce a per-op ``SourceAnchor``
    # . Empty by default — populated per-op by the parser's minting
    # sites (e.g. ``finland.johtolause.extract_legal_ops_from_parse_result``
    # / ``extract_law_level_text_patch_los``); downstream threading into
    # ``OperationSource.source_anchor`` is owned by the frontend compile
    # loop. Carries verbatim source text and is **not** replay authority —
    # it is evidence footing (Surface/Source plane, §2.10) for the receipt's
    # per-op anchor witness; replay consumes only the typed
    # ``OperationSource.source_anchor`` (§1.11, §1.12).
    raw_text: str = ""
    # EV-05/FW-01/OV-01 execution-authorization PROOF CARRIER (the firewall
    # waist). Optional, ``None`` default, so EVERY existing construction across
    # all frontends stays valid and byte-identical (no producer sets it today).
    # When a frontend MINTS a proof, the universal apply seam's
    # ``read_op_execution_authorization`` resolver reads it
    # (``core/apply_seam``): a landed op carrying a proof with a non-empty
    # ``authorization_rule_id`` goes QUIET on the EV-05 observe gate; one with no
    # proof emits the non-blocking ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED``
    # firewall-hole witness. This is the missing carrier the audit registry names
    # ("apply has ZERO references to ExecutionAuthorization") and that
    # ``notes/CROSS_JURISDICTION_PARITY.md`` flags EV-05 needs ("a proof carrier
    # on core/ir.LegalOperation — a framework change"). It is read-as-witness:
    # the firewall two-flag promotion lives on ``ExecutionAuthorization`` itself
    # (``executable``/``effect_execution_authorization`` + ``forbidden_shortcuts``); core
    # never branches on this rider's contents beyond resolving its presence +
    # ``authorization_rule_id`` at the apply seam (§2.10 evidence-is-not-authority).
    execution_authorization: "ExecutionAuthorization | None" = None  # pep649-forward-ref: import cycle with execution_authorization via phase_result
    target_version_dependency: TargetVersionDependency | None = None
    # Compile-local occurrence identity for a generated causal step.  This is
    # evidence about derivation, not part of the executable operation or a
    # replay permit, so it is excluded from equality and every closed
    # legal-operation projection.  The intrinsic occurrence projector is its
    # sole semantic consumer.
    producer_occurrence_derivation: OperationOccurrenceDerivation | None = field(
        default=None,
        compare=False,
        repr=False,
    )
    # A source-owned structural split carried by a RENUMBER operation.  The
    # core stores and validates the neutral carrier; jurisdiction frontends
    # mint it and replay/timeline consume only the typed selectors.
    text_split: TextSplitSpec | None = None
    # Source-owned parameter-family fact (quantity/date/modality).  This is an
    # evidence carrier only: core stores and validates its neutral shape but
    # never interprets the value or treats it as replay authority.
    parameter_update: ParameterUpdateSpec | None = None
    # Typed sibling placement for INSERT.  This is deliberately optional for
    # compatibility with existing frontends whose sorted-family insertion is
    # resolved by their own lowering; a frontend that supplies an anchor must
    # carry the source-proven placement explicitly so replay cannot infer
    # before/after from raw prose or list order.
    insert_order: InsertOrder | None = None
    # A core-owned atomic same-parent relabel set carried by a RENUMBER
    # operation.  Frontends mint this only after their source-language range
    # proof; core validates/stores the typed carrier and never derives it from
    # raw text.  It follows existing optional riders so positional legacy
    # constructors retain their pre-range field order.
    range_migration: "RangeMigrationSpec | None" = None  # pep649-forward-ref: range_migration module imports core.ir
    # Compile-owned snapshot ownership for timeline/PIT.  Frontends set this
    # from a typed completeness witness; core does not reread payload attrs.
    snapshot_ownership: str = "unresolved"

    def __post_init__(self) -> None:
        if not isinstance(self.action, StructuralAction):
            raise TypeError(
                f"LegalOperation.action must be StructuralAction, got {type(self.action).__name__}"
            )
        object.__setattr__(self, "applicability", tuple(self.applicability))
        object.__setattr__(self, "provenance_tags", tuple(self.provenance_tags))
        if not isinstance(self.raw_text, str):
            raise TypeError(
                f"LegalOperation.raw_text must be a str, got {type(self.raw_text).__name__}"
            )
        if self.parse_witness is not None:
            from lawvm.core.parse_witness import ParseWitness

            if not isinstance(self.parse_witness, ParseWitness):
                raise TypeError(
                    "LegalOperation.parse_witness must be ParseWitness when provided"
                )
        if self.target_version_dependency is not None and not isinstance(
            self.target_version_dependency,
            TargetVersionDependency,
        ):
            raise TypeError(
                "LegalOperation.target_version_dependency must be a "
                "TargetVersionDependency instance when provided"
            )
        if (
            self.producer_occurrence_derivation is not None
            and type(self.producer_occurrence_derivation)
            is not OperationOccurrenceDerivation
        ):
            raise TypeError(
                "LegalOperation.producer_occurrence_derivation must be exactly "
                "OperationOccurrenceDerivation when provided"
            )
        if self.text_split is not None and not isinstance(self.text_split, TextSplitSpec):
            raise TypeError(
                "LegalOperation.text_split must be a TextSplitSpec when provided"
            )
        if self.range_migration is not None:
            from lawvm.core.range_migration import RangeMigrationSpec as _RangeMigrationSpec

            if not isinstance(self.range_migration, _RangeMigrationSpec):
                raise TypeError(
                    "LegalOperation.range_migration must be a RangeMigrationSpec "
                    "when provided"
                )
        if self.parameter_update is not None and not isinstance(
            self.parameter_update, ParameterUpdateSpec
        ):
            raise TypeError(
                "LegalOperation.parameter_update must be a ParameterUpdateSpec "
                "when provided"
            )
        if self.insert_order is not None and type(self.insert_order) is not InsertOrder:
            raise TypeError(
                "LegalOperation.insert_order must be exactly InsertOrder or None"
            )
        if self.snapshot_ownership not in TIMELINE_SNAPSHOT_OWNERSHIP_VALUES:
            raise ValueError(
                "LegalOperation.snapshot_ownership must be a named timeline "
                f"ownership value, got {self.snapshot_ownership!r}"
            )
        if self.insert_order is not None and self.action is not StructuralAction.INSERT:
            raise ValueError(
                "LegalOperation.insert_order is only valid for insert operations"
            )
        if self.text_split is not None and self.action is not StructuralAction.RENUMBER:
            raise ValueError(
                "LegalOperation.text_split is only valid for renumber operations"
            )
        if self.range_migration is not None and self.action is not StructuralAction.RENUMBER:
            raise ValueError(
                "LegalOperation.range_migration is only valid for renumber operations"
            )
        if self.range_migration is not None:
            if self.destination is None:
                raise ValueError(
                    "range migration operations require a first destination address"
                )
            first = self.range_migration.steps[0]
            if self.target != first.source or self.destination != first.destination:
                raise ValueError(
                    "range migration operation target/destination must match its first step"
                )
            if self.text_split is not None:
                raise ValueError(
                    "range migration and text_split are mutually exclusive"
                )
        if self.anchor is not None and self.action is not StructuralAction.INSERT:
            raise ValueError(f"LegalOperation anchor is only valid for insert; got action={self.action!r}")
        if self.destination is not None and self.action not in {
            StructuralAction.RENUMBER,
            StructuralAction.MOVE,
        }:
            raise ValueError(
                "LegalOperation destination is only valid for renumber/move; "
                f"got action={self.action!r}"
            )
        # A first-class MOVE (§2.1 O5) relocates a subtree to a new parent, so it
        # MUST name where it goes: a MOVE with no ``destination`` is ill-formed.
        if self.action is StructuralAction.MOVE and self.destination is None:
            raise ValueError("LegalOperation action=move requires a destination address")
        if self.move_destination is not None and not isinstance(self.move_destination, LegalAddress):
            raise TypeError(
                "LegalOperation.move_destination must be a LegalAddress, got "
                f"{type(self.move_destination).__name__}"
            )
        if self.text_patch is not None and self.action not in {
            StructuralAction.TEXT_PATCH,
            StructuralAction.REPLACE,
        }:
            raise ValueError(
                "LegalOperation text_patch is only valid for text_patch/replace "
                f"got action={self.action!r}"
            )
        # NB: a TEXT_PATCH action does NOT require a structured ``text_patch``
        # carrier. Some frontends (EE) legitimately convey the old/new text on
        # the op ``payload`` (attrs["old_text"]/text) rather than a TextPatchSpec;
        # the former TEXT_REPLACE member was likewise valid without one. The
        # replace-vs-delete discriminator is ``text_patch.kind`` WHEN a text_patch
        # is present (``is_text_patch_replace`` / ``is_text_patch_delete`` treat an
        # absent patch as non-delete, i.e. the replace family — preserving the
        # pre-collapse default where a bare TEXT_REPLACE was the replace family).
        # Fail loud at the core semantic waist: a bare ``str`` here means a
        # frontend bypassed its typed ``ScopeConfidence`` dataclass and is
        # smuggling a free-form rung string (AGENTS.md §1.9, §1.10). ``None``
        # is the legitimate "no witness" sentinel and passes through unchanged.
        object.__setattr__(
            self,
            "scope_confidence",
            coerce_scope_confidence(self.scope_confidence),
        )
        # Typed-carrier validation for the EV-05 proof rider (§1.9 typed carriers
        # over dynamic shape; §1.10 fail loud). A non-``None`` value MUST be a real
        # ``ExecutionAuthorization`` instance — a bare dict / status string here
        # would smuggle an unvalidated "proof" past the firewall waist. ``None``
        # (the no-proof sentinel — the honest ~100% firewall-hole default) passes
        # through unchanged. The class is lazy-imported to break the module cycle
        # (see the TYPE_CHECKING import above), mirroring ``provenance``.
        if self.execution_authorization is not None:
            from lawvm.core.execution_authorization import ExecutionAuthorization

            if not isinstance(self.execution_authorization, ExecutionAuthorization):
                raise TypeError(
                    "LegalOperation.execution_authorization must be an "
                    "ExecutionAuthorization instance (the EV-05 typed proof "
                    f"carrier), got {type(self.execution_authorization).__name__}; "
                    "mint a real ExecutionAuthorization (or leave None for the "
                    "no-proof firewall-hole witness)"
                )


def build_legal_operation_retargeting_scope(
    operation: LegalOperation,
    *,
    target: LegalAddress,
    anchor: LegalAddress | None,
) -> LegalOperation:
    """Exact factory: re-apply chapter/act scope onto target and optional anchor.

    ``LegalOperation`` is factory-owned: generic ``dataclasses.replace`` is
    forbidden. Constructor validation re-runs on the rebuilt carrier.
    """
    return LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=target,
        payload=operation.payload,
        anchor=anchor,
        destination=operation.destination,
        source=operation.source,
        applicability=operation.applicability,
        provenance_tags=operation.provenance_tags,
        text_patch=operation.text_patch,
        group_id=operation.group_id,
        witness_rule_id=operation.witness_rule_id,
        parse_witness=operation.parse_witness,
        scope_confidence=operation.scope_confidence,
        move_destination=operation.move_destination,
        raw_text=operation.raw_text,
        execution_authorization=operation.execution_authorization,
        target_version_dependency=operation.target_version_dependency,
        producer_occurrence_derivation=(
            operation.producer_occurrence_derivation
        ),
        text_split=operation.text_split,
        parameter_update=operation.parameter_update,
        insert_order=operation.insert_order,
        range_migration=operation.range_migration,
        snapshot_ownership=operation.snapshot_ownership,
    )


def build_legal_operation_for_statute_audit_roots(
    operation: LegalOperation,
    *,
    target: LegalAddress,
    destination: LegalAddress | None,
    range_migration: "RangeMigrationSpec | None",  # pep649-forward-ref: range_migration imports core.ir
) -> LegalOperation:
    """Exact factory: root address fields used by statute-audit path projection."""
    return LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=target,
        payload=operation.payload,
        anchor=operation.anchor,
        destination=destination,
        source=operation.source,
        applicability=operation.applicability,
        provenance_tags=operation.provenance_tags,
        text_patch=operation.text_patch,
        group_id=operation.group_id,
        witness_rule_id=operation.witness_rule_id,
        parse_witness=operation.parse_witness,
        scope_confidence=operation.scope_confidence,
        move_destination=operation.move_destination,
        raw_text=operation.raw_text,
        execution_authorization=operation.execution_authorization,
        target_version_dependency=operation.target_version_dependency,
        producer_occurrence_derivation=(
            operation.producer_occurrence_derivation
        ),
        text_split=operation.text_split,
        parameter_update=operation.parameter_update,
        insert_order=operation.insert_order,
        range_migration=range_migration,
        snapshot_ownership=operation.snapshot_ownership,
    )


def build_legal_operation_without_scope_confidence(
    operation: LegalOperation,
) -> LegalOperation:
    """Exact factory: drop frontend ``scope_confidence`` for core compile hashing."""
    if operation.scope_confidence is None:
        return operation
    return LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=operation.target,
        payload=operation.payload,
        anchor=operation.anchor,
        destination=operation.destination,
        source=operation.source,
        applicability=operation.applicability,
        provenance_tags=operation.provenance_tags,
        text_patch=operation.text_patch,
        group_id=operation.group_id,
        witness_rule_id=operation.witness_rule_id,
        parse_witness=operation.parse_witness,
        scope_confidence=None,
        move_destination=operation.move_destination,
        raw_text=operation.raw_text,
        execution_authorization=operation.execution_authorization,
        target_version_dependency=operation.target_version_dependency,
        producer_occurrence_derivation=(
            operation.producer_occurrence_derivation
        ),
        text_split=operation.text_split,
        parameter_update=operation.parameter_update,
        insert_order=operation.insert_order,
        range_migration=operation.range_migration,
        snapshot_ownership=operation.snapshot_ownership,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProvisionWriteOriginSeal:
    """Private compile-time binding to the exact LegalOperation occurrence.

    The seal is an integrity commitment carried in memory from the compile
    fold.  It is deliberately not a replay capability and is excluded from
    every wire/root projection; materialization still needs the complete
    accepted-operation context before it can authorize an absence.
    """

    operation: LegalOperation
    original_target: LegalAddress
    landed_target: LegalAddress
    declared_destination: LegalAddress | None
    resolved_effective: str
    compile_context_root: str
    accepted_operation_root: str

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError(
                "_ProvisionWriteOriginSeal.operation must be LegalOperation"
            )
        for field_name, value in (
            ("original_target", self.original_target),
            ("landed_target", self.landed_target),
        ):
            if type(value) is not LegalAddress:
                raise TypeError(
                    f"_ProvisionWriteOriginSeal.{field_name} must be LegalAddress"
                )
        if self.declared_destination is not None and type(self.declared_destination) is not LegalAddress:
            raise TypeError(
                "_ProvisionWriteOriginSeal.declared_destination must be LegalAddress or None"
            )
        if type(self.resolved_effective) is not str:
            raise TypeError("_ProvisionWriteOriginSeal.resolved_effective must be a string")
        if type(self.compile_context_root) is not str:
            raise TypeError("_ProvisionWriteOriginSeal.compile_context_root must be a string")
        if type(self.accepted_operation_root) is not str:
            raise TypeError("_ProvisionWriteOriginSeal.accepted_operation_root must be a string")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProvisionWriteOrigin:
    """Exact typed origin of one timeline write.

    This is provenance for a version write, not a replay permit.  The
    operation id and original target bind the source occurrence; the landed
    target records the address after a typed resolver or migration retarget.
    An empty ``op_id`` is retained as an explicitly non-authoritative legacy
    witness so callers can surface the missing identity rather than inventing
    one.
    """

    op_id: str
    action: StructuralAction
    original_target: LegalAddress
    landed_target: LegalAddress
    declared_destination: LegalAddress | None = None
    resolved_effective: str = ""
    _seal: _ProvisionWriteOriginSeal | None = field(
        default=None,
        repr=False,
        compare=False,
    )

    @classmethod
    def from_operation(
        cls,
        operation: LegalOperation,
        landed_target: LegalAddress,
        *,
        original_target: LegalAddress | None = None,
        declared_destination: LegalAddress | None = None,
        resolved_effective: str = "",
    ) -> ProvisionWriteOrigin:
        """Carry caller evidence without minting a compile-owned seal.

        The public constructor is intentionally non-authoritative.  Only the
        timeline compiler's private ``_from_compilation`` factory receives a
        non-empty compile-context root.  An unsealed value can never authorize
        an absence by itself: materialization still requires an exact match to
        the compile-owned operation population and write binding.  This keeps
        caller-selected landed targets/effective dates from becoming replay
        provenance.
        """

        if type(operation) is not LegalOperation:
            raise TypeError("ProvisionWriteOrigin.from_operation requires LegalOperation")
        if original_target is None:
            original_target = operation.target
        if declared_destination is None and operation.action is StructuralAction.RENUMBER:
            declared_destination = operation.destination
        return cls(
            op_id=operation.op_id,
            action=operation.action,
            original_target=original_target,
            landed_target=landed_target,
            declared_destination=declared_destination,
            resolved_effective=resolved_effective,
        )

    @classmethod
    def _from_compilation(
        cls,
        operation: LegalOperation,
        landed_target: LegalAddress,
        *,
        original_target: LegalAddress | None = None,
        declared_destination: LegalAddress | None = None,
        resolved_effective: str = "",
        compile_context_root: str,
        accepted_operation_root: str,
    ) -> ProvisionWriteOrigin:
        """Create the immutable origin stamped by one compile invocation."""

        if not compile_context_root:
            raise ValueError("compile_context_root must be non-empty")
        if not accepted_operation_root:
            raise ValueError("accepted_operation_root must be non-empty")
        if original_target is None:
            original_target = operation.target
        if declared_destination is None and operation.action is StructuralAction.RENUMBER:
            declared_destination = operation.destination
        return cls(
            op_id=operation.op_id,
            action=operation.action,
            original_target=original_target,
            landed_target=landed_target,
            declared_destination=declared_destination,
            resolved_effective=resolved_effective,
            _seal=_ProvisionWriteOriginSeal(
                operation=operation,
                original_target=original_target,
                landed_target=landed_target,
                declared_destination=declared_destination,
                resolved_effective=resolved_effective,
                compile_context_root=compile_context_root,
                accepted_operation_root=accepted_operation_root,
            ),
        )

    @property
    def compile_context_root(self) -> str:
        """Return the compile invocation root, or empty for caller evidence."""

        return self._seal.compile_context_root if self._seal is not None else ""

    @property
    def accepted_operation_root(self) -> str:
        """Return the compile-owned accepted operation population root."""

        return self._seal.accepted_operation_root if self._seal is not None else ""

    def _retarget_for_compilation(
        self,
        landed_target: LegalAddress,
    ) -> ProvisionWriteOrigin:
        """Copy an origin onto a projected address without granting authority.

        A post-fold retarget is only an observation of where a version was
        projected (for example by lineage or a descendant payload).  It is not
        a compile occurrence and therefore must not mint a new seal.  Keeping
        the original operation fields while dropping the seal makes any such
        projected absence fail closed unless a later, independently checked
        lineage account supplies its own authority.
        """

        if landed_target == self.landed_target:
            return self
        return ProvisionWriteOrigin(
            op_id=self.op_id,
            action=self.action,
            original_target=self.original_target,
            landed_target=landed_target,
            declared_destination=self.declared_destination,
            resolved_effective=self.resolved_effective,
        )

    def __post_init__(self) -> None:
        if not isinstance(self.op_id, str):
            raise TypeError("ProvisionWriteOrigin.op_id must be a string")
        if not isinstance(self.action, StructuralAction):
            raise TypeError(
                "ProvisionWriteOrigin.action must be StructuralAction"
            )
        if type(self.original_target) is not LegalAddress:
            raise TypeError(
                "ProvisionWriteOrigin.original_target must be LegalAddress"
            )
        if type(self.landed_target) is not LegalAddress:
            raise TypeError(
                "ProvisionWriteOrigin.landed_target must be LegalAddress"
            )
        if self.declared_destination is not None and type(self.declared_destination) is not LegalAddress:
            raise TypeError(
                "ProvisionWriteOrigin.declared_destination must be LegalAddress or None"
            )
        if type(self.resolved_effective) is not str:
            raise TypeError("ProvisionWriteOrigin.resolved_effective must be a string")
        if self._seal is not None and type(self._seal) is not _ProvisionWriteOriginSeal:
            raise TypeError(
                "ProvisionWriteOrigin._seal must be the private compile seal or None"
            )
        if self._seal is not None:
            operation = self._seal.operation
            if (
                self.original_target != self._seal.original_target
                or self.landed_target != self._seal.landed_target
                or self.declared_destination != self._seal.declared_destination
                or self.resolved_effective != self._seal.resolved_effective
            ):
                raise ValueError(
                    "ProvisionWriteOrigin fields do not match the immutable "
                    "compile seal"
                )
            expected_destination = (
                operation.destination
                if operation.range_migration is None
                and operation.action is StructuralAction.RENUMBER
                else self.declared_destination
                if operation.action is StructuralAction.RENUMBER
                else None
            )
            if (
                self.op_id != operation.op_id
                or self.action is not operation.action
                or self.declared_destination != expected_destination
            ):
                raise ValueError(
                    "ProvisionWriteOrigin fields do not match the sealed operation"
                )
            if self.original_target != operation.target:
                range_migration = operation.range_migration
                if range_migration is None or not any(
                    step.source == self.original_target
                    for step in range_migration.steps
                ):
                    raise ValueError(
                        "ProvisionWriteOrigin.original_target does not match the "
                        "sealed operation target or range source"
                    )
            if self.declared_destination is not None:
                range_migration = operation.range_migration
                if range_migration is not None and not any(
                    step.source == self.original_target
                    and step.destination == self.declared_destination
                    for step in range_migration.steps
                ):
                    raise ValueError(
                        "ProvisionWriteOrigin.declared_destination does not match "
                        "the sealed range migration step"
                    )


COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC = (
    "lawvm.timeline.committed_contribution_write_origin.internal.v1"
)


def _require_origin_root(value: str, name: str) -> str:
    """Require an exact sha256 content identifier."""

    if type(value) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        raise TypeError(f"{name} must be a sha256 content identifier")
    return value


def _require_origin_text(value: str, name: str) -> str:
    """Require exact non-blank text carrying no leading or trailing space."""

    if type(value) is not str or not value.strip() or value != value.strip():
        raise TypeError(f"{name} must be exact non-blank canonical text")
    return value


def _require_origin_path(
    value: tuple[tuple[str, str], ...],
    name: str,
) -> tuple[tuple[str, str], ...]:
    """Require the exact canonical ``(kind, label)`` path representation.

    This mirrors the Core terminal's canonical-path rule.  It is restated
    here rather than imported because ``timeline_results`` depends on this
    module; the shared positional pair is the open representation residual
    recorded for the Core representation owner, and this carrier deliberately
    preserves the checked path unchanged rather than pre-empting that ruling.
    """

    if type(value) is not tuple or not value:
        raise ValueError(f"{name} must be a non-empty exact path tuple")
    checked: list[tuple[str, str]] = []
    for index, step in enumerate(value):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{name}[{index}] must be an exact (kind, label) pair")
        kind, label = step
        if type(kind) is not str or not kind.strip() or kind != kind.strip():
            raise TypeError(f"{name}[{index}] kind must be non-blank canonical text")
        if type(label) is not str or label != label.strip():
            raise TypeError(f"{name}[{index}] label must be canonical text")
        checked.append((kind, label))
    return tuple(checked)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CommittedContributionWriteOrigin:
    """Exact typed origin of one committed-contribution timeline write.

    This is the closed non-executable second origin species.  It records
    which checked transition produced a version, and it is provenance only:
    it carries no operation, ``op_id``, action, executor, callable,
    confidence, mutable payload, policy flag, or permission, and it exposes
    no bind, resolve, or retarget method.  Nothing here authorizes replay,
    mutation, or execution; the class propositions below state that
    negatively so a consumer can check it rather than assume it.

    ``source`` is absent on a committed contribution, so ``affecting_work_id``
    is the honest source-grouping key.  It is a semantic field of the origin,
    not a projection of a nearby operation source.

    ``origin_root`` is derived, never supplied: it commits to every preceding
    semantic field together with the codec version, so a decoder recomputes
    it and a stale or edited projection fails closed.
    """

    compiled_occurrence_root: str
    plan_value_root: str
    plan_member_ref: str
    checked_transition_outcome_root: str
    affecting_work_id: str
    affected_work_id: str
    resolved_target_path: tuple[tuple[str, str], ...]
    transition_instant: str
    state_revision: int
    contribution_producer_root: str
    origin_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        name = "CommittedContributionWriteOrigin"
        _require_origin_root(
            self.compiled_occurrence_root, f"{name}.compiled_occurrence_root"
        )
        _require_origin_root(self.plan_value_root, f"{name}.plan_value_root")
        _require_origin_text(self.plan_member_ref, f"{name}.plan_member_ref")
        _require_origin_root(
            self.checked_transition_outcome_root,
            f"{name}.checked_transition_outcome_root",
        )
        _require_origin_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_origin_text(self.affected_work_id, f"{name}.affected_work_id")
        _require_origin_path(
            self.resolved_target_path, f"{name}.resolved_target_path"
        )
        _require_origin_text(self.transition_instant, f"{name}.transition_instant")
        # Round-trip, not just parse.  ``date.fromisoformat`` also accepts the
        # 10-character ISO week form: ``2026-W01-1`` parses to 2025-12-29, a
        # different day than its literal reading suggests.  The producing
        # terminal round-trips, so accepting it here would let a directly
        # constructed origin hold an instant the terminal would have refused.
        try:
            parsed = dt.date.fromisoformat(self.transition_instant)
        except ValueError as exc:
            raise ValueError(
                f"{name}.transition_instant must be an exact YYYY-MM-DD date"
            ) from exc
        if parsed.isoformat() != self.transition_instant:
            raise ValueError(
                f"{name}.transition_instant must be an exact YYYY-MM-DD date"
            )
        if type(self.state_revision) is not int or self.state_revision < 0:
            raise ValueError(f"{name}.state_revision must be a non-negative int")
        _require_origin_root(
            self.contribution_producer_root, f"{name}.contribution_producer_root"
        )
        object.__setattr__(
            self,
            "origin_root",
            timeline_identity_hash(
                {
                    "codec": COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
                    "kind": "committed_contribution",
                    "compiled_occurrence_root": self.compiled_occurrence_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_member_ref": self.plan_member_ref,
                    "checked_transition_outcome_root": (
                        self.checked_transition_outcome_root
                    ),
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "resolved_target_path": [
                        [kind, label] for kind, label in self.resolved_target_path
                    ],
                    "transition_instant": self.transition_instant,
                    "state_revision": self.state_revision,
                    "contribution_producer_root": self.contribution_producer_root,
                }
            ),
        )


def operation_write_origin_or_none(
    origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None,
) -> ProvisionWriteOrigin | None:
    """Narrow the closed origin union to the operation species, or nothing.

    This helper answers exactly one proposition: whether the carrier can
    witness an operation-created tombstone, absence, or seal.  A
    ``CommittedContributionWriteOrigin`` cannot, so it maps to ``None`` at
    those operation-only sites.  It must not be used to answer provenance,
    identity, equality, ranking, grouping, or conflict questions — mapping a
    contribution to ``None`` there erases a real source relation.

    This is an exact-type test, not ``isinstance``: a subclass of either
    species is a different species and gets no operation authority here.
    """

    return origin if type(origin) is ProvisionWriteOrigin else None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProvisionVersion:
    """A single version of a provision in the temporal graph."""

    effective: str
    enacted: str = ""
    expires: str = ""
    variant_kind: Literal["permanent", "temporary"] = "permanent"
    content: IRNode | None = None
    source: OperationSource | None = None
    operation_sequence: int = 0
    # ``Sequence[ScopePredicate]`` (the read-only covariant protocol) rather
    # than ``List[...]`` — matches the ``ProvisionTimeline.versions`` precedent
    # (iter2 H5): declared read-only at the type level, runtime-coerced to a
    # ``tuple`` via ``__post_init__`` so callers may pass either a list literal
    # or a tuple while stored mutation is impossible (§1.9 immutable carriers).
    applicability: Sequence[ScopePredicate] = ()
    content_hash: str = ""
    replay_origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None = None
    snapshot_ownership: str = "unresolved"

    def __post_init__(self) -> None:
        _validate_provision_version_date(
            self.effective,
            field="effective",
            required=True,
            allow_base_sentinel=True,
        )
        _validate_provision_version_date(
            self.enacted,
            field="enacted",
            allow_base_sentinel=True,
        )
        _validate_provision_version_date(self.expires, field="expires")
        if self.variant_kind not in {"permanent", "temporary"}:
            raise ValueError("ProvisionVersion.variant_kind must be one of 'permanent' or 'temporary'")
        if self.expires and self.effective > self.expires:
            raise ValueError(f"ProvisionVersion expires ({self.expires}) before effective ({self.effective})")
        if self.operation_sequence < 0:
            raise ValueError("ProvisionVersion.operation_sequence must be non-negative")
        object.__setattr__(self, "applicability", tuple(self.applicability))
        # Closed disjoint origin species.  An exact-type membership test, not
        # an isinstance check: a subclass of either species must not be
        # admitted as that species, and an unknown or ambiguous shape has no
        # fallback arm — it is refused rather than decoded as an operation.
        if self.replay_origin is not None and type(self.replay_origin) not in (
            ProvisionWriteOrigin,
            CommittedContributionWriteOrigin,
        ):
            raise TypeError(
                "ProvisionVersion.replay_origin must be exactly "
                "ProvisionWriteOrigin, CommittedContributionWriteOrigin, or None"
            )
        if self.snapshot_ownership not in TIMELINE_SNAPSHOT_OWNERSHIP_VALUES:
            raise ValueError(
                "ProvisionVersion.snapshot_ownership must be a named timeline "
                f"ownership value, got {self.snapshot_ownership!r}"
            )


def version_source_grouping_key(version: ProvisionVersion) -> str:
    """Return the work identity used for source grouping of one version.

    Operation-produced versions use the established ``OperationSource``
    statute id when present.  Committed-contribution versions intentionally
    carry ``source=None``; their honest grouping key is
    ``affecting_work_id``.  Do not invent an ``OperationSource`` to satisfy
    an old consumer, and do not collapse distinct affecting works into the
    empty-source group.
    """

    if version.source is not None:
        return version.source.statute_id
    origin = version.replay_origin
    if type(origin) is CommittedContributionWriteOrigin:
        return origin.affecting_work_id
    return ""


@dataclass(frozen=True, slots=True, match_args=False)
class ProvisionTimeline:
    """Complete version history of a single addressable provision.

    ``versions`` is annotated as ``Sequence[ProvisionVersion]`` (the
    read-only covariant protocol) and stored at runtime as a ``tuple``
    via ``__post_init__`` — this satisfies §1.9's immutable-carrier rule
    at both the type level (no ``append``/``sort``/``pop`` on the
    declared protocol) and runtime (tuple raises ``AttributeError`` on
    any mutation attempt).

    Immutability of an incumbent instance is not the same as permission to
    mint a successor. Semantic append/sort/history transitions belong to a
    named Core owner (exact ``ProvisionTimeline(...)`` construction or a
    owner-internal patch under the Python carrier-construction contract). Do
    not treat raw
    ``dataclasses.replace`` as the architecture for serving-history merge.
    Callers may ergonomically pass either a list or tuple literal at
    construction.
    """

    address: LegalAddress
    versions: Sequence[ProvisionVersion] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError(
                f"{PROVISION_TIMELINE_CARRIER_RULE_ID}: "
                "ProvisionTimeline.address must be a LegalAddress, got "
                f"{type(self.address).__name__}"
            )
        # Coerce any iterable passed at construction (list/tuple) to a tuple
        # so callers may write ``versions=[v1, v2]`` ergonomically while the
        # stored value remains immutable and the declared ``Sequence``
        # contract is satisfied.
        if self.versions is None:
            raise TypeError(
                f"{PROVISION_TIMELINE_CARRIER_RULE_ID}: "
                "ProvisionTimeline.versions must be an iterable of ProvisionVersion"
            )
        versions = tuple(self.versions)
        for index, version in enumerate(versions):
            if not isinstance(version, ProvisionVersion):
                raise TypeError(
                    f"{PROVISION_TIMELINE_CARRIER_RULE_ID}: "
                    f"ProvisionTimeline.versions[{index}] must be ProvisionVersion, "
                    f"got {type(version).__name__}"
                )
        object.__setattr__(self, "versions", versions)


def reseal_provision_timeline_chronological_order(
    timeline: ProvisionTimeline,
) -> ProvisionTimeline:
    """Named owner for the incumbent chronological successor.

    The Python carrier-construction contract (``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md``)
    and the current complete-history input-account specification
    require a named owner -- never a caller-visible raw
    ``dataclasses.replace`` -- for any proposition that merges, appends, or
    reorders an ordered ``ProvisionTimeline.versions`` history. This owner
    covers exactly the incumbent chronological ``(effective, enacted)``
    resort recorded as an existing migration debt: it preserves the exact subject
    ``address``, computes the complete ordered successor version tuple
    under that declared order relation, and constructs one fresh
    ``ProvisionTimeline`` through the exact two-field constructor. It
    authorizes no other successor shape -- append, filter, and merge remain
    separate propositions and separate owners; the incumbent fold-time
    append call site is unchanged and remains its own debt item.
    """

    if type(timeline) is not ProvisionTimeline:
        raise TypeError(
            f"{PROVISION_TIMELINE_CHRONOLOGICAL_SUCCESSOR_RULE_ID}: "
            "reseal_provision_timeline_chronological_order requires an "
            "exact ProvisionTimeline"
        )
    ordered_versions = tuple(
        sorted(
            timeline.versions,
            key=lambda version: (version.effective, version.enacted),
        )
    )
    return ProvisionTimeline(address=timeline.address, versions=ordered_versions)


@dataclass(frozen=True, slots=True, match_args=False)
class IRNode:
    """Immutable tree node used across the replay-facing IR."""

    kind: IRNodeKind
    label: str | None = None
    text: str = ""
    attrs: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    children: tuple["IRNode", ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.kind is None or self.kind == "":
            raise ValueError("IRNode.kind must be non-empty")
        object.__setattr__(
            self,
            "attrs",
            freeze_mapping(self.attrs, path="IRNode.attrs"),
        )
        object.__setattr__(self, "children", tuple(self.children))

    def to_jsonable_dict(
        self,
        _project_attrs: Callable[..., JsonValue] = _jsonable_value,
        _kind_type: type[IRNodeKind] = IRNodeKind,
    ) -> dict[str, WireValue]:
        node_type = type(self)
        if node_type.__bases__ != (object,):
            raise TypeError("IRNode projection requires exact IRNode values")

        def project(node: IRNode) -> dict[str, WireValue]:
            if type(node) is not node_type:
                raise TypeError("IRNode projection requires exact IRNode values")
            if type(node.kind) is not _kind_type:
                raise TypeError("IRNode.kind must be exactly IRNodeKind for projection")
            if node.label is not None and type(node.label) is not str:
                raise TypeError("IRNode.label must be an exact str or None for projection")
            if type(node.text) is not str:
                raise TypeError("IRNode.text must be an exact str for projection")
            return {
                "kind": node.kind.value,
                "label": node.label,
                "text": node.text,
                "attrs": _project_attrs(node.attrs, path="IRNode.attrs"),
                "children": [project(child) for child in node.children],
            }

        return project(self)


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class IRStatute:
    """Immutable statute container with authoritative supplements."""

    statute_id: str
    title: str
    body: IRNode
    supplements: tuple[IRNode, ...] = field(default_factory=tuple)
    metadata: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __init__(
        self,
        *,
        statute_id: str,
        title: str,
        body: IRNode,
        supplements: list[IRNode] | tuple[IRNode, ...] | None = None,
        metadata: dict[str, JsonValue] | Mapping[str, JsonValue] | None = None,
    ) -> None:
        object.__setattr__(self, "statute_id", statute_id)
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "body", body)
        object.__setattr__(self, "supplements", tuple(supplements or ()))
        object.__setattr__(
            self,
            "metadata",
            freeze_mapping(metadata or {}, path="IRStatute.metadata"),
        )

    def to_jsonable_dict(self) -> dict[str, WireValue]:
        return {
            "statute_id": self.statute_id,
            "title": self.title,
            "body": self.body.to_jsonable_dict(),
            "supplements": [s.to_jsonable_dict() for s in self.supplements],
            "metadata": _jsonable_value(self.metadata, path="IRStatute.metadata"),
        }
