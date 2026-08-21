> **Status (2026-08-21):** Current. **Informative** rationale companion.
>
> **Normative obligations** live only in
> [`LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md).
> This file explains why; it creates no independent MUST.

# LawVM Python Rationale 0.9

## 0. Purpose

Collect rejected alternatives and short explanations so the normative standard
can stay shorter over time. Edition 0.9 still embeds much rationale inline;
this file is the Phase B home for expansions and the 1.0 extraction target.

## 1. Governing insight

A semantic-waist value must be nominal and closed, explicit in inputs and
policy, deeply owned and immutable, explicit about population/order/identity,
total and typed in failure, and independent of ambient Python behavior.

That is a standard-defining rule for consequential semantic systems, not mere
house style.

## 2. Why three profiles

- Pretending all Python must satisfy semantic-core restrictions is false and
  unenforceable at boundaries.
- Letting boundary dynamism leak inward because “Python is dynamic” destroys
  the waist.
- Boundary duty: terminate hostile/dynamic objects into owned values before
  semantic reliance.

## 3. Rejected alternatives (summary)

| Alternative | Why rejected |
|---|---|
| Universal `Either` / `Result` as the only failure channel | Can still encode the wrong codomain; invents success-shaped paths for defects |
| Frozen outer dataclass alone | Nested mutable aliases remain; need deep ownership |
| Dict insertion order as semantic precedence | Ambient / representation accident |
| Decorator contracts (`icontract` et al.) as sole enforcement | Disappear under `-O`; exception control flow; reflection |
| mypy plugin as language owner | Checker frontend ≠ obligation owner |
| Custom `.lawpy` syntax (premature) | Needs impossibility proof across ≥2 maintained propositions |
| Broad `X\\d+` bans for queue scrub | Corrupts legal witnesses and provision labels |
| Silent omit from populations | Indistinguishable from successful absence |

## 4. Outcome algebra preference

```text
make invalid states unconstructible
→ proposition-specific sums for legitimate alternatives
→ accumulate outcomes where the denominator matters
→ translate third-party exceptions only at their boundary
→ keep invariant defects exceptional
```

## 5. Further reading in the normative file

Long worked examples still live beside their PY-* rules in the 0.9 language
standard (PY-142 exhaustiveness, PY-400 codomain, PY-121 deep ownership, …).
Phase B/C extraction into this file continues as editorial bandwidth allows;
moving prose here must not change obligations.
