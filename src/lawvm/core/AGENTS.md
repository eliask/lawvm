# Core (`lawvm.core`) — agent contract

**Authority:** Repository root [`AGENTS.md`](../../../AGENTS.md) is the operating contract. This file specializes it for `src/lawvm/core/` only. It does not weaken, override, or replace root rules.

## Ownership

Core owns proven-shared primitives:

- `LegalAddress`, IR / `IRNode`, and **tree_ops** (all legal-structure mutation)
- Timeline, PIT materialization, canonical op-effect carriers
- Migration / lineage semantics, structural invariants
- Finding / evidence contracts and the **authority / branch axis**

Jurisdiction frontends own acquisition → parse → elaborate → lower → local pathology → oracle adjudication. Core does **not** interpret frontend-local drafting idioms.

## Boundaries

- **Never** grow a hidden replay kernel in a frontend for a problem that belongs in core.
- **Never** promote jurisdiction-local idioms into core before the shape is proven **cross-frontend** (`notes/CROSS_JURISDICTION_ARCHITECTURE.md`).
- All mutation goes through **tree_ops on `IRNode`**. **Never** mutate parsed source trees (e.g. lxml) after parse — PIT materialization depends on the IR-native invariant.

## Serialized waist (one writer)

These concerns are not cherry-pick-commutative. Serialize every change that touches:

- `apply_resolved_op` and apply-resolution plumbing
- Permit / authorization lifecycle
- Receipt-root canonicalization
- Finding registry
- FI strict-profile plumbing where it crosses the shared waist

Lane discipline and parallel-work rules live in root `AGENTS.md` §5; semantic invariants in §1–§2. Client invocation: `docs/AGENT_CLIENTS.md`.

## Before new carriers

Before adding a carrier, schema, identity, or “capability”: **search for an existing canonical owner and reuse it.** Authority-spine duplication is **STOP** — adjudicate, do not greenfield a parallel permit chain.

## Verification

| Scope | Gate |
|--------|------|
| Timeline / output / occurrence work | `./scripts/ci.sh --shards core_timeline` |
| Reliance merge / tree-wide boundary change | Full `./scripts/ci.sh` |

Use `uv run` for Python tools; never raw `pytest tests/` as a gate (see `tests/AGENTS.md`). RAM-cap heavy runs per `scripts/ci.sh` (fail closed if isolation unavailable).

## Spec pointers

- `notes/CROSS_JURISDICTION_ARCHITECTURE.md` — core vs frontend
- `notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md` — apply waist, receipts, conservation
- `notes/CANONICAL_OP_SEMANTICS.md` — op meaning
- `notes/REPLAY_INVARIANTS_AND_FAILURE_MODEL.md` — replay phases and failures
