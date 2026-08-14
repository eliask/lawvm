"""Versioned evidence for Poland's drafting-rule regimes.

The amendment recognizer may use a drafting-policy version to select which
source constructions are expected.  The policy is a grammar aid and source
witness, never a legal operation or a replay permit.  In particular, the
March 2026 regime is not applied retrospectively to earlier instruments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from lawvm.substrate.canonical_json import JsonValue


POLAND_DRAFTING_RULES_SCHEMA = "lawvm.poland.drafting_rules.v1"
_ZTP_2026_EFFECTIVE_FROM = date(2026, 3, 1)


class PLDraftingPolicyId(StrEnum):
    UNSELECTED = "unselected"
    PRE_2026 = "ztp_pre_2026"
    FROM_2026_03_01 = "ztp_from_2026_03_01"


class PLDraftingPolicySelectionError(ValueError):
    """The policy selector could not prove a source-date regime."""

    def __init__(self, *, rule_id: str, reason: str, snippet: str = "") -> None:
        self.rule_id = rule_id
        self.reason = reason
        self.snippet = snippet[:400]
        detail = f"{rule_id}: {reason}"
        if self.snippet:
            detail += f"; source={self.snippet!r}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class PLDraftingPolicy:
    """One dated ZTP grammar regime and its official source witness."""

    policy_id: PLDraftingPolicyId
    effective_from: str
    source_publication_id: str
    source_locator: str
    source_title: str
    authority_status: str = "drafting_policy_evidence"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.policy_id, PLDraftingPolicyId):
            raise TypeError("policy_id must be PLDraftingPolicyId")
        for name, value in (
            ("effective_from", self.effective_from),
            ("source_publication_id", self.source_publication_id),
            ("source_locator", self.source_locator),
            ("source_title", self.source_title),
            ("authority_status", self.authority_status),
        ):
            if not value:
                raise ValueError(f"PLDraftingPolicy.{name} is required")
        if self.replay_authorized:
            raise ValueError("drafting policy cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_DRAFTING_RULES_SCHEMA,
            "policy_id": self.policy_id.value,
            "effective_from": self.effective_from,
            "source_publication_id": self.source_publication_id,
            "source_locator": self.source_locator,
            "source_title": self.source_title,
            "authority_status": self.authority_status,
            "replay_authorized": False,
        }


_PRE_2026 = PLDraftingPolicy(
    policy_id=PLDraftingPolicyId.PRE_2026,
    effective_from="0001-01-01",
    source_publication_id="DU/2016/283",
    source_locator="https://eli.gov.pl/eli/DU/2016/283/ogl/pol/html",
    source_title="Zasady techniki prawodawczej — jednolity tekst przed zmianą z 2026 r.",
)
_FROM_2026 = PLDraftingPolicy(
    policy_id=PLDraftingPolicyId.FROM_2026_03_01,
    effective_from="2026-03-01",
    source_publication_id="DU/2026/300",
    source_locator="https://eli.gov.pl/eli/DU/2026/300/ogl/pol/html",
    source_title="Zasady techniki prawodawczej — tekst jednolity po zmianie z 2026 r.",
)


def _parse_source_date(source_date: str) -> date:
    if not isinstance(source_date, str) or not source_date.strip():
        raise PLDraftingPolicySelectionError(
            rule_id="POLAND.DRAFTING_POLICY.SOURCE_DATE_REQUIRED",
            reason="policy selection requires an explicit YYYY-MM-DD source date",
            snippet=str(source_date),
        )
    raw = source_date.strip()
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise PLDraftingPolicySelectionError(
            rule_id="POLAND.DRAFTING_POLICY.SOURCE_DATE_INVALID",
            reason="source date must be an ISO calendar date, not a timestamp or display date",
            snippet=raw,
        ) from exc


def select_poland_drafting_policy(source_date: str) -> PLDraftingPolicy:
    """Select the ZTP regime by the amendment instrument's source date."""

    parsed = _parse_source_date(source_date)
    return _FROM_2026 if parsed >= _ZTP_2026_EFFECTIVE_FROM else _PRE_2026


__all__ = [
    "PLDraftingPolicy",
    "PLDraftingPolicyId",
    "PLDraftingPolicySelectionError",
    "POLAND_DRAFTING_RULES_SCHEMA",
    "select_poland_drafting_policy",
]
