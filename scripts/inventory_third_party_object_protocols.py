#!/usr/bin/env python3
"""Third-party object-protocol inventory (PY-703 / PY-711).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for semantic leakage of
lxml / pyarrow / OR-Tools objects across waists:

- library imports (``lxml``, ``pyarrow``, ``ortools``);
- annotations / dataclass fields that name ``etree._Element`` (or Arrow /
  OR-Tools types).

Named XML/projection boundary modules may bank lxml import + Element surface
shrink-only. Arrow and OR-Tools are hard-zero in the day-one cone (they live in
tools/export today). New lxml outside the allowlist is hard-zero.

Does not ban legitimate boundary use; does not authorize replay; does not claim
frontend containment (out of day-one scope).
"""

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.third_party_object_protocols"
# Version 3 makes the stable structural fingerprint part of every identity and
# records exact-duplicate multiplicity in the baseline.
SCHEMA_VERSION = 3

BASELINE_PATH = Path("tests/data/third_party_object_protocols_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

# Exact relative paths that may host lxml as a named boundary/projection owner.
# Keep small; expanding this set is a review event (PY-711 / PY-703).
LXML_BOUNDARY_MODULES = frozenset(
    {
        "src/lawvm/core/xml_parse.py",
        "src/lawvm/core/akn_projection.py",
    }
)

_THIRD_PARTY_TOPS = frozenset({"lxml", "pyarrow", "ortools"})

# Bankable only inside LXML_BOUNDARY_MODULES.
BANKABLE_KINDS = frozenset(
    {
        "tp_lxml_import",
        "tp_lxml_element_annotation",
    }
)

# Never banked — gate fails immediately.
_HARD_ZERO_HIT_KINDS = frozenset(
    {
        "tp_lxml_import_outside_boundary",
        "tp_lxml_element_annotation_outside_boundary",
        "tp_pyarrow_import",
        "tp_pyarrow_annotation",
        "tp_ortools_import",
        "tp_ortools_annotation",
    }
)

KNOWN_KINDS = BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})


@dataclass(frozen=True, slots=True)
class ThirdPartyHit:
    path: str
    module: str
    line: int
    kind: str
    label: str
    snippet: str = ""
    # Qualified lexical owner and the stable identity fingerprint make the
    # identity independent of source line.  Imports use an explicit alias role
    # in ``label``; annotations use field/argument/return roles.
    owner: str = "<module>"
    # AST shape is part of every semantic identity; exact duplicate hits share
    # the key and are counted in the baseline multiplicity ledger.
    structural_fingerprint: str = ""
    identity_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        key = f"{self.path}:{self.owner}:{self.kind}:{self.label}"
        fingerprint = self.structural_fingerprint or self.identity_fingerprint
        return f"{key}:ast={fingerprint}"


@dataclass(frozen=True, slots=True)
class ThirdPartyResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class ThirdPartyProtocolCurtainError(RuntimeError):
    """Raised when the third-party protocol curtain gate fails."""


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()[:240]
    return ""


def _stable_ast_fingerprint(node: ast.AST) -> str:
    """Hash syntax shape without source locations or traversal order."""

    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _ann_text(node: ast.expr) -> str:
    return ast.unparse(node)


def _classify_annotation(ann: str) -> str | None:
    """Return a library tag for a third-party annotation surface, or None."""
    if not ann:
        return None
    # Prefer exact Element forms over bare "Element" (too many false positives).
    if (
        "etree._Element" in ann
        or "etree.Element" in ann
        or ann.endswith("._Element")
        or "lxml.etree._Element" in ann
    ):
        return "lxml"
    if any(
        token in ann
        for token in (
            "pyarrow",
            "pa.Table",
            "pa.Array",
            "pa.Schema",
            "pa.RecordBatch",
            "pa.Timestamp",
        )
    ):
        return "pyarrow"
    if any(
        token in ann
        for token in (
            "ortools",
            "cp_model.CpModel",
            "cp_model.CpSolver",
            "cp_model.IntVar",
            "CpModel",
            "CpSolver",
            "CpSolverSolutionCallback",
        )
    ):
        return "ortools"
    return None


