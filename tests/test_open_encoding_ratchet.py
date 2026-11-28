"""Monotone explicit-encoding ratchet for ``open()`` / ``Path.open()``.

Text-mode ``open(...)`` and ``Path.open(...)`` calls under ``src/lawvm`` must
pass ``encoding=...`` unless the mode is binary (any mode string containing
``b``, positional or keyword).

Hard-zero under ``src/lawvm/core`` once residual debt is burned. The rest of
``src/lawvm`` uses a declining per-file baseline in
``tests/data/open_encoding_ratchet_baseline.json``.

Regenerate baseline::

    uv run python tests/test_open_encoding_ratchet.py --update-baseline
"""

import functools
import ast
import json
from pathlib import Path
from typing import TypedDict

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_open_encoding_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/open_encoding_ratchet_baseline.json"
_CORE_ROOT = "src/lawvm/core"
_LAWVM_ROOT = "src/lawvm"


class OpenEncodingHit(TypedDict):
    file: str
    line: int


def _mode_strings(node: ast.Call) -> list[str]:
    modes: list[str] = []
    for keyword in node.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            if isinstance(keyword.value.value, str):
                modes.append(keyword.value.value)
    for arg in node.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            if any(ch in arg.value for ch in "rwa+bx"):
                modes.append(arg.value)
    return modes


def _has_encoding_kwarg(node: ast.Call) -> bool:
    return any(keyword.arg == "encoding" for keyword in node.keywords if keyword.arg)


def _is_binary_open(node: ast.Call) -> bool:
    return any("b" in mode for mode in _mode_strings(node))


_NON_FILE_OPEN_ROOTS = frozenset(
    {
        "pdfplumber",
        "Image",
        "PIL",
        "pillow",
        "ZipFile",
        "os",
        "tarfile",
        "gzip",
        "bz2",
        "lzma",
        "zipfile",
        "transport",
    }
)


def _expr_root_name(node: ast.expr) -> str | None:
    cur: ast.expr = node
    while True:
        if isinstance(cur, ast.Name):
            return cur.id
        if isinstance(cur, ast.Attribute):
            cur = cur.value
            continue
        if isinstance(cur, ast.Call):
            cur = cur.func
            continue
        if isinstance(cur, ast.Subscript):
            cur = cur.value
            continue
        return None


def _looks_like_filesystem_open_receiver(node: ast.expr) -> bool:
    """Heuristic: Path / *path* names are filesystem opens; ZipFile handles are not."""
    if isinstance(node, ast.Call):
        root = _expr_root_name(node.func)
        return root == "Path"
    root = _expr_root_name(node)
    if root is None:
        return False
    if root == "Path":
        return True
    lowered = root.lower()
    return lowered == "path" or lowered.endswith("_path") or lowered.endswith("path")


def _is_open_call(node: ast.Call) -> bool:
    """True for builtin ``open`` / filesystem ``Path.open``-shaped calls only."""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "open"
    if isinstance(func, ast.Attribute) and func.attr == "open":
        root = _expr_root_name(func.value)
        if root in _NON_FILE_OPEN_ROOTS:
            return False
        return _looks_like_filesystem_open_receiver(func.value)
    return False


