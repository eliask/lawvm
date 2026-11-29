> **Status (2026-11-17):** Current. Normative.
>
> **Edition:** LawVM Python language and execution standard — **0.9
> (publication-candidate)**. Target citation for external projects:
> **LawVM Python standard 1.0** once owner-ratified (see §10.5). Until then,
> cite this document by title + date + git commit of the consuming tree.
>
> **Phase A+B+C (2026-08-21):** technical tightenings; suite companions
> (Reference Profile, Conformance, Rationale, Verification Extension);
> machine rule index; external adoption dry-run. Edition remains **0.9**.
> Banner flip to **1.0** awaits owner ratification gates (§10.5 + Pro publish
> review). Document suite split is landed. Domain-neutral noun rewriting of
> rule bodies is **optional editorial hygiene** after 1.0; it does **not**
> block edition ratification. Edition **0.9** normative text is citable as-is.
>
> **PY-124 (2026-08-22):** reconstruction vs semantic succession split —
> replace-safe / `REPLACE_SAFE` is mechanical reconstruction only; production
> same-type patch requires dual clearance + named owner (§D binds ordered
> version-carrier merge).
>
> **Scope:** tracked production Python in `src/lawvm`, with profile-specific
> rules for semantic code, boundary adapters, and tooling/tests. The same
> rules are the greenfield mandate for any project that adopts this standard.
>
> **Authority:** this document governs Python language and execution mechanisms.
> It does not define legal semantics, mint replay or publication authority,
> ratify a public schema, or supersede proposition-specific owners. Domain
> semantics, authority, and retained claims are owned elsewhere (in LawVM:
> `AGENTS.md` and pipeline contracts).
>
> **Runtime floor:** CPython 3.14.
>
> **Annotation regime:** PEP 649 deferred annotations. PEP 563
> (`from __future__ import annotations`) is forbidden.
>
> **Companions:**
> - enforcement — `LAWVM_PYTHON_ENFORCEMENT_SPEC.md`
> - LawVM application — `LAWVM_PYTHON_REFERENCE_PROFILE.md`
> - conformance claims — `LAWVM_PYTHON_CONFORMANCE.md`
> - rationale (informative) — `LAWVM_PYTHON_RATIONALE.md`
> - verification programme (experimental) — `LAWVM_PYTHON_VERIFICATION_EXTENSION.md`
> - machine rule index — `tests/data/lawvm_python_rule_index.json`
>
> Examination atlas and internal wave notes are evidence only;
> they do not amend this document by existing.

# LawVM Python language and execution standard

## 0. Purpose, precedence, and one-line law

LawVM uses Python as a compiler implementation language, not as an ambient
scripting substrate. Python mechanisms may implement a LawVM proposition; they
may not silently decide one.

The governing sentence is:

> **A value may cross a LawVM semantic waist only when its shape is nominal and
> closed, its semantic inputs and policy are explicit, its nested state is
> owned and immutable, its population/order/identity laws are stated, its
> failures are total and typed, and no ambient Python behavior can change
> either its value or its account.**

### 0.1 Greenfield mandate

A greenfield module, package, or adopter that claims this standard MUST:

1. assign every production module to exactly one profile (§1);
2. satisfy every hard rule for that profile (§3–§5, §7);
3. use only categorical allowances (§8.2) or exact register exceptions (§8.3);
4. declare codecs, equality domains, population laws, and failure algebras
   before relying on Python defaults;
5. treat enforcement gaps as debt to close — not as permission to skip a rule.

A greenfield project MAY omit LawVM-specific inventory scripts while still
being bound by the language rules. Absence of a ratchet is not absence of the
rule. Mechanism-examination cards (atlas / wave dispositions) are research
inputs for amendments; they are not a second checklist that softens §7.

This standard governs **Python implementation mechanisms**. It assumes the
adopting project separately defines domain semantics, authority, propositions,
and retained claims. In the LawVM repository those matters are owned by:

1. `AGENTS.md` — what LawVM may infer, mutate, discard, downgrade, or treat as
   authority;
2. `notes/LAWVM_PIPELINE_CONTRACT.md` — planes, phases, waists, seams,
   forward-only information flow, and the authority firewall;
3. proposition-specific specs — exact subjects, populations, identities,
   policy, parity, consumers, and deletion;
4. `notes/DISCIPLINE_GATES.md` — how a rule becomes live, falsifiable, and
   monotone.

This document then governs which Python mechanisms may implement those rules.
Repository workflow, lane isolation, and merge orchestration are **not** part
of this language standard (they live in `AGENTS.md` §5 / `docs/AGENT_CLIENTS.md` and
do not amend PY-* obligations).

A green language gate is evidence that one class of implementation mistake is
absent. It is never replay permission, a checker verdict, a serving release,
or a public claim.

## 1. Three Python profiles

LawVM deliberately uses only three profiles. A mechanism is not adjudicated
against dozens of directory × feature intersections.

### 1.1 Semantic profile

The semantic profile applies to code that owns domain meaning, compiled
meaning, planning, binding, admission, mutation, history, materialization,
identity, conservation, checking, sealing, or a semantic stage account — and
to every value crossing one of those boundaries.

In LawVM, that includes all of `src/lawvm/core` and the frontend/shared modules
listed in the Reference Profile.

The semantic profile is hard-zero by default. Convenience, local tradition,
or a low current count is not a reason for an exception.

### 1.2 Boundary profile

The boundary profile applies to named acquisition, filesystem, network,
subprocess, external-provider, plugin, codec, storage, API, and projection
adapters.

Boundary code may interact with dynamic or hostile Python objects, external
state, and optional dependencies. It must terminate that dynamism by returning
an exact owned value or typed unavailability before a semantic consumer can
rely on it.

### 1.3 Tooling profile

The tooling profile applies to repository tools, scripts, audits, migrations,
benchmarks, generators, and tests (in LawVM: `src/lawvm/tools` and related
paths per the Reference Profile).

Tooling may use ordinary Python where useful. It may not become a hidden
semantic owner, be imported by the semantic cone, manufacture production
liveness, silently rewrite a monotone baseline, or present an observation as
authority.

### 1.4 Profile assignment

Conceptual profiles are defined above. **Exact LawVM path→profile assignment**
(including that `src/lawvm/core` is always semantic) lives in
[`LAWVM_PYTHON_REFERENCE_PROFILE.md`](LAWVM_PYTHON_REFERENCE_PROFILE.md).

Rules that apply to any adopter:

- A module assigned semantic profile cannot weaken itself with a local comment.
- A boundary or tooling function may voluntarily follow the semantic profile.
- A semantic symbol inside a boundary module follows the semantic profile.
- Moving a symbol to a looser-profile module does not change its proposition;
  the assignment source and consumer graph must agree with the move.
- Unknown or disputed role is treated as the stricter profile until adjudicated.

LawVM’s assignment source is the module-role/import-graph inventory (see
Reference Profile). Do not create a hand-maintained universal YAML architecture
registry as a substitute for that inventory.

## 2. Universal tracked-Python rules

These rules apply throughout tracked LawVM Python unless this document states a
narrower profile-specific allowance.

### PY-001 — one runtime and annotation regime

LawVM production and repository tooling use the declared CPython 3.14 floor.

Required:

- PEP 649 deferred annotations;
- stdlib `typing.override`, `Self`, `Final`, `final`, `assert_never`, and other
  available 3.14 typing primitives;
- built-in generic syntax and `T | None`;
- PEP 695 type aliases and type parameters for new shared generics where they
  improve clarity.

Forbidden:

- `from __future__ import annotations`;
- `typing_extensions` in `src/lawvm`;
- half-quoted annotations such as `"Name" | None`;
- quoted annotations in semantic-profile code;
- bare `# type: ignore`;
- checker suppression used instead of a typed boundary.

