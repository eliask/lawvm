"""Schema, profile, and domain constants for independent predecessor capture.

Internal evidence-file contract only. Emission remains BANK; no mint, serving,
or public schema freeze.
"""

from typing import Final

SCHEMA_ID: Final[str] = "fi.independent_predecessor_capture.internal.v1"
CAPTURE_PROFILE_ID: Final[str] = "fi_native_xml_static_seed_capture_v1"
# v1.3: bind precommit_digest to the recoverable precommit *record* (not the
# native XML digest); validate archive/member custody bytes and source-use
# locators against the archive owner; bind precommit reference to the work's
# digest premise; validate upstream projection via SourceReadProducer /
# SourceReadClaim / SourceReadAccount / Finding / SourceBundleAdmission owners
# with exact field types (no coercion). Continues the v1.1 substrate
# leaf_hash/seq_root artifact recipe.
CAPTURE_PROFILE_VERSION: Final[str] = "1.3"

# Explicit scoped root recipe for this internal schema version: substrate
# ``leaf_hash`` / ``seq_root`` over domain-tagged canonical JSON payloads
# (``ensure_ascii=False`` UTF-8 compact form via ``canonical_json_bytes``).
# Distinct from a raw UTF-8 JSON concatenation preimage; named so digests are
# not silently reinterpreted under a different promise.
ARTIFACT_DIGEST_RECIPE: Final[str] = (
    "substrate.leaf_hash+seq_root.domain_tagged_canonical_json.v1"
)
ARTIFACT_DIGEST_RECIPE_COMPAT: Final[str] = (
    "bounded_internal_amendment:"
    "design_utf8_named_domain_field_preimage_deferred;"
    "substrate_leaf_hash_seq_root_required_for_profile_v1.1"
)

# Capture-adapter identity owner (distinct from incumbent entrypoint pin).
CAPTURE_ADAPTER_MODULE: Final[str] = (
    "lawvm.finland.independent_predecessor_capture.native_xml_static_seed"
    "::capture_native_xml_static_seed"
)

DOMAIN_ENVELOPE: Final[str] = "fi.independent_predecessor_capture.envelope"
DOMAIN_ARTIFACT: Final[str] = "fi.independent_predecessor_capture.artifact"
DOMAIN_BASE_PAYLOAD: Final[str] = "fi.independent_predecessor_capture.base_payload"
DOMAIN_SEED_VECTOR: Final[str] = "fi.independent_predecessor_capture.seed_vector"
DOMAIN_MANIFEST: Final[str] = "fi.independent_predecessor_capture.frozen_input_manifest"
DOMAIN_SOURCE_BASIS: Final[str] = "fi.independent_predecessor_capture.source_basis"

EMISSION_BANK: Final[str] = "BANK"
CHECKED_ORIGIN_NOT_MINTED: Final[str] = "NOT_MINTED"
FOUR_A_NOT_CLEARED: Final[str] = "NOT_CLEARED"

EXPRESSION_ROLE_PREMISE: Final[str] = (
    "supplied_exact_native_xml_bytes_not_maintained_base_selection"
)
REVISION_LABEL_ORIGIN: Final[str] = (
    "witness_local_rev:farchive_alias_not_publisher_revision"
)
NORMALIZATION_PROFILE_VALUE: Final[str] = "native_finlex"

# Phases required when overall disposition is complete_capture.
REQUIRED_COMPLETE_PHASES: Final[tuple[str, ...]] = (
    "open_corpus_store",
    "read_source_staged",
    "digest_precommit_bind",
    "statute_context_from_xml",
    "retain_base_ir_jsonable",
    "enumerate_static_seed_rows",
    "bind_seed_rows_to_nodes",
)

# Declared not-invoked stages for this static profile (must match invocation
# exclusions and NOT_INVOKED_BY_PROFILE phase rows).
PROFILE_NOT_INVOKED_STAGES: Final[tuple[str, ...]] = (
    "prepare_replay_plan",
    "extract_inline_corrections",
    "load_spine_base_ir",
    "pdf_supplement_acquisition",
    "paired_expression_projection",
    "compile_timelines_ex",
    "from_xml_with_body_source",
)

# Owned custody-bind phase: emitted on the failure path after a staged read
# returns, so a custody check failure cannot rewrite the read receipt into
# "no result obtained". Successful captures bind custody inside the read path
# without a separate COMPLETE row (bank digests unchanged).
PHASE_BIND_RETAINED_BYTE_CUSTODY: Final[str] = "bind_retained_byte_custody"

