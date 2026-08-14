#!/usr/bin/env python3
"""Build an observation-only inventory of test epistemic evidence.

The inventory is deliberately separate from pytest collection and from legal
state.  A small reviewed manifest annotates tests whose proposition and
independence have actually been inspected; every other discovered test stays
in the report as an explicit ``unclassified`` residual.  No category grants
replay authority and no category is inferred from a test name alone.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast


_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_MANIFEST = Path("tests/data/test_epistemic_manifest_v1.json")
_SCHEMA_ID = "lawvm.test_epistemic_inventory"
_SCHEMA_VERSION = 1
_MANIFEST_SCHEMA_ID = "lawvm.test_epistemic_manifest"
_MANIFEST_SCHEMA_VERSION = 1

EpistemicCategory = Literal[
    "independent_semantic",
    "metamorphic_state_machine_bounded_exhaustive",
    "reviewed_conformance",
    "historical_corpus_witness",
    "independent_differential",
    "public_contract",
    "performance_budget",
    "production_path_liveness",
    "behavioral_capture",
    "static_implementation_pin",
]
TestScope = Literal["all", "fi"]
RecordStatus = Literal["annotated", "unclassified"]

_CATEGORIES: frozenset[str] = frozenset(
    {
        "independent_semantic",
        "metamorphic_state_machine_bounded_exhaustive",
        "reviewed_conformance",
        "historical_corpus_witness",
        "independent_differential",
        "public_contract",
        "performance_budget",
        "production_path_liveness",
        "behavioral_capture",
        "static_implementation_pin",
    }
)
_PHASES: frozenset[str] = frozenset(
    {
        "target_resolution",
        "normalization",
        "elaboration",
        "lowering",
        "apply",
        "timeline",
        "commencement",
        "citation_routing",
        "source_pathology_authorization",
    }
)


class ManifestError(ValueError):
    """A manifest is malformed or names a test not present in the tree."""


@dataclass(frozen=True, slots=True)
class TestDeclaration:
    """One statically discoverable pytest function or method."""

    test_id: str
    path: str
    qualified_name: str
    start_line: int


@dataclass(frozen=True, slots=True)
class EvidenceAnnotation:
    """Reviewed evidence metadata for one test declaration."""

    test_id: str
    phase: str
    categories: tuple[EpistemicCategory, ...]
    basis: str
    source_or_reviewer: str
    proposition: str
    independence: str
    reviewed_on: str


@dataclass(frozen=True, slots=True)
class TestEvidenceRecord:
    """A declaration joined to reviewed metadata or an explicit residual."""

    test_id: str
    path: str
    qualified_name: str
    start_line: int
    status: RecordStatus
    phase: str
    categories: tuple[str, ...]
    basis: str
    source_or_reviewer: str
    proposition: str
    independence: str
    reviewed_on: str | None


@dataclass(frozen=True, slots=True)
class ParseFailure:
    """A test module that could not be parsed for the inventory."""

    path: str
    error_type: str
    message: str


@dataclass(frozen=True, slots=True)
class ManifestReceipt:
    """Content identity for the reviewed, observation-only manifest."""

    status: Literal["measured", "not_measured"]
    path: str
    schema: str | None
    sha256: str | None
    reason: str | None


def _required_string(value: object, *, field: str, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{context}: {field} must be a non-empty string")
    return value.strip()


def _required_date(value: object, *, context: str) -> str:
    raw = _required_string(value, field="reviewed_on", context=context)
    try:
        date.fromisoformat(raw)
    except ValueError as exc:
        raise ManifestError(f"{context}: reviewed_on must be YYYY-MM-DD") from exc
    if len(raw) != 10 or raw[4] != "-" or raw[7] != "-":
        raise ManifestError(f"{context}: reviewed_on must be YYYY-MM-DD")
    return raw


def _annotation(value: object, *, index: int) -> EvidenceAnnotation:
    context = f"manifest entries[{index}]"
    if not isinstance(value, dict):
        raise ManifestError(f"{context} must be an object")
    if not all(isinstance(key, str) for key in value):
        raise ManifestError(f"{context} keys must be strings")
    fields = cast(dict[str, object], value)
    test_id = _required_string(fields.get("test_id"), field="test_id", context=context)
    phase = _required_string(fields.get("phase"), field="phase", context=context)
    if phase not in _PHASES:
        raise ManifestError(f"{context}: unknown phase {phase!r}")
    raw_categories = fields.get("categories")
    if not isinstance(raw_categories, list) or not raw_categories or not all(
        isinstance(category, str) for category in raw_categories
    ):
        raise ManifestError(f"{context}: categories must be a non-empty string list")
    categories = tuple(sorted(set(cast(list[str], raw_categories))))
    unknown = sorted(set(categories) - _CATEGORIES)
    if unknown:
        raise ManifestError(f"{context}: unknown epistemic categories {unknown!r}")
    if "unclassified" in categories:
        raise ManifestError(f"{context}: reviewed entries cannot use unclassified")
    if len(categories) != len(raw_categories):
        raise ManifestError(f"{context}: categories must not contain duplicates")
    return EvidenceAnnotation(
        test_id=test_id,
        phase=phase,
        categories=cast(tuple[EpistemicCategory, ...], categories),
        basis=_required_string(fields.get("basis"), field="basis", context=context),
        source_or_reviewer=_required_string(
            fields.get("source_or_reviewer"), field="source_or_reviewer", context=context
        ),
        proposition=_required_string(fields.get("proposition"), field="proposition", context=context),
        independence=_required_string(fields.get("independence"), field="independence", context=context),
        reviewed_on=_required_date(fields.get("reviewed_on"), context=context),
    )


def _manifest_path(root: Path, manifest_path: Path | None) -> Path:
    relative = manifest_path or _DEFAULT_MANIFEST
    return relative if relative.is_absolute() else root / relative


def _load_manifest(
    root: Path,
    manifest_path: Path | None,
) -> tuple[dict[str, EvidenceAnnotation], ManifestReceipt]:
    path = _manifest_path(root, manifest_path)
    if not path.exists():
        return {}, ManifestReceipt(
            status="not_measured",
            path=path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path),
            schema=None,
            sha256=None,
            reason="reviewed test-evidence manifest is unavailable",
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot load test-evidence manifest {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ManifestError(f"test-evidence manifest {path} must be an object")
    if not all(isinstance(key, str) for key in raw):
        raise ManifestError(f"test-evidence manifest {path} keys must be strings")
    fields = cast(dict[str, object], raw)
    schema_id = fields.get("schema_id")
    schema_version = fields.get("schema_version")
    if schema_id != _MANIFEST_SCHEMA_ID or schema_version != _MANIFEST_SCHEMA_VERSION:
        raise ManifestError(
            f"test-evidence manifest {path} has unsupported schema "
            f"{schema_id!r}.v{schema_version!r}"
        )
    raw_entries = fields.get("entries")
    if not isinstance(raw_entries, list):
        raise ManifestError(f"test-evidence manifest {path}: entries must be a list")
    annotations: dict[str, EvidenceAnnotation] = {}
    for index, raw_entry in enumerate(raw_entries):
        annotation = _annotation(raw_entry, index=index)
        if annotation.test_id in annotations:
            raise ManifestError(f"duplicate manifest test_id {annotation.test_id!r}")
        annotations[annotation.test_id] = annotation
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return annotations, ManifestReceipt(
        status="measured",
        path=path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path),
        schema=f"{_MANIFEST_SCHEMA_ID}.v{_MANIFEST_SCHEMA_VERSION}",
        sha256=f"sha256:{digest}",
        reason=None,
    )


def _is_test_file(path: Path) -> bool:
    return path.name.startswith("test_") and path.suffix == ".py" or (
        path.name.endswith("_test.py")
    )


def _iter_test_files(root: Path, scope: TestScope) -> tuple[Path, ...]:
    tests_root = root / "tests"
    if not tests_root.exists():
        return ()
    found: list[Path] = []
    for path in sorted(tests_root.rglob("*.py")):
        if any(part in {"__pycache__", ".git"} for part in path.parts) or not _is_test_file(path):
            continue
        if scope == "fi" and not path.name.startswith("test_fi_"):
            continue
        found.append(path)
    return tuple(found)


def _test_declarations(tree: ast.AST, path: str) -> tuple[TestDeclaration, ...]:
    found: list[TestDeclaration] = []

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name.startswith("test_"):
                    qualified = "::".join((*scope, child.name))
                    found.append(
                        TestDeclaration(
                            test_id=f"{path}::{qualified}",
                            path=path,
                            qualified_name=qualified,
                            start_line=child.lineno,
                        )
                    )
                # Nested test functions are not pytest declarations; do not
                # accidentally attribute their names as independent tests.
                continue
            if isinstance(child, ast.ClassDef):
                walk(child, (*scope, child.name))

    walk(tree, ())
    return tuple(sorted(found, key=lambda item: (item.path, item.start_line, item.test_id)))


def collect_test_evidence(
    repo_root: Path | None = None,
    *,
    scope: TestScope = "fi",
    manifest_path: Path | None = None,
) -> tuple[tuple[TestEvidenceRecord, ...], tuple[ParseFailure, ...], ManifestReceipt]:
    """Collect declarations and join only explicitly reviewed annotations."""

    root = (repo_root or _REPO_ROOT).resolve()
    annotations, receipt = _load_manifest(root, manifest_path)
    declarations: list[TestDeclaration] = []
    failures: list[ParseFailure] = []
    for path in _iter_test_files(root, scope):
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            failures.append(
                ParseFailure(path=relative, error_type=type(exc).__name__, message=str(exc))
            )
            continue
        declarations.extend(_test_declarations(tree, relative))
    by_id = {declaration.test_id: declaration for declaration in declarations}
    # One manifest may cover several inventory scopes.  Validate only rows
    # whose source test file belongs to the selected tree; a valid annotation
    # for an excluded scope is intentionally carried by the shared manifest
    # but must not make a narrower report fail.  Unknown rows inside the
    # selected tree remain fail-loud.
    selected_paths = {declaration.path for declaration in declarations}
    scoped_annotations = {
        test_id: annotation
        for test_id, annotation in annotations.items()
        if test_id.split("::", 1)[0] in selected_paths
    }
    unknown_manifest_ids = sorted(set(scoped_annotations) - set(by_id))
    if unknown_manifest_ids:
        raise ManifestError(
            "manifest names tests outside the selected tree: " + ", ".join(unknown_manifest_ids)
        )
    records: list[TestEvidenceRecord] = []
    for declaration in declarations:
        annotation = scoped_annotations.get(declaration.test_id)
        if annotation is None:
            records.append(
                TestEvidenceRecord(
                    test_id=declaration.test_id,
                    path=declaration.path,
                    qualified_name=declaration.qualified_name,
                    start_line=declaration.start_line,
                    status="unclassified",
                    phase="not_measured",
                    categories=("unclassified",),
                    basis="no reviewed manifest row; retained as an explicit residual",
                    source_or_reviewer="complexity-reduction/test-evidence census",
                    proposition="not measured",
                    independence="not measured",
                    reviewed_on=None,
                )
            )
            continue
        records.append(
            TestEvidenceRecord(
                test_id=declaration.test_id,
                path=declaration.path,
                qualified_name=declaration.qualified_name,
                start_line=declaration.start_line,
                status="annotated",
                phase=annotation.phase,
                categories=annotation.categories,
                basis=annotation.basis,
                source_or_reviewer=annotation.source_or_reviewer,
                proposition=annotation.proposition,
                independence=annotation.independence,
                reviewed_on=annotation.reviewed_on,
            )
        )
    return tuple(records), tuple(sorted(failures, key=lambda item: item.path)), receipt


def build_report(
    repo_root: Path | None = None,
    *,
    scope: TestScope = "fi",
    manifest_path: Path | None = None,
) -> dict[str, object]:
    """Return the deterministic observation/projection report."""

    records, failures, receipt = collect_test_evidence(
        repo_root, scope=scope, manifest_path=manifest_path
    )
    category_counts: dict[str, int] = {category: 0 for category in sorted(_CATEGORIES)}
    category_counts["unclassified"] = 0
    for record in records:
        for category in record.categories:
            category_counts[category] = category_counts.get(category, 0) + 1
    return {
        "schema": f"{_SCHEMA_ID}.v{_SCHEMA_VERSION}",
        "schema_id": _SCHEMA_ID,
        "schema_version": _SCHEMA_VERSION,
        "scope": scope,
        "authority": "observation_only",
        "manifest": asdict(receipt),
        "tests": [asdict(record) for record in records],
        "parse_failures": [asdict(failure) for failure in failures],
        "summary": {
            "declaration_count": len(records),
            "annotated_count": sum(record.status == "annotated" for record in records),
            "unclassified_count": sum(record.status == "unclassified" for record in records),
            "parse_failure_count": len(failures),
            "category_counts": category_counts,
        },
    }


def _print_summary(report: dict[str, object]) -> None:
    summary = cast(dict[str, object], report["summary"])
    print(
        f"scope={report['scope']} declarations={summary['declaration_count']} "
        f"annotated={summary['annotated_count']} "
        f"unclassified={summary['unclassified_count']} "
        f"parse_failures={summary['parse_failure_count']}"
    )
    counts = cast(dict[str, int], summary["category_counts"])
    for category, count in sorted(counts.items()):
        if count:
            print(f"  {category}: {count}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("all", "fi"), default="fi")
    parser.add_argument("--manifest", type=Path, default=None, metavar="PATH")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", type=Path, default=None, metavar="PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = build_report(scope=cast(TestScope, args.scope), manifest_path=args.manifest)
    encoded = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded, encoding="utf-8")
    if args.as_json:
        print(encoded, end="")
    else:
        _print_summary(report)
    return 1 if report["parse_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
