"""Seeded CrossHair / Z3 witnesses for LAWVM-PY-CONTRACT-1 acceptance.

These are deliberate broken obligations used only to prove the verifier lane
can find violations. They are not production semantic code.
"""

from __future__ import annotations


def seeded_crosshair_hash_length_bug(text: str) -> None:
    """Seeded POST_FAIL: claims every hash is length 32 (false for sha256)."""
    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import IRNodeKind

    node = IRNode(kind=IRNodeKind.CONTENT, text=text)
    digest = irnode_content_hash(node)
    assert len(digest) == 32


def seeded_z3_population_duplicate_unsat() -> bool:
    """Return True when forcing duplicate keys contradicts Distinct."""
    from z3 import Distinct, Ints, Solver, sat

    a, b = Ints("a b")
    s = Solver()
    s.add(Distinct(a, b))
    s.add(a == b)
    return s.check() != sat
