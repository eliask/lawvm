"""UK legislation effect-feed records and acquisition helpers."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, parse_qsl, urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import etree as ET

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.http_identity import LAWVM_USER_AGENT
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.uk_legislation.affecting_class import (
    _UK_AFFECTING_URI_SLUG_RE,
    affecting_class_slug,
    is_affecting_class_recognized,
)
from lawvm.uk_legislation.source_state import (
    UKStatuteXmlAcquisitionState,
    classify_uk_statute_xml_acquisition,
)

if TYPE_CHECKING:
    from farchive import Farchive
    from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead

_LEG_BASE = "https://www.legislation.gov.uk"
_USER_AGENT = LAWVM_USER_AGENT
_ATOM = "{http://www.w3.org/2005/Atom}"
_LEG = "{http://www.legislation.gov.uk/namespaces/legislation}"
_UKM = "{http://www.legislation.gov.uk/namespaces/metadata}"
_OPENSEARCH = "{http://a9.com/-/spec/opensearch/1.1/}"

# Effect types that directly imply textual changes we can extract.
STRUCTURAL_EFFECT_TYPES = frozenset(
    {
        "inserted",
        "entry inserted",
        "words inserted",
        "word inserted",
        "words added",
        "word added",
        "words substituted",
        "substituted for words",
        "word substituted",
        "substituted",
        "words repealed",
        "word repealed",
        "repealed",
        "entry repealed",
        "repealed in part",
        "words omitted",
        "word omitted",
        "omitted",
        "entry omitted",
    }
)

_COMMENCEMENT_EFFECT_TYPES = frozenset(
    {
        "appointed day(s)",
        "coming into force",
        "commencement order",
    }
)

# Page one declares the expected page population for one generation.
# Keep the residual rule ids stable for strict mode, the evidence bundle, and the UK
# totality ledger.
UK_EFFECT_FEED_GENERATION_PAGE_COUNT_MISSING_RULE_ID = (
    "uk_effect_feed_generation_page_count_missing_rejected"
)
UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID = (
    "uk_effect_feed_generation_ambiguous_rejected"
)
UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID = (
    "uk_effect_feed_generation_incomplete_rejected"
)
UK_EFFECT_FEED_DUPLICATE_ID_DEDUP_RULE_ID = (
    "uk_effect_feed_duplicate_effect_id_deduplicated_recorded"
)
UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID = (
    "uk_effect_feed_duplicate_effect_id_conflict_rejected"
)
UK_EFFECT_FEED_DUPLICATE_ID_APPLIED_REFRESH_RULE_ID = (
    "uk_effect_feed_duplicate_effect_id_applied_refresh_recorded"
)

# Affecting-class slug derivation lives in ``lawvm.uk_legislation.affecting_class``
# (single source of truth under AGENTS.md §2.6 — duplicated ``cls.lower()`` shapes
# now route through one shared helper). The map is necessarily incomplete
# (legislation.gov.uk has many types), so it is NOT the authoritative source for
# the affecting-act id — the effect AffectingURI is. A class absent from the map,
# with no usable URI, raises ``UnmappedAffectingClass`` (AGENTS.md §1.10) and is
# surfaced loudly via the ``uk_affecting_act_class_unmapped_rejected`` finding
# rather than guessed as ``cls.lower()``.

# Affecting-act classes authored by a devolved legislature/executive. A devolved
# instrument has no legislative competence over the whole United Kingdom extent
# of a UK-wide enactment, so a "repealed" effect it authors against the *whole*
# of a UK Public General Act can only repeal that Act *as it extends to* the
# devolved territory — never the Act's full UK extent. The corresponding slug
# prefixes are used to recognize a devolved affecting act when only a URI/slug is
# available.
_UK_DEVOLVED_AFFECTING_CLASSES = frozenset(
    {
        "WelshParliamentAct",
        "WelshStatutoryInstrument",
        "NationalAssemblyForWalesMeasure",
        "NationalAssemblyForWalesAct",
        "ScottishAct",
        "ScottishParliamentAct",
        "ScottishStatutoryInstrument",
        "NorthernIrelandAssemblyMeasure",
        "NorthernIrelandParliamentAct",
        "NorthernIrelandStatutoryRule",
        "NorthernIrelandOrderInCouncil",
    }
)
_UK_DEVOLVED_AFFECTING_SLUG_PREFIXES = frozenset(
    {"asc", "wsi", "mwa", "anaw", "asp", "ssi", "mnia", "apni", "nisr", "nisi"}
)
# Affected-act classes whose enactments carry a UK-wide (at least England-&-Wales
# or broader) extent that a single devolved legislature cannot wholly repeal.
_UK_WIDE_AFFECTED_CLASSES = frozenset(
    {
        "UnitedKingdomPublicGeneralAct",
        "UnitedKingdomLocalAct",
        "GreatBritainAct",
        "EnglandAndWalesAct",
    }
)


class UKXmlAcquisitionError(ValueError):
    """A downloaded UK XML response failed the cache-admission gate.

    The legacy metadata writer used to persist every transport-successful body,
    including HTML error pages and truncated XML.  Carry the typed acquisition
    state and URL on the exception so callers can distinguish source pathology
    from transport failure without re-fetching the response.
    """

    def __init__(self, *, url: str, state: UKStatuteXmlAcquisitionState) -> None:
        self.url = url
        self.state = state
        status = state.error_code or state.acquisition_status.value
        detail = f"UK XML acquisition rejected ({status}) for {url}"
        if state.parse_error:
            detail = f"{detail}: {state.parse_error}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class UKSourceTableColumnRecovery:
    """One source-column to live-column preimage correspondence.

    This is an evidence carrier, not a free-form replay permission.  A
    source-pinned claim owns the correspondence; table replay still requires
    one unique anchor in the named live column and applies the payload only to
    the source-named destination column.
    """

    source_column: int
    live_column: int

    def __post_init__(self) -> None:
        if type(self.source_column) is not int:
            raise TypeError("source_column must be an integer")
        if self.source_column < 1:
            raise ValueError("source_column must be a positive integer")
        if type(self.live_column) is not int:
            raise TypeError("live_column must be an integer")
        if self.live_column < 1:
            raise ValueError("live_column must be a positive integer")

    def to_dict(self) -> dict[str, int]:
        return {
            "source_column": self.source_column,
            "live_column": self.live_column,
        }


def _uk_effect_feed_diagnostic(
    *,
    rule_id: str,
    phase: str,
    reason: str,
    blocking: bool,
    **detail: Any,
) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id=rule_id,
        family="source_pathology",
        phase=phase,
        reason=reason,
        blocking=blocking,
        detail=detail,
    )


@dataclass(frozen=True, slots=True)
class UKEffectsFeedAcquisitionFailure:
    """Typed failure for the legacy on-disk effects-feed fetcher.

    The manual fetch script predates the archive-backed acquisition report and
    has no report sink of its own.  Keeping the failure as a carrier still
    preserves the source witness when the script exits: a caller can inspect
    the statute, page, stable reason code, and bounded response preview without
    re-running the network request.
    """

    statute_id: str
    page: int
    url: str
    rule_id: str
    reason_code: str
    source_preview: str

    def __post_init__(self) -> None:
        for field_name, value in (
            ("statute_id", self.statute_id),
            ("url", self.url),
            ("rule_id", self.rule_id),
            ("reason_code", self.reason_code),
            ("source_preview", self.source_preview),
        ):
            if type(value) is not str:
                raise TypeError(f"effect-feed acquisition {field_name} must be text")
        if not self.statute_id.strip():
            raise ValueError("effect-feed acquisition requires statute_id")
        if not self.url.strip():
            raise ValueError("effect-feed acquisition requires url")
        if not self.rule_id.strip() or not self.reason_code.strip():
            raise ValueError("effect-feed acquisition requires rule and reason")
        if type(self.page) is not int:
            raise TypeError("effect-feed acquisition page must be an integer")
        if self.page < 1:
            raise ValueError("effect-feed acquisition page must be positive")

    def to_dict(self) -> dict[str, str | int]:
        return {
            "statute_id": self.statute_id,
            "page": self.page,
            "url": self.url,
            "rule_id": self.rule_id,
            "reason_code": self.reason_code,
            "source_preview": self.source_preview,
        }


class UKEffectsFeedAcquisitionError(RuntimeError):
    """Blocking, source-witnessed failure from the legacy effects pager."""

    def __init__(self, failure: UKEffectsFeedAcquisitionFailure) -> None:
        self.failure = failure
        super().__init__(
            f"{failure.rule_id}: {failure.reason_code} for "
            f"{failure.statute_id} page {failure.page} ({failure.url})"
        )


@dataclass(frozen=True, slots=True)
class UKEffectFeedPageRevision:
    locator: str
    sha256: str

    def __post_init__(self) -> None:
        if (
            type(self.locator) is not str or not self.locator.strip()
            or type(self.sha256) is not str or len(self.sha256) != 64
            or not is_sha256_identifier(self.sha256)
        ):
            raise ValueError("each effect feed page requires a URL and a lowercase SHA-256")


@dataclass(frozen=True, slots=True)
class UKEffectFeedCapture:
    """Exact page revisions, with the first locator selecting the query family."""

    pages: tuple[UKEffectFeedPageRevision, ...]

    def __post_init__(self) -> None:
        if type(self.pages) is not tuple or any(
            type(page) is not UKEffectFeedPageRevision for page in self.pages
        ):
            raise TypeError("effect feed capture requires a tuple of page revisions")

    def page_revisions(self) -> tuple[dict[str, str], ...]:
        return tuple({"locator": page.locator, "sha256": page.sha256} for page in self.pages)


@dataclass(frozen=True, slots=True)
class UKEffectFeedPageObservation:
    locator: str
    sha256: str
    observed_from: datetime
    observed_until: datetime | None

    def __post_init__(self) -> None:
        if type(self.locator) is not str or not self.locator.strip():
            raise ValueError("effect feed observation requires a locator")
        if type(self.sha256) is not str or not is_sha256_identifier(self.sha256):
            raise ValueError("effect feed observation requires a lowercase SHA-256")
        if type(self.observed_from) is not datetime or self.observed_from.tzinfo is None:
            raise TypeError("effect feed observation start must be an aware datetime")
        if self.observed_from.utcoffset() is None:
            raise ValueError("effect feed observation start must have a UTC offset")
        if self.observed_until is not None and (
            type(self.observed_until) is not datetime or self.observed_until.tzinfo is None
        ):
            raise TypeError("effect feed observation end must be an aware datetime")
        if self.observed_until is not None:
            if self.observed_until.utcoffset() is None:
                raise ValueError("effect feed observation end must have a UTC offset")
            if self.observed_until.astimezone(UTC) <= self.observed_from.astimezone(UTC):
                raise ValueError("effect feed observation interval must be increasing")


_EFFECT_FEED_PAGE_NUMBER_FIELDS = frozenset(
    {"observed_pages", "missing_pages", "duplicate_pages", "missing_payload_pages"}
)


def _validate_effect_feed_page_set_tuples(owner: str, carrier: Any, *field_names: str) -> None:
    """Require each named page-set tuple field to be sorted, unique and homogeneous."""
    for field_name in field_names:
        values = getattr(carrier, field_name)
        if type(values) is not tuple:
            raise TypeError(f"{owner} {field_name} must be a tuple")
        if field_name in _EFFECT_FEED_PAGE_NUMBER_FIELDS:
            if any(type(value) is not int or value < 1 for value in values):
                raise ValueError(f"{owner} {field_name} must contain positive pages")
            if values != tuple(sorted({value for value in values if type(value) is int})):
                raise ValueError(f"{owner} {field_name} must be sorted and unique")
        elif any(type(value) is not str or not value.strip() for value in values):
            raise ValueError(f"{owner} {field_name} must contain text")


@dataclass(frozen=True, slots=True)
class UKEffectFeedCutoffPageSet:
    """The page set a cutoff diagnostic certifies, as evidence and not replay input.

    These are the facts a generation certificate established about the pages
    active at one UTC instant, with the capture left out: page one's
    declarations, the page numbers that were missing, duplicated, invalid or
    conflicting, and the exact revisions the facts were issued over.  A page set
    chosen by observation time is not one publisher generation, so no attribute
    here is a :class:`UKEffectFeedCapture`; a reader that wants effect rows from
    these bytes states its own exact capture over ``pages``.
    """

    statute_id: str
    page_one_locator: str | None
    declared_page_count: int | None
    declared_result_count: int | None
    pages: tuple[UKEffectFeedPageRevision, ...]
    page_one_payload_valid: bool
    missing_pages: tuple[int, ...] = ()
    duplicate_pages: tuple[int, ...] = ()
    invalid_locators: tuple[str, ...] = ()
    missing_payload_pages: tuple[int, ...] = ()
    invalid_payload_locators: tuple[str, ...] = ()
    conflicting_page_count_locators: tuple[str, ...] = ()
    capture_errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("effect feed cutoff page set requires statute_id")
        if self.page_one_locator is not None and (
            type(self.page_one_locator) is not str or not self.page_one_locator.strip()
        ):
            raise ValueError("effect feed cutoff page set page-one locator must be text")
        for field_name in ("declared_page_count", "declared_result_count"):
            value = getattr(self, field_name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(
                    f"effect feed cutoff page set {field_name} must be non-negative"
                )
        if type(self.pages) is not tuple or any(
            type(page) is not UKEffectFeedPageRevision for page in self.pages
        ):
            raise TypeError("effect feed cutoff page set requires typed page revisions")
        if type(self.page_one_payload_valid) is not bool:
            raise TypeError("effect feed cutoff page set payload flag must be bool")
        _validate_effect_feed_page_set_tuples(
            "effect feed cutoff page set",
            self,
            "missing_pages",
            "duplicate_pages",
            "invalid_locators",
            "missing_payload_pages",
            "invalid_payload_locators",
            "conflicting_page_count_locators",
            "capture_errors",
        )
        if not self.pages and (self.declared_result_count is not None or self.capture_errors):
            raise ValueError(
                "effect feed cutoff page set requires pinned revisions for capture evidence"
            )

    @property
    def complete(self) -> bool:
        """Return whether every declared page has one valid pinned payload."""
        return bool(
            self.page_one_payload_valid
            and self.declared_page_count is not None
            and self.pages
            and not self.missing_pages
            and not self.duplicate_pages
            and not self.invalid_locators
            and not self.missing_payload_pages
            and not self.invalid_payload_locators
            and not self.conflicting_page_count_locators
            and not self.capture_errors
        )


@dataclass(frozen=True, slots=True)
class UKEffectFeedCutoffDiagnostic:
    """The archived page set a statute's effect feed had at one UTC instant.

    This is an observation about the archive, not a dated answer.  The active
    pages are chosen by their observation spans, and ``certificate`` proves the
    page set is internally consistent; it binds no publisher generation and
    holds no :class:`UKEffectFeedCapture` at any depth, because a page set
    chosen by observation time is not one generation.
    ``load_effects_for_statute_from_archive`` therefore refuses this carrier,
    and a caller that wants effect rows from archived bytes states its own
    exact :class:`UKEffectFeedCapture` pins.
    """

    statute_id: str
    cutoff: datetime
    observations: tuple[UKEffectFeedPageObservation, ...]
    certificate: UKEffectFeedCutoffPageSet

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("effect feed cutoff diagnostic requires a statute id")
        if type(self.cutoff) is not datetime or self.cutoff.tzinfo is None:
            raise TypeError("effect feed diagnostic cutoff must be an aware datetime")
        if self.cutoff.utcoffset() is None:
            raise ValueError("effect feed diagnostic cutoff must have a UTC offset")
        if type(self.observations) is not tuple or any(
            type(item) is not UKEffectFeedPageObservation for item in self.observations
        ):
            raise TypeError("effect feed diagnostic requires typed page observations")
        cutoff = self.cutoff.astimezone(UTC)
        for item in self.observations:
            if cutoff < item.observed_from or (
                item.observed_until is not None and cutoff >= item.observed_until
            ):
                raise ValueError(f"effect feed observation does not contain the cutoff: {item.locator}")
        if type(self.certificate) is not UKEffectFeedCutoffPageSet:
            raise TypeError("effect feed diagnostic requires its cutoff page set")
        if not self.certificate.complete:
            raise ValueError("effect feed diagnostic requires a complete page set")
        if tuple((item.locator, item.sha256) for item in self.observations) != tuple(
            (page.locator, page.sha256) for page in self.certificate.pages
        ):
            raise ValueError("effect feed observations must match the certified page revisions")

    def readout(self) -> str:
        """Render this diagnostic for a reader inspecting one archive cutoff.

        The text lists the selected page pins and the page set's declared
        counts, and states what that page set does not establish.  Effect rows
        are deliberately absent: pages selected by observation time are not one
        publisher generation, so nothing here is dated replay input.
        """
        certificate = self.certificate
        lines = [
            (
                f"effect feed cutoff diagnostic: {self.statute_id} at "
                f"{self.cutoff.astimezone(UTC).isoformat()}"
            ),
            (
                f"page set: {len(self.observations)} observed, "
                f"declared totalPages {certificate.declared_page_count}, "
                f"declared totalResults {certificate.declared_result_count}"
            ),
            (
                "certificate: complete over this observation-active page set; it carries "
                "no publisher generation identifier and is not a dated answer"
            ),
        ]
        for item in self.observations:
            observed_until = (
                item.observed_until.astimezone(UTC).isoformat()
                if item.observed_until is not None else "open"
            )
            lines.append(
                f"page {_effect_feed_page_number(item.locator)}: {item.locator} "
                f"sha256 {item.sha256} "
                f"observed [{item.observed_from.astimezone(UTC).isoformat()}, {observed_until})"
            )
        lines.append(
            "effect rows: none; read pinned bytes through an explicit UKEffectFeedCapture"
        )
        return "\n".join(lines)


class UKEffectFeedCutoffDiagnosticError(ValueError):
    """The archived page set at a cutoff cannot be described without substitution."""

    def __init__(
        self,
        message: str,
        *,
        certificate: UKEffectFeedCutoffPageSet | None = None,
    ) -> None:
        self.certificate = certificate
        super().__init__(message)


class UKEffectFeedCaptureRequiredError(TypeError):
    """The ordinary effect loader takes exact page captures, never a cutoff diagnostic."""


@dataclass(frozen=True, slots=True)
class UKEffectFeedGenerationCertificate:
    """Evidence about whether archived effect pages form one generation.

    This carrier is deliberately separate from :class:`UKEffectRecord`: a
    page's effect rows are not replay input until the page set itself has been
    proven complete.  ``complete`` is therefore a derived property, never an
    author-carried permission.
    """

    statute_id: str
    page_one_locator: str | None
    declared_page_count: int | None
    observed_pages: tuple[int, ...]
    missing_pages: tuple[int, ...]
    duplicate_pages: tuple[int, ...]
    invalid_locators: tuple[str, ...]
    missing_payload_pages: tuple[int, ...]
    invalid_payload_locators: tuple[str, ...]
    conflicting_page_count_locators: tuple[str, ...]
    page_one_payload_valid: bool
    invalid_payload_source_preview: str
    capture: UKEffectFeedCapture | None = None
    declared_result_count: int | None = None
    capture_errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("effect generation certificate requires statute_id")
        if self.page_one_locator is not None and (
            type(self.page_one_locator) is not str or not self.page_one_locator.strip()
        ):
            raise ValueError("effect generation certificate page-one locator must be text")
        if self.declared_page_count is not None and (
            type(self.declared_page_count) is not int or self.declared_page_count < 0
        ):
            raise ValueError("effect generation certificate page count must be non-negative")
        if type(self.page_one_payload_valid) is not bool:
            raise TypeError("effect generation certificate payload flag must be bool")
        if type(self.invalid_payload_source_preview) is not str:
            raise TypeError("effect generation certificate source preview must be text")
        if self.capture is not None and type(self.capture) is not UKEffectFeedCapture:
            raise TypeError("effect generation certificate capture must be a UKEffectFeedCapture")
        if self.declared_result_count is not None and (
            type(self.declared_result_count) is not int or self.declared_result_count < 0
        ):
            raise ValueError("effect generation certificate result count must be non-negative")
        _validate_effect_feed_page_set_tuples(
            "effect generation certificate",
            self,
            "observed_pages",
            "missing_pages",
            "duplicate_pages",
            "invalid_locators",
            "missing_payload_pages",
            "invalid_payload_locators",
            "conflicting_page_count_locators",
            "capture_errors",
        )
        if self.capture is None and (self.declared_result_count is not None or self.capture_errors):
            raise ValueError("effect generation certificate requires a capture for capture evidence")
        if self.capture is not None and not self.capture_errors and (
            not self.capture.pages or self.declared_result_count is None
        ):
            raise ValueError(
                "effect generation certificate requires an error for an empty capture or missing result count"
            )

    @property
    def complete(self) -> bool:
        """Return whether every required page has one valid payload."""
        return bool(
            self.page_one_payload_valid
            and self.declared_page_count is not None
            and not self.missing_pages
            and not self.duplicate_pages
            and not self.invalid_locators
            and not self.missing_payload_pages
            and not self.invalid_payload_locators
            and not self.conflicting_page_count_locators
            and not self.capture_errors
        )


@dataclass(frozen=True, slots=True)
class UKEffectDuplicateIdGroup:
    """Typed duplicate-effect identity evidence from one parsed feed set."""

    effect_id: str
    row_indexes: tuple[int, ...]
    variant_count: int

    def __post_init__(self) -> None:
        if type(self.effect_id) is not str or not self.effect_id.strip():
            raise ValueError("duplicate effect group requires effect_id")
        if type(self.row_indexes) is not tuple or len(self.row_indexes) < 2:
            raise ValueError("duplicate effect group requires at least two row indexes")
        if any(type(index) is not int or index < 0 for index in self.row_indexes):
            raise ValueError("duplicate effect group row indexes must be non-negative integers")
        if self.row_indexes != tuple(sorted(set(self.row_indexes))):
            raise ValueError("duplicate effect group row indexes must be sorted and unique")
        if type(self.variant_count) is not int or self.variant_count < 1:
            raise ValueError("duplicate effect group variant_count must be positive")

    @property
    def semantically_identical(self) -> bool:
        return self.variant_count == 1


def _effects_feed_source_preview(data: bytes) -> str:
    """Return a bounded source witness for a rejected downloaded payload."""
    return data[:400].decode("utf-8", errors="replace")


def _parse_effects_feed_payload(data: bytes) -> tuple[ET._Element | None, str | None]:
    """Parse one downloaded body and require an Atom ``feed`` root."""
    try:
        root = parse_corpus_xml(data)
    except ET.XMLSyntaxError:
        return None, "malformed_effects_feed"
    root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
    if root_name != "feed":
        return None, "unexpected_effects_feed_root"
    return root, None


def _validated_effects_feed_page(
    *,
    statute_id: str,
    page: int,
    url: str,
    data: bytes,
) -> ET._Element:
    """Return a parsed feed or raise a typed, non-persisting rejection."""
    root, payload_error = _parse_effects_feed_payload(data)
    if root is not None and payload_error is None:
        return root
    reason_code = payload_error or "malformed_effects_feed"
    raise UKEffectsFeedAcquisitionError(
        UKEffectsFeedAcquisitionFailure(
            statute_id=statute_id,
            page=page,
            url=url,
            rule_id="uk_legacy_effects_feed_payload_rejected",
            reason_code=reason_code,
            source_preview=_effects_feed_source_preview(data),
        )
    )


def _is_uk_renumber_effect_type(effect_type: str) -> bool:
    return bool(re.search(r"\brenumbered\s+as\b", str(effect_type or ""), flags=re.I))


def _is_uk_repealed_by_effect_type(effect_type: str) -> bool:
    return str(effect_type or "").strip().lower().startswith("repealed by ")


# Grab a trailing parenthetical with a single non-nested quantifier, then
# validate each whitespace-separated token as a dotted date in Python — this
# keeps the "wholly dates" guard without a nested backtracking quantifier.
_UK_EFFECT_TYPE_TRAILING_PAREN_RE = compile_classifier_regex(r"\s{0,8}\(([^)]{0,420})\)\s{0,8}$", classifier_id="uk_legislation.effects.uk_effect_type_trailing_paren_re", enable_prefilter=True)
_UK_DOTTED_DATE_RE = compile_classifier_regex(r"^\d{1,2}\.\d{1,2}\.\d{4}$", classifier_id="uk_legislation.effects.uk_dotted_date_re", enable_prefilter=True)


def _iso_from_uk_dotted_date(token: str) -> str:
    day, month, year = token.split(".")
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def normalize_uk_effect_type_trailing_date(raw_type: str) -> tuple[str, list[str]]:
    """Split a trailing ``(D.M.YYYY ...)`` commencement qualifier off a feed Type.

    legislation.gov.uk sometimes writes the commencement date into the effect
    ``Type`` cell (e.g. ``"added (1.7.1999)"``) instead of ``InForceDates``. The
    trailing date defeats the exact-string structural/nonstructural classification
    in :class:`UKEffectRecord`, so the effect is silently treated as non-replayable
    and its insert is dropped. This returns ``(base_type, [iso_date, ...])`` where
    ``base_type`` has the trailing pure-date parenthetical removed and the dates are
    ISO-normalized. Non-date qualifiers (``"(EW)"``, ``"(temp.)"``, ``"(1)"`` ...)
    are deliberately left intact — only a parenthetical that is wholly dates is
    treated as a misplaced commencement date.
    """
    text = str(raw_type or "")
    match = _UK_EFFECT_TYPE_TRAILING_PAREN_RE.search(text)
    if match is None:
        return text, []
    tokens = match.group(1).split()
    if not tokens or not all(_UK_DOTTED_DATE_RE.match(tok) for tok in tokens):
        return text, []
    dates = [_iso_from_uk_dotted_date(tok) for tok in tokens]
    return text[: match.start()].rstrip(), dates


def _apply_uk_effect_type_date_qualifier(
    raw_type: str,
    in_force_dates: list[dict[str, Any]],
) -> str:
    """Return the base effect type, recovering any trailing date into in-force dates."""
    base_type, qualifier_dates = normalize_uk_effect_type_trailing_date(raw_type)
    for iso_date in qualifier_dates:
        if any(str(existing.get("date") or "") == iso_date for existing in in_force_dates):
            continue
        in_force_dates.append(
            {
                "date": iso_date,
                "applied": "true",
                "prospective": "false",
                "source": "type_date_qualifier",
            }
        )
    return base_type


UK_SCHEDULE_WORDS_BEFORE_TABLE_SUBSTITUTION_RULE_ID = (
    "uk_effect_schedule_words_before_table_substitution_lowered"
)


def uk_nonstructural_replay_candidate_family_for_effect_type(effect_type: str) -> str:
    """Return the nonstructural replay family implied by an effects-feed type."""
    effect_type = " ".join(str(effect_type or "").strip().lower().split())
    if effect_type.startswith("substituted"):
        if effect_type in {"substituted for word", "substituted for words"}:
            return ""
        if "for the words before the table substitute" in effect_type:
            return "substituted_schedule_words_before_table"
        return "substituted_for_series"
    if effect_type.startswith("revoked"):
        return "revoked_repeal"
    if effect_type.startswith("ceases to have effect"):
        return "ceases_to_have_effect_repeal"
    if effect_type == "added":
        return "added_source_structural_insert"
    if effect_type == "amended":
        return "amended_source_text_patch"
    return ""


def uk_nonstructural_replay_candidate_family(
    effect: "UKEffectRecord",
    *,
    applicability_mode: str = "effective_date_plus_feed_applied",
) -> str:
    """Return the nonstructural effect row family that may still replay."""
    if not effect.is_applicable_for_replay(applicability_mode=applicability_mode):
        return ""
    return uk_nonstructural_replay_candidate_family_for_effect_type(effect.effect_type)


def uk_effect_requires_affecting_source_for_replay(
    effect: "UKEffectRecord",
    *,
    applicability_mode: str = "effective_date_plus_feed_applied",
) -> bool:
    """Return True when replay can legitimately need the affecting source XML."""
    return effect.is_structural_for_replay(
        applicability_mode=applicability_mode
    ) or bool(
        uk_nonstructural_replay_candidate_family(
            effect,
            applicability_mode=applicability_mode,
        )
    )


@dataclass
class UKEffectRecord:
    """A single structured effect entry from the effects feed."""

    effect_id: str
    effect_type: str
    applied: bool
    requires_applied: bool
    modified: str  # ISO date of last editorial modification

    # Affected (the statute being changed)
    affected_uri: str
    affected_class: str
    affected_year: str
    affected_number: str
    affected_provisions: str  # e.g. "s. 21", "Sch. 1"

    # Affecting (the act making the change)
    affecting_uri: str
    affecting_class: str
    affecting_year: str
    affecting_number: str
    affecting_provisions: str  # e.g. "Sch. 2 para. 2(2)"
    affecting_title: str

    in_force_dates: list[dict[str, Any]] = field(default_factory=list)
    metadata_only: bool = False  # True if this effect was only found in XML metadata, not the Atom feed.
    comments: str = ""
    affected_title: str = ""
    # Savings references carried by the effect feed ukm:Savings element.  A repeal
    # that names one or more savings provisions is legally qualified: replay must
    # not treat it as an unconditional structural deletion without resolving the
    # savings scope.
    savings_references: list[dict[str, str]] = field(default_factory=list)
    # The feed carries two different, source-owned extent witnesses.  Keep them
    # distinct: ``AffectedExtent`` describes the affected enactment's declared
    # extent, while ``AffectingEffectsExtent`` describes the extent on which the
    # affecting instrument's effect operates.  ``AffectingTerritorialApplication``
    # is a narrower application qualifier (for example ``E``) and must not be
    # collapsed into either extent.  Older callers may omit these fields; an
    # empty value is then an explicit source residual, never a guessed UK-wide
    # default.
    affected_extent: str = ""
    affecting_effects_extent: str = ""
    affecting_territorial_application: str = ""
    # A source-pinned historical claim may prove its instruction in one
    # provision and its complete structural payload in a cited Schedule.  The
    # normal source selector uses this explicit payload reference for lowering;
    # the original affecting_provisions citation remains the provenance
    # witness and is never silently replaced.
    source_payload_provision: str = ""
    # A source-pinned historical table claim may prove that a named source
    # column's unique anchor is physically carried by another live column.
    # The correspondence remains typed evidence; replay uses it only to find
    # the anchor row and preserves the source column as the mutation target.
    source_table_column_recovery_rule_id: str = ""
    source_table_column_recovery: tuple[UKSourceTableColumnRecovery, ...] = ()

    @property
    def has_savings_references(self) -> bool:
        return bool(self.savings_references)

    @property
    def has_extent_witness(self) -> bool:
        """Whether the effect feed carried an explicit effects-extent value."""
        return bool(str(self.affecting_effects_extent or "").strip())

    @property
    def affecting_act_id(self) -> str:
        """Canonical web path for the affecting act, e.g. 'ukpga/2023/28'.

        The effect's ``AffectingURI`` carries the authoritative document slug
        (``.../id/nia/2016/10``); prefer it when present, since the class-name
        map cannot enumerate every legislation type (e.g. ``NorthernIrelandAct``
        has no entry and would otherwise fall back to the invalid slug
        ``northernirelandact``). Fall back to the class map only when no URI is
        available.

        When neither source resolves a real slug — class is unmapped AND no
        usable URI — the helper raises ``UnmappedAffectingClass`` (AGENTS.md
        §1.10) so the missing mapping surfaces as a typed residual instead of
        the silent ``cls.lower()`` slug that 404s at archive fetch and reads as
        a generic missing-XML error. Callers that need a soft-fall-through
        (e.g. witness attribution for an effect already in flight) should check
        ``affecting_class_is_recognized`` first and route the unmapped case
        through the ``uk_affecting_act_class_unmapped_rejection`` finding.
        """
        uri_match = _UK_AFFECTING_URI_SLUG_RE.search(str(self.affecting_uri or ""))
        if uri_match:
            return f"{uri_match.group(1)}/{uri_match.group(2)}/{uri_match.group(3)}"
        slug = affecting_class_slug(
            self.affecting_class,
            year=self.affecting_year,
            number=self.affecting_number,
        )
        return f"{slug}/{self.affecting_year}/{self.affecting_number}"

    @property
    def affecting_class_is_recognized(self) -> bool:
        """True when the affecting-act slug is authoritative, not a guessed fallback.

        The slug is trustworthy when it comes from the AffectingURI or a known
        class-map entry. A non-empty class that is neither (and has no usable URI)
        makes the helper raise ``UnmappedAffectingClass`` — callers should surface
        that loudly via the ``uk_affecting_act_class_unmapped_rejection`` finding
        instead of treating a resulting archive miss as a generic "XML missing".

        Delegates to the shared ``is_affecting_class_recognized`` predicate so the
        recognition verdict and the slug-derivation verdict cannot drift apart
        (AGENTS.md §2.6 — the shared helper owns this classification).
        """
        return is_affecting_class_recognized(
            cls=self.affecting_class,
            uri=self.affecting_uri,
        )

    @property
    def affecting_is_devolved(self) -> bool:
        """True when the affecting act is from a devolved legislature/executive.

        Recognized from the affecting class name, or — when the class is missing
        but a URI/slug is available — from the document-type slug prefix. A
        devolved instrument lacks competence over the whole UK extent of a
        UK-wide enactment.
        """
        if str(self.affecting_class or "") in _UK_DEVOLVED_AFFECTING_CLASSES:
            return True
        slug = self.affecting_act_id.split("/", 1)[0] if self.affecting_act_id else ""
        return slug in _UK_DEVOLVED_AFFECTING_SLUG_PREFIXES

    @property
    def affected_has_uk_wide_extent_class(self) -> bool:
        """True when the affected act's class carries an at-least-E&W extent.

        Such an act cannot be wholly repealed by a single devolved legislature,
        whose competence is confined to its own territory.
        """
        return str(self.affected_class or "") in _UK_WIDE_AFFECTED_CLASSES

    @property
    def effective_date(self) -> str:
        """Return the best non-empty, non-prospective in-force date, or '' if none."""
        real: str = ""
        any_date: str = ""
        for d in self.in_force_dates:
            dt = d.get("date", "")
            if not dt:
                continue
            if not any_date:
                any_date = dt
            if d.get("prospective", "false").lower() != "true":
                real = dt
                break
        return real or any_date

    @property
    def is_prospective_only(self) -> bool:
        """True when every in-force date is prospective (none commenced).

        The effect carries date metadata but no real (non-prospective) in-force
        date, so it has not been brought into force. Applying it to the current
        consolidation may over-apply an uncommenced change (OPC Drafting Guidance
        Part 6.8). Effects with no date metadata at all are out of scope here —
        they are handled by other lanes, not treated as a prospective signal.
        """
        dates = self.in_force_dates or []
        if not dates:
            return False
        has_real = any(
            d.get("date") and str(d.get("prospective", "false")).lower() != "true" for d in dates
        )
        has_prospective = any(
            str(d.get("prospective", "false")).lower() == "true" for d in dates
        )
        return not has_real and has_prospective

    @property
    def is_structural(self) -> bool:
        return (self.applied or self.metadata_only) and (
            self.effect_type in STRUCTURAL_EFFECT_TYPES
            or self.effect_type == ""
            or _is_uk_renumber_effect_type(self.effect_type)
            or _is_uk_repealed_by_effect_type(self.effect_type)
        )

    def is_applicable_for_replay(
        self,
        *,
        applicability_mode: str = "effective_date_plus_feed_applied",
    ) -> bool:
        mode = str(applicability_mode or "effective_date_plus_feed_applied")
        if mode == "effective_date_only":
            return True
        if mode == "effective_date_plus_requires_applied":
            return bool(self.applied) or not bool(self.requires_applied) or bool(self.metadata_only)
        return bool(self.applied) or bool(self.metadata_only)

    def is_structural_for_replay(
        self,
        *,
        applicability_mode: str = "effective_date_plus_feed_applied",
    ) -> bool:
        if (
            self.effect_type not in STRUCTURAL_EFFECT_TYPES
            and self.effect_type != ""
            and not _is_uk_renumber_effect_type(self.effect_type)
            and not _is_uk_repealed_by_effect_type(self.effect_type)
        ):
            return False
        return self.is_applicable_for_replay(applicability_mode=applicability_mode)

    def to_dict(self) -> dict[str, Any]:
        return {
            "effect_id": self.effect_id,
            "effect_type": self.effect_type,
            "applied": self.applied,
            "requires_applied": self.requires_applied,
            "metadata_only": self.metadata_only,
            "replay_applicable": self.is_applicable_for_replay(),
            "structural": self.is_structural,
            "structural_for_replay": self.is_structural_for_replay(),
            "affected_provisions": self.affected_provisions,
            "affected_title": self.affected_title,
            "affecting_act_id": self.affecting_act_id,
            "affecting_provisions": self.affecting_provisions,
            "affecting_title": self.affecting_title,
            "modified": self.modified,
            "in_force_date": self.effective_date,
            "in_force_dates": self.in_force_dates,
            "affected_extent": self.affected_extent,
            "affecting_effects_extent": self.affecting_effects_extent,
            "affecting_territorial_application": self.affecting_territorial_application,
            "source_payload_provision": self.source_payload_provision,
            "source_table_column_recovery_rule_id": (
                self.source_table_column_recovery_rule_id
            ),
            "source_table_column_recovery": [
                item.to_dict() for item in self.source_table_column_recovery
            ],
        }


def parse_effects_from_feeds(
    feed_files: list[Path],
    *,
    parse_rejections_out: list[dict[str, Any]] | None = None,
) -> list[UKEffectRecord]:
    """Parse all effect feed pages into a list of UKEffectRecord."""
    feed_bytes_list: list[bytes] = []
    feed_locators: list[str] = []
    for feed_index, ff in enumerate(feed_files):
        if not ff.exists():
            if parse_rejections_out is not None:
                parse_rejections_out.append(
                    _uk_effect_feed_diagnostic(
                        rule_id="uk_effect_feed_file_missing_rejected",
                        phase="acquisition",
                        reason="UK local effect feed file was listed but missing on disk.",
                        blocking=True,
                        feed_index=feed_index,
                        feed_path=str(ff),
                    )
                )
            continue
        feed_bytes_list.append(ff.read_bytes())
        feed_locators.append(str(ff))
    return parse_effects_from_bytes(
        feed_bytes_list,
        parse_rejections_out=parse_rejections_out,
        feed_locators=feed_locators,
    )


def _effect_record_semantic_fingerprint(effect: UKEffectRecord) -> str:
    """Return an equality key for duplicate effect-id adjudication.

    The modified field is deliberately excluded: it is an editorial feed
    timestamp, not a legal-effect discriminator. Every source-bearing and
    temporal field that can change replay meaning remains in the key.
    """
    in_force = repr(
        tuple(
            tuple(sorted((str(key), str(value)) for key, value in item.items()))
            for item in effect.in_force_dates
        )
    )
    return "\x1f".join(
        (
            _effect_record_source_fingerprint(effect),
            str(effect.applied),
            in_force,
        )
    )


def _effect_record_source_fingerprint(effect: UKEffectRecord) -> str:
    """Fingerprint source/action identity while excluding feed lifecycle fields.

    ``Applied``, ``Modified``, and ``InForce`` are feed lifecycle metadata.  A
    later page may publish an applied status refresh for the same source effect;
    every source/action/target field remains part of this key so that a real
    semantic conflict cannot enter the refresh lane.
    """

    savings = repr(
        tuple(
            tuple(sorted((str(key), str(value)) for key, value in item.items()))
            for item in effect.savings_references
        )
    )
    table_recovery = repr(
        tuple(
            (item.source_column, item.live_column)
            for item in effect.source_table_column_recovery
        )
    )
    fields = (
        effect.effect_type,
        str(effect.requires_applied),
        effect.affected_uri,
        effect.affected_class,
        effect.affected_year,
        effect.affected_number,
        effect.affected_provisions,
        effect.affecting_uri,
        effect.affecting_class,
        effect.affecting_year,
        effect.affecting_number,
        effect.affecting_provisions,
        effect.affecting_title,
        str(effect.metadata_only),
        effect.comments,
        effect.affected_title,
        savings,
        effect.affected_extent,
        effect.affecting_effects_extent,
        effect.affecting_territorial_application,
        effect.source_payload_provision,
        effect.source_table_column_recovery_rule_id,
        table_recovery,
    )
    return "\x1f".join(fields)


def _is_applied_status_refresh(
    previous: UKEffectRecord,
    candidate: UKEffectRecord,
) -> bool:
    """Return whether *candidate* is a proved monotonic applied-status refresh.

    This is intentionally narrower than generic duplicate resolution.  The
    source/action/target identity must be byte-for-byte equal; the candidate
    must move ``Applied`` false→true, carry a non-regressing feed timestamp,
    and preserve every prior in-force date/prospectivity row while only
    advancing an ``applied`` marker or adding a concrete commencement date.
    """

    if previous.applied or not candidate.applied:
        return False
    if _effect_record_source_fingerprint(previous) != _effect_record_source_fingerprint(candidate):
        return False
    if not candidate.modified or (
        previous.modified and candidate.modified < previous.modified
    ):
        return False
    candidate_by_key: dict[tuple[str, str], list[bool]] = {}
    for item in candidate.in_force_dates:
        key = (str(item.get("date", "")), str(item.get("prospective", "")))
        candidate_by_key.setdefault(key, []).append(
            _effect_feed_bool(item.get("applied", False))
        )
    for item in previous.in_force_dates:
        key = (str(item.get("date", "")), str(item.get("prospective", "")))
        statuses = candidate_by_key.get(key)
        if not statuses:
            return False
        if _effect_feed_bool(item.get("applied", False)) and not any(statuses):
            return False
    return True


def _effect_feed_bool(value: object) -> bool:
    """Interpret feed boolean attributes without Python truthiness accidents."""

    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"


def _deduplicate_effect_records(
    records: list[UKEffectRecord],
    *,
    parse_rejections_out: list[dict[str, Any]] | None,
    statute_id: str,
) -> list[UKEffectRecord]:
    """Adjudicate duplicate non-empty effect ids before lowering.

    Semantically identical rows retain the first deterministic row and emit a
    nonblocking dedup receipt. Competing variants are all withheld and emit a
    blocking ambiguity receipt; unrelated effect ids remain usable so one bad
    source identity cannot erase the rest of the feed.
    """
    groups: dict[str, list[tuple[int, UKEffectRecord]]] = {}
    for row_index, record in enumerate(records):
        effect_id = str(record.effect_id or "").strip()
        if not effect_id:
            continue
        groups.setdefault(effect_id, []).append((row_index, record))

    withheld_indexes: set[int] = set()
    for effect_id, rows in groups.items():
        if len(rows) < 2:
            continue
        fingerprints = {
            _effect_record_semantic_fingerprint(record)
            for _, record in rows
        }
        duplicate_group = UKEffectDuplicateIdGroup(
            effect_id=effect_id,
            row_indexes=tuple(row_index for row_index, _ in rows),
            variant_count=len(fingerprints),
        )
        if duplicate_group.semantically_identical:
            withheld_indexes.update(row_index for row_index, _ in rows[1:])
            if parse_rejections_out is not None:
                parse_rejections_out.append(
                    _uk_effect_feed_diagnostic(
                        rule_id=UK_EFFECT_FEED_DUPLICATE_ID_DEDUP_RULE_ID,
                        phase="normalize",
                        reason=(
                            "Duplicate UK effect rows were semantically identical; "
                            "the first source row was retained and the duplicate "
                            "was withheld."
                        ),
                        blocking=False,
                        statute_id=statute_id,
                        effect_id=duplicate_group.effect_id,
                        row_indexes=duplicate_group.row_indexes,
                        variant_count=duplicate_group.variant_count,
                    )
                )
            continue
        if len(rows) == 2:
            first_index, first_record = rows[0]
            second_index, second_record = rows[1]
            refresh_pair: tuple[int, UKEffectRecord, int, UKEffectRecord] | None = None
            if _is_applied_status_refresh(first_record, second_record):
                refresh_pair = (first_index, first_record, second_index, second_record)
            elif _is_applied_status_refresh(second_record, first_record):
                refresh_pair = (second_index, second_record, first_index, first_record)
            if refresh_pair is not None:
                superseded_index, _, surviving_index, surviving_record = refresh_pair
                withheld_indexes.add(superseded_index)
                if parse_rejections_out is not None:
                    parse_rejections_out.append(
                        _uk_effect_feed_diagnostic(
                            rule_id=UK_EFFECT_FEED_DUPLICATE_ID_APPLIED_REFRESH_RULE_ID,
                            phase="normalize",
                            reason=(
                                "Duplicate UK effect rows carried the same "
                                "source/action/target identity; the later applied "
                                "status refresh was retained and the prior "
                                "unapplied row was withheld."
                            ),
                            blocking=False,
                            statute_id=statute_id,
                            effect_id=duplicate_group.effect_id,
                            row_indexes=duplicate_group.row_indexes,
                            variant_count=duplicate_group.variant_count,
                            superseded_row_index=superseded_index,
                            surviving_row_index=surviving_index,
                            surviving_applied=surviving_record.applied,
                        )
                    )
                continue
        withheld_indexes.update(row_index for row_index, _ in rows)
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id=UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID,
                    phase="normalize",
                    reason=(
                        "Duplicate UK effect ids carried competing semantic "
                        "variants; all variants were withheld pending explicit "
                        "source precedence."
                    ),
                    blocking=True,
                    statute_id=statute_id,
                    effect_id=duplicate_group.effect_id,
                    row_indexes=duplicate_group.row_indexes,
                    variant_count=duplicate_group.variant_count,
                )
            )

    return [
        record
        for row_index, record in enumerate(records)
        if row_index not in withheld_indexes
    ]


def _effect_feed_page_number(locator: str) -> int | None:
    """Return a feed locator's declared page number, defaulting to page one."""
    try:
        values = parse_qs(urlsplit(locator).query, keep_blank_values=True).get("page")
    except ValueError:
        return None
    if not values:
        return 1
    page = _feed_nonnegative_int(values[0]) if len(values) == 1 else None
    if not page:
        return None
    return page


