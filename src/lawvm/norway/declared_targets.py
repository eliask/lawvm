"""Norway declared-target coverage for amendment sources.

An amendment source declares which acts it changes: the ``data-document`` ref
of every structured ``document-change`` block and the source's ``Endrer``
(``changesToDocuments``) list. That markup, not the ops lowering managed to
emit, is the declared-target population.

A declared target is accounted for when this module can point at one of

* an op group the parser lowered for the declared act, or
* a parser record whose *producer* bound it to that act as a refusal of the
  attempt for that act (role ``target_refusal`` below).

Nothing else admits coverage. Every other parser record is kept, counted per
kind and shown as context: cross-base references, comparison lists
(``listed_base_ids``), unstructured lead residuals, recovery notices and
payload normalization. They stay visible; they never make a declared target
accounted.

Declaration occurrences are counted as markup occurrences, repeats included.
An occurrence with no usable text (missing or blank ``data-document``, blank
``Endrer`` entry) is retained with its defect and has no identity. A malformed
but nonempty spelling stays an unresolved identity even when a parser record
names the raw spelling. Either case fails strict completeness: a refusal that
names the raw spelling is evidence, not coverage. Whole-source unavailable
markup is a separate state and is not an empty population.

Counting units stay apart:

* declaration occurrences: markup occurrences, repeats included;
* source-target pairs: one account per source and declared key;
* keys: distinct normalized act ids, or raw spellings for unresolved
  declarations, across the scanned sources. One key may be declared by
  several sources and accounted in some of them.

``--limit`` caps printed/serialized gap rows only; ``--max-sources`` caps the
scan. ``sample_coverage_complete`` states the result over the amendment sources
that were admitted and analysed; ``source_admission_complete`` states that the
declared amendment population itself was examined: no eligible input refused by
the reader (an archive member over ``$LAWVM_MAX_ARCHIVE_MEMBER_BYTES``, an
archive member whose eligible name carries no regular-file payload, or a store
locator with no payload), no logical source present as conflicting revisions,
and no truncated scan. ``coverage_complete`` requires both, so a rejected or
unexamined source cannot be certified by accounting the rest.

Sources are admitted on the production identity ``(logical_id, locator)`` with
payload-digest equivalence: byte-identical aliases are one logical source with
the custody of every alias retained, and differing digests under one locator are
reported as conflicting revisions rather than combined.

Scope is extraction accounting. Effective dates, contingent commencement and
applicability are replay/temporal outcomes and are not decided here.

Run:  uv run python -m lawvm.norway.declared_targets --data-dir data/norway.farchive
      uv run python -m lawvm.norway.declared_targets --json --strict
"""
import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.ir import LegalOperation
from lawvm.replay_adjudication import CompileAdjudication

NO_DECLARED_TARGETS_UNAVAILABLE = "no_declared_targets_unavailable"
NO_DECLARED_TARGET_WITHOUT_OUTCOME = "no_declared_target_without_outcome"
NO_DECLARED_TARGET_IDENTITY_UNRESOLVED = "no_declared_target_identity_unresolved"
NO_DECLARED_TARGET_MARKUP_MALFORMED = "no_declared_target_markup_malformed"

DECLARATIONS_AVAILABLE = "available"
DECLARATIONS_UNAVAILABLE = "unavailable"

DECLARATION_KIND_DOCUMENT_CHANGE = "document_change"
DECLARATION_KIND_CHANGES_TO_DOCUMENTS = "changes_to_documents"

DECLARATION_DEFECT_MISSING_ATTRIBUTE = "missing_document_change_attribute"
DECLARATION_DEFECT_BLANK_ATTRIBUTE = "blank_document_change_attribute"
DECLARATION_DEFECT_BLANK_ENTRY = "blank_changes_to_documents_entry"
DECLARATION_DEFECT_LOOSE_TEXT = "loose_changes_to_documents_text"

ADJUDICATION_ROLE_TARGET_REFUSAL = "target_refusal"
ADJUDICATION_ROLE_RAW_REFUSAL = "raw_declaration_refusal"
ADJUDICATION_ROLE_CONTEXT = "context"

OUTCOME_OPERATION = "operation"
OUTCOME_REFUSAL = "refusal"
OUTCOME_REFUSAL_IDENTITY_UNRESOLVED = "refusal_identity_unresolved"
OUTCOME_CONTEXT_ONLY = "context_only"
OUTCOME_SILENT = "silent"

COVERAGE_INCOMPLETE_EMPTY_SCAN = "empty-scan"
COVERAGE_INCOMPLETE_SCAN_TRUNCATED = "scan-truncated"
COVERAGE_INCOMPLETE_SOURCE_REJECTED = "source-rejected"
COVERAGE_INCOMPLETE_SOURCE_REVISION_CONFLICT = "source-revision-conflict"
COVERAGE_INCOMPLETE_DECLARATIONS_UNAVAILABLE = "declarations-unavailable"
COVERAGE_INCOMPLETE_UNRESOLVED_DECLARATION = "unresolved-declaration"
COVERAGE_INCOMPLETE_UNACCOUNTED_TARGET = "unaccounted-source-target-pair"

