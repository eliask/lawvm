"""Decompression-bomb guards for archive ingestion (Security M1).

zipfile.ZipFile.read(name) and tarfile.extractfile(member).read() materialise
the full member into memory with no upper bound. A malicious archive member
declaring a huge uncompressed size could OOM the process. This module
centralises the per-member cap plus a typed diagnostic so every call site
applies the same defence and emits the same receipt shape on overflow
(AGENTS.md §1.8 / §1.10 — the skip is visible, the diagnostic names the
concrete fix, and the rejected member is rejectable in strict mode).

The cap defaults to 1 GB. Operators may raise it by passing
``env=os.environ`` (or an explicit ``cap_bytes=``) at acquisition call sites;
semantic helpers do not read process environment directly.

This module owns the per-member declared-size guard. ZIP reads additionally
use a finite request size and a DEFLATE decoder limiter; the expanded-output
bound is exposed for acquisition-owned aggregate budgets. STORED entries need
an independently checked matching-size invariant for that same bound; other
ZIP compression methods and tar retain the declared-size contract. It does not
provide or connect cumulative accounting. Acquisition owners must keep any
whole-ingress budget and accepted/rejected member accounting at their own
boundary.

This module is intentionally small and dependency-free: it lives below the
frontend/core boundary so every acquisition lane (FI HE ZIP ingest, EU
CELLAR FMX4, US PLAW zip, Norway tar.bz2 corpus) imports the same helper.
"""

import sys
import tarfile
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, Protocol, runtime_checkable

_DEFAULT_MAX_ARCHIVE_MEMBER_BYTES = 1024 * 1024 * 1024  # 1 GB uncompressed