def _import_top(module: str | None, names: list[str] | None = None) -> str | None:
    candidates: list[str] = []
    if module:
        candidates.append(module.split(".", 1)[0])
    if names:
        candidates.extend(n.split(".", 1)[0] for n in names)
    for top in candidates:
        if top in _THIRD_PARTY_TOPS:
            return top
    return None


def _annotation_kind(lib: str, *, in_boundary: bool) -> str:
    if lib == "lxml":
        return (
            "tp_lxml_element_annotation"
            if in_boundary
            else "tp_lxml_element_annotation_outside_boundary"
        )
    if lib == "pyarrow":
        return "tp_pyarrow_annotation"
    return "tp_ortools_annotation"


def _import_kind(lib: str, *, in_boundary: bool) -> str:
    if lib == "lxml":
        return "tp_lxml_import" if in_boundary else "tp_lxml_import_outside_boundary"
    if lib == "pyarrow":
        return "tp_pyarrow_import"
    return "tp_ortools_import"


def scan_source(
    *, rel_path: str, module: str, text: str
) -> tuple[list[ThirdPartyHit], ThirdPartyResidual | None]:
    hits: list[ThirdPartyHit] = []
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], ThirdPartyResidual(
            kind="parse_failure",
            module=module,
            detail=str(exc)[:240],
            path=rel_path,
        )

    in_boundary = rel_path in LXML_BOUNDARY_MODULES

    scope: list[str] = []

    def record(kind: str, label: str, node: ast.AST, *, owner: str) -> None:
        lineno = getattr(node, "lineno", 0)
        hits.append(
            ThirdPartyHit(
                path=rel_path,
                module=module,
                line=lineno,
                kind=kind,
                label=label,
                snippet=_snippet(source_lines, lineno),
                owner=owner,
                structural_fingerprint=_stable_ast_fingerprint(node),
            )
        )

    class Visitor(ast.NodeVisitor):
        def _owner(self) -> str:
            return ".".join(scope) if scope else "<module>"

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            scope.append(node.name)
            self.generic_visit(node)
            scope.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visit_function(node)

        def _visit_function(
            self, node: ast.FunctionDef | ast.AsyncFunctionDef
        ) -> None:
            scope.append(node.name)
            if node.returns is not None:
                self._annotation(node.returns, f"return:{node.name}", node)
            self.generic_visit(node)
            scope.pop()

        def visit_Import(self, node: ast.Import) -> None:
            for alias in node.names:
                top = _import_top(alias.name)
                if top is None:
                    continue
                bound = alias.asname or alias.name.split(".", 1)[0]
                record(
                    _import_kind(top, in_boundary=in_boundary),
                    f"import:{alias.name}:as={bound}",
                    node,
                    owner=self._owner(),
                )

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            top = _import_top(node.module, names=[a.name for a in node.names])
            if top is None:
                return
            mod = node.module or ""
            for alias in node.names:
                bound = alias.asname or alias.name
                record(
                    _import_kind(top, in_boundary=in_boundary),
                    f"from:{mod}:{alias.name}:as={bound}",
                    node,
                    owner=self._owner(),
                )

        def _annotation(
            self,
            ann: ast.expr,
            label: str,
            node: ast.AST,
        ) -> None:
            text_ann = _ann_text(ann)
            lib = _classify_annotation(text_ann)
            if lib is not None:
                record(
                    _annotation_kind(lib, in_boundary=in_boundary),
                    label,
                    node,
                    owner=self._owner(),
                )

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            if isinstance(node.target, ast.Name):
                label = f"field:{node.target.id}"
            elif isinstance(node.target, ast.Attribute):
                label = f"field:{node.target.attr}"
            else:
                label = "field:annassign"
            self._annotation(node.annotation, label, node)
            self.generic_visit(node)

        def visit_arg(self, node: ast.arg) -> None:
            if node.annotation is not None:
                self._annotation(node.annotation, f"arg:{node.arg}", node)
            self.generic_visit(node)

    visitor = Visitor()
    visitor.visit(tree)

    # Exact duplicates share the structural identity and are accounted for by
    # ``site_multiplicities``; every hit already carries its structural
    # fingerprint.

    unknown = [h for h in hits if h.kind not in KNOWN_KINDS]
    if unknown:
        return hits, ThirdPartyResidual(
            kind="unknown_kind",
            module=module,
            detail=unknown[0].site_key,
            path=rel_path,
        )
    return hits, None


