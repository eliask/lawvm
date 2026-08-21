#!/usr/bin/env python3
"""Generate the machine rule index from the LawVM Python language standard.

Parses ``### PY-NNN — Title`` (and optional ``PY-NNN-N``) headings in
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` and writes
``tests/data/lawvm_python_rule_index.json``.

This index is a mechanical inventory of normative rule carriers. It does not
grant replay, publication, schema, or certificate authority.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.python_rule_index"
SCHEMA_VERSION = 1
DEFAULT_SOURCE = "notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md"
DEFAULT_OUTPUT = Path("tests/data/lawvm_python_rule_index.json")
SUMMARY_MAX = 240

_HEADING_RE = re.compile(
    r"^###\s+(PY-\d+(?:-\d+)?)\s+—\s+(.+?)\s*$"
)
_SECTION_RE = re.compile(r"^##\s+(\d+)(?:\.\d+)?\b")
_EDITION_RE = re.compile(
    r"\*\*Edition:\*\*[^\n]*?\*\*([0-9]+\.[0-9]+)",
)

_PROFILE_BY_SECTION: dict[int, list[str]] = {
    2: ["universal"],
    3: ["semantic"],
    4: ["boundary"],
    5: ["tooling"],
    11: ["experimental"],
}


def _first_paragraph(body_lines: list[str]) -> str:
    idx = 0
    while idx < len(body_lines) and not body_lines[idx].strip():
        idx += 1
    parts: list[str] = []
    while idx < len(body_lines) and body_lines[idx].strip():
        parts.append(body_lines[idx].strip())
        idx += 1
    return " ".join(parts)


def _truncate_summary(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= SUMMARY_MAX:
        return collapsed
    # Keep total length ≤ SUMMARY_MAX including ellipsis.
    return collapsed[: SUMMARY_MAX - 1].rstrip() + "…"


def _infer_strength(heading: str, body: str) -> str:
    sample = f"{heading}\n{body}"
    has_must = bool(re.search(r"\bMUST\b", sample))
    has_should = bool(re.search(r"\bSHOULD\b", sample))
    has_may = bool(re.search(r"\bMAY\b", sample))
    if has_must:
        return "MUST"
    if has_should:
        return "SHOULD"
    if has_may:
        return "MAY"
    return "MUST"


def _infer_deviation(body: str) -> str:
    lower = body.lower()
    if "exception register" in lower or (
        "exception" in lower and "register" in lower
    ):
        return "exact_exception_register"
    return "not_permitted"


def _profiles_for_section(section: int | None, rule_id: str) -> list[str]:
    if section is None:
        raise ValueError(f"{rule_id}: PY heading appears before any ## N section")
    profiles = _PROFILE_BY_SECTION.get(section)
    if profiles is None:
        raise ValueError(
            f"{rule_id}: section ## {section} has no profile mapping "
            f"(expected one of {sorted(_PROFILE_BY_SECTION)})"
        )
    return list(profiles)


def parse_standard(text: str) -> list[dict[str, object]]:
    """Extract rule rows from the language-standard Markdown body."""
    lines = text.splitlines()
    current_section: int | None = None
    rules: list[dict[str, object]] = []
    seen: set[str] = set()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        section_match = _SECTION_RE.match(line)
        if section_match:
            current_section = int(section_match.group(1))

        heading_match = _HEADING_RE.match(line)
        if heading_match is None:
            idx += 1
            continue

        rule_id = heading_match.group(1)
        title = heading_match.group(2).strip()
        if rule_id in seen:
            raise ValueError(f"duplicate PY heading id {rule_id}")
        seen.add(rule_id)

        body_start = idx + 1
        body_end = body_start
        while body_end < len(lines) and not lines[body_end].startswith("##"):
            body_end += 1
        body_lines = lines[body_start:body_end]
        body = "\n".join(body_lines)
        summary = _truncate_summary(_first_paragraph(body_lines))
        rules.append(
            {
                "id": rule_id,
                "title": title,
                "profiles": _profiles_for_section(current_section, rule_id),
                "strength": _infer_strength(line, body),
                "deviation": _infer_deviation(body),
                "summary": summary,
            }
        )
        idx = body_end
    return rules


def extract_standard_edition(text: str) -> str:
    match = _EDITION_RE.search(text)
    if match is None:
        raise ValueError("could not parse **Edition:** … **N.N** from standard banner")
    return match.group(1)


def build_rule_index(
    text: str,
    *,
    source: str = DEFAULT_SOURCE,
) -> dict[str, object]:
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "standard_edition": extract_standard_edition(text),
        "source": source,
        "rules": parse_standard(text),
    }


def render_rule_index_json(index: dict[str, object]) -> str:
    return json.dumps(index, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_rule_index(
    output: Path,
    *,
    repo_root: Path = _REPO_ROOT,
    source: str = DEFAULT_SOURCE,
) -> Path:
    standard_path = repo_root / source
    text = standard_path.read_text(encoding="utf-8")
    index = build_rule_index(text, source=source)
    out_path = output if output.is_absolute() else repo_root / output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_rule_index_json(index), encoding="utf-8")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        default=DEFAULT_SOURCE,
        help="Repo-relative path to the language standard Markdown",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Repo-relative or absolute path for the JSON index",
    )
    args = parser.parse_args()
    path = write_rule_index(args.output, source=args.source)
    index = json.loads(path.read_text(encoding="utf-8"))
    rules = index["rules"]
    assert isinstance(rules, list)
    print(f"wrote {path} ({len(rules)} rules)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
