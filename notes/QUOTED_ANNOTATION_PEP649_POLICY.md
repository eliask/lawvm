> **Status (2026-11-17):** Current. Descriptive engineering policy for typed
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
3. Remove unnecessary quotes under deferred evaluation. Do not add runtime
   imports that create cycles, or weaken a nominal semantic type to a Protocol,
   merely to lower a quote count. The runtime annotation consumer determines
   what must resolve, not a style counter.

## Quoted annotations and reviewed exceptions

PY-001 and the exact register in language-standard §8.3 govern permission.
A same-line `# pep649-forward-ref: PY-X-...` identifies a reviewed exception;
an inline reason alone cannot authorize one. Each quoted-annotation entry uses
`mechanism: "quoted_annotation"` and binds `path`, `symbol` (qualified owner
plus parameter, field or `return`), and exact `annotation` text. It also names
`annotation_consumer`, `unresolved_behavior` for type-only names/references,
and runtime consumer tests, in addition to the usual register fields.
No such exception is currently registered. Existing markers are unreviewed
debt, not evidence that the runtime consumer has been qualified.

The existing whole-quote scanner in
`tests/test_quoted_annotation_policy_ratchet.py` inventories every whole string
annotation in `src/lawvm/core`, including marked ones. It matches registered
exceptions exactly and compares remaining debt by path, qualified symbol,
annotation/marker fingerprint and multiplicity. Lines are diagnostic only.
`tests/data/quoted_annotation_debt_baseline.json` retains the existing sites;
removing a site cannot buy a different one. Baseline maintenance requires
reviewing the exact delta, not automatically approving newly discovered sites.
This bounded scanner does not claim coverage of nested string references or
PEP-695 aliases; the half-quoted union curtain remains separate. All semantic
profile code remains subject to PY-001 regardless of scanner scope.

A parse/read/inventory failure or a missing/empty required root raises
`QuotedAnnotationScanError`; it cannot be reported as zero findings. Inspect
its actual output with:

```bash
uv run python tests/test_quoted_annotation_policy_ratchet.py --check
```

Annotation introspection may execute code. VALUE, FORWARDREF and STRING are not
general safety guarantees; a real consumer declares unresolved-name behavior
and tests it. Semantic compilation does not evaluate annotations for authority
or codecs. See [Python annotationlib](https://docs.python.org/3.14/library/annotationlib.html).

## Ruff UP allowlist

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
