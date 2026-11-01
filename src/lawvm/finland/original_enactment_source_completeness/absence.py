"""Attachment and supplement absence over an explicit closed locator universe.

Zero parsed attachment elements are not a certificate. The rule also reads
the selected revision's element and hcontainer carriers and a boundary-exact
locator enumeration of ``finlex://sd/{work}/fin/%`` and ``.../swe/%``.
The selected Finnish ``main.xml`` must be inside that enumeration. A query
that was not run, that omitted the selected expression, or that left a
locator unread stays an unresolved acquisition obligation.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol

from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ABSENCE_SEARCH_RULE_ID,
    ORIGINAL_ENACTMENT_WORK_ID,
)

_ATTACHMENT_LOCAL_NAMES = frozenset({"attachment", "attachments", "schedules"})
_SUPPLEMENT_LOCAL_NAMES = frozenset({"supplement", "supplements"})
_ATTACHMENT_HCONTAINER_NAMES = frozenset(
    {"attachment", "attachments", "schedules", "annex"}
)
_SUPPLEMENT_HCONTAINER_NAMES = frozenset({"supplement", "supplements"})


class AbsenceLocatorSource(Protocol):
    def locators(self, pattern: str) -> list[str]: ...

    def read_locator(self, locator: str) -> bytes | None: ...


class AbsenceCompartmentStatus(StrEnum):
    CHECKED = "absence_checked"
    NOT_PROVED = "absence_uncertified"


HitCompartment = Literal["attachment", "supplement", "both"]
HitKind = Literal["element", "hcontainer", "media", "unclassified_locator"]


@dataclass(frozen=True, slots=True)
class AbsenceQueryRecord:
    query_id: str
    pattern: str
    enumeration_closed: bool
    locators: tuple[str, ...]
    unreadable_locators: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AbsenceHit:
    compartment: HitCompartment
    kind: HitKind
    witness: str


@dataclass(frozen=True, slots=True)
class AbsenceAssessment:
    rule_id: str
    work_id: str
    search_ran: bool
    queries: tuple[AbsenceQueryRecord, ...]
    hits: tuple[AbsenceHit, ...]
    unresolved_obligations: tuple[str, ...]
    attachment_status: AbsenceCompartmentStatus
    supplement_status: AbsenceCompartmentStatus


def closed_work_key(work_id: str) -> str:
    """Return ``work_id`` when it cannot widen a SQL LIKE pattern."""
    year, separator, number = work_id.partition("/")
    if (
        separator != "/"
        or not year.isdigit()
        or not number.isdigit()
        or any(mark in work_id for mark in "%_")
    ):
        raise ValueError("work id is not a closed locator key")
    return work_id


def required_absence_patterns(work_id: str) -> tuple[tuple[str, str], ...]:
    key = closed_work_key(work_id)
    return (
        ("sd_fin_tree", f"finlex://sd/{key}/fin/%"),
        ("sd_swe_tree", f"finlex://sd/{key}/swe/%"),
    )


def _name_attr(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        if key == "name":
            return value
    return None


def _element_hits(
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[AbsenceHit, ...]:
    hits: list[AbsenceHit] = []
    for unit in units.values():
        if unit.local_name in _ATTACHMENT_LOCAL_NAMES:
            hits.append(
                AbsenceHit(
                    compartment="attachment",
                    kind="element",
                    witness=unit.unit_id,
                )
            )
        elif unit.local_name in _SUPPLEMENT_LOCAL_NAMES:
            hits.append(
                AbsenceHit(
                    compartment="supplement",
                    kind="element",
                    witness=unit.unit_id,
                )
            )
        if unit.local_name != "hcontainer":
            continue
        name = _name_attr(unit)
        if name in _ATTACHMENT_HCONTAINER_NAMES:
            hits.append(
                AbsenceHit(
                    compartment="attachment",
                    kind="hcontainer",
                    witness=unit.unit_id,
                )
            )
        elif name in _SUPPLEMENT_HCONTAINER_NAMES:
            hits.append(
                AbsenceHit(
                    compartment="supplement",
                    kind="hcontainer",
                    witness=unit.unit_id,
                )
            )
    return tuple(hits)


def _classify_locator(locator: str, work_id: str) -> str:
    finnish = f"finlex://sd/{work_id}/fin/"
    swedish = f"finlex://sd/{work_id}/swe/"
    if locator == finnish + "main.xml":
        return "main_fi"
    if locator == swedish + "main.xml":
        return "main_sv"
    if locator.startswith(finnish + "media/") or locator.startswith(swedish + "media/"):
        return "media"
    return "other"


def _queries_support_closed_absence(
    work_id: str,
    queries: tuple[AbsenceQueryRecord, ...],
) -> bool:
    """Required patterns were queried and the selected Finnish main was read."""
    try:
        required = required_absence_patterns(work_id)
    except ValueError:
        return False
    if len(queries) != len(required):
        return False
    by_id: dict[str, AbsenceQueryRecord] = {}
    for query in queries:
        if query.query_id in by_id:
            return False
        by_id[query.query_id] = query
    main = f"finlex://sd/{work_id}/fin/main.xml"
    saw_main = False
    for query_id, pattern in required:
        query = by_id.get(query_id)
        if (
            query is None
            or query.pattern != pattern
            or not query.enumeration_closed
            or query.unreadable_locators
        ):
            return False
        prefix = pattern[:-1]
        if any(not locator.startswith(prefix) for locator in query.locators):
            return False
        if main in query.locators:
            saw_main = True
    return saw_main


def _not_run(work_id: str) -> AbsenceAssessment:
    return AbsenceAssessment(
        rule_id=ABSENCE_SEARCH_RULE_ID,
        work_id=work_id,
        search_ran=False,
        queries=(),
        hits=(),
        unresolved_obligations=("search_universe_not_supplied",),
        attachment_status=AbsenceCompartmentStatus.NOT_PROVED,
        supplement_status=AbsenceCompartmentStatus.NOT_PROVED,
    )


def assess_absence_from_units(
    *,
    work_id: str,
    units: dict[str, FinlandFrozenSyntaxUnit] | None,
    source: AbsenceLocatorSource | None,
) -> AbsenceAssessment:
    """Read the closed universe. ``source is None`` leaves both rows uncertified."""
    try:
        closed_work_key(work_id)
    except ValueError:
        return AbsenceAssessment(
            rule_id=ABSENCE_SEARCH_RULE_ID,
            work_id=work_id,
            search_ran=False,
            queries=(),
            hits=(),
            unresolved_obligations=("work_id_not_a_closed_locator_key",),
            attachment_status=AbsenceCompartmentStatus.NOT_PROVED,
            supplement_status=AbsenceCompartmentStatus.NOT_PROVED,
        )
    if source is None:
        return _not_run(work_id)
    queries: list[AbsenceQueryRecord] = []
    unresolved: list[str] = []
    hits: list[AbsenceHit] = []
    saw_selected_main = False
    for query_id, pattern in required_absence_patterns(work_id):
        located = tuple(source.locators(pattern))
        readable: list[str] = []
        unreadable: list[str] = []
        prefix = pattern[:-1]
        for locator in located:
            payload = source.read_locator(locator)
            kind = _classify_locator(locator, work_id)
            if not payload:
                unreadable.append(locator)
                unresolved.append(f"unreadable:{locator}")
            else:
                readable.append(locator)
                if kind == "main_fi":
                    saw_selected_main = True
            if kind == "media":
                hits.append(
                    AbsenceHit(
                        compartment="attachment",
                        kind="media",
                        witness=locator,
                    )
                )
            elif kind == "other":
                hits.append(
                    AbsenceHit(
                        compartment="both",
                        kind="unclassified_locator",
                        witness=locator,
                    )
                )
                unresolved.append(f"unclassified_locator:{locator}")
        in_pattern = all(locator.startswith(prefix) for locator in located)
        queries.append(
            AbsenceQueryRecord(
                query_id=query_id,
                pattern=pattern,
                enumeration_closed=in_pattern and not unreadable,
                locators=tuple(readable),
                unreadable_locators=tuple(unreadable),
            )
        )
    if not saw_selected_main:
        unresolved.append("selected_expression_absent_from_fin_tree")
    if units is None:
        unresolved.append("syntax_not_admitted")
    else:
        hits.extend(_element_hits(units))
    attachment_blocked = any(
        hit.compartment in {"attachment", "both"} for hit in hits
    )
    supplement_blocked = any(
        hit.compartment in {"supplement", "both"} for hit in hits
    )
    closed = _queries_support_closed_absence(work_id, tuple(queries)) and not unresolved
    return AbsenceAssessment(
        rule_id=ABSENCE_SEARCH_RULE_ID,
        work_id=work_id,
        search_ran=True,
        queries=tuple(queries),
        hits=tuple(hits),
        unresolved_obligations=tuple(unresolved),
        attachment_status=(
            AbsenceCompartmentStatus.CHECKED
            if closed and not attachment_blocked
            else AbsenceCompartmentStatus.NOT_PROVED
        ),
        supplement_status=(
            AbsenceCompartmentStatus.CHECKED
            if closed and not supplement_blocked
            else AbsenceCompartmentStatus.NOT_PROVED
        ),
    )


def assess_original_enactment_absence(
    *,
    work_id: str,
    owned_bytes: bytes,
    source: AbsenceLocatorSource,
) -> AbsenceAssessment:
    """Freeze owned bytes with the canonical syntax freezer, then assess."""
    admission = admit_finland_frozen_source_syntax(owned_bytes)
    syntax = admission.syntax
    units = None if syntax is None else index_syntax_units(syntax)
    return assess_absence_from_units(work_id=work_id, units=units, source=source)


def absence_compartment_is_checked(
    assessment: AbsenceAssessment | None,
    compartment: Literal["attachment", "supplement"],
) -> bool:
    if assessment is None or not assessment.search_ran:
        return False
    if assessment.rule_id != ABSENCE_SEARCH_RULE_ID:
        return False
    if assessment.work_id != ORIGINAL_ENACTMENT_WORK_ID:
        return False
    if assessment.unresolved_obligations:
        return False
    if any(query.unreadable_locators for query in assessment.queries):
        return False
    if not _queries_support_closed_absence(assessment.work_id, assessment.queries):
        return False
    status = (
        assessment.attachment_status
        if compartment == "attachment"
        else assessment.supplement_status
    )
    if status is not AbsenceCompartmentStatus.CHECKED:
        return False
    blocked = "attachment" if compartment == "attachment" else "supplement"
    return not any(
        hit.compartment == blocked or hit.compartment == "both"
        for hit in assessment.hits
    )
