"""Non-authorizing replay audit over a verified Swiss source-complete fixture.

The audit is deliberately stricter than a parser census: it starts from every
graph target label in the fixture, carries blocked labels as rows, and only
counts a group in the comparison denominator after source-bound three-language
admission and all expression-local dry-runs succeed.  A divergent observed
after-state is an error; a blocked source/parser/admission row is a typed
frontier residual, never silently omitted from the denominator account.

An exact or divergent row is a target-subtree comparison.  It is not enacted
continuity and it is not in-force law.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import ClassVar, Protocol

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.mutation_boundary import tree_path_from_legal_address
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.tree_ops import resolve
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.agreement import (
    CHAgreementRelation,
)
from lawvm.switzerland.alignment import build_alignment
from lawvm.switzerland.amendment_surface import (
    CHCandidateDisposition,
    CHLanguageOperationCandidate,
    CHLanguageSurfaceAccount,
)
from lawvm.switzerland.cross_language_admission import (
    CHAdmissionDisposition,
    CHSourceBoundAdmissionRequest,
    admit_source_bound_cross_language,
)
from lawvm.switzerland.dry_run import CHExpressionState
from lawvm.switzerland.effect_terminal_account import CHEffectTerminalStatus
from lawvm.switzerland.expected_expression import evaluate_swiss_expression
from lawvm.switzerland.fixture_manifest import verify_fixture_manifest
from lawvm.switzerland.identity import adapt_work_ref
from lawvm.switzerland.lowering import lower_admitted_operation
from lawvm.switzerland.payload_surface import payload_rebased_to_current_article
from lawvm.switzerland.parsers.de import parse_de_document
from lawvm.switzerland.parsers.fr import parse_fr_document
from lawvm.switzerland.parsers.it import parse_it_document
from lawvm.switzerland.parsers._common import paragraph_range_labels
from lawvm.switzerland.replay import dry_run_admitted_operations
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnit, CHSourceUnitKind
from lawvm.switzerland.sources import CHImpactWitness
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHLanguage,
    CHTransitionBundle,
)
from lawvm.switzerland.source_dossier import CHSourceDossier
from lawvm.switzerland.source_units import CHAddressResolutionStatus, CHSourceUnitIndex

class CHReplayAuditArchive(Protocol):
    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None: ...


class CHReplayAuditStatus(StrEnum):
    """Target-subtree comparison. Not enacted continuity and not in-force law."""

    COMPARED_EXACT = "compared_exact"
    COMPARED_DIVERGENT = "compared_divergent"
    BLOCKED_SOURCE = "blocked_source"
    BLOCKED_TARGET = "blocked_target"
    BLOCKED_PARSER = "blocked_parser"
    BLOCKED_ADMISSION = "blocked_admission"
    BLOCKED_REPLAY = "blocked_replay"


@dataclass(frozen=True, slots=True)
class _CHSourceEventLevelWitness:
    """Source-order witness for one candidate's owning AKN level."""

    event_id: str
    level_key: str
    level_source_order: int
    event_source_order: int


