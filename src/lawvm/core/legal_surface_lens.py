"""SurfaceLens protocol, minimal source substrate, and lens result seeds.

Authoritative design:  §D2
(lens contract), §D4 (minimal substrate-first).

A lens emits **seeds**, not final graph nodes/edges. The assembler
(`legal_surface_assembler.py`) mints stable IDs, validates statuses,
deduplicates, adds entity nodes, and rejects malformed seeds. New node types
therefore require registry/lens entries — never bespoke assembler code.

Substrate rule (§D4):

    Lenses receive a SourceSurfaceBundle.
    Lenses must NOT fetch source text themselves.

``token_tape`` / ``morph_overlay`` are optional future views on a
``SourceSurfaceUnit`` (Phase 7). v0 lenses may tokenize internally from
``raw_text``; the substrate shape does not change when they migrate.
"""
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.legal_surface_graph import (
    AuthorityRole,
    SourceSpanRef,
    SurfaceDiagnostic,
    SurfaceGraphSubject,
)
from lawvm.core.projection_rows import require_string_key_mapping

SOURCE_SURFACE_UNIT_METADATA_RULE_ID = "legal_surface_lens.source_unit_metadata_mapping"
SURFACE_ANALYSIS_CONTEXT_OPTIONS_RULE_ID = "legal_surface_lens.analysis_options_mapping"
SURFACE_LENS_RESULT_COVERAGE_RULE_ID = "legal_surface_lens.result_coverage_mapping"

# ── Minimal source substrate (§D4) ───────────────────────────────────────────


