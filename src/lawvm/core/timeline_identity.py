"""Checked hash boundary for timeline identity projections.

Every timeline identity root crosses this module after its semantic owner has
produced a JSON projection.  The boundary refuses scalar subtypes and dynamic
container shapes before delegating unchanged projections to the captured
substrate hash implementation.  It therefore validates existing identity
bytes without introducing a second projection or changing hashes for exact
inputs.
"""

from hashlib import sha256 as _substrate_sha256
from typing import Never

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

TIMELINE_IDENTITY_PROJECTION_RULE_ID = (
    "core.timeline.identity_projection_scalar_shape.v1"
)

_DICT_ITEMS = dict.items
_CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES = canonical_json_bytes
_CAPTURED_SUBSTRATE_SHA256 = _substrate_sha256


class TimelineIdentityProjectionError(TypeError):
    """A timeline identity input has projection-incongruent scalar shape."""


def timeline_identity_projection_error(*, path: str, expected: str) -> Never:
    """Raise the nominal refusal used by the timeline identity boundary."""

    raise TimelineIdentityProjectionError(
        f"{TIMELINE_IDENTITY_PROJECTION_RULE_ID}: {path} must be {expected}"
    )


def require_exact_timeline_identity_projection(
    value: JsonValue,
    *,
    path: str,
) -> JsonValue:
    """Refuse non-exact JSON scalar and container species recursively."""

    value_type = type(value)
    if value is None or value_type in {str, int, bool}:
        return value
    if value_type is list:
        for index, nested in enumerate(value):
            require_exact_timeline_identity_projection(
                nested,
                path=f"{path}[{index}]",
            )
        return value
    if value_type is dict:
        for key, nested in _DICT_ITEMS(value):
            if type(key) is not str:
                timeline_identity_projection_error(
                    path=f"{path}.<key>",
                    expected="an exact str",
                )
            require_exact_timeline_identity_projection(
                nested,
                path=f"{path}.{key}",
            )
        return value
    timeline_identity_projection_error(
        path=path,
        expected="an exact JSON scalar, list, or mapping",
    )


def timeline_identity_hash(
    body: JsonValue,
    *,
    path: str = "timeline.identity",
) -> str:
    """Validate a complete timeline projection, then hash unchanged bytes."""

    projection = require_exact_timeline_identity_projection(body, path=path)
    canonical_bytes = _CAPTURED_SUBSTRATE_CANONICAL_JSON_BYTES(projection)
    return "sha256:" + _CAPTURED_SUBSTRATE_SHA256(canonical_bytes).hexdigest()
