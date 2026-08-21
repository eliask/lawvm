"""Ratchet: block for reliance-grade mutation; observe only with typed nonclaim.

Mutating reliance-grade ApplyProfiles must use phase-local admission in
``block`` mode. Frontends that still materialize under ``observe`` must carry
an explicit reliance nonclaim. Diagnostic ``off`` remains reserved for
non-materializing scaffolding (the ApplyProfile dataclass default).
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "lawvm"

_BLOCK_REQUIRED = (
    SRC / "us_federal" / "structured_state.py",
)

_OBSERVE_WITH_NONCLAIM = (
    (SRC / "estonia" / "grafter.py", "EE_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "norway" / "grafter.py", "NO_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "sweden" / "grafter.py", "SE_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "eu" / "pipeline.py", "EU_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "uk_legislation" / "replay_executor.py", "UK_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "us_federal" / "apply_profile.py", "US_CHAR_SPAN_APPLY_RELIANCE_NONCLAIM"),
    (SRC / "poland" / "replay.py", "POLAND_REPLAY_RELIANCE_NONCLAIM"),
    (SRC / "japan" / "replay.py", "JAPAN_REPLAY_RELIANCE_NONCLAIM"),
)


def _phase_local_modes(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = (
            fn.id
            if isinstance(fn, ast.Name)
            else fn.attr if isinstance(fn, ast.Attribute) else None
        )
        if name != "ApplyProfile":
            continue
        mode: str | None = None
        for kw in node.keywords:
            if kw.arg == "phase_local_admission_mode" and isinstance(
                kw.value, ast.Constant
            ):
                mode = str(kw.value.value)
        found.append((getattr(node, "lineno", -1), mode or "<default-off>"))
    return found


def test_structured_us_profile_blocks_phase_local_admission() -> None:
    for path in _BLOCK_REQUIRED:
        modes = _phase_local_modes(path)
        assert modes, f"no ApplyProfile site in {path}"
        for lineno, mode in modes:
            assert mode == "block", (
                f"{path}:{lineno} reliance-grade lane must use "
                f"phase_local_admission_mode='block' (found {mode!r})"
            )


def test_observe_mutating_profiles_carry_reliance_nonclaim() -> None:
    for path, const_name in _OBSERVE_WITH_NONCLAIM:
        modes = _phase_local_modes(path)
        assert modes, f"no ApplyProfile site in {path}"
        for lineno, mode in modes:
            assert mode == "observe", (
                f"{path}:{lineno} expected observe under reliance nonclaim "
                f"(found {mode!r})"
            )
        source = path.read_text(encoding="utf-8")
        assert const_name in source, f"{path} missing {const_name}"
        assert "nonclaim" in source.lower()
