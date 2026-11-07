"""Address-closed legal-state value V1: closure of one complete positive forest.

Synthetic forests only. The real-path exercise is in
``test_selected_legal_state_cut.py``.
"""

import inspect
from dataclasses import replace

import pytest

import lawvm.core.address_closed_legal_state as address_closed_legal_state
from lawvm.core.address_closed_legal_state import (
    ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1,
    AddressClosedClosureProduced,
    AddressClosedClosureRefusalCode,
    AddressClosedClosureUnavailable,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AttachmentCompleteness,
    DocumentaryCompartmentEvidence,
    DocumentaryCompartmentKind,
    LegalStateScope,
    LegalTitleText,
    NegativeOccupancyOutsideProfile,
    ProjectionAttributeEvidence,
    TitleNotEstablished,
    address_closed_legal_node_commitment,
    close_address_closed_legal_state,
    index_address_closed_legal_value,
    project_address_closed_value_to_ir_statute,
    same_address_closed_legal_value,
)
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import materialize_irnode_as_of, structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.state_head import canonical_state_head


_TITLE = LegalTitleText(text="Laki kokeesta")


def _section(label: str, text: str, **attrs: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        attrs={"eId": f"sec_{label}", **attrs},
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
    )


def _forest(
    *sections: IRNode,
    scope: LegalStateScope = LegalStateScope.FULL_WORK,
    title: LegalTitleText | TitleNotEstablished = _TITLE,
    attachments: tuple[IRNode, ...] = (),
    completeness: AttachmentCompleteness = AttachmentCompleteness.COMPLETE,
    documentary: tuple[DocumentaryCompartmentEvidence, ...] = (),
) -> AddressClosedForestInput:
    return AddressClosedForestInput(
        work_reference="2099/1",
        expression_reference="2099/1@fin",
        scope=scope,
        title=title,
        body=IRNode(kind=IRNodeKind.BODY, children=sections),
        attachments=attachments,
        attachment_completeness=completeness,
        documentary=documentary,
    )


def _value(forest: AddressClosedForestInput) -> AddressClosedLegalStateValue:
    outcome = close_address_closed_legal_state(forest)
    assert type(outcome) is AddressClosedClosureProduced
    return outcome.value


def _codes(outcome: object) -> set[AddressClosedClosureRefusalCode]:
    assert type(outcome) is AddressClosedClosureUnavailable
    return {refusal.code for refusal in outcome.refusals}


def test_full_work_value_closes_title_body_and_attachments_with_explicit_order() -> None:
    annex = IRNode(kind=IRNodeKind.ANNEX, label="1", children=(IRNode(kind=IRNodeKind.P, text="Liite"),))
    value = _value(_forest(_section("1", "Yksi"), _section("2", "Kaksi"), attachments=(annex,)))
    assert value.state.compartments == ("title", "body", "attachments")
    assert [locus.locus_id for locus in value.state.loci] == [
        "title:",
        "body:",
        "body:0",
        "body:0/0",
        "body:1",
        "body:1/0",
        "attachments:0",
        "attachments:0/0",
    ]
    # Explicit occupancy: every forest node has exactly one positive locus, and
    # the negative side is the nominal outside-profile variant, not an empty set.
    assert len({locus.locus_id for locus in value.state.loci}) == len(value.state.loci)
    assert type(value.negative_occupancy) is NegativeOccupancyOutsideProfile
    assert project_address_closed_value_to_ir_statute(value).supplements == (annex,)
    swapped = _value(_forest(_section("2", "Kaksi"), _section("1", "Yksi"), attachments=(annex,)))
    assert not same_address_closed_legal_value(value, swapped)


def test_restrict_start_date_changes_the_v1_root_but_not_structural_subtree_hash_v0() -> None:
    early = _section("1", "Sama", RestrictStartDate="2020-01-01")
    late = _section("1", "Sama", RestrictStartDate="2030-01-01")
    # MIN-ROOT-01: the attrs-blind V0 trace hash is equal and stays so.
    assert structural_subtree_hash(early) == structural_subtree_hash(late)
    # ...while the shared restriction primitive distinguishes the two states.
    assert materialize_irnode_as_of(early, "2026-01-01") is not None
    assert materialize_irnode_as_of(late, "2026-01-01") is None
    assert address_closed_legal_node_commitment(early) != address_closed_legal_node_commitment(late)
    assert not same_address_closed_legal_value(_value(_forest(early)), _value(_forest(late)))


