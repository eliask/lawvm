"""Typed dotted provision coordinates in Finnish enacting clauses.

Finlex sources occasionally name a nested provision as ``3.3.2. kohta``
instead of spelling out the ``momentti``/``kohta``/``alakohta`` chain.  The
coordinate is surface syntax, not a legal address: its meaning is admitted
only when the source IR supplies one unique structural witness.

This small carrier keeps the parser from treating a dotted coordinate as an
untyped free-text descriptor while deliberately withholding replay authority.
"""

from __future__ import annotations

from dataclasses import dataclass


DOTTED_SOURCE_PROOF_RULE_ID = "fi.johtolause.dotted_subprovision_source_proof.v1"


@dataclass(frozen=True, slots=True)
class DottedProvisionCoordinate:
    """A source-written dotted numeric coordinate (at least two components)."""

    parts: tuple[int, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.parts)
        if len(normalized) < 2:
            raise ValueError("dotted provision coordinates need at least two components")
        if any(type(part) is not int or part < 1 for part in normalized):
            raise ValueError("dotted provision coordinate parts must be positive integers")
        object.__setattr__(self, "parts", normalized)

    @property
    def text(self) -> str:
        """Return the canonical source spelling without a trailing full stop."""

        return ".".join(str(part) for part in self.parts)

    def __str__(self) -> str:
        return self.text