Quoted annotations and boundary-profile ignores require an exact exception
register entry (§8.3) and a runtime annotation-consumer test. A same-line
`# pep649-forward-ref: PY-X-...` identifies that entry; it does not grant one.
The entry binds the path, qualified symbol, exact annotation, runtime consumer,
and its handling of type-only names and unresolved references. Legacy markers
remain migration debt, not reviewed exceptions. Deferred evaluation normally
needs no quotes; do not add runtime dependencies or weaken nominal types merely
to remove them. Annotation introspection can execute code, including through
`annotationlib`; VALUE, FORWARDREF and STRING are not general no-execution
promises. Semantic compilation derives neither authority nor codecs from
annotation evaluation. See the [Python annotationlib documentation](https://docs.python.org/3.14/library/annotationlib.html).

### PY-002 — no dynamic-code or Python-native persistence escape hatch

Forbidden throughout production source:

- `eval`, `exec`, and dynamic `compile`;
- pickle, `shelve`, `marshal`, `dill`, and `cloudpickle` as a retained,
  cross-run, cross-process-trust, source, identity, cache, certificate, or
  public format;
- source text interpreted as Python code;
- runtime-generated semantic classes or functions.

An implementation detail of a trusted same-run process pool does not make the
pool payload a semantic artifact. Returned values are rebuilt and validated
before use.

### PY-003 — no ambient import-path mutation

Forbidden in tracked LawVM Python:

- `sys.path` append/insert/replacement;
- import-time working-directory changes;
- import-time filesystem/network/process discovery used to decide available
  semantic behavior.

Repository scripts execute as packages or use explicit loader APIs. Optional
dependencies are handled by named boundary adapters.

### PY-004 — explicit text and byte handling

Text I/O specifies encoding and, where bytes are canonical, newline behavior.
Binary I/O does not pretend to have an encoding.

Byte offsets, character offsets, source spans, normalized semantic text,
rendered text, and search-normalized text are distinct types or explicit
projections. They are not interchangeable integers or strings.

### PY-005 — no shell interpolation

`subprocess(..., shell=True)` is forbidden. Commands are argument vectors.
Environment, cwd, timeout, input bytes, and output/error dispositions are
explicit at the boundary.

### PY-006 — import-time execution is inert

Production module import MUST NOT:

- perform filesystem, network, or subprocess I/O;
- observe time, environment, locale, or working directory to select semantics;
- register semantic handlers through import side effects;
- start tasks or threads;
- mutate a semantic registry;
- construct retained semantic objects from external state;
- silently select an optional implementation.

Import time MAY create classes, functions, exact immutable constants, closed
enum definitions, and inert static tables whose source is tracked and
deterministic. Optional dependency probing belongs in an explicit boundary
owner invoked after import, not in module top-level side effects.

## 3. Semantic profile

## 3.1 Closed runtime shape

### PY-100 — reflection is hard zero

Semantic-profile code does not use:

- `getattr`, `hasattr`, `setattr`, `delattr`, or `vars`;
- `__dict__`, `__dataclass_fields__`, or `__match_args__` inspection;
- `__getattr__`, `__getattribute__`, or `__delattr__` hooks;
- `globals()`/`locals()` as a semantic lookup;
- `inspect.getmembers`, runtime subclass discovery, module scanning, or
  import-time registration;
- `operator.attrgetter`/`methodcaller` for semantic field selection;
- automatic serializer/schema construction from annotations or dataclass
  fields;
- metaclass or descriptor logic that computes legal meaning;
- `singledispatch` or import-order registration as operation, policy,
  authority, or codec dispatch.

Use nominal types, explicit field access, explicit variant dispatch, and exact
codecs.

**Explicit frozen-field initialization is a privileged construction
operation.** Semantic carriers normally receive their final, deeply owned
field values through their constructor. Named factories or phase-local
builders validate, normalize, and take ownership of ergonomic or external
inputs before invoking that constructor.

Explicit `object.__setattr__` is permitted only during construction of an
exact frozen dataclass, inside `__post_init__`, with `self` as the receiver
and a **literal** field name belonging to that class. The assigned value must
be a deterministic, idempotent function of already admitted constructor
fields, must be deeply owned, and must not depend on ambient state, I/O,
callbacks, registries, caches, or caller-owned mutable values. It is
ordinarily reserved for an `init=False` derived field.

Greenfield code MUST NOT introduce a custom `__init__` solely to perform
construction-time `object.__setattr__` writes. Existing LawVM sites that still
use a transitional custom `__init__` for that purpose are exact residual debt
(exception register or shrink-only baseline per the enforcement spec), not the
preferred form.

No generic wrapper, base-class method, descriptor, decorator, metaclass,
context manager, or field-name-driven utility may expose or conceal this
capability. The direct call remains visible to static inventory and review.
An established semantic object is never modified through
`object.__setattr__`; construct a successor value through an exact
constructor, named factory/builder, or a dual-cleared same-type patch under
PY-124 (generic `dataclasses.replace` / `copy.replace` is never itself the
semantic API).

Routine post-construction conversion of `list` to `tuple`, `dict` to a frozen
map, or another caller representation into a semantic value is discouraged in
`__post_init__`. Perform ownership transfer before construction through a
named factory. Existing instances that retain this pattern are migration
candidates, not precedent.

`setattr`, `builtins.setattr`, `self.__dict__[…]` writes, non-`self`
receivers, dynamic field-name variables, and `object.__setattr__` outside
construction are forbidden (exact-site residual debt only until deleted).

### PY-101 — exact nominal admission

At a semantic or trust boundary:

- prefer exact nominal carriers;
- use `type(value) is Expected` when subclass behavior would widen the
  contract;
- use `isinstance` only where substitutability is an explicit design;
- rebuild third-party mappings, iterables, XML objects, and protocol objects
  into exact LawVM-owned values;
- do not retain caller-owned iterators, buffers, mappings, callbacks, or
  mutable children.

Duck typing is a boundary-adapter technique, not semantic admission.
Previously admitted, deeply immutable owned values may be shared within one
owned computation without recursive copying. A private helper call is not by
itself a new trust boundary; newly imported or reconstructed candidates still
follow their receiving contract.

## 3.2 Typed shape and explicit APIs

### PY-110 — no untyped escape

Forbidden in semantic-profile code:

- `Any`;
- bare `object` as data;
- `dict[str, Any]`, `dict[str, object]`, or equivalent open carrier;
- arbitrary `Mapping[str, ...]` where keys define semantic shape;
- `TypedDict` as a canonical in-memory semantic object;
- unchecked `cast`;
- `# type: ignore`;
- variadic semantic `*args` or `**kwargs`;
- meaning-bearing positional tuples;
- `NamedTuple` as a semantic carrier;
- generic `Result`, `Thing`, context, dossier, event, or metadata bags.

A tuple is a semantic carrier when it crosses a semantic or trust boundary,
or when it is a retained or commitment-bearing assertion. Project that tuple
through a named frozen dataclass and one explicit codec. Meaning does not
live in field position. A purely local implementation value does not acquire
that status merely by crossing a function call. A temporary set used only to
test membership is allowed. Do not iterate a set to build a canonical
serialized sequence.

A `Protocol` may describe replaceable mechanics behind a nominal boundary. It
does not establish source authenticity, semantic validity, authority,
admission, identity, or codec validity. `runtime_checkable` protocols are
forbidden as semantic proof.

### PY-111 — casts do not establish facts

`cast()` is forbidden in the semantic profile.

When a type checker cannot see a fact, choose one of:

1. change the API so the fact is represented by the type;
2. validate and construct the exact carrier;
3. add a small typed helper whose return type follows from its validation;
4. fix the checker/model;
5. keep the conversion in a boundary adapter.

A cast in boundary/tooling code documents a fact proved immediately before it;
it never substitutes for runtime validation.

### PY-112 — semantic function contracts are explicit

A semantic function:

- accepts one exact request carrier when arguments jointly define a subject;
- uses keyword-only parameters for meaning-bearing independent arguments;
- does not use boolean switches to select materially different propositions;
- does not hide policy/profile/date/branch/authority defaults;
- does not accept an output sink that can influence execution;
- does not accept a callback unless the proposition explicitly owns a closed,
  pure contextual predicate;
- returns one exact value/account or a proposition-specific closed outcome.

A semantic default is allowed only when there is exactly one neutral meaning
and the default is part of the proposition's stable contract. Policy, profile,
query type, branch, legal instant, source use, and authority context are
explicit when they can change the result.

## 3.3 Semantic carriers and deep ownership

### PY-120 — default semantic carrier form

New closed semantic boundary records use:

```python
@final
@dataclass(
    frozen=True,
    slots=True,
    kw_only=True,
    match_args=False,
)
class ExampleBoundaryRecord:
    ...
```

Required properties:

- nominal and closed;
- no dataclass inheritance;
- no `order=True` or `unsafe_hash=True`;
- no implicit serialization;
- no mutable default or mutable nested field;
- no caller-owned child;
- no hidden dependency in `InitVar`;
- no `compare=False` field without an explicit equality-domain reason;
- raw or sensitive witnesses use bounded types and `repr=False`;
- constructor validation is fail-loud and exact.

Composition replaces inheritance.

### PY-121 — deep immutability, not decorator immutability

A frozen carrier is invalid if any reachable semantic child can still mutate.
Python `frozen=True` emulates immutability; it is not isolation against arbitrary
code in the same interpreter. The contract assumes admitted objects are used
through permitted operations inside the owned computation; untrusted data and
externally reconstructed carriers cross receiving checks. Repeated hashing does
not create an interpreter security boundary. See the [Python dataclasses documentation](https://docs.python.org/3.14/library/dataclasses.html#frozen-instances).

Across a waist:

- lists become tuples;
- dicts become exact frozen/domain mappings or sorted typed rows;
- sets become frozensets only when mathematical membership is the proposition;
- generators and iterators are fully consumed into an accounted population;
- third-party and caller-owned objects are copied/projected into owned values;
- no mutable cache, lazy property, descriptor, or closure is retained;
- no child can mutate the value or account after construction.

**Buffer and view ownership.** Semantic and retained carriers own immutable
`bytes` (or an owned frozen row of bytes) at the waist. Do not retain a live
`memoryview`, `mmap` mapping, `bytearray`, `array.array`, or other buffer-
protocol alias whose backing store can mutate or be unmapped after admission.
Copy (or `.tobytes()` / equivalent) at the boundary or named factory before
construction. Annotation `bytes` does not license admitting `bytearray`
without a copy. Zero-copy views may exist only inside a phase-local workspace
or boundary reader that never escapes into a frozen carrier, hash/commitment
input, or cross-phase cache key.

Tests must attempt nested mutation and caller-alias mutation, including
mutation of a buffer admitted without copy. A frozen outer dataclass around a
list or a live view is not a semantic owner.

### PY-122 — records are inert

Semantic records do not implement:

- `__bool__` as status;
- implicit `__iter__` or tuple unpacking;
- `__len__` as completeness or availability;
- custom attribute fallbacks;
- computed properties that perform I/O, consult ambient state, mutate caches,
  or can fail for reasons not represented in the record;
- custom total ordering;
- finalizers or context-manager behavior that changes semantic state.

An explicit population type may implement the corresponding
`collections.abc.Collection` operations only when the population itself is its
declared proposition and order/multiplicity semantics are explicit.

### PY-123 — phase-local mutable workspace

Mutation is allowed inside one phase through a run-owned `Workspace` or
`Builder` when:

- it is private to the owning phase;
- it has no public codec, identity, authority, or serving claim;
- it cannot escape through a return value, callback, global, cache, or child;
- it has one named `finish()`/`freeze()` boundary;
- final construction validates conservation and deep ownership;
- failed finishing does not leak a partially authoritative result.

Freeze once at the waist. Do not make every hot local update allocate a new
semantic graph merely to appear pure. Share admitted immutable subvalues
(PY-101); a workspace and a process-local completed-check record (PY-320) have
different lifetimes from an immutable semantic value.

### PY-124 — reconstruction vs semantic succession

Do not use `copy.copy` or `copy.deepcopy` to establish semantic ownership. They
may invoke custom hooks, preserve hidden aliases, copy values a boundary should
reject, or obscure which fields are meaningful. Prefer explicit field-by-field
projection into owned carriers.

**Governed capability.** The same rule covers generic same-type field patching,
not only the token ``dataclasses.replace``:

```text
dataclasses.replace
copy.replace
custom __replace__
generic with_fields(**changes) / copy_with / evolve / model-copy update APIs
```

Mechanical reconstruction safety and semantic successor permission are
**independent axes**. A class may be reconstructable while still forbidding
arbitrary same-type successors. Legacy *replace-safe* / ``REPLACE_SAFE``
answers reconstruction only; it does **not** mint successor permission
(default successor = ``NONE``).

**A. Mechanical reconstruction (``RECONSTRUCTION_SAFE`` / replace-safe).** A
frozen carrier qualifies only when:

- the exact runtime class is known;
- every admitted constructor field may be independently replaced and children
  are already deeply owned/immutable;
- constructor validation reruns;
- ``__post_init__`` recomputes every ``init=False`` derived field from the
  replaced inputs alone (no stale commitments from a changed field);
- no ambient state, hidden cache, callback, registry, or mutable alias affects
  reconstruction;
- no private seal, authority token, identity boundary, ``InitVar``, or custom
  constructor creates an unreviewed semantic change under a generic patch.

This answers only: can a self-consistent instance be reconstructed? All other
frozen carriers require an exact constructor, named factory, or
proposition-specific successor owner — never a generic patch.

**B. Semantic successor permission.** A production same-type patch is
``SEMANTIC_SUCCESSOR_ALLOWED`` only when an exact owner- and
proposition-bound policy binds at least: subject type, successor kind, owner
symbol, maintained consumer, allowed changed fields, fields required to remain
equal, preconditions/postconditions, identity and account/root effect, failure
behavior, and falsifier tests. Class-wide labels are too coarse; positive
entries should be operation-scoped (one proposition, one owner). Absence from
the successor register means ``NONE``.

**C. Admission (semantic-profile production).**

```text
generic same-type patch
    is allowed iff
reconstruction == SAFE
    and
the exact successor operation is registered and applicable
```

Even after dual clearance, the public semantic API is named
(``append_…``, ``rebuild_…``, ``seal_…``, …). Generic patching, when
permitted at all, remains an implementation detail inside that owner. Prefer an
exact constructor when the carrier is small and field preservation must stay
visible. Callers must not express identity, authority, admission, checker
promotion, sealing/certification, lifecycle, state-head, migration/rebirth, or
public-schema version transitions as raw field patches.

Transitional LawVM enforcement may still admit explicit-keyword ``replace`` on
reconstruction-``SAFE`` subjects alone; that is incomplete dual clearance and
must not be read as the 1.0 doctrine (see enforcement §4.2).

``deepcopy`` remains useful in tests as an adversarial check that semantics do
not depend on Python object identity.

**D. Ordered version-carrier succession.** When a proposition merges, appends,
or reorders members of an ordered version history on a frozen carrier, the
public semantic API is a **named owner** — never a caller-visible generic
same-type patch and never raw ``dataclasses.replace`` (or equivalent) as the
architecture. The owner preserves the exact subject identity, validates
predecessor and collision disposition, computes the complete ordered successor,
constructs one fresh carrier, and emits receipt/account in the same owner.

When the carrier is small and field preservation must stay visible (for example
subject address plus an ordered version tuple), prefer an **exact constructor**
as the initial mechanism. A later owner-internal generic patch is permitted only
after dual clearance (§A **and** §B) and remains an implementation detail behind
that owner.

Incumbent production uses of generic patch on such carriers are **migration
debt**, not precedent. No class-wide successor-register label (for example
``APPEND_ONLY``) grants permission; positive entries remain operation-scoped per
§B. Absence from the register means ``NONE``.

## 3.4 Closed outcomes and vocabularies

### PY-140 — illegal states are constructor-invalid

Use proposition-specific variants or enums so impossible combinations cannot
be constructed.

Prefer:

```text
Selected[T] | Absent | Ambiguous | Blocked
Produced[T] | Unavailable[Disposition]
Applied | NoWrite | Rejected | FailedBeforeWrite | FailedAfterWrite
```

over:

```text
status: str
value: T | None
blocking: bool
selected: bool
reason: str | None
```

`None` means actual optionality inside a domain value. It does not mean absent,
unavailable, withheld, failed, clean-empty, or not requested.

### PY-141 — semantic vocabularies are not strings

Load-bearing action, status, lifecycle, authority, availability, selection,
coverage, and disposition vocabularies use ordinary `Enum` or closed tagged
types plus explicit codecs.

Rules:

- semantic controls do not subclass `str`;
- persisted values are explicit and never `auto()`;
- `StrEnum` is limited to intentional edge/transport tokens whose string
  behavior is part of the boundary contract;
- aliases live in codecs, not as additional semantic members;
- unknown external values become typed unknown/unsupported outcomes;
- no global generic `Status` enum.

### PY-142 — exhaustive dispatch

Closed semantic unions and enums are dispatched exhaustively.

Required:

- explicit variant cases;
- keyword class patterns, not positional class patterns;
- `assert_never` for internal unreachable remainder;
- an external unknown is decoded before dispatch and becomes a typed
  unsupported result.

`case _:` that silently maps future variants to a default is not exhaustive.

`match` is the **elimination** mechanism for an already-chosen outcome algebra,
not the error mechanism. Representation (tagged union, optional, exception,
effect) and consumption (`match`, propagation, bind) are separate questions.
The load-bearing design choice is which conditions belong in the function's
semantic **codomain** at all.

`match` and exception translation usually belong at different layers. Expected
proposition outcomes are closed values; callers dispatch with exhaustive
`match`. `try`/`except` belongs mainly in an owning adapter that decodes a
lower-level (often third-party) exception protocol into that algebra.

Do not add a normal `match` arm that legitimizes continuing after an
impossible invariant failure. If every valid closed input must succeed, the
operation is total: it returns the value and raises only on defect. A
`RootFailed`-style branch that lets processing continue after a required
commitment failure is actively harmful — prefer the exception. The same
mistake in functional form is advertising
`ClosedLegalState -> Either RootError StateRoot` when failure is not a
legitimate member of the codomain.

Prefer closing first, then a total operation: partial material becomes a
typed closure outcome; once the type is closed, rooting/encoding/commitment
is total over that type. Make illegal states unconstructible where practical
rather than re-returning the same error from every downstream function.

For closed, exhaustive allowlists (exact carrier type × exact field or key set)
whose remainder must fail loud, prefer nested `match` (type, then field) over
long `isinstance` + `if field_name == …` chains. Exact nominal admission
occurs **before** class-pattern dispatch: use `type(value) is ExactType` (or
rebuild into a closed owned union) at hostile or trust boundaries. `@final`
is not a runtime seal; Python class patterns remain subclass-compatible.
Once a value has been admitted into a closed union of exact owned variants,
exhaustive keyword class patterns may dispatch it. With `match_args=False`,
do not unpack fields positionally — attribute reads after `as` are fine.
Nesting stays clearer than one flat `(value, field_name)` match when many
carriers share names such as `detail`. Long `if`/`elif` chains remain allowed
when the set is intentionally open or not claimed exhaustive. This is
elimination structure, not a new failure channel.

### PY-143 — static narrowing is not semantic validation

`NewType`, `TypeGuard`, `TypeIs`, `Literal`, `overload`, and `Protocol` improve
static discrimination. They do not establish authenticity, completeness,
admission, authority, codec correctness, or closed candidate populations.

Load-bearing typestate uses **distinct nominal classes**, not only phantom
generic parameters. Python erases generic arguments at runtime; a separate
`CommittedHistoryPlan` is harder to misuse than `HistoryPlan[Committed]`.
Phantom brands remain acceptable only as cheap static id tags whose runtime
value is intentionally the underlying scalar and whose factory owns admission.

At a semantic waist, prefer a function that returns a nominal validated value
or a typed rejection over a boolean type guard. `NewType` remains useful for
cheap static id brands whose runtime value is intentionally the underlying
scalar; trust-boundary validation still requires a factory or constructor.
Prefer a frozen nominal wrapper (exact class + constructor validation) when
the brand must carry invariants, forbid silent widening, or appear in a public
equality/codec domain — `NewType` alone is not a trust boundary.
`overload` may express one runtime proposition with several call shapes; it
must not hide different policies, source regimes, authority contexts, or
account strengths behind one name.

Custom `__new__` on frozen semantic carriers is forbidden as a replace/successor
escape (use constructor, named factory, or a dual-cleared same-type patch under
PY-124). Module-level `__getattr__` lazy export maps are not semantic
outcome APIs (PY-100 / PY-204); prefer eager imports or an explicit boundary
loader.

## 3.5 Population, multiplicity, and order

### PY-200 — every member terminates

Every declared source unit, token, candidate, operation, event, migration,
attempt, row, or output member reaches one terminal disposition.

Forbidden:

- semantic filtering that returns only kept members;
- an untyped "other" bucket;
- dropping `None`, falsey, malformed, duplicate, unsupported, or failed members
  without a receipt;
- a successful result whose denominator is "whatever the producer emitted."

Comprehensions are allowed for pure mapping/projection over an already
conserved population. Filtering requires an exact accepted/rejected/residual
account.

### PY-201 — multiplicity is explicit

Equal-looking members remain distinct occurrences when the proposition is
occurrence-based.

Forbidden:

- converting an occurrence population to a set for convenience;
- using a dict that silently overwrites duplicate keys;
- deduplicating by equality without a declared equivalence proposition and
  receipt for every removed member;
- using source/list position as intrinsic identity.

If a mapping is constructed from a population, duplicate-key detection occurs
before construction and has a typed disposition. Mapping and set membership
used in semantic accounting MUST admit exact key species before construction:
equality-colliding scalar species (`True` / `1` / `1.0`, and similar) MUST NOT
silently share a key. Typed keys, exact-type admission, or an owned
normalization that preserves species discrimination are required.

### PY-202 — correspondence is strict

Use `zip(..., strict=True)` whenever one-to-one correspondence is claimed.

Fixed-size logical batching rejects an incomplete terminal group unless the
domain explicitly owns a partial group variant.

A mismatch is a typed failure or residual, never truncation.

### PY-203 — semantic order has an owner

Python collection order is never legal precedence.

Every semantic or canonical order states:

- the population being ordered;
- the exact key;
- whether order is semantic or encoding-only;
- a complete tie-breaker, or a typed equal-rank ambiguity;
- the multiplicity law.

Forbidden:

- first/last selection after merely checking non-empty;
- `next(iter(set_or_mapping))`;
- `set.pop()` or mapping pop as selection;
- default object ordering;
- relying on dict insertion order as precedence;
- `min`/`max` as winner selection without equal-rank handling;
- sorting by a lossy projection when equal rows remain semantically distinct;
- worker completion order as merge order.

`groupby` is used only after explicit sorting by the same exact key, and a group
needed later is materialized before the iterator advances.

### PY-204 — lazy semantic results are forbidden

A generator, view, iterator, cursor, or callback-backed stream does not cross a
semantic waist.

The owner materializes and accounts for the complete declared population, or
returns a typed streaming artifact whose protocol, checkpointing, failure,
ordering, and terminal coverage are themselves the proposition. Ordinary
generator convenience is not such an artifact.

### PY-205 — private generator containment

A private mechanical generator may exist inside semantic-profile code only when
all are true:

1. it does not leave the owning function or phase-local helper;
2. it is immediately and completely consumed by that owner;
3. it performs no I/O and mutates no semantic state;
4. it has no external resource lifetime;
5. every yielded member subsequently receives a terminal disposition;
6. failure before exhaustion cannot become a smaller successful population;
7. the generator itself has no semantic identity or retained codec.

`yield from` has the same restrictions and must not compose partially accounted
semantic streams. Generator expressions are allowed when immediately consumed
locally for a pure mapping over an already accounted population; a filtering
generator alone is insufficient unless rejected members are separately
dispositioned. Short-circuit operators (`any`, `all`, `next`) may query an
already complete population; they do not replace per-member accounting.
`itertools.tee` and similar multi-consumer views are forbidden for semantic
populations.

### PY-206 — do not mutate a container while iterating it by name

A `for` loop over a list, dict, set, or other mutable collection must not
mutate that same container by name (insert, delete, clear, pop, or rebind
slots that change iteration). Snapshot first (`for x in tuple(xs):`,
`list(mapping)`, …) or use an owned `while` queue/stack walk whose mutation
protocol is the algorithm.

Boundary and tooling code may use intentional in-place walks only when the
mutation protocol is local, tested, and cannot cross a semantic waist as an
accounted population.

Database cursors, XML iterators, and similar streaming readers are boundary
objects: materialize under explicit bounds with truncation detection before
semantic use.

## 3.6 Identity, equality, and hashing

### PY-220 — identity is intrinsic

Forbidden as semantic, durable, or cross-run identity:

- `id()`;
- object identity;
- list/dict/source position;
- address alone;
- rendered text;
- `repr`;
- Python's built-in `hash`;
- process/thread identity;
- random or time-generated identifiers.

Identity derives from exact domain facts under a named, versioned,
domain-separated recipe. Unresolved identity remains typed unresolved.
Operational reference identity may identify the retained subject of a process-
local memo entry (PY-320). Retain strong references and bound its lifetime so
object-id recycling cannot change the binding. This establishes neither legal
identity nor semantic equality.

### PY-221 — equality domains are named

A type may participate in more than one comparison only through named
operations, for example:

```text
same semantic effect
same source occurrence
same legal-state value
same account
same artifact bytes
same projection row
```

Default dataclass equality is used only when all fields are exactly the intended
equality domain. Python structural equality is not canonical-representation
equality: `{"field": True} == {"field": 1}` even though their canonical bytes
differ. Heterogeneous canonical primitive trees require exact species and
structure under their declared profile, or exact bytes when byte identity is
the proposition. This includes nested fields, sequences, and order-sensitive
comparisons. Ordinary equality may suffice within an already admitted
homogeneous nominal domain. Reuse owned canonical bytes rather than re-encoding
in a hot loop merely to compare them.

Custom `__eq__`, `__hash__`, ordering, or `compare=False` fields require a
separate identity/equality specification and adversarial tests. Hash-table
membership is an implementation detail; it is not a commitment.

**Retained codecs declare an equality-domain matrix.** At minimum, separate:

| Question | Typical owner domain |
|---|---|
| Integrity / content-address | retained canonical bytes |
| Carrier identity after load | semantic construct (owned fields after decode+validate) |
| Text normalization (e.g. NFC) | construction-time policy (before the object exists) |
| Migration / legacy reader | explicit policy (old bytes stay addressable, or named migrate) |
| Diagnostic pretty-print | non-commitment (must not feed hash or retained identity) |

Do not answer a byte-identity question with dataclass equality, or a semantic-
construct question with pretty-printed JSON. PY-502 keeps the algebras
distinct; this rule forces each codec to name which algebra answers which
question.

### PY-222 — stable commitments use exact codecs

Every durable identity/root recipe binds:

- schema/domain identifier;
- canonical value profile;
- every meaning-bearing field;
- order/multiplicity rule;
- normalization policy;
- relevant policy/profile/dependency identity.

No Python object hash, generic serializer, memory address, float formatting, or
unordered iteration enters a root.

### PY-223 — dunder and operator semantics

Semantic carriers stay inert as required by PY-122. In particular:

- `__bool__` must not encode status; use an explicit field or predicate;
- `__len__` may report declared population size only and must not imply
  completeness, availability, validity, or authority;
- `__iter__` only for types whose proposition is an explicit population with
  stated order and multiplicity;
- default dataclass `__eq__` only when all fields define one equality domain;
  otherwise use named comparisons (PY-221);
- built-in `__hash__` is in-process mapping mechanics only — never a durable
  id, root, cache permit, or cross-run identity (PY-220);
- avoid total-ordering dunders; use named keys and equal-rank disposition;
- `__repr__` / `__str__` are diagnostics only — never serialization, roots,
  identity, parser round-trips, or exception classification;
- operator overloading only where the type owns a clear algebra that cannot
  conceal policy or unit conversion; otherwise use named methods;
- `__del__`, weakref callbacks, and `atexit` never complete semantic work.

## 3.7 Determinism and ambient state

### PY-300 — no ambient semantic inputs

Semantic-profile code does not read:

- environment variables;
- locale;
- wall-clock time, date, timezone, or monotonic time;
- randomness or UUID generation;
- current working directory or home directory;
- filesystem enumeration order;
- network availability;
- process, thread, task, or context-local identity;
- `PYTHONHASHSEED`;
- global mutable configuration;
- plugin/import discovery;
- cache warmth;
- observer presence;
- worker completion order.

If one of these is a legitimate input, a boundary owner observes it and passes
an exact typed value or typed unavailability. Relevant environment identity is
recorded in the account without becoming semantic authority.

Profiling/logging may observe time outside the semantic result and account
roots. It cannot branch semantic behavior. Process-local check reuse may avoid
repeating established work under PY-320; cache warmth cannot change the checked
proposition or the resulting value and account.

### PY-301 — no implicit normalization

Unicode, whitespace, case, labels, dates, paths, identifiers, and source text
are normalized only under a named policy. The policy is an explicit input or a
fixed part of the exact proposition.

`str(value)`, `repr(value)`, `.lower()`, locale-sensitive conversion, or
third-party coercion is not normalization authority.

### PY-302 — numeric and temporal context is explicit

At a semantic waist:

- `bool`, `int`, `float`, and enum species are not silently interchangeable;
- `Decimal` precision and rounding are explicit arguments or fixed by the
  owning proposition — ambient decimal context MUST NOT select semantics;
- temporal calendar, timezone, precision, and ambiguity policy are explicit;
- naive `datetime` values MUST NOT cross semantic waists where timezone can
  matter unless the proposition declares naive-local meaning;
- canonical numeric encoding binds scale and normalization.

## 3.8 Effects, observers, callbacks, and caches

### PY-310 — semantic execution owns its state

A semantic run owns fresh private working state. Caller-owned output
containers, prepopulated lists, custom collection subclasses, report
destinations, and observer buffers cannot participate in semantic execution.

Return semantic values/accounts first. Project to compatibility destinations
afterward, failure-isolated.

### PY-311 — observers cannot alter or erase results

Logging, metrics, tracing, reports, checkpoints, viewers, differential
comparators, and optional evidence producers are observers unless their result
is explicitly part of the semantic proposition.

Observer failure:

- returns an unavailable observer result or typed observation failure;
- does not erase, change, reorder, or reclassify the semantic value/account;
- does not become mutation permission;
- does not enable otherwise unrequested semantic work through sink presence.

### PY-312 — callbacks are exceptional

A semantic request does not accept arbitrary callables.

A contextual predicate is allowed only when all are true:

- the source/compiler owner has already produced a closed finite candidate set;
- the callable is pure and frontend-owned;
- its exact policy/implementation identity is bound where required;
- it receives an immutable typed state view, not XML/raw text/a mutation API;
- it cannot create candidates, operations, dependencies, or legal instants;
- it cannot widen the candidate population or target region;
- failure becomes typed unavailability.

Other callbacks belong after the semantic result or in a boundary/tooling
profile.

### PY-313 — higher-order callables, decorators, and contracts

Local lambdas and closures are allowed for pure mechanical expressions that
capture only immutable locals and do not escape. Do not store a closure,
`functools.partial`, or arbitrary callable in a semantic carrier, plan,
operation, admission object, or retained artifact. A contextual predicate that
owns eligibility, ordering, identity, or selection uses an explicit nominal
interface and bound policy identity (PY-312).

Transparent decorators with no runtime semantic effect are allowed
(`@final`, `@dataclass`, `@override`, and equivalent typing/representation
decorators). Forbidden in the semantic profile are decorators that catch
exceptions, retry, cache invisibly, register dynamically, rewrite signatures,
select policy, add authorization, build codecs from annotations, change sync
to async, or turn domain failure into an exception.

Runtime contract or decorator frameworks MUST NOT be the sole semantic
enforcement mechanism, MUST NOT disappear under optimization flags in a way
that changes domain outcomes, and MUST NOT turn domain outcomes into hidden
exception control flow. Prefer constructor validation, exact programming
exceptions, typed domain outcomes, explicit pure validators, and independent
checkers. Boundary adapters return typed terminals rather than decorator
exceptions.

**LawVM repository note (Reference Profile material at 1.0):** `icontract` is
forbidden in the semantic profile. Tooling may use it only as redundant
developer instrumentation over a pure function whose correctness survives
contracts disabled. An unused or semantic-path icontract dependency must be
removed or confined to an explicit test/dev extra. Enforcement:
`LAWVM_PYTHON_ENFORCEMENT_SPEC.md`.

`singledispatch`, metaclasses, and descriptors remain forbidden for semantic
dispatch (PY-100). Production monkeypatching is forbidden; a monkeypatch-only
test cannot be the sole proof of production-path liveness.

### PY-320 — caches are operational services

Semantic carriers do not hide mutable caches or `cached_property`.

A semantic cache:

- has a named lifecycle owner;
- uses a complete key over all meaning-bearing inputs and policies;
- returns immutable owned values;
- cannot grant authority or skip required validation;
- rejects corruption and recomputes;
- has explicit invalidation/eviction;
- produces cold/warm value-and-account parity.

A decorator cache is categorically allowed only as a bounded pure scalar memo:
a module-level function decorated with `functools.lru_cache(maxsize=<positive
int literal>)` where (1) there are no `*args`/`**kwargs` and every parameter is
annotated `str`, `str | None`, `bytes`, one exact `Enum` class, `int` (then
`typed=True` is required), or a homogeneous tuple of these, after resolving
module-level type aliases, and every parameter default is a literal or a
module-level constant; (2) the return annotation is one of those types,
`re.Pattern[str]`, or a `NamedTuple`/frozen slots dataclass or tuple composed
of them; (3) the body reads only its parameters and module-level constants,
performs no attribute or subscript store and no `global`/`nonlocal`, and calls
only builtins, `str`/`bytes`/`re.Pattern`/`re.Match` methods,
`re.compile`/`re.escape`, the constructor of its return type, and same-module
functions that themselves satisfy (3); (4) production code never calls its
`cache_clear`/`cache_info`. `functools.cache`, `maxsize=None`, methods,
closures, the call form `lru_cache(...)(f)` and every other decorator cache
(also under an import alias) are forbidden; there is no register
or bank path. Each such memo is covered by the shared cold/warm parity test.
Each key must preserve
every distinction on which the result depends (PY-201, PY-221), including policy, enum domain and nominal identity where relevant.
`typed=True` distinguishes only immediate argument types: `(True,)`, `(1,)`
and `(1.0,)`, or equal frozen records containing those species, can still
collide. Composite keys require a validated homogeneous domain or an explicit
owned species-preserving key. Exact admission of `tuple[int, ...]` excluding
booleans needs no redundant tagging. Do not hash a whole tree on every hit to
avoid designing the key. See the [Python functools documentation](https://docs.python.org/3.14/library/functools.html#functools.lru_cache).
Corpus/source-root caches use explicit service/session scope rather than
ambient global state.

A manual cache is categorically allowed in two forms. A local memo is a
function-local `{}`/`dict()` that is never returned, aliased, stored to an
attribute, container or global, or captured by a closure used other than by
direct call; it may be passed as an argument to a bare lowercase function
name when every call that receives it or that call's result through enclosing
expressions is also a bare lowercase function name, not a method, constructor
or computed callee, and the result is not stored to an attribute, container
or global (what the callee does with the argument is not checked). A cache
service is a non-frozen `@dataclass(slots=True, eq=False)` (no `unsafe_hash`)
or `__slots__` owner class whose `clear()` resets every cache attribute, which
defines or assigns no `__eq__`, `__hash__` or JSON codec surface, and whose
instances are never a frozen-dataclass field or a module-scope binding. The
allowance covers form, not key correctness: each
service has a cold/warm parity test and a changed-premise falsifier that the
manual-cache curtain names. Module-global caches and caches held by frozen
carriers have no allowance.

A completed check may be reused only for the exact subject, original premises,
checker/profile and lifetime for which it was established. A proposition-
specific process-local record may retain the immutable subjects and findings;
equal-content different objects cannot borrow an attempt-bound check. Such
reuse does not grant mutation permission, durable proof transport, a different
receiving relation, or admission of newly imported material. Public receiving
checks and genuinely independent checks remain required by their owners.
Copying or serialization cannot transfer process-bound evidence; ordinary
immutable values need no denial hooks. Test changed premises/profile, mutable
nested inputs, copy/pickle refusal where applicable, and cold/warm value-and-
account parity. Count checks by distinct subject and boundary to expose
redundant rechecking without confusing it with independent evidence.

### PY-321 — registries are closed and deterministic

A semantic registry is built from one explicit immutable row population,
rejects duplicates, and freezes before use.

Forbidden:

- import-side-effect registration;
- decorator registration;
- runtime append/monkeypatch;
- public mutable dict authority;
- vocabulary depending on which modules happened to import.

A registry is evidence of declared vocabulary, not proof that every row has a
live producer or consumer.

## 3.9 Failure and assertions

### PY-400 — domain uncertainty is a value

Expected conditions such as absent, ambiguous, unsupported, unavailable,
withheld, no-write, residual, currentness-uncheckable, or source-pathology are
typed outcomes, not broad exceptions.

The central question is not exceptions versus `Either` versus `match`. It is:

> **What is the function's semantic codomain, and which conditions are
> legitimate members of it?**

For an adverse condition, also ask:

> Could this occur during a valid execution over admissible real-world input?

If yes, it is normally a typed outcome. If no, it is normally an exception.
Do not put an impossible implementation defect into an ordinary recoverable
sum/`Either`/`Result` merely because that shape is explicit.

Mechanism preference (strongest first):

1. Make the bad state unconstructible (closure types; downstream accepts only
   closed values).
2. Use a proposition-specific sum for legitimate alternatives (`BindingOutcome`,
   not a generic `Either[str, T]`).
3. Use accumulating / per-member outcomes when the denominator must be conserved
   (fail-fast `Either` is often too weak — it short-circuits and collapses
   distinct failure meanings).
4. At an external boundary, decode documented third-party exceptions into that
   algebra.
5. Use exceptions (or process failure) for violated invariants and
   implementation defects so ordinary control flow cannot continue as though
   they were domain outcomes.

Representation decision table:

| Condition | Best representation |
|---|---|
| Truly optional, neutral absence | Optional / maybe-shaped typed field or sum |
| Expected finite semantic alternatives | Proposition-specific closed sum |
| Ordinary success/failure, one failure channel | Narrow result/sum owned by that proposition |
| Several independent failures / conserved population | Per-member outcomes + population account (PY-200) |
| Expected third-party failure reported by exception | Narrow adapter catch → typed value |
| Unknown provider/plugin failure | Typed unexpected-boundary failure (PY-713) |
| Invalid constructor arguments | Exception |
| Violated internal invariant | Exception; stop ordinary semantic continuation |
| Cancellation | Propagated control effect, not ordinary domain failure |
| Checker rejects an execution | Typed checker verdict that blocks sealing/promotion |
| Observer fails | Separate observer failure; semantic result survives |

Three-way representation rule (Python-local summary of the hierarchy):

| Condition | Representation |
|---|---|
| Valid semantic input; changes legitimate caller behavior | Closed typed value; caller uses exhaustive `match` |
| Expected external/operational condition reported as exception | Owning adapter catches the exact class and returns a closed typed value |
| Occurs only when an implementation contract/invariant was violated | Exact exception; propagate, or translate once at the owning abstraction |

Fourth case at untrusted provider/plugin/worker edges: outermost containment
may emit an explicitly `UnexpectedExternalFailure` (or equivalent) terminal.
Do not relabel unknown provider failure as malformed input or ordinary
semantic rejection (PY-713). A worker supervisor may record `WorkerCrashed`
(or equivalent) to preserve batch accounting, but that must invalidate or
make reliance-uncheckable the batch — never normalize a compiler bug into an
ordinary unsupported-amendment member.

Forbidden: a universal `Either[LawVMError, T]` / generic shared failure
channel that collapses unrelated propositions, optionalizes distinct evidence,
destroys population accounting, or normalizes defects into ordinary `Left`.

Exceptions represent:

- constructor-contract violation or wrong Python-level type from a caller;
- programming/invariant defect or impossible internal state;
- an exact OS/network/storage/provider **protocol** failure at the dependency
  edge (the library or OS may raise);
- unexpected failure outside the domain algebra.

`raise` remains normal for those programming and mechanical-contract cases.
Do not use exceptions for target-not-found, source-unavailable, unsupported
amendment, ambiguity, withheld operation, or no-write-required — those are
outputs of the legal computation. Prefer typed owners over EAFP patterns that
collapse missing target, malformed key, wrong population, and programming
error into one catch. `NotImplementedError` is for unimplemented developer
interfaces only — never for unsupported amendment families or source shapes
LawVM cannot yet compile (those are typed domain outcomes).

Prefer exact leaf exception types for mechanical contracts. Exception messages
are diagnostic prose, not stable reason codes; typed failure records carry
stable codes. Exception objects do not enter semantic results, retained
artifacts, or roots.

Never classify failures by matching exception-message text. When a library
uses one exception class for both malformed input and adapter misuse, do not
map every catch to `MalformedInput` — prefer documented exact classes, explicit
pre-validation, machine-readable library codes, `UnexpectedExternalFailure`,
or propagation inside trusted semantic code.

Two levels stay distinct:

```text
dependency protocol:
    may raise OSError / TimeoutError / library exception

boundary adapter:
    catches documented classes narrowly
    returns typed boundary outcome (Produced / typed failure / …)

semantic consumer:
    never sees the third-party exception protocol
```

Unexpected provider failure may become `UnexpectedExternalFailure` where
population accounting requires continuation; otherwise it aborts the owning
boundary operation. It MUST NOT be relabelled as malformed source or ordinary
semantic rejection.

Practical flow:

```text
hostile/external input
    -> boundary adapter: catch documented third-party exceptions
       -> typed decode/acquisition outcome
typed candidate
    -> closure owner: closed value or typed rejection/residual
closed semantic value
    -> total operation: value, or raise on invariant defect
outer untrusted provider
    -> optional UnexpectedExternalFailure terminal
```

Compact doctrine: use the type system to exclude impossible states; use
proposition-specific result values for expected alternatives; use accumulating
outcomes when the denominator must be conserved; translate third-party
exceptions into those values only at the owning boundary; keep implementation
defects exceptional so ordinary control flow cannot continue as though they
were legitimate domain outcomes. Exception-to-exception translation is
permitted only once at a genuine abstraction boundary, to bind a more exact
subject or invariant while preserving the cause; otherwise the original
exception propagates.

### PY-401 — broad handlers are hard zero in semantic code

Forbidden in the semantic profile:

- bare `except`;
- `except Exception` or `BaseException`;
- `contextlib.suppress`;
- `contextlib.ExitStack` / `AsyncExitStack` (callback suppress and cleanup
  reorder belong only at an owned boundary session);
- truthy / non-`False` returns from `__exit__` / `__aexit__` (the suppression
  protocol);
- `@contextmanager` / `@asynccontextmanager` that swallow after `yield`,
  except the sole owned primitive `named_swallow` (typed Finding witness;
  programming bugs re-raise);
- catch-and-return-empty;
- catch-and-try-another-semantic-path;
- catch-and-downgrade without a typed witness;
- control flow from `finally` (`return` / `break` / `continue`, semantic
  reclassification, fallback selection);
- raising a *new* exception from `finally` without chaining/`ExceptionGroup`
  accounting when a primary failure is active (cleanup must not silently
  replace the primary — see PY-404);
- loss of exception chaining;
- swallowing `KeyboardInterrupt`, `SystemExit`, `GeneratorExit`, or caller
  cancellation as legal-domain failure.

Mechanical `@contextmanager` resource/lifetime scopes (locks, executor
shutdown, cache scopes) remain allowed when they do not suppress and do not
change semantic state (PY-122). Machine evidence for suppress/cleanup debt
lives in the enforcement specification and its inventories — not as normative
rule text.

The default semantic function contains no exception handler. A narrow handler
is justified only for (A) translating an exact programming exception into a
more specific programming exception, (B) atomic candidate-state containment of
a documented mechanical mutation failure into an already-defined typed
`FailedBeforeWrite` / `FailedAfterWrite` terminal, or (C) exact adapter
containment of a known boundary exception class at the narrowest call.
Unknown exceptions still propagate.

Exception-to-exception translation (`except Low as e: raise High(...) from e`)
is justified only when all hold:

1. the condition remains a defect/invariant violation, not a domain outcome;
2. the higher layer owns a genuinely different proposition or invariant;
3. the lower exception leaks an irrelevant implementation detail;
4. the higher exception adds exact structured context (subject, stage,
   profile, operation/state identity);
5. no caller is expected to recover and continue normally;
6. the `try` block is narrow;
7. the cause is preserved with `from exc`;
8. translation happens once, not at every stack frame.

Do not wrap merely to replace one prose message with another. If the lower
exception already carries the exact subject and profile, let it propagate.

Catch the narrow exception actually owned. Convert it to a typed boundary or
domain result only at the owner that can state its subject, mutation state,
retryability, and terminal disposition.

Boundary-profile outer containment may catch `Exception` only under the exact
requirements in §4 / PY-713.

### PY-402 — assertions are forbidden in semantic production

`assert` is forbidden in semantic-profile production code. Use explicit
validation, typed findings/residuals, or explicit invariant exceptions.

Semantic behavior must be identical under `python -O`.

`typing.assert_never()` remains appropriate for exhaustive closed-union
dispatch; it is not an `assert` statement.

Contracts and test-only assertions may duplicate a load-bearing invariant for
diagnostic value; they are never its sole enforcement. `icontract` is not a
semantic contract mechanism (PY-313).

### PY-403 — safe failure rendering

A failure record carries validated fields:

- exact unit/subject identity;
- stage/boundary;
- stable reason code;
- exception class name where relevant;
- bounded safe detail;
- whether mutation began or landed;
- retryability only where owned.

Do not call arbitrary `repr`, properties, iteration, or user-defined
stringification merely to report a failure.

Use explicit chaining:

```python
raise ExactBoundaryFailure(...) from exc
```

Prefer `from exc`; use `from None` only when the lower detail is already
retained and hiding it cannot obstruct accountability.

### PY-404 — exception groups and cancellation

`ExceptionGroup` / `except*` belong only at structured-concurrency boundary
orchestration. They are hard zero in the synchronous semantic core.

Where used at a boundary:

- prefer `except* ExactFailure` over `except* Exception`;
- preserve one unit identity and terminal per failed task;
- never flatten several failures into one message-only result;
- propagate unrecognized subexceptions;
- merge order must not be exception-arrival order;
- if primary and cleanup failures both exist, preserve both — do not let
  cleanup silently replace the primary error.

Cancellation has two distinct owners:

```text
caller / process cancellation
    propagates as control flow after mechanical cleanup
    MUST NOT become “one unavailable domain unit” for the whole run

owned per-unit timeout or cancellation
    MAY become a typed unit terminal while the parent population continues
```

Keep caller cancellation distinct from a typed per-unit `TimedOut` where that
terminal is owned. The parent MUST NOT turn whole-run cancellation into a
single semantic residual that pretends the population completed.

## 3.10 Serialization and trust boundaries

### PY-500 — one exact codec per retained or outward type

A durable codec defines:

```text
schema id and version
exact accepted fields
required/optional fields
unknown-field policy
enum codec
numeric and size bounds
canonical encoding
identity/root recipe
migration/legacy reader policy
typed failure
```

Forbidden:

- `dataclasses.asdict` or `astuple` as canonical output;
- reflection over fields;
- `default=str`;
- `repr` fallback;
- arbitrary object hooks;
- permissive "serialize whatever is present" mappings;
- auto-schema generation from annotations;
- set iteration as sequence;
- non-string mapping keys;
- silently omitted unsupported fields.

### PY-501 — strict decode before semantic construction

At an untrusted, retained, or hash-bearing JSON boundary:

- cap input bytes and structural depth;
- reject duplicate keys;
- reject `NaN`, `Infinity`, and `-Infinity`;
- reject floats unless the exact schema owns them;
- distinguish booleans from integers where relevant;
- require exact string keys;
- reject unknown load-bearing fields;
- require all required fields;
- validate integer/string/list sizes;
- decode to exact owned built-ins;
- then construct and validate the nominal LawVM carrier.

A verifier must not establish canonical-profile or byte identity by weaker
Python equality of decoded trees (PY-221). Compare exact species/structure or
the already owned canonical bytes under the receiving proposition.

Private disposable tooling JSON may use a lighter decoder only when it cannot
become semantic, retained, cached, or public input.

### PY-502 — canonical and diagnostic value algebras remain distinct

Do not collapse:

- flexible bounded diagnostic values;
- canonical hash-bearing values;
- public/retained wire values;
- legal-state semantic objects.

Movement among them is an explicit projection. A frozen mapping is not thereby
canonical. A JSON-shaped value is not thereby safe for hashing or publication.

### PY-503 — no floats in commitment domains

Floating point is forbidden in legal-state, identity, commitment, certificate,
coverage denominator, and authority-bearing values unless a proposition
defines an exact floating-point profile and checker.

Use integers, scaled integers, `Decimal`, `Fraction`, or a typed measurement
record. Report-only performance measurements may use floats outside semantic
roots.

### PY-504 — codec lifecycle: unknown fields and version disposition

Every durable codec declares its **lifecycle class**:

```text
ephemeral_tooling
retained_hash_bearing
public_wire
```

Default unknown-field policy by class:

- **ephemeral_tooling** — may ignore unknowns only when the document cannot
  become semantic, retained, cached, or public input; still reject when the
  same bytes feed a stricter class.
- **retained_hash_bearing** — reject unknown fields; reject missing required
  fields; no default injection; no silent field drop on encode.
- **public_wire** — same as retained_hash_bearing unless a named, versioned
  compatibility reader is explicitly owned.

Version disposition when schema id matches but version differs:

1. Prefer a named migrator that rebuilds into the current owned carrier and
   emits migration/legacy evidence (new identity/root as the migrator owns).
2. Else keep old retained bytes addressable under the old schema id+version
   (explicit equality-domain policy under PY-221) — never re-meaning under the
   new id.
3. Else typed reject / unavailable — never a partial decode that drops
   unknowns or fills newly required fields with guessed defaults.

Forbidden:

- ignore-unknown on retained/public decode “for forward compatibility”;
- writing defaults into required fields without a named migrator;
- treating presence of an unknown field as advisory evidence that mutates
  legal state;
- absorbing retained byte-identity questions into permissive decode;
- unavailable-artifact / canonical-error codecs that invent success-shaped
  placeholders instead of an exact typed terminal.

PY-500 still requires each codec to declare its unknown-field knob; this rule
supplies the categorical defaults and version matrix. PY-501 remains the
decode checklist at untrusted/retained/hash-bearing JSON boundaries.

## 3.11 Resource and concurrency totality

### PY-600 — resource exhaustion cannot look like success

Where input can be hostile or corpus-scale, the owner states applicable bounds:

- bytes, rows, nodes, tokens, nesting, recursion, regex/parser work;
- decompression/archive expansion;
- memory and task count;
- timeout and cancellation;
- partial-work disposition.

Timeout, cancellation, memory/resource failure, worker death, and truncated
input become typed attempted-unit outcomes **when the owner declares a
per-unit population that continues**. They do not silently produce a smaller
successful population. Whole-run caller/process cancellation still follows
PY-404 (propagate after cleanup; do not rebrand as one unavailable unit).

### PY-601 — ordered replay remains ordered

Do not parallelize causally ordered legal-state writes or let completion order
become operation order.

Parallel work is allowed around the fold for independent acquisition, parsing,
statutes, projections, comparisons, and stable native kernels.

Every worker returns a typed success/failure record. The parent:

- accounts for every submitted unit;
- merges by an explicit stable key;
- detects duplicate units;
- preserves multiplicity;
- treats cancellation and worker failure as terminals;
- does not use Python process objects as semantic identity.

### PY-602 — no fire-and-forget semantic work

Semantic tasks have structured lifetime. No orphan task, background thread,
atexit hook, finalizer, or implicit executor may continue changing a semantic
population after its owner returns.

### PY-603 — async boundary ownership

`async def`, `await`, `async for`, and `async with` are hard zero in the
semantic profile. The semantic computation is synchronous and deterministic
over exact values.

Async belongs only to boundary orchestration with measured value (parallel
acquisition, storage/provider I/O, independent remote lookups, API transport,
bounded projections). Results are collected into a complete, deterministic,
immutable population before semantic invocation.

Prefer structured concurrency (`asyncio.TaskGroup` or equivalent). Forbid
fire-and-forget `create_task` / `ensure_future` unless the task is immediately
owned by an explicit structured-lifetime object and cannot outlive it.
`gather(return_exceptions=True)` is acceptable only inside a boundary wrapper
that associates every item with its submitted unit, distinguishes
success/typed-failure/unexpected-exception/cancellation, propagates caller
cancellation, rejects duplicate or missing results, and reorders by submitted
unit identity. Async generators are boundary-only and need an explicit
termination protocol.

Threads and process pools may run independent units around the fold; they must
not order causally ordered legal-state mutation. Process-pool returns are
reconstructed and validated as LawVM-owned values — pickle transport inside a
trusted same-run pool is not a semantic artifact. Locks, queues, events, and
`contextvars` are orchestration plumbing only; they must not select operation
family, admission, target resolution, snapshot ownership, or query semantics.

### PY-604 — foreign kernels are explicit mechanical dependencies

A native/FFI or foreign kernel used from semantic or boundary code MUST
declare:

- exact input and output types;
- version and relevant execution profile;
- determinism assumptions;
- threading and resource behavior;
- numeric precision;
- failure protocol;
- reconstruction of returned values into owned nominal carriers.

Worker count, BLAS scheduling, device selection, or similar mechanical knobs
MUST NOT alter semantic results. Undeclared foreign kernels are ambient
capability escapes (PY-300 / PY-006).

## 3.12 Parsing and regex

### PY-700 — surface recognition cannot authorize semantics

Regex, substring checks, and classifiers may prefilter, tokenize, or emit typed
surface observations. They do not decide a legal action, target, lifecycle,
scope, identity, or authority.

A family of related productions belongs to one recognizer/parser rather than
an expanding set of mutually compensating regexes.

### PY-701 — regex must be structurally bounded

Production regexes pass the repository's safety wrapper and required-literal
discipline where applicable. Unknown private-parser structure fails loud.

Hot or attacker-controlled patterns have adversarial complexity tests. A
performance guard does not prove semantic correctness.

### PY-702 — private implementation APIs are isolated

Use of a private CPython or third-party implementation API requires one exact
adapter, version-floor pin, typed surface, fail-loud unknown handling, and an
exception-register entry with a re-review trigger.

No private implementation object crosses a semantic waist.

### PY-703 — structured parser and store boundaries

XML, SQL, streaming cursors, and similar external structured parsers/stores
belong to the boundary profile. They terminate into nominal LawVM values before
semantic code.

XML / tree parsers must own:

- entity and network resolution policy (default: none);
- depth, node, and byte-expansion bounds;
- namespace handling;
- source-byte versus character offset species;
- parser recovery mode;
- unknown-element disposition;
- preservation of exact source evidence.

A permissive or recovering parser must not silently produce a clean semantic
input from hostile or incomplete markup.

SQL / row stores must use:

- parameterized queries;
- explicit transaction scope;
- explicit `ORDER BY` whenever order is claimed;
- reconstruction of each admitted row into a nominal LawVM value.

Database row order is never semantic by itself. Uniqueness constraints do not
replace typed duplicate accounting.

Streaming cursors and database/XML iterators are boundary-local. Semantic APIs
consume complete owned populations, not live cursors.

JSON retained/public codecs remain under PY-500–PY-504 (duplicate-key and
nonfinite rejection, unknown-field and version disposition, size/depth bounds,
field-by-field nominal construction).

Logging, metrics, and warnings are observers only. They must not parse back
into compiler facts, alter semantics by configuration, serve as evidence by
presence, include arbitrary `repr`, or erase a semantic result on observer
failure. Warnings are never legal-domain outcomes. `sys.exit` is CLI
entrypoint-only.

## 4. Boundary profile

Boundary code exists to contain dynamism, not to leak it.

### PY-710 — exact ingress/egress shape

A boundary function:

1. identifies the exact external subject;
2. applies size and resource bounds before expensive work;
3. validates exact types before invoking arbitrary protocols;
4. copies data into owned built-ins;
5. decodes into a nominal LawVM carrier;
6. returns `Produced` or a typed boundary-specific unavailability/failure;
7. records relevant provider/environment identity;
8. does not grant replay, publication, or institutional authority.

### PY-711 — boundary-only mechanisms

The following are permitted only in named boundary-profile modules/functions:

- optional dynamic imports;
- third-party protocol inspection;
- generic external mappings/iterables;
- network/filesystem/subprocess interaction;
- current time for an observation timestamp;
- environment and platform reads;
- outer containment of arbitrary provider/plugin exceptions;
- transport/API `TypedDict`;
- boundary-local checked `cast`.

Each use must terminate before semantic code and be covered by an exact
success, unavailable, hostile-object, and malformed-input test.

### PY-712 — optional dependency absence is typed

Optional dependency import is lazy at the named adapter. Absence returns typed
unavailability. It does not:

- select a weaker semantic algorithm silently;
- alter a claim without changing the account;
- make a clean result from missing evidence;
- broaden the base dependency set.

### PY-713 — external containment

A boundary may catch `Exception` only at the outermost call to an external
provider/plugin/worker when narrower types cannot be trusted.

The handler must:

- carry exact subject and boundary identity;
- state whether mutation or external side effect began;
- emit a typed terminal;
- preserve exception class and bounded safe detail;
- never return an empty success value;
- never retry through a different semantic path;
- be registered as a boundary-containment site.

### PY-714 — projection is one-way

Projection/rendering/reporting consumes typed semantic values/accounts.
Projection output never becomes semantic input, identity, target selection,
authority, or correctness evidence merely because it is convenient to parse.

### PY-715 — retained artifact writes are atomic

A retained or hash-bearing artifact MUST NOT become visible at its final
identity until its complete bytes and integrity conditions are established.
The writer declares three separate guarantees: atomic reader visibility,
crash durability of acknowledged publication, and concurrent publisher identity
consistency. It must meet the declared failure model and must not claim durable
publication from atomic visibility alone.

On a local POSIX filesystem an informative pattern is: owned temp → flush →
file `fsync` where durability requires it → same-filesystem `os.replace`.
Before replace, failure removes the temp rather than publishing partial bytes.
If the Linux filesystem contract promises the new directory entry survives a
crash, synchronize the containing directory after replace (or establish an
equivalent mechanism) before acknowledging durable success. A post-replace
sync failure cannot be reported as durable success. See [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html).
Databases and object stores may use different mechanisms for these guarantees.
Content-addressed stores re-check identity under their lock after taking the
lock, or provide equivalent concurrency control; silent conflicting contents
under one identity are forbidden.

Diagnostic scratch and private disposable tooling output that cannot become
semantic, retained, cached or public input need no retained-publication
protocol. Choose synchronization and locking from the actual consumer failure
model; do not add `fsync` everywhere or invent a universal writer framework.

### PY-716 — retry does not change the proposition

A boundary retry:

- retries the same exact external subject and operation;
- uses an explicit retry policy;
- preserves attempt accounting;
- MUST NOT fall back to a different semantic algorithm;
- MUST NOT duplicate external side effects when the provider supports an
  idempotency key (carry that key when available);
- returns `side_effect_status=UNKNOWN` (or an owned equivalent) where failure
  leaves completion uncertain.

Network, storage, API, and publication boundaries that retry without this
discipline invent a second proposition.

## 5. Tooling and test profile

### PY-800 — tools do not become owners accidentally

Tools and scripts may use reflection, dynamic imports, flexible dataframes,
ordinary mappings, or exploratory code. They must not:

- be imported by semantic-profile code;
- mutate legal state except by calling the same typed production owner;
- create a second parser/compiler/authority path;
- write retained artifacts without an exact codec/lifecycle owner;
- describe a census as correctness or coverage;
- rewrite a baseline to absorb unrelated changes;
- manufacture a consumer to justify an abstraction.

### PY-801 — tests prove the maintained path

Unit construction of a finding or result does not prove production liveness.

Every load-bearing guard has:

- a synthetic trip proof;
- a passing control;
- a maintained production-path violating witness;
- a test of the public/retained surface where reliance occurs;
- a noninterference test where the guard is observational.

Monkeypatch-only tests may probe a boundary, but cannot be the sole evidence
that the actual producer and consumer are connected.

### PY-802 — generated code is not an escape hatch

Generated Python declares its generator, schema/input roots, regeneration
command, and ownership. Generated output follows the profile of its consumers.
A generator may not emit constructs forbidden to hand-written code.

### PY-803 — load-bearing docstring contract

Docstrings are locally explanatory projections. They may describe the
proposition a symbol claims to implement; they do not establish that it does,
and they grant no semantic, replay, publication, or compatibility authority.

Require a structured docstring only at load-bearing seams:

- semantic waist functions;
- serving semantic owners;
- checkers;
- boundary adapters;
- retained codecs;
- public or provisionally outward APIs;
- types whose assurance terms are easy to overread.

Recommended sections: subject, inputs, returns, side effects, raises,
nonclaims, specification owner. Domain terminals belong under returns, not
raises. Raises documents programming and invariant exceptions only. State
purity/mutation and exact nonclaims when words such as canonical, complete,
authoritative, proof, serving, admission, or certificate could be overread.
Do not restate every field already explicit in the type.

Hard forbids:

- runtime parsing of docstrings;
- hashing docstring text into semantic identities;
- generating codecs or policy from docstrings;
- treating doctest success as assurance proof;
- comments or commit messages granting authority or overriding typed behavior;
- using exception messages as stable machine-readable semantics.

A documentation gate may check that selected symbols contain required
sections. It must not infer semantic correctness from prose.

When a function carries LawVM proof obligations beyond local explanatory
prose, declarations use **named, versioned obligation IDs** (restricted
docstring or adjacent comment surface), not arbitrary Python expressions in
the docstring. Extraction is AST/static only: no runtime `__doc__` parsing,
no `get_type_hints` execution of the semantic module for contract authority,
and no change to runtime behavior under `python -O` / `-OO`. Unknown,
duplicate, or unsupported obligation IDs fail loud. See §11.

## 6. Standard construction patterns

## 6.1 Closed semantic outcome

```python
from dataclasses import dataclass
from typing import assert_never, final

@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Selected[T]:
    value: T
    evidence: SelectionEvidence

@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Absent:
    evidence: AbsenceEvidence

@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Ambiguous:
    candidates: tuple[Candidate, ...]
    blockers: tuple[Blocker, ...]

type SelectionOutcome[T] = Selected[T] | Absent | Ambiguous | Blocked

def consume(outcome: SelectionOutcome[Value]) -> Result:
    match outcome:
        case Selected(value=value):
            return use(value)
        case Absent():
            return handle_absence()
        case Ambiguous(candidates=candidates):
            return handle_ambiguity(candidates)
        case Blocked():
            return handle_blocked()
        case _ as unreachable:
            assert_never(unreachable)
```

## 6.2 Phase-local builder

```text
exact typed input
    -> private mutable workspace
    -> total accounting and validation
    -> finish/freeze once
    -> deeply immutable semantic value + account
```

The workspace has no codec, authority field, public equality, cache identity,
or consumer outside its phase.

## 6.3 Boundary adapter

```text
external bytes/object/provider
    -> size/resource bound
    -> exact external validation
    -> copy into owned built-ins
    -> nominal LawVM construction
    -> Produced(value, account)
       | Unavailable(exact disposition)
       | BoundaryFailure(exact terminal)
```

## 6.4 Explicit canonical projection

```text
semantic carrier
    -> exact field-by-field projection
    -> canonical value algebra
    -> domain-separated bytes/root
```

No dataclass reflection or generic object conversion participates.

## 7. Hard-forbid summary

The semantic profile is hard zero for the following mechanism classes:

| Class | Hard-forbidden mechanisms |
|---|---|
| Dynamic shape | reflection, dynamic attributes, runtime class discovery, metaclass/descriptor semantics, automatic schema/codec reflection |
| Untyped shape | `Any`, bare `object`, open semantic mappings, unchecked `cast`, ignores, variadic semantic APIs, semantic `TypedDict`/`NamedTuple` |
| Mutable escape | mutable children, caller aliases, live `memoryview`/`mmap`/`bytearray` retained across a waist, lazy results, hidden caches, mutable globals, import-side-effect registries |
| Implicit protocols | result truthiness, positional iteration/unpacking, implicit status by length, custom semantic total ordering |
| Population loss | unaccounted filters, set/dict dedup, duplicate-key overwrite, non-strict correspondence, first-wins/equal-rank selection, mutating a container while `for`-iterating it by name |
| Accidental identity | `id`, built-in `hash`, position, address alone, rendered text, random/time/process identity |
| Ambient input | env, locale, time, random, cwd, filesystem order, plugin discovery, hash seed, cache state, observer presence |
| Failure masking | broad/bare catches, `suppress`, assert-only guards, fallback semantic paths, finally control flow, ExceptionGroup in sync semantic core |
| Codec escape | `asdict`, `astuple`, `repr`, `default=str`, pickle, arbitrary hooks, permissive unknown fields, ignore-unknown retained/public decode, duplicate-key collapse, guessed defaults on version skew |
| Effect escape | caller-owned sinks, influential observers, arbitrary callbacks, fire-and-forget tasks, mutable import-time registration, semantic async |
| Contract escape | `icontract` / decorator contracts as semantic enforcement, docstring/annotation authority |
| Unsafe execution | eval/exec/compile, shell interpolation, sys.path mutation, unbounded hostile input |
| Parser/store escape | permissive XML recovery as clean input, unordered SQL as semantic order, live cursors across semantic waists |
| Publish escape | torn retained writes that look like success; last-writer-wins without identity re-check on content-addressed stores |
| Construction escape | custom `__new__` on frozen semantic carriers; module `__getattr__` as a lazy semantic outcome API |

The boundary profile permits only the boundary-specific mechanisms in §4.
The tooling profile permits exploratory mechanisms but not semantic ownership.

## 8. Exceptions and categorical allowances

### 8.1 Default

The semantic-profile exception set is empty by default.

LawVM does not preserve marginally useful mechanisms merely because a few
sites exist. Fixing or rewriting the sites is preferred to maintaining a
fine-grained permanent policy.

### 8.2 Categorical allowances

These are part of the standard and are not exception entries:

- `object.__setattr__` during frozen construction as constrained by PY-100
  (direct call only; no generic wrapper; literal field name; construction-time
  `__post_init__` only — transitional custom `__init__` is residual debt, not
  a greenfield categorical allowance);
- local mutable workspace as constrained by PY-123;
- side-effect-free copy/reduction refusal on process-bound evidence records:
  a hook that only raises `TypeError` grants no reconstruction or serialization
  capability (PY-002). Reconstructing hooks and arbitrary reducers remain
  forbidden; ordinary immutable values need no such hooks;
- constructor-replay reducer on an immutable container: `__reduce__` /
  `__reduce_ex__` whose body is exactly `return (OwnClass, (<projection>,))`
  with `OwnClass` the enclosing class and the projection `self.<field>` or a
  `dict` / `tuple` / `list` call on `self` or on `self.<field>`, or a
  `__deepcopy__` whose body only builds `OwnClass(<args>)` from one or more
  positional arguments, each such a projection, `deepcopy(<projection>, memo)`
  or `{k: deepcopy(v, memo) for k, v in self.items()}` with `deepcopy` bound
  only by `from copy import deepcopy`, registers it as `memo[id(self)]`, and
  returns it. The projections name every declared field of the class once, in
  declaration order; a whole-`self` view replays only a single-field class, and
  `self.__dict__` / `vars(self)` never qualify.
  The shape replays the public constructor and grants no codec, state, or
  retained-pickle capability (PY-002); any other reducer remains forbidden;
- container iteration (PY-223): the `__iter__` of a class directly subclassing
  `collections.abc` `Mapping` / `Sequence` / `Set` / `Collection`, without
  `yield`, whose body is exactly `return iter(<p>)`, or `<name> = <t>` then
  `return iter(<name>)`, where `<p>` is `self.<field>` or `<t>`, `<t>` is
  `tuple(self.<field>)` or `tuple(<n> for <target> in self.<field>)` with one
  unfiltered generator, `<target>` made only of names and `<n>` one of them,
  `<field>` is declared on that class, `__iter__` takes only `self`, and the
  module binds neither `iter` nor `tuple`;
- ordinary exact field access;
- exact type checks;
- generic same-type patch (`dataclasses.replace` / `copy.replace` / equivalent)
  only under PY-124 dual clearance (reconstruction-safe **and** an exact
  registered successor proposition); reconstruction-safe alone is not a
  categorical production allowance;
- local set/dict/list use whose semantics cannot escape and whose population is
  already conserved;
- a bounded pure scalar memo, a local memo, or a cache service, each exactly
  as defined in PY-320;
- report-only performance floats outside semantic/account roots;
- `TYPE_CHECKING` imports that do not create runtime annotation strings;
- explicit local imports used solely to avoid optional dependency import cost
  in a boundary-profile adapter.

### 8.3 Exact exception register

A real deviation requires one exact machine-readable entry in
`tests/data/lawvm_python_exception_register.json`:

```text
exception id
rule id
profile
path and symbol
mechanism
why rewriting is currently impossible or materially worse
exact semantic influence
why the exception cannot authorize or widen a proposition
owner
guard-liveness tests
review trigger
deletion trigger
```

Rules:

- no aggregate count budget substitutes for exact entries;
- no wildcard path over a semantic package;
- no "legacy" or "convenience" reason;
- no exception granted by an inline comment alone;
- moving the site or changing the mechanism invalidates the entry;
- a new Python minor, dependency major, owner change, or semantic consumer
  change reopens the entry;
- an exception is deleted when its trigger is met.

Validation and CI ownership are specified in
`LAWVM_PYTHON_ENFORCEMENT_SPEC.md`.

## 9. Enforcement requirements

Every hard rule has the strongest practical combination of:

1. type-checker rule;
2. AST/import-graph curtain;
3. constructor/runtime invariant;
4. production-path falsifier;
5. adversarial property or mutation test.

These mechanisms have one normative owner: this standard plus the underlying
semantic rule. Multiple checks are not duplicate architecture when they prove
different layers.

Every static gate must:

- scan the intended complete profile;
- fail on parse/inventory failure rather than silently skip;
- include a synthetic fixture that trips;
- include a clean fixture that passes;
- report exact path, symbol, line, and rule;
- remain hard zero in the semantic profile;
- validate the exception register;
- be registered in CI/shard ownership;
- be run explicitly when `--affected` cannot see whole-graph changes.

Runtime qualification includes, as applicable:

- nested mutation and caller-alias attacks;
- hostile mappings/iterators/stringification;
- duplicate-equal occurrence and duplicate-key cases;
- `PYTHONHASHSEED`, locale, timezone, filesystem-order, and cache-order
  perturbation;
- `python -O`;
- observer/callback failure;
- cold/warm cache parity;
- cancellation/resource failure;
- corrupted codec/root/receipt/account fixtures;
- direct production-route guard liveness.

## 10. Change control

### 10.1 Adding code

A change touching semantic-profile code states:

- proposition and owner;
- exact inputs and outputs;
- population/multiplicity/order law;
- identity/equality domain;
- mutable workspace and freeze boundary, if any;
- ambient dependencies;
- failure/unavailability outcomes;
- codec/commitment effects;
- observer/cache/concurrency effects;
- predecessor/deletion disposition.

It does not add a Python mechanism merely because it is idiomatic.

### 10.2 Adding a mechanism

An unlisted Python syntax or standard-library operation is allowed when it
introduces no new semantic capability and satisfies all existing ownership,
shape, failure, determinism, population, and effect rules. A mechanism that
introduces a new capability or failure channel requires an explicit standard
amendment before use in the semantic profile.

Examples that need no individual ruling when existing rules already hold:

- assignment expressions;
- local tuple unpacking;
- f-strings used solely for diagnostics;
- ordinary `if` / `for`;
- local helper functions;
- arithmetic over already validated integers.

Examples that do require an amendment or exact exception:

- resumable / lazy execution escaping a waist;
- new exception-containment patterns;
- hidden mutable lifetime;
- reflection or dynamic dispatch;
- ambient inputs;
- new concurrency or effect channels;
- authority-adjacent decorator or contract frameworks.

When an amendment is required, it must show:

- the missing capability or failure channel;
- why existing allowed mechanisms cannot express it;
- the semantic failure channels;
- the exact profile;
- enforcement and falsifier;
- whether the mechanism should be categorical or exceptional.

Do not recreate a predecessor-refusal wall of one rule, scanner, and ratchet
per newly noticed syntax token.

### 10.3 Tightening

Hard-zero rules remain hard zero. Boundary/tooling exceptions may only shrink.

A newly discovered violation is fixed or entered as an exact exception after
review. It is not absorbed into a count baseline.

### 10.4 Public and retained artifacts

This standard does not make a Python dataclass, annotation, codec, or root
public. Public and retained contracts still require their own consumer,
lifecycle, compatibility, authority, and human ratification.

### 10.5 Edition identity toward LawVM Python standard 1.0

External projects and reviewers should eventually be able to say:

> This code uses **LawVM Python standard 1.0**.

Until owner ratification of **1.0**:

- the current edition is **0.9 (publication-candidate)** (banner date + this
  section);
- cite **title + status date + consuming-tree git commit** (not a floating
  “latest”);
- a 1.0 cut freezes the rule IDs in §§3–5 and §7 for that edition, plus the
  four stable non-authority bullets under §11 (annotations ≠ runtime facts;
  annotation introspection ≠ authority; proof outputs are bounded evidence;
  no proof tool grants mutation/serving/publication authority). The remainder
  of §11 (Contract IR, `Annotated` refinements, external verifier wiring) stays
  experimental under the Verification Extension until independently ratified.
  Later amendments bump the edition and publish a short changelog of rule-id
  adds/renames/deletes;
- enforcement inventories and debt baselines may harden after 1.0 without
  changing the language text when they only close residual debt under existing
  rules;
- examination atlas cards and internal wave notes remain non-normative
  inputs to future amendments — they never silently widen or soften 1.0.

A 1.0 ratification checklist (owner-mediated):

1. every hard-forbid class in §7 has a stated enforcement strategy
   (typecheck, AST curtain, runtime falsifier, or explicit “manual review
   only” nonclaim);
2. PY-504 lifecycle defaults are applied or exact-excepted on every retained /
   public codec in the citing tree;
3. greenfield §0.1 checklist is answerable for a new package without reading
   wave queues;
4. no open STANDARD_GAP that blocks answering “what must a codec do with
   unknown fields / version skew?”;
5. banner Status date and edition string match the ratified commit.

Edition identity (`standard_edition` in `tests/data/lawvm_python_rule_index.json`)
is distinct from artifact `schema_version` fields (rule-index schema shape;
exception-register schema in `tests/data/lawvm_python_exception_register.json`).
Ratifying 1.0 updates `standard_edition` only; do **not** bump exception-register
`schema_version` merely because the language edition changed.

## 11. Verification-aware static layers (experimental; not frozen for 1.0)

**Status:** experimental programme. Detailed Contract IR, `Annotated`
refinement vocabulary, and external verifier wiring live in
[`LAWVM_PYTHON_VERIFICATION_EXTENSION.md`](LAWVM_PYTHON_VERIFICATION_EXTENSION.md)
(extension **0.1**). They are **not** part of the stable 1.0 core obligation
set until independently ratified and returned under the extension’s
return-to-core gate.

Stable non-authority rules that **do** belong in the eventual 1.0 core (and
apply now):

- annotations do not establish runtime semantic facts;
- runtime introspection of annotations does not create authority;
- proof or checker outputs are evidence with explicitly bounded strength;
- no proof tool grants mutation, serving, or publication authority.

```text
LawVM Python language selected
    ≠
all existing LawVM code already conforms
```

## 12. Nonclaims

This standard does not:

- authorize a semantic implementation or serving cutover;
- decide B versus C history architecture;
- create a universal result, dossier, registry, operation, or service;
- make a report or evidence object authoritative;
- prove a checker independent;
- ratify persistence, publication, currentness, or institutional authority;
- promise compatibility for internal Python APIs;
- imply that all frontends share one semantic implementation;
- make Python the public trust artifact;
- adopt a custom `.lawpy` syntax or make a type-checker plugin the language
  owner;
- grant authority from contract, refinement, or solver evidence alone.

The public proof surface remains a language-neutral, explicitly checkable
artifact. Python may generate it; another implementation must be able to check
it from the frozen contract.

## 13. Greenfield do / don't (compact)

For a new semantic-profile package claiming this standard:

**Do**

- freeze closed nominal carriers; copy buffers to owned `bytes` at admission;
- name population, order, multiplicity, equality domain, and failure algebra;
- use exact codecs with lifecycle class + unknown-field/version policy (PY-504);
- publish retained artifacts atomically (PY-715);
- keep async, reflection, ambient clock/env, and lazy escapes at named
  boundaries only;
- prefer named factories / proposition-specific successors; treat generic
  same-type patch as owner-internal mechanism under PY-124 dual clearance.

**Don't**

- retain `memoryview` / `bytearray` / live iterators across a waist;
- mutate a list/dict/set while `for`-iterating it by name;
- ignore unknown fields on retained/public decode;
- use `NewType` alone as a trust boundary;
- treat pretty JSON, `repr`, pickle, or built-in `hash` as commitments;
- invent SemanticBase / universal Validated markers / per-token scanners;
- mint replay, publication, or certificate authority from a green language
  gate.

## 14. Bottom line

LawVM Python is deliberately boring at the semantic boundary:

```text
closed nominal carriers
deeply owned immutable state (including buffers)
explicit inputs and policy
closed outcomes
total populations
intrinsic identity
named equality domains
explicit order
exact failure
exact codecs with lifecycle defaults
atomic retained publish
no ambient effects
capability-level rules, not token-by-token refusals
verification-aware static layers over stock CPython
citation-ready edition identity toward standard 1.0
```

Regulate capabilities and failure channels, not every syntax form. Unlisted
ordinary Python is fine when it adds no new semantic power; new power requires
an amendment. Prefer positive contracts for proposition, population, effect,
and nonclaims once kernels are stable. A project that points at this standard
is promising the greenfield mandate (§0.1), not merely borrowing vocabulary.
Python remains flexible inside run-owned workspaces, boundary adapters, and
tools. That flexibility stops before it can silently decide legal state,
identity, completeness, authority, or a durable claim.
