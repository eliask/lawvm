"""Stable, evidence-only identities for semantic comparison events.

An event identity names one comparison observation.  It is deliberately not
an IR/node identity and is never consumed by replay.  The identity is derived
from the work/state coordinate, both semantic root digests, and the typed
event's structural discriminators; it does not use an event ordinal.
"""

from dataclasses import dataclass
import hashlib
import json
from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.semantic.model import SemanticDiffEvent, SemanticPath, SemanticStructureNode

SEMANTIC_EVENT_ID_RULE_ID = "semantic.diff.event_identity.v1"
_SHA256_RE = compile_classifier_regex(
    r"^[0-9a-f]{64}$",
    classifier_id="semantic.event_identity.sha256",
    enable_prefilter=True,
)


@dataclass(frozen=True, slots=True)
class SemanticDiffEventIdentityContext:
    """Stable comparison coordinate for one semantic diff event batch."""

    work_id: str
    state_coordinate: str
    left_root_digest: str
    right_root_digest: str
    # A work may contain repeated, independently compared section roots.  The
    # typed comparison scope keeps identical subtree roots from colliding
    # without introducing an ordinal/positional identity.
    comparison_scope: str = ""

    def __post_init__(self) -> None:
        for field_name in ("work_id", "state_coordinate"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.comparison_scope) is not str:
            raise TypeError("comparison_scope must be text")
        for field_name in ("left_root_digest", "right_root_digest"):
            value = getattr(self, field_name)
            if type(value) is not str or not _SHA256_RE.fullmatch(value):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")


def semantic_structure_digest(node: SemanticStructureNode | None) -> str:
    """Return a canonical digest for a semantic structure root.

    ``None`` is encoded explicitly, so a missing side cannot collide with an
    empty-looking structure.  The digest is a comparison witness only.
    """

    payload = {
        "rule_id": SEMANTIC_EVENT_ID_RULE_ID,
        "root": node.to_dict() if node is not None else None,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def semantic_diff_event_id(
    event: SemanticDiffEvent,
    *,
    context: SemanticDiffEventIdentityContext,
) -> str:
    """Return the stable ID for one typed comparison event.

    The enclosing side-root digests cover the complete comparison scope, but
    they do not distinguish two same-path events inside that scope (for
    example repeated labels with different wording).  Include content
    digests for the event witnesses so those distinct observations get stable
    identities without resorting to an ordinal.  Raw text remains outside
    the identity payload; the digest is only a comparison coordinate.  Oracle
    diagnosis is mutable evidence annotation and stays excluded.  Equal
    repeated observations still share an identity and are retained as
    explicit multiplicity by the projection writer.
    """

    path = (
        event.semantic_path.to_tokens()
        if isinstance(event.semantic_path, SemanticPath)
        else list(event.semantic_path)
    )
    payload: dict[str, Any] = {
        "rule_id": SEMANTIC_EVENT_ID_RULE_ID,
        "work_id": context.work_id,
        "state_coordinate": context.state_coordinate,
        "comparison_scope": context.comparison_scope,
        "left_root_digest": context.left_root_digest,
        "right_root_digest": context.right_root_digest,
        "event": {
            "kind": event.kind,
            "semantic_path": path,
            "match_basis": event.match_basis,
            "unit_kind": event.unit_kind,
            "unit_label": event.unit_label,
            "facet_kind": event.facet_kind,
            "left_text_digest": hashlib.sha256(
                event.left_text.encode("utf-8")
            ).hexdigest(),
            "right_text_digest": hashlib.sha256(
                event.right_text.encode("utf-8")
            ).hexdigest(),
        },
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = (
    "SEMANTIC_EVENT_ID_RULE_ID",
    "SemanticDiffEventIdentityContext",
    "semantic_diff_event_id",
    "semantic_structure_digest",
)
