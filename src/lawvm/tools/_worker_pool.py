"""Backward-compatible re-export of :mod:`lawvm.substrate.worker_pool`."""
from lawvm.substrate.worker_pool import managed_executor, open_farchive_immutable

__all__ = ["managed_executor", "open_farchive_immutable"]
