"""Per-file raw ``re`` ratchet.

Counts every reference to a regex-engine function of the standard ``re``
module in each file under ``src/lawvm`` (``core/regex_safety.py``, which owns
the bounded constructors, is exempt). The committed baseline
``tests/data/regex_ratchet_baseline.json`` holds the count per file. A file may
not exceed its baseline; when a file drops below it, the lower count must be
committed so the gain cannot be spent again. The counter is
``raw_re_site_lines`` in ``scripts/inventory_parser_smells.py``.
"""
import functools
import importlib.util
from pathlib import Path
from typing import Any

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_regex_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "inventory_parser_smells.py"
_REGENERATE = "uv run python scripts/inventory_parser_smells.py --update-baseline"


def _load_inventory_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "lawvm_inventory_parser_smells", _SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_INV = _load_inventory_module()


@functools.cache
def _live_counts() -> dict[str, int]:
    return _INV.scan_raw_re_counts(_REPO_ROOT)


def _increases(current: dict[str, int], baseline: dict[str, int]) -> list[str]:
    return [
        f"  {rel}: {n} raw re sites (baseline {baseline.get(rel, 0)})"
        for rel, n in sorted(current.items())
        if n > baseline.get(rel, 0)
    ]


def _decreases(current: dict[str, int], baseline: dict[str, int]) -> list[str]:
    return [
        f"  {rel}: now {current.get(rel, 0)} (baseline {n})"
        for rel, n in sorted(baseline.items())
        if current.get(rel, 0) < n
    ]


class TestRawReRatchet:
    def test_no_file_exceeds_its_baseline(self) -> None:
        over = _increases(_live_counts(), _INV.load_ratchet_baseline(_REPO_ROOT))
        if over:
            pytest.fail(
                "Raw `re` use grew:\n"
                + "\n".join(over)
                + "\n\nBuild the pattern with a lawvm.core.regex_safety constructor, "
                "or recognize the construction with the frontend grammar."
            )

    def test_lowered_counts_are_committed(self) -> None:
        under = _decreases(_live_counts(), _INV.load_ratchet_baseline(_REPO_ROOT))
        if under:
            pytest.fail(
                "Raw `re` use fell below the committed baseline; commit the lower "
                "counts:\n" + "\n".join(under) + f"\n\n  {_REGENERATE}"
            )

    def test_every_source_package_is_scanned(self) -> None:
        scanned = set(_INV.iter_scanned_files(_REPO_ROOT))
        packages = {
            p.name
            for p in (_REPO_ROOT / "src" / "lawvm").iterdir()
            if p.is_dir() and any(p.rglob("*.py"))
        }
        for name in (
            "japan", "korea", "poland", "switzerland", "eu", "open_law",
            "semantic", "ingest", "substrate", "tools", "finland",
            "uk_legislation", "estonia", "us_federal", "norway", "sweden",
            "new_zealand", "core",
        ):
            assert name in packages, f"src/lawvm/{name} is gone; update this list"
        unscanned = sorted(
            name
            for name in packages
            if not any(rel.startswith(f"src/lawvm/{name}/") for rel in scanned)
        )
        assert not unscanned, f"packages with no scanned file: {unscanned}"

    def test_constructor_owner_is_the_only_exempt_file(self) -> None:
        assert _INV.RAW_RE_EXEMPT_FILES == frozenset({"src/lawvm/core/regex_safety.py"})
        scanned = set(_INV.iter_scanned_files(_REPO_ROOT))
        every = {
            p.resolve().relative_to(_REPO_ROOT).as_posix()
            for p in (_REPO_ROOT / "src" / "lawvm").rglob("*.py")
        }
        assert every - scanned == {"src/lawvm/core/regex_safety.py"}