def _effect_feed_declared_page_count(data: bytes) -> int | None:
    """Read a valid feed's page count without authorizing any effect."""
    try:
        root = parse_corpus_xml(data)
    except ET.ParseError:
        return None
    root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
    if root_name != "feed":
        return None
    return _feed_nonnegative_int(root.findtext(f".//{_LEG}totalPages"))


def _feed_nonnegative_int(text: str | None) -> int | None:
    value = (text or "").strip()
    if not value.isascii() or not value.isdecimal():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _effect_feed_query(
    locator: str, statute_id: str,
) -> tuple[tuple[str, str], ...] | None:
    """Normalize a publisher feed query apart from its page parameter."""
    try:
        url = urlsplit(locator)
    except ValueError:
        return None
    if (
        url.scheme not in {"http", "https"}
        or url.netloc != "www.legislation.gov.uk"
        or url.path != f"/changes/affected/{statute_id}/data.feed"
        or url.fragment
    ):
        return None
    return tuple(sorted(
        (key, value)
        for key, value in parse_qsl(url.query, keep_blank_values=True)
        if key != "page"
    ))


def _read_effect_feed_page(archive: "Farchive", page: UKEffectFeedPageRevision) -> bytes | None:
    if not any(span.digest == page.sha256 for span in archive.history(page.locator)):
        return None
    return archive.read(page.sha256)


