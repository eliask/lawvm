"""Focused Finland compiled exact-section Replace tests."""

import ast
import copy
import dataclasses
import datetime
import enum
import hashlib
import inspect
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Callable, NoReturn, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.canonical_intent import IntentKind, NodeTarget
from lawvm.core.effect_lifecycle import EffectLifecycleEvent, EffectRef, EffectRelation
from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.promotion_chain_carriers.execution_subject import closed_ir_projection
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.stage_result import StageResult
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
from lawvm.finland import amendment_member_effect as member_effect_owner
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    build_finland_amendment_member_effect_population,
    build_finland_member_payload_lookup_account,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.compiler_source_selection.admit_staged_input import (
    StagedCompilerSourceAdmission,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSubReference,
    source_expression_member_root,
)
from lawvm.finland.metadata import (
    get_johtolause_from_tree,
    get_johtolause_source_selection,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks, ProcessResultBuilder
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandFixedDatePlanRouteAdmissionError,
    FinlandFixedDatePlanRouteBlockReason,
    FinlandFixedDatePlanRouteBlocked,
    FinlandFixedDatePlanRouteDisagreement,
)
from lawvm.finland.source_coordinate_provenance import (
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.scope import SourceDescendantScopeResult
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionPopulation,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
)
from lawvm.finland.e2_shadow_history import FinlandE2ShadowHistory
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandCheckedActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanDisagreementCode,
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandActualEnactedFixedDatePlanVerificationDisagreement,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    FinlandActualEnactedFixedDateClosureProposition,
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanAccount,
    FinlandActualEnactedFixedDateW2ABinding,
    IncludedFixedDateOccurrence,
    PlanContradicted,
    PlanUnavailable,
    Produced,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    ConservedUpstreamResidualKind,
    FinlandCompiledApplicabilityStatus,
    FinlandCompiledContextualBindingNeed,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledExactSectionReplaceSourceClaims,
    FinlandCompiledLineageStatus,
    FinlandCompiledMemberSourceRelation,
    FinlandCompiledOccurrenceCoverage,
    FinlandCompiledOccurrenceIntrinsicCollision,
    FinlandCompiledSourceTemporalStatus,
    NonPositiveMember,
    _compile_positive_terminal,
    _success_pairs,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceDisagreementCode,
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
)
from lawvm.finland.effective_date_authority import FixedEntryIntoForceQualification
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from tests.test_fi_compiled_exact_section_replace_determinism import (
    _synthetic_population,
)

def _farchive_available() -> bool:
    candidate = resolve_farchive_path("finlex.farchive")[0]
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True



def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _selected_route_cases() -> tuple[
    tuple[str, str, FinlandSourceFormulaOccurrenceRequest], ...
]:
    """Return the two real selected-family route witnesses."""

    return (
        ("2026/87", "2023/127", _request()),
        (
            "2026/100",
            "2024/716",
            FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2026/100",
                affected_work_id="2024/716",
                labels=("1",),
            ),
        ),
    )


def _projection_plain(value: object) -> object:
    """Serialize the accepted-base parity surface without importing it."""

    if value is None or type(value) in (str, int, bool, float):
        return value
    if isinstance(value, enum.Enum):
        return {
            "enum": type(value).__qualname__,
            "value": _projection_plain(value.value),
        }
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if type(value) is IRNode:
        return closed_ir_projection(value)
    if type(value) is SourceDescendantScopeResult:
        return {
            "disposition": _projection_plain(value.disposition),
            "target_address": _projection_plain(value.target_address),
            "source_statute": value.source_statute,
            "source_text_hash": value.source_text_hash,
            "cue_text": value.cue_text,
        }
    if dataclasses.is_dataclass(value):
        return {
            field.name: _projection_plain(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        rows = [
            [_projection_plain(key), _projection_plain(item)]
            for key, item in value.items()
        ]
        return sorted(rows, key=lambda row: json.dumps(row[0], sort_keys=True))
    if isinstance(value, (list, tuple)):
        return [_projection_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        rows = [_projection_plain(item) for item in value]
        return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))
    raise TypeError(type(value))


def _projection_digest(value: object) -> str:
    encoded = json.dumps(
        _projection_plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


_ACCEPTED_BASE_87 = {
    "canonical_stages": "c9a89022778aba28cccc5e6576d479c52324f032c0eb01ffd70da1ed4d84046b",
    "effect_lifecycle_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "effect_relations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "findings": "9592ec39a53bd98398dc1cbfc35811e52b4066ed91e7395680f87ff4004c1fd4",
    "legal_operations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "migration_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "pit": "3f48b978dcd57265fb9835b7caea18b2730108333195872319dc626753cc4325",
    "source_effects": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "state_revision": "6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b",
    "state_revision_value": 1,
    "state_root": "fb5903e67131c115ad142649101c6bc65bc3c25ae75fa04ee858a614363c937b",
    "state_root_value": "sha256:13fb3896d4e9da95ed9b06a96b23b1312cfc72e828628bc97271567463c71335",
    "temporal_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "transition_consumers": "66468695e3872baa033801215f3dcc045e6e12ae9f8fff859e156ac88c88a8c1",
    "transition_populations": "98820ebb52740a08deb3b1f1ad5cbd269152e0f86752554827578c29e4751ac1",
    "versions": "1655639eda23e24be4837d5cf4471450efa2ecdb330e8bbe58c1d036e247b0b4",
}

_ACCEPTED_BASE_100 = {
    "canonical_stages": "c80c7480d3c4ed1e0fc0cbb8e9727ff207749d1b3502c6336d4fc875c55b9bee",
    "effect_lifecycle_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "effect_relations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "findings": "223b62e8706647ece28b4468d18ecdcf8efc01fc805483405218a970d1d23846",
    "legal_operations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "migration_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "pit": "2a32a266373777b5081cc48a9bb83ee6123e3db74c82b58703d92688b6d78c7e",
    "source_effects": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "state_revision": "6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b",
    "state_revision_value": 1,
    "state_root": "1d2ab68d83a41bbe045773519f729547866310cc56c937f1dfe071bd684dc163",
    "state_root_value": "sha256:a07ce53c77288bed2ff7278884ce813ebd1037b66274f155afb6a6061269e963",
    "temporal_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "transition_consumers": "40b465dcc9df990cee312b19b62fd23502fb8e848e1b4056ef041d19bf8416ca",
    "transition_populations": "b50df5a942745bf9cd16974ce94c843d5b2a0891695b11626645ddb0dc19d251",
    "versions": "a08cd930f8d1c193fe1930f436a65048d1bb505495349937500d96658989c9df",
}

_ACCEPTED_BASE_PROJECTIONS = {
    ("2026/87", False): {
        **_ACCEPTED_BASE_87,
        "e2_shadow_histories": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    },
    ("2026/87", True): {
        **_ACCEPTED_BASE_87,
        "e2_shadow_histories": "22e2e0a1342f463a6dbe79d87ffbd0b92ede2156bb418fd7e992580e91616f90",
    },
    ("2026/100", False): {
        **_ACCEPTED_BASE_100,
        "e2_shadow_histories": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    },
    ("2026/100", True): {
        **_ACCEPTED_BASE_100,
        "e2_shadow_histories": "3f932e757ad9c3897bca0551065059e5bca17d0f99f73c9991e1ae83720f3cf7",
    },
}

_VALIDATOR_BOUND_TRANSITION_PROJECTIONS = {
    ("2026/87", False): {
        "transition_consumers": "965742a2178dd680b84fc48ec3f679e26055b52d210e5d765b336df4f3d9692c",
        "transition_populations": "69ab94571e6e8c320ecda718dfbc98ac1fcc313f5f7e353749f0219e9c0427b4",
    },
    ("2026/87", True): {
        "transition_consumers": "965742a2178dd680b84fc48ec3f679e26055b52d210e5d765b336df4f3d9692c",
        "transition_populations": "69ab94571e6e8c320ecda718dfbc98ac1fcc313f5f7e353749f0219e9c0427b4",
        "e2_shadow_histories": "210925f5f375b901b8d52d2abdffeda508f3eebbefa54dd96c5c90509c92129a",
    },
    ("2026/100", False): {
        "transition_consumers": "f46fc7f2a725c5f655c6905c091afd8728f06b233bff4f60b9c99c97efc0b304",
        "transition_populations": "644f10ebf96339d376b1cb598b103d7ea391d557d2485c16a475faeac2fad8d9",
    },
    ("2026/100", True): {
        "transition_consumers": "f46fc7f2a725c5f655c6905c091afd8728f06b233bff4f60b9c99c97efc0b304",
        "transition_populations": "644f10ebf96339d376b1cb598b103d7ea391d557d2485c16a475faeac2fad8d9",
        "e2_shadow_histories": "1ddc8da85b4549a6531703f7be4ffaa4ce305e947db3c7ee31d4eead651f5a3c",
    },
}

_ACCEPTED_BASE_NONSELECTED_87 = {
    "canonical_stages": "df92f44be277d55a9797c1d875350158b59bcc84bde5269902aaa42e3033430c",
    "effect_lifecycle_events": "f0026460a17ab3d55543165d3a97188bb39ddbec0f2668c36b514d48d9836c65",
    "effect_relations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "findings": "6eca8bd35f9f198c8b03f4fd559abd1e6400f41435d5d4d45e635ca3cef2b9e4",
    "legal_operations": "fa1228dcc8eb1dc1ebc072c6b33f2f98419b095762d0db2a07fefd5b583d1d86",
    "migration_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "pit": "3f48b978dcd57265fb9835b7caea18b2730108333195872319dc626753cc4325",
    "source_effects": "463b47f7a8f8cd8c768339d6a0dde4660839c2549488ce6da2604ae5e88913da",
    "state_revision": "d4735e3a265e16eee03f59718b9b5d03019c07d8b6c51f90da3a666eec13ab35",
    "state_revision_value": 2,
    "state_root": "fb5903e67131c115ad142649101c6bc65bc3c25ae75fa04ee858a614363c937b",
    "state_root_value": "sha256:13fb3896d4e9da95ed9b06a96b23b1312cfc72e828628bc97271567463c71335",
    "temporal_events": "536e48d93c9245098f9bff3f64392659b6531934fc545d9df438eacd3bc6a3f7",
    "transition_consumers": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "transition_populations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "versions": "1655639eda23e24be4837d5cf4471450efa2ecdb330e8bbe58c1d036e247b0b4",
    "e2_shadow_histories": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
}

_ACCEPTED_BASE_NONSELECTED_100 = {
    "canonical_stages": "47db6eeaf83c8c4cf2faba9cd866b8cdc6cdc7a82cb9f266c459527498924a87",
    "effect_lifecycle_events": "47636ebf6eddc685030620e341b4cd323ccdea5e4c48e4f405eb121f45cbbcf3",
    "effect_relations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "findings": "9af9fb72071dcb65b3f15be2662ff1ca782292bfb1ebf16ec030cb0c78268eb3",
    "legal_operations": "0204a3fe6cbe3a247b467ac3f7503af80bab1eb1496aeb668bcf593046274f86",
    "migration_events": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "pit": "2a32a266373777b5081cc48a9bb83ee6123e3db74c82b58703d92688b6d78c7e",
    "source_effects": "ef403d575d40be8d3d672fbc95df0239c968857d9700343fb8396f67cec103be",
    "state_revision": "6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b",
    "state_revision_value": 1,
    "state_root": "1d2ab68d83a41bbe045773519f729547866310cc56c937f1dfe071bd684dc163",
    "state_root_value": "sha256:a07ce53c77288bed2ff7278884ce813ebd1037b66274f155afb6a6061269e963",
    "temporal_events": "2ae352d165691a384efeeaf9836caa6258f5a5204406f3ee7c83dbb75ac64e7f",
    "transition_consumers": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "transition_populations": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "versions": "a08cd930f8d1c193fe1930f436a65048d1bb505495349937500d96658989c9df",
    "e2_shadow_histories": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
}

_ACCEPTED_BASE_NONSELECTED = {
    ("2026/87", False): _ACCEPTED_BASE_NONSELECTED_87,
    ("2026/87", True): _ACCEPTED_BASE_NONSELECTED_87,
    ("2026/100", False): _ACCEPTED_BASE_NONSELECTED_100,
    ("2026/100", True): _ACCEPTED_BASE_NONSELECTED_100,
}


def _accepted_base_projection(
    *,
    surface: "_ProcessRouteSurface",
    parent_id: str,
    pit_date: str,
) -> dict[str, str | int]:
    """Project the candidate route in the same domains frozen from base."""

    values: dict[str, str | int] = {
        field.name: _projection_digest(getattr(surface, field.name))
        for field in dataclasses.fields(surface)
        if field.name != "e2_shadow_histories"
    }
    values["e2_shadow_histories"] = _projection_digest(
        surface.e2_shadow_histories
    )
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base = IRStatute(
        statute_id=context.id,
        title=context.title,
        body=context.base_ir,
    )
    compiled = compile_timelines_ex(
        base,
        list(surface.legal_operations),
        temporal_events=surface.temporal_events,
        migration_events=surface.migration_events,
    )
    materialized = materialize_pit_ex(compiled.timelines, pit_date, base=base)
    values["versions"] = _projection_digest(compiled.timelines)
    values["pit"] = _projection_digest(materialized)
    values["state_root_value"] = surface.state_root
    values["state_revision_value"] = surface.state_revision
    return values


@dataclasses.dataclass(frozen=True, slots=True)
class _ProcessRouteSurface:
    """Public process outputs used by route parity and liveness assertions."""

    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    legal_operations: tuple[LegalOperation, ...]
    transition_populations: tuple[FinlandStructuralReplaceTransitionPopulation, ...]
    transition_consumers: tuple[FinlandStructuralReplaceConsumerAccount, ...]
    state_root: str
    state_revision: int
    findings: tuple[Finding, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    source_effects: tuple[EffectRef, ...]
    effect_relations: tuple[EffectRelation, ...]
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...]
    e2_shadow_histories: tuple[FinlandE2ShadowHistory, ...]


class _AdvertisedRoute(enum.Enum):
    """Sentinel: supply the real maintained selected-family bundle when required.

Maintained pairs (2026/87→2023/127, 2026/100→2024/716) require the complete
FinlandSelectedFamilyProcessHandoffBundle before predecessor member meaning
runs. The default exercises the advertised route via the same production
consumer the pipeline uses; pass compiler_source_handoff=None explicitly for
the missing-binding path.
"""

    ADVERTISED = enum.auto()


_ADVERTISED_ROUTE = _AdvertisedRoute.ADVERTISED


def _run_process_route(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest | None,
    member_sink_present: bool,
    e2_sink_present: bool = False,
    source_witness_projections_out: list[FiSourceWitnessProjection] | None = None,
    selected_accounts_out: (
        list[SelectedCompilerSourceCompilationAccount] | None
    ) = None,
    formula_results_out: list[FinlandSourceFormulaOccurrenceResult] | None = None,
    compiler_source_handoff: (
        FinlandSelectedFamilyProcessHandoffBundle
        | StagedCompilerSourceAdmission
        | None
        | _AdvertisedRoute
    ) = _ADVERTISED_ROUTE,
) -> tuple[_ProcessRouteSurface, tuple[FinlandAmendmentMemberEffectPopulation, ...]]:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    from lawvm.finland.strict_profile import default_finland_strict_profile

    if compiler_source_handoff is _ADVERTISED_ROUTE:
        from lawvm.finland.compiler_source_selection.construct_process_handoff import (
            construct_selected_compiler_source_process_handoff,
            maintained_selected_family_requirement_set,
        )
        from lawvm.finland.corpus import get_corpus_store

        if (
            maintained_selected_family_requirement_set(
                amendment_id=amendment_id, parent_id=parent_id
            )
            is not None
        ):
            compiler_source_handoff = (
                construct_selected_compiler_source_process_handoff(
                    get_corpus_store(),
                    amendment_id=amendment_id,
                    parent_id=parent_id,
                )
            )
            if compiler_source_handoff is None:
                pytest.skip(
                    "no maintained selected-family bundle for "
                    f"{amendment_id}->{parent_id}"
                )
        else:
            compiler_source_handoff = None

    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    canonical_stages: list[StageResult[list[ResolvedOp]]] = []
    legal_operations: list[LegalOperation] = []
    member_populations: list[FinlandAmendmentMemberEffectPopulation] | None = (
        [] if member_sink_present else None
    )
    transition_populations: list[FinlandStructuralReplaceTransitionPopulation] = []
    transition_consumers: list[FinlandStructuralReplaceConsumerAccount] = []
    e2_shadow_histories: list[FinlandE2ShadowHistory] | None = [] if e2_sink_present else None
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            source_formula_occurrence_request=request,
            compiler_source_handoff=compiler_source_handoff,
            strict_profile=(
                default_finland_strict_profile()
                if compiler_source_handoff is not None
                else None
            ),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=(
                formula_rows if request is not None else None
            ),
            canonical_op_stages=canonical_stages,
            lo_ops_out=legal_operations,
            member_effect_populations_out=member_populations,
            structural_replace_transition_populations_out=transition_populations,
            structural_replace_consumer_accounts_out=transition_consumers,
            source_witness_projections_out=source_witness_projections_out,
            selected_compiler_source_compilation_accounts_out=selected_accounts_out,
            e2_shadow_histories_out=e2_shadow_histories,
        ),
    )
    if request is not None:
        assert len(formula_rows) == 1
        if formula_results_out is not None:
            formula_results_out.extend(formula_rows)
    state_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    ).snapshot_root
    return (
        _ProcessRouteSurface(
            canonical_stages=tuple(canonical_stages),
            legal_operations=tuple(legal_operations),
            transition_populations=tuple(transition_populations),
            transition_consumers=tuple(transition_consumers),
            state_root=state_root,
            state_revision=result.output.revision,
            findings=result.findings(),
            temporal_events=result.temporal_events,
            migration_events=result.migration_events,
            source_effects=result.source_effects,
            effect_relations=result.effect_relations,
            effect_lifecycle_events=result.effect_lifecycle_events,
            e2_shadow_histories=tuple(e2_shadow_histories or ()),
        ),
        tuple(member_populations or ()),
    )