class _Phase7LensAttachment(Protocol):
    """Optional Phase-7 lens attachment; opaque at the substrate waist."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceSurfaceUnit:
    """One addressable unit of source text the lenses analyze.

    ``token_tape`` / ``morph_overlay`` are reserved for the Phase 7 migration
    and stay ``None`` in v0.
    """

    source_unit_id: str
    work_id: str
    address: str | None
    raw_text: str
    source_hash: str
    source_ref: SourceSpanRef
    effective_interval: tuple[str | None, str | None] = (None, None)
    metadata: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    # Raw source bytes (e.g. the statute's AKN XML) — a TYPED view for the
    # adapter lenses that genuinely need to re-parse the original markup tree
    # (the §D4 Stage-1 bridge). This replaces the former free-form
    # ``metadata["xml_bytes"]`` dict channel with a typed field so the byte
    # origin is part of the unit schema rather than an untyped key. Read it via
    # :func:`source_bytes_of`, which fails loud (returns ``None``) on absence so
    # a missing-source view stays a typed residual, never a silent skip. Like
    # ``token_tape`` this is a view a later pass consumes, NOT a graph input (the
    # assembler's graph_id never folds unit views), so populating it cannot
    # perturb the assembled surface graph.
    source_bytes: bytes | None = None

    # future optional views (Phase 7)
    token_tape: _Phase7LensAttachment | None = None
    morph_overlay: _Phase7LensAttachment | None = None
    # Optional clause/sentence segmentation view (a ``ClauseIndex``). Additive:
    # default ``None``, and the assembler's graph_id is computed only over node/
    # edge payloads + the subject — never over unit views — so populating this
    # cannot perturb the graph. Later attachment passes query it to ask "which
    # clause/sentence owns this span?" instead of a magic char window.
    clause_index: _Phase7LensAttachment | None = None

    def __post_init__(self) -> None:
        if self.source_bytes is not None and type(self.source_bytes) is not bytes:
            raise TypeError(
                "SourceSurfaceUnit.source_bytes must be exact bytes or None "
                "(copy buffer aliases at the admission boundary; PY-121)"
            )
        metadata = require_string_key_mapping(
            self.metadata,
            owner="SourceSurfaceUnit",
            field_name="metadata",
            rule_id=SOURCE_SURFACE_UNIT_METADATA_RULE_ID,
        )
        # Unit metadata is a substrate view, not a mutable side channel. Take a
        # recursive snapshot so callers cannot change the evidence/context a
        # later lens observes by retaining or mutating the input mapping.
        object.__setattr__(self, "metadata", freeze_mapping(metadata))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceSurfaceBundle:
    """The complete substrate a lens is permitted to read.

    Lenses must read ONLY from this bundle — never fetch source independently.
    """

    jurisdiction: str
    subject: SurfaceGraphSubject
    units: tuple[SourceSurfaceUnit, ...]


def source_bytes_of(unit: SourceSurfaceUnit) -> bytes | None:
    """Typed accessor for a unit's raw source bytes (the §D4 bridge view).

    Returns the unit's :attr:`SourceSurfaceUnit.source_bytes` when present, or
    ``None`` when the unit carries no raw-byte view. The caller treats ``None``
    as a fail-loud miss (a typed residual), never a silent skip.

    This is the single typed entry point adapter lenses use to reach the raw
    markup; it replaces ad-hoc ``unit.metadata["xml_bytes"]`` reach-back so the
    byte origin flows through the unit schema instead of an untyped dict key.
    """
    return unit.source_bytes


# ── Analysis context ─────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceAnalysisContext:
    """Read-only context passed to a lens beyond the source bundle.

    v0 carries the surface time and a free-form options mapping; richer shared
    services (registries, morph services) attach here later without changing
    the lens signature.
    """

    surface_time: str | None = None
    options: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        options = require_string_key_mapping(
            self.options,
            owner="SurfaceAnalysisContext",
            field_name="options",
            rule_id=SURFACE_ANALYSIS_CONTEXT_OPTIONS_RULE_ID,
        )
        # Lens options are read-only services/configuration at the phase
        # boundary. Snapshot the mapping so a lens cannot observe caller-side
        # mutation half-way through one analysis pass.
        object.__setattr__(self, "options", freeze_mapping(options))


# ── Seeds emitted by lenses (§D2) ────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceNodeSeed:
    """A node a lens proposes. The assembler mints the final ``node_id``."""

    node_kind: str
    source_ref: SourceSpanRef | None
    local_discriminator: str
    rule_id: str
    node_status: str
    payload: Mapping[str, JsonValue]
    authority_role: AuthorityRole = "surface_fact"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceEdgeSeed:
    """An edge a lens (or edge pass) proposes.

    ``src_local`` / ``dst_local`` carry the seed-local identifiers a lens uses
    to refer to its own node seeds (the seed's ``local_discriminator`` keyed by
    node_kind, or — for cross-lens edge passes — an already-minted ``node_id``).
    The assembler resolves them to minted node ids and validates both
    endpoints exist.
    """

    edge_kind: str
    src_local: str
    dst_local: str
    rule_id: str
    surface_edge_status: str
    payload: Mapping[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceResidualSeed:
    """An explicit residual: something the lens saw but could not own.

    Residuals are first-class surface facts (fail-loud, never a silent drop).
    The assembler materializes them into ``surface_residual`` nodes.
    """

    residual_kind: str
    source_ref: SourceSpanRef | None
    local_discriminator: str
    rule_id: str
    reason_code: str
    payload: Mapping[str, JsonValue]
    residual_status: str = "open"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SurfaceLensResult:
    """The full output of one lens analysis pass (§D2)."""

    lens_id: str
    node_seeds: tuple[SurfaceNodeSeed, ...]
    edge_seeds: tuple[SurfaceEdgeSeed, ...]
    residuals: tuple[SurfaceResidualSeed, ...]
    diagnostics: tuple[SurfaceDiagnostic, ...]
    coverage: Mapping[str, JsonValue]

    def __post_init__(self) -> None:
        coverage = require_string_key_mapping(
            self.coverage,
            owner="SurfaceLensResult",
            field_name="coverage",
            rule_id=SURFACE_LENS_RESULT_COVERAGE_RULE_ID,
        )
        # Coverage is evidence emitted by the lens. Preserve the result as a
        # stable snapshot so downstream assembly/reporting cannot silently
        # rewrite the accounting after the lens has returned.
        object.__setattr__(self, "coverage", freeze_mapping(coverage))


# ── Lens contract (§D2) ──────────────────────────────────────────────────────


@runtime_checkable
class SurfaceLens(Protocol):
    """A registered surface recognizer (Finland owns the implementations).

    Explicit registration, not hidden global plugins. A lens emits intrinsic
    edges only (edges wholly inside its own local output); cross-lens edges are
    computed by edge passes in the assembler (§D5).
    """

    @property
    def lens_id(self) -> str: ...
    @property
    def jurisdiction(self) -> str: ...
    @property
    def schema_version(self) -> str: ...
    @property
    def produces_node_kinds(self) -> tuple[str, ...]: ...
    @property
    def produces_edge_kinds(self) -> tuple[str, ...]: ...
    @property
    def required_views(self) -> tuple[str, ...]: ...

    def analyze(
        self,
        bundle: SourceSurfaceBundle,
        *,
        context: SurfaceAnalysisContext,
    ) -> SurfaceLensResult: ...
