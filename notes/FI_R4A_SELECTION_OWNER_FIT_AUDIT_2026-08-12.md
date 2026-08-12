> **Status (2026-08-12):** R4a banked as a real, non-authorizing owner-fit
> audit with a complete blocked four-cell account.  The temporal boundary is
> typed and archive-backed; the independent source/version population owner
> and portable version identity are not yet available.  R4b is not dispatched.

# FI R4a finite-selection owner-fit audit

## Pinned observation

The
archive is present through the repository `data/finlex.farchive` symlink; no
synthetic timeline or source bytes were introduced.

The exact target keys are `section:3` and `section:4` in `2023/127`.  The
runtime replay exposes 26 rooted address-keyed `ProvisionTimeline` objects;
each target timeline has exactly two typed `ProvisionVersion` rows:

| target | version 0 | version 1 |
|---|---|---|
| section 3 | effective `0000-00-00`, enacted `2023-01-26`, permanent, content `d090d6bafbbebcf16aee169ee4d5858e12ead7ab11f5620768843a3ca15150fa`, no source | effective `2026-01-26`, enacted `2026-01-22`, permanent, content `0461da12ff954876df988a82e41accdd001d79ba53a1729c4290784a7d87b973`, source `2026/87`, operation sequence 1 |
| section 4 | effective `0000-00-00`, enacted `2023-01-26`, permanent, content `d96027902ebe2b656abda6b0768d8448e810278e1ee0cc3c127192f78ac72cd2`, no source | effective `2026-01-26`, enacted `2026-01-22`, permanent, content `c680cef14bbb858b744f39530012b5e998a6e43db85104653e8687d69b4f543a`, source `2026/87`, operation sequence 2 |

For audit reproducibility, the ordered version rows yielded observation
digests `sha256:61c3dca59cde77752676e3a85e60dffaa4630ee392fc84bd36d080e10e039de4`
(section 3) and
`sha256:9979267f4683933322767725346d2d1a441b57d7ec54d1727da3d8204c3f2d45`
(section 4).  These are bounded audit digests, not a new production timeline
root or version identity.

The existing typed selector independently returns `selected/background` for
all four cells:

| target | 2026-01-25 | 2026-01-26 |
|---|---|---|
| section 3 | base content, one eligible candidate | amendment content, two eligible candidates |
| section 4 | base content, one eligible candidate | amendment content, two eligible candidates |

The boundary itself is not an estimated date: the real path emits
`TIME.TYPED_EFFECTIVE_DATE_AUTHORITY` and
`TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED`, with the byte-anchored
`2026/87` entry-into-force clause and a typed `2026-01-26` operation-group
event.  That is evidence for the candidate date, not a substitute for the
selection population owner.

## Owner-fit matrix

| R4a requirement | Existing owner | Result |
|---|---|---|
| exact address/lineage resolution | `ReplayResult.timelines` keyed by `LegalAddress`, plus the core timeline/migration ledger | target keys resolve exactly; no broadening observed |
| version selection | `core.timeline_selection.select_active_version_ex` and `VersionSelectionCoverage` | existing owner covers the four observed cells and preserves candidate counts/rails |
| fixed temporal boundary | FI typed entry-into-force authority and promoted `TemporalEvent` | qualified evidence; both operations and both target timelines agree |
| complete version population root | no independently supplied FI selection-population carrier | **blocked**; replay timelines are producer output, not an external expected universe |
| intrinsic portable version discriminator | `ProvisionVersion` exposes content/effective/source fields but no committed version-id owner | **blocked** as `portable_version_id_not_computed`; content hashes remain evidence only |
| independent population checker | `selection_universe_checker_rc0` exists and is read-only | checker requires externally owned members, expected census, trust anchor, and roots; no FI owner supplies them |
| source/currentness admission | `FiReplaySourceHistoryQualification` | real result is `NOT_COMPUTED` with source-account, source-universe, source-policy, and currentness owner commitments missing |
| question/policy root independent of result | substrate selection profiles/universes exist | no FI bridge commits the two addresses, two dates, policy, and complete population before selection |

## Four-cell result and stop boundary

The four selector answers are a useful runtime observation, not a qualified
finite-selection dossier.  The account is blocked uniformly because the
population root and portable version identities are absent, and the replay
source-history result is explicitly `NOT_COMPUTED`.  In particular, the
selected value is not allowed to define its own expected universe, and the
`2026-01-26` date is not imported from a source-history label.

The resulting R4a terminal is therefore:

```text
question                  fi.2023_127.section_3_4.v1
cells                     4 (two targets × two dates)
temporal_boundary         typed_fixed_date, 2026-01-26
timeline_population       observed 2 rows per target; independent root missing
version_identity          portable_version_id_not_computed
source_history            not_computed
selection_status          observed selected/background in all four cells
qualification             BLOCKED
replay_authorized         false
```

No FI selection carrier, selector wrapper, or shadow compiler is added.  R4b
must wait for an owner to supply the exact expected population/trust-anchor
crosswalk (or a reviewed decision to keep the cells permanently blocked).
R4c remains conditional on two independently checked selection accounts.

## Verification

- Real archive-backed replay and four-cell selector census: passed.
- Existing finite-selection shadow/universe/qualification suite and timeline
  selection contract suite: **92 passed**.
- No replay/apply state, receipt, timeline, or authority mutation was made.

This note is descriptive evidence only.  It does not mint a finite-selection
identity, a selected-state root, a CNF projection, or a public claim.