DEFAULT_GAP_ROW_LIMIT = 20

_ACCOUNT_KEY_BASE_PREFIX = "base:"
_ACCOUNT_KEY_RAW_PREFIX = "raw:"

# Producer-owned binding of the parser records this audit reads. A record
# accounts for a declared act only when its producer emitted it *for* that act
# and it refuses the attempt: a structured change block whose own act the
# parser reached and could not lower, or the structured block's target
# identity itself. Everything absent here is context, and stays visible per
# kind in ``NODeclaredTargetCoverage.adjudication_roles``:
#
# * ``no_parse_cross_base_structured_*_skipped``: a foreign act's path inside
#   this block. The record names the host act and the foreign path; neither is
#   an attempt for the declared foreign act in this source.
# * ``no_parse_unstructured_lead_unmatched``, ``_span_boundary_unresolved``,
#   ``_payload_unresolved``, ``_routing_withheld``, ``_lead_act_conflict``,
#   ``_renumber_arity_mismatch_skipped``: an unlowered prose lead. Routing
#   context, not a declaration-level outcome.
# * ``no_parse_unstructured_new_act_body_skipped``: the document's own body.
# * ``no_parse_structured_target_rebound_from_lead``,
#   ``no_parse_action_recovered_from_structured_lead``,
#   ``no_repeal_payload_dropped``: recoveries and normalization that accompany
#   lowered ops; coverage for those acts comes from the ops.
_NO_ADJUDICATION_ROLES: dict[str, str] = {
    "no_parse_unresolved_structured_target_skipped": ADJUDICATION_ROLE_TARGET_REFUSAL,
    "no_parse_unresolved_structured_renumber_skipped": ADJUDICATION_ROLE_TARGET_REFUSAL,
    "no_parse_malformed_structured_renumber_attr_skipped": ADJUDICATION_ROLE_TARGET_REFUSAL,
    "no_parse_document_change_base_unresolved": ADJUDICATION_ROLE_RAW_REFUSAL,
}


@dataclass(frozen=True, slots=True)
class NODeclaredTargetDeclaration:
    """One source-declared target act occurrence, before any lowering outcome."""

    kind: str
    raw_target: str
    base_id: str | None
    defect: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "raw_target": self.raw_target,
            "base_id": self.base_id,
            "defect": self.defect,
        }


@dataclass(slots=True)
class NODeclaredTargetPopulation:
    """Sink the grafter fills while it reads one source's declaration markup.

    ``markup_present`` records whether the source carries declaration markup at
    all; it is what separates an unavailable source from a source that declares
    nothing. Every recognised occurrence is kept, including blank ones.
    """

    markup_present: bool = False
    occurrences: list[NODeclaredTargetDeclaration] = field(default_factory=list)

    def record(
        self,
        *,
        kind: str,
        raw_target: str,
        defect: str | None = None,
        identity_from_text: bool = True,
    ) -> None:
        """Keep one recognised occurrence.

        ``identity_from_text=False`` keeps the text as a witness only. It is the
        shape for a malformed container whose text must not be read as a target:
        the occurrence stays visible and defeats strict completeness, but it
        never acquires a base id.
        """
        raw = _normalize_declared_text(raw_target)
        self.occurrences.append(
            NODeclaredTargetDeclaration(
                kind=kind,
                raw_target=raw,
                base_id=(_normalize_declared_base(raw) if (raw and identity_from_text) else None),
                defect=defect,
            )
        )


@dataclass(frozen=True, slots=True)
class NOAdjudicationBinding:
    """One parser record with the role its producer gives it for coverage.

    ``base_id`` is set only for an admitted target refusal, ``raw_target`` only
    for a refusal of a declaration whose identity is unresolved, and
    ``context_keys`` only for records kept as context. Context keys are display
    bindings: they make a record visible at the account it mentions and never
    admit coverage.

    ``raw_target_key`` is the raw-namespace account key derived from
    ``raw_target`` by the same normalization the declaration sink applies, so a
    producer spelling and the occurrence it refused meet on one key. The raw
    spelling stays verbatim on ``raw_target`` and is never normalized into a
    resolved identity.
    """

    kind: str
    role: str
    base_id: str | None
    raw_target: str | None
    raw_target_key: str | None
    context_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NOAdjudicationRoleCount:
    """How many parser records of one kind the audit put in one role."""

    kind: str
    role: str
    count: int

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "role": self.role, "count": self.count}


