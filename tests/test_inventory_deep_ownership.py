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

_NEGATIVE_FIXTURE = '''
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class CleanCarrier:
    items: tuple[str, ...] = ()
    tags: frozenset[str] = frozenset()
'''


def _categories(text: str) -> set[str]:
    sites = scan_source(text, path="<fixture>", module="fixture")
    return {site.category for site in sites}


def test_scanner_detects_mutable_nested_state_and_inert_dunder() -> None:
    categories = _categories(_POSITIVE_FIXTURE)
    assert "mutable_nested_field_type" in categories
    assert "mutable_default_factory" in categories
    assert "inert_protocol_dunder" in categories


def test_scanner_leaves_properly_frozen_carrier_unflagged() -> None:
    categories = _categories(_NEGATIVE_FIXTURE)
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
