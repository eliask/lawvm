# Poland Farchive storage policy

Status: applied to `data/poland.farchive` on 2026-08-13. This is a storage
policy and byte-format account, not legal-state authority. The classifier never
changes a locator, digest, span, source witness, or replay decision.

## Why the original `(none)` distribution was misleading

The archive had 91,730 blobs and every blob had a NULL `storage_class`. The
resource-kind metadata is useful provenance, but it is not a reliable byte
format: for example, the ELI `text_file` lane contains PDFs, HTML, ZIPs, and
plain text. A byte census therefore classified the immutable payload itself:

| class | blobs | raw bytes | pre-repack stored bytes |
| --- | ---: | ---: | ---: |
| `pdf` | 21,843 | 17,428,193,332 | 15,287,054,948 |
| `html` | 18,972 | 1,868,475,406 | 170,555,275 |
| `json` | 50,092 | 3,936,841,099 | 319,839,813 |
| `zip` | 556 | 141,236,180 | 138,333,445 |
| `text` | 266 | 93,926,984 | 10,189,424 |
| `empty` | 1 | 0 | 0 |

There are no XML payloads in this snapshot. The classifier has an XML class so
future acquisition remains explicit, but it does not invent XML for the
current corpus.

## Classifier contract

`src/lawvm/poland/storage.py` owns the deterministic rules:

- PDF, ZIP, HTML, and XML use bounded magic/markup checks;
- JSON requires a successful full JSON decode after the leading delimiter;
- valid UTF-8 with low control density is `text`;
- empty and non-UTF-8/control-dense payloads are retained as `empty`/`binary`.

Each result carries a stable `POLAND.STORAGE.*` rule ID. The class is passed to
Farchive only as a compression-policy hint; it never authorizes parsing or
replay. Polish ELI, source-stack, history, checkpoint, and account-manifest
writes now classify bytes before `store()`.

The backfill command is `scripts/classify_poland_farchive.py`. It defaults to a
dry-run, rejects pre-existing class conflicts, and applies NULL-only updates in
small transactions with WAL checkpoints. The applied run changed all 91,730
NULL classes, found zero conflicts, and left the archive readable with no NULL
or empty-string classes.

## Dictionary maintenance

Format-specific zstd dictionaries were trained with 500 samples each. The
sample estimate showed potential in JSON, HTML, ZIP, and text; PDF was only
about 2.2% better on the sample and is already high-entropy.

`scripts/repack_poland_farchive.py` was run with 250-row batches and WAL
checkpoints. JSON and HTML completed:

- JSON dictionary `dict_id=1`: 48,165 blobs, about 20.5 MB saved;
- HTML dictionary `dict_id=2`: 18,887 blobs, about 39.4 MB saved.

A PDF dictionary `dict_id=3` was trained and 16,000 PDF blobs were repacked
before the bounded pass was stopped; 5,843 PDF blobs remain vanilla zstd. The
interrupted batch was not committed. The final archive has 83,052
`zstd_dict` blobs and 8,675 vanilla `zstd` blobs. Repacking is optional and
safe to resume; it only replaces a blob when the dictionary encoding is
smaller. ZIP and text remain vanilla zstd because the pass was stopped before
those lanes. Keep the 24 GiB `systemd-run` memory cap and bounded WAL
checkpoints for any continuation.
