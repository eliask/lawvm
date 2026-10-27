> **Status (2026-08-21):** Current. Normative for the LawVM repository.
>
> **Kind:** LawVM Reference Profile for
> [`LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md)
> edition **0.9** (publication-candidate toward 1.0).
>
> **Authority:** applies the language standard to this repository. Does not
> mint replay, publication, schema, or certificate authority.

# LawVM Python Reference Profile 0.9

## 0. Purpose

The language standard defines mechanism obligations. This profile records how
**LawVM** applies them: runtime floor, package→profile assignment, LawVM noun
mapping, exception-register location, library dispositions, and the honest
conformance claim for the current tree.

External adopters use the language standard +
[`LAWVM_PYTHON_CONFORMANCE.md`](LAWVM_PYTHON_CONFORMANCE.md). They do not need
this file unless they are working inside LawVM.

## 1. Runtime and annotation floor

| Fact | LawVM value |
|---|---|
| Runtime | CPython **3.14** |
| Annotations | PEP **649** deferred annotations |
| Forbidden | PEP 563 (`from __future__ import annotations`) |
| Typing extras | stdlib `typing` only in `src/lawvm` (no `typing_extensions`) |

## 2. Domain noun mapping

When reading domain-neutral wording (now or after a future editorial noun
pass), LawVM instantiates:

| Core / general noun | LawVM meaning |
|---|---|
| domain-semantic state | legal text / history state |
| semantic transition | legislative amendment or temporal operation |
| state-transition admission | exact-state replay admission |
| outward reliance / publication claim | publication, currentness, or certificate claim |
| domain-effective instant | legal instant |
| computation account | LawVM evidence / residual / finding account |

The 0.9 monofile still uses LawVM nouns in many rules; this table is the
current LawVM reading of domain-neutral nouns. Full noun generalization of the
core text is optional editorial hygiene, not a ratification gate.

## 3. Profile assignment (LawVM paths)

Source of assignment: the existing module-role / import-graph inventory.
Do not create a hand-maintained universal YAML architecture registry.

| Path / role | Profile |
|---|---|
| `src/lawvm/core/**` | **semantic** (always) |
| Frontend / shared modules owning source meaning, compiled meaning, planning, binding, admission, mutation, history, materialization, identity, conservation, checking, sealing, or a semantic stage account | **semantic** |
| Named acquisition, filesystem, network, subprocess, provider, plugin, codec, storage, API, projection adapters | **boundary** |
| `src/lawvm/tools/**`, repository scripts, audits, migrations, benchmarks, generators, tests | **tooling** |

Rules:

- A module assigned semantic cannot weaken itself with a local comment.
- A boundary or tooling function may voluntarily follow the semantic profile.
- A semantic symbol inside a boundary module follows the semantic profile.
- Moving a symbol to a looser-profile module does not change its proposition;
  the role inventory and consumer graph must agree.
- Unknown or disputed role → stricter profile until adjudicated.

Enforcement mapping: [`LAWVM_PYTHON_ENFORCEMENT_SPEC.md`](LAWVM_PYTHON_ENFORCEMENT_SPEC.md).

## 4. LawVM semantic constitution pointers

Language mechanisms are subordinate to LawVM domain contracts:

1. `AGENTS.md` — inference, mutation, discard, downgrade, authority.
2. `notes/LAWVM_PIPELINE_CONTRACT.md` — planes, phases, waists, seams.
3. Proposition-specific specs — subjects, populations, identities, policy.
4. `notes/DISCIPLINE_GATES.md` — live / falsifiable / monotone gates.

Process docs (`AGENTS.md` §5, `docs/AGENT_CLIENTS.md`, lane queues) do **not** amend PY-* obligations.

## 5. Exception register and shrink-only banks

| Artifact | Role |
|---|---|
| `tests/data/lawvm_python_exception_register.json` | Exact registered deviations |
| Shrink-only baselines under `tests/data/` named in the enforcement spec | Residual debt inventories (not language obligations) |

A project with shrink-only banks for prohibited semantic mechanisms **targets**
the standard; it does not claim strict conformance (see conformance doc).

## 6. Library dispositions (LawVM)

| Library / tool | Disposition |
|---|---|
| `icontract` | Forbidden in semantic profile; tooling only as redundant instrumentation over a pure function; see PY-313 LawVM note in the language standard |
| CrossHair / Z3 / Nagini / Lean | Verification Extension evidence only; never mutation/publication authority |
| mypy/ty plugins | Optional editor frontends later; not language owners |

## 7. Current LawVM conformance claim

```text
LawVM targets LawVM Python language and execution standard 0.9
(publication-candidate toward 1.0).

Registered deviations and shrink-only residual banks are listed in the
enforcement specification and exception register. Deletion owners remain
on those artifacts.
```

Do not claim “conforms to 1.0” while residual banks or unregistered debt remain.

## 8. Suite map

| Document | Role |
|---|---|
| `LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md` | Normative mechanism obligations (0.9) |
| This file | LawVM application / paths / claim |
| `LAWVM_PYTHON_ENFORCEMENT_SPEC.md` | How LawVM currently checks |
| `LAWVM_PYTHON_CONFORMANCE.md` | Claim protocol (adopters + LawVM) |
| `LAWVM_PYTHON_RATIONALE.md` | Informative why / rejected alternatives |
| `LAWVM_PYTHON_VERIFICATION_EXTENSION.md` | Experimental Contract IR / formal-check projection and qualification programme |
| `tests/data/lawvm_python_rule_index.json` | Machine rule index (generated) |
