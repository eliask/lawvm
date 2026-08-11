"""FI numeric text-amend grammar and scope-boundary regressions."""

from __future__ import annotations

from lawvm.finland.johtolause import (
    extract_legal_ops_from_parse_result,
    extract_law_level_text_patch_los,
    parse_clause,
)
from lawvm.finland.parameter_update import parameter_update_spec_for_text_patch
from lawvm.core.ir import TextPatchSpec, TextSelector
from lawvm.core.semantic_types import TextPatchKindEnum


def _patch(before: str, after: str) -> TextPatchSpec:
    return TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text=before),
        replacement=after,
    )


def test_parameter_parser_owns_ungrouped_integer_pair() -> None:
    spec = parameter_update_spec_for_text_patch(_patch("4000", "4400"))

    assert spec is not None
    assert spec.kind == "quantity"
    assert spec.before_value == "4000"
    assert spec.after_value == "4400"


def test_numeric_text_amend_is_typed_with_explicit_section_scope() -> None:
    for old, new, quote in (("4 000", "4 400", '"'), ("4000", "4400", "''")):
        close = quote
        result = parse_clause(
            f"5 §:n 1 momentissa oleva luku {quote}{old}{close} "
            f"korvataan luvulla {quote}{new}{close}"
        )
        operations = extract_legal_ops_from_parse_result(result)

        assert len(operations) == 1
        assert operations[0].target.path == (("section", "5"),)
        assert operations[0].parameter_update is not None
        assert operations[0].parameter_update.kind == "quantity"


def test_unscoped_numeric_text_amend_is_residual_not_statute_wide() -> None:
    clause = 'luku "4000" korvataan luvulla "4400"'
    result = parse_clause(clause)

    assert extract_legal_ops_from_parse_result(result) == []
    assert any(
        diagnostic.rule_id == "fi.text_amend.numeric_scope_required.v1"
        for diagnostic in result.lowering_diagnostics
    )
    assert extract_law_level_text_patch_los(clause) == []


def test_numeric_text_amend_with_units_is_not_promoted() -> None:
    clause = '5 §:n 1 momentissa oleva luku "4 000 euroa" korvataan luvulla "4 400 euroa"'
    result = parse_clause(clause)

    assert extract_legal_ops_from_parse_result(result) == []
    assert extract_law_level_text_patch_los(clause) == []
