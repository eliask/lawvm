"""Unit tests for the deep-ownership deep-ownership AST inventory."""

from pathlib import Path

from scripts.inventory_deep_ownership import scan_source

_POSITIVE_FIXTURE = '''
from dataclasses import dataclass, field

@dataclass(frozen=True, slots=True)
class BadCarrier:
    items: list[str] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.items)
'''

_BYTES_OWNED_FIXTURE = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class OwnedBytesCarrier:
    payload: bytes
'''

_BUFFER_ALIAS_FIXTURE = '''
from dataclasses import dataclass
import array
import mmap

@dataclass(frozen=True, slots=True)
class LiveBufferCarrier:
    view: memoryview
    buf: bytearray
    mm: mmap.mmap
    arr: array.array
'''

_NEGATIVE_FIXTURE = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class CleanCarrier:
    items: tuple[str, ...] = ()
    tags: frozenset[str] = frozenset()
'''

_CALLBACK_AMBIENT_FIXTURE = '''
from dataclasses import dataclass, field
import time

@dataclass(frozen=True, slots=True)
class AmbientFactoryCarrier:
    stamped: float = field(default_factory=lambda: time.time())
'''

_CALLBACK_CLOSURE_FIXTURE = '''
from dataclasses import dataclass, field

_shared: list[str] = []

def _mutating_factory() -> list[str]:
    _shared.append("x")
    return _shared

@dataclass(frozen=True, slots=True)
class ClosureFactoryCarrier:
    items: list[str] = field(default_factory=_mutating_factory)
'''

_CLASS_BODY_MUTABLE_FIXTURE = '''
class SharedMutableHelper:
    cache: dict[str, int] = {}
    items = []
    seen = {0}
    scratch = set()
'''

_NEGATIVE_CLASS_BODY_FIXTURE = '''
from dataclasses import dataclass, field

@dataclass(frozen=True, slots=True)
class OwnedDefaults:
    items: tuple[str, ...] = field(default_factory=tuple)
    tags: frozenset[str] = field(default_factory=frozenset)

class OperationalHelper:
    RANK = ("a", "b")
    EMPTY = frozenset()
'''


def _categories(text: str) -> set[str]:
    sites = scan_source(text, path="<fixture>", module="fixture")
    return {site.category for site in sites}


def _sites_by_category(text: str, category: str) -> list:
    return [
        site
        for site in scan_source(text, path="<fixture>", module="fixture")
        if site.category == category
    ]


def test_scanner_detects_mutable_nested_state_and_inert_dunder() -> None:
    categories = _categories(_POSITIVE_FIXTURE)
    assert "mutable_nested_field_type" in categories
    assert "mutable_default_factory" in categories
    assert "inert_protocol_dunder" in categories


def test_scanner_leaves_properly_frozen_carrier_unflagged() -> None:
    categories = _categories(_NEGATIVE_FIXTURE)
    assert categories == set()


def test_owned_immutable_bytes_annotation_is_not_mutable_debt() -> None:
    """PY-121: ``bytes`` is owned; LP-1 must not classify it as mutable root."""
    sites = scan_source(_BYTES_OWNED_FIXTURE, path="<fixture>", module="fixture")
    assert sites == []


def test_live_buffer_alias_annotations_are_flagged() -> None:
    """PY-121: memoryview/bytearray/mmap/array.array on frozen fields surface."""
    sites = _sites_by_category(_BUFFER_ALIAS_FIXTURE, "buffer_alias_field_type")
    names = {site.field_name for site in sites}
    assert names == {"view", "buf", "mm", "arr"}
    assert "mutable_nested_field_type" not in _categories(_BUFFER_ALIAS_FIXTURE)


def test_callback_ambient_lambda_default_factory_is_flagged() -> None:
    """Falsifier: ambient ``time.time()`` lambda factory must surface."""
    sites = _sites_by_category(_CALLBACK_AMBIENT_FIXTURE, "callback_default_factory")
    assert len(sites) == 1
    assert sites[0].field_name == "stamped"
    assert sites[0].detail == "lambda"
    assert "mutable_default_factory" not in _categories(_CALLBACK_AMBIENT_FIXTURE)


def test_callback_closure_mutating_function_factory_is_flagged() -> None:
    """Falsifier: named factory that mutates a closed-over list must surface."""
    sites = _sites_by_category(_CALLBACK_CLOSURE_FIXTURE, "callback_default_factory")
    assert len(sites) == 1
    assert sites[0].field_name == "items"
    assert sites[0].detail == "function_name:_mutating_factory"


def test_class_body_shared_mutable_defaults_are_flagged() -> None:
    sites = _sites_by_category(_CLASS_BODY_MUTABLE_FIXTURE, "class_body_mutable_default")
    names = {site.field_name for site in sites}
    assert names == {"cache", "items", "seen", "scratch"}
    details = {site.field_name: site.detail for site in sites}
    assert details["cache"] == "dict_literal"
    assert details["items"] == "list_literal"
    assert details["seen"] == "set_literal"
    assert details["scratch"] == "call:set"


def test_owned_factories_and_immutable_class_attrs_are_unflagged() -> None:
    categories = _categories(_NEGATIVE_CLASS_BODY_FIXTURE)
    assert categories == set()


def test_current_core_scan_is_parse_clean() -> None:
    root = Path(__file__).resolve().parents[1]
    core = root / "src/lawvm/core"
    failures = 0
    for path in core.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        try:
            compile(text, str(path), "exec")
        except SyntaxError:
            failures += 1
    assert failures == 0