def _checked_plan_without_selected_policy_observation(
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> FinlandCheckedActualEnactedFixedDatePlan:
    """Make an observation-corruption witness without re-running closure."""

    closed_input = copy.copy(checked_plan.closed_input)
    selected_policy = tuple(
        observation
        for observation in closed_input.population_observations
        if observation.proposition
        is FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY
    )
    assert len(selected_policy) == 1
    object.__setattr__(
        closed_input,
        "population_observations",
        tuple(
            observation
            for observation in closed_input.population_observations
            if observation.proposition
            is not FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY
        ),
    )
    corrupted = copy.copy(checked_plan)
    object.__setattr__(corrupted, "closed_input", closed_input)
    return corrupted


def _rewiden_process_resolved_key_error_handler() -> Callable[..., object]:
    """Return an in-memory old-style wide KeyError boundary for the meta-test."""

    import lawvm.finland.process_pipeline as process_pipeline

    source = inspect.cleandoc(
        inspect.getsource(process_pipeline.process_muutoslaki_resolved)
    )
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    read_try_index, read_try = next(
        (
            (index, node)
            for index, node in enumerate(function.body)
            if isinstance(node, ast.Try)
            and any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "read_source_staged"
                for call in ast.walk(node)
            )
        ),
        (None, None),
    )
    assert read_try_index is not None
    assert isinstance(read_try, ast.Try)
    assert len(read_try.handlers) == 1
    handler = copy.deepcopy(read_try.handlers[0])
    assert isinstance(handler.type, ast.Name)
    assert handler.type.id == "KeyError"
    # Recreate the former wide boundary: move the real acquisition handler to
    # the entire function body, leaving only the source read in its inner body.
    function.body[read_try_index : read_try_index + 1] = read_try.body
    function.body = [
        ast.Try(
            body=function.body,
            handlers=[handler],
            orelse=[],
            finalbody=[],
        )
    ]
    ast.fix_missing_locations(tree)
    namespace = vars(process_pipeline).copy()
    exec(compile(tree, "<wide-process-route-key-error-meta>", "exec"), namespace)
    return cast(Callable[..., object], namespace[function.name])