def test_commitment_strength_v1_refines_v0_and_differs_from_canonical_state_head_only_by_profile() -> None:
    """The Bend commitment-strength pairs, read at the V1 node commitment.

    V0 conflates the RestrictStartDate pair and attr absent vs present; V1 and
    ``canonical_state_head`` separate both. ``canonical_state_head`` still
    commits a ``class`` string. V1 does not place that string outside the root:
    the key is unclassified, so the node has no V1 commitment.
    """

    def node(attrs: dict[str, str], text: str = "x") -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label="1", text=text, attrs=attrs)

    pairs = {
        "restrict_start_date": (
            node({"RestrictStartDate": "2020-01-01"}),
            node({"RestrictStartDate": "2021-06-01"}),
        ),
        "attr_absent_vs_present": (node({}), node({"RestrictStartDate": "2020-01-01"})),
        "text_differs": (node({}, "x"), node({}, "y")),
        "identical": (node({"RestrictStartDate": "2020-01-01"}), node({"RestrictStartDate": "2020-01-01"})),
    }
    observed = {
        name: (
            structural_subtree_hash(a) == structural_subtree_hash(b),
            address_closed_legal_node_commitment(a) == address_closed_legal_node_commitment(b),
            canonical_state_head(a) == canonical_state_head(b),
        )
        for name, (a, b) in pairs.items()
    }
    assert observed == {
        "restrict_start_date": (True, False, False),
        "attr_absent_vs_present": (True, False, False),
        "text_differs": (False, False, False),
        "identical": (True, True, True),
    }
    classed = node({"class": "border"})
    assert structural_subtree_hash(classed) == structural_subtree_hash(node({}))
    assert canonical_state_head(classed) != canonical_state_head(node({}))
    with pytest.raises(ValueError, match="outside the V1 attr profile"):
        address_closed_legal_node_commitment(classed)


def test_core_does_not_name_a_finnish_class_classifier() -> None:
    """The closure takes no classifier, and core does not import Finland."""
    source = inspect.getsource(address_closed_legal_state)
    assert "lawvm.finland" not in source
    assert "importlib" not in source
    assert "presentational_ir_class" not in source
    assert "_PRESENTATIONAL_CLASS_TOKENS" not in source
    assert set(inspect.signature(close_address_closed_legal_state).parameters) == {"forest"}


def test_element_identifier_is_legal_and_class_is_not_projection() -> None:
    """Identifiers stay in the value. A class string is not projection evidence."""
    first = _value(_forest(_section("1", "Sama")))
    renamed = _value(_forest(replace(_section("1", "Sama"), attrs={"eId": "sec_other"})))
    assert ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1["eId"].value == "admitted_legal"
    assert "class" not in ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1
    assert not same_address_closed_legal_value(first, renamed)

    plain = close_address_closed_legal_state(_forest(_section("1", "Sama")))
    assert type(plain) is AddressClosedClosureProduced
    assert plain.projection == ()
    for value in ("border", "omission", "corrigendum", "frame-all", "colsep-1 rowsep-1"):
        withheld = close_address_closed_legal_state(_forest(_section("1", "Sama", **{"class": value})))
        assert _codes(withheld) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
        assert type(withheld) is AddressClosedClosureUnavailable
    table = close_address_closed_legal_state(
        _forest(IRNode(kind=IRNodeKind.TABLE, attrs={"class": "frame-all"}))
    )
    assert _codes(table) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
    with pytest.raises(ValueError, match="projection-evidence attr"):
        ProjectionAttributeEvidence(locus_id="body:0", key="eId", value="sec_1")
    with pytest.raises(ValueError, match="projection-evidence attr"):
        ProjectionAttributeEvidence(locus_id="body:0", key="class", value="frame-all")
    with pytest.raises(ValueError, match="projection-evidence attr"):
        ProjectionAttributeEvidence(locus_id="body:0", key="class", value="omission")
    with pytest.raises(ValueError, match="projection-evidence attr"):
        ProjectionAttributeEvidence(locus_id="body:0", key="class", value="corrigendum")


def _marked(text: str, attrs: dict[str, object]) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"eId": "sec_1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text, attrs=attrs),),
    )


