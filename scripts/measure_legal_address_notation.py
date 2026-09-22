#!/usr/bin/env python3
"""Measure legal-address populations for notation design.

Two populations, kept separate:

* ``raw_ir_paths`` — the original IR walk. Serialization baseline only.
  It must not be used to choose a notation.
* ``canonical_addresses`` — typed addresses from
  ``lawvm.core.timeline_addresses._iter_statute_nodes_with_address`` with
  compartment roots preserved. This script does not grow a second
  legal-address walker.

The encoder below is a measurement codec inside this script. It is not a
public schema, URI, or replay authority. The historical figure near 7% is
only elision of short tags, not the saving from verbose kind names.

Example::

    systemd-run --user --scope -p MemoryMax=8G -p MemoryHigh=7G \\
        -p MemorySwapMax=0 --collect \\
        uv run python scripts/measure_legal_address_notation.py \\
        --mode canonical_addresses --limit 2 \\
        --jurisdictions fi,uk,no,se,ee \\
        --out .tmp/reports/address_notation_canonical_smoke.json
"""

import argparse
import json
import re
import subprocess
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.core.address_label_residue import structural_label_residue
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.finland.editorial_num_label import label_contains_editorial_num_prose
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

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
# Measurement facet tags. ``None`` (no facet) omits the suffix; ``FacetKind.NONE``
# is a real enum value and must not collapse into that omission.
FACET_TAG: dict[FacetKind, str] = {
    FacetKind.NONE: '""',
    FacetKind.BODY: "b",
    FacetKind.HEADING: "h",
    FacetKind.INTRO: "i",
    FacetKind.TABLE: "t",
    FacetKind.TABLE_HEADER: "th",
    FacetKind.TABLE_BODY: "tb",
    FacetKind.REPEAL_NOTICE: "rn",
    FacetKind.EDITORIAL_NOTICE: "en",
    FacetKind.FOOTNOTE: "fn",
    FacetKind.WHOLE_ACT: "wa",
}
_TABLE_KINDS = frozenset({"table", "row", "cell", "header_cell"})
_BARE_TOKEN = re.compile(r"^[A-Za-z0-9_.-]+$")
_ORDINAL_SUFFIX = re.compile(r"[1-9][0-9]*")
_DELIMITERS = frozenset("/:!~@\"'")
_QUOTE_CLASSES = frozenset(
    {
        "delimiter_bearing",
        "whitespace_bearing",
        "other_unicode",
        "other_reserved",
    }
)
_MODES = ("verbose", "short_tag", "elided")
MODE_RAW = "raw_ir_paths"
MODE_CANONICAL = "canonical_addresses"
BASELINE_COMMIT = "48efdadfb6cfd3c5b7cfa5739d4dd8cbf9a9a6c5"
WITNESS_LIMIT = 5
_WITNESS_TEXT_LIMIT = 400
_REPO = Path(__file__).resolve().parents[1]
NONCLAIM = (
    "This census is not a frozen notation, not a public URI, and not replay "
    "or serving authority. raw_ir_paths keeps the original IR walk as a "
    "serialization baseline and must not be used to choose the notation. "
    "canonical_addresses is the existing timeline address owner with "
    "compartment roots preserved; this script does not define a second "
    "walker. The historical figure near 7% is only the elision of short "
    "tags (short_tag length versus elided length), not the reduction from "
    "verbose kind names and not a decision to freeze the candidate "
    "successor table. An empty label is present_empty, not a quoted label, "
    "even though its spelling is a quoted empty string. Facets are not "
    "stored on IRNode; the measurement codec still round-trips "
    "LegalAddress.special when one is set. Rows are per jurisdiction and "
    "are not a micro-average."
)

_TAG_TO_KIND: dict[str, str] = {}
for _kind, _tag in CANDIDATE_TAG.items():
    if _tag in _TAG_TO_KIND:
        raise RuntimeError(f"candidate tag {_tag!r} is not injective")
    _TAG_TO_KIND[_tag] = _kind
_FACET_FROM_TAG: dict[str, FacetKind] = {}
for _facet, _tag in FACET_TAG.items():
    if _tag in _FACET_FROM_TAG:
        raise RuntimeError(f"facet tag {_tag!r} is not injective")
    _FACET_FROM_TAG[_tag] = _facet
_MISSING_FACETS = set(FacetKind) - set(FACET_TAG)
if _MISSING_FACETS:
    raise RuntimeError(f"measurement facet tags omit {_MISSING_FACETS!r}")


class MeasurementCodecError(ValueError):
    """A measurement encoding could not be produced or parsed."""


def classify_label(label: str | None) -> str:
    """Classify one stored label. ``None`` is not coerced to ``\"\"``."""

    if label is None:
        return "missing"
    if label == "":
        return "present_empty"
    if any(char in _DELIMITERS for char in label):
        return "delimiter_bearing"
    if any(char.isspace() for char in label):
        return "whitespace_bearing"
    if any(ord(char) > 127 for char in label):
        return "other_unicode"
    if _BARE_TOKEN.fullmatch(label):
        return "ordinary_unquoted"
    return "other_reserved"


