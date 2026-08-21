#!/usr/bin/env python3
"""Bounded semantic-effect subprocess runner (detect-only; not a sandbox).

Pro 20a §9 / TASK-027 depth step: execute a small pure semantic call under
``PYTHONHASHSEED`` variants and/or ``python -O``, optionally observing
``sys.audit`` events during the *invocation* phase (after import/setup).

Non-authority / non-sandbox:
- Audit hooks record and (optionally) flag a *minimal* forbid set for accidental
  effects in controlled LawVM tests. Python documents that audit hooks are not
  a security sandbox; this runner does not claim otherwise.
- Full Pro 20a forbid list (FS open closed-set, dynamic import closed-set,
  chdir, subprocess, observer-failure injection, env/time/random patches) is
  **BLOCKED** follow-up — not claimed closed here.
- Evidence only: does not grant replay or publication authority.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Events recorded during the semantic invocation phase (detect-only ledger).
_OBSERVED_AUDIT_EVENTS = frozenset(
    {
        "open",
        "socket.connect",
        "socket.bind",
        "import",
        "os.system",
        "subprocess.Popen",
    }
)

# Minimal forbid set applied *only* during invocation. Anything beyond this
# (closed import/open sets, chdir, etc.) is BLOCKED follow-up.
MINIMAL_FORBIDDEN_DURING_INVOCATION = frozenset(
    {
        "socket.connect",
        "socket.bind",
        "os.system",
        "subprocess.Popen",
    }
)

_CHILD_PROBE = r"""
import json
import sys

# --- setup phase (imports allowed; not under forbid) ---
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_hash,
    detail_commitment,
)
from lawvm.core.tree_ops import _norm

_events = []
_in_invocation = False
_observe = __AUDIT_OBSERVE__

def _safe_arg(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, bytes):
        return {"bytes_hex": value[:64].hex(), "truncated": len(value) > 64}
    if isinstance(value, tuple):
        return [_safe_arg(item) for item in value[:8]]
    return type(value).__name__

def _hook(event, args):
    if not _in_invocation or not _observe:
        return
    if event not in __OBSERVED_EVENTS__:
        return
    _events.append({"event": event, "args": [_safe_arg(a) for a in args[:6]]})

if _observe:
    sys.addaudithook(_hook)

payload = {
    "b": 2,
    "a": [True, None, "x"],
    "nested": {"z": 1, "y": 0},
}
detail = {"b": 2, "a": "x", "nested": "z"}

# --- invocation phase ---
_in_invocation = True
result = {
    "canonical": canonical_json_hash(payload),
    "detail": detail_commitment("effect_audit_subprocess", detail),
    "norm": _norm("§ 12 a"),
    "debug": __debug__,
}
_in_invocation = False

