# Certificate checker models

These modules preserve the independent v0.4.1 structural bundle checks as
test evidence. The tests cover synthetic controls and, when the local corpus
artifact is available, the real 482/2024 writer output. They are not production
certificate admission, and they do not establish source-instruction to
legal-operation entailment.

The real writer remains in `src/lawvm/tools/certificate_bundle.py`; its
`verify_bundle` routine checks writer consistency. The fixture checkers remain
separate implementations so tests can check committed artifacts and fault
cases independently of that writer self-check.

The package may use the production canonical JSON, hash, and root primitives.
It must not be imported by `src/` code or included in the production package.