def test_predecessor_slot_and_retain_forms_are_absent_from_live_route() -> None:
    """The route has no hidden testing sink or predecessor slot to poison."""

    root = Path(__file__).resolve().parents[1]
    pipeline_path = root / "src/lawvm/finland/process_pipeline.py"
    builder_path = root / "src/lawvm/finland/process_result_builder.py"
    pipeline_source = pipeline_path.read_text()
    builder_source = builder_path.read_text()
    obsolete_names = (
        "_retain_checked_compiled_exact_section_replace",
        "_consume_checked_compiled_exact_section_replace",
        "retain_checked_compiled_exact_section_replace",
        "_checked_compiled_exact_section_replace_state",
        "FinlandCompiledExactSectionReplaceHandoffAbsent",
        "FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed",
        "FinlandCompiledExactSectionReplaceHandoffAlreadyRetained",
        "FinlandCompiledExactSectionReplaceHandoffSlotReassignment",
        "_CheckedCompiledExactSectionReplaceHandoffState",
    )
    for source in (pipeline_source, builder_source):
        tree = ast.parse(source)
        identifiers = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
        }
        attributes = {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
        }
        assert not identifiers.intersection(obsolete_names)
        assert not attributes.intersection(obsolete_names)
        for name in obsolete_names:
            assert name not in source
    builder_tree = ast.parse(builder_source)
    builder_class = next(
        (
            node
            for node in builder_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ProcessResultBuilder"
        ),
        None,
    )
    assert builder_class is not None
    builder_methods = {
        node.name
        for node in builder_class.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "__setattr__" not in builder_methods
    assert "__delattr__" not in builder_methods
    assert "__post_init__" not in builder_methods
    assert not any(
        isinstance(node, ast.Attribute)
        and node.attr in {"__getattribute__", "__setattr__", "__delattr__"}
        for node in ast.walk(builder_class)
    )
    assert not any(
        isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id.startswith("_checked_compiled_exact_section_replace")
        for node in builder_class.body
    )
    assert "FinlandCheckedCompiledExactSectionReplace" in builder_source
    assert "FinlandCompiledExactSectionReplaceHandoffDisagreement" in builder_source
    assert "FinlandCompiledExactSectionReplaceUnknownVerificationResult" in builder_source


def test_predecessor_poison_cannot_be_installed_as_a_process_testing_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real selected routes cannot reach any deleted slot or retention hook."""

    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.finland import process_result_builder as builder_owner

    trap_calls: list[str] = []

    def trap(*args: object, **kwargs: object) -> object:
        del args, kwargs
        trap_calls.append("deleted-entry")
        raise AssertionError("deleted compiled Replace handoff form was reached")

    # ``raising=False`` deliberately installs poison names even when the
    # deletion has removed the production attribute.  If a future route adds a
    # compatibility lookup, the real public route below fails at the point of
    # use instead of letting a stale slot become a hidden sink.
    for name in (
        "_retain_checked_compiled_exact_section_replace",
        "retain_checked_compiled_exact_section_replace",
        "_consume_checked_compiled_exact_section_replace",
    ):
        monkeypatch.setattr(process_pipeline, name, trap, raising=False)
        monkeypatch.setattr(builder_owner, name, trap, raising=False)
        monkeypatch.setattr(ProcessResultBuilder, name, trap, raising=False)

    def poison_property_getter(_self: object) -> NoReturn:
        trap_calls.append("deleted-slot")
        raise AssertionError("deleted compiled Replace slot was reached")

    def poison_property_setter(_self: object, _value: object) -> NoReturn:
        poison_property_getter(_self)

    def poison_property_deleter(_self: object) -> NoReturn:
        poison_property_getter(_self)

    for name in (
        "_checked_compiled_exact_section_replace",
        "_checked_compiled_exact_section_replace_state",
    ):
        monkeypatch.setattr(
            ProcessResultBuilder,
            name,
            property(
                poison_property_getter,
                poison_property_setter,
                poison_property_deleter,
            ),
            raising=False,
        )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    for amendment_id, parent_id, request in _selected_route_cases():
        surface, populations = _run_process_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=request,
            member_sink_present=True,
        )
        assert len(populations) == 1
        assert len(surface.transition_populations) == 1
        assert len(surface.transition_consumers) == 1
    assert trap_calls == []


def _wrap_entry(
    monkeypatch: pytest.MonkeyPatch,
    module: object,
    name: str,
    calls: list[str],
    label: str,
) -> None:
    target = getattr(module, name, None)
    if target is None:
        raise AssertionError(f"route entry is not exposed: {name}")

    def wrapped(*args: object, **kwargs: object) -> object:
        calls.append(label)
        return target(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapped)


@dataclasses.dataclass(frozen=True, slots=True)
class _RouteInvocation:
    args: tuple[object, ...]
    kwargs: dict[str, object]
    result: object


def _wrap_entry_with_records(
    monkeypatch: pytest.MonkeyPatch,
    module: object,
    name: str,
    calls: list[str],
    label: str,
    records: dict[str, list[_RouteInvocation]],
) -> None:
    target = getattr(module, name, None)
    if target is None:
        raise AssertionError(f"route entry is not exposed: {name}")

    def wrapped(*args: object, **kwargs: object) -> object:
        calls.append(label)
        result = target(*args, **kwargs)
        records.setdefault(label, []).append(
            _RouteInvocation(args=tuple(args), kwargs=dict(kwargs), result=result)
        )
        return result

    monkeypatch.setattr(module, name, wrapped)


def _wrap_owner_and_alias_with_records(
    monkeypatch: pytest.MonkeyPatch,
    owner: object,
    alias: object,
    name: str,
    calls: list[str],
    label: str,
    records: dict[str, list[_RouteInvocation]],
) -> None:
    target = getattr(owner, name, None)
    if target is None:
        raise AssertionError(f"verifier owner is not exposed: {name}")

    def wrapped(*args: object, **kwargs: object) -> object:
        calls.append(label)
        result = target(*args, **kwargs)
        records.setdefault(label, []).append(
            _RouteInvocation(args=tuple(args), kwargs=dict(kwargs), result=result)
        )
        return result

    monkeypatch.setattr(owner, name, wrapped)
    monkeypatch.setattr(alias, name, wrapped)


def _wrap_post_init_with_records(
    monkeypatch: pytest.MonkeyPatch,
    cls: type[object],
    calls: list[str],
    label: str,
    records: dict[str, list[_RouteInvocation]],
) -> None:
    raw_target = getattr(cls, "__post_init__", None)
    if not callable(raw_target):
        raise AssertionError("class does not expose __post_init__")
    target = cast(Callable[..., None], raw_target)

    def wrapped(self: object) -> None:
        calls.append(label)
        target(self)
        records.setdefault(label, []).append(
            _RouteInvocation(args=(self,), kwargs={}, result=self)
        )

    monkeypatch.setattr(cls, "__post_init__", wrapped)


def _wrap_post_init(
    monkeypatch: pytest.MonkeyPatch,
    cls: type[object],
    calls: list[str],
    label: str,
) -> None:
    raw_target = getattr(cls, "__post_init__", None)
    if not callable(raw_target):
        raise AssertionError("class does not expose __post_init__")
    target = cast(Callable[..., None], raw_target)

    def wrapped(self: object) -> None:
        calls.append(label)
        target(self)

    monkeypatch.setattr(cls, "__post_init__", wrapped)


def _install_preseal_side_effect_traps(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, int]:
    """Count every mutation-side entry that must stay unreachable on refusal."""

    import lawvm.finland.structural_replace_transition as transition_owner
    import lawvm.finland.structural_replace_transition_consumer as consumer_owner

    counts = {"seal": 0, "consumer": 0, "fold": 0}

    def forbidden_seal(*args: object, **kwargs: object) -> object:
        del args, kwargs
        counts["seal"] += 1
        raise AssertionError("route seal was entered after a pre-seal refusal")

    def forbidden_consumer(*args: object, **kwargs: object) -> object:
        del args, kwargs
        counts["consumer"] += 1
        raise AssertionError("route consumer was entered after a pre-seal refusal")

    def forbidden_fold(self: ReplayState, new_ir: IRNode) -> ReplayState:
        del self, new_ir
        counts["fold"] += 1
        raise AssertionError("route fold was entered after a pre-seal refusal")

    monkeypatch.setattr(
        transition_owner,
        "seal_finland_structural_replace_transition_population",
        forbidden_seal,
    )
    monkeypatch.setattr(
        consumer_owner,
        "consume_finland_structural_replace_transition_outcomes",
        forbidden_consumer,
    )
    monkeypatch.setattr(ReplayState, "with_ir", forbidden_fold)
    return counts


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_selected_route_invocation_census_has_one_entry_per_owned_stage(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    """Each real selected route names its owned stage invocations once."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.actual_enacted_fixed_date_plan_verification as plan_owner
    import lawvm.finland.compiled_exact_section_replace_verification as w2a_owner
    import lawvm.finland.structural_replace_transition as transition_owner
    import lawvm.finland.structural_replace_transition_consumer as consumer_owner

    calls: list[str] = []
    records: dict[str, list[_RouteInvocation]] = {}
    import lawvm.finland.amendment_source_unit.member_population_product as member_product_owner

    _wrap_entry_with_records(
        monkeypatch,
        member_product_owner,
        "adapt_finland_amendment_member_effect_population",
        calls,
        "w2a-adapt",
        records,
    )
    _wrap_owner_and_alias_with_records(
        monkeypatch,
        w2a_owner,
        member_product_owner,
        "verify_finland_compiled_exact_section_replace",
        calls,
        "w2a-verify",
        records,
    )
    import lawvm.finland.amendment_source_unit.build_checked_handoff_from_unit as unit_bridge_owner

    _wrap_entry_with_records(
        monkeypatch,
        unit_bridge_owner,
        "verify_finland_compiled_exact_section_replace",
        calls,
        "w2a-verify",
        records,
    )
    _wrap_post_init_with_records(
        monkeypatch,
        FinlandCheckedCompiledExactSectionReplace,
        calls,
        "w2a-wrapper",
        records,
    )
    _wrap_entry_with_records(
        monkeypatch,
        process_pipeline,
        "close_finland_actual_enacted_fixed_date_plan_input",
        calls,
        "plan-close",
        records,
    )
    _wrap_entry_with_records(
        monkeypatch,
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        calls,
        "plan-produce",
        records,
    )
    _wrap_owner_and_alias_with_records(
        monkeypatch,
        plan_owner,
        process_pipeline,
        "verify_finland_actual_enacted_fixed_date_plan",
        calls,
        "plan-verify",
        records,
    )
    _wrap_post_init_with_records(
        monkeypatch,
        FinlandCheckedActualEnactedFixedDatePlan,
        calls,
        "plan-wrapper",
        records,
    )
    _wrap_entry_with_records(
        monkeypatch,
        process_pipeline,
        "_check_fixed_date_plan_route_entry",
        calls,
        "route-entry",
        records,
    )
    _wrap_entry_with_records(
        monkeypatch,
        transition_owner,
        "seal_finland_structural_replace_transition_population",
        calls,
        "seal",
        records,
    )
    _wrap_entry_with_records(
        monkeypatch,
        consumer_owner,
        "consume_finland_structural_replace_transition_outcomes",
        calls,
        "consumer",
        records,
    )

    surface, populations = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
        member_sink_present=True,
    )
    assert len(populations) == 1
    assert len(surface.transition_populations) == 1
    assert len(surface.transition_consumers) == 1
    expected = (
        "w2a-adapt",
        "w2a-verify",
        "w2a-verify",
        "w2a-wrapper",
        "plan-close",
        "plan-produce",
        "plan-verify",
        "plan-wrapper",
        "route-entry",
        "seal",
        "consumer",
    )
    # Pin the owned main route. Later boundaries may recheck the carried
    # W2A/W2B agreements and the planner re-produces the fixed-date account
    # with the whole-work programme receipt; those invocations are served from
    # per-process custody on a warm route, so the census does not pin their
    # multiplicity here.
    assert tuple(calls[: len(expected)]) == expected
    boundary_suffix = tuple(calls[len(expected) :])
    assert set(boundary_suffix) <= {"w2a-verify", "plan-verify", "plan-produce"}
    for label in expected:
        assert records.get(label), f"owned stage produced no invocation: {label}"

    handoff = cast(
        FinlandCheckedCompiledExactSectionReplace,
        records["w2a-wrapper"][0].result,
    )
    assert type(handoff) is FinlandCheckedCompiledExactSectionReplace
    assert type(handoff.agreement) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert handoff.agreement.checker_id == w2a_owner.FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_ID
    assert handoff.agreement.boundary == w2a_owner.FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY
    account = handoff.account
    population = records["route-entry"][0].kwargs["population"]
    assert type(population) is FinlandAmendmentMemberEffectPopulation
    route_kwargs = records["route-entry"][0].kwargs
    w2a_verification_calls = records["w2a-verify"]
    main_w2a_verification_calls = w2a_verification_calls[:2]
    assert len(main_w2a_verification_calls) == 2
    for w2a_verification_call in main_w2a_verification_calls:
        assert w2a_verification_call.kwargs["checked_population"] is population
        assert w2a_verification_call.kwargs["product"] is account
    # The unit product compile verifies once; the bridge re-verifies before it
    # constructs the carried checked handoff.
    assert main_w2a_verification_calls[1].result is handoff.agreement
    source_model = cast(AmendmentSourceModel, route_kwargs["source_model"])
    source_witness_projection = cast(
        FiSourceWitnessProjection,
        route_kwargs["source_witness_projection"],
    )
    assert type(source_model) is AmendmentSourceModel
    assert source_model.source_ref == amendment_id
    assert source_model.source_bytes is not None
    assert source_witness_projection.source_statute == amendment_id
    witness_record = source_witness_projection.record
    assert witness_record is not None
    assert witness_record.record_leaf_hash == witness_record.recompute_leaf_hash()
    assert witness_record.source_record.logical_key == amendment_id
    assert witness_record.source_record.work_id_hint == amendment_id
    assert witness_record.source_unit.work_id == amendment_id
    assert witness_record.source_unit.source_locator.source_id == amendment_id
    assert population.request.affecting_work_id == amendment_id
    assert population.request.affected_work_id == parent_id
    assert handoff.agreement.checked_population_root == population.population_root
    assert handoff.agreement.successful_population_root == account.successful_population_root
    assert handoff.agreement.account_root == account.account_root
    assert handoff.agreement.input_member_total == account.coverage.input_member_total
    assert handoff.agreement.positive_terminal_total == account.coverage.positive_terminal_total
    assert handoff.agreement.non_positive_terminal_total == account.coverage.non_positive_terminal_total
    assert handoff.agreement.upstream_residual_terminal_total == account.coverage.upstream_residual_terminal_total

    for terminal in account.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        assert terminal.source_relation.member_effect in population.members
        assert terminal.occurrence.source.request is population.request
        assert terminal.occurrence.source.request.affecting_work_id == population.request.affecting_work_id
        assert terminal.occurrence.source.request.affected_work_id == population.request.affected_work_id

    closed = cast(
        FinlandActualEnactedFixedDateClosedInput,
        records["plan-close"][0].result,
    )
    product = cast(
        Produced | PlanUnavailable | PlanContradicted,
        records["plan-produce"][0].result,
    )
    agreement = cast(
        FinlandActualEnactedFixedDatePlanVerificationAgreement,
        records["plan-verify"][0].result,
    )
    checked_plan = cast(
        FinlandCheckedActualEnactedFixedDatePlan,
        records["plan-wrapper"][0].result,
    )
    assert type(closed) is FinlandActualEnactedFixedDateClosedInput
    assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    assert type(checked_plan) is FinlandCheckedActualEnactedFixedDatePlan
    assert checked_plan.closed_input is closed
    assert checked_plan.product is product
    assert checked_plan.agreement is agreement
    assert type(product) is Produced
    produced = product
    assert type(produced.account) is FinlandActualEnactedFixedDatePlanAccount
    assert type(produced.plan) is FinlandActualEnactedFixedDatePlan
    assert agreement.checker_id == plan_owner.CHECKER_ID
    assert agreement.boundary == plan_owner.CHECKER_BOUNDARY
    plan_verification_call = records["plan-verify"][0]
    assert plan_verification_call.kwargs["closed_input"] is closed
    assert plan_verification_call.kwargs["product"] is product
    assert plan_verification_call.result is agreement
    assert agreement.closed_input_root == closed.closed_input_root
    assert agreement.account_root == product.account.account_root
    assert agreement.plan_value_root == product.account.plan_value_root
    assert agreement.plan_value_root == produced.plan.plan_value_root

    closed_binding = closed.w2a_binding
    assert type(closed_binding) is FinlandActualEnactedFixedDateW2ABinding
    assert closed_binding.checked_population_root == population.population_root
    assert closed_binding.checked_population_root == handoff.agreement.checked_population_root
    assert closed_binding.successful_population_root == account.successful_population_root
    assert closed_binding.successful_population_root == handoff.agreement.successful_population_root
    assert closed_binding.account_root == account.account_root
    assert closed_binding.account_root == handoff.agreement.account_root
    assert closed_binding.input_member_total == account.coverage.input_member_total
    assert closed_binding.input_member_total == handoff.agreement.input_member_total
    assert closed_binding.positive_terminal_total == account.coverage.positive_terminal_total
    assert closed_binding.positive_terminal_total == handoff.agreement.positive_terminal_total
    assert closed_binding.non_positive_terminal_total == account.coverage.non_positive_terminal_total
    assert closed_binding.non_positive_terminal_total == handoff.agreement.non_positive_terminal_total
    assert closed_binding.upstream_residual_terminal_total == account.coverage.upstream_residual_terminal_total
    assert closed_binding.upstream_residual_terminal_total == handoff.agreement.upstream_residual_terminal_total
    assert agreement.closed_input_root == product.account.closed_input_root
    assert agreement.account_root == product.account.account_root

    planned = product.plan
    included = tuple(
        relation.terminal
        for relation in closed.canonical_relations()
        if type(relation.terminal) is IncludedFixedDateOccurrence
    )
    live_positive_by_source_order = {
        terminal.source_relation.source_order: terminal
        for terminal in account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    }
    assert frozenset(live_positive_by_source_order) == frozenset(
        range(len(population.members))
    )
    live_positive = tuple(
        live_positive_by_source_order[source_order]
        for source_order in range(len(population.members))
    )
    live_pairs = tuple(
        (
            terminal.occurrence.occurrence_id,
            terminal.occurrence.construction.replace_action_root,
        )
        for terminal in live_positive
    )
    plan_pairs = tuple(
        (member.occurrence_id, member.replace_action_root)
        for member in planned.members
    )
    included_pairs = tuple(
        (terminal.occurrence_id, terminal.replace_action_root)
        for terminal in included
    )
    assert len(plan_pairs) == len(live_pairs) == len(included_pairs)
    assert Counter(plan_pairs) == Counter(live_pairs) == Counter(included_pairs)
    assert tuple(member.source_member_order for member in planned.members) == tuple(
        terminal.source_relation.source_order for terminal in live_positive
    )
    for member, terminal in zip(planned.members, live_positive, strict=True):
        assert member.affecting_work_id == terminal.occurrence.source.request.affecting_work_id
        assert member.affected_work_id == terminal.occurrence.source.request.affected_work_id
        assert member.write_region.address == terminal.occurrence.construction.target.address
        assert member.source_member_order == terminal.source_relation.source_order

    qualification = cast(
        FixedEntryIntoForceQualification | None,
        route_kwargs["qualification"],
    )
    temporal_authority = cast(
        AmendmentTemporalAuthority,
        route_kwargs["temporal_authority"],
    )
    assert qualification is not None
    assert type(qualification) is FixedEntryIntoForceQualification
    assert type(temporal_authority) is AmendmentTemporalAuthority
    assert temporal_authority.effective_date is not None
    assert planned.profile_id == FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE.profile_id
    assert len(planned.waves) == 1
    assert planned.waves[0].member_refs == tuple(member.member_ref for member in planned.members)
    assert qualification.authority is not None
    assert temporal_authority.effective_date == qualification.authority.effective_date
    assert planned.waves[0].effective_dates == (temporal_authority.effective_date.isoformat(),)
    assert all(
        member.effective_date == temporal_authority.effective_date.isoformat()
        for member in planned.members
    )
    assert closed.event_population_root == product.account.event_population_root
    assert closed.migration_population_root == product.account.migration_population_root
    assert closed.committed_contribution_population_root == product.account.committed_contribution_population_root

    sealed = surface.transition_populations[0]
    assert sealed.coverage_total == len(planned.members)
    assert sealed.coverage_residual == 0
    assert sealed.coverage_applied_or_no_write == sealed.coverage_total
    for index, (member, computation) in enumerate(
        zip(planned.members, sealed.computations, strict=True)
    ):
        terminal = live_positive[index]
        outcome = computation.result.outcome
        assert outcome.attempt_order == index
        assert outcome.member_identity == terminal.source_relation.member_effect.member_identity
        assert outcome.member_effect_root == terminal.source_relation.member_effect.effect_root
        assert member.occurrence_id == terminal.occurrence.occurrence_id