@dataclass(frozen=True, slots=True)
class CHReplayTargetAgreement:
    """Target-local observed/replayed comparison for one language lane.

    A transition bundle can carry many independent impacts.  Comparing one
    operation's full expression root to the post-bundle root would charge the
    operation for unrelated, still-blocked impacts.  This carrier names the
    exact target subtree whose source state the operation owns; an absent root
    on both sides is an exact whole-node repeal witness.
    """

    expression_id: str
    target_label: str
    observed_target_root: str | None
    replayed_target_root: str | None
    relation: CHAgreementRelation
    residual_ids: tuple[str, ...] = ()
    comparison_rule_ids: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.expression_id.strip() or not self.target_label.strip():
            raise ValueError("target agreement subject is required")
        if not isinstance(self.relation, CHAgreementRelation):
            raise TypeError("target agreement relation must be CHAgreementRelation")
        if len(set(self.residual_ids)) != len(self.residual_ids):
            raise ValueError("target agreement residual IDs must be unique")
        if len(set(self.comparison_rule_ids)) != len(self.comparison_rule_ids):
            raise ValueError("target agreement comparison rule IDs must be unique")

    @classmethod
    def compare(
        cls,
        *,
        expression_id: str,
        target_label: str,
        observed_target_root: str | None,
        replayed_target_root: str | None,
        comparison_rule_ids: tuple[str, ...] = (),
    ) -> "CHReplayTargetAgreement":
        relation = (
            CHAgreementRelation.EXACT
            if observed_target_root == replayed_target_root
            else CHAgreementRelation.DIVERGENT
        )
        residual_ids = (
            ()
            if relation is CHAgreementRelation.EXACT
            else (f"ch.replay_audit.target_agreement:{target_label}:{relation.value}",)
        )
        return cls(
            expression_id,
            target_label,
            observed_target_root,
            replayed_target_root,
            relation,
            residual_ids,
            tuple(sorted(set(comparison_rule_ids))),
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "expression_id": self.expression_id,
            "target_label": self.target_label,
            "scope": "target_subtree",
            "observed_target_root": self.observed_target_root,
            "replayed_target_root": self.replayed_target_root,
            "relation": self.relation.value,
            "residual_ids": list(self.residual_ids),
            "comparison_rule_ids": list(self.comparison_rule_ids),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHReplayAuditRow:
    """One graph-target group, including its terminal residual account."""

    transition_id: str
    target_label: str
    impact_ids: tuple[str, ...]
    status: CHReplayAuditStatus
    residual_ids: tuple[str, ...] = ()
    agreements: tuple[CHReplayTargetAgreement, ...] = ()
    operation_ids: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.transition_id.strip() or not self.target_label.strip():
            raise ValueError("replay audit row subject is required")
        if not self.impact_ids or len(set(self.impact_ids)) != len(self.impact_ids):
            raise ValueError("replay audit row requires unique impact IDs")
        if not isinstance(self.status, CHReplayAuditStatus):
            raise TypeError("replay audit row status must be CHReplayAuditStatus")
        if len(set(self.residual_ids)) != len(self.residual_ids):
            raise ValueError("replay audit residual IDs must be unique")
        if len(set(self.operation_ids)) != len(self.operation_ids):
            raise ValueError("replay audit operation IDs must be unique")

    @property
    def replayable(self) -> bool:
        return self.status in {
            CHReplayAuditStatus.COMPARED_EXACT,
            CHReplayAuditStatus.COMPARED_DIVERGENT,
        }

    @property
    def error(self) -> bool:
        return self.status is CHReplayAuditStatus.COMPARED_DIVERGENT

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.replay_audit_row.v1",
            "transition_id": self.transition_id,
            "target_label": self.target_label,
            "impact_ids": list(self.impact_ids),
            "status": self.status.value,
            "replayable": self.replayable,
            "error": self.error,
            "residual_ids": list(self.residual_ids),
            "agreements": [
                {
                    **agreement.to_jsonable(),
                }
                for agreement in self.agreements
            ],
            "operation_ids": list(self.operation_ids),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHReplayAuditReport:
    """Complete target-label account and replay error-rate evidence."""

    fixture_id: str
    transition_id: str
    target_group_count: int
    replayable_group_count: int
    error_group_count: int
    blocked_group_count: int
    rows: tuple[CHReplayAuditRow, ...]
    residual_ids: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.fixture_id.strip() or not self.transition_id.strip():
            raise ValueError("replay audit report identity is required")
        if self.target_group_count != len(self.rows):
            raise ValueError("replay audit target count must cover every row")
        if self.replayable_group_count != sum(row.replayable for row in self.rows):
            raise ValueError("replayable count is not derived from rows")
        if self.error_group_count != sum(row.error for row in self.rows):
            raise ValueError("error count is not derived from rows")
        if self.blocked_group_count != sum(not row.replayable for row in self.rows):
            raise ValueError("blocked count is not derived from rows")
        if len({row.target_label for row in self.rows}) != len(self.rows):
            raise ValueError("replay audit target labels must be unique")

    @property
    def error_rate(self) -> float | None:
        """Observed replay error rate over the maximally replayable groups."""

        if self.replayable_group_count == 0:
            return None
        return self.error_group_count / self.replayable_group_count

    @property
    def zero_error_replayable(self) -> bool:
        return self.replayable_group_count > 0 and self.error_group_count == 0

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.replay_audit_report.v1",
            "fixture_id": self.fixture_id,
            "transition_id": self.transition_id,
            "target_group_count": self.target_group_count,
            "replayable_group_count": self.replayable_group_count,
            "error_group_count": self.error_group_count,
            "blocked_group_count": self.blocked_group_count,
            # Canonical JSON intentionally excludes floats.  Preserve the
            # exact rate as a reduced integer fraction in the evidence
            # projection; callers still have ``error_rate`` as a Python
            # measurement for calculations.
            "error_rate": (
                None
                if self.error_rate is None
                else f"{self.error_group_count}/{self.replayable_group_count}"
            ),
            "zero_error_replayable": self.zero_error_replayable,
            "rows": [row.to_jsonable() for row in self.rows],
            "residual_ids": list(self.residual_ids),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


_PARSERS = {
    CHLanguage.DE: parse_de_document,
    CHLanguage.FR: parse_fr_document,
    CHLanguage.IT: parse_it_document,
}


def _document_by_artifact(
    dossier: CHSourceDossier,
    artifact: CHArtifactWitness,
) -> CHSourceDocument | None:
    matches = tuple(
        item.document
        for item in dossier.artifacts
        if item.record.artifact_id == artifact.artifact_id and item.document is not None
    )
    if len(matches) > 1:
        raise ValueError(f"ch.replay_audit.document_ambiguous:{artifact.artifact_id}")
    return matches[0] if matches else None


def _artifact_by_language(
    artifacts: tuple[CHArtifactWitness, ...],
    *,
    language: CHLanguage,
    role: CHArtifactRole,
) -> CHArtifactWitness | None:
    matches = tuple(
        artifact
        for artifact in artifacts
        if artifact.language is language and artifact.artifact_role is role
    )
    if len(matches) > 1:
        raise ValueError(f"ch.replay_audit.artifact_ambiguous:{language.value}:{role.value}")
    return matches[0] if matches else None


def _row(
    bundle: CHTransitionBundle,
    label: str,
    impact_ids: tuple[str, ...],
    status: CHReplayAuditStatus,
    *residual_ids: str,
    agreements: tuple[CHReplayTargetAgreement, ...] = (),
    operation_ids: tuple[str, ...] = (),
) -> CHReplayAuditRow:
    return CHReplayAuditRow(
        transition_id=bundle.key.transition_id,
        target_label=label,
        impact_ids=impact_ids,
        status=status,
        residual_ids=tuple(sorted(set(residual_ids))),
        agreements=agreements,
        operation_ids=operation_ids,
    )


_EDITORIAL_METADATA_RULE_ID = "ch.replay_audit.editorial_metadata_only.v1"
_REPEAL_MARKER_RULE_ID = "ch.replay_audit.repeal_marker_shape.v1"
_REPEALED_PARAGRAPH_RANGE_RULE_ID = "ch.replay_audit.repealed_paragraph_range_marker.v1"
_REPEALED_SECTION_RULE_ID = "ch.replay_audit.repealed_section_marker.v1"
_EDITORIAL_ONLY_SECTION_RULE_ID = "ch.replay_audit.editorial_only_section.v1"
_TARGET_MIGRATION_RULE_ID = "ch.replay_audit.target_migration_unowned.v1"
_TARGET_PATH_WHITESPACE_RULE_ID = "ch.replay_audit.target_path_whitespace_normalized.v1"
_INSERT_TARGET_ABSENT_RULE_ID = "ch.replay_audit.insert_target_absent_before.v1"
_INSERT_PARENT_EDITORIAL_RULE_ID = "ch.replay_audit.insert_parent_editorial_metadata.v1"
_INSERT_ARTICLE_NUM_RULE_ID = "ch.replay_audit.inserted_article_num_editorial.v1"
_SECTION_REBIRTH_RULE_ID = "ch.replay_audit.section_rebirth_compound_insert.v1"
_TEXT_BOUNDARY_WHITESPACE_RULE_ID = "ch.replay_audit.text_boundary_whitespace_normalized.v1"
_EDITORIAL_ITEM_LABEL_RULE_ID = "ch.replay_audit.editorial_item_label_metadata.v1"
_LANGUAGE_LOCAL_UNCHANGED_RULE_ID = "ch.replay_audit.language_local_unchanged.v1"
_EDITORIAL_METADATA_MARKERS = (
    "fassung gemäss",
    "fassung gemäß",
    "nouvelle teneur",
    "nouvelle version",
    "nuovo testo",
    "nuovo tenore",
    "eingefügt durch",
    "introduit par",
    "introduite par",
    "introdotto dall",
    "introdotta dalla",
    "aufgehoben",
    "abrogé",
    "abrogato",
    "abrogati",
    "in kraft seit",
    "en vigueur depuis",
    "in vigore dal",
)
_EDITORIAL_ITEM_LABEL_MARKERS = (
    "fassung gemäss",
    "fassung gemäß",
    "nouvelle teneur",
    "nouvelle version",
    "nuovo testo",
    "nuovo tenore",
)
_REPEAL_MARKER_TEXTS = frozenset(
    {"…", "...", "aufgehoben", "abrogé", "abrogato", "abrogati"}
)


def _editorial_metadata_block(node: IRNode) -> bool:
    """Classify CC-only amendment-history blocks for comparison projection.

    This is an adjudication projection, not a parser or replay predicate. It
    removes only a typed ``block`` whose descendant text carries a known
    source-history marker; operative paragraph/content nodes remain intact.
    """

    if node.kind.value != "block":
        return False
    text = " ".join(
        current.text.strip()
        for current in (node, *node.children)
        if current.text.strip()
    ).casefold()
    return any(marker in text for marker in _EDITORIAL_METADATA_MARKERS)


def _project_item_label(node: IRNode, comparison_rules: set[str]) -> str | None:
    """Strip only a known publisher-history suffix from an item label.

    Consolidated Fedlex trees sometimes append the amendment history to the
    label itself (for example ``o. Fassung gemäss ...``), while the source
    payload and replay IR retain the legal label ``o.``.  This is an
    adjudication projection: it is intentionally limited to ``item`` labels,
    requires a known history marker after a whitespace boundary, and requires
    the surviving label to end in normal item punctuation.  It never changes
    the parsed tree or grants replay authority.
    """

    label = node.label
    if node.kind.value != "item" or label is None:
        return label
    folded = label.casefold()
    for marker in _EDITORIAL_ITEM_LABEL_MARKERS:
        marker_start = folded.find(marker)
        if marker_start <= 0 or not label[:marker_start].endswith(tuple(" \t")):
            continue
        prefix = label[:marker_start].rstrip()
        if not prefix or prefix[-1] not in ".)":
            continue
        comparison_rules.add(_EDITORIAL_ITEM_LABEL_RULE_ID)
        return prefix
    return label


def _repeal_marker_shape(node: IRNode) -> bool:
    """Recognize only the typed AKN paragraph repeal-marker shapes.

    CC commonly renders a repealed paragraph as an ellipsis while OC quotes
    the language marker (``Aufgehoben``/``Abrogé``/``Abrogato``).  This helper
    is used solely by the comparison projection; it never creates or changes
    a replay operation.
    """

    if node.kind.value != "p":
        return False
    texts: list[str] = []

    def collect(current: IRNode) -> None:
        if current.text.strip():
            texts.append(current.text.strip().casefold())
        for child in current.children:
            collect(child)

    collect(node)
    return any(text in _REPEAL_MARKER_TEXTS for text in texts)


def _repealed_paragraph_range_marker(node: IRNode) -> bool:
    """Recognize one source-shaped paragraph-range repeal marker.

    This is deliberately narrower than ``_repeal_marker_shape``: only a
    direct article paragraph with a finite numeric range label and one marker
    paragraph (optionally carrying editorial metadata blocks) is projected as
    absent.  Substantive or structurally mixed content remains visible.
    """

    if node.kind.value != "paragraph" or node.label is None:
        return False
    if not paragraph_range_labels(node.label):
        return False
    content_children = tuple(child for child in node.children if child.kind.value != "num")
    if len(content_children) != 1 or content_children[0].kind.value != "content":
        return False
    content = content_children[0]
    if len(content.children) != 1:
        return False
    marker = content.children[0]
    if marker.kind.value != "p" or marker.text.strip().casefold() not in _REPEAL_MARKER_TEXTS:
        return False
    return all(
        child.kind.value == "block" and _editorial_metadata_block(child)
        for child in marker.children
    )


def _section_editorial_only(node: IRNode) -> tuple[bool, bool]:
    """Return ``(only_editorial, has_repeal_word)`` for a section root.

    Fedlex keeps a repealed article in the consolidated tree as a labelled
    ``section`` whose only payload is the ``num`` witness and an editorial
    amendment-history block.  The legal replay operation removes that target
    node, so the comparison projection treats this *source-shaped* node as an
    absent subtree.  The helper is intentionally root-only and compare-only:
    it never authorizes a repeal and never scans a prose payload.
    """

    if node.kind.value != "section" or not node.children:
        return False, False

    def descendant_text(current: IRNode) -> str:
        parts = [current.text.strip().casefold()] if current.text.strip() else []
        parts.extend(descendant_text(child) for child in current.children)
        return " ".join(part for part in parts if part)

    marker_text = descendant_text(node)
    repeal_words = ("aufgehoben", "abrogé", "abrogato")
    has_repeal_word = any(word in marker_text for word in repeal_words)

    def num_is_metadata_only(current: IRNode) -> bool:
        for child in current.children:
            if child.kind.value == "block":
                if not _editorial_metadata_block(child):
                    return False
                continue
            if child.kind.value not in {"i", "hcontainer"}:
                return False
            if not num_is_metadata_only(child):
                return False
        return True

    saw_metadata_block = False
    for child in node.children:
        if child.kind.value == "num":
            if not num_is_metadata_only(child):
                return False, has_repeal_word
            saw_metadata_block = saw_metadata_block or any(
                descendant.kind.value == "block" and _editorial_metadata_block(descendant)
                for descendant in child.children
            )
            continue
        if child.kind.value == "block" and _editorial_metadata_block(child):
            saw_metadata_block = True
            continue
        return False, has_repeal_word
    return saw_metadata_block, has_repeal_word


def _repealed_section_marker(node: IRNode) -> bool:
    """Recognize a section rendered as article-number plus repeal metadata."""

    only_editorial, has_repeal_word = _section_editorial_only(node)
    return only_editorial and has_repeal_word


def _editorial_only_section_marker(node: IRNode) -> bool:
    """Recognize an empty section whose only remaining node is history text."""

    only_editorial, has_repeal_word = _section_editorial_only(node)
    return only_editorial and not has_repeal_word


def _target_projection(
    root: IRNode,
    address: LegalAddress,
    *,
    omit_inserted_article_num: bool = False,
) -> tuple[str | None, tuple[str, ...]]:
    """Project one target subtree for source-vs-replay agreement only.

    A quoted whole-article insertion owns the article body and heading but
    not the consolidated publisher's ``num`` history witness.  Callers may
    request omission of that one editorial child after the source-bound
    insertion proof has established the target was absent before.
    """

    node = resolve(root, tree_path_from_legal_address(address))
    if node is None:
        return None, ()
    comparison_rules: set[str] = set()

    if _repealed_section_marker(node):
        comparison_rules.add(_REPEALED_SECTION_RULE_ID)
        return None, tuple(sorted(comparison_rules))
    if _editorial_only_section_marker(node):
        comparison_rules.add(_EDITORIAL_ONLY_SECTION_RULE_ID)
        return None, tuple(sorted(comparison_rules))

    def projection_text(text: str) -> str:
        normalized = text.strip()
        if normalized != text:
            comparison_rules.add(_TEXT_BOUNDARY_WHITESPACE_RULE_ID)
        return normalized

    def projection(current: IRNode) -> dict[str, object]:
        children: list[dict[str, object]] = []
        for child in current.children:
            if (
                omit_inserted_article_num
                and current is node
                and current.kind.value == "section"
                and child.kind.value == "num"
            ):
                comparison_rules.add(_INSERT_ARTICLE_NUM_RULE_ID)
                continue
            if current.kind.value == "section" and _repealed_paragraph_range_marker(child):
                comparison_rules.add(_REPEALED_PARAGRAPH_RANGE_RULE_ID)
                continue
            if _editorial_metadata_block(child):
                comparison_rules.add(_EDITORIAL_METADATA_RULE_ID)
                continue
            children.append(projection(child))
        projected_label = _project_item_label(current, comparison_rules)
        if _repeal_marker_shape(current):
            comparison_rules.add(_REPEAL_MARKER_RULE_ID)
            return {
                "kind": current.kind.value,
                "label": projected_label,
                "text": "<repealed>",
                "children": [],
            }
        return {
            "kind": current.kind.value,
            "label": projected_label,
            # AKN block wrappers are source-formatting containers and are
            # text-free in the governed IR registry; whitespace must not make
            # a legal subtree diverge.
            "text": "" if current.kind.value == "block" else projection_text(current.text),
            "children": children,
        }

    return leaf_hash("ch.replay_audit.legal_subtree.v1", projection(node)), tuple(sorted(comparison_rules))


def _canonical_address_path(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    """Canonicalize only source-label whitespace for migration comparison."""

    return tuple((kind, " ".join(label.split())) for kind, label in address.path)


def _canonical_insert_parent_path(
    address: LegalAddress,
) -> tuple[tuple[str, str], ...]:
    """Strip one known publisher-history suffix from an insertion parent."""

    canonical: list[tuple[str, str]] = []
    for kind, label in address.path:
        normalized = " ".join(label.split())
        folded = normalized.casefold()
        for marker in _EDITORIAL_METADATA_MARKERS:
            marker_start = folded.find(marker)
            if marker_start > 0 and normalized[:marker_start].endswith((" ", "\u00a0")):
                normalized = normalized[:marker_start].rstrip()
                break
        canonical.append((kind, normalized))
    return tuple(canonical)


def _target_fingerprint(root: IRNode, address: LegalAddress) -> str | None:
    """Fingerprint one legal target subtree while ignoring source provenance attrs."""

    fingerprint, _rules = _target_projection(root, address)
    return fingerprint


def _language_local_candidate(account: CHLanguageSurfaceAccount) -> CHLanguageOperationCandidate | None:
    """Return one explicit language-local no-op candidate, if present."""

    if account.conservation_residual_ids or len(account.candidates) != 1:
        return None
    candidate = account.candidates[0]
    if candidate.disposition is not CHCandidateDisposition.LANGUAGE_LOCAL:
        return None
    if candidate.action is not None or candidate.payload is not None:
        raise ValueError("ch.replay_audit.language_local_candidate_not_noop")
    if len(candidate.target_candidates) != 1:
        raise ValueError("ch.replay_audit.language_local_target_ambiguous")
    return candidate


def _section_rebirth_candidate(
    account: CHLanguageSurfaceAccount,
) -> CHLanguageOperationCandidate | None:
    """Return one ready compound section-rebirth candidate, if proven."""

    if account.conservation_residual_ids or len(account.ready_candidates) != 1:
        return None
    candidate = account.ready_candidates[0]
    if candidate.payload is None or candidate.payload.write_target is None:
        return None
    if "ch.payload.section_rebirth.compound_insert.v1" not in candidate.payload.normalization_rule_ids:
        return None
    if candidate.action is not StructuralAction.INSERT:
        return None
    return candidate


def _audit_language_scoped_group(
    *,
    bundle: CHTransitionBundle,
    dossier: CHSourceDossier,
    label: str,
    impact: CHImpactWitness,
    impact_ids: tuple[str, ...],
    accounts: tuple[CHLanguageSurfaceAccount, ...],
    source_documents: dict[CHLanguage, CHSourceDocument],
    before_documents: dict[CHLanguage, CHSourceDocument],
    after_documents: dict[CHLanguage, CHSourceDocument],
    addresses: dict[CHLanguage, LegalAddress],
    after_addresses: dict[CHLanguage, LegalAddress],
    address_comparison_rules: dict[CHLanguage, tuple[str, ...]],
) -> CHReplayAuditRow:
    """Audit a source-explicit subset-language effect without majority voting.

    A language-local source marker is an accepted typed no-op for that
    expression.  The remaining language candidates still pass the normal
    source-bound admission/dry-run seam, but only over their exact active
    language set.  Every inactive expression is compared before→after and
    must remain unchanged; otherwise this path blocks rather than inferring a
    missing operation.
    """

    by_language = {
        CHLanguage(account.expression.language.value): account
        for account in accounts
    }
    local_languages = tuple(
        language
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        if language in by_language and _language_local_candidate(by_language[language]) is not None
    )
    active_languages = tuple(
        language
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        if language in by_language and len(by_language[language].ready_candidates) == 1
    )
    if not active_languages or set(local_languages) | set(active_languages) != set(by_language):
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_PARSER,
            "ch.replay_audit.language_local_subset_unresolved",
        )
    active_accounts = tuple(by_language[language] for language in active_languages)
    alignment = build_alignment(
        active_accounts,
        work_id=adapt_work_ref(impact.target_work_uri).canonical_id,
        legal_time_scope=impact.impact_date.isoformat(),
        required_languages=active_languages,
    )
    policy_results = tuple(
        evaluate_swiss_expression(
            work_id=account.expression.work.canonical_id,
            work_kind=account.expression.work.work_kind,
            work_subkind=None,
            work_date=impact.impact_date,
            expression_role="authentic_enacted_text",
            language=account.expression.language,
            source_presence_status="present",
            strict=False,
        )
        for account in active_accounts
    )
    admission = admit_source_bound_cross_language(
        CHSourceBoundAdmissionRequest(
            dossier=dossier,
            accounts=active_accounts,
            alignment=alignment,
            impact_id=impact.impact_id,
            policy_results=policy_results,
            required_languages=active_languages,
        )
    )
    if admission.disposition is not CHAdmissionDisposition.ADMITTED or admission.occurrence is None:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            *admission.blocking_reasons,
        )
    lowered = lower_admitted_operation(admission)
    initial_states = tuple(
        CHExpressionState.from_root(
            account.expression,
            before_documents[language].to_ir_node(),
        )
        for language, account in zip(active_languages, active_accounts, strict=True)
    )
    replay = dry_run_admitted_operations(initial_states, lowered, effect_date=impact.impact_date)
    if not replay.clean:
        residuals = tuple(
            sorted(
                set(replay.residual_ids)
                | {
                    row.reason
                    for row in replay.terminal_account.rows
                    if row.status is not CHEffectTerminalStatus.APPLIED
                }
            )
        )
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_REPLAY,
            *residuals,
            operation_ids=tuple(item.operation.op_id for item in lowered),
        )
    replayed_by_expression = {state.expression.derived_id(): state for state in replay.expression_states}
    agreements: list[CHReplayTargetAgreement] = []
    for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
        account = by_language[language]
        inserted_target = any(
            rule_id in address_comparison_rules.get(language, ())
            for rule_id in (_INSERT_TARGET_ABSENT_RULE_ID, _SECTION_REBIRTH_RULE_ID)
        )
        observed_root, observed_rules = _target_projection(
            after_documents[language].to_ir_node(),
            after_addresses[language],
            omit_inserted_article_num=inserted_target,
        )
        if language in local_languages:
            replayed_root, replayed_rules = _target_projection(
                before_documents[language].to_ir_node(),
                addresses[language],
                omit_inserted_article_num=inserted_target,
            )
            comparison_rules = (
                set(observed_rules)
                | set(replayed_rules)
                | set(address_comparison_rules.get(language, ()))
                | {_LANGUAGE_LOCAL_UNCHANGED_RULE_ID}
            )
        else:
            replayed = replayed_by_expression.get(account.expression.derived_id())
            if replayed is None:
                return _row(
                    bundle,
                    label,
                    impact_ids,
                    CHReplayAuditStatus.BLOCKED_REPLAY,
                    f"ch.replay_audit.language_local_replay_missing:{language.value}",
                    operation_ids=tuple(item.operation.op_id for item in lowered),
                )
            replayed_root, replayed_rules = _target_projection(
                replayed.root,
                addresses[language],
                omit_inserted_article_num=inserted_target,
            )
            comparison_rules = (
                set(observed_rules)
                | set(replayed_rules)
                | set(address_comparison_rules.get(language, ()))
            )
        agreements.append(
            CHReplayTargetAgreement.compare(
                expression_id=account.expression.derived_id(),
                target_label=label,
                observed_target_root=observed_root,
                replayed_target_root=replayed_root,
                comparison_rule_ids=tuple(sorted(comparison_rules)),
            )
        )
    agreement_rows = tuple(agreements)
    all_exact = all(item.relation is CHAgreementRelation.EXACT for item in agreement_rows)
    # A language-local subset can be fully source-bound and still expose a
    # substantive after-state mismatch in one active expression.  Keep that
    # row out of the error denominator: the source explicitly scoped the
    # effect, but the payload family is not yet closed for this target.  It is
    # a typed replay frontier, not permission to force the official tree.
    status = CHReplayAuditStatus.COMPARED_EXACT if all_exact else CHReplayAuditStatus.BLOCKED_REPLAY
    residuals = tuple(residual for item in agreement_rows for residual in item.residual_ids)
    return _row(
        bundle,
        label,
        impact_ids,
        status,
        *residuals,
        *("ch.replay_audit.language_local_target_agreement_unresolved",) if not all_exact else (),
        agreements=agreement_rows,
        operation_ids=tuple(item.operation.op_id for item in lowered),
    )


