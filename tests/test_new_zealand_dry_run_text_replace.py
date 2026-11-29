import dataclasses
import json

import pytest

from tests.fixtures.nz_text_amendment import amendment_xml, with_history_note, xml_version

from lawvm.core.ir import LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.new_zealand.actual_replay import build_actual_replay
from lawvm.new_zealand.chain_replay import SKIP_TEXT_OCCURRENCE_MISMATCH, build_chain_replay
from lawvm.new_zealand.dry_run import (
    NZ_DRY_RUN_NOT_IN_SCOPE_BLOCKED_OPERATION_WITNESS,
    NZ_DRY_RUN_NOT_IN_SCOPE_NON_TEXT_REPLACE_FAMILY,
    NZ_DRY_RUN_NOT_IN_SCOPE_TEXT_REPLACE_UNSUPPORTED_SELECTOR,
    NZ_DRY_RUN_REFUSED_NO_REPEAL_CANDIDATE_RULE_ID,
    NZ_DRY_RUN_REFUSED_TARGET_RECOVERED_RULE_ID,
    NZ_DRY_RUN_REFUSED_TEXT_OLD_TEXT_OCCURRENCE_MISMATCH_RULE_ID,
    NZ_DRY_RUN_REFUSED_TEXT_SCOPE_NOT_SINGLE_OCCURRENCE_RULE_ID,
    NZ_DRY_RUN_SCOPE_SELECTED_FAMILY_TEXT_REPLACE,
    NZ_DRY_RUN_TEXT_REPLACE_AGREES_RULE_ID,
    NZ_DRY_RUN_TEXT_RESIDUAL_NEW_TEXT_ABSENT_RULE_ID,
    NZ_DRY_RUN_TEXT_RESIDUAL_OLD_TEXT_REMAINS_RULE_ID,
    NZDryRunRefusal,
    _substitute_node_text,
    build_dry_run_repeal,
    scope_from_arg,
)
from lawvm.new_zealand.effect_candidates import (
    NZCanonicalEffectCandidateReport,
    NZCanonicalEffectCandidateRow,
    build_effect_candidate_preflight,
    build_effect_candidate_surface,
)
from lawvm.new_zealand.effect_readiness import build_effect_readiness_surface
from lawvm.new_zealand.instruction_workqueue import NZTextSubstitutionScope, build_instruction_workqueue
from lawvm.new_zealand.operation_surface import build_operation_surface
from lawvm.new_zealand.payload_surface import build_payload_surface
from lawvm.new_zealand.source_tree import (
    NZInstructionOccurrence, NZInstructionOccurrenceKind, NZSourceDocument, NZSourceNode,
    parse_nz_source_document, parse_nz_source_document_v1,
)

_WORK_ID = "act_public_2005_87"
_BEFORE_VERSION = "act_public_2005_87_en_2017-04-19"
_AFTER_VERSION = "act_public_2005_87_en_2019-10-24"

# Section 108(1): before carries the old phrase once; sibling 108(2) untouched.
_BEFORE_XML = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>An application must be in the prescribed form.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# On-or-after: 108(1) reflects the substitution (prescribed form -> approved
# form), 108(2) unchanged.
_AFTER_XML_AGREES = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>An application must be in the approved form.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# On-or-after where the new_text contains the old_text as a substring: the
# oracle legitimately still carries "prescribed form" once (inside the new
# phrase). This is the new-superset-of-old case that must still agree.
_AFTER_XML_SUPERSET_AGREES = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>An application must be in the prescribed form approved by the chief executive.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# On-or-after where the substitution was NOT reflected: 108(1) still says
# "prescribed form" and nothing else changed.
_AFTER_XML_OLD_REMAINS = _BEFORE_XML

# On-or-after where another window change overwrote 108(1) entirely: neither the
# old nor the new phrase is present.
_AFTER_XML_NEW_ABSENT = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>An application is dealt with under regulations.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""


# Deletion fixtures: an omit-only deletion removes "in the prescribed form"
# from 108(1). The agreeing oracle no longer carries that span; the residual
# oracle still carries it (deletion not reflected).
_AFTER_XML_DELETION_AGREES = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>An application must be.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# Each-place fixtures: 108(1) carries the old phrase TWICE; an each-place
# substitution must rewrite BOTH occurrences. Sibling 108(2) untouched.
_BEFORE_XML_EACH_PLACE = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>A party may apply to the Principal Judge, and the Principal Judge may make an order.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# On-or-after: BOTH occurrences rewritten (Principal Judge -> Chief Judge).
_AFTER_XML_EACH_PLACE_AGREES = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>A party may apply to the Chief Judge, and the Chief Judge may make an order.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""

# On-or-after where only ONE of the two occurrences was rewritten: the oracle
# still carries the old phrase once that the each-place candidate removed. This
# is a residual (substitution not fully reflected), never a false agreement.
_AFTER_XML_EACH_PLACE_ONE_REMAINS = b"""\
<act>
  <body>
    <prov id="DLM360602" deletion-status=""><label>108</label><heading>Forms</heading>
      <prov.body>
        <subprov id="DLM360602s1"><label>1</label><para><text>A party may apply to the Chief Judge, and the Principal Judge may make an order.</text></para></subprov>
        <subprov id="DLM360602s2"><label>2</label><para><text>The Registrar keeps the register.</text></para></subprov>
      </prov.body></prov>
    <prov id="DLM360603" deletion-status=""><label>109</label><heading>Neighbour</heading>
      <prov.body><para><text>Neighbour text.</text></para></prov.body></prov>
  </body>
</act>
"""


class _FakeArchive:
    def __init__(self, rows: dict[str, bytes]) -> None:
        self.rows = rows

    def get(self, locator: str, *, at: object | None = None) -> bytes | None:
        return self.rows.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        prefix = pattern[:-1] if pattern.endswith("%") else pattern
        return sorted(locator for locator in self.rows if locator.startswith(prefix))

    def close(self) -> None:
        pass