def _check_effect_feed_capture(
    statute_id: str,
    capture: UKEffectFeedCapture,
    roots: dict[str, ET._Element],
    page_digests: dict[str, str],
    declared_page_count: int | None,
    invalid_locators: set[str],
) -> tuple[int | None, tuple[str, ...]]:
    if not capture.pages:
        return None, ("no exact effect feed page revisions were declared",)

    first = capture.pages[0].locator
    family = _effect_feed_query(first, statute_id)
    first_root = roots.get(first)
    declared_results = (
        _feed_nonnegative_int(first_root.findtext(f"{_OPENSEARCH}totalResults"))
        if first_root is not None else None
    )
    errors: list[str] = []
    if family is None:
        invalid_locators.add(first)
    if family is None or _effect_feed_page_number(first) != 1:
        errors.append(f"the first locator does not select page one of the affected feed ({first})")
    if declared_results is None:
        errors.append("page one did not declare a valid totalResults")
    last_page = max(1, declared_page_count or 0)
    seen_ids: set[str] = set()
    for revision in capture.pages:
        locator = revision.locator
        if _effect_feed_query(locator, statute_id) != family:
            invalid_locators.add(locator)
            errors.append(f"locator is outside the selected query family ({locator})")
        if page_digests.get(locator) != revision.sha256:
            errors.append(f"pinned page revision is missing or does not match the archive ({locator})")
        root = roots.get(locator)
        if root is None:
            continue
        if root.tag != f"{_ATOM}feed":
            errors.append(f"page payload is not an Atom feed ({locator})")
        page = _effect_feed_page_number(locator)
        if (
            page is None
            or page > last_page
            or _feed_nonnegative_int(root.findtext(f"{_LEG}page")) != page
        ):
            errors.append(f"page number does not match the declared sequence ({locator})")
        if _feed_nonnegative_int(root.findtext(f"{_OPENSEARCH}totalResults")) != declared_results:
            errors.append(f"totalResults does not match page one ({locator})")

        next_links = [
            link.get("href", "") for link in root.findall(f"{_ATOM}link")
            if link.get("rel") == "next"
        ]
        if page is not None and page < last_page:
            try:
                next_locator = (
                    urljoin(locator, next_links[0])
                    if len(next_links) == 1 else ""
                )
            except ValueError:
                next_locator = ""
            if (
                _effect_feed_query(next_locator, statute_id) != family
                or _effect_feed_page_number(next_locator) != page + 1
            ):
                errors.append(f"next link does not select the next page in the same query family ({locator})")
        elif next_links:
            errors.append(f"final page advertises a next link ({locator})")

        for entry in root.findall(f"{_ATOM}entry"):
            effects = entry.findall(f".//{_UKM}Effect")
            effect_id = effects[0].get("EffectId", "") if len(effects) == 1 else ""
            if not effect_id or effect_id != effect_id.strip():
                errors.append(f"entry must contain one effect with a valid ID ({locator})")
            elif effect_id in seen_ids:
                errors.append(f"duplicate effect ID {effect_id} ({locator})")
            else:
                seen_ids.add(effect_id)

    if declared_results is not None and len(seen_ids) != declared_results:
        errors.append(f"page one declares {declared_results} results but the capture has {len(seen_ids)} unique effect IDs")
    if declared_page_count == 0 and declared_results != 0:
        errors.append("a zero-page feed must declare zero results")
    return declared_results, tuple(errors)


