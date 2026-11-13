from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.switzerland.replay_audit import (
    CHReplayAuditRow,
    CHReplayAuditStatus,
    _target_projection,
)

def _article_35c(*, observed: bool) -> IRNode:
    repeal_marker = (
        IRNode(
            IRNodeKind.P,
            text="\u00a0…",
            children=(
                IRNode(
                    IRNodeKind.BLOCK,
                    children=(IRNode(IRNodeKind.P, text=" Fassung gemäss Ziff. I des BG vom 27. Sept. 2024"),),
                ),
            ),
        )
        if observed
        else IRNode(
            IRNodeKind.P,
            text="\u00a0",
            children=(IRNode(IRNodeKind.I, text="Aufgehoben"),),
        )
    )
    return IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="35c",
                children=(
                    IRNode(
                        IRNodeKind.PARAGRAPH,
                        label="3bis",
                        children=(
                            IRNode(IRNodeKind.CONTENT, children=(repeal_marker,)),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_replay_audit_compare_projection_owns_cc_shape_only() -> None:
    address = LegalAddress((("section", "35c"),))
    observed_root, observed_rules = _target_projection(_article_35c(observed=True), address)
    replayed_root, replayed_rules = _target_projection(_article_35c(observed=False), address)

    assert observed_root == replayed_root
    assert observed_rules == (
        "ch.replay_audit.editorial_metadata_only.v1",
        "ch.replay_audit.repeal_marker_shape.v1",
    )
    assert replayed_rules == ("ch.replay_audit.repeal_marker_shape.v1",)


def _article_32e(*, substantive: bool = False) -> IRNode:
    marker = IRNode(
        IRNodeKind.P,
        text="\u00a0…",
        children=(
            IRNode(
                IRNodeKind.BLOCK,
                children=(IRNode(IRNodeKind.P, text=" Aufgehoben durch Ziff. I"),),
            ),
        ),
    )
    content_children = [marker]
    if substantive:
        content_children.append(IRNode(IRNodeKind.P, text="unowned substantive text"))
    range_marker = IRNode(
        IRNodeKind.PARAGRAPH,
        label="3–6",
        children=(
            IRNode(IRNodeKind.NUM, text="3–6"),
            IRNode(
                IRNodeKind.CONTENT,
                children=tuple(content_children),
            ),
        ),
    )
    return IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="32e",
                children=(
                    IRNode(IRNodeKind.PARAGRAPH, label="1", text="retained"),
                    range_marker,
                ),
            ),
        ),
    )


def test_replay_audit_omits_only_a_typed_repealed_paragraph_range_marker() -> None:
    address = LegalAddress((("section", "32e"),))
    observed_root, observed_rules = _target_projection(_article_32e(), address)
    replayed_root, replayed_rules = _target_projection(
        IRNode(
            IRNodeKind.BODY,
            children=(
                IRNode(
                    IRNodeKind.SECTION,
                    label="32e",
                    children=(IRNode(IRNodeKind.PARAGRAPH, label="1", text="retained"),),
                ),
            ),
        ),
        address,
    )

    assert observed_root == replayed_root
    assert observed_rules == (
        "ch.replay_audit.repealed_paragraph_range_marker.v1",
    )
    assert replayed_rules == ()


def test_replay_audit_keeps_range_marker_with_substantive_content() -> None:
    projected, rules = _target_projection(
        _article_32e(substantive=True),
        LegalAddress((("section", "32e"),)),
    )

    assert projected is not None
    assert "ch.replay_audit.repealed_paragraph_range_marker.v1" not in rules


def test_insert_projection_omits_only_the_publisher_num_witness() -> None:
    address = LegalAddress((("section", "32ebis"),))
    observed = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="32ebis",
                children=(
                    IRNode(IRNodeKind.NUM, children=(IRNode(IRNodeKind.I, text="Art. 32ebis"),)),
                    IRNode(IRNodeKind.HEADING, text="Heading"),
                    IRNode(IRNodeKind.PARAGRAPH, label="1", text="body"),
                ),
            ),
        ),
    )
    replayed = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="32ebis",
                children=(
                    IRNode(IRNodeKind.HEADING, text="Heading"),
                    IRNode(IRNodeKind.PARAGRAPH, label="1", text="body"),
                ),
            ),
        ),
    )
    observed_root, observed_rules = _target_projection(
        observed,
        address,
        omit_inserted_article_num=True,
    )
    replayed_root, replayed_rules = _target_projection(
        replayed,
        address,
        omit_inserted_article_num=True,
    )
    assert observed_root == replayed_root
    assert observed_rules == ("ch.replay_audit.inserted_article_num_editorial.v1",)
    assert replayed_rules == ()
    plain_observed, _ = _target_projection(observed, address)
    assert plain_observed != replayed_root


