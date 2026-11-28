"""Small helper functions for the core IR carriers."""

import datetime as dt
import functools
import hashlib
import re
from collections import OrderedDict
import contextvars
from dataclasses import dataclass, replace
from functools import wraps
from collections.abc import Mapping
from types import TracebackType
from typing import TYPE_CHECKING, ParamSpec, Protocol, TypeVar
from collections.abc import Callable

from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    from lawvm.core.ir import IRNode, IRStatute

IR_JSON_MAPPING_RULE_ID = "core.ir_json.mapping_shape"
IR_JSON_TEXT_RULE_ID = "core.ir_json.text_shape"


def _require_ir_mapping_shape(value, *, owner: str) -> None:
    """Reject a non-mapping or non-string-key value without copying it."""

    if not isinstance(value, Mapping):
        raise TypeError(
            f"{owner} must be a mapping; got {type(value).__name__}; "
            f"rule_id={IR_JSON_MAPPING_RULE_ID}"
        )
    if any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{owner} must be a mapping with string keys; "
            f"rule_id={IR_JSON_MAPPING_RULE_ID}"
        )


def _ir_mapping(value, *, owner: str) -> Mapping[str, JsonValue]:
    """Admit only string-key mappings at the IR JSON boundary.

    ``json.loads`` normally gives us ``dict[str, JsonValue]`` values, but these
    helpers are also called by migration and artifact-recovery paths that may
    hand us arbitrary Python objects.  A root list/string used to fail later
    with an opaque ``.get`` error, and non-string attribute keys only failed
    when a later projection attempted JSON encoding.  Reject both shapes at
    this waist with one stable, actionable rule id.
    """

    _require_ir_mapping_shape(value, owner=owner)
    return dict(value)


_P = ParamSpec("_P")
_R = TypeVar("_R")


class _HexDigest(Protocol):
    def hexdigest(self) -> str: ...


@dataclass(slots=True, match_args=False)
class _StructuralHashScope:
    """Replay-local cache for repeated hashes of immutable IRNode objects.

    The cache stores the node alongside its digest so an ``id`` reuse can
    never return a stale value.  It is intentionally bounded and is installed
    only around one replay; no source root or prior replay tree survives the
    boundary.  The cache is for repeated *top-level* hash requests.  The
    canonical byte recipe remains unchanged, so cached values are byte-for-
    byte identical to the uncached implementation.
    """

    max_entries: int
    entries: OrderedDict[int, tuple[IRNode, str]]
    max_fragment_bytes: int
    fragments: OrderedDict[int, tuple[IRNode, bytes]]
    fragment_bytes: int

    @classmethod
    def create(
        cls,
        max_entries: int,
        max_fragment_bytes: int,
    ) -> _StructuralHashScope:
        if max_entries <= 0:
            raise ValueError("structural hash cache max_entries must be positive")
        if max_fragment_bytes <= 0:
            raise ValueError(
                "structural hash fragment cache max_fragment_bytes must be positive"
            )
        return cls(
            max_entries=max_entries,
            entries=OrderedDict(),
            max_fragment_bytes=max_fragment_bytes,
            fragments=OrderedDict(),
            fragment_bytes=0,
        )

    def get(self, node: IRNode) -> str | None:
        entry = self.entries.get(id(node))
        if entry is None:
            return None
        if entry[0] is not node:
            # A stale integer identity can only appear after eviction and
            # object destruction; fail closed rather than trusting it.
            del self.entries[id(node)]
            return None
        self.entries.move_to_end(id(node))
        return entry[1]

    def put(self, node: IRNode, digest: str) -> None:
        key = id(node)
        self.entries[key] = (node, digest)
        self.entries.move_to_end(key)
        while len(self.entries) > self.max_entries:
            self.entries.popitem(last=False)

    def get_fragment(self, node: IRNode) -> bytes | None:
        entry = self.fragments.get(id(node))
        if entry is None:
            return None
        if entry[0] is not node:
            del self.fragments[id(node)]
            return None
        self.fragments.move_to_end(id(node))
        return entry[1]

    def put_fragment(self, node: IRNode, fragment: bytes) -> None:
        if len(fragment) > self.max_fragment_bytes:
            return
        key = id(node)
        prior = self.fragments.pop(key, None)
        if prior is not None:
            self.fragment_bytes -= len(prior[1])
        self.fragments[key] = (node, fragment)
        self.fragment_bytes += len(fragment)
        while self.fragment_bytes > self.max_fragment_bytes and self.fragments:
            _old_key, old = self.fragments.popitem(last=False)
            self.fragment_bytes -= len(old[1])


