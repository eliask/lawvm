---
spec_version: '0.5'
schema: lawvm.provision_state.v1
status: draft
---

# Provision-state 0.5 draft

This version extends the [0.4 provision-state contract](SEAM_SPEC_PROVISION_STATE.md)
at SHA-256 `0f77f5e5d89c792e5ecbd896aaeef95a1cd94e88a22d6ef5aee5b8b4433e3f19`.
The remaining 0.4 provisions apply. Adoption as an outward contract requires
owner ratification. Readers choose the contract using the exact schema and
version. Stored 0.4 results retain their original shape and hash rules.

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

An exact `resolved_address` and the corresponding selection address may
carry `root` and `ordinals` when present on the resolved address. Both
members and the full timeline-integrity block enter the state hash at
their existing positions in §3. Ordinary responses without these address
discriminators or break evidence retain the 0.4 state hash.

The selected temporary window's schedule carries a structured
`interval.target_address` and the deferred `occupant_op_id`. Its write
and scheduled version identifiers bind the structured address, operation
and existing interval data. The schedule remains auxiliary evidence
excluded from the derived state hash. A certificate checks the complete
projected break or schedule against the separately committed finding.
That check establishes inclusion in its own bundle ledger.
