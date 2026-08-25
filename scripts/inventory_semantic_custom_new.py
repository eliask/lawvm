#!/usr/bin/env python3
"""Semantic-profile ``__new__`` census (custom-construction hard-zero detector).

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

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.semantic_custom_new_inventory"
SCHEMA_VERSION = 3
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
    # AST shape is part of every semantic identity. Exact duplicate
    # declarations retain the same key and are accounted for by multiplicity.
    structural_fingerprint: str = ""
    identity_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        owner = self.class_name or "<module>"
        fingerprint = self.identity_fingerprint or self.structural_fingerprint
        return f"{self.path}:{owner}:{self.kind}:ast={fingerprint}"


@dataclass(frozen=True, slots=True)
class CustomNewResidual:
    kind: str
    path: str
    detail: str


class SemanticCustomNewCurtainError(RuntimeError):
    """Raised when the semantic ``__new__`` curtain gate fails."""


def _stable_ast_fingerprint(node: ast.AST) -> str:
    """Hash declaration syntax without source locations."""

    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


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

    def visit_class(node: ast.ClassDef, class_owner: tuple[str, ...]) -> None:
        kind = _classify_class_new(node)
        owner = ".".join((*class_owner, node.name))
        for stmt in node.body:
            if (
                isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                and stmt.name == "__new__"
            ):
                hits.append(
                    CustomNewHit(
                        path=rel_path,
                        line=stmt.lineno,
                        kind=kind,
                        class_name=owner,
                        label=f"{owner}.__new__",
                        structural_fingerprint=_stable_ast_fingerprint(stmt),
                    )
                )
        visit_nested_classes(node.body, (*class_owner, node.name))

    def visit_nested_classes(body: list[ast.stmt], class_owner: tuple[str, ...]) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit_class(node, class_owner)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Classes nested in functions need the function names in
                # their qualified owner; otherwise same-named local classes
                # would collapse across distinct function scopes.
                visit_nested_classes(node.body, (*class_owner, node.name))
            else:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.stmt):
                        visit_nested_classes([child], class_owner)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "__new__":
            hits.append(
                CustomNewHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="module_level",
                    class_name=None,
                    label="__new__",
                    structural_fingerprint=_stable_ast_fingerprint(node),
                )
            )
    visit_nested_classes(tree.body, ())

    by_base: dict[tuple[str, str, str], list[int]] = {}
    for index, hit in enumerate(hits):
        by_base.setdefault((hit.path, hit.class_name or "<module>", hit.kind), []).append(index)
    for indexes in by_base.values():
        if len(indexes) <= 1:
            continue
        fingerprints = {hits[index].structural_fingerprint for index in indexes}
        if len(fingerprints) <= 1:
            continue
        for index in indexes:
            hit = hits[index]
            hits[index] = replace(
                hit, identity_fingerprint=hit.structural_fingerprint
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


def site_multiplicities(hits: list[CustomNewHit]) -> dict[str, int]:
    """Count exact duplicate declarations under stable site identities."""

    return dict(
        sorted(
            Counter(
                h.site_key for h in hits if h.kind in _BANKABLE_KINDS
            ).items()
        )
    )


def hard_zero_residuals(residuals: list[CustomNewResidual]) -> list[CustomNewResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    if payload.get("schema_id") != BASELINE_SCHEMA_ID:
        raise ValueError(
            f"baseline schema_id must be exactly {BASELINE_SCHEMA_ID!r}"
        )
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"baseline schema_version must be exactly {SCHEMA_VERSION}"
        )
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
            "(custom-construction curtain). Identity is relative path + "
            "qualified owner + kind + stable AST fingerprint for every hit; "
            "exact duplicate declarations are accounted "
            "for by multiplicity; source line is diagnostic-only. "
            "frozen_dataclass / plain_class / "
            "module_level __new__ are hard-zero (cannot qualify REPLACE_SAFE). "
            "Regenerate: uv run python scripts/inventory_semantic_custom_new.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "banked_sites": banked,
        "banked_site_multiplicities": {
            key: site_multiplicities(hits).get(key, 0) for key in sorted(banked)
        },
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
    banked_items = [str(item) for item in banked_raw]
    if len(set(banked_items)) != len(banked_items):
        raise SemanticCustomNewCurtainError(
            "baseline banked_sites contains duplicate identities; use "
            "banked_site_multiplicities for explicit duplicate accounting"
        )
    banked = set(banked_items)
    current = set(bankable_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        raise SemanticCustomNewCurtainError(
            "New unbanked metaclass __new__ sites:\n  " + "\n  ".join(new_sites)
        )
    expected_raw = baseline.get("banked_site_multiplicities")
    if expected_raw is None:
        expected = {key: 1 for key in banked}
    elif not isinstance(expected_raw, dict):
        raise SemanticCustomNewCurtainError(
            "baseline banked_site_multiplicities must be a dict"
        )
    else:
        expected = {}
        for raw_key, raw_count in expected_raw.items():
            key = str(raw_key)
            if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count <= 0:
                raise SemanticCustomNewCurtainError(
                    "baseline banked_site_multiplicities values must be positive integers"
                )
            expected[key] = raw_count
        if set(expected) != banked:
            raise SemanticCustomNewCurtainError(
                "baseline banked_site_multiplicities must exactly cover banked_sites"
            )
    current_multiplicities = site_multiplicities(hits)
    mismatched = [
        (key, expected[key], current_multiplicities.get(key, 0))
        for key in sorted(banked)
        if current_multiplicities.get(key, 0) != expected[key]
    ]
    if mismatched:
        detail = "\n".join(
            f"  {key}: expected {want}, observed {got}"
            for key, want, got in mismatched
        )
        raise SemanticCustomNewCurtainError(
            "Banked custom-__new__ identity multiplicity mismatch:\n" + detail
        )
    stale = sorted(banked - current)
    if stale:
        raise SemanticCustomNewCurtainError(
            "Baseline lists paid-down sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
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
            hit.site_key: (
                "Metaclass finality helper (subclass forbid). Not a frozen "
                "carrier; does not mint REPLACE_SAFE. I-05 adjacent."
            )
            for hit in hits
            if hit.kind == "metaclass"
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
