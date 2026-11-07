"""Exact-type ordinary parent dispatch through maintained consumers.

The existing synthetic parent setup permits the separate transparent-family
assembly seam. These tests qualify the Core compile consumers, not source
language coverage or transparent-family admission. finlex.farchive supplies
the original base; the imported repository helper owns archive availability.
"""
from dataclasses import fields, is_dataclass, replace

import pytest

from lawvm.core import timeline, timeline_results as tr
from tests.test_fi_outside_ordinary_composition import (
    _honest_ordinary_run,
    _permit_synthetic_parent_query_setup,
)


def _runtime_subclass(cls: type) -> type:
    return type(f"Hostile{cls.__name__}", (cls,), {})


def _subclass(value: object) -> object:
    assert is_dataclass(value) and not isinstance(value, type)
    subtype = _runtime_subclass(type(value))
    return subtype(**{field.name: getattr(value, field.name) for field in fields(value)})


def test_ordinary_exact_values_and_subclass_refusals(monkeypatch: pytest.MonkeyPatch) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _, _, _ = _honest_ordinary_run(monkeypatch)
    compiled = run.compilation_results[0]
    assert type(compiled) is tr.TimelineCompilationResult
    binding = compiled.parent_composition_output_binding_agreement
    assert binding is not None
    agreement = binding.parent_agreement
    assert replace(agreement) == agreement
    assert replace(binding) == binding
    with pytest.raises(TypeError, match="exact ordinary relation"):
        replace(agreement, history=_subclass(agreement.history))
    with pytest.raises(TypeError, match="exact ordinary composition"):
        replace(binding, output_composition=_subclass(binding.output_composition))


@pytest.mark.parametrize("boundary", ("agreement", "output", "compile_dispatch"))
def test_ordinary_subclass_refused_during_production_compile(
    monkeypatch: pytest.MonkeyPatch, boundary: str,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    owner = tr.TimelineParentCompositionOutputBindingAgreement if boundary == "output" else tr.TimelineParentCompositionAgreement
    field_name = "output_composition" if boundary == "output" else "history"
    original = owner.__post_init__
    captured = []

    def poison(self):
        value = getattr(self, field_name)
        if "ordinary" in type(value).__name__.lower():
            captured.append(self)
            if boundary != "compile_dispatch":
                object.__setattr__(self, field_name, _subclass(value))
        original(self)

    monkeypatch.setattr(owner, "__post_init__", poison)
    if boundary == "compile_dispatch":
        original_binder = timeline.bind_ordinary_history_composition_to_frozen_output

        def binder(*args, **kwargs):
            result = original_binder(*args, **kwargs)
            # Nested compatibility compilation also checks an agreement. Poison
            # every captured agreement so the outer consumer is exercised too.
            for agreement in captured:
                if type(agreement.history).__name__.startswith("TimelineParent"):
                    object.__setattr__(agreement, "history", _subclass(agreement.history))
            return result

        monkeypatch.setattr(timeline, "bind_ordinary_history_composition_to_frozen_output", binder)
    suffix = "composition" if boundary == "output" else "relation"
    with pytest.raises(TypeError, match=f"exact ordinary {suffix}"):
        _honest_ordinary_run(monkeypatch)
    assert captured
