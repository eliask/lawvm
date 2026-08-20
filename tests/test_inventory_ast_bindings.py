"""AST binding helper guard-liveness for inventory gate scanners.

Trip fixtures prove capability, exception/lazy/async, and profile-assignment
scanners resolve import aliases, assignment rebinding, and nested-scope
bindings — not only bare attribute chains and surface spellings.

Does not claim total AST/dataflow coverage.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.inventory_ast_bindings import (
    build_binding_map,
    is_dataclass_decorator,
    resolve_callee,
    resolve_name,
    resolve_type_label,
)
from scripts.inventory_python_capability_gates import scan_source as scan_capability
from scripts.inventory_python_profile_assignment import _scan_unresolved_cone_imports
from scripts.inventory_semantic_exc_lazy_async import scan_source as scan_exc_lazy_async

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CORE_SAMPLE = "src/lawvm/core/tree_ops.py"
_FRONTEND_SAMPLE = "src/lawvm/norway/grafter.py"


class TestInventoryAstBindings:
    def test_import_alias_resolves_to_canonical_dotted_name(self) -> None:
        tree = ast.parse("from inspect import getdoc as read_doc\n")
        bindings = build_binding_map(tree)
        assert resolve_name("read_doc", bindings) == "inspect.getdoc"
        call = ast.parse("read_doc(x)", mode="eval").body
        assert isinstance(call, ast.Call)
        assert resolve_callee(call.func, bindings)[0] == "inspect.getdoc"

    def test_assignment_alias_chases_simple_rebind(self) -> None:
        tree = ast.parse("Exc = Exception\n")
        bindings = build_binding_map(tree)
        assert resolve_type_label(ast.parse("Exc", mode="eval").body, bindings) == "Exception"

    def test_attribute_assignment_alias_resolves(self) -> None:
        tree = ast.parse("import inspect\nclean = inspect.cleandoc\n")
        bindings = build_binding_map(tree)
        assert resolve_name("clean", bindings) == "inspect.cleandoc"

    def test_dataclass_decorator_alias_is_detected(self) -> None:
        tree = ast.parse("from dataclasses import dataclass as dc\n")
        bindings = build_binding_map(tree)
        class_node = ast.parse("@dc(frozen=True)\nclass X:\n    pass").body[0]
        assert isinstance(class_node, ast.ClassDef)
        deco = class_node.decorator_list[0]
        assert is_dataclass_decorator(deco, bindings)


class TestCapabilityGateAliasTrips:
    def test_docstring_parse_via_from_import_alias(self) -> None:
        text = "from inspect import getdoc\nvalue = getdoc(fn)\n"
        hits, residual = scan_capability(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"doc"}),
        )
        assert residual is None
        assert any(hit.kind == "docstring_runtime_parse" for hit in hits)

    def test_docstring_parse_via_assignment_alias(self) -> None:
        text = "import inspect\ncleandoc = inspect.cleandoc\nvalue = cleandoc(fn)\n"
        hits, _ = scan_capability(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"doc"}),
        )
        assert any(hit.kind == "docstring_runtime_parse" for hit in hits)

    def test_parser_ctor_via_from_import_alias(self) -> None:
        text = "from lxml.etree import XMLParser\nparser = XMLParser(recover=True)\n"
        hits, _ = scan_capability(
            rel_path=_FRONTEND_SAMPLE,
            module="lawvm.norway.grafter",
            text=text,
            gates=frozenset({"parser"}),
        )
        assert any(hit.kind == "recovering_parser_ctor" for hit in hits)

    def test_parse_corpus_xml_via_assignment_alias(self) -> None:
        text = "pcx = parse_corpus_xml\nroot = pcx(data, recover=True)\n"
        hits, _ = scan_capability(
            rel_path=_FRONTEND_SAMPLE,
            module="lawvm.norway.grafter",
            text=text,
            gates=frozenset({"parser"}),
        )
        assert any(hit.kind == "permissive_xml_recovery" for hit in hits)

    def test_frozen_dataclass_via_decorator_import_alias(self) -> None:
        text = """
