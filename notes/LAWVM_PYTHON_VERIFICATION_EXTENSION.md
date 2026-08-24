> **Status (2026-08-24):** Current. **Experimental** verification extension
> **0.2** for LawVM Python.
>
> **Normative stable non-authority rules** remain in the language standard
> (§11 stub). This file owns Contract IR / refinement / solver programme detail
> that is **not** frozen for edition 1.0.
>
> **Non-authority:** proof and checker outputs never grant mutation, serving,
> publication, schema, or certificate authority.

# LawVM Python Verification Extension 0.2 (experimental)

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

## 2. Proof strength and result stay distinct

Every formal claim names one exact proposition, subject, policy, population,
bound, encoding, and implementation relation. These strength classes do not
collapse:

```text
concrete-instance validation
bounded-model qualification
universal theorem
```

A successful bounded search is not a universal theorem. A theorem about an
abstract model is not a refinement proof about the Python implementation. A
concrete account check says nothing about subjects outside that account.
Consequently, no report may use an unqualified `proved` status.

Independently of strength, each run has one explicit terminal:

```text
valid
counterexample
unknown
unsupported
checker_defect
```

`unknown` and `unsupported` are absence of qualification, never false, benign,
or pass. A checker crash is `checker_defect`; it cannot be converted into a
semantic result. A counterexample is replayed through the domain carriers and
retained with the exact subject and symbol map.

## 3. Total formal-problem projection

The boundary from a LawVM computation to a formal tool is itself a typed,
versioned waist. A `FormalProblemProjection` binds at least:

```text
proposition id and exact subject root
producer computation and policy roots
complete population/account roots
intrinsic-domain-id <-> formal-symbol map
model bounds and explicit unsupported conditions
encoding id/version and encoding root
claimed strength and expected result algebra
```

Projection is total over the claimed input population. It may encode an item
or classify it as unsupported; it may not prefilter inconvenient rows, replace
intrinsic identity with an ordinal, truncate without changing the stated
bound, or reuse the producer predicate whose correctness it claims to check.
Canonical codecs and nominal carriers may be shared when the checker profile
declares them in its trusted computing base. Semantic decision code may not.

Formal results remain evidence for the proposition-local independent check in
`LAWVM_COMPUTATION_LIFECYCLE.md`. They never select law, repair an account,
grant admission, authorize mutation, or create a portable permit.

## 4. Technique routing

Use the smallest independent mechanism that matches the proposition:

| Mechanism | Best LawVM use | Required limitation |
|---|---|---|
| Hypothesis, metamorphic tests, exhaustive enumeration | executable invariants and small finite domains | test evidence, not a proof outside the generated/enumerated population |
| CrossHair | tiny pure Python kernels with closed contracts | no broad stateful or I/O-heavy phase claims |
| Z3 or cvc5 | finite account conservation, selection uniqueness, occupancy, ordering, and frame constraints | independent total encoding; retain unknown/unsupported |
| TLA+/TLC | lifecycle, atomicity, rollback, check, and publication protocols | model checking does not establish Python refinement |
| Alloy | bounded identity, topology, occupancy, and lineage falsification | bounded design evidence only |
| Datalog | generated census and dependency queries | projection/query aid, never legal authority |
| Lean | small stable mathematical kernels and encoding laws | only after the domain algebra and Python differential seam stabilize |

Apalache may provide a second bounded analysis of a stable TLA+ model. Dafny,
a universal formal DSL, whole-repository proof, and simultaneous adoption of
several theorem provers are outside this extension's current programme.

Encoding diversity is normally more valuable than merely running two solvers
over the same potentially wrong encoding.

## 5. First bounded pilots

The first combined formal-design pilot is compiler-source selection:

1. model candidate discovery, checkpoint closure, selection, exact read,
   check, and publication lifecycle in TLA+/TLC;
2. encode total selection/group uniqueness and conservation as an independent
   finite SMT problem;
3. run observation-only until the projection and counterexample replay are
   reviewed against the real owner;
4. delete the pilot if it only validates its own scaffold or requires a second
   source-selection compiler.

The first code-connected pilot is smaller: isolate the pure temporal selection
kernel, exercise it with Hypothesis and exhaustive enumeration, admit
CrossHair only while the contract remains tiny and pure, and measure the
falsifier with mutation testing. It does not revive the stale TLA overlay as a
Python refinement claim.

After `LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md` has a live total account, a shadow
SMT checker may validate contribution disposition, partial-order constraints,
group closure, applicability, and underdetermination. After
`LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md` has one real executor, a TLA+
lifecycle model may qualify exact-attempt admission, rollback, check, and
publication. State topology and lineage use Alloy first as bounded
counterexample searches. Lean remains deferred to stable tree, timeline, fold,
and canonical-encoding kernels.

Each pilot states before implementation:

```text
stop trigger
bank trigger
parity or replacement trigger
deletion trigger
```

Tests against a formal scaffold prove only the scaffold unless they drive the
real owner and replay the resulting counterexample through its domain types.

## 6. Qualification lifecycle and retained artifacts

Promotion is proposition-specific and monotone:

```text
OBSERVE
  -> REQUIRED_CI
  -> ENFORCING_SEAL
  -> SERVING_REQUIRED
```

Moving right requires an explicit ratification of the proposition, projection,
trusted computing base, resource budget, failure handling, and checker
mutation matrix. Timeouts or `unknown` in `OBSERVE` mean only that qualification
was not obtained. In a required lane they prevent the stronger check/seal;
they never erase the nominal computation. `SERVING_REQUIRED` is a separate
serving-policy decision and cannot arise from repeated green runs.

A retained SMT/model-check artifact binds canonical input bytes where
available, symbol map, solver/model-checker identity and version, options,
resource limits, result, model or counterexample, statistics, projection root,
and encoding root. Reproducibility does not expand the semantic claim.

## 7. Trusted-computing-base stop lines

Stop and review when a proposed checker:

- calls the producer's selection, binding, mutation, or account predicate;
- silently shrinks the population or replaces intrinsic identity with order;
- needs a generic ontology or durable schema chiefly to validate itself;
- treats timeout, unknown, unsupported input, or checker failure as success;
- lets a formal result branch replay, admission, or legal interpretation;
- claims Python conformance without a declared refinement/differential seam;
- formalizes a still-moving frontend grammar instead of its stable waist.

The first formal objective is a cheaper independent falsifier of one valuable
claim, not maximal notation or a repository-wide correctness slogan.

## 8. Positive language goal

```text
what proposition this function owns
what its complete population is
what identity/order/effect laws apply
what it preserves
what its failure algebra is
what it explicitly does not establish
what checker can falsify or prove each claim
```

Experiment execution detail and consultation evidence remain in enforcement
artifacts; this extension owns only the current
qualification doctrine and bounded programme. Neither silently widens the
language standard.
