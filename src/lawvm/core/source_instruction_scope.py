"""``lawvm.source_instruction_scope.v0`` — SOURCE-owned instruction-occurrence
identity + an omission-honest pilot scope manifest (source-scope contract,
adjudication review; reworked to close the source-scope denominator review
and its occurrence-identity findings).

**REVERSIBLE / EVIDENCE-ONLY / OFF THE AUTHORITY WAIST.** This module mints no
replay authority, admits nothing, mutates no state, writes no file, and emits no
outward certificate. It establishes the *denominator* that every later proof
binds:

1. a stable **occurrence identity** derived from SOURCE identity ONLY, and
2. an omission-honest **scope manifest** over those occurrences.

**Schema stability (RC0, owner ratification 2026-07-17).** The v0 schema *names*
below (``_SCHEMA_*``) are RC0: the SEMANTICS are ratified but the wire
schema/names are **NOT frozen** — treat every ``lawvm.*.v0`` id here as
EXPERIMENTAL / DRAFT / non-stable-until-owner-ratified. A schema name may still
change; nothing outside this repo may rely on these strings. Critically, the
occurrence IDENTITY (``occurrence_id``) is computed over the source-identity
coordinates ONLY and does **not** include any ``_SCHEMA_*`` string (occurrence-identity-preimage),
so a future schema-name change can never renumber an unchanged source triple.

**Why the source scope precedes downstream proof**: the human account and every
later proof (scope label account → candidate → dossier → verification → grant →
execution → publication) should bind
a stable, source-owned occurrence id *from the beginning*. If the id were minted
from parser output, re-running the parser (or picking a different candidate)
would silently renumber the population every later artifact points at.

**Reliance-denominator standing FAILS CLOSED — NO manifest can be a reliance
denominator today (denominator-standing-contract).** The pass-1 rework trusted two CALLER
LABELS as proof: ``source_identity_basis == "canonical_source_unit"`` (a caller
string) was read as proof of a canonical source unit, and
``declaration_provenance == "independent_source_enumeration"`` was stamped merely
because the caller picked that builder. **A public builder name, an exact string,
or an ``object.__setattr__`` is NOT provenance.** Both are now DEMOTED to
descriptive metadata; neither gates denominator standing.

Denominator standing is now a SINGLE TOTAL, validator-produced
:class:`DenominatorResult` that every public/serialized surface derives from
(:attr:`PilotScopeManifest.denominator_standing`, :attr:`~PilotScopeManifest.is_draft`,
and the serialized transport ALL read from it). It is
``reliance_denominator_eligible`` ONLY when ALL hold:

* the reconciliation verdict is ``RECONCILED``;
* a :class:`CanonicalSourceUnitBinding` proof carrier is present and
  ``is_valid`` — it would recompute/compare every occurrence's ``source_unit_id``
  against a real :class:`lawvm.substrate.source.SourceUnit` identity;
* an :class:`IndependentEnumerationCommitment` proof carrier is present and
  ``is_valid`` — it binds the declared population to a source-bound enumeration
  (its own provenance/root, distinct from the rows);
* the population is non-empty and closed-world where required.

**Neither proof carrier can be validly constructed yet — they need the FORBIDDEN
upstream ``substrate.source.SourceUnit`` / ``SourceBundleVersion`` lane plus an
owner-ratified identity crosswalk/freeze. Their ``is_valid`` therefore returns
``False`` for EVERY instance today, and the proof fields default ABSENT, so
:meth:`PilotScopeManifest.denominator_result` is ``not_a_reliance_denominator``
for EVERY manifest right now — regardless of any caller label, builder name, or
``object.__setattr__``.** :func:`assert_reliance_denominator` is a thin wrapper
that raises unless the result is eligible; today it rejects everything. The exact
recompute/binding each proof must perform WHEN the upstream lands is documented on
    the carrier classes and in the source-identity dependency record.

**Occurrence identity derives from, and ONLY from, SOURCE coordinates:**

    source_identity_basis  (provisional handle vs canonical source unit)
    source_unit_id
    locator  (a TYPED, canonical, source-addressed row key — typed-source-locator)
    instruction_unit_kind

It MUST NOT depend on: the parser-selected action/verb; the eventual candidate; a
construction-family guess that may change; or an ordinal in parser OUTPUT. The
locator's clause discriminator is a SOURCE coordinate (a clause ordinal *within
the source container*, or a source character span), never a parser action.

**Generality.** The same :class:`SourceInstructionUnit` shape is the denominator
for a text span, an effects-table row, a metadata event, a gazette table cell, or
a structured-XML instruction node — it is *not* "a parsed operation".

**Orthogonal status axes.** An occurrence carries ten orthogonal status
axes, not one collapsed lifecycle enum; a display top-line may be *derived* but
the canonical account preserves every axis.

**Hostile-input boundary.** Adversarial DATA is in scope: subclass overrides,
lying ``str``/``bool`` scalars, ``object.__setattr__`` mutation of a caller
object, and mutable-container aliasing. Every trust-boundary carrier is
exact-type-checked (``type(x) is C`` — subclasses rejected), every relied-on
scalar is exact ``str``/``bool``/``int`` (a lying ``str`` subclass is rejected
before any comparison), every collection is defensively snapshotted into a tuple
of freshly-reconstructed exact carriers, and every relied-on id/root is
RECOMPUTED from the reconstructed primitive snapshot — never trusted from a
caller property. Hostile in-process CODE (monkey-patching module state,
``object.__setattr__`` reaching into a carrier this module already owns) is out
of scope; that boundary equally defeats every frozen carrier in the codebase.
"""
from dataclasses import dataclass, field
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, map_root
from collections.abc import Mapping

class SourceInstructionScopeError(ValueError):
    """A source-instruction-scope object violates a v0 schema invariant."""


# Schema / domain tags (design-name ``lawvm.source_instruction_scope.v0``).
# RC0 — EXPERIMENTAL / DRAFT / non-stable-until-owner-ratified (see module
# docstring). These strings are transport-only; NONE is part of an occurrence
# IDENTITY preimage (occurrence-identity-preimage).
_SCHEMA_UNIT = "lawvm.source_instruction_unit.v0"
_SCHEMA_STATUS = "lawvm.source_instruction_status.v0"
_SCHEMA_OCCURRENCE = "lawvm.source_instruction_occurrence.v0"
_SCHEMA_DECLARED = "lawvm.source_instruction_declared.v0"
_SCHEMA_MANIFEST = "lawvm.pilot_scope_manifest.v0"

_DOMAIN_UNIT = "source_instruction_unit"
_DOMAIN_STATUS = "source_instruction_status"
_DOMAIN_OCCURRENCE = "source_instruction_occurrence"
_DOMAIN_DECLARED = "source_instruction_declared"
_DOMAIN_MANIFEST = "pilot_scope_manifest"
# MapRoot domains — the two keystones (declared universe map + row map).
_DOMAIN_DECLARED_MAP = "lawvm.pilot_scope_manifest.v0.declared_universe"
_DOMAIN_ROW_MAP = "lawvm.pilot_scope_manifest.v0.row_map"


# --------------------------------------------------------------------------- #
# Input bounds (resource-safety; typed rejections, never a raw error).         #
# --------------------------------------------------------------------------- #

_MAX_ID_LEN = 512
_MAX_STR_FIELD_LEN = 512
_MAX_REF_LEN = 2048
_MAX_DETAIL_LEN = 1024
_MAX_PATH_STEPS = 64
_MAX_ENUM_REFS = 4096
# A generous cardinality bound on a single manifest's declared/row populations.
_MAX_POPULATION = 1_000_000


# --------------------------------------------------------------------------- #
# Exact-type scalar guards (the overridable-waist pattern).                    #
# --------------------------------------------------------------------------- #


def _exact_str[T](
    value: T, name: str, *, allow_empty: bool = False, max_len: int = _MAX_STR_FIELD_LEN
) -> str:
    """Return ``value`` iff it is an EXACT ``str`` (not a subclass), within
    bounds. Rejects a lying ``str`` subclass (whose ``__eq__``/``__ne__`` could
    lie) BEFORE any comparison, and rejects ``bool``/``int`` supplied where a
    string is relied on."""
    if type(value) is not str:
        raise SourceInstructionScopeError(
            f"{name} must be an exact str (type(x) is str; subclasses rejected), "
            f"got {type(value).__name__}"
        )
    if not allow_empty and not value:
        raise SourceInstructionScopeError(f"{name} must be non-empty")
    if len(value) > max_len:
        raise SourceInstructionScopeError(
            f"{name} exceeds max length {max_len} (got {len(value)})"
        )
    return value


def _exact_bool[T](value: T, name: str) -> bool:
    """Return ``value`` iff it is an EXACT ``bool``. Rejects ``int``/``str``/a
    truthy object supplied where a boolean claim is relied on."""
    if type(value) is not bool:
        raise SourceInstructionScopeError(
            f"{name} must be an exact bool (type(x) is bool), got {type(value).__name__}"
        )
    return value


def _exact_int[T](value: T, name: str, *, min_value: int) -> int:
    """Return ``value`` iff it is an EXACT ``int`` (``bool`` rejected — note
    ``type(True) is bool``, not ``int``) and ``>= min_value``."""
    if type(value) is not int:
        raise SourceInstructionScopeError(
            f"{name} must be an exact int (type(x) is int; bool rejected), "
            f"got {type(value).__name__}"
        )
    if value < min_value:
        raise SourceInstructionScopeError(f"{name} must be >= {min_value}, got {value}")
    return value


def _exact_str_tuple[T](
    value: T, name: str, *, max_len: int, max_items: int, min_items: int = 0
) -> tuple[str, ...]:
    """Snapshot a caller collection into a fresh tuple of EXACT strings.

    Rejects a non-tuple (kills mutable-list aliasing: a caller-supplied ``list``
    mutated post-construction can never change our copy) and every non-exact-str
    element. A tuple is immutable, so aliasing the reconstructed tuple is safe.
    """
    if type(value) is not tuple:
        raise SourceInstructionScopeError(
            f"{name} must be a tuple (a mutable list is rejected — post-construction "
            f"mutation must not change a frozen carrier), got {type(value).__name__}"
        )
    if len(value) < min_items:
        raise SourceInstructionScopeError(
            f"{name} must have at least {min_items} element(s), got {len(value)}"
        )
    if len(value) > max_items:
        raise SourceInstructionScopeError(
            f"{name} exceeds max cardinality {max_items} (got {len(value)})"
        )
    return tuple(_exact_str(v, f"{name}[{i}]", max_len=max_len) for i, v in enumerate(value))


def _require_bounded_tuple[T](
    value: tuple[T, ...], name: str, *, max_items: int
) -> tuple[T, ...]:
    """Reject a non-tuple (an infinite/oversized generator can never be admitted)
    and bound its cardinality BEFORE any element is materialized/iterated. A tuple
    is already fully materialized, so ``len`` is safe and no unbounded iteration
    occurs. Returns the tuple unchanged (element snapshotting happens downstream)."""
    if type(value) is not tuple:
        raise SourceInstructionScopeError(
            f"{name} must be a tuple (an arbitrary/possibly-infinite iterable is rejected "
            f"before materialization), got {type(value).__name__}"
        )
    if len(value) > max_items:
        raise SourceInstructionScopeError(
            f"{name} exceeds max cardinality {max_items} (got {len(value)})"
        )
    return value


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + "…(truncated)"


# --------------------------------------------------------------------------- #
# Closed vocabularies.                                                         #
# --------------------------------------------------------------------------- #

# The kind of source-instruction UNIT (the denominator is source-shaped,
# jurisdiction-agnostic). Adding a kind is a schema change (v0 → v1).
SOURCE_INSTRUCTION_UNIT_KINDS: frozenset[str] = frozenset(
    {
        "text_span",  # a span of enacting text (FI johtolause instruction, …)
        "effects_table_row",  # a structured effects/amendment table row (UK)
        "metadata_event",  # a metadata amendment event
        "gazette_table_cell",  # a gazette / official-journal table cell (EE)
        "structured_xml_node",  # a structured-XML instruction node (EU/AKN)
    }
)

