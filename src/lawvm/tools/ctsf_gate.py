"""CTSF PRIMARY gate facade — re-exports core checker + jurisdiction corpora."""

from lawvm.core.ctsf_gate import *  # noqa: F403
from lawvm.core.ctsf_gate import _repo_root  # noqa: F401
from lawvm.tools.ctsf_gate_corpus import *  # noqa: F403
from lawvm.tools.ctsf_gate_corpus import (
    _eu_baseline_payload,  # noqa: F401 — re-exported for CTSF tests
    main,
)

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
