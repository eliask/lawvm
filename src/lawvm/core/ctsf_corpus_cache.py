"""Default-corpus memoization for the CTSF ``score_*_real_corpus`` scorers.

Every ``score_<jur>_real_corpus`` function is, by contract, a *pure deterministic*
projection of the frozen corpus bytes into a small ``{sid: {family: count}}`` typed-
residual set (see each scorer's docstring: "Deterministic given the frozen corpus
bytes"). The CTSF gate test suite calls each scorer 4–6 times per jurisdiction (a
determinism test alone calls it twice back-to-back), and every real call site invokes
it with **no argument** (the frozen default corpus). Each such call re-opens the
jurisdiction Farchive and re-runs the full per-anchor replay — the single dominant
memory (and time) cost of the ``tools_cli_debug`` shard, where a heavy corpus replay
(EE 12.6 GB / UK 5.8 GB / FI 5.9 GB archive) transiently peaks multiple GB of replay
IR.

``memoize_default_corpus`` caches ONLY the default (argument-less) call. A call that
passes an explicit ``sids``/``windows`` iterable bypasses the cache entirely and runs
the live replay, so parametrized/synthetic callers are unaffected. The cached object
is tiny (a nested count dict), so retaining it across the process costs a few KB while
collapsing N repeated multi-GB replays into ONE — the redundant replays (and their
transient IR peaks) simply never happen.

The decorator receives an explicit typed detacher for each result carrier. A
detached result is returned on every call so a caller that mutates a returned
projection cannot poison the shared cache; the result is byte-identical to a
fresh replay.
"""
import functools
from collections.abc import Callable, Mapping
from typing import ParamSpec, TypeVar

_Parameters = ParamSpec("_Parameters")
_Result = TypeVar("_Result")
_Detacher = Callable[[_Result], _Result]


def _is_default_call(args: tuple[object, ...], kwargs: Mapping[str, object]) -> bool:
    """True for the pure default call: no keyword overrides, no selector or ``None``."""

    return (not kwargs) and (not args or (len(args) == 1 and args[0] is None))


def _invoke(
    func: Callable[_Parameters, _Result],
    *args: _Parameters.args,
    **kwargs: _Parameters.kwargs,
) -> _Result:
    """Invoke a decorated scorer without retaining a delayed local closure."""

    return func(*args, **kwargs)


class _CacheMissing:
    """Private cache state distinct from a legitimate cached ``None``."""

    __slots__ = ()


_CACHE_MISSING = _CacheMissing()

# Each wrapper owns its result type.  The clear callbacks are the only shared
# state, so the cache never needs an untyped function→value heterogeneous map.
_CACHE_CLEARERS: list[Callable[[], None]] = []


def _require_cached_result(value: _Result | _CacheMissing) -> _Result:
    """Return a cached carrier or fail immediately on impossible cache state."""

    if isinstance(value, _CacheMissing):
        raise RuntimeError("memoized corpus result disappeared")
    return value

def memoize_default_corpus(
    *,
    detach: _Detacher[_Result],
) -> Callable[[Callable[_Parameters, _Result]], Callable[_Parameters, _Result]]:
    """Build a memoizer for one explicitly detachable result carrier.

    ``func`` must accept a single optional positional/keyword argument (the
    corpus selector, e.g. ``sids`` or ``windows``) that defaults to ``None``.
    The default (``None``/omitted) call is memoized; any explicit non-``None``
    selector bypasses the cache and calls ``func`` live. ``detach`` is part of
    the owner contract: it must explicitly reconstruct a caller-owned result
    from the typed cached carrier. There is no generic object copier at this
    semantic boundary.
    """

    def decorate(
        func: Callable[_Parameters, _Result],
    ) -> Callable[_Parameters, _Result]:
        cached_result: _Result | _CacheMissing = _CACHE_MISSING
        has_cached_result = False

        def clear_cache() -> None:
            nonlocal cached_result, has_cached_result
            cached_result = _CACHE_MISSING
            has_cached_result = False

        _CACHE_CLEARERS.append(clear_cache)

        @functools.wraps(func)
        def wrapper(*args: _Parameters.args, **kwargs: _Parameters.kwargs) -> _Result:
            nonlocal cached_result, has_cached_result

            # Only the pure default call (no positional selector, no keyword
            # overrides, or an explicit ``None`` selector) is memoized. Any
            # explicit argument — a corpus subset or an alternate ``data_dir``
            # — bypasses the cache and runs the live replay, preserving exact
            # call semantics.
            if not _is_default_call(args, kwargs):
                return _invoke(func, *args, **kwargs)
            if not has_cached_result:
                fresh_result = _invoke(func, *args, **kwargs)
                cached_result = fresh_result
                has_cached_result = True
            return detach(_require_cached_result(cached_result))

        return wrapper

    return decorate


def detach_count_score(
    result: dict[str, dict[str, int]],
) -> dict[str, dict[str, int]]:
    """Reconstruct the mutable count-map projection owned by CTSF scorers."""

    if type(result) is not dict:
        raise TypeError("CTSF score result must be exactly a dict")
    detached: dict[str, dict[str, int]] = {}
    for statute_id, families in result.items():
        if type(statute_id) is not str or type(families) is not dict:
            raise TypeError("CTSF score result has a non-canonical count-map shape")
        detached_families: dict[str, int] = {}
        for family, count in families.items():
            if type(family) is not str or type(count) is not int:
                raise TypeError("CTSF score result has a non-canonical count entry")
            detached_families[family] = count
        detached[statute_id] = detached_families
    return detached


def clear_all_corpus_caches() -> None:
    """Drop every memoized default-corpus result (forces a cold replay next call)."""
    for clear_cache in _CACHE_CLEARERS:
        clear_cache()
