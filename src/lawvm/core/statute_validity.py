"""Statute-level fixed-term validity bounds and their proof carrier.

Finnish fixed-term laws (määräaikainen laki) state a whole-law validity period
in the entry-into-force provision (voimaantulosäännös), e.g. 482/2024 §7:
"Tämä laki ... on voimassa 31 päivään joulukuuta 2026". This is a *law-level*
validity condition, not a per-provision sunset, so it is modelled here as a
statute-level fact rather than by mutating every ``ProvisionVersion``.

Ontology (see Pro sign-off, design D′):
  - One bound fact per version of the entry-into-force provision (extension acts
    text-replace that provision, so each version carries the then-current bound).
  - At query time the governing bound is the latest eligible one, and the seam
    projects an ``expired`` status past the bound.

Inclusive vs exclusive: source prose gives an INCLUSIVE ``valid_until`` (the law
is in force ON that date); the kernel's existing ``expires`` cutoff is EXCLUSIVE
(a version drops out once ``as_of >= expires``). Both are stored:
``expires_on == valid_until + 1 day``. A statute is expired at D iff
``D >= expires_on`` (equivalently ``D > valid_until``).
"""

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, NamedTuple
from collections.abc import Sequence, Mapping

from lawvm.core.ir import LegalAddress
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.substrate.canonical_json import JsonValue

# v1 supports whole-statute bounds only. Scoped (chapter/section) bounds are
# detected and diagnosed but not lifted into a bound.
ValidityScope = Literal["whole_statute"]

# "stated_expiry": the source states the validity end day itself.
# "upper_cap": the source states an open-ended validity ("toistaiseksi") with
# a hard outer cap ("ei kuitenkaan kau(v)emmin kuin ..."); the bound is the
# cap. Expiry projection is identical past the cap — there is no weaker
# "possibly expired" status — but the law may have been terminated earlier by
# a separate instrument, which ``earlier_termination_possible`` records.
# "duration_from_commencement": the source states a year/month duration from
# the law's commencement; the end day is COMPUTED under a named, pinned
# arithmetic authority (150/1930 §3), never ad hoc — the bound must carry
# ``arithmetic_authority``, ``commencement_date`` and ``duration_spec``.
BoundKind = Literal["stated_expiry", "upper_cap", "duration_from_commencement"]

# How the bound's validity end was established. "grammar_fact": parsed
# directly from an explicit date expression. "computed_under_pinned_authority":
# arithmetic under a named statutory rule (the application of that rule to
# whole-law validity carries a recorded scope caveat).
# "high_confidence_inference": a narrow doctrinal inference (e.g. elided-year
# "vuoden loppuun" resolved from the same-sentence commencement year) — never
# to be presented as a grammar fact.
EpistemicStatus = Literal[
    "grammar_fact", "computed_under_pinned_authority", "high_confidence_inference"
]

FIXED_TERM_WHOLE_STATUTE_RULE_ID = "fixed_term_whole_statute_expiry"

_QUERY_TYPES = frozenset({"governing", "in_force"})
_ISO_DATE_RE = compile_classifier_regex(
    r"^\d{4}-\d{2}-\d{2}$",
    classifier_id="core.statute_validity.iso_date",
)
_BASE_SENTINEL_DATE = "0000-00-00"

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


