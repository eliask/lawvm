"""Admission control pairs for the Finnish CTSF wording-elision rules.

Each rule in ``lawvm.finland.ctsf_fi_rules`` ships the four control-pair
obligations ``core/ctsf_admission_gate`` checks, projected under
``FI_CTSF_WORDING_ELISIONS`` (the tuple the FI CTSF call sites pass).
"""

from dataclasses import replace

from lawvm.core.ctsf import CTSFNode
from lawvm.core.ctsf_admission_gate import (
    CTSFEditorialRule,
    CongruenceCase,
    ControlPair,
    WitnessCase,
)
from lawvm.finland.ctsf_fi_rules import (
    DIGIT_ITEM_RENESTING_RULE_ID,
    FI_CTSF_WORDING_ELISIONS,
    FORMER_WORDING_RULE_ID,
    MOMENTTI_ORDINAL_RULE_ID,
)
from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode


def _wf(text: str) -> tuple[SemanticStructureFacet, ...]:
    return (SemanticStructureFacet(kind="wording", text=text),)


def _unit(kind: str, label: str, *, text: str = "") -> SemanticStructureNode:
    return SemanticStructureNode(
        kind=kind,
        label=label,
        label_basis="explicit",
        facets=_wf(text) if text else (),
    )


def _apply_substitute_3(node: SemanticStructureNode) -> SemanticStructureNode:
    # Amendment substitutes new wording into 3 §; oracle later appends the
    # former-wording banner editorially.
    return _unit("section", "3", text="Uusi teksti tässä.")


def _apply_substitute_3_ctsf(node: CTSFNode) -> CTSFNode:
    return replace(node, normalized_text="Uusi teksti tässä", elisions=())


_RULE_FORMER_WORDING = CTSFEditorialRule(
    rule_id=FORMER_WORDING_RULE_ID,
    jurisdiction="fi",
    believed_spec=(
        "A Finlex 'Aiempi sanamuoto kuuluu:' block is the superseded prior "
        "wording — an editorial escape hatch a 1-D consolidation uses to show "
        "what the text used to say.  No amendment addresses it; the block from "
        "the marker to end of the wording facet is elided before normalization."
    ),
    falsifier=(
        "A consolidation where the 'aiempi sanamuoto' block carries live "
        "operative content the current text depends on, so eliding it "
        "suppresses a real text divergence."
    ),
    ledger_glue_id="fi.lens.aiempi_sanamuoto_elision",
    wording_elisions=FI_CTSF_WORDING_ELISIONS,
    unamended_control_pairs=(
        ControlPair(
            label="clean current text vs banner-appended",
            left=_unit("section", "3", text="Uusi teksti tässä."),
            right=_unit(
                "section",
                "3",
                text="Uusi teksti tässä. Aiempi sanamuoto kuuluu: Vanha teksti oli tämä.",
            ),
        ),
    ),
    quoted_payload_control_pairs=(
        ControlPair(
            label="quoted payload vs banner-appended oracle",
            left=_unit("section", "3", text="Uusi teksti tässä."),
            right=_unit(
                "section",
                "3",
                text="Uusi teksti tässä. Aiempi sanamuoto kuuluu: aiempi.",
            ),
        ),
    ),
    congruence_cases=(
        CongruenceCase(
            label="substitute 3 § then banner appears",
            pre=_unit("section", "3", text="vanha teksti"),
            apply_fn=_apply_substitute_3,
            apply_ctsf=_apply_substitute_3_ctsf,
        ),
    ),
    witness_cases=(
        WitnessCase(
            label="aiempi sanamuoto elision witness",
            node=_unit(
                "section",
                "3",
                text="Uusi teksti tässä. Aiempi sanamuoto kuuluu: Vanha teksti oli tämä.",
            ),
        ),
    ),
)


def _apply_substitute_mom2(node: SemanticStructureNode) -> SemanticStructureNode:
    return _unit("subsection", "2", text="uusi momenttiteksti")


def _apply_substitute_mom2_ctsf(node: CTSFNode) -> CTSFNode:
    return replace(node, normalized_text="uusi momenttiteksti", elisions=())


