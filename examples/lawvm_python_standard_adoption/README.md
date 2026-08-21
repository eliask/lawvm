# Example: targeting LawVM Python Standard 0.9

This tiny package is the **external dry-run** required before 1.0 ratification:
it shows how a non-LawVM project can declare a conformance claim using only
the public notes suite — without reading `AGENTS.md`, `CLAUDE.md`, or
.

It does **not** claim strict conformance. It **targets** edition 0.9.

## Documents used

From the LawVM notes tree (repository root):

- `notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`
- `notes/LAWVM_PYTHON_CONFORMANCE.md`
- `notes/LAWVM_PYTHON_RATIONALE.md` (informative)
- `tests/data/lawvm_python_rule_index.json` (machine index)

LawVM-only application detail lives in
`notes/LAWVM_PYTHON_REFERENCE_PROFILE.md` and is **not** required to write the
claim record below.

## Claim

See `conformance.toml`:

```text
Targets LawVM Python Standard 0.9
scope: examples/lawvm_python_standard_adoption/toy_package/**
```

## Run

From the LawVM repository root:

```bash
uv run pytest examples/lawvm_python_standard_adoption -q
```

## Nonclaims

- Not a second language owner.
- Not proof that LawVM itself conforms.
- Not replay, publication, or schema authority.
