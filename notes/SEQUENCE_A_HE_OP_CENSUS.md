# equivalence-census universal HE op-equivalence disposition census (frozen 2023 cohort)

Recorded from a LIVE run of the frozen machinery at revision `863aee7` (below). Every number below is DERIVED from that run, not hand-typed; the cross-repo publish lane that emitted this artifact has since been removed from this checkout, so this file is the frozen record, not a reproducible emit. The headline is the full CENSUS (R / C=0 / U by reason); REFERENCE_EXACT is a DISCOVERED residual reported inside it, never a percentage.

## Cohort manifest

### Denominator honesty: the 2023 cohort is a PRE-DECLARED SLICE of the full corpus

- The farchive holds **8435** paired Finnish HE documents across 35 years (1992–2026). The 2023 cohort (**109** documents) is **~1.3%** of that corpus — one full, pre-declared calendar year, chosen by the objective locator criterion (year==2023, both `main.pdf`+`main.xml` present) BEFORE any results were seen.
- The 2023 cohort is COMPLETE WITHIN 2023: 109/109 paired documents, zero dropped by the both-witnesses criterion.
- "Universal" in this artifact means universal WITHIN the frozen 2023 slice: every one of the 109 documents and every one of the N=1228 operation-cells is assessed, none dropped. It does NOT mean the whole 8435-HE corpus.

### Objective criterion

- Every 2023 government-proposal (HE) for which the farchive holds BOTH `main.pdf` and `main.xml` (paired PDF+XML), re-derived from the live farchive by `lawvm.finland.he_op_equivalence_slice.enumerate_slice_from_farchive` — provably not cherry-picked.
- Frozen HE count: **109**.
- Code revision (frozen machinery): `863aee733e8274a4131e6265506017a8b4c0e8c0`.
- Frozen slice digest (sha256 over sorted [he, pdf_sha256, xml_sha256]): `c0e6845227bde9f851653652626e009da4951ab2fddbb3ed6274a6c583044cb3`.
- Assessed source strata (a CLASSIFICATION, never a pre-filter — every stratum stays in N):
    - `born_digital`: 109
- Legitimately NON-AMENDING (empty-universe) HEs — 4: [15, 41, 86, 93] (0 units, 0 sentinels; a genuine empty-success).

## The complete disposition census

- **N (total units, universal — no candidate dropped): 1228**
- **REFERENCE_EXACT (reliance-grade, wire): 44**
- **CORROBORATED: 0** (mandatory in v1 — no cell may carry Corroborated; no corroboration producer exists yet)
- **UNRESOLVED: 1184**
- R + C + U = 44 + 0 + 1184 = 1228 = N = 1228
- Framed against BOTH denominators plainly: **44 reliance-grade REFERENCE_EXACT out of N=1228 operation-cells**, spanning a subset of the 109 documents of the 2023 slice (itself ~1.3% of the 8435-HE corpus).

Wire census by class:

- `reference_exact`: 44
- `unresolved`: 1184

Wire census UNRESOLVED by reason (the honest tail):

- `census_incomplete`: 151
- `content_difference`: 29
- `no_verifying_evidence`: 951
- `source_ambiguous`: 32
- `witness_disagreement`: 21

The huge Unresolved tail is the honest EXPECTED shape, not a defect: the independent AKN reference path is whole-section-coarse, so sub-section (momentti / kohta) targets and genuinely ambiguous coordinated clauses legitimately cannot be corroborated. This demonstrates CENSUS CLOSURE (every detected candidate is a typed terminal disposition), not a coverage claim.

### Wire projection scope (what each of the 44 REFERENCE_EXACT cells certifies)