def _version_detail(version_id: str, date: str) -> bytes:
    return json.dumps(
        {
            "version_id": version_id,
            "formats": [
                {
                    "type": "xml",
                    "url": f"https://www.legislation.govt.nz/act/public/2005/87/en/{date}.xml",
                }
            ],
        }
    ).encode()


def _archive(after_xml: bytes, *, before_xml: bytes = _BEFORE_XML, amending_xml: bytes | None = None) -> _FakeArchive:
    rows = {
        f"https://api.legislation.govt.nz/v0/versions/{_BEFORE_VERSION}/": _version_detail(
            _BEFORE_VERSION, "2017-04-19"
        ),
        "https://www.legislation.govt.nz/act/public/2005/87/en/2017-04-19.xml": before_xml,
        f"https://api.legislation.govt.nz/v0/versions/{_AFTER_VERSION}/": _version_detail(
            _AFTER_VERSION, "2019-10-24"
        ),
        "https://www.legislation.govt.nz/act/public/2005/87/en/2019-10-24.xml": after_xml,
    }
    if amending_xml is not None:
        rows.update(xml_version("act_public_2019_5", "2019-10-24", amending_xml))
    return _FakeArchive(rows)


def _text_replace_operation(
    *,
    old_text: str = "the prescribed form",
    new_text: str = "the approved form",
    occurrence: int = 1,
) -> LegalOperation:
    return LegalOperation(
        op_id=f"nz:{_WORK_ID}:nz-opw-1:text_replace",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "108"), ("subsection", "1"))),
        payload=None,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old_text, occurrence=occurrence),
            replacement=new_text,
        ),
        source=OperationSource(statute_id="act_public_2019_5", effective="2019-10-24"),
        provenance_tags=("new_zealand", "history_note", "candidate_only", "not_replayed"),
        witness_rule_id="nz_text_replace_candidate_from_direct_instruction_workqueue",
    )


def _text_replace_row(
    *,
    operation: LegalOperation | None = None,
    amendment_date_iso: str = "2019-10-24",
    target_resolution_status: str = "exact_source_path",
    old_text: str = "the prescribed form",
    new_text: str = "the approved form",
    occurrence: int = 1,
) -> NZCanonicalEffectCandidateRow:
    return NZCanonicalEffectCandidateRow(
        row_id="nz-effect-candidate-1",
        operation_row_id="nz-opw-1",
        effect_readiness_row_id="nz-readiness-1",
        candidate_status="candidate_emitted",
        action=str(StructuralAction.TEXT_PATCH),
        target_address="section:108/subsection:1",
        operation=operation
        if operation is not None
        else _text_replace_operation(old_text=old_text, new_text=new_text, occurrence=occurrence),
        amendment_date_iso=amendment_date_iso,
        operation_family="amended",
        amending_work_id="act_public_2019_5",
        amending_provision_hrefs=("A3",),
        old_text=old_text,
        new_text=new_text,
        latest_oracle_target_resolution_status=target_resolution_status,
    )


def _blocked_text_replace_row() -> NZCanonicalEffectCandidateRow:
    return NZCanonicalEffectCandidateRow(
        row_id="nz-effect-candidate-2",
        operation_row_id="nz-opw-2",
        effect_readiness_row_id="nz-readiness-2",
        candidate_status="blocked",
        target_address="section:200",
        blocking_rule_id="nz_text_replace_candidate_latest_oracle_witness_unavailable",
        operation_family="amended",
    )


def _preflight_from_rows(rows: tuple[NZCanonicalEffectCandidateRow, ...]):
    report = NZCanonicalEffectCandidateReport(work_id=_WORK_ID, rows=rows)
    return build_effect_candidate_preflight(report)


def _run(
    after_xml: bytes, rows: tuple[NZCanonicalEffectCandidateRow, ...], *,
    instruction: str = "omitting <amend.in>the prescribed form</amend.in> and substituting <amend.in>the approved form</amend.in>",
    before_xml: bytes = _BEFORE_XML,
):
    preflight = _preflight_from_rows(rows)
    archive = _archive(
        with_history_note(after_xml, "DLM360602s1", "Section 108(1)"),
        before_xml=before_xml, amending_xml=amendment_xml("Section 108(1)", instruction),
    )
    return build_dry_run_repeal(
        archive,
        work_id=_WORK_ID,
        preflight=preflight,
        scope=NZ_DRY_RUN_SCOPE_SELECTED_FAMILY_TEXT_REPLACE,
    )


@pytest.mark.parametrize(
    ("qualifier", "scope", "before", "after", "applies"),
    [
        ("", NZTextSubstitutionScope.INLINE_TEXT_SINGLE_OCCURRENCE, "A alpha B.", "A beta B.", True),
        ("", NZTextSubstitutionScope.INLINE_TEXT_SINGLE_OCCURRENCE, "A alpha B alpha C.", "A beta B.", False),
        (
            "where it first appears",
            NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
            "A alpha B alpha C alpha D.",
            "A beta B alpha C alpha D.",
            True,
        ),
        (
            "in both places",
            NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
            "A alpha B alpha C.",
            "A beta B beta C.",
            True,
        ),
        *[
            ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES, before, "A beta B beta C.", False)
            for before in ("A B C.", "A alpha B C.", "A alpha B alpha C alpha D.")
        ],
        (
            "in each place",
            NZTextSubstitutionScope.INLINE_TEXT_EACH_PLACE,
            "A alpha B alpha C alpha D.",
            "A beta B beta C beta D.",
            True,
        ),
        *[
            (qualifier, NZTextSubstitutionScope.INLINE_TEXT_SCOPE_AMBIGUOUS, before, after, False)
            for qualifier, before, after in (
                (
                    "where it first appears after the word <quote.in>marker</quote.in>",
                    "A alpha marker alpha C.",
                    "A beta marker alpha C.",
                ),
                (
                    "in both places after the word <quote.in>marker</quote.in>",
                    "A alpha marker alpha C.",
                    "A beta marker beta C.",
                ),
                (
                    "in each place except where the chair consents",
                    "A alpha B alpha C.",
                    "A beta B beta C.",
                ),
                ("not where it first appears", "A alpha B alpha C.", "A beta B alpha C."),
                ("after the word <quote.in>marker</quote.in>", "A alpha marker C.", "A beta marker C."),
            )
        ],
    ],
)
def test_instruction_occurrence_reaches_dry_run_and_both_replay_consumers(
    qualifier: str,
    scope: NZTextSubstitutionScope,
    before: str,
    after: str,
    applies: bool,
) -> None:
    _assert_instruction_replay(qualifier, scope, before, after, applies)