def archive_max_member_bytes(
    *,
    cap_bytes: int | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Resolve the per-member byte cap from explicit inputs.

    When ``cap_bytes`` is supplied it wins. Otherwise, when ``env`` is supplied,
    ``LAWVM_MAX_ARCHIVE_MEMBER_BYTES`` is read from that mapping (callers at
    acquisition/tool boundaries pass ``os.environ``). With neither argument the
    secure default (1 GB) applies — no ambient process env is consulted here.
    Malformed values fail loud with a named diagnostic (AGENTS.md §1.10).
    """
    if cap_bytes is not None:
        if cap_bytes <= 0:
            raise InvalidArchiveMemberCapSetting(raw_value=str(cap_bytes))
        return cap_bytes
    if env is not None:
        raw = env.get("LAWVM_MAX_ARCHIVE_MEMBER_BYTES")
        if not raw:
            return _DEFAULT_MAX_ARCHIVE_MEMBER_BYTES
        # Owned decimal-digit parse of an operator env setting (BANKED_PARSE):
        # only unsigned digit text is admitted — no __int__/__index__ coerce.
        cap_digits = raw.strip()
        if not cap_digits.isdigit():
            raise InvalidArchiveMemberCapSetting(raw_value=raw)
        parsed = int(cap_digits)
        if parsed <= 0:
            raise InvalidArchiveMemberCapSetting(raw_value=raw)
        return parsed
    return _DEFAULT_MAX_ARCHIVE_MEMBER_BYTES


@dataclass(frozen=True, slots=True, match_args=False, kw_only=True)
class ArchiveMemberTooLargeDiagnostic:
    """Typed record describing an oversized archive member.

    Carried on the ``ArchiveMemberTooLarge`` exception and surfaced to caller
    accumulators (e.g. ImportReport.skipped_entries, HEAcquisitionFailure) so
    the rejected member is conserved per AGENTS.md §1.8 — the receipt is
    inspectable, not silently dropped.
    """

    archive_path: str
    member_name: str
    declared_size: int
    cap_bytes: int

    def render_reason(self) -> str:
        return (
            f"archive member declares {self.declared_size} bytes "
            f"(cap {self.cap_bytes}); refusing to materialise into memory. "
            f"Raise LAWVM_MAX_ARCHIVE_MEMBER_BYTES to admit this member, or "
            f"trim the source archive."
        )


class ArchiveMemberTooLarge(Exception):
    """Raised when an archive member's declared size exceeds the cap.

    The fields mirror :class:`ArchiveMemberTooLargeDiagnostic` so callers can
    promote the exception into whatever typed receipt their lane already
    uses (ImportReport skip record, HEAcquisitionFailure, ...). Per §1.8 the
    skip MUST be visible — callers that swallow this exception are required
    to record an equivalent receipt in their accumulator before continuing.
    """

    def __init__(
        self,
        *,
        archive_path: str,
        member_name: str,
        declared_size: int,
        cap_bytes: int,
    ) -> None:
        self.diagnostic = ArchiveMemberTooLargeDiagnostic(
            archive_path=archive_path,
            member_name=member_name,
            declared_size=declared_size,
            cap_bytes=cap_bytes,
        )
        super().__init__(self.diagnostic.render_reason())

    @property
    def archive_path(self) -> str:
        return self.diagnostic.archive_path

    @property
    def member_name(self) -> str:
        return self.diagnostic.member_name

    @property
    def declared_size(self) -> int:
        return self.diagnostic.declared_size

    @property
    def cap_bytes(self) -> int:
        return self.diagnostic.cap_bytes


class InvalidArchiveMemberCapSetting(ValueError):
    """Raised when ``$LAWVM_MAX_ARCHIVE_MEMBER_BYTES`` is unparseable or non-positive.

    Distinct from a plain ``ValueError`` so triage points at the exact env
    var instead of a generic "could not parse integer" (AGENTS.md §1.10 —
    fail loud, name the concrete fix).
    """

    def __init__(self, *, raw_value: str) -> None:
        self.raw_value = raw_value
        super().__init__(
            f"LAWVM_MAX_ARCHIVE_MEMBER_BYTES must be a positive integer; "
            f"got {raw_value!r}"
        )


class _DeflateDecoder(Protocol):
    @property
    def eof(self) -> bool: ...
    @property
    def unconsumed_tail(self) -> bytes: ...
    def decompress(self, data: bytes, max_length: int = 0) -> bytes: ...


@runtime_checkable
class _ZipDeflateDecoderSlot(Protocol):
    """The one ZipExtFile DEFLATE decoder slot the bounded read adapts."""

    _decompressor: _DeflateDecoder


class _ZipExpansionLimiter:
    """Bound zlib output before ZipExtFile's declared-size truncation.

    Python's ZipExtFile raises small requests to its minimum buffer size and
    may flush unbounded output at compressed EOF. This owner limits the actual
    decoder calls instead; it does not parse ZIP headers or replace CRC checks.
    """
    def __init__(self, decoder: _DeflateDecoder, declared_size: int) -> None:
        self.decoder = decoder
        self.declared_size = declared_size
        self.produced = 0

    @property
    def eof(self) -> bool:
        return self.decoder.eof

    @property
    def unconsumed_tail(self) -> bytes:
        return self.decoder.unconsumed_tail

    def decompress(self, data: bytes, max_length: int = 0) -> bytes:
        remaining = self.declared_size + 1 - self.produced
        if remaining <= 0:
            raise zipfile.BadZipFile("ZIP member exceeds its declared size")
        output = self.decoder.decompress(data, min(max_length, remaining) if max_length else remaining)
        self.produced += len(output)
        if self.produced > self.declared_size:
            raise zipfile.BadZipFile("ZIP member exceeds its declared size")
        return output

    def flush(self) -> bytes:
        # A complete DEFLATE stream has delivered its output at eof. Never ask
        # an incomplete decoder to flush an unbounded remaining population.
        if not self.decoder.eof:
            raise zipfile.BadZipFile("ZIP member has an incomplete DEFLATE stream")
        return b""


def zip_member_expansion_bound(declared_size: int) -> int:
    """DEFLATE decoded output bound, including one rejection sentinel.

    STORED input bytes also obey this bound when compressed_size equals
    declared_size; acquisition profiles must independently require that format
    invariant before opening. Generic ZIP buffering can otherwise read beyond
    a dishonest stored declaration. Other methods have no asserted bound here.
    """
    if type(declared_size) is not int or declared_size < 0:
        raise ValueError("ZIP member size must be an exact nonnegative integer")
    return declared_size + 1


def safe_zip_read(
    zf: zipfile.ZipFile,
    name: str,
    *,
    archive_path: str = "",
    cap_bytes: int | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes:
    """Read a zip member, raising ``ArchiveMemberTooLarge`` on declared overflow.

    Checks ``info.file_size`` before opening the member. The positive-sized
    read and DEFLATE limiter bound actual decoder output before ZipExtFile's
    declared-size truncation. Invalid size/stream and CRC errors remain
    BadZipFile; valid bytes are unchanged. Other compression methods retain
    only the historical declared-size guard.
    """
    info = zf.getinfo(name)
    cap = archive_max_member_bytes(cap_bytes=cap_bytes, env=env)
    if info.file_size > cap:
        raise ArchiveMemberTooLarge(
            archive_path=archive_path,
            member_name=name,
            declared_size=info.file_size,
            cap_bytes=cap,
        )
    with zf.open(info) as member:
        if info.compress_type == zipfile.ZIP_DEFLATED:
            if not isinstance(member, zipfile.ZipExtFile):
                raise TypeError(
                    "zip deflate member is not a ZipExtFile; the pinned "
                    "decoder-slot adaptation cannot be bound safely"
                )
            # LOCAL_PROTOCOL: Python3.14 ZipExtFile owns this exact decoder
            # slot. Only this fixed library slot is adapted; source data cannot
            # choose an attribute or a decoder. No dynamic shape leaves here.
            if not isinstance(member, _ZipDeflateDecoderSlot):
                raise TypeError(
                    "zip deflate member has no decoder slot; the pinned "
                    "decoder-slot adaptation cannot be bound safely"
                )
            member._decompressor = _ZipExpansionLimiter(member._decompressor, info.file_size)
        return member.read(info.file_size + 1)


def safe_tar_read(
    tf: tarfile.TarFile,
    member: tarfile.TarInfo,
    *,
    archive_path: str = "",
    cap_bytes: int | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes | None:
    """Read a tar member, raising ``ArchiveMemberTooLarge`` on declared overflow.

    Checks ``member.size`` (the tar-declared uncompressed size) BEFORE
    ``extractfile(...).read()`` so a malicious member declaring a huge size
    is rejected without materialising it. Returns ``None`` when
    ``extractfile`` reports the member is not a regular file (symlinks,
    hardlinks, devices) — this preserves the generator-skip pattern used by
    the Norway tar.bz2 iterators that previously did
    ``if tf.extractfile(member) is None: continue``.
    """
    cap = archive_max_member_bytes(cap_bytes=cap_bytes, env=env)
    if member.size > cap:
        raise ArchiveMemberTooLarge(
            archive_path=archive_path,
            member_name=member.name,
            declared_size=member.size,
            cap_bytes=cap,
        )
    file_obj: IO[bytes] | None = tf.extractfile(member)
    if file_obj is None:
        return None
    return file_obj.read()


def log_archive_member_too_large(exc: ArchiveMemberTooLarge) -> None:
    """Visible stderr receipt for generators without a typed accumulator.

    Norway's ``open_lovdata_archive`` / ``open_lovdata_amendment_archive``
    and ``_iter_current_artifacts_from_dir`` yield ``(id, bytes)`` tuples and
    cannot append to a ``RejectedItem`` list without a signature change. Per
    AGENTS.md §1.8 the skip MUST still be visible — this helper emits a
    structured stderr line carrying the same fields as the typed diagnostic
    so the rejection is greppable downstream instead of disappearing.
    """
    sys.stderr.write(
        f"ARCHIVE_MEMBER_TOO_LARGE: skipped {exc.member_name} "
        f"from {exc.archive_path or '<archive>'} "
        f"(declared {exc.declared_size} bytes, cap {exc.cap_bytes}); "
        f"raise LAWVM_MAX_ARCHIVE_MEMBER_BYTES to admit it.\n"
    )
    sys.stderr.flush()


__all__ = [
    "ArchiveMemberTooLarge",
    "ArchiveMemberTooLargeDiagnostic",
    "InvalidArchiveMemberCapSetting",
    "archive_max_member_bytes",
    "log_archive_member_too_large",
    "safe_tar_read",
    "safe_zip_read",
    "zip_member_expansion_bound",
]
