"""Monotone frozen-residue structural-sensor ratchet.

Frozen-residue structural sensors are gated as failing assertions at a frozen
baseline.* The §45 enforcement gate (2) names four recurring per-op-parse smell
shapes that the parser-smell inventory has long surfaced as PROSE (inventory
categories) but never WIRED as a gate. This ratchet flips them to enforcement:
each category's per-file count is frozen at a committed baseline that may only
FALL. A NEW occurrence of any of the four shapes trips CI.

The four categories (all AST-based, over the scanned semantic-plane core/finland
files — the regex-ratchet scan set, source/lexer/owning-parser/diagnostic
preclears excluded):

  * ``per_op_fstring_regex`` — an f-string is the PATTERN arg of a regex call
    inside a function body (``re.compile(f"...")`` / ``re.finditer(f"...", x)``).
    A per-op f-string-built pattern bakes a value into the regex at call time (the
    per-op recompile smell); it should be a module constant or built once per
    value by a cached ``compile_classifier_regex`` builder. A call at module or
    class scope runs once at import and is not counted.
  * ``multi_finditer_same_src`` — 2+ ``.finditer(<same-name>)`` over the SAME
    searched-string name that can run in one call of a function (multi-pass scan
    over one source → span-ownership smell). Alternative arms of one
    ``if``/``match``, or an arm split off by an early ``return``, are one pass.
  * ``span_overlap_dedup`` — a function that both compares span endpoints
    (``.start``/``.end``/``.span``) AND keeps a ``seen``/``used``/``dedup`` set
    (the ad-hoc span-overlap-dedup shape that should be a typed coverage account).
  * ``clause_boundary_dup`` — rule-of-three: the SAME clause-boundary regex literal
    repeated verbatim 3+ times in one file (the missing-abstraction signal).

HONESTY (the generator's stopping rule)
=======================================
This is IMPL-at-frozen-baseline, NOT clean-at-0. The current tree carries 264
occurrences of frozen structural debt (per_op_fstring_regex 163,
multi_finditer_same_src 85, clause_boundary_dup 13, span_overlap_dedup 3).
The committed monotone baseline is 256; the 8 pre-existing over-baseline
occurrences are recorded in the expiring frontier fixture, which names each
remaining site and why it needs its parser owner, rather than hidden by
raising that baseline. The ratchet's job is to FENCE both quantities: the baseline may
only fall, and the reviewed frontier may not grow. Each category is a
STRUCTURAL sensor (a shape), not a semantic proof — a near-duplicate clause
boundary differing by one char is NOT caught (verbatim-repeat only), and the
span/dedup sensor is a co-occurrence heuristic, not a dataflow proof. The lock
is "no NEW frozen-residue shape without a conscious baseline bump or an exact,
expiring frontier review".
"""
import ast
import functools
import importlib.util
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_frozen_residue_sensors_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "inventory_parser_smells.py"
_FRONTIER_PATH = _REPO_ROOT / "tests" / "data" / "frozen_residue_sensor_frontier.json"

_CATEGORIES = (
    "per_op_fstring_regex",
    "multi_finditer_same_src",
    "span_overlap_dedup",
    "clause_boundary_dup",
)

def _load_inventory_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "lawvm_inventory_parser_smells_fw08", _SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_INV = _load_inventory_module()


@functools.cache
def _live_state() -> dict[str, Any]:
    """One full-tree scan per test module; the tests only read it."""
    return _INV.scan_frozen_residue_sensors(_REPO_ROOT)


