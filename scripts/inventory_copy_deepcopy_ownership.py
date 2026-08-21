#!/usr/bin/env python3
"""Ownership-shaped ``copy.copy`` / ``copy.deepcopy`` curtain (atlas C-09 / TASK-320).

Classifies ``copy`` / ``deepcopy`` calls under the semantic cone
(``src/lawvm/core`` + ``src/lawvm/substrate``):

  - **hook_internal** — body of ``__copy__`` / ``__deepcopy__`` (non-hit)
  - **adversarial_compare** / **adversarial_bound** — copy used only as an
    identity/equality probe; the copy is not returned or stored (non-hit for
    the ownership bank; PY-124 test doctrine)
  - **ownership_*** — result is returned, assigned and retained, passed into a
    call, or embedded in a literal (bankable shrink-only residual)

Day-one tip still has ownership-shaped sites (CTSF corpus-cache detach +
transition-account capture lanes). Prefer explicit field-by-field projection /
freeze at named owners; this curtain only banks and shrinks. Does **not**
touch FI apply, finland mass deepcopy, or ``dataclasses.replace`` (C-08).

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

SCHEMA_ID = "lawvm.copy_deepcopy_ownership_inventory"
BASELINE_SCHEMA_ID = "lawvm.copy_deepcopy_ownership_baseline"
SCHEMA_VERSION = 1
BASELINE_PATH = Path("tests/data/copy_deepcopy_ownership_baseline.json")

_HOOK_NAMES = frozenset({"__copy__", "__deepcopy__"})
_OWNERSHIP_KINDS = frozenset(
    {
        "ownership_return",
        "ownership_assign",
        "ownership_arg",
        "ownership_literal",
        "ownership_other",
    }
)
_OBSERVATION_KINDS = frozenset(
    {
        "adversarial_compare",
        "adversarial_bound",
        "hook_internal",
    }
)
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class CopyOwnershipHit:
    path: str
    line: int
    kind: str
    api: str  # deepcopy | copy.copy
    detail: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.api}"


@dataclass(frozen=True, slots=True)
class CopyOwnershipResidual:
    kind: str
    path: str
    detail: str


class CopyOwnershipCurtainError(RuntimeError):
    """Raised when the ownership-shaped copy/deepcopy curtain gate fails."""


def _call_api(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "deepcopy":
        return "deepcopy"
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id == "copy" and func.attr in {"deepcopy", "copy"}:
            return f"copy.{func.attr}"
    return None


def _build_parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _ancestor_function(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
        cur = parents.get(cur)
    return None


def _inside_copy_hook(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    fn = _ancestor_function(node, parents)
    return fn is not None and fn.name in _HOOK_NAMES


def _assign_target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for elt in target.elts:
            names.extend(_assign_target_names(elt))
        return names
    return []


def _is_under_compare(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, ast.Compare):
            return True
        if isinstance(cur, (ast.stmt, ast.mod)):
            return False
        cur = parents.get(cur)
    return False


def _retaining_use(
    name: str,
    *,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    parents: dict[ast.AST, ast.AST],
    assign_call: ast.Call,
) -> bool:
    """True when ``name`` escapes beyond an adversarial probe after the assign."""
    for node in ast.walk(func):
        if not isinstance(node, ast.Name) or node.id != name:
            continue
        if not isinstance(node.ctx, ast.Load):
            continue
        parent = parents.get(node)
        if parent is None:
            continue
        # Skip the deepcopy call's own subtree name loads (rare).
        cur: ast.AST | None = node
        under_assign_call = False
        while cur is not None:
            if cur is assign_call:
                under_assign_call = True
                break
            if isinstance(cur, (ast.stmt, ast.mod)):
                break
            cur = parents.get(cur)
        if under_assign_call:
            continue
        if _is_under_compare(node, parents):
            continue
        # Attribute receiver for a pure probe method call is non-retaining when
        # the Call itself is only under Compare or a local assign of a scalar.
        if isinstance(parent, ast.Attribute):
            grand = parents.get(parent)
            if isinstance(grand, ast.Call) and grand.func is parent:
                # owned.recompute_leaf_hash() — retaining only if that call's
                # result (or owned itself) is retained; the receiver use alone
                # does not store ownership.
                if _is_under_compare(grand, parents):
                    continue
                gparent = parents.get(grand)
                if isinstance(gparent, (ast.Assign, ast.AnnAssign, ast.Expr)):
                    # local probe binding / discarded call — not retention of
                    # the deepcopy result itself
                    continue
            continue
        # Any other Load is treated as retention (return, call arg, append, …).
        return True
    return False


def _classify_call(
    call: ast.Call,
    *,
    api: str,
    parents: dict[ast.AST, ast.AST],
) -> tuple[str, str]:
    if _inside_copy_hook(call, parents):
        return "hook_internal", "inside __copy__/__deepcopy__"

    parent = parents.get(call)
    if parent is None:
        return "ownership_other", "no parent"

    if isinstance(parent, ast.Compare) or _is_under_compare(call, parents):
        # Direct probe: deepcopy(x) == x / is not x
        if isinstance(parent, ast.Compare) or isinstance(
            parents.get(parent), ast.Compare
        ):
            return "adversarial_compare", "compare probe without retention"
        # Fall through if compare ancestor is distant — still adversarial when
        # the call itself feeds only a compare.
        return "adversarial_compare", "compare probe without retention"

    if isinstance(parent, ast.Return):
        return "ownership_return", "returned copy"

    if isinstance(parent, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
        return "ownership_literal", "embedded in literal"

    if isinstance(parent, ast.keyword) or (
        isinstance(parent, ast.Call) and call in parent.args
    ):
        return "ownership_arg", "passed into call"

    if isinstance(parent, (ast.Assign, ast.AnnAssign)):
        targets: list[ast.AST]
        if isinstance(parent, ast.Assign):
            targets = list(parent.targets)
        else:
            targets = [parent.target] if parent.target is not None else []
        names: list[str] = []
        for target in targets:
            names.extend(_assign_target_names(target))
        func = _ancestor_function(call, parents)
        if func is None or not names:
            return "ownership_assign", "assigned copy"
        if any(
            _retaining_use(name, func=func, parents=parents, assign_call=call)
            for name in names
        ):
            return "ownership_assign", f"assigned+retained ({', '.join(names)})"
        return "adversarial_bound", f"assigned probe only ({', '.join(names)})"

    if isinstance(parent, ast.Expr):
        # Bare deepcopy(x) discarded — treat as other ownership noise.
        return "ownership_other", "expression-statement copy"

    return "ownership_other", type(parent).__name__


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[CopyOwnershipHit], CopyOwnershipResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], CopyOwnershipResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    parents = _build_parents(tree)
    hits: list[CopyOwnershipHit] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        api = _call_api(node)
        if api is None:
            continue
        kind, detail = _classify_call(node, api=api, parents=parents)
        hits.append(
            CopyOwnershipHit(
                path=rel_path,
                line=node.lineno,
                kind=kind,
                api=api,
                detail=detail,
            )
        )
    return hits, None


def _scan_file(
    path: Path, *, repo_root: Path
) -> tuple[list[CopyOwnershipHit], CopyOwnershipResidual | None]:
    rel = str(path.relative_to(repo_root)).replace("\\", "/")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], CopyOwnershipResidual(
            kind="parse_failure", path=rel, detail=str(exc)
        )
    return scan_source(rel_path=rel, text=text)


def _iter_py_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    out: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        out.append(path)
    return out


def scan_tree(
    *,
    repo_root: Path = _REPO_ROOT,
    semantic_roots: tuple[Path, ...] = _SEMANTIC_ROOTS,
) -> tuple[list[CopyOwnershipHit], list[CopyOwnershipResidual]]:
    hits: list[CopyOwnershipHit] = []
    residuals: list[CopyOwnershipResidual] = []
    for root in semantic_roots:
        for path in _iter_py_files(root):
            file_hits, residual = _scan_file(path, repo_root=repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def ownership_hits(hits: list[CopyOwnershipHit]) -> list[CopyOwnershipHit]:
    return [h for h in hits if h.kind in _OWNERSHIP_KINDS]


def observation_hits(hits: list[CopyOwnershipHit]) -> list[CopyOwnershipHit]:
    return [h for h in hits if h.kind in _OBSERVATION_KINDS]


def bankable_site_keys(hits: list[CopyOwnershipHit]) -> list[str]:
    return sorted({h.site_key for h in ownership_hits(hits)})


def hard_zero_residuals(
    residuals: list[CopyOwnershipResidual],
) -> list[CopyOwnershipResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def default_site_note(hit: CopyOwnershipHit) -> str:
    return (
        f"ownership-shaped {hit.api} ({hit.kind}): {hit.detail}; "
        "rewrite to explicit projection/freeze before deleting bank entry"
    )


def baseline_payload(
    hits: list[CopyOwnershipHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    banked = bankable_site_keys(hits)
    notes = site_notes or {}
    hit_by_key = {h.site_key: h for h in ownership_hits(hits)}
    resolved_notes = {
        key: notes.get(key) or default_site_note(hit_by_key[key])
        for key in banked
        if key in hit_by_key
    }
    return {
        "_doc": (
            "C-09 / TASK-320: shrink-only bank of ownership-shaped "
            "copy.copy / copy.deepcopy sites in semantic cone "
            "(core+substrate). Hook bodies and adversarial "
            "deepcopy-as-identity probes are non-hits. New ownership "
            "sites fail; paid-down sites must shrink this baseline. "
            "Prefer hard-zero once named owners project/freeze. "
            "Regenerate: uv run python "
            "scripts/inventory_copy_deepcopy_ownership.py --update-baseline. "
            "Does not authorize replay; does not reopen C-08 replace."
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "banked_sites": banked,
        "site_notes": {k: resolved_notes[k] for k in sorted(resolved_notes)},
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "ownership_count": len(banked),
        "observation_count": len(observation_hits(hits)),
    }


def evaluate_against_baseline(
    hits: list[CopyOwnershipHit],
    residuals: list[CopyOwnershipResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise CopyOwnershipCurtainError(f"Hard-zero residuals: {detail}")

    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise CopyOwnershipCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        raise CopyOwnershipCurtainError(
            "New unbanked ownership-shaped copy/deepcopy sites "
            "(project/freeze or bank with a named owner note):\n  "
            + "\n  ".join(new_sites)
        )
    stale = sorted(banked - current)
    if stale:
        raise CopyOwnershipCurtainError(
            "Baseline lists paid-down ownership sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )
    notes_raw = baseline.get("site_notes", {})
    if not isinstance(notes_raw, dict):
        raise CopyOwnershipCurtainError("baseline site_notes must be a dict")
    notes = {str(k): str(v) for k, v in notes_raw.items()}
    missing = sorted(key for key in banked if not notes.get(key, "").strip())
    if missing:
        raise CopyOwnershipCurtainError(
            "Banked sites missing site_notes:\n  " + "\n  ".join(missing)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    args = parser.parse_args(argv)

    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    owned = ownership_hits(hits)
    observed = observation_hits(hits)

    existing_notes: dict[str, str] = {}
    if args.baseline.exists():
        existing = load_baseline(args.baseline)
        notes_raw = existing.get("site_notes", {})
        if isinstance(notes_raw, dict):
            current_keys = set(bankable_site_keys(hits))
            existing_notes = {
                str(k): str(v)
                for k, v in notes_raw.items()
                if str(k) in current_keys
            }

    if args.update_baseline:
        # Preserve hand-written notes for known tip witnesses.
        tip_notes = {
            "src/lawvm/core/ctsf_corpus_cache.py:61:ownership_return:copy.deepcopy": (
                "boundary memo detach: CTSF default-corpus scorer returns "
                "deepcopy of shared _CACHE so callers cannot poison the memo; "
                "owner=lawvm.core.ctsf_corpus_cache; prefer owned freeze/"
                "projection of the tiny count dict when rewriting"
            ),
            "src/lawvm/core/promotion_chain_carriers/transition_account_validation.py:2570:ownership_assign:deepcopy": (
                "capture lane: deepcopy(record) for leaf-hash adversarial "
                "check AND retained owned MutationBoundaryProofAccountRecord; "
                "PY-124 anti-pattern for the retain half — rewrite to explicit "
                "projection/freeze"
            ),
            "src/lawvm/core/promotion_chain_carriers/transition_account_validation.py:2684:ownership_assign:deepcopy": (
                "capture lane: deepcopy AuthorizedNoOpDisposition for leaf "
                "probe + retained owned record; rewrite to explicit projection"
            ),
            "src/lawvm/core/promotion_chain_carriers/transition_account_validation.py:2787:ownership_assign:deepcopy": (
                "capture lane: deepcopy OccupancyProofRecord for leaf probe + "
                "retained owned_record; rewrite to explicit projection"
            ),
            "src/lawvm/core/promotion_chain_carriers/transition_account_validation.py:3052:ownership_assign:deepcopy": (
                "capture lane: deepcopy frame.operation retained for closed "
                "projection hash; rewrite to explicit operation projection"
            ),
        }
        notes = dict(existing_notes)
        notes.update({k: v for k, v in tip_notes.items() if k in set(bankable_site_keys(hits))})
        payload = baseline_payload(hits, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"Wrote {payload['ownership_count']} banked ownership sites "
            f"({payload['observation_count']} observation; {len(hits)} total) "
            f"to {args.baseline}"
        )
        return 0

    if args.check:
        if not args.baseline.exists():
            print(f"FAIL missing baseline {args.baseline}", file=sys.stderr)
            return 1
        try:
            evaluate_against_baseline(hits, residuals, load_baseline(args.baseline))
        except CopyOwnershipCurtainError as exc:
            print(f"FAIL copy_deepcopy_ownership\n{exc}", file=sys.stderr)
            return 1
        print(
            f"OK copy_deepcopy_ownership ownership={len(owned)} "
            f"observation={len(observed)} banked={len(bankable_site_keys(hits))}"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "ownership_count": len(owned),
        "observation_count": len(observed),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "bankable_sites": bankable_site_keys(hits),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(
            f"copy_deepcopy_ownership: ownership={len(owned)} "
            f"observation={len(observed)} total={len(hits)}"
        )
        for h in owned:
            print(f"  OWNER {h.site_key}  {h.detail}")
        for h in observed:
            print(f"  OBS   {h.site_key}  {h.detail}")
        for r in residuals:
            print(f"  RES   {r.kind} {r.path}: {r.detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
