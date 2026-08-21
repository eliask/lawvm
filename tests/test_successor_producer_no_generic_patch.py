"""SUCCESSOR-2: producer/checker outputs must not expose generic with_fields.

Pro review  §8 SUCCESSOR-2:
delete generic ``with_fields(**changes: object)`` from CNF check/result/
qualification/dossier types, public-claim evaluation/surface carriers,
capability profiles, and source-account/selection checker results.

Shared positive-pay tests in ``test_frozen_carrier_replace_successor.py`` are
owned by SUCCESSOR-1; this module inverts the producer-output contract here.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from lawvm.core.cnf_checker import (
    CNFExpectedUniverse,
    CNFIndependentCheckIssue,
    CNFIndependentCheckResult,
)
from lawvm.core.cnf_congruence import (
    CNFCongruenceResidual,
    CNFCongruenceResult,
    CNFTransitionAccount,
)
from lawvm.core.cnf_foundation import CNFCheckReport, CNFOneSidedDiagnostic
from lawvm.core.cnf_owner_frontier import (
    CNFReplayOwnerFrontier,
    CNFReplayOwnerFrontierBlocker,
)
from lawvm.core.cnf_replay_dossier import (
    CNFReplayDossier,
    CNFReplayDossierBlocker,
    CNFReplayDossierQualification,
)
from lawvm.core.cnf_selected_state_adapter import (
    CNFAdapterResidual,
    CNFSelectedStateAdapterResult,
)
from lawvm.core.cnf_selected_state_qualification import (
    CNFIdentityJoinRequirement,
    CNFQualificationBlocker,
    CNFSelectedStateOwnerCrosswalk,
    CNFSelectedStateOwnerCrosswalkRow,
    CNFSelectedStateQualification,
)
from lawvm.core.frontend_contract import CapabilityProfile
from lawvm.core.public_claim_evaluation import (
    AtomicClaimResult,
    ClaimContext,
    PublicClaimEvaluation,
    PublicClaimEvaluationRebuild,
    PublicClaimEvaluationRejection,
    PublicClaimEvaluationReport,
    PublicClaimPolicy,
    PublicClaimRule,
)
from lawvm.core.public_claim_surface import (
    ClaimDependencyObservation,
    PublicClaimBinding,
    PublicClaimContextProjection,
    PublicClaimImplicationRegistry,
    PublicClaimProjection,
    PublicClaimProjectionBatch,
    PublicClaimSurfaceResidual,
    PublicSchemaConsumerCrosswalk,
    PublicSchemaContextBinding,
    PublicSchemaDescriptor,
    PublicSchemaQualificationReport,
    PublicSchemaRegistry,
)
from lawvm.substrate.selection_certification_rc import (
    SelectionUniverseVerificationResultRC0,
)
from lawvm.substrate.selection_universe_checker_rc0 import (
    FiniteSelectionCheckResultRC0,
    SelectionCandidateUniverseCheckResultRC0,
)
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckIssue,
    SourceAccountCheckResult,
)
from lawvm.substrate.source_acquisition_crosswalk import (
    SourceAcquisitionCrosswalkCheckResult,
)
from scripts.inventory_frozen_carrier_successors import scan_with_register

_REPO_ROOT = Path(__file__).resolve().parents[1]

_OWNED_PRODUCER_CLASSES: tuple[type, ...] = (
    CNFExpectedUniverse,
    CNFIndependentCheckIssue,
    CNFIndependentCheckResult,
    CNFTransitionAccount,
    CNFCongruenceResidual,
    CNFCongruenceResult,
    CNFCheckReport,
    CNFOneSidedDiagnostic,
    CNFReplayOwnerFrontierBlocker,
    CNFReplayOwnerFrontier,
    CNFReplayDossier,
    CNFReplayDossierBlocker,
    CNFReplayDossierQualification,
    CNFAdapterResidual,
    CNFSelectedStateAdapterResult,
    CNFIdentityJoinRequirement,
    CNFSelectedStateOwnerCrosswalkRow,
    CNFSelectedStateOwnerCrosswalk,
    CNFQualificationBlocker,
    CNFSelectedStateQualification,
    ClaimContext,
    PublicClaimPolicy,
    PublicClaimRule,
    AtomicClaimResult,
    PublicClaimEvaluation,
    PublicClaimEvaluationRejection,
    PublicClaimEvaluationReport,
    PublicClaimEvaluationRebuild,
    PublicSchemaDescriptor,
    PublicSchemaRegistry,
    PublicSchemaConsumerCrosswalk,
    PublicSchemaQualificationReport,
    PublicSchemaContextBinding,
    PublicClaimContextProjection,
    PublicClaimImplicationRegistry,
    PublicClaimSurfaceResidual,
    ClaimDependencyObservation,
    PublicClaimBinding,
    PublicClaimProjection,
    PublicClaimProjectionBatch,
    CapabilityProfile,
    SourceAccountCheckIssue,
    SourceAccountCheckResult,
    SelectionCandidateUniverseCheckResultRC0,
    FiniteSelectionCheckResultRC0,
    SelectionUniverseVerificationResultRC0,
    SourceAcquisitionCrosswalkCheckResult,
)

_OWNED_MODULES: tuple[str, ...] = (
    "src/lawvm/core/cnf_checker.py",
    "src/lawvm/core/cnf_congruence.py",
    "src/lawvm/core/cnf_foundation.py",
    "src/lawvm/core/cnf_owner_frontier.py",
    "src/lawvm/core/cnf_replay_dossier.py",
    "src/lawvm/core/cnf_selected_state_adapter.py",
    "src/lawvm/core/cnf_selected_state_qualification.py",
    "src/lawvm/core/public_claim_evaluation/__init__.py",
    "src/lawvm/core/public_claim_surface.py",
    "src/lawvm/core/frontend_contract.py",
    "src/lawvm/substrate/source_account_checker.py",
    "src/lawvm/substrate/selection_universe_checker_rc0.py",
    "src/lawvm/substrate/selection_certification_rc.py",
    "src/lawvm/substrate/source_acquisition_crosswalk.py",
)

_OWNED_INVENTORY_KEYS: tuple[str, ...] = (
    "lawvm.core.cnf_checker:CNFExpectedUniverse",
    "lawvm.core.cnf_checker:CNFIndependentCheckIssue",
    "lawvm.core.cnf_checker:CNFIndependentCheckResult",
    "lawvm.core.cnf_congruence:CNFTransitionAccount",
    "lawvm.core.cnf_congruence:CNFCongruenceResidual",
    "lawvm.core.cnf_congruence:CNFCongruenceResult",
    "lawvm.core.cnf_foundation:CNFCheckReport",
    "lawvm.core.cnf_foundation:CNFOneSidedDiagnostic",
    "lawvm.core.cnf_owner_frontier:CNFReplayOwnerFrontierBlocker",
    "lawvm.core.cnf_owner_frontier:CNFReplayOwnerFrontier",
    "lawvm.core.cnf_replay_dossier:CNFReplayDossier",
    "lawvm.core.cnf_replay_dossier:CNFReplayDossierBlocker",
    "lawvm.core.cnf_replay_dossier:CNFReplayDossierQualification",
    "lawvm.core.cnf_selected_state_adapter:CNFAdapterResidual",
    "lawvm.core.cnf_selected_state_adapter:CNFSelectedStateAdapterResult",
    "lawvm.core.cnf_selected_state_qualification:CNFIdentityJoinRequirement",
    "lawvm.core.cnf_selected_state_qualification:CNFSelectedStateOwnerCrosswalkRow",
    "lawvm.core.cnf_selected_state_qualification:CNFSelectedStateOwnerCrosswalk",
    "lawvm.core.cnf_selected_state_qualification:CNFQualificationBlocker",
    "lawvm.core.cnf_selected_state_qualification:CNFSelectedStateQualification",
    "lawvm.core.public_claim_evaluation.__init__:ClaimContext",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimPolicy",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimRule",
    "lawvm.core.public_claim_evaluation.__init__:AtomicClaimResult",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimEvaluation",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimEvaluationRejection",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimEvaluationReport",
    "lawvm.core.public_claim_evaluation.__init__:PublicClaimEvaluationRebuild",
    "lawvm.core.public_claim_surface:PublicSchemaDescriptor",
    "lawvm.core.public_claim_surface:PublicSchemaRegistry",
    "lawvm.core.public_claim_surface:PublicSchemaConsumerCrosswalk",
    "lawvm.core.public_claim_surface:PublicSchemaQualificationReport",
    "lawvm.core.public_claim_surface:PublicSchemaContextBinding",
    "lawvm.core.public_claim_surface:PublicClaimContextProjection",
    "lawvm.core.public_claim_surface:PublicClaimImplicationRegistry",
    "lawvm.core.public_claim_surface:PublicClaimSurfaceResidual",
    "lawvm.core.public_claim_surface:ClaimDependencyObservation",
    "lawvm.core.public_claim_surface:PublicClaimBinding",
    "lawvm.core.public_claim_surface:PublicClaimProjection",
    "lawvm.core.public_claim_surface:PublicClaimProjectionBatch",
    "lawvm.core.frontend_contract:CapabilityProfile",
    "lawvm.substrate.source_account_checker:SourceAccountCheckIssue",
    "lawvm.substrate.source_account_checker:SourceAccountCheckResult",
    "lawvm.substrate.selection_universe_checker_rc0:SelectionCandidateUniverseCheckResultRC0",
    "lawvm.substrate.selection_universe_checker_rc0:FiniteSelectionCheckResultRC0",
    "lawvm.substrate.selection_certification_rc:SelectionUniverseVerificationResultRC0",
    "lawvm.substrate.source_acquisition_crosswalk:SourceAcquisitionCrosswalkCheckResult",
)


@pytest.mark.parametrize("cls", _OWNED_PRODUCER_CLASSES, ids=lambda c: c.__name__)
def test_owned_producer_class_lacks_with_fields(cls: type) -> None:
    assert "with_fields" not in vars(cls)
    with pytest.raises(AttributeError):
        object.__getattribute__(cls, "with_fields")


@pytest.mark.parametrize("rel_path", _OWNED_MODULES)
def test_owned_module_ast_has_no_with_fields_method(rel_path: str) -> None:
    tree = ast.parse((_REPO_ROOT / rel_path).read_text(encoding="utf-8"))
    hits: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "with_fields":
                hits.append(f"{node.name}.with_fields")
    assert hits == [], f"{rel_path} still defines: {hits}"


def test_inventory_named_successor_methods_exclude_with_fields() -> None:
    records, _summary, _register = scan_with_register()
    by_key = {record.key: record for record in records}
    missing = [key for key in _OWNED_INVENTORY_KEYS if key not in by_key]
    assert missing == [], f"owned inventory keys missing from census: {missing}"
    still_paid = [
        key
        for key in _OWNED_INVENTORY_KEYS
        if "with_fields" in by_key[key].named_successor_methods
    ]
    assert still_paid == [], (
        "owned producer carriers must not advertise with_fields:\n  "
        + "\n  ".join(still_paid)
    )


def test_owned_class_count_matches_deleted_method_census() -> None:
    assert len(_OWNED_PRODUCER_CLASSES) == 47
    assert len(_OWNED_INVENTORY_KEYS) == 47
    assert len({c.__name__ for c in _OWNED_PRODUCER_CLASSES}) == 47
