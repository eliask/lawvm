# LawVM Certificate Subject Extension — Expression-Aware v1 (DESIGN)

> Status: **design only** (QA3 §9 A7). The subject extension is designed now;
> implementation waits until the first public expression-specific claim (P4 or
> the first parallel claim packet). `lawvm.certificate.v0` is UNCHANGED and
> still hashable; nothing in this note alters an already-hashed schema.
>
> Binding rule this note implements: **do not modify an already-hashed schema
> silently — use a versioned successor.** The v1 design is a successor schema,
> never a silent mutation of v0.

## 1. Why an expression subject

A v0 certificate is work-scoped:

```json
{
  "schema": "lawvm.certificate.v0",
  "subject": {
    "jurisdiction": "fi",
    "work_id": "fi:act:688/2012",
    "work_kind": "normative_act",
    "local_id": "688/2012"
  },
  "profile_id": "fi.strict.current",
  "source_bundle_id": "sha256:..."
}
```

The bilingual program must be able to claim a fact about ONE expression of a
work (e.g. the Swedish expression of 2012/688) without implying the same fact
about the Finnish expression. That requires an expression-scoped subject.
QA3 §2.1: expression identity = **work identity + language**, and nothing else.

## 2. The v1 subject extension

`lawvm.certificate.v1` adds one OPTIONAL block to `subject`:

```json
{
  "schema": "lawvm.certificate.v1",
  "subject": {
    "jurisdiction": "fi",
    "work_id": "fi:act:688/2012",
    "work_kind": "normative_act",
    "local_id": "688/2012",
    "expression": {
      "language": "sv",
      "expression_id": "fi:act:688/2012@sv"
    }
  },
  "profile_id": "fi.strict.current",
  "interpretation_policy_id": "lawvm.fi.default.v1",
  "source_bundle_id": "sha256:...",
  "provenance": {
    "language_grammar_profile": "fi.akn.sv.v0",
    "language_build_profile": "fi.expression.sv.v0",
    "source_language_lane": "swe"
  }
}
```

Rules:

1. **`subject.expression` is OPTIONAL.** Absent = work-scoped (identical
   semantics to a v0 subject). Present = every certificate assertion (residue
   accounting, status algebra, scope intersection) is scoped to that expression.
2. **`expression.expression_id` is derived, never authored.** It is
   `<work.canonical_id>@<language>` via the core
   `LegalExpressionRef.derived_id()` codec (`fi:act:688/2012@sv`). The archived
   Finlex SID (`2012/688`) and Finlex language codes (`fin`/`swe`) are
   locator/lane values and never enter the expression identity.
3. **Language grammar/build profile belongs in `provenance`, never in
   `expression`.** The Swedish expression is the same legal expression whether
   LawVM parses it with grammar profile A or B. `expression` carries only
   identity; how it was built is provenance.
4. **v1 is a versioned successor.** The envelope `schema` value changes to
   `lawvm.certificate.v1`; the v0 envelope shape and hash domain are untouched.
   A bundle emits exactly one schema version, never both.
5. **`expression` must not carry legal-state or projection facts.** No
   address, no PIT version tag, no state root. Those live in leaves and
   accounts, exactly as in v0.

## 3. Parallel claim composition (design target)

The eventual bilingual claim composes — it does NOT pretend there is one
multilingual state root (QA3 §9 A7):

```json
{
  "schema": "lawvm.parallel_claim.v0",
  "fi_expression_certificate": "sha256:<fi v1 expression certificate root>",
  "sv_expression_certificate": "sha256:<sv v1 expression certificate root>",
  "parallel_address_account":  "sha256:<parallel address account root>",
  "parallel_effect_account":   "sha256:<parallel effect account root>",
  "parallel_residual_account": "sha256:<parallel residual account root>"
}
```

Each component is a separately-hashable, separately-checkable artifact. The
parallel claim is a composition envelope over them — it adds no state of its
own. This is the target; no implementation is attempted here.

## 4. Verification surface

The design is pinned by a machine-checkable core carrier
(`lawvm.core.certificate_subject`) and its tests:

- `CertificateSubjectExpression.from_expression_ref` derives `expression_id`
  exactly as `LegalExpressionRef.derived_id()` does (no authored identity).
- a subject with `expression` set reports `is_expression_scoped() == True`; a
  subject without it reports `False` (work-scoped, v0-equivalent).
- the v1 schema constant differs from `lawvm.certificate.v0` (versioned
  successor, never a silent mutation).
- the subject carrier has NO grammar/build/source-lane fields (provenance is a
  separate design block).
- the parallel-claim composition carrier enumerates the five component roots
  and forbids a shared multilingual state root claim.

These tests pin the design CONTRACT, not an emitted certificate; the emitter is
out of scope until the first expression-specific claim.