# Closed phase vocabulary for this profile. Undeclared phase names are refused.
PERMITTED_CAPTURE_PHASES: Final[frozenset[str]] = frozenset(
    REQUIRED_COMPLETE_PHASES
    + PROFILE_NOT_INVOKED_STAGES
    + (PHASE_BIND_RETAINED_BYTE_CUSTODY,)
)

# Exact incumbent entrypoint symbols for this profile (src/lawvm/-relative).
ENTRYPOINT_CORPUS_STORE: Final[str] = "corpus_store.py::get_corpus_store"
ENTRYPOINT_READ_STAGED: Final[str] = "corpus_store.py::CorpusStore.read_source_staged"
ENTRYPOINT_FROM_XML: Final[str] = "finland/statute.py::StatuteContext.from_xml"
ENTRYPOINT_IR_TO_JSON: Final[str] = "core/ir.py::IRNode.to_jsonable_dict"
ENTRYPOINT_IR_STATUTE: Final[str] = "core/ir.py::IRStatute"
ENTRYPOINT_SEED_ROWS: Final[str] = (
    "core/timeline_occurrence.py::_timeline_base_seed_rows"
)
ENTRYPOINT_SEED_NODES: Final[str] = (
    "core/timeline_occurrence.py::_iter_timeline_base_seed_nodes"
)
ENTRYPOINT_SEED_IDENTITY: Final[str] = (
    "core/timeline_identity.py::timeline_identity_hash"
)

SEED_ROW_SCHEMA: Final[str] = "timeline.base_seed_occurrence.internal.v2"

# Precommitted native digests from governing Int-P / retained reviews.
# Keys are work_id; values are full SHA-256 hex of native archive bytes.
PRECOMMITTED_NATIVE_DIGESTS: Final[dict[str, str]] = {
    "2023/127": (
        "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
    ),
    "2024/716": (
        "291f267d59faeef841a19af80264fe9255db40fcc56a8132e2a4dd82b74416e4"
    ),
    "2002/1248": (
        "388772366fc9793d01de006b6033f4b3aa13ac261fe7a62f39414045de72bd32"
    ),
    "2009/1182": (
        "43cc1d9e621573ff9bf4a8569a3533d38e616cae5c65b3b758f0f2b2997b64df"
    ),
}

# 1990/1295 was not pinned in the Int-P design review. Retain the separately
# observed digest from provision-elaboration review evidence as a supplied
# exact-source premise (not maintained selection).
SUPPLIED_PREMISE_NATIVE_DIGESTS: Final[dict[str, str]] = {
    "1990/1295": (
        "0456813647757de9159ca9b0a063a0506239160460304e7648cfe859321e9393"
    ),
}

PRIMARY_WORK_ID: Final[str] = "2023/127"
REPLICATION_WORK_ID: Final[str] = "2024/716"
CONTROL_WORK_IDS: Final[tuple[str, ...]] = (
    "2002/1248",
    "2009/1182",
    "1990/1295",
)
CAPTURE_WORK_IDS: Final[tuple[str, ...]] = (
    PRIMARY_WORK_ID,
    REPLICATION_WORK_ID,
    *CONTROL_WORK_IDS,
)

DIGEST_PRECOMMIT_REF: Final[dict[str, str]] = {
    "2023/127": (
        'evidence/native-seed-precommit.md#native-byte-digests'
    ),
    "2024/716": (
        'evidence/native-seed-precommit.md#native-byte-digests'
    ),
    "2002/1248": (
        'evidence/native-seed-precommit.md#native-byte-digests'
    ),
    "2009/1182": (
        'evidence/native-seed-precommit.md#native-byte-digests'
    ),
    "1990/1295": (
        'evidence/native-control-precommit.md#native-byte-digests'
    ),
}

# SHA-256 of the recoverable precommit *record* file (fragment stripped).
# Distinct from PRECOMMITTED_NATIVE_DIGESTS / expected_content_digest.
PRECOMMIT_RECORD_DIGESTS: Final[dict[str, str]] = {
    'evidence/native-seed-precommit.md': (
        "01a867558e79309aa7524d5cc4955b102ba3a7bff1f53d6c080661bc8d1ba914"
    ),
    (
        'evidence/native-control-precommit.md'
    ): (
        "376d3091d45fe60653d5bac57d34c1724ca5c827943339c3b1f95fae5f37d562"
    ),
}
