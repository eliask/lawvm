> **Status (2026-08-21):** Current enforcement specification.
>
> **Kind:** normative mechanism mapping plus descriptive implementation
> requirements.
>
> **Companion:** [`LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md)
> (edition **0.9 publication-candidate** toward LawVM Python standard 1.0;
> Phase A–C suite 2026-08-21). Also:
> [`LAWVM_PYTHON_REFERENCE_PROFILE.md`](LAWVM_PYTHON_REFERENCE_PROFILE.md),
> [`LAWVM_PYTHON_CONFORMANCE.md`](LAWVM_PYTHON_CONFORMANCE.md).
>
> **Exception register:** `tests/data/lawvm_python_exception_register.json`.
>
> **Non-authority:** gates and inventories are evidence only. They do not grant
> replay, serving, publication, schema, or certificate authority.

# LawVM Python enforcement specification

## 0. Purpose

This document maps the LawVM Python standard to repository enforcement without
creating a second semantic architecture registry.

The design is intentionally coarse:

```text
semantic profile
    -> hard zero + exact exception register

boundary profile
    -> named boundary allowances + typed termination

tooling profile
    -> ordinary Python + import/authority/nonclaim firewalls
```

The semantic profile has no feature-count budgets. A violation is fixed or
receives an exact, reviewed exception. "There are only three sites" is not a
policy.

## 1. Sources of truth

| Fact | Owner |
|---|---|
| Semantic meaning and authority | `AGENTS.md`, pipeline and proposition specs |
| Python mechanism rule | LawVM Python standard |
| Module/profile assignment | existing module-role and import-graph inventory |
| Exact exceptions | `tests/data/lawvm_python_exception_register.json` |
| Current syntax occurrences | generated AST inventories |
| Runtime liveness | production-shaped tests |
| Work/merge process | `AGENTS.md` §5; client invocation `docs/AGENT_CLIENTS.md` |

Do not add a hand-edited module-profile YAML. The profile join is generated
from current package paths, module roles, and replay/semantic cone roots.

## 2. Required profile assignment

The profile report emits, for every production module:

```text
module
path
primary profile
module-role source
semantic-cone reachability
production/test/generated status
profile exceptions
parse/import failures
```

Hard rules:

- every `src/lawvm/core` module is `semantic`;
- every maintained semantic owner outside core is `semantic`;
- acquisition/provider/codec/storage/API/projection modules are `boundary`
  unless they also own a semantic proposition;
- tools/scripts/tests are `tooling`;
- unknown is an error, not `other`;
- a module may be assigned stricter, never looser, than its consumer role.

Profile assignment must fail loud on parse failures or unresolved imports
relevant to the semantic cone.

## 3. Existing gates retained as specialized owners

The following existing gate families remain separate because they are precise
and already have guard-liveness fixtures:

| Gate family | Standard rules |
|---|---|
| Core reflection ratchet | PY-100 (getattr/hasattr/…; not the setattr construction gate) |
| Core `object.__setattr__` construction discipline | PY-100 categorical allowance + residual exact-site baseline |
| Core eval/exec/compile/pickle | PY-002 |
| Core private-carrier ratchet | PY-110 |
| Public core/Finland typed-carrier boundary | PY-110, PY-112 |
| Core frontend/tools import ratchet | profile assignment, PY-800 |
| Core `dict.get` guess ratchet | PY-140, PY-400 |
| Fail-loud ratchet | PY-400–PY-404 |
| Determinism firewall/spine | PY-220, PY-300–PY-302, PY-310, PY-603–PY-604 |
| Confidence-control ratchet | semantic authority/nonclaim rule |
| Deprecated-callsite and predecessor ratchets | change-control/deletion rules |
| Frozen/slots discipline | PY-120–PY-124 |
| Canonical codec/hash tests | PY-500–PY-504 |
| Atomic retained publish | PY-715 |
| Boundary retry / idempotency | PY-716 |
| Import-time inertness | PY-006 |
| Regex/classifier safety | PY-700–PY-702 |
| Parser/store boundary discipline | PY-703 |
| Module-role/shard/naming ratchets | profile and CI completeness |
| Load-bearing docstring gate (when live) | PY-803 |
| icontract curtain (when live) | PY-313 |

Do not replace precise gates with one large generic linter. A generated
dashboard may join their outputs, but it does not become their semantic owner.

### 3.1 §7 hard-forbid class → enforcement strategy

Normative class list: language standard §7. This table discharges §10.5(1):
every hard-forbid class states a strategy
(`typecheck` | `AST curtain` | `runtime falsifier` | `manual review only` |
combination) with concrete evidence or an explicit manual-review nonclaim.
Gates remain evidence only (§0 Non-authority). Shrink-only banks are residual
debt under existing rules, not permission to add sites.

| §7 class | Strategy | Concrete evidence | Residual / nonclaim |
|---|---|---|---|
| Dynamic shape | AST curtain (+ typecheck support) | `tests/test_core_reflection_ratchet.py` + `tests/data/core_reflection_ratchet_baseline.json`; `tests/test_dataclass_reflection_ratchet.py`; `tests/test_descriptor_property_inertness_ratchet.py` + `scripts/inventory_descriptor_property_inertness.py`; `tests/test_object_setattr_discipline.py` + `scripts/inventory_object_setattr.py` (§4.0); `tests/test_module_getattr_lazy_export_ratchet.py`; `tests/test_runtime_annotation_curtain_ratchet.py`; `scripts/inventory_python_language_features.py` reflection features; CI `ty`/`ruff` | Shrink-only banks on reflection / descriptor / setattr / module-`__getattr__` residual sites. Metaclass discovery beyond named curtains is not separately hard-zeroed. |
| Untyped shape | typecheck + AST curtain | CI `ty` on scoped packages; `tests/test_core_typing_budget_ratchet.py` + `scripts/inventory_python_language_features.py` (`typing_any_or_object`, `cast`); `tests/test_typed_carrier_boundary_ratchet.py`; `tests/test_half_quoted_union_ratchet.py`; `tests/test_typeguard_predicate_ratchet.py` + `scripts/inventory_typeguard_predicates.py`; §4.1 requirements | The Core `Any` / bare-`object` / `cast()` budget is hard zero. Typed-carrier adapter and TypeGuard banks remain shrink-only where their own gates say so. Semantic `TypedDict`/`NamedTuple` / variadic APIs rely on review + ty where no dedicated hard-zero tooth exists. |
| Mutable escape | AST curtain + runtime falsifier | `tests/test_deep_ownership_ratchet.py` + `scripts/inventory_deep_ownership.py`; `tests/test_copy_deepcopy_ownership_ratchet.py`; `tests/test_semantic_decorator_caches_ratchet.py`; `tests/test_manual_semantic_caches_ratchet.py`; frozen/slots + `object.__setattr__` owners (§3 / §4.0 / §4.2); nested-mutation / alias runtime checks on selected carrier families (§4.2) | The ownership-shaped copy/deepcopy bank is hard zero. The decorator- and manual-cache curtains are hard zero outside the PY-320 categorical forms; their detection limits are stated in §4.5a. Live `memoryview`/`mmap` admission is specified in §4.6; no separate whole-cone AST tooth beyond deep-ownership / codec tests. |
| Implicit protocols | AST curtain | `tests/test_python_capability_gates_ratchet.py` + `scripts/inventory_python_capability_gates.py` (PY-223 dunder: `__bool__`, custom eq/hash, `order=True`, inert `__len__`/`__iter__`); `tests/test_match_args_discipline_ratchet.py`; `tests/test_class_pattern_profile_ratchet.py` (§4.5a) | Dunder / class-pattern sites banked shrink-only. Positional unpacking / length-as-status outside frozen-dataclass dunders is not fully AST-covered. |
| Population loss | AST curtain (+ structural contract tests) | `tests/test_population_multiplicity_ratchet.py` + `scripts/population_multiplicity_census.py` (core hard-zero: `non_strict_zip`, `dict_zip_mapping`, incomplete-key selection); `tests/test_mutation_during_iteration_ratchet.py`; `tests/test_filter_conservation_ratchet.py`; `tests/test_population_first_last_subscript_ratchet.py`; §4.3 | Broader census families remain observation-only until subject-identified (§4.3). Filter conservation pins named producers — not every filter site. |
| Accidental identity | runtime falsifier + partial AST + manual review | Runtime: `tests/test_semantic_effect_audit_perturbations.py` (`PYTHONHASHSEED` / `-O` parity); `tests/test_replay_determinism.py`; content-address / canonical-hash carrier tests (e.g. promotion / stage identity suites). Partial AST: `tests/test_determinism_spine_ratchet.py` (order→hash-sink heuristic); §4.6 forbids `hash()` in identity/root/cache keys in policy | **No** dedicated whole-cone AST hard-zero on `id()` / built-in `hash()` / address-alone identity. Residual owner for uncurtained forms: LawVM Python enforcement maintainer + manual adversarial review (manual review only until a capability gate lands). |
| Ambient input | AST curtain | `tests/test_core_ambient_effects_ratchet.py` + `scripts/inventory_semantic_ambient_effects.py` + `tests/data/semantic_ambient_effects_baseline.json`; `tests/test_determinism_spine_ratchet.py` (spine wall-clock / random hard-zero); §4.4; joined by `scripts/inventory_semantic_effect_audit.py` | Ambient bank is shrink-only. Day-one kinds cover wall_clock / random / env / cwd / locale — not every plugin-discovery or observer-presence shape (see Effect escape residual). |
| Failure masking | AST curtain + runtime falsifier | `tests/test_fail_loud_ratchet.py` + `scripts/inventory_control_flow_smells.py`; `tests/test_core_exc_lazy_async_ratchet.py` + `scripts/inventory_semantic_exc_lazy_async.py`; `tests/test_context_manager_suppress_cleanup_ratchet.py`; `tests/test_assert_never_exhaustiveness_ratchet.py`; `tests/test_core_dict_get_guess_ratchet.py`; maintained `python -O` semantic smoke (§4.5 / §8.3) | CM-suppress and bankable exc/lazy kinds are shrink-only. Message-text classification and some fallback paths remain review-sensitive beyond scanners. |
| Codec escape | AST curtain + runtime falsifier + manual review | AST: `tests/test_dataclass_reflection_ratchet.py` (`asdict`/`astuple`/`fields`); `tests/test_carrier_lifecycle_hooks_ratchet.py`; `tests/test_core_eval_pickle_ratchet.py`; `tests/test_open_encoding_ratchet.py`. Runtime / contract: canonical codec/hash suites cited in §3 (PY-500–PY-504); §4.6 | **PY-504 format-root dispositions** are recorded for 31 roots at `ec64e5a031fcdfeaacd74fe49be31fde6ccadeb1` (zero included unresolved owners). This historical census is not a current-tree completeness check; new or changed codecs still require owner review. The AST row alone does not discharge §10.5(2). |
| Effect escape | AST curtain + runtime falsifier | AST: ambient + `tests/test_core_exc_lazy_async_ratchet.py` (async / generator escapes); decorator + manual cache curtains; §4.4 / §4.5a. Runtime join: `scripts/inventory_semantic_effect_audit.py`; `tests/test_semantic_effect_audit_perturbations.py` / harness | §9 leaves complete observer-failure injection / closed open-import sets as a blocked follow-up — residual **manual review only** for influential-observer completeness beyond the currently bounded perturbation evidence. |
| Contract escape | AST curtain | `tests/test_icontract_curtain_ratchet.py` + `scripts/inventory_icontract_usage.py` + `tests/data/icontract_curtain_baseline.json` (PY-313); PY-803 doc anti-patterns + load-bearing section allowlist in `scripts/inventory_python_capability_gates.py` / `tests/test_python_capability_gates_ratchet.py`; §3 / §4.5a | icontract baseline shrink-only (target empty). Docstring section coverage is closed-allowlist only — not proof that prose never overclaims elsewhere. |
| Unsafe execution | AST curtain + manual review | Hard-zero AST: `tests/test_core_eval_pickle_ratchet.py` (`eval`/`exec`/`compile`/pickle-family); `tests/test_sys_path_mutation_ratchet.py`. Inventory observation: `scripts/inventory_python_language_features.py` feature `subprocess_shell_true` | **No** dedicated CI hard-zero ratchet for shell interpolation / `subprocess(..., shell=True)` in the semantic cone. Unbounded hostile-input limits are §4.7 runtime themes, not a single whole-graph curtain. Residual owner: enforcement maintainer (manual review only for shell / hostile-input beyond named gates). |
| Parser/store escape | AST curtain + manual review | `tests/test_corpus_xml_parser_ratchet.py`; capability-gate parser arm (PY-703 permissive recovery bank + live-sqlite-cursor export hard-zero) via `scripts/inventory_python_capability_gates.py`; `tests/test_third_party_object_protocols_ratchet.py` (lxml/pyarrow/ortools cone); §4.6 | Recovery call sites banked shrink-only. **Unordered SQL as semantic order** and live-cursor-across-waist completeness outside the export-stub tooth remain **manual review only** (owner: parser/store boundary / PY-703 follow-up). |
| Publish escape | runtime falsifier + manual review | Named owner in §3: Atomic retained publish (PY-715). Runtime: `tests/test_stage_artifact_store.py` (same-key identity re-check; cross-process atomic publication). Spec text: language PY-715; enforcement §4.6 bullets | **No** whole-graph AST census of every retained writer’s temp→fsync→replace path. Last-writer-wins without identity re-check outside `LocalStageArtifactStore` (and similarly tested stores) is **manual review only** until a writer inventory gate exists. Owner: stage-artifact / retained-publish maintainers. |
| Construction escape | AST curtain | `tests/test_semantic_custom_new_ratchet.py` + `scripts/inventory_semantic_custom_new.py` + `tests/data/semantic_custom_new_baseline.json`; companion frozen-carrier `has_custom_new` tooth; `tests/test_module_getattr_lazy_export_ratchet.py` (lazy semantic export API); §4.5a | Metaclass `__new__` and package `__getattr__` re-export shims are shrink-only banks. |
| Generic same-type field patch | AST curtain | Capability hard-zero: `tests/test_generic_semantic_patch_ratchet.py` + `scripts/inventory_generic_semantic_patch.py` (no bank). Dual-axis register: `scripts/inventory_replace_register_axes.py` + `tests/data/frozen_carrier_successor_policy_register.json` (successor default `NONE`; class-keyed register empty). Call-site curtain: `scripts/inventory_replace_call_sites.py` / `tests/test_replace_call_site_curtain.py` (production forbidden+unresolved hard-zero; admitted successor-`NONE` sites shrink-only in `tests/data/replace_call_site_transitional_bank.json`). Frozen replace-safe register and shape-debt bank: `tests/test_frozen_carrier_replace_successor.py` + `tests/data/frozen_carrier_shape_debt_bank.json`. Design: §4.2 here and PY-124 of `LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`. | Banked admitted sites are **not** PY-124 C dual clearance (`RECONSTRUCTION_SAFE + SEMANTIC_SUCCESSOR_ALLOWED`); the operation-scoped successor row shape does not exist yet. Reconstruction-safety reclassification of replace subjects awaits a runtime replace-vs-fresh-construction falsifier. |

**How to read strategies:** prefer the strongest live tooth. “Combination”
means more than one mechanism class is required for honesty — not that every
sub-mechanism is complete. “Manual review only” on a residual cell is a
§10.5(1)-valid nonclaim when no gate covers that mechanism; it is not a
conformance pass.

## 4. Required hard-zero gate families

The adopted standard requires these complete semantic-profile gates.

### 4.0 Frozen construction `object.__setattr__`

Scan `src/lawvm/core` (semantic floor) for:

- `object.__setattr__`;
- `setattr` / `builtins.setattr`;
- `self.__dict__[…]` stores.

Categorical allowance (not exception-register entries):

```text
enclosing class: @dataclass(..., frozen=True)
enclosing function: __post_init__
call: object.__setattr__(self, "<literal field>", expr)
field: declared on that class
```

Greenfield code must not use a custom `__init__` solely for construction-time
`object.__setattr__`. Existing transitional custom-`__init__` sites remain
exact residual debt (shrink-only baseline or exception register) until deleted.

Everything else is forbidden. Current residual forbidden sites are banked as an
exact-site baseline that may only shrink; new sites fail. Do not introduce a
generic `set_frozen_field` wrapper — that is itself a gate violation.

Inventory: `scripts/inventory_object_setattr.py` classifies allowed vs
forbidden sites for core and optional wider cones. It is evidence, not
authority.

Guard-liveness: synthetic sources must trip outside-construction,
non-`self`, dynamic field name, and `setattr` forms; a clean construction
literal must pass.

### 4.1 Annotation and untyped escape

Scan:

- `Any`, bare `object`, open semantic mappings;
- `cast`;
- type ignores;
- quoted annotations;
- `typing_extensions`;
- `TypedDict`, `NamedTuple`, runtime-checkable Protocol at semantic boundaries;
- variadic semantic APIs;
- semantic string status fields where a closed type is required.

Requirements:

- exact path/symbol/line output;
- imported aliases and qualified forms recognized;
- type-alias and field annotations included, not only function signatures;
- synthetic trip tests;
- semantic profile hard zero.

The whole-quote ratchet (`tests/test_quoted_annotation_policy_ratchet.py`)
retains exact-site debt including legacy markers. A `pep649-forward-ref` comment
matches only an exact PY-001 register entry with annotation and runtime consumer
contract; it does not suppress an unregistered site. Parse/read/inventory
failures and missing/empty required roots fail the aggregate scan. This tooth
covers core whole-string annotations, not every form or the whole semantic
profile; see `QUOTED_ANNOTATION_PEP649_POLICY.md` for scope. Per-file counts are
inventory only: they cannot prove absence of new sites when old sites disappear.

### 4.2 Deep carrier ownership

Scan and runtime-check:

- semantic dataclasses missing `final`, `frozen`, `slots`, `kw_only`, or
  `match_args=False`;
- dataclass inheritance;
- `order=True`, `unsafe_hash=True`, `InitVar`, unexplained `compare=False`;
- mutable field/default types;
- stored iterators/generators/callbacks;
- mutable third-party/caller-owned children;
- custom `__bool__`, `__iter__`, `__len__`, equality/hash/order;
- `cached_property`;
- implicit serializer methods.

Static field shape is not enough. Each selected carrier family has runtime
tests for nested mutation and caller aliasing.

**PY-124 replace / successor split (pointer):** mechanical reconstruction and
semantic successor permission are independent axes
(`scripts/inventory_replace_register_axes.py`; successor default `NONE`).
Legacy `REPLACE_SAFE` / reconstruction `SAFE` answers reconstruction only and
does **not** mint successor permission. Positive successor entries belong in
`tests/data/frozen_carrier_successor_policy_register.json` and should become
**operation-scoped** (subject + successor kind + owner + allowed/preserved
fields + falsifiers) before the first production grant — a class-wide
`APPEND_ONLY` label is too coarse (normative §D: ordered version-carrier merge
uses a named owner and prefers exact constructor initially; no class-wide
register entry); the class-keyed register stays empty. Generic same-type field
patching is hard-zero (`scripts/inventory_generic_semantic_patch.py`: any
`with_fields` / `with_status` / `copy_with` / `evolve` / `patch` / `with_*`
definition taking `**kwargs` under `src/lawvm`, and `replace(**…)` in core and
substrate). The type-resolved `dataclasses.replace` call-site curtain
(`scripts/inventory_replace_call_sites.py`) holds production forbidden and
unresolved sites at hard zero. A production site admitted on reconstruction
`SAFE` alone (successor `NONE`) lacks dual clearance: it is banked exactly
(path, lexical scope, subject class, call AST fingerprint, multiplicity) in
`tests/data/replace_call_site_transitional_bank.json`, which only shrinks. A
site leaves the bank when an exact constructor or named owner replaces the
call, or an operation-scoped successor row clears it — never by a class-wide
register fill. Reconstruction overrides are frozen: the replace-safe register
key set may only shrink. A frozen carrier with a `compare=False` private seal
or a custom `__init__` is shape debt, banked by class key and AST fingerprint
in `tests/data/frozen_carrier_shape_debt_bank.json` (shrink-only).
`copy.replace` / `__replace__` are in the normative capability set but are not
yet separately curtained (no current `src/` hits). See the successor-replacement
design contract and the §3.1 “Generic same-type field patch” row.

### 4.3 Population, multiplicity, and order

Inventory and gate high-confidence forms:

- non-strict `zip` where correspondence is claimed;
- set/dict conversion of declared occurrence populations;
- dict construction without duplicate-key detection;
- `next(iter(...))`, `pop`, first/last indexing as selection;
- winner-selecting `min`/`max` without equal-rank disposition;
- `groupby` without matching sort;
- generators returned from semantic APIs;
- filtering without a companion disposition population;
- iteration of unordered values into canonical serialization.

The scanner must be type/owner aware enough not to flag every ordinary list
index. Low-confidence syntax remains inventory evidence until its semantic
subject can be identified.

**LP-3 teeth (core hard-zero):** `non_strict_zip`, `dict_zip_mapping`, and
`equal_rank_sort/selection_incomplete_key` under `src/lawvm/core` via
`scripts/population_multiplicity_census.py --check` and
`tests/test_population_multiplicity_ratchet.py`. The selection tooth covers only
`sorted(...)[0]/[-1]` / `next(iter(sorted(...)))` with an incomplete key — not
every `sorted()`. Remaining families stay observation-only.

### 4.4 Ambient dependencies and effects

Scan semantic-profile code for:

- environment, locale, time, random, UUID;
- CWD/home/path discovery;
- filesystem enumeration;
- process/thread/task/context-local identity;
- dynamic imports and plugin discovery;
- mutable module globals and import-time registration;
- decorator caches, cached properties, global cache mutation;
- callbacks/output sinks;
- async task/executor creation;
- logging/metrics branches that can affect results.

Exact boundary modules may contain these under boundary rules. Semantic modules
must remain zero.

### 4.5 Failure and optimized execution

Gate:

- bare/broad handlers;
- `contextlib.suppress`;
- `ExitStack` / `AsyncExitStack` in the semantic cone;
- truthy / non-`False` `__exit__` / `__aexit__` returns;
- unowned suppress-via-`@contextmanager` (sole owned primitive: `named_swallow`,
  recognised by exact path, qualname and shape; categorical, neither counted nor
  listed);
- return/break/continue from `finally`;
- `finally` raise of a new exception without cause when a primary may be active;
- `assert` in semantic production (`typing.assert_never` allowed);
- catch-and-empty/fallback semantic paths;
- failure rendering through arbitrary `repr`/protocol access;
- lost exception chaining;
- `ExceptionGroup` / `except*` outside structured-concurrency boundary
  orchestration;
- `except* Exception` even at boundaries;
- classifying failures by exception-message text;
- exception-to-exception wraps that only change prose;
- `match` arms that convert total/invariant operations into recoverable
  ordinary outcomes (PY-142 / PY-400 three-way rule);
- universal shared `Either`/`Result` failure channels that collapse unrelated
  propositions or normalize defects into ordinary recoverable outcomes;
- fail-fast single-error sums where PY-200 requires conserved per-member
  terminals.

CM suppress/cleanup curtain (context-manager suppression curtain): shrink-only bank in
``tests/data/context_manager_suppress_cleanup_baseline.json`` via
``scripts/inventory_context_manager_suppress_cleanup.py`` (core+substrate), the
sole owner of `@contextmanager` generators (a decorator that resolves through
imports and module-level aliases to `contextlib.contextmanager` /
`asynccontextmanager`). A mechanical `@contextmanager` scope (PY-401: exactly
one `yield` outside loops, every `except` / `except*` handler around it ends in
an unconditional bare `raise`, every `with` around it only opens a builtin
`open` file, no value returned) is categorical: neither counted nor listed.
Suppression reached through a call (a swallowing helper, a decorator wrapping
the generator, an `__exit__` outside the scan roots) or a name supplied by
`getattr`, a re-exporting module or a function-local alias is not detected, so
a zero count means no hit of the detected shapes.

Run a maintained `python -O` semantic smoke suite.

### 4.5a Higher-order contracts and async

Capability-level gates (not one scanner per token):

- `icontract` imports and `@require` / `@ensure` / `@invariant` in the semantic
  profile (hard zero; migrate existing sites such as `xml_ingest` then remove
  or demote the dependency);
- semantic-profile `async def` / `await` / `async for` / `async with`;
- fire-and-forget `create_task` / `ensure_future` without structured ownership;
- generators escaping semantic APIs (PY-204 / PY-205 / return-escape curtain): generator
  ``def`` bodies banked shrink-only; returning a genexp / ``map``/``filter`` /
  lambda / raise-bearing nested closure is hard-zero; returning
  ``iter``/``zip``/``reversed``/``finditer`` is banked shrink-only, except that
  a `collections.abc` container's `__iter__` whose body only returns `iter` of
  its own declared field or of a tuple projecting that field through plain
  comprehension names (standard §8.2 container iteration, PY-223), takes only
  `self` and sits in a module binding neither `iter` nor `tuple`, is categorical;
  `@contextmanager` generators belong to the CM curtain (§4.5);
- dangerous custom dunders that invent semantic protocols (PY-223);
- `@lru_cache` / `@cache` / `@cached_property` in semantic-profile core+substrate
  (PY-320 / decorator-cache curtain): every decorator cache is a bounded pure
  scalar memo (`cached_property` hard zero), and each memo is in the shared
  cold/warm parity test; every other decorator cache fails. Detection covers
  `functools` caches on functions under import or module-level aliases and the
  call form; a cached class, a function-local or cross-module alias, a
  non-`functools` cache, and `cache_clear` / `cache_info` reached through an
  alias of the cached function are not detected, so a zero count means no hit
  of the detected shapes;
- manual (non-decorator) caches in semantic-profile core+substrate (PY-320,
  ``scripts/inventory_manual_semantic_caches.py``): every hit is a local memo
  or a cache service, one site per owner class, and the curtain names each
  service's cold/warm parity and changed-premise tests; module globals,
  frozen-carrier cache fields, escaping locals, mutable parameter defaults
  and non-conforming owners fail. Detection is name-based (a binding, ``self``
  attribute or literal-name ``setattr`` attribute named ``*_cache`` /
  ``*_memo`` in any case, or a non-``Protocol`` class named ``*Cache`` /
  ``*Memo``) plus mutable parameter defaults; a differently named cache,
  closure-cell or function-attribute state, a memo bound by walrus, loop
  target or unpacking, a value or live view read out of a memo, and dynamic
  access are not detected, so a zero count means no hit of the detected shapes;
- structural class/mapping/sequence patterns in core+substrate (PY-142 /
  class-pattern curtain): hard-zero positional class patterns, mapping/sequence patterns,
  class-pattern keyword binds that name `@property` attributes, and
  class-pattern matches that end in a bare wildcard without `assert_never`.

Static narrowing / `Protocol` satisfaction is not validation (PY-143).
TypeGuard/TypeIs curtain (TypeGuard curtain): shrink-only bank in
``tests/data/typeguard_predicate_baseline.json`` via
``scripts/inventory_typeguard_predicates.py`` (core+substrate);
``OVERCLAIMED_MAPPING_VALUE`` is banked debt, not mass-rewritten.

Runtime annotation evaluation curtain (runtime-annotation curtain / PY-001 / PY-901):
hard-zero ``get_type_hints`` / ``get_annotations`` / ``annotationlib`` /
``ForwardRef`` in core+substrate
(``tests/data/runtime_annotation_curtain_baseline.json``; empty bank);
tests/tooling exempt. Half-quoted ``"X" | T`` unions hard-zero in the same
cone (``tests/test_half_quoted_union_ratchet.py``).

Custom ``__new__`` curtain (custom-construction curtain): hard-zero frozen-dataclass /
plain-class / module-level ``__new__`` in core+substrate (cannot qualify
REPLACE_SAFE); shrink-only bank metaclass ``__new__``
(``tests/data/semantic_custom_new_baseline.json`` via
``scripts/inventory_semantic_custom_new.py``). Companion hard-zero on the
frozen-carrier census ``has_custom_new`` flag.

Module ``__getattr__`` / lazy-export curtain (module-export curtain / PY-100):
semantic cone banks package-level module ``__getattr__`` re-export shims
shrink-only and hard-zeros class ``__getattr__`` / ``__getattribute__`` /
``__delattr__`` (``tests/data/module_getattr_lazy_export_baseline.json`` via
``scripts/inventory_module_getattr_lazy_exports.py``). Core reflection ratchet
already hard-zeros core; tooling class shims are listed exempt under
``tooling_shim_sites``.

### 4.6 Codec and I/O

Gate retained/hash-bearing/public boundaries for:

- `asdict`, `astuple`, reflection, `default=str`, `repr` fallback;
- pickle-family formats;
- carrier ``__copy__`` / ``__deepcopy__`` / ``__getstate__`` / ``__setstate__`` /
  ``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__*`` / ``copyreg`` hooks
  outside the literal denial-only and constructor-replay categories below
  (carrier-lifecycle
  curtain; ``tests/data/carrier_lifecycle_hooks_baseline.json`` via
  ``scripts/inventory_carrier_lifecycle_hooks.py``) — does not authorize pickle
  as a retained codec;
- JSON decode without duplicate-key/nonfinite rejection;
- unknown-field acceptance on retained/public/hash-bearing decode (PY-504
  lifecycle defaults; ephemeral tooling only when bytes cannot become
  semantic/retained/cached/public input);
- version-skew decode that invents defaults or re-means under a new schema id
  without a named migrator (PY-504);
- missing equality-domain matrix for retained codecs (PY-221);
- text I/O without encoding;
- binary I/O with text assumptions;
- set/unordered output;
- Python `hash()` in identity/root/cache keys;
- float admission into commitment domains;
- automatic annotation/dataclass schema generation;
- permissive XML recovery presented as clean semantic input;
- SQL result order treated as semantic without explicit `ORDER BY` + owned
  reconstruction;
- live cursors crossing semantic waists;
- retained/hash-bearing writes that expose incomplete final bytes, claim crash
  durability without the required file/directory synchronization or equivalent,
  or silently conflict under concurrent identity publication (PY-715);
- admitting `memoryview` / `bytearray` / mmap views into frozen carriers
  without copy (PY-121).

The lifecycle inventory retains denial-only copy/reduction hooks separately:
synchronous, undecorated methods whose body (apart from a docstring) only raises
builtin `TypeError` with a literal message, without a cause. Shadowed exception
names, state-returning hooks, arbitrary reducers and other hook kinds do not
qualify. This proves the narrow absence of a reconstruction capability;
process-bound evidence lifetime is still an owner review obligation. Denials
need no permanent per-class exception and ordinary values need no denial hooks.

Constructor-replay reducers (standard section 8.2) are likewise categorical and
neither counted nor listed: synchronous methods (an `@override` decorator is
allowed) with no defaults, whose body is exactly `return (OwnClass, (<self
field projections>,))`, or a `__deepcopy__` that only builds `OwnClass(...)`,
assigns `memo[id(self)]`, and returns it. The projections name every declared
field of the class once, in declaration order (a whole-`self` view only for a
single-field class); `self.__dict__` / `vars(self)` never qualify, and a class
whose fields are not derivable from its own annotations, literal `__slots__` and
same-module bases never qualifies. A different class, extra state or arguments,
other statements, or a rebound builtin do not qualify. A hook bound by
class-body assignment, attribute store or literal-name `setattr` is a hit,
except the data-model seal `__reduce__` / `__reduce_ex__ = None` (a denial).
Hooks installed through a metaclass, `__init_subclass__`, `type(...)`
namespaces or a computed `setattr` name are not detected, so a zero count
means no hit of the detected shapes. The baseline declares scan roots only;
there is no per-site allowlist.

PY-221/501 runtime evidence includes species-confused scalars, nested fields,
sequences and ordering in `tests/substrate/test_canonical_json.py`. PY-320
language counterexamples in `tests/test_semantic_decorator_caches_ratchet.py`
pin nested tuple/frozen-record collisions despite `typed=True`, and explicit
species-preserving keys. The memo predicate admits only scalar keys and
homogeneous tuples of them and requires `typed=True` for int-bearing keys; it
cannot prove a key complete, and neither curtain proves a service key
complete. Those remain owner review obligations. Proposition-
specific reuse is exercised by `tests/test_fi_exact_source_topology_check_reuse.py`;
its same-computation evidence contract is not a generic trusted-value badge.

Private tooling JSON and report-only measurements are classified separately;
the strict gate applies at named trust boundaries.

Third-party object protocols (third-party-object boundary curtain / PY-703 / PY-711): shrink-only bank
in ``tests/data/third_party_object_protocols_baseline.json`` via
``scripts/inventory_third_party_object_protocols.py`` (core+substrate). Day-one
lxml allowlist is ``xml_parse.py`` (ingress) and ``akn_projection.py``
(projection egress); ``etree._Element`` annotations outside that allowlist,
and any ``pyarrow`` / ``ortools`` import or annotation in the cone, are
hard-zero. Inventory of leakage — not a ban on boundary use. Frontend
containment remains a follow-up.

### 4.7 Resource and concurrency

Runtime tests cover:

- byte/depth/row/node limits;
- archive/decompression expansion;
- timeout/cancellation;
- worker failure and duplicate work;
- deterministic merge order;
- observer failure;
- cold/warm cache parity;
- partial-work accounting;
- no fire-and-forget tasks;
- primary-plus-cleanup failure preservation where both exist.

## 5. Exact exception register

The exception register is machine-readable and schema-checked.

Required entry fields:

```json
{
  "id": "PY-X-...",
  "rule_id": "PY-...",
  "profile": "semantic|boundary|tooling",
  "path": "src/...",
  "symbol": "qualified.name",
  "mechanism": "exact mechanism",
  "reason": "why rewrite is not currently sound or materially better",
  "semantic_influence": "exact influence and non-influence",
  "owner": "module/proposition owner",
  "tests": ["test node ids"],
  "review_triggers": ["..."],
  "deletion_trigger": "..."
}
```

Validation rules:

- no wildcard semantic-package paths;
- path and symbol must exist;
- the scanner must observe the declared mechanism at that site;
- rule/profile must match;
- tests must exist and be collected;
- owner, influence, review trigger, and deletion trigger are non-empty;
- no duplicate ID or site;
- no stale entry after the site disappears;
- exception count may only fall unless a review explicitly adds one.

Categorical allowances in the standard are not repeated per site.

## 6. No baseline budgets in semantic profile

After adoption:

- reflection: zero;
- untyped escape: zero;
- implicit semantic protocols: zero;
- mutable carrier escape: zero;
- broad/suppressed failure: zero outside the sole owned primitive `named_swallow`
  (PY-401); references to it and its wrapper `swallow_call` anywhere in
  `src/lawvm` outside the primitive's module, under any import alias or module
  path, are count-only and no-growth (`tests/test_core_exc_lazy_async_ratchet.py`;
  `getattr` / `importlib` access is not counted);
- accidental identity/order/ambient input: zero;
- generic codec escape: zero;
- semantic-profile exception deviations: exact register only.

Existing migration baselines are deleted when they reach zero. The permanent
gate then asserts zero directly.

Boundary/tooling inventories may retain descriptive counts. Counts never
authorize a site.

## 7. Guard-liveness requirements

Every gate includes:

1. one synthetic source that must trip;
2. one nearby clean source that must pass;
3. scan-integrity proof that the intended cone is non-empty and complete;
4. a production-shaped violating witness when runtime reliance is involved;
5. a test that the violation reaches the expected result/account/public surface;
6. a noninterference test for observer-only gates.

A static scanner that cannot detect its motivating fixture is invalid. A
runtime guard that is reachable only through direct unit construction is not
live.

## 8. CI topology

### 8.1 Change-scoped gate

`./scripts/ci.sh --affected ...` runs the owning shards for touched files.

### 8.2 Whole-graph gate

The integration/reliance merge explicitly runs profile assignment and all
whole-graph gates that `--affected` can miss:

```text
module roles/import cone
profile assignment
exception register
reflection/untyped/failure/ambient hard-zero scans
PY-001 PEP-563 whole-graph curtain (always-on in `ci_sharded.sh` with the
  fail-fast AST ratchets, before naming inventory and ty; must not be
  skipped by `--affected`)
shard ownership
naming and notes/spec registration
collection manifest
determinism firewall
```

### 8.3 Full semantic gate

The reliance merge runs the complete CI under the repository resource policy,
including the optimized-mode and perturbation slices.

A gate cannot silently skip because a corpus, optional dependency, or resource
cap is missing. It reports typed unavailable/skip with the reason, and any
required reliance gate remains red.

## 9. Generated enforcement report

A deterministic report may join the specialized gates. Day-one owners remain
``scripts/inventory_semantic_effect_audit.py``'s profile / ambient / exc /
capability join. Post-boundary curtains — the categorical decorator- and
manual-cache gates and the scan + baseline curtains (context-manager
suppress/cleanup, class-pattern profile, third-party object protocols,
typeguard predicates, runtime annotation) — are joined into the same dashboard;
each specialized inventory stays the semantic owner — the harness only
aggregates. Bounded runtime perturbation evidence
(cold/warm cache parity; ``PYTHONHASHSEED`` / ``python -O`` subprocess parity
for a pure semantic probe; detect-only ``sys.audit`` observation with a
*minimal* forbid set) may accompany the join as sibling tests via
``scripts/semantic_effect_subprocess_runner.py``. It is not a security sandbox,
does not claim effect-audit completeness, and leaves the full Pro 20a forbid
list (closed open/import sets, chdir, observer-failure injection, ambient
patches) as blocked follow-up.

```text
commit
profile assignment root
rules checked
scan population
parse/import failures
violations
exceptions
runtime qualifications
unavailable qualifications
generator versions
joined boundary curtain families (owner-authoritative)
bounded perturbation results (evidence only)
```

The report is evidence only. It is regenerated from source and tests; it is not
a hand-edited architecture catalogue and is never compiler input.

## 10. Adding or changing a rule

Prefer capability-level gates over one scanner or ratchet per syntax token
(standard §10.2). Unlisted ordinary Python is allowed when it adds no new
semantic capability; new capabilities and failure channels need a standard
amendment first.

Verification-aware layers (standard §11 / PY-900–902): Contract IR and
`Annotated` refinements are extracted statically; they never become runtime
authority. A mypy/ty plugin is not the language owner. Custom `.lawpy` syntax
is gated on the §11 impossibility result. `LAWVM-PY-CONTRACT-1` is the bounded
first experiment under the typed-shape gate.

A rule change includes:

- exact motivating failure;
- standard rule ID;
- profile and scan universe;
- false-positive/false-negative analysis;
- guard-liveness fixtures;
- current-site disposition;
- exception and deletion policy;
- CI owner.

Prefer elimination over detection. Prefer a precise specialized gate over a
broad noisy lint. Do not add style rules without a LawVM failure model.
Do not recreate a predecessor-refusal wall of token-by-token prohibitions.

## 11. Review checklist

A LawVM Python review asks:

```text
Which proposition is this code implementing?
Which profile applies?
Can Python shape/protocol/order/environment decide the result?
Does mutable state escape?
Can any member disappear or collide?
What is identity and equality?
What happens on absence, ambiguity, timeout, cancellation, or observer failure?
What exact codec and root are used?
Can a tool/projection/cache become semantic input?
Which gate trips if the bad pattern returns?
```

If the answer depends on "developers know not to do that," the standard is not
yet enforced.
