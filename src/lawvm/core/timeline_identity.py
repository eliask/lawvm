"""Checked hash boundary for timeline identity projections.

Every timeline identity root crosses this module after its semantic owner has
produced a JSON projection.  The boundary refuses scalar subtypes, dynamic
container shapes, and cyclic containers before delegating unchanged
projections to the captured substrate hash implementation.  It therefore
validates existing identity bytes without introducing a second projection or
changing hashes for exact inputs.
"""

from hashlib import sha256 as _substrate_sha256
from collections.abc import Callable, ItemsView
from typing import Never, Protocol

from lawvm.substrate.canonical_json import (
    JsonValue,
    _canonical_json_bytes_after_exact_tree,
    canonical_json_bytes,
    is_exact_json_tree,
)

TIMELINE_IDENTITY_PROJECTION_RULE_ID = (
    "core.timeline.identity_projection_scalar_shape.v1"
)
TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID = (
    "core.timeline.identity_projection_cycle.v1"
)

_DICT_ITEMS = dict.items
_CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES = canonical_json_bytes
_CAPTURED_SUBSTRATE_SHA256 = _substrate_sha256
_CAPTURED_EXACT_JSON_TREE = is_exact_json_tree


class _HexDigest(Protocol):
    def hexdigest(self) -> str: ...


class TimelineIdentityProjectionError(TypeError):
    """A timeline identity input violates the closed projection shape."""


def timeline_identity_projection_error(
    *,
    path: str,
    expected: str,
    _error_type: type[TimelineIdentityProjectionError] = (
        TimelineIdentityProjectionError
    ),
    _rule_id: str = TIMELINE_IDENTITY_PROJECTION_RULE_ID,
) -> Never:
    """Raise the nominal refusal used by the timeline identity boundary."""

    raise _error_type(f"{_rule_id}: {path} must be {expected}")


_CAPTURED_TIMELINE_IDENTITY_PROJECTION_ERROR = timeline_identity_projection_error


def require_exact_timeline_identity_projection(
    value: JsonValue,
    *,
    path: str,
    _dict_items: Callable[
        [dict[str, JsonValue]], ItemsView[str, JsonValue]
    ] = _DICT_ITEMS,
    _projection_error: Callable[..., Never] = timeline_identity_projection_error,
    _is_exact_tree: Callable[[JsonValue], bool] = _CAPTURED_EXACT_JSON_TREE,
) -> JsonValue:
    """Refuse non-exact or cyclic JSON scalar and container species."""

    # Polymorphic paths and supplied item readers must retain eager evaluation.
    try:
        exact = type(path) is str and _dict_items is dict.items and _is_exact_tree(value)
    except RecursionError:
        # Even an iterative scan needs a call frame. The located loop below
        # decides admission when the caller has no spare frame for the scan.
        exact = False
    if exact:
        return value
    active: set[int] = set()
    pending: list[tuple[JsonValue, str, bool, bool]] = [(value, path, False, False)]

    def reject_cycle(cycle_path: str) -> Never:
        if _projection_error is _CAPTURED_TIMELINE_IDENTITY_PROJECTION_ERROR:
            _projection_error(
                path=cycle_path,
                expected="an acyclic JSON tree",
                _rule_id=TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID,
            )
        _projection_error(
            path=cycle_path,
            expected="an acyclic JSON tree",
        )

    while pending:
        candidate, candidate_path, is_mapping_key, exiting = pending.pop()
        if exiting:
            active.remove(id(candidate))
            continue
        if is_mapping_key:
            if type(candidate) is not str:
                _projection_error(
                    path=candidate_path,
                    expected="an exact str",
                )
            continue
        candidate_type = type(candidate)
        if candidate is None or candidate_type in {str, int, bool}:
            continue
        if candidate_type is list:
            candidate_id = id(candidate)
            if candidate_id in active:
                reject_cycle(candidate_path)
            active.add(candidate_id)
            pending.append((candidate, candidate_path, False, True))
            pending.extend(
                (nested, f"{candidate_path}[{index}]", False, False)
                for index, nested in reversed(tuple(enumerate(candidate)))
            )
            continue
        if candidate_type is dict:
            candidate_mapping = candidate
            candidate_id = id(candidate)
            if candidate_id in active:
                reject_cycle(candidate_path)
            active.add(candidate_id)
            pending.append((candidate, candidate_path, False, True))
            for key, nested in reversed(tuple(_dict_items(candidate_mapping))):
                pending.append((nested, f"{candidate_path}.{key}", False, False))
                pending.append((key, f"{candidate_path}.<key>", True, False))
            continue
        _projection_error(
            path=candidate_path,
            expected="an exact JSON scalar, list, or mapping",
        )
    return value


_CAPTURED_TIMELINE_IDENTITY_PROJECTION = require_exact_timeline_identity_projection


def timeline_identity_hash(
    body: JsonValue,
    *,
    path: str = "timeline.identity",
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
    _canonical_json_bytes: Callable[[JsonValue], bytes] = (
        _CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES
    ),
    _sha256: Callable[[bytes], _HexDigest] = _CAPTURED_SUBSTRATE_SHA256,
) -> str:
    """Validate a complete timeline projection, then hash unchanged bytes."""

    if (
        _validate_projection is _CAPTURED_TIMELINE_IDENTITY_PROJECTION
        and _canonical_json_bytes is _CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES
        and type(path) is str
    ):
        try:
            exact = _CAPTURED_EXACT_JSON_TREE(body)
        except RecursionError:
            # Match the validator's frame-budget fallback before its located
            # walk supplies the typed result or diagnostic.
            exact = False
        if exact:
            encoded = _canonical_json_bytes_after_exact_tree(body)
        else:
            projection = _validate_projection(body, path=path)
            encoded = _canonical_json_bytes(projection)
    else:
        projection = _validate_projection(body, path=path)
        encoded = _canonical_json_bytes(projection)
    digest = _sha256(encoded)
    return "sha256:" + digest.hexdigest()


def timeline_identity_hex_digest(
    body: JsonValue,
    *,
    path: str = "timeline.identity",
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
    _canonical_json_bytes: Callable[[JsonValue], bytes] = (
        _CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES
    ),
    _sha256: Callable[[bytes], _HexDigest] = _CAPTURED_SUBSTRATE_SHA256,
) -> str:
    """Return the checked bare hex digest for internal cache/tie-break keys.

    Selection caches compare this exact value against previously stored keys, so
    the ``sha256:`` root prefix of :func:`timeline_identity_hash` would change
    their bytes.  Both forms cross the same projection validation and substrate
    hash; timeline-facing roots use the prefixed form.
    """

    if (
        _validate_projection is _CAPTURED_TIMELINE_IDENTITY_PROJECTION
        and _canonical_json_bytes is _CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES
        and type(path) is str
    ):
        try:
            exact = _CAPTURED_EXACT_JSON_TREE(body)
        except RecursionError:
            # Match the validator's frame-budget fallback before its located
            # walk supplies the typed result or diagnostic.
            exact = False
        if exact:
            encoded = _canonical_json_bytes_after_exact_tree(body)
        else:
            projection = _validate_projection(body, path=path)
            encoded = _canonical_json_bytes(projection)
    else:
        projection = _validate_projection(body, path=path)
        encoded = _canonical_json_bytes(projection)
    return _sha256(encoded).hexdigest()