def _json_string_end(text: str, start: int) -> int:
    try:
        _value, end = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as exc:
        raise MeasurementCodecError("unterminated quoted token") from exc
    return end


def _split_unquoted(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            end = _json_string_end(text, index)
            buf.append(text[index:end])
            index = end
            continue
        if char == separator:
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return parts


def _split_facet(text: str) -> tuple[str, str | None]:
    index = 0
    bang: int | None = None
    while index < len(text):
        if text[index] == '"':
            index = _json_string_end(text, index)
            continue
        if text[index] == "!":
            bang = index
        index += 1
    if bang is None:
        return text, None
    return text[:bang], text[bang + 1 :]


def _parse_json_string(token: str) -> str:
    try:
        value, end = json.JSONDecoder().raw_decode(token, 0)
    except json.JSONDecodeError as exc:
        raise MeasurementCodecError("quoted token is not JSON") from exc
    if end != len(token) or type(value) is not str:
        raise MeasurementCodecError("quoted token is not one string")
    return value


def _render_token(value: str) -> str:
    if value and _BARE_TOKEN.fullmatch(value):
        return value
    return json.dumps(value, ensure_ascii=False)


def _encode_kind(kind: str, mode: str) -> str:
    if type(kind) is not str or not kind:
        raise MeasurementCodecError("kind must be a non-empty string")
    if mode == "verbose":
        # A bare kind that is also a tag for a different kind would decode
        # as that tag (``p`` is paragraph, not IR kind ``p``).
        if _BARE_TOKEN.fullmatch(kind) and _TAG_TO_KIND.get(kind, kind) == kind:
            return kind
        return json.dumps(kind, ensure_ascii=False)
    mapped = CANDIDATE_TAG.get(kind)
    if mapped is not None:
        if _TAG_TO_KIND.get(mapped) != kind:
            raise MeasurementCodecError(f"tag for {kind!r} is not injective")
        return mapped
    return json.dumps(kind, ensure_ascii=False)


def _ordinal_map(address: LegalAddress) -> dict[int, int]:
    previous = -1
    mapping: dict[int, int] = {}
    for index, ordinal in address.ordinals:
        if type(index) is not int or type(ordinal) is not int:
            raise MeasurementCodecError("ordinal pair is not a pair of ints")
        if index <= previous:
            raise MeasurementCodecError("ordinals are not in ascending path-index order")
        previous = index
        mapping[index] = ordinal
    return mapping


def encode_address(address: LegalAddress, mode: str = "elided") -> str:
    """Return one lossless measurement spelling of ``address``.

    ``verbose`` writes kind names, ``short_tag`` writes a tag on every step,
    and ``elided`` drops a tag only when the kind is the candidate successor
    of the previous kind. Root, ordinals, and facet are kept in every mode.
    """

    if mode not in _MODES:
        raise MeasurementCodecError(f"unknown measurement mode {mode!r}")
    if type(address) is not LegalAddress:
        raise MeasurementCodecError("address is not LegalAddress")
    ordinal_at = _ordinal_map(address)
    if address.special is not None and type(address.special) is not FacetKind:
        raise MeasurementCodecError("facet is not FacetKind or None")
    if address.root is not None and type(address.root) is not str:
        raise MeasurementCodecError("root is not a string or None")
    steps: list[str] = []
    previous: str | None = None
    for index, pair in enumerate(address.path):
        if type(pair) is not tuple or len(pair) != 2:
            raise MeasurementCodecError("path element is not a pair")
        kind, label = pair
        if type(kind) is not str or type(label) is not str:
            raise MeasurementCodecError("path kind and label must be strings")
        ordinal = ordinal_at.get(index)
        ordinal_suffix = f"~{ordinal}" if ordinal is not None else ""
        label_text = _render_token(label)
        elide = (
            mode == "elided"
            and previous is not None
            and CANDIDATE_SUCCESSOR.get(previous) == kind
        )
        if elide:
            steps.append(f"{label_text}{ordinal_suffix}")
        else:
            kind_mode = "verbose" if mode == "verbose" else "short_tag"
            steps.append(f"{_encode_kind(kind, kind_mode)}:{label_text}{ordinal_suffix}")
        previous = kind
    body = "/".join(steps)
    if address.root is None:
        text = body if body else "/"
    else:
        text = f"@{_render_token(address.root)}/{body}"
    if address.special is not None:
        try:
            facet = FACET_TAG[address.special]
        except KeyError as exc:
            raise MeasurementCodecError(f"no measurement facet tag for {address.special!r}") from exc
        text += f"!{facet}"
    return text


def _split_root(path_text: str) -> tuple[str | None, str]:
    if path_text == "/":
        return None, ""
    if path_text.startswith("@"):
        rest = path_text[1:]
        if rest.startswith('"'):
            end = _json_string_end(rest, 0)
            root = _parse_json_string(rest[:end])
            after = rest[end:]
        else:
            slash = rest.find("/")
            if slash < 0:
                raise MeasurementCodecError("compartment root is missing '/'")
            root = rest[:slash]
            if not root or _BARE_TOKEN.fullmatch(root) is None:
                raise MeasurementCodecError("compartment root is not a bare token")
            after = rest[slash:]
        if not root:
            raise MeasurementCodecError("compartment root is empty")
        if not after.startswith("/"):
            raise MeasurementCodecError("compartment root is missing '/'")
        return root, after[1:]
    if path_text.startswith("/"):
        raise MeasurementCodecError("only the empty body path may start with '/'")
    return None, path_text


def _split_ordinal(step: str) -> tuple[str, int | None]:
    index = 0
    tilde: int | None = None
    while index < len(step):
        if step[index] == '"':
            index = _json_string_end(step, index)
            continue
        if step[index] == "~":
            tilde = index
        index += 1
    if tilde is None:
        return step, None
    suffix = step[tilde + 1 :]
    if _ORDINAL_SUFFIX.fullmatch(suffix) is None:
        raise MeasurementCodecError("ordinal suffix is not a canonical integer")
    return step[:tilde], int(suffix)


def _split_kind(step: str) -> tuple[str | None, str]:
    if step.startswith('"'):
        end = _json_string_end(step, 0)
        if end == len(step):
            return None, step
        if step[end : end + 1] == ":":
            return step[:end], step[end + 1 :]
        raise MeasurementCodecError("quoted kind is not followed by ':'")
    colon = step.find(":")
    if colon < 0:
        return None, step
    return step[:colon], step[colon + 1 :]


def _kind_from_token(token: str) -> str:
    if token.startswith('"'):
        kind = _parse_json_string(token)
        if not kind:
            raise MeasurementCodecError("quoted kind is empty")
        return kind
    mapped = _TAG_TO_KIND.get(token)
    if mapped is not None:
        return mapped
    if _BARE_TOKEN.fullmatch(token) is None:
        raise MeasurementCodecError("kind token is not bare")
    return token


def _label_from_token(token: str) -> str:
    if token.startswith('"'):
        return _parse_json_string(token)
    if token == "" or _BARE_TOKEN.fullmatch(token) is None:
        raise MeasurementCodecError("label token needs quoting")
    return token


def _decode_facet(token: str) -> FacetKind:
    if token == "":
        raise MeasurementCodecError("empty facet suffix")
    try:
        return _FACET_FROM_TAG[token]
    except KeyError as exc:
        raise MeasurementCodecError(f"unknown facet tag {token!r}") from exc


def decode_address(text: str) -> LegalAddress:
    """Invert :func:`encode_address`. Tree shape is not consulted."""

    if type(text) is not str or not text:
        raise MeasurementCodecError("encoding must be a non-empty string")
    path_text, facet_token = _split_facet(text)
    special = None if facet_token is None else _decode_facet(facet_token)
    root, body = _split_root(path_text)
    if body == "":
        steps: list[str] = []
    else:
        steps = _split_unquoted(body, "/")
        if any(step == "" for step in steps):
            raise MeasurementCodecError("empty path step")
    path: list[tuple[str, str]] = []
    ordinals: list[tuple[int, int]] = []
    previous: str | None = None
    for index, step in enumerate(steps):
        core, ordinal = _split_ordinal(step)
        kind_token, label_token = _split_kind(core)
        if kind_token is None:
            if previous is None:
                raise MeasurementCodecError("the first step cannot elide its kind")
            kind = CANDIDATE_SUCCESSOR.get(previous)
            if kind is None:
                raise MeasurementCodecError(f"{previous!r} has no candidate successor")
        else:
            kind = _kind_from_token(kind_token)
        label = _label_from_token(label_token)
        path.append((kind, label))
        if ordinal is not None:
            ordinals.append((index, ordinal))
        previous = kind
    return LegalAddress(
        path=tuple(path),
        ordinals=tuple(ordinals),
        root=root,
        special=special,
    )


def address_identity(address: LegalAddress) -> tuple[Any, ...]:
    special = None if address.special is None else address.special.value
    return (address.path, address.root, address.ordinals, special)


def address_fields(address: LegalAddress) -> dict[str, Any]:
    return {
        "path": [[kind, _clip(label)] for kind, label in address.path],
        "root": address.root,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "special": None if address.special is None else address.special.value,
    }


def _clip(value: str) -> str:
    if len(value) <= _WITNESS_TEXT_LIMIT:
        return value
    return value[:_WITNESS_TEXT_LIMIT] + "…[truncated]"


@dataclass
class _ParsedDocument:
    locator: str
    statute: IRStatute


@dataclass
class AddressCensus:
    """Running totals for one jurisdiction and one address population."""

    jurisdiction: str
    mode: str
    documents: int = 0
    addresses: int = 0
    skipped_non_bytes: int = 0
    encoding_failures: int = 0
    round_trip_failures: int = 0
    collisions: int = 0
    duplicate_address_identities: int = 0
    direct_edge_parent_unresolved: int = 0
    leaf_duplicate_ordinal_addresses: int = 0
    ancestor_only_ordinal_addresses: int = 0
    quoted_label_nodes: int = 0
    verbose_chars: int = 0
    short_tag_chars: int = 0
    elided_chars: int = 0
    encoded_addresses: int = 0
    facets_seen: int = 0
    status: str = "measured"
    detail: str = ""
    direct_node_counts: Counter[str] = field(default_factory=Counter)
    direct_edge_counts: Counter[tuple[str, str]] = field(default_factory=Counter)
    serialized_path_component_counts: Counter[str] = field(default_factory=Counter)
    serialized_path_transition_counts: Counter[tuple[str, str]] = field(default_factory=Counter)
    label_class_counts: Counter[str] = field(default_factory=Counter)
    compartment_counts: Counter[str] = field(default_factory=Counter)
    structure_class_counts: Counter[str] = field(default_factory=Counter)
    unknown_kind_counts: Counter[str] = field(default_factory=Counter)
    parse_error_types: Counter[str] = field(default_factory=Counter)
    parse_error_samples: dict[str, str] = field(default_factory=dict)
    encoding_failures_by_mode: Counter[str] = field(default_factory=Counter)
    round_trip_failures_by_mode: Counter[str] = field(default_factory=Counter)
    collisions_by_mode: Counter[str] = field(default_factory=Counter)
    witnesses: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {
            "ordinal": [],
            "quote": [],
            "unknown_kind": [],
            "round_trip_failure": [],
            "collision": [],
            "encoding_failure": [],
            "label_residue": [],
        }
    )
    label_residue_counts: Counter[str] = field(default_factory=Counter)
    _seen_encodings: dict[str, dict[str, tuple[Any, ...]]] = field(default_factory=dict)

    def note_parse_error(self, exc: BaseException) -> None:
        name = type(exc).__name__
        self.parse_error_types[name] += 1
        if name not in self.parse_error_samples:
            self.parse_error_samples[name] = _clip(str(exc))

    def remember_witness(self, kind: str, witness: dict[str, Any]) -> None:
        bucket = self.witnesses[kind]
        if len(bucket) >= WITNESS_LIMIT:
            return
        bucket.append(witness)

    def observe(
        self,
        address: LegalAddress,
        node: IRNode,
        locator: str,
        *,
        parent_kind: str | None,
    ) -> None:
        self.addresses += 1
        kind = node.kind.value
        self.direct_node_counts[kind] += 1
        if parent_kind is not None:
            self.direct_edge_counts[(parent_kind, kind)] += 1
        label_class = classify_label(node.label)
        self.label_class_counts[label_class] += 1
        if label_class in _QUOTE_CLASSES:
            self.quoted_label_nodes += 1
        if node.label is not None:
            for residue in structural_label_residue(kind, node.label):
                self.label_residue_counts[residue] += 1
                self.remember_witness(
                    "label_residue",
                    _witness(locator, address, {}, why=residue),
                )
            if label_contains_editorial_num_prose(node.label):
                self.label_residue_counts["editorial_num_prose"] += 1
                self.remember_witness(
                    "label_residue",
                    _witness(locator, address, {}, why="editorial_num_prose"),
                )
        if kind in _TABLE_KINDS:
            self.structure_class_counts["table"] += 1
        else:
            self.structure_class_counts["other"] += 1
        self.compartment_counts["body" if address.root is None else address.root] += 1
        if address.special is not None:
            self.facets_seen += 1
        previous: str | None = None
        for index, (step_kind, _label) in enumerate(address.path):
            self.serialized_path_component_counts[step_kind] += 1
            if index and previous is not None:
                self.serialized_path_transition_counts[(previous, step_kind)] += 1
            previous = step_kind
        leaf_index = len(address.path) - 1
        ordinal_why: str | None = None
        if leaf_index >= 0 and address.ordinal_at(leaf_index) is not None:
            self.leaf_duplicate_ordinal_addresses += 1
            ordinal_why = "leaf_duplicate_ordinal"
        elif address.ordinals:
            self.ancestor_only_ordinal_addresses += 1
            ordinal_why = "ancestor_ordinal_only"
        if kind not in CANDIDATE_TAG:
            self.unknown_kind_counts[kind] += 1
        encodings, failures = _encode_modes(address)
        if "verbose" in encodings:
            self.verbose_chars += len(encodings["verbose"])
        if "short_tag" in encodings:
            self.short_tag_chars += len(encodings["short_tag"])
        if "elided" in encodings:
            self.elided_chars += len(encodings["elided"])
        if failures:
            self.encoding_failures += 1
            for mode_name, _message in failures:
                self.encoding_failures_by_mode[mode_name] += 1
            self.remember_witness(
                "encoding_failure",
                _witness(
                    locator,
                    address,
                    encodings,
                    why="; ".join(f"{mode_name}: {message}" for mode_name, message in failures),
                ),
            )
        else:
            self.encoded_addresses += 1
        identity = address_identity(address)
        round_trip_why: list[str] = []
        for mode_name, encoded in encodings.items():
            seen = self._seen_encodings.setdefault(mode_name, {})
            previous_identity = seen.get(encoded)
            if previous_identity is None:
                seen[encoded] = identity
            elif previous_identity != identity:
                self.collisions += 1
                self.collisions_by_mode[mode_name] += 1
                self.remember_witness(
                    "collision",
                    _witness(
                        locator,
                        address,
                        encodings,
                        why=f"{mode_name} matches a different address",
                    ),
                )
            try:
                decoded = decode_address(encoded)
            except MeasurementCodecError as exc:
                round_trip_why.append(f"{mode_name}: {exc}")
                self.round_trip_failures_by_mode[mode_name] += 1
                continue
            if (
                decoded.path != address.path
                or decoded.root != address.root
                or decoded.ordinals != address.ordinals
                or decoded.special != address.special
            ):
                round_trip_why.append(f"{mode_name}: identity mismatch")
                self.round_trip_failures_by_mode[mode_name] += 1
        if round_trip_why:
            self.round_trip_failures += 1
            self.remember_witness(
                "round_trip_failure",
                _witness(locator, address, encodings, why="; ".join(round_trip_why)),
            )
        if ordinal_why is not None:
            self.remember_witness("ordinal", _witness(locator, address, encodings, why=ordinal_why))
        if label_class in _QUOTE_CLASSES:
            self.remember_witness("quote", _witness(locator, address, encodings, why=label_class))
        if kind not in CANDIDATE_TAG:
            self.remember_witness("unknown_kind", _witness(locator, address, encodings, why=kind))

    def to_json(self, *, git_head: str, source_population: dict[str, Any]) -> dict[str, Any]:
        short_tag_elision = self.short_tag_chars - self.elided_chars
        return {
            "jurisdiction": self.jurisdiction,
            "status": self.status,
            "detail": self.detail,
            "baseline_commit": BASELINE_COMMIT,
            "git_head": git_head,
            "candidate_tag": CANDIDATE_TAG,
            "candidate_successor": CANDIDATE_SUCCESSOR,
            "source_population": source_population,
            "documents": self.documents,
            "addresses": self.addresses,
            "skipped_non_bytes": self.skipped_non_bytes,
            "parse_errors": sum(self.parse_error_types.values()),
            "parse_error_types": dict(sorted(self.parse_error_types.items())),
            "parse_error_samples": self.parse_error_samples,
            "direct_node_counts": dict(sorted(self.direct_node_counts.items())),
            "direct_edge_counts": _pair_rows(self.direct_edge_counts),
            "serialized_path_component_counts": dict(sorted(self.serialized_path_component_counts.items())),
            "serialized_path_transition_counts": _pair_rows(self.serialized_path_transition_counts),
            "label_class_counts": dict(sorted(self.label_class_counts.items())),
            "label_class_note": (
                "One class per direct node, from IRNode.label. None is missing "
                "and is not coerced to present_empty. present_empty is not quoted. "
                "other_reserved is ASCII that is neither bare, whitespace, nor a "
                "listed delimiter."
            ),
            "label_residue_counts": dict(sorted(self.label_residue_counts.items())),
            "label_residue_note": (
                "not_structural_identifier: the label is not a number, a "
                "number with a short letter suffix, a 1-3 letter item mark, "
                "or a Roman numeral. PART 2 and editorial prose fail this "
                "way; XXXVIII does not. path_shaped_label: the label "
                "contains '/'. editorial_num_prose: Finnish corrigendum note "
                "glued onto the number. Counts are direct nodes. The codec "
                "does not strip these."
            ),
            "quoted_label_nodes": self.quoted_label_nodes,
            "quoted_label_note": (
                "Nodes whose label needs quotation marks. Does not include "
                "missing or present_empty."
            ),
            "leaf_duplicate_ordinal_addresses": self.leaf_duplicate_ordinal_addresses,
            "ancestor_only_ordinal_addresses": self.ancestor_only_ordinal_addresses,
            "ordinal_note": (
                "A leaf ordinal is a duplicate (kind, label) family at that "
                "node. An ancestor-only ordinal is inherited. A singleton "
                "family has no ordinal and is not a duplicate."
            ),
            "compartment_counts": dict(sorted(self.compartment_counts.items())),
            "structure_class_counts": dict(sorted(self.structure_class_counts.items())),
            "unknown_kind_counts": dict(sorted(self.unknown_kind_counts.items())),
            "verbose_chars": self.verbose_chars,
            "short_tag_chars": self.short_tag_chars,
            "elided_chars": self.elided_chars,
            "short_tag_elision_chars": short_tag_elision,
            "short_tag_elision_note": (
                "short_tag_chars minus elided_chars. This is the historical "
                "~7% quantity: elision of short tags, not verbose-to-elided."
            ),
            "encoded_addresses": self.encoded_addresses,
            "encoding_failures": self.encoding_failures,
            "encoding_failures_by_mode": dict(sorted(self.encoding_failures_by_mode.items())),
            "round_trip_failures": self.round_trip_failures,
            "round_trip_failures_by_mode": dict(sorted(self.round_trip_failures_by_mode.items())),
            "collisions": self.collisions,
            "collisions_by_mode": dict(sorted(self.collisions_by_mode.items())),
            "duplicate_address_identities": self.duplicate_address_identities,
            "direct_edge_parent_unresolved": self.direct_edge_parent_unresolved,
            "facets_seen": self.facets_seen,
            "facet_note": (
                "The IR owner does not set LegalAddress.special. facets_seen "
                "counts facets on the addresses this population actually emitted."
            ),
            "witnesses": self.witnesses,
            "counter_note": (
                "direct_node_counts and direct_edge_counts are one per node or "
                "parent→child in that mode's traversal. serialized_path_* "
                "counts the same edge again on every descendant address."
            ),
        }