# The declared basis of the occurrence's SOURCE identity. ``provisional_draft_handle``
# is a structural handle (e.g. ``fi/1021/2000#enacting-provision``) that WILL
# change when the canonical ``SourceUnit`` / ``SourceBundleVersion`` identity
# lands; ``canonical_source_unit`` claims a frozen, source-bundle-owned identity.
# **DESCRIPTIVE ONLY — NOT a denominator gate (denominator-standing-contract).** The pass-1 code
# trusted ``== "canonical_source_unit"`` as proof of a canonical source unit; a
# caller string / ``object.__setattr__`` is NOT provenance. Denominator standing
# now derives from a validator-produced :class:`DenominatorResult` gated on the
# proof carriers, never on this label. This axis still contributes to the
# occurrence-identity preimage (two occurrences that disagree about their claimed
# basis are distinct), but it can NEVER flip a denominator decision.
SOURCE_IDENTITY_BASES: frozenset[str] = frozenset(
    {"provisional_draft_handle", "canonical_source_unit"}
)

# The universe kind (what the enumeration source E *is*), mirroring
# ``corpus_totality.UNIVERSE_KINDS``. ``closed_world_claim`` may be true ONLY for
# a closed-world source (a signed registry / static manifest), never a crawl.
SCOPE_UNIVERSE_KINDS: frozenset[str] = frozenset(
    {
        "observed_source_read",  # our own read of an obtained source artifact
        "static_manifest",  # a static manifest listing every declared unit
        "official_signed_enumeration",  # a signed official enumeration of units
        "curated_slice",  # a deliberately curated draft slice (the FI pilot)
    }
)

# How the DECLARED universe was established (independent-source-enumeration). Only
# ``independent_source_enumeration`` can back a reliance denominator;
# ``self_declared_draft`` (declared universe derived from the rows) carries NONE.
DECLARATION_PROVENANCES: frozenset[str] = frozenset(
    {"self_declared_draft", "independent_source_enumeration"}
)

# --- The ten orthogonal status axes. Each is CLOSED; the first value #
# is the conservative default (nothing done / nothing authorized / not          #
# reliable). ``verification``/``grant``/``execution``/``publication``/          #
# ``reliance`` default to their SAFE state per AGENTS.md §0.                     #

ENUMERATION_STATUSES: frozenset[str] = frozenset(
    {"enumerated", "provisional", "superseded"}
)
SOURCE_AVAILABILITY_STATUSES: frozenset[str] = frozenset(
    {"unknown", "available", "partial", "unavailable"}
)
EXTRACTION_STATUSES: frozenset[str] = frozenset(
    {"not_started", "extracted", "partial", "failed"}
)
CANDIDATE_POPULATION_STATUSES: frozenset[str] = frozenset(
    {"not_populated", "populated", "empty_population"}
)
DOSSIER_STATUSES: frozenset[str] = frozenset({"absent", "incomplete", "assembled"})
VERIFICATION_STATUSES: frozenset[str] = frozenset(
    {"unverified", "verified", "refuted", "uncheckable"}
)
GRANT_STATUSES: frozenset[str] = frozenset(
    {"not_granted", "granted", "denied", "revoked"}
)
EXECUTION_STATUSES: frozenset[str] = frozenset(
    {"not_executed", "executed", "failed"}
)
PUBLICATION_STATUSES: frozenset[str] = frozenset(
    {"unpublished", "published", "retracted"}
)
RELIANCE_STATUSES: frozenset[str] = frozenset(
    {"not_reliable", "reliance_with_residuals", "reliance_ready"}
)


# --------------------------------------------------------------------------- #
# SourceInstructionLocator — a TYPED, canonical, source-addressed row key.      #
# --------------------------------------------------------------------------- #

# Closed vocabulary of structural TARGET levels, ordered coarse→fine. A locator's
# ``target_path`` is an ordered descent whose level ranks STRICTLY increase, so a
# path is a genuine descent (no ascending, no duplicate level). Adding a level is
# a schema change.
SOURCE_TARGET_LEVELS: tuple[str, ...] = (
    "part",
    "chapter",
    "section",
    "subsection",
    "paragraph",
    "item",
    "point",
    "sentence",
)
_TARGET_LEVEL_RANK: dict[str, int] = {lvl: i for i, lvl in enumerate(SOURCE_TARGET_LEVELS)}