_STRUCTURAL_HASH_SCOPE: contextvars.ContextVar[_StructuralHashScope | None] = (
    contextvars.ContextVar("lawvm_structural_hash_scope", default=None)
)


class _StructuralHashCacheScope:
    """One ``with`` block of the replay-local structural-hash cache.

    A block entered inside an active scope reuses it and installs nothing.
    ``__exit__`` restores the previous scope and never suppresses.
    """

    __slots__ = ("_max_entries", "_token")

    def __init__(self, max_entries: int) -> None:
        self._max_entries = max_entries
        self._token: contextvars.Token[_StructuralHashScope | None] | None = None

    def __enter__(self) -> None:
        if _STRUCTURAL_HASH_SCOPE.get() is not None:
            return
        self._token = _STRUCTURAL_HASH_SCOPE.set(
            _StructuralHashScope.create(
                max_entries=self._max_entries,
                max_fragment_bytes=4 * 1024 * 1024,
            )
        )

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        token = self._token
        if token is not None:
            self._token = None
            _STRUCTURAL_HASH_SCOPE.reset(token)


def structural_subtree_hash_cache_scope(
    *, max_entries: int = 8192
) -> _StructuralHashCacheScope:
    """Enable a bounded, replay-local structural-hash cache.

    IRNode is immutable, so an identity hit is exact.  The context is
    deliberately explicit: callers that own a replay boundary can opt in,
    and the reset on exit prevents long-running corpus runs from retaining
    prior source trees.
    """

    return _StructuralHashCacheScope(max_entries)


def with_structural_subtree_hash_cache(
    function: Callable[_P, _R],
) -> Callable[_P, _R]:
    """Decorate a replay boundary with the bounded structural-hash cache."""

    @wraps(function)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with structural_subtree_hash_cache_scope():
            return function(*args, **kwargs)

    return wrapped


def kind_for_tag(tag: str) -> IRNodeKind | None:
    """Return the node-kind enum for a known XML tag."""
    try:
        return IRNodeKind(tag)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnknownTagDiagnostic:
    """Distinct named diagnostic for an XML tag with no mapped IRNodeKind.

    ``kind_for_tag`` returns ``None`` for an unknown tag, which a caller can
    silently coalesce into a guess. This carrier makes the unknown-tag case a
    first-class, distinguishable object (the registry code is
    ``SCAN.XML_INGEST_UNKNOWN_TAG``) so an ingest caller can witness it rather
    than drop it. ``finding_code`` is stated here so the carrier is
    self-describing without importing the registry (avoids a cycle).
    """

    tag: str
    finding_code: str = "SCAN.XML_INGEST_UNKNOWN_TAG"

    @property
    def message(self) -> str:
        return (
            f"XML tag {self.tag!r} has no mapped IRNodeKind; "
            f"add a tag→kind mapping or classify it as benign at the ingest boundary"
        )


def kind_for_tag_or_diagnostic(
    tag: str,
) -> tuple[IRNodeKind | None, UnknownTagDiagnostic | None]:
    """Return ``(kind, None)`` for a known tag, or ``(None, diagnostic)``.

    The diagnostic-emitting twin of ``kind_for_tag``: instead of collapsing an
    unknown tag to a bare ``None`` that reads like every other missing-kind
    case, it returns a distinct named ``UnknownTagDiagnostic`` so the caller can
    emit a typed observation. ``kind_for_tag`` is preserved for callers that
    legitimately treat an unknown tag as benign.
    """
    kind = kind_for_tag(tag)
    if kind is None:
        return None, UnknownTagDiagnostic(tag=tag)
    return kind, None


@functools.lru_cache(maxsize=256)
def kind_str(kind: IRNodeKind | str) -> str:
    """Return a stable string form for an IR node kind."""
    return kind.value if isinstance(kind, IRNodeKind) else str(kind)


