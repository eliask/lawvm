"""Advisory diff-relative complexity report.

Compares a base revision with HEAD and prints those refs plus signals. The
default base is ``HEAD^`` (the latest commit only). ``--base REV`` sets the
review base. ``--working-tree`` compares the working tree with HEAD instead
and does not read uncommitted changes unless that flag is set. The process
exits 0. Growth can be necessary. This report does not authorize a result
and does not fail ``scripts/ci.sh``.

An unavailable base or a git failure is reported as unavailable. That text
is not a zero-signal report.
"""

import ast
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_EXACT_SOURCE_MIN = 240
_GROWTH_LINES = 80
_DETAIL_LIMIT = 120


@dataclass(frozen=True, slots=True)
class ComplexitySignal:
    kind: str
    detail: str


def _parse(source: str) -> ast.Module | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    if not isinstance(tree, ast.Module):
        return None
    return tree


def _is_tuple_name(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id in {"tuple", "Tuple"}
    if isinstance(node, ast.Attribute):
        return node.attr in {"tuple", "Tuple"}
    return False


def _slice_elements(node: ast.Subscript) -> tuple[ast.expr, ...]:
    if isinstance(node.slice, ast.Tuple):
        return tuple(node.slice.elts)
    return (node.slice,)


def _contains_ellipsis(elements: tuple[ast.expr, ...]) -> bool:
    return any(
        isinstance(element, ast.Constant) and element.value is ...
        for element in elements
    )


def _annotation_expressions(tree: ast.AST) -> list[ast.expr]:
    found: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and node.annotation is not None:
            found.append(node.annotation)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.returns is not None:
                found.append(node.returns)
            arguments = node.args
            slots = (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
            found.extend(arg.annotation for arg in slots if arg.annotation is not None)
            if arguments.vararg is not None and arguments.vararg.annotation is not None:
                found.append(arguments.vararg.annotation)
            if arguments.kwarg is not None and arguments.kwarg.annotation is not None:
                found.append(arguments.kwarg.annotation)
    return found


def _quoted_expression(node: ast.expr) -> ast.expr | None:
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        return None
    try:
        parsed = ast.parse(node.value, mode="eval")
    except SyntaxError:
        return None
    return parsed.body


def wide_tuple_annotations(source: str) -> set[str]:
    """Annotations with more than two unnamed fields.

    Includes ``tuple`` and ``Tuple`` subscripts, a quoted annotation of that
    form, and a bare annotation tuple. A subscript containing an ellipsis is
    omitted. Ordinary value tuples are omitted.
    """

    tree = _parse(source)
    if tree is None:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and _is_tuple_name(node.value):
            elements = _slice_elements(node)
            if len(elements) > 2 and not _contains_ellipsis(elements):
                found.add(ast.unparse(node))
    for annotation in _annotation_expressions(tree):
        quoted = _quoted_expression(annotation)
        target = quoted if quoted is not None else annotation
        if isinstance(target, ast.Subscript) and _is_tuple_name(target.value):
            elements = _slice_elements(target)
            if len(elements) > 2 and not _contains_ellipsis(elements):
                found.add(ast.unparse(target))
        elif isinstance(target, ast.Tuple) and len(target.elts) > 2:
            found.add(ast.unparse(target))
    return found


def _module_string_constants(source: str, *, minimum: int) -> set[str]:
    """Module-level strings of at least ``minimum`` characters.

    A value counts when it is a literal or a ``+`` composition of literals
    and earlier module-level names in this source. Calls and other
    expressions do not count.
    """

    tree = _parse(source)
    if tree is None:
        return set()
    env: dict[str, str] = {}
    found: set[str] = set()

    def static(node: ast.expr | None) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return env.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = static(node.left)
            right = static(node.right)
            if left is None or right is None:
                return None
            return left + right
        return None

    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
            value: ast.expr | None = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        else:
            continue
        text = static(value)
        if text is None:
            continue
        if len(text) >= minimum:
            found.add(text)
        for target in targets:
            if isinstance(target, ast.Name):
                env[target.id] = text
    return found


def _class_names(source: str) -> set[str]:
    tree = _parse(source)
    if tree is None:
        return set()
    return {node.name for node in tree.body if isinstance(node, ast.ClassDef)}


def _leaf_domains(source: str) -> set[str]:
    tree = _parse(source)
    if tree is None:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        else:
            continue
        if name not in {"leaf_hash", "LeafHash"}:
            continue
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            found.add(arg.value)
    return found


def _code_lines(source: str) -> int:
    return sum(1 for line in source.splitlines() if line.strip() and not line.strip().startswith("#"))


def _public_text(text: str) -> str:
    """Keep a short single-line detail. Longer source text stays a length."""

    if len(text) > _DETAIL_LIMIT or "\n" in text or "\r" in text:
        return f"text of {len(text)} characters"
    return text


def signals_between(old: str, new: str, *, path: str) -> tuple[ComplexitySignal, ...]:
    """Signals introduced by ``new`` relative to ``old``. Identical text is quiet."""

    rows: list[ComplexitySignal] = []
    for text in sorted(wide_tuple_annotations(new) - wide_tuple_annotations(old)):
        rows.append(ComplexitySignal("wide_positional_tuple", f"{path}: {_public_text(text)}"))
    for name in sorted(_class_names(new) - _class_names(old)):
        rows.append(ComplexitySignal("new_nominal_carrier", f"{path}: {name}"))
    for text in sorted(
        _module_string_constants(new, minimum=_EXACT_SOURCE_MIN)
        - _module_string_constants(old, minimum=_EXACT_SOURCE_MIN)
    ):
        rows.append(
            ComplexitySignal(
                "exact_source_constant",
                f"{path}: new module string of {len(text)} characters",
            )
        )
    for domain in sorted(_leaf_domains(new) - _leaf_domains(old)):
        rows.append(ComplexitySignal("new_root_domain", f"{path}: {_public_text(domain)}"))
    delta = _code_lines(new) - _code_lines(old)
    if delta >= _GROWTH_LINES:
        rows.append(ComplexitySignal("module_growth", f"{path}: +{delta} code lines"))
    return tuple(rows)


def _compared_line(base: str, head: str) -> str:
    return f"Compared base {base} head {head}."


def format_report(
    signals: tuple[ComplexitySignal, ...],
    *,
    base: str | None = None,
    head: str | None = None,
) -> str:
    lines = ["Advisory complexity report (non-gating)."]
    if base is not None and head is not None:
        lines.append(_compared_line(base, head))
    lines.append(f"Signals: {len(signals)}")
    if signals:
        lines.extend(f"  {signal.kind}: {signal.detail}" for signal in signals)
    else:
        lines.append("  none")
    lines.append("Exit 0. This report does not authorize a result.")
    return "\n".join(lines) + "\n"


def _unavailable_report(*, base: str, head: str) -> str:
    """Git or base failure. Not a zero-signal comparison."""

    return (
        "Advisory complexity report (non-gating).\n"
        f"{_compared_line(base, head)}\n"
        "Comparison unavailable. Exit 0.\n"
    )


def advisory_exit_code() -> int:
    """The CI step consumes this. Findings do not change it."""

    return 0


def parse_porcelain_z(raw: str) -> list[tuple[str, str, str | None]]:
    """Porcelain v1 ``-z`` records.

    An ordinary record is ``XY PATH`` plus NUL. A rename or copy is that
    record, then the old path, then another NUL. ``-z`` does not join the
    two paths with `` -> ``.
    """

    parts = raw.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    rows: list[tuple[str, str, str | None]] = []
    index = 0
    while index < len(parts):
        entry = parts[index]
        index += 1
        if len(entry) < 4 or entry[2] != " ":
            continue
        status = entry[:2]
        path = entry[3:]
        old_path: str | None = None
        if "R" in status or "C" in status:
            if index >= len(parts):
                continue
            old_path = parts[index]
            index += 1
        rows.append((status, path, old_path))
    return rows


def baseline_path(status: str, path: str, old_path: str | None) -> str | None:
    """HEAD path for this record. None means the baseline is empty."""

    if old_path is not None:
        return old_path
    if status.startswith("?") or status.startswith("A"):
        return None
    return path


def _repo_relative(path: str) -> bool:
    if path == "" or path.startswith(("/", "\\")):
        return False
    candidate = Path(path)
    if candidate.is_absolute() or ".." in candidate.parts:
        return False
    return True


def _run_git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            check=False,
            capture_output=True,
        )
    except OSError:
        return None


def _porcelain(repo: Path) -> list[tuple[str, str, str | None]] | None:
    completed = _run_git(repo, ["status", "--porcelain", "-z"])
    if completed is None or completed.returncode != 0:
        return None
    raw = completed.stdout.decode("utf-8", errors="replace")
    return parse_porcelain_z(raw)


def _head_text(repo: Path, path: str) -> str | None:
    completed = _run_git(repo, ["show", f"HEAD:{path}"])
    if completed is None or completed.returncode != 0:
        return None
    return completed.stdout.decode("utf-8", errors="replace")


def _report_working_tree(repo: Path) -> str:
    records = _porcelain(repo)
    if records is None:
        return _unavailable_report(base="HEAD", head="working-tree")
    signals: list[ComplexitySignal] = []
    for status, path, old_path in records:
        if not path.endswith(".py") or not _repo_relative(path):
            continue
        if old_path is not None and not _repo_relative(old_path):
            continue
        if old_path is None and "D" in status:
            new = ""
        else:
            file_path = repo / path
            if not file_path.is_file():
                continue
            new = file_path.read_text(encoding="utf-8", errors="replace")
        head = baseline_path(status, path, old_path)
        if head is None:
            old = ""
        else:
            old = _head_text(repo, head)
            if old is None:
                return _unavailable_report(base="HEAD", head="working-tree")
        signals.extend(signals_between(old, new, path=path))
    return format_report(tuple(signals), base="HEAD", head="working-tree")


def parse_name_status_z(raw: str) -> list[tuple[str, str, str | None]]:
    """``git diff -z --name-status`` records.

    An ordinary record is a status, NUL, and the path. A rename or copy is
    a status starting with ``R`` or ``C``, NUL, the old path, NUL, and the
    new path. The returned tuple is ``(status, new_path, old_path)``.
    """

    parts = raw.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    rows: list[tuple[str, str, str | None]] = []
    index = 0
    while index + 1 < len(parts):
        status = parts[index]
        index += 1
        if status[:1] in {"R", "C"}:
            if index + 1 >= len(parts):
                break
            old_path = parts[index]
            new_path = parts[index + 1]
            index += 2
            rows.append((status, new_path, old_path))
            continue
        path = parts[index]
        index += 1
        rows.append((status, path, None))
    return rows


def _blob_text(repo: Path, revision: str, path: str) -> str | None:
    completed = _run_git(repo, ["show", f"{revision}:{path}"])
    if completed is None or completed.returncode != 0:
        return None
    return completed.stdout.decode("utf-8", errors="replace")


def _base_from_args(args: list[str]) -> str | None:
    """Review base from ``--base REV``. Missing flag means ``HEAD^``."""

    if "--base" not in args:
        return "HEAD^"
    index = args.index("--base")
    if index + 1 >= len(args) or args[index + 1].startswith("--"):
        return None
    return args[index + 1]


def report_committed(repo: Path, base: str, head: str = "HEAD") -> str:
    """Signals in ``base``..``head`` blob text. Does not read the working tree."""

    completed = _run_git(repo, ["diff", "-z", "--name-status", base, head])
    if completed is None or completed.returncode != 0:
        return _unavailable_report(base=base, head=head)
    signals: list[ComplexitySignal] = []
    rows = parse_name_status_z(completed.stdout.decode("utf-8", errors="replace"))
    for status, path, old_path in rows:
        if not path.endswith(".py") or not _repo_relative(path):
            continue
        if old_path is not None and not _repo_relative(old_path):
            continue
        new = "" if status.startswith("D") else _blob_text(repo, head, path)
        if new is None:
            return _unavailable_report(base=base, head=head)
        added = old_path is None and status.startswith("A")
        old = "" if added else _blob_text(repo, base, old_path or path)
        if old is None:
            return _unavailable_report(base=base, head=head)
        signals.extend(signals_between(old, new, path=path))
    return format_report(tuple(signals), base=base, head=head)


def report_repository(repo: Path, args: list[str] | None = None) -> str:
    """Committed ``HEAD^..HEAD`` unless ``--working-tree`` or ``--base`` is set."""

    selected = [] if args is None else args
    if "--working-tree" in selected:
        return _report_working_tree(repo)
    base = _base_from_args(selected)
    if base is None or base == "":
        return _unavailable_report(base="(not provided)", head="HEAD")
    return report_committed(repo, base)


def main(argv: list[str] | None = None) -> int:
    # Process boundary for an advisory CI step. A failure must not fail the build.
    args = sys.argv[1:] if argv is None else argv
    try:
        text = report_repository(Path.cwd(), args)
    except Exception as exc:
        text = f"Advisory complexity report failed: {type(exc).__name__}. Exit 0.\n"
    try:
        sys.stdout.write(text)
    except (OSError, UnicodeError):
        return 0
    return advisory_exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