def _route_without_e2(surface: _ProcessRouteSurface) -> _ProcessRouteSurface:
    return dataclasses.replace(surface, e2_shadow_histories=())


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_selected_route_optional_e2_sink_preserves_the_public_surface(
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    """Observation-only E2 capture changes only its requested sidecar."""

    disabled, _ = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
        member_sink_present=False,
        e2_sink_present=False,
    )
    enabled, _ = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
        member_sink_present=False,
        e2_sink_present=True,
    )
    assert _route_without_e2(enabled) == _route_without_e2(disabled)
    assert len(enabled.e2_shadow_histories) == 1


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request", "pit_date"),
    (
        ("2026/87", "2023/127", _request(), "2026-01-26"),
        (
            "2026/100",
            "2024/716",
            FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2026/100",
                affected_work_id="2024/716",
                labels=("1",),
            ),
            "2026-02-01",
        ),
    ),
    ids=("2026-87", "2026-100"),
)
@pytest.mark.parametrize("e2_sink_present", (False, True), ids=("e2-off", "e2-on"))
def test_selected_route_matches_accepted_base_projection(
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
    pit_date: str,
    e2_sink_present: bool,
) -> None:
    """Candidate public route matches frozen accepted-base projections."""

    surface, populations = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
        member_sink_present=e2_sink_present,
        e2_sink_present=e2_sink_present,
    )
    assert len(populations) == (1 if e2_sink_present else 0)
    actual = _accepted_base_projection(
        surface=surface,
        parent_id=parent_id,
        pit_date=pit_date,
    )
    expected = _ACCEPTED_BASE_PROJECTIONS[(amendment_id, e2_sink_present)]
    changed_roots = _VALIDATOR_BOUND_TRANSITION_PROJECTIONS[
        (amendment_id, e2_sink_present)
    ]
    assert {
        key: value for key, value in actual.items() if key not in changed_roots
    } == {
        key: value for key, value in expected.items() if key not in changed_roots
    }
    assert {
        key: actual[key] for key in changed_roots
    } == changed_roots
    assert all(actual[key] != expected[key] for key in changed_roots)


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "pit_date"),
    (
        ("2026/87", "2023/127", "2026-01-26"),
        ("2026/100", "2024/716", "2026-02-01"),
    ),
    ids=("2026-87", "2026-100"),
)
@pytest.mark.parametrize("e2_sink_present", (False, True), ids=("e2-off", "e2-on"))
def test_non_selected_route_matches_accepted_base_projection(
    amendment_id: str,
    parent_id: str,
    pit_date: str,
    e2_sink_present: bool,
) -> None:
    """The ordinary non-selected route preserves its accepted-base surface."""

    surface, populations = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=None,
        member_sink_present=e2_sink_present,
        e2_sink_present=e2_sink_present,
    )
    assert populations == ()
    actual = _accepted_base_projection(
        surface=surface,
        parent_id=parent_id,
        pit_date=pit_date,
    )
    assert actual == _ACCEPTED_BASE_NONSELECTED[(amendment_id, e2_sink_present)]


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_selected_route_missing_policy_observation_key_error_is_loud(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    """A post-verification missing policy observation cannot become a skip."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    original_gate = cast(
        Callable[..., object], process_pipeline._check_fixed_date_plan_route_entry
    )
    gate_calls = 0

    def corrupt_route_gate(**kwargs: object) -> object:
        nonlocal gate_calls
        gate_calls += 1
        checked = kwargs["checked_plan"]
        if type(checked) is not FinlandCheckedActualEnactedFixedDatePlan:
            raise AssertionError("selected route did not build a checked plan")
        changed = dict(kwargs)
        changed["checked_plan"] = _checked_plan_without_selected_policy_observation(
            checked
        )
        return original_gate(**changed)

    monkeypatch.setattr(
        process_pipeline,
        "_check_fixed_date_plan_route_entry",
        corrupt_route_gate,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(KeyError) as raised:
        _run_process_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=source_request,
            member_sink_present=True,
        )
    assert raised.value.args == (
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
    )
    assert gate_calls == 1
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    captured = capsys.readouterr()
    assert "not found in zip" not in captured.out
    assert "not found in zip" not in captured.err


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_selected_route_producer_key_error_is_loud(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    """An implementation KeyError from the selected producer stays visible."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    producer_calls = 0

    def fail_producer(*_args: object, **_kwargs: object) -> object:
        nonlocal producer_calls
        producer_calls += 1
        raise KeyError("synthetic selected producer failure")

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        fail_producer,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(KeyError, match="synthetic selected producer failure"):
        _run_process_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=source_request,
            member_sink_present=True,
        )
    assert producer_calls == 1
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    captured = capsys.readouterr()
    assert "not found in zip" not in captured.out
    assert "not found in zip" not in captured.err


def test_public_route_typed_missing_source_retains_existing_skip_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A typed absent corpus record still returns the ordinary skip result."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    surface, populations = _run_process_route(
        amendment_id="2099/999",
        parent_id="2023/127",
        request=None,
        member_sink_present=True,
    )
    assert populations == ()
    assert surface.state_revision == 0
    assert surface.transition_populations == ()
    assert surface.transition_consumers == ()
    assert surface.legal_operations == ()
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    captured = capsys.readouterr()
    assert "not found in corpus — skipping" in captured.out
    assert "not found in zip" not in captured.out
    assert "not found in zip" not in captured.err


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_public_route_missing_zip_member_retains_existing_skip_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    """A real missing ZIP member exercises only the public source-read seam."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    from lawvm.finland.archive_store import statute_url

    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    reads: list[str] = []
    with zipfile.ZipFile(tmp_path / "missing-amendment.zip", "w") as archive:
        archive.writestr(statute_url(parent_id), parent_xml)
        assert statute_url(amendment_id) not in archive.namelist()

        def read_zip_source(sid: str, lang: str = "fin") -> bytes:
            reads.append(sid)
            return archive.read(statute_url(sid, lang))

        # Keep the real staged reader and parser; replace only its byte store.
        monkeypatch.setattr(corpus, "_read_source_bytes", read_zip_source)
        surface, populations = _run_process_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=source_request,
            member_sink_present=True,
        )
    assert reads.count(amendment_id) == 1
    assert populations == ()
    assert surface.state_revision == 0
    assert surface.transition_populations == ()
    assert surface.transition_consumers == ()
    assert surface.legal_operations == ()
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    assert "SKIPPED — not found in zip" in capsys.readouterr().out


@pytest.mark.parametrize(
    "stage_name",
    ("_validate_source_read_result_profile", "compile_amendment_ops"),
)
def test_non_selected_route_post_acquisition_key_error_is_loud(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stage_name: str,
) -> None:
    """Ordinary validation and compilation errors also escape the public route."""

    import lawvm.finland.process_pipeline as process_pipeline

    calls = 0

    def fail_stage(*_args: object, **_kwargs: object) -> NoReturn:
        nonlocal calls
        calls += 1
        raise KeyError("ordinary post-acquisition failure")

    monkeypatch.setattr(process_pipeline, stage_name, fail_stage)
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(KeyError, match="ordinary post-acquisition failure"):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=None,
            member_sink_present=True,
        )
    assert calls == 1
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    captured = capsys.readouterr()
    assert "not found in zip" not in captured.out + captured.err


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request", "probe"),
    tuple(
        (*case, probe)
        for case in _selected_route_cases()
        for probe in ("missing-policy", "producer")
    ),
    ids=(
        "2026-87-missing-policy",
        "2026-87-producer",
        "2026-100-missing-policy",
        "2026-100-producer",
    ),
)
def test_process_route_key_error_handler_rewidening_meta_regresses(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
    probe: str,
) -> None:
    """The AST guard-removal witness demonstrates why the narrow boundary matters."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    if probe == "missing-policy":
        original_gate = cast(
            Callable[..., object], process_pipeline._check_fixed_date_plan_route_entry
        )

        def corrupt_route_gate(**kwargs: object) -> object:
            checked = kwargs["checked_plan"]
            if type(checked) is not FinlandCheckedActualEnactedFixedDatePlan:
                raise AssertionError("selected route did not build a checked plan")
            changed = dict(kwargs)
            changed["checked_plan"] = _checked_plan_without_selected_policy_observation(
                checked
            )
            return original_gate(**changed)

        monkeypatch.setattr(
            process_pipeline,
            "_check_fixed_date_plan_route_entry",
            corrupt_route_gate,
        )
    else:

        def fail_producer(*_args: object, **_kwargs: object) -> object:
            raise KeyError("synthetic selected producer failure")

        monkeypatch.setattr(
            process_pipeline,
            "produce_finland_actual_enacted_fixed_date_plan",
            fail_producer,
        )

    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    original_resolved = process_pipeline.process_muutoslaki_resolved
    widened = _rewiden_process_resolved_key_error_handler()
    monkeypatch.setattr(process_pipeline, "process_muutoslaki_resolved", widened)
    try:
        surface, populations = _run_process_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=source_request,
            member_sink_present=True,
        )
    finally:
        monkeypatch.setattr(
            process_pipeline, "process_muutoslaki_resolved", original_resolved
        )

    assert len(populations) == 1
    assert surface.state_revision == 0
    assert surface.transition_populations == ()
    assert surface.transition_consumers == ()
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    captured = capsys.readouterr()
    assert "SKIPPED — not found in zip" in captured.out