# The within-source clause discriminator kind. BOTH are SOURCE coordinates —
# never a parser action/verb/candidate: a clause ordinal counts clauses as they
# appear in the source container; a char span addresses source text bytes.
#
# **A bare ``container_ordinal`` is INSUFFICIENT (segmentation-policy-discriminator).** "The Nth clause"
# has no meaning without a segmentation policy: a single combined clause at
# ordinal 1 and the first of two SPLIT clauses both claim ordinal 1 and would
# collide. So a ``container_ordinal`` MUST additionally bind a
# ``segmentation_policy_id`` (+version) — the policy under which clauses were
# counted — and that binding is folded into :meth:`SourceInstructionLocator.canonical_key`,
# so re-segmenting under a different policy changes the id rather than silently
# letting a child inherit the combined id. A ``source_char_span`` is a byte-exact
# source coordinate and needs (and forbids) no segmentation policy.
CLAUSE_DISCRIMINATOR_KINDS: frozenset[str] = frozenset(
    {"container_ordinal", "source_char_span"}
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceInstructionLocator:
    """``SourceInstructionLocator`` — a TYPED, canonical, SOURCE-addressed row key
    (typed-source-locator), replacing the old unchecked semantic string.

    It carries the FULL target address granularity PLUS a mandatory within-source
    clause discriminator, so two distinct instructions in the same enacting
    container against the same target section get DISTINCT ``occurrence_id``\\ s
    (the typed-source-locator collision witness). Fields:

    ``container`` — the enacting container within the SOURCE unit the instruction
        lives in (e.g. ``"johtolause"`` for a FI enacting formula, ``"effects_table"``
        for a UK effects table). A source coordinate, never a parser action.
    ``target_work`` — the work the instruction ADDRESSES (e.g. ``"fi/283/1995"``).
    ``target_path`` — an ordered ``(level, value)`` descent into the target, with
        levels drawn from :data:`SOURCE_TARGET_LEVELS` and STRICTLY increasing
        rank (a genuine descent: no ascending, no duplicate level). Full
        granularity — ``section`` alone, or ``section→subsection``,
        ``section→item``, … — so two clauses against different sub-parts of the
        same section are separated by the path alone.
    ``discriminator_kind`` / ``container_ordinal`` / ``char_span`` — the mandatory
        within-source clause discriminator. Exactly one payload is present,
        matching ``discriminator_kind``. ``container_ordinal`` is the 1-based
        ordinal of the clause WITHIN its source container (the Nth clause as it
        appears in the source text — a source coordinate, NOT a parser candidate
        ordinal). ``char_span`` is a ``[start, end)`` character interval within
        the source unit's enacting text (``end`` strictly greater than ``start``).

        **Char-span coordinate space (source-coordinate residual).** A ``char_span`` indexes
        the source unit's CANONICAL EXTRACTED TEXT under the (future)
        :class:`lawvm.substrate.source.SourceUnit` extraction / ``text_profile``.
        That profile is not yet bound in this lane, so the exact coordinate space
        (which extraction, which normalization) MUST be pinned before any
        ``occurrence_id`` built from a span is frozen for reliance — tracked in
        the source-identity dependency record.

    ``segmentation_policy_id`` / ``segmentation_policy_version`` — REQUIRED with,
        and ONLY with, a ``container_ordinal`` discriminator (segmentation-policy-discriminator). They
        name the segmentation policy under which clauses were counted and are
        folded into :meth:`canonical_key`, so a combined clause at ordinal 1 under
        policy ``P_combined`` and the first of two split clauses at ordinal 1 under
        policy ``P_split`` get DISTINCT ids. A ``source_char_span`` is byte-exact
        and MUST carry neither. **A genuine re-segmentation is NOT implicit
        inheritance** — a child clause does not silently inherit the combined id;
        the population change surfaces as new ids and needs an explicit crosswalk.

    **Instruction-granularity INVARIANT (enforced):** a locator ALWAYS carries a
    within-source clause discriminator, and a ``container_ordinal`` ALWAYS binds a
    segmentation policy, so two instructions at the SAME target address are
    separable and a segmentation change cannot silently conflate them.
    Parser-independence: no field is a parser action — ``container``/``target_*``
    are source addresses, the ordinal/span is a source coordinate, and the
    segmentation policy is a caller-supplied SOURCE-bound coordinate (like the
    span), never a parser verb.
    """

    container: str
    target_work: str
    target_path: tuple[tuple[str, str], ...]
    discriminator_kind: str
    container_ordinal: int | None = None
    char_span: tuple[int, int] | None = None
    segmentation_policy_id: str | None = None
    segmentation_policy_version: str | None = None

    def __post_init__(self) -> None:
        _exact_str(self.container, "SourceInstructionLocator.container", max_len=_MAX_STR_FIELD_LEN)
        _exact_str(
            self.target_work, "SourceInstructionLocator.target_work", max_len=_MAX_STR_FIELD_LEN
        )
        if type(self.target_path) is not tuple:
            raise SourceInstructionScopeError(
                "SourceInstructionLocator.target_path must be a tuple, got "
                f"{type(self.target_path).__name__}"
            )
        if len(self.target_path) > _MAX_PATH_STEPS:
            raise SourceInstructionScopeError(
                f"target_path exceeds max depth {_MAX_PATH_STEPS} (got {len(self.target_path)})"
            )
        prev_rank = -1
        for step in self.target_path:
            if type(step) is not tuple or len(step) != 2:
                raise SourceInstructionScopeError(
                    "each target_path step must be an exact (level, value) 2-tuple, "
                    f"got {type(step).__name__}"
                )
            level, value = step
            _exact_str(level, "target_path level", max_len=64)
            _exact_str(value, "target_path value", max_len=_MAX_STR_FIELD_LEN)
            if level not in _TARGET_LEVEL_RANK:
                raise SourceInstructionScopeError(
                    f"target_path level must be one of {list(SOURCE_TARGET_LEVELS)!r}, got {level!r}"
                )
            rank = _TARGET_LEVEL_RANK[level]
            if rank <= prev_rank:
                raise SourceInstructionScopeError(
                    "target_path levels must STRICTLY increase in rank (a genuine "
                    f"coarse→fine descent, no repeat/ascent); {level!r} does not follow"
                )
            prev_rank = rank
        _exact_str(self.discriminator_kind, "discriminator_kind", max_len=64)
        if self.discriminator_kind not in CLAUSE_DISCRIMINATOR_KINDS:
            raise SourceInstructionScopeError(
                f"discriminator_kind must be one of {sorted(CLAUSE_DISCRIMINATOR_KINDS)!r}, "
                f"got {self.discriminator_kind!r}"
            )
        if self.discriminator_kind == "container_ordinal":
            if self.char_span is not None:
                raise SourceInstructionScopeError(
                    "container_ordinal discriminator must not also carry a char_span"
                )
            _exact_int(self.container_ordinal, "container_ordinal", min_value=1)
            # segmentation-policy-discriminator: a bare ordinal is INSUFFICIENT — it MUST bind the
            # segmentation policy (id + version) it was counted under, folded into
            # the identity, so combined-vs-split cannot collide.
            if self.segmentation_policy_id is None or self.segmentation_policy_version is None:
                raise SourceInstructionScopeError(
                    "a container_ordinal discriminator MUST bind a segmentation_policy_id "
                    "AND a segmentation_policy_version (segmentation-policy-discriminator: 'the Nth clause' is "
                    "meaningless without the segmentation policy that counted clauses — a "
                    "combined clause and the first of two split clauses both claim ordinal 1). "
                    "For a byte-exact address use a source_char_span instead."
                )
            _exact_str(
                self.segmentation_policy_id, "segmentation_policy_id", max_len=_MAX_ID_LEN
            )
            _exact_str(
                self.segmentation_policy_version,
                "segmentation_policy_version",
                max_len=_MAX_STR_FIELD_LEN,
            )
        else:  # source_char_span
            if self.container_ordinal is not None:
                raise SourceInstructionScopeError(
                    "source_char_span discriminator must not also carry a container_ordinal"
                )
            if self.segmentation_policy_id is not None or self.segmentation_policy_version is not None:
                raise SourceInstructionScopeError(
                    "a source_char_span is a byte-exact source coordinate and must NOT carry "
                    "a segmentation_policy_id/version (segmentation-policy-discriminator)"
                )
            if type(self.char_span) is not tuple or len(self.char_span) != 2:
                raise SourceInstructionScopeError(
                    "char_span must be an exact (start, end) 2-tuple, got "
                    f"{type(self.char_span).__name__}"
                )
            start, end = self.char_span
            _exact_int(start, "char_span.start", min_value=0)
            _exact_int(end, "char_span.end", min_value=0)
            if end <= start:
                raise SourceInstructionScopeError(
                    f"char_span must satisfy 0 <= start < end (a clause spans >=1 char); "
                    f"got [{start}, {end})"
                )

    def _discriminator_canonical(self) -> dict[str, JsonValue]:
        if self.discriminator_kind == "container_ordinal":
            # The segmentation policy is part of the discriminator identity
            # (segmentation-policy-discriminator): a different policy → a different key.
            return {
                "kind": "container_ordinal",
                "container_ordinal": self.container_ordinal,
                "segmentation_policy_id": nfc(self.segmentation_policy_id or ""),
                "segmentation_policy_version": nfc(self.segmentation_policy_version or ""),
            }
        if self.char_span is None:
            raise ValueError(
                "SourceInstructionLocator char_span discriminator requires char_span"
            )
        return {"kind": "source_char_span", "char_span": [self.char_span[0], self.char_span[1]]}

    def canonical_key(self) -> dict[str, JsonValue]:
        """The canonical SOURCE-address key — the locator's contribution to the
        occurrence-identity preimage. NO transport schema (occurrence-identity-preimage)."""
        return {
            "container": nfc(self.container),
            "target_work": nfc(self.target_work),
            "target_path": [[lvl, nfc(val)] for lvl, val in self.target_path],
            "discriminator": self._discriminator_canonical(),
        }

    def render(self) -> str:
        """A bounded human-readable rendering for diagnostics ONLY."""
        path = "/".join(f"{lvl}={val}" for lvl, val in self.target_path)
        if self.discriminator_kind == "container_ordinal":
            disc = (
                f"#clause{self.container_ordinal}"
                f"@seg[{self.segmentation_policy_id}:{self.segmentation_policy_version}]"
            )
        else:
            if self.char_span is None:
                raise ValueError(
                    "SourceInstructionLocator char_span discriminator requires char_span"
                )
            disc = f"@chars[{self.char_span[0]},{self.char_span[1]})"
        return _truncate(f"{self.container}:{self.target_work}/{path}{disc}", _MAX_STR_FIELD_LEN)


def _snapshot_locator[T](locator: T) -> SourceInstructionLocator:
    """Return a freshly-reconstructed EXACT :class:`SourceInstructionLocator`.

    Rejects a subclass and re-runs full validation over primitives read once, so
    a caller who later mutates the object they passed cannot change our copy.
    """
    if type(locator) is not SourceInstructionLocator:
        raise SourceInstructionScopeError(
            "locator must be an exact SourceInstructionLocator (subclasses rejected — "
            f"a subclass could override canonical_key), got {type(locator).__name__}"
        )
    return SourceInstructionLocator(
        container=locator.container,
        target_work=locator.target_work,
        target_path=locator.target_path,
        discriminator_kind=locator.discriminator_kind,
        container_ordinal=locator.container_ordinal,
        char_span=locator.char_span,
        segmentation_policy_id=locator.segmentation_policy_id,
        segmentation_policy_version=locator.segmentation_policy_version,
    )


# --------------------------------------------------------------------------- #
# SourceInstructionUnit — the SOURCE-owned occurrence identity.               #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceInstructionUnit:
    """``lawvm.source_instruction_unit.v0`` — the SOURCE-owned occurrence identity.

    The :attr:`occurrence_id` derives from source identity ONLY:

        ``source_identity_basis`` + ``source_unit_id`` + ``locator`` +
        ``instruction_unit_kind``

    and is INDEPENDENT of the parser-selected action, the eventual candidate, a
    construction-family guess, or an ordinal in parser output. Re-running the
    parser, choosing a different candidate, or reclassifying the construction
    family leaves :attr:`occurrence_id` unchanged.

    ``source_identity_basis`` — a closed :data:`SOURCE_IDENTITY_BASES` value.
        DESCRIPTIVE ONLY: it contributes to the identity preimage but is NOT a
        denominator gate (denominator-standing-contract) — denominator standing derives from the
        validator-produced :class:`DenominatorResult`, never from this label.
    ``source_unit_id`` — the id of the containing SOURCE unit (a document /
        source-bundle-owned identity), NOT a parser artifact id.
    ``locator`` — a TYPED :class:`SourceInstructionLocator` (typed-source-locator), NOT a
        bare semantic string.
    ``instruction_unit_kind`` — a closed :data:`SOURCE_INSTRUCTION_UNIT_KINDS`
        value describing the shape of the source unit (never the action it is
        parsed into).
    """

    source_identity_basis: str
    source_unit_id: str
    locator: SourceInstructionLocator
    instruction_unit_kind: str

    def __post_init__(self) -> None:
        _exact_str(self.source_identity_basis, "source_identity_basis", max_len=64)
        if self.source_identity_basis not in SOURCE_IDENTITY_BASES:
            raise SourceInstructionScopeError(
                f"source_identity_basis must be one of {sorted(SOURCE_IDENTITY_BASES)!r}, "
                f"got {self.source_identity_basis!r}"
            )
        _exact_str(
            self.source_unit_id,
            "SourceInstructionUnit.source_unit_id",
            max_len=_MAX_ID_LEN,
        )
        object.__setattr__(self, "locator", _snapshot_locator(self.locator))
        _exact_str(self.instruction_unit_kind, "instruction_unit_kind", max_len=64)
        if self.instruction_unit_kind not in SOURCE_INSTRUCTION_UNIT_KINDS:
            raise SourceInstructionScopeError(
                f"instruction_unit_kind must be one of "
                f"{sorted(SOURCE_INSTRUCTION_UNIT_KINDS)!r}, got "
                f"{self.instruction_unit_kind!r}"
            )

    def _identity_body(self) -> dict[str, JsonValue]:
        # EXACTLY the source-identity coordinates — no action, no candidate, no
        # family, no ordinal, and NO transport schema string (occurrence-identity-preimage) — so the
        # id cannot drift with parser output OR a schema-name change.
        return {
            "source_identity_basis": self.source_identity_basis,
            "source_unit_id": nfc(self.source_unit_id),
            "locator": self.locator.canonical_key(),
            "instruction_unit_kind": self.instruction_unit_kind,
        }

    @property
    def occurrence_id(self) -> str:
        """The stable, source-owned occurrence identity (a ``sha256:`` leaf).

        Recomputed from the primitive snapshot every call — never a cached or
        caller-supplied value.
        """
        return leaf_hash(_DOMAIN_UNIT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # Transport form: the identity body PLUS the (RC0, non-identity) schema tag.
        return {"schema": _SCHEMA_UNIT, **self._identity_body()}


def _snapshot_unit[T](unit: T) -> SourceInstructionUnit:
    """Return a freshly-reconstructed EXACT :class:`SourceInstructionUnit`.

    Rejects a subclass (a subclass could override :attr:`occurrence_id`) and
    deep-reconstructs the locator, so the reconciliation/roots decide on a
    validator-owned primitive snapshot rather than a caller property.
    """
    if type(unit) is not SourceInstructionUnit:
        raise SourceInstructionScopeError(
            "unit must be an exact SourceInstructionUnit (subclasses rejected — a "
            f"subclass can override occurrence_id), got {type(unit).__name__}"
        )
    return SourceInstructionUnit(
        source_identity_basis=unit.source_identity_basis,
        source_unit_id=unit.source_unit_id,
        locator=unit.locator,  # SourceInstructionUnit.__post_init__ re-snapshots it
        instruction_unit_kind=unit.instruction_unit_kind,
    )


# --------------------------------------------------------------------------- #
# SourceInstructionStatus — the ten orthogonal axes (never one lifecycle enum). #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceInstructionStatus:
    """``lawvm.source_instruction_status.v0`` — ten orthogonal per-occurrence axes.

    Each axis is an independent CLOSED-vocabulary fact. Conservative
    defaults encode "no work has advanced this axis yet" and — for verification /
    grant / execution / publication / reliance — the SAFE state per AGENTS.md §0.
    Every axis value is an EXACT ``str`` (a lying ``str`` subclass is rejected
    before the closed-set membership test), so the cross-axis reliance floor
    cannot be bypassed by an object whose ``__ne__`` lies (hostile-input-snapshot).
    """

    enumeration_status: str = "enumerated"
    source_availability_status: str = "unknown"
    extraction_status: str = "not_started"
    candidate_population_status: str = "not_populated"
    dossier_status: str = "absent"
    verification_status: str = "unverified"
    grant_status: str = "not_granted"
    execution_status: str = "not_executed"
    publication_status: str = "unpublished"
    current_reliance_status: str = "not_reliable"

    def __post_init__(self) -> None:
        for value, vocab, name in self._axis_specs():
            _exact_str(value, name, max_len=64)
            if value not in vocab:
                raise SourceInstructionScopeError(
                    f"{name} must be one of {sorted(vocab)!r}, got {value!r}"
                )
        # Cross-axis honesty guard: reliance may not be claimed without
        # verification. A SAFETY floor (never an authority mint) — it can only
        # DOWNGRADE an over-claimed reliance value. Both operands are now exact
        # ``str`` (validated above), so the comparison cannot be spoofed.
        if (
            self.current_reliance_status != "not_reliable"
            and self.verification_status != "verified"
        ):
            raise SourceInstructionScopeError(
                "current_reliance_status may not exceed 'not_reliable' unless "
                "verification_status == 'verified' (reliance is never minted "
                "from an unverified occurrence — AGENTS.md §0)"
            )

    def _axis_specs(self) -> tuple[tuple[str, frozenset[str], str], ...]:
        return (
            (self.enumeration_status, ENUMERATION_STATUSES, "enumeration_status"),
            (
                self.source_availability_status,
                SOURCE_AVAILABILITY_STATUSES,
                "source_availability_status",
            ),
            (self.extraction_status, EXTRACTION_STATUSES, "extraction_status"),
            (
                self.candidate_population_status,
                CANDIDATE_POPULATION_STATUSES,
                "candidate_population_status",
            ),
            (self.dossier_status, DOSSIER_STATUSES, "dossier_status"),
            (self.verification_status, VERIFICATION_STATUSES, "verification_status"),
            (self.grant_status, GRANT_STATUSES, "grant_status"),
            (self.execution_status, EXECUTION_STATUSES, "execution_status"),
            (self.publication_status, PUBLICATION_STATUSES, "publication_status"),
            (
                self.current_reliance_status,
                RELIANCE_STATUSES,
                "current_reliance_status",
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_STATUS,
            "enumeration_status": self.enumeration_status,
            "source_availability_status": self.source_availability_status,
            "extraction_status": self.extraction_status,
            "candidate_population_status": self.candidate_population_status,
            "dossier_status": self.dossier_status,
            "verification_status": self.verification_status,
            "grant_status": self.grant_status,
            "execution_status": self.execution_status,
            "publication_status": self.publication_status,
            "current_reliance_status": self.current_reliance_status,
        }

    def derived_top_line(self) -> str:
        """A DISPLAY-ONLY furthest-honest stage label — NOT a canonical field."""
        if self.current_reliance_status == "reliance_ready":
            return "reliance_ready"
        if self.publication_status == "published":
            return "published_not_reliance_ready"
        if self.execution_status == "executed":
            return "executed_unpublished"
        if self.grant_status == "granted":
            return "granted_not_executed"
        if self.verification_status == "verified":
            return "verified_not_granted"
        if self.dossier_status == "assembled":
            return "dossier_assembled_unverified"
        if self.candidate_population_status == "populated":
            return "candidates_populated_no_dossier"
        if self.extraction_status == "extracted":
            return "extracted_no_candidates"
        if self.source_availability_status == "available":
            return "source_available_not_extracted"
        return "enumerated_only"


def _snapshot_status[T](instruction_status: T) -> SourceInstructionStatus:
    """Return a freshly-reconstructed EXACT :class:`SourceInstructionStatus`."""
    st = instruction_status
    if type(st) is not SourceInstructionStatus:
        raise SourceInstructionScopeError(
            "instruction_status must be an exact SourceInstructionStatus "
            f"(subclasses rejected), got {type(st).__name__}"
        )
    return SourceInstructionStatus(
        enumeration_status=st.enumeration_status,
        source_availability_status=st.source_availability_status,
        extraction_status=st.extraction_status,
        candidate_population_status=st.candidate_population_status,
        dossier_status=st.dossier_status,
        verification_status=st.verification_status,
        grant_status=st.grant_status,
        execution_status=st.execution_status,
        publication_status=st.publication_status,
        current_reliance_status=st.current_reliance_status,
    )


# --------------------------------------------------------------------------- #
# SourceInstructionOccurrence — a unit + its per-axis status (a manifest row). #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceInstructionOccurrence:
    """``lawvm.source_instruction_occurrence.v0`` — a unit + its ten-axis status.

    A manifest ROW. On construction the ``unit`` and ``instruction_status`` are
    exact-type-checked and deep-snapshotted (hostile-input-snapshot), so a caller's later
    mutation of the objects it passed cannot change this row's identity or hash.
    :attr:`occurrence_id` is the unit's stable source-owned id (unchanged as the
    status advances); :attr:`row_id` folds in the current status.
    """

    unit: SourceInstructionUnit
    instruction_status: SourceInstructionStatus = field(
        default_factory=SourceInstructionStatus
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "unit", _snapshot_unit(self.unit))
        object.__setattr__(self, "instruction_status", _snapshot_status(self.instruction_status))

    @property
    def occurrence_id(self) -> str:
        return self.unit.occurrence_id

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_OCCURRENCE,
            "occurrence_id": self.occurrence_id,
            "unit": self.unit.to_canonical_dict(),
            "instruction_status": self.instruction_status.to_canonical_dict(),
        }

    @property
    def row_id(self) -> str:
        return leaf_hash(_DOMAIN_OCCURRENCE, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# DeclaredOccurrence — one member of the DECLARED universe.                    #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DeclaredOccurrence:
    """``lawvm.source_instruction_declared.v0`` — one declared-universe member.

    The DECLARED universe is "what the enumeration source E says should exist".
    Each member is a :class:`SourceInstructionUnit` plus a ``declaration_ref``
    (provenance of WHERE the declaration comes from). The unit is exact-type-checked
    and deep-snapshotted (hostile-input-snapshot).
    """

    unit: SourceInstructionUnit
    declaration_ref: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "unit", _snapshot_unit(self.unit))
        _exact_str(
            self.declaration_ref, "DeclaredOccurrence.declaration_ref", max_len=_MAX_REF_LEN
        )

    @property
    def occurrence_id(self) -> str:
        return self.unit.occurrence_id

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_DECLARED,
            "occurrence_id": self.occurrence_id,
            "unit": self.unit.to_canonical_dict(),
            "declaration_ref": nfc(self.declaration_ref),
        }

    @property
    def declared_id(self) -> str:
        return leaf_hash(_DOMAIN_DECLARED, self.to_canonical_dict())


def _snapshot_declared[T](declared: T) -> DeclaredOccurrence:
    if type(declared) is not DeclaredOccurrence:
        raise SourceInstructionScopeError(
            "declared_universe element must be an exact DeclaredOccurrence "
            f"(subclasses rejected), got {type(declared).__name__}"
        )
    return DeclaredOccurrence(unit=declared.unit, declaration_ref=declared.declaration_ref)


def _snapshot_row[T](row: T) -> SourceInstructionOccurrence:
    if type(row) is not SourceInstructionOccurrence:
        raise SourceInstructionScopeError(
            "rows element must be an exact SourceInstructionOccurrence "
            f"(subclasses rejected), got {type(row).__name__}"
        )
    return SourceInstructionOccurrence(unit=row.unit, instruction_status=row.instruction_status)


# --------------------------------------------------------------------------- #
# ScopeUniverse — what U/E/P are + the relativity claim.                       #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScopeUniverse:
    """The ``universe`` block — what the declared universe IS + the relativity
    claim (mirrors :class:`lawvm.substrate.corpus_totality.CorpusTotalityUniverse`).
    Every scalar is exact-typed and ``enumeration_source_refs`` is snapshotted into
    a tuple of exact strings; ``closed_world_claim`` must be an exact ``bool``
    (hostile-input-snapshot).
    """

    universe_kind: str
    enumeration_source_refs: tuple[str, ...]
    enumeration_policy_id: str
    closed_world_claim: bool

    def __post_init__(self) -> None:
        _exact_str(self.universe_kind, "universe_kind", max_len=64)
        if self.universe_kind not in SCOPE_UNIVERSE_KINDS:
            raise SourceInstructionScopeError(
                f"universe_kind must be one of {sorted(SCOPE_UNIVERSE_KINDS)!r}, "
                f"got {self.universe_kind!r}"
            )
        object.__setattr__(
            self,
            "enumeration_source_refs",
            _exact_str_tuple(
                self.enumeration_source_refs,
                "enumeration_source_refs",
                max_len=_MAX_REF_LEN,
                max_items=_MAX_ENUM_REFS,
                min_items=1,
            ),
        )
        _exact_str(self.enumeration_policy_id, "enumeration_policy_id", max_len=_MAX_ID_LEN)
        _exact_bool(self.closed_world_claim, "closed_world_claim")
        if self.closed_world_claim and self.universe_kind in {
            "observed_source_read",
            "curated_slice",
        }:
            raise SourceInstructionScopeError(
                "closed_world_claim=true is invalid for an "
                f"{self.universe_kind!r} universe — neither an observed source "
                "read nor a curated slice is a closed-world enumeration; a true "
                "claim requires a static_manifest / official_signed_enumeration"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "universe_kind": self.universe_kind,
            "enumeration_source_refs": list(self.enumeration_source_refs),
            "enumeration_policy_id": self.enumeration_policy_id,
            "closed_world_claim": self.closed_world_claim,
        }


# --------------------------------------------------------------------------- #
# Reconciliation — typed shortfall / surplus (omission-honest).               #
# --------------------------------------------------------------------------- #

# Verdict of a declared-universe ↔ row-map reconciliation. RECONCILED does NOT
# mean "complete coverage of the law" — only that the row map exactly matches the
# DECLARED universe (relative to source E). SHORTFALL/SURPLUS/DIVERGENT are typed
# so no gap is silent.
SCOPE_RECONCILIATION_VERDICTS: frozenset[str] = frozenset(
    {"RECONCILED", "SHORTFALL", "SURPLUS", "DIVERGENT"}
)

_DISCREPANCY_KINDS: frozenset[str] = frozenset({"shortfall", "surplus"})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScopeDiscrepancy:
    """One typed reconciliation discrepancy (a shortfall or a surplus).

    ``kind`` is ``"shortfall"`` (a DECLARED occurrence with no row) or
    ``"surplus"`` (a row not in the declared universe). Either way the gap is
    OWNED and typed — never a silent omission.
    """

    kind: str  # "shortfall" | "surplus"
    occurrence_id: str
    detail: str

    def __post_init__(self) -> None:
        _exact_str(self.kind, "ScopeDiscrepancy.kind", max_len=64)
        if self.kind not in _DISCREPANCY_KINDS:
            raise SourceInstructionScopeError(
                f"ScopeDiscrepancy.kind must be 'shortfall'|'surplus', got {self.kind!r}"
            )
        _exact_str(self.occurrence_id, "ScopeDiscrepancy.occurrence_id", max_len=_MAX_ID_LEN)
        _exact_str(self.detail, "ScopeDiscrepancy.detail", allow_empty=True, max_len=_MAX_DETAIL_LEN)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "occurrence_id": self.occurrence_id,
            "detail": nfc(self.detail),
        }


