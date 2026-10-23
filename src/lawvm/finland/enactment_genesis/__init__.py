"""Observation-only Finland enactment-genesis shadow computation and checkers.

Implements ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §14 step 3 shadow: consume a
frozen Produced base-source-set and a checked exact source-topology
computation, elaborate role-level and structural observation terminals, build
a genesis programme observation, and independently check it. Emission remains
BANK; no ``CheckedFinlandBaseOrigin`` mint, no serving ``initial_state``
cutover, no chapter-seed / replay / timeline / PIT / oracle wiring.
"""

from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    FinlandBaseElaborationAccount,
    FinlandBaseElaborationComputation,
    FinlandEnactmentGenesisAccount,
    FinlandEnactmentGenesisComputation,
    GenesisMemberRow,
    GenesisMemberTerminal,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationDispositionRow,
    InterpretationObservationFacet,
    InterpretationResidualDecision,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    InterpretationSupportEdgeRow,
    LegalContentContributionRow,
    PredecessorDeltaClass,
    PredecessorDeltaRow,
    SectionNodeCandidateRow,
    SourceOccurrenceRow,
    SourceOccurrenceTerminal,
    SourceToGenesisCrosswalkRow,
    StructuralDispositionRuleId,
    StructuralSourceOccurrenceRow,
    TransparentCarrierProposalRow,
)
from lawvm.finland.enactment_genesis.check import (
    EnactmentGenesisCheckFinding,
    EnactmentGenesisCheckViolation,
    check_finland_base_elaboration,
    check_finland_enactment_genesis,
)
from lawvm.finland.enactment_genesis.compare import (
    classify_predecessor_deltas,
    member_observation_fingerprint,
)
from lawvm.finland.enactment_genesis.compute import compute_finland_enactment_genesis
from lawvm.finland.enactment_genesis.elaboration import (
    compute_finland_base_elaboration,
)
from lawvm.finland.enactment_genesis.interpretation_check import (
    InterpretationObservationCheckViolation,
    check_interpretation_observation,
)
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V0,
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FinlandEnactmentGenesisRequest,
    FinlandRevisionSyntaxBinding,
    PredecessorObservationKind,
    PredecessorObservationRow,
    make_enactment_genesis_request,
)

__all__ = (
    "EnactmentGenesisCheckFinding",
    "EnactmentGenesisCheckViolation",
    "EnactmentGenesisFrontierTerminal",
    "EnactmentGenesisFullWorkClaim",
    "EnactmentGenesisOutcome",
    "FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V0",
    "FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1",
    "FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0",
    "FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0",
    "FinlandBaseElaborationAccount",
    "FinlandBaseElaborationComputation",
    "FinlandEnactmentGenesisAccount",
    "FinlandEnactmentGenesisComputation",
    "FinlandEnactmentGenesisRequest",
    "FinlandRevisionSyntaxBinding",
    "GenesisMemberRow",
    "GenesisMemberTerminal",
    "InterpretationCandidateKind",
    "InterpretationDispositionKind",
    "InterpretationDispositionRow",
    "InterpretationObservationCheckViolation",
    "InterpretationObservationFacet",
    "InterpretationResidualDecision",
    "InterpretationResidualRuleId",
    "InterpretationResidualScopeKind",
    "InterpretationResidualWitnessRow",
    "InterpretationSupportEdgeRow",
    "LegalContentContributionRow",
    "PredecessorDeltaClass",
    "PredecessorDeltaRow",
    "PredecessorObservationKind",
    "PredecessorObservationRow",
    "SectionNodeCandidateRow",
    "SourceOccurrenceRow",
    "SourceOccurrenceTerminal",
    "SourceToGenesisCrosswalkRow",
    "StructuralDispositionRuleId",
    "StructuralSourceOccurrenceRow",
    "TransparentCarrierProposalRow",
    "check_finland_base_elaboration",
    "check_finland_enactment_genesis",
    "check_interpretation_observation",
    "classify_predecessor_deltas",
    "compute_finland_base_elaboration",
    "compute_finland_enactment_genesis",
    "make_enactment_genesis_request",
    "member_observation_fingerprint",
)
