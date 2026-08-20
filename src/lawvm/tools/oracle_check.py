"""lawvm oracle-check — classify divergences as replay bugs vs oracle issues (CLI shim)."""
from lawvm.finland.oracle_classify_impl import *  # noqa: F403
from lawvm.finland.oracle_classify_impl import main

__all__ = [
    "ClassifyResult",
    "_classify_statute",
    "_classify_statute_sync",
    "_lookup_blame_op_for_classify_result",
    "main",
]