def _snapshot_discrepancy[T](
    discrepancy: T, expected_kind: str, name: str
) -> ScopeDiscrepancy:
    """Return a freshly-reconstructed EXACT :class:`ScopeDiscrepancy`, so a caller
    who later ``object.__setattr__``-mutates a discrepancy it passed cannot change
    a frozen :class:`ScopeReconciliation`. Also enforces the member's kind matches
    the collection it lives in (a ``"surplus"`` in ``shortfalls`` is rejected)."""
    if type(discrepancy) is not ScopeDiscrepancy:
        raise SourceInstructionScopeError(
            f"{name} element must be an exact ScopeDiscrepancy, got "
            f"{type(discrepancy).__name__}"
        )
    fresh = ScopeDiscrepancy(
        kind=discrepancy.kind,
        occurrence_id=discrepancy.occurrence_id,
        detail=discrepancy.detail,
    )
    if fresh.kind != expected_kind:
        raise SourceInstructionScopeError(
            f"{name} member must have kind={expected_kind!r}, got {fresh.kind!r}"
        )
    return fresh


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScopeReconciliation:
    """The result of reconciling the declared universe against the row map.

    Validates its full SEMANTIC invariant (reconciliation-totality), not merely nominal
    types: every ``shortfalls`` member has ``kind=="shortfall"`` and every
    ``surpluses`` member ``kind=="surplus"``; the ``verdict`` is DERIVED from the
    two collections and must match; and the cardinalities are consistent with the
    collections (``declared_count >= |shortfalls|``, ``row_count >= |surpluses|``,
    and the reconciled intersection ``declared_count - |shortfalls|`` equals
    ``row_count - |surpluses|`` and is nonnegative). Members are deep-reconstructed
    so a later mutation of a passed discrepancy cannot change the frozen result.
    A directly-constructed reconciliation therefore cannot assert
    ``RECONCILED`` while carrying a shortfall, nor a count inconsistent with its
    discrepancies.
    """

    verdict: str
    shortfalls: tuple[ScopeDiscrepancy, ...]
    surpluses: tuple[ScopeDiscrepancy, ...]
    declared_count: int
    row_count: int

    def __post_init__(self) -> None:
        _exact_str(self.verdict, "ScopeReconciliation.verdict", max_len=64)
        if self.verdict not in SCOPE_RECONCILIATION_VERDICTS:
            raise SourceInstructionScopeError(
                f"verdict must be one of {sorted(SCOPE_RECONCILIATION_VERDICTS)!r}, "
                f"got {self.verdict!r}"
            )
        if type(self.shortfalls) is not tuple:
            raise SourceInstructionScopeError("shortfalls must be a tuple")
        if type(self.surpluses) is not tuple:
            raise SourceInstructionScopeError("surpluses must be a tuple")
        # bounded-reconciliation-population: bound collection cardinality BEFORE the per-member snapshot
        # iteration (a directly-constructed reconciliation is otherwise unbounded).
        if len(self.shortfalls) > _MAX_POPULATION:
            raise SourceInstructionScopeError(
                f"shortfalls exceeds max cardinality {_MAX_POPULATION} "
                f"(got {len(self.shortfalls)})"
            )
        if len(self.surpluses) > _MAX_POPULATION:
            raise SourceInstructionScopeError(
                f"surpluses exceeds max cardinality {_MAX_POPULATION} "
                f"(got {len(self.surpluses)})"
            )
        # Deep-reconstruct + enforce each member's kind matches its collection.
        object.__setattr__(
            self,
            "shortfalls",
            tuple(_snapshot_discrepancy(d, "shortfall", "shortfalls") for d in self.shortfalls),
        )
        object.__setattr__(
            self,
            "surpluses",
            tuple(_snapshot_discrepancy(d, "surplus", "surpluses") for d in self.surpluses),
        )
        # discrepancy-set-difference: the discrepancy multiset must be a POSSIBLE set-difference
        # result. ``declared − rows`` and ``rows − declared`` are each a SET (no
        # duplicate occurrence) and are DISJOINT. Reject a duplicate occurrence_id
        # within either collection, and any occurrence_id present in BOTH.
        short_ids = [d.occurrence_id for d in self.shortfalls]
        if len(set(short_ids)) != len(short_ids):
            raise SourceInstructionScopeError(
                "shortfalls contains a duplicate occurrence_id — a set-difference "
"result cannot list the same occurrence twice (discrepancy-set-difference)"
            )
        surplus_ids = [d.occurrence_id for d in self.surpluses]
        if len(set(surplus_ids)) != len(surplus_ids):
            raise SourceInstructionScopeError(
                "surpluses contains a duplicate occurrence_id — a set-difference "
"result cannot list the same occurrence twice (discrepancy-set-difference)"
            )
        both = set(short_ids) & set(surplus_ids)
        if both:
            raise SourceInstructionScopeError(
                f"occurrence_id(s) {sorted(both)!r} appear in BOTH shortfalls and "
                "surpluses — declared−rows and rows−declared are disjoint by "
                "construction; a non-disjoint reconciliation is impossible (discrepancy-set-difference)"
            )
        _exact_int(self.declared_count, "declared_count", min_value=0)
        _exact_int(self.row_count, "row_count", min_value=0)
        # Verdict is DERIVED from the collections — a caller cannot label a
        # shortfall-bearing reconciliation "RECONCILED" (reconciliation-totality).
        n_short = len(self.shortfalls)
        n_surp = len(self.surpluses)
        if n_short and n_surp:
            derived = "DIVERGENT"
        elif n_short:
            derived = "SHORTFALL"
        elif n_surp:
            derived = "SURPLUS"
        else:
            derived = "RECONCILED"
        if self.verdict != derived:
            raise SourceInstructionScopeError(
                f"verdict {self.verdict!r} is inconsistent with the discrepancy "
                f"collections (shortfalls={n_short}, surpluses={n_surp} → {derived!r})"
            )
        # Counts must be consistent with the collections: the reconciled
        # intersection is single-valued from either side.
        if self.declared_count < n_short:
            raise SourceInstructionScopeError(
                f"declared_count ({self.declared_count}) < number of shortfalls ({n_short})"
            )
        if self.row_count < n_surp:
            raise SourceInstructionScopeError(
                f"row_count ({self.row_count}) < number of surpluses ({n_surp})"
            )
        if self.declared_count - n_short != self.row_count - n_surp:
            raise SourceInstructionScopeError(
                "counts inconsistent with discrepancies: the reconciled intersection "
                f"declared_count - |shortfalls| ({self.declared_count - n_short}) must equal "
                f"row_count - |surpluses| ({self.row_count - n_surp})"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "verdict": self.verdict,
            "shortfalls": [s.to_canonical_dict() for s in self.shortfalls],
            "surpluses": [s.to_canonical_dict() for s in self.surpluses],
            # Scoped accounting ONLY — never corpus coverage / "% of law".
            "declared_count": self.declared_count,
            "row_count": self.row_count,
        }


