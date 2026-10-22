"""Nominal immutable compiler-source input (W3A step 5 carrier; no PAC cutover).

Built only from a PRODUCED selected-read account plus owned bytes. Does not
construct ``ProcessAcquisitionContext`` or delete choosers.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadAccount,
    SelectedSourceReadOutcome,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandSelectedCompilerSourceUse,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.substrate.roots import leaf_hash


class CompilerSourceInputOutcome(StrEnum):
    CONSUMABLE = "SelectedCompilerSourceInputConsumable"
    READ_UNAVAILABLE = "SelectedCompilerSourceInputReadUnavailable"
    READ_CONTRADICTED = "SelectedCompilerSourceInputReadContradicted"
    WITHHELD = "SelectedCompilerSourceInputWithheld"


@dataclass(frozen=True, slots=True)
class SelectedCompilerSourceInput:
    """Owned bytes bound to one selected use — nominal compiler handoff value."""

    selected_use: FinlandSelectedCompilerSourceUse
    owned_bytes: bytes
    expected_content_digest: str
    observed_content_digest: str
    read_account_root: str
    source_witness: SourceWitness
    input_root: str

    def content_digest_matches_selected_use(self) -> bool:
        return (
            self.expected_content_digest == self.selected_use.content_digest
            and self.observed_content_digest == self.selected_use.content_digest
        )


@dataclass(frozen=True, slots=True)
class CompilerSourceInputComputation:
    outcome: CompilerSourceInputOutcome
    input: SelectedCompilerSourceInput | None
    read_account: SelectedSourceReadAccount


_COMPILER_INPUT_POLICY_ID = "fi_w3a_selected_compiler_input_semantic_v1"


def _input_root(
    selected_use: FinlandSelectedCompilerSourceUse,
    *,
    expected_content_digest: str,
    observed_content_digest: str,
) -> str:
    # Semantic compiler-input root excludes operational replica/account roots
    # (LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md §13.3).
    return leaf_hash(
        "fi.w3a.selected_compiler_source_input",
        {
            "selected_use_root": selected_use.selected_use_root,
            "selected_amendment_id": selected_use.selected_amendment_id,
            "selected_revision_id": selected_use.selected_revision_id,
            "expected_content_digest": expected_content_digest,
            "observed_content_digest": observed_content_digest,
            "expression_language": selected_use.expression_language,
            "policy": _COMPILER_INPUT_POLICY_ID,
        },
    )


def build_selected_compiler_source_input(
    *,
    owned_bytes: bytes,
    source_witness: SourceWitness,
    read_account: SelectedSourceReadAccount,
) -> CompilerSourceInputComputation:
    """Admit nominal compiler input only when the selected-read account is PRODUCED."""
    if read_account.outcome is SelectedSourceReadOutcome.UNAVAILABLE:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.READ_UNAVAILABLE,
            input=None,
            read_account=read_account,
        )
    if read_account.outcome is SelectedSourceReadOutcome.CONTRADICTED:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.READ_CONTRADICTED,
            input=None,
            read_account=read_account,
        )
    if read_account.outcome is not SelectedSourceReadOutcome.PRODUCED:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.WITHHELD,
            input=None,
            read_account=read_account,
        )
    if read_account.semantic_digest is None:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.WITHHELD,
            input=None,
            read_account=read_account,
        )

    observed = content_digest_witness(owned_bytes).digest
    if observed != read_account.semantic_digest:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.READ_CONTRADICTED,
            input=None,
            read_account=read_account,
        )
    if observed != read_account.request.expected_content_digest:
        return CompilerSourceInputComputation(
            outcome=CompilerSourceInputOutcome.READ_CONTRADICTED,
            input=None,
            read_account=read_account,
        )

    selected_use = read_account.request.selected_use
    input_value = SelectedCompilerSourceInput(
        selected_use=selected_use,
        owned_bytes=owned_bytes,
        expected_content_digest=read_account.request.expected_content_digest,
        observed_content_digest=observed,
        read_account_root=read_account.account_root,
        source_witness=source_witness,
        input_root=_input_root(
            selected_use,
            expected_content_digest=read_account.request.expected_content_digest,
            observed_content_digest=observed,
        ),
    )
    return CompilerSourceInputComputation(
        outcome=CompilerSourceInputOutcome.CONSUMABLE,
        input=input_value,
        read_account=read_account,
    )