_ORDERED_ITEM_IMPACT_RULE_ID = "ch.replay_audit.source_event_ordered_same_target_item.v1"
_ORDERED_ITEM_REBASE_RULE_ID = "ch.replay_audit.ordered_item_rebase_current_state.v1"


def _source_node_key(source_node_uri: str) -> str | None:
    """Return the final source-node discriminator from a Fedlex URI."""

    key = source_node_uri.rsplit("/", 1)[-1].strip()
    return key or None


def _source_event_level_witness(
    document: CHSourceDocument,
    candidate: CHLanguageOperationCandidate,
) -> _CHSourceEventLevelWitness | None:
    """Resolve a candidate's source event and its owning AKN level."""

    event_id = candidate.clause.source_event_id
    if event_id is None:
        return None
    events = tuple(unit for unit in document.units if unit.unit_id == event_id)
    if not events:
        events = tuple(unit for unit in document.units if unit.raw_eid == event_id)
    if len(events) != 1:
        return None
    event = events[0]
    by_id = {unit.unit_id: unit for unit in document.units}
    ancestors: list[CHSourceUnit] = []
    parent_id = event.parent_id
    while parent_id is not None:
        parent = by_id.get(parent_id)
        if parent is None:
            return None
        ancestors.append(parent)
        parent_id = parent.parent_id
    levels = tuple(
        unit
        for unit in ancestors
        if unit.local_name == "level" and unit.raw_eid is not None
    )
    if len(levels) != 1:
        return None
    level = levels[0]
    return _CHSourceEventLevelWitness(
        event_id=event_id,
        level_key=level.raw_eid or "",
        level_source_order=level.source_order,
        event_source_order=event.source_order,
    )


