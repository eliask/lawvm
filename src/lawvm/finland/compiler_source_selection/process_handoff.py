"""Process WAIST #1 selected-compiler-source handoff (W3A C1).

Validates the staged admission against the receiving process invocation and
completes one §13.3 selected compilation terminal. Does not mint replay
authority; CONSUMABLE is not mutation authorization.
"""

from dataclasses import dataclass, replace

from lawvm.core.compile_result import StrictProfile
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import SourceReadProduced, SourceReadResult
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.finland.compiler_source_selection.admit_staged_input import (
    StagedCompilerSourceAdmission,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.check_selected_read import (
    check_selected_source_read_binding,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputOutcome,
    SelectedCompilerSourceInput,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    isolate_raw_source_correction_disposition,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    OpenSelectedCompilerSourceCompilationSlot,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    bind_policy_on_open_slot,
    complete_open_selected_compilation_account,
    seed_open_selected_compilation_account,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.statute import StatuteContext
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)


def _finland_work_canonical_id(value: str) -> str:
    """Normalize year/num and num/year Finland ids to one work canonical id."""
    if "/" not in value:
        return value
    left, right = value.split("/", 1)
    if left.isdigit() and right.isdigit():
        if len(left) == 4:
            return finland_sid_to_work_ref(value).canonical_id
        if len(right) == 4:
            return finland_sid_to_work_ref(f"{right}/{left}").canonical_id
    return value


@dataclass(slots=True)
class SelectedCompilationAttemptBinding:
    """Mutable selected-attempt owner for one bound process invocation."""

    handoff: StagedCompilerSourceAdmission
    slot: OpenSelectedCompilerSourceCompilationSlot
    account: SelectedCompilerSourceCompilationAccount | None = None
    effective_profile: StrictProfile | None = None

    @property
    def staged_result(self) -> SourceReadResult:
        return self.handoff.staged_result

    def ensure_open(self) -> OpenSelectedCompilerSourceCompilationSlot:
        if self.account is not None:
            raise RuntimeError(
                "selected compilation binding already completed; refusing second seed"
            )
        return self.slot

    def complete(
        self,
        *,
        outcome: SelectedSourceCompilationOutcome,
        detail: str | None = None,
        occurrence_count: int | None = None,
        replace_existing: bool = False,
    ) -> SelectedCompilerSourceCompilationAccount:
        if self.account is not None and not replace_existing:
            return self.account
        account = complete_open_selected_compilation_account(
            self.slot,
            outcome=outcome,
            detail=detail,
            occurrence_count=occurrence_count,
        )
        self.account = account
        return account


def seed_selected_compilation_binding(
    handoff: StagedCompilerSourceAdmission,
    *,
    amendment_id: str,
    parent_id: str,
) -> SelectedCompilationAttemptBinding:
    """Seed the open §13.3 slot from the request handoff (before resolve)."""
    use = handoff.input_computation.read_account.request.selected_use
    selected_id = use.selected_amendment_id or amendment_id
    affected = use.work_binding_affected or parent_id
    if not selected_id:
        selected_id = amendment_id
    if not affected:
        affected = parent_id if parent_id else amendment_id
    slot = seed_open_selected_compilation_account(
        selected_amendment_id=selected_id,
        parent_id=affected if affected else parent_id or selected_id,
    )
    read_root = handoff.input_computation.read_account.account_root
    input_root = (
        handoff.input_computation.input.input_root
        if handoff.input_computation.input is not None
        else None
    )
    slot = replace(
        slot,
        read_account_root=read_root,
        input_root=input_root,
        parent_id=parent_id if parent_id else slot.parent_id,
    )
    return SelectedCompilationAttemptBinding(handoff=handoff, slot=slot)


def raise_selected_compilation_failure(
    binding: SelectedCompilationAttemptBinding,
    *,
    outcome: SelectedSourceCompilationOutcome,
    detail: str,
    cause: BaseException | None = None,
) -> None:
    account = binding.complete(outcome=outcome, detail=detail)
    failure = SelectedCompilerSourceCompilationFailure(
        account=account,
        staged_result=binding.staged_result,
        detail=detail,
    )
    if cause is not None:
        raise failure from cause
    raise failure


@dataclass(frozen=True, slots=True)
class SelectedHandoffGateRefusal:
    """Named selected-lane refusal completed before PAC acquire."""

    outcome: SelectedSourceCompilationOutcome
    detail: str


@dataclass(frozen=True, slots=True)
class SelectedHandoffReady:
    """Verified selected bytes ready for ProcessAcquisitionContext inject."""

    xml_bytes: bytes
    source_read_witness: SourceWitness | DigestWitness
    source_admission: SourceBundleAdmission
    effective_profile: StrictProfile
    selected_input: SelectedCompilerSourceInput


def _join_envelope_bytes(handoff: StagedCompilerSourceAdmission) -> str | None:
    staged = handoff.staged_result
    if type(staged) is not SourceReadResult:
        return "handoff staged_result is not SourceReadResult"
    if type(staged.value) is SourceReadProduced:
        produced_bytes = staged.value.data
        if handoff.owned_bytes is not None and produced_bytes != handoff.owned_bytes:
            return "handoff owned_bytes disagree with staged produced bytes"
        if (
            handoff.input_computation.input is not None
            and produced_bytes != handoff.input_computation.input.owned_bytes
        ):
            return "nominal input owned_bytes disagree with staged produced bytes"
    return None


def evaluate_selected_process_handoff_gates(
    *,
    binding: SelectedCompilationAttemptBinding,
    amendment_id: str,
    parent_id: str,
    ctx: StatuteContext,
    strict_profile: StrictProfile | None,
    expression_source_pair: object | None,
    expression_source_gap: object | None,
) -> SelectedHandoffGateRefusal | SelectedHandoffReady:
    """Run §§1–3 handoff gates. Caller must not PAC-acquire on refusal."""
    handoff = binding.handoff
    slot = binding.ensure_open()
    use = handoff.input_computation.read_account.request.selected_use

    if expression_source_pair is not None or expression_source_gap is not None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane refuses expression_source_pair and "
                "expression_source_gap (C1 initial family)"
            ),
        )

    if strict_profile is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires an explicit StrictProfile "
                "(no default substitution)"
            ),
        )

    if use.selected_amendment_id != amendment_id:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected amendment_id disagrees with process amendment_id: "
                f"{use.selected_amendment_id!r} != {amendment_id!r}"
            ),
        )

    if use.work_binding_affected != parent_id:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected affected work disagrees with process parent_id: "
                f"{use.work_binding_affected!r} != {parent_id!r}"
            ),
        )

    if ctx.id and _finland_work_canonical_id(ctx.id) != _finland_work_canonical_id(
        parent_id
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "statute context id disagrees with process parent_id: "
                f"{ctx.id!r} != {parent_id!r}"
            ),
        )

    if use.role != "amendment_instruction_source":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=f"unsupported selected instruction role: {use.role!r}",
        )
    if use.expression_language != "fi":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires expression_language='fi'; "
                f"got {use.expression_language!r}"
            ),
        )
    if use.source_unit_scope != "amendment_instruction_xml":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires amendment_instruction_xml scope; "
                f"got {use.source_unit_scope!r}"
            ),
        )

    envelope_error = _join_envelope_bytes(handoff)
    if envelope_error is not None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=envelope_error,
        )

    read_violations = check_selected_source_read_binding(
        handoff.input_computation.read_account
    )
    if read_violations:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected read binding check failed: "
                + ",".join(v.value for v in read_violations)
            ),
        )

    outcome = handoff.input_computation.outcome
    selected_input = handoff.input_computation.input
    if outcome is not CompilerSourceInputOutcome.CONSUMABLE:
        mapped = (
            SelectedSourceCompilationOutcome.READ_UNAVAILABLE
            if outcome is CompilerSourceInputOutcome.READ_UNAVAILABLE
            else SelectedSourceCompilationOutcome.READ_CONTRADICTED
            if outcome is CompilerSourceInputOutcome.READ_CONTRADICTED
            else SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
        )
        return SelectedHandoffGateRefusal(
            outcome=mapped,
            detail=(
                handoff.refusal_detail
                or f"selected handoff is not CONSUMABLE ({outcome.value})"
            ),
        )

    input_violations = check_selected_compiler_source_input(
        handoff.input_computation,
        owned_bytes=handoff.owned_bytes,
        source_witness=handoff.source_witness,
    )
    if input_violations:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected compiler-source input check failed: "
                + ",".join(v.value for v in input_violations)
            ),
        )
    if selected_input is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="CONSUMABLE handoff requires non-None nominal input",
        )
    if handoff.source_admission is None or handoff.source_witness is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
            detail="CONSUMABLE handoff requires staged witness and source admission",
        )

    xml_bytes = bytes(selected_input.owned_bytes)
    if content_digest_witness(xml_bytes).digest != selected_input.observed_content_digest:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="selected owned bytes disagree with observed content digest",
        )
    if not selected_input.content_digest_matches_selected_use():
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="selected input digest disagrees with selected use",
        )

    try:
        validate_fi_staged_source_binding(
            artifact_id=amendment_id,
            source_bytes=xml_bytes,
            staged_source_witness=handoff.source_witness,
            source_admission=handoff.source_admission,
        )
    except FiStagedSourceBindingInvalid as exc:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=f"staged source identity failed: {exc}",
        )

    effective = isolate_raw_source_correction_disposition(strict_profile)
    binding.slot = bind_policy_on_open_slot(
        slot,
        strict_profile=effective,
        input_root=selected_input.input_root,
        read_account_root=selected_input.read_account_root,
    )
    binding.effective_profile = effective
    return SelectedHandoffReady(
        xml_bytes=xml_bytes,
        source_read_witness=handoff.source_witness,
        source_admission=handoff.source_admission,
        effective_profile=effective,
        selected_input=selected_input,
    )


def complete_selected_binding_for_exception(
    binding: SelectedCompilationAttemptBinding,
    error: BaseException,
) -> SelectedCompilerSourceCompilationAccount:
    """Complete or replace the selected slot after a post-seed raise."""
    detail = f"{type(error).__name__}: {error}"
    return binding.complete(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
        detail=detail[:400],
        replace_existing=True,
    )


def mirror_selected_account_to_sink(
    account: SelectedCompilerSourceCompilationAccount,
    sink: list[SelectedCompilerSourceCompilationAccount] | None,
) -> None:
    if sink is None:
        return
    if account in sink:
        return
    sink.append(account)
