"""Falsifiers for type-resolved PY-124 replace call-site curtain (Option G).

Design: .
Scanner: ``scripts/inventory_replace_call_sites.py``.
Production forbidden/unresolved sites are hard-zero. Production sites admitted
on reconstruction ``SAFE`` with successor ``NONE`` are shrink-only debt in
``tests/data/replace_call_site_transitional_bank.json``.
"""

import ast
import json
from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_frozen_carrier_successors import (
    ClassRecord,
    _count_replace_calls,
)
from scripts.inventory_replace_call_sites import (
    ReplaceCallSite,
    TransitionalBankRow,
    build_payload,
    hard_zero_violations,
    kpi_b_illegal_production,
    kpi_c_required_successor_missing,
    load_axis_maps,
    load_transitional_bank,
    scan_roots,
    scan_source_text,
    stale_transitional_rows,
    successor_debt_sites,
    transitional_bank_rows,
    unbanked_successor_debt,
    write_transitional_bank,
    _DEFAULT_PRODUCTION_ROOTS,
    _REPO_ROOT,
)

_REPO_ROOT_PATH = Path(__file__).resolve().parents[1]
_BANK_PATH = _REPO_ROOT_PATH / "tests/data/replace_call_site_transitional_bank.json"


def _disp(key: str, disposition: str) -> dict[str, str]:
    return {key: disposition}


def test_dc_replace_alias_on_factory_only_is_forbidden() -> None:
    text = '''\
from dataclasses import dataclass, replace as dc_replace

@dataclass(frozen=True, slots=True)
class Bag:
    x: int

def bump(b: Bag) -> Bag:
    return dc_replace(b, x=b.x + 1)
'''
    key = "lawvm.core.sample:Bag"
    sites, _residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "FACTORY_ONLY"),
    )
    assert len(sites) == 1
    assert sites[0].verdict == "forbidden"
    assert sites[0].subject_key == key
    assert sites[0].surface == "production"


def test_str_replace_is_not_a_generic_replace_site() -> None:
    text = '''\
def clean(s: str) -> str:
    return s.replace("\\n", " ")
'''
    sites, residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key={},
    )
    assert sites == []
    assert residuals == []


def test_self_in_named_successor_resolves_to_class_key() -> None:
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Profile:
    name: str

    def with_name(self, name: str) -> "Profile":
        return replace(self, name=name)
'''
    key = "lawvm.core.sample:Profile"
    sites, _residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "NAMED_SUCCESSOR_ONLY"),
    )
    assert len(sites) == 1
    assert sites[0].subject_key == key
    assert sites[0].verdict == "forbidden"
    assert sites[0].inside_successor_method is True
    assert sites[0].enclosing == "Profile.with_name"


def test_replace_safe_subject_is_admitted() -> None:
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Leaf:
    n: int

def inc(leaf: Leaf) -> Leaf:
    return replace(leaf, n=leaf.n + 1)
'''
    key = "lawvm.core.sample:Leaf"
    sites, _residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "REPLACE_SAFE"),
    )
    assert len(sites) == 1
    assert sites[0].verdict == "admitted"


def test_untyped_subject_is_unresolved_not_admitted() -> None:
    text = '''\
from dataclasses import replace

def patch(obj):
    return replace(obj, x=1)
'''
    sites, residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key={},
    )
    assert len(sites) == 1
    assert sites[0].verdict == "unresolved"
    assert any(r.kind == "unresolved_subject" for r in residuals)


def test_tests_surface_is_not_kpi_b_numerator() -> None:
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Bag:
    x: int

def test_bump():
    b: Bag = Bag(1)
    return replace(b, x=2)
