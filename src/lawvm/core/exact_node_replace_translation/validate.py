"""Translation-validate production exact REPLACE transitions against reference.

Runs the live exact-node replacement checker production checker as one trust cut and the constructive
reference semantics as a deliberately different cut.  Emits a typed
non-authorizing account.  Agreement is evidence only — never admission,
mutation, replay, portable permit, or serving authority.

May wrap/call ``check_exact_node_replace_transition``; must not duplicate that
checker's implementation as the reference cut.
"""

from lawvm.core.exact_node_replace_check import (
    Checked,
    ExactNodeReplaceTransition,
    check_exact_node_replace_transition,
)
from lawvm.core.exact_node_replace_translation.carriers import (
    ExactNodeReplaceTranslationAccount,
    ReferenceHolds,
    ReferenceReject,
    TranslationBothReject,
    TranslationCutDivergence,
    TranslationCutsAgree,
    TranslationValidationResult,
)
from lawvm.core.exact_node_replace_translation.reference import (
    match_transition_to_closed_replace_reference,
)


def _disposition_name[T](result: T) -> str:
    return type(result).__name__


def compose_translation_validation(
    *,
    production_accepted: bool,
    production_name: str,
    reference_result: ReferenceHolds | ReferenceReject,
) -> TranslationValidationResult:
    """Compose the differential disposition without re-running either cut."""

    reference_holds = type(reference_result) is ReferenceHolds
    if production_accepted and reference_holds:
        return TranslationCutsAgree()
    if production_accepted and not reference_holds:
        if type(reference_result) is not ReferenceReject:
            raise TypeError(
                "reference result must be ReferenceReject when reference_holds is false"
            )
        return TranslationCutDivergence(
            detail=(
                "production checker accepted but reference semantics rejected "
                f"({reference_result.residual_kind})"
            ),
            production_disposition=production_name,
            reference_disposition=(
                f"ReferenceReject:{reference_result.residual_kind}"
            ),
        )
    if (not production_accepted) and reference_holds:
        return TranslationCutDivergence(
            detail=(
                "reference semantics held but production checker rejected "
                f"({production_name})"
            ),
            production_disposition=production_name,
            reference_disposition="ReferenceHolds",
        )
    reference_disposition = (
        f"ReferenceReject:{reference_result.residual_kind}"
        if type(reference_result) is ReferenceReject
        else _disposition_name(reference_result)
    )
    return TranslationBothReject(
        detail=(
            "both trust cuts rejected the transition "
            f"(production={production_name}, reference={reference_disposition})"
        ),
        production_disposition=production_name,
        reference_disposition=reference_disposition,
    )


def translation_validate_exact_node_replace_transition(
    transition: ExactNodeReplaceTransition,
) -> ExactNodeReplaceTranslationAccount:
    """Differentially validate one detached exact whole-node REPLACE transition.

    Production cut: ``check_exact_node_replace_transition`` (exact-node replacement checker).
    Reference cut: ``match_transition_to_closed_replace_reference``.
    """

    if type(transition) is not ExactNodeReplaceTransition:
        raise TypeError("transition must be exactly ExactNodeReplaceTransition")

    production = check_exact_node_replace_transition(transition)
    reference = match_transition_to_closed_replace_reference(transition)
    production_name = _disposition_name(production)
    if type(reference) is not ReferenceReject and type(reference) is not ReferenceHolds:
        raise TypeError("reference cut must return ReferenceMatchResult")
    validation = compose_translation_validation(
        production_accepted=type(production) is Checked,
        production_name=production_name,
        reference_result=reference,
    )
    return ExactNodeReplaceTranslationAccount(
        transition=transition,
        production_result_name=production_name,
        reference_result=reference,
        validation=validation,
    )


def require_translation_cuts_agree(
    transition: ExactNodeReplaceTransition,
) -> TranslationCutsAgree:
    """Fail closed unless both trust cuts accept.  Evidence only — no authority."""

    account = translation_validate_exact_node_replace_transition(transition)
    if type(account.validation) is not TranslationCutsAgree:
        raise ExactNodeReplaceTranslationRejected(account=account)
    validation = account.validation
    if (
        validation.replay_authorized
        or validation.authorizes_mutation
        or validation.grants_execution_permit
    ):
        raise RuntimeError("translation agreement must remain nonauthorizing")
    return validation


class ExactNodeReplaceTranslationRejected(Exception):
    """Translation validation did not reach ``TranslationCutsAgree``."""

    def __init__(self, *, account: ExactNodeReplaceTranslationAccount) -> None:
        self.account = account
        super().__init__(self.detail_text())

    def detail_text(self) -> str:
        validation = self.account.validation
        name = type(validation).__name__
        detail = validation.detail
        if type(detail) is not str or not detail:
            return f"exact_node_replace_translation rejected: {name}"
        return f"exact_node_replace_translation rejected: {name}: {detail}"[:400]
