"""Publisher-package operands and bounded physical member receiving.

This is source accounting, not source-regime adequacy or PDF interpretation.
Original ZIP responses stay in SourceReadResult; member/XML contexts are local
scratch for one scope computation and are not another retained source account.
"""

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
import hashlib
import io
from math import isfinite
from enum import StrEnum
from pathlib import PurePosixPath
import stat
import string
import zipfile
import zlib
from typing import TypeIs

from lawvm.core.archive_safety import ArchiveMemberTooLarge, safe_zip_read, zip_member_expansion_bound
from lawvm.core.source_read_result import (
    SourceReadAccount, SourceReadClaim, SourceReadDisposition, SourceReadProducer,
    SourceReadProduced, SourceReadResult, SourceReadUnavailable,
)
from lawvm.core.stage_result import AuthoritySurface, CoverageAssertionState, CoverageCertificate, EvidenceBundle, Residual
from lawvm.core.phase_result import Finding
from lawvm.core.source_witness import SourceWitness, DigestWitness
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_document.ir import SourceDocumentNode
from lawvm.core.frozen_values import FrozenDict
from lawvm.finland.enactment_genesis.plain_section_content_syntax import index_syntax_units
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax, FinlandFrozenSyntaxUnit, admit_finland_frozen_source_syntax,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceAssessment, AbsenceCompartmentStatus, AbsenceHit,
    CapturedOriginalAbsenceAssessment, CapturedReadCompartmentAssessment,
    _element_hits, _original_read_context,
)

PACKAGE_PROFILE_ID = "fi.original_publisher_package.v1"
PACKAGE_READ_PRODUCER = "FinlexOpenData.fetch_original_package"
MAX_PACKAGE_BYTES = 32 * 1024 * 1024
MAX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_MEMBERS = 4096
MAX_MEMBER_BYTES = 8 * 1024 * 1024
_MEMBER_PATH_CHARACTERS = frozenset(string.ascii_letters + string.digits + "/-._~")


# LOCAL_SCHEMA: only these existing source-read owners and their declared
# dataclass slots are traversed. This is not a general object validator/codec;
# no caller-selected attribute, class, constructor or normalized value escapes.
# Every read-graph node species and its complete constructor field list, in
# declaration order. Explicit, not reflected; the package-scope tests pin each
# list to the carrier's declared fields so a new field cannot be skipped.
_READ_GRAPH_NODE_FIELDS: Mapping[type, tuple[str, ...]] = {
    SourceReadResult: ("claim", "producer", "value", "account"),
    SourceReadClaim: ("request_id", "source_role", "provider_profile_id", "locator", "source_lane"),
    SourceReadProducer: ("producer_id", "producer_revision"),
    SourceReadProduced: ("data",),
    SourceReadUnavailable: ("disposition", "reason"),
    SourceReadAccount: (
        "request_population_id", "terminal_disposition", "evidence", "residuals", "findings",
        "coverage", "authority",
    ),
    AuthoritySurface: ("authorization", "source_admission"),
    CoverageCertificate: (
        "unit", "total", "owned", "benign", "residual", "violation", "totality_claimed",
        "assertion_state", "universe_identity", "universe_enumeration_root",
    ),
    EvidenceBundle: ("witnesses",),
    Residual: ("kind", "reason", "scope", "source_unit_id", "char_start", "char_end", "text", "blocking"),
    Finding: ("kind", "role", "stage", "detail", "source_statute", "blocking"),
    SourceWitness: (
        "source_role", "artifact_id", "source_unit_id", "locator", "version_id", "source_path",
        "digest", "bounded_preview", "preview_digest", "source_lane", "metadata",
    ),
    DigestWitness: ("digest_algorithm", "digest"),
    SourceBundleAdmission: (
        "assertion_id", "admitted", "admission_status", "policy_id", "source_lane",
        "missing_attestation_kinds", "blocking_attestation_ids", "safe_default",
        "forbidden_shortcuts", "detail",
    ),
}
_READ_GRAPH_ENUMS = (SourceReadDisposition, CoverageAssertionState)


