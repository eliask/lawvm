"""``lawvm.source_instruction_scope.v0`` — SOURCE-owned instruction-occurrence
identity + an omission-honest pilot scope manifest (Pro §6, adjudication
``sol_adjudication_2026-07-17.pro.md``).

**REVERSIBLE / EVIDENCE-ONLY / OFF THE AUTHORITY WAIST.** This module mints no
replay authority, freezes no wire schema, admits nothing, and emits no outward
certificate. It establishes the *denominator* that every later proof binds:

1. a stable **occurrence identity** derived from SOURCE identity ONLY, and
2. an omission-honest **scope manifest** over those occurrences.

Why it must land before the D2 witness (Pro §6 "Move the pilot scope manifest
before D2"): the human account and every later proof (D2 label account → C3
candidate → dossier → verification → grant → execution → publication) should
bind a stable, source-owned occurrence id *from the beginning*. If the id were
minted from parser output, re-running the parser (or picking a different
candidate) would silently renumber the population every later artifact points at.

The occurrence id therefore derives from, and ONLY from:

    source_unit_id
    source locator/span or structured-row key
    instruction-unit kind

It MUST NOT depend on: the parser-selected action; the eventual candidate; a
construction-family guess that may change; or an ordinal in parser output.

**Generality.** The same :class:`SourceInstructionUnit` shape is the denominator
for a text span, an effects-table row, a metadata event, a gazette table cell,
or a structured-XML instruction node — it is *not* "a parsed operation". A
jurisdiction that publishes structured effects tables (UK), gazette rows (EE),
or XML instruction nodes (EU) enumerates the same unit kind; only the
:data:`SOURCE_INSTRUCTION_UNIT_KINDS` value differs.

**Relativity (the load-bearing honesty, mirroring**
``lawvm.substrate.corpus_totality``\\ **).** The manifest is NEVER "this is all
of the law" or "% of law". It is "these are the source-instruction occurrences
matching declared universe U, per declared enumeration source E, under declared
policy P, with every shortfall and surplus typed and owned." Counts are *scoped
accounting only*. Absence of a row is a TYPED shortfall (owned), never silently
"complete" and never silently "incomplete".

**Orthogonal status axes (Pro §6 "Do not use one giant lifecycle enum").** An
occurrence carries ten orthogonal status axes, not a single collapsed lifecycle
enum. A derived top-line state may be produced for *display*
(:meth:`SourceInstructionStatus.derived_top_line`) but the canonical account
preserves every axis — otherwise the "terminal vocabulary" becomes a
combinatorial enum that silently discards simultaneous facts.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, map_root


class SourceInstructionScopeError(ValueError):
    """A source-instruction-scope object violates a v0 schema invariant."""


# Schema / domain tags (design-name ``lawvm.source_instruction_scope.v0``).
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
# Closed vocabularies.                                                         #
# --------------------------------------------------------------------------- #

# The kind of source-instruction UNIT (Pro §6: the denominator is source-shaped,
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

# --- The ten orthogonal status axes (Pro §6). Each is CLOSED; the first value #
# is the conservative default (nothing done / nothing authorized / not          #
# reliable). ``verification``/``grant``/``execution``/``publication``/          #
# ``reliance`` default to their SAFE state per AGENTS.md §0 (no authority, no    #
# reliance, until an explicit later boundary flips them).                        #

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
# SourceInstructionUnit — the SOURCE-owned occurrence identity.               #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class SourceInstructionUnit:
    """``lawvm.source_instruction_unit.v0`` — the SOURCE-owned occurrence identity.

    The :attr:`occurrence_id` derives from source identity ONLY:

        ``source_unit_id`` + ``source_locator`` + ``instruction_unit_kind``

    and is INDEPENDENT of the parser-selected action, the eventual candidate, a
    construction-family guess, or an ordinal in parser output. Re-running the
    parser, choosing a different candidate, or reclassifying the construction
    family leaves :attr:`occurrence_id` unchanged — so every later artifact that
    binds this id keeps pointing at the same source location.

    ``source_unit_id`` — the id of the containing SOURCE unit (a document /
        source-bundle-owned identity, e.g. an authorized amending-act source
        unit), NOT a parser artifact id.
    ``source_locator`` — the structured locator/span or structured-row key of
        the instruction within that source unit (mirrors
        :class:`lawvm.core.source_document.anchors.SourceAnchor` locator
        discipline: a structural locator, non-empty; a byte-offset alone is too
        fragile). For a ``text_span`` a span selector; for an
        ``effects_table_row`` / ``gazette_table_cell`` a structured-row key; for
        a ``structured_xml_node`` an xpath/eId.
    ``instruction_unit_kind`` — a closed :data:`SOURCE_INSTRUCTION_UNIT_KINDS`
        value describing the shape of the source unit (never the action it is
        parsed into).
    """

    source_unit_id: str
    source_locator: str
    instruction_unit_kind: str

    def __post_init__(self) -> None:
        if not self.source_unit_id:
            raise SourceInstructionScopeError(
                "SourceInstructionUnit.source_unit_id must be non-empty (a "
                "source-owned unit id, never a parser artifact id)"
            )
        if not self.source_locator:
            raise SourceInstructionScopeError(
                "SourceInstructionUnit.source_locator must be non-empty; an "
                "occurrence that pins no source region has no stable identity"
            )
        if self.instruction_unit_kind not in SOURCE_INSTRUCTION_UNIT_KINDS:
            raise SourceInstructionScopeError(
                f"instruction_unit_kind must be one of "
                f"{sorted(SOURCE_INSTRUCTION_UNIT_KINDS)!r}, got "
                f"{self.instruction_unit_kind!r}"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # NOTE: exactly the three SOURCE-identity fields — no action, no
        # candidate, no family, no ordinal — so the id cannot drift with parser
        # output.
        return {
            "schema": _SCHEMA_UNIT,
            "source_unit_id": nfc(self.source_unit_id),
            "source_locator": nfc(self.source_locator),
            "instruction_unit_kind": self.instruction_unit_kind,
        }

    @property
    def occurrence_id(self) -> str:
        """The stable, source-owned occurrence identity (a ``sha256:`` leaf)."""
        return leaf_hash(_DOMAIN_UNIT, self.to_canonical_dict())


# --------------------------------------------------------------------------- #
# SourceInstructionStatus — the ten orthogonal axes (never one lifecycle enum). #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class SourceInstructionStatus:
    """``lawvm.source_instruction_status.v0`` — ten orthogonal per-occurrence axes.

    Each axis is an independent CLOSED-vocabulary fact. They are NOT collapsed
    into a single lifecycle enum (Pro §6): an occurrence can be simultaneously
    ``extracted`` + ``unverified`` + ``not_granted``, and a single enum would
    silently discard one of those facts. The conservative defaults encode "no
    work has advanced this axis yet" and — for verification / grant / execution /
    publication / reliance — the SAFE state per AGENTS.md §0 (no authority, no
    reliance, until an explicit later boundary flips them).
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
            if value not in vocab:
                raise SourceInstructionScopeError(
                    f"{name} must be one of {sorted(vocab)!r}, got {value!r}"
                )
        # Cross-axis honesty guard: reliance may not be claimed without
        # verification. This is a SAFETY floor (never an authority mint) — it can
        # only ever DOWNGRADE an over-claimed reliance value, never grant one.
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
        """A DISPLAY-ONLY furthest-honest stage label — NOT a canonical field.

        Returns the earliest axis that has not reached its most-advanced state,
        as a human-facing summary. This is a lossy projection for a UI; the
        canonical account (:meth:`to_canonical_dict`) preserves ALL ten axes.
        Never persist this string as the occurrence's state — that would rebuild
        the combinatorial-enum failure Pro §6 warns against.
        """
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


