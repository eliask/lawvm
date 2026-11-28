"""Typed source-read result for the exact source-acquisition waist.

The ordinary source read has two semantically different outcomes: bytes were
produced, or the requested source was not available.  Keeping that distinction
inside the result prevents an outer ``None`` from being mistaken for a missing
terminal account.  This is deliberately a small source-read waist; it does not
replace :class:`lawvm.core.stage_result.StageResult` or become a universal
pipeline result.

The result is non-authoritative.  Its account records the one requested unit's
terminal disposition and carries source footing/admission only; no field here
can authorize legal-state mutation.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.phase_result import Finding
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
)

__all__ = [
    "SourceReadDisposition",
    "SourceReadClaim",
    "SourceReadProducer",
    "SourceReadProduced",
    "SourceReadUnavailable",
    "SourceReadAccount",
    "SourceReadResult",
]

class SourceReadDisposition(StrEnum):
    """Closed terminal dispositions for one source-read request."""

    PRODUCED = "produced"
    SOURCE_NOT_PRESENT = "source_not_present"
    PROVIDER_READ_FAILURE = "provider_read_failure"
    REQUEST_PROFILE_MISMATCH = "request_profile_mismatch"
    PRODUCER_PROFILE_MISMATCH = "producer_profile_mismatch"


def _required_text(field_name: str, value: JsonValue) -> str:
    if type(value) is not str or not value.strip():
        raise TypeError(f"{field_name} must be a non-empty string")
    return value


def _optional_text(field_name: str, value: JsonValue) -> str | None:
    if value is not None and type(value) is not str:
        raise TypeError(f"{field_name} must be a string or None")
    if value == "":
        raise ValueError(f"{field_name} must be None or a non-empty string")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadClaim:
    """Exact request/profile identity for one source read."""

    request_id: str
    source_role: str
    provider_profile_id: str
    locator: str | None = None
    source_lane: str | None = None

    def __post_init__(self) -> None:
        _required_text("SourceReadClaim.request_id", self.request_id)
        _required_text("SourceReadClaim.source_role", self.source_role)
        _required_text(
            "SourceReadClaim.provider_profile_id", self.provider_profile_id
        )
        _optional_text("SourceReadClaim.locator", self.locator)
        _optional_text("SourceReadClaim.source_lane", self.source_lane)

    @property
    def request_population_id(self) -> str:
        """Stable identity of the one requested unit being accounted for."""

        return f"source-request:{self.request_id}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadProducer:
    """Producer identity and profile revision for the source-read owner."""

    producer_id: str
    producer_revision: str

    def __post_init__(self) -> None:
        _required_text("SourceReadProducer.producer_id", self.producer_id)
        _required_text(
            "SourceReadProducer.producer_revision", self.producer_revision
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadProduced:
    """Constructor-distinct present source bytes (including ``b\"\"``)."""

    data: bytes

    def __post_init__(self) -> None:
        if type(self.data) is not bytes:
            raise TypeError("SourceReadProduced.data must be exactly bytes")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadUnavailable:
    """Constructor-distinct unavailable terminal with a closed reason."""

    disposition: SourceReadDisposition
    reason: str

    def __post_init__(self) -> None:
        if type(self.disposition) is not SourceReadDisposition:
            raise TypeError(
                "SourceReadUnavailable.disposition must be SourceReadDisposition"
            )
        if self.disposition is SourceReadDisposition.PRODUCED:
            raise ValueError("SourceReadUnavailable cannot carry PRODUCED")
        reason = _required_text("SourceReadUnavailable.reason", self.reason)
        if len(reason) > 400:
            raise ValueError("SourceReadUnavailable.reason must be <= 400 characters")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadAccount:
    """Complete one-request terminal account carried by a source read."""

    request_population_id: str
    terminal_disposition: SourceReadDisposition
    evidence: EvidenceBundle
    residuals: tuple[Residual, ...]
    findings: tuple[Finding, ...]
    coverage: CoverageCertificate
    authority: AuthoritySurface

    def __post_init__(self) -> None:
        _required_text(
            "SourceReadAccount.request_population_id", self.request_population_id
        )
        if type(self.terminal_disposition) is not SourceReadDisposition:
            raise TypeError(
                "SourceReadAccount.terminal_disposition must be SourceReadDisposition"
            )
        if type(self.evidence) is not EvidenceBundle:
            raise TypeError("SourceReadAccount.evidence must be EvidenceBundle")
        if type(self.residuals) is not tuple or not all(
            type(item) is Residual for item in self.residuals
        ):
            raise TypeError("SourceReadAccount.residuals must contain Residual records")
        if type(self.findings) is not tuple or not all(
            type(item) is Finding for item in self.findings
        ):
            raise TypeError("SourceReadAccount.findings must contain Finding records")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("SourceReadAccount.coverage must be CoverageCertificate")
        expected = (
            self.coverage.unit == "source_request"
            and self.coverage.total == 1
            and self.coverage.owned == 1
            and self.coverage.benign == 0
            and self.coverage.residual == 0
            and self.coverage.violation == 0
            and self.coverage.totality_claimed is True
        )
        if not expected:
            raise ValueError(
                "SourceReadAccount.coverage must totalize exactly one terminal source request"
            )
        if type(self.authority) is not AuthoritySurface:
            raise TypeError("SourceReadAccount.authority must be AuthoritySurface")
        if self.authority.authorization is not None:
            raise ValueError(
                "SourceReadAccount.authority must not carry execution authorization"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceReadResult:
    """Exact source-read value plus its immutable request/producer account."""

    claim: SourceReadClaim
    producer: SourceReadProducer
    value: SourceReadProduced | SourceReadUnavailable
    account: SourceReadAccount

    @classmethod
    def unavailable_for(
        cls,
        *,
        request_id: str,
        disposition: SourceReadDisposition,
        reason: str,
        provider_profile_id: str,
        producer_id: str,
        producer_revision: str,
        source_role: str = "amendment_source_xml",
        locator: str | None = None,
        source_lane: str | None = None,
    ) -> SourceReadResult:
        """Construct a complete unavailable terminal for a named provider."""

        claim = SourceReadClaim(
            request_id=request_id,
            source_role=source_role,
            provider_profile_id=provider_profile_id,
            locator=locator,
            source_lane=source_lane,
        )
        return cls(
            claim=claim,
            producer=SourceReadProducer(
                producer_id=producer_id,
                producer_revision=producer_revision,
            ),
            value=SourceReadUnavailable(
                disposition=disposition,
                reason=reason,
            ),
            account=SourceReadAccount(
                request_population_id=claim.request_population_id,
                terminal_disposition=disposition,
                evidence=EvidenceBundle(),
                residuals=(),
                findings=(),
                coverage=CoverageCertificate(
                    unit="source_request",
                    total=1,
                    owned=1,
                    benign=0,
                    residual=0,
                    violation=0,
                    totality_claimed=True,
                ),
                authority=AuthoritySurface(),
            ),
        )

    def __post_init__(self) -> None:
        if type(self.claim) is not SourceReadClaim:
            raise TypeError("SourceReadResult.claim must be SourceReadClaim")
        if type(self.producer) is not SourceReadProducer:
            raise TypeError("SourceReadResult.producer must be SourceReadProducer")
        if type(self.value) not in (SourceReadProduced, SourceReadUnavailable):
            raise TypeError(
                "SourceReadResult.value must be SourceReadProduced or SourceReadUnavailable"
            )
        if type(self.account) is not SourceReadAccount:
            raise TypeError("SourceReadResult.account must be SourceReadAccount")
        if self.account.request_population_id != self.claim.request_population_id:
            raise ValueError(
                "SourceReadResult account is not bound to its exact request population"
            )
        if isinstance(self.value, SourceReadProduced):
            expected_disposition = SourceReadDisposition.PRODUCED
        else:
            expected_disposition = self.value.disposition
        if self.account.terminal_disposition is not expected_disposition:
            raise ValueError(
                "SourceReadResult value and account terminal disposition disagree"
            )

    @property
    def evidence(self) -> EvidenceBundle:
        """Compatibility-free read-only view of the account evidence."""

        return self.account.evidence

    @property
    def residuals(self) -> tuple[Residual, ...]:
        return self.account.residuals

    @property
    def findings(self) -> tuple[Finding, ...]:
        return self.account.findings

    @property
    def coverage(self) -> CoverageCertificate:
        return self.account.coverage

    @property
    def authority(self) -> AuthoritySurface:
        return self.account.authority

    @property
    def is_produced(self) -> bool:
        return type(self.value) is SourceReadProduced

    def unavailable(
        self,
        *,
        disposition: SourceReadDisposition,
        reason: str,
    ) -> SourceReadResult:
        """Return a same-request unavailable terminal for a provider boundary.

        This constructor is intentionally bound to the existing claim/producer;
        callers cannot turn a different request into a missing-source result.
        It is useful for an explicitly named provider failure path and for
        production-shaped tests of terminal accounting.
        """

        from lawvm.core.stage_result import AuthoritySurface, EvidenceBundle

        unavailable = SourceReadUnavailable(
            disposition=disposition,
            reason=reason,
        )
        account: SourceReadAccount = self.account
        return replace(
            self,
            value=unavailable,
            account=replace(
                account,
                terminal_disposition=disposition,
                evidence=EvidenceBundle(),
                authority=AuthoritySurface(),
            ),
        )
