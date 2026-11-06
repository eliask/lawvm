"""Hermetic gate-routing tests (no Bend toolchain required)."""
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GATE = os.path.join(ROOT, "proof_gate.py")

def _fake_bend(script):
    fd, path = tempfile.mkstemp(suffix="-bend")
    os.write(fd, script.encode()); os.close(fd)
    os.chmod(path, stat.S_IRWXU)
    return path

def test_subproject_has_own_pyproject():
    import tomllib
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        assert tomllib.load(f)["project"]["name"] == "bend-witness-kernel"

def test_repo_src_resolves_this_checkout():
    sys.path.insert(0, ROOT)
    import diff_harness
    src = diff_harness._repo_src()
    assert os.path.isfile(os.path.join(src, "lawvm", "core", "tree_ops.py"))

def test_missing_toolchain_fails_closed():
    env = dict(os.environ, BEND="/nonexistent/bend-9.9", BEND_HOME="/nonexistent")
    env.pop("PATH", None)
    r = subprocess.run([sys.executable, GATE], env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "not found" in r.stderr

def test_true_binary_rejected_not_passed():
    # /bin/true exits 0 on everything — must NOT produce a pass.
    env = dict(os.environ, BEND="/bin/true", BEND_HOME="/nonexistent")
    r = subprocess.run([sys.executable, GATE], env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "provenance" in r.stderr

def test_fake_bend_wrong_sha_rejected():
    fake = _fake_bend('#!/bin/sh\necho "bend 2.0.39"\nexit 0')
    env = dict(os.environ, BEND=fake, BEND_HOME="/nonexistent")
    r = subprocess.run([sys.executable, GATE], env=env, capture_output=True, text=True)
    assert r.returncode != 0

def test_gate_rejects_false_witness():
    # a bend that echoes the right version but prints False{} for checks
    fake = _fake_bend(
        '#!/bin/sh\nif [ "$1" = "version" ]; then echo "bend 2.0.39"; '
        'elif [ "$2" = "--verdict" ]; then echo "ALL PROOFS CHECK"; '
        'else echo "False{}"; fi\nexit 0')
    # provenance sha still blocks it — gate must fail before even running
    env = dict(os.environ, BEND=fake, BEND_HOME="/nonexistent")
    r = subprocess.run([sys.executable, GATE], env=env, capture_output=True, text=True)
    assert r.returncode != 0

def test_output_requirements_are_explicit():
    src = open(GATE).read()
    assert "ALL PROOFS CHECK" in src and "True{}" in src and "2.0.39" in src

def test_sandbox_argv_is_offline_readonly_and_confined():
    sys.path.insert(0, ROOT)
    import sandbox
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, "bin"))
    bend = os.path.join(home, "bin", "bend")
    open(bend, "w").close()
    argv = sandbox.bend_argv(bend, [os.path.join(ROOT, "kernel.bend"), "--verdict"])
    assert "--network=none" in argv and "--pull=never" in argv
    assert f"{home}:/opt/bend:ro" in argv and f"{ROOT}:/work:ro" in argv
    assert argv[-2:] == ["/work/kernel.bend", "--verdict"]
    try:
        sandbox.bend_argv(bend, ["/etc/passwd"])
    except sandbox.SandboxUnavailable:
        pass
    else:
        raise AssertionError("host path outside the subproject must be refused")

def test_sandbox_requires_podman(monkeypatch):
    sys.path.insert(0, ROOT)
    import sandbox
    monkeypatch.setattr(sandbox.shutil, "which", lambda _name: None)
    try:
        sandbox.bend_argv("/x/bin/bend", ["version"])
    except sandbox.SandboxUnavailable as e:
        assert "podman" in str(e)
    else:
        raise AssertionError("missing podman must fail closed")