'''
    key = "tests.test_sample:Bag"
    sites, _residuals = scan_source_text(
        rel_path="tests/test_sample.py",
        text=text,
        disposition_by_key=_disp(key, "FACTORY_ONLY"),
    )
    assert len(sites) == 1
    assert sites[0].surface == "tests"
    assert sites[0].verdict == "forbidden"
    assert kpi_b_illegal_production(sites) == []


def test_file_level_replace_count_cannot_establish_kpi_b() -> None:
    """Document why carrier-inventory ``_count_replace_calls`` is insufficient."""
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Alpha:
    a: int

@dataclass(frozen=True, slots=True)
class Beta:
    b: int

def only_alpha(x: Alpha) -> Alpha:
    return replace(x, a=0)
'''
    tree = ast.parse(text)
    # File-level counter stamps the same count on every class — cannot tell
    # Alpha vs Beta for KPI B.
    assert _count_replace_calls(tree, "Alpha") == 1
    assert _count_replace_calls(tree, "Beta") == 1

    sites, _residuals = scan_source_text(
        rel_path="src/lawvm/core/multi.py",
        text=text,
        disposition_by_key={
            "lawvm.core.multi:Alpha": "FACTORY_ONLY",
            "lawvm.core.multi:Beta": "REPLACE_SAFE",
        },
    )
    assert len(sites) == 1
    assert sites[0].subject_key == "lawvm.core.multi:Alpha"
    assert sites[0].verdict == "forbidden"


def test_admit_forbid_matrix_covers_dispositions() -> None:
    cases = (
        ("REPLACE_SAFE", "admitted"),
        ("NAMED_SUCCESSOR_ONLY", "forbidden"),
        ("FACTORY_ONLY", "forbidden"),
        ("FORBIDDEN_SHAPE", "forbidden"),
        ("CONSTRUCTION_ONLY", "forbidden"),
    )
    for disposition, expected in cases:
        text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Item:
    v: int

def go(item: Item) -> Item:
    return replace(item, v=0)
'''
        key = "lawvm.core.matrix:Item"
        sites, _ = scan_source_text(
            rel_path="src/lawvm/core/matrix.py",
            text=text,
            disposition_by_key=_disp(key, disposition),
        )
        assert sites[0].verdict == expected, disposition


def test_kpi_c_only_when_successor_and_factory_absent() -> None:
    illegal_site_text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class NeedsHelp:
    v: int

def go(x: NeedsHelp) -> NeedsHelp:
    return replace(x, v=1)
'''
    key = "lawvm.core.help:NeedsHelp"
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/help.py",
        text=illegal_site_text,
        disposition_by_key=_disp(key, "NAMED_SUCCESSOR_ONLY"),
    )
    bare = ClassRecord(
        key=key,
        path="src/lawvm/core/help.py",
        line=4,
        frozen=True,
        kw_only=False,
        disposition="NAMED_SUCCESSOR_ONLY",
        heuristic_disposition="NAMED_SUCCESSOR_ONLY",
        init_false_fields=(),
        initvar_fields=(),
        has_post_init=False,
        post_init_setattr_count=0,
        has_custom_init=False,
        has_custom_new=False,
        compare_false_fields=(),
        identity_like_fields=(),
        named_successor_methods=(),
        factory_methods=(),
        replace_call_count=0,
        reasons=("named_successor_plus_derived_identity",),
    )
    with_successor = ClassRecord(
        key=bare.key,
        path=bare.path,
        line=bare.line,
        frozen=bare.frozen,
        kw_only=bare.kw_only,
        disposition=bare.disposition,
        heuristic_disposition=bare.heuristic_disposition,
        init_false_fields=bare.init_false_fields,
        initvar_fields=bare.initvar_fields,
        has_post_init=bare.has_post_init,
        post_init_setattr_count=bare.post_init_setattr_count,
        has_custom_init=bare.has_custom_init,
        has_custom_new=bare.has_custom_new,
        compare_false_fields=bare.compare_false_fields,
        identity_like_fields=bare.identity_like_fields,
        named_successor_methods=("with_v",),
        factory_methods=bare.factory_methods,
        replace_call_count=bare.replace_call_count,
        reasons=bare.reasons,
    )
    assert kpi_c_required_successor_missing(sites, [bare]) == [key]
    assert kpi_c_required_successor_missing(sites, [with_successor]) == []


