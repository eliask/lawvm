"""Typed, detached scope facts for Finland cited-version queries.

The ordinary FI cited-version path used to answer a narrow question (which
chapter/part owns each cited section) by recursively running the complete
frontend compiler.  This module is the smaller source-stage product for that
question.  It is deliberately conservative: facts are emitted from already
typed ``AmendmentOp`` targets, and a state-bound projection succeeds only when
the current topology proves one exact chapter path for every fact.  Any shape
that needs insertion ordering, container elaboration, duplicate resolution, or
another frontend rule declines to the reference compiler.

The artifact is a query/evidence carrier, not replay authority.  It contains
no XML root, callback, ``ReplayState``, or executable operation.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, cast

from lawvm.core.compiled_source_artifact import (
    CompiledSourceArtifactV0,
    CompiledSourceLayerRef,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.helpers import _expand_section_range, _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.scoped_section_resolver import section_paths_for_label

ScopeFactDependence = Literal[
    "source_explicit",
    "state_bound_live_unique",
    "source_body_unique",
]
ScopeProjectionStatus = Literal["complete", "partial", "declined"]
ScopeQueryStatus = Literal[
    "resolved",
    "ambiguous",
    "missing",
    "conflicting",
    "blocked",
]

CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA = "lawvm.fi.cited_scope_dependency.v1"
_CITED_SCOPE_DEPENDENCY_LANE = "detached_scope_artifact"

_SOURCE_EXPLICIT_RULE_ID = "fi_cited_scope_source_explicit"
_LIVE_UNIQUE_RULE_ID = "fi_cited_scope_live_unique"
_SOURCE_BODY_UNIQUE_RULE_ID = "fi_body_chapter_scope_from_source_body"
CITED_SCOPE_ARTIFACT_SCHEMA = "lawvm.fi.cited_scope_artifact.v2"
CITED_SCOPE_COMPILED_LAYER_ID = "fi.cited_scope.syntax"
CITED_SCOPE_SOURCE_ACCOUNT_SCHEMA = "lawvm.fi.cited_scope_source_account.v1"

# These are the only source-stage declines that may retain a usable subset of
# facts.  Every other decline is treated as opaque by the projection seam;
# retaining facts in its envelope is evidence preservation, never authority.
_PARTIAL_DECLINE_REASONS = frozenset(
    {
        "whole-section insert scope lacks source-body witness",
        "whole-section insert lacks one unique source-body chapter",
        "unsupported cited section operation requires full elaboration",
        "cited section address requires full elaboration",
    }
)

# A compact, typed view of the exact topology index needed by this artifact.
# Paths are canonical structural paths; runtime node handles and ordinals never
# cross this boundary.
ProvisionIndex = Mapping[
    tuple[str, str],
    Iterable[tuple[tuple[str, str], ...]],
]


def _source_digest(source_bytes: bytes | None) -> str:
    if source_bytes is None:
        return ""
    if type(source_bytes) is not bytes:
        raise TypeError("cited scope source bytes must be bytes")
    return f"sha256:{hashlib.sha256(source_bytes).hexdigest()}"


def _plane_root(value: object) -> str:
    """Hash one detached plane projection for the generic layer manifest.

    The generic composition waist stores roots but never interprets them.  Keep
    the FI projections explicit here so a later loader can compare semantic,
    evidence, residual, finding, and coverage accounts without decoding a
    neighbouring plane or retaining the source XML root.
    """

    return f"sha256:{hashlib.sha256(_canonical_json(value)).hexdigest()}"


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


def _require_sha256_hex(name: str, value: str) -> str:
    """Validate a detached SHA-256 identity without accepting a guess."""

    if type(value) is not str or len(value) != 64:
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest")
    try:
        int(value, 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a SHA-256 hex digest") from exc
    return value


def cited_scope_topology_digest(provision_index: ProvisionIndex) -> str:
    """Return the exact structural dependency root used by scope projection.

    The digest commits to every indexed label and every ordered candidate path,
    including duplicate paths.  It is a state-bound evidence root only: it
    does not select a path, grant replay authority, or replace the live
    ``section_paths_for_label`` validator.
    """

    if not isinstance(provision_index, Mapping):
        raise TypeError("cited scope topology requires a mapping index")
    entries: list[tuple[tuple[str, str], tuple[tuple[tuple[str, str], ...], ...]]] = []
    for raw_key, raw_paths in provision_index.items():
        if (
            type(raw_key) is not tuple
            or len(raw_key) != 2
            or any(type(value) is not str for value in raw_key)
        ):
            raise TypeError("cited scope topology index keys must be kind/label pairs")
        paths: list[tuple[tuple[str, str], ...]] = []
        for raw_path in raw_paths:
            if type(raw_path) is not tuple:
                raise TypeError("cited scope topology paths must be tuples")
            path: list[tuple[str, str]] = []
            for segment in raw_path:
                if (
                    type(segment) is not tuple
                    or len(segment) != 2
                    or any(type(value) is not str for value in segment)
                ):
                    raise TypeError(
                        "cited scope topology path segments must be kind/label pairs"
                    )
                path.append((segment[0], segment[1]))
            paths.append(tuple(path))
        entries.append((raw_key, tuple(sorted(paths))))
    entries.sort()
    return cited_scope_topology_digest_from_entries(tuple(entries))


def cited_scope_topology_digest_from_entries(
    entries: Iterable[
        tuple[
            tuple[str, str],
            tuple[tuple[tuple[str, str], ...], ...],
        ]
    ],
) -> str:
    """Hash an already canonicalized topology entry sequence.

    ``ReplayState`` keeps this exact entry sequence in its replay-local
    cited-scope topology cache.  Reusing it avoids rebuilding and sorting the
    same live index for every detached projection.  The helper accepts only
    the canonical typed tuple, never an XML root or runtime node handle; the
    caller remains responsible for establishing that the entries came from
    the exact live index being projected.
    """

    canonical_entries = tuple(entries)
    if canonical_entries != tuple(sorted(canonical_entries)):
        raise ValueError("cited scope topology entries must be sorted")
    return hashlib.sha256(
        _canonical_json(
            {
                "schema": "lawvm.fi.cited_scope_topology.v1",
                "entries": [
                    {
                        "key": list(key),
                        "paths": [[list(segment) for segment in path] for path in paths],
                    }
                    for key, paths in canonical_entries
                ],
            }
        )
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class CitedScopeTopologyDigest:
    """Replay-local proof that a topology digest belongs to one live index.

    ``provision_index_identity`` is a process-local lifetime guard only.  It
    never becomes a persisted legal identity or a cache key.  The digest itself
    is derived from the exact canonical entries used by the replay-local
    topology cache; projection still resolves every fact through the supplied
    live index.
    """

    digest: str
    provision_index_identity: int

    def __post_init__(self) -> None:
        _require_sha256_hex("cited scope topology digest", self.digest)
        if type(self.provision_index_identity) is not int or self.provision_index_identity <= 0:
            raise ValueError("cited scope topology digest index identity must be positive")

    @classmethod
    def from_entries(
        cls,
        entries: Iterable[
            tuple[
                tuple[str, str],
                tuple[tuple[tuple[str, str], ...], ...],
            ]
        ],
        *,
        provision_index: ProvisionIndex,
    ) -> "CitedScopeTopologyDigest":
        return cls(
            digest=cited_scope_topology_digest_from_entries(entries),
            provision_index_identity=id(provision_index),
        )


@dataclass(frozen=True, slots=True)
class CitedScopeFact:
    """One typed section-scope candidate owned by a cited source operation."""

    section: str
    part: str | None
    chapter: str | None
    operation: str
    dependence: ScopeFactDependence
    source_span: tuple[int, int] | None = None
    rule_id: str = "fi_cited_scope_typed_target"

    def __post_init__(self) -> None:
        section = _norm_num_token(self.section)
        if not section:
            raise ValueError("cited scope fact requires a normalized section")
        object.__setattr__(self, "section", section)
        if self.part is not None:
            part = _norm_num_token(self.part)
            object.__setattr__(self, "part", part or None)
        if self.chapter is not None:
            chapter = _norm_num_token(self.chapter)
            object.__setattr__(self, "chapter", chapter or None)
        if type(self.operation) is not str or not self.operation:
            raise TypeError("cited scope fact operation must be a non-empty string")
        if self.dependence not in {
            "source_explicit",
            "state_bound_live_unique",
            "source_body_unique",
        }:
            raise ValueError(f"unknown cited scope dependence: {self.dependence!r}")
        if type(self.rule_id) is not str or not self.rule_id:
            raise ValueError("cited scope fact rule_id must be non-empty")
        if self.source_span is not None:
            if (
                type(self.source_span) is not tuple
                or len(self.source_span) != 2
                or any(type(value) is not int for value in self.source_span)
                or self.source_span[0] < 0
                or self.source_span[1] <= self.source_span[0]
            ):
                raise ValueError("cited scope source_span must be a non-empty span")

    def to_wire(self) -> Mapping[str, object]:
        """Return the explicit JSON-boundary form of this typed fact."""

        return {
            "section": self.section,
            "part": self.part,
            "chapter": self.chapter,
            "operation": self.operation,
            "dependence": self.dependence,
            "source_span": list(self.source_span) if self.source_span is not None else None,
            "rule_id": self.rule_id,
        }

    @classmethod
    def from_wire(cls, row: Mapping[str, object]) -> "CitedScopeFact":
        """Decode one strict fact row without inventing missing fields."""

        if not isinstance(row, dict) or set(row) != {
            "section",
            "part",
            "chapter",
            "operation",
            "dependence",
            "source_span",
            "rule_id",
        }:
            raise ValueError("cited scope fact fields do not match schema")
        typed_row = cast(dict[str, object], row)
        raw_span = typed_row["source_span"]
        source_span: tuple[int, int] | None
        if raw_span is None:
            source_span = None
        elif (
            isinstance(raw_span, list)
            and len(raw_span) == 2
            and all(type(value) is int for value in raw_span)
        ):
            source_span = (cast(int, raw_span[0]), cast(int, raw_span[1]))
        else:
            raise ValueError("cited scope fact source_span is malformed")
        section = typed_row["section"]
        part = typed_row["part"]
        chapter = typed_row["chapter"]
        operation = typed_row["operation"]
        dependence = typed_row["dependence"]
        rule_id = typed_row["rule_id"]
        if not isinstance(section, str) or not section:
            raise ValueError("cited scope fact section is invalid")
        if part is not None and not isinstance(part, str):
            raise ValueError("cited scope fact part is invalid")
        if chapter is not None and not isinstance(chapter, str):
            raise ValueError("cited scope fact chapter is invalid")
        if not isinstance(operation, str) or not operation:
            raise ValueError("cited scope fact operation is invalid")
        if not isinstance(rule_id, str) or not rule_id:
            raise ValueError("cited scope fact rule_id is invalid")
        if dependence not in {
            "source_explicit",
            "state_bound_live_unique",
            "source_body_unique",
        }:
            raise ValueError("cited scope fact dependence is invalid")
        return cls(
            section=section,
            part=part,
            chapter=chapter,
            operation=operation,
            dependence=cast(ScopeFactDependence, dependence),
            source_span=source_span,
            rule_id=rule_id,
        )


@dataclass(frozen=True, slots=True)
class CitedVersionScopeArtifact:
    """Complete source-stage scope table for one cited version.

    ``facts`` retains every typed section operation considered by the stage.
    A later validator may project it onto one exact current topology, but the
    artifact itself never selects a target and never authorizes replay.
    """

    cited_id: str
    source_sha256: str
    facts: tuple[CitedScopeFact, ...]
    declined_reason: str | None = None
    blocked_sections: tuple[str, ...] = ()
    schema: str = CITED_SCOPE_ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CITED_SCOPE_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported cited scope artifact schema: {self.schema!r}")
        if type(self.cited_id) is not str or not self.cited_id:
            raise ValueError("cited scope artifact requires cited_id")
        if type(self.source_sha256) is not str:
            raise TypeError("cited scope artifact source_sha256 must be a string")
        if type(self.facts) is not tuple or not all(
            isinstance(fact, CitedScopeFact) for fact in self.facts
        ):
            raise TypeError("cited scope artifact facts must be a tuple of CitedScopeFact")
        if self.declined_reason is not None and (
            type(self.declined_reason) is not str or not self.declined_reason
        ):
            raise ValueError("cited scope artifact declined_reason must be non-empty")
        if type(self.blocked_sections) is not tuple or not all(
            type(section) is str for section in self.blocked_sections
        ):
            raise TypeError("cited scope artifact blocked_sections must be a tuple of strings")
        blocked_sections = tuple(
            sorted({_norm_num_token(section) for section in self.blocked_sections})
        )
        if any(not section for section in blocked_sections):
            raise ValueError("cited scope artifact blocked_sections must be non-empty labels")
        if blocked_sections and self.declined_reason is None:
            raise ValueError("blocked cited sections require a declined_reason")
        fact_sections = {fact.section for fact in self.facts}
        if fact_sections.intersection(blocked_sections):
            raise ValueError("cited scope facts may not overlap blocked sections")
        object.__setattr__(self, "blocked_sections", blocked_sections)

    def to_wire(self) -> Mapping[str, object]:
        """Return a complete, ordered, detached artifact envelope."""

        return {
            "schema": self.schema,
            "cited_id": self.cited_id,
            "source_sha256": self.source_sha256,
            "facts": [fact.to_wire() for fact in self.facts],
            "declined_reason": self.declined_reason,
            "blocked_sections": list(self.blocked_sections),
        }

    def canonical_bytes(self) -> bytes:
        """Encode the artifact without XML roots, callbacks, or live state."""

        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        """Stable identity of the complete ordered source-stage artifact."""

        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def compiled_source_layer_ref(self) -> CompiledSourceLayerRef:
        """Adapt this complete FI syntax product to the shared layer waist.

        The adapter is intentionally promotion-shaped but not authority-shaped:
        partial/declined products remain on the incumbent path and cannot be
        represented as a complete required layer.  Plane roots are hashes of
        explicit FI-owned projections; the generic manifest stores those roots
        without interpreting their jurisdiction-local fields.
        """

        if not self.complete:
            raise ValueError(
                "only a complete FI cited-scope artifact may become a required source layer"
            )
        facts = tuple(fact.to_wire() for fact in self.facts)
        semantic_projection = {
            "schema": "lawvm.fi.cited_scope.semantic_plane.v1",
            "cited_id": self.cited_id,
            "facts": facts,
        }
        evidence_projection = {
            "schema": "lawvm.fi.cited_scope.evidence_plane.v1",
            "source_sha256": self.source_sha256,
            "source_spans": [
                list(fact.source_span)
                for fact in self.facts
                if fact.source_span is not None
            ],
            "rule_ids": sorted({fact.rule_id for fact in self.facts}),
        }
        residual_projection = {
            "schema": "lawvm.fi.cited_scope.residual_plane.v1",
            "declined_reason": self.declined_reason,
            "blocked_sections": list(self.blocked_sections),
        }
        finding_projection = {
            "schema": "lawvm.fi.cited_scope.finding_plane.v1",
            "rows": [],
        }
        coverage_projection = {
            "schema": "lawvm.fi.cited_scope.coverage_plane.v1",
            "fact_sections": [fact.section for fact in self.facts],
            "blocked_sections": list(self.blocked_sections),
            "complete": self.complete,
        }
        return CompiledSourceLayerRef(
            layer_id=CITED_SCOPE_COMPILED_LAYER_ID,
            layer_schema=CITED_SCOPE_ARTIFACT_SCHEMA,
            source_sha256=self.source_sha256,
            semantic_root=_plane_root(semantic_projection),
            evidence_root=_plane_root(evidence_projection),
            residual_root=_plane_root(residual_projection),
            finding_root=_plane_root(finding_projection),
            coverage_root=_plane_root(coverage_projection),
            payload_digest=f"sha256:{hashlib.sha256(self.canonical_bytes()).hexdigest()}",
            payload_length=len(self.canonical_bytes()),
            complete=True,
        )

    def compiled_source_manifest(
        self,
        *,
        source_ref: str,
        source_byte_length: int,
    ) -> CompiledSourceArtifactV0:
        """Compose one complete FI syntax layer into the shared V0 manifest.

        ``source_byte_length`` is supplied by the acquisition owner rather than
        inferred from a digest.  This keeps the detached artifact root-free and
        makes the exact source manifestation part of the manifest contract.
        """

        if type(source_ref) is not str or not source_ref.strip():
            raise ValueError("FI compiled source manifest requires source_ref")
        if type(source_byte_length) is not int or source_byte_length < 0:
            raise ValueError("FI compiled source manifest source_byte_length must be non-negative")
        if not self.source_sha256:
            raise ValueError(
                "FI compiled source manifest requires an exact source digest"
            )
        layer = self.compiled_source_layer_ref()
        return CompiledSourceArtifactV0(
            source_ref=source_ref,
            source_sha256=self.source_sha256,
            source_byte_length=source_byte_length,
            semantic_input_root=_plane_root(
                {
                    "schema": "lawvm.fi.cited_scope.source_input.v1",
                    "cited_id": self.cited_id,
                    "source_sha256": self.source_sha256,
                }
            ),
            evidence_binding_root=_plane_root(
                {
                    "schema": "lawvm.fi.cited_scope.source_binding.v1",
                    "source_ref": source_ref,
                    "source_sha256": self.source_sha256,
                }
            ),
            layers=(layer,),
            required_layer_ids=(CITED_SCOPE_COMPILED_LAYER_ID,),
        )

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedVersionScopeArtifact":
        """Decode and verify one canonical detached artifact."""

        if type(raw) is not bytes:
            raise TypeError("CitedVersionScopeArtifact.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("cited scope artifact is not valid UTF-8 JSON") from exc
        except ValueError as exc:
            # Preserve duplicate-key/non-finite diagnostics: these are strict
            # schema findings, not generic malformed JSON, and are useful to
            # cache corruption triage.
            raise ValueError(str(exc)) from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "cited_id",
            "source_sha256",
            "facts",
            "declined_reason",
            "blocked_sections",
        }:
            raise ValueError("cited scope artifact fields do not match schema")
        rows = decoded["facts"]
        if not isinstance(rows, list):
            raise ValueError("cited scope artifact facts must be a list")
        facts = tuple(CitedScopeFact.from_wire(row) for row in rows)
        declined_reason = decoded["declined_reason"]
        if declined_reason is not None and not isinstance(declined_reason, str):
            raise ValueError("cited scope artifact declined_reason is malformed")
        raw_blocked_sections = decoded["blocked_sections"]
        if not isinstance(raw_blocked_sections, list) or not all(
            type(section) is str for section in raw_blocked_sections
        ):
            raise ValueError("cited scope artifact blocked_sections is malformed")
        try:
            artifact = cls(
                cited_id=decoded["cited_id"],
                source_sha256=decoded["source_sha256"],
                facts=facts,
                declined_reason=declined_reason,
                blocked_sections=tuple(raw_blocked_sections),
                schema=decoded["schema"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope artifact contains invalid fields") from exc
        if artifact.canonical_bytes() != raw:
            raise ValueError("cited scope artifact is not canonically encoded")
        return artifact

    @property
    def complete(self) -> bool:
        return bool(self.facts) and self.declined_reason is None and not self.blocked_sections

    @property
    def partial(self) -> bool:
        """Whether this artifact has safe facts plus an explicit residual lane."""

        return bool(self.facts) and bool(self.blocked_sections) and self.declined_reason in _PARTIAL_DECLINE_REASONS

    @classmethod
    def _declined(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        reason: str,
        facts: Iterable[CitedScopeFact] = (),
        blocked_sections: Iterable[str] = (),
    ) -> "CitedVersionScopeArtifact":
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
            declined_reason=reason,
            blocked_sections=tuple(blocked_sections),
        )

    @classmethod
    def from_operations(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        operations: Iterable[AmendmentOp],
    ) -> "CitedVersionScopeArtifact":
        """Build a conservative artifact from canonical typed operation targets.

        A whole-section insert is intentionally declined: its chapter can be
        determined by source-body/container and sibling ordering rules that are
        not a sufficient statistic in this small artifact.  The reference
        compiler remains the owner for that lane.
        """

        facts: list[CitedScopeFact] = []
        for operation in operations:
            selector = operation.target_selector
            focus = selector.relative_path[0] if selector.relative_path else None
            if focus is None or focus.kind != "section" or not focus.label:
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="non-section cited operation requires full elaboration",
                )
            part = next(
                (
                    segment.label
                    for segment in selector.scope.path
                    if segment.kind == "part"
                ),
                None,
            )
            chapter = next(
                (
                    segment.label
                    for segment in selector.scope.path
                    if segment.kind == "chapter"
                ),
                None,
            )
            has_descendant = any(
                segment.kind in {"subsection", "item", "subitem"}
                for segment in selector.relative_path[1:]
            )
            if (
                operation.op_type is OpType.INSERT
                and not has_descendant
                and selector.special_raw is None
            ):
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="whole-section insert scope is order/container dependent",
                )
            source_span = None
            if operation.lo is not None and operation.lo.parse_witness is not None:
                source_span = operation.lo.parse_witness.source_span
            facts.append(
                CitedScopeFact(
                    section=focus.label,
                    part=part,
                    chapter=chapter,
                    operation=operation.op_type.value,
                    dependence=(
                        "source_explicit"
                        if chapter or part
                        else "state_bound_live_unique"
                    ),
                    source_span=source_span,
                    rule_id=(
                        _SOURCE_EXPLICIT_RULE_ID
                        if chapter or part
                        else _LIVE_UNIQUE_RULE_ID
                    ),
                )
            )
        if not facts:
            return cls._declined(
                cited_id=cited_id,
                source_bytes=source_bytes,
                reason="cited parse emitted no section operations",
            )
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
        )


    @classmethod
    def from_legal_operations(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        operations: Iterable[LegalOperation],
        body_chapter_scopes: Mapping[tuple[str, str | None], str] | None = None,
    ) -> "CitedVersionScopeArtifact":
        """Build the same conservative artifact directly at the typed LO waist.

        The cited-scope query consumes parser-owned ``LegalOperation`` values;
        converting each one through the Finland compatibility-shell
        ``AmendmentOp`` would repeat a constructor, selector projection, and
        provenance fold before the query can read its section address.  This
        constructor intentionally copies only the fields owned by the
        artifact.  Unsupported actions, malformed/ranged targets, or
        descendant/container-sensitive inserts decline to the incumbent
        compiler instead of guessing.
        """

        supported_actions = {
            StructuralAction.REPLACE,
            StructuralAction.REPEAL,
            StructuralAction.INSERT,
            StructuralAction.RENUMBER,
            StructuralAction.HEADING_REPLACE,
            StructuralAction.META,
            StructuralAction.TEXT_PATCH,
        }
        facts: list[CitedScopeFact] = []
        blocked_sections: set[str] = set()
        partial_reason: str | None = None

        def _decline(reason: str) -> "CitedVersionScopeArtifact":
            return cls._declined(
                cited_id=cited_id,
                source_bytes=source_bytes,
                facts=facts,
                blocked_sections=blocked_sections,
                reason=reason,
            )

        def _block_sections(reason: str, sections_to_block: Iterable[str]) -> None:
            nonlocal partial_reason
            partial_reason = partial_reason or reason
            blocked_sections.update(
                _norm_num_token(section)
                for section in sections_to_block
                if _norm_num_token(section)
            )
            # A later source operation cannot re-authorize a section whose
            # whole-section placement is unresolved.  Remove any earlier
            # candidate for the same label so the evidence envelope cannot
            # carry contradictory fact/blocked ownership.
            facts[:] = [fact for fact in facts if fact.section not in blocked_sections]

        for operation in operations:
            by_kind: dict[str, list[str]] = {}
            for kind, label in operation.target.path:
                by_kind.setdefault(kind, []).append(label)
            sections = (by_kind["section"] if "section" in by_kind else [])
            # A section-local unsupported operation must not poison unrelated
            # section facts in the same typed source product.  It is still a
            # residual for that exact section, so a caller asking for it stays
            # on the recursive compiler.  Broad/ambiguous targets remain a
            # global decline: there is no defensible section ownership to
            # attach the residual to.
            if len(sections) != 1 or not sections[0]:
                return _decline("non-section cited operation requires full elaboration")
            if any(len(values) > 1 for values in by_kind.values()):
                _block_sections(
                    "cited section address requires full elaboration",
                    _expand_section_range(sections[0]),
                )
                continue
            if operation.action not in supported_actions:
                _block_sections(
                    "unsupported cited section operation requires full elaboration",
                    _expand_section_range(sections[0]),
                )
                continue
            descendants = set(by_kind).difference({"part", "chapter", "section"})
            whole_section_insert = (
                operation.action is StructuralAction.INSERT
                and not descendants
                and operation.target.special is None
            )
            chapter = by_kind.get("chapter", [None])[0]
            part = by_kind.get("part", [None])[0]
            dependence: ScopeFactDependence = "state_bound_live_unique"
            rule_id = _LIVE_UNIQUE_RULE_ID
            if whole_section_insert:
                if chapter is not None or part is not None:
                    return _decline("whole-section insert scope is order/container dependent")
                expanded_sections = tuple(_expand_section_range(sections[0]))
                if body_chapter_scopes is None:
                    _block_sections(
                        "whole-section insert scope lacks source-body witness",
                        expanded_sections,
                    )
                    continue
                body_chapters: set[str] = set()
                for section in expanded_sections:
                    body_chapter = body_chapter_scopes.get(
                        (_norm_num_token(section), None)
                    )
                    if body_chapter is None:
                        _block_sections(
                            "whole-section insert lacks one unique source-body chapter",
                            expanded_sections,
                        )
                        break
                    normalized_body_chapter = _norm_num_token(body_chapter)
                    if not normalized_body_chapter:
                        _block_sections(
                            "whole-section insert lacks one unique source-body chapter",
                            expanded_sections,
                        )
                        break
                    body_chapters.add(normalized_body_chapter)
                else:
                    if len(body_chapters) != 1:
                        _block_sections(
                            "whole-section insert lacks one unique source-body chapter",
                            expanded_sections,
                        )
                        continue
                    chapter = next(iter(body_chapters))
                    dependence = "source_body_unique"
                    rule_id = _SOURCE_BODY_UNIQUE_RULE_ID
                if partial_reason is not None and set(
                    _norm_num_token(section) for section in expanded_sections
                ).intersection(blocked_sections):
                    continue
            elif chapter is not None or part is not None:
                dependence = "source_explicit"
                rule_id = _SOURCE_EXPLICIT_RULE_ID
            else:
                dependence = "state_bound_live_unique"
                rule_id = _LIVE_UNIQUE_RULE_ID
            source_span = (
                operation.parse_witness.source_span
                if operation.parse_witness is not None
                else None
            )
            for section in _expand_section_range(sections[0]):
                section_norm = _norm_num_token(section)
                if section_norm in blocked_sections:
                    continue
                facts.append(
                    CitedScopeFact(
                        section=section_norm,
                        part=part,
                        chapter=chapter,
                        operation=operation.action.value,
                        dependence=dependence,
                        source_span=source_span,
                        rule_id=rule_id,
                    )
                )
        if not facts:
            if blocked_sections:
                return _decline(
                    partial_reason
                    or "cited scope artifact has no resolvable section facts"
                )
            return cls._declined(
                cited_id=cited_id,
                source_bytes=source_bytes,
                reason="cited parse emitted no section operations",
            )
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
            declined_reason=partial_reason,
            blocked_sections=tuple(sorted(blocked_sections)),
        )


@dataclass(frozen=True, slots=True)
class CitedScopeDependencyCertificate:
    """Exact state/query dependency account for one scope projection.

    This carrier is deliberately non-authorizing.  It records the detached
    source artifact, the complete live topology root, and every query subject
    accounted for by a receipt.  A future incremental cache may use it to
    decide whether to *attempt* reuse, but the phase-local projection validator
    remains the owner that admits a scope map.
    """

    artifact_digest: str
    topology_digest: str
    requested_sections: tuple[str, ...]
    resolved_sections: tuple[str, ...]
    unresolved_sections: tuple[str, ...]
    dependence_classes: tuple[ScopeFactDependence, ...]
    projection_status: ScopeProjectionStatus
    lane: str = _CITED_SCOPE_DEPENDENCY_LANE
    schema: str = CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA:
            raise ValueError(
                f"unsupported cited scope dependency schema: {self.schema!r}"
            )
        _require_sha256_hex("cited scope dependency artifact_digest", self.artifact_digest)
        _require_sha256_hex("cited scope dependency topology_digest", self.topology_digest)
        if self.lane != _CITED_SCOPE_DEPENDENCY_LANE:
            raise ValueError(f"unsupported cited scope dependency lane: {self.lane!r}")
        if self.projection_status not in {"complete", "partial", "declined"}:
            raise ValueError(
                f"unknown cited scope dependency projection status: {self.projection_status!r}"
            )

        def _sections(name: str, values: tuple[str, ...]) -> tuple[str, ...]:
            if type(values) is not tuple or not values:
                raise ValueError(f"{name} must be a non-empty tuple of sections")
            normalized = tuple(_norm_num_token(value) for value in values)
            if any(not value for value in normalized):
                raise ValueError(f"{name} contains an empty section")
            return normalized

        requested = _sections("requested_sections", self.requested_sections)
        resolved = _sections("resolved_sections", self.resolved_sections) if self.resolved_sections else ()
        unresolved = (
            _sections("unresolved_sections", self.unresolved_sections)
            if self.unresolved_sections
            else ()
        )
        if any(section not in requested for section in (*resolved, *unresolved)):
            raise ValueError("cited scope dependency sections exceed requested subjects")
        if set(resolved).intersection(unresolved):
            raise ValueError("cited scope dependency sections are both resolved and unresolved")
        # ``projection_status`` describes the artifact/topology projection,
        # while the resolved/unresolved sequences describe this exact query
        # batch.  They intentionally do not imply one another: a complete
        # artifact can be queried for a missing subject, and a partial
        # artifact can completely answer a smaller requested subset.
        if type(self.dependence_classes) is not tuple:
            raise TypeError("cited scope dependency classes must be a tuple")
        valid_dependences = {
            "source_explicit",
            "state_bound_live_unique",
            "source_body_unique",
        }
        if any(value not in valid_dependences for value in self.dependence_classes):
            raise ValueError("unknown cited scope dependency class")
        if tuple(sorted(set(self.dependence_classes))) != self.dependence_classes:
            raise ValueError("cited scope dependency classes must be sorted and unique")
        object.__setattr__(self, "requested_sections", requested)
        object.__setattr__(self, "resolved_sections", resolved)
        object.__setattr__(self, "unresolved_sections", unresolved)

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": self.schema,
            "lane": self.lane,
            "artifact_digest": self.artifact_digest,
            "topology_digest": self.topology_digest,
            "requested_sections": list(self.requested_sections),
            "resolved_sections": list(self.resolved_sections),
            "unresolved_sections": list(self.unresolved_sections),
            "dependence_classes": list(self.dependence_classes),
            "projection_status": self.projection_status,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedScopeDependencyCertificate":
        if type(raw) is not bytes:
            raise TypeError("CitedScopeDependencyCertificate.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("cited scope dependency is not valid UTF-8 JSON") from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "lane",
            "artifact_digest",
            "topology_digest",
            "requested_sections",
            "resolved_sections",
            "unresolved_sections",
            "dependence_classes",
            "projection_status",
        }:
            raise ValueError("cited scope dependency fields do not match schema")
        rows = {
            "requested_sections": decoded["requested_sections"],
            "resolved_sections": decoded["resolved_sections"],
            "unresolved_sections": decoded["unresolved_sections"],
            "dependence_classes": decoded["dependence_classes"],
        }
        if any(
            not isinstance(value, list) or not all(type(item) is str for item in value)
            for value in rows.values()
        ):
            raise ValueError("cited scope dependency sequence field is malformed")
        if not isinstance(decoded["schema"], str) or not isinstance(decoded["lane"], str):
            raise ValueError("cited scope dependency schema/lane is malformed")
        if not isinstance(decoded["artifact_digest"], str) or not isinstance(
            decoded["topology_digest"], str
        ):
            raise ValueError("cited scope dependency digests are malformed")
        if not isinstance(decoded["projection_status"], str):
            raise ValueError("cited scope dependency status is malformed")
        try:
            certificate = cls(
                schema=decoded["schema"],
                lane=decoded["lane"],
                artifact_digest=decoded["artifact_digest"],
                topology_digest=decoded["topology_digest"],
                requested_sections=tuple(rows["requested_sections"]),
                resolved_sections=tuple(rows["resolved_sections"]),
                unresolved_sections=tuple(rows["unresolved_sections"]),
                dependence_classes=tuple(rows["dependence_classes"]),
                projection_status=decoded["projection_status"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope dependency contains invalid fields") from exc
        if certificate.canonical_bytes() != raw:
            raise ValueError("cited scope dependency is not canonically encoded")
        return certificate


class CitedScopeArtifactCodec:
    """Typed payload codec for the bounded FI cited-scope source waist.

    The codec is intentionally a small adapter over the artifact's canonical
    detached encoding.  It does not project live topology or grant operation
    authority; those remain owned by ``project_cited_scope_artifact`` and the
    replay phase.
    """

    payload_schema = "lawvm.fi.cited_scope_artifact.payload.v2"

    def encode(self, value: CitedVersionScopeArtifact) -> bytes:
        if not isinstance(value, CitedVersionScopeArtifact):
            raise TypeError("cited scope codec expects CitedVersionScopeArtifact")
        return value.canonical_bytes()

    def decode(self, raw: bytes) -> CitedVersionScopeArtifact:
        return CitedVersionScopeArtifact.from_bytes(raw)

    def validate(self, value: CitedVersionScopeArtifact) -> None:
        if not isinstance(value, CitedVersionScopeArtifact):
            raise TypeError("cited scope codec decoded a non-artifact value")
        # Re-encoding is performed by StageRuntime after this hook.  This
        # explicit check keeps the codec useful at a standalone phase waist.
        if value.schema != CITED_SCOPE_ARTIFACT_SCHEMA:
            raise ValueError("cited scope codec schema mismatch")


@dataclass(frozen=True, slots=True)
class CitedScopeProjection:
    """Result of validating one artifact against one exact topology index."""

    status: ScopeProjectionStatus
    scopes: tuple[tuple[str, tuple[str | None, str | None]], ...] = ()
    reason: str | None = None
    unresolved_sections: tuple[str, ...] = ()
    topology_digest: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"complete", "partial", "declined"}:
            raise ValueError(f"unknown cited scope projection status: {self.status!r}")
        if type(self.scopes) is not tuple:
            raise TypeError("cited scope projection scopes must be a tuple")
        normalized_scopes: list[tuple[str, tuple[str | None, str | None]]] = []
        seen_sections: set[str] = set()
        for row in self.scopes:
            if (
                type(row) is not tuple
                or len(row) != 2
                or type(row[0]) is not str
                or not row[0]
                or type(row[1]) is not tuple
                or len(row[1]) != 2
                or any(value is not None and type(value) is not str for value in row[1])
            ):
                raise TypeError("cited scope projection scopes contain a malformed row")
            section = _norm_num_token(row[0])
            if not section or section in seen_sections:
                raise ValueError("cited scope projection scopes contain duplicate sections")
            seen_sections.add(section)
            part, chapter = row[1]
            if part is not None:
                part = _norm_num_token(part) or None
            if chapter is not None:
                chapter = _norm_num_token(chapter) or None
            normalized_scopes.append((section, (part, chapter)))
        normalized_scope_rows = tuple(normalized_scopes)
        if normalized_scope_rows != tuple(sorted(normalized_scope_rows)):
            raise ValueError("cited scope projection scopes must be sorted")
        object.__setattr__(self, "scopes", normalized_scope_rows)
        if type(self.unresolved_sections) is not tuple or not all(
            type(section) is str for section in self.unresolved_sections
        ):
            raise TypeError("cited scope projection unresolved_sections must be a tuple of strings")
        unresolved_sections = tuple(
            sorted({_norm_num_token(section) for section in self.unresolved_sections})
        )
        if any(not section for section in unresolved_sections):
            raise ValueError("cited scope projection unresolved sections must be non-empty labels")
        object.__setattr__(self, "unresolved_sections", unresolved_sections)
        if self.topology_digest is not None:
            _require_sha256_hex(
                "cited scope projection topology_digest", self.topology_digest
            )
        if self.status == "complete":
            if not self.scopes or self.reason is not None or unresolved_sections:
                raise ValueError("complete cited scope projection must carry scopes only")
        elif self.status == "partial":
            if not self.scopes or not self.reason or not unresolved_sections:
                raise ValueError(
                    "partial cited scope projection must carry scopes, reason, and residual sections"
                )
        elif not self.reason or self.scopes:
            raise ValueError("declined cited scope projection must carry one reason only")

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": "lawvm.fi.cited_scope_projection.v1",
            "status": self.status,
            "scopes": [
                {"section": section, "scope": list(scope)}
                for section, scope in self.scopes
            ],
            "reason": self.reason,
            "unresolved_sections": list(self.unresolved_sections),
            "topology_digest": self.topology_digest,
        }

    @classmethod
    def from_wire(cls, row: Mapping[str, object]) -> "CitedScopeProjection":
        if not isinstance(row, dict) or set(row) != {
            "schema",
            "status",
            "scopes",
            "reason",
            "unresolved_sections",
            "topology_digest",
        }:
            raise ValueError("cited scope projection fields do not match schema")
        if row["schema"] != "lawvm.fi.cited_scope_projection.v1":
            raise ValueError("unsupported cited scope projection schema")
        raw_scopes = row["scopes"]
        if not isinstance(raw_scopes, list):
            raise ValueError("cited scope projection scopes are malformed")
        scopes: list[tuple[str, tuple[str | None, str | None]]] = []
        for raw_scope in raw_scopes:
            if not isinstance(raw_scope, dict) or set(raw_scope) != {"section", "scope"}:
                raise ValueError("cited scope projection scope row is malformed")
            typed_scope = cast(dict[str, object], raw_scope)
            section = typed_scope["section"]
            scope = typed_scope["scope"]
            if (
                not isinstance(section, str)
                or not isinstance(scope, list)
                or len(scope) != 2
                or any(value is not None and type(value) is not str for value in scope)
            ):
                raise ValueError("cited scope projection scope row is malformed")
            typed_values = cast(list[object], scope)
            scopes.append(
                (
                    section,
                    (
                        cast(str | None, typed_values[0]),
                        cast(str | None, typed_values[1]),
                    ),
                )
            )
        unresolved = row["unresolved_sections"]
        if not isinstance(unresolved, list) or not all(type(value) is str for value in unresolved):
            raise ValueError("cited scope projection unresolved sections are malformed")
        typed_unresolved = cast(list[str], unresolved)
        status = row["status"]
        reason = row["reason"]
        topology_digest = row["topology_digest"]
        if not isinstance(status, str):
            raise ValueError("cited scope projection status is malformed")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("cited scope projection reason is malformed")
        if topology_digest is not None and not isinstance(topology_digest, str):
            raise ValueError("cited scope projection topology digest is malformed")
        try:
            return cls(
                status=cast(ScopeProjectionStatus, status),
                scopes=tuple(scopes),
                reason=reason,
                unresolved_sections=tuple(typed_unresolved),
                topology_digest=topology_digest,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope projection contains invalid fields") from exc

    @property
    def scope_map(self) -> dict[str, tuple[str | None, str | None]]:
        return dict(self.scopes)


@dataclass(frozen=True, slots=True)
class CitedScopeQueryRow:
    """Ownership receipt for one exact cited-section query.

    The row is deliberately separate from ``CitedScopeProjection``: a
    projection describes the artifact/topology result, while this carrier
    accounts for every subject requested by a parent.  A missing or blocked
    subject therefore cannot disappear merely because another subject in the
    same batch resolved.
    """

    section: str
    status: ScopeQueryStatus
    scope: tuple[str | None, str | None] | None = None
    reason: str | None = None
    dependence: ScopeFactDependence | None = None

    def __post_init__(self) -> None:
        section = _norm_num_token(self.section)
        if not section:
            raise ValueError("cited scope query row requires a normalized section")
        object.__setattr__(self, "section", section)
        if self.status not in {
            "resolved",
            "ambiguous",
            "missing",
            "conflicting",
            "blocked",
        }:
            raise ValueError(f"unknown cited scope query status: {self.status!r}")
        if self.scope is not None:
            if (
                type(self.scope) is not tuple
                or len(self.scope) != 2
                or any(value is not None and type(value) is not str for value in self.scope)
            ):
                raise TypeError("cited scope query row scope must be a part/chapter tuple")
        if self.status == "resolved":
            if self.scope is None or self.reason is not None:
                raise ValueError("resolved cited scope query rows require scope only")
        elif self.scope is not None:
            raise ValueError("unresolved cited scope query rows may not carry scope")
        if self.status != "resolved" and (
            type(self.reason) is not str or not self.reason
        ):
            raise ValueError("unresolved cited scope query rows require a reason")
        if self.dependence is not None and self.dependence not in {
            "source_explicit",
            "state_bound_live_unique",
            "source_body_unique",
        }:
            raise ValueError(f"unknown cited scope query dependence: {self.dependence!r}")

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": "lawvm.fi.cited_scope_query_row.v1",
            "section": self.section,
            "status": self.status,
            "scope": list(self.scope) if self.scope is not None else None,
            "reason": self.reason,
            "dependence": self.dependence,
        }

    @classmethod
    def from_wire(cls, row: Mapping[str, object]) -> "CitedScopeQueryRow":
        if not isinstance(row, dict) or set(row) != {
            "schema",
            "section",
            "status",
            "scope",
            "reason",
            "dependence",
        }:
            raise ValueError("cited scope query row fields do not match schema")
        if row["schema"] != "lawvm.fi.cited_scope_query_row.v1":
            raise ValueError("unsupported cited scope query row schema")
        section = row["section"]
        status = row["status"]
        raw_scope = row["scope"]
        reason = row["reason"]
        dependence = row["dependence"]
        if not isinstance(section, str) or not section:
            raise ValueError("cited scope query row section is malformed")
        if not isinstance(status, str):
            raise ValueError("cited scope query row status is malformed")
        scope: tuple[str | None, str | None] | None
        if raw_scope is None:
            scope = None
        elif (
            isinstance(raw_scope, list)
            and len(raw_scope) == 2
            and all(value is None or type(value) is str for value in raw_scope)
        ):
            typed_scope = cast(list[object], raw_scope)
            scope = (
                cast(str | None, typed_scope[0]),
                cast(str | None, typed_scope[1]),
            )
        else:
            raise ValueError("cited scope query row scope is malformed")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("cited scope query row reason is malformed")
        if dependence is not None and not isinstance(dependence, str):
            raise ValueError("cited scope query row dependence is malformed")
        try:
            return cls(
                section=section,
                status=cast(ScopeQueryStatus, status),
                scope=scope,
                reason=reason,
                dependence=(
                    None
                    if dependence is None
                    else cast(ScopeFactDependence, dependence)
                ),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope query row contains invalid fields") from exc


@dataclass(frozen=True, slots=True)
class CitedScopeQueryBatch:
    """Complete coverage table for one ordered cited-scope request batch."""

    cited_id: str
    artifact_digest: str
    rows: tuple[CitedScopeQueryRow, ...]
    dependency_certificate: CitedScopeDependencyCertificate | None = None

    def __post_init__(self) -> None:
        if type(self.cited_id) is not str or not self.cited_id:
            raise ValueError("cited scope query batch requires cited_id")
        if type(self.artifact_digest) is not str or len(self.artifact_digest) != 64:
            raise ValueError("cited scope query batch requires an artifact digest")
        if type(self.rows) is not tuple or not self.rows:
            raise ValueError("cited scope query batch requires at least one row")
        if not all(isinstance(row, CitedScopeQueryRow) for row in self.rows):
            raise TypeError("cited scope query batch rows must be typed query rows")
        if self.dependency_certificate is not None:
            if not isinstance(self.dependency_certificate, CitedScopeDependencyCertificate):
                raise TypeError("cited scope dependency certificate has the wrong type")
            if self.dependency_certificate.artifact_digest != self.artifact_digest:
                raise ValueError("cited scope query certificate artifact digest disagrees")
            requested = tuple(row.section for row in self.rows)
            if self.dependency_certificate.requested_sections != requested:
                raise ValueError("cited scope query certificate subjects disagree")
            resolved = tuple(row.section for row in self.rows if row.status == "resolved")
            unresolved = tuple(row.section for row in self.rows if row.status != "resolved")
            if self.dependency_certificate.resolved_sections != resolved:
                raise ValueError("cited scope query certificate resolved subjects disagree")
            if self.dependency_certificate.unresolved_sections != unresolved:
                raise ValueError("cited scope query certificate residual subjects disagree")

    @property
    def all_resolved(self) -> bool:
        return all(row.status == "resolved" for row in self.rows)

    @property
    def scope_map(self) -> dict[str, tuple[str | None, str | None]]:
        """Return only admitted rows; callers must check ``all_resolved``."""

        return {
            row.section: row.scope
            for row in self.rows
            if row.status == "resolved" and row.scope is not None
        }

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": "lawvm.fi.cited_scope_query_batch.v1",
            "cited_id": self.cited_id,
            "artifact_digest": self.artifact_digest,
            "rows": [row.to_wire() for row in self.rows],
            "dependency_certificate": (
                None
                if self.dependency_certificate is None
                else self.dependency_certificate.to_wire()
            ),
        }

    @classmethod
    def from_wire(cls, row: Mapping[str, object]) -> "CitedScopeQueryBatch":
        if not isinstance(row, dict) or set(row) != {
            "schema",
            "cited_id",
            "artifact_digest",
            "rows",
            "dependency_certificate",
        }:
            raise ValueError("cited scope query batch fields do not match schema")
        if row["schema"] != "lawvm.fi.cited_scope_query_batch.v1":
            raise ValueError("unsupported cited scope query batch schema")
        cited_id = row["cited_id"]
        artifact_digest = row["artifact_digest"]
        raw_rows = row["rows"]
        raw_certificate = row["dependency_certificate"]
        if not isinstance(cited_id, str) or not cited_id:
            raise ValueError("cited scope query batch cited_id is malformed")
        if not isinstance(artifact_digest, str):
            raise ValueError("cited scope query batch artifact digest is malformed")
        if not isinstance(raw_rows, list) or not raw_rows:
            raise ValueError("cited scope query batch rows are malformed")
        typed_rows: list[CitedScopeQueryRow] = []
        for value in raw_rows:
            if not isinstance(value, dict):
                raise ValueError("cited scope query batch row is malformed")
            typed_rows.append(CitedScopeQueryRow.from_wire(cast(dict[str, object], value)))
        rows = tuple(typed_rows)
        certificate: CitedScopeDependencyCertificate | None
        if raw_certificate is None:
            certificate = None
        elif isinstance(raw_certificate, dict):
            certificate = CitedScopeDependencyCertificate.from_bytes(
                _canonical_json(raw_certificate)
            )
        else:
            raise ValueError("cited scope query batch certificate is malformed")
        try:
            return cls(
                cited_id=cited_id,
                artifact_digest=artifact_digest,
                rows=rows,
                dependency_certificate=certificate,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope query batch contains invalid fields") from exc

    @classmethod
    def from_projection(
        cls,
        artifact: CitedVersionScopeArtifact,
        projection: CitedScopeProjection,
        requested_sections: Iterable[str],
    ) -> "CitedScopeQueryBatch":
        """Attach exact subject-coverage rows to an existing projection.

        This method intentionally consumes, rather than re-runs, the
        projection.  The artifact/topology proof remains the single semantic
        owner; the batch only makes the admission/receipt contract explicit.
        """

        if not isinstance(artifact, CitedVersionScopeArtifact):
            raise TypeError("cited scope query batch requires a cited scope artifact")
        if not isinstance(projection, CitedScopeProjection):
            raise TypeError("cited scope query batch requires a cited scope projection")
        requested = tuple(_norm_num_token(section) for section in requested_sections)
        if not requested or any(not section for section in requested):
            raise ValueError("cited scope query batch requires non-empty sections")
        grouped: dict[str, list[CitedScopeFact]] = {}
        for fact in artifact.facts:
            grouped.setdefault(fact.section, []).append(fact)
        facts_by_section: dict[str, tuple[CitedScopeFact, ...]] = {
            section: tuple(facts) for section, facts in grouped.items()
        }
        scope_map = projection.scope_map
        rows: list[CitedScopeQueryRow] = []
        for section in requested:
            if section in scope_map:
                facts = (facts_by_section[section] if section in facts_by_section else ())
                dependences = {fact.dependence for fact in facts}
                rows.append(
                    CitedScopeQueryRow(
                        section=section,
                        status="resolved",
                        scope=scope_map[section],
                        dependence=(
                            next(iter(dependences))
                            if len(dependences) == 1
                            else None
                        ),
                    )
                )
                continue
            if section in projection.unresolved_sections:
                unresolved_reason = (
                    artifact.declined_reason
                    or projection.reason
                    or "cited scope query is unresolved"
                )
                lowered_reason = unresolved_reason.lower()
                if "conflict" in lowered_reason or "conflicts" in lowered_reason:
                    unresolved_status: ScopeQueryStatus = "conflicting"
                elif (
                    "missing" in lowered_reason
                    or "ambiguous" in lowered_reason
                    or "chapter path" in lowered_reason
                ):
                    unresolved_status = "ambiguous"
                else:
                    unresolved_status = "blocked"
                rows.append(
                    CitedScopeQueryRow(
                        section=section,
                        status=unresolved_status,
                        reason=unresolved_reason,
                    )
                )
                continue
            facts = (facts_by_section[section] if section in facts_by_section else ())
            reason = projection.reason or artifact.declined_reason
            if not facts:
                rows.append(
                    CitedScopeQueryRow(
                        section=section,
                        status="missing",
                        reason=reason or "cited artifact has no fact for requested section",
                    )
                )
                continue
            lowered_reason = (reason or "").lower()
            if projection.status == "declined" and (
                "conflict" in lowered_reason
                or "conflicts" in lowered_reason
            ):
                status: ScopeQueryStatus = "conflicting"
            elif projection.status == "declined" and (
                "missing" in lowered_reason
                or "ambiguous" in lowered_reason
                or "chapter path" in lowered_reason
            ):
                status = "ambiguous"
            else:
                status = "blocked"
            rows.append(
                CitedScopeQueryRow(
                    section=section,
                    status=status,
                    reason=reason or "cited scope query is blocked by artifact residuals",
                )
            )
        return cls(
            cited_id=artifact.cited_id,
            artifact_digest=artifact.digest,
            rows=tuple(rows),
            dependency_certificate=(
                CitedScopeDependencyCertificate(
                    artifact_digest=artifact.digest,
                    topology_digest=projection.topology_digest,
                    requested_sections=tuple(row.section for row in rows),
                    resolved_sections=tuple(
                        row.section for row in rows if row.status == "resolved"
                    ),
                    unresolved_sections=tuple(
                        row.section for row in rows if row.status != "resolved"
                    ),
                    dependence_classes=tuple(
                        sorted(
                            {
                                row.dependence
                                for row in rows
                                if row.dependence is not None
                            }
                        )
                    ),
                    projection_status=projection.status,
                )
                if projection.topology_digest is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class CitedScopeSourceAccountResidual:
    """Typed receipt for a source-account projection that declined.

    Account construction is an observation-only qualification step.  If a
    diagnostic/projection shape is not yet canonically representable, this
    receipt keeps the failure visible beside the query product instead of
    silently dropping the account.  It never authorizes a scope or replay.
    """

    source_sha256: str
    source_byte_length: int
    reason_code: str
    error_type: str
    message: str
    schema: str = "lawvm.fi.cited_scope_source_account_residual.v1"

    def __post_init__(self) -> None:
        if (
            type(self.source_sha256) is not str
            or not self.source_sha256.startswith("sha256:")
            or len(self.source_sha256.removeprefix("sha256:")) != 64
            or any(
                char not in "0123456789abcdef"
                for char in self.source_sha256.removeprefix("sha256:")
            )
        ):
            raise ValueError("cited scope source-account residual source digest is malformed")
        if type(self.source_byte_length) is not int or self.source_byte_length < 0:
            raise ValueError("cited scope source-account residual source length is invalid")
        for name in ("reason_code", "error_type", "message"):
            value = getattr(self, name)
            if type(value) is not str or not value:
                raise ValueError(
                    f"cited scope source-account residual {name} is required"
                )
        if self.schema != "lawvm.fi.cited_scope_source_account_residual.v1":
            raise ValueError("unsupported cited scope source-account residual schema")

    @classmethod
    def from_error(
        cls,
        *,
        source_bytes: bytes,
        reason_code: str,
        error: Exception,
    ) -> "CitedScopeSourceAccountResidual":
        if type(source_bytes) is not bytes:
            raise TypeError("source-account residual source_bytes must be bytes")
        return cls(
            source_sha256=_source_digest(source_bytes),
            source_byte_length=len(source_bytes),
            reason_code=reason_code,
            error_type=type(error).__name__,
            message=str(error)[:400] or type(error).__name__,
        )

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": self.schema,
            "source_sha256": self.source_sha256,
            "source_byte_length": self.source_byte_length,
            "reason_code": self.reason_code,
            "error_type": self.error_type,
            "message": self.message,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedScopeSourceAccountResidual":
        if type(raw) is not bytes:
            raise TypeError("CitedScopeSourceAccountResidual.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                "cited scope source-account residual is not valid UTF-8 JSON"
            ) from exc
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "source_sha256",
            "source_byte_length",
            "reason_code",
            "error_type",
            "message",
        }:
            raise ValueError(
                "cited scope source-account residual fields do not match schema"
            )
        try:
            residual = cls(
                schema=decoded["schema"],
                source_sha256=decoded["source_sha256"],
                source_byte_length=decoded["source_byte_length"],
                reason_code=decoded["reason_code"],
                error_type=decoded["error_type"],
                message=decoded["message"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "cited scope source-account residual contains invalid fields"
            ) from exc
        if residual.canonical_bytes() != raw:
            raise ValueError(
                "cited scope source-account residual is not canonically encoded"
            )
        return residual

    @property
    def digest(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_wire())).hexdigest()


@dataclass(frozen=True, slots=True)
class CitedScopeSourceAccount:
    """Detached roots for the parser/lowering account behind one query.

    The cited-scope artifact answers one narrow topology question.  This
    account binds that query to the *other* source-stage products that must be
    compared before a future incremental compiler can serve it: parser lane,
    typed operation projections, findings, residuals, lowering diagnostics,
    totality coverage, and the report-facing phase surface.  Only canonical
    roots cross this waist; no ClauseParseResult, XML element, or replay state
    is retained.  A root is evidence, never replay authority.

    ``complete`` is deliberately a qualification claim, not a parser-success
    shortcut.  Construction enforces that a complete account has no parse
    error, fallback lane, residual, lowering diagnostic, or totality-check
    error/residual.  Accounts with those conditions remain retainable but are
    explicitly incomplete and therefore cannot be served by an incremental
    lane.
    """

    source_sha256: str
    source_byte_length: int
    parser_lane: str
    parse_error: str | None
    operation_root: str
    finding_root: str
    residual_root: str
    lowering_root: str
    coverage_root: str
    phase_surface_root: str
    operation_count: int
    finding_count: int
    residual_count: int
    lowering_diagnostic_count: int
    residual_kinds: tuple[str, ...] = ()
    totality_status: str = "unavailable"
    complete: bool = False
    schema: str = CITED_SCOPE_SOURCE_ACCOUNT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CITED_SCOPE_SOURCE_ACCOUNT_SCHEMA:
            raise ValueError(
                f"unsupported cited scope source account schema: {self.schema!r}"
            )
        if (
            type(self.source_sha256) is not str
            or not self.source_sha256.startswith("sha256:")
            or len(self.source_sha256.removeprefix("sha256:")) != 64
            or any(
                char not in "0123456789abcdef"
                for char in self.source_sha256.removeprefix("sha256:")
            )
        ):
            raise ValueError("cited scope source account source_sha256 is malformed")
        if type(self.source_byte_length) is not int or self.source_byte_length < 0:
            raise ValueError("cited scope source account source_byte_length is invalid")
        if type(self.parser_lane) is not str or not self.parser_lane:
            raise ValueError("cited scope source account parser_lane is required")
        if self.parse_error is not None and (
            type(self.parse_error) is not str or not self.parse_error
        ):
            raise ValueError("cited scope source account parse_error is malformed")
        for name in (
            "operation_root",
            "finding_root",
            "residual_root",
            "lowering_root",
            "coverage_root",
            "phase_surface_root",
        ):
            value = getattr(self, name)
            if (
                type(value) is not str
                or not value.startswith("sha256:")
                or len(value.removeprefix("sha256:")) != 64
                or any(
                    char not in "0123456789abcdef"
                    for char in value.removeprefix("sha256:")
                )
            ):
                raise ValueError(f"cited scope source account {name} is malformed")
        for name in (
            "operation_count",
            "finding_count",
            "residual_count",
            "lowering_diagnostic_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"cited scope source account {name} is invalid")
        if type(self.residual_kinds) is not tuple or any(
            type(kind) is not str or not kind for kind in self.residual_kinds
        ):
            raise ValueError("cited scope source account residual_kinds are malformed")
        if self.residual_count != len(self.residual_kinds):
            raise ValueError(
                "cited scope source account residual count disagrees with kinds"
            )
        if type(self.totality_status) is not str or not self.totality_status:
            raise ValueError("cited scope source account totality_status is required")
        if type(self.complete) is not bool:
            raise TypeError("cited scope source account complete must be bool")
        if self.complete and (
            self.parse_error is not None
            or self.parser_lane != "grammar_owned"
            or self.residual_count
            or self.lowering_diagnostic_count
            or self.totality_status in {"checked_residuals", "check_error"}
        ):
            raise ValueError(
                "cited scope source account cannot claim complete with residuals"
            )

    @classmethod
    def from_projections(
        cls,
        *,
        source_bytes: bytes,
        parser_lane: str,
        parse_error: str | None,
        operation_projections: Iterable[Mapping[str, object]],
        finding_projections: Iterable[Mapping[str, object]],
        residual_kinds: Iterable[str],
        lowering_projections: Iterable[Mapping[str, object]],
        coverage_projection: Mapping[str, object] | None,
        phase_surface_projection: Mapping[str, object] | None,
        totality_status: str,
        complete: bool,
    ) -> "CitedScopeSourceAccount":
        if type(source_bytes) is not bytes:
            raise TypeError("cited scope source account source_bytes must be bytes")

        def _projection_tuple(
            values: Iterable[Mapping[str, object]],
            *,
            name: str,
        ) -> tuple[Mapping[str, object], ...]:
            result = tuple(values)
            if any(not isinstance(value, Mapping) for value in result):
                raise TypeError(f"cited scope source account {name} must be mappings")
            # Hashing performs the strict JSON boundary check.  Keeping the
            # tuple local avoids retaining arbitrary projection objects.
            _canonical_json(list(result))
            return result

        operation_rows = _projection_tuple(
            operation_projections,
            name="operation_projections",
        )
        finding_rows = _projection_tuple(
            finding_projections,
            name="finding_projections",
        )
        lowering_rows = _projection_tuple(
            lowering_projections,
            name="lowering_projections",
        )
        kinds = tuple(residual_kinds)
        if any(type(kind) is not str or not kind for kind in kinds):
            raise TypeError("cited scope source account residual kinds must be strings")
        coverage = (
            None
            if coverage_projection is None
            else dict(coverage_projection)
        )
        surface = (
            None
            if phase_surface_projection is None
            else dict(phase_surface_projection)
        )
        if coverage is not None:
            _canonical_json(coverage)
        if surface is not None:
            _canonical_json(surface)
        return cls(
            source_sha256=_source_digest(source_bytes),
            source_byte_length=len(source_bytes),
            parser_lane=parser_lane,
            parse_error=parse_error,
            operation_root=_plane_root(operation_rows),
            finding_root=_plane_root(finding_rows),
            residual_root=_plane_root(
                {"kinds": list(kinds), "count": len(kinds)}
            ),
            lowering_root=_plane_root(lowering_rows),
            coverage_root=_plane_root(coverage),
            phase_surface_root=_plane_root(surface),
            operation_count=len(operation_rows),
            finding_count=len(finding_rows),
            residual_count=len(kinds),
            lowering_diagnostic_count=len(lowering_rows),
            residual_kinds=kinds,
            totality_status=totality_status,
            complete=complete,
        )

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": self.schema,
            "source_sha256": self.source_sha256,
            "source_byte_length": self.source_byte_length,
            "parser_lane": self.parser_lane,
            "parse_error": self.parse_error,
            "operation_root": self.operation_root,
            "finding_root": self.finding_root,
            "residual_root": self.residual_root,
            "lowering_root": self.lowering_root,
            "coverage_root": self.coverage_root,
            "phase_surface_root": self.phase_surface_root,
            "operation_count": self.operation_count,
            "finding_count": self.finding_count,
            "residual_count": self.residual_count,
            "lowering_diagnostic_count": self.lowering_diagnostic_count,
            "residual_kinds": list(self.residual_kinds),
            "totality_status": self.totality_status,
            "complete": self.complete,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedScopeSourceAccount":
        if type(raw) is not bytes:
            raise TypeError("CitedScopeSourceAccount.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("cited scope source account is not valid UTF-8 JSON") from exc
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "source_sha256",
            "source_byte_length",
            "parser_lane",
            "parse_error",
            "operation_root",
            "finding_root",
            "residual_root",
            "lowering_root",
            "coverage_root",
            "phase_surface_root",
            "operation_count",
            "finding_count",
            "residual_count",
            "lowering_diagnostic_count",
            "residual_kinds",
            "totality_status",
            "complete",
        }:
            raise ValueError("cited scope source account fields do not match schema")
        residual_kinds = decoded["residual_kinds"]
        if not isinstance(residual_kinds, list) or not all(
            type(kind) is str for kind in residual_kinds
        ):
            raise ValueError("cited scope source account residual_kinds are malformed")
        parse_error = decoded["parse_error"]
        if parse_error is not None and not isinstance(parse_error, str):
            raise ValueError("cited scope source account parse_error is malformed")
        if not isinstance(decoded["complete"], bool):
            raise ValueError("cited scope source account complete is malformed")
        try:
            account = cls(
                schema=decoded["schema"],
                source_sha256=decoded["source_sha256"],
                source_byte_length=decoded["source_byte_length"],
                parser_lane=decoded["parser_lane"],
                parse_error=parse_error,
                operation_root=decoded["operation_root"],
                finding_root=decoded["finding_root"],
                residual_root=decoded["residual_root"],
                lowering_root=decoded["lowering_root"],
                coverage_root=decoded["coverage_root"],
                phase_surface_root=decoded["phase_surface_root"],
                operation_count=decoded["operation_count"],
                finding_count=decoded["finding_count"],
                residual_count=decoded["residual_count"],
                lowering_diagnostic_count=decoded["lowering_diagnostic_count"],
                residual_kinds=tuple(residual_kinds),
                totality_status=decoded["totality_status"],
                complete=decoded["complete"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope source account contains invalid fields") from exc
        if account.canonical_bytes() != raw:
            raise ValueError("cited scope source account is not canonically encoded")
        return account

    @property
    def digest(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_wire())).hexdigest()


@dataclass(frozen=True, slots=True)
class CitedScopeQueryProduct:
    """Root-free source/query account for one exact cited-scope projection.

    ``CitedScopeQueryBatch`` is the per-subject conservation receipt, while
    ``CitedScopeProjection`` is the topology-bound validation result.  Keeping
    both beside the detached source artifact gives the shadow lane one typed
    product to compare and retain; it does not turn a query result into replay
    authority and carries no XML root, ``ReplayState``, or callback.
    """

    artifact: CitedVersionScopeArtifact
    projection: CitedScopeProjection
    query_batch: CitedScopeQueryBatch
    source_account: CitedScopeSourceAccount | None = None
    source_account_residual: CitedScopeSourceAccountResidual | None = None

    def __post_init__(self) -> None:
        if type(self.artifact) is not CitedVersionScopeArtifact:
            raise TypeError("cited scope query product requires an exact artifact")
        if type(self.projection) is not CitedScopeProjection:
            raise TypeError("cited scope query product requires an exact projection")
        if type(self.query_batch) is not CitedScopeQueryBatch:
            raise TypeError("cited scope query product requires an exact query batch")
        if self.query_batch.cited_id != self.artifact.cited_id:
            raise ValueError("cited scope query product cited ids disagree")
        if self.query_batch.artifact_digest != self.artifact.digest:
            raise ValueError("cited scope query product artifact digests disagree")
        if self.source_account is not None:
            if self.source_account.source_sha256 != self.artifact.source_sha256:
                raise ValueError("cited scope query product source digests disagree")
        if self.source_account_residual is not None:
            if self.source_account is not None:
                raise ValueError(
                    "cited scope query product cannot carry both source account and residual"
                )
            if self.source_account_residual.source_sha256 != self.artifact.source_sha256:
                raise ValueError(
                    "cited scope query product source-account residual digest disagrees"
                )
        certificate = self.query_batch.dependency_certificate
        if certificate is None:
            if self.projection.topology_digest is not None:
                raise ValueError(
                    "cited scope query product is missing its topology certificate"
                )
        else:
            if certificate.projection_status != self.projection.status:
                raise ValueError(
                    "cited scope query product projection statuses disagree"
                )
            if certificate.topology_digest != self.projection.topology_digest:
                raise ValueError(
                    "cited scope query product topology digests disagree"
                )

    @property
    def scope_map(self) -> dict[str, tuple[str | None, str | None]]:
        """Return admitted rows; callers still decide whether all resolved."""

        return self.query_batch.scope_map

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": "lawvm.fi.cited_scope_query_product.v1",
            "artifact": self.artifact.to_wire(),
            "projection": self.projection.to_wire(),
            "query_batch": self.query_batch.to_wire(),
            "source_account": (
                None if self.source_account is None else self.source_account.to_wire()
            ),
            "source_account_residual": (
                None
                if self.source_account_residual is None
                else self.source_account_residual.to_wire()
            ),
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedScopeQueryProduct":
        if type(raw) is not bytes:
            raise TypeError("CitedScopeQueryProduct.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("cited scope query product is not valid UTF-8 JSON") from exc
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "artifact",
            "projection",
            "query_batch",
            "source_account",
            "source_account_residual",
        }:
            raise ValueError("cited scope query product fields do not match schema")
        if decoded["schema"] != "lawvm.fi.cited_scope_query_product.v1":
            raise ValueError("unsupported cited scope query product schema")
        raw_artifact = decoded["artifact"]
        raw_projection = decoded["projection"]
        raw_batch = decoded["query_batch"]
        raw_account = decoded["source_account"]
        raw_residual = decoded["source_account_residual"]
        if not all(
            isinstance(value, dict)
            for value in (raw_artifact, raw_projection, raw_batch)
        ):
            raise ValueError("cited scope query product nested payload is malformed")
        artifact = CitedVersionScopeArtifact.from_bytes(_canonical_json(raw_artifact))
        projection = CitedScopeProjection.from_wire(raw_projection)
        query_batch = CitedScopeQueryBatch.from_wire(raw_batch)
        source_account: CitedScopeSourceAccount | None
        if raw_account is None:
            source_account = None
        elif isinstance(raw_account, dict):
            source_account = CitedScopeSourceAccount.from_bytes(_canonical_json(raw_account))
        else:
            raise ValueError("cited scope query product source account is malformed")
        source_account_residual: CitedScopeSourceAccountResidual | None
        if raw_residual is None:
            source_account_residual = None
        elif isinstance(raw_residual, dict):
            source_account_residual = CitedScopeSourceAccountResidual.from_bytes(
                _canonical_json(raw_residual)
            )
        else:
            raise ValueError(
                "cited scope query product source-account residual is malformed"
            )
        try:
            product = cls(
                artifact=artifact,
                projection=projection,
                query_batch=query_batch,
                source_account=source_account,
                source_account_residual=source_account_residual,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("cited scope query product contains invalid fields") from exc
        if product.canonical_bytes() != raw:
            raise ValueError("cited scope query product is not canonically encoded")
        return product

    @property
    def digest(self) -> str:
        """Return a stable evidence identity for the complete query account."""
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class CitedScopeQueryProductCodec:
    """Strict detached payload codec for one FI cited-scope query product."""

    payload_schema = "lawvm.fi.cited_scope_query_product.payload.v1"

    def encode(self, value: CitedScopeQueryProduct) -> bytes:
        if not isinstance(value, CitedScopeQueryProduct):
            raise TypeError("cited scope query codec expects CitedScopeQueryProduct")
        return value.canonical_bytes()

    def decode(self, raw: bytes) -> CitedScopeQueryProduct:
        return CitedScopeQueryProduct.from_bytes(raw)

    def validate(self, value: CitedScopeQueryProduct) -> None:
        if not isinstance(value, CitedScopeQueryProduct):
            raise TypeError("cited scope query codec decoded a non-product value")
        if value.artifact.schema != CITED_SCOPE_ARTIFACT_SCHEMA:
            raise ValueError("cited scope query codec artifact schema mismatch")


def project_cited_scope_artifact(
    artifact: CitedVersionScopeArtifact,
    *,
    provision_index: ProvisionIndex,
    topology_digest: CitedScopeTopologyDigest | None = None,
) -> CitedScopeProjection:
    """Validate an artifact against exact current-state topology facts.

    Every fact must resolve to exactly one section path with exactly one chapter
    and a consistent part/chapter pair.  Missing, duplicate, root-level, and
    conflicting facts decline rather than broadening or choosing by iteration
    order.
    """

    if not isinstance(artifact, CitedVersionScopeArtifact):
        raise TypeError("project_cited_scope_artifact expects CitedVersionScopeArtifact")
    if topology_digest is None:
        resolved_topology_digest = cited_scope_topology_digest(provision_index)
    else:
        # The replay-local topology cache supplies this only after deriving it
        # from the exact ``provision_index`` for the current immutable state.
        # Validate the detached identity here; the digest is evidence only and
        # never chooses a path or authorizes replay.
        if type(topology_digest) is not CitedScopeTopologyDigest:
            raise TypeError(
                "cited scope topology_digest must be an exact "
                "CitedScopeTopologyDigest or None"
            )
        if id(provision_index) != topology_digest.provision_index_identity:
            raise ValueError(
                "cited scope topology_digest belongs to a different live index"
            )
        resolved_topology_digest = topology_digest.digest
    if not artifact.complete and not artifact.partial:
        return CitedScopeProjection(
            "declined",
            reason=artifact.declined_reason or "incomplete artifact",
            unresolved_sections=artifact.blocked_sections,
            topology_digest=resolved_topology_digest,
        )

    scopes: dict[str, tuple[str | None, str]] = {}
    unresolved_sections = set(artifact.blocked_sections)
    partial_reason: str | None = None

    def _failure(section: str, reason: str) -> CitedScopeProjection | None:
        nonlocal partial_reason
        unresolved_sections.add(section)
        partial_reason = partial_reason or reason
        return None

    for fact in artifact.facts:
        if fact.section in unresolved_sections:
            continue
        candidates = section_paths_for_label(
            provision_index,
            fact.section,
            target_part=fact.part,
        )
        if len(candidates) != 1:
            failure = _failure(
                fact.section,
                f"section {fact.section!r} is missing or ambiguous in current topology",
            )
            if failure is not None:
                return failure
            continue
        path = candidates[0]
        chapters = tuple(label for kind, label in path if kind == "chapter")
        if len(chapters) != 1:
            failure = _failure(
                fact.section,
                f"section {fact.section!r} does not have one chapter path",
            )
            if failure is not None:
                return failure
            continue
        chapter = _norm_num_token(chapters[0])
        if fact.dependence in {"source_explicit", "source_body_unique"}:
            if fact.dependence == "source_body_unique" and fact.chapter is None:
                failure = _failure(
                    fact.section,
                    f"section {fact.section!r} lacks source-body chapter scope",
                )
                if failure is not None:
                    return failure
                continue
            if fact.chapter is not None and _norm_num_token(fact.chapter) != chapter:
                failure = _failure(
                    fact.section,
                    f"section {fact.section!r} conflicts with source chapter scope",
                )
                if failure is not None:
                    return failure
                continue
            if fact.part is not None and not any(
                kind == "part" and _norm_num_token(label) == _norm_num_token(fact.part)
                for kind, label in path
            ):
                failure = _failure(
                    fact.section,
                    f"section {fact.section!r} conflicts with source part scope",
                )
                if failure is not None:
                    return failure
                continue
        scope = (fact.part, chapter)
        previous = scopes.get(fact.section)
        if previous is not None and previous != scope:
            scopes.pop(fact.section, None)
            unresolved_sections.add(fact.section)
            partial_reason = partial_reason or (
                f"section {fact.section!r} has conflicting scope candidates"
            )
            continue
        scopes[fact.section] = scope
    if not scopes:
        return CitedScopeProjection(
            "declined",
            reason=(
                artifact.declined_reason
                or partial_reason
                or "cited scope artifact has no resolved scopes"
            ),
            unresolved_sections=tuple(sorted(unresolved_sections)),
            topology_digest=resolved_topology_digest,
        )
    if unresolved_sections:
        return CitedScopeProjection(
            "partial",
            scopes=tuple(sorted(scopes.items())),
            reason=(
                artifact.declined_reason
                or partial_reason
                or "cited scope projection has unresolved sections"
            ),
            unresolved_sections=tuple(sorted(unresolved_sections)),
            topology_digest=resolved_topology_digest,
        )
    return CitedScopeProjection(
        "complete",
        scopes=tuple(sorted(scopes.items())),
        topology_digest=resolved_topology_digest,
    )


__all__ = [
    "CITED_SCOPE_ARTIFACT_SCHEMA",
    "CITED_SCOPE_COMPILED_LAYER_ID",
    "CITED_SCOPE_SOURCE_ACCOUNT_SCHEMA",
    "CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA",
    "CitedScopeArtifactCodec",
    "CitedScopeDependencyCertificate",
    "CitedScopeFact",
    "CitedScopeProjection",
    "CitedScopeQueryBatch",
    "CitedScopeQueryProduct",
    "CitedScopeQueryProductCodec",
    "CitedScopeSourceAccount",
    "CitedScopeSourceAccountResidual",
    "CitedScopeQueryRow",
    "CitedScopeTopologyDigest",
    "CitedVersionScopeArtifact",
    "cited_scope_topology_digest",
    "cited_scope_topology_digest_from_entries",
    "project_cited_scope_artifact",
]