def _canonical_read_enum_member(value: object) -> bool:
    """Nominal enum species alone does not prove declared member identity."""
    return any(value is member for enum in _READ_GRAPH_ENUMS for member in enum)


def package_read_graph_holds(read: object) -> TypeIs[SourceReadResult]:
    """Close original/candidate used read graphs before delegated equality.

    Exact leaves block subclass protocols; existing owner constructors validate
    slot kinds and account relations on fresh temporary values. Originals and
    their source bytes are never replaced, normalized or mutated.
    """
    if type(read) is not SourceReadResult:
        return False
    active: set[int] = set()

    def closed(value: object) -> bool:
        if value is None or type(value) in (str, int, bool, bytes):
            return True
        if type(value) is float:
            return isfinite(value)
        if type(value) in _READ_GRAPH_ENUMS:
            return _canonical_read_enum_member(value)
        identity = id(value)
        if identity in active:
            return False
        active.add(identity)
        try:
            if type(value) is tuple or type(value) is frozenset:
                return all(closed(item) for item in value)
            if type(value) is FrozenDict:
                return all(type(key) is str and closed(item) for key, item in value.items())
            if type(value) not in _READ_GRAPH_NODE_FIELDS:
                return False
            members = {
                name: object.__getattribute__(value, name) for name in _READ_GRAPH_NODE_FIELDS[type(value)]
            }
            if not all(closed(item) for item in members.values()):
                return False
            # These two SourceBundleAdmission slots are not species-checked
            # by its constructor; preserve their declared bool/string kinds.
            if type(value) is SourceBundleAdmission and (
                type(value.admitted) is not bool or type(value.safe_default) is not str
            ):
                return False
            type(value)(**members)
            return True
        finally:
            active.remove(identity)
    try:
        return closed(read)
    except (AttributeError, TypeError, ValueError):
        return False


def original_package_url(work_id: str, language: str) -> str:
    from lawvm.finland.original_enactment_source_completeness.absence import closed_work_key
    if language not in ("fin", "swe"):
        raise ValueError("publisher package requires fin or swe expression")
    work = closed_work_key(work_id)
    return f"https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute/{work}/{language}@/main.akn"


def legacy_original_package_url(work_id: str, language: str) -> str:
    """The pre-fix percent-encoded locator still present in stored archives."""
    from lawvm.finland.original_enactment_source_completeness.absence import closed_work_key
    if language not in ("fin", "swe"):
        raise ValueError("publisher package requires fin or swe expression")
    work = closed_work_key(work_id)
    return f"https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute/{work}/{language}%40/main.akn"


@dataclass(frozen=True, slots=True)
class CapturedOriginalPackagePopulation:
    work_id: str
    reads: tuple[SourceReadResult, ...]


def package_capture_graph_holds(capture: object) -> TypeIs[CapturedOriginalPackagePopulation]:
    """Receive required transport slots before dereferencing the read graph."""
    if type(capture) is not CapturedOriginalPackagePopulation:
        return False
    try:
        return (type(capture.work_id) is str and type(capture.reads) is tuple
                and all(package_read_graph_holds(read) for read in capture.reads))
    except AttributeError:
        return False


def original_package_zip_container(data: object) -> bool:
    """True when ``data`` is a zip container. A four-byte prefix is not enough."""
    if type(data) is not bytes:
        return False
    return zipfile.is_zipfile(io.BytesIO(data))