# --------------------------------------------------------------------------- #
# SourceInstructionOccurrence — a unit + its per-axis status (a manifest row). #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class SourceInstructionOccurrence:
    """``lawvm.source_instruction_occurrence.v0`` — a unit + its ten-axis status.

    A manifest ROW. :attr:`occurrence_id` is the unit's stable source-owned id
    (unchanged as the status advances); :attr:`row_id` folds in the current
    :attr:`instruction_status`, so a status change re-hashes the row but never
    the identity. (The field is namespaced ``instruction_status`` — never a bare
    ``status`` — per the naming-hygiene ratchet.)
    """

    unit: SourceInstructionUnit
    instruction_status: SourceInstructionStatus = field(
        default_factory=SourceInstructionStatus
    )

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

    def with_status(self, **axes: str) -> "SourceInstructionOccurrence":
        """Return a copy with the named status axes replaced (identity stable)."""
        return replace(
            self, instruction_status=replace(self.instruction_status, **axes)
        )


# --------------------------------------------------------------------------- #
# DeclaredOccurrence — one member of the DECLARED universe.                    #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class DeclaredOccurrence:
    """``lawvm.source_instruction_declared.v0`` — one declared-universe member.

    The DECLARED universe is "what the enumeration source E says should exist".
    Each member is a :class:`SourceInstructionUnit` plus a ``declaration_ref``
    (a provenance handle for WHERE the declaration comes from). Keying the
    declared MapRoot by :attr:`occurrence_id` and valuing it by this record's
    hash means changing the declaration provenance re-roots the declared
    universe — a declared unit cannot be silently swapped.
    """

    unit: SourceInstructionUnit
    declaration_ref: str

    def __post_init__(self) -> None:
        if not self.declaration_ref:
            raise SourceInstructionScopeError(
                "DeclaredOccurrence.declaration_ref must be non-empty (the "
                "enumeration-source provenance of the declaration)"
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


# --------------------------------------------------------------------------- #
# ScopeUniverse — what U/E/P are + the relativity claim.                       #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ScopeUniverse:
    """The ``universe`` block — what the declared universe IS + the relativity
    claim (mirrors :class:`lawvm.substrate.corpus_totality.CorpusTotalityUniverse`).
    """

    universe_kind: str
    enumeration_source_refs: tuple[str, ...]
    enumeration_policy_id: str
    closed_world_claim: bool

    def __post_init__(self) -> None:
        if self.universe_kind not in SCOPE_UNIVERSE_KINDS:
            raise SourceInstructionScopeError(
                f"universe_kind must be one of {sorted(SCOPE_UNIVERSE_KINDS)!r}, "
                f"got {self.universe_kind!r}"
            )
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


@dataclass(frozen=True, slots=True)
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
        if self.kind not in {"shortfall", "surplus"}:
            raise SourceInstructionScopeError(
                f"ScopeDiscrepancy.kind must be 'shortfall'|'surplus', got {self.kind!r}"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "occurrence_id": self.occurrence_id,
            "detail": nfc(self.detail),
        }


@dataclass(frozen=True, slots=True)
class ScopeReconciliation:
    """The result of reconciling the declared universe against the row map."""

    verdict: str
    shortfalls: tuple[ScopeDiscrepancy, ...]
    surpluses: tuple[ScopeDiscrepancy, ...]
    declared_count: int
    row_count: int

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
# PilotScopeManifest — the omission-honest scope object.                       #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class PilotScopeManifest:
    """``lawvm.pilot_scope_manifest.v0`` — an omission-honest scope manifest.

    Uses the substrate omission-honest map pattern (Pro §6): a **declared
    universe map** ({occurrence_id → DeclaredOccurrence hash}), a **row map**
    ({occurrence_id → SourceInstructionOccurrence hash}), a **shortfall** check
    (declared − rows), a **surplus** check (rows − declared), and a **MapRoot**
    commitment over each map so a missing or surplus occurrence changes the root.

    Absence of a row is a TYPED shortfall (owned), never silently "complete" and
    never silently "incomplete". The manifest is a DRAFT scoped accounting
    relative to :attr:`universe`; it is NEVER corpus coverage or "% of law".
    """

    manifest_scope_id: str
    jurisdiction: str
    universe: ScopeUniverse
    declared_universe: tuple[DeclaredOccurrence, ...]
    rows: tuple[SourceInstructionOccurrence, ...]
    is_draft: bool = True

    def __post_init__(self) -> None:
        if not self.manifest_scope_id:
            raise SourceInstructionScopeError("manifest_scope_id must be non-empty")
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

    # -- keystone MapRoots ---------------------------------------------------- #

    @property
    def declared_universe_root(self) -> str:
        """``MapRoot(occurrence_id → DeclaredOccurrence.declared_id)`` — the
        declared-universe keystone; a missing/surplus/changed declared unit
        moves this root."""
        return map_root(
            _DOMAIN_DECLARED_MAP,
            {d.occurrence_id: d.declared_id for d in self.declared_universe},
        )

    @property
    def row_map_root(self) -> str:
        """``MapRoot(occurrence_id → SourceInstructionOccurrence.row_id)`` — the
        row keystone; a missing/surplus row, or any status change, moves this
        root."""
        return map_root(
            _DOMAIN_ROW_MAP,
            {r.occurrence_id: r.row_id for r in self.rows},
        )

    # -- omission-honest reconciliation --------------------------------------- #

    def reconcile(self) -> ScopeReconciliation:
        """Reconcile the declared universe against the row map (Pro §6).

        SHORTFALL = a declared occurrence with no row (a gap that must be OWNED,
        never silently "complete"). SURPLUS = a row not in the declared universe
        (an occurrence we hold but did not declare). RECONCILED iff the declared
        occurrence-id set exactly equals the row occurrence-id set — and even
        then it is only "reconciled relative to declared universe U", NEVER
        corpus coverage.
        """
        declared_by_id = {d.occurrence_id: d for d in self.declared_universe}
        rows_by_id = {r.occurrence_id: r for r in self.rows}
        declared_ids = set(declared_by_id)
        row_ids = set(rows_by_id)

        shortfalls = tuple(
            ScopeDiscrepancy(
                kind="shortfall",
                occurrence_id=oid,
                detail=(
                    f"declared occurrence {oid} (source_unit_id="
                    f"{declared_by_id[oid].unit.source_unit_id!r}, locator="
                    f"{declared_by_id[oid].unit.source_locator!r}) has NO row — a "
                    f"typed shortfall (owned, never a silent omission)"
                ),
            )
            for oid in sorted(declared_ids - row_ids)
        )
        surpluses = tuple(
            ScopeDiscrepancy(
                kind="surplus",
                occurrence_id=oid,
                detail=(
                    f"row occurrence {oid} (source_unit_id="
                    f"{rows_by_id[oid].unit.source_unit_id!r}, locator="
                    f"{rows_by_id[oid].unit.source_locator!r}) is NOT in the "
                    f"declared universe — a typed surplus (owned)"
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
        """Per-axis value counts across rows — SCOPED ACCOUNTING ONLY.

        This is a bookkeeping breakdown of the manifest's own rows, NOT coverage
        of the law and NOT a "% correct". It answers "of the occurrences I have
        enumerated, how many have reached each per-axis state".
        """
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
                tally[a][value] = tally[a].get(value, 0) + 1
        return tally

    # -- canonical body + id -------------------------------------------------- #

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        recon = self.reconcile()
        return {
            "schema": _SCHEMA_MANIFEST,
            "manifest_scope_id": self.manifest_scope_id,
            "jurisdiction": self.jurisdiction,
            "is_draft": self.is_draft,
            "universe": self.universe.to_canonical_dict(),
            "roots": {
                "declared_universe_root": self.declared_universe_root,
                "row_map_root": self.row_map_root,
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

    @property
    def manifest_id(self) -> str:
        return leaf_hash(_DOMAIN_MANIFEST, self.to_canonical_dict())


def build_pilot_scope_manifest(
    *,
    manifest_scope_id: str,
    jurisdiction: str,
    universe: ScopeUniverse,
    occurrences: tuple[SourceInstructionOccurrence, ...],
    declaration_ref: str,
    extra_declared: tuple[DeclaredOccurrence, ...] = (),
    extra_rows: tuple[SourceInstructionOccurrence, ...] = (),
    is_draft: bool = True,
) -> PilotScopeManifest:
    """Assemble a manifest whose declared universe is derived from
    ``occurrences`` (every enumerated occurrence declares itself under
    ``declaration_ref``), with optional ``extra_declared`` (a declared unit with
    no row → a shortfall) and ``extra_rows`` (a row not declared → a surplus) so
    a caller can exercise the omission-honest checks. The convenience keeps the
    common well-formed case one call while never hiding a discrepancy.
    """
    declared = tuple(
        DeclaredOccurrence(unit=o.unit, declaration_ref=declaration_ref)
        for o in occurrences
    ) + extra_declared
    rows = occurrences + extra_rows
    return PilotScopeManifest(
        manifest_scope_id=manifest_scope_id,
        jurisdiction=jurisdiction,
        universe=universe,
        declared_universe=declared,
        rows=rows,
        is_draft=is_draft,
    )
