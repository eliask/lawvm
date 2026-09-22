#!/usr/bin/env python3
"""Measure LegalAddress populations for notation design.

This is a census, not a codec and not replay authority. It walks parsed
statute trees into ``(kind, label)`` paths and reports the quantities in
:

* kind-transition counts and tag-byte savings under a *candidate* successor
  table (the table is not frozen by this script)
* label shapes that would need quoting
* kinds outside the candidate tag dictionary
* root, duplicate-label occurrence, and depth
* results per jurisdiction, with an explicit residual when an archive or
  IR adapter is missing

Facets live on ``LegalAddress.special``, not on ``IRNode``. This sweep
therefore reports structural paths only and says so.

Example::

    systemd-run --user --scope -p MemoryMax=8G -p MemoryHigh=7G \\
        -p MemorySwapMax=0 --collect \\
        uv run python scripts/measure_legal_address_notation.py \\
        --limit 20 --out .tmp/reports/address_notation_sample.json
"""

import argparse
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.core.ir import IRNode, IRStatute, LegalAddress

# Candidate compression table from the 2026-09-22 notation note. Measurement
# only: frequencies here must not change how a frozen string decodes.
CANDIDATE_SUCCESSOR: dict[str, str] = {
    "part": "chapter",
    "chapter": "section",
    "section": "subsection",
    "subsection": "paragraph",
    "paragraph": "subparagraph",
    "subparagraph": "clause",
    "clause": "subclause",
    "subclause": "item",
    "item": "subitem",
    "article": "paragraph",
    "schedule": "paragraph",
    "table": "row",
    "row": "cell",
}
CANDIDATE_TAG: dict[str, str] = {
    "part": "part",
    "chapter": "ch",
    "section": "s",
    "subsection": "ss",
    "paragraph": "p",
    "subparagraph": "sp",
    "clause": "cl",
    "subclause": "scl",
    "item": "it",
    "subitem": "si",
    "article": "art",
    "schedule": "sch",
    "annex": "an",
    "appendix": "ax",
    "table": "tbl",
    "row": "r",
    "cell": "c",
    "division": "div",
    "subdivision": "sd",
    "point": "pt",
}
_BARE_LABEL = re.compile(r"^[A-Za-z0-9_.-]+$")
_REPO = Path(__file__).resolve().parents[1]


@dataclass
class AddressCensus:
    """Running totals for one jurisdiction's structural address population."""

    jurisdiction: str
    documents: int = 0
    addresses: int = 0
    parse_errors: int = 0
    transitions: Counter[tuple[str, str]] = field(default_factory=Counter)
    kinds: Counter[str] = field(default_factory=Counter)
    depths: Counter[int] = field(default_factory=Counter)
    roots: Counter[str] = field(default_factory=Counter)
    duplicate_ordinals: int = 0
    repeated_kind_paths: int = 0
    quoted_labels: int = 0
    empty_labels: int = 0
    unknown_kinds: Counter[str] = field(default_factory=Counter)
    fully_tagged_chars: int = 0
    compact_chars: int = 0
    explicit_resets: int = 0
    default_steps: int = 0
    status: str = "measured"
    detail: str = ""

    def observe(self, address: LegalAddress) -> None:
        self.addresses += 1
        self.depths[len(address.path)] += 1
        self.roots[address.root or "<body>"] += 1
        if address.ordinals:
            self.duplicate_ordinals += 1
        kinds_in_path = [kind for kind, _label in address.path]
        if len(kinds_in_path) != len(set(kinds_in_path)):
            self.repeated_kind_paths += 1
        tagged = 0
        compact = 0
        previous: str | None = None
        for index, (kind, label) in enumerate(address.path):
            self.kinds[kind] += 1
            if kind not in CANDIDATE_TAG:
                self.unknown_kinds[kind] += 1
            if index:
                self.transitions[(previous or "", kind)] += 1
            tag = CANDIDATE_TAG.get(kind, json.dumps(kind))
            piece = f"{tag}:{_render_label(label)}"
            tagged += len(piece) + (1 if index else 0)
            if index and previous is not None and CANDIDATE_SUCCESSOR.get(previous) == kind:
                step = _render_label(label)
                self.default_steps += 1
            else:
                step = piece
                if index:
                    self.explicit_resets += 1
            compact += len(step) + (1 if index else 0)
            if label == "":
                self.empty_labels += 1
            elif _BARE_LABEL.fullmatch(label) is None:
                self.quoted_labels += 1
            previous = kind
        self.fully_tagged_chars += tagged
        self.compact_chars += compact

    def to_json(self) -> dict[str, Any]:
        best = _best_successors(self.transitions)
        return {
            "jurisdiction": self.jurisdiction,
            "status": self.status,
            "detail": self.detail,
            "documents": self.documents,
            "addresses": self.addresses,
            "parse_errors": self.parse_errors,
            "fully_tagged_chars": self.fully_tagged_chars,
            "compact_chars": self.compact_chars,
            "char_reduction": self.fully_tagged_chars - self.compact_chars,
            "default_steps": self.default_steps,
            "explicit_resets": self.explicit_resets,
            "quoted_labels": self.quoted_labels,
            "empty_labels": self.empty_labels,
            "duplicate_ordinal_addresses": self.duplicate_ordinals,
            "repeated_kind_paths": self.repeated_kind_paths,
            "roots": dict(self.roots),
            "depths": {str(k): v for k, v in sorted(self.depths.items())},
            "top_kinds": self.kinds.most_common(30),
            "unknown_kinds": self.unknown_kinds.most_common(30),
            "top_transitions": [
                {"parent": parent, "child": child, "count": count}
                for (parent, child), count in self.transitions.most_common(40)
            ],
            "empirical_best_successor": best,
            "population": "ir_node_paths",
            "facets": "not_on_ir_node",
        }


