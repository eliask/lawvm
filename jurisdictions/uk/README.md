# UK Assets

This directory is the UK jurisdiction adapter area inside the public LawVM repo.

## Subdirectories

- `openapi/`
  Raw OpenAPI downloads from legislation.gov.uk plus normalized machine-usable specs.
- `manifests/`
  Small tracked manifests describing sample fetch sets.
- `data/raw/`
  Download target for fetched UK legislation artifacts. This directory is gitignored.

## Acquisition Strategy

Use feeds/search/sitemaps for discovery and direct `data.*` URLs for document fetch.
Do not assume the Finland model of two local zip archives.

## Representative benchmark

Run the declared cohort against a local UK archive.

```sh
uv run lawvm bench -j uk --manifest jurisdictions/uk/manifests/corpus_representative.json --replay --source-first-candidate --no-save
```

Pin the SHA-256 digests of the enacted or made XML and the current XML in
`artifacts`. The benchmark requires both archive heads to match those pins.
Each source's `effect_feed_capture` lists exact archived page URLs and their
SHA-256 digests. Put page one first to select the query family. The report gives
the reason for each refusal and labels unfiltered enacted scores separately
when a capture cannot support commencement filtering.
