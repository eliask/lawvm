#!/usr/bin/env python3
"""Module ``__getattr__`` / lazy-export curtain (atlas I-04 / TASK-303).

Semantic cone (``src/lawvm/core`` + ``src/lawvm/substrate``):
  - module-level ``def __getattr__`` is shrink-only banked (package re-export
    shims only; not a lazy semantic outcome API)
  - class-level ``__getattr__`` / ``__getattribute__`` / ``__delattr__`` in the
    semantic cone is hard-zero
  - parse failures are hard-zero

Core already hard-zeros these defs via ``tests/test_core_reflection_ratchet.py``
(PY-100). This curtain extends the module-lazy-export tooth to substrate and
documents tooling-profile class shims outside the semantic cone.

Tooling census (``src/lawvm/tools``): class ``__getattr__`` sites are listed in
``tooling_shim_sites`` (observation / bank; not a semantic hard-zero subject).

Evidence only — does not authorize replay.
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
_SEMANTIC_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)
_TOOLING_ROOTS = (_REPO_ROOT / "src" / "lawvm" / "tools",)

SCHEMA_ID = "lawvm.module_getattr_lazy_export_inventory"
SCHEMA_VERSION = 1
BASELINE_SCHEMA_ID = "lawvm.module_getattr_lazy_export_baseline"
BASELINE_PATH = Path("tests/data/module_getattr_lazy_export_baseline.json")

_DUUNDER = frozenset({"__getattr__", "__getattribute__", "__delattr__"})
_HARD_ZERO_KINDS = frozenset(
    {
        "class___getattr___def",
        "class___getattribute___def",
        "class___delattr___def",
    }
)
_BANKABLE_KINDS = frozenset({"module___getattr___def"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class GetAttrHit:
    path: str
    line: int
    kind: str
    owner: str
    profile: str  # semantic | tooling

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.owner}"


@dataclass(frozen=True, slots=True)
class GetAttrResidual:
    kind: str
    path: str
    detail: str


class ModuleGetAttrCurtainError(RuntimeError):
    """Raised when the module ``__getattr__`` curtain gate fails."""


def scan_source(
    *, rel_path: str, text: str, profile: str
) -> tuple[list[GetAttrHit], GetAttrResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], GetAttrResidual(kind="parse_failure", path=rel_path, detail=str(exc))

    hits: list[GetAttrHit] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in _DUUNDER:
            hits.append(
                GetAttrHit(
                    path=rel_path,
                    line=node.lineno,
                    kind=f"module_{node.name}_def",
                    owner="<module>",
                    profile=profile,
                )
            )
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if (
                    isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and stmt.name in _DUUNDER
                ):
                    hits.append(
                        GetAttrHit(
                            path=rel_path,
                            line=stmt.lineno,
                            kind=f"class_{stmt.name}_def",
                            owner=node.name,
                            profile=profile,
                        )
                    )
    return hits, None


def _scan_file(
    path: Path, *, repo_root: Path, profile: str
) -> tuple[list[GetAttrHit], GetAttrResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], GetAttrResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text, profile=profile)


def scan_tree(
    *,
    repo_root: Path = _REPO_ROOT,
    semantic_roots: tuple[Path, ...] = _SEMANTIC_ROOTS,
    tooling_roots: tuple[Path, ...] = _TOOLING_ROOTS,
) -> tuple[list[GetAttrHit], list[GetAttrResidual]]:
    hits: list[GetAttrHit] = []
    residuals: list[GetAttrResidual] = []
    for profile, roots in (("semantic", semantic_roots), ("tooling", tooling_roots)):
        for root in roots:
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.py")):
                file_hits, residual = _scan_file(path, repo_root=repo_root, profile=profile)
                hits.extend(file_hits)
                if residual is not None:
                    residuals.append(residual)
    return hits, residuals


def semantic_hits(hits: list[GetAttrHit]) -> list[GetAttrHit]:
    return [h for h in hits if h.profile == "semantic"]


def tooling_hits(hits: list[GetAttrHit]) -> list[GetAttrHit]:
    return [h for h in hits if h.profile == "tooling"]


def hard_zero_semantic_hits(hits: list[GetAttrHit]) -> list[GetAttrHit]:
    return [h for h in semantic_hits(hits) if h.kind in _HARD_ZERO_KINDS]


def bankable_semantic_site_keys(hits: list[GetAttrHit]) -> list[str]:
    return sorted(
        {
            h.site_key
            for h in semantic_hits(hits)
            if h.kind in _BANKABLE_KINDS
        }
    )


def tooling_shim_site_keys(hits: list[GetAttrHit]) -> list[str]:
    return sorted({h.site_key for h in tooling_hits(hits)})


def hard_zero_residuals(residuals: list[GetAttrResidual]) -> list[GetAttrResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_payload(
    hits: list[GetAttrHit],
    *,
    site_notes: dict[str, str] | None = None,
    tooling_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    banked = bankable_semantic_site_keys(hits)
    tooling = tooling_shim_site_keys(hits)
    notes = site_notes or {}
    tnotes = tooling_notes or {}
    return {
        "_doc": (
            "I-04 / TASK-303: module __getattr__ / lazy-export curtain. "
            "Semantic cone (core+substrate): bank package-level module "
            "__getattr__ re-export shims shrink-only; class __getattr__/ "
            "__getattribute__/__delattr__ hard-zero. Core reflection ratchet "
            "already hard-zeros core. Tooling class shims listed under "
            "tooling_shim_sites (exempt from semantic hard-zero). Regenerate: "
            "uv run python scripts/inventory_module_getattr_lazy_exports.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": [
            "src/lawvm/core",
            "src/lawvm/substrate",
            "src/lawvm/tools",
        ],
        "banked_sites": banked,
        "site_notes": {k: notes[k] for k in banked if k in notes},
        "tooling_shim_sites": tooling,
        "tooling_notes": {k: tnotes[k] for k in tooling if k in tnotes},
        "kind_counts": dict(
            sorted(Counter(h.kind for h in semantic_hits(hits)).items())
        ),
    }


def evaluate_against_baseline(
    hits: list[GetAttrHit],
    residuals: list[GetAttrResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise ModuleGetAttrCurtainError(f"Hard-zero residuals: {detail}")

    hard = hard_zero_semantic_hits(hits)
    if hard:
        detail = "\n".join(f"  {h.site_key}" for h in hard)
        raise ModuleGetAttrCurtainError(
            "Hard-zero semantic class __getattr__/__getattribute__/__delattr__:\n"
            + detail
        )

    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise ModuleGetAttrCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_semantic_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        raise ModuleGetAttrCurtainError(
            "New unbanked semantic module __getattr__ sites:\n  "
            + "\n  ".join(new_sites)
        )

    tooling_raw = baseline.get("tooling_shim_sites", [])
    if not isinstance(tooling_raw, list):
        raise ModuleGetAttrCurtainError("baseline tooling_shim_sites must be a list")
    tooling_banked = {str(item) for item in tooling_raw}
    tooling_current = set(tooling_shim_site_keys(hits))
    new_tooling = sorted(tooling_current - tooling_banked)
    if new_tooling:
        raise ModuleGetAttrCurtainError(
            "New unbanked tooling __getattr__ shims (bank via --update-baseline):\n  "
            + "\n  ".join(new_tooling)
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
        site_notes = {
            "src/lawvm/substrate/__init__.py:502:module___getattr___def:<module>": (
                "Package lazy re-export map (_LAZY_EXPORTS) so import-light "
                "canonical_json stays free of Phase-3 cycles. Not a lazy "
                "semantic outcome API (PY-204). Prefer paying down by eager "
                "submodule imports when cycles allow."
            ),
        }
        tooling_notes = {
            "src/lawvm/tools/export_transition_graph.py:1938:class___getattr___def:_OracleReadMemoizingCorpus": (
                "Tooling memoizing corpus shim; outside semantic profile."
            ),
            "src/lawvm/tools/read_provision.py:221:class___getattr___def:_Shim": (
                "Tooling unread-attr default shim; outside semantic profile."
            ),
        }
        if hard_zero_semantic_hits(hits) or hard_zero_residuals(residuals):
            raise SystemExit(
                "Refusing to bank with hard-zero semantic hits/residuals present"
            )
        payload = baseline_payload(
            hits, site_notes=site_notes, tooling_notes=tooling_notes
        )
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        banked = payload["banked_sites"]
        tooling = payload["tooling_shim_sites"]
        assert isinstance(banked, list) and isinstance(tooling, list)
        print(
            f"wrote {baseline_path} "
            f"(banked={len(banked)}, tooling_shims={len(tooling)})"
        )
        return 0

    if args.check:
        baseline: dict[str, object]
        if baseline_path.exists():
            baseline = load_baseline(baseline_path)
        else:
            baseline = {
                "banked_sites": list[str](),
                "tooling_shim_sites": list[str](),
            }
        evaluate_against_baseline(hits, residuals, baseline)
        print(
            f"OK module_getattr_lazy_export "
            f"(semantic={len(semantic_hits(hits))}, "
            f"banked={len(bankable_semantic_site_keys(hits))}, "
            f"tooling_shims={len(tooling_shim_site_keys(hits))})"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "semantic_total": len(semantic_hits(hits)),
        "tooling_total": len(tooling_hits(hits)),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(f"semantic={payload['semantic_total']} tooling={payload['tooling_total']}")
        for kind, n in Counter(payload["kind_counts"]).most_common():
            print(f"  {n:5d}  {kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