def is_zombie(node: IRNode, pit_date: str | None = None) -> bool:
    """Return True when an IRNode is effectively repealed or inactive."""
    import re

    if node.attrs.get("Status") in ("Repealed", "Prospective"):
        return True

    start = node.attrs.get("RestrictStartDate")
    end = node.attrs.get("RestrictEndDate")
    if pit_date:
        if start and start > pit_date:
            return True
        if end and end <= pit_date:
            return True

    if node.text and re.match(r"^[.\s]+$", node.text):
        if not any(not is_zombie(child, pit_date) for child in node.children):
            return True

    return False


IR_RESTRICTION_DATE_SHAPE_RULE_ID = "core.ir.restriction_date.shape"
IR_RESTRICTION_DATE_VALUE_RULE_ID = "core.ir.restriction_date.value"
IR_RESTRICTION_DATE_RANGE_RULE_ID = "core.ir.restriction_date.range"
_IR_RESTRICTION_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _validate_restriction_date(value: str, *, field_name: str) -> str:
    """Require one real, exact ISO calendar date at the IR restriction waist."""
    if not _IR_RESTRICTION_ISO_DATE_RE.fullmatch(value):
        raise ValueError(
            f"IRNode {field_name} must be an exact YYYY-MM-DD date; "
            f"got {value!r}; rule_id={IR_RESTRICTION_DATE_VALUE_RULE_ID}"
        )
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"IRNode {field_name} must be a real calendar date; "
            f"got {value!r}; rule_id={IR_RESTRICTION_DATE_VALUE_RULE_ID}"
        ) from exc
    return value


