#!/usr/bin/env python3
"""Class-pattern profile curtain (PY-142 / class-pattern hard-zero detector).

Hard-zero in semantic-profile core+substrate:

- positional class patterns
- mapping / sequence patterns
- class-pattern keyword binds whose names are ``@property`` on the matched
  class (descriptor-inertness boundary — property access is method invocation, not inert
  field access)
- ``match`` statements that use any class pattern and terminate with a bare
  wildcard without ``assert_never`` (closed-union class-pattern exhaustiveness)

Evidence only — does not authorize replay.
"""

import argparse
import ast
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

if __package__:
    from scripts.inventory_descriptor_property_inertness import (  # noqa: E402
        scan_tree as scan_properties,
    )
else:  # Direct ``python scripts/...`` execution keeps the sibling import local.
    from inventory_descriptor_property_inertness import (  # noqa: E402
        scan_tree as scan_properties,
    )

SCHEMA_ID = "lawvm.class_pattern_profile"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/class_pattern_profile_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

HARD_ZERO_KINDS = frozenset(
    {
        "positional_class_pattern",
        "mapping_pattern",
        "sequence_pattern",
        "property_class_pattern_bind",
        "class_pattern_bare_wildcard",
        "parse_failure",
    }
)


@dataclass(frozen=True, slots=True)
class ClassPatternHit:
    path: str
    line: int
    kind: str
    label: str
    detail: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.label}"


@dataclass(frozen=True, slots=True)
class ClassPatternResidual:
    kind: str
    path: str
    detail: str


class ClassPatternProfileError(RuntimeError):
    """Raised when the class-pattern profile gate fails."""


def _unparse(node: ast.AST) -> str:
    return ast.unparse(node)


def _is_wildcard(node: ast.pattern | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.MatchAs) and node.pattern is None:
        return True
    if isinstance(node, ast.MatchOr):
        return all(_is_wildcard(p) for p in node.patterns)
    return False


def _body_has_assert_never(body: list[ast.stmt]) -> bool:
    for stmt in body:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "assert_never":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "assert_never":
                return True
    return False


def _class_name(cls: ast.expr) -> str | None:
    if isinstance(cls, ast.Name):
        return cls.id
    if isinstance(cls, ast.Attribute):
        return cls.attr
    return None


def build_property_index(repo_root: Path) -> dict[str, set[str]]:
    """Map simple class name → property names on frozen dataclass carriers."""
    records, _cached, _desc, _joins, _residuals = scan_properties(
        repo_root=repo_root
    )
    index: dict[str, set[str]] = defaultdict(set)
    for record in records:
        if record.frozen_dataclass and not record.is_protocol:
            index[record.class_name].add(record.prop_name)
    return dict(index)


def scan_source(
    *,
    rel_path: str,
    text: str,
    property_index: dict[str, set[str]],
) -> tuple[list[ClassPatternHit], ClassPatternResidual | None]:
    hits: list[ClassPatternHit] = []
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], ClassPatternResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Match):
            continue
        has_class_pattern = False
        bare_wildcard_without_assert_never = False
        for case in node.cases:
            pattern = case.pattern
            # unwrap MatchAs around class patterns
            inner = pattern
            if isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
                inner = pattern.pattern

            if isinstance(inner, ast.MatchClass):
                has_class_pattern = True
                cls_name = _class_name(inner.cls) or _unparse(inner.cls)
                if inner.patterns:
                    hits.append(
                        ClassPatternHit(
                            path=rel_path,
                            line=inner.lineno,
                            kind="positional_class_pattern",
                            label=cls_name,
                            detail=f"positional={len(inner.patterns)}",
                        )
                    )
                props = property_index.get(cls_name, set())
                for attr_name in inner.kwd_attrs:
                    if attr_name in props:
                        hits.append(
                            ClassPatternHit(
                                path=rel_path,
                                line=inner.lineno,
                                kind="property_class_pattern_bind",
                                label=f"{cls_name}.{attr_name}",
                                detail="keyword bind matches @property",
                            )
                        )

            if isinstance(inner, ast.MatchMapping):
                hits.append(
                    ClassPatternHit(
                        path=rel_path,
                        line=getattr(inner, "lineno", node.lineno),
                        kind="mapping_pattern",
                        label=_unparse(node.subject),
                        detail=f"keys={len(inner.keys)}",
                    )
                )
            if isinstance(inner, ast.MatchSequence):
                hits.append(
                    ClassPatternHit(
                        path=rel_path,
                        line=getattr(inner, "lineno", node.lineno),
                        kind="sequence_pattern",
                        label=_unparse(node.subject),
                        detail=f"len={len(inner.patterns)}",
                    )
                )

            if _is_wildcard(pattern) and not _body_has_assert_never(case.body):
                bare_wildcard_without_assert_never = True

        if has_class_pattern and bare_wildcard_without_assert_never:
            hits.append(
                ClassPatternHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="class_pattern_bare_wildcard",
                    label=_unparse(node.subject),
                    detail="class-pattern match uses bare wildcard without assert_never",
                )
            )

    return hits, None


