"""Observation-only semantic mutation runner for the FI E2 campaign.

Each declared mutant is applied to a disposable copy of the independent
lowering kernel. The real pytest witness is run in a fresh subprocess with the
copy first on PYTHONPATH. No mutation result can authorize replay or change a
repository baseline. The two downstream matrix rows remain manual frontiers.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

REPO_ROOT = Path(__file__).resolve().parents[1]
KERNEL = Path("src/lawvm/finland/he_independent_lowering.py")
SCHEMA_ID = "lawvm.fi.semantic_mutation_run"
SCHEMA_VERSION = 1
AUTHORITY = "observation_only"
_TAIL = 4_000
_TIMEOUT = 180
_MUTATION_PYTHONHASHSEED = "0"
_DEVELOPER_REPO_PATH_RE = re.compile(r"/(?:home|Users)/[^/\s]+(?:/[^/\s]+)*/lawvm/")
_MUTATION_COPY_PATH_RE = re.compile(r"/tmp/lawvm-[^/\s]+/src/")
_PYTHON_REPR_ADDRESS_RE = re.compile(r"(?<= at )0x[0-9A-Fa-f]+(?=>)")
_PYTEST_DURATION_RE = re.compile(
    r"(?m)^(?P<summary>\d+ (?:failed|passed|skipped|xfailed|xpassed)"
    r"(?:, \d+ (?:failed|passed|skipped|xfailed|xpassed))*)"
    r" in \d+(?:\.\d+)?s$"
)
_HOME_MARKER = "/" + "home" + "/"
_USERS_MARKER = "/" + "Users" + "/"
MutationStatus = Literal["killed", "survived", "infrastructure_error"]


class MutationSpecificationError(RuntimeError):
    """A declared source anchor did not match exactly once."""


@dataclass(frozen=True, slots=True)
class SourcePatch:
    rule_id: str
    anchor: str
    replacement: str

    def apply(self, source: str) -> str:
        count = source.count(self.anchor)
        if count != 1:
            raise MutationSpecificationError(
                f"{self.rule_id}: expected one source anchor, found {count}"
            )
        return source.replace(self.anchor, self.replacement, 1)


@dataclass(frozen=True, slots=True)
class SemanticMutant:
    mutant_id: str
    matrix_row_id: str
    meaning: str
    witness_selector: str
    patches: tuple[SourcePatch, ...]


@dataclass(frozen=True, slots=True)
class WitnessResult:
    selector: str
    status: MutationStatus
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str


@dataclass(frozen=True, slots=True)
class MutantResult:
    mutant_id: str
    matrix_row_id: str
    meaning: str
    designated_selector: str
    source_sha256: str | None
    witnesses: tuple[WitnessResult, ...]

    @property
    def killed_by(self) -> tuple[str, ...]:
        return tuple(
            result.selector
            for result in self.witnesses
            if result.status == "killed"
        )

    @property
    def designated_kill(self) -> bool:
        return any(
            result.selector == self.designated_selector
            and result.status == "killed"
            for result in self.witnesses
        )

    @property
    def uniquely_killed(self) -> bool:
        return self.designated_kill and len(self.killed_by) == 1


@dataclass(frozen=True, slots=True)
class _ProcessResult:
    status: MutationStatus
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str


def _tail(value: str) -> str:
    # Failure receipts are persisted as tracked evidence. Keep their useful
    # relative source location while preventing developer paths and
    # process-specific Python/pytest diagnostics from leaking into reports.
    sanitized = value.replace(f"{REPO_ROOT}/", "<repo>/")
    sanitized = _DEVELOPER_REPO_PATH_RE.sub("<repo>/", sanitized)
    sanitized = _MUTATION_COPY_PATH_RE.sub("<mutation-copy>/src/", sanitized)
    sanitized = sanitized.replace(_HOME_MARKER, "<developer-home>/")
    sanitized = sanitized.replace(_USERS_MARKER, "<developer-home>/")
    sanitized = _PYTHON_REPR_ADDRESS_RE.sub("<memory-address>", sanitized)
    sanitized = _PYTEST_DURATION_RE.sub(r"\g<summary> in <duration>s", sanitized)
    return sanitized[-_TAIL:]


def _patch(rule_id: str, anchor: str, replacement: str) -> SourcePatch:
    return SourcePatch(rule_id=rule_id, anchor=anchor, replacement=replacement)


_PATCH_ACTION = _patch(
    "fi.semantic_mutant.action_family_conversion",
    "            action = next(iter(claiming))",
    "            action = \"replace\"",
)
_PATCH_SCOPE = _patch(
    "fi.semantic_mutant.scope_widening",
    """            if not claiming:
                residuals.append(
""",
    """            if not claiming:
                claiming = {verb_span.action for verb_span in ris_spans}
            if not claiming:
                residuals.append(
""",
)
_PATCH_AMBIGUITY = _patch(
    "fi.semantic_mutant.ambiguity_acceptance",
    "            if len(claiming) > 1:",
    "            if len(claiming) > 2:",
)
_PATCH_RESIDUAL = _patch(
    "fi.semantic_mutant.residual_discard",
    """                for kind in _unsupported_structural_target_kinds(verb_span.text):
                    residuals.append(
                        LoweringResidual(
                            "unsupported_target_granularity",
                            span,
                            f"{verb_span.action} target kind {kind}: "
                            f"{verb_span.text[:160]}",
                        )
                    )
""",
    """                for kind in _unsupported_structural_target_kinds(verb_span.text):
                    if kind == "appendix":
                        continue
                    residuals.append(
                        LoweringResidual(
                            "unsupported_target_granularity",
                            span,
                            f"{verb_span.action} target kind {kind}: "
                            f"{verb_span.text[:160]}",
                        )
                    )
""",
)
_PATCH_AUTH = _patch(
    "fi.semantic_mutant.unwitnessed_recovery_authorization",
    """    if lr.lowering_id != LOWERING_ID or any(
        operation.lowering_id != LOWERING_ID for operation in lr.ops
    ):
        return unavailable
""",
    """    if False:
        return unavailable
""",
)
_PATCH_TEMPORAL = _patch(
    "fi.semantic_mutant.temporal_shift",
    "        if candidate_grammar and _COMMENCEMENT_PLACEHOLDER_RE.search(text) is not None:",
    "        if False and _COMMENCEMENT_PLACEHOLDER_RE.search(text) is not None:",
)
_PATCH_FALLBACK = _patch(
    "fi.semantic_mutant.fallback_target_selection",
    "                if target.chapter_label == row.chapter_label:",
    "                if True:",
)


def semantic_mutants() -> tuple[SemanticMutant, ...]:
    """The seven propositions owned by the independent-lowering kernel."""

    return (
        SemanticMutant(
            "fi_he_action_family_conversion",
            "fi_he_action_family_conversion",
            "convert a mixed-action wrapper section to REPLACE",
            "tests/test_fi_he_independent_lowering.py::TestMultiVerbPromotionMutations::test_swapped_verb_on_insert_target_never_promotes",
            (_PATCH_ACTION,),
        ),
        SemanticMutant(
            "fi_he_scope_widening",
            "fi_he_scope_widening",
            "treat an unclaimed chapter descendant as action-owned",
            "tests/test_fi_he_independent_lowering.py::TestBoundedTargetListGrammar::test_chapter_title_does_not_claim_descendants",
            (_PATCH_SCOPE,),
        ),
        SemanticMutant(
            "fi_he_ambiguity_acceptance",
            "fi_he_ambiguity_acceptance",
            "accept a section claimed by incompatible action spans",
            "tests/test_fi_he_independent_lowering.py::TestMultiVerbPromotionMutations::test_ambiguous_section_is_never_promoted",
            (_PATCH_AMBIGUITY,),
        ),
        SemanticMutant(
            "fi_he_residual_discard",
            "fi_he_residual_discard",
            "discard the appendix structural-target residual",
            "tests/test_fi_he_independent_lowering.py::TestBoundedTargetListGrammar::test_appendix_target_residual_has_named_witness",
            (_PATCH_RESIDUAL,),
        ),
        SemanticMutant(
            "fi_he_unwitnessed_recovery_authorization",
            "fi_he_unwitnessed_recovery_authorization",
            "allow a candidate lowering result into proof promotion",
            "tests/test_fi_he_independent_lowering.py::TestPromotionPositive::test_candidate_lowering_result_cannot_enter_proof_promotion",
            (_PATCH_AUTH,),
        ),
        SemanticMutant(
            "fi_he_temporal_shift",
            "fi_he_temporal_shift",
            "treat an unresolved commencement placeholder as a body",
            "tests/test_fi_he_independent_lowering.py::TestBoundedTargetListGrammar::test_unresolved_commencement_placeholder_refuses_wrapper_boundary",
            (_PATCH_TEMPORAL,),
        ),
        SemanticMutant(
            "fi_he_fallback_target_selection",
            "fi_he_fallback_target_selection",
            "ignore an explicit chapter mismatch and use the live row",
            "tests/test_fi_he_independent_lowering.py::TestBoundedTargetListGrammar::test_explicit_chapter_mismatch_never_falls_back_to_unique_label",
            (_PATCH_FALLBACK,),
        ),
    )


def witness_selectors() -> tuple[str, ...]:
    return tuple(dict.fromkeys(item.witness_selector for item in semantic_mutants()))


def _pytest(
    repo_root: Path,
    selector: str,
    source_root: Path | None,
) -> _ProcessResult:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "-p",
        "no:xdist",
        "--tb=line",
        selector,
    ]
    env = os.environ.copy()
    # Keep source-mutant receipts reproducible when a witness exposes an
    # unordered semantic value in its assertion output.
    env["PYTHONHASHSEED"] = _MUTATION_PYTHONHASHSEED
    if source_root is not None:
        env["PYTHONPATH"] = os.pathsep.join(
            (str(source_root), str(repo_root / "src"), env.get("PYTHONPATH", ""))
        )
    try:
        completed = subprocess.run(
            command,
            cwd=repo_root,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        return _ProcessResult(
            "infrastructure_error",
            None,
            _tail(str(exc.stdout or "")),
            _tail(str(exc.stderr or "")),
        )
    except OSError as exc:
        return _ProcessResult(
            "infrastructure_error",
            None,
            "",
            f"pytest launch failed: {exc}",
        )
    status: MutationStatus
    if completed.returncode == 0:
        status = "survived"
    elif completed.returncode == 1:
        status = "killed"
    else:
        status = "infrastructure_error"
    return _ProcessResult(
        status,
        completed.returncode,
        _tail(completed.stdout),
        _tail(completed.stderr),
    )


def _apply(source: str, mutant: SemanticMutant) -> str:
    patched = source
    for source_patch in mutant.patches:
        patched = source_patch.apply(patched)
    compile(patched, str(KERNEL), "exec")
    return patched


def _run_mutant(
    repo_root: Path,
    source: str,
    mutant: SemanticMutant,
    selectors: tuple[str, ...],
) -> MutantResult:
    try:
        patched = _apply(source, mutant)
    except (MutationSpecificationError, SyntaxError) as exc:
        return MutantResult(
            mutant.mutant_id,
            mutant.matrix_row_id,
            mutant.meaning,
            mutant.witness_selector,
            None,
            (
                WitnessResult(
                    mutant.witness_selector,
                    "infrastructure_error",
                    None,
                    "",
                    str(exc),
                ),
            ),
        )
    with tempfile.TemporaryDirectory(prefix=f"lawvm-{mutant.mutant_id}-") as raw:
        temp_root = Path(raw)
        try:
            temp_src = temp_root / "src"
            shutil.copytree(repo_root / "src", temp_src)
            target = temp_src / KERNEL.relative_to("src")
            target.write_text(patched, encoding="utf-8")
        except OSError as exc:
            return MutantResult(
                mutant.mutant_id,
                mutant.matrix_row_id,
                mutant.meaning,
                mutant.witness_selector,
                None,
                (
                    WitnessResult(
                        mutant.witness_selector,
                        "infrastructure_error",
                        None,
                        "",
                        f"disposable source copy failed: {exc}",
                    ),
                ),
            )
        source_sha256 = hashlib.sha256(patched.encode("utf-8")).hexdigest()
        witnesses: list[WitnessResult] = []
        for selector in selectors:
            result = _pytest(repo_root, selector, temp_src)
            witnesses.append(
                WitnessResult(
                    selector,
                    result.status,
                    result.exit_code,
                    result.stdout_tail,
                    result.stderr_tail,
                )
            )
        return MutantResult(
            mutant.mutant_id,
            mutant.matrix_row_id,
            mutant.meaning,
            mutant.witness_selector,
            source_sha256,
            tuple(witnesses),
        )


def _witness_json(result: WitnessResult) -> dict[str, object]:
    # Successful witnesses are accounted for by selector, status, and exit
    # code. Keep failure/infra receipts verbatim so the saved run remains
    # triageable without carrying one repeated pytest success tail per row.
    stdout_tail = (
        _tail(result.stdout_tail) if result.status != "survived" else ""
    )
    stderr_tail = (
        _tail(result.stderr_tail) if result.status != "survived" else ""
    )
    return {
        "selector": result.selector,
        "status": result.status,
        "exit_code": result.exit_code,
        "stdout_tail": stdout_tail,
        "stderr_tail": stderr_tail,
    }


def _mutant_json(result: MutantResult) -> dict[str, object]:
    return {
        "mutant_id": result.mutant_id,
        "matrix_row_id": result.matrix_row_id,
        "meaning": result.meaning,
        "designated_selector": result.designated_selector,
        "source_sha256": result.source_sha256,
        "designated_kill": result.designated_kill,
        "uniquely_killed": result.uniquely_killed,
        "killed_by": list(result.killed_by),
        "witnesses": [_witness_json(item) for item in result.witnesses],
    }


def run_campaign(repo_root: Path = REPO_ROOT) -> dict[str, object]:
    """Run baseline witnesses and every named mutant."""

    source = (repo_root / KERNEL).read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
    mutants = semantic_mutants()
    selectors = witness_selectors()
    baseline = tuple(_pytest(repo_root, selector, None) for selector in selectors)
    if any(item.status != "survived" for item in baseline):
        details = "\n".join(
            f"{item.status}: {item.stdout_tail}\n{item.stderr_tail}"
            for item in baseline
        )
        raise RuntimeError(f"baseline witness failure\n{details}")
    results = tuple(
        _run_mutant(repo_root, source, mutant, selectors)
        for mutant in mutants
    )
    designated_kills = sum(item.designated_kill for item in results)
    infrastructure = sum(
        any(witness.status == "infrastructure_error" for witness in item.witnesses)
        for item in results
    )
    unique_kills = sum(item.uniquely_killed for item in results)
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "authority": AUTHORITY,
        "kernel": str(KERNEL),
        "kernel_source_sha256": source_sha256,
        "baseline": {
            "status": "passed",
            "selectors": list(selectors),
        },
        "mutant_count": len(results),
        "designated_status_counts": {
            "killed": designated_kills,
            "survived": len(results) - designated_kills,
            "infrastructure_error": infrastructure,
        },
        "unique_kill_count": unique_kills,
        "unique_kill_status": (
            "measured" if unique_kills == len(results) else "partial"
        ),
        "manual_frontier_rows": [
            "fi_he_sibling_drop",
            "fi_he_precedence_reversal",
            "fi_he_missing_receipt_or_coverage",
        ],
        "mutants": [_mutant_json(item) for item in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the observation-only FI semantic mutation campaign."
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_campaign()
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8")
    status_counts = report["designated_status_counts"]
    if not isinstance(status_counts, dict):
        raise TypeError("designated_status_counts projection is not an object")
    status_counts = cast(dict[str, object], status_counts)
    designated_killed = status_counts.get("killed")
    if not isinstance(designated_killed, int):
        raise TypeError("designated_status_counts.killed projection is not an integer")
    unique_kills = report["unique_kill_count"]
    print(
        f"schema={report['schema_id']}.v{report['schema_version']} "
        f"mutants={report['mutant_count']} "
        f"designated_killed={designated_killed} "
        f"unique_kills={unique_kills}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
