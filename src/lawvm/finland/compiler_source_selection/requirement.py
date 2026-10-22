"""Candidate-neutral compiler-source requirements (Finland W3A vertical).

A requirement names a compiler need — not a candidate, not a parse success,
and not an oracle agreement. See
``notes/LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md`` §3.1 and §19.
"""

from dataclasses import dataclass
from typing import Literal

RequirementRole = Literal["amendment_instruction_source"]


@dataclass(frozen=True, slots=True)
class CompilerSourceCompilationClaim:
    """Exact frontend compilation claim that owns the requirement set."""

    profile_id: str
    affected_work_id: str
    amending_work_id: str
    tip_pin: str
    currentness_required: bool = False


@dataclass(frozen=True, slots=True)
class CompilerSourceRequirement:
    """One candidate-neutral required use."""

    requirement_id: str
    role: RequirementRole
    work_binding_amending: str
    work_binding_affected: str
    expression_language: str
    source_unit_scope: str


@dataclass(frozen=True, slots=True)
class CompilerSourceRequirementSet:
    """Closed requirement population for one compilation claim."""

    claim: CompilerSourceCompilationClaim
    requirements: tuple[CompilerSourceRequirement, ...]

    def __post_init__(self) -> None:
        if not self.requirements:
            raise ValueError("CompilerSourceRequirementSet requires ≥1 requirement")
        ids = [r.requirement_id for r in self.requirements]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate requirement_id in requirement set")


# Tip pin for the first maintained profile (post nine-commit wave).
_W3A_TIP_PIN = "eb139d564b24c9c9d91dcc74253c01aa3646a3ec"


FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0 = CompilerSourceRequirementSet(
    claim=CompilerSourceCompilationClaim(
        profile_id="fi_amendment_instruction_w3a_primary_v0",
        affected_work_id="2023/127",
        amending_work_id="2026/87",
        tip_pin=_W3A_TIP_PIN,
        currentness_required=False,
    ),
    requirements=(
        CompilerSourceRequirement(
            requirement_id="req:fi_amendment_instruction:2026/87→2023/127",
            role="amendment_instruction_source",
            work_binding_amending="2026/87",
            work_binding_affected="2023/127",
            expression_language="fi",
            source_unit_scope="amendment_instruction_xml",
        ),
    ),
)


FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0 = CompilerSourceRequirementSet(
    claim=CompilerSourceCompilationClaim(
        profile_id="fi_amendment_instruction_w3a_replication_v0",
        affected_work_id="2024/716",
        amending_work_id="2026/100",
        tip_pin=_W3A_TIP_PIN,
        currentness_required=False,
    ),
    requirements=(
        CompilerSourceRequirement(
            requirement_id="req:fi_amendment_instruction:2026/100→2024/716",
            role="amendment_instruction_source",
            work_binding_amending="2026/100",
            work_binding_affected="2024/716",
            expression_language="fi",
            source_unit_scope="amendment_instruction_xml",
        ),
    ),
)
