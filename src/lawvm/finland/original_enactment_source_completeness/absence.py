from datetime import date
"""Attachment and supplement absence over an explicit closed locator universe.

Zero parsed attachment elements are not a certificate. The rule also reads
the selected revision's element and hcontainer carriers and a boundary-exact
locator enumeration of ``finlex://sd/{work}/fin/%`` and ``.../swe/%``.
The selected Finnish ``main.xml`` must be inside that enumeration. A query
that was not run, that omitted the selected expression, or that left a
locator unread stays an unresolved acquisition obligation.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol, get_args

from lawvm.core.source_read_result import SourceReadProduced, SourceReadResult

from lawvm.finland.corrigendum import (
    BaseSourceCorrectionApplication,
    apply_base_source_corrections,
    base_source_correction_species_holds,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.exact_source_topology.population import AKN_NS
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
_FULL_SCOPE_ATTACHMENT_NAMES = frozenset({"annex", "annexes", "appendix", "appendices", "schedule"})
CAPTURED_ORIGINAL_ABSENCE_RULE_ID = "fi.original_source_scope.compartment_absence.v1"


class AbsenceLocatorSource(Protocol):
    def locators(self, pattern: str) -> list[str]: ...

    def read_locator(self, locator: str) -> bytes | None: ...


class AbsenceCompartmentStatus(StrEnum):
    CHECKED = "absence_checked"
    NOT_PROVED = "absence_uncertified"


HitCompartment = Literal["attachment", "supplement", "both"]
HitKind = Literal["element", "hcontainer", "media", "unclassified_locator"]
_HIT_COMPARTMENTS = frozenset(get_args(HitCompartment))
_HIT_KINDS = frozenset(get_args(HitKind))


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


@dataclass(frozen=True, slots=True)
class CapturedOriginalRead:
    locator: str
    owned_bytes: bytes | None


@dataclass(frozen=True, slots=True)
class CapturedOriginalQuery:
    query_id: str
    pattern: str
    locators: tuple[str, ...]
    reads: tuple[CapturedOriginalRead, ...]


@dataclass(frozen=True, slots=True)
class CapturedOriginalPopulation:
    """Original acquisition operands, not a source-regime adequacy certificate.

    The archive adapter captures locator enumerations and their read outcomes
    in one read transaction.
    A receiver gets this original independently of the candidate assessment.
    Neither these fields nor an empty assessment prove all original law exists
    in a cache. The full-scope owner retains that separate frontier.
    """

    work_id: str
    queries: tuple[CapturedOriginalQuery, ...]


@dataclass(frozen=True, slots=True)
class ReplayOriginalSourceCapture:
    """Replay's archive capture, independent correction policy, and planner claim."""

    population: CapturedOriginalPopulation | None
    allow_corrections: bool | None
    application: BaseSourceCorrectionApplication | None


@dataclass(frozen=True, slots=True)
class CapturedReadCompartmentAssessment:
    read: CapturedOriginalRead | SourceReadResult
    declared_language: str | None
    content_digest: str | None
    syntax_root: str | None
    hits: tuple[AbsenceHit, ...]

    @property
    def locator(self) -> str | None:
        return self.read.claim.locator if isinstance(self.read, SourceReadResult) else self.read.locator

    @property
    def owned_bytes(self) -> bytes | None:
        if isinstance(self.read, SourceReadResult):
            return self.read.value.data if isinstance(self.read.value, SourceReadProduced) else None
        return self.read.owned_bytes


@dataclass(frozen=True, slots=True)
class CapturedOriginalAbsenceAssessment:
    assessment: AbsenceAssessment
    reads: tuple[CapturedReadCompartmentAssessment, ...]
    base_source_correction: BaseSourceCorrectionApplication | None = None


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
    *,
    full_source_scope: bool = False,
) -> tuple[AbsenceHit, ...]:
    # One canonical compartment-label law; the explicit modern scope admits
    # additional annex spellings without altering historical J4's profile.
    attachment_names = _ATTACHMENT_LOCAL_NAMES | (_FULL_SCOPE_ATTACHMENT_NAMES if full_source_scope else frozenset())
    attachment_carriers = _ATTACHMENT_HCONTAINER_NAMES | (_FULL_SCOPE_ATTACHMENT_NAMES if full_source_scope else frozenset())
    hits: list[AbsenceHit] = []
    for unit in units.values():
        if unit.local_name in attachment_names:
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
        if name in attachment_carriers:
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


