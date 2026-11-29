"""One-way comparison against official consolidated checkpoints."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import diff_ir_paths
from lawvm.poland.structural_source import (
    PLStructuralIRResult,
    PLStructureFinding,
    PLStructureParseError,
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)
from lawvm.substrate.canonical_json import JsonValue

POLAND_COMPARE_SCHEMA = "lawvm.poland.compare.v1"


class PLComparisonDisposition(StrEnum):
    MATCH = "match"
    DIVERGENCE = "divergence"
    EXPECTED_RESIDUAL = "expected_residual"


class PLCheckpointStructuralDisposition(StrEnum):
    MATCH = "match"
    DIVERGENCE = "divergence"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLCheckpointComparison:
    checkpoint_id: str
    legal_as_of: str
    actual_hash: str
    expected_hash: str
    disposition: PLComparisonDisposition
    differing_paths: tuple[tuple[tuple[str, str], ...], ...]
    rule_id: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "differing_paths", tuple(self.differing_paths))
        if self.replay_authorized:
            raise ValueError("checkpoint comparison cannot authorize replay repair")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": POLAND_COMPARE_SCHEMA,
            "checkpoint_id": self.checkpoint_id,
            "legal_as_of": self.legal_as_of,
            "actual_hash": self.actual_hash,
            "expected_hash": self.expected_hash,
            "disposition": self.disposition.value,
            "differing_paths": [[list(step) for step in path] for path in self.differing_paths],
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def compare_poland_checkpoint(
    actual: IRNode,
    expected: IRNode,
    *,
    checkpoint_id: str,
    legal_as_of: str,
) -> PLCheckpointComparison:
    """Compare trees without feeding the expected tree back into replay."""

    if not isinstance(actual, IRNode) or not isinstance(expected, IRNode):
        raise TypeError("checkpoint comparison expects two IRNode trees")
    actual_hash = structural_subtree_hash(actual)
    expected_hash = structural_subtree_hash(expected)
    if actual_hash == expected_hash:
        disposition = PLComparisonDisposition.MATCH
        differing: tuple[tuple[tuple[str, str], ...], ...] = ()
        rule_id = "POLAND.COMPARE.EXACT_MATCH"
    else:
        disposition = PLComparisonDisposition.DIVERGENCE
        differing = tuple(diff_ir_paths(expected, actual))
        rule_id = "POLAND.COMPARE.CHECKPOINT_DIVERGENCE"
    return PLCheckpointComparison(
        checkpoint_id=checkpoint_id,
        legal_as_of=legal_as_of,
        actual_hash=actual_hash,
        expected_hash=expected_hash,
        disposition=disposition,
        differing_paths=differing,
        rule_id=rule_id,
        )


@dataclass(frozen=True, slots=True)
class PLCheckpointStructuralResidual:
    """A checkpoint structural source that cannot be compared exactly."""

    checkpoint_id: str
    structure_locator: str
    rule_id: str
    reason: str
    snippet: str = ""
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.checkpoint_id or not self.structure_locator or not self.rule_id or not self.reason:
            raise ValueError("checkpoint structural residual identity fields are required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])
        if self.replay_authorized:
            raise ValueError("checkpoint structural residual cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_structural_residual.v1",
            "checkpoint_id": self.checkpoint_id,
            "structure_locator": self.structure_locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointStructuralComparison:
    """One-way exact comparison against a parsed checkpoint structure."""

    checkpoint_id: str
    legal_as_of: str
    structure_locator: str
    source_digest: str
    disposition: PLCheckpointStructuralDisposition
    comparison: PLCheckpointComparison | None = None
    findings: tuple[PLStructureFinding, ...] = ()
    residual: PLCheckpointStructuralResidual | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.checkpoint_id or not self.structure_locator:
            raise ValueError("checkpoint structural comparison identity is required")
        object.__setattr__(self, "findings", tuple(self.findings))
        if (self.comparison is None) == (self.residual is None):
            raise ValueError("checkpoint structural comparison must carry exactly one outcome")
        expected = (
            PLCheckpointStructuralDisposition.RESIDUAL
            if self.residual is not None
            else (
                PLCheckpointStructuralDisposition.MATCH
                if self.comparison is not None
                and self.comparison.disposition is PLComparisonDisposition.MATCH
                else PLCheckpointStructuralDisposition.DIVERGENCE
            )
        )
        if self.disposition is not expected:
            raise ValueError("checkpoint structural disposition does not match its outcome")
        if self.replay_authorized:
            raise ValueError("checkpoint structural comparison cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_structural_comparison.v1",
            "checkpoint_id": self.checkpoint_id,
            "legal_as_of": self.legal_as_of,
            "structure_locator": self.structure_locator,
            "source_digest": self.source_digest,
            "disposition": self.disposition.value,
            "comparison": self.comparison.to_jsonable() if self.comparison is not None else None,
            "findings": [finding.to_jsonable() for finding in self.findings],
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


class PLCheckpointStructureArchive(Protocol):
    def get(self, locator: str) -> bytes | None:
        """Return one exact archived structure manifestation, if present."""


def _structural_residual(
    *,
    checkpoint_id: str,
    legal_as_of: str,
    structure_locator: str,
    rule_id: str,
    reason: str,
    snippet: str = "",
    source_digest: str = "",
    findings: tuple[PLStructureFinding, ...] = (),
) -> PLCheckpointStructuralComparison:
    residual = PLCheckpointStructuralResidual(
        checkpoint_id=checkpoint_id,
        structure_locator=structure_locator,
        rule_id=rule_id,
        reason=reason,
        snippet=snippet,
    )
    return PLCheckpointStructuralComparison(
        checkpoint_id=checkpoint_id,
        legal_as_of=legal_as_of,
        structure_locator=structure_locator,
        source_digest=source_digest,
        findings=findings,
        disposition=PLCheckpointStructuralDisposition.RESIDUAL,
        residual=residual,
    )


def compare_poland_checkpoint_structural(
    actual: IRNode,
    *,
    checkpoint_id: str,
    legal_as_of: str,
    publication_id: str,
    structure_locator: str,
    structure_bytes: bytes | None,
    html_bytes: bytes | None = None,
    flatten_presentation_wrappers: bool = False,
) -> PLCheckpointStructuralComparison:
    """Parse and compare one explicit checkpoint structure manifestation.

    This adapter owns no source selection: callers must provide the exact
    checkpoint structure locator and bytes from an already-accounted archive.
    A missing or malformed structure stays a residual; an official
    consolidated checkpoint never repairs the actual replay tree.
    """

    if not isinstance(actual, IRNode):
        raise TypeError("checkpoint structural comparison expects an IRNode actual tree")
    if not checkpoint_id or not legal_as_of or not publication_id or not structure_locator:
        raise ValueError("checkpoint structural comparison requires source identity and legal_as_of")
    if structure_bytes is None:
        return _structural_residual(
            checkpoint_id=checkpoint_id,
            legal_as_of=legal_as_of,
            structure_locator=structure_locator,
            rule_id="POLAND.CHECKPOINT.STRUCTURE_BYTES_MISSING",
            reason="checkpoint has no archived structure manifestation; exact tree comparison is unresolved",
            snippet=structure_locator,
        )
    try:
        document = parse_poland_structure_bytes(
            structure_bytes,
            publication_id=publication_id,
            structure_locator=structure_locator,
            html_bytes=html_bytes,
        )
        expected: PLStructuralIRResult = build_poland_structural_ir(
            document,
            flatten_presentation_wrappers=flatten_presentation_wrappers,
        )
    except PLStructureParseError as exc:
        return _structural_residual(
            checkpoint_id=checkpoint_id,
            legal_as_of=legal_as_of,
            structure_locator=structure_locator,
            rule_id=exc.rule_id,
            reason=exc.reason,
            snippet=exc.snippet,
        )
    if ambiguous := document.ambiguous_html_units:
        return _structural_residual(
            checkpoint_id=checkpoint_id, legal_as_of=legal_as_of, structure_locator=structure_locator,
            rule_id=ambiguous[0].rule_id, reason=ambiguous[0].reason, snippet=ambiguous[0].snippet,
            source_digest=expected.source_digest, findings=expected.findings,
        )
    comparison = compare_poland_checkpoint(
        actual,
        expected.root,
        checkpoint_id=checkpoint_id,
        legal_as_of=legal_as_of,
    )
    disposition = (
        PLCheckpointStructuralDisposition.MATCH
        if comparison.disposition is PLComparisonDisposition.MATCH
        else PLCheckpointStructuralDisposition.DIVERGENCE
    )
    return PLCheckpointStructuralComparison(
        checkpoint_id=checkpoint_id,
        legal_as_of=legal_as_of,
        structure_locator=structure_locator,
        source_digest=expected.source_digest,
        disposition=disposition,
        comparison=comparison,
        findings=expected.findings,
    )


def compare_poland_checkpoint_structural_archive(
    actual: IRNode,
    archive: PLCheckpointStructureArchive,
    *,
    checkpoint_id: str,
    legal_as_of: str,
    publication_id: str,
    structure_locator: str,
    html_locator: str = "",
    flatten_presentation_wrappers: bool = False,
) -> PLCheckpointStructuralComparison:
    """Compare against one explicitly addressed archived structure pair."""

    structure_bytes = archive.get(structure_locator)
    html_bytes = archive.get(html_locator) if html_locator else None
    return compare_poland_checkpoint_structural(
        actual,
        checkpoint_id=checkpoint_id,
        legal_as_of=legal_as_of,
        publication_id=publication_id,
        structure_locator=structure_locator,
        structure_bytes=structure_bytes,
        html_bytes=html_bytes,
        flatten_presentation_wrappers=flatten_presentation_wrappers,
    )


def compare_poland_checkpoint_structural_farchive(
    actual: IRNode,
    archive_path: Path,
    *,
    checkpoint_id: str,
    legal_as_of: str,
    publication_id: str,
    structure_locator: str,
    html_locator: str = "",
    flatten_presentation_wrappers: bool = False,
) -> PLCheckpointStructuralComparison:
    """Run the explicit structural comparison against a read-only Farchive."""

    from farchive import Farchive

    with Farchive(archive_path, readonly=True) as archive:
        return compare_poland_checkpoint_structural_archive(
            actual,
            archive,
            checkpoint_id=checkpoint_id,
            legal_as_of=legal_as_of,
            publication_id=publication_id,
            structure_locator=structure_locator,
            html_locator=html_locator,
            flatten_presentation_wrappers=flatten_presentation_wrappers,
        )


__all__ = [
    "PLCheckpointComparison",
    "PLCheckpointStructuralComparison",
    "PLCheckpointStructuralDisposition",
    "PLCheckpointStructuralResidual",
    "PLCheckpointStructureArchive",
    "PLComparisonDisposition",
    "POLAND_COMPARE_SCHEMA",
    "compare_poland_checkpoint",
    "compare_poland_checkpoint_structural",
    "compare_poland_checkpoint_structural_archive",
    "compare_poland_checkpoint_structural_farchive",
]
