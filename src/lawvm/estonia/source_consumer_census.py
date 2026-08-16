"""Source-consumer census for the Estonia source-instrument family.

This module is an evidence-plane audit, not a replay adapter.  A source
assessment may be replaced only when one real
production consumer binds an exact source coordinate, revision, work binding,
and source-use subject.  The current Estonia frontend has no such consumer:
``ee_authority_grounding`` is a report-only rule projection and the generic
``ExecutionAuthorization`` resolver is an observe-only apply seam.  The
specified Norway fallback has the same shape.

The census is deliberately closed and typed.  It records the inspected
symbols, the exact-subject/account capabilities that are present, and the
state/control-flow disposition.  It never manufactures an account, changes an
operation, or grants replay authority.  A future source owner must replace the
``NO_QUALIFYING_CONSUMER`` finding with a new exact fact set before a source
consumer can become a migration target; strict migration therefore rejects
this report as a target.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash


class EESourceConsumerCensusError(ValueError):
    """A malformed or unscannable source-consumer census input."""


class EESourceConsumerKind(StrEnum):
    """Closed kinds of inspected Estonia/Norway source consumers."""

    GROUNDING_PROJECTION = "grounding_projection"
    OBSERVE_AUTHORIZATION_RESOLVER = "observe_authorization_resolver"
    WITNESS_PROJECTION = "witness_projection"


class EESourceConsumerCensusDisposition(StrEnum):
    """Closed Estonia source-consumer dispositions."""

    QUALIFYING_CONSUMER = "qualifying_consumer"
    NO_QUALIFYING_CONSUMER = "no_qualifying_consumer"


class EESourceConsumerFallbackDisposition(StrEnum):
    """Closed result for the specified Norway fallback scan."""

    NOT_REQUIRED = "not_required"
    QUALIFYING_CONSUMER = "qualifying_consumer"
    NOT_QUALIFIED = "not_qualified"


class EESourceConsumerPlane(StrEnum):
    """The plane on which an inspected consumer operates."""

    EVIDENCE = "evidence"
    PROJECTION = "projection"
    LEGAL_STATE = "legal_state"


@dataclass(frozen=True, slots=True)
class EESourceControlFlowFact:
    """One explicit state/control-flow fact retained by the census."""

    route: str
    state_effect: str
    control_flow_effect: str

    def __post_init__(self) -> None:
        for value, name in (
            (self.route, "route"),
            (self.state_effect, "state_effect"),
            (self.control_flow_effect, "control_flow_effect"),
        ):
            if type(value) is not str or not value.strip():
                raise EESourceConsumerCensusError(f"{name} must be non-empty text")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "route": self.route,
            "state_effect": self.state_effect,
            "control_flow_effect": self.control_flow_effect,
        }


@dataclass(frozen=True, slots=True)
class EESourceConsumerFact:
    """Evidence about one inspected production consumer or projection."""

    consumer_id: str
    module_path: str
    symbols: tuple[str, ...]
    kind: EESourceConsumerKind
    plane: EESourceConsumerPlane
    maintained_consumer: bool
    exact_coordinate: bool
    exact_revision: bool
    exact_work_binding: bool
    exact_source_use: bool
    account_head_bound: bool
    mutation_consumer: bool
    control_flow_consumer: bool
    production_reference_count: int
    test_reference_count: int
    evidence_refs: tuple[str, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.consumer_id, "consumer_id"),
            (self.module_path, "module_path"),
        ):
            if type(value) is not str or not value.strip():
                raise EESourceConsumerCensusError(f"{name} must be non-empty text")
        if not self.module_path.startswith("src/lawvm/"):
            raise EESourceConsumerCensusError("module_path must identify a production source file")
        if type(self.symbols) is not tuple or not self.symbols:
            raise EESourceConsumerCensusError("symbols must be a non-empty tuple")
        if any(type(symbol) is not str or not symbol.strip() for symbol in self.symbols):
            raise EESourceConsumerCensusError("symbols must contain non-empty text")
        symbols = tuple(sorted(self.symbols))
        if symbols != self.symbols or len(symbols) != len(set(symbols)):
            raise EESourceConsumerCensusError("symbols must be sorted and unique")
        if not isinstance(self.kind, EESourceConsumerKind):
            raise TypeError("kind must be EESourceConsumerKind")
        if not isinstance(self.plane, EESourceConsumerPlane):
            raise TypeError("plane must be EESourceConsumerPlane")
        for value, name in (
            (self.production_reference_count, "production_reference_count"),
            (self.test_reference_count, "test_reference_count"),
        ):
            if type(value) is not int or value < 0:
                raise EESourceConsumerCensusError(f"{name} must be a non-negative integer")
        if type(self.evidence_refs) is not tuple or not self.evidence_refs:
            raise EESourceConsumerCensusError("evidence_refs must be a non-empty tuple")
        if any(type(ref) is not str or not ref.strip() for ref in self.evidence_refs):
            raise EESourceConsumerCensusError("evidence_refs must contain non-empty text")
        refs = tuple(sorted(self.evidence_refs))
        if len(refs) != len(set(refs)):
            raise EESourceConsumerCensusError("evidence_refs must be unique")
        object.__setattr__(self, "evidence_refs", refs)
        if self.mutation_consumer and self.plane is not EESourceConsumerPlane.LEGAL_STATE:
            raise EESourceConsumerCensusError(
                "a mutation consumer must be explicitly classified on the legal_state plane"
            )

    @property
    def exact_source_subject(self) -> bool:
        """Whether every required source subject is bound by this consumer."""

        return all(
            (
                self.exact_coordinate,
                self.exact_revision,
                self.exact_work_binding,
                self.exact_source_use,
                self.account_head_bound,
            )
        )

    @property
    def qualifies_for_source_consumer_review(self) -> bool:
        """Whether this fact satisfies the source-consumer precondition."""

        return (
            self.maintained_consumer
            and self.exact_source_subject
            and not self.mutation_consumer
            and not self.control_flow_consumer
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "consumer_id": self.consumer_id,
            "module_path": self.module_path,
            "symbols": list(self.symbols),
            "kind": self.kind.value,
            "plane": self.plane.value,
            "maintained_consumer": self.maintained_consumer,
            "exact_coordinate": self.exact_coordinate,
            "exact_revision": self.exact_revision,
            "exact_work_binding": self.exact_work_binding,
            "exact_source_use": self.exact_source_use,
            "account_head_bound": self.account_head_bound,
            "exact_source_subject": self.exact_source_subject,
            "mutation_consumer": self.mutation_consumer,
            "control_flow_consumer": self.control_flow_consumer,
            "production_reference_count": self.production_reference_count,
            "test_reference_count": self.test_reference_count,
            "evidence_refs": list(self.evidence_refs),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EESourceConsumerCensusReport:
    """Complete source-consumer census and its explicit stop/fallback finding."""

    estonia_facts: tuple[EESourceConsumerFact, ...]
    norway_facts: tuple[EESourceConsumerFact, ...]
    disposition: EESourceConsumerCensusDisposition
    fallback_disposition: EESourceConsumerFallbackDisposition
    control_flow_facts: tuple[EESourceControlFlowFact, ...]
    finding_code: str
    source_witnesses: tuple[str, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, values in (
            ("estonia_facts", self.estonia_facts),
            ("norway_facts", self.norway_facts),
            ("control_flow_facts", self.control_flow_facts),
            ("source_witnesses", self.source_witnesses),
        ):
            if type(values) is not tuple:
                raise TypeError(f"{name} must be a tuple")
        if any(type(item) is not EESourceConsumerFact for item in self.estonia_facts):
            raise TypeError("estonia_facts must contain EESourceConsumerFact values")
        if any(type(item) is not EESourceConsumerFact for item in self.norway_facts):
            raise TypeError("norway_facts must contain EESourceConsumerFact values")
        if any(type(item) is not EESourceControlFlowFact for item in self.control_flow_facts):
            raise TypeError("control_flow_facts must contain EESourceControlFlowFact values")
        for name, facts in (
            ("estonia_facts", self.estonia_facts),
            ("norway_facts", self.norway_facts),
        ):
            ids = tuple(fact.consumer_id for fact in facts)
            if ids != tuple(sorted(set(ids))):
                raise EESourceConsumerCensusError(f"{name} consumer IDs must be sorted and unique")
        if self.source_witnesses != tuple(sorted(set(self.source_witnesses))):
            raise EESourceConsumerCensusError("source_witnesses must be sorted and unique")
        if not isinstance(self.disposition, EESourceConsumerCensusDisposition):
            raise TypeError("disposition must be EESourceConsumerCensusDisposition")
        if not isinstance(self.fallback_disposition, EESourceConsumerFallbackDisposition):
            raise TypeError("fallback_disposition must be EESourceConsumerFallbackDisposition")
        if type(self.finding_code) is not str or not self.finding_code.strip():
            raise EESourceConsumerCensusError("finding_code must be non-empty text")
        if not self.source_witnesses:
            raise EESourceConsumerCensusError("source_witnesses must not be empty")
        if any(type(witness) is not str or not witness.strip() for witness in self.source_witnesses):
            raise EESourceConsumerCensusError("source_witnesses must contain non-empty text")
        if self.disposition is EESourceConsumerCensusDisposition.NO_QUALIFYING_CONSUMER:
            if self.qualifying_estonia_consumer_ids:
                raise EESourceConsumerCensusError("no-qualifying disposition cannot retain a qualifying consumer")
            if self.fallback_disposition is EESourceConsumerFallbackDisposition.NOT_REQUIRED:
                raise EESourceConsumerCensusError("a failed Estonia source-consumer scan must evaluate the Norway fallback")
            if self.fallback_disposition is EESourceConsumerFallbackDisposition.QUALIFYING_CONSUMER and not self.qualifying_norway_consumer_ids:
                raise EESourceConsumerCensusError("qualified Norway fallback requires a qualifying consumer")
            if self.fallback_disposition is EESourceConsumerFallbackDisposition.NOT_QUALIFIED and self.qualifying_norway_consumer_ids:
                raise EESourceConsumerCensusError("unqualified Norway fallback cannot retain a qualifying consumer")
        elif not self.qualifying_estonia_consumer_ids:
            raise EESourceConsumerCensusError("qualified Estonia disposition requires a qualifying consumer")
        elif self.fallback_disposition is not EESourceConsumerFallbackDisposition.NOT_REQUIRED:
            raise EESourceConsumerCensusError("qualified Estonia disposition cannot retain a Norway fallback")

    @property
    def qualifying_estonia_consumer_ids(self) -> tuple[str, ...]:
        return tuple(
            fact.consumer_id
            for fact in self.estonia_facts
            if fact.qualifies_for_source_consumer_review
        )

    @property
    def qualifying_norway_consumer_ids(self) -> tuple[str, ...]:
        return tuple(
            fact.consumer_id
            for fact in self.norway_facts
            if fact.qualifies_for_source_consumer_review
        )

    @property
    def census_id(self) -> str:
        return leaf_hash("ee_source_consumer_census", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_source_consumer_census.internal.v1",
            "estonia_facts": [item.to_canonical_dict() for item in self.estonia_facts],
            "norway_facts": [item.to_canonical_dict() for item in self.norway_facts],
            "qualifying_estonia_consumer_ids": list(self.qualifying_estonia_consumer_ids),
            "qualifying_norway_consumer_ids": list(self.qualifying_norway_consumer_ids),
            "disposition": self.disposition.value,
            "fallback_disposition": self.fallback_disposition.value,
            "control_flow_facts": [item.to_canonical_dict() for item in self.control_flow_facts],
            "finding_code": self.finding_code,
            "source_witnesses": list(self.source_witnesses),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["census_id"] = self.census_id
        return body


@dataclass(frozen=True, slots=True)
class _EESourceConsumerFactSpec:
    consumer_id: str
    module_path: str
    symbols: tuple[str, ...]
    kind: EESourceConsumerKind
    plane: EESourceConsumerPlane
    maintained_consumer: bool
    exact_coordinate: bool
    exact_revision: bool
    exact_work_binding: bool
    exact_source_use: bool
    account_head_bound: bool
    mutation_consumer: bool
    control_flow_consumer: bool
    evidence_refs: tuple[str, ...]


_FACT_SPECS: tuple[_EESourceConsumerFactSpec, ...] = (
    _EESourceConsumerFactSpec(
        consumer_id="ee.authority_grounding.projection",
        module_path="src/lawvm/estonia/ee_authority_grounding.py",
        symbols=("EEAuthorityGrounding", "load_ee_authority_grounding", "render_ee_grounding_column"),
        kind=EESourceConsumerKind.GROUNDING_PROJECTION,
        plane=EESourceConsumerPlane.PROJECTION,
        maintained_consumer=False,
        exact_coordinate=False,
        exact_revision=False,
        exact_work_binding=False,
        exact_source_use=False,
        account_head_bound=False,
        mutation_consumer=False,
        control_flow_consumer=False,
        evidence_refs=(
            "src/lawvm/estonia/ee_authority_grounding.py",
            "data/ee/spec_authority_grounding.json",
        ),
    ),
    _EESourceConsumerFactSpec(
        consumer_id="ee.grafter.execution_authorization_observe",
        module_path="src/lawvm/estonia/grafter.py",
        symbols=("_ee_execution_authorization", "_mint_ee_execution_authorization"),
        kind=EESourceConsumerKind.OBSERVE_AUTHORIZATION_RESOLVER,
        plane=EESourceConsumerPlane.EVIDENCE,
        maintained_consumer=True,
        exact_coordinate=False,
        exact_revision=False,
        exact_work_binding=False,
        exact_source_use=False,
        account_head_bound=False,
        mutation_consumer=False,
        control_flow_consumer=False,
        evidence_refs=(
            "src/lawvm/estonia/grafter.py#_ee_execution_authorization",
            "src/lawvm/core/apply_seam.py#_execution_authorization_observe",
        ),
    ),
    _EESourceConsumerFactSpec(
        consumer_id="ee.witness_attribution.projection",
        module_path="src/lawvm/estonia/witness_attribution.py",
        symbols=("EEOpWitnessRecord", "build_ee_op_witness_attribution_from_ops"),
        kind=EESourceConsumerKind.WITNESS_PROJECTION,
        plane=EESourceConsumerPlane.PROJECTION,
        maintained_consumer=False,
        exact_coordinate=False,
        exact_revision=False,
        exact_work_binding=False,
        exact_source_use=False,
        account_head_bound=False,
        mutation_consumer=False,
        control_flow_consumer=False,
        evidence_refs=("src/lawvm/estonia/witness_attribution.py",),
    ),
)


_NORWAY_FACT_SPECS: tuple[_EESourceConsumerFactSpec, ...] = (
    _EESourceConsumerFactSpec(
        consumer_id="no.grafter.execution_authorization_observe",
        module_path="src/lawvm/norway/grafter.py",
        symbols=("_mint_no_execution_authorization", "_no_execution_authorization"),
        kind=EESourceConsumerKind.OBSERVE_AUTHORIZATION_RESOLVER,
        plane=EESourceConsumerPlane.EVIDENCE,
        maintained_consumer=True,
        exact_coordinate=False,
        exact_revision=False,
        exact_work_binding=False,
        exact_source_use=False,
        account_head_bound=False,
        mutation_consumer=False,
        control_flow_consumer=False,
        evidence_refs=(
            "src/lawvm/norway/grafter.py#_no_execution_authorization",
        ),
    ),
)


@lru_cache(maxsize=4)
def _reference_index(repo_root_text: str) -> tuple[tuple[str, int, int], ...]:
    """Index relevant production/test names once per repository root.

    The census is intentionally scoped to the two candidate frontends and the
    tests that exercise them.  Parsing the whole repository once per inspected
    symbol made an evidence-only report needlessly expensive; this index keeps
    the same liveness evidence while making repeated report construction cheap.
    The cache stores only scalar counts, never parsed source roots.
    """

    repo_root = Path(repo_root_text)
    source_roots = (
        repo_root / "src" / "lawvm" / "estonia",
        repo_root / "src" / "lawvm" / "norway",
        repo_root / "tests",
    )
    counters: dict[str, list[int]] = {}
    for source_root in source_roots:
        if not source_root.exists():
            raise EESourceConsumerCensusError(
                f"source-consumer census source root is missing: {source_root}"
            )
        for path in sorted(source_root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, UnicodeError, SyntaxError) as exc:
                raise EESourceConsumerCensusError(
                    f"source-consumer census could not inspect {path}: {type(exc).__name__}: {exc}"
                ) from exc
            bucket = 1 if path.is_relative_to(repo_root / "tests") else 0
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    symbol = node.id
                elif isinstance(node, ast.Attribute):
                    symbol = node.attr
                else:
                    continue
                counts = counters.setdefault(symbol, [0, 0])
                counts[bucket] += 1
    return tuple(
        sorted((symbol, counts[0], counts[1]) for symbol, counts in counters.items())
    )


def _reference_counts(repo_root: Path, symbols: tuple[str, ...]) -> tuple[int, int]:
    """Count production/test references for a symbol set, failing loudly on bad source."""

    counts_by_symbol = {
        symbol: (production, tests)
        for symbol, production, tests in _reference_index(str(repo_root.resolve()))
    }
    missing = tuple(symbol for symbol in symbols if symbol not in counts_by_symbol)
    if missing:
        raise EESourceConsumerCensusError(
            "source-consumer census symbols are absent from the inspected source roots: "
            + ", ".join(missing)
        )
    production = sum(counts_by_symbol[symbol][0] for symbol in symbols)
    tests = sum(counts_by_symbol[symbol][1] for symbol in symbols)
    return production, tests


def _build_fact(repo_root: Path, spec: _EESourceConsumerFactSpec) -> EESourceConsumerFact:
    path = repo_root / spec.module_path
    if not path.is_file():
        raise EESourceConsumerCensusError(
            f"source-consumer census module is missing: {spec.module_path}"
        )
    production_count, test_count = _reference_counts(repo_root, spec.symbols)
    if production_count == 0:
        raise EESourceConsumerCensusError(
            "source-consumer census symbol set has no production definition/reference: "
            f"{spec.consumer_id}"
        )
    return EESourceConsumerFact(
        consumer_id=spec.consumer_id,
        module_path=spec.module_path,
        symbols=spec.symbols,
        kind=spec.kind,
        plane=spec.plane,
        maintained_consumer=spec.maintained_consumer,
        exact_coordinate=spec.exact_coordinate,
        exact_revision=spec.exact_revision,
        exact_work_binding=spec.exact_work_binding,
        exact_source_use=spec.exact_source_use,
        account_head_bound=spec.account_head_bound,
        mutation_consumer=spec.mutation_consumer,
        control_flow_consumer=spec.control_flow_consumer,
        production_reference_count=production_count,
        test_reference_count=test_count,
        evidence_refs=spec.evidence_refs,
    )


def build_ee_source_consumer_census(
    repo_root: Path | None = None,
) -> EESourceConsumerCensusReport:
    """Build the current EE census and evaluate the explicit Norway fallback."""

    root = repo_root.resolve() if repo_root is not None else Path(__file__).resolve().parents[3]
    estonia_facts = tuple(_build_fact(root, spec) for spec in _FACT_SPECS)
    norway_facts = tuple(_build_fact(root, spec) for spec in _NORWAY_FACT_SPECS)
    estonia_qualifies = tuple(
        fact for fact in estonia_facts if fact.qualifies_for_source_consumer_review
    )
    norway_qualifies = tuple(
        fact for fact in norway_facts if fact.qualifies_for_source_consumer_review
    )
    if estonia_qualifies:
        disposition = EESourceConsumerCensusDisposition.QUALIFYING_CONSUMER
        fallback = EESourceConsumerFallbackDisposition.NOT_REQUIRED
        finding_code = "ee_source_consumer_qualifying_consumer_found"
    else:
        disposition = EESourceConsumerCensusDisposition.NO_QUALIFYING_CONSUMER
        if norway_qualifies:
            fallback = EESourceConsumerFallbackDisposition.QUALIFYING_CONSUMER
            finding_code = "ee_source_consumer_estonia_absent_norway_fallback_qualified"
        else:
            fallback = EESourceConsumerFallbackDisposition.NOT_QUALIFIED
            finding_code = "ee_source_consumer_no_qualifying_consumer"
    return EESourceConsumerCensusReport(
        estonia_facts=estonia_facts,
        norway_facts=norway_facts,
        disposition=disposition,
        fallback_disposition=fallback,
        control_flow_facts=(
            EESourceControlFlowFact(
                route="ee_apply_profile.authorization_resolver",
                state_effect="observe_only",
                control_flow_effect="does_not_select_or_reject_operations",
            ),
            EESourceControlFlowFact(
                route="ee_authority_grounding.load_ee_authority_grounding",
                state_effect="projection_only",
                control_flow_effect="does_not_enter_replay",
            ),
            EESourceControlFlowFact(
                route="no_apply_profile.authorization_resolver",
                state_effect="observe_only",
                control_flow_effect="does_not_select_or_reject_operations",
            ),
        ),
        finding_code=finding_code,
        source_witnesses=(
            "src/lawvm/core/apply_seam.py#_execution_authorization_observe",
            "src/lawvm/estonia/ee_authority_grounding.py#load_ee_authority_grounding",
            "src/lawvm/norway/grafter.py#_no_execution_authorization",
        ),
    )


__all__ = [
    "EESourceConsumerCensusDisposition",
    "EESourceConsumerCensusError",
    "EESourceConsumerCensusReport",
    "EESourceConsumerFact",
    "EESourceConsumerKind",
    "EESourceControlFlowFact",
    "EESourceConsumerFallbackDisposition",
    "EESourceConsumerPlane",
    "build_ee_source_consumer_census",
]
