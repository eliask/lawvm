"""Engine-boundary normalization for Finnish säädös ids.

A Finnish statute carries two id orderings that look identical in shape:

- the canonical, user-/cross-reference-facing säädös id ``num/year`` (e.g.
  ``"301/2004"``); and
- the engine-internal ``year/num`` id (e.g. ``"2004/301"``) that keys the
  corpus (``finlex://sd/{year}/{num}/...``) and the amendment index.

These two orderings are a structural hazard: the corpus and amendment index
are keyed *only* in ``year/num`` form, so handing the engine the ``num/year``
form reads no base and (worse) resolves to an *empty* amendment set without
error — a silent degradation to base-only materialization.

This module is the single well-defined boundary that resolves both orderings
to the engine ``year/num`` form, and the place that raises a clear, named
diagnostic when an id is malformed. Resolution against a real corpus (and the
loud failure when an id reads no base) lives at the replay entry point that has
a corpus in hand.
"""
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

# Plausible Finnish statute year window. Finland's statute corpus starts in the
# 1734 lawbook era; the upper bound is a generous guard against typos.
_MIN_PLAUSIBLE_YEAR = 1734
_MAX_PLAUSIBLE_YEAR = 2200

class StatuteIdError(ValueError):
    """A säädös id could not be parsed into a (year, num) pair.

    Distinct, named diagnostic so a malformed/unorderable id can never be
    confused with a generic parse failure or silently degrade downstream.
    """


class FiBaseWorkIdentityBindingKind(StrEnum):
    EXACT_ENGINE_ALIAS = "exact_engine_alias"
    HISTORICAL_INSTANCE_SUFFIX = "historical_instance_suffix"


@dataclass(frozen=True, slots=True)
class FiBaseWorkIdentityBinding:
    """Typed source-docNumber → engine-work identity binding."""

    engine_work_id: str
    source_doc_number: str
    source_engine_id: str
    kind: FiBaseWorkIdentityBindingKind

    rule_id: ClassVar[str] = "fi.base_work_identity_binding.v0"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if require_year_major(self.engine_work_id) != self.engine_work_id:
            raise ValueError("engine_work_id must be exact canonical year/num")
        if (
            type(self.source_doc_number) is not str
            or not self.source_doc_number
            or self.source_doc_number != self.source_doc_number.strip()
        ):
            raise ValueError("source_doc_number must be exact non-empty text")
        if self.source_engine_id != _source_doc_number_engine_id(
            self.source_doc_number
        ):
            raise ValueError("source_engine_id must derive from source_doc_number")
        if type(self.kind) is not FiBaseWorkIdentityBindingKind:
            raise TypeError("kind must be a registered FI identity binding")
        expected = _fi_base_work_identity_binding_kind(
            self.engine_work_id,
            self.source_engine_id,
        )
        if self.kind is not expected:
            raise ValueError("FI base work identity binding kind is stale")


def _is_plausible_year(token: str) -> bool:
    return (
        len(token) == 4
        and token.isascii()
        and token.isdigit()
        and _MIN_PLAUSIBLE_YEAR <= int(token) <= _MAX_PLAUSIBLE_YEAR
    )


def split_year_num(statute_id: str) -> tuple[str, str] | None:
    """Return ``(year, num)`` for a ``year/num`` or ``num/year`` id, else ``None``.

    Disambiguates by which component is a plausible 4-digit year
    (``1734..2200``). When both look like years (rare, pathological), prefers
    the engine ordering where the year is first. Returns ``None`` for anything
    that is not a clean two-component id (caller decides whether that is fatal).
    """
    parts = statute_id.strip().split("/")
    if len(parts) != 2:
        return None
    a, b = parts[0].strip(), parts[1].strip()
    if not a or not b or not a.isascii() or not b.isascii():
        return None
    a_year = _is_plausible_year(a)
    b_year = _is_plausible_year(b)
    if a_year and not b_year:
        return a, b  # already 'year/num'
    if b_year and not a_year:
        return b, a  # 'num/year' -> swap to engine '(year, num)'
    if a_year and b_year:
        return a, b  # ambiguous double-year: assume engine 'year/num'
    return None


def engine_statute_id(statute_id: str) -> str:
    """Normalize a säädös id to engine ``year/num`` form.

    Accepts both orderings (``"301/2004"`` and ``"2004/301"`` both return
    ``"2004/301"``). Ids that are not a recognizable two-component statute id
    (sub-numbered olders like ``"1889/39-001"``, or anything without a
    plausible year) are passed through unchanged — this normalizer only fixes
    the year/num vs num/year ordering hazard and never invents structure it
    cannot prove.
    """
    yn = split_year_num(statute_id)
    if yn is None:
        return statute_id.strip()
    year, num = yn
    return f"{year}/{num}"


def canonical_statute_id(statute_id: str) -> str:
    """Normalize a säädös id to canonical ``num/year`` form (``"301/2004"``).

    Inverse facing form of :func:`engine_statute_id`; used for cross-reference
    and user-facing display. Passes through unrecognized ids unchanged.
    """
    yn = split_year_num(statute_id)
    if yn is None:
        return statute_id.strip()
    year, num = yn
    return f"{num}/{year}"