def test_payload_exposes_kpis_and_successor_debt() -> None:
    records = [
        ClassRecord(
            key="lawvm.core.x:A",
            path="src/lawvm/core/x.py",
            line=1,
            frozen=True,
            kw_only=False,
            disposition="FACTORY_ONLY",
            heuristic_disposition="FACTORY_ONLY",
            init_false_fields=(),
            initvar_fields=("seed",),
            has_post_init=False,
            post_init_setattr_count=0,
            has_custom_init=False,
            has_custom_new=False,
            compare_false_fields=(),
            identity_like_fields=(),
            named_successor_methods=(),
            factory_methods=(),
            replace_call_count=0,
            reasons=("initvar",),
        )
    ]
    payload = build_payload(
        [],
        [],
        records=records,
        roots=[_REPO_ROOT_PATH / "src" / "lawvm" / "core"],
        repo_root=_REPO_ROOT_PATH,
    )
    assert payload["schema_id"] == "lawvm.replace_call_site_inventory"
    kpi_raw = payload["kpi"]
    assert isinstance(kpi_raw, dict)
    kpi = cast(dict[str, object], kpi_raw)
    assert set(kpi) == {
        "B_illegal_generic_replace_call_sites",
        "C_required_successor_missing",
    }
    debt = payload.get("successor_debt")
    assert isinstance(debt, dict)
    assert cast(dict[str, object], debt)["production_admitted_successor_none_count"] == 0


def test_reconstruction_safe_admits_with_successor_none_reported() -> None:
    """Transitional admit is reconstruction SAFE; successor stays NONE."""
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Leaf:
    n: int

def inc(leaf: Leaf) -> Leaf:
    return replace(leaf, n=leaf.n + 1)
'''
    key = "lawvm.core.sample:Leaf"
    sites, _residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "REPLACE_SAFE"),
        reconstruction_by_key={key: "SAFE"},
        successor_by_key={key: "NONE"},
    )
    assert len(sites) == 1
    assert sites[0].verdict == "admitted"
    assert sites[0].reconstruction == "SAFE"
    assert sites[0].successor == "NONE"


def test_replace_assignment_does_not_poison_type_env() -> None:
    """Falsifier: ``x = replace(...)`` must not bind subject_key dataclasses:replace."""
    text = '''\
from dataclasses import dataclass, replace
from other_mod import Plan

def go(plan: Plan) -> Plan:
    plan = replace(plan, a=1)
    return replace(plan, b=2)
'''
    key = "other_mod:Plan"
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "REPLACE_SAFE"),
        reconstruction_by_key={key: "SAFE"},
    )
    assert len(sites) == 2
    assert all(s.subject_key == key for s in sites)
    assert all(s.verdict == "admitted" for s in sites)


def test_optional_union_annotation_resolves_non_none_arm() -> None:
    text = '''\
from dataclasses import dataclass, replace
from lawvm.core.timeline_plan import TimelineCompilationPlan

def go(plan: TimelineCompilationPlan | None) -> TimelineCompilationPlan | None:
    if plan is None:
        return None
    return replace(plan, input_residuals=())
'''
    key = "lawvm.core.timeline_plan:TimelineCompilationPlan"
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "REPLACE_SAFE"),
        reconstruction_by_key={key: "SAFE"},
    )
    assert len(sites) == 1
    assert sites[0].subject_key == key
    assert sites[0].verdict == "admitted"


def test_production_factory_only_replace_is_hard_zero_violation() -> None:
    """Guard-liveness: production illegal replace fails the hard-zero numerator."""
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Op:
    target: str

def retarget(op: Op) -> Op:
    return replace(op, target="x")
'''
    key = "lawvm.core.sample:Op"
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "FACTORY_ONLY"),
    )
    assert hard_zero_violations(sites) == sites