def test_inline_markup_record_is_named_tuple_valued_projection_outside_the_root() -> None:
    """Owner ruling 2026-11-06 §3: the FI parse's inline-markup record is presentational."""
    italic = close_address_closed_legal_state(_forest(_marked("Sama", {"lawvm_source_inline_tags": ("i",)})))
    bold_italic = close_address_closed_legal_state(
        _forest(_marked("Sama", {"lawvm_source_inline_tags": ("b", "i")}))
    )
    plain = close_address_closed_legal_state(_forest(_marked("Sama", {})))
    assert ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1["lawvm_source_inline_tags"].value == "projection_evidence"
    assert type(italic) is AddressClosedClosureProduced
    assert type(bold_italic) is AddressClosedClosureProduced
    assert type(plain) is AddressClosedClosureProduced
    assert italic.value.value_root == bold_italic.value.value_root == plain.value.value_root
    assert [(row.locus_id, row.key, row.value) for row in italic.projection] == [
        ("body:0/0", "lawvm_source_inline_tags", ("i",))
    ]
    assert italic.value.body.children[0].children[0].attrs == {"lawvm_source_inline_tags": ("i",)}
    retexted = _value(_forest(_marked("Toinen", {"lawvm_source_inline_tags": ("i",)})))
    assert retexted.value_root != italic.value.value_root


@pytest.mark.parametrize(
    "key, value",
    [
        ("lawvm_source_inline_tags", ()),
        ("lawvm_source_inline_tags", ("i", "")),
        ("lawvm_source_inline_tags", ("i", 1)),
        ("lawvm_source_inline_tags", "i"),
        ("eId", ("sec_1",)),
    ],
)
def test_classified_attr_of_the_wrong_shape_withholds(key: str, value: object) -> None:
    outcome = close_address_closed_legal_state(_forest(_marked("x", {key: value})))
    assert _codes(outcome) == {AddressClosedClosureRefusalCode.ATTRIBUTE_SHAPE}


@pytest.mark.parametrize(
    "key, value",
    [("lawvm_source_inline_tags", ()), ("lawvm_source_inline_tags", ("i", "")), ("lawvm_source_inline_tags", "i")],
)
def test_projection_evidence_row_carries_its_attrs_shape(key: str, value: str | tuple[str, ...]) -> None:
    with pytest.raises(TypeError, match="attr's shape"):
        ProjectionAttributeEvidence(locus_id="body:0/0", key=key, value=value)
    assert ProjectionAttributeEvidence(locus_id="body:0/0", key="lawvm_source_inline_tags", value=("i",)).value == ("i",)


@pytest.mark.parametrize(
    "attrs",
    [
        {"lawvm_private_marker": "1"},
        {"lawvm_source_inline_marks": ("i",)},
        {"lawvm_source_inline_tags": ("i",), "lawvm_private_marker": ("i",)},
    ],
)
def test_unknown_attr_withholds_whatever_its_shape(attrs: dict[str, object]) -> None:
    outcome = close_address_closed_legal_state(_forest(_marked("x", attrs)))
    assert _codes(outcome) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}


@pytest.mark.parametrize("tags", [("sub",), ("sup",), ("i", "sub"), ("b", "sup"), ("mark",), ("span",), ("i", "span")])
def test_inline_markup_that_can_carry_meaning_is_unclassified(tags: tuple[str, ...]) -> None:
    """``x<sup>2</sup>`` flattens to ``x2``: a record naming sub, sup, span (whose
    source class the record drops) or an unknown tag is not presentational, so
    the value withholds rather than lose it."""
    outcome = close_address_closed_legal_state(_forest(_marked("x2", {"lawvm_source_inline_tags": tags})))
    assert _codes(outcome) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
    assert type(outcome) is AddressClosedClosureUnavailable
    assert outcome.refusals[0].locus_id == "body:0/0"
    with pytest.raises(ValueError, match="not classified"):
        ProjectionAttributeEvidence(locus_id="body:0/0", key="lawvm_source_inline_tags", value=tags)


def test_every_presentational_inline_tag_is_projection() -> None:
    tags = ("b", "em", "i", "strong", "u")
    produced = close_address_closed_legal_state(_forest(_marked("x", {"lawvm_source_inline_tags": tags})))
    plain = close_address_closed_legal_state(_forest(_marked("x", {})))
    assert type(produced) is AddressClosedClosureProduced and type(plain) is AddressClosedClosureProduced
    assert produced.value.value_root == plain.value.value_root
    assert [row.value for row in produced.projection] == [tags]


@pytest.mark.parametrize(
    "key, first, second",
    [("eId", "sec_1", "sec_1a"), ("RestrictStartDate", "2024-01-01", "2024-02-01")],
)
def test_meaning_bearing_attr_beside_inline_markup_still_changes_the_root(
    key: str, first: str, second: str
) -> None:
    def root(value: str) -> str:
        return _value(
            _forest(_marked("x", {"lawvm_source_inline_tags": ("i",), key: value}))
        ).value_root

    assert ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1[key].value == "admitted_legal"
    assert root(first) != root(second)