def _certify_effect_feed_generation(
    statute_id: str,
    rows: list[tuple[str, bytes | None]],
    *,
    capture: UKEffectFeedCapture | None = None,
) -> UKEffectFeedGenerationCertificate:
    """Build a source-only certificate for one archived feed generation.

    The certificate deliberately does not emit or authorize effects.  It only
    records the page evidence that the archive supplied.  The caller decides
    whether an uncertified certificate is a blocking residual and withholds all
    rows before the effect parser can hand them to replay.
    """
    numbered_rows: list[tuple[str, int, bytes | None]] = []
    invalid_locators: set[str] = set()
    for locator, data in rows:
        page_number = _effect_feed_page_number(locator)
        if page_number is None:
            invalid_locators.add(locator)
            continue
        numbered_rows.append((locator, page_number, data))

    page_one_rows = [row for row in numbered_rows if row[1] == 1]
    page_one_locator = page_one_rows[0][0] if len(page_one_rows) == 1 else None
    page_one_data = page_one_rows[0][2] if len(page_one_rows) == 1 else None
    roots: dict[str, ET._Element] = {}
    page_one_root = None
    if page_one_data:
        page_one_root, _ = _parse_effects_feed_payload(page_one_data)
        if page_one_locator is not None and page_one_root is not None:
            roots[page_one_locator] = page_one_root
    page_one_payload_valid = page_one_root is not None

    page_count_path = f"{_LEG}totalPages" if capture is not None else f".//{_LEG}totalPages"
    declared_page_count = (
        _feed_nonnegative_int(page_one_root.findtext(page_count_path))
        if page_one_root is not None
        else None
    )

    page_counts: dict[int, int] = {}
    for _, page_number, _ in numbered_rows:
        page_counts[page_number] = page_counts.get(page_number, 0) + 1
    duplicate_pages = tuple(
        sorted(page_number for page_number, count in page_counts.items() if count > 1)
    )
    observed_pages = tuple(sorted(page_counts))

    required_pages: set[int] = set()
    if declared_page_count is not None:
        # A zero-page feed still needs its page-one empty-feed witness.
        required_pages = set(range(1, max(1, declared_page_count) + 1))
    missing_pages = tuple(
        sorted(page_number for page_number in required_pages if page_number not in page_counts)
    )
    missing_payload_pages = tuple(
        sorted(
            page_number
            for page_number in required_pages
            if any(
                row_page == page_number and not data
                for _, row_page, data in numbered_rows
            )
        )
    )

    invalid_payload_locators: list[str] = []
    invalid_payload_source_preview = ""
    conflicting_page_count_locators: list[str] = []
    if (
        page_one_locator is not None
        and page_one_data
        and not page_one_payload_valid
    ):
        invalid_payload_locators.append(page_one_locator)
        invalid_payload_source_preview = _effects_feed_source_preview(page_one_data)
    if page_one_locator is not None and not page_one_data:
        missing_payload_pages = tuple(sorted(set(missing_payload_pages) | {1}))
    if declared_page_count is not None:
        for locator, page_number, data in numbered_rows:
            if (page_number not in required_pages and capture is None) or not data:
                continue
            root = roots.get(locator)
            if root is None:
                root, _ = _parse_effects_feed_payload(data)
            if root is None:
                if locator not in invalid_payload_locators:
                    invalid_payload_locators.append(locator)
                if not invalid_payload_source_preview:
                    invalid_payload_source_preview = _effects_feed_source_preview(data)
                continue
            roots[locator] = root
            page_count = _feed_nonnegative_int(root.findtext(page_count_path))
            if page_count != declared_page_count and (capture is not None or page_count is not None):
                conflicting_page_count_locators.append(locator)

    declared_results, capture_errors = (
        _check_effect_feed_capture(
            statute_id,
            capture,
            roots,
            {locator: sha256(data).hexdigest() for locator, data in rows if data},
            declared_page_count,
            invalid_locators,
        )
        if capture is not None else (None, ())
    )
    return UKEffectFeedGenerationCertificate(
        statute_id=statute_id,
        page_one_locator=page_one_locator,
        declared_page_count=declared_page_count,
        observed_pages=observed_pages,
        missing_pages=missing_pages,
        duplicate_pages=duplicate_pages,
        invalid_locators=tuple(sorted(invalid_locators)),
        missing_payload_pages=missing_payload_pages,
        invalid_payload_locators=tuple(sorted(invalid_payload_locators)),
        conflicting_page_count_locators=tuple(sorted(conflicting_page_count_locators)),
        page_one_payload_valid=page_one_payload_valid,
        invalid_payload_source_preview=invalid_payload_source_preview,
        capture=capture,
        declared_result_count=declared_results,
        capture_errors=capture_errors,
    )