@pytest.mark.parametrize(
    ("qualifier", "scope", "operand", "heading", "before", "after"),
    [
        ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE, "108", "",
         "A 108 B 108 C.", "A beta B 108 C."),
        ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE, "alpha", "alpha",
         "A alpha B alpha C.", "A beta B alpha C."),
        ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES, "alpha", "alpha",
         "A alpha B alpha C.", "A beta B beta C."),
        ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE, "cat", "",
         "A catalogue B cat C.", "A catalogue B beta C."),
        ("in each place", NZTextSubstitutionScope.INLINE_TEXT_EACH_PLACE, "alpha", "alpha",
         "A alpha B alpha C.", "A beta B beta C."),
        ("", NZTextSubstitutionScope.INLINE_TEXT_SINGLE_OCCURRENCE, "alpha", "alpha",
         "A alpha B.", "A beta B."),
    ],
)
def test_occurrence_selection_uses_only_the_operative_body_and_complete_words(
    qualifier: str, scope: NZTextSubstitutionScope, operand: str, heading: str, before: str, after: str,
) -> None:
    _assert_instruction_replay(qualifier, scope, before, after, True, operand=operand, heading=heading)


def test_oracle_with_the_same_counts_at_different_body_positions_refuses_actual_replay() -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "A alpha B alpha C.", "A alpha B beta C.", True, oracle_agrees=False,
    )


def test_struck_out_text_does_not_count_as_an_operative_occurrence() -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "<struckoutwords>alpha</struckoutwords> A B alpha C.",
        "<struckoutwords>alpha</struckoutwords> A B beta C.",
        True, rendered_after="alpha A B beta C.",
    )


@pytest.mark.parametrize("before", [
    "A <extra>alpha</extra> B alpha C.",
    "A <struckoutwords>alpha</struckoutwords> B alpha C.",
    "</text></para><extra><para><text>alpha</text></para></extra><para><text>A alpha C.",
])
def test_unclassified_markup_in_a_body_has_no_bound_occurrence(before: str) -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        before, "A alpha B beta C.", False, body_bound=False,
    )


@pytest.mark.parametrize("compound", [
    "<emphasis>cat</emphasis>alogue",
    "cat<emphasis>alogue</emphasis>",
])
@pytest.mark.parametrize(("qualifier", "scope"), [
    ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE),
    ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES),
])
def test_inline_markup_cannot_supply_a_missing_word_boundary(
    compound: str, qualifier: str, scope: NZTextSubstitutionScope,
) -> None:
    _assert_instruction_replay(
        qualifier, scope, f"A {compound} B cat C.", "A catalogue B beta C.",
        False, operand="cat", body_bound=False,
    )


@pytest.mark.parametrize(("qualifier", "scope", "after"), [
    (
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "A ( cat, dog ) known X. B beta C.",
    ),
    (
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "A beta X. B ( cat , dog ) known C.",
    ),
    ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES, "A beta X. B beta C."),
])
def test_display_spacing_beside_punctuation_cannot_supply_a_literal_occurrence(
    qualifier: str, scope: NZTextSubstitutionScope, after: str,
) -> None:
    _assert_instruction_replay(
        qualifier, scope,
        "A ( cat<emphasis>,</emphasis> dog ) known X. B ( cat , dog ) known C.",
        after, False, operand="( cat , dog ) known", body_bound=False,
    )


@pytest.mark.parametrize(("qualifier", "scope", "before", "after", "operand", "new_operand", "applies"), [
    ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
     "A nothing X. B cat , dog C.", "A nothing X. B beta C.", "cat<emphasis>,</emphasis> dog", "beta", False),
    ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
     "A cat , dog X. B cat , dog C.", "A beta X. B beta C.", "cat<emphasis>,</emphasis> dog", "beta", False),
    ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
     "A cat X. B cat, C.", "A cat X. B beta C.", "cat,", "beta", True),
    ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
     "A cat, dog X. B cat, dog C.", "A bird; X. B bird; C.",
     "cat<emphasis>,</emphasis> dog", "bird<emphasis>;</emphasis>", True),
])
def test_source_operands_retain_markup_boundaries_and_authored_punctuation(
    qualifier: str, scope: NZTextSubstitutionScope, before: str, after: str,
    operand: str, new_operand: str, applies: bool,
) -> None:
    _assert_instruction_replay(
        qualifier, scope, before, after, applies, operand=operand, new_operand=new_operand,
    )


def test_source_spaces_beside_punctuation_preserve_a_literal_occurrence() -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "A ( cat <emphasis>,</emphasis> dog ) known X. B ( cat , dog ) known C.",
        "A beta X. B ( cat , dog ) known C.", True, operand="( cat , dog ) known",
    )


def test_markup_spaces_outside_the_operand_remain_bound_after_a_text_edit() -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "A alpha; B cat<emphasis>,</emphasis> D alpha.",
        "A beta; B cat, D alpha.", True, rendered_after="A beta; B cat , D alpha.",
        source_after="A beta; B cat, D alpha.",
    )


@pytest.mark.parametrize(("qualifier", "scope", "before", "after"), [
    ("where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
     "A <emphasis>cat?</emphasis>+dog B.", "A beta+dog B."),
    ("in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
     "A <emphasis>cat?</emphasis>+dog and <emphasis>cat?</emphasis>+dog.", "A beta+dog and beta+dog."),
])
def test_removing_source_punctuation_removes_its_display_separator(
    qualifier: str, scope: NZTextSubstitutionScope, before: str, after: str,
) -> None:
    node = _assert_instruction_replay(qualifier, scope, before, after, True, operand="cat?", source_after=after)
    assert node is not None
    following = _substitute_node_text(node, "beta+dog", "gamma", scope, descendants=())
    assert following.text == "108 " + after.replace("beta+dog", "gamma")
    assert following.operative_text() == (after.replace("beta+dog", "gamma"),)


