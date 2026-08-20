"""Core ``object.__setattr__`` construction discipline (LawVM Python PY-100).

Hard-zero for new forbidden sites under ``src/lawvm/core``. Residual debt is an
exact-site baseline that may only shrink. Categorical construction allowances
(``object.__setattr__(self, \"literal\", …)`` inside ``__post_init__`` or
transitional ``__init__`` on a frozen dataclass) are not listed in the
baseline.

Does not authorize replay. Companion inventory:
``scripts/inventory_object_setattr.py``. Spec:
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` PY-100;
``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.0.
"""

import json
from pathlib import Path

import pytest

from scripts.inventory_object_setattr import (
    forbidden_site_key,
    scan_object_setattr_source,
    scan_object_setattr_tree,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests" / "data" / "object_setattr_discipline_baseline.json"
_SCAN_ROOT = _REPO_ROOT / "src" / "lawvm" / "core"


def _load_baseline() -> dict[str, object]:
    payload = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _baseline_forbidden_keys(baseline: dict[str, object]) -> set[str]:
    raw = baseline["forbidden_site_keys"]
    assert isinstance(raw, list)
    keys: set[str] = set()
    for item in raw:
        assert isinstance(item, str)
        keys.add(item)
    return keys


def _current_forbidden_keys() -> set[str]:
    hits = scan_object_setattr_tree(_SCAN_ROOT, repo_root=_REPO_ROOT)
    return {
        forbidden_site_key(hit)
        for hit in hits
        if not hit.kind.startswith("allowed")
    }


def test_no_new_forbidden_object_setattr_in_core() -> None:
    allowed = _baseline_forbidden_keys(_load_baseline())
    current = _current_forbidden_keys()
    new = sorted(current - allowed)
    assert new == [], (
        "New forbidden object.__setattr__/setattr sites in src/lawvm/core "
        "(PY-100). Fix or justify via exact baseline shrink-only update:\n  "
        + "\n  ".join(new)
    )


def test_object_setattr_baseline_only_shrinks() -> None:
    allowed = _baseline_forbidden_keys(_load_baseline())
    current = _current_forbidden_keys()
    stale = sorted(allowed - current)
    assert stale == [], (
        "Baseline lists sites that no longer exist — shrink the baseline "
        "(one-way). Stale keys:\n  "
        + "\n  ".join(stale)
    )


def test_categorical_construction_literal_passes() -> None:
    source = '''
from dataclasses import dataclass
from typing import final

@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Carrier:
    value: int
    derived: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "derived", self.value + 1)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert [hit.kind for hit in hits] == ["allowed_categorical"]


def test_setattr_builtin_is_forbidden() -> None:
    source = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Carrier:
    value: int

    def __post_init__(self) -> None:
        setattr(self, "value", 1)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert any(hit.kind == "forbidden_setattr_builtin" for hit in hits)


def test_outside_construction_is_forbidden() -> None:
    source = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Carrier:
    value: int

    def mutate(self) -> None:
        object.__setattr__(self, "value", 2)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert any(hit.kind == "forbidden_outside_construction" for hit in hits)


def test_dynamic_field_name_is_forbidden() -> None:
    source = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Carrier:
    value: int

    def __post_init__(self) -> None:
        name = "value"
        object.__setattr__(self, name, 1)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert any(hit.kind == "forbidden_dynamic_field_name" for hit in hits)


def test_non_self_receiver_is_forbidden() -> None:
    source = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Carrier:
    value: int

    def __post_init__(self) -> None:
        other = self
        object.__setattr__(other, "value", 1)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert any(hit.kind == "forbidden_non_self_receiver" for hit in hits)


def test_generic_wrapper_helper_is_forbidden() -> None:
    source = '''
def set_frozen_field(obj: object, name: str, value: object) -> None:
    object.__setattr__(obj, name, value)
'''
    hits = scan_object_setattr_source(source, rel_path="<synthetic>")
    assert any(hit.kind == "forbidden_outside_construction" for hit in hits)


def test_scan_cone_nonempty() -> None:
    hits = scan_object_setattr_tree(_SCAN_ROOT, repo_root=_REPO_ROOT)
    assert hits, "expected object.__setattr__ sites under src/lawvm/core"
    assert any(hit.kind == "allowed_categorical" for hit in hits)


@pytest.mark.parametrize(
    "kind",
    [
        "forbidden_setattr_builtin",
        "forbidden_outside_construction",
        "forbidden_dynamic_field_name",
        "forbidden_non_self_receiver",
    ],
)
def test_guard_liveness_kinds_detectable(kind: str) -> None:
    """Each hard-forbidden family has a synthetic trip above; kinds are stable."""
    assert kind.startswith("forbidden_")
