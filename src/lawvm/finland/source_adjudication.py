"""Typed Finland source/oracle adjudication helpers.

This module turns the previous loose ``replay_meta`` source fields into an
explicit object that downstream tools can inspect without guessing key names.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from collections.abc import Iterable

from lawvm.replay_adjudication import (
    OracleCommensurability,
    OracleCheckpointCoverage,
    OracleCheckpointGap,
    OracleCheckpointProof,
    OracleCommensurabilityStatus,
    SourceAdjudication,
)
from lawvm.finland.amendment_selection import AmendmentSourcePathology


CHECKPOINT_PROOF_RULE_ID = "fi.oracle_checkpoint.proof.v1"


@dataclass(frozen=True, slots=True)
class OracleCheckpointAssessment:
    """One evidence-plane assessment built from one checkpoint identity.

    Proof construction and disposition classification must consume the same
    lineage/residual snapshot.  Keeping the pair in one carrier prevents
    product assembly from accidentally proving one identity and classifying a
    subtly different one.  Neither field authorizes replay.
    """

    proof: OracleCheckpointProof | None
    commensurability: OracleCommensurability

    def __post_init__(self) -> None:
        if self.proof is not None and type(self.proof) is not OracleCheckpointProof:
            raise TypeError("proof must be OracleCheckpointProof or None")
        if type(self.commensurability) is not OracleCommensurability:
            raise TypeError("commensurability must be OracleCommensurability")


def assess_oracle_checkpoint(
    *,
    work_id: str,
    language: str,
    legal_as_of: str,
    effect_event_id: str,
    source_account_head: str,
    included_amendment_root: str,
    observed_manifestation_id: str,
    observed_manifestation_digest: str,
    keeper_version_tag: str,
    keeper_date_consolidated: str,
    pairing_policy: str,
    oracle_suspect: str = "",
    lineage: Iterable[dict[str, Any]] = (),
    selection_residuals: Iterable[AmendmentSourcePathology] = (),
) -> OracleCheckpointAssessment:
    """Build proof and disposition from one immutable checkpoint snapshot.

    The replay product seam previously assembled the long identity argument
    twice, once for proof construction and once for classification.  This
    helper snapshots the iterable evidence once and threads the resulting
    proof into the classifier, making mismatched proof/classification fields a
    construction error rather than a silent benchmark disposition.
    """

    identity_fields = (
        ("work_id", work_id),
        ("language", language),
        ("legal_as_of", legal_as_of),
        ("effect_event_id", effect_event_id),
        ("source_account_head", source_account_head),
        ("included_amendment_root", included_amendment_root),
        ("observed_manifestation_id", observed_manifestation_id),
        ("observed_manifestation_digest", observed_manifestation_digest),
        ("keeper_version_tag", keeper_version_tag),
        ("keeper_date_consolidated", keeper_date_consolidated),
        ("pairing_policy", pairing_policy),
        ("oracle_suspect", oracle_suspect),
    )
    for field_name, value in identity_fields:
        if type(value) is not str:
            raise TypeError(f"{field_name} must be text")
    lineage_rows = tuple(lineage)
    residual_rows = tuple(selection_residuals)
    proof = build_oracle_checkpoint_proof(
        work_id=work_id,
        language=language,
        legal_as_of=legal_as_of,
        effect_event_id=effect_event_id,
        source_account_head=source_account_head,
        included_amendment_root=included_amendment_root,
        observed_manifestation_id=observed_manifestation_id,
        observed_manifestation_digest=observed_manifestation_digest,
        keeper_version_tag=keeper_version_tag,
        keeper_date_consolidated=keeper_date_consolidated,
        pairing_policy=pairing_policy,
        lineage=lineage_rows,
        selection_residuals=residual_rows,
    )
    commensurability = classify_oracle_commensurability(
        work_id=work_id,
        language=language,
        legal_as_of=legal_as_of,
        effect_event_id=effect_event_id,
        source_account_head=source_account_head,
        included_amendment_root=included_amendment_root,
        observed_manifestation_id=observed_manifestation_id,
        keeper_version_tag=keeper_version_tag,
        keeper_date_consolidated=keeper_date_consolidated,
        pairing_policy=pairing_policy,
        oracle_suspect=oracle_suspect,
        checkpoint_proof=proof,
    )
    return OracleCheckpointAssessment(
        proof=proof,
        commensurability=commensurability,
    )


def classify_oracle_commensurability(
    *,
    work_id: str,
    language: str,
    legal_as_of: str,
    effect_event_id: str,
    source_account_head: str,
    included_amendment_root: str,
    observed_manifestation_id: str,
    keeper_version_tag: str,
    keeper_date_consolidated: str,
    pairing_policy: str,
    oracle_suspect: str = "",
    checkpoint_proof: OracleCheckpointProof | None = None,
) -> OracleCommensurability:
    """Classify one explicit replay/oracle checkpoint without guessing.

    The existing source-adjudication helper exposes only a free-text suspect
    reason.  This function keeps that witness but promotes the small, stable
    commensurability vocabulary used by the FI/SV benchmark.  Missing identity
    fields are an honest non-score, never an inferred exact pair.
    """

    suspect = oracle_suspect.strip()
    lowered = suspect.lower()
    missing_identity = not all(
        value.strip()
        for value in (
            work_id,
            language,
            legal_as_of,
            effect_event_id,
            source_account_head,
            included_amendment_root,
            observed_manifestation_id,
            keeper_version_tag,
            keeper_date_consolidated,
            pairing_policy,
        )
    )
    if missing_identity:
        status = OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
        reason = "selected checkpoint is missing a required identity field"
    elif (
        (replay_date := _parse_checkpoint_date(legal_as_of)) is None
        or (keeper_date := _parse_checkpoint_date(keeper_date_consolidated)) is None
    ):
        status = OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
        reason = "selected checkpoint has an invalid ISO date identity"
    elif keeper_date < replay_date:
        status = OracleCommensurabilityStatus.SV_ORACLE_OLDER
        reason = (
            "selected manifestation dateConsolidated precedes replay legal_as_of: "
            f"{keeper_date_consolidated} < {legal_as_of}"
        )
    elif keeper_date > replay_date:
        status = OracleCommensurabilityStatus.SV_ORACLE_NEWER
        reason = (
            "selected manifestation dateConsolidated follows replay legal_as_of: "
            f"{keeper_date_consolidated} > {legal_as_of}"
        )
    elif effect_event_id != source_account_head:
        version_relation = _checkpoint_event_relation(
            effect_event_id,
            source_account_head,
        )
        if version_relation == "older":
            status = OracleCommensurabilityStatus.SV_ORACLE_OLDER
            reason = (
                "selected manifestation checkpoint precedes the replay source "
                f"account head: {effect_event_id} < {source_account_head}"
            )
        elif version_relation == "newer":
            status = OracleCommensurabilityStatus.SV_ORACLE_NEWER
            reason = (
                "selected manifestation checkpoint follows the replay source "
                f"account head: {effect_event_id} > {source_account_head}"
            )
        else:
            status = OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
            reason = (
                "selected manifestation and replay source account identify "
                "different unorderable checkpoints"
            )
    elif "eff " in lowered and "> cutoff" in lowered:
        status = OracleCommensurabilityStatus.SV_ORACLE_NEWER
        reason = suspect
    elif "expires " in lowered and "< cutoff" in lowered:
        status = OracleCommensurabilityStatus.SV_ORACLE_OLDER
        reason = suspect
    elif suspect:
        status = OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
        reason = suspect
    elif (
        checkpoint_proof is not None
        and OracleCheckpointGap.SELECTED_EFFECT_AFTER_CUTOFF
        in checkpoint_proof.gap_reasons
    ):
        # The proof is intentionally incomplete: the selected source account
        # contains a legal effect after the oracle's declared cutoff.  This is
        # a known newer-account relationship, not an unclassified missing
        # proof.  Keep the row out of the exact score while preserving the
        # distinct adjudication status.
        status = OracleCommensurabilityStatus.SV_ORACLE_NEWER
        reason = (
            "selected source account contains an effective date after the "
            "replay legal_as_of cutoff"
        )
    elif (
        checkpoint_proof is not None
        and OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED
        in checkpoint_proof.gap_reasons
    ):
        status = OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
        reason = (
            "selected source account contains an unresolved typed effective-date "
            "qualification"
        )
    elif checkpoint_proof is None:
        status = OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
        reason = "selected checkpoint has no typed commensurability proof"
    elif not checkpoint_proof.binds(
        work_id=work_id,
        language=language,
        legal_as_of=legal_as_of,
        effect_event_id=effect_event_id,
        source_account_head=source_account_head,
        included_amendment_root=included_amendment_root,
        observed_manifestation_id=observed_manifestation_id,
        keeper_version_tag=keeper_version_tag,
        keeper_date_consolidated=keeper_date_consolidated,
        pairing_policy=pairing_policy,
    ):
        status = OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
        reason = "typed commensurability proof does not bind selected checkpoint"
    else:
        status = OracleCommensurabilityStatus.EXACT_COMMENSURATE
        reason = "replay and selected manifestation share a proved checkpoint"
    return OracleCommensurability(
        work_id=work_id,
        language=language,
        legal_as_of=legal_as_of,
        effect_event_id=effect_event_id,
        source_account_head=source_account_head,
        included_amendment_root=included_amendment_root,
        observed_manifestation_id=observed_manifestation_id,
        keeper_version_tag=keeper_version_tag,
        keeper_date_consolidated=keeper_date_consolidated,
        pairing_policy=pairing_policy,
        status=status,
        reason=reason,
        checkpoint_proof=checkpoint_proof,
    )


def _checkpoint_event_relation(
    manifestation_event_id: str,
    source_account_head: str,
) -> str | None:
    """Order two canonical Finland statute IDs when both are parseable.

    The embedded keeper version is a checkpoint identity, not an execution
    event.  This small comparison only classifies an evidence-plane mismatch;
    it never changes amendment selection or replay state.
    """

    def key(value: str) -> tuple[int, int] | None:
        year_text, separator, number_text = value.partition("/")
        if not separator or not year_text.isdigit() or not number_text.isdigit():
            return None
        return int(year_text), int(number_text)

    manifestation_key = key(manifestation_event_id)
    source_key = key(source_account_head)
    if manifestation_key is None or source_key is None:
        return None
    if manifestation_key < source_key:
        return "older"
    if manifestation_key > source_key:
        return "newer"
    return "same"


def _parse_checkpoint_date(value: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _selected_effect_qualification_gap(
    row: Mapping[str, Any],
) -> OracleCheckpointGap | None:
    """Return a gap when a selected effect's typed qualification is unresolved.

    ``effective_date`` is only the amendment-wide fallback date.  A selected
    amendment can also carry a parser-owned phased/legacy qualification whose
    descendant effects are not represented by that scalar date.  The
    checkpoint proof must retain that typed status instead of treating the
    fallback as proof that every descendant is effective at the same instant.

    This consumes the selection projection emitted by the temporal authority;
    it deliberately does not inspect ``clause_snippet`` or re-parse source
    prose at the adjudication seam.
    """

    if "effective_date_qualification" not in row:
        return None
    qualification = row.get("effective_date_qualification")
    if qualification is None:
        return None
    if not isinstance(qualification, Mapping):
        return OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED
    status = qualification.get("qualification_status")
    if type(status) is not str:
        return OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED
    if status in {"deferred_to_legacy_compatibility", "unresolved"}:
        return OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED
    return None


def build_oracle_checkpoint_proof(
    *,
    work_id: str,
    language: str,
    legal_as_of: str,
    effect_event_id: str,
    source_account_head: str,
    included_amendment_root: str,
    observed_manifestation_id: str,
    observed_manifestation_digest: str,
    keeper_version_tag: str,
    keeper_date_consolidated: str,
    pairing_policy: str,
    lineage: Iterable[dict[str, Any]],
    selection_residuals: Iterable[AmendmentSourcePathology],
) -> OracleCheckpointProof | None:
    """Build a checkpoint proof from the replay selection account.

    Selection residuals are conserved in the proof.  Each selected lineage
    row must carry the owning ``source_parent_id``; a statute id alone does
    not prove which affected work the amendment belongs to.  A residual invalidates
    the checkpoint only when it is explicitly blocking, belongs to the source
    pathology family, or has an unknown family; nonblocking temporal selection
    and legacy temporal-recovery diagnostics remain evidence but do not make
    an otherwise complete account non-commensurate.
    """

    if not all(
        value.strip()
        for value in (
            work_id,
            language,
            legal_as_of,
            effect_event_id,
            source_account_head,
            included_amendment_root,
            observed_manifestation_id,
            observed_manifestation_digest,
            keeper_version_tag,
            keeper_date_consolidated,
            pairing_policy,
        )
    ):
        return None
    rows = tuple(lineage)
    legal_as_of_date = _parse_checkpoint_date(legal_as_of)
    # The account digest is evidence for a particular legal work and source
    # cutoff.  The old implementation hashed only the selected amendment rows,
    # so the same row sequence under a different included root could reuse the
    # same digest.  Keep the root/date in the validation snapshot and in both
    # account digests below; a proof must not be portable across source roots.
    if legal_as_of_date is None:
        valid = False
    else:
        valid = True
    identities: list[dict[str, str]] = []
    gap_reasons: set[OracleCheckpointGap] = set()
    valid = valid and (bool(rows) or source_account_head == included_amendment_root)
    previous_effective_date: dt.date | None = None
    for row in rows:
        if not isinstance(row, dict):
            valid = False
            continue
        raw_statute_id = row.get("statute_id")
        raw_source_parent_id = row.get("source_parent_id")
        raw_sequence = row.get("sequence")
        raw_effective_date = row.get("effective_date")
        raw_issue_date = row.get("issue_date")
        raw_selection_basis = row.get("selection_basis")
        if any(
            type(value) is not str
            for value in (
                raw_statute_id,
                raw_source_parent_id,
                raw_effective_date,
                raw_issue_date,
                raw_selection_basis,
            )
        ) or type(raw_sequence) is not int:
            # A serialized selection account is allowed to contain empty
            # optional date/basis strings, but never a value that needs
            # ``str(...)`` coercion.  Coercion would turn an untyped row into a
            # plausible checkpoint identity.
            valid = False
        statute_id = raw_statute_id.strip() if type(raw_statute_id) is str else ""
        source_parent_id = (
            raw_source_parent_id.strip()
            if type(raw_source_parent_id) is str
            else ""
        )
        sequence = str(raw_sequence) if type(raw_sequence) is int else ""
        if not statute_id or not source_parent_id or not sequence:
            valid = False
        if source_parent_id != included_amendment_root:
            valid = False
        identities.append(
            {
                "sequence": sequence,
                "source_parent_id": source_parent_id,
                "statute_id": statute_id,
                "effective_date": (
                    raw_effective_date.strip()
                    if type(raw_effective_date) is str
                    else ""
                ),
                "issue_date": (
                    raw_issue_date.strip() if type(raw_issue_date) is str else ""
                ),
                "selection_basis": (
                    raw_selection_basis.strip()
                    if type(raw_selection_basis) is str
                    else ""
                ),
            }
        )
        effective_date_text = (
            raw_effective_date.strip() if type(raw_effective_date) is str else ""
        )
        qualification_gap = _selected_effect_qualification_gap(row)
        if qualification_gap is not None:
            # The scalar amendment date remains part of the account, but the
            # typed qualification proves that descendant timing was not
            # reduced to that scalar.  Preserve the row and withhold exact
            # commensurability rather than guessing its nested state.
            valid = False
            gap_reasons.add(qualification_gap)
        if effective_date_text:
            effective_date = _parse_checkpoint_date(effective_date_text)
            if effective_date is None:
                valid = False
            elif legal_as_of_date is not None and effective_date > legal_as_of_date:
                # A selected effect after the comparison cutoff means the
                # replay account and oracle checkpoint cannot describe one
                # legal state.  Retain the row/evidence, but withhold exact
                # commensurability rather than silently trimming it.
                valid = False
                gap_reasons.add(OracleCheckpointGap.SELECTED_EFFECT_AFTER_CUTOFF)
            if (
                previous_effective_date is not None
                and effective_date is not None
                and effective_date < previous_effective_date
            ):
                # ``sequence`` is the source-selection order.  An out-of-order
                # effective date indicates a forged or stale lineage snapshot;
                # Python/list order must not decide which checkpoint wins.
                valid = False
            if effective_date is not None:
                previous_effective_date = effective_date
        for date_field in (raw_issue_date,):
            date_text = date_field.strip() if type(date_field) is str else ""
            if date_text and _parse_checkpoint_date(date_text) is None:
                valid = False
    statute_ids = [row["statute_id"] for row in identities]
    if len(set(statute_ids)) != len(statute_ids):
        valid = False
    if identities:
        # The selected lineage is the source-account witness.  A non-empty
        # list is not enough: its sequence must be a complete ordered account,
        # and the declared head/effect event must be the actual final selected
        # amendment.  This prevents nominal strings supplied by product
        # assembly from becoming an exact checkpoint by mere presence.
        sequence_values: list[int] = []
        for row in rows:
            raw_sequence = row.get("sequence") if isinstance(row, dict) else None
            if type(raw_sequence) is not int:
                sequence_values.append(-1)
                valid = False
            else:
                sequence_values.append(raw_sequence)
        if sequence_values != list(range(1, len(sequence_values) + 1)):
            valid = False
        if source_account_head != statute_ids[-1]:
            valid = False
        if effect_event_id != source_account_head:
            valid = False
    else:
        # A no-amendment account can only be rooted at the work itself.  The
        # caller still has to provide a concrete effect event above, so this
        # path is normally incomplete rather than silently exact.
        valid = valid and source_account_head == included_amendment_root == work_id
    if included_amendment_root != work_id:
        valid = False
    residuals = tuple(selection_residuals)
    blocking_residuals: list[AmendmentSourcePathology] = []
    nonblocking_residuals: list[AmendmentSourcePathology] = []
    for residual in residuals:
        if type(residual) is not AmendmentSourcePathology:
            valid = False
            continue
        if _checkpoint_residual_blocks(residual):
            blocking_residuals.append(residual)
        else:
            nonblocking_residuals.append(residual)
    if blocking_residuals or len(blocking_residuals) + len(nonblocking_residuals) != len(
        residuals
    ):
        valid = False
    residual_rows = tuple(
        {
            "rule_id": residual.rule_id,
            "family": residual.family,
            "phase": residual.phase,
            "amendment_id": residual.amendment_id,
            "reason": residual.reason,
            "blocking": residual.blocking,
            "strict_disposition": residual.strict_disposition,
            "source_snippet": residual.source_snippet,
        }
        for residual in residuals
        if type(residual) is AmendmentSourcePathology
    )
    residual_digest = ""
    if residual_rows:
        residual_digest = hashlib.sha256(
            json.dumps(
                residual_rows,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
    canonical_account = {
        "included_amendment_root": included_amendment_root,
        "legal_as_of": legal_as_of,
        "lineage": identities,
    }
    canonical_rows = json.dumps(
        canonical_account,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    replay_account_digest = hashlib.sha256(canonical_rows).hexdigest()
    selection_account_digest = hashlib.sha256(
        "\n".join((included_amendment_root, legal_as_of, *statute_ids)).encode("utf-8")
    ).hexdigest()
    proof_id = (
        f"{CHECKPOINT_PROOF_RULE_ID}:{work_id}:"
        f"{replay_account_digest[:16]}"
    )
    evidence_refs = [
        f"lineage:{replay_account_digest}",
        f"included-root:{included_amendment_root}",
        f"legal-as-of:{legal_as_of}",
        f"manifestation:{observed_manifestation_digest}",
    ]
    if residual_digest:
        evidence_refs.append(f"selection-residuals:{residual_digest}")
    evidence_refs.extend(f"checkpoint-gap:{reason.value}" for reason in gap_reasons)
    return OracleCheckpointProof(
        proof_id=proof_id,
        rule_id=CHECKPOINT_PROOF_RULE_ID,
        work_id=work_id,
        language=language,
        legal_as_of=legal_as_of,
        effect_event_id=effect_event_id,
        source_account_head=source_account_head,
        included_amendment_root=included_amendment_root,
        observed_manifestation_id=observed_manifestation_id,
        observed_manifestation_digest=observed_manifestation_digest,
        keeper_version_tag=keeper_version_tag,
        keeper_date_consolidated=keeper_date_consolidated,
        pairing_policy=pairing_policy,
        replay_account_digest=replay_account_digest,
        selection_account_digest=selection_account_digest,
        coverage=(
            OracleCheckpointCoverage.COMPLETE
            if valid
            else OracleCheckpointCoverage.INCOMPLETE
        ),
        evidence_refs=tuple(evidence_refs),
        gap_reasons=tuple(sorted(gap_reasons, key=lambda reason: reason.value)),
        selection_residual_digest=residual_digest,
        nonblocking_selection_residual_count=len(nonblocking_residuals),
        blocking_selection_residual_count=len(blocking_residuals),
    )


def _checkpoint_residual_blocks(residual: AmendmentSourcePathology) -> bool:
    """Return whether a selection residual defeats exact checkpoint proof.

    Selection conservation and checkpoint commensurability are different
    questions.  Explicitly out-of-scope candidates and legacy temporal
    compatibility warnings are retained as evidence while the selected
    account remains auditable.  Missing source bytes (and any other source
    pathology), explicit blocking records, and unknown families mean that the
    account cannot be proved complete.
    """

    if residual.blocking:
        return True
    if residual.family == "source_pathology":
        return True
    if residual.family in {"temporal_selection", "temporal_recovery"}:
        return False
    return True


def build_source_adjudication(
    statute_id: str,
    replay_mode: str,
    *,
    cutoff_date: str = "",
    oracle_version_amendment_id: str = "",
    oracle_suspect: str = "",
    html_noncommensurable_reason: str = "",
    lineage: Iterable[dict[str, Any]] = (),
    commensurability: OracleCommensurability | None = None,
) -> SourceAdjudication:
    """Build a typed Finland source adjudication object."""
    return SourceAdjudication(
        statute_id=statute_id,
        replay_mode=replay_mode,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
        oracle_suspect=oracle_suspect,
        html_noncommensurable_reason=html_noncommensurable_reason,
        lineage=tuple(lineage),
        commensurability=commensurability,
    )

__all__ = [
    "CHECKPOINT_PROOF_RULE_ID",
    "OracleCheckpointAssessment",
    "assess_oracle_checkpoint",
    "build_oracle_checkpoint_proof",
    "build_source_adjudication",
    "classify_oracle_commensurability",
]
