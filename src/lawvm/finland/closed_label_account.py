"""D2 — the human closed-label-account carrier (sol C1 completeness authority).

Per sol's frozen contract (``sol_3_2b_ii_d2_contract_2026-07-17.md`` C1): the
current FI parse-totality checker is a candidate-DROP detector with known
false-negative shapes, never an exhaustive population enumerator. A clean
``FULL`` totality run is therefore NECESSARY corroboration, never itself a
completeness proof. The only admissible completeness AUTHORITY for the
milestone witness is a typed, source-root-bound, HUMAN-adjudicated closed
label account: a ledger that classifies every target-bearing source
occurrence in the declared scope as ``accepted``, ``rejected``, ``pending``,
or ``benign``.

This module implements the ChatGPT-Pro-adjudicated rework of that carrier, which supersedes the first (unreviewed) draft on six points:

1. **Content-addressed, attestation-separated identity.** :class:`ClosedLabelAccount`
   is the MACHINE-MATERIALIZED ledger content; its ``account_id`` is a pure
   content address over that content alone. A human never attests to a
   mutable object — they attest to one FIXED ``account_id`` via a SEPARATE
   :class:`ClosedLabelAccountAttestation`, whose own ``attestation_id`` binds
   ``account_id + adjudicator_id + verdict + attested_at + statement``
   (Pro #7). If the account's content changes, its recomputed ``account_id``
   changes and any prior attestation silently stops binding it
   (:meth:`ClosedLabelAccountAttestation.binds`) — there is no "re-point"
   operation.
2. **``source_unit_id`` binding, not a free-standing text hash.** The account
   carries an explicit source LOCATOR (structural path), extraction profile,
   and decoded-node quote hash; ``source_unit_id`` is a content address over
   ``(source_root, locator_kind, structural_locator, extraction_profile,
   quote_hash)`` (Pro #1). ``source_root``/``johtolause_source_hash`` alone
   never prove that a clause was extracted from that source; a consumer must
   independently supply the expected ``source_unit_id`` and require equality.
   ``johtolause_raw_span`` is honestly typed as optional — ``None`` means the
   raw byte span is unavailable, not silently defaulted to a false span.
3. **Per-entry spans + closure.** Each :class:`ClosedLabelEntry` carries a
   ``source_span``; the account requires this span be UNIQUE across all
   entries (Pro #2) — the closure assertion is "every numeral-bearing surface
   span in the source unit is listed exactly once", not "every distinct
   number is listed once" (a duplicate NUMBER at two different spans is two
   entries, never collapsed to one).
4. **Target-work resolution.** :class:`TargetWorkResolution` records how the
   ledger resolved the operative target's *work* (e.g. ``fi:act:283/1995``),
   and every ACCEPTED entry's ``qualified_target_label`` must be scoped under
   that resolved work id (``"<resolved_work_id>/..."``) — never a bare
   ``"section 2"`` label, which is meaningful only after work resolution
   (Pro #3).
5. **LABEL vs PAYLOAD separation.** This carrier closes the operative
   TARGET-LABEL dimension ONLY. It carries no payload-uniqueness fields;
   payload-uniqueness and payload materiality are a SIBLING precondition
   evaluated by the D2 consumer, never folded into this ledger's own closure
   claim (Pro #5).
6. Naming: the human's verdict on an account is a
   :class:`LabelAccountHumanFacingStatus` (``LABEL_ACCOUNT_OPEN`` /
   ``LABEL_COMPLETE_HUMAN_ATTESTED``) — the human-facing vocabulary Pro
   requires (Pro's "COMPLETE_RECOMPUTED is dangerous" note). The D2 consumer
   maps ``LABEL_COMPLETE_HUMAN_ATTESTED`` onto the machine-facing, DISTINCT
   ``FiCandidatePopulationProofStatus.COMPLETE_RECOMPUTED`` token (D1,
   ``relative_candidate_reconcile.py``) — the two vocabularies are never
   conflated.

EVIDENCE ONLY. ``engine`` is the frozen string
``engine:human_source_adjudication_v1`` (mirrors
:class:`~lawvm.core.promotion_chain_carriers.evidence.AdjudicationDecision`'s
``grants_execution_permit=False`` / ``authorizes_mutation=False`` pattern).
Nothing here grants an execution permit, authorizes mutation, or is consumed
by ``apply_resolved_op``/the resolver/permit or receipt code. Evidence never
becomes authority by accumulation (``AGENTS.md:27-33``).

Deliberately FI-local: schema tags and domain separators live here rather
than in ``core/promotion_chain_carriers`` (design §3/§6) — this reuses only
the shared canonical-JSON / content-address primitives from
:mod:`lawvm.core.promotion_chain_carriers.hashing`, never the core
promotion-chain schema namespace.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    content_address,
    is_content_hash,
)

#: New FI-local, D2-scoped schema tags (Pro #7: "Define schema:
#: lawvm.fi.d2.closed_label_account.v0").
SCHEMA_CLOSED_LABEL_ACCOUNT = "lawvm.fi.d2.closed_label_account.v0"
SCHEMA_CLOSED_LABEL_ENTRY = "lawvm.fi.d2.closed_label_account_entry.v0"
SCHEMA_TARGET_WORK_RESOLUTION = "lawvm.fi.d2.target_work_resolution.v0"
SCHEMA_SOURCE_UNIT = "lawvm.fi.d2.source_unit.v0"
SCHEMA_CLOSED_LABEL_ACCOUNT_ATTESTATION = "lawvm.fi.d2.closed_label_account_attestation.v0"

_DOMAIN_CLOSED_LABEL_ENTRY = "fi_d2_closed_label_account_entry.v0"
_DOMAIN_SOURCE_UNIT = "fi_d2_source_unit.v0"
_DOMAIN_CLOSED_LABEL_ACCOUNT = "fi_d2_closed_label_account.v0"
_DOMAIN_CLOSED_LABEL_ACCOUNT_ATTESTATION = "fi_d2_closed_label_account_attestation.v0"

#: The one frozen, closed engine id admissible for this human-adjudication
#: carrier (sol C1). Any other value is a typed rejection.
ENGINE_HUMAN_SOURCE_ADJUDICATION_V1 = "engine:human_source_adjudication_v1"


class LabelDisposition(StrEnum):
    """Closed vocabulary of an adjudicated occurrence's disposition."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PENDING = "pending"
    BENIGN = "benign"


