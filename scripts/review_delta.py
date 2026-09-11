"""Build a navigation-only review delta and evidence/hash index.

This tool is deliberately smaller than a semantic review-packet builder.  It
binds a review to two commits, records changed paths, and indexes the limited
evidence that a caller supplies.  It never decides that an earlier run may be
reused: matching bytes are reported as ``byte_identical_artifact`` only.

The command is intentionally stdlib-only so that it can be used before the
repository's application dependencies are installed::

    uv run python scripts/review_delta.py \
      --base <sha> --head <sha> \
      --spec notes/<spec>.md \
      --prior-review notes/<review>.md \
      [--run-dir .tmp/agent_runs/<run>] \
      --out .tmp/review_bundles/<packet>

The output is an index for a reviewer, not a certificate or a replay input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final, Iterable, Mapping, Sequence


SCHEMA: Final[str] = "lawvm.review_delta.evidence_manifest.v1"
ALLOWED_EVIDENCE_LABELS: Final[tuple[str, ...]] = (
    "not_rerun",
    "new",
    "stale_source",
    "stale_command",
    "inputs_changed_unknown",
    "byte_identical_artifact",
)
HARD_NONCLAIMS: Final[tuple[str, ...]] = (
    "Dependency/shard maps are navigation-only and incomplete",
    "Bundle does not certify prior evidence as reusable",
    "Allowed evidence labels: not_rerun, new, stale_source, stale_command, inputs_changed_unknown",
    "stale_source requires a changed path; stale_command requires changed run-directory command text",
    "Byte identity does not establish semantic validity",
    "Reviewer retains full repo access; bundle is optional",
)

_HEX_PREFIX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-fA-F]{4,40}$")
_SHA_RE: Final[re.Pattern[str]] = re.compile(r"(?i)(?:sha256:)?([0-9a-f]{64})")
_LINE_SUFFIX_RE: Final[re.Pattern[str]] = re.compile(r"^(?P<path>.*?):(?:L)?(?P<line>\d+)(?:(?::|-)\d+)?$")
_VERDICT_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:accept(?:ed|ance)?|approve(?:d|s)?|clear(?:ed)?|ship(?:ped|s)?|"
    r"ready(?:\s+to\s+merge)?|no\s+changes?\s+required|pass(?:ed|es)?|"
    r"reject(?:ed|ion)?|changes?\s+required|escalat(?:e|ed|ion)|incomplete|not\s+ready)\b"
)
_PATH_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    # Do not start a local-path token inside a URI such as
    # ``sandbox:/mnt/.../data/foo``.
    r"(?<![A-Za-z0-9_/:])"
    r"(?:\.?/?(?:src|scripts|tests|notes(?:_internal)?|docs|data|jurisdiction_starter|"
    r"subprojects|\.github|\.tmp|lawvm)/[^\s`<>()\[\]{}|\"']+|"
    r"(?:AGENTS|CLAUDE|README|CHANGELOG|pyproject|uv\.lock|setup\.cfg|tox\.ini|pytest\.ini)"
    r"\.[A-Za-z0-9_.-]+(?:[:#][A-Za-z0-9_.-]+)?)"
)
_MARKDOWN_LINK_RE: Final[re.Pattern[str]] = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_COMMAND_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)^(?:\s*(?:\$\s*)?(?:command|cmd|invocation|argv)\s*:\s*|\s*\$\s*)"
    r"(?P<command>(?:uv\s+run|python(?:3)?|pytest|ruff|ty|git)\b.*)$"
)
_COMMAND_NAME_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)(?:^|[-_.])(command|cmd|argv|invocation)(?:[-_.]|$)"
)
_COMMAND_KEYS: Final[frozenset[str]] = frozenset({"command", "cmd", "argv", "invocation"})
_FINDING_HEADING_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:finding|findings|issue|issues|risk|risks|residual|residuals|"
    r"blocker|blockers|falsifier|falsifiers)\b"
)
_OWNER_LINE_RE: Final[re.Pattern[str]] = re.compile(r"(?i)^\s*(owner|falsifier)\s*:\s*(.+?)\s*$")


class ReviewDeltaError(RuntimeError):
    """A user-actionable error while assembling a review delta."""


@dataclass(frozen=True, slots=True)
class ChangedPath:
    """One Git name-status entry, including rename/copy provenance."""

    status: str
    path: str
    previous_path: str | None = None

    @property
    def all_paths(self) -> tuple[str, ...]:
        if self.previous_path is None:
            return (self.path,)
        return (self.path, self.previous_path)

    def to_json(self) -> dict[str, str]:
        result = {"status": self.status, "path": self.path}
        if self.previous_path is not None:
            result["previous_path"] = self.previous_path
        return result


@dataclass(frozen=True, slots=True)
class PathHash:
    """Content hashes for one path at the two requested commit points."""

    path: str
    base_sha256: str | None
    head_sha256: str | None

    def to_json(self) -> dict[str, str | None]:
        return {
            "path": self.path,
            "base_sha256": self.base_sha256,
            "head_sha256": self.head_sha256,
        }


@dataclass(frozen=True, slots=True)
class CommitSummary:
    """One commit in the requested base-to-head range."""

    commit: str
    subject: str
    parents: tuple[str, ...]

    def to_json(self) -> dict[str, object]:
        return {"commit": self.commit, "subject": self.subject, "parents": list(self.parents)}


@dataclass(frozen=True, slots=True)
class Citation:
    """A conservative local-path citation found in a prior review."""

    path: str
    source_line: int
    line_number: int | None
    symbol: str | None
    text: str

    def to_json(self) -> dict[str, object]:
        result: dict[str, object] = {
            "path": self.path,
            "source_line": self.source_line,
            "line_number": self.line_number,
            "text": self.text,
        }
        if self.symbol is not None:
            result["symbol"] = self.symbol
        return result


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """A non-authoritative evidence index row."""

    evidence_id: str
    subject: str
    label: str
    reason: str
    path: str | None = None
    sha256: str | None = None
    prior_sha256: str | None = None
    source_line: int | None = None

    def __post_init__(self) -> None:
        if self.label not in ALLOWED_EVIDENCE_LABELS:
            raise ReviewDeltaError(f"unsupported evidence label: {self.label}")

    def to_json(self) -> dict[str, object]:
        result: dict[str, object] = {
            "evidence_id": self.evidence_id,
            "subject": self.subject,
            "label": self.label,
            "reason": self.reason,
        }
        if self.path is not None:
            result["path"] = self.path
        if self.sha256 is not None:
            result["sha256"] = self.sha256
        if self.prior_sha256 is not None:
            result["prior_sha256"] = self.prior_sha256
        if self.source_line is not None:
            result["source_line"] = self.source_line
        return result


@dataclass(frozen=True, slots=True)
class StaleCandidate:
    """A candidate for reviewer inspection; never a stale-evidence verdict."""

    candidate_id: str
    kind: str
    path: str
    reason: str
    evidence_label: str

    def to_json(self) -> dict[str, str]:
        return {
            "candidate_id": self.candidate_id,
            "kind": self.kind,
            "path": self.path,
            "reason": self.reason,
            "evidence_label": self.evidence_label,
        }


@dataclass(frozen=True, slots=True)
class RunArtifact:
    """A regular file discovered below an optional run directory."""

    path: str
    absolute_path: Path
    sha256: str
    size: int
    is_command: bool

    def to_json(self) -> dict[str, object]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size": self.size,
            "is_command": self.is_command,
        }


@dataclass(frozen=True, slots=True)
class PriorReviewNavigation:
    """Safe navigation extracted from a prior review, not its verdict."""

    headings: tuple[str, ...]
    owners: tuple[str, ...]
    falsifiers: tuple[str, ...]
    findings: tuple[str, ...]
    commands: tuple[str, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "headings": list(self.headings),
            "owners": list(self.owners),
            "falsifiers": list(self.falsifiers),
            "findings": list(self.findings),
            "commands": list(self.commands),
            "findings_disclaimer": "Prior findings are quoted only as navigation and are not authoritative for this pass.",
        }


@dataclass(frozen=True, slots=True)
class ReviewBundle:
    """All deterministic inputs and outputs needed to write the bundle."""

    repo: Path
    requested_base: str
    requested_head: str
    base_commit: str
    head_commit: str
    spec_path: str
    prior_review_path: str
    run_dir: str | None
    dirty: bool
    dirty_entries: tuple[str, ...]
    commits: tuple[CommitSummary, ...]
    changed_paths: tuple[ChangedPath, ...]
    path_hashes: tuple[PathHash, ...]
    citations: tuple[Citation, ...]
    evidence: tuple[EvidenceRecord, ...]
    stale_candidates: tuple[StaleCandidate, ...]
    prior_navigation: PriorReviewNavigation
    diagnostics: tuple[str, ...]
    spec_exists: bool
    prior_review_exists: bool
    spec_sha256: str | None
    prior_review_sha256: str | None


def _run_git(repo: Path, args: Sequence[str], *, text: bool = True) -> str | bytes:
    """Run a bounded Git command and convert failures to a useful diagnostic."""

    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
    )
    if completed.returncode != 0:
        stderr = completed.stderr if isinstance(completed.stderr, str) else completed.stderr.decode("utf-8", "replace")
        detail = stderr.strip() or f"exit status {completed.returncode}"
        raise ReviewDeltaError(f"git {' '.join(args)} failed: {detail}")
    return completed.stdout


def _git_root(start: Path) -> Path:
    value = _run_git(start, ["rev-parse", "--show-toplevel"])
    if not isinstance(value, str):
        raise ReviewDeltaError("git returned a non-text repository root")
    return Path(value.strip()).resolve()


def _resolve_commit(repo: Path, revision: str) -> str:
    """Resolve one unambiguous commit object, rejecting ambiguous hex prefixes."""

    if not revision.strip():
        raise ReviewDeltaError("base/head revisions must not be empty")
    if _HEX_PREFIX_RE.fullmatch(revision):
        candidates_raw = _run_git(repo, ["rev-parse", f"--disambiguate={revision}"], text=True)
        if not isinstance(candidates_raw, str):
            raise ReviewDeltaError("git returned a non-text disambiguation result")
        commit_candidates: list[str] = []
        for object_id in (line.strip() for line in candidates_raw.splitlines()):
            if not object_id:
                continue
            object_type = _run_git(repo, ["cat-file", "-t", object_id], text=True)
            if isinstance(object_type, str) and object_type.strip() == "commit":
                commit_candidates.append(object_id)
        if len(commit_candidates) > 1:
            raise ReviewDeltaError(f"ambiguous commit revision {revision!r}: {len(commit_candidates)} commits match")

    resolved = _run_git(repo, ["rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"])
    if not isinstance(resolved, str):
        raise ReviewDeltaError("git returned a non-text commit revision")
    commit = resolved.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ReviewDeltaError(f"revision {revision!r} did not resolve to a full commit id")
    return commit


def _worktree_status(repo: Path) -> tuple[bool, tuple[str, ...]]:
    raw = _run_git(repo, ["status", "--porcelain=v1", "--untracked-files=all"])
    if not isinstance(raw, str):
        raise ReviewDeltaError("git returned a non-text status")
    entries = tuple(line for line in raw.splitlines() if line)
    return bool(entries), entries


def _changed_paths(repo: Path, base: str, head: str) -> tuple[ChangedPath, ...]:
    """Read NUL-delimited name-status output, preserving rename provenance."""

    raw = _run_git(
        repo,
        ["diff", "--name-status", "--find-renames", "--find-copies", "-z", base, head, "--"],
        text=False,
    )
    if not isinstance(raw, bytes):
        raise ReviewDeltaError("git returned a non-binary name-status result")
    parts = raw.split(b"\0")
    result: list[ChangedPath] = []
    index = 0
    while index < len(parts) and parts[index]:
        status = os.fsdecode(parts[index])
        index += 1
        if index >= len(parts):
            raise ReviewDeltaError("truncated Git name-status result")
        first = os.fsdecode(parts[index])
        index += 1
        if status.startswith(("R", "C")):
            if index >= len(parts) or not parts[index]:
                raise ReviewDeltaError(f"truncated rename/copy entry for {first!r}")
            second = os.fsdecode(parts[index])
            index += 1
            result.append(ChangedPath(status=status, path=second, previous_path=first))
        else:
            result.append(ChangedPath(status=status, path=first))
    return tuple(sorted(result, key=lambda item: (item.path, item.previous_path or "", item.status)))


def _commit_summaries(repo: Path, base: str, head: str) -> tuple[CommitSummary, ...]:
    raw = _run_git(repo, ["log", "--format=%H%x00%s%x00%P%x00", base + ".." + head, "--"])
    if not isinstance(raw, str):
        raise ReviewDeltaError("git returned a non-text commit log")
    fields = raw.split("\0")
    result: list[CommitSummary] = []
    index = 0
    while index + 2 < len(fields):
        commit, subject, parents_raw = fields[index : index + 3]
        index += 3
        if not commit:
            continue
        result.append(
            CommitSummary(
                commit=commit,
                subject=subject,
                parents=tuple(parent for parent in parents_raw.split() if parent),
            )
        )
    return tuple(result)


def _tracked_paths(repo: Path, head: str) -> frozenset[str]:
    raw = _run_git(repo, ["ls-tree", "-r", "--name-only", head, "--"])
    if not isinstance(raw, str):
        raise ReviewDeltaError("git returned a non-text tree listing")
    return frozenset(line.strip() for line in raw.splitlines() if line.strip())


def _sha256_bytes(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        raise ReviewDeltaError(f"cannot hash run artifact {path}: {exc}") from exc
    return f"sha256:{digest.hexdigest()}", size


def _revision_blob_hash(repo: Path, revision: str, path: str, tracked: frozenset[str]) -> str | None:
    if path not in tracked:
        return None
    raw = _run_git(repo, ["cat-file", "blob", f"{revision}:{path}"], text=False)
    if not isinstance(raw, bytes):
        raise ReviewDeltaError(f"git returned a non-binary blob for {path}")
    return _sha256_bytes(raw)


def _repo_relative(path: Path, repo: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _normalise_reference(raw: str, repo: Path) -> tuple[str | None, int | None, str | None]:
    """Split a path citation into path, optional line, and optional symbol."""

    value = raw.strip().strip("`<>")
    value = value.rstrip(".,;!?)]}>|")
    symbol: str | None = None
    if "::" in value:
        value, symbol = value.split("::", 1)
        symbol = symbol.strip() or None
    line_number: int | None = None
    line_match = _LINE_SUFFIX_RE.match(value)
    if line_match is not None:
        value = line_match.group("path")
        line_number = int(line_match.group("line"))
    elif re.search(r"#L\d+(?:-L\d+)?$", value):
        anchor = re.search(r"#L(\d+)(?:-L\d+)?$", value)
        if anchor is not None:
            line_number = int(anchor.group(1))
            value = value[: anchor.start()]
    elif "#" in value:
        value, anchor_symbol = value.rsplit("#", 1)
        symbol = symbol or (anchor_symbol.strip() or None)
    value = value.strip().strip("`<>").rstrip(".,;!?)]}>|")
    if not value or value.startswith(("http://", "https://", "mailto:", "#")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
        return None, None, None
    if os.path.isabs(value):
        try:
            value = Path(value).resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            return None, None, None
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    parts = PurePosixPath(value).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None, None, None
    return value, line_number, symbol


def _is_path_candidate(value: str, tracked: frozenset[str]) -> bool:
    if value in tracked:
        return True
    if value.startswith(("src/", "scripts/", "tests/", "notes/", "docs/", "data/", ".github/", ".tmp/", "lawvm/")):
        return "." in PurePosixPath(value).name
    return "/" in value and "." in PurePosixPath(value).name


def _extract_citations(text: str, repo: Path, tracked: frozenset[str]) -> tuple[Citation, ...]:
    """Extract only plausible local paths; prose remains non-authoritative."""

    found: dict[tuple[str, int | None, str | None], Citation] = {}
    for source_line, line in enumerate(text.splitlines(), start=1):
        raw_candidates: list[str] = []
        raw_candidates.extend(match.group(1) for match in _MARKDOWN_LINK_RE.finditer(line))
        raw_candidates.extend(match.group(0) for match in _PATH_TOKEN_RE.finditer(line))
        for raw in raw_candidates:
            path, line_number, symbol = _normalise_reference(raw, repo)
            if path is None or not _is_path_candidate(path, tracked):
                continue
            key = (path, line_number, symbol)
            found.setdefault(
                key,
                Citation(
                    path=path,
                    source_line=source_line,
                    line_number=line_number,
                    symbol=symbol,
                    # Keep enough context to locate the citation while
                    # removing a conclusive prior-review verdict from the
                    # projection.  The source line number remains available
                    # for a reviewer with repository access.
                    text=_VERDICT_RE.sub("[prior verdict omitted]", line.strip())[:400],
                ),
            )
    return tuple(sorted(found.values(), key=lambda item: (item.path, item.source_line, item.line_number or 0, item.symbol or "")))


def _extract_hashes(text: str, citations: Iterable[Citation]) -> dict[str, str]:
    by_line: dict[int, list[Citation]] = {}
    for citation in citations:
        by_line.setdefault(citation.source_line, []).append(citation)
    result: dict[str, str] = {}
    for source_line, line_citations in by_line.items():
        hashes = tuple(f"sha256:{match.group(1).lower()}" for match in _SHA_RE.finditer(text.splitlines()[source_line - 1]))
        if not hashes:
            continue
        # Do not attach one hash to several paths merely because they share a
        # line.  That would manufacture a byte-identity claim from a table
        # whose columns we cannot parse deterministically.
        paths = tuple(dict.fromkeys(citation.path for citation in line_citations))
        if len(paths) == 1:
            result[paths[0]] = hashes[0]
        elif len(hashes) == len(paths):
            for path, digest in zip(paths, hashes, strict=True):
                result[path] = digest
    return result


def _normalise_command(command: str) -> str:
    return " ".join(command.strip().split())


def _extract_prior_navigation(text: str) -> PriorReviewNavigation:
    headings: list[str] = []
    owners: list[str] = []
    falsifiers: list[str] = []
    findings: list[str] = []
    commands: list[str] = []
    in_findings = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading = re.match(r"^#{1,6}\s+(.+?)\s*#*$", line)
        if heading is not None:
            heading_text = heading.group(1).strip()
            in_findings = bool(_FINDING_HEADING_RE.search(heading_text))
            if not _VERDICT_RE.search(heading_text):
                headings.append(heading_text[:240])
            continue
        owner_line = _OWNER_LINE_RE.match(line)
        if owner_line is not None:
            value = owner_line.group(2).strip()[:240]
            if not _VERDICT_RE.search(value):
                (owners if owner_line.group(1).lower() == "owner" else falsifiers).append(value)
        command_match = _COMMAND_LINE_RE.match(raw_line)
        if command_match is not None:
            command = _normalise_command(command_match.group("command"))
            if command:
                commands.append(command)
        elif re.match(r"\s*(?:uv\s+run|python(?:3)?|pytest|ruff|ty|git)\b", raw_line):
            command = _normalise_command(raw_line)
            if command:
                commands.append(command)
        if in_findings and not _VERDICT_RE.search(line):
            # Keep finding-shaped lines only; this avoids copying the prior
            # review body and still preserves useful names for navigation.
            if line.startswith(('-', '*', '>', '|')) or re.search(r"(?i)\b(?:finding|issue|risk|residual|blocker|falsif|severity|[A-Z]{1,8}-\d+)\b", line):
                findings.append(line[:400])
    return PriorReviewNavigation(
        headings=tuple(dict.fromkeys(headings)),
        owners=tuple(dict.fromkeys(owners)),
        falsifiers=tuple(dict.fromkeys(falsifiers)),
        findings=tuple(dict.fromkeys(findings[:80])),
        commands=tuple(dict.fromkeys(commands)),
    )


def _read_run_artifacts(repo: Path, run_dir: Path, exclude: Path | None) -> tuple[tuple[RunArtifact, ...], tuple[str, ...]]:
    diagnostics: list[str] = []
    if not run_dir.exists():
        diagnostics.append(f"run directory is missing: {_repo_relative(run_dir, repo)}")
        return (), tuple(diagnostics)
    if not run_dir.is_dir():
        diagnostics.append(f"run directory is not a directory: {_repo_relative(run_dir, repo)}")
        return (), tuple(diagnostics)
    result: list[RunArtifact] = []
    try:
        paths = sorted(run_dir.rglob("*"), key=lambda item: item.as_posix())
    except OSError as exc:
        diagnostics.append(f"cannot enumerate run directory: {exc}")
        return (), tuple(diagnostics)
    excluded = exclude.resolve() if exclude is not None else None
    for path in paths:
        if path.is_symlink() or not path.is_file():
            continue
        if excluded is not None:
            try:
                if path.resolve() == excluded or excluded in path.resolve().parents:
                    continue
            except OSError as exc:
                diagnostics.append(f"cannot resolve run artifact {path}: {exc}")
                continue
        try:
            digest, size = _sha256_file(path)
        except ReviewDeltaError as exc:
            diagnostics.append(str(exc))
            continue
        result.append(
            RunArtifact(
                path=_repo_relative(path, repo),
                absolute_path=path,
                sha256=digest,
                size=size,
                is_command=bool(
                    _COMMAND_NAME_RE.search(path.stem)
                    or _COMMAND_NAME_RE.search(path.name)
                    or path.suffix.lower() in {".sh", ".bat", ".ps1"}
                ),
            )
        )
    return tuple(result), tuple(diagnostics)


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ReviewDeltaError(f"cannot read text input {path}: {exc}") from exc


def _run_commands(artifacts: Iterable[RunArtifact]) -> tuple[str, ...]:
    commands: list[str] = []
    for artifact in artifacts:
        if not artifact.is_command:
            continue
        text = _read_text_file(artifact.absolute_path)
        if artifact.absolute_path.suffix.lower() == ".json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                value = None
            commands.extend(_commands_from_json(value))
        for line in text.splitlines():
            match = _COMMAND_LINE_RE.match(line)
            command = match.group("command") if match is not None else line.strip()
            command = _normalise_command(command)
            if command and (match is not None or re.match(r"(?:uv\s+run|python(?:3)?|pytest|ruff|ty|git)\b", command)):
                commands.append(command)
    return tuple(dict.fromkeys(commands))


def _commands_from_json(value: object) -> tuple[str, ...]:
    """Extract explicitly named command fields from a run-file projection."""

    commands: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                continue
            if key.lower() in _COMMAND_KEYS:
                if isinstance(child, str):
                    command = _normalise_command(child)
                    if command:
                        commands.append(command)
                elif isinstance(child, list):
                    command_parts = [item for item in child if isinstance(item, str)]
                    if len(command_parts) != len(child):
                        command_parts = []
                    command = _normalise_command(" ".join(command_parts))
                    if command:
                        commands.append(command)
            commands.extend(_commands_from_json(child))
    elif isinstance(value, list):
        for child in value:
            commands.extend(_commands_from_json(child))
    return tuple(dict.fromkeys(commands))


def _json_metadata(run_dir: Path) -> tuple[dict[str, str], tuple[str, ...]]:
    """Read optional *prior* hashes/commands from conventional run manifests.

    JSON is a projection boundary here.  Unknown keys are ignored; only keys
    explicitly marked as prior/baseline/previous are considered old hashes.
    """

    prior_hashes: dict[str, str] = {}
    diagnostics: list[str] = []
    names = {"manifest.json", "run_manifest.json", "evidence_manifest.json", "metadata.json"}
    try:
        candidates = sorted(path for path in run_dir.rglob("*.json") if path.name in names and path.is_file() and not path.is_symlink())
    except OSError as exc:
        return {}, (f"cannot enumerate JSON run metadata: {exc}",)
    for path in candidates:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            diagnostics.append(f"could not read run metadata {_repo_relative(path, run_dir)}: {exc}")
            continue
        _collect_prior_hashes(value, prior_hashes, inherited_prior=False, path_hint=None)
    return prior_hashes, tuple(diagnostics)


def _collect_prior_hashes(value: object, output: dict[str, str], *, inherited_prior: bool, path_hint: str | None) -> None:
    """Collect only explicitly old/baseline hash mappings from JSON."""

    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            if not isinstance(raw_key, str):
                continue
            key = raw_key.lower()
            marked_prior = inherited_prior or any(token in key for token in ("prior", "previous", "baseline", "old"))
            child_path_hint = path_hint
            if key in {"path", "file", "artifact", "name"} and isinstance(child, str):
                child_path_hint = child
            elif marked_prior and isinstance(child, str) and ("/" in raw_key or "." in PurePosixPath(raw_key).name):
                # Also accept a conventional {"prior_hashes": {"path":
                # "sha256:..."}} map without treating arbitrary JSON keys as
                # paths.
                child_path_hint = raw_key
            if marked_prior and isinstance(child, str):
                match = _SHA_RE.fullmatch(child.strip())
                if match is not None and child_path_hint is not None:
                    output[child_path_hint] = f"sha256:{match.group(1).lower()}"
            _collect_prior_hashes(child, output, inherited_prior=marked_prior, path_hint=child_path_hint)
    elif isinstance(value, list):
        for child in value:
            _collect_prior_hashes(child, output, inherited_prior=inherited_prior, path_hint=path_hint)


def _relative_or_input(repo: Path, value: str) -> tuple[str, Path]:
    candidate = Path(value)
    resolved = candidate.resolve() if candidate.is_absolute() else (repo / candidate).resolve()
    return _repo_relative(resolved, repo), resolved


def _stale_candidate_key(candidate: StaleCandidate) -> tuple[str, str, str]:
    return candidate.kind, candidate.path, candidate.reason


def _build_evidence(
    *,
    repo: Path,
    head: str,
    tracked: frozenset[str],
    changed_names: frozenset[str],
    spec_path: str,
    spec_in_head: bool,
    citations: tuple[Citation, ...],
    prior_hashes: Mapping[str, str],
    artifacts: tuple[RunArtifact, ...],
    prior_navigation: PriorReviewNavigation,
    run_dir: Path | None,
    prior_review_path: str,
    prior_review_exists: bool,
) -> tuple[tuple[EvidenceRecord, ...], tuple[StaleCandidate, ...]]:
    evidence: list[EvidenceRecord] = []
    stale: list[StaleCandidate] = []
    by_path: dict[str, Citation] = {}
    for citation in citations:
        by_path.setdefault(citation.path, citation)

    # The governing spec is an explicit input even when the prior review did
    # not cite it.  A changed spec is a navigation warning, never an implicit
    # claim that old findings remain valid.
    if spec_path not in by_path:
        spec_hash = _revision_blob_hash(repo, head, spec_path, tracked)
        prior_spec_hash = prior_hashes.get(spec_path)
        if spec_path in changed_names:
            spec_label = "stale_source"
            spec_reason = "governing spec path changed between base and head; prior review conclusions need fresh inspection"
            stale.append(
                StaleCandidate(
                    candidate_id=f"spec:{spec_path}",
                    kind="stale_source",
                    path=spec_path,
                    reason="governing spec path changed between the requested base and head commits",
                    evidence_label=spec_label,
                )
            )
        elif not spec_in_head or spec_hash is None:
            spec_label = "inputs_changed_unknown"
            spec_reason = "governing spec is missing at the checked-out path or head commit"
            stale.append(
                StaleCandidate(
                    candidate_id=f"missing-spec:{spec_path}",
                    kind="missing_spec",
                    path=spec_path,
                    reason="governing spec is missing",
                    evidence_label=spec_label,
                )
            )
        elif prior_spec_hash is not None and prior_spec_hash == spec_hash:
            spec_label = "byte_identical_artifact"
            spec_reason = "recorded spec bytes match; byte identity does not establish semantic validity"
        elif prior_spec_hash is not None:
            spec_label = "inputs_changed_unknown"
            spec_reason = "recorded spec hash differs; semantic impact was not evaluated"
        else:
            spec_label = "not_rerun"
            spec_reason = "governing spec was not rerun; it is retained as reviewer navigation context"
        evidence.append(
            EvidenceRecord(
                evidence_id=f"spec:{spec_path}",
                subject="governing spec",
                label=spec_label,
                reason=spec_reason,
                path=spec_path,
                sha256=spec_hash,
                prior_sha256=prior_spec_hash,
            )
        )
    for path, citation in sorted(by_path.items()):
        current_hash = _revision_blob_hash(repo, head, path, tracked)
        prior_hash = prior_hashes.get(path)
        if path in changed_names:
            label = "stale_source"
            reason = "prior-cited source path changed between base and head; inspect as a stale candidate"
            stale.append(
                StaleCandidate(
                    candidate_id=f"source:{path}",
                    kind="stale_source",
                    path=path,
                    reason="path changed between the requested base and head commits",
                    evidence_label=label,
                )
            )
        elif current_hash is None:
            label = "not_rerun"
            reason = "prior-cited path is not present at head; no prior evidence is treated as current"
            stale.append(
                StaleCandidate(
                    candidate_id=f"missing:{path}",
                    kind="missing_prior_path",
                    path=path,
                    reason="prior-cited path is missing at head",
                    evidence_label=label,
                )
            )
        elif prior_hash is not None and prior_hash == current_hash:
            label = "byte_identical_artifact"
            reason = "recorded bytes match; byte identity does not establish semantic validity and no reuse is certified"
        elif prior_hash is not None:
            label = "inputs_changed_unknown"
            reason = "recorded hash differs; dependency completeness and semantic validity were not established"
        else:
            label = "not_rerun"
            reason = "prior-cited source was not rerun; unchanged path is navigation evidence only"
        evidence.append(
            EvidenceRecord(
                evidence_id=f"prior-path:{path}",
                subject="prior review citation",
                label=label,
                reason=reason,
                path=path,
                sha256=current_hash,
                prior_sha256=prior_hash,
                source_line=citation.source_line,
            )
        )

    prior_commands = set(prior_navigation.commands)
    current_commands = set(_run_commands(artifacts))
    command_changed = bool(prior_commands and current_commands and prior_commands != current_commands)
    if prior_commands and not current_commands and artifacts:
        command_changed = any(artifact.is_command for artifact in artifacts)
    for artifact in artifacts:
        prior_hash = prior_hashes.get(artifact.path)
        path_was_cited = artifact.path in by_path
        hash_changed = prior_hash is not None and prior_hash != artifact.sha256
        if artifact.is_command and (command_changed or hash_changed):
            label = "stale_command"
            reason = "run-directory command text differs from prior evidence; rerun is required"
            stale.append(
                StaleCandidate(
                    candidate_id=f"command:{artifact.path}",
                    kind="stale_command",
                    path=artifact.path,
                    reason="run-directory command text changed",
                    evidence_label=label,
                )
            )
        elif prior_hash is not None and prior_hash == artifact.sha256:
            label = "byte_identical_artifact"
            reason = "recorded artifact bytes match; byte identity does not establish semantic validity and no reuse is certified"
        elif path_was_cited:
            label = "not_rerun"
            reason = "artifact is referenced by the prior review but was not rerun by this index"
        else:
            label = "new"
            reason = "artifact is present in the supplied run directory and has no prior matching record"
        evidence.append(
            EvidenceRecord(
                evidence_id=f"run-artifact:{artifact.path}",
                subject="run-directory artifact",
                label=label,
                reason=reason,
                path=artifact.path,
                sha256=artifact.sha256,
                prior_sha256=prior_hash,
            )
        )

    dependency_reason = (
        "run directory was not supplied; dependency/shard completeness is unknown"
        if run_dir is None
        else "dependency/shard maps are navigation-only and incomplete; no reuse decision is made"
    )
    evidence.append(
        EvidenceRecord(
            evidence_id="dependency-shard-index",
            subject="dependency and shard maps",
            label="inputs_changed_unknown",
            reason=dependency_reason,
        )
    )
    if not prior_review_exists:
        evidence.append(
            EvidenceRecord(
                evidence_id="prior-review",
                subject="prior review file",
                label="inputs_changed_unknown",
                reason="prior review file is missing; no prior evidence can be inspected",
                path=prior_review_path,
            )
        )
        stale.append(
            StaleCandidate(
                candidate_id="missing-prior-review",
                kind="missing_prior_review",
                path=prior_review_path,
                reason="the supplied prior-review path does not exist",
                evidence_label="inputs_changed_unknown",
            )
        )
    stale = sorted({_stale_candidate_key(item): item for item in stale}.values(), key=lambda item: (item.kind, item.path, item.reason))
    evidence.sort(key=lambda item: item.evidence_id)
    return tuple(evidence), tuple(stale)


def build_bundle(
    *,
    repo: Path | str = ".",
    base: str,
    head: str,
    spec: str,
    prior_review: str,
    run_dir: Path | str | None = None,
    expect_head: str | None = None,
    exclude_output: Path | str | None = None,
) -> ReviewBundle:
    """Assemble a deterministic, non-authoritative review delta."""

    repo_path = _git_root(Path(repo).resolve())
    base_commit = _resolve_commit(repo_path, base)
    head_commit = _resolve_commit(repo_path, head)
    dirty, dirty_entries = _worktree_status(repo_path)
    if expect_head is not None:
        expected_commit = _resolve_commit(repo_path, expect_head)
        actual_head = _resolve_commit(repo_path, "HEAD")
        if actual_head != expected_commit:
            raise ReviewDeltaError(
                f"--expect-head refused: worktree HEAD is {actual_head}, expected {expected_commit}"
            )
        if dirty:
            raise ReviewDeltaError(
                "--expect-head refused a dirty worktree; commit or remove changes before building the bundle"
            )

    spec_name, spec_file = _relative_or_input(repo_path, spec)
    prior_name, prior_file = _relative_or_input(repo_path, prior_review)
    spec_exists = spec_file.is_file()
    prior_review_exists = prior_file.is_file()
    tracked = _tracked_paths(repo_path, head_commit)
    base_tracked = _tracked_paths(repo_path, base_commit)
    # Bind the manifest's input hashes to the requested head whenever the
    # input is tracked.  A dirty working-tree copy is only a fallback for an
    # intentionally untracked input and is reported through the dirty flag.
    spec_sha = _revision_blob_hash(repo_path, head_commit, spec_name, tracked)
    if spec_sha is None and spec_exists:
        spec_sha = _sha256_file(spec_file)[0]
    prior_sha = _revision_blob_hash(repo_path, head_commit, prior_name, tracked)
    if prior_sha is None and prior_review_exists:
        prior_sha = _sha256_file(prior_file)[0]
    commits = _commit_summaries(repo_path, base_commit, head_commit)
    changed = _changed_paths(repo_path, base_commit, head_commit)
    changed_names = frozenset(path for item in changed for path in item.all_paths)
    path_hashes = tuple(
        PathHash(
            path=path,
            base_sha256=_revision_blob_hash(repo_path, base_commit, path, base_tracked),
            head_sha256=_revision_blob_hash(repo_path, head_commit, path, tracked),
        )
        for path in sorted(changed_names)
    )
    prior_text = (_read_text_file(prior_file) or "") if prior_review_exists else ""
    citations = _extract_citations(prior_text, repo_path, tracked)
    prior_hashes = _extract_hashes(prior_text, citations)
    prior_navigation = _extract_prior_navigation(prior_text)
    run_path: Path | None = None
    artifacts: tuple[RunArtifact, ...] = ()
    diagnostics: list[str] = []
    if not spec_exists:
        diagnostics.append(f"spec file is missing: {spec_name}")
    if not prior_review_exists:
        diagnostics.append(f"prior review file is missing: {prior_name}")
    if run_dir is not None:
        _, run_path = _relative_or_input(repo_path, str(run_dir))
        artifacts, artifact_diagnostics = _read_run_artifacts(
            repo_path,
            run_path,
            Path(exclude_output).resolve() if exclude_output is not None else None,
        )
        diagnostics.extend(artifact_diagnostics)
        metadata_hashes, metadata_diagnostics = _json_metadata(run_path)
        diagnostics.extend(metadata_diagnostics)
        for key, value in metadata_hashes.items():
            normalised, _, _ = _normalise_reference(key, repo_path)
            if normalised is not None:
                prior_hashes.setdefault(normalised, value)
    evidence, stale = _build_evidence(
        repo=repo_path,
        head=head_commit,
        tracked=tracked,
        changed_names=changed_names,
        spec_path=spec_name,
        spec_in_head=spec_name in tracked,
        citations=citations,
        prior_hashes=prior_hashes,
        artifacts=artifacts,
        prior_navigation=prior_navigation,
        run_dir=run_path,
        prior_review_path=prior_name,
        prior_review_exists=prior_review_exists,
    )
    return ReviewBundle(
        repo=repo_path,
        requested_base=base,
        requested_head=head,
        base_commit=base_commit,
        head_commit=head_commit,
        spec_path=spec_name,
        prior_review_path=prior_name,
        run_dir=_repo_relative(run_path, repo_path) if run_path is not None else None,
        dirty=dirty,
        dirty_entries=dirty_entries,
        commits=commits,
        changed_paths=changed,
        path_hashes=path_hashes,
        citations=citations,
        evidence=evidence,
        stale_candidates=stale,
        prior_navigation=prior_navigation,
        diagnostics=tuple(dict.fromkeys(diagnostics)),
        spec_exists=spec_exists,
        prior_review_exists=prior_review_exists,
        spec_sha256=spec_sha,
        prior_review_sha256=prior_sha,
    )


def _header_lines(title: str) -> list[str]:
    lines = [f"# {title}", "", "This is a navigation-only review delta; it is not a semantic verdict.", ""]
    lines.extend(f"> HARD NONCLAIM: {claim}" for claim in HARD_NONCLAIMS)
    lines.extend(
        [
            "> Prior findings, if shown, are not authoritative for this pass.",
            "> Hashes and dependency hints are navigation evidence only.",
            "",
        ]
    )
    return lines


def _comment_header_lines(title: str) -> list[str]:
    """Render the same hard nonclaims as comments in line-oriented outputs."""

    return [
        f"# {title}",
        "#",
        "# This is a navigation-only review delta; it is not a semantic verdict.",
        "#",
        *(f"# HARD NONCLAIM: {claim}" for claim in HARD_NONCLAIMS),
        "# Prior findings, if shown, are not authoritative for this pass.",
        "# Hashes and dependency hints are navigation evidence only.",
        "#",
    ]


def _manifest(bundle: ReviewBundle) -> dict[str, object]:
    changed_json = [item.to_json() for item in bundle.changed_paths]
    evidence_json = [item.to_json() for item in bundle.evidence]
    input_summary: dict[str, object] = {
        "spec": {"path": bundle.spec_path, "exists": bundle.spec_exists, "sha256": bundle.spec_sha256},
        "prior_review": {
            "path": bundle.prior_review_path,
            "exists": bundle.prior_review_exists,
            "sha256": bundle.prior_review_sha256,
        },
    }
    digest_input = {
        "base": bundle.base_commit,
        "head": bundle.head_commit,
        "commits": [item.to_json() for item in bundle.commits],
        "spec": input_summary["spec"],
        "prior_review": input_summary["prior_review"],
        "changed_paths": changed_json,
        "path_hashes": [item.to_json() for item in bundle.path_hashes],
        "evidence": evidence_json,
    }
    input_digest = _sha256_bytes(json.dumps(digest_input, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return {
        "schema": SCHEMA,
        "header": {
            "hard_nonclaims": list(HARD_NONCLAIMS),
            "evidence_labels": list(ALLOWED_EVIDENCE_LABELS),
            "prior_findings_disclaimer": "not authoritative for this pass",
            "prior_evidence_reuse_certified": False,
            "navigation_only": True,
        },
        "base": {"requested": bundle.requested_base, "commit": bundle.base_commit},
        "head": {"requested": bundle.requested_head, "commit": bundle.head_commit},
        "commits": [item.to_json() for item in bundle.commits],
        "worktree": {"repo": bundle.repo.as_posix(), "dirty": bundle.dirty, "dirty_entries": list(bundle.dirty_entries)},
        "inputs": input_summary,
        "run_dir": bundle.run_dir,
        "changed_paths": changed_json,
        "path_hashes": [item.to_json() for item in bundle.path_hashes],
        "changed_symbols": {"included": False, "reason": "top-level symbol extraction is intentionally omitted; changed_paths.txt is the navigation index"},
        "dependency_map": {"mode": "navigation-only", "complete": False, "entries": []},
        "shard_map": {"mode": "navigation-only", "complete": False, "entries": []},
        "prior_review_navigation": bundle.prior_navigation.to_json(),
        "prior_citations": [item.to_json() for item in bundle.citations],
        "evidence": evidence_json,
        "stale_evidence_candidates": [item.to_json() for item in bundle.stale_candidates],
        "diagnostics": list(bundle.diagnostics),
        "digests": {"input_digest": input_digest},
    }


def _render_review_index(bundle: ReviewBundle) -> str:
    lines = _header_lines("Review delta index")
    lines.extend(
        [
            "## Requested delta",
            "",
            f"- Base: `{bundle.requested_base}` → `{bundle.base_commit}`",
            f"- Head: `{bundle.requested_head}` → `{bundle.head_commit}`",
            f"- Governing spec: `{bundle.spec_path}` ({'present' if bundle.spec_exists else 'missing'})",
            f"- Prior review: `{bundle.prior_review_path}` ({'present' if bundle.prior_review_exists else 'missing — explicit residual'})",
            f"- Run directory: `{bundle.run_dir or '(not supplied)'}`",
            f"- Worktree: {'dirty (navigation only)' if bundle.dirty else 'clean'}",
            "",
            "## Commits",
            "",
        ]
    )
    if bundle.commits:
        lines.extend(f"- `{item.commit}` {item.subject}" for item in bundle.commits)
    else:
        lines.append("No commits in the requested base-to-head range.")
    lines.extend(
        [
            "",
            "## Changed paths",
            "",
            f"{len(bundle.changed_paths)} Git path entr{'y' if len(bundle.changed_paths) == 1 else 'ies'} are listed in `changed_paths.txt`.",
            "Top-level symbols are omitted: a cheap, accurate symbol index is not available for this script.",
            "",
            "## Evidence status",
            "",
            "| label | count |",
            "| --- | ---: |",
        ]
    )
    counts: dict[str, int] = {label: 0 for label in ALLOWED_EVIDENCE_LABELS}
    for item in bundle.evidence:
        counts[item.label] += 1
    lines.extend(f"| `{label}` | {counts[label]} |" for label in ALLOWED_EVIDENCE_LABELS if counts[label])
    if not any(counts.values()):
        lines.append("| (none) | 0 |")
    lines.extend(
        [
            "",
            "Every row is an index label, not a permission to reuse or replay an artifact. A matching hash is byte identity only.",
            "",
            "## Stale evidence candidates",
            "",
            f"{len(bundle.stale_candidates)} candidate(s) are listed in `stale_evidence.txt`; candidates require reviewer inspection.",
            "",
            "## Prior review navigation",
            "",
            "The prior review body is not copied into this bundle. Headings, owner/falsifier names, and finding-shaped lines are retained only to help navigation.",
            "",
        ]
    )
    if bundle.prior_navigation.headings:
        lines.append("Headings:")
        lines.extend(f"- {heading}" for heading in bundle.prior_navigation.headings)
        lines.append("")
    if bundle.prior_navigation.owners:
        lines.append("Owners:")
        lines.extend(f"- {owner}" for owner in bundle.prior_navigation.owners)
        lines.append("")
    if bundle.prior_navigation.falsifiers:
        lines.append("Falsifiers:")
        lines.extend(f"- {falsifier}" for falsifier in bundle.prior_navigation.falsifiers)
        lines.append("")
    lines.append("## PRIOR FINDINGS (not authoritative for this pass)")
    lines.append("")
    if bundle.prior_navigation.findings:
        lines.extend(f"> {finding}" for finding in bundle.prior_navigation.findings)
    else:
        lines.append("No prior finding text retained.")
    lines.extend(
        [
            "",
            "## Scope",
            "",
            "Dependency and shard maps are intentionally empty navigation placeholders. The reviewer retains full repository access; this optional bundle does not restrict inspection or make a semantic claim.",
            "",
        ]
    )
    if bundle.diagnostics:
        lines.append("## Diagnostics")
        lines.append("")
        lines.extend(f"- {diagnostic}" for diagnostic in bundle.diagnostics)
        lines.append("")
    return "\n".join(lines)


def _render_changed_paths(bundle: ReviewBundle) -> str:
    lines = _comment_header_lines("Changed paths")
    lines.append("# Format: status<TAB>path<TAB>previous_path (previous_path is present for rename/copy entries)")
    lines.append("")
    if not bundle.changed_paths:
        lines.append("# (none)")
    else:
        for item in bundle.changed_paths:
            fields = [item.status, item.path]
            if item.previous_path is not None:
                fields.append(item.previous_path)
            lines.append("\t".join(fields))
    return "\n".join(lines) + "\n"


def _render_stale_candidates(bundle: ReviewBundle) -> str:
    lines = _comment_header_lines("Stale evidence candidates")
    lines.extend(
        [
            "# CANDIDATES ONLY; this file does not assert that any prior evidence is stale or reusable.",
            "# Format: kind<TAB>evidence_label<TAB>path<TAB>reason",
            "",
        ]
    )
    if not bundle.stale_candidates:
        lines.append("# (none identified by this navigation index)")
    else:
        for item in bundle.stale_candidates:
            reason = item.reason.replace("\t", " ").replace("\n", " ")
            lines.append(f"{item.kind}\t{item.evidence_label}\t{item.path}\t{reason}")
    return "\n".join(lines) + "\n"


def write_bundle(bundle: ReviewBundle, out: Path | str) -> Path:
    """Write the four requested artifacts below ``out``."""

    output_dir = Path(out)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = _manifest(bundle)
    (output_dir / "review_index.md").write_text(_render_review_index(bundle), encoding="utf-8")
    (output_dir / "evidence_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_dir / "changed_paths.txt").write_text(_render_changed_paths(bundle), encoding="utf-8")
    (output_dir / "stale_evidence.txt").write_text(_render_stale_candidates(bundle), encoding="utf-8")
    return output_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a navigation-only review delta/hash index.")
    parser.add_argument("--base", required=True, help="Base commit (must resolve to one commit).")
    parser.add_argument("--head", required=True, help="Head commit (must resolve to one commit).")
    parser.add_argument("--spec", required=True, help="Governing spec path, relative to the repository root.")
    parser.add_argument("--prior-review", required=True, help="Prior review path; a missing file is recorded explicitly.")
    parser.add_argument("--run-dir", default=None, help="Optional run-artifact directory to hash and index.")
    parser.add_argument("--out", required=True, help="Output bundle directory.")
    parser.add_argument(
        "--expect-head",
        default=None,
        help="Require the checked-out HEAD to resolve to this commit and the worktree to be clean.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        bundle = build_bundle(
            base=args.base,
            head=args.head,
            spec=args.spec,
            prior_review=args.prior_review,
            run_dir=args.run_dir,
            expect_head=args.expect_head,
            exclude_output=args.out,
        )
        output_dir = write_bundle(bundle, args.out)
    except ReviewDeltaError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(f"cannot write output bundle: {exc}")
    print(f"wrote navigation-only review bundle: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