def _effect_feed_cutoff_page_set(
    generation: UKEffectFeedGenerationCertificate,
) -> UKEffectFeedCutoffPageSet:
    """Restate a generation certificate as cutoff page-set evidence.

    The certificate's capture is the ordinary loader's replay carrier.  A
    reader inspecting one archive cutoff gets the page-set facts and the pinned
    revisions instead, so the selection hands over no capture at any depth.
    """
    capture = generation.capture
    if capture is None:
        raise ValueError(
            "a cutoff page set requires a generation certificate over exact page revisions"
        )
    return UKEffectFeedCutoffPageSet(
        statute_id=generation.statute_id,
        page_one_locator=generation.page_one_locator,
        declared_page_count=generation.declared_page_count,
        declared_result_count=generation.declared_result_count,
        pages=capture.pages,
        page_one_payload_valid=generation.page_one_payload_valid,
        missing_pages=generation.missing_pages,
        duplicate_pages=generation.duplicate_pages,
        invalid_locators=generation.invalid_locators,
        missing_payload_pages=generation.missing_payload_pages,
        invalid_payload_locators=generation.invalid_payload_locators,
        conflicting_page_count_locators=generation.conflicting_page_count_locators,
        capture_errors=generation.capture_errors,
    )


def _filter_stale_effect_feed_rows(
    statute_id: str,
    rows: list[tuple[str, bytes | None]],
    *,
    parse_rejections_out: list[dict[str, Any]] | None,
) -> list[tuple[str, bytes | None]]:
    """Exclude numbered archive pages beyond the current page-one declaration.

    Farchive keeps locator history, so a feed refresh cannot delete a page URL
    whose newer response declares fewer pages. If exactly one page-one locator
    proves a nonnegative ``totalPages`` value, later numbered locators outside
    that generation are retained as evidence but withheld from parsing with a
    nonblocking receipt. Ambiguous or malformed declarations leave all rows
    untouched here; the generation certificate immediately after this filter
    owns whether the set can cross the parse/replay boundary.
    """
    page_one_rows = [
        (locator, data)
        for locator, data in rows
        if _effect_feed_page_number(locator) == 1
    ]
    if len(page_one_rows) != 1:
        return rows
    _, page_one_data = page_one_rows[0]
    if not page_one_data:
        return rows
    declared_page_count = _effect_feed_declared_page_count(page_one_data)
    if declared_page_count is None:
        return rows

    selected: list[tuple[str, bytes | None]] = []
    for locator, data in rows:
        page_number = _effect_feed_page_number(locator)
        # ``totalPages=0`` is the source-proved empty-feed shape; retain the
        # page-one witness so the parser can emit its empty-feed observation.
        if (
            page_number is None
            or page_number == 1
            or page_number <= declared_page_count
        ):
            selected.append((locator, data))
            continue
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id="uk_effect_feed_stale_page_ignored_recorded",
                    phase="acquisition",
                    reason=(
                        "UK effect feed locator was outside the current page-one "
                        "totalPages declaration and was withheld from parsing."
                    ),
                    blocking=False,
                    statute_id=statute_id,
                    feed_locator=locator,
                    feed_page=page_number,
                    declared_total_pages=declared_page_count,
                )
            )
    return selected