def expires_on_from_valid_until(valid_until: dt.date) -> dt.date:
    """Convert a source-prose inclusive last-valid day to the kernel's exclusive expires cutoff.

    The kernel-wide convention is that ``expires`` is an EXCLUSIVE cutoff: a
    version is in force on ``[effective, expires)`` and selection treats it as
    inactive ON its ``expires`` date (``eligible()`` uses
    ``expires > horizon``). Finnish prose states the INCLUSIVE last in-force
    day ("on voimassa 30 päivään kesäkuuta 2023" = in force THROUGH June 30),
    so every prose-derived expiry must pass through this helper before being
    stamped into a kernel ``expires`` field: ``expires = valid_until + 1 day``.
    This is the single conversion waist for that off-by-one.
    """
    return valid_until + dt.timedelta(days=1)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FixedTermValidityProof:
    """Proof object for one governing fixed-term validity decision.

    Part of the certificate/proof surface so the bound is never an unreachable
    guard: the seam carries this whenever it projects ``expired``.
    """

    source_text: str
    source_span: tuple[int, int] | None
    source_hash: str
    rule_id: str
    valid_until: str
    expires_on: str
    governing_bound_id: str
    bound_kind: BoundKind = "stated_expiry"
    earlier_termination_possible: bool = False
    epistemic_status: EpistemicStatus = "grammar_fact"
    arithmetic_authority: str | None = None
    authority_scope_caveat: str | None = None
    commencement_date: str | None = None
    commencement_source_kind: str | None = None
    duration_spec: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteValidityBound:
    """One stored statute-level validity bound fact.

    A bound is extracted from a single version of the entry-into-force
    provision. ``effective`` is that provision version's effective date, which
    drives extension semantics: the governing bound at a query date is the
    latest one whose ``effective`` is at or before the query date.
    """

    statute_id: str
    scope: ValidityScope
    effective: str
    enacted: str | None
    valid_until: str
    expires_on: str
    source_provision: LegalAddress
    source_version_id: str
    source_hash: str
    source_span: tuple[int, int] | None
    rule_id: str
    source_text: str
    source_sequence: int = 0
    bound_kind: BoundKind = "stated_expiry"
    # Source phrase family behind an upper_cap classification (e.g.
    # "toistaiseksi_ei_kauemmin_kuin"); None for plain stated expiry.
    source_phrase_kind: str | None = None
    earlier_termination_possible: bool = False
    # Anaphoric date resolution provenance ("sanotun vuoden loppuun"): the
    # same-sentence antecedent expression that supplied the year, and its span
    # in the normalised source text. None for non-anaphoric grammar families.
    antecedent_text: str | None = None
    antecedent_span: tuple[int, int] | None = None
    # Epistemic provenance: how the validity end was established (grammar
    # fact / computed under a pinned authority / narrow inference). Computed
    # and inferred bounds must never masquerade as grammar facts.
    epistemic_status: EpistemicStatus = "grammar_fact"
    # Arithmetic provenance for duration_from_commencement bounds: the named
    # authority (e.g. "fi/150/1930"), its recorded scope caveat, the concrete
    # commencement the period runs from, where that commencement was read
    # ("same_sentence" / "same_statute_commencement_clause"), and the period
    # ("P2Y", "P12M").
    arithmetic_authority: str | None = None
    authority_scope_caveat: str | None = None
    commencement_date: str | None = None
    commencement_source_kind: str | None = None
    duration_spec: str | None = None

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("StatuteValidityBound.statute_id must be non-empty")
        if self.scope != "whole_statute":
            raise ValueError(
                f"StatuteValidityBound.scope must be 'whole_statute'; got {self.scope!r}"
            )
        if self.bound_kind not in (
            "stated_expiry",
            "upper_cap",
            "duration_from_commencement",
        ):
            raise ValueError(
                f"StatuteValidityBound.bound_kind must be 'stated_expiry', "
                f"'upper_cap' or 'duration_from_commencement'; got {self.bound_kind!r}"
            )
        if self.epistemic_status not in (
            "grammar_fact",
            "computed_under_pinned_authority",
            "high_confidence_inference",
        ):
            raise ValueError(
                f"StatuteValidityBound.epistemic_status must be 'grammar_fact', "
                f"'computed_under_pinned_authority' or 'high_confidence_inference'; "
                f"got {self.epistemic_status!r}"
            )
        if self.bound_kind == "upper_cap" and not self.earlier_termination_possible:
            raise ValueError(
                "StatuteValidityBound with bound_kind='upper_cap' must set "
                "earlier_termination_possible=True (an upper cap bounds an "
                "otherwise open-ended validity)"
            )
        if self.bound_kind == "duration_from_commencement":
            # A computed bound must carry its full arithmetic provenance and
            # must not present itself as a grammar fact.
            missing = [
                name
                for name, value in (
                    ("arithmetic_authority", self.arithmetic_authority),
                    ("authority_scope_caveat", self.authority_scope_caveat),
                    ("commencement_date", self.commencement_date),
                    ("commencement_source_kind", self.commencement_source_kind),
                    ("duration_spec", self.duration_spec),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    "StatuteValidityBound with bound_kind='duration_from_commencement' "
                    f"must carry arithmetic provenance; missing: {missing}"
                )
            if self.epistemic_status == "grammar_fact":
                raise ValueError(
                    "a duration-computed bound must not claim epistemic_status="
                    "'grammar_fact'; use 'computed_under_pinned_authority'"
                )
        if not self.effective:
            raise ValueError("StatuteValidityBound.effective must be a non-empty date string")
        if not self.valid_until:
            raise ValueError("StatuteValidityBound.valid_until must be a non-empty date string")
        if not self.expires_on:
            raise ValueError("StatuteValidityBound.expires_on must be a non-empty date string")
        if self.expires_on <= self.valid_until:
            raise ValueError(
                "StatuteValidityBound.expires_on must be strictly after valid_until "
                f"(valid_until={self.valid_until!r}, expires_on={self.expires_on!r})"
            )
        if not isinstance(self.source_provision, LegalAddress):
            raise TypeError("StatuteValidityBound.source_provision must be a LegalAddress")

    @property
    def bound_id(self) -> str:
        """Stable identifier for this bound: source act + effective date."""
        return f"{self.source_version_id}@{self.effective}"

    def proof(self) -> FixedTermValidityProof:
        return FixedTermValidityProof(
            source_text=self.source_text,
            source_span=self.source_span,
            source_hash=self.source_hash,
            rule_id=self.rule_id,
            valid_until=self.valid_until,
            expires_on=self.expires_on,
            governing_bound_id=self.bound_id,
            bound_kind=self.bound_kind,
            earlier_termination_possible=self.earlier_termination_possible,
            epistemic_status=self.epistemic_status,
            arithmetic_authority=self.arithmetic_authority,
            authority_scope_caveat=self.authority_scope_caveat,
            commencement_date=self.commencement_date,
            commencement_source_kind=self.commencement_source_kind,
            duration_spec=self.duration_spec,
        )


def _eligible_prevalidated(
    bound: StatuteValidityBound,
    as_of: str,
    query_type: str,
) -> bool:
    """A bound is usable at ``as_of`` if it has taken effect (and, for in_force
    queries, has been enacted), after query-boundary validation."""
    if bound.effective > as_of:
        return False
    if query_type == "in_force" and bound.enacted and bound.enacted > as_of:
        return False
    return True


def governing_bound(
    bounds: tuple[StatuteValidityBound, ...] | list[StatuteValidityBound],
    *,
    as_of: str,
    query_type: str = "governing",
) -> StatuteValidityBound | None:
    """Return the bound that governs at ``as_of``: the latest eligible one.

    Latest is ranked by ``(effective, source_sequence)``; ties on both are
    surfaced separately as ambiguity (see ``ambiguous_bounds``) rather than
    silently picked here.

    Direct callers are validated at this boundary so an unknown query rail
    cannot silently take the governing path and malformed dates cannot acquire
    legal meaning through lexical comparison.  This is
    ``statute_validity.query_boundary_validation_v1``.  The base timeline
    sentinel ``0000-00-00`` remains accepted for pre-commencement queries.
    """
    _validate_query_date(as_of, field="as_of")
    _validate_query_type(query_type)
    eligible = [b for b in bounds if _eligible_prevalidated(b, as_of, query_type)]
    if not eligible:
        return None
    return max(eligible, key=lambda b: (b.effective, b.source_sequence))


def ambiguous_bounds(
    bounds: tuple[StatuteValidityBound, ...] | list[StatuteValidityBound],
) -> bool:
    """True when two distinct whole-law bounds share an effective date but state
    different validity ends — an unresolved conflict the seam must block on."""
    by_effective: dict[str, set[str]] = {}
    for bound in bounds:
        by_effective.setdefault(bound.effective, set()).add(bound.valid_until)
    return any(len(valids) > 1 for valids in by_effective.values())


def is_expired_at(bound: StatuteValidityBound, as_of: str) -> bool:
    """A statute is expired at ``as_of`` iff ``as_of >= expires_on`` (the
    exclusive cutoff), i.e. ``as_of`` is strictly past the inclusive bound.

    ``as_of`` is checked here as well because this helper is a public seam and
    lexical comparison of an unvalidated string would otherwise manufacture a
    temporal result.  See ``statute_validity.query_boundary_validation_v1``.
    """
    _validate_query_date(as_of, field="as_of")
    return as_of >= bound.expires_on


def late_extension_gap(
    bounds: tuple[StatuteValidityBound, ...] | list[StatuteValidityBound],
    governing: StatuteValidityBound,
) -> bool:
    """True when ``governing`` took effect only after an earlier bound's term had
    already lapsed, leaving a deterministic gap-then-revival period.

    Finnish practice is to extend before expiry; this flags the degenerate case
    for review without changing the deterministic selection result.
    """
    earlier = [b for b in bounds if b.effective < governing.effective]
    if not earlier:
        return False
    latest_earlier = max(earlier, key=lambda b: (b.effective, b.source_sequence))
    return governing.effective > latest_earlier.expires_on


# ---------------------------------------------------------------------------
# Closed validity account
# ---------------------------------------------------------------------------

# This account is deliberately narrower than general applicability.  It owns
# only whole-statute validity facts and the query-local disposition of those
# facts.  The producer/parser remains jurisdiction-local; it adapts its typed
# bounds and diagnostics into these carriers without giving the account a raw
# timeline or source-text reread path.
VALIDITY_ACCOUNT_RULE_ID = "statute_validity.account.v1"
VALIDITY_ACCOUNT_CHECKER_ID = "statute_validity.account_checker.v1"
VALIDITY_ACCOUNT_INVALID = "TEMPORAL.STATUTE_VALIDITY_ACCOUNT_INVALID"
VALIDITY_ACCOUNT_CONFLICT = "TEMPORAL.STATUTE_VALIDITY_SAME_EFFECTIVE_CONFLICT"


class ValiditySubjectState(StrEnum):
    """Typed subject state for this narrow whole-statute validity owner."""

    LIVE = "live"


class ValidityDisposition(StrEnum):
    """Closed query outcomes for the whole-statute validity family."""

    ACTIVE = "active"
    NOT_YET_EFFECTIVE = "not_yet_effective"
    EXPIRED = "expired"
    UNRESOLVED = "unresolved"
    NOT_COMPUTED = "not_computed"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteValidityResidual:
    """Typed producer residue carried into the validity account."""

    statute_id: str
    code: str
    address: str
    effective: str
    detail: str
    clause_text: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        if not self.statute_id.strip() or not self.code.strip():
            raise ValueError("validity residual requires statute_id and code")
        if not self.address.strip() or not self.effective.strip():
            raise ValueError("validity residual requires address and effective")
        if len(self.clause_text) > 400:
            raise ValueError("validity residual clause_text exceeds 400 characters")
        if type(self.blocking) is not bool:
            raise TypeError("validity residual blocking must be bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteValidityRowKey:
    """Intrinsic key for one bound; never derived from source sequence/order."""

    statute_id: str
    source_provision: str
    source_version_id: str
    effective: str
    valid_until: str
    bound_kind: str
    rule_id: str

    @classmethod
    def from_bound(cls, bound: StatuteValidityBound) -> "StatuteValidityRowKey":  # pep649-forward-ref: runtime-name / icontract
        return cls(
            statute_id=bound.statute_id,
            source_provision=str(bound.source_provision),
            source_version_id=bound.source_version_id,
            effective=bound.effective,
            valid_until=bound.valid_until,
            bound_kind=bound.bound_kind,
            rule_id=bound.rule_id,
        )

    @property
    def row_id(self) -> str:
        payload = {
            "domain": "lawvm.statute_validity.row.v1",
            "statute_id": self.statute_id,
            "source_provision": self.source_provision,
            "source_version_id": self.source_version_id,
            "effective": self.effective,
            "valid_until": self.valid_until,
            "bound_kind": self.bound_kind,
            "rule_id": self.rule_id,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validity_row_key(bound: StatuteValidityBound) -> StatuteValidityRowKey:
    return StatuteValidityRowKey.from_bound(bound)


def _validity_row_sort_key(bound: StatuteValidityBound) -> tuple[str, ...]:
    key = _validity_row_key(bound)
    return (
        key.statute_id,
        key.source_provision,
        key.source_version_id,
        key.effective,
        key.valid_until,
        key.bound_kind,
        key.rule_id,
    )


class _ValidityResidualSortKey(NamedTuple):
    effective: str
    code: str
    address: str
    detail: str
    clause_text: str
    blocking: bool


def _validity_residual_sort_key(
    residual: StatuteValidityResidual,
) -> _ValidityResidualSortKey:
    return _ValidityResidualSortKey(
        residual.effective,
        residual.code,
        residual.address,
        residual.detail,
        residual.clause_text,
        residual.blocking,
    )


def _validity_date_is_valid(value: str, *, allow_sentinel: bool) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if allow_sentinel and value == _BASE_SENTINEL_DATE:
        return True
    if not _ISO_DATE_RE.fullmatch(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _bound_temporal_fields_valid(bound: StatuteValidityBound) -> bool:
    if not (
        _validity_date_is_valid(bound.effective, allow_sentinel=True)
        and (
            bound.enacted is None
            or _validity_date_is_valid(bound.enacted, allow_sentinel=True)
        )
        and _validity_date_is_valid(bound.valid_until, allow_sentinel=False)
        and _validity_date_is_valid(bound.expires_on, allow_sentinel=False)
    ):
        return False
    try:
        expected_expires_on = expires_on_from_valid_until(
            dt.date.fromisoformat(bound.valid_until)
        ).isoformat()
    except (OverflowError, ValueError):
        return False
    return bound.expires_on == expected_expires_on


def _residual_temporal_fields_valid(residual: StatuteValidityResidual) -> bool:
    return _validity_date_is_valid(residual.effective, allow_sentinel=True)


def _bound_account_payload(bound: StatuteValidityBound) -> Mapping[str, JsonValue]:
    """Canonical evidence projection; source_sequence is intentionally absent."""

    return {
        "key": {
            "statute_id": bound.statute_id,
            "source_provision": str(bound.source_provision),
            "source_version_id": bound.source_version_id,
            "effective": bound.effective,
            "valid_until": bound.valid_until,
            "bound_kind": bound.bound_kind,
            "rule_id": bound.rule_id,
        },
        "enacted": bound.enacted,
        "expires_on": bound.expires_on,
        "source_hash": bound.source_hash,
        "source_span": bound.source_span,
        "source_text": bound.source_text,
        "source_phrase_kind": bound.source_phrase_kind,
        "earlier_termination_possible": bound.earlier_termination_possible,
        "antecedent_text": bound.antecedent_text,
        "antecedent_span": bound.antecedent_span,
        "epistemic_status": bound.epistemic_status,
        "arithmetic_authority": bound.arithmetic_authority,
        "authority_scope_caveat": bound.authority_scope_caveat,
        "commencement_date": bound.commencement_date,
        "commencement_source_kind": bound.commencement_source_kind,
        "duration_spec": bound.duration_spec,
    }


def _residual_account_payload(residual: StatuteValidityResidual) -> Mapping[str, JsonValue]:
    return {
        "statute_id": residual.statute_id,
        "code": residual.code,
        "address": residual.address,
        "effective": residual.effective,
        "detail": residual.detail,
        "clause_text": residual.clause_text,
        "blocking": residual.blocking,
    }


def _account_root_payload(
    *,
    statute_id: str,
    candidate_present: bool,
    subject_state: ValiditySubjectState,
    as_of: str,
    query_type: str,
    bounds: tuple[StatuteValidityBound, ...],
    residuals: tuple[StatuteValidityResidual, ...],
    disposition: ValidityDisposition,
    diagnostic_code: str,
    governing_row_id: str | None,
    late_extension_gap_value: bool,
) -> Mapping[str, JsonValue]:
    return {
        "domain": VALIDITY_ACCOUNT_RULE_ID,
        "statute_id": statute_id,
        "candidate_present": candidate_present,
        "subject_state": subject_state.value,
        "as_of": as_of,
        "query_type": query_type,
        "bounds": [_bound_account_payload(bound) for bound in bounds],
        "residuals": [
            _residual_account_payload(residual) for residual in residuals
        ],
        "disposition": disposition.value,
        "diagnostic_code": diagnostic_code,
        "governing_row_id": governing_row_id,
        "late_extension_gap": late_extension_gap_value,
    }


def _root_from_payload(payload: Mapping[str, JsonValue]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteValidityAccount:
    """Immutable, query-local account over typed validity facts and residue."""

    statute_id: str
    candidate_present: bool
    subject_state: ValiditySubjectState
    as_of: str
    query_type: str
    bounds: tuple[StatuteValidityBound, ...]
    residuals: tuple[StatuteValidityResidual, ...]
    disposition: ValidityDisposition
    diagnostic_code: str
    governing_bound: StatuteValidityBound | None
    late_extension_gap: bool
    complete: bool
    account_root: str

    def __post_init__(self) -> None:
        if not self.statute_id.strip():
            raise ValueError("validity account requires statute_id")
        if type(self.candidate_present) is not bool:
            raise TypeError("validity account candidate_present must be bool")
        if not isinstance(self.subject_state, ValiditySubjectState):
            raise TypeError("validity account subject_state must be ValiditySubjectState")
        _validate_query_date(self.as_of, field="as_of")
        _validate_query_type(self.query_type)
        if type(self.bounds) is not tuple or type(self.residuals) is not tuple:
            raise TypeError("validity account bounds/residuals must be tuples")
        if any(bound.statute_id != self.statute_id for bound in self.bounds):
            raise ValueError("validity account bound statute mismatch")
        if any(residual.statute_id != self.statute_id for residual in self.residuals):
            raise ValueError("validity account residual statute mismatch")
        if self.governing_bound is not None and self.governing_bound not in self.bounds:
            raise ValueError("validity account governing bound is not in bounds")
        if type(self.late_extension_gap) is not bool or type(self.complete) is not bool:
            raise TypeError("validity account boolean fields must be bool")
        if type(self.account_root) is not str or len(self.account_root) != 64 or any(
            char not in "0123456789abcdef" for char in self.account_root
        ):
            raise ValueError("validity account root must be lowercase SHA-256")
        if not isinstance(self.disposition, ValidityDisposition):
            raise TypeError("validity account disposition must be ValidityDisposition")
        if type(self.diagnostic_code) is not str:
            raise TypeError("validity account diagnostic_code must be text")

    @property
    def governing_row_id(self) -> str | None:
        if self.governing_bound is None:
            return None
        return _validity_row_key(self.governing_bound).row_id


class StatuteValidityCheckStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteValidityCheckResult:
    status: StatuteValidityCheckStatus
    issue_codes: tuple[str, ...]
    recomputed_root: str

    @property
    def valid(self) -> bool:
        return self.status is StatuteValidityCheckStatus.VALID


def _eligible_account_bound(
    bound: StatuteValidityBound,
    *,
    as_of: str,
    query_type: str,
) -> bool:
    if bound.effective > as_of:
        return False
    return not (
        query_type == "in_force"
        and bound.enacted is not None
        and bound.enacted > as_of
    )


class _AccountDecision(NamedTuple):
    disposition: ValidityDisposition
    diagnostic_code: str
    governing: StatuteValidityBound | None
    gap: bool


def _derive_account_decision(
    *,
    candidate_present: bool,
    subject_state: ValiditySubjectState,
    as_of: str,
    query_type: str,
    bounds: tuple[StatuteValidityBound, ...],
    residuals: tuple[StatuteValidityResidual, ...],
) -> _AccountDecision:
    if not candidate_present:
        if any(not _bound_temporal_fields_valid(bound) for bound in bounds) or any(
            not _residual_temporal_fields_valid(residual) for residual in residuals
        ):
            return _AccountDecision(
                ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
            )
        if bounds or any(residual.blocking for residual in residuals):
            return _AccountDecision(
                ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
            )
        return _AccountDecision(ValidityDisposition.NOT_COMPUTED, "", None, False)
    if not bounds and not residuals:
        return _AccountDecision(
            ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
        )
    if any(not _bound_temporal_fields_valid(bound) for bound in bounds) or any(
        not _residual_temporal_fields_valid(residual) for residual in residuals
    ):
        return _AccountDecision(
            ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
        )
    if not bounds and not any(residual.blocking for residual in residuals):
        return _AccountDecision(ValidityDisposition.NOT_COMPUTED, "", None, False)

    if ambiguous_bounds(bounds):
        return _AccountDecision(
            ValidityDisposition.UNRESOLVED, VALIDITY_ACCOUNT_CONFLICT, None, False
        )

    eligible = tuple(
        bound
        for bound in bounds
        if _eligible_account_bound(bound, as_of=as_of, query_type=query_type)
    )
    blocking = tuple(
        residual
        for residual in residuals
        if residual.blocking and residual.effective <= as_of
    )
    if blocking:
        latest_effective = max(residual.effective for residual in blocking)
        replacement = tuple(
            bound
            for bound in eligible
            if bound.effective >= latest_effective
        )
        if not replacement:
            latest = max(blocking, key=lambda residual: (residual.effective, residual.code, residual.address))
            return _AccountDecision(
                ValidityDisposition.UNRESOLVED, latest.code, None, False
            )

    if not eligible:
        return _AccountDecision(ValidityDisposition.NOT_YET_EFFECTIVE, "", None, False)

    latest_effective = max(bound.effective for bound in eligible)
    latest = tuple(bound for bound in eligible if bound.effective == latest_effective)
    # Equal semantic ends are equivalent; choose by intrinsic row key, never by
    # source sequence or input/list order.
    governing = min(latest, key=_validity_row_sort_key)
    expired = is_expired_at(governing, as_of)
    return _AccountDecision(
        ValidityDisposition.EXPIRED if expired else ValidityDisposition.ACTIVE,
        "",
        governing,
        late_extension_gap(bounds, governing),
    )


def build_statute_validity_account(
    *,
    statute_id: str,
    candidate_present: bool,
    bounds: Sequence[StatuteValidityBound],
    residuals: Sequence[StatuteValidityResidual],
    as_of: str,
    query_type: str,
    subject_state: ValiditySubjectState = ValiditySubjectState.LIVE,
) -> StatuteValidityAccount:
    """Build a deterministic account from already-typed facts and residue."""

    if not statute_id.strip():
        raise ValueError("validity account requires statute_id")
    if type(candidate_present) is not bool:
        raise TypeError("candidate_present must be bool")
    _validate_query_date(as_of, field="as_of")
    _validate_query_type(query_type)
    normalized_bounds = tuple(sorted(tuple(bounds), key=_validity_row_sort_key))
    normalized_residuals = tuple(sorted(tuple(residuals), key=_validity_residual_sort_key))
    if any(bound.statute_id != statute_id for bound in normalized_bounds):
        raise ValueError("validity account bound statute mismatch")
    if any(residual.statute_id != statute_id for residual in normalized_residuals):
        raise ValueError("validity account residual statute mismatch")
    disposition, diagnostic_code, governing, gap = _derive_account_decision(
        candidate_present=candidate_present,
        subject_state=subject_state,
        as_of=as_of,
        query_type=query_type,
        bounds=normalized_bounds,
        residuals=normalized_residuals,
    )
    complete = disposition is not ValidityDisposition.NOT_COMPUTED
    root = _root_from_payload(
        _account_root_payload(
            statute_id=statute_id,
            candidate_present=candidate_present,
            subject_state=subject_state,
            as_of=as_of,
            query_type=query_type,
            bounds=normalized_bounds,
            residuals=normalized_residuals,
            disposition=disposition,
            diagnostic_code=diagnostic_code,
            governing_row_id=(
                _validity_row_key(governing).row_id if governing is not None else None
            ),
            late_extension_gap_value=gap,
        )
    )
    return StatuteValidityAccount(
        statute_id=statute_id,
        candidate_present=candidate_present,
        subject_state=subject_state,
        as_of=as_of,
        query_type=query_type,
        bounds=normalized_bounds,
        residuals=normalized_residuals,
        disposition=disposition,
        diagnostic_code=diagnostic_code,
        governing_bound=governing,
        late_extension_gap=gap,
        complete=complete,
        account_root=root,
    )


def check_statute_validity_account(
    account: StatuteValidityAccount,
) -> StatuteValidityCheckResult:
    """Compatibility facade for the independent checker module."""

    from lawvm.core.statute_validity_checker import (
        check_statute_validity_account as _check_statute_validity_account,
    )

    return _check_statute_validity_account(account)