@dataclass(frozen=True, slots=True)
class NODeclaredTargetAccount:
    """One declared key in one source and the outcomes found for it."""

    base_id: str | None
    raw_targets: tuple[str, ...]
    declaration_kinds: tuple[str, ...]
    declaration_defects: tuple[str, ...]
    declaration_occurrence_count: int
    op_count: int
    refusal_kinds: tuple[str, ...]
    context_kinds: tuple[str, ...]
    refusal_witnesses: tuple[str, ...] = ()

    @property
    def identity_resolved(self) -> bool:
        return self.base_id is not None

    @property
    def accounted(self) -> bool:
        """Coverage-admitted: a lowered op group, or a refusal bound to the act."""
        if self.op_count > 0:
            return True
        return self.base_id is not None and bool(self.refusal_kinds)

    @property
    def outcome(self) -> str:
        if self.op_count > 0:
            return OUTCOME_OPERATION
        if self.refusal_kinds:
            if self.base_id is not None:
                return OUTCOME_REFUSAL
            return OUTCOME_REFUSAL_IDENTITY_UNRESOLVED
        if self.context_kinds:
            return OUTCOME_CONTEXT_ONLY
        return OUTCOME_SILENT

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_id": self.base_id,
            "raw_targets": list(self.raw_targets),
            "declaration_kinds": list(self.declaration_kinds),
            "declaration_defects": list(self.declaration_defects),
            "declaration_occurrence_count": self.declaration_occurrence_count,
            "op_count": self.op_count,
            "refusal_kinds": list(self.refusal_kinds),
            "refusal_witnesses": list(self.refusal_witnesses),
            "context_kinds": list(self.context_kinds),
            "outcome": self.outcome,
            "accounted": self.accounted,
        }


@dataclass(frozen=True, slots=True)
class NODeclaredTargetCoverage:
    """Declared-target accounting for one amendment source artifact."""

    source_id: str
    declarations_status: str
    accounts: tuple[NODeclaredTargetAccount, ...]
    adjudication_roles: tuple[NOAdjudicationRoleCount, ...]
    declaration_occurrence_count: int
    unresolved_declaration_occurrence_count: int
    declaration_defect_counts: tuple[tuple[str, int], ...]

    @property
    def source_target_pair_count(self) -> int:
        return len(self.accounts)

    @property
    def defective_declaration_occurrence_count(self) -> int:
        return sum(count for _defect, count in self.declaration_defect_counts)

    @property
    def unaccounted(self) -> tuple[NODeclaredTargetAccount, ...]:
        return tuple(account for account in self.accounts if not account.accounted)

    @property
    def unresolved(self) -> tuple[NODeclaredTargetAccount, ...]:
        return tuple(account for account in self.accounts if not account.identity_resolved)

    @property
    def fully_accounted(self) -> bool:
        return self.declarations_status == DECLARATIONS_AVAILABLE and not self.unaccounted

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "declarations_status": self.declarations_status,
            "source_target_pair_count": self.source_target_pair_count,
            "fully_accounted": self.fully_accounted,
            "declaration_occurrence_count": self.declaration_occurrence_count,
            "unresolved_declaration_occurrence_count": self.unresolved_declaration_occurrence_count,
            "declaration_defect_counts": dict(self.declaration_defect_counts),
            "adjudication_roles": [role.to_dict() for role in self.adjudication_roles],
            "accounts": [account.to_dict() for account in self.accounts],
            "unaccounted": [account.to_dict() for account in self.unaccounted],
        }

    def diagnostic_rows(self) -> tuple[dict[str, Any], ...]:
        """Project this source's gaps as typed diagnostic rows."""
        rows: list[dict[str, Any]] = []
        if self.declarations_status == DECLARATIONS_UNAVAILABLE:
            rows.append(
                diagnostic_detail(
                    rule_id=NO_DECLARED_TARGETS_UNAVAILABLE,
                    family="source_pathology",
                    phase="extraction",
                    blocking=False,
                    reason=(
                        "Norway amendment source carries no document-change or changesToDocuments "
                        "declaration markup; declared-target coverage cannot be asserted."
                    ),
                    source_id=self.source_id,
                    declaration_occurrence_count=self.declaration_occurrence_count,
                )
            )
        for account in self.unaccounted:
            rule_id, reason = _gap_rule(account)
            rows.append(
                diagnostic_detail(
                    rule_id=rule_id,
                    family="target_resolution_recovery",
                    phase="extraction",
                    blocking=True,
                    reason=reason,
                    source_id=self.source_id,
                    base_id=account.base_id,
                    raw_targets=list(account.raw_targets),
                    declaration_kinds=list(account.declaration_kinds),
                    declaration_defects=list(account.declaration_defects),
                    declaration_occurrence_count=account.declaration_occurrence_count,
                    op_count=account.op_count,
                    refusal_kinds=list(account.refusal_kinds),
                    refusal_witnesses=list(account.refusal_witnesses),
                    context_kinds=list(account.context_kinds),
                    outcome=account.outcome,
                )
            )
        return tuple(rows)


def _gap_rule(account: NODeclaredTargetAccount) -> tuple[str, str]:
    if account.declaration_defects:
        return (
            NO_DECLARED_TARGET_MARKUP_MALFORMED,
            "Norway amendment source carries a declaration occurrence with no usable target "
            "text; the occurrence is retained but no target identity can be resolved from it.",
        )
    if account.base_id is None:
        return (
            NO_DECLARED_TARGET_IDENTITY_UNRESOLVED,
            "Norway amendment source declares a target act whose identity could not be resolved; "
            "no resolved target can be accounted for this declaration.",
        )
    return (
        NO_DECLARED_TARGET_WITHOUT_OUTCOME,
        "Norway amendment source declares a target act with no parsed op group and no parser "
        "refusal bound to that act.",
    )


def _normalize_declared_text(text: str) -> str:
    return " ".join(str(text).split())