def produced_original_package_read(locator: str, data: bytes) -> SourceReadResult:
    """One publisher-package response already in hand. No fetch.

    Non-zip bytes are not stamped as a produced package read.
    """
    if type(locator) is not str or type(data) is not bytes:
        raise TypeError("package read requires the stored locator and its bytes")
    if not original_package_zip_container(data):
        return SourceReadResult.unavailable_for(
            request_id=locator,
            disposition=SourceReadDisposition.PROVIDER_READ_FAILURE,
            reason="package_container_not_zip",
            provider_profile_id=PACKAGE_PROFILE_ID,
            producer_id=PACKAGE_READ_PRODUCER,
            producer_revision=PACKAGE_PROFILE_ID,
            source_role="original_enactment_package",
            locator=locator,
            source_lane="finlex_publisher_package",
        )
    claim = SourceReadClaim(
        locator, "original_enactment_package", PACKAGE_PROFILE_ID, locator,
        "finlex_publisher_package",
    )
    return SourceReadResult(
        claim,
        SourceReadProducer(PACKAGE_READ_PRODUCER, PACKAGE_PROFILE_ID),
        SourceReadProduced(data),
        SourceReadAccount(
            claim.request_population_id, SourceReadDisposition.PRODUCED,
            EvidenceBundle(), (), (),
            CoverageCertificate(unit="source_request", total=1, owned=1),
            AuthoritySurface(),
        ),
    )


@dataclass(frozen=True, slots=True)
class PackageMemberCoordinate:
    read_index: int
    central_directory_index: int
    exact_name: str

    def __post_init__(self) -> None:
        if (type(self.read_index) is not int or self.read_index < 0
            or type(self.central_directory_index) is not int or self.central_directory_index < 0
            or type(self.exact_name) is not str):
            raise TypeError("package member requires exact nonnegative indexes and original name")


@dataclass(frozen=True, slots=True)
class PackageSyntaxUnitCoordinate:
    member: PackageMemberCoordinate
    unit_id: str | None

    def __post_init__(self) -> None:
        if type(self.member) is not PackageMemberCoordinate or (self.unit_id is not None and type(self.unit_id) is not str):
            raise TypeError("package syntax coordinate requires its physical member")


@dataclass(frozen=True, slots=True)
class DeclaredOriginalManifestation:
    format: str
    component_target: PackageMemberCoordinate | None

    def __post_init__(self) -> None:
        if type(self.format) is not str or self.format not in ("xml", "pdf"):
            raise TypeError("declared manifestation requires exact supported format")
        if self.component_target is not None and type(self.component_target) is not PackageMemberCoordinate:
            raise TypeError("declared target requires original physical coordinate")


@dataclass(frozen=True, slots=True)
class _PackageMemberSource:
    coordinate: PackageMemberCoordinate
    locator: str | None
    language: str | None
    digest: str | None
    raw_xml: bytes | None
    raw_pdf: bytes | None
    syntax: FinlandFrozenSourceSyntax | None
    units: dict[str, FinlandFrozenSyntaxUnit] | None
    issue: str | None

    def __post_init__(self) -> None:
        if self.raw_xml is not None and (self.syntax is None or self.digest is None):
            raise TypeError("xml member bytes require admitted syntax and digest")
        if self.raw_pdf is not None and (
            not self.raw_pdf.startswith(b"%PDF-")
            or self.digest is None
            or hashlib.sha256(self.raw_pdf).hexdigest() != self.digest
        ):
            raise TypeError("pdf member bytes require PDF magic and matching digest")
        if self.raw_xml is not None and self.raw_pdf is not None:
            raise TypeError("a member admits exactly one of xml or pdf bytes")


def package_coordinate_species_holds(value: object) -> TypeIs[PackageMemberCoordinate]:
    if type(value) is not PackageMemberCoordinate:
        return False
    return (type(value.read_index) is int and value.read_index >= 0
            and type(value.central_directory_index) is int and value.central_directory_index >= 0
            and type(value.exact_name) is str)


def package_unit_species_holds(value: object) -> TypeIs[PackageSyntaxUnitCoordinate]:
    return (type(value) is PackageSyntaxUnitCoordinate
            and package_coordinate_species_holds(value.member)
            and (value.unit_id is None or type(value.unit_id) is str))