def _captured_shape(capture: CapturedOriginalPopulation) -> bool:
    """Close primitive/slot shape before hashing, decoding or delegating reads."""
    if type(capture) is not CapturedOriginalPopulation:
        return False
    try:
        if type(capture.work_id) is not str or type(capture.queries) is not tuple:
            return False
        for query in capture.queries:
            if (
                type(query) is not CapturedOriginalQuery
                or type(query.query_id) is not str
                or type(query.pattern) is not str
                or type(query.locators) is not tuple
                or any(type(locator) is not str for locator in query.locators)
                or type(query.reads) is not tuple
            ):
                return False
            for read in query.reads:
                if (
                    type(read) is not CapturedOriginalRead
                    or type(read.locator) is not str
                    or (read.owned_bytes is not None and type(read.owned_bytes) is not bytes)
                ):
                    return False
    except AttributeError:
        return False
    return True


def _original_read_context(
    root: FinlandFrozenSyntaxUnit, *, work_id: str, language: str,
) -> bool:
    """Named Finlex original-AKN read profile, not a legal absence heuristic.

    Fixed direct metadata slots bind expression identity before the existing
    compartment law reads any XML. Unknown contexts remain unsupported.
    """
    def child(unit: FinlandFrozenSyntaxUnit, name: str) -> FinlandFrozenSyntaxUnit | None:
        found = tuple(c for c in unit.children if c.namespace_uri == AKN_NS and c.local_name == name)
        return found[0] if len(found) == 1 else None

    if root.namespace_uri != AKN_NS or root.local_name != "akomaNtoso":
        return False
    act = child(root, "act")
    if act is None or _name_attr(act) != "main":
        return False
    if dict(act.attributes).get("contains") != "originalVersion":
        return False
    meta = child(act, "meta")
    identification = None if meta is None else child(meta, "identification")
    work = None if identification is None else child(identification, "FRBRWork")
    expression = None if identification is None else child(identification, "FRBRExpression")
    work_this = None if work is None else child(work, "FRBRthis")
    expression_this = None if expression is None else child(expression, "FRBRthis")
    language_unit = None if expression is None else child(expression, "FRBRlanguage")
    return (
        work_this is not None and expression_this is not None and language_unit is not None
        and dict(work_this.attributes).get("value") == f"/akn/fi/act/statute/{work_id}/!main"
        and dict(expression_this.attributes).get("value") == f"/akn/fi/act/statute/{work_id}/{language}@/!main"
        and dict(language_unit.attributes).get("language") == language
    )