Each of the 44 wire REFERENCE_EXACT cells certifies declared-PDF-mapping (/ToUnicode) payload byte-equality against the independently-lowered XML at the matched locus — NOT visible-PDF codepoints (K-22A: the wire reads the declared /ToUnicode mapping, not the visibly-painted glyph), and NOT the full operation tuple (the op action + structural target are established only by LawVM's INTERNAL promotion and are ABSENT from the wire claim). The wire claim family is `declared_pdf_unicode_mapping` over dimension `unicode_codepoints`, and the certified claim value is the op-body codepoint sequence ONLY (no action / target is carried in the certified value).

What LawVM establishes INTERNALLY but does NOT publish on the declared-mapping wire: the promotion in `finland/he_independent_lowering.py` checks the whole operation tuple (action + target + payload) under disjoint lineage.

lawvm-native ACCOUNT census (reference_exact includes operation-equality RX that fails CLOSED on the wire):

- `reference_exact`: 61
- `unresolved:census_incomplete`: 134
- `unresolved:equivalence_masking_risk`: 29
- `unresolved:independent_apply_disagreement`: 16
- `unresolved:independent_path_unavailable`: 951
- `unresolved:ownership_conflict`: 32
- `unresolved:witness_disagreement`: 5

## Occurrence-conservation reconciliation (the denominator is auditable per side)

The denominator reconciles as **N == S + R + E − P**:

- S (source occurrences): 1088
- R (reference occurrences): 1153
- P (two-sided matched-pair units): 1057
- E (standalone sentinel units, no occurrence): 44
- S + R + E − P = 1088 + 1153 + 44 − 1057 = 1228 = N = 1228

Enumeration-drop SENTINEL shapes (detected op/clause candidates inventoried as typed `census_incomplete` units, never silently dropped):

- `drop:reference:unsupported_construction`: 42
- `drop:source:unsupported_construction`: 2

## The 44 discovered reliance-grade REFERENCE_EXACT cells

Loci + source hashes ONLY (no HE payload text). `unit_locus` is the ACTUAL ledger unit id WITH any locus-family marker; `structural_address` is the bare `target_ref`; `locus_family` is the op family; `pdf`/`xml` are the SOURCE-document sha256.

| HE | unit_locus | structural_address | family | pdf_sha256 | xml_sha256 |
| --- | --- | --- | --- | --- | --- |
| HE 2/2023 vp | `1501/1993/26j` | `1501/1993/26j` | `mod` | `e3abfd91360c17f8dc2e440eb041af7c058b0046e0f072fbc557005f8eecbeb6` | `7fa28d243285bbc3a1b87e3a79410136862a072ec2e960355efac3baf7171006` |
| HE 6/2023 vp | `951/2021/2a~insert-destination` | `951/2021/2a` | `ins` | `726beee8b121776d475331c37e24548e41bf053d93bad66dfb662571e2079e36` | `b8cabe91523b1f821fb6e136e389e90f98a3f78726664a0685a0e6f40668e02c` |
| HE 9/2023 vp | `680/2023/2` | `680/2023/2` | `mod` | `f58aac5754d6a7502ea840b017253468d76cf16b881dccd56690eced3f8344e3` | `928ce8fe6ce7f91ba15a7d278f15565ab5d66c299666ce7362d6fd75d0a2c2c1` |
| HE 14/2023 vp | `1116/1990/25` | `1116/1990/25` | `mod` | `d152fc5b9447141062d0d5d711ddbbce2ef2513bf93a5a9c5773ea6d9c55fd0f` | `8cf9ef9eca68840a6e3515e1b04fd7621be9ae1029a1871da2ad3830febe3018` |
| HE 17/2023 vp | `1446/2007/62` | `1446/2007/62` | `mod` | `5f3dfb1d21c9bdc4dd84713a9802a28ca575011e6674d7bd151fb93ce9459d93` | `fd0a28aaf03931a2ac0f10f5e2e4e98e59f84da8a35f41906deab9e69305702a` |
| HE 19/2023 vp | `887/2021/27c~insert-destination` | `887/2021/27c` | `ins` | `c20fa08a6027bad2c9d858a67387404cb0fed87f3ccb3a985a7031e9358b96a6` | `cd65e3aa03402e5fdc9739416f0f7de34ac651fba39bae404c623f9ca209c132` |
| HE 20/2023 vp | `1280/2006/131a~insert-destination` | `1280/2006/131a` | `ins` | `be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4` | `f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b` |
| HE 20/2023 vp | `1290/2006/211a~insert-destination` | `1290/2006/211a` | `ins` | `be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4` | `f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b` |
| HE 20/2023 vp | `599/2010/9` | `599/2010/9` | `mod` | `be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4` | `f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b` |
| HE 21/2023 vp | `768/2004/1` | `768/2004/1` | `mod` | `13c67bee549ebfbe0879f327e323a33f67dbb9c061e8fd6a4f97f45b1b9920d9` | `b544313ca29f1fdf4202bc3506cf2ac71c7fd85f6487262e7c44a54ea0c2ef48` |
| HE 24/2023 vp | `320/2017/154a~insert-destination` | `320/2017/154a` | `ins` | `192074c78fb3752c65f493788ea54f1047c19b90e8f051be5dbac76dae437a4a` | `d64e9482d3ee47a6199f76c23623eefe242455c696ae6465ccbb48cb5136319e` |
| HE 34/2023 vp | `503/2010/27` | `503/2010/27` | `mod` | `079cc10f1e39e55bb531070b73e3b2a7793bb5233ffb48d32c615c293f0820ab` | `faf48fa1530a91cc656987bf8519dfde87dd1f112bdf5092f72e19dbb9054338` |
| HE 40/2023 vp | `360/1968/52j~insert-destination` | `360/1968/52j` | `ins` | `38e4c02d41fc04de22cc2c279db9b5e2480182081b65372158b3f01e30707688` | `a06a6f91efee5578da96dc7a4f9eed1c12a4303b832496778cd4a1826d0b1793` |
| HE 40/2023 vp | `931/1996/43` | `931/1996/43` | `mod` | `38e4c02d41fc04de22cc2c279db9b5e2480182081b65372158b3f01e30707688` | `a06a6f91efee5578da96dc7a4f9eed1c12a4303b832496778cd4a1826d0b1793` |
| HE 46/2023 vp | `404/1961/38a~insert-destination` | `404/1961/38a` | `ins` | `ddd9f57827d152b8d0a1d5f5a2c98d0b6ae8c36c37ac346a4495d0e0a47c6dcb` | `1a56ab3515d6c495e732c0afcad19364a7316457dd147457cb232ac4ca1cc53e` |
| HE 48/2023 vp | `1114/2020/29` | `1114/2020/29` | `mod` | `dad30bc58c0e2be9766c169ade145a0f66e2a87959e501bf14c2206a7c336530` | `1386cdb01416a3015db8419d26ea3025062c4fab0f8446befce74733036921b8` |
| HE 56/2023 vp | `417/2007/35` | `417/2007/35` | `mod` | `f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7` | `91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5` |
| HE 56/2023 vp | `417/2007/6` | `417/2007/6` | `mod` | `f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7` | `91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5` |
| HE 56/2023 vp | `417/2007/76a` | `417/2007/76a` | `mod` | `f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7` | `91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5` |
| HE 59/2023 vp | `695/2019/2` | `695/2019/2` | `mod` | `786376bfc5772b9911c88cdd2624194b271a927a42b08f97d121156a663ca35c` | `d0407293119bba0bfc1e426eff44e372532362786bf078af42f9720e47c88704` |
| HE 60/2023 vp | `566/2005/32a` | `566/2005/32a` | `mod` | `908c46799469e6ef336a9790a07c626f19c6a8f0ab4d7d82e56bf390794dbaa7` | `660ffe38cebaa9704f284232a29a99a5f9dbc0f8e8905e0295221cce0ad9b72a` |
| HE 62/2023 vp | `1054/2018/57` | `1054/2018/57` | `mod` | `acf48ae23bc2ddd24cf434794d6c424cdce9b18b2506c95f7f8a56eb407f0b8a` | `973ae037a7f2f4019e105c57ee54f50777cb85047e1891b7e27aa29997aeacd6` |
| HE 63/2023 vp | `1121/1999/4` | `1121/1999/4` | `mod` | `a345fbb748e91d92f6c6e7488ee3b620f830c8a08d6ce10bc4193fa8a0746ac3` | `5881df4aee40057966c6102e7918318b13015efdf2eb7dd0d331f96d3fab3883` |
| HE 63/2023 vp | `1121/1999/7~insert-destination` | `1121/1999/7` | `ins` | `a345fbb748e91d92f6c6e7488ee3b620f830c8a08d6ce10bc4193fa8a0746ac3` | `5881df4aee40057966c6102e7918318b13015efdf2eb7dd0d331f96d3fab3883` |
| HE 66/2023 vp | `1705/2009/56` | `1705/2009/56` | `mod` | `8a0cea47f0b27b5f4f0f69d58f1691de3ec38a0d70bc302254d7e8c87de111df` | `7e29cfb26d7a2a803fb39f4e32070b1120bc2e826f674519d8e9ab7e96cca511` |
| HE 66/2023 vp | `632/1998/20` | `632/1998/20` | `mod` | `8a0cea47f0b27b5f4f0f69d58f1691de3ec38a0d70bc302254d7e8c87de111df` | `7e29cfb26d7a2a803fb39f4e32070b1120bc2e826f674519d8e9ab7e96cca511` |
| HE 69/2023 vp | `997/2021/28` | `997/2021/28` | `mod` | `3285f6028967be79234cf9112db7dbb8d6c584f52e8ca5d942ff005fd7fbba86` | `32120107a113e610cd632b1a45318e3690539256870add7be4972400dd458ceb` |
| HE 69/2023 vp | `997/2021/2a~insert-destination` | `997/2021/2a` | `ins` | `3285f6028967be79234cf9112db7dbb8d6c584f52e8ca5d942ff005fd7fbba86` | `32120107a113e610cd632b1a45318e3690539256870add7be4972400dd458ceb` |
| HE 70/2023 vp | `917/2014/186` | `917/2014/186` | `mod` | `4a7843d516728a2610804c65024331edf72f3349da447335d69c62e9b974dc12` | `812bf6661d9445ae5bf6de84fee00bd289159ff2d61fc2b9885b916649524af1` |
| HE 70/2023 vp | `935/2018/7a~insert-destination` | `935/2018/7a` | `ins` | `4a7843d516728a2610804c65024331edf72f3349da447335d69c62e9b974dc12` | `812bf6661d9445ae5bf6de84fee00bd289159ff2d61fc2b9885b916649524af1` |
| HE 74/2023 vp | `938/2014/52` | `938/2014/52` | `mod` | `61ada4c5ca009a6266a4f00ebd930c29ce862f9be825125a7565e0c4d9b2b36a` | `5476331b8a3015e9a660967dd53de0446d5c16699988243fcd6e55033bcc4eaf` |
| HE 74/2023 vp | `938/2014/9` | `938/2014/9` | `mod` | `61ada4c5ca009a6266a4f00ebd930c29ce862f9be825125a7565e0c4d9b2b36a` | `5476331b8a3015e9a660967dd53de0446d5c16699988243fcd6e55033bcc4eaf` |
| HE 75/2023 vp | `796/1992/7` | `796/1992/7` | `mod` | `be1c5228dc473e4cbf8c09e671c153f9b2ad7ae8bc57afa33a186e5a093730ca` | `70406c00a863fc0aff050fae9558c14869dc0115550ba3d3661bc149f7afec10` |
| HE 79/2023 vp | `917/2014/251a~insert-destination` | `917/2014/251a` | `ins` | `886000f280d501a7ef959517281544265d8398887caea732ae92d1e4939296bd` | `39e8c93cd142356a7eb58a5d1c289cfdef5397dc0955210a06aa01ee98b34a9c` |
| HE 79/2023 vp | `917/2014/253f~insert-destination` | `917/2014/253f` | `ins` | `886000f280d501a7ef959517281544265d8398887caea732ae92d1e4939296bd` | `39e8c93cd142356a7eb58a5d1c289cfdef5397dc0955210a06aa01ee98b34a9c` |
| HE 82/2023 vp | `332/2019/15` | `332/2019/15` | `mod` | `e70733f8f435a9de163c418878c2ccb123a17de41833ce948ec7bf50f9dca5bf` | `99c3e5dc7e7c3eab62320c923ce44743e21ad952bf19c04235659867e4626616` |
| HE 87/2023 vp | `618/2021/32` | `618/2021/32` | `mod` | `fb689c49f997d98970fdc904d939369ca88700c494cf7933ffc06fa377c066ac` | `4233847a6afdad8557f5bd4bf5c9ee6b5dee0aaf85e3195f829fdbb7857d03b4` |
| HE 95/2023 vp | `1302/2018/186a` | `1302/2018/186a` | `mod` | `786b0cadeba00607f414105929f4a59d2e61914b181e03386eda7ef7a7340962` | `a6575c117cf701aa3a7d459cfc0cf538e22ef115ee14ce7d7d0d93e1374a3196` |
| HE 95/2023 vp | `1302/2018/31` | `1302/2018/31` | `mod` | `786b0cadeba00607f414105929f4a59d2e61914b181e03386eda7ef7a7340962` | `a6575c117cf701aa3a7d459cfc0cf538e22ef115ee14ce7d7d0d93e1374a3196` |
| HE 96/2023 vp | `246/2019/12` | `246/2019/12` | `mod` | `a969742281246c7b41de6c12dc1a83e1dc5c9d2ba7bfa414b4bcfeb64ad21b17` | `eaa64e0caefe701b2c20b920610ac6ef0fc3b89920eab9b6ba77e180219f0c51` |
| HE 104/2023 vp | `452/2020/1` | `452/2020/1` | `mod` | `9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450` | `f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4` |
| HE 104/2023 vp | `452/2020/4` | `452/2020/4` | `mod` | `9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450` | `f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4` |
| HE 104/2023 vp | `452/2020/7` | `452/2020/7` | `mod` | `9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450` | `f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4` |
| HE 104/2023 vp | `452/2020/8` | `452/2020/8` | `mod` | `9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450` | `f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4` |

## The honest claim


## What this does NOT claim

- This does NOT claim any %/coverage/WER/"nearly verified".
- NOT that all HEs / all operations / Sequence A are verified.
- NOT that born-digital was a filter (it is an assessed stratum).
- NOT that unresolved cells are probably benign.
- NOT any per-cell probability or reliance threshold.
- C=0 reflects that NO corroboration producer exists yet, not a model failure.
- RX and CORROBORATED are DISTINCT proof bases, not ordered strengths.
- NOT visible-PDF-codepoint exactness: a wire REFERENCE_EXACT reads the declared /ToUnicode mapping, not the visibly-painted glyph (K-22A).
- NOT full operation-tuple certification on the wire: the wire cell certifies declared-mapping op-body payload byte-equality only; the op action + structural target are established by LawVM's internal promotion and carried by a separate LawVM-owned overlay, never by the wire claim.
- A blind independent audit + report-only Clopper–Pearson bound over the sealed RX population is a SEPARATE forthcoming artifact  — this census does not yet carry an error bound.
- This does NOT claim any result about the other paired HEs or the other years of the corpus; extending the census to the full multi-year corpus (or all jurisdictions) is explicit future work, not covered here.
