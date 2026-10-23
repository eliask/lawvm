"""Nominal immutable compiler-source input (selected-read → process handoff).

Built from a PRODUCED selected-read account plus owned bytes. Effective
StrictProfile fingerprint is bound into input identity before consumption.
Does not construct ``ProcessAcquisitionContext`` or delete choosers.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Mapping, cast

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

PolicyFingerprint = tuple[tuple[str, bool | str], ...]


class CompilerSourceInputOutcome(StrEnum):
    CONSUMABLE = "SelectedCompilerSourceInputConsumable"
    READ_UNAVAILABLE = "SelectedCompilerSourceInputReadUnavailable"
    READ_CONTRADICTED = "SelectedCompilerSourceInputReadContradicted"
    WITHHELD = "SelectedCompilerSourceInputWithheld"


def _canonical_fingerprint(
    payload: Mapping[str, bool | str] | PolicyFingerprint | None,
) -> PolicyFingerprint | None:
    if payload is None:
        return None
    if type(payload) is tuple:
        return tuple(sorted(cast(PolicyFingerprint, payload)))
    return tuple(sorted(cast(Mapping[str, bool | str], payload).items(), key=lambda i: i[0]))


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
    effective_policy_fingerprint: PolicyFingerprint | None = None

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


_COMPILER_INPUT_POLICY_ID = "fi_selected_compiler_input_semantic_v1"


def compute_selected_compiler_source_input_root(
    selected_use: FinlandSelectedCompilerSourceUse,
    *,
    expected_content_digest: str,
    observed_content_digest: str,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None,
) -> str:
    """Semantic compiler-input root (program §13.3); excludes operational replicas."""
    fingerprint = _canonical_fingerprint(effective_policy_fingerprint)
    return leaf_hash(
        "fi.selected_compiler_source_input",
        {
            "selected_use_root": selected_use.selected_use_root,
            "selected_amendment_id": selected_use.selected_amendment_id,
            "selected_revision_id": selected_use.selected_revision_id,
            "expected_content_digest": expected_content_digest,
            "observed_content_digest": observed_content_digest,
            "expression_language": selected_use.expression_language,
            "policy": _COMPILER_INPUT_POLICY_ID,
            "effective_policy_fingerprint": fingerprint,
        },
    )


def bind_effective_policy_on_selected_compiler_source_input(
    selected_input: SelectedCompilerSourceInput,
    *,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint,
) -> SelectedCompilerSourceInput:
    """Rebind nominal input identity to the exact effective compilation profile."""
    fingerprint = _canonical_fingerprint(effective_policy_fingerprint)
    if fingerprint is None:
        raise ValueError("effective_policy_fingerprint required for policy-bound input")
    return replace(
        selected_input,
        effective_policy_fingerprint=fingerprint,
        input_root=compute_selected_compiler_source_input_root(
            selected_input.selected_use,
            expected_content_digest=selected_input.expected_content_digest,
            observed_content_digest=selected_input.observed_content_digest,
            effective_policy_fingerprint=fingerprint,
        ),
    )


def build_selected_compiler_source_input(
    *,
    owned_bytes: bytes,
    source_witness: SourceWitness,
    read_account: SelectedSourceReadAccount,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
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
    fingerprint = _canonical_fingerprint(effective_policy_fingerprint)
    input_value = SelectedCompilerSourceInput(
        selected_use=selected_use,
        owned_bytes=owned_bytes,
        expected_content_digest=read_account.request.expected_content_digest,
        observed_content_digest=observed,
        read_account_root=read_account.account_root,
        source_witness=source_witness,
        effective_policy_fingerprint=fingerprint,
        input_root=compute_selected_compiler_source_input_root(
            selected_use,
            expected_content_digest=read_account.request.expected_content_digest,
            observed_content_digest=observed,
            effective_policy_fingerprint=fingerprint,
        ),
    )
    return CompilerSourceInputComputation(
        outcome=CompilerSourceInputOutcome.CONSUMABLE,
        input=input_value,
        read_account=read_account,
    )