def manifestation_species_holds(value: object) -> TypeIs[DeclaredOriginalManifestation]:
    return (type(value) is DeclaredOriginalManifestation
            and type(value.format) is str and value.format in ("xml", "pdf")
            and (value.component_target is None or package_coordinate_species_holds(value.component_target)))


def _canonical_member_name(name: str) -> bool:
    return (bool(name) and all(character in _MEMBER_PATH_CHARACTERS for character in name)
            and not name.startswith("/") and PurePosixPath(name).as_posix() == name
            and all(part not in (".", "..", "") for part in name.split("/")))


def _manifestation_source_fields(member: _PackageMemberSource, *, work_id: str) -> tuple[str, str | None] | None:
    """Receive exact qualified source slots at the original-context owner."""
    from lawvm.finland.original_enactment_source_completeness.absence import original_manifestation_fields
    if (member.syntax is None or member.syntax.document_element is None or member.language is None
        or member.units is None or "/" in member.coordinate.exact_name):
        return None
    return original_manifestation_fields(member.syntax.document_element, work_id=work_id, language=member.language, units=member.units)


def index_package_members(
    members: tuple[_PackageMemberSource, ...],
) -> dict[tuple[int, str], tuple[_PackageMemberSource, ...]]:
    """One occurrence-preserving local index; never a name-keyed reduction."""
    groups: dict[tuple[int, str], list[_PackageMemberSource]] = {}
    for member in members:
        groups.setdefault((member.coordinate.read_index, member.coordinate.exact_name), []).append(member)
    return {key: tuple(values) for key, values in groups.items()}


def propose_original_manifestation(
    member: _PackageMemberSource,
    members: Mapping[tuple[int, str], tuple[_PackageMemberSource, ...]], *, work_id: str,
) -> DeclaredOriginalManifestation | None:
    fields = _manifestation_source_fields(member, work_id=work_id)
    if member.issue is not None or fields is None:
        return None
    format_, target_name = fields
    if format_ == "xml":
        return DeclaredOriginalManifestation("xml", None)
    if target_name is None:
        return None
    target_key = (member.coordinate.read_index, target_name)
    # The member index holds only names some member carries.
    if target_key not in members:
        return None
    targets = members[target_key]
    if (len(targets) != 1 or targets[0].issue is not None
        or targets[0].syntax is not None or targets[0].digest is None):
        return None
    return DeclaredOriginalManifestation("pdf", targets[0].coordinate)


class ManifestationCheckResult(StrEnum):
    MATCHES = "matches_original_manifestation"
    MISMATCH = "manifestation_source_mismatch"
    NOT_COVERED = "manifestation_not_qualified"


def check_original_manifestation(
    value: DeclaredOriginalManifestation | None, member: _PackageMemberSource,
    members: Mapping[tuple[int, str], tuple[_PackageMemberSource, ...]], *, work_id: str,
) -> ManifestationCheckResult:
    """Direct source receiving; never reconstruct an expected role proposal."""
    fields = _manifestation_source_fields(member, work_id=work_id)
    if member.issue is not None or fields is None:
        return ManifestationCheckResult.NOT_COVERED if value is None else ManifestationCheckResult.MISMATCH
    if fields[0] == "xml":
        return (ManifestationCheckResult.MATCHES
                if manifestation_species_holds(value) and value.format == "xml" and value.component_target is None
                else ManifestationCheckResult.MISMATCH)
    if fields[1] is None:
        return ManifestationCheckResult.NOT_COVERED if value is None else ManifestationCheckResult.MISMATCH
    target_key = (member.coordinate.read_index, fields[1])
    if target_key not in members:
        return ManifestationCheckResult.NOT_COVERED if value is None else ManifestationCheckResult.MISMATCH
    matches = members[target_key]
    if (len(matches) != 1 or matches[0].issue is not None
        or matches[0].syntax is not None or matches[0].digest is None):
        return ManifestationCheckResult.NOT_COVERED if value is None else ManifestationCheckResult.MISMATCH
    return (ManifestationCheckResult.MATCHES
            if manifestation_species_holds(value) and value.format == "pdf" and value.component_target == matches[0].coordinate
            else ManifestationCheckResult.MISMATCH)


