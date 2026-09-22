#!/usr/bin/env python3
"""Reproduce one structural inclusion without freezing address spelling.

The address is whatever
``lawvm.core.timeline_addresses._iter_statute_nodes_with_address`` already
emits (``preserve_compartment_roots=True``). This demo does not adopt a
compact path spelling and does not mint a public ``lv:`` URI.

A live reference names the work locator and those address fields, with
``legal_date=unsupported`` and ``knowledge=unfrozen``. Source XML is not
point-in-time law. A frozen inclusion records the source sha256, locator,
address path/root/ordinals/facet, extracted text, and the decisions that
were not made: legal date, commencement, and language alternatives.

``lawvm.core.ir_helpers.materialize_ir_statute_as_of`` is not called. It
only filters restriction-date attributes; it is not an as-of legal text.

Example::

    uv run python scripts/legal_inclusion_demo.py --synthetic \\
        --address-json '{"path":[["section","1"]],"root":null,"ordinals":[],"facet":null}' \\
        --out .tmp/reports/inclusion_demo_synthetic.json
    uv run python scripts/legal_inclusion_demo.py \\
        --reproduce .tmp/reports/inclusion_demo_synthetic.json
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

FROZEN_SCHEMA = "lawvm.legal_inclusion.frozen.v0"
FIXTURE_SCHEMA = "lawvm.legal_inclusion.synthetic_fixture.v0"
ADDRESS_OWNER = "lawvm.core.timeline_addresses._iter_statute_nodes_with_address"
TEXT_OWNER = "lawvm.core.ir_helpers.irnode_to_text"
LEGAL_DATE = "unsupported"
KNOWLEDGE = "unfrozen"
NOT_DECIDED: tuple[str, ...] = (
    "legal_date",
    "commencement",
    "language_alternatives",
)
NOT_DECIDED_STATEMENT = (
    "Not decided: legal date, commencement, and language alternatives. "
    "The source bytes are not point-in-time law."
)
COMPARE_NONCLAIM = (
    "does not merge these frozen records into one legal state; "
    "legal date, commencement, and language alternatives were not decided"
)
BUILTIN_LOCATOR = "synthetic-inclusion-demo"
_REPO = Path(__file__).resolve().parents[1]
_ARCHIVE_RELATIVE = "data/finlex.farchive"
_NON_SELECTION = frozenset(
    {
        "address_absent",
        "address_ambiguous",
        "facet_not_on_ir_node",
    }
)
_REPRODUCE_MISMATCH = frozenset(
    {
        "hash_mismatch",
        "text_mismatch",
        "address_mismatch",
    }
)
_ADDRESS_KEYS = frozenset({"path", "root", "ordinals", "facet"})
_FROZEN_KEYS = frozenset(
    {
        "schema",
        "synthetic",
        "work_locator",
        "source_sha256",
        "address_path",
        "address_root",
        "address_ordinals",
        "address_facet",
        "extracted_text",
        "not_decided",
        "not_decided_statement",
        "legal_date",
        "text_owner",
        "address_owner",
        "preserve_compartment_roots",
        "fixture_bytes_b64",
        "archive_relpath",
    }
)
_FIXTURE_KEYS = frozenset({"schema", "statute_id", "title", "body", "supplements"})
_NODE_KEYS = frozenset({"kind", "label", "text", "children"})


class InclusionFailure(Exception):
    """Named demo failure. ``code`` is the typed diagnostic."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


@dataclass(frozen=True, slots=True, match_args=False)
class AddressSpec:
    """Structured address fields. Not a compact spelling."""

    path: tuple[tuple[str, str], ...]
    root: str | None
    ordinals: tuple[tuple[int, int], ...]
    facet: str | None


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionResult:
    """One structural selection, or an explicit non-selection."""

    selected: bool
    reason: str
    text: str | None
    address: LegalAddress | None
    match_count: int