def _normalize_declared_base(raw: str) -> str | None:
    from lawvm.norway.grafter import normalize_lovdata_refid

    return normalize_lovdata_refid(raw)


def _declaration_key(raw_target: str, base_id: str | None) -> str:
    if base_id is not None:
        return f"{_ACCOUNT_KEY_BASE_PREFIX}{base_id}"
    return f"{_ACCOUNT_KEY_RAW_PREFIX}{raw_target}"


def _detail_text(detail: Mapping[str, Any], field_name: str) -> str | None:
    value = detail.get(field_name)
    if isinstance(value, str) and value:
        return value
    return None


def _first_detail_text(detail: Mapping[str, Any], field_names: Sequence[str]) -> str | None:
    for field_name in field_names:
        text = _detail_text(detail, field_name)
        if text is not None:
            return text
    return None


def _context_keys(detail: Mapping[str, Any]) -> tuple[str, ...]:
    candidates: list[str] = []
    for field_name in ("base_id", "source_doc", "raw_target", "raw_token"):
        text = _detail_text(detail, field_name)
        if text is not None:
            candidates.append(text)
    listed = detail.get("listed_base_ids") or ()
    if isinstance(listed, str):
        candidates.append(listed)
    else:
        candidates.extend(item for item in listed if isinstance(item, str) and item)
    keys: list[str] = []
    for candidate in candidates:
        key = _declaration_key(candidate, _normalize_declared_base(candidate))
        if key not in keys:
            keys.append(key)
    return tuple(keys)


def classify_adjudications(
    adjudications: Sequence[CompileAdjudication],
) -> tuple[NOAdjudicationBinding, ...]:
    """Assign each parser record the coverage role its producer gives it."""
    bindings: list[NOAdjudicationBinding] = []
    for adjudication in adjudications:
        kind = str(adjudication.kind or "")
        detail = adjudication.detail or {}
        role = _NO_ADJUDICATION_ROLES.get(kind, ADJUDICATION_ROLE_CONTEXT)
        base_id = _detail_text(detail, "base_id")
        raw_target: str | None = None
        raw_target_key: str | None = None
        if role == ADJUDICATION_ROLE_TARGET_REFUSAL and base_id is None:
            role = ADJUDICATION_ROLE_CONTEXT
        if role == ADJUDICATION_ROLE_RAW_REFUSAL:
            raw_target = _first_detail_text(detail, ("source_doc", "raw_target", "raw_token"))
            if raw_target is None:
                role = ADJUDICATION_ROLE_CONTEXT
            else:
                # One shared derivation with the declaration sink, so a producer
                # spelling and the occurrence it refused meet on the raw key.
                # The key stays in the raw namespace: a spelling the producer
                # could not resolve never becomes a resolved act.
                raw_target_key = _declaration_key(_normalize_declared_text(raw_target), None)
        bindings.append(
            NOAdjudicationBinding(
                kind=kind,
                role=role,
                base_id=base_id if role == ADJUDICATION_ROLE_TARGET_REFUSAL else None,
                raw_target=raw_target if role == ADJUDICATION_ROLE_RAW_REFUSAL else None,
                raw_target_key=raw_target_key,
                context_keys=_context_keys(detail) if role == ADJUDICATION_ROLE_CONTEXT else (),
            )
        )
    return tuple(bindings)