@dataclass(frozen=True, slots=True)
class PackagePdfPageAccount:
    """Member-bound PDF page/residual account at the existing ingest owner.

    Byte custody plus total page accounting for one PDF physical member:
    the exact member bytes were presented to ``ingest_pdf_manifestation``
    and every page in the processed scope is owned or residual. This is
    source accounting, not a role, meaning, or adequacy claim: region/frame
    roles, cross-language equivalence, correction effect and legal content
    stay unqualified. Lifetime is one produce/check invocation; the checker
    recomputes from the same original capture bytes.
    """

    member_digest: str
    page_count: int
    owned_pages: tuple[int, ...]
    residual_pages: tuple[int, ...]
    backend_id: str
    backend_version: str
    output_digest: str

    def __post_init__(self) -> None:
        if type(self.member_digest) is not str or not self.member_digest:
            raise TypeError("pdf page account requires the exact member digest")
        if type(self.page_count) is not int or self.page_count < 0:
            raise TypeError("pdf page account requires an exact nonnegative page count")
        if (type(self.owned_pages) is not tuple or type(self.residual_pages) is not tuple
                or any(type(page) is not int or page < 1 for page in (*self.owned_pages, *self.residual_pages))):
            raise TypeError("pdf page account requires exact 1-based page populations")
        if (set(self.owned_pages) & set(self.residual_pages)
                or set(self.owned_pages) | set(self.residual_pages) != set(range(1, self.page_count + 1))):
            raise TypeError("pdf page account requires total owned/residual page coverage")
        if (type(self.backend_id) is not str or not self.backend_id
                or type(self.backend_version) is not str or not self.backend_version
                or type(self.output_digest) is not str or not self.output_digest):
            raise TypeError("pdf page account requires exact backend and output identity")


def package_pdf_page_account_species_holds(value: object) -> TypeIs[PackagePdfPageAccount]:
    if type(value) is not PackagePdfPageAccount:
        return False
    try:
        PackagePdfPageAccount(
            value.member_digest, value.page_count, value.owned_pages,
            value.residual_pages, value.backend_id, value.backend_version, value.output_digest,
        )
        return True
    except (AttributeError, TypeError, ValueError):
        return False


# Intake issue kinds scoped to one member's own bytes/name. Any other
# recorded refusal (response/member-count/expanded budgets, unavailable
# ZIP/read, request/population mismatch, unknown kinds) rejects the whole
# population: fail closed, never let refused bytes reach the PDF backend.
_MEMBER_SCOPED_INTAKE_ISSUES = (
    "package_duplicate_name",
    "package_member_name_unsupported",
    "package_nonregular_member",
    "package_encrypted_member",
    "package_compression_unsupported",
    "package_stored_size_mismatch",
    "package_member_length_mismatch",
    "package_member_read",
    "package_member_syntax_unavailable",
    "package_expression_context_unqualified",
)


def _is_member_scoped_intake_refusal(entry: str) -> bool:
    """True only for positively member-scoped intake issue kinds."""
    return any(entry == kind or entry.startswith(kind + ":") for kind in _MEMBER_SCOPED_INTAKE_ISSUES)


def package_intake_refuses_pdf_observation(unresolved: tuple[str, ...]) -> bool:
    """True when an aggregate (non-member-scoped) intake refusal is recorded.

    Read/aggregate refusals (response budget, member-count budget, expanded
    budget, unavailable ZIP/read, request/population mismatch) mean the
    population itself is untrusted: no PDF bytes reach the backend. Member-
    scoped issues exclude only their own member; sibling members stay covered.
    """
    return any(not _is_member_scoped_intake_refusal(entry) for entry in unresolved)


