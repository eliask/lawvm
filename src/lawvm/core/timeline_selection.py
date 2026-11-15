"""Version-selection helpers and carriers for timeline queries."""

import datetime as dt
import json
from dataclasses import dataclass, field
from enum import StrEnum
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, ClassVar, Literal, NamedTuple

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineInfluenceQuery, TimelineRequiredEffectInfluenceAccount

from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT, branch_context_from_source

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.timeline_plan import TimelineHistoryOrderPolicy
from lawvm.core.timeline_identity import (
    timeline_identity_hash,
    timeline_identity_hex_digest,
)

VersionSelectionStatus = Literal[
    "selected", "absent", "ambiguous_missing_scope", "ambiguous_equal_rank"
]
VersionSelectionRail = Literal[
    "overlay",
    "background",
    "absent",
    "ambiguous_missing_scope",
    "ambiguous_equal_rank",
]
VersionSelectionConflictKind = Literal[
    "same_source_equal_rank",
    "cross_source_same_moment",
]
_VERSION_SELECTION_STATUSES = frozenset(
    {"selected", "absent", "ambiguous_missing_scope", "ambiguous_equal_rank"}
)
_VERSION_SELECTION_RAILS = frozenset(
    {
        "overlay",
        "background",
        "absent",
        "ambiguous_missing_scope",
        "ambiguous_equal_rank",
    }
)
_QUERY_TYPES = frozenset({"governing", "in_force"})
_ISO_DATE_RE = compile_classifier_regex(
    r"^\d{4}-\d{2}-\d{2}$",
    classifier_id="core.timeline_selection.iso_date",
)
_BASE_SENTINEL_DATE = "0000-00-00"
VERSION_SELECTION_COVERAGE_RULE_ID = "core.version_selection_coverage.carrier_shape_v1"
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR = (
    "lawvm_materialize_as_absent_under_detached_horizon"
)

def _validate_query_type(query_type: str) -> None:
    if not isinstance(query_type, str) or query_type not in _QUERY_TYPES:
        raise ValueError(f"query_type must be one of {sorted(_QUERY_TYPES)!r}")


def _validate_query_date(value: str, *, field: str) -> None:
    if value == _BASE_SENTINEL_DATE:
        return
    if not isinstance(value, str) or not _ISO_DATE_RE.fullmatch(value):
        raise ValueError(f"{field} must be an exact YYYY-MM-DD date")
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a real calendar date") from exc


def _validate_selection_query(
    *,
    as_of: str,
    query_type: str,
    expires_as_of: str = "",
) -> None:
    _validate_query_date(as_of, field="as_of")
    if expires_as_of:
        _validate_query_date(expires_as_of, field="expires_as_of")
    _validate_query_type(query_type)


def validate_selection_query(
    *,
    as_of: str,
    query_type: str,
    expires_as_of: str = "",
) -> None:
    """Validate the shared PIT query rail for result/certificate carriers.

    Selection and materialization certificates must reject the same malformed
    dates and query types as the execution path.  Keep the canonical check in
    this module so a wire carrier cannot accept a query that replay would
    reject (or vice versa).
    """

    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )


def _validate_coverage_query(*, as_of: str, query_type: str) -> None:
    try:
        _validate_selection_query(as_of=as_of, query_type=query_type)
    except ValueError as exc:
        raise ValueError(
            f"{VERSION_SELECTION_COVERAGE_RULE_ID}: invalid selection query: {exc}"
        ) from exc


