"""Whole-section targets subsume their own heading facet in scope projection."""

from __future__ import annotations

import dataclasses

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource
from lawvm.finland.scope import (
    SourceDescendantScopeDisposition,
    _parse_source_descendant_scope_targets,
    source_names_descendant_scope_below_section,
)


_SOURCE = (
    "kumotaan\n"
    "                         vapaakuntakokeilusta 29 päivänä heinäkuuta "
    "1988 annetun lain (\n"
    "                        718/88\n"
    "                        ) 5 §, 6 §:n 2 momentin 2 ja 4-6 kohta, 8-10 § "
    "ja 9 ja 10 §:n väliotsikko, muutetaan\n"
    "                         2 §:n 2 momentti ja 15 § seuraavasti:"
)


def test_section_repeal_subsume_own_heading_facet() -> None:
    parsed = _parse_source_descendant_scope_targets(_SOURCE)
    assert not parsed.unresolved
    assert {address.path for address in parsed.facet_subsumed} == {
        (("section", "9"),),
        (("section", "10"),),
    }
    assert {address.path for address in parsed.whole_section} >= {
        (("section", "9"),),
        (("section", "10"),),
    }


def test_section_scope_is_clean_negative_after_facet_subsumption() -> None:
    source = OperationSource(
        statute_id="1992/1015",
        effective="1993-01-01",
        raw_text=_SOURCE,
    )
    result = source_names_descendant_scope_below_section(
        source,
        LegalAddress(path=(("section", "9"),)),
    )
    assert result.disposition is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
    assert result.unparsed_cue is None


def test_heading_facet_without_whole_section_stays_unresolved() -> None:
    parsed = _parse_source_descendant_scope_targets(
        "kumotaan 9 §:n väliotsikko."
    )
    assert not parsed.facet_subsumed
    assert {address.path for address in parsed.unresolved} == {
        (("section", "9"),),
    }


def test_structural_descendant_plus_heading_facet_stays_unresolved() -> None:
    parsed = _parse_source_descendant_scope_targets(
        "kumotaan 9 §, 9 §:n 1 momentti ja 9 §:n väliotsikko."
    )
    assert not parsed.facet_subsumed
    assert {address.path for address in parsed.unresolved} == {
        (("section", "9"),),
    }


def test_deeper_facet_is_not_the_host_sections_own_facet() -> None:
    parsed = _parse_source_descendant_scope_targets(
        "kumotaan 9 § ja 9 §:n 1 momentin johdanto."
    )
    assert not parsed.facet_subsumed
    assert {address.path for address in parsed.unresolved} == {
        (("section", "9"),),
    }


def test_facet_subsumption_is_bound_by_the_parse_auth_tag() -> None:
    parsed = _parse_source_descendant_scope_targets(_SOURCE)
    with pytest.raises(ValueError, match="canonical projector"):
        dataclasses.replace(parsed, facet_subsumed=frozenset())
