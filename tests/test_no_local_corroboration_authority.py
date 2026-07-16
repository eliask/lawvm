'Whole-graph ratchet: lawvm is NOT a local corroboration authority (task #23).\n\nWHY THIS EXISTS\n---------------\nCORROBORATION (a positive fidelity verdict resting on ≥2 genuinely independent agreeing\nwitnesses at a *calibrated* residual-risk bound) is a RELIANCE-GRADE mint. lawvm has NONE of the\nmachinery a trustworthy corroboration requires — no audit-fact ledger, no sampling campaign, no\nClopper-Pearson bound, no witness-lineage independence proof. A local ``Corroborated`` disposition\nwould therefore be a SECOND, WEAKER disposition authority able to stamp a positive from nothing but\na caller-supplied ``risk`` float — exactly the false-certification the mission forbids.\n\nA settled-but-uncalibrated candidate ends\nLOCALLY as ``Unresolved(CALIBRATION_INSUFFICIENT)`` (see\n:mod:`lawvm.core.source_document.disposition`).\n\nTHE RATCHET (whole-graph, AST — catches a re-introduction ANYWHERE in src/lawvm)\n--------------------------------------------------------------------------------\nThis scans EVERY production module under ``src/lawvm/`` (tests excluded) and FAILS if any of:\n\n  (1) a ``class Corroborated`` is DEFINED (a local corroboration disposition type), OR\n  (2) a ``Corroborated(...)`` is CONSTRUCTED (a call to a ``Corroborated`` name/attribute), OR\n  (3) a class carries a caller-supplied RISK/α FLOAT field — a class-body annotated field whose\n      name is a residual-risk / false-accept / α *upper-bound* (:data:`_RISK_ALPHA_FIELD_NAMES`)\n      annotated ``float``. That field shape IS a local corroboration mint under any name (a\n      caller-supplied probability is precisely the fabricated bound the downstream validation path\n      exists to prevent) — so a mere RENAME of ``Corroborated`` cannot slip past (1)/(2).\n\nIt is in the family of the substrate-boundary firewall\n(``tests/test_reading_substrate_boundary.py``) and the module-role inventory\n(``scripts/inventory_module_roles.py``): a whole-tree scan → invariant → fail on violation, with\nguard-liveness self-tests driving SYNTHETIC source through the same classifier so the gate provably\ncatches a real re-introduction and provably allows clean code.\n'
from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_ROOT = _REPO_ROOT / "src" / "lawvm"

#: The forbidden local corroboration TYPE name (the removed class + any re-introduction).
_FORBIDDEN_CLASS_NAME = "Corroborated"

#: Class-body field names that, when annotated ``float``, ARE a local corroboration mint (a
#: caller-supplied residual-risk / false-accept / α *upper-bound*). A DECLARED set — extending it
#: is a conscious edit. NOTE: integer AUDIT COUNTS (e.g. ``false_accept_n: int``) are NOT here —
#: they are honest observed tallies, not a fabricated probability bound.
_RISK_ALPHA_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "risk_upper_bound",
        "risk_bound",
        "residual_risk",
        "residual_risk_upper_bound",
        "corroboration_risk",
        "false_accept_rate",
        "false_accept_prob",
        "false_accept_probability",
        "false_accept_upper_bound",
        "alpha_upper_bound",
        "risk_alpha",
    }
)


def _annotation_is_float(annotation: ast.expr | None) -> bool:
    """Does an annotation resolve to ``float`` (bare name or a stringized ``"float"``)?"""
    if isinstance(annotation, ast.Name):
        return annotation.id == "float"
    if isinstance(annotation, ast.Attribute):  # e.g. builtins.float
        return annotation.attr == "float"
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return annotation.value.strip() == "float"
    return False