def _assess_captured_original_absence(
    capture: CapturedOriginalPopulation | ReplayOriginalSourceCapture,
    *,
    selected_main_bytes: bytes | None,
    selected_work_id: str | None = None,
) -> tuple[
    CapturedOriginalAbsenceAssessment,
    tuple[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None], ...],
]:
    """Modern absence over the snapshot locator census and its original reads.

    Historical J4 functions above retain their exact proposition/wire. This
    entry takes no locator source and cannot reopen acquisition. Every XML
    read is frozen once and its hit provenance stays beside that exact read.
    A checked correction relates the raw main read to the selected bytes;
    the absence search still accounts for the independently captured reads.
    """
    replay_source = capture if type(capture) is ReplayOriginalSourceCapture else None
    population = replay_source.population if replay_source is not None else capture
    if type(population) is not CapturedOriginalPopulation or not _captured_shape(population) or (
        selected_main_bytes is not None and type(selected_main_bytes) is not bytes
    ):
        return CapturedOriginalAbsenceAssessment(
            AbsenceAssessment(ABSENCE_SEARCH_RULE_ID, "", False, (), (),
                              ("captured_population_shape_invalid",),
                              AbsenceCompartmentStatus.NOT_PROVED,
                              AbsenceCompartmentStatus.NOT_PROVED), (),
        ), ()
    work_id = population.work_id
    unresolved: list[str] = []
    try:
        required = required_absence_patterns(work_id)
    except ValueError:
        required = ()
        unresolved.append("work_id_not_a_closed_locator_key")
    queries: list[AbsenceQueryRecord] = []
    reads: list[CapturedReadCompartmentAssessment] = []
    contexts: list[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None]] = []
    hits: list[AbsenceHit] = []
    if tuple((query.query_id, query.pattern) for query in population.queries) != required:
        unresolved.append("captured_query_population_mismatch")
    main = f"finlex://sd/{work_id}/fin/main.xml"
    main_count = 0
    main_read: CapturedReadCompartmentAssessment | None = None
    if selected_main_bytes is None:
        unresolved.append("selected_main_bytes_unavailable")
    for query in population.queries:
        prior_obligations = len(unresolved)
        unreadable: list[str] = []
        prefix = query.pattern[:-1]
        enumerated = Counter(query.locators)
        returned = Counter(read.locator for read in query.reads)
        for locator, count in enumerated.items():
            if count != 1:
                unresolved.append(f"duplicate_enumerated_locator:{locator}")
            if locator not in returned:
                unresolved.append(f"missing_locator_read:{locator}")
            if not locator.startswith(prefix):
                unresolved.append(f"out_of_pattern:{locator}")
        for locator, count in returned.items():
            if count != 1:
                unresolved.append(f"duplicate_locator:{locator}")
            if locator not in enumerated:
                unresolved.append(f"unexpected_locator_read:{locator}")
                if not locator.startswith(prefix):
                    unresolved.append(f"out_of_pattern:{locator}")
        census_closed = query.pattern.endswith("%") and len(unresolved) == prior_obligations
        for read in query.reads:
            locator = read.locator
            if locator == main:
                main_count += 1
            # Retain every original value before dispatch, including None,
            # empty bytes and unsupported/media values. A non-XML value can
            # have no XML occurrences without losing its exact byte binding.
            admission = None if read.owned_bytes is None else admit_finland_frozen_source_syntax(read.owned_bytes)
            syntax = None if admission is None else admission.syntax
            units = None if syntax is None or syntax.document_element is None else index_syntax_units(syntax)
            own_hits = () if units is None else _element_hits(units, full_source_scope=True)
            observed = CapturedReadCompartmentAssessment(
                read, {"sd_fin_tree": "fin", "sd_swe_tree": "swe"}.get(query.query_id),
                None if admission is None else admission.owned_bytes_digest,
                None if syntax is None else syntax.syntax_root, own_hits,
            )
            if locator == main:
                main_read = observed
            reads.append(observed)
            contexts.append((observed, units))
            hits.extend(AbsenceHit(hit.compartment, hit.kind,
                                  f"{locator}|{observed.content_digest}|{hit.witness}")
                        for hit in own_hits)
            if not read.owned_bytes:
                unreadable.append(locator)
                unresolved.append(f"unreadable:{locator}")
                continue
            kind = _classify_locator(locator, work_id)
            if kind not in {"main_fi", "main_sv"}:
                hits.append(AbsenceHit("attachment" if kind == "media" else "both",
                                      "media" if kind == "media" else "unclassified_locator", locator))
                unresolved.append(f"unsupported_locator:{locator}")
                continue
            if syntax is None or syntax.document_element is None:
                unresolved.append(f"syntax_not_admitted:{locator}")
            else:
                if not _original_read_context(syntax.document_element, work_id=work_id,
                                              language="fin" if kind == "main_fi" else "swe"):
                    unresolved.append(f"source_expression_context_unqualified:{locator}")
        queries.append(AbsenceQueryRecord(query.query_id, query.pattern,
                                         census_closed and not unreadable,
                                         query.locators, tuple(unreadable)))
    if main_count != 1:
        unresolved.append("selected_main_population_mismatch")
    checked_correction = None
    if not unresolved and replay_source is not None:
        if (
            work_id == selected_work_id
            and main_read is not None
            and main_read.declared_language == "fin"
            and main_read.owned_bytes is not None
            and type(replay_source.allow_corrections) is bool
            and base_source_correction_species_holds(replay_source.application)
        ):
            expected = apply_base_source_corrections(
                main_read.owned_bytes, work_id, allow_corrections=replay_source.allow_corrections,
            )
            if expected == replay_source.application and expected.source_bytes == selected_main_bytes:
                checked_correction = expected
        if checked_correction is None:
            unresolved.append("base_source_correction_binding_mismatch")
    if main_read is not None and main_read.owned_bytes != selected_main_bytes and checked_correction is None:
        unresolved.append("selected_main_bytes_mismatch")
    closed = not unresolved and _queries_support_closed_absence(work_id, tuple(queries))
    attachment_blocked = any(hit.compartment in {"attachment", "both"} for hit in hits)
    supplement_blocked = any(hit.compartment in {"supplement", "both"} for hit in hits)
    return CapturedOriginalAbsenceAssessment(
        AbsenceAssessment(
            CAPTURED_ORIGINAL_ABSENCE_RULE_ID, work_id, True, tuple(queries), tuple(hits),
            tuple(unresolved),
            AbsenceCompartmentStatus.CHECKED if closed and not attachment_blocked else AbsenceCompartmentStatus.NOT_PROVED,
            AbsenceCompartmentStatus.CHECKED if closed and not supplement_blocked else AbsenceCompartmentStatus.NOT_PROVED,
        ), tuple(reads), checked_correction,
    ), tuple(contexts)