@pytest.mark.parametrize(
    ("actual_cardinality", "expected_path"),
    (
        (0, "call_member_effect_populations"),
        (2, "call_member_effect_populations"),
    ),
)
def test_selected_population_cardinality_is_an_admission_error_before_seal(
    monkeypatch: pytest.MonkeyPatch,
    actual_cardinality: int,
    expected_path: str,
) -> None:
    """The selected route never turns an absent or duplicate population into a no-op."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    original_compile = cast(Callable[..., object], process_pipeline.compile_amendment_ops)
    captured_population: list[FinlandAmendmentMemberEffectPopulation] = []

    def corrupt_population_cardinality(*args: object, **kwargs: object) -> object:
        result = original_compile(*args, **kwargs)
        output = kwargs.get("member_effect_populations_out")
        if not isinstance(output, list):
            raise AssertionError("selected compile must receive a population output list")
        output = cast(list[FinlandAmendmentMemberEffectPopulation], output)
        if output:
            captured_population.append(output[0])
        if actual_cardinality == 0:
            output.clear()
        elif actual_cardinality == 2:
            if not output:
                raise AssertionError("fixture compile did not produce selected population")
            output.append(output[0])
        else:
            raise AssertionError("test only covers zero and duplicate populations")
        return result

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", corrupt_population_cardinality)
    side_effects = _install_preseal_side_effect_traps(monkeypatch)

    with pytest.raises(FinlandFixedDatePlanRouteAdmissionError) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert error.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_POPULATION_CARDINALITY"
    assert error.field_path == expected_path
    assert error.actual_cardinality == actual_cardinality
    assert error.repair == "compile exactly one selected member-effect population"
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


@pytest.mark.parametrize(
    "missing_stage",
    ("handoff", "closed_input", "product", "checked_plan", "plan_verification"),
    ids=("handoff", "closed-input", "product", "checked-plan", "unknown-verification"),
)
def test_missing_fixed_date_route_stage_is_an_exact_admission_error(
    monkeypatch: pytest.MonkeyPatch,
    missing_stage: str,
) -> None:
    """A missing local route result cannot reach seal, consumer, or fold."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    expected = {
        "handoff": (
            "FI_FIXED_DATE_PLAN_ROUTE_HANDOFF_SPECIES",
            "checked_handoff",
            "supply the exact checked W2A handoff before closing the plan",
        ),
        "closed_input": (
            "FI_FIXED_DATE_PLAN_ROUTE_CLOSED_INPUT_SPECIES",
            "closed_input",
            "return the exact FinlandActualEnactedFixedDateClosedInput",
        ),
        "product": (
            "FI_FIXED_DATE_PLAN_ROUTE_PRODUCT_SPECIES",
            "product",
            "return Produced, PlanUnavailable, or PlanContradicted before verification",
        ),
        "checked_plan": (
            "FI_FIXED_DATE_PLAN_ROUTE_CHECKED_PLAN_SPECIES",
            "checked_plan",
            "supply FinlandCheckedActualEnactedFixedDatePlan",
        ),
        "plan_verification": (
            "FI_FIXED_DATE_PLAN_UNKNOWN_VERIFICATION_RESULT",
            "plan_verification",
            "return the exact typed plan Agreement or Disagreement",
        ),
    }[missing_stage]
    # The advertised route requires the real maintained selected-family
    # bundle for every stage stub, not only the handoff case.
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus_store

    unit_owned_handoff = construct_selected_compiler_source_process_handoff(
        get_corpus_store(),
        amendment_id="2026/87",
        parent_id="2023/127",
    )
    if unit_owned_handoff is None:
        pytest.skip("no selected-family bundle for 2026/87→2023/127")
    if missing_stage == "handoff":
        # Live owner on the unit-owned selected path is the unit→handoff
        # bridge, not the displaced predecessor constructor.
        import lawvm.finland.amendment_source_unit.build_checked_handoff_from_unit as unit_handoff_bridge
        monkeypatch.setattr(
            unit_handoff_bridge,
            "build_finland_checked_compiled_exact_section_replace_from_unit_value",
            lambda **_kwargs: None,
        )
    elif missing_stage == "closed_input":
        monkeypatch.setattr(
            process_pipeline,
            "close_finland_actual_enacted_fixed_date_plan_input",
            lambda _plan_input: None,
        )
    elif missing_stage == "product":
        monkeypatch.setattr(
            process_pipeline,
            "produce_finland_actual_enacted_fixed_date_plan",
            lambda *_args, **_kwargs: None,
        )
    elif missing_stage == "checked_plan":
        monkeypatch.setattr(
            process_pipeline,
            "_build_checked_fixed_date_plan",
            lambda **_kwargs: None,
        )
    else:
        monkeypatch.setattr(
            process_pipeline,
            "verify_finland_actual_enacted_fixed_date_plan",
            lambda **_kwargs: None,
        )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)

    with pytest.raises(BaseException) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
            compiler_source_handoff=unit_owned_handoff,
        )
    # Typed route-admission refusals propagate unchanged: the
    # selected-binding completer closes the attempt for accounting but no
    # longer rewrites the refusal as a compilation failure.
    assert type(raised.value) is FinlandFixedDatePlanRouteAdmissionError
    error = raised.value
    assert (error.diagnostic_code, error.field_path, error.repair) == expected
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


def test_original_plan_closure_admission_error_remains_typed_and_preseal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The planner's typed closure refusal is not translated or swallowed."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.finland import actual_enacted_fixed_date_plan as plan_owner

    expected = plan_owner.FinlandActualEnactedFixedDateClosureAdmissionError(
        "synthetic closure admission remains owned by the planner"
    )

    def reject_closure(_plan_input: object) -> object:
        raise expected

    monkeypatch.setattr(
        process_pipeline,
        "close_finland_actual_enacted_fixed_date_plan_input",
        reject_closure,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(type(expected)) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    assert raised.value is expected
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


@pytest.mark.parametrize(
    ("non_produced_kind", "expected_reason", "expected_detail"),
    (
        (
            "unavailable",
            FinlandFixedDatePlanRouteBlockReason.PLAN_UNAVAILABLE,
            "checked fixed-date plan is unavailable",
        ),
        (
            "contradicted",
            FinlandFixedDatePlanRouteBlockReason.PLAN_CONTRADICTED,
            "checked fixed-date plan is contradicted",
        ),
    ),
    ids=("agreed-unavailable", "agreed-contradicted"),
)
def test_agreed_non_produced_plan_blocks_before_any_transition_side_effect(
    monkeypatch: pytest.MonkeyPatch,
    non_produced_kind: str,
    expected_reason: FinlandFixedDatePlanRouteBlockReason,
    expected_detail: str,
) -> None:
    """Agreement over an unavailable/contradicted product is still non-entry."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    original_build = cast(
        Callable[..., object],
        process_pipeline._build_checked_fixed_date_plan,
    )

    def build_non_produced(**kwargs: object) -> object:
        if non_produced_kind == "unavailable":
            checked = cast(
                FinlandCheckedActualEnactedFixedDatePlan,
                original_build(**{**kwargs, "qualification": None}),
            )
            product = checked.product
            if type(product) is not PlanUnavailable:
                raise AssertionError("missing qualification must produce unavailable plan")
            return checked
        qualification = cast(
            FixedEntryIntoForceQualification | None,
            kwargs.get("qualification"),
        )
        if qualification is None or qualification.authority is None:
            raise AssertionError("selected fixture must carry a fixed qualification")
        authority = qualification.authority
        changed_date = authority.effective_date + datetime.timedelta(days=1)
        changed_authority = dataclasses.replace(
            authority,
            effective_date=changed_date,
            activation_rule=dataclasses.replace(
                authority.activation_rule,
                effective_date=changed_date.isoformat(),
            ),
        )
        changed_qualification = dataclasses.replace(
            qualification,
            authority=changed_authority,
            clause_snippet=changed_authority.clause_text,
        )
        checked = cast(
            FinlandCheckedActualEnactedFixedDatePlan,
            original_build(
                **{**kwargs, "qualification": changed_qualification}
            ),
        )
        product = checked.product
        if type(product) is not PlanContradicted:
            raise AssertionError("selected fixture must have a plan account")
        return checked

    monkeypatch.setattr(
        process_pipeline,
        "_build_checked_fixed_date_plan",
        build_non_produced,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(FinlandFixedDatePlanRouteBlocked) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert error.reason is expected_reason
    assert error.field_path == "route_entry.outer_result"
    assert error.detail == expected_detail
    assert error.sealed_population is None
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


def test_plan_verifier_disagreement_blocks_before_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plan verifier disagreement remains typed and cannot fall through to transition."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    disagreement = FinlandActualEnactedFixedDatePlanVerificationDisagreement(
        code=FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        path="product.account.account_root",
        detail="synthetic plan account root disagreement",
    )
    monkeypatch.setattr(
        process_pipeline,
        "verify_finland_actual_enacted_fixed_date_plan",
        lambda **_kwargs: disagreement,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)

    with pytest.raises(FinlandFixedDatePlanRouteDisagreement) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert error.disagreement is disagreement
    assert error.code is disagreement.code
    assert error.path == disagreement.path
    assert error.detail == disagreement.detail
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


@pytest.mark.parametrize(
    "checker_result",
    (
        FinlandCompiledExactSectionReplaceVerificationDisagreement(
            code=FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
            path="product.account_root",
            detail="synthetic W2A disagreement",
        ),
        None,
    ),
    ids=("disagreement", "unknown"),
)
def test_w2a_non_agreement_is_loud_and_pre_execution(
    monkeypatch: pytest.MonkeyPatch,
    checker_result: object,
) -> None:
    """W2A disagreement/unknown results become a typed pre-seal refusal."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    plan_verifier_calls: list[str] = []

    import lawvm.finland.amendment_source_unit.member_population_product as member_product_owner

    # The maintained unit compile verifies through the unit-owned product
    # module. A non-agreement there makes the unit value CONTRADICTED, so the
    # selected partition disagrees and the route must refuse loudly.
    monkeypatch.setattr(
        member_product_owner,
        "verify_finland_compiled_exact_section_replace",
        lambda **_kwargs: checker_result,
    )
    _wrap_entry(
        monkeypatch,
        process_pipeline,
        "verify_finland_actual_enacted_fixed_date_plan",
        plan_verifier_calls,
        "plan-verify",
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)

    with pytest.raises(FinlandFixedDatePlanRouteAdmissionError) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert (
        error.diagnostic_code
        == "FI_FIXED_DATE_PLAN_ROUTE_SELECTED_UNIT_PARTITION_DISAGREEMENT"
    )
    assert error.field_path == "selected_partition.violations"
    assert error.repair.startswith("fail closed: selected unit partition disagreed")
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    assert plan_verifier_calls == []


def test_real_route_retains_an_excess_lookup_as_a_preseal_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An upstream excess lookup row blocks the route with its account intact."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")

    original_lookup = cast(
        Callable[..., FinlandMemberPayloadLookupAccount],
        member_effect_owner.build_finland_member_payload_lookup_account,
    )

    def lookup_with_excess(*args: object, **kwargs: object) -> FinlandMemberPayloadLookupAccount:
        account = original_lookup(*args, **kwargs)
        if not account.attempts:
            raise AssertionError("selected fixture must have lookup attempts")
        excess = _excess_attempt(account.attempts[0], order=len(account.attempts))
        return FinlandMemberPayloadLookupAccount(
            expected_count=account.expected_count,
            supplied_count=account.supplied_count + 1,
            missing_count=account.missing_count,
            attempts=(*account.attempts, excess),
        )

    monkeypatch.setattr(
        member_effect_owner,
        "build_finland_member_payload_lookup_account",
        lookup_with_excess,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)

    with pytest.raises(FinlandFixedDatePlanRouteBlocked) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    account = error.checked_handoff.account
    assert len(account.upstream_residuals) == 1
    residual = account.upstream_residuals[0]
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is not None
    assert residual.excess_lookup_attempt.terminal is FinlandMemberPayloadLookupTerminal.EXCESS
    assert account.coverage.upstream_residual_input_total == 1
    assert account.coverage.upstream_residual_terminal_total == 1
    assert account.coverage.output_terminal_total == account.coverage.input_member_total + 1

    product = error.checked_plan.product
    assert type(product) is Produced
    assert error.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    assert error.reason is FinlandFixedDatePlanRouteBlockReason.UPSTREAM_RESIDUALS
    assert error.field_path == "route_entry.upstream_residuals"
    assert error.detail == "W2A upstream residual terminals remain in the conserved account"
    assert error.sealed_population is None
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


