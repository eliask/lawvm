"""Frozen Level-1 interface carriers — the per-page faithful simulacrum.

FROZEN at the end of Track A (§5.5 of ``notes/SOURCE_DOCUMENT_TWO_LEVEL_PIPELINE.md``);
Tracks B (Level-1 producer) and C (Level-2 de-facsimile) compile against these.
CARRIERS ONLY — no orchestration/convergence logic here (that is Track B).

A ``PageSimulacrum`` is the immutable EVIDENCE record for one page: a faithful
tree (furniture KEPT as ``hint.furniture`` nodes, metadata v1 on ``attrs``), an
index of freeform escape-hatch regions, per-page convergence metadata, and the
page-level assurance tier. ``SpanRef`` addresses back into the frozen tree so a
Level-2 ledger claim is reversible against the persisted evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lawvm.core.source_document.anchors import BBox
from lawvm.core.source_document.ir import AssuranceTier, SourceDocumentNode


_FREEFORM_KINDS = frozenset({"math", "verbatim"})
_FREEFORM_REASONS = frozenset(
    {
        "marginalia",
        "complex_layout",
        "image_baked",
        "garbled_source",
        "ambiguous",
        "rotated",
        "handwritten",
    }
)
_CONVERGENCE_TERMINATIONS = frozenset(
    {
        "empty_patch",
        "fixpoint",
        "oscillation",
        "max_iters",
        "gated_single_pass",
        "truncated",
        "appraised_blank",
        "unreadable_page",
        "geom_deterministic",
    }
)


def _require_non_negative_int(field_name: str, value: object) -> None:
    if type(value) is not int or value < 0:
        raise TypeError(f"{field_name} must be a non-negative exact int")


def _require_string_tuple(field_name: str, value: object) -> None:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be a tuple of strings")
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item:
            raise TypeError(
                f"{field_name} entries must be non-empty strings; index={index}"
            )


def _require_non_negative_int_tuple(field_name: str, value: object) -> None:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be a tuple of non-negative exact ints")
    for index, item in enumerate(value):
        if type(item) is not int or item < 0:
            raise TypeError(
                f"{field_name} entries must be non-negative exact ints; index={index}"
            )


@dataclass(frozen=True, slots=True)
class SpanRef:
    """Ledger → immutable-evidence address: a child-index path into a page tree.

    ``node_path`` is a tuple of child indices walking ``PageSimulacrum.nodes``
    (the tree is frozen, so a path is a stable identity). Addresses ONLY the
    final persisted simulacrum (Decision 10) — intermediate convergence rounds
    are debug evidence, never ledger targets.
    """

    page_num: int
    node_path: Tuple[int, ...]

    def __post_init__(self) -> None:
        if type(self.page_num) is not int or self.page_num < 0:
            raise TypeError("SpanRef.page_num must be a non-negative exact int")
        if type(self.node_path) is not tuple:
            raise TypeError("SpanRef.node_path must be a tuple of non-negative exact ints")
        for index, child_index in enumerate(self.node_path):
            if type(child_index) is not int or child_index < 0:
                raise TypeError(
                    "SpanRef.node_path entries must be non-negative exact ints; "
                    f"index={index}; got {type(child_index).__name__}"
                )


@dataclass(frozen=True, slots=True)
class FreeformRegion:
    """One Level-1 freeform escape hatch (math / verbatim) in a page tree.

    Bbox-anchored, never pixel-copied; the reason is a closed vocabulary so the
    escape hatch stays rate-limited by construction (clean pages emit zero).
    """

    node_path: Tuple[int, ...]
    kind: str  # "math" | "verbatim"
    reason: str  # marginalia|complex_layout|image_baked|garbled_source|ambiguous|rotated|handwritten
    bbox: Optional[BBox]

    def __post_init__(self) -> None:
        _require_non_negative_int_tuple("FreeformRegion.node_path", self.node_path)
        if not isinstance(self.kind, str) or self.kind not in _FREEFORM_KINDS:
            raise ValueError(
                "FreeformRegion.kind must be one of "
                f"{sorted(_FREEFORM_KINDS)}"
            )
        if not isinstance(self.reason, str) or self.reason not in _FREEFORM_REASONS:
            raise ValueError(
                "FreeformRegion.reason must be one of "
                f"{sorted(_FREEFORM_REASONS)}"
            )
        if self.bbox is not None and not isinstance(self.bbox, BBox):
            raise TypeError("FreeformRegion.bbox must be a BBox or None")


@dataclass(frozen=True, slots=True)
class ConvergenceInfo:
    """Per-page patch-to-convergence metadata (Decision 2 + Decision 10).

    ``round_hashes`` is the canonical resolved-tree SHA per round (post-PATCH,
    post-span-copy); ``termination`` and ``gate_reasons`` draw from closed
    vocabularies so the convergence outcome is auditable, not free text.

    ``rereads`` (§8, additive) counts the Level-1 agentic re-reads APPLIED — a
    suspect (garbled) region re-read at higher DPI whose result replaced the leaf
    through the normal gated PATCH. Zero for a clean page (no suspects → no
    re-reads, output-sparse); a page with a garble also carries the
    ``suspect_region`` gate reason.

    ``read_attempts`` (appraise-first ladder, additive) counts the COLD reads
    issued for this page: 1 on the happy path, >1 when a degenerate read (the
    appraisal saw content but the model returned no structure — the intermittent
    empty completion) forced a ladder rung (retry-identical → other leaf-mode). A
    page whose whole ladder came back degenerate terminates ``unreadable_page`` (a
    typed fail-loud, NEVER a silently-cached empty read); an appraisal that saw a
    blank page terminates ``appraised_blank`` at zero cold reads.

    ``regions_read`` (§9 region-subdivide, additive) counts the geometric regions
    read on their OWN crop when a whole-page cold read TRUNCATED (too dense for the
    token budget). Instead of accepting the truncated tree (dropping the page tail),
    the page is subdivided by column → vertical band and each region is read via the
    cold region reader, then the region trees are stitched into the forest in a
    deterministic (column, band, y) order (never completion order). Zero for the
    whole-page happy path; a subdivided page also carries the ``subdivided`` gate
    reason. A page STILL truncated after subdivision terminates ``truncated`` (never
    a silent drop).
    """

    rounds: int
    round_hashes: Tuple[str, ...]
    termination: str  # empty_patch|fixpoint|oscillation|max_iters|gated_single_pass|truncated|appraised_blank|unreadable_page
    gate_reasons: Tuple[str, ...]  # Decision 2 closed trigger set (+ suspect_region §8, + subdivided §9)
    patches_total: int
    rereads: int = 0
    read_attempts: int = 1
    regions_read: int = 0

    def __post_init__(self) -> None:
        for field_name, value in (
            ("ConvergenceInfo.rounds", self.rounds),
            ("ConvergenceInfo.patches_total", self.patches_total),
            ("ConvergenceInfo.rereads", self.rereads),
            ("ConvergenceInfo.read_attempts", self.read_attempts),
            ("ConvergenceInfo.regions_read", self.regions_read),
        ):
            _require_non_negative_int(field_name, value)
        _require_string_tuple("ConvergenceInfo.round_hashes", self.round_hashes)
        _require_string_tuple("ConvergenceInfo.gate_reasons", self.gate_reasons)
        if not isinstance(self.termination, str) or self.termination not in _CONVERGENCE_TERMINATIONS:
            raise ValueError(
                "ConvergenceInfo.termination must be one of "
                f"{sorted(_CONVERGENCE_TERMINATIONS)}"
            )


@dataclass(frozen=True, slots=True)
class PageSimulacrum:
    """One page's faithful, immutable simulacrum — the Level-1 → Level-2 bridge.

    ``nodes`` is the faithful page tree with furniture KEPT (``hint.furniture=1``)
    and ``attrs`` carrying metadata v1 (see ``ingest.metadata``). Persisted as a
    per-page evidence record so re-running Level 2 never re-runs the model.
    """

    page_num: int
    nodes: Tuple[SourceDocumentNode, ...]
    freeform: Tuple[FreeformRegion, ...]
    convergence: ConvergenceInfo
    assurance: AssuranceTier
    raw_wire_digests: Tuple[str, ...]

    def __post_init__(self) -> None:
        _require_non_negative_int("PageSimulacrum.page_num", self.page_num)
        if type(self.nodes) is not tuple:
            raise TypeError("PageSimulacrum.nodes must be a tuple")
        if not all(isinstance(node, SourceDocumentNode) for node in self.nodes):
            raise TypeError("PageSimulacrum.nodes must contain SourceDocumentNode values")
        if type(self.freeform) is not tuple:
            raise TypeError("PageSimulacrum.freeform must be a tuple")
        if not all(isinstance(region, FreeformRegion) for region in self.freeform):
            raise TypeError("PageSimulacrum.freeform must contain FreeformRegion values")
        if not isinstance(self.convergence, ConvergenceInfo):
            raise TypeError("PageSimulacrum.convergence must be a ConvergenceInfo")
        if not isinstance(self.assurance, AssuranceTier):
            raise TypeError("PageSimulacrum.assurance must be an AssuranceTier")
        _require_string_tuple("PageSimulacrum.raw_wire_digests", self.raw_wire_digests)
