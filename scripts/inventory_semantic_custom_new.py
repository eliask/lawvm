#!/usr/bin/env python3
"""Semantic-profile ``__new__`` census (atlas C-02 / TASK-302 DETECTOR_REFINED).

Scans ``src/lawvm/core`` + ``src/lawvm/substrate`` for ``def __new__``.

Hard-zero (never banked):
  - ``frozen_dataclass`` carrier ``__new__`` (cannot be REPLACE_SAFE)
  - module-level ``__new__``
  - plain non-metaclass class ``__new__``
  - parse failures

Shrink-only bank:
  - ``metaclass`` ``__new__`` (finality / subclass forbid helpers)

Evidence only — does not authorize replay or mass-rewrite carriers.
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

SCHEMA_ID = "lawvm.semantic_custom_new_inventory"
SCHEMA_VERSION = 1
BASELINE_SCHEMA_ID = "lawvm.semantic_custom_new_baseline"
BASELINE_PATH = Path("tests/data/semantic_custom_new_baseline.json")

KINDS = frozenset(
    {
        "frozen_dataclass",
        "metaclass",
        "plain_class",
        "module_level",
    }
)
_HARD_ZERO_KINDS = frozenset({"frozen_dataclass", "plain_class", "module_level"})
_BANKABLE_KINDS = frozenset({"metaclass"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class CustomNewHit:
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
class CustomNewResidual:
    kind: str
    path: str
    detail: str


class SemanticCustomNewCurtainError(RuntimeError):
    """Raised when the semantic ``__new__`` curtain gate fails."""


def _is_dataclass(class_node: ast.ClassDef) -> tuple[bool, bool]:
    is_dc = False
    frozen = False
    for dec in class_node.decorator_list:
        name: str | None = None
        call: ast.Call | None = None
        if isinstance(dec, ast.Name):
            name = dec.id
        elif isinstance(dec, ast.Attribute):
            name = dec.attr
        elif isinstance(dec, ast.Call):
            call = dec
            if isinstance(dec.func, ast.Name):
                name = dec.func.id
            elif isinstance(dec.func, ast.Attribute):
                name = dec.func.attr
        if name != "dataclass":
            continue
        is_dc = True
        if call is None:
            continue
        for kw in call.keywords:
            if kw.arg == "frozen" and isinstance(kw.value, ast.Constant):
                frozen = kw.value.value is True
    return is_dc, frozen


def _bases_suggest_metaclass(class_node: ast.ClassDef) -> bool:
    for base in class_node.bases:
        if isinstance(base, ast.Name) and base.id in {"type", "ABCMeta"}:
            return True
        if isinstance(base, ast.Attribute) and base.attr in {"ABCMeta"}:
            return True
    # Name convention: *Meta used as metaclass helpers in-tree.
    return class_node.name.endswith("Meta")


def _classify_class_new(class_node: ast.ClassDef) -> str:
    is_dc, frozen = _is_dataclass(class_node)
    if is_dc and frozen:
        return "frozen_dataclass"
    if _bases_suggest_metaclass(class_node):
        return "metaclass"
    return "plain_class"


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[CustomNewHit], CustomNewResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], CustomNewResidual(kind="parse_failure", path=rel_path, detail=str(exc))

    hits: list[CustomNewHit] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "__new__":
            hits.append(
                CustomNewHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="module_level",
                    class_name=None,
                    label="__new__",
                )
            )
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if (
                    isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and stmt.name == "__new__"
                ):
                    kind = _classify_class_new(node)
                    hits.append(
                        CustomNewHit(
                            path=rel_path,
                            line=stmt.lineno,
                            kind=kind,
                            class_name=node.name,
                            label=f"{node.name}.__new__",
                        )
                    )
    return hits, None


def _scan_file(
    path: Path, repo_root: Path
) -> tuple[list[CustomNewHit], CustomNewResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], CustomNewResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[CustomNewHit], list[CustomNewResidual]]:
    hits: list[CustomNewHit] = []
    residuals: list[CustomNewResidual] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_hits, residual = _scan_file(path, repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def hard_zero_hits(hits: list[CustomNewHit]) -> list[CustomNewHit]:
    return [h for h in hits if h.kind in _HARD_ZERO_KINDS]


def bankable_site_keys(hits: list[CustomNewHit]) -> list[str]:
    return sorted({h.site_key for h in hits if h.kind in _BANKABLE_KINDS})


def hard_zero_residuals(residuals: list[CustomNewResidual]) -> list[CustomNewResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_payload(
    hits: list[CustomNewHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    banked = bankable_site_keys(hits)
    notes = site_notes or {}
    return {
        "_doc": (
            "Shrink-only bank for semantic-profile metaclass __new__ "
            "(atlas C-02 / TASK-302). frozen_dataclass / plain_class / "
            "module_level __new__ are hard-zero (cannot qualify REPLACE_SAFE). "
            "Regenerate: uv run python scripts/inventory_semantic_custom_new.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "banked_sites": banked,
        "site_notes": {k: notes[k] for k in banked if k in notes},
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
    }


def evaluate_against_baseline(
    hits: list[CustomNewHit],
    residuals: list[CustomNewResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise SemanticCustomNewCurtainError(f"Hard-zero residuals: {detail}")

    hard = hard_zero_hits(hits)
    if hard:
        detail = "\n".join(f"  {h.site_key}" for h in hard)
        raise SemanticCustomNewCurtainError(
            "Hard-zero semantic __new__ hits (frozen/plain/module):\n" + detail
        )

    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise SemanticCustomNewCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        raise SemanticCustomNewCurtainError(
            "New unbanked metaclass __new__ sites:\n  " + "\n  ".join(new_sites)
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
            "src/lawvm/core/source_instruction_scope.py:1351:metaclass:_FinalMeta": (
                "Metaclass finality helper (subclass forbid). Not a frozen "
                "carrier; does not mint REPLACE_SAFE. I-05 adjacent."
            ),
        }
        payload = baseline_payload(hits, site_notes=notes)
        if hard_zero_hits(hits) or hard_zero_residuals(residuals):
            raise SystemExit(
                "Refusing to bank hard-zero hits/residuals: "
                f"hits={hard_zero_hits(hits)!r} residuals={hard_zero_residuals(residuals)!r}"
            )
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        banked = payload["banked_sites"]
        assert isinstance(banked, list)
        print(f"wrote {baseline_path} (banked={len(banked)})")
        return 0

    if args.check:
        baseline: dict[str, object]
        if baseline_path.exists():
            baseline = load_baseline(baseline_path)
        else:
            baseline = {"banked_sites": list[str]()}
        evaluate_against_baseline(hits, residuals, baseline)
        print(
            f"OK semantic_custom_new "
            f"(hits={len(hits)}, banked={len(bankable_site_keys(hits))}, "
            f"hard_zero={len(hard_zero_hits(hits))})"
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