def project_member_pdf_account(
    *, member_bytes: bytes | None, member_digest: str | None,
) -> PackagePdfPageAccount | None:
    """One canonical byte-to-page projection at the existing ingest owner.

    Returns None exactly for uncoverable input (missing digest/bytes,
    non-PDF magic, digest mismatch): the intake-admitted member population
    carries no account there in either produce or receive mode. The existing
    ingest owner's typed blocked/unavailable outcome (layout None) yields a
    deterministic empty account. Unexpected ingest software faults propagate
    to the caller and fail loudly; they are never converted to absence.
    """
    from lawvm.finland.source_document.pdf_profiles import ingest_pdf_manifestation
    from lawvm.core.source_document.extraction import SourceManifestation
    import datetime
    if type(member_digest) is not str or type(member_bytes) is not bytes:
        return None
    if not member_bytes.startswith(b"%PDF-"):
        return None
    if hashlib.sha256(member_bytes).hexdigest() != member_digest:
        return None
    manifestation = SourceManifestation(
        artifact_digest=member_digest, source_bytes=member_bytes,
        locator="package_pdf_member", source_role="original_enactment_package",
        fetched_at=datetime.datetime.now(datetime.timezone.utc), media_type="application/pdf",
    )
    result = ingest_pdf_manifestation(manifestation)
    owned = sorted({node.anchor.page_num for node in _walk_ingest_nodes(result.root)
                    if node.anchor is not None and node.anchor.page_num is not None})
    residual = sorted({res.anchor.page_num for res in result.residuals
                       if res.anchor is not None and res.anchor.page_num is not None})
    return PackagePdfPageAccount(
        member_digest=member_digest, page_count=result.page_count,
        owned_pages=tuple(owned), residual_pages=tuple(residual),
        backend_id=result.run.producer.producer_id,
        backend_version=result.run.backend_version,
        output_digest=result.run.output_digest,
    )


def _walk_ingest_nodes(root: SourceDocumentNode) -> Iterator[SourceDocumentNode]:
    """Local immutable traversal of the produced ingest tree only."""
    from lawvm.core.source_document.ir import SourceDocumentNode as _Node
    assert type(root) is _Node
    yield root
    for child in root.children:
        yield from _walk_ingest_nodes(child)


