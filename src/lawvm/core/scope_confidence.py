"""Typed ``ScopeConfidence`` carrier contract for the ``LegalOperation`` boundary.

``ScopeConfidence`` is the typed contract for the frontend-owned rider stored on
``LegalOperation.scope_confidence`` (formerly ``Any``). Core stores the carrier
but does NOT interpret jurisdiction-local fields (AGENTS.md §2.3 "core does not
interpret frontend-local values"). Promoting the field from ``Any`` to
``Optional[ScopeConfidence]`` makes bare-string smuggling a type error at the
core semantic boundary (AGENTS.md §1.9 — typed carriers over dynamic shape),
which is the §1.10 fail-loud endpoint: a frontend that hands a free-form
string to ``LegalOperation.scope_confidence`` raises
``UnregisteredScopeConfidence`` instead of silently cohabiting with the typed
dataclass instances another frontend already writes.

The contract is nominal and requires an explicit ownership-detachment method.
It gates the ``LegalOperation`` boundary against arbitrary objects as well as
bare ``str`` values without imposing a one-shape-fits-all dataclass layout:
each frontend keeps its own ``ScopeConfidence``/``NOScopeConfidence``/...
dataclass with the jurisdiction-local fields it already carries, explicitly
inherits this base, and reconstructs its own fields for durable capture. The
AST scan in ``tests/test_scope_confidence_contract.py`` verifies producer-set
== implementer-set. Frontends SHOULD also surface
the AGENTS.md §2.2 ``rung_id`` vocabulary (``explicit_source``,
``explicit_source_with_context``, ``inferred_from_group``,
``inferred_from_payload``, ``inferred_from_live_unique``, ``fallback``) for
cross-jurisdiction comparability, but core does not branch on that value
today — anything a frontend needs core to act on must cross its own typed
waist, not ride on this opaque carrier.

Mirrors the ``coerce_recovery_kind`` / ``coerce_quirks_disposition`` precedent
(AGENTS.md §1.10 fail-loud, AGENTS.md §2.1 stable rule ID). Unlike those, this
is a nominal opaque-carrier contract, not a closed ``StrEnum``: core checks
membership and invokes ownership detachment but does not interpret the
frontend-local payload.
"""

from abc import ABC, abstractmethod
from typing import Self

from lawvm.substrate.canonical_json import JsonValue


class ScopeConfidence(ABC):
    """Nominal contract for the frontend-owned ``scope_confidence`` rider.

    Stored on ``LegalOperation.scope_confidence``. Core does NOT interpret
    jurisdiction-local fields; the contract is a typed boundary so arbitrary
    object and bare-string smuggling fail loud at ``LegalOperation.__post_init__``.

    Inheriting this base explicitly:
      * prevents an arbitrary object from crossing the semantic waist,
      * requires the frontend owner to detach its jurisdiction-local fields
        and project every one of them exactly for custody commitment, and
      * registers the frontend dataclass in the AST-scan parity
        check (``tests/test_scope_confidence_contract.py``), keeping the
        producer set (frontend dataclasses that emit instances) equal to the
        contract-implementer set (frontend dataclasses that inherit).

    Frontends SHOULD additionally expose a ``rung_id`` property emitting the
    AGENTS.md §2.2 vocabulary so a future core consumer can read a stable
    cross-jurisdiction ladder value; core does not branch on it today.
    """

    __slots__ = ()

    @abstractmethod
    def detached_scope_confidence(self) -> Self:
        """Return a newly owned carrier of the same frontend-specific type."""

        raise NotImplementedError

    @abstractmethod
    def custody_projection(self) -> JsonValue:
        """Return the exact JSON value of every frontend-local field.

        Core commits this value into original-custody roots without
        interpreting it; two carriers that differ in any field must project
        differently. The projection is evidence footing, never replay authority.
        """

        raise NotImplementedError


class UnregisteredScopeConfidence(TypeError):
    """A ``LegalOperation.scope_confidence`` value is not a typed instance.

    Raised at the ``LegalOperation.__post_init__`` boundary instead of silently
    accepting a bare string alongside a frontend's typed ``ScopeConfidence``
    dataclass. The fix is always "construct a frontend-local ``ScopeConfidence``
    dataclass (inheriting ``lawvm.core.scope_confidence.ScopeConfidence``) and
    pass that instance instead of a free-form string" — keeping the
    ``LegalOperation.scope_confidence`` waist typed (AGENTS.md §1.9) and the
    §1.10 fail-loud contract intact.
    """

    def __init__(self, value: ScopeConfidence | str | None) -> None:
        self.value = value
        super().__init__(
            f"LegalOperation.scope_confidence must be a registered ScopeConfidence "
            f"instance, got {type(value).__name__}: {value!r}; construct a "
            f"frontend-local ScopeConfidence dataclass inheriting and implementing "
            f"lawvm.core.scope_confidence.ScopeConfidence"
        )


def coerce_scope_confidence(value: ScopeConfidence | str | None) -> ScopeConfidence | None:
    """Coerce a stored value to a typed ``ScopeConfidence`` instance, failing loud.

    Used at the ``LegalOperation.__post_init__`` boundary (the semantic core
    waist) so a bare ``str`` cannot ride alongside a frontend's typed
    ``ScopeConfidence`` dataclass. A non-``None`` string is always a
    registration gap, never a silent fallback: raise
    ``UnregisteredScopeConfidence``. ``None`` is the legitimate "no witness"
    sentinel and is passed through unchanged.

    A non-``None`` value must nominally inherit the core contract. Core does
    NOT inspect jurisdiction-local fields here (AGENTS.md §2.3); its only
    obligations are membership and, at durable capture, invoking the
    frontend-owned detachment method.
    """
    if value is None:
        return None
    if isinstance(value, str):
        raise UnregisteredScopeConfidence(value)
    # ``ABC.register`` deliberately cannot grant semantic membership.  A
    # third-party class may be virtually registered with this ABC while being
    # unrelated in its nominal MRO and lacking the required detachment owner.
    # Inspect the concrete MRO instead of ``isinstance`` so registration is
    # explicit, local, and order-independent.
    if ScopeConfidence not in type(value).__mro__:
        raise UnregisteredScopeConfidence(value)
    return value


__all__ = [
    "ScopeConfidence",
    "UnregisteredScopeConfidence",
    "coerce_scope_confidence",
]
