"""Validate the LawVM Python exact-exception register.

Semantic-profile deviations from
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` are recorded only in
``tests/data/lawvm_python_exception_register.json``. This gate schema-checks the
register and proves each declared path/test site still exists. It does not
implement the full mechanism scanners from
``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` — those remain separate hard-zero
gates — and it never grants replay or publication authority.
"""

import json
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_REGISTER_PATH = _REPO_ROOT / "tests" / "data" / "lawvm_python_exception_register.json"

_REQUIRED_TOP = ("schema_id", "schema_version", "exceptions")
_REQUIRED_ENTRY = (
    "id",
    "rule_id",
    "profile",
    "path",
    "symbol",
    "mechanism",
    "reason",
    "semantic_influence",
    "owner",
    "tests",
    "review_triggers",
    "deletion_trigger",
)
_PROFILES = frozenset({"semantic", "boundary", "tooling"})


def _load_register() -> dict[str, object]:
    payload = json.loads(_REGISTER_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    out: dict[str, object] = {}
    for key, value in payload.items():
        assert isinstance(key, str)
        out[key] = value
    return out


def _as_entry(raw: object) -> dict[str, object]:
    assert isinstance(raw, dict)
    entry: dict[str, object] = {}
    for key, value in raw.items():
        assert isinstance(key, str)
        entry[key] = value
    return entry


def test_exception_register_schema_and_sites_exist() -> None:
    payload = _load_register()
    missing_top = [key for key in _REQUIRED_TOP if key not in payload]
    assert missing_top == [], f"register missing top-level keys: {missing_top}"
    assert payload["schema_id"] == "lawvm.python_exception_register"
    assert payload["schema_version"] == 1

    exceptions_raw = payload["exceptions"]
    assert isinstance(exceptions_raw, list)
    assert exceptions_raw, (
        "semantic profile defaults to empty, but the seed regex adapter must "
        "remain until deleted"
    )

    seen_ids: set[str] = set()
    seen_sites: set[tuple[str, str]] = set()
    for raw in exceptions_raw:
        entry = _as_entry(raw)
        missing = [key for key in _REQUIRED_ENTRY if key not in entry]
        assert missing == [], f"exception missing fields {missing}: {entry!r}"

        exception_id = entry["id"]
        assert isinstance(exception_id, str) and exception_id.startswith("PY-X-")
        assert exception_id not in seen_ids, f"duplicate exception id {exception_id}"
        seen_ids.add(exception_id)

        profile = entry["profile"]
        assert isinstance(profile, str) and profile in _PROFILES
        rule_id = entry["rule_id"]
        assert isinstance(rule_id, str) and rule_id.startswith("PY-")
        for field in (
            "path",
            "symbol",
            "mechanism",
            "reason",
            "semantic_influence",
            "owner",
            "deletion_trigger",
        ):
            value = entry[field]
            assert isinstance(value, str) and value.strip(), (
                f"{exception_id}: empty {field}"
            )

        path = entry["path"]
        assert isinstance(path, str)
        assert "*" not in path and "?" not in path, (
            f"{exception_id}: wildcard paths forbidden"
        )
        assert (_REPO_ROOT / path).is_file(), f"{exception_id}: missing path {path}"

        symbol = entry["symbol"]
        assert isinstance(symbol, str)
        site = (path, symbol)
        assert site not in seen_sites, f"duplicate site {site}"
        seen_sites.add(site)

        tests = entry["tests"]
        assert isinstance(tests, list) and tests, f"{exception_id}: tests required"
        for test_ref in tests:
            assert isinstance(test_ref, str) and test_ref.strip()
            candidate = test_ref.split("::", 1)[0]
            assert (_REPO_ROOT / candidate).is_file(), (
                f"{exception_id}: missing test file {candidate}"
            )

        if rule_id == "PY-001" and entry["mechanism"] == "quoted_annotation":
            for field in ("annotation", "annotation_consumer", "unresolved_behavior"):
                value = entry.get(field)
                assert isinstance(value, str) and value.strip(), (
                    f"{exception_id}: quoted annotation requires {field}"
                )

        triggers = entry["review_triggers"]
        assert isinstance(triggers, list) and triggers, (
            f"{exception_id}: review_triggers required"
        )
        assert all(isinstance(item, str) and item.strip() for item in triggers)


def test_exception_register_seed_regex_adapter_is_present() -> None:
    payload = _load_register()
    exceptions_raw = payload["exceptions"]
    assert isinstance(exceptions_raw, list)
    ids: set[str] = set()
    for raw in exceptions_raw:
        entry = _as_entry(raw)
        exception_id = entry["id"]
        assert isinstance(exception_id, str)
        ids.add(exception_id)
    assert "PY-X-CPYTHON-REGEX-AST-1" in ids
