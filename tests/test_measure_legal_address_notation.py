"""Synthetic census checks for raw IR paths and canonical legal addresses.

No archives. The canonical rows come from the timeline address owner; the
raw rows are the original walker and are allowed to disagree.
"""

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind

from scripts.measure_legal_address_notation import (
    MODE_CANONICAL,
    MODE_RAW,
    WITNESS_LIMIT,
    AddressCensus,
    canonical_address_nodes,
    classify_label,
    decode_address,
    encode_address,
    iter_raw_address_entries,
    measure_statute,
)


def _body(*children: IRNode, supplements: tuple[IRNode, ...] = ()) -> IRStatute:
    return IRStatute(
        statute_id="synthetic",
        title="synthetic",
        body=IRNode(kind=IRNodeKind.BODY, label=None, children=children),
        supplements=supplements,
    )


def _sections(statute: IRStatute, mode: str) -> list[LegalAddress]:
    if mode == MODE_CANONICAL:
        return [address for address, node in canonical_address_nodes(statute) if node.kind == IRNodeKind.SECTION]
    return [
        address
        for address, node, _parent in iter_raw_address_entries(statute)
        if node.kind == IRNodeKind.SECTION
    ]


def test_one_section_child_has_no_ordinal() -> None:
    statute = _body(IRNode(kind=IRNodeKind.SECTION, label="1"))
    addresses = _sections(statute, MODE_CANONICAL)
    assert len(addresses) == 1
    assert addresses[0].path == (("section", "1"),)
    assert addresses[0].ordinals == ()
    census = measure_statute(statute, mode=MODE_CANONICAL)
    assert census.leaf_duplicate_ordinal_addresses == 0
    assert census.ancestor_only_ordinal_addresses == 0


def test_two_section_children_receive_ordinals_one_and_two() -> None:
    statute = _body(
        IRNode(kind=IRNodeKind.SECTION, label="1"),
        IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    addresses = _sections(statute, MODE_CANONICAL)
    assert [address.ordinals for address in addresses] == [((0, 1),), ((0, 2),)]
    census = measure_statute(statute, mode=MODE_CANONICAL)
    assert census.leaf_duplicate_ordinal_addresses == 2
    assert census.ancestor_only_ordinal_addresses == 0


def test_duplicate_sections_under_unlabeled_wrappers_differ_by_mode() -> None:
    statute = _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            label=None,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        ),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            label=None,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        ),
    )
    canonical = _sections(statute, MODE_CANONICAL)
    raw = _sections(statute, MODE_RAW)
    assert [address.path for address in canonical] == [
        (("section", "1"),),
        (("section", "1"),),
    ]
    assert [address.ordinals for address in canonical] == [((0, 1),), ((0, 2),)]
    assert all("hcontainer" not in [kind for kind, _label in address.path] for address in canonical)
    assert all(any(kind == "hcontainer" for kind, _label in address.path) for address in raw)
    assert raw[0].path != canonical[0].path
    # Raw distinguishes the wrappers, so the section ordinal is inherited.
    assert all(address.ordinal_at(len(address.path) - 1) is None for address in raw)
    assert [address.ordinals for address in raw] == [((1, 1),), ((1, 2),)]
    canonical_census = measure_statute(statute, mode=MODE_CANONICAL)
    raw_census = measure_statute(statute, mode=MODE_RAW)
    assert canonical_census.leaf_duplicate_ordinal_addresses == 2
    assert canonical_census.ancestor_only_ordinal_addresses == 0
    assert raw_census.leaf_duplicate_ordinal_addresses == 2
    assert raw_census.ancestor_only_ordinal_addresses == 2
    assert canonical_census.label_class_counts["missing"] == 0
    assert raw_census.label_class_counts["missing"] >= 1
    assert canonical_census.label_class_counts["present_empty"] == 0


def test_unlabeled_wrapper_is_absent_from_the_canonical_path() -> None:
    statute = _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            label=None,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )
    )
    canonical = _sections(statute, MODE_CANONICAL)
    raw = _sections(statute, MODE_RAW)
    assert canonical[0].path == (("section", "1"),)
    assert canonical[0].ordinals == ()
    assert any(kind == "hcontainer" for kind, _label in raw[0].path)
    assert "hcontainer" not in [kind for kind, _label in canonical[0].path]


