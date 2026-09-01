"""Core-owned certificate hash helpers (spec §3.1 / §3.4).

Shared hash profile used by core audit modules and ``lawvm.tools.certificate_bundle``.
Core must not import tools; this module is the canonical owner of the leaf/payload
hash vocabulary the certificate spec §3.1.1 / §3.4 defines.
"""

import hashlib
from collections.abc import Mapping, Sequence
from lawvm.substrate.canonical_json import (
    JsonValue,
    canonical_json_bytes as _substrate_canonical_json_bytes,
)

D_PROJECTION_PAYLOAD = "lawvm.projection_payload.v0"

def canonical_json_bytes(obj) -> bytes:
    """UTF-8 bytes of the canonical JSON encoding (§3.1 frozen profile)."""
    return _substrate_canonical_json_bytes(obj)


def _rendered(digest: hashlib._Hash) -> str:
    return "sha256:" + digest.hexdigest()


def leaf_hash(domain: str, obj) -> str:
    """``LeafHash(domain, obj)`` per certificate spec §3.1.1."""
    h = hashlib.sha256()
    h.update(b"lawvm:" + domain.encode("utf-8") + b"\x00")
    h.update(canonical_json_bytes(obj))
    return _rendered(h)


def _sha256_rendered(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def projection_hash_view(
    payload: Mapping[str, JsonValue], excluded_members: Sequence[str]
) -> Mapping[str, JsonValue]:
    """Certificate spec §3.4 hash view: payload minus declared run-provenance."""
    excluded = set(excluded_members)
    return {k: v for k, v in payload.items() if k not in excluded}


def projection_payload_hash(
    payload: Mapping[str, JsonValue], excluded_members: Sequence[str]
) -> str:
    """``projection_hash`` per certificate spec §3.4 (hash-view normalized)."""
    return leaf_hash(D_PROJECTION_PAYLOAD, projection_hash_view(payload, excluded_members))
