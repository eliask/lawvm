"""Observation-only Finland enactment-genesis shadow computation and checkers.

Implements ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §14 step 3 shadow: consume a
frozen Produced base-source-set, elaborate legal-content rows, build a genesis
programme observation, and independently check it. Emission remains BANK; no
``CheckedFinlandBaseOrigin`` mint, no serving ``initial_state`` cutover, no
chapter-seed / replay / timeline / PIT / oracle wiring.
"""

from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FinlandBaseElaborationAccount,
    FinlandBaseElaborationComputation,
    FinlandEnactmentGenesisAccount,
    FinlandEnactmentGenesisComputation,
    GenesisMemberRow,
    GenesisMemberTerminal,
    LegalContentContributionRow,
    PredecessorDeltaClass,
    PredecessorDeltaRow,
    SourceOccurrenceRow,
    SourceOccurrenceTerminal,
    SourceToGenesisCrosswalkRow,
)
from lawvm.finland.enactment_genesis.check import (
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
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FinlandEnactmentGenesisRequest,
    PredecessorObservationKind,
    PredecessorObservationRow,
    make_enactment_genesis_request,
)

__all__ = (
    "EnactmentGenesisCheckViolation",
    "EnactmentGenesisFrontierTerminal",
    "EnactmentGenesisFullWorkClaim",
    "EnactmentGenesisOutcome",
    "FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0",
    "FinlandBaseElaborationAccount",
    "FinlandBaseElaborationComputation",
    "FinlandEnactmentGenesisAccount",
    "FinlandEnactmentGenesisComputation",
    "FinlandEnactmentGenesisRequest",
    "GenesisMemberRow",
    "GenesisMemberTerminal",
    "LegalContentContributionRow",
    "PredecessorDeltaClass",
    "PredecessorDeltaRow",
    "PredecessorObservationKind",
    "PredecessorObservationRow",
    "SourceOccurrenceRow",
    "SourceOccurrenceTerminal",
    "SourceToGenesisCrosswalkRow",
    "check_finland_base_elaboration",
    "check_finland_enactment_genesis",
    "classify_predecessor_deltas",
    "compute_finland_base_elaboration",
    "compute_finland_enactment_genesis",
    "make_enactment_genesis_request",
    "member_observation_fingerprint",
)
