---
spec_version: '0.5'
schema: lawvm.provision_state.v1
status: draft
---

# Provision-state 0.5 draft

This version extends the [0.4 provision-state contract](SEAM_SPEC_PROVISION_STATE.md)
at SHA-256 `25da486512b1250902d32c93ee68f64caa326b040a8d996f355393bbcf034544`.
The remaining 0.4 provisions apply. Adoption as an outward contract requires
owner ratification. Readers choose the contract using the exact schema and
version. Stored 0.4 results retain their original shape and hash rules.
The public reader and the certificate command continue to emit 0.4.
The experimental writer can be invoked with
`provision_state_spec_version="0.5"` to produce a draft bundle.

Each `timeline_integrity.breaks` entry and its `broken_at` witness carries
`target_address` and `op_id`. A known address uses the core legal-address
shape with ordered `path` and optional `root`, `ordinals`, and `special`.
An address object with no `root` refers to the body. A null address means
the source record could not prove an exact target. A null operation ID
means the original operation could not be identified. The displayed
section and chapter serve older label-only evidence. When an exact address
exists they agree with that address. A window includes the deferred
occupant's `occupant_address` and `occupant_op_id` using the same convention.
Retained breaks sort by effective date, amendment ID, diagnostic code, and
canonical JSON of the complete break. The first governing break is
`broken_at`. If no break governs the requested date, the earliest break
supplies the nonblocking warning.
An occupancy refusal takes its effective date from the observed operation.
A refusal with an unknown operation date governs every query in its scope.

An exact `resolved_address` and the corresponding selection address may
carry `root` and `ordinals` when present on the resolved address. Both
members and the full timeline-integrity block enter the state hash at
their existing positions in §3. Ordinary responses without these address
discriminators or break evidence retain the 0.4 state hash.

The selected temporary window's schedule carries a structured
`interval.target_address` and the deferred `occupant_op_id`. Its write
and scheduled version identifiers bind the structured address, operation
and existing interval data. The schedule remains auxiliary evidence
excluded from the derived state hash.

The experimental certificate reader recomputes each query's complete break
population from the separately committed findings, including when the served
row reports no breaks. Occupancy dates come from the observation. Other
dated breaks retain the replay lineage date in the finding ledger. A
materialized window retains its exact schedule delta there. Its claim must
agree with the window and any original occupancy refusal it reconciles.
Known refusal dates and window bounds inside the covered time scope are
committed interval boundaries, even when the legal text did not change.
The certificate universe currently identifies addresses by display string.
A row cannot distinguish multiple occurrences at the same displayed
address. The certificate reader withholds a row that overlaps such an
ordinal-scoped finding even if the row omits the ordinal. The live
response and its finding retain the ordinal. The certificate check
establishes consistency with the bundle's own ledger.