def test_near_miss_selected_request_keeps_the_verified_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A caller near miss changes only the published observation.

    Production follows the verified producer-owned subject when the complete
    maintained handoff is present. An observation request that names a
    different route does not decide whether that subject executes.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.process_pipeline as process_pipeline

    calls: list[str] = []
    import lawvm.finland.amendment_source_unit.member_population_product as member_product_owner

    _wrap_entry(
        monkeypatch,
        member_product_owner,
        "adapt_finland_amendment_member_effect_population",
        calls,
        "w2a-adapt",
    )
    _wrap_entry(
        monkeypatch,
        process_pipeline,
        "verify_finland_actual_enacted_fixed_date_plan",
        calls,
        "plan-verify",
    )
    no_request_surface, no_request_populations = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=None,
        member_sink_present=True,
    )
    near_miss_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    surface, populations = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request(),
        member_sink_present=True,
        formula_results_out=near_miss_rows,
    )
    assert len(populations) == len(no_request_populations) == 1
    assert populations == no_request_populations
    assert surface == no_request_surface
    assert len(surface.transition_populations) == 1
    assert len(surface.transition_consumers) == 1
    assert calls == ["w2a-adapt", "plan-verify", "w2a-adapt", "plan-verify"]
    assert len(near_miss_rows) == 1
    observation = near_miss_rows[0]
    assert observation.request == _request()
    assert observation.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID
    )
    assert "does not match this process call" in observation.account.detail


def test_mixed_non_positive_population_blocks_without_installing_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Complete mixed accounts block the selected route before seal/fold."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    from lawvm.finland.source_model import AmendmentSourceModel

    original_binding = cast(
        Callable[..., object],
        AmendmentSourceModel.payload_realization_binding,
    )

    def fail_second_binding(self: AmendmentSourceModel, *args: object, **kwargs: object) -> object:
        if len(args) > 1 and args[1] == "4":
            raise RuntimeError("synthetic second-member binding failure")
        return original_binding(self, *args, **kwargs)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "payload_realization_binding",
        fail_second_binding,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    populations: list[FinlandAmendmentMemberEffectPopulation] = []

    with pytest.raises(FinlandFixedDatePlanRouteBlocked) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert error.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    assert error.reason is FinlandFixedDatePlanRouteBlockReason.NON_POSITIVE_MEMBERS
    assert error.field_path == "route_entry.non_positive_members"
    assert error.detail == "W2A contains conserved non-positive member terminals"
    assert error.sealed_population is None
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}
    # The public helper's sink is not returned on a raised route, so account
    # conservation is checked through the checked-plan carrier retained on the
    # typed refusal itself.
    account = error.checked_handoff.account
    assert account.coverage.input_member_total == 2
    assert account.coverage.positive_terminal_total == 1
    assert account.coverage.non_positive_terminal_total == 1
    assert account.coverage.output_terminal_total == 2
    assert len(account.member_terminals) == 2
    assert populations == []


def test_all_non_positive_population_keeps_every_terminal_and_blocks_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An all-unavailable population is conserved and cannot install state."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    from lawvm.finland.source_model import AmendmentSourceModel

    original_binding = cast(
        Callable[..., object],
        AmendmentSourceModel.payload_realization_binding,
    )

    def fail_every_binding(
        self: AmendmentSourceModel,
        *args: object,
        **kwargs: object,
    ) -> object:
        if len(args) > 1 and args[1] in {"3", "4"}:
            raise RuntimeError("synthetic all-member binding failure")
        return original_binding(self, *args, **kwargs)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "payload_realization_binding",
        fail_every_binding,
    )
    side_effects = _install_preseal_side_effect_traps(monkeypatch)
    with pytest.raises(FinlandFixedDatePlanRouteBlocked) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    error = raised.value
    assert error.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    assert error.reason is FinlandFixedDatePlanRouteBlockReason.NON_POSITIVE_MEMBERS
    assert error.field_path == "route_entry.non_positive_members"
    assert error.detail == "W2A contains conserved non-positive member terminals"
    assert error.sealed_population is None
    account = error.checked_handoff.account
    assert account.coverage.input_member_total == 2
    assert account.coverage.positive_terminal_total == 0
    assert account.coverage.non_positive_terminal_total == 2
    assert account.coverage.output_terminal_total == 2
    assert len(account.member_terminals) == 2
    assert side_effects == {"seal": 0, "consumer": 0, "fold": 0}


def _real_components():
    """Return the checked source components used by the existing FI route."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lxml.etree as etree

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    projections: list[FiSourceWitnessProjection] = []
    _surface, produced_populations = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=True,
        source_witness_projections_out=projections,
    )
    assert len(produced_populations) == 1
    produced_population = produced_populations[0]
    account = produced_population.formula_account
    assert account is not None
    assert projections and projections[0].record is not None

    tree = etree.fromstring(amendment_xml)
    parsed = parse_clause(
        get_johtolause_from_tree(tree),
        statute_id="2026/87",
        source_expression_request=_request().source_expression_request,
    )
    assert parsed.source_expression_population is not None
    assert parsed.parser_evidence is not None
    coordinate = build_finland_source_coordinate_provenance(
        raw_bytes=amendment_xml,
        statute_id="2026/87",
        source_witness=projections[0].record,
        selection=get_johtolause_source_selection(amendment_xml),
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    source_model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    lookup_account = build_finland_member_payload_lookup_account(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=parsed.source_expression_population,
            coordinate_observation=coordinate,
        ),
        source_model=source_model,
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=parsed.source_expression_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    check_finland_amendment_member_effect_population(population)
    return account, parsed.source_expression_population, coordinate, lookup_account, population


@pytest.fixture(scope="module")
def real_population() -> FinlandAmendmentMemberEffectPopulation:
    """Use the existing process sink for the primary 2026/87 witness."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus_store
    from lawvm.finland.strict_profile import default_finland_strict_profile

    bundle = construct_selected_compiler_source_process_handoff(
        get_corpus_store(), amendment_id="2026/87", parent_id="2023/127"
    )
    assert bundle is not None
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
            compiler_source_handoff=bundle,
            strict_profile=default_finland_strict_profile(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            member_effect_populations_out=populations,
        ),
    )
    assert len(formula_rows) == 1
    assert len(populations) == 1
    population = populations[0]
    check_finland_amendment_member_effect_population(population)
    return population


def _all_unavailable_population() -> FinlandAmendmentMemberEffectPopulation:
    request = _request()
    formula_account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="synthetic formula account is unavailable",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=formula_account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _binding_failure_attempt(attempt):
    return dataclasses.replace(
        attempt,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.BINDING,
            exception_type="SyntheticBindingFailure",
            detail="synthetic binding refusal remains a typed residual",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
    )


def _excess_attempt(attempt, *, order: int):
    assert attempt.member_reference is not None
    return dataclasses.replace(
        attempt,
        source_order=order,
        member_reference=dataclasses.replace(attempt.member_reference, source_order=order),
        terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticExcessLookup",
            detail="synthetic excess lookup remains an account residual",
        ),
    )


def test_primary_process_sink_adapts_every_member_to_one_terminal(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert tuple(member.label for member in real_population.members) == ("3", "4")
    assert len(account.member_terminals) == len(real_population.members) == 2
    assert all(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)
    assert account.upstream_residuals == ()
    assert account.coverage == FinlandCompiledOccurrenceCoverage(
        input_member_total=2,
        member_terminal_total=2,
        positive_terminal_total=2,
        non_positive_terminal_total=0,
        upstream_residual_input_total=0,
        upstream_residual_terminal_total=0,
        output_terminal_total=2,
    )
    first_terminal = account.member_terminals[0]
    assert type(first_terminal) is CompiledExactSectionReplace
    occurrence = first_terminal.occurrence
    roots = {
        occurrence.occurrence_id,
        occurrence.construction.replace_action_root,
        account.successful_population_root,
        account.account_root,
    }
    assert len(roots) == 4
    assert all(root.startswith("sha256:") for root in roots)


def test_primary_source_member_payload_action_and_claim_joins_are_exact(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    for terminal, member, attempt in zip(
        account.member_terminals,
        real_population.members,
        real_population.payload_lookup_account.attempts,
        strict=True,
    ):
        assert type(terminal) is CompiledExactSectionReplace
        occurrence = terminal.occurrence
        construction = occurrence.construction
        source = occurrence.source
        assert terminal.source_relation.member_effect is member
        assert terminal.source_relation.lookup_attempt is attempt
        assert source.request is real_population.request
        assert source.formula_account is real_population.formula_account
        assert source.member is member.member_reference
        assert source.coordinate is member.coordinate_member
        assert source.payload_binding_observation is member.payload_binding_observation
        assert construction.affected_work_id == real_population.request.affected_work_id
        assert construction.payload is member.payload
        assert construction.payload_value_root == member.payload_value_root
        assert construction.replace_value is member.replace_intent
        assert construction.replace_value.kind is IntentKind.REPLACE
        assert type(construction.replace_value.target) is NodeTarget
        assert construction.replace_value.target.address == LegalAddress(path=(("section", member.label),))
        assert construction.replace_action_root == member.replace_action_root
        assert source.payload_binding_observation.binding.legal_target == (construction.replace_value.target.address)
        assert occurrence.source_claims == FinlandCompiledExactSectionReplaceSourceClaims(
            temporal=FinlandCompiledSourceTemporalStatus.NOT_COMPUTED,
            applicability=FinlandCompiledApplicabilityStatus.NOT_COMPUTED,
            lineage=FinlandCompiledLineageStatus.NOT_ASSERTED,
            contextual_binding_need=FinlandCompiledContextualBindingNeed.NOT_REQUIRED,
        )
        assert real_population.authorizes_mutation is False
        assert not hasattr(occurrence, "authorizes_mutation")


def test_all_unavailable_population_is_total_non_positive_account() -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_all_unavailable_population(),
    )
    assert len(account.member_terminals) == 2
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    dispositions: list[FinlandAmendmentMemberDisposition] = []
    for terminal in account.member_terminals:
        assert type(terminal) is NonPositiveMember
        dispositions.append(terminal.disposition)
    assert dispositions == [
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
    ]
    assert account.coverage.positive_terminal_total == 0
    assert account.coverage.non_positive_terminal_total == 2
    assert account.coverage.output_terminal_total == 2
    assert account.successful_population_root.startswith("sha256:")
    assert all(
        not hasattr(terminal, "occurrence")
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


def test_mixed_positive_and_binding_failure_conserves_both_member_terminals() -> None:
    formula_account, source_population, coordinate, lookup_account, _population = _real_components()
    mixed_lookup = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=2,
        missing_count=0,
        attempts=(lookup_account.attempts[0], _binding_failure_attempt(lookup_account.attempts[1])),
    )
    mixed = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=mixed_lookup,
    )
    check_finland_amendment_member_effect_population(mixed)
    account = adapt_finland_amendment_member_effect_population(checked_population=mixed)
    assert [type(terminal) for terminal in account.member_terminals] == [
        CompiledExactSectionReplace,
        NonPositiveMember,
    ]
    positive_terminal, non_positive_terminal = account.member_terminals
    assert type(positive_terminal) is CompiledExactSectionReplace
    assert type(non_positive_terminal) is NonPositiveMember
    assert non_positive_terminal.disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
    assert account.coverage.positive_terminal_total == 1
    assert account.coverage.non_positive_terminal_total == 1
    assert account.coverage.output_terminal_total == 2
    assert positive_terminal.occurrence is not None


