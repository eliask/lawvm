"""Tests for the A7 expression-aware certificate subject design carrier (QA3 §9 A7).

Pins the DESIGN CONTRACT of ``lawvm.certificate.v1``:
  * expression_id is DERIVED via LegalExpressionRef.derived_id(), never authored;
  * subject.expression is optional (absent = work-scoped, v0-equivalent);
  * grammar/build/source-lane provenance never lives in the subject;
  * v1 is a versioned successor of the already-hashed v0 schema;
  * the parallel claim COMPOSES per-expression roots and never claims one
    multilingual state root.
These tests pin the design, not an emitted certificate.
"""
from __future__ import annotations

from lawvm.core.certificate_subject import (
    CERTIFICATE_SCHEMA_V0,
    CERTIFICATE_SCHEMA_V1,
    PARALLEL_CLAIM_SCHEMA,
    CertificateSubjectExpression,
    CertificateSubjectV1,
    ParallelClaimComposition,
)
from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.finland.language import (
    FinlandExpressionLanguage,
    finland_sid_to_work_ref,
)


def _sv_ref() -> LegalExpressionRef:
    work = finland_sid_to_work_ref("2012/688")
    return LegalExpressionRef(
        work=work,
        language=LanguageTag(value=FinlandExpressionLanguage.SV.value),
    )


def test_expression_id_is_derived_not_authored() -> None:
    ref = _sv_ref()
    subject_expression = CertificateSubjectExpression.from_expression_ref(ref)
    assert subject_expression.expression_id == "fi:act:688/2012@sv"
    assert subject_expression.expression_id == ref.derived_id()


def test_subject_expression_scoping() -> None:
    work = finland_sid_to_work_ref("2012/688")

    work_scoped = CertificateSubjectV1.from_work_ref(work)
    assert work_scoped.is_expression_scoped() is False
    assert work_scoped.expression is None

    expression_scoped = CertificateSubjectV1.from_work_ref(work, expression=_sv_ref())
    assert expression_scoped.is_expression_scoped() is True
    assert expression_scoped.expression is not None
    assert expression_scoped.expression.language.value == "sv"


def test_subject_never_carries_provenance() -> None:
    fields = {f for f in CertificateSubjectExpression.__dataclass_fields__}
    # Identity only: language + derived id. No grammar/build/source-lane fields.
    assert fields == {"language", "expression_id"}
    subject_fields = {f for f in CertificateSubjectV1.__dataclass_fields__}
    assert "provenance" not in subject_fields
    assert not any("profile" in f or "lane" in f for f in subject_fields)


def test_v1_is_versioned_successor() -> None:
    assert CERTIFICATE_SCHEMA_V0 == "lawvm.certificate.v0"
    assert CERTIFICATE_SCHEMA_V1 == "lawvm.certificate.v1"
    assert CERTIFICATE_SCHEMA_V1 != CERTIFICATE_SCHEMA_V0


def test_subject_requires_identity_fields() -> None:
    work = finland_sid_to_work_ref("2012/688")
    subject = CertificateSubjectV1.from_work_ref(work)
    assert subject.work_id == "fi:act:688/2012"
    assert subject.local_id == "688/2012"


def test_parallel_claim_composes_and_forbids_single_root() -> None:
    composition = ParallelClaimComposition(
        fi_expression_certificate="sha256:fi",
        sv_expression_certificate="sha256:sv",
        parallel_address_account="sha256:addr",
        parallel_effect_account="sha256:eff",
        parallel_residual_account="sha256:res",
    )
    assert composition.schema == PARALLEL_CLAIM_SCHEMA
    assert len(composition.components) == 5
    assert composition.has_multilingual_state_root is False, (
        "the parallel claim never pretends there is one multilingual state root"
    )