_RULE_MOMENTTI_ORDINAL = CTSFEditorialRule(
    rule_id=MOMENTTI_ORDINAL_RULE_ID,
    jurisdiction="fi",
    believed_spec=(
        "Finlex renders a momentti's wording with its own ordinal prefixed "
        "('2. <text>'); LawVM carries that number in the label/badge only. The "
        "leading 'N.' that DUPLICATES the unit's own label is presentation "
        "redundant with the label (which the amendment grammar addresses "
        "separately); it is elided label-aware, only when N equals the label."
    ),
    falsifier=(
        "A momentti whose wording legitimately begins with a number equal to its "
        "label as OPERATIVE content (not the ordinal rendering), so stripping the "
        "'N.' prefix drops real text the grammar could quote."
    ),
    ledger_glue_id="fi.lens.grammar_text_normalization",
    wording_elisions=FI_CTSF_WORDING_ELISIONS,
    unamended_control_pairs=(
        # (a) untouched momentti: source-as-enacted (no ordinal) vs oracle's
        # ordinal-prefixed rendering of the same momentti must project equal.
        ControlPair(
            label="unamended momentti ordinal vs clean",
            left=_unit("subsection", "2", text="momentin teksti"),
            right=_unit("subsection", "2", text="2. momentin teksti"),
        ),
    ),
    quoted_payload_control_pairs=(
        # (b) freshly-substituted momentti: quoted payload vs ordinal-prefixed oracle.
        ControlPair(
            label="quoted payload vs ordinal-prefixed oracle",
            left=_unit("subsection", "2", text="uusi momenttiteksti"),
            right=_unit("subsection", "2", text="2. uusi momenttiteksti"),
        ),
    ),
    congruence_cases=(
        CongruenceCase(
            label="substitute 2 mom wording",
            pre=_unit("subsection", "2", text="momentin teksti"),
            apply_fn=_apply_substitute_mom2,
            apply_ctsf=_apply_substitute_mom2_ctsf,
        ),
    ),
    witness_cases=(
        WitnessCase(
            label="momentti ordinal elision witness",
            node=_unit("subsection", "2", text="2. momentin teksti"),
        ),
    ),
)


def _apply_substitute_item3(node: SemanticStructureNode) -> SemanticStructureNode:
    return _unit("item", "3", text="uusi kohdan teksti")


def _apply_substitute_item3_ctsf(node: CTSFNode) -> CTSFNode:
    return replace(node, normalized_text="uusi kohdan teksti", elisions=())


_RULE_DIGIT_ITEM_RENESTING = CTSFEditorialRule(
    rule_id=DIGIT_ITEM_RENESTING_RULE_ID,
    jurisdiction="fi",
    believed_spec=(
        "A Finlex flat digit-item ('N) <text>') keeps its ordinal in the wording; "
        "LawVM renests flat digit-items into merged item children carrying the "
        "number in the label only (the flat→merged digit-renesting encoding). The "
        "leading 'N)' that DUPLICATES the item's own label is presentation "
        "redundant with the label (addressed separately by the grammar); it is "
        "elided label-aware, only when N equals the item label."
    ),
    falsifier=(
        "A merged/flat encoding pair where stripping the 'N)' prefix merges two "
        "items the grammar's own quoted-span matcher would distinguish, so the "
        "renesting elision hides a real content divergence rather than an "
        "encoding difference."
    ),
    ledger_glue_id="fi.lens.grammar_text_normalization",
    wording_elisions=FI_CTSF_WORDING_ELISIONS,
    unamended_control_pairs=(
        # (a) untouched item: source-as-enacted (merged, no prefix) vs oracle's
        # flat 'N)'-prefixed rendering of the same item must project equal.
        ControlPair(
            label="unamended flat digit-item vs merged",
            left=_unit("item", "3", text="kohdan teksti"),
            right=_unit("item", "3", text="3) kohdan teksti"),
        ),
    ),
    quoted_payload_control_pairs=(
        # (b) freshly-substituted item: quoted payload vs flat-prefixed oracle.
        ControlPair(
            label="quoted payload vs flat-prefixed oracle",
            left=_unit("item", "3", text="uusi kohdan teksti"),
            right=_unit("item", "3", text="3) uusi kohdan teksti"),
        ),
    ),
    congruence_cases=(
        CongruenceCase(
            label="substitute 3 kohta wording",
            pre=_unit("item", "3", text="kohdan teksti"),
            apply_fn=_apply_substitute_item3,
            apply_ctsf=_apply_substitute_item3_ctsf,
        ),
    ),
    witness_cases=(
        WitnessCase(
            label="digit-item renesting elision witness",
            node=_unit("item", "3", text="3) kohdan teksti"),
        ),
    ),
)


_FI_RULES: tuple[CTSFEditorialRule, ...] = (
    _RULE_FORMER_WORDING,
    _RULE_MOMENTTI_ORDINAL,
    _RULE_DIGIT_ITEM_RENESTING,
)


def fi_ctsf_editorial_rules() -> tuple[CTSFEditorialRule, ...]:
    """Return the FI CTSF editorial rules, each evaluated under the FI elisions."""
    return _FI_RULES


__all__ = ["fi_ctsf_editorial_rules"]
