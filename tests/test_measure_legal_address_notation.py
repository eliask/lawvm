"""Census arithmetic for the legal-address notation measurement."""

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind

from scripts.measure_legal_address_notation import (
    AddressCensus,
    addresses_from_statute,
)


def test_duplicate_siblings_receive_ordinals_and_candidate_savings() -> None:
    body = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="2",
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="10",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="3"),
                ),
            ),
        ),
    )
    statute = IRStatute(statute_id="x", title="x", body=body)
    addresses = list(addresses_from_statute(statute))
    census = AddressCensus(jurisdiction="synthetic")
    for address in addresses:
        census.observe(address)

    assert census.addresses == 5
    assert census.duplicate_ordinals == 2
    assert census.explicit_resets >= 1
    assert census.default_steps >= 1
    assert census.compact_chars < census.fully_tagged_chars
    report = census.to_json()
    chapter = next(row for row in report["empirical_best_successor"] if row["parent"] == "chapter")
    assert chapter["best_child"] == "section"
    assert chapter["matches_candidate"] is True