def _encode_modes(address: LegalAddress) -> tuple[dict[str, str], list[tuple[str, str]]]:
    encodings: dict[str, str] = {}
    failures: list[tuple[str, str]] = []
    for mode in _MODES:
        try:
            encodings[mode] = encode_address(address, mode)
        except MeasurementCodecError as exc:
            failures.append((mode, str(exc)))
    return encodings, failures


def _witness(
    locator: str,
    address: LegalAddress,
    encodings: dict[str, str],
    *,
    why: str,
) -> dict[str, Any]:
    return {
        "locator": locator,
        "address": address_fields(address),
        "encodings": {mode: _clip(encodings[mode]) for mode in _MODES if mode in encodings},
        "why": _clip(why),
    }


def _pair_rows(counter: Counter[tuple[str, str]]) -> list[dict[str, Any]]:
    return [
        {"parent": parent, "child": child, "count": count}
        for (parent, child), count in sorted(counter.items())
    ]


def addresses_from_statute(statute: IRStatute) -> Iterator[LegalAddress]:
    """Yield the raw IR-path population, unchanged from the baseline walker."""

    for address, _node, _parent_kind in iter_raw_address_entries(statute):
        yield address


def iter_raw_address_entries(
    statute: IRStatute,
) -> Iterator[tuple[LegalAddress, IRNode, str | None]]:
    """Raw walk. ``None`` labels are coerced only inside the address path."""

    yield from _walk_raw(statute.body, prefix=(), inherited=(), root=None, parent_kind=None)
    for supplement in statute.supplements:
        yield from _walk_raw(
            supplement,
            prefix=(),
            inherited=(),
            root="supplements",
            parent_kind=None,
        )


