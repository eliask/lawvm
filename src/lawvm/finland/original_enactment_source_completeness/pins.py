"""Pinned identities for the Finnish 2023/127 original-enactment join.

Provisional construction pins from the J4 design. Not a schema freeze, not
profile adoption, and not a completeness certificate.
"""

from typing import Literal

from lawvm.finland.compiler_source_selection.universe import (
    reviewed_farchive_revision_id,
)

ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID = "fi_original_enactment_source_w3a_primary_v0"
ORIGINAL_ENACTMENT_EXACT_REVISION_SET_ID = (
    "fi_original_enactment_source_exact_revision_v1"
)
ORIGINAL_ENACTMENT_SELECTION_POLICY_ID = (
    "fi_original_enactment_w3a_select_exact_revision_v1"
)
ORIGINAL_ENACTMENT_SCOPE: Literal["original_enactment_xml"] = "original_enactment_xml"
ORIGINAL_ENACTMENT_WORK_ID: Literal["2023/127"] = "2023/127"
ORIGINAL_ENACTMENT_LANGUAGE: Literal["fi"] = "fi"

ORIGINAL_ENACTMENT_LOCATOR = "finlex://sd/2023/127/fin/main.xml"
ORIGINAL_ENACTMENT_DIGEST = (
    "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
)
ORIGINAL_ENACTMENT_BYTE_LENGTH = 18157
ORIGINAL_ENACTMENT_REVISION_ID = reviewed_farchive_revision_id(ORIGINAL_ENACTMENT_DIGEST)

REQ_BASE_METADATA = "req:fi_base_metadata:2023/127"
REQ_BASE_STRUCTURE = "req:fi_base_structure:2023/127"
REQ_BASE_PAYLOAD_TEXT = "req:fi_base_payload_text:2023/127"
CANONICAL_REQUIREMENT_IDS: tuple[str, ...] = (
    REQ_BASE_METADATA,
    REQ_BASE_STRUCTURE,
    REQ_BASE_PAYLOAD_TEXT,
)

AMENDMENT_REQUIREMENT_ID = "req:fi_amendment_instruction:2026/87→2023/127"
AMENDMENT_DIGEST = (
    "5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae"
)
AMENDMENT_LABELS: tuple[str, str] = ("3", "4")
LATER_AMENDMENT_DIGESTS: tuple[str, ...] = (AMENDMENT_DIGEST,)

PAIRING_GROUP = "original_enactment_fi"
ASSEMBLY_PAIRING_GROUP = "consolidated_akn"

# Same byte observation the assembly binding already reports to the
# base-source-set arm. Not a second gap rule.
ABRIDGED_GAP_MARKER = b"Puuttuu luvut"

FRAGMENT_CONTENT_PROFILE_ID = "fi_plain_direct_section_content_v1"
FRAGMENT_COMPOSITION_PROFILE_ID = (
    "fi_plain_section_body_fragment_origin_composition_v1"
)
FRAGMENT_CLAIMED_SCOPE = "plain_section_body_fragment"

TRACK_B_PROFILE_ID = "fi_scoped_source_legal_topology_transparent_direct_section_v0"
TRACK_B_CITE_CHECK_ROOT = (
    "sha256:4c00a0e0e70478af664d5ef2ea9e8d6964f0abb0fb7e07ba5456f1767c099fdc"
)

ACT_SURFACE_IDS: tuple[str, ...] = (
    "meta",
    "preface",
    "preamble",
    "body",
    "statuteProvisionsWrapper",
    "conclusions",
)
SECTION_IDS: tuple[str, ...] = tuple(f"sec_{index}" for index in range(1, 10))
COMPARTMENT_ROW_IDS: tuple[str, ...] = (
    "compartment:body",
    "compartment:attachment",
    "compartment:supplement",
    "compartment:publication_media",
)
DENOMINATOR_MEMBER_IDS: tuple[str, ...] = (
    ACT_SURFACE_IDS + SECTION_IDS + COMPARTMENT_ROW_IDS
)

RECORDING_INCLUDED_LEGAL_CONTENT = "IncludedLegalContent"
RECORDING_PUBLICATION_WITNESS = "publication_witness"

OPEN_STOPS: tuple[str, ...] = (
    "STOP-C-SCOPE-COMPLETE",
    "STOP-C-P1-NOT-ORIGINAL-ENACTMENT",
    "STOP-C-P2-NOT-ORIGIN",
)

# Closed non-members. They stay on the remainder and off the fi denominator.
REMAINDER_ROWS: tuple[tuple[str, str, str], ...] = (
    (
        "finlex://sd/2023/127/swe/main.xml",
        "621dd1ec06568dea5ee1fbfc76d96e0a9d219f54b0e82fc5da1a0a32830920b0",
        "swedish_expression_outside_fi_requirement",
    ),
    (
        "finlex://sd/2026/87/fin/main.xml",
        AMENDMENT_DIGEST,
        "amending_act_population_3",
    ),
    (
        "finlex://sd/2026/87/swe/main.xml",
        "2483130620ff38d3cae85fec5d359f0b908bd3dcf71a75b0213d8c69903fb374",
        "swedish_amending_act_outside_fi",
    ),
    (
        "finlex://sd-cons/2023/127/fin@20230127/main.xml",
        "0f3cac0bc5ce6d9781ab16988db02adce7ecea1812ac445d175294cdc649f7c0",
        "live_consolidation",
    ),
    (
        "finlex://sd-cons/2023/127/fin@20260087/main.xml",
        "268edbf09e4588742d76ce742f164cf8ff92b5a36e34e2a218083268b639ad10",
        "live_consolidation_after_amending_stamp",
    ),
    (
        "finlex://html/ajantasa/2023/127",
        "514ea25bc5a4851c50b8f18f734573759401eb30ac4ccb13a30d791c2f9cada5",
        "html_page_not_original_xml",
    ),
)

HTML_PUBLICATION_LOCATOR = "finlex://html/ajantasa/2023/127"
HTML_PUBLICATION_DIGEST = (
    "514ea25bc5a4851c50b8f18f734573759401eb30ac4ccb13a30d791c2f9cada5"
)

POPULATION_ORIGINAL = "original_complete_source"
POPULATION_FRAGMENT = "fragment_content"
POPULATION_AMENDMENT = "amendment_citation"

ASSEMBLY_REVISION_PREFIX_LEN = 16

# Content families. The multi-paragraph id keeps the design name. The
# admitted grammar is the frozen XML shape (intro + paragraph), not the
# design §7.3 sketch of ordered ``p`` children.
INLINE_PRESERVED_PARAGRAPH_FAMILY_ID = "fi_content_inline_preserved_paragraph_v0"
MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID = "fi_content_multi_paragraph_subsection_v0"
OPERATIVE_TABLE_FAMILY_ID = "fi_content_operative_table_v0"
ABSENCE_SEARCH_RULE_ID = "fi_original_enactment_absence_search_v0"