class TestRatchetTrips:
    """Seeded violations through the scan and the comparison the gate uses."""

    def _tree(self, tmp_path: Path, files: dict[str, str]) -> Path:
        for rel, text in files.items():
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp_path

    def test_added_raw_call_in_a_real_file_trips(self, tmp_path: Path) -> None:
        baseline = _INV.load_ratchet_baseline(_REPO_ROOT)
        rel = "src/lawvm/uk_legislation/nlp_parser.py"
        text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        root = self._tree(tmp_path, {rel: text + "\n_X = re.search('a', 'a')\n"})
        current = _INV.scan_raw_re_counts(root)
        assert current[rel] == baseline[rel] + 1
        assert _increases(current, baseline) == [
            f"  {rel}: {baseline[rel] + 1} raw re sites (baseline {baseline[rel]})"
        ]

    def test_new_file_with_raw_re_trips(self, tmp_path: Path) -> None:
        rel = "src/lawvm/korea/new_module.py"
        root = self._tree(tmp_path, {rel: "import re\nP = re.compile('x')\n"})
        assert _increases(_INV.scan_raw_re_counts(root), {}) == [
            f"  {rel}: 1 raw re sites (baseline 0)"
        ]

    def test_removed_site_must_be_committed(self, tmp_path: Path) -> None:
        rel = "src/lawvm/poland/m.py"
        root = self._tree(tmp_path, {rel: "import re\n"})
        assert _decreases(_INV.scan_raw_re_counts(root), {rel: 2}) == [
            f"  {rel}: now 0 (baseline 2)"
        ]

    def test_exempt_file_is_not_counted(self, tmp_path: Path) -> None:
        root = self._tree(
            tmp_path,
            {"src/lawvm/core/regex_safety.py": "import re\nP = re.compile('x')\n"},
        )
        assert _INV.scan_raw_re_counts(root) == {}

    def test_unparseable_file_fails_loud(self, tmp_path: Path) -> None:
        root = self._tree(
            tmp_path, {"src/lawvm/eu/broken.py": "def f(:\n    re.search('a', b)\n"}
        )
        with pytest.raises(SyntaxError):
            _INV.scan_raw_re_counts(root)