from dataclasses import dataclass as dc

@dc(frozen=True)
class Ledger:
    items: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.items)
"""
        hits, _ = scan_capability(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"dunder"}),
        )
        assert any(hit.kind == "status_bool_dunder" for hit in hits)

    def test_nested_function_doc_trip_is_visible(self) -> None:
        text = """
def helper():
    from inspect import getdoc
    return getdoc(fn)
"""
        hits, _ = scan_capability(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
            gates=frozenset({"doc"}),
        )
        assert any(hit.kind == "docstring_runtime_parse" for hit in hits)


class TestExcLazyAsyncAliasTrips:
    def test_contextlib_suppress_from_import_alias(self) -> None:
        text = "from contextlib import suppress\nwith suppress(ValueError):\n    x = 1\n"
        hits, residual = scan_exc_lazy_async(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert residual is None
        assert any(hit.kind == "exc_contextlib_suppress" for hit in hits)

    def test_broad_except_via_type_assignment_alias(self) -> None:
        text = "Exc = Exception\ntry:\n    x = 1\nexcept Exc:\n    pass\n"
        hits, _ = scan_exc_lazy_async(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "exc_broad_handler" and hit.label == "Exception" for hit in hits)

    def test_nested_async_def_is_hard_zero(self) -> None:
        text = "def outer():\n    async def inner():\n        return 1\n"
        hits, _ = scan_exc_lazy_async(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "async_def" and hit.label == "inner" for hit in hits)

    def test_nested_bare_except_is_flagged(self) -> None:
        text = "def outer():\n    try:\n        x = 1\n    except:\n        pass\n"
        hits, _ = scan_exc_lazy_async(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "exc_bare_except" for hit in hits)

    def test_nested_public_generator_is_flagged(self) -> None:
        text = "def outer():\n    def gen():\n        yield 1\n"
        hits, _ = scan_exc_lazy_async(
            rel_path=_CORE_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "lazy_public_generator" and hit.label == "gen" for hit in hits)


class TestProfileAssignmentImportTrips:
    def test_nested_import_from_existing_module_is_not_residual(self, tmp_path: Path) -> None:
        rel = "src/lawvm/core/example_nested_import.py"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "def outer() -> None:\n    from lawvm.core import legal_address\n",
            encoding="utf-8",
        )
        mod_to_path = {"lawvm.core.example_nested_import": path}
        all_mods = {"lawvm.core.example_nested_import", "lawvm.core.legal_address"}
        residuals = _scan_unresolved_cone_imports(
            cone=frozenset({"lawvm.core.example_nested_import"}),
            mod_to_path=mod_to_path,
            all_mods=all_mods,
            src_root=tmp_path / "src",
            repo_root=tmp_path,
        )
        assert residuals == []

    def test_nested_import_of_missing_module_is_hard_zero(self, tmp_path: Path) -> None:
        rel = "src/lawvm/core/example_nested_import.py"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "def outer() -> None:\n    from lawvm.missing_alias_trip import widget\n",
            encoding="utf-8",
        )
        mod_to_path = {"lawvm.core.example_nested_import": path}
        all_mods = {"lawvm.core.example_nested_import"}
        residuals = _scan_unresolved_cone_imports(
            cone=frozenset({"lawvm.core.example_nested_import"}),
            mod_to_path=mod_to_path,
            all_mods=all_mods,
            src_root=tmp_path / "src",
            repo_root=tmp_path,
        )
        assert any(item.kind == "unresolved_semantic_cone_import" for item in residuals)


class TestInventoryAstBindingsShardOwnership:
    def test_helper_and_trip_tests_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_ast_bindings.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_ast_bindings.py"
        ]
        assert "test_inventory_ast_bindings.py" in SHARD_PATTERNS["core_discipline_gates"]
