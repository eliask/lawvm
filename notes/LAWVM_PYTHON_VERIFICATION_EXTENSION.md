> **Status (2026-08-21):** Current. **Experimental** verification extension
> **0.1** for LawVM Python.
>
> **Normative stable non-authority rules** remain in the language standard
> (§11 stub). This file owns Contract IR / refinement / solver programme detail
> that is **not** frozen for edition 1.0.
>
> **Non-authority:** proof and checker outputs never grant mutation, serving,
> publication, schema, or certificate authority.

# LawVM Python Verification Extension 0.1 (experimental)

## 0. Purpose

LawVM Python is stock CPython 3.14 syntax and runtime plus a **custom static
language** layered over it — analogous to a safe subset with extra statically
checked propositions, not a new `.lawpy` parser/transpiler/runtime.

```text
LawVM Python language selected
    ≠
all existing LawVM code already conforms
```

This extension may evolve without destabilizing language-standard rule IDs.

## 1. Return-to-core gate

Contract IR and related machinery return to the stable language core only after:

1. at least two maintained production propositions use them;
2. stable syntax and obligation semantics;
3. a real checker consumer;
4. an independently reviewed trusted-computing-base statement.

### PY-900 — five extension families stay distinct

Do not collapse the following into one “super type” or universal metadata bag:

| Family | Expresses |
|---|---|
| Nominal types | What kind of value this is |
| Refinement types | Which values of the base type are admissible |
| Typestate | Which phase or assurance state a value has reached |
| Effects / ownership | What execution may read, write, retain, or mutate |
| Contracts / proofs | Relations among inputs, outputs, populations, and states |

They lower into one small closed **Contract IR** (subject, refinements,
population, effect, transition, failure, nonclaim obligations) owned by the
checker lane — not by a proposition-specific account and not by runtime
Python introspection.

### PY-901 — layering

1. **Strict subset (language standard profiles):** hard-zero negative rules.
2. **Nominal / algebraic types:** frozen closed carriers and outcome sums.
3. **`Annotated` refinements:** closed frozen metadata carriers (`RefinedBy`,
   `PopulationLaw`, …) extracted from the source AST into refinement records.
   Metadata must not be strings or lambdas. Do not import the semantic module
   or call `typing.get_type_hints()` to obtain contract authority.
4. **Function/phase contracts:** named obligation IDs on restricted docstring
   or comment surfaces (PY-803); never free-form evaluable expressions.
5. **External verifiers:** CrossHair, selected Z3, optional Nagini or Lean for
   kernels — emit evidence reports with exact proof strength and nonclaims.

### PY-902 — no mypy-plugin foundation; no premature custom syntax

Ordinary Python typing plus a LawVM-owned AST/Contract-IR checker is the
foundation. A mypy/ty plugin may be a redundant editor frontend later; it is
not the sole language owner.

A custom Python superset or separate `.lawpy` language is gated on a concrete
impossibility result: at least two real maintained propositions require the
same property, and that property cannot be represented soundly through
nominal types, `Annotated` refinements, restricted contract declarations, and
an external verifier.

## 5. Positive language goal

```text
what proposition this function owns
what its complete population is
what identity/order/effect laws apply
what it preserves
what its failure algebra is
what it explicitly does not establish
what checker can falsify or prove each claim
```

Bounded first-experiment details and stop conditions live in enforcement and
 evidence — not as silent wideners of the language standard.
