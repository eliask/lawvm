"""Reserve one large interpreter data-stack chunk under a long-running call.

CPython (3.11+) stores Python frames in per-thread "data stack" chunks. A
chunk is 16 KiB. When a frame does not fit in the space left in the current
chunk, ``_PyThreadState_PushFrame`` maps a new chunk; when the first frame of
that chunk returns, ``_PyThreadState_PopFrame`` unmaps it again. There is no
hysteresis, so recursion that oscillates across a 16 KiB boundary maps and
unmaps a chunk on every crossing. Replay does exactly that: one
``lawvm reconcile 2009/1599 ...`` made about 3.0M ``mmap`` plus 3.0M
``munmap`` calls (all of 16384 bytes) and spent about a third of its wall time
in the kernel.

A new chunk is at least 16 KiB and is doubled until the requested frame fits.
So a frame whose code object declares a large ``co_stacksize`` gets a chunk
of at least that size, and every frame pushed while it is live lands in the
remainder of that chunk. The outermost reserved frame is the chunk's first
frame, so the chunk is unmapped only when the whole call finishes. The
evaluation stack of the reserved frame is never used beyond what the tiny
wrapper body needs; ``co_stacksize`` here only sizes the frame, and the pages
are mapped lazily by the kernel, so the reservation costs virtual address
space, not resident memory.

Effect measured on this tree: an oscillating-recursion microbenchmark drops
from 20,000+ ``mmap`` calls and 40,000 minor faults to a constant handful, and
the ``lawvm reconcile 2009/1599`` run drops from 3.06M mmap + 3.06M munmap
calls to 592 + 345 with byte-identical output. 4 MiB held every real frame
of that run; the recursion limit (1000 Python frames) bounds the rest.

Safety: this is stack placement only. No Python object, result, exception,
recursion-limit behaviour or legal state depends on where a frame lives.
Frames that do not fit in the reservation (more than ``RESERVED_STACK_BYTES``
of nested frames) simply fall back to ordinary 16 KiB chunks, as before. The
reservation is per thread (the chunk belongs to the thread that runs the
call). On a future CPython that keeps a spare chunk or otherwise stops
thrashing, the reservation is inert: it only enlarges the first chunk.

One cost: if something asks for a frame object of the reserved frame (an
exception traceback passing through it, ``sys._getframe`` walking past it),
CPython allocates ``co_nlocalsplus + co_stacksize`` slots for it, so that
object is about ``RESERVED_STACK_BYTES`` large. It happens at most once per
reserved call and is released with the traceback.
"""

from __future__ import annotations

import types
from collections.abc import Callable

RESERVED_STACK_BYTES = 4 * 1024 * 1024
_SLOT_BYTES = 8


def _call(fn: Callable[..., object], args: tuple[object, ...], kwargs: dict[str, object]) -> object:
    return fn(*args, **kwargs)


_reserved_call = types.FunctionType(
    _call.__code__.replace(co_stacksize=RESERVED_STACK_BYTES // _SLOT_BYTES),
    _call.__globals__,
    "_reserved_call",
)


def run_with_reserved_frame_stack[**P, R](fn: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """Call ``fn(*args, **kwargs)`` under a frame that reserves the data stack.

    Returns what ``fn`` returns and propagates what it raises, unchanged.
    """
    return _reserved_call(fn, args, kwargs)  # type: ignore[return-value]


def cli_main() -> None:
    """Console-script entry point: ``lawvm.tools.cli.main`` under the reservation."""
    from lawvm.tools.cli import main

    run_with_reserved_frame_stack(main)
