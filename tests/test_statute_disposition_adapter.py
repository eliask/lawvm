"""Failure-boundary tests for the FI statute disposition adapter.

Malformed reference XML is the one data condition the adapter contains (a blocking
``enumeration:reference`` sentinel). Every other lowering exception is a defect and
propagates out of :func:`assess_statute_sections`.
"""
import pytest

import lawvm.finland.statute_disposition_adapter as adapter
from lawvm.core.source_document.disposition import Unresolved, UnresolvedReason
from lawvm.finland.statute_disposition_adapter import (
    StatuteAssessmentInputs,
    assess_statute_sections,
)

_INPUTS = StatuteAssessmentInputs(
    xml_bytes=b"<statute><body></body></statute>", reading_text="", year=2099, number=1
)


def test_malformed_reference_xml_is_a_blocking_incomplete_enumeration() -> None:
    report = assess_statute_sections(
        StatuteAssessmentInputs(xml_bytes=b"<not-valid-xml", reading_text="", year=2099, number=1)
    )

    assert report.account.reference_enumeration_complete is False
    (sentinel,) = report.account.units
    assert sentinel.unit_id == "enumeration:reference"
    assert isinstance(sentinel.disposition, Unresolved)
    assert sentinel.disposition.reason is UnresolvedReason.CENSUS_INCOMPLETE


def test_well_formed_empty_reference_is_complete() -> None:
    report = assess_statute_sections(_INPUTS)

    assert report.account.reference_enumeration_complete is True
    assert report.account.units == ()


@pytest.mark.parametrize("exc_type", [TypeError, RuntimeError])
def test_reference_lowering_defect_propagates(
    exc_type: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise exc_type("reference lowering defect")

    monkeypatch.setattr(adapter, "fi_xml_to_ir_node", boom)
    with pytest.raises(exc_type, match="reference lowering defect"):
        assess_statute_sections(_INPUTS)


@pytest.mark.parametrize("exc_type", [TypeError, RuntimeError])
def test_source_lowering_defect_propagates(
    exc_type: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise exc_type("source lowering defect")

    monkeypatch.setattr(adapter, "lower_pdf_statute_sections", boom)
    with pytest.raises(exc_type, match="source lowering defect"):
        assess_statute_sections(_INPUTS)