# --------------------------------------------------------------------------- #
# Source-identity PROOF carriers — REQUIRED for denominator standing, and       #
# currently UNSATISFIABLE (fail-closed until the upstream SourceUnit lands).     #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CanonicalSourceUnitBinding:
    """Proof carrier (a) — binds a manifest's occurrences to a REAL canonical
    :class:`lawvm.substrate.source.SourceUnit` identity (denominator-standing-contract).

    **FAIL-CLOSED.** No valid binding can be minted in this lane: it needs the
    FORBIDDEN upstream ``substrate.source.SourceUnit`` / ``SourceBundleVersion``
    identity to exist AND an owner-ratified identity crosswalk/freeze. Validity is
    a RECOMPUTATION performed against that real source unit — NOT a stored flag —
    so :meth:`is_valid` returns ``False`` for EVERY instance today and no caller
    label / builder name / ``object.__setattr__`` can flip it.

    ``bound_source_unit_id`` — the ``sha256:`` ``SourceUnit.source_unit_id`` this
        binding CLAIMS to have recomputed. Stored so the future contract has the
        field it will check; carries no authority on its own.

    **FUTURE CONTRACT (enforce when the upstream lands).** Given the frozen
    :class:`lawvm.substrate.source.SourceUnit` ``su``, this binding is valid iff:

    * ``su.source_unit_id == bound_source_unit_id``, where ``su.source_unit_id`` is
      RECOMPUTED from ``su``'s own coordinates (``manifestation_id`` + ``work_id``
      + ``source_role`` + ``extraction_profile`` + ``text_profile`` +
      ``source_locator``) via ``substrate.source`` — never trusted from a caller;
    * EVERY manifest occurrence's ``unit.source_unit_id`` equals a
      ``bound_source_unit_id`` of an accompanying valid binding (no occurrence on a
      provisional handle); and
    * the ``SourceBundleVersion`` that admitted ``su`` is the one the enumeration
      commits to (see :class:`IndependentEnumerationCommitment`).
    """

    bound_source_unit_id: str

    def __post_init__(self) -> None:
        _exact_str(self.bound_source_unit_id, "bound_source_unit_id", max_len=_MAX_ID_LEN)

    def is_valid(self, manifest: PilotScopeManifest) -> bool:
        """Whether this binding is a VALID canonical-source-unit proof.

        Decided by the MODULE-OWNED, exact-type :func:`_binding_is_valid`, NOT by
        this (overridable) method's own body — so a subclass overriding ``is_valid``
        cannot flip a manifest's denominator standing (independent-enumeration-validity); the
        denominator computation calls the module function on an exact-typed carrier.
        Always ``False`` today: the upstream ``substrate.source.SourceUnit`` /
        ``SourceBundleVersion`` lane has not landed and no identity crosswalk/freeze
        is ratified, so there is nothing to recompute against. Fail closed.
        """
        return _binding_is_valid(self, manifest)


def _binding_is_valid[T](binding: T, manifest: PilotScopeManifest) -> bool:
    """Module-owned, exact-type validity of a :class:`CanonicalSourceUnitBinding`
    (independent-enumeration-validity). Structurally ``False`` — a subclass override of
    :meth:`CanonicalSourceUnitBinding.is_valid` cannot flip this, because the
    denominator computation calls THIS function on the exact-typed carrier, not the
    overridable method. FAIL CLOSED: the upstream ``substrate.source.SourceUnit`` /
    ``SourceBundleVersion`` lane has not landed, so there is nothing to recompute
    against and validity is ``False`` for every carrier today."""
    if type(binding) is not CanonicalSourceUnitBinding:
        return False
    if type(manifest) is not PilotScopeManifest:
        return False
    # Upstream not landed → nothing to recompute against. Fail closed.
    return False


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IndependentEnumerationCommitment:
    """Proof carrier (b) — commits the DECLARED population to a source-bound
    enumeration built independently of the rows (denominator-standing-contract).

    **FAIL-CLOSED.** Establishing that the declared universe was enumerated from
    the SOURCE (its own provenance/root), not derived from the rows, needs the
    FORBIDDEN upstream ``SourceBundleVersion`` enumeration. So :meth:`is_valid`
    returns ``False`` for EVERY instance today; a caller cannot forge independence
    with a builder name or a ``declaration_provenance`` string.

    ``committed_declared_universe_root`` — the ``MapRoot`` the enumeration commits
        the declared universe to. Stored for the future contract; no authority on
        its own.

    **FUTURE CONTRACT (enforce when the upstream lands).** Valid iff:

    * ``committed_declared_universe_root == manifest.declared_universe_root`` (the
      declared population equals the independently source-bound enumeration);
    * that enumeration root is signed/rooted by the ``SourceBundleVersion`` the
      manifest binds — established without reading the rows; and
    * the rows were assembled independently, so a same-side omission surfaces as a
      typed shortfall rather than silently reconciling.
    """

    committed_declared_universe_root: str

    def __post_init__(self) -> None:
        _exact_str(
            self.committed_declared_universe_root,
            "committed_declared_universe_root",
            max_len=_MAX_ID_LEN,
        )

    def is_valid(self, manifest: PilotScopeManifest) -> bool:
        """Whether this commitment is a VALID independent-enumeration proof.

        Decided by the MODULE-OWNED, exact-type
        :func:`_enumeration_commitment_is_valid`, NOT by this (overridable) method's
        body — a subclass override cannot flip a manifest's denominator standing
        (independent-enumeration-validity). Always ``False`` today: proving the declared universe is
        source-bound and independent of the rows needs the upstream
        ``SourceBundleVersion`` enumeration, which has not landed. Fail closed.
        """
        return _enumeration_commitment_is_valid(self, manifest)


def _enumeration_commitment_is_valid[T](
    commit: T, manifest: PilotScopeManifest
) -> bool:
    """Module-owned, exact-type validity of an
    :class:`IndependentEnumerationCommitment` (independent-enumeration-validity). Structurally
    ``False`` — a subclass override of ``is_valid`` cannot flip it. FAIL CLOSED:
    the upstream ``SourceBundleVersion`` enumeration has not landed."""
    if type(commit) is not IndependentEnumerationCommitment:
        return False
    if type(manifest) is not PilotScopeManifest:
        return False
    # Upstream not landed → nothing to recompute against. Fail closed.
    return False


# Denominator-result vocabulary (a single TOTAL validator verdict).
DENOMINATOR_VERDICTS: frozenset[str] = frozenset(
    {"reliance_denominator_eligible", "not_a_reliance_denominator"}
)


class _FinalMeta(type):
    """A BEST-EFFORT final-class metaclass (finality-defense) for the denominator
    carriers.

    Its ``__new__`` raises :class:`TypeError` on ANY attempt to create a class that
    derives from a class already built by this metaclass, so ``class Sub(Base)`` fails
    at class-creation. Because a derived class's metaclass must be a (non-strict)
    subclass of its bases' metaclasses, this ALSO makes the descriptor-``__set_name__``
    + plain-metaclass rescue route (finality-defense) fail with a *metaclass conflict*
    before any subclass object can be allocated — the ordinary and descriptor-capture
    routes are both closed.

    **This is best-effort defense-in-depth, NOT an absolute guarantee.** A hostile
    author running arbitrary same-interpreter class code can still subclass THIS
    metaclass, neuter its guard, and additionally catch the base ``__init_subclass__``
    ``TypeError`` to bind a rescued subclass. That residual is OUT of the data-adversary
    boundary and CANNOT flip any reliance decision: the load-bearing guarantee is that
    every LOAD-BEARING MODULE-OWNED reliance surface and manifest canonicalizer
    recomputes through the exact-type module functions
    (:func:`_compute_denominator_result`, :func:`_manifest_canonical_dict`,
    :func:`assert_reliance_denominator`, and the exact base implementations of
    ``to_canonical_dict`` / ``denominator_standing`` invoked unbound), all of which
    reject any non-exact instance — including a metaclass-rescued subclass instance
    (see those functions and ``__init_subclass__`` below). Honest residual: a rescued
    subclass's OWN overridden ``to_canonical_dict`` may DISPLAY eligible standing, but
    no module-owned reliance/canonical surface accepts it. Do not read this metaclass
    as final-finality.
    """

    def __new__(
        mcls,
        name: str,
        bases: tuple[type, ...],
        namespace: Mapping[str, JsonValue],
        **kwargs,
    ) -> type:
        for base in bases:
            if isinstance(base, _FinalMeta):
                raise TypeError(
                    f"{base.__name__} is final — subclassing is forbidden "
                    "(finality-defense, best-effort): a subclass could override a "
                    "serialized/standing surface to display forged eligible standing. "
                    "The load-bearing guarantee is the exact-type recompute at every "
                    "reliance surface, not this metaclass."
                )
        return super().__new__(mcls, name, bases, dict(namespace), **kwargs)