def test_excess_lookup_attempt_is_one_account_residual_and_no_occurrence() -> None:
    population = _synthetic_population(labels=("7", "8"), with_excess=True)
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(checked_population=population)
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.CONTRADICTION,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        ),
        upstream_residual_total=1,
    )
    assert len(account.upstream_residuals) == 1
    residual = account.upstream_residuals[0]
    assert type(residual) is ConservedUpstreamResidual
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]
    assert residual.invalid_input_commitment is None
    assert account.coverage.upstream_residual_input_total == 1
    assert account.coverage.upstream_residual_terminal_total == 1
    assert account.coverage.output_terminal_total == 3


def test_builder_integrity_residualization_precedes_excess_selection() -> None:
    baseline = _synthetic_population(labels=("7", "8"))
    formula_account = baseline.formula_account
    assert formula_account is not None
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 ja 8 § seuraavasti:",
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    observed_attempts = baseline.payload_lookup_account.attempts
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=3,
        missing_count=0,
        attempts=(
            *observed_attempts,
            _excess_attempt(observed_attempts[0], order=2),
        ),
    )
    assert tuple(attempt.terminal for attempt in lookup_account.attempts) == (
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.EXCESS,
    )

    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=lookup_account,
    )
    assert tuple(attempt.terminal for attempt in population.payload_lookup_account.attempts) == (
        FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        FinlandMemberPayloadLookupTerminal.EXCESS,
    )
    for attempt in population.payload_lookup_account.attempts[:2]:
        assert attempt.failure is not None
        assert attempt.failure.exception_type == "SourceAccountIntegrity"
    check_finland_amendment_member_effect_population(population)

    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        ),
        upstream_residual_total=1,
    )
    for terminal, member, attempt in zip(
        account.member_terminals,
        population.members,
        population.payload_lookup_account.attempts[:2],
        strict=True,
    ):
        assert type(terminal) is NonPositiveMember
        assert terminal.source_relation.member_effect is member
        assert terminal.source_relation.lookup_attempt is attempt
    residual = account.upstream_residuals[0]
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]


def test_non_verified_formula_precedes_excess_selection() -> None:
    baseline = _synthetic_population(labels=("7", "8"))
    formula_account = baseline.formula_account
    assert formula_account is not None
    occurrence = formula_account.occurrence
    assert occurrence is not None
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 ja 8 § seuraavasti:",
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    unverified_formula_account = dataclasses.replace(
        formula_account,
        occurrence=dataclasses.replace(
            occurrence,
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail="synthetic formula occurrence is withheld",
        ),
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        coverage=dataclasses.replace(
            formula_account.coverage,
            owned=0,
            residual=1,
        ),
        detail="synthetic formula account is not verified",
    )
    observed_attempts = baseline.payload_lookup_account.attempts
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=3,
        missing_count=0,
        attempts=(
            _binding_failure_attempt(observed_attempts[0]),
            _binding_failure_attempt(observed_attempts[1]),
            _excess_attempt(observed_attempts[0], order=2),
        ),
    )
    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=unverified_formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=lookup_account,
    )
    check_finland_amendment_member_effect_population(population)

    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.UNAVAILABLE,
            FinlandAmendmentMemberDisposition.UNAVAILABLE,
        ),
        upstream_residual_total=1,
    )
    residual = account.upstream_residuals[0]
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is population.payload_lookup_account.attempts[2]


def test_invalid_input_commitment_drives_integrity_terminals_and_residual() -> None:
    commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root="sha256:" + "1" * 64,
        recomputed_root="sha256:" + "2" * 64,
    )
    population = _synthetic_population(
        labels=("7", "8"),
        invalid_input_commitments=(commitment,),
    )
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        ),
        upstream_residual_total=1,
    )
    residual = account.upstream_residuals[0]
    assert type(residual) is ConservedUpstreamResidual
    assert residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT
    assert residual.invalid_input_commitment is commitment
    assert residual.excess_lookup_attempt is None