@pytest.mark.parametrize(("qualifier", "scope", "after", "rendered"), [
    (
        "where it first appears",
        NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "X beta Y A <emphasis>alpha</emphasis> gamma Z.",
        "X beta Y A alpha gamma Z.",
    ),
    (
        "in both places",
        NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
        "X beta Y beta Z.",
        "X beta Y beta Z.",
    ),
])
def test_real_spaces_across_inline_markup_preserve_the_operative_phrase(
    qualifier: str, scope: NZTextSubstitutionScope, after: str, rendered: str,
) -> None:
    _assert_instruction_replay(
        qualifier, scope,
        "X A <emphasis>alpha</emphasis> gamma Y A <emphasis>alpha</emphasis> gamma Z.",
        after, True, operand="A alpha gamma", rendered_after=rendered,
    )


@pytest.mark.parametrize("before_body_xml", [
    "A cat X.<para><text>B cat C.</text></para>",
    "<para>A cat X.<text>B cat C.</text></para>",
    "<para><text>A cat X.</text> B cat C.</para>",
    "<para><text>A <notes/>cat X. <emphasis>B</emphasis> cat C.</text></para>",
    "<para><text>A <!-- keep publisher text -->cat X. <emphasis>B</emphasis> cat C.</text></para>",
    "<subprov><label>1</label><para><text>A cat X.</text></para></subprov><para><text>B cat C.</text></para>",
])
def test_incompletely_mapped_source_scope_cannot_supply_the_first_occurrence(before_body_xml: str) -> None:
    _assert_instruction_replay(
        "where it first appears", NZTextSubstitutionScope.INLINE_TEXT_FIRST_PLACE,
        "", "A cat X. B beta C.", False, operand="cat", body_bound=False, before_body_xml=before_body_xml,
    )


def test_both_places_does_not_ignore_an_occurrence_in_an_independently_addressed_child() -> None:
    _assert_instruction_replay(
        "in both places", NZTextSubstitutionScope.INLINE_TEXT_BOTH_PLACES,
        "", "A beta B beta C.", False, operand="cat", body_bound=False,
        before_body_xml=(
            "<para><text>A cat B cat C.</text>"
            "<label-para><label>a</label><para><text>Cat owners must register a cat.</text></para></label-para>"
            "</para>"
        ),
    )


def test_proved_occurrence_above_an_unaffected_child_stays_writable() -> None:
    def with_child(text: str) -> str:
        return (
            f"<para><text>{text}</text>"
            "<label-para><label>a</label><para><text>The Registrar keeps the register.</text></para></label-para>"
            "</para>"
        )

    _assert_instruction_replay(
        "", NZTextSubstitutionScope.INLINE_TEXT_SINGLE_OCCURRENCE,
        "", "", True, operand="cat",
        before_body_xml=with_child("A cat B."),
        after_body_xml=with_child("A beta B."),
        rendered_after="A beta B. a The Registrar keeps the register.",
    )


def _instruction_replay_sources(
    qualifier: str, before: str, after: str, *, operand: str = "alpha", new_operand: str = "beta",
    heading: str = "", before_body_xml: str | None = None, after_body_xml: str | None = None,
) -> tuple[bytes, bytes, bytes]:
    heading_xml = f"<heading>{heading}</heading>" if heading else ""
    verb_object = "the words" if " " in operand else "the word"
    amending_xml = f"""\
<act><body><prov id="A3"><label>3</label><prov.body>
<subprov><para><text>
  <citation jurisdiction="nz"><extref href="S108">Section 108</extref></citation>
  is amended by omitting {verb_object} <amend.in>{operand}</amend.in> {qualifier}
  and substituting <amend.in>{new_operand}</amend.in>.
</text></para></subprov>
<subprov><para><text>
  <citation jurisdiction="nz"><extref href="S109">Section 109</extref></citation>
  is amended by omitting <amend.in>gamma</amend.in> and substituting <amend.in>delta</amend.in>.
</text></para></subprov>
<subprov><para><text>
  <citation jurisdiction="nz"><extref href="S110">Section 110</extref></citation>
  is amended by omitting <amend.in>theta</amend.in> in the second place
  and substituting <amend.in>kappa</amend.in>.
</text></para></subprov>
</prov.body></prov></body></act>
""".encode()

    def provision_xml(number: int, text: str, body_xml: str | None = None) -> str:
        heading_markup = heading_xml if number == 108 else ""
        body_markup = f"<para><text>{text}</text></para>" if body_xml is None else body_xml
        return f"""
<prov id="S{number}"><label>{number}</label>{heading_markup}
  <prov.body>{body_markup}</prov.body>
  <notes><history-note id="HN{number}">
    <amended-provision>Section {number}</amended-provision>
    <amending-operation>amended</amending-operation>
    <amendment-date>2019-10-24</amendment-date>
    <amending-provision href="A3">section 3</amending-provision>
    <amending-leg>Example Amendment Act 2019</amending-leg>
    Section {number}: amended, on 24 October 2019, by section 3 of the Example Amendment Act 2019 (2019 No 5).
  </history-note></notes>
</prov>
"""

    def target_xml(main: str, sibling: str, unsupported: str, main_body: str | None = None) -> bytes:
        provisions = provision_xml(108, main, main_body) + provision_xml(109, sibling) + provision_xml(110, unsupported)
        return f"<act><body>{provisions}</body></act>".encode()

    after_xml = target_xml(after, "A delta B.", "A theta B kappa C.", after_body_xml)
    return amending_xml, target_xml(before, "A gamma B.", "A theta B theta C.", before_body_xml), after_xml


def _instruction_replay_preflight(amendment_document: NZSourceDocument, after_xml: bytes):
    amendment_work_id = "act_public_2019_5"
    target = parse_nz_source_document(after_xml)
    operations = build_operation_surface(
        target, work_id=_WORK_ID, archived_dependency_work_ids=frozenset({amendment_work_id})
    )
    payloads = build_payload_surface(
        operations, dependency_documents={amendment_work_id: amendment_document}
    )
    readiness = build_effect_readiness_surface(operations, payloads)
    instructions = build_instruction_workqueue(operations, payloads, readiness, target)
    return build_effect_candidate_preflight(
        build_effect_candidate_surface(operations, payloads, readiness, instructions)
    )