def _validate_coverage_date(value: str, *, field: str) -> None:
    if not value:
        return
    try:
        _validate_query_date(value, field=field)
    except ValueError as exc:
        raise ValueError(f"{VERSION_SELECTION_COVERAGE_RULE_ID}: {exc}") from exc


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VersionSelectionCoverage:
    """Positive certificate explaining one version-selection decision."""

    address: LegalAddress
    as_of: str
    query_type: str
    territory: str | None = None
    selected_rail: VersionSelectionRail = "absent"
    candidate_count: int = 0
    selected_effective: str = ""
    selected_enacted: str = ""
    required_dimensions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("VersionSelectionCoverage.address must be LegalAddress")
        if not isinstance(self.as_of, str) or not self.as_of:
            raise ValueError("VersionSelectionCoverage.as_of must be a non-empty string")
        if not isinstance(self.query_type, str) or not self.query_type:
            raise ValueError("VersionSelectionCoverage.query_type must be a non-empty string")
        _validate_coverage_query(as_of=self.as_of, query_type=self.query_type)
        if self.territory is not None and not isinstance(self.territory, str):
            raise TypeError("VersionSelectionCoverage.territory must be a string or None")
        if self.selected_rail not in _VERSION_SELECTION_RAILS:
            raise ValueError(
                "VersionSelectionCoverage.selected_rail must be one of "
                f"{sorted(_VERSION_SELECTION_RAILS)!r}"
            )
        if not isinstance(self.candidate_count, int) or isinstance(self.candidate_count, bool):
            raise TypeError("VersionSelectionCoverage.candidate_count must be an integer")
        if self.candidate_count < 0:
            raise ValueError("VersionSelectionCoverage.candidate_count must be non-negative")
        if not isinstance(self.selected_effective, str):
            raise TypeError("VersionSelectionCoverage.selected_effective must be a string")
        if not isinstance(self.selected_enacted, str):
            raise TypeError("VersionSelectionCoverage.selected_enacted must be a string")
        _validate_coverage_date(self.selected_effective, field="selected_effective")
        _validate_coverage_date(self.selected_enacted, field="selected_enacted")
        if isinstance(self.required_dimensions, str):
            raise TypeError(
                "VersionSelectionCoverage.required_dimensions must be an iterable of strings, "
                "not a string"
            )
        object.__setattr__(self, "required_dimensions", tuple(self.required_dimensions))
        if any(not isinstance(dimension, str) or not dimension for dimension in self.required_dimensions):
            raise ValueError(
                "VersionSelectionCoverage.required_dimensions must contain non-empty strings"
            )
        if self.selected_rail in {"overlay", "background"}:
            if self.candidate_count < 1:
                raise ValueError(
                    "VersionSelectionCoverage selected rails require at least one candidate"
                )
            if not self.selected_effective:
                raise ValueError(
                    "VersionSelectionCoverage.selected_effective is required for selected rails"
                )
            if self.required_dimensions:
                raise ValueError(
                    "VersionSelectionCoverage selected rails cannot carry required_dimensions"
                )
        elif self.selected_rail == "ambiguous_missing_scope":
            if self.candidate_count < 1:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_missing_scope requires candidates"
                )
            if not self.required_dimensions:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_missing_scope requires required_dimensions"
                )
            if self.selected_effective or self.selected_enacted:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_missing_scope cannot carry selected dates"
                )
        elif self.selected_rail == "ambiguous_equal_rank":
            if self.candidate_count < 2:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_equal_rank requires at least two candidates"
                )
            if self.required_dimensions:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_equal_rank cannot carry required_dimensions"
                )
            if self.selected_effective or self.selected_enacted:
                raise ValueError(
                    "VersionSelectionCoverage ambiguous_equal_rank cannot carry selected dates"
                )
        else:  # absent
            if self.required_dimensions:
                raise ValueError(
                    "VersionSelectionCoverage absent rail cannot carry required_dimensions"
                )
            if self.selected_effective or self.selected_enacted:
                raise ValueError(
                    "VersionSelectionCoverage absent rail cannot carry selected dates"
                )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VersionSelectionResult:
    """Explicit selection result that preserves every known ambiguity."""

    selection_status: VersionSelectionStatus
    version: ProvisionVersion | None = None
    required_dimensions: tuple[str, ...] = ()
    precedence_conflicts: tuple[VersionSelectionConflict, ...] = ()
    certificate: VersionSelectionCoverage | None = None

    def __post_init__(self) -> None:
        if self.selection_status not in _VERSION_SELECTION_STATUSES:
            raise ValueError(
                "VersionSelectionResult.selection_status must be one of "
                f"{sorted(_VERSION_SELECTION_STATUSES)!r}"
            )
        if self.version is not None and not isinstance(self.version, ProvisionVersion):
            raise TypeError("VersionSelectionResult.version must be ProvisionVersion or None")
        if isinstance(self.required_dimensions, str):
            raise TypeError(
                "VersionSelectionResult.required_dimensions must be an iterable of strings, "
                "not a string"
            )
        object.__setattr__(self, "required_dimensions", tuple(self.required_dimensions))
        object.__setattr__(self, "precedence_conflicts", tuple(self.precedence_conflicts))
        if any(not isinstance(dimension, str) or not dimension for dimension in self.required_dimensions):
            raise ValueError(
                "VersionSelectionResult.required_dimensions must contain non-empty strings"
            )
        if self.selection_status != "ambiguous_missing_scope" and self.required_dimensions:
            raise ValueError(
                "VersionSelectionResult required_dimensions require "
                "ambiguous_missing_scope"
            )
        if self.certificate is not None and not isinstance(
            self.certificate, VersionSelectionCoverage
        ):
            raise TypeError(
                "VersionSelectionResult.certificate must be VersionSelectionCoverage or None"
            )
        if any(
            not isinstance(conflict, VersionSelectionConflict)
            for conflict in self.precedence_conflicts
        ):
            raise TypeError(
                "VersionSelectionResult.precedence_conflicts must contain "
                "VersionSelectionConflict"
            )
        if self.selection_status != "ambiguous_equal_rank" and self.precedence_conflicts:
            raise ValueError(
                "VersionSelectionResult precedence_conflicts require ambiguous_equal_rank"
            )
        if self.selection_status == "selected":
            if self.version is None:
                raise ValueError("VersionSelectionResult selected status requires a version")
            if self.certificate is not None:
                if self.certificate.selected_rail not in {"overlay", "background"}:
                    raise ValueError(
                        "VersionSelectionResult selected certificate must use overlay/background rail"
                    )
                if self.certificate.selected_effective != self.version.effective:
                    raise ValueError(
                        "VersionSelectionResult certificate selected_effective "
                        "must match version.effective"
                    )
                if self.certificate.selected_enacted != self.version.enacted:
                    raise ValueError(
                        "VersionSelectionResult certificate selected_enacted "
                        "must match version.enacted"
                    )
            return
        if self.version is not None:
            raise ValueError("VersionSelectionResult non-selected status cannot carry a version")
        if self.selection_status == "ambiguous_missing_scope" and not self.required_dimensions:
            raise ValueError(
                "VersionSelectionResult ambiguous_missing_scope requires required_dimensions"
            )
        if self.selection_status == "ambiguous_equal_rank" and not self.precedence_conflicts:
            raise ValueError(
                "VersionSelectionResult ambiguous_equal_rank requires precedence_conflicts"
            )
        if self.certificate is not None and self.certificate.selected_rail != self.selection_status:
            raise ValueError(
                "VersionSelectionResult non-selected certificate rail must match result status"
            )
        if (
            self.certificate is not None
            and self.certificate.required_dimensions != self.required_dimensions
        ):
            raise ValueError(
                "VersionSelectionResult certificate required_dimensions must match result"
            )

    @property
    def is_ambiguous(self) -> bool:
        """Whether selection deliberately withheld a candidate."""
        return self.selection_status in {
            "ambiguous_missing_scope",
            "ambiguous_equal_rank",
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VersionSelectionCandidateState:
    """Legal-state and provenance dimensions one selection candidate carries."""

    source: OperationSource | None
    operation_sequence: int
    content_hash: str
    expires: str
    applicability: tuple[ScopePredicate, ...]
    replay_origin: (
        ProvisionWriteOrigin | CommittedContributionWriteOrigin | None
    ) = None
    # Complete legal content, including attributes and child structure, plus
    # the ownership field materialization reads. Empty only for a hand-built
    # state that never entered ``_candidate_state``.
    materialization_hash: str = ""

    def __post_init__(self) -> None:
        if self.source is not None and not isinstance(self.source, OperationSource):
            raise TypeError(
                "VersionSelectionCandidateState.source must be OperationSource or None"
            )
        if type(self.operation_sequence) is not int:
            raise TypeError(
                "VersionSelectionCandidateState.operation_sequence must be an integer"
            )
        if self.operation_sequence < 0:
            raise ValueError(
                "VersionSelectionCandidateState.operation_sequence must be non-negative"
            )
        if not isinstance(self.content_hash, str) or not self.content_hash:
            raise ValueError("VersionSelectionCandidateState.content_hash must be non-empty")
        if not isinstance(self.expires, str):
            raise TypeError("VersionSelectionCandidateState.expires must be a string")
        object.__setattr__(self, "applicability", tuple(self.applicability))
        if any(
            not isinstance(predicate, ScopePredicate)
            for predicate in self.applicability
        ):
            raise TypeError(
                "VersionSelectionCandidateState.applicability must contain ScopePredicate"
            )
        if self.replay_origin is not None and type(self.replay_origin) not in (
            ProvisionWriteOrigin,
            CommittedContributionWriteOrigin,
        ):
            raise TypeError(
                "VersionSelectionCandidateState.replay_origin must be exactly "
                "ProvisionWriteOrigin, CommittedContributionWriteOrigin, or None"
            )

    @property
    def source_statute(self) -> str:
        """Return the source work identity used by source-local precedence."""
        if self.source is not None:
            return self.source.statute_id
        origin = self.replay_origin
        if type(origin) is CommittedContributionWriteOrigin:
            return origin.affecting_work_id
        return ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VersionSelectionConflict:
    """Selection candidates whose winner lacks an owned precedence proof."""

    address: LegalAddress
    conflict_kind: VersionSelectionConflictKind
    effective: str
    enacted: str
    variant_kind: str
    candidate_states: tuple[VersionSelectionCandidateState, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("VersionSelectionConflict.address must be LegalAddress")
        if self.conflict_kind not in {
            "same_source_equal_rank",
            "cross_source_same_moment",
        }:
            raise ValueError("VersionSelectionConflict.conflict_kind is not supported")
        if not isinstance(self.effective, str) or not self.effective:
            raise ValueError("VersionSelectionConflict.effective must be non-empty")
        if not isinstance(self.enacted, str):
            raise TypeError("VersionSelectionConflict.enacted must be a string")
        if not isinstance(self.variant_kind, str) or not self.variant_kind:
            raise ValueError("VersionSelectionConflict.variant_kind must be non-empty")
        object.__setattr__(self, "candidate_states", tuple(self.candidate_states))
        if len(self.candidate_states) < 2:
            raise ValueError("VersionSelectionConflict requires at least two candidate states")
        if any(
            not isinstance(candidate, VersionSelectionCandidateState)
            for candidate in self.candidate_states
        ):
            raise TypeError(
                "VersionSelectionConflict.candidate_states must contain "
                "VersionSelectionCandidateState"
            )
        if len(set(self.candidate_states)) < 2:
            raise ValueError(
                "VersionSelectionConflict requires at least two distinct candidate states"
            )
        source_count = len(self.source_statutes)
        if self.conflict_kind == "same_source_equal_rank" and source_count != 1:
            raise ValueError(
                "same_source_equal_rank conflict requires exactly one source statute"
            )
        if self.conflict_kind == "cross_source_same_moment" and source_count < 2:
            raise ValueError(
                "cross_source_same_moment conflict requires at least two source statutes"
            )

    @property
    def candidate_count(self) -> int:
        return len(self.candidate_states)

    @property
    def source_statutes(self) -> tuple[str, ...]:
        return tuple(sorted({candidate.source_statute for candidate in self.candidate_states}))

    @property
    def operation_sequences(self) -> tuple[int, ...]:
        return tuple(
            sorted({candidate.operation_sequence for candidate in self.candidate_states})
        )

    @property
    def content_hashes(self) -> tuple[str, ...]:
        return tuple(sorted({candidate.content_hash for candidate in self.candidate_states}))


class VersionSelectionAmbiguityError(ValueError):
    """Raised when a compatibility selector cannot return typed ambiguity."""

    conflicts: tuple[VersionSelectionConflict, ...]

    def __init__(self, conflicts: tuple[VersionSelectionConflict, ...]) -> None:
        if not conflicts:
            raise ValueError("VersionSelectionAmbiguityError requires conflicts")
        self.conflicts = tuple(conflicts)
        super().__init__(
            "version selection cannot choose a candidate without a precedence proof; "
            f"conflicts={tuple(conflict.conflict_kind for conflict in conflicts)!r}"
        )


def _day_before_iso(iso_date: str) -> str:
    """ISO date one day before ``iso_date``; passthrough for non-date strings.

    Used to name the LAST in-force day of a version under the exclusive
    ``expires`` convention (in force on [effective, expires), so the last
    in-force day is ``expires - 1``).
    """
    import datetime as _dt

    try:
        return (_dt.date.fromisoformat(iso_date) - _dt.timedelta(days=1)).isoformat()
    except ValueError:
        return iso_date


def content_is_repeal_placeholder(content: IRNode | None) -> bool:
    """Return whether timeline content is a repeal placeholder node."""
    if content is None:
        return False
    return content.attrs.get("lawvm_repeal_placeholder") == "1"


def _projects_as_absent_under_detached_horizon(content: IRNode | None) -> bool:
    if content is None:
        return False
    return content.attrs.get(_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR) == "1"


def _suppress_untagged_repeal_across_detached_horizon(
    version: ProvisionVersion,
    *,
    as_of: str,
    expires_as_of: str,
) -> bool:
    """Return whether an untagged repeal sits strictly between expiry and as_of.

    Official consolidation may extend ``as_of`` to an oracle-version repeal
    while keeping expiry at the snapshot cutoff.  A silent ``content=None``
    tombstone cannot carry the detached-horizon attribute, so the repeal that
    sits ON the materialization coordinate must stay selectable.  Repeals
    strictly inside ``(expires_as_of, as_of)`` stay suppressed unless marked.
    """
    if not expires_as_of or as_of <= expires_as_of:
        return False
    if version.effective <= expires_as_of or version.effective >= as_of:
        return False
    if not (
        version.content is None or content_is_repeal_placeholder(version.content)
    ):
        return False
    return not _projects_as_absent_under_detached_horizon(version.content)


def _eligible_prevalidated(
    v: ProvisionVersion,
    as_of: str,
    query_type: str,
    expires_as_of: str = "",
) -> bool:
    """Check temporal eligibility after the caller validated the query boundary."""
    expiry_horizon = expires_as_of or as_of
    return (
        v.effective <= as_of
        and (query_type != "in_force" or not v.enacted or v.enacted <= as_of)
        and (not v.expires or v.expires > expiry_horizon)
        and not (v.variant_kind == "temporary" and v.expires == as_of)
    )


def eligible(
    v: ProvisionVersion,
    as_of: str,
    query_type: str,
    expires_as_of: str = "",
) -> bool:
    """Check whether a version is eligible, validating direct callers first.

    Higher-level selectors use the prevalidated fast path below after their
    query boundary has been checked.  Keeping this public helper fail-loud is
    important: an unknown query type must not silently take the governing rail,
    and a malformed date must not be compared lexically as if it were legal
    time.  This is the temporal-selection boundary rule
    ``timeline_selection.eligible_query_validation_v1``.
    """
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    return _eligible_prevalidated(v, as_of, query_type, expires_as_of=expires_as_of)


def _latest_candidates(versions: list[ProvisionVersion]) -> list[ProvisionVersion]:
    """Return exactly the candidates at the production selection frontier."""
    if not versions:
        return []
    if len(versions) == 1:
        return list(versions)

    latest_date = max((version.effective, version.enacted) for version in versions)
    latest_date_versions = [
        version
        for version in versions
        if (version.effective, version.enacted) == latest_date
    ]
    max_sequence_by_source: dict[str, int] = {}
    for version in latest_date_versions:
        # Canonical owner, not a local re-derivation: a contribution carries
        # source=None, so an inline empty-source key here would merge distinct
        # affecting works into one rank group and drop one of them before any
        # later equality check could see them.
        source_statute = version_source_grouping_key(version)
        max_sequence_by_source[source_statute] = max(
            max_sequence_by_source.get(source_statute, -1),
            version.operation_sequence,
        )
    return [
        version
        for version in latest_date_versions
        if version.operation_sequence
        == max_sequence_by_source[version_source_grouping_key(version)]
    ]


def _content_hash(
    version: ProvisionVersion,
    cache: dict[int, tuple[IRNode, str]] | None = None,
) -> str:
    if version.content is None:
        return "<absent>"
    node = version.content
    if cache is not None:
        cached = cache.get(id(node))
        if cached is not None and cached[0] is node:
            return cached[1]
    digest = irnode_content_hash(node)
    if cache is not None:
        cache[id(node)] = (node, digest)
    return digest


def _operation_source_sort_key(
    source: OperationSource | None,
    cache: dict[int, tuple[OperationSource, str]] | None = None,
) -> str:
    """Return a deterministic total-order key for a complete source witness."""
    if source is None:
        return "null"
    if cache is not None:
        cached = cache.get(id(source))
        if cached is not None and cached[0] is source:
            return cached[1]
    # Local JSON projection only: the typed OperationSource remains the carrier.
    payload: dict[str, JsonValue] = {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": [
            {
                "source_statute_id": override.source_statute_id,
                "source_title": override.source_title,
                "enacted": override.enacted,
                "effective": override.effective,
                "new_expires": override.new_expires,
                "section_labels": sorted(override.section_labels),
            }
            for override in source.expiry_chain
        ],
        "raw_text": source.raw_text,
        "source_anchor": (
            None
            if source.source_anchor is None
            else {
                "source_artifact_id": source.source_anchor.source_artifact_id,
                "byte_offset": source.source_anchor.byte_offset,
                "byte_len": source.source_anchor.byte_len,
                "quote_hash": source.source_anchor.quote_hash,
            }
        ),
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if cache is not None:
        cache[id(source)] = (source, encoded)
    return encoded


def _materialization_hash(
    version: ProvisionVersion,
    cache: dict[int, tuple[IRNode | None, str, str]] | None = None,
) -> str:
    """Hash the projection materialization actually consumes.

    ``irnode_content_hash`` is flattened text. ``structural_subtree_hash``
    omits attributes. Selection equivalence uses ``IRNode.to_jsonable_dict``,
    which keeps kind, label, text, attributes, and child order, together with
    ``snapshot_ownership``.
    """
    node = version.content
    ownership = version.snapshot_ownership
    if cache is not None and node is not None:
        cached = cache.get(id(node))
        if cached is not None and cached[0] is node and cached[1] == ownership:
            return cached[2]
    if node is None:
        projected: JsonValue = None
    else:
        projected = node.to_jsonable_dict()
    payload: JsonValue = {
        "content": projected,
        "snapshot_ownership": ownership,
    }
    digest = timeline_identity_hex_digest(
        payload,
        path="timeline.selection.materialization",
    )
    if cache is not None and node is not None:
        cache[id(node)] = (node, ownership, digest)
    return digest


def _candidate_state(
    version: ProvisionVersion,
    content_hash_cache: dict[int, tuple[IRNode, str]] | None = None,
    materialization_hash_cache: dict[int, tuple[IRNode | None, str, str]] | None = None,
) -> VersionSelectionCandidateState:
    return VersionSelectionCandidateState(
        source=version.source,
        operation_sequence=version.operation_sequence,
        content_hash=_content_hash(version, content_hash_cache),
        expires=version.expires,
        applicability=tuple(
            sorted(
                version.applicability,
                key=lambda predicate: (
                    predicate.dimension,
                    tuple(sorted(predicate.includes)),
                ),
            )
        ),
        # Carry the exact closed origin species.  Narrowing a contribution to
        # None here would erase provenance and make distinct affecting works
        # look identical under candidate equality.
        replay_origin=version.replay_origin,
        materialization_hash=_materialization_hash(version, materialization_hash_cache),
    )


class _ReplayOriginSortKey(NamedTuple):
    op_id: str
    action: str
    original_root: str
    original_path: tuple[tuple[str, str], ...]
    original_ordinals: tuple[tuple[int, int], ...]
    landed_root: str
    landed_path: tuple[tuple[str, str], ...]
    landed_ordinals: tuple[tuple[int, int], ...]
    destination_root: str
    destination_path: tuple[tuple[str, str], ...]
    destination_ordinals: tuple[tuple[int, int], ...]
    resolved_effective: str


def _replay_origin_sort_key(
    origin: ProvisionWriteOrigin | None,
) -> _ReplayOriginSortKey:
    if origin is None:
        return _ReplayOriginSortKey(
            "", "", "", (), (), "", (), (), "", (), (), ""
        )
    return _ReplayOriginSortKey(
        origin.op_id,
        origin.action.value,
        origin.original_target.root or "",
        origin.original_target.path,
        origin.original_target.ordinals,
        origin.landed_target.root or "",
        origin.landed_target.path,
        origin.landed_target.ordinals,
        (
            ""
            if origin.declared_destination is None
            else origin.declared_destination.root or ""
        ),
        (
            ()
            if origin.declared_destination is None
            else origin.declared_destination.path
        ),
        (
            ()
            if origin.declared_destination is None
            else origin.declared_destination.ordinals
        ),
        origin.resolved_effective,
    )


class _CandidateStateSortKey(NamedTuple):
    source_statute: str
    operation_sequence: int
    content_hash: str
    expires: str
    applicability: tuple[tuple[str, tuple[str, ...]], ...]
    operation_source: str
    replay_origin: _ReplayOriginSortKey
    # Trailing discriminator: empty for operation/None so relative ordering
    # among existing operation candidates stays unchanged.
    contribution_origin_root: str
    materialization_hash: str


def _candidate_state_sort_key(
    state: VersionSelectionCandidateState,
    source_key_cache: dict[int, tuple[OperationSource, str]] | None = None,
) -> _CandidateStateSortKey:
    origin = state.replay_origin
    if type(origin) is CommittedContributionWriteOrigin:
        operation_origin = None
        contribution_root = origin.origin_root
    elif type(origin) is ProvisionWriteOrigin or origin is None:
        operation_origin = origin
        contribution_root = ""
    else:
        raise TypeError(
            "candidate replay origin must be exactly ProvisionWriteOrigin, "
            "CommittedContributionWriteOrigin, or None"
        )
    return _CandidateStateSortKey(
        state.source_statute,
        state.operation_sequence,
        state.content_hash,
        state.expires,
        tuple(
            (predicate.dimension, tuple(sorted(predicate.includes)))
            for predicate in state.applicability
        ),
        _operation_source_sort_key(state.source, source_key_cache),
        _replay_origin_sort_key(operation_origin),
        contribution_root,
        state.materialization_hash,
    )


def _selection_conflicts(
    address: LegalAddress,
    candidates: list[ProvisionVersion],
) -> tuple[VersionSelectionConflict, ...]:
    """Prove that a candidate frontier has at most one semantic owner."""
    if len(candidates) < 2:
        return ()

    # One frontier call can hash the same frozen content node and dump the
    # same frozen OperationSource more than once (per source group, then
    # again across groups). Both encodings are pure, so identity reuse does
    # not change bytes or which candidate wins. "<absent>" stays uncached.
    content_hash_cache: dict[int, tuple[IRNode, str]] = {}
    materialization_hash_cache: dict[int, tuple[IRNode | None, str, str]] = {}
    source_key_cache: dict[int, tuple[OperationSource, str]] = {}

    def candidate_state(version: ProvisionVersion) -> VersionSelectionCandidateState:
        return _candidate_state(
            version,
            content_hash_cache,
            materialization_hash_cache,
        )

    def candidate_sort_key(
        state: VersionSelectionCandidateState,
    ) -> _CandidateStateSortKey:
        return _candidate_state_sort_key(state, source_key_cache)

    groups_by_source: dict[str, list[ProvisionVersion]] = {}
    source_order: list[str] = []
    for version in candidates:
        source_statute = _source_statute_id(version)
        if source_statute not in groups_by_source:
            groups_by_source[source_statute] = []
            source_order.append(source_statute)
        groups_by_source[source_statute].append(version)

    conflicts: list[VersionSelectionConflict] = []
    for source_statute in source_order:
        source_candidates = groups_by_source[source_statute]
        candidate_states = tuple(
            sorted(
                (candidate_state(version) for version in source_candidates),
                key=candidate_sort_key,
            )
        )
        if len(set(candidate_states)) < 2:
            continue
        # Conflict envelope only — shared effective/enacted/variant across the
        # equal-rank group; not a winner admission.
        representative, *_ = source_candidates
        conflicts.append(
            VersionSelectionConflict(
                address=address,
                conflict_kind="same_source_equal_rank",
                effective=representative.effective,
                enacted=representative.enacted,
                variant_kind=representative.variant_kind,
                candidate_states=candidate_states,
            )
        )

    if len(groups_by_source) > 1:
        representative, *_ = candidates
        conflicts.append(
            VersionSelectionConflict(
                address=address,
                conflict_kind="cross_source_same_moment",
                effective=representative.effective,
                enacted=representative.enacted,
                variant_kind=representative.variant_kind,
                candidate_states=tuple(
                    sorted(
                        (candidate_state(version) for version in candidates),
                        key=candidate_sort_key,
                    )
                ),
            )
        )
    return tuple(conflicts)


class TimelineOccurrenceCompetitionOutcome(StrEnum):
    """Closed trichotomy over one address/frontier's candidate competition.

    history-input architecture v2 `complete-history` scope 4 requires typed internal outcomes for
    same-instant competition, same-source state equivalence, and exact
    repeated-occurrence disposition that reproduce current selection
    behaviour bit-for-bit. This enum names the exact trichotomy the
    incumbent :func:`_selection_conflicts` already proves (`active-frontier`, `candidate-identity`):
    fewer than two candidates, or one source group whose candidate states
    are all identical, is never a conflict (``NOT_COMPETING`` /
    ``SUPPRESSED_STATE_EQUIVALENT``); any distinct-state group -- same
    source or cross source -- remains ``WITHHELD_CONFLICT``. It is a pure
    classification of the already-computed conflict tuple, not a second
    independent computation.
    """

    NOT_COMPETING = "not_competing"
    SUPPRESSED_STATE_EQUIVALENT = "suppressed_state_equivalent"
    WITHHELD_CONFLICT = "withheld_conflict"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePitPhaseOrderEvaluation:
    """Named PIT-phase active-frontier conflict evaluator outcome.

    history-input architecture v2 `compile-phase`/`compile-phase`: a distinct symbol from the legacy
    ``TimelineCompilationPlan`` observer, sharing
    :class:`TimelineHistoryOrderPolicy` with the compile-phase evaluator
    (``evaluate_compile_phase_order`` in ``timeline.py``). This evaluator
    classifies the exact incumbent :func:`_selection_conflicts` active-
    frontier precedence-conflict proof; it performs no separate
    recomputation and changes no selection outcome (`legacy-projection`, `legacy-projection`, `active-frontier`,
    `candidate-identity`).
    """

    policy_id: str
    candidate_count: int
    conflicts: tuple[VersionSelectionConflict, ...]

    @property
    def is_withheld(self) -> bool:
        return bool(self.conflicts)

    @property
    def outcome(self) -> TimelineOccurrenceCompetitionOutcome:
        if self.candidate_count < 2:
            return TimelineOccurrenceCompetitionOutcome.NOT_COMPETING
        if self.conflicts:
            return TimelineOccurrenceCompetitionOutcome.WITHHELD_CONFLICT
        return TimelineOccurrenceCompetitionOutcome.SUPPRESSED_STATE_EQUIVALENT


def evaluate_pit_phase_order(
    address: LegalAddress,
    candidates: list[ProvisionVersion],
    *,
    policy: TimelineHistoryOrderPolicy | None = None,
) -> TimelinePitPhaseOrderEvaluation:
    """Classify the incumbent PIT active-frontier competition outcome.

    Calls the exact incumbent :func:`_selection_conflicts` proof under the
    shared order policy identity; it does not compute a second, independent
    conflict result and does not change today's selection behaviour.
    """

    active_policy = policy if policy is not None else TimelineHistoryOrderPolicy()
    conflicts = _selection_conflicts(address, candidates)
    return TimelinePitPhaseOrderEvaluation(
        policy_id=active_policy.policy_id,
        candidate_count=len(candidates),
        conflicts=conflicts,
    )


def _pick_proven_candidate(versions: list[ProvisionVersion]) -> ProvisionVersion | None:
    """Return the frontier owner after ``_selection_conflicts`` proved empty.

    Multiple rows are allowed only when they share one identical candidate
    state (proved equivalent); otherwise the conflict gate must have fired.
    """
    if not versions:
        return None
    owner, *_equivalent = versions
    return owner


def resolve_latest_candidates_ex(
    address: LegalAddress,
    versions: list[ProvisionVersion],
) -> VersionSelectionResult:
    """Resolve one unscoped candidate set without ever using collection order.

    This is a live PIT active-frontier decision (`complete-history` `phase-decision`), consumed by
    the standalone-temporal-event application path
    (``_latest_eligible_version_without_scope`` /
    ``_latest_substantive_version_at_or_before`` in ``timeline.py``): it
    routes through :func:`evaluate_pit_phase_order` exactly once and the
    evaluator's own conflict population drives both withholding and the
    legacy conflict projection -- it is not a second, independent
    computation reproduced after the fact. The scoped/territory-aware main
    serving decision lives in
    :func:`select_active_version_ex_prevalidated`, which routes its own
    overlay/background conflict checks through the identical evaluator.
    """
    candidates = _latest_candidates(versions)
    evaluation = evaluate_pit_phase_order(address, candidates)
    if evaluation.conflicts:
        return VersionSelectionResult(
            selection_status="ambiguous_equal_rank",
            precedence_conflicts=evaluation.conflicts,
        )
    version = _pick_proven_candidate(candidates)
    if version is None:
        return VersionSelectionResult(selection_status="absent")
    return VersionSelectionResult(selection_status="selected", version=version)


def equal_rank_same_source_conflicts(
    timeline: ProvisionTimeline,
    *,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> tuple[VersionSelectionConflict, ...]:
    """Return active same-source ties with distinct legal-state/provenance state.

    This helper exposes cases where choosing a winner would depend on list order
    rather than a proved legal precedence rule.
    """
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    return equal_rank_same_source_conflicts_prevalidated(
        timeline,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


def equal_rank_same_source_conflicts_prevalidated(
    timeline: ProvisionTimeline,
    *,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> tuple[VersionSelectionConflict, ...]:
    """Return active same-source ties after caller has validated the query."""
    eligible_versions = [
        version
        for version in timeline.versions
        if (
            _eligible_prevalidated(version, as_of, query_type, expires_as_of=expires_as_of)
            and applicability_matches(version, territory=territory)
        )
    ]
    temporary_versions = [
        version for version in eligible_versions if version.variant_kind == "temporary"
    ]
    selection_rail = temporary_versions or [
        version for version in eligible_versions if version.variant_kind == "permanent"
    ]
    return tuple(
        conflict
        for conflict in evaluate_pit_phase_order(
            timeline.address,
            _latest_candidates(selection_rail),
        ).conflicts
        if conflict.conflict_kind == "same_source_equal_rank"
    )


def applicability_matches(
    version: ProvisionVersion,
    *,
    territory: str | None = None,
) -> bool:
    """Return True when a version's applicability allows the requested scope."""
    if not version.applicability:
        return True
    territory_preds = [pred for pred in version.applicability if pred.dimension == "territory"]
    if not territory_preds:
        return True
    if territory is None:
        return False
    return any(territory in pred.includes for pred in territory_preds)


def required_scope_dimensions(
    timeline: ProvisionTimeline,
    *,
    as_of: str,
    query_type: str,
    expires_as_of: str = "",
) -> tuple[str, ...]:
    """Return required scope dimensions for active candidates at `as_of`."""
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    eligible_versions = [
        version
        for version in timeline.versions
        if _eligible_prevalidated(version, as_of, query_type, expires_as_of=expires_as_of)
    ]
    if _territory_dimension_can_change_selection(
        timeline,
        eligible_versions,
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    ):
        return ("territory",)
    return ()


def _required_scope_dimensions_from_eligible(
    versions: list[ProvisionVersion],
) -> tuple[str, ...]:
    dims: set[str] = set()
    for version in versions:
        if any(pred.dimension == "territory" for pred in version.applicability):
            dims.add("territory")
    return tuple(sorted(dims))


def _background_candidates_from_eligible(
    versions: list[ProvisionVersion],
    *,
    as_of: str,
    territory: str | None,
    expires_as_of: str = "",
) -> list[ProvisionVersion]:
    expiry_horizon = expires_as_of or as_of
    if any(
        (
            applicability_matches(v, territory=territory)
            and v.expires
            and v.expires <= expiry_horizon
            and (v.content is None or content_is_repeal_placeholder(v.content))
        )
        for v in versions
    ):
        return []
    return _latest_candidates(
        [
            v
            for v in versions
            if (
                v.variant_kind == "permanent"
                and applicability_matches(v, territory=territory)
                and not _suppress_untagged_repeal_across_detached_horizon(
                    v,
                    as_of=as_of,
                    expires_as_of=expires_as_of,
                )
            )
        ]
    )


def _temporary_candidates_from_eligible(
    versions: list[ProvisionVersion],
    *,
    territory: str | None,
) -> list[ProvisionVersion]:
    return _latest_candidates(
        [
            v
            for v in versions
            if (
                v.variant_kind == "temporary"
                and applicability_matches(v, territory=territory)
            )
        ]
    )


def _source_statute_id(version: ProvisionVersion) -> str:
    return version_source_grouping_key(version)


def _named_territory_partitions(versions: list[ProvisionVersion]) -> tuple[str, ...]:
    """Return territory tokens named by active candidates, in stable order."""
    named: set[str] = set()
    for version in versions:
        for predicate in version.applicability:
            if predicate.dimension == "territory":
                named.update(predicate.includes)
    return tuple(sorted(named))


def _selection_partition_agreement(
    result: VersionSelectionResult,
) -> (
    tuple[Literal["selected"], str, str, Literal["permanent", "temporary"], VersionSelectionCandidateState]
    | tuple[Literal["absent"]]
    | tuple[Literal["ambiguous_missing_scope"], tuple[str, ...]]
    | tuple[Literal["ambiguous_equal_rank"], tuple[VersionSelectionConflict, ...]]
):
    """Return the selector's outcome, ignoring query territory on the certificate.

    Selected rows agree when the post-gate selector would treat them as the
    same candidate state at the same effective, enacted, and variant. Conflicts
    agree by the same candidate-state relation, independent of input order.
    """
    status = result.selection_status
    if status == "selected":
        version = result.version
        if version is None:
            raise AssertionError("selected result is missing its version")
        return (
            "selected",
            version.effective,
            version.enacted,
            version.variant_kind,
            _candidate_state(version),
        )
    if status == "absent":
        return ("absent",)
    if status == "ambiguous_missing_scope":
        return ("ambiguous_missing_scope", result.required_dimensions)
    if status != "ambiguous_equal_rank":
        raise AssertionError(f"unsupported selection status: {status}")
    conflicts = tuple(
        sorted(
            result.precedence_conflicts,
            key=lambda conflict: (
                conflict.conflict_kind,
                conflict.effective,
                conflict.enacted,
                conflict.variant_kind,
                tuple(
                    _candidate_state_sort_key(state)
                    for state in conflict.candidate_states
                ),
            ),
        )
    )
    return ("ambiguous_equal_rank", conflicts)


def _territory_dimension_can_change_selection(
    timeline: ProvisionTimeline,
    versions: list[ProvisionVersion],
    *,
    as_of: str,
    query_type: str,
    expires_as_of: str,
) -> bool:
    """Return whether omitting territory changes the active-frontier answer.

    ``operation_sequence`` is source-local, matching ``_latest_candidates``.
    Scope elimination runs the post-gate selector on the unscoped query and on
    every named territory. A later same-source sequence, or a complete
    replacement that supersedes every territorial candidate, may omit the
    dimension only when those results agree. Equal-moment candidates from
    different works stay in conflict on a territory they share, so omitting
    the dimension must not turn that conflict into a selection.
    """
    partitions = _named_territory_partitions(versions)
    if not partitions:
        return False
    unscoped = _selection_partition_agreement(
        _select_active_version_after_scope_gate(
            timeline,
            as_of,
            query_type=query_type,
            territory=None,
            expires_as_of=expires_as_of,
            eligible_versions=versions,
        )
    )
    for territory in partitions:
        scoped = _selection_partition_agreement(
            _select_active_version_after_scope_gate(
                timeline,
                as_of,
                query_type=query_type,
                territory=territory,
                expires_as_of=expires_as_of,
                eligible_versions=versions,
            )
        )
        if scoped != unscoped:
            return True
    return False


def _independent_later_background_supersedes_overlay(
    *,
    overlay: ProvisionVersion,
    background: ProvisionVersion,
) -> bool:
    """Return True when a later act rewrites an active temporary address.

    A temporary same-source overlay may mask its paired background form until
    expiry. A later independently sourced background version is lex posterior
    for the same address and must not be hidden by an older temporary snapshot.
    """
    if background.effective <= overlay.effective:
        return False
    overlay_source = _source_statute_id(overlay)
    background_source = _source_statute_id(background)
    if not overlay_source or not background_source:
        return False
    return overlay_source != background_source


def _background_supersedes_overlay(
    *,
    overlay: ProvisionVersion,
    background: ProvisionVersion,
) -> bool:
    return _independent_later_background_supersedes_overlay(
        overlay=overlay,
        background=background,
    ) or (
        bool(overlay.expires)
        and background.effective > overlay.effective
        and background.effective >= _day_before_iso(overlay.expires)
    )


def _ambiguous_precedence_result(
    *,
    timeline: ProvisionTimeline,
    conflicts: tuple[VersionSelectionConflict, ...],
    as_of: str,
    query_type: str,
    territory: str | None,
) -> VersionSelectionResult:
    return VersionSelectionResult(
        selection_status="ambiguous_equal_rank",
        precedence_conflicts=conflicts,
        certificate=VersionSelectionCoverage(
            address=timeline.address,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            selected_rail="ambiguous_equal_rank",
            candidate_count=max(conflict.candidate_count for conflict in conflicts),
        ),
    )


def select_background_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> ProvisionVersion | None:
    """Select the best non-temporary (permanent/background) version at as_of."""
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    eligible_versions = [
        version
        for version in timeline.versions
        if _eligible_prevalidated(version, as_of, query_type, expires_as_of=expires_as_of)
    ]
    candidates = _background_candidates_from_eligible(
        eligible_versions,
        as_of=as_of,
        territory=territory,
        expires_as_of=expires_as_of,
    )
    # complete-history policy complete-history AMEND V3 (`active-frontier`/`history-input`): every live active-frontier
    # selector routes through ``evaluate_pit_phase_order`` exactly once per
    # frontier; the typed evaluator result drives conflict/selection output.
    # No selector may call ``_selection_conflicts`` outside the evaluator.
    evaluation = evaluate_pit_phase_order(timeline.address, candidates)
    if evaluation.conflicts:
        raise VersionSelectionAmbiguityError(evaluation.conflicts)
    return _pick_proven_candidate(candidates)


def select_temporary_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> ProvisionVersion | None:
    """Select the best temporary overlay version active at as_of."""
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    eligible_versions = [
        version
        for version in timeline.versions
        if _eligible_prevalidated(version, as_of, query_type, expires_as_of=expires_as_of)
    ]
    candidates = _temporary_candidates_from_eligible(
        eligible_versions,
        territory=territory,
    )
    evaluation = evaluate_pit_phase_order(timeline.address, candidates)
    if evaluation.conflicts:
        raise VersionSelectionAmbiguityError(evaluation.conflicts)
    return _pick_proven_candidate(candidates)


def select_active_version_ex(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> VersionSelectionResult:
    """Return an explicit active-version selection result."""
    if not as_of:
        raise ValueError("as_of must be non-empty")
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    return select_active_version_ex_prevalidated(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


def select_active_version_ex_prevalidated(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> VersionSelectionResult:
    """Return active-version selection after caller has validated the query.

    This is the main PIT-serving active-frontier decision path (`complete-history`
    `phase-decision`/`validated-query`), reached from ``materialize_pit_ex`` via
    :func:`select_active_version_ex`. The serving frontier routes through
    :func:`evaluate_pit_phase_order`; the evaluator's own conflict population
    drives withholding and the existing conflict projection. When active
    candidates name a territory, scope elimination runs that same post-gate
    selector on the unscoped query and each named territory before the
    serving call.
    """
    eligible_versions = [
        version
        for version in timeline.versions
        if _eligible_prevalidated(version, as_of, query_type, expires_as_of=expires_as_of)
    ]
    if territory is None and _territory_dimension_can_change_selection(
        timeline,
        eligible_versions,
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    ):
        required_dimensions = ("territory",)
        return VersionSelectionResult(
            selection_status="ambiguous_missing_scope",
            required_dimensions=required_dimensions,
            certificate=VersionSelectionCoverage(
                address=timeline.address,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                selected_rail="ambiguous_missing_scope",
                candidate_count=len(eligible_versions),
                required_dimensions=required_dimensions,
            ),
        )
    return _select_active_version_after_scope_gate(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
        eligible_versions=eligible_versions,
    )


def _select_active_version_after_scope_gate(
    timeline: ProvisionTimeline,
    as_of: str,
    *,
    query_type: str,
    territory: str | None,
    expires_as_of: str,
    eligible_versions: list[ProvisionVersion],
) -> VersionSelectionResult:
    """Select one active frontier after the territory gate has been decided."""
    overlay_candidates = _temporary_candidates_from_eligible(
        eligible_versions,
        territory=territory,
    )
    overlay_conflicts = evaluate_pit_phase_order(
        timeline.address, overlay_candidates
    ).conflicts
    if overlay_conflicts:
        background_candidates = _background_candidates_from_eligible(
            eligible_versions,
            as_of=as_of,
            territory=territory,
            expires_as_of=expires_as_of,
        )
        background_conflicts = evaluate_pit_phase_order(
            timeline.address, background_candidates
        ).conflicts
        replacement = (
            None
            if background_conflicts
            else _pick_proven_candidate(background_candidates)
        )
        if replacement is not None and all(
            _background_supersedes_overlay(overlay=overlay, background=replacement)
            for overlay in overlay_candidates
        ):
            return VersionSelectionResult(
                selection_status="selected",
                version=replacement,
                certificate=VersionSelectionCoverage(
                    address=timeline.address,
                    as_of=as_of,
                    query_type=query_type,
                    territory=territory,
                    selected_rail="background",
                    candidate_count=len(eligible_versions),
                    selected_effective=replacement.effective,
                    selected_enacted=replacement.enacted,
                ),
            )
        return _ambiguous_precedence_result(
            timeline=timeline,
            conflicts=overlay_conflicts,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
    overlay = _pick_proven_candidate(overlay_candidates)

    background_candidates = _background_candidates_from_eligible(
        eligible_versions,
        as_of=as_of,
        territory=territory,
        expires_as_of=expires_as_of,
    )
    background_conflicts = evaluate_pit_phase_order(
        timeline.address, background_candidates
    ).conflicts
    if background_conflicts and (
        overlay is None
        or any(
            _background_supersedes_overlay(overlay=overlay, background=candidate)
            for candidate in background_candidates
        )
    ):
        return _ambiguous_precedence_result(
            timeline=timeline,
            conflicts=background_conflicts,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
    background = _pick_proven_candidate(background_candidates)
    if (
        overlay is not None
        and background is not None
        and _background_supersedes_overlay(overlay=overlay, background=background)
    ):
        # Regime-handoff day: a newer permanent version whose effective date
        # falls ON the overlay's LAST in-force day supersedes the overlay for
        # that day (lex posterior). Witness 2016/258 §8: 1199/2021 commences
        # 2021-12-31 — deliberately the same day 1458/2019's temporary text is
        # last in force (exclusive expires 2022-01-01) — and the consolidation
        # shows 1199's text. This deliberately does NOT generalize to
        # same-source mid-window permanent updates: a temporary overlay
        # continues to govern over its paired/deferred background inside its
        # window (two-rail doctrine), and twin windows are untouched. Later
        # independent rewrites of the same address are lex posterior and must
        # not be masked by an older temporary snapshot.
        overlay = None
    if overlay is not None:
        return VersionSelectionResult(
            selection_status="selected",
            version=overlay,
            certificate=VersionSelectionCoverage(
                address=timeline.address,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                selected_rail="overlay",
                candidate_count=len(eligible_versions),
                selected_effective=overlay.effective,
                selected_enacted=overlay.enacted,
            ),
        )

    if background is not None:
        return VersionSelectionResult(
            selection_status="selected",
            version=background,
            certificate=VersionSelectionCoverage(
                address=timeline.address,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                selected_rail="background",
                candidate_count=len(eligible_versions),
                selected_effective=background.effective,
                selected_enacted=background.enacted,
            ),
        )

    return VersionSelectionResult(
        selection_status="absent",
        certificate=VersionSelectionCoverage(
            address=timeline.address,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            selected_rail="absent",
            candidate_count=len(eligible_versions),
        ),
    )


def select_active_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
) -> ProvisionVersion | None:
    """Return the most recent active ProvisionVersion at date as_of.

    lawvm-contract: core.timeline_selection.select_active_version@1
    requires:
      - nonempty_as_of
    ensures:
      - active_version_effective_le_as_of
    effects:
      - pure
      - deterministic
    nonclaims:
      - legal_target_authority
      - publication_authority
      - checker_independence
    """
    if not as_of:
        raise ValueError("as_of must be non-empty")
    selection = select_active_version_ex(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
    )
    if selection.selection_status == "ambiguous_missing_scope":
        raise ValueError(
            "select_active_version requires explicit scope when active candidates "
            f"need {selection.required_dimensions!r}; use select_active_version_ex() "
            "for an explicit ambiguity result."
        )
    if selection.selection_status == "ambiguous_equal_rank":
        raise VersionSelectionAmbiguityError(selection.precedence_conflicts)
    version = selection.version
    if version is not None and version.effective > as_of:
        raise AssertionError("returned version (if any) must have effective <= as_of")
    return version


# Materialization contract §13 stages 2–3: observation of an original-bound raw
# population. These values do not authorize replay or qualify a legal state.
RAW_QUERY_SCHEMA = "lawvm.timeline.raw_query_observation.v1"
RAW_QUERY_MISSING_PREMISES = (
    "checked_base_origin", "legal_topology", "negative_occupancy", "snapshot_composition",
)


class RawQueryExclusion(StrEnum):
    FUTURE_EFFECTIVE = "future_effective"
    FUTURE_ENACTED = "future_enacted"
    EXPIRED = "expired"
    TEMPORARY_ENDPOINT = "temporary_endpoint"


class RawQueryFrontier(StrEnum):
    EXCLUDED = "excluded"
    LOWER_RANK = "lower_rank"
    FRONTIER = "frontier"


class RawQueryLocusOutcome(StrEnum):
    EMPTY = "empty_locus"
    NO_ELIGIBLE = "no_eligible_candidate"
    CONTENT = "raw_content"
    ABSENCE = "raw_content_none"
    EQUIVALENT = "equivalent_frontier"
    CONFLICT = "conflicting_frontier"
    UNSUPPORTED = "unsupported"


def _raw_digest(value: JsonValue) -> str:
    return timeline_identity_hash(value, path="timeline.raw_query_observation")


def _raw_root(value: str) -> None:
    if type(value) is not str or len(value) != 71 or not value.startswith("sha256:"):
        raise TypeError("raw-query commitment must be an exact sha256 root")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError("raw-query commitment is not hexadecimal")


def _raw_strings(values: tuple[str, ...]) -> None:
    if type(values) is not tuple or any(type(item) is not str or not item for item in values):
        raise TypeError("raw-query reasons must be an exact tuple of nonempty strings")
    if tuple(sorted(set(values))) != values:
        raise ValueError("raw-query reasons must be unique and sorted")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawQueryRequest:
    query: TimelineInfluenceQuery
    territory: str | None
    expires_as_of: str
    compiler_branch: BranchContext
    normalization_policy_id: str | None
    presentation_context_root: str | None = None

    def __post_init__(self) -> None:
        from lawvm.core.timeline_results import TimelineInfluenceQuery

        if type(self.query) is not TimelineInfluenceQuery:
            raise TypeError("raw query requires the exact influence query")
        TimelineInfluenceQuery.__post_init__(self.query)
        if type(self.compiler_branch) is not BranchContext:
            raise TypeError("raw query requires its actual compiler BranchContext")
        BranchContext.__post_init__(self.compiler_branch)
        if any(type(value) is not str for value in (self.compiler_branch.authority_layer,
            self.compiler_branch.legal_status, self.compiler_branch.branch_id, self.compiler_branch.scenario_id)):
            raise TypeError("raw query compiler branch fields must be exact text")
        if self.territory is not None and type(self.territory) is not str:
            raise TypeError("raw query territory must be text or None")
        if type(self.expires_as_of) is not str:
            raise TypeError("raw query expiry horizon must be exact text")
        validate_selection_query(as_of=self.query.instant, query_type=self.query.query_type.value,
                                 expires_as_of=self.expires_as_of)
        if self.normalization_policy_id is not None and type(self.normalization_policy_id) is not str:
            raise TypeError("raw query normalization policy must be text or None")
        if self.presentation_context_root is not None:
            _raw_root(self.presentation_context_root)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawCandidateDecision:
    output_occurrence_id: str
    exclusions: tuple[RawQueryExclusion, ...]
    frontier: RawQueryFrontier
    unsupported_reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        _raw_root(self.output_occurrence_id)
        if type(self.exclusions) is not tuple or any(type(item) is not RawQueryExclusion or not any(item is member for member in RawQueryExclusion) for item in self.exclusions):
            raise TypeError("raw exclusions require exact enum members")
        if len(set(self.exclusions)) != len(self.exclusions):
            raise ValueError("duplicate raw exclusion")
        if type(self.frontier) is not RawQueryFrontier or not any(self.frontier is member for member in RawQueryFrontier):
            raise TypeError("raw frontier requires an exact enum member")
        _raw_strings(self.unsupported_reasons)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawLocusDecision:
    address: LegalAddress
    candidates: tuple[TimelineRawCandidateDecision, ...]
    outcome: RawQueryLocusOutcome

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress or type(self.outcome) is not RawQueryLocusOutcome or not any(self.outcome is member for member in RawQueryLocusOutcome):
            raise TypeError("raw locus requires an exact address and outcome")
        if type(self.candidates) is not tuple or any(type(row) is not TimelineRawCandidateDecision for row in self.candidates):
            raise TypeError("raw locus requires exact candidate decisions")
        for row in self.candidates:
            TimelineRawCandidateDecision.__post_init__(row)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawProducerTerminal:
    producer_root: str
    terminal_root: str
    output_count: int

    def __post_init__(self) -> None:
        _raw_root(self.producer_root)
        _raw_root(self.terminal_root)
        if type(self.output_count) is not int or self.output_count < 0:
            raise TypeError("raw producer output count must be an exact nonnegative integer")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawInfluenceDecision:
    influence_root: str
    active: bool

    def __post_init__(self) -> None:
        _raw_root(self.influence_root)
        if type(self.active) is not bool:
            raise TypeError("raw influence activation must be an exact bool")


def _raw_address(address: LegalAddress) -> JsonValue:
    from lawvm.core.timeline_occurrence import _closed_address_projection_value
    return _closed_address_projection_value(address)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawQueryObservation:
    request: TimelineRawQueryRequest
    input_root: str
    output_root: str
    serving_root: str
    metadata_root: str
    influence_root: str
    loci: tuple[TimelineRawLocusDecision, ...]
    producer_terminals: tuple[TimelineRawProducerTerminal, ...]
    effects: tuple[TimelineRawInfluenceDecision, ...]
    unsupported_reasons: tuple[str, ...]
    observation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    qualifies_legal_state: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.request) is not TimelineRawQueryRequest:
            raise TypeError("raw observation requires its exact request")
        TimelineRawQueryRequest.__post_init__(self.request)
        for root in (self.input_root, self.output_root, self.serving_root, self.metadata_root, self.influence_root):
            _raw_root(root)
        for values, kind in ((self.loci, TimelineRawLocusDecision),
                             (self.producer_terminals, TimelineRawProducerTerminal),
                             (self.effects, TimelineRawInfluenceDecision)):
            if type(values) is not tuple or any(type(item) is not kind for item in values):
                raise TypeError("raw observation requires exact immutable row populations")
            for item in values:
                item.__post_init__()
        _raw_strings(self.unsupported_reasons)
        object.__setattr__(self, "observation_root", _raw_digest(timeline_raw_query_projection(self)))

    @property
    def locus_count(self) -> int:
        return len(self.loci)

    @property
    def candidate_count(self) -> int:
        return sum(len(row.candidates) for row in self.loci)

    @property
    def missing_complete_state_premises(self) -> tuple[str, ...]:
        return RAW_QUERY_MISSING_PREMISES


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRawQueryRejection:
    candidate: TimelineRawQueryObservation
    request: TimelineRawQueryRequest
    original_locus_count: int
    original_candidate_count: int
    disagreements: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.candidate) is not TimelineRawQueryObservation or type(self.request) is not TimelineRawQueryRequest:
            raise TypeError("raw rejection retains the exact proposed observation and original request")
        for count in (self.original_locus_count, self.original_candidate_count):
            if type(count) is not int or count < 0:
                raise TypeError("raw rejection requires original finite counts")
        _raw_strings(self.disagreements)
        if not self.disagreements:
            raise ValueError("raw rejection needs an owning disagreement")

    @property
    def locus_count(self) -> int:
        return self.original_locus_count


def timeline_raw_query_projection(value: TimelineRawQueryObservation) -> JsonValue:
    """Explicit internal observation codec; no historical account is widened."""
    request = value.request
    query = request.query
    branch = request.compiler_branch
    return {
        "schema": RAW_QUERY_SCHEMA,
        "request": {"work": query.affected_work_id, "instant": query.instant,
                    "mode": query.query_type.value, "path": None if query.requested_path is None else [list(pair) for pair in query.requested_path],
                    "territory": request.territory, "expires_as_of": request.expires_as_of,
                    "compiler_branch": [branch.authority_layer, branch.legal_status, branch.branch_id, branch.scenario_id],
                    "normalization_policy": request.normalization_policy_id,
                    "presentation_context_root": request.presentation_context_root},
        "input_root": value.input_root, "output_root": value.output_root,
        "serving_root": value.serving_root, "metadata_root": value.metadata_root,
        "influence_root": value.influence_root,
        "loci": [{"address": _raw_address(row.address), "outcome": row.outcome.value,
                  "candidates": [{"output": item.output_occurrence_id,
                                  "exclusions": [reason.value for reason in item.exclusions],
                                  "frontier": item.frontier.value, "unsupported": list(item.unsupported_reasons)}
                                 for item in row.candidates]} for row in value.loci],
        "producer_terminals": [{"producer": row.producer_root, "terminal": row.terminal_root,
                                "output_count": row.output_count} for row in value.producer_terminals],
        "effects": [{"influence": row.influence_root, "active": row.active} for row in value.effects],
        "unsupported": list(value.unsupported_reasons),
        "missing_complete_state_premises": list(RAW_QUERY_MISSING_PREMISES),
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _RawQueryCandidate:
    """Boundary-local borrowed operands; never retained as another account."""
    output_occurrence_id: str
    version: ProvisionVersion
    state_key: bytes
    output_role: str
    enrichment_chain_root: str | None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _RawQueryLocus:
    address: LegalAddress
    candidates: tuple[_RawQueryCandidate, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _RawQueryPopulation:
    request: TimelineRawQueryRequest
    input_root: str
    output_root: str
    serving_root: str
    metadata_root: str
    loci: tuple[_RawQueryLocus, ...]
    producer_terminals: tuple[TimelineRawProducerTerminal, ...]
    influences: TimelineRequiredEffectInfluenceAccount
    normalization_labels: tuple[str, ...]
    label_norm: Callable[[str], str] | None
    transformation_count: int


def _raw_candidate_unsupported(row: _RawQueryCandidate) -> tuple[str, ...]:
    version = row.version
    reasons: set[str] = set()
    if row.output_role not in {"base_structural_seed", "base_title_or_facet_seed", "operation_primary"}:
        reasons.add("output_family")
    if row.enrichment_chain_root is not None:
        reasons.add("enrichment")
    if version.variant_kind != "permanent" or version.expires:
        reasons.add("temporary_or_expiry")
    if version.applicability:
        reasons.add("scoped_version")
    if (row.output_role == "operation_primary" or version.source is not None) and branch_context_from_source(version.source) != DEFAULT_ENACTED_CONTEXT:
        reasons.add("source_branch")
    if version.content is not None and version.content.attrs.get("lawvm_materialize_as_absent_under_detached_horizon"):
        reasons.add("negative_snapshot")
    if version.snapshot_ownership not in {"complete_subtree", "unresolved"}:
        reasons.add("snapshot_ownership")
    return tuple(sorted(reasons))


def _raw_subject_unsupported(population: _RawQueryPopulation) -> tuple[str, ...]:
    request = population.request
    reasons: set[str] = set()
    if request.territory is not None:
        reasons.add("territory")
    if request.expires_as_of:
        reasons.add("detached_expiry_horizon")
    if request.compiler_branch != DEFAULT_ENACTED_CONTEXT:
        reasons.add("compiler_branch")
    if request.query.requested_path is not None:
        reasons.add("partial_path")
    if population.transformation_count:
        reasons.add("transformations")
    if population.label_norm is not None and any(population.label_norm(label) != label for label in population.normalization_labels):
        reasons.add("normalization_dependent_original")
    return tuple(sorted(reasons))


def _raw_candidate_metadata(version: ProvisionVersion) -> JsonValue:
    from lawvm.core.timeline_occurrence import _timeline_input_source_projection
    from lawvm.core.timeline_results import _timeline_issue_candidate_replay_origin_commitment

    if type(version.operation_sequence) is not int:
        raise TypeError("raw query requires exact integer sequence metadata")
    return {"source": None if version.source is None else _timeline_input_source_projection(version.source),
            "sequence": version.operation_sequence,
            "origin": _timeline_issue_candidate_replay_origin_commitment(version.replay_origin)}


def _raw_candidate_metadata_root(version: ProvisionVersion) -> str:
    return _raw_digest(_raw_candidate_metadata(version))


def timeline_raw_query_operand_roots(timelines: Mapping[LegalAddress, ProvisionTimeline]) -> tuple[str, str]:
    """Explicit historical read only: rebind mutable operands to the observation.

    Reconstructs the existing value-map root preimage, not a new IR hash
    recipe. The live modern builder reuses its independently checked root and
    does not call this compatibility reconstruction.
    """
    from lawvm.core.timeline_occurrence import (
        TIMELINE_VALUE_MAP_ROOT_PROFILE, TIMELINE_VALUE_MAP_ROOT_SCHEMA,
        _provision_version_root, _timeline_value_map_root,
    )

    rows = sorted(timelines.items(), key=lambda item: canonical_json_bytes(_raw_address(item[0])))
    value_root = _timeline_value_map_root(canonical_json_bytes({
        "schema": TIMELINE_VALUE_MAP_ROOT_SCHEMA, "profile": TIMELINE_VALUE_MAP_ROOT_PROFILE,
        "timelines": [{"address": _raw_address(address),
                       "final_version_commitments": [_provision_version_root(version) for version in timeline.versions]}
                      for address, timeline in rows],
    }))
    return (value_root,
            _raw_digest([
                {"address": _raw_address(address), "versions": [_raw_candidate_metadata_root(version) for version in timeline.versions]}
                for address, timeline in rows]))


def _raw_temporal_exclusions(version: ProvisionVersion, request: TimelineRawQueryRequest) -> tuple[RawQueryExclusion, ...]:
    reasons: list[RawQueryExclusion] = []
    instant = request.query.instant
    if version.effective > instant:
        reasons.append(RawQueryExclusion.FUTURE_EFFECTIVE)
    if request.query.query_type.value == "in_force" and version.enacted and version.enacted > instant:
        reasons.append(RawQueryExclusion.FUTURE_ENACTED)
    if version.expires and version.expires <= (request.expires_as_of or instant):
        reasons.append(RawQueryExclusion.EXPIRED)
    if version.variant_kind == "temporary" and version.expires == instant:
        reasons.append(RawQueryExclusion.TEMPORARY_ENDPOINT)
    return tuple(reasons)


def _raw_frontier_outcome(frontier: tuple[_RawQueryCandidate, ...], *, empty: bool,
                          unsupported: bool) -> RawQueryLocusOutcome:
    if unsupported:
        return RawQueryLocusOutcome.UNSUPPORTED
    if empty:
        return RawQueryLocusOutcome.EMPTY
    if not frontier:
        return RawQueryLocusOutcome.NO_ELIGIBLE
    if len({version_source_grouping_key(item.version) for item in frontier}) > 1 or len({item.state_key for item in frontier}) > 1:
        return RawQueryLocusOutcome.CONFLICT
    if len(frontier) > 1:
        return RawQueryLocusOutcome.EQUIVALENT
    return RawQueryLocusOutcome.ABSENCE if frontier[0].version.content is None else RawQueryLocusOutcome.CONTENT


def _propose_timeline_raw_query(population: _RawQueryPopulation) -> TimelineRawQueryObservation:
    from lawvm.core.timeline_results import TimelineInfluenceActivation, classify_timeline_required_effect_influence

    loci: list[TimelineRawLocusDecision] = []
    subject_unsupported = _raw_subject_unsupported(population)
    for locus in population.loci:
        exclusions = {row.output_occurrence_id: _raw_temporal_exclusions(row.version, population.request) for row in locus.candidates}
        unsupported = {row.output_occurrence_id: _raw_candidate_unsupported(row) for row in locus.candidates}
        eligible_rows = [row for row in locus.candidates if not exclusions[row.output_occurrence_id]]
        latest = _latest_candidates([row.version for row in eligible_rows])
        # Identity joins only already-borrowed local operands. The retained
        # occurrence identity remains the verified OutputKey, including repeats.
        latest_ids = {id(version) for version in latest}
        frontier = tuple(row for row in eligible_rows if id(row.version) in latest_ids)
        frontier_ids = {row.output_occurrence_id for row in frontier}
        loci.append(TimelineRawLocusDecision(
            address=locus.address,
            candidates=tuple(TimelineRawCandidateDecision(
                output_occurrence_id=row.output_occurrence_id,
                exclusions=exclusions[row.output_occurrence_id],
                frontier=(RawQueryFrontier.EXCLUDED if exclusions[row.output_occurrence_id]
                          else RawQueryFrontier.FRONTIER if row.output_occurrence_id in frontier_ids else RawQueryFrontier.LOWER_RANK),
                unsupported_reasons=unsupported[row.output_occurrence_id],
            ) for row in locus.candidates),
            outcome=_raw_frontier_outcome(frontier, empty=not locus.candidates,
                unsupported=bool(subject_unsupported) or any(unsupported.values())),
        ))
    return TimelineRawQueryObservation(
        request=population.request, input_root=population.input_root, output_root=population.output_root,
        serving_root=population.serving_root, metadata_root=population.metadata_root,
        influence_root=population.influences.influence_account_root, loci=tuple(loci),
        producer_terminals=population.producer_terminals,
        effects=tuple(TimelineRawInfluenceDecision(influence_root=influence.influence_root,
            active=classify_timeline_required_effect_influence(influence=influence, query=population.request.query)
            is TimelineInfluenceActivation.ACTIVE) for influence in population.influences.influences),
        unsupported_reasons=subject_unsupported,
    )


def _check_timeline_raw_query(population: _RawQueryPopulation, candidate: TimelineRawQueryObservation) -> tuple[str, ...]:
    """Independent finite relation; never calls proposal/selector/rank/materializer.

    The original Core receiving boundary owns population admission. This private
    function is not a portable check over an arbitrary retained replay product.
    """
    from lawvm.core.timeline_results import TimelineInfluenceActivation, classify_timeline_required_effect_influence

    errors: set[str] = set()
    if type(candidate) is not TimelineRawQueryObservation:
        return ("candidate_species",)
    # Revalidate transported shape/root without mutating the supplied object.
    try:
        rebuilt = TimelineRawQueryObservation(
            request=candidate.request, input_root=candidate.input_root, output_root=candidate.output_root,
            serving_root=candidate.serving_root, metadata_root=candidate.metadata_root,
            influence_root=candidate.influence_root, loci=candidate.loci,
            producer_terminals=candidate.producer_terminals, effects=candidate.effects,
            unsupported_reasons=candidate.unsupported_reasons,
        )
        retained_root = candidate.observation_root
    except (AttributeError, TypeError, ValueError):
        return ("candidate_shape",)
    if rebuilt.observation_root != retained_root:
        errors.add("observation_root")
    if (candidate.request != population.request or candidate.input_root != population.input_root
        or candidate.output_root != population.output_root or candidate.serving_root != population.serving_root
        or candidate.metadata_root != population.metadata_root
        or candidate.influence_root != population.influences.influence_account_root):
        errors.add("original_subject")
    # Subject/family predicates read original borrowed operands, never a
    # proposed reason/checked flag. These are finite raw-profile restrictions,
    # not recognition of legal prose or a completed-state capability.
    unsupported_subject = tuple(sorted(reason for reason, holds in (
        ("territory", population.request.territory is not None),
        ("detached_expiry_horizon", bool(population.request.expires_as_of)),
        ("compiler_branch", population.request.compiler_branch != DEFAULT_ENACTED_CONTEXT),
        ("partial_path", population.request.query.requested_path is not None),
        ("transformations", bool(population.transformation_count)),
        ("normalization_dependent_original", population.label_norm is not None and any(
            population.label_norm(label) != label for label in population.normalization_labels)),
    ) if holds))
    if candidate.unsupported_reasons != unsupported_subject:
        errors.add("unsupported_subject")
    if candidate.producer_terminals != population.producer_terminals:
        errors.add("producer_population")
    original_loci = population.loci
    proposed_loci = candidate.loci
    if len(proposed_loci) != len(original_loci):
        errors.add("locus_population")
        # An unequal candidate population is a rejected disposition, not a
        # prefix that can authorize the paired loci.
        original_loci = ()
        proposed_loci = ()
    request = population.request
    instant = request.query.instant
    for original, proposed in zip(original_loci, proposed_loci, strict=True):
        if proposed.address != original.address:
            errors.add("locus_address")
        original_candidate_ids = tuple(row.output_occurrence_id for row in original.candidates)
        proposed_candidate_ids = tuple(row.output_occurrence_id for row in proposed.candidates)
        if proposed_candidate_ids != original_candidate_ids:
            errors.add("candidate_population")
            original_candidates = ()
            proposed_candidates = ()
        else:
            original_candidates = original.candidates
            proposed_candidates = proposed.candidates
        eligible: list[_RawQueryCandidate] = []
        exclusions: dict[str, tuple[RawQueryExclusion, ...]] = {}
        unsupported: dict[str, tuple[str, ...]] = {}
        for row in original.candidates:
            version = row.version
            unsupported[row.output_occurrence_id] = tuple(sorted(reason for reason, holds in (
                ("output_family", row.output_role not in {"base_structural_seed", "base_title_or_facet_seed", "operation_primary"}),
                ("enrichment", row.enrichment_chain_root is not None),
                ("temporary_or_expiry", version.variant_kind != "permanent" or bool(version.expires)),
                ("scoped_version", bool(version.applicability)),
                ("source_branch", (row.output_role == "operation_primary" or version.source is not None) and branch_context_from_source(version.source) != DEFAULT_ENACTED_CONTEXT),
                ("negative_snapshot", version.content is not None and bool(version.content.attrs.get("lawvm_materialize_as_absent_under_detached_horizon"))),
                ("snapshot_ownership", version.snapshot_ownership not in {"complete_subtree", "unresolved"}),
            ) if holds))
            reasons = tuple(reason for reason, holds in (
                (RawQueryExclusion.FUTURE_EFFECTIVE, version.effective > instant),
                (RawQueryExclusion.FUTURE_ENACTED, request.query.query_type.value == "in_force" and bool(version.enacted) and version.enacted > instant),
                (RawQueryExclusion.EXPIRED, bool(version.expires) and version.expires <= (request.expires_as_of or instant)),
                (RawQueryExclusion.TEMPORARY_ENDPOINT, version.variant_kind == "temporary" and version.expires == instant),
            ) if holds)
            exclusions[row.output_occurrence_id] = reasons
            if not reasons:
                eligible.append(row)
        # Independently order original eligible operands, then retain every
        # maximal source-local sequence at the maximal moment. No incumbent
        # rank/selector helper and no quadratic pairwise comparison.
        ordered = sorted(eligible, key=lambda row: (row.version.effective, row.version.enacted), reverse=True)
        at_moment: list[_RawQueryCandidate] = []
        for row in ordered:
            if (row.version.effective, row.version.enacted) != (ordered[0].version.effective, ordered[0].version.enacted):
                break
            at_moment.append(row)
        maxima: dict[str, int] = {}
        for row in at_moment:
            group = version_source_grouping_key(row.version)
            if group not in maxima or row.version.operation_sequence > maxima[group]:
                maxima[group] = row.version.operation_sequence
        frontier = [row for row in at_moment if row.version.operation_sequence == maxima[version_source_grouping_key(row.version)]]
        frontier_ids = {row.output_occurrence_id for row in frontier}
        for row, decision in zip(original_candidates, proposed_candidates, strict=True):
            expected = (RawQueryFrontier.EXCLUDED if exclusions[row.output_occurrence_id]
                        else RawQueryFrontier.FRONTIER if row.output_occurrence_id in frontier_ids else RawQueryFrontier.LOWER_RANK)
            if decision.exclusions != exclusions[row.output_occurrence_id] or decision.frontier is not expected:
                errors.add("candidate_temporal_frontier")
            if decision.unsupported_reasons != unsupported[row.output_occurrence_id]:
                errors.add("unsupported_candidate")
        if unsupported_subject or any(unsupported.values()):
            outcome = RawQueryLocusOutcome.UNSUPPORTED
        elif not original.candidates:
            outcome = RawQueryLocusOutcome.EMPTY
        elif not frontier:
            outcome = RawQueryLocusOutcome.NO_ELIGIBLE
        elif any(version_source_grouping_key(row.version) != version_source_grouping_key(frontier[0].version)
                 or row.state_key != frontier[0].state_key for row in frontier):
            outcome = RawQueryLocusOutcome.CONFLICT
        elif len(frontier) != 1:
            outcome = RawQueryLocusOutcome.EQUIVALENT
        elif frontier[0].version.content is None:
            outcome = RawQueryLocusOutcome.ABSENCE
        else:
            outcome = RawQueryLocusOutcome.CONTENT
        if proposed.outcome is not outcome:
            errors.add("locus_outcome")
    expected_effects = tuple(TimelineRawInfluenceDecision(influence_root=row.influence_root,
        active=classify_timeline_required_effect_influence(influence=row, query=request.query)
        is TimelineInfluenceActivation.ACTIVE) for row in population.influences.influences)
    if candidate.effects != expected_effects:
        errors.add("influence_population_activation")
    return tuple(sorted(errors))