@dataclass(frozen=True, slots=True, match_args=False)
class FrozenInclusion:
    """Byte-frozen inclusion. It does not decide a legal date."""

    schema: str
    synthetic: bool
    work_locator: str
    source_sha256: str
    address_path: tuple[tuple[str, str], ...]
    address_root: str | None
    address_ordinals: tuple[tuple[int, int], ...]
    address_facet: str | None
    extracted_text: str
    not_decided: tuple[str, ...]
    not_decided_statement: str
    legal_date: str
    text_owner: str
    address_owner: str
    preserve_compartment_roots: bool
    fixture_bytes_b64: str | None
    archive_relpath: str | None


@dataclass(frozen=True, slots=True, match_args=False)
class SnapshotComparison:
    """Relation of two frozen records. Never one merged legal state."""

    same_address: bool
    same_source_hash: bool
    same_extracted_text: bool
    same_address_different_source_hash: bool
    same_source_hash_different_text: bool
    one_legal_state: bool
    nonclaim: str


def structural_nodes(
    statute: IRStatute,
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Return the existing owner's structural addresses for one statute."""

    return _iter_statute_nodes_with_address(
        statute,
        preserve_compartment_roots=True,
    )


def select_address(statute: IRStatute, spec: AddressSpec) -> SelectionResult:
    """Resolve ``spec`` through the structural-address owner.

    A requested facet is not selected: facets are not stored on ``IRNode``.
    Duplicate owner addresses are an explicit ambiguity, not a first match.
    """

    if spec.facet is not None:
        return SelectionResult(
            selected=False,
            reason="facet_not_on_ir_node",
            text=None,
            address=None,
            match_count=0,
        )
    try:
        query = LegalAddress(
            path=spec.path,
            ordinals=spec.ordinals,
            root=spec.root,
        )
    except ValueError as exc:
        raise InclusionFailure("address_invalid", str(exc)) from exc
    matches: list[tuple[LegalAddress, IRNode]] = []
    for address, node in structural_nodes(statute):
        if node.label is None:
            raise InclusionFailure(
                "unlabeled_address_emitted",
                "structural walk yielded a node whose label is None",
            )
        if address == query:
            matches.append((address, node))
    if not matches:
        return SelectionResult(
            selected=False,
            reason="address_absent",
            text=None,
            address=None,
            match_count=0,
        )
    if len(matches) != 1:
        return SelectionResult(
            selected=False,
            reason="address_ambiguous",
            text=None,
            address=None,
            match_count=len(matches),
        )
    address, node = matches[0]
    return SelectionResult(
        selected=True,
        reason="selected",
        text=irnode_to_text(node),
        address=address,
        match_count=1,
    )


def builtin_synthetic_statute() -> IRStatute:
    """Synthetic statute for the CLI. Not an enacted law."""

    return IRStatute(
        statute_id="synthetic-inclusion-demo",
        title="Synthetic inclusion demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    label=None,
                    text="Unlabeled wrapper. Not an address.",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text="Synthetic section one. Not an enacted statute.",
                        ),
                    ),
                ),
            ),
        ),
    )


def synthetic_fixture_bytes(statute: IRStatute) -> bytes:
    """Canonical fixture bytes for a synthetic statute.

    ``label: null`` stays null. Coercing it to ``""`` would invent an address
    the structural walk does not emit.
    """

    if statute.metadata:
        raise InclusionFailure(
            "fixture_metadata_unsupported",
            "synthetic fixture bytes do not carry IRStatute metadata",
        )
    payload = {
        "schema": FIXTURE_SCHEMA,
        "statute_id": statute.statute_id,
        "title": statute.title,
        "body": _node_fixture(statute.body),
        "supplements": [_node_fixture(node) for node in statute.supplements],
    }
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def statute_from_fixture_bytes(raw: bytes) -> IRStatute:
    """Rebuild a synthetic statute from its fixture bytes."""

    try:
        parsed: object = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InclusionFailure("fixture_invalid", str(exc)) from exc
    obj = _object_dict(parsed, code="fixture_invalid", detail="fixture JSON must be an object")
    _expect_keys(obj, _FIXTURE_KEYS, code="fixture_invalid")
    schema = _exact_str(obj["schema"], code="fixture_invalid")
    if schema != FIXTURE_SCHEMA:
        raise InclusionFailure("fixture_invalid", f"schema {schema!r} is not {FIXTURE_SCHEMA}")
    supplements_raw = obj["supplements"]
    if type(supplements_raw) is not list:
        raise InclusionFailure("fixture_invalid", "supplements must be a list")
    return IRStatute(
        statute_id=_exact_str(obj["statute_id"], code="fixture_invalid"),
        title=_exact_str(obj["title"], code="fixture_invalid"),
        body=_node_from_fixture(obj["body"]),
        supplements=tuple(_node_from_fixture(item) for item in supplements_raw),
    )


