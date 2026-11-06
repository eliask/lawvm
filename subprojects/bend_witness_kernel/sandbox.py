"""Run the pinned Bend binary ONLY inside a rootless, offline podman sandbox.

Owner rule: the downloaded toolchain is never executed on the host.  The
host only READS the binary bytes (sha256 pin check, done by the caller);
every execution goes through ``bend_argv``:

    podman run --rm --network=none --memory=8g
      -v <bend home>:/opt/bend:ro          (the extracted release: bin/, bend2/)
      -v <BENDTT dir>:/opt/bendtt:ro       (optional prebuilt verdict kernel)
      -v <this subproject>:/work:ro -w /work
      <image> /opt/bend/bin/bend <args>

Arguments that are host paths inside this subproject are rewritten to
``/work/<relative>``; any other host path argument is refused (fail closed),
so a caller cannot smuggle a host file into the container.

Environment:
  BEND_SANDBOX_IMAGE  local image to run in (default python:3.12-slim; the
                      image must already be present — ``--pull=never``).
  BENDTT              host path of a prebuilt BendTT kernel (needed by
                      ``--verdict`` unless Lean is reachable in the image).
"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IMAGE = "docker.io/library/python:3.12-slim"
CONTAINER_BEND = "/opt/bend/bin/bend"


class SandboxUnavailable(RuntimeError):
    """The sandbox cannot be constructed; callers must fail closed."""


def _work_arg(arg):
    if not os.path.isabs(arg):
        return arg
    real = os.path.realpath(arg)
    if real == HERE or real.startswith(HERE + os.sep):
        return "/work/" + os.path.relpath(real, HERE)
    raise SandboxUnavailable(f"host path outside the subproject refused: {arg}")


def bend_argv(bend, args):
    """Return the podman argv running ``bend <args>`` in the sandbox."""
    podman = shutil.which("podman")
    if podman is None:
        raise SandboxUnavailable("podman not found; the toolchain is never run on the host")
    bend_real = os.path.realpath(bend)
    home = os.path.dirname(os.path.dirname(bend_real))
    if os.path.basename(os.path.dirname(bend_real)) != "bin":
        raise SandboxUnavailable(f"bend binary must live in <home>/bin/: {bend}")
    argv = [podman, "run", "--rm", "--pull=never", "--network=none", "--memory=8g",
            "-v", f"{home}:/opt/bend:ro", "-v", f"{HERE}:/work:ro", "-w", "/work",
            "-e", "BEND_NO_TELEMETRY=1"]
    bendtt = os.environ.get("BENDTT")
    if bendtt:
        if not os.path.isfile(bendtt):
            raise SandboxUnavailable(f"BENDTT is not a file: {bendtt}")
        tt = os.path.realpath(bendtt)
        argv += ["-v", f"{os.path.dirname(tt)}:/opt/bendtt:ro",
                 "-e", f"BENDTT=/opt/bendtt/{os.path.basename(tt)}"]
    argv += [os.environ.get("BEND_SANDBOX_IMAGE", DEFAULT_IMAGE), CONTAINER_BEND]
    return argv + [_work_arg(a) for a in args]
