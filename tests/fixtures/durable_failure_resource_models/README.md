# Durable failure and resource budget evidence model

This package is test-only evidence owned by
`tests/test_durable_op_failure_and_resource_budget.py`. It is not installed,
imported by production code, or a compatibility surface.

The carriers preserve the tested shapes and supplied-input calculations. A
recovery procedure is a recorded label; it is not executed I/O. Supplied
resource counters are not measured acquisition. Supplied roots are not
qualified relations. No model record authorizes replay or legal-state mutation.

The fixed expectations cover all eleven hash domains: `durable_op_attempt`,
`durable_op_failure_account`, `durable_op_failure_residual`,
`durable_op_idempotency`, `durable_op_recovery`, `stage_durable_write_subject`,
`stage_durable_write_operation`, `resource_budget`, `ingress_account`,
`ingress_member`, and `budget_exhaustion`.

The derivation uses only the existing substrate encoding profile. Canonical
JSON is emitted with UTF-8, sorted object keys, compact separators, and
`ensure_ascii=False`; non-ASCII BMP code points are then escaped as lowercase
`\uXXXX`, while astral code points remain literal UTF-8. A root is `sha256:`
plus SHA-256 of `b"lawvm:" + UTF8(domain) + NUL + canonical_json_bytes(value)`.
The committed `golden_expectations.json` contains literal expected values;
tests do not regenerate them from either model encoder.

The independent controls preserve the model's retry and resource behavior,
including unknown side effects, ordered residuals, rejection counter freeze,
retained rejected members, partial-block reopening, and refusal to complete
while any exhaustion remains. These checks do not claim a production adopter,
persistent decoder, or actual I/O owner.