class _EligibleDenominatorMint:
    """Private construction token for the module-owned eligible result."""


_ELIGIBLE_DENOMINATOR_MINT = _EligibleDenominatorMint()


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class DenominatorResult(metaclass=_FinalMeta):
    """The SINGLE TOTAL denominator standing of a manifest (denominator-standing-contract).

    **This is a NON-AUTHORITATIVE value record (eligible-denominator-mint).** A
    ``DenominatorResult`` instance's stored ``verdict`` is trusted by NO manifest /
    reliance surface: every relied-on manifest surface (``denominator_standing``,
    ``is_draft``, transport, ``manifest_id``, and :func:`assert_reliance_denominator`)
    RE-ENTERS the exact-typed module validator :func:`_compute_denominator_result`
    from the manifest — it never consumes a caller-supplied or caller-mutated result
    object as proof. :meth:`to_canonical_dict` DOES serialize the stored fields
    directly, so a standalone result's own display CAN show ``eligible``; but no
    MANIFEST / RELIANCE consumer accepts a standalone result (manifest standing always
    recomputes). Consequently a forged eligible result obtained by
    ``object.__setattr__`` / ``object.__new__`` on a standalone instance is an INERT
    display residual: it cannot flip any manifest's standing or the
    reliance-denominator gate.

    Defense in depth (NOT the authority boundary): ordinary subclass definition is
    rejected — a best-effort :class:`_FinalMeta` metaclass raises at class-creation
    (which also defeats the descriptor-``__set_name__`` + plain-metaclass rescue via a
    metaclass conflict), and ``__init_subclass__`` raises as a second layer. This is
    NOT an absolute guarantee: a hostile author running same-interpreter class code
    could still subclass-and-neuter the metaclass and catch ``__init_subclass__`` to
    bind a rescued subclass. That is inert to reliance because this record is
    NON-AUTHORITATIVE — no reliance surface trusts a stored ``verdict`` (all recompute
    from the manifest via the exact-type module functions). And an eligible verdict
    can NEVER be built through the public constructor — the sole producer is the
    module-owned
    :func:`_eligible_denominator_result`, called only by
    :func:`_compute_denominator_result`. ``verdict`` is
    ``reliance_denominator_eligible`` ONLY when every proof holds; otherwise
    ``not_a_reliance_denominator`` with a typed, non-empty ``reasons`` tuple. Because
    the proof carriers are unsatisfiable today, the verdict is
    ``not_a_reliance_denominator`` for EVERY manifest.
    """

    verdict: str
    reasons: tuple[str, ...]

    def __init_subclass__(cls, **kwargs) -> None:
        # eligible-denominator-mint: reject ordinary subclass definition as defense in
        # depth (a subclass could override __post_init__, is_eligible, or
        # to_canonical_dict to DISPLAY a forged eligible result). This raises alongside
        # the best-effort _FinalMeta metaclass guard. Neither is an absolute finality
        # claim: hostile same-interpreter class code that subclasses-and-neuters the
        # metaclass AND catches this TypeError could still bind a rescued subclass —
        # but such a rescued result is inert, because this record is NON-AUTHORITATIVE
        # and no reliance surface trusts a stored verdict (all recompute from the
        # manifest via the exact-type module functions).
        raise TypeError(
            "DenominatorResult is final — subclassing is forbidden (eligible-denominator-mint): "
            "a subclass could override a surface to display forged eligible standing."
        )

    def __init__(
        self,
        *,
        verdict: str = "",
        reasons: tuple[str, ...] = (),
        _eligible_mint: _EligibleDenominatorMint | None = None,
    ) -> None:
        if _eligible_mint is _ELIGIBLE_DENOMINATOR_MINT:
            object.__setattr__(self, "verdict", "reliance_denominator_eligible")
            object.__setattr__(self, "reasons", ())
            return
        _exact_str(verdict, "DenominatorResult.verdict", max_len=64)
        if verdict not in DENOMINATOR_VERDICTS:
            raise SourceInstructionScopeError(
                f"DenominatorResult.verdict must be one of {sorted(DENOMINATOR_VERDICTS)!r}, "
                f"got {verdict!r}"
            )
        normalized_reasons = _exact_str_tuple(
            reasons, "reasons", max_len=_MAX_DETAIL_LEN, max_items=64
        )
        if verdict == "reliance_denominator_eligible":
            # eligible-denominator-mint: the PUBLIC constructor can NEVER mint an eligible result.
            # The sole producer is the module-owned _eligible_denominator_result(),
            # which builds via a private mint token (bypassing this path). There is no
            # public token to supply, so an eligible result cannot be constructed
            # from any public call — and even if one were forged post-hoc via
            # object.__setattr__/object.__new__, it is non-authoritative (see class
            # docstring): no reliance surface trusts a standalone result's verdict.
            raise SourceInstructionScopeError(
                "an eligible DenominatorResult may be produced ONLY by the module "
                "validator (_compute_denominator_result); it can never be constructed "
                "from a public call (eligible-denominator-mint)"
            )
        if not normalized_reasons:
            raise SourceInstructionScopeError(
                "a not_a_reliance_denominator DenominatorResult must carry >=1 typed reason"
            )
        object.__setattr__(self, "verdict", verdict)
        object.__setattr__(self, "reasons", normalized_reasons)

    @property
    def is_eligible(self) -> bool:
        return self.verdict == "reliance_denominator_eligible"

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"verdict": self.verdict, "reasons": list(self.reasons)}


def _eligible_denominator_result() -> DenominatorResult:
    """The SOLE producer of an eligible :class:`DenominatorResult` (eligible-denominator-mint).

    Builds via a module-private mint token so it does NOT route through the public
    constructor (which bans an eligible verdict). There is no stored token / public
    field to expose or reuse. Called ONLY by :func:`_compute_denominator_result`
    after every module-owned proof has held; module CODE calling it is out of the
    adversarial-DATA boundary, and the result it returns is in any case
    non-authoritative (no reliance surface trusts a standalone result — all
    recompute from the manifest)."""
    return DenominatorResult(_eligible_mint=_ELIGIBLE_DENOMINATOR_MINT)


def _snapshot_universe[T](universe: T) -> ScopeUniverse:
    """Return a freshly-reconstructed EXACT :class:`ScopeUniverse` from once-read
    primitives (source-universe-snapshot), so a caller who later
    ``object.__setattr__``-mutates the universe it passed (e.g. flipping
    ``closed_world_claim``) cannot change a frozen manifest's id or roots."""
    if type(universe) is not ScopeUniverse:
        raise SourceInstructionScopeError(
            f"universe must be an exact ScopeUniverse, got {type(universe).__name__}"
        )
    return ScopeUniverse(
        universe_kind=universe.universe_kind,
        enumeration_source_refs=universe.enumeration_source_refs,
        enumeration_policy_id=universe.enumeration_policy_id,
        closed_world_claim=universe.closed_world_claim,
    )


