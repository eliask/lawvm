"""The advisory complexity report flags a new wide tuple and still exits 0."""

import sys

from scripts.complexity_diff_report import (
    advisory_exit_code,
    baseline_path,
    format_report,
    main,
    parse_porcelain_z,
    signals_between,
)


def test_new_wide_tuple_is_signalled_and_a_pair_is_not() -> None:
    old = "def keep(row: tuple[str, str]) -> None:\n    return None\n"
    new = (
        "def keep(row: tuple[str, str]) -> None:\n    return None\n"
        "def added(row: tuple[str, str, str, str]) -> None:\n    return None\n"
    )
    signals = signals_between(old, new, path="example.py")
    kinds = [signal.kind for signal in signals]
    assert "wide_positional_tuple" in kinds
    assert any("tuple[str, str, str, str]" in signal.detail for signal in signals)
    reported = format_report(signals)
    assert "Exit 0" in reported
    assert "tuple[str, str, str, str]" in reported
    assert advisory_exit_code() == 0
    assert not any(
        signal.kind == "wide_positional_tuple" and signal.detail.endswith("tuple[str, str]") for signal in signals
    )


def test_unchanged_wide_tuple_and_report_exit_stay_quiet() -> None:
    source = "def added(row: tuple[str, str, str, str]) -> None:\n    return None\n"
    assert signals_between(source, source, path="example.py") == ()
    text = format_report(())
    assert "non-gating" in text
    assert "Exit 0" in text
    assert advisory_exit_code() == 0


def test_new_exact_source_constant_and_root_domain_are_signalled() -> None:
    paragraph = "A" * 240
    old = "def leaf_hash(domain, obj):\n    return domain\n"
    new = (
        f'SEC = "{paragraph}"\n'
        "def leaf_hash(domain, obj):\n"
        "    return domain\n"
        'ROOT = leaf_hash("fi.example.new.v1", {"rows": []})\n'
    )
    signals = signals_between(old, new, path="example.py")
    kinds = {signal.kind for signal in signals}
    assert "exact_source_constant" in kinds
    assert "new_root_domain" in kinds
    assert all(paragraph not in signal.detail for signal in signals)
    long_domain = "L" * 565
    domain_source = f'ROOT = leaf_hash("{long_domain}", {{"rows": []}})\n'
    domain_signals = signals_between(old, domain_source, path="example.py")
    assert any(signal.kind == "new_root_domain" for signal in domain_signals)
    assert all(long_domain not in signal.detail for signal in domain_signals)
    assert any("565" in signal.detail for signal in domain_signals)
    broken = 'ROOT = leaf_hash("line\\nbreak", {"rows": []})\n'
    broken_signals = signals_between(old, broken, path="example.py")
    assert all("\n" not in signal.detail for signal in broken_signals)


def test_tuple_alias_quoted_annotation_and_ellipsis() -> None:
    old = "def keep(row: tuple[str, str]) -> None:\n    return None\n"
    new = (
        "def keep(row: tuple[str, str]) -> None:\n    return None\n"
        "def aliased(row: Tuple[str, str, str, str]) -> None:\n    return None\n"
        "def quoted(row: \"tuple[str, str, str, str]\") -> None:\n    return None\n"
        "def bare(row: (str, str, str, str)) -> None:\n    return None\n"
        "def open_ended(row: tuple[str, str, ...]) -> None:\n    return None\n"
        "VALUE = (1, 2, 3, 4)\n"
    )
    details = [signal.detail for signal in signals_between(old, new, path="example.py")]
    assert any("Tuple[str, str, str, str]" in detail for detail in details)
    assert any("tuple[str, str, str, str]" in detail for detail in details)
    assert any("(str, str, str, str)" in detail for detail in details)
    assert not any("..." in detail for detail in details)
    assert not any("1, 2, 3, 4" in detail for detail in details)


def test_porcelain_z_keeps_rename_source_and_arrow_names() -> None:
    renamed = parse_porcelain_z("RM renamed.py\0keep.py\0")
    assert renamed == [("RM", "renamed.py", "keep.py")]
    assert baseline_path("RM", "renamed.py", "keep.py") == "keep.py"
    arrow = parse_porcelain_z(" M arrow -> name.py\0")
    assert arrow == [(" M", "arrow -> name.py", None)]
    spaced = parse_porcelain_z(" M space name.py\0")
    assert spaced == [(" M", "space name.py", None)]
    assert parse_porcelain_z("RM renamed.py\0") == []
    assert baseline_path("??", "moved.py", None) is None
    assert baseline_path(" M", "keep.py", None) == "keep.py"


def test_main_exits_zero_when_output_fails(monkeypatch) -> None:
    monkeypatch.setattr(
        "scripts.complexity_diff_report.report_repository",
        lambda _repo: "ääliö\n",
    )

    class _Ascii:
        def write(self, text: str) -> int:
            text.encode("ascii")
            return len(text)

    monkeypatch.setattr(sys, "stdout", _Ascii())
    assert main() == 0

    def _raise(_repo: object) -> str:
        raise OSError("full")

    monkeypatch.setattr("scripts.complexity_diff_report.report_repository", _raise)

    class _Boom:
        def write(self, _text: str) -> int:
            raise OSError("broken pipe")

    monkeypatch.setattr(sys, "stdout", _Boom())
    assert main() == 0