def _render_label(label: str) -> str:
    if label and _BARE_LABEL.fullmatch(label):
        return label
    return json.dumps(label, ensure_ascii=False)


def _best_successors(transitions: Counter[tuple[str, str]]) -> list[dict[str, Any]]:
    """Pick, per parent kind, the child that saves the most tag bytes."""

    by_parent: dict[str, Counter[str]] = {}
    for (parent, child), count in transitions.items():
        by_parent.setdefault(parent, Counter())[child] += count
    rows: list[dict[str, Any]] = []
    for parent, children in sorted(by_parent.items()):
        best_child = ""
        best_bytes = -1
        best_count = 0
        for child, count in children.items():
            tag = CANDIDATE_TAG.get(child, json.dumps(child))
            saved = count * (len(tag) + 1)
            if saved > best_bytes:
                best_child = child
                best_bytes = saved
                best_count = count
        rows.append(
            {
                "parent": parent,
                "best_child": best_child,
                "count": best_count,
                "saved_tag_bytes": best_bytes,
                "candidate_successor": CANDIDATE_SUCCESSOR.get(parent),
                "matches_candidate": CANDIDATE_SUCCESSOR.get(parent) == best_child,
            }
        )
    return rows


def addresses_from_statute(statute: IRStatute) -> Iterator[LegalAddress]:
    """Project one statute forest into structural addresses.

    Duplicate ``(kind, label)`` siblings receive 1-indexed ordinals on every
    member of the group, because an unspecified occurrence and ``~1`` are
    distinct in ``LegalAddress``.
    """

    yield from _walk(statute.body, prefix=(), inherited=(), root=None)
    for supplement in statute.supplements:
        yield from _walk(supplement, prefix=(), inherited=(), root="supplements")


def _walk(
    node: IRNode,
    *,
    prefix: tuple[tuple[str, str], ...],
    inherited: tuple[tuple[int, int], ...],
    root: str | None,
) -> Iterator[LegalAddress]:
    kind = node.kind.value
    label = node.label or ""
    path = prefix + ((kind, label),)
    yield LegalAddress(path=path, ordinals=inherited, root=root)
    groups: dict[tuple[str, str], list[IRNode]] = {}
    for child in node.children:
        key = (child.kind.value, child.label or "")
        groups.setdefault(key, []).append(child)
    for _key, group in groups.items():
        for ordinal, child in enumerate(group, start=1):
            child_ordinals = inherited
            if len(group) > 1:
                child_ordinals = inherited + ((len(path), ordinal),)
            yield from _walk(child, prefix=path, inherited=child_ordinals, root=root)


def _open(path: Path):
    from farchive import Farchive

    return Farchive(str(path), readonly=True)


