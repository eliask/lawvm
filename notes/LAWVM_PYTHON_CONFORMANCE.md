> **Status (2026-08-21):** Current. Normative **conformance protocol** for
> claims against the LawVM Python language and execution standard.
>
> **Companion:** [`LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md)
> edition **0.9**.
>
> **Non-authority:** a conformance claim is not replay, publication, schema,
> or certificate authority.

# LawVM Python Conformance 0.9

## 0. Purpose

This document defines how a project may **claim** use of the LawVM Python
language and execution standard: units of conformance, profile maps,
deviations, evidence, and claim language.

## 1. Normative strength vocabulary

When the language standard or this protocol uses:

| Word | Meaning |
|---|---|
| **MUST** / **MUST NOT** | Required for the stated claim class |
| **SHOULD** / **SHOULD NOT** | Deviation requires an explicit public rationale in the conformance record |
| **MAY** | Permitted |
| **Informative** | Rationale or example; no independent conformance obligation |

Edition 0.9 prose still mixes older “prefer / discouraged / normally” wording in
places; treat hard-zero / forbidden / required language as **MUST**. Normalizing
every rule header to uniform MUST/SHOULD/MAY vocabulary is optional editorial
hygiene and is **not** a §10.5 ratification prerequisite.

## 2. Units of conformance

A claim names:

1. **Edition** — e.g. `0.9` or (after ratification) `1.0`.
2. **Scope** — exact paths/packages covered.
3. **Runtime profile** — e.g. `cpython-3.14`.
4. **Profile map** — each in-scope module → `semantic` | `boundary` | `tooling`.
5. **Deviations** — empty, or a public register of permitted exceptions.
6. **Evidence** — how obligations are shown (see §5).

## 3. Claim classes

### Strict conformance

```text
Conforms to LawVM Python Standard <edition>
scope: <exact paths/packages>
profiles: <exact mapping>
registered deviations: none
```

### Qualified conformance

```text
Conforms to LawVM Python Standard <edition>
with the publicly registered deviations at <artifact>
```

Valid only for rules whose metadata permits a registered deviation.

### Adoption / targeting

```text
Targets LawVM Python Standard <edition>
```

Use when residual violations, shrink-only banks, or unregistered debt remain.
**LawVM’s current honest claim is targeting 0.9** (see Reference Profile §7).

## 4. Machine-readable record (recommended)

```toml
standard = "lawvm-python"
edition = "0.9"

scope = [
  "src/example/core/**",
]

runtime_profile = "cpython-3.14"

profile_map = "conformance/profiles.json"
exceptions = "conformance/exceptions.json"
evidence = "conformance/evidence.json"

claim = "targets"  # or "strict" | "qualified"
```

## 5. Evidence classes

| Class | Examples |
|---|---|
| Static type evidence | ty/mypy on scoped packages |
| AST / import-graph evidence | hard-zero curtains, profile assignment |
| Runtime invariant | constructor / post-init failures |
| Adversarial test | worst-case regex, hostile boundary objects |
| Production-path falsifier | guard fires on the maintained path |
| Manual semantic review | cone review with recorded disposition |

Green CI alone is not a strict-conformance claim.

## 6. Rule index

`tests/data/lawvm_python_rule_index.json` lists PY-* ids, titles, profile
hints, and summaries generated from the language standard. The Markdown remains
normative; the index must not invent obligations.

## 7. External dry-run

A minimal non-LawVM package under
`examples/lawvm_python_standard_adoption/` demonstrates claiming **targets**
0.9 from the public notes alone (no `AGENTS.md` / `CLAUDE.md` required for the
claim record). It is illustrative, not a second language owner.
