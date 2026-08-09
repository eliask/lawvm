"""Typed Finland source/oracle adjudication helpers.

This module turns the previous loose ``replay_meta`` source fields into an
explicit object that downstream tools can inspect without guessing key names.
"""
from __future__ import annotations

from typing import Any, Iterable

from lawvm.replay_adjudication import (
    OracleCommensurability,
    OracleCommensurabilityStatus,
    SourceAdjudication,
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
    elif "eff " in lowered and "> cutoff" in lowered:
        status = OracleCommensurabilityStatus.SV_ORACLE_NEWER
        reason = suspect
    elif "expires " in lowered and "< cutoff" in lowered:
        status = OracleCommensurabilityStatus.SV_ORACLE_OLDER
        reason = suspect
    elif suspect:
        status = OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
        reason = suspect
    else:
        status = OracleCommensurabilityStatus.EXACT_COMMENSURATE
        reason = "replay and selected manifestation share the declared checkpoint"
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
    )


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

__all__ = ["build_source_adjudication", "classify_oracle_commensurability"]