class SourceLocatorKind(StrEnum):
    """Closed vocabulary of how ``johtolause_source_locator`` should be read.

    Only ``XML_STRUCTURAL_LOCATOR`` is admissible today (Pro #1: an
    xpath/structural path into the amending act's XML). Deliberately closed
    to one member for the milestone witness rather than open-ended, so an
    honest "I don't have a locator" cannot silently pass as some other kind.
    """

    XML_STRUCTURAL_LOCATOR = "xml_structural_locator"


class TargetWorkResolutionStatus(StrEnum):
    """Closed vocabulary for how the target work id was resolved (Pro #3)."""

    HUMAN_ATTESTED = "human_attested"
    DETERMINISTIC_EXACT = "deterministic_exact"
    BOTH = "both"


class LabelAccountHumanFacingStatus(StrEnum):
    """Closed, human-facing verdict vocabulary (Pro naming note).

    Deliberately NOT ``COMPLETE_RECOMPUTED`` (Pro: that machine-facing token
    is "dangerous" as a human-facing label because decisive closure is human
    adjudication, not recomputation). The D2 consumer maps
    ``LABEL_COMPLETE_HUMAN_ATTESTED`` onto the DISTINCT machine-facing
    ``FiCandidatePopulationProofStatus.COMPLETE_RECOMPUTED`` token; the two
    enums are never the same type and never interchanged.
    """

    LABEL_ACCOUNT_OPEN = "label_account_open"
    LABEL_COMPLETE_HUMAN_ATTESTED = "label_complete_human_attested"