def freeze_inclusion(
    *,
    statute: IRStatute,
    spec: AddressSpec,
    source_bytes: bytes,
    work_locator: str,
    synthetic: bool,
    archive_relpath: str | None,
) -> FrozenInclusion:
    """Freeze one selected inclusion. Refuses a non-selection."""

    selection = select_address(statute, spec)
    if not selection.selected or selection.address is None or selection.text is None:
        raise InclusionFailure(
            selection.reason,
            "address was not selected; no frozen inclusion was written",
        )
    address = selection.address
    facet = None if address.special is None else address.special.value
    if synthetic:
        fixture_bytes_b64: str | None = base64.b64encode(source_bytes).decode("ascii")
        recorded_archive = None
    else:
        fixture_bytes_b64 = None
        recorded_archive = archive_relpath
    return FrozenInclusion(
        schema=FROZEN_SCHEMA,
        synthetic=synthetic,
        work_locator=work_locator,
        source_sha256=hashlib.sha256(source_bytes).hexdigest(),
        address_path=address.path,
        address_root=address.root,
        address_ordinals=address.ordinals,
        address_facet=facet,
        extracted_text=selection.text,
        not_decided=NOT_DECIDED,
        not_decided_statement=NOT_DECIDED_STATEMENT,
        legal_date=LEGAL_DATE,
        text_owner=TEXT_OWNER,
        address_owner=ADDRESS_OWNER,
        preserve_compartment_roots=True,
        fixture_bytes_b64=fixture_bytes_b64,
        archive_relpath=recorded_archive,
    )


def frozen_json_text(record: FrozenInclusion) -> str:
    """Serialize a frozen inclusion. Synthetic records are ``synthetic: true``."""

    payload = {
        "schema": record.schema,
        "synthetic": record.synthetic,
        "work_locator": record.work_locator,
        "source_sha256": record.source_sha256,
        "address_path": [[kind, label] for kind, label in record.address_path],
        "address_root": record.address_root,
        "address_ordinals": [[index, ordinal] for index, ordinal in record.address_ordinals],
        "address_facet": record.address_facet,
        "extracted_text": record.extracted_text,
        "not_decided": list(record.not_decided),
        "not_decided_statement": record.not_decided_statement,
        "legal_date": record.legal_date,
        "text_owner": record.text_owner,
        "address_owner": record.address_owner,
        "preserve_compartment_roots": record.preserve_compartment_roots,
        "fixture_bytes_b64": record.fixture_bytes_b64,
        "archive_relpath": record.archive_relpath,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_frozen(path: Path, record: FrozenInclusion) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frozen_json_text(record), encoding="utf-8")