@pytest.mark.parametrize("claimed_words", ["", "where it first appears"])
def test_replay_refuses_a_selector_that_disagrees_with_the_source_clause(claimed_words: str) -> None:
    xml, before_xml, after_xml = _instruction_replay_sources(
        "if the Commissioner permits", "A alpha B alpha C.", "A beta B alpha C.",
    )
    source = parse_nz_source_document(xml)
    occurrence = NZInstructionOccurrence(NZInstructionOccurrenceKind.FIRST, claimed_words)
    changed = dataclasses.replace(source, nodes=tuple(
        dataclasses.replace(node, amend_instructions=tuple(
            dataclasses.replace(row, occurrence=occurrence) if row.target_citation == "Section 108" else row
            for row in node.amend_instructions
        )) for node in source.nodes
    ))
    _assert_no_unbound_writes(changed, before_xml, after_xml)


@pytest.mark.parametrize("archive_source", ["conditional", "unarchived", "duplicate_href", "different_operand"])
def test_replay_checks_the_original_when_a_candidate_supplies_consistent_replacement_evidence(archive_source: str) -> None:
    affirmative, before, after = _instruction_replay_sources("where it first appears", "A alpha B alpha C.", "A beta B alpha C.")
    preflight = _instruction_replay_preflight(parse_nz_source_document(affirmative), after)
    candidate = next(row for row in preflight.candidate_report.rows if row.target_address == "section:108")
    assert candidate.operation is not None
    if archive_source == "conditional":
        original = affirmative.replace(b"where it first appears", b"if the Commissioner permits")
    elif archive_source == "duplicate_href":
        original = affirmative.replace(b"</body>", b'<prov id="A3"><label>4</label></prov></body>')
    elif archive_source == "different_operand":
        original = affirmative.replace(b"<amend.in>beta</amend.in>", b"<amend.in>delta</amend.in>")
    else:
        original = None
    archive = _archive(after, before_xml=before, amending_xml=original)
    dry = build_dry_run_repeal(archive, work_id=_WORK_ID, preflight=preflight, scope=NZ_DRY_RUN_SCOPE_SELECTED_FAMILY_TEXT_REPLACE)
    assert any(row.op_id == candidate.operation.op_id and row.rule_id == "nz_text_substitution_archived_instruction_unbound" for row in dry.refusals)
    chain = build_chain_replay(archive, work_id=_WORK_ID, preflight=preflight, families="text_replace")
    assert any(skip.row_id == candidate.row_id and skip.rule_id == "nz_text_substitution_archived_instruction_unbound" for skip in chain.skips)
    assert all(receipt.op_id != candidate.row_id for receipt in chain.write_receipts)
    actual = build_actual_replay(archive, work_id=_WORK_ID, preflight=preflight, families=("text_replace",))
    assert not actual.transitions


def test_replay_refuses_a_legacy_operand_with_display_spaces_inside_punctuation() -> None:
    xml, before_xml, after_xml = _instruction_replay_sources(
        "", "A cat , dog B.", "A beta B.", operand="cat<emphasis>,</emphasis> dog",
    )
    historical = parse_nz_source_document_v1(xml, xml_locator="amendment.xml", version_id="v1")
    assert any(row.old_text == "cat , dog" for node in historical.nodes for row in node.amend_instructions)
    _assert_no_unbound_writes(historical, before_xml, after_xml)


def _assert_no_unbound_writes(document: NZSourceDocument, before_xml: bytes, after_xml: bytes) -> None:
    preflight = _instruction_replay_preflight(document, after_xml)
    row = next(row for row in preflight.candidate_report.rows if row.target_address == "section:108")
    assert row.operation is None
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_typed_amend_in_source_unbound"
    archive = _archive(after_xml, before_xml=before_xml)
    chain = build_chain_replay(archive, work_id=_WORK_ID, preflight=preflight, families="text_replace")
    actual = build_actual_replay(archive, work_id=_WORK_ID, preflight=preflight, families=("text_replace",))
    assert not chain.write_receipts
    assert not actual.transitions