def account_no_declared_targets(
    *,
    source_id: str,
    declarations: Sequence[NODeclaredTargetDeclaration],
    markup_present: bool,
    groups: Sequence[tuple[str, Sequence[LegalOperation]]],
    adjudications: Sequence[CompileAdjudication],
) -> NODeclaredTargetCoverage:
    """Match every declared occurrence to a lowered op group or a bound refusal."""
    op_counts: dict[str, int] = {}
    for group_base, group_ops in groups:
        if group_ops:
            op_counts[group_base] = op_counts.get(group_base, 0) + len(group_ops)

    refusals_by_base: dict[str, list[str]] = {}
    refusals_by_raw: dict[str, list[str]] = {}
    refusal_witnesses_by_raw: dict[str, list[str]] = {}
    context_by_key: dict[str, list[str]] = {}
    role_counts: Counter[tuple[str, str]] = Counter()
    for binding in classify_adjudications(adjudications):
        role_counts[(binding.kind, binding.role)] += 1
        if binding.role == ADJUDICATION_ROLE_TARGET_REFUSAL and binding.base_id is not None:
            kinds = refusals_by_base.setdefault(binding.base_id, [])
            if binding.kind not in kinds:
                kinds.append(binding.kind)
        elif (
            binding.role == ADJUDICATION_ROLE_RAW_REFUSAL
            and binding.raw_target is not None
            and binding.raw_target_key is not None
        ):
            kinds = refusals_by_raw.setdefault(binding.raw_target_key, [])
            if binding.kind not in kinds:
                kinds.append(binding.kind)
            witnesses = refusal_witnesses_by_raw.setdefault(binding.raw_target_key, [])
            if binding.raw_target not in witnesses:
                witnesses.append(binding.raw_target)
        else:
            for key in binding.context_keys:
                kinds = context_by_key.setdefault(key, [])
                if binding.kind not in kinds:
                    kinds.append(binding.kind)

    order: list[str] = []
    raws_by_key: dict[str, list[str]] = {}
    kinds_by_key: dict[str, list[str]] = {}
    defects_by_key: dict[str, list[str]] = {}
    occurrences_by_key: Counter[str] = Counter()
    base_by_key: dict[str, str | None] = {}
    defect_counts: Counter[str] = Counter()
    unresolved_occurrences = 0
    for declaration in declarations:
        key = _declaration_key(declaration.raw_target, declaration.base_id)
        if key not in raws_by_key:
            order.append(key)
            raws_by_key[key] = []
            kinds_by_key[key] = []
            defects_by_key[key] = []
            base_by_key[key] = declaration.base_id
        if declaration.base_id is None:
            unresolved_occurrences += 1
        if declaration.defect is not None:
            defect_counts[declaration.defect] += 1
            if declaration.defect not in defects_by_key[key]:
                defects_by_key[key].append(declaration.defect)
        if declaration.raw_target not in raws_by_key[key]:
            raws_by_key[key].append(declaration.raw_target)
        if declaration.kind not in kinds_by_key[key]:
            kinds_by_key[key].append(declaration.kind)
        occurrences_by_key[key] += 1

    accounts: list[NODeclaredTargetAccount] = []
    for key in order:
        base_id = base_by_key[key]
        if base_id is not None:
            op_count = op_counts.get(base_id, 0)
            refusal_kinds = tuple(sorted(refusals_by_base.get(base_id, ())))
            refusal_witnesses: tuple[str, ...] = ()
        else:
            op_count = 0
            raw_refusals: set[str] = set()
            raw_witnesses: list[str] = []
            for raw in raws_by_key[key]:
                raw_key = _declaration_key(raw, None)
                raw_refusals.update(refusals_by_raw.get(raw_key, ()))
                for witness in refusal_witnesses_by_raw.get(raw_key, ()):
                    if witness not in raw_witnesses:
                        raw_witnesses.append(witness)
            refusal_kinds = tuple(sorted(raw_refusals))
            refusal_witnesses = tuple(raw_witnesses)
        accounts.append(
            NODeclaredTargetAccount(
                base_id=base_id,
                raw_targets=tuple(raws_by_key[key]),
                declaration_kinds=tuple(kinds_by_key[key]),
                declaration_defects=tuple(defects_by_key[key]),
                declaration_occurrence_count=occurrences_by_key[key],
                op_count=op_count,
                refusal_kinds=refusal_kinds,
                context_kinds=tuple(sorted(context_by_key.get(key, ()))),
                refusal_witnesses=refusal_witnesses,
            )
        )

    role_rows = tuple(
        NOAdjudicationRoleCount(kind=kind, role=role, count=count)
        for (kind, role), count in sorted(role_counts.items())
    )
    return NODeclaredTargetCoverage(
        source_id=source_id,
        declarations_status=(DECLARATIONS_AVAILABLE if markup_present else DECLARATIONS_UNAVAILABLE),
        accounts=tuple(accounts),
        adjudication_roles=role_rows,
        declaration_occurrence_count=len(declarations),
        unresolved_declaration_occurrence_count=unresolved_occurrences,
        declaration_defect_counts=tuple(sorted(defect_counts.items())),
    )


def _account_key(account: NODeclaredTargetAccount) -> str:
    if account.base_id is not None:
        return f"{_ACCOUNT_KEY_BASE_PREFIX}{account.base_id}"
    return f"{_ACCOUNT_KEY_RAW_PREFIX}{account.raw_targets[0] if account.raw_targets else ''}"


def _payload_digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


@dataclass(slots=True)
class _NOAmendmentSourceAdmission:
    """One logical amendment source held while the declared-target scan runs.

    Admission is decided on the production identity ``(logical_id, locator)``
    with payload-digest equivalence, the same relation the production index
    applies in ``lawvm.norway.index._deduplicated_no_amendment_artifacts``:
    byte-identical aliases are one logical source and keep the custody of every
    alias; differing digests under one locator are conflicting revisions of one
    source and are neither selected nor counted as two sources.
    """

    source_id: str
    locator: str
    payload_digest: str
    coverage: NODeclaredTargetCoverage
    custody: list[dict[str, Any]]
    conflicting_digests: set[str] = field(default_factory=set)

    @property
    def conflicting(self) -> bool:
        return bool(self.conflicting_digests)

    def custody_entries(self) -> list[dict[str, Any]]:
        return [dict(entry) for entry in self.custody]


