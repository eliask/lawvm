"""Immutable, attributes-complete replay-state capture for transition accounts.

The legacy ``structural_subtree_hash`` deliberately omits ``IRNode.attrs`` and
therefore cannot serve as the reliance-grade before/after state commitment.
This carrier captures one exact ``IRNode`` tree into canonical JSON owned by
the carrier, releases every caller-owned object, and derives a separately
versioned content root from the complete projection.

EVIDENCE ONLY.  A snapshot neither authorizes replay nor proves that it agrees
with a pinned checkpoint; that reconciliation belongs to the validating
transition-account builder.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import ClassVar

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_from_dict
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

from .hashing import is_content_hash
from collections.abc import Mapping

SCHEMA_IR_STATE_SNAPSHOT = "lawvm.ir_state_snapshot.v1"
_DOMAIN_IR_STATE_SNAPSHOT = "promotion_ir_state_snapshot.v1"

# These are rejection bounds, not truncation thresholds.  A state outside the
# closed resource envelope is not partially captured or silently summarized.
_MAX_NODE_COUNT = 100_000
_MAX_TREE_DEPTH = 256
_MAX_ATTR_DEPTH = 64
_MAX_CANONICAL_BYTES = 256 * 1024 * 1024
_MAX_INTEGER_BITS = 2048
_MAX_ATTR_ITEMS = 500_000
_MAX_STRUCTURAL_TOKENS = 500_000
_MAX_STRING_BYTES = 48 * 1024 * 1024
_MAX_SINGLE_STRING_BYTES = 8 * 1024 * 1024
_MAX_ESTIMATED_CANONICAL_BYTES = 64 * 1024 * 1024

class IRStateSnapshotError(ValueError):
    """The supplied IR tree cannot be captured by the closed snapshot grammar."""


def exclusively_owned_tree_copy(root: IRNode) -> IRNode:
    """Materialize one tree-shaped copy with unique node identities.

    ``IRNode`` is immutable and CoW operations share unchanged subtrees. A
    snapshot commits tree state, not object identity, so a caller that holds a
    shared DAG materializes it here before crossing the exclusive-ownership
    boundary. Attrs are immutable and may be shared; nodes and child tuples
    are rebuilt.
    """
    if type(root) is not IRNode:
        raise TypeError("exclusive tree copy requires exactly IRNode")
    return IRNode(
        kind=root.kind,
        label=root.label,
        text=root.text,
        attrs=root.attrs,
        children=tuple(
            exclusively_owned_tree_copy(child) for child in root.children
        ),
    )


def _bounded_attr_path(parent: str, key: str) -> str:
    """Build a diagnostic-only path without retaining an unbounded key prefix."""

    component = key if len(key) <= 64 else f"{key[:48]}...<key-length={len(key)}>"
    return f"{parent}.{component}"


@dataclass(slots=True, match_args=False)
class _CaptureBudget:
    node_count: int = 0
    attr_items: int = 0
    string_bytes: int = 0
    string_codepoints: int = 0
    estimated_canonical_bytes: int = 0
    structural_tokens: int = 0

    def reserve_structural_tokens(self, amount: int, *, path: str) -> None:
        self.structural_tokens += amount
        if self.structural_tokens > _MAX_STRUCTURAL_TOKENS:
            raise IRStateSnapshotError(
                f"IR state exceeds {_MAX_STRUCTURAL_TOKENS} structural tokens at {path}"
            )

    def reserve_encoded_bytes(self, amount: int, *, path: str) -> None:
        self.estimated_canonical_bytes += amount
        if self.estimated_canonical_bytes > _MAX_ESTIMATED_CANONICAL_BYTES:
            raise IRStateSnapshotError(
                "IR state exceeds the conservative canonical-encoding allocation "
                f"budget of {_MAX_ESTIMATED_CANONICAL_BYTES} bytes at {path}"
            )

    def capture_string(self, value: str, *, path: str) -> str:
        codepoints = len(value)
        # UTF-8 uses at least one byte per code point.  These checks therefore
        # reject oversized strings before allocating the encoded temporary.
        if codepoints > _MAX_SINGLE_STRING_BYTES:
            raise IRStateSnapshotError(
                f"string exceeds {_MAX_SINGLE_STRING_BYTES} UTF-8 bytes at {path}"
            )
        self.string_codepoints += codepoints
        if self.string_codepoints > _MAX_STRING_BYTES:
            raise IRStateSnapshotError(
                f"IR state strings exceed {_MAX_STRING_BYTES} aggregate UTF-8 bytes"
            )
        try:
            size = len(value.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise IRStateSnapshotError(f"string is not valid UTF-8 at {path}") from exc
        if size > _MAX_SINGLE_STRING_BYTES:
            raise IRStateSnapshotError(
                f"string exceeds {_MAX_SINGLE_STRING_BYTES} UTF-8 bytes at {path}"
            )
        self.string_bytes += size
        if self.string_bytes > _MAX_STRING_BYTES:
            raise IRStateSnapshotError(
                f"IR state strings exceed {_MAX_STRING_BYTES} aggregate UTF-8 bytes"
            )
        # With ensure_ascii=True, one UTF-8 input byte expands to at most six
        # JSON bytes (an ASCII control becomes ``\\u00xx``).  Reserve that
        # upper bound before retaining the string in the projection.
        self.reserve_encoded_bytes(6 * size + 2, path=path)
        return value

    def capture_attr_item(self, *, path: str) -> None:
        self.attr_items += 1
        if self.attr_items > _MAX_ATTR_ITEMS:
            raise IRStateSnapshotError(
                f"IR state exceeds {_MAX_ATTR_ITEMS} attribute/container items at {path}"
            )
        self.reserve_encoded_bytes(32, path=path)
        self.reserve_structural_tokens(4, path=path)


def _capture_attr(
    value: JsonValue,
    *,
    path: str,
    depth: int,
    active_ids: set[int],
    budget: _CaptureBudget,
) -> JsonValue:
    if depth > _MAX_ATTR_DEPTH:
        raise IRStateSnapshotError(
            f"attribute nesting exceeds {_MAX_ATTR_DEPTH} levels at {path}"
        )
    if value is None:
        budget.reserve_encoded_bytes(4, path=path)
        return None
    if type(value) is str:
        return budget.capture_string(value, path=path)
    if type(value) is bool:
        budget.reserve_encoded_bytes(5, path=path)
        return value
    if type(value) is int:
        if value.bit_length() > _MAX_INTEGER_BITS:
            raise IRStateSnapshotError(
                f"integer exceeds {_MAX_INTEGER_BITS} bits at {path}"
            )
        # 2048 binary bits need fewer than 617 decimal digits, below Python's
        # minimum configurable int-to-decimal limit (640).
        budget.reserve_encoded_bytes(620, path=path)
        return value
    if type(value) is FrozenDict:
        value_id = id(value)
        if value_id in active_ids:
            raise IRStateSnapshotError(f"IR attributes contain a cycle at {path}")
        active_ids.add(value_id)
        captured: dict[str, JsonValue] = {}
        try:
            # Call the base implementation directly: a per-instance/subclass
            # ``items`` override must never influence a state identity.
            for key, inner in dict(value).items():
                budget.capture_attr_item(path=path)
                if type(key) is not str:
                    raise TypeError(f"IRNode attr key at {path} must be exactly str")
                key = budget.capture_string(key, path=f"{path}.<key>")
                captured[key] = _capture_attr(
                    inner,
                    path=_bounded_attr_path(path, key),
                    depth=depth + 1,
                    active_ids=active_ids,
                    budget=budget,
                )
            return captured
        finally:
            active_ids.remove(value_id)
    if type(value) is tuple:
        value_id = id(value)
        if value_id in active_ids:
            raise IRStateSnapshotError(f"IR attributes contain a cycle at {path}")
        active_ids.add(value_id)
        try:
            captured_items: list[JsonValue] = []
            for index, inner in enumerate(value):
                budget.capture_attr_item(path=path)
                captured_items.append(
                    _capture_attr(
                        inner,
                        path=f"{path}[{index}]",
                        depth=depth + 1,
                        active_ids=active_ids,
                        budget=budget,
                    )
                )
            return captured_items
        finally:
            active_ids.remove(value_id)
    raise TypeError(
        f"IRNode attribute at {path} has unsupported exact type {type(value).__name__}; "
        "the snapshot grammar permits str, int, bool, null, FrozenDict, and tuple; "
        "frozenset is rejected because an untagged JSON array would erase set semantics"
    )


def _capture_node(
    node: IRNode,
    *,
    path: str,
    depth: int,
    active_ids: set[int],
    seen_ids: set[int],
    budget: _CaptureBudget,
) -> dict[str, JsonValue]:
    if type(node) is not IRNode:
        raise TypeError(f"{path} must be exactly IRNode")
    if depth > _MAX_TREE_DEPTH:
        raise IRStateSnapshotError(f"IR tree exceeds {_MAX_TREE_DEPTH} levels at {path}")
    node_id = id(node)
    if node_id in active_ids:
        raise IRStateSnapshotError(f"IR tree contains a cycle at {path}")
    if node_id in seen_ids:
        raise IRStateSnapshotError(
            f"IR tree repeats a node identity at {path}; shared DAG nodes are not tree state"
        )
    seen_ids.add(node_id)
    budget.node_count += 1
    if budget.node_count > _MAX_NODE_COUNT:
        raise IRStateSnapshotError(f"IR tree exceeds {_MAX_NODE_COUNT} nodes")
    budget.reserve_encoded_bytes(128, path=path)
    budget.reserve_structural_tokens(16, path=path)

    # Single-capture every caller-controlled field.  Validation and projection
    # below use only these locals, closing a preflight/projection TOCTOU seam.
    kind = node.kind
    label_value = node.label
    text_value = node.text
    attrs = node.attrs
    children_value = node.children

    if type(kind) is not IRNodeKind:
        raise TypeError(f"{path}.kind must be exactly IRNodeKind")
    if label_value is not None and type(label_value) is not str:
        raise TypeError(f"{path}.label must be exactly str or None")
    if type(text_value) is not str:
        raise TypeError(f"{path}.text must be exactly str")
    if type(attrs) is not FrozenDict:
        raise TypeError(f"{path}.attrs must be exactly FrozenDict")
    if type(children_value) is not tuple:
        raise TypeError(f"{path}.children must be exactly tuple")

    active_ids.add(node_id)
    try:
        label = (
            None
            if label_value is None
            else budget.capture_string(label_value, path=f"{path}.label")
        )
        text = budget.capture_string(text_value, path=f"{path}.text")
        children = [
            _capture_node(
                child,
                path=f"{path}.children[{index}]",
                depth=depth + 1,
                active_ids=active_ids,
                seen_ids=seen_ids,
                budget=budget,
            )
            for index, child in enumerate(children_value)
        ]
    finally:
        active_ids.remove(node_id)

    return {
        "kind": kind.value,
        "label": label,
        "text": text,
        "attrs": _capture_attr(
            attrs,
            path=f"{path}.attrs",
            depth=0,
            active_ids=set(),
            budget=budget,
        ),
        "children": children,
    }


def _snapshot_root(encoded_tree: bytes) -> str:
    """Leaf-hash the snapshot envelope around canonical tree bytes already held.

    ``encoded_tree`` is ``canonical_json_bytes`` of the captured projection.
    The envelope's ``tree`` member is that encoding, so the root must not
    produce it again. The fixed keys are ASCII literals with no escapes.
    """

    if type(encoded_tree) is not bytes:
        raise TypeError("canonical IR tree encoding must be exactly bytes")
    schema = SCHEMA_IR_STATE_SNAPSHOT
    if any(character in schema for character in '"\\') or not schema.isascii():
        raise IRStateSnapshotError(
            "snapshot schema is not a bare canonical JSON string literal"
        )
    envelope = (
        b'{"attrs":"included_complete",'
        b'"canonical_json_profile":"lawvm.canonical_json.v1",'
        b'"child_order":"document_order",'
        b'"schema":"'
        + schema.encode("ascii")
        + b'",'
        b'"surface":"irnode_root","tree":'
        + encoded_tree
        + b"}"
    )
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + _DOMAIN_IR_STATE_SNAPSHOT.encode("ascii") + b"\x00")
    digest.update(envelope)
    return "sha256:" + digest.hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class ImmutableIRStateSnapshot:
    """Deep, portable capture of one exact replay ``IRNode`` state.

    Immutable canonical JSON text is the owned state.  A private validation
    marker avoids repeating the closed-grammar preflight for an untouched
    carrier; ``to_ir_node`` still parses a fresh reconstruction, so neither
    caller mutation after capture nor mutation of a returned projection can
    change the stored state or its root.
    """

    _canonical_json: str = field(repr=False)
    node_count: int
    snapshot_root: str
    # The marker is private and non-authoritative.  It is keyed by the exact
    # live field values below, so an ``object.__setattr__`` bypass of any
    # identity-bearing field falls back through the complete validator.
    _validated_canonical_text: str = field(init=False, repr=False)
    _validated_node_count: int = field(init=False, repr=False)
    _validated_snapshot_root: str = field(init=False, repr=False)

    authorizes_mutation: ClassVar[bool] = False
    root_recipe: ClassVar[str] = _DOMAIN_IR_STATE_SNAPSHOT

    def __init__(self, *, exclusively_owned_root: IRNode) -> None:
        """Capture a root held under the caller's exclusive ownership boundary.

        The caller MUST exclude ``object.__setattr__``/base-dict bypass mutation
        for this constructor's duration, normally with the replay state's own
        lock or version boundary. Capture is one pass: ``_capture_node`` reads
        each caller-owned field once into locals and admits only exact library
        types, so no caller-supplied code runs during capture and a repeated
        pass over the same owned tree reads the same values. From then on the
        stored canonical text, not the caller's tree, is the state.
        """

        root = exclusively_owned_root
        if type(root) is not IRNode:
            raise TypeError("exclusively_owned_root must be exactly IRNode")
        budget = _CaptureBudget()
        projection = _capture_node(
            root,
            path="root",
            depth=0,
            active_ids=set(),
            seen_ids=set(),
            budget=budget,
        )
        encoded = canonical_json_bytes(projection)
        if len(encoded) > _MAX_CANONICAL_BYTES:
            raise IRStateSnapshotError(
                f"canonical IR state exceeds {_MAX_CANONICAL_BYTES} bytes"
            )
        # ``encoded`` is already the canonical JSON of ``projection``.
        del projection
        canonical_text = encoded.decode("utf-8")
        object.__setattr__(self, "_canonical_json", canonical_text)
        object.__setattr__(self, "node_count", budget.node_count)
        object.__setattr__(self, "snapshot_root", _snapshot_root(encoded))
        object.__setattr__(self, "_validated_canonical_text", canonical_text)
        object.__setattr__(self, "_validated_node_count", budget.node_count)
        object.__setattr__(
            self,
            "_validated_snapshot_root",
            self.snapshot_root,
        )

    def _validated_owned_state(self) -> tuple[IRNode, "ImmutableIRStateSnapshot"]:
        canonical_text = self._canonical_json
        if type(canonical_text) is not str:
            raise IRStateSnapshotError("owned canonical IR state must be exactly str")
        if type(self.node_count) is not int or self.node_count < 1:
            raise IRStateSnapshotError("owned canonical IR state node_count must be a positive int")
        if type(self.snapshot_root) is not str or not is_content_hash(self.snapshot_root):
            raise IRStateSnapshotError(
                "owned canonical IR state snapshot_root must be an exact canonical hash string"
            )

        # Validation is intentionally repeatable after hostile frozen-carrier
        # tampering, but the same untouched snapshot is traversed thousands of
        # times by nested evidence validation.  An identity-keyed marker removes
        # only the repeated lexical/closed-grammar preflight; field changes
        # cannot hit it.  ``json.loads`` and ``irnode_from_dict`` still create a
        # fresh caller-owned IR tree on every call.
        try:
            cached_text = self._validated_canonical_text
            cached_node_count = self._validated_node_count
            cached_root = self._validated_snapshot_root
        except AttributeError:
            cached_text = ""
            cached_node_count = 0
            cached_root = ""
        if (
            cached_text is canonical_text
            and cached_node_count == self.node_count
            and cached_root == self.snapshot_root
        ):
            try:
                decoded = json.loads(canonical_text)
                if type(decoded) is not dict:
                    raise IRStateSnapshotError(
                        "owned canonical IR state projection is not an object"
                    )
                root = irnode_from_dict(decoded)
            except IRStateSnapshotError:
                raise
            except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
                raise IRStateSnapshotError(
                    "owned canonical IR state violates the closed grammar"
                ) from exc
            return (
                root,
                self,
            )

        def _closed_object(pairs: list[tuple[str, JsonValue]]) -> Mapping[str, JsonValue]:
            result: dict[str, JsonValue] = {}
            for key, value in pairs:
                if key in result:
                    raise IRStateSnapshotError(
                        f"owned canonical IR state contains duplicate key {key!r}"
                    )
                result[key] = value
            return result

        if len(canonical_text) > _MAX_ESTIMATED_CANONICAL_BYTES:
            raise IRStateSnapshotError("owned canonical IR state exceeds the encoded-size bound")
        if not canonical_text.isascii():
            raise IRStateSnapshotError("owned canonical IR state must use canonical ASCII JSON")

        # Bounded lexical preflight before ``json.loads`` expands compact JSON
        # into Python objects.  Canonical JSON cannot contain insignificant
        # whitespace, and its structure/token count is bounded by the same
        # node/attribute envelope used by capture.
        in_string = False
        escaped = False
        depth = 0
        structural_tokens = 0
        # Every IR level contributes a node object plus its ``children`` array;
        # attribute containers add their own independently bounded nesting.
        max_depth = 2 * (_MAX_TREE_DEPTH + 1) + _MAX_ATTR_DEPTH + 8
        index = 0
        while index < len(canonical_text):
            char = canonical_text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                index += 1
                continue
            if char == '"':
                in_string = True
            elif char == "{" or char == "[":
                depth += 1
                structural_tokens += 1
                if depth > max_depth:
                    raise IRStateSnapshotError("owned canonical IR state exceeds nesting bound")
            elif char == "}" or char == "]":
                depth -= 1
                structural_tokens += 1
                if depth < 0:
                    raise IRStateSnapshotError("owned canonical IR state has unbalanced delimiters")
            elif char == "," or char == ":":
                structural_tokens += 1
            elif char.isspace():
                raise IRStateSnapshotError("owned canonical IR state contains noncanonical whitespace")
            elif char == "-" or char.isdigit():
                token_end = index + 1
                while (
                    token_end < len(canonical_text)
                    and canonical_text[token_end] not in ",]}"
                ):
                    token_end += 1
                if token_end - index > 620:
                    raise IRStateSnapshotError(
                        "owned canonical IR state contains an oversized numeric token"
                    )
                index = token_end
                continue
            if structural_tokens > _MAX_STRUCTURAL_TOKENS:
                raise IRStateSnapshotError("owned canonical IR state exceeds structural-token bound")
            index += 1
        if in_string or escaped or depth != 0:
            raise IRStateSnapshotError("owned canonical IR state is lexically incomplete")

        try:
            decoded = json.loads(canonical_text, object_pairs_hook=_closed_object)
        except IRStateSnapshotError:
            raise
        except (ValueError, TypeError, RecursionError) as exc:
            raise IRStateSnapshotError("owned canonical IR state is invalid JSON") from exc
        if type(decoded) is not dict:
            raise IRStateSnapshotError("owned canonical IR state projection is not an object")
        try:
            rebuilt_root = irnode_from_dict(decoded)
            rebuilt = ImmutableIRStateSnapshot(exclusively_owned_root=rebuilt_root)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
            if isinstance(exc, IRStateSnapshotError):
                raise
            raise IRStateSnapshotError("owned canonical IR state violates the closed grammar") from exc
        if rebuilt._canonical_json != self._canonical_json:
            raise IRStateSnapshotError(
                "owned canonical IR state is noncanonical or has missing/extra fields"
            )
        if rebuilt.node_count != self.node_count:
            raise IRStateSnapshotError("owned canonical IR state node_count mismatch")
        if rebuilt.snapshot_root != self.snapshot_root:
            raise IRStateSnapshotError("owned canonical IR state snapshot_root mismatch")
        return rebuilt_root, rebuilt

    def _validated_snapshot(self) -> "ImmutableIRStateSnapshot":  # pep649-forward-ref: runtime-name / icontract
        """Validate this carrier and return an owned snapshot without a tree copy.

        Checkpoint identity validation needs the detached snapshot commitment,
        not an ``IRNode`` reconstruction.  Keeping that distinction explicit
        avoids rebuilding the same tree on every nested identity read while
        retaining the full validator on cache misses (including hostile frozen
        carrier tampering).
        """

        canonical_text = self._canonical_json
        if type(canonical_text) is not str:
            raise IRStateSnapshotError("owned canonical IR state must be exactly str")
        if type(self.node_count) is not int or self.node_count < 1:
            raise IRStateSnapshotError("owned canonical IR state node_count must be a positive int")
        if type(self.snapshot_root) is not str or not is_content_hash(self.snapshot_root):
            raise IRStateSnapshotError(
                "owned canonical IR state snapshot_root must be an exact canonical hash string"
            )
        try:
            cached_text = self._validated_canonical_text
            cached_node_count = self._validated_node_count
            cached_root = self._validated_snapshot_root
        except AttributeError:
            cached_text = ""
            cached_node_count = 0
            cached_root = ""
        if (
            cached_text is canonical_text
            and cached_node_count == self.node_count
            and cached_root == self.snapshot_root
        ):
            return self
        _root, rebuilt = self._validated_owned_state()
        return rebuilt

    def canonical_projection(self) -> dict[str, JsonValue]:
        """Return a fresh mutable projection, never the stored representation.

        An untouched snapshot already holds the canonical text. Parsing that
        text does not require rebuilding the ``IRNode`` tree.
        """

        snapshot = self._validated_snapshot()
        decoded = json.loads(snapshot._canonical_json)
        if type(decoded) is not dict:
            raise IRStateSnapshotError(
                "owned canonical IR state projection is not an object"
            )
        return decoded

    def to_ir_node(self) -> IRNode:
        """Reconstruct a fresh ``IRNode`` tree from the owned snapshot."""

        root, _rebuilt = self._validated_owned_state()
        return root

    def recompute_root(self) -> str:
        """Return the portable root of the validated owned snapshot.

        The constructor stores that root only after the canonical projection
        hashes to it. An untouched carrier keeps the same text, node count,
        and root object, so the stored root is the recomputed root. A changed
        field misses the marker and runs the full closed-grammar validator.
        """

        return self._validated_snapshot().snapshot_root

    def same_canonical_tree(self, other: ImmutableIRStateSnapshot) -> bool:
        """Structural tree equality without rebuilding either ``IRNode``.

        The stored text is the closed grammar of kind, label, text, attrs, and
        ordered children. A changed field misses the validation marker and
        runs the full closed-grammar check before the texts are compared.
        """

        if type(other) is not ImmutableIRStateSnapshot:
            raise TypeError(
                "same_canonical_tree requires an exact ImmutableIRStateSnapshot"
            )
        return (
            self._validated_snapshot()._canonical_json
            == other._validated_snapshot()._canonical_json
        )


@dataclass(slots=True, match_args=False)
class OwnedStateSnapshots:
    """Capture live copy-on-write tree states, once per root object.

    A live CoW tree may hold repeated node identities, so each capture first
    materializes one exclusive copy (``exclusively_owned_tree_copy``).

    ``IRNode`` is a frozen value with tuple children and frozen attrs, and the
    snapshot constructor already requires its caller to exclude
    ``object.__setattr__`` bypass. The same root object therefore has the same
    tree state: a capture of the root last captured returns that snapshot.
    Holding the root keeps its ``id`` from being reused by another tree. One
    instance lives for one fold or process call, never process-wide.
    """

    _last: tuple[IRNode, ImmutableIRStateSnapshot] | None = None

    def capture(self, root: IRNode) -> ImmutableIRStateSnapshot:
        last = self._last
        if last is not None and last[0] is root:
            return last[1]
        snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=exclusively_owned_tree_copy(root)
        )
        self._last = (root, snapshot)
        return snapshot


__all__ = [
    "SCHEMA_IR_STATE_SNAPSHOT",
    "IRStateSnapshotError",
    "ImmutableIRStateSnapshot",
    "OwnedStateSnapshots",
]