def _assert_instruction_replay(
    qualifier: str,
    scope: NZTextSubstitutionScope,
    before: str,
    after: str,
    applies: bool,
    *,
    operand: str = "alpha",
    heading: str = "",
    oracle_agrees: bool = True,
    body_bound: bool = True,
    rendered_after: str | None = None,
    new_operand: str = "beta",
    source_after: str | None = None,
    before_body_xml: str | None = None,
    after_body_xml: str | None = None,
) -> NZSourceNode | None:
    amending_xml, before_xml, after_xml = _instruction_replay_sources(
        qualifier, before, after, operand=operand, new_operand=new_operand, heading=heading,
        before_body_xml=before_body_xml, after_body_xml=after_body_xml,
    )
    preflight = _instruction_replay_preflight(parse_nz_source_document(amending_xml), after_xml)
    rows = {row.target_address: row for row in preflight.candidate_report.rows}
    row = rows["section:108"]
    assert row.text_substitution_scope is scope
    withheld = scope is NZTextSubstitutionScope.INLINE_TEXT_SCOPE_AMBIGUOUS
    if withheld:
        assert row.operation is None
        assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_multiple_occurrence_text_substitution"
    else:
        assert row.candidate_status == "candidate_emitted"
    assert rows["section:109"].candidate_status == "candidate_emitted"
    assert rows["section:110"].instruction_subfamily_rule_id == (
        "nz_instruction_semantics_blocked_multiple_occurrence_text_substitution"
    )
    assert rows["section:110"].operation is None
    unsupported_evidence = next(item for item in preflight.operation_evidence_rows() if item.resolved_target == "section:110")
    assert unsupported_evidence.strict_disposition == "block"
    assert preflight.summary()["preflight_status"] == "blocked_incomplete_candidate_set"

    archive = _archive(after_xml, before_xml=before_xml, amending_xml=amending_xml)
    dry_run = build_dry_run_repeal(
        archive, work_id=_WORK_ID, preflight=preflight, scope=NZ_DRY_RUN_SCOPE_SELECTED_FAMILY_TEXT_REPLACE
    )
    chain = build_chain_replay(archive, work_id=_WORK_ID, preflight=preflight, families="text_replace")
    actual = build_actual_replay(archive, work_id=_WORK_ID, preflight=preflight, families=("text_replace",))
    assert chain.preflight is preflight
    chain_ops = {op.row_id: op for op in chain.transitions[0].ops}
    prefix = f"108 {heading} " if heading else "108 "
    if withheld:
        assert set(chain_ops) == {rows["section:109"].row_id}
        assert {proof.target_address for proof in dry_run.proofs} == {"section:109"}
        assert [receipt.op_id for receipt in chain.write_receipts] == [rows["section:109"].row_id]
        (transition,) = actual.transitions
        nodes = {node.path: node.text for node in transition.materialized_after.nodes}
        assert nodes[("prov:108",)] == f"{prefix}{before}"
        assert nodes[("prov:109",)] == "109 A delta B."
        return
    assert chain_ops[row.row_id].text_substitution_scope is scope
    assert set(chain_ops) == {row.row_id, rows["section:109"].row_id}
    proofs = {proof.target_address: proof for proof in dry_run.proofs}
    assert proofs["section:109"].text_substitution_scope is NZTextSubstitutionScope.INLINE_TEXT_SINGLE_OCCURRENCE
    if applies:
        proof = proofs["section:108"]
        assert proof.text_substitution_scope is scope
        assert chain.repeals_applied == 2
        receipt = next(receipt for receipt in chain.write_receipts if receipt.op_id == row.row_id)
        assert list(receipt.post_hashes.values()) == [proof.target_digest_after]
        if not oracle_agrees:
            assert proof.oracle_match_rule_id == "nz_dry_run_text_replace_residual_operative_body_mismatch"
            assert not actual.transitions
            return
        assert proof.oracle_match == "agrees"
        assert proof.text_match_spans
        (transition,) = actual.transitions
        nodes = {node.path: node.text for node in transition.materialized_after.nodes}
        assert nodes[("prov:108",)] == f"{prefix}{after if rendered_after is None else rendered_after}"
        if source_after is not None:
            node = next(n for n in transition.materialized_after.nodes if n.path == ("prov:108",))
            assert node.operative_text() == (source_after,)
        assert nodes[("prov:109",)] == "109 A delta B."
        assert nodes[("prov:110",)] == "110 A theta B theta C."
        return next(node for node in transition.materialized_after.nodes if node.path == ("prov:108",))
    else:
        assert "section:108" not in proofs
        (refusal,) = dry_run.refusals
        if not body_bound:
            assert refusal.rule_id == "nz_dry_run_refused_text_replace_unbound_operative_body"
            assert chain.skip_bucket_counts() == {"amendment_skipped_text_body_unbound": 1}
            assert [receipt.op_id for receipt in chain.write_receipts] == [rows["section:109"].row_id]
            assert not actual.transitions
            return
        assert refusal.rule_id == NZ_DRY_RUN_REFUSED_TEXT_OLD_TEXT_OCCURRENCE_MISMATCH_RULE_ID
        assert refusal.detail["text_substitution_scope"] is scope
        assert chain.skip_bucket_counts() == {SKIP_TEXT_OCCURRENCE_MISMATCH: 1}
        assert [receipt.op_id for receipt in chain.write_receipts] == [rows["section:109"].row_id]
        assert not actual.transitions


def _run_each_place(after_xml: bytes, rows: tuple[NZCanonicalEffectCandidateRow, ...]):
    return _run(after_xml, rows, before_xml=_BEFORE_XML_EACH_PLACE, instruction=(
        "omitting <amend.in>the Principal Judge</amend.in> in each place "
        "and substituting <amend.in>the Chief Judge</amend.in>"
    ))


def test_scope_from_arg_accepts_text_replace() -> None:
    assert scope_from_arg("selected-family-text-replace") == NZ_DRY_RUN_SCOPE_SELECTED_FAMILY_TEXT_REPLACE


def test_text_replace_applies_substitution_and_agrees_with_oracle() -> None:
    report = _run(_AFTER_XML_AGREES, (_text_replace_row(),))

    summary = report.summary()
    assert summary["operation_family"] == "text_replace"
    assert summary["operations_dry_run"] == 1
    assert summary["operations_refused"] == 0
    assert summary["dry_run_oracle_agreements"] == 1
    assert summary["dry_run_oracle_residuals"] == 0
    assert summary["neighbors_unchanged_all"] is True
    assert summary["replay_claims"] is False
    assert summary["dry_run_claims"] is True

    proof = report.proofs[0]
    assert proof.action == str(StructuralAction.TEXT_PATCH)
    assert proof.selected_source_path == ("prov:108", "subprov:1")
    # Boring kernel: node stays substantive and addressable; only text changed.
    assert proof.occupancy_before == "substantive"
    assert proof.occupancy_after == "substantive"
    assert proof.target_digest_before != proof.target_digest_after
    # Mutation boundary: old occurs once before, zero after; sibling untouched.
    assert proof.text_old_occurrences_before == 1
    assert proof.text_old_occurrences_after == 0
    assert proof.text_each_place is False
    assert proof.text_selection == "exact_one"
    assert proof.neighbors_unchanged is True
    # Oracle reflects the substitution.
    assert proof.oracle_match == "agrees"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_REPLACE_AGREES_RULE_ID
    assert proof.text_oracle_contains_new_text is True
    assert proof.oracle_version_id == _AFTER_VERSION