def scan_tree(repo_root: Path) -> tuple[list[ThirdPartyHit], list[ThirdPartyResidual]]:
    hits: list[ThirdPartyHit] = []
    residuals: list[ThirdPartyResidual] = []
    src_root = repo_root / "src"
    for root in SCAN_ROOTS:
        abs_root = repo_root / root
        if not abs_root.exists():
            continue
        for path in sorted(abs_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            module = _path_to_module(path, src_root)
            text = path.read_text(encoding="utf-8")
            file_hits, residual = scan_source(rel_path=rel, module=module, text=text)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def bankable_hits(hits: list[ThirdPartyHit]) -> list[ThirdPartyHit]:
    return [h for h in hits if h.kind in BANKABLE_KINDS]


def bankable_site_keys(hits: list[ThirdPartyHit]) -> list[str]:
    return sorted(h.site_key for h in bankable_hits(hits))


def site_multiplicities(hits: list[ThirdPartyHit]) -> dict[str, int]:
    """Count exact duplicate hits under their stable site identity."""

    return dict(sorted(Counter(hit.site_key for hit in bankable_hits(hits)).items()))


def hard_zero_hits(hits: list[ThirdPartyHit]) -> list[ThirdPartyHit]:
    return [h for h in hits if h.kind in _HARD_ZERO_HIT_KINDS]


def hard_zero_residuals(
    residuals: list[ThirdPartyResidual],
) -> list[ThirdPartyResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def baseline_payload(
    hits: list[ThirdPartyHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "_doc": (
            "Shrink-only banked lxml boundary sites in semantic-profile "
            "core+substrate (PY-703 / PY-711 / third-party-object boundary curtain). "
            "Identity is relative path + qualified lexical owner + kind + stable "
            "import-alias or annotation-role label + structural fingerprint for "
            "every hit; exact duplicate declarations are accounted for "
            "by multiplicity; source line and annotation spelling are diagnostic "
            "evidence only. "
            "Allowlisted modules: "
            "xml_parse.py (corpus XML ingress) and akn_projection.py (AKN wire "
            "projection egress). Hard-zero: lxml outside allowlist; pyarrow / "
            "ortools anywhere in the cone; parse_failure / unknown_kind. "
            "Regenerate with `uv run python "
            "scripts/inventory_third_party_object_protocols.py --update-baseline` "
            "after paying down sites. Does not authorize replay or claim frontend "
            "third-party containment."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "lxml_boundary_modules": sorted(LXML_BOUNDARY_MODULES),
        "banked_sites": sorted(set(bankable_site_keys(hits))),
        "banked_site_multiplicities": {
            key: site_multiplicities(hits).get(key, 0)
            for key in sorted(set(bankable_site_keys(hits)))
        },
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "site_notes": site_notes or {},
    }


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ThirdPartyProtocolCurtainError("baseline must be a JSON object")
    if payload.get("schema_id") != SCHEMA_ID:
        raise ThirdPartyProtocolCurtainError(
            f"baseline schema_id must be exactly {SCHEMA_ID!r}"
        )
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ThirdPartyProtocolCurtainError(
            f"baseline schema_version must be exactly {SCHEMA_VERSION}"
        )
    return payload


def evaluate_against_baseline(
    hits: list[ThirdPartyHit],
    residuals: list[ThirdPartyResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise ThirdPartyProtocolCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_h = hard_zero_hits(hits)
    if hard_h:
        raise ThirdPartyProtocolCurtainError(
            "Hard-zero third-party protocol sites:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_h)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise ThirdPartyProtocolCurtainError("baseline banked_sites must be a list")
    banked_items = [str(item) for item in banked_raw]
    if len(set(banked_items)) != len(banked_items):
        raise ThirdPartyProtocolCurtainError(
            "baseline banked_sites contains duplicate identities; use "
            "banked_site_multiplicities for explicit occurrence accounting"
        )
    banked = set(banked_items)
    current = set(bankable_site_keys(hits))
    new = sorted(current - banked)
    if new:
        raise ThirdPartyProtocolCurtainError(
            "New unbanked third-party protocol sites:\n  " + "\n  ".join(new)
        )
    expected_raw = baseline.get("banked_site_multiplicities")
    if expected_raw is None:
        expected = {key: 1 for key in banked}
    elif not isinstance(expected_raw, dict):
        raise ThirdPartyProtocolCurtainError(
            "baseline banked_site_multiplicities must be a dict"
        )
    else:
        expected = {}
        for raw_key, raw_count in expected_raw.items():
            key = str(raw_key)
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                raise ThirdPartyProtocolCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            if raw_count <= 0:
                raise ThirdPartyProtocolCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            expected[key] = raw_count
        if set(expected) != banked:
            missing = sorted(banked - set(expected))
            extra = sorted(set(expected) - banked)
            raise ThirdPartyProtocolCurtainError(
                "baseline banked_site_multiplicities must exactly cover "
                f"banked_sites (missing={missing}, extra={extra})"
            )
    current_multiplicities = site_multiplicities(hits)
    mismatched = [
        (key, expected[key], current_multiplicities.get(key, 0))
        for key in sorted(banked)
        if current_multiplicities.get(key, 0) != expected[key]
    ]
    if mismatched:
        detail = "\n".join(
            f"  {key}: expected {expected_count}, observed {observed_count}"
            for key, expected_count, observed_count in mismatched
        )
        raise ThirdPartyProtocolCurtainError(
            "Banked third-party identity multiplicity mismatch:\n" + detail
        )
    stale = sorted(banked - current)
    if stale:
        raise ThirdPartyProtocolCurtainError(
            "Baseline lists paid-down sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )


def _default_site_notes(hits: list[ThirdPartyHit]) -> dict[str, str]:
    notes: dict[str, str] = {}
    for h in bankable_hits(hits):
        if h.path.endswith("xml_parse.py"):
            notes[h.site_key] = (
                "Named corpus-XML ingress (PY-703): lxml stays inside the "
                "hardened parse boundary; RecoveredCorpusMarkup carries a "
                "boundary Element, not legal identity."
            )
        elif h.path.endswith("akn_projection.py"):
            notes[h.site_key] = (
                "Named AKN projection egress (PY-714): Element is wire output "
                "built from owned IR; projection must not re-enter as semantic "
                "authority."
            )
        else:
            notes[h.site_key] = "Banked lxml boundary site (PY-703 / PY-711)."
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    args = parser.parse_args(argv)
    hits, residuals = scan_tree(_REPO_ROOT)
    notes = _default_site_notes(hits)
    if args.update_baseline:
        payload = baseline_payload(hits, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {len(bankable_site_keys(hits))} banked sites to {args.baseline}")
        return 0
    if args.gate:
        baseline = load_baseline(args.baseline)
        evaluate_against_baseline(hits, residuals, baseline)
        print(
            f"third_party_object_protocols gate clear "
            f"(banked={len(bankable_site_keys(hits))} hits={len(hits)})"
        )
        return 0
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "bankable_site_keys": bankable_site_keys(hits),
        "hard_zero_hits": [h.site_key for h in hard_zero_hits(hits)],
        "residuals": [
            {
                "kind": r.kind,
                "module": r.module,
                "detail": r.detail,
                "path": r.path,
            }
            for r in residuals
        ],
        "lxml_boundary_modules": sorted(LXML_BOUNDARY_MODULES),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(
            f"hits={payload['hit_count']} "
            f"bankable={len(payload['bankable_site_keys'])} "
            f"hard_zero={len(payload['hard_zero_hits'])} "
            f"kinds={payload['kind_counts']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