def _load_baseline() -> dict[str, Any]:
    path = _REPO_ROOT / _INV.FROZEN_RESIDUE_SENSOR_BASELINE_PATH
    assert path.exists(), (
        f"Missing frozen-residue baseline at {path}. Generate it with "
        "`uv run python scripts/inventory_parser_smells.py "
        "--update-frozen-residue-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _load_frontier() -> dict[str, Any]:
    assert _FRONTIER_PATH.exists(), (
        f"Missing the reviewed frozen-residue frontier at {_FRONTIER_PATH}. The frontier "
        "is an explicit, expiring record of pre-existing over-baseline sites."
    )
    return json.loads(_FRONTIER_PATH.read_text(encoding="utf-8"))


def _overages(
    baseline: dict[str, Any], state: dict[str, Any]
) -> dict[str, dict[str, int]]:
    """Return every live per-file count above the committed baseline."""
    overages: dict[str, dict[str, int]] = {}
    baseline_categories = baseline["category_counts"]
    state_categories = state["category_counts"]
    for cat in _CATEGORIES:
        base_files: dict[str, int] = baseline_categories.get(cat, {})
        cur_files: dict[str, int] = state_categories.get(cat, {})
        overages[cat] = {
            rel: count
            for rel, count in sorted(cur_files.items())
            if count > base_files.get(rel, 0)
        }
    return overages


def _frontier_violations(
    baseline: dict[str, Any],
    state: dict[str, Any],
    frontier: dict[str, Any],
) -> list[str]:
    """Find live counts that exceed the baseline or their reviewed ceiling."""
    violations: list[str] = []
    baseline_categories = baseline["category_counts"]
    frontier_categories = frontier["category_counts"]
    state_categories = state["category_counts"]
    for cat in _CATEGORIES:
        base_files: dict[str, int] = baseline_categories.get(cat, {})
        frontier_files: dict[str, int] = frontier_categories.get(cat, {})
        cur_files: dict[str, int] = state_categories.get(cat, {})
        for rel, count in sorted(cur_files.items()):
            allowed = frontier_files.get(rel, base_files.get(rel, 0))
            if count > allowed:
                violations.append(
                    f"  [{cat}] {rel}: {count} (ceiling {allowed}, "
                    f"+{count - allowed})"
                )
    return violations


def _assert_within_reviewed_frontier(
    baseline: dict[str, Any],
    state: dict[str, Any],
    frontier: dict[str, Any],
) -> None:
    violations = _frontier_violations(baseline, state, frontier)
    assert not violations, (
        "\n[FROZEN RESIDUE] live structural-sensor count exceeded the "
        "committed baseline or its reviewed frontier:\n"
        + "\n".join(violations)
        + "\n\nRemove the smell, lower the monotone baseline after a reduction, or "
        "record an exact expiring frontier review."
    )


# ---------------------------------------------------------------------------
# The monotone ratchet
# ---------------------------------------------------------------------------


class TestFrozenResidueSensorsRatchet:
    def test_no_new_frozen_residue_site(self) -> None:
        baseline = _load_baseline()
        state = _live_state()
        _assert_within_reviewed_frontier(baseline, state, _load_frontier())

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        state = _live_state()
        decreases: list[str] = []
        for cat in _CATEGORIES:
            base_files: dict[str, int] = baseline["category_counts"].get(cat, {})
            cur_files: dict[str, int] = state["category_counts"].get(cat, {})
            for rel, allowed in sorted(base_files.items()):
                count = cur_files.get(rel, 0)
                if count < allowed:
                    decreases.append(
                        f"  [{cat}] {rel}: now {count} (baseline {allowed}, "
                        f"-{allowed - count})"
                    )
        if decreases:
            pytest.fail(
                "\n[FROZEN RESIDUE] A sensor count DROPPED — lower the "
                "baseline to lock the gain in:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python scripts/inventory_parser_smells.py "
                "--update-frozen-residue-baseline\n(the baseline is a one-way "
                "ratchet)."
            )

    def test_totals_consistent_with_per_file(self) -> None:
        baseline = _load_baseline()
        for cat in _CATEGORIES:
            files: dict[str, int] = baseline["category_counts"].get(cat, {})
            assert baseline["totals"][cat] == sum(files.values()), cat
        assert baseline["grand_total"] == sum(baseline["totals"].values())

    def test_live_tree_at_or_below_baseline(self) -> None:
        """Observation-only census: expose the intentional baseline frontier.

        The monotone baseline remains lower than the live tree.  This assertion
        keeps every over-baseline row visible in the reviewed frontier fixture;
        the strict enforcement is the adjacent reviewed-ceiling test.
        """
        baseline = _load_baseline()
        state = _live_state()
        frontier = _load_frontier()
        assert _overages(baseline, state) == frontier["category_counts"]

    def test_live_tree_at_or_below_reviewed_frontier(self) -> None:
        """Strict live-tree gate: reviewed debt may not grow silently."""
        baseline = _load_baseline()
        state = _live_state()
        _assert_within_reviewed_frontier(baseline, state, _load_frontier())

    def test_reviewed_frontier_accounting_is_explicit(self) -> None:
        """Every ceiling row is above baseline and its delta is accounted for."""
        baseline = _load_baseline()
        frontier = _load_frontier()
        recorded = frontier["category_counts"]
        assert frontier["schema_id"] == "lawvm.frozen_residue_sensor_frontier"
        assert frontier["schema_version"] == 1
        assert frontier["owner"]
        assert frontier["source_record"]
        reviewed_on = date.fromisoformat(frontier["reviewed_on"])
        expires_on = date.fromisoformat(frontier["expires_on"])
        assert reviewed_on <= expires_on
        assert expires_on >= date.today(), "the reviewed frontier has expired"
        assert set(recorded) == set(_CATEGORIES)
        delta_totals: dict[str, int] = {}
        for cat in _CATEGORIES:
            base_files: dict[str, int] = baseline["category_counts"].get(cat, {})
            frontier_files: dict[str, int] = recorded.get(cat, {})
            for rel, ceiling in frontier_files.items():
                assert ceiling > base_files.get(rel, 0), (
                    f"frontier row {cat}:{rel} must be strictly above its "
                    "monotone baseline"
                )
            delta_totals[cat] = sum(
                ceiling - base_files.get(rel, 0)
                for rel, ceiling in frontier_files.items()
            )
        assert delta_totals == frontier["over_baseline_totals"]
        assert frontier["grand_total"] == sum(delta_totals.values())

    def test_scan_is_not_blind(self) -> None:
        """Liveness: the sensors observe real debt; a zero grand total would mean
        the visitor stopped seeing the shapes (vacuously green)."""
        state = _live_state()
        assert state["grand_total"] > 0


# ---------------------------------------------------------------------------
# Guard-liveness / trip-proofs: synthetic inputs through the real scan helpers.
# ---------------------------------------------------------------------------


class TestFrozenResidueGuardLiveness:
    # ---- per_op_fstring_regex ----

    def test_new_site_fails_strict_frontier_through_production_scan(
        self, tmp_path: Path
    ) -> None:
        """A synthetic live-tree hit must trip the same strict gate as CI."""
        source_root = tmp_path / "src" / "lawvm" / "core"
        source_root.mkdir(parents=True)
        (source_root / "probe.py").write_text(
            "import re\n"
            "def probe(value: str):\n"
            "    return re.compile(f'{value}')\n",
            encoding="utf-8",
        )
        state = _INV.scan_frozen_residue_sensors(tmp_path)
        assert state["category_counts"]["per_op_fstring_regex"] == {
            "src/lawvm/core/probe.py": 1
        }
        empty = {"category_counts": {cat: {} for cat in _CATEGORIES}}
        with pytest.raises(AssertionError, match="exceeded"):
            _assert_within_reviewed_frontier(empty, state, empty)

    def test_fstring_pattern_in_re_compile_is_flagged(self) -> None:
        tree = ast.parse('import re\ndef f(x):\n    return re.compile(f"a{x}b")\n')
        assert len(_INV._fw08_per_op_fstring_regex(tree)) == 1

    def test_fstring_pattern_in_re_search_is_flagged(self) -> None:
        tree = ast.parse('import re\ndef f(tok, text):\n    return re.search(f"{tok}", text)\n')
        assert len(_INV._fw08_per_op_fstring_regex(tree)) == 1

    def test_fstring_pattern_in_nested_function_and_lambda_is_flagged(self) -> None:
        src = (
            "import re\n"
            "def outer(x):\n"
            "    def inner(y):\n"
            "        return re.compile(f'{y}')\n"
            "    return lambda z: re.search(f'{z}', x)\n"
        )
        assert _INV._fw08_per_op_fstring_regex(ast.parse(src)) == [4, 5]

    def test_fstring_pattern_at_module_or_class_scope_is_not_flagged(self) -> None:
        # Evaluated once at import: a constant composed from other constants,
        # which is the remedy the sensor asks for, not a per-operation pattern.
        src = (
            "import re\n"
            "WORDS = 'a|b'\n"
            "WORDS_RE = re.compile(f'(?:{WORDS})')\n"
            "class C:\n"
            "    PAT = re.compile(f'{WORDS}x')\n"
        )
        assert _INV._fw08_per_op_fstring_regex(ast.parse(src)) == []

    def test_fstring_pattern_in_function_default_or_decorator_is_not_flagged(self) -> None:
        # A default value and a decorator run at definition time, not per call.
        src = (
            "import re\n"
            "WORDS = 'a|b'\n"
            "def f(pat=re.compile(f'{WORDS}')):\n"
            "    return pat\n"
            "@dec(re.compile(f'{WORDS}'))\n"
            "def g():\n"
            "    return 1\n"
        )
        assert _INV._fw08_per_op_fstring_regex(ast.parse(src)) == []

    def test_fstring_in_cached_builder_through_compile_classifier_is_not_flagged(self) -> None:
        src = (
            "def build(label):\n"
            "    return compile_classifier_regex(f'{label}', classifier_id='x')\n"
        )
        assert _INV._fw08_per_op_fstring_regex(ast.parse(src)) == []

    def test_constant_pattern_is_not_flagged(self) -> None:
        tree = ast.parse('import re\nr = re.compile(r"a+b")\n')
        assert _INV._fw08_per_op_fstring_regex(tree) == []

    def test_fstring_mention_in_comment_is_not_flagged(self) -> None:
        tree = ast.parse('x = 1  # re.compile(f"...") would be a smell\n')
        assert _INV._fw08_per_op_fstring_regex(tree) == []

    # ---- multi_finditer_same_src ----

    def test_two_finditer_same_name_flags_second(self) -> None:
        src = (
            "def f(text):\n"
            "    a = PAT1_RE.finditer(text)\n"
            "    b = PAT2_RE.finditer(text)\n"
            "    return a, b\n"
        )
        tree = ast.parse(src)
        assert len(_INV._fw08_multi_finditer_same_source(tree)) == 1

    def test_finditer_distinct_names_not_flagged(self) -> None:
        src = (
            "def f(a, b):\n"
            "    x = PAT_RE.finditer(a)\n"
            "    y = PAT_RE.finditer(b)\n"
            "    return x, y\n"
        )
        tree = ast.parse(src)
        assert _INV._fw08_multi_finditer_same_source(tree) == []

    def test_finditer_in_alternative_if_arms_is_one_pass(self) -> None:
        src = (
            "def f(text, flag):\n"
            "    if flag:\n"
            "        return list(A_RE.finditer(text))\n"
            "    else:\n"
            "        return list(B_RE.finditer(text))\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == []

    def test_finditer_after_early_return_is_alternative_to_it(self) -> None:
        src = (
            "def f(text, flag):\n"
            "    if flag:\n"
            "        return list(A_RE.finditer(text))\n"
            "    return list(B_RE.finditer(text))\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == []

    def test_finditer_in_conditional_expression_arms_is_one_pass(self) -> None:
        src = (
            "def f(text, flag):\n"
            "    return A_RE.finditer(text) if flag else B_RE.finditer(text)\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == []

    def test_finditer_in_match_cases_is_one_pass(self) -> None:
        src = (
            "def f(text, kind):\n"
            "    match kind:\n"
            "        case 1:\n"
            "            return A_RE.finditer(text)\n"
            "        case _:\n"
            "            return B_RE.finditer(text)\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == []

    def test_finditer_in_if_without_early_exit_is_still_two_passes(self) -> None:
        # The ``if`` body falls through, so both scans run on that path.
        src = (
            "def f(text, flag):\n"
            "    if flag:\n"
            "        A_RE.finditer(text)\n"
            "    B_RE.finditer(text)\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == [3]

    def test_finditer_before_and_inside_early_return_branch_is_two_passes(self) -> None:
        src = (
            "def f(text, flag):\n"
            "    first = A_RE.finditer(text)\n"
            "    if flag:\n"
            "        return B_RE.finditer(text)\n"
            "    return first\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == [2]

    def test_finditer_in_test_and_arm_of_if_is_two_passes(self) -> None:
        src = (
            "def f(text):\n"
            "    if next(A_RE.finditer(text), None):\n"
            "        return B_RE.finditer(text)\n"
            "    return None\n"
        )
        assert _INV._fw08_multi_finditer_same_source(ast.parse(src)) == [2]

    def test_finditer_across_functions_not_flagged(self) -> None:
        src = (
            "def f(text):\n    return PAT_RE.finditer(text)\n"
            "def g(text):\n    return PAT_RE.finditer(text)\n"
        )
        tree = ast.parse(src)
        assert _INV._fw08_multi_finditer_same_source(tree) == []

    def test_nested_function_scans_are_counted_in_their_own_scope(self) -> None:
        src = (
            "def outer(text):\n"
            "    PAT_RE.finditer(text)\n"
            "    def inner(text):\n"
            "        PAT_RE.finditer(text)\n"
            "        PAT_RE.finditer(text)\n"
            "    return inner\n"
        )
        tree = ast.parse(src)
        assert _INV._fw08_multi_finditer_same_source(tree) == [4]

    def test_scan_production_path_wires_nested_scope_sensor(self, tmp_path: Path) -> None:
        source_root = tmp_path / "src" / "lawvm" / "core"
        source_root.mkdir(parents=True)
        (source_root / "probe.py").write_text(
            "def outer(text):\n"
            "    PAT_RE.finditer(text)\n"
            "    def inner(text):\n"
            "        PAT_RE.finditer(text)\n"
            "        PAT_RE.finditer(text)\n"
            "    return inner\n",
            encoding="utf-8",
        )
        state = _INV.scan_frozen_residue_sensors(tmp_path)
        assert state["category_counts"]["multi_finditer_same_src"] == {
            "src/lawvm/core/probe.py": 1
        }

    # ---- span_overlap_dedup ----

    def test_span_plus_seen_set_is_flagged(self) -> None:
        src = (
            "def f(matches):\n"
            "    seen = set()\n"
            "    for m, previous in matches:\n"
            "        if m.start < previous.end:\n"
            "            continue\n"
            "        seen.add(m.start)\n"
            "    return seen\n"
        )
        tree = ast.parse(src)
        assert len(_INV._fw08_span_overlap_dedup(tree)) == 1

    def test_span_without_dedup_not_flagged(self) -> None:
        src = "def f(m):\n    return m.start, m.end\n"
        tree = ast.parse(src)
        assert _INV._fw08_span_overlap_dedup(tree) == []

    def test_span_read_with_exact_dedup_without_overlap_not_flagged(self) -> None:
        src = (
            "def f(matches):\n"
            "    seen = set()\n"
            "    for m in matches:\n"
            "        if m.start in seen:\n"
            "            continue\n"
            "        seen.add(m.start)\n"
        )
        tree = ast.parse(src)
        assert _INV._fw08_span_overlap_dedup(tree) == []

    def test_dedup_without_span_not_flagged(self) -> None:
        src = (
            "def f(items):\n"
            "    seen = set()\n"
            "    for i in items:\n"
            "        seen.add(i)\n"
            "    return seen\n"
        )
        tree = ast.parse(src)
        assert _INV._fw08_span_overlap_dedup(tree) == []

    # ---- clause_boundary_dup ----

    def test_three_repeats_of_boundary_literal_flags_third(self) -> None:
        lit = r'"\\s*§\\s*"'
        src = f"A_RE = {lit}\nB_RE = {lit}\nC_RE = {lit}\n"
        # 3 verbatim repeats of a §-boundary regex literal -> 1 over-threshold.
        assert len(_INV._fw08_clause_boundary_dup(src)) == 1

    def test_two_repeats_not_flagged(self) -> None:
        lit = r'"\\s*§\\s*"'
        src = f"A_RE = {lit}\nB_RE = {lit}\n"
        assert _INV._fw08_clause_boundary_dup(src) == []

    def test_distinct_boundary_literals_not_flagged(self) -> None:
        src = 'A_RE = "§+"\nB_RE = "subsection\\\\d+"\nC_RE = "kohta\\\\s"\n'
        # three DISTINCT literals — no verbatim repeat -> no duplication debt.
        assert _INV._fw08_clause_boundary_dup(src) == []

    def test_non_boundary_repeat_not_flagged(self) -> None:
        src = 'A_RE = "x+y"\nB_RE = "x+y"\nC_RE = "x+y"\n'
        # repeated but NOT a clause-boundary literal.
        assert _INV._fw08_clause_boundary_dup(src) == []

    def test_boundary_text_outside_pattern_context_is_not_flagged(self) -> None:
        src = (
            'annotation: "SubsectionSlotAssignmentResult | None"\n'
            'message = "Parent echo of § 6(2) item 4 [surface only]"\n'
            'other = "Parent echo of § 6(2) item 4 [surface only]"\n'
            'third = "Parent echo of § 6(2) item 4 [surface only]"\n'
        )
        assert _INV._fw08_clause_boundary_dup(src) == []