def scan_open_encoding_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[OpenEncodingHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[OpenEncodingHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_open_call(node):
            if not _has_encoding_kwarg(node) and not _is_binary_open(node):
                hits.append({"file": rel_path, "line": node.lineno})
    return hits


def _scan_tree(repo_root: Path, scan_root: str) -> list[OpenEncodingHit]:
    hits: list[OpenEncodingHit] = []
    root = repo_root / scan_root
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        hits.extend(
            scan_open_encoding_source(path.read_text(encoding="utf-8"), rel_path=rel)
        )
    return hits


def scan_core_open_encoding(repo_root: Path) -> list[OpenEncodingHit]:
    return _scan_tree(repo_root, _CORE_ROOT)


def scan_lawvm_open_encoding(repo_root: Path) -> list[OpenEncodingHit]:
    return _scan_tree(repo_root, _LAWVM_ROOT)


def _per_file_counts(hits: list[OpenEncodingHit]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _non_core_counts(all_counts: dict[str, int]) -> dict[str, int]:
    prefix = f"{_CORE_ROOT}/"
    return {rel: count for rel, count in all_counts.items() if not rel.startswith(prefix)}


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing open-encoding baseline at {path}. Generate with "
        "`uv run python tests/test_open_encoding_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["open_encoding_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


@functools.cache
def _lawvm_open_encoding_hits() -> list[OpenEncodingHit]:
    return scan_lawvm_open_encoding(_REPO_ROOT)


class TestOpenEncodingCoreHardZero:
    def test_core_has_zero_text_opens_without_encoding(self) -> None:
        hits = scan_core_open_encoding(_REPO_ROOT)
        if hits:
            lines = [
                f"  {hit['file']}:{hit['line']}"
                for hit in sorted(hits, key=lambda h: (h["file"], h["line"]))
            ]
            pytest.fail(
                "\n[OPEN ENCODING] Text-mode open() without encoding= in core "
                f"({len(hits)} hit(s)):\n"
                + "\n".join(lines)
                + "\n\nPass encoding='utf-8' (or another explicit encoding) or use "
                "a binary mode containing 'b'."
            )


class TestOpenEncodingLawvmRatchet:
    def test_no_new_non_core_open_without_encoding(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _non_core_counts(_per_file_counts(_lawvm_open_encoding_hits()))
        increases = [
            f"  {rel}: {count} hit(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[OPEN ENCODING] NEW text-mode open() without encoding=:\n"
                + "\n".join(increases)
                + "\n\nAdd encoding='utf-8' or use binary mode."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _non_core_counts(_per_file_counts(_lawvm_open_encoding_hits()))
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[OPEN ENCODING] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_open_encoding_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _non_core_counts(_per_file_counts(_lawvm_open_encoding_hits()))
        total = baseline["total_open_encoding_hits"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestOpenEncodingGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def test_text_open_without_encoding_is_flagged(self) -> None:
        hits = scan_open_encoding_source("open('x.txt')\n", rel_path=self._F)
        assert hits == [{"file": self._F, "line": 1}]

    def test_text_open_with_mode_kwarg_without_encoding_is_flagged(self) -> None:
        hits = scan_open_encoding_source(
            "open('x.txt', mode='r')\n",
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1}]

    def test_text_open_with_encoding_is_allowed(self) -> None:
        hits = scan_open_encoding_source(
            "open('x.txt', encoding='utf-8')\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_binary_open_is_allowed(self) -> None:
        hits = scan_open_encoding_source("open('x.bin', 'rb')\n", rel_path=self._F)
        assert hits == []

    def test_binary_mode_kwarg_open_is_allowed(self) -> None:
        hits = scan_open_encoding_source(
            "open('x.bin', mode='rb')\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_write_binary_mode_open_is_allowed(self) -> None:
        hits = scan_open_encoding_source("open('x.bin', 'wb')\n", rel_path=self._F)
        assert hits == []

    def test_path_constructor_open_text_without_encoding_is_flagged(self) -> None:
        hits = scan_open_encoding_source(
            "Path('x.txt').open()\n",
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1}]

    def test_path_open_with_encoding_is_allowed(self) -> None:
        hits = scan_open_encoding_source(
            "path.open('r', encoding='utf-8')\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_path_open_binary_mode_is_allowed(self) -> None:
        hits = scan_open_encoding_source(
            "lock_path.open('a+b')\n",
            rel_path="src/lawvm/core/stage_artifact_store.py",
        )
        assert hits == []

    def test_path_open_text_without_encoding_is_flagged(self) -> None:
        hits = scan_open_encoding_source("path.open('r')\n", rel_path=self._F)
        assert hits == [{"file": self._F, "line": 1}]

    def test_dynamic_mode_open_is_flagged_conservatively(self) -> None:
        """Conservative FP: unknown mode cannot prove binary, so text-open rule fires."""
        hits = scan_open_encoding_source(
            "open(path, mode)\n",
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1}]

    def test_library_open_is_not_flagged(self) -> None:
        hits = scan_open_encoding_source(
            "pdfplumber.open('x.pdf')\n"
            "Image.open('x.png')\n"
            "pillow.open(buf)\n"
            "ZipFile.open(name)\n"
            "zf.open(info, 'r')\n"
            "os.open(path, flags)\n"
            "self._transport.open(url)\n",
            rel_path=self._F,
        )
        assert hits == []


def _update_baseline() -> None:
    all_counts = _per_file_counts(_lawvm_open_encoding_hits())
    non_core = _non_core_counts(all_counts)
    payload = {
        "_doc": (
            "Monotone open-without-encoding ratchet for src/lawvm outside core. "
            "Core is hard-zero in TestOpenEncodingCoreHardZero. Per-file counts may "
            "only fall. Regenerate: uv run python tests/test_open_encoding_ratchet.py "
            "--update-baseline"
        ),
        "open_encoding_counts": non_core,
        "total_open_encoding_hits": sum(non_core.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_open_encoding_hits']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        all_hits = scan_lawvm_open_encoding(_REPO_ROOT)
        print(
            json.dumps(
                {
                    "core": _per_file_counts(scan_core_open_encoding(_REPO_ROOT)),
                    "non_core": _non_core_counts(_per_file_counts(all_hits)),
                },
                indent=2,
            )
        )