def test_absent_label_and_empty_label_are_distinct_legal_values() -> None:
    absent = IRNode(kind=IRNodeKind.SECTION, label=None, children=(IRNode(kind=IRNodeKind.P, text="x"),))
    empty = replace(absent, label="")
    assert structural_subtree_hash(absent) == structural_subtree_hash(empty)
    assert address_closed_legal_node_commitment(absent) != address_closed_legal_node_commitment(empty)


def test_unclassified_attr_withholds_the_value_and_names_its_locus() -> None:
    outcome = close_address_closed_legal_state(_forest(_section("1", "x", lawvm_private_marker="1")))
    assert _codes(outcome) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
    assert type(outcome) is AddressClosedClosureUnavailable
    assert outcome.refusals[0].locus_id == "body:0"


def test_full_work_requires_an_established_title_and_complete_attachments() -> None:
    outcome = close_address_closed_legal_state(
        _forest(
            _section("1", "x"),
            title=TitleNotEstablished(reason="compatibility default title"),
            completeness=AttachmentCompleteness.UNRESOLVED,
        )
    )
    assert _codes(outcome) == {
        AddressClosedClosureRefusalCode.TITLE_NOT_ESTABLISHED,
        AddressClosedClosureRefusalCode.ATTACHMENTS_UNRESOLVED,
    }


def test_documentary_node_in_the_legal_forest_withholds_and_declared_evidence_stays_outside() -> None:
    preamble = IRNode(kind=IRNodeKind.PREAMBLE, children=(IRNode(kind=IRNodeKind.P, text="Johtolause"),))
    assert _codes(close_address_closed_legal_state(_forest(preamble, _section("1", "x")))) == {
        AddressClosedClosureRefusalCode.DOCUMENTARY_NODE_IN_LEGAL_COMPARTMENT
    }
    evidence = (
        DocumentaryCompartmentEvidence(kind=DocumentaryCompartmentKind.PREAMBLE, source_root="sha256:preamble"),
    )
    with_evidence = close_address_closed_legal_state(_forest(_section("1", "x"), documentary=evidence))
    assert type(with_evidence) is AddressClosedClosureProduced
    assert with_evidence.documentary == evidence
    assert same_address_closed_legal_value(with_evidence.value, _value(_forest(_section("1", "x"))))


def test_a_body_fragment_cannot_fill_a_full_statute_slot() -> None:
    body = (_section("1", "x"),)
    fragment = _value(_forest(*body, scope=LegalStateScope.BODY_FRAGMENT, title=TitleNotEstablished(reason="fragment")))
    full = _value(_forest(*body))
    assert fragment.state.compartments == ("body",)
    assert not same_address_closed_legal_value(fragment, full)
    with pytest.raises(ValueError, match="cannot fill a full-statute slot"):
        project_address_closed_value_to_ir_statute(fragment)
    carrying = close_address_closed_legal_state(
        _forest(*body, scope=LegalStateScope.BODY_FRAGMENT, attachments=(IRNode(kind=IRNodeKind.ANNEX),))
    )
    assert _codes(carrying) == {AddressClosedClosureRefusalCode.FRAGMENT_CARRIES_FULL_WORK_COMPARTMENT}


def test_hand_built_value_cannot_carry_a_population_its_forest_lacks() -> None:
    value = _value(_forest(_section("1", "x"), _section("2", "y")))
    other = _value(_forest(_section("1", "x")))
    with pytest.raises(ValueError, match="locus population of the forest"):
        replace(value, state=other.state)
    with pytest.raises(ValueError, match="value root"):
        replace(value, value_root=other.value_root)
    with pytest.raises(ValueError, match="established title"):
        replace(value, title=None)


def test_deleting_and_rebuilding_the_derived_index_answers_identically() -> None:
    value = _value(_forest(_section("1", "x"), _section("2", "y")))
    first = index_address_closed_legal_value(value)
    rebuilt = index_address_closed_legal_value(value)
    assert first is not rebuilt
    assert dict(first.node_by_locus) == dict(rebuilt.node_by_locus)
    assert dict(first.children_by_locus) == dict(rebuilt.children_by_locus)
    assert first.node_by_locus["body:1"] is value.body.children[1]
    assert set(first.node_by_locus) == {locus.locus_id for locus in value.state.loci if locus.locus_id != "title:"}
    del first
    assert index_address_closed_legal_value(value).value_root == value.value_root
