> **Status (2026-08-20):** Current. Descriptive engineering policy for typed
> annotations on the Python 3.14 floor.

# Quoted annotation / PEP 649 policy

LawVM targets **Python 3.14** with **PEP 649 deferred evaluation** of
annotations (`pyproject.toml` `target-version = "py314"`). Annotations are
stored unevaluated and resolved at use sites; there is no need for PEP 563
module-wide stringification.

## Floor rules

1. **Do not add** `from __future__ import annotations` (PEP 563). The repo
   ratchets this to zero in tracked Python (`tests/test_frozen_slots_discipline.py`
   and `tests/test_quoted_annotation_policy_ratchet.py`).
2. **Do not blanket-enable** ruff `UP037` (quoted-annotation removal) or
   `UP040` (non-PEP695 type-alias migration). Those rules stay **unselected**
   until each site is consciously reviewed.
3. **Prefer eliminating quotes** by:
   - moving the referenced type to a **runtime import** (reorder imports if
     needed; use `TYPE_CHECKING` only when import cycles truly block runtime
     import), or
   - replacing ad-hoc forward references with a **`typing.Protocol`** or other
     stable interface type already at module scope.

## Intentional quoted annotations

When a quoted annotation must remain (unbreakable import cycle, bootstrap
typing shim, or other documented reason), mark it on the **same source line**:

```python
def f(x: "HeavyCarrier") -> None:  # pep649-forward-ref: import cycle with tree_ops
```

The ratchet counts quoted annotations in `src/lawvm/core` **without** this
marker. Counts may only fall (`tests/data/quoted_annotation_debt_baseline.json`).

## Ruff UP allowlist (this tranche)

Safe, mechanical UP codes enabled in `[tool.ruff.lint] select`:

- `UP012` — unnecessary `.encode("utf-8")` when UTF-8 is already implied
- `UP015` — redundant `open(..., "r")` mode
- `UP033` — `@lru_cache` without `maxsize` on Python 3.9+
- `UP034` — extraneous parentheses
- `UP043` — unnecessary default type parameters

**Not enabled:** `UP037`, `UP040` (see above).

## Nonclaims

This policy does not require immediate removal of all legacy quoted annotations,
nor does it claim full static typing completeness. It locks the annotation
style floor and prevents silent PEP 563 / mass-quote-stripping regressions.
