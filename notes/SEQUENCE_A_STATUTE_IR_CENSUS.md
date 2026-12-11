# equivalence-census universal STATUTE IR-equivalence disposition census (independent PDF↔XML lane)

Recorded from a LIVE run of the frozen machinery at revision `85a11545` (below). Every number below is DERIVED from that run, not hand-typed; the cross-repo publish lane that emitted this artifact has since been removed from this checkout, so this file is the frozen record, not a reproducible emit. The headline is the full CENSUS (R / C=0 / U by reason); REFERENCE_EXACT is a DISCOVERED residual reported inside it, never a percentage.

## Denominator honesty: a PRE-DECLARED PILOT SLICE of the statute corpus

- The farchive holds **59720** `sd` original-statute XML references, but a same-document, born-digital full-text statute **PDF** exists for only **1** of them (~0.0017% of the XML corpus). The per-statute PDFs the farchive otherwise holds are attachment media, not full-text statute bodies. So the honest available denominator for an INDEPENDENT PDF↔XML statute census is this tiny slice — reported as a PILOT, never as the whole corpus.
- Growing the slice is an ACQUISITION task (fetch the opendata full-text statute PDFs at scale), surfaced as explicit future work — NOT a lowerer change.
- Objective criterion (locator-only, re-derivable): ((2018, 1121),).
- Frozen statute count: **1**.
- Code revision (frozen machinery): `85a11545c4515a58cb7381287e7fa7b1db5ed9ee`.
- Frozen slice digest (sha256 over sorted [number, year, pdf_sha256, xml_sha256]): `3f7770a4f1e7813669846f53a9812ca1b6bf7ec184a8630924de8851cec80a51`.
- Assessed source strata (a CLASSIFICATION, never a pre-filter — every stratum stays in N):
    - `born_digital`: 1

## The complete disposition census

- **N (total section units, universal — no candidate dropped): 15**
- **REFERENCE_EXACT (reliance-grade, wire): 0**
- **CORROBORATED: 0** (mandatory in v1 — no cell may carry Corroborated; no corroboration producer exists yet)
- **UNRESOLVED: 15**
- R + C + U = 0 + 0 + 15 = 15 = N = 15

Wire census by class:

- `unresolved`: 15

Wire census UNRESOLVED by reason (the honest tail):

- `content_difference`: 15

RX=0 is the EXPECTED honest shape: statute SECTION bodies are long prose, and two independent readings (pdfium text-layer spine vs lxml XML) do not coincide byte-for-byte under the strict empty-fold relation — the XML carries the section-number token and the pdfium layer carries reading-order / soft-hyphen artefacts. This demonstrates CENSUS CLOSURE (every section is a typed terminal disposition), not a coverage claim.

## Occurrence-conservation reconciliation (the denominator is auditable per side)

The denominator reconciles as **N == S + R + E − P**:

- S (source section occurrences): 15
- R (reference section occurrences): 15
- P (two-sided matched-pair units): 15
- E (standalone sentinel units, no occurrence): 0
- S + R + E − P = 15 + 15 + 0 − 15 = 15 = N = 15

## The honest claim


## What this does NOT claim

- This does NOT claim any %/coverage/WER/"nearly verified".
- NOT that the statute is verified — RX=0 means NO section reached reliance-grade exactness.
- NOT that born-digital was a filter (it is an assessed stratum).
- NOT that unresolved cells are probably benign.
- NOT any per-cell probability or reliance threshold.
- C=0 reflects that NO corroboration producer exists yet, not a model failure.
- This is a PILOT slice (one statute) — NOT a whole-corpus statute result. The farchive holds statute XML at scale but almost no full-text statute PDFs; growing the slice is an ACQUISITION task (fetch the opendata full-text statute PDFs), explicit future work not covered here.
- The ~93.1% statute IR-equivalence figure is a DIFFERENT, XML↔XML (shared-parser) measurement; this independent PDF↔XML census does not restate or depend on it.