def test_text_replace_agrees_when_new_text_contains_old_text() -> None:
    # The new phrase contains the old phrase as a substring, so the oracle node
    # legitimately still carries the old phrase once. The after-node-vs-oracle
    # old-count parity keeps this an agreement, not a false residual.
    report = _run(
        _AFTER_XML_SUPERSET_AGREES, (_text_replace_row(new_text="the prescribed form approved by the chief executive"),),
        instruction=("omitting <amend.in>the prescribed form</amend.in> and substituting "
                     "<amend.in>the prescribed form approved by the chief executive</amend.in>"),
    )

    proof = report.proofs[0]
    assert proof.oracle_match == "agrees"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_REPLACE_AGREES_RULE_ID
    # After-node still carries old phrase once (inside new phrase); oracle too.
    assert proof.text_old_occurrences_after == 1
    assert proof.text_oracle_old_occurrences == 1
    assert proof.text_oracle_contains_new_text is True


def test_text_replace_residual_when_old_text_remains_in_oracle() -> None:
    # Oracle still carries the old phrase the substitution removed: NOT reflected.
    report = _run(_AFTER_XML_OLD_REMAINS, (_text_replace_row(),))

    summary = report.summary()
    assert summary["dry_run_oracle_agreements"] == 0
    assert summary["dry_run_oracle_residuals"] == 1
    proof = report.proofs[0]
    assert proof.oracle_match == "residual_old_text_remains"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_RESIDUAL_OLD_TEXT_REMAINS_RULE_ID
    assert proof.text_old_occurrences_after == 0
    assert proof.text_oracle_old_occurrences == 1


def test_text_replace_residual_when_new_text_absent_in_oracle() -> None:
    # Another window change overwrote the node; new phrase not present.
    report = _run(_AFTER_XML_NEW_ABSENT, (_text_replace_row(),))

    summary = report.summary()
    assert summary["dry_run_oracle_residuals"] == 1
    proof = report.proofs[0]
    assert proof.oracle_match == "residual_new_text_absent"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_RESIDUAL_NEW_TEXT_ABSENT_RULE_ID
    assert proof.text_oracle_contains_new_text is False


def test_text_replace_omit_only_deletion_applies_and_agrees() -> None:
    # An omit-only deletion (new_text empty) removes the span. The oracle no
    # longer carries it, so the deletion agrees.
    report = _run(
        _AFTER_XML_DELETION_AGREES,
        (_text_replace_row(old_text="in the prescribed form", new_text=""),),
        instruction="omitting <amend.in>in the prescribed form</amend.in>",
    )

    summary = report.summary()
    assert summary["operations_dry_run"] == 1
    assert summary["operations_refused"] == 0
    assert summary["dry_run_oracle_agreements"] == 1
    assert summary["dry_run_oracle_residuals"] == 0

    proof = report.proofs[0]
    assert proof.action == str(StructuralAction.TEXT_PATCH)
    assert proof.text_old_occurrences_before == 1
    assert proof.text_old_occurrences_after == 0
    assert proof.oracle_match == "agrees"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_REPLACE_AGREES_RULE_ID


def test_text_replace_omit_only_deletion_residual_when_span_remains() -> None:
    # The oracle still carries the omitted span: the deletion is NOT reflected.
    # ``_BEFORE_XML`` (where 108(1) still says "in the prescribed form") stands in
    # for an unchanged on-or-after oracle.
    report = _run(
        _BEFORE_XML,
        (_text_replace_row(old_text="in the prescribed form", new_text=""),),
        instruction="omitting <amend.in>in the prescribed form</amend.in>",
    )

    summary = report.summary()
    assert summary["dry_run_oracle_agreements"] == 0
    assert summary["dry_run_oracle_residuals"] == 1
    proof = report.proofs[0]
    assert proof.oracle_match == "residual_old_text_remains"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_RESIDUAL_OLD_TEXT_REMAINS_RULE_ID


def test_text_replace_each_place_applies_at_every_occurrence_and_agrees() -> None:
    # Each-place (occurrence 0): the before target carries the old phrase twice;
    # the kernel rewrites BOTH and the oracle reflects both. The mutation
    # boundary still holds — siblings/parent untouched.
    report = _run_each_place(
        _AFTER_XML_EACH_PLACE_AGREES,
        (_text_replace_row(occurrence=0, old_text="the Principal Judge", new_text="the Chief Judge"),),
    )

    summary = report.summary()
    assert summary["operations_dry_run"] == 1
    assert summary["operations_refused"] == 0
    assert summary["dry_run_oracle_agreements"] == 1
    assert summary["dry_run_oracle_residuals"] == 0
    assert summary["neighbors_unchanged_all"] is True

    proof = report.proofs[0]
    assert proof.text_each_place is True
    assert proof.text_selection == "each"
    # Both occurrences existed before and were removed; oracle carries zero.
    assert proof.text_old_occurrences_before == 2
    assert proof.text_old_occurrences_after == 0
    assert proof.text_oracle_old_occurrences == 0
    assert proof.text_oracle_contains_new_text is True
    assert proof.oracle_match == "agrees"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_REPLACE_AGREES_RULE_ID
    assert proof.neighbors_unchanged is True


def test_text_replace_each_place_residual_when_one_occurrence_remains() -> None:
    # The oracle rewrote only ONE of the two occurrences: the each-place
    # candidate removed both, so the oracle's residual old-count exceeds the
    # candidate after-count. This is a typed residual, never a false agreement.
    report = _run_each_place(
        _AFTER_XML_EACH_PLACE_ONE_REMAINS,
        (_text_replace_row(occurrence=0, old_text="the Principal Judge", new_text="the Chief Judge"),),
    )

    summary = report.summary()
    assert summary["dry_run_oracle_agreements"] == 0
    assert summary["dry_run_oracle_residuals"] == 1
    proof = report.proofs[0]
    assert proof.text_each_place is True
    assert proof.text_old_occurrences_before == 2
    assert proof.text_old_occurrences_after == 0
    assert proof.text_oracle_old_occurrences == 1
    assert proof.oracle_match == "residual_old_text_remains"
    assert proof.oracle_match_rule_id == NZ_DRY_RUN_TEXT_RESIDUAL_OLD_TEXT_REMAINS_RULE_ID