def build_no_declared_target_report(
    data_dir: Path | None = None,
    *,
    limit: int = DEFAULT_GAP_ROW_LIMIT,
    max_sources: int | None = None,
) -> dict[str, Any]:
    """Sweep amendment sources and report declared targets with no outcome.

    Two completeness claims stay apart. ``sample_coverage_complete`` concerns
    the sources that were admitted and analysed: every declaration they carry is
    accounted. ``source_admission_complete`` concerns the declared amendment
    population: the reader refused no eligible input, no logical source arrived
    as conflicting revisions, and the scan was not truncated.
    ``coverage_complete`` needs both, so an incomplete admission cannot certify.
    """
    from lawvm.norway.grafter import iter_no_document_change_ops
    from lawvm.norway.sources import (
        NOAmendmentSourceRejection,
        iter_no_amendment_artifacts,
        resolve_no_source_path,
    )

    if limit < 0:
        raise ValueError("gap row limit must be zero or positive")
    if max_sources is not None and max_sources <= 0:
        raise ValueError("scan cap must be a positive source count")

    source_path = resolve_no_source_path(data_dir)
    rejections: list[NOAmendmentSourceRejection] = []
    admissions: dict[tuple[str, str], _NOAmendmentSourceAdmission] = {}
    order: list[tuple[str, str]] = []
    scan_truncated = False

    for artifact in iter_no_amendment_artifacts(source_path, source_rejections=rejections):
        if max_sources is not None and len(order) >= max_sources:
            scan_truncated = True
            break
        key = (artifact.logical_id, artifact.locator)
        digest = _payload_digest(artifact.payload)
        custodian = {
            "archive": artifact.source_name,
            "member_name": artifact.member_name,
            "payload_digest": digest,
        }
        admitted = admissions.get(key)
        if admitted is not None:
            admitted.custody.append(custodian)
            if digest != admitted.payload_digest:
                admitted.conflicting_digests.add(digest)
            continue
        population = NODeclaredTargetPopulation()
        adjudications: list[CompileAdjudication] = []
        groups = iter_no_document_change_ops(
            artifact.payload,
            artifact.logical_id,
            adjudications_out=adjudications,
            declarations_out=population,
        )
        coverage = account_no_declared_targets(
            source_id=artifact.logical_id,
            declarations=tuple(population.occurrences),
            markup_present=population.markup_present,
            groups=tuple(groups),
            adjudications=tuple(adjudications),
        )
        admissions[key] = _NOAmendmentSourceAdmission(
            source_id=artifact.logical_id,
            locator=artifact.locator,
            payload_digest=digest,
            coverage=coverage,
            custody=[custodian],
        )
        order.append(key)

    source_count = 0
    available_count = 0
    unavailable_count = 0
    declaration_occurrences = 0
    unresolved_occurrences = 0
    defective_occurrences = 0
    defect_counts: Counter[str] = Counter()
    source_target_pairs = 0
    unaccounted_pairs = 0
    unresolved_pairs = 0
    unaccounted_sources: set[str] = set()
    declared_keys: set[str] = set()
    keys_with_gap: set[str] = set()
    unresolved_keys: set[str] = set()
    role_counts: Counter[tuple[str, str]] = Counter()
    rule_counts: Counter[str] = Counter()
    gaps: list[dict[str, Any]] = []
    gap_rows_truncated = False
    aliased_source_count = 0
    duplicate_source_groups: list[dict[str, Any]] = []
    source_conflicts: list[dict[str, Any]] = []

    for key in order:
        admission = admissions[key]
        if admission.conflicting:
            source_conflicts.append(
                {
                    "source_id": admission.source_id,
                    "locator": admission.locator,
                    "payload_digests": sorted(
                        {admission.payload_digest, *admission.conflicting_digests}
                    ),
                    "custody": admission.custody_entries(),
                }
            )
            continue
        source_count += 1
        coverage = admission.coverage
        if len(admission.custody) > 1:
            aliased_source_count += 1
            duplicate_source_groups.append(
                {
                    "source_id": admission.source_id,
                    "locator": admission.locator,
                    "payload_digest": admission.payload_digest,
                    "custody": admission.custody_entries(),
                }
            )
        if coverage.declarations_status == DECLARATIONS_AVAILABLE:
            available_count += 1
        else:
            unavailable_count += 1
        declaration_occurrences += coverage.declaration_occurrence_count
        unresolved_occurrences += coverage.unresolved_declaration_occurrence_count
        defective_occurrences += coverage.defective_declaration_occurrence_count
        defect_counts.update(dict(coverage.declaration_defect_counts))
        source_target_pairs += coverage.source_target_pair_count
        unaccounted_pairs += len(coverage.unaccounted)
        unresolved_pairs += len(coverage.unresolved)
        for role_row in coverage.adjudication_roles:
            role_counts[(role_row.kind, role_row.role)] += role_row.count
        for account in coverage.accounts:
            account_key = _account_key(account)
            declared_keys.add(account_key)
            if not account.identity_resolved:
                unresolved_keys.add(account_key)
            if account.accounted:
                continue
            keys_with_gap.add(account_key)
            unaccounted_sources.add(admission.source_id)
            rule_id, _reason = _gap_rule(account)
            rule_counts[rule_id] += 1
            if len(gaps) < limit:
                gaps.append(
                    {
                        "source_id": admission.source_id,
                        "rule_id": rule_id,
                        "base_id": account.base_id,
                        "raw_targets": list(account.raw_targets),
                        "declaration_kinds": list(account.declaration_kinds),
                        "declaration_defects": list(account.declaration_defects),
                        "declaration_occurrence_count": account.declaration_occurrence_count,
                        "op_count": account.op_count,
                        "refusal_kinds": list(account.refusal_kinds),
                        "refusal_witnesses": list(account.refusal_witnesses),
                        "context_kinds": list(account.context_kinds),
                        "outcome": account.outcome,
                    }
                )
            else:
                gap_rows_truncated = True

    rejected_count = len(rejections)
    conflict_count = len(source_conflicts)
    eligible_source_count = source_count + rejected_count + conflict_count
    incomplete_reasons: list[str] = []
    sample_coverage_complete = (
        source_count > 0
        and unavailable_count == 0
        and unaccounted_pairs == 0
        and unresolved_pairs == 0
    )
    source_admission_complete = (
        eligible_source_count > 0
        and not scan_truncated
        and rejected_count == 0
        and conflict_count == 0
    )
    if source_count == 0:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_EMPTY_SCAN)
    if scan_truncated:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_SCAN_TRUNCATED)
    if rejected_count:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_SOURCE_REJECTED)
    if conflict_count:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_SOURCE_REVISION_CONFLICT)
    if unavailable_count:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_DECLARATIONS_UNAVAILABLE)
    if unresolved_pairs:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_UNRESOLVED_DECLARATION)
    if unaccounted_pairs:
        incomplete_reasons.append(COVERAGE_INCOMPLETE_UNACCOUNTED_TARGET)

    return {
        "data_dir": str(source_path),
        "source_count": source_count,
        "admitted_source_count": source_count,
        "eligible_source_count": eligible_source_count,
        "rejected_source_count": rejected_count,
        "conflicting_source_count": conflict_count,
        "aliased_source_count": aliased_source_count,
        "scan_complete": not scan_truncated and source_count > 0,
        "max_sources": max_sources,
        "rejected_sources": [rejection.to_dict() for rejection in rejections],
        "source_conflicts": source_conflicts,
        "duplicate_source_groups": duplicate_source_groups,
        "declarations_available_source_count": available_count,
        "declarations_unavailable_source_count": unavailable_count,
        "declaration_occurrence_count": declaration_occurrences,
        "defective_declaration_occurrence_count": defective_occurrences,
        "declaration_defect_counts": dict(sorted(defect_counts.items())),
        "unresolved_declaration_occurrence_count": unresolved_occurrences,
        "source_target_pair_count": source_target_pairs,
        "accounted_source_target_pair_count": source_target_pairs - unaccounted_pairs,
        "unaccounted_source_target_pair_count": unaccounted_pairs,
        "unresolved_source_target_pair_count": unresolved_pairs,
        "declared_key_count": len(declared_keys),
        "key_with_gap_count": len(keys_with_gap),
        "key_fully_accounted_count": len(declared_keys - keys_with_gap),
        "unresolved_key_count": len(unresolved_keys),
        "unaccounted_source_count": len(unaccounted_sources),
        "rule_counts": dict(sorted(rule_counts.items())),
        "adjudication_role_counts": {
            kind: {
                role: count
                for (kind_of_role, role), count in sorted(role_counts.items())
                if kind_of_role == kind
            }
            for kind in sorted({kind for kind, _role in role_counts})
        },
        "sample_coverage_complete": sample_coverage_complete,
        "source_admission_complete": source_admission_complete,
        "coverage_complete": sample_coverage_complete and source_admission_complete,
        "coverage_incomplete_reasons": incomplete_reasons,
        "gap_row_limit": limit,
        "gap_row_count": unaccounted_pairs,
        "gap_rows_truncated": gap_rows_truncated,
        "gaps": gaps,
    }