def _ordered_item_candidate(
    account: CHLanguageSurfaceAccount,
    *,
    source_document: CHSourceDocument,
    source_node_key: str,
) -> tuple[CHLanguageOperationCandidate, _CHSourceEventLevelWitness] | None:
    """Select exactly one source-bound item candidate for an impact."""

    matches: list[tuple[CHLanguageOperationCandidate, _CHSourceEventLevelWitness]] = []
    for candidate in account.ready_candidates:
        witness = _source_event_level_witness(source_document, candidate)
        if witness is None or witness.level_key != source_node_key:
            continue
        if (
            candidate.parser_rule_id.endswith("partial_article_item_replace.v1")
            and candidate.payload is not None
            and {
                "ch.payload.partial_article_item.quote_exact.v1",
                "ch.payload.partial_article_item.replace_items.v1",
            }.issubset(set(candidate.payload.normalization_rule_ids))
        ):
            matches.append((candidate, witness))
    if len(matches) != 1:
        return None
    return matches[0]


def _audit_ordered_item_impacts(
    *,
    bundle: CHTransitionBundle,
    dossier: CHSourceDossier,
    label: str,
    impacts: tuple[CHImpactWitness, ...],
    impact_ids: tuple[str, ...],
    accounts: tuple[CHLanguageSurfaceAccount, ...],
    source_documents: dict[CHLanguage, CHSourceDocument],
    before_documents: dict[CHLanguage, CHSourceDocument],
    after_documents: dict[CHLanguage, CHSourceDocument],
    addresses: dict[CHLanguage, LegalAddress],
    after_addresses: dict[CHLanguage, LegalAddress],
    address_comparison_rules: dict[CHLanguage, tuple[str, ...]],
    parser_residuals: tuple[str, ...],
    scope_receipts: tuple[str, ...],
) -> CHReplayAuditRow:
    """Replay same-date item impacts only when source order proves a sequence."""

    if parser_residuals:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_PARSER,
            *parser_residuals,
            "ch.replay_audit.ordered_item_parser_residual",
        )
    if len({impact.impact_date for impact in impacts}) != 1:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_impacts_effect_dates_disagree",
        )
    if len({impact.source_work_uri for impact in impacts}) != 1 or len(
        {impact.target_work_uri for impact in impacts}
    ) != 1:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_impacts_subject_mismatch",
        )
    source_keys = tuple(_source_node_key(impact.source_node_uri) for impact in impacts)
    if any(key is None for key in source_keys) or len(set(source_keys)) != len(source_keys):
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_source_node_ambiguous",
        )
    account_by_language = {
        language: account
        for language, account in zip((CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True)
    }
    steps: list[
        tuple[
            CHImpactWitness,
            int,
            tuple[tuple[CHLanguage, CHLanguageOperationCandidate], ...],
        ]
    ] = []
    source_orders_by_language: dict[CHLanguage, list[int]] = {
        language: [] for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    }
    for impact, source_key in zip(impacts, source_keys, strict=True):
        if source_key is None:
            raise AssertionError("source key cardinality was checked")
        candidates_by_language: list[tuple[CHLanguage, CHLanguageOperationCandidate]] = []
        source_orders: list[int] = []
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
            selected = _ordered_item_candidate(
                account_by_language[language],
                source_document=source_documents[language],
                source_node_key=source_key,
            )
            if selected is None:
                return _row(
                    bundle,
                    label,
                    impact_ids,
                    CHReplayAuditStatus.BLOCKED_PARSER,
                    f"ch.replay_audit.ordered_source_candidate_unresolved:{language.value}:{source_key}",
                )
            candidate, witness = selected
            candidates_by_language.append((language, candidate))
            source_orders.append(witness.level_source_order)
            source_orders_by_language[language].append(witness.level_source_order)
        steps.append((impact, source_orders[0], tuple(candidates_by_language)))
    canonical_source_keys = tuple(
        source_key
        for source_key, _order in sorted(
            zip(source_keys, source_orders_by_language[CHLanguage.DE], strict=True),
            key=lambda item: item[1],
        )
    )
    for language in (CHLanguage.FR, CHLanguage.IT):
        language_orders = source_orders_by_language[language]
        if len(set(language_orders)) != len(language_orders):
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_ADMISSION,
                f"ch.replay_audit.ordered_source_order_ambiguous:{language.value}",
            )
        language_source_keys = tuple(
            source_key
            for source_key, _order in sorted(
                zip(source_keys, language_orders, strict=True),
                key=lambda item: item[1],
            )
        )
        if language_source_keys != canonical_source_keys:
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_ADMISSION,
                f"ch.replay_audit.ordered_source_order_language_disagreement:{language.value}",
            )
    for language_index, language in enumerate((CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)):
        event_ids = tuple(
            candidates[language_index][1].clause.source_event_id
            for _impact, _order, candidates in steps
        )
        if None in event_ids or len(set(event_ids)) != len(event_ids):
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_ADMISSION,
                f"ch.replay_audit.ordered_source_event_ambiguous:{language.value}",
            )
    ordered_steps = tuple(sorted(steps, key=lambda step: step[1]))
    if tuple(step[1] for step in ordered_steps) != tuple(sorted({step[1] for step in steps})):
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_source_order_ambiguous",
        )
    if len({candidate.candidate_id for _, _, candidates in ordered_steps for _, candidate in candidates}) != len(ordered_steps) * 3:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_candidate_reuse",
        )

    state_by_expression = {
        language: CHExpressionState.from_root(
            account_by_language[language].expression,
            before_documents[language].to_ir_node(),
        )
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    }
    operation_ids: list[str] = []
    rebased_any = False
    for step_index, (impact, _source_order, candidates) in enumerate(ordered_steps):
        effective_candidates: list[tuple[CHLanguage, CHLanguageOperationCandidate]] = []
        for language, candidate in candidates:
            if step_index > 0:
                payload = candidate.payload
                if payload is None:
                    return _row(
                        bundle,
                        label,
                        impact_ids,
                        CHReplayAuditStatus.BLOCKED_PARSER,
                        f"ch.replay_audit.ordered_item_payload_missing:{language.value}",
                    )
                current_article = resolve(
                    state_by_expression[language].root,
                    tree_path_from_legal_address(addresses[language]),
                )
                if current_article is None:
                    return _row(
                        bundle,
                        label,
                        impact_ids,
                        CHReplayAuditStatus.BLOCKED_REPLAY,
                        f"ch.replay_audit.ordered_item_rebase_target_missing:{language.value}",
                        operation_ids=tuple(operation_ids),
                    )
                quoted = source_documents[language].unit(payload.owner_unit_id)
                quoted_paragraphs = tuple(
                    source_documents[language].unit(child_id)
                    for child_id in quoted.child_ids
                    if source_documents[language].unit(child_id).kind is CHSourceUnitKind.PARAGRAPH
                )
                if len(quoted_paragraphs) != 1 or quoted_paragraphs[0].label is None:
                    return _row(
                        bundle,
                        label,
                        impact_ids,
                        CHReplayAuditStatus.BLOCKED_PARSER,
                        f"ch.replay_audit.ordered_item_rebase_quote_unowned:{language.value}",
                    )
                try:
                    rebased_payload = payload_rebased_to_current_article(
                        payload,
                        current_article,
                        source_documents[language],
                        paragraph_label=quoted_paragraphs[0].label,
                    )
                except (KeyError, ValueError) as exc:
                    return _row(
                        bundle,
                        label,
                        impact_ids,
                        CHReplayAuditStatus.BLOCKED_REPLAY,
                        f"ch.replay_audit.ordered_item_rebase_failed:{language.value}:{type(exc).__name__}",
                        operation_ids=tuple(operation_ids),
                    )
                candidate = replace(candidate, payload=rebased_payload)
                rebased_any = True
            effective_candidates.append((language, candidate))
        step_accounts = tuple(
            CHLanguageSurfaceAccount(
                account_by_language[language].expression,
                (candidate.clause,),
                (candidate,),
            )
            for language, candidate in effective_candidates
        )
        alignment = build_alignment(
            step_accounts,
            work_id=adapt_work_ref(impact.target_work_uri).canonical_id,
            legal_time_scope=impact.impact_date.isoformat(),
        )
        policy_results = tuple(
            evaluate_swiss_expression(
                work_id=account.expression.work.canonical_id,
                work_kind=account.expression.work.work_kind,
                work_subkind=None,
                work_date=impact.impact_date,
                expression_role="authentic_enacted_text",
                language=account.expression.language,
                source_presence_status="present",
                strict=False,
            )
            for account in step_accounts
        )
        admission = admit_source_bound_cross_language(
            CHSourceBoundAdmissionRequest(
                dossier=dossier,
                accounts=step_accounts,
                alignment=alignment,
                impact_id=impact.impact_id,
                policy_results=policy_results,
            )
        )
        if admission.disposition is not CHAdmissionDisposition.ADMITTED or admission.occurrence is None:
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_ADMISSION,
                *admission.blocking_reasons,
                operation_ids=tuple(operation_ids),
            )
        lowered = lower_admitted_operation(admission)
        operation_ids.extend(item.operation.op_id for item in lowered)
        initial_states = tuple(
            state_by_expression[language]
            for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        )
        replay = dry_run_admitted_operations(initial_states, lowered, effect_date=impact.impact_date)
        if not replay.clean:
            residuals = tuple(
                sorted(
                    set(replay.residual_ids)
                    | {
                        row.reason
                        for row in replay.terminal_account.rows
                        if row.status is not CHEffectTerminalStatus.APPLIED
                    }
                )
            )
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_REPLAY,
                *scope_receipts,
                *residuals,
                operation_ids=tuple(operation_ids),
            )
        for state in replay.expression_states:
            language = next(
                language
                for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
                if account_by_language[language].expression.derived_id() == state.expression.derived_id()
            )
            state_by_expression[language] = state

    agreements: list[CHReplayTargetAgreement] = []
    for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
        inserted_target = any(
            rule_id in address_comparison_rules.get(language, ())
            for rule_id in (_INSERT_TARGET_ABSENT_RULE_ID, _SECTION_REBIRTH_RULE_ID)
        )
        observed_root, observed_rules = _target_projection(
            after_documents[language].to_ir_node(),
            after_addresses[language],
            omit_inserted_article_num=inserted_target,
        )
        replayed_root, replayed_rules = _target_projection(
            state_by_expression[language].root,
            addresses[language],
            omit_inserted_article_num=inserted_target,
        )
        agreements.append(
            CHReplayTargetAgreement.compare(
                expression_id=account_by_language[language].expression.derived_id(),
                target_label=label,
                observed_target_root=observed_root,
                replayed_target_root=replayed_root,
                comparison_rule_ids=tuple(
                    sorted(
                        set(observed_rules)
                        | set(replayed_rules)
                        | set(address_comparison_rules.get(language, ()))
                        | {_ORDERED_ITEM_IMPACT_RULE_ID}
                        | ({_ORDERED_ITEM_REBASE_RULE_ID} if rebased_any else set())
                    )
                ),
            )
        )
    agreement_rows = tuple(agreements)
    status = (
        CHReplayAuditStatus.COMPARED_EXACT
        if all(item.relation is CHAgreementRelation.EXACT for item in agreement_rows)
        else CHReplayAuditStatus.COMPARED_DIVERGENT
    )
    residuals = tuple(residual for item in agreement_rows for residual in item.residual_ids)
    return _row(
        bundle,
        label,
        impact_ids,
        status,
        *scope_receipts,
        *residuals,
        agreements=agreement_rows,
        operation_ids=tuple(operation_ids),
    )


