"""Candidate-vs-oracle agreement for New Zealand source trees.

This comparator is intentionally source-tree based. It can compare any
candidate NZ XML-shaped materialization against an oracle NZ XML snapshot, but
it does not itself produce or bless the candidate. Until NZ replay emits a
candidate materialization, benchmark reports should mark oracle agreement as
blocked rather than treating source-vs-source comparison as replay success.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from lawvm.core.agreement_residual import (
    AgreementResidual,
    AgreementResidualStatus,
    AgreementSurface,
    agreement_surface_from_residuals,
)
from lawvm.core.source_path_index import duplicate_preserving_source_path_index
from lawvm.new_zealand.acquisition import open_farchive
from lawvm.new_zealand.source_tree import (
    NZArchivedDiffSource,
    NZSchedulePayloadAnchor,
    NZSourceDocument,
    NZSourceNode,
    parse_nz_source_document,
)

# Status -> AgreementResidual status. ``exact`` rows agree; a present/present
# divergence or a present/absent topology gap is a residual; the text-exact
# drifts are an editorial frontier (legal text agrees, only the consolidation
# view's ids/history differ).
_COMPARATOR_RESIDUAL_STATUS: dict[str, AgreementResidualStatus] = {
    "exact": "agrees",
    "changed": "residual",
    "oracle_only": "residual",
    "candidate_only": "residual",
    "text_exact_identity_drift": "frontier",
    "text_exact_history_drift": "frontier",
    # Duplicate copies of one xml id whose cross-version pair is not determined.
    # Counted, not dropped, and not rewritten into an xml id.
    "ambiguous": "residual",
}

_AGREEMENT_FORBIDDEN_SHORTCUTS = (
    "candidate_vs_oracle_agreement_as_replay_authorization",
    "agreement_residual_as_mutation_instruction",
    "oracle_source_tree_as_source_truth",
)


@dataclass(frozen=True)
class NZAgreementRow:
    path: tuple[str, ...]
    agreement_status: str
    candidate_xml_id: str = ""
    oracle_xml_id: str = ""
    candidate_heading: str = ""
    oracle_heading: str = ""
    candidate_history_count: int = 0
    oracle_history_count: int = 0
    # Distinguishes occurrences in residual identity. Not a cross-version
    # identity and not an xml id.
    account_key: str = ""
    # This identity pair participates in an order inversion. Text status is
    # separate and is not a pairing key.
    order_inverted: bool = False

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "path": list(self.path),
            "agreement_status": self.agreement_status,
            "candidate_xml_id": self.candidate_xml_id,
            "oracle_xml_id": self.oracle_xml_id,
            "candidate_heading": self.candidate_heading,
            "oracle_heading": self.oracle_heading,
            "candidate_history_count": self.candidate_history_count,
            "oracle_history_count": self.oracle_history_count,
            "account_key": self.account_key,
            "order_inverted": self.order_inverted,
        }


@dataclass(frozen=True)
class NZAgreementReport:
    candidate_version_id: str
    oracle_version_id: str
    candidate_xml_locator: str
    oracle_xml_locator: str
    rows: tuple[NZAgreementRow, ...]

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for row in self.rows:
            counts[row.agreement_status] = counts.get(row.agreement_status, 0) + 1
        total = len(self.rows)
        exact = counts.get("exact", 0)
        order_inverted = any(row.order_inverted for row in self.rows)
        content_exact = total > 0 and exact == total
        if total == 0:
            exact_ratio = None
            agreement_status = "empty"
        elif order_inverted and content_exact:
            # Content agreement is not an exact comparison while identity
            # order conflicts. None is no exact-ratio claim.
            exact_ratio = None
            agreement_status = "order_inverted"
        elif content_exact:
            exact_ratio = exact / total
            agreement_status = "exact"
        else:
            exact_ratio = exact / total
            agreement_status = "mismatch"
        return {
            "candidate_version_id": self.candidate_version_id,
            "oracle_version_id": self.oracle_version_id,
            "candidate_xml_locator": self.candidate_xml_locator,
            "oracle_xml_locator": self.oracle_xml_locator,
            "rows": total,
            "status_counts": counts,
            "exact_ratio": exact_ratio,
            "order_inverted": order_inverted,
            "agreement_status": agreement_status,
        }

    def agreement_residuals(self, *, agreement_surface: str = "nz_candidate_oracle_source_tree") -> tuple[AgreementResidual, ...]:
        """Type every comparator row into a core agreement-residual family.

        Each node-status row (changed / oracle_only / candidate_only /
        text_exact_*_drift / exact) is mapped to the shared core family via
        :func:`lawvm.new_zealand.dry_run_oracle.classify_comparator_status_family`,
        so every mismatch row carries a typed disagreement family. This
        comparator never applies an op, so it can never produce a ``replay_bug``;
        its divergences are non-commensurable-surface / topology-granularity /
        oracle-editorial families.
        """

        from lawvm.new_zealand.dry_run_oracle import classify_comparator_status_family

        residuals: list[AgreementResidual] = []
        for index, row in enumerate(self.rows):
            family = classify_comparator_status_family(row.agreement_status)
            residual_status: AgreementResidualStatus = _COMPARATOR_RESIDUAL_STATUS.get(row.agreement_status, "residual")
            path_key = "/".join(row.path) or f"row_{index}"
            account_key = row.account_key or f"row-{index}"
            residuals.append(
                AgreementResidual(
                    residual_id=(
                        f"nz:{self.candidate_version_id or 'candidate'}:"
                        f"{path_key}:{row.agreement_status}:{account_key}"
                    ),
                    jurisdiction="nz",
                    agreement_surface=agreement_surface,
                    family=family,
                    agreement_residual_status=residual_status,
                    owner_phase="agreement",
                    rule_id=f"nz_agreement_comparator_status_{row.agreement_status}",
                    source_artifact_id=path_key,
                    replay_count=1 if row.candidate_xml_id or row.agreement_status == "candidate_only" else 0,
                    oracle_count=1 if row.oracle_xml_id or row.agreement_status == "oracle_only" else 0,
                    safe_default="classify_candidate_vs_oracle_without_authorizing_replay_or_oracle_truth",
                    forbidden_shortcuts=_AGREEMENT_FORBIDDEN_SHORTCUTS,
                    detail={
                        "agreement_status": row.agreement_status,
                        "candidate_xml_id": row.candidate_xml_id,
                        "oracle_xml_id": row.oracle_xml_id,
                        "candidate_heading": row.candidate_heading,
                        "oracle_heading": row.oracle_heading,
                        "order_inverted": row.order_inverted,
                    },
                )
            )
        return tuple(residuals)

    def agreement_surface(self, *, agreement_surface: str = "nz_candidate_oracle_source_tree") -> AgreementSurface:
        """Project the typed comparator rows into the shared agreement surface."""

        summary = self.summary()
        return agreement_surface_from_residuals(
            self.agreement_residuals(agreement_surface=agreement_surface),
            jurisdiction="nz",
            agreement_surface=agreement_surface,
            materialization_id=f"nz_candidate_source_tree:{self.candidate_version_id or self.candidate_xml_locator}",
            comparison_target_id=f"nz_oracle_source_tree:{self.oracle_version_id or self.oracle_xml_locator}",
            comparison_kind="candidate_source_tree_vs_oracle_source_tree_node_for_node",
            materialization_kind="unknown",
            comparison_materialization_kind="official_consolidation_view",
            exact_ratio=summary["exact_ratio"],
        )

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "jurisdiction": "nz",
            "report_kind": "candidate_oracle_source_tree_agreement",
            "truth_claim": "candidate_vs_oracle_comparison",
            "replay_claims": False,
            "summary": self.summary(),
            "residual_family_counts": _counts(
                residual.family for residual in self.agreement_residuals()
            ),
            "rows": [row.to_jsonable() for row in self.rows],
            "agreement_surface": self.agreement_surface().to_dict(),
        }


def compare_source_documents(
    candidate: NZSourceDocument,
    oracle: NZSourceDocument,
) -> NZAgreementReport:
    rows = tuple(
        _agreement_row(correspondence)
        for correspondence in correspond_nz_source_documents(candidate, oracle)
    )
    return NZAgreementReport(
        candidate_version_id=candidate.version_id,
        oracle_version_id=oracle.version_id,
        candidate_xml_locator=candidate.xml_locator,
        oracle_xml_locator=oracle.xml_locator,
        rows=rows,
    )


def compare_archived_xml(
    *,
    db_path: Path,
    candidate_xml_locator: str,
    oracle_xml_locator: str,
    candidate_version_id: str = "",
    oracle_version_id: str = "",
) -> NZAgreementReport:
    archive = open_farchive(db_path)
    try:
        candidate_bytes = archive.get(candidate_xml_locator)
        oracle_bytes = archive.get(oracle_xml_locator)
    finally:
        archive.close()
    if candidate_bytes is None:
        raise RuntimeError(f"candidate XML locator not archived: {candidate_xml_locator}")
    if oracle_bytes is None:
        raise RuntimeError(f"oracle XML locator not archived: {oracle_xml_locator}")
    return compare_source_documents(
        parse_nz_source_document(
            candidate_bytes,
            xml_locator=candidate_xml_locator,
            version_id=candidate_version_id,
        ),
        parse_nz_source_document(
            oracle_bytes,
            xml_locator=oracle_xml_locator,
            version_id=oracle_version_id,
        ),
    )


@dataclass(frozen=True)
class NZActualReplayAgreement:
    """Per-transition agreement of an actual-replay materialization vs the oracle.

    The candidate side is NOT a hand-picked archived XML blob: it is the
    materialized after-document an actual-replay transition produced. The oracle
    side is the archived on-or-after XML the transition was replayed against.
    Every comparator row is typed into a core agreement-residual family, so a
    mismatch is always classifiable (and a source-honest disagreement stays
    distinct from a replay bug).
    """

    work_id: str
    amendment_date_iso: str
    before_version_id: str
    oracle_version_id: str
    report: NZAgreementReport

    def agreement_surface(self) -> AgreementSurface:
        return self.report.agreement_surface(
            agreement_surface="nz_actual_replay_materialized_after_vs_oracle"
        )

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "amendment_date_iso": self.amendment_date_iso,
            "before_version_id": self.before_version_id,
            "oracle_version_id": self.oracle_version_id,
            "summary": self.report.summary(),
            "residual_family_counts": _counts(
                residual.family for residual in self.report.agreement_residuals()
            ),
            "agreement_surface": self.agreement_surface().to_dict(),
            "rows": [row.to_jsonable() for row in self.report.rows],
        }


@dataclass(frozen=True)
class NZActualReplayAgreementReport:
    """Agreement of every actual-replay transition for a work against its oracle.

    This is the Phase-5 surface that consumes ACTUAL replay output: it runs the
    fail-closed actual replay for the work, takes each materialized after-tree
    as the candidate side, compares it to the archived on-or-after oracle, and
    types every mismatch. The refusal lane (everything the replay declined) is
    carried through as the actual-replay report's own typed residuals, so the
    source-honest refusals stay distinct from comparator divergences. A
    transition stays candidate evidence. Oracle agreement on it does not set
    ``replay_claims``.
    """

    work_id: str
    families: tuple[str, ...]
    transitions: tuple[NZActualReplayAgreement, ...]
    refusal_family_counts: dict[str, int]
    refusal_residuals: tuple[dict[str, Any], ...]

    def summary(self) -> dict[str, Any]:
        transition_family_counts: dict[str, int] = {}
        for transition in self.transitions:
            for residual in transition.report.agreement_residuals():
                transition_family_counts[residual.family] = (
                    transition_family_counts.get(residual.family, 0) + 1
                )
        return {
            "work_id": self.work_id,
            "families": list(self.families),
            "transitions_compared": len(self.transitions),
            "transition_residual_family_counts": dict(sorted(transition_family_counts.items())),
            "refusal_residual_family_counts": dict(sorted(self.refusal_family_counts.items())),
        }

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "jurisdiction": "nz",
            "report_kind": "actual_replay_materialized_after_vs_oracle_agreement",
            "truth_claim": (
                "actual_replay_materialized_after_tree_vs_archived_on_or_after_xml_oracle"
            ),
            # A transition is candidate evidence. Oracle agreement on it is not
            # a legal claim.
            "replay_claims": False,
            "summary": self.summary(),
            "transitions": [transition.to_jsonable() for transition in self.transitions],
            "refusal_residuals": list(self.refusal_residuals),
        }


def compare_actual_replay_to_oracle(
    *,
    db_path: Path,
    work_id: str,
    families: tuple[str, ...] | None = None,
) -> NZActualReplayAgreementReport:
    """Run actual replay for ``work_id`` and compare each materialized after-tree.

    For every transition the fail-closed actual replay produced, the candidate
    side of the agreement is the materialized after-document (real replay output,
    NOT a hand-picked archived XML blob); the oracle side is the archived
    on-or-after XML the transition was replayed against. The actual-replay
    refusal lane is projected into typed residuals and carried through so the
    source-honest disagreements stay queryable and distinct from a replay bug.
    """

    from lawvm.new_zealand.actual_replay import (
        NZ_ACTUAL_REPLAY_DEFAULT_FAMILIES,
        build_archived_work_actual_replay,
    )

    replay = build_archived_work_actual_replay(
        db_path,
        work_id,
        families=families or NZ_ACTUAL_REPLAY_DEFAULT_FAMILIES,
    )
    archive = open_farchive(db_path)
    try:
        transitions: list[NZActualReplayAgreement] = []
        for transition in replay.transitions:
            oracle_bytes = archive.get(transition.oracle_xml_locator)
            if oracle_bytes is None:
                raise RuntimeError(
                    "actual-replay oracle XML locator not archived: "
                    f"{transition.oracle_xml_locator}"
                )
            oracle_doc = parse_nz_source_document(
                oracle_bytes,
                xml_locator=transition.oracle_xml_locator,
                version_id=transition.oracle_version_id,
            )
            report = compare_source_documents(transition.materialized_after, oracle_doc)
            transitions.append(
                NZActualReplayAgreement(
                    work_id=work_id,
                    amendment_date_iso=transition.amendment_date_iso,
                    before_version_id=transition.before_version_id,
                    oracle_version_id=transition.oracle_version_id,
                    report=report,
                )
            )
    finally:
        archive.close()

    refusal_residuals = tuple(
        residual.to_dict()
        for residual in replay.agreement_residuals()
        if residual.agreement_residual_status != "agrees"
    )
    refusal_family_counts: dict[str, int] = {}
    for residual in refusal_residuals:
        family = str(residual["family"])
        refusal_family_counts[family] = refusal_family_counts.get(family, 0) + 1

    return NZActualReplayAgreementReport(
        work_id=work_id,
        families=replay.families,
        transitions=tuple(transitions),
        refusal_family_counts=refusal_family_counts,
        refusal_residuals=refusal_residuals,
    )


def _node_agreement_status(candidate: NZSourceNode, oracle: NZSourceNode) -> str:
    legal_text_agrees = (
        candidate.heading == oracle.heading
        and candidate.deletion_status == oracle.deletion_status
        and candidate.text == oracle.text
    )
    if not legal_text_agrees:
        return "changed"
    if candidate.xml_id and oracle.xml_id and candidate.xml_id != oracle.xml_id:
        return "text_exact_identity_drift"
    if tuple(witness.text for witness in candidate.history) != tuple(witness.text for witness in oracle.history):
        return "text_exact_history_drift"
    return "exact"


# One parsed node plus its 0-based position among equal source paths.
# The position distinguishes rows after pairing. It is not the match key.
_IndexedSourceNode = tuple[int, NZSourceNode]
NZCorrespondencePairing = Literal["paired", "ambiguous"]


@dataclass(frozen=True)
class NZSourceNodeCorrespondence:
    """One accounted occurrence between two parsed NZ source documents.

    A path that is unique on each side pairs by that path. Inside a duplicate
    path, a nonempty xml id that occurs once in both original groups may pair.
    Archive comparisons can also pair anonymous quotes in a unique slot under
    the same publisher-identified schedule heading. Text is not a pairing key.
    A two-sided remainder is ambiguous, including a residual one-to-one.
    ``order_inverted`` marks an identity pair whose relative document order
    conflicts with another identity pair. It is not itself a match.
    """

    path: tuple[str, ...]
    left: NZSourceNode | None
    right: NZSourceNode | None
    pairing: NZCorrespondencePairing
    account_key: str
    order_inverted: bool = False


def correspond_nz_source_documents(
    left: NZSourceDocument | NZArchivedDiffSource,
    right: NZSourceDocument | NZArchivedDiffSource,
) -> tuple[NZSourceNodeCorrespondence, ...]:
    """Pair parsed nodes without collapsing duplicate source paths or xml ids."""

    left_doc = left.document if isinstance(left, NZArchivedDiffSource) else left
    right_doc = right.document if isinstance(right, NZArchivedDiffSource) else right
    left_anchors = left.schedule_payload_anchors if isinstance(left, NZArchivedDiffSource) else None
    right_anchors = right.schedule_payload_anchors if isinstance(right, NZArchivedDiffSource) else None
    left_by_path = _index_source_nodes(left_doc)
    right_by_path = _index_source_nodes(right_doc)
    correspondences: list[NZSourceNodeCorrespondence] = []
    for path in sorted(set(left_by_path) | set(right_by_path)):
        correspondences.extend(
            _correspond_source_path(
                path,
                left_by_path.get(path, ()),
                right_by_path.get(path, ()),
                left_anchors,
                right_anchors,
            )
        )
    return _annotate_identity_order(left_doc, right_doc, tuple(correspondences))


def _agreement_row(correspondence: NZSourceNodeCorrespondence) -> NZAgreementRow:
    left = correspondence.left
    right = correspondence.right
    if correspondence.pairing == "ambiguous":
        status = "ambiguous"
    elif left is None and right is not None:
        status = "oracle_only"
    elif left is not None and right is None:
        status = "candidate_only"
    elif left is not None and right is not None:
        status = _node_agreement_status(left, right)
    else:
        raise RuntimeError("NZ source correspondence has no parsed node")
    return NZAgreementRow(
        path=correspondence.path,
        agreement_status=status,
        candidate_xml_id=left.xml_id if left is not None else "",
        oracle_xml_id=right.xml_id if right is not None else "",
        candidate_heading=left.heading if left is not None else "",
        oracle_heading=right.heading if right is not None else "",
        candidate_history_count=len(left.history) if left is not None else 0,
        oracle_history_count=len(right.history) if right is not None else 0,
        account_key=correspondence.account_key,
        order_inverted=correspondence.order_inverted,
    )


def _index_source_nodes(
    document: NZSourceDocument,
) -> dict[tuple[str, ...], tuple[_IndexedSourceNode, ...]]:
    indexed = duplicate_preserving_source_path_index(
        document.nodes,
        path_of=lambda node: node.path,
    )
    grouped: dict[tuple[str, ...], list[_IndexedSourceNode]] = {}
    for key, node in indexed.items():
        grouped.setdefault(key.source_path, []).append((key.occurrence, node))
    return {path: tuple(items) for path, items in grouped.items()}


def _correspond_source_path(
    path: tuple[str, ...],
    left_items: tuple[_IndexedSourceNode, ...],
    right_items: tuple[_IndexedSourceNode, ...],
    left_anchors: Mapping[str, NZSchedulePayloadAnchor] | None,
    right_anchors: Mapping[str, NZSchedulePayloadAnchor] | None,
) -> tuple[NZSourceNodeCorrespondence, ...]:
    if len(left_items) <= 1 and len(right_items) <= 1:
        rows = (
            _correspondence(
                path,
                left_items[0] if left_items else None,
                right_items[0] if right_items else None,
                "paired",
            ),
        )
        return rows

    used_left: set[int] = set()
    used_right: set[int] = set()
    rows_list: list[NZSourceNodeCorrespondence] = []

    def pair_by[Key](
        left_key: Callable[[NZSourceNode], Key | None],
        right_key: Callable[[NZSourceNode], Key | None],
        *,
        anonymous_only: bool = False,
    ) -> None:
        # Both singleton indexes use the original groups, not the remainder.
        left_singletons = _singletons_by(left_items, left_key)
        right_singletons = _singletons_by(right_items, right_key)
        for key in left_singletons.keys() & right_singletons.keys():
            left_item = left_singletons[key]
            right_item = right_singletons[key]
            if anonymous_only and (left_item[1].xml_id or right_item[1].xml_id):
                continue
            rows_list.append(_correspondence(path, left_item, right_item, "paired"))
            used_left.add(left_item[0])
            used_right.add(right_item[0])

    pair_by(_source_xml_id, _source_xml_id)
    if left_anchors and right_anchors:
        # The original group supplies the quoted label; paths are used here
        # only within each capture to read its publisher heading anchor.
        pair_by(
            lambda node: left_anchors.get(node.xml_path) if node.label else None,
            lambda node: right_anchors.get(node.xml_path) if node.label else None,
            anonymous_only=True,
        )

    remaining_left = tuple(item for item in left_items if item[0] not in used_left)
    remaining_right = tuple(item for item in right_items if item[0] not in used_right)
    rows_list.extend(_correspond_unresolved_remainder(path, remaining_left, remaining_right))
    _require_accounted(path, left_items, right_items, rows_list)
    rows_list.sort(key=lambda row: row.account_key)
    return tuple(rows_list)


def _source_xml_id(node: NZSourceNode) -> str | None:
    return node.xml_id or None


def _singletons_by[Key](
    items: tuple[_IndexedSourceNode, ...], key_of: Callable[[NZSourceNode], Key | None],
) -> dict[Key, _IndexedSourceNode]:
    singletons: dict[Key, _IndexedSourceNode] = {}
    repeated: set[Key] = set()
    for item in items:
        key = key_of(item[1])
        if key is None or key in repeated:
            continue
        if key in singletons:
            repeated.add(key)
            del singletons[key]
        else:
            singletons[key] = item
    return singletons


def _correspond_unresolved_remainder(
    path: tuple[str, ...],
    left_items: tuple[_IndexedSourceNode, ...],
    right_items: tuple[_IndexedSourceNode, ...],
) -> tuple[NZSourceNodeCorrespondence, ...]:
    """Account the duplicate-path remainder without using text as a key.

    Both sides nonempty is one ambiguous group, even when one node remains
    on each side. A one-sided remainder stays added or removed.
    """

    rows: list[NZSourceNodeCorrespondence] = []
    if left_items and right_items:
        for item in left_items:
            rows.append(_correspondence(path, item, None, "ambiguous"))
        for item in right_items:
            rows.append(_correspondence(path, None, item, "ambiguous"))
        return tuple(rows)
    for item in left_items:
        rows.append(_correspondence(path, item, None, "paired"))
    for item in right_items:
        rows.append(_correspondence(path, None, item, "paired"))
    return tuple(rows)


def _annotate_identity_order(
    left: NZSourceDocument,
    right: NZSourceDocument,
    rows: tuple[NZSourceNodeCorrespondence, ...],
) -> tuple[NZSourceNodeCorrespondence, ...]:
    """Mark identity pairs whose relative document order is inverted.

    Pairs are ordered by the before document ordinal. A descent in the after
    ordinal is an order conflict for that adjacent pair of pairs. Ambiguous
    and one-sided rows are not pairs, so they do not invent a reordering.
    """

    left_ordinal = {id(node): index for index, node in enumerate(left.nodes)}
    right_ordinal = {id(node): index for index, node in enumerate(right.nodes)}
    paired: list[tuple[int, int, int]] = []
    for index, row in enumerate(rows):
        if row.pairing != "paired" or row.left is None or row.right is None:
            continue
        paired.append((left_ordinal[id(row.left)], right_ordinal[id(row.right)], index))
    paired.sort()
    inverted: set[int] = set()
    for earlier, later in zip(paired, paired[1:], strict=False):
        if earlier[1] > later[1]:
            inverted.add(earlier[2])
            inverted.add(later[2])
    if not inverted:
        return rows
    return tuple(
        replace(row, order_inverted=True) if index in inverted else row
        for index, row in enumerate(rows)
    )


def _correspondence(
    path: tuple[str, ...],
    left: _IndexedSourceNode | None,
    right: _IndexedSourceNode | None,
    pairing: NZCorrespondencePairing,
) -> NZSourceNodeCorrespondence:
    left_occurrence = None if left is None else left[0]
    right_occurrence = None if right is None else right[0]
    if pairing == "ambiguous":
        if left is not None:
            account_key = f"ambiguous:left:{left_occurrence}"
        else:
            account_key = f"ambiguous:right:{right_occurrence}"
    else:
        account_key = f"paired:{_occurrence_token(left_occurrence)}:{_occurrence_token(right_occurrence)}"
    return NZSourceNodeCorrespondence(
        path=path,
        left=None if left is None else left[1],
        right=None if right is None else right[1],
        pairing=pairing,
        account_key=account_key,
    )


def _occurrence_token(occurrence: int | None) -> str:
    if occurrence is None:
        return "-"
    return str(occurrence)


def _require_accounted(
    path: tuple[str, ...],
    left_items: tuple[_IndexedSourceNode, ...],
    right_items: tuple[_IndexedSourceNode, ...],
    rows: list[NZSourceNodeCorrespondence],
) -> None:
    left_ids = [id(row.left) for row in rows if row.left is not None]
    right_ids = [id(row.right) for row in rows if row.right is not None]
    if len(left_ids) != len(left_items) or len(set(left_ids)) != len(left_items):
        raise RuntimeError(f"NZ source correspondence dropped a left node at {path!r}")
    if len(right_ids) != len(right_items) or len(set(right_ids)) != len(right_items):
        raise RuntimeError(f"NZ source correspondence dropped a right node at {path!r}")


def _format_exact_ratio(value: object) -> str:
    if type(value) is not float:
        return "none"
    return f"{value:.6f}"


def _counts(values: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__none__")
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def main(args: Any) -> None:
    if getattr(args, "from_actual_replay", False):
        if not getattr(args, "work_id", ""):
            raise SystemExit("nz-corpus agreement --from-actual-replay requires --work-id")
        _main_from_actual_replay(args)
        return
    if not args.candidate_xml_locator or not args.oracle_xml_locator:
        raise SystemExit(
            "nz-corpus agreement requires --candidate-xml-locator and "
            "--oracle-xml-locator (or use --from-actual-replay --work-id)"
        )
    report = compare_archived_xml(
        db_path=Path(args.db),
        candidate_xml_locator=args.candidate_xml_locator,
        oracle_xml_locator=args.oracle_xml_locator,
        candidate_version_id=args.candidate_version_id or "",
        oracle_version_id=args.oracle_version_id or "",
    )
    if args.json:
        print(json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2))
        return
    summary = report.summary()
    print(
        f"agreement_status={summary['agreement_status']} rows={summary['rows']} "
        f"exact_ratio={_format_exact_ratio(summary['exact_ratio'])} "
        f"order_inverted={summary['order_inverted']} status_counts={summary['status_counts']}"
    )
    print(
        "residual_family_counts="
        f"{_counts(residual.family for residual in report.agreement_residuals())}"
    )
    for row in report.rows[: args.limit]:
        if row.agreement_status == "exact":
            continue
        print(
            f"{row.agreement_status}\t{'/'.join(row.path)}\t"
            f"{row.candidate_heading or '-'} -> {row.oracle_heading or '-'}"
        )


def _main_from_actual_replay(args: Any) -> None:
    families = None
    families_arg = getattr(args, "families", "") or ""
    if families_arg and families_arg != "all":
        families = tuple(part.strip() for part in families_arg.split(",") if part.strip())
    report = compare_actual_replay_to_oracle(
        db_path=Path(args.db),
        work_id=args.work_id,
        families=families,
    )
    if args.json:
        print(json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2))
        return
    summary = report.summary()
    print(
        f"work_id={summary['work_id']} families={','.join(summary['families'])} "
        f"transitions_compared={summary['transitions_compared']}"
    )
    print(f"transition_residual_family_counts={summary['transition_residual_family_counts']}")
    print(f"refusal_residual_family_counts={summary['refusal_residual_family_counts']}")
    for transition in report.transitions[: args.limit]:
        trans_summary = transition.report.summary()
        print(
            f"TRANSITION\t{transition.amendment_date_iso}\t"
            f"before={transition.before_version_id}\toracle={transition.oracle_version_id}\t"
            f"agreement_status={trans_summary['agreement_status']}\t"
            f"exact_ratio={_format_exact_ratio(trans_summary['exact_ratio'])}\t"
            f"order_inverted={trans_summary['order_inverted']}\t"
            f"family_counts={_counts(r.family for r in transition.report.agreement_residuals())}"
        )
