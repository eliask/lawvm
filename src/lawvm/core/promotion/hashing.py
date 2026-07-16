"""Domain-separated content-addressed hashing for promotion carriers.

Every promotion carrier id / root is a ``"sha256:"``-prefixed full 64-hex digest
of a *domain-separated* canonical JSON encoding. Domain separation is mandatory:
two structurally-identical payloads of DIFFERENT carrier kinds (or different
root kinds within one carrier) must not collide, or a value could be replayed as
a different commitment. The domain string is mixed into the pre-image, so
``content_hash("execution_permit.v1", x)`` and ``content_hash("candidate_claim.v1", x)``
differ even when ``x`` is identical.

Conventions (matching the repo's newest reliance-grade carriers —
``build_consumption``, ``certified_transition``, ``provenance``):

* canonical JSON: ``sort_keys=True``, ``separators=(",",":")``, ``ensure_ascii=True``;
  enums -> ``.value``; frozen dataclasses -> sorted-field dict; tuples/lists ->
  arrays; mappings -> key-sorted objects; ``None`` preserved; ``date``/``datetime``
  -> ISO string. Floats are REJECTED (no non-deterministic float text in an id).
* ``set_root`` hashes a sorted-deduplicated id set — a stable multiset/set root
  used for candidate-set, receipt-set, and account roots (mirrors
  ``build_consumption.consumed_subject_root``). Order-independence is the point.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any

# Byte that never appears in canonical JSON; separates domain tag from payload.
_DOMAIN_SEP = "\x1f"


def _canonical_value(value: Any) -> Any:
    """Recursively reduce ``value`` to a JSON-canonicalizable primitive tree.

    Deterministic and lossless-for-identity: the reduction is injective enough
    that two carriers with different load-bearing content reduce to different
    trees. Unknown/opaque objects raise rather than hash their ``repr`` (an
    opaque object in an authority id is a silent forgery surface).
    """
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        # A float in a content id is a determinism hazard (platform repr drift).
        raise TypeError("promotion hashing refuses float values in content ids")
    if isinstance(value, Enum):
        return _canonical_value(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return "b64:" + value.hex()
    if is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: _canonical_value(getattr(value, f.name))
            for f in sorted(fields(value), key=lambda x: x.name)
        }
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key in value:
            if not isinstance(key, str):
                raise TypeError(
                    f"promotion hashing requires string mapping keys, got {type(key).__name__}"
                )
            out[key] = _canonical_value(value[key])
        return out
    if isinstance(value, (Sequence, frozenset, set)) and not isinstance(value, (str, bytes)):
        if isinstance(value, (frozenset, set)):
            # Sets are order-free; canonicalize by sorted canonical-json of members.
            return sorted(
                (_canonical_value(v) for v in value),
                key=lambda v: json.dumps(v, sort_keys=True, separators=(",", ":")),
            )
        return [_canonical_value(v) for v in value]
    raise TypeError(
        f"promotion hashing cannot canonicalize {type(value).__name__} — "
        "add an explicit reduction rather than hashing an opaque object"
    )


def canonical_json(value: Any) -> str:
    """Deterministic canonical JSON string for ``value`` (no hashing)."""
    return json.dumps(
        _canonical_value(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def content_hash(domain: str, value: Any) -> str:
    """Domain-separated content id: ``"sha256:" + hex`` over ``domain \x1f canonical_json(value)``."""
    if not domain:
        raise ValueError("content_hash requires a non-empty domain tag")
    pre_image = (domain + _DOMAIN_SEP + canonical_json(value)).encode("utf-8")
    return "sha256:" + hashlib.sha256(pre_image).hexdigest()


def set_root(domain: str, ids: Iterable[str]) -> str:
    """Order-independent root over a set of ids (sorted + deduplicated).

    Used for candidate-set / receipt-set / account roots. Deduplication and
    sorting make the root a function of the *set*, not insertion order.
    """
    canonical_ids = sorted({str(i) for i in ids})
    return content_hash(domain, canonical_ids)
