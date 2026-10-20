"""``lawvm fi-he-branch`` — run the draft-HE source_document pipeline from farchive.

The entry point that wires the producer-neutral source_document subsystem to the
real corpus: it reads a government-proposal (HE) PDF out of
``fi_government_proposal.farchive`` (imported by ``acquire-fi-proposals
--include-pdfs``), lowers it to a ``ProposalPackage`` of non-authoritative
``ConditionalBranch``es ("if enacted, then …"), and — with ``--materialize`` —
compiles each targeted enacted statute (full amendment replay) to show the
counterfactual "if this HE passes" provision + diff.

Everything here is READ-ONLY over enacted law: a materialized provision is a
branch view, never replay-authorized. A PDF absent from the farchive, an
unresolved target statute, or a section not in the corpus is a TYPED finding,
never a crash and never a fabricated op (AGENTS.md §1.8).
"""
import argparse
import json
import re
from dataclasses import dataclass

from lawvm.core.source_document import (
    ProposalAuthorityStatus,
    ProposalPackage,
    SourceAnchor,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.core.source_document.ir import AssuranceTier
from lawvm.finland.he_acquisition import he_locator
from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.source_document import (
    he_pdf_to_proposal,
    load_enacted_provision,
    load_manifestation_from_farchive,
)

_DEFAULT_FARCHIVE = str(
    resolve_farchive_path(
        "fi_government_proposal.farchive",
        explicit_env="LAWVM_HE_FARCHIVE_DB",
    )[0]
)

@dataclass(frozen=True, slots=True)
class HeBranchResult:
    """The lowered proposal + (optional) materialized counterfactual provisions."""

    proposal_id: str
    package: ProposalPackage
    materialized: tuple[dict, ...]  # one per resolved provision: statute/section/diff/findings
    findings: tuple[str, ...]
    failures: tuple["HeBranchFailure", ...] = ()


@dataclass(frozen=True, slots=True)
class HeBranchFailure:
    """Bounded witness for one HE branch acquisition/materialization failure."""

    stage: str
    detail: str
    statute_id: str = ""
    provision_ref: str = ""
    rule_id: str = "lawvm_fi_he_branch_failure"

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", self.stage[:120])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "statute_id", self.statute_id[:200])
        object.__setattr__(self, "provision_ref", self.provision_ref[:200])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def to_dict(self) -> dict[str, str]:
        return {
            "rule_id": self.rule_id,
            "stage": self.stage,
            "detail": self.detail,
            "statute_id": self.statute_id,
            "provision_ref": self.provision_ref,
        }


def _section_label(provision_ref: str) -> str:
    # lawvm-regex: owning_parser — bounded locator pulling the section label out of a structured provision_ref (section:N/...); not prose interpretation
    m = re.search(r"section:(\w+)", provision_ref)
    return m.group(1) if m else ""


def load_he_manifestation(
    year: int,
    number: int,
    *,
    lang: str = "fin",
    farchive_path: str = _DEFAULT_FARCHIVE,
    failure_sink: list[HeBranchFailure] | None = None,
) -> SourceManifestation | None:
    """Load an HE ``main.pdf`` from the gov-proposal farchive, or ``None`` if absent."""
    locator = he_locator(year, number, lang, "main.pdf")
    try:
        return load_manifestation_from_farchive(
            locator, farchive_path=farchive_path, source_role="government_proposal_draft"
        )
    except Exception as exc:
        if failure_sink is not None:
            failure_sink.append(
                HeBranchFailure(
                    stage="load_manifestation",
                    detail=f"{type(exc).__name__}: {exc}",
                    rule_id="lawvm_fi_he_branch_manifestation_load_failed",
                )
            )
        return None


def run_he_branch(
    year: int,
    number: int,
    *,
    lang: str = "fin",
    farchive_path: str = _DEFAULT_FARCHIVE,
    adjudicate: bool = False,
    materialize: bool = False,
) -> HeBranchResult:
    """Lower one farchive HE PDF to conditional branches (+ optional materialization)."""
    proposal_id = f"fi:he:{year}/{number}"
    findings: list[str] = []
    failures: list[HeBranchFailure] = []

    manifestation = load_he_manifestation(
        year,
        number,
        lang=lang,
        farchive_path=farchive_path,
        failure_sink=failures,
    )
    if manifestation is None:
        findings.append(
            f"HE {year}/{number} main.pdf ({lang}) not in {farchive_path} — "
            "run `lawvm acquire-fi-proposals --include-pdfs` to import gov-proposal PDFs"
        )
        empty_root = SourceDocumentNode(
            kind=SourceDocumentNodeKind.WORK_ROOT,
            assurance_tier=AssuranceTier.UNADJUDICATED_PROPOSAL,
            anchor=SourceAnchor(artifact_digest="0" * 64, locator=he_locator(year, number, lang, "main.pdf")),
        )
        empty = ProposalPackage(
            proposal_id=proposal_id,
            source_manifestation_digests=(),
            branches=(),
            reasoning_root=empty_root,
            authority_status=ProposalAuthorityStatus.CONSULTATION_DRAFT,
            findings=(),  # run-level finding lives on the result, not the package
        )
        return HeBranchResult(proposal_id, empty, (), tuple(findings), tuple(failures))

    adjudicator = None
    if adjudicate:
        from lawvm.ingest.llm_backends.llm_adjudicator import LlmWorkflowAdjudicator

        adj = LlmWorkflowAdjudicator(verify_pass=False, max_tokens=700)
        if adj.is_available():
            adjudicator = adj
        else:
            findings.append("adjudicator requested but no llama.cpp server reachable — single-witness")

    package = he_pdf_to_proposal(manifestation, proposal_id, adjudicator=adjudicator)

    materialized: list[dict] = []
    if materialize:
        import asyncio

        from lawvm.finland.source_document import materialize_conditional_provision

        for branch in package.branches:
            targets = {
                (op.target_statute_id, _section_label(op.target_provision_ref))
                for op in branch.candidate_ops
            }
            for sid, sec in sorted(targets):
                if not sid or not sec:
                    continue
                try:
                    enacted = asyncio.run(load_enacted_provision(sid, sec))
                except Exception as exc:  # replay error is a typed skip, not a crash
                    failure = HeBranchFailure(
                        stage="materialize_enacted_provision",
                        detail=f"{type(exc).__name__}: {exc}",
                        statute_id=sid,
                        provision_ref=f"section:{sec}",
                        rule_id="lawvm_fi_he_branch_materialize_failed",
                    )
                    failures.append(failure)
                    materialized.append(
                        {
                            "statute": sid,
                            "section": sec,
                            "materialize_status": f"replay_error:{type(exc).__name__}",
                            "failure": failure.to_dict(),
                        }
                    )
                    continue
                if enacted is None:
                    materialized.append(
                        {"statute": sid, "section": sec, "materialize_status": "section_not_in_corpus"}
                    )
                    continue
                mat = materialize_conditional_provision(
                    enacted, branch, statute_id=sid, provision_ref=f"section:{sec}"
                )
                materialized.append(
                    {
                        "statute": sid,
                        "section": sec,
                        "materialize_status": "materialized",
                        "enacted_children": len(mat.enacted_ir.children),
                        "conditional_children": len(mat.conditional_ir.children),
                        "diff": list(mat.diff_lines),
                        "findings": list(mat.findings),
                    }
                )

    return HeBranchResult(
        proposal_id,
        package,
        tuple(materialized),
        tuple(findings),
        tuple(failures),
    )


def _render_text(result: HeBranchResult) -> str:
    pkg = result.package
    out: list[str] = []
    out.append(f"HE {result.proposal_id}  (effect_execution_authorization={pkg.effect_execution_authorization})")
    out.append(f"  branches: {len(pkg.branches)}   candidate ops: {sum(len(b.candidate_ops) for b in pkg.branches)}")
    for br in pkg.branches:
        out.append(f"  branch {br.branch_id}  ({br.condition})")
        for op in br.candidate_ops:
            out.append(
                f"    {op.action:16} {op.target_statute_id:9} {op.target_provision_ref:34} "
                f"tier={op.assurance_tier.name}"
            )
    for m in result.materialized:
        if m.get("materialize_status") == "materialized":
            out.append(
                f"  MATERIALIZE {m['statute']} §{m['section']}: "
                f"{m['enacted_children']} -> {m['conditional_children']} children"
            )
            for d in m.get("diff", [])[:3]:
                out.append(f"      {d}")
        else:
            out.append(f"  MATERIALIZE {m['statute']} §{m['section']}: {m['materialize_status']} (typed skip)")
    for f in list(pkg.findings) + list(result.findings):
        out.append(f"  finding: {f}")
    for failure in result.failures:
        out.append(f"  failure: {failure.to_dict()}")
    return "\n".join(out)


def main(args: argparse.Namespace) -> None:
    """CLI handler for ``lawvm fi-he-branch``."""
    year = int(args.year)
    number = int(args.number)
    lang = args.lang or "fin"
    dest = args.dest or _DEFAULT_FARCHIVE
    result = run_he_branch(
        year,
        number,
        lang=lang,
        farchive_path=dest,
        adjudicate=bool(args.adjudicate),
        materialize=bool(args.materialize),
    )
    if args.json:
        pkg = result.package
        payload = {
            "proposal_id": result.proposal_id,
            "effect_execution_authorization": pkg.effect_execution_authorization,
            "branches": [
                {
                    "branch_id": br.branch_id,
                    "condition": br.condition,
                    "ops": [
                        {
                            "action": op.action,
                            "target_statute_id": op.target_statute_id,
                            "target_provision_ref": op.target_provision_ref,
                            "assurance_tier": op.assurance_tier.name,
                        }
                        for op in br.candidate_ops
                    ],
                }
                for br in pkg.branches
            ],
            "materialized": list(result.materialized),
            "findings": list(pkg.findings) + list(result.findings),
            "failures": [failure.to_dict() for failure in result.failures],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_render_text(result))