def _call_names_corroborated(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == _FORBIDDEN_CLASS_NAME
    if isinstance(func, ast.Attribute):
        return func.attr == _FORBIDDEN_CLASS_NAME
    return False


def scan_source(source: str, module_label: str) -> list[str]:
    """Return the violation reasons for one module's SOURCE (pure — drives the self-tests too).

    Whole-graph = this is applied to every ``src/lawvm/**`` module by :func:`_scan_tree`.
    """
    tree = ast.parse(source, filename=module_label)
    out: list[str] = []
    for node in ast.walk(tree):
        # (1) a local Corroborated disposition class is DEFINED.
        if isinstance(node, ast.ClassDef) and node.name == _FORBIDDEN_CLASS_NAME:
            out.append(
                f"{module_label}: defines `class {_FORBIDDEN_CLASS_NAME}` — lawvm must not be a "
                "local corroboration authority. Corroboration is certified by the downstream calibration validator "
                "over the wire; emit a wire 'corroboration-eligible' fact / Unresolved instead."
            )
        # (2) a Corroborated(...) is CONSTRUCTED.
        if isinstance(node, ast.Call) and _call_names_corroborated(node):
            out.append(
                f"{module_label}: constructs `{_FORBIDDEN_CLASS_NAME}(...)` — lawvm may not mint a "
                "local corroboration. Route the corroboration through the AssessmentBundle wire "
                "→ the downstream validator; a local settled-but-uncalibrated unit is Unresolved."
            )
        # (3) a class carries a caller-supplied risk/α FLOAT field (a renamed local mint).
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id in _RISK_ALPHA_FIELD_NAMES
                    and _annotation_is_float(stmt.annotation)
                ):
                    out.append(
                        f"{module_label}: class `{node.name}` carries a caller-supplied risk/α "
                        f"float field `{stmt.target.id}: float` — that is a local corroboration "
                        "mint under another name. A calibrated residual-risk bound may only be "
                        "derived by the downstream validator over the wire, never supplied to a "
                        "lawvm-local disposition."
                    )
    return out


def _iter_production_modules() -> list[Path]:
    return sorted(p for p in _SRC_ROOT.rglob("*.py"))


def _scan_tree() -> list[str]:
    violations: list[str] = []
    for path in _iter_production_modules():
        label = str(path.relative_to(_REPO_ROOT))
        violations.extend(scan_source(path.read_text(encoding="utf-8"), label))
    return violations


# ---------------------------------------------------------------------------
# The ratchet — GREEN on the current tree (no local corroboration authority).
# ---------------------------------------------------------------------------


class TestNoLocalCorroborationAuthority:
    def test_src_root_resolves(self) -> None:
        """Guard-liveness: the scan root must exist, else the ratchet passes vacuously."""
        assert _SRC_ROOT.is_dir(), f"src root not found: {_SRC_ROOT}"
        assert len(_iter_production_modules()) >= 100, (
            "production module set unexpectedly small — the scan root likely moved"
        )

    def test_no_local_corroboration_authority_in_production(self) -> None:
        violations = _scan_tree()
        assert not violations, (
            "\n[NO-LOCAL-CORROBORATION-AUTHORITY] lawvm must never locally mint a corroboration "
            "(task #23): corroboration is certified by the downstream calibration validator over the AssessmentBundle "
            "wire. Offending production module(s):\n  " + "\n  ".join(violations)
        )


# ---------------------------------------------------------------------------
# Guard liveness — drive SYNTHETIC source through the production classifier so
# the gate provably catches each re-introduction shape and allows clean code.
# ---------------------------------------------------------------------------


class TestRatchetGuardLiveness:
    def test_class_definition_is_flagged(self) -> None:
        src = "class Corroborated:\n    x: int\n"
        assert scan_source(src, "synthetic.py"), "a `class Corroborated` MUST be flagged"

    def test_construction_is_flagged(self) -> None:
        for src in (
            "c = Corroborated(risk_upper_bound=0.01)\n",
            "c = disp.Corroborated(risk_upper_bound=0.01)\n",
        ):
            assert scan_source(src, "synthetic.py"), f"constructing Corroborated MUST flag: {src!r}"

    def test_renamed_risk_float_class_is_flagged(self) -> None:
        # A RENAME of the local authority carrying a caller-supplied risk float still fails.
        src = (
            "from dataclasses import dataclass\n"
            "@dataclass\n"
            "class Settled:\n"
            "    evidence_pattern: str\n"
            "    risk_upper_bound: float\n"
        )
        assert scan_source(src, "synthetic.py"), (
            "a renamed local disposition carrying a caller-supplied risk float MUST be flagged"
        )

    def test_stringized_risk_float_annotation_is_flagged(self) -> None:
        src = "class C:\n    risk_upper_bound: 'float'\n"
        assert scan_source(src, "synthetic.py")

    def test_integer_audit_count_is_clean(self) -> None:
        # Honest observed audit TALLIES (ints) are NOT a fabricated probability bound.
        src = "class Audit:\n    false_accept_n: int\n    reviewed_n: int\n"
        assert not scan_source(src, "synthetic.py")

    def test_unrelated_float_field_is_clean(self) -> None:
        src = "class BBox:\n    x0: float\n    y0: float\n"
        assert not scan_source(src, "synthetic.py")

    def test_local_alpha_variable_is_clean(self) -> None:
        # A function-local `alpha`/`risk` float variable (e.g. spec-ledger math) is NOT a class
        # field and NOT a disposition mint — the ratchet governs disposition TYPES, not arithmetic.
        src = "def suspicion(k: int, n: int) -> float:\n    alpha = 0.5 + k\n    return alpha / n\n"
        assert not scan_source(src, "synthetic.py")