def test_nearby_replace_safe_is_not_hard_zero_violation() -> None:
    """Negative: REPLACE_SAFE production replace stays admitted / outside numerator."""
    text = '''\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Leaf:
    n: int

def inc(leaf: Leaf) -> Leaf:
    return replace(leaf, n=leaf.n + 1)
'''
    key = "lawvm.core.sample:Leaf"
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(key, "REPLACE_SAFE"),
        reconstruction_by_key={key: "SAFE"},
    )
    assert sites[0].verdict == "admitted"
    assert hard_zero_violations(sites) == []


def _live_production_sites() -> list[ReplaceCallSite]:
    disposition, reconstruction, successor, _records = load_axis_maps(
        repo_root=_REPO_ROOT
    )
    sites, _residuals = scan_roots(
        _DEFAULT_PRODUCTION_ROOTS,
        repo_root=_REPO_ROOT,
        disposition_by_key=disposition,
        reconstruction_by_key=reconstruction,
        successor_by_key=successor,
    )
    return sites


def test_semantic_production_hard_zero_is_clear() -> None:
    violations = hard_zero_violations(_live_production_sites())
    assert violations == [], (
        "semantic-production replace hard-zero must stay clear:\n"
        + "\n".join(
            f"  {s.path}:{s.line} {s.verdict} {s.subject_key or s.resolution}"
            for s in violations
        )
    )


def test_successor_debt_bank_only_shrinks() -> None:
    sites = _live_production_sites()
    bank = load_transitional_bank(_BANK_PATH)
    unbanked = unbanked_successor_debt(sites, bank)
    assert unbanked == [], (
        "New production replace site lacks a successor proposition (PY-124 C). "
        "Use an exact constructor or a named owner instead:\n"
        + "\n".join(f"  {s.path}:{s.line} {s.site_key}" for s in unbanked)
    )
    stale = stale_transitional_rows(sites, bank)
    assert stale == [], (
        "Paid-down successor debt is still banked; shrink with "
        "`uv run python scripts/inventory_replace_call_sites.py "
        "--update-transitional-bank`:\n"
        + "\n".join(f"  {row.bank_key}" for row in stale)
    )


_LEAF_SITE_TEXT = """\
from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class Leaf:
    n: int

def inc(leaf: Leaf) -> Leaf:
    return replace(leaf, n=leaf.n + 1)
"""
_LEAF_KEY = "lawvm.core.sample:Leaf"


def _leaf_sites(
    text: str = _LEAF_SITE_TEXT, *, successor: str = "NONE"
) -> list[ReplaceCallSite]:
    sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py",
        text=text,
        disposition_by_key=_disp(_LEAF_KEY, "REPLACE_SAFE"),
        reconstruction_by_key={_LEAF_KEY: "SAFE"},
        successor_by_key={_LEAF_KEY: successor},
    )
    return sites


def test_new_unbanked_admitted_site_fails_the_bank() -> None:
    sites = _leaf_sites()
    assert successor_debt_sites(sites) == sites
    assert unbanked_successor_debt(sites, ()) == sites
    banked = tuple(transitional_bank_rows(sites))
    assert unbanked_successor_debt(sites, banked) == []
    assert stale_transitional_rows(sites, banked) == []


def test_removed_banked_site_requires_shrink() -> None:
    banked = tuple(transitional_bank_rows(_leaf_sites()))
    assert stale_transitional_rows([], banked) == list(banked)
    edited = _leaf_sites(_LEAF_SITE_TEXT.replace("leaf.n + 1", "leaf.n + 2"))
    assert unbanked_successor_debt(edited, banked) == edited
    assert stale_transitional_rows(edited, banked) == list(banked)


