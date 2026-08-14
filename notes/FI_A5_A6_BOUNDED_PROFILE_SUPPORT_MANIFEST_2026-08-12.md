> **Status (2026-08-12):** R0 support manifest for the exact, evidence-only
> FI witness `fi.a5.closed_pair.2026_87.v1`. This is a bounded profile record,
> not a family claim, source-currentness claim, public claim, authority permit,
> or source-group atomicity proof.

# FI A5/A6 bounded profile support manifest

## Pinned run

- integration head used for this recheck: `eb7577009`
- profile: `fi.a5.closed_pair.2026_87.v1`
- affecting work: `2026/87`
- affected work: `2023/127`
- observation rule: `fi.ordinary_operation_account.a6_sequential_nonatomic.v1`
- source-group disposition: `sequential_nonatomic`
- atomicity: `source_group_atomicity_unproved`
- authority: none; every profile carrier reports `replay_authorized=False`

The bounded replay helper on this head produced the following content-addressed
roots. They are included so that the profile is not just a count claim:

| Carrier | Root / identity |
|---|---|
| source artifact hash | `sha256:5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae` |
| A3 source population | `sha256:0e557b33de91afc57da35b5cc5459f310134d597bdd84023f6a7a3c7c5b93ba6` |
| A3 dossier | `sha256:85e55b8f3aea7c0fe8f9a2e5164ed3375e6844455e6c000b712748f431fcc68f` |
| A3 outer population | `sha256:ab434151a07e1715178ad47edc04e5cb65ee78bc1b4aa4729149d8441a0a5caa` |
| A3 group context | `sha256:beb89c0cc66d0cc5cdeeb7798130f5264b7422f776661d10c49309296891e00b` |
| A3 group context row | `sha256:fb69e6202733541b8a88c60123795edf6d24163d90793201328b781b6860de54` |
| subject/member 0 | member `sha256:99ff4fce16fe31078750c940768fece3b7d60453d2bfa0a0ecd42a633b8934c3`; subject `sha256:c252de4bf756616ef440d3839716ae22cf6583a476d4a757545e70469ff52bfe` |
| subject/member 1 | member `sha256:3987205a6a91b29f62c2d7064d5c99f779c19824f8cd68ff7452f9eacaf23ef7`; subject `sha256:d4dd6852f5fb9b54379ef81a222f39136b693bf13718042b958477fb0bdf5d61` |
| A6 singleton 0 | `sha256:593c8f701cb14d68b4a19cd8524ede9058820bdc5cfc4bb2761762eb96d6e689` |
| A6 singleton 1 | `sha256:06f16a73fe9f2be3501d066437d66936e75934152d851a699992f3b73e6d5e1c` |
| ordered continuity | `sha256:3d096ba434a4dbdb8293bb4a5b9cfdab068b44390baa7c968ac1b19ca56645be` |
| A6 batch | `sha256:4db41c753ab2b83bcf2df00252f4bb0432b94abb8fc4b798f125afbc5396c775` |

The actual apply observation chain was:

```text
op_0: before sha256:77b48e99cfcb267b9c0d14ac1cb4b59185ee3aba8f382d1d2c8e3ab92adb62e2
      -> after sha256:6b796a559e35e98f6e813163a022b2dad8c7d53b0d48cb4821041b3553cf18c9
op_1: before sha256:6b796a559e35e98f6e813163a022b2dad8c7d53b0d48cb4821041b3553cf18c9
      -> after sha256:79ef47a23d3593f1d42dd0fdc5ab95c2d54dcc6cc8ac1552ea887420f64c0789
```

Both source operations and both landed write receipts carried the same
context-qualified byte anchor:

```text
source_artifact_id = 2026/87
span_unit          = byte
byte_offset        = 3938
byte_len           = 9
quote_hash         = sha256:6513480c13f43653d01bb0899ab5633648436c0a7b9e712d5e0558610553add7
quoted bytes       = "3 ja 4 §"
```

## Bounded test matrix

The following bounded commands passed on the pinned head:

| Owner | Command | Result |
|---|---|---|
| source anchors | `uv run pytest -q tests/test_fi_source_anchor.py` | 25 passed, including the archive-backed real-source cases |
| A3/A6/checker | `uv run pytest -q tests/test_fi_ordinary_candidate_population.py tests/test_fi_ordinary_operation_account.py tests/test_fi_operation_account_qualification.py tests/test_operation_account_checker.py` | 96 passed |
| exact 2026/87 replay seam | selected `test_fi_replay_products.py` A3b/2023/127/terminal tests | 8 passed |

The helper-backed replay itself produced one valid A3 dossier, two singleton
subjects, two actual ordinary occurrences, one ordered continuity row, and a
closed two-member A6 account. The negative and sink-only tests retain typed
terminals and prove text/IR/timeline/receipt/finding noninterference.

## Availability and limits

`data/finlex.farchive` is a readable symlink in this worktree to the canonical
archive at `data/finlex.farchive` under the configured canonical data root. The
archive-backed direct source-anchor recheck therefore ran successfully; the
manifest records the symlink-resolved canonical path so a future clean-head
recheck does not confuse a worktree-relative path with archive absence.

This profile remains limited to two whole-section `REPLACE` members. It does
not qualify inserts, repeals, moves, renumbers, slot groups, text patches,
other frontends, currentness/keeper status, entity identity, public claims,
authority, or finality. Legacy A3 binder retirement and shared identity remain
gated by the inventory and independent old/new parity matrix.
