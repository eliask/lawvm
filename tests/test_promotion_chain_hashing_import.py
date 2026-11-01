"""Hashing import must not eagerly load transition-account validation.

The package initializer still re-exports names that in-repo code imports from
``lawvm.core.promotion_chain_carriers``, including ``mint_execution_permit``.
That mint import stays eager: PY-100 forbids a module ``__getattr__`` map.
``transition_account`` and ``transition_account_validation`` have no such
barrel callers, so they stay loadable as submodules and stay out of this import.
"""

from __future__ import annotations

import json
import subprocess
import sys

_TRANSITION_ACCOUNT_MODULES = (
    "lawvm.core.promotion_chain_carriers.transition_account",
    "lawvm.core.promotion_chain_carriers.transition_account_reconstruction",
    "lawvm.core.promotion_chain_carriers.transition_account_validation",
)

_PROBE = r"""
import json
import sys

import lawvm.core.promotion_chain_carriers.hashing as hashing

loaded = sorted(
    name
    for name in sys.modules
    if name == "lawvm.core" or name.startswith("lawvm.core.")
)
digest = hashing.canonical_json_hash({"probe": 1})
from lawvm.core.promotion_chain_carriers import (
    mint_execution_permit,
    transition_account_validation,
)

print(json.dumps({
    "count": len(loaded),
    "loaded": loaded,
    "digest": digest,
    "mint_loaded_before_explicit_import": (
        "lawvm.core.promotion_chain_carriers.mint" in loaded
    ),
    "transition_validation_loaded_on_demand": (
        transition_account_validation.preflight_transition_account_inputs
        is not None
        and mint_execution_permit is not None
    ),
}))
"""


def test_hashing_import_skips_transition_account_validation() -> None:
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    loaded = payload["loaded"]
    present = [name for name in _TRANSITION_ACCOUNT_MODULES if name in loaded]
    assert present == [], (
        f"hashing import loaded {payload['count']} lawvm.core modules, including {present}; loaded={loaded}"
    )
    assert payload["digest"].startswith("sha256:")
    assert payload["mint_loaded_before_explicit_import"] is True
    assert payload["transition_validation_loaded_on_demand"] is True
    assert payload["count"] < 59, loaded