def frozen_from_json(text: str) -> FrozenInclusion:
    """Parse a frozen inclusion and reject a record that claims a legal date."""

    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InclusionFailure("frozen_record_invalid", str(exc)) from exc
    obj = _object_dict(parsed, code="frozen_record_invalid", detail="frozen JSON must be an object")
    _expect_keys(obj, _FROZEN_KEYS, code="frozen_record_invalid")
    schema = _exact_str(obj["schema"], code="frozen_record_invalid")
    if schema != FROZEN_SCHEMA:
        raise InclusionFailure("frozen_record_invalid", f"schema {schema!r}")
    synthetic = _exact_bool(obj["synthetic"], code="frozen_record_invalid")
    legal_date = _exact_str(obj["legal_date"], code="frozen_record_invalid")
    if legal_date != LEGAL_DATE:
        raise InclusionFailure(
            "frozen_record_invalid",
            f"legal_date must be {LEGAL_DATE!r}; this demo does not decide one",
        )
    if _exact_str(obj["not_decided_statement"], code="frozen_record_invalid") != NOT_DECIDED_STATEMENT:
        raise InclusionFailure(
            "frozen_record_invalid",
            "not_decided_statement does not match the undecided legal-date statement",
        )
    not_decided = _string_list(obj["not_decided"], code="frozen_record_invalid")
    if tuple(not_decided) != NOT_DECIDED:
        raise InclusionFailure(
            "frozen_record_invalid",
            "not_decided must list legal_date, commencement, and language_alternatives",
        )
    if _exact_str(obj["text_owner"], code="frozen_record_invalid") != TEXT_OWNER:
        raise InclusionFailure("frozen_record_invalid", "text_owner is not the stored-text owner")
    if _exact_str(obj["address_owner"], code="frozen_record_invalid") != ADDRESS_OWNER:
        raise InclusionFailure("frozen_record_invalid", "address_owner is not the structural walk")
    if _exact_bool(obj["preserve_compartment_roots"], code="frozen_record_invalid") is not True:
        raise InclusionFailure(
            "frozen_record_invalid",
            "preserve_compartment_roots must be true",
        )
    digest = _exact_str(obj["source_sha256"], code="frozen_record_invalid")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise InclusionFailure("frozen_record_invalid", "source_sha256 must be 64 lowercase hex characters")
    fixture_bytes_b64 = _optional_str(obj["fixture_bytes_b64"], code="frozen_record_invalid")
    archive_relpath = _optional_str(obj["archive_relpath"], code="frozen_record_invalid")
    if synthetic:
        if fixture_bytes_b64 is None or archive_relpath is not None:
            raise InclusionFailure(
                "frozen_record_invalid",
                "synthetic records carry fixture bytes and no archive path",
            )
    elif fixture_bytes_b64 is not None or archive_relpath is None:
        raise InclusionFailure(
            "frozen_record_invalid",
            "archive records name an archive path and do not embed fixture bytes",
        )
    path = _path_pairs(obj["address_path"], code="frozen_record_invalid")
    root = _optional_str(obj["address_root"], code="frozen_record_invalid")
    if root == "":
        raise InclusionFailure("frozen_record_invalid", "address_root must be null or non-empty")
    ordinals = _ordinal_pairs(obj["address_ordinals"], code="frozen_record_invalid")
    facet = _optional_str(obj["address_facet"], code="frozen_record_invalid")
    return FrozenInclusion(
        schema=schema,
        synthetic=synthetic,
        work_locator=_exact_str(obj["work_locator"], code="frozen_record_invalid"),
        source_sha256=digest,
        address_path=path,
        address_root=root,
        address_ordinals=ordinals,
        address_facet=facet,
        extracted_text=_exact_str(obj["extracted_text"], code="frozen_record_invalid"),
        not_decided=NOT_DECIDED,
        not_decided_statement=NOT_DECIDED_STATEMENT,
        legal_date=LEGAL_DATE,
        text_owner=TEXT_OWNER,
        address_owner=ADDRESS_OWNER,
        preserve_compartment_roots=True,
        fixture_bytes_b64=fixture_bytes_b64,
        archive_relpath=archive_relpath,
    )


def load_frozen(path: Path) -> FrozenInclusion:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InclusionFailure("frozen_record_unreadable", f"{path}: {exc}") from exc
    return frozen_from_json(text)