def _restriction_date(node: IRNode, field_name: str) -> str:
    """Read one optional sortable restriction date without coercion."""
    value = node.attrs.get(field_name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(
            f"IRNode {field_name} must be a string when present; "
            f"got {type(value).__name__}; rule_id={IR_RESTRICTION_DATE_SHAPE_RULE_ID}"
        )
    if not value:
        return ""
    return _validate_restriction_date(value, field_name=field_name)


def _materialize_irnode_as_of_validated(
    node: IRNode, as_of: str
) -> IRNode | None:
    """Recursive restriction filter after the public argument checks."""
    start = _restriction_date(node, "RestrictStartDate")
    end = _restriction_date(node, "RestrictEndDate")
    if start and end and end < start:
        raise ValueError(
            "IRNode RestrictEndDate precedes RestrictStartDate; "
            f"start={start!r}, end={end!r}; rule_id={IR_RESTRICTION_DATE_RANGE_RULE_ID}"
        )
    if node.kind is not IRNodeKind.BODY:
        if start and as_of < start:
            return None
        if end and as_of >= end:
            return None
    children = tuple(
        materialized_child
        for child in node.children
        if (
            materialized_child := _materialize_irnode_as_of_validated(child, as_of)
        )
        is not None
    )
    return replace(node, children=children)


def materialize_irnode_as_of(node: IRNode, as_of: str) -> IRNode | None:
    """Materialize an IR subtree using its neutral restriction-date attrs.

    This is the shared, value-preserving primitive for current-text surfaces
    that carry version validity directly on immutable ``IRNode`` attrs.  It is
    deliberately separate from timeline ``materialize_pit``: callers using
    canonical operations must use the timeline waist; this helper only filters
    an already-built node surface and never invents a version or operation.
    ``BODY`` is the root container and remains present even when malformed
    source metadata puts a restriction on it, matching the root invariant.
    """
    from lawvm.core.ir import IRNode

    if not isinstance(as_of, str):
        raise TypeError(
            "IR restriction materialization as_of must be a string; "
            f"got {type(as_of).__name__}; rule_id={IR_RESTRICTION_DATE_SHAPE_RULE_ID}"
        )
    _validate_restriction_date(as_of, field_name="as_of")
    if not isinstance(node, IRNode):
        raise TypeError(
            "IR restriction materialization node must be an IRNode; "
            f"got {type(node).__name__}; rule_id={IR_RESTRICTION_DATE_SHAPE_RULE_ID}"
        )

    return _materialize_irnode_as_of_validated(node, as_of)


def materialize_ir_statute_as_of(statute: IRStatute, as_of: str) -> IRStatute:
    """Materialize an IR statute whose nodes carry restriction-date attrs."""
    from lawvm.core.ir import IRNode, IRStatute

    if not isinstance(statute, IRStatute):
        raise TypeError(
            "IR restriction materialization statute must be an IRStatute; "
            f"got {type(statute).__name__}; rule_id={IR_RESTRICTION_DATE_SHAPE_RULE_ID}"
        )
    body = materialize_irnode_as_of(statute.body, as_of) or IRNode(kind=IRNodeKind.BODY)
    supplements = tuple(
        materialized
        for supplement in statute.supplements
        if (materialized := materialize_irnode_as_of(supplement, as_of)) is not None
    )
    metadata = dict(statute.metadata)
    metadata["materialized_as_of"] = as_of
    return IRStatute(
        statute_id=statute.statute_id,
        title=statute.title,
        body=body,
        supplements=supplements,
        metadata=metadata,
    )


def irnode_to_text(node: IRNode) -> str:
    """Recursively collect all text content from an IRNode tree."""
    # Most calls in replay are on already-isolated content/heading leaves.  The
    # iterative walker below is still the canonical path for descendants, but
    # a leaf's result is exactly its own text (or the empty string), so avoid
    # allocating a one-element stack/list for that shape.
    if not node.children:
        return node.text or ""
    parts: list[str] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if current.text:
            parts.append(current.text)
        if current.children:
            stack.extend(reversed(current.children))
    return " ".join(parts)


def irnode_content_hash(
    node: IRNode | None,
    _to_text: Callable[["IRNode"], str] = irnode_to_text,
    _new_digest: Callable[[bytes], _HexDigest] = hashlib.sha256,
) -> str:
    """Return SHA-256 hex digest of irnode_to_text(node), or '' for None.

    lawvm-contract: core.ir_helpers.irnode_content_hash@1
    requires:
      - owned_irnode_or_none
    ensures:
      - hash_deterministic_hex_or_empty
    effects:
      - pure
      - deterministic
    nonclaims:
      - source_authority
      - checker_independence
    """
    if node is None:
        result = ""
    else:
        text = _to_text(node)
        result = _new_digest(text.encode("utf-8")).hexdigest()
    if (node is None and result != "") or (node is not None and len(result) != 64):
        raise ValueError("hash is empty for tombstone, 64 hex chars for live content")
    return result


def structural_subtree_hash(node: IRNode | None) -> str:
    """Return the canonical structural hash of an IRNode subtree.

    Frozen recipe (CERTIFIED_TREE_TRANSITION_TRACE_V0.md §2.2): sha256 over a
    depth-first kind/label/text byte stream with explicit separators. Unlike
    ``irnode_content_hash`` (text-only), this hash is sensitive to structure,
    labels, and ordering, so renumbers, insertions, deletions, and
    reorderings are all visible. attrs are deliberately NOT hashed
    (attrs-blindness caveat in the trace spec). Returns "" for ``None``
    (an absent subtree).
    """
    if node is None:
        return ""
    scope = _STRUCTURAL_HASH_SCOPE.get()
    if scope is not None:
        cached = scope.get(node)
        if cached is not None:
            return cached
        cached_fragment = scope.get_fragment(node)
        if cached_fragment is not None:
            digest = hashlib.sha256(cached_fragment).hexdigest()
            scope.put(node, digest)
            return digest
    h = hashlib.sha256()

    def _rec(n: IRNode) -> bytes | None:
        if scope is not None:
            cached_fragment = scope.get_fragment(n)
            if cached_fragment is not None:
                h.update(cached_fragment)
                return cached_fragment
        header = (
            str(n.kind).encode("utf-8")
            + b"\x00"
            + (n.label or "").encode("utf-8")
            + b"\x00"
            + (n.text or "").encode("utf-8")
            + b"\x01"
        )
        h.update(header)
        fragment_parts: list[bytes] | None = [header] if scope is not None else None
        fragment_size = len(header)
        for child in n.children:
            child_fragment = _rec(child)
            if fragment_parts is not None:
                if scope is None:
                    raise ValueError("structural subtree hash fragment scope unexpectedly missing")
                if child_fragment is None:
                    fragment_parts = None
                else:
                    fragment_size += len(child_fragment)
                    if fragment_size > scope.max_fragment_bytes:
                        fragment_parts = None
                    else:
                        fragment_parts.append(child_fragment)
        h.update(b"\x02")
        if fragment_parts is None:
            return None
        if scope is None:
            raise ValueError("structural subtree hash fragment scope unexpectedly missing")
        fragment_parts.append(b"\x02")
        fragment = b"".join(fragment_parts)
        scope.put_fragment(n, fragment)
        return fragment

    _rec(node)
    digest = h.hexdigest()
    if scope is not None:
        scope.put(node, digest)
    return digest


def irnode_from_dict(data: Mapping[str, JsonValue]) -> IRNode:
    """Deserialize a bare IRNode payload into an IRNode."""
    from lawvm.core.ir import FrozenDict, IRNode

    data = _ir_mapping(data, owner="IRNode payload")
    if any(key in data for key in ("schema", "producer", "version", "payload", "status")):
        raise ValueError("IRNode.from_dict expects a bare node payload; unpack the artifact envelope first")
    if "kind" not in data:
        raise ValueError("IRNode payload missing required field 'kind'")
    kind_raw = data.get("kind") or ""
    if isinstance(kind_raw, IRNodeKind):
        kind = kind_raw
    elif isinstance(kind_raw, str):
        kind = IRNodeKind(kind_raw)
    else:
        raise TypeError(f"IRNode.kind must be a string or IRNodeKind, got {type(kind_raw).__name__}")
    label = data.get("label")
    if label is not None and not isinstance(label, str):
        raise TypeError(
            "IRNode payload field 'label' must be a string or null, "
            f"got {type(label).__name__}"
        )
    text = data.get("text")
    if text is None:
        text = ""
    if not isinstance(text, str):
        raise TypeError(
            "IRNode payload field 'text' must be a string, "
            f"got {type(text).__name__}; rule_id={IR_JSON_TEXT_RULE_ID}"
        )
    attrs = _ir_mapping(
        data["attrs"] if "attrs" in data else {}, owner="IRNode payload field 'attrs'"
    )
    children = data["children"] if "children" in data else []
    if not isinstance(children, (list, tuple)):
        raise TypeError(
            "IRNode payload field 'children' must be a sequence, "
            f"got {type(children).__name__}"
        )
    for index, child in enumerate(children):
        _require_ir_mapping_shape(
            child, owner=f"IRNode payload field 'children[{index}]'"
        )
    return IRNode(
        kind=kind,
        label=label,
        text=text,
        attrs=FrozenDict(dict(attrs)),
        children=tuple(irnode_from_dict(child) for child in children),
    )


def ir_statute_from_dict(data: Mapping[str, JsonValue]) -> IRStatute:
    """Deserialize a bare IRStatute payload into an IRStatute."""
    from lawvm.core.ir import IRStatute

    data = _ir_mapping(data, owner="IRStatute payload")
    if any(key in data for key in ("schema", "producer", "version", "payload", "status")):
        raise ValueError("IRStatute.from_dict expects a bare statute payload; unpack the artifact envelope first")
    if "schedules" in data:
        raise ValueError("IRStatute.from_dict rejects schedules payload; use supplements")
    for field_name in ("statute_id", "title", "body"):
        if field_name not in data:
            raise ValueError(f"IRStatute payload missing required field {field_name!r}")
    statute_id = data["statute_id"]
    title = data["title"]
    body = data["body"]
    if not isinstance(statute_id, str):
        raise TypeError(
            "IRStatute payload field 'statute_id' must be a string, "
            f"got {type(statute_id).__name__}"
        )
    if not isinstance(title, str):
        raise TypeError(
            "IRStatute payload field 'title' must be a string, "
            f"got {type(title).__name__}"
        )
    body = _ir_mapping(body, owner="IRStatute payload field 'body'")
    serialized_supplements = data["supplements"] if "supplements" in data else []
    if not isinstance(serialized_supplements, (list, tuple)):
        raise TypeError(
            "IRStatute payload field 'supplements' must be a sequence, "
            f"got {type(serialized_supplements).__name__}"
        )
    serialized_supplements = tuple(
        _ir_mapping(supplement, owner=f"IRStatute payload field 'supplements[{index}]'")
        for index, supplement in enumerate(serialized_supplements)
    )
    metadata = _ir_mapping(
        data["metadata"] if "metadata" in data else {},
        owner="IRStatute payload field 'metadata'",
    )
    return IRStatute(
        statute_id=statute_id,
        title=title,
        body=irnode_from_dict(body),
        supplements=[irnode_from_dict(s) for s in serialized_supplements],
        metadata=metadata,
    )


_kind_str = kind_str