# --------------------------------------------------------------------------- #
# PilotScopeManifest — the omission-honest scope object.                       #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PilotScopeManifest(metaclass=_FinalMeta):
    """``lawvm.pilot_scope_manifest.v0`` — an omission-honest scope manifest.

    Uses the substrate omission-honest map pattern: a declared-universe
    map, a row map, a shortfall check (declared − rows), a surplus check
    (rows − declared), and a MapRoot commitment over each map. Absence of a row is
    a TYPED shortfall (owned), never silently "complete".

    **Denominator standing is a SINGLE TOTAL validator result, fail-closed
    (denominator-standing-contract).** :attr:`denominator_result` is the one
    :class:`DenominatorResult`; :attr:`denominator_standing`, :attr:`is_draft`, and
    the serialized transport ALL derive from it. It is eligible ONLY when the
    reconciliation is ``RECONCILED``, the population is non-empty, and BOTH proof
    carriers (:class:`CanonicalSourceUnitBinding`,
    :class:`IndependentEnumerationCommitment`) are present and ``is_valid``. Those
    carriers are UNSATISFIABLE until the forbidden upstream ``SourceUnit`` /
    ``SourceBundleVersion`` lands, so NO manifest is a reliance denominator today.
    ``declaration_provenance`` is DESCRIPTIVE metadata only — a builder name never
    grants standing (denominator-standing-contract). :func:`assert_reliance_denominator` is the gate
    reliance-denominator and coverage checks must call; today it rejects
    everything.

    On construction the ``universe`` (source-universe-snapshot), ``declared_universe``, ``rows``
    and any proof carriers are exact-type-checked and deep-snapshotted into
    freshly-reconstructed carriers (hostile-input-snapshot), so a caller's later mutation cannot
    change the roots, counts, verdict, or standing.
    """

    manifest_scope_id: str
    jurisdiction: str
    universe: ScopeUniverse
    declared_universe: tuple[DeclaredOccurrence, ...]
    rows: tuple[SourceInstructionOccurrence, ...]
    declaration_provenance: str
    source_identity_proof: CanonicalSourceUnitBinding | None = None
    independent_enumeration_proof: IndependentEnumerationCommitment | None = None

    def __init_subclass__(cls, **kwargs) -> None:
        # manifest-canonicalization: reject ORDINARY subclass definition. A subclass
        # overriding __post_init__ (without super) skips the exact-type guard, and
        # object.__new__ bypasses __init__ entirely, after which an overridden
        # denominator_standing / is_draft / to_canonical_dict / manifest_id could
        # DISPLAY forged eligible standing. This raises alongside the best-effort
        # _FinalMeta metaclass guard (which additionally defeats the descriptor-
        # __set_name__ + plain-metaclass rescue of finality-defense via a metaclass
        # conflict). NEITHER is an absolute finality claim: hostile same-interpreter
        # class code that subclasses-and-neuters _FinalMeta AND catches this TypeError
        # can still bind a rescued subclass. That is OUT of the data-adversary boundary
        # and CANNOT flip a reliance decision — the load-bearing guarantee is that
        # every LOAD-BEARING MODULE-OWNED reliance surface and manifest canonicalizer
        # recomputes through the exact-type module functions
        # (_compute_denominator_result / _manifest_canonical_dict), the exact base
        # implementations invoked unbound, and assert_reliance_denominator, which reject
        # ANY non-exact instance (including a metaclass-rescued subclass instance).
        # Honest residual: a rescued subclass's OWN overridden to_canonical_dict may
        # DISPLAY eligible, but no module-owned reliance/canonical surface accepts it.
        raise TypeError(
"PilotScopeManifest is final — subclassing is forbidden (manifest-canonicalization): "
            "a subclass could override a serialized surface to display forged eligible "
            "denominator standing. Construct PilotScopeManifest directly."
        )

    def __post_init__(self) -> None:
        # manifest-canonicalization: exact-type guard kept as defense-in-depth alongside the
        # best-effort __init_subclass__ ordinary-subclass-definition ban above (NOT
        # absolute: hostile same-interpreter class code that subclasses-and-neuters
        # _FinalMeta AND catches that TypeError can still bind a rescued subclass —
        # out of the data-adversary boundary). The load-bearing guarantee is that
        # Move 2 routes every module-owned reliance/serialized surface through a
        # module-owned computation that exact-types the manifest — belt and suspenders.)
        if type(self) is not PilotScopeManifest:
            raise TypeError(
"PilotScopeManifest is final — subclassing is forbidden (manifest-canonicalization): "
                "a subclass could override a serialized surface to forge eligible "
                "denominator standing. Construct PilotScopeManifest directly."
            )
        _exact_str(self.manifest_scope_id, "manifest_scope_id", max_len=_MAX_ID_LEN)
        _exact_str(self.jurisdiction, "jurisdiction", max_len=64)
        # source-universe-snapshot: reconstruct the universe from once-read primitives so a
        # post-build object.__setattr__ on the caller's universe cannot change us.
        object.__setattr__(self, "universe", _snapshot_universe(self.universe))
        _exact_str(self.declaration_provenance, "declaration_provenance", max_len=64)
        if self.declaration_provenance not in DECLARATION_PROVENANCES:
            raise SourceInstructionScopeError(
                f"declaration_provenance must be one of {sorted(DECLARATION_PROVENANCES)!r}, "
                f"got {self.declaration_provenance!r}"
            )
        # Proof carriers: exact-type + snapshot if present (else stay absent).
        if self.source_identity_proof is not None:
            if type(self.source_identity_proof) is not CanonicalSourceUnitBinding:
                raise SourceInstructionScopeError(
                    "source_identity_proof must be an exact CanonicalSourceUnitBinding, got "
                    f"{type(self.source_identity_proof).__name__}"
                )
            object.__setattr__(
                self,
                "source_identity_proof",
                CanonicalSourceUnitBinding(
                    bound_source_unit_id=self.source_identity_proof.bound_source_unit_id
                ),
            )
        if self.independent_enumeration_proof is not None:
            if type(self.independent_enumeration_proof) is not IndependentEnumerationCommitment:
                raise SourceInstructionScopeError(
                    "independent_enumeration_proof must be an exact "
                    "IndependentEnumerationCommitment, got "
                    f"{type(self.independent_enumeration_proof).__name__}"
                )
            object.__setattr__(
                self,
                "independent_enumeration_proof",
                IndependentEnumerationCommitment(
                    committed_declared_universe_root=(
                        self.independent_enumeration_proof.committed_declared_universe_root
                    )
                ),
            )
        if type(self.declared_universe) is not tuple:
            raise SourceInstructionScopeError("declared_universe must be a tuple")
        if type(self.rows) is not tuple:
            raise SourceInstructionScopeError("rows must be a tuple")
        if len(self.declared_universe) > _MAX_POPULATION:
            raise SourceInstructionScopeError(
                f"declared_universe exceeds max cardinality {_MAX_POPULATION}"
            )
        if len(self.rows) > _MAX_POPULATION:
            raise SourceInstructionScopeError(f"rows exceeds max cardinality {_MAX_POPULATION}")
        object.__setattr__(
            self, "declared_universe", tuple(_snapshot_declared(d) for d in self.declared_universe)
        )
        object.__setattr__(self, "rows", tuple(_snapshot_row(r) for r in self.rows))
        declared_ids = [d.occurrence_id for d in self.declared_universe]
        if len(set(declared_ids)) != len(declared_ids):
            raise SourceInstructionScopeError(
                "declared_universe has duplicate occurrence_ids; each declared "
                "occurrence must appear once"
            )
        row_ids = [r.occurrence_id for r in self.rows]
        if len(set(row_ids)) != len(row_ids):
            raise SourceInstructionScopeError(
                "rows has duplicate occurrence_ids; each occurrence row must "
                "appear once"
            )

    # -- the SINGLE TOTAL denominator result (fail-closed) -------------------- #

    def denominator_result(self) -> DenominatorResult:
        """A THIN wrapper over the module-owned :func:`_compute_denominator_result`
        (the single source of truth). Public because the CLI / FI builders read it,
        but it is NOT the surface any other public/serialized method dispatches
        through — those call the module function directly, so a subclass override of
        THIS method cannot leak into ``denominator_standing`` / ``is_draft`` /
        ``to_canonical_dict`` / ``manifest_id`` (module-owned-denominator-computation). Ordinary subclass
        construction is additionally rejected at class-creation (best-effort
        ``_FinalMeta`` + ``__init_subclass__``) and by the ``__post_init__`` exact-type
        guard; the load-bearing guarantee remains the exact-type recompute in the
        module functions.

        Eligible ONLY when the reconciliation is ``RECONCILED``, the population is
        non-empty, a valid :class:`CanonicalSourceUnitBinding` and a valid
        :class:`IndependentEnumerationCommitment` are BOTH present, and the
        closed-world requirement holds — all unsatisfiable today, so the verdict is
        ``not_a_reliance_denominator`` for EVERY manifest.
        """
        return _compute_denominator_result(self)

    @property
    def denominator_standing(self) -> str:
        """``"reliance_denominator_eligible"`` iff the module-owned
        :func:`_compute_denominator_result` is eligible; else
        ``"non_denominator_draft"``. This INHERITED surface derives from the MODULE
        function (not from an overridable method it dispatches through) (module-owned-denominator-computation),
        so it reads the exact-typed module verdict. It is a DISPLAY surface, not the
        reliance boundary: reliance is decided by :func:`assert_reliance_denominator`
        and the module canonicalizer, which recompute via exact-type functions — so a
        metaclass-rescued subclass overriding this property could DISPLAY a forged
        value but cannot flip any reliance decision. Today: always
        ``"non_denominator_draft"``."""
        return (
            "reliance_denominator_eligible"
            if _compute_denominator_result(self).is_eligible
            else "non_denominator_draft"
        )

    @property
    def is_draft(self) -> bool:
        """DERIVED from the module-owned :func:`_compute_denominator_result` (never
        caller-set, never an overridable method): a manifest is a draft unless that
        result is eligible. Today: always ``True``. No consumer may treat
        ``is_draft=False`` as a reliance grant — use
        :func:`assert_reliance_denominator`."""
        return not _compute_denominator_result(self).is_eligible

    # -- keystone MapRoots ---------------------------------------------------- #

    @property
    def declared_universe_root(self) -> str:
        return map_root(
            _DOMAIN_DECLARED_MAP,
            {d.occurrence_id: d.declared_id for d in self.declared_universe},
        )

    @property
    def row_map_root(self) -> str:
        return map_root(
            _DOMAIN_ROW_MAP,
            {r.occurrence_id: r.row_id for r in self.rows},
        )

    # -- omission-honest reconciliation --------------------------------------- #

    def reconcile(self) -> ScopeReconciliation:
        """Reconcile the declared universe against the row map.

        SHORTFALL = a declared occurrence with no row. SURPLUS = a row not in the
        declared universe. RECONCILED iff the declared occurrence-id set exactly
        equals the row occurrence-id set — and even then only "reconciled relative
        to declared universe U", NEVER corpus coverage, and NEVER a reliance
        denominator unless :func:`assert_reliance_denominator` also passes.
        """
        declared_by_id = {d.occurrence_id: d for d in self.declared_universe}
        rows_by_id = {r.occurrence_id: r for r in self.rows}
        declared_ids = set(declared_by_id)
        row_ids = set(rows_by_id)

        shortfalls = tuple(
            ScopeDiscrepancy(
                kind="shortfall",
                occurrence_id=oid,
                detail=_truncate(
                    f"declared occurrence {oid} (source_unit_id="
                    f"{declared_by_id[oid].unit.source_unit_id!r}, locator="
                    f"{declared_by_id[oid].unit.locator.render()!r}) has NO row — a "
                    f"typed shortfall (owned, never a silent omission)",
                    _MAX_DETAIL_LEN,
                ),
            )
            for oid in sorted(declared_ids - row_ids)
        )
        surpluses = tuple(
            ScopeDiscrepancy(
                kind="surplus",
                occurrence_id=oid,
                detail=_truncate(
                    f"row occurrence {oid} (source_unit_id="
                    f"{rows_by_id[oid].unit.source_unit_id!r}, locator="
                    f"{rows_by_id[oid].unit.locator.render()!r}) is NOT in the "
                    f"declared universe — a typed surplus (owned)",
                    _MAX_DETAIL_LEN,
                ),
            )
            for oid in sorted(row_ids - declared_ids)
        )

        if not shortfalls and not surpluses:
            verdict = "RECONCILED"
        elif shortfalls and surpluses:
            verdict = "DIVERGENT"
        elif shortfalls:
            verdict = "SHORTFALL"
        else:
            verdict = "SURPLUS"

        return ScopeReconciliation(
            verdict=verdict,
            shortfalls=shortfalls,
            surpluses=surpluses,
            declared_count=len(declared_ids),
            row_count=len(row_ids),
        )

    # -- axis tally (scoped accounting only) ---------------------------------- #

    def axis_tally(self) -> dict[str, dict[str, int]]:
        """Per-axis value counts across rows — SCOPED ACCOUNTING ONLY (never
        coverage / "% correct")."""
        axes = [
            "enumeration_status",
            "source_availability_status",
            "extraction_status",
            "candidate_population_status",
            "dossier_status",
            "verification_status",
            "grant_status",
            "execution_status",
            "publication_status",
            "current_reliance_status",
        ]
        tally: dict[str, dict[str, int]] = {a: {} for a in axes}
        for row in self.rows:
            d = row.instruction_status.to_canonical_dict()
            for a in axes:
                value = str(d[a])
                axis_counts = tally[a]
                if value in axis_counts:
                    axis_counts[value] += 1
                else:
                    axis_counts[value] = 1
        return tally

    # -- canonical body + id -------------------------------------------------- #

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # manifest-canonicalization (move 2): the SERIALIZED body is built by the MODULE-owned
        # exact-typed :func:`_manifest_canonical_dict`, so the RELIANCE serialization
        # never dispatches through an overridable instance method. (Ordinary
        # subclassing is additionally rejected at class-creation — best-effort — as
        # defense in depth; the load-bearing guarantee is the exact-type recompute in
        # the module function, which rejects any non-exact instance.)
        return _manifest_canonical_dict(self)

    @property
    def manifest_id(self) -> str:
        # manifest-canonicalization: hash the MODULE-owned exact-typed canonical body — NOT
        # ``self.to_canonical_dict()`` — so no overridden transport can be hashed as
        # a forged id.
        return leaf_hash(_DOMAIN_MANIFEST, _manifest_canonical_dict(self))


# --------------------------------------------------------------------------- #
# The SINGLE TOTAL denominator computation — module-owned, non-overridable.     #
# --------------------------------------------------------------------------- #


