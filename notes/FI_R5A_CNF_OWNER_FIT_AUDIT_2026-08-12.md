> **Status (2026-08-12):** R5a owner-fit audit banked.  The existing CNF
> foundation is sufficient for a bounded structure/text profile once an
> owner-bound selected state exists; no FI-local CNF carrier is justified now.
> R5b waits on R4/selected-state ownership, and R5c remains blocked.

# FI R5a canonical-normative-form owner-fit audit

## Decision

Reuse the existing core CNF stack.  Do not copy it into Finland and do not
add the proposed quartet of parallel E0 carriers.  A structure/text snapshot
can be represented as a conservative CNF projection/account, but only after a
selected-state owner supplies the exact state/context roots and a complete
node binding.  The current FI replay dossier deliberately remains blocked at
that seam.

## Owner-fit matrix

| Requested structure/text field or disposition | Existing typed owner | Fit / boundary |
|---|---|---|
| immutable structural kind | `CNFStateUnit.kind` → `CNFProjectedUnit.kind` | covered by the conservative profile |
| normalized owned text/content | `CNFStateUnit.text_payload` and profile NFC/line-ending rules | covered; source prose is not re-read |
| full legal address | no field in `CNFStateUnit`; adapter `order_key` is only a structural visit locator | **gap**: a selected-state owner must supply a typed address facet/crosswalk; never use address as intrinsic identity |
| child ordering / parent structure | `CNFStateUnit.order_key` and `parent_identity` | covered as selected-state-owned structure; adapter order is positional evidence only |
| branch/language/profile context | `CNFSelectedStateContext` and `CNFProfile` | covered once exact context/account heads are supplied |
| intrinsic entity/incarnation identity | `CNFNodeIdentityBinding` → `CNFIntrinsicIdentity` | intentionally excluded from the bounded structure/text claim; owner must provide it to enter the identity-bearing carrier |
| occupancy / continuity / lineage | `CNFNodeIdentityBinding.occupancy`, `IdentityLedger`, CNF owner qualification | intentionally excluded; missing owner is a typed blocker, not inferred from text/presence |
| source interpretation / legal action | no CNF owner | intentionally excluded; CNF consumes selected legal state only |
| total input/output/disposition population | `CNFProjection` + `CNFDispositionRecord` + `CNFResidual` | covered; independent expected-universe checker remains required for a clean claim |
| witnesses and residuals | `CNFWitness`, `CNFResidual`, `CNFCheckReport` | covered and non-authorizing |
| profile/state/account roots | `CNFProfile`, `CNFSelectedState`, `CNFAccount` | covered; roots are derived only after owner-bound inputs |
| independent verification | `cnf_checker` / `CNFIndependentCheckResult` | covered when external expected universe/root is supplied |
| FI replay dossier | `finland.cnf_replay_dossier.replay_result_to_cnf_dossier` | evidence-only partial owner; emits missing selected-state/context blockers |

## Real FI boundary

The existing real-replay dossier adapter consumes materialized IR, timeline
rows, and migration evidence from `ReplayProducts`, but FI supplies no
intrinsic node bindings, occupancy owner, selected-state root, history head,
source-account head, or transition-account head.  The real dossier therefore
qualifies as `BLOCKED` with the exact `MISSING_SELECTED_STATE_ROOT` and
`MISSING_CONTEXT_BINDING` blocker family.  This is the correct result; deriving
identity from eIds, labels, position, rendered text, or a structural IR hash
would violate the CNF boundary.

The full legal-address gap is upstream of CNF.  A future selected-state owner
must carry a typed address projection (or a separately checked address
crosswalk) beside each CNF unit.  It must not weaken `CNFIntrinsicIdentity`,
make `order_key` an identity, or teach CNF to parse/reconstruct addresses from
rendered text.  If that owner cannot provide the facet without changing the
core selected-state waist, the fallback is a snapshot-local input carrier,
not a second CNF compiler.

## Closure and stop conditions

`no_new_carrier_required` is banked for the CNF projection/account/checker
itself.  R5b cannot start until R4 supplies an owner-bound selected state (or
an equivalently strong existing owner) with exact context, legal-state root,
address crosswalk, node identity/occupancy disposition, and complete expected
population.  R5c remains blocked until a real creation/lineage/occupancy owner
exists; a structure/text match must continue to emit
`cnf_entity_state_not_computed` rather than imply continuity.

No CNF code, replay wiring, public schema, or mutation authority was added by
this audit.  The existing CNF foundation/checker and real FI dossier tests
remain the verification surface.