print(
    json.dumps(
        {
            "payload": result,
            "audit_events": _events,
        },
        sort_keys=True,
    )
)
"""


@dataclass(frozen=True, slots=True)
class AuditEventRecord:
    event: str
    args: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class SubprocessProbeResult:
    label: str
    hash_seed: str | None
    optimize: bool
    returncode: int
    payload: dict[str, object]
    audit_events: tuple[AuditEventRecord, ...]
    forbidden_hits: tuple[AuditEventRecord, ...]
    stdout: str = ""
    stderr: str = ""


_DEFAULT_NONCLAIMS: tuple[str, ...] = (
    "not_a_security_sandbox",
    "not_effect_audit_completeness",
    "full_forbid_list_blocked_followup",
)


@dataclass(frozen=True, slots=True)
class SubprocessParityReport:
    """Cross-variant parity + optional audit ledger for one pure semantic probe."""

    probes: tuple[SubprocessProbeResult, ...]
    payloads_agree: bool
    forbidden_hits_total: int
    observed_event_kinds: tuple[str, ...]
    nonclaims: tuple[str, ...] = _DEFAULT_NONCLAIMS

    def to_jsonable(self) -> dict[str, object]:
        return {
            "payloads_agree": self.payloads_agree,
            "forbidden_hits_total": self.forbidden_hits_total,
            "observed_event_kinds": list(self.observed_event_kinds),
            "nonclaims": list(self.nonclaims),
            "probes": [
                {
                    "label": probe.label,
                    "hash_seed": probe.hash_seed,
                    "optimize": probe.optimize,
                    "returncode": probe.returncode,
                    "payload": probe.payload,
                    "audit_event_count": len(probe.audit_events),
                    "forbidden_hit_count": len(probe.forbidden_hits),
                    "forbidden_events": [hit.event for hit in probe.forbidden_hits],
                }
                for probe in self.probes
            ],
        }


class SemanticEffectSubprocessError(RuntimeError):
    """Raised when a probe subprocess fails or parity/forbid checks fail."""


def _child_probe_source(*, observe_audit: bool) -> str:
    observed = ", ".join(repr(event) for event in sorted(_OBSERVED_AUDIT_EVENTS))
    return (
        _CHILD_PROBE.replace("__AUDIT_OBSERVE__", "True" if observe_audit else "False").replace(
            "__OBSERVED_EVENTS__", f"{{{observed}}}"
        )
    )


def _child_env(
    repo_root: Path,
    *,
    hash_seed: str | None,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    env = dict(base_env if base_env is not None else os.environ)
    if hash_seed is not None:
        env["PYTHONHASHSEED"] = hash_seed
    src = str((repo_root / "src").resolve())
    existing = env.get("PYTHONPATH", "")
    parts = [part for part in existing.split(os.pathsep) if part]
    if src not in parts:
        env["PYTHONPATH"] = src + (os.pathsep + existing if existing else "")
    return env


def _parse_audit_events(raw: Sequence[Any]) -> tuple[AuditEventRecord, ...]:
    records: list[AuditEventRecord] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        event = item.get("event")
        if not isinstance(event, str):
            continue
        args_raw = item.get("args", [])
        if isinstance(args_raw, list):
            args: tuple[object, ...] = tuple(args_raw)
        else:
            args = ()
        records.append(AuditEventRecord(event=event, args=args))
    return tuple(records)


def _forbidden_hits(
    events: Sequence[AuditEventRecord],
) -> tuple[AuditEventRecord, ...]:
    return tuple(
        event
        for event in events
        if event.event in MINIMAL_FORBIDDEN_DURING_INVOCATION
    )


def run_probe_subprocess(
    repo_root: Path | None = None,
    *,
    label: str,
    hash_seed: str | None = None,
    optimize: bool = False,
    observe_audit: bool = True,
    timeout_s: float = 60.0,
) -> SubprocessProbeResult:
    """Run one pure semantic probe in an isolated interpreter subprocess."""
    root = (repo_root or _REPO_ROOT).resolve()
    cmd = [sys.executable]
    if optimize:
        cmd.append("-O")
    cmd.extend(["-c", _child_probe_source(observe_audit=observe_audit)])
    proc = subprocess.run(
        cmd,
        cwd=str(root),
        env=_child_env(root, hash_seed=hash_seed),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    payload: dict[str, object] = {}
    audit_events: tuple[AuditEventRecord, ...] = ()
    if proc.returncode == 0 and proc.stdout.strip():
        decoded = json.loads(proc.stdout)
        raw_payload = decoded.get("payload", {})
        if isinstance(raw_payload, dict):
            payload = raw_payload
        raw_events = decoded.get("audit_events", [])
        if isinstance(raw_events, list):
            audit_events = _parse_audit_events(raw_events)
    return SubprocessProbeResult(
        label=label,
        hash_seed=hash_seed,
        optimize=optimize,
        returncode=proc.returncode,
        payload=payload,
        audit_events=audit_events,
        forbidden_hits=_forbidden_hits(audit_events),
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


def run_subprocess_parity_packet(
    repo_root: Path | None = None,
    *,
    observe_audit: bool = True,
    include_optimize: bool = True,
) -> SubprocessParityReport:
    """Compare pure-call results across hash seeds and optional ``-O``.

    Default variants: ``PYTHONHASHSEED=0``, ``PYTHONHASHSEED=1``, and
    ``python -O`` (hash seed left ambient for the optimize lane).
    """
    root = (repo_root or _REPO_ROOT).resolve()
    specs: list[tuple[str, str | None, bool]] = [
        ("hashseed=0", "0", False),
        ("hashseed=1", "1", False),
    ]
    if include_optimize:
        specs.append(("optimize=-O", None, True))

    probes: list[SubprocessProbeResult] = []
    for label, seed, optimize in specs:
        probes.append(
            run_probe_subprocess(
                root,
                label=label,
                hash_seed=seed,
                optimize=optimize,
                observe_audit=observe_audit,
            )
        )

    failed = [probe for probe in probes if probe.returncode != 0]
    if failed:
        detail = "; ".join(
            f"{probe.label}: exit={probe.returncode} stderr={probe.stderr[:400]!r}"
            for probe in failed
        )
        raise SemanticEffectSubprocessError(
            "semantic-effect subprocess probe failed: " + detail
        )

    payloads = [probe.payload for probe in probes]
    # ``debug`` flips under -O; compare semantic fields only.
    semantic_keys = ("canonical", "detail", "norm")
    semantic_views = [
        {key: payload.get(key) for key in semantic_keys} for payload in payloads
    ]
    payloads_agree = all(view == semantic_views[0] for view in semantic_views[1:])
    if not payloads_agree:
        raise SemanticEffectSubprocessError(
            "semantic-effect subprocess payloads disagree across variants: "
            + json.dumps(semantic_views, sort_keys=True)
        )

    forbidden_total = sum(len(probe.forbidden_hits) for probe in probes)
    if forbidden_total:
        hits = [
            f"{probe.label}:{hit.event}"
            for probe in probes
            for hit in probe.forbidden_hits
        ]
        raise SemanticEffectSubprocessError(
            "minimal forbidden audit events during pure semantic invocation: "
            + ", ".join(hits)
        )

    kinds = sorted(
        {
            event.event
            for probe in probes
            for event in probe.audit_events
        }
    )
    return SubprocessParityReport(
        probes=tuple(probes),
        payloads_agree=True,
        forbidden_hits_total=0,
        observed_event_kinds=tuple(kinds),
    )


def assert_subprocess_parity_packet(
    repo_root: Path | None = None,
    *,
    observe_audit: bool = True,
    include_optimize: bool = True,
) -> SubprocessParityReport:
    """Gate helper: run the packet and return the report (raises on failure)."""
    return run_subprocess_parity_packet(
        repo_root,
        observe_audit=observe_audit,
        include_optimize=include_optimize,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Bounded semantic-effect subprocess parity + detect-only audit "
            "observer (not a sandbox)."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: parent of scripts/).",
    )
    parser.add_argument(
        "--no-audit",
        action="store_true",
        help="Disable sys.audit observation in child probes.",
    )
    parser.add_argument(
        "--no-optimize",
        action="store_true",
        help="Skip the python -O variant.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the parity report as JSON on stdout.",
    )
    args = parser.parse_args(argv)
    try:
        report = assert_subprocess_parity_packet(
            args.repo_root,
            observe_audit=not args.no_audit,
            include_optimize=not args.no_optimize,
        )
    except SemanticEffectSubprocessError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report.to_jsonable(), indent=2, sort_keys=True))
    else:
        print(
            "semantic-effect subprocess parity clear: "
            f"{len(report.probes)} probes, "
            f"observed_kinds={list(report.observed_event_kinds)}, "
            f"nonclaims={list(report.nonclaims)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