def reproduce_frozen(record: FrozenInclusion, *, repo: Path) -> None:
    """Re-read source bytes and require the hash, address, and text to match."""

    source = _source_bytes(record, repo=repo)
    actual = hashlib.sha256(source).hexdigest()
    if actual != record.source_sha256:
        raise InclusionFailure(
            "hash_mismatch",
            f"recorded sha256 {record.source_sha256} != re-read sha256 {actual}",
        )
    statute = _statute_from_source(record, source)
    spec = AddressSpec(
        path=record.address_path,
        root=record.address_root,
        ordinals=record.address_ordinals,
        facet=record.address_facet,
    )
    selection = select_address(statute, spec)
    if (
        not selection.selected
        or selection.address is None
        or selection.text is None
        or not _same_address(selection.address, record)
    ):
        raise InclusionFailure(
            "address_mismatch",
            selection.reason if not selection.selected else "resolved address fields differ",
        )
    if selection.text != record.extracted_text:
        raise InclusionFailure(
            "text_mismatch",
            "re-read source text does not match frozen extracted_text",
        )


def compare_frozen(left: FrozenInclusion, right: FrozenInclusion) -> SnapshotComparison:
    """Report hash and text differences without merging the records."""

    same_address = (
        left.address_path == right.address_path
        and left.address_root == right.address_root
        and left.address_ordinals == right.address_ordinals
        and left.address_facet == right.address_facet
    )
    same_source_hash = left.source_sha256 == right.source_sha256
    same_extracted_text = left.extracted_text == right.extracted_text
    return SnapshotComparison(
        same_address=same_address,
        same_source_hash=same_source_hash,
        same_extracted_text=same_extracted_text,
        same_address_different_source_hash=same_address and not same_source_hash,
        same_source_hash_different_text=same_source_hash and not same_extracted_text,
        one_legal_state=False,
        nonclaim=COMPARE_NONCLAIM,
    )


def format_live_reference(
    *,
    work_locator: str,
    path: tuple[tuple[str, str], ...],
    root: str | None,
    ordinals: tuple[tuple[int, int], ...],
    facet: str | None,
) -> str:
    """Live reference. Legal date is unsupported and knowledge is unfrozen."""

    return (
        "live "
        f"work_locator={_dump(work_locator)} "
        f"path={_dump([[kind, label] for kind, label in path])} "
        f"root={_dump(root)} "
        f"ordinals={_dump([[index, ordinal] for index, ordinal in ordinals])} "
        f"facet={_dump(facet)} "
        f"legal_date={LEGAL_DATE} "
        f"knowledge={KNOWLEDGE}"
    )


def format_frozen_reference(record: FrozenInclusion) -> str:
    """Frozen inclusion line. Distinct from the live reference."""

    return (
        "frozen "
        f"sha256={record.source_sha256} "
        f"work_locator={_dump(record.work_locator)} "
        f"path={_dump([[kind, label] for kind, label in record.address_path])} "
        f"root={_dump(record.address_root)} "
        f"ordinals={_dump([[index, ordinal] for index, ordinal in record.address_ordinals])} "
        f"facet={_dump(record.address_facet)} "
        f"text={_dump(record.extracted_text)} "
        f"not_decided={','.join(record.not_decided)} "
        f"not_decided_statement={_dump(record.not_decided_statement)} "
        f"synthetic={'true' if record.synthetic else 'false'}"
    )


def format_comparison(
    left: FrozenInclusion,
    right: FrozenInclusion,
    comparison: SnapshotComparison,
) -> str:
    """Print both records. No field chooses one legal state."""

    if comparison.one_legal_state:
        raise InclusionFailure(
            "comparison_claimed_legal_state",
            "compare must not claim one legal state",
        )
    lines = (
        f"left_sha256={left.source_sha256}",
        f"right_sha256={right.source_sha256}",
        f"left_path={_dump([[kind, label] for kind, label in left.address_path])}",
        f"right_path={_dump([[kind, label] for kind, label in right.address_path])}",
        f"same_address={_bool_token(comparison.same_address)}",
        f"same_source_hash={_bool_token(comparison.same_source_hash)}",
        f"same_extracted_text={_bool_token(comparison.same_extracted_text)}",
        "same_address_different_source_hash="
        f"{_bool_token(comparison.same_address_different_source_hash)}",
        "same_source_hash_different_text="
        f"{_bool_token(comparison.same_source_hash_different_text)}",
        f"one_legal_state={_bool_token(comparison.one_legal_state)}",
        f"nonclaim={comparison.nonclaim}",
    )
    return "\n".join(lines)