def test_registered_successor_and_test_surface_are_not_successor_debt() -> None:
    """The scanner honours the successor axis; the class-keyed policy register
    is held empty by ``test_committed_policy_register_is_empty_default_deny``."""
    assert successor_debt_sites(_leaf_sites(successor="OWNER_RECOMPUTE")) == []
    sites, _ = scan_source_text(
        rel_path="tests/test_sample.py",
        text=_LEAF_SITE_TEXT,
        disposition_by_key=_disp("tests.test_sample:Leaf", "REPLACE_SAFE"),
        reconstruction_by_key={"tests.test_sample:Leaf": "SAFE"},
    )
    assert sites[0].verdict == "admitted"
    assert successor_debt_sites(sites) == []


def test_bank_multiplicity_cannot_hide_duplicate_calls() -> None:
    """One banked occurrence covers one call, never every duplicate."""
    text = _LEAF_SITE_TEXT.replace(
        "    return replace(leaf, n=leaf.n + 1)\n",
        "    replace(leaf, n=leaf.n + 1)\n    return replace(leaf, n=leaf.n + 1)\n",
    )
    sites = _leaf_sites(text)
    assert len(sites) == 2 and sites[0].site_key == sites[1].site_key
    (two,) = transitional_bank_rows(sites)
    assert two.multiplicity == 2
    one = TransitionalBankRow(
        path=two.path,
        enclosing=two.enclosing,
        subject_key=two.subject_key,
        structural_fingerprint=two.structural_fingerprint,
    )
    assert len(unbanked_successor_debt(sites, (one,))) == 1
    assert stale_transitional_rows(sites[:1], (two,)) == [two]


def test_bank_update_shrinks_and_refuses_growth(tmp_path: Path) -> None:
    bank_path = tmp_path / "bank.json"
    sites = _leaf_sites()
    assert write_transitional_bank(sites, bank_path) == []
    assert load_transitional_bank(bank_path) == tuple(transitional_bank_rows(sites))
    grown = sites + _leaf_sites(_LEAF_SITE_TEXT.replace("leaf.n + 1", "leaf.n + 3"))
    assert write_transitional_bank(grown, bank_path) == grown[1:]
    assert load_transitional_bank(bank_path) == tuple(transitional_bank_rows(sites))
    assert write_transitional_bank([], bank_path) == []
    assert load_transitional_bank(bank_path) == ()


def test_replace_identity_is_line_free_and_body_exact() -> None:
    first = """\
from dataclasses import replace
class Row:
    value: int
def go(row: Row) -> Row:
    return replace(row, value=1)
"""
    second = first.replace("value=1", "value=2")
    key = "lawvm.core.sample:Row"
    first_sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py", text=first, disposition_by_key=_disp(key, "REPLACE_SAFE")
    )
    second_sites, _ = scan_source_text(
        rel_path="src/lawvm/core/sample.py", text=second, disposition_by_key=_disp(key, "REPLACE_SAFE")
    )
    assert len(first_sites) == len(second_sites) == 1
    assert first_sites[0].site_key != second_sites[0].site_key
    assert ":4:" not in first_sites[0].site_key
    assert ":ast=" in first_sites[0].site_key


def test_replace_identity_qualifies_function_local_class() -> None:
    source = """\
from dataclasses import replace
def outer():
    class Local:
        value: int
        def go(self: Local) -> Local:
            return replace(self, value=1)
"""
    key = "lawvm.core.sample:Local"
    sites, residuals = scan_source_text(
        rel_path="src/lawvm/core/sample.py", text=source, disposition_by_key=_disp(key, "REPLACE_SAFE")
    )
    assert residuals == []
    assert len(sites) == 1
    assert sites[0].enclosing == "outer.Local.go"
    assert ":outer.Local.go:" in sites[0].site_key


def test_transitional_bank_rejects_missing_or_mutated_schema(tmp_path: Path) -> None:
    canonical = json.loads(_BANK_PATH.read_text(encoding="utf-8"))
    for mutation in ("missing", "wrong"):
        payload = dict(canonical)
        if mutation == "missing":
            payload.pop("schema_version")
        else:
            payload["schema_version"] = 999
        path = tmp_path / f"bank-{mutation}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match="schema_version"):
            load_transitional_bank(path)