def _audit_target_group(
    *,
    bundle: CHTransitionBundle,
    dossier: CHSourceDossier,
    label: str,
    impacts: tuple[CHImpactWitness, ...],
) -> CHReplayAuditRow:
    impact_ids = tuple(sorted(item.impact_id for item in impacts))
    if not impacts:
        raise ValueError("ch.replay_audit.impact_group_empty")
    impact = impacts[0]
    if any(item.target_subdivision_label != label for item in impacts):
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_SOURCE,
            "ch.replay_audit.target_label_binding_mismatch",
        )
    if len(impacts) > 1 and (
        len({item.impact_date for item in impacts}) != 1
        or len({item.source_work_uri for item in impacts}) != 1
        or len({item.target_work_uri for item in impacts}) != 1
    ):
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            "ch.replay_audit.ordered_impacts_subject_mismatch",
        )
    target_work = adapt_work_ref(bundle.key.target_consolidation_abstract_uri)
    source_documents: dict[CHLanguage, CHSourceDocument] = {}
    before_documents: dict[CHLanguage, CHSourceDocument] = {}
    after_documents: dict[CHLanguage, CHSourceDocument] = {}
    for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
        source_artifact = _artifact_by_language(
            bundle.affecting_publications,
            language=language,
            role=CHArtifactRole.OFFICIAL_XML,
        )
        before_set = next(
            (group for group in bundle.before_expressions if group.language is language),
            None,
        )
        after_set = next(
            (group for group in bundle.after_expressions if group.language is language),
            None,
        )
        before_artifact = (
            _artifact_by_language(
                before_set.artifacts if before_set is not None else (),
                language=language,
                role=CHArtifactRole.CLASSIFIED_XML,
            )
            if before_set is not None
            else None
        )
        after_artifact = (
            _artifact_by_language(
                after_set.artifacts if after_set is not None else (),
                language=language,
                role=CHArtifactRole.CLASSIFIED_XML,
            )
            if after_set is not None
            else None
        )
        if source_artifact is None or before_artifact is None or after_artifact is None:
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_SOURCE,
                f"ch.replay_audit.source_cell_missing:{language.value}",
            )
        source_document = _document_by_artifact(dossier, source_artifact)
        before_document = _document_by_artifact(dossier, before_artifact)
        after_document = _document_by_artifact(dossier, after_artifact)
        if source_document is None or before_document is None or after_document is None:
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_SOURCE,
                f"ch.replay_audit.document_missing:{language.value}",
            )
        source_documents[language] = source_document
        before_documents[language] = before_document
        after_documents[language] = after_document

    addresses = {}
    after_addresses = {}
    address_comparison_rules: dict[CHLanguage, tuple[str, ...]] = {}
    address_blocking_residuals: list[str] = []
    deferred_target_migration_languages: set[CHLanguage] = set()
    scope_receipts: list[str] = []
    for language, document in before_documents.items():
        resolution = CHSourceUnitIndex.build(document).unique_address_for_label(
            kind=CHSourceUnitKind.SECTION,
            label=label,
        )
        after_resolution = CHSourceUnitIndex.build(after_documents[language]).unique_address_for_label(
            kind=CHSourceUnitKind.SECTION,
            label=label,
        )
        if resolution.status is not CHAddressResolutionStatus.RESOLVED or resolution.address is None:
            if (
                resolution.status is CHAddressResolutionStatus.MISSING_LABEL
                and after_resolution.status is CHAddressResolutionStatus.RESOLVED
                and after_resolution.address is not None
            ):
                # An absent-before target can be considered only as a
                # provisional insertion subject.  The parser must still
                # prove an explicit multilingual insertion declaration and
                # admission/replay must prove the exact parent write.
                insertion_address = after_resolution.address
                insertion_rules = [_INSERT_TARGET_ABSENT_RULE_ID]
                parent_path = _canonical_insert_parent_path(
                    LegalAddress(after_resolution.address.path[:-1])
                )
                if parent_path != after_resolution.address.path[:-1] and parent_path:
                    parent_address = LegalAddress(parent_path)
                    parent_node = resolve(
                        document.to_ir_node(),
                        tree_path_from_legal_address(parent_address),
                    )
                    if parent_node is not None:
                        insertion_address = LegalAddress(
                            (*parent_path, after_resolution.address.path[-1])
                        )
                        insertion_rules.append(_INSERT_PARENT_EDITORIAL_RULE_ID)
                addresses[language] = insertion_address
                after_addresses[language] = after_resolution.address
                address_comparison_rules[language] = tuple(insertion_rules)
                continue
            address_blocking_residuals.append(
                f"ch.replay_audit.before_target_{resolution.status.value}:{language.value}"
            )
            if (
                after_resolution.status is not CHAddressResolutionStatus.RESOLVED
                or after_resolution.address is None
            ):
                address_blocking_residuals.append(
                    f"ch.replay_audit.after_target_{after_resolution.status.value}:{language.value}"
                )
            continue
        addresses[language] = resolution.address
        if (
            after_resolution.status is not CHAddressResolutionStatus.RESOLVED
            or after_resolution.address is None
        ):
            address_blocking_residuals.append(
                f"ch.replay_audit.after_target_{after_resolution.status.value}:{language.value}"
            )
            continue
        after_addresses[language] = after_resolution.address
        if after_resolution.address.path != resolution.address.path:
            if _canonical_address_path(after_resolution.address) == _canonical_address_path(
                resolution.address
            ):
                address_comparison_rules[language] = (_TARGET_PATH_WHITESPACE_RULE_ID,)
            else:
                # A same-label section rebirth is source-owned by a compound
                # insertion witness.  Defer this path mismatch until the
                # parser has had a chance to prove that family; every other
                # migration remains a blocking target residual below.
                deferred_target_migration_languages.add(language)
    if address_blocking_residuals:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_TARGET,
            *address_blocking_residuals,
        )

    try:
        selected_accounts: list[CHLanguageSurfaceAccount] = []
        surface_accounts: dict[CHLanguage, CHLanguageSurfaceAccount] = {}
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
            surface_account = _PARSERS[language](
                source_documents[language],
                target_work=target_work,
                effect_date=impact.impact_date,
                before_document=before_documents[language],
            )
            surface_accounts[language] = surface_account
            selection = surface_account.select_target_label(label, address=addresses[language])
            selected_accounts.append(selection.selected)
            for rejected in selection.rejected:
                if any(
                    residual.endswith(f"heading_after_article_out_of_scope.v1:{label}")
                    for residual in rejected.residual_ids
                ):
                    scope_receipts.append(
                        "ch.replay_audit.heading_after_article_out_of_scope_receipt.v1:"
                        f"{language.value}:{rejected.clause_id}"
                    )
        accounts = tuple(selected_accounts)
    except (KeyError, ValueError) as exc:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_PARSER,
            f"ch.replay_audit.parser_elaboration_failed:{type(exc).__name__}:{label}",
        )
    parser_residuals = tuple(sorted(set(residual for account in accounts for residual in account.conservation_residual_ids)))
    if deferred_target_migration_languages:
        rebirth_candidates = {
            language: _section_rebirth_candidate(account)
            for language, account in zip(
                (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True
            )
        }
        all_languages = {CHLanguage.DE, CHLanguage.FR, CHLanguage.IT}
        if (
            deferred_target_migration_languages != all_languages
            or any(candidate is None for candidate in rebirth_candidates.values())
        ):
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_TARGET,
                *(
                    f"{_TARGET_MIGRATION_RULE_ID}:{language.value}"
                    for language in sorted(
                        deferred_target_migration_languages, key=lambda item: item.value
                    )
                ),
            )
        rebirth_errors: list[str] = []
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
            candidate = rebirth_candidates[language]
            if candidate is None or candidate.payload is None or candidate.payload.write_target is None:
                rebirth_errors.append(f"{_TARGET_MIGRATION_RULE_ID}:{language.value}")
                continue
            after_address = after_addresses.get(language)
            if after_address is None or after_address.path[-1] != ("section", label):
                rebirth_errors.append(f"{_TARGET_MIGRATION_RULE_ID}:{language.value}")
                continue
            write_target = candidate.payload.write_target
            after_parent = LegalAddress(after_address.path[:-1])
            canonical_after_parent = _canonical_insert_parent_path(after_parent)
            canonical_write_target = _canonical_insert_parent_path(write_target)
            if canonical_after_parent != canonical_write_target:
                rebirth_errors.append(f"{_TARGET_MIGRATION_RULE_ID}:{language.value}")
                continue
            rules = list(address_comparison_rules.get(language, ()))
            if _INSERT_TARGET_ABSENT_RULE_ID not in rules:
                rules.append(_INSERT_TARGET_ABSENT_RULE_ID)
            if _SECTION_REBIRTH_RULE_ID not in rules:
                rules.append(_SECTION_REBIRTH_RULE_ID)
            if after_parent.path != write_target.path and _INSERT_PARENT_EDITORIAL_RULE_ID not in rules:
                rules.append(_INSERT_PARENT_EDITORIAL_RULE_ID)
            addresses[language] = LegalAddress((*write_target.path, ("section", label)))
            address_comparison_rules[language] = tuple(sorted(set(rules)))
        if rebirth_errors:
            return _row(
                bundle,
                label,
                impact_ids,
                CHReplayAuditStatus.BLOCKED_TARGET,
                *rebirth_errors,
            )
        # Rebind the selected candidates to the new semantic article address;
        # the payload's explicit write_target remains the parent section.
        accounts = tuple(
            surface_accounts[language].select_target_label(
                label,
                address=addresses[language],
            ).selected
            for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        )
        parser_residuals = tuple(
            sorted(set(residual for account in accounts for residual in account.conservation_residual_ids))
        )
    if len(impacts) > 1:
        return _audit_ordered_item_impacts(
            bundle=bundle,
            dossier=dossier,
            label=label,
            impacts=impacts,
            impact_ids=impact_ids,
            accounts=accounts,
            source_documents=source_documents,
            before_documents=before_documents,
            after_documents=after_documents,
            addresses=addresses,
            after_addresses=after_addresses,
            address_comparison_rules=address_comparison_rules,
            parser_residuals=parser_residuals,
            scope_receipts=tuple(scope_receipts),
        )
    if any(_language_local_candidate(account) is not None for account in accounts):
        return _audit_language_scoped_group(
            bundle=bundle,
            dossier=dossier,
            label=label,
            impact=impact,
            impact_ids=impact_ids,
            accounts=accounts,
            source_documents=source_documents,
            before_documents=before_documents,
            after_documents=after_documents,
            addresses=addresses,
            after_addresses=after_addresses,
            address_comparison_rules=address_comparison_rules,
        )
    if any(len(account.ready_candidates) != 1 for account in accounts) or parser_residuals:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_PARSER,
            *parser_residuals,
            "ch.replay_audit.language_candidate_not_singleton",
        )
    alignment = build_alignment(
        accounts,
        work_id=target_work.canonical_id,
        legal_time_scope=impact.impact_date.isoformat(),
    )
    policy_results = tuple(
        evaluate_swiss_expression(
            work_id=account.expression.work.canonical_id,
            work_kind=account.expression.work.work_kind,
            work_subkind=None,
            work_date=impact.impact_date,
            expression_role="authentic_enacted_text",
            language=account.expression.language,
            source_presence_status="present",
            strict=False,
        )
        for account in accounts
    )
    admission = admit_source_bound_cross_language(
        CHSourceBoundAdmissionRequest(
            dossier=dossier,
            accounts=accounts,
            alignment=alignment,
            impact_id=impact.impact_id,
            policy_results=policy_results,
        )
    )
    if admission.disposition is not CHAdmissionDisposition.ADMITTED or admission.occurrence is None:
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_ADMISSION,
            *admission.blocking_reasons,
        )
    lowered = lower_admitted_operation(admission)
    initial_states = tuple(
        CHExpressionState.from_root(account.expression, before_documents[language].to_ir_node())
        for language, account in zip((CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True)
    )
    replay = dry_run_admitted_operations(initial_states, lowered, effect_date=impact.impact_date)
    if not replay.clean:
        residuals = tuple(
            sorted(
                set(replay.residual_ids)
                | {
                    row.reason
                    for row in replay.terminal_account.rows
                    if row.status is not CHEffectTerminalStatus.APPLIED
                }
            )
        )
        return _row(
            bundle,
            label,
            impact_ids,
            CHReplayAuditStatus.BLOCKED_REPLAY,
            *scope_receipts,
            *residuals,
            operation_ids=tuple(item.operation.op_id for item in lowered),
        )
    replayed_by_expression = {state.expression.derived_id(): state for state in replay.expression_states}
    agreements: list[CHReplayTargetAgreement] = []
    for language, account in zip((CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True):
        after_root = after_documents[language].to_ir_node()
        replayed = replayed_by_expression.get(account.expression.derived_id())
        inserted_target = any(
            rule_id in address_comparison_rules.get(language, ())
            for rule_id in (_INSERT_TARGET_ABSENT_RULE_ID, _SECTION_REBIRTH_RULE_ID)
        )
        observed_root, observed_rules = _target_projection(
            after_root,
            after_addresses[language],
            omit_inserted_article_num=inserted_target,
        )
        replayed_root, replayed_rules = (
            _target_projection(
                replayed.root,
                addresses[language],
                omit_inserted_article_num=inserted_target,
            )
            if replayed is not None
            else (None, ())
        )
        agreements.append(
            CHReplayTargetAgreement.compare(
                expression_id=account.expression.derived_id(),
                target_label=label,
                observed_target_root=observed_root,
                replayed_target_root=replayed_root,
                comparison_rule_ids=tuple(
                    sorted(
                        set(observed_rules)
                        | set(replayed_rules)
                        | set(address_comparison_rules.get(language, ()))
                    )
                ),
            )
        )
    agreement_rows = tuple(agreements)
    status = (
        CHReplayAuditStatus.COMPARED_EXACT
        if all(item.relation is CHAgreementRelation.EXACT for item in agreement_rows)
        else CHReplayAuditStatus.COMPARED_DIVERGENT
    )
    residuals = tuple(residual for item in agreement_rows for residual in item.residual_ids)
    return _row(
        bundle,
        label,
        impact_ids,
        status,
        *scope_receipts,
        *residuals,
        agreements=agreement_rows,
        operation_ids=tuple(item.operation.op_id for item in lowered),
    )


def audit_source_complete_fixture(
    fixture_path: Path,
    archive: CHReplayAuditArchive,
) -> CHReplayAuditReport:
    """Audit every distinct graph target label in one verified fixture."""

    verification = verify_fixture_manifest(fixture_path, archive)
    bundle = verification.bundle
    grouped: dict[str, list[CHImpactWitness]] = {}
    unresolved_impact_ids: list[str] = []
    for impact in bundle.impact_witnesses:
        label = impact.target_subdivision_label
        if label is None:
            unresolved_impact_ids.append(impact.impact_id)
            continue
        grouped.setdefault(label, []).append(impact)
    rows = [
        _audit_target_group(
            bundle=bundle,
            dossier=verification.dossier,
            label=label,
            impacts=tuple(grouped[label]),
        )
        for label in sorted(grouped)
    ]
    if unresolved_impact_ids:
        rows.append(
            _row(
                bundle,
                "<unresolved-target-label>",
                tuple(sorted(unresolved_impact_ids)),
                CHReplayAuditStatus.BLOCKED_SOURCE,
                "ch.replay_audit.target_label_unresolved",
            )
        )
    ordered_rows = tuple(rows)
    return CHReplayAuditReport(
        fixture_id=verification.fixture.fixture_id,
        transition_id=bundle.key.transition_id,
        target_group_count=len(ordered_rows),
        replayable_group_count=sum(row.replayable for row in ordered_rows),
        error_group_count=sum(row.error for row in ordered_rows),
        blocked_group_count=sum(not row.replayable for row in ordered_rows),
        rows=ordered_rows,
        residual_ids=tuple(sorted(set(residual for row in ordered_rows for residual in row.residual_ids))),
    )


__all__ = [
    "CHReplayAuditArchive",
    "CHReplayAuditReport",
    "CHReplayAuditRow",
    "CHReplayAuditStatus",
    "CHReplayTargetAgreement",
    "audit_source_complete_fixture",
]