class ClosedLabelAccountError(Exception):
    """Typed fail-closed rejection raised by this module's carriers."""


def _exact_str(value: object, label: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{label} must be an exact str, got {type(value).__name__}")
    normalized = value.strip()
    if not allow_empty and not normalized:
        raise ValueError(f"{label} must be a non-empty exact str")
    return normalized


def _require_hash(value: object, label: str) -> str:
    normalized = _exact_str(value, label)
    if not is_content_hash(normalized):
        raise ValueError(f"{label} must be a sha256:<64-lower-hex> content hash")
    return normalized


def _require_span(value: object, label: str) -> tuple[int, int]:
    if type(value) is not tuple or len(value) != 2:
        raise TypeError(f"{label} must be an exact (int, int) tuple")
    start, end = value
    if type(start) is not int or type(end) is not int:
        raise TypeError(f"{label} must contain exact ints (not bool)")
    if start < 0 or end < start:
        raise ValueError(f"{label} must satisfy 0 <= start <= end")
    return (start, end)


def _require_optional_span(value: object, label: str) -> tuple[int, int] | None:
    if value is None:
        return None
    return _require_span(value, label)


def _require_registered_enum[T: StrEnum](value: object, enum_type: type[T], label: str) -> T:
    # Establish the exact enum TYPE before dispatching str() on it — a
    # counterfeit exact-class enum with no registered `_value_` must not be
    # trusted (mirrors D1's hostile-enum-field discipline,
    # relative_candidate_reconcile.py:169-183).
    if type(value) is not enum_type:
        raise TypeError(f"{label} must be an exact {enum_type.__name__}, got {type(value).__name__}")
    try:
        member = enum_type(str(value))
    except Exception as exc:
        raise ValueError(f"{label} is not a registered {enum_type.__name__} member") from exc
    if value is not member:
        raise ValueError(f"{label} is not a registered {enum_type.__name__} member")
    return member


@dataclass(frozen=True, slots=True)
class TargetWorkResolution:
    """How the ledger resolved the operative target's WORK (Pro #3).

    E.g. ``surface="asetuksen (283/1995)"``, ``resolved_work_id="fi:act:283/1995"``,
    ``resolution_basis="explicit_statute_number_and_title"``. Every ACCEPTED
    :class:`ClosedLabelEntry` in the owning account must carry a
    ``qualified_target_label`` scoped under ``resolved_work_id`` — a bare
    ``"section 2"`` is meaningful only after this resolution.
    """

    surface: str
    resolved_work_id: str
    resolution_basis: str
    status: TargetWorkResolutionStatus

    def __post_init__(self) -> None:
        object.__setattr__(self, "surface", _exact_str(self.surface, "surface"))
        object.__setattr__(self, "resolved_work_id", _exact_str(self.resolved_work_id, "resolved_work_id"))
        object.__setattr__(self, "resolution_basis", _exact_str(self.resolution_basis, "resolution_basis"))
        object.__setattr__(
            self, "status", _require_registered_enum(self.status, TargetWorkResolutionStatus, "status")
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_TARGET_WORK_RESOLUTION,
            "surface": self.surface,
            "resolved_work_id": self.resolved_work_id,
            "resolution_basis": self.resolution_basis,
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class ClosedLabelEntry:
    """One human-adjudicated occurrence in the closed label ledger.

    Occurrence identity is the entry's ``source_span`` WITHIN the owning
    account's single source unit — never a row ordinal or ``expr#N``
    (``AGENTS.md:142-143``); the owning :class:`ClosedLabelAccount` enforces
    span uniqueness across all its entries.

    ``qualified_target_label`` implements the label/target-work binding
    (Pro #3): it must be non-empty for an ACCEPTED entry (and is validated by
    the owning account to be scoped under its ``target_work_resolution``),
    and must be empty for every other disposition — a rejected/pending/benign
    occurrence never resolves to an accepted target label.
    """

    label_token: str
    reading: str
    disposition: LabelDisposition
    reason: str
    source_span: tuple[int, int]
    qualified_target_label: str
    label_entry_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        disposition = _require_registered_enum(self.disposition, LabelDisposition, "disposition")
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "label_token", _exact_str(self.label_token, "label_token"))
        object.__setattr__(self, "reading", _exact_str(self.reading, "reading"))
        object.__setattr__(self, "reason", _exact_str(self.reason, "reason"))
        object.__setattr__(self, "source_span", _require_span(self.source_span, "source_span"))
        qualified = _exact_str(self.qualified_target_label, "qualified_target_label", allow_empty=True)
        if disposition is LabelDisposition.ACCEPTED and not qualified:
            raise ValueError("qualified_target_label must be non-empty for an ACCEPTED entry")
        if disposition is not LabelDisposition.ACCEPTED and qualified:
            raise ValueError(
                "qualified_target_label must be empty for a non-ACCEPTED entry "
                "(only an accepted occurrence resolves an operative target label)"
            )
        object.__setattr__(self, "qualified_target_label", qualified)
        object.__setattr__(
            self,
            "label_entry_leaf_hash",
            content_address(_DOMAIN_CLOSED_LABEL_ENTRY, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CLOSED_LABEL_ENTRY,
            "label_token": self.label_token,
            "reading": self.reading,
            "disposition": self.disposition.value,
            "reason": self.reason,
            "source_span": list(self.source_span),
            "qualified_target_label": self.qualified_target_label,
        }

    def recompute_leaf_hash(self) -> str:
        return content_address(_DOMAIN_CLOSED_LABEL_ENTRY, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "label_entry_leaf_hash": self.label_entry_leaf_hash}


@dataclass(frozen=True, slots=True)
class ClosedLabelAccount:
    """Content-addressed, source-unit-bound human-adjudication ledger.

    MACHINE-MATERIALIZED content only — carries NO attestation field. A
    human's sign-off is a separate :class:`ClosedLabelAccountAttestation`
    that binds this account's ``account_id`` (Pro #7): attesting is an act on
    a FIXED, already-computed identity, never on a mutable object.

    ``entries`` must be DISJOINT by ``source_span`` (closure = "every
    numeral-bearing surface span in the source unit listed exactly once",
    Pro #2) and must contain at least one ACCEPTED entry (an account with
    none can never bind any produced op). Every ACCEPTED entry's
    ``qualified_target_label`` must be scoped under
    ``target_work_resolution.resolved_work_id``.

    ``source_unit_id`` is derived ONLY from ``source_root``,
    ``source_locator_kind``, ``johtolause_source_locator``,
    ``johtolause_extraction_profile``, and ``johtolause_quote_hash`` (Pro #1)
    — never from ``johtolause_raw_span`` (which may honestly be unavailable)
    and never from any attestation field.

    LABEL-DIMENSION ONLY (Pro #5): this carrier closes the operative
    TARGET-LABEL account. It carries no payload-uniqueness claim; that is a
    sibling precondition the D2 consumer evaluates separately, never folded
    into this ledger's own closure.

    EVIDENCE ONLY: ``authorizes_mutation`` / ``grants_execution_permit`` are
    always ``False``. This carrier never grants replay authority, mints no
    permit, and is never itself sufficient for
    ``FiCandidatePopulationProofStatus.COMPLETE_RECOMPUTED`` — it is one
    necessary conjunct among several (see
    :mod:`lawvm.finland.candidate_population_consumer`).
    """

    engine: str
    source_scope_id: str
    source_root: str
    johtolause_source_hash: str
    source_locator_kind: SourceLocatorKind
    johtolause_source_locator: str
    johtolause_extraction_profile: str
    johtolause_raw_span: tuple[int, int] | None
    johtolause_quote_hash: str
    target_work_resolution: TargetWorkResolution
    entries: tuple[ClosedLabelEntry, ...]
    source_unit_id: str = field(init=False)
    account_id: str = field(init=False)

    authorizes_mutation = False
    grants_execution_permit = False

    def __post_init__(self) -> None:
        engine = _exact_str(self.engine, "engine")
        if engine != ENGINE_HUMAN_SOURCE_ADJUDICATION_V1:
            raise ValueError(f"engine must be exactly {ENGINE_HUMAN_SOURCE_ADJUDICATION_V1!r}")
        object.__setattr__(self, "engine", engine)
        object.__setattr__(self, "source_scope_id", _exact_str(self.source_scope_id, "source_scope_id"))
        object.__setattr__(self, "source_root", _require_hash(self.source_root, "source_root"))
        object.__setattr__(
            self,
            "johtolause_source_hash",
            _require_hash(self.johtolause_source_hash, "johtolause_source_hash"),
        )
        object.__setattr__(
            self,
            "source_locator_kind",
            _require_registered_enum(self.source_locator_kind, SourceLocatorKind, "source_locator_kind"),
        )
        object.__setattr__(
            self,
            "johtolause_source_locator",
            _exact_str(self.johtolause_source_locator, "johtolause_source_locator"),
        )
        object.__setattr__(
            self,
            "johtolause_extraction_profile",
            _exact_str(self.johtolause_extraction_profile, "johtolause_extraction_profile"),
        )
        object.__setattr__(
            self,
            "johtolause_raw_span",
            _require_optional_span(self.johtolause_raw_span, "johtolause_raw_span"),
        )
        object.__setattr__(
            self, "johtolause_quote_hash", _require_hash(self.johtolause_quote_hash, "johtolause_quote_hash")
        )
        if type(self.target_work_resolution) is not TargetWorkResolution:
            raise TypeError("target_work_resolution must be an exact TargetWorkResolution")

        if type(self.entries) is not tuple:
            raise TypeError(f"entries must be an exact tuple, got {type(self.entries).__name__}")
        entries: list[ClosedLabelEntry] = []
        for index, entry in enumerate(self.entries):
            if type(entry) is not ClosedLabelEntry:
                raise TypeError(f"entries[{index}] must be an exact ClosedLabelEntry")
            entries.append(entry)
        if not entries:
            raise ValueError("entries must not be empty")

        # Closure by span disjointness: no source_span may appear twice (a
        # silent double-count or omission would let the ledger misrepresent
        # the scope's true span set, Pro #2).
        seen: set[tuple[int, int]] = set()
        for index, entry in enumerate(entries):
            if entry.source_span in seen:
                raise ValueError(
                    f"entries[{index}] duplicates source_span {entry.source_span}; "
                    "closure requires every numeral-bearing surface span exactly once"
                )
            seen.add(entry.source_span)
        object.__setattr__(self, "entries", tuple(entries))

        if not any(entry.disposition is LabelDisposition.ACCEPTED for entry in entries):
            raise ValueError("entries must contain at least one ACCEPTED entry")

        work_prefix = f"{self.target_work_resolution.resolved_work_id}/"
        for index, entry in enumerate(entries):
            if entry.disposition is LabelDisposition.ACCEPTED and not entry.qualified_target_label.startswith(
                work_prefix
            ):
                raise ValueError(
                    f"entries[{index}].qualified_target_label must start with {work_prefix!r} "
                    "(a bare label like 'section 2' is forbidden without target-work resolution)"
                )

        object.__setattr__(
            self, "source_unit_id", content_address(_DOMAIN_SOURCE_UNIT, self._source_unit_identity_body())
        )
        object.__setattr__(self, "account_id", content_address(_DOMAIN_CLOSED_LABEL_ACCOUNT, self._identity_body()))

    @property
    def accepted_entries(self) -> tuple[ClosedLabelEntry, ...]:
        return tuple(entry for entry in self.entries if entry.disposition is LabelDisposition.ACCEPTED)

    def _source_unit_identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_SOURCE_UNIT,
            "source_root": self.source_root,
            "locator_kind": self.source_locator_kind.value,
            "structural_locator": self.johtolause_source_locator,
            "extraction_profile": self.johtolause_extraction_profile,
            "quote_hash": self.johtolause_quote_hash,
        }

    def _identity_body(self) -> dict[str, JsonValue]:
        ordered_entries = sorted(self.entries, key=lambda entry: entry.label_entry_leaf_hash)
        return {
            "schema": SCHEMA_CLOSED_LABEL_ACCOUNT,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "engine": self.engine,
            "source_scope_id": self.source_scope_id,
            "source_root": self.source_root,
            "johtolause_source_hash": self.johtolause_source_hash,
            "source_locator_kind": self.source_locator_kind.value,
            "johtolause_source_locator": self.johtolause_source_locator,
            "johtolause_extraction_profile": self.johtolause_extraction_profile,
            "johtolause_raw_span": (
                list(self.johtolause_raw_span) if self.johtolause_raw_span is not None else "unavailable"
            ),
            "johtolause_quote_hash": self.johtolause_quote_hash,
            "source_unit_id": self.source_unit_id,
            "target_work_resolution": self.target_work_resolution.to_canonical_dict(),
            "entries": [entry.to_canonical_dict() for entry in ordered_entries],
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_CLOSED_LABEL_ACCOUNT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "account_id": self.account_id}


@dataclass(frozen=True, slots=True)
class ClosedLabelAccountAttestation:
    """A human's signature over ONE fixed :class:`ClosedLabelAccount` identity.

    Pro #7: ``attestation_id = sha256(account_id + adjudicator + verdict +
    timestamp + statement)``. ``account_id`` is compared against the
    account's live :meth:`ClosedLabelAccount.recompute_id` by
    :meth:`binds` — a stale attestation (account content later mutated) no
    longer binds, by construction, with no override.

    EVIDENCE ONLY: this attestation authorizes nothing. Human adjudication
    never flips ``authorizes_mutation``/replay authority (design §5 guard 1).
    """

    account_id: str
    adjudicator_id: str
    verdict: LabelAccountHumanFacingStatus
    attested_at: str
    statement: str
    attestation_id: str = field(init=False)

    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "account_id", _require_hash(self.account_id, "account_id"))
        object.__setattr__(self, "adjudicator_id", _exact_str(self.adjudicator_id, "adjudicator_id"))
        object.__setattr__(
            self,
            "verdict",
            _require_registered_enum(self.verdict, LabelAccountHumanFacingStatus, "verdict"),
        )
        object.__setattr__(self, "attested_at", _exact_str(self.attested_at, "attested_at"))
        object.__setattr__(self, "statement", _exact_str(self.statement, "statement", allow_empty=True))
        object.__setattr__(
            self,
            "attestation_id",
            content_address(_DOMAIN_CLOSED_LABEL_ACCOUNT_ATTESTATION, self._identity_body()),
        )

    def binds(self, account: object) -> bool:
        """Whether this attestation binds ``account``'s CURRENT recomputed id.

        A human attests a FIXED ``account_id``, never a moving object: if
        ``account``'s content changes, its recomputed id changes and this
        attestation silently stops binding it. Fails closed (``False``) for
        any non-``ClosedLabelAccount`` input rather than raising, since a
        binding check is meant to be used as a boolean predicate by callers
        that have already type-checked their own inputs.
        """

        if type(account) is not ClosedLabelAccount:
            return False
        return self.account_id == account.recompute_id()

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CLOSED_LABEL_ACCOUNT_ATTESTATION,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "account_id": self.account_id,
            "adjudicator_id": self.adjudicator_id,
            "verdict": self.verdict.value,
            "attested_at": self.attested_at,
            "statement": self.statement,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_CLOSED_LABEL_ACCOUNT_ATTESTATION, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "attestation_id": self.attestation_id}