def assess_package_original_absence(
    capture: CapturedOriginalPackagePopulation, *, work_id: str,
) -> tuple[CapturedOriginalAbsenceAssessment, tuple[_PackageMemberSource, ...]]:
    """All original reads/members before roles; opaque bytes forbid absence."""
    if not package_capture_graph_holds(capture):
        raise TypeError("package original read graph is not closed")
    expected = {original_package_url(work_id, lang): lang for lang in ("fin", "swe")}
    unresolved: list[str] = [] if capture.work_id == work_id else ["package_work_mismatch"]
    observed_reads: list[CapturedReadCompartmentAssessment] = []
    members: list[_PackageMemberSource] = []
    hits: list[AbsenceHit] = []
    counts = dict.fromkeys(expected, 0)
    for read_index, read in enumerate(capture.reads):
        locator = read.claim.locator
        language = expected.get(locator) if locator is not None else None
        if locator in counts:
            counts[locator] += 1
        request_issue = None
        if (language is None or read.claim.request_id != locator
            or read.claim.source_role != "original_enactment_package"
            or read.claim.provider_profile_id != PACKAGE_PROFILE_ID
            or read.claim.source_lane != "finlex_publisher_package"
            or read.producer.producer_id != PACKAGE_READ_PRODUCER
            or read.producer.producer_revision != PACKAGE_PROFILE_ID):
            unresolved.append(f"package_request_mismatch:{read_index}")
            request_issue = "package_request_mismatch"
        data = read.value.data if type(read.value) is SourceReadProduced else None
        digest = None if data is None else hashlib.sha256(data).hexdigest()
        read_hits: list[AbsenceHit] = []
        if data is None:
            unresolved.append(f"package_read_unavailable:{read_index}")
        elif len(data) > MAX_PACKAGE_BYTES:
            unresolved.append(f"package_response_budget:{read_index}")
        else:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    entries = archive.infolist()
                    names = [entry.orig_filename for entry in entries]
                    duplicate_names = {name for name, count in Counter(names).items() if count > 1}
                    expanded = sum(zip_member_expansion_bound(entry.file_size) for entry in entries)
                    package_issue = ("package_entry_budget" if len(entries) > MAX_PACKAGE_MEMBERS
                                     else "package_expanded_budget" if expanded > MAX_EXPANDED_BYTES else None)
                    for member_index, entry in enumerate(entries):
                        name = entry.orig_filename
                        coordinate = PackageMemberCoordinate(read_index, member_index, name)
                        mode = stat.S_IFMT(entry.external_attr >> 16)
                        issue = package_issue or request_issue
                        if name in duplicate_names:
                            issue = "package_duplicate_name"
                        elif not _canonical_member_name(name) or name != entry.filename:
                            issue = "package_member_name_unsupported"
                        elif entry.is_dir() or mode not in (0, stat.S_IFREG):
                            issue = "package_nonregular_member"
                        elif entry.flag_bits & 1:
                            issue = "package_encrypted_member"
                        elif entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                            issue = "package_compression_unsupported"
                        elif entry.compress_type == zipfile.ZIP_STORED and entry.compress_size != entry.file_size:
                            issue = "package_stored_size_mismatch"
                        raw = None
                        if issue is None:
                            try:
                                raw = safe_zip_read(archive, name, archive_path=locator or "", cap_bytes=MAX_MEMBER_BYTES)
                                if len(raw) != entry.file_size:
                                    issue = "package_member_length_mismatch"
                            except (ArchiveMemberTooLarge, zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError, zlib.error) as exc:
                                issue = f"package_member_read:{type(exc).__name__}"
                        member_digest = None
                        raw_pdf = None
                        if raw is not None and raw.startswith(b"%PDF-"):
                            member_digest = hashlib.sha256(raw).hexdigest()
                            raw_pdf = raw
                        syntax = None
                        units = None
                        raw_xml = None
                        if raw is not None and not raw.startswith(b"%PDF-"):
                            admission = admit_finland_frozen_source_syntax(raw)
                            member_digest = admission.owned_bytes_digest
                            syntax = admission.syntax
                            if syntax is None or syntax.document_element is None:
                                issue = issue or "package_member_syntax_unavailable"
                            else:
                                raw_xml = raw
                                units = index_syntax_units(syntax)
                                if language is None or not _original_read_context(syntax.document_element, work_id=work_id, language=language):
                                    issue = issue or "package_expression_context_unqualified"
                        if units is not None:
                            read_hits.extend(_element_hits(units, full_source_scope=True))
                        else:
                            read_hits.append(AbsenceHit("both", "media", f"{locator}|{read_index}:{member_index}:{name}|{member_digest}"))
                        if issue is not None:
                            unresolved.append(f"{issue}:{read_index}:{member_index}")
                        members.append(_PackageMemberSource(coordinate, locator, language, member_digest, raw_xml, raw_pdf, syntax, units, issue))
            except (zipfile.BadZipFile, EOFError, UnicodeDecodeError, NotImplementedError) as exc:
                unresolved.append(f"package_zip_unavailable:{read_index}:{type(exc).__name__}")
        observed_reads.append(CapturedReadCompartmentAssessment(read, language, digest, None, tuple(read_hits)))
        hits.extend(read_hits)
    if any(count != 1 for count in counts.values()):
        unresolved.append("package_request_population_mismatch")
    # This profile does not interpret PDF/ancillary legal semantics. Even a
    # source-consistent all-XML response is not source-regime sufficiency law.
    return CapturedOriginalAbsenceAssessment(
        AbsenceAssessment(PACKAGE_PROFILE_ID, work_id, True, (), tuple(hits), tuple(unresolved),
                          AbsenceCompartmentStatus.NOT_PROVED, AbsenceCompartmentStatus.NOT_PROVED),
        tuple(observed_reads),
    ), tuple(members)