class TestRawReSiteLines:
    def _lines(self, text: str) -> list[int]:
        return _INV.raw_re_site_lines(text)

    def test_every_engine_function_counts(self) -> None:
        text = "import re\n" + "".join(
            f"re.{fn}('a', 'b')\n" for fn in sorted(_INV.RAW_RE_FUNCTIONS)
        )
        assert len(self._lines(text)) == len(_INV.RAW_RE_FUNCTIONS) == 10

    def test_module_alias_counts(self) -> None:
        text = "def f(s):\n    import re as _re\n    return _re.match('a', s)\n"
        assert self._lines(text) == [3]

    def test_imported_function_counts_at_each_use(self) -> None:
        text = (
            "from re import search as s, sub\n"
            "x = s('a', 'b')\ny = sub('a', '', 'b')\nz = s\n"
        )
        assert self._lines(text) == [2, 3, 4]

    def test_reference_without_call_counts(self) -> None:
        assert self._lines("import re\npats = list(map(re.compile, ['a']))\n") == [2]

    def test_one_site_per_reference_on_a_line(self) -> None:
        assert self._lines("import re\nx = re.sub('a', '', re.sub('b', '', s))\n") == [2, 2]

    def test_non_engine_attributes_do_not_count(self) -> None:
        text = (
            "import re\n"
            "x = re.escape(s)\n"
            "f = re.IGNORECASE | re.DOTALL\n"
            "def g(p: re.Pattern[str]) -> re.Match[str] | None: ...\n"
            "try:\n    pass\nexcept re.error:\n    pass\n"
        )
        assert self._lines(text) == []

    def test_compiled_pattern_method_calls_do_not_count(self) -> None:
        text = (
            "import re\n_X_RE = re.compile('a')\n"
            "y = _X_RE.search(s)\nz = _X_RE.sub('', s)\n"
        )
        assert self._lines(text) == [2]

    def test_safe_constructor_does_not_count(self) -> None:
        text = (
            "from lawvm.core.regex_safety import compile_classifier_regex\n"
            "_X = compile_classifier_regex(r'a+b')\n"
        )
        assert self._lines(text) == []

    def test_comments_and_strings_do_not_count(self) -> None:
        text = "import re\n# re.search('a', b)\ns = \"re.compile('x')\"\n"
        assert self._lines(text) == []

    def test_other_receivers_do_not_count(self) -> None:
        text = "import ast\nx = obj.search('a', b)\nz = ast.compile\ny = obj.research.search(b)\n"
        assert self._lines(text) == []

    def test_regex_module_counts_under_any_name(self) -> None:
        assert self._lines("import regex\nx = regex.search('a', b)\n") == [2]
        assert self._lines("import regex as re\nx = re.compile('a')\n") == [2]

    def test_scanner_counts(self) -> None:
        assert self._lines("import re\ns = re.Scanner([])\n") == [2]

    def test_re_reexported_by_another_module_counts(self) -> None:
        text = "from lawvm.core.regex_safety import re as r\nx = r.search('a', b)\n"
        assert self._lines(text) == [2]

    def test_attribute_chain_to_re_counts(self) -> None:
        text = "from lawvm.core import regex_safety\nx = regex_safety.re.compile('a')\n"
        assert self._lines(text) == [2]

    def test_rebound_module_and_function_count(self) -> None:
        text = (
            "import re\nR = re\nS = R\nx = S.compile('a')\n"
            "f = re.search\ny = f('a', b)\n"
        )
        # line 5 is the re.search reference that f rebinds; 6 is the use of f.
        assert self._lines(text) == [4, 5, 6]

    def test_parameter_shadowing_an_imported_name_does_not_count(self) -> None:
        text = (
            "import re\nfrom re import search\n"
            "def f(search, re):\n    return search(re.compile)\n"
            "def g(s):\n    return search('a', s)\n"
        )
        assert self._lines(text) == [6]

    def test_local_binding_shadows_module_name(self) -> None:
        text = "import re\ndef f(x):\n    re = x\n    return re.search(1)\n"
        assert self._lines(text) == []

    def test_comprehension_binding_shadows_only_its_own_scope(self) -> None:
        text = (
            "import re\n"
            "def f(local):\n"
            "    pattern = re.compile('a')\n"
            "    others = [re.search('b') for re in local]\n"
            "    own = [entry for re in re.finditer('d', local) for entry in re]\n"
            "    return re.search('c', local)\n"
        )
        assert self._lines(text) == [3, 5, 6]

    def test_lexical_aliases_do_not_export_to_sibling_scopes(self) -> None:
        text = (
            "import re\n"
            "def first():\n"
            "    operator = re\n"
            "    return lambda: operator.compile('a')\n"
            "def second(operator):\n"
            "    return operator.compile('file')\n"
            "def third():\n"
            "    import some_other_module as operator\n"
            "    return operator.compile('file')\n"
        )
        assert self._lines(text) == [4]

    def test_class_body_can_read_the_global_before_its_binding(self) -> None:
        text = (
            "import re\n"
            "class Example:\n"
            "    p = re.compile('x')\n"
            "    re = object()\n"
            "    import re as internal\n"
            "    q = internal.compile('y')\n"
            "    def use(self, internal):\n"
            "        return internal.compile('file')\n"
        )
        assert self._lines(text) == [3, 6]

    def test_global_lookup_uses_module_owner(self) -> None:
        text = (
            "import re\n"
            "def outer(re):\n"
            "    def use_global():\n"
            "        global re\n"
            "        return re.compile('a')\n"
            "    return (re.compile('file'), use_global)\n"
        )
        assert self._lines(text) == [5]

    @pytest.mark.parametrize(
        "text",
        [
            "from re import *\n",
            "import importlib\nm = importlib.import_module('re')\n",
            "m = __import__('regex')\n",
            "def expose():\n    global rf\n    import re as rf\n"
            "def use():\n    return rf.match('x', 'x')\nexpose()\nuse()\n",
            "import re\ndef expose():\n    global rf\n    alias = re\n    rf = alias\n",
            "import re\ndef f():\n    rf = None\n"
            "    def expose():\n        nonlocal rf\n        rf = re.search\n",
            "from importlib import import_module as acquire\nr = acquire('re')\nr.compile('a')\n",
            "import importlib as lib\nacquire = lib.import_module\nr = acquire(name='regex')\n",
            "from builtins import __import__ as acquire\nr = acquire('re')\n",
            "import re as raw\nfrom builtins import getattr as get\nr = get(raw, 'compile')\n",
            "import re\nf = getattr(re, 'compile')\n",
        ],
    )
    def test_uncountable_constructions_fail_loud(self, text: str) -> None:
        with pytest.raises(_INV.UncountableRawReUse):
            self._lines(text)

    def test_dynamic_import_of_other_modules_is_allowed(self) -> None:
        assert self._lines("import importlib\nm = importlib.import_module('json')\n") == []
        assert self._lines(
            "from importlib import import_module as acquire\nm = acquire('json')\n"
        ) == []
        assert self._lines(
            "from importlib import import_module as acquire\n"
            "def local(acquire):\n    return acquire('re')\n"
        ) == []
