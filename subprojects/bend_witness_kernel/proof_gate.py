#!/usr/bin/env python3
"""Named proof gate for bend_witness_kernel (opt-in; NOT a default gate).

Toolchain provenance (official release, no vendored binary in this repo):
  * Source : HigherOrderCO/Bend release 2.0.39 (bendlang/bend),
             Linux-x86_64 binary only. This gate is Linux-x86_64-only:
             every resolved binary is sha256-checked against the pin
             below, so foreign-platform binaries are rejected, not
             bypassable. Another platform needs a separately reviewed
             pin, not a user-supplied hash.
  * Archive: sha256 6cf462fd8f70b094a4950ebb709a9c4ffd8f1d1189d9cedf1fd63cd5d041c7ab
  * Binary : sha256 2ec160fa4486d33aff51e9eedcc294d6b531dc10c279c00b0c00685dae2045cd
  * `bend version` must print exactly "bend 2.0.39". Arbitrary substitutes
    (e.g. /bin/true) are rejected before any check runs.

BENDTT prerequisite: `--verdict` is compiled through the BENDTT backend,
which requires Lean 4.34.0 (or a prebuilt BENDTT on PATH / BENDTT env). If
verdict infrastructure fails, bend stderr is surfaced below so the missing
dependency is visible rather than "(no output)".

Checks — output required, never exit-code alone:
  1. kernel.bend --verdict / PROOF.bend --verdict: exit 0 AND stdout
     contains "ALL PROOFS CHECK".
  2. checks.bend: exit 0 AND stdout is exactly "True{}" — a False{}
     witness FAILS even though bend exits 0.
  3. diff_harness.py: exit 0 AND "35/35" in output (exit semantics preserved).

SANDBOX (owner rule): the pinned binary is never executed on the host. The
host only reads its bytes for the sha256 pin; `bend version` and every check
run inside a rootless offline podman container (see sandbox.py). No podman
-> exit 2. `--verdict` needs BENDTT=<prebuilt kernel> (built once inside the
same sandbox; provenance in the README).

FAIL-CLOSED: missing/wrong/fake toolchain or any check deviation -> nonzero.
Usage: BEND_HOME=<home> | BEND=<binary> [BENDTT=<kernel>] uv run python proof_gate.py
"""
import hashlib
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from sandbox import SandboxUnavailable, bend_argv  # noqa: E402
PINNED_VERSION = "bend 2.0.39"
# sha256 of the official bend 2.0.39 Linux-x86_64 binary (see header).
PINNED_SHA256 = "2ec160fa4486d33aff51e9eedcc294d6b531dc10c279c00b0c00685dae2045cd"

def find_bend():
    env = os.environ.get("BEND")
    if env:
        return env if os.path.isfile(env) else None
    home = os.environ.get("BEND_HOME")
    if home:
        c = os.path.join(home, "bin", "bend")
        return c if os.path.isfile(c) else None
    return shutil.which("bend")

def verify_toolchain(bend):
    with open(bend, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != PINNED_SHA256:
            return f"binary sha256 != pinned ({PINNED_SHA256[:16]}...)"
    try:
        argv = bend_argv(bend, ["version"])
    except SandboxUnavailable as e:
        return f"sandbox unavailable: {e}"
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.stdout.strip() != PINNED_VERSION:
        return f"`bend version` != {PINNED_VERSION!r} (got {r.stdout.strip()!r})"
    return None

def run(cmd, want_substr=None, want_exact=None):
    r = subprocess.run(cmd, cwd=HERE, env=dict(os.environ, BEND_NO_TELEMETRY="1"),
                       capture_output=True, text=True)
    ok = (r.returncode == 0 and (want_substr is None or want_substr in r.stdout)
          and (want_exact is None or r.stdout.strip() == want_exact))
    tag = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "(no output)"
    print(f"+ {' '.join(cmd)}  -> exit={r.returncode} {tag}  {'ok' if ok else 'FAIL'}")
    if r.stderr.strip() and not ok:
        err = "\n    ".join(r.stderr.strip().splitlines()[-8:])
        print(f"    stderr: {err}")
    return ok

def main():
    bend = find_bend()
    if bend is None:
        print("FAIL: bend binary not found (set BEND or BEND_HOME; pinned 2.0.39). "
              "Named gate fails closed — unverified, not passed.", file=sys.stderr)
        return 2
    bad = verify_toolchain(bend)
    if bad:
        print(f"FAIL: toolchain provenance rejected: {bad}. The named gate "
              "requires the pinned binary, not an arbitrary substitute.", file=sys.stderr)
        return 2
    checks = [
        run(bend_argv(bend, ["kernel.bend", "--verdict"]), want_substr="ALL PROOFS CHECK"),
        run(bend_argv(bend, ["PROOF.bend", "--verdict"]), want_substr="ALL PROOFS CHECK"),
        run(bend_argv(bend, ["checks.bend"]), want_exact="True{}"),
        run([sys.executable, "diff_harness.py"], want_substr="35/35 checks passed"),
    ]
    print(f"{'PASS' if all(checks) else 'FAIL'}: {sum(checks)}/{len(checks)} checks verified")
    return 0 if all(checks) else 1

if __name__ == "__main__":
    sys.exit(main())
