"""UK re-export shim for the shared probe-adjudication harness.

WHY THIS IS NOW A SHIM (§2.3, §2.6)
This harness was born here, UK-local, as the extracted base for the UK's 9
fold-exit dormant-checker probes. The per-op mutation-boundary projector then
landed the SAME ``CompileAdjudication`` envelope a THIRD time across frontends
(UK migrated onto it; NO and SE hand-built the byte-identical shape). Per §2.6
(rule-of-three) and §2.3 (an idiom proven across frontends leaves the frontend),
the harness moved to its jurisdiction-neutral home,
:mod:`lawvm.core.probe_adjudication`.

This module stays as a thin re-export so the UK's existing ~9 fold-exit probe
modules + the UK boundary projector keep importing
``from lawvm.uk_legislation.probe_base import ...`` UNCHANGED (minimal blast
radius). The real implementation — :class:`ProbeSpec`, :func:`probe_env_enabled`,
:func:`make_probe_skip_adjudication`, :func:`make_probe_observed_adjudication`,
:func:`detail_mapping_to_json_safe_dict` — lives in
:mod:`lawvm.core.probe_adjudication`. NEW probe consumers (in any frontend)
should import from the core module directly.
"""
from __future__ import annotations

from dataclasses import replace as dc_replace
from typing import Any
from collections.abc import Mapping

from lawvm.core.probe_adjudication import (
    ProbeSpec,
    detail_mapping_to_json_safe_dict,
    make_probe_observed_adjudication as _core_make_probe_observed_adjudication,
    make_probe_skip_adjudication as _core_make_probe_skip_adjudication,
    probe_env_enabled as _core_probe_env_enabled,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.phase_discipline import (
    UK_PHASE_REPLAY_INVARIANTS,
)
from lawvm.uk_legislation.strict_fold_exit_gate import (
    UK_STRICT_FOLD_EXIT_PROBE_FLAGS,
)


def probe_env_enabled(env_flag: str) -> bool:
    """Honor an explicit flag or the named UK strict dossier profile.

    The shared core helper remains environment-only. This UK shim adds the
    profile-owned probe lane without mutating process environment or granting
    replay authority.
    """

    if _core_probe_env_enabled(env_flag):
        return True
    if env_flag not in UK_STRICT_FOLD_EXIT_PROBE_FLAGS:
        return False
    from lawvm.uk_legislation.strict_profile import active_uk_strict_profile

    profile = active_uk_strict_profile()
    return bool(profile is not None and profile.enforces_uk_fold_exit_dossier)


def _stamp_uk_probe_owner_phase(
    adjudication: CompileAdjudication,
) -> CompileAdjudication:
    """Attach the UK phase owner to a core probe envelope.

    The shared core factory intentionally knows only the emission phase
    (``replay_products`` or an apply-site override).  UK probes are owned by
    the replay-invariant phase, so the jurisdiction shim records that
    classification at the UK waist instead of making downstream reports
    infer it from kind/phase strings.  This is evidence-only and never grants
    replay authority.
    """

    detail: dict[str, Any] = dict(adjudication.detail)
    detail.setdefault("owner_phase", UK_PHASE_REPLAY_INVARIANTS)
    return dc_replace(adjudication, detail=detail)


def make_probe_skip_adjudication(
    spec: ProbeSpec,
    *,
    statute_id: str,
    reason: str,
    op_id: str = "",
) -> CompileAdjudication:
    """Build a UK probe-skip envelope with an explicit phase owner."""

    return _stamp_uk_probe_owner_phase(
        _core_make_probe_skip_adjudication(
            spec,
            statute_id=statute_id,
            reason=reason,
            op_id=op_id,
        )
    )


def make_probe_observed_adjudication(
    spec: ProbeSpec,
    *,
    statute_id: str,
    message: str,
    extra_detail: Mapping[str, Any] | None = None,
    op_id: str = "",
    phase: str = "replay_products",
    blocking: bool = False,
) -> CompileAdjudication:
    """Build a UK probe observation with an explicit phase owner."""

    return _stamp_uk_probe_owner_phase(
        _core_make_probe_observed_adjudication(
            spec,
            statute_id=statute_id,
            message=message,
            extra_detail=extra_detail,
            op_id=op_id,
            phase=phase,
            blocking=blocking,
        )
    )

__all__ = [
    "ProbeSpec",
    "probe_env_enabled",
    "make_probe_skip_adjudication",
    "make_probe_observed_adjudication",
    "detail_mapping_to_json_safe_dict",
]
