# Riigi Teataja public API discovery fixtures

The JSON bodies in this directory are the wire bodies the Riigi Teataja public
API returned to the orchestrator's Estonia data lane (i46568), byte for byte.
They arrived as a deterministic tar.xz of 12,088 bytes, sha256
`8095d037a725961c81d477ae675cd2e481a6e013cceb8e0caaff3b975f5c7f87`, and each
body here was checked against its `MANIFEST.json` row before it was copied.
Nothing was recaptured.

| file | source fixture | bytes | sha256 |
| --- | --- | ---: | --- |
| `redaction-list-1022995.json` | `redactions-nonempty-1022995` | 3354 | `89d910a746764530d634b80b5aadb6bb62f580aa1b05dd418e9481184e00755b` |
| `redaction-list-empty-999999999.json` | `redactions-unknown-999999999` | 57 | `1c9ed5210f8263035bfbded7989175c2c9a4e5fc37b50795284a253ad4713b0d` |
| `publication-days-2026-11.json` | `month-2026-11` | 282 | `a9acc887655d27821b0afb0cee30a0d9809122e76842776769ae0da367fec2b6` |
| `chronology-2026-11-03-p0.json` | `chronology-2026-11-03-p0` | 14670 | `b45278dc75593c6f53f834b5803bae243266061fda3c74df0e007c5056a8d7c7` |
| `chronology-2026-11-03-p30.json` | `chronology-2026-11-03-p30` | 3769 | `1fe60e1c523f8655b6ded8f1548a6ce4f92020468dd48df5f3a61698e4104cd4` |
| `chronology-2026-11-03-terminal.json` | `chronology-2026-11-03-p38-terminal` | 39 | `01085f868890dbd054fba122a4ab14cdad873af76aabd569b89ce40a32a9cd90` |

`chronology-2026-11-03-terminal.json` is the response the API returns for
offset 38 (`kokku` 38, `tulemused` empty). The refresh never requests or stores
it; it is kept here so the discovery tests can show that a result is complete at
the reported total without it.

Excluded from this directory: the captured HTTP headers, the POST request
bodies, and the fixture transport block. The attachment
`attachment-127032026002-VV_35m_lisa.pdf.body` (113,983 bytes, sha256
`9bdf526aec84f7c228e84ad7b7bdd9c7c6df1152fe54f59ad5805bd27a817cff`) is also
absent: its MANIFEST row, headers and route are in the capture set, its content
is not, so attachment-content verification remains outstanding.
