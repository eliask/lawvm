"""AST-scan no-leak test: Finnish drafting/publisher language stays out of the kernel.

``core/ctsf.py`` used to elide the Finlex former-wording banner and the
label-redundant momentti / digit-item ordinal, and ``xml_ingest.py`` used to
veto a numbered-item continuation merge on the Finnish sentencing predicate.
Those facts now live in ``lawvm.finland.ctsf_fi_rules`` and
``lawvm.finland.ingest_continuation_veto``; the kernel takes them as injected
callables.  A re-introduced phrase literal would compile and pass every
behaviour test, so this scan is the check that holds the boundary.
"""

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src" / "lawvm"

_SCANNED: tuple[Path, ...] = (
    *sorted((_SRC / "core").rglob("*.py")),
    _SRC / "xml_ingest.py",
)

# Lower-cased fragments; any string constant (docstrings included) containing
# one of these in a scanned file is a leak.
_FORBIDDEN_FRAGMENTS: tuple[str, ...] = (
    "aiempi sanamuoto",
    "tuomittava",
)

_FORBIDDEN_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "_AIEMPI_SANAMUOTO_MARKER_RE",
        "_MOMENTTI_ORDINAL_PREFIX_RE",
        "_DIGIT_ITEM_PREFIX_RE",
        "_SENTENCING_START_RE",
        "FI_CTSF_WORDING_ELISIONS",
        "fi_numbered_item_continuation_veto",
    }
)


def _offences(path: Path, root: Path = _SRC) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.lower()
            found.extend(
                f"{path.relative_to(root)}:{getattr(node, 'lineno', 0)}: string contains {frag!r}"
                for frag in _FORBIDDEN_FRAGMENTS
                if frag in lowered
            )
        name = (
            node.id
            if isinstance(node, ast.Name)
            else node.attr
            if isinstance(node, ast.Attribute)
            else None
        )
        if name in _FORBIDDEN_IDENTIFIERS:
            found.append(
                f"{path.relative_to(root)}:{getattr(node, 'lineno', 0)}: identifier {name!r}"
            )
    return found


def test_scanned_population_is_live() -> None:
    assert _SRC / "core" / "ctsf.py" in _SCANNED
    assert all(path.is_file() for path in _SCANNED)


def test_kernel_carries_no_fi_editorial_language() -> None:
    offences = [line for path in _SCANNED for line in _offences(path)]
    assert offences == [], (
        "Finnish drafting/publisher language re-entered the kernel (AGENTS.md §2.3); "
        "move it to lawvm/finland/ and inject it: " + "; ".join(offences)
    )


def test_scan_detects_a_planted_leak(tmp_path: Path) -> None:
    copy = tmp_path / "ctsf.py"
    copy.write_text(
        (_SRC / "core" / "ctsf.py").read_text(encoding="utf-8")
        + '\n_SENTENCING_START_RE = "on tuomittava"\n',
        encoding="utf-8",
    )
    offences = _offences(copy, tmp_path)
    assert len(offences) == 2
    assert any("identifier '_SENTENCING_START_RE'" in line for line in offences)
    assert any("'tuomittava'" in line for line in offences)
