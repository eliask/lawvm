"""Expression-aware certificate subject extension — v1 SCHEMA DESIGN carrier (QA3 §9 A7).

QA3 A7: design the expression-aware certificate subject now; implementation
waits until the first public expression-specific claim (P4 or the first
parallel claim packet). This module pins the DESIGN CONTRACT in a typed,
testable shape — it is NOT an emitted certificate and carries no legal-state
authority.

Design rules implemented here (see notes/CERTIFICATE_EXPRESSION_SUBJECT_DESIGN_V1.md):

  * ``subject.expression`` is OPTIONAL: absent = work-scoped (v0-equivalent
    semantics); present = the certificate claim is scoped to that expression.
  * ``expression.expression_id`` is DERIVED via ``LegalExpressionRef.derived_id()``
    (``<work.canonical_id>@<language>``), never authored. Archive SIDs and
    Finlex codes are locator/lane values and never enter expression identity.
  * Language grammar/build profile belongs in ``provenance``, never in the
    expression subject (the expression is the same legal expression regardless
    of how it was built).
  * v1 is a VERSIONED SUCCESSOR of ``lawvm.certificate.v0`` — the already-hashed
    v0 schema is never silently mutated.
  * The eventual parallel claim COMPOSES per-expression certificates + parallel
    address/effect/residual accounts; it never pretends there is one
    multilingual state root.
"""

from dataclasses import dataclass

from lawvm.core.expression_account import (
    LanguageTag,
    LegalExpressionRef,
    LegalWorkRef,
)

#: v0 is the already-hashed work-scoped schema; v1 is its versioned successor.
CERTIFICATE_SCHEMA_V0 = "lawvm.certificate.v0"
CERTIFICATE_SCHEMA_V1 = "lawvm.certificate.v1"

#: Parallel-claim composition envelope (design target, QA3 §9 A7).
PARALLEL_CLAIM_SCHEMA = "lawvm.parallel_claim.v0"

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CertificateSubjectExpression:
    """The v1 ``subject.expression`` block — identity ONLY, never provenance.

    ``language`` is the open core ``LanguageTag`` (BCP-47/ISO-shaped); the
    Finlex ``fin``/``swe`` codes are adapter values resolved via the frontend,
    never the identity. ``expression_id`` is the derived canonical id.
    """

    language: LanguageTag
    expression_id: str

    def __post_init__(self) -> None:
        if not self.expression_id:
            raise ValueError("CertificateSubjectExpression.expression_id must be non-empty")

    @classmethod
    def from_expression_ref(cls, ref: LegalExpressionRef) -> "CertificateSubjectExpression":  # pep649-forward-ref: runtime-name / icontract
        """Derive the subject expression block from a core expression ref.

        The expression id is derived, never authored: ``ref.derived_id()``
        (``<work.canonical_id>@<language>``). The archive SID (``2012/688``)
        and Finlex language codes are locator/lane values and never appear here.
        """
        return cls(language=ref.language, expression_id=ref.derived_id())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CertificateSubjectV1:
    """The v1 certificate subject — work identity with an OPTIONAL expression.

    ``expression=None`` means work-scoped (identical semantics to a v0
    subject); ``expression`` set means every certificate assertion is scoped to
    that expression. No grammar/build/source-lane field lives here — those are
    ``provenance`` concerns, not expression identity.
    """

    jurisdiction: str
    work_id: str
    work_kind: str
    local_id: str
    expression: CertificateSubjectExpression | None = None

    def __post_init__(self) -> None:
        if not self.jurisdiction:
            raise ValueError("CertificateSubjectV1.jurisdiction must be non-empty")
        if not self.work_id:
            raise ValueError("CertificateSubjectV1.work_id must be non-empty")
        if not self.work_kind:
            raise ValueError("CertificateSubjectV1.work_kind must be non-empty")
        if not self.local_id:
            raise ValueError("CertificateSubjectV1.local_id must be non-empty")

    def is_expression_scoped(self) -> bool:
        return self.expression is not None

    @classmethod
    def from_work_ref(
        cls,
        work: LegalWorkRef,
        expression: LegalExpressionRef | None = None,
    ) -> CertificateSubjectV1:
        """Build the v1 subject from the unified work ref (and optional expression)."""
        subject_expression = (
            CertificateSubjectExpression.from_expression_ref(expression)
            if expression is not None
            else None
        )
        return cls(
            jurisdiction=work.jurisdiction,
            work_id=work.canonical_id,
            work_kind=work.work_kind,
            local_id=work.local_id,
            expression=subject_expression,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParallelClaimComposition:
    """Design target: the bilingual parallel claim COMPOSES per-expression roots.

    Each component is a separately-hashable, separately-checkable artifact; the
    composition envelope adds no state of its own and never claims one
    multilingual state root (QA3 §9 A7). ``has_multilingual_state_root`` is
    therefore always False by construction — the design forbids it.
    """

    schema: str = PARALLEL_CLAIM_SCHEMA
    fi_expression_certificate: str = ""
    sv_expression_certificate: str = ""
    parallel_address_account: str = ""
    parallel_effect_account: str = ""
    parallel_residual_account: str = ""

    @property
    def has_multilingual_state_root(self) -> bool:
        """The composition NEVER claims a single multilingual state root."""
        return False

    @property
    def components(self) -> tuple[str, ...]:
        return (
            self.fi_expression_certificate,
            self.sv_expression_certificate,
            self.parallel_address_account,
            self.parallel_effect_account,
            self.parallel_residual_account,
        )