def test_replay_audit_normalizes_editorial_item_label_metadata_only() -> None:
    address = LegalAddress((("section", "60"),))
    observed = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="60",
                children=(
                    IRNode(
                        IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(
                                IRNodeKind.CONTENT,
                                children=(
                                    IRNode(
                                        IRNodeKind.BLOCK,
                                        children=(
                                            IRNode(
                                                IRNodeKind.ITEM,
                                                label="o. Fassung gemäss Ziff. I",
                                                children=(IRNode(IRNodeKind.P, text="new item"),),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    replayed = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="60",
                children=(
                    IRNode(
                        IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(
                                IRNodeKind.CONTENT,
                                children=(
                                    IRNode(
                                        IRNodeKind.BLOCK,
                                        children=(
                                            IRNode(
                                                IRNodeKind.ITEM,
                                                label="o.",
                                                children=(IRNode(IRNodeKind.P, text="new item"),),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    observed_root, observed_rules = _target_projection(observed, address)
    replayed_root, replayed_rules = _target_projection(replayed, address)

    assert observed_root == replayed_root
    assert observed_rules == ("ch.replay_audit.editorial_item_label_metadata.v1",)
    assert replayed_rules == ()


def test_replay_audit_projects_editorial_repealed_section_as_absent() -> None:
    root = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="35b",
                children=(
                    IRNode(
                        IRNodeKind.NUM,
                        children=(
                            IRNode(IRNodeKind.I, text="Art. 35"),
                            IRNode(IRNodeKind.I, text="b"),
                            IRNode(
                                IRNodeKind.BLOCK,
                                children=(IRNode(IRNodeKind.P, text="Aufgehoben durch Ziff. I"),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    projected, rules = _target_projection(root, LegalAddress((("section", "35b"),)))

    assert projected is None
    assert rules == ("ch.replay_audit.repealed_section_marker.v1",)


def test_replay_audit_does_not_drop_a_repeal_marker_with_substantive_content() -> None:
    root = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.SECTION,
                label="35b",
                children=(
                    IRNode(IRNodeKind.HEADING, text="A heading"),
                    IRNode(
                        IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(IRNode(IRNodeKind.P, text="Aufgehoben"),),
                    ),
                ),
            ),
        ),
    )
    projected, rules = _target_projection(root, LegalAddress((("section", "35b"),)))

    assert projected is not None
    assert "ch.replay_audit.repealed_section_marker.v1" not in rules


def test_replay_audit_only_normalizes_text_boundary_whitespace() -> None:
    address = LegalAddress((("section", "61"),))
    observed = IRNode(
        IRNodeKind.BODY,
        children=(IRNode(IRNodeKind.SECTION, label="61", children=(IRNode(IRNodeKind.P, text=" text "),)),),
    )
    replayed = IRNode(
        IRNodeKind.BODY,
        children=(IRNode(IRNodeKind.SECTION, label="61", children=(IRNode(IRNodeKind.P, text="text"),)),),
    )
    observed_root, observed_rules = _target_projection(observed, address)
    replayed_root, replayed_rules = _target_projection(replayed, address)
    assert observed_root == replayed_root
    assert observed_rules == ("ch.replay_audit.text_boundary_whitespace_normalized.v1",)
    assert replayed_rules == ()

    internal = IRNode(
        IRNodeKind.BODY,
        children=(IRNode(IRNodeKind.SECTION, label="61", children=(IRNode(IRNodeKind.P, text="te  xt"),)),),
    )
    internal_root, internal_rules = _target_projection(internal, address)
    assert internal_root != replayed_root
    assert internal_rules == ()


def test_audit_status_says_comparison_not_enacted_continuity() -> None:
    assert CHReplayAuditStatus.COMPARED_EXACT.value == "compared_exact"
    assert CHReplayAuditStatus.COMPARED_DIVERGENT.value == "compared_divergent"
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_EXACT")
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_DIVERGENT")
    values = {item.value for item in CHReplayAuditStatus}
    assert "replayed_exact" not in values
    assert "replayed_divergent" not in values
    assert "enacted_continuity" not in values
    row = CHReplayAuditRow(
        transition_id="transition",
        target_label="61",
        impact_ids=("impact",),
        status=CHReplayAuditStatus.COMPARED_EXACT,
    )
    payload = row.to_jsonable()
    assert payload["status"] == "compared_exact"
    assert payload["authorizes_mutation"] is False
    assert payload["replay_authorized"] is False