def _compute_denominator_result(manifest: PilotScopeManifest) -> DenominatorResult:
    """The MODULE-OWNED, non-overridable denominator computation (module-owned-denominator-computation).

    Every INHERITED / base-defined manifest surface (``denominator_standing``,
    ``is_draft``, ``to_canonical_dict``, ``manifest_id``, and the thin
    :meth:`PilotScopeManifest.denominator_result` wrapper) derives from THIS
    function — never from an overridable instance method — so a manifest subclass
    cannot forge eligible standing on an INHERITED serialized surface. (A rescued
    subclass's OWN overridden virtual surface remains a display-only object no
    reliance consumer trusts.) The manifest is exact-typed here
    (belt-and-suspenders with the ``__post_init__`` subclass
    ban): a subclass instance obtained by ANY path yields no eligible result, it
    raises. Proof validity is decided by the module-owned :func:`_binding_is_valid`
    / :func:`_enumeration_commitment_is_valid` (exact-typed), never the carriers'
    overridable ``is_valid`` method. An eligible result is minted only through the
    module-owned :func:`_eligible_denominator_result` (no public token / field), so
    this function is the sole producer of eligible standing (eligible-denominator-mint).

    Eligible ONLY when the reconciliation is ``RECONCILED``, the population is
    non-empty, BOTH proof carriers are present and structurally valid, and the
    closed-world requirement holds. All unsatisfiable today (fail closed), so the
    verdict is ``not_a_reliance_denominator`` for EVERY manifest — regardless of
    any caller label, builder name, subclass, or ``object.__setattr__``.
    """
    if type(manifest) is not PilotScopeManifest:
        raise SourceInstructionScopeError(
            "denominator computation requires an exact PilotScopeManifest "
            "(subclasses rejected — a subclass could override a serialized surface "
            f"to forge eligible standing, module-owned-denominator-computation), got {type(manifest).__name__}"
        )
    reasons: list[str] = []
    recon = manifest.reconcile()
    if recon.verdict != "RECONCILED":
        reasons.append(f"not_reconciled:{recon.verdict}")
    if not manifest.declared_universe:
        reasons.append("empty_population")
    proof = manifest.source_identity_proof
    if proof is None:
        reasons.append("canonical_source_unit_binding_absent")
    elif not _binding_is_valid(proof, manifest):
        # Unsatisfiable today (fail closed): the upstream SourceUnit lane must land
        # + an identity crosswalk/freeze be ratified first.
        reasons.append("canonical_source_unit_binding_unproven")
    commit = manifest.independent_enumeration_proof
    if commit is None:
        reasons.append("independent_enumeration_commitment_absent")
    elif not _enumeration_commitment_is_valid(commit, manifest):
        reasons.append("independent_enumeration_commitment_unproven")
    if manifest.universe.universe_kind in {"static_manifest", "official_signed_enumeration"} and (
        not manifest.universe.closed_world_claim
    ):
        # A closed-world source that does not assert closed-world cannot back a
        # complete denominator. (Never a reason to ADMIT — only to reject.)
        reasons.append("closed_world_not_asserted_for_closed_world_source")
    if reasons:
        return DenominatorResult(verdict="not_a_reliance_denominator", reasons=tuple(reasons))
    # eligible-denominator-mint: the SOLE eligible producer — no public token, no stored field.
    return _eligible_denominator_result()


def _manifest_canonical_dict(manifest: PilotScopeManifest) -> dict[str, JsonValue]:
    """The MODULE-OWNED, exact-typed canonical serialization of a manifest
    (manifest-canonicalization). Both the exact base :meth:`PilotScopeManifest.to_canonical_dict`
    and :attr:`PilotScopeManifest.manifest_id` route through THIS function rather than
    an overridable instance method, so no subclass override can affect THIS module
    canonicalizer, ``_compute_denominator_result``, the exact base implementation
    invoked unbound, or the reliance gate — i.e. no subclass override can publish forged
    eligible standing or be hashed as a forged id on any INHERITED/base-defined surface.
    (A rescued subclass's OWN overridden ``to_canonical_dict`` is a display-only object
    no reliance consumer trusts.) The manifest is exact-typed here
    (belt-and-suspenders with the class-creation subclass ban): any non-exact
    instance obtained by any path raises. The denominator standing derives from the
    single module-owned :func:`_compute_denominator_result`."""
    if type(manifest) is not PilotScopeManifest:
        raise SourceInstructionScopeError(
            "manifest serialization requires an exact PilotScopeManifest "
            "(subclasses rejected — a subclass could override a serialized surface "
            f"to forge eligible standing, manifest-canonicalization), got {type(manifest).__name__}"
        )
    recon = manifest.reconcile()
    # denominator-standing-contract: the SERIALIZED surface derives from the SAME single
    # module-owned total result as denominator_standing / is_draft.
    result = _compute_denominator_result(manifest)
    return {
        "schema": _SCHEMA_MANIFEST,
        "manifest_scope_id": manifest.manifest_scope_id,
        "jurisdiction": manifest.jurisdiction,
        # DESCRIPTIVE only — not load-bearing for standing (denominator-standing-contract).
        "declaration_provenance": manifest.declaration_provenance,
        "denominator_result": result.to_canonical_dict(),
        "denominator_standing": (
            "reliance_denominator_eligible"
            if result.is_eligible
            else "non_denominator_draft"
        ),
        "is_draft": not result.is_eligible,
        "universe": manifest.universe.to_canonical_dict(),
        "roots": {
            "declared_universe_root": manifest.declared_universe_root,
            "row_map_root": manifest.row_map_root,
        },
        "reconciliation": recon.to_canonical_dict(),
        # Scoped accounting only — NEVER coverage / "% of law".
        "counts": {
            "declared": recon.declared_count,
            "rows": recon.row_count,
            "shortfalls": len(recon.shortfalls),
            "surpluses": len(recon.surpluses),
        },
    }


# --------------------------------------------------------------------------- #
# Denominator / reliance guard — reliance and coverage MUST call.             #
# --------------------------------------------------------------------------- #


def assert_reliance_denominator(manifest: PilotScopeManifest) -> PilotScopeManifest:
    """Guard the reliance / coverage-arithmetic boundary (denominator-standing-contract).

    A THIN wrapper over the single total :meth:`PilotScopeManifest.denominator_result`:
    it re-derives the result from the manifest's validator-owned snapshot (never a
    caller-supplied result) and RAISES :class:`SourceInstructionScopeError` unless
    that result is eligible. Because the proof carriers are unsatisfiable until the
    upstream ``SourceUnit`` / ``SourceBundleVersion`` lands, this rejects EVERY
    manifest today, regardless of ``source_identity_basis``,
    ``declaration_provenance``, builder name, or ``object.__setattr__``.

    Reliance and any coverage arithmetic MUST call this before binding an
    ``occurrence_id`` from this manifest.
    """
    if type(manifest) is not PilotScopeManifest:
        raise SourceInstructionScopeError(
            f"assert_reliance_denominator requires an exact PilotScopeManifest, got "
            f"{type(manifest).__name__}"
        )
    # Re-derive from the module-owned computation (never a caller-supplied result,
    # never an overridable method — module-owned-denominator-computation).
    result = _compute_denominator_result(manifest)
    if not result.is_eligible:
        raise SourceInstructionScopeError(
            "manifest is not a reliance denominator (denominator-standing-contract); typed reasons: "
            f"{list(result.reasons)!r}. Denominator standing requires a RECONCILED "
            "manifest with a valid CanonicalSourceUnitBinding AND a valid "
            "IndependentEnumerationCommitment — both unsatisfiable until the upstream "
            "SourceUnit/SourceBundleVersion identity lands (see "
            "the source-identity dependency record)."
        )
    return manifest


# --------------------------------------------------------------------------- #
# Convenience builders.                                                        #
# --------------------------------------------------------------------------- #


def build_self_declared_draft_manifest(
    *,
    manifest_scope_id: str,
    jurisdiction: str,
    universe: ScopeUniverse,
    occurrences: tuple[SourceInstructionOccurrence, ...],
    declaration_ref: str,
    extra_declared: tuple[DeclaredOccurrence, ...] = (),
    extra_rows: tuple[SourceInstructionOccurrence, ...] = (),
) -> PilotScopeManifest:
    """A SELF-DECLARED DRAFT convenience — the declared universe is derived from
    ``occurrences`` (each enumerated occurrence declares itself under
    ``declaration_ref``), with optional ``extra_declared`` (a declared unit with no
    row → a shortfall) and ``extra_rows`` (a row not declared → a surplus) to
    exercise the omission-honest checks.

    **This path carries NO reliance-denominator standing** (independent-source-enumeration):
    ``declaration_provenance="self_declared_draft"``, so
    :func:`assert_reliance_denominator` rejects it and a same-side omission (an
    occurrence missing from BOTH sides, including ``occurrences=()``) can never
    read as a safe denominator. For a denominator-grade manifest use
    :func:`build_independent_scope_manifest` with an INDEPENDENTLY source-bound
    declared enumeration and the proof carriers.
    """
    # Bound the caller populations BEFORE materializing/iterating (residual: an
    # arbitrary/possibly-infinite iterable is rejected before conversion).
    _require_bounded_tuple(occurrences, "occurrences", max_items=_MAX_POPULATION)
    _require_bounded_tuple(extra_declared, "extra_declared", max_items=_MAX_POPULATION)
    _require_bounded_tuple(extra_rows, "extra_rows", max_items=_MAX_POPULATION)
    # bounded-reconciliation-population: bound the AGGREGATE (pre-materialization) population — each
    # input is individually bounded above, but the declared universe is
    # ``occurrences + extra_declared`` and the rows are ``occurrences + extra_rows``,
    # so the concatenation could reach 2×_MAX_POPULATION. Reject BEFORE the
    # per-member deep construction below.
    if len(occurrences) + len(extra_declared) > _MAX_POPULATION:
        raise SourceInstructionScopeError(
            f"declared population (occurrences + extra_declared = "
            f"{len(occurrences) + len(extra_declared)}) exceeds max cardinality "
            f"{_MAX_POPULATION} — bounded before per-member construction (bounded-reconciliation-population)"
        )
    if len(occurrences) + len(extra_rows) > _MAX_POPULATION:
        raise SourceInstructionScopeError(
            f"row population (occurrences + extra_rows = "
            f"{len(occurrences) + len(extra_rows)}) exceeds max cardinality "
            f"{_MAX_POPULATION} — bounded before per-member construction (bounded-reconciliation-population)"
        )
    declared = tuple(
        DeclaredOccurrence(unit=o.unit, declaration_ref=declaration_ref)
        for o in occurrences
    ) + tuple(extra_declared)
    rows = tuple(occurrences) + tuple(extra_rows)
    return PilotScopeManifest(
        manifest_scope_id=manifest_scope_id,
        jurisdiction=jurisdiction,
        universe=universe,
        declared_universe=declared,
        rows=rows,
        declaration_provenance="self_declared_draft",
    )


def build_independent_scope_manifest(
    *,
    manifest_scope_id: str,
    jurisdiction: str,
    universe: ScopeUniverse,
    declared_universe: tuple[DeclaredOccurrence, ...],
    rows: tuple[SourceInstructionOccurrence, ...],
    source_identity_proof: CanonicalSourceUnitBinding | None = None,
    independent_enumeration_proof: IndependentEnumerationCommitment | None = None,
) -> PilotScopeManifest:
    """Assemble a manifest whose ``declared_universe`` is supplied INDEPENDENTLY of
    the ``rows`` (independent-source-enumeration), each with its own source-bound provenance.

    This path may attach the two proof carriers, but denominator standing is NOT
    granted by the builder name (denominator-standing-contract) — it derives from the single total
    :meth:`PilotScopeManifest.denominator_result`, which additionally requires both
    proofs to be ``is_valid`` and the reconciliation to be ``RECONCILED``. Both
    proofs are unsatisfiable until the upstream ``SourceUnit`` /
    ``SourceBundleVersion`` lands, so a manifest built here is STILL not a reliance
    denominator today. Rows are built independently of the declared enumeration, so
    a same-side omission surfaces as a typed shortfall rather than silently
    reconciling.
    """
    _require_bounded_tuple(declared_universe, "declared_universe", max_items=_MAX_POPULATION)
    _require_bounded_tuple(rows, "rows", max_items=_MAX_POPULATION)
    return PilotScopeManifest(
        manifest_scope_id=manifest_scope_id,
        jurisdiction=jurisdiction,
        universe=universe,
        declared_universe=tuple(declared_universe),
        rows=tuple(rows),
        declaration_provenance="independent_source_enumeration",
        source_identity_proof=source_identity_proof,
        independent_enumeration_proof=independent_enumeration_proof,
    )