def assess_captured_original_absence(
    capture: CapturedOriginalPopulation,
    *,
    selected_main_bytes: bytes,
) -> CapturedOriginalAbsenceAssessment:
    """Public compact assessment; admission indexes stay boundary-local."""
    assessment, _contexts = _assess_captured_original_absence(
        capture, selected_main_bytes=selected_main_bytes,
    )
    return assessment


def captured_read_species_holds(read: CapturedReadCompartmentAssessment) -> bool:
    if type(read) is not CapturedReadCompartmentAssessment:
        return False
    try:
        if type(read.read) is SourceReadResult:
            SourceReadResult(claim=read.read.claim, producer=read.read.producer, value=read.read.value, account=read.read.account)
        elif (type(read.read) is not CapturedOriginalRead
              or type(read.read.locator) is not str
              or (read.read.owned_bytes is not None and type(read.read.owned_bytes) is not bytes)):
            return False
        if ((read.declared_language is not None and type(read.declared_language) is not str)
            or (read.content_digest is not None and type(read.content_digest) is not str)
            or (read.syntax_root is not None and type(read.syntax_root) is not str)
            or type(read.hits) is not tuple):
            return False
        return all(_captured_hit_species_holds(hit) for hit in read.hits)
    except (AttributeError, TypeError, ValueError):
        return False


def _captured_hit_species_holds(hit: AbsenceHit) -> bool:
    if type(hit) is not AbsenceHit:
        return False
    try:
        return (
            type(hit.compartment) is str and hit.compartment in _HIT_COMPARTMENTS
            and type(hit.kind) is str and hit.kind in _HIT_KINDS
            and type(hit.witness) is str
        )
    except AttributeError:
        return False


def captured_absence_species_holds(candidate: CapturedOriginalAbsenceAssessment) -> bool:
    """Only the declared immutable projection is received, before equality."""
    if type(candidate) is not CapturedOriginalAbsenceAssessment:
        return False
    try:
        account = candidate.assessment
        if (
            type(account) is not AbsenceAssessment
            or type(account.rule_id) is not str or type(account.work_id) is not str
            or type(account.search_ran) is not bool
            or type(account.queries) is not tuple or type(account.hits) is not tuple
            or type(account.unresolved_obligations) is not tuple
            or any(type(item) is not str for item in account.unresolved_obligations)
            or not any(account.attachment_status is member for member in AbsenceCompartmentStatus)
            or not any(account.supplement_status is member for member in AbsenceCompartmentStatus)
            or type(candidate.reads) is not tuple
            or (candidate.base_source_correction is not None
                and not base_source_correction_species_holds(candidate.base_source_correction))
        ):
            return False
        for query in account.queries:
            if (type(query) is not AbsenceQueryRecord or type(query.query_id) is not str
                or type(query.pattern) is not str or type(query.enumeration_closed) is not bool
                or type(query.locators) is not tuple or type(query.unreadable_locators) is not tuple
                or any(type(value) is not str for value in (*query.locators, *query.unreadable_locators))):
                return False
        if not all(captured_read_species_holds(read) for read in candidate.reads):
            return False
        if not all(_captured_hit_species_holds(hit) for hit in account.hits):
            return False
    except AttributeError:
        return False
    return True


def _canonical_frbr_akn_uri(work_id: str) -> str:
    return f"/akn/fi/act/statute/{work_id}"


