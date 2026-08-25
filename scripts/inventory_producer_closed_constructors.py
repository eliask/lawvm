#!/usr/bin/env python3
"""AST census for producer-closed constructor ownership (§6.4 starter).

Hard-zero unauthorized *production* construction of registered carriers.
Tests may construct fixtures only under exact ``test_fixture_exceptions``.

Evidence only. Does not authorize replay or prove totality of producer
legitimacy (no signature/store-receipt layer).
"""

import argparse
import ast
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

if __package__:
    from scripts.inventory_ast_bindings import (  # noqa: E402
        build_binding_map,
        resolve_callee,
    )
else:  # Direct ``python scripts/...`` execution keeps the sibling import local.
    from inventory_ast_bindings import (  # noqa: E402
        build_binding_map,
        resolve_callee,
    )

SCHEMA_ID = "lawvm.producer_closed_constructor_owners"
SCHEMA_VERSION = 1
REGISTER_PATH = (
    _REPO_ROOT / "tests" / "data" / "producer_closed_constructor_owners.json"
)


@dataclass(frozen=True, slots=True)
class CarrierOwnerSpec:
    class_name: str
    defining_module: str
    owner_relpaths: tuple[str, ...]
    kind: str

    @property
    def canonical_name(self) -> str:
        return f"{self.defining_module}.{self.class_name}"


@dataclass(frozen=True, slots=True)
class ConstructorOwnerRegister:
    schema_id: str
    schema_version: int
    policy: str
    scan_roots: tuple[str, ...]
    carriers: tuple[CarrierOwnerSpec, ...]
    test_fixture_exceptions: frozenset[str]


@dataclass(frozen=True, slots=True)
class ConstructorSite:
    carrier: str
    path: str
    line: int
    canonical: str
    disposition: str  # owner | test_exception | unauthorized


def load_register(path: Path = REGISTER_PATH) -> ConstructorOwnerRegister:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: register root must be an object")
    if raw.get("schema_id") != SCHEMA_ID:
        raise ValueError(f"unexpected schema_id in {path}")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unexpected schema_version in {path}")
    carriers = tuple(
        CarrierOwnerSpec(
            class_name=str(row["class_name"]),
            defining_module=str(row["defining_module"]),
            owner_relpaths=tuple(str(p) for p in row["owner_relpaths"]),
            kind=str(row["kind"]),
        )
        for row in cast(Sequence[Mapping[str, Any]], raw["carriers"])
    )
    return ConstructorOwnerRegister(
        schema_id=str(raw["schema_id"]),
        schema_version=int(raw["schema_version"]),
        policy=str(raw["policy"]),
        scan_roots=tuple(str(p) for p in raw["scan_roots"]),
        carriers=carriers,
        test_fixture_exceptions=frozenset(
            str(p) for p in raw.get("test_fixture_exceptions", ())
        ),
    )


def _matches_carrier(
    *,
    canonical: str,
    short: str,
    carrier: CarrierOwnerSpec,
) -> bool:
    if short != carrier.class_name:
        return False
    if not canonical or canonical == short:
        # Bare name or unresolved local — over-approx as a hit.
        return True
    if canonical == carrier.canonical_name:
        return True
    if canonical.endswith(f".{carrier.class_name}"):
        return True
    return False


def _disposition_for(
    rel_path: str,
    carrier: CarrierOwnerSpec,
    register: ConstructorOwnerRegister,
) -> str:
    if rel_path in carrier.owner_relpaths:
        return "owner"
    if rel_path.startswith("tests/") and rel_path in register.test_fixture_exceptions:
        return "test_exception"
    return "unauthorized"


def scan_source_for_sites(
    source: str,
    *,
    rel_path: str,
    register: ConstructorOwnerRegister,
) -> list[ConstructorSite]:
    """Scan one Python source string; used by production scanner and falsifiers."""

    tree = ast.parse(source)
    bindings = build_binding_map(tree)
    sites: list[ConstructorSite] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        canonical, short = resolve_callee(node.func, bindings)
        for carrier in register.carriers:
            if not _matches_carrier(canonical=canonical, short=short, carrier=carrier):
                continue
            sites.append(
                ConstructorSite(
                    carrier=carrier.class_name,
                    path=rel_path,
                    line=getattr(node, "lineno", 0) or 0,
                    canonical=canonical or short,
                    disposition=_disposition_for(rel_path, carrier, register),
                )
            )
            break
    return sites


def scan_repo(
    repo_root: Path = _REPO_ROOT,
    *,
    register: ConstructorOwnerRegister | None = None,
) -> tuple[list[ConstructorSite], list[str]]:
    """Walk production scan roots, named fixtures, and rg-prefiltered tests."""

    reg = register or load_register()
    sites: list[ConstructorSite] = []
    failures: list[str] = []
    seen: set[str] = set()

    def _scan_file(rel: str) -> None:
        if rel in seen:
            return
        seen.add(rel)
        path = repo_root / rel
        if not path.is_file():
            failures.append(f"missing_file:{rel}")
            return
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            failures.append(f"read_failure:{rel}:{exc}")
            return
        try:
            sites.extend(scan_source_for_sites(text, rel_path=rel, register=reg))
        except SyntaxError as exc:
            failures.append(f"parse_failure:{rel}:{exc.lineno}")

    for root_rel in reg.scan_roots:
        root = repo_root / root_rel
        if not root.is_dir():
            failures.append(f"missing_scan_root:{root_rel}")
            continue
        for path in sorted(root.rglob("*.py")):
            _scan_file(path.relative_to(repo_root).as_posix())

    for rel in sorted(reg.test_fixture_exceptions):
        _scan_file(rel)

    # Cheap prefilter: any other tests/*.py mentioning a carrier name gets AST.
    names = tuple(c.class_name for c in reg.carriers)
    tests_root = repo_root / "tests"
    if tests_root.is_dir():
        for path in sorted(tests_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            if rel in seen:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if any(name in text for name in names):
                _scan_file(rel)

    sites.sort(key=lambda s: (s.path, s.line, s.carrier))
    return sites, failures


def unauthorized_sites(
    sites: Sequence[ConstructorSite],
) -> list[ConstructorSite]:
    return [site for site in sites if site.disposition == "unauthorized"]


def evaluate_gate(
    repo_root: Path = _REPO_ROOT,
    *,
    register: ConstructorOwnerRegister | None = None,
) -> dict[str, Any]:
    reg = register or load_register()
    sites, failures = scan_repo(repo_root, register=reg)
    bad = unauthorized_sites(sites)
    return {
        "schema_id": SCHEMA_ID,
        "site_count": len(sites),
        "unauthorized": [asdict(site) for site in bad],
        "failures": failures,
        "by_disposition": {
            key: sum(1 for site in sites if site.disposition == key)
            for key in ("owner", "test_exception", "unauthorized")
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit evaluate_gate JSON to stdout",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = evaluate_gate()
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(
            f"sites={result['site_count']} "
            f"owner={result['by_disposition']['owner']} "
            f"test_exception={result['by_disposition']['test_exception']} "
            f"unauthorized={len(result['unauthorized'])} "
            f"failures={len(result['failures'])}"
        )
        for site in result["unauthorized"]:
            print(
                f"  UNAUTH {site['path']}:{site['line']} "
                f"{site['carrier']} ({site['canonical']})"
            )
    return 1 if result["unauthorized"] or result["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