def _iter_fi(path: Path, limit: int | None) -> Iterator[IRStatute | Exception]:
    from lawvm.finland.xml_statute import XMLStatute

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("finlex://sd/%/fin/main.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                continue
            count += 1
            sid = locator.removeprefix("finlex://sd/").removesuffix("/fin/main.xml")
            try:
                wrapped = XMLStatute(bytes(raw))
            except Exception as exc:
                yield exc
                continue
            yield IRStatute(statute_id=sid, title=wrapped.title, body=wrapped.ir)
    finally:
        archive.close()


def _iter_uk(path: Path, limit: int | None) -> Iterator[IRStatute | Exception]:
    from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("%.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                continue
            count += 1
            try:
                yield parse_uk_statute_ir_bytes(bytes(raw), statute_id=locator, source_path=locator)
            except Exception as exc:
                yield exc
    finally:
        archive.close()


def _iter_no(path: Path, limit: int | None) -> Iterator[IRStatute | Exception]:
    from lawvm.norway.grafter import parse_no_statute

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("%.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                continue
            count += 1
            try:
                yield parse_no_statute(bytes(raw), locator)
            except Exception as exc:
                yield exc
    finally:
        archive.close()


_ADAPTERS: dict[str, tuple[str, Any]] = {
    "fi": ("data/finlex.farchive", _iter_fi),
    "uk": ("data/uk_legislation.farchive", _iter_uk),
    "no": ("data/norway.farchive", _iter_no),
}
# Archives that exist but whose current bytes are not an IRStatute parser
# input. Counted, not invented into addresses.
_PRESENT_WITHOUT_IR_ADAPTER = {
    "se": "data/sweden.farchive",
    "ee": "data/ee_riigiteataja.farchive",
    "nz": "data/nz_legislation.farchive",
    "us": "data/us_federal.farchive",
    "eu": "data/eu_cellar.farchive",
}


def measure_jurisdiction(code: str, *, limit: int | None, repo: Path) -> AddressCensus:
    census = AddressCensus(jurisdiction=code)
    if code in _PRESENT_WITHOUT_IR_ADAPTER:
        path = repo / _PRESENT_WITHOUT_IR_ADAPTER[code]
        census.status = "archive_without_ir_adapter" if path.exists() else "archive_missing"
        census.detail = str(path)
        return census
    if code not in _ADAPTERS:
        census.status = "unknown_jurisdiction"
        return census
    relative, iterate = _ADAPTERS[code]
    path = repo / relative
    if not path.exists():
        census.status = "archive_missing"
        census.detail = str(path)
        return census
    iterator = iterate(path, limit)
    while True:
        try:
            statute = next(iterator)
        except StopIteration:
            break
        if isinstance(statute, Exception):
            census.parse_errors += 1
            census.detail = f"{type(statute).__name__}: {statute}"
            continue
        census.documents += 1
        for address in addresses_from_statute(statute):
            census.observe(address)
    if census.parse_errors and census.documents == 0:
        census.status = "adapter_failed"
    return census


def build_report(*, jurisdictions: list[str], limit: int | None, repo: Path) -> dict[str, Any]:
    rows = [measure_jurisdiction(code, limit=limit, repo=repo) for code in jurisdictions]
    return {
        "schema": "lawvm.legal_address_notation_census.v0",
        "nonclaim": (
            "Candidate successor table is a measurement hypothesis, not a "
            "frozen notation. Facets are not on IRNode. This census does not "
            "authorize replay or serving."
        ),
        "limit_per_jurisdiction": limit,
        "candidate_successor": CANDIDATE_SUCCESSOR,
        "jurisdictions": [row.to_json() for row in rows],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jurisdictions",
        default="fi,uk,no,se,ee,nz,us,eu",
        help="Comma-separated jurisdiction codes.",
    )
    parser.add_argument("--limit", type=int, default=20, help="Documents per jurisdiction. 0 means all.")
    parser.add_argument("--out", type=Path, default=Path(".tmp/reports/address_notation_census.json"))
    parser.add_argument("--repo", type=Path, default=_REPO)
    args = parser.parse_args(argv)
    limit = None if args.limit == 0 else args.limit
    codes = [part.strip() for part in args.jurisdictions.split(",") if part.strip()]
    report = build_report(jurisdictions=codes, limit=limit, repo=args.repo)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    for row in report["jurisdictions"]:
        print(
            f"{row['jurisdiction']}: status={row['status']} docs={row['documents']} "
            f"addresses={row['addresses']} errors={row['parse_errors']} "
            f"reduction={row['char_reduction']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