def _source_doc_number_engine_id(source_doc_number: str) -> str:
    """Parse the Finlex ``docNumber`` field's declared ``number/year`` shape.

    This is intentionally narrower than :func:`engine_statute_id`.  The source
    field has a fixed publisher-defined ordering, so a value such as
    ``1774/1995`` is not the generic double-year ambiguity handled by
    :func:`split_year_num`: it is statute number 1774 from year 1995.
    """

    parts = source_doc_number.split("/")
    if len(parts) != 2:
        raise StatuteIdError(
            "FI_BASE_SOURCE_DOCNUMBER_INVALID: source docNumber must be an "
            "exact number/year pair"
        )
    number, year = parts
    if (
        not number
        or number != number.strip()
        or not (number.isascii() and number.isdigit())
        or not _is_plausible_year(year)
    ):
        raise StatuteIdError(
            "FI_BASE_SOURCE_DOCNUMBER_INVALID: source docNumber must use the "
            "publisher number/year ordering with an exact ASCII decimal number and "
            "a plausible four-digit year"
        )
    return f"{year}/{number}"


def require_year_major(statute_id: str) -> str:
    """Strict year-major gate for user-facing entry points (CLI/exporter boundary).

    Accepts ONLY the engine ``year/num`` ordering where the FIRST ``/``-component
    is a plausible 4-digit year (``1734..2200``): e.g. ``"2004/301"``, ``"1889/39"``.
    A sub-numbered tail is permitted as long as the year is still first:
    ``"1889/39-001"`` is accepted. The id is returned stripped and unchanged.

    Raises :class:`StatuteIdError` (carrying a ``FI_STATUTE_ID_NOT_YEAR_MAJOR``
    marker in its message) for anything whose first component is not a plausible
    year — the Finnish ``num/year`` citation form (``"301/2004"``), a bare number,
    or junk. This boundary **never silently swaps** ``num/year`` to ``year/num``;
    the auto-swap in :func:`split_year_num` is reserved for engine-internal
    resolution where the ordering hazard is already understood.
    """
    raw = statute_id.strip()
    parts = raw.split("/")
    first = parts[0] if parts else ""
    second = parts[1] if len(parts) == 2 else ""
    if (
        len(parts) == 2
        and _is_plausible_year(first)
        and bool(second)
        and second == second.strip()
        and second.isascii()
    ):
        return raw
    raise StatuteIdError(
        f"FI_STATUTE_ID_NOT_YEAR_MAJOR: statute id {statute_id!r} is not year-major. "
        "Use the engine year/num form where the FIRST component is a 4-digit year "
        f"({_MIN_PLAUSIBLE_YEAR}..{_MAX_PLAUSIBLE_YEAR}), e.g. '2004/301' or '1889/39' "
        "(sub-numbered '1889/39-001' is also allowed). The Finnish num/year citation "
        "form (e.g. '301/2004') and bare numbers are rejected here so the id is never "
        "silently swapped."
    )


def _fi_base_work_identity_binding_kind(
    engine_work_id: str,
    source_engine_id: str,
) -> FiBaseWorkIdentityBindingKind:
    if engine_work_id == source_engine_id:
        return FiBaseWorkIdentityBindingKind.EXACT_ENGINE_ALIAS
    work_parts = engine_work_id.split("/")
    source_parts = source_engine_id.split("/")
    if len(work_parts) == 2 and len(source_parts) == 2:
        work_year, work_number = work_parts
        source_year, source_number = source_parts
        suffix_prefix = f"{source_number}-"
        suffix = (
            work_number.removeprefix(suffix_prefix)
            if work_number.startswith(suffix_prefix)
            else ""
        )
        if (
            work_year == source_year
            and len(suffix) == 3
            and suffix.isascii()
            and suffix.isdigit()
        ):
            return FiBaseWorkIdentityBindingKind.HISTORICAL_INSTANCE_SUFFIX
    raise StatuteIdError(
        "FI_BASE_SOURCE_IDENTITY_MISMATCH: canonical engine work id "
        f"{engine_work_id!r} does not match source docNumber "
        f"{source_engine_id!r}; refusing to bind a different source artifact"
    )


def bind_fi_base_work_identity(
    *,
    engine_work_id: str,
    source_doc_number: str,
) -> FiBaseWorkIdentityBinding:
    """Bind one resolved engine work to its source-declared docNumber."""

    exact_engine_id = require_year_major(engine_work_id)
    if exact_engine_id != engine_work_id:
        raise StatuteIdError(
            "FI_BASE_WORK_ID_NOT_EXACT: engine work identity must be canonical "
            "trimmed year/num text"
        )
    if (
        type(source_doc_number) is not str
        or not source_doc_number
        or source_doc_number != source_doc_number.strip()
    ):
        raise StatuteIdError(
            "FI_BASE_SOURCE_DOCNUMBER_INVALID: source docNumber must be an "
            "exact recognizable Finnish statute id"
        )
    source_engine_id = _source_doc_number_engine_id(source_doc_number)
    kind = _fi_base_work_identity_binding_kind(
        engine_work_id,
        source_engine_id,
    )
    return FiBaseWorkIdentityBinding(
        engine_work_id=engine_work_id,
        source_doc_number=source_doc_number,
        source_engine_id=source_engine_id,
        kind=kind,
    )


def looks_like_statute_id(statute_id: str) -> bool:
    """True iff the id is a recognizable two-component ``year``/``num`` säädös id.

    Sub-numbered older ids (``"1889/39-001"``) are not handled by the
    year/num swap and return False; callers that accept them must not assume
    this normalizer reordered them.
    """
    return split_year_num(statute_id) is not None
