# Finland frontend (`lawvm.finland`) — agent contract

**Authority:** Repository root [`AGENTS.md`](../../../AGENTS.md) and [`src/lawvm/core/AGENTS.md`](../core/AGENTS.md). This file specializes Finland only. It does not weaken root rules.

## Ownership

The Finland frontend owns the full FI lane **acquisition → adjudication**: cleaning, parsing, payload normalization, elaboration, local source-pathology, lowering, and FI oracle comparison. Shared replay semantics and PIT materialization remain in core.

**Do not** treat Finland as the template to copy blindly into other jurisdictions. New frontends follow contract-first [`jurisdiction_starter/`](../../../jurisdiction_starter/).

## Serialized FI waist (one writer)

Serialize tasks that touch:

- `apply_resolved_op`
- FI apply / replay / registry waist files
- Strict-profile plumbing on the FI path

Safe parallelism is disjoint dirs, projection-only work, or specs/fixtures — not competing edits on the waist. See root `AGENTS.md` §5.

## Normative FI specs

| Topic | Spec |
|--------|------|
| Elaboration architecture | `notes/FINLAND_FRONTEND_ELABORATION_ARCHITECTURE.md` |
| Clause AST | `notes/FINLAND_CLAUSE_AST_SPEC.md` |
| Payload IR | `notes/FINLAND_PAYLOAD_IR_SPEC.md` |
| Elaboration rules | `notes/FINLAND_ELABORATION_RULES.md` |
| References | `notes/FI_REFERENCE_CATALOGUE.md` |
| Conformance corpus | `notes/CONFORMANCE_CORPUS.md` |

## Corpus and worktrees

- Reproducibility is **archive-first**: local statutes under `data/*.farchive`.
- Gitignored `data/*.farchive` symlinks must be **recreated in git worktrees** or corpus shards fail.

## Scaffolding and compatibility

Compatibility layers, shadows, and scaffolds obey root `AGENTS.md` §2.6a: name the seam they exercise, buy evidence or a falsifier, **no second compiler**, delete or replace when the real owner exists. Operational usefulness does not grant replay authority. Exact-source qualification obeys root §2.6c: label it, give it a replacement criterion, and do not add another statute-specific recognizer.

## Verification

- Default FI change cone: `./scripts/ci.sh --affected <fi paths>` (or the Finland / ingest shard named in the packet).
- Diagnostic or exact-counterexample runs must be labeled incomplete; they are not the reliance merge.
- **Tip-banked reds:** if failures reproduce with the candidate removed and are already banked as tip/inherited debt, label the residual in the report — do not expand the lane into unrelated tip repair. Unattributed or candidate-introduced reds still block.

Full reliance merge: `./scripts/ci.sh` after integration.
