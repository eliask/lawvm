"""Re-export of the canonical prompt fingerprint (owned in ``lawvm.core``).

Boundary/tooling callers may keep this path; semantic modules must import
:mod:`lawvm.core.prompt_fingerprint` directly.
"""

from lawvm.core.prompt_fingerprint import prompt_fingerprint

__all__ = ["prompt_fingerprint"]