def test_empty_label_is_not_quoted_and_slash_label_is() -> None:
    assert classify_label(None) == "missing"
    assert classify_label("") == "present_empty"
    assert classify_label("10") == "ordinary_unquoted"
    assert classify_label("a b") == "whitespace_bearing"
    assert classify_label("a/b") == "delimiter_bearing"
    assert classify_label("ä") == "other_unicode"
    assert classify_label("(1)") == "other_reserved"
    statute = _body(
        IRNode(kind=IRNodeKind.SECTION, label=""),
        IRNode(kind=IRNodeKind.SECTION, label="a/b"),
    )
    census = measure_statute(statute, mode=MODE_CANONICAL)
    assert census.label_class_counts["present_empty"] == 1
    assert census.label_class_counts["delimiter_bearing"] == 1
    assert census.label_class_counts["missing"] == 0
    assert census.quoted_label_nodes == 1
    empty = LegalAddress(path=(("section", ""),))
    slash = LegalAddress(path=(("section", "a/b"),))
    assert encode_address(empty) == 's:""'
    assert encode_address(slash) == 's:"a/b"'
    assert encode_address(empty) != encode_address(slash)


def test_direct_edge_is_not_multiplied_by_grandchildren() -> None:
    statute = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="10",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    ),
                ),
            ),
        )
    )
    census = measure_statute(statute, mode=MODE_CANONICAL)
    assert census.direct_edge_counts[("chapter", "section")] == 1
    assert census.serialized_path_transition_counts[("chapter", "section")] == 3
    assert census.direct_edge_counts[("section", "subsection")] == 2
    assert census.direct_node_counts["chapter"] == 1
    assert census.serialized_path_component_counts["chapter"] == 4
    assert census.leaf_duplicate_ordinal_addresses == 2
    assert census.encoding_failures == 0
    assert census.round_trip_failures == 0
    assert census.collisions == 0


def test_verbose_short_and_elided_lengths_use_the_candidate_table() -> None:
    address = LegalAddress(
        path=(("chapter", "2"), ("section", "10"), ("subsection", "1")),
    )
    verbose = encode_address(address, "verbose")
    short = encode_address(address, "short_tag")
    elided = encode_address(address, "elided")
    assert verbose == "chapter:2/section:10/subsection:1"
    assert short == "ch:2/s:10/ss:1"
    assert elided == "ch:2/10/1"
    assert len(verbose) > len(short) > len(elided)
    for spelling in (verbose, short, elided):
        assert decode_address(spelling) == address


def test_rooted_ordinal_facet_round_trips() -> None:
    # LegalAddress.special accepts FacetKind. No limitation to record.
    address = LegalAddress(
        path=(("section", "1"), ("subsection", "2")),
        ordinals=((1, 2),),
        root="supplements",
        special=FacetKind.HEADING,
    )
    spellings = {
        "verbose": "@supplements/section:1/subsection:2~2!h",
        "short_tag": "@supplements/s:1/ss:2~2!h",
        "elided": "@supplements/s:1/2~2!h",
    }
    for mode, expected in spellings.items():
        encoded = encode_address(address, mode)
        assert encoded == expected
        decoded = decode_address(encoded)
        assert decoded.path == address.path
        assert decoded.root == address.root
        assert decoded.ordinals == address.ordinals
        assert decoded.special == address.special
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),),
    )
    owned = [
        item
        for item in canonical_address_nodes(_body(supplements=(schedule,)))
        if item[1].kind == IRNodeKind.PARAGRAPH
    ]
    assert len(owned) == 1
    owned_address, _node = owned[0]
    assert owned_address.root == "supplements"
    assert owned_address.ordinals == ()
    decoded = decode_address(encode_address(owned_address))
    assert decoded.path == owned_address.path
    assert decoded.root == owned_address.root
    assert decoded.ordinals == owned_address.ordinals
    assert decoded.special == owned_address.special


def test_different_addresses_do_not_share_an_encoding() -> None:
    addresses = [
        LegalAddress(path=(("section", "1"),)),
        LegalAddress(path=(("section", "1"),), ordinals=((0, 1),)),
        LegalAddress(path=(("section", "1"),), root="supplements"),
        LegalAddress(path=(("section", "1"),), special=FacetKind.HEADING),
        LegalAddress(path=(("paragraph", "1"),)),
        LegalAddress(path=(("p", "1"),)),
        LegalAddress(path=(("section", ""),)),
        LegalAddress(path=(("section", "a/b"),)),
    ]
    for mode in ("verbose", "short_tag", "elided"):
        encodings = [encode_address(address, mode) for address in addresses]
        assert len(encodings) == len(set(encodings))
        for address, encoded in zip(addresses, encodings, strict=True):
            decoded = decode_address(encoded)
            assert decoded.path == address.path
            assert decoded.root == address.root
            assert decoded.ordinals == address.ordinals
            assert decoded.special == address.special


def test_witnesses_are_capped() -> None:
    census = AddressCensus(jurisdiction="synthetic", mode=MODE_CANONICAL)
    for index in range(WITNESS_LIMIT + 3):
        census.remember_witness("quote", {"index": index})
    assert len(census.witnesses["quote"]) == WITNESS_LIMIT