def _canonical_frbr_eli_uri(work_id: str) -> str:
    return f"http://data.finlex.fi/eli/sd/{work_id}/alkup"


def original_frbr_identity_value(
    unit: FinlandFrozenSyntaxUnit,
    parent: FinlandFrozenSyntaxUnit | None,
    *,
    work_id: str,
    language: str | None,
    base_free_unit: bool,
) -> tuple[str, str] | None:
    """The work identity iff the value is exactly the canonical FRBR URI.

    The declared value must equal the canonical AKN or ELI URI for this
    element's role at its FRBR level (parent container) and declared
    expression language - exact equality of the whole value, not segment
    adjacency. Scheme-qualified ELI values are base-independent;
    path-absolute AKN values additionally require a base-free context.
    """
    if unit.namespace_uri != AKN_NS or unit.local_name not in (
            "FRBRthis", "FRBRuri", "FRBRalias"):
        return None
    level = None if parent is None or parent.namespace_uri != AKN_NS else parent.local_name
    if level not in ("FRBRWork", "FRBRExpression", "FRBRManifestation"):
        return None
    year, separator, number = work_id.partition("/")
    if not separator or not year.isdigit() or not number.isdigit():
        return None
    if language is None:
        return None
    akn = _canonical_frbr_akn_uri(work_id)
    eli = _canonical_frbr_eli_uri(work_id)
    expected = {
        ("FRBRthis", "FRBRWork"): akn + "/!main",
        ("FRBRthis", "FRBRExpression"): f"{akn}/{language}@/!main",
        ("FRBRthis", "FRBRManifestation"): f"{akn}/{language}@/!main.xml",
        ("FRBRuri", "FRBRWork"): akn,
        ("FRBRuri", "FRBRExpression"): f"{akn}/{language}@",
        ("FRBRuri", "FRBRManifestation"): f"{akn}/{language}@.akn",
        ("FRBRalias", "FRBRWork"): eli,
        ("FRBRalias", "FRBRExpression"): f"{eli}/{language}",
        ("FRBRalias", "FRBRManifestation"): f"{eli}/{language}/xml",
    }.get((unit.local_name, level))
    if expected is None:
        return None
    attrs = dict(unit.attributes)
    if unit.local_name == "FRBRalias":
        if attrs != {"name": "eli", "value": expected}:
            return None
    elif attrs != {"value": expected}:
        return None
    if "://" not in expected and not base_free_unit:
        return None
    return (level, unit.local_name)


_FRBR_LIFECYCLE_NAMES = frozenset({"dateIssued", "datePublished", "dateProduced"})


def original_frbr_date_declaration(
    unit: FinlandFrozenSyntaxUnit,
    parent: FinlandFrozenSyntaxUnit | None,
) -> tuple[str, str] | None:
    """The declared lifecycle date iff the element is an AKN FRBRdate at
    a FRBR level with exactly a well-formed ISO date and a canonical
    lifecycle name - a metadata label, not printed date or legal time."""
    if unit.namespace_uri != AKN_NS or unit.local_name != "FRBRdate":
        return None
    level = None if parent is None or parent.namespace_uri != AKN_NS else parent.local_name
    if level not in ("FRBRWork", "FRBRExpression", "FRBRManifestation"):
        return None
    attrs = dict(unit.attributes)
    name = attrs.get("name")
    value = attrs.get("date")
    if set(attrs) != {"date", "name"} or name not in _FRBR_LIFECYCLE_NAMES or value is None:
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    return (level, name)


def original_expression_element_id(
    unit: FinlandFrozenSyntaxUnit,
    *,
    eid_counts: Counter[str] | dict[str, int],
) -> str | None:
    """The element's declared id iff it is unique within this expression's
    eId population and in the ASCII-anchored identifier subset
    [A-Za-z_][A-Za-z0-9_.-]* observed in canonical AKN eIds. Broader
    Unicode letter classes are deliberately not claimed."""
    if unit.namespace_uri != AKN_NS:
        return None
    value = dict(unit.attributes).get("eId")
    if type(value) is not str or not value:
        return None
    if eid_counts.get(value) != 1:
        return None
    if not (value[0].isascii() and (value[0].isalpha() or value[0] == "_")):
        return None
    if any(not (c.isascii() and (c.isalnum() or c in "_-.")) for c in value):
        return None
    return value