def test_text_replace_each_place_refuses_when_old_text_absent() -> None:
    # Each-place still never guesses: a zero-occurrence old_text is a typed
    # refusal, not a silent no-op.
    report = _run_each_place(
        _AFTER_XML_EACH_PLACE_AGREES,
        (_text_replace_row(occurrence=0, old_text="a phrase not present", new_text="x"),),
    )

    assert report.proofs == ()
    assert len(report.refusals) == 1
    assert report.refusals[0].rule_id == NZ_DRY_RUN_REFUSED_TEXT_OLD_TEXT_OCCURRENCE_MISMATCH_RULE_ID


def test_text_replace_kernel_refuses_unsupported_selector_when_forced() -> None:
    # Defence in depth: a selector that is neither single-occurrence (1) nor
    # each-place (0) — here a specific occurrence 2 — is a typed refusal, never a
    # guessed edit.
    from lawvm.new_zealand.dry_run import _dry_run_one_text_replace

    operation = _text_replace_operation(occurrence=2)
    row = _text_replace_row(operation=operation, occurrence=2)
    refusal = _dry_run_one_text_replace(_archive(_AFTER_XML_AGREES), _WORK_ID, row, operation, {})
    assert isinstance(refusal, NZDryRunRefusal)
    assert refusal.rule_id == NZ_DRY_RUN_REFUSED_TEXT_SCOPE_NOT_SINGLE_OCCURRENCE_RULE_ID


def test_text_replace_unsupported_selector_typed_not_in_scope() -> None:
    # An occurrence-2 selector is not selected as in-scope (typed not-in-scope),
    # so the work refuses with no proof and the census names the reason.
    report = _run(_AFTER_XML_AGREES, (_text_replace_row(occurrence=2),))

    assert report.proofs == ()
    assert len(report.refusals) == 1
    assert report.refusals[0].rule_id == NZ_DRY_RUN_REFUSED_NO_REPEAL_CANDIDATE_RULE_ID
    completeness = report.scope_completeness
    assert completeness is not None
    assert (
        completeness.repeal_witnesses_not_in_scope_reason_counts.get(
            NZ_DRY_RUN_NOT_IN_SCOPE_TEXT_REPLACE_UNSUPPORTED_SELECTOR
        )
        == 1
    )


def test_text_replace_refuses_when_old_text_not_single_occurrence() -> None:
    # old_text does not occur in the before target node at all.
    report = _run(_AFTER_XML_AGREES, (_text_replace_row(old_text="a phrase not present"),))

    assert report.proofs == ()
    assert len(report.refusals) == 1
    assert report.refusals[0].rule_id == NZ_DRY_RUN_REFUSED_TEXT_OLD_TEXT_OCCURRENCE_MISMATCH_RULE_ID


def test_text_replace_refuses_recovered_target() -> None:
    report = _run(
        _AFTER_XML_AGREES,
        (_text_replace_row(target_resolution_status="via_unlabeled_source_carrier"),),
    )

    # A recovered target is not even selected as in-scope, so the work refuses
    # with the no-candidate refusal and carries it as typed not-in-scope.
    assert report.proofs == ()
    assert len(report.refusals) == 1
    assert report.refusals[0].rule_id == NZ_DRY_RUN_REFUSED_NO_REPEAL_CANDIDATE_RULE_ID


def test_text_replace_kernel_refuses_recovered_target_when_forced() -> None:
    from lawvm.new_zealand.dry_run import _dry_run_one_text_replace

    operation = _text_replace_operation()
    row = _text_replace_row(operation=operation, target_resolution_status="via_unlabeled_source_carrier")
    refusal = _dry_run_one_text_replace(_archive(_AFTER_XML_AGREES), _WORK_ID, row, operation, {})
    assert isinstance(refusal, NZDryRunRefusal)
    assert refusal.rule_id == NZ_DRY_RUN_REFUSED_TARGET_RECOVERED_RULE_ID


def test_text_replace_scope_completeness_types_other_witnesses() -> None:
    # One eligible text_replace + one blocked text_replace witness + one emitted
    # repeal candidate: the census types each honestly and never inflates
    # coverage.
    repeal = NZCanonicalEffectCandidateRow(
        row_id="nz-effect-candidate-3",
        operation_row_id="nz-opw-3",
        effect_readiness_row_id="nz-readiness-3",
        candidate_status="candidate_emitted",
        action=str(StructuralAction.REPEAL),
        target_address="section:300",
        operation=LegalOperation(
            op_id="nz:repeal:3",
            sequence=3,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "300"),)),
        ),
        operation_family="repealed",
        latest_oracle_target_resolution_status="exact_source_path",
    )
    report = _run(_AFTER_XML_AGREES, (_text_replace_row(), _blocked_text_replace_row(), repeal))

    completeness = report.scope_completeness
    assert completeness is not None
    assert completeness.family == "text_replace"
    assert completeness.is_partial is True
    # Two text_replace witnesses (one in scope, one blocked); the repeal is not
    # a text_replace witness so it is excluded from the family denominator.
    assert completeness.total_repeal_operation_witnesses == 2
    assert completeness.repeal_witnesses_in_scope == 1
    reasons = completeness.repeal_witnesses_not_in_scope_reason_counts
    assert reasons.get(NZ_DRY_RUN_NOT_IN_SCOPE_BLOCKED_OPERATION_WITNESS) == 1
    # The emitted repeal candidate is carried as a non-text-replace not-in-scope
    # reason in the work-wide census.
    all_reasons = completeness.not_in_scope_reason_counts
    assert all_reasons.get(NZ_DRY_RUN_NOT_IN_SCOPE_NON_TEXT_REPLACE_FAMILY) == 1


def test_text_replace_agreement_surface_is_text_replace_named() -> None:
    report = _run(_AFTER_XML_AGREES, (_text_replace_row(),))
    surface = report.agreement_surface()
    assert surface["agreement_surface"] == "nz_dry_run_text_replace"
    assert surface["comparison_kind"] == "dry_run_after_tree_vs_archived_on_or_after_xml"
    assert surface["materialization_kind"] == "proposed_future_branch"
    payload = report.to_jsonable()
    assert payload["replay_claims"] is False
    assert payload["dry_run_claims"] is True
