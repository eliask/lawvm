#!/usr/bin/env python3
"""Runtime annotation-evaluation curtain (Packet1 #5 / PY-001 / PY-901).

Hard-zero ``typing.get_type_hints``, ``get_type_hints``, ``inspect.get_annotations``,
``annotationlib`` imports/calls, and ``ForwardRef(...)`` construction inside
semantic-profile roots ``src/lawvm/core`` and ``src/lawvm/substrate``.

Tests, scripts, and ``src/lawvm/tools`` remain exempt (tooling profile may
evaluate annotations for structural contracts). Evidence only — does not
authorize replay.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.runtime_annotation_curtain"
SCHEMA_VERSION = 1
BASELINE_PATH = Path("tests/data/runtime_annotation_curtain_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

_EXACT_CALLEES: frozenset[str] = frozenset(
    {
        "get_type_hints",
        "typing.get_type_hints",
        "inspect.get_annotations",
        "annotationlib.get_annotations",
        "ForwardRef",
        "typing.ForwardRef",
        "annotationlib.ForwardRef",
    }
)

KNOWN_KINDS = frozenset(
    {
        "call_get_type_hints",
        "call_get_annotations",
        "call_forward_ref",
        "import_annotationlib",
        "import_from_get_type_hints",
        "import_from_get_annotations",
        "parse_failure",
    }
)

_HARD_ZERO_KINDS = frozenset(
    {
        "call_get_type_hints",
        "call_get_annotations",
        "call_forward_ref",
        "import_annotationlib",
        "import_from_get_type_hints",
        "import_from_get_annotations",
        "parse_failure",
    }
)


@dataclass(frozen=True, slots=True)
class AnnotationEvalHit:
    path: str
    line: int
    kind: str
    label: str
    snippet: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.label}"


@dataclass(frozen=True, slots=True)
class AnnotationEvalResidual:
    kind: str
    path: str
    detail: str


class RuntimeAnnotationCurtainError(RuntimeError):
    """Raised when the runtime annotation curtain gate fails."""


def _call_callee(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_callee(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _classify_call(callee: str) -> str | None:
    if callee in {"get_type_hints", "typing.get_type_hints"}:
        return "call_get_type_hints"
    if callee.endswith(".get_annotations") and callee.split(".", 1)[0] in {
        "inspect",
        "annotationlib",
    }:
        return "call_get_annotations"
    if callee in {"inspect.get_annotations", "annotationlib.get_annotations"}:
        return "call_get_annotations"
    if callee in {"ForwardRef", "typing.ForwardRef", "annotationlib.ForwardRef"}:
        return "call_forward_ref"
    if callee in _EXACT_CALLEES:
        if "get_type_hints" in callee:
            return "call_get_type_hints"
        if "get_annotations" in callee:
            return "call_get_annotations"
        if "ForwardRef" in callee:
            return "call_forward_ref"
    return None


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[AnnotationEvalHit], AnnotationEvalResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], AnnotationEvalResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    hits: list[AnnotationEvalHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = _call_callee(node.func)
            kind = _classify_call(callee)
            if kind is None:
                continue
            hits.append(
                AnnotationEvalHit(
                    path=rel_path,
                    line=node.lineno,
                    kind=kind,
                    label=callee,
                    snippet=(ast.get_source_segment(text, node) or callee)[:200],
                )
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "annotationlib" or alias.name.startswith(
                    "annotationlib."
                ):
                    hits.append(
                        AnnotationEvalHit(
                            path=rel_path,
                            line=node.lineno,
                            kind="import_annotationlib",
                            label=alias.name,
                            snippet=ast.get_source_segment(text, node) or alias.name,
                        )
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module == "annotationlib" or (
                node.module is not None and node.module.startswith("annotationlib.")
            ):
                hits.append(
                    AnnotationEvalHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="import_annotationlib",
                        label=node.module or "annotationlib",
                        snippet=ast.get_source_segment(text, node) or "annotationlib",
                    )
                )
                continue
            if node.module in {"typing", "typing_extensions", "inspect"}:
                for alias in node.names:
                    if alias.name == "get_type_hints":
                        hits.append(
                            AnnotationEvalHit(
                                path=rel_path,
                                line=node.lineno,
                                kind="import_from_get_type_hints",
                                label=f"{node.module}.get_type_hints",
                                snippet=(
                                    ast.get_source_segment(text, node)
                                    or "get_type_hints"
                                ),
                            )
                        )
                    elif alias.name == "get_annotations":
                        hits.append(
                            AnnotationEvalHit(
                                path=rel_path,
                                line=node.lineno,
                                kind="import_from_get_annotations",
                                label=f"{node.module}.get_annotations",
                                snippet=(
                                    ast.get_source_segment(text, node)
                                    or "get_annotations"
                                ),
                            )
                        )
                    elif alias.name == "ForwardRef" and node.module in {
                        "typing",
                        "typing_extensions",
                    }:
                        hits.append(
                            AnnotationEvalHit(
                                path=rel_path,
                                line=node.lineno,
                                kind="call_forward_ref",
                                label=f"{node.module}.ForwardRef",
                                snippet=(
                                    ast.get_source_segment(text, node) or "ForwardRef"
                                ),
                            )
                        )
    return hits, None


def scan_tree(
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[AnnotationEvalHit], list[AnnotationEvalResidual]]:
    hits: list[AnnotationEvalHit] = []
    residuals: list[AnnotationEvalResidual] = []
    for root in SCAN_ROOTS:
        abs_root = repo_root / root
        if not abs_root.exists():
            continue
        for path in sorted(abs_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            text = path.read_text(encoding="utf-8")
            file_hits, residual = scan_source(rel_path=rel, text=text)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def hard_zero_hits(hits: list[AnnotationEvalHit]) -> list[AnnotationEvalHit]:
    return [h for h in hits if h.kind in _HARD_ZERO_KINDS]


def hard_zero_residuals(
    residuals: list[AnnotationEvalResidual],
) -> list[AnnotationEvalResidual]:
    return [r for r in residuals if r.kind == "parse_failure"]


def bankable_site_keys(hits: list[AnnotationEvalHit]) -> list[str]:
    # Target state is empty; any hit is hard-zero and never banked.
    return []


def baseline_payload(
    hits: list[AnnotationEvalHit],
) -> dict[str, object]:
    return {
        "_doc": (
            "Hard-zero curtain for runtime annotation evaluation in "
            "core+substrate (PY-001 / PY-901 / Packet1 #5). "
            "get_type_hints / get_annotations / annotationlib / ForwardRef "
            "are forbidden; tests and tooling remain exempt. Target "
            "banked_sites is empty. Regenerate with "
            "`uv run python scripts/inventory_runtime_annotation_consumers.py "
            "--update-baseline`."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": bankable_site_keys(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "scan_roots": [str(p) for p in SCAN_ROOTS],
    }


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def evaluate_against_baseline(
    hits: list[AnnotationEvalHit],
    residuals: list[AnnotationEvalResidual],
    baseline: dict[str, object] | None = None,
) -> None:
    del baseline  # hard-zero curtain; baseline documents empty bank only
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise RuntimeAnnotationCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_h = hard_zero_hits(hits)
    if hard_h:
        raise RuntimeAnnotationCurtainError(
            "Runtime annotation evaluation is hard-zero in core+substrate:\n  "
            + "\n  ".join(h.site_key for h in hard_h)
        )


def build_full_tree_census(repo_root: Path) -> dict[str, object]:
    """Read-only census including tests/scripts (exam surface; not the curtain)."""
    scan_roots = ("src/lawvm", "tests", "scripts", "subprojects")
    hits: list[AnnotationEvalHit] = []
    for scan_root in scan_roots:
        root = repo_root / scan_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            if any(part.startswith(".") for part in path.parts):
                continue
            file_hits, _residual = scan_source(
                rel_path=rel, text=path.read_text(encoding="utf-8")
            )
            hits.extend(file_hits)

    def _module_role(rel_path: str) -> str:
        if rel_path.startswith("tests/"):
            return "tests"
        if rel_path.startswith("scripts/"):
            return "tooling"
        if rel_path.startswith("subprojects/"):
            return "subprojects"
        if rel_path.startswith("src/lawvm/core/") or rel_path.startswith(
            "src/lawvm/substrate/"
        ):
            return "semantic_cone"
        if rel_path.startswith("src/lawvm/tools/"):
            return "tooling"
        if rel_path.startswith("src/lawvm/"):
            return "frontend"
        return "other"

    by_role: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for hit in hits:
        role = _module_role(hit.path)
        by_role[role] = by_role.get(role, 0) + 1
        by_kind[hit.kind] = by_kind.get(hit.kind, 0) + 1
    return {
        "schema_id": "lawvm.runtime_annotation_consumers",
        "schema_version": SCHEMA_VERSION,
        "total_hits": len(hits),
        "by_role": dict(sorted(by_role.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "hits": [asdict(h) for h in hits],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--census",
        action="store_true",
        help="Full-tree census (tests/tooling included); not the curtain",
    )
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    args = parser.parse_args(argv)

    if args.census:
        report = build_full_tree_census(_REPO_ROOT)
        if args.json:
            json.dump(report, sys.stdout, indent=2, sort_keys=True)
            sys.stdout.write("\n")
        else:
            print(
                f"runtime annotation consumers: {report['total_hits']} hit(s) "
                f"by_role={report['by_role']}"
            )
            hits_raw = report["hits"]
            assert isinstance(hits_raw, list)
            for hit in hits_raw:
                if not isinstance(hit, dict):
                    continue
                row: dict[str, object] = {str(k): v for k, v in hit.items()}
                print(
                    f"  {row.get('path')}:{row.get('line')} "
                    f"{row.get('kind')} {row.get('label')}"
                )
        return 0

    hits, residuals = scan_tree(_REPO_ROOT)
    if args.update_baseline:
        if hard_zero_hits(hits) or hard_zero_residuals(residuals):
            raise SystemExit(
                "Refusing to write baseline while hard-zero hits/residuals exist: "
                f"hits={hard_zero_hits(hits)} residuals={hard_zero_residuals(residuals)}"
            )
        payload = baseline_payload(hits)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        banked = payload["banked_sites"]
        assert isinstance(banked, list)
        print(f"wrote {args.baseline} (banked={len(banked)})")
        return 0

    if args.check:
        baseline: dict[str, object]
        if args.baseline.exists():
            baseline = load_baseline(args.baseline)
        else:
            baseline = {"banked_sites": []}
        try:
            evaluate_against_baseline(hits, residuals, baseline)
        except RuntimeAnnotationCurtainError as exc:
            print(exc, file=sys.stderr)
            return 1
        banked_raw = baseline.get("banked_sites", [])
        banked_n = len(banked_raw) if isinstance(banked_raw, list) else 0
        print(
            f"runtime annotation curtain clear "
            f"(semantic_hits={len(hits)}, banked={banked_n})"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(f"semantic_cone hits={len(hits)} residuals={len(residuals)}")
    for hit in hits:
        print(f"  {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