def parse_address_json(payload: str) -> AddressSpec:
    """Parse address fields. This is not a path-spelling codec."""

    try:
        parsed: object = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise InclusionFailure("address_json_invalid", str(exc)) from exc
    obj = _object_dict(parsed, code="address_json_invalid", detail="address JSON must be an object")
    _expect_keys(obj, _ADDRESS_KEYS, code="address_json_invalid")
    root = _optional_str(obj["root"], code="address_json_invalid")
    if root == "":
        raise InclusionFailure("address_json_invalid", "root must be null or non-empty")
    return AddressSpec(
        path=_path_pairs(obj["path"], code="address_json_invalid"),
        root=root,
        ordinals=_ordinal_pairs(obj["ordinals"], code="address_json_invalid"),
        facet=_optional_str(obj["facet"], code="address_json_invalid"),
    )


def load_finnish_source(archive: Path, locator: str) -> bytes:
    """Read one archived Finnish document. Does not download."""

    if not archive.is_file():
        raise InclusionFailure(
            "archive_missing",
            f"{archive} is not present; refusing to download",
        )
    return _read_archive_bytes(archive, locator)


def finnish_statute_from_bytes(raw: bytes, locator: str) -> IRStatute:
    """Parse one Finnish statute XML document into ``IRStatute``."""

    from lawvm.finland.xml_statute import XMLStatute

    # Boundary: third-party XML parse plus the Finland IR adapter. The
    # diagnostic is source_parse_failed; the bytes are not repaired.
    try:
        wrapped = XMLStatute(raw)
    except Exception as exc:
        raise InclusionFailure(
            "source_parse_failed",
            f"{type(exc).__name__}: {exc}",
        ) from exc
    return IRStatute(
        statute_id=_statute_id_from_locator(locator),
        title=wrapped.title,
        body=wrapped.ir,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--locator", default=None)
    parser.add_argument("--archive", default=_ARCHIVE_RELATIVE)
    parser.add_argument("--address-json", default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--reproduce", type=Path, default=None)
    parser.add_argument("--compare", nargs=2, type=Path, default=None)
    parser.add_argument("--repo", type=Path, default=_REPO)
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except InclusionFailure as exc:
        print(f"failure={exc.code}")
        print(exc.detail)
        if exc.code in _NON_SELECTION:
            return 2
        if exc.code in _REPRODUCE_MISMATCH:
            return 3
        return 1


def _dispatch(args: argparse.Namespace) -> int:
    reproduce = args.reproduce
    compare = args.compare
    if reproduce is not None and compare is not None:
        raise InclusionFailure("usage", "pass only one of --reproduce or --compare")
    if reproduce is not None:
        if args.synthetic or args.locator or args.address_json or args.out is not None:
            raise InclusionFailure("usage", "--reproduce reads only the frozen record and --repo")
        reproduce_frozen(load_frozen(reproduce), repo=args.repo)
        print("reproduced=true")
        return 0
    if compare is not None:
        if args.synthetic or args.locator or args.address_json or args.out is not None:
            raise InclusionFailure("usage", "--compare reads only two frozen records and --repo")
        left_path, right_path = compare
        left = load_frozen(left_path)
        right = load_frozen(right_path)
        comparison = compare_frozen(left, right)
        if comparison.one_legal_state:
            raise InclusionFailure(
                "comparison_claimed_legal_state",
                "compare must not claim one legal state",
            )
        print(format_comparison(left, right, comparison))
        return 0
    if args.synthetic == bool(args.locator):
        raise InclusionFailure("usage", "pass exactly one of --synthetic or --locator")
    if not args.address_json:
        raise InclusionFailure("usage", "--address-json is required")
    spec = parse_address_json(args.address_json)
    if args.synthetic:
        statute = builtin_synthetic_statute()
        source = synthetic_fixture_bytes(statute)
        locator = BUILTIN_LOCATOR
        synthetic = True
        archive_relpath = None
    else:
        archive = _repo_file(args.repo, str(args.archive))
        source = load_finnish_source(archive, str(args.locator))
        statute = finnish_statute_from_bytes(source, str(args.locator))
        locator = str(args.locator)
        synthetic = False
        archive_relpath = str(args.archive)
    selection = select_address(statute, spec)
    if not selection.selected or selection.address is None or selection.text is None:
        queried_path = spec.path
        print(f"selection={selection.reason}")
        print("extracted_text=null")
        print(
            format_live_reference(
                work_locator=locator,
                path=queried_path,
                root=spec.root,
                ordinals=spec.ordinals,
                facet=spec.facet,
            )
        )
        print("frozen=not_written")
        raise InclusionFailure(selection.reason, "explicit non-selection; text was not invented")
    record = freeze_inclusion(
        statute=statute,
        spec=spec,
        source_bytes=source,
        work_locator=locator,
        synthetic=synthetic,
        archive_relpath=archive_relpath,
    )
    print("selection=selected")
    print(f"extracted_text={_dump(selection.text)}")
    print(
        format_live_reference(
            work_locator=locator,
            path=selection.address.path,
            root=selection.address.root,
            ordinals=selection.address.ordinals,
            facet=None if selection.address.special is None else selection.address.special.value,
        )
    )
    print(format_frozen_reference(record))
    if args.out is not None:
        write_frozen(args.out, record)
        print(f"wrote={args.out}")
    return 0


def _source_bytes(record: FrozenInclusion, *, repo: Path) -> bytes:
    if record.synthetic:
        if record.fixture_bytes_b64 is None:
            raise InclusionFailure("fixture_bytes_missing", "synthetic record has no fixture bytes")
        try:
            return base64.b64decode(record.fixture_bytes_b64, validate=True)
        except ValueError as exc:
            raise InclusionFailure("fixture_bytes_invalid", str(exc)) from exc
    if record.archive_relpath is None:
        raise InclusionFailure("archive_path_missing", "archive record has no archive path")
    archive = _repo_file(repo, record.archive_relpath)
    return load_finnish_source(archive, record.work_locator)


def _statute_from_source(record: FrozenInclusion, source: bytes) -> IRStatute:
    if record.synthetic:
        return statute_from_fixture_bytes(source)
    return finnish_statute_from_bytes(source, record.work_locator)


def _same_address(address: LegalAddress, record: FrozenInclusion) -> bool:
    facet = None if address.special is None else address.special.value
    return (
        address.path == record.address_path
        and address.root == record.address_root
        and address.ordinals == record.address_ordinals
        and facet == record.address_facet
    )


def _node_fixture(node: IRNode) -> dict[str, object]:
    if node.attrs:
        raise InclusionFailure(
            "fixture_attrs_unsupported",
            "synthetic fixture bytes do not carry IRNode attrs; refusing to drop them",
        )
    children: list[dict[str, object]] = [_node_fixture(child) for child in node.children]
    return {
        "kind": node.kind.value,
        "label": node.label,
        "text": node.text,
        "children": children,
    }


def _node_from_fixture(value: object) -> IRNode:
    obj = _object_dict(value, code="fixture_invalid", detail="fixture node must be an object")
    _expect_keys(obj, _NODE_KEYS, code="fixture_invalid")
    kind_text = _exact_str(obj["kind"], code="fixture_invalid")
    try:
        kind = IRNodeKind(kind_text)
    except ValueError as exc:
        raise InclusionFailure("fixture_invalid", f"unknown kind {kind_text!r}") from exc
    label = obj["label"]
    if label is not None and type(label) is not str:
        raise InclusionFailure("fixture_invalid", "label must be a string or null")
    children_raw = obj["children"]
    if type(children_raw) is not list:
        raise InclusionFailure("fixture_invalid", "children must be a list")
    return IRNode(
        kind=kind,
        label=label,
        text=_exact_str(obj["text"], code="fixture_invalid"),
        children=tuple(_node_from_fixture(child) for child in children_raw),
    )


def _read_archive_bytes(path: Path, locator: str) -> bytes:
    from farchive import Farchive

    # Boundary: archive container read. Missing files are archive_missing
    # before this runs; a container error is archive_unreadable.
    try:
        archive = Farchive(str(path), readonly=True)
    except Exception as exc:
        raise InclusionFailure(
            "archive_unreadable",
            f"{type(exc).__name__}: {exc}",
        ) from exc
    try:
        try:
            raw = archive.get(locator)
        except Exception as exc:
            raise InclusionFailure(
                "archive_unreadable",
                f"{type(exc).__name__}: {exc}",
            ) from exc
    finally:
        archive.close()
    if raw is None:
        raise InclusionFailure("locator_missing", locator)
    if not isinstance(raw, (bytes, bytearray)):
        raise InclusionFailure(
            "locator_payload_not_bytes",
            f"locator {locator} returned {type(raw).__name__}",
        )
    return bytes(raw)


def _repo_file(repo: Path, relative: str) -> Path:
    parts = Path(relative).parts
    if Path(relative).is_absolute() or ".." in parts:
        raise InclusionFailure("archive_path_invalid", relative)
    return repo / relative


def _statute_id_from_locator(locator: str) -> str:
    prefix = "finlex://sd/"
    suffix = "/fin/main.xml"
    if locator.startswith(prefix) and locator.endswith(suffix):
        return locator[len(prefix) : -len(suffix)]
    return locator


def _object_dict(value: object, *, code: str, detail: str) -> dict[str, object]:
    if type(value) is not dict:
        raise InclusionFailure(code, detail)
    items: dict[str, object] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise InclusionFailure(code, "JSON object keys must be strings")
        items[key] = item
    return items


def _expect_keys(obj: dict[str, object], keys: frozenset[str], *, code: str) -> None:
    found = set(obj)
    if found != keys:
        missing = sorted(keys - found)
        extra = sorted(found - keys)
        raise InclusionFailure(code, f"missing={missing} extra={extra}")


def _exact_str(value: object, *, code: str) -> str:
    if type(value) is not str:
        raise InclusionFailure(code, "expected a string")
    return value


def _exact_bool(value: object, *, code: str) -> bool:
    if type(value) is not bool:
        raise InclusionFailure(code, "expected a boolean")
    return value


def _exact_int(value: object, *, code: str) -> int:
    if type(value) is not int:
        raise InclusionFailure(code, "expected an integer")
    return value


def _optional_str(value: object, *, code: str) -> str | None:
    if value is None:
        return None
    return _exact_str(value, code=code)


def _string_list(value: object, *, code: str) -> list[str]:
    if type(value) is not list:
        raise InclusionFailure(code, "expected a list of strings")
    return [_exact_str(item, code=code) for item in value]


def _path_pairs(value: object, *, code: str) -> tuple[tuple[str, str], ...]:
    if type(value) is not list:
        raise InclusionFailure(code, "address path must be a list")
    pairs: list[tuple[str, str]] = []
    for item in value:
        if type(item) is not list or len(item) != 2:
            raise InclusionFailure(code, "address path elements must be [kind, label] pairs")
        kind = _exact_str(item[0], code=code)
        label = _exact_str(item[1], code=code)
        pairs.append((kind, label))
    return tuple(pairs)


def _ordinal_pairs(value: object, *, code: str) -> tuple[tuple[int, int], ...]:
    if type(value) is not list:
        raise InclusionFailure(code, "ordinals must be a list")
    pairs: list[tuple[int, int]] = []
    for item in value:
        if type(item) is not list or len(item) != 2:
            raise InclusionFailure(code, "ordinals must be [index, ordinal] pairs")
        pairs.append((_exact_int(item[0], code=code), _exact_int(item[1], code=code)))
    return tuple(pairs)


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _bool_token(value: bool) -> str:
    if value:
        return "true"
    return "false"


if __name__ == "__main__":
    raise SystemExit(main())