def _parse_uk_effect_savings_references(
    effect: ET._Element,
    ns: dict[str, str],
) -> list[dict[str, str]]:
    """Extract ukm:Savings/ukm:Section references from a feed Effect element.

    A repeal or revocation that carries explicit savings references is legally
    qualified.  LawVM does not silently apply it as an unconditional textual
    deletion; the references are preserved on the effect record so lowering can
    own the qualified semantics.
    """
    refs: list[dict[str, str]] = []
    for section in effect.findall(".//ukm:Savings/ukm:Section", ns):
        ref = section.get("Ref", "")
        uri = section.get("URI", "")
        text = (section.text or "").strip()
        if ref or uri or text:
            refs.append(
                {
                    "ref": ref,
                    "uri": uri,
                    "text": text,
                }
            )
    return refs


def parse_effects_from_bytes(
    feed_bytes_list: list[bytes],
    *,
    parse_rejections_out: list[dict[str, Any]] | None = None,
    feed_locators: list[str] | None = None,
    statute_id: str = "",
    deduplicate: bool = True,
) -> list[UKEffectRecord]:
    """Parse effect feed pages into records, optionally retaining duplicate rows.

    The normal parser path keeps its historical duplicate adjudication.  The
    immutable effect-account builder may request the lossless pre-dedup row
    stream so a separately validated, source-backed supersession witness can
    select one exact survivor; absent that witness the account still withholds
    competing identities.
    """
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "ukm": "http://www.legislation.gov.uk/namespaces/metadata",
        "openSearch": "http://a9.com/-/spec/opensearch/1.1/",
    }
    records = []
    for feed_index, raw in enumerate(feed_bytes_list):
        try:
            root = parse_corpus_xml(raw)
        except ET.ParseError as exc:
            if parse_rejections_out is not None:
                rejection = _uk_effect_feed_diagnostic(
                    rule_id="uk_effect_feed_xml_parse_rejected",
                    phase="parse",
                    reason="UK effect feed page is not well-formed XML.",
                    blocking=True,
                    feed_index=feed_index,
                    parse_error=str(exc),
                )
                if feed_locators is not None and feed_index < len(feed_locators):
                    rejection["feed_locator"] = feed_locators[feed_index]
                parse_rejections_out.append(rejection)
            continue
        root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
        if root_name != "feed":
            if parse_rejections_out is not None:
                rejection = _uk_effect_feed_diagnostic(
                    rule_id="uk_effect_feed_unexpected_root_rejected",
                    phase="parse",
                    reason="UK effect feed payload was well-formed XML but its root was not Atom feed.",
                    blocking=True,
                    feed_index=feed_index,
                    root_name=root_name,
                    source_preview=_effects_feed_source_preview(raw),
                )
                if feed_locators is not None and feed_index < len(feed_locators):
                    rejection["feed_locator"] = feed_locators[feed_index]
                parse_rejections_out.append(rejection)
            continue
        entries = root.findall("atom:entry", ns)
        if not entries and parse_rejections_out is not None:
            observation = _uk_effect_feed_diagnostic(
                rule_id="uk_effect_feed_empty_recorded",
                phase="parse",
                reason="UK effect feed page contained no Atom entries.",
                blocking=False,
                feed_index=feed_index,
                total_results=root.findtext(
                    "openSearch:totalResults",
                    default="",
                    namespaces=ns,
                ),
            )
            if feed_locators is not None and feed_index < len(feed_locators):
                observation["feed_locator"] = feed_locators[feed_index]
            parse_rejections_out.append(observation)
        for entry_index, entry in enumerate(entries):
            effect = entry.find(".//ukm:Effect", ns)
            if effect is None:
                if parse_rejections_out is not None:
                    rejection = _uk_effect_feed_diagnostic(
                        rule_id="uk_effect_feed_entry_missing_effect_rejected",
                        phase="parse",
                        reason="UK effect feed entry did not contain a ukm:Effect payload.",
                        blocking=True,
                        feed_index=feed_index,
                        entry_index=entry_index,
                        entry_id=entry.findtext("atom:id", default="", namespaces=ns),
                        entry_title=entry.findtext("atom:title", default="", namespaces=ns),
                    )
                    if feed_locators is not None and feed_index < len(feed_locators):
                        rejection["feed_locator"] = feed_locators[feed_index]
                    parse_rejections_out.append(rejection)
                continue
            in_force_dates = []
            for inf in effect.findall(".//ukm:InForceDates/ukm:InForce", ns):
                in_force_dates.append(
                    {
                        "date": inf.get("Date", ""),
                        "applied": inf.get("Applied", ""),
                        "prospective": inf.get("Prospective", "false"),
                    }
                )
            savings_references = _parse_uk_effect_savings_references(effect, ns)
            comments = effect.get("Comments", "")
            records.append(
                UKEffectRecord(
                    effect_id=effect.get("EffectId", ""),
                    effect_type=_apply_uk_effect_type_date_qualifier(
                        effect.get("Type", ""), in_force_dates
                    ),
                    applied=(effect.get("Applied", "false").lower() == "true"),
                    requires_applied=(effect.get("RequiresApplied", "false").lower() == "true"),
                    modified=effect.get("Modified", "")[:10],
                    affected_uri=effect.get("AffectedURI", ""),
                    affected_class=effect.get("AffectedClass", ""),
                    affected_year=effect.get("AffectedYear", ""),
                    affected_number=effect.get("AffectedNumber", ""),
                    affected_provisions=effect.get("AffectedProvisions", ""),
                    affecting_uri=effect.get("AffectingURI", ""),
                    affecting_class=effect.get("AffectingClass", ""),
                    affecting_year=effect.get("AffectingYear", ""),
                    affecting_number=effect.get("AffectingNumber", ""),
                    affecting_provisions=effect.get("AffectingProvisions", ""),
                    affecting_title=effect.findtext("ukm:AffectingTitle", default="", namespaces=ns),
                    in_force_dates=in_force_dates,
                    affected_title=effect.findtext("ukm:AffectedTitle", default="", namespaces=ns),
                    savings_references=savings_references,
                    comments=comments,
                    affected_extent=effect.get("AffectedExtent", ""),
                    affecting_effects_extent=effect.get("AffectingEffectsExtent", ""),
                    affecting_territorial_application=effect.get(
                        "AffectingTerritorialApplication", ""
                    ),
                )
            )
    if not deduplicate:
        return records
    return _deduplicate_effect_records(
        records,
        parse_rejections_out=parse_rejections_out,
        statute_id=statute_id,
    )


def select_effect_feed_for_cutoff(
    statute_id: str,
    archive: Farchive,
    *,
    cutoff: datetime,
) -> UKEffectFeedCutoffDiagnostic:
    """Select and certify the archived effect-feed page set at one UTC instant.

    The result is a diagnostic about the archive.  Its pages are chosen by
    observation time and its certificate is page-set evidence over exactly
    those pages, which is not a publisher generation, so
    ``load_effects_for_statute_from_archive`` refuses the diagnostic and no
    ordinary dated effect record is derived from this selection.  The capture
    the pages are certified through stays inside this function; neither the
    diagnostic nor its certificate holds one.
    """
    if type(cutoff) is not datetime or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise TypeError("effect feed cutoff must be an aware datetime")
    cutoff = cutoff.astimezone(UTC)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    # Span endpoints are integer Unix milliseconds. Floor, including before the epoch.
    cutoff_ms = (cutoff - epoch) // timedelta(milliseconds=1)
    pattern = f"%/changes/affected/{statute_id}/%"
    active_spans = archive._conn.execute(
        "SELECT locator, digest, observed_from, observed_until FROM locator_span "
        "WHERE locator LIKE ? AND observed_from <= ? "
        "AND (observed_until IS NULL OR ? < observed_until) ORDER BY locator",
        (pattern, cutoff_ms, cutoff_ms),
    ).fetchall()
    payloads: dict[str, bytes] = {}
    observations: list[UKEffectFeedPageObservation] = []
    for locator, spans in groupby(active_spans, key=lambda row: row[0]):
        if _effect_feed_page_number(locator) is None:
            raise UKEffectFeedCutoffDiagnosticError(
                f"invalid effect feed page locator at cutoff: {locator}"
            )
        _, digest, observed_from, observed_until = next(spans)
        if next(spans, None) is not None:
            raise UKEffectFeedCutoffDiagnosticError(
                f"ambiguous overlapping effect feed observations at cutoff: {locator}"
            )
        payload = archive.read(digest)
        if type(payload) is not bytes:
            raise UKEffectFeedCutoffDiagnosticError(
                f"effect feed page payload is missing or not bytes at cutoff: {locator}"
            )
        if sha256(payload).hexdigest() != digest:
            raise UKEffectFeedCutoffDiagnosticError(
                f"effect feed page payload digest conflicts at cutoff: {locator}"
            )
        payloads[locator] = payload
        observations.append(
            UKEffectFeedPageObservation(
                locator=locator,
                sha256=digest,
                observed_from=epoch + timedelta(milliseconds=observed_from),
                observed_until=(
                    epoch + timedelta(milliseconds=observed_until)
                    if observed_until is not None else None
                ),
            )
        )
    observations.sort(key=lambda item: (_effect_feed_page_number(item.locator) or 0, item.locator))
    capture = UKEffectFeedCapture(tuple(
        UKEffectFeedPageRevision(item.locator, item.sha256) for item in observations
    ))
    feed_rows: list[tuple[str, bytes | None]] = [
        (page.locator, payloads[page.locator]) for page in capture.pages
    ]
    certificate = _certify_effect_feed_generation(statute_id, feed_rows, capture=capture)
    page_set = _effect_feed_cutoff_page_set(certificate)
    if not page_set.complete:
        raise UKEffectFeedCutoffDiagnosticError(
            "effect feed pages at the requested cutoff are incomplete or conflicting",
            certificate=page_set,
        )
    return UKEffectFeedCutoffDiagnostic(
        statute_id=statute_id,
        cutoff=cutoff,
        observations=tuple(observations),
        certificate=page_set,
    )