def scan_tree(repo_root: Path) -> tuple[list[ClassPatternHit], list[ClassPatternResidual]]:
    property_index = build_property_index(repo_root)
    hits: list[ClassPatternHit] = []
    residuals: list[ClassPatternResidual] = []
    for root in SCAN_ROOTS:
        abs_root = repo_root / root
        if not abs_root.exists():
            continue
        for path in sorted(abs_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            text = path.read_text(encoding="utf-8")
            file_hits, residual = scan_source(
                rel_path=rel, text=text, property_index=property_index
            )
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def bankable_site_keys(hits: list[ClassPatternHit]) -> list[str]:
    # All current kinds are hard-zero; bank remains for future soft kinds.
    return sorted(h.site_key for h in hits if h.kind not in HARD_ZERO_KINDS)


def hard_zero_hits(hits: list[ClassPatternHit]) -> list[ClassPatternHit]:
    return [h for h in hits if h.kind in HARD_ZERO_KINDS]


def hard_zero_residuals(
    residuals: list[ClassPatternResidual],
) -> list[ClassPatternResidual]:
    return [r for r in residuals if r.kind in HARD_ZERO_KINDS]


def baseline_payload(hits: list[ClassPatternHit]) -> dict[str, object]:
    return {
        "_doc": (
            "Class-pattern profile curtain (class-pattern curtain). Hard-zero kinds are never "
            "banked; banked_sites is reserved for future shrink-only debt and must "
            "stay empty while production waist has no class/mapping/sequence "
            "patterns. Regenerate: uv run python "
            "scripts/inventory_class_pattern_profile.py --update-baseline"
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": bankable_site_keys(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
    }


def load_baseline(path: Path) -> dict[str, object]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: baseline root must be an object")
    if raw.get("schema_id") != SCHEMA_ID:
        raise ValueError(f"{path}: expected schema_id={SCHEMA_ID!r}")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: expected schema_version={SCHEMA_VERSION}")
    return raw


def evaluate_against_baseline(
    hits: list[ClassPatternHit],
    residuals: list[ClassPatternResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise ClassPatternProfileError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_h = hard_zero_hits(hits)
    if hard_h:
        raise ClassPatternProfileError(
            "Hard-zero class-pattern profile hits:\n"
            + "\n".join(f"  {h.site_key} ({h.detail})" for h in hard_h)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise ClassPatternProfileError("baseline banked_sites must be a list")
    banked = {str(x) for x in banked_raw}
    current = set(bankable_site_keys(hits))
    new = sorted(current - banked)
    if new:
        raise ClassPatternProfileError(
            "New unbanked class-pattern sites:\n  " + "\n  ".join(new)
        )
    stale = sorted(banked - current)
    if stale:
        raise ClassPatternProfileError(
            "Baseline lists paid-down sites — shrink it:\n  " + "\n  ".join(stale)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument(
        "--baseline", type=Path, default=_REPO_ROOT / BASELINE_PATH
    )
    args = parser.parse_args(argv)
    hits, residuals = scan_tree(_REPO_ROOT)
    if args.update_baseline:
        payload = baseline_payload(hits)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        banked_sites = payload['banked_sites']
        if not isinstance(banked_sites, list):
            raise TypeError('baseline payload banked_sites must be a list')
        print(f"Wrote baseline ({len(banked_sites)} banked) to {args.baseline}")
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
    print(f"hits={len(hits)} residuals={len(residuals)}")
    for kind, n in Counter(h.kind for h in hits).most_common():
        print(f"  {n:5d}  {kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