def _walk_raw(
    node: IRNode,
    *,
    prefix: tuple[tuple[str, str], ...],
    inherited: tuple[tuple[int, int], ...],
    root: str | None,
    parent_kind: str | None,
) -> Iterator[tuple[LegalAddress, IRNode, str | None]]:
    kind = node.kind.value
    # Baseline coercion. Label classes read ``node.label`` and must not use this.
    label = node.label or ""
    path = prefix + ((kind, label),)
    yield LegalAddress(path=path, ordinals=inherited, root=root), node, parent_kind
    groups: dict[tuple[str, str], list[IRNode]] = {}
    for child in node.children:
        key = (child.kind.value, child.label or "")
        groups.setdefault(key, []).append(child)
    for group in groups.values():
        for ordinal, child in enumerate(group, start=1):
            child_ordinals = inherited
            if len(group) > 1:
                child_ordinals = inherited + ((len(path), ordinal),)
            yield from _walk_raw(
                child,
                prefix=path,
                inherited=child_ordinals,
                root=root,
                parent_kind=kind,
            )


def canonical_address_nodes(statute: IRStatute) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Delegate to the timeline owner. Not a second address walker."""

    return _iter_statute_nodes_with_address(statute, preserve_compartment_roots=True)


def _descendant_parent_kinds(statute: IRStatute) -> dict[int, str]:
    """Map nodes under an unlabeled supplement to that supplement's kind.

    The owner omits ``label is None`` carriers, so a path-length-1 address in
    the supplements compartment can be a child of a supplement the owner did
    not yield. This is identity containment, not another address projection.
    """

    mapping: dict[int, str] = {}
    for supplement in statute.supplements:
        if supplement.label is not None:
            continue
        kind = supplement.kind.value
        stack = list(supplement.children)
        while stack:
            current = stack.pop()
            mapping.setdefault(id(current), kind)
            stack.extend(current.children)
    return mapping


def _canonical_parent_kind(
    address: LegalAddress,
    node: IRNode,
    *,
    supplement_ids: set[int],
    unlabeled_kinds: dict[int, str],
) -> tuple[str | None, bool]:
    if id(node) in supplement_ids or not address.path:
        return None, True
    if len(address.path) == 1:
        if address.root is None:
            return IRNodeKind.BODY.value, True
        kind = unlabeled_kinds.get(id(node))
        if kind is None:
            return None, False
        return kind, True
    return address.path[-2][0], True


def ingest_statute(census: AddressCensus, statute: IRStatute, locator: str) -> None:
    if census.mode == MODE_RAW:
        for address, node, parent_kind in iter_raw_address_entries(statute):
            census.observe(address, node, locator, parent_kind=parent_kind)
        return
    if census.mode != MODE_CANONICAL:
        raise ValueError(f"unknown address population {census.mode!r}")
    pairs = canonical_address_nodes(statute)
    seen: set[tuple[Any, ...]] = set()
    for address, _node in pairs:
        key = (address.root, address.path, address.ordinals, address.special)
        if key in seen:
            census.duplicate_address_identities += 1
        seen.add(key)
    supplement_ids = {id(supplement) for supplement in statute.supplements}
    unlabeled_kinds = _descendant_parent_kinds(statute)
    for address, node in pairs:
        parent_kind, resolved = _canonical_parent_kind(
            address,
            node,
            supplement_ids=supplement_ids,
            unlabeled_kinds=unlabeled_kinds,
        )
        if not resolved:
            census.direct_edge_parent_unresolved += 1
        census.observe(address, node, locator, parent_kind=parent_kind)


def measure_statute(
    statute: IRStatute,
    *,
    mode: str,
    locator: str = "synthetic",
) -> AddressCensus:
    census = AddressCensus(jurisdiction="synthetic", mode=mode)
    ingest_statute(census, statute, locator)
    return census


def _open(path: Path):
    from farchive import Farchive

    return Farchive(str(path), readonly=True)


def _iter_fi(path: Path, limit: int | None) -> Iterator[_ParsedDocument | Exception]:
    from lawvm.finland.xml_statute import XMLStatute

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("finlex://sd/%/fin/main.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                yield _NonBytePayload(locator)
                continue
            count += 1
            sid = locator.removeprefix("finlex://sd/").removesuffix("/fin/main.xml")
            try:
                wrapped = XMLStatute(bytes(raw))
            except Exception as exc:
                yield exc
                continue
            yield _ParsedDocument(
                locator=locator,
                statute=IRStatute(statute_id=sid, title=wrapped.title, body=wrapped.ir),
            )
    finally:
        archive.close()


def _iter_uk(path: Path, limit: int | None) -> Iterator[_ParsedDocument | Exception]:
    from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("%.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                yield _NonBytePayload(locator)
                continue
            count += 1
            try:
                statute = parse_uk_statute_ir_bytes(bytes(raw), statute_id=locator, source_path=locator)
            except Exception as exc:
                yield exc
                continue
            yield _ParsedDocument(locator=locator, statute=statute)
    finally:
        archive.close()


def _iter_no(path: Path, limit: int | None) -> Iterator[_ParsedDocument | Exception]:
    from lawvm.norway.grafter import parse_no_statute

    archive = _open(path)
    try:
        count = 0
        for locator in archive.locators("%.xml"):
            if limit is not None and count >= limit:
                return
            raw = archive.get(locator)
            if not isinstance(raw, (bytes, bytearray)):
                yield _NonBytePayload(locator)
                continue
            count += 1
            try:
                statute = parse_no_statute(bytes(raw), locator)
            except Exception as exc:
                yield exc
                continue
            yield _ParsedDocument(locator=locator, statute=statute)
    finally:
        archive.close()


class _NonBytePayload(Exception):
    """Archive object was not statute bytes. Counted, not parsed."""


@dataclass(frozen=True)
class _Adapter:
    archive: str
    locators: str
    adapter: str
    iterate: Any


_ADAPTERS: dict[str, _Adapter] = {
    "fi": _Adapter(
        "data/finlex.farchive",
        "finlex://sd/%/fin/main.xml",
        "lawvm.finland.xml_statute.XMLStatute",
        _iter_fi,
    ),
    "uk": _Adapter(
        "data/uk_legislation.farchive",
        "%.xml",
        "lawvm.uk_legislation.uk_grafter.parse_uk_statute_ir_bytes",
        _iter_uk,
    ),
    "no": _Adapter(
        "data/norway.farchive",
        "%.xml",
        "lawvm.norway.grafter.parse_no_statute",
        _iter_no,
    ),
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


def _population(
    mode: str,
    *,
    archive: str | None,
    locators: str | None,
    adapter: str | None,
    absent_adapter: bool,
) -> dict[str, Any]:
    if mode == MODE_CANONICAL:
        projection = (
            "lawvm.core.timeline_addresses._iter_statute_nodes_with_address"
            "(preserve_compartment_roots=True)"
        )
        description = (
            "Typed legal addresses from the timeline owner. Unlabeled carriers "
            "stay out of the path because that owner skips label is None. "
            "Roots and facets on the emitted LegalAddress are kept."
        )
    elif mode == MODE_RAW:
        projection = "scripts.measure_legal_address_notation.iter_raw_address_entries"
        description = (
            "Raw IR paths from the original walker, including unlabeled nodes. "
            "Address labels coerce None to the empty string; label classes do not. "
            "This population is a serialization baseline, not the notation decision."
        )
    else:
        projection = None
        description = "Unknown population."
    if absent_adapter:
        description = (
            "Archive recorded without an IRStatute adapter. Addresses are not invented."
        )
        projection = None
    return {
        "mode": mode,
        "description": description,
        "archive": archive,
        "locators": locators,
        "adapter": adapter,
        "address_projection": projection,
    }


def measure_jurisdiction(
    code: str,
    *,
    limit: int | None,
    repo: Path,
    mode: str,
) -> tuple[AddressCensus, dict[str, Any]]:
    census = AddressCensus(jurisdiction=code, mode=mode)
    if code in _PRESENT_WITHOUT_IR_ADAPTER:
        relative = _PRESENT_WITHOUT_IR_ADAPTER[code]
        path = repo / relative
        population = _population(
            mode,
            archive=relative,
            locators=None,
            adapter=None,
            absent_adapter=True,
        )
        census.status = "archive_without_ir_adapter" if path.exists() else "archive_missing"
        census.detail = str(path)
        population["archive_exists"] = path.exists()
        return census, population
    if code not in _ADAPTERS:
        census.status = "unknown_jurisdiction"
        population = _population(
            mode,
            archive=None,
            locators=None,
            adapter=None,
            absent_adapter=False,
        )
        population["description"] = "No adapter is registered and no archive is assumed."
        population["address_projection"] = None
        return census, population
    spec = _ADAPTERS[code]
    population = _population(
        mode,
        archive=spec.archive,
        locators=spec.locators,
        adapter=spec.adapter,
        absent_adapter=False,
    )
    path = repo / spec.archive
    population["archive_exists"] = path.exists()
    if not path.exists():
        census.status = "archive_missing"
        census.detail = str(path)
        return census, population
    try:
        iterator = spec.iterate(path, limit)
    except Exception as exc:
        census.note_parse_error(exc)
        census.status = "adapter_failed"
        census.detail = str(path)
        return census, population
    while True:
        try:
            item = next(iterator)
        except StopIteration:
            break
        except Exception as exc:
            census.note_parse_error(exc)
            census.status = "adapter_failed"
            break
        if isinstance(item, _NonBytePayload):
            census.skipped_non_bytes += 1
            continue
        if isinstance(item, Exception):
            census.note_parse_error(item)
            continue
        census.documents += 1
        ingest_statute(census, item.statute, item.locator)
    if census.parse_error_types and census.documents == 0 and census.status == "measured":
        census.status = "adapter_failed"
    census.detail = spec.locators
    return census, population


def _git_head(repo: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def build_report(
    *,
    jurisdictions: list[str],
    limit: int | None,
    repo: Path,
    mode: str,
) -> dict[str, Any]:
    git_head = _git_head(repo)
    rows: list[dict[str, Any]] = []
    for code in jurisdictions:
        census, population = measure_jurisdiction(code, limit=limit, repo=repo, mode=mode)
        rows.append(census.to_json(git_head=git_head, source_population=population))
    return {
        "schema": "lawvm.legal_address_notation_census.v1",
        "nonclaim": NONCLAIM,
        "mode": mode,
        "baseline_commit": BASELINE_COMMIT,
        "git_head": git_head,
        "candidate_tag": CANDIDATE_TAG,
        "candidate_successor": CANDIDATE_SUCCESSOR,
        "limit_per_jurisdiction": limit,
        "aggregate_weighting": (
            "Per-jurisdiction rows only. No cross-jurisdiction micro-average "
            "is reported or used to choose a successor table. Body and "
            "supplement compartments are compartment_counts; table nodes are "
            "structure_class_counts."
        ),
        "jurisdictions": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jurisdictions",
        default="fi,uk,no,se,ee,nz,us,eu",
        help="Comma-separated jurisdiction codes.",
    )
    parser.add_argument(
        "--mode",
        choices=(MODE_RAW, MODE_CANONICAL),
        default=MODE_RAW,
        help="raw_ir_paths is the baseline walker. canonical_addresses is the notation population.",
    )
    parser.add_argument("--limit", type=int, default=20, help="Documents per jurisdiction. 0 means all.")
    parser.add_argument("--out", type=Path, default=Path(".tmp/reports/address_notation_census.json"))
    parser.add_argument("--repo", type=Path, default=_REPO)
    args = parser.parse_args(argv)
    limit = None if args.limit == 0 else args.limit
    codes = [part.strip() for part in args.jurisdictions.split(",") if part.strip()]
    report = build_report(jurisdictions=codes, limit=limit, repo=args.repo, mode=args.mode)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    for row in report["jurisdictions"]:
        print(
            f"{row['jurisdiction']}: status={row['status']} docs={row['documents']} "
            f"addresses={row['addresses']} errors={row['parse_errors']} "
            f"leaf_ordinals={row['leaf_duplicate_ordinal_addresses']} "
            f"ancestor_ordinals={row['ancestor_only_ordinal_addresses']} "
            f"encode_failures={row['encoding_failures']} "
            f"round_trip_failures={row['round_trip_failures']} "
            f"collisions={row['collisions']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
