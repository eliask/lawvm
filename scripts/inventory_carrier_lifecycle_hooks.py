#!/usr/bin/env python3
"""Carrier pickle/copy lifecycle-hook curtain (atlas C-10 / TASK-321 DETECTOR).

Scans ``src/lawvm/core`` + ``src/lawvm/substrate`` for class-body definitions of
``__copy__`` / ``__deepcopy__`` / ``__getstate__`` / ``__setstate__`` /
``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__`` / ``__getnewargs_ex__``,
plus ``copyreg`` registrations.

Unauthorized hooks are hard-zero. Tip allowlist is exactly the FrozenDict /
FrozenList hooks that already exist (shrink-only exact-site bank). Does not
authorize pickle as a LawVM codec or integrity path (PY-002 still owns that).

Evidence only — does not authorize replay. Does not touch FI apply.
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
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.carrier_lifecycle_hooks_inventory"
SCHEMA_VERSION = 1
BASELINE_SCHEMA_ID = "lawvm.carrier_lifecycle_hooks_baseline"
BASELINE_PATH = Path("tests/data/carrier_lifecycle_hooks_baseline.json")

_HOOK_NAMES = frozenset(
    {
        "__copy__",
        "__deepcopy__",
        "__getstate__",
        "__setstate__",
        "__reduce__",
        "__reduce_ex__",
        "__getnewargs__",
        "__getnewargs_ex__",
    }
)
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class LifecycleHookHit:
    path: str
    line: int
    kind: str
    class_name: str | None
    label: str

    @property
    def site_key(self) -> str:
        owner = self.class_name or "<module>"
        return f"{self.path}:{self.line}:{self.kind}:{owner}"


@dataclass(frozen=True, slots=True)
class LifecycleHookResidual:
    kind: str
    path: str
    detail: str


class CarrierLifecycleHookCurtainError(RuntimeError):
    """Raised when the carrier lifecycle-hook curtain gate fails."""


def _call_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        cur: ast.expr = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
            return ".".join(reversed(parts))
    return None


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[LifecycleHookHit], LifecycleHookResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], LifecycleHookResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    hits: list[LifecycleHookHit] = []
    copyreg_aliases: set[str] = set()
    pickle_from_copyreg: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "copyreg" or alias.name.startswith("copyreg."):
                    copyreg_aliases.add(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module == "copyreg":
            for alias in node.names:
                if alias.name == "*":
                    pickle_from_copyreg.add("pickle")
                    continue
                bound = alias.asname or alias.name
                if alias.name == "pickle":
                    pickle_from_copyreg.add(bound)
                copyreg_aliases.add("copyreg")

    def visit_class(class_node: ast.ClassDef) -> None:
        for stmt in class_node.body:
            if isinstance(stmt, ast.ClassDef):
                visit_class(stmt)
                continue
            if (
                isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                and stmt.name in _HOOK_NAMES
            ):
                hits.append(
                    LifecycleHookHit(
                        path=rel_path,
                        line=stmt.lineno,
                        kind=stmt.name,
                        class_name=class_node.name,
                        label=f"{class_node.name}.{stmt.name}",
                    )
                )

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in _HOOK_NAMES:
            hits.append(
                LifecycleHookHit(
                    path=rel_path,
                    line=node.lineno,
                    kind=node.name,
                    class_name=None,
                    label=node.name,
                )
            )
        elif isinstance(node, ast.ClassDef):
            visit_class(node)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if name is None:
            continue
        is_copyreg_pickle = False
        if name in pickle_from_copyreg:
            is_copyreg_pickle = True
        elif "." in name:
            head, _, tail = name.partition(".")
            if head in copyreg_aliases and tail == "pickle":
                is_copyreg_pickle = True
        if not is_copyreg_pickle:
            continue
        hits.append(
            LifecycleHookHit(
                path=rel_path,
                line=node.lineno,
                kind="copyreg_pickle",
                class_name=None,
                label="copyreg.pickle",
            )
        )

    return hits, None


def _scan_file(
    path: Path, repo_root: Path
) -> tuple[list[LifecycleHookHit], LifecycleHookResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], LifecycleHookResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[LifecycleHookHit], list[LifecycleHookResidual]]:
    hits: list[LifecycleHookHit] = []
    residuals: list[LifecycleHookResidual] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_hits, residual = _scan_file(path, repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def allowlisted_site_keys(hits: list[LifecycleHookHit]) -> list[str]:
    """Return site keys present in *hits* that match the tip Frozen* allowlist shape.

    The baseline owns the exact allowlist; this helper is only for payload shape.
    """
    return sorted({h.site_key for h in hits})


def hard_zero_residuals(
    residuals: list[LifecycleHookResidual],
) -> list[LifecycleHookResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def unauthorized_hits(
    hits: list[LifecycleHookHit], allowlisted: set[str]
) -> list[LifecycleHookHit]:
    return [h for h in hits if h.site_key not in allowlisted]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_payload(
    hits: list[LifecycleHookHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    allowlisted = sorted({h.site_key for h in hits})
    notes = site_notes or {}
    return {
        "_doc": (
            "Shrink-only allowlist for carrier pickle/copy lifecycle hooks "
            "(atlas C-10 / TASK-321). Unauthorized hooks in core+substrate are "
            "hard-zero. Tip allowlist is FrozenDict/FrozenList hooks only. "
            "Does not authorize pickle as a LawVM codec (PY-002). Regenerate: "
            "uv run python scripts/inventory_carrier_lifecycle_hooks.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "allowlisted_sites": allowlisted,
        "site_notes": {k: notes[k] for k in allowlisted if k in notes},
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
    }


def evaluate_against_baseline(
    hits: list[LifecycleHookHit],
    residuals: list[LifecycleHookResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise CarrierLifecycleHookCurtainError(f"Hard-zero residuals: {detail}")

    allow_raw = baseline.get("allowlisted_sites", [])
    if not isinstance(allow_raw, list):
        raise CarrierLifecycleHookCurtainError(
            "baseline allowlisted_sites must be a list"
        )
    allowlisted = {str(item) for item in allow_raw}
    unauthorized = unauthorized_hits(hits, allowlisted)
    if unauthorized:
        detail = "\n".join(f"  {h.site_key}" for h in unauthorized)
        raise CarrierLifecycleHookCurtainError(
            "Hard-zero unauthorized carrier lifecycle hooks:\n" + detail
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    args = parser.parse_args(argv)

    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    baseline_path = args.baseline or (_REPO_ROOT / BASELINE_PATH)

    if args.update_baseline:
        notes = {
            "src/lawvm/core/frozen_values.py:56:__copy__:FrozenDict": (
                "Immutable dict subclass; shallow copy returns FrozenDict(self)."
            ),
            "src/lawvm/core/frozen_values.py:59:__deepcopy__:FrozenDict": (
                "Immutable dict subclass; deep-copies nested payloads."
            ),
            "src/lawvm/core/frozen_values.py:67:__reduce_ex__:FrozenDict": (
                "Reconstruction via (FrozenDict, (dict(self),)); does NOT admit "
                "pickle as a LawVM integrity/codec path (PY-002)."
            ),
            "src/lawvm/core/provenance_graph.py:78:__deepcopy__:FrozenList": (
                "Immutable list subclass; deep-copies elements."
            ),
        }
        if hard_zero_residuals(residuals):
            raise SystemExit(
                f"Refusing to bank with residuals: {hard_zero_residuals(residuals)!r}"
            )
        # Only bank the known Frozen* tip hooks; refuse if unexpected sites exist.
        expected = set(notes)
        current = {h.site_key for h in hits}
        unexpected = sorted(current - expected)
        if unexpected:
            raise SystemExit(
                "Refusing to bank unexpected lifecycle hooks:\n  "
                + "\n  ".join(unexpected)
            )
        missing = sorted(expected - current)
        if missing:
            raise SystemExit(
                "Tip allowlist expected Frozen* hooks missing (shrink or fix):\n  "
                + "\n  ".join(missing)
            )
        payload = baseline_payload(hits, site_notes=notes)
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        allow = payload["allowlisted_sites"]
        assert isinstance(allow, list)
        print(f"wrote {baseline_path} (allowlisted={len(allow)})")
        return 0

    if args.check:
        if not baseline_path.exists():
            raise SystemExit(f"missing baseline: {baseline_path}")
        baseline = load_baseline(baseline_path)
        evaluate_against_baseline(hits, residuals, baseline)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        print(
            "OK carrier_lifecycle_hooks "
            f"(hits={len(hits)}, allowlisted={len(allow_raw)}, "
            f"unauthorized=0)"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "total": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(f"total={payload['total']}")
        for kind, n in Counter(payload["kind_counts"]).most_common():
            print(f"  {n:5d}  {kind}")
        for hit in hits:
            print(f"  {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