def load_effects_for_statute_from_archive(
    statute_id: str,
    archive: Any,
    *,
    capture: UKEffectFeedCapture | None = None,
    parse_rejections_out: list[dict[str, Any]] | None = None,
    account_out: list["UKEffectFeedAccountHead"] | None = None,
) -> list[UKEffectRecord]:
    """Load effects for a statute from a Farchive.

    A declared capture reads only its pinned locator revisions. An incomplete
    capture withholds all effects even when other archive revisions exist.  The
    capture must be an exact :class:`UKEffectFeedCapture`: a cutoff diagnostic
    (:func:`select_effect_feed_for_cutoff`) is refused here, because its page
    set is selected by observation time rather than proven to be one publisher
    generation, and handing it to the ordinary parser would publish dated effect
    records from it.

    When ``account_out`` is supplied, append the immutable source-feed account
    for the same filtered page generation.  This is an additive evidence sink:
    it does not alter the returned records or grant replay authority.  The
    account is emitted even when generation validation blocks replay, so a
    partial/ambiguous source remains visible instead of collapsing into an
    ordinary empty effect list.
    """
    if capture is not None and type(capture) is not UKEffectFeedCapture:
        raise UKEffectFeedCaptureRequiredError(
            "ordinary effect loading takes an exact UKEffectFeedCapture, not "
            f"{type(capture).__name__}: an archive-cutoff diagnostic selects pages by "
            "observation time and is not dated replay input"
        )
    if capture is None:
        pattern = f"%/changes/affected/{statute_id}/%"
        rows = archive._conn.execute(
            "SELECT DISTINCT locator FROM locator_span WHERE locator LIKE ? ORDER BY locator",
            (pattern,),
        ).fetchall()
        if not rows and parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id="uk_effect_feed_pages_absent_recorded",
                    phase="acquisition",
                    reason="No UK effect feed page locators were present in the archive for this statute.",
                    blocking=False,
                    statute_id=statute_id,
                    feed_pattern=pattern,
                )
            )
        feed_rows = _filter_stale_effect_feed_rows(
            statute_id,
            [(url, archive.get(url)) for (url,) in rows],
            parse_rejections_out=parse_rejections_out,
        )
    else:
        feed_rows = [(page.locator, _read_effect_feed_page(archive, page)) for page in capture.pages]
        feed_rows.sort(key=lambda row: _effect_feed_page_number(row[0]) or 0)

    generation = _certify_effect_feed_generation(statute_id, feed_rows, capture=capture)

    def _emit_account() -> None:
        if account_out is None:
            return
        # Local import keeps the source parser and account adapter acyclic: the
        # account module reuses the typed effect-feed parser owned here.
        from lawvm.uk_legislation.effect_feed_account import build_effect_feed_account

        account_out.append(build_effect_feed_account(statute_id, feed_rows, capture=capture))

    if capture is not None and not generation.complete:
        if parse_rejections_out is not None:
            rule_id = UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID
            reason = "The selected UK effect feed capture is incomplete or inconsistent."
            if generation.duplicate_pages or generation.invalid_locators or (
                generation.page_one_locator is None and generation.observed_pages
            ):
                rule_id = UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID
                reason = "The selected UK effect feed capture has duplicate or invalid page locators, or no page-one locator."
                if generation.capture_errors:
                    reason += f" {generation.capture_errors[0]}"
            elif generation.page_one_payload_valid and generation.declared_page_count is None:
                rule_id = UK_EFFECT_FEED_GENERATION_PAGE_COUNT_MISSING_RULE_ID
                reason = "The selected UK effect feed page one did not declare a valid totalPages."
            elif generation.missing_pages:
                missing = ", ".join(str(page) for page in generation.missing_pages)
                reason = f"The selected UK effect feed capture is missing pages {missing}."
            elif generation.conflicting_page_count_locators:
                reason = "The selected UK effect feed capture has pages whose totalPages does not match page one."
            elif generation.capture_errors:
                reason = generation.capture_errors[0]
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id=rule_id,
                    phase="acquisition",
                    reason=reason,
                    blocking=True,
                    statute_id=statute_id,
                    page_one_locator=capture.pages[0].locator if capture.pages else None,
                    declared_total_pages=generation.declared_page_count,
                    declared_total_results=generation.declared_result_count,
                    observed_pages=generation.observed_pages,
                    missing_pages=generation.missing_pages,
                    duplicate_pages=generation.duplicate_pages,
                    invalid_locators=generation.invalid_locators,
                    missing_payload_pages=generation.missing_payload_pages,
                    invalid_payload_locators=generation.invalid_payload_locators,
                    conflicting_page_count_locators=generation.conflicting_page_count_locators,
                    capture_errors=generation.capture_errors,
                    page_revisions=capture.page_revisions(),
                    source_preview=generation.invalid_payload_source_preview,
                )
            )
        _emit_account()
        return []

    feed_bytes_list: list[bytes] = []
    feed_locators: list[str] = []
    for url, data in feed_rows:
        if data:
            feed_bytes_list.append(data)
            feed_locators.append(url)
            continue
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id="uk_effect_feed_locator_payload_missing_rejected",
                    phase="acquisition",
                    reason="UK effect feed locator was indexed but payload bytes were missing from the archive.",
                    blocking=True,
                    statute_id=statute_id,
                    feed_locator=url,
                )
            )

    generation_blocking = False
    page_one_data = next(
        (
            data
            for locator, data in feed_rows
            if locator == generation.page_one_locator
        ),
        None,
    )
    if generation.page_one_locator is None and (
        generation.observed_pages or generation.invalid_locators
    ):
        generation_blocking = True
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id=UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID,
                    phase="acquisition",
                    reason=(
                        "UK effect feed locators did not provide exactly one "
                        "page-one witness for a generation."
                    ),
                    blocking=True,
                    statute_id=statute_id,
                    observed_pages=generation.observed_pages,
                    duplicate_pages=generation.duplicate_pages,
                    invalid_locators=generation.invalid_locators,
                )
            )
    elif generation.page_one_payload_valid and generation.declared_page_count is None:
        generation_blocking = True
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id=UK_EFFECT_FEED_GENERATION_PAGE_COUNT_MISSING_RULE_ID,
                    phase="acquisition",
                    reason=(
                        "UK effect feed page one did not prove a nonnegative "
                        "totalPages declaration; page generation is not replayable."
                    ),
                    blocking=True,
                    statute_id=statute_id,
                    feed_locator=generation.page_one_locator,
                    observed_pages=generation.observed_pages,
                    source_preview=(
                        _effects_feed_source_preview(page_one_data)
                        if page_one_data
                        else ""
                    ),
                )
            )
    elif (
        not (
            generation.page_one_locator is not None
            and not generation.page_one_payload_valid
            and len(feed_rows) == 1
        )
        and (
        generation.duplicate_pages
        or generation.invalid_locators
        or generation.missing_pages
        or generation.missing_payload_pages
        or generation.invalid_payload_locators
        or generation.conflicting_page_count_locators
        )
    ):
        generation_blocking = True
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                _uk_effect_feed_diagnostic(
                    rule_id=(
                        UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID
                        if generation.duplicate_pages or generation.invalid_locators
                        else UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID
                    ),
                    phase="acquisition",
                    reason=(
                        "UK effect feed pages did not form one complete, "
                        "internally consistent generation."
                    ),
                    blocking=True,
                    statute_id=statute_id,
                    page_one_locator=generation.page_one_locator,
                    declared_total_pages=generation.declared_page_count,
                    observed_pages=generation.observed_pages,
                    missing_pages=generation.missing_pages,
                    duplicate_pages=generation.duplicate_pages,
                    invalid_locators=generation.invalid_locators,
                    missing_payload_pages=generation.missing_payload_pages,
                    invalid_payload_locators=generation.invalid_payload_locators,
                    conflicting_page_count_locators=(
                        generation.conflicting_page_count_locators
                    ),
                    source_preview=generation.invalid_payload_source_preview,
                )
            )

    # A generation residual is a pre-parse boundary: even valid rows from a
    # partial page set must not leak into replay.  Malformed page one remains on
    # the parser path so its established XML/root diagnostic is preserved.
    if generation_blocking:
        _emit_account()
        return []

    _emit_account()
    return parse_effects_from_bytes(
        feed_bytes_list,
        parse_rejections_out=parse_rejections_out,
        feed_locators=feed_locators,
        statute_id=statute_id,
    )


def get_affecting_act_xml_from_archive(
    act_id: str,
    archive: Any,
) -> bytes | None:
    """Fetch affecting act XML bytes from archive."""
    url = f"{_LEG_BASE}/{act_id}/data.xml"
    return archive.get(url)


def get_affecting_act_enacted_xml_from_archive(
    act_id: str,
    archive: Any,
) -> bytes | None:
    """Fetch enacted affecting act XML bytes from archive."""
    url = f"{_LEG_BASE}/{act_id}/enacted/data.xml"
    archive_get = getattr(archive, "get", None)
    if not callable(archive_get):
        return None
    return archive_get(url)


def parse_effects_from_metadata(
    xml_path: Path,
    *,
    parse_rejections_out: list[dict[str, Any]] | None = None,
    statute_id: str = "",
) -> list[UKEffectRecord]:
    """Parse effects from the <ukm:UnappliedEffects> section of legislation XML."""
    records = []
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError as exc:
        if parse_rejections_out is not None:
            rejection = _uk_effect_feed_diagnostic(
                rule_id="uk_metadata_xml_parse_failed_rejected",
                phase="parse",
                reason="UK legislation metadata XML was not well-formed; metadata-only effects were not parsed.",
                blocking=True,
                metadata_path=str(xml_path),
                exception_type=type(exc).__name__,
                parse_error=str(exc),
            )
            if statute_id:
                rejection["statute_id"] = statute_id
            parse_rejections_out.append(rejection)
        return []

    for effect in root.findall(".//{*}UnappliedEffect"):
        in_force_dates = []
        for inf in effect.findall(".//{*}InForce"):
            in_force_dates.append(
                {
                    "date": inf.get("Date", ""),
                    "applied": inf.get("Applied", "false").lower() == "true",
                    "prospective": inf.get("Prospective", "false").lower() == "true",
                }
            )

        prov_parts = []
        for prov in effect.findall(".//{*}AffectedProvisions/{*}Section"):
            prov_parts.append(prov.get("Ref", ""))
        prov_str = ", ".join(prov_parts)

        records.append(
            UKEffectRecord(
                effect_id=effect.get("EffectId", ""),
                effect_type=effect.get("Type", ""),
                applied=(effect.get("Applied", "false").lower() == "true"),
                requires_applied=(effect.get("RequiresApplied", "false").lower() == "true"),
                modified=effect.get("Modified", "")[:10],
                affected_uri=effect.get("AffectedURI", ""),
                affected_class=effect.get("AffectedClass", ""),
                affected_year=effect.get("AffectedYear", ""),
                affected_number=effect.get("AffectedNumber", ""),
                affected_provisions=prov_str,
                affecting_uri=effect.get("AffectingURI", ""),
                affecting_class=effect.get("AffectingClass", ""),
                affecting_year=effect.get("AffectingYear", ""),
                affecting_number=effect.get("AffectingNumber", ""),
                affecting_provisions="",
                affecting_title=effect.findtext("{*}AffectingTitle") or "",
                in_force_dates=in_force_dates,
                metadata_only=True,
                comments=effect.get("Comments", ""),
                affected_title=effect.findtext("{*}AffectedTitle") or "",
                affected_extent=effect.get("AffectedExtent", ""),
                affecting_effects_extent=effect.get("AffectingEffectsExtent", ""),
                affecting_territorial_application=effect.get(
                    "AffectingTerritorialApplication", ""
                ),
            )
        )
    return records