def _gap_row_limit(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("gap row limit must be an integer") from None
    if value < 0:
        raise argparse.ArgumentTypeError("gap row limit must be zero or positive")
    return value


def _scan_cap(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("scan cap must be an integer") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("scan cap must be a positive source count")
    return value


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lawvm no-declared-targets")
    parser.add_argument("--data-dir", dest="data_dir")
    parser.add_argument(
        "--limit",
        dest="limit",
        type=_gap_row_limit,
        default=DEFAULT_GAP_ROW_LIMIT,
        help="gap rows printed or serialized (a row cap; counts are unbounded)",
    )
    parser.add_argument(
        "--max-sources",
        dest="max_sources",
        type=_scan_cap,
        default=None,
        help="sources scanned (a scan cap; a truncated scan cannot be complete)",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    return parser


def _format_report_text(report: Mapping[str, Any]) -> list[str]:
    def row(label: str, value: Any) -> str:
        return f"  {label:<36}: {value}"

    lines = [
        "",
        "=== Norway Declared-Target Coverage ===",
        row("source path", report["data_dir"]),
        row("amendment sources admitted", report["admitted_source_count"]),
        row("eligible amendment sources", report["eligible_source_count"]),
        row("amendment sources rejected", report["rejected_source_count"]),
        row("conflicting source revisions", report["conflicting_source_count"]),
        row("aliased sources coalesced", report["aliased_source_count"]),
        row("scan complete", "yes" if report["scan_complete"] else "no"),
        row("source admission complete", "yes" if report["source_admission_complete"] else "no"),
        row("declarations available (sources)", report["declarations_available_source_count"]),
        row("declarations unavailable (sources)", report["declarations_unavailable_source_count"]),
        row("declaration occurrences", report["declaration_occurrence_count"]),
        row("defective declaration occurrences", report["defective_declaration_occurrence_count"]),
        row("unresolved declaration occurrences", report["unresolved_declaration_occurrence_count"]),
        row("source-target pairs", report["source_target_pair_count"]),
        row("accounted source-target pairs", report["accounted_source_target_pair_count"]),
        row("unaccounted source-target pairs", report["unaccounted_source_target_pair_count"]),
        row("unresolved source-target pairs", report["unresolved_source_target_pair_count"]),
        row("distinct declared keys", report["declared_key_count"]),
        row("keys without a gap in any source", report["key_fully_accounted_count"]),
        row("keys with a gap in some source", report["key_with_gap_count"]),
        row("unresolved keys", report["unresolved_key_count"]),
        row("sources with a gap", report["unaccounted_source_count"]),
        row("sample coverage complete", "yes" if report["sample_coverage_complete"] else "no"),
        row("coverage complete", "yes" if report["coverage_complete"] else "no"),
    ]
    if report["coverage_incomplete_reasons"]:
        lines.append(row("incomplete because", ", ".join(report["coverage_incomplete_reasons"])))
    if report["rejected_sources"]:
        lines.append(f"  rejected amendment sources ({report['rejected_source_count']}):")
        for rejected in report["rejected_sources"]:
            sizes = ""
            if rejected["declared_size"] is not None:
                sizes = (
                    f" | declared={rejected['declared_size']} bytes"
                    f" cap={rejected['cap_bytes']}"
                )
            lines.append(
                f"    {rejected['archive']}:{rejected['member_name']} "
                f"[{rejected['reason_code']}]{sizes}"
            )
    if report["source_conflicts"]:
        lines.append(f"  conflicting source revisions ({report['conflicting_source_count']}):")
        for conflict in report["source_conflicts"]:
            digests = ", ".join(digest[:12] for digest in conflict["payload_digests"])
            custody = ", ".join(
                f"{entry['archive']}:{entry['member_name']}"
                for entry in conflict["custody"]
            )
            lines.append(
                f"    {conflict['source_id']} @ {conflict['locator']} | digests={digests} "
                f"| custody={custody}"
            )
    if report["duplicate_source_groups"]:
        lines.append(f"  aliased sources coalesced ({report['aliased_source_count']}):")
        for group in report["duplicate_source_groups"]:
            custody = ", ".join(
                f"{entry['archive']}:{entry['member_name']}"
                for entry in group["custody"]
            )
            lines.append(
                f"    {group['source_id']} @ {group['locator']} | custody={custody}"
            )
    if report["declaration_defect_counts"]:
        lines.append(
            row(
                "defective occurrences by kind",
                ", ".join(
                    f"{defect}={count}"
                    for defect, count in report["declaration_defect_counts"].items()
                ),
            )
        )
    if report["rule_counts"]:
        lines.append(
            row(
                "gap accounts by rule",
                ", ".join(
                    f"{rule_id}={count}" for rule_id, count in report["rule_counts"].items()
                ),
            )
        )
    if report["adjudication_role_counts"]:
        lines.append(
            row(
                "parser records by kind/role",
                ", ".join(
                    f"{kind}/{role}={count}"
                    for kind, roles in report["adjudication_role_counts"].items()
                    for role, count in roles.items()
                ),
            )
        )
    if report["gaps"]:
        lines.append(
            "  unaccounted source-target pairs "
            f"(showing {len(report['gaps'])} of {report['gap_row_count']}):"
        )
        for gap in report["gaps"]:
            label = gap["base_id"] or ", ".join(gap["raw_targets"]) or "<no target text>"
            kinds = ",".join(gap["declaration_kinds"])
            defects = ",".join(gap["declaration_defects"]) or "-"
            witnesses = " / ".join(gap["refusal_witnesses"])
            suffix = f" witness=[{witnesses}]" if witnesses else ""
            lines.append(
                f"    {gap['source_id']} -> {label} | kinds={kinds} | defects={defects} "
                f"| occurrences={gap['declaration_occurrence_count']} | ops={gap['op_count']} "
                f"| outcome={gap['outcome']} [{' / '.join(gap['refusal_kinds']) or '-'}]"
                f"{suffix}"
            )
    return lines


def main(args: "argparse.Namespace") -> int:
    data_dir_arg = getattr(args, "data_dir", None)
    data_dir = Path(data_dir_arg) if data_dir_arg else None
    limit = getattr(args, "limit", DEFAULT_GAP_ROW_LIMIT)
    report = build_no_declared_target_report(
        data_dir,
        limit=DEFAULT_GAP_ROW_LIMIT if limit is None else int(limit),
        max_sources=getattr(args, "max_sources", None),
    )
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("\n".join(_format_report_text(report)))
    if getattr(args, "strict", False) and not report["coverage_complete"]:
        return 1
    return 0


def cli(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return main(args)


if __name__ == "__main__":
    # ``lawvm.norway.__init__`` imports the grafter, which lazily imports this
    # module; delegate to the real module's CLI so ``-m`` runs one module state.
    import lawvm.norway.declared_targets as _module

    sys.exit(_module.cli())
