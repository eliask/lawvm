"""LawVM distributable-substrate prototype — P0 primitives.

This package is the isolated, import-light home of the substrate object-model
primitives frozen:

* :mod:`lawvm.substrate.canonical_json` — the ``lawvm.canonical_json.v1``
  identity encoding, NFC-at-construction normalization, and the
  ``{object_hash, object}`` JSONL wrapper.
* :mod:`lawvm.substrate.roots` — the four named root constructors
  (``LeafHash`` / ``SetRoot`` / ``SeqRoot`` / ``MapRoot``).
* :mod:`lawvm.substrate.hashes` — the explicit three-hash split
  (raw witness / semantic object / storage blob).
* :mod:`lawvm.substrate.manifest` — the self-describing ``PackManifest``.

The canonical-JSON profile and the ``SetRoot``/``SeqRoot``/``LeafHash``
constructors are byte-for-byte re-implementations of the verified-on-disk
trust spine (``lawvm.tools.certificate_bundle``); a test in
``tests/substrate/test_canonical_json.py`` pins equality with that source so
the two implementations cannot drift.

Phase-3 layers built on those primitives:

* :mod:`lawvm.substrate.source` — source-plane lineage (``SourceRecord`` →
  ``SourceManifestation`` → ``SourceUnit`` → ``SourceBundleVersion``,
  correction events, the delta classifier, ``InitialStateEvent`` genesis).
* :mod:`lawvm.substrate.selection` — the five-axis ``StateSelectionIndex``
  (applicability facts, selection rows, mandatory candidate sets, the closed
  ``ScopePredicate``, the selection universe, and the multi-root build).
* :mod:`lawvm.substrate.checker` — the L0/L1 checker and the three-axis
  (integrity × certification × totality) verdict algebra."""

# Identity/encoding primitives only. Phase-3 layers are imported from their
# defining submodules, so ``from lawvm.substrate.canonical_json import
# JsonValue`` stays import-light and cannot cycle through core source_document.
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
    nfc,
    semantic_hash,
    unwrap_and_verify,
    wrap_row,
)
from lawvm.substrate.hashes import (
    is_sha256_identifier,
    raw_witness_hash,
    semantic_object_hash,
    storage_blob_hash,
)
from lawvm.substrate.manifest import PackLayer, PackManifest, PackProvenance
from lawvm.substrate.roots import (
    RootError,
    leaf_hash,
    map_root,
    seq_root,
    set_root,
)

__all__ = [
    "JsonValue",
    "CanonicalJsonError",
    "nfc",
    "canonical_json_bytes",
    "semantic_hash",
    "wrap_row",
    "unwrap_and_verify",
    "RootError",
    "leaf_hash",
    "seq_root",
    "set_root",
    "map_root",
    "is_sha256_identifier",
    "raw_witness_hash",
    "semantic_object_hash",
    "storage_blob_hash",
    "PackManifest",
    "PackLayer",
    "PackProvenance",
]