def fetch_effects_for_statute(statute_id: str, dest_dir: Path) -> int:
    """Fetch all pages of an effects feed for a given statute."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    pages_dir = dest_dir / "pages"
    pages_dir.mkdir(exist_ok=True)

    base_url = f"{_LEG_BASE}/changes/affected/{statute_id}/data.feed?results-count=50&sort=modified"
    p1_file = dest_dir / "data.feed"

    print(f"Fetching page 1: {base_url}")
    p1_data = _download_bytes(base_url)
    p1_root = _validated_effects_feed_page(
        statute_id=statute_id,
        page=1,
        url=base_url,
        data=p1_data,
    )

    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "leg": "http://www.legislation.gov.uk/namespaces/legislation",
    }
    try:
        total_pages_el = p1_root.find(".//leg:totalPages", ns)
        if total_pages_el is None or not total_pages_el.text:
            raise UKEffectsFeedAcquisitionError(
                UKEffectsFeedAcquisitionFailure(
                    statute_id=statute_id,
                    page=1,
                    url=base_url,
                    rule_id="uk_legacy_effects_feed_page_count_rejected",
                    reason_code="missing_effects_page_count",
                    source_preview=_effects_feed_source_preview(p1_data),
                )
            )
        total_pages = int(total_pages_el.text)
    except (ValueError, TypeError) as exc:
        raise UKEffectsFeedAcquisitionError(
            UKEffectsFeedAcquisitionFailure(
                statute_id=statute_id,
                page=1,
                url=base_url,
                rule_id="uk_legacy_effects_feed_page_count_rejected",
                reason_code="invalid_effects_page_count",
                source_preview=_effects_feed_source_preview(p1_data),
            )
        ) from exc

    if total_pages < 0:
        raise UKEffectsFeedAcquisitionError(
            UKEffectsFeedAcquisitionFailure(
                statute_id=statute_id,
                page=1,
                url=base_url,
                rule_id="uk_legacy_effects_feed_page_count_rejected",
                reason_code="invalid_effects_page_count",
                source_preview=_effects_feed_source_preview(p1_data),
            )
        )

    if total_pages == 0:
        # ``totalPages=0`` is a source-proved empty-feed generation, not a
        # malformed one-page feed.  Keep the same contradiction checks as the
        # archive-backed pager: an entry or a nonzero OpenSearch result count
        # means the publisher's completeness witness cannot be trusted.
        entry_count = sum(
            1
            for element in p1_root.iter()
            if isinstance(element.tag, str)
            and element.tag.rsplit("}", 1)[-1].casefold() == "entry"
        )
        if entry_count:
            raise UKEffectsFeedAcquisitionError(
                UKEffectsFeedAcquisitionFailure(
                    statute_id=statute_id,
                    page=1,
                    url=base_url,
                    rule_id="uk_legacy_effects_feed_page_count_rejected",
                    reason_code="zero_page_count_with_entries",
                    source_preview=_effects_feed_source_preview(p1_data),
                )
            )
        total_results_el = p1_root.find(
            ".//{http://a9.com/-/spec/opensearch/1.1/}totalResults"
        )
        if total_results_el is not None and total_results_el.text:
            try:
                total_results = int(total_results_el.text.strip())
            except (TypeError, ValueError) as exc:
                raise UKEffectsFeedAcquisitionError(
                    UKEffectsFeedAcquisitionFailure(
                        statute_id=statute_id,
                        page=1,
                        url=base_url,
                        rule_id="uk_legacy_effects_feed_page_count_rejected",
                        reason_code="zero_page_count_invalid_results",
                        source_preview=_effects_feed_source_preview(p1_data),
                    )
                ) from exc
            if total_results != 0:
                raise UKEffectsFeedAcquisitionError(
                    UKEffectsFeedAcquisitionFailure(
                        statute_id=statute_id,
                        page=1,
                        url=base_url,
                        rule_id="uk_legacy_effects_feed_page_count_rejected",
                        reason_code="zero_page_count_with_results",
                        source_preview=_effects_feed_source_preview(p1_data),
                    )
                )
        p1_file.write_bytes(p1_data)
        _remove_stale_effect_feed_pages(pages_dir, last_page=0)
        return 0

    # Stage a non-empty generation until every declared page has passed the
    # feed-root gate. Writing page one before a later page is validated can
    # expose a partial refresh (or overwrite a prior generation) to the
    # loader. The final writes below are deliberately the first publication
    # point for a multi-page generation.
    pending_pages: list[tuple[Path, bytes]] = [(p1_file, p1_data)]
    if total_pages <= 1:
        p1_file.write_bytes(p1_data)
        _remove_stale_effect_feed_pages(pages_dir, last_page=1)
        return 1

    print(f"Found {total_pages} pages in total.")
    for p in range(2, total_pages + 1):
        url = f"{base_url}&page={p}"
        dest = pages_dir / f"page-{p}.feed"
        print(f"Fetching page {p}/{total_pages}: {url}")
        page_data = _download_bytes(url)
        _validated_effects_feed_page(
            statute_id=statute_id,
            page=p,
            url=url,
            data=page_data,
        )
        pending_pages.append((dest, page_data))

    # Only clean old numbered pages after every newly declared page has passed
    # the admission gate. A failed refresh therefore cannot destroy the prior
    # numbered-page cache, while a successful refresh cannot leave a superseded
    # page to be silently loaded alongside the new generation.
    for path, data in pending_pages:
        path.write_bytes(data)
    _remove_stale_effect_feed_pages(pages_dir, last_page=total_pages)
    return total_pages


def _remove_stale_effect_feed_pages(pages_dir: Path, *, last_page: int) -> None:
    """Remove numbered page artifacts beyond a completed feed refresh.

    The legacy loader consumes every ``*.feed`` file under ``pages``. Without
    this bounded cleanup, a refresh whose ``totalPages`` shrinks leaves old
    pages in the directory and silently reintroduces obsolete effect records.
    Unrecognised filenames are left untouched so this helper cannot broaden
    its deletion scope beyond artifacts emitted by the pager itself.
    """
    for candidate in pages_dir.glob("page-*.feed"):
        page_text = candidate.name.removeprefix("page-").removesuffix(".feed")
        if not page_text.isdecimal() or int(page_text) <= last_page:
            continue
        if candidate.is_file():
            candidate.unlink()


def _effect_feed_path_sort_key(path: Path) -> tuple[int, int, str]:
    """Order the page-one feed, numbered pages, then auxiliary feed files."""
    if path.name == "data.feed":
        return (0, 0, path.name)
    page_text = path.name.removeprefix("page-").removesuffix(".feed")
    if page_text.isdecimal():
        return (1, int(page_text), path.name)
    return (2, 0, path.name)


def fetch_metadata_for_statute(statute_id: str, dest_file: Path) -> None:
    """Fetch the current XML for a statute to acquire UnappliedEffects metadata."""
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    url = f"{_LEG_BASE}/{statute_id}/data.xml"
    print(f"Fetching metadata XML: {url}")
    _download_file(url, dest_file)


def load_effects_for_statute(
    statute_id: str,
    base_dir: Path,
    *,
    parse_rejections_out: list[dict[str, Any]] | None = None,
) -> list[UKEffectRecord]:
    """Load effects from both Atom feed and XML metadata, then merge them."""
    stat_dir = base_dir / statute_id
    pages_dir = stat_dir / "pages"

    feed_files: list[Path] = []
    if (stat_dir / "data.feed").exists():
        feed_files.append(stat_dir / "data.feed")
    feed_files.extend(sorted(pages_dir.glob("*.feed"), key=_effect_feed_path_sort_key))

    atom_effects = parse_effects_from_feeds(
        feed_files,
        parse_rejections_out=parse_rejections_out,
    )

    meta_file = stat_dir / "metadata.xml"
    if not meta_file.exists():
        alt_meta = stat_dir / "current" / "data.xml"
        if alt_meta.exists():
            meta_file = alt_meta

    meta_effects = []
    if meta_file.exists():
        meta_effects = parse_effects_from_metadata(
            meta_file,
            parse_rejections_out=parse_rejections_out,
            statute_id=statute_id,
        )

    seen_ids = {e.effect_id for e in atom_effects if e.effect_id}
    merged = list(atom_effects)

    backfilled = 0
    for me in meta_effects:
        if me.effect_id not in seen_ids:
            merged.append(me)
            backfilled += 1

    if backfilled > 0:
        print(f"Backfilled {backfilled} effects from XML metadata for {statute_id}.")

    return merged


def _download_bytes(url: str) -> bytes:
    """Download response bytes with the shared User-Agent header."""
    req = Request(url)
    req.add_header("User-Agent", _USER_AGENT)
    try:
        with urlopen(req, timeout=60) as response:
            return response.read()
    except HTTPError as e:
        print(f"HTTP Error {e.code}: {url}")
        raise
    except URLError as e:
        print(f"URL Error: {e.reason}")
        raise


def _download_file(url: str, dest: Path) -> None:
    """Download an XML file only after it passes the shared source gate.

    This private seam is used by the legacy metadata fetcher and by the
    standalone replay utility.  Validate before touching ``dest`` so a 200
    HTML error page or truncated response cannot become persisted source state.
    """
    data = _download_bytes(url)
    state = classify_uk_statute_xml_acquisition(data)
    if not state.available:
        raise UKXmlAcquisitionError(url=url, state=state)
    dest.write_bytes(data)


def load_effects_for_statute_from_raw(raw_dir: Path) -> list[UKEffectRecord]:
    """Load all effects for a statute from its effects data directory."""
    feed_files = [raw_dir / "data.feed"]
    pages_dir = raw_dir / "pages"
    if pages_dir.exists():
        feed_files += sorted(pages_dir.glob("*.feed"))
    return parse_effects_from_feeds([f for f in feed_files if f.exists()])


def build_acquisition_manifest(
    effects: list[UKEffectRecord],
    repo_root: Path,
) -> dict[str, Any]:
    """Build a JSON manifest of affecting act URLs to fetch for replay."""
    structural = [e for e in effects if e.is_structural]

    acts_seen: dict[str, dict[str, Any]] = {}
    for e in structural:
        act_id = e.affecting_act_id
        if act_id not in acts_seen:
            acts_seen[act_id] = {
                "act_id": act_id,
                "class": e.affecting_class,
                "year": e.affecting_year,
                "number": e.affecting_number,
                "title": e.affecting_title,
                "effect_count": 0,
                "effects": [],
            }
        acts_seen[act_id]["effect_count"] += 1
        acts_seen[act_id]["effects"].append(e.to_dict())

    sources = []
    for act_id, info in sorted(acts_seen.items()):
        rel_path = f"jurisdictions/uk/data/raw/affecting_acts/{act_id.replace('/', '_')}/data.xml"
        dest = repo_root / rel_path
        url = f"{_LEG_BASE}/{act_id}/data.xml"
        sources.append(
            {
                "label": info["title"] or act_id,
                "act_id": act_id,
                "effect_count": info["effect_count"],
                "effects": info["effects"],
                "artifacts": [
                    {
                        "url": url,
                        "path": rel_path,
                    }
                ],
                "already_fetched": dest.exists(),
            }
        )

    return {
        "kind": "uk_affecting_acts_manifest",
        "total_structural_effects": len(structural),
        "affecting_acts": len(sources),
        "sources": [s for s in sources if not s["already_fetched"]],
        "_all_sources": sources,
    }