def test_attrs_are_part_of_payload_value_commitment(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    member = real_population.members[0]
    assert member.payload is not None
    assert member.payload_value_root == member_effect_owner._payload_value_root(member.payload)
    altered_payload = dataclasses.replace(
        member.payload,
        attrs={**dict(member.payload.attrs), "w2a_test_attribute": "retained"},
    )
    assert altered_payload.to_jsonable_dict()["attrs"]["w2a_test_attribute"] == "retained"
    assert member_effect_owner._payload_value_root(altered_payload) != member.payload_value_root


def test_reordered_terminals_have_the_same_canonical_account_roots(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    reordered = dataclasses.replace(
        baseline,
        member_terminals=tuple(reversed(baseline.member_terminals)),
    )
    assert reordered.successful_population_root == baseline.successful_population_root
    assert reordered.account_root == baseline.account_root


def test_account_and_carrier_roots_are_stable_across_hash_seeds() -> None:
    code = """
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.amendment_member_effect import build_finland_amendment_member_effect_population
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import FinlandPhysicalOccurrenceDisposition, build_finland_source_formula_occurrence_terminal_account
request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
population = build_finland_amendment_member_effect_population(
    request=request,
    formula_account=build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail='hash-seed fixture',
    ),
    source_expression_population=None,
    coordinate_observation=None,
)
account = adapt_finland_amendment_member_effect_population(checked_population=population)
print(account.successful_population_root)
print(account.account_root)
"""
    outputs = []
    for seed in ("1", "2", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.splitlines())
    assert outputs[0] == outputs[1] == outputs[2]


def test_family_generic_request_does_not_key_eligibility_to_primary_ids() -> None:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    assert request.affecting_work_id == "2026/100"
    assert request.affected_work_id == "2024/716"
    assert request.source_expression_request.expected_labels == ("1",)
    assert request.profile.construction_family == _request().profile.construction_family


def test_equal_action_distinct_source_members_have_distinct_occurrence_ids(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    """W2A-OPEN-EQUAL-ACTION-SOURCE-MEMBERS witness."""

    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(baseline) is CompiledExactSectionReplace
    source = baseline.occurrence.source
    distinct_coordinate = dataclasses.replace(
        source.coordinate,
        quote_hash="sha256:" + "3" * 64,
    )
    distinct_source = dataclasses.replace(
        source,
        coordinate=distinct_coordinate,
    )
    distinct_occurrence = dataclasses.replace(
        baseline.occurrence,
        source=distinct_source,
        construction=dataclasses.replace(baseline.occurrence.construction),
    )
    assert distinct_coordinate != source.coordinate
    assert distinct_occurrence.construction.replace_value == baseline.occurrence.construction.replace_value
    assert distinct_occurrence.construction.replace_action_root == baseline.occurrence.construction.replace_action_root
    assert distinct_occurrence.occurrence_id != baseline.occurrence.occurrence_id
    assert distinct_occurrence.occurrence_id.startswith("sha256:")


def test_duplicate_intrinsic_occurrence_id_is_a_collision_not_an_ordinal_repair(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    duplicate = dataclasses.replace(positive)
    with pytest.raises(FinlandCompiledOccurrenceIntrinsicCollision, match="ordinal"):
        _success_pairs((positive, duplicate))


def test_constructor_rejects_target_payload_and_work_join_violations(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    with pytest.raises(TypeError, match="NodeTarget"):
        dataclasses.replace(construction, target=object())
    with pytest.raises(ValueError, match="section node"):
        dataclasses.replace(
            construction,
            target=NodeTarget(LegalAddress(path=(("subsection", "3"),))),
        )
    body = IRNode(kind=IRNodeKind.BODY, label="3", text="not a section")
    with pytest.raises(ValueError, match="payload must be a section"):
        dataclasses.replace(
            construction,
            payload=body,
            payload_value_root=member_effect_owner._payload_value_root(body),
        )
    other_payload = real_population.members[1].payload
    assert other_payload is not None
    with pytest.raises(ValueError, match="labels differ"):
        dataclasses.replace(
            construction,
            payload=other_payload,
            payload_value_root=member_effect_owner._payload_value_root(other_payload),
        )
    with pytest.raises(ValueError, match="affected work"):
        dataclasses.replace(
            positive.occurrence,
            construction=dataclasses.replace(
                construction,
                affected_work_id="fi:unrelated-work",
            ),
        )


def test_constructor_rejects_stale_roots_and_forged_action_join(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    zero_root = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="payload value root is stale"):
        dataclasses.replace(construction, payload_value_root=zero_root)
    with pytest.raises(ValueError, match="action root is stale"):
        dataclasses.replace(construction, replace_action_root=zero_root)
    forged = dataclasses.replace(
        construction.replace_value,
        target=NodeTarget(LegalAddress(path=(("section", "4"),))),
    )
    with pytest.raises(ValueError, match="forged Replace join"):
        dataclasses.replace(construction, replace_value=forged)


def test_constructor_rejects_mixed_positive_non_positive_fields(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    with pytest.raises(ValueError, match="accepted disposition"):
        NonPositiveMember(
            source_relation=positive.source_relation,
            disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        )
    unavailable = _all_unavailable_population()
    relation = FinlandCompiledMemberSourceRelation(
        source_order=0,
        member_effect=unavailable.members[0],
        lookup_attempt=unavailable.payload_lookup_account.attempts[0],
        invalid_input_commitments=(),
    )
    with pytest.raises(ValueError, match="positive terminal requires an accepted"):
        CompiledExactSectionReplace(
            source_relation=relation,
            occurrence=positive.occurrence,
        )


def test_source_constructor_rejects_member_shape_and_unbounded_dynamic_values(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    source = positive.occurrence.source
    with pytest.raises(TypeError, match="source member must be exactly typed"):
        dataclasses.replace(source, member=object())
    with pytest.raises(TypeError, match="payload binding must be exactly typed"):
        dataclasses.replace(source, payload_binding_observation=object())
    coverage = positive.occurrence.construction
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    with pytest.raises(TypeError, match="terminals must be a tuple"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=list(account.member_terminals),  # ty: ignore[invalid-argument-type]
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    with pytest.raises(ValueError, match="terminals exceed the bound"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=(positive,) * 65,
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all("__dict__" not in cls.__slots__ for cls in carriers)
    assert coverage is positive.occurrence.construction


def _checked_disposition_population(
    *,
    disposition: FinlandAmendmentMemberDisposition,
) -> FinlandAmendmentMemberEffectPopulation:
    """Build checker-accepted rows for one existing non-positive disposition."""

    population = _synthetic_population(labels=("7", "8"))
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for member, attempt in zip(
        population.members,
        population.payload_lookup_account.attempts,
        strict=True,
    ):
        failure = FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticNonPositiveDisposition",
            detail="checked member retains an existing non-positive disposition",
        )
        members.append(
            dataclasses.replace(
                member,
                payload_binding_observation=None,
                payload=None,
                payload_value_root=None,
                replace_intent=None,
                disposition=disposition,
                detail=f"checked non-positive disposition {disposition.value}",
                idempotence_proposition=None,
            )
        )
        attempts.append(
            dataclasses.replace(
                attempt,
                payload_binding_observation=None,
                detached_payload=None,
                payload_value_root=None,
                failure=failure,
                terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
            )
        )
    lookup_account = dataclasses.replace(
        population.payload_lookup_account,
        attempts=tuple(attempts),
    )
    return dataclasses.replace(
        population,
        members=tuple(members),
        coverage_owned=0,
        coverage_residual=len(members),
        payload_lookup_account=lookup_account,
    )


def _checked_action_family_population(
    *,
    clause: str,
    source_action: SourceVerb,
    labels: tuple[str, ...],
) -> FinlandAmendmentMemberEffectPopulation:
    """Build the checked boundary from a typed outside-profile source action."""

    baseline = _synthetic_population(labels=labels)
    formula_account = baseline.formula_account
    assert formula_account is not None
    parsed = parse_clause(
        clause,
        statute_id=baseline.request.affecting_work_id,
        source_expression_request=baseline.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    assert source_population.observed_actions == (source_action,)
    population = build_finland_amendment_member_effect_population(
        request=baseline.request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _checked_source_shape_population(
    *,
    family_name: str,
) -> FinlandAmendmentMemberEffectPopulation:
    """Retain accepted rows while changing only a checked source shape."""

    population = _synthetic_population(labels=("7", "8"))
    formula_account = population.formula_account
    assert formula_account is not None
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for member, attempt in zip(
        population.members,
        population.payload_lookup_account.attempts,
        strict=True,
    ):
        reference = member.member_reference
        assert reference is not None
        if family_name == "descendant":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(item="1"),),
            )
        elif family_name == "facet":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(facet=FacetKind.HEADING),),
            )
        elif family_name == "ambiguous_scope":
            changed_reference = dataclasses.replace(
                reference,
                chapter_scope=SourceExpressionScope(
                    SourceExpressionScopeKind.EXPLICIT,
                    "synthetic-chapter",
                ),
            )
        else:
            raise AssertionError(f"unknown source shape family: {family_name}")
        binding_observation = member.payload_binding_observation
        assert binding_observation is not None
        if family_name == "ambiguous_scope":
            changed_query = dataclasses.replace(
                binding_observation.lookup.query,
                chapter=changed_reference.chapter_scope.value,
            )
            changed_lookup = dataclasses.replace(
                binding_observation.lookup,
                query=changed_query,
            )
            changed_binding_observation = dataclasses.replace(
                binding_observation,
                lookup=changed_lookup,
            )
        else:
            changed_binding_observation = binding_observation
        changed_identity = member_effect_owner._member_identity_digest(
            request=population.request,
            label=member.label,
            byte_span=member.source_byte_span,
            quote_hash=member.quote_hash,
            formula_account_root=formula_account.evidence_root,
            member_reference=changed_reference,
            source_expression_observation_root=(member.source_expression_observation_root),
            coordinate_observation_root=member.coordinate_observation_root,
            coordinate_member_root=member.coordinate_member_root,
        )
        idempotence_proposition = member.idempotence_proposition
        assert idempotence_proposition is not None
        members.append(
            dataclasses.replace(
                member,
                member_reference=changed_reference,
                payload_binding_observation=changed_binding_observation,
                member_identity=changed_identity,
                detail=f"accepted row has checked {family_name} source shape",
                idempotence_proposition=dataclasses.replace(
                    idempotence_proposition,
                    member_identity=changed_identity,
                    source_expression_member_root=source_expression_member_root(changed_reference),
                ),
            )
        )
        attempts.append(
            dataclasses.replace(
                attempt,
                chapter_scope=changed_reference.chapter_scope.value,
                part_scope=changed_reference.part_scope.value,
                member_reference=changed_reference,
                payload_binding_observation=(
                    changed_binding_observation
                    if family_name == "ambiguous_scope"
                    else attempt.payload_binding_observation
                ),
            )
        )
    lookup_account = dataclasses.replace(
        population.payload_lookup_account,
        attempts=tuple(attempts),
    )
    return dataclasses.replace(
        population,
        members=tuple(members),
        payload_lookup_account=lookup_account,
    )


def _checked_uncomputed_payload_population() -> FinlandAmendmentMemberEffectPopulation:
    """Retain binding evidence while withholding every detached payload value."""

    population = _synthetic_population(labels=("7", "8"))
    members = tuple(
        dataclasses.replace(
            member,
            payload=None,
            payload_value_root=None,
            replace_intent=None,
            disposition=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED),
            detail="checked payload value is deliberately not computed",
            idempotence_proposition=None,
        )
        for member in population.members
    )
    return dataclasses.replace(
        population,
        members=members,
        coverage_owned=0,
        coverage_residual=len(members),
    )


def _assert_complete_non_positive_account(
    *,
    account: FinlandCompiledExactSectionReplaceAccount,
    population: FinlandAmendmentMemberEffectPopulation,
    expected_dispositions: tuple[FinlandAmendmentMemberDisposition, ...] | None = None,
    upstream_residual_total: int = 0,
) -> None:
    """Assert the adapter's complete negative account, including cardinalities."""

    member_count = len(population.members)
    assert len(account.member_terminals) == member_count
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    assert not any(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)
    assert all(not hasattr(terminal, "occurrence") for terminal in account.member_terminals)
    if expected_dispositions is not None:
        assert (
            tuple(terminal.disposition for terminal in account.member_terminals if type(terminal) is NonPositiveMember)
            == expected_dispositions
        )
    assert account.coverage == FinlandCompiledOccurrenceCoverage(
        input_member_total=member_count,
        member_terminal_total=member_count,
        positive_terminal_total=0,
        non_positive_terminal_total=member_count,
        upstream_residual_input_total=upstream_residual_total,
        upstream_residual_terminal_total=upstream_residual_total,
        output_terminal_total=member_count + upstream_residual_total,
    )
    assert len(account.upstream_residuals) == upstream_residual_total


@pytest.mark.parametrize(
    "disposition",
    (
        FinlandAmendmentMemberDisposition.REJECTED,
        FinlandAmendmentMemberDisposition.UNSUPPORTED,
        FinlandAmendmentMemberDisposition.AMBIGUOUS,
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
        FinlandAmendmentMemberDisposition.UNACCOUNTED,
        FinlandAmendmentMemberDisposition.CONTRADICTION,
        FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
        FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
    ),
)
def test_checked_non_positive_disposition_crosswalk_is_adapter_total(
    disposition: FinlandAmendmentMemberDisposition,
) -> None:
    population = _checked_disposition_population(
        disposition=disposition,
    )
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(disposition, disposition),
    )
    assert all(
        terminal.source_relation.member_effect.disposition is disposition
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


@pytest.mark.parametrize(
    ("family_name", "source_action", "clause", "labels"),
    (
        (
            "insert",
            SourceVerb.LISATA,
            "lisätään asetukseen (11/2098) 7 ja 8 § seuraavasti:",
            ("7", "8"),
        ),
        (
            "repeal",
            SourceVerb.KUMOTA,
            "kumotaan asetuksen (11/2098) 7 ja 8 §:",
            ("7", "8"),
        ),
        (
            "text_patch",
            SourceVerb.MUUTTAA,
            "muutetaan asetuksen (11/2098) 7 §:n 1 momentti seuraavasti:",
            ("7",),
        ),
        (
            "move",
            SourceVerb.SIIRTAA,
            "siirretään asetuksen (11/2098) 7 ja 8 § seuraavasti:",
            ("7", "8"),
        ),
    ),
    ids=("insert", "repeal", "text_patch", "move"),
)
def test_checked_outside_action_family_is_adapter_total(
    family_name: str,
    source_action: SourceVerb,
    clause: str,
    labels: tuple[str, ...],
) -> None:
    population = _checked_action_family_population(
        clause=clause,
        source_action=source_action,
        labels=labels,
    )
    assert population.invalid_input_commitments
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,) * len(labels),
        upstream_residual_total=len(population.invalid_input_commitments),
    )
    assert all(
        residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT for residual in account.upstream_residuals
    ), family_name


@pytest.mark.parametrize(
    "family_name",
    ("descendant", "facet", "ambiguous_scope"),
    ids=("descendant", "facet", "ambiguous_scope"),
)
def test_checked_descendant_facet_and_scope_rows_are_adapter_non_positive(
    family_name: str,
) -> None:
    population = _checked_source_shape_population(family_name=family_name)
    check_finland_amendment_member_effect_population(population)
    assert all(member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED for member in population.members)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(account=account, population=population)
    assert all(
        terminal.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )
    expected_disposition = (
        FinlandAmendmentMemberDisposition.AMBIGUOUS
        if family_name == "ambiguous_scope"
        else FinlandAmendmentMemberDisposition.UNSUPPORTED
    )
    assert all(
        terminal.disposition is expected_disposition
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


@pytest.mark.parametrize(
    "family_name",
    ("descendant", "facet", "ambiguous_scope"),
    ids=("descendant", "facet", "ambiguous_scope"),
)
def test_positive_source_constructor_keeps_shape_invariants_as_backstops(
    family_name: str,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(),
    )
    terminal = account.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    source = terminal.occurrence.source
    if family_name == "descendant":
        changed_member = dataclasses.replace(
            source.member,
            subreferences=(SourceExpressionSubReference(item="1"),),
        )
        message = "cannot have subreferences"
    elif family_name == "facet":
        changed_member = dataclasses.replace(
            source.member,
            subreferences=(SourceExpressionSubReference(facet=FacetKind.HEADING),),
        )
        message = "cannot have subreferences"
    else:
        changed_member = dataclasses.replace(
            source.member,
            chapter_scope=SourceExpressionScope(
                SourceExpressionScopeKind.EXPLICIT,
                "synthetic-chapter",
            ),
        )
        message = "requires unspecified scope"
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(source, member=changed_member)


def test_checked_uncomputed_payload_is_adapter_non_positive() -> None:
    population = _checked_uncomputed_payload_population()
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    _assert_complete_non_positive_account(
        account=account,
        population=population,
        expected_dispositions=(
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
        ),
    )


def test_no_plan_state_admission_outcome_authorization_or_public_codec_fields() -> None:
    forbidden = {
        "plan",
        "state",
        "admission",
        "outcome",
        "authorization",
        "permit",
        "mutation_authority",
        "serving",
        "timeline",
        "pit",
    }
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all(field.name not in forbidden for cls in carriers for field in dataclasses.fields(cls))
    assert not any(
        any(token in name.lower() for token in ("serialize", "codec", "to_json", "to_dict"))
        for name in dir(FinlandCompiledExactSectionReplaceAccount)
        if not name.startswith("_")
    )


def test_positive_adapter_is_source_waist_only_and_has_no_semantic_reach_back() -> None:
    compilation_source = "\n".join(
        (
            inspect.getsource(_compile_positive_terminal),
            inspect.getsource(adapt_finland_amendment_member_effect_population),
        )
    )
    for forbidden in (
        "LegalOperation",
        "ResolvedOp",
        "parse_clause",
        "target_resolver",
        "current_state",
        "direct_transition",
        "compile_timelines",
        "materialize_pit",
        "oracle",
    ):
        assert forbidden not in compilation_source
    assert "source_model" not in compilation_source
    assert "json.dumps" not in compilation_source
    assert "sqlite3" not in compilation_source


def test_member_and_account_authorization_properties_are_non_authorizing(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert real_population.authorizes_mutation is False
    for member in real_population.members:
        assert member.authorizes_mutation is False
    assert not hasattr(account, "authorizes_mutation")
