"""Per-boundary deduplication for the immutable Finland pilot proof graph.

The pilot carriers form a shared directed acyclic graph.  Their public
``recompute_validation`` methods must recheck live fields on every new boundary
call, including after hostile ``object.__setattr__`` tampering.  Within one such
call, however, validating the same exact immutable object through every parent
edge adds no evidence and previously caused an exponential traversal.

This module keeps only traversal-local results in a ``ContextVar``. The cache
is discarded when the outermost decorated validation returns, so no result
survives to authorize a later call. Decorated validators must remain pure,
synchronous recomputations: a traversal may not span an ``await``, task spawn,
or callback into mutable application code.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from functools import wraps
from typing import ParamSpec, TypeVar, cast
from collections.abc import Callable

_Carrier = TypeVar("_Carrier")
_Result = TypeVar("_Result")
_Params = ParamSpec("_Params")


@dataclass(slots=True)
class _ValidationTraversal:
    active: dict[tuple[int, int], tuple[object, object]] = field(
        default_factory=dict
    )
    completed: dict[
        tuple[int, int],
        tuple[object, object, object],
    ] = field(default_factory=dict)


_ACTIVE_TRAVERSAL: ContextVar[_ValidationTraversal | None] = ContextVar(
    "lawvm_fi_pilot_validation_traversal",
    default=None,
)


def deduplicate_nested_validation(
    validator: Callable[[_Carrier], _Result],
) -> Callable[[_Carrier], _Result]:
    """Validate one object identity once per outer validation traversal.

    A new top-level invocation always executes ``validator``. Nested calls for
    an already-completed exact object return that invocation's result. A cycle
    is rejected instead of being treated as successful validation.
    """

    @wraps(validator)
    def wrapped(carrier: _Carrier) -> _Result:
        traversal = _ACTIVE_TRAVERSAL.get()
        reset_token: Token[_ValidationTraversal | None] | None = None
        if traversal is None:
            traversal = _ValidationTraversal()
            reset_token = _ACTIVE_TRAVERSAL.set(traversal)

        identity = (id(validator), id(carrier))
        completed = traversal.completed.get(identity)
        if (
            completed is not None
            and completed[0] is validator
            and completed[1] is carrier
        ):
            return cast(_Result, completed[2])
        active = traversal.active.get(identity)
        if (
            active is not None
            and active[0] is validator
            and active[1] is carrier
        ):
            raise ValueError("cyclic Finland pilot validation graph")

        traversal.active[identity] = (validator, carrier)
        try:
            result = validator(carrier)
            traversal.completed[identity] = (validator, carrier, result)
            return result
        finally:
            traversal.active.pop(identity, None)
            if reset_token is not None:
                _ACTIVE_TRAVERSAL.reset(reset_token)

    return wrapped


def validation_traversal_boundary(
    function: Callable[_Params, _Result],
) -> Callable[_Params, _Result]:
    """Share nested validation only across one pure synchronous function."""

    @wraps(function)
    def wrapped(
        *args: _Params.args,
        **kwargs: _Params.kwargs,
    ) -> _Result:
        traversal = _ACTIVE_TRAVERSAL.get()
        if traversal is not None:
            return function(*args, **kwargs)
        token = _ACTIVE_TRAVERSAL.set(_ValidationTraversal())
        try:
            return function(*args, **kwargs)
        finally:
            _ACTIVE_TRAVERSAL.reset(token)

    return wrapped
